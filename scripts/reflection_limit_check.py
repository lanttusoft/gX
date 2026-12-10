#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 reflection-limit witness. The as-built contract says a planar
#   receiver captures one reflection and excludes every planar receiver from
#   that color fill. This gate proves both halves: a non-planar emissive object
#   appears in the capture, while a coplanar-visible planar wall does not, and
#   the same wall appears when it is no longer planar.
"""Check the single-bounce planar capture inclusion limit."""

import argparse
import copy
import json
import re
import struct
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "reflection_limit_check"
WIDTH = 640
HEIGHT = 480
FRAME = 20
EMISSIVE = 8.0
MIN_BLUE = 120
MIN_RED = 120
MAX_PLANE_RED = 20
MIN_RED_DELTA = 80
BIND_RE = re.compile(
    r"PLANAR_BIND: path=(\S+) plane=(-?\d+) capture=(\d+) pair=(\d+) "
    r"bounce=(\d+) active=(\d+)")
MAGIC = b"GXRTF32\x00"


def rgb(value):
    return [int(value[0]), int(value[1]), int(value[2]), 255]


def base_model(data, index, pos, scale, rotation, **params):
    model = copy.deepcopy(data["models"][index])
    model["params"]["pos"] = [float(v) for v in pos]
    model["params"]["scale"] = [float(v) for v in scale]
    model["params"]["rotation"] = [float(v) for v in rotation]
    model["params"].update(params)
    return model


