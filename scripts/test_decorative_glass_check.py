#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the decorative-glass gate: fixture wiring,
#   local capture parity, parallel orchestration, isolation and cleanup.
"""Unit tests for the cellular decorative-glass gate."""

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
import decorative_glass_check as check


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
EXPECTED_CASE_ORDER = ("none", "color", "normal", "both", "repeat")
EXPECTED_CASES = (
    ("none", None, None),
    ("color", check.COLOR, None),
    ("normal", None, check.NORMAL),
    ("both", check.COLOR, check.NORMAL),
    ("repeat", check.COLOR, check.NORMAL),
)
VALID_CHANGE = {"max": 2.0, "mean": 0.5, "changed_2": 1200}
VALID_EXACT = {"max": 0.0, "mean": 0.0, "changed_2": 0}
EXPECTED_GATE_SOURCE_DIGEST = (
    "cea0d05c1dabaa40cd81fa4e0154188226852f67f0e918b7b6a31f9f016e6b89")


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
    none = np.zeros((64, 64, 3), dtype=np.float32)
    color = none.copy()
    color.reshape(-1, 3)[0:1100, 0] = 5.0
    normal = none.copy()
    normal.reshape(-1, 3)[1100:2300, 1] = 5.0
    both = none.copy()
    both.reshape(-1, 3)[0:1100, 0] = 5.0
    both.reshape(-1, 3)[2300:3700, 2] = 5.0
    return {
        "none": none,
        "color": color,
        "normal": normal,
        "both": both,
        "repeat": both.copy(),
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


class DecorativeGlassFixtureTests(unittest.TestCase):
    def model(self, color_path, normal_path):
        document = check.fixture(color_path, normal_path)
        index = next(index for index, model in enumerate(document["models"])
                     if model["params"].get("enableRefraction"))
        return document, document["models"][index]

    def test_none_has_no_injected_maps(self):
        document, model = self.model(None, None)
        self.assertEqual(document["textures"], [])
        self.assertEqual(model["textureID"], [-1] * 8)
        self.assertEqual(model["texturePurpose"], [-1] * 8)
        self.assertEqual(model["params"]["injectedNormalMapID"], -1)

    def test_color_uses_the_albedo_slot(self):
        document, model = self.model(check.COLOR, None)
        self.assertEqual(document["textures"], [{"path": check.COLOR}])
        self.assertEqual(model["textureID"][0], 0)
        self.assertEqual(model["texturePurpose"][0], 0)
        self.assertTrue(all(value == -1 for value in model["textureID"][1:]))
        self.assertEqual(model["params"]["injectedNormalMapID"], -1)

    def test_normal_uses_the_injected_normal_slot(self):
        document, model = self.model(None, check.NORMAL)
        self.assertEqual(document["textures"], [{"path": check.NORMAL}])
        self.assertEqual(model["textureID"], [-1] * 8)
        self.assertEqual(model["params"]["injectedNormalMapID"], 0)

    def test_both_use_disjoint_texture_slots(self):
        document, model = self.model(check.COLOR, check.NORMAL)
        self.assertEqual(document["textures"],
                         [{"path": check.COLOR}, {"path": check.NORMAL}])
        self.assertEqual(model["textureID"][0], 0)
        self.assertEqual(model["texturePurpose"][0], 0)
        self.assertEqual(model["params"]["injectedNormalMapID"], 1)
        self.assertEqual(model["params"]["normalMapFactor"], 1.0)
        self.assertEqual(model["params"]["normalMapScale"], [6.0, 6.0])

    def test_shadow_and_temporal_effects_stay_off(self):
        document, _ = self.model(check.COLOR, check.NORMAL)
        for key in ("ENABLE_SHADOWS", "ENABLE_POINT_SHADOWS", "ENABLE_SSR",
                    "ENABLE_TAA", "ENABLE_SSAO", "ENABLE_BLOOM",
                    "ENABLE_REFLECTIONS", "ENABLE_FXAA",
                    "ENABLE_AGX_TONEMAP"):
            self.assertIs(document["state"][key], False)

    def test_assets_are_present_and_distinct(self):
        root = audit.ROOT
        color = np.asarray(Image.open(root / check.COLOR).convert("RGBA"))
        normal = np.asarray(Image.open(root / check.NORMAL).convert("RGBA"))
        self.assertEqual(color.shape, (128, 128, 4))
        self.assertEqual(normal.shape, (128, 128, 4))
        unique = len(np.unique(color[..., :3].reshape(-1, 3), axis=0))
        self.assertGreater(unique, 256)
        self.assertFalse(np.array_equal(color, normal))

    def test_fixture_copies_source_document(self):
        source, index = check.glass_fixture()
        before = json.loads(json.dumps(source))
        with mock.patch.object(
                check, "glass_fixture", return_value=(source, index)):
            first = check.fixture(check.COLOR, check.NORMAL)
            second = check.fixture(check.COLOR, check.NORMAL)
        self.assertIsNot(first, source)
        self.assertIsNot(first, second)
        self.assertIsNot(first["state"], source["state"])
        self.assertIsNot(first["state"], second["state"])
        self.assertIsNot(
            first["models"][index]["params"],
            source["models"][index]["params"])
        first["state"]["ENABLE_SSR"] = True
        first["models"][index]["params"]["normalMapScale"] = [1.0, 1.0]
        self.assertEqual(json.loads(json.dumps(source)), before)
        self.assertIs(second["state"]["ENABLE_SSR"], False)
        self.assertEqual(
            second["models"][index]["params"]["normalMapScale"],
            [6.0, 6.0])


class DecorativeGlassMetricTests(unittest.TestCase):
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
        reverse = check.compare(base, changed)
        self.assertEqual(metrics, reverse)
        self.assertEqual(check.compare(base, base), VALID_EXACT)

    def test_require_change_and_require_exact_boundaries(self):
        check.require_change("patch", {"max": 1.0, "changed_2": 1000}, 1000)
        check.require_change(
            "strong", {"max": 2.0, "changed_2": 1200}, 1200)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change(
                "small", {"max": 0.999, "changed_2": 1200}, 1000)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change(
                "small", {"max": 2.0, "changed_2": 999}, 1000)
        check.require_exact("repeat", {"max": 0.0, "changed_2": 0})
        check.require_exact(
            "mean-ignored", {"max": 0.0, "mean": 0.5, "changed_2": 0})
        for metrics in (
                {"max": 1.0, "mean": 0.0, "changed_2": 0},
                {"max": 0.0, "mean": 0.0, "changed_2": 1}):
            with self.subTest(metrics=metrics):
                with self.assertRaisesRegex(RuntimeError, "not exact"):
                    check.require_exact("repeat", metrics)

    def test_shape_mismatch_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "size mismatch"):
            check.compare(np.zeros((8, 8, 3), dtype=np.float32),
                          np.zeros((9, 8, 3), dtype=np.float32))


