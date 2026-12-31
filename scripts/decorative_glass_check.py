#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: live cellular decorative-glass A/B. The refractive sphere receives the
#   generated color map through the injected albedo slot and the normal map
#   through the texture heap; the control and cross-comparisons prove both
#   maps reach the surface without a generic refraction change.
"""Check cellular decorative-glass color/normal maps through the live renderer."""

from concurrent.futures import ThreadPoolExecutor, wait as wait_for_futures
import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile

import numpy as np
from PIL import Image

import audit_common as audit
from glass_refraction_check import fixture as glass_fixture


OUT = audit.SCRATCH / "decorative_glass_check"
COLOR = "resources/texture/test/decorative_glass_color.png"
NORMAL = "resources/texture/test/decorative_glass_normal.png"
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
    ("none", None, None),
    ("color", COLOR, None),
    ("normal", None, NORMAL),
    ("both", COLOR, NORMAL),
    ("repeat", COLOR, NORMAL),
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


def fixture(color_path, normal_path):
    document, index = glass_fixture()
    document = copy.deepcopy(document)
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
    })
    model = document["models"][index]
    model["useTextures"] = True
    model["textureID"] = [-1] * 8
    model["texturePurpose"] = [-1] * 8
    textures = []
    if color_path:
        textures.append({"path": color_path})
        model["textureID"][0] = len(textures) - 1
        model["texturePurpose"][0] = 0
    if normal_path:
        textures.append({"path": normal_path})
        model["params"]["injectedNormalMapID"] = len(textures) - 1
    else:
        model["params"]["injectedNormalMapID"] = -1
    document["textures"] = textures
    model["params"].update({
        "normalMapFactor": 1.0,
        "normalMapScale": [6.0, 6.0],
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


def capture_case(run, tag, color_path, normal_path, binary):
    document = fixture(color_path, normal_path)
    image, log = capture(run, tag, document, binary, {
        "GX_AI_INPUT": "0.2 key 295 1",
    })
    (run / f"{tag}.log").write_text(log, encoding="utf-8")
    return image


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(
            f"glass capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "changed_2": int((delta.max(axis=2) > 2.0).sum()),
    }


def require_change(label, metrics, changed):
    if metrics["max"] < 1.0 or metrics["changed_2"] < changed:
        raise RuntimeError(f"{label}: glass map effect too small: {metrics}")


def require_exact(label, metrics):
    if metrics["max"] != 0.0 or metrics["changed_2"] != 0:
        raise RuntimeError(f"{label}: repeat is not exact: {metrics}")


def capture_cases(run, binary):
    scenarios = None
    failed = False
    submitted = []
    pending_error = None
    cases = {}
    try:
        scenarios = ScenarioPool()
        for tag, color_path, normal_path in CAPTURE_CASES:
            try:
                scenarios.submit(
                    tag, capture_case, run, tag, color_path, normal_path,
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
                print(f"DECORATIVE_GLASS_CHECK: FAIL — {message}",
                      file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    return cases


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    cases = capture_cases(run, binary)
    metrics = {
        "color_vs_none": compare(cases["color"], cases["none"]),
        "normal_vs_none": compare(cases["normal"], cases["none"]),
        "both_vs_color": compare(cases["both"], cases["color"]),
        "both_vs_normal": compare(cases["both"], cases["normal"]),
        "repeat": compare(cases["both"], cases["repeat"]),
    }
    failures = []
    try:
        require_change("color_vs_none", metrics["color_vs_none"], 1000)
        require_change("normal_vs_none", metrics["normal_vs_none"], 1000)
        require_change("both_vs_color", metrics["both_vs_color"], 1000)
        require_change("both_vs_normal", metrics["both_vs_normal"], 1000)
        require_exact("repeat", metrics["repeat"])
    except RuntimeError as error:
        failures.append(str(error))
    (run / "report.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("DECORATIVE_GLASS_CHECK: PASS "
          f"color={metrics['color_vs_none']['changed_2']} px "
          f"normal={metrics['normal_vs_none']['changed_2']} px "
          f"both-vs-color={metrics['both_vs_color']['changed_2']} px "
          f"both-vs-normal={metrics['both_vs_normal']['changed_2']} px "
          "repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=audit.BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"DECORATIVE_GLASS_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"DECORATIVE_GLASS_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
