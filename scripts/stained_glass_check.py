#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: live backlit decorative-glass panel gate. The full-UV panel uses the
#   cellular color map as albedo+emission and the cellular normal map for
#   bevel shading; a warm backlight plane and a front fill light isolate the
#   color, normal, backlight and repeat contracts without a new shader path.
"""Check the backlit cellular stained-glass panel through the live renderer."""

from concurrent.futures import ThreadPoolExecutor
import argparse
import copy
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "stained_glass_check"
TEMPLATE = ROOT / "resources" / "tools" / "gfx_editor.json"
PANEL = "resources/model/probe/stained_glass_panel.glb"
COLOR = "resources/texture/test/decorative_glass_color.png"
NORMAL = "resources/texture/test/decorative_glass_normal.png"
WIDTH = 1024
HEIGHT = 768
FRAME = 40
ROI_TOP = 0.17
ROI_BOTTOM = 0.81
ROI_X0 = 0.33
ROI_X1 = 0.67
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b|"
    r"\b0x502\b")
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", "GX_GLASS_",
    "GX_HDRDUMP_", "GX_LOG_", "GX_PHYSICS_", "GX_SCRIPT_", "GX_SKY_",
    "GX_SYNTH_", "GX_TEXTWRITER_", "GX_THEME_", "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_RUN_TESTS",
    "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
