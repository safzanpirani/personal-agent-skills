#!/usr/bin/env python3
"""Parse step logs into steady-state metrics, append to a JSONL ledger, and render A/B tables.

Examples:
  python3 bench_ledger.py parse --arm nogb_gqa --log nogb.log --warmup 15 \
      --bs 1 --total-samples 68 --batches-per-epoch 68 --total-steps 2040 \
      --gpu B200 --gpu-usd-per-sec 0.002081 --append ledger.jsonl

  python3 bench_ledger.py table ledger.jsonl --baseline baseline
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any

# Matches tqdm lines like: steps:  40%|#### | 16/40 [00:12<00:19,  1.24it/s, avr_loss=0.0659]
# or:                      steps: 100%|#### | 40/40 [00:20<00:00,  0.33s/it, avr_loss=0.0715]
TQDM_STEP_RE = re.compile(
    r"(?:steps?:|epoch\s+\d+).*?\|\s*(\d+)/(\d+)\s*\[([0-9:]+)<([0-9:?]+),\s*([0-9.]+)\s*(s/it|it/s)(?:,\s*[^]]*?(?:avr_)?loss=([0-9.eE+-]+))?"
)
# Generic structured step line fallback: step=16 s_it=0.334 loss=0.0715
KV_STEP_RE = re.compile(r"\bstep[=:\s]+(\d+)\b.*?(?:s_it|step_s|sec)[=:\s]+([0-9.]+)(?:.*?\b(?:avr_)?loss[=:\s]+([0-9.eE+-]+))?", re.IGNORECASE)
GRAPH_BREAK_RE = re.compile(r"Graph break", re.IGNORECASE)


def _hms_to_sec(s: str) -> float:
    parts = [float(x) for x in s.split(":")]
    if len(parts) == 2:
        return parts[0] * 60.0 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600.0 + parts[1] * 60.0 + parts[2]
    return parts[0]


def parse_step_log(text: str, warmup: int) -> dict[str, Any]:
    # Normalize carriage returns so tqdm redraws become lines.
    lines = text.replace("\r", "\n").splitlines()
    per_step_s_it: dict[int, float] = {}
    per_step_elapsed: dict[int, float] = {}
    per_step_loss: dict[int, float] = {}
    graph_breaks = 0

    for line in lines:
        if GRAPH_BREAK_RE.search(line):
            graph_breaks += 1
        m = TQDM_STEP_RE.search(line)
        if m:
            step = int(m.group(1))
            elapsed = _hms_to_sec(m.group(3))
            rate = float(m.group(5))
            unit = m.group(6)
            s_it = rate if unit == "s/it" else (1.0 / rate if rate > 0 else 0.0)
            if step > 0 and s_it > 0:
                per_step_s_it[step] = s_it
                per_step_elapsed[step] = elapsed
            if m.group(7):
                per_step_loss[step] = float(m.group(7))
            continue
        km = KV_STEP_RE.search(line)
        if km:
            step = int(km.group(1))
            s_it = float(km.group(2))
            if step > 0 and s_it > 0:
                per_step_s_it[step] = s_it
            if km.group(3):
                per_step_loss[step] = float(km.group(3))

    if not per_step_s_it:
        raise ValueError("No step timing entries found in log")

    steps = sorted(per_step_s_it)
    steady_steps = [s for s in steps if s > warmup] or steps[-max(1, len(steps) // 2) :]

    # Prefer elapsed wall delta over steady window when monotonic elapsed timestamps exist.
    steady_deltas: list[float] = []
    if all(s in per_step_elapsed for s in steady_steps) and len(steady_steps) >= 2:
        first_s = min(s for s in steps if s >= warmup) if any(s >= warmup for s in steps) else steady_steps[0]
        last_s = steady_steps[-1]
        if last_s > first_s and per_step_elapsed[last_s] > per_step_elapsed[first_s]:
            avg_window_s_it = (per_step_elapsed[last_s] - per_step_elapsed[first_s]) / (last_s - first_s)
        else:
            avg_window_s_it = None
        for a, b in zip(steady_steps, steady_steps[1:]):
            dt = per_step_elapsed[b] - per_step_elapsed[a]
            if b > a and dt > 0:
                steady_deltas.append(dt / (b - a))
    else:
        avg_window_s_it = None

    sample_vals = steady_deltas if len(steady_deltas) >= 5 else [per_step_s_it[s] for s in steady_steps]
    sample_vals_sorted = sorted(sample_vals)
    median_s_it = avg_window_s_it if avg_window_s_it is not None else statistics.median(sample_vals_sorted)
    q1 = sample_vals_sorted[len(sample_vals_sorted) // 4]
    q3 = sample_vals_sorted[(3 * len(sample_vals_sorted)) // 4]
    p90 = sample_vals_sorted[min(len(sample_vals_sorted) - 1, int(0.9 * len(sample_vals_sorted)))]

    cold_wall_sec = per_step_elapsed.get(steps[-1])
    last_loss = per_step_loss.get(max(per_step_loss)) if per_step_loss else None

    return {
        "steps_seen": len(steps),
        "max_step": steps[-1],
        "warmup_steps": warmup,
        "steady_s_it": round(median_s_it, 4),
        "iqr_s_it": round(q3 - q1, 4),
        "p90_s_it": round(p90, 4),
        "cold_wall_sec": round(cold_wall_sec, 1) if cold_wall_sec is not None else None,
        "avr_loss": round(last_loss, 4) if last_loss is not None else None,
        "graph_breaks": graph_breaks,
    }


def cmd_parse(args: argparse.Namespace) -> int:
    text = Path(args.log).read_text(encoding="utf-8", errors="replace")
    parsed = parse_step_log(text, warmup=args.warmup)

    batches = args.batches_per_epoch or args.total_samples
    eff_bs = (float(args.total_samples) / float(batches)) if (args.total_samples and batches) else float(args.bs)
    eff_sps = eff_bs / parsed["steady_s_it"]

    proj_min = None
    proj_usd = None
    if args.total_steps:
        warmup_wall = parsed["cold_wall_sec"] or 0.0
        rem = max(0, args.total_steps - parsed["max_step"])
        proj_sec = args.setup_sec + warmup_wall + rem * parsed["steady_s_it"]
        proj_min = round(proj_sec / 60.0, 2)
        if args.gpu_usd_per_sec is not None:
            proj_usd = round(proj_sec * args.gpu_usd_per_sec, 2)

    record = {
        "arm": args.arm,
        "gpu": args.gpu,
        "bs": args.bs,
        "batches_per_epoch": args.batches_per_epoch,
        "total_samples": args.total_samples,
        "effective_bs": round(eff_bs, 3),
        "effective_samples_s": round(eff_sps, 2),
        "proj_full_min": proj_min,
        "proj_gpu_usd": proj_usd,
        "status": args.status,
        "notes": args.notes,
        **parsed,
    }

    if args.append:
        with Path(args.append).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    print(json.dumps(record, indent=2))
    return 0


def cmd_table(args: argparse.Namespace) -> int:
    rows = [json.loads(line) for line in Path(args.ledger).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows:
        raise SystemExit("Ledger is empty")

    base = next((r for r in rows if r["arm"] == args.baseline), rows[0])
    base_sps = float(base["effective_samples_s"])

    print("| Arm | bs | Batches/ep | Steady s/it | Eff samples/s | vs Base | Cold wall | Loss | Proj min | GPU $ | Status |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for r in rows:
        sps = float(r["effective_samples_s"])
        delta = (sps / base_sps - 1.0) * 100.0
        delta_s = "baseline" if r["arm"] == base["arm"] else f"{delta:+.1f}%"
        cold = f"{r['cold_wall_sec']}s" if r.get("cold_wall_sec") is not None else "n/a"
        loss = f"{r['avr_loss']:.4f}" if r.get("avr_loss") is not None else "n/a"
        pmin = f"{r['proj_full_min']:.1f}m" if r.get("proj_full_min") is not None else "n/a"
        pusd = f"${r['proj_gpu_usd']:.2f}" if r.get("proj_gpu_usd") is not None else "n/a"
        bpe = str(r["batches_per_epoch"]) if r.get("batches_per_epoch") is not None else "-"
        print(
            f"| {r['arm']} | {r['bs']} | {bpe} | {r['steady_s_it']:.4f} | {sps:.2f} | "
            f"{delta_s} | {cold} | {loss} | {pmin} | {pusd} | {r.get('status', 'ok')} |"
        )
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    pp = sub.add_parser("parse", help="Parse one run log and optionally append to ledger.jsonl")
    pp.add_argument("--arm", required=True)
    pp.add_argument("--log", required=True)
    pp.add_argument("--gpu", default="unknown")
    pp.add_argument("--warmup", type=int, default=15)
    pp.add_argument("--bs", type=int, default=1)
    pp.add_argument("--total-samples", type=int, default=0)
    pp.add_argument("--batches-per-epoch", type=int, default=0)
    pp.add_argument("--total-steps", type=int, default=0)
    pp.add_argument("--setup-sec", type=float, default=0.0)
    pp.add_argument("--gpu-usd-per-sec", type=float, default=None)
    pp.add_argument("--status", default="ok")
    pp.add_argument("--notes", default="")
    pp.add_argument("--append", default="", help="Append JSON record to this JSONL ledger file")

    pt = sub.add_parser("table", help="Render a Markdown A/B comparison table from ledger.jsonl")
    pt.add_argument("ledger")
    pt.add_argument("--baseline", default="baseline")

    args = p.parse_args()
    if args.cmd == "parse":
        return cmd_parse(args)
    return cmd_table(args)


if __name__ == "__main__":
    sys.exit(main())
