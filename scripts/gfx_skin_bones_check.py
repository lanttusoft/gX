#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: >64-bone skinning gate. The 80-joint probe must upload all 80 bone
#   matrices in the main, depth and point-shadow paths (the historic clamp was
#   64), and the wave clip must visibly deform the ribbon between two static
#   times. Animated opaque point-shadow receivers are checked on both the
#   six-pass and layered-requested routes: a skinned caster keeps the six-pass
#   route, uploads its posed bones and casts a pose-tracked shadow.
#ai: GX-I366 slice 1 point-shadow skinned caster witness.

import copy
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
PRESET = ROOT / "resources" / "tools" / "gfx_editor.json"
PROBE = "resources/model/probe/skinprobe80.glb"
PROBE_NAME = "skinprobe80.glb"
TRACE_RE = re.compile(
    r"GX_SKIN_TRACE: pass=(\w+) model=(\S+) bones=(\d+) uploaded=(\d+) cap=(\d+)")
GL_ERROR = re.compile(
    r"GL_DEBUG \[(?:HIGH|ERROR)\]|"
    r"\bGL_(?:INVALID_ENUM|INVALID_VALUE|INVALID_OPERATION|"
    r"INVALID_FRAMEBUFFER_OPERATION|OUT_OF_MEMORY|STACK_OVERFLOW|"
    r"STACK_UNDERFLOW|CONTEXT_LOST)\b|"
    r"\b0x0?5[0-9A-Fa-f]{2}\b")
JOINTS = 80
CAP = 128
WIDTH = 1024
HEIGHT = 768
PAIR_OFF_FRAME = 40
PAIR_ON_FRAME = 79
PAIR_TOGGLE_FRAME = 40
SHADOW_DELTA = 15.0
ROI_TOP = 0.30
ROI_BOTTOM = 0.95
ROI_X0 = 0.05
ROI_X1 = 0.95
FLOOR_SATURATION_MAX = 18.0
MIN_VISIBLE_FLOOR = 10000
MIN_POSE_SHADOW = 4000
MIN_MOTION_XOR = 4000
MIN_GAINED = 1000
MIN_LOST = 500
LAYERED_MARKER = "LAYERED_SHADOWS: active"
LAYERED_FALLBACK = "LAYERED_SHADOWS: fallback=skinned"
LAYERED_AVAILABLE = "GL: layered shadows available=1"
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CAPTURE_", "GX_CUBEMAP_", "GX_DEBUG_", "GX_GL43_",
    "GX_GLASS_",
    "GX_HDRDUMP_", "GX_LOG_", "GX_PHYSICS_", "GX_SCRIPT_", "GX_SKY_",
    "GX_SYNTH_", "GX_TEXTWRITER_", "GX_THEME_", "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_GLASS_TEST_MOVE", "GX_GTAO",
    "GX_TEMPORAL_CAPTURE", "GX_LAYERED_SHADOWS",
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


def require_no_gl_errors(tag, log):
    errors = GL_ERROR.findall(log)
    if errors:
        raise RuntimeError(f"{tag}: GL error line(s): {errors[0]}")


def parse_skin_traces(log):
    rows = []
    for line in log.splitlines():
        if "GX_SKIN_TRACE" not in line or "GX_SKIN_TRACE=" in line:
            continue
        marker = line.find("GX_SKIN_TRACE: ")
        if marker < 0:
            raise RuntimeError("malformed GX_SKIN_TRACE line")
        match = TRACE_RE.fullmatch(line[marker:].strip())
        if not match:
            raise RuntimeError(f"malformed GX_SKIN_TRACE line: {line[marker:]}")
        pass_name, model, bones, uploaded, cap = match.groups()
        if pass_name not in ("main", "depth", "point"):
            raise RuntimeError(f"unexpected skin trace pass: {pass_name}")
        if model != PROBE_NAME:
            raise RuntimeError(f"unexpected skin trace model: {model}")
        rows.append((pass_name, model, int(bones), int(uploaded), int(cap)))
    return rows


