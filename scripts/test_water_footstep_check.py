#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the water-footstep gate: fixture wiring,
#   local capture parity, parallel orchestration, isolation and cleanup.
"""Unit tests for the shallow-pool footstep ripple gate."""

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

import audit_common as audit
import water_footstep_check as check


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
EXPECTED_CASE_ORDER = ("off", "normal", "height", "repeat")
EXPECTED_CASES = (
    ("off", 0.0, False),
    ("normal", 0.0, True),
    ("height", 1.0, True),
    ("repeat", 0.0, True),
)
VALID_CHANGE = {"max": 2.0, "mean": 0.5, "changed_2": 1200}
VALID_EXACT = {"max": 0.0, "mean": 0.0, "changed_2": 0}
NORMAL_LOG = (
    "WATER_RIPPLE_TRACE: count=3 heightScale=0.000 "
    "heightAbsSum=0.000000\n")
HEIGHT_LOG = (
    "WATER_RIPPLE_TRACE: count=3 heightScale=1.000 "
    "heightAbsSum=0.601000\n")
EXPECTED_GATE_SOURCE_DIGEST = (
    "9a3de6d9b2b2d1c402a89f63d492b929909ad83482cc1f0265311b38a323401d")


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


def metric_cases():
    off = np.zeros((64, 64, 3), dtype=np.float32)
    normal = off.copy()
    normal.reshape(-1, 3)[0:1200, 0] = 5.0
    height = off.copy()
    height.reshape(-1, 3)[0:1200, 0] = 2.0
    height.reshape(-1, 3)[1200:1800, 1] = 4.0
    return {
        "off": (off, "off log\n"),
        "normal": (normal, NORMAL_LOG),
        "height": (height, HEIGHT_LOG),
        "repeat": (normal.copy(), NORMAL_LOG),
    }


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


class WaterFootstepFixtureTests(unittest.TestCase):
    def test_fixture_forces_flat_normal_detail(self):
        document = check.fixture(0.0)
        water = document["water"]
        self.assertEqual(document["state"]["ENABLE_WATER"], True)
        self.assertEqual(document["state"]["ENABLE_SSR"], True)
        for key in ("ENABLE_SHADOWS", "ENABLE_POINT_SHADOWS", "ENABLE_SSAO",
                    "ENABLE_BLOOM", "ENABLE_TAA", "ENABLE_FXAA",
                    "ENABLE_AGX_TONEMAP"):
            self.assertIs(document["state"][key], False)
        self.assertEqual(water["waveCount"], 0)
        self.assertEqual(water["waveAmplitudes"], [0.0] * 6)
        self.assertEqual(water["waveSteepness"], [0.0] * 6)
        self.assertEqual(water["automaticRipples"], False)
        self.assertEqual(water["rippleHeightScale"], 0.0)
        self.assertEqual(water["proceduralNormalStrength"], 0.0)
        self.assertEqual(water["normalMapPath"], "")
        self.assertEqual(water["normalMapStrength"], 0.0)
        self.assertEqual(water["normalMapScroll"], [0.0, 0.0])
        self.assertEqual(check.fixture(1.0)["water"]["rippleHeightScale"],
                         1.0)

    def test_fixture_copies_source_document(self):
        source = check.scene()
        before = json.loads(json.dumps(source))
        with mock.patch.object(check, "scene", return_value=source):
            first = check.fixture(0.0)
            second = check.fixture(1.0)
        self.assertIsNot(first, source)
        self.assertIsNot(first, second)
        self.assertIsNot(first["state"], source["state"])
        self.assertIsNot(first["water"], source["water"])
        first["state"]["ENABLE_WATER"] = False
        first["water"]["waveCount"] = 7
        self.assertEqual(json.loads(json.dumps(source)), before)
        self.assertEqual(second["state"]["ENABLE_WATER"], True)
        self.assertEqual(second["water"]["waveCount"], 0)

    def test_parse_trace(self):
        trace = check.parse_trace(NORMAL_LOG)
        self.assertEqual(trace["count"], 3)
        self.assertEqual(trace["height_scale"], 0.0)
        self.assertLess(trace["height_abs_sum"], 1e-7)
        trace = check.parse_trace(HEIGHT_LOG)
        self.assertEqual(trace["height_scale"], 1.0)
        self.assertEqual(trace["height_abs_sum"], 0.601)
        prefixed = (
            "boot\n[notice] " + NORMAL_LOG + "gap\n" + HEIGHT_LOG)
        self.assertEqual(check.parse_trace(prefixed), {
            "count": 3, "height_scale": 0.0, "height_abs_sum": 0.0})
        with self.assertRaisesRegex(
                RuntimeError, "missing WATER_RIPPLE_TRACE"):
            check.parse_trace("no trace\n")

    def test_trace_contracts_and_boundaries(self):
        check.require_flat_trace({"count": 3, "height_scale": 0.0,
                                  "height_abs_sum": 1e-7})
        check.require_flat_trace({"count": 4, "height_scale": -0.0,
                                  "height_abs_sum": 0.0})
        for trace, message in (
                ({"count": 2, "height_scale": 0.0,
                  "height_abs_sum": 0.0}, "at least 3"),
                ({"count": 3, "height_scale": 1.0,
                  "height_abs_sum": 0.0}, "not flat"),
                ({"count": 3, "height_scale": 0.0,
                  "height_abs_sum": 1.1e-7}, "not flat")):
            with self.subTest(trace=trace):
                with self.assertRaisesRegex(RuntimeError, message):
                    check.require_flat_trace(trace)
        check.require_height_trace({"count": 3, "height_scale": 1.0,
                                    "height_abs_sum": 0.05})
        for trace, message in (
                ({"count": 3, "height_scale": 0.0,
                  "height_abs_sum": 0.5}, "missing ripple"),
                ({"count": 3, "height_scale": 1.0,
                  "height_abs_sum": 0.049}, "missing ripple")):
            with self.subTest(trace=trace):
                with self.assertRaisesRegex(RuntimeError, message):
                    check.require_height_trace(trace)

    def test_compare_counts_changed_pixels_and_boundaries(self):
        base = np.zeros((32, 32, 3), dtype=np.float32)
        changed = base.copy()
        changed[4:12, 4:12] = 10.0
        metrics = check.compare(changed, base)
        self.assertEqual(set(metrics), {"max", "mean", "changed_2"})
        self.assertEqual(metrics["max"], 10.0)
        self.assertEqual(metrics["changed_2"], 64)
        self.assertAlmostEqual(metrics["mean"], 1920.0 / 3072.0)
        self.assertIsInstance(metrics["changed_2"], int)
        two = base.copy()
        two[0, 0, 0] = 2.0
        self.assertEqual(check.compare(two, base)["changed_2"], 0)
        above = base.copy()
        above[0, 0, 0] = 2.001
        self.assertEqual(check.compare(above, base)["changed_2"], 1)
        self.assertEqual(check.compare(base, changed),
                         check.compare(changed, base))
        self.assertEqual(check.compare(base, base), VALID_EXACT)
        with self.assertRaisesRegex(RuntimeError, "size mismatch"):
            check.compare(base, np.zeros((4, 4, 3), dtype=np.float32))

    def test_change_and_exact_contracts(self):
        check.require_change("ok", {"max": 1.0, "changed_2": 1000}, 1000)
        check.require_change(
            "strong", {"max": 2.0, "changed_2": 1200}, 1200)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change(
                "small", {"max": 0.999, "changed_2": 1000}, 1000)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change(
                "small", {"max": 2.0, "changed_2": 999}, 1000)
        check.require_exact("exact", VALID_EXACT)
        check.require_exact("mean-ignored", {
            "max": 0.0, "mean": 0.5, "changed_2": 0})
        for metrics in (
                {"max": 1.0, "mean": 0.0, "changed_2": 0},
                {"max": 0.0, "mean": 0.0, "changed_2": 1}):
            with self.subTest(metrics=metrics):
                with self.assertRaisesRegex(RuntimeError, "not exact"):
                    check.require_exact("repeat", metrics)

    def test_source_wiring_and_utf8_reads(self):
        check.source_checks()
        with mock.patch.object(
                Path, "read_text", side_effect=OSError("unreadable")) as read:
            with self.assertRaisesRegex(OSError, "unreadable"):
                check.source_checks()
        read.assert_called_once()
        self.assertEqual(read.call_args.kwargs, {"encoding": "utf-8"})


