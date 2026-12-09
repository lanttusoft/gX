#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I111 — candidate reload must keep the last-good raymarch program on
#   failure and swap only after a real owned candidate loads.
"""Check the raymarch defines reload transaction in both arms."""

import argparse
import re
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "raymarch_reload_check"
FLIP = re.compile(
    r"RAYMARCH_DEFINES_FLIP: requested=(\d+) admitted=(\d+) id=(\d+)")
SWAP = re.compile(r"SHADER_RELOAD: swapped id=(\d+) -> id=(\d+)")
WATCH_INTERFACE = re.compile(
    r"SHADER_COMPILER: hot-reload interface rejected "
    r"'[^']*raymarch\.vert'/'[^']*raymarch_new\.frag' — keeping (\d+)")
DRAW_PROGRAM = re.compile(r"RAYMARCH_DRAW: id=(\d+) frame=(\d+)")


def capture(run, tag, fail=False, interface_fail=False, watch_interface=False,
            flip=None):
    directory = run / tag
    directory.mkdir(parents=True, exist_ok=True)
    if flip is None:
        flip = 0 if watch_interface else (2 if fail else 1)
    hook = {"GX_T_RAYMARCH_DEFINES_FLIP": str(flip),
            "GX_T_HUD": "0", "GX_FIXED_DT": "0.0166666667",
            "GX_T_DRAW_PROGRAM_TRACE": "1"}
    if fail:
        hook["GX_T_SHADER_RELOAD_FAIL"] = "1"
    if interface_fail:
        hook["GX_T_SHADER_INTERFACE_FAIL"] = "1"
    if watch_interface:
        hook["GX_T_SHADER_INTERFACE_FAIL"] = "1"
        hook["GX_T_SHADER_FORCE_RELOAD"] = "raymarch_new.frag"
    result = audit.run_scene(
        "--raymarch", audit.scene_env(hook, clean=True), width=640,
        height=480, fps=60, frames=12, shot_frame=10,
        screenshot_dir=directory, timeout=180, check=True,
        extra_args=("--seed", "1337"))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: capture missing")
    pixels = np.asarray(Image.open(shot).convert("RGB"), dtype=np.float32)
    if pixels.std() < 1.0:
        raise RuntimeError(f"{tag}: blank capture")
    return log, pixels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=args.out))
    try:
        baseline_log, baseline = capture(run, "baseline", flip=0)
        fail_log, fail_pixels = capture(run, "fail", True)
        fail_flip = FLIP.search(fail_log)
        if not fail_flip or fail_flip.group(2) != "0":
            raise RuntimeError("forced failure admitted the new define")
        rejections = fail_log.count("SHADER_RELOAD: forced rejection")
        if rejections != 1:
            raise RuntimeError(
                f"forced failure retried the rejected candidate ({rejections})")
        if f"keeping id={fail_flip.group(3)}" not in fail_log:
            raise RuntimeError("forced failure did not keep the old program")
        if float(np.abs(fail_pixels - baseline).mean()) > 1e-4:
            raise RuntimeError("rejected define changed production pixels")
        fail_draw = DRAW_PROGRAM.findall(fail_log)
        if not fail_draw or fail_draw[-1][0] != fail_flip.group(3):
            raise RuntimeError("rejected define changed the drawn program")

        interface_log, interface_pixels = capture(
            run, "interface", interface_fail=True)
        interface_flip = FLIP.search(interface_log)
        if not interface_flip or interface_flip.group(2) != "0":
            raise RuntimeError("interface failure admitted the new define")
        if "SHADER_INTERFACE: rejected" not in interface_log:
            raise RuntimeError("interface failure did not log rejection")
        if f"keeping id={interface_flip.group(3)}" not in interface_log:
            raise RuntimeError("interface failure did not keep the old program")
        if float(np.abs(interface_pixels - baseline).mean()) > 1e-4:
            raise RuntimeError("interface rejection changed production pixels")

        watch_log, watch_pixels = capture(
            run, "watch", watch_interface=True)
        watch_keep = WATCH_INTERFACE.findall(watch_log)
        if not watch_keep:
            raise RuntimeError(
                "forced raymarch file-watch reload did not reach the validator")
        if "SHADER_COMPILER: hot-reload success" in watch_log:
            raise RuntimeError("rejected raymarch watch candidate was swapped")
        if "SHADER_RELOAD: swapped" in watch_log:
            raise RuntimeError(
                "rejected raymarch watch candidate changed the live program")
        if float(np.abs(watch_pixels - baseline).mean()) > 1e-4:
            raise RuntimeError("watch rejection changed production pixels")
        watch_draw = DRAW_PROGRAM.findall(watch_log)
        if not watch_draw or watch_draw[-1][0] != watch_keep[-1]:
            raise RuntimeError("watch rejection changed the drawn program")

        success_log, success_pixels = capture(run, "success", False)
        success_flip = FLIP.search(success_log)
        success_swap = SWAP.search(success_log)
        if not success_flip or success_flip.group(2) != "1":
            raise RuntimeError("valid candidate did not admit the new define")
        if not success_swap:
            raise RuntimeError("valid candidate did not swap")
        old, new = success_swap.group(1), success_swap.group(2)
        if old == new or success_flip.group(3) != new:
            raise RuntimeError("swap did not publish the candidate id")
        success_draw = DRAW_PROGRAM.findall(success_log)
        if not success_draw or success_draw[-1][0] != new:
            raise RuntimeError("accepted define swap was not used by the draw")
        print("RAYMARCH_RELOAD_CHECK: PASS "
              f"fail_kept={fail_flip.group(3)} "
              f"interface_kept={interface_flip.group(3)} "
              f"watch_kept={watch_keep[-1]} "
              f"success={old}->{new}")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"RAYMARCH_RELOAD_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
