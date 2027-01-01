#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the specular-occlusion gate: formula/source
#   controls, local capture parity, orchestration, isolation and cleanup.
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

import gfx_specular_occlusion_check as check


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
EXPECTED_CASES = (
    ("forward_off", "0", False),
    ("forward_on", "1", False),
    ("ssr_off", "0", True),
    ("ssr_on", "1", True),
)
EXPECTED_GATE_SOURCE_DIGEST = (
    "fee19da959923fdaeae85fe3e8597ea958600b469d265a38a2f8640b995dd457")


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


def forward_images():
    off = np.zeros((10, 10, 3), dtype=np.float32)
    on = np.full((10, 10, 3), 5.0, dtype=np.float32)
    return off, on


def ssr_images():
    off = np.full((10, 10, 3), 100.0, dtype=np.float32)
    on = np.zeros((10, 10, 3), dtype=np.float32)
    return off, on


class SpecularOcclusionTests(unittest.TestCase):
    def test_full_ao_is_fully_occluded(self):
        self.assertAlmostEqual(check.specular_ao(1.0, 1.0, 0.5), 1.0)

    def test_zero_ao_is_zero(self):
        self.assertAlmostEqual(check.specular_ao(0.0, 0.5, 0.5), 0.0)

    def test_glossy_face_on_is_less_occluded(self):
        self.assertGreater(check.specular_ao(0.2, 1.0, 0.03), 0.2)

    def test_rough_converges_to_ao(self):
        self.assertAlmostEqual(check.specular_ao(0.2, 0.5, 1.0), 0.2, places=2)

    def test_bounds_are_finite(self):
        for ao in (0.0, 0.2, 0.5, 1.0):
            for ndotv in (0.0, 0.25, 0.5, 1.0):
                for roughness in (0.0, 0.03, 0.2, 0.5, 1.0):
                    value = check.specular_ao(ao, ndotv, roughness)
                    self.assertGreaterEqual(value, 0.0)
                    self.assertLessEqual(value, 1.0)

    def test_source_wiring(self):
        check.source_checks()

    def test_source_wiring_errors_and_utf8_reads(self):
        with mock.patch.object(
                Path, "read_text", side_effect=OSError("unreadable")) as read:
            with self.assertRaisesRegex(OSError, "unreadable"):
                check.source_checks()
        read.assert_called_once()
        self.assertEqual(read.call_args.kwargs, {"encoding": "utf-8"})
        real_read = Path.read_text

        def missing_shader(path, *args, **kwargs):
            text = real_read(path, *args, **kwargs)
            if str(path).endswith("standard.frag"):
                return text.replace("float gX_SpecularOcclusion", "float X")
            return text

        with mock.patch.object(Path, "read_text", new=missing_shader):
            with self.assertRaisesRegex(
                    RuntimeError, "standard.frag missing"):
                check.source_checks()
        self.assertEqual(check.formula_checks(), None)
        with mock.patch.object(check, "specular_ao", return_value=0.5):
            with self.assertRaisesRegex(RuntimeError, "AO=1"):
                check.formula_checks()
        real_ao = check.specular_ao

        def broken_zero(ao, ndotv, roughness):
            if (ao, ndotv, roughness) == (1.0, 1.0, 0.5):
                return 1.0
            if ao == 0.0:
                return 0.2
            return real_ao(ao, ndotv, roughness)

        with mock.patch.object(
                check, "specular_ao", side_effect=broken_zero):
            with self.assertRaisesRegex(RuntimeError, "AO=0"):
                check.formula_checks()


class SpecPoolTests(unittest.TestCase):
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
        self.assertEqual(calls, {"first": {}, "second": {"frames": 12}})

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
        started = threading.Event()
        release = threading.Event()
        ran = []

        def first():
            started.set()
            release.wait(5)
            ran.append("first")

        def queued():
            ran.append("queued")

        pool = check.ScenarioPool(jobs=1)
        pool.submit("first", first)
        self.assertTrue(started.wait(5))
        pool.submit("queued", queued)
        pool._futures["queued"].add_done_callback(
            lambda _future: release.set())
        pool.close(cancel=True)
        self.assertEqual(ran, ["first"])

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

    def test_scenario_pool_close_waits_after_wait_interrupt(self):
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def work():
            started.set()
            release.wait(5)
            finished.set()

        batches = []
        timers = []
        real_wait = check.wait_for_futures

        def interrupting_wait(futures, *args, **kwargs):
            batches.append(list(futures))
            if len(batches) == 1:
                raise KeyboardInterrupt("wait interrupt")
            self.assertFalse(finished.is_set())
            timer = threading.Timer(0.05, release.set)
            timers.append(timer)
            timer.start()
            return real_wait(futures, *args, **kwargs)

        with mock.patch.object(
                check, "wait_for_futures",
                side_effect=interrupting_wait):
            pool = check.ScenarioPool(jobs=1)
            pool.submit("work", work)
            self.assertTrue(started.wait(5))
            try:
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "wait interrupt"):
                    pool.close()
            finally:
                release.set()
                for timer in timers:
                    timer.cancel()
        self.assertTrue(finished.is_set())
        self.assertEqual(len(batches), 2)
        self.assertTrue(all(len(batch) == 1 for batch in batches))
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


