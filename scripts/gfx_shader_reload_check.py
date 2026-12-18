#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I111 — the core GFX shader reload must keep the admitted program when
#   the candidate is rejected and swap only after a valid candidate loads.
"""Check the core GFX standard-shader reload in both arms."""

import argparse
import re
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "gfx_shader_reload_check"
SHADER_DIR = audit.ROOT / "resources" / "shader"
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
COLD_REJECT = re.compile(
    r"GFX_SHADER_COLD_INTERFACE: rejected resources/shader/standard\.frag "
    r"— interface incomplete")


def write_shader_variant(run, name, mutate_vert=None):
    directory = run / f"shader_{name}"
    (directory / "common").mkdir(parents=True, exist_ok=True)
    for filename in ("standard.vert", "standard.frag"):
        text = (SHADER_DIR / filename).read_text()
        if filename == "standard.vert" and mutate_vert:
            text = mutate_vert(text)
        (directory / filename).write_text(text)
    for filename in ("fog.glsl", "shadow.glsl"):
        shutil.copyfile(SHADER_DIR / "common" / filename,
                        directory / "common" / filename)
    return directory


def rename_matview(text):
    if "uniform mat4 matView;" not in text:
        raise RuntimeError("standard.vert matView declaration missing")
    return text.replace("matView", "matViewRenamed")


def wrong_type_modelmatrix(text):
    before = text
    text = text.replace("uniform mat4 gX_ModelMatrix;",
                        "uniform mat3 gX_ModelMatrix;")
    text = text.replace("mat4 modelMat = gX_ModelMatrix;",
                        "mat4 modelMat = mat4(gX_ModelMatrix);")
    if text == before or "uniform mat3 gX_ModelMatrix;" not in text:
        raise RuntimeError("standard.vert wrong-type mutation did not apply")
    return text


def capture(run, tag, fail=False, interface_fail=False, watch_interface=False,
            extra=None):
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
    if extra:
        hook.update(extra)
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

        missing_variant = write_shader_variant(
            run, "missing", rename_matview)
        wrong_variant = write_shader_variant(
            run, "wrong_type", wrong_type_modelmatrix)
        real_kept = {}
        for label, variant in (("watch_real_missing", missing_variant),
                               ("watch_real_wrong_type", wrong_variant)):
            real_log, real_pixels = capture(run, label, extra={
                "GX_T_SHADER_FORCE_RELOAD": "standard.frag",
                "GX_T_GFX_SHADER_RELOAD_FAIL": "1",
                "GX_T_SHADER_WATCH_VERT": str(variant / "standard.vert"),
                "GX_T_SHADER_WATCH_FRAG": str(variant / "standard.frag"),
            })
            real_keep = WATCH_INTERFACE.findall(real_log)
            real_load = LOAD.findall(real_log)
            if not real_keep or not real_load:
                raise RuntimeError(
                    f"{label}: real candidate did not reach validator")
            if real_keep[-1] != real_load[0]:
                raise RuntimeError(
                    f"{label}: real interface rejection changed id "
                    f"{real_load[0]} -> {real_keep[-1]}")
            if "SHADER_COMPILER: hot-reload success" in real_log:
                raise RuntimeError(
                    f"{label}: rejected real candidate was still swapped")
            real_draw = DRAW_PROGRAM.findall(real_log)
            if not real_draw or real_draw[-1][0] != real_keep[-1]:
                raise RuntimeError(
                    f"{label}: rejected real candidate changed drawn program")
            if float(np.abs(real_pixels - baseline).mean()) > 1e-4:
                raise RuntimeError(
                    f"{label}: rejected real candidate changed pixels")
            real_kept[label] = real_keep[-1]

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

        for label, variant in (("missing", missing_variant),
                               ("wrong_type", wrong_variant)):
            cold_env = audit.scene_env({
                "GX_T_HUD": "0",
                "GX_FIXED_DT": "0.0166666667",
                "GX_T_DRAW_PROGRAM_TRACE": "1",
                "GX_T_SHADER_STANDARD_VERT": str(variant / "standard.vert"),
                "GX_T_SHADER_STANDARD_FRAG": str(variant / "standard.frag"),
            }, clean=True)
            cold_result = audit.run_scene(
                "--showcase", cold_env, width=640, height=480, fps=60,
                frames=5, timeout=180, check=False,
                extra_args=("--seed", "1337"))
            cold_log = audit.strip_ansi(cold_result.stdout or "")
            (run / f"cold_{label}").mkdir(parents=True, exist_ok=True)
            (run / f"cold_{label}" / "renderer.log").write_text(cold_log)
            if not COLD_REJECT.search(cold_log):
                raise RuntimeError(
                    f"cold {label}: malformed candidate was not rejected")
            if ("loaded shader [resources/shader/standard.vert:"
                    "resources/shader/standard.frag]" in cold_log):
                raise RuntimeError(
                    f"cold {label}: rejected program published loaded state")
            if any(int(draw_id) != 0
                   for draw_id, _frame in DRAW_PROGRAM.findall(cold_log)):
                raise RuntimeError(
                    f"cold {label}: rejected program was drawn")
            if cold_result.returncode != 0:
                raise RuntimeError(
                    f"cold {label}: scene exited {cold_result.returncode}")

        print("GFX_SHADER_RELOAD_CHECK: PASS "
              f"fail_kept={fail_keep[-1]} "
              f"interface_kept={interface_keep[-1]} "
              f"watch_kept={watch_keep[-1]} "
              f"real_missing_kept={real_kept['watch_real_missing']} "
              f"real_wrong_type_kept={real_kept['watch_real_wrong_type']} "
              f"cold_rejected=2 success={old}->{new}")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"GFX_SHADER_RELOAD_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
