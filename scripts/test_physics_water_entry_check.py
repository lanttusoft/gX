#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the physics water-entry bridge gate: parser,
#   source wiring, parallel capture orchestration, isolation and cleanup.
import ast
from concurrent.futures import ThreadPoolExecutor as RealThreadPoolExecutor
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np
from PIL import Image

import physics_water_entry_check as check


EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_REFLECTION_DEBUG", "GX_RAW_OUTPUT",
    "GX_RUN_TESTS", "GX_NO_TEXTURE_DDS", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_T_DDS_FORMAT_TRACE", "GX_T_DDS_MIP_FAIL",
    "GX_BG_TEST_EDIT", "GX_CUBEMAP_HDR_PREFIX", "GX_CURSOR_TRACE",
    "GX_DEBUG_CRASH_TEST", "GX_DOCK_DISABLE", "GX_GLASS_AMBIENT",
    "GX_HDRDUMP_FRAME", "GX_LED_CLUSTER_TRACE", "GX_LOG_FILE",
    "GX_MATERIAL_DEBUG_MODE", "GX_PHYSICS_FREECAM",
    "GX_SCRIPT_STATE", "GX_SCRIPT_DIR", "GX_SKY_TEST_SAVE",
    "GX_SSR_BOUNCES", "GX_SYNTH_TEST_SAVE", "GX_TEXTURE_PROBE",
    "GX_TEXTWRITER_TEST_EDIT", "GX_THEME_SAVE",
    "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_WAVETABLE_TEST_SAVE",
    "GX_GFX_PRESET_LOAD", "GX_AI_INPUT", "GX_EDITOR_HOST",
    "GX_PASS_DUMP",
)
EXPECTED_CASE_ORDER = ("first", "second", "off", "wader", "wader_repeat")
EXPECTED_CASES = (
    ("first", True, {}),
    ("second", True, {}),
    ("off", False, {}),
    ("wader", True, {"wader": True}),
    ("wader_repeat", True, {"wader": True}),
)
FIRST_LOG = (
    "PHYSICS_WATER_TRACE: entries=4 ripples=3 half=2.95 center=6.4,-2.4\n"
    "WATER_RIPPLE_TRACE: count=3 heightScale=0.250 heightAbsSum=1.500000\n")
OFF_LOG = (
    "PHYSICS_WATER_TRACE: entries=0 ripples=0 half=2.95 "
    "center=6.4,-2.4\n")
WADER_LOG = (
    "x\nPHYSICS_WADER_TRACE: steps=3 left=1 right=2 rejected=0 "
    "x=6.40 z=-1.67 yaw=0.00 model=1\n")
IMAGE_A = np.zeros((4, 4, 3), dtype=np.float32)
IMAGE_B = np.ones((4, 4, 3), dtype=np.float32)
IMAGE_C = np.full((4, 4, 3), 2.0, dtype=np.float32)
EXPECTED_GATE_SOURCE_DIGEST = (
    "c3d459cbade34d88c326703bfa64559ffafc4f11de892d59605bc7868c428e0a")


def normalize_node(node):
    if isinstance(node, ast.AST):
        fields = []
        for name, value in ast.iter_fields(node):
            if value is None:
                continue
            if isinstance(value, list) and not value:
                continue
            fields.append((name, normalize_node(value)))
        return (type(node).__name__, tuple(fields))
    if isinstance(node, list):
        return tuple(normalize_node(item) for item in node)
    if isinstance(node, (str, int, float, bool)) or node is None:
        return node
    return str(node)


