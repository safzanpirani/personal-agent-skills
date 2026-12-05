#!/usr/bin/env python3
"""GPU roofline and step-time ceiling calculator for training and forward/backward workloads.

Usage:
  python3 ceiling.py examples/workload-dit-lora-b200.json
  python3 ceiling.py workload.json --gpus H100,H200,B200 --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Dense Tensor Core peaks (without 2:4 sparsity) and reference cloud GPU rates (USD/s).
GPU_PRESETS: dict[str, dict[str, float | None]] = {
    "RTX_3090": {"hbm_tb_s": 0.936, "bf16_tflops": 142.0, "fp8_tflops": None, "usd_per_sec": 0.0},
    "RTX_4090": {"hbm_tb_s": 1.008, "bf16_tflops": 330.0, "fp8_tflops": 660.0, "usd_per_sec": 0.0},
    "A100_80GB": {"hbm_tb_s": 2.039, "bf16_tflops": 312.0, "fp8_tflops": None, "usd_per_sec": 0.000694},
    "H100": {"hbm_tb_s": 3.35, "bf16_tflops": 989.0, "fp8_tflops": 1979.0, "usd_per_sec": 0.001192},
    "H200": {"hbm_tb_s": 4.80, "bf16_tflops": 989.0, "fp8_tflops": 1979.0, "usd_per_sec": 0.001386},
    "RTX_PRO_6000": {"hbm_tb_s": 1.80, "bf16_tflops": 504.0, "fp8_tflops": 1008.0, "usd_per_sec": 0.000694},
    "B200": {"hbm_tb_s": 8.00, "bf16_tflops": 2250.0, "fp8_tflops": 4500.0, "usd_per_sec": 0.002081},
}


def _linear_flop_multiplier(mode: str, grad_checkpointing: bool) -> float:
    if mode == "inference":
        return 2.0
    if mode == "frozen_lora":
        return 6.0 if grad_checkpointing else 4.0
    if mode == "full_train":
        return 8.0 if grad_checkpointing else 6.0
    raise ValueError(f"Unknown mode {mode!r}; expected inference, frozen_lora, or full_train")


def _weight_passes(mode: str, grad_checkpointing: bool) -> float:
    if mode == "inference":
        return 1.0
    if mode == "frozen_lora":
        return 3.0 if grad_checkpointing else 2.0
    return 3.0 if grad_checkpointing else 2.0


def _attention_flop_multiplier(mode: str, grad_checkpointing: bool) -> float:
    if mode == "inference":
        return 4.0
    # FlashAttention forward (4) + backward recompute (~10), plus extra forward if checkpointed.
    return 18.0 if grad_checkpointing else 14.0


def analyze_gpu(w: dict[str, Any], gpu_name: str, spec: dict[str, float | None]) -> dict[str, Any]:
    mode = w.get("mode", "frozen_lora")
    gc = bool(w.get("grad_checkpointing", False))
    mfu = float(w.get("practical_mfu", 0.50))
    bw_eff = float(w.get("practical_bw_eff", 0.75))

    active_params = float(w["active_params_b"]) * 1e9
    batch_size = int(w.get("batch_size", 1))
    seq_len = int(w["seq_len"])
    tokens_per_step = batch_size * seq_len

    attn_layers = int(w.get("attn_layers", 0))
    attn_heads = int(w.get("attn_heads", 0))
    head_dim = int(w.get("head_dim", 0))
    hidden_dim = int(w.get("hidden_dim", attn_heads * head_dim))

    lin_flops = _linear_flop_multiplier(mode, gc) * active_params * tokens_per_step
    attn_flops = _attention_flop_multiplier(mode, gc) * batch_size * attn_layers * attn_heads * (seq_len**2) * head_dim
    extra_flops = float(w.get("extra_flops_per_step", 0.0))
    total_flops = lin_flops + attn_flops + extra_flops

    # Approximate HBM bytes moved per step: weight reads across passes + layer activation traffic.
    w_passes = _weight_passes(mode, gc)
    act_factor = 4.0 if mode == "inference" else (12.0 if gc else 8.0)
    act_bytes_bf16 = act_factor * attn_layers * tokens_per_step * hidden_dim * 2.0

    hbm_bw = float(spec["hbm_tb_s"]) * 1e12 * bw_eff
    bf16_compute = float(spec["bf16_tflops"]) * 1e12 * mfu

    bf16_bytes = w_passes * active_params * 2.0 + act_bytes_bf16
    bf16_compute_s = total_flops / bf16_compute
    bf16_bw_s = bf16_bytes / hbm_bw
    bf16_floor_s = max(bf16_compute_s, bf16_bw_s)
    bf16_ai = total_flops / bf16_bytes
    bf16_ridge = (float(spec["bf16_tflops"]) * mfu) / (float(spec["hbm_tb_s"]) * bw_eff)
    bf16_bound = "compute" if bf16_compute_s >= bf16_bw_s else "hbm_bw"

    # FP8 applies primarily to dense linear GEMMs; attention & norms remain BF16 unless specified.
    fp8_tflops = spec.get("fp8_tflops")
    fp8_floor_s = None
    fp8_bound = None
    if fp8_tflops:
        fp8_frac = float(w.get("fp8_linear_fraction", 0.80))
        fp8_compute = float(fp8_tflops) * 1e12 * mfu
        fp8_compute_s = (lin_flops * fp8_frac) / fp8_compute + (lin_flops * (1.0 - fp8_frac) + attn_flops + extra_flops) / bf16_compute
        fp8_weight_bytes = w_passes * active_params * (1.0 * fp8_frac + 2.0 * (1.0 - fp8_frac))
        fp8_bytes = fp8_weight_bytes + act_bytes_bf16 * (0.75 if fp8_frac > 0 else 1.0)
        fp8_bw_s = fp8_bytes / hbm_bw
        fp8_floor_s = max(fp8_compute_s, fp8_bw_s)
        fp8_bound = "compute" if fp8_compute_s >= fp8_bw_s else "hbm_bw"

    total_steps = int(w.get("total_steps", 0))
    setup_sec = float(w.get("setup_sec", 0.0))
    usd_per_sec = spec.get("usd_per_sec")

    raw_measured = w.get("measured_s_it")
    if isinstance(raw_measured, dict):
        measured_s_it = raw_measured.get(gpu_name)
    elif raw_measured is not None and (not w.get("measured_gpu") or w.get("measured_gpu") == gpu_name):
        measured_s_it = raw_measured
    else:
        measured_s_it = None
    eff_bs = float(w["total_samples"]) / float(w["batches_per_epoch"]) if (w.get("total_samples") and w.get("batches_per_epoch")) else float(batch_size)
    def _proj(s_it: float | None) -> tuple[float | None, float | None, float | None]:
        if s_it is None:
            return None, None, None
        eff_sps = eff_bs / s_it
        if not total_steps:
            return eff_sps, None, None
        wall_sec = setup_sec + total_steps * s_it
        cost = (wall_sec * usd_per_sec) if usd_per_sec is not None else None
        return eff_sps, wall_sec / 60.0, cost

    bf16_sps, bf16_min, bf16_usd = _proj(bf16_floor_s)
    fp8_sps, fp8_min, fp8_usd = _proj(fp8_floor_s)
    pct_of_bf16 = (bf16_floor_s / float(measured_s_it) * 100.0) if measured_s_it else None

    return {
        "gpu": gpu_name,
        "mode": mode,
        "grad_checkpointing": gc,
        "step_tflops": round(total_flops / 1e12, 3),
        "linear_pct": round(lin_flops / total_flops * 100.0, 1),
        "attn_pct": round(attn_flops / total_flops * 100.0, 1),
        "bf16_ai": round(bf16_ai, 1),
        "bf16_ridge": round(bf16_ridge, 1),
        "bf16_bound": bf16_bound,
        "bf16_floor_s_it": round(bf16_floor_s, 4),
        "bf16_eff_samples_s": round(bf16_sps, 2) if bf16_sps else None,
        "bf16_proj_min": round(bf16_min, 2) if bf16_min else None,
        "bf16_proj_usd": round(bf16_usd, 2) if bf16_usd is not None else None,
        "fp8_bound": fp8_bound,
        "fp8_floor_s_it": round(fp8_floor_s, 4) if fp8_floor_s else None,
        "fp8_eff_samples_s": round(fp8_sps, 2) if fp8_sps else None,
        "fp8_proj_min": round(fp8_min, 2) if fp8_min else None,
        "fp8_proj_usd": round(fp8_usd, 2) if fp8_usd is not None else None,
        "measured_s_it": float(measured_s_it) if measured_s_it is not None else None,
        "measured_pct_of_bf16_ceiling": round(pct_of_bf16, 1) if pct_of_bf16 else None,
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("workload", type=Path, help="Path to workload JSON specification")
    p.add_argument("--gpus", default="", help="Comma-separated GPU names (overrides workload.gpus)")
    p.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")
    args = p.parse_args()

    w = json.loads(args.workload.read_text(encoding="utf-8"))
    custom_gpus: dict[str, dict[str, float | None]] = w.get("custom_gpus", {})
    all_specs = {**GPU_PRESETS, **custom_gpus}

    gpu_names = [g.strip() for g in args.gpus.split(",") if g.strip()] if args.gpus else list(w.get("gpus", ["H100", "H200", "B200"]))
    rows = []
    for name in gpu_names:
        if name not in all_specs:
            raise SystemExit(f"Unknown GPU {name!r}. Known: {', '.join(sorted(all_specs))}")
        rows.append(analyze_gpu(w, name, all_specs[name]))

    if args.as_json:
        print(json.dumps(rows, indent=2))
        return 0

    first = rows[0]
    print(
        f"Workload: {w.get('name', args.workload.stem)} | mode={first['mode']} "
        f"gc={first['grad_checkpointing']} | {first['step_tflops']:.2f} TFLOPs/step "
        f"(linear {first['linear_pct']}%, attn {first['attn_pct']}%)"
    )
    print(
        f"{'GPU':13s} | {'BF16 bound':10s} | {'AI/Ridge':11s} | {'BF16 s/it':>9s} | "
        f"{'FP8 s/it':>9s} | {'BF16 min':>8s} | {'BF16 $':>7s} | {'FP8 $':>7s}"
    )
    print("-" * 92)
    for r in rows:
        fp8_s = f"{r['fp8_floor_s_it']:.4f}" if r["fp8_floor_s_it"] is not None else "n/a"
        b_min = f"{r['bf16_proj_min']:.1f}m" if r["bf16_proj_min"] is not None else "n/a"
        b_usd = f"${r['bf16_proj_usd']:.2f}" if r["bf16_proj_usd"] is not None else "n/a"
        f_usd = f"${r['fp8_proj_usd']:.2f}" if r["fp8_proj_usd"] is not None else "n/a"
        ai_str = f"{r['bf16_ai']:.0f}/{r['bf16_ridge']:.0f}"
        print(
            f"{r['gpu']:13s} | {r['bf16_bound']:10s} | {ai_str:11s} | {r['bf16_floor_s_it']:9.4f} | "
            f"{fp8_s:>9s} | {b_min:>8s} | {b_usd:>7s} | {f_usd:>7s}"
        )
        if r["measured_pct_of_bf16_ceiling"] is not None:
            print(f"  -> measured_s_it={r['measured_s_it']}s = {r['measured_pct_of_bf16_ceiling']:.1f}% of practical BF16 ceiling")
    return 0


if __name__ == "__main__":
    sys.exit(main())
