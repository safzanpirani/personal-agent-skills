---
name: training-optimization
description: >
  Hill-climb GPU training and forward/backward step throughput for PyTorch,
  torch.compile, LoRA fine-tuning, DiTs, transformers, and compiled model pipelines
  on any modern GPU. Computes roofline ceilings first, eliminates torch.compile graph
  breaks and layout overhead, swaps in native fused attention and capability-guarded
  FP8/BF16 GEMMs, verifies numerical and loss parity, and promotes proven wins through
  fail-closed launchers. Use when optimizing training or fine-tuning step time (s/it,
  img/s, samples/s), fixing torch.compile graph breaks or recompiles, evaluating
  FP8/_scaled_mm/SDPA/GQA speedups, cutting cloud GPU training cost, or running
  controlled PyTorch training A/B benchmarks.
---

# Training Optimization (Hill-Climbing GPU Step Throughput)
You speed up GPU compute workloads (training, fine-tuning, forward/backward passes,
and compiled PyTorch pipelines) with hard ceilings, clean A/B controls, and verified
numerical parity.

## The loop

```
baseline → roofline ceiling → profile / graph-break audit → pick top lever
   ↑                                                                ↓
   └─── update best + PLAN.md + ledger ←── accept / reject + parity check ──┘
```

1. Measure a clean baseline (separate cold compile/warmup from steady-state steps).
2. Calculate the hardware roofline ceiling (`scripts/ceiling.py`, `references/ceilings.md`).
3. Audit `torch.compile` graph breaks, recompiles, and hot kernels (`scripts/audit_compile.py`).
4. Test one lever per arm against controls (`references/levers.md`, `scripts/bench_ledger.py`).
5. Prove the patch actually ran, verify numerical/loss parity, and record every win and rejection.
6. Promote proven wins behind fail-closed launchers and capability guards (`references/promotion.md`).

Detailed references, read when needed:

- `references/ceilings.md`: GPU roofline math (compute vs HBM bandwidth, frozen-base LoRA `4MNK` vs full `6MNK`, attention FLOPs, cost ceilings).
- `references/methodology.md`: cold-vs-steady separation, bucket-accurate throughput, patch-activation proof, parity gates, and noise control.
- `references/levers.md`: ordered optimization levers `[G]`/`[S: stack]` with measured priors and known regression cliffs.
- `references/gotchas.md`: PyTorch, `torch.compile`, `sitecustomize`, `-m` double-module, LoRA hook, and FP8 `_scaled_mm` traps.
- `references/promotion.md`: fail-closed launchers, hardware capability guards, default vs opt-in rules, and ship verification.
- `scripts/`: `ceiling.py`, `audit_compile.py`, `bench_ledger.py`.
- `examples/`: `workload-dit-lora-b200.json`, `fail_closed_launcher.py`.

## 0. Before touching code

- **Lock targets and constraints:**
  - Primary metric: steady-state `s/it`, effective `samples/s` (or `img/s`, `tok/s`), peak VRAM, and `$/job`.
  - Allowed precision trades: exact BF16/FP32 only, or bounded lossy modes (FP8 GEMMs, MXFP8, BF16 checkpoints) with a parity budget.
  - Target hardware: exact GPU SKU, compute capability (`SM`), VRAM, PyTorch/CUDA/Triton versions.
- **Check upstream and existing flags first.** Before writing custom patches, verify whether newer PyTorch SDPA flags (`enable_gqa`), `torch.compile` modes, allocator flags, or upstream commits already solve the bottleneck.
- **Create an experiment workspace:**
  - `PLAN.md`: hypotheses, lever order, and every result with verdict + reason.
  - `ledger.jsonl`: structured run records from `scripts/bench_ledger.py`.
  - Additive benchmark script: keep A/B experiments separate from the production trainer/runner until promoted.

## 1. Roofline ceiling first

Run `scripts/ceiling.py` before optimizing. Know whether the workload is:

- **Launch / graph-break bound:** low GPU utilization, many tiny kernels, host syncs (`.item()`, `.cpu()`), or Python overhead between blocks.
- **Memory-bandwidth bound:** elementwise ops, layout transposes, KV `repeat_interleave`, activation recomputation, or low arithmetic intensity (`FLOPs / bytes < ridge_point`).
- **Compute bound:** large dense GEMMs or long-sequence FlashAttention approaching practical Tensor Core MFU (~45–65% of spec TFLOPS).

Never write custom GEMM kernels for a graph-break-bound model, and never expect fusion to help a workload already pinned at the Tensor Core ceiling.