class DecorativeGlassPoolTests(unittest.TestCase):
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


class DecorativeGlassEnvironmentTests(unittest.TestCase):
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
            "GX_GLASS_CUSTOM": "1",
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


class DecorativeGlassCaptureTests(unittest.TestCase):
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
            preset = {"name": "fixture", "state": {"ENABLE_SSR": False}}
            hooks = {
                "GX_AI_INPUT": "0.2 key 295 1",
                "GX_GLASS_TEST_MOVE": "1",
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
            log = "\x1b[32mGLASS — CAPTURE LOG\x1b[0m\n"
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
                                out, "both", preset,
                                base / "gX_build", hooks)
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(image.dtype, np.float32)
            self.assertEqual(image.shape, (5, 6, 3))
            self.assertTrue(np.array_equal(image, expected[1:6, 2:8]))
            self.assertEqual(output_log, "GLASS — CAPTURE LOG\n")
            directory = out / "both"
            self.assertEqual(
                json.loads((directory / "input.json").read_text(
                    encoding="utf-8")),
                preset)
            self.assertEqual(
                (directory / "input.json").read_text(encoding="utf-8"),
                json.dumps(preset))
            self.assertEqual(
                (directory / "renderer.log").read_text(encoding="utf-8"),
                "GLASS — CAPTURE LOG\n")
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
                "GX_GLASS_TEST_MOVE": "1",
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
                "GLASS — CAPTURE LOG\n", 10, 8)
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
                        out, "both", preset, base / "gX_build", {})

    def test_capture_case_preserves_fixture_log_and_hooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            binary = run / "gX_build"
            image = np.ones((4, 4, 3), dtype=np.float32)
            calls = []
            real_fixture = check.fixture

            def recording_fixture(color_path, normal_path):
                calls.append((color_path, normal_path))
                return real_fixture(color_path, normal_path)

            log = "GLASS — capture log\n"
            with mock.patch.object(
                    check, "fixture", side_effect=recording_fixture):
                with mock.patch.object(
                        check, "capture",
                        return_value=(image, log)) as capture:
                    for tag, color_path, normal_path in check.CAPTURE_CASES:
                        with self.subTest(tag=tag):
                            calls.clear()
                            capture.reset_mock()
                            result = check.capture_case(
                                run, tag, color_path, normal_path, binary)
                            self.assertIs(result, image)
                            self.assertEqual(calls, [(color_path, normal_path)])
                            expected = check.fixture(
                                color_path, normal_path)
                            self.assertEqual(
                                (run / f"{tag}.log").read_text(
                                    encoding="utf-8"),
                                log)
                            capture.assert_called_once_with(
                                run, tag, expected, binary, {
                                    "GX_AI_INPUT": "0.2 key 295 1",
                                })
            with mock.patch.object(
                    check, "capture",
                    side_effect=RuntimeError("capture failed")):
                with self.assertRaisesRegex(
                        RuntimeError, "capture failed"):
                    check.capture_case(
                        run, "failed", check.COLOR, check.NORMAL, binary)
                self.assertFalse((run / "failed.log").exists())


