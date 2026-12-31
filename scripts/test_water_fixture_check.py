#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the water-fixture gate: fixture mutations,
#   local capture parity, parallel orchestration, ambient isolation and cleanup.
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

import water_fixture_check as check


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
EXPECTED_CASE_ORDER = (
    "ripple_stop", "ripple_move", "ripple_repeat", "ripple_zero",
    "wave_move", "none_move",
)
EXPECTED_CASES = (
    ("ripple_stop", check.RIPPLE, (0.0, 0.0), check.STRENGTH),
    ("ripple_move", check.RIPPLE, tuple(check.SCROLL), check.STRENGTH),
    ("ripple_repeat", check.RIPPLE, tuple(check.SCROLL), check.STRENGTH),
    ("ripple_zero", check.RIPPLE, tuple(check.SCROLL), 0.0),
    ("wave_move", check.WAVE, tuple(check.SCROLL), check.STRENGTH),
    ("none_move", "", tuple(check.SCROLL), check.STRENGTH),
)
VALID_CHANGE = {"max": 2.0, "mean": 0.5, "changed": 1200}
VALID_EXACT = {"max": 0.0, "mean": 0.0, "changed": 0}
EXPECTED_GATE_SOURCE_DIGEST = (
    "e0d6f198cadf472f35d72e2be644425f4af123ea6a52d4cc2af47578697b2c57")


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