class WaterFootstepPoolTests(unittest.TestCase):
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


class WaterFootstepEnvironmentTests(unittest.TestCase):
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
                "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_LOG_FILE"):
            self.assertNotIn(key, raw)
        overrides = {
            "GX_FIXED_DT": "0.0166666667",
            "GX_DOCK_TRACE": "1",
            "GX_GFX_PRESET_LOAD": "/preset.json",
            "GX_AI_INPUT": "0.2 key 295 1",
            "GX_WATER_CUSTOM": "1",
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
                "GX_TEXTURE_PROBE", "GX_MATERIAL_DEBUG_MODE",
                "GX_DOCK_DISABLE", "GX_WATER_DEPTH_TINT_DIAGNOSTIC",
                "GX_RUN_TESTS", "GX_PASS_DUMP"):
            self.assertNotIn(key, plain)


class WaterFootstepCaptureTests(unittest.TestCase):
    def test_local_capture_exact_env_args_log_crop_and_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            out = base / "run"
            out.mkdir()
            shot = base / "shot.png"
            rgba = np.zeros((8, 10, 4), dtype=np.uint8)
            for row in range(8):
                for column in range(10):
                    rgba[row, column] = (
                        row * 10, column * 10, (row + column) * 5,
                        (row * 20 + column * 3) % 256)
            self.assertGreater(len(np.unique(rgba[..., 3])), 1)
            Image.fromarray(rgba, "RGBA").save(shot)
            expected = np.asarray(
                Image.open(shot).convert("RGB"), dtype=np.float32)
            self.assertEqual(expected.shape, (8, 10, 3))
            preset = {"name": "fixture", "water": {"waveCount": 0}}
            hooks = {
                "GX_AI_INPUT": "0.2 key 295 1",
                "GX_WATER_RIPPLE_TRACE": "1",
            }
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
                "GX_TEXTURE_PROBE": "/ambient/probe.dds",
                "GX_PASS_DUMP": "/ambient/pass.dump",
            }
            log = "\x1b[32mWATER — CAPTURE LOG\x1b[0m\n"
            with mock.patch.dict(os.environ, ambient, clear=True):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene",
                        return_value=SimpleNamespace(
                            stdout=log, returncode=0)) as scene:
                    with mock.patch.object(
                            check.audit, "newest_shot",
                            return_value=shot) as newest:
                        with mock.patch.object(
                                check.audit, "dock_viewport",
                                return_value=(2, 1, 6, 5)) as viewport:
                            image, output_log = check.capture(
                                out, "normal", preset,
                                base / "gX_build", hooks)
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(image.dtype, np.float32)
            self.assertEqual(image.shape, (5, 6, 3))
            self.assertTrue(np.array_equal(image, expected[1:6, 2:8]))
            self.assertEqual(output_log, "WATER — CAPTURE LOG\n")
            directory = out / "normal"
            self.assertEqual(
                json.loads((directory / "input.json").read_text(
                    encoding="utf-8")),
                preset)
            self.assertEqual(
                (directory / "input.json").read_text(encoding="utf-8"),
                json.dumps(preset))
            self.assertEqual(
                (directory / "renderer.log").read_text(encoding="utf-8"),
                "WATER — CAPTURE LOG\n")
            scene.assert_called_once()
            args, kwargs = scene.call_args
            self.assertEqual(len(args), 2)
            self.assertEqual(args[0], "--gfx")
            environment = args[1]
            self.assertIsInstance(
                environment, check.audit.SceneEnvironment)
            expected_env = {
                "GX_FIXED_DT": "0.0166666667",
                "GX_DOCK_TRACE": "1",
                "GX_GFX_PRESET_LOAD": str(directory / "input.json"),
                "GX_AI_INPUT": "0.2 key 295 1",
                "GX_WATER_RIPPLE_TRACE": "1",
                "GX_SCRIPT_STATE": "0",
                "GX_SKIP_TESTS": "1",
            }
            for key, value in expected_env.items():
                self.assertEqual(environment[key], value, key)
            for key in ambient:
                if key in expected_env:
                    continue
                self.assertNotIn(key, environment, key)
            self.assertEqual(kwargs, {
                "binary": base / "gX_build",
                "width": 1024,
                "height": 768,
                "fps": None,
                "frames": 30,
                "shot_frame": 30,
                "screenshot_dir": directory,
                "extra_args": ("--gfx-editor",),
            })
            newest.assert_called_once_with(directory)
            viewport.assert_called_once_with(
                "WATER — CAPTURE LOG\n", 10, 8)
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="override log\n", returncode=0)) as override:
                with mock.patch.object(
                        check.audit, "newest_shot",
                        return_value=shot):
                    with mock.patch.object(
                            check.audit, "dock_viewport",
                            return_value=(0, 0, 4, 4)):
                        _, override_log = check.capture(
                            out, "override", preset,
                            base / "gX_build", {
                                "GX_GFX_PRESET_LOAD": "/hooks/preset.json",
                            })
            self.assertEqual(override_log, "override log\n")
            self.assertEqual(
                override.call_args.args[1]["GX_GFX_PRESET_LOAD"],
                "/hooks/preset.json")
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="GL_INVALID_OPERATION: bad\n",
                        returncode=0)):
                with mock.patch.object(
                        check.audit, "newest_shot") as newest_error:
                    with self.assertRaisesRegex(
                            RuntimeError,
                            "water draw reported GL_INVALID_OPERATION"):
                        check.capture(
                            out, "broken", preset, base / "gX_build", {})
                    newest_error.assert_not_called()
            self.assertEqual(
                (out / "broken" / "renderer.log").read_text(
                    encoding="utf-8"),
                "GL_INVALID_OPERATION: bad\n")
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="missing shot\n", returncode=0)):
                with mock.patch.object(
                        check.audit, "newest_shot", return_value=None):
                    with self.assertRaisesRegex(
                            AttributeError, "NoneType"):
                        check.capture(
                            out, "missing_shot", preset,
                            base / "gX_build", {})
            self.assertEqual(
                (out / "missing_shot" / "renderer.log").read_text(
                    encoding="utf-8"),
                "missing shot\n")
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(stdout="x\n",
                                                 returncode=0)):
                with self.assertRaises(FileExistsError):
                    check.capture(
                        out, "normal", preset, base / "gX_build", {})

    def test_capture_case_preserves_fixture_log_and_hooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            binary = run / "gX_build"
            image = np.ones((4, 4, 3), dtype=np.float32)
            log = "WATER — footstep capture\n"
            calls = []
            real_fixture = check.fixture

            def recording_fixture(height_scale):
                calls.append(height_scale)
                return real_fixture(height_scale)

            with mock.patch.object(
                    check, "fixture", side_effect=recording_fixture):
                with mock.patch.object(
                        check, "capture",
                        return_value=(image, log)) as capture:
                    for tag, height_scale, footsteps in check.CAPTURE_CASES:
                        with self.subTest(tag=tag):
                            calls.clear()
                            capture.reset_mock()
                            result = check.capture_case(
                                run, tag, height_scale, footsteps, binary)
                            self.assertEqual(result, (image, log))
                            self.assertEqual(calls, [height_scale])
                            expected = real_fixture(height_scale)
                            source = run / f"{tag}.json"
                            self.assertEqual(
                                source.read_text(encoding="utf-8"),
                                json.dumps(expected))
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
                            capture.assert_called_once_with(
                                run, tag, expected, binary, hooks)
                            self.assertEqual(
                                (run / f"{tag}.log").read_text(
                                    encoding="utf-8"),
                                log)
            with mock.patch.object(
                    check, "capture",
                    side_effect=RuntimeError("capture failed")):
                with self.assertRaisesRegex(
                        RuntimeError, "capture failed"):
                    check.capture_case(
                        run, "failed", 1.0, True, binary)
                self.assertTrue((run / "failed.json").exists())
                self.assertFalse((run / "failed.log").exists())


