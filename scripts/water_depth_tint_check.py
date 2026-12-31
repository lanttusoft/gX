#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: depth-based shallow-water tint gate. The fixture places a large opaque
#   plane below the water at two known depths. With the scene-depth capture
#   active, the shallow surface must stay lighter than the deep surface; the
#   density-zero and missing-depth controls must fall back exactly.
"""Check opt-in depth tint against shallow/deep known-answer fixtures."""

from concurrent.futures import ThreadPoolExecutor
import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit
from water_refraction_check import scene
from water_pool_check import pool_mask


OUT = audit.SCRATCH / "water_depth_tint_check"
SHALLOW = -0.5
DEEP = -4.0
DENSITY = 0.5
CHANGED_MIN = 100000
LUMA_MIN = 2.0
DELTA_MIN = 2.0
DIAG_SEPARATION = 10.0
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
TASKS = (
    ("shallow_off", SHALLOW, (("enabled", False),)),
    ("shallow_on", SHALLOW, (("enabled", True),)),
    ("deep_off", DEEP, (("enabled", False),)),
    ("deep_on", DEEP, (("enabled", True),)),
    ("zero", DEEP, (("enabled", True), ("density", 0.0))),
    ("missing", DEEP, (("enabled", True), ("missing", True))),
    ("repeat", DEEP, (("enabled", True),)),
    ("shallow_diag", SHALLOW,
     (("enabled", True), ("diagnostic", True))),
    ("deep_diag", DEEP, (("enabled", True), ("diagnostic", True))),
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


def fixture(depth, enabled=True, density=DENSITY):
    document = copy.deepcopy(scene())
    document["state"].update({
        "ENABLE_WATER": True,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_SSR": False,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FXAA": False,
        "ENABLE_AGX_TONEMAP": False,
    })
    document["water"].update({
        "poolHalfSize": 20.0,
        "waveCount": 0,
        "waveAmplitudes": [0.0] * 6,
        "waveSteepness": [0.0] * 6,
        "automaticRipples": False,
        "normalMapPath": "",
        "normalMapStrength": 0.0,
        "proceduralNormalStrength": 0.0,
        "normalMapScroll": [0.0, 0.0],
        "rippleHeightScale": 0.0,
        "sceneRefractionEnabled": True,
        "depthTintEnabled": enabled,
        "depthDensity": density,
    })
    document["models"] = [{
        "path": "resources/model/primitive/cube.glb",
        "params": {
            "pos": [0.0, depth, 0.0],
            "scale": [14.0, 0.1, 14.0],
            "rotation": [0, 0, 0],
            "textVisible": False,
            "albedoTint": [120, 120, 120, 255],
            "emissiveColor": [70, 70, 70, 255],
            "emissiveFactor": 1.0,
        },
    }]
    return document


def capture(out, tag, preset, binary, hooks, width=1024, height=768):
    directory = out / tag
    directory.mkdir()
    source = directory / 'input.json'
    source.write_text(json.dumps(preset))
    env = scenario_env({
        'GX_FIXED_DT': '0.0166666667', 'GX_DOCK_TRACE': '1',
        'GX_GFX_PRESET_LOAD': str(source), **hooks,
    })
    run = audit.run_scene(
        '--gfx', env, binary=binary, width=width, height=height, fps=None,
        frames=30, shot_frame=30, screenshot_dir=directory,
        extra_args=('--gfx-editor',))
    log = audit.strip_ansi(run.stdout or '')
    (directory / 'renderer.log').write_text(log)
    if 'GL_INVALID_OPERATION' in log:
        raise RuntimeError('water draw reported GL_INVALID_OPERATION')
    image = np.asarray(
        Image.open(audit.newest_shot(directory)).convert('RGB'),
        dtype=np.float32)
    x, y, width, height = audit.dock_viewport(
        log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], log


def capture_case(run, tag, depth, binary, enabled=True, density=DENSITY,
                 diagnostic=False, missing=False):
    document = fixture(depth, enabled, density)
    source = run / f"{tag}.json"
    source.write_text(json.dumps(document))
    hooks = {
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_WATER_REFRACTION": "1",
        "GX_WATER_REFRACTION_PIXELS": "0",
    }
    if diagnostic:
        hooks["GX_WATER_DEPTH_TINT_DIAGNOSTIC"] = "1"
    if missing:
        hooks["GX_WATER_REFRACTION_MISSING"] = "1"
    image, log = capture(run, tag, document, binary, hooks)
    (run / f"{tag}.log").write_text(log)
    return image, log


def luma(image):
    return image.mean(axis=2)


def changed(first, second, mask):
    delta = np.abs(first - second).max(axis=2)
    return int(((delta > 2.0) & mask).sum())


def mean_luma(image, mask):
    return float(luma(image)[mask].mean())


def mean_delta(first, second, mask):
    return float((first.astype(np.float64)
                  - second.astype(np.float64)).mean(axis=2)[mask].mean())


def require_range(label, value, minimum=None, maximum=None):
    if minimum is not None and value < minimum:
        raise RuntimeError(f"{label}: too small: {value} < {minimum}")
    if maximum is not None and value > maximum:
        raise RuntimeError(f"{label}: too large: {value} > {maximum}")


def require_exact(label, first, second):
    if np.abs(first - second).max() != 0.0:
        raise RuntimeError(f"{label}: not exact")


def source_checks():
    header = (audit.ROOT / "src/renderer/water.h").read_text()
    water = (audit.ROOT / "src/renderer/water.c").read_text()
    schema = (audit.ROOT / "src/renderer/gfx/schema.c").read_text()
    fragment = (audit.ROOT / "resources/shader/water.frag").read_text()
    panel = (audit.ROOT / "src/tools/gfx/water_panel.cpp").read_text()
    required = (
        (header, "GX_WATER_DEPTH_DENSITY_DEFAULT"),
        (header, "gX_I1 depthTintEnabled"),
        (header, "gX_F32 depthDensity"),
        (water, "water->depthTintEnabled = false"),
        (water, "water->depthDensity = GX_WATER_DEPTH_DENSITY_DEFAULT"),
        (water, "waterDepthTintEnabled"),
        (water, "waterDepthDensity"),
        (water, "waterDepthTintDiagnostic"),
        (schema, 'GX_SCHEMA_BOOL("depthTintEnabled"'),
        (schema, 'GX_SCHEMA_F32("depthDensity"'),
        (fragment, "uniform int waterDepthTintEnabled"),
        (fragment, "uniform float waterDepthDensity"),
        (fragment, "float waterSceneColumnDepth()"),
        (fragment, "exp(-depthColumn * waterDepthDensity)"),
        (fragment, "waterDepthTintDiagnostic"),
        (panel, "depth tint"),
        (panel, "depth density"),
    )
    missing = [item for source, item in required if item not in source]
    if missing:
        raise RuntimeError(f"depth-tint source wiring missing: {missing}")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    source_checks()
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    scenarios = ScenarioPool()
    failed = False
    try:
        for tag, depth, options in TASKS:
            scenarios.submit(
                tag, capture_case, run, tag, depth, binary,
                **dict(options))
        shallow_off, _ = scenarios.result("shallow_off")
        shallow_on, _ = scenarios.result("shallow_on")
        deep_off, _ = scenarios.result("deep_off")
        deep_on, _ = scenarios.result("deep_on")
        zero, _ = scenarios.result("zero")
        missing, _ = scenarios.result("missing")
        repeat, _ = scenarios.result("repeat")
        shallow_diag, _ = scenarios.result("shallow_diag")
        deep_diag, _ = scenarios.result("deep_diag")

        camera_data = scene()["camera"]
        plane_y = fixture(SHALLOW)["water"]["planeHeight"]
        mask = pool_mask(deep_on.shape, 20.0, plane_y, camera_data)
        if int(mask.sum()) < 100000:
            raise RuntimeError(f"water mask is too small: {int(mask.sum())}")

        metrics = {
            "mask_pixels": int(mask.sum()),
            "shallow_changed": changed(shallow_on, shallow_off, mask),
            "deep_changed": changed(deep_on, deep_off, mask),
            "shallow_luma": mean_luma(shallow_on, mask),
            "deep_luma": mean_luma(deep_on, mask),
            "shallow_delta": mean_delta(shallow_on, shallow_off, mask),
            "deep_delta": mean_delta(deep_on, deep_off, mask),
            "zero_max": float(np.abs(zero - deep_off).max()),
            "missing_max": float(np.abs(missing - deep_off).max()),
            "repeat_max": float(np.abs(repeat - deep_on).max()),
            "shallow_diag_r": float(shallow_diag[:, :, 0][mask].mean()),
            "deep_diag_r": float(deep_diag[:, :, 0][mask].mean()),
            "shallow_diag_g": float(shallow_diag[:, :, 1][mask].mean()),
            "deep_diag_g": float(deep_diag[:, :, 1][mask].mean()),
        }
        failures = []
        try:
            require_range("shallow changed", metrics["shallow_changed"],
                          minimum=CHANGED_MIN)
            require_range("deep changed", metrics["deep_changed"],
                          minimum=CHANGED_MIN)
            require_range("shallow luma", metrics["shallow_luma"],
                          minimum=metrics["deep_luma"] + LUMA_MIN)
            require_range("deep delta", metrics["shallow_delta"],
                          minimum=metrics["deep_delta"] + DELTA_MIN)
            if metrics["zero_max"] != 0.0:
                raise RuntimeError(
                    f"density-zero fallback is not exact: "
                    f"{metrics['zero_max']}")
            if metrics["missing_max"] != 0.0:
                raise RuntimeError(
                    f"missing-depth fallback is not exact: "
                    f"{metrics['missing_max']}")
            if metrics["repeat_max"] != 0.0:
                raise RuntimeError(
                    f"depth-tint repeat is not exact: {metrics['repeat_max']}")
            require_range(
                "diagnostic shallow factor",
                metrics["shallow_diag_r"],
                minimum=metrics["deep_diag_r"] + DIAG_SEPARATION)
            require_range(
                "diagnostic deep column",
                metrics["deep_diag_g"],
                minimum=metrics["shallow_diag_g"] + DIAG_SEPARATION)
        except RuntimeError as error:
            failures.append(str(error))
        (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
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
                print(f"WATER_DEPTH_TINT_CHECK: FAIL — {message}",
                      file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    print("WATER_DEPTH_TINT_CHECK: PASS "
          f"shallow={metrics['shallow_luma']:.1f} "
          f"deep={metrics['deep_luma']:.1f} "
          f"delta={metrics['shallow_delta']:.2f}/{metrics['deep_delta']:.2f} "
          "zero/missing/repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"WATER_DEPTH_TINT_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"WATER_DEPTH_TINT_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