def fixture(left_planar):
    source = json.loads(
        (audit.ROOT / "resources/tools/axis_mirrors.json").read_text())
    wall = {
        "planarReflection": True,
        "receiveSSR": False,
        "enableReflections": False,
        "usePBR": False,
        "metalness": 0.0,
        "roughness": 1.0,
        "albedo": 1.0,
        "emissiveFactor": EMISSIVE,
        "emissiveColor": rgb((0, 0, 0)),
        "albedoTint": rgb((255, 255, 255)),
    }
    back = base_model(source, 3, (0.0, 1.0, 5.0), (5.0, 1.0, 10.0),
                      (0.0, 90.0, -90.0), **wall)
    back["params"].update({
        "reflectionNormal": [0.0, 0.0, -1.0],
        "reflectionPlaneHeight": -5.0,
        "planarReflectionStrength": 1.0,
    })
    left = base_model(source, 2, (-5.0, 1.0, 0.0), (5.0, 1.0, 10.0),
                      (0.0, 0.0, 90.0), **wall)
    left["params"].update({
        "planarReflection": bool(left_planar),
        "reflectionNormal": [1.0, 0.0, 0.0],
        "reflectionPlaneHeight": -5.0,
        "planarReflectionStrength": 1.0,
        "emissiveColor": rgb((255, 0, 0)),
        "albedoTint": rgb((255, 0, 0)),
    })
    blue = base_model(source, 5, (0.0, 1.5, 2.0), (2.0, 2.0, 2.0),
                      (0.0, 0.0, 0.0), **wall)
    blue["path"] = "resources/model/primitive/cube.glb"
    blue["useTextures"] = False
    blue["params"].update({
        "planarReflection": False,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneHeight": 0.0,
        "emissiveColor": rgb((0, 0, 255)),
        "albedoTint": rgb((0, 0, 255)),
    })
    glass = base_model(source, 5, (-2.5, 1.5, -2.0), (1.0, 1.0, 1.0),
                       (0.0, 0.0, 0.0), **wall)
    glass["path"] = "resources/model/primitive/sphere.glb"
    glass["useTextures"] = False
    glass["params"].update({
        "planarReflection": True,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneHeight": 0.0,
        "enableRefraction": True,
        "enableBlending": True,
        "blendOpacity": 1.0,
        "refractiveIndex": 1.5,
        "receiveSSR": True,
        "usePBR": True,
        "metalness": 0.0,
        "roughness": 0.1,
        "albedoTint": rgb((255, 255, 255)),
        "emissiveColor": rgb((0, 0, 0)),
    })
    data = copy.deepcopy(source)
    data["name"] = "Reflection limit lab"
    data["description"] = (
        "Closed mirror wall plus one non-planar emissive object. The left wall "
        "is planar in the limit arm and non-planar in the control arm.")
    data["state"].update({
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_SSR": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_TAA": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FOG": False,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_SSAO": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_GODRAYS": False,
        "ENABLE_LENS_FLARE": False,
        "ENABLE_DIFFRACTION": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "ENABLE_FXAA": False,
        "msaaLevel": 0,
    })
    camera = {
        "position": [8.0, 2.0, -8.0],
        "target": [-2.0, 1.0, 5.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    data["camera"] = camera
    data["cameras"] = [{"name": "Camera 1", "description": "", "view": camera}]
    data["models"] = [back, left, blue, glass]
    data["lights"] = []
    data["textures"] = []
    return data


def read_gxrt(path):
    raw = path.read_bytes()
    if len(raw) < 20 or raw[:8] != MAGIC:
        raise RuntimeError(f"{path.name}: bad GXRT header")
    width, height, channels = struct.unpack("<III", raw[8:20])
    if channels < 3 or width == 0 or height == 0:
        raise RuntimeError(
            f"{path.name}: invalid {width}x{height}x{channels}")
    need = 20 + width * height * channels * 4
    if len(raw) != need:
        raise RuntimeError(
            f"{path.name}: {len(raw)} bytes, expected {need}")
    pixels = np.frombuffer(raw[20:], dtype="<f4").reshape(
        height, width, channels)[..., :3]
    if not np.isfinite(pixels).all():
        raise RuntimeError(f"{path.name}: non-finite pixel")
    return pixels


def color_counts(pixels):
    red = ((pixels[..., 0] > 2.0)
           & (pixels[..., 0] > 3.0 * pixels[..., 1])
           & (pixels[..., 0] > 3.0 * pixels[..., 2]))
    blue = ((pixels[..., 2] > 2.0)
            & (pixels[..., 2] > 3.0 * pixels[..., 0])
            & (pixels[..., 2] > 3.0 * pixels[..., 1]))
    return int(red.sum()), int(blue.sum())


def capture(run, tag, left_planar):
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(fixture(left_planar)))
    dump = run / tag
    dump.mkdir()
    environment = {
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_NO_AE": "1",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_T_PLANAR_OWNER": "0",
        "GX_RT_VIEW": "planar0",
        "GX_RT_DUMP_DIR": str(dump),
        "GX_RT_DUMP_FRAME": str(FRAME),
    }
    result = audit.run_scene(
        "--gfx", audit.scene_env(environment, clean=True),
        width=WIDTH, height=HEIGHT, frames=FRAME + 10, shot_frame=FRAME,
        timeout=240, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (run / (tag + ".log")).write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: exit {result.returncode}")
    if "Preset loaded" not in log:
        raise RuntimeError(f"{tag}: preset did not load")
    if "GL_DEBUG [HIGH]" in log or "[ ERROR ]" in log:
        raise RuntimeError(f"{tag}: engine/GL error")
    planes = sorted({int(row[1]) for row in BIND_RE.findall(log)
                     if int(row[2]) == 1 and int(row[5]) == 1})
    expected = [0, 1] if left_planar else [0]
    if planes != expected:
        raise RuntimeError(
            f"{tag}: planar receivers {planes}, expected {expected}")
    glass_rows = [row for row in BIND_RE.findall(log)
                  if "sphere.glb" in row[0]]
    if not glass_rows:
        raise RuntimeError(
            f"{tag}: refractive planar model missing from the trace")
    if any(int(row[2]) != 0 or int(row[5]) != 0 for row in glass_rows):
        raise RuntimeError(
            f"{tag}: refractive planar receiver was active: {glass_rows}")
    files = sorted(dump.glob(f"planar0_{FRAME:06d}.gxrt"))
    if len(files) != 1:
        raise RuntimeError(
            f"{tag}: planar0 dump missing/stale ({len(files)} files)")
    return read_gxrt(files[0]), planes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    with audit.settings_clean():
        with audit.scratch_run(
                "reflection_limit_check", root=out, keep=args.keep) as run:
            limit, limit_planes = capture(run, "planar_limit", True)
            control, control_planes = capture(run, "nonplanar_control", False)
            limit_red, limit_blue = color_counts(limit)
            control_red, control_blue = color_counts(control)
            if limit_blue < MIN_BLUE:
                raise RuntimeError(
                    f"planar limit: non-planar object missing "
                    f"({limit_blue} blue pixels)")
            if limit_red > MAX_PLANE_RED:
                raise RuntimeError(
                    f"planar limit: planar wall appeared in the capture "
                    f"({limit_red} red pixels)")
            if control_blue < MIN_BLUE:
                raise RuntimeError(
                    f"non-planar control: object missing "
                    f"({control_blue} blue pixels)")
            if control_red < MIN_RED:
                raise RuntimeError(
                    f"non-planar control: wall missing "
                    f"({control_red} red pixels)")
            if control_red - limit_red < MIN_RED_DELTA:
                raise RuntimeError(
                    f"planar limit: red delta too small "
                    f"({control_red} - {limit_red})")
            print(
                "REFLECTION_LIMIT: PASS "
                f"planes={limit_planes}/{control_planes} "
                f"red={limit_red}->{control_red} "
                f"blue={limit_blue}/{control_blue}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(f"REFLECTION_LIMIT: FAIL — {error}", file=sys.stderr)
        sys.exit(1)