class WaterFootstepOrchestrationTests(unittest.TestCase):
    def test_capture_cases_exact_order_and_results(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            binary = run / "gX_build"
            results = {
                tag: (np.full((2, 2, 3), index, dtype=np.float32),
                      f"{tag} log\n")
                for index, tag in enumerate(EXPECTED_CASE_ORDER)}
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                cases = check.capture_cases(run, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                list(EXPECTED_CASE_ORDER))
            for index, (key, function, args, kwargs) in enumerate(
                    pool.submissions):
                tag, height_scale, footsteps = check.CAPTURE_CASES[index]
                self.assertEqual(key, tag)
                self.assertIs(function, check.capture_case)
                self.assertEqual(args, (
                    run, tag, height_scale, footsteps, binary))
                self.assertEqual(kwargs, {})
            self.assertEqual(
                pool.result_keys, list(EXPECTED_CASE_ORDER))
            self.assertEqual(list(cases), list(EXPECTED_CASE_ORDER))
            for tag in EXPECTED_CASE_ORDER:
                self.assertEqual(cases[tag], results[tag])
            self.assertEqual(events, [
                *(("submit", tag) for tag in EXPECTED_CASE_ORDER),
                *(("result", tag) for tag in EXPECTED_CASE_ORDER),
                ("close", False),
            ])
            self.assertEqual(pool.closed, [False])

    def test_capture_cases_failure_cleanup_precedence_interrupts(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            binary = run / "gX_build"
            results = {
                tag: RuntimeError(f"{tag} failed")
                for tag in EXPECTED_CASE_ORDER}
            results["normal"] = "ok"
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "off failed"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["off"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            events = []
            pool = FakePool(events, results, submit_error="height")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected submit failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                ["off", "normal"])
            self.assertEqual(pool.result_keys, ["off", "normal"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["off"] = RuntimeError("earlier failure")
            events = []
            pool = FakePool(events, results, submit_error="height")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "earlier failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["off"])
            self.assertEqual(pool.closed, [True])

            class InterruptPool(FakePool):
                def submit(self, key, function, *args, **kwargs):
                    if key == "height":
                        raise KeyboardInterrupt("submit interrupt")
                    return super().submit(key, function, *args, **kwargs)

            events = []
            pool = InterruptPool(events, results=results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "submit interrupt"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, [])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["height"] = KeyboardInterrupt("result interrupt")
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "result interrupt"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                pool.result_keys, ["off", "normal", "height"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["normal"] = RuntimeError("primary failed")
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
                "WATER_FOOTSTEP_CHECK: FAIL — close failed\n")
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
            for label, error, expected_cancel in (
                    ("success", KeyboardInterrupt("cleanup interrupt"),
                     False),
                    ("failure", KeyboardInterrupt("cleanup interrupt"),
                     True)):
                with self.subTest(label="interrupt-" + label):
                    results = {
                        tag: f"result:{tag}" for tag
                        in EXPECTED_CASE_ORDER}
                    if expected_cancel:
                        results["off"] = RuntimeError("primary failed")
                    events = []
                    pool = FakePool(events, results, close_error=error)
                    with mock.patch.object(
                            check, "ScenarioPool", return_value=pool):
                        with self.assertRaisesRegex(
                                KeyboardInterrupt,
                                "cleanup interrupt"):
                            check.capture_cases(run, binary)
                    self.assertEqual(pool.closed, [expected_cancel])

    def invoke_checks(self, *, capture_error=None, compare_side_effect=None,
                      binary=None, cases=None, source_error=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        out = base / "out"
        binary = base / "gX_build" if binary is None else binary
        calls = []
        case_map = metric_cases() if cases is None else cases

        def fake_capture_cases(run, binary_arg):
            calls.append((run, binary_arg))
            if capture_error is not None:
                raise capture_error
            return case_map

        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(
                check, "capture_cases", side_effect=fake_capture_cases))
            if source_error is None:
                stack.enter_context(mock.patch.object(
                    check, "source_checks", return_value=None))
            else:
                stack.enter_context(mock.patch.object(
                    check, "source_checks", side_effect=source_error))
            if compare_side_effect is not None:
                stack.enter_context(mock.patch.object(
                    check, "compare", side_effect=compare_side_effect))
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
            calls=calls, runs=runs, case_map=case_map)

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
        cases = result.case_map
        metrics = {
            "normal_vs_off": check.compare(
                cases["normal"][0], cases["off"][0]),
            "height_vs_normal": check.compare(
                cases["height"][0], cases["normal"][0]),
            "repeat": check.compare(
                cases["normal"][0], cases["repeat"][0]),
        }
        self.assertEqual(metrics["normal_vs_off"]["changed_2"], 1200)
        self.assertEqual(metrics["height_vs_normal"]["changed_2"], 1800)
        self.assertEqual(len({
            metrics[label]["changed_2"] for label in (
                "normal_vs_off", "height_vs_normal")}), 2)
        self.assertEqual(metrics["repeat"], VALID_EXACT)
        self.assertEqual(
            (run / "report.json").read_text(encoding="utf-8"),
            json.dumps(metrics, indent=2) + "\n")
        self.assertEqual(
            result.stdout,
            "WATER_FOOTSTEP_CHECK: PASS normal=1200 px "
            "height-delta=1800 px flat=0.000000 height=0.601\n")

    def test_checks_validation_failures_report_and_messages(self):
        for label, index, threshold in (
                ("normal_vs_off", 0, 1000),
                ("height_vs_normal", 1, 500)):
            for kind, bad in (
                    ("max", {"max": 0.5, "mean": 0.5,
                             "changed_2": 1200}),
                    ("changed", {"max": 2.0, "mean": 0.5,
                                 "changed_2": threshold - 1})):
                with self.subTest(label=label, kind=kind):
                    values = [dict(VALID_CHANGE), dict(VALID_CHANGE),
                              dict(VALID_EXACT)]
                    values[index] = dict(bad)
                    result = self.invoke_checks(
                        compare_side_effect=values)
                    self.assertIsInstance(result.error, RuntimeError)
                    run = result.calls[0][0]
                    self.assertEqual(
                        str(result.error),
                        f"{label}: ripple change too small: {bad}; "
                        f"evidence retained at {run}")
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(result.stderr, "")
                    self.assertEqual(
                        json.loads((run / "report.json").read_text(
                            encoding="utf-8")),
                        dict(zip(("normal_vs_off", "height_vs_normal",
                                  "repeat"), values)))
        for kind, bad in (
                ("max", {"max": 1.0, "mean": 0.0, "changed_2": 0}),
                ("changed", {"max": 0.0, "mean": 0.0, "changed_2": 1})):
            with self.subTest(label="repeat", kind=kind):
                values = [dict(VALID_CHANGE), dict(VALID_CHANGE),
                          dict(bad)]
                result = self.invoke_checks(compare_side_effect=values)
                self.assertIsInstance(result.error, RuntimeError)
                self.assertEqual(
                    str(result.error),
                    f"repeat: repeat is not exact: {bad}; "
                    f"evidence retained at {result.calls[0][0]}")
        values = [
            {"max": 0.5, "mean": 0.0, "changed_2": 1200},
            dict(VALID_CHANGE),
            {"max": 1.0, "mean": 0.0, "changed_2": 0},
        ]
        result = self.invoke_checks(compare_side_effect=values)
        run = result.calls[0][0]
        self.assertEqual(
            str(result.error),
            f"normal_vs_off: ripple change too small: {values[0]}; "
            f"evidence retained at {run}")
        normal_boundary = {"max": 1.0, "mean": 0.0, "changed_2": 1000}
        height_boundary = {"max": 1.0, "mean": 0.0, "changed_2": 500}
        result = self.invoke_checks(
            compare_side_effect=[
                dict(normal_boundary), dict(height_boundary),
                dict(VALID_EXACT)])
        self.assertIsNone(result.error)
        self.assertEqual(
            result.stdout,
            "WATER_FOOTSTEP_CHECK: PASS normal=1000 px "
            "height-delta=500 px flat=0.000000 height=0.601\n")

    def test_checks_trace_validation_failures_report(self):
        for label, logs, message in (
                ("flat-count", {
                    "off": "off\n",
                    "normal": "WATER_RIPPLE_TRACE: count=1 "
                    "heightScale=0.000 heightAbsSum=0.000000\n",
                    "height": HEIGHT_LOG,
                    "repeat": NORMAL_LOG},
                 "flat trace: expected at least 3 footsteps"),
                ("flat-height", {
                    "off": "off\n",
                    "normal": "WATER_RIPPLE_TRACE: count=3 "
                    "heightScale=0.000 heightAbsSum=0.100000\n",
                    "height": HEIGHT_LOG,
                    "repeat": NORMAL_LOG},
                 "flat trace: surface height is not flat"),
                ("height-scale", {
                    "off": "off\n",
                    "normal": NORMAL_LOG,
                    "height": "WATER_RIPPLE_TRACE: count=3 "
                    "heightScale=0.000 heightAbsSum=0.601000\n",
                    "repeat": NORMAL_LOG},
                 "height trace: missing ripple displacement"),
                ("height-amp", {
                    "off": "off\n",
                    "normal": NORMAL_LOG,
                    "height": "WATER_RIPPLE_TRACE: count=3 "
                    "heightScale=1.000 heightAbsSum=0.010000\n",
                    "repeat": NORMAL_LOG},
                 "height trace: missing ripple displacement"),
                ("both", {
                    "off": "off\n",
                    "normal": "WATER_RIPPLE_TRACE: count=1 "
                    "heightScale=0.000 heightAbsSum=0.000000\n",
                    "height": "WATER_RIPPLE_TRACE: count=3 "
                    "heightScale=0.000 heightAbsSum=0.601000\n",
                    "repeat": NORMAL_LOG},
                 "flat trace: expected at least 3 footsteps")):
            with self.subTest(label=label):
                cases = metric_cases()
                for tag, log in logs.items():
                    image = cases[tag][0]
                    cases[tag] = (image, log)
                result = self.invoke_checks(cases=cases)
                self.assertIsInstance(result.error, RuntimeError)
                self.assertTrue(str(result.error).startswith(message))
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "")
                run = result.calls[0][0]
                self.assertTrue((run / "report.json").is_file())

    def test_checks_real_image_repeat_drift_rejected(self):
        cases = metric_cases()
        normal = cases["normal"][0].copy()
        normal[0, 0, 0] = 2.0
        cases["repeat"] = (normal, NORMAL_LOG)
        result = self.invoke_checks(cases=cases)
        self.assertIsInstance(result.error, RuntimeError)
        run = result.calls[0][0]
        metrics = {
            "normal_vs_off": check.compare(
                cases["normal"][0], cases["off"][0]),
            "height_vs_normal": check.compare(
                cases["height"][0], cases["normal"][0]),
            "repeat": check.compare(
                cases["normal"][0], cases["repeat"][0]),
        }
        self.assertEqual(metrics["repeat"]["max"], 3.0)
        self.assertEqual(metrics["repeat"]["changed_2"], 1)
        self.assertEqual(
            str(result.error),
            f"repeat: repeat is not exact: {metrics['repeat']}; "
            f"evidence retained at {run}")
        self.assertEqual(
            json.loads((run / "report.json").read_text(encoding="utf-8")),
            metrics)

    def test_checks_capture_parse_and_source_errors(self):
        result = self.invoke_checks(
            capture_error=RuntimeError("capture failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "capture failed")
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.calls), 1)
        run = result.calls[0][0]
        self.assertFalse((run / "report.json").exists())
        cases = metric_cases()
        cases["normal"] = (cases["normal"][0], "missing trace\n")
        result = self.invoke_checks(cases=cases)
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(
            str(result.error), "missing WATER_RIPPLE_TRACE")
        self.assertEqual(result.stderr, "")
        result = self.invoke_checks(
            source_error=RuntimeError("source missing"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "source missing")
        self.assertEqual(result.calls, [])
        self.assertEqual(result.runs, [])


class WaterFootstepMainTests(unittest.TestCase):
    def run_main(self, arguments, checks_side_effect=None):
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
                        ["water_footstep_check.py"] + arguments):
                    with contextlib.redirect_stdout(stdout):
                        with contextlib.redirect_stderr(stderr):
                            code = check.main()
        return SimpleNamespace(
            code=code, stdout=stdout.getvalue(),
            stderr=stderr.getvalue(), events=events)

    def test_main_missing_binary_settings_order_and_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            binary = base / "gX_build"
            binary.write_bytes(b"")
            out = base / "out"
            missing = base / "missing_binary"
            result = self.run_main(
                ["--binary", str(missing), "--out", str(out)])
            self.assertEqual(result.code, 1)
            self.assertEqual(result.stdout, "")
            self.assertEqual(
                result.stderr,
                f"WATER_FOOTSTEP_CHECK: missing binary {missing}\n")
            self.assertEqual(result.events, [])
            result = self.run_main(
                ["--binary", str(binary), "--out", str(out)])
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
                result = self.run_main(
                    ["--binary", "gX_build", "--out", "relative_out"])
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
                    result = self.run_main(
                        ["--binary", str(binary), "--out", str(out)],
                        checks_side_effect=error)
                    self.assertEqual(result.code, 1)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(
                        result.stderr,
                        f"WATER_FOOTSTEP_CHECK: FAIL — {error}\n")
                    self.assertEqual(result.events[0], "settings-enter")
                    self.assertEqual(result.events[-1], "settings-exit")
                    self.assertEqual(len(result.events), 3)
            with self.assertRaisesRegex(
                    KeyboardInterrupt, "stop"):
                self.run_main(
                    ["--binary", str(binary), "--out", str(out)],
                    checks_side_effect=KeyboardInterrupt("stop"))

    def test_constants_makefile_and_source_contract(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        self.assertEqual(tuple(check.CAPTURE_CASES), EXPECTED_CASES)
        self.assertEqual(
            check.OUT, check.audit.SCRATCH / "water_footstep_check")
        self.assertEqual(
            check.TRACE_RE.pattern,
            r"WATER_RIPPLE_TRACE: count=(\d+) heightScale=([0-9.]+) "
            r"heightAbsSum=([0-9.]+)")
        source = (
            check.audit.ROOT / "scripts" /
            "water_footstep_check.py").read_text(encoding="utf-8")
        self.assertNotIn(
            "from water_refraction_check import capture", source)
        self.assertIn(
            "from water_refraction_check import scene", source)
        self.assertIn("scenario_env({", source)
        self.assertIn("def capture(out, tag, preset, binary, hooks", source)
        makefile_lines = (
            check.audit.ROOT / "Makefile").read_text(
                encoding="utf-8").splitlines()
        target = makefile_lines.index("water-footstep-check: all")
        recipe = []
        for line in makefile_lines[target + 1:]:
            if not line.startswith("\t"):
                break
            recipe.append(line)
        self.assertEqual(recipe, [
            '\t@echo "== [gX CI] shallow-pool footstep ripples =="',
            "\tpython3 -m unittest discover -s scripts -p "
            "test_water_footstep_check.py",
            "\tDISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py "
            "--name water_footstep -- python3 "
            "scripts/water_footstep_check.py",
        ])

    def test_gate_source_manifest_matches_contract(self):
        source = (
            check.audit.ROOT / "scripts" /
            "water_footstep_check.py").read_text(encoding="utf-8")
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = [
            ("no_scene_clean", "scenario_env",
             "    environment = audit.scene_env({}, clean=True)",
             "    environment = audit.scene_env({}, clean=False)"),
            ("no_local_strip", "scenario_env",
             "    strip_scenario_hooks(environment)\n", ""),
            ("no_water_prefix", None,
             '"GX_WATER_", "GX_WAVETABLE_",',
             '"GX_WAVETABLE_",'),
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
            ("fixture_no_copy", "fixture",
             "    document = copy.deepcopy(scene())",
             "    document = scene()"),
            ("fixture_water", "fixture",
             '"ENABLE_WATER": True,', '"ENABLE_WATER": False,'),
            ("fixture_ssr", "fixture",
             '"ENABLE_SSR": True,', '"ENABLE_SSR": False,'),
            ("fixture_shadows", "fixture",
             '"ENABLE_SHADOWS": False,', '"ENABLE_SHADOWS": True,'),
            ("fixture_wave_count", "fixture",
             '"waveCount": 0,', '"waveCount": 1,'),
            ("fixture_automatic", "fixture",
             '"automaticRipples": False,',
             '"automaticRipples": True,'),
            ("fixture_normal_strength", "fixture",
             '"proceduralNormalStrength": 0.0,',
             '"proceduralNormalStrength": 0.1,'),
            ("fixture_height_scale", "fixture",
             '"rippleHeightScale": height_scale,',
             '"rippleHeightScale": 0.0,'),
            ("fixture_amplitudes", "fixture",
             '"waveAmplitudes": [0.0] * 6,',
             '"waveAmplitudes": [1.0] * 6,'),
            ("fixture_steepness", "fixture",
             '"waveSteepness": [0.0] * 6,',
             '"waveSteepness": [1.0] * 6,'),
            ("fixture_normal_map", "fixture",
             '"normalMapPath": "",', '"normalMapPath": "x.png",'),
            ("fixture_normal_scroll", "fixture",
             '"normalMapScroll": [0.0, 0.0],',
             '"normalMapScroll": [1.0, 0.0],'),
            ("capture_env", "capture",
             "    environment = scenario_env({",
             "    environment = audit.scene_env({"),
            ("capture_fixed_dt", "capture",
             '"GX_FIXED_DT": "0.0166666667"',
             '"GX_FIXED_DT": "0.0"'),
            ("capture_dock_trace", "capture",
             '"GX_DOCK_TRACE": "1"', '"GX_DOCK_TRACE": "0"'),
            ("capture_scene", "capture",
             '"--gfx", environment', '"--title", environment'),
            ("capture_width", "capture", "width=width",
             "width=width - 1"),
            ("capture_height", "capture", "height=height",
             "height=height - 1"),
            ("capture_fps", "capture", "fps=None", "fps=60"),
            ("capture_frames", "capture", "frames=30", "frames=29"),
            ("capture_shot_frame", "capture", "shot_frame=30",
             "shot_frame=29"),
            ("capture_extra_args", "capture",
             'extra_args=("--gfx-editor",)',
             'extra_args=("--editor",)'),
            ("capture_gl_check", "capture",
             'if "GL_INVALID_OPERATION" in log:', "if False:"),
            ("capture_gl_message", "capture",
             '"water draw reported GL_INVALID_OPERATION"',
             '"GL failure"'),
            ("capture_image_no_convert", "capture",
             '    image = np.asarray(\n'
             '        Image.open(audit.newest_shot(directory))'
             '.convert("RGB"),\n'
             '        dtype=np.float32)',
             '    image = np.asarray(\n'
             '        Image.open(audit.newest_shot(directory)),\n'
             '        dtype=np.float32)'),
            ("capture_dock_crop", "capture",
             "return image[y:y + height, x:x + width], log",
             "return image, log"),
            ("capture_renderer_log", "capture",
             '    (directory / "renderer.log").write_text(log, '
             'encoding="utf-8")\n', ""),
            ("capture_renderer_encoding", "capture",
             '(directory / "renderer.log").write_text(log, '
             'encoding="utf-8")',
             '(directory / "renderer.log").write_text(log)'),
            ("capture_input_write", "capture",
             '    source.write_text(json.dumps(preset), '
             'encoding="utf-8")\n', ""),
            ("capture_input_encoding", "capture",
             'source.write_text(json.dumps(preset), encoding="utf-8")',
             'source.write_text(json.dumps(preset))'),
            ("capture_case_source", "capture_case",
             '    source = run / f"{tag}.json"',
             '    source = run / f"{tag}_x.json"'),
            ("capture_case_source_encoding", "capture_case",
             '    source.write_text(json.dumps(document), '
             'encoding="utf-8")',
             '    source.write_text(json.dumps(document))'),
            ("capture_case_hooks", "capture_case",
             '"GX_AI_INPUT": "0.2 key 295 1"',
             '"GX_AI_INPUT": "0.0 key 0 1"'),
            ("capture_case_preset_hook", "capture_case",
             '"GX_GFX_PRESET_LOAD": str(source),',
             '"GX_GFX_PRESET_LOAD": "other.json",'),
            ("capture_case_ripple_test", "capture_case",
             '"GX_WATER_RIPPLE_TEST": "1",',
             '"GX_WATER_RIPPLE_TEST": "0",'),
            ("capture_case_ripple_trace", "capture_case",
             '"GX_WATER_RIPPLE_TRACE": "1",',
             '"GX_WATER_RIPPLE_TRACE": "0",'),
            ("capture_case_ripple_amp", "capture_case",
             '"GX_WATER_RIPPLE_TEST_AMP": "0.06",',
             '"GX_WATER_RIPPLE_TEST_AMP": "0.0",'),
            ("capture_case_footsteps", "capture_case",
             "    if footsteps:", "    if False:"),
            ("capture_case_log", "capture_case",
             '    (run / f"{tag}.log").write_text(log, '
             'encoding="utf-8")\n', ""),
            ("capture_case_encoding", "capture_case",
             '(run / f"{tag}.log").write_text(log, encoding="utf-8")',
             '(run / f"{tag}.log").write_text(log)'),
            ("capture_case_return", "capture_case",
             "    return image, log", "    return None"),
            ("case_swap", None,
             '    ("off", 0.0, False),\n'
             '    ("normal", 0.0, True),',
             '    ("normal", 0.0, True),\n'
             '    ("off", 0.0, False),'),
            ("case_height", None,
             '    ("height", 1.0, True),',
             '    ("height", 0.0, True),'),
            ("case_footsteps", None,
             '    ("normal", 0.0, True),',
             '    ("normal", 0.0, False),'),
            ("case_repeat", None,
             '    ("repeat", 0.0, True),',
             '    ("repeat", 0.0, False),'),
            ("capture_cases_order", "capture_cases",
             "for tag, height_scale, footsteps in CAPTURE_CASES:",
             "for tag, height_scale, footsteps in "
             "reversed(CAPTURE_CASES):"),
            ("capture_cases_pending", "capture_cases",
             "        if pending_error is not None:\n"
             "            raise pending_error\n", ""),
            ("capture_cases_cancel", "capture_cases",
             "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("capture_cases_no_close", "capture_cases",
             "            if scenarios is not None:\n"
             "                scenarios.close(cancel=failed)",
             "            if False:\n"
             "                scenarios.close(cancel=failed)"),
            ("capture_cases_cleanup_truth", "capture_cases",
             "            if failed:\n"
             "                print(f\"WATER_FOOTSTEP_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)",
             "            if False:\n"
             "                print(f\"WATER_FOOTSTEP_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)"),
            ("capture_cases_cleanup_empty", "capture_cases",
             "            message = str(error) or type(error).__name__",
             "            message = str(error)"),
            ("capture_cases_return", "capture_cases",
             "    return cases", "    return {}"),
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
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
            ("parallel_jobs", None, "PARALLEL_JOBS = 4",
             "PARALLEL_JOBS = 1"),
            ("parse_regex", None,
             'r"WATER_RIPPLE_TRACE: count=(\\d+) '
             'heightScale=([0-9.]+) "',
             'r"WATER_RIPPLE_TRACE: count=(\\d+) '
             'heightScale=([0-9]+) "'),
            ("parse_match", "parse_trace",
             '    match = TRACE_RE.search(log)',
             '    match = TRACE_RE.match(log)'),
            ("parse_missing", "parse_trace",
             '    if not match:\n'
             '        raise RuntimeError("missing WATER_RIPPLE_TRACE")',
             '    if not match:\n'
             '        return {"count": 0, "height_scale": 0.0, '
             '"height_abs_sum": 0.0}'),
            ("parse_count", "parse_trace",
             '"count": int(match.group(1)),',
             '"count": int(match.group(2)),'),
            ("compare_mismatch", "compare",
             "if first.shape != second.shape:",
             "if False:"),
            ("compare_changed", "compare",
             "int((delta.max(axis=2) > 2.0).sum())",
             "int((delta.max(axis=2) > 0.0).sum())"),
            ("compare_max", "compare",
             '"max": float(delta.max()),', '"max": 0.0,'),
            ("require_change_max", "require_change",
             'if metrics["max"] < 1.0 or metrics["changed_2"] < '
             'changed:',
             'if metrics["changed_2"] < changed:'),
            ("require_change_changed", "require_change",
             'if metrics["max"] < 1.0 or metrics["changed_2"] < '
             'changed:',
             'if metrics["max"] < 1.0:'),
            ("require_change_boundary", "require_change",
             'if metrics["max"] < 1.0 or metrics["changed_2"] < '
             'changed:',
             'if metrics["max"] <= 1.0 or metrics["changed_2"] < '
             'changed:'),
            ("require_exact_max", "require_exact",
             'if metrics["max"] != 0.0 or metrics["changed_2"] != 0:',
             'if metrics["changed_2"] != 0:'),
            ("require_exact_changed", "require_exact",
             'if metrics["max"] != 0.0 or metrics["changed_2"] != 0:',
             'if metrics["max"] != 0.0:'),
            ("require_flat_count", "require_flat_trace",
             'if trace["count"] < 3:',
             'if trace["count"] < 2:'),
            ("require_flat_scale", "require_flat_trace",
             'if trace["height_scale"] != 0.0 or '
             'trace["height_abs_sum"] > 1e-7:',
             'if trace["height_abs_sum"] > 1e-7:'),
            ("require_flat_boundary", "require_flat_trace",
             'trace["height_abs_sum"] > 1e-7:',
             'trace["height_abs_sum"] >= 1e-7:'),
            ("require_height_scale", "require_height_trace",
             'if trace["height_scale"] != 1.0 or '
             'trace["height_abs_sum"] < 0.05:',
             'if trace["height_abs_sum"] < 0.05:'),
            ("require_height_amp", "require_height_trace",
             'if trace["height_scale"] != 1.0 or '
             'trace["height_abs_sum"] < 0.05:',
             'if trace["height_scale"] != 1.0:'),
            ("require_height_boundary", "require_height_trace",
             'trace["height_abs_sum"] < 0.05:',
             'trace["height_abs_sum"] <= 0.05:'),
            ("source_encoding", "source_checks",
             '    vertex = (audit.ROOT / "resources/shader/water.vert")'
             '.read_text(\n'
             '        encoding="utf-8")',
             '    vertex = (audit.ROOT / '
             '"resources/shader/water.vert").read_text()'),
            ("source_missing", "source_checks",
             '    required = (\n'
             '        (vertex, "uniform float rippleHeightScale"),',
             '    required = (\n'
             '        (vertex, "uniform float rippleHeightScaleX"),'),
            ("source_ssr", "source_checks",
             '        (ssr, "uniform float waterRippleHeightScale"),',
             '        (ssr, "uniform float waterRippleHeightScaleX"),'),
            ("source_water", "source_checks",
             '        (water, "water->rippleAmp[i] * '
             'water->rippleHeightScale"),',
             '        (water, "water->rippleAmp[i] * 1.0"),'),
            ("source_header", "source_checks",
             '        (header, "SpawnFootstepRipple"),',
             '        (header, "SpawnFootstepRippleX"),'),
            ("source_schema", "source_checks",
             '        (schema, "rippleHeightScale"),',
             '        (schema, "rippleHeightScaleX"),'),
            ("checks_source", "checks",
             "    source_checks()\n", ""),
            ("checks_run", "checks",
             "    cases = capture_cases(run, binary)\n",
             "    cases = {}\n"),
            ("checks_off", "checks",
             '    off = cases["off"][0]',
             '    off = cases["normal"][0]'),
            ("checks_normal", "checks",
             '    normal, normal_log = cases["normal"]',
             '    normal, normal_log = cases["off"]'),
            ("checks_height", "checks",
             '    height, height_log = cases["height"]',
             '    height, height_log = cases["normal"]'),
            ("checks_repeat", "checks",
             '    repeat = cases["repeat"][0]',
             '    repeat = cases["normal"][0]'),
            ("checks_normal_parse", "checks",
             "    normal_trace = parse_trace(normal_log)",
             "    normal_trace = parse_trace(height_log)"),
            ("checks_height_parse", "checks",
             "    height_trace = parse_trace(height_log)",
             "    height_trace = parse_trace(normal_log)"),
            ("checks_metrics_normal", "checks",
             '        "normal_vs_off": compare(normal, off),',
             '        "normal_vs_off": compare(normal, height),'),
            ("checks_metrics_height", "checks",
             '        "height_vs_normal": compare(height, normal),',
             '        "height_vs_normal": compare(height, off),'),
            ("checks_metrics_repeat", "checks",
             '        "repeat": compare(normal, repeat),',
             '        "repeat": compare(normal, normal),'),
            ("checks_threshold_normal", "checks",
             'require_change("normal_vs_off", '
             'metrics["normal_vs_off"], 1000)',
             'require_change("normal_vs_off", '
             'metrics["normal_vs_off"], 1001)'),
            ("checks_threshold_height", "checks",
             'require_change("height_vs_normal", '
             'metrics["height_vs_normal"], 500)',
             'require_change("height_vs_normal", '
             'metrics["height_vs_normal"], 501)'),
            ("checks_trace_flat", "checks",
             '        require_flat_trace(normal_trace)\n', ""),
            ("checks_trace_height", "checks",
             '        require_height_trace(height_trace)\n', ""),
            ("checks_report", "checks",
             '    (run / "report.json").write_text(\n'
             '        json.dumps(metrics, indent=2) + "\\n", '
             'encoding="utf-8")\n', ""),
            ("checks_report_encoding", "checks",
             '(run / "report.json").write_text(\n'
             '        json.dumps(metrics, indent=2) + "\\n", '
             'encoding="utf-8")',
             '(run / "report.json").write_text(\n'
             '        json.dumps(metrics, indent=2) + "\\n")'),
            ("checks_failure_suffix", "checks",
             'f"; evidence retained at {run}"',
             'f"; evidence at {run}"'),
            ("checks_pass_metric_sources", "checks",
             'f"normal={metrics[\'normal_vs_off\'][\'changed_2\']} px "\n'
             '          f"height-delta={metrics[\'height_vs_normal\']'
             '[\'changed_2\']} px "',
             'f"normal={metrics[\'height_vs_normal\'][\'changed_2\']} px "\n'
             '          f"height-delta={metrics[\'normal_vs_off\']'
             '[\'changed_2\']} px "'),
            ("checks_pass_flat", "checks",
             "f\"flat={normal_trace['height_abs_sum']:.6f} \"",
             "f\"flat={height_trace['height_abs_sum']:.6f} \""),
            ("checks_pass_text", "checks",
             'print("WATER_FOOTSTEP_CHECK: PASS "',
             'print("WATER_FOOTSTEP_CHECK: PASSED "'),
            ("main_missing_guard", "main",
             "    if not args.binary.is_file():",
             "    if False:"),
            ("main_missing_message", "main",
             'print(f"WATER_FOOTSTEP_CHECK: missing binary '
             '{args.binary}",',
             'print(f"WATER_FOOTSTEP_CHECK: no binary {args.binary}",'),
            ("main_settings", "main",
             "        with audit.settings_preserved():",
             "        if True:"),
            ("main_error_handler", "main",
             "    except (OSError, RuntimeError) as error:",
             "    except (OSError,) as error:"),
            ("main_error_return", "main",
             'print(f"WATER_FOOTSTEP_CHECK: FAIL — {error}", '
             'file=sys.stderr)\n        return 1',
             'print(f"WATER_FOOTSTEP_CHECK: FAIL — {error}", '
             'file=sys.stderr)\n        return 0'),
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
