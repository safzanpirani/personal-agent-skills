# Proven CUDA / PTX Kernel Optimization Patterns

All patterns below were validated on live SM86 (RTX 3090) workloads with measured stage
timings and parity tests.

## 1. Native BF16 Tensor Core MMA (`mma.sync.aligned.m16n8k16`) for small-batch GEMM (`T = 1..8`)

Scalar FP32 `fmaf` loops unpacking BF16 weights (`unpack8` + 8 `fmaf` per token) saturate
CUDA cores long before HBM bandwidth at `T = 4..8`. On SM80+, a single warp executes a
`16 × 8 × 16` BF16→FP32 matrix multiply in one instruction:

```cpp
__device__ __forceinline__ void mma_bf16_m16n8k16(
    float (&d)[4], uint32_t a0, uint32_t a1, uint32_t a2, uint32_t a3,
    uint32_t b0, uint32_t b1) {
    asm volatile(
        "mma.sync.aligned.m16n8k16.row.col.f32.bf16.bf16.f32 "
        "{%0, %1, %2, %3}, {%4, %5, %6, %7}, {%8, %9}, {%0, %1, %2, %3};\n"
        : "+f"(d[0]), "+f"(d[1]), "+f"(d[2]), "+f"(d[3])
        : "r"(a0), "r"(a1), "r"(a2), "r"(a3), "r"(b0), "r"(b1));
}
```

Fragment mapping (`g = lane >> 2` in `0..7`, `tig = lane & 3` in `0..3`):
- `a0, a2`: row `g`, cols `[2*tig..2*tig+1]` and `[8+2*tig..8+2*tig+1]`
- `a1, a3`: row `8 + g`, same cols
- `b0, b1`: token `g` (`0u` if `g >= T`), same cols
- Outputs: `d[0] = (g, 2*tig)`, `d[1] = (g, 2*tig+1)`, `d[2] = (8+g, 2*tig)`, `d[3] = (8+g, 2*tig+1)`.

**Measured win (RTX 3090, 671 MB BF16 hyper-connections, `T=8`):**
`4.38 ms → 1.87 ms` (**2.34× faster** with 100% native BF16 weights, zero weight quantization).

## 2. 128-bit coalesced `ldg_v4` + software-pipelined prefetch + zero-bank-conflict smem

Instead of issuing scalar 32-bit loads directly into MMA (4× LDG instructions, stalled on
DRAM every iteration):

```cpp
__device__ __forceinline__ uint4 ldg_v4(const uint4* p) {
    uint4 v;
    asm volatile("ld.global.nc.v4.u32 {%0,%1,%2,%3}, [%4];"
                 : "=r"(v.x), "=r"(v.y), "=r"(v.z), "=r"(v.w) : "l"(p));
    return v;
}
```

1. Stage 16 rows × 64 BF16 (`128 B/row = 8 uint4s`) per warp via `ld_r = lane >> 3` (`0..3`),
   `ld_v = lane & 7` (`0..7`) — 4 `ldg_v4` loads per thread, 100% 128-byte coalesced.
2. Store into `__shared__ alignas(16) uint32_t s_w[WARPS][16][36]` (36-dword stride = 0 bank conflicts).
3. **Software pipeline:** issue `pref[0..3] = ldg_v4(...)` for tile `t + 1` **before** running
   `mma` on tile `t` (and issue stage-0 `pref` before loading activations into smem!).

**Measured win (RTX 3090, `hc_up`):** `1.21 ms → 0.785 ms` (**−35%** on top of already-TC v1!).

## 3. Eliminate CTA-replicated reduction traffic with a tiny `T`-block reducer

When a split-K producer writes `part[T][NKC][ROWS]` (e.g. `8 × 16 × 260 × 4 B = 133 KB`)
and `128` downstream CTAs each reduce `part[]` locally to build `lo[T][ROWS]`, the consumer
reads **`128 × 133 KB = 17 MB`** per call (often bigger than the weight matrix!).

Inserting one tiny `T`-block kernel (`gr_part_reduce<<<T, 256>>>`, ~4 µs) reads `part[]`
**once** (`133 KB`) and writes `lo[T][ROWS]` (`8 KB`), so all 128 consumer CTAs read only
L2-hot `lo[]`.

**Measured win:** saved `−0.34 ms` in `hc_up` alone (net `−0.25 ms` across the pair).

## 4. Shape- and batch-gated Tensor Core dispatch

Tensor Core kernels have fixed CTA tile shapes (e.g. `16` output rows × `8` tokens).
They crush scalar/dp4a MMVQ when `T` fills the N-tile (`T >= 5`) AND `n_out` fills SM waves
(`n_out >= 4096` → ≥256 CTAs on 82 SMs), but **regress** when:
- `T` is small (`T <= 4`: half the N-tile is wasted, scalar MMVQ wins by `−0.53 ms`), OR
- `n_out` is small over long `K` (`n_out = 2048, K = 4096`: `128` CTAs = 1.56 waves on 82 SMs,
  regressed `+0.46 ms`).

**Rule:** always gate TC dispatch on **both** `T >= min_t` AND `shape_ok(n_in, n_out)`,
measured per architecture (`sm_86`, `sm_89`, `sm_120`).

## 5. Known traps to reject quickly

- **2-stage approximate-bound pruning (`vhead_bitplane` on `Q6_K`):** works when residual
  bounds are tight, but on real `Q6_K` weights Stage-2 survivors exploded at `T=4..8`
  (`0.86 ms → 22.1 ms`!). Always benchmark across `T = 1, 2, 4, 8`, never `T = 1` alone.
- **4-row register blocking on already HBM-bound quantized GEMV:** increased register count
  enough to drop occupancy at `T=1..4` (`+0.10..0.20 ms` regression). Always check `T=1`!