class SpecEnvironmentTests(unittest.TestCase):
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
        ambient["GX_T_SPECOCCL"] = "9"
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
                "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_LOG_FILE"):
            self.assertNotIn(key, raw)
        overrides = {
            "GX_FIXED_DT": "0.0166666667",
            "GX_DOCK_TRACE": "1",
            "GX_GFX_PRESET_LOAD": "/preset.json",
            "GX_AI_INPUT": "0.2 key 295 1",
            "GX_GTAO": "1",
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


class SpecCaptureTests(unittest.TestCase):
    def test_capture_exact_env_args_and_missing_shot(self):
        ambient = {
            "GX_RUN_TESTS": "1",
            "GX_SKIP_TESTS": "0",
            "GX_T_SPECOCCL": "9",
            "GX_MATERIAL_DEBUG_MODE": "baseColorMap",
            "GX_LOG_FILE": "/ambient/log",
            "GX_T_AMBIENT_HOOK": "x",
        }
        image = np.ones((4, 5, 3), dtype=np.float32)
        shot = Path("/tmp/shot.png")
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="scene log")) as scene:
                with mock.patch.object(
                        check.audit, "newest_shot",
                        return_value=shot) as newest:
                    with mock.patch.object(
                            check.audit, "load_rgb",
                            return_value=image) as load:
                        result = check.capture("1", shot.parent, ssr=True)
            self.assertEqual(dict(os.environ), before)
        self.assertIs(result, image)
        args, kwargs = scene.call_args
        self.assertEqual(args[0], "--showcase")
        environment = args[1]
        self.assertIsInstance(environment, check.audit.SceneEnvironment)
        expected = {
            "GX_SKIP_TESTS": "1",
            "GX_FIXED_DT": "0.0166666667",
            "GX_T_SSAO": "1",
            "GX_T_SPECOCCL": "1",
            "GX_T_SPECOCCL_FORCE_AO": "0.2",
            "GX_T_SSR": "1",
            "GX_T_TAA": "0",
            "GX_T_BLOOM": "0",
            "GX_T_FOG": "0",
            "GX_SCRIPT_STATE": "0",
        }
        for key, value in expected.items():
            self.assertEqual(environment[key], value, key)
        for key in ambient:
            if key in expected:
                continue
            self.assertNotIn(key, environment, key)
        self.assertEqual(kwargs, {
            "width": 1024, "height": 768, "frames": 45, "fps": 60,
            "shot_frame": 40, "screenshot_dir": shot.parent,
            "timeout": 180, "check": True,
        })
        newest.assert_called_once_with(shot.parent)
        load.assert_called_once_with(shot)
        for strength, ssr in (
                ("0", False), ("0", True), ("1", False), ("1", True)):
            with self.subTest(strength=strength, ssr=ssr):
                with mock.patch.object(
                        check.audit, "run_scene",
                        return_value=SimpleNamespace(stdout="log")) as scene2:
                    with mock.patch.object(
                            check.audit, "newest_shot",
                            return_value=shot):
                        with mock.patch.object(
                                check.audit, "load_rgb",
                                return_value=image):
                            check.capture(strength, shot.parent, ssr=ssr)
                env2 = scene2.call_args.args[1]
                self.assertEqual(env2["GX_T_SPECOCCL"], strength)
                self.assertEqual(env2["GX_T_SSR"], "1" if ssr else "0")
        with mock.patch.object(
                check.audit, "run_scene",
                return_value=SimpleNamespace(stdout="log tail")):
            with mock.patch.object(
                    check.audit, "newest_shot", return_value=None):
                with self.assertRaisesRegex(
                        RuntimeError,
                        "no capture for strength 0: log tail"):
                    check.capture("0", shot.parent, ssr=False)

    def test_capture_case_directory_args_and_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            image = np.ones((2, 2, 3), dtype=np.float32)
            with mock.patch.object(
                    check, "capture", return_value=image) as capture:
                result = check.capture_case(base, "ssr_on", "1", True)
            self.assertIs(result, image)
            directory = base / "ssr_on"
            self.assertTrue(directory.is_dir())
            capture.assert_called_once_with("1", directory, ssr=True)
            with mock.patch.object(
                    check, "capture",
                    side_effect=RuntimeError("capture failed")):
                with self.assertRaisesRegex(
                        RuntimeError, "capture failed"):
                    check.capture_case(base, "failed", "0", False)
            self.assertTrue((base / "failed").is_dir())