def gate_source_digest(source):
    tree = ast.parse(source)
    parts = [normalize_node(node) for node in tree.body]
    encoded = json.dumps(
        parts, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def replace_in_function(source, name, old, new):
    if "." in name:
        cls, method = name.split(".", 1)
        cls_start = source.index(f"class {cls}:")
        start = source.index(f"    def {method}(", cls_start)
        candidates = [
            index for index in (
                source.find("\n    def ", start + 1),
                source.find("\ndef ", start + 1),
                source.find("\nclass ", start + 1),
            ) if index != -1]
        end = min(candidates) if candidates else len(source)
    else:
        start = source.index(f"def {name}(")
        next_start = source.find("\ndef ", start + 1)
        end = len(source) if next_start == -1 else next_start
    block = source[start:end]
    if old not in block:
        raise AssertionError(f"pattern not found in {name}: {old}")
    return source[:start] + block.replace(old, new, 1) + source[end:]


def valid_cases():
    return {
        "first": (IMAGE_A.copy(), FIRST_LOG),
        "second": (IMAGE_A.copy(), FIRST_LOG),
        "off": (IMAGE_B.copy(), OFF_LOG),
        "wader": (IMAGE_C.copy(), WADER_LOG),
        "wader_repeat": (IMAGE_C.copy(), WADER_LOG),
    }


def physics_log(entries=4, ripples=3, half=2.95, x=6.4, z=-2.4):
    return (
        f"PHYSICS_WATER_TRACE: entries={entries} ripples={ripples} "
        f"half={half} center={x},{z}\n")


def water_trace_log(count=3):
    return (
        f"WATER_RIPPLE_TRACE: count={count} heightScale=0.000 "
        "heightAbsSum=0.000000\n")


def wader_log(steps=3, left=1, right=2, rejected=0, x=6.4, z=-1.67,
              yaw=0.0, model=1):
    return (
        f"PHYSICS_WADER_TRACE: steps={steps} left={left} right={right} "
        f"rejected={rejected} x={x} z={z} yaw={yaw} model={model}\n")


class FakePool:
    def __init__(self, events=None, results=None, close_error=None,
                 submit_error=None):
        self.events = [] if events is None else events
        self.results = {} if results is None else results
        self.close_error = close_error
        self.submit_error = submit_error
        self.submissions = []
        self.submitted = {}
        self.result_keys = []
        self.closed = []

    def submit(self, key, function, *args, **kwargs):
        if key in self.submitted:
            raise ValueError(f"duplicate scenario key: {key}")
        if key == self.submit_error:
            self.events.append(("submit-error", key))
            raise RuntimeError("injected submit failure")
        self.submissions.append((key, function, args, kwargs))
        self.submitted[key] = (function, args, kwargs)
        self.events.append(("submit", key))

    def result(self, key):
        if key not in self.submitted:
            raise KeyError(f"unknown scenario key: {key}")
        self.result_keys.append(key)
        self.events.append(("result", key))
        if key not in self.results:
            raise KeyError(f"missing fake result: {key}")
        value = self.results[key]
        if isinstance(value, BaseException):
            raise value
        return value

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.close_error is not None:
            raise self.close_error


class TraceTests(unittest.TestCase):
    def test_parse_physics(self):
        log = ("x\nPHYSICS_WATER_TRACE: entries=3 ripples=3 half=2.95 "
               "center=6.4,-2.4\n")
        trace = check.parse_physics(log)
        self.assertEqual(trace, {
            "entries": 3, "ripples": 3, "half": 2.95,
            "center_x": 6.4, "center_z": -2.4})
        self.assertIsInstance(trace["entries"], int)
        self.assertIsInstance(trace["half"], float)

    def test_missing_physics_trace_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.parse_physics("no trace")

    def test_parse_water_and_missing(self):
        log = ("WATER_RIPPLE_TRACE: count=3 heightScale=0.250 "
               "heightAbsSum=1.500000\n")
        trace = check.parse_water(log)
        self.assertEqual(trace, {
            "count": 3, "height_scale": 0.25, "height_abs_sum": 1.5})
        self.assertIsNone(check.parse_water("no water trace"))

    def test_parse_wader(self):
        log = ("x\nPHYSICS_WADER_TRACE: steps=3 left=1 right=2 rejected=0 "
               "x=6.40 z=-1.67 yaw=0.25 model=1\n")
        trace = check.parse_wader(log)
        self.assertEqual(trace, {
            "steps": 3, "left": 1, "right": 2, "rejected": 0,
            "x": 6.4, "z": -1.67, "yaw": 0.25, "model": 1})
        self.assertAlmostEqual(trace["z"], -1.67)
        self.assertAlmostEqual(trace["yaw"], 0.25)
        log = (wader_log(steps=1, model=0)
               + wader_log(steps=4, left=2, right=2, x=6.1, z=-1.2,
                           model=1))
        self.assertEqual(check.parse_wader(log)["steps"], 4)
        self.assertEqual(check.parse_wader(log)["model"], 1)

    def test_missing_wader_trace_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.parse_wader("no wader trace")

    def test_require(self):
        check.require(True, "ok")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            check.require(False, "failed")


class SourceWiringTests(unittest.TestCase):
    def test_source_wiring(self):
        check.source_checks()


class PhysicsScenarioTests(unittest.TestCase):
    def test_constants_makefile_and_source_contract(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        self.assertEqual(
            tuple((tag, water, extra)
                  for tag, water, extra in check.CAPTURE_CASES),
            EXPECTED_CASES)
        self.assertEqual(
            check.OUT,
            check.audit.SCRATCH / "physics_water_entry_check")
        source = (
            check.audit.ROOT / "scripts" /
            "physics_water_entry_check.py").read_text(encoding="utf-8")
        self.assertIn("from concurrent.futures import ThreadPoolExecutor",
                      source)
        self.assertIn("scenario_env({", source)
        makefile_lines = (
            check.audit.ROOT / "Makefile").read_text(
                encoding="utf-8").splitlines()
        target = makefile_lines.index("physics-water-entry-check: all")
        recipe = []
        for line in makefile_lines[target + 1:]:
            if not line.startswith("\t"):
                break
            recipe.append(line)
        self.assertEqual(recipe, [
            '\t@echo "== [gX CI] physics water entry =="',
            "\tpython3 -m unittest discover -s scripts -p "
            "test_physics_water_entry_check.py",
            "\tDISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py "
            "--name physics_water_entry -- python3 "
            "scripts/physics_water_entry_check.py",
        ])

    def test_scenario_pool_runs_independent_tasks_concurrently(self):
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        active = 0
        peak = 0
        calls = {}

        def fake(tag, **kwargs):
            nonlocal active, peak
            calls[tag] = kwargs
            with lock:
                active += 1
                peak = max(peak, active)
            barrier.wait(timeout=5)
            with lock:
                active -= 1
            return f"result:{tag}"

        with check.ScenarioPool(jobs=2) as pool:
            pool.submit("first", fake, "first")
            pool.submit("second", fake, "second", frames=12)
            self.assertEqual(pool.result("second"), "result:second")
            self.assertEqual(pool.result("first"), "result:first")
        self.assertEqual(peak, 2)
        self.assertEqual(calls, {
            "first": {},
            "second": {"frames": 12},
        })

    def test_scenario_pool_close_cancels_only_on_error(self):
        with mock.patch.object(check, "ThreadPoolExecutor") as executor_class:
            pool = check.ScenarioPool(jobs=1)
            executor = executor_class.return_value
            self.assertFalse(pool.__exit__(None, None, None))
            executor.shutdown.assert_called_once_with(
                wait=True, cancel_futures=False)
            pool.close()
            self.assertEqual(executor.shutdown.call_count, 1)
        with mock.patch.object(check, "ThreadPoolExecutor") as executor_class:
            pool = check.ScenarioPool(jobs=1)
            executor = executor_class.return_value
            self.assertFalse(
                pool.__exit__(RuntimeError, RuntimeError("boom"), None))
            executor.shutdown.assert_called_once_with(
                wait=True, cancel_futures=True)

    def test_scenario_pool_close_drains_workers_on_interrupt(self):
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def work():
            started.set()
            release.wait(5)
            finished.set()

        class Wrapped:
            def __init__(self, **kwargs):
                self.real = RealThreadPoolExecutor(**kwargs)
                self.calls = []

            def submit(self, *args, **kwargs):
                return self.real.submit(*args, **kwargs)

            def shutdown(self, wait=True, cancel_futures=False):
                self.calls.append((wait, cancel_futures))
                if len(self.calls) == 1:
                    raise KeyboardInterrupt("shutdown interrupt")
                return self.real.shutdown(
                    wait=wait, cancel_futures=cancel_futures)

        created = []

        def factory(**kwargs):
            wrapped = Wrapped(**kwargs)
            created.append(wrapped)
            return wrapped

        with mock.patch.object(
                check, "ThreadPoolExecutor", side_effect=factory):
            pool = check.ScenarioPool(jobs=1)
            pool.submit("work", work)
            self.assertTrue(started.wait(5))
            timer = threading.Timer(0.05, release.set)
            timer.start()
            try:
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "shutdown interrupt"):
                    pool.close()
            finally:
                release.set()
                timer.cancel()
        self.assertTrue(finished.is_set())
        self.assertEqual(
            created[0].calls, [(True, False), (True, True)])
        self.assertIsNone(pool._executor)

    def test_scenario_pool_default_jobs_and_key_validation(self):
        with mock.patch.object(
                check, "ThreadPoolExecutor") as executor_class:
            default_pool = check.ScenarioPool()
            executor_class.assert_called_once_with(max_workers=4)
            self.assertEqual(default_pool.jobs, 4)
            default_pool.close()
            executor_class.return_value.shutdown.assert_called_once_with(
                wait=True, cancel_futures=False)
        with mock.patch.object(
                check, "ThreadPoolExecutor") as executor_class:
            explicit_pool = check.ScenarioPool(jobs=3)
            executor_class.assert_called_once_with(max_workers=3)
            self.assertEqual(explicit_pool.jobs, 3)
            explicit_pool.close()
        with mock.patch.object(
                check, "ThreadPoolExecutor") as executor_class:
            clamped_pool = check.ScenarioPool(jobs=0)
            executor_class.assert_called_once_with(max_workers=1)
            self.assertEqual(clamped_pool.jobs, 1)
            clamped_pool.close()
        pool = check.ScenarioPool()
        try:
            self.assertEqual(pool.jobs, 4)
            pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                    ValueError, "duplicate scenario key: same"):
                pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                    KeyError, "unknown scenario key"):
                pool.result("missing")
            self.assertEqual(pool.result("same"), "ok")
        finally:
            pool.close()


