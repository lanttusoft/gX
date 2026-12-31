#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: bounded shallow-pool gate. The authored poolHalfSize controls a square
#   full-water extent; the 2-unit edge fade extends outward. A CPU projection
#   of the water plane gives the inside/outside masks, so the gate checks the
#   known-answer boundary instead of only comparing screenshots.
"""Check authored pool bounds, edge transparency and SSR footprint."""

from concurrent.futures import ThreadPoolExecutor
import argparse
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
from water_refraction_check import scene


OUT = audit.SCRATCH / "water_pool_check"
POOL_HALF = 6.0
POOL_MARGIN = 2.0
CORE_HALF = POOL_HALF - POOL_MARGIN
OUTSIDE_MIN = 20000
RESIDUAL_MAX = 2000
INSIDE_MIN = 200000
#ai: HDR SSR can move a few reflection samples at the projected core boundary;
#    the pool-extent invariant is about the water surface, not bit-identical
#    reflection noise. Keep this far below a visible region.
CORE_CHANGED_MAX = 32
TRACE_RE = re.compile(
    r"WATER_RIPPLE_TRACE: count=(\d+) heightScale=([0-9.]+) "
    r"heightAbsSum=([0-9.]+)")
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", "GX_DOCK_",
    "GX_GLASS_", "GX_HDRDUMP_", "GX_LOG_", "GX_PHYSICS_", "GX_SCRIPT_",
    "GX_SKY_", "GX_SSR_", "GX_SYNTH_", "GX_TEXTWRITER_", "GX_THEME_",
    "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_REFLECTION_DEBUG", "GX_RAW_OUTPUT",
    "GX_RUN_TESTS", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
