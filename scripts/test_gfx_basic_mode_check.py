#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the Basic-mode gate: lab/section visibility,
#   advanced leakage rejection, layout trace parsing, local run parity,
#   parallel orchestration, isolation and cleanup.
"""Unit tests for the GFX editor Basic-mode gate."""

import ast
from concurrent.futures import ThreadPoolExecutor as RealThreadPoolExecutor
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import gfx_basic_mode_check as check
import gfx_layout_analyzer as hierarchy


LOG = '''
GFX_UI_LAB: level=Basic name=Models min=Basic visible=1
GFX_UI_LAB: level=Basic name=Sky min=Basic visible=1
GFX_UI_LAB: level=Basic name=World min=Basic visible=1
GFX_UI_LAB: level=Basic name=FX min=Basic visible=1
GFX_UI_LAB: level=Basic name=Lights min=Basic visible=1
GFX_UI_LAB: level=Basic name=Render min=Basic visible=1
GFX_UI_LAB: level=Basic name=Water min=Advanced visible=0
GFX_UI_LAB: level=Basic name=Ray min=Expert visible=0
GFX_UI_SECTION: level=Basic name=bloom min=Basic visible=1
GFX_UI_SECTION: level=Basic name=look min=Basic visible=1
GFX_UI_SECTION: level=Basic name=ssao min=Basic visible=1
GFX_UI_SECTION: level=Basic name=quality min=Basic visible=1
GFX_UI_SECTION: level=Basic name=reflection_basic min=Basic visible=1
GFX_UI_SECTION: level=Basic name=reflection_advanced min=Advanced visible=0
GFX_UI_SECTION: level=Basic name=reflect min=Advanced visible=0
GFX_LAYOUT: window=1024x768 scene=287 inspector=360 stage=377 viewport=1024 pick=1 buttons=1 preset=1 presetW=239/280 labs=1 rows=1 footer=1 353x42
'''
LOG_175 = LOG.replace("stage=377", "stage=184").replace(
    "GFX_LAYOUT:",
    "GFX_UI_LAB: level=Basic name=Debug min=Expert visible=0\n"
    "GFX_LAYOUT:")
REFLECT_LOG = LOG + "GFX_REFLECT_BASIC_MODE: rect=(1,2,3,4)\n"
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
    "basic-100", "basic-175", "basic-reflection", "basic-default")
EXPECTED_CASES = (
    ("basic-100", "1.00", None, "basic"),
    ("basic-175", "1.75", None, "basic"),
    ("basic-reflection", "1.00", {
        "GX_GFX_REFLECT_FOCUS": "1",
        "GX_GFX_REFLECT_TRACE": "1",
    }, "basic"),
    ("basic-default", "1.00", None, None),
)
EXPECTED_GATE_SOURCE_DIGEST = (
    "7961c921023773c73abf7c0d48fe31d08ddaf400c2ee6dc14df2c7c3388aa00d")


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


