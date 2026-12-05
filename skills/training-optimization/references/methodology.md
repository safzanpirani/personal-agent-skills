# Measurement Methodology & Parity Gates

Most false "speedups" and false "rejections" in GPU kernel optimization come from
measurement bugs: mixing compile time into steady-state `s/it`, assuming nominal batch
size on bucketed datasets, or timing a monkeypatch that silently never ran.

## 1. Always split cold compile from steady state

A compiled PyTorch run has three distinct phases:

1. **Setup / cache phase:** model load, dataset latent/text-encoder caching, initial weight
   quantization. Record as `setup_sec`.
2. **Compile & allocator warmup (`steps 0..W`):** Inductor tracing, Triton kernel
   autotuning, and CUDA allocator segment growth. Typically `W = 10–15` steps (higher when
   many distinct bucket shapes trigger separate compilations).
3. **Steady state (`steps W..N`):** use the **median** step time across `[W..N]` (plus
   IQR / p90 to spot dynamic-shape jitter or thermal throttling).

Project full-run wall time as:

$$\text{proj\_sec} = \text{setup\_sec} + \text{warmup\_wall\_sec} + \max(0, N_{\text{total}} - W) \times \text{steady\_s\_it}$$

Never compute `total_wall_sec / steps * N_total` on a short 30–50 step micro-benchmark:
compile overhead gets multiplied by 50× and distorts every GPU comparison.

## 2. Bucket-accurate effective throughput

When training with aspect-ratio or sequence-length bucketing, **never** report
`batch_size / steady_s_it` as `samples/s` (or `img/s`):

- Example: 68 images distributed across 6 aspect buckets at `bs=2` produces **36 batches
  per epoch** (two odd-sized buckets leave 1-image tail batches), not `68 / 2 = 34`.
- True effective batch size is `68 / 36 = 1.889`, not `2.0`.
- Always read the actual `batches_per_epoch` from the dataloader/bucket log (or compute
  `sum(ceil(n_i / bs))` across buckets) and report:

$$\text{effective\_samples\_per\_sec} = \frac{\text{total\_samples\_per\_epoch}}{\text{actual\_batches\_per\_epoch} \times \text{steady\_s\_it}}$$

This caught a 5.6% throughput inflation when comparing `bs=2` vs `bs=1` on bucketed DiT
datasets.

## 3. Prove the patch actually executed

A benchmark arm whose kernel patch silently failed to attach looks identical to baseline
and leads you to falsely reject a real +10–30% optimization.

**Mandatory proof protocol:**

1. Every runtime patch must log an unambiguous structured line with an exact count:
   - Good: `[PATCH] Quantized 224 frozen SingleStreamBlock Linears to FP8 (_scaled_mm)`
   - Bad: `[PATCH] Enabled FP8 mode` (logs even if 0 layers were wrapped!)
2. Assert `replaced > 0` (or the expected layer count) inside the patch function and raise
   `RuntimeError` if `0`.
3. Confirm in the captured run log that the proof line appeared **before** step 1.
4. For SDPA / FlashAttention changes, verify the actual dispatched kernel via
   `torch.profiler` or `TORCH_LOGS="perf_hints"` (PyTorch silently falls back to math
   SDPA when masks/dtypes/head-dims mismatch!).

## 4. Cache isolation & noise control

- **Cold/compile A/Bs:** point each arm at a fresh, arm-specific scratch directory for
  `TORCHINDUCTOR_CACHE_DIR` and `TRITON_CACHE_DIR`. Otherwise Arm 2 reuses Arm 1's
  compiled Triton kernels and reports artificially lower compile time.
- **Warm A/Bs:** warm up identically or pre-populate caches per arm, then measure median
  steady-state `s/it` over ≥25 steady steps.
- **Single-GPU local benchmarking:** interleave `control → candidate → control` (A-B-A)
  so thermal drift, clock boost decay, or host background load cannot masquerade as a
  kernel win. Accept only when candidate beats both neighbouring controls cleanly above
  the noise floor (typically >2–3%).
- **Cloud parallel A/Bs:** spawn all arms concurrently on the exact same GPU SKU and image
  digest, record `torch.cuda.get_device_name(0)` per arm, and verify zero failed arms
  (exit nonzero if any arm errors or reports `ok=False`).

## 5. Numerical & training parity gates

Speed without numerical fidelity is a bug. Gate every accepted lever at the right level:

| Lever class | Required parity gate |
|---|---|
| Exact graph-break removal / native GQA / layout cleanup | Forward+backward tensor `max_abs_diff` / cosine sim > 0.9999 vs eager baseline; identical seed step-N `avr_loss` within BF16 accumulation noise (~±0.002). |
| Precision reduction (FP8 frozen GEMM, MXFP8, INT8) | Micro-test forward + `dX` + adapter `dW` vs BF16 reference across real shapes; zero NaN/Inf; step-N `avr_loss` tracks baseline (e.g. `0.0723` vs `0.0715`); downstream eval/sample quality eye-checked before promoting default. |
| Batch-size / grad-accum / optimizer change | Matched epoch/sample budget eval (not just step-40 loss); verify LR scaling and convergence quality. |
| Checkpoint save precision (`fp32 → bf16`) | Compare inference outputs (pixel diff / cosine / eval score) between fp32 and bf16 checkpoint at matched seed; confirm metadata and scaling keys (`alpha`, etc.) preserved verbatim. |

## 6. Standardized ledger (`scripts/bench_ledger.py`)

Record every arm—wins AND rejections—into `ledger.jsonl` with:
`arm`, `gpu`, `batch_size`, `batches_per_epoch`, `total_samples`, `warmup_steps`,
`steady_s_it`, `iqr_s_it`, `effective_samples_per_sec`, `cold_wall_sec`, `graph_breaks`,
`peak_vram_gb`, `avr_loss`, `proj_full_min`, `proj_gpu_usd`, `status`, `notes`.
