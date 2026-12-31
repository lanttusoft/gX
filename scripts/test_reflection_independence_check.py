#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the reflection-independence gate: variants,
#   local capture parity, parallel orchestration, isolation and cleanup.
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

import reflection_independence_check as check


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
EXPECTED_CASE_ORDER = ("neither", "ssr", "planar", "both", "ssr_repeat")
EXPECTED_CASES = (
    ("neither", False, False),
    ("ssr", True, False),
    ("planar", False, True),
    ("both", True, True),
    ("ssr_repeat", True, False),
)
EXPECTED_GATE_SOURCE_DIGEST = (
    "4991cd23b1c966f234faad5cc514f4034035b7227ad514686ec1be2dcfd729ef")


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
    base = np.zeros((10, 10, 3), dtype=np.float32)
    ssr = base.copy()
    ssr[0:5, 0:5, 0] = 3.0
    planar = base.copy()
    planar[:, :, 0] = 6.0
    both = planar.copy()
    both[0:5, 0:5, 1] = 4.0
    return {
        "neither": (base.copy(), False),
        "ssr": (ssr, False),
        "planar": (planar, True),
        "both": (both, True),
        "ssr_repeat": (ssr.copy(), False),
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


class ReflectionVariantTests(unittest.TestCase):
    def setUp(self):
        self.source = json.loads(
            check.PRESET.read_text(encoding="utf-8"))

    def test_ssr_only_has_no_planar_or_environment(self):
        document = check.variant(self.source, True, False)
        self.assertIs(document["state"]["ENABLE_SSR"], True)
        self.assertIs(document["state"]["ENABLE_PLANAR_REFLECTIONS"], False)
        self.assertIs(document["state"]["ENABLE_SSR_AUXVIEW"], False)
        self.assertIs(document["state"]["ENABLE_REFLECTIONS"], False)
        self.assertIs(document["state"]["ENABLE_TAA"], False)
        for model in document["models"]:
            params = model["params"]
            self.assertIs(params["enableReflections"], False)
            if "planarReflection" in params:
                self.assertIs(params["planarReflection"], False)
            metal = float(params.get("metalness", 0.0)) > 0.5
            self.assertIs(params["receiveSSR"], metal)

    def test_planar_only_keeps_planar_and_clears_ssr(self):
        document = check.variant(self.source, False, True)
        self.assertIs(document["state"]["ENABLE_SSR"], False)
        self.assertIs(document["state"]["ENABLE_PLANAR_REFLECTIONS"], True)
        self.assertTrue(any(
            model["params"].get("planarReflection") is True
            for model in document["models"]))
        for model in document["models"]:
            params = model["params"]
            self.assertIs(params["receiveSSR"], False)
            self.assertIs(params["enableReflections"], False)

    def test_both_preserves_both_independent_effects(self):
        document = check.variant(self.source, True, True)
        self.assertIs(document["state"]["ENABLE_SSR"], True)
        self.assertIs(document["state"]["ENABLE_PLANAR_REFLECTIONS"], True)
        self.assertTrue(any(model["params"].get("receiveSSR")
                            for model in document["models"]))
        self.assertTrue(any(model["params"].get("planarReflection")
                            for model in document["models"]))

    def test_variant_deep_copy_preserves_source_and_disables_aux(self):
        snapshot = json.dumps(self.source, sort_keys=True)
        for ssr, planar in ((False, False), (True, False),
                            (False, True), (True, True)):
            with self.subTest(ssr=ssr, planar=planar):
                document = check.variant(self.source, ssr, planar)
                self.assertEqual(
                    json.dumps(self.source, sort_keys=True), snapshot)
                self.assertIsNot(document, self.source)
                self.assertIsNot(
                    document["state"], self.source["state"])
                for index, model in enumerate(document["models"]):
                    original = self.source["models"][index]["params"]
                    params = model["params"]
                    self.assertIsNot(params, original)
                    self.assertIs(
                        params["receiveSSR"],
                        bool(ssr) and float(
                            original.get("metalness", 0.0)) > 0.5)
                    if "planarReflection" in original:
                        self.assertIs(
                            params["planarReflection"],
                            bool(planar) and bool(
                                original.get("planarReflection", False)))
                    self.assertIs(params["enableReflections"], False)

    def test_planar_capture_detection(self):
        self.assertTrue(check.has_planar_capture(
            "render: ORACLEDUMP f=42 path=/tmp/mirror.png"))
        self.assertFalse(check.has_planar_capture(
            "render: SSR only, no mirror capture"))


class ReflectionMetricTests(unittest.TestCase):
    def test_compare_and_thresholds(self):
        first = np.zeros((32, 32, 3), dtype=np.float32)
        second = first.copy()
        second[4:12, 4:12] = 20.0
        metrics = check.compare(second, first)
        reverse = check.compare(first, second)
        self.assertEqual(metrics["max"], 20.0)
        self.assertEqual(reverse["max"], 20.0)
        self.assertEqual(metrics["mean"], reverse["mean"])
        self.assertEqual(metrics["changed_2"], reverse["changed_2"])
        self.assertGreaterEqual(metrics["mean"], 0.2)
        self.assertGreaterEqual(metrics["fraction"], 0.01)
        self.assertEqual(metrics["changed_2"], 64)
        self.assertIsInstance(metrics["changed_2"], int)
        check.require_change("ssr", metrics, 0.2, 0.01)
        check.require_change(
            "boundary", {"mean": 2.0, "fraction": 0.05},
            2.0, 0.05)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change("ssr", metrics, 2.0, 0.5)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change(
                "mean", {"mean": 1.99, "fraction": 0.05}, 2.0, 0.05)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change(
                "frac", {"mean": 2.0, "fraction": 0.049}, 2.0, 0.05)

    def test_exact_repeat_and_shape_guard(self):
        image = np.zeros((32, 32, 3), dtype=np.float32)
        check.require_exact("repeat", check.compare(image, image.copy()))
        changed = image.copy()
        changed[0, 0, 0] = 3.0
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("repeat", check.compare(changed, image))
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact(
                "max-only", {"max": 1.0, "mean": 0.0,
                             "changed_2": 0, "fraction": 0.0})
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact(
                "changed-only", {"max": 0.0, "mean": 0.0,
                                 "changed_2": 1, "fraction": 0.0})
        with self.assertRaisesRegex(RuntimeError, "size mismatch"):
            check.compare(np.zeros((8, 8, 3), dtype=np.float32),
                          np.zeros((9, 8, 3), dtype=np.float32))

    def test_gl_error_regex_catches_driver_failure(self):
        self.assertTrue(check.GL_ERROR.search(
            "GL_DEBUG [HIGH] src=0x824C id=7 GL_INVALID_OPERATION"))
        self.assertTrue(check.GL_ERROR.search("renderer: 0x502"))
        self.assertFalse(check.GL_ERROR.search("clean reflection log"))

    def test_public_preset_exists(self):
        self.assertTrue(check.PRESET.is_file())


class ReflectionScenarioTests(unittest.TestCase):
    def test_constants_makefile_and_source_contract(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        self.assertEqual(
            tuple(check.CAPTURE_CASES), EXPECTED_CASES)
        self.assertEqual(check.WIDTH, 1024)
        self.assertEqual(check.HEIGHT, 768)
        self.assertEqual(check.FRAME, 30)
        source = (
            check.audit.ROOT / "scripts" /
            "reflection_independence_check.py").read_text(
                encoding="utf-8")
        self.assertIn("from concurrent.futures import ThreadPoolExecutor",
                      source)
        self.assertIn("scenario_env({", source)
        makefile_lines = (
            check.audit.ROOT / "Makefile").read_text(
                encoding="utf-8").splitlines()
        target = makefile_lines.index("reflection-independence-check: all")
        recipe = []
        for line in makefile_lines[target + 1:]:
            if not line.startswith("\t"):
                break
            recipe.append(line)
        self.assertEqual(recipe, [
            '\t@echo "== [gX CI] reflection independence =="',
            "\tpython3 -m unittest discover -s scripts -p "
            "test_reflection_independence_check.py",
            "\tDISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py "
            "--name reflection_independence -- python3 "
            "scripts/reflection_independence_check.py",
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
            "GX_GFX_PRESET_LOAD": "/preset.json",
            "GX_DOCK_TRACE": "1",
            "GX_AI_INPUT": "0.2 key 295 1",
            "GX_NO_SETTINGS_SAVE": "1",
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


class ReflectionCaptureTests(unittest.TestCase):
    def test_capture_exact_env_args_log_crop_gl_and_errors(self):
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
            document = {"state": {"ENABLE_SSR": True}, "models": []}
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
            log = (
                "\x1b[32mREFLECTION — LOG\x1b[0m ORACLEDUMP f=7 "
                "path=/tmp/mirror.png\n")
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
                            image, flag = check.capture(
                                run, "planar", document, binary)
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(image.dtype, np.float32)
            self.assertEqual(image.shape, (5, 6, 3))
            self.assertTrue(np.array_equal(image, expected[1:6, 2:8]))
            self.assertIs(flag, True)
            directory = run / "planar"
            self.assertEqual(
                json.loads((run / "planar.json").read_text(
                    encoding="utf-8")),
                document)
            self.assertEqual(
                (run / "planar.json").read_text(encoding="utf-8"),
                json.dumps(document))
            self.assertEqual(
                (directory / "renderer.log").read_text(encoding="utf-8"),
                "REFLECTION — LOG ORACLEDUMP f=7 "
                "path=/tmp/mirror.png\n")
            scene.assert_called_once()
            args, kwargs = scene.call_args
            self.assertEqual(args[0], "--gfx")
            environment = args[1]
            self.assertIsInstance(
                environment, check.audit.SceneEnvironment)
            expected_env = {
                "GX_FIXED_DT": "0.0166666667",
                "GX_GFX_PRESET_LOAD": str(run / "planar.json"),
                "GX_DOCK_TRACE": "1",
                "GX_AI_INPUT": "0.2 key 295 1",
                "GX_NO_SETTINGS_SAVE": "1",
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
                "binary": binary,
                "width": check.WIDTH,
                "height": check.HEIGHT,
                "frames": check.FRAME + 1,
                "shot_frame": check.FRAME,
                "screenshot_dir": directory,
                "timeout": 180,
                "check": True,
                "extra_args": ("--gfx-editor",),
            })
            newest.assert_called_once_with(directory)
            viewport.assert_called_once_with(
                "REFLECTION — LOG ORACLEDUMP f=7 "
                "path=/tmp/mirror.png\n", 10, 8)
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="clean reflection log\n", returncode=0)):
                with mock.patch.object(
                        check.audit, "newest_shot",
                        return_value=shot):
                    with mock.patch.object(
                            check.audit, "dock_viewport",
                            return_value=(2, 1, 6, 5)):
                        _, no_planar = check.capture(
                            run, "ssr", document, binary)
            self.assertIs(no_planar, False)
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="GL_DEBUG [HIGH] GL_INVALID_OPERATION\n",
                        returncode=0)):
                with mock.patch.object(
                        check.audit, "newest_shot") as no_shot:
                    with self.assertRaisesRegex(
                            RuntimeError,
                            "broken: 1 GL error line"):
                        check.capture(
                            run, "broken", document, binary)
                    no_shot.assert_not_called()
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        stdout="clean log\n", returncode=0)):
                with mock.patch.object(
                        check.audit, "newest_shot",
                        return_value=None):
                    with self.assertRaisesRegex(
                            RuntimeError, "missing: no screenshot"):
                        check.capture(
                            run, "missing", document, binary)
            with self.assertRaises(FileExistsError):
                check.capture(run, "planar", document, binary)

    def test_run_case_variant_and_capture_cases_exact_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            binary = run / "gX_build"
            source = {"state": {}, "models": []}
            results = {tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                captures = check.capture_cases(run, source, binary)
            self.assertEqual(captures, results)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                list(EXPECTED_CASE_ORDER))
            for index, (key, function, args, kwargs) in enumerate(
                    pool.submissions):
                tag, ssr, planar = EXPECTED_CASES[index]
                self.assertEqual(key, tag)
                self.assertIs(function, check.run_case)
                self.assertEqual(args, (
                    run, tag, source, ssr, planar, binary))
                self.assertEqual(kwargs, {})
            self.assertEqual(pool.result_keys, list(EXPECTED_CASE_ORDER))
            expected_events = [
                ("submit", tag) for tag in EXPECTED_CASE_ORDER]
            expected_events += [
                ("result", tag) for tag in EXPECTED_CASE_ORDER]
            expected_events.append(("close", False))
            self.assertEqual(events, expected_events)
            self.assertEqual(pool.closed, [False])
            variant = {"state": {"ENABLE_SSR": True}}
            with mock.patch.object(
                    check, "variant", return_value=variant) as make:
                with mock.patch.object(
                        check, "capture",
                        return_value=("image", True)) as capture:
                    result = check.run_case(
                        run, "ssr", source, True, False, binary)
                    self.assertEqual(result, ("image", True))
                    make.assert_called_once_with(source, True, False)
                    capture.assert_called_once_with(
                        run, "ssr", variant, binary)

    def test_capture_cases_failure_cleanup_precedence_interrupts(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            binary = run / "gX_build"
            source = {"state": {}, "models": []}
            results = {tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["neither"] = RuntimeError("neither failed")
            events = []
            pool = FakePool(events, results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(RuntimeError, "neither failed"):
                    check.capture_cases(run, source, binary)
            self.assertEqual(pool.result_keys, ["neither"])
            self.assertEqual(pool.closed, [True])
            results = {tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            events = []
            pool = FakePool(events, results, submit_error="both")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected submit failure"):
                    check.capture_cases(run, source, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                ["neither", "ssr", "planar"])
            self.assertEqual(
                pool.result_keys, ["neither", "ssr", "planar"])
            self.assertEqual(pool.closed, [True])
            results["neither"] = RuntimeError("earlier failure")
            events = []
            pool = FakePool(events, results, submit_error="both")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "earlier failure"):
                    check.capture_cases(run, source, binary)
            self.assertEqual(pool.result_keys, ["neither"])
            self.assertEqual(pool.closed, [True])

            class InterruptPool(FakePool):
                def submit(self, key, function, *args, **kwargs):
                    if key == "both":
                        raise KeyboardInterrupt("submit interrupt")
                    return super().submit(key, function, *args, **kwargs)

            results = {tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            events = []
            pool = InterruptPool(events, results=results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "submit interrupt"):
                    check.capture_cases(run, source, binary)
            self.assertEqual(pool.result_keys, [])
            self.assertEqual(pool.closed, [True])
            events = []
            pool = FakePool(
                events, results,
                close_error=OSError("close failed"))
            stderr = io.StringIO()
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaisesRegex(
                            RuntimeError, "close failed"):
                        check.capture_cases(run, source, binary)
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(pool.closed, [False])
            results = {tag: f"result:{tag}" for tag in EXPECTED_CASE_ORDER}
            results["neither"] = RuntimeError("primary failed")
            events = []
            pool = FakePool(
                events, results, close_error=OSError("close failed"))
            stderr = io.StringIO()
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaisesRegex(
                            RuntimeError, "primary failed"):
                        check.capture_cases(run, source, binary)
            self.assertEqual(
                stderr.getvalue(),
                "REFLECTION_INDEPENDENCE_CHECK: FAIL — close failed\n")
            self.assertEqual(pool.closed, [True])
            events = []
            pool = FakePool(
                events, results, close_error=OSError())
            stderr = io.StringIO()
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaisesRegex(
                            RuntimeError, "primary failed"):
                        check.capture_cases(run, source, binary)
            self.assertEqual(
                stderr.getvalue(),
                "REFLECTION_INDEPENDENCE_CHECK: FAIL — OSError\n")
            for label, expected_cancel in (("success", False),
                                           ("failure", True)):
                with self.subTest(label="interrupt-" + label):
                    results = {
                        tag: f"result:{tag}" for tag
                        in EXPECTED_CASE_ORDER}
                    if expected_cancel:
                        results["neither"] = RuntimeError("primary failed")
                    events = []
                    pool = FakePool(
                        events, results,
                        close_error=KeyboardInterrupt(
                            "cleanup interrupt"))
                    with mock.patch.object(
                            check, "ScenarioPool", return_value=pool):
                        with self.assertRaisesRegex(
                                KeyboardInterrupt, "cleanup interrupt"):
                            check.capture_cases(run, source, binary)
                    self.assertEqual(pool.closed, [expected_cancel])


class ReflectionChecksTests(unittest.TestCase):
    def invoke_checks(self, *, cases=None, capture_error=None,
                      compare_side_effect=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        out = base / "out"
        binary = base / "gX_build"
        calls = []
        case_map = metric_cases() if cases is None else cases

        def fake_capture_cases(run, source, binary_arg):
            calls.append((run, source, binary_arg))
            if capture_error is not None:
                raise capture_error
            return case_map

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
            calls=calls, runs=runs)

    def test_checks_success_metrics_report_and_output(self):
        result = self.invoke_checks()
        self.assertIsNone(result.error)
        self.assertIsNone(result.result)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.calls), 1)
        run, source, binary = result.calls[0]
        self.assertEqual(binary, result.binary)
        self.assertEqual(run.parent, result.out)
        self.assertEqual(source, json.loads(
            check.PRESET.read_text(encoding="utf-8")))
        self.assertEqual(result.runs, [run])
        cases = metric_cases()
        metrics = {
            "planar_vs_neither": check.compare(
                cases["planar"][0], cases["neither"][0]),
            "ssr_vs_neither": check.compare(
                cases["ssr"][0], cases["neither"][0]),
            "both_vs_planar": check.compare(
                cases["both"][0], cases["planar"][0]),
            "both_vs_ssr": check.compare(
                cases["both"][0], cases["ssr"][0]),
            "repeat": check.compare(
                cases["ssr_repeat"][0], cases["ssr"][0]),
        }
        self.assertEqual(metrics["planar_vs_neither"]["changed_2"], 100)
        self.assertEqual(metrics["ssr_vs_neither"]["changed_2"], 25)
        self.assertEqual(metrics["both_vs_planar"]["changed_2"], 25)
        self.assertEqual(metrics["both_vs_ssr"]["changed_2"], 100)
        self.assertEqual(len({
            metrics[label]["mean"] for label in (
                "planar_vs_neither", "ssr_vs_neither",
                "both_vs_planar", "both_vs_ssr")}), 4)
        self.assertEqual(metrics["repeat"], {
            "max": 0.0, "mean": 0.0, "changed_2": 0, "fraction": 0.0})
        self.assertEqual(
            (run / "report.json").read_text(encoding="utf-8"),
            json.dumps(metrics, indent=2) + "\n")
        self.assertEqual(
            result.stdout,
            "REFLECTION_INDEPENDENCE_CHECK: PASS planar=2.00 "
            "ssr=0.25 ssr-add=0.33 planar-add=2.08 repeat exact\n")

    def test_checks_validation_failures(self):
        flag_cases = (
            ("ssr-flag", lambda m: m.__setitem__(
                "ssr", (m["ssr"][0], True)),
             "SSR-only/neither unexpectedly created a planar capture"),
            ("neither-flag", lambda m: m.__setitem__(
                "neither", (m["neither"][0], True)),
             "SSR-only/neither unexpectedly created a planar capture"),
            ("planar-flag", lambda m: m.__setitem__(
                "planar", (m["planar"][0], False)),
             "planar-only/both did not create a planar capture"),
            ("both-flag", lambda m: m.__setitem__(
                "both", (m["both"][0], False)),
             "planar-only/both did not create a planar capture"),
        )
        for label, mutate, prefix in flag_cases:
            with self.subTest(case=label):
                cases = metric_cases()
                mutate(cases)
                result = self.invoke_checks(cases=cases)
                self.assertIsInstance(result.error, RuntimeError)
                self.assertTrue(str(result.error).startswith(prefix))
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "")
                run = result.calls[0][0]
                self.assertTrue((run / "report.json").is_file())
        base_metrics = {
            "max": 10.0, "mean": 2.0, "changed_2": 100,
            "fraction": 1.0,
        }
        for index, label in enumerate((
                "planar_vs_neither", "ssr_vs_neither",
                "both_vs_planar", "both_vs_ssr")):
            with self.subTest(case=label):
                values = [
                    dict(base_metrics) for _ in range(5)]
                values[4] = {
                    "max": 0.0, "mean": 0.0, "changed_2": 0,
                    "fraction": 0.0}
                threshold = 2.0 if label in (
                    "planar_vs_neither", "both_vs_ssr") else 0.2
                fraction = 0.05 if label in (
                    "planar_vs_neither", "both_vs_ssr") else 0.01
                values[index] = {
                    "max": 1.0, "mean": threshold - 0.01,
                    "changed_2": 10, "fraction": fraction - 0.005}
                result = self.invoke_checks(
                    compare_side_effect=values)
                self.assertIsInstance(result.error, RuntimeError)
                expected = (
                    f"{label}: reflection effect too small: "
                    f"{values[index]}; evidence retained at "
                    f"{result.calls[0][0]}")
                self.assertEqual(str(result.error), expected)
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "")
                self.assertEqual(
                    json.loads((result.calls[0][0] /
                                "report.json").read_text(
                                    encoding="utf-8")),
                    dict(zip((
                        "planar_vs_neither", "ssr_vs_neither",
                        "both_vs_planar", "both_vs_ssr", "repeat"),
                        values)))
        values = [dict(base_metrics) for _ in range(5)]
        values[4] = {
            "max": 3.0, "mean": 0.1, "changed_2": 2,
            "fraction": 0.02}
        result = self.invoke_checks(compare_side_effect=values)
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(
            str(result.error),
            f"repeat: repeat is not exact: {values[4]}; "
            f"evidence retained at {result.calls[0][0]}")
        self.assertEqual(
            json.loads((result.calls[0][0] / "report.json").read_text(
                encoding="utf-8")),
            dict(zip((
                "planar_vs_neither", "ssr_vs_neither",
                "both_vs_planar", "both_vs_ssr", "repeat"), values)))
        boundary = [
            {"max": 2.0, "mean": 2.0, "changed_2": 5,
             "fraction": 0.05},
            {"max": 2.0, "mean": 0.2, "changed_2": 1,
             "fraction": 0.01},
            {"max": 2.0, "mean": 0.2, "changed_2": 1,
             "fraction": 0.01},
            {"max": 2.0, "mean": 2.0, "changed_2": 5,
             "fraction": 0.05},
            {"max": 0.0, "mean": 0.0, "changed_2": 0,
             "fraction": 0.0},
        ]
        result = self.invoke_checks(compare_side_effect=boundary)
        self.assertIsNone(result.error)
        self.assertIn("repeat exact", result.stdout)

    def test_checks_capture_and_preset_errors_propagate(self):
        result = self.invoke_checks(
            capture_error=RuntimeError("capture failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "capture failed")
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.calls), 1)
        run = result.calls[0][0]
        self.assertFalse((run / "report.json").exists())
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "out"
            with mock.patch.object(
                    check, "capture_cases") as capture:
                with mock.patch.object(
                        Path, "read_text",
                        side_effect=OSError("preset read failed")):
                    with self.assertRaisesRegex(
                            OSError, "preset read failed"):
                        check.checks(
                            out, Path(temporary) / "gX_build")
                capture.assert_not_called()


