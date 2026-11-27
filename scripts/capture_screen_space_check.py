#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C01 — mirror/cube geometry must not read the main view's
#   Forward+ light grid, SSAO or contact map. The trace proves the capture
#   helper runs with main=0 and restores main=1; the main SSAO on/off delta
#   proves the restore, and the planar 3D ROI stays unchanged.
"""Check capture screen-space isolation and main-view restoration."""

import argparse
import re
from pathlib import Path
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "capture_screen_space_check"
WIDTH = 960
HEIGHT = 600
FRAME = 30
ROI = (100, 100, 960, 600)  # x0, y0, x1, y1; excludes the HUD
TRACE_RE = re.compile(
    r"CAPTURE_SCREEN_SPACE: main=(\d) ssao=(\d) contact=(\d) cluster=(\d)")
MIN_MAIN_DELTA = 5.0
MAX_PLANAR_DELTA = 0.01
MAX_PLANAR_PIXEL = 1.0


def capture(run, tag, ssao, planar, legacy=False, trace=False):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "1" if ssao else "0",
    }
    if planar:
        environment["GX_PLANAR_VIEW"] = "1"
    if legacy:
        environment["GX_T_CAPTURE_SCREEN_SPACE_LEGACY"] = "1"
    if trace:
        environment["GX_T_CAPTURE_SCREEN_SPACE_TRACE"] = "1"
    result = audit.run_scene(
        "--showcase-planar", audit.scene_env(environment, clean=True),
        binary=audit.BIN, width=WIDTH, height=HEIGHT, frames=FRAME + 1,
        shot_frame=FRAME, screenshot_dir=directory, timeout=180, check=True,
        clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "GL_DEBUG [HIGH]" in log or "[ ERROR" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    image = np.asarray(Image.open(shot).convert("RGB"), dtype=np.float64)
    return image, log


def roi(image):
    x0, y0, x1, y1 = ROI
    return image[y0:y1, x0:x1]


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        planar_off, off_log = capture(run, "planar_off", False, True, trace=True)
        planar_on, on_log = capture(run, "planar_on", True, True, trace=True)
        planar_legacy, legacy_log = capture(run, "planar_legacy", True, True,
            legacy=True, trace=True)
        main_off, _ = capture(run, "main_off", False, False)
        main_on, _ = capture(run, "main_on", True, False)

        off_trace = TRACE_RE.findall(off_log)
        on_trace = TRACE_RE.findall(on_log)
        legacy_trace = TRACE_RE.findall(legacy_log)
        if not off_trace or not any(row[0] == "0" for row in off_trace):
            raise RuntimeError("planar capture did not request main=0")
        if not any(row[0] == "1" for row in off_trace):
            raise RuntimeError("planar capture did not restore main=1")
        if not on_trace or not any(row[0] == "0" for row in on_trace):
            raise RuntimeError("SSAO-on capture did not request main=0")
        if legacy_trace and any(row[0] == "0" for row in legacy_trace):
            raise RuntimeError("legacy control still requested main=0")

        main_delta = float(np.abs(roi(main_on) - roi(main_off)).mean())
        planar_delta_map = np.abs(roi(planar_on) - roi(planar_off))
        planar_delta = float(planar_delta_map.mean())
        planar_pixel = float(planar_delta_map.max())
        planar_legacy_delta = float(np.abs(
            roi(planar_legacy) - roi(planar_off)).mean())
        if main_delta < MIN_MAIN_DELTA:
            raise RuntimeError(
                f"main SSAO delta lost: {main_delta:.3f}")
        if planar_delta > MAX_PLANAR_DELTA or planar_pixel > MAX_PLANAR_PIXEL:
            raise RuntimeError(
                f"planar capture consumed main SSAO: "
                f"mean={planar_delta:.4f} max={planar_pixel:.1f}")
        print("CAPTURE_SCREEN_SPACE_CHECK: PASS "
              f"main_delta={main_delta:.2f} "
              f"planar={planar_delta:.4f}/{planar_pixel:.1f} "
              f"legacy_capture={planar_legacy_delta:.4f} "
              f"trace={len(off_trace)}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"CAPTURE_SCREEN_SPACE_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
