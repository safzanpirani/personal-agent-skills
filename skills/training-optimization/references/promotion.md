# Promoting Proven Kernel Wins

Separate **experimentation** (fast, disposable, multi-arm benchmark scripts) from
**production promotion** (fail-closed, guarded, reviewed, minimal diff).

## 1. Default vs Opt-In criteria

Promote a lever as **default ON** only when ALL hold:
- Measurably faster on the real workload (clean margin above noise floor).
- Lossless or numerically indistinguishable (exact BF16/FP32 math, or verified zero quality
  loss like BF16 checkpoint saves for BF16 training).
- Architecture-safe across every GPU the script supports (or cleanly falls back without
  breaking non-matching GPUs).
- Zero training-dynamics change (same batch size, same effective LR/steps).

Keep a lever **opt-in behind an explicit CLI flag** when ANY hold:
- Requires specific hardware capability (e.g. `--fp8-frozen-base` requires CUDA SM ≥ 8.9).
- Introduces lossy numeric approximation (FP8, MXFP8, INT8) that needs per-model quality
  verification.
- Performance depends on workload regime (e.g. `--fp8-frozen-base` wins at `bs=1` but
  regresses at `bs=2`).
- Changes optimization dynamics (batch size, optimizer type, gradient accumulation).

## 2. Fail-closed launcher pattern

Never embed production patches in `sitecustomize.py`. Instead:

1. Store the launcher source as a clean module or raw string constant (`LAUNCHER_CODE`)
   and write it to a scratch path (`launch_<target>.py`). See
   `examples/fail_closed_launcher.py`.
2. Invoke `accelerate launch ... launch_<target>.py <upstream_args>` directly.
3. Inside the launcher:
   - Check hardware capability (`torch.cuda.get_device_capability(0)`) up front.
   - Apply patches to the imported library modules BEFORE calling `upstream.main()`.
   - Verify patch attachment (`assert replaced > 0`) and emit a structured confirmation line.
   - Exit with the return code of `upstream.main()`.

## 3. Preflight & CLI validation

Validate every promoted flag locally **before** allocating a paid GPU or starting a long
training run:

- Validate enum flags (`save_precision in {"fp32", "fp16", "bf16"}`).
- Validate dimensions/batch sizes (`resolution >= 64 and resolution % 32 == 0`,
  `batch_size > 0`).
- Forward every new flag through **both** the main run path AND any micro-benchmark
  (`--bench-gpus`) path so benchmarks actually test the promoted configuration!

## 4. Ship verification checklist

Before committing and pushing promoted kernel changes:

- [ ] **AST check on BOTH outer script and embedded launcher string:**
      `ast.parse(open(script).read())` and `ast.parse(mod.LAUNCHER_CODE)`.
- [ ] **Linter & unit tests:** `ruff check` + unit tests pass with exit 0.
- [ ] **CLI smoke:** `<runner> --help` prints all new flags cleanly.
- [ ] **Code review gate:** one fresh-eyes review checking failure modes (fail-open paths,
      SM guards, hook ordering, partial-batch math, cleanup/error propagation).
- [ ] **Documentation & ledger:** record the exact measured comparison table (baseline,
      promoted default, opt-in arms, rejected arms with reasons) in repo docs and
      `ledger.jsonl`.
- [ ] **Clean GPU state:** confirm zero stray local GPU processes or live cloud containers.
