#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: L05 shadow current-write admission gate. A warm producer is suppressed and
#   the consumer must fall back to lit transport, not sample the retained map;
#   a CSM-shaped light without array storage must upload the single-map VP/count.
"""Check that forward shadows require current-frame production."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit
import transparent_shadow_check as fixture_source


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "shadow_admission_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 40
SKIP_FROM = 20
SHADOW_DELTA = 15.0
ROI_TOP = 0.30
ROI_BOTTOM = 0.95
ROI_X0 = 0.05
ROI_X1 = 0.95
MIN_SHADOW_PX = 800
MAX_MATCH_MEAN = 0.5
MAX_MATCH_FRACTION = 0.01


def fixture(point, shadows, cascades=2):
    document = fixture_source.fixture(False, shadows, point)
    document["csm"]["cascadeCount"] = cascades
    return document


def capture(run, tag, document, environment=None):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(document))
    values = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_DOCK_TRACE": "1",
        "GX_AI_INPUT": "0.2 key 295 1",
        "GX_T_TAA": "0",
        "GX_T_SSR": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_T_SHADOW_ADMIT_TRACE": "1",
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


def roi(image):
    height, width = image.shape[:2]
    mask = np.zeros((height, width), dtype=bool)
    mask[int(height * ROI_TOP):int(height * ROI_BOTTOM),
         int(width * ROI_X0):int(width * ROI_X1)] = True
    return mask


def shadow_pixels(lit, shadowed):
    delta = lit.mean(axis=2) - shadowed.mean(axis=2)
    return int(((delta > SHADOW_DELTA) & roi(lit)).sum())


def delta(first, second):
    mask = roi(first)
    difference = np.abs(first - second)
    return (float(difference[mask].mean()),
            float((difference.max(axis=2) > 2.0)[mask].mean()))


def admission(log):
    lines = [line for line in log.splitlines() if "SHADOW_ADMIT:" in line]
    if not lines:
        raise RuntimeError("no SHADOW_ADMIT trace")
    fields = {}
    for token in lines[-1].split("SHADOW_ADMIT:", 1)[1].split():
        key, value = token.split("=", 1)
        fields[key] = int(value)
    return fields


def require_current(label, log, sun=None, cascades=None, point=None,
                    requested=None):
    fields = admission(log)
    for key, expected in (("sun", sun), ("cascades", cascades),
                          ("point", point), ("requested", requested)):
        if expected is not None and fields.get(key) != expected:
            raise RuntimeError(
                f"{label}: {key}={fields.get(key)} expected {expected} "
                f"({fields})")
    return fields


def require_match(label, first, second, allowed_mean=MAX_MATCH_MEAN,
                  allowed_fraction=MAX_MATCH_FRACTION):
    mean, fraction = delta(first, second)
    if mean > allowed_mean or fraction > allowed_fraction:
        raise RuntimeError(
            f"{label}: images differ by mean {mean:.3f} "
            f"(allowed {allowed_mean}) and {fraction:.3%} pixels "
            f"(allowed {allowed_fraction:.1%})")
    return mean, fraction


def require_shadow(label, lit, shadowed, minimum=MIN_SHADOW_PX):
    count = shadow_pixels(lit, shadowed)
    if count < minimum:
        raise RuntimeError(f"{label}: shadow too small ({count} px)")
    return count


def checks(out, binary):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    sun_on, sun_on_log = capture(run, "sun_single_on",
                                 fixture(False, True, 1))
    sun_off, _ = capture(run, "sun_off", fixture(False, False, 1))
    sun_count = require_shadow("single-map sun", sun_off, sun_on)
    require_current("single-map sun", sun_on_log, sun=1, cascades=1,
                    requested=1)

    sun_skip, sun_skip_log = capture(
        run, "sun_skip", fixture(False, True, 1),
        {"GX_T_SHADOW_SKIP_SUN": str(SKIP_FROM)})
    require_current("sun skip", sun_skip_log, sun=0, cascades=0,
                    requested=1)
    require_match("sun skip fallback", sun_skip, sun_off)

    csm_on, csm_on_log = capture(run, "sun_csm_on",
                                 fixture(False, True, 4))
    require_current("csm four", csm_on_log, sun=1, cascades=4,
                    requested=4)
    require_shadow("csm four", sun_off, csm_on)

    csm_missing, csm_missing_log = capture(
        run, "sun_csm_missing", fixture(False, True, 4),
        {"GX_T_CSM_STORAGE": "0"})
    require_current("csm missing storage", csm_missing_log, sun=1,
                    cascades=1, requested=4)
    require_match("csm single-map fallback", csm_missing, sun_on)

    point_on, point_on_log = capture(run, "point_on",
                                     fixture(True, True))
    point_off, _ = capture(run, "point_off", fixture(True, False))
    point_count = require_shadow("point", point_off, point_on)
    require_current("point", point_on_log, point=1)

    point_skip, point_skip_log = capture(
        run, "point_skip", fixture(True, True),
        {"GX_T_SHADOW_SKIP_POINT": str(SKIP_FROM)})
    require_current("point skip", point_skip_log, point=0)
    require_match("point skip fallback", point_skip, point_off)

    print("SHADOW_ADMISSION_CHECK: PASS "
          f"sun shadow={sun_count} px skip={delta(sun_skip, sun_off)[0]:.3f} "
          f"csm-missing={delta(csm_missing, sun_on)[0]:.3f} "
          f"point shadow={point_count} px "
          f"skip={delta(point_skip, point_off)[0]:.3f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"SHADOW_ADMISSION_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"SHADOW_ADMISSION_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
