#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I111 — the core GFX shader reload must keep the admitted program when
#   the candidate is rejected and swap only after a valid candidate loads.
"""Check the core GFX standard-shader reload in both arms."""

import argparse
import re
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "gfx_shader_reload_check"
LOAD = re.compile(r"loaded shader \[[^\]]*standard\.frag\] id=(\d+)")
REJECT = re.compile(
    r"GFX_SHADER_RELOAD: rejected resources/shader/standard\.frag — keeping id=(\d+)")
SWAP = re.compile(
    r"GFX_SHADER_RELOAD: swapped resources/shader/standard\.frag id=(\d+) -> (\d+)")
INTERFACE = re.compile(
    r"GFX_SHADER_INTERFACE: rejected resources/shader/standard\.frag — keeping id=(\d+)")
WATCH_INTERFACE = re.compile(
    r"SHADER_COMPILER: hot-reload interface rejected "
    r"'[^']*'/'[^']*standard\.frag' — keeping (\d+)")
DRAW_PROGRAM = re.compile(r"DRAW_PROGRAM: standard id=(\d+) frame=(\d+)")


def capture(run, tag, fail=False, interface_fail=False, watch_interface=False):
    directory = run / tag
    directory.mkdir(parents=True, exist_ok=True)
    hook = {"GX_T_HUD": "0", "GX_FIXED_DT": "0.0166666667",
            "GX_T_DRAW_PROGRAM_TRACE": "1"}
    if fail:
        hook["GX_T_GFX_SHADER_RELOAD_FAIL"] = "1"
    if interface_fail:
        hook["GX_T_GFX_SHADER_INTERFACE_FAIL"] = "1"
    if watch_interface:
        hook["GX_T_GFX_SHADER_INTERFACE_FAIL"] = "1"
        hook["GX_T_SHADER_FORCE_RELOAD"] = "standard.frag"
    result = audit.run_scene(
        "--showcase", audit.scene_env(hook, clean=True), width=640,
        height=480, fps=60, frames=30, shot_frame=20,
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
        baseline_log, baseline = capture(run, "baseline", False)
        fail_log, fail_pixels = capture(run, "fail", True)
        fail_load = LOAD.findall(fail_log)
        fail_keep = REJECT.findall(fail_log)
        if not fail_load or not fail_keep:
            raise RuntimeError("forced failure did not hit the standard reload")
        if fail_keep[-1] != fail_load[0]:
            raise RuntimeError(
                f"forced failure changed id {fail_load[0]} -> {fail_keep[-1]}")
        if float(np.abs(fail_pixels - baseline).mean()) > 1e-4:
            raise RuntimeError("rejected candidate changed production pixels")
        fail_draw = DRAW_PROGRAM.findall(fail_log)
        if not fail_draw or fail_draw[-1][0] != fail_keep[-1]:
            raise RuntimeError("rejected candidate changed the drawn program")

        interface_log, interface_pixels = capture(
            run, "interface", interface_fail=True)
        interface_keep = INTERFACE.findall(interface_log)
        interface_load = LOAD.findall(interface_log)
        if not interface_keep or not interface_load:
            raise RuntimeError("interface failure did not hit the standard reload")
        if interface_keep[-1] != interface_load[0]:
            raise RuntimeError(
                f"interface failure changed id {interface_load[0]} -> {interface_keep[-1]}")
        if float(np.abs(interface_pixels - baseline).mean()) > 1e-4:
            raise RuntimeError("interface rejection changed production pixels")

        watch_log, watch_pixels = capture(
            run, "watch", watch_interface=True)
        watch_keep = WATCH_INTERFACE.findall(watch_log)
        watch_load = LOAD.findall(watch_log)
        if not watch_keep or not watch_load:
            raise RuntimeError(
                "forced file-watch reload did not reach the owner validator")
        if watch_keep[-1] != watch_load[0]:
            raise RuntimeError(
                f"watch interface failure changed id {watch_load[0]} -> {watch_keep[-1]}")
        if "SHADER_COMPILER: hot-reload success" in watch_log:
            raise RuntimeError("rejected watch candidate was still swapped")
        if float(np.abs(watch_pixels - baseline).mean()) > 1e-4:
            raise RuntimeError("watch rejection changed production pixels")

        success_log, success_pixels = capture(run, "success", False)
        success_swap = SWAP.findall(success_log)
        if not success_swap:
            raise RuntimeError("valid candidate did not swap the standard shader")
        old, new = success_swap[-1]
        if old == new:
            raise RuntimeError("standard shader swap reused the old id")
        success_draw = DRAW_PROGRAM.findall(success_log)
        if not success_draw or success_draw[-1][0] != new:
            raise RuntimeError("accepted shader swap was not used by the draw")
        if float(np.abs(success_pixels - baseline).mean()) > 1e-4:
            raise RuntimeError("accepted shader swap changed the reference pixels")
        print("GFX_SHADER_RELOAD_CHECK: PASS "
              f"fail_kept={fail_keep[-1]} "
              f"interface_kept={interface_keep[-1]} "
              f"watch_kept={watch_keep[-1]} success={old}->{new}")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"GFX_SHADER_RELOAD_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