class ReflectionMainTests(unittest.TestCase):
    def test_main_missing_binary_settings_order_errors_and_relative(self):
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
                                ["reflection_independence_check.py"]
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
                f"REFLECTION_INDEPENDENCE_CHECK: missing binary "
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
                        f"REFLECTION_INDEPENDENCE_CHECK: FAIL — "
                        f"{error}\n")
                    self.assertEqual(result.events[0], "settings-enter")
                    self.assertEqual(result.events[-1], "settings-exit")

    def test_gate_source_manifest_matches_contract(self):
        source = (
            check.audit.ROOT / "scripts" /
            "reflection_independence_check.py").read_text(
                encoding="utf-8")
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = [
            ("no_scene_clean", "scenario_env",
             "    environment = audit.scene_env({}, clean=True)",
             "    environment = audit.scene_env({}, clean=False)"),
            ("no_local_strip", "scenario_env",
             "    strip_scenario_hooks(environment)\n", ""),
            ("no_ssr_prefix", None, '"GX_SSR_", "GX_SYNTH_",',
             '"GX_SYNTH_",'),
            ("no_material_debug", None,
             '"GX_LOG_",\n    "GX_MATERIAL_DEBUG_", "GX_PHYSICS_",',
             '"GX_LOG_", "GX_PHYSICS_",'),
            ("no_reflection_key", None, '"GX_REFLECTION_DEBUG", ', ""),
            ("no_no_texture_key", None, '"GX_NO_TEXTURE_DDS", ', ""),
            ("no_script_state", "scenario_env",
             '    environment["GX_SCRIPT_STATE"] = "0"',
             '    environment["GX_SCRIPT_STATE"] = "1"'),
            ("no_skip_tests", "scenario_env",
             '    environment["GX_SKIP_TESTS"] = "1"', ""),
            ("capture_env", "capture",
             "    environment = scenario_env({",
             "    environment = audit.scene_env({"),
            ("capture_preset_hook", "capture",
             '"GX_GFX_PRESET_LOAD": str(preset),',
             '"GX_GFX_PRESET_LOAD": "other.json",'),
            ("capture_fixed_dt", "capture",
             '"GX_FIXED_DT": "0.0166666667"',
             '"GX_FIXED_DT": "0.0"'),
            ("capture_dock_trace", "capture",
             '"GX_DOCK_TRACE": "1"', '"GX_DOCK_TRACE": "0"'),
            ("capture_ai_input", "capture",
             '"GX_AI_INPUT": "0.2 key 295 1"',
             '"GX_AI_INPUT": "0.0 key 0 1"'),
            ("capture_no_settings", "capture",
             '"GX_NO_SETTINGS_SAVE": "1"',
             '"GX_NO_SETTINGS_SAVE": "0"'),
            ("capture_scene", "capture",
             '"--gfx", environment', '"--title", environment'),
            ("capture_frames", "capture", "frames=FRAME + 1",
             "frames=FRAME"),
            ("capture_shot_frame", "capture", "shot_frame=FRAME",
             "shot_frame=FRAME - 1"),
            ("capture_timeout", "capture", "timeout=180",
             "timeout=181"),
            ("capture_check", "capture", "check=True",
             "check=False"),
            ("capture_extra_args", "capture",
             'extra_args=("--gfx-editor",)',
             'extra_args=("--editor",)'),
            ("capture_preset_encoding", "capture",
             'preset.write_text(json.dumps(document), encoding="utf-8")',
             'preset.write_text(json.dumps(document))'),
            ("capture_log_encoding", "capture",
             'renderer.log").write_text(log, encoding="utf-8")',
             'renderer.log").write_text(log)'),
            ("capture_gl_check", "capture",
             "    if errors:", "    if False:"),
            ("capture_missing_shot", "capture",
             "    if shot is None:", "    if False:"),
            ("capture_dir_exists", "capture",
             "    directory.mkdir()", "    directory.mkdir(exist_ok=True)"),
            ("capture_crop", "capture",
             "return image[y:y + height, x:x + width], "
             "has_planar_capture(log)",
             "return image, has_planar_capture(log)"),
            ("variant_copy", "variant",
             "    document = copy.deepcopy(source)",
             "    document = source"),
            ("variant_ssr", "variant",
             '"ENABLE_SSR": bool(ssr),',
             '"ENABLE_SSR": False,'),
            ("variant_planar", "variant",
             '"ENABLE_PLANAR_REFLECTIONS": bool(planar),',
             '"ENABLE_PLANAR_REFLECTIONS": False,'),
            ("variant_aux", "variant",
             '"ENABLE_SSR_AUXVIEW": False,',
             '"ENABLE_SSR_AUXVIEW": True,'),
            ("variant_reflections", "variant",
             '"ENABLE_REFLECTIONS": False,',
             '"ENABLE_REFLECTIONS": True,'),
            ("variant_taa", "variant", '"ENABLE_TAA": False,',
             '"ENABLE_TAA": True,'),
            ("variant_planar_model", "variant",
             "params[\"planarReflection\"] = (bool(planar)\n"
             "                and bool(params.get(\"planarReflection\", False)))",
             "params[\"planarReflection\"] = bool(planar)"),
            ("variant_ssr_model", "variant",
             "params[\"receiveSSR\"] = (bool(ssr)\n"
             "            and float(params.get(\"metalness\", 0.0)) > 0.5)",
             "params[\"receiveSSR\"] = bool(ssr)"),
            ("variant_model_reflections", "variant",
             "params[\"enableReflections\"] = False",
             "params[\"enableReflections\"] = True"),
            ("planar_detection", "has_planar_capture",
             'return "ORACLEDUMP f=" in log', "return False"),
            ("case_order", None,
             '    ("neither", False, False),\n    ("ssr", True, False),',
             '    ("ssr", True, False),\n    ("neither", False, False),'),
            ("case_ssr", None, '    ("ssr", True, False),',
             '    ("ssr", False, False),'),
            ("case_planar", None, '    ("planar", False, True),',
             '    ("planar", True, False),'),
            ("case_both", None, '    ("both", True, True),',
             '    ("both", True, False),'),
            ("case_repeat", None, '    ("ssr_repeat", True, False),',
             '    ("ssr_repeat", False, False),'),
            ("run_case_variant", "run_case",
             "return capture(run, tag, variant(source, ssr, planar), binary)",
             "return capture(run, tag, source, binary)"),
            ("capture_cases_order", "capture_cases",
             "for tag, ssr, planar in CAPTURE_CASES:",
             "for tag, ssr, planar in reversed(CAPTURE_CASES):"),
            ("capture_cases_pending", "capture_cases",
             "        if pending_error is not None:\n"
             "            raise pending_error\n", ""),
            ("capture_cases_cancel", "capture_cases",
             "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("capture_cases_cleanup_truth", "capture_cases",
             "            if failed:\n"
             "                print(f\"REFLECTION_INDEPENDENCE_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)",
             "            if False:\n"
             "                print(f\"REFLECTION_INDEPENDENCE_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)"),
            ("capture_cases_cleanup_empty", "capture_cases",
             "            message = str(error) or type(error).__name__",
             "            message = str(error)"),
            ("checks_preset_encoding", "checks",
             'PRESET.read_text(encoding="utf-8")',
             "PRESET.read_text()"),
            ("checks_capture", "checks",
             "    captures = capture_cases(run, source, binary)\n",
             "    captures = {}\n"),
            ("checks_planar_flags", "checks",
             'if planar_flags["ssr"] or planar_flags["neither"]:',
             "if False:"),
            ("checks_planar_required", "checks",
             'if not planar_flags["planar"] or not planar_flags["both"]:',
             "if False:"),
            ("checks_change_planar", "checks",
             "require_change(\"planar_vs_neither\", "
             "metrics[\"planar_vs_neither\"],\n"
             "                       2.0, 0.05)",
             "require_change(\"planar_vs_neither\", "
             "metrics[\"planar_vs_neither\"],\n"
             "                       0.2, 0.01)"),
            ("checks_change_ssr", "checks",
             "require_change(\"ssr_vs_neither\", "
             "metrics[\"ssr_vs_neither\"],\n"
             "                       0.2, 0.01)",
             "require_change(\"ssr_vs_neither\", "
             "metrics[\"ssr_vs_neither\"],\n"
             "                       2.0, 0.05)"),
            ("checks_exact", "checks",
             'require_exact("repeat", metrics["repeat"])',
             "pass"),
            ("checks_report", "checks",
             '    (run / "report.json").write_text(\n'
             '        json.dumps(metrics, indent=2) + "\\n", '
             'encoding="utf-8")\n', ""),
            ("checks_failure_suffix", "checks",
             'f"; evidence retained at {run}"',
             'f"; evidence at {run}"'),
            ("checks_pass_text", "checks",
             'print("REFLECTION_INDEPENDENCE_CHECK: PASS "',
             'print("REFLECTION_INDEPENDENCE_CHECK: PASSED "'),
            ("compare_shape", "compare",
             "if first.shape != second.shape:", "if False:"),
            ("compare_changed", "compare",
             "int((delta.max(axis=2) > 2.0).sum())",
             "int((delta > 2.0).sum())"),
            ("require_change_mean", "require_change",
             'if metrics["mean"] < mean or metrics["fraction"] < fraction:',
             'if metrics["fraction"] < fraction:'),
            ("require_change_fraction", "require_change",
             'if metrics["mean"] < mean or metrics["fraction"] < fraction:',
             'if metrics["mean"] < mean:'),
            ("require_exact_max", "require_exact",
             'if metrics["max"] != 0.0 or metrics["changed_2"] != 0:',
             'if metrics["changed_2"] != 0:'),
            ("require_exact_changed", "require_exact",
             'if metrics["max"] != 0.0 or metrics["changed_2"] != 0:',
             'if metrics["max"] != 0.0:'),
            ("close_cancel_pending", "ScenarioPool.close",
             "                        future.cancel()",
             "                        pass"),
            ("close_drain", "ScenarioPool.close",
             "            except (KeyboardInterrupt, SystemExit) as error:\n"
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
