#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 reflection-limit witness. The as-built contract says a planar
#   receiver captures one reflection and excludes every planar receiver from
#   that color fill. This gate proves both halves per active plane: a
#   non-planar emissive object appears in the capture, while coplanar-visible
#   planar walls do not, and the same wall appears when it is no longer planar.
#   Each plane's native dump and frame-local depth binding are checked; the
#   plane-1-only exclusion mutation must fail.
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
MIN_FOG_PIXELS = 1000
MIN_FOG_MEAN = 0.001
MIN_BLUE_EXTENT = 100
BIND_RE = re.compile(
    r"PLANAR_BIND: path=(\S+) plane=(-?\d+) capture=(\d+) pair=(\d+) "
    r"bounce=(\d+) active=(\d+)")
BIND_DEPTH_RE = re.compile(
    r"PLANAR_BIND_DEPTH: frame=(\d+) plane=(\d+) pair=(\d+) bounce=(\d+) "
    r"color=(\d+) depth=(\d+) first=(\d+) legacy=(\d+)")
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


def fixture(left_planar, fog=False):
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
        "albedoTint": rgb((0, 255, 0)),
        "emissiveColor": rgb((0, 255, 0)),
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
    right = base_model(source, 0, (5.0, 1.0, 0.0), (5.0, 1.0, 10.0),
                       (0.0, 0.0, -90.0), **wall)
    right["params"].update({
        "reflectionNormal": [-1.0, 0.0, 0.0],
        "reflectionPlaneHeight": -5.0,
        "planarReflectionStrength": 1.0,
        "albedoTint": rgb((0, 255, 0)),
        "emissiveColor": rgb((0, 255, 0)),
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
        "Closed mirror room with green back/right walls and a red left wall. "
        "The blue object is the non-planar control; every plane capture must "
        "exclude the other planar walls.")
    data["state"].update({
        "ENABLE_PLANAR_REFLECTIONS": True,
        "ENABLE_SSR": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_TAA": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FOG": bool(fog),
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_SSAO": False,
        "ENABLE_VOLUME_FOG": bool(fog),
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
    data["models"] = [back, left, right, blue, glass]
    if fog:
        data["fogVolume"]["density"] = 0.02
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
    if (width, height) != (WIDTH, HEIGHT):
        raise RuntimeError(
            f"{path.name}: extent {width}x{height}, "
            f"expected {WIDTH}x{HEIGHT}")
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
    green = ((pixels[..., 1] > 2.0)
             & (pixels[..., 1] > 3.0 * pixels[..., 0])
             & (pixels[..., 1] > 3.0 * pixels[..., 2]))
    return int(red.sum()), int(blue.sum()), int(green.sum())


def blue_extent(pixels):
    blue = ((pixels[..., 2] > 2.0)
            & (pixels[..., 2] > 3.0 * pixels[..., 0])
            & (pixels[..., 2] > 3.0 * pixels[..., 1]))
    ys, xs = np.nonzero(blue)
    if len(xs) == 0:
        return None
    return (float(xs.mean()), float(ys.mean()),
            int(xs.max() - xs.min() + 1),
            int(ys.max() - ys.min() + 1))


def bright_count(pixels):
    return int((pixels.max(axis=2) > 0.1).sum())


def delta(first, second):
    difference = np.abs(first - second)
    return (float(difference.mean()),
            int((difference.max(axis=2) > 0.001).sum()),
            float(difference.max()))


def capture(run, tag, left_planar, plane, fog=False, extra_env=None):
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(fixture(left_planar, fog)))
    dump = run / tag
    dump.mkdir()
    environment = {
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_NO_AE": "1",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_T_PLANAR_CAPTURE_TRACE": "1",
        "GX_T_PLANAR_OWNER": "0",
        "GX_T_PLANAR_BIND_TRACE": "1",
        "GX_RT_VIEW": f"planar{plane}",
        "GX_RT_DUMP_DIR": str(dump),
        "GX_RT_DUMP_FRAME": str(FRAME),
    }
    if extra_env:
        environment.update(extra_env)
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
    expected = [0, 1, 2] if left_planar else [0, 1]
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
    depth_rows = [row for row in BIND_DEPTH_RE.findall(log)
                  if int(row[0]) == FRAME and int(row[1]) == plane]
    if not depth_rows:
        raise RuntimeError(
            f"{tag}: no frame-{FRAME} depth binding for plane {plane}")
    if any(int(row[2]) != 0 or int(row[3]) != 0
           or int(row[4]) <= 0 or int(row[5]) <= 0
           for row in depth_rows):
        raise RuntimeError(
            f"{tag}: invalid depth binding for plane {plane}: {depth_rows}")
    files = sorted(dump.glob(f"planar{plane}_{FRAME:06d}.gxrt"))
    if len(files) != 1:
        raise RuntimeError(
            f"{tag}: planar{plane} dump missing/stale ({len(files)} files)")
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
            limit0, limit_planes = capture(run, "planar_limit0", True, 0)
            limit1, _ = capture(run, "planar_limit1", True, 1)
            limit2, _ = capture(run, "planar_limit2", True, 2)
            control0, control_planes = capture(
                run, "nonplanar_control0", False, 0)
            control1, _ = capture(run, "nonplanar_control1", False, 1)
            l0_red, l0_blue, l0_green = color_counts(limit0)
            l1_red, l1_blue, l1_green = color_counts(limit1)
            l2_red, l2_blue, l2_green = color_counts(limit2)
            c0_red, c0_blue, c0_green = color_counts(control0)
            c1_red, c1_blue, c1_green = color_counts(control1)
            if l0_blue < MIN_BLUE or l1_blue < MIN_BLUE:
                raise RuntimeError(
                    "planar limit: non-planar object missing from a plane "
                    f"({l0_blue}/{l1_blue} blue pixels)")
            for plane, red, green in ((0, l0_red, l0_green),
                                      (1, l1_red, l1_green),
                                      (2, l2_red, l2_green)):
                if red > MAX_PLANE_RED:
                    raise RuntimeError(
                        f"planar limit: plane {plane} captured a planar wall "
                        f"({red} red pixels)")
                if green > MAX_PLANE_RED:
                    raise RuntimeError(
                        f"planar limit: plane {plane} captured a planar wall "
                        f"({green} green pixels)")
            for plane, pixels in ((1, limit1), (2, limit2)):
                if bright_count(pixels) < MIN_BLUE:
                    raise RuntimeError(
                        f"planar limit: plane {plane} capture is empty")
            extent0 = blue_extent(limit0)
            if extent0 is None:
                raise RuntimeError(
                    "planar limit: no blue object in plane 0")
            cx, cy, width0, height0 = extent0
            if not (0.2 * WIDTH <= cx <= 0.8 * WIDTH
                    and 0.2 * HEIGHT <= cy <= 0.8 * HEIGHT
                    and width0 >= MIN_BLUE_EXTENT
                    and height0 >= MIN_BLUE_EXTENT):
                raise RuntimeError(
                    "planar limit: plane 0 blue object outside the central ROI "
                    f"({cx:.1f},{cy:.1f} {width0}x{height0})")
            extent1 = blue_extent(limit1)
            if extent1 is None:
                raise RuntimeError(
                    "planar limit: no blue object in plane 1")
            cx1, cy1, width1, height1 = extent1
            if not (cx1 <= 0.25 * WIDTH
                    and 0.2 * HEIGHT <= cy1 <= 0.8 * HEIGHT
                    and width1 >= MIN_BLUE_EXTENT
                    and height1 >= MIN_BLUE_EXTENT):
                raise RuntimeError(
                    "planar limit: plane 1 blue object outside the left ROI "
                    f"({cx1:.1f},{cy1:.1f} {width1}x{height1})")
            if c0_blue < MIN_BLUE:
                raise RuntimeError(
                    f"non-planar control: object missing "
                    f"({c0_blue} blue pixels)")
            if bright_count(control1) < MIN_BLUE:
                raise RuntimeError("non-planar control: plane 1 is empty")
            if c0_red < MIN_RED:
                raise RuntimeError(
                    f"non-planar control: wall missing "
                    f"({c0_red} red pixels)")
            if c0_green > MAX_PLANE_RED or c1_green > MAX_PLANE_RED:
                raise RuntimeError(
                    "non-planar control: plane captured a planar wall "
                    f"({c0_green}/{c1_green} green pixels)")
            limit_red = max(l0_red, l1_red, l2_red)
            if c0_red - limit_red < MIN_RED_DELTA:
                raise RuntimeError(
                    f"planar limit: red delta too small "
                    f"({c0_red} - {limit_red})")
            #ai: GX-I202 — planar fog is a plane-0-only handoff. The skip hook
            #    gives the unfogged reference: plane 0 must change, plane 1
            #    must stay byte-identical.
            fog0, _ = capture(run, "fog_plane0", True, 0, fog=True)
            fog0_skip, _ = capture(
                run, "fog_plane0_skip", True, 0, fog=True,
                extra_env={"GX_T_FOG_SKIP_PLANAR": "1"})
            fog1, _ = capture(run, "fog_plane1", True, 1, fog=True)
            fog1_skip, _ = capture(
                run, "fog_plane1_skip", True, 1, fog=True,
                extra_env={"GX_T_FOG_SKIP_PLANAR": "1"})
            fog0_mean, fog0_pixels, fog0_max = delta(fog0, fog0_skip)
            fog1_mean, fog1_pixels, fog1_max = delta(fog1, fog1_skip)
            if fog0_pixels < MIN_FOG_PIXELS or fog0_mean < MIN_FOG_MEAN:
                raise RuntimeError(
                    "planar fog: plane 0 did not receive the fog handoff "
                    f"(mean={fog0_mean:.6f} pixels={fog0_pixels} "
                    f"max={fog0_max:.6f})")
            if fog1_max > 0.000001:
                raise RuntimeError(
                    "planar fog: plane 1 changed with the plane-0 skip hook "
                    f"(mean={fog1_mean:.6f} pixels={fog1_pixels} "
                    f"max={fog1_max:.6f})")
            print(
                "REFLECTION_LIMIT: PASS "
                f"planes={limit_planes}/{control_planes} "
                f"red={l0_red}/{l1_red}/{l2_red}->{c0_red}/{c1_red} "
                f"blue={l0_blue}/{l1_blue}/{l2_blue} "
                f"->{c0_blue}/{c1_blue} "
                f"green={l0_green}/{l1_green}/{l2_green}"
                f"->{c0_green}/{c1_green} "
                f"roi0={cx:.1f},{cy:.1f}/{width0}x{height0} "
                f"roi1={cx1:.1f},{cy1:.1f}/{width1}x{height1} "
                f"fog0={fog0_mean:.6f}/{fog0_pixels}/{fog0_max:.6f} "
                f"fog1={fog1_mean:.6f}/{fog1_pixels}/{fog1_max:.6f}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(f"REFLECTION_LIMIT: FAIL — {error}", file=sys.stderr)
        sys.exit(1)
