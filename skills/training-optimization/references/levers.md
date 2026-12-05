# Kernel Optimization Levers (Ordered by ROI)

Tags:
- **[G]**: general across PyTorch/CUDA/Triton workloads.
- **[S: stack]**: specific to a framework, model family, or GPU generation; check applicability.

Numbers are measured priors from real hill-climbs, not guarantees. Always re-measure on
your workload and hardware.

---

## Tier 1: Runtime hygiene & zero-code caches

- **[G] Persist `TORCHINDUCTOR_CACHE_DIR` and `TRITON_CACHE_DIR` across runs.**
  - Saves 15–90 s of one-time cold Triton/Inductor compilation on every cloud launch or
    restarted training job.
  - Keep separate directories per GPU architecture (`sm90`, `sm100`, `sm120`) and PyTorch
    version so stale caches do not mismatch.
- **[G] `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`.**
  - Prevents CUDA allocator fragmentation and surprise OOMs on dynamic aspect-ratio or
    variable sequence-length buckets.
- **[G] Match `torch.compile` mode to shape stability.**
  - Fixed shapes → `mode="reduce-overhead"` or `mode="max-autotune"` (CUDA graphs pay off).
  - Dynamic buckets (multiple image resolutions / variable seq lengths) → `mode="default"`
    or `mode="max-autotune-no-cudagraphs"`. CUDA graphs re-capture per shape and eat VRAM.
- **[G] Save checkpoints in training dtype (`--save_precision bf16`).**
  - When training in BF16, saving LoRA/adapter weights in BF16 instead of FP32 halves
    checkpoint size (`438.5 MiB → 219.3 MiB`), volume commit time, and download time with
    identical inference output (keep `alpha` / scalar metadata verbatim).

---

## Tier 2: Eliminate `torch.compile` graph breaks & host syncs (highest ROI)

- **[G] Hunt `.item()`, `.cpu()`, `.tolist()`, and data-dependent Python branches inside
  compiled `forward`/`backward`.**
  - Real win (B200, 30-epoch DiT LoRA, 28 transformer blocks): removing a single
    `seqlen.item()` trim inside `attention()` eliminated **28 graph breaks/step**, cutting
    steady-state step time **−23%** (`0.4109 → 0.3347 s/it`, exact BF16 math) and cold
    40-step compile wall **−35%** (`31 s → 20 s`).
  - Fix root causes by keeping sequence lengths / masks as plain Python `int`s or static
    tensor slices passed from outside the compiled graph.
- **[G] Audit with `scripts/audit_compile.py` (`TORCH_LOGS="graph_breaks,recompiles"`).**
  - Fix the top 1–2 repeating breaks inside per-layer loops first; a single break in a
    32-layer block multiplies by 32× per step.
  - Check **recompile count** alongside graph breaks: dynamic bucket shapes that trigger
    fresh recompiles every few steps kill throughput even with 0 graph breaks.
- **[G] Use `TORCHDYNAMO_CAPTURE_SCALAR_OUTPUTS=1` as a belt-and-suspenders aid** after
  eliminating explicit `.item()` calls—not as a substitute for fixing hot-loop syncs.

---

## Tier 3: Native fused ops & layout elimination

- **[G] Replace manual GQA/MQA KV expansion with native SDPA `enable_gqa=True` (PyTorch ≥ 2.5).**
  - Calling `k.repeat_interleave(groups, dim=1)` materializes a full-size KV copy on every
    layer in both forward and backward.
  - `F.scaled_dot_product_attention(q, k, v, enable_gqa=True)` handles grouped heads inside
    the FlashAttention/cuDNN kernel with zero extra KV memory traffic.
- **[G] Remove `[B, L, H, D] ↔ [B, H, L, D]` layout bounces.**
  - Many model implementations transpose into `[B, H, L, D]` for RoPE, transpose back to
    `[B, L, H, D]` to call a generic attention wrapper, which immediately transposes back to
    `[B, H, L, D]` for SDPA.
  - Keep `[B, H, L, D]` straight through RoPE → SDPA and do one transpose on output.
- **[G] Verify the active SDPA backend.**
  - On Hopper (SM 9.0) and Blackwell (SM 10.0), ensure FlashAttention / cuDNN SDPA dispatches
    rather than silent fallback to unfused math attention.
  - Use `torch.nn.attention.sdpa_kernel(...)` in micro-tests to confirm the fast backend
    accepts your exact `(dtype, head_dim, mask, enable_gqa)` tuple.
