#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: transparent-shadow policy gate. Post-capture refractive/blended models
#   must not cast opaque sun or point shadows; the fixture keeps a large glass
#   plane visible outside the measured floor ROI while an opaque caster proves
#   the shadow path is live.
# [ai: idea=GX-I349] pair shadow-off/on captures in one temporal launch.
"""Check that post-capture transparent models do not cast opaque shadows."""

import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

import audit_common as audit
from water_ripple_check import compile_run


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "transparent_shadow_check"
TEMPLATE = ROOT / "resources" / "tools" / "gfx_editor.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 40
PAIR_OFF_FRAME = FRAME
PAIR_ON_FRAME = PAIR_OFF_FRAME + FRAME - 1
PAIR_TOGGLE_FRAME = PAIR_OFF_FRAME
SHADOW_DELTA = 15.0
ROI_TOP = 0.30
ROI_BOTTOM = 0.95
ROI_X0 = 0.05
ROI_X1 = 0.95


def model(cube, position, scale, tint, extra=None):
    entry = copy.deepcopy(cube)
    entry["params"].update({
        "pos": position,
        "scale": scale,
        "rotation": [0.0, 0.0, 0.0],
        "usePBR": False,
        "albedo": 1.0,
        "albedoTint": tint,
        "metalness": 0.0,
        "roughness": 0.9,
        "emissiveFactor": 0.0,
        "emissiveColor": [0, 0, 0, 255],
        "enableReflections": False,
        "planarReflection": False,
        "nonPlanarReflection": False,
        "receiveSSR": False,
        "enableBlending": False,
        "blendOpacity": 1.0,
        "enableRefraction": False,
        "hasAlbedoMap": False,
        "hasMetalnessMap": False,
        "hasNormalMap": False,
        "hasHeightMap": False,
        "hasRoughnessMap": False,
        "hasAoMap": False,
        "hasEmissiveMap": False,
        "hasGlossMap": False,
    })
    if extra:
        entry["params"].update(extra)
    return entry


