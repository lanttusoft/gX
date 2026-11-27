#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 — content-attribution witness: shift the procedural sky/ground
#   transition independently and measure the curved-ball reflection band.
"""Check that the sky/ground transition changes the curved-ball reflection."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "sky_ground_band_check"
PRESET = ROOT / "resources/tools/reflection_systems_lab.json"
WIDTH = 1280
HEIGHT = 720
FRAME = 30
ROI = (540, 250, 740, 450)
MIN_CHANGED = 1000
MIN_MEAN = 1.0


def document():
    data = json.loads(PRESET.read_text())
    ball = data["models"][7]["params"]
    ball.update({
        "planarReflection": True,
        "nonPlanarReflection": True,
        "receiveSSR": False,
        "enableReflections": False,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneHeight": 0.0,
    })
    for camera in (data.get("camera"),
                   data.get("cameras", [{}])[0].get("view", {})):
        if isinstance(camera, dict):
            camera["position"] = [1.2, 1.15, -4.6]
            camera["target"] = [1.2, 0.72, 1.0]
    data["state"].update({
        "ENABLE_SSR": False,
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
        "ENABLE_SSAO": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_PLANAR_REFLECTIONS": True,
    })
    return data


def capture(run, tag, offset, preset):
    directory = run / tag
    directory.mkdir()
    path = run / (tag + ".json")
    path.write_text(json.dumps(preset))
    result = audit.run_scene(
        "--gfx", audit.scene_env({
            "GX_GFX_PRESET_LOAD": str(path),
            "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
            "GX_T_BLOOM": "0",
            "GX_T_TAA": "0",
            "GX_T_REFLECTION_F0": "1",
            "GX_T_SKY_GROUND_OFFSET": str(offset),
        }, clean=True),
        binary=BIN, width=WIDTH, height=HEIGHT, frames=FRAME + 1,
        shot_frame=FRAME, screenshot_dir=directory, timeout=180, check=True,
        extra_args=("--gfx-editor",), clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "GL_DEBUG [HIGH]" in log or "[ ERROR" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    return audit.load_rgb(shot)


def lower_band_peak(image):
    x0, y0, x1, y1 = ROI
    lum = image[y0:y1, x0:x1].mean(axis=2)
    row = np.abs(np.diff(lum, axis=0)).mean(axis=1)
    lower = row[60:170]
    return 60 + int(np.argmax(lower)), float(lower.max())


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        preset = document()
        baseline = capture(run, "zero", "0.0", preset)
        plus = capture(run, "plus", "0.25", preset)
        minus = capture(run, "minus", "-0.25", preset)
        x0, y0, x1, y1 = ROI
        changed = {}
        for tag, image in (("plus", plus), ("minus", minus)):
            delta = np.abs(image[y0:y1, x0:x1] - baseline[y0:y1, x0:x1])
            changed[tag] = (float(delta.mean()),
                            int((delta.max(axis=2) > 2.0).sum()))
        peaks = {tag: lower_band_peak(image) for tag, image in (
            ("zero", baseline), ("plus", plus), ("minus", minus))}
        if max(changed["plus"][1], changed["minus"][1]) < MIN_CHANGED:
            raise RuntimeError(
                "sky/ground offset did not change the ball: "
                f"{changed}")
        if max(changed["plus"][0], changed["minus"][0]) < MIN_MEAN:
            raise RuntimeError(
                "sky/ground offset change too weak: "
                f"{changed}")
        print("SKY_GROUND_BAND_CHECK: PASS "
              f"plus={changed['plus'][1]}px/{changed['plus'][0]:.3f} "
              f"minus={changed['minus'][1]}px/{changed['minus'][0]:.3f} "
              f"peaks={peaks}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"SKY_GROUND_BAND_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