- **[G] Use `AdamW(fused=True)` on CUDA.**
  - Eliminates hundreds of per-parameter optimizer kernel launches. On 80–180 GB GPUs, full
    fused BF16/FP32 AdamW beats 8-bit AdamW (`bitsandbytes`) on step speed when LoRA
    optimizer state is small (<1 GB).

---

## Tier 4: VRAM-to-compute trades & low-precision GEMMs

- **[G] Disable gradient checkpointing when VRAM headroom allows.**
  - Removes ~33% redundant forward compute on every backward pass (frozen-base LoRA drops
    from `6P` to `4P` FLOPs). On H200 (141 GB) and B200 (180 GB), LoRA training at 1024px
    fits comfortably without gradient checkpointing.
- **[S: SM ≥ 8.9 (Ada/Hopper/Blackwell)] Pre-quantized FP8 frozen-base Linears (`torch._scaled_mm`).**
  - For LoRA / adapter training where base weights are frozen (`requires_grad=False`),
    only forward (`X @ W^T`) and input-grad (`dY @ W`) run—no `dW`.
  - Pre-quantize each frozen `nn.Linear` weight **once at load time** into two col-major
    `float8_e4m3fn` buffers (`w_fp8_t` for forward, `wt_fp8_t` for backward `dX`—combined
    VRAM equals the original BF16 weight!) and dispatch `torch._scaled_mm(..., use_fast_accum=True)`.
  - Measured win (B200, `bs=1`, 224 frozen SingleStreamBlock Linears): **+8.8% over
    already-patched BF16** (`0.3347 → 0.3076 s/it`, **+34% over baseline**, `avr_loss`
    `0.0723` vs `0.0715`).
  - **CRITICAL CLIFF — dynamic activation cast at larger batch sizes:** per-tensor dynamic
    FP8 activation quantization (`amax` reduction + elementwise cast on every forward &
    backward activation) scales with `B * L * D`. At `bs=2` on the exact same B200 model,
    `bs2_fp8` **regressed** vs BF16 `bs=2` (`0.6590 s/it` / `2.87 img/s` vs `0.6158 s/it` /
    `3.07 img/s`)! Always re-benchmark FP8 at your exact target `bs` and sequence length,
    and keep it opt-in.
- **[S: SM ≥ 10.0 (Blackwell)] MXFP8 (`torchao`) blockwise scaling.**
  - Solves tensor-wise dynamic range loss and offers native Blackwell 5th-gen Tensor Core
    MXFP8 (1×32 micro-scaling), typically 1.2–1.3× on large GEMMs. Verify PyTorch + `torchao`
    version stability before promoting to default (rowwise FP8 in `torch._scaled_mm` has
    historically had compile edge cases on some Blackwell builds).
- **[G] Batch size sweeps (`bs=2, 4, ...`).**
  - Only accept larger `bs` if:
    1. Bucket-accurate effective `samples/s` actually rises (watch odd-sized tail buckets!),
    2. Memory stays safely below OOM with headroom, and
    3. Training quality holds after adjusting LR / total steps.
  - On small datasets (e.g. 68 images across 6 buckets), `bs=2` BF16 gave only +2.7%
    effective `img/s` over `bs=1` `nogb_gqa` (`3.07` vs `2.99 img/s`) while cutting
    gradient updates per epoch nearly in half—often not worth changing training dynamics.

---

## Tier 5: Custom Triton / CUDA kernels (last resort)

Only enter Tier 5 after Tiers 1–4 plateau AND `torch.profiler` proves one op takes ≥10% of
total GPU time that Inductor cannot fuse:

1. Check if `torch.compile` already fuses the op cleanly (inspect generated Triton code via
   `TORCH_LOGS="output_code"`).
2. Write a tight numerical test against an FP64/FP32 reference covering every real shape
   `(M, N, K)`, non-power-of-2 tails, and both forward + backward gradients (`gradcheck` /
   relative error).
3. Benchmark with `triton.testing.do_bench` (CUDA events, L2 cache flush, warmup + median)
   BEFORE wiring into the full training loop.
4. Keep a clean fallback path for unsupported dtypes or GPU architectures.
