#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: live validation for the generated water normal fixtures. Scroll must
#   change the water, ripple and wave maps must differ, zero normal strength
#   must match the no-map control exactly, and a repeated capture must be
#   byte-identical.
"""Check generated water normals through the live water renderer."""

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


OUT = audit.SCRATCH / "water_fixture_check"
RIPPLE = "resources/texture/test/water_ripple_normal.png"
WAVE = "resources/texture/test/water_wave_normal.png"
SCROLL = [0.12, 0.08]
STRENGTH = 1.0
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
    ("ripple_stop", RIPPLE, [0.0, 0.0], STRENGTH),
    ("ripple_move", RIPPLE, SCROLL, STRENGTH),
    ("ripple_repeat", RIPPLE, SCROLL, STRENGTH),
    ("ripple_zero", RIPPLE, SCROLL, 0.0),
    ("wave_move", WAVE, SCROLL, STRENGTH),
    ("none_move", "", SCROLL, STRENGTH),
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
                executor.shutdown(wait=True, cancel_futures=cancel)
            except (KeyboardInterrupt, SystemExit) as error:
                if interrupted is None:
                    interrupted = error
                cancel = True
                continue
            break
        self._executor = None
        if interrupted is not None:
            raise interrupted

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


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
    (directory / "renderer.log").write_text(
        log, encoding="utf-8")
    if "GL_INVALID_OPERATION" in log:
        raise RuntimeError("water draw reported GL_INVALID_OPERATION")
    image = np.asarray(
        Image.open(audit.newest_shot(directory)).convert("RGB"),
        dtype=np.float32)
    x, y, width, height = audit.dock_viewport(
        log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], log


def fixture(normal_path, scroll, strength):
    document = copy.deepcopy(scene())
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
        "ENABLE_WATER": True,
    })
    document["water"].update({
        "normalMapPath": normal_path,
        "normalMapStrength": strength,
        "normalMapScale": [6.0, 6.0],
        "normalMapScroll": scroll,
        "proceduralNormalStrength": 0.0,
        "proceduralNormalScale": 1.0,
        "automaticRipples": False,
        "waveCount": 0,
        "waveAmplitudes": [0.0] * 6,
        "waveSteepness": [0.0] * 6,
    })
    return document


def capture_case(run, tag, normal_path, scroll, strength, binary):
    document = fixture(normal_path, scroll, strength)
    source = run / f"{tag}.json"
    source.write_text(json.dumps(document), encoding="utf-8")
    image, log = capture(run, tag, document, binary, {
        "GX_GFX_PRESET_LOAD": str(source),
        "GX_AI_INPUT": "0.2 key 295 1",
    })
    (run / f"{tag}.log").write_text(log, encoding="utf-8")
    return image


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(f"water capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "changed": int((delta.max(axis=2) > 0.0).sum()),
    }


def require_change(label, metrics):
    if metrics["max"] < 1.0 or metrics["changed"] < 1000:
        raise RuntimeError(f"{label}: map/scroll change too small: {metrics}")


def require_exact(label, metrics):
    if metrics["max"] != 0.0 or metrics["changed"] != 0:
        raise RuntimeError(f"{label}: control is not exact: {metrics}")


def capture_cases(run, binary):
    scenarios = None
    failed = False
    submitted = []
    pending_error = None
    images = {}
    try:
        scenarios = ScenarioPool()
        for tag, normal_path, scroll, strength in CAPTURE_CASES:
            try:
                scenarios.submit(
                    tag, capture_case, run, tag, normal_path, scroll,
                    strength, binary)
                submitted.append(tag)
            except Exception as error:
                pending_error = error
                break
        for tag in submitted:
            images[tag] = scenarios.result(tag)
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
                print(f"WATER_FIXTURE_CHECK: FAIL — {message}",
                      file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    return images


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    images = capture_cases(run, binary)
    metrics = {
        "scroll": compare(images["ripple_move"], images["ripple_stop"]),
        "map_identity": compare(images["ripple_move"], images["wave_move"]),
        "map_vs_none": compare(images["ripple_move"], images["none_move"]),
        "zero_vs_none": compare(images["ripple_zero"], images["none_move"]),
        "repeat": compare(images["ripple_move"], images["ripple_repeat"]),
    }
    failures = []
    for label in ("scroll", "map_identity", "map_vs_none"):
        try:
            require_change(label, metrics[label])
        except RuntimeError as error:
            failures.append(str(error))
    for label in ("zero_vs_none", "repeat"):
        try:
            require_exact(label, metrics[label])
        except RuntimeError as error:
            failures.append(str(error))
    (run / "report.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("WATER_FIXTURE_CHECK: PASS "
          f"scroll={metrics['scroll']['changed']} px "
          f"map-delta={metrics['map_identity']['changed']} px "
          f"zero/repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"WATER_FIXTURE_CHECK: missing binary {args.binary}", file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"WATER_FIXTURE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
