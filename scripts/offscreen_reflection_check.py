#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I104 — the opposite of screen-space. A bright cube sits entirely
#   behind the camera. The dynamic cubemap arm can reflect it through the
#   mirror sphere; the SSR arm, with its environment fallback disabled, cannot.
#   A hidden-cube baseline and an outside-ROI exact check prove the witness
#   colour is not leaking from the camera image.

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit


OUT = Path("/tmp/opencode/offscreen_reflection_check")
WIDTH = 1024
HEIGHT = 768
FRAME = 30
#ai: generous screen-space bound around the centred 1-unit sphere. The cube
#   reflection must stay inside it; the direct view must stay identical outside.
ROI = (0.30, 0.20, 0.70, 0.80)
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b|"
    r"\b0x502\b")
COMMON = {
    "GX_FIXED_DT": "0.0166666667",
    "GX_NO_AE": "1",
    "GX_T_HUD": "0",
    "GX_T_TAA": "0",
    "GX_T_FXAA": "0",
    "GX_T_SSAO": "0",
    "GX_T_BLOOM": "0",
    "GX_T_ENVAMBIENT": "0",
    "GX_T_SHADOWS": "0",
    "GX_T_POINT_SHADOWS": "0",
    "GX_T_COOKIES": "0",
    "GX_T_GODRAY": "0",
    "GX_T_PARTICLES": "0",
    "GX_T_LENSFLARE": "0",
    "GX_T_DOF": "0",
    "GX_T_MOTIONBLUR": "0",
    "GX_T_DECALS": "0",
    "GX_T_WIREFRAME": "0",
    "GX_T_FOG": "0",
    "GX_CAM_YAW": "0",
    "GX_CAM_PITCH": "0",
    "GX_CAM_DIST": "5",
    #ai: the corrected outgoing-ray box projection puts the head-on witness
    #    at the sphere centre; the legacy candidate remains unchanged.
    "GX_PROBE_BOX_CORRECT": "1",
}
CUBE_ARM = {"GX_T_REFL": "1", "GX_T_SSR": "0"}
HIDDEN = {"GX_OFFSCREEN_HIDE": "1"}
SSR_ARM = {"GX_T_REFL": "0", "GX_T_SSR": "1", "GX_T_SSRENV": "0"}


def capture(run, tag, overrides, binary):
    directory = run / tag
    directory.mkdir()
    environment = audit.scene_env({**COMMON, **overrides}, clean=True)
    result = audit.run_scene(
        "--showcase-offscreen", environment, binary=binary,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=120, check=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    errors = GL_ERROR.findall(log)
    if errors:
        raise RuntimeError(f"{tag}: {len(errors)} GL error line(s): {errors[0]}")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = np.asarray(Image.open(shot).convert("RGB"), dtype=np.int16)
    if not np.isfinite(image).all():
        raise RuntimeError(f"{tag}: non-finite pixels")
    return image


def roi_bounds(shape):
    height, width = shape[:2]
    x0, y0, x1, y1 = ROI
    return (int(height * y0), int(height * y1),
            int(width * x0), int(width * x1))


def roi(image):
    y0, y1, x0, x1 = roi_bounds(image.shape)
    return image[y0:y1, x0:x1]


def outside_roi(image):
    y0, y1, x0, x1 = roi_bounds(image.shape)
    mask = np.ones(image.shape[:2], dtype=bool)
    mask[y0:y1, x0:x1] = False
    return image[mask]


def green_mask(image):
    red, green, blue = image[..., 0], image[..., 1], image[..., 2]
    return ((green > 50) & (green > red * 1.35)
            & (green > blue * 1.35))


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(
            f"capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": int(delta.max()),
        "mean": float(delta.mean()),
        "changed_2": int((delta.max(axis=-1) > 2).sum()),
    }


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    cube = capture(run, "cube", CUBE_ARM, binary)
    hidden = capture(run, "hidden", {**CUBE_ARM, **HIDDEN}, binary)
    ssr = capture(run, "ssr", SSR_ARM, binary)
    ssr_hidden = capture(
        run, "ssr_hidden", {**SSR_ARM, **HIDDEN}, binary)
    repeat = capture(run, "repeat", CUBE_ARM, binary)

    cube_roi = roi(cube)
    hidden_roi = roi(hidden)
    ssr_roi = roi(ssr)
    cube_delta = compare(cube_roi, hidden_roi)
    ssr_delta = compare(ssr, ssr_hidden)
    repeat_delta = compare(cube, repeat)
    leak = compare(outside_roi(cube), outside_roi(hidden))

    cube_green = int(green_mask(cube_roi).sum())
    hidden_green = int(green_mask(hidden_roi).sum())
    ssr_green = int(green_mask(ssr_roi).sum())
    outside_green = int(green_mask(outside_roi(cube)).sum())

    require(cube_green >= 1000,
            f"cubemap arm did not show the off-screen cube: {cube_green} green px")
    require(hidden_green == 0,
            f"hidden-cube baseline has green pixels: {hidden_green}")
    require(ssr_green == 0,
            f"SSR arm saw the off-screen cube: {ssr_green} green px")
    require(cube_delta["mean"] >= 2.0
            and cube_delta["changed_2"] >= 1000
            and cube_delta["max"] >= 100,
            f"cubemap ROI change too small: {cube_delta}")
    require(ssr_delta["max"] == 0 and ssr_delta["changed_2"] == 0,
            f"SSR-only arm changed with a hidden cube: {ssr_delta}")
    require(leak["max"] == 0,
            f"off-screen cube leaked into the camera view: {leak}")
    require(outside_green == 0,
            f"off-screen cube colour visible outside the sphere: {outside_green}")
    require(repeat_delta["max"] == 0 and repeat_delta["changed_2"] == 0,
            f"cubemap arm is not deterministic: {repeat_delta}")

    metrics = {
        "cube_green": cube_green,
        "hidden_green": hidden_green,
        "ssr_green": ssr_green,
        "outside_green": outside_green,
        "cube_roi_delta": cube_delta,
        "ssr_delta": ssr_delta,
        "outside_leak": leak,
        "repeat": repeat_delta,
        "roi": ROI,
    }
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print("OFFSCREEN_REFLECTION_CHECK: PASS "
          f"cube_green={cube_green} hidden={hidden_green} ssr={ssr_green} "
          f"roi_changed={cube_delta['changed_2']} leak={leak['max']} "
          f"repeat={'exact' if repeat_delta['max'] == 0 else 'changed'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"OFFSCREEN_REFLECTION_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    target = args.out.resolve()
    if target.exists():
        shutil.rmtree(target)
    try:
        with audit.settings_preserved():
            checks(target, args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"OFFSCREEN_REFLECTION_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
