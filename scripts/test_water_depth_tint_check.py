#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the depth-tint gate: fixture, luma/delta
#   metrics, exact fallbacks, thresholds and source wiring.

import ast
import contextlib
import hashlib
import io
import json
import os
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import unittest

import numpy as np
from PIL import Image

import water_depth_tint_check as check


SHAPE = (320, 320, 3)
EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_T_HDRDUMP", "GX_T_REFRACTION_TRACE",
    "GX_T_TRANSPARENT_DEPTH_TRACE", "GX_EDITOR_HOST", "GX_GFX_PRESET_LOAD",
    "GX_AI_INPUT", "GX_THEME_SAVE", "GX_LOG_FILE", "GX_LOG_CONSOLE",
    "GX_LOG_CONSOLE_LEVEL", "GX_LOG_MODULE_LEVELS", "GX_LOG_JSON",
    "GX_LOG_ERROR_REPORT", "GX_LOG_TEST_EVENT", "GX_HDRDUMP_FRAME",
    "GX_HDRDUMP_PATH", "GX_HDRDUMP_RT", "GX_DEBUG_CRASH_TEST",
    "GX_DEBUG_WATCH_TEST", "GX_CUBEMAP_HDR_PREFIX",
    "GX_CUBEMAP_HDR_CAPTURE", "GX_WATER_REFRACTION_TEST_TRANSITION",
    "GX_WATER_REFRACTION_TRACE", "GX_WATER_REFRACTION_PIXELS",
    "GX_WATER_REFRACTION_MISSING", "GX_WATER_DEPTH_TINT_DIAGNOSTIC",
    "GX_WATER_WADE_AUDIO", "GX_BG_TEST_EDIT", "GX_PHYSICS_TEST_EDIT",
    "GX_SKY_TEST_SAVE", "GX_SYNTH_TEST_SAVE", "GX_TEXTWRITER_TEST_EDIT",
    "GX_WAVETABLE_TEST_SAVE", "GX_GLASS_TEST_MOVE", "GX_GTAO",
    "GX_SCRIPT_DIR", "GX_SCRIPT_SCAN",
)
EXPECTED_TASK_ORDER = (
    "shallow_off", "shallow_on", "deep_off", "deep_on", "zero", "missing",
    "repeat", "shallow_diag", "deep_diag",
)
EXPECTED_TASKS = (
    ("shallow_off", check.SHALLOW, (("enabled", False),)),
    ("shallow_on", check.SHALLOW, (("enabled", True),)),
    ("deep_off", check.DEEP, (("enabled", False),)),
    ("deep_on", check.DEEP, (("enabled", True),)),
    ("zero", check.DEEP, (("enabled", True), ("density", 0.0))),
    ("missing", check.DEEP, (("enabled", True), ("missing", True))),
    ("repeat", check.DEEP, (("enabled", True),)),
    ("shallow_diag", check.SHALLOW,
     (("enabled", True), ("diagnostic", True))),
    ("deep_diag", check.DEEP,
     (("enabled", True), ("diagnostic", True))),
)
PASS_LINE = (
    "WATER_DEPTH_TINT_CHECK: PASS shallow=100.0 deep=50.0 "
    "delta=100.00/50.00 zero/missing/repeat exact\n")
EXPECTED_GATE_SOURCE_DIGEST = (
    "71bf6a2e95e4299bb67c5d1200b9e04d3f340b336abf33006c34974577dd3484")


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
    start = source.index(f"def {name}(")
    next_start = source.find("\ndef ", start + 1)
    end = len(source) if next_start == -1 else next_start
    block = source[start:end]
    if old not in block:
        raise AssertionError(f"pattern not found in {name}: {old}")
    return source[:start] + block.replace(old, new, 1)


