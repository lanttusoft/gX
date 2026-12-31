#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I254 — label cutout captures in GX_GATE_PROFILE_JSON.
#ai: GX-I261 — pair shadow-off/on captures in one temporal-capture launch.
#ai: driver-safe sun/point depth-alpha cutout gate. The fixture uses
#   procedurally generated crossed foliage cards and the deterministic fractal
#   cutout, so a pass proves both depth programs sample the material albedo on
#   the dedicated unit, discard below the model cutoff, and raise no
#   GL_INVALID_OPERATION burst. The cutoff-0 case is the opaque control; cutoff
#   1.01 must remove the shadow entirely.
"""Check alpha-tested foliage cards cast cutout sun and point shadows."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import re
import sys

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "cutout_shadow_check"
TEMPLATE = ROOT / "resources" / "tools" / "gfx_editor.json"
CARDS = "resources/model/probe/foliage_cards.glb"
CUTOUT = "test/foliage_cutout.png"
WIDTH = 1024
HEIGHT = 768
FRAME = 40
PAIR_OFF_FRAME = FRAME
PAIR_ON_FRAME = PAIR_OFF_FRAME + FRAME - 1
PAIR_TOGGLE_FRAME = PAIR_OFF_FRAME
SHADOW_DELTA = 15.0
FLOOR_LUMA = 120.0
ROI_TOP = 0.30
ROI_BOTTOM = 0.95
ROI_X0 = 0.15
ROI_X1 = 0.90
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b|"
    r"\b0x502\b")
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_DEBUG_", "GX_HDRDUMP_", "GX_LOG_", "GX_PHYSICS_",
    "GX_SKY_", "GX_SYNTH_", "GX_TEXTWRITER_", "GX_THEME_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT",
)
PAIR_SPECS = (
    ("opaque", 0.0, True, "opaque_off", "opaque_on"),
    ("cutout", 0.5, True, "cutout_off", "cutout_on"),
    ("discard", 1.01, True, "discard_off", "discard_on"),
    ("albedo", 0.5, False, "albedo_off_base", "albedo_off"),
    ("cutout_repeat", 0.5, True, None, "cutout_repeat"),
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


def _luma(image):
    image = np.asarray(image, dtype=np.float32)
    return image.mean(axis=2) if image.ndim == 3 else image


def dilate(mask, radius):
    """Binary dilation with a square structuring element (no wraparound)."""
    if radius <= 0:
        return mask.copy()
    height, width = mask.shape
    padded = np.pad(mask, radius, mode="constant", constant_values=False)
    grown = np.zeros_like(mask, dtype=bool)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            grown |= padded[radius + dy:radius + dy + height,
                            radius + dx:radius + dx + width]
    return grown


def _roi_mask(shape):
    height, width = shape[:2]
    roi = np.zeros((height, width), dtype=bool)
    roi[int(height * ROI_TOP):int(height * ROI_BOTTOM),
        int(width * ROI_X0):int(width * ROI_X1)] = True
    return roi


def shadow_mask(off, on):
    """Floor pixels that darken when the sun shadow pass is enabled."""
    if off.shape != on.shape:
        raise RuntimeError("shadow capture size mismatch")
    roi = _roi_mask(off.shape)
    floor = _luma(off) > FLOOR_LUMA
    delta = _luma(off) - _luma(on)
    return (delta > SHADOW_DELTA) & floor & roi


def metrics(opaque_off, opaque_on, cutout_off, cutout_on,
            discard_off, discard_on, repeat_on):
    for label, image in (("opaque_on", opaque_on), ("cutout_off", cutout_off),
                         ("cutout_on", cutout_on), ("discard_off", discard_off),
                         ("discard_on", discard_on), ("repeat_on", repeat_on)):
        if image.shape != opaque_off.shape:
            raise RuntimeError(f"{label}: capture size mismatch")
    opaque = shadow_mask(opaque_off, opaque_on)
    cutout = shadow_mask(cutout_off, cutout_on)
    discard = shadow_mask(discard_off, discard_on)
    opaque_count = int(opaque.sum())
    cutout_count = int(cutout.sum())
    outside = int((cutout & ~dilate(opaque, 2)).sum())
    holes = int((opaque & ~dilate(cutout, 1)).sum())
    roi = _roi_mask(opaque_off.shape)
    repeat_delta = np.abs(_luma(cutout_on) - _luma(repeat_on))[roi]
    repeat_mask = int((cutout ^ shadow_mask(cutout_off, repeat_on)).sum())
    return {
        "opaque_count": opaque_count,
        "cutout_count": cutout_count,
        "ratio": cutout_count / max(opaque_count, 1),
        "outside": outside,
        "holes": holes,
        "discard_count": int(discard.sum()),
        "repeat_max": float(repeat_delta.max()) if repeat_delta.size else 0.0,
        "repeat_mask": repeat_mask,
    }


def require_metrics(result, label="shadow"):
    if result["opaque_count"] < 3000:
        raise RuntimeError(
            f"{label}: opaque card shadow too small "
            f"({result['opaque_count']} px)")
    if result["cutout_count"] < 800:
        raise RuntimeError(
            f"{label}: cutout shadow missing ({result['cutout_count']} px)")
    if not 0.15 <= result["ratio"] <= 0.90:
        raise RuntimeError(
            f"{label}: cutout shadow ratio {result['ratio']:.3f} "
            "outside 0.15..0.90")
    allowed_outside = max(100, int(0.02 * result["opaque_count"]))
    if result["outside"] > allowed_outside:
        raise RuntimeError(
            f"{label}: cutout shadow leaked outside the opaque silhouette by "
            f"{result['outside']} px (allowed {allowed_outside})")
    required_holes = max(300, int(0.10 * result["opaque_count"]))
    if result["holes"] < required_holes:
        raise RuntimeError(
            f"{label}: cutout removed only {result['holes']} shadow px "
            f"(required {required_holes})")
    allowed_discard = max(200, int(0.02 * result["opaque_count"]))
    if result["discard_count"] > allowed_discard:
        raise RuntimeError(
            f"{label}: cutoff 1.01 still cast {result['discard_count']} "
            f"shadow px (allowed {allowed_discard})")
    if result["repeat_max"] > 1.0 or result["repeat_mask"] != 0:
        raise RuntimeError(
            f"{label}: identical cutout captures differ "
            f"(max={result['repeat_max']:.3f}, mask={result['repeat_mask']})")


def fixture(cutoff, shadows, mode="sun", albedo_map=True):
    document = json.loads(TEMPLATE.read_text())
    cube = next(entry for entry in document["models"]
                if entry.get("path", "").endswith("primitive/cube.glb"))
    floor = copy.deepcopy(cube)
    floor["params"].update({
        "pos": [0.0, -0.06, 0.0],
        "scale": [30.0, 0.06, 30.0],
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
    cards = copy.deepcopy(cube)
    cards["path"] = CARDS
    cards["name"] = "FoliageCards"
    cards["params"].update({
        "pos": [0.0, 0.0, 0.0],
        "scale": [2.0, 2.0, 2.0],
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
        "hasAlbedoMap": albedo_map,
        "hasMetalnessMap": False,
        "hasNormalMap": False,
        "hasHeightMap": False,
        "hasRoughnessMap": False,
        "hasAoMap": False,
        "hasEmissiveMap": False,
        "hasGlossMap": False,
        "enableAlphaTest": True,
        "alphaCutoff": cutoff,
        "materialOverrides": [{
            "material": "FoliageCard",
            "albedoMap": CUTOUT,
            "albedo": [255, 255, 255, 255],
            "roughness": 0.9,
            "metalness": 0.0,
        }],
    })
    document["models"] = [floor, cards]
    if mode == "point":
        light = copy.deepcopy(document["lights"][0])
        light.update({
            "pos": [-2.0, 8.0, -2.0],
            "dir": [0.0, -1.0, 0.0],
            "color": [255, 255, 255, 255],
            "diffuseTint": [255, 255, 255, 255],
            "specularTint": [255, 255, 255, 255],
            "brightness": 8.0,
            "type": 1,
            "diffuseFactor": 1.0,
            "specularFactor": 0.0,
            "attenConst": 1.0,
            "attenLinear": 0.02,
            "attenQuad": 0.001,
            "castShadows": True,
            "shadowSize": 512,
            "shadowFov": 90.0,
            "shadowFar": 40.0,
            "shadowRange": 0.0,
            "cookieEnabled": False,
        })
        document["lights"] = [light]
        document["sun"].update({"castShadows": False, "brightness": 0.0})
    else:
        document["lights"] = []
        document["sun"].update({
            "dir": [0.8, -1.0, 0.5],
            "brightness": 2.0,
            "castShadows": True,
        })
    document["state"].update({
        "ENABLE_SHADOWS": bool(shadows and mode == "sun"),
        "ENABLE_POINT_SHADOWS": bool(shadows and mode == "point"),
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
        "position": [6.0, 5.0, 6.0],
        "target": [3.0, 0.0, 1.5],
        "up": [0.0, 1.0, 0.0],
        "fovy": 45.0,
        "projection": 0,
    }
    return document


def _capture_result(tag, log, shot):
    errors = GL_ERROR.findall(log)
    if errors:
        raise RuntimeError(
            f"{tag}: {len(errors)} GL error line(s): {errors[0]}")
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(
        log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width]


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
        timeout=180, check=True, extra_args=("--gfx-editor",),
        profile_label=f"cutout:{tag}")
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    return _capture_result(tag, log, audit.newest_shot(directory))


def capture_pair(run, tag, document, binary, mode):
    directory = run / tag
    directory.mkdir()
    (directory / "frames").mkdir()
    preset = directory / "input.json"
    preset.write_text(json.dumps(document))
    toggle_hook = ("GX_T_SHADOWS_FROM" if mode == "sun"
        else "GX_T_POINT_SHADOWS_FROM")
    environment = scenario_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_DOCK_TRACE": "1",
        "GX_AI_INPUT": "0.2 key 295 1",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_TEMPORAL_CAPTURE": str(directory),
        "GX_CAPTURE_START": str(PAIR_OFF_FRAME),
        "GX_CAPTURE_FRAMES": "2",
        "GX_CAPTURE_EVERY": str(PAIR_ON_FRAME - PAIR_OFF_FRAME),
        toggle_hook: str(PAIR_TOGGLE_FRAME),
        "GX_T_AUTOEXPOSURE_RESET_FROM": str(PAIR_TOGGLE_FRAME),
    })
    result = audit.run_scene(
        "--gfx", environment, binary=binary, width=WIDTH, height=HEIGHT,
        frames=PAIR_ON_FRAME + 1, shot_frame=PAIR_OFF_FRAME,
        screenshot_dir=directory, screenshot_after=True, timeout=180,
        check=True, extra_args=("--gfx-editor",),
        profile_label=f"cutout:{tag}")
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    errors = GL_ERROR.findall(log)
    if errors:
        raise RuntimeError(
            f"{tag}: {len(errors)} GL error line(s): {errors[0]}")
    marker = (f"SHADOW_TEST_ON: frame={PAIR_TOGGLE_FRAME} "
        f"sun={int(mode == 'sun')} point={int(mode == 'point')}")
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
    images = []
    for entry in entries:
        shot = directory / entry.get("path", "")
        if not shot.is_file():
            raise RuntimeError(f"{tag}: capture frame missing: {shot}")
        images.append(_capture_result(tag, log, shot))
    return images[0], images[1]


def source_checks():
    frag = (ROOT / "resources/shader/gfx_depth.frag").read_text()
    vert = (ROOT / "resources/shader/gfx_depth.vert").read_text()
    point_frag = (ROOT / "resources/shader/gfx_pointdepth.frag").read_text()
    point_vert = (ROOT / "resources/shader/gfx_pointdepth.vert").read_text()
    model = (ROOT / "src/renderer/gfx/model.c").read_text()
    shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
    header = (ROOT / "src/renderer/gfx/shader.h").read_text()
    point_header = (ROOT / "src/renderer/gfx/point_depth.h").read_text()
    update = (ROOT / "src/renderer/gfx/update.c").read_text()
    draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
    constants = (ROOT / "src/renderer/gfx/constants.h").read_text()
    required = (
        ("uniform sampler2D cutoutMap", frag),
        ("cutoutUvScale * fragTexCoord - cutoutUvOffset", frag),
        ("texture(cutoutMap, cutoutUv).a < cutoutThreshold", frag),
        ("fragTexCoord = vertexTexCoord", vert),
        ("gX_GFX_TEXUNIT_CUTOUT", model),
        ("gX_RHI_Tex_BindOnUnit(casterTexture, gX_GFX_TEXUNIT_CUTOUT)", model),
        ("effectiveAlbedoMap", model),
        ("model->params.hasAlbedoMap", model),
        ("gfx->state.ENABLE_MAP_ALBEDO", model),
        ("GFX_SHADER_GETLOC(cutoutEnabled)", shader),
        ("GFX_SHADER_GETLOC(cutoutThreshold)", shader),
        ("GFX_SHADER_GETLOC(cutoutUvScale)", shader),
        ("GFX_SHADER_GETLOC(cutoutUvOffset)", shader),
        ("cutoutEnabledLoc", header),
        ("cutoutThresholdLoc", header),
        ("#define gX_GFX_TEXUNIT_CUTOUT", constants),
        ("uniform sampler2D cutoutMap", point_frag),
        ("cutoutUvScale * fragTexCoord - cutoutUvOffset", point_frag),
        ("texture(cutoutMap, cutoutUv).a < cutoutThreshold", point_frag),
        ("fragTexCoord = vertexTexCoord", point_vert),
        ("cutoutMapLoc", point_header),
        ("pointDepth.cutoutMapLoc", update),
        ("gX_RendererGFX_Model_PointShadow_NeedsCutout", draw),
        ("gX_RendererGFX_Model_PointShadow_DrawMeshes", draw),
        ("gX_RendererGFX_Model_PointShadow_DrawInstancedMeshes", draw),
        ("GX_T_SHADOWS_FROM", update),
        ("GX_T_POINT_SHADOWS_FROM", update),
        ("SHADOW_TEST_ON", update),
        ("GX_T_AUTOEXPOSURE_RESET_FROM", update),
        ("AUTOEXPOSURE_RESET", update),
    )
    for needle, text in required:
        if needle not in text:
            raise RuntimeError(f"cutout source wiring missing: {needle}")


def checks_run(run, binary):
    source_checks()
    report = {}
    scenarios = ScenarioPool()
    failed = False
    try:
        tasks = []
        for mode in ("sun", "point"):
            for tag, cutoff, albedo, _, _ in PAIR_SPECS:
                tasks.append((
                    f"{mode}_{tag}", run, f"{mode}_{tag}_pair",
                    fixture(cutoff, False, mode, albedo), binary, mode))
        for key, *args in tasks:
            scenarios.submit(key, capture_pair, *args)
        for mode in ("sun", "point"):
            captures = {}
            for tag, _, _, off_key, on_key in PAIR_SPECS:
                off, on = scenarios.result(f"{mode}_{tag}")
                if off_key is not None:
                    captures[off_key] = off
                captures[on_key] = on
            result = metrics(captures["opaque_off"], captures["opaque_on"],
                             captures["cutout_off"], captures["cutout_on"],
                             captures["discard_off"], captures["discard_on"],
                             captures["cutout_repeat"])
            opaque_mask = shadow_mask(captures["opaque_off"],
                                      captures["opaque_on"])
            disabled_mask = shadow_mask(captures["albedo_off_base"],
                                        captures["albedo_off"])
            result["albedo_off_mask"] = int(
                (opaque_mask ^ disabled_mask).sum())
            result["albedo_off_changed"] = abs(int(disabled_mask.sum())
                                               - int(opaque_mask.sum()))
            report[mode] = result
            require_metrics(result, mode)
            allowed_disabled = max(100, int(0.002 * result["opaque_count"]))
            if result["albedo_off_mask"] > allowed_disabled \
                    or result["albedo_off_changed"] > allowed_disabled:
                raise RuntimeError(
                    f"{mode}: disabled hasAlbedoMap still cut shadow by "
                    f"{result['albedo_off_mask']} px / "
                    f"{result['albedo_off_changed']} count delta "
                    f"(allowed {allowed_disabled})")
    except BaseException:
        failed = True
        raise
    finally:
        try:
            scenarios.close(cancel=failed)
        except Exception as error:
            if failed:
                print(f"CUTOUT_SHADOW_CHECK: FAIL — {error}",
                      file=sys.stderr)
            else:
                raise
    (run / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    sun = report["sun"]
    point = report["point"]
    print("CUTOUT_SHADOW_CHECK: PASS "
          f"sun opaque={sun['opaque_count']} cutout={sun['cutout_count']} "
          f"holes={sun['holes']} ratio={sun['ratio']:.3f} "
          f"discard={sun['discard_count']} albedo_off={sun['albedo_off_mask']}; "
          f"point opaque={point['opaque_count']} cutout={point['cutout_count']} "
          f"holes={point['holes']} ratio={point['ratio']:.3f} "
          f"discard={point['discard_count']} "
          f"albedo_off={point['albedo_off_mask']}")


def checks(out, binary, keep=False):
    with audit.scratch_run("cutout_shadow_check", root=out, keep=keep) as run:
        checks_run(run, binary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--keep-evidence", action="store_true",
                        help="keep the run directory on success")
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"CUTOUT_SHADOW_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve(),
                   args.keep_evidence)
    except (OSError, RuntimeError) as error:
        print(f"CUTOUT_SHADOW_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