def fixture(glass, shadows, point, layered=False):
    document = json.loads(TEMPLATE.read_text())
    cube = next(entry for entry in document["models"]
                if entry.get("path", "").endswith("primitive/cube.glb"))
    floor = model(cube, [0.0, -0.06, 0.0], [10.0, 0.06, 10.0],
                  [220, 220, 220, 255])
    caster = model(cube, [3.0, 0.7, 3.0], [0.7, 0.7, 0.7],
                   [255, 0, 255, 255])
    models = [floor, caster]
    if glass:
        models.append(model(cube, [0.0, 4.0, -6.0], [6.0, 0.05, 6.0],
                            [255, 255, 255, 255], {
                                "usePBR": True,
                                "roughness": 0.05,
                                "enableBlending": True,
                                "blendOpacity": 1.0,
                                "enableRefraction": True,
                                "refractiveIndex": 1.5,
                            }))
    document["models"] = models

    if point:
        light = copy.deepcopy(document["lights"][0])
        light.update({
            "pos": [0.0, 6.0, 0.0],
            "dir": [0.0, -1.0, 0.0],
            "color": [255, 255, 255, 255],
            "diffuseTint": [255, 255, 255, 255],
            "specularTint": [255, 255, 255, 255],
            "brightness": 4.0,
            "type": 1,
            "diffuseFactor": 1.0,
            "specularFactor": 0.0,
            "attenConst": 1.0,
            "attenLinear": 0.04,
            "attenQuad": 0.004,
            "castShadows": True,
            "shadowSize": 512,
            "shadowFov": 90.0,
            "shadowFar": 30.0,
            "shadowRange": 0.0,
            "cookieEnabled": False,
        })
        document["lights"] = [light]
        document["sun"]["castShadows"] = False
    else:
        document["lights"] = []
        document["sun"].update({
            "dir": [1.0, -1.0, 1.0],
            "brightness": 2.0,
            "castShadows": True,
        })

    document["state"].update({
        "ENABLE_SHADOWS": bool(shadows and not point),
        "ENABLE_POINT_SHADOWS": bool(shadows and point),
        "ENABLE_LAYERED_SHADOWS": bool(layered),
        "ENABLE_REFLECTIONS": False,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FXAA": False,
        "ENABLE_TAA": False,
        "ENABLE_AGX_TONEMAP": False,
        "ENABLE_SKYBOX": False,
        "ENABLE_PROCEDURAL_SKY": False,
        "ENABLE_COOKIES": False,
        "ENABLE_PARTICLES": False,
        "ENABLE_LIGHTING_AMBIENT": True,
        "ENABLE_LIGHTING_DIFFUSE": True,
        "ENABLE_LIGHTING_SPECULAR": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_WATER": False,
        "ENABLE_FOG": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "SHOW_LIGHT_MARKERS": False,
    })
    document["camera"] = {
        "position": [0.0, 10.0, 10.0],
        "target": [0.0, 0.0, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    return document


def capture_pair(run, tag, document, binary, point, layered=False):
    directory = run / tag
    directory.mkdir()
    (directory / "frames").mkdir()
    preset = directory / "input.json"
    preset.write_text(json.dumps(document))
    toggle_hook = ("GX_T_POINT_SHADOWS_FROM" if point
                   else "GX_T_SHADOWS_FROM")
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_DOCK_TRACE": "1",
        "GX_AI_INPUT": "0.2 key 295 1",
        "GX_T_TAA": "0",
        "GX_T_SSR": "0",
        "GX_T_SSAO": "0",
        "GX_T_BLOOM": "0",
        "GX_T_FOG": "0",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_TEMPORAL_CAPTURE": str(directory),
        "GX_CAPTURE_START": str(PAIR_OFF_FRAME),
        "GX_CAPTURE_FRAMES": "2",
        "GX_CAPTURE_EVERY": str(PAIR_ON_FRAME - PAIR_OFF_FRAME),
        toggle_hook: str(PAIR_TOGGLE_FRAME),
        "GX_T_AUTOEXPOSURE_RESET_FROM": str(PAIR_TOGGLE_FRAME),
        **({"GX_GL43_CONTEXT": "1", "GX_LAYERED_SHADOWS": "1"}
           if layered else {}),
    }, clean=True)
    if not layered:
        environment.pop("GX_GL43_CONTEXT", None)
        environment.pop("GX_LAYERED_SHADOWS", None)
    result = audit.run_scene(
        "--gfx", environment, binary=binary, width=WIDTH, height=HEIGHT,
        frames=PAIR_ON_FRAME + 1, shot_frame=PAIR_OFF_FRAME,
        screenshot_dir=directory, screenshot_after=True, timeout=180,
        check=True, extra_args=("--gfx-editor",),
        profile_label=f"transparent-shadow:{tag}")
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    marker = (f"SHADOW_TEST_ON: frame={PAIR_TOGGLE_FRAME} "
              f"sun={int(not point)} point={int(point)}")
    if marker not in log:
        raise RuntimeError(f"{tag}: shadow toggle witness missing")
    reset_marker = f"AUTOEXPOSURE_RESET: frame={PAIR_TOGGLE_FRAME}"
    if reset_marker not in log:
        raise RuntimeError(f"{tag}: auto-exposure reset witness missing")
    manifest_path = directory / "capture.json"
    if not manifest_path.is_file():
        raise RuntimeError(f"{tag}: temporal capture manifest missing")
    manifest = json.loads(manifest_path.read_text())
    entries = manifest.get("frames", [])
    if ([entry.get("frame") for entry in entries]
            != [PAIR_OFF_FRAME, PAIR_ON_FRAME]):
        raise RuntimeError(
            f"{tag}: capture frames did not match "
            f"{[PAIR_OFF_FRAME, PAIR_ON_FRAME]}")
    if [entry.get("index") for entry in entries] != [0, 1]:
        raise RuntimeError(f"{tag}: capture indices did not match")
    expected_paths = [f"frames/{index:06d}.png" for index in range(2)]
    if [entry.get("path") for entry in entries] != expected_paths:
        raise RuntimeError(f"{tag}: capture paths did not match")
    images = []
    for expected in expected_paths:
        shot = directory / expected
        if not shot.is_file():
            raise RuntimeError(f"{tag}: capture frame missing: {shot}")
        image = audit.load_rgb(shot)
        x, y, width, height = audit.dock_viewport(
            log, image.shape[1], image.shape[0])
        images.append(image[y:y + height, x:x + width])
    return images[0], images[1]


