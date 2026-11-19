#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: PBR light-culling witness. A polished sphere is lit by a point light
#   placed behind the camera. The light's influence sphere still reaches the
#   visible sphere, so the clustered and unclustered paths must match; a
#   no-light baseline proves the captured highlight is real and repeatable.

import argparse
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile

import numpy as np

import audit_common as audit


OUT = Path("/tmp/opencode/light_culling_specular_check")
PRESET = audit.ROOT / "resources/tools/gfx_editor.json"
WIDTH = 960
HEIGHT = 720
FRAME = 40
ROI = (0.25, 0.15, 0.75, 0.85)


def fixture(with_light):
    source = json.loads(PRESET.read_text())
    sphere = copy.deepcopy(source["models"][7])
    sphere["params"].update({
        "pos": [0.0, 1.0, 0.0],
        "scale": [1.0, 1.0, 1.0],
        "usePBR": True,
        "albedo": 0.02,
        "metalness": 0.5,
        "roughness": 0.15,
        "shininess": 256.0,
        "hasAlbedoMap": False,
        "hasMetalnessMap": False,
        "hasNormalMap": False,
        "hasHeightMap": False,
        "hasEmissiveMap": False,
        "hasRoughnessMap": False,
        "hasAoMap": False,
        "enableReflections": False,
        "receiveSSR": False,
        "planarReflection": False,
    })
    document = copy.deepcopy(source)
    document["models"] = [sphere]
    document["lights"] = []
    if with_light:
        light = copy.deepcopy(source["lights"][0])
        light.update({
            "pos": [0.0, 1.0, 8.0],
            "color": [255, 255, 255, 255],
            "diffuseTint": [255, 255, 255, 255],
            "specularTint": [255, 255, 255, 255],
            "brightness": 30.0,
            "type": 1,
            "attenConst": 1.0,
            "attenLinear": 0.0,
            "attenQuad": 0.05,
            "diffuseFactor": 1.0,
            "specularFactor": 1.0,
            "castShadows": False,
            "cookieEnabled": False,
            "shadowRange": 0.0,
        })
        document["lights"] = [light]
    state = document["state"]
    for key in (
        "ENABLE_BLOOM", "ENABLE_TAA", "ENABLE_FXAA", "ENABLE_SSAO",
        "ENABLE_SSR", "ENABLE_REFLECTIONS", "ENABLE_PLANAR_REFLECTIONS",
        "ENABLE_SHADOWS", "ENABLE_POINT_SHADOWS", "ENABLE_COOKIES",
        "ENABLE_FOG", "ENABLE_VOLUME_FOG", "ENABLE_GODRAYS",
        "ENABLE_PARTICLES", "ENABLE_DOF", "ENABLE_MOTION_BLUR",
        "ENABLE_LENS_FLARE", "ENABLE_ENV_AMBIENT", "ENABLE_LIGHTING_AMBIENT",
        "ENABLE_LED_CLUSTER", "ENABLE_PROCEDURAL_SKY", "ENABLE_SKYBOX",
    ):
        state[key] = False
    state["ENABLE_CLUSTERED"] = True
    state["ENABLE_RAW_OUTPUT"] = True
    state["ENABLE_ACES_TONEMAP"] = False
    state["ENABLE_AGX_TONEMAP"] = False
    state["ENABLE_GAMMA_CORRECTION"] = False
    document["bloom"]["autoExposure"] = False
    document["bloom"]["exposure"] = 1.0
    return document


def capture(run, tag, with_light, clustered, binary):
    directory = run / tag
    directory.mkdir()
    preset = run / f"{tag}.json"
    preset.write_text(json.dumps(fixture(with_light)))
    environment = audit.scene_env({
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
        "GX_NO_CLUSTER": "0" if clustered else "1",
        "GX_LAYOUT_NORESEAT": "1",
        "GX_T_HUD": "0",
        "GX_NO_AE": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_CAM_YAW": "0",
        "GX_CAM_PITCH": "0",
        "GX_CAM_DIST": "5",
        "GX_DOCK_TRACE": "1",
    }, clean=True)
    result = audit.run_scene(
        "--gfx-editor", environment, binary=binary, width=WIDTH, height=HEIGHT,
        frames=FRAME + 5, shot_frame=FRAME, screenshot_dir=directory,
        timeout=180, check=True)
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    return audit.load_rgb(shot)


def roi_bounds(shape):
    height, width = shape[:2]
    x0, y0, x1, y1 = ROI
    return int(height * y0), int(height * y1), int(width * x0), int(width * x1)


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(
            f"capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": int(delta.max()),
        "mean": float(delta.mean()),
        "changed_2": int((delta.max(axis=2) > 2).sum()),
    }


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    no_light = capture(run, "no_light", False, True, binary)
    clustered = capture(run, "clustered", True, True, binary)
    unclustered = capture(run, "unclustered", True, False, binary)
    repeat = capture(run, "repeat", True, True, binary)

    y0, y1, x0, x1 = roi_bounds(no_light.shape)
    specular = compare(clustered[y0:y1, x0:x1],
                       no_light[y0:y1, x0:x1])
    parity = compare(clustered, unclustered)
    repeat_delta = compare(clustered, repeat)

    require(specular["mean"] >= 0.2 and specular["changed_2"] >= 5000,
            f"no visible specular witness: {specular}")
    require(parity["max"] == 0 and parity["changed_2"] == 0,
            f"clustered path lost the behind-camera light: {parity}")
    require(repeat_delta["max"] == 0 and repeat_delta["changed_2"] == 0,
            f"clustered witness is not deterministic: {repeat_delta}")

    metrics = {
        "specular_vs_no_light": specular,
        "clustered_vs_unclustered": parity,
        "repeat": repeat_delta,
        "roi": ROI,
    }
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print("LIGHT_CULLING_SPECULAR_CHECK: PASS "
          f"specular_changed={specular['changed_2']} "
          f"cluster_parity={parity['max']} repeat={'exact' if repeat_delta['max'] == 0 else 'changed'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"LIGHT_CULLING_SPECULAR_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    target = args.out.resolve()
    if target.exists():
        shutil.rmtree(target)
    try:
        with audit.settings_preserved():
            checks(target, args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"LIGHT_CULLING_SPECULAR_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
