#!/usr/bin/env python3
"""Diff two stage-level GPU profile snapshots (JSON or Strata T-profile lines) and rank bottlenecks.

Usage:
  python3 stage_diff.py --base base_stages.json --cand cand_stages.json
  python3 stage_diff.py --base-line "T8 (n=24): GDN[ qkv 2.096 ... ] | QSA[ ... ] | total 17.21 ms" \
                        --cand-line "T8 (n=24): GDN[ qkv 1.332 ... ] | QSA[ ... ] | total 13.63 ms"
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

STAGE_RE = re.compile(r"([a-zA-Z0-9_+()/-]+(?:\s+[a-zA-Z0-9_+()/-]+)?)\s+([0-9]+\.[0-9]+)")


def parse_strata_line(line: str) -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for sec in re.findall(r"(?:GDN|QSA)\[([^\]]+)\]", line):
        for name, val in STAGE_RE.findall(sec):
            out[name.strip()] += float(val)
    tm = re.search(r"total\s+([0-9]+\.[0-9]+)\s*ms", line)
    if tm:
        out["TOTAL"] = float(tm.group(1))
    else:
        out["TOTAL"] = sum(out.values())
    return dict(out)


def load_stages(path: str | None, line: str | None) -> dict[str, float]:
    if path:
        return {k: float(v) for k, v in json.loads(Path(path).read_text(encoding="utf-8")).items()}
    if line:
        return parse_strata_line(line)
    raise SystemExit("Provide either --base/--cand JSON paths or --base-line/--cand-line strings")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", help="Baseline stages JSON {stage: ms}")
    p.add_argument("--cand", help="Candidate stages JSON {stage: ms}")
    p.add_argument("--base-line", help="Baseline Strata T-profile line")
    p.add_argument("--cand-line", help="Candidate Strata T-profile line")
    args = p.parse_args()

    b = load_stages(args.base, args.base_line)
    c = load_stages(args.cand, args.cand_line)
    keys = sorted((set(b) | set(c)) - {"TOTAL"}, key=lambda k: -max(b.get(k, 0.0), c.get(k, 0.0)))
    if "TOTAL" in b or "TOTAL" in c:
        keys.append("TOTAL")

    print("| Stage | Base (ms) | Cand (ms) | Delta (ms) | Speedup |")
    print("|---|---:|---:|---:|---:|")
    for k in keys:
        bv = b.get(k, 0.0)
        cv = c.get(k, 0.0)
        dv = cv - bv
        sp = f"{bv / cv:.2f}x" if cv > 1e-6 and bv > 1e-6 else "n/a"
        label = f"**{k}**" if k == "TOTAL" else k
        print(f"| {label} | {bv:.3f} | {cv:.3f} | {dv:+.3f} | {sp} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
