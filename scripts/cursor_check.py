#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: cursor state machine gate. The cursor is either UI (visible/free)
#   or CAPTURED (hidden/locked); owners push with a priority and the scene
#   reset restores the scene default. The gate asserts:
#   - title = UI/scene
#   - GFX editor = UI/tool (the editor owns the pointer)
#   - host over a captured scene = UI/editor-host, then CAPTURED/scene on close
#   - physics free camera = CAPTURED/physics-freecam, UI/tool after Esc
#   - host over free camera = UI/editor-host wins over freecam; F9 leaving
#     closes the active Physics editor and returns to title UI/scene (GX-I297)
#   - automated runs never lock the OS pointer (applied hidden=0)
#   Traces are enabled with GX_CURSOR_TRACE=1.

from concurrent.futures import ThreadPoolExecutor
import re
import sys

import audit_common as audit


STATE_RE = re.compile(r"CURSOR: state=(UI|CAPTURED) owner=(\S+) depth=(\d+)")
APPLY_RE = re.compile(r"CURSOR: applied state=(UI|CAPTURED) hidden=(\d)")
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
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
TASKS = (
    ("physics-freecam", "--title", {
        "GX_TOOLS_OPEN": "physics",
        "GX_PHYSICS_FREECAM": "1",
        "GX_AI_INPUT": "2.0 key 256",
    }, 260),
    ("host-over-freecam", "--title", {
        "GX_EDITOR_HOST": "1",
        "GX_TOOLS_OPEN": "physics",
        "GX_PHYSICS_FREECAM": "1",
        "GX_AI_INPUT": "2.0 key 298",
    }, 240),
    ("host", "--gfx", {
        "GX_EDITOR_HOST": "1",
        "GX_EDITOR_WORKSPACE": "Default",
        "GX_AI_INPUT": "2.0 key 298",
    }, 220),
    ("gfx-editor", "--gfx-editor", {}, 90),
    ("title", "--title", {}, 40),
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


def run(tag, scene, extra, frames=200):
    overrides = {
        "GX_CURSOR_TRACE": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": str(frames),
        "GX_NO_SETTINGS_SAVE": "1",
    }
    overrides.update(extra)
    environment = scenario_env(overrides)
    result = audit.run_scene(scene, environment, width=1024, height=768,
        fps=None, frames=frames, timeout=180, check=False)
    return result.returncode, audit.strip_ansi(result.stdout or "")


def states(log):
    return [(state, owner, int(depth))
            for state, owner, depth in STATE_RE.findall(log)]


def last_state(log):
    rows = states(log)
    if not rows:
        raise RuntimeError("no cursor state trace")
    return rows[-1][:2]


def has_state(log, state, owner):
    return any(s == state and o == owner for s, o, _ in states(log))


def assert_automation_safe(log):
    applied = APPLY_RE.findall(log)
    if not applied:
        raise RuntimeError("missing cursor applied trace")
    for state, hidden in applied:
        if hidden != "0":
            raise RuntimeError(
                f"automated run locked the OS cursor ({state} hidden={hidden})")


def checks():
    scenarios = ScenarioPool()
    failed = False
    try:
        for tag, scene, extra, frames in TASKS:
            scenarios.submit(
                tag, run, tag, scene, extra, frames=frames)

        code, log = scenarios.result("title")
        if code != 0:
            raise RuntimeError(f"title run failed ({code})")
        if last_state(log) != ("UI", "scene"):
            raise RuntimeError(f"title cursor state {last_state(log)}")
        assert_automation_safe(log)

        code, log = scenarios.result("gfx-editor")
        if code != 0:
            raise RuntimeError(f"gfx editor run failed ({code})")
        if last_state(log) != ("UI", "tool"):
            raise RuntimeError(f"gfx editor cursor state {last_state(log)}")
        assert_automation_safe(log)

        code, log = scenarios.result("host")
        if code != 0:
            raise RuntimeError(f"host run failed ({code})")
        if not has_state(log, "UI", "editor-host"):
            raise RuntimeError("host never claimed the cursor")
        if last_state(log) != ("CAPTURED", "scene"):
            raise RuntimeError(f"host close cursor state {last_state(log)}")
        assert_automation_safe(log)

        code, log = scenarios.result("physics-freecam")
        if code != 0:
            raise RuntimeError(f"physics freecam run failed ({code})")
        if not has_state(log, "CAPTURED", "physics-freecam"):
            raise RuntimeError("free camera never captured the cursor")
        if last_state(log) != ("UI", "tool"):
            raise RuntimeError(f"freecam exit cursor state {last_state(log)}")
        assert_automation_safe(log)

        code, log = scenarios.result("host-over-freecam")
        if code != 0:
            raise RuntimeError(f"host/freecam run failed ({code})")
        if not has_state(log, "UI", "editor-host"):
            raise RuntimeError("host did not outrank the free camera")
        if not has_state(log, "CAPTURED", "physics-freecam"):
            raise RuntimeError("free camera did not claim the cursor first")
        if "Tools: runtime tools closed" not in log:
            raise RuntimeError("F9 did not close the active Physics editor")
        if last_state(log) != ("UI", "scene"):
            raise RuntimeError(
                f"host over freecam exit state {last_state(log)}")
        assert_automation_safe(log)
    except BaseException:
        failed = True
        raise
    finally:
        try:
            scenarios.close(cancel=failed)
        except Exception as error:
            message = str(error) or type(error).__name__
            if failed:
                print(f"CURSOR_CHECK: FAIL — {message}", file=sys.stderr)
            else:
                raise RuntimeError(message) from error


def main():
    if not audit.BIN.is_file():
        print("CURSOR_CHECK: FAIL — missing binary", file=sys.stderr)
        return 1
    try:
        checks()
    except (OSError, RuntimeError, ValueError) as error:
        print(f"CURSOR_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print("CURSOR_CHECK: PASS title/editor/host/freecam states, priorities "
          "and automated pointer safety")
    return 0


if __name__ == "__main__":
    sys.exit(main())
