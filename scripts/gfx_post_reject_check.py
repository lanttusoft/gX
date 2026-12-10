#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I198 — every rejected motion-blur/DOF stage must leave the pre-effect
#   frame untouched and recover to the clean effect-on frame.

import os
import re
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit


SOFTWARE = {
    "GALLIUM_DRIVER": "llvmpipe",
    "LIBGL_ALWAYS_SOFTWARE": "1",
    "__GLX_VENDOR_LIBRARY_NAME": "mesa",
}
DUMP_RE = re.compile(r"RT_DUMP: postfx frame=(\d+) (\d+)x(\d+) channels=4")
FIRST_FRAME = 19
TARGET_FRAME = 20
BASE = {
    "GX_FIXED_DT": "0.0166666667",
    "GX_FRAMES": str(TARGET_FRAME + 4),
    "GX_T_MSAA": "0",
    "GX_T_BLOOM": "1",
    "GX_T_SSR": "0",
    "GX_T_SSAO": "0",
    "GX_T_FOG": "1",
    "GX_FOG_DENSITY": "0",
    "GX_T_TAA": "0",
    "GX_T_FXAA": "0",
    "GX_T_HUD": "0",
    "GX_T_DITHER_MODE": "0",
    "GX_T_SHADOWS": "1",
    "GX_T_POSTFX_DUMP": "1",
    "GX_T_BLOOM_LOCS_TRACE": "1",
    "GX_RT_DUMP_FRAME": str(FIRST_FRAME),
    "GX_RT_DUMP_COUNT": "3",
}
TOLERANCE = 1e-6
EFFECT_FLOOR = 1e-5
WIDTH = 640
HEIGHT = 480


def require(value, message):
    if not value:
        raise RuntimeError(message)


def read_present(path):
    data = path.read_bytes()
    magic, width, height, channels = struct.unpack_from("<8sIII", data, 0)
    require(magic == b"GXRTF32\0" and channels == 4,
            f"invalid present dump header: {path}")
    values = np.frombuffer(data, dtype="<f4", offset=20)
    require(values.size == width * height * 4,
            f"invalid present dump payload: {path}")
    image = values.reshape(height, width, 4)
    require(np.isfinite(image).all(), f"non-finite present dump: {path}")
    return image


def mean_abs_rgb(first, second):
    return float(np.abs(first[..., :3] - second[..., :3]).mean())


def capture(root, name, extra, width=WIDTH, height=HEIGHT):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    with audit.engine_default_settings():
        environment = audit.scene_env({
            **SOFTWARE,
            **BASE,
            "GX_RT_DUMP_DIR": str(directory),
            **extra,
        }, clean=True)
        result = audit.run_scene(
            "--showcase", environment, width=width, height=height,
            fps=60, timeout=180)
    require(result.returncode == 0,
            f"{name}: process failed ({result.returncode})\n"
            f"{result.stdout[-3000:]}")
    log = audit.strip_ansi(result.stdout or "")
    require("Renderer: llvmpipe" in log,
            f"{name}: llvmpipe renderer was not selected")
    records = DUMP_RE.findall(log)
    require(bool(records), f"{name}: present dump producer record missing")
    frames = {
        int(path.stem.split("_")[-1]): read_present(path)
        for path in sorted(directory.glob("postfx_*.gxrt"))
    }
    expected = [FIRST_FRAME, TARGET_FRAME, TARGET_FRAME + 1]
    require(sorted(frames) == expected,
            f"{name}: expected present frames {expected}, got {sorted(frames)}")
    for frame, image in frames.items():
        require(image.shape[:2] == (height, width),
                f"{name}: frame {frame} extent {image.shape[1]}x"
                f"{image.shape[0]}")
    return log, frames


def judge_rejection(label, warm, pre_effect, healthy, healthy_next, rejected,
                    recovered, tolerance=TOLERANCE, effect_floor=EFFECT_FLOOR):
    failures = []
    if rejected.shape != pre_effect.shape:
        failures.append(f"{label}: rejected extent differs")
        return failures
    effect = mean_abs_rgb(healthy, pre_effect)
    if effect <= effect_floor:
        failures.append(
            f"{label}: healthy effect invisible ({effect:.9f} <= "
            f"{effect_floor:g})")
    retained = mean_abs_rgb(rejected, pre_effect)
    if retained > tolerance:
        failures.append(
            f"{label}: rejected frame published ({retained:.9f} > "
            f"{tolerance:g})")
    if (mean_abs_rgb(pre_effect, warm) > tolerance
            and mean_abs_rgb(rejected, warm) <= tolerance):
        failures.append(f"{label}: rejected frame retained the warm frame")
    recovered_delta = mean_abs_rgb(recovered, healthy_next)
    if recovered_delta > tolerance:
        failures.append(
            f"{label}: recovery differs from clean effect-on "
            f"({recovered_delta:.9f} > {tolerance:g})")
    return failures


