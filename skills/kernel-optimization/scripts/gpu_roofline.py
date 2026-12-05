#!/usr/bin/env python3
"""GPU kernel roofline, SM wave-efficiency, and shared-memory bank-conflict analyzer.

Examples:
  # Check SM wave efficiency and achieved HBM bandwidth for a kernel stage:
  python3 gpu_roofline.py --gpu RTX_3090 --bytes-mb 671.1 --measured-ms 1.87 --ctas 80

  # Verify zero shared-memory bank conflicts for mma.m16n8k16 reading uint32_t s_w[16][STRIDE]:
  python3 gpu_roofline.py --check-banks --stride 36 --pattern mma16x8
"""

from __future__ import annotations

import argparse
import math
import sys
from collections import Counter

GPUS: dict[str, dict[str, float]] = {
    "RTX_3090": {"sms": 82, "copy_gbs": 860.9, "bf16_tflops": 142.0, "smem_kb": 100.0},
    "RTX_4090": {"sms": 128, "copy_gbs": 920.0, "bf16_tflops": 330.0, "smem_kb": 100.0},
    "RTX_PRO_6000": {"sms": 188, "copy_gbs": 1650.0, "bf16_tflops": 504.0, "smem_kb": 100.0},
    "H100": {"sms": 132, "copy_gbs": 3000.0, "bf16_tflops": 989.0, "smem_kb": 228.0},
    "H200": {"sms": 132, "copy_gbs": 4300.0, "bf16_tflops": 989.0, "smem_kb": 228.0},
    "B200": {"sms": 148, "copy_gbs": 7200.0, "bf16_tflops": 2250.0, "smem_kb": 228.0},
}


def check_banks(stride: int, pattern: str) -> int:
    banks: Counter[int] = Counter()
    if pattern == "mma16x8":
        # lane = g*4 + tig (g in 0..7, tig in 0..3), reading s_w[g][tig]
        for lane in range(32):
            g, tig = lane >> 2, lane & 3
            banks[(g * stride + tig) % 32] += 1
    elif pattern == "col":
        # 32 lanes reading column 0 of consecutive rows
        for lane in range(32):
            banks[(lane * stride) % 32] += 1
    else:
        raise SystemExit(f"Unknown pattern {pattern!r}; choose mma16x8 or col")

    max_way = max(banks.values())
    distinct = len(banks)
    print(f"pattern={pattern} stride={stride} dwords ({stride*4} B, 16B-aligned={(stride*4)%16==0})")
    print(f"distinct_banks={distinct}/32  max_conflict={max_way}-way  status={'ZERO CONFLICTS' if max_way == 1 else 'CONFLICT'}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--gpu", default="RTX_3090", choices=sorted(GPUS))
    p.add_argument("--sms", type=int, default=0, help="Override SM count")
    p.add_argument("--copy-gbs", type=float, default=0.0, help="Override measured D2D copy GB/s")
    p.add_argument("--bytes-mb", type=float, default=0.0, help="Total HBM bytes read+written in MB (1e6)")
    p.add_argument("--measured-ms", type=float, default=0.0, help="Measured GPU stage time in ms")
    p.add_argument("--ctas", type=int, default=0, help="Total CTAs launched")
    p.add_argument("--ctas-per-sm", type=int, default=1, help="Concurrent CTAs resident per SM")
    p.add_argument("--check-banks", action="store_true", help="Run shared-memory 32-bank conflict check")
    p.add_argument("--stride", type=int, default=36, help="Row stride in 32-bit words (dwords)")
    p.add_argument("--pattern", default="mma16x8", choices=["mma16x8", "col"])
    args = p.parse_args()

    if args.check_banks:
        return check_banks(args.stride, args.pattern)

    spec = GPUS[args.gpu]
    sms = args.sms or int(spec["sms"])
    copy_gbs = args.copy_gbs or spec["copy_gbs"]
    print(f"GPU: {args.gpu} | SMs={sms} | measured D2D copy ceiling={copy_gbs:.1f} GB/s")

    if args.bytes_mb > 0:
        hbm_floor_ms = args.bytes_mb / copy_gbs
        print(f"HBM traffic={args.bytes_mb:.2f} MB -> theoretical HBM floor = {hbm_floor_ms:.3f} ms")
        if args.measured_ms > 0:
            ach_gbs = args.bytes_mb / args.measured_ms
            pct = (ach_gbs / copy_gbs) * 100.0
            gap_ms = args.measured_ms - hbm_floor_ms
            regime = (
                "HUGE KERNEL HEADROOM (<35%)" if pct < 35 else
                "OPTIMIZABLE (35-70%)" if pct < 70 else
                "NEAR HBM WALL (>=70%)"
            )
            print(f"Measured={args.measured_ms:.3f} ms -> achieved={ach_gbs:.1f} GB/s ({pct:.1f}% of ceiling, gap={gap_ms:+.3f} ms) [{regime}]")

    if args.ctas > 0:
        per_wave = sms * max(1, args.ctas_per_sm)
        waves = math.ceil(args.ctas / per_wave)
        eff = (args.ctas / (waves * per_wave)) * 100.0
        tail = args.ctas % per_wave or per_wave
        print(f"Grid={args.ctas} CTAs | wave_cap={per_wave} ({args.ctas_per_sm}/SM) -> {waves} wave(s), last_wave={tail}/{per_wave}, wave_eff={eff:.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
