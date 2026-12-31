#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I254 — label color-decode render probes in GX_GATE_PROFILE_JSON.
#ai: GX-I112 C1/C4 focused GPU witness. The color fixture must darken when the
#   opt-in glTF sRGB decode is enabled; the same-byte normal-map fixture must
#   stay byte-identical and emit no decode record. A factor-only fixture must
#   keep authored black black separately from a missing/default white. Scene-
#   linear HDR dumps keep the test independent of the display transform.

from concurrent.futures import ThreadPoolExecutor
import json
import re
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import audit_common as audit
from gfx_authoring_check import label_fixture
from glb_material_maps_check import fixture


ROOT = audit.ROOT
OUT = audit.SCRATCH / "gfx_color_decode"
WIDTH = 800
HEIGHT = 600
FRAME = 29
DECODE_RE = re.compile(r"GLTF_COLOR_DECODE: map=(\w+) src=(\d+) dst=(\d+)")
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
    "GX_PROFILE_DUMP",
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


def confinement_case(work):
    import os
    root = work / "confinement"
    safe_dir = root / "safe"
    lexical_dir = root / "lexical"
    symlink_dir = root / "symlink" / "sub"
    outside_dir = root / "outside"
    for directory in (safe_dir, lexical_dir, symlink_dir, outside_dir):
        directory.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (255, 0, 255)).save(safe_dir / "secret.png")
    Image.new("RGB", (8, 8), (255, 0, 255)).save(lexical_dir / "secret.png")
    Image.new("RGB", (8, 8), (255, 0, 255)).save(outside_dir / "secret.png")
    symlink = symlink_dir / "secret.png"
    if symlink.exists() or symlink.is_symlink():
        symlink.unlink()
    try:
        os.symlink(outside_dir / "secret.png", symlink)
    except OSError:
        return None
    safe_model = safe_dir / "safe.glb"
    lexical_model = lexical_dir / "lexical.glb"
    symlink_model = symlink_dir / "symlink.glb"
    fixture(safe_model, albedo_gray=(128, 128, 128),
            external_image_uri="secret.png")
    fixture(lexical_model, albedo_gray=(128, 128, 128),
            external_image_uri="../secret.png")
    fixture(symlink_model, albedo_gray=(128, 128, 128),
            external_image_uri="secret.png")
    _, _, safe_log = render(
        safe_model, False, "color", "confinement_safe", work)
    _, _, lexical_log = render(
        lexical_model, False, "color", "confinement_lexical", work)
    _, _, symlink_log = render(
        symlink_model, False, "color", "confinement_symlink", work)
    return safe_log, lexical_log, symlink_log