class SpecMetricTests(unittest.TestCase):
    def test_ab_metrics_and_shape_mismatch(self):
        off, on = forward_images()
        off2, on2, mean, max_diff, frac = check.ab_metrics(off, on)
        self.assertIs(off2, off)
        self.assertIs(on2, on)
        self.assertAlmostEqual(mean, 5.0)
        self.assertEqual(max_diff, 5.0)
        self.assertAlmostEqual(frac, 1.0)
        with self.assertRaisesRegex(RuntimeError, "capture size mismatch"):
            check.ab_metrics(off, on[:4])
        low = on.copy()
        low[0, 0, :] = 0.0
        metrics = check.ab_metrics(off, low)
        self.assertEqual(metrics[4], 0.99)
        exact_two = np.zeros((10, 10, 3), dtype=np.float32)
        exact_two[0, 0, :] = 2.0
        self.assertEqual(check.ab_metrics(off, exact_two)[4], 0.0)
        above_two = exact_two.copy()
        above_two[0, 0, :] = 2.001
        self.assertEqual(check.ab_metrics(off, above_two)[4], 0.01)

    def test_forward_pair_boundaries_and_messages(self):
        off, on = forward_images()
        self.assertEqual(check.validate_forward_pair(off, on),
                         (5.0, 5.0, 1.0))
        for on_value, message in (
                (0.004, "forward specular-occlusion A/B mean too small"),
                (3.9, "forward specular-occlusion A/B max too small")):
            with self.subTest(on_value=on_value):
                weak = np.full((10, 10, 3), on_value, dtype=np.float32)
                with self.assertRaisesRegex(RuntimeError, message):
                    check.validate_forward_pair(off, weak)
        frac_off = np.zeros((100, 100, 3), dtype=np.float32)
        frac_on = np.zeros((100, 100, 3), dtype=np.float32)
        frac_on[0, :4, :] = 50.0
        with self.assertRaisesRegex(
                RuntimeError, "affected fraction too small"):
            check.validate_forward_pair(frac_off, frac_on)
        boundary_off = np.zeros((100, 100, 3), dtype=np.float64)
        boundary_on = np.zeros((100, 100, 3), dtype=np.float64)
        boundary_on[0, :5, :] = 4.0
        boundary_on[1, :30, :] = 1.0
        mean, max_diff, frac = check.validate_forward_pair(
            boundary_off, boundary_on)
        self.assertAlmostEqual(mean, 0.005)
        self.assertEqual(max_diff, 4.0)
        self.assertAlmostEqual(frac, 0.0005)
        self.assertEqual(check.validate_forward_pair(
            boundary_off, boundary_on), (mean, max_diff, frac))
        exact_boundary = check.ab_metrics(boundary_off, boundary_on)
        self.assertEqual(exact_boundary[2], 0.005)
        self.assertEqual(exact_boundary[3], 4.0)
        self.assertEqual(exact_boundary[4], 0.0005)

    def test_ssr_pair_boundaries_luma_and_serial_helpers(self):
        off, on = ssr_images()
        self.assertEqual(check.validate_ssr_pair(off, on),
                         (100.0, 100.0, 1.0))
        for on_value, message in (
                (off - 0.4, "SSR specular-occlusion A/B mean too small"),
                (off - 1.0, "SSR specular-occlusion A/B max too small")):
            with self.subTest(on_value=on_value):
                weak = np.asarray(on_value, dtype=np.float32)
                with self.assertRaisesRegex(RuntimeError, message):
                    check.validate_ssr_pair(off, weak)
        frac_off = np.zeros((100, 100, 3), dtype=np.float32)
        frac_on = np.zeros((100, 100, 3), dtype=np.float32)
        frac_on[0, :4, :] = 2000.0
        with self.assertRaisesRegex(
                RuntimeError, "affected fraction too small"):
            check.validate_ssr_pair(frac_off, frac_on)
        with self.assertRaisesRegex(RuntimeError, "did not attenuate"):
            check.validate_ssr_pair(
                np.zeros((10, 10, 3), dtype=np.float32),
                np.full((10, 10, 3), 100.0, dtype=np.float32))
        boundary_off = np.zeros((100, 100, 3), dtype=np.float64)
        boundary_on = np.zeros((100, 100, 3), dtype=np.float64)
        boundary_on[0, :50, :] = 8.0
        boundary_on[1:47, :, :] = 1.0
        with mock.patch.object(
                check.audit, "mean_luma", side_effect=[0.0, 100.0]):
            mean, max_diff, frac = check.validate_ssr_pair(
                boundary_off, boundary_on)
        self.assertAlmostEqual(mean, 0.5)
        self.assertEqual(max_diff, 8.0)
        self.assertAlmostEqual(frac, 0.005)
        with mock.patch.object(
                check.audit, "mean_luma", side_effect=[99.0, 100.0]):
            with self.assertRaisesRegex(
                    RuntimeError, "did not attenuate"):
                check.validate_ssr_pair(off, on)
        with mock.patch.object(
                check.audit, "mean_luma", side_effect=[98.999, 100.0]):
            self.assertEqual(check.validate_ssr_pair(off, on),
                             (100.0, 100.0, 1.0))
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary) / "first"
            base.mkdir()
            second = Path(temporary) / "second"
            second.mkdir()

            @contextlib.contextmanager
            def fake_temp(**kwargs):
                yield str(base)

            @contextlib.contextmanager
            def fake_temp_two(**kwargs):
                yield str(second)

            with mock.patch.object(
                    check.tempfile, "TemporaryDirectory",
                    side_effect=fake_temp):
                with mock.patch.object(
                        check, "capture", side_effect=[off, on]) as cap:
                    self.assertEqual(
                        check.live_forward_ab(), (100.0, 100.0, 1.0))
                self.assertEqual(cap.call_args_list[0].args[0], "0")
                self.assertEqual(cap.call_args_list[1].args[0], "1")
            with mock.patch.object(
                    check.tempfile, "TemporaryDirectory",
                    side_effect=fake_temp_two):
                with mock.patch.object(
                        check, "capture",
                        side_effect=[off, on]) as cap_two:
                    self.assertEqual(
                        check.live_ssr_ab(), (100.0, 100.0, 1.0))
                self.assertEqual(cap_two.call_args_list[0].args[0], "0")
                self.assertEqual(cap_two.call_args_list[1].args[0], "1")