class DecorativeGlassOrchestrationTests(unittest.TestCase):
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
                tag, color_path, normal_path = check.CAPTURE_CASES[index]
                self.assertEqual(key, tag)
                self.assertIs(function, check.capture_case)
                self.assertEqual(args, (
                    run, tag, color_path, normal_path, binary))
                self.assertEqual(kwargs, {})
            self.assertEqual(
                pool.result_keys, list(EXPECTED_CASE_ORDER))
            self.assertEqual(list(result), list(EXPECTED_CASE_ORDER))
            for tag in EXPECTED_CASE_ORDER:
                self.assertIs(result[tag], images[tag])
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
            results["color"] = "ok"
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "none failed"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["none"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"image:{tag}" for tag in EXPECTED_CASE_ORDER}
            events = []
            pool = FakePool(events, results, submit_error="both")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected submit failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                ["none", "color", "normal"])
            self.assertEqual(
                pool.result_keys, ["none", "color", "normal"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"image:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["none"] = RuntimeError("earlier failure")
            events = []
            pool = FakePool(events, results, submit_error="both")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "earlier failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["none"])
            self.assertEqual(pool.closed, [True])

            class InterruptPool(FakePool):
                def submit(self, key, function, *args, **kwargs):
                    if key == "both":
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
            results["normal"] = KeyboardInterrupt("result interrupt")
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "result interrupt"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                pool.result_keys, ["none", "color", "normal"])
            self.assertEqual(pool.closed, [True])
            results = {
                tag: f"image:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["color"] = RuntimeError("primary failed")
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
                "DECORATIVE_GLASS_CHECK: FAIL — close failed\n")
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
                        results["none"] = RuntimeError("primary failed")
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
        image_map = metric_cases() if images is None else images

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
        images = result.image_map
        metrics = {
            "color_vs_none": check.compare(
                images["color"], images["none"]),
            "normal_vs_none": check.compare(
                images["normal"], images["none"]),
            "both_vs_color": check.compare(
                images["both"], images["color"]),
            "both_vs_normal": check.compare(
                images["both"], images["normal"]),
            "repeat": check.compare(
                images["both"], images["repeat"]),
        }
        self.assertEqual(metrics["color_vs_none"]["changed_2"], 1100)
        self.assertEqual(metrics["normal_vs_none"]["changed_2"], 1200)
        self.assertEqual(metrics["both_vs_color"]["changed_2"], 1400)
        self.assertEqual(metrics["both_vs_normal"]["changed_2"], 3700)
        self.assertEqual(len({
            metrics[label]["changed_2"] for label in (
                "color_vs_none", "normal_vs_none",
                "both_vs_color", "both_vs_normal")}), 4)
        self.assertEqual(len({
            metrics[label]["mean"] for label in (
                "color_vs_none", "normal_vs_none",
                "both_vs_color", "both_vs_normal")}), 4)
        self.assertEqual(metrics["color_vs_none"]["max"], 5.0)
        self.assertAlmostEqual(
            metrics["color_vs_none"]["mean"], 5500.0 / 12288.0)
        self.assertAlmostEqual(
            metrics["both_vs_color"]["mean"], 7000.0 / 12288.0)
        self.assertEqual(metrics["repeat"], VALID_EXACT)
        self.assertEqual(
            (run / "report.json").read_text(encoding="utf-8"),
            json.dumps(metrics, indent=2) + "\n")
        self.assertEqual(
            result.stdout,
            "DECORATIVE_GLASS_CHECK: PASS color=1100 px "
            "normal=1200 px both-vs-color=1400 px "
            "both-vs-normal=3700 px repeat exact\n")

    def test_checks_validation_failures_report_and_messages(self):
        effect_cases = (
            ("color_vs_none", 0),
            ("normal_vs_none", 1),
            ("both_vs_color", 2),
            ("both_vs_normal", 3),
        )
        bad_variants = (
            ("max", {"max": 0.5, "mean": 0.5, "changed_2": 1200}),
            ("changed", {"max": 2.0, "mean": 0.5, "changed_2": 999}),
        )
        for label, index in effect_cases:
            for kind, bad_metrics in bad_variants:
                with self.subTest(label=label, kind=kind):
                    values = [
                        dict(VALID_CHANGE) for _ in range(4)]
                    values.append(dict(VALID_EXACT))
                    values[index] = dict(bad_metrics)
                    result = self.invoke_checks(
                        compare_side_effect=values)
                    self.assertIsInstance(result.error, RuntimeError)
                    run = result.calls[0][0]
                    expected = (
                        f"{label}: glass map effect too small: "
                        f"{bad_metrics}; evidence retained at {run}")
                    self.assertEqual(str(result.error), expected)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(result.stderr, "")
                    self.assertEqual(
                        json.loads((run / "report.json").read_text(
                            encoding="utf-8")),
                        dict(zip((
                            "color_vs_none", "normal_vs_none",
                            "both_vs_color", "both_vs_normal", "repeat"),
                            values)))
        for kind, bad_metrics in (
                ("max", {"max": 1.0, "mean": 0.0, "changed_2": 0}),
                ("changed", {"max": 0.0, "mean": 0.0, "changed_2": 1})):
            with self.subTest(label="repeat", kind=kind):
                values = [dict(VALID_CHANGE) for _ in range(4)]
                values.append(dict(bad_metrics))
                result = self.invoke_checks(compare_side_effect=values)
                self.assertIsInstance(result.error, RuntimeError)
                self.assertEqual(
                    str(result.error),
                    f"repeat: repeat is not exact: {bad_metrics}; "
                    f"evidence retained at {result.calls[0][0]}")
        values = [
            {"max": 0.5, "mean": 0.0, "changed_2": 1200},
            {"max": 0.5, "mean": 0.0, "changed_2": 1200},
            dict(VALID_CHANGE),
            dict(VALID_CHANGE),
            {"max": 1.0, "mean": 0.0, "changed_2": 0},
        ]
        result = self.invoke_checks(compare_side_effect=values)
        self.assertIsInstance(result.error, RuntimeError)
        run = result.calls[0][0]
        self.assertEqual(
            str(result.error),
            f"color_vs_none: glass map effect too small: {values[0]}; "
            f"evidence retained at {run}")
        self.assertEqual(
            json.loads((run / "report.json").read_text(encoding="utf-8")),
            dict(zip((
                "color_vs_none", "normal_vs_none", "both_vs_color",
                "both_vs_normal", "repeat"), values)))
        boundary = {"max": 1.0, "mean": 0.0, "changed_2": 1000}
        result = self.invoke_checks(
            compare_side_effect=[
                dict(boundary), dict(boundary), dict(boundary),
                dict(boundary), dict(VALID_EXACT)])
        self.assertIsNone(result.error)
        self.assertEqual(
            result.stdout,
            "DECORATIVE_GLASS_CHECK: PASS color=1000 px normal=1000 px "
            "both-vs-color=1000 px both-vs-normal=1000 px repeat exact\n")

    def test_checks_repeat_drift_rejected_with_real_images(self):
        images = metric_cases()
        images["repeat"] = images["both"].copy()
        images["repeat"][0, 0, 0] = 2.0
        result = self.invoke_checks(images=images)
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
        run = result.calls[0][0]
        self.assertEqual(result.runs, [run])
        metrics = {
            "color_vs_none": check.compare(
                images["color"], images["none"]),
            "normal_vs_none": check.compare(
                images["normal"], images["none"]),
            "both_vs_color": check.compare(
                images["both"], images["color"]),
            "both_vs_normal": check.compare(
                images["both"], images["normal"]),
            "repeat": check.compare(
                images["both"], images["repeat"]),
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


class DecorativeGlassMainTests(unittest.TestCase):
    def run_main(self, base, arguments, checks_side_effect=None):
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
                        ["decorative_glass_check.py"] + arguments):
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
                base, ["--binary", str(missing), "--out", str(out)])
            self.assertEqual(result.code, 1)
            self.assertEqual(result.stdout, "")
            self.assertEqual(
                result.stderr,
                f"DECORATIVE_GLASS_CHECK: missing binary {missing}\n")
            self.assertEqual(result.events, [])
            result = self.run_main(
                base, ["--binary", str(binary), "--out", str(out)])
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
                    base, ["--binary", "gX_build", "--out",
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
                    result = self.run_main(
                        base, ["--binary", str(binary), "--out", str(out)],
                        checks_side_effect=error)
                    self.assertEqual(result.code, 1)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(
                        result.stderr,
                        f"DECORATIVE_GLASS_CHECK: FAIL — {error}\n")
                    self.assertEqual(result.events[0], "settings-enter")
                    self.assertEqual(result.events[-1], "settings-exit")
                    self.assertEqual(len(result.events), 3)
            with self.assertRaisesRegex(
                    KeyboardInterrupt, "stop"):
                self.run_main(
                    base, ["--binary", str(binary), "--out", str(out)],
                    checks_side_effect=KeyboardInterrupt("stop"))

    def test_constants_makefile_and_source_contract(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        self.assertEqual(tuple(check.CAPTURE_CASES), EXPECTED_CASES)
        self.assertEqual(
            check.OUT, check.audit.SCRATCH / "decorative_glass_check")
        self.assertEqual(
            check.COLOR,
            "resources/texture/test/decorative_glass_color.png")
        self.assertEqual(
            check.NORMAL,
            "resources/texture/test/decorative_glass_normal.png")
        source = (
            check.audit.ROOT / "scripts" /
            "decorative_glass_check.py").read_text(encoding="utf-8")
        self.assertNotIn("from water_refraction_check import", source)
        self.assertIn(
            "from glass_refraction_check import fixture as "
            "glass_fixture", source)
        self.assertIn("scenario_env({", source)
        self.assertIn("def capture(out, tag, preset, binary, hooks", source)
        makefile_lines = (
            check.audit.ROOT / "Makefile").read_text(
                encoding="utf-8").splitlines()
        target = makefile_lines.index("decorative-glass-check: all")
        recipe = []
        for line in makefile_lines[target + 1:]:
            if not line.startswith("\t"):
                break
            recipe.append(line)
        self.assertEqual(recipe, [
            '\t@echo "== [gX CI] cellular decorative glass =="',
            "\tpython3 -m unittest discover -s scripts -p "
            "test_decorative_glass_check.py",
            "\tDISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py "
            "--name decorative_glass -- python3 "
            "scripts/decorative_glass_check.py",
        ])

    def test_gate_source_manifest_matches_contract(self):
        source = (
            check.audit.ROOT / "scripts" /
            "decorative_glass_check.py").read_text(encoding="utf-8")
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = [
            ("no_scene_clean", "scenario_env",
             "    environment = audit.scene_env({}, clean=True)",
             "    environment = audit.scene_env({}, clean=False)"),
            ("no_local_strip", "scenario_env",
             "    strip_scenario_hooks(environment)\n", ""),
            ("no_glass_prefix", None,
             '"GX_GLASS_", "GX_HDRDUMP_", "GX_LED_", "GX_LOG_",',
             '"GX_HDRDUMP_", "GX_LED_", "GX_LOG_",'),
            ("no_texture_prefix", None,
             '"GX_SSR_", "GX_SYNTH_", "GX_TEXTURE_", "GX_TEXTWRITER_", '
             '"GX_THEME_",',
             '"GX_SSR_", "GX_SYNTH_", "GX_TEXTWRITER_", "GX_THEME_",'),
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
             "    document = copy.deepcopy(document)",
             "    document = document"),
            ("fixture_shadows", "fixture", '"ENABLE_SHADOWS": False,',
             '"ENABLE_SHADOWS": True,'),
            ("fixture_ssr", "fixture", '"ENABLE_SSR": False,',
             '"ENABLE_SSR": True,'),
            ("fixture_texture_wiring", "fixture",
             '        model["textureID"][0] = len(textures) - 1',
             '        model["textureID"][0] = -1'),
            ("fixture_purpose_wiring", "fixture",
             '        model["texturePurpose"][0] = 0',
             '        model["texturePurpose"][0] = 1'),
            ("fixture_normal_index", "fixture",
             '        model["params"]["injectedNormalMapID"] = '
             'len(textures) - 1',
             '        model["params"]["injectedNormalMapID"] = 0'),
            ("fixture_normal_clear", "fixture",
             '        model["params"]["injectedNormalMapID"] = -1',
             '        model["params"]["injectedNormalMapID"] = 0'),
            ("fixture_normal_factor", "fixture",
             '"normalMapFactor": 1.0,', '"normalMapFactor": 0.5,'),
            ("fixture_normal_scale", "fixture",
             '"normalMapScale": [6.0, 6.0],',
             '"normalMapScale": [1.0, 1.0],'),
            ("fixture_textures_clear", "fixture",
             '    document["textures"] = textures',
             '    document["textures"] = []'),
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
            ("capture_case_fixture", "capture_case",
             "    document = fixture(color_path, normal_path)",
             "    document = fixture(normal_path, color_path)"),
            ("capture_case_hooks", "capture_case",
             '"GX_AI_INPUT": "0.2 key 295 1"',
             '"GX_AI_INPUT": "0.0 key 0 1"'),
            ("capture_case_log", "capture_case",
             '    (run / f"{tag}.log").write_text(log, '
             'encoding="utf-8")\n', ""),
            ("capture_case_encoding", "capture_case",
             '(run / f"{tag}.log").write_text(log, encoding="utf-8")',
             '(run / f"{tag}.log").write_text(log)'),
            ("capture_case_return", "capture_case",
             "    return image", "    return None"),
            ("case_swap_none_color", None,
             '    ("none", None, None),\n'
             '    ("color", COLOR, None),',
             '    ("color", COLOR, None),\n'
             '    ("none", None, None),'),
            ("case_color_path", None,
             '    ("color", COLOR, None),',
             '    ("color", NORMAL, None),'),
            ("case_normal_path", None,
             '    ("normal", None, NORMAL),',
             '    ("normal", None, COLOR),'),
            ("case_both_color", None,
             '    ("both", COLOR, NORMAL),\n'
             '    ("repeat", COLOR, NORMAL),',
             '    ("both", NORMAL, NORMAL),\n'
             '    ("repeat", COLOR, NORMAL),'),
            ("case_repeat_path", None,
             '    ("repeat", COLOR, NORMAL),',
             '    ("repeat", COLOR, None),'),
            ("capture_cases_order", "capture_cases",
             "for tag, color_path, normal_path in CAPTURE_CASES:",
             "for tag, color_path, normal_path in "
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
             "                print(f\"DECORATIVE_GLASS_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)",
             "            if False:\n"
             "                print(f\"DECORATIVE_GLASS_CHECK: FAIL — "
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
            ("checks_run", "checks",
             "    cases = capture_cases(run, binary)\n",
             "    cases = {}\n"),
            ("checks_planar", "checks",
             '        "color_vs_none": compare(cases["color"], '
             'cases["none"]),',
             '        "color_vs_none": compare(cases["normal"], '
             'cases["none"]),'),
            ("checks_normal", "checks",
             '        "normal_vs_none": compare(cases["normal"], '
             'cases["none"]),',
             '        "normal_vs_none": compare(cases["color"], '
             'cases["none"]),'),
            ("checks_both_color", "checks",
             '        "both_vs_color": compare(cases["both"], '
             'cases["color"]),',
             '        "both_vs_color": compare(cases["both"], '
             'cases["normal"]),'),
            ("checks_both_normal", "checks",
             '        "both_vs_normal": compare(cases["both"], '
             'cases["normal"]),',
             '        "both_vs_normal": compare(cases["both"], '
             'cases["color"]),'),
            ("checks_repeat", "checks",
             '        "repeat": compare(cases["both"], cases["repeat"]),',
             '        "repeat": compare(cases["color"], '
             'cases["repeat"]),'),
            ("checks_repeat_self", "checks",
             '        "repeat": compare(cases["both"], cases["repeat"]),',
             '        "repeat": compare(cases["both"], cases["both"]),'),
            ("checks_threshold", "checks",
             'require_change("color_vs_none", '
             'metrics["color_vs_none"], 1000)',
             'require_change("color_vs_none", '
             'metrics["color_vs_none"], 1001)'),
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
             'f"color={metrics[\'color_vs_none\'][\'changed_2\']} px "\n'
             '          f"normal={metrics[\'normal_vs_none\'][\'changed_2\']} '
             'px "',
             'f"color={metrics[\'normal_vs_none\'][\'changed_2\']} px "\n'
             '          f"normal={metrics[\'color_vs_none\'][\'changed_2\']} '
             'px "'),
            ("checks_pass_text", "checks",
             'print("DECORATIVE_GLASS_CHECK: PASS "',
             'print("DECORATIVE_GLASS_CHECK: PASSED "'),
            ("compare_mismatch", "compare",
             "if first.shape != second.shape:",
             "if False:"),
            ("compare_changed", "compare",
             "int((delta.max(axis=2) > 2.0).sum())",
             "int((delta.max(axis=2) > 0.0).sum())"),
            ("compare_max", "compare",
             '"max": float(delta.max()),',
             '"max": 0.0,'),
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
            ("main_missing_guard", "main",
             "    if not args.binary.is_file():",
             "    if False:"),
            ("main_missing_message", "main",
             'print(f"DECORATIVE_GLASS_CHECK: missing binary '
             '{args.binary}",',
             'print(f"DECORATIVE_GLASS_CHECK: no binary {args.binary}",'),
            ("main_settings", "main",
             "        with audit.settings_preserved():",
             "        if True:"),
            ("main_error_handler", "main",
             "    except (OSError, RuntimeError) as error:",
             "    except (OSError,) as error:"),
            ("main_error_return", "main",
             '        print(f"DECORATIVE_GLASS_CHECK: FAIL — {error}", '
             'file=sys.stderr)\n        return 1',
             '        print(f"DECORATIVE_GLASS_CHECK: FAIL — {error}", '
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
