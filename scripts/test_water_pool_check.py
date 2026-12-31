#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the bounded shallow-pool gate: fixture,
#   CPU pool projection, masked comparisons, thresholds and source wiring.

import ast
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

import water_pool_check as check


EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_REFLECTION_DEBUG", "GX_RAW_OUTPUT",
    "GX_RUN_TESTS", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_EDITOR_HOST", "GX_AI_INPUT",
    "GX_GFX_PRESET_LOAD", "GX_TOOLS_OPEN", "GX_BG_TEST_EDIT",
    "GX_DOCK_DISABLE", "GX_SSR_BOUNCES", "GX_SSR_NORMAL_FALLBACK_DEG",
    "GX_SSR_HIZ_LEGACY_FEEDBACK", "GX_REFLECTION_DEBUG",
    "GX_SKY_TEST_SAVE", "GX_SYNTH_TEST_SAVE", "GX_TEXTWRITER_TEST_EDIT",
    "GX_LOG_FILE", "GX_LOG_CONSOLE", "GX_HDRDUMP_FRAME",
    "GX_HDRDUMP_PATH", "GX_DEBUG_CRASH_TEST", "GX_CUBEMAP_HDR_PREFIX",
    "GX_CURSOR_TRACE", "GX_CURSOR_FAKE",
    "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_WATER_RIPPLE_TEST",
    "GX_GLASS_TEST_MOVE", "GX_GTAO", "GX_PHYSICS_FREECAM",
    "GX_SCRIPT_STATE", "GX_SCRIPT_DIR", "GX_WAVETABLE_TEST_SAVE",
    "GX_THEME_SAVE", "GX_RUN_TESTS", "GX_SKIP_TESTS",
)
EXPECTED_CASE_ORDER = (
    "default", "small", "none", "repeat", "steps", "outside")
EXPECTED_CASES = (
    ("default", (20.0, True), {}),
    ("small", (check.POOL_HALF, True), {}),
    ("none", (20.0, False), {}),
    ("repeat", (check.POOL_HALF, True), {}),
    ("steps", (check.POOL_HALF, True), {"footsteps": True}),
    ("outside", (check.POOL_HALF, True),
     {"footsteps": True, "outside_step": True}),
)
METRIC_NAMES = (
    "small_vs_default_outside", "small_vs_none_outside",
    "small_vs_none_inside", "default_vs_none_outside",
    "small_vs_default_core", "repeat", "outside_step_vs_steps",
)
PASS_LINE = (
    "WATER_POOL_CHECK: PASS outside=20000 px residual=100 px "
    "inside=200000 px core=0 px (tol 32) repeat=exact "
    "outside-step=rejected\n")
EXPECTED_GATE_SOURCE_DIGEST = (
    "ca77d9b9245b6b25636be7d8b0eb90e5f7b98651fa138066643b5674d9fcb21d")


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
    return source[:start] + block.replace(old, new, 1) + source[end:]


def valid_capture_results():
    return {
        tag: (f"image:{tag}", f"log:{tag}")
        for tag in EXPECTED_CASE_ORDER
    }


def valid_comparison_metrics():
    return [
        {"max": 10.0, "mean": 0.5, "changed_2": 20010,
         "inside_changed": 10, "outside_changed": 20000},
        {"max": 10.0, "mean": 0.1, "changed_2": 100,
         "inside_changed": 0, "outside_changed": 100},
        {"max": 10.0, "mean": 1.0, "changed_2": 200000,
         "inside_changed": 200000, "outside_changed": 0},
        {"max": 10.0, "mean": 0.5, "changed_2": 20000,
         "inside_changed": 0, "outside_changed": 20000},
        {"max": 10.0, "mean": 0.1, "changed_2": 10,
         "inside_changed": 0, "outside_changed": 10},
        {"max": 0.0, "mean": 0.0, "changed_2": 0,
         "inside_changed": 0, "outside_changed": 0},
        {"max": 0.0, "mean": 0.0, "changed_2": 0,
         "inside_changed": 0, "outside_changed": 0},
    ]


def expected_report(metrics, steps_count=4, outside_count=4):
    report = {}
    for name, value in zip(METRIC_NAMES, metrics):
        if name == "outside_step_vs_steps":
            report["footstep_count"] = steps_count
            report["outside_step_count"] = outside_count
        report[name] = value
    return report


class FakePool:
    def __init__(self, events=None, results=None, close_error=None,
                 submit_error=None):
        self.events = [] if events is None else events
        self.results = (
            valid_capture_results() if results is None else results)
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
        value = self.results[key]
        if isinstance(value, BaseException):
            raise value
        return value

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.close_error is not None:
            raise self.close_error


