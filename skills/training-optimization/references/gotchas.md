# PyTorch, Compile, and CUDA Kernel Gotchas

Every trap below cost real time or silently invalidated a benchmark. Check this list
whenever a speedup looks suspiciously flat, noisy, or broken.

---

## 1. Never ship runtime patches via `PYTHONPATH` + `sitecustomize.py`

Python imports `sitecustomize.py` inside a `try/except` block during interpreter startup:
any exception (broken upstream import, changed function signature, failed GPU capability
check) is printed to stderr and **swallowed**. Training proceeds silently **unpatched**
(fail-open).

**Fix:** Write a small explicit wrapper script (`examples/fail_closed_launcher.py`) and
invoke it directly from `python`, `accelerate launch`, or `torchrun`. Any patch or
capability error immediately crashes with a nonzero exit code before step 0.

## 2. The `python -m pkg.script` double-module trap

Running `python -m pkg.train` loads `pkg/train.py` under the module name **`__main__`**.
If a startup hook earlier executed `import pkg.train; pkg.train.load_model = patched`,
that monkeypatched the `pkg.train` module object—NOT the `__main__` copy that `runpy`
executes next! Your patch silently never runs (`0` layers replaced), and your benchmark
arm reports baseline speed.

**Fix (two layers of defense):**
1. Patch the **library module** that `train.py` imports (e.g. `pkg.model_utils.load_model`),
   or call `pkg.train.main()` directly from your fail-closed launcher in the same process.
2. Always print an explicit count (`[PATCH] Replaced N modules`) and raise `RuntimeError`
   if `N == 0`.

## 3. LoRA / adapter hook ordering (`org_module.__class__.__name__ == "Linear"`)

Many adapter libraries (Kohya, musubi-tuner, LyCORIS, some PEFT paths) attach LoRA modules
by inspecting `isinstance(mod, nn.Linear)` or `mod.__class__.__name__ == "Linear"` and
binding `self.org_forward = mod.forward` BEFORE overwriting `mod.forward = self.forward`.

- If you replace `nn.Linear` with a custom `FP8FrozenLinear(nn.Module)` class **before**
  LoRA attaches, the adapter library skips every replaced layer (0 trainable LoRA params!).
- If you overwrite `mod.forward` **after** LoRA attaches, you detach the LoRA branch!

**Fix:**
- Keep the original `nn.Linear` object intact (so class name and `in_features`/`out_features`
  stay unchanged), register the quantized buffers on it (or attach a helper submodule), and
  swap `mod.forward = fp8_forward` **inside `load_model` right before LoRA attaches**.
- Then `LoRAModule.apply_to()` binds `self.org_forward` to `fp8_forward` and routes
  `fp8_forward(x) + lora_up(lora_down(x)) * scale` cleanly!
- Always verify after step 1 that `lora` parameter grad norms are nonzero.

## 4. `torch._scaled_mm` layout, alignment, and capability rules

`torch._scaled_mm(a, b, scale_a=..., scale_b=..., out_dtype=..., use_fast_accum=True)`
has strict constraints that throw cryptic CUDA/cuBLASLt errors if violated:

- **Compute capability:** requires CUDA SM ≥ 8.9 (Ada/Hopper/Blackwell). Always check
  `torch.cuda.get_device_capability(0) >= (8, 9)` at startup and fail closed with a clear
  message on Ampere/Turing/CPU.
- **Memory layout:** `a` must be **row-major contiguous** `(M, K)`, and `b` must be
  **column-major** `(K, N)` (e.g. `w_fp8.t()` where `w_fp8` is contiguous `(N, K)`).
- **16-byte alignment:** `M`, `K`, and `N` must be multiples of 16 (pad or fall back to
  BF16 for odd head/MLP dims).
- **Scales:** `scale_a` and `scale_b` must be `torch.float32` tensors on the same CUDA
  device (scalar for tensor-wise; `(M, 1)` and `(1, N)` for rowwise—check support on your
  exact PyTorch/SM combo before relying on rowwise).
- **Backward pass needs both transposes:** for frozen linear `Y = X @ W^T`, forward needs
  `W^T` col-major `(K, N)` and backward `dX = dY @ W` needs `W` col-major `(N, K)`.
  Pre-compute BOTH col-major `float8_e4m3fn` copies once at load time (`w_fp8_t` and
  `wt_fp8_t`): 2 × 1 byte = 2 bytes/param = exact same VRAM as the original BF16 weight,
  zero runtime transpose/quantize of weights!

## 5. Dynamic-bucket compile storms

When training with aspect-ratio or length bucketing (e.g., 6+ distinct `(H, W)` buckets):

- `torch.compile` compiles a separate kernel graph for each distinct static shape unless
  `dynamic=True` is enabled (and some custom attention/RoPE ops fail or guard-break under
  `dynamic=True`).
- If `step 1..15` encounters all 6 buckets, `step 0..15` contains 6 cold compiles—keep
  warmup `W` past the last new bucket shape, or warm all buckets before starting the
  steady-state window!
- Watch `torch._dynamo` recompile limit (`cache_size_limit`, default 8). If your dataset
  has >8 distinct bucket shapes, Inductor silently **falls back to eager** on the 9th
  shape unless you raise `torch._dynamo.config.cache_size_limit` or enable `dynamic=True`.

## 6. Hidden overhead in lossy micro-benchmarks

- **Async GPU timing without `torch.cuda.synchronize()`:** wall timers around a single
  forward call measure Python enqueue time (~50 µs), not GPU execution. Use
  `torch.cuda.Event(enable_timing=True)` or multi-step wall diffs where the training loop
  syncs per step (e.g. logging loss or optimizer step).
- **Forgetting `use_fast_accum=True` on `_scaled_mm`:** FP8 accumulation defaults can fall
  back to slower precision accumulation paths on Hopper/Blackwell.
- **Progress bar parsing bugs:** tqdm redraws on `\r`; parsing `avr_loss` or `steps:` must
  match the *last* update per step and handle both `s/it` and `it/s` formats cleanly.
- **Unchecked background jobs & billing leaks:** on cloud GPU platforms (Modal, RunPod,
  etc.), verify `0` active containers after a benchmark run finishes—scaledown windows
  can keep idle B200/H100 containers billing for minutes after the queue empties.
