#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I200 — calm-water object-reflection pin. The water surface samples the
#   dynamic cubemap; the fixture's single emissive cube is the only object, so
#   removing it must remove the mirrored band while open water and sky stay
#   unchanged. The old SSR-on/off ROI measured the sky-reflection route rather
#   than the water's object reflection.

import sys

import numpy as np
from PIL import Image

import audit_common as audit


BIN = audit.BIN
OUT = audit.SCRATCH / "water_check"
WIDTH, HEIGHT = 1024, 768
FRAMES, SHOT_FRAME = 31, 30
#ai: fixed fixture geometry — the cube body ends near row 448 at this camera;
#    the ROI starts below it so only the mirrored band is measured.
OBJECT_ROI = ((460, 640), (350, 660))
CONTROL_ROIS = {
    "open-left": ((460, 640), (80, 300)),
    "open-right": ((460, 640), (720, 940)),
    "sky-top": ((0, 60), (0, WIDTH)),
}
OBJECT_MEAN_MIN = 8.0
OBJECT_FRAC_MIN = 0.5
CONTROL_MEAN_MAX = 1.0
REFLECTION_RED_MIN = 50.0


def capture(absent):
    tag = "absent" if absent else "present"
    directory = OUT / tag
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob("gXss_*.png"):
        old.unlink()
    env = audit.scene_env({
        "GX_NO_AE": "1",
        "GX_T_SSR": "0",
        "GX_T_HUD": "0",
        "GX_T_WATER_FIXTURE": "2",
        "GX_FIXED_DT": "0.0166666667",
    }, clean=True)
    if absent:
        env["GX_T_MODEL_UNLOAD_FRAME"] = "20"
    result = audit.run_scene(
        "--showcase-water", env, width=WIDTH, height=HEIGHT, fps=None,
        frames=FRAMES, shot_frame=SHOT_FRAME, screenshot_dir=directory,
        timeout=180, check=False, extra_args=("--seed", "1337"))
    log = audit.strip_ansi(result.stdout or "")
    if result.returncode != 0 or "[ ERROR ]" in log or "GL_DEBUG [HIGH]" in log:
        raise RuntimeError(f"{tag}: engine/GL error (exit {result.returncode})")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot produced")
    frame = np.asarray(Image.open(shot).convert("RGB"), dtype=np.float32)
    if frame.shape[:2] != (HEIGHT, WIDTH):
        raise RuntimeError(
            f"{tag}: capture extent {frame.shape[1]}x{frame.shape[0]}")
    if not np.isfinite(frame).all():
        raise RuntimeError(f"{tag}: non-finite pixels")
    return frame


def stats(diff, roi):
    (row0, row1), (col0, col1) = roi
    region = diff[row0:row1, col0:col1]
    return float(region.mean()), float((region > 2.0).mean())


def main():
    if not BIN.is_file():
        print(f"WATER-CHECK: missing binary: {BIN}", file=sys.stderr)
        return 1
    try:
        with audit.engine_default_settings():
            present = capture(False)
            present_repeat = capture(False)
            absent = capture(True)
            absent_repeat = capture(True)
        for label, first, second in (("present", present, present_repeat),
                                     ("absent", absent, absent_repeat)):
            drift = float(np.abs(first - second).max())
            if drift > 1.0:
                raise RuntimeError(
                    f"{label} is not repeatable: max delta {drift:.3f}")

        diff = np.abs(present - absent).mean(axis=2)
        print(f"capture extent: {WIDTH}x{HEIGHT}")
        print("                     mean   frac>2")
        results = {}
        for name, roi in {"object-reflection": OBJECT_ROI,
                          **CONTROL_ROIS}.items():
            results[name] = stats(diff, roi)
            print(f"{name:20s} {results[name][0]:6.3f}  "
                  f"{results[name][1]:6.4f}")

        (row0, row1), (col0, col1) = OBJECT_ROI
        reflection = present[row0:row1, col0:col1].mean(axis=(0, 1))
        print("reflection color: mean RGB "
              f"{tuple(round(float(v), 1) for v in reflection)}")
        if (reflection[0] < REFLECTION_RED_MIN
                or not reflection[0] > reflection[1] > reflection[2]):
            raise RuntimeError(
                "object reflection is missing or not cube-tinted: "
                f"RGB={tuple(round(float(v), 1) for v in reflection)}")

        mean, frac = results["object-reflection"]
        if mean < OBJECT_MEAN_MIN or frac < OBJECT_FRAC_MIN:
            raise RuntimeError(
                f"object-reflection: mirrored cube outside gate "
                f"(mean={mean:.3f}, frac={frac:.4f})")
        for name in CONTROL_ROIS:
            if results[name][0] > CONTROL_MEAN_MAX:
                raise RuntimeError(
                    f"{name}: object removal disturbed the control "
                    f"(mean={results[name][0]:.3f})")
        print("WATER-CHECK: PASS")
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"WATER-CHECK: FAIL — {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