def valid_results():
    shallow_off = np.zeros(SHAPE, dtype=np.float32)
    shallow_on = np.full(SHAPE, 100.0, dtype=np.float32)
    deep_off = np.zeros(SHAPE, dtype=np.float32)
    deep_on = np.full(SHAPE, 50.0, dtype=np.float32)
    shallow_diag = np.zeros(SHAPE, dtype=np.float32)
    shallow_diag[:, :, 0] = 100.0
    shallow_diag[:, :, 1] = 20.0
    deep_diag = np.zeros(SHAPE, dtype=np.float32)
    deep_diag[:, :, 0] = 20.0
    deep_diag[:, :, 1] = 100.0
    return {
        "shallow_off": (shallow_off, "log\n"),
        "shallow_on": (shallow_on, "log\n"),
        "deep_off": (deep_off, "log\n"),
        "deep_on": (deep_on, "log\n"),
        "zero": (deep_off.copy(), "log\n"),
        "missing": (deep_off.copy(), "log\n"),
        "repeat": (deep_on.copy(), "log\n"),
        "shallow_diag": (shallow_diag, "log\n"),
        "deep_diag": (deep_diag, "log\n"),
    }


def expected_metrics():
    return {
        "mask_pixels": 102400,
        "shallow_changed": 102400,
        "deep_changed": 102400,
        "shallow_luma": 100.0,
        "deep_luma": 50.0,
        "shallow_delta": 100.0,
        "deep_delta": 50.0,
        "zero_max": 0.0,
        "missing_max": 0.0,
        "repeat_max": 0.0,
        "shallow_diag_r": 100.0,
        "deep_diag_r": 20.0,
        "shallow_diag_g": 20.0,
        "deep_diag_g": 100.0,
    }


class FakePool:
    def __init__(self, events, results=None, close_error=None):
        self.events = events
        self.results = valid_results() if results is None else results
        self.close_error = close_error
        self.submissions = []
        self.submitted = {}
        self.closed = []
        self.result_keys = []

    def submit(self, key, function, *args, **kwargs):
        if key in self.submitted:
            raise ValueError(f"duplicate scenario key: {key}")
        self.submissions.append((key, function, args, kwargs))
        self.submitted[key] = (function, args, kwargs)
        self.events.append(("submit", key))

    def result(self, key):
        if key not in self.submitted:
            raise KeyError(f"unknown scenario key: {key}")
        self.result_keys.append(key)
        self.events.append(("result", key))
        value = self.results[key]
        if isinstance(value, BaseException):
            raise value
        return value

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.close_error is not None:
            raise self.close_error


class FixtureTests(unittest.TestCase):
    def test_fixture_sets_flat_water_and_depth_controls(self):
        document = check.fixture(-4.0, enabled=True, density=0.5)
        water = document["water"]
        self.assertEqual(water["depthTintEnabled"], True)
        self.assertEqual(water["depthDensity"], 0.5)
        self.assertEqual(water["sceneRefractionEnabled"], True)
        self.assertEqual(water["waveCount"], 0)
        self.assertEqual(water["automaticRipples"], False)
        self.assertEqual(water["poolHalfSize"], 20.0)
        self.assertEqual(document["models"][0]["params"]["pos"][1], -4.0)

    def test_fixture_can_disable_depth_tint(self):
        document = check.fixture(-0.5, enabled=False)
        self.assertEqual(document["water"]["depthTintEnabled"], False)


class MetricTests(unittest.TestCase):
    def test_luma_and_masked_change(self):
        first = np.zeros((4, 5, 3), dtype=np.float32)
        second = first.copy()
        second[0, 0] = (4.0, 0.0, 0.0)
        second[3, 4] = (4.0, 4.0, 4.0)
        mask = np.zeros((4, 5), dtype=bool)
        mask[3, 4] = True
        self.assertAlmostEqual(check.mean_luma(second, mask), 4.0)
        self.assertEqual(check.changed(first, second, mask), 1)
        self.assertAlmostEqual(check.mean_delta(second, first, mask), 4.0)

    def test_require_range(self):
        check.require_range("ok", 10, minimum=5, maximum=15)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_range("small", 4, minimum=5)
        with self.assertRaisesRegex(RuntimeError, "too large"):
            check.require_range("large", 16, maximum=15)

    def test_require_exact(self):
        first = np.zeros((2, 2, 3), dtype=np.float32)
        check.require_exact("exact", first, first.copy())
        second = first.copy()
        second[0, 0, 0] = 1.0
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("drift", first, second)


