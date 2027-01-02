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

from concurrent.futures import ThreadPoolExecutor
import argparse
import copy
import json
from pathlib import Path
import struct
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
MIXED_LEFT_X1 = 0.45
MIXED_BLEND_X0 = 0.48
MIXED_BLEND_X1 = 0.80
MIXED_DISPLAY_X0 = 0.48
MIXED_DISPLAY_X1 = 0.80
MIXED_DISPLAY_Y0 = 0.30
MIXED_DISPLAY_Y1 = 0.60
MIXED_MIN_LEFT = 1000
MIXED_MIN_VISIBLE = 200
MIXED_MIN_CONTROL = 1000
LAYERED_MARKER = "LAYERED_SHADOWS: active"
LAYERED_FALLBACK = "LAYERED_SHADOWS: fallback=skinned"
LAYERED_AVAILABLE = "GL: layered shadows available=1"
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_DEBUG_", "GX_GLASS_", "GX_HDRDUMP_",
    "GX_LOG_", "GX_PHYSICS_", "GX_SCRIPT_", "GX_SKY_", "GX_SYNTH_",
    "GX_TEXTWRITER_", "GX_THEME_", "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)


def strip_scenario_hooks(environment):
    for key in list(environment):
        if (key.startswith(SCENARIO_HOOK_PREFIXES)
                or key in SCENARIO_HOOK_KEYS
                or (key.startswith("GX_") and key.endswith("_DUMP"))):
            environment.pop(key, None)


def scenario_env(overrides=None):
    environment = audit.scene_env({}, clean=True)
    strip_scenario_hooks(environment)
    environment["GX_SCRIPT_STATE"] = "0"
    for key, value in (overrides or {}).items():
        if value is not None:
            environment[key] = str(value)
    return environment


class ScenarioPool:
    def __init__(self, jobs=PARALLEL_JOBS):
        self.jobs = max(1, int(jobs))
        self._executor = ThreadPoolExecutor(max_workers=self.jobs)
        self._futures = {}

    def submit(self, key, function, *args, **kwargs):
        if key in self._futures:
            raise ValueError(f"duplicate scenario key: {key}")
        self._futures[key] = self._executor.submit(
            function, *args, **kwargs)

    def result(self, key):
        if key not in self._futures:
            raise KeyError(f"unknown scenario key: {key}")
        return self._futures[key].result()

    def close(self, cancel=False):
        if self._executor is None:
            return
        self._executor.shutdown(wait=True, cancel_futures=cancel)
        self._executor = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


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


#ai: GX-I366 slice 1 — mixed caster box geometry with consistent outward winding.
def _mixed_box(center, half):
    hx, hy, hz = half
    faces = (
        ((-1.0, 0.0, 0.0), ((-hx, -hy, -hz), (-hx, -hy, hz),
                            (-hx, hy, hz), (-hx, hy, -hz))),
        ((1.0, 0.0, 0.0), ((hx, -hy, hz), (hx, -hy, -hz),
                           (hx, hy, -hz), (hx, hy, hz))),
        ((0.0, -1.0, 0.0), ((-hx, -hy, -hz), (hx, -hy, -hz),
                            (hx, -hy, hz), (-hx, -hy, hz))),
        ((0.0, 1.0, 0.0), ((-hx, hy, hz), (hx, hy, hz),
                           (hx, hy, -hz), (-hx, hy, -hz))),
        ((0.0, 0.0, -1.0), ((-hx, hy, -hz), (hx, hy, -hz),
                            (hx, -hy, -hz), (-hx, -hy, -hz))),
        ((0.0, 0.0, 1.0), ((hx, hy, hz), (-hx, hy, hz),
                           (-hx, -hy, hz), (hx, -hy, hz))),
    )
    positions = []
    normals = []
    indices = []
    for normal, corners in faces:
        base = len(positions)
        for corner in corners:
            positions.append(tuple(center[axis] + corner[axis]
                                   for axis in range(3)))
            normals.append(normal)
        indices.extend((base, base + 1, base + 2,
                        base, base + 2, base + 3))
    return positions, normals, indices