def require_pass_trace(rows, pass_name):
    matching = [row for row in rows if row[0] == pass_name]
    if not matching:
        raise RuntimeError(f"missing {pass_name} pass trace: {rows}")
    seen = {(row[2], row[3], row[4]) for row in matching}
    if seen != {(JOINTS, JOINTS, CAP)}:
        raise RuntimeError(
            f"{pass_name}: trace tuples={sorted(seen)}, expected "
            f"{(JOINTS, JOINTS, CAP)}")


def point_trace(log):
    rows = parse_skin_traces(log)
    require_pass_trace(rows, "point")
    return rows


def floor_pixels(image):
    saturation = image.max(axis=2) - image.min(axis=2)
    return saturation <= FLOOR_SATURATION_MAX


def pair_shadow_mask(off, on, visible):
    delta = off.mean(axis=2) - on.mean(axis=2)
    return (delta > SHADOW_DELTA) & visible


def animated_shadow_metrics(t0_off, t0_on, t1_off, t1_on):
    if not (t0_off.shape == t0_on.shape == t1_off.shape == t1_on.shape):
        raise RuntimeError("point shadow captures differ in size")
    height, width = t0_off.shape[:2]
    roi = np.zeros((height, width), dtype=bool)
    roi[int(height * ROI_TOP):int(height * ROI_BOTTOM),
        int(width * ROI_X0):int(width * ROI_X1)] = True
    visible = (roi & floor_pixels(t0_off) & floor_pixels(t0_on)
               & floor_pixels(t1_off) & floor_pixels(t1_on))
    mask0 = pair_shadow_mask(t0_off, t0_on, visible)
    mask1 = pair_shadow_mask(t1_off, t1_on, visible)
    return {
        "visible_floor": int(visible.sum()),
        "t0_count": int(mask0.sum()),
        "t1_count": int(mask1.sum()),
        "xor": int((mask0 ^ mask1).sum()),
        "gained": int((mask1 & ~mask0).sum()),
        "lost": int((mask0 & ~mask1).sum()),
        "mask0": mask0,
        "mask1": mask1,
        "visible": visible,
    }


def require_animated_shadows(label, result):
    if result["visible_floor"] < MIN_VISIBLE_FLOOR:
        raise RuntimeError(
            f"{label}: shared floor receiver too small "
            f"({result['visible_floor']} px)")
    for key in ("t0_count", "t1_count"):
        if result[key] < MIN_POSE_SHADOW:
            raise RuntimeError(
                f"{label}: {key} shadow too small ({result[key]} px)")
    if result["xor"] < MIN_MOTION_XOR:
        raise RuntimeError(
            f"{label}: animated skinned point shadow did not track pose "
            f"({result['xor']} px)")
    if result["gained"] < MIN_GAINED or result["lost"] < MIN_LOST:
        raise RuntimeError(
            f"{label}: pose-specific floor shadow did not gain/lose "
            f"({result['gained']}/{result['lost']} px)")


def make_fixture(path, anim_time):
    document = json.loads(PRESET.read_text())
    entry = document["models"][0]
    entry["path"] = PROBE
    entry["params"].update({
        "pos": [0.0, 0.0, 0.0],
        "scale": [4.0, 4.0, 4.0],
        "rotation": [0.0, 0.0, 0.0],
        "usePBR": True,
        "animClip": 0,
        "animTime": anim_time,
        "animPlaying": False,
        "animLoop": True,
        "animSpeed": 1.0,
    })
    document["models"] = [entry]
    document["state"].update({"ENABLE_SHADOWS": True, "ENABLE_POINT_SHADOWS": False})
    document["lights"][0]["castShadows"] = True
    path.write_text(json.dumps(document, indent=2) + "\n")


