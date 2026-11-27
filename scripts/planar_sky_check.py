#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 — the planar capture must draw its sky from the mirrored camera.
#   The legacy control uses the main camera and must show ground instead of
#   sky in the same mirror RT, so the gate cannot pass by rendering nothing.
#ai: GX-I176 C11 — the diagnostic presents only a validated current capture,
#   uses the capture's own extent, and falls back to the composite when the
#   capture is stale. Repeat evidence is pixelwise, not an ROI mean.
"""Check that the planar RT sky follows the mirrored camera."""

import argparse
from pathlib import Path
import re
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
VIEW_RE = re.compile(
    r"PLANAR_VIEW: plane=(\d+) scene=(\d+) capture=(\d+) generation=(\d+) "
    r"valid=(\d) source=(\d+)x(\d+) dest=(\d+)x(\d+) fbo=(\d+) color=(\d+)")


def capture(run, tag, legacy=False, fail=False, view=True):
    directory = run / tag
    directory.mkdir()
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_PLANAR_VIEW_TRACE": "1",
    }
    if view:
        # Present the mirror RT instead of the composited scene.
        environment["GX_PLANAR_VIEW"] = "1"
    if legacy:
        environment["GX_T_PLANAR_SKY_LEGACY"] = "1"
    if fail:
        environment["GX_T_PLANAR_CAPTURE_FAIL"] = "0"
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
    rows = []
    for values in VIEW_RE.findall(log):
        rows.append({
            "plane": int(values[0]),
            "scene": int(values[1]),
            "capture": int(values[2]),
            "generation": int(values[3]),
            "valid": int(values[4]),
            "source": (int(values[5]), int(values[6])),
            "dest": (int(values[7]), int(values[8])),
            "fbo": int(values[9]),
            "color": int(values[10]),
        })
    return image, rows


def sky_mean(image):
    x0, y0, x1, y1 = ROI
    return image[y0:y1, x0:x1].reshape(-1, 3).mean(axis=0)


def pixel_delta(first, second):
    if first.shape != second.shape:
        raise RuntimeError(
            f"capture size mismatch {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return float(delta.mean()), float(delta.max()), int(
        (delta.max(axis=2) > 0).sum())


def assert_current(rows, tag):
    if not rows:
        raise RuntimeError(f"{tag}: PLANAR_VIEW trace missing")
    current = [row for row in rows if row["scene"] == FRAME]
    if len(current) != 1:
        raise RuntimeError(f"{tag}: frame {FRAME} trace count {len(current)}")
    row = current[0]
    if row["plane"] != 0 or row["valid"] != 1:
        raise RuntimeError(f"{tag}: not a valid plane-0 capture: {row}")
    if row["capture"] != row["scene"]:
        raise RuntimeError(f"{tag}: capture is not current: {row}")
    if row["generation"] == 0:
        raise RuntimeError(f"{tag}: capture generation missing: {row}")
    if row["source"] != (WIDTH, HEIGHT):
        raise RuntimeError(f"{tag}: source extent {row['source']}")
    if row["dest"] != (WIDTH, HEIGHT):
        raise RuntimeError(f"{tag}: dest extent {row['dest']}")
    if row["fbo"] == 0 or row["color"] == 0:
        raise RuntimeError(f"{tag}: capture handles missing: {row}")
    return row


def assert_stale(rows, tag):
    current = [row for row in rows if row["scene"] == FRAME]
    if len(current) != 1:
        raise RuntimeError(f"{tag}: frame {FRAME} trace count {len(current)}")
    row = current[0]
    if row["valid"] != 0:
        raise RuntimeError(f"{tag}: stale capture was presented: {row}")
    if row["capture"] != 0 or row["source"] != (0, 0):
        raise RuntimeError(f"{tag}: stale row still names a capture: {row}")
    return row


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        exact, exactRows = capture(run, "exact")
        repeat, repeatRows = capture(run, "exact_repeat")
        legacy, legacyRows = capture(run, "legacy", legacy=True)
        staleView, staleRows = capture(run, "stale_view", fail=True)
        staleBase, staleLogRows = capture(
            run, "stale_normal", fail=True, view=False)
        if staleLogRows:
            raise RuntimeError("stale_normal: diagnostic trace was emitted")
        exactRow = assert_current(exactRows, "exact")
        assert_current(repeatRows, "exact_repeat")
        assert_current(legacyRows, "legacy")
        assert_stale(staleRows, "stale_view")

        repeatMean, repeatMax, repeatPixels = pixel_delta(exact, repeat)
        if repeatMax != 0 or repeatPixels != 0:
            raise RuntimeError(
                "mirror repeat is not pixelwise exact: "
                f"mean={repeatMean} max={repeatMax} pixels={repeatPixels}")
        staleMean, staleMax, stalePixels = pixel_delta(staleView, staleBase)
        if staleMax != 0 or stalePixels != 0:
            raise RuntimeError(
                "stale diagnostic did not fall back to the composite: "
                f"mean={staleMean} max={staleMax} pixels={stalePixels}")
        viewMean, viewMax, viewPixels = pixel_delta(exact, staleBase)
        if viewMax < 16 or viewPixels < WIDTH * HEIGHT // 100:
            raise RuntimeError(
                "mirror view is not distinguishable from the composite: "
                f"mean={viewMean} max={viewMax} pixels={viewPixels}")

        exactMean = sky_mean(exact)
        legacyMean = sky_mean(legacy)
        exactBlue = float(exactMean[2] - exactMean[1])
        legacyGreen = float(legacyMean[1] - legacyMean[2])
        if exactBlue < MIN_EXACT_BLUE or exactMean[2] <= exactMean[0]:
            raise RuntimeError(
                "mirrored sky is not sky-coloured: "
                f"mean={exactMean.round(1)} blue-green={exactBlue:.1f}")
        if legacyGreen < MIN_LEGACY_GREEN or legacyMean[1] <= legacyMean[0]:
            raise RuntimeError(
                "legacy main-camera control did not show ground: "
                f"mean={legacyMean.round(1)} green-blue={legacyGreen:.1f}")
        print("PLANAR_SKY_CHECK: PASS "
              f"exact_b-g={exactBlue:.1f} "
              f"legacy_g-b={legacyGreen:.1f} "
              f"repeat=pixelwise stale=fallback "
              f"source={exactRow['source'][0]}x{exactRow['source'][1]}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"PLANAR_SKY_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