#ai: GX-I366 slice 1 — deterministic mixed-material GLB with opaque and optional BLEND primitives.
def build_mixed_glb(blend=True):
    blob = bytearray()
    views = []
    accessors = []
    primitives = []
    materials = []

    def add_view(payload, target=None):
        offset = len(blob)
        blob.extend(payload)
        while len(blob) % 4:
            blob.append(0)
        view = {"buffer": 0, "byteOffset": offset,
                "byteLength": len(payload)}
        if target is not None:
            view["target"] = target
        views.append(view)
        return len(views) - 1

    def add_accessor(payload, component, count, kind, minimum=None,
                     maximum=None, target=None):
        view = add_view(payload, target)
        accessor = {"bufferView": view, "componentType": component,
                    "count": count, "type": kind}
        if minimum is not None:
            accessor["min"] = minimum
            accessor["max"] = maximum
        accessors.append(accessor)
        return len(accessors) - 1

    def add_box(center, half, material):
        material_index = len(materials)
        materials.append(material)
        positions, normals, indices = _mixed_box(center, half)
        position = add_accessor(
            b"".join(struct.pack("<3f", *value) for value in positions),
            5126, len(positions), "VEC3",
            [min(value[axis] for value in positions) for axis in range(3)],
            [max(value[axis] for value in positions) for axis in range(3)],
            34962)
        normal = add_accessor(
            b"".join(struct.pack("<3f", *value) for value in normals),
            5126, len(normals), "VEC3", target=34962)
        index = add_accessor(
            b"".join(struct.pack("<H", value) for value in indices),
            5123, len(indices), "SCALAR", target=34963)
        primitives.append({
            "attributes": {"POSITION": position, "NORMAL": normal},
            "indices": index,
            "material": material_index,
        })

    add_box((-2.0, 0.7, 0.0), (0.6, 0.7, 0.6), {
        "name": "Opaque",
        "pbrMetallicRoughness": {
            "baseColorFactor": [0.8, 0.8, 0.8, 1.0],
            "metallicFactor": 0.0,
            "roughnessFactor": 0.8,
        },
    })
    blend_material = {
        "name": "Blend",
        "pbrMetallicRoughness": {
            "baseColorFactor": [1.0, 0.2, 0.6, 0.5 if blend else 1.0],
            "metallicFactor": 0.0,
            "roughnessFactor": 0.8,
        },
    }
    if blend:
        blend_material["alphaMode"] = "BLEND"
    add_box((2.0, 0.7, 0.0), (0.6, 0.7, 0.6), blend_material)
    document = {
        "asset": {"version": "2.0",
                  "generator": "gX transparent-shadow mixed caster"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "MixedCaster", "mesh": 0}],
        "meshes": [{"name": "MixedCaster", "primitives": primitives}],
        "materials": materials,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    return document, bytes(blob)


def write_mixed_glb(path, blend=True):
    document, binary = build_mixed_glb(blend)
    json_chunk = json.dumps(document, separators=(",", ":")).encode("utf-8")
    json_chunk += b" " * ((4 - len(json_chunk) % 4) % 4)
    binary += b"\x00" * ((4 - len(binary) % 4) % 4)
    body = struct.pack("<II", len(json_chunk), 0x4E4F534A) + json_chunk
    body += struct.pack("<II", len(binary), 0x004E4942) + binary
    Path(path).write_bytes(
        struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)
    return Path(path)


def mixed_fixture(glb_path, point=True, layered=False):
    document = fixture(False, False, point, layered)
    caster = copy.deepcopy(document["models"][1])
    caster["path"] = str(glb_path)
    caster["name"] = "MixedCaster"
    caster["params"].update({
        "pos": [0.0, 0.0, 0.0],
        "scale": [1.0, 1.0, 1.0],
        "rotation": [0.0, 0.0, 0.0],
        "usePBR": False,
        "albedo": 1.0,
        "albedoTint": [255, 255, 255, 255],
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
        "enableAlphaTest": False,
        "hasAlbedoMap": False,
        "hasMetalnessMap": False,
        "hasNormalMap": False,
        "hasHeightMap": False,
        "hasRoughnessMap": False,
        "hasAoMap": False,
        "hasEmissiveMap": False,
        "hasGlossMap": False,
        "materialOverrides": [],
    })
    document["models"] = [document["models"][0], caster]
    return document