def capture(temp_root, tag, anim_time):
    fixture = temp_root / f"{tag}.json"
    make_fixture(fixture, anim_time)
    directory = temp_root / tag
    directory.mkdir(exist_ok=True)
    environment = scenario_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "90",
        "GX_GFX_PRESET_LOAD": str(fixture),
        "GX_SKIN_TRACE": "1",
        "GX_DOCK_TRACE": "1",
    })
    result = audit.run_scene("--gfx", environment, width=None, height=None,
                             fps=None, shot_frame=80, screenshot_dir=directory,
                             timeout=120, check=True,
                             extra_args=("--gfx-editor",))
    shot = audit.newest_shot(directory)
    pixels = np.asarray(Image.open(shot).convert("RGB"), dtype=np.float32)
    log = audit.strip_ansi(result.stdout or "")
    require_no_gl_errors(tag, log)
    x, y, width, height = audit.dock_viewport(
        log, pixels.shape[1], pixels.shape[0])
    return pixels[y:y + height, x:x + width], log


def point_fixture(anim_time, layered):
    document = json.loads(PRESET.read_text())
    cube = next(entry for entry in document["models"]
                if entry.get("path", "").endswith("primitive/cube.glb"))
    floor = copy.deepcopy(cube)
    floor["params"].update({
        "pos": [0.0, -0.06, 0.0],
        "scale": [10.0, 0.06, 10.0],
        "rotation": [0.0, 0.0, 0.0],
        "usePBR": False,
        "albedo": 1.0,
        "albedoTint": [220, 220, 220, 255],
        "metalness": 0.0,
        "roughness": 0.9,
        "enableReflections": False,
        "planarReflection": False,
        "nonPlanarReflection": False,
        "receiveSSR": False,
        "enableBlending": False,
        "blendOpacity": 1.0,
        "enableRefraction": False,
        "enableAlphaTest": False,
        "materialOverrides": [],
    })
    probe = copy.deepcopy(cube)
    probe["path"] = PROBE
    probe["name"] = "SkinProbe"
    probe["params"].update({
        "pos": [2.5, 0.0, 0.0],
        "scale": [4.0, 3.0, 4.0],
        "rotation": [0.0, 45.0, 0.0],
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
        "doubleSided": True,
        "animClip": 0,
        "animTime": anim_time,
        "animPlaying": False,
        "animLoop": True,
        "animSpeed": 1.0,
    })
    document["models"] = [floor, probe]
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
    document["state"].update({
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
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


def point_scene_env(directory, fixture, layered):
    overrides = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(fixture),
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
        "GX_T_POINT_SHADOWS_FROM": str(PAIR_TOGGLE_FRAME),
        "GX_T_AUTOEXPOSURE_RESET_FROM": str(PAIR_TOGGLE_FRAME),
        "GX_SKIN_TRACE": "1",
        "GX_NO_AE": "1",
    }
    if layered:
        overrides["GX_GL43_CONTEXT"] = "1"
        overrides["GX_LAYERED_SHADOWS"] = "1"
    return scenario_env(overrides)


def require_route(log, tag, layered):
    if "GL: layered shadows available=" not in log:
        raise RuntimeError(f"{tag}: layered shadow capability witness missing")
    if layered:
        if LAYERED_AVAILABLE not in log:
            raise RuntimeError(f"{tag}: layered shadow capability unavailable")
        if LAYERED_MARKER in log:
            raise RuntimeError(
                f"{tag}: layered route activated for skinned caster")
        if LAYERED_FALLBACK not in log:
            raise RuntimeError(f"{tag}: layered fallback witness missing")
    else:
        if LAYERED_MARKER in log:
            raise RuntimeError(f"{tag}: layered route activated without request")
        if LAYERED_FALLBACK in log:
            raise RuntimeError(f"{tag}: layered fallback logged without request")


def capture_point_pair(temp_root, tag, anim_time, layered):
    directory = temp_root / tag
    directory.mkdir(exist_ok=True)
    (directory / "frames").mkdir(exist_ok=True)
    fixture = directory / "input.json"
    fixture.write_text(json.dumps(point_fixture(anim_time, layered)))
    environment = point_scene_env(directory, fixture, layered)
    result = audit.run_scene(
        "--gfx", environment, width=WIDTH, height=HEIGHT,
        frames=PAIR_ON_FRAME + 1, shot_frame=PAIR_OFF_FRAME,
        screenshot_dir=directory, screenshot_after=True, timeout=180,
        check=True, extra_args=("--gfx-editor",),
        profile_label=f"skin-bones:point:{tag}")
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    require_no_gl_errors(tag, log)
    marker = (f"SHADOW_TEST_ON: frame={PAIR_TOGGLE_FRAME} sun=0 point=1")
    if marker not in log:
        raise RuntimeError(f"{tag}: point shadow toggle witness missing")
    reset_marker = f"AUTOEXPOSURE_RESET: frame={PAIR_TOGGLE_FRAME}"
    if reset_marker not in log:
        raise RuntimeError(f"{tag}: auto-exposure reset witness missing")
    require_route(log, tag, layered)
    point_trace(log)
    manifest_path = directory / "capture.json"
    if not manifest_path.is_file():
        raise RuntimeError(f"{tag}: temporal capture manifest missing")
    manifest = json.loads(manifest_path.read_text())
    entries = manifest.get("frames", [])
    expected_frames = [PAIR_OFF_FRAME, PAIR_ON_FRAME]
    expected_paths = [f"frames/{index:06d}.png" for index in range(2)]
    if [entry.get("frame") for entry in entries] != expected_frames:
        raise RuntimeError(f"{tag}: capture frames did not match")
    if [entry.get("index") for entry in entries] != [0, 1]:
        raise RuntimeError(f"{tag}: capture indices did not match")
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
    return images[0], images[1], log


def main():
    if not BIN.is_file() or not (ROOT / PROBE).is_file():
        print("GFX_SKIN_BONES_CHECK: missing binary or probe "
              "(run scripts/make_skin_bones_probe.py)", file=sys.stderr)
        return 1
    try:
        with tempfile.TemporaryDirectory(prefix="gfx_skin_bones_",
                                         dir="/tmp/opencode") as temporary:
            temp_root = Path(temporary)
            with audit.settings_preserved():
                rest, log_a = capture(temp_root, "rest", 0.0)
                posed, log_b = capture(temp_root, "posed", 1.0)
            rest_rows = parse_skin_traces(log_a)
            require_pass_trace(rest_rows, "main")
            require_pass_trace(rest_rows, "depth")
            if any(row[0] == "point" for row in rest_rows):
                raise RuntimeError("disabled point shadows emitted point skin trace")
            if rest.shape != posed.shape:
                raise RuntimeError("captures differ in size")
            delta = np.abs(rest - posed).mean()
            if float(rest.mean()) < 5.0:
                raise RuntimeError(f"rest frame is black (mean {float(rest.mean()):.1f})")
            if delta < 0.5:
                raise RuntimeError(
                    f"80-bone pose did not deform the mesh (mean delta {delta:.3f})")

            images = {}
            with audit.settings_preserved():
                for layered in (False, True):
                    for anim_time in (0.0, 1.0):
                        arm = ("layered" if layered else "six")
                        tag = f"point_{arm}_t{int(anim_time)}"
                        off, on, log = capture_point_pair(
                            temp_root, tag, anim_time, layered)
                        images[(layered, anim_time)] = (off, on)
            results = {}
            for layered in (False, True):
                label = "layered-requested" if layered else "six-pass"
                t0_off, t0_on = images[(layered, 0.0)]
                t1_off, t1_on = images[(layered, 1.0)]
                results[layered] = animated_shadow_metrics(
                    t0_off, t0_on, t1_off, t1_on)
                require_animated_shadows(label, results[layered])
            for anim_time in (0.0, 1.0):
                for index in (0, 1):
                    if not np.array_equal(
                            images[(False, anim_time)][index],
                            images[(True, anim_time)][index]):
                        raise RuntimeError(
                            f"t{int(anim_time)} layered-requested skinned "
                            "images differ from six-pass")
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"GFX_SKIN_BONES_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    six = results[False]
    print(f"GFX_SKIN_BONES_CHECK: PASS {JOINTS} bones upload in main+depth+point "
          f"(cap {CAP}); wave delta {delta:.2f}; floor shadow t0="
          f"{six['t0_count']} t1={six['t1_count']} animated={six['xor']} "
          f"gained={six['gained']} lost={six['lost']} "
          f"layered_fallback=exact")
    return 0


if __name__ == "__main__":
    sys.exit(main())
