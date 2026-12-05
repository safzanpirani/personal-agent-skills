# GPU Roofline & Step-Time Ceilings

Compute the theoretical floor before writing optimization code. A 30-second roofline
check prevents wasting hours optimizing a kernel that already sits at 90% of its limit
or represents 2% of step time.

## 1. The two hardware limits

Every GPU kernel hits one of three ceilings:

1. **Compute ceiling (TFLOPS):** `FLOPs / (peak_TFLOPS * practical_MFU)`.
   - Practical sustained MFU on real neural workloads is typically **45–65%** of dense
     Tensor Core peak (lower for small `M` or dynamic shapes).
2. **Memory-bandwidth ceiling (TB/s):** `bytes_moved / measured_HBM_BW`.
   - Includes weight reads, activation reads/writes, attention reads/writes, and
     optimizer state reads/writes.
3. **Host / launch / sync ceiling:** Python dispatch, `.item()` device-to-host syncs,
   and `torch.compile` graph breaks.
   - Dominates whenever GPU utilization fluctuates or step time exceeds both roofline
     floors by >2×.

The **ridge point** is `peak_TFLOPS / HBM_TB_per_sec` (FLOPs per byte):

| GPU | HBM BW (TB/s) | BF16 Peak (TFLOPS) | FP8 Peak (TFLOPS) | BF16 Ridge (FLOP/B) | FP8 Ridge (FLOP/B) |
|---|---:|---:|---:|---:|---:|
| RTX 3090 | 0.936 | 142 | n/a | 152 | n/a |
| RTX 4090 | 1.008 | 330 | 660 | 327 | 655 |
| H100 SXM | 3.35 | 989 | 1,979 | 295 | 591 |
| H200 SXM | 4.80 | 989 | 1,979 | 206 | 412 |
| RTX PRO 6000 (Blackwell) | 1.80 | ~504 | ~1,008 | ~280 | ~560 |
| B200 SXM | 8.00 | 2,250 | 4,500 | 281 | 563 |

*(Dense Tensor Core figures without 2:4 sparsity. Always measure actual GEMM TFLOPS and
HBM copy GB/s on the target box when exact headroom matters.)*

When a GEMM has shape `(M, K) @ (K, N)` with `b` bytes per element:

$$\text{Arithmetic Intensity} = \frac{2 M N K}{b (M K + K N + M N)}$$

- Small `M` (e.g., `bs=1` with short sequence length) pushes GEMMs **below** the ridge
  point: they become **weight-bandwidth bound**.
- Cutting weight bytes in half (BF16 → FP8) helps **both** regimes: 2× fewer weight bytes
  when bandwidth-bound, and 2× Tensor Core throughput when compute-bound—**provided**
  dynamic activation-quantization overhead does not eat the win!

## 2. Step FLOPs: Full Training vs Frozen-Base LoRA

Do not use the `6 * P * T` LLM full-training rule blindly for LoRA or DiTs:

| Mode | Forward GEMMs | Backward `dX` | Backward `dW` | Total Linear FLOPs / token |
|---|---:|---:|---:|---:|
| Inference / eval | `2P` | 0 | 0 | **`2P`** |
| **Frozen-base LoRA** (`grad_ckpt=off`) | `2P` | `2P` | `~0` (adapters only) | **`4P`** |
| **Frozen-base LoRA** (`grad_ckpt=on`) | `4P` (recompute) | `2P` | `~0` | **`6P`** |
| Full-parameter training (`grad_ckpt=off`) | `2P` | `2P` | `2P` | **`6P`** |
| Full-parameter training (`grad_ckpt=on`) | `4P` | `2P` | `2P` | **`8P`** |

Where `P` = active linear parameters traversed per token (and `T = B * L` tokens/step).

Key insight:
- Turning **off** gradient checkpointing on large-VRAM GPUs (H200/B200) drops frozen-base
  LoRA compute from `6P` to `4P` (**−33% theoretical FLOPs**) immediately!
- Frozen base weights need **no `dW`**, so pre-quantized FP8 weights only require `W^T`
  (forward) and `W` (backward `dX`), making custom FP8 frozen Linears dramatically simpler
  and cleaner than full-training FP8.

## 3. Attention FLOPs & HBM Traffic

For self-attention over sequence length `L` across `H` heads, head dim `D`, `N_layers`,
batch size `B`:

- Forward attention matmuls (`QK^T` + `PV`): `4 * B * N_layers * H * L^2 * D` FLOPs.
- Backward attention (FlashAttention recompute): `~2.5×` forward = `10 * B * N_layers * H * L^2 * D` FLOPs.
- Total train attention FLOPs ≈ `14 * B * N_layers * H * L^2 * D`.

And watch **avoidable attention HBM traffic**:
- Manual GQA `K.repeat_interleave(groups)` + `V.repeat_interleave(groups)` allocates and
  streams `(groups - 1) * 2 * B * H_kv * L * D * b` extra bytes per layer on forward AND
  backward. Native SDPA `enable_gqa=True` eliminates 100% of that allocation and traffic.
- Transposing `[B, L, H, D] → [B, H, L, D].contiguous()` before SDPA and back afterwards
  triggers two full-tensor copies per block per step.

## 4. Worked example (`scripts/ceiling.py`)

Run:

```bash
python3 scripts/ceiling.py examples/workload-dit-lora-b200.json
```

Use the output to compare your measured `steady_s_it` against:
1. The **BF16 compute floor** (at 50% practical MFU),
2. The **BF16 weight+activation HBM floor**,
3. The **FP8 frozen-base floor**, and
4. The **projected job cost (`$/job`)** across candidate GPUs (comparing H100 vs H200 vs B200
   price-performance, not just wall speed!).