def shadow_metrics(base_off, base_on, glass_off, glass_on):
    if base_off.shape != glass_off.shape or base_on.shape != glass_on.shape:
        raise RuntimeError("shadow capture size mismatch")
    height, width = base_off.shape[:2]
    roi = np.zeros((height, width), dtype=bool)
    roi[int(height * ROI_TOP):int(height * ROI_BOTTOM),
        int(width * ROI_X0):int(width * ROI_X1)] = True
    base_delta = base_off.mean(axis=2) - base_on.mean(axis=2)
    glass_delta = glass_off.mean(axis=2) - glass_on.mean(axis=2)
    base_mask = (base_delta > SHADOW_DELTA) & roi
    glass_mask = (glass_delta > SHADOW_DELTA) & roi
    visible = int((np.abs(glass_off - base_off).max(axis=2) > 3.0).sum())
    base_count = int(base_mask.sum())
    glass_count = int(glass_mask.sum())
    mask_diff = int((base_mask ^ glass_mask).sum())
    allowed = max(100, int(0.01 * max(base_count, glass_count, 1)))
    return {
        "base_count": base_count,
        "glass_count": glass_count,
        "mask_diff": mask_diff,
        "allowed": allowed,
        "visible": visible,
    }


def require_shadow_match(label, metrics):
    if metrics["base_count"] < 1000:
        raise RuntimeError(f"{label}: opaque caster shadow too small "
                           f"({metrics['base_count']} px)")
    if metrics["visible"] < 1000:
        raise RuntimeError(f"{label}: glass model did not affect the scene")
    if metrics["mask_diff"] > metrics["allowed"]:
        raise RuntimeError(
            f"{label}: glass changed the shadow mask by {metrics['mask_diff']} px "
            f"(allowed {metrics['allowed']}; base {metrics['base_count']}, "
            f"glass {metrics['glass_count']})")


def native(out):
    source = (ROOT / "src/renderer/gfx/glass_contract.h").read_text()
    function = source[source.index("static inline gX_I1"):source.rindex("#endif")]
    harness = r'''
//ai: shadow routing is the exact complement of the post-capture predicate.
#include <assert.h>
#include <math.h>
typedef int gX_I1;typedef int gX_I32;typedef float gX_F32;
''' + function + r'''
int main(void) {
    float values[]={0,0.5f,nextafterf(0.999f,0),0.999f,nextafterf(0.999f,1),1};
    for(int q=0;q<3;++q)for(int r=0;r<2;++r)for(int b=0;b<2;++b)
        for(int i=0;i<6;++i) {
            int post=gfx_glass_post_capture(r,b,values[i],q);
            assert(gfx_shadow_caster(r,b,values[i],q)==!post);
        }
    assert(gfx_shadow_caster(1,0,1,1)==0);
    assert(gfx_shadow_caster(1,0,1,0)==1);
    assert(gfx_shadow_caster(0,1,0.5f,1)==0);
    assert(gfx_shadow_caster(0,0,1,1)==1);
}
'''
    compile_run(out, "routing", harness)


def source_checks():
    header = (ROOT / "src/renderer/gfx/glass_contract.h").read_text()
    render = (ROOT / "src/renderer/gfx/gfx_render.c").read_text()
    draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
    if ("gfx_glass_post_capture" not in header
            or "gfx_shadow_caster" not in header):
        raise RuntimeError("shared transparency predicates are missing")
    if "? !gfx_shadow_caster(" not in render:
        raise RuntimeError("sun shadow pass does not use the shared caster predicate")
    if draw.count("if (!gfx_shadow_caster(mp->params.enableRefraction") < 2:
        raise RuntimeError("six-pass and layered point shadow passes do not "
                           "share the caster predicate")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    native(run)
    source_checks()
    metrics = {}
    failures = []
    arms = (("point", True, False), ("point_layered", True, True),
            ("sun", False, False))
    for label, point, layered in arms:
        base_off, base_on = capture_pair(
            run, f"{label}_base_pair",
            fixture(False, False, point, layered), binary, point, layered)
        glass_off, glass_on = capture_pair(
            run, f"{label}_glass_pair",
            fixture(True, False, point, layered), binary, point, layered)
        if layered:
            log = (run / f"{label}_base_pair" / "renderer.log").read_text()
            if "LAYERED_SHADOWS: active" not in log:
                raise RuntimeError(
                    f"{label}: layered path did not activate")
        metrics[label] = shadow_metrics(base_off, base_on, glass_off, glass_on)
        try:
            require_shadow_match(label, metrics[label])
        except RuntimeError as error:
            failures.append(str(error))
        (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("TRANSPARENT_SHADOW_CHECK: PASS "
          f"sun diff={metrics['sun']['mask_diff']} "
          f"point diff={metrics['point']['mask_diff']} "
          f"layered diff={metrics['point_layered']['mask_diff']} "
          f"(base {metrics['sun']['base_count']}/"
          f"{metrics['point']['base_count']}/"
          f"{metrics['point_layered']['base_count']} px)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"TRANSPARENT_SHADOW_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"TRANSPARENT_SHADOW_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
