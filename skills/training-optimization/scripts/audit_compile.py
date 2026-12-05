#!/usr/bin/env python3
"""Audit torch.compile graph breaks, recompiles, and perf hints for any command or module.

Modes:
  1) Wrap any training/inference command with TORCH_LOGS and summarize breaks:
     python3 audit_compile.py wrap -- python train.py --max_steps 5

  2) Parse an existing log captured with TORCH_LOGS="graph_breaks,recompiles,perf_hints":
     python3 audit_compile.py parse run.log --json

  3) Run torch._dynamo.explain() on a Python factory `pkg.mod:make_model_and_inputs`:
     python3 audit_compile.py explain mypkg.bench:build_case
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

BREAK_RE = re.compile(r"Graph break(?: in user code)?(?:\s+at\s+([^\n:]+:\d+))?[:\s]*(.*)", re.IGNORECASE)
REASON_RE = re.compile(r"Reason:\s*(.+)")
USER_LOC_RE = re.compile(r'File "([^"]+)", line (\d+), in ([^\s]+)')
RECOMPILE_RE = re.compile(r"(?:Recompiling function|Recompile(?:d)?\s+due\s+to|guard\s+failed)[:\s]*(.*)", re.IGNORECASE)
PERF_HINT_RE = re.compile(r"(?:perf_hint|UserWarning:.*Flash Attention|Memory Efficient attention|math attention)(.*)", re.IGNORECASE)


def parse_torch_logs(text: str) -> dict[str, Any]:
    lines = text.splitlines()
    breaks: Counter[str] = Counter()
    recompiles: Counter[str] = Counter()
    hints: Counter[str] = Counter()

    i = 0
    while i < len(lines):
        line = lines[i]
        bm = BREAK_RE.search(line)
        if bm:
            loc = bm.group(1) or ""
            reason = bm.group(2).strip()
            # Scan next few lines for Reason: and user stack frame.
            for j in range(i + 1, min(i + 12, len(lines))):
                rm = REASON_RE.search(lines[j])
                if rm and not reason:
                    reason = rm.group(1).strip()
                um = USER_LOC_RE.search(lines[j])
                if um and not loc and "site-packages/torch/" not in um.group(1):
                    loc = f"{um.group(1)}:{um.group(2)} ({um.group(3)})"
                if BREAK_RE.search(lines[j]):
                    break
            key = f"{loc or '<unknown>'} :: {reason or 'graph break'}"
            breaks[key] += 1
        elif RECOMPILE_RE.search(line):
            rm = RECOMPILE_RE.search(line)
            detail = (rm.group(1).strip() if rm else line.strip())[:160]
            recompiles[detail or "recompile"] += 1
        elif PERF_HINT_RE.search(line):
            hints[line.strip()[:180]] += 1
        i += 1

    return {
        "total_graph_breaks": sum(breaks.values()),
        "unique_graph_breaks": len(breaks),
        "top_graph_breaks": [{"count": c, "site": k} for k, c in breaks.most_common(20)],
        "total_recompiles": sum(recompiles.values()),
        "top_recompiles": [{"count": c, "reason": k} for k, c in recompiles.most_common(15)],
        "perf_hints": [{"count": c, "hint": k} for k, c in hints.most_common(15)],
    }


def _print_summary(report: dict[str, Any]) -> None:
    print(
        f"\n=== torch.compile audit: {report['total_graph_breaks']} graph breaks "
        f"({report['unique_graph_breaks']} unique), {report['total_recompiles']} recompiles ==="
    )
    if report["top_graph_breaks"]:
        print("\nTop graph breaks:")
        for item in report["top_graph_breaks"]:
            print(f"  {item['count']:4d}x  {item['site']}")
    if report["top_recompiles"]:
        print("\nTop recompiles:")
        for item in report["top_recompiles"]:
            print(f"  {item['count']:4d}x  {item['reason']}")
    if report["perf_hints"]:
        print("\nPerf / SDPA hints:")
        for item in report["perf_hints"]:
            print(f"  {item['count']:4d}x  {item['hint']}")


def cmd_wrap(args: argparse.Namespace) -> int:
    cmd = list(args.cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        raise SystemExit("wrap requires a command after `--`")

    env = os.environ.copy()
    existing = env.get("TORCH_LOGS", "").strip()
    wanted = "graph_breaks,recompiles,perf_hints"
    env["TORCH_LOGS"] = f"{existing},{wanted}" if existing else wanted

    captured: list[str] = []
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)
    assert proc.stdout is not None
    for line in proc.stdout:
        captured.append(line)
        if not args.quiet:
            sys.stdout.write(line)
            sys.stdout.flush()
    rc = proc.wait()
    full_text = "".join(captured)
    if args.save_log:
        Path(args.save_log).write_text(full_text, encoding="utf-8")

    report = parse_torch_logs(full_text)
    report["exit_code"] = rc
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        _print_summary(report)
    return rc


def cmd_parse(args: argparse.Namespace) -> int:
    text = Path(args.log).read_text(encoding="utf-8", errors="replace")
    report = parse_torch_logs(text)
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        _print_summary(report)
    return 0


def cmd_explain(args: argparse.Namespace) -> int:
    try:
        import torch  # type: ignore
    except ImportError as exc:
        raise SystemExit(f"explain mode requires PyTorch in the active environment: {exc}")

    if ":" not in args.target:
        raise SystemExit("target must have the form `module.path:factory_fn` returning `(fn_or_module, args_tuple, kwargs_dict)`")
    mod_name, fn_name = args.target.split(":", 1)
    mod = importlib.import_module(mod_name)
    factory = getattr(mod, fn_name)
    built = factory()
    if len(built) == 2:
        fn, fn_args = built
        fn_kwargs = {}
    else:
        fn, fn_args, fn_kwargs = built

    exp = torch._dynamo.explain(fn)(*fn_args, **fn_kwargs)
    report = {
        "graph_count": exp.graph_count,
        "graph_break_count": exp.graph_break_count,
        "op_count": exp.op_count,
        "break_reasons": [str(r) for r in exp.break_reasons],
    }
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"graphs={report['graph_count']} breaks={report['graph_break_count']} "
            f"ops={report['op_count']}"
        )
        for idx, reason in enumerate(report["break_reasons"], 1):
            print(f"  [{idx}] {reason}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd_name", required=True)

    pw = sub.add_parser("wrap", help="Run a command with TORCH_LOGS and summarize breaks")
    pw.add_argument("--quiet", action="store_true", help="Suppress streaming child stdout")
    pw.add_argument("--save-log", default="", help="Write raw combined log to file")
    pw.add_argument("--json", dest="as_json", action="store_true")
    pw.add_argument("cmd", nargs=argparse.REMAINDER)

    pp = sub.add_parser("parse", help="Parse an existing log file for graph breaks and recompiles")
    pp.add_argument("log", help="Path to log file")
    pp.add_argument("--json", dest="as_json", action="store_true")

    pe = sub.add_parser("explain", help="Run torch._dynamo.explain() on `module:factory`")
    pe.add_argument("target", help="module.path:factory returning (fn, args[, kwargs])")
    pe.add_argument("--json", dest="as_json", action="store_true")

    args = p.parse_args()
    if args.cmd_name == "wrap":
        return cmd_wrap(args)
    if args.cmd_name == "parse":
        return cmd_parse(args)
    return cmd_explain(args)


if __name__ == "__main__":
    sys.exit(main())