class PhysicsEnvironmentTests(unittest.TestCase):
    def test_scenario_environment_strips_ambient_hooks(self):
        ambient = {
            "GX_SETTINGS_PATH": "/ambient/settings.json",
            "DISPLAY": ":1",
        }
        for index, key in enumerate(
                AMBIENT_PREFIX_HOOKS + check.SCENARIO_HOOK_KEYS):
            ambient[key] = f"/ambient/hook-{index}"
        ambient["GX_RUN_TESTS"] = "1"
        ambient["GX_SKIP_TESTS"] = "0"
        ambient["GX_PASS_DUMP"] = "/ambient/pass.dump"
        raw = dict(ambient)
        check.strip_scenario_hooks(raw)
        for key in list(raw):
            if key in check.SCENARIO_HOOK_KEYS:
                self.fail(f"hook key survived direct strip: {key}")
            if key.startswith(check.SCENARIO_HOOK_PREFIXES):
                self.fail(f"hook prefix survived direct strip: {key}")
            if key.startswith("GX_") and key.endswith("_DUMP"):
                self.fail(f"dump suffix survived direct strip: {key}")
        self.assertIn("GX_T_AMBIENT_HOOK", raw)
        self.assertIn("GX_T_DDS_FORMAT_TRACE", raw)
        self.assertEqual(
            raw["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertEqual(raw["GX_SKIP_TESTS"], "0")
        for key in (
                "GX_RUN_TESTS", "GX_SCRIPT_STATE", "GX_SCRIPT_DIR",
                "GX_TEXTURE_PROBE", "GX_NO_TEXTURE_DDS",
                "GX_MATERIAL_DEBUG_MODE", "GX_DOCK_DISABLE",
                "GX_SSR_BOUNCES", "GX_REFLECTION_DEBUG",
                "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_PHYSICS_FREECAM",
                "GX_LOG_FILE"):
            self.assertNotIn(key, raw)
        overrides = {
            "GX_PHYSICS_WATER": "1",
            "GX_PHYSICS_GFX_WATER": "1",
            "GX_WATER_RIPPLE_TRACE": "1",
            "GX_PHYSICS_WATER_TRACE": "1",
            "GX_FIXED_DT": "0.0166666667",
            "GX_NO_SETTINGS_SAVE": "1",
            "GX_AUDIT_WINDOW": "hidden",
            "GX_PHYSICS_WADER": "1",
            "GX_PHYSICS_WADER_TRACE": "1",
            "GX_AI_INPUT": "0.2 pad 0 dpad-up 2000",
            "GX_SCRIPT_STATE": None,
        }
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            environment = check.scenario_env(overrides)
            self.assertEqual(dict(os.environ), before)
        self.assertIsInstance(environment, check.audit.SceneEnvironment)
        for key in (*AMBIENT_PREFIX_HOOKS, *check.SCENARIO_HOOK_KEYS,
                    "GX_PASS_DUMP"):
            if key in overrides:
                continue
            self.assertNotIn(key, environment, key)
        for key, value in overrides.items():
            if key == "GX_SCRIPT_STATE":
                continue
            self.assertEqual(environment[key], value, key)
        self.assertEqual(environment["GX_SCRIPT_STATE"], "0")
        self.assertEqual(environment["GX_SKIP_TESTS"], "1")
        self.assertNotIn("GX_RUN_TESTS", environment)
        self.assertEqual(
            environment["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertEqual(environment["DISPLAY"], ":1")
        self.assertEqual(environment["GX_NO_SETTINGS_SAVE"], "1")
        self.assertEqual(environment["GX_UI_LEVEL"], "advanced")
        self.assertEqual(environment["GX_EDITOR_DEFAULT_SCENE"], "0")
        self.assertEqual(environment["GX_AUDIT_WINDOW"], "hidden")
        self.assertEqual(environment["TZ"], "UTC")
        self.assertEqual(environment["LC_ALL"], "C")
        self.assertEqual(environment["LANG"], "C")
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            plain = check.scenario_env()
            self.assertEqual(dict(os.environ), before)
        self.assertEqual(plain["GX_SCRIPT_STATE"], "0")
        self.assertEqual(plain["GX_SKIP_TESTS"], "1")
        for key in (
                "GX_PHYSICS_WATER", "GX_AI_INPUT", "GX_RUN_TESTS",
                "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_PASS_DUMP"):
            self.assertNotIn(key, plain)


class PhysicsCaptureTests(unittest.TestCase):
    def test_capture_case_exact_env_args_log_image_and_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            run = base / "run"
            run.mkdir()
            shot = base / "shot.png"
            rgb = np.zeros((8, 10, 3), dtype=np.uint8)
            for row in range(8):
                for column in range(10):
                    rgb[row, column] = (
                        row * 10, column * 10, (row + column) * 5)
            Image.fromarray(rgb, "RGB").save(shot)
            expected = np.asarray(
                Image.open(shot).convert("RGB"), dtype=np.float32)
            binary = base / "gX_build"
            ambient = {
                "GX_SCRIPT_STATE": "/ambient/state.json",
                "GX_RUN_TESTS": "1",
                "GX_SKIP_TESTS": "0",
                "GX_RAW_OUTPUT": "1",
                "GX_MATERIAL_DEBUG_MODE": "baseColorMap",
                "GX_DOCK_DISABLE": "1",
                "GX_SSR_BOUNCES": "3",
                "GX_REFLECTION_DEBUG": "1",
                "GX_WATER_DEPTH_TINT_DIAGNOSTIC": "1",
                "GX_PHYSICS_FREECAM": "1",
                "GX_AI_INPUT": "ambient",
                "GX_TEXTURE_PROBE": "/ambient/probe.dds",
                "GX_PASS_DUMP": "/ambient/pass.dump",
            }
            log = "\x1b[32mPHYSICS — CAPTURE LOG\x1b[0m\n"
            with mock.patch.dict(os.environ, ambient, clear=True):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene",
                        return_value=SimpleNamespace(
                            stdout=log, returncode=0)) as scene:
                    with mock.patch.object(
                            check.audit, "newest_shot",
                            return_value=shot) as newest:
                        image, output_log = check.capture_case(
                            run, "first", True, binary)
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(image.dtype, np.float32)
            self.assertTrue(np.array_equal(image, expected))
            self.assertEqual(output_log, "PHYSICS — CAPTURE LOG\n")
            directory = run / "first"
            self.assertEqual(
                (directory / "renderer.log").read_text(
                    encoding="utf-8"),
                "PHYSICS — CAPTURE LOG\n")
            scene.assert_called_once()
            args, kwargs = scene.call_args
            self.assertEqual(args[0], "--physics")
            environment = args[1]
            self.assertIsInstance(
                environment, check.audit.SceneEnvironment)
            expected_env = {
                "GX_PHYSICS_WATER": "1",
                "GX_PHYSICS_GFX_WATER": "1",
                "GX_WATER_RIPPLE_TRACE": "1",
                "GX_PHYSICS_WATER_TRACE": "1",
                "GX_FIXED_DT": "0.0166666667",
                "GX_NO_SETTINGS_SAVE": "1",
                "GX_AUDIT_WINDOW": "hidden",
                "GX_SCRIPT_STATE": "0",
                "GX_SKIP_TESTS": "1",
            }
            for key, value in expected_env.items():
                self.assertEqual(environment[key], value, key)
            for key in ambient:
                if key in expected_env:
                    continue
                self.assertNotIn(key, environment, key)
            for key in ("GX_PHYSICS_WADER", "GX_PHYSICS_WADER_TRACE",
                        "GX_AI_INPUT"):
                self.assertNotIn(key, environment)
            self.assertEqual(kwargs, {
                "binary": binary,
                "width": 1024,
                "height": 768,
                "frames": 30,
                "shot_frame": 30,
                "screenshot_dir": directory,
                "timeout": 180,
                "check": True,
                "clean": True,
            })
            newest.assert_called_once_with(directory)
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="off log\n", returncode=0)) as off_scene:
                with mock.patch.object(
                        check.audit, "newest_shot", return_value=shot):
                    check.capture_case(run, "off", False, binary)
            off_args, off_kwargs = off_scene.call_args
            self.assertEqual(
                off_args[1]["GX_PHYSICS_WATER"], "0")
            self.assertNotIn("GX_PHYSICS_WADER", off_args[1])
            self.assertEqual(off_kwargs["frames"], 30)
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="wader log\n", returncode=0)) as wader_scene:
                with mock.patch.object(
                        check.audit, "newest_shot", return_value=shot):
                    check.capture_case(
                        run, "wader", True, binary, wader=True)
            wader_args, wader_kwargs = wader_scene.call_args
            self.assertEqual(wader_args[1]["GX_PHYSICS_WATER"], "1")
            self.assertEqual(wader_args[1]["GX_PHYSICS_WADER"], "1")
            self.assertEqual(
                wader_args[1]["GX_PHYSICS_WADER_TRACE"], "1")
            self.assertEqual(
                wader_args[1]["GX_AI_INPUT"], "0.2 pad 0 dpad-up 2000")
            self.assertEqual(wader_kwargs["frames"], 120)
            self.assertEqual(wader_kwargs["shot_frame"], 120)
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="broken\n", returncode=0)):
                with mock.patch.object(
                        check.audit, "newest_shot",
                        return_value=None):
                    with self.assertRaisesRegex(
                            RuntimeError, "broken: missing screenshot"):
                        check.capture_case(
                            run, "broken", True, binary)
            self.assertEqual(
                (run / "broken" / "renderer.log").read_text(
                    encoding="utf-8"),
                "broken\n")
            with self.assertRaises(FileExistsError):
                check.capture_case(run, "first", True, binary)

    def test_capture_case_propagates_run_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            with mock.patch.object(
                    check.audit, "run_scene",
                    side_effect=RuntimeError("engine failed")):
                with self.assertRaisesRegex(RuntimeError, "engine failed"):
                    check.capture_case(
                        run, "first", True, Path("/bin/true"))
                self.assertFalse(
                    (run / "first" / "renderer.log").exists())


