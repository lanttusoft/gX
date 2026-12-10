#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 SSR-supplement witness. A metal sphere's SSR hit on a planar wall
#   must carry the wall's planar reflection of a green object that is behind
#   the camera. The object is not in the main scene color, so the green can
#   only reach the SSR map through the planar reflection: a second reflective
#   surface on visible content. Planar-off and object-off are exact controls.
"""Check that SSR supplements a planar reflection with a visible second surface."""

import argparse
import copy
import json
import sys
from pathlib import Path

import numpy as np

import audit_common as audit
from reflection_limit_check import read_gxrt


OUT = audit.SCRATCH / "reflection_ssr_supplement_check"
WIDTH = 640
HEIGHT = 480
FRAME = 30
MIN_GREEN = 40
MAX_CONTROL = 12
MIN_DELTA = 30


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


def green_count(pixels):
    green = ((pixels[..., 1] > 0.5)
             & (pixels[..., 1] > 2.0 * pixels[..., 0])
             & (pixels[..., 1] > 2.0 * pixels[..., 2]))
    return int(green.sum())


def capture(run, tag, planar, green):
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
    files = sorted(dump.glob(f"ssr_{FRAME:06d}.gxrt"))
    if len(files) != 1:
        raise RuntimeError(
            f"{tag}: SSR dump missing/stale ({len(files)} files)")
    return green_count(read_gxrt(files[0]))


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
            base = capture(run, "planar_on_object_on", True, True)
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
            print(
                "REFLECTION_SSR_SUPPLEMENT: PASS "
                f"green={base} controls={no_planar}/{no_object}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(f"REFLECTION_SSR_SUPPLEMENT: FAIL — {error}", file=sys.stderr)
        sys.exit(1)