class SourceWiringTests(unittest.TestCase):
    def test_source_wiring(self):
        check.source_checks()


class WaterDepthTintParallelTests(unittest.TestCase):
    def run_checks(self, fake, mask=None):
        with tempfile.TemporaryDirectory(
                prefix="gx-depth-checks-", dir="/tmp/opencode") as tmp:
            out = Path(tmp) / "out"
            stdout = io.StringIO()
            stderr = io.StringIO()
            source_mock = mock.Mock(
                side_effect=lambda: fake.events.append(("source",)))
            fixture_mock = mock.Mock(
                return_value={"water": {"planeHeight": 0.0}})
            scene_mock = mock.Mock(
                return_value={"camera": {"position": [0, 2, -10]}})
            mask_mock = mock.Mock(return_value=(
                np.ones(SHAPE[:2], dtype=bool) if mask is None else mask))
            error = None
            report = None
            report_count = 0
            with mock.patch.object(
                    check, "ScenarioPool", return_value=fake):
                with mock.patch.object(
                        check, "source_checks", source_mock):
                    with mock.patch.object(
                            check, "fixture", fixture_mock):
                        with mock.patch.object(check, "scene", scene_mock):
                            with mock.patch.object(
                                    check, "pool_mask", mask_mock):
                                with contextlib.redirect_stdout(stdout):
                                    with contextlib.redirect_stderr(stderr):
                                        try:
                                            check.checks(
                                                out, Path("/fake/gX_build"))
                                        except BaseException as caught:
                                            error = caught
            run_path = fake.submissions[0][2][0] if fake.submissions else None
            if out.exists():
                reports = sorted(out.glob("run_*/report.json"))
                report_count = len(reports)
                if reports:
                    report = json.loads(reports[0].read_text())
            return {
                "error": error,
                "stdout": stdout.getvalue(),
                "stderr": stderr.getvalue(),
                "report": report,
                "report_count": report_count,
                "events": fake.events,
                "run_path": run_path,
                "source_mock": source_mock,
                "fixture_mock": fixture_mock,
                "scene_mock": scene_mock,
                "mask_mock": mask_mock,
            }

    def test_parallel_constants_and_manifest(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.TASKS, EXPECTED_TASKS)
        self.assertEqual(
            tuple(task[0] for task in check.TASKS), EXPECTED_TASK_ORDER)
        self.assertEqual(len(set(EXPECTED_TASK_ORDER)), 9)
        self.assertEqual(
            (check.SHALLOW, check.DEEP, check.DENSITY, check.CHANGED_MIN,
             check.LUMA_MIN, check.DELTA_MIN, check.DIAG_SEPARATION),
            (-0.5, -4.0, 0.5, 100000, 2.0, 2.0, 10.0))
        manifest = (
            check.audit.ROOT / "scripts" / "fixtures" /
            "check_cpu_tests.txt").read_text().splitlines()
        self.assertIn(
            "python3 -m unittest discover -s scripts "
            "-p test_water_depth_tint_check.py", manifest)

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

    def test_scenario_pool_default_jobs_is_bounded(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        pool = check.ScenarioPool()
        try:
            self.assertEqual(pool.jobs, 4)
        finally:
            pool.close()

    def test_scenario_pool_rejects_duplicate_and_unknown_keys(self):
        with check.ScenarioPool(jobs=1) as pool:
            pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                    ValueError, "duplicate scenario key: same"):
                pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(KeyError, "unknown scenario key"):
                pool.result("missing")
            self.assertEqual(pool.result("same"), "ok")

    def test_scenario_environment_strips_ambient_hooks(self):
        self.assertEqual(
            check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        ambient = {
            "GX_SETTINGS_PATH": "/ambient/settings.json",
            "DISPLAY": ":1",
            "GX_SCRIPT_STATE": "/ambient/state.json",
        }
        for index, key in enumerate(
                AMBIENT_PREFIX_HOOKS + check.SCENARIO_HOOK_KEYS):
            ambient[key] = (
                "0" if key == "GX_LOG_CONSOLE" else f"/ambient/hook-{index}")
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
        self.assertEqual(raw["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertNotIn("GX_SCRIPT_STATE", raw)
        overrides = {
            "GX_GFX_PRESET_LOAD": "/scenario/preset.json",
            "GX_WATER_REFRACTION_PIXELS": "0",
            "GX_WATER_DEPTH_TINT_DIAGNOSTIC": "1",
            "GX_FIXED_DT": "0.0166666667",
            "GX_SCRIPT_STATE": None,
        }
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            environment = check.scenario_env(overrides)
            self.assertEqual(dict(os.environ), before)
        skip = set(overrides) | {"GX_SCRIPT_STATE"}
        for key in (*AMBIENT_PREFIX_HOOKS, *check.SCENARIO_HOOK_KEYS,
                    "GX_PASS_DUMP"):
            if key in skip:
                continue
            self.assertNotIn(key, environment, key)
        for key, value in overrides.items():
            if key == "GX_SCRIPT_STATE":
                continue
            self.assertEqual(environment[key], value)
        self.assertEqual(environment["GX_SCRIPT_STATE"], "0")
        self.assertEqual(
            environment["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertEqual(environment["DISPLAY"], ":1")
        self.assertEqual(environment["GX_NO_SETTINGS_SAVE"], "1")
        self.assertEqual(environment["GX_SKIP_TESTS"], "1")
        self.assertEqual(environment["GX_UI_LEVEL"], "advanced")
        self.assertEqual(environment["GX_EDITOR_DEFAULT_SCENE"], "0")
        self.assertEqual(environment["GX_AUDIT_WINDOW"], "hidden")
        self.assertEqual(environment["TZ"], "UTC")
        self.assertEqual(environment["LC_ALL"], "C")
        self.assertEqual(environment["LANG"], "C")

    def test_capture_case_uses_isolated_env_without_mutation(self):
        ambient = {
            "GX_WATER_DEPTH_TINT_DIAGNOSTIC": "0",
            "GX_WATER_REFRACTION_PIXELS": "9",
            "GX_WATER_REFRACTION_MISSING": "1",
            "GX_GLASS_TEST_MOVE": "camera",
            "GX_GTAO": "0",
            "GX_SCRIPT_DIR": "/ambient/scripts",
            "GX_SCRIPT_SCAN": "1",
            "GX_SCRIPT_STATE": "/ambient/state.json",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_FIXED_DT": "9",
            "GX_GFX_PRESET_LOAD": "/ambient/preset.json",
            "GX_THEME": "/ambient/theme.json",
        }
        with tempfile.TemporaryDirectory(
                prefix="gx-depth-capture-", dir="/tmp/opencode") as tmp:
            run = Path(tmp)
            calls = []

            def fake_run(scene_name, env, **kwargs):
                screenshot_dir = Path(kwargs["screenshot_dir"])
                Image.new("RGB", (20, 10), (7, 8, 9)).save(
                    screenshot_dir / "gXss_capture.png")
                calls.append((scene_name, env, kwargs))
                return SimpleNamespace(
                    stdout="\x1b[32mwater log\x1b[0m\n"
                           "GFX_DOCK: viewport=(1,1,10,5)\n")

            with mock.patch.dict(os.environ, ambient, clear=False):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene",
                        side_effect=fake_run) as scene_mock:
                    image, log = check.capture_case(
                        run, "shallow_diag", check.SHALLOW,
                        Path("/unused"), enabled=True, diagnostic=True)
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(calls[0][0], "--gfx")
            env = calls[0][1]
            self.assertIsInstance(env, check.audit.SceneEnvironment)
            self.assertEqual(env["GX_FIXED_DT"], "0.0166666667")
            self.assertEqual(env["GX_DOCK_TRACE"], "1")
            self.assertEqual(
                env["GX_GFX_PRESET_LOAD"],
                str(run / "shallow_diag.json"))
            self.assertEqual(env["GX_WATER_REFRACTION"], "1")
            self.assertEqual(env["GX_WATER_REFRACTION_PIXELS"], "0")
            self.assertEqual(env["GX_WATER_DEPTH_TINT_DIAGNOSTIC"], "1")
            self.assertEqual(env["GX_SCRIPT_STATE"], "0")
            for key in ("GX_WATER_REFRACTION_MISSING", "GX_GLASS_TEST_MOVE",
                        "GX_GTAO", "GX_SCRIPT_DIR", "GX_SCRIPT_SCAN",
                        "GX_LOG_FILE", "GX_THEME"):
                self.assertNotIn(key, env)
            self.assertEqual(calls[0][2], {
                "binary": Path("/unused"),
                "width": 1024,
                "height": 768,
                "fps": None,
                "frames": 30,
                "shot_frame": 30,
                "screenshot_dir": run / "shallow_diag",
                "extra_args": ("--gfx-editor",),
            })
            self.assertEqual(
                log, "water log\nGFX_DOCK: viewport=(1,1,10,5)\n")
            self.assertEqual(image.shape, (5, 10, 3))
            self.assertTrue(np.all(image == np.array([7, 8, 9])))
            source_doc = json.loads(
                (run / "shallow_diag.json").read_text())
            self.assertEqual(
                json.loads((run / "shallow_diag" / "input.json").read_text()),
                source_doc)
            self.assertTrue(source_doc["water"]["depthTintEnabled"])
            self.assertEqual(
                (run / "shallow_diag" / "renderer.log").read_text(), log)
            self.assertEqual(
                (run / "shallow_diag.log").read_text(), log)
            self.assertEqual(scene_mock.call_count, 1)

    def test_capture_case_missing_hook_and_gl_error(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-depth-missing-", dir="/tmp/opencode") as tmp:
            run = Path(tmp)
            calls = []

            def fake_run(scene_name, env, **kwargs):
                calls.append((scene_name, env, kwargs))
                return SimpleNamespace(
                    stdout="GL_INVALID_OPERATION: bad draw\n")

            with mock.patch.object(
                    check.audit, "run_scene", side_effect=fake_run):
                with self.assertRaisesRegex(
                        RuntimeError,
                        "water draw reported GL_INVALID_OPERATION"):
                    check.capture_case(
                        run, "missing", check.DEEP, Path("/unused"),
                        enabled=True, missing=True)
            env = calls[0][1]
            self.assertEqual(env["GX_WATER_REFRACTION_MISSING"], "1")
            self.assertNotIn("GX_WATER_DEPTH_TINT_DIAGNOSTIC", env)
            self.assertEqual(
                (run / "missing" / "renderer.log").read_text(),
                "GL_INVALID_OPERATION: bad draw\n")
            source_doc = json.loads((run / "missing.json").read_text())
            self.assertEqual(
                source_doc["models"][0]["params"]["pos"][1], check.DEEP)

    def test_checks_success_submits_and_validates_in_order(self):
        events = []
        fake = FakePool(events)
        outcome = self.run_checks(fake)
        self.assertIsNone(outcome["error"])
        self.assertEqual(outcome["stdout"], PASS_LINE)
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(events[0], ("source",))
        self.assertEqual(
            [submission[0] for submission in fake.submissions],
            list(EXPECTED_TASK_ORDER))
        self.assertEqual(fake.result_keys, list(EXPECTED_TASK_ORDER))
        submit_indices = [
            index for index, event in enumerate(events)
            if event[0] == "submit"]
        result_indices = [
            index for index, event in enumerate(events)
            if event[0] == "result"]
        self.assertLess(max(submit_indices), min(result_indices))
        self.assertEqual(events[-1], ("close", False))
        self.assertEqual(fake.closed, [False])
        self.assertEqual(outcome["report_count"], 1)
        self.assertEqual(outcome["report"], expected_metrics())
        outcome["source_mock"].assert_called_once_with()
        outcome["fixture_mock"].assert_called_once_with(check.SHALLOW)
        outcome["scene_mock"].assert_called_once_with()
        outcome["mask_mock"].assert_called_once_with(
            valid_results()["deep_on"][0].shape, 20.0, 0.0,
            {"position": [0, 2, -10]})
        run = outcome["run_path"]
        binary = Path("/fake/gX_build")
        for submission, (tag, depth, options) in zip(
                fake.submissions, EXPECTED_TASKS):
            key, function, args, kwargs = submission
            self.assertEqual(key, tag)
            self.assertIs(function, check.capture_case)
            self.assertEqual(args, (run, tag, depth, binary))
            self.assertEqual(kwargs, dict(options))

    def test_checks_task_failure_cancels_pool_and_skips_report(self):
        events = []
        results = valid_results()
        results["shallow_on"] = RuntimeError("injected depth failure")
        fake = FakePool(events, results=results)
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], RuntimeError)
        self.assertEqual(str(outcome["error"]), "injected depth failure")
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(fake.result_keys, ["shallow_off", "shallow_on"])
        self.assertEqual(fake.closed, [True])
        self.assertEqual(outcome["events"][-1], ("close", True))
        self.assertEqual(outcome["report_count"], 0)

    def test_checks_validation_rejects_bad_outputs(self):
        def modified(key, value):
            results = valid_results()
            results[key] = (value, "log\n")
            return results

        zero_diag = np.zeros(SHAPE, dtype=np.float32)
        zero_diag[:, :, 0] = 20.0
        zero_diag[:, :, 1] = 20.0
        cases = (
            ("mask-small", valid_results(),
             np.zeros(SHAPE[:2], dtype=bool), "water mask is too small", 0),
            ("shallow-changed",
             modified("shallow_on", np.ones(SHAPE, dtype=np.float32)),
             None, "shallow changed: too small", 1),
            ("deep-changed",
             modified("deep_off", np.full(
                 SHAPE, 49.0, dtype=np.float32)),
             None, "deep changed: too small", 1),
            ("shallow-luma",
             modified("shallow_on", np.full(
                 SHAPE, 50.0, dtype=np.float32)),
             None, "shallow luma: too small", 1),
            ("shallow-delta",
             modified("shallow_off", np.full(
                 SHAPE, 60.0, dtype=np.float32)),
             None, "deep delta: too small", 1),
            ("zero-fallback",
             modified("zero", np.ones(SHAPE, dtype=np.float32)),
             None, "density-zero fallback is not exact", 1),
            ("missing-fallback",
             modified("missing", np.ones(SHAPE, dtype=np.float32)),
             None, "missing-depth fallback is not exact", 1),
            ("repeat",
             modified("repeat", np.full(
                 SHAPE, 51.0, dtype=np.float32)),
             None, "depth-tint repeat is not exact", 1),
            ("shallow-diag",
             modified("shallow_diag", valid_results()["deep_diag"][0]),
             None, "diagnostic shallow factor", 1),
            ("deep-diag",
             modified("deep_diag", zero_diag),
             None, "diagnostic deep column", 1),
        )
        for name, results, mask, message, reports in cases:
            with self.subTest(name=name):
                events = []
                fake = FakePool(events, results=results)
                outcome = self.run_checks(fake, mask=mask)
                self.assertIsInstance(outcome["error"], RuntimeError)
                self.assertIn(message, str(outcome["error"]))
                self.assertEqual(outcome["stdout"], "")
                self.assertEqual(outcome["stderr"], "")
                self.assertEqual(fake.closed, [True])
                self.assertEqual(outcome["report_count"], reports)

    def test_checks_cleanup_errors_and_primary_preservation(self):
        zero_bad = valid_results()
        zero_bad["zero"] = (zero_bad["deep_off"][0] + 1.0, "log\n")
        for name, configure, expected_error, expected_stderr, cancel, reports in (
            ("success-close", {"close_error": OSError("close failed")},
             "close failed", "", False, 1),
            ("success-empty-close", {"close_error": OSError()},
             "OSError", "", False, 1),
            ("task-close", {"results": {
                **valid_results(),
                "deep_on": RuntimeError("injected depth failure"),
            }, "close_error": OSError("close failed")},
             "injected depth failure",
             "WATER_DEPTH_TINT_CHECK: FAIL — close failed", True, 0),
            ("validation-empty-close", {"results": zero_bad,
                                        "close_error": OSError()},
             "density-zero fallback is not exact",
             "WATER_DEPTH_TINT_CHECK: FAIL — OSError", True, 1),
            ("interrupt-result", {"results": {
                **valid_results(),
                "shallow_on": KeyboardInterrupt("interrupted"),
            }},
             "interrupted", "", True, 0),
        ):
            with self.subTest(name=name):
                events = []
                fake = FakePool(events, **configure)
                outcome = self.run_checks(fake)
                self.assertIsInstance(outcome["error"], BaseException)
                self.assertIn(expected_error, str(outcome["error"]))
                self.assertEqual(outcome["stdout"], "")
                if expected_stderr:
                    self.assertIn(expected_stderr, outcome["stderr"])
                else:
                    self.assertEqual(outcome["stderr"], "")
                self.assertEqual(fake.closed, [cancel])
                self.assertEqual(outcome["report_count"], reports)

    def test_checks_interrupt_during_close_propagates(self):
        events = []
        fake = FakePool(
            events, close_error=KeyboardInterrupt("interrupted"))
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], KeyboardInterrupt)
        self.assertEqual(str(outcome["error"]), "interrupted")
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(fake.closed, [False])
        self.assertEqual(outcome["report_count"], 1)

    def test_source_checks_rejects_missing_wiring(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-depth-source-", dir="/tmp/opencode") as tmp:
            root = Path(tmp)
            paths = (
                "src/renderer/water.h", "src/renderer/water.c",
                "src/renderer/gfx/schema.c", "resources/shader/water.frag",
                "src/tools/gfx/water_panel.cpp",
            )
            for relative in paths:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("")
            with mock.patch.object(check.audit, "ROOT", root):
                with self.assertRaisesRegex(
                        RuntimeError, "depth-tint source wiring missing"):
                    check.source_checks()

    def test_gate_source_manifest_matches_contract(self):
        source = (check.audit.ROOT / "scripts" /
                  "water_depth_tint_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("capture_frames", "capture",
             "frames=30, shot_frame=30", "frames=31, shot_frame=30"),
            ("capture_shot", "capture",
             "shot_frame=30", "shot_frame=29"),
            ("capture_width", "capture",
             "width=1024, height=768):", "width=1023, height=768):"),
            ("capture_editor", "capture", "'--gfx-editor'", "'--gfx'"),
            ("capture_gl_check", "capture",
             "if 'GL_INVALID_OPERATION' in log:", "if False:"),
            ("script_state", "scenario_env",
             'environment["GX_SCRIPT_STATE"] = "0"',
             'environment["GX_SCRIPT_STATE"] = "1"'),
            ("water_prefix", None,
             '"GX_TEXTWRITER_", "GX_THEME_", "GX_WATER_", "GX_WAVETABLE_",',
             '"GX_TEXTWRITER_", "GX_THEME_", "GX_WAVETABLE_",'),
            ("task_order", None,
             '    ("shallow_off", SHALLOW, (("enabled", False),)),\n'
             '    ("shallow_on", SHALLOW, (("enabled", True),)),',
             '    ("shallow_on", SHALLOW, (("enabled", True),)),\n'
             '    ("shallow_off", SHALLOW, (("enabled", False),)),'),
            ("task_missing", None,
             '    ("missing", DEEP, (("enabled", True), ("missing", True))),',
             '    ("missing", DEEP, (("enabled", True), ("missing", False))),'),
            ("changed_min", None,
             "CHANGED_MIN = 100000", "CHANGED_MIN = 99999"),
            ("diag_separation", None,
             "DIAG_SEPARATION = 10.0", "DIAG_SEPARATION = 9.0"),
            ("close_cancel", "checks",
             "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
            ("main_guard", None,
             'if __name__ == "__main__":', "if False:"),
        )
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