class PhysicsOrchestrationTests(unittest.TestCase):
    def test_capture_cases_exact_order_and_results(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            binary = run / "gX_build"
            results = {tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                result = check.capture_cases(run, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                list(EXPECTED_CASE_ORDER))
            for index, (key, function, args, kwargs) in enumerate(
                    pool.submissions):
                tag, water, extra = EXPECTED_CASES[index]
                self.assertEqual(key, tag)
                self.assertIs(function, check.capture_case)
                self.assertEqual(args, (run, tag, water, binary))
                self.assertEqual(kwargs, extra)
            self.assertEqual(
                pool.result_keys, list(EXPECTED_CASE_ORDER))
            self.assertEqual(result, results)
            expected_events = [
                ("submit", tag) for tag in EXPECTED_CASE_ORDER]
            expected_events += [
                ("result", tag) for tag in EXPECTED_CASE_ORDER]
            expected_events.append(("close", False))
            self.assertEqual(events, expected_events)
            self.assertEqual(pool.closed, [False])

    def test_capture_cases_failure_cleanup_precedence_interrupts(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            binary = run / "gX_build"
            results = {
                tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["first"] = RuntimeError("first failed")
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(RuntimeError, "first failed"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["first"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            events = []
            pool = FakePool(events, results, submit_error="wader")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected submit failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                ["first", "second", "off"])
            self.assertEqual(
                pool.result_keys, ["first", "second", "off"])
            self.assertEqual(pool.closed, [True])
            results["first"] = RuntimeError("earlier failure")
            events = []
            pool = FakePool(events, results, submit_error="wader")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "earlier failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["first"])
            self.assertEqual(pool.closed, [True])

            class InterruptPool(FakePool):
                def submit(self, key, function, *args, **kwargs):
                    if key == "wader":
                        raise KeyboardInterrupt("submit interrupt")
                    return super().submit(key, function, *args, **kwargs)

            results = {
                tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            events = []
            pool = InterruptPool(events, results=results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "submit interrupt"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, [])
            self.assertEqual(pool.closed, [True])
            results["off"] = KeyboardInterrupt("result interrupt")
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "result interrupt"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                pool.result_keys, ["first", "second", "off"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["second"] = RuntimeError("primary failed")
            events = []
            pool = FakePool(
                events, results, close_error=OSError("close failed"))
            stderr = io.StringIO()
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaisesRegex(
                            RuntimeError, "primary failed"):
                        check.capture_cases(run, binary)
            self.assertEqual(
                stderr.getvalue(),
                "PHYSICS_WATER_ENTRY_CHECK: FAIL — close failed\n")
            self.assertEqual(pool.closed, [True])
            for label, error, message in (
                    ("close", OSError("close failed"), "close failed"),
                    ("empty", OSError(), "OSError")):
                with self.subTest(label=label):
                    events = []
                    pool = FakePool(
                        events, results={
                            tag: f"result:{tag}" for tag
                            in EXPECTED_CASE_ORDER},
                        close_error=error)
                    with mock.patch.object(
                            check, "ScenarioPool", return_value=pool):
                        with self.assertRaises(RuntimeError) as caught:
                            check.capture_cases(run, binary)
                    self.assertEqual(str(caught.exception), message)
                    self.assertEqual(pool.closed, [False])
            for label, expected_cancel in (("success", False),
                                           ("failure", True)):
                with self.subTest(label="interrupt-" + label):
                    results = {
                        tag: f"result:{tag}" for tag
                        in EXPECTED_CASE_ORDER}
                    if expected_cancel:
                        results["first"] = RuntimeError("primary failed")
                    events = []
                    pool = FakePool(
                        events, results,
                        close_error=KeyboardInterrupt(
                            "cleanup interrupt"))
                    with mock.patch.object(
                            check, "ScenarioPool", return_value=pool):
                        with self.assertRaisesRegex(
                                KeyboardInterrupt, "cleanup interrupt"):
                            check.capture_cases(run, binary)
                    self.assertEqual(pool.closed, [expected_cancel])

    def invoke_checks(self, *, cases=None, source_error=None,
                      capture_error=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        out = base / "out"
        binary = base / "gX_build"
        calls = []
        case_map = valid_cases() if cases is None else cases

        def fake_capture_cases(run, binary_arg):
            calls.append((run, binary_arg))
            if capture_error is not None:
                raise capture_error
            return case_map

        def fake_source_checks():
            if source_error is not None:
                raise source_error

        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(
                check, "source_checks", side_effect=fake_source_checks))
            stack.enter_context(mock.patch.object(
                check, "capture_cases", side_effect=fake_capture_cases))
            with contextlib.redirect_stdout(stdout):
                with contextlib.redirect_stderr(stderr):
                    try:
                        result = check.checks(out, binary)
                        error = None
                    except BaseException as exc:
                        result = None
                        error = exc
        runs = sorted(
            (path for path in out.iterdir() if path.is_dir()
             and path.name.startswith("run_")),
            key=lambda path: path.stat().st_mtime_ns) if out.exists() else []
        return SimpleNamespace(
            result=result, error=error, stdout=stdout.getvalue(),
            stderr=stderr.getvalue(), out=out, binary=binary,
            calls=calls, runs=runs)

    def test_checks_success_metrics_report_and_output(self):
        result = self.invoke_checks()
        self.assertIsNone(result.error)
        self.assertIsNone(result.result)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.calls), 1)
        run, binary = result.calls[0]
        self.assertEqual(binary, result.binary)
        self.assertEqual(run.parent, result.out)
        self.assertTrue(run.name.startswith("run_"))
        self.assertEqual(result.runs, [run])
        metrics = {
            "entries": 4,
            "ripples": 3,
            "water_count": 3,
            "half": 2.95,
            "center_x": 6.4,
            "center_z": -2.4,
            "off_entries": 0,
            "off_ripples": 0,
            "wader": {
                "steps": 3, "left": 1, "right": 2, "rejected": 0,
                "x": 6.4, "z": -1.67, "yaw": 0.0, "model": 1,
            },
            "repeat_exact": True,
        }
        self.assertEqual(
            (run / "report.json").read_text(encoding="utf-8"),
            json.dumps(metrics, indent=2) + "\n")
        self.assertEqual(
            result.stdout,
            "PHYSICS_WATER_ENTRY_CHECK: PASS entries=4 ripples=3 "
            "half=2.95 center=6.4,-2.4 wader-steps=3 wader=(6.4,-1.7) "
            "repeat exact off=0\n")

    def test_checks_boundary_passes(self):
        cases = valid_cases()
        cases["first"] = (
            cases["first"][0],
            physics_log(entries=16, ripples=16, half=2.9491, x=6.4009,
                        z=-2.4009) + water_trace_log(16))
        cases["second"] = (cases["first"][0].copy(), cases["first"][1])
        cases["wader"] = (
            cases["wader"][0],
            wader_log(steps=2, left=1, right=2, rejected=0, x=6.4,
                      z=-4.199, yaw=0.0, model=1))
        cases["wader_repeat"] = (
            cases["wader"][0].copy(), cases["wader"][1])
        cases["off"] = (
            cases["off"][0],
            OFF_LOG + water_trace_log(0))
        result = self.invoke_checks(cases=cases)
        self.assertIsNone(result.error)
        self.assertIn(
            "entries=16 ripples=16 half=2.95 center=6.4,-2.4 "
            "wader-steps=2 wader=(6.4,-4.2) repeat exact off=0",
            result.stdout)
        report = json.loads(
            (result.runs[0] / "report.json").read_text(
                encoding="utf-8"))
        self.assertAlmostEqual(report["half"], 2.9491)
        self.assertEqual(report["entries"], 16)
        self.assertEqual(report["wader"]["steps"], 2)

    def test_checks_validation_failures(self):
        cases = []

        def add(label, mutate, prefix):
            case_map = valid_cases()
            mutate(case_map)
            cases.append((label, case_map, prefix))

        add("entries-zero",
            lambda m: m.__setitem__(
                "first", (m["first"][0], physics_log(entries=0) +
                          water_trace_log(3))),
            "physics water-on produced no fluid entries:")
        add("ripples-zero",
            lambda m: m.__setitem__(
                "first", (m["first"][0], physics_log(ripples=0) +
                          water_trace_log(0))),
            "physics water-on produced no ripples:")
        add("ripple-cap",
            lambda m: m.__setitem__(
                "first", (m["first"][0],
                          physics_log(entries=17, ripples=17) +
                          water_trace_log(17))),
            "ripple pool exceeded its 16-slot cap:")
        add("missing-water",
            lambda m: m.__setitem__(
                "first", (m["first"][0], physics_log())),
            "water-on missing a live ripple trace")
        add("count-mismatch",
            lambda m: m.__setitem__(
                "first", (m["first"][0], physics_log() +
                          water_trace_log(2))),
            "scene and water ripple counts disagree:")
        add("water-zero-trace",
            lambda m: m.__setitem__(
                "first", (m["first"][0], physics_log() +
                          water_trace_log(0))),
            "water-on missing a live ripple trace")
        add("pool-half",
            lambda m: m.__setitem__(
                "first", (m["first"][0], physics_log(half=3.0) +
                          water_trace_log(3))),
            "physics pool surface is not configured over the basin:")
        add("pool-center",
            lambda m: m.__setitem__(
                "first", (m["first"][0], physics_log(z=-2.5) +
                          water_trace_log(3))),
            "physics pool surface is not configured over the basin:")
        add("pool-center-x",
            lambda m: m.__setitem__(
                "first", (m["first"][0], physics_log(x=6.5) +
                          water_trace_log(3))),
            "physics pool surface is not configured over the basin:")
        add("off-entries",
            lambda m: m.__setitem__(
                "off", (m["off"][0], physics_log(entries=1, ripples=0))),
            "water-off control produced fluid entries/ripples:")
        add("off-ripples",
            lambda m: m.__setitem__(
                "off", (m["off"][0], physics_log(entries=0, ripples=1))),
            "water-off control produced fluid entries/ripples:")
        add("off-water",
            lambda m: m.__setitem__(
                "off", (m["off"][0], OFF_LOG + water_trace_log(1))),
            "water-off control has a live ripple trace:")
        add("physics-repeat",
            lambda m: m.__setitem__(
                "second", (m["second"][0], physics_log(entries=4,
                                                        ripples=4) +
                           water_trace_log(4))),
            "physics water trace is not deterministic:")
        add("water-repeat",
            lambda m: m.__setitem__(
                "second", (m["second"][0], physics_log() +
                           water_trace_log(4))),
            "water ripple trace is not deterministic:")
        add("image-repeat",
            lambda m: m.__setitem__(
                "second", (m["second"][0] + 1.0, m["second"][1])),
            "physics water capture is not byte-identical")
        add("off-image",
            lambda m: m.__setitem__(
                "off", (IMAGE_A.copy(), m["off"][1])),
            "water-on/off captures are identical")
        add("wader-steps",
            lambda m: m.__setitem__(
                "wader", (m["wader"][0], wader_log(steps=1))),
            "wader demo produced too few steps:")
        add("wader-pool",
            lambda m: m.__setitem__(
                "wader", (m["wader"][0], wader_log(z=-4.2))),
            "wader demo did not move into the pool:")
        add("wader-alternation",
            lambda m: m.__setitem__(
                "wader", (m["wader"][0],
                          wader_log(left=3, right=1))),
            "wader demo feet did not alternate:")
        add("wader-rejected",
            lambda m: m.__setitem__(
                "wader", (m["wader"][0], wader_log(rejected=1))),
            "wader demo stepped outside the pool:")
        add("wader-model",
            lambda m: m.__setitem__(
                "wader", (m["wader"][0], wader_log(model=0))),
            "wader demo avatar is missing:")
        add("wader-repeat",
            lambda m: m.__setitem__(
                "wader_repeat", (m["wader_repeat"][0],
                                 wader_log(steps=4))),
            "wader demo trace is not deterministic:")
        add("wader-image",
            lambda m: m.__setitem__(
                "wader_repeat",
                (m["wader_repeat"][0] + 1.0, m["wader_repeat"][1])),
            "wader demo capture is not byte-identical")
        for label, case_map, prefix in cases:
            with self.subTest(case=label):
                result = self.invoke_checks(cases=case_map)
                self.assertIsInstance(result.error, RuntimeError)
                self.assertTrue(
                    str(result.error).startswith(prefix),
                    (label, str(result.error)))
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "")
                run = result.calls[0][0]
                self.assertFalse((run / "report.json").exists())
                self.assertTrue(run.is_dir())

    def test_checks_source_and_capture_errors_propagate(self):
        result = self.invoke_checks(
            source_error=RuntimeError("source wiring failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "source wiring failed")
        self.assertEqual(result.calls, [])
        self.assertEqual(result.runs, [])
        result = self.invoke_checks(
            capture_error=RuntimeError("capture failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "capture failed")
        self.assertEqual(len(result.calls), 1)
        run = result.calls[0][0]
        self.assertFalse((run / "report.json").exists())


class PhysicsMainTests(unittest.TestCase):
    def test_main_missing_binary_settings_order_relative_and_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            binary = base / "gX_build"
            binary.write_bytes(b"")
            out = base / "out"

            def run(arguments, checks_side_effect=None):
                events = []

                @contextlib.contextmanager
                def fake_settings():
                    events.append("settings-enter")
                    try:
                        yield
                    finally:
                        events.append("settings-exit")

                def fake_checks(out_arg, binary_arg):
                    events.append(("checks", out_arg, binary_arg))
                    if checks_side_effect is not None:
                        raise checks_side_effect
                    return None

                stdout = io.StringIO()
                stderr = io.StringIO()
                with mock.patch.object(
                        check.audit, "settings_preserved",
                        side_effect=fake_settings):
                    with mock.patch.object(
                            check, "checks", side_effect=fake_checks):
                        with mock.patch.object(
                                sys, "argv",
                                ["physics_water_entry_check.py"]
                                + arguments):
                            with contextlib.redirect_stdout(stdout):
                                with contextlib.redirect_stderr(stderr):
                                    code = check.main()
                return SimpleNamespace(
                    code=code, stdout=stdout.getvalue(),
                    stderr=stderr.getvalue(), events=events)

            missing = base / "missing_binary"
            result = run(["--binary", str(missing), "--out", str(out)])
            self.assertEqual(result.code, 1)
            self.assertEqual(result.stdout, "")
            self.assertEqual(
                result.stderr,
                f"PHYSICS_WATER_ENTRY_CHECK: missing binary "
                f"{missing}\n")
            self.assertEqual(result.events, [])
            result = run(["--binary", str(binary), "--out", str(out)])
            self.assertEqual(result.code, 0)
            self.assertEqual(result.stdout, "")
            self.assertEqual(result.stderr, "")
            self.assertEqual(result.events, [
                "settings-enter",
                ("checks", out.resolve(), binary.resolve()),
                "settings-exit",
            ])
            previous_cwd = os.getcwd()
            try:
                os.chdir(base)
                result = run(["--binary", "gX_build", "--out",
                              "relative_out"])
            finally:
                os.chdir(previous_cwd)
            self.assertEqual(result.code, 0)
            self.assertEqual(result.events, [
                "settings-enter",
                ("checks", (base / "relative_out").resolve(),
                 (base / "gX_build").resolve()),
                "settings-exit",
            ])
            for error in (OSError("io"), RuntimeError("boom")):
                with self.subTest(error=type(error).__name__):
                    result = run(
                        ["--binary", str(binary), "--out", str(out)],
                        checks_side_effect=error)
                    self.assertEqual(result.code, 1)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(
                        result.stderr,
                        f"PHYSICS_WATER_ENTRY_CHECK: FAIL — {error}\n")
                    self.assertEqual(result.events[0], "settings-enter")
                    self.assertEqual(result.events[-1], "settings-exit")
                    self.assertEqual(len(result.events), 3)

    def test_gate_source_manifest_matches_contract(self):
        source = (
            check.audit.ROOT / "scripts" /
            "physics_water_entry_check.py").read_text(encoding="utf-8")
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = [
            ("no_scene_clean", "scenario_env",
             "    environment = audit.scene_env({}, clean=True)",
             "    environment = audit.scene_env({}, clean=False)"),
            ("no_local_strip", "scenario_env",
             "    strip_scenario_hooks(environment)\n", ""),
            ("no_physics_prefix", None,
             '"GX_MATERIAL_DEBUG_", "GX_PHYSICS_", "GX_SCRIPT_",',
             '"GX_MATERIAL_DEBUG_", "GX_SCRIPT_",'),
            ("no_water_prefix", None,
             '    "GX_WATER_", "GX_WAVETABLE_",\n',
             '    "GX_WAVETABLE_",\n'),
            ("no_no_texture_key", None, '"GX_NO_TEXTURE_DDS", ', ""),
            ("no_script_state", "scenario_env",
             '    environment["GX_SCRIPT_STATE"] = "0"',
             '    environment["GX_SCRIPT_STATE"] = "1"'),
            ("no_skip_tests_pin", "scenario_env",
             '    environment["GX_SKIP_TESTS"] = "1"', ""),
            ("capture_env", "capture_case",
             "    environment = scenario_env({",
             "    environment = audit.scene_env({"),
            ("capture_physics_water", "capture_case",
             '"GX_PHYSICS_WATER": "1" if water else "0"',
             '"GX_PHYSICS_WATER": "1"'),
            ("capture_gfx_water", "capture_case",
             '"GX_PHYSICS_GFX_WATER": "1"',
             '"GX_PHYSICS_GFX_WATER": "0"'),
            ("capture_water_trace", "capture_case",
             '"GX_WATER_RIPPLE_TRACE": "1"',
             '"GX_WATER_RIPPLE_TRACE": "0"'),
            ("capture_physics_trace", "capture_case",
             '"GX_PHYSICS_WATER_TRACE": "1"',
             '"GX_PHYSICS_WATER_TRACE": "0"'),
            ("capture_fixed_dt", "capture_case",
             '"GX_FIXED_DT": "0.0166666667"',
             '"GX_FIXED_DT": "0.0"'),
            ("capture_no_settings", "capture_case",
             '"GX_NO_SETTINGS_SAVE": "1"',
             '"GX_NO_SETTINGS_SAVE": "0"'),
            ("capture_window", "capture_case",
             '"GX_AUDIT_WINDOW": "hidden"',
             '"GX_AUDIT_WINDOW": "visible"'),
            ("capture_scene", "capture_case",
             '"--physics", environment', '"--title", environment'),
            ("capture_width", "capture_case", "width=1024",
             "width=1023"),
            ("capture_height", "capture_case", "height=768",
             "height=767"),
            ("capture_timeout", "capture_case", "timeout=180",
             "timeout=181"),
            ("capture_check", "capture_case", "check=True",
             "check=False"),
            ("capture_clean", "capture_case", "clean=True",
             "clean=False"),
            ("capture_frames", "capture_case",
             "frames=frames, shot_frame=frames",
             "frames=frames, shot_frame=frames + 1"),
            ("capture_wader_frames", "capture_case", "frames = 120",
             "frames = 30"),
            ("capture_wader_hook", "capture_case",
             '"GX_PHYSICS_WADER": "1"',
             '"GX_PHYSICS_WADER": "0"'),
            ("capture_wader_trace", "capture_case",
             '"GX_PHYSICS_WADER_TRACE": "1"',
             '"GX_PHYSICS_WADER_TRACE": "0"'),
            ("capture_wader_input", "capture_case",
             '"GX_AI_INPUT": "0.2 pad 0 dpad-up 2000"',
             '"GX_AI_INPUT": "0.0 pad 0"'),
            ("capture_log_encoding", "capture_case",
             'write_text(log, encoding="utf-8")', 'write_text(log)'),
            ("capture_log_write", "capture_case",
             '    (directory / "renderer.log").write_text('
             'log, encoding="utf-8")\n', ""),
            ("capture_missing_shot", "capture_case",
             '    if shot is None:', '    if False:'),
            ("capture_dir_exists", "capture_case",
             "    directory.mkdir()", "    directory.mkdir("
             "exist_ok=True)"),
            ("case_order", None,
             '    ("first", True, {}),\n    ("second", True, {}),',
             '    ("second", True, {}),\n    ("first", True, {}),'),
            ("case_off_water", None,
             '    ("off", False, {}),', '    ("off", True, {}),'),
            ("case_wader_extra", None,
             '    ("wader", True, {"wader": True}),',
             '    ("wader", True, {}),'),
            ("capture_cases_order", "capture_cases",
             "for tag, water, extra in CAPTURE_CASES:",
             "for tag, water, extra in reversed(CAPTURE_CASES):"),
            ("capture_cases_kwargs", "capture_cases",
             "tag, capture_case, run, tag, water, binary, **extra)",
             "tag, capture_case, run, tag, water, binary)"),
            ("capture_cases_pending", "capture_cases",
             "        if pending_error is not None:\n"
             "            raise pending_error\n", ""),
            ("capture_cases_cancel", "capture_cases",
             "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("capture_cases_cleanup_truth", "capture_cases",
             "            if failed:\n"
             "                print(f\"PHYSICS_WATER_ENTRY_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)",
             "            if False:\n"
             "                print(f\"PHYSICS_WATER_ENTRY_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)"),
            ("capture_cases_cleanup_empty", "capture_cases",
             "            message = str(error) or type(error).__name__",
             "            message = str(error)"),
            ("checks_capture", "checks",
             "    cases = capture_cases(run, binary)\n",
             "    cases = {}\n"),
            ("checks_report", "checks",
             '    (run / "report.json").write_text(\n'
             '        json.dumps(metrics, indent=2) + "\\n", '
             'encoding="utf-8")\n', ""),
            ("checks_pass_entries", "checks",
             "f\"entries={metrics['entries']} ripples={metrics['ripples']} \"",
             "f\"entries={metrics['ripples']} "
             "ripples={metrics['entries']} \""),
            ("checks_pass_text", "checks",
             'print("PHYSICS_WATER_ENTRY_CHECK: PASS "',
             'print("PHYSICS_WATER_ENTRY_CHECK: PASSED "'),
            ("parse_physics_entries", "parse_physics",
             '"entries": int(match.group(1))',
             '"entries": int(match.group(2))'),
            ("parse_physics_center", "parse_physics",
             '"center_z": float(match.group(5))',
             '"center_z": float(match.group(4))'),
            ("parse_water_count", "parse_water",
             '"count": int(match.group(1))', '"count": 0'),
            ("parse_wader_steps", "parse_wader",
             '"steps": int(match[0])', '"steps": 0'),
            ("parse_wader_last", "parse_wader",
             "matches[-1]", "matches[0]"),
            ("require_invert", "require",
             "    if not condition:", "    if condition:"),
            ("close_drain", "ScenarioPool.close",
             "            except (KeyboardInterrupt, SystemExit) as error:\n"
             "                if interrupted is None:\n"
             "                    interrupted = error\n"
             "                cancel = True\n"
             "                continue",
             "            except (KeyboardInterrupt, SystemExit):\n"
             "                raise"),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
            ("parallel_jobs", None, "PARALLEL_JOBS = 4",
             "PARALLEL_JOBS = 1"),
            ("main_missing_guard", "main",
             "    if not args.binary.is_file():",
             "    if False:"),
            ("main_settings", "main",
             "        with audit.settings_preserved():",
             "        if True:"),
            ("main_error_handler", "main",
             "    except (OSError, RuntimeError) as error:",
             "    except (OSError,) as error:"),
            ("main_guard", None,
             'if __name__ == "__main__":', "if False:"),
        ]
        for name, function, old, new in mutations:
            with self.subTest(name=name):
                if function is None:
                    self.assertEqual(source.count(old), 1)
                    mutated = source.replace(old, new, 1)
                else:
                    mutated = replace_in_function(source, function, old, new)
                self.assertNotEqual(mutated, source)
                self.assertNotEqual(gate_source_digest(mutated), base)


if __name__ == "__main__":
    unittest.main()
