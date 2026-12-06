#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I086 flat-sky fog endpoint witness. A fixed flat sky, a fogged floor
#   at near/mid/far rows, nonunit surface exposure, and matchVoidColor on.
#   The fixed arm must reach the sky color at the far floor and stay monotonic;
#   the legacy after-fog gain arm must diverge. HDR and true LDR arms are
#   separate, and the LDR arm must prove its route from the display trace.

import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audit_common as audit


OUT = audit.SCRATCH / "fog_sky_check"
WIDTH = 960
HEIGHT = 640
FRAMES = 90
SHOT_FRAME = 85
TOL = 2.5

#opencode: calibrated on --showcase-minimal's standard orbit. The sky is the
#   upper band, the fully fogged floor is the middle band, the mid-transition
#   band is below it, and the near floor is the bottom band.
SKY = (slice(20, 120), slice(700, 900))
FAR = (slice(320, 460), slice(300, 660))
MID = (slice(540, 570), slice(300, 660))
NEAR = (slice(620, 636), slice(300, 660))

BASE = {
    "GX_T_SKY": "0",
    "GX_T_DISTFOG": "1",
    "GX_FOG_NEAR": "9",
    "GX_FOG_FAR": "12",
    "GX_T_FOGMATCH": "1",
    "GX_T_EXPOSURE": "0.3",
    "GX_NO_AE": "1",
    "GX_T_BLOOMINT": "0",
    "GX_T_SSR": "0",
    "GX_T_REFL": "0",
    "GX_T_TAA": "0",
    "GX_T_FXAA": "0",
    "GX_T_GODRAY": "0",
    "GX_T_FOG": "0",
    "GX_T_PARTICLES": "0",
    "GX_T_DOF": "0",
    "GX_T_MOTIONBLUR": "0",
    "GX_T_LENSFLARE": "0",
    "GX_T_ENVAMBIENT": "0",
    "GX_T_COOKIES": "0",
    "GX_T_SHADOWS": "0",
    "GX_T_POINT_SHADOWS": "0",
    "GX_T_SSAO": "0",
    "GX_T_DECALS": "0",
    "GX_T_INSTANCING": "0",
    "GX_T_FRUSTUM": "0",
    "GX_T_VIGNETTE": "0",
    "GX_T_DITHER_MODE": "0",
    #ai: diff-based fixed-repeat audit; the showcase HUD carries live fps glyphs.
    "GX_T_HUD": "0",
    "GX_TONEMAP_TRACE": "1",
}


def capture(tag, hdr, legacy=False):
    directory = OUT / tag
    directory.mkdir(parents=True, exist_ok=True)
    for stale in directory.glob("gXss_*.png"):
        stale.unlink()
    env = dict(BASE)
    env["GX_T_BLOOM"] = "1" if hdr else "0"
    if legacy:
        env["GX_T_FOG_EXPOSURE_AFTER"] = "1"
    environment = audit.scene_env(env, clean=True)
    with audit.settings_preserved():
        result = audit.run_scene(
            "--showcase-minimal", environment, width=WIDTH, height=HEIGHT,
            fps=None, frames=FRAMES, shot_frame=SHOT_FRAME,
            screenshot_dir=directory, timeout=180, check=True)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    image = audit.load_rgb(shot)
    log = audit.strip_ansi(result.stdout or "")
    return image, log


def roi_mean(image, roi):
    return image[roi].mean(axis=(0, 1))


def residual(a, b):
    return float(np.abs(a - b).max())


def check_arm(name, image, log, hdr):
    failures = []
    sky = roi_mean(image, SKY)
    far = roi_mean(image, FAR)
    mid = roi_mean(image, MID)
    near = roi_mean(image, NEAR)
    if float(image[SKY].std(axis=(0, 1)).max()) > 2.0:
        failures.append(f"{name}: sky ROI is not flat")
    far_res = residual(far, sky)
    mid_res = residual(mid, sky)
    near_res = residual(near, sky)
    if far_res > TOL:
        failures.append(f"{name}: far floor residual {far_res:.2f} > {TOL}")
    if near_res < 10.0:
        failures.append(f"{name}: near floor residual {near_res:.2f} < 10")
    if not (far_res + 2.0 < mid_res < near_res - 2.0):
        failures.append(
            f"{name}: residual not monotonic far={far_res:.2f} "
            f"mid={mid_res:.2f} near={near_res:.2f}")
    if hdr:
        if "DISPLAY: raw=0" not in log:
            failures.append(f"{name}: HDR display trace missing")
        if "DISPLAY: LDR target=" in log:
            failures.append(f"{name}: HDR arm took the LDR route")
    else:
        if "DISPLAY: LDR target=" not in log:
            failures.append(f"{name}: LDR display trace missing")
        for field in ("unencoded=1", "exposure=0", "transfer=0"):
            if field not in log:
                failures.append(f"{name}: LDR trace missing {field}")
    return failures, (sky, far, mid, near), (far_res, mid_res, near_res)


def check_legacy(name, image, sky):
    far = roi_mean(image, FAR)
    far_res = residual(far, sky)
    if far_res < 10.0:
        return [f"{name}: legacy far residual {far_res:.2f} < 10"], far_res
    if float(far.mean()) >= float(sky.mean()) - 10.0:
        return [f"{name}: legacy far did not darken"], far_res
    return [], far_res


def main():
    global OUT
    if len(sys.argv) > 1:
        OUT = Path(sys.argv[1])
    OUT.mkdir(parents=True, exist_ok=True)

    failures = []
    rows = []
    for name, hdr in (("hdr", True), ("ldr", False)):
        fixed, fixed_log = capture(name + "_fixed", hdr)
        repeat, _ = capture(name + "_repeat", hdr)
        legacy, _ = capture(name + "_legacy", hdr, legacy=True)
        if not np.array_equal(fixed, repeat):
            failures.append(f"{name}: fixed repeat is not exact")
        arm_fail, values, residuals = check_arm(name, fixed, fixed_log, hdr)
        failures.extend(arm_fail)
        scenario = name.upper()
        legacy_fail, legacy_far = check_legacy(
            name, legacy, values[0])
        failures.extend(legacy_fail)
        rows.append((scenario, values, residuals, legacy_far))

    print("fog/sky flat endpoint")
    for scenario, values, residuals, legacy_far in rows:
        sky, far, mid, near = values
        far_res, mid_res, near_res = residuals
        print(f"  {scenario} sky={sky.round(1)} far={far.round(1)} "
              f"mid={mid.round(1)} near={near.round(1)}")
        print(f"  {scenario} residual far={far_res:.2f} mid={mid_res:.2f} "
              f"near={near_res:.2f} legacy_far={legacy_far:.2f}")

    if failures:
        for failure in failures:
            print("FAIL: " + failure, file=sys.stderr)
        return 1
    print("FOG-SKY CHECK: PASS — flat endpoint reaches sky; legacy gain fails")
    return 0


if __name__ == "__main__":
    sys.exit(main())
