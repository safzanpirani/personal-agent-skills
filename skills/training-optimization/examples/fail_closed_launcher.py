#!/usr/bin/env python3
"""Fail-closed kernel patch launcher template.

Invoke directly via `python launch_patched.py ...` or `accelerate launch ... launch_patched.py ...`.
Never rely on `PYTHONPATH` + `sitecustomize.py`, because Python swallows exceptions in sitecustomize
and silently runs unpatched.
"""

from __future__ import annotations

import os
import sys

PATCH_MODE = os.environ.get("KERNEL_PATCH_MODE", "")


def _check_fp8_capability() -> None:
    import torch

    if not torch.cuda.is_available() or torch.cuda.get_device_capability(0) < (8, 9):
        raise RuntimeError(
            "fp8_frozen_base requires CUDA compute capability >= 8.9 (Ada/Hopper/Blackwell)"
        )


def _apply_patches() -> None:
    if not PATCH_MODE:
        return

    modes = {m.strip() for m in PATCH_MODE.split("+") if m.strip()}

    if "fast_attn" in modes:
        # Import the library module that defines the target attention class/function
        # (never patch a module that will be re-executed under __main__ via `-m`).
        # Example:
        #   import my_trainer.attention as attn_mod
        #   attn_mod.Attention.forward = _fast_attention_forward
        #   print("[KERNEL_PATCH] Installed zero-graph-break + native-GQA Attention", flush=True)
        pass

    if "fp8_frozen_base" in modes:
        _check_fp8_capability()
        # Wrap frozen nn.Linear.forward INSIDE model load (before LoRA attaches!) so
        # LoRA libraries still see `isinstance(mod, nn.Linear)` and bind `org_forward`
        # to the FP8 forward. Always assert `replaced > 0` to fail closed on upstream drift.
        # Example:
        #   if replaced == 0:
        #       raise RuntimeError("fp8_frozen_base patched 0 Linear layers; upstream structure changed")
        #   print(f"[KERNEL_PATCH] Quantized {replaced} frozen Linears to FP8 (_scaled_mm)", flush=True)
        pass


if __name__ == "__main__":
    _apply_patches()
    # Call upstream entrypoint directly in the same process so all patches apply to the live modules:
    # from my_trainer.train_network import main as upstream_main
    # sys.exit(upstream_main())
    print("Template launcher OK (wire upstream_main before production use)")
    sys.exit(0)
