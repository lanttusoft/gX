#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I093 LED cluster LOD gate. Eight close warm point lights collapse to
#   one transient shading light; chromatic/extent splits stay separate, shadow
#   and cookie owners are never merged, and grouping off restores authored
#   shading. The image bound proves the one-light approximation stays close.

from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
PRESET = ROOT / "resources" / "tools" / "gfx_led_cluster_lab.json"
WIDTH = 960
HEIGHT = 720
FRAME = 60
TRACE_RE = re.compile(
    r"LED_CLUSTER: enabled=(\d+) authored=(\d+) shading=(\d+) "
    r"clusters=(\d+) merged=(\d+) span=(\d+)")
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", "GX_DOCK_",
    "GX_GLASS_", "GX_HDRDUMP_", "GX_LED_", "GX_LOG_",
    "GX_MATERIAL_DEBUG_", "GX_PHYSICS_", "GX_SCRIPT_", "GX_SKY_",
    "GX_SSR_", "GX_SYNTH_", "GX_TEXTWRITER_", "GX_THEME_", "GX_WATER_",
    "GX_WAVETABLE_",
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
    ("one", None, None),
    ("off", None, {"GX_T_LEDCLUSTER": "0"}),
    ("color", "color", None),
    ("extent", "extent", None),
    ("cookie", "cookie", None),
    ("repeat", None, None),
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


def mutate(document, kind):
    document = copy.deepcopy(document)
    lights = document["lights"]
    if kind == "color":
        for index, light in enumerate(lights):
            light["color"] = ([255, 120, 90, 255] if index < 4
                              else [90, 170, 255, 255])
    elif kind == "extent":
        for index, light in enumerate(lights):
            light["pos"][0] += -3.5 if index < 4 else 3.5
    elif kind == "cookie":
        lights[0]["cookieEnabled"] = True
    return document


def capture(root, tag, document, extra=None):
    directory = root / tag
    directory.mkdir(exist_ok=True)
    preset = root / f"{tag}.json"
    preset.write_text(json.dumps(document))
    environment = scenario_env({
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_FIXED_DT": "0.0166666667",
        "GX_LED_CLUSTER_TRACE": "1",
        "GX_GFX_PANEL_SCENE": "0",
        "GX_GFX_PANEL_INSPECTOR": "0",
        "GX_GFX_PANEL_LABS": "0",
        "GX_GFX_PANEL_ASSET": "0",
        "GX_GFX_PANEL_FOOTER": "0",
    })
    if extra:
        environment.update(extra)
    result = audit.run_scene(
        "--gfx", environment, width=WIDTH, height=HEIGHT, fps=None,
        frames=FRAME, shot_frame=FRAME - 5, screenshot_dir=directory,
        timeout=180, check=True, extra_args=("--gfx-editor",))
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: screenshot missing")
    image = audit.load_rgb(shot)
    log = audit.strip_ansi(result.stdout or "")
    matches = TRACE_RE.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: LED_CLUSTER trace missing")
    values = [int(value) for value in matches[-1]]
    trace = dict(zip(("enabled", "authored", "shading", "clusters",
                      "merged", "span"), values))
    return image, trace, log


def sane(tag, image):
    if float(image.mean()) < 5.0 or float(image.std()) < 5.0:
        raise RuntimeError(f"{tag}: blank/flat frame")


def require_trace(tag, trace, **expected):
    for key, value in expected.items():
        if trace[key] != value:
            raise RuntimeError(
                f"{tag}: {key} {trace[key]} != {value} ({trace})")


def image_delta(first, second):
    diff = np.abs(first.astype(np.float32) - second.astype(np.float32))
    return float(diff.mean()), float((diff > 10.0).any(axis=2).mean())


def capture_cases(root, source):
    scenarios = ScenarioPool()
    failed = False
    submitted = []
    pending_error = None
    try:
        for tag, kind, extra in CAPTURE_CASES:
            try:
                document = source if kind is None else mutate(source, kind)
                scenarios.submit(tag, capture, root, tag, document, extra)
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
                print(f"LED_CLUSTER_CHECK: FAIL — {message}",
                      file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    return results


def main():
    if not audit.BIN.is_file():
        print("LED_CLUSTER_CHECK: missing binary", file=sys.stderr)
        return 1
    try:
        source = json.loads(PRESET.read_text())
        with tempfile.TemporaryDirectory(prefix="led_cluster_",
                                         dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            with audit.settings_preserved():
                captures = capture_cases(root, source)
            one, one_trace, _ = captures["one"]
            off, off_trace, _ = captures["off"]
            color, color_trace, _ = captures["color"]
            extent, extent_trace, _ = captures["extent"]
            cookie, cookie_trace, _ = captures["cookie"]
            repeat, repeat_trace, _ = captures["repeat"]

            for tag, image in (("one", one), ("off", off), ("color", color),
                               ("extent", extent), ("cookie", cookie),
                               ("repeat", repeat)):
                sane(tag, image)

            require_trace("one", one_trace, enabled=1, authored=8,
                          shading=1, clusters=1, merged=8)
            require_trace("off", off_trace, enabled=0, authored=8,
                          shading=8, clusters=0, merged=0)
            require_trace("color", color_trace, enabled=1, authored=8,
                          shading=2, clusters=2, merged=8)
            require_trace("extent", extent_trace, enabled=1, authored=8,
                          shading=2, clusters=2, merged=8)
            require_trace("cookie", cookie_trace, enabled=1, authored=8,
                          shading=2, clusters=1, merged=7)
            require_trace("repeat", repeat_trace, enabled=1, authored=8,
                          shading=1, clusters=1, merged=8)

            if one_trace["shading"] > one_trace["authored"]:
                raise RuntimeError("cluster shading count exceeds authored count")
            if not np.array_equal(one, repeat):
                delta = image_delta(one, repeat)
                raise RuntimeError(
                    f"cluster capture is not deterministic: {delta}")

            off_mean, off_changed = image_delta(one, off)
            if not (0.01 <= off_mean <= 3.0) or off_changed > 0.10:
                raise RuntimeError(
                    "one-light approximation is not close: "
                    f"mean={off_mean:.3f}, changed={off_changed:.3%}")

            color_mean, color_changed = image_delta(one, color)
            if color_mean < 0.5 or color_changed < 0.01:
                raise RuntimeError(
                    "chromatic split did not change shading: "
                    f"mean={color_mean:.3f}, changed={color_changed:.3%}")

            extent_mean, extent_changed = image_delta(one, extent)
            if extent_mean < 1.0 or extent_changed < 0.05:
                raise RuntimeError(
                    "extent split did not change shading: "
                    f"mean={extent_mean:.3f}, changed={extent_changed:.3%}")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"LED_CLUSTER_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print("LED_CLUSTER_CHECK: PASS 8 lights -> 1 shade; color/extent split; "
          "cookie kept; grouping off restores 8; exact repeat")
    return 0


if __name__ == "__main__":
    sys.exit(main())