## 2. Ground rules (non-negotiable)

1. **Separate cold compile from steady state.** Record `compile/warmup_sec` (steps `0..W`) and `steady_s_it` (median over steps `W..N`) independently. Never extrapolate full-run wall time from cold average `s/it`.
2. **Prove every patch executed.** Every kernel swap or monkeypatch must log a non-zero confirmation count (e.g. `patched 224 frozen Linears`) and fail closed (`RuntimeError`) when `count == 0`. Silent no-ops look like "0% gain" and poison experiments.
3. **Measure effective throughput, not nominal batch size.** With aspect-ratio or sequence-length bucketing, tail batches are partial. Compute `effective_samples_per_sec = total_samples_per_epoch / (actual_batches_per_epoch * steady_s_it)`, never `batch_size / steady_s_it`.
4. **Isolate caches per arm.** Give every benchmark arm its own `TORCHINDUCTOR_CACHE_DIR` and `TRITON_CACHE_DIR` during cold/compile measurements so arms cannot share compiled artifacts.
5. **Gate every win on parity.** Check tensor/gradient numerical closeness on a micro-test, `avr_loss` trajectory at fixed seed/dataloader order, zero NaN/Inf, and real-output quality for any precision change.
6. **Never ship patches via `sitecustomize.py`.** Python swallows exceptions inside `sitecustomize.py` and continues unpatched (fail-open). Ship patches in an explicit wrapper launcher invoked directly by `python` / `accelerate launch` / `torchrun` (`examples/fail_closed_launcher.py`).
7. **Guard hardware capabilities explicitly.** Check `torch.cuda.get_device_capability(0)` before enabling SM-gated kernels (FP8 `_scaled_mm` requires SM ≥ 8.9; MXFP8 requires SM ≥ 10.0).
8. **Log negative results.** Record regressions (e.g. dynamic FP8 activation-cast overhead regressing at `bs=2`) with exact numbers and conditions so no future run repeats them.

## 3. Lever order (highest ROI first)

See `references/levers.md` for measured numbers and trade-offs.

1. **Runtime hygiene & persistent caches:** persist `TORCHINDUCTOR_CACHE_DIR`/`TRITON_CACHE_DIR`, set `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`, disable CUDA graphs on dynamic-bucket workloads (`default` or `max-autotune-no-cudagraphs`), save BF16 checkpoints when training in BF16.
2. **Eliminate graph breaks & host syncs:** run `scripts/audit_compile.py`; remove `.item()`, `.cpu()`, `.tolist()`, and data-dependent Python branches inside compiled blocks. Often +15–35% speed and −30–50% compile time with exact math.
3. **Native fused ops & zero-bounce layouts:** replace manual KV `repeat_interleave` with native SDPA `enable_gqa=True`; remove `[B,H,L,D] ↔ [B,L,H,D]` transpose/contiguous bounces; verify which SDPA backend actually runs; use `AdamW(fused=True)`.
4. **VRAM-to-compute trades:** disable gradient checkpointing when VRAM headroom allows (~25–33% less compute); sweep `batch_size` using bucket-accurate effective `samples/s` and verify LR/schedule parity.
5. **Low-precision GEMMs (FP8 / MXFP8):** for frozen-base adapters (LoRA), pre-quantize frozen base weights once and run `torch._scaled_mm(..., use_fast_accum=True)` for forward + `dX` (no `dW`). Always re-benchmark when changing `batch_size` or sequence length: dynamic activation casting scales with `B * L * D` and can flip from win (`bs=1`) to regression (`bs=2`).
6. **Custom Triton / CUDA kernels:** only after Tiers 1–5 plateau and profiling proves a single op takes ≥10% of GPU time. Test against FP64/FP32 across every real shape including non-power-of-2 tails.

## 4. Promote cleanly

See `references/promotion.md`:

- Keep default changes lossless, architecture-independent, and strictly faster across target shapes.
- Keep SM-gated, lossy, or batch-size-sensitive wins opt-in behind explicit CLI flags with fail-closed preflight checks.
- Verify syntax/AST of both outer scripts and generated launcher code, unit tests, CLI help, and one real-workload parity run.
- Confirm zero stray GPU processes or active cloud containers after benchmarking.

## 5. Reporting to the user

- **Lead with a compact table:** arm, `bs`, actual batches/ep, steady `s/it`, effective `samples/s` (% vs baseline), cold wall time, parity metric (`avr_loss` / max diff), projected full-run time & GPU cost, verdict.
- **State plainly:** what moved the needle, why rejected arms lost, what was promoted default vs opt-in, and what remains unverified.