class PoolFixtureTests(unittest.TestCase):
    def test_fixture_sets_pool_and_flat_water(self):
        document = check.fixture(6.0)
        water = document["water"]
        self.assertEqual(water["poolHalfSize"], 6.0)
        self.assertEqual(water["waveCount"], 0)
        self.assertEqual(water["automaticRipples"], False)
        self.assertEqual(water["rippleHeightScale"], 0.0)
        self.assertEqual(document["state"]["ENABLE_WATER"], True)
        self.assertEqual(document["state"]["ENABLE_SSR"], True)

    def test_fixture_can_disable_water(self):
        document = check.fixture(20.0, water=False)
        self.assertEqual(document["state"]["ENABLE_WATER"], False)

    def test_camera_matches_the_water_scene(self):
        camera = check.camera()
        self.assertEqual(camera["position"], [0, 3, -8])
        self.assertEqual(camera["fovy"], 45)


class PoolMaskTests(unittest.TestCase):
    def test_center_is_inside_and_corner_is_outside(self):
        camera = {
            "position": [0, 10, 0],
            "target": [0, 0, 0],
            "up": [0, 0, -1],
            "fovy": 90,
            "projection": 0,
        }
        mask = check.pool_mask((9, 9), 1.0, 0.0, camera)
        self.assertTrue(mask[4, 4])
        self.assertFalse(mask[0, 0])
        self.assertFalse(mask[8, 8])

    def test_larger_half_covers_more(self):
        camera = {
            "position": [0, 10, 0],
            "target": [0, 0, 0],
            "up": [0, 0, -1],
            "fovy": 90,
            "projection": 0,
        }
        small = check.pool_mask((51, 51), 1.0, 0.0, camera)
        large = check.pool_mask((51, 51), 4.0, 0.0, camera)
        self.assertGreater(int(large.sum()), int(small.sum()))
        self.assertTrue(np.all(large[small]))


class MetricTests(unittest.TestCase):
    def test_compare_masked_separates_inside_and_outside(self):
        first = np.zeros((4, 5, 3), dtype=np.float32)
        second = first.copy()
        second[0, 0] = (4.0, 0.0, 0.0)
        second[3, 4] = (4.0, 0.0, 0.0)
        mask = np.zeros((4, 5), dtype=bool)
        mask[3, 4] = True
        metrics = check.compare_masked(first, second, mask)
        self.assertEqual(metrics["changed_2"], 2)
        self.assertEqual(metrics["inside_changed"], 1)
        self.assertEqual(metrics["outside_changed"], 1)

    def test_require_exact(self):
        check.require_exact(
            "exact", {"max": 0.0, "changed_2": 0,
                      "inside_changed": 0, "outside_changed": 0})
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact(
                "drift", {"max": 1.0, "changed_2": 1,
                          "inside_changed": 1, "outside_changed": 0})

    def test_require_stable_inside_ignores_outside_change(self):
        check.require_stable_inside(
            "core", {"max": 9.0, "changed_2": 10,
                     "inside_changed": 2, "outside_changed": 10})
        with self.assertRaisesRegex(RuntimeError, "beyond tolerance"):
            check.require_stable_inside(
                "core", {"max": 9.0, "changed_2": 10,
                         "inside_changed": check.CORE_CHANGED_MAX + 1,
                         "outside_changed": 9})

    def test_require_range(self):
        check.require_range("ok", 10, minimum=5, maximum=15)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_range("small", 4, minimum=5)
        with self.assertRaisesRegex(RuntimeError, "too large"):
            check.require_range("large", 16, maximum=15)


class TraceTests(unittest.TestCase):
    def test_parse_trace(self):
        log = ("x\nWATER_RIPPLE_TRACE: count=4 heightScale=0.000 "
               "heightAbsSum=0.000000\n")
        trace = check.parse_trace(log)
        self.assertEqual(trace["count"], 4)
        self.assertEqual(trace["height_scale"], 0.0)

    def test_missing_trace_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.parse_trace("no trace here")


class SourceWiringTests(unittest.TestCase):
    def test_source_wiring(self):
        check.source_checks()