def capture_pair(run, tag, document, binary, point, layered=False):
    directory = run / tag
    directory.mkdir()
    (directory / "frames").mkdir()
    preset = directory / "input.json"
    preset.write_text(json.dumps(document))
    toggle_hook = ("GX_T_POINT_SHADOWS_FROM" if point
                   else "GX_T_SHADOWS_FROM")
    environment = scenario_env({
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
    })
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


#ai: GX-I366 slice 1 — mixed BLEND exclusion, opaque-only control and footprint checks.
def mixed_metrics(off, on, control_off, control_on):
    if not (off.shape == on.shape == control_off.shape == control_on.shape):
        raise RuntimeError("mixed shadow capture size mismatch")
    height, width = off.shape[:2]
    roi = np.zeros((height, width), dtype=bool)
    roi[int(height * ROI_TOP):int(height * ROI_BOTTOM),
        int(width * ROI_X0):int(width * ROI_X1)] = True
    delta = off.mean(axis=2) - on.mean(axis=2)
    mask = (delta > SHADOW_DELTA) & roi
    left_count = int(mask[:, :int(width * MIXED_LEFT_X1)].sum())
    blend_slice = slice(int(width * MIXED_BLEND_X0),
                        int(width * MIXED_BLEND_X1))
    blend_mask = mask[:, blend_slice]
    blend_count = int(blend_mask.sum())
    control_delta = control_off.mean(axis=2) - control_on.mean(axis=2)
    control_blend = ((control_delta > SHADOW_DELTA) & roi)[:, blend_slice]
    control_blend_count = int(control_blend.sum())
    display_roi = np.zeros((height, width), dtype=bool)
    display_roi[int(height * MIXED_DISPLAY_Y0):int(height * MIXED_DISPLAY_Y1),
                int(width * MIXED_DISPLAY_X0):int(width * MIXED_DISPLAY_X1)] = True
    red, green, blue = (off[:, :, 0], off[:, :, 1], off[:, :, 2])
    pink = ((red - green > 15.0) & (blue - green > 8.0)
            & (red > 150.0) & display_roi)
    visible = int(pink.sum())
    allowed_blend = max(16, int(0.005 * max(left_count, 1)))
    return {
        "left_count": left_count,
        "blend_count": blend_count,
        "blend_peak": float(delta[:, blend_slice][roi[:, blend_slice]].max()),
        "visible": visible,
        "allowed_blend": allowed_blend,
        "control_blend_count": control_blend_count,
    }


def require_mixed_metrics(label, metrics):
    if metrics["left_count"] < MIXED_MIN_LEFT:
        raise RuntimeError(
            f"{label}: mixed opaque primitive shadow missing "
            f"({metrics['left_count']} px)")
    if metrics["visible"] < MIXED_MIN_VISIBLE:
        raise RuntimeError(
            f"{label}: mixed BLEND primitive did not affect the scene "
            f"({metrics['visible']} px)")
    if metrics["control_blend_count"] < MIXED_MIN_CONTROL:
        raise RuntimeError(
            f"{label}: mixed opaque control did not cast blend-side shadow "
            f"({metrics['control_blend_count']} px)")
    if metrics["blend_count"] > metrics["allowed_blend"]:
        raise RuntimeError(
            f"{label}: mixed BLEND primitive cast shadow by "
            f"{metrics['blend_count']} px (allowed "
            f"{metrics['allowed_blend']})")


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
    model = (ROOT / "src/renderer/gfx/model.c").read_text()
    if ("gfx_model_mesh_primitive_blend" not in model
            or "gX_RendererGFX_Model_PointShadow_NeedsPerMesh" not in model
            or "gX_RendererGFX_Model_PointShadow_NeedsPerMesh" not in draw):
        raise RuntimeError("mixed-material point-shadow caster filtering "
                           "is missing")


