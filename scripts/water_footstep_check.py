#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: shallow-pool footstep ripple gate. The water surface is forced flat
#   (waveCount 0, automatic rain off) and rippleHeightScale decides whether the
#   deterministic footstep field moves geometry; normal rings must remain at 0.
"""Check normal-only and height-scaled footstep ripples on flat water."""

from concurrent.futures import ThreadPoolExecutor, wait as wait_for_futures
import argparse
import copy
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit
from water_refraction_check import scene


OUT = audit.SCRATCH / "water_footstep_check"
TRACE_RE = re.compile(
    r"WATER_RIPPLE_TRACE: count=(\d+) heightScale=([0-9.]+) "
    r"heightAbsSum=([0-9.]+)")
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", "GX_DOCK_",
    "GX_GLASS_", "GX_HDRDUMP_", "GX_LED_", "GX_LOG_",
    "GX_MATERIAL_DEBUG_", "GX_PHYSICS_", "GX_SCRIPT_", "GX_SKY_",
    "GX_SSR_", "GX_SYNTH_", "GX_TEXTURE_", "GX_TEXTWRITER_", "GX_THEME_",
    "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_REFLECTION_DEBUG", "GX_RAW_OUTPUT",
    "GX_RUN_TESTS", "GX_NO_TEXTURE_DDS", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
CAPTURE_CASES = (
    ("off", 0.0, False),
    ("normal", 0.0, True),
    ("height", 1.0, True),
    ("repeat", 0.0, True),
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
        executor = self._executor
        interrupted = None
        while True:
            try:
                if cancel:
                    for future in self._futures.values():
                        future.cancel()
                pending = [
                    future for future in self._futures.values()
                    if not future.cancelled() and not future.done()
                ]
                if pending:
                    wait_for_futures(pending)
                    continue
                executor.shutdown(wait=True, cancel_futures=cancel)
                break
            except (KeyboardInterrupt, SystemExit) as error:
                if interrupted is None:
                    interrupted = error
                cancel = True
        self._executor = None
        if interrupted is not None:
            raise interrupted

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


def fixture(height_scale):
    document = copy.deepcopy(scene())
    document["state"].update({
        "ENABLE_WATER": True,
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
        "waveCount": 0,
        "waveAmplitudes": [0.0] * 6,
        "waveSteepness": [0.0] * 6,
        "automaticRipples": False,
        "normalMapPath": "",
        "normalMapStrength": 0.0,
        "proceduralNormalStrength": 0.0,
        "normalMapScroll": [0.0, 0.0],
        "rippleHeightScale": height_scale,
    })
    return document


def capture(out, tag, preset, binary, hooks, width=1024, height=768):
    directory = out / tag
    directory.mkdir()
    source = directory / "input.json"
    source.write_text(json.dumps(preset), encoding="utf-8")
    environment = scenario_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_DOCK_TRACE": "1",
        "GX_GFX_PRESET_LOAD": str(source),
        **hooks,
    })
    run = audit.run_scene(
        "--gfx", environment, binary=binary, width=width, height=height,
        fps=None, frames=30, shot_frame=30, screenshot_dir=directory,
        extra_args=("--gfx-editor",))
    log = audit.strip_ansi(run.stdout or "")
    (directory / "renderer.log").write_text(log, encoding="utf-8")
    if "GL_INVALID_OPERATION" in log:
        raise RuntimeError("water draw reported GL_INVALID_OPERATION")
    image = np.asarray(
        Image.open(audit.newest_shot(directory)).convert("RGB"),
        dtype=np.float32)
    x, y, width, height = audit.dock_viewport(
        log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], log


def capture_case(run, tag, height_scale, footsteps, binary):
    document = fixture(height_scale)
    source = run / f"{tag}.json"
    source.write_text(json.dumps(document), encoding="utf-8")
    hooks = {
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_AI_INPUT": "0.2 key 295 1",
    }
    if footsteps:
        hooks.update({
            "GX_WATER_RIPPLE_TEST": "1",
            "GX_WATER_RIPPLE_TRACE": "1",
            "GX_WATER_RIPPLE_TEST_AMP": "0.06",
        })
    image, log = capture(run, tag, document, binary, hooks)
    (run / f"{tag}.log").write_text(log, encoding="utf-8")
    return image, log


