#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 — the planar capture must draw its sky from the mirrored camera.
#   The legacy control uses the main camera and must show ground instead of
#   sky in the same mirror RT, so the gate cannot pass by rendering nothing.
"""Check that the planar RT sky follows the mirrored camera."""

import argparse
from pathlib import Path
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit


OUT = audit.SCRATCH / "planar_sky_check"
WIDTH = 960
HEIGHT = 600
FRAME = 30
# Bottom-left sky patch: outside the sun glow and the debug HUD.
ROI = (40, 480, 250, 580)
MIN_EXACT_BLUE = 10.0
MIN_LEGACY_GREEN = 20.0


def capture(run, tag, legacy):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        # Present the mirror RT instead of the composited scene.
        "GX_PLANAR_VIEW": "1",
    }
    if legacy:
        environment["GX_T_PLANAR_SKY_LEGACY"] = "1"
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
    return np.asarray(Image.open(shot).convert("RGB"), dtype=np.float64)


def sky_mean(image):
    x0, y0, x1, y1 = ROI
    return image[y0:y1, x0:x1].reshape(-1, 3).mean(axis=0)


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        exact = sky_mean(capture(run, "exact", False))
        repeat = sky_mean(capture(run, "exact_repeat", False))
        legacy = sky_mean(capture(run, "legacy", True))
        if np.abs(exact - repeat).max() > 1.0:
            raise RuntimeError(
                "mirror sky repeat changed: "
                f"exact={exact.round(1)} repeat={repeat.round(1)}")
        exact_blue = float(exact[2] - exact[1])
        legacy_green = float(legacy[1] - legacy[2])
        if exact_blue < MIN_EXACT_BLUE or exact[2] <= exact[0]:
            raise RuntimeError(
                "mirrored sky is not sky-coloured: "
                f"mean={exact.round(1)} blue-green={exact_blue:.1f}")
        if legacy_green < MIN_LEGACY_GREEN or legacy[1] <= legacy[0]:
            raise RuntimeError(
                "legacy main-camera control did not show ground: "
                f"mean={legacy.round(1)} green-blue={legacy_green:.1f}")
        print("PLANAR_SKY_CHECK: PASS "
              f"exact_b-g={exact_blue:.1f} "
              f"legacy_g-b={legacy_green:.1f}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"PLANAR_SKY_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