CAPTURE_CASES = (
    ("default", (20.0, True), {}),
    ("small", (POOL_HALF, True), {}),
    ("none", (20.0, False), {}),
    ("repeat", (POOL_HALF, True), {}),
    ("steps", (POOL_HALF, True), {"footsteps": True}),
    ("outside", (POOL_HALF, True),
     {"footsteps": True, "outside_step": True}),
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


def fixture(half, water=True):
    document = copy.deepcopy(scene())
    document["state"].update({
        "ENABLE_WATER": water,
        "ENABLE_SHADOWS": False,
        "ENABLE_POINT_SHADOWS": False,
        "ENABLE_SSR": True,
        "ENABLE_SSAO": False,
        "ENABLE_BLOOM": False,
        "ENABLE_TAA": False,
        "ENABLE_FXAA": False,
        "ENABLE_AGX_TONEMAP": False,
    })
    document["water"].update({
        "poolHalfSize": half,
        "waveCount": 0,
        "waveAmplitudes": [0.0] * 6,
        "waveSteepness": [0.0] * 6,
        "automaticRipples": False,
        "normalMapPath": "",
        "normalMapStrength": 0.0,
        "proceduralNormalStrength": 0.0,
        "normalMapScroll": [0.0, 0.0],
        "rippleHeightScale": 0.0,
    })
    return document


def camera():
    return scene()["camera"]


def capture(out, tag, preset, binary, hooks, width=1024, height=768):
    directory = out / tag
    directory.mkdir()
    source = directory / "input.json"
    source.write_text(json.dumps(preset))
    env = scenario_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_DOCK_TRACE": "1",
        "GX_GFX_PRESET_LOAD": str(source),
        **hooks,
    })
    run = audit.run_scene(
        "--gfx", env, binary=binary, width=width, height=height, fps=None,
        frames=30, shot_frame=30, screenshot_dir=directory,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(run.stdout or "")
    (directory / "renderer.log").write_text(log)
    if "GL_INVALID_OPERATION" in log:
        raise RuntimeError("water draw reported GL_INVALID_OPERATION")
    image = np.asarray(
        Image.open(audit.newest_shot(directory)).convert("RGB"),
        dtype=np.float32)
    x, y, width, height = audit.dock_viewport(
        log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], log


def capture_case(run, tag, half, water, binary, footsteps=False,
                 outside_step=False):
    document = fixture(half, water)
    source = run / f"{tag}.json"
    source.write_text(json.dumps(document))
    hooks = {"GX_GFX_PRESET_LOAD": str(source)}
    if footsteps:
        hooks.update({
            "GX_AI_INPUT": "0.2 key 295 1",
            "GX_WATER_RIPPLE_TEST": "1",
            "GX_WATER_RIPPLE_TRACE": "1",
            "GX_WATER_RIPPLE_TEST_AMP": "0.06",
        })
    if outside_step:
        hooks["GX_WATER_RIPPLE_TEST_OUTSIDE"] = "1"
    image, log = capture(run, tag, document, binary, hooks)
    (run / f"{tag}.log").write_text(log)
    return image, log


def pool_mask(shape, half, plane_y, camera_data):
    height, width = shape[:2]
    position = np.array(camera_data["position"], dtype=np.float64)
    target = np.array(camera_data["target"], dtype=np.float64)
    up = np.array(camera_data["up"], dtype=np.float64)
    forward = target - position
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    screen_up = np.cross(right, forward)
    yy, xx = np.indices((height, width))
    ndc_x = 2.0 * (xx + 0.5) / width - 1.0
    ndc_y = 1.0 - 2.0 * (yy + 0.5) / height
    tangent = math.tan(math.radians(camera_data["fovy"]) / 2.0)
    aspect = width / height
    direction = (forward[None, None, :]
                 + right[None, None, :] * (ndc_x * tangent * aspect)[..., None]
                 + screen_up[None, None, :] * (ndc_y * tangent)[..., None])
    distance = (plane_y - position[1]) / direction[..., 1]
    point = position[None, None, :] + distance[..., None] * direction
    return ((distance > 0.0)
            & (np.abs(point[..., 0]) <= half)
            & (np.abs(point[..., 2]) <= half))


def compare_masked(first, second, mask):
    if first.shape != second.shape:
        raise RuntimeError(f"capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second).max(axis=2)
    changed = delta > 2.0
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "changed_2": int(changed.sum()),
        "inside_changed": int((changed & mask).sum()),
        "outside_changed": int((changed & ~mask).sum()),
    }


def parse_trace(log):
    match = TRACE_RE.search(log)
    if not match:
        raise RuntimeError("missing WATER_RIPPLE_TRACE")
    return {
        "count": int(match.group(1)),
        "height_scale": float(match.group(2)),
        "height_abs_sum": float(match.group(3)),
    }


def require_exact(label, metrics):
    if metrics["max"] != 0.0 or metrics["changed_2"] != 0:
        raise RuntimeError(f"{label}: not exact: {metrics}")


def require_stable_inside(label, metrics):
    if metrics["inside_changed"] > CORE_CHANGED_MAX:
        raise RuntimeError(
            f"{label}: interior changed beyond tolerance: {metrics} "
            f"(max {CORE_CHANGED_MAX})")


def require_range(label, value, minimum=None, maximum=None):
    if minimum is not None and value < minimum:
        raise RuntimeError(f"{label}: too small: {value} < {minimum}")
    if maximum is not None and value > maximum:
        raise RuntimeError(f"{label}: too large: {value} > {maximum}")


def source_checks():
    header = (audit.ROOT / "src/renderer/water.h").read_text()
    water = (audit.ROOT / "src/renderer/water.c").read_text()
    schema = (audit.ROOT / "src/renderer/gfx/schema.c").read_text()
    vertex = (audit.ROOT / "resources/shader/water.vert").read_text()
    fragment = (audit.ROOT / "resources/shader/water.frag").read_text()
    ssr = (audit.ROOT / "resources/shader/gfx_ssr.frag").read_text()
    ssr_header = (audit.ROOT / "src/renderer/gfx/ssr.h").read_text()
    update = (audit.ROOT / "src/renderer/gfx/update.c").read_text()
    draw = (audit.ROOT / "src/renderer/gfx/draw.c").read_text()
    panel = (audit.ROOT / "src/tools/gfx/water_panel.cpp").read_text()
    required = (
        (header, "GX_WATER_POOL_HALF_SIZE_DEFAULT"),
        (header, "gX_F32 poolHalfSize"),
        (header, "gX_RendererWater_Contains"),
        (water, "water->poolHalfSize = GX_WATER_POOL_HALF_SIZE_DEFAULT"),
        (water, "shader_poolHalfSizeLoc"),
        (water, "gX_RendererWater_Contains(water, x, z)"),
        (water, "GX_WATER_RIPPLE_TEST_OUTSIDE"),
        (schema, 'GX_SCHEMA_F32("poolHalfSize"'),
        (vertex, "uniform float poolHalfSize"),
        (vertex, "float halfSize = poolHalfSize"),
        (fragment, "uniform float poolHalfSize"),
        (fragment, "float halfSize = poolHalfSize"),
        (ssr, "uniform float waterHalfSize"),
        (ssr, "uniform vec2 waterCenter"),
        (ssr, "abs(worldPos.x - waterCenter.x) <= waterHalfSize"),
        (ssr_header, "waterHalfSizeLoc"),
        (ssr_header, "waterCenterLoc"),
        (update, '"waterHalfSize"'),
        (update, '"waterCenter"'),
        (draw, "GX_WATER_POOL_EDGE_MARGIN"),
        (draw, "gfx->ssr.waterCenterLoc"),
        (panel, "pool half size"),
    )
    missing = [item for source, item in required if item not in source]
    if missing:
        raise RuntimeError(f"pool source wiring missing: {missing}")


def capture_cases(run, binary):
    scenarios = ScenarioPool()
    failed = False
    submitted = []
    pending_error = None
    try:
        for tag, args, kwargs in CAPTURE_CASES:
            try:
                scenarios.submit(
                    tag, capture_case, run, tag, *args, binary, **kwargs)
                submitted.append(tag)
            except Exception as error:
                pending_error = error
                break
        results = {}
        for tag in submitted:
            results[tag] = scenarios.result(tag)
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
                print(f"WATER_POOL_CHECK: FAIL — {message}",
                      file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    return results


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    source_checks()
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    results = capture_cases(run, binary)
    default, _ = results["default"]
    small, _ = results["small"]
    none, _ = results["none"]
    repeat, _ = results["repeat"]
    steps, steps_log = results["steps"]
    outside, outside_log = results["outside"]

    camera_data = camera()
    plane_y = fixture(POOL_HALF)["water"]["planeHeight"]
    outside_mask = pool_mask(
        small.shape, POOL_HALF + POOL_MARGIN, plane_y, camera_data)
    core_mask = pool_mask(small.shape, CORE_HALF, plane_y, camera_data)
    steps_trace = parse_trace(steps_log)
    outside_trace = parse_trace(outside_log)
    metrics = {
        "small_vs_default_outside": compare_masked(
            small, default, outside_mask),
        "small_vs_none_outside": compare_masked(
            small, none, outside_mask),
        "small_vs_none_inside": compare_masked(
            small, none, outside_mask),
        "default_vs_none_outside": compare_masked(
            default, none, outside_mask),
        "small_vs_default_core": compare_masked(
            small, default, core_mask),
        "repeat": compare_masked(small, repeat, outside_mask),
        "footstep_count": steps_trace["count"],
        "outside_step_count": outside_trace["count"],
        "outside_step_vs_steps": compare_masked(steps, outside, outside_mask),
    }
    failures = []
    try:
        require_range(
            "small_vs_default outside change",
            metrics["small_vs_default_outside"]["outside_changed"],
            minimum=OUTSIDE_MIN)
        require_range(
            "default_vs_none outside change",
            metrics["default_vs_none_outside"]["outside_changed"],
            minimum=OUTSIDE_MIN)
        require_range(
            "small_vs_none outside residual",
            metrics["small_vs_none_outside"]["outside_changed"],
            maximum=RESIDUAL_MAX)
        require_range(
            "small_vs_none inside change",
            metrics["small_vs_none_inside"]["inside_changed"],
            minimum=INSIDE_MIN)
        require_stable_inside("small_vs_default core",
                              metrics["small_vs_default_core"])
        require_exact("repeat", metrics["repeat"])
        if steps_trace["count"] < 3:
            raise RuntimeError(
                f"footstep fixture spawned too few ripples: {steps_trace}")
        if outside_trace["count"] != steps_trace["count"]:
            raise RuntimeError(
                "outside footstep was not rejected: "
                f"{outside_trace} vs {steps_trace}")
        require_exact("outside footstep", metrics["outside_step_vs_steps"])
    except RuntimeError as error:
        failures.append(str(error))
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("WATER_POOL_CHECK: PASS "
          f"outside={metrics['small_vs_default_outside']['outside_changed']} px "
          f"residual={metrics['small_vs_none_outside']['outside_changed']} px "
          f"inside={metrics['small_vs_none_inside']['inside_changed']} px "
          f"core={metrics['small_vs_default_core']['inside_changed']} px "
          f"(tol {CORE_CHANGED_MAX}) repeat=exact outside-step=rejected")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"WATER_POOL_CHECK: missing binary {args.binary}", file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"WATER_POOL_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