def map_metadata_case(work):
    folder = work / "map_metadata"
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "map_metadata.glb"
    fixture(model, large_material_count=176, map_padding_nodes=300,
            map_light_count=40, map_directional_count=2)
    preset = label_fixture()
    preset['models'] = [{
        'path': str(model),
        'params': {'pos': [0, 0, 0], 'scale': [1, 1, 1],
                   'textVisible': False, 'glbEnvironmentSun': True},
    }]
    preset['camera'] = {
        'position': [0, 0, -8],
        'target': [0, 0, 0],
        'up': [0, 1, 0],
        'fovy': 45,
        'projection': 0,
    }
    source = folder / "input.json"
    source.write_text(json.dumps(preset))
    saved = folder / "saved.json"
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_GFX_PRESET_SAVE": str(saved),
        "GX_GFX_PRESET_SAVE_FRAME": "10",
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_GLB_OWNER_TEST": "1",
    })
    result = audit.run_scene(
        "--gfx", environment, width=320, height=240, frames=18, fps=None,
        timeout=120, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (folder / "renderer.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(
            f"map metadata fixture exited {result.returncode}\n"
            f"{log[-3000:]}")
    checks = {
        'summary': "176 materials, 343 nodes, 42 lights",
        'last_material': "GLB: mat='owned_unused_175'",
        'last_light': (
            "GLB: light 39 'map_light_39' type=1 "
            "pos=(49.0,39.5,-69.0)"),
        'light_policy': re.compile(
            r"GLB: light budget eligible=40 vacancies=(\d+) "
            r"shaderLimit=(\d+) created=(\d+) source=42"),
        'directional_policy': (
            "GLB: skipped 2 directional lights from local light slots"),
        'environment_sun': (
            "GLB: environment sun applied from 2 equivalent directionals "
            "dir=(0.000,0.000,-1.000) color=(255,255,255) brightness=1.00"),
        'owner_policy': "GFX_GLB_OWNER_TEST: PASS",
        'sun_restore': "GLB: restored scene sun for",
    }
    missing = []
    budget = None
    for name, expected in checks.items():
        if name == 'light_policy':
            budget = expected.search(log)
            if not budget:
                missing.append(name)
        elif expected not in log:
            missing.append(name)
    if missing:
        raise RuntimeError(
            f"map metadata fixture missing {missing}\n{log[-3000:]}")
    created = int(budget.group(3))
    limit = int(budget.group(2))
    if created != min(40, limit):
        raise RuntimeError(
            f"light budget selected {created} of 40 at limit {limit}")
    save_marker = "Saving preset (new schema) to"
    light_marker = "GLB: light budget eligible=40"
    if save_marker not in log or light_marker not in log \
            or log.index(light_marker) > log.index(save_marker):
        raise RuntimeError(
            "map metadata fixture saved before the derived lights loaded")
    if not saved.is_file():
        raise RuntimeError("map metadata fixture did not save a preset")
    document = json.loads(saved.read_text())
    body = document.get("body", document)
    if body.get("lights") != []:
        raise RuntimeError(
            "derived GLB lights leaked into the saved preset: "
            f"{body.get('lights')!r}")
    return {'materials': 176, 'nodes': 343, 'lights': 42,
            'created': created, 'directionals_skipped': 2,
            'environment_sun': True, 'saved_lights': 0}


def environment_sun_ambiguous_case(work):
    folder = work / "environment_sun_ambiguous"
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "ambiguous.glb"
    fixture(model, map_directional_count=2, map_directional_mixed=True)
    preset = label_fixture()
    preset['models'] = [{
        'path': str(model),
        'params': {'pos': [0, 0, 0], 'scale': [1, 1, 1],
                   'textVisible': False, 'glbEnvironmentSun': True},
    }]
    preset['camera'] = {
        'position': [0, 0, -8], 'target': [0, 0, 0],
        'up': [0, 1, 0], 'fovy': 45, 'projection': 0,
    }
    source = folder / "input.json"
    source.write_text(json.dumps(preset))
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_FIXED_DT": "0.0166666667",
    })
    result = audit.run_scene(
        "--gfx", environment, width=320, height=240, frames=10, fps=None,
        timeout=60, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (folder / "renderer.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(
            f"ambiguous environment sun fixture exited {result.returncode}\n"
            f"{log[-3000:]}")
    message = ("GLB: environment sun ambiguous across 2 directional lights; "
               "scene sun kept")
    if message not in log or "environment sun applied" in log:
        raise RuntimeError(
            f"ambiguous environment sun was not rejected\n{log[-3000:]}")
    return {'ambiguous_kept': True}


def model_trs_case(work):
    folder = work / "model_trs"
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "model_trs.glb"
    fixture(model, map_light_count=1, map_directional_count=1)
    preset = label_fixture()
    preset['models'] = [{
        'path': str(model),
        'params': {'pos': [10, 20, 30], 'scale': [2, 2, 2],
                   'rotation': [0, 90, 0], 'textVisible': False,
                   'glbEnvironmentSun': True},
    }]
    preset['camera'] = {
        'position': [0, 0, -8], 'target': [0, 0, 0],
        'up': [0, 1, 0], 'fovy': 45, 'projection': 0,
    }
    source = folder / "input.json"
    source.write_text(json.dumps(preset))
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_FIXED_DT": "0.0166666667",
        "GX_GLB_TRS_TRACE": "1",
    })
    result = audit.run_scene(
        "--gfx", environment, width=320, height=240, frames=10, fps=None,
        timeout=60, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (folder / "renderer.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(
            f"model TRS fixture exited {result.returncode}\n"
            f"{log[-3000:]}")
    expected = (
        "GLB_TRS: model=", "lights=1 pos=(70.0,60.0,50.0) "
        "sun=(1.000,0.000,0.000) sunApplied=1")
    if not all(token in log for token in expected):
        raise RuntimeError(
            f"model TRS light transform missing\n{log[-3000:]}")
    return {'light_pos': [70.0, 60.0, 50.0],
            'sun_dir': [1.0, 0.0, 0.0]}


def map_cycle_case(work):
    folder = work / "map_cycle"
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "map_cycle.glb"
    fixture(model, map_padding_nodes=300, map_cycle_nodes=2)
    preset = label_fixture()
    preset['models'] = [{
        'path': str(model),
        'params': {'pos': [0, 0, 0], 'scale': [1, 1, 1],
                   'textVisible': False},
    }]
    preset['camera'] = {
        'position': [0, 0, -8], 'target': [0, 0, 0],
        'up': [0, 1, 0], 'fovy': 45, 'projection': 0,
    }
    source = folder / "input.json"
    source.write_text(json.dumps(preset))
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_FIXED_DT": "0.0166666667",
    })
    result = audit.run_scene(
        "--gfx", environment, width=320, height=240, frames=12, fps=None,
        timeout=40, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (folder / "renderer.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(
            f"map cycle fixture exited {result.returncode}\n"
            f"{log[-3000:]}")
    if "GLB: validate failed" not in log:
        raise RuntimeError(
            f"map cycle fixture was not rejected\n{log[-3000:]}")
    return {'cycle_rejected': True}


def preset_compaction_case(work):
    folder = work / "preset_compaction"
    folder.mkdir(parents=True, exist_ok=True)

    def document():
        preset = label_fixture()
        preset['camera'] = {
            'position': [0, 2, -8], 'target': [0, 0, 0],
            'up': [0, 1, 0], 'fovy': 45, 'projection': 0,
        }
        preset['models'] = [{
            'path': 'resources/model/primitive/cube.glb',
            'useTextures': True,
            'textureID': [-1] * 8,
            'texturePurpose': [-1] * 8,
            'params': {
                'pos': [1.5, 0.0, 0.0],
                'scale': [1.0, 1.0, 1.0],
                'rotation': [0.0, 0.0, 0.0],
                'orbitCenter': [0.0, 0.0, 0.0],
                'pathWaypoints': [0.0] * 24,
                'pathTangents': [0.0] * 24,
                'pathTangentsIn': [0.0] * 24,
                'poseOverrides': [0.0] * 88,
                'albedoTint': [255, 255, 255, 255],
                'albedoMapScale': [1.0, 1.0],
                'albedoMapOffset': [0.0, 0.0],
                'normalMapScale': [10.0, 10.0],
                'specularColor': [1.0, 1.0, 1.0],
                'emissiveColor': [0, 0, 0, 255],
                'emissiveMaterial': '',
                'textString': '',
                'textFontPath': '',
                'textOffset': [0.0, 0.0, 0.0],
                'textColor': [200, 40, 20, 255],
                'textShadowColor': [0, 0, 0, 0],
            },
        }]
        return preset

    def run(tag, source, save_path, expect_clean_load=False):
        environment = scenario_env({
            "GX_GFX_PRESET_LOAD": str(source),
            "GX_GFX_PRESET_SAVE": str(save_path),
            "GX_GFX_PRESET_SAVE_FRAME": "8",
            "GX_FIXED_DT": "0.0166666667",
        })
        result = audit.run_scene(
            "--gfx", environment, width=320, height=240, frames=10,
            fps=None, timeout=60, check=False, extra_args=("--gfx-editor",))
        log = audit.strip_ansi(result.stdout or "")
        (folder / f"{tag}.log").write_text(log)
        if result.returncode != 0:
            raise RuntimeError(
                f"preset compaction {tag} exited {result.returncode}\n"
                f"{log[-2000:]}")
        if not save_path.is_file():
            raise RuntimeError(f"preset compaction {tag}: not saved")
        if expect_clean_load and "schema_json: missing" in log:
            raise RuntimeError(
                f"preset compaction {tag}: missing-field warning\n"
                f"{log[-2000:]}")
        return log

    source = folder / "input.json"
    source.write_text(json.dumps(document()))
    first = folder / "compact.json"
    run("compact", source, first)
    saved = json.loads(first.read_text())
    body = saved.get("body", saved)
    model = body['models'][0]
    params = model['params']
    if params.get('pos') != [1.5, 0.0, 0.0]:
        raise RuntimeError("compact save lost non-default pos")
    if params.get('textColor') != [200, 40, 20, 255]:
        raise RuntimeError("compact save lost non-default textColor")
    omitted = ('scale', 'rotation', 'orbitCenter', 'pathWaypoints',
               'pathTangents', 'pathTangentsIn', 'poseOverrides',
               'albedoTint', 'albedoMapScale', 'albedoMapOffset',
               'normalMapScale', 'specularColor', 'emissiveColor',
               'emissiveMaterial', 'textString', 'textFontPath',
               'textOffset', 'textShadowColor')
    leaked = [key for key in omitted if key in params]
    if leaked:
        raise RuntimeError(
            f"compact save retained default model params: {leaked}")
    if 'textureID' in model or 'texturePurpose' in model:
        raise RuntimeError("compact save retained default texture slot arrays")
    second = folder / "compact2.json"
    run("reload", first, second, expect_clean_load=True)
    first_doc = json.loads(first.read_text())
    second_doc = json.loads(second.read_text())
    for key in ("name", "description", "created_date", "created_time"):
        first_doc.pop(key, None)
        second_doc.pop(key, None)
    if first_doc != second_doc:
        raise RuntimeError("compact preset reload was not a fixed point")
    return {'omitted': len(omitted), 'fixed_point': True,
            'non_default_kept': True}


def preview_label_case(work):
    folder = work / "preview_label"
    folder.mkdir(parents=True, exist_ok=True)

    def run(tag, model):
        preset = label_fixture()
        params = {'pos': [0, 0, 0], 'scale': [1, 1, 1],
                  'textVisible': False}
        preset['models'] = [{'path': str(model), 'params': params}]
        preset['camera'] = {
            'position': [0, 0, -8], 'target': [0, 0, 0],
            'up': [0, 1, 0], 'fovy': 45, 'projection': 0,
        }
        source = folder / f"{tag}.json"
        source.write_text(json.dumps(preset))
        environment = scenario_env({
            "GX_GFX_PRESET_LOAD": str(source),
            "GX_FIXED_DT": "0.0166666667",
        })
        result = audit.run_scene(
            "--gfx", environment, width=320, height=240, frames=8, fps=None,
            timeout=60, check=False, extra_args=("--gfx-editor",))
        log = audit.strip_ansi(result.stdout or "")
        (folder / f"{tag}.log").write_text(log)
        if result.returncode != 0:
            raise RuntimeError(
                f"preview label {tag} exited {result.returncode}\n"
                f"{log[-2000:]}")
        return log

    no_uv2 = folder / "no_uv2.glb"
    with_uv2 = folder / "with_uv2.glb"
    fixture(no_uv2)
    fixture(with_uv2, map_lightmap_uv2=True)
    no_log = run("no_uv2", no_uv2)
    uv2_log = run("with_uv2", with_uv2)
    expected_no = "GLB: lighting=dynamic-preview lightmapUV2=no staticLightmap=no"
    expected_uv2 = "GLB: lighting=dynamic-preview lightmapUV2=yes staticLightmap=no"
    if expected_no not in no_log:
        raise RuntimeError(
            f"preview label missing no-UV2 dynamic label\n{no_log[-2000:]}")
    if expected_uv2 not in uv2_log:
        raise RuntimeError(
            f"preview label missing UV2 dynamic label\n{uv2_log[-2000:]}")
    return {'no_uv2': True, 'uv2': True}


def light_promotion_case(work):
    folder = work / "light_promotion"
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "light_promotion.glb"
    fixture(model, map_light_count=2)
    preset = label_fixture()
    preset['models'] = [{
        'path': str(model),
        'params': {'pos': [0, 0, 0], 'scale': [1, 1, 1],
                   'textVisible': False},
    }]
    preset['camera'] = {
        'position': [0, 0, -8], 'target': [0, 0, 0],
        'up': [0, 1, 0], 'fovy': 45, 'projection': 0,
    }
    source = folder / "input.json"
    source.write_text(json.dumps(preset))
    saved = folder / "promoted.json"
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_GFX_PRESET_SAVE": str(saved),
        "GX_GFX_PRESET_SAVE_FRAME": "14",
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_GLB_PROMOTE_TEST": "1",
    })
    result = audit.run_scene(
        "--gfx", environment, width=320, height=240, frames=20,
        fps=None, timeout=60, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (folder / "renderer.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(
            f"light promotion fixture exited {result.returncode}\n"
            f"{log[-3000:]}")
    required = (
        "GFX_GLB_PROMOTE_TEST: SELECT_OK PASS",
        "GFX_GLB_PROMOTE_TEST: STAY PASS",
        "GFX_GLB_PROMOTE_TEST: PASS",
        "GLB: unloaded 1 lights",
        "(kept 1 foreign)",
    )
    missing = [token for token in required if token not in log]
    if missing:
        raise RuntimeError(
            f"light promotion missing {missing}\n{log[-3000:]}")
    if not saved.is_file():
        raise RuntimeError("light promotion did not save a preset")
    body = json.loads(saved.read_text())
    body = body.get("body", body)
    lights = body.get("lights", [])
    if len(lights) != 1:
        raise RuntimeError(
            f"light promotion saved {len(lights)} lights; expected only the "
            f"promoted authored light: {lights!r}")
    entry = lights[0]
    if (abs(float(entry.get("brightness", 0.0)) - 4.25) > 1e-3
            or entry.get("pos") != [1.0, 2.0, 3.0]
            or entry.get("color") != [7, 8, 9, 255]):
        raise RuntimeError(f"promoted light values wrong: {entry!r}")
    mask = body.get("models", [{}])[0].get("glbSuppressedLights", [])
    if (not isinstance(mask, list) or len(mask) != 16
            or [int(value) for value in mask if int(value) >= 0] != [1]):
        raise RuntimeError(
            f"light promotion did not suppress source definition 1: {mask!r}")

    resaved = folder / "resaved.json"
    environment2 = scenario_env({
        "GX_GFX_PRESET_LOAD": str(saved),
        "GX_GFX_PRESET_SAVE": str(resaved),
        "GX_GFX_PRESET_SAVE_FRAME": "10",
        "GX_FIXED_DT": "0.0166666667",
    })
    result2 = audit.run_scene(
        "--gfx", environment2, width=320, height=240, frames=14,
        fps=None, timeout=60, check=False, extra_args=("--gfx-editor",))
    log2 = audit.strip_ansi(result2.stdout or "")
    (folder / "reload.log").write_text(log2)
    if result2.returncode != 0:
        raise RuntimeError(
            f"promoted preset reload exited {result2.returncode}\n"
            f"{log2[-3000:]}")
    if "eligible=1" not in log2 or "created=1 source=2" not in log2:
        raise RuntimeError(
            f"promoted reload did not skip the replaced source light\n"
            f"{log2[-3000:]}")
    if not resaved.is_file():
        raise RuntimeError("promoted preset reload did not save")
    body2 = json.loads(resaved.read_text())
    body2 = body2.get("body", body2)
    lights2 = body2.get("lights", [])
    if len(lights2) != 1:
        raise RuntimeError(
            f"promoted reload saved {len(lights2)} lights: {lights2!r}")
    entry2 = lights2[0]
    if (abs(float(entry2.get("brightness", 0.0)) - 4.25) > 1e-3
            or entry2.get("pos") != [1.0, 2.0, 3.0]
            or entry2.get("color") != [7, 8, 9, 255]):
        raise RuntimeError(
            f"promoted light changed across reload: {entry2!r}")
    model2 = body2.get("models", [{}])[0]
    if model2.get("glbSuppressedLights") != mask:
        raise RuntimeError(
            f"source suppression changed across reload: "
            f"{model2.get('glbSuppressedLights')!r} != {mask!r}")
    legacy = folder / "legacy.json"
    legacy_body = json.loads(saved.read_text())
    legacy_body = legacy_body.get("body", legacy_body)
    legacy_model = legacy_body.get("models", [{}])[0]
    legacy_words = [0] * 8
    for value in mask:
        source_index = int(value)
        if source_index >= 0 and source_index < 256:
            legacy_words[source_index >> 5] |= 1 << (source_index & 31)
    legacy_model.pop("glbSuppressedLights", None)
    legacy_model.setdefault("params", {})[
        "glbSuppressedLights"] = legacy_words
    legacy_body.setdefault("models", []).insert(0, None)
    legacy.write_text(json.dumps(legacy_body))
    migrated = folder / "legacy_migrated.json"
    environment3 = scenario_env({
        "GX_GFX_PRESET_LOAD": str(legacy),
        "GX_GFX_PRESET_SAVE": str(migrated),
        "GX_GFX_PRESET_SAVE_FRAME": "10",
        "GX_FIXED_DT": "0.0166666667",
    })
    result3 = audit.run_scene(
        "--gfx", environment3, width=320, height=240, frames=14,
        fps=None, timeout=60, check=False, extra_args=("--gfx-editor",))
    log3 = audit.strip_ansi(result3.stdout or "")
    (folder / "legacy.log").write_text(log3)
    if result3.returncode != 0:
        raise RuntimeError(
            f"legacy suppression reload exited {result3.returncode}\n"
            f"{log3[-3000:]}")
    if "eligible=1" not in log3 or "created=1 source=2" not in log3:
        raise RuntimeError(
            f"legacy nested suppression did not skip source 1\n"
            f"{log3[-3000:]}")
    if not migrated.is_file():
        raise RuntimeError("legacy suppression reload did not save")
    migrated_body = json.loads(migrated.read_text())
    migrated_body = migrated_body.get("body", migrated_body)
    migrated_model = migrated_body.get("models", [{}])[0]
    if migrated_model.get("glbSuppressedLights") != mask:
        raise RuntimeError(
            f"legacy suppression did not migrate to model list: "
            f"{migrated_model.get('glbSuppressedLights')!r}")
    if "glbSuppressedLights" in migrated_model.get("params", {}):
        raise RuntimeError("legacy nested suppression was not removed on save")
    overflow = folder / "legacy_overflow.json"
    overflow_body = json.loads(json.dumps(legacy_body))
    overflow_model = next(entry for entry in overflow_body["models"] if entry)
    overflow_model["params"]["glbSuppressedLights"] = [
        (1 << 17) - 1] + [0] * 7
    overflow.write_text(json.dumps(overflow_body))
    environment4 = scenario_env({
        "GX_GFX_PRESET_LOAD": str(overflow),
        "GX_FIXED_DT": "0.0166666667",
    })
    result4 = audit.run_scene(
        "--gfx", environment4, width=320, height=240, frames=8,
        fps=None, timeout=60, check=False, extra_args=("--gfx-editor",))
    log4 = audit.strip_ansi(result4.stdout or "")
    (folder / "legacy_overflow.log").write_text(log4)
    if result4.returncode != 0:
        raise RuntimeError(
            f"legacy overflow rejection exited {result4.returncode}\n"
            f"{log4[-3000:]}")
    if ("GFX_PRESET: legacy light overrides exceed 16-entry capacity; "
            "preset rejected" not in log4):
        raise RuntimeError(
            f"legacy overflow was not rejected before load\n{log4[-3000:]}")
    mixed = folder / "mixed_capacity.json"
    mixed_body = json.loads(json.dumps(body))
    mixed_model = mixed_body.get("models", [{}])[0]
    mixed_model["glbSuppressedLights"] = [0] * 16
    mixed_model.setdefault("params", {})["glbSuppressedLights"] = [
        2] + [0] * 7
    mixed.write_text(json.dumps(mixed_body))
    migrated_mixed = folder / "mixed_capacity_migrated.json"
    environment5 = scenario_env({
        "GX_GFX_PRESET_LOAD": str(mixed),
        "GX_GFX_PRESET_SAVE": str(migrated_mixed),
        "GX_GFX_PRESET_SAVE_FRAME": "10",
        "GX_FIXED_DT": "0.0166666667",
    })
    result5 = audit.run_scene(
        "--gfx", environment5, width=320, height=240, frames=14,
        fps=None, timeout=60, check=False, extra_args=("--gfx-editor",))
    log5 = audit.strip_ansi(result5.stdout or "")
    (folder / "mixed_capacity.log").write_text(log5)
    if result5.returncode != 0:
        raise RuntimeError(
            f"mixed suppression migration exited {result5.returncode}\n"
            f"{log5[-3000:]}")
    if "eligible=0" not in log5 or "created=0 source=2" not in log5:
        raise RuntimeError(
            f"mixed suppression did not skip both sources\n{log5[-3000:]}")
    if not migrated_mixed.is_file():
        raise RuntimeError("mixed suppression migration did not save")
    mixed_body = json.loads(migrated_mixed.read_text())
    mixed_body = mixed_body.get("body", mixed_body)
    mixed_model = mixed_body.get("models", [{}])[0]
    mixed_mask = mixed_model.get("glbSuppressedLights", [])
    if (not isinstance(mixed_mask, list) or len(mixed_mask) != 16
            or sorted(int(v) for v in mixed_mask if int(v) >= 0)
            != [0, 1]):
        raise RuntimeError(
            f"mixed suppression did not compact/migrate: {mixed_mask!r}")
    if "glbSuppressedLights" in mixed_model.get("params", {}):
        raise RuntimeError(
            "mixed legacy suppression was not removed on save")
    return {'promoted_saved': True, 'stayed': True,
            'select_did_not_promote': True, 'source_suppressed': True,
            'unload_kept': True, 'reload_fixed_point': True,
            'legacy_migrated': True, 'legacy_overflow_rejected': True,
            'mixed_capacity_migrated': True}


def light_promotion_wide_case(work):
    folder = work / "light_promotion_wide"
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "wide.glb"
    fixture(model, map_light_count=257)
    preset = label_fixture()
    preset['models'] = [{
        'path': str(model),
        'params': {'pos': [0, 0, 0], 'scale': [1, 1, 1],
                   'textVisible': False},
    }]
    preset['camera'] = {
        'position': [0, 0, -8], 'target': [0, 0, 0],
        'up': [0, 1, 0], 'fovy': 45, 'projection': 0,
    }
    source = folder / "input.json"
    source.write_text(json.dumps(preset))
    saved = folder / "promoted.json"
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_GFX_PRESET_SAVE": str(saved),
        "GX_GFX_PRESET_SAVE_FRAME": "14",
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_GLB_PROMOTE_TEST": "1",
    })
    result = audit.run_scene(
        "--gfx", environment, width=320, height=240, frames=20,
        fps=None, timeout=60, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (folder / "renderer.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(
            f"wide light promotion exited {result.returncode}\n"
            f"{log[-3000:]}")
    for token in ("GFX_GLB_PROMOTE_TEST: SELECT_OK PASS",
                  "GFX_GLB_PROMOTE_TEST: STAY PASS",
                  "GFX_GLB_PROMOTE_TEST: PASS"):
        if token not in log:
            raise RuntimeError(
                f"wide light promotion missing {token}\n{log[-3000:]}")
    body = json.loads(saved.read_text())
    body = body.get("body", body)
    model_entry = body.get("models", [{}])[0]
    mask = model_entry.get("glbSuppressedLights", [])
    if (not isinstance(mask, list) or len(mask) != 16
            or [int(v) for v in mask if int(v) >= 0] != [256]):
        raise RuntimeError(
            f"wide source index 256 not recorded in mask: {mask!r}")
    if len(body.get("lights", [])) != 1:
        raise RuntimeError("wide light promotion did not save one authored light")
    resaved = folder / "resaved.json"
    environment2 = scenario_env({
        "GX_GFX_PRESET_LOAD": str(saved),
        "GX_GFX_PRESET_SAVE": str(resaved),
        "GX_GFX_PRESET_SAVE_FRAME": "10",
        "GX_FIXED_DT": "0.0166666667",
    })
    result2 = audit.run_scene(
        "--gfx", environment2, width=320, height=240, frames=14,
        fps=None, timeout=60, check=False, extra_args=("--gfx-editor",))
    log2 = audit.strip_ansi(result2.stdout or "")
    (folder / "reload.log").write_text(log2)
    if result2.returncode != 0:
        raise RuntimeError(
            f"wide promotion reload exited {result2.returncode}\n"
            f"{log2[-3000:]}")
    if ("eligible=256 vacancies=31 shaderLimit=32 created=31 source=257"
            not in log2):
        raise RuntimeError(
            f"wide promotion reload did not skip source 256\n{log2[-3000:]}")
    body2 = json.loads(resaved.read_text())
    body2 = body2.get("body", body2)
    if body2.get("models", [{}])[0].get("glbSuppressedLights") != mask:
        raise RuntimeError("wide source suppression changed across reload")
    return {'source_index': 256, 'reload_eligible': 256,
            'reload_created': 31, 'mask_preserved': True}


def light_suppression_sparse_case(work):
    folder = work / "light_suppression_sparse"
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "sparse.glb"
    fixture(model, map_light_count=2)
    preset = label_fixture()
    sparse_mask = [-1, 1] + [-1] * 14
    preset['models'] = [{
        'path': str(model),
        'params': {'pos': [0, 0, 0], 'scale': [1, 1, 1],
                   'textVisible': False},
        'glbSuppressedLights': sparse_mask,
    }]
    preset['camera'] = {
        'position': [0, 0, -8], 'target': [0, 0, 0],
        'up': [0, 1, 0], 'fovy': 45, 'projection': 0,
    }
    source = folder / "input.json"
    source.write_text(json.dumps(preset))
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_FIXED_DT": "0.0166666667",
    })
    result = audit.run_scene(
        "--gfx", environment, width=320, height=240, frames=14,
        fps=None, timeout=60, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (folder / "renderer.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(
            f"sparse suppression exited {result.returncode}\n"
            f"{log[-3000:]}")
    if "eligible=1" not in log or "created=1 source=2" not in log:
        raise RuntimeError(
            f"sparse suppression mask did not skip source 1\n"
            f"{log[-3000:]}")
    return {'sparse_mask_skipped': True, 'eligible': 1}


def emissive_roundtrip_case(work):
    folder = work / "emissive_roundtrip"
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "emissive_roundtrip.glb"
    fixture(model, surface_case='factor',
            factor_panel_colors=([0, 0, 0, 1], [0, 0, 0, 1], [0, 0, 0, 1]),
            panel_emissive=([1.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]))
    width, height = 320, 240

    def document():
        preset = label_fixture()
        preset['state'].update(
            ENABLE_LIGHTING_AMBIENT=False,
            ENABLE_LIGHTING_DIFFUSE=False,
            ENABLE_LIGHTING_SPECULAR=False,
            ENABLE_ENV_AMBIENT=False,
            ENABLE_PROCEDURAL_SKY=False,
            ENABLE_SKYBOX=False,
            ENABLE_SHADOWS=False,
            ENABLE_POINT_SHADOWS=False,
            ENABLE_FOG=False,
            ENABLE_VOLUME_FOG=False,
            ENABLE_BLOOM=False,
            ENABLE_TAA=False,
            ENABLE_SSR=False,
            ENABLE_REFLECTIONS=False,
            ENABLE_PLANAR_REFLECTIONS=False,
            ENABLE_SSAO=False,
            shaderQuality=1,
        )
        preset['sky'] = {'color': [0, 0, 0, 255], 'strength': 0.0}
        preset['sun'] = {'dir': [0, 0, 1], 'color': [0, 0, 0, 255],
                         'brightness': 0.0, 'diffuseFactor': 0.0,
                         'specularFactor': 0.0}
        preset['models'] = [{
            'path': str(model),
            'params': {'pos': [0, 0, 0], 'scale': [1, 1, 1],
                       'textVisible': False, 'usePBR': True},
        }]
        preset['camera'] = {
            'position': [0, 0, -8], 'target': [0, 0, 0],
            'up': [0, 1, 0], 'fovy': 45, 'projection': 0,
        }
        return preset

    def run(tag, preset_path, save_path=None):
        dump = folder / f"{tag}.bin"
        environment = scenario_env({
            "GX_GFX_PRESET_LOAD": str(preset_path),
            "GX_FIXED_DT": "0.0166666667",
            "GX_T_HDRDUMP": "1",
            "GX_HDRDUMP_FRAME": "16",
            "GX_HDRDUMP_PATH": str(dump),
            "GX_NO_SHADER_CACHE": "1",
        })
        if save_path:
            environment["GX_GFX_PRESET_SAVE"] = str(save_path)
            environment["GX_GFX_PRESET_SAVE_FRAME"] = "10"
        result = audit.run_scene(
            "--gfx", environment, width=width, height=height, frames=18,
            fps=None, timeout=60, check=False, extra_args=("--gfx-editor",))
        log = audit.strip_ansi(result.stdout or "")
        (folder / f"{tag}.log").write_text(log)
        if result.returncode != 0:
            raise RuntimeError(
                f"emissive roundtrip {tag} exited {result.returncode}\n"
                f"{log[-2000:]}")
        data = dump.read_bytes()
        if data[:8] != b"GXHDR1\0\0":
            raise RuntimeError(f"emissive roundtrip {tag}: missing dump")
        if struct.unpack_from("<III", data, 8) != (width, height, 4):
            raise RuntimeError(f"emissive roundtrip {tag}: bad dump shape")
        rgba = np.frombuffer(data, "<f4", offset=20).reshape(
            height, width, 4)
        if not np.isfinite(rgba).all():
            raise RuntimeError(f"emissive roundtrip {tag}: non-finite pixels")
        return rgba

    source = folder / "input.json"
    source.write_text(json.dumps(document()))
    saved = folder / "saved.json"
    fresh = run("fresh", source, saved)
    if not saved.is_file():
        raise RuntimeError("emissive roundtrip: preset was not saved")
    saved_doc = json.loads(saved.read_text())
    saved_body = saved_doc.get("body", saved_doc)
    saved_params = saved_body['models'][0]['params']
    if (saved_params.get("emissiveFactor") != 0.0
            or saved_params.get("emissiveColor") != [0, 0, 0, 255]):
        raise RuntimeError(
            "file-derived emission leaked into saved model params: "
            f"{saved_params.get('emissiveFactor')} "
            f"{saved_params.get('emissiveColor')}")
    reloaded = run("reloaded", saved)
    legacy_doc = document()
    legacy_doc['models'][0]['params'].update(
        emissiveColor=[255, 0, 0, 255], emissiveFactor=1.0)
    legacy = folder / "legacy_saved.json"
    legacy.write_text(json.dumps(legacy_doc))
    legacy_image = run("legacy_saved", legacy)

    def panels(image):
        return [image[112:129, x - 8:x + 8, :3].mean(axis=(0, 1)).tolist()
                for x in (232, 160, 88)]

    fresh_panels = panels(fresh)
    reload_panels = panels(reloaded)
    legacy_panels = panels(legacy_image)
    for label, image_panels in (("fresh", fresh_panels),
                                ("reloaded", reload_panels),
                                ("legacy", legacy_panels)):
        red, green, blue = image_panels
        if red[0] < 0.5 or red[1] > 0.05 or red[2] > 0.05:
            raise RuntimeError(
                f"emissive roundtrip {label}: red panel lost ({red})")
        for name, sample in (("middle", green), ("right", blue)):
            if max(sample) > 0.05:
                raise RuntimeError(
                    f"emissive roundtrip {label}: dark {name} panel lit "
                    f"({sample})")
    for label, image in (("reloaded", reloaded), ("legacy", legacy_image)):
        delta = float(np.abs(image - fresh).max())
        if delta > 1.0e-4:
            raise RuntimeError(
                f"emissive roundtrip {label} differs from fresh (max {delta})")
    return {'fresh_panels': fresh_panels,
            'reloaded_panels': reload_panels,
            'legacy_panels': legacy_panels,
            'saved_defaults': True}


def srgb_mip_probe(work):
    #ai: GX-I108 — an odd 7x5 RGBA source must produce three real levels, not
    #    an immutable one-level allocation advertised as a full chain.
    pixels = np.zeros((5, 7, 4), dtype=np.uint8)
    for y in range(5):
        for x in range(7):
            pixels[y, x] = (x * 30, y * 40, 128, 64 + x)
    source = work / "srgb_odd.png"
    Image.fromarray(pixels, "RGBA").save(source)

    def run(extra):
        environment = scenario_env({
            "GX_TEXTURE_PROBE": str(source),
            "GX_TEXTURE_PROBE_SRGB": "1",
            "GX_NO_TEXTURE_DDS": "1",
            "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
            **extra,
        })
        result = audit.run_scene(
            "--showcase-minimal", environment, width=64, height=64,
            frames=2, shot_frame=1, timeout=60, check=False)
        return audit.strip_ansi(result.stdout or "")

    normal = run({})
    rejected = run({"GX_T_SRGB_MIP_FAIL": "1"})
    (work / "srgb_mip_normal.log").write_text(normal)
    (work / "srgb_mip_rejected.log").write_text(rejected)
    normal_match = re.search(
        r"TEXTURE_SRGB_PROBE: src=\d+ dst=\d+ declared=(\d+) "
        r"maxLevel=(-?\d+) min=0x([0-9a-f]+) format=0x([0-9a-f]+)",
        normal)
    reject_match = re.search(
        r"TEXTURE_SRGB_PROBE: src=\d+ dst=\d+ declared=(\d+) "
        r"maxLevel=(-?\d+) min=0x([0-9a-f]+) format=0x([0-9a-f]+)",
        rejected)
    if not normal_match or not reject_match:
        raise RuntimeError("sRGB mip probe did not report")
    normal_fields = normal_match.groups()
    reject_fields = reject_match.groups()
    return {
        "declared": int(normal_fields[0]),
        "max_level": int(normal_fields[1]),
        "min": int(normal_fields[2], 16),
        "format": int(normal_fields[3], 16),
        "rejected_declared": int(reject_fields[0]),
        "rejected_max_level": int(reject_fields[1]),
        "rejected_min": int(reject_fields[2], 16),
    }


def preset_for(model, decode, mode):
    normal_only = mode == "data"
    factor_only = mode == "factor"
    preset = label_fixture()
    preset['sky'].update(color=[255, 255, 255, 255], strength=1.0)
    preset['state'].update(
        ENABLE_SHADOWS=False,
        ENABLE_ENV_AMBIENT=False,
        ENABLE_LIGHTING_AMBIENT=True,
        ENABLE_LIGHTING_DIFFUSE=True,
        ENABLE_LIGHTING_SPECULAR=False,
        ENABLE_MAP_ALBEDO=mode == "color",
        ENABLE_MAP_NORMAL=normal_only,
        shaderQuality=1,
    )
    preset['sun'] = {
        'dir': [0, 0, 1],
        'color': [255, 255, 255, 255],
        'brightness': 2.0,
        'diffuseFactor': 1.0,
        'specularFactor': 0.0,
    }
    preset['camera'] = {
        'position': [0, 0, -8],
        'target': [0, 0, 0],
        'up': [0, 1, 0],
        'fovy': 45,
        'projection': 0,
    }
    params = {
        'pos': [0, 0, 0],
        'scale': [1, 1, 1],
        'textVisible': False,
        'usePBR': True,
        'hasAlbedoMap': mode == "color",
        'hasNormalMap': normal_only,
        'albedoTint': [255, 255, 255, 255],
        'specularColor': [0, 0, 0, 255] if not normal_only
            else [255, 255, 255, 255],
        'gltfColorDecode': decode,
    }
    preset['models'] = [{'path': str(model), 'params': params}]
    preset['textures'] = []
    return preset


def render(model, decode, mode, tag, folder):
    folder = Path(folder) / tag
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "input.json"
    source.write_text(json.dumps(preset_for(model, decode, mode)))
    dump = folder / "hdr.bin"
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_HDRDUMP": "1",
        "GX_HDRDUMP_FRAME": str(FRAME),
        "GX_HDRDUMP_PATH": str(dump),
        "GX_T_NO_ALBEDO_MAP": "1" if mode == "factor" else "0",
        "GX_NO_SHADER_CACHE": "1",
    })
    result = audit.run_scene(
        "--gfx", environment, width=WIDTH, height=HEIGHT, frames=FRAME + 1,
        fps=None, extra_args=("--gfx-editor",), check=True,
        profile_label=f"color-decode:{tag}")
    log = audit.strip_ansi(result.stdout or "")
    data = dump.read_bytes()
    if data[:8] != b"GXHDR1\0\0":
        raise RuntimeError(f"{tag}: missing GXHDR1 dump")
    width, height, channels = struct.unpack_from("<III", data, 8)
    if (width, height, channels) != (WIDTH, HEIGHT, 4):
        raise RuntimeError(f"{tag}: dump header {width}x{height}x{channels}")
    rgba = np.frombuffer(data, "<f4", offset=20).reshape(
        HEIGHT, WIDTH, 4)
    if not np.isfinite(rgba).all():
        raise RuntimeError(f"{tag}: non-finite HDR pixels")
    decoded = [(match.group(1), int(match.group(2)))
               for match in DECODE_RE.finditer(log)]
    return rgba, decoded, log


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    failures = []
    temporary = tempfile.TemporaryDirectory(
        prefix="gfx_color_decode_", dir="/tmp/opencode")
    work = Path(temporary.name)
    scenarios = None
    failed = False
    try:
        scenarios = ScenarioPool()
        color_model = work / "color.glb"
        data_model = work / "data.glb"
        factor_model = work / "factor.glb"
        fixture(color_model, albedo_gray=(128, 128, 128))
        fixture(data_model, surface_case='normal')
        fixture(factor_model, surface_case='factor',
                factor_panel_colors=([0, 0, 0, 1], [0.5, 0.5, 0.5, 1], None))
        tasks = (
            ("light_promotion", light_promotion_case, work),
            ("confinement", confinement_case, work),
            ("emissive_roundtrip", emissive_roundtrip_case, work),
            ("light_promotion_wide", light_promotion_wide_case, work),
            ("preset_compaction", preset_compaction_case, work),
            ("preview_label", preview_label_case, work),
            ("srgb_mips", srgb_mip_probe, work),
            ("color_on_repeat", render, color_model, True, "color",
             "color_on_repeat", work),
            ("factor", render, factor_model, False, "factor", "factor", work),
            ("data_on", render, data_model, True, "data", "data_on", work),
            ("data_on_repeat", render, data_model, True, "data",
             "data_on_repeat", work),
            ("data_off", render, data_model, False, "data", "data_off",
             work),
            ("color_off", render, color_model, False, "color", "color_off",
             work),
            ("color_on", render, color_model, True, "color", "color_on",
             work),
            ("map_metadata", map_metadata_case, work),
            ("map_cycle", map_cycle_case, work),
            ("light_suppression_sparse", light_suppression_sparse_case,
             work),
            ("environment_sun_ambiguous", environment_sun_ambiguous_case,
             work),
            ("model_trs", model_trs_case, work),
        )
        for key, function, *args in tasks:
            scenarios.submit(key, function, *args)
        color_off, color_off_decoded, _ = scenarios.result("color_off")
        color_on, color_on_decoded, _ = scenarios.result("color_on")
        color_repeat, color_repeat_decoded, _ = scenarios.result(
            "color_on_repeat")
        data_off, data_off_decoded, _ = scenarios.result("data_off")
        data_on, data_on_decoded, _ = scenarios.result("data_on")
        data_repeat, data_repeat_decoded, _ = scenarios.result(
            "data_on_repeat")
        factor, factor_decoded, _ = scenarios.result("factor")
        srgb_mips = scenarios.result("srgb_mips")
        confinement = scenarios.result("confinement")
        map_metadata = scenarios.result("map_metadata")
        environment_sun_ambiguous = scenarios.result(
            "environment_sun_ambiguous")
        model_trs = scenarios.result("model_trs")
        map_cycle = scenarios.result("map_cycle")
        preset_compaction = scenarios.result("preset_compaction")
        preview_label = scenarios.result("preview_label")
        light_promotion = scenarios.result("light_promotion")
        light_promotion_wide = scenarios.result("light_promotion_wide")
        light_suppression_sparse = scenarios.result(
            "light_suppression_sparse")
        emissive_roundtrip = scenarios.result("emissive_roundtrip")
    except BaseException:
        failed = True
        raise
    finally:
        try:
            try:
                if scenarios is not None:
                    scenarios.close(cancel=failed)
            except Exception as error:
                if failed:
                    print(f"GFX_COLOR_DECODE_CHECK: FAIL — {error}",
                          file=sys.stderr)
                else:
                    failed = True
                    raise
        finally:
            try:
                temporary.cleanup()
            except Exception as error:
                if failed:
                    print(f"GFX_COLOR_DECODE_CHECK: FAIL — {error}",
                          file=sys.stderr)
                else:
                    raise

    color_delta = np.abs(color_on[..., :3] - color_off[..., :3])
    color_mean = float(color_delta.mean())
    color_changed = float((color_delta.max(axis=2) > 1.0e-5).mean())
    color_off_mean = float(np.mean(color_off[..., :3]))
    color_on_mean = float(np.mean(color_on[..., :3]))
    data_delta = np.abs(data_on[..., :3] - data_off[..., :3])
    data_max = float(data_delta.max())

    def patch_mean(image, x, y=300, half=12):
        region = image[y - half:y + half, x - half:x + half, :3]
        return float(region.mean())

    factor_black = patch_mean(factor, 580)
    factor_gray = patch_mean(factor, 400)
    factor_missing = patch_mean(factor, 220)

    report = {
        "color_mean_abs_delta": color_mean,
        "color_changed_fraction": color_changed,
        "color_off_mean": color_off_mean,
        "color_on_mean": color_on_mean,
        "data_max_abs_delta": data_max,
        "color_off_decoded": color_off_decoded,
        "color_on_decoded": color_on_decoded,
        "data_off_decoded": data_off_decoded,
        "data_on_decoded": data_on_decoded,
        "color_repeat_exact": bool(np.array_equal(color_on, color_repeat)),
        "data_repeat_exact": bool(np.array_equal(data_on, data_repeat)),
        "factor_black": factor_black,
        "factor_gray": factor_gray,
        "factor_missing": factor_missing,
        "factor_decoded": factor_decoded,
        "srgb_mips": srgb_mips,
        "confinement_skip": confinement is None,
        "confinement_safe": bool(confinement) and
            "GLTF_CONFINEMENT" not in confinement[0],
        "confinement_lexical": bool(confinement) and
            "GLTF_CONFINEMENT" in confinement[1],
        "confinement_symlink": bool(confinement) and
            "GLTF_CONFINEMENT" in confinement[2],
        "map_metadata": map_metadata,
        "environment_sun_ambiguous": environment_sun_ambiguous,
        "model_trs": model_trs,
        "map_cycle": map_cycle,
        "preset_compaction": preset_compaction,
        "preview_label": preview_label,
        "light_promotion": light_promotion,
        "light_promotion_wide": light_promotion_wide,
        "light_suppression_sparse": light_suppression_sparse,
        "emissive_roundtrip": emissive_roundtrip,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n")

    if color_mean < 0.002 or color_changed < 0.01:
        failures.append(
            f"color decode produced no measurable change ({color_mean:.6f}, "
            f"{color_changed:.4f})")
    if color_on_mean >= color_off_mean:
        failures.append(
            f"color decode did not darken the mid-gray fixture "
            f"({color_off_mean:.6f} -> {color_on_mean:.6f})")
    if len(color_off_decoded) != 0:
        failures.append(
            f"decode-off color arm decoded {color_off_decoded}")
    if len(color_on_decoded) != 3 or any(
            role != "ALBEDO" for role, _ in color_on_decoded):
        failures.append(
            f"color arm decoded wrong maps: {color_on_decoded}")
    if len(data_off_decoded) != 0:
        failures.append(f"decode-off data arm decoded {data_off_decoded}")
    if len(data_on_decoded) != 0:
        failures.append(f"data arm decoded color maps: {data_on_decoded}")
    if data_max > 1.0e-6:
        failures.append(
            f"data-only fixture changed with color decode (max {data_max})")
    if not np.array_equal(color_on, color_repeat):
        failures.append("color decode repeat is not deterministic")
    if not np.array_equal(data_on, data_repeat):
        failures.append("data-only repeat is not deterministic")
    if color_repeat_decoded != color_on_decoded:
        failures.append("color decode repeat selected different maps")
    if data_repeat_decoded != data_on_decoded:
        failures.append("data-only repeat selected different maps")
    if len(factor_decoded) != 0:
        failures.append(f"factor-only fixture decoded maps: {factor_decoded}")
    if factor_black > 0.02:
        failures.append(
            f"authored black albedo became non-black ({factor_black:.6f})")
    if factor_missing < 0.1:
        failures.append(
            f"missing albedo did not stay default white ({factor_missing:.6f})")
    if factor_gray <= factor_black + 0.05:
        failures.append(
            f"gray factor did not separate from black "
            f"({factor_black:.6f} -> {factor_gray:.6f})")
    if factor_missing <= factor_gray + 0.05:
        failures.append(
            f"missing default did not separate from gray "
            f"({factor_gray:.6f} -> {factor_missing:.6f})")
    if srgb_mips["declared"] != 3 or srgb_mips["max_level"] != 2:
        failures.append(
            f"sRGB clone did not allocate 3 levels: {srgb_mips}")
    if srgb_mips["min"] not in (0x2700, 0x2703):
        failures.append(f"sRGB clone min filter is not mipmapped: {srgb_mips}")
    if (srgb_mips["rejected_declared"] != 1
            or srgb_mips["rejected_max_level"] != 0
            or srgb_mips["rejected_min"] not in (0x2600, 0x2601)):
        failures.append(
            f"sRGB mip rejection did not fall back: {srgb_mips}")
    if confinement is not None:
        if "GLTF_CONFINEMENT" in confinement[0]:
            failures.append("safe glTF image URI was rejected")
        if "GLTF_CONFINEMENT" not in confinement[1]:
            failures.append("lexical glTF image escape was not rejected")
        if "GLTF_CONFINEMENT" not in confinement[2]:
            failures.append("symlink glTF image escape was not rejected")

    print("GLTF_COLOR_DECODE: color mean=%.6f changed=%.4f "
          "scene mean %.6f -> %.6f" % (
              color_mean, color_changed, color_off_mean, color_on_mean))
    print("GLTF_COLOR_DECODE: data max=%.9f decoded=%d" % (
        data_max, len(data_on_decoded)))
    print("GLTF_ALBEDO_BLACK: black=%.6f gray=%.6f missing=%.6f decoded=%d" % (
        factor_black, factor_gray, factor_missing, len(factor_decoded)))
    print("GLTF_SRGB_MIPS: declared=%d maxLevel=%d min=0x%x rejected=%d/%d/0x%x"
          % (srgb_mips["declared"], srgb_mips["max_level"], srgb_mips["min"],
             srgb_mips["rejected_declared"],
             srgb_mips["rejected_max_level"], srgb_mips["rejected_min"]))
    print("GLTF_CONFINEMENT: safe=0 lexical=1 symlink=1" if confinement
          else "GLTF_CONFINEMENT: skipped (symlinks unavailable)")
    if failures:
        for failure in failures:
            print("  FAIL " + failure)
        print("GFX_COLOR_DECODE_CHECK: FAIL")
        return 1
    print("GFX_COLOR_DECODE_CHECK: PASS — glTF color decodes; data maps stay "
          "raw; black stays black")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print("GFX_COLOR_DECODE_CHECK: FAIL — %s" % error)
        sys.exit(1)