class SpecOrchestrationTests(unittest.TestCase):
    def base_results(self):
        off, on = forward_images()
        return {
            "forward_off": off,
            "forward_on": on,
            "ssr_off": ssr_images()[0],
            "ssr_on": ssr_images()[1],
        }

    def test_run_live_cases_exact_order_results_and_events(self):
        binary = Path("/tmp/base")
        results = self.base_results()
        events = []
        pool = FakePool(events, results)
        forward, ssr = check.run_live_cases(binary, pool)
        self.assertEqual(forward, (5.0, 5.0, 1.0))
        self.assertEqual(ssr, (100.0, 100.0, 1.0))
        self.assertEqual(
            [item[0] for item in pool.submissions],
            ["forward_off", "forward_on", "ssr_off", "ssr_on"])
        for index, (key, function, args, kwargs) in enumerate(
                pool.submissions):
            tag, strength, ssr_flag = check.CAPTURE_CASES[index]
            self.assertEqual(key, tag)
            self.assertIs(function, check.capture_case)
            self.assertEqual(args, (binary, tag, strength, ssr_flag))
            self.assertEqual(kwargs, {})
        self.assertEqual(pool.result_keys, [
            "forward_off", "forward_on", "ssr_off", "ssr_on"])
        self.assertEqual(events, [
            ("submit", "forward_off"), ("submit", "forward_on"),
            ("submit", "ssr_off"), ("submit", "ssr_on"),
            ("result", "forward_off"), ("result", "forward_on"),
            ("result", "ssr_off"), ("result", "ssr_on"),
        ])

    def test_run_live_cases_precedence_and_failures(self):
        binary = Path("/tmp/base")
        results = self.base_results()
        results["forward_on"] = np.zeros((10, 10, 3), dtype=np.float32)
        results["ssr_off"] = RuntimeError("ssr launch failed")
        events = []
        pool = FakePool(events, results)
        with self.assertRaisesRegex(
                RuntimeError, "forward specular-occlusion A/B mean too small"):
            check.run_live_cases(binary, pool)
        self.assertEqual(pool.result_keys, [
            "forward_off", "forward_on"])
        results = self.base_results()
        results["forward_off"] = RuntimeError("forward failed")
        events = []
        pool = FakePool(events, results)
        with self.assertRaisesRegex(RuntimeError, "forward failed"):
            check.run_live_cases(binary, pool)
        self.assertEqual(pool.result_keys, ["forward_off"])
        results = self.base_results()
        events = []
        pool = FakePool(events, results, submit_error="forward_on")
        with self.assertRaisesRegex(
                RuntimeError, "injected submit failure"):
            check.run_live_cases(binary, pool)
        self.assertEqual(pool.result_keys, ["forward_off"])
        self.assertEqual(
            [item[0] for item in pool.submissions], ["forward_off"])
        results = self.base_results()
        events = []
        pool = FakePool(events, results, submit_error="ssr_on")
        with self.assertRaisesRegex(
                RuntimeError, "injected submit failure"):
            check.run_live_cases(binary, pool)
        self.assertEqual(pool.result_keys, [
            "forward_off", "forward_on", "ssr_off"])
        self.assertEqual(
            [item[0] for item in pool.submissions],
            ["forward_off", "forward_on", "ssr_off"])
        results = self.base_results()
        results["forward_on"] = np.full(
            (10, 10, 3), 0.01, dtype=np.float32)
        events = []
        pool = FakePool(events, results, submit_error="ssr_on")
        with self.assertRaisesRegex(
                RuntimeError, "forward specular-occlusion A/B max too small"):
            check.run_live_cases(binary, pool)
        self.assertEqual(pool.result_keys, ["forward_off", "forward_on"])
        self.assertEqual(
            [item[0] for item in pool.submissions],
            ["forward_off", "forward_on", "ssr_off"])

        class InterruptPool(FakePool):
            def submit(self, key, function, *args, **kwargs):
                if key == "ssr_off":
                    raise KeyboardInterrupt("submit interrupt")
                return super().submit(key, function, *args, **kwargs)

        pool = InterruptPool([], self.base_results())
        with self.assertRaisesRegex(
                KeyboardInterrupt, "submit interrupt"):
            check.run_live_cases(binary, pool)
        self.assertEqual(pool.result_keys, [])
        results = self.base_results()
        results["forward_off"] = KeyboardInterrupt("exec interrupt")
        pool = FakePool([], results)
        with self.assertRaisesRegex(
                KeyboardInterrupt, "exec interrupt"):
            check.run_live_cases(binary, pool)
        self.assertEqual(pool.result_keys, ["forward_off"])

    def invoke_parallel(self, *, case_error=None, case_result=None,
                        close_error=None, temp_error=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        pool = FakePool(close_error=close_error)
        temps = []

        class FakeTemp:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
                self.name = str(base)
                self.cleanup_calls = 0
                self.error = temp_error
                temps.append(self)

            def cleanup(self):
                self.cleanup_calls += 1
                if self.error is not None:
                    raise self.error

        def fake_cases(case_base, used_pool):
            self.assertEqual(case_base, base)
            self.assertIs(used_pool, pool)
            if case_error is not None:
                raise case_error
            return case_result

        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(
                check.tempfile, "TemporaryDirectory", FakeTemp):
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with mock.patch.object(
                        check, "run_live_cases",
                        side_effect=fake_cases):
                    with contextlib.redirect_stdout(stdout):
                        with contextlib.redirect_stderr(stderr):
                            try:
                                result = check.live_parallel()
                                error = None
                            except BaseException as exc:
                                result = None
                                error = exc
        return SimpleNamespace(
            result=result, error=error, stdout=stdout.getvalue(),
            stderr=stderr.getvalue(), pool=pool, temps=temps)

    def test_live_parallel_cleanup_errors_and_interrupts(self):
        result = self.invoke_parallel(case_result=("f", "s"))
        self.assertIsNone(result.error)
        self.assertEqual(result.result, ("f", "s"))
        self.assertEqual(result.pool.closed, [False])
        self.assertEqual(len(result.temps), 1)
        self.assertEqual(result.temps[0].kwargs, {
            "prefix": "gx-spec-ao-", "dir": "/tmp/opencode"})
        self.assertEqual(result.temps[0].cleanup_calls, 1)
        result = self.invoke_parallel(
            case_error=RuntimeError("primary failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "primary failed")
        self.assertEqual(result.pool.closed, [True])
        result = self.invoke_parallel(
            case_result=("f", "s"), close_error=OSError())
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "OSError")
        self.assertEqual(result.pool.closed, [False])
        result = self.invoke_parallel(
            case_result=("f", "s"),
            close_error=OSError("close failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "close failed")
        self.assertEqual(result.pool.closed, [False])
        result = self.invoke_parallel(
            case_error=RuntimeError("primary failed"), close_error=OSError())
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "primary failed")
        self.assertEqual(
            result.stderr, "SPECULAR_OCCLUSION: FAIL — OSError\n")
        self.assertEqual(result.pool.closed, [True])
        result = self.invoke_parallel(
            case_error=RuntimeError("primary failed"),
            close_error=OSError("close failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "primary failed")
        self.assertEqual(
            result.stderr, "SPECULAR_OCCLUSION: FAIL — close failed\n")
        self.assertEqual(result.pool.closed, [True])
        result = self.invoke_parallel(
            case_result=("f", "s"),
            close_error=KeyboardInterrupt("close interrupt"))
        self.assertIsInstance(result.error, KeyboardInterrupt)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.pool.closed, [False])
        result = self.invoke_parallel(
            case_error=RuntimeError("primary failed"),
            close_error=KeyboardInterrupt("close interrupt"))
        self.assertIsInstance(result.error, KeyboardInterrupt)
        self.assertEqual(result.pool.closed, [True])
        result = self.invoke_parallel(
            case_result=("f", "s"), temp_error=OSError("rmtree failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "rmtree failed")
        self.assertEqual(result.pool.closed, [False])
        self.assertEqual(result.temps[0].cleanup_calls, 1)
        result = self.invoke_parallel(
            case_error=RuntimeError("primary failed"),
            temp_error=OSError("rmtree failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "primary failed")
        self.assertEqual(
            result.stderr, "SPECULAR_OCCLUSION: FAIL — rmtree failed\n")
        self.assertEqual(result.pool.closed, [True])
        result = self.invoke_parallel(
            case_error=KeyboardInterrupt("stop"),
            temp_error=OSError("rmtree failed"))
        self.assertIsInstance(result.error, KeyboardInterrupt)
        self.assertEqual(
            result.stderr, "SPECULAR_OCCLUSION: FAIL — rmtree failed\n")
        self.assertEqual(result.pool.closed, [True])
        result = self.invoke_parallel(
            case_result=("f", "s"), close_error=OSError("close failed"),
            temp_error=OSError("rmtree failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "close failed")
        self.assertEqual(result.temps[0].cleanup_calls, 1)
        result = self.invoke_parallel(
            case_error=RuntimeError("primary failed"),
            close_error=KeyboardInterrupt("close interrupt"),
            temp_error=OSError("rmtree failed"))
        self.assertIsInstance(result.error, KeyboardInterrupt)
        self.assertEqual(result.temps[0].cleanup_calls, 1)


class SpecMainAndContractTests(unittest.TestCase):
    def test_main_success_error_and_keyboard_interrupt(self):
        with mock.patch.object(
                check, "source_checks") as source:
            with mock.patch.object(
                    check, "formula_checks") as formula:
                with mock.patch.object(
                        check, "live_parallel",
                        return_value=(
                            (0.04964, 39.0, 0.00574),
                            (22.44598, 170.0, 0.40935))) as live:
                    stdout = io.StringIO()
                    with contextlib.redirect_stdout(stdout):
                        self.assertEqual(check.main(), 0)
        source.assert_called_once_with()
        formula.assert_called_once_with()
        live.assert_called_once_with()
        self.assertEqual(
            stdout.getvalue(),
            "SPECULAR_OCCLUSION: PASS — formula/reference + forward A/B "
            "mean=0.04964 max=39.0 affected=0.00574 + SSR A/B "
            "mean=22.44598 max=170.0 affected=0.40935\n")
        for stage in ("source", "formula", "live"):
            with self.subTest(stage=stage):
                patches = {
                    "source_checks": mock.DEFAULT,
                    "formula_checks": mock.DEFAULT,
                    "live_parallel": ValueError("unexpected"),
                }
                if stage == "source":
                    patches["source_checks"] = OSError("source failed")
                    patches["live_parallel"] = mock.DEFAULT
                elif stage == "formula":
                    patches["formula_checks"] = RuntimeError("formula failed")
                    patches["live_parallel"] = mock.DEFAULT
                else:
                    patches["live_parallel"] = RuntimeError("live failed")
                with mock.patch.object(
                        check, "source_checks",
                        side_effect=(patches["source_checks"]
                                     if patches["source_checks"]
                                     is not mock.DEFAULT else None)):
                    with mock.patch.object(
                            check, "formula_checks",
                            side_effect=(patches["formula_checks"]
                                         if patches["formula_checks"]
                                         is not mock.DEFAULT else None)):
                        with mock.patch.object(
                                check, "live_parallel",
                                side_effect=(patches["live_parallel"]
                                             if patches["live_parallel"]
                                             is not mock.DEFAULT else None)):
                            stdout = io.StringIO()
                            stderr = io.StringIO()
                            with contextlib.redirect_stdout(stdout):
                                with contextlib.redirect_stderr(stderr):
                                    code = check.main()
                self.assertEqual(code, 1)
                self.assertEqual(stdout.getvalue(), "")
                expected = {
                    "source": "source failed",
                    "formula": "formula failed",
                    "live": "live failed",
                }[stage]
                self.assertEqual(
                    stderr.getvalue(),
                    f"SPECULAR_OCCLUSION: FAIL — {expected}\n")
        with mock.patch.object(
                check, "source_checks",
                side_effect=KeyboardInterrupt("stop")):
            with self.assertRaisesRegex(KeyboardInterrupt, "stop"):
                check.main()

    def test_constants_makefile_and_source_contract(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        self.assertEqual(tuple(check.CAPTURE_CASES), EXPECTED_CASES)
        self.assertEqual(
            check.OUT, check.audit.SCRATCH / "gfx_specular_occlusion")
        self.assertEqual((check.WIDTH, check.HEIGHT, check.FRAME),
                         (1024, 768, 40))
        source = (
            check.audit.ROOT / "scripts" /
            "gfx_specular_occlusion_check.py").read_text(encoding="utf-8")
        self.assertIn("scenario_env({", source)
        self.assertIn("def run_live_cases(base, pool):", source)
        makefile_lines = (
            check.audit.ROOT / "Makefile").read_text(
                encoding="utf-8").splitlines()
        target = makefile_lines.index("gfx-specular-occlusion-check: all")
        recipe = []
        for line in makefile_lines[target + 1:]:
            if not line.startswith("\t"):
                break
            recipe.append(line)
        self.assertEqual(recipe, [
            '\t@echo "== [gX CI] specular occlusion =="',
            "\tpython3 -m unittest discover -s scripts -p "
            "test_gfx_specular_occlusion.py",
            "\tDISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py "
            "--name gfx_specular_occlusion -- python3 "
            "scripts/gfx_specular_occlusion_check.py",
        ])

    def test_gate_source_manifest_matches_contract(self):
        source = (
            check.audit.ROOT / "scripts" /
            "gfx_specular_occlusion_check.py").read_text(encoding="utf-8")
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = [
            ("no_scene_clean", "scenario_env",
             "    environment = audit.scene_env({}, clean=True)",
             "    environment = audit.scene_env({}, clean=False)"),
            ("no_local_strip", "scenario_env",
             "    strip_scenario_hooks(environment)\n", ""),
            ("no_dock_prefix", None, '"GX_DEBUG_", "GX_DOCK_",',
             '"GX_DEBUG_",'),
            ("no_no_texture_key", None, '"GX_NO_TEXTURE_DDS", ', ""),
            ("no_dump_suffix", "strip_scenario_hooks",
             '                or (key.startswith("GX_") '
             'and key.endswith("_DUMP"))):',
             "                ):"),
            ("no_script_state", "scenario_env",
             '    environment["GX_SCRIPT_STATE"] = "0"',
             '    environment["GX_SCRIPT_STATE"] = "1"'),
            ("no_skip_tests_pin", "scenario_env",
             '    environment["GX_SKIP_TESTS"] = "1"', ""),
            ("case_swap", None,
             '    ("forward_off", "0", False),\n'
             '    ("forward_on", "1", False),',
             '    ("forward_on", "1", False),\n'
             '    ("forward_off", "0", False),'),
            ("case_strength", None,
             '    ("forward_on", "1", False),',
             '    ("forward_on", "0", False),'),
            ("case_ssr", None,
             '    ("ssr_on", "1", True),',
             '    ("ssr_on", "1", False),'),
            ("formula_unit", "specular_ao",
             "max(0.0, min(1.0, value))",
             "max(0.0, min(1.0, value + 0.1))"),
            ("formula_checks_constant", "formula_checks",
             '    if abs(specular_ao(1.0, 1.0, 0.5) - 1.0) > 1e-6:',
             "    if False:"),
            ("source_shader_path", "source_checks",
             'ROOT / "resources/shader/standard.frag"',
             'ROOT / "resources/shader/other.frag"'),
            ("source_ssr_path", "source_checks",
             'ROOT / "resources/shader/gfx_ssr.frag"',
             'ROOT / "resources/shader/other.frag"'),
            ("source_renderer_path", "source_checks",
             'ROOT / "src/renderer/gfx/shader.c"',
             'ROOT / "src/renderer/gfx/other.c"'),
            ("source_draw_path", "source_checks",
             'ROOT / "src/renderer/gfx/draw.c"',
             'ROOT / "src/renderer/gfx/other.c"'),
            ("source_missing_check", "source_checks",
             '    if missing:\n        raise RuntimeError('
             'f"standard.frag missing',
             '    if False:\n        raise RuntimeError('
             'f"standard.frag missing'),
            ("capture_env", "capture",
             "    env = scenario_env({", "    env = audit.scene_env({"),
            ("capture_ssr", "capture",
             '"GX_T_SSR": "1" if ssr else "0",',
             '"GX_T_SSR": "0",'),
            ("capture_ssao", "capture",
             '"GX_T_SSAO": "1",', '"GX_T_SSAO": "0",'),
            ("capture_force_ao", "capture",
             '"GX_T_SPECOCCL_FORCE_AO": "0.2",',
             '"GX_T_SPECOCCL_FORCE_AO": "0.0",'),
            ("capture_fixed_dt", "capture",
             '"GX_FIXED_DT": "0.0166666667",',
             '"GX_FIXED_DT": "0.0",'),
            ("capture_strength", "capture",
             '"GX_T_SPECOCCL": strength,',
             '"GX_T_SPECOCCL": "0",'),
            ("capture_taa", "capture",
             '"GX_T_TAA": "0",', '"GX_T_TAA": "1",'),
            ("capture_bloom", "capture",
             '"GX_T_BLOOM": "0",', '"GX_T_BLOOM": "1",'),
            ("capture_fog", "capture",
             '"GX_T_FOG": "0",', '"GX_T_FOG": "1",'),
            ("capture_scene", "capture",
             '"--showcase", env,', '"--gfx", env,'),
            ("capture_width", "capture", "width=WIDTH", "width=1"),
            ("capture_height", "capture", "height=HEIGHT", "height=1"),
            ("capture_frames", "capture", "frames=45", "frames=44"),
            ("capture_fps", "capture", "fps=60", "fps=None"),
            ("capture_shot_frame", "capture", "shot_frame=FRAME",
             "shot_frame=0"),
            ("capture_timeout", "capture", "timeout=180", "timeout=1"),
            ("capture_check", "capture", "check=True", "check=False"),
            ("capture_newest", "capture",
             "shot = audit.newest_shot(directory)",
             "shot = audit.newest_shot(directory / 'x')"),
            ("capture_missing_shot", "capture",
             "    if shot is None:", "    if False:"),
            ("capture_load", "capture",
             "    return audit.load_rgb(shot)",
             "    return np.zeros((1, 1, 3), dtype=np.float32)"),
            ("capture_case_dir", "capture_case",
             "    directory = base / tag",
             "    directory = base / 'other'"),
            ("capture_case_mkdir", "capture_case",
             "    directory.mkdir(parents=True, exist_ok=True)",
             "    pass"),
            ("capture_case_ssr", "capture_case",
             "    return capture(strength, directory, ssr=ssr)",
             "    return capture(strength, directory, ssr=False)"),
            ("capture_case_strength", "capture_case",
             "    return capture(strength, directory, ssr=ssr)",
             '    return capture("0", directory, ssr=ssr)'),
            ("ab_shape", "ab_metrics",
             "    if off.shape != on.shape:", "    if False:"),
            ("ab_delta", "ab_metrics",
             "    diff = np.abs(off - on)", "    diff = off - on"),
            ("ab_mean", "ab_metrics",
             "    mean = float(diff.mean())", "    mean = 0.0"),
            ("ab_max", "ab_metrics",
             "    max_diff = float(diff.max())", "    max_diff = 0.0"),
            ("ab_frac", "ab_metrics",
             "    frac = float((diff.mean(axis=2) > 2.0).mean())",
             "    frac = 0.0"),
            ("forward_mean", "validate_forward_pair",
             "    if mean < 0.005:", "    if False:"),
            ("forward_max", "validate_forward_pair",
             "    if max_diff < 4.0:", "    if False:"),
            ("forward_frac", "validate_forward_pair",
             "    if frac < 0.0005:", "    if False:"),
            ("ssr_mean", "validate_ssr_pair",
             "    if mean < 0.5:", "    if False:"),
            ("ssr_max", "validate_ssr_pair",
             "    if max_diff < 8.0:", "    if False:"),
            ("ssr_frac", "validate_ssr_pair",
             "    if frac < 0.005:", "    if False:"),
            ("ssr_luma", "validate_ssr_pair",
             "    if audit.mean_luma(on) >= audit.mean_luma(off) - 1.0:",
             "    if False:"),
            ("live_forward_capture", "live_forward_ab",
             '        off = capture("0", off_dir, ssr=False)',
             '        off = capture("1", off_dir, ssr=False)'),
            ("live_ssr_capture", "live_ssr_ab",
             '        on = capture("1", on_dir, ssr=True)',
             '        on = capture("0", on_dir, ssr=True)'),
            ("run_cases_order", "run_live_cases",
             "for tag, strength, ssr in CAPTURE_CASES:",
             "for tag, strength, ssr in reversed(CAPTURE_CASES):"),
            ("run_cases_pending", "run_live_cases",
             "        if tag not in submitted:\n"
             "            raise pending_error\n",
             "        if tag not in submitted:\n"
             "            raise KeyError(tag)\n"),
            ("run_cases_result_order", "run_live_cases",
             '    forward = validate_forward_pair(\n'
             '        resolve("forward_off"), resolve("forward_on"))\n'
             '    ssr = validate_ssr_pair(resolve("ssr_off"), '
             'resolve("ssr_on"))',
             '    ssr = validate_ssr_pair(resolve("ssr_off"), '
             'resolve("ssr_on"))\n'
             '    forward = validate_forward_pair(\n'
             '        resolve("forward_off"), resolve("forward_on"))'),
            ("run_cases_swap", "run_live_cases",
             '    ssr = validate_ssr_pair(resolve("ssr_off"), '
             'resolve("ssr_on"))',
             '    ssr = validate_ssr_pair(resolve("ssr_on"), '
             'resolve("ssr_off"))'),
            ("run_cases_return", "run_live_cases",
             "    return forward, ssr", "    return ssr, forward"),
            ("live_parallel_pool", "live_parallel",
             "        pool = ScenarioPool()",
             "        pool = None"),
            ("live_parallel_cleanup_truth", "live_parallel",
             "            if failed:\n"
             "                for error in secondary:\n"
             "                    message = str(error) or "
             "type(error).__name__\n"
             "                    print(f\"SPECULAR_OCCLUSION: FAIL — "
             "{message}\",\n"
             "                          file=sys.stderr)",
             "            if False:\n"
             "                for error in secondary:\n"
             "                    message = str(error) or "
             "type(error).__name__\n"
             "                    print(f\"SPECULAR_OCCLUSION: FAIL — "
             "{message}\",\n"
             "                          file=sys.stderr)"),
            ("live_parallel_cleanup_empty", "live_parallel",
             "            else:\n"
             "                error = secondary[0]\n"
             "                message = str(error) or "
             "type(error).__name__\n"
             "                raise RuntimeError(message) from error",
             "            else:\n"
             "                error = secondary[0]\n"
             "                message = str(error)\n"
             "                raise RuntimeError(message) from error"),
            ("live_parallel_cancel", "live_parallel",
             "                pool.close(cancel=failed)",
             "                pool.close(cancel=False)"),
            ("live_parallel_temp_cleanup", "live_parallel",
             "                temp.cleanup()", "                pass"),
            ("forward_mean_ge", "validate_forward_pair",
             "    if mean < 0.005:", "    if mean <= 0.005:"),
            ("forward_max_ge", "validate_forward_pair",
             "    if max_diff < 4.0:", "    if max_diff <= 4.0:"),
            ("forward_frac_ge", "validate_forward_pair",
             "    if frac < 0.0005:", "    if frac <= 0.0005:"),
            ("ssr_mean_ge", "validate_ssr_pair",
             "    if mean < 0.5:", "    if mean <= 0.5:"),
            ("ssr_max_ge", "validate_ssr_pair",
             "    if max_diff < 8.0:", "    if max_diff <= 8.0:"),
            ("ssr_frac_ge", "validate_ssr_pair",
             "    if frac < 0.005:", "    if frac <= 0.005:"),
            ("affected_ge", "ab_metrics",
             "    frac = float((diff.mean(axis=2) > 2.0).mean())",
             "    frac = float((diff.mean(axis=2) >= 2.0).mean())"),
            ("ssr_luma_margin", "validate_ssr_pair",
             "    if audit.mean_luma(on) >= audit.mean_luma(off) - 1.0:",
             "    if audit.mean_luma(on) >= audit.mean_luma(off):"),
            ("main_catch_runtime", "main",
             "    except (OSError, RuntimeError) as error:",
             "    except (OSError,) as error:"),
            ("main_error_text", "main",
             '        print(f"SPECULAR_OCCLUSION: FAIL — {error}", '
             'file=sys.stderr)\n        return 1',
             '        print(f"SPECULAR_OCCLUSION: FAIL — {error}", '
             'file=sys.stderr)\n        return 0'),
            ("main_pass_forward", "main",
             "f\"mean={forward[0]:.5f} max={forward[1]:.1f} "
             "affected={forward[2]:.5f} \"",
             "f\"mean={ssr[0]:.5f} max={ssr[1]:.1f} "
             "affected={ssr[2]:.5f} \""),
            ("main_pass_ssr", "main",
             "f\"+ SSR A/B mean={ssr[0]:.5f} max={ssr[1]:.1f} "
             "affected={ssr[2]:.5f}\")",
             "f\"+ SSR A/B mean={forward[0]:.5f} max={forward[1]:.1f} "
             "affected={forward[2]:.5f}\")"),
            ("main_pass_text", "main",
             "print(f\"SPECULAR_OCCLUSION: PASS — formula/reference + "
             "forward A/B \"",
             "print(f\"SPECULAR_OCCLUSION: PASS — formula + forward A/B \""),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
            ("parallel_jobs", None, "PARALLEL_JOBS = 4",
             "PARALLEL_JOBS = 1"),
            ("close_cancel_pending", "ScenarioPool.close",
             "                        future.cancel()",
             "                        pass"),
            ("close_wait", "ScenarioPool.close",
             "                pending = [\n"
             "                    future for future in "
             "self._futures.values()\n"
             "                    if not future.cancelled() and "
             "not future.done()\n"
             "                ]",
             "                pending = []"),
            ("close_drain", "ScenarioPool.close",
             "            except (KeyboardInterrupt, SystemExit) "
             "as error:\n"
             "                if interrupted is None:\n"
             "                    interrupted = error\n"
             "                cancel = True",
             "            except (KeyboardInterrupt, SystemExit):\n"
             "                raise"),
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