class BasicSurfaceTests(unittest.TestCase):
    def test_basic_surface_passes(self):
        parsed = check.parse(LOG)
        surface = check.validate_surface(parsed)
        self.assertEqual(surface["visible_labs"],
                         sorted(check.ESSENTIAL_LABS))
        self.assertIn("bloom", surface["visible_sections"])
        layout = check.validate_layout(parsed, "basic")
        self.assertEqual(layout["stage"], 377)
        self.assertEqual(layout["windowW"], check.WIDTH)
        self.assertEqual(layout["windowH"], check.HEIGHT)

    def test_visible_advanced_lab_is_rejected(self):
        parsed = check.parse(
            LOG.replace("name=Water min=Advanced visible=0",
                        "name=Water min=Advanced visible=1"))
        with self.assertRaisesRegex(RuntimeError, "advanced/expert surface"):
            check.validate_surface(parsed)

    def test_visible_advanced_section_is_rejected(self):
        parsed = check.parse(
            LOG.replace("name=reflect min=Advanced visible=0",
                        "name=reflect min=Advanced visible=1"))
        with self.assertRaisesRegex(RuntimeError, "advanced/expert surface"):
            check.validate_surface(parsed)

    def test_missing_essential_lab_and_section_are_rejected(self):
        parsed = check.parse(
            LOG.replace("name=Lights min=Basic visible=1",
                        "name=Lights min=Basic visible=0"))
        with self.assertRaisesRegex(RuntimeError, "essential basic lab"):
            check.validate_surface(parsed)
        parsed = check.parse(
            LOG.replace("name=bloom min=Basic visible=1",
                        "name=bloom min=Basic visible=0"))
        with self.assertRaisesRegex(RuntimeError, "essential basic section"):
            check.validate_surface(parsed)

    def test_hidden_advanced_lab_visible_is_rejected(self):
        parsed = check.parse(
            LOG.replace("name=Water min=Advanced visible=0",
                        "name=Water min=Advanced visible=1"))
        with self.assertRaisesRegex(RuntimeError, "advanced/expert surface"):
            check.validate_surface(parsed)
        parsed = check.parse(
            LOG.replace("name=Water min=Advanced visible=0",
                        "name=Water min=Basic visible=1"))
        with self.assertRaisesRegex(
                RuntimeError, "advanced lab visible in Basic: Water"):
            check.validate_surface(parsed)

    def test_basic_reflection_selector_is_required(self):
        parsed = check.parse(LOG)
        with self.assertRaisesRegex(RuntimeError, "selector was not drawn"):
            check.validate_reflection(parsed, LOG)
        check.validate_reflection(check.parse(REFLECT_LOG), REFLECT_LOG)

    def test_advanced_reflection_matrix_is_rejected(self):
        parsed = check.parse(LOG)
        log = REFLECT_LOG + "GFX_REFLECT_MODE: rect=(1,2,3,4)\n"
        with self.assertRaisesRegex(RuntimeError, "matrix"):
            check.validate_reflection(check.parse(log), log)

    def test_reflection_required_section_visibility(self):
        parsed = check.parse(
            LOG.replace("name=reflection_basic min=Basic visible=1",
                        "name=reflection_basic min=Basic visible=0"))
        with self.assertRaisesRegex(RuntimeError, "not visible"):
            check.validate_reflection(parsed, REFLECT_LOG)
        parsed = check.parse(
            LOG.replace(
                "name=reflection_advanced min=Advanced visible=0",
                "name=reflection_advanced min=Advanced visible=1"))
        with self.assertRaisesRegex(RuntimeError, "Advanced reflection"):
            check.validate_reflection(parsed, REFLECT_LOG)

    def test_layout_rejects_clipping_and_tiny_stage(self):
        parsed = check.parse(LOG)
        parsed["layout"]["presetTextW"] = parsed["layout"]["presetFieldW"] + 1
        with self.assertRaisesRegex(RuntimeError, "preset path"):
            check.validate_layout(parsed, "basic")
        parsed = check.parse(LOG)
        parsed["layout"]["stage"] = 100
        with self.assertRaisesRegex(RuntimeError, "stage"):
            check.validate_layout(parsed, "basic")
        parsed = check.parse(LOG)
        parsed["layout"]["labs"] = 0
        with self.assertRaisesRegex(RuntimeError, "lab strip"):
            check.validate_layout(parsed, "basic")
        parsed = check.parse(LOG)
        parsed["layout"]["pick"] = 0
        with self.assertRaisesRegex(RuntimeError, "scene/preset row"):
            check.validate_layout(parsed, "basic")
        parsed = check.parse(LOG)
        parsed["layout"]["windowW"] = 100
        with self.assertRaisesRegex(RuntimeError, "window size"):
            check.validate_layout(parsed, "basic")

    def test_missing_trace_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "no lab visibility"):
            check.validate_surface({"labs": [], "sections": [], "layout": None})
        with self.assertRaisesRegex(RuntimeError, "no section visibility"):
            check.validate_surface({"labs": check.parse(LOG)["labs"],
                                    "sections": [], "layout": None})
        parsed = check.parse(LOG)
        parsed["layout"] = None
        with self.assertRaisesRegex(RuntimeError, "GFX_LAYOUT"):
            check.validate_layout(parsed, "basic")

    def test_parse_collects_all_traces_and_last_layout(self):
        first_layout = (
            "GFX_LAYOUT: window=1x1 scene=1 inspector=1 stage=1 viewport=1 "
            "pick=0 buttons=0 preset=0 presetW=1/1 labs=0 rows=0 footer=0 "
            "1x1\n")
        parsed = check.parse(LOG + first_layout)
        self.assertEqual(len(parsed["labs"]), 8)
        self.assertEqual(len(parsed["sections"]), 7)
        self.assertEqual(parsed["layout"]["stage"], 1)
        parsed = check.parse(LOG + first_layout + LOG)
        self.assertEqual(parsed["layout"]["stage"], 377)
        self.assertFalse(parsed["labs"][6]["visible"])
        self.assertTrue(parsed["labs"][0]["visible"])


class BasicStaticTests(unittest.TestCase):
    def test_real_source_has_basic_and_advanced_inventory(self):
        report = hierarchy.analyze_source(
            hierarchy.default_source_text(),
            hierarchy.DEFAULT_SOURCE)
        totals = hierarchy.check_report(report)
        self.assertGreaterEqual(totals["tiers"].get("BASIC", 0), 20)
        self.assertGreater(totals["tiers"].get("ADVANCED", 0), 0)
        self.assertGreater(totals["tiers"].get("EXPERT", 0), 0)


class BasicPoolTests(unittest.TestCase):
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


class BasicEnvironmentTests(unittest.TestCase):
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
        ambient["GX_UI_LEVEL"] = "expert"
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
        self.assertNotIn("GX_EDITOR_DEFAULT_SCENE", environment)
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