def check_motionblur(root):
    common = {
        "GX_T_MOTIONBLUR": "1",
        "GX_CAM_SPIN": "3",
        "GX_T_DOF": "0",
    }
    _, off = capture(root, "mb_off", {**common, "GX_T_MOTIONBLUR": "0"})
    _, healthy = capture(root, "mb_on", common)
    arms = (
        ("draw", "GX_T_MOTIONBLUR_DRAW_REJECT_FRAME",
         f"MOTIONBLUR: frame={TARGET_FRAME} draw rejected"),
        ("copy", "GX_T_MOTIONBLUR_COPY_REJECT_FRAME",
         f"MOTIONBLUR: frame={TARGET_FRAME} copy rejected"),
    )
    for label, hook, marker in arms:
        log, frames = capture(root, f"mb_reject_{label}",
                              {**common, hook: str(TARGET_FRAME)})
        require(marker in log,
                f"motion blur {label}: rejection was not reported")
        failures = judge_rejection(
            f"motion blur {label}", off[FIRST_FRAME], off[TARGET_FRAME],
            healthy[TARGET_FRAME], healthy[TARGET_FRAME + 1],
            frames[TARGET_FRAME], frames[TARGET_FRAME + 1])
        require(not failures, "; ".join(failures))
        print(f"  motion blur {label}: pre-effect frame retained, "
              f"frame 21 recovered")


def check_dof(root):
    common = {
        "GX_T_DOF": "1",
        "GX_T_DOFFOCAL": "1.0",
        "GX_T_DOFRANGE": "0.5",
        "GX_T_MOTIONBLUR": "0",
    }
    _, off = capture(root, "dof_off", {**common, "GX_T_DOF": "0"})
    _, healthy = capture(root, "dof_on", common)
    arms = (
        ("coc", "GX_T_DOF_COC_REJECT_FRAME",
         f"DOF: frame={TARGET_FRAME} coc rejected"),
        ("blurh", "GX_T_DOF_BLURH_REJECT_FRAME",
         f"DOF: frame={TARGET_FRAME} blurh rejected"),
        ("blurv", "GX_T_DOF_BLURV_REJECT_FRAME",
         f"DOF: frame={TARGET_FRAME} blurv rejected"),
        ("composite", "GX_T_DOF_COMPOSITE_REJECT_FRAME",
         f"DOF: frame={TARGET_FRAME} composite rejected"),
        ("copy", "GX_T_DOF_COPY_REJECT_FRAME",
         f"DOF: frame={TARGET_FRAME} copy rejected"),
    )
    for label, hook, marker in arms:
        log, frames = capture(root, f"dof_reject_{label}",
                              {**common, hook: str(TARGET_FRAME)})
        require(marker in log, f"DOF {label}: rejection was not reported")
        failures = judge_rejection(
            f"DOF {label}", off[FIRST_FRAME], off[TARGET_FRAME],
            healthy[TARGET_FRAME], healthy[TARGET_FRAME + 1],
            frames[TARGET_FRAME], frames[TARGET_FRAME + 1])
        require(not failures, "; ".join(failures))
        print(f"  DOF {label}: pre-effect frame retained, frame 21 recovered")


def main():
    if not audit.BIN.is_file():
        print(f"POST_REJECT: binary missing: {audit.BIN}", file=sys.stderr)
        return 1
    try:
        os.makedirs("/tmp/opencode", exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gfx_post_reject_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            check_motionblur(root)
            check_dof(root)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"POST_REJECT: FAIL: {error}", file=sys.stderr)
        return 1
    print("POST_REJECT: PASS — rejected motion-blur draw/copy and DOF "
          "CoC/H/V/composite/copy stages retain the pre-effect frame and "
          "recover to the clean effect-on frame")
    return 0


if __name__ == "__main__":
    sys.exit(main())