def metric_images():
    base = np.zeros((40, 40, 3), dtype=np.float32)
    move = base.copy()
    stop = base.copy()
    wave = base.copy()
    flat_move = move.reshape(-1, 3)
    flat_stop = stop.reshape(-1, 3)
    flat_wave = wave.reshape(-1, 3)
    flat_move[:1200, 0] = 2.0
    flat_stop[:500, 0] = 2.0
    flat_stop[1200:, 0] = 2.0
    flat_wave[:1300, 2] = 2.0
    return {
        "ripple_stop": stop,
        "ripple_move": move,
        "ripple_repeat": move.copy(),
        "ripple_zero": base.copy(),
        "wave_move": wave,
        "none_move": base.copy(),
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


class WaterFixtureTests(unittest.TestCase):
    def test_fixture_isolates_the_normal_map(self):
        document = check.fixture(check.RIPPLE, check.SCROLL, 1.0)
        water = document["water"]
        self.assertEqual(water["normalMapPath"], check.RIPPLE)
        self.assertEqual(water["normalMapScroll"], check.SCROLL)
        self.assertEqual(water["normalMapStrength"], 1.0)
        self.assertEqual(water["normalMapScale"], [6.0, 6.0])
        self.assertEqual(water["proceduralNormalStrength"], 0.0)
        self.assertEqual(water["proceduralNormalScale"], 1.0)
        self.assertEqual(water["automaticRipples"], False)
        self.assertEqual(water["waveCount"], 0)
        self.assertEqual(water["waveAmplitudes"], [0.0] * 6)
        self.assertEqual(water["waveSteepness"], [0.0] * 6)
        state = document["state"]
        self.assertTrue(state["ENABLE_WATER"])
        for key in (
                "ENABLE_SHADOWS", "ENABLE_POINT_SHADOWS",
                "ENABLE_REFLECTIONS", "ENABLE_SSR", "ENABLE_SSAO",
                "ENABLE_BLOOM", "ENABLE_FXAA", "ENABLE_TAA",
                "ENABLE_AGX_TONEMAP"):
            self.assertFalse(state[key], key)
        other = check.fixture(check.WAVE, [0.5, 0.25], 0.0)
        self.assertEqual(other["water"]["normalMapPath"], check.WAVE)
        self.assertEqual(other["water"]["normalMapScroll"], [0.5, 0.25])
        self.assertEqual(other["water"]["normalMapStrength"], 0.0)
        document["water"]["normalMapScroll"] = [9.0]
        document["state"]["ENABLE_WATER"] = False
        fresh = check.fixture(check.RIPPLE, check.SCROLL, 1.0)
        self.assertEqual(
            fresh["water"]["normalMapScroll"], check.SCROLL)
        self.assertTrue(fresh["state"]["ENABLE_WATER"])
        self.assertIsNot(fresh, document)
        self.assertIsNot(fresh["water"], document["water"])

    def test_compare_reports_change_and_shape_mismatch(self):
        first = np.zeros((4, 5, 3), dtype=np.float32)
        second = first.copy()
        second[0, 0] = (1.0, 0.0, 0.0)
        metrics = check.compare(first, second)
        self.assertEqual(metrics["max"], 1.0)
        self.assertEqual(metrics["changed"], 1)
        self.assertIsInstance(metrics["changed"], int)
        self.assertAlmostEqual(metrics["mean"], 1.0 / 60.0)
        exact = check.compare(first, first.copy())
        self.assertEqual(exact, {"max": 0.0, "mean": 0.0, "changed": 0})
        with self.assertRaisesRegex(
                RuntimeError,
                r"water capture size mismatch: \(4, 5, 3\) vs "
                r"\(4, 4, 3\)"):
            check.compare(first, np.zeros((4, 4, 3), dtype=np.float32))

    def test_require_change_and_require_exact_boundaries(self):
        check.require_change(
            "ok", {"max": 2.0, "mean": 0.1, "changed": 1200})
        check.require_change(
            "boundary", {"max": 1.0, "mean": 0.0, "changed": 1000})
        with self.assertRaisesRegex(
                RuntimeError, "small: map/scroll change too small"):
            check.require_change(
                "small", {"max": 0.5, "mean": 0.0, "changed": 1000})
        with self.assertRaisesRegex(
                RuntimeError, "small: map/scroll change too small"):
            check.require_change(
                "small", {"max": 2.0, "mean": 0.0, "changed": 999})
        check.require_exact(
            "exact", {"max": 0.0, "mean": 0.0, "changed": 0})
        check.require_exact(
            "exact-mean", {"max": 0.0, "mean": 0.5, "changed": 0})
        for metrics in (
                {"max": 1.0, "mean": 0.0, "changed": 0},
                {"max": 0.0, "mean": 0.0, "changed": 1}):
            with self.subTest(metrics=metrics):
                with self.assertRaisesRegex(
                        RuntimeError, "drift: control is not exact"):
                    check.require_exact("drift", metrics)


class WaterPoolTests(unittest.TestCase):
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


class WaterEnvironmentTests(unittest.TestCase):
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
            "GX_WATER_AMBIENT": "1",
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


class WaterCaptureTests(unittest.TestCase):
    def test_local_capture_exact_env_args_log_crop_and_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            out = base / "run"
            out.mkdir()
            shot = base / "shot.png"
            rgb = np.zeros((8, 10, 3), dtype=np.uint8)
            for row in range(8):
                for column in range(10):
                    rgb[row, column] = (
                        row * 10, column * 10, (row + column) * 5)
            Image.fromarray(rgb, "RGB").save(shot)
            expected = np.asarray(
                Image.open(shot).convert("RGB"), dtype=np.float32)
            preset = {"name": "fixture", "water": {"normalMapStrength": 1}}
            hooks = {
                "GX_GFX_PRESET_LOAD": "caller placeholder",
                "GX_AI_INPUT": "0.2 key 295 1",
                "GX_WATER_CUSTOM": "x",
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
                                out, "ripple_move", preset,
                                base / "gX_build", hooks)
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(image.dtype, np.float32)
            self.assertEqual(image.shape, (5, 6, 3))
            self.assertTrue(np.array_equal(image, expected[1:6, 2:8]))
            self.assertEqual(output_log, "WATER — CAPTURE LOG\n")
            directory = out / "ripple_move"
            self.assertEqual(
                json.loads((directory / "input.json").read_text(encoding="utf-8")),
                preset)
            self.assertEqual(
                (directory / "renderer.log").read_text(encoding="utf-8"),
                "WATER — CAPTURE LOG\n")
            self.assertEqual(
                (out / "ripple_move" / "input.json").read_text(encoding="utf-8"),
                json.dumps(preset))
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
                "GX_GFX_PRESET_LOAD": "caller placeholder",
                "GX_AI_INPUT": "0.2 key 295 1",
                "GX_WATER_CUSTOM": "x",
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
                        stdout="default log\n", returncode=0)) as default_scene:
                with mock.patch.object(
                        check.audit, "newest_shot",
                        return_value=shot):
                    with mock.patch.object(
                            check.audit, "dock_viewport",
                            return_value=(0, 0, 4, 4)):
                        default_image, default_log = check.capture(
                            out, "default_preset", preset,
                            base / "gX_build",
                            {"GX_AI_INPUT": "0.2 key 295 1"})
            self.assertEqual(default_image.shape, (4, 4, 3))
            self.assertEqual(default_log, "default log\n")
            default_env = default_scene.call_args.args[1]
            self.assertEqual(
                default_env["GX_GFX_PRESET_LOAD"],
                str(out / "default_preset" / "input.json"))
            self.assertEqual(
                (out / "default_preset" / "renderer.log").read_text(
                    encoding="utf-8"),
                "default log\n")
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
                (out / "broken" / "renderer.log").read_text(encoding="utf-8"),
                "GL_INVALID_OPERATION: bad\n")
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(stdout="x\n",
                                                 returncode=0)):
                with self.assertRaises(FileExistsError):
                    check.capture(
                        out, "ripple_move", preset,
                        base / "gX_build", {})

    def test_capture_case_preserves_fixture_log_and_hooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            binary = run / "gX_build"
            image = np.ones((4, 4, 3), dtype=np.float32)
            with mock.patch.object(
                    check, "capture",
                    return_value=(image, "capture log\n")) as capture:
                for tag, normal, scroll, strength in check.CAPTURE_CASES:
                    with self.subTest(tag=tag):
                        capture.reset_mock()
                        tag_run = run / tag
                        tag_run.mkdir()
                        result = check.capture_case(
                            tag_run, tag, normal, scroll, strength, binary)
                        self.assertIs(result, image)
                        source = tag_run / f"{tag}.json"
                        expected = check.fixture(
                            normal, scroll, strength)
                        self.assertEqual(
                            json.loads(source.read_text(encoding="utf-8")), expected)
                        self.assertEqual(
                            source.read_text(encoding="utf-8"), json.dumps(expected))
                        self.assertEqual(
                            (tag_run / f"{tag}.log").read_text(encoding="utf-8"),
                            "capture log\n")
                        capture.assert_called_once_with(
                            tag_run, tag, expected, binary, {
                                "GX_GFX_PRESET_LOAD": str(source),
                                "GX_AI_INPUT": "0.2 key 295 1",
                            })
            with mock.patch.object(
                    check, "capture",
                    side_effect=RuntimeError("capture failed")) as capture:
                target = run / "failure"
                target.mkdir()
                with self.assertRaisesRegex(
                        RuntimeError, "capture failed"):
                    check.capture_case(
                        target, "ripple_stop", check.RIPPLE,
                        [0.0, 0.0], check.STRENGTH, binary)
                self.assertTrue(
                    (target / "ripple_stop.json").exists())
                self.assertFalse(
                    (target / "ripple_stop.log").exists())


