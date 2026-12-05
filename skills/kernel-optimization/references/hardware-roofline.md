# Hardware Roofline, SM Wave Efficiency, and Shared-Memory Bank Math

## 1. Always measure hardware ceilings first

Before optimizing any kernel, measure two empirical ceilings on the exact target GPU at
its live power limit and clocks:

1. **D2D Copy Bandwidth (`GB/s`):** e.g. RTX 3090 @ 297 W (+140/+1600 NVML) = **860.9 GB/s**
   (92% of 936 GB/s brochure spec).
2. **Large GEMM Peak (`TFLOPS`):** e.g. RTX 3090 FP16 = **136.2 TFLOPS** (`8192³`).

Then for every stage in your profile, compute:

$$\text{HBM floor (ms)} = \frac{\text{total bytes read + written (MB)}}{\text{measured D2D copy GB/s}}$$
$$\text{Achieved \% of HBM ceiling} = \frac{\text{HBM floor}}{\text{measured stage ms}} \times 100\%$$

**Prioritization rule:**
- **< 35% of HBM ceiling:** huge kernel opportunity (SM starvation, scalar compute bottleneck,
  uncoalesced loads, redundant reads, or missing Tensor Core MMA). Attack FIRST!
- **35% – 65% of HBM ceiling:** solid optimization headroom (wave-tail fixes, 128-bit `uint4`
  vectorization, software-pipelined prefetch, eliminating redundant CTA reductions).
- **> 70–80% of HBM ceiling on scattered/random pointers (e.g. routed MoE experts):** near
  the physical DRAM-latency wall. ALU/LDS micro-optimizations will yield ~0% and risk
  register-spill regressions. Stop and move to another stage.

## 2. SM wave quantization (the silent 40–60% tax)

A GPU with $S$ SMs (e.g. RTX 3090: $S = 82$, H100: $S = 132$, B200: $S = 148$) schedules
CTAs in discrete waves of $W_{\text{wave}} = S \times \text{CTAs\_per\_SM}$.

$$\text{Wave Efficiency} = \frac{N_{\text{CTA}}}{\lceil N_{\text{CTA}} / W_{\text{wave}} \rceil \times W_{\text{wave}}}$$

Real measured examples on RTX 3090 ($S = 82$):
- **`33` CTAs (`hc_down` baseline):** `33 / 82` = **40% SM utilization** (49 SMs sit 100% idle!).
- **`128` CTAs (`dense_i8_tc` on `n_out=2048`):** at 1 CTA/wave = `1.56` waves → wave 2 uses
  only `46 / 82` SMs (**56% wave-2 efficiency** → regressed `+57%` over `native_mmvq`!).
- **`80` CTAs (`hc_down` v3, 64 rows/CTA × 16 K-chunks):** `80 / 82` = **97.6% 1-wave fit**!

Use `scripts/gpu_roofline.py --sms 82 --ctas 80` to check wave efficiency before choosing
tile sizes (`rows_per_cta`, `K_split`).

## 3. Shared-memory bank-conflict math (32 banks × 4 bytes)

On NVIDIA GPUs, shared memory has **32 banks of 4-byte (`uint32_t`) words**:
bank index of `uint32_t` word `addr` is `addr % 32`.

When an `mma.sync.m16n8k16` warp (`lane = g * 4 + tig`, $g \in [0..7]$, $\text{tig} \in [0..3]$)
reads row `g` at column `u0 + tig` from `uint32_t s_w[16][STRIDE]`:
- If `STRIDE = 32` (power of 2): `bank = (g * 32 + u0 + tig) % 32 = (u0 + tig) % 32` →
  all 8 values of `g` collide on the **same bank** (**8-way bank conflict**!!).
- If **`STRIDE = 36`** (`32 + 4` dwords = `144` bytes, still **16-byte aligned** for `uint4`
  stores!): `bank = (g * 36 + u0 + tig) % 32 = (u0 + 4*g + tig) % 32`.
  Since `4*g + tig` takes every value `0..31` exactly once for $g \in [0..7], \text{tig} \in [0..3]$,
  all 32 lanes hit **32 distinct banks = 0 bank conflicts**!

Verify any stride/access pattern with `scripts/gpu_roofline.py --check-banks`.

## 4. Register occupancy & spill cliffs

On SM86 (RTX 3090), each SM has **65,536 32-bit registers** across max **1,536 threads**
(48 warps/SM). For `256`-thread CTAs (8 warps/CTA):
- `≤ 32 regs/thread` → 6 CTAs/SM (48 warps, 100% max occupancy)
- `≤ 40 regs/thread` → 5 CTAs/SM (40 warps)
- `≤ 64 regs/thread` → 4 CTAs/SM (32 warps)
- `> 64 regs/thread` → drops to **3 or 2 CTAs/SM** (16–24 warps) and risks local-memory spills!

Inspect register counts with `nvcc --ptxas-options=-v` (or `cuobjdump --dump-resource-usage`).
Never guess whether 4-row register blocking fits without checking `T=1` latency!