class BasicRunTests(unittest.TestCase):
    def test_run_exact_env_args_log_encoding_and_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            out = base / "logs"
            binary = base / "gX_build"
            ambient = {
                "DISPLAY": ":7",
                "GX_SETTINGS_PATH": "/private/settings.json",
                "GX_RUN_TESTS": "1",
                "GX_SKIP_TESTS": "0",
                "GX_RAW_OUTPUT": "1",
                "GX_GLASS_TEST_MOVE": "1",
                "GX_MATERIAL_DEBUG_MODE": "baseColorMap",
                "GX_LOG_FILE": "/ambient/log",
                "GX_UI_LEVEL": "expert",
                "GX_UI_SCALE": "2.5",
                "GX_GFX_PANEL_LABS": "0xff",
                "GX_UI_TRACE": "0",
                "GX_GFX_LAYOUT_TRACE": "0",
                "GX_GFX_REFLECT_FOCUS": "1",
                "GX_EDITOR_DEFAULT_SCENE": "1",
                "GX_PASS_DUMP": "/ambient/pass.dump",
            }
            log = "\x1b[32mBASIC — LOG\x1b[0m\n"
            with mock.patch.object(check, "OUT", out):
                with mock.patch.dict(os.environ, ambient, clear=True):
                    before = dict(os.environ)
                    with mock.patch.object(
                            check.subprocess, "run",
                            return_value=SimpleNamespace(
                                stdout=log, returncode=0)) as proc:
                        output = check.run(
                            "basic-100", "1.00", binary)
                    self.assertEqual(dict(os.environ), before)
            self.assertEqual(output, "BASIC — LOG\n")
            self.assertEqual(
                (out / "basic-100.log").read_text(encoding="utf-8"),
                "BASIC — LOG\n")
            args, kwargs = proc.call_args
            self.assertEqual(args, ([
                str(binary), "--gfx", "--gfx-editor",
                "--screenWidth", "1024", "--screenHeight", "768",
            ],))
            self.assertEqual(kwargs["cwd"], str(check.ROOT))
            self.assertTrue(kwargs["text"])
            self.assertEqual(kwargs["encoding"], "utf-8")
            self.assertIs(kwargs["stdout"], subprocess.PIPE)
            self.assertIs(kwargs["stderr"], subprocess.STDOUT)
            self.assertEqual(kwargs["timeout"], 120)
            environment = kwargs["env"]
            self.assertIsInstance(environment, check.audit.SceneEnvironment)
            expected_env = {
                "DISPLAY": ":7",
                "GX_SETTINGS_PATH": "/private/settings.json",
                "GX_AUDIT_WINDOW": "hidden",
                "GX_NO_SETTINGS_SAVE": "1",
                "GX_SKIP_TESTS": "1",
                "GX_DOCK_DISABLE": "1",
                "GX_FRAMES": "80",
                "GX_UI_SCALE": "1.00",
                "GX_GFX_PANEL_LABS": "0x3f",
                "GX_UI_TRACE": "1",
                "GX_GFX_LAYOUT_TRACE": "1",
                "GX_UI_LEVEL": "basic",
                "GX_SCRIPT_STATE": "0",
            }
            for key, value in expected_env.items():
                self.assertEqual(environment[key], value, key)
            for key in ambient:
                if key in expected_env:
                    continue
                self.assertNotIn(key, environment, key)
            with mock.patch.object(check, "OUT", out):
                with mock.patch.object(
                        check.subprocess, "run",
                        return_value=SimpleNamespace(
                            stdout="scaled log\n",
                            returncode=0)) as scaled:
                    check.run("basic-175", "1.75", binary)
            self.assertEqual(
                scaled.call_args.kwargs["env"]["GX_UI_SCALE"], "1.75")
            with mock.patch.object(check, "OUT", out):
                with mock.patch.dict(os.environ, ambient, clear=True):
                    with mock.patch.object(
                            check.subprocess, "run",
                            return_value=SimpleNamespace(
                                stdout="default log\n",
                                returncode=0)) as default:
                        check.run("basic-default", "1.00", binary,
                                  force_level=None)
            default_env = default.call_args.kwargs["env"]
            self.assertNotIn("GX_UI_LEVEL", default_env)
            self.assertNotIn("GX_EDITOR_DEFAULT_SCENE", default_env)
            with mock.patch.object(check, "OUT", out):
                with mock.patch.object(
                        check.subprocess, "run",
                        return_value=SimpleNamespace(
                            stdout="extra log\n", returncode=0)) as extra:
                    check.run(
                        "basic-reflection", "1.00", binary,
                        {"GX_GFX_REFLECT_FOCUS": "1",
                         "GX_GFX_REFLECT_TRACE": "1"},
                        force_level=None)
            extra_env = extra.call_args.kwargs["env"]
            self.assertNotIn("GX_EDITOR_DEFAULT_SCENE", extra_env)
            self.assertEqual(extra_env["GX_GFX_REFLECT_FOCUS"], "1")
            self.assertEqual(extra_env["GX_GFX_REFLECT_TRACE"], "1")
            self.assertNotIn("GX_UI_LEVEL", extra_env)
            with mock.patch.object(check, "OUT", out):
                with mock.patch.object(
                        check.subprocess, "run",
                        return_value=SimpleNamespace(
                            stdout="broken output\n",
                            returncode=2)) as failing:
                    with self.assertRaisesRegex(
                            RuntimeError,
                            "basic-100: editor exited 2: broken output"):
                        check.run("basic-100", "1.00", binary)
            self.assertEqual(
                (out / "basic-100.log").read_text(encoding="utf-8"),
                "broken output\n")
            self.assertEqual(failing.call_count, 1)
            for error_log in ("GL_INVALID_OPERATION bad\n",
                              "context 0x502 bad\n"):
                with self.subTest(error_log=error_log):
                    with mock.patch.object(check, "OUT", out):
                        with mock.patch.object(
                                check.subprocess, "run",
                                return_value=SimpleNamespace(
                                    stdout=error_log, returncode=0)):
                            with self.assertRaisesRegex(
                                    RuntimeError,
                                    "GL error in the basic editor surface"):
                                check.run("basic-175", "1.75", binary)
                    self.assertEqual(
                        (out / "basic-175.log").read_text(encoding="utf-8"),
                        error_log)
            with mock.patch.object(check, "OUT", out):
                with mock.patch.object(
                        check.subprocess, "run",
                        side_effect=subprocess.TimeoutExpired(
                            ["gX_build"], 120)):
                    with self.assertRaises(subprocess.TimeoutExpired):
                        check.run("basic-reflection", "1.00", binary)


