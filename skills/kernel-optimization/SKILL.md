---
name: kernel-optimization
description: >
  Hill-climb real CUDA, PTX, HIP, and Triton GPU kernels on NVIDIA/AMD hardware:
  measure copy bandwidth and Tensor Core ceilings, profile exact per-kernel GPU stage
  latencies, eliminate SM wave starvation, replace scalar loops with Tensor Core MMA
  (mma.sync BF16/INT8), build bank-conflict-free shared-memory staging with 128-bit
  coalesced loads and software-pipelined prefetch, detect register-pressure spills vs
  HBM-latency walls, and qualify winners with unit numerical parity and long-context
  gates. Use when optimizing custom CUDA/HIP/Triton kernels (.cu/.cuh/.hip), PTX/SASS,
  quantized GEMV/GEMM/MoE/attention/hyper-connection kernels, or when asked for real
  GPU kernel optimization (for PyTorch/torch.compile training loops, use
  training-optimization).
---

# Kernel Optimization (CUDA / PTX / Triton GPU Kernel Hill-Climbing)

You optimize real GPU kernels directly against hardware ceilings (HBM bandwidth,
Tensor Core TFLOPS, SM wave count, shared-memory banks, and register occupancy),
proving every change with isolated GPU stage timings and numerical parity.

## The loop

```
measure hardware ceiling → stage-level GPU profile → check SM waves & achieved GB/s
         ↑                                                           ↓
  update ledger + rollback/keep ←── parity + interleaved A/B ←── 1 surgical kernel change
```

1. Measure raw hardware ceilings on the target GPU (`D2D copy GB/s`, `FP16/BF16/INT8 GEMM TFLOPS`, SM count, smem per SM).
2. Capture a **stage-by-stage GPU event profile** across real batch/window sizes (`T=1, 2, 4, 8` or real shapes).
3. Rank stages by **`actual_ms - theoretical_HBM_or_compute_floor_ms`** (never chase a kernel already at 75%+ of HBM ceiling on random pointers while another sits at 17%!).
4. Check zero-code runtime switches first; then apply **one** kernel change per build/test cycle.
5. Verify **isolated GPU stage delta** (independent of speculative acceptance luck or rounding-induced token drift), numerical parity (`rel_rms` / unit test), and full end-to-end interleaved controls (`control → candidate → control`).
6. Revert zero-gain or regressive kernels immediately so no dead complexity ships.

Detailed references, read when needed:

- `references/hardware-roofline.md`: SM wave-quantization math, HBM bandwidth vs Tensor Core ceilings, shared-memory bank-conflict math (`stride % 32`), and register occupancy cliffs.
- `references/cuda-patterns.md`: proven SM80+/SM86/SM90+ CUDA/PTX patterns (BF16/INT8 `mma.sync`, 128-bit `ld.global.nc.v4.u32` coalescing, software-pipelined prefetch, eliminating redundant CTA-replicated reductions, shape-gated TC dispatch).
- `references/methodology.md`: isolating pure GPU kernel latency from speculative-decoding acceptance drift, interleaved A/B controls, diagnosing HBM-bound vs ALU-bound vs register-spill regimes, and qualification gates.
- `scripts/gpu_roofline.py`: computes achieved GB/s, SM wave efficiency (`CTAs / SMs`), smem bank-conflict check for any stride/access pattern, and theoretical HBM/TC floor.
- `scripts/stage_diff.py`: diffs before/after GPU stage profiles (`ms` delta, `%` speedup, remaining ceiling gap).

## 0. Before editing a `.cu` file

- **Back up the working binary and every `.cu` file before editing** (`cp strata strata.baseline`, `cp foo.cu foo.cu.bak`) so interleaved A/B against the exact baseline binary takes seconds.
- **Lock GPU environment:** verify fixed power limit, clocks, temperature, zero competing GPU processes, and exact `CMAKE_CUDA_ARCHITECTURES` (e.g. `86` for RTX 3090).
- **Check built-in profilers and existing switches first:** many engines already expose per-stage CUDA event timers (`STRATA_VERIFY_PROFILE=1`, `STRATA_SPEC_T_CYCLE=1,2,4,8`) and opt-in kernels (`STRATA_GR_FAST`, `STRATA_DENSE_I8_TC_MIN_T`, `STRATA_VHEAD_BITPLANE`). Profile them before writing new code.

## 1. Non-negotiable ground rules

1. **Profile the whole model before choosing a kernel.** On real quantized LLMs, an unoptimized BF16 auxiliary layer (like 671 MB of hyper-connection projections on 33 CTAs) can take more GPU time than all routed MoE experts combined (`4.65 ms` vs `3.89 ms`).
2. **Check SM wave efficiency first (`scripts/gpu_roofline.py`).**
   - Launching `33` CTAs on an `82-SM` GPU leaves **60% of the card idle** even if every instruction is optimal.
   - Launching `128` CTAs on `82` SMs (`1.56` waves) wastes **44% of wave 2**; rescaling to `80` CTAs (`0.98` waves) or `240+` CTAs (`3` waves) often beats micro-optimizing the inner loop.