#ai: GX-I366 slice 1 — route symmetric glass/mixed arms with opaque controls.
def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    native(run)
    source_checks()
    arms = (("point", True, False), ("point_layered", True, True),
            ("sun", False, False))
    mixed_glb = write_mixed_glb(run / "mixed_caster.glb", True)
    mixed_control = write_mixed_glb(run / "mixed_control.glb", False)
    tasks = []
    for label, point, layered in arms:
        tasks.append((
            f"{label}_base_pair",
            fixture(False, False, point, layered), point, layered))
        tasks.append((
            f"{label}_glass_pair",
            fixture(True, False, point, layered), point, layered))
    for label, point, layered in (
            ("point_mixed", True, False),
            ("point_layered_mixed", True, True)):
        tasks.append((
            f"{label}_control_pair",
            mixed_fixture(mixed_control, point, layered), point, layered))
        tasks.append((
            f"{label}_pair",
            mixed_fixture(mixed_glb, point, layered), point, layered))
    scenarios = ScenarioPool()
    failed = False
    try:
        for tag, document, point, layered in tasks:
            scenarios.submit(
                tag, capture_pair, run, tag, document, binary, point,
                layered)
        metrics = {}
        failures = []
        for label, point, layered in arms:
            base_off, base_on = scenarios.result(f"{label}_base_pair")
            glass_off, glass_on = scenarios.result(f"{label}_glass_pair")
            for tag in (f"{label}_base_pair", f"{label}_glass_pair"):
                log = (run / tag / "renderer.log").read_text()
                if LAYERED_FALLBACK in log:
                    raise RuntimeError(
                        f"{label}: unexpected skinned fallback on static fixture")
                if layered:
                    if (LAYERED_AVAILABLE not in log
                            or LAYERED_MARKER not in log):
                        raise RuntimeError(
                            f"{label}: layered path did not activate")
                else:
                    if "GL: layered shadows available=" not in log:
                        raise RuntimeError(
                            f"{label}: layered capability witness missing")
                    if LAYERED_MARKER in log:
                        raise RuntimeError(
                            f"{label}: layered path activated unexpectedly")
            metrics[label] = shadow_metrics(
                base_off, base_on, glass_off, glass_on)
            try:
                require_shadow_match(label, metrics[label])
            except RuntimeError as error:
                failures.append(str(error))
            (run / "report.json").write_text(
                json.dumps(metrics, indent=2) + "\n")
        for label, layered in (("point_mixed", False),
                               ("point_layered_mixed", True)):
            control_off, control_on = scenarios.result(
                f"{label}_control_pair")
            off, on = scenarios.result(f"{label}_pair")
            for tag in (f"{label}_control_pair", f"{label}_pair"):
                log = (run / tag / "renderer.log").read_text()
                if LAYERED_FALLBACK in log:
                    raise RuntimeError(
                        f"{label}: unexpected skinned fallback on static fixture")
                if layered:
                    if (LAYERED_AVAILABLE not in log
                            or LAYERED_MARKER not in log):
                        raise RuntimeError(
                            f"{label}: layered path did not activate")
                else:
                    if "GL: layered shadows available=" not in log:
                        raise RuntimeError(
                            f"{label}: layered capability witness missing")
                    if LAYERED_MARKER in log:
                        raise RuntimeError(
                            f"{label}: layered path activated unexpectedly")
            metrics[label] = mixed_metrics(
                off, on, control_off, control_on)
            try:
                require_mixed_metrics(label, metrics[label])
            except RuntimeError as error:
                failures.append(str(error))
            (run / "report.json").write_text(
                json.dumps(metrics, indent=2) + "\n")
        if failures:
            raise RuntimeError(
                "; ".join(failures) + f"; evidence retained at {run}")
    except BaseException:
        failed = True
        raise
    finally:
        try:
            scenarios.close(cancel=failed)
        except Exception as error:
            message = str(error) or type(error).__name__
            if failed:
                print(f"TRANSPARENT_SHADOW_CHECK: FAIL — {message}",
                      file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    print("TRANSPARENT_SHADOW_CHECK: PASS "
          f"sun diff={metrics['sun']['mask_diff']} "
          f"point diff={metrics['point']['mask_diff']} "
          f"layered diff={metrics['point_layered']['mask_diff']} "
          f"mixed left/blend={metrics['point_mixed']['left_count']}/"
          f"{metrics['point_mixed']['blend_count']} "
          f"layered mixed left/blend="
          f"{metrics['point_layered_mixed']['left_count']}/"
          f"{metrics['point_layered_mixed']['blend_count']} "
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
