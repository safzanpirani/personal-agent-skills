# Kernel Benchmarking Methodology & Qualification Gates

## 1. Never trust single-prompt speculative `tok/s` alone

In speculative decoding engines (MTP, DFlash2, EAGLE), changing FP32 summation order
(e.g. scalar → Tensor Core MMA) can flip a single greedy top-2 logit tie (difference ~1e-5)
at token 170. From token 170 onward the generated continuation changes, which shifts draft
acceptance rate by ±5–10% — completely masking or exaggerating a real kernel speedup!

**Mandatory two-tier measurement:**
1. **Tier A — Fixed-width GPU stage timings (`T=1, 2, 4, 8`):**
   Use a fixed-window cycle (`STRATA_SPEC_T_CYCLE=1,2,4,8 STRATA_VERIFY_PROFILE=1` or CUDA
   event timers around every stage) so every kernel runs on the **exact same window widths**
   with zero acceptance-rate confounding. Accept a kernel ONLY if it reduces target stage ms
   and total window ms without regressing other widths (`T=1` included!).
2. **Tier B — Interleaved end-to-end A/B controls (`baseline → candidate → baseline`):**
   Keep a backup copy of the exact baseline binary (`strata.baseline`) and run interleaved
   across multiple prompt kinds (`code`, `prose`, `thinking on/off`). Candidate must beat
   both neighbouring controls cleanly.

## 2. Diagnosing ALU-bound vs HBM-bound vs Register-Spill

| Symptom after a change | Diagnosis | Action |
|---|---|---|
| Stage ms drops sharply AND achieved GB/s rises toward D2D copy ceiling | Was compute / occupancy / launch bound | Keep and check next bottleneck |
| Removing 50% of ALU/LDS ops changes stage ms by < 1% (and achieved GB/s is 70%+) | HBM / DRAM-latency bound | Revert cleanly (avoid dead complexity), move to another stage |
| Faster at `T=8`, **slower** at `T=1..4` | Register pressure dropped CTAs/SM occupancy | Reduce register live-range (e.g. 4-row → 2-row), or gate by `T` |
| Faster at `n_out >= 4096`, **slower** at `n_out = 2048` | SM wave quantization (`128` CTAs on 82 SMs = 1.56 waves) | Add shape gate or Split-K for small `n_out` |
| Works at `T=1`, blows up 10× at `T=4..8` | Pruning/survivor explosion or smem/L2 thrash | Reject or cap `T` |

## 3. Four-level correctness & qualification gate

Before deploying a custom CUDA kernel to a live engine:

1. **Unit numerical parity:** run the kernel's unit test (`dense_i8_tc_test`, `gr_parity`,
   or custom FP32 reference check) across `T = 1..max_T` and verify `rel_rms` (≤ 1e-6 for
   exact INT8 TC, ≤ 1e-3 for BF16 activation MMA) or bit-exact `diff` for lossless rewrites.
2. **Decoded output sanity:** decode and read the generated code/prose to confirm zero
   garbling, repetition loops, or NaN collapse.
3. **Live service qualification:** restart the actual systemd/serving unit (which may have
   different limits such as `LimitMEMLOCK=infinity`, warm CUDA graphs, and conversation cache),
   verify `/health`, VRAM headroom, and multi-prompt HTTP throughput.
4. **Long-context needle retrieval:** run a 32K–65K context needle test (`FOUND=True`, exact
   code match, zero unexpected expert evictions) to prove KV/attention/prefill stability.
