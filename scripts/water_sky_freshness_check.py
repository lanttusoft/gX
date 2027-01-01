#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G08 water sky-source freshness gate. A water-only scene must render its
#   own cube; a suppressed or retired cube must fall through to the panorama
#   or flat sky, never a retained face set; a fresh procedural LUT wins.
"""Check that water samples only a current sky source."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit
import gfx_water_authoring_check as water_fixture


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "water_sky_freshness_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 60
CUBE_SKIP = 30
MIN_DIFF_MEAN = 1.0
MIN_IMAGE_MEAN = 5.0
#ai: GX-I364 — water sky sources are visible in the reflected sky band; the
#   flat background and near face-on water dilute the full-frame mean.
MIN_DIFF_HEIGHT = 128


def reflection_band(height):
    if height < MIN_DIFF_HEIGHT:
        raise RuntimeError(
            f"capture too short for reflection band: {height}")
    return height // 4, (3 * height) // 4
TRACE_RE = re.compile(
    r"WATER_SKY: frame=(\d+) route=(\w+) cubeReady=(\d) cubeFresh=(\d) "
    r"lutFresh=(\d) lutAge=(\d+) fallback=(\d)")


def document(ssr):
    data = water_fixture.fixture()
    data["state"].update({
        "ENABLE_WATER": True,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_PLANAR_REFLECTIONS": False,
        "ENABLE_SSR": bool(ssr),
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FOG": False,
        "ENABLE_PROCEDURAL_SKY": True,
    })
    data["camera"] = {"position": [0, 2, -10], "target": [0, 0, 0],
                      "up": [0, 1, 0], "fovy": 45, "projection": 0}
    return data


def capture(run, tag, ssr, environment=None):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(document(ssr)))
    values = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_DOCK_TRACE": "1",
        "GX_AI_INPUT": "0.2 key 295 1",
        "GX_T_WATER_SKY_TRACE": "1",
        "GX_NO_SETTINGS_SAVE": "1",
    }
    values.update(environment or {})
    result = audit.run_scene(
        "--gfx", audit.scene_env(values, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=180, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], log


def delta(first, second):
    if (first.shape != second.shape or first.ndim != 3
            or first.shape[2] != 3):
        raise RuntimeError("capture shape mismatch")
    if not np.isfinite(first).all() or not np.isfinite(second).all():
        raise RuntimeError("non-finite capture payload")
    start, end = reflection_band(first.shape[0])
    band = np.abs(first - second)[start:end]
    if band.size == 0:
        raise RuntimeError("empty reflection band")
    mean = float(band.mean())
    changed = float((band.max(axis=2) > 2.0).mean())
    if not np.isfinite(mean) or not np.isfinite(changed):
        raise RuntimeError("non-finite difference metric")
    return mean, changed


def require_difference(label, first, second):
    mean, _ = delta(first, second)
    if mean < MIN_DIFF_MEAN:
        raise RuntimeError(f"{label}: response too small ({mean:.3f})")
    return mean


def admission(log, label):
    matches = TRACE_RE.findall(log or "")
    if not matches:
        raise RuntimeError(f"{label}: missing WATER_SKY trace")
    frame, route, ready, fresh, lut_fresh, lut_age, fallback = matches[-1]
    if int(frame) != FRAME:
        raise RuntimeError(f"{label}: stale WATER_SKY frame {frame}")
    return {
        "frame": int(frame),
        "route": route,
        "cubeReady": int(ready),
        "cubeFresh": int(fresh),
        "lutFresh": int(lut_fresh),
        "lutAge": int(lut_age),
        "fallback": int(fallback),
    }


def require_admission(label, log, **expected):
    fields = admission(log, label)
    for key, value in expected.items():
        if fields[key] != value:
            raise RuntimeError(
                f"{label}: {key}={fields[key]} expected {value} ({fields})")
    return fields


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    lut, lut_log = capture(run, "lut", True)
    require_admission("lut", lut_log, route="lut", lutFresh=1,
                      lutAge=1, fallback=0)

    cube, cube_log = capture(run, "cube", False)
    require_admission("water-only cube", cube_log, route="cube",
                      cubeReady=1, cubeFresh=1, fallback=0)

    stale, stale_log = capture(run, "stale", False,
                               {"GX_T_CUBEMAP_SKIP_FROM": str(CUBE_SKIP)})
    require_admission("stale cube", stale_log, route="panorama",
                      cubeFresh=0, fallback=0)

    fallback, fallback_log = capture(run, "fallback", False, {
        "GX_T_CUBEMAP_SKIP_FROM": str(CUBE_SKIP),
        "GX_T_WATER_SKY_PANORAMA": "0"})
    require_admission("flat fallback", fallback_log, route="fallback",
                      cubeFresh=0, fallback=1)
    if float(fallback.mean()) < MIN_IMAGE_MEAN:
        raise RuntimeError("flat fallback image is black")

    lut_delta = require_difference("lut vs cube", lut, cube)
    stale_delta = require_difference("cube vs stale", cube, stale)
    fallback_delta = require_difference("cube vs fallback", cube, fallback)
    print("WATER_SKY_FRESHNESS_CHECK: PASS "
          f"lut-vs-cube={lut_delta:.3f} stale={stale_delta:.3f} "
          f"fallback={fallback_delta:.3f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"WATER_SKY_FRESHNESS_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"WATER_SKY_FRESHNESS_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