def parse_trace(log):
    match = TRACE_RE.search(log)
    if not match:
        raise RuntimeError("missing WATER_RIPPLE_TRACE")
    return {
        "count": int(match.group(1)),
        "height_scale": float(match.group(2)),
        "height_abs_sum": float(match.group(3)),
    }


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(
            f"capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "changed_2": int((delta.max(axis=2) > 2.0).sum()),
    }


def require_change(label, metrics, changed):
    if metrics["max"] < 1.0 or metrics["changed_2"] < changed:
        raise RuntimeError(f"{label}: ripple change too small: {metrics}")


def require_exact(label, metrics):
    if metrics["max"] != 0.0 or metrics["changed_2"] != 0:
        raise RuntimeError(f"{label}: repeat is not exact: {metrics}")


def require_flat_trace(trace):
    if trace["count"] < 3:
        raise RuntimeError(f"flat trace: expected at least 3 footsteps: {trace}")
    if trace["height_scale"] != 0.0 or trace["height_abs_sum"] > 1e-7:
        raise RuntimeError(f"flat trace: surface height is not flat: {trace}")


def require_height_trace(trace):
    if trace["height_scale"] != 1.0 or trace["height_abs_sum"] < 0.05:
        raise RuntimeError(
            f"height trace: missing ripple displacement: {trace}")


def source_checks():
    vertex = (audit.ROOT / "resources/shader/water.vert").read_text(
        encoding="utf-8")
    ssr = (audit.ROOT / "resources/shader/gfx_ssr.frag").read_text(
        encoding="utf-8")
    water = (audit.ROOT / "src/renderer/water.c").read_text(
        encoding="utf-8")
    header = (audit.ROOT / "src/renderer/water.h").read_text(
        encoding="utf-8")
    schema = (audit.ROOT / "src/renderer/gfx/schema.c").read_text(
        encoding="utf-8")
    required = (
        (vertex, "uniform float rippleHeightScale"),
        (vertex, "rippleAmp[i] * rippleHeightScale"),
        (ssr, "uniform float waterRippleHeightScale"),
        (water, "water->rippleAmp[i] * water->rippleHeightScale"),
        (water, "gX_RendererWater_SpawnFootstepRipple"),
        (header, "SpawnFootstepRipple"),
        (schema, "rippleHeightScale"),
    )
    missing = [item for source, item in required if item not in source]
    if missing:
        raise RuntimeError(f"ripple source wiring missing: {missing}")


def capture_cases(run, binary):
    scenarios = None
    failed = False
    submitted = []
    pending_error = None
    cases = {}
    try:
        scenarios = ScenarioPool()
        for tag, height_scale, footsteps in CAPTURE_CASES:
            try:
                scenarios.submit(
                    tag, capture_case, run, tag, height_scale, footsteps,
                    binary)
                submitted.append(tag)
            except Exception as error:
                pending_error = error
                break
        for tag in submitted:
            cases[tag] = scenarios.result(tag)
        if pending_error is not None:
            raise pending_error
    except BaseException:
        failed = True
        raise
    finally:
        try:
            if scenarios is not None:
                scenarios.close(cancel=failed)
        except Exception as error:
            message = str(error) or type(error).__name__
            if failed:
                print(f"WATER_FOOTSTEP_CHECK: FAIL — {message}",
                      file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    return cases


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    source_checks()
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    cases = capture_cases(run, binary)
    off = cases["off"][0]
    normal, normal_log = cases["normal"]
    height, height_log = cases["height"]
    repeat = cases["repeat"][0]
    normal_trace = parse_trace(normal_log)
    height_trace = parse_trace(height_log)
    metrics = {
        "normal_vs_off": compare(normal, off),
        "height_vs_normal": compare(height, normal),
        "repeat": compare(normal, repeat),
    }
    failures = []
    try:
        require_change("normal_vs_off", metrics["normal_vs_off"], 1000)
        require_change("height_vs_normal", metrics["height_vs_normal"], 500)
        require_exact("repeat", metrics["repeat"])
        require_flat_trace(normal_trace)
        require_height_trace(height_trace)
    except RuntimeError as error:
        failures.append(str(error))
    (run / "report.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("WATER_FOOTSTEP_CHECK: PASS "
          f"normal={metrics['normal_vs_off']['changed_2']} px "
          f"height-delta={metrics['height_vs_normal']['changed_2']} px "
          f"flat={normal_trace['height_abs_sum']:.6f} "
          f"height={height_trace['height_abs_sum']:.3f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"WATER_FOOTSTEP_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"WATER_FOOTSTEP_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