class WaterOrchestrationTests(unittest.TestCase):
    def test_capture_cases_exact_order_and_results(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            binary = run / "gX_build"
            images = {tag: np.full((2, 2, 3), index, dtype=np.float32)
                      for index, tag in enumerate(EXPECTED_CASE_ORDER)}
            events = []
            pool = FakePool(events, images)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                result = check.capture_cases(run, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                list(EXPECTED_CASE_ORDER))
            for index, (key, function, args, kwargs) in enumerate(
                    pool.submissions):
                tag, normal, scroll, strength = check.CAPTURE_CASES[index]
                self.assertEqual(key, tag)
                self.assertIs(function, check.capture_case)
                self.assertEqual(args, (
                    run, tag, normal, scroll, strength, binary))
                self.assertEqual(kwargs, {})
            self.assertEqual(
                pool.result_keys, list(EXPECTED_CASE_ORDER))
            self.assertEqual(list(result), list(EXPECTED_CASE_ORDER))
            for tag in EXPECTED_CASE_ORDER:
                self.assertIs(result[tag], images[tag])
            labels = [event[0] for event in events]
            first_result = labels.index("result")
            self.assertTrue(all(
                label == "submit" for label in labels[:first_result]))
            self.assertEqual(events[-1], ("close", False))
            self.assertEqual(pool.closed, [False])

    def test_capture_cases_failure_cleanup_precedence_interrupts(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            binary = run / "gX_build"
            results = {
                tag: RuntimeError(f"{tag} failed")
                for tag in EXPECTED_CASE_ORDER}
            results["ripple_move"] = "ok"
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "ripple_stop failed"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                pool.result_keys,
                ["ripple_stop"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"image:{tag}" for tag in EXPECTED_CASE_ORDER}
            events = []
            pool = FakePool(events, results, submit_error="wave_move")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected submit failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                ["ripple_stop", "ripple_move", "ripple_repeat",
                 "ripple_zero"])
            self.assertEqual(
                pool.result_keys,
                ["ripple_stop", "ripple_move", "ripple_repeat",
                 "ripple_zero"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"image:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["ripple_stop"] = RuntimeError("earlier failure")
            events = []
            pool = FakePool(events, results, submit_error="wave_move")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "earlier failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["ripple_stop"])
            self.assertEqual(pool.closed, [True])

            class InterruptPool(FakePool):
                def submit(self, key, function, *args, **kwargs):
                    if key == "wave_move":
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
                tag: f"image:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["ripple_zero"] = KeyboardInterrupt("result interrupt")
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "result interrupt"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                pool.result_keys,
                ["ripple_stop", "ripple_move", "ripple_repeat",
                 "ripple_zero"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"image:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["ripple_move"] = RuntimeError("primary failed")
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
                "WATER_FIXTURE_CHECK: FAIL — close failed\n")
            self.assertEqual(pool.closed, [True])
            for label, error, message in (
                    ("close", OSError("close failed"), "close failed"),
                    ("empty", OSError(), "OSError")):
                with self.subTest(label=label):
                    events = []
                    pool = FakePool(
                        events, results={
                            tag: f"image:{tag}" for tag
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
                        tag: f"image:{tag}" for tag
                        in EXPECTED_CASE_ORDER}
                    if expected_cancel:
                        results["ripple_stop"] = RuntimeError(
                            "primary failed")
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
                      binary=None, images=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        out = base / "out"
        binary = base / "gX_build" if binary is None else binary
        calls = []
        image_map = metric_images() if images is None else images

        def fake_capture_cases(run, binary_arg):
            calls.append((run, binary_arg))
            if capture_error is not None:
                raise capture_error
            return image_map

        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(
                check, "capture_cases", side_effect=fake_capture_cases))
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
            calls=calls, runs=runs, image_map=image_map)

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
            "scroll": check.compare(
                result.image_map["ripple_move"],
                result.image_map["ripple_stop"]),
            "map_identity": check.compare(
                result.image_map["ripple_move"],
                result.image_map["wave_move"]),
            "map_vs_none": check.compare(
                result.image_map["ripple_move"],
                result.image_map["none_move"]),
            "zero_vs_none": check.compare(
                result.image_map["ripple_zero"],
                result.image_map["none_move"]),
            "repeat": check.compare(
                result.image_map["ripple_move"],
                result.image_map["ripple_repeat"]),
        }
        self.assertEqual(metrics["scroll"]["max"], 2.0)
        self.assertEqual(metrics["scroll"]["changed"], 1100)
        self.assertAlmostEqual(
            metrics["scroll"]["mean"], 2200.0 / 4800.0)
        self.assertEqual(metrics["map_identity"]["max"], 2.0)
        self.assertEqual(metrics["map_identity"]["changed"], 1300)
        self.assertAlmostEqual(
            metrics["map_identity"]["mean"], 5000.0 / 4800.0)
        self.assertEqual(metrics["map_vs_none"]["max"], 2.0)
        self.assertEqual(metrics["map_vs_none"]["changed"], 1200)
        self.assertAlmostEqual(metrics["map_vs_none"]["mean"], 0.5)
        self.assertEqual(metrics["zero_vs_none"], VALID_EXACT)
        self.assertEqual(
            (run / "report.json").read_text(encoding="utf-8"),
            json.dumps(metrics, indent=2) + "\n")
        self.assertEqual(
            result.stdout,
            "WATER_FIXTURE_CHECK: PASS scroll=1100 px "
            "map-delta=1300 px zero/repeat exact\n")

    def test_checks_validation_failures_report_and_messages(self):
        labels = (
            ("scroll", 0, "map/scroll change too small",
             {"max": 0.0, "mean": 0.0, "changed": 0}),
            ("map_identity", 1, "map/scroll change too small",
             {"max": 0.0, "mean": 0.0, "changed": 0}),
            ("map_vs_none", 2, "map/scroll change too small",
             {"max": 2.0, "mean": 0.0, "changed": 999}),
            ("zero_vs_none", 3, "control is not exact",
             {"max": 1.0, "mean": 0.0, "changed": 0}),
            ("repeat", 4, "control is not exact",
             {"max": 0.0, "mean": 0.0, "changed": 1}),
        )
        for label, index, message, bad_metrics in labels:
            with self.subTest(label=label):
                values = [VALID_CHANGE, VALID_CHANGE, VALID_CHANGE,
                          VALID_EXACT, VALID_EXACT]
                values[index] = bad_metrics
                result = self.invoke_checks(compare_side_effect=values)
                self.assertIsInstance(result.error, RuntimeError)
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "")
                run = result.calls[0][0]
                expected = (
                    f"{label}: {message}: {bad_metrics}; "
                    f"evidence retained at {run}")
                self.assertEqual(str(result.error), expected)
                self.assertTrue((run / "report.json").is_file())
                self.assertEqual(
                    json.loads((run / "report.json").read_text(encoding="utf-8")),
                    dict(zip(("scroll", "map_identity", "map_vs_none",
                              "zero_vs_none", "repeat"), values)))
        values = [
            {"max": 0.0, "mean": 0.0, "changed": 0},
            VALID_CHANGE,
            VALID_CHANGE,
            {"max": 1.0, "mean": 0.0, "changed": 1},
            VALID_EXACT,
        ]
        result = self.invoke_checks(compare_side_effect=values)
        self.assertIsInstance(result.error, RuntimeError)
        run = result.calls[0][0]
        expected = (
            f"scroll: map/scroll change too small: {values[0]}; "
            f"zero_vs_none: control is not exact: {values[3]}; "
            f"evidence retained at {run}")
        self.assertEqual(str(result.error), expected)
        self.assertEqual(
            json.loads((run / "report.json").read_text(encoding="utf-8")),
            dict(zip(("scroll", "map_identity", "map_vs_none",
                      "zero_vs_none", "repeat"), values)))
        boundary = {"max": 1.0, "mean": 0.0, "changed": 1000}
        result = self.invoke_checks(
            compare_side_effect=[
                boundary, boundary, boundary, VALID_EXACT, VALID_EXACT])
        self.assertIsNone(result.error)
        self.assertEqual(
            result.stdout,
            "WATER_FIXTURE_CHECK: PASS scroll=1000 px "
            "map-delta=1000 px zero/repeat exact\n")

    def test_checks_capture_error_propagates_without_report(self):
        result = self.invoke_checks(
            capture_error=RuntimeError("capture failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "capture failed")
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.calls), 1)
        run = result.calls[0][0]
        self.assertFalse((run / "report.json").exists())


