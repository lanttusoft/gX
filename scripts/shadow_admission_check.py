#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: L05 shadow current-write admission gate. A warm producer is suppressed and
#   the consumer must fall back to lit transport, not sample the retained map;
#   a CSM-shaped light without array storage must upload the single-map VP/count.
"""Check that forward shadows require current-frame production."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import math
from pathlib import Path
import re
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit
import transparent_shadow_check as fixture_source


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "shadow_admission_check"
WIDTH = 1024
HEIGHT = 768
FRAME = 40
SKIP_FROM = 20
SHADOW_DELTA = 15.0
ROI_TOP = 0.30
ROI_BOTTOM = 0.95
ROI_X0 = 0.05
ROI_X1 = 0.95
MIN_SHADOW_PX = 800
MAX_MATCH_MEAN = 0.5
MAX_MATCH_FRACTION = 0.01

def fixture(point, shadows, cascades=2):
    document = fixture_source.fixture(False, shadows, point)
    document["csm"]["cascadeCount"] = cascades
    return document


def capture(run, tag, document, environment=None):
    directory = run / tag
    directory.mkdir()
    preset = run / (tag + ".json")
    preset.write_text(json.dumps(document))
    values = {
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
        "GX_T_SHADOW_ADMIT_TRACE": "1",
        "GX_T_FOG_SHADOW_TRACE": "1",
    }
    values.update(environment or {})
    result = audit.run_scene(
        "--gfx", audit.scene_env(values, clean=True), binary=BIN,
        width=WIDTH, height=HEIGHT, frames=FRAME + 1, shot_frame=FRAME,
        screenshot_dir=directory, timeout=180, check=True,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], log


def roi(image):
    height, width = image.shape[:2]
    mask = np.zeros((height, width), dtype=bool)
    mask[int(height * ROI_TOP):int(height * ROI_BOTTOM),
         int(width * ROI_X0):int(width * ROI_X1)] = True
    return mask


def shadow_pixels(lit, shadowed):
    delta = lit.mean(axis=2) - shadowed.mean(axis=2)
    return int(((delta > SHADOW_DELTA) & roi(lit)).sum())


def delta(first, second):
    mask = roi(first)
    difference = np.abs(first - second)
    return (float(difference[mask].mean()),
            float((difference.max(axis=2) > 2.0)[mask].mean()))


def admission(log):
    lines = [line for line in log.splitlines() if "SHADOW_ADMIT:" in line]
    if not lines:
        raise RuntimeError("no SHADOW_ADMIT trace")
    fields = {}
    for token in lines[-1].split("SHADOW_ADMIT:", 1)[1].split():
        key, value = token.split("=", 1)
        fields[key] = int(value)
    return fields


def require_current(label, log, sun=None, cascades=None, point=None,
                    requested=None, surface=None, slots=None):
    fields = admission(log)
    for key, expected in (("sun", sun), ("cascades", cascades),
                          ("point", point), ("requested", requested),
                          ("surface", surface), ("slots", slots)):
        if expected is not None and fields.get(key) != expected:
            raise RuntimeError(
                f"{label}: {key}={fields.get(key)} expected {expected} "
                f"({fields})")
    return fields


def fog_admission(log):
    lines = [line for line in log.splitlines() if "FOG_SHADOW:" in line]
    if not lines:
        raise RuntimeError("no FOG_SHADOW trace")
    fields = {}
    for token in lines[-1].split("FOG_SHADOW:", 1)[1].split():
        if "=" not in token or token.startswith("tile0="):
            continue
        key, value = token.split("=", 1)
        try:
            fields[key] = int(value)
        except ValueError:
            fields[key] = float(value)
    return fields


def require_fog(label, log, csm=None, tiles=None, source=None,
                valid_far_max=None):
    fields = fog_admission(log)
    for key, expected in (("csm", csm), ("tiles", tiles),
                          ("source", source)):
        if expected is not None and fields.get(key) != expected:
            raise RuntimeError(
                f"{label}: fog {key}={fields.get(key)} expected {expected} "
                f"({fields})")
    if valid_far_max is not None and fields.get("valid_far", 0.0) > valid_far_max:
        raise RuntimeError(
            f"{label}: fog valid_far={fields.get('valid_far')} above "
            f"{valid_far_max} ({fields})")
    return fields


def point_pair_fixture():
    document = fixture(True, True)
    second = json.loads(json.dumps(document["lights"][0]))
    second["pos"] = [-3.0, 4.0, -3.0]
    second["color"] = [255, 220, 180, 255]
    document["lights"].append(second)
    return document


def cutout_point_pair_fixture():
    document = point_pair_fixture()
    document["models"][1]["params"].update(enableAlphaTest=True,
                                           alphaCutoff=0.1)
    return document


def layered_point_pair_fixture():
    document = fixture_source.fixture(False, True, True, layered=True)
    second = json.loads(json.dumps(document["lights"][0]))
    second["pos"] = [-3.0, 4.0, -3.0]
    second["color"] = [255, 220, 180, 255]
    document["lights"].append(second)
    return document


def with_volume_fog(document):
    document["state"]["ENABLE_VOLUME_FOG"] = True
    return document


#ai: GX-I215 — far-CSM depth-only admission and native layer readback witness.
#[ai: idea=GX-I366] camera-centred cascade slices require visible-floor depth splits for the readback layers.
def pbr_fixture(shadows, cascades, splits):
    document = fixture(False, shadows, cascades)
    document["state"]["shaderQuality"] = 1
    for entry in document["models"]:
        entry["params"]["usePBR"] = True
        entry["params"]["lightingModel"] = 4
    for index, value in enumerate(splits):
        document["csm"][f"distance{index}"] = value
    return document


def require_csm_dump(directory, frame, cascades):
    hashes = set()
    for layer in range(1, cascades):
        path = directory / f"csm_layer{layer}_{frame:06d}.gxrt"
        if not path.is_file():
            raise RuntimeError(f"missing CSM depth dump for layer {layer}")
        payload = path.read_bytes()
        if payload[:8] != b"GXRTF32\x00":
            raise RuntimeError("bad CSM depth dump magic")
        width, height, channels = (int(v) for v in
                                   np.frombuffer(payload[8:20], "<u4"))
        values = np.frombuffer(payload[20:], "<f4")
        if (width, height, channels) != (1024, 1024, 1):
            raise RuntimeError(
                f"layer {layer} bad dump extent {width}x{height}x{channels}")
        if values.size != width * height or not np.isfinite(values).all():
            raise RuntimeError(f"layer {layer} invalid depth payload")
        if float(values.min()) < 0.0 or float(values.max()) > 1.0:
            raise RuntimeError(f"layer {layer} depth outside [0,1]")
        nonclear = int((values < 0.999999).sum())
        if nonclear < 1000:
            raise RuntimeError(
                f"layer {layer} depth readback has too little geometry "
                f"({nonclear} px)")
        hashes.add(values.tobytes())
    if len(hashes) != cascades - 1:
        raise RuntimeError("CSM layers contain duplicate depth images")


def require_match(label, first, second, allowed_mean=MAX_MATCH_MEAN,
                  allowed_fraction=MAX_MATCH_FRACTION):
    mean, fraction = delta(first, second)
    if mean > allowed_mean or fraction > allowed_fraction:
        raise RuntimeError(
            f"{label}: images differ by mean {mean:.3f} "
            f"(allowed {allowed_mean}) and {fraction:.3%} pixels "
            f"(allowed {allowed_fraction:.1%})")
    return mean, fraction


def require_shadow(label, lit, shadowed, minimum=MIN_SHADOW_PX):
    count = shadow_pixels(lit, shadowed)
    if count < minimum:
        raise RuntimeError(f"{label}: shadow too small ({count} px)")
    return count


#[ai: idea=GX-I366] shadow-only range/far strip and upload tuple controls.
RANGE_MODELS = ("pbr", "phong")
RANGE_SHELLS = (4.0, 6.5, 9.0, 11.5)
RANGE_LIGHT = (0.0, 4.0, 3.0)
RANGE_CAMERA = {
    "position": [0.0, 7.0, 24.0],
    "target": [0.0, 2.0, 0.0],
    "up": [0.0, 1.0, 0.0],
    "fovy": 45.0,
    "projection": 0,
}
RANGE_ARMS = {
    "unlimited": {
        "cast": True, "range": 0.0, "far": 13.5,
        "light": True, "cookies": False,
    },
    "range": {
        "cast": True, "range": 5.2, "far": 13.5,
        "light": True, "cookies": False,
    },
    "far": {
        "cast": True, "range": 0.0, "far": 7.8,
        "light": True, "cookies": False,
    },
    "both": {
        "cast": True, "range": 5.2, "far": 7.8,
        "light": True, "cookies": False,
    },
    "cast_off": {
        "cast": False, "range": 5.2, "far": 7.8,
        "light": True, "cookies": False,
    },
    "skipped": {
        "cast": True, "range": 5.2, "far": 13.5,
        "light": True, "cookies": False, "skip": True,
    },
    "dark": {
        "cast": False, "range": 0.0, "far": 13.5,
        "light": False, "cookies": True,
    },
}
RANGE_SHADOWED = {
    "unlimited": frozenset({0, 1, 2, 3}),
    "range": frozenset({0}),
    "far": frozenset({0, 1}),
    "both": frozenset({0}),
    "cast_off": frozenset(),
    "skipped": frozenset(),
    "dark": frozenset(),
}
RANGE_LIT_MIN = 20.0
RANGE_SHADOW_MIN = 15.0
RANGE_MATCH_MEAN = 1.0
RANGE_MATCH_FRACTION = 0.02
RANGE_JOBS = 4
RANGE_TRACE_UNIFORM = re.compile(
    r"SHADOW_UNIFORMS: frame=(\d+) stage=(setvalues|post-shadow) "
    r"program=(\d+) stamps_sun=(\d+) stamps_cascades=(\d+) "
    r"stamps_point=(\d+) enable=(-?\d+) cascades=(-?\d+) "
    r"near=(\S+) far=(\S+) split0=(\S+) split1=(\S+) split2=(\S+) "
    r"pointFar0=(\S+) pointRange0=(\S+) cookie0=(\d+) "
    r"cookieRect0=(\S+),(\S+),(\S+),(\S+) vp0m0=(\S+) vp1m0=(\S+)")
RANGE_TRACE_SSBO = re.compile(
    r"SHADOW_SSBO: frame=(\d+) stage=(setvalues|post-shadow) "
    r"flags=(\S+) range=(\S+) far=(\S+) "
    r"rect=(\S+),(\S+),(\S+),(\S+)")
RANGE_TRACE_INIT = re.compile(r"CLUSTERS: Init ran \(GX_COMPUTE=(\d)\)")
RANGE_TRACE_BUILD = re.compile(
    r"CLUSTERS: build frame=(\d+) tiles=(\d+)x(\d+) span=(\d+)")
RANGE_TRACE_COMPUTE = re.compile(
    r"CLUSTERS: compute dispatch frame=(\d+) tiles=(\d+)x(\d+) "
    r"span=(\d+)")
RANGE_TRACE_CPU = re.compile(
    r"CLUSTERS: cpu dispatch frame=(\d+) tiles=(\d+)x(\d+) "
    r"span=(\d+)")
RANGE_TRACE_KERNEL = re.compile(
    r"CLUSTERS: compute cull kernel loaded \(id=(\d+)\)")
RANGE_TRACE_COOKIE_OFF = re.compile(r"COOKIE_TEST_OFF: frame=(\d+)")
RANGE_TRACE_GL = re.compile(
    r"GL: detected version \d+\.\d+ \(GLSL [^)]*\) — level \d+, user=\d+, "
    r"tess=\d compute=(\d) ssbo=(\d) bindless=\d geom=\d msaaTex=\d "
    r"instancing=\d")


def range_model(cube, position, scale, tint, pbr):
    entry = copy.deepcopy(cube)
    entry["params"].update({
        "pos": position,
        "scale": scale,
        "rotation": [0.0, 0.0, 0.0],
        "textVisible": False,
        "usePBR": pbr,
        "lightingModel": 4 if pbr else 3,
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
    return entry


def range_fixture(model, arm):
    spec = RANGE_ARMS[arm]
    pbr = model == "pbr"
    document = json.loads(
        (ROOT / "resources/tools/gfx_editor.json").read_text())
    cube = next(entry for entry in document["models"]
                if entry.get("path", "").endswith("primitive/cube.glb"))
    models = []
    for radius in RANGE_SHELLS:
        x = math.sqrt(radius * radius - 13.0)
        models.append(range_model(
            cube, [x, 2.0, 0.0], [0.8, 0.8, 0.8],
            [210, 210, 210, 255], pbr))
        models.append(range_model(
            cube, [-x, 2.0, 0.0], [0.8, 0.8, 0.8],
            [210, 210, 210, 255], pbr))
        models.append(range_model(
            cube, [0.4 * x, 3.2, 1.8], [0.35, 0.35, 0.35],
            [40, 40, 40, 255], pbr))
    document["models"] = models
    light = copy.deepcopy(document["lights"][0])
    light.update({
        "pos": list(RANGE_LIGHT),
        "dir": [0.0, -1.0, 0.0],
        "color": [255, 255, 255, 255],
        "diffuseTint": [255, 255, 255, 255],
        "specularTint": [255, 255, 255, 255],
        "brightness": 6.0 if spec["light"] else 0.0,
        "type": 1,
        "diffuseFactor": 1.0,
        "specularFactor": 0.0,
        "attenConst": 1.0,
        "attenLinear": 0.02,
        "attenQuad": 0.01,
        "castShadows": bool(spec["cast"]),
        "shadowSize": 512,
        "shadowFov": 90.0,
        "shadowFar": spec["far"],
        "shadowRange": spec["range"],
        "cookieEnabled": True,
        "cookiePath": "resources/texture/cookie_window.png",
    })
    document["lights"] = [light]
    document["sun"].update({"brightness": 0.0, "castShadows": False})
    document["state"].update({
        "shaderQuality": 1 if pbr else 0,
        "qualityPreset": 1 if pbr else 0,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": True,
        "ENABLE_LAYERED_SHADOWS": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FXAA": False,
        "ENABLE_TAA": False,
        "ENABLE_AGX_TONEMAP": False,
        "ENABLE_SKYBOX": False,
        "ENABLE_PROCEDURAL_SKY": False,
        "ENABLE_COOKIES": bool(spec["cookies"]),
        "ENABLE_PARTICLES": False,
        "ENABLE_LIGHTING_AMBIENT": False,
        "ENABLE_LIGHTING_DIFFUSE": True,
        "ENABLE_LIGHTING_SPECULAR": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_WATER": False,
        "ENABLE_FOG": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "ENABLE_CLUSTERED": True,
        "ENABLE_LED_CLUSTER": False,
        "SHOW_LIGHT_MARKERS": False,
        "pointShadowBias": 0.3,
        "pointShadowExtra": 0.1,
        "pointShadowMinBias": 0.3,
    })
    document["camera"] = copy.deepcopy(RANGE_CAMERA)
    return document


def range_project(point, width, height):
    position = np.asarray(RANGE_CAMERA["position"], dtype=np.float64)
    target = np.asarray(RANGE_CAMERA["target"], dtype=np.float64)
    up = np.asarray(RANGE_CAMERA["up"], dtype=np.float64)
    forward = target - position
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    true_up = np.cross(right, forward)
    focal = 1.0 / math.tan(math.radians(RANGE_CAMERA["fovy"]) * 0.5)
    aspect = width / height
    relative = np.asarray(point, dtype=np.float64) - position
    depth = float(np.dot(relative, forward))
    ndc_x = float(np.dot(relative, right)) * focal / aspect / depth
    ndc_y = float(np.dot(relative, true_up)) * focal / depth
    return ((ndc_x * 0.5 + 0.5) * width,
            (1.0 - (ndc_y * 0.5 + 0.5)) * height)


def range_patch(image, x, y, radius=6):
    height, width = image.shape[:2]
    ix, iy = int(round(x)), int(round(y))
    if ix - radius < 0 or iy - radius < 0 or ix + radius >= width \
            or iy + radius >= height:
        raise RuntimeError(
            f"range receiver patch outside viewport at ({ix},{iy})")
    return image[iy - radius:iy + radius + 1, ix - radius:ix + radius + 1]


def range_patches(image):
    height, width = image.shape[:2]
    result = {"blocked": [], "free": []}
    for radius in RANGE_SHELLS:
        x = math.sqrt(radius * radius - 13.0)
        for key, sign in (("blocked", 1.0), ("free", -1.0)):
            px, py = range_project([sign * x, 2.0, 0.8], width, height)
            result[key].append(range_patch(image, px, py))
    return result


def range_expected(arm):
    spec = RANGE_ARMS[arm]
    cookie = 1 if spec["cookies"] else 0
    if not spec["cast"] or spec.get("skip"):
        return 0.0, 0.0, cookie
    return spec["far"], spec["range"], cookie


def range_finite(*values):
    for value in values:
        if not math.isfinite(value):
            return False
    return True


def range_trace_float(text, field):
    try:
        value = float(text)
    except (TypeError, ValueError, OverflowError):
        raise RuntimeError(f"malformed numeric {field}")
    if not math.isfinite(value):
        raise RuntimeError(f"nonfinite {field}")
    return value


def range_trace_int(text, field):
    try:
        value = int(text)
    except (TypeError, ValueError, OverflowError):
        raise RuntimeError(f"malformed integer {field}")
    return value


def range_parse_traces(log):
    uniform = []
    ssbo = []
    for line in (log or "").splitlines():
        if "SHADOW_UNIFORMS:" in line:
            if line.count("SHADOW_UNIFORMS:") != 1:
                raise RuntimeError("duplicate SHADOW_UNIFORMS marker")
            text = line[line.index("SHADOW_UNIFORMS:"):]
            match = RANGE_TRACE_UNIFORM.fullmatch(text)
            if not match:
                raise RuntimeError("malformed SHADOW_UNIFORMS trace")
            values = match.groups()
            frame = range_trace_int(values[0], "uniform frame")
            program = range_trace_int(values[2], "uniform program")
            stamps_sun = range_trace_int(values[3], "stamps_sun")
            stamps_cascades = range_trace_int(values[4], "stamps_cascades")
            stamps_point = range_trace_int(values[5], "stamps_point")
            enable = range_trace_int(values[6], "enable")
            cascades = range_trace_int(values[7], "cascades")
            near = range_trace_float(values[8], "near")
            far = range_trace_float(values[9], "far")
            splits = [range_trace_float(values[i], "split")
                      for i in range(10, 13)]
            point_far = range_trace_float(values[13], "pointFar0")
            point_range = range_trace_float(values[14], "pointRange0")
            cookie = range_trace_int(values[15], "cookie0")
            rect = tuple(range_trace_float(values[i], "cookieRect0")
                         for i in range(16, 20))
            vp = [range_trace_float(values[20], "vp0m0"),
                  range_trace_float(values[21], "vp1m0")]
            if near < 0 or far < 0 or len(splits) != 3 or not vp:
                raise RuntimeError("malformed SHADOW_UNIFORMS fields")
            if cookie not in (0, 1) or program <= 0:
                raise RuntimeError("malformed SHADOW_UNIFORMS state")
            uniform.append({
                "frame": frame,
                "stage": values[1],
                "program": program,
                "stamps_sun": stamps_sun,
                "stamps_cascades": stamps_cascades,
                "stamps_point": stamps_point,
                "enable": enable,
                "cascades": cascades,
                "point_far": point_far,
                "point_range": point_range,
                "cookie": cookie,
                "cookie_rect": rect,
            })
        if "SHADOW_SSBO:" in line:
            if line.count("SHADOW_SSBO:") != 1:
                raise RuntimeError("duplicate SHADOW_SSBO marker")
            text = line[line.index("SHADOW_SSBO:"):]
            match = RANGE_TRACE_SSBO.fullmatch(text)
            if not match:
                raise RuntimeError("malformed SHADOW_SSBO trace")
            values = match.groups()
            frame = range_trace_int(values[0], "SSBO frame")
            flags_value = range_trace_float(values[2], "SSBO flags")
            if flags_value != math.trunc(flags_value):
                raise RuntimeError("nonintegral SHADOW_SSBO flags")
            flags = int(flags_value)
            rng = range_trace_float(values[3], "SSBO range")
            far = range_trace_float(values[4], "SSBO far")
            rect = tuple(range_trace_float(values[i], "SSBO rect")
                         for i in range(5, 9))
            if flags < 0:
                raise RuntimeError("malformed SHADOW_SSBO flags")
            ssbo.append({
                "frame": frame,
                "stage": values[1],
                "flags": flags,
                "range": rng,
                "far": far,
                "rect": rect,
            })
    return uniform, ssbo


def range_rect_match(actual, expected):
    return all(abs(a - b) <= 1e-4 for a, b in zip(actual, expected))


def range_route(log, tag, expected):
    lines = (log or "").splitlines()
    want = 1 if expected == "compute" else 0
    init = []
    for line in lines:
        if "CLUSTERS: Init ran" in line:
            marker = "CLUSTERS: Init ran"
            if line.count(marker) != 1:
                raise RuntimeError(f"{tag}: duplicate CLUSTERS init marker")
            match = RANGE_TRACE_INIT.fullmatch(line[line.index(marker):])
            if not match:
                raise RuntimeError(f"{tag}: malformed CLUSTERS init marker")
            init.append(int(match.group(1)))
    if len(init) != 1:
        raise RuntimeError(f"{tag}: missing or duplicate CLUSTERS init marker")
    if init[0] != want:
        raise RuntimeError(
            f"{tag}: init route GX_COMPUTE={init[0]} expected {want}")
    gl_rows = []
    for line in lines:
        marker = "GL: detected version"
        if marker in line:
            if line.count(marker) != 1:
                raise RuntimeError(f"{tag}: duplicate GL capability marker")
            match = RANGE_TRACE_GL.fullmatch(line[line.index(marker):])
            if not match:
                raise RuntimeError(f"{tag}: malformed GL capability record")
            gl_rows.append((int(match.group(1)), int(match.group(2))))
    if not gl_rows:
        raise RuntimeError(f"{tag}: missing GL route capability marker")
    if any(row != (want, want) for row in gl_rows):
        raise RuntimeError(
            f"{tag}: conflicting GL capability records {gl_rows}")
    builds = {}
    for line in lines:
        marker = "CLUSTERS: build frame="
        if marker in line:
            if line.count(marker) != 1:
                raise RuntimeError(f"{tag}: duplicate CLUSTERS build marker")
            match = RANGE_TRACE_BUILD.fullmatch(line[line.index(marker):])
            if not match:
                raise RuntimeError(f"{tag}: malformed CLUSTERS build trace")
            frame, tx, ty, span = (int(v) for v in match.groups())
            if tx <= 0 or ty <= 0 or span <= 0:
                raise RuntimeError(f"{tag}: invalid CLUSTERS build values")
            if frame in builds:
                raise RuntimeError(
                    f"{tag}: duplicate/conflicting CLUSTERS build record")
            builds[frame] = (tx, ty, span)
    if FRAME not in builds or builds[FRAME][2] != 1:
        raise RuntimeError(f"{tag}: missing frame-{FRAME} cluster build")

    def dispatch_rows(marker, pattern):
        rows = {}
        for line in lines:
            if marker in line:
                if line.count(marker) != 1:
                    raise RuntimeError(
                        f"{tag}: duplicate dispatch marker {marker}")
                match = pattern.fullmatch(line[line.index(marker):])
                if not match:
                    raise RuntimeError(
                        f"{tag}: malformed dispatch trace {marker}")
                frame, tx, ty, span = (int(v) for v in match.groups())
                if tx <= 0 or ty <= 0 or span <= 0:
                    raise RuntimeError(
                        f"{tag}: invalid dispatch values {marker}")
                if frame in rows:
                    raise RuntimeError(
                        f"{tag}: duplicate dispatch record {marker}")
                rows[frame] = (tx, ty, span)
        return rows

    compute_rows = dispatch_rows(
        "CLUSTERS: compute dispatch", RANGE_TRACE_COMPUTE)
    cpu_rows = dispatch_rows(
        "CLUSTERS: cpu dispatch", RANGE_TRACE_CPU)
    kernel = []
    for line in lines:
        marker = "CLUSTERS: compute cull kernel loaded"
        if marker in line:
            if line.count(marker) != 1:
                raise RuntimeError(f"{tag}: duplicate compute kernel marker")
            match = RANGE_TRACE_KERNEL.fullmatch(line[line.index(marker):])
            if not match:
                raise RuntimeError(f"{tag}: malformed compute kernel marker")
            if int(match.group(1)) <= 0:
                raise RuntimeError(f"{tag}: invalid compute kernel id")
            kernel.append(int(match.group(1)))
    if expected == "compute":
        if len(kernel) != 1:
            raise RuntimeError(f"{tag}: compute route kernel load mismatch")
        if FRAME not in compute_rows:
            raise RuntimeError(
                f"{tag}: compute route missing frame-{FRAME} dispatch")
        if cpu_rows:
            raise RuntimeError(
                f"{tag}: compute route emitted CPU dispatch fallback")
    else:
        if kernel or compute_rows:
            raise RuntimeError(
                f"{tag}: uniform route loaded/dispatched compute kernel")
        if FRAME not in cpu_rows:
            raise RuntimeError(
                f"{tag}: uniform route missing frame-{FRAME} CPU dispatch")
    dispatch = compute_rows if expected == "compute" else cpu_rows
    if dispatch[FRAME] != builds[FRAME]:
        raise RuntimeError(
            f"{tag}: frame-{FRAME} dispatch tuple {dispatch[FRAME]} "
            f"does not match build {builds[FRAME]}")
    if any(tx <= 0 or ty <= 0 or span <= 0
           for tx, ty, span in list(compute_rows.values())
           + list(cpu_rows.values())):
        raise RuntimeError(f"{tag}: empty dispatch coverage")
    return expected


def range_traces(log, tag, arm, route):
    spec = RANGE_ARMS[arm]
    far, rng, cookie = range_expected(arm)
    admitted = 1 if spec["cast"] and not spec.get("skip") else 0
    expected_flags = (2 if spec["cast"] else 0) + (4 if cookie else 0)
    expected_rect = ((0.0, 0.0, 0.125, 0.125) if cookie
                     else (0.0, 0.0, 0.0, 0.0))
    try:
        uniform, ssbo = range_parse_traces(log)
    except RuntimeError as error:
        raise RuntimeError(f"{tag}: {error}")
    if not uniform:
        raise RuntimeError(f"{tag}: missing SHADOW_UNIFORMS trace")
    frame_rows = [row for row in uniform if row["frame"] == FRAME]
    if not frame_rows:
        raise RuntimeError(f"{tag}: missing frame-{FRAME} uniform trace")
    programs = {row["program"] for row in frame_rows}
    if len(programs) != 1 or min(programs) <= 0:
        raise RuntimeError(f"{tag}: inconsistent uniform program")
    post = [row for row in frame_rows if row["stage"] == "post-shadow"]
    if len(post) != 1:
        raise RuntimeError(f"{tag}: expected one post-shadow uniform record")
    post_index = frame_rows.index(post[0])
    pre = frame_rows[:post_index]
    after = frame_rows[post_index + 1:]
    if not pre or any(row["stage"] != "setvalues" for row in pre):
        raise RuntimeError(f"{tag}: missing pre-shadow setvalues record")
    for row in pre:
        if row["stamps_point"] != 0:
            raise RuntimeError(f"{tag}: pre-shadow stamp already current")
    if post[0]["stamps_sun"] != 0 or post[0]["stamps_cascades"] != 0:
        raise RuntimeError(f"{tag}: unexpected sun/cascade stamps")
    if post[0]["stamps_point"] != admitted:
        raise RuntimeError(
            f"{tag}: post-shadow stamps_point={post[0]['stamps_point']} "
            f"expected {admitted}")
    for row in after:
        if row["stage"] != "setvalues" or row["stamps_point"] != admitted:
            raise RuntimeError(f"{tag}: bad post-shadow setvalues stamp")
    if route == "uniform":
        for row in pre:
            if abs(row["point_far"]) > 1e-3 \
                    or abs(row["point_range"]) > 1e-3:
                raise RuntimeError(f"{tag}: pre-shadow range/far not cleared")
            if row["cookie"] != cookie \
                    or not range_rect_match(row["cookie_rect"], expected_rect):
                raise RuntimeError(f"{tag}: pre-shadow cookie mismatch")
        for row in (post + after):
            if abs(row["point_far"] - far) > 1e-3 \
                    or abs(row["point_range"] - rng) > 1e-3:
                raise RuntimeError(
                    f"{tag}: uniform point shadow tuple "
                    f"far={row['point_far']} range={row['point_range']}, "
                    f"expected far={far} range={rng}")
            if row["cookie"] != cookie \
                    or not range_rect_match(row["cookie_rect"], expected_rect):
                raise RuntimeError(
                    f"{tag}: uniform cookie flag/rect mismatch")
        if ssbo:
            raise RuntimeError(f"{tag}: uniform route emitted SHADOW_SSBO")
        return
    if not ssbo:
        raise RuntimeError(f"{tag}: compute route missing SHADOW_SSBO trace")
    ssbo_frame = [row for row in ssbo if row["frame"] == FRAME]
    if not ssbo_frame:
        raise RuntimeError(f"{tag}: missing frame-{FRAME} SSBO trace")
    ssbo_post = [row for row in ssbo_frame if row["stage"] == "post-shadow"]
    if len(ssbo_post) != 1:
        raise RuntimeError(f"{tag}: expected one post-shadow SSBO record")
    ssbo_index = ssbo_frame.index(ssbo_post[0])
    ssbo_pre = ssbo_frame[:ssbo_index]
    ssbo_after = ssbo_frame[ssbo_index + 1:]
    if not ssbo_pre or any(row["stage"] != "setvalues"
                           for row in ssbo_pre):
        raise RuntimeError(f"{tag}: missing pre-shadow SSBO setvalues")
    for row in ssbo_pre:
        if abs(row["range"]) > 1e-3 or abs(row["far"]) > 1e-3:
            raise RuntimeError(f"{tag}: pre-shadow SSBO range/far not cleared")
        if row["flags"] != expected_flags \
                or not range_rect_match(row["rect"], expected_rect):
            raise RuntimeError(f"{tag}: pre-shadow SSBO flags/rect mismatch")
    for row in ssbo_post + ssbo_after:
        if abs(row["far"] - far) > 1e-3 or abs(row["range"] - rng) > 1e-3:
            raise RuntimeError(
                f"{tag}: SSBO point shadow tuple far={row['far']} "
                f"range={row['range']}, expected far={far} range={rng}")
        if row["flags"] != expected_flags \
                or not range_rect_match(row["rect"], expected_rect):
            raise RuntimeError(f"{tag}: SSBO flags/rect mismatch")
    for row in ssbo_after:
        if row["stage"] != "setvalues":
            raise RuntimeError(f"{tag}: unexpected post-shadow SSBO stage")


def range_match(label, first, second):
    delta = np.abs(first - second)
    mean = float(delta.mean())
    fraction = float((delta.max(axis=2) > 4.0).mean())
    if mean > RANGE_MATCH_MEAN or fraction > RANGE_MATCH_FRACTION:
        raise RuntimeError(
            f"{label}: lit receiver differs (mean={mean:.3f}, "
            f"fraction={fraction:.3f})")


#[ai: idea=GX-I366] pin route GL level and context against ambient hooks/settings.
def route_env(route, extra=None):
    if route == "compute":
        values = {"GX_GL_LEVEL": "430", "GX_GL43_CONTEXT": "1"}
    elif route == "uniform":
        values = {"GX_GL_LEVEL": "330", "GX_GL43_CONTEXT": "0"}
    else:
        raise RuntimeError(f"unknown route {route}")
    values.update({"GX_GL30_CONTEXT": "0", "GX_GL31_CONTEXT": "0",
                   "GX_GL32_CONTEXT": "0"})
    if extra:
        values.update(extra)
    return values


def range_capture_arm(run, model, arm, route):
    tag = f"range_{model}_{arm}"
    arm_env = route_env(route, {
        "GX_T_SHADOW_UNIFORM_TRACE": "1",
        "GX_T_CLUSTER_TRACE": "1",
        "GX_NO_CLUSTER": "0", "GX_NO_COMPUTE": "0",
        "GX_LAYERED_SHADOWS": "0"})
    if RANGE_ARMS[arm].get("skip"):
        arm_env["GX_T_SHADOW_SKIP_POINT"] = "20"
    return tag, capture(run, tag, range_fixture(model, arm), arm_env)


def range_checks(run, expect_route):
    summary = {}
    jobs = []
    with ThreadPoolExecutor(max_workers=RANGE_JOBS) as pool:
        for model in RANGE_MODELS:
            for arm in RANGE_ARMS:
                jobs.append((model, arm, pool.submit(
                    range_capture_arm, run, model, arm, expect_route)))
        captured = {}
        for model, arm, future in jobs:
            tag, (image, log) = future.result()
            if re.search(r"GL_DEBUG \[HIGH\]|\[ ERROR", log):
                raise RuntimeError(f"{tag}: GL/engine error in renderer log")
            range_route(log, tag, expect_route)
            range_traces(log, tag, arm, expect_route)
            captured[(model, arm)] = image
    for model in RANGE_MODELS:
        patches = {arm: range_patches(captured[(model, arm)])
                   for arm in RANGE_ARMS}
        off = patches["cast_off"]
        dark = patches["dark"]
        off_means = {key: [float(patch.mean()) for patch in off[key]]
                     for key in ("blocked", "free")}
        dark_means = {key: [float(patch.mean()) for patch in dark[key]]
                      for key in ("blocked", "free")}
        for key in ("blocked", "free"):
            for index in range(len(RANGE_SHELLS)):
                if off_means[key][index] - dark_means[key][index] \
                        < RANGE_LIT_MIN:
                    raise RuntimeError(
                        f"{model}: {key} receiver {index} direct light "
                        f"missing (off={off_means[key][index]:.2f} "
                        f"dark={dark_means[key][index]:.2f})")
        arm_means = {}
        for arm in RANGE_ARMS:
            if arm == "dark":
                continue
            means = {}
            for key in ("blocked", "free"):
                means[key] = []
                for index in range(len(RANGE_SHELLS)):
                    label = f"{model}/{arm}/{key}{index}"
                    patch = patches[arm][key][index]
                    mean = float(patch.mean())
                    if key == "blocked" and index in RANGE_SHADOWED[arm]:
                        delta = off_means[key][index] - mean
                        if delta < RANGE_SHADOW_MIN:
                            raise RuntimeError(
                                f"{label}: shadow delta {delta:.2f} below "
                                f"{RANGE_SHADOW_MIN}")
                    else:
                        range_match(label, patch, off[key][index])
                        if mean - dark_means[key][index] < RANGE_LIT_MIN:
                            raise RuntimeError(
                                f"{label}: direct light deleted or "
                                f"unexpected shadow")
                    means[key].append(round(mean, 2))
            arm_means[arm] = means
        summary[model] = {
            "off": {key: [round(v, 2) for v in off_means[key]]
                    for key in ("blocked", "free")},
            "dark": {key: [round(v, 2) for v in dark_means[key]]
                     for key in ("blocked", "free")},
            "arms": arm_means,
        }
    return expect_route, summary


#[ai: idea=GX-I366] lit spot-cookie, retained-state and atlas-unready live controls.
COOKIE_OFF_FROM = 20
COOKIE_RECT = (0.0, 0.0, 0.125, 0.125)
COOKIE_ZERO = (0.0, 0.0, 0.0, 0.0)
COOKIE_MIN_MEAN = 1.0
COOKIE_MIN_FRACTION = 0.05
COOKIE_DARK_ROI = (0.55, 0.63, 0.30, 0.68)
COOKIE_WHITE_ROI = (0.36, 0.44, 0.30, 0.68)
COOKIE_DARK_MIN = 30.0
COOKIE_WHITE_TOL = 3.0
COOKIE_LIT_MIN = 80.0


def cookie_fixture(cookie_path, cookies):
    document = json.loads(
        (ROOT / "resources/tools/gfx_editor.json").read_text())
    cube = next(entry for entry in document["models"]
                if entry.get("path", "").endswith("primitive/cube.glb"))
    receiver = range_model(
        cube, [0.0, 0.0, 0.0], [1.8, 1.8, 0.2],
        [220, 220, 220, 255], False)
    document["models"] = [receiver]
    light = copy.deepcopy(document["lights"][0])
    light.update({
        "pos": [0.0, 1.5, 5.0],
        "dir": [0.0, -1.5, -5.0],
        "fov": 55.0,
        "color": [255, 255, 255, 255],
        "diffuseTint": [255, 255, 255, 255],
        "specularTint": [255, 255, 255, 255],
        "brightness": 8.0,
        "type": 2,
        "diffuseFactor": 1.0,
        "specularFactor": 0.0,
        "attenConst": 1.0,
        "attenLinear": 0.05,
        "attenQuad": 0.01,
        "castShadows": False,
        "shadowSize": 512,
        "shadowFov": 90.0,
        "shadowFar": 30.0,
        "shadowRange": 0.0,
        "cookieEnabled": True,
        "cookiePath": str(cookie_path),
    })
    document["lights"] = [light]
    document["sun"].update({"brightness": 0.0, "castShadows": False})
    document["state"].update({
        "shaderQuality": 0,
        "qualityPreset": 0,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_LAYERED_SHADOWS": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_FXAA": False,
        "ENABLE_TAA": False,
        "ENABLE_AGX_TONEMAP": False,
        "ENABLE_SKYBOX": False,
        "ENABLE_PROCEDURAL_SKY": False,
        "ENABLE_COOKIES": bool(cookies),
        "ENABLE_PARTICLES": False,
        "ENABLE_LIGHTING_AMBIENT": False,
        "ENABLE_LIGHTING_DIFFUSE": True,
        "ENABLE_LIGHTING_SPECULAR": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_WATER": False,
        "ENABLE_FOG": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "ENABLE_CLUSTERED": True,
        "ENABLE_LED_CLUSTER": False,
        "SHOW_LIGHT_MARKERS": False,
    })
    document["camera"] = {
        "position": [0.0, 1.2, 8.0],
        "target": [0.0, 0.0, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    return document


def cookie_env(route, extra=None):
    return route_env(route, {
        "GX_T_SHADOW_UNIFORM_TRACE": "1",
        "GX_T_CLUSTER_TRACE": "1",
        "GX_NO_CLUSTER": "0", "GX_NO_COMPUTE": "0",
        "GX_LAYERED_SHADOWS": "0", "GX_NO_AE": "1",
        **(extra or {})})


def cookie_roi(image):
    height, width = image.shape[:2]
    return image[int(height * 0.15):int(height * 0.85),
                 int(width * 0.15):int(width * 0.85)]


def cookie_patch_mean(image, region):
    height, width = image.shape[:2]
    x0, x1, y0, y1 = region
    patch = image[int(height * y0):int(height * y1),
                  int(width * x0):int(width * x1)]
    if patch.size == 0:
        raise RuntimeError("cookie patch outside image")
    return float(patch.mean())


def cookie_response_metrics(on_image, off_image):
    dark_on = cookie_patch_mean(on_image, COOKIE_DARK_ROI)
    dark_off = cookie_patch_mean(off_image, COOKIE_DARK_ROI)
    white_on = cookie_patch_mean(on_image, COOKIE_WHITE_ROI)
    white_off = cookie_patch_mean(off_image, COOKIE_WHITE_ROI)
    if dark_off < COOKIE_LIT_MIN or white_off < COOKIE_LIT_MIN:
        raise RuntimeError(
            "cookie_on: receiver-interior patch is not lit "
            f"(dark_off={dark_off:.2f} white_off={white_off:.2f})")
    dark_attenuation = dark_off - dark_on
    if dark_attenuation < COOKIE_DARK_MIN \
            or dark_on > dark_off * 0.25:
        raise RuntimeError(
            f"cookie_on: dark half not attenuated "
            f"(on={dark_on:.2f} off={dark_off:.2f})")
    white_delta = white_on - white_off
    if abs(white_delta) > COOKIE_WHITE_TOL \
            or white_on < white_off * 0.9:
        raise RuntimeError(
            f"cookie_on: white half direct lighting not preserved "
            f"(on={white_on:.2f} off={white_off:.2f})")
    return {
        "dark_on": dark_on,
        "dark_off": dark_off,
        "dark_attenuation": dark_attenuation,
        "white_on": white_on,
        "white_off": white_off,
        "white_delta": white_delta,
    }


def cookie_fallback_metrics(label, first, second):
    difference = np.abs(cookie_roi(first) - cookie_roi(second))
    mean = float(difference.mean())
    maximum = float(difference.max())
    fraction = float((difference.max(axis=2) > 4.0).mean())
    if mean > RANGE_MATCH_MEAN or fraction > RANGE_MATCH_FRACTION:
        raise RuntimeError(
            f"{label}: fallback differs (mean={mean:.3f}, "
            f"max={maximum:.3f}, fraction={fraction:.3f})")
    return mean, maximum, fraction


def cookie_transition_marker(log, tag):
    lines = [line for line in (log or "").splitlines()
             if "COOKIE_TEST_OFF:" in line]
    if len(lines) != 1:
        raise RuntimeError(f"{tag}: expected one COOKIE_TEST_OFF marker")
    line = lines[0]
    if line.count("COOKIE_TEST_OFF:") != 1:
        raise RuntimeError(f"{tag}: duplicate COOKIE_TEST_OFF marker")
    text = line[line.index("COOKIE_TEST_OFF:"):]
    match = RANGE_TRACE_COOKIE_OFF.fullmatch(text)
    if not match:
        raise RuntimeError(f"{tag}: malformed COOKIE_TEST_OFF marker")
    if int(match.group(1)) != COOKIE_OFF_FROM:
        raise RuntimeError(
            f"{tag}: COOKIE_TEST_OFF frame={match.group(1)} expected "
            f"{COOKIE_OFF_FROM}")
    return int(match.group(1))


def cookie_trace_rows(log, tag, route, active, transition):
    expected_cookie = 1 if active else 0
    expected_rect = COOKIE_RECT if active else COOKIE_ZERO
    expected_flags = 4 if active else 0
    try:
        uniform, ssbo = range_parse_traces(log)
    except RuntimeError as error:
        raise RuntimeError(f"{tag}: {error}")
    if transition:
        cookie_transition_marker(log, tag)
    if not uniform:
        raise RuntimeError(f"{tag}: missing SHADOW_UNIFORMS trace")
    frame_rows = [row for row in uniform if row["frame"] == FRAME]
    if not frame_rows:
        raise RuntimeError(f"{tag}: missing frame-{FRAME} uniform trace")
    post = [row for row in frame_rows if row["stage"] == "post-shadow"]
    if len(post) != 1:
        raise RuntimeError(f"{tag}: expected one post-shadow uniform record")
    for row in frame_rows:
        if row["stamps_point"] != 0:
            raise RuntimeError(f"{tag}: cookie fixture has point stamp")
        if abs(row["point_far"]) > 1e-3 or abs(row["point_range"]) > 1e-3:
            raise RuntimeError(f"{tag}: cookie fixture point tuple nonzero")
        if row["cookie"] != expected_cookie \
                or not range_rect_match(row["cookie_rect"], expected_rect):
            raise RuntimeError(f"{tag}: uniform cookie flag/rect mismatch")
    if transition:
        before = [row for row in uniform
                  if row["frame"] == COOKIE_OFF_FROM - 1]
        after = [row for row in uniform
                 if row["frame"] >= COOKIE_OFF_FROM]
        if not before:
            raise RuntimeError(
                f"{tag}: missing frame-{COOKIE_OFF_FROM - 1} cookie state")
        if any(row["cookie"] != 1
               or not range_rect_match(row["cookie_rect"], COOKIE_RECT)
               for row in before):
            raise RuntimeError(
                f"{tag}: pre-transition uniform cookie state not active")
        if not after:
            raise RuntimeError(f"{tag}: missing post-transition cookie state")
        if not any(row["frame"] == COOKIE_OFF_FROM for row in after):
            raise RuntimeError(
                f"{tag}: missing frame-{COOKIE_OFF_FROM} cookie state")
        if any(row["cookie"] != 0
               or not range_rect_match(row["cookie_rect"], COOKIE_ZERO)
               for row in after):
            raise RuntimeError(
                f"{tag}: uniform transition delayed cookie clearing")
    if route == "uniform":
        if ssbo:
            raise RuntimeError(f"{tag}: uniform route emitted SHADOW_SSBO")
        return
    if not ssbo:
        raise RuntimeError(f"{tag}: compute route missing SHADOW_SSBO trace")
    ssbo_frame = [row for row in ssbo if row["frame"] == FRAME]
    if not ssbo_frame:
        raise RuntimeError(f"{tag}: missing frame-{FRAME} SSBO trace")
    posts = [row for row in ssbo_frame if row["stage"] == "post-shadow"]
    if len(posts) != 1:
        raise RuntimeError(f"{tag}: expected one post-shadow SSBO record")
    for row in ssbo_frame:
        if row["flags"] != expected_flags \
                or abs(row["range"]) > 1e-3 or abs(row["far"]) > 1e-3 \
                or not range_rect_match(row["rect"], expected_rect):
            raise RuntimeError(f"{tag}: SSBO cookie tuple mismatch")
    if transition:
        before = [row for row in ssbo
                  if row["frame"] == COOKIE_OFF_FROM - 1]
        after = [row for row in ssbo
                 if row["frame"] >= COOKIE_OFF_FROM]
        if not before:
            raise RuntimeError(
                f"{tag}: missing frame-{COOKIE_OFF_FROM - 1} SSBO state")
        if any(row["flags"] != 4
               or not range_rect_match(row["rect"], COOKIE_RECT)
               for row in before):
            raise RuntimeError(
                f"{tag}: pre-transition SSBO cookie state not active")
        if not after:
            raise RuntimeError(f"{tag}: missing post-transition SSBO state")
        if not any(row["frame"] == COOKIE_OFF_FROM for row in after):
            raise RuntimeError(
                f"{tag}: missing frame-{COOKIE_OFF_FROM} SSBO state")
        if any(row["flags"] != 0
               or not range_rect_match(row["rect"], COOKIE_ZERO)
               for row in after):
            raise RuntimeError(
                f"{tag}: SSBO transition delayed cookie clearing")


def cookie_capture(run, tag, cookie_path, cookies, route, extra=None):
    return tag, capture(
        run, tag, cookie_fixture(cookie_path, cookies),
        cookie_env(route, extra))


def cookie_checks(run, expect_route):
    cookie_path = run / "cookie_halves.png"
    pixels = np.zeros((256, 256), dtype=np.uint8)
    pixels[:, 128:] = 255
    Image.fromarray(pixels, mode="L").save(cookie_path)
    jobs = [
        ("cookie_on", True, None),
        ("cookie_off", False, None),
        ("cookie_transition", True, {
            "GX_T_COOKIES_FROM": str(COOKIE_OFF_FROM)}),
        ("cookie_unready", True, {
            "GX_T_COOKIE_STAGING_FAIL": "2"}),
    ]
    captured = {}
    with ThreadPoolExecutor(max_workers=RANGE_JOBS) as pool:
        futures = {}
        for tag, cookies, extra in jobs:
            futures[tag] = pool.submit(
                cookie_capture, run, tag, cookie_path, cookies,
                expect_route, extra)
        for tag, _, _ in jobs:
            name, (image, log) = futures[tag].result()
            if re.search(r"GL_DEBUG \[HIGH\]|\[ ERROR", log):
                raise RuntimeError(f"{name}: GL/engine error in renderer log")
            range_route(log, name, expect_route)
            captured[tag] = (image, log)
    on_image, on_log = captured["cookie_on"]
    off_image, off_log = captured["cookie_off"]
    trans_image, trans_log = captured["cookie_transition"]
    unready_image, unready_log = captured["cookie_unready"]
    cookie_trace_rows(on_log, "cookie_on", expect_route, True, False)
    cookie_trace_rows(off_log, "cookie_off", expect_route, False, False)
    cookie_trace_rows(trans_log, "cookie_transition", expect_route,
                      False, True)
    cookie_trace_rows(unready_log, "cookie_unready", expect_route,
                      False, False)
    if "COOKIE_ATLAS: staging allocation failed; publication aborted" \
            not in unready_log:
        raise RuntimeError("cookie_unready: atlas abort trace missing")
    metrics = cookie_response_metrics(on_image, off_image)
    trans_mean, trans_max, _ = cookie_fallback_metrics(
        "cookie_transition fallback", trans_image, off_image)
    unready_mean, unready_max, _ = cookie_fallback_metrics(
        "cookie_unready fallback", unready_image, off_image)
    print(f"SHADOW_COOKIE: PASS route={expect_route} "
          f"dark_attenuation={metrics['dark_attenuation']:.2f} "
          f"white_delta={metrics['white_delta']:.2f} "
          f"transition-fallback mean={trans_mean:.4f} max={trans_max:.2f} "
          f"unready-fallback mean={unready_mean:.4f} max={unready_max:.2f}")
    return expect_route, metrics


#[ai: idea=GX-I366] translated/rotated scene and camera-travel sun/CSM projection witness.
CSM_PROJECTION_CENTER = (24.0, 0.0, -12.0)
CSM_PROJECTION_DISTANCES = (10.0, 30.0, 60.0, 100.0)
CSM_PROJECTION_ROTATION = 35.0
CSM_PROJECTION_SUN_DIR = (1.0, -1.0, 1.0)
CSM_PROJECTION_TARGET_OFFSET = (0.0, 0.5, 0.0)
CSM_PROJECTION_FOVY = 45.0
CSM_PROJECTION_NEAR = 0.1
CSM_PROJECTION_FAR = 1000.0
CSM_PROJECTION_BLEND_SCALE = 1.0
CSM_PROJECTION_CAMERA_NEAR = (0.0, 5.0, 7.0)
CSM_PROJECTION_CAMERA_FAR = (0.0, 8.0, 16.0)
CSM_PROJECTION_ROTATED_LOCAL = (2.0, -1.0)
CSM_PROJECTION_CASTER_LOCAL = (2.5, -1.4)
CSM_PROJECTION_CASTER_SCALE = 0.7
CSM_PROJECTION_SHADOW_POINT = (
    CSM_PROJECTION_CASTER_LOCAL[0] + 2.0 * CSM_PROJECTION_CASTER_SCALE,
    0.0,
    CSM_PROJECTION_CASTER_LOCAL[1] + 2.0 * CSM_PROJECTION_CASTER_SCALE)
CSM_PREFIX_SPLITS = (2.0, 4.0, 6.0, 20.0)
CSM_PREFIX_NEAR_CASTER_LOCAL = (-4.0, 2.5)
CSM_PREFIX_NEAR_SHADOW_POINT = (
    CSM_PREFIX_NEAR_CASTER_LOCAL[0] + 2.0 * CSM_PROJECTION_CASTER_SCALE,
    0.0,
    CSM_PREFIX_NEAR_CASTER_LOCAL[1] + 2.0 * CSM_PROJECTION_CASTER_SCALE)
CSM_BAND_SPLITS = (
    (20.0, 30.0, 60.0, 100.0),
    (2.0, 30.0, 60.0, 100.0),
    (2.0, 3.0, 30.0, 100.0),
    (2.0, 3.0, 4.0, 100.0),
)
CSM_UPLOAD_RE = re.compile(
    r"CSM_UPLOAD: frame=(\d+) stage=(setvalues|post-shadow) "
    r"requested=(\d+) admitted=(\d+) partial=(-?\d+) "
    r"valid_far=(\S+) split0=(\S+) split1=(\S+) split2=(\S+) "
    r"vp0m0=(\S+) vp0h=([0-9a-fA-F]{8}) "
    r"vp1m0=(\S+) vp1h=([0-9a-fA-F]{8}) "
    r"vp2m0=(\S+) vp2h=([0-9a-fA-F]{8}) "
    r"vp3m0=(\S+) vp3h=([0-9a-fA-F]{8})")
CSM_VOLUME_RE = re.compile(
    r"CSM_VOLUME: frame=(\d+) cascade=(\d+) "
    r"target=(-?\d+\.\d+),(-?\d+\.\d+),(-?\d+\.\d+) "
    r"size=(-?\d+\.\d+) near=(-?\d+\.\d+) far=(-?\d+\.\d+)")


def csm_caster_position(rotated):
    center = CSM_PROJECTION_CENTER
    if not rotated:
        return [center[0] + CSM_PROJECTION_CASTER_LOCAL[0],
                center[1] + CSM_PROJECTION_CASTER_SCALE,
                center[2] + CSM_PROJECTION_CASTER_LOCAL[1]]
    angle = math.radians(rotated)
    local_x, local_z = CSM_PROJECTION_ROTATED_LOCAL
    return [
        center[0] + math.cos(angle) * local_x - math.sin(angle) * local_z,
        center[1] + CSM_PROJECTION_CASTER_SCALE,
        center[2] + math.sin(angle) * local_x + math.cos(angle) * local_z]


def csm_projection_fixture(shadows=True, cascades=1, rotated=0.0,
                           camera_offset=CSM_PROJECTION_CAMERA_NEAR):
    center = CSM_PROJECTION_CENTER
    document = json.loads(
        (ROOT / "resources/tools/gfx_editor.json").read_text())
    cube = next(entry for entry in document["models"]
                if entry.get("path", "").endswith("primitive/cube.glb"))
    material = {"rotation": [0.0, rotated, 0.0],
                "usePBR": True, "lightingModel": 4}
    floor = fixture_source.model(
        cube, [center[0], center[1] - 0.06, center[2]],
        [10.0, 0.06, 6.0], [220, 220, 220, 255], material)
    caster = fixture_source.model(
        cube, csm_caster_position(rotated),
        [CSM_PROJECTION_CASTER_SCALE] * 3,
        [255, 0, 255, 255], material)
    document["models"] = [floor, caster]
    document["sun"].update({
        "dir": list(CSM_PROJECTION_SUN_DIR),
        "brightness": 2.0,
        "castShadows": True,
    })
    document["lights"] = []
    document["state"].update({
        "ENABLE_SHADOWS": bool(shadows),
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_LAYERED_SHADOWS": False,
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
        "ENABLE_LIGHTING_AMBIENT": False,
        "ENABLE_LIGHTING_DIFFUSE": True,
        "ENABLE_LIGHTING_SPECULAR": False,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_WATER": False,
        "ENABLE_FOG": False,
        "ENABLE_VOLUME_FOG": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "shaderQuality": 1,
        "qualityPreset": 1,
    })
    document["csm"].update({
        "cascadeCount": cascades,
        "distance0": CSM_PROJECTION_DISTANCES[0],
        "distance1": CSM_PROJECTION_DISTANCES[1],
        "distance2": CSM_PROJECTION_DISTANCES[2],
        "distance3": CSM_PROJECTION_DISTANCES[3],
        "blendScale": CSM_PROJECTION_BLEND_SCALE,
    })
    document["camera"] = {
        "position": [center[0] + camera_offset[0],
                     center[1] + camera_offset[1],
                     center[2] + camera_offset[2]],
        "target": [center[0] + CSM_PROJECTION_TARGET_OFFSET[0],
                   center[1] + CSM_PROJECTION_TARGET_OFFSET[1],
                   center[2] + CSM_PROJECTION_TARGET_OFFSET[2]],
        "up": [0.0, 1.0, 0.0],
        "fovy": CSM_PROJECTION_FOVY,
        "projection": 0,
    }
    return document


def csm_volumes(log, label, expected):
    records = {}
    for line in (log or "").splitlines():
        if "CSM_VOLUME:" not in line:
            continue
        if line.count("CSM_VOLUME:") != 1:
            raise RuntimeError(f"{label}: duplicate CSM_VOLUME marker")
        text = line[line.index("CSM_VOLUME:"):]
        match = CSM_VOLUME_RE.fullmatch(text)
        if not match:
            raise RuntimeError(f"{label}: malformed CSM_VOLUME trace")
        frame = int(match.group(1))
        cascade = int(match.group(2))
        values = [float(match.group(i)) for i in range(3, 9)]
        if not range_finite(*values):
            raise RuntimeError(f"{label}: nonfinite CSM_VOLUME field")
        target = tuple(values[0:3])
        size, near_plane, far_plane = values[3:6]
        if size <= 0.0 or near_plane <= 0.0 or far_plane <= near_plane:
            raise RuntimeError(f"{label}: invalid CSM volume depth/size")
        key = (frame, cascade)
        if key in records:
            raise RuntimeError(f"{label}: duplicate CSM_VOLUME record")
        records[key] = {
            "target": target,
            "size": size,
            "near": near_plane,
            "far": far_plane,
        }
    frame_rows = {cascade: value
                  for (frame, cascade), value in records.items()
                  if frame == FRAME}
    if set(frame_rows) != set(range(expected)):
        raise RuntimeError(
            f"{label}: frame-{FRAME} CSM cascades {sorted(frame_rows)} "
            f"expected {list(range(expected))}")
    return frame_rows


def csm_view_depth(camera_offset, point=(0.0, 0.0, 0.0)):
    center = np.asarray(CSM_PROJECTION_CENTER, dtype=np.float64)
    target = center + np.asarray(CSM_PROJECTION_TARGET_OFFSET,
                                 dtype=np.float64)
    position = center + np.asarray(camera_offset, dtype=np.float64)
    world_point = center + np.asarray(point, dtype=np.float64)
    forward = target - position
    forward /= np.linalg.norm(forward)
    return float(np.dot(world_point - position, forward))


def csm_light_basis():
    direction = np.asarray(CSM_PROJECTION_SUN_DIR, dtype=np.float64)
    direction /= np.linalg.norm(direction)
    up_ref = (np.array([0.0, 0.0, 1.0], dtype=np.float64)
              if abs(direction[1]) > 0.99
              else np.array([0.0, 1.0, 0.0], dtype=np.float64))
    right = np.cross(direction, up_ref)
    right /= np.linalg.norm(right)
    up = np.cross(right, direction)
    up /= np.linalg.norm(up)
    return direction, right, up


def csm_model_points(rotated):
    center = np.asarray(CSM_PROJECTION_CENTER, dtype=np.float64)
    angle = math.radians(rotated)
    cosine, sine = math.cos(angle), math.sin(angle)
    floor_center = center + np.array([0.0, -0.06, 0.0])
    models = (
        (np.array([10.0, 0.06, 6.0]), floor_center),
        (np.array([CSM_PROJECTION_CASTER_SCALE] * 3),
         np.asarray(csm_caster_position(rotated), dtype=np.float64)),
    )
    points = []
    for scale, position in models:
        for corner in range(8):
            local = np.array([
                scale[0] if corner & 1 else -scale[0],
                scale[1] if corner & 2 else -scale[1],
                scale[2] if corner & 4 else -scale[2]])
            rotated_point = np.array([
                cosine * local[0] - sine * local[2],
                local[1],
                sine * local[0] + cosine * local[2]])
            points.append(position + rotated_point)
    return points


def csm_slice_corners(camera_offset, near_depth, far_depth, aspect):
    center = np.asarray(CSM_PROJECTION_CENTER, dtype=np.float64)
    position = center + np.asarray(camera_offset, dtype=np.float64)
    target = center + np.asarray(CSM_PROJECTION_TARGET_OFFSET,
                                 dtype=np.float64)
    forward = target - position
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, np.array([0.0, 1.0, 0.0], dtype=np.float64))
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    up /= np.linalg.norm(up)
    half_tangent = math.tan(math.radians(CSM_PROJECTION_FOVY) * 0.5)
    points = []
    for depth in (near_depth, far_depth):
        half_h = depth * half_tangent
        half_w = half_h * aspect
        center_point = position + forward * depth
        for sx in (-1.0, 1.0):
            for sy in (-1.0, 1.0):
                points.append(center_point + right * (half_w * sx)
                              + up * (half_h * sy))
    return points


def csm_point_inside(basis, volume, point, xy=True, depth=True, tol=0.05):
    direction, right, up = basis
    offset = np.asarray(point, dtype=np.float64) - np.asarray(
        volume["target"], dtype=np.float64)
    right_value = float(np.dot(offset, right))
    up_value = float(np.dot(offset, up))
    depth_value = float(np.dot(offset, direction)) + volume["far"] * 0.5
    if xy and (abs(right_value) > volume["size"] + tol
               or abs(up_value) > volume["size"] + tol):
        return False
    if depth and not (volume["near"] - tol <= depth_value
                      <= volume["far"] + tol):
        return False
    return True


def csm_volume_covers(basis, volume, points, xy=True, depth=True, tol=0.05):
    return all(csm_point_inside(basis, volume, point, xy=xy, depth=depth,
                                tol=tol) for point in points)


def csm_expected_volume(basis, lateral_points, depth_points):
    direction, right, up = basis
    rights = [float(np.dot(point, right)) for point in lateral_points]
    ups = [float(np.dot(point, up)) for point in lateral_points]
    depths = [float(np.dot(point, direction)) for point in depth_points]
    min_r, max_r = min(rights), max(rights)
    min_u, max_u = min(ups), max(ups)
    min_d, max_d = min(depths), max(depths)
    mid_r = (min_r + max_r) * 0.5
    mid_u = (min_u + max_u) * 0.5
    mid_d = (min_d + max_d) * 0.5
    half_r = (max_r - min_r) * 0.5
    half_u = (max_u - min_u) * 0.5
    half_d = (max_d - min_d) * 0.5
    max_lateral = max(half_r, half_u)
    lateral_padding = max(0.1, max_lateral * 0.05)
    depth_padding = max(0.1, half_d * 0.05)
    target = right * mid_r + up * mid_u + direction * mid_d
    return {
        "target": tuple(float(value) for value in target),
        "size": float(max_lateral + lateral_padding),
        "near": 0.05,
        "far": float((half_d + depth_padding) * 2.0),
    }


def csm_require_volume(label, actual, expected):
    for key in ("size", "near", "far"):
        tolerance = 0.005 if key == "near" else 0.05
        if abs(actual[key] - expected[key]) > tolerance:
            raise RuntimeError(
                f"{label}: {key}={actual[key]:.6f} expected "
                f"{expected[key]:.6f}")
    for index, axis in enumerate("xyz"):
        if abs(actual["target"][index] - expected["target"][index]) > 0.05:
            raise RuntimeError(
                f"{label}: target.{axis}={actual['target'][index]:.6f} "
                f"expected {expected['target'][index]:.6f}")


def csm_project_relative(camera_offset, point, width, height):
    center = np.asarray(CSM_PROJECTION_CENTER, dtype=np.float64)
    position = center + np.asarray(camera_offset, dtype=np.float64)
    target = center + np.asarray(CSM_PROJECTION_TARGET_OFFSET,
                                 dtype=np.float64)
    world = center + np.asarray(point, dtype=np.float64)
    forward = target - position
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, np.array([0.0, 1.0, 0.0], dtype=np.float64))
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    up /= np.linalg.norm(up)
    relative = world - position
    depth = float(np.dot(relative, forward))
    if depth <= 0.0:
        raise RuntimeError("projected CSM point behind camera")
    focal = 1.0 / math.tan(math.radians(CSM_PROJECTION_FOVY) * 0.5)
    aspect = width / height
    ndc_x = float(np.dot(relative, right)) * focal / aspect / depth
    ndc_y = float(np.dot(relative, up)) * focal / depth
    return ((ndc_x * 0.5 + 0.5) * width,
            (1.0 - (ndc_y * 0.5 + 0.5)) * height)


def csm_patch_mean(image, px, py, radius=6):
    height, width = image.shape[:2]
    ix, iy = int(round(px)), int(round(py))
    if (ix - radius < 0 or iy - radius < 0 or ix + radius >= width
            or iy + radius >= height):
        raise RuntimeError(
            f"CSM shadow patch outside viewport at ({ix},{iy})")
    patch = image[iy - radius:iy + radius + 1,
                  ix - radius:ix + radius + 1]
    return float(patch.mean())


def csm_projection_checks(run, expect_route):
    center = CSM_PROJECTION_CENTER
    basis = csm_light_basis()
    near_depth = csm_view_depth(CSM_PROJECTION_CAMERA_NEAR)
    far_depth = csm_view_depth(CSM_PROJECTION_CAMERA_FAR)
    split0, split1 = CSM_PROJECTION_DISTANCES[0:2]
    if not (0.0 < near_depth < split0 < far_depth < split1):
        raise RuntimeError(
            f"camera travel depths {near_depth:.3f}/{far_depth:.3f} do not "
            f"straddle split0={split0}")
    far_shadow_depth = csm_view_depth(
        CSM_PROJECTION_CAMERA_FAR, CSM_PROJECTION_SHADOW_POINT)
    if not (split0 < far_shadow_depth < split1):
        raise RuntimeError(
            f"far shadow depth {far_shadow_depth:.3f} is not in cascade 1")
    aspect = WIDTH / HEIGHT
    arms = (
        ("single_translated", 1, {}),
        ("single_rotated", 1, {"rotated": CSM_PROJECTION_ROTATION}),
        ("camera_cascade0", 2, {"cascades": 2,
                                "camera_offset":
                                    CSM_PROJECTION_CAMERA_NEAR}),
        ("camera_cascade1", 2, {"cascades": 2,
                                "camera_offset":
                                    CSM_PROJECTION_CAMERA_FAR}),
    )
    captured = {}
    for tag, cascades, options in arms:
        base = {"shadows": True, "cascades": cascades}
        base.update(options)
        env = route_env(expect_route, {"GX_T_SHADOW_BUILD_TRACE": "1"})
        on_image, on_log = capture(run, tag + "_on",
                                   csm_projection_fixture(**base), env)
        off_options = dict(base)
        off_options["shadows"] = False
        off_image, off_log = capture(run, tag + "_off",
                                     csm_projection_fixture(**off_options),
                                     env)
        for name, log in ((tag + "_on", on_log), (tag + "_off", off_log)):
            if re.search(r"GL_DEBUG \[HIGH\]|\[ ERROR", log):
                raise RuntimeError(f"{name}: GL/engine error in renderer log")
        require_current(tag, on_log, sun=1, cascades=cascades,
                        requested=cascades, surface=cascades)
        count = require_shadow(tag, off_image, on_image, minimum=1000)
        volumes = csm_volumes(on_log, tag, cascades)
        rotated = base.get("rotated", 0.0)
        camera_offset = base.get("camera_offset",
                                 CSM_PROJECTION_CAMERA_NEAR)
        model_points = csm_model_points(rotated)
        if cascades == 1:
            expected = csm_expected_volume(basis, model_points, model_points)
            csm_require_volume(f"{tag}/0", volumes[0], expected)
            if not csm_volume_covers(basis, volumes[0], model_points):
                raise RuntimeError(
                    f"{tag}: single volume does not cover scene corners")
        else:
            for cascade in range(cascades):
                slice_near = (CSM_PROJECTION_NEAR if cascade == 0
                              else CSM_PROJECTION_DISTANCES[cascade - 1])
                split = CSM_PROJECTION_DISTANCES[cascade]
                slice_far = split
                if cascade + 1 < cascades and split > 0.0:
                    slice_far = min(
                        split * (1.0 + 0.1 * CSM_PROJECTION_BLEND_SCALE),
                        CSM_PROJECTION_FAR)
                corners = csm_slice_corners(
                    camera_offset, slice_near, slice_far, aspect)
                expected = csm_expected_volume(
                    basis, corners, corners + model_points)
                csm_require_volume(f"{tag}/{cascade}",
                                   volumes[cascade], expected)
                if not csm_volume_covers(
                        basis, volumes[cascade], corners):
                    raise RuntimeError(
                        f"{tag}: cascade {cascade} does not cover slice "
                        "corners")
                if not csm_volume_covers(
                        basis, volumes[cascade], model_points,
                        xy=False, depth=True):
                    raise RuntimeError(
                        f"{tag}: cascade {cascade} depth does not cover "
                        "casters")
        for cascade, volume in volumes.items():
            target = volume["target"]
            if cascades == 1 and math.hypot(
                    target[0] - center[0], target[2] - center[2]) > 1.0:
                raise RuntimeError(
                    f"{tag}: cascade {cascade} target drifted from "
                    f"translated scene ({target})")
            if math.hypot(target[0], target[2]) < 5.0:
                raise RuntimeError(
                    f"{tag}: cascade {cascade} target remained near origin")
        captured[tag] = {
            "count": count,
            "volumes": volumes,
            "on": on_image,
            "off": off_image,
        }
    unrotated = captured["single_translated"]["volumes"][0]
    rotated = captured["single_rotated"]["volumes"][0]
    if not (unrotated["size"] - rotated["size"] > 0.5):
        raise RuntimeError(
            "single_rotated: rotated scene bounds did not change the fitted "
            f"volume (unrotated={unrotated['size']:.3f} "
            f"rotated={rotated['size']:.3f})")
    near = captured["camera_cascade0"]["volumes"]
    far = captured["camera_cascade1"]["volumes"]
    travel = math.dist(near[0]["target"], far[0]["target"])
    if travel < 1.0:
        raise RuntimeError(
            f"camera travel did not move cascade-0 target ({travel:.3f})")
    for tag in ("camera_cascade0", "camera_cascade1"):
        volumes = captured[tag]["volumes"]
        if math.dist(volumes[0]["target"], volumes[1]["target"]) < 0.5:
            raise RuntimeError(f"{tag}: cascades share one target")
    fail_env = route_env(expect_route, {
        "GX_T_SHADOW_BUILD_TRACE": "1",
        "GX_T_SHADOW_FAIL_SUN_LAYER": "1"})
    fail_image, fail_log = capture(
        run, "camera_cascade1_fail",
        csm_projection_fixture(shadows=True, cascades=2,
                               camera_offset=CSM_PROJECTION_CAMERA_FAR),
        fail_env)
    if re.search(r"GL_DEBUG \[HIGH\]|\[ ERROR", fail_log):
        raise RuntimeError("camera_cascade1_fail: GL/engine error")
    require_current("camera_cascade1_fail", fail_log, sun=1, cascades=1,
                    requested=2, surface=1)
    if ("SUN_SHADOW_BUILD: frame=40 accepted=0 admitted=1 requested=2 "
            "fail_layer=1") not in fail_log:
        raise RuntimeError(
            "camera_cascade1_fail: layer-1 failure trace missing")
    far_on = captured["camera_cascade1"]["on"]
    far_off = captured["camera_cascade1"]["off"]
    height, width = far_on.shape[:2]
    px, py = csm_project_relative(
        CSM_PROJECTION_CAMERA_FAR, CSM_PROJECTION_SHADOW_POINT,
        width, height)
    patch_off = csm_patch_mean(far_off, px, py)
    patch_on = csm_patch_mean(far_on, px, py)
    patch_fail = csm_patch_mean(fail_image, px, py)
    if patch_off - patch_on < 15.0:
        raise RuntimeError(
            f"camera_cascade1: projected shadow patch too weak "
            f"(off={patch_off:.2f} on={patch_on:.2f})")
    if abs(patch_off - patch_fail) > 3.0:
        raise RuntimeError(
            f"camera_cascade1_fail: projected shadow patch did not clear "
            f"(off={patch_off:.2f} fail={patch_fail:.2f})")
    fail_shadow = shadow_pixels(far_off, fail_image)
    if fail_shadow > 500:
        raise RuntimeError(
            f"camera_cascade1_fail: layer-1 failure kept {fail_shadow} "
            "shadow pixels")
    summary = {
        "single": captured["single_translated"]["count"],
        "rotated": captured["single_rotated"]["count"],
        "near": captured["camera_cascade0"]["count"],
        "far": captured["camera_cascade1"]["count"],
        "travel": travel,
        "unrotated_size": unrotated["size"],
        "rotated_size": rotated["size"],
        "far_patch_off": patch_off,
        "far_patch_on": patch_on,
        "far_patch_fail": patch_fail,
        "far_shadow_depth": far_shadow_depth,
        "fail_shadow": fail_shadow,
    }
    print(f"SHADOW_CSM_PROJECTION: PASS route={expect_route} "
          f"single={summary['single']}px rotated={summary['rotated']}px "
          f"near={summary['near']}px far={summary['far']}px "
          f"travel={travel:.3f} sizes={unrotated['size']:.3f}/"
          f"{rotated['size']:.3f} far-patch={patch_off - patch_on:.2f} "
          f"fail-patch={patch_fail:.2f} fail-shadow={fail_shadow}px")
    return summary


#[ai: idea=GX-I366] partial-prefix coverage and live Phong cascade/weight witnesses.
def csm_zero_vp_hash():
    hash_value = 2166136261
    for _ in range(16):
        hash_value = (hash_value * 16777619) & 0xffffffff
    return hash_value


def csm_upload_rows(log, label):
    rows = []
    for line in (log or "").splitlines():
        if "CSM_UPLOAD:" not in line:
            continue
        if line.count("CSM_UPLOAD:") != 1:
            raise RuntimeError(f"{label}: duplicate CSM_UPLOAD marker")
        text = line[line.index("CSM_UPLOAD:"):]
        match = CSM_UPLOAD_RE.fullmatch(text)
        if not match:
            raise RuntimeError(f"{label}: malformed CSM_UPLOAD trace")
        values = match.groups()
        try:
            frame = range_trace_int(values[0], "csm frame")
            stage = values[1]
            requested = range_trace_int(values[2], "csm requested")
            admitted = range_trace_int(values[3], "csm admitted")
            partial = range_trace_int(values[4], "csm partial")
            valid_far = range_trace_float(values[5], "csm valid_far")
            splits = [range_trace_float(values[6 + i], "csm split")
                      for i in range(3)]
            vp_m0 = []
            vp_hash = []
            for index in range(4):
                vp_m0.append(range_trace_float(
                    values[9 + index * 2], "csm vp m0"))
                hash_text = values[10 + index * 2]
                try:
                    vp_hash.append(int(hash_text, 16))
                except ValueError:
                    raise RuntimeError(
                        f"{label}: malformed CSM_UPLOAD vp hash")
        except (IndexError, ValueError):
            raise RuntimeError(f"{label}: malformed CSM_UPLOAD field")
        if not range_finite(valid_far, *splits, *vp_m0):
            raise RuntimeError(f"{label}: nonfinite CSM_UPLOAD value")
        if (requested < 0 or requested > 4 or admitted < 0
                or admitted > 4):
            raise RuntimeError(f"{label}: bad CSM_UPLOAD cascade count")
        if partial not in (0, 1) or partial != int(requested > admitted):
            raise RuntimeError(f"{label}: bad CSM_UPLOAD partial flag")
        if stage not in ("setvalues", "post-shadow"):
            raise RuntimeError(f"{label}: bad CSM_UPLOAD stage")
        rows.append({
            "frame": frame,
            "stage": stage,
            "requested": requested,
            "admitted": admitted,
            "partial": partial,
            "valid_far": valid_far,
            "splits": splits,
            "vp_m0": vp_m0,
            "vp_hash": vp_hash,
        })
    return rows


def csm_expected_upload_splits(admitted, requested, splits):
    valid_far = splits[admitted - 1] if (
        requested > admitted and admitted > 0) else 1.0e30
    return tuple(
        valid_far if (requested > admitted and admitted > 0
                      and i >= admitted - 1) else splits[i]
        for i in range(3))


def csm_prefix_trace(log, label, requested, admitted, splits,
                     expected_valid_far=None, base=None):
    rows = csm_upload_rows(log, label)
    frame_rows = [row for row in rows
                  if row["frame"] == FRAME
                  and row["stage"] == "post-shadow"]
    if not frame_rows:
        raise RuntimeError(f"{label}: missing post-shadow CSM_UPLOAD")
    expected_partial = int(requested > admitted)
    expected_splits = csm_expected_upload_splits(admitted, requested,
                                                  splits)
    zero_hash = csm_zero_vp_hash()
    for row in frame_rows:
        if (row["requested"] != requested
                or row["admitted"] != admitted
                or row["partial"] != expected_partial):
            raise RuntimeError(
                f"{label}: CSM_UPLOAD counts requested={row['requested']} "
                f"admitted={row['admitted']} partial={row['partial']}")
        if expected_valid_far is None:
            if row["valid_far"] < 1.0e9:
                raise RuntimeError(
                    f"{label}: complete CSM_UPLOAD valid_far="
                    f"{row['valid_far']}")
        elif abs(row["valid_far"] - expected_valid_far) > 1.0e-3:
            raise RuntimeError(
                f"{label}: CSM_UPLOAD valid_far={row['valid_far']} "
                f"expected {expected_valid_far}")
        for index, expected in enumerate(expected_splits):
            if abs(row["splits"][index] - expected) > 1.0e-4:
                raise RuntimeError(
                    f"{label}: CSM_UPLOAD split{index}="
                    f"{row['splits'][index]} expected {expected}")
        for index in range(4):
            if index < admitted:
                if base is None:
                    if (abs(row["vp_m0"][index]) <= 1.0e-6
                            or row["vp_hash"][index] == zero_hash):
                        raise RuntimeError(
                            f"{label}: CSM_UPLOAD admitted vp{index} "
                            "is zero")
                elif (abs(row["vp_m0"][index]
                          - base["vp_m0"][index]) > 1.0e-5
                      or row["vp_hash"][index]
                      != base["vp_hash"][index]):
                    raise RuntimeError(
                        f"{label}: CSM_UPLOAD vp{index} does not match "
                        "full cascade VP")
            elif (abs(row["vp_m0"][index]) > 1.0e-6
                  or row["vp_hash"][index] != zero_hash):
                raise RuntimeError(
                    f"{label}: CSM_UPLOAD unadmitted vp{index} not zero")
    return frame_rows[0]


def csm_prefix_splits(fail_layer):
    depth = csm_view_depth(CSM_PROJECTION_CAMERA_FAR,
                           CSM_PROJECTION_SHADOW_POINT)
    edge = round(depth / 1.05, 3)
    if not (0.0 < edge < depth < edge * 1.1):
        raise RuntimeError(
            f"csm prefix boundary {edge} does not bracket depth {depth}")
    if fail_layer == 1:
        return (edge, edge + 0.5, edge + 1.0, 20.0)
    if fail_layer == 2:
        return (2.0, edge, edge + 0.5, 20.0)
    if fail_layer == 3:
        return (2.0, 4.0, edge, 20.0)
    raise RuntimeError(f"bad csm prefix fail layer {fail_layer}")


def csm_prefix_fixture(shadows, splits=CSM_PREFIX_SPLITS):
    document = csm_projection_fixture(
        shadows=shadows, cascades=4,
        camera_offset=CSM_PROJECTION_CAMERA_FAR)
    near = json.loads(json.dumps(document["models"][1]))
    near["params"]["pos"] = [
        CSM_PROJECTION_CENTER[0] + CSM_PREFIX_NEAR_CASTER_LOCAL[0],
        CSM_PROJECTION_CENTER[1] + CSM_PROJECTION_CASTER_SCALE,
        CSM_PROJECTION_CENTER[2] + CSM_PREFIX_NEAR_CASTER_LOCAL[1],
    ]
    document["models"].append(near)
    for index, value in enumerate(splits):
        document["csm"][f"distance{index}"] = value
    return document


def csm_prefix_checks(run, expect_route):
    env = route_env(expect_route, {
        "GX_T_SHADOW_UNIFORM_TRACE": "1",
        "GX_T_SHADOW_BUILD_TRACE": "1"})
    off_image, off_log = capture(run, "csm_prefix_off",
                                 csm_prefix_fixture(False), env)
    if re.search(r"GL_DEBUG \[HIGH\]|\[ ERROR", off_log):
        raise RuntimeError("csm_prefix_off: GL/engine error")
    px, py = csm_project_relative(
        CSM_PROJECTION_CAMERA_FAR, CSM_PROJECTION_SHADOW_POINT,
        off_image.shape[1], off_image.shape[0])
    npx, npy = csm_project_relative(
        CSM_PROJECTION_CAMERA_FAR, CSM_PREFIX_NEAR_SHADOW_POINT,
        off_image.shape[1], off_image.shape[0])
    patch_off = csm_patch_mean(off_image, px, py)
    near_off = csm_patch_mean(off_image, npx, npy)
    fail_counts = {}
    fail_patches = {}
    full_counts = {}
    full_patches = {}
    fail_near = {}
    full_near = {}
    for fail_layer in (1, 2, 3):
        splits = csm_prefix_splits(fail_layer)
        full_label = f"csm_prefix_full{fail_layer}"
        full_image, full_log = capture(
            run, full_label, csm_prefix_fixture(True, splits), env)
        if re.search(r"GL_DEBUG \[HIGH\]|\[ ERROR", full_log):
            raise RuntimeError(f"{full_label}: GL/engine error")
        require_current(full_label, full_log, sun=1, cascades=4,
                        requested=4, surface=4)
        full_row = csm_prefix_trace(
            full_log, full_label, 4, 4, list(splits[:3]),
            expected_valid_far=None, base=None)
        patch_full = csm_patch_mean(full_image, px, py)
        if patch_off - patch_full < 15.0:
            raise RuntimeError(
                f"{full_label}: projected shadow patch too weak "
                f"(off={patch_off:.2f} full={patch_full:.2f})")
        patch_near_full = csm_patch_mean(full_image, npx, npy)
        if near_off - patch_near_full < 15.0:
            raise RuntimeError(
                f"{full_label}: in-coverage shadow control too weak "
                f"(off={near_off:.2f} full={patch_near_full:.2f})")
        full_counts[fail_layer] = require_shadow(
            full_label, off_image, full_image)
        full_patches[fail_layer] = patch_off - patch_full
        full_near[fail_layer] = near_off - patch_near_full
        label = f"csm_prefix_fail{fail_layer}"
        fail_image, fail_log = capture(
            run, label, csm_prefix_fixture(True, splits),
            {**env, "GX_T_SHADOW_FAIL_SUN_LAYER": str(fail_layer)})
        if re.search(r"GL_DEBUG \[HIGH\]|\[ ERROR", fail_log):
            raise RuntimeError(f"{label}: GL/engine error")
        require_current(label, fail_log, sun=1, cascades=fail_layer,
                        requested=4, surface=fail_layer)
        if (f"SUN_SHADOW_BUILD: frame={FRAME} accepted=0 "
                f"admitted={fail_layer} requested=4 "
                f"fail_layer={fail_layer}") not in fail_log:
            raise RuntimeError(f"{label}: failure trace missing")
        csm_prefix_trace(
            fail_log, label, 4, fail_layer, list(splits[:3]),
            expected_valid_far=splits[fail_layer - 1],
            base=full_row)
        patch_fail = csm_patch_mean(fail_image, px, py)
        if abs(patch_off - patch_fail) > 3.0:
            raise RuntimeError(
                f"{label}: projected shadow patch did not clear "
                f"(off={patch_off:.2f} fail={patch_fail:.2f})")
        patch_near_fail = csm_patch_mean(fail_image, npx, npy)
        if near_off - patch_near_fail < 15.0:
            raise RuntimeError(
                f"{label}: in-coverage shadow control was lost "
                f"(off={near_off:.2f} fail={patch_near_fail:.2f})")
        fail_counts[fail_layer] = shadow_pixels(off_image, fail_image)
        fail_patches[fail_layer] = patch_fail
        fail_near[fail_layer] = near_off - patch_near_fail
    print(f"SHADOW_CSM_PREFIX: PASS route={expect_route} "
          f"full={full_counts[1]}/{full_counts[2]}/{full_counts[3]} "
          f"patch={full_patches[1]:.2f}/{full_patches[2]:.2f}/"
          f"{full_patches[3]:.2f} "
          f"near={full_near[1]:.2f}/{full_near[2]:.2f}/"
          f"{full_near[3]:.2f} "
          f"fails={fail_counts[1]}/{fail_counts[2]}/{fail_counts[3]} "
          f"fail-patch={fail_patches[1]:.2f}/"
          f"{fail_patches[2]:.2f}/{fail_patches[3]:.2f} "
          f"fail-near={fail_near[1]:.2f}/{fail_near[2]:.2f}/"
          f"{fail_near[3]:.2f}")
    return {
        "full_counts": full_counts,
        "full_patches": full_patches,
        "full_near": full_near,
        "fail_counts": fail_counts,
        "fail_near": fail_near,
    }


def phong_csm_fixture(shadows, cascades, splits, *, diffuse_bias=0.85,
                      spec_bias=1.0, diffuse_on=True, specular_on=True,
                      metalness=1.0, shininess=2.0, brightness=2.0):
    document = fixture(False, shadows, cascades)
    for index, value in enumerate(splits):
        document["csm"][f"distance{index}"] = value
    document["state"].update({
        "shaderQuality": 0,
        "qualityPreset": 0,
        "shadowDiffuseBias": diffuse_bias,
        "shadowSpecularBias": spec_bias,
        "ENABLE_LIGHTING_AMBIENT": False,
        "ENABLE_LIGHTING_DIFFUSE": diffuse_on,
        "ENABLE_LIGHTING_SPECULAR": specular_on,
    })
    for entry in document["models"]:
        entry["params"].update({
            "usePBR": False,
            "lightingModel": 3,
            "metalness": metalness,
            "shininess": shininess,
        })
    document["sun"].update({
        "color": [255, 255, 255, 255],
        "brightness": brightness,
        "diffuseFactor": 1.0,
        "specularFactor": 1.0,
        "diffuseTint": [255, 255, 255, 255],
        "specularTint": [255, 255, 255, 255],
        "castShadows": True,
    })
    return document


def phong_csm_checks(run, expect_route):
    env = route_env(expect_route, {})
    bands = {}
    for layer, splits in enumerate(CSM_BAND_SPLITS):
        off_image, off_log = capture(
            run, f"phong_band{layer}_off",
            phong_csm_fixture(False, 4, splits), env)
        on_image, on_log = capture(
            run, f"phong_band{layer}_on",
            phong_csm_fixture(True, 4, splits), env)
        for label, log in ((f"phong_band{layer}_off", off_log),
                           (f"phong_band{layer}_on", on_log)):
            if re.search(r"GL_DEBUG \[HIGH\]|\[ ERROR", log):
                raise RuntimeError(f"{label}: GL/engine error")
        require_current(f"phong band {layer}", on_log, sun=1, cascades=4,
                        requested=4, surface=4)
        bands[layer] = require_shadow(
            f"phong band {layer}", off_image, on_image)
    splits = CSM_BAND_SPLITS[0]
    diffuse_off, _ = capture(
        run, "phong_diffuse_off",
        phong_csm_fixture(False, 2, splits, diffuse_on=True,
                          specular_on=False), env)
    diffuse_low, diffuse_low_log = capture(
        run, "phong_diffuse_low",
        phong_csm_fixture(True, 2, splits, diffuse_bias=0.25,
                          diffuse_on=True, specular_on=False), env)
    diffuse_high, diffuse_high_log = capture(
        run, "phong_diffuse_high",
        phong_csm_fixture(True, 2, splits, diffuse_bias=0.75,
                          diffuse_on=True, specular_on=False), env)
    for label, log in (("phong_diffuse_low", diffuse_low_log),
                       ("phong_diffuse_high", diffuse_high_log)):
        if re.search(r"GL_DEBUG \[HIGH\]|\[ ERROR", log):
            raise RuntimeError(f"{label}: GL/engine error")
    require_current("phong diffuse weights", diffuse_high_log, sun=1,
                    cascades=2, requested=2, surface=2)
    off_lum = diffuse_off.astype(np.float64).mean(axis=2)
    low_lum = diffuse_low.astype(np.float64).mean(axis=2)
    high_lum = diffuse_high.astype(np.float64).mean(axis=2)
    shadow_mask = ((off_lum - high_lum) > SHADOW_DELTA) & roi(diffuse_off)
    if int(shadow_mask.sum()) < 1000:
        raise RuntimeError(
            f"phong diffuse weights: shadow mask too small "
            f"({int(shadow_mask.sum())})")
    diffuse_delta = low_lum - high_lum
    diffuse_mean = float(diffuse_delta[shadow_mask].mean())
    diffuse_max = float(diffuse_delta[shadow_mask].max())
    if diffuse_mean < 20.0 or diffuse_max < 30.0:
        raise RuntimeError(
            f"phong diffuse weights: authored bias had no shadow response "
            f"(mean={diffuse_mean:.2f} max={diffuse_max:.2f})")
    outside = roi(diffuse_off) & ~shadow_mask
    if float(np.abs(diffuse_delta[outside]).mean()) > 5.0:
        raise RuntimeError("phong diffuse weights: changed lit surface")
    spec_low, spec_low_log = capture(
        run, "phong_specular_low",
        phong_csm_fixture(True, 2, splits, spec_bias=0.0,
                          diffuse_on=False, specular_on=True,
                          brightness=4.0), env)
    spec_high, spec_high_log = capture(
        run, "phong_specular_high",
        phong_csm_fixture(True, 2, splits, spec_bias=1.0,
                          diffuse_on=False, specular_on=True,
                          brightness=4.0), env)
    for label, log in (("phong_specular_low", spec_low_log),
                       ("phong_specular_high", spec_high_log)):
        if re.search(r"GL_DEBUG \[HIGH\]|\[ ERROR", log):
            raise RuntimeError(f"{label}: GL/engine error")
    require_current("phong specular weights", spec_high_log, sun=1,
                    cascades=2, requested=2, surface=2)
    spec_delta = (spec_low.astype(np.float64).mean(axis=2)
                  - spec_high.astype(np.float64).mean(axis=2))
    if not np.isfinite(spec_delta).all():
        raise RuntimeError("phong specular weights: nonfinite delta")
    spec_mask = shadow_mask
    spec_count = int(spec_mask.sum())
    if spec_count < 1000:
        raise RuntimeError(
            f"phong specular weights: independent shadow mask too small "
            f"({spec_count} px)")
    spec_mean = float(spec_delta[spec_mask].mean())
    spec_max = float(spec_delta[spec_mask].max())
    if spec_mean < 15.0 or spec_max < 25.0:
        raise RuntimeError(
            f"phong specular weights: response too weak "
            f"(mean={spec_mean:.2f} max={spec_max:.2f})")
    spec_outside = roi(spec_low) & ~spec_mask
    if int(spec_outside.sum()) < 1000:
        raise RuntimeError("phong specular weights: no lit control region")
    if float(np.abs(spec_delta[spec_outside]).mean()) > 2.0:
        raise RuntimeError("phong specular weights: changed lit surface")
    print(f"SHADOW_CSM_PHONG: PASS route={expect_route} "
          f"bands={bands[0]}/{bands[1]}/{bands[2]}/{bands[3]} "
          f"diffuse={diffuse_mean:.2f} specular={spec_mean:.2f} "
          f"spec-px={spec_count}")
    return {
        "bands": bands,
        "diffuse_mean": diffuse_mean,
        "specular_mean": spec_mean,
        "specular_px": spec_count,
    }


def checks(out, binary, expect_route="uniform"):
    global BIN
    BIN = binary
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    sun_on, sun_on_log = capture(run, "sun_single_on",
                                 fixture(False, True, 1))
    sun_off, _ = capture(run, "sun_off", fixture(False, False, 1))
    sun_count = require_shadow("single-map sun", sun_off, sun_on)
    require_current("single-map sun", sun_on_log, sun=1, cascades=1,
                    requested=1)

    sun_skip, sun_skip_log = capture(
        run, "sun_skip", fixture(False, True, 1),
        {"GX_T_SHADOW_SKIP_SUN": str(SKIP_FROM)})
    require_current("sun skip", sun_skip_log, sun=0, cascades=0,
                    requested=1)
    require_match("sun skip fallback", sun_skip, sun_off)

    sun_zero_vao, sun_zero_vao_log = capture(
        run, "sun_zero_vao", fixture(False, True, 1),
        {"GX_T_MODEL_ZERO_VAO_FRAME": "20:41"})
    require_current("sun zero vao", sun_zero_vao_log, sun=0, cascades=0,
                    requested=1)
    require_match("sun zero vao fallback", sun_zero_vao, sun_off)
    if "SUN_SHADOW_BUILD:" not in sun_zero_vao_log:
        raise RuntimeError("sun zero vao: no producer trace")
    sun_zero_vao_recover, sun_zero_vao_recover_log = capture(
        run, "sun_zero_vao_recover", fixture(False, True, 1),
        {"GX_T_MODEL_ZERO_VAO_FRAME": "20:30"})
    require_current("sun zero vao recover", sun_zero_vao_recover_log,
                    sun=1, cascades=1, requested=1)
    require_match("sun zero vao recover", sun_zero_vao_recover, sun_on)

    csm_on, csm_on_log = capture(run, "sun_csm_on",
                                 fixture(False, True, 4))
    require_current("csm four", csm_on_log, sun=1, cascades=4,
                    requested=4)
    require_shadow("csm four", sun_off, csm_on)

    csm_missing, csm_missing_log = capture(
        run, "sun_csm_missing", fixture(False, True, 4),
        {"GX_T_CSM_STORAGE": "0"})
    require_current("csm missing storage", csm_missing_log, sun=1,
                    cascades=1, requested=4)
    require_match("csm single-map fallback", csm_missing, sun_on)

    #ai: GX-I215 — PBR/CSM receivers must render and sample far layers. The
    #    old color-only target guard skipped every depth-only cascade >= 1.
    far_off, _ = capture(
        run, "sun_far_off",
        pbr_fixture(False, 2, (2.0, 30.0, 60.0, 100.0)))
    far_on, far_on_log = capture(
        run, "sun_far_on",
        pbr_fixture(True, 2, (2.0, 30.0, 60.0, 100.0)))
    require_current("csm far two", far_on_log, sun=1, cascades=2,
                    requested=2)
    far_count = require_shadow("csm far two", far_off, far_on)
    layer_counts = {}
    for layer, splits in (
        (1, (2.0, 30.0, 60.0, 100.0)),
        (2, (2.0, 3.0, 30.0, 100.0)),
        (3, (2.0, 3.0, 4.0, 100.0)),
    ):
        image, log = capture(
            run, f"sun_far_layer{layer}", pbr_fixture(True, 4, splits))
        require_current(f"csm layer {layer}", log, sun=1, cascades=4,
                        requested=4)
        layer_counts[layer] = require_shadow(
            f"csm layer {layer}", far_off, image)
    dump_dir = run / "csm_depth_dump"
    dump_dir.mkdir()
    dump_image, dump_log = capture(
        run, "sun_far_dump", pbr_fixture(True, 4, (10.0, 12.0, 16.0, 100.0)),
        {"GX_T_CSM_DEPTH_DUMP": str(dump_dir),
         "GX_T_CSM_DEPTH_DUMP_FRAME": str(FRAME)})
    require_current("csm depth dump", dump_log, sun=1, cascades=4,
                    requested=4)
    require_shadow("csm depth dump", far_off, dump_image)
    if "CSM_DEPTH_DUMP: frame=40 layer=1" not in dump_log:
        raise RuntimeError("CSM depth dump did not execute")
    require_csm_dump(dump_dir, FRAME, 4)

    point_on, point_on_log = capture(run, "point_on",
                                     fixture(True, True))
    point_off, _ = capture(run, "point_off", fixture(True, False))
    point_count = require_shadow("point", point_off, point_on)
    require_current("point", point_on_log, point=1)

    point_skip, point_skip_log = capture(
        run, "point_skip", fixture(True, True),
        {"GX_T_SHADOW_SKIP_POINT": str(SKIP_FROM)})
    require_current("point skip", point_skip_log, point=0)
    require_match("point skip fallback", point_skip, point_off)

    point_cap256, point_cap256_log = capture(
        run, "point_cap256", fixture(True, True),
        {"GX_T_POINT_SHADOW_MAX_LAYERS": "256"})
    if ("POINT_SHADOW_LIMIT: max_layers=256 admitted_lights=42 "
            "engine_lights=64") not in point_cap256_log:
        raise RuntimeError("point cap256: limit admission trace missing")
    if ("point shadow array created: 512x512 layers=252") not in point_cap256_log:
        raise RuntimeError("point cap256: array was not clamped to 42 lights")
    require_current("point cap256", point_cap256_log, point=1)
    require_shadow("point cap256", point_off, point_cap256)

    point_cap6, point_cap6_log = capture(
        run, "point_cap6", fixture(True, True),
        {"GX_T_POINT_SHADOW_MAX_LAYERS": "6"})
    if ("POINT_SHADOW_LIMIT: max_layers=6 admitted_lights=1 "
            "engine_lights=64") not in point_cap6_log:
        raise RuntimeError("point cap6: limit admission trace missing")
    if ("point shadow array created: 512x512 layers=6 tex=") not in point_cap6_log:
        raise RuntimeError("point cap6: six layers did not admit one light")
    require_current("point cap6", point_cap6_log, point=1)
    require_shadow("point cap6", point_off, point_cap6)

    point_cap5, point_cap5_log = capture(
        run, "point_cap5", fixture(True, True),
        {"GX_T_POINT_SHADOW_MAX_LAYERS": "5"})
    if ("POINT_SHADOW_LIMIT: max_layers=5 admitted_lights=0 "
            "engine_lights=64") not in point_cap5_log:
        raise RuntimeError("point cap5: unsupported limit trace missing")
    if "point shadow array created:" in point_cap5_log:
        raise RuntimeError("point cap5: allocated without a complete light")
    require_current("point cap5", point_cap5_log, point=0)
    require_match("point cap5 fallback", point_cap5, point_off)

    point_retry, point_retry_log = capture(
        run, "point_retry", fixture(True, True),
        {"GX_T_POINT_SHADOW_MAX_LAYERS": "256",
         "GX_T_POINT_SHADOW_PLACEHOLDER_FIRST": "1",
         "GX_T_POINT_SHADOW_STORAGE_FAIL_ONCE": "1",
         "GX_T_POINT_SHADOW_FBO_FAIL_ONCE": "1"})
    storage_fail = ("POINT_SHADOW: candidate rejected reason=storage "
                    "layers=252 size=512 keeping=placeholder")
    fbo_fail = ("POINT_SHADOW: candidate rejected reason=fbo "
                "layers=252 size=512 keeping=placeholder")
    for marker in ("point shadow placeholder created: 8x8 layers=1",
                   storage_fail, fbo_fail,
                   "point shadow array created: 512x512 layers=252"):
        if marker not in point_retry_log:
            raise RuntimeError(f"point retry: missing marker {marker!r}")
    if not (point_retry_log.index("point shadow placeholder created:")
            < point_retry_log.index(storage_fail)
            < point_retry_log.index(fbo_fail)
            < point_retry_log.index(
                "point shadow array created: 512x512 layers=252")):
        raise RuntimeError("point retry: candidate order did not preserve placeholder")
    require_current("point retry", point_retry_log, point=1)
    require_shadow("point retry", point_off, point_retry)

    #ai: P1-4 — reject the far cascade and publish only the accepted prefix;
    #    the surface shader and fog copies must both see the same prefix.
    fog = {"GX_T_FOG": "1", "GX_T_SHADOW_BUILD_TRACE": "1"}
    sun_off_fog, _ = capture(run, "sun_off_fog",
                             with_volume_fog(fixture(False, False, 4)), fog)
    sun_fail_far, sun_fail_far_log = capture(
        run, "sun_fail_far", with_volume_fog(fixture(False, True, 4)),
        {**fog, "GX_T_SHADOW_FAIL_SUN_LAYER": "2"})
    require_current("sun fail far", sun_fail_far_log, sun=1, cascades=2,
                    surface=2, requested=4)
    require_fog("sun fail far", sun_fail_far_log, csm=2, source=2,
                valid_far_max=100.0)
    require_shadow("sun fail far prefix", sun_off_fog, sun_fail_far)

    sun_fail_first, sun_fail_first_log = capture(
        run, "sun_fail_first", with_volume_fog(fixture(False, True, 4)),
        {**fog, "GX_T_SHADOW_FAIL_SUN_LAYER": "0"})
    require_current("sun fail first", sun_fail_first_log, sun=0, cascades=0,
                    surface=0, requested=4)
    require_fog("sun fail first", sun_fail_first_log, csm=0, source=0)
    require_match("sun fail first fallback", sun_fail_first, sun_off_fog)
    if "SUN_SHADOW_BUILD:" not in sun_fail_far_log:
        raise RuntimeError("sun fail far: no producer trace")
    if "accepted=0 admitted=2" not in sun_fail_far_log:
        raise RuntimeError("sun fail far: producer did not publish prefix 2")
    if "accepted=0 admitted=0" not in sun_fail_first_log:
        raise RuntimeError("sun fail first: producer published a failed map")

    #ai: P1-4 — one failed face invalidates its slot while the neighboring
    #    valid slot stays admitted (positive control).
    pair_on, pair_on_log = capture(
        run, "point_pair_on", with_volume_fog(point_pair_fixture()), fog)
    require_current("point pair", pair_on_log, point=2, slots=3)
    require_fog("point pair", pair_on_log, tiles=2)
    pair_fail, pair_fail_log = capture(
        run, "point_pair_fail", with_volume_fog(point_pair_fixture()),
        {**fog, "GX_T_SHADOW_FAIL_POINT_SLOT": "0",
         "GX_T_SHADOW_FAIL_POINT_FACE": "3"})
    require_current("point pair fail", pair_fail_log, point=1, slots=2)
    require_fog("point pair fail", pair_fail_log, tiles=1)
    if "POINT_SHADOW_BUILD:" not in pair_fail_log:
        raise RuntimeError("point pair fail: no producer trace")
    if "slot=0" not in pair_fail_log or "accepted=0" not in pair_fail_log:
        raise RuntimeError("point pair fail: failed slot was published")

    #ai: GX-I215 F05 — checked attachments leave old complete layers bound;
    #   the producer must reject the affected slot/prefix and recover exactly.
    sun_on_fog, sun_on_fog_log = capture(
        run, "sun_on_fog", with_volume_fog(fixture(False, True, 4)), fog)
    require_current("sun on fog", sun_on_fog_log, sun=1, cascades=4,
                    surface=4, requested=4)
    require_fog("sun on fog", sun_on_fog_log, csm=4, source=4)
    sun_bad_attach, sun_bad_attach_log = capture(
        run, "sun_bad_attach", with_volume_fog(fixture(False, True, 4)),
        {**fog, "GX_T_SHADOW_BAD_SUN_ATTACH": "2:20:41"})
    require_current("sun bad attach", sun_bad_attach_log, sun=1,
                    cascades=2, surface=2, requested=4)
    require_fog("sun bad attach", sun_bad_attach_log, csm=2, source=2,
                valid_far_max=100.0)
    require_match("sun bad attach prefix", sun_bad_attach, sun_fail_far)
    if "accepted=0 admitted=2" not in sun_bad_attach_log:
        raise RuntimeError("sun bad attach: producer published rejected layer")
    sun_bad_attach_recover, sun_bad_attach_recover_log = capture(
        run, "sun_bad_attach_recover", with_volume_fog(fixture(False, True, 4)),
        {**fog, "GX_T_SHADOW_BAD_SUN_ATTACH": "2:20:30"})
    require_current("sun bad attach recovery", sun_bad_attach_recover_log,
                    sun=1, cascades=4, surface=4, requested=4)
    require_fog("sun bad attach recovery", sun_bad_attach_recover_log,
                csm=4, source=4)
    require_match("sun bad attach recovery", sun_bad_attach_recover,
                  sun_on_fog)

    sun_raw_reject, sun_raw_reject_log = capture(
        run, "sun_raw_reject", fixture(False, True, 1),
        {"GX_T_SHADOW_REJECT_SUN_RAW": "0:20:41"})
    require_current("sun raw reject", sun_raw_reject_log, sun=0,
                    cascades=0, requested=1)
    require_match("sun raw reject fallback", sun_raw_reject, sun_off)
    sun_raw_recover, sun_raw_recover_log = capture(
        run, "sun_raw_recover", fixture(False, True, 1),
        {"GX_T_SHADOW_REJECT_SUN_RAW": "0:20:30"})
    require_current("sun raw recovery", sun_raw_recover_log, sun=1,
                    cascades=1, requested=1)
    require_match("sun raw recovery", sun_raw_recover, sun_on)

    point_bad_attach, point_bad_attach_log = capture(
        run, "point_bad_attach", with_volume_fog(point_pair_fixture()),
        {**fog, "GX_T_SHADOW_BAD_POINT_ATTACH": "3:20:41"})
    require_current("point bad attach", point_bad_attach_log, point=1,
                    slots=2)
    require_fog("point bad attach", point_bad_attach_log, tiles=1)
    if ("POINT_SHADOW_BUILD:" not in point_bad_attach_log
            or "slot=0" not in point_bad_attach_log
            or "accepted=0" not in point_bad_attach_log):
        raise RuntimeError("point bad attach: failed slot was published")
    require_match("point bad attach prefix", point_bad_attach, pair_fail)
    point_bad_attach_recover, point_bad_attach_recover_log = capture(
        run, "point_bad_attach_recover",
        with_volume_fog(point_pair_fixture()),
        {**fog, "GX_T_SHADOW_BAD_POINT_ATTACH": "3:20:30"})
    require_current("point bad attach recovery",
                    point_bad_attach_recover_log, point=2, slots=3)
    require_fog("point bad attach recovery",
                point_bad_attach_recover_log, tiles=2)
    require_match("point bad attach recovery", point_bad_attach_recover,
                  pair_on)

    cutout_pair_on, cutout_pair_on_log = capture(
        run, "point_cutout_on", with_volume_fog(cutout_point_pair_fixture()),
        fog)
    require_current("point cutout on", cutout_pair_on_log, point=2, slots=3)
    point_raw, point_raw_log = capture(
        run, "point_cutout_raw_reject",
        with_volume_fog(cutout_point_pair_fixture()),
        {**fog, "GX_T_SHADOW_REJECT_POINT_RAW": "3:20:41"})
    require_current("point cutout raw reject", point_raw_log, point=1,
                    slots=2)
    require_fog("point cutout raw reject", point_raw_log, tiles=1)
    if ("POINT_SHADOW_BUILD:" not in point_raw_log
            or "slot=0" not in point_raw_log
            or "accepted=0" not in point_raw_log):
        raise RuntimeError("point cutout raw reject: failed slot was published")
    require_match("point cutout raw reject prefix", point_raw, pair_fail)
    point_raw_recover, point_raw_recover_log = capture(
        run, "point_cutout_raw_recover",
        with_volume_fog(cutout_point_pair_fixture()),
        {**fog, "GX_T_SHADOW_REJECT_POINT_RAW": "3:20:30"})
    require_current("point cutout raw recovery", point_raw_recover_log,
                    point=2, slots=3)
    require_match("point cutout raw recovery", point_raw_recover,
                  cutout_pair_on)

    layered_env = {"GX_GL43_CONTEXT": "1", "GX_LAYERED_SHADOWS": "1"}
    layered_on, layered_on_log = capture(
        run, "point_layered_on",
        with_volume_fog(layered_point_pair_fixture()),
        {**fog, **layered_env})
    if "LAYERED_SHADOWS: active" not in layered_on_log:
        raise RuntimeError("layered point shadows did not activate")
    require_current("point layered on", layered_on_log, point=2, slots=3)
    require_fog("point layered on", layered_on_log, tiles=2)
    layered_raw, layered_raw_log = capture(
        run, "point_layered_raw_reject",
        with_volume_fog(layered_point_pair_fixture()),
        {**fog, **layered_env, "GX_T_SHADOW_REJECT_LAYERED_RAW": "0:20:41"})
    require_current("point layered raw reject", layered_raw_log, point=1,
                    slots=2)
    require_fog("point layered raw reject", layered_raw_log, tiles=1)
    if ("POINT_SHADOW_BUILD:" not in layered_raw_log
            or "layered=1 accepted=0" not in layered_raw_log):
        raise RuntimeError("layered raw reject: failed slot was published")
    require_match("layered raw reject prefix", layered_raw, pair_fail)
    layered_attach, layered_attach_log = capture(
        run, "point_layered_bad_attach",
        with_volume_fog(layered_point_pair_fixture()),
        {**fog, **layered_env,
         "GX_T_SHADOW_BAD_LAYERED_ATTACH": "0:20:41"})
    require_current("point layered bad attach", layered_attach_log, point=1,
                    slots=2)
    require_match("layered bad attach prefix", layered_attach, layered_raw)
    layered_recover, layered_recover_log = capture(
        run, "point_layered_recover",
        with_volume_fog(layered_point_pair_fixture()),
        {**fog, **layered_env, "GX_T_SHADOW_REJECT_LAYERED_RAW": "0:20:30"})
    require_current("point layered recovery", layered_recover_log, point=2,
                    slots=3)
    require_match("point layered recovery", layered_recover, layered_on)

    range_route, range_summary = range_checks(run, expect_route)
    cookie_route, cookie_metrics = cookie_checks(run, expect_route)
    csm_projection_checks(run, expect_route)
    csm_prefix_checks(run, expect_route)
    phong_csm_checks(run, expect_route)
    print(f"SHADOW_RANGE_FAR: PASS route={range_route} "
          f"pbr-off={range_summary['pbr']['off']['blocked']} "
          f"pbr-free={range_summary['pbr']['off']['free']} "
          f"phong-off={range_summary['phong']['off']['blocked']} "
          f"phong-free={range_summary['phong']['off']['free']} "
          f"pbr-range={range_summary['pbr']['arms']['range']['blocked']} "
          f"pbr-far={range_summary['pbr']['arms']['far']['blocked']} "
          f"phong-range={range_summary['phong']['arms']['range']['blocked']} "
          f"phong-far={range_summary['phong']['arms']['far']['blocked']}")

    print("SHADOW_ADMISSION_CHECK: PASS "
          f"sun shadow={sun_count} px skip={delta(sun_skip, sun_off)[0]:.3f} "
          f"csm-missing={delta(csm_missing, sun_on)[0]:.3f} "
          f"csm-far={far_count} px "
          f"csm-layers={layer_counts[1]}/{layer_counts[2]}/{layer_counts[3]} "
          f"point shadow={point_count} px "
          f"skip={delta(point_skip, point_off)[0]:.3f} "
          f"prefix={delta(sun_fail_far, sun_off_fog)[0]:.3f} "
          f"fail-first={delta(sun_fail_first, sun_off_fog)[0]:.3f} "
          f"range-route={range_route} cookie-route={cookie_route} "
          f"cookie-dark={cookie_metrics['dark_attenuation']:.2f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--expect-route", choices=("uniform", "compute"),
                        default="uniform",
                        help="required upload route for range/cookie witness")
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"SHADOW_ADMISSION_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve(),
                   args.expect_route)
    except (OSError, RuntimeError) as error:
        print(f"SHADOW_ADMISSION_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
