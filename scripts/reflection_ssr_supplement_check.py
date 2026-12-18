#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 SSR-supplement witness. A metal sphere's SSR hit on a planar wall
#   must carry the wall's planar reflection of a green object that is behind
#   the camera. The object is not in the main scene color, so the green can
#   only reach the SSR map through the planar reflection: a second reflective
#   surface on visible content. The gate pins the sphere ROI, accepted geometry
#   hit UVs in the wall ROI, retained confidence, the pre-SSR wall color, and a
#   rejected-march negative control. Planar-off and object-off are exact
#   controls; bounce-0 isolates the primary hit.
"""Check that SSR supplements a planar reflection with a visible second surface."""

import argparse
import copy
import json
import struct
import sys
from pathlib import Path

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "reflection_ssr_supplement_check"
WIDTH = 640
HEIGHT = 480
FRAME = 30
MIN_GREEN = 40
MAX_CONTROL = 12
MIN_DELTA = 30
SPHERE_ROI = (200, 120, 420, 380)
WALL_UV = (0.10, 0.20, 0.60, 0.80)
MIN_ALPHA_GREEN = 0.99
MIN_PRE_GREEN = 0.95


def rgb(value):
    return [int(value[0]), int(value[1]), int(value[2]), 255]


def fixture(planar, green):
    source = json.loads(
        (audit.ROOT / "resources/tools/axis_mirrors_ssr.json").read_text())
    wall = copy.deepcopy(source["models"][3])
    wall["params"].update({
        "planarReflection": bool(planar),
        "receiveSSR": False,
        "enableReflections": False,
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedo": 1.0,
        "albedoTint": rgb((255, 255, 255)),
        "emissiveColor": rgb((0, 0, 0)),
        "emissiveFactor": 0.0,
        "reflectionNormal": [0.0, 0.0, -1.0],
        "reflectionPlaneHeight": -5.0,
        "planarReflectionStrength": 1.0,
    })
    sphere = copy.deepcopy(source["models"][6])
    sphere["params"].update({
        "pos": [0.0, 1.5, 0.0],
        "scale": [1.0, 1.0, 1.0],
        "usePBR": True,
        "metalness": 1.0,
        "roughness": 0.02,
        "albedo": 1.0,
        "albedoTint": rgb((255, 255, 255)),
        "emissiveColor": rgb((0, 0, 0)),
        "emissiveFactor": 0.0,
        "receiveSSR": True,
        "enableReflections": False,
        "planarReflection": False,
        "nonPlanarReflection": False,
    })
    models = [wall, sphere]
    if green:
        marker = copy.deepcopy(source["models"][5])
        marker["path"] = "resources/model/primitive/cube.glb"
        marker["useTextures"] = False
        marker["params"].update({
            "pos": [5.0, 2.0, -12.0],
            "scale": [4.0, 4.0, 4.0],
            "rotation": [0.0, 0.0, 0.0],
            "usePBR": False,
            "metalness": 0.0,
            "roughness": 1.0,
            "albedo": 1.0,
            "albedoTint": rgb((0, 255, 0)),
            "emissiveColor": rgb((0, 255, 0)),
            "emissiveFactor": 8.0,
            "receiveSSR": False,
            "enableReflections": False,
            "planarReflection": False,
            "nonPlanarReflection": False,
        })
        models.append(marker)
    data = copy.deepcopy(source)
    data["name"] = "SSR supplement lab"
    data["description"] = (
        "Metal sphere reflects a planar wall that reflects a green object "
        "behind the camera. The green object is absent from the main scene.")
    data["state"].update({
        "ENABLE_SSR": True,
        "SSR_HDR": True,
        "ENABLE_PLANAR_REFLECTIONS": bool(planar),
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
    data["ssr"]["resolutionDivisor"] = 1
    camera = {
        "position": [0.0, 2.0, -8.0],
        "target": [0.0, 2.0, 5.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    data["camera"] = camera
    data["cameras"] = [{"name": "Camera 1", "description": "", "view": camera}]
    data["models"] = models
    data["lights"] = []
    data["textures"] = []
    return data


def green_mask(pixels):
    if not np.isfinite(pixels).all():
        raise RuntimeError("non-finite green mask payload")
    return ((pixels[..., 1] > 0.5)
            & (pixels[..., 1] > 2.0 * pixels[..., 0])
            & (pixels[..., 1] > 2.0 * pixels[..., 2]))


def green_count(pixels):
    return int(green_mask(pixels).sum())


def read_rgba(path):
    raw = path.read_bytes()
    if len(raw) < 20 or raw[:8] != b"GXRTF32\0":
        raise RuntimeError(f"{path}: invalid RT dump header")
    width, height, channels = struct.unpack("<III", raw[8:20])
    if channels < 4 or width == 0 or height == 0:
        raise RuntimeError(f"{path}: invalid {width}x{height}x{channels}")
    values = np.frombuffer(raw[20:], dtype="<f4")
    decoded = values.reshape(height, width, channels)
    if not np.isfinite(decoded).all():
        raise RuntimeError(f"{path}: non-finite RT payload")
    return decoded[..., :4]


def read_hdr(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:8] != b"GXHDR1\0\0":
        raise RuntimeError(f"{path}: invalid HDR dump header")
    width, height, channels = struct.unpack_from("<III", data, 8)
    if (width, height, channels) != (WIDTH, HEIGHT, 4):
        raise RuntimeError(f"{path}: invalid HDR dump extent")
    decoded = np.frombuffer(data, dtype="<f4", offset=20).reshape(
        height, width, channels)
    if not np.isfinite(decoded).all():
        raise RuntimeError(f"{path}: non-finite HDR payload")
    return decoded[..., :3]


def capture_pixels(run, tag, planar, green, extra_env=None, hdr=False,
                   require_dump=True):
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(fixture(planar, green)))
    dump = run / tag
    dump.mkdir()
    environment = {
        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
        "GX_NO_AE": "1",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_EDITOR_DEFAULT_SCENE": "0",
        "GX_T_SSRENV": "0",
        "GX_T_SSR_RES": "1",
        "GX_RT_VIEW": "ssr",
        "GX_RT_DUMP_DIR": str(dump),
        "GX_RT_DUMP_FRAME": str(FRAME),
    }
    if extra_env:
        environment.update(extra_env)
    if hdr:
        environment.update({
            "GX_T_HDRDUMP": "1",
            "GX_HDRDUMP_FRAME": str(FRAME),
            "GX_HDRDUMP_PATH": str(dump / "hdr.bin"),
        })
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
    if hdr:
        return read_hdr(dump / "hdr.bin")
    files = sorted(dump.glob(f"ssr_{FRAME:06d}.gxrt"))
    if not files:
        if require_dump:
            raise RuntimeError(f"{tag}: SSR dump missing/stale (0 files)")
        return None
    if len(files) != 1:
        raise RuntimeError(
            f"{tag}: SSR dump missing/stale ({len(files)} files)")
    return read_rgba(files[0])


def capture(run, tag, planar, green):
    return green_count(capture_pixels(run, tag, planar, green))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    with audit.settings_clean():
        with audit.scratch_run(
                "reflection_ssr_supplement_check", root=out,
                keep=args.keep) as run:
            base_pixels = capture_pixels(
                run, "planar_on_object_on", True, True)
            base = green_count(base_pixels)
            green = green_mask(base_pixels)
            no_planar = capture(run, "planar_off_object_on", False, True)
            no_object = capture(run, "planar_on_object_off", True, False)
            control = max(no_planar, no_object)
            if base < MIN_GREEN:
                raise RuntimeError(
                    f"SSR supplement missing ({base} green pixels)")
            if no_planar > MAX_CONTROL:
                raise RuntimeError(
                    f"planar-off control still has green ({no_planar})")
            if no_object > MAX_CONTROL:
                raise RuntimeError(
                    f"object-off control still has green ({no_object})")
            if base - control < MIN_DELTA:
                raise RuntimeError(
                    f"SSR supplement delta too small "
                    f"({base} - {control})")

            alpha_green = int((green & (base_pixels[..., 3] > 0.01)).sum())
            if alpha_green < int(base * MIN_ALPHA_GREEN):
                raise RuntimeError(
                    f"SSR supplement lost confidence "
                    f"({alpha_green}/{base} with alpha > 0.01)")
            ys, xs = np.nonzero(green)
            if xs.min() < SPHERE_ROI[0] or xs.max() > SPHERE_ROI[2] \
                    or ys.min() < SPHERE_ROI[1] or ys.max() > SPHERE_ROI[3]:
                raise RuntimeError(
                    "SSR supplement green outside the sphere ROI "
                    f"(x {xs.min()}..{xs.max()}, y {ys.min()}..{ys.max()})")

            hit = capture_pixels(
                run, "hit_record", True, True,
                extra_env={"GX_T_SSRDEBUG": "36"})
            u = hit[..., 0]
            v = hit[..., 1]
            state = hit[..., 3]
            if np.any(state[green] != 1.0):
                raise RuntimeError(
                    "SSR supplement pixel is not an accepted geometry hit")
            if np.any(u[green] < WALL_UV[0]) or np.any(u[green] > WALL_UV[2]) \
                    or np.any(v[green] < WALL_UV[1]) \
                    or np.any(v[green] > WALL_UV[3]):
                raise RuntimeError(
                    "SSR supplement hit UV is outside the wall ROI")

            pre = capture_pixels(run, "pre_ssr", True, True, hdr=True)
            xi = np.clip((u * WIDTH).astype(int), 0, WIDTH - 1)
            yi = np.clip((v * HEIGHT).astype(int), 0, HEIGHT - 1)
            pre_green = int((green
                & (pre[yi, xi, 1] > 2.0 * pre[yi, xi, 0])
                & (pre[yi, xi, 1] > 2.0 * pre[yi, xi, 2])).sum())
            if pre_green < int(base * MIN_PRE_GREEN):
                raise RuntimeError(
                    f"SSR supplement is not the pre-SSR wall color "
                    f"({pre_green}/{base} green)")

            bounce0 = capture_pixels(
                run, "bounce0", True, True,
                extra_env={"GX_SSR_BOUNCES": "0"})
            b0 = green_count(bounce0)
            if b0 < MIN_GREEN:
                raise RuntimeError(
                    f"SSR supplement needs the secondary march ({b0})")
            stale = capture_pixels(
                run, "stale", True, True,
                extra_env={"GX_T_SSR_MARCH_FAIL_FRAME": str(FRAME)},
                require_dump=False)
            if stale is not None:
                raise RuntimeError(
                    "rejected SSR march was still inspectable")

            print(
                "REFLECTION_SSR_SUPPLEMENT: PASS "
                f"green={base} alpha={alpha_green} pre={pre_green} "
                f"b0={b0} controls={no_planar}/{no_object} stale=0")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(f"REFLECTION_SSR_SUPPLEMENT: FAIL — {error}", file=sys.stderr)
        sys.exit(1)