class WaterMainTests(unittest.TestCase):
    def test_main_missing_binary_settings_order_and_errors(self):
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
                                ["water_fixture_check.py"] + arguments):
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
                f"WATER_FIXTURE_CHECK: missing binary {missing}\n")
            self.assertEqual(result.events, [])
            result = run(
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
                result = run(["--binary", "gX_build", "--out",
                              "relative_out"])
            finally:
                os.chdir(previous_cwd)
            self.assertEqual(result.code, 0)
            self.assertEqual(result.stdout, "")
            self.assertEqual(result.stderr, "")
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
                        f"WATER_FIXTURE_CHECK: FAIL — {error}\n")
                    self.assertEqual(result.events[0], "settings-enter")
                    self.assertEqual(result.events[-1], "settings-exit")
                    self.assertEqual(len(result.events), 3)

    def test_constants_makefile_and_source_contract(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        self.assertEqual(
            tuple((tag, normal, tuple(scroll), strength)
                  for tag, normal, scroll, strength in check.CAPTURE_CASES),
            EXPECTED_CASES)
        self.assertEqual(
            check.OUT, check.audit.SCRATCH / "water_fixture_check")
        self.assertEqual(
            check.RIPPLE,
            "resources/texture/test/water_ripple_normal.png")
        self.assertEqual(
            check.WAVE,
            "resources/texture/test/water_wave_normal.png")
        self.assertEqual(check.SCROLL, [0.12, 0.08])
        self.assertEqual(check.STRENGTH, 1.0)
        source = (
            check.audit.ROOT / "scripts" /
            "water_fixture_check.py").read_text(encoding="utf-8")
        self.assertNotIn(
            "from water_refraction_check import capture", source)
        self.assertIn(
            "from water_refraction_check import scene", source)
        makefile_lines = (
            check.audit.ROOT / "Makefile").read_text(
                encoding="utf-8").splitlines()
        target = makefile_lines.index("water-fixture-check: all")
        recipe = []
        for line in makefile_lines[target + 1:]:
            if not line.startswith("\t"):
                break
            recipe.append(line)
        self.assertEqual(recipe, [
            '\t@echo "== [gX CI] generated water fixtures =="',
            "\tpython3 -m unittest discover -s scripts -p "
            "test_water_fixture_check.py",
            "\tDISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py "
            "--name water_fixture -- python3 scripts/water_fixture_check.py",
        ])

    def test_gate_source_manifest_matches_contract(self):
        source = (
            check.audit.ROOT / "scripts" /
            "water_fixture_check.py").read_text(encoding="utf-8")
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
            ("no_water_prefix", None,
             '"GX_THEME_",\n    "GX_WATER_", "GX_WAVETABLE_",',
             '"GX_THEME_", "GX_WAVETABLE_",'),
            ("no_material_debug_prefix", None,
             '"GX_LOG_",\n    "GX_MATERIAL_DEBUG_", "GX_PHYSICS_",',
             '"GX_LOG_", "GX_PHYSICS_",'),
            ("no_ssr_prefix", None, '"GX_SSR_", ', ""),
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
            ("capture_dock_crop", "capture",
             "return image[y:y + height, x:x + width], log",
             "return image, log"),
            ("capture_renderer_log", "capture",
             '    (directory / "renderer.log").write_text(\n'
             '        log, encoding="utf-8")\n', ""),
            ("capture_renderer_encoding", "capture",
             '(directory / "renderer.log").write_text(\n'
             '        log, encoding="utf-8")',
             '(directory / "renderer.log").write_text(log)'),
            ("capture_input_write", "capture",
             '    source.write_text(json.dumps(preset), '
             'encoding="utf-8")\n', ""),
            ("capture_case_hooks", "capture_case",
             '"GX_AI_INPUT": "0.2 key 295 1"',
             '"GX_AI_INPUT": "0.0 key 0 1"'),
            ("capture_case_preset_hook", "capture_case",
             '"GX_GFX_PRESET_LOAD": str(source)',
             '"GX_GFX_PRESET_LOAD": "other.json"'),
            ("capture_case_log", "capture_case",
             '    (run / f"{tag}.log").write_text(log, '
             'encoding="utf-8")\n', ""),
            ("capture_case_encoding", "capture_case",
             '(run / f"{tag}.log").write_text(log, encoding="utf-8")',
             '(run / f"{tag}.log").write_text(log)'),
            ("capture_case_return", "capture_case",
             "    return image", "    return None"),
            ("case_order", None,
             '    ("ripple_stop", RIPPLE, [0.0, 0.0], STRENGTH),\n'
             '    ("ripple_move", RIPPLE, SCROLL, STRENGTH),',
             '    ("ripple_move", RIPPLE, SCROLL, STRENGTH),\n'
             '    ("ripple_stop", RIPPLE, [0.0, 0.0], STRENGTH),'),
            ("case_ripple_zero", None,
             '    ("ripple_zero", RIPPLE, SCROLL, 0.0),',
             '    ("ripple_zero", RIPPLE, SCROLL, 1.0),'),
            ("case_wave_path", None,
             '    ("wave_move", WAVE, SCROLL, STRENGTH),',
             '    ("wave_move", RIPPLE, SCROLL, STRENGTH),'),
            ("case_none_path", None,
             '    ("none_move", "", SCROLL, STRENGTH),',
             '    ("none_move", RIPPLE, SCROLL, STRENGTH),'),
            ("capture_cases_order", "capture_cases",
             "for tag, normal_path, scroll, strength in CAPTURE_CASES:",
             "for tag, normal_path, scroll, strength in "
             "reversed(CAPTURE_CASES):"),
            ("capture_cases_pending", "capture_cases",
             "        if pending_error is not None:\n"
             "            raise pending_error\n", ""),
            ("capture_cases_cancel", "capture_cases",
             "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("capture_cases_cleanup_truth", "capture_cases",
             "            if failed:\n"
             "                print(f\"WATER_FIXTURE_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)",
             "            if False:\n"
             "                print(f\"WATER_FIXTURE_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)"),
            ("capture_cases_cleanup_empty", "capture_cases",
             "            message = str(error) or type(error).__name__",
             "            message = str(error)"),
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
            ("checks_run", "checks",
             "    images = capture_cases(run, binary)\n",
             "    images = {}\n"),
            ("checks_report", "checks",
             '    (run / "report.json").write_text(\n'
             '        json.dumps(metrics, indent=2) + "\\n", '
             'encoding="utf-8")\n', ""),
            ("checks_failure_suffix", "checks",
             "f\"; evidence retained at {run}\"",
             "f\"; evidence at {run}\""),
            ("checks_pass_metric_sources", "checks",
             'f"scroll={metrics[\'scroll\'][\'changed\']} px "\n'
             '          f"map-delta={metrics[\'map_identity\'][\'changed\']} '
             'px "',
             'f"scroll={metrics[\'map_identity\'][\'changed\']} px "\n'
             '          f"map-delta={metrics[\'scroll\'][\'changed\']} px "'),
            ("checks_pass_text", "checks",
             'print("WATER_FIXTURE_CHECK: PASS "',
             'print("WATER_FIXTURE_CHECK: PASSED "'),
            ("compare_mismatch", "compare",
             "if first.shape != second.shape:",
             "if False:"),
            ("compare_changed", "compare",
             "int((delta.max(axis=2) > 0.0).sum())",
             "int((delta > 0.0).sum())"),
            ("require_change_max", "require_change",
             'if metrics["max"] < 1.0 or metrics["changed"] < 1000:',
             "if metrics[\"changed\"] < 1000:"),
            ("require_change_changed", "require_change",
             'if metrics["max"] < 1.0 or metrics["changed"] < 1000:',
             "if metrics[\"max\"] < 1.0:"),
            ("require_exact_max", "require_exact",
             'if metrics["max"] != 0.0 or metrics["changed"] != 0:',
             "if metrics[\"changed\"] != 0:"),
            ("require_exact_changed", "require_exact",
             'if metrics["max"] != 0.0 or metrics["changed"] != 0:',
             "if metrics[\"max\"] != 0.0:"),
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