CAPTURE_CASES = (
    ("both", COLOR, NORMAL, True, True),
    ("off", COLOR, NORMAL, True, False),
    ("color", COLOR, None, True, True),
    ("normal", None, NORMAL, True, True),
    ("none", None, None, True, True),
    ("dark", COLOR, NORMAL, False, True),
    ("repeat", COLOR, NORMAL, True, True),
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
    environment["GX_SKIP_TESTS"] = "1"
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


def roi_mask(shape):
    height, width = shape[:2]
    roi = np.zeros((height, width), dtype=bool)
    roi[int(height * ROI_TOP):int(height * ROI_BOTTOM),
        int(width * ROI_X0):int(width * ROI_X1)] = True
    return roi


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(
            f"stained-glass capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    roi = roi_mask(first.shape)
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "changed_2": int((delta.max(axis=2) > 2.0).sum()),
        "changed_roi": int(((delta.max(axis=2) > 2.0) & roi).sum()),
    }


def require_change(label, metrics, changed, roi=False):
    key = "changed_roi" if roi else "changed_2"
    if metrics["max"] < 1.0 or metrics[key] < changed:
        raise RuntimeError(f"{label}: panel effect too small: {metrics}")


def require_exact(label, metrics):
    if metrics["max"] != 0.0 or metrics["changed_2"] != 0:
        raise RuntimeError(f"{label}: repeat is not exact: {metrics}")


def model(cube, name, path, params):
    entry = copy.deepcopy(cube)
    entry["name"] = name
    entry["path"] = path
    entry["params"].update(params)
    return entry


def fixture(color, normal, backlight=True, transmission=True):
    document = json.loads(TEMPLATE.read_text())
    cube = next(entry for entry in document["models"]
                if entry.get("path", "").endswith("primitive/cube.glb"))
    panel = model(cube, "StainedGlassPanel", PANEL, {
        "pos": [0.0, 0.0, 0.0],
        "scale": [1.0, 1.0, 1.0],
        "rotation": [0.0, 180.0, 0.0],
        "usePBR": True,
        "roughness": 0.35,
        "metalness": 0.0,
        "albedo": 1.0,
        "albedoTint": [255, 255, 255, 255],
        "emissiveColor": [255, 255, 255, 255],
        "emissiveFactor": 0.0,
        "enableBlending": True,
        "blendOpacity": 1.0,
        "enableRefraction": True,
        "colorTransmission": transmission,
        "transmissionTintStrength": 1.0,
        "enableReflections": False,
        "planarReflection": False,
        "nonPlanarReflection": False,
        "receiveSSR": False,
        "doubleSided": True,
        "textVisible": False,
        "hasNormalMap": False,
    })
    panel["textureID"] = [-1] * 8
    panel["texturePurpose"] = [-1] * 8
    textures = []
    if color:
        textures.append({"path": color})
        panel["textureID"][0] = 0
        panel["texturePurpose"][0] = 0
        panel["textureID"][1] = 0
        panel["texturePurpose"][1] = 5
    if normal:
        textures.append({"path": normal})
        panel["textureID"][2] = len(textures) - 1
        panel["texturePurpose"][2] = 2
        panel["params"]["hasNormalMap"] = True
    document["textures"] = textures
    document["models"] = [panel]
    if backlight:
        document["models"].append(model(cube, "Backlight",
            "resources/model/primitive/cube.glb", {
                "pos": [0.0, 1.2, 2.2],
                "scale": [4.0, 5.0, 0.08],
                "rotation": [0.0, 0.0, 0.0],
                "usePBR": False,
                "albedoTint": [255, 240, 210, 255],
                "emissiveColor": [255, 235, 190, 255],
                "emissiveFactor": 1.0,
                "enableReflections": False,
                "planarReflection": False,
                "nonPlanarReflection": False,
                "enableBlending": False,
                "enableRefraction": False,
                "textVisible": False,
            }))
        for index, (x, y, color) in enumerate((
                (-0.55, 0.9, [180, 40, 40, 255]),
                (0.55, 1.25, [40, 120, 210, 255]),
                (0.0, 1.65, [60, 160, 80, 255]))):
            document["models"].append(model(cube, f"Backdrop{index}",
                "resources/model/primitive/cube.glb", {
                    "pos": [x, y, 0.9],
                    "scale": [0.28, 0.28, 0.28],
                    "rotation": [0.0, 0.0, 0.0],
                    "usePBR": False,
                    "albedoTint": color,
                    "emissiveColor": color,
                    "emissiveFactor": 1.0,
                    "enableReflections": False,
                    "planarReflection": False,
                    "nonPlanarReflection": False,
                    "enableBlending": False,
                    "enableRefraction": False,
                    "textVisible": False,
                }))
    template_light = (copy.deepcopy(document["lights"][0])
                      if document["lights"] else {})
    document["lights"] = []
    light = template_light
    light.update({
        "pos": [0.0, 2.4, -2.5],
        "dir": [0.0, -1.0, 0.0],
        "color": [255, 255, 255, 255],
        "diffuseTint": [255, 255, 255, 255],
        "specularTint": [255, 255, 255, 255],
        "brightness": 1.2,
        "type": 1,
        "diffuseFactor": 1.0,
        "specularFactor": 1.0,
        "attenConst": 1.0,
        "attenLinear": 0.1,
        "attenQuad": 0.01,
        "castShadows": False,
        "shadowSize": 512,
        "shadowFov": 90.0,
        "shadowFar": 30.0,
        "shadowRange": 0.0,
        "cookieEnabled": False,
    })
    document["lights"] = [light]
    document["sun"].update({"castShadows": False, "brightness": 0.0})
    document["state"].update({
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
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
        "ENABLE_LIGHTING_SPECULAR": True,
        "ENABLE_ENV_AMBIENT": False,
        "ENABLE_WATER": False,
        "ENABLE_FOG": False,
        "ENABLE_MOTION_BLUR": False,
        "ENABLE_DOF": False,
        "SHOW_LIGHT_MARKERS": False,
    })
    document["camera"] = {
        "position": [0.0, 1.4, -5.5],
        "target": [0.0, 1.2, 0.0],
        "up": [0.0, 1.0, 0.0],
        "fovy": 40.0,
        "projection": 0,
    }
    return document


def capture(run, tag, document, binary):
    directory = run / tag
    directory.mkdir()
    preset = run / f"{tag}.json"
    preset.write_text(json.dumps(document))
    environment = scenario_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_DOCK_TRACE": "1",
        "GX_AI_INPUT": "0.2 key 295 1",
        "GX_NO_SETTINGS_SAVE": "1",
    })
    result = audit.run_scene(
        "--gfx", environment, binary=binary, width=WIDTH, height=HEIGHT,
        frames=FRAME + 1, shot_frame=FRAME, screenshot_dir=directory,
        timeout=180, check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    errors = GL_ERROR.findall(log)
    if errors:
        raise RuntimeError(
            f"{tag}: {len(errors)} GL error line(s): {errors[0]}")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(
        log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width]


def capture_cases(run, binary):
    scenarios = ScenarioPool()
    failed = False
    submitted = []
    pending_error = None
    try:
        for tag, color, normal, backlight, transmission in CAPTURE_CASES:
            try:
                document = fixture(color, normal, backlight, transmission)
                scenarios.submit(tag, capture, run, tag, document, binary)
                submitted.append(tag)
            except Exception as error:
                pending_error = error
                break
        cases = {}
        for tag in submitted:
            cases[tag] = scenarios.result(tag)
        if pending_error is not None:
            raise pending_error
    except BaseException:
        failed = True
        raise
    finally:
        try:
            scenarios.close(cancel=failed)
        except Exception as error:
            message = str(error) or type(error).__name__
            if failed:
                print(f"STAINED_GLASS_CHECK: FAIL — {message}",
                      file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    return cases


def source_checks():
    frag = (ROOT / "resources/shader/standard.frag").read_text()
    schema = (ROOT / "src/renderer/gfx/schema.c").read_text()
    shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
    model = (ROOT / "src/renderer/gfx/model.c").read_text()
    required = (
        ("uniform int colorTransmission", frag),
        ("uniform float transmissionTintStrength", frag),
        ("gX_TransmissionTint", frag),
        ("refraction(color, normal, pos", frag),
        ("colorTransmission", schema),
        ("transmissionTintStrength", schema),
        ("GFX_SHADER_GETLOC(colorTransmission)", shader),
        ("GFX_SHADER_GETLOC(transmissionTintStrength)", shader),
        ("colorTransmissionLoc", model),
        ("transmissionTintStrengthLoc", model),
    )
    for needle, text in required:
        if needle not in text:
            raise RuntimeError(f"colored-transmission wiring missing: {needle}")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    source_checks()
    cases = capture_cases(run, binary)
    metrics = {
        "transmission_off_vs_both": compare(cases["off"], cases["both"]),
        "color_vs_none": compare(cases["color"], cases["none"]),
        "normal_vs_none": compare(cases["normal"], cases["none"]),
        "both_vs_color": compare(cases["both"], cases["color"]),
        "both_vs_normal": compare(cases["both"], cases["normal"]),
        "dark_vs_both": compare(cases["dark"], cases["both"]),
        "repeat": compare(cases["both"], cases["repeat"]),
    }
    failures = []
    try:
        require_change("transmission_off_vs_both",
                       metrics["transmission_off_vs_both"], 5000, True)
        require_change("color_vs_none", metrics["color_vs_none"], 5000, True)
        require_change("normal_vs_none", metrics["normal_vs_none"], 1000, True)
        require_change("both_vs_color", metrics["both_vs_color"], 1000, True)
        require_change("both_vs_normal", metrics["both_vs_normal"], 5000, True)
        require_change("dark_vs_both", metrics["dark_vs_both"], 5000)
        require_change("dark_vs_both_roi", metrics["dark_vs_both"], 1000, True)
        require_exact("repeat", metrics["repeat"])
    except RuntimeError as error:
        failures.append(str(error))
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("STAINED_GLASS_CHECK: PASS "
          f"transmission={metrics['transmission_off_vs_both']['changed_roi']} "
          "px(roi) "
          f"color={metrics['color_vs_none']['changed_roi']} px(roi) "
          f"normal={metrics['normal_vs_none']['changed_roi']} px(roi) "
          f"both-vs-color={metrics['both_vs_color']['changed_roi']} px(roi) "
          f"both-vs-normal={metrics['both_vs_normal']['changed_roi']} px(roi) "
          f"backlight={metrics['dark_vs_both']['changed_2']} px repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"STAINED_GLASS_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"STAINED_GLASS_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