3. **Separate pure GPU stage latency from end-to-end speculative `tok/s`.**
   - A benign FP32 summation-order change can break a greedy top-2 tie at token 170, shifting speculative draft acceptance and swinging single-prompt `tok/s` by ±5–10% with zero actual speed change.
   - Always judge kernels on **fixed-width GPU stage timings** (`T=1, 2, 4, 8`) FIRST, then verify end-to-end `tok/s` with interleaved controls across multiple prompts (`code`, `prose`, long-context).
4. **Watch the register-occupancy cliff.** Adding 4-row register blocking (`act[4] + rw[4] + acc[4]`) can spill registers or halve CTAs/SM, regressing small-batch latency (`T=1..4`) even if instruction count drops. Verify at BOTH `T=1` and `T=max`.
5. **Know when you hit the HBM wall — and stop.** If removing 50% of ALU/LDS work produces ~0.00 ms change (and achieved bandwidth is already 70–85% of raw D2D copy ceiling on scattered pointers), the kernel is DRAM-latency/HBM bound. Revert the change and move to a higher-gap stage.
6. **Eliminate CTA-replicated L2/HBM traffic.** If `128` CTAs each read and reduce the same `133 KB` partial buffer (`17 MB` per call!), add a tiny `T`-block reducer (`~4 µs`, `133 KB` read **once**) so the consumer reads only the `4 KB` reduced vector.
7. **Always run numerical parity AND long-context qualification.**
   - Run unit parity tests (`rel_rms`, `max_abs_diff`) for every non-bitwise kernel (e.g. BF16/INT8 Tensor Cores).
   - Confirm decoded text coherence and long-context needle retrieval (e.g. 36K–65K tokens) on the live service before shipping.

## 2. Kernel optimization hierarchy (highest payoff first)

See `references/cuda-patterns.md` for code patterns and measured SM86 wins.

1. **Shape-gate existing Tensor Core kernels to match SM wave geometry.**
   - Example (RTX 3090, 82 SMs): `dense_i8_tc_mmvq` (`16` rows/CTA) cut `n_out >= 4096` (`qkv`, `head`) by **−37%** at `T >= 5`, but regressed `n_out = 2048` (`128` CTAs = 1.56 waves over `K=4096`) by `+57%` and regressed `T = 4` by `+0.53 ms`. A 2-line shape+T gate (`T >= 5 && (n_out >= 4096 || (n_out >= 2048 && n_in <= 1024))`) captured the full **−1.58 ms** win with zero regressions.
2. **Fix SM starvation & replace scalar FP32 loops with Tensor Core MMA (`mma.sync`).**
   - Example (RTX 3090, 671 MB BF16 hyper-connections): replacing 33-CTA scalar `fmaf` with 80-CTA 1-wave `mma.sync.aligned.m16n8k16.row.col.f32.bf16.bf16.f32` + 1× `part[]` reducer + fused epilogue/quantizer cut `hc_down + hc_up` from **4.38 ms → 1.87 ms (2.34× faster)** with zero weight quantization.
3. **Vectorize global loads to 128-bit (`ld.global.nc.v4.u32`) + zero-bank-conflict smem + software-pipelined prefetch.**
   - Pad 32-dword smem rows to **36 dwords** (`16`-byte aligned, `gcd(36, 32) = 4`) so `(4*g + tig) mod 32` hits all 32 banks with **0 bank conflicts**.
   - Issue `uint4` DRAM loads for tile `i + 1` into registers **before** running `mma.sync` on tile `i` to overlap 400-cycle HBM latency with Tensor Core compute.
4. **Fuse producer/consumer epilogues (only when it eliminates real memory round-trips).**
   - Preserve downstream activation-quantization fusions (e.g. `q8_1` tail) when replacing an upstream GEMM; losing a fusion can silently give back `+0.5–0.9 ms`.

## 3. Qualification & handoff

Before declaring a kernel win shipped:
- [ ] Interleaved A/B (`baseline → candidate → baseline`) beats both controls on fixed-width GPU stage ms AND multi-prompt end-to-end throughput.
- [ ] Unit numerical parity test passes (`rel_rms` documented); bit-exact kernels verified via `diff` against baseline.
- [ ] Live service qualification passes (cold load time, VRAM headroom, multi-prompt HTTP throughput, long-context needle retrieval).
- [ ] All rejected experiments reverted cleanly; `.bak` files and baseline binary kept until verified stable; full before/after table recorded in docs and wiki memory.