class WaterPoolParallelTests(unittest.TestCase):
    def invoke_checks(self, metrics=None, steps_count=4, outside_count=4,
                      capture_error=None, write_error=None):
        if metrics is None:
            metrics = valid_comparison_metrics()
        steps_trace = (
            f"WATER_RIPPLE_TRACE: count={steps_count} heightScale=0.0 "
            "heightAbsSum=0.0\n")
        outside_trace = (
            f"WATER_RIPPLE_TRACE: count={outside_count} heightScale=0.0 "
            "heightAbsSum=0.0\n")
        cases = {}
        for index, tag in enumerate(EXPECTED_CASE_ORDER):
            if tag == "steps":
                log = steps_trace
            elif tag == "outside":
                log = outside_trace
            else:
                log = f"log:{tag}\n"
            cases[tag] = (
                np.full((8, 8, 3), index, dtype=np.float32), log)
        events = []
        compare_calls = []
        mask_calls = []

        def fake_source():
            events.append("source")

        def fake_capture(run, binary):
            events.append(("capture", run, binary))
            if capture_error is not None:
                raise capture_error
            return cases

        def fake_pool_mask(shape, half, plane_y, camera_data):
            mask = np.zeros(shape[:2], dtype=bool)
            mask_calls.append((shape, half, plane_y, camera_data, mask))
            return mask

        def fake_compare(first, second, mask):
            compare_calls.append((first, second, mask))
            index = len(compare_calls) - 1
            return dict(metrics[index])

        result = None
        error = None
        stdout = io.StringIO()
        report = None
        report_exists = False
        runs = []
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "out"
            with mock.patch.object(check, "source_checks", side_effect=fake_source):
                with mock.patch.object(
                        check, "capture_cases", side_effect=fake_capture):
                    with mock.patch.object(
                            check, "pool_mask", side_effect=fake_pool_mask):
                        with mock.patch.object(
                                check, "compare_masked",
                                side_effect=fake_compare):
                            write_patch = (
                                mock.patch.object(
                                    Path, "write_text",
                                    side_effect=write_error)
                                if write_error is not None
                                else contextlib.nullcontext())
                            with write_patch:
                                with contextlib.redirect_stdout(stdout):
                                    try:
                                        result = check.checks(
                                            out, Path("/fake/binary"))
                                    except BaseException as caught:
                                        error = caught
            runs = list(out.iterdir()) if out.exists() else []
            for run in runs:
                if (run / "report.json").exists():
                    report_exists = True
                    report = json.loads(
                        (run / "report.json").read_text())
        return SimpleNamespace(
            result=result, error=error, stdout=stdout.getvalue(),
            report=report, report_exists=report_exists, runs=runs,
            run_path=runs[0] if len(runs) == 1 else None,
            events=events, compare_calls=compare_calls,
            mask_calls=mask_calls, cases=cases, metrics=metrics)

    def test_parallel_constants_manifest_and_capture_cases(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        self.assertEqual(check.CAPTURE_CASES, EXPECTED_CASES)
        manifest = (
            check.audit.ROOT / "scripts" / "fixtures" /
            "check_cpu_tests.txt").read_text().splitlines()
        self.assertIn(
            "python3 -m unittest discover -s scripts -p "
            "test_water_pool_check.py", manifest)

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

    def test_scenario_pool_default_jobs_and_key_validation(self):
        pool = check.ScenarioPool()
        try:
            self.assertEqual(pool.jobs, 4)
            pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                    ValueError, "duplicate scenario key: same"):
                pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(KeyError, "unknown scenario key"):
                pool.result("missing")
            self.assertEqual(pool.result("same"), "ok")
        finally:
            pool.close()

    def test_scenario_environment_strips_ambient_hooks(self):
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
        ambient["GX_RUN_TESTS"] = "1"
        ambient["GX_SKIP_TESTS"] = "0"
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
        self.assertEqual(raw["GX_SKIP_TESTS"], "0")
        self.assertNotIn("GX_RUN_TESTS", raw)
        self.assertNotIn("GX_SCRIPT_STATE", raw)
        overrides = {
            "GX_FIXED_DT": "0.0166666667",
            "GX_DOCK_TRACE": "1",
            "GX_GFX_PRESET_LOAD": "/preset.json",
            "GX_SCRIPT_STATE": None,
        }
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            environment = check.scenario_env(overrides)
            self.assertEqual(dict(os.environ), before)
        self.assertIsInstance(environment, check.audit.SceneEnvironment)
        skip = set(overrides) | {"GX_SCRIPT_STATE", "GX_SKIP_TESTS"}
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

    def test_capture_case_isolated_env_exact_args_and_crop(self):
        ambient = {
            "GX_SCRIPT_STATE": "/ambient/state.json",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_RUN_TESTS": "1",
            "GX_SKIP_TESTS": "0",
            "GX_RAW_OUTPUT": "1",
            "GX_GTAO": "1",
            "GX_WATER_AMBIENT": "1",
            "GX_DOCK_DISABLE": "1",
            "GX_SSR_BOUNCES": "2",
            "GX_SSR_NORMAL_FALLBACK_DEG": "60",
            "GX_SSR_HIZ_LEGACY_FEEDBACK": "1",
            "GX_REFLECTION_DEBUG": "1",
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run = root / "run"
            run.mkdir()
            binary = root / "gX_build"
            shot = root / "shot.png"
            yy, xx = np.mgrid[0:12, 0:16]
            pixels = np.zeros((12, 16, 3), dtype=np.uint8)
            pixels[..., 0] = (xx * 10).astype(np.uint8)
            pixels[..., 1] = (yy * 10).astype(np.uint8)
            pixels[..., 2] = ((xx + yy) * 5).astype(np.uint8)
            check.Image.fromarray(pixels, "RGB").save(shot)
            expected_crop = pixels[3:7, 2:7].astype(np.float32)
            fixture_calls = []
            scene_calls = []
            newest_calls = []
            dock_calls = []
            log = "\x1b[32mrenderer log\x1b[0m\n"

            def fake_fixture(half, water=True):
                fixture_calls.append((half, water))
                return {"half": half, "water": water}

            def fake_scene(*args, **kwargs):
                scene_calls.append((args, kwargs))
                return SimpleNamespace(stdout=log)

            def fake_newest(directory):
                newest_calls.append(directory)
                return shot

            def fake_dock(text, width, height):
                dock_calls.append((text, width, height))
                return (2, 3, 5, 4)

            with mock.patch.dict(os.environ, ambient, clear=True):
                before = dict(os.environ)
                with mock.patch.object(
                        check, "fixture", side_effect=fake_fixture):
                    with mock.patch.object(
                            check.audit, "run_scene", side_effect=fake_scene):
                        with mock.patch.object(
                                check.audit, "newest_shot",
                                side_effect=fake_newest):
                            with mock.patch.object(
                                    check.audit, "dock_viewport",
                                    side_effect=fake_dock):
                                for tag, (half, water), case_kwargs in EXPECTED_CASES:
                                    with self.subTest(tag=tag):
                                        image, output_log = check.capture_case(
                                            run, tag, half, water, binary,
                                            **case_kwargs)
                                        self.assertEqual(image.dtype, np.float32)
                                        self.assertEqual(image.shape, (4, 5, 3))
                                        self.assertTrue(np.array_equal(
                                            image, expected_crop))
                                        self.assertEqual(
                                            output_log, "renderer log\n")
                                        self.assertEqual(
                                            json.loads(
                                                (run / f"{tag}.json").read_text()),
                                            {"half": half, "water": water})
                                        self.assertEqual(
                                            json.loads(
                                                (run / tag / "input.json").read_text()),
                                            {"half": half, "water": water})
                                        self.assertEqual(
                                            (run / f"{tag}.log").read_text(),
                                            "renderer log\n")
                                        self.assertEqual(
                                            (run / tag / "renderer.log").read_text(),
                                            "renderer log\n")
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(
                fixture_calls,
                [(half, water) for _tag, (half, water), _kwargs in EXPECTED_CASES])
            self.assertEqual(
                newest_calls, [run / tag for tag, _args, _kwargs in EXPECTED_CASES])
            self.assertEqual(
                dock_calls, [("renderer log\n", 16, 12)] * len(EXPECTED_CASES))
            self.assertEqual(len(scene_calls), len(EXPECTED_CASES))
            for index, (tag, _case_args, _case_kwargs) in enumerate(EXPECTED_CASES):
                with self.subTest(tag=tag):
                    args, kwargs = scene_calls[index]
                    self.assertEqual(args[0], "--gfx")
                    self.assertEqual(len(args), 2)
                    env = args[1]
                    self.assertIsInstance(env, check.audit.SceneEnvironment)
                    expected_env = {
                        "GX_FIXED_DT": "0.0166666667",
                        "GX_DOCK_TRACE": "1",
                        "GX_GFX_PRESET_LOAD": str(run / f"{tag}.json"),
                        "GX_NO_SETTINGS_SAVE": "1",
                        "GX_SCRIPT_STATE": "0",
                        "GX_SKIP_TESTS": "1",
                    }
                    if tag in ("steps", "outside"):
                        expected_env.update({
                            "GX_AI_INPUT": "0.2 key 295 1",
                            "GX_WATER_RIPPLE_TEST": "1",
                            "GX_WATER_RIPPLE_TRACE": "1",
                            "GX_WATER_RIPPLE_TEST_AMP": "0.06",
                        })
                    if tag == "outside":
                        expected_env["GX_WATER_RIPPLE_TEST_OUTSIDE"] = "1"
                    for key, value in expected_env.items():
                        self.assertEqual(env[key], value)
                    actual_scenario_hooks = {
                        key: value for key, value in env.items()
                        if key == "GX_AI_INPUT" or key.startswith("GX_WATER_")
                    }
                    expected_scenario_hooks = {
                        key: value for key, value in expected_env.items()
                        if key == "GX_AI_INPUT" or key.startswith("GX_WATER_")
                    }
                    self.assertEqual(
                        actual_scenario_hooks, expected_scenario_hooks)
                    for key in (
                        "GX_LOG_FILE", "GX_RUN_TESTS", "GX_RAW_OUTPUT",
                        "GX_GTAO", "GX_WATER_AMBIENT", "GX_DOCK_DISABLE",
                        "GX_SSR_BOUNCES", "GX_SSR_NORMAL_FALLBACK_DEG",
                        "GX_SSR_HIZ_LEGACY_FEEDBACK", "GX_REFLECTION_DEBUG",
                    ):
                        self.assertNotIn(key, env)
                    self.assertEqual(kwargs, {
                        "binary": binary,
                        "width": 1024,
                        "height": 768,
                        "fps": None,
                        "frames": 30,
                        "shot_frame": 30,
                        "screenshot_dir": run / tag,
                        "extra_args": ("--gfx-editor",),
                    })

    def test_capture_gl_error_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run = root / "run"
            run.mkdir()
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="error GL_INVALID_OPERATION\n")):
                with self.assertRaisesRegex(
                        RuntimeError,
                        "water draw reported GL_INVALID_OPERATION"):
                    check.capture(
                        run, "default", {"name": "doc"},
                        root / "gX_build", {})

    def test_capture_cases_submits_exact_order_and_results(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            binary = Path(temporary) / "gX_build"
            events = []
            pool = FakePool(events)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                results = check.capture_cases(run, binary)
        for index, (key, function, args, kwargs) in enumerate(
                pool.submissions):
            expected = EXPECTED_CASES[index]
            self.assertEqual(key, expected[0])
            self.assertIs(function, check.capture_case)
            half, water = expected[1]
            self.assertEqual(args, (run, key, half, water, binary))
            self.assertEqual(kwargs, expected[2])
        self.assertEqual(pool.result_keys, list(EXPECTED_CASE_ORDER))
        self.assertEqual(results, valid_capture_results())
        submit_indices = [
            index for index, event in enumerate(events)
            if event[0] == "submit"]
        result_indices = [
            index for index, event in enumerate(events)
            if event[0] == "result"]
        self.assertLess(max(submit_indices), min(result_indices))
        self.assertEqual(events[-1], ("close", False))
        self.assertEqual(pool.closed, [False])

    def test_capture_cases_failure_cleanup_and_precedence(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            binary = Path(temporary) / "gX_build"
            results = valid_capture_results()
            results["small"] = RuntimeError("injected small failure")
            events = []
            pool = FakePool(events, results=results)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected small failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["default", "small"])
            self.assertEqual(pool.closed, [True])
            self.assertEqual(events[-1], ("close", True))
            results = valid_capture_results()
            results["default"] = RuntimeError("injected default failure")
            events = []
            pool = FakePool(
                events, results=results, submit_error="none")
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected default failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                ["default", "small"])
            self.assertEqual(pool.result_keys, ["default"])
            self.assertEqual(pool.closed, [True])
            events = []
            pool = FakePool(events, submit_error="none")
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected submit failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["default", "small"])
            self.assertEqual(pool.closed, [True])
            for label, error, message in (
                ("close", OSError("close failed"), "close failed"),
                ("empty", OSError(), "OSError"),
            ):
                with self.subTest(label=label):
                    events = []
                    pool = FakePool(events, close_error=error)
                    with mock.patch.object(
                            check, "ScenarioPool", return_value=pool):
                        with self.assertRaises(RuntimeError) as caught:
                            check.capture_cases(run, binary)
                    self.assertEqual(str(caught.exception), message)
                    self.assertEqual(pool.closed, [False])
            results = valid_capture_results()
            results["default"] = RuntimeError("injected default failure")
            events = []
            pool = FakePool(
                events, results=results, close_error=OSError("close failed"))
            stderr = io.StringIO()
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaisesRegex(
                            RuntimeError, "injected default failure"):
                        check.capture_cases(run, binary)
            self.assertEqual(
                stderr.getvalue(),
                "WATER_POOL_CHECK: FAIL — close failed\n")
            class InterruptPool(FakePool):
                def submit(self, key, function, *args, **kwargs):
                    if key == "none":
                        self.events.append(("submit-error", key))
                        raise KeyboardInterrupt("submit interrupt")
                    return super().submit(key, function, *args, **kwargs)
            events = []
            pool = InterruptPool(events, results=results)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "submit interrupt"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, [])
            self.assertEqual(pool.closed, [True])
            events = []
            results = valid_capture_results()
            results["default"] = KeyboardInterrupt("result interrupt")
            pool = FakePool(events, results=results)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaises(KeyboardInterrupt):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.closed, [True])
            events = []
            pool = FakePool(
                events, close_error=KeyboardInterrupt("cleanup interrupt"))
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "cleanup interrupt"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.closed, [False])
            self.assertEqual(events[-1], ("close", False))
            results = valid_capture_results()
            results["default"] = RuntimeError("injected default failure")
            events = []
            pool = FakePool(
                events, results=results,
                close_error=KeyboardInterrupt("cleanup interrupt"))
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "cleanup interrupt"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.closed, [True])
            self.assertEqual(events[-1], ("close", True))

    def test_checks_success_metrics_report_and_output(self):
        outcome = self.invoke_checks()
        self.assertIsNone(outcome.error)
        self.assertIsNone(outcome.result)
        self.assertEqual(outcome.stdout, PASS_LINE)
        self.assertTrue(outcome.report_exists)
        self.assertEqual(
            outcome.report, expected_report(outcome.metrics))
        self.assertEqual(len(outcome.events), 2)
        self.assertEqual(outcome.events[0], "source")
        self.assertEqual(
            outcome.events[1],
            ("capture", outcome.run_path, Path("/fake/binary")))
        self.assertEqual(len(outcome.compare_calls), 7)
        self.assertEqual(len(outcome.mask_calls), 2)
        self.assertEqual(outcome.mask_calls[0][1],
                         check.POOL_HALF + check.POOL_MARGIN)
        self.assertEqual(outcome.mask_calls[1][1], check.CORE_HALF)
        self.assertEqual(
            outcome.mask_calls[0][0], outcome.cases["small"][0].shape)
        self.assertEqual(
            outcome.mask_calls[1][0], outcome.cases["small"][0].shape)
        plane_y = check.fixture(check.POOL_HALF)["water"]["planeHeight"]
        camera = check.camera()
        for mask_call in outcome.mask_calls:
            self.assertEqual(mask_call[2], plane_y)
            self.assertEqual(mask_call[3], camera)
        outside_mask = outcome.mask_calls[0][4]
        core_mask = outcome.mask_calls[1][4]
        calls = outcome.compare_calls
        for index in (0, 1, 2, 3, 5, 6):
            self.assertIs(calls[index][2], outside_mask)
        self.assertIs(calls[4][2], core_mask)
        self.assertIs(calls[0][0], outcome.cases["small"][0])
        self.assertIs(calls[0][1], outcome.cases["default"][0])
        self.assertIs(calls[1][0], outcome.cases["small"][0])
        self.assertIs(calls[1][1], outcome.cases["none"][0])
        self.assertIs(calls[2][0], outcome.cases["small"][0])
        self.assertIs(calls[2][1], outcome.cases["none"][0])
        self.assertIs(calls[3][0], outcome.cases["default"][0])
        self.assertIs(calls[3][1], outcome.cases["none"][0])
        self.assertIs(calls[4][0], outcome.cases["small"][0])
        self.assertIs(calls[4][1], outcome.cases["default"][0])
        self.assertIs(calls[5][0], outcome.cases["small"][0])
        self.assertIs(calls[5][1], outcome.cases["repeat"][0])
        self.assertIs(calls[6][0], outcome.cases["steps"][0])
        self.assertIs(calls[6][1], outcome.cases["outside"][0])

    def test_checks_validation_failures_cover_all_thresholds(self):
        def small_default_min(metrics):
            metrics[0]["outside_changed"] = 19999

        def default_none_min(metrics):
            metrics[3]["outside_changed"] = 19999

        def residual_max(metrics):
            metrics[1]["outside_changed"] = 2001

        def inside_min(metrics):
            metrics[2]["inside_changed"] = 199999

        def core_max(metrics):
            metrics[4]["inside_changed"] = 33

        def repeat_drift(metrics):
            metrics[5].update(max=1.0, changed_2=1)

        def outside_drift(metrics):
            metrics[6].update(max=1.0, changed_2=1)

        cases = (
            ("small-default-min", small_default_min, 4, 4,
             "small_vs_default outside change: too small: "
             "19999 < 20000"),
            ("default-none-min", default_none_min, 4, 4,
             "default_vs_none outside change: too small: "
             "19999 < 20000"),
            ("residual-max", residual_max, 4, 4,
             "small_vs_none outside residual: too large: 2001 > 2000"),
            ("inside-min", inside_min, 4, 4,
             "small_vs_none inside change: too small: 199999 < 200000"),
            ("core-max", core_max, 4, 4,
             "small_vs_default core: interior changed beyond tolerance:"),
            ("repeat", repeat_drift, 4, 4, "repeat: not exact:"),
            ("steps-few", None, 2, 4,
             "footstep fixture spawned too few ripples:"),
            ("outside-count", None, 4, 3,
             "outside footstep was not rejected:"),
            ("outside-exact", outside_drift, 4, 4,
             "outside footstep: not exact:"),
        )
        for label, mutate, steps_count, outside_count, expected in cases:
            with self.subTest(label=label):
                metrics = valid_comparison_metrics()
                if mutate is not None:
                    mutate(metrics)
                outcome = self.invoke_checks(
                    metrics=metrics, steps_count=steps_count,
                    outside_count=outside_count)
                self.assertIsInstance(outcome.error, RuntimeError)
                message = str(outcome.error)
                self.assertIn(expected, message)
                self.assertTrue(
                    message.endswith(
                        "; evidence retained at " + str(outcome.run_path)))
                self.assertEqual(outcome.stdout, "")
                self.assertTrue(outcome.report_exists)
                self.assertEqual(
                    outcome.report,
                    expected_report(
                        metrics, steps_count, outside_count))

    def test_checks_capture_and_report_write_failures(self):
        outcome = self.invoke_checks(
            capture_error=RuntimeError("injected capture failure"))
        self.assertIsInstance(outcome.error, RuntimeError)
        self.assertEqual(str(outcome.error), "injected capture failure")
        self.assertEqual(outcome.stdout, "")
        self.assertEqual(len(outcome.runs), 1)
        self.assertFalse(outcome.report_exists)
        outcome = self.invoke_checks(write_error=OSError("disk full"))
        self.assertIsInstance(outcome.error, OSError)
        self.assertEqual(str(outcome.error), "disk full")
        self.assertEqual(outcome.stdout, "")
        self.assertEqual(len(outcome.runs), 1)
        self.assertFalse(outcome.report_exists)
        self.assertEqual(len(outcome.compare_calls), 7)

    def test_main_missing_binary_errors_and_settings_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stdout = io.StringIO()
            stderr = io.StringIO()
            missing = root / "missing"
            out = root / "out"
            with mock.patch.object(
                    sys, "argv",
                    ["water_pool_check.py", "--binary", str(missing),
                     "--out", str(out)]):
                with mock.patch.object(check, "checks") as checks:
                    with contextlib.redirect_stdout(stdout):
                        with contextlib.redirect_stderr(stderr):
                            code = check.main()
            self.assertEqual(code, 1)
            self.assertEqual(stdout.getvalue(), "")
            self.assertEqual(
                stderr.getvalue(),
                f"WATER_POOL_CHECK: missing binary {missing}\n")
            checks.assert_not_called()
            binary = root / "gX_build"
            binary.write_bytes(b"x")
            events = []

            @contextlib.contextmanager
            def fake_settings():
                events.append("settings-enter")
                try:
                    yield
                finally:
                    events.append("settings-exit")

            def fake_checks(path, selected):
                events.append(("checks", path, selected))

            with mock.patch.object(
                    sys, "argv",
                    ["water_pool_check.py", "--binary", str(binary),
                     "--out", str(out)]):
                with mock.patch.object(
                        check.audit, "settings_preserved",
                        new=fake_settings):
                    with mock.patch.object(
                            check, "checks", side_effect=fake_checks):
                        with contextlib.redirect_stdout(io.StringIO()):
                            code = check.main()
            self.assertEqual(code, 0)
            self.assertEqual(events, [
                "settings-enter",
                ("checks", out.resolve(), binary.resolve()),
                "settings-exit",
            ])
            for failure in (RuntimeError("boom"), OSError("disk")):
                with self.subTest(failure=type(failure).__name__):
                    events.clear()
                    stderr = io.StringIO()
                    with mock.patch.object(
                            sys, "argv",
                            ["water_pool_check.py", "--binary",
                             str(binary), "--out", str(out)]):
                        with mock.patch.object(
                                check.audit, "settings_preserved",
                                new=fake_settings):
                            with mock.patch.object(
                                    check, "checks", side_effect=failure):
                                with contextlib.redirect_stdout(io.StringIO()):
                                    with contextlib.redirect_stderr(stderr):
                                        code = check.main()
                    self.assertEqual(code, 1)
                    self.assertEqual(events, [
                        "settings-enter", "settings-exit"])
                    self.assertEqual(
                        stderr.getvalue(),
                        f"WATER_POOL_CHECK: FAIL — {failure}\n")

    def test_gate_source_manifest_matches_contract(self):
        source = (check.audit.ROOT / "scripts" /
                  "water_pool_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("no_scene_clean", "scenario_env",
             "    environment = audit.scene_env({}, clean=True)",
             "    environment = audit.scene_env({}, clean=False)"),
            ("no_local_strip", "scenario_env",
             "    strip_scenario_hooks(environment)\n", ""),
            ("no_cursor_prefix", None, '"GX_CURSOR_", ', ""),
            ("no_dock_prefix", None, '"GX_DEBUG_", "GX_DOCK_",', '"GX_DEBUG_",'),
            ("no_glass_prefix", None, '"GX_GLASS_", ', ""),
            ("no_script_prefix", None, '"GX_SCRIPT_",\n', "\n"),
            ("no_ssr_prefix", None, '"GX_SSR_", ', ""),
            ("no_raw_output_key", None, '"GX_RAW_OUTPUT",\n', ''),
            ("no_reflection_debug_key", None, '"GX_REFLECTION_DEBUG", ', ""),
            ("no_run_tests_key", None, '"GX_RUN_TESTS", ', ''),
            ("no_gtao_key", None, ', "GX_GTAO",\n', ",\n"),
            ("no_dump_suffix", "strip_scenario_hooks",
             '                or (key.startswith("GX_") '
             'and key.endswith("_DUMP"))):',
             "                ):"),
            ("no_script_state", "scenario_env",
             '    environment["GX_SCRIPT_STATE"] = "0"',
             '    environment["GX_SCRIPT_STATE"] = "1"'),
            ("no_skip_tests_pin", "scenario_env",
             '    environment["GX_SKIP_TESTS"] = "1"', ""),
            ("capture_scene", "capture", '"--gfx"', '"--title"'),
            ("capture_dt", "capture",
             '"GX_FIXED_DT": "0.0166666667"',
             '"GX_FIXED_DT": "0.0166666666"'),
            ("capture_width", "capture", "width=width,", "width=width - 1,"),
            ("capture_height", "capture", "height=height,",
             "height=height - 1,"),
            ("capture_frames", "capture", "frames=30,", "frames=29,"),
            ("capture_fps", "capture", "fps=None,", "fps=60,"),
            ("capture_shot_frame", "capture", "shot_frame=30,",
             "shot_frame=31,"),
            ("capture_extra_args", "capture", '("--gfx-editor",)',
             '("--editor",)'),
            ("capture_gl_check", "capture",
             'if "GL_INVALID_OPERATION" in log:', "if False:"),
            ("capture_crop", "capture",
             "return image[y:y + height, x:x + width], log",
             "return image[y:y + height - 1, x:x + width], log"),
            ("case_order", None,
             '    ("default", (20.0, True), {}),\n'
             '    ("small", (POOL_HALF, True), {}),',
             '    ("small", (POOL_HALF, True), {}),\n'
             '    ("default", (20.0, True), {}),'),
            ("case_footsteps", None,
             '    ("steps", (POOL_HALF, True), {"footsteps": True}),',
             '    ("steps", (POOL_HALF, True), {"footsteps": False}),'),
            ("close_cancel", "capture_cases",
             "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("cleanup_empty", "capture_cases",
             "message = str(error) or type(error).__name__",
             "message = str(error)"),
            ("source_check", "checks", "    source_checks()\n", "    pass\n"),
            ("report_path", "checks",
             '(run / "report.json").write_text',
             '(run / "other.json").write_text'),
            ("failure_text", "checks", "evidence retained at",
             "evidence at"),
            ("outside_min", None, "OUTSIDE_MIN = 20000",
             "OUTSIDE_MIN = 19999"),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
            ("parallel_jobs", None, "PARALLEL_JOBS = 4", "PARALLEL_JOBS = 1"),
            ("main_missing_guard", "main",
             "    if not args.binary.is_file():", "    if False:"),
            ("main_settings", "main",
             "        with audit.settings_preserved():",
             "        if True:"),
            ("main_error_handler", "main",
             "    except (OSError, RuntimeError) as error:",
             "    except (OSError,) as error:"),
            ("main_guard", None, 'if __name__ == "__main__":', "if False:"),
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