class BasicOrchestrationTests(unittest.TestCase):
    def test_capture_cases_exact_order_and_results(self):
        binary = Path("/tmp/gX_build")
        logs = {tag: f"log:{tag}" for tag in EXPECTED_CASE_ORDER}
        events = []
        pool = FakePool(events, logs)
        with mock.patch.object(check, "ScenarioPool", return_value=pool):
            result = check.capture_cases(binary)
        self.assertEqual(
            [item[0] for item in pool.submissions],
            list(EXPECTED_CASE_ORDER))
        for index, (key, function, args, kwargs) in enumerate(
                pool.submissions):
            tag, scale, extra, force_level = check.CAPTURE_CASES[index]
            self.assertEqual(key, tag)
            self.assertIs(function, check.run)
            self.assertEqual(args, (
                tag, scale, binary, extra, force_level))
            self.assertEqual(kwargs, {})
        self.assertEqual(pool.result_keys, list(EXPECTED_CASE_ORDER))
        self.assertEqual(result, logs)
        self.assertEqual(events, [
            *(("submit", tag) for tag in EXPECTED_CASE_ORDER),
            *(("result", tag) for tag in EXPECTED_CASE_ORDER),
            ("close", False),
        ])
        self.assertEqual(pool.closed, [False])

    def test_capture_cases_failure_cleanup_precedence_interrupts(self):
        binary = Path("/tmp/gX_build")
        results = {
            tag: RuntimeError(f"{tag} failed")
            for tag in EXPECTED_CASE_ORDER}
        results["basic-175"] = "ok"
        events = []
        pool = FakePool(events, results)
        with mock.patch.object(check, "ScenarioPool", return_value=pool):
            with self.assertRaisesRegex(
                    RuntimeError, "basic-100 failed"):
                check.capture_cases(binary)
        self.assertEqual(pool.result_keys, ["basic-100"])
        self.assertEqual(pool.closed, [True])
        results = {
            tag: f"log:{tag}" for tag in EXPECTED_CASE_ORDER}
        events = []
        pool = FakePool(events, results, submit_error="basic-reflection")
        with mock.patch.object(check, "ScenarioPool", return_value=pool):
            with self.assertRaisesRegex(
                    RuntimeError, "injected submit failure"):
                check.capture_cases(binary)
        self.assertEqual(
            [item[0] for item in pool.submissions],
            ["basic-100", "basic-175"])
        self.assertEqual(pool.result_keys, ["basic-100", "basic-175"])
        self.assertEqual(pool.closed, [True])
        results = {
            tag: f"log:{tag}" for tag in EXPECTED_CASE_ORDER}
        results["basic-100"] = RuntimeError("earlier failure")
        events = []
        pool = FakePool(events, results, submit_error="basic-reflection")
        with mock.patch.object(check, "ScenarioPool", return_value=pool):
            with self.assertRaisesRegex(
                    RuntimeError, "earlier failure"):
                check.capture_cases(binary)
        self.assertEqual(pool.result_keys, ["basic-100"])
        self.assertEqual(pool.closed, [True])

        class InterruptPool(FakePool):
            def submit(self, key, function, *args, **kwargs):
                if key == "basic-reflection":
                    raise KeyboardInterrupt("submit interrupt")
                return super().submit(key, function, *args, **kwargs)

        events = []
        pool = InterruptPool(events, results=results)
        with mock.patch.object(check, "ScenarioPool", return_value=pool):
            with self.assertRaisesRegex(
                    KeyboardInterrupt, "submit interrupt"):
                check.capture_cases(binary)
        self.assertEqual(pool.result_keys, [])
        self.assertEqual(pool.closed, [True])
        results = {
            tag: f"log:{tag}" for tag in EXPECTED_CASE_ORDER}
        results["basic-reflection"] = KeyboardInterrupt("result interrupt")
        events = []
        pool = FakePool(events, results)
        with mock.patch.object(check, "ScenarioPool", return_value=pool):
            with self.assertRaisesRegex(
                    KeyboardInterrupt, "result interrupt"):
                check.capture_cases(binary)
        self.assertEqual(
            pool.result_keys,
            ["basic-100", "basic-175", "basic-reflection"])
        self.assertEqual(pool.closed, [True])
        results = {
            tag: f"log:{tag}" for tag in EXPECTED_CASE_ORDER}
        results["basic-175"] = RuntimeError("primary failed")
        events = []
        pool = FakePool(
            events, results, close_error=OSError("close failed"))
        stderr = io.StringIO()
        with mock.patch.object(check, "ScenarioPool", return_value=pool):
            with contextlib.redirect_stderr(stderr):
                with self.assertRaisesRegex(
                        RuntimeError, "primary failed"):
                    check.capture_cases(binary)
        self.assertEqual(
            stderr.getvalue(),
            "GFX_BASIC_MODE_CHECK: FAIL — close failed\n")
        self.assertEqual(pool.closed, [True])
        for label, error, message in (
                ("close", OSError("close failed"), "close failed"),
                ("empty", OSError(), "OSError")):
            with self.subTest(label=label):
                events = []
                pool = FakePool(
                    events, results={
                        tag: f"log:{tag}" for tag in EXPECTED_CASE_ORDER},
                    close_error=error)
                with mock.patch.object(
                        check, "ScenarioPool", return_value=pool):
                    with self.assertRaises(RuntimeError) as caught:
                        check.capture_cases(binary)
                self.assertEqual(str(caught.exception), message)
                self.assertEqual(pool.closed, [False])

        events = []
        pool = FakePool(events, {
            "basic-100": "log-100",
            "basic-175": RuntimeError("later launch failed"),
        })

        def consume_first(tag, log):
            events.append(("consume", tag, log))
            if tag == "basic-100":
                raise RuntimeError("earlier validation failed")

        with mock.patch.object(check, "ScenarioPool", return_value=pool):
            with self.assertRaisesRegex(
                    RuntimeError, "earlier validation failed"):
                check.capture_cases(binary, consume_first)
        self.assertEqual(pool.result_keys, ["basic-100"])
        self.assertEqual(pool.closed, [True])
        self.assertIn(("consume", "basic-100", "log-100"), events)
        events = []
        pool = FakePool(events, {"basic-100": "log-100"},
                        submit_error="basic-175")
        consumed = []

        def consume_ok(tag, log):
            consumed.append((tag, log))

        with mock.patch.object(check, "ScenarioPool", return_value=pool):
            with self.assertRaisesRegex(
                    RuntimeError, "injected submit failure"):
                check.capture_cases(binary, consume_ok)
        self.assertEqual(consumed, [("basic-100", "log-100")])
        self.assertEqual(pool.result_keys, ["basic-100"])
        self.assertEqual(pool.closed, [True])

    def basic_logs(self):
        return {
            "basic-100": LOG,
            "basic-175": LOG_175,
            "basic-reflection": REFLECT_LOG,
            "basic-default": LOG,
        }

    def invoke_checks(self, *, logs=None, capture_error=None,
                      default_error=None, static_totals=None,
                      source_error=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        out = base / "out"
        binary = base / "gX_build"
        log_map = self.basic_logs() if logs is None else logs
        events = []
        calls = []

        @contextlib.contextmanager
        def fake_settings():
            events.append("settings-enter")
            try:
                yield
            finally:
                events.append("settings-exit")

        def fake_capture(binary_arg, consume=None):
            events.append(("capture", binary_arg))
            calls.append(binary_arg)
            if capture_error is not None:
                raise capture_error
            for tag in EXPECTED_CASE_ORDER:
                if consume is not None:
                    consume(tag, log_map[tag])
            return log_map

        def fake_default_source():
            events.append("source")
            if source_error is not None:
                raise source_error
            return "source"

        def fake_analyze(source, name):
            events.append(("analyze", source, name))
            return "static"

        def fake_report(static):
            events.append(("report", static))
            totals = static_totals
            if totals is None:
                totals = {
                    "tiers": {"BASIC": 28, "ADVANCED": 4, "EXPERT": 2}}
            return totals

        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(
                check.audit, "engine_default_settings",
                side_effect=(default_error
                             if default_error is not None
                             else fake_settings)))
            stack.enter_context(mock.patch.object(
                check, "capture_cases", side_effect=fake_capture))
            stack.enter_context(mock.patch.object(
                check.hierarchy, "default_source_text",
                side_effect=fake_default_source))
            stack.enter_context(mock.patch.object(
                check.hierarchy, "analyze_source",
                side_effect=fake_analyze))
            stack.enter_context(mock.patch.object(
                check.hierarchy, "check_report",
                side_effect=fake_report))
            with contextlib.redirect_stdout(stdout):
                with contextlib.redirect_stderr(stderr):
                    try:
                        result = check.checks(out, binary)
                        error = None
                    except BaseException as exc:
                        result = None
                        error = exc
        return SimpleNamespace(
            result=result, error=error, stdout=stdout.getvalue(),
            stderr=stderr.getvalue(), out=out, binary=binary,
            calls=calls, events=events)

    def test_checks_success_report_context_and_output(self):
        result = self.invoke_checks()
        self.assertIsNone(result.error)
        self.assertIsNone(result.result)
        self.assertEqual(result.stdout,
                         "GFX_BASIC_MODE_CHECK: PASS "
                         "labs=FX,Lights,Models,Render,Sky,World; "
                         "basic-controls=28; reflection=basic; "
                         "default=Basic; layout 100% stage=377 "
                         "175% stage=184\n")
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.calls, [result.binary])
        self.assertEqual(result.events, [
            "settings-enter",
            ("capture", result.binary),
            "settings-exit",
            "source",
            ("analyze", "source", hierarchy.DEFAULT_SOURCE),
            ("report", "static"),
        ])
        report = json.loads(
            (result.out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(list(report), [
            "basic-100", "basic-175", "basic-reflection",
            "basic-default", "static"])
        self.assertEqual(report["basic-100"]["surface"]["visible_labs"],
                         sorted(check.ESSENTIAL_LABS))
        self.assertEqual(report["basic-100"]["layout"]["stage"], 377)
        self.assertEqual(report["basic-175"]["layout"]["stage"], 184)
        self.assertEqual(
            report["basic-175"]["surface"]["visible_labs"],
            sorted(check.ESSENTIAL_LABS))
        self.assertEqual(
            report["basic-175"]["surface"]["visible_labs"],
            report["basic-100"]["surface"]["visible_labs"])
        self.assertNotEqual(report["basic-175"]["surface"],
                            report["basic-100"]["surface"])
        self.assertIn("Debug",
                      report["basic-175"]["surface"]["hidden_labs"])
        self.assertEqual(report["basic-reflection"], {"selector": "basic"})
        self.assertEqual(report["basic-default"], {"level": "Basic"})
        self.assertEqual(report["static"], {
            "tiers": {"BASIC": 28, "ADVANCED": 4, "EXPERT": 2}})

    def test_checks_surface_layout_reflection_default_and_static_failures(self):
        cases = (
            ("basic-100-advanced-lab",
             lambda logs: logs.__setitem__(
                 "basic-100", logs["basic-100"].replace(
                     "name=Water min=Advanced visible=0",
                     "name=Water min=Advanced visible=1")),
             "advanced/expert surface visible in Basic"),
            ("basic-175-layout",
             lambda logs: logs.__setitem__(
                 "basic-175", logs["basic-175"].replace(
                     "stage=184", "stage=100")),
             "basic-175: stage only 100px"),
            ("reflection-selector",
             lambda logs: logs.__setitem__(
                 "basic-reflection", LOG),
             "Basic reflection selector was not drawn"),
            ("reflection-matrix",
             lambda logs: logs.__setitem__(
                 "basic-reflection", REFLECT_LOG
                 + "GFX_REFLECT_MODE: rect=(1,2,3,4)\n"),
             "Advanced reflection matrix was drawn in Basic"),
            ("reflection-surface",
             lambda logs: logs.__setitem__(
                 "basic-reflection", REFLECT_LOG.replace(
                     "name=Water min=Advanced visible=0",
                     "name=Water min=Advanced visible=1")),
             "advanced/expert surface visible in Basic"),
            ("default-level",
             lambda logs: logs.__setitem__(
                 "basic-default", logs["basic-default"].replace(
                     "level=Basic name=Models",
                     "level=Advanced name=Models", 1)),
             "out-of-box UI level is ['Advanced', 'Basic'], "
             "expected Basic"),
            ("default-surface",
             lambda logs: logs.__setitem__(
                 "basic-default", logs["basic-default"].replace(
                     "name=Water min=Advanced visible=0",
                     "name=Water min=Advanced visible=1")),
             "advanced/expert surface visible in Basic"),
        )
        for label, mutate, message in cases:
            with self.subTest(label=label):
                logs = self.basic_logs()
                mutate(logs)
                result = self.invoke_checks(logs=logs)
                self.assertIsInstance(result.error, RuntimeError)
                self.assertIn(message, str(result.error))
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "")
                self.assertFalse((result.out / "report.json").exists())
                self.assertEqual(result.events[:3], [
                    "settings-enter",
                    ("capture", result.binary),
                    "settings-exit",
                ])
        for label, totals, message in (
                ("low-basic", {"tiers": {"BASIC": 19, "ADVANCED": 4}},
                 "only 19 explicit basic controls"),
                ("no-advanced", {"tiers": {"BASIC": 28, "ADVANCED": 0}},
                 "no advanced controls in the inventory")):
            with self.subTest(label=label):
                result = self.invoke_checks(static_totals=totals)
                self.assertIsInstance(result.error, RuntimeError)
                self.assertIn(message, str(result.error))
                self.assertFalse((result.out / "report.json").exists())

    def test_checks_capture_settings_and_source_errors(self):
        result = self.invoke_checks(
            capture_error=RuntimeError("capture failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "capture failed")
        self.assertEqual(result.events, [
            "settings-enter",
            ("capture", result.binary),
            "settings-exit",
        ])
        self.assertFalse((result.out / "report.json").exists())

        @contextlib.contextmanager
        def broken_settings():
            raise OSError("settings failed")
            yield

        result = self.invoke_checks(default_error=broken_settings)
        self.assertIsInstance(result.error, OSError)
        self.assertEqual(str(result.error), "settings failed")
        self.assertEqual(result.calls, [])
        self.assertFalse((result.out / "report.json").exists())
        result = self.invoke_checks(
            source_error=OSError("source failed"))
        self.assertIsInstance(result.error, OSError)
        self.assertEqual(str(result.error), "source failed")
        self.assertEqual(result.events[:3], [
            "settings-enter",
            ("capture", result.binary),
            "settings-exit",
        ])
        self.assertFalse((result.out / "report.json").exists())


class BasicMainTests(unittest.TestCase):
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
                check.audit, "engine_default_settings",
                side_effect=fake_settings):
            with mock.patch.object(
                    check, "checks", side_effect=fake_checks):
                with mock.patch.object(
                        sys, "argv",
                        ["gfx_basic_mode_check.py"] + arguments):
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
                f"GFX_BASIC_MODE_CHECK: missing binary {missing}\n")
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
            errors = (
                OSError("io"), RuntimeError("boom"),
                subprocess.TimeoutExpired(["cmd"], 1),
            )
            for error in errors:
                with self.subTest(error=type(error).__name__):
                    result = self.run_main(
                        ["--binary", str(binary), "--out", str(out)],
                        checks_side_effect=error)
                    self.assertEqual(result.code, 1)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(
                        result.stderr,
                        f"GFX_BASIC_MODE_CHECK: FAIL — {error}\n")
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
            check.OUT, check.audit.SCRATCH / "gfx_basic_mode")
        self.assertEqual((check.WIDTH, check.HEIGHT, check.FRAME),
                         (1024, 768, 80))
        source = (
            check.audit.ROOT / "scripts" /
            "gfx_basic_mode_check.py").read_text(encoding="utf-8")
        self.assertIn("scenario_env({", source)
        self.assertIn("def capture_cases(binary, consume=None):", source)
        self.assertIn('encoding="utf-8"', source)
        makefile_lines = (
            check.audit.ROOT / "Makefile").read_text(
                encoding="utf-8").splitlines()
        target = makefile_lines.index("gfx-basic-mode-check:")
        recipe = []
        for line in makefile_lines[target + 1:]:
            if not line.startswith("\t"):
                break
            recipe.append(line)
        self.assertEqual(recipe, [
            '\t@echo "== [gX CI] GFX editor Basic mode =="',
            "\tpython3 -m unittest discover -s scripts -p "
            "test_gfx_basic_mode_check.py",
            "\tDISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py "
            "--name gfx_basic_mode -- python3 scripts/gfx_basic_mode_check.py",
        ])

    def test_gate_source_manifest_matches_contract(self):
        source = (
            check.audit.ROOT / "scripts" /
            "gfx_basic_mode_check.py").read_text(encoding="utf-8")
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
            ("no_gtao_key", None, '"GX_GTAO",', '"GX_GTAO_X",'),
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
            ("no_editor_default_pop", "scenario_env",
             '    environment.pop("GX_EDITOR_DEFAULT_SCENE", None)\n', ""),
            ("case_swap", None,
             '    ("basic-100", "1.00", None, "basic"),\n'
             '    ("basic-175", "1.75", None, "basic"),',
             '    ("basic-175", "1.75", None, "basic"),\n'
             '    ("basic-100", "1.00", None, "basic"),'),
            ("case_scale", None,
             '    ("basic-175", "1.75", None, "basic"),',
             '    ("basic-175", "1.00", None, "basic"),'),
            ("case_reflect_focus", None,
             '"GX_GFX_REFLECT_FOCUS": "1",',
             '"GX_GFX_REFLECT_FOCUS": "0",'),
            ("case_reflect_trace", None,
             '"GX_GFX_REFLECT_TRACE": "1",',
             '"GX_GFX_REFLECT_TRACE": "0",'),
            ("case_default_level", None,
             '    ("basic-default", "1.00", None, None),',
             '    ("basic-default", "1.00", None, "basic"),'),
            ("run_audit_window", "run",
             '"GX_AUDIT_WINDOW": "hidden",',
             '"GX_AUDIT_WINDOW": "visible",'),
            ("run_no_settings", "run",
             '"GX_NO_SETTINGS_SAVE": "1",',
             '"GX_NO_SETTINGS_SAVE": "0",'),
            ("run_skip_tests", "run",
             '"GX_SKIP_TESTS": "1",', '"GX_SKIP_TESTS": "0",'),
            ("run_dock_disable", "run",
             '"GX_DOCK_DISABLE": "1",', '"GX_DOCK_DISABLE": "0",'),
            ("run_frames", "run",
             '"GX_FRAMES": str(FRAME),', '"GX_FRAMES": "1",'),
            ("run_scale", "run",
             '"GX_UI_SCALE": scale,', '"GX_UI_SCALE": "1.00",'),
            ("run_panel_labs", "run",
             '"GX_GFX_PANEL_LABS": "0x3f",',
             '"GX_GFX_PANEL_LABS": "0x00",'),
            ("run_ui_trace", "run",
             '"GX_UI_TRACE": "1",', '"GX_UI_TRACE": "0",'),
            ("run_layout_trace", "run",
             '"GX_GFX_LAYOUT_TRACE": "1",',
             '"GX_GFX_LAYOUT_TRACE": "0",'),
            ("run_force_level_set", "run",
             '        environment["GX_UI_LEVEL"] = force_level',
             '        environment["GX_UI_LEVEL"] = "advanced"'),
            ("run_force_level_pop", "run",
             '        environment.pop("GX_UI_LEVEL", None)',
             "        pass"),
            ("run_extra_skip", "run",
             "    if extra:", "    if False:"),
            ("run_extra_value", "run",
             "                environment[key] = str(value)",
             '                environment[key] = "0"'),
            ("run_scene", "run",
             '[str(binary), "--gfx", "--gfx-editor",',
             '[str(binary), "--gfx",'),
            ("run_width", "run",
             '"--screenWidth", str(WIDTH),',
             '"--screenWidth", "1",'),
            ("run_height", "run",
             '"--screenHeight", str(HEIGHT)],',
             '"--screenHeight", "1"],'),
            ("run_cwd", "run",
             "cwd=str(ROOT), env=environment",
             "cwd='.', env=environment"),
            ("run_text", "run",
             "text=True, encoding=\"utf-8\",",
             "text=True,"),
            ("run_encoding", "run",
             "text=True, encoding=\"utf-8\",",
             "text=True, encoding=\"ascii\","),
            ("run_stdout", "run",
             "stdout=subprocess.PIPE, stderr=subprocess.STDOUT,",
             "stdout=None, stderr=subprocess.STDOUT,"),
            ("run_stderr", "run",
             "stdout=subprocess.PIPE, stderr=subprocess.STDOUT,",
             "stdout=subprocess.PIPE, stderr=subprocess.PIPE,"),
            ("run_timeout", "run",
             "timeout=120)", "timeout=1)"),
            ("run_strip_ansi", "run",
             'log = audit.strip_ansi(result.stdout or "")',
             'log = result.stdout or ""'),
            ("run_log_write", "run",
             '    (OUT / f"{tag}.log").write_text(log, encoding="utf-8")\n',
             ""),
            ("run_log_encoding", "run",
             '(OUT / f"{tag}.log").write_text(log, encoding="utf-8")',
             '(OUT / f"{tag}.log").write_text(log)'),
            ("run_returncode_check", "run",
             "    if result.returncode != 0:",
             "    if False:"),
            ("run_returncode_message", "run",
             'raise RuntimeError(f"{tag}: editor exited '
             '{result.returncode}: "',
             'raise RuntimeError(f"{tag}: editor failed: "'),
            ("run_gl_check_operation", "run",
             'if "GL_INVALID_OPERATION" in log or "0x502" in log:',
             'if "GL_INVALID_OPERATION_X" in log or "0x502" in log:'),
            ("run_gl_check_502", "run",
             'if "GL_INVALID_OPERATION" in log or "0x502" in log:',
             'if "GL_INVALID_OPERATION" in log:'),
            ("run_gl_message", "run",
             'GL error in the basic editor surface"',
             'GL error"'),
            ("run_return_log", "run",
             "    return log", "    return ''"),
            ("capture_cases_order", "capture_cases",
             "for tag, scale, extra, force_level in CAPTURE_CASES:",
             "for tag, scale, extra, force_level in "
             "reversed(CAPTURE_CASES):"),
            ("capture_cases_consume", "capture_cases",
             "            if consume is not None:",
             "            if False:"),
            ("capture_cases_submit_args", "capture_cases",
             "tag, run, tag, scale, binary, extra, force_level)",
             "tag, run, tag, scale, binary, extra)"),
            ("capture_cases_submit_binary", "capture_cases",
             "tag, run, tag, scale, binary, extra, force_level)",
             "tag, run, tag, scale, None, extra, force_level)"),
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
             "                print(f\"GFX_BASIC_MODE_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)",
             "            if False:\n"
             "                print(f\"GFX_BASIC_MODE_CHECK: FAIL — "
             "{message}\",\n"
             "                      file=sys.stderr)"),
            ("capture_cases_cleanup_empty", "capture_cases",
             "            message = str(error) or type(error).__name__",
             "            message = str(error)"),
            ("capture_cases_return", "capture_cases",
             "    return logs", "    return {}"),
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
            ("parse_layout_last", "parse",
             "        values = [int(value) for value in layout_rows[-1]]",
             "        values = [int(value) for value in layout_rows[0]]"),
            ("parse_lab_visible", "parse",
             '        "visible": match.group(4) == "1",',
             '        "visible": True,'),
            ("parse_section_visible", "parse",
             '    } for match in SECTION_RE.finditer(log)]',
             '        "visible": True,\n'
             '    } for match in SECTION_RE.finditer(log)]'),
            ("surface_visible_advanced", "validate_surface",
             '    visible_advanced = [\n'
             '        item for item in parsed["labs"] + parsed["sections"]\n'
             '        if item["visible"] and item["min"] != "Basic"\n'
             '    ]',
             '    visible_advanced = []'),
            ("surface_essential_lab", "validate_surface",
             "        if name not in visible_labs:",
             "        if False:"),
            ("surface_hidden_lab", "validate_surface",
             "        if name in visible_labs:",
             "        if False:"),
            ("surface_essential_section", "validate_surface",
             "        if name not in visible_sections:",
             "        if False:"),
            ("reflection_basic_visible", "validate_reflection",
             "    if not basic or not basic[-1][\"visible\"]:",
             "    if False:"),
            ("reflection_advanced_hidden", "validate_reflection",
             "    if advanced and advanced[-1][\"visible\"]:",
             "    if False:"),
            ("reflection_selector", "validate_reflection",
             '    if "GFX_REFLECT_BASIC_MODE:" not in log:',
             "    if False:"),
            ("reflection_matrix", "validate_reflection",
             '    if "GFX_REFLECT_MODE:" in log:',
             "    if False:"),
            ("layout_window", "validate_layout",
             '    if layout["windowW"] != WIDTH or '
             'layout["windowH"] != HEIGHT:',
             "    if False:"),
            ("layout_labs", "validate_layout",
             '    if layout["labs"] != 1 or layout["rows"] < 1:',
             "    if False:"),
            ("layout_pick", "validate_layout",
             '    if layout["pick"] != 1 or layout["buttons"] != 1 '
             'or layout["preset"] != 1:',
             "    if False:"),
            ("layout_stage", "validate_layout",
             '    if layout["stage"] < 150:',
             "    if False:"),
            ("layout_preset", "validate_layout",
             '    if layout["presetTextW"] > layout["presetFieldW"]:',
             "    if False:"),
            ("checks_context_enter", "checks",
             "    with audit.engine_default_settings():\n"
             "        capture_cases(binary, consume_case)",
             "    capture_cases(binary, consume_case)"),
            ("checks_capture", "checks",
             "        capture_cases(binary, consume_case)",
             "        pass"),
            ("consume_log", "checks",
             "        parsed = parse(log)",
             "        parsed = parse('')"),
            ("consume_branch_100", "checks",
             '        if tag == "basic-100":',
             '        if tag == "basic-100" and False:'),
            ("consume_branch_175", "checks",
             '        elif tag == "basic-175":',
             '        elif tag == "basic-175" and False:'),
            ("consume_branch_reflection", "checks",
             '        elif tag == "basic-reflection":',
             '        elif tag == "basic-reflection" and False:'),
            ("consume_reflection_surface", "checks",
             '        elif tag == "basic-reflection":\n'
             '            validate_surface(parsed)',
             '        elif tag == "basic-reflection":\n'
             '            pass'),
            ("consume_surface_175_reuse", "checks",
             '        elif tag == "basic-175":\n'
             '            surface = validate_surface(parsed)',
             '        elif tag == "basic-175":\n'
             '            surface = report["basic-100"]["surface"]'),
            ("consume_validate_100", "checks",
             '        if tag == "basic-100":\n'
             '            surface = validate_surface(parsed)',
             '        if tag == "basic-100":\n'
             '            surface = {}'),
            ("checks_levels", "checks",
             "    if levels != {\"Basic\"}:",
             "    if False:"),
            ("checks_basic_threshold", "checks",
             '    if totals["tiers"].get("BASIC", 0) < 20:',
             "    if False:"),
            ("checks_advanced_threshold", "checks",
             '    if totals["tiers"].get("ADVANCED", 0) <= 0:',
             "    if False:"),
            ("checks_source", "checks",
             "    source = hierarchy.default_source_text()",
             "    source = ''"),
            ("checks_analyze", "checks",
             "    static = hierarchy.analyze_source("
             "source, hierarchy.DEFAULT_SOURCE)",
             "    static = {}"),
            ("checks_report", "checks",
             "    report[\"static\"] = totals",
             "    report.pop(\"static\", None)"),
            ("checks_report_write", "checks",
             '    (out / "report.json").write_text(\n'
             '        json.dumps(report, indent=2) + "\\n", '
             'encoding="utf-8")\n', ""),
            ("checks_report_encoding", "checks",
             '(out / "report.json").write_text(\n'
             '        json.dumps(report, indent=2) + "\\n", '
             'encoding="utf-8")',
             '(out / "report.json").write_text(\n'
             '        json.dumps(report, indent=2) + "\\n")'),
            ("checks_pass_basic_controls", "checks",
             "f\"basic-controls={totals['tiers'].get('BASIC', 0)}; \"",
             "f\"basic-controls={totals['tiers'].get('ADVANCED', 0)}; \""),
            ("checks_pass_stage", "checks",
             "f\"layout 100% stage={report['basic-100']['layout']"
             "['stage']} \"",
             "f\"layout 100% stage={report['basic-175']['layout']"
             "['stage']} \""),
            ("checks_pass_text", "checks",
             'print("GFX_BASIC_MODE_CHECK: PASS "',
             'print("GFX_BASIC_MODE_CHECK: PASSED "'),
            ("main_missing_guard", "main",
             "    if not args.binary.is_file():",
             "    if False:"),
            ("main_missing_message", "main",
             'print(f"GFX_BASIC_MODE_CHECK: missing binary '
             '{args.binary}",',
             'print(f"GFX_BASIC_MODE_CHECK: no binary {args.binary}",'),
            ("main_settings", "main",
             "        with audit.engine_default_settings():",
             "        if True:"),
            ("main_error_handler", "main",
             "    except (OSError, RuntimeError, "
             "subprocess.SubprocessError) as error:",
             "    except (OSError, RuntimeError) as error:"),
            ("main_error_return", "main",
             '        print(f"GFX_BASIC_MODE_CHECK: FAIL — {error}", '
             'file=sys.stderr)\n        return 1',
             '        print(f"GFX_BASIC_MODE_CHECK: FAIL — {error}", '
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
