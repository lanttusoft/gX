#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the LED-cluster gate: predicates, fixture
#   mutations, parallel capture orchestration, ambient isolation and cleanup.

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

import led_cluster_check as check


EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_REFLECTION_DEBUG", "GX_RAW_OUTPUT",
    "GX_RUN_TESTS", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_T_LEDCLUSTER", "GX_EDITOR_HOST",
    "GX_AI_INPUT", "GX_GFX_PRESET_LOAD", "GX_GFX_PANEL_SCENE",
    "GX_TOOLS_OPEN", "GX_BG_TEST_EDIT", "GX_SKY_TEST_SAVE",
    "GX_SYNTH_TEST_SAVE", "GX_TEXTWRITER_TEST_EDIT", "GX_LOG_FILE",
    "GX_LOG_CONSOLE", "GX_HDRDUMP_FRAME", "GX_HDRDUMP_PATH",
    "GX_DEBUG_CRASH_TEST", "GX_CUBEMAP_HDR_PREFIX", "GX_CURSOR_TRACE",
    "GX_CURSOR_FAKE", "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_WATER_RIPPLE_TEST",
    "GX_LED_CLUSTER_TRACE", "GX_MATERIAL_DEBUG_MODE",
    "GX_MATERIAL_DEBUG_RESOURCE", "GX_MATERIAL_DEBUG_MATERIAL_INDEX",
    "GX_GLASS_TEST_MOVE", "GX_GTAO",
    "GX_DOCK_DISABLE", "GX_SSR_BOUNCES", "GX_SSR_HIZ_LEGACY_FEEDBACK",
    "GX_SSR_NORMAL_FALLBACK_DEG", "GX_REFLECTION_DEBUG",
    "GX_PHYSICS_FREECAM", "GX_SCRIPT_STATE", "GX_SCRIPT_DIR",
    "GX_WAVETABLE_TEST_SAVE", "GX_THEME_SAVE", "GX_RUN_TESTS",
    "GX_SKIP_TESTS",
)
EXPECTED_CASE_ORDER = ("one", "off", "color", "extent", "cookie", "repeat")
EXPECTED_CASES = (
    ("one", None, None),
    ("off", None, {"GX_T_LEDCLUSTER": "0"}),
    ("color", "color", None),
    ("extent", "extent", None),
    ("cookie", "cookie", None),
    ("repeat", None, None),
)
PASS_LINE = (
    "LED_CLUSTER_CHECK: PASS 8 lights -> 1 shade; color/extent split; "
    "cookie kept; grouping off restores 8; exact repeat\n")
EXPECTED_GATE_SOURCE_DIGEST = (
    "18108e20ab89ed1ae1ce46a6bd4ab0bf7e0dee492c49217115c4ae2178e606dd")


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


def sample_source():
    return {
        "name": "cluster sample",
        "lights": [
            {
                "pos": [float(index), 1.0, 0.0],
                "color": [255, 240, 220, 255],
                "cookieEnabled": False,
            }
            for index in range(8)
        ],
    }


def valid_capture_results():
    return {
        tag: (f"image:{tag}", {"enabled": 1}, f"log:{tag}")
        for tag in EXPECTED_CASE_ORDER
    }


def valid_main_cases():
    base = np.zeros((100, 100, 3), dtype=np.float32)
    base[:50, :, :] = 100.0
    off = base.copy()
    off[:, :, 0] += 1.0
    color = base.copy()
    color[:20, :, :] += 20.0
    extent = base.copy()
    extent[:10, :, :] += 30.0
    traces = {
        "one": {"enabled": 1, "authored": 8, "shading": 1,
                "clusters": 1, "merged": 8, "span": 8},
        "off": {"enabled": 0, "authored": 8, "shading": 8,
                "clusters": 0, "merged": 0, "span": 0},
        "color": {"enabled": 1, "authored": 8, "shading": 2,
                  "clusters": 2, "merged": 8, "span": 8},
        "extent": {"enabled": 1, "authored": 8, "shading": 2,
                   "clusters": 2, "merged": 8, "span": 8},
        "cookie": {"enabled": 1, "authored": 8, "shading": 2,
                   "clusters": 1, "merged": 7, "span": 8},
        "repeat": {"enabled": 1, "authored": 8, "shading": 1,
                   "clusters": 1, "merged": 8, "span": 8},
    }
    images = {
        "one": base, "off": off, "color": color, "extent": extent,
        "cookie": base.copy(), "repeat": base.copy(),
    }
    return {
        tag: (images[tag], traces[tag], f"log:{tag}")
        for tag in EXPECTED_CASE_ORDER
    }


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


class LedClusterHelperTests(unittest.TestCase):
    def test_mutations_preserve_source_and_expected_light_changes(self):
        source = sample_source()
        snapshot = json.dumps(source, sort_keys=True)
        color = check.mutate(source, "color")
        self.assertEqual(json.dumps(source, sort_keys=True), snapshot)
        self.assertIsNot(color, source)
        for index, light in enumerate(color["lights"]):
            expected = ([255, 120, 90, 255] if index < 4
                        else [90, 170, 255, 255])
            self.assertEqual(light["color"], expected)
            self.assertEqual(light["pos"], source["lights"][index]["pos"])
            self.assertEqual(
                light["cookieEnabled"],
                source["lights"][index]["cookieEnabled"])
        extent = check.mutate(source, "extent")
        self.assertEqual(json.dumps(source, sort_keys=True), snapshot)
        self.assertIsNot(extent, source)
        for index, light in enumerate(extent["lights"]):
            self.assertEqual(
                light["pos"][0],
                float(index) + (-3.5 if index < 4 else 3.5))
            self.assertEqual(
                light["color"], source["lights"][index]["color"])
            self.assertEqual(
                light["cookieEnabled"],
                source["lights"][index]["cookieEnabled"])
        cookie = check.mutate(source, "cookie")
        self.assertEqual(json.dumps(source, sort_keys=True), snapshot)
        self.assertIsNot(cookie, source)
        self.assertTrue(cookie["lights"][0]["cookieEnabled"])
        self.assertFalse(any(
            light["cookieEnabled"] for light in cookie["lights"][1:]))
        for index, light in enumerate(cookie["lights"][1:], start=1):
            self.assertEqual(light["pos"], source["lights"][index]["pos"])
            self.assertEqual(light["color"], source["lights"][index]["color"])
        unknown = check.mutate(source, "unknown")
        self.assertEqual(json.dumps(source, sort_keys=True), snapshot)
        self.assertIsNot(unknown, source)
        self.assertEqual(unknown, source)
        for document in (color, extent, cookie, unknown):
            self.assertIsNot(document["lights"], source["lights"])
            for index, light in enumerate(document["lights"]):
                self.assertIsNot(light, source["lights"][index])
                self.assertIsNot(light["pos"], source["lights"][index]["pos"])
                self.assertIsNot(
                    light["color"], source["lights"][index]["color"])

    def test_sane_require_trace_and_image_delta(self):
        good = np.zeros((20, 20, 3), dtype=np.float32)
        good[:10] = 100.0
        check.sane("good", good)
        for label, image in (
            ("flat", np.zeros((20, 20, 3), dtype=np.float32)),
            ("dark", np.full((20, 20, 3), 100.0, dtype=np.float32)),
            ("mean", np.zeros((10, 10, 3), dtype=np.float32)),
        ):
            if label == "mean":
                image[0, 0, :] = 400.0
                self.assertGreater(float(image.std()), 5.0)
                self.assertLess(float(image.mean()), 5.0)
            with self.assertRaises(RuntimeError) as caught:
                check.sane(label, image)
            self.assertEqual(
                str(caught.exception), f"{label}: blank/flat frame")
        trace = {
            "enabled": 1, "authored": 8, "shading": 1,
            "clusters": 1, "merged": 8, "span": 8,
        }
        check.require_trace("ok", trace, enabled=1, shading=1)
        with self.assertRaises(RuntimeError) as caught:
            check.require_trace("one", {**trace, "shading": 2}, shading=1)
        self.assertEqual(
            str(caught.exception),
            f"one: shading 2 != 1 ({ {**trace, 'shading': 2} })")
        other = good.copy()
        other[:1] += 20.0
        mean, changed = check.image_delta(good, other)
        self.assertGreater(mean, 0.0)
        self.assertAlmostEqual(changed, 0.05)


class LedClusterParallelTests(unittest.TestCase):
    def run_main(self, cases=None, capture_error=None, missing_binary=False):
        events = []
        roots = []

        def fake_capture(root, source):
            roots.append(root)
            events.append(("capture", root, source))
            if capture_error is not None:
                raise capture_error
            return cases if cases is not None else valid_main_cases()

        @contextlib.contextmanager
        def fake_settings():
            events.append("settings-enter")
            try:
                yield
            finally:
                events.append("settings-exit")

        stdout = io.StringIO()
        stderr = io.StringIO()
        binary = mock.Mock(is_file=mock.Mock(return_value=not missing_binary))
        with mock.patch.object(check.audit, "BIN", binary):
            with mock.patch.object(
                    check.audit, "settings_preserved", new=fake_settings):
                with mock.patch.object(
                        check, "capture_cases", side_effect=fake_capture):
                    with contextlib.redirect_stdout(stdout):
                        with contextlib.redirect_stderr(stderr):
                            code = check.main()
        return SimpleNamespace(
            code=code, stdout=stdout.getvalue(), stderr=stderr.getvalue(),
            events=events, roots=roots)

    def test_missing_binary_and_main_error_handlers(self):
        result = self.run_main(missing_binary=True)
        self.assertEqual(result.code, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr,
                         "LED_CLUSTER_CHECK: missing binary\n")
        self.assertEqual(result.events, [])
        for error in (RuntimeError("boom"), ValueError("bad"),
                      OSError("io")):
            with self.subTest(error=type(error).__name__):
                result = self.run_main(capture_error=error)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.stdout, "")
                self.assertEqual(
                    result.stderr,
                    f"LED_CLUSTER_CHECK: FAIL — {error}\n")
                self.assertEqual(result.events[0], "settings-enter")
                self.assertNotIn("settings-exit", result.events[:-1])
                self.assertEqual(result.events[-1], "settings-exit")
                self.assertEqual(len(result.roots), 1)
                self.assertFalse(result.roots[0].exists())

    def test_main_success_output_settings_and_temp_cleanup(self):
        result = self.run_main()
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, PASS_LINE)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.roots), 1)
        self.assertFalse(result.roots[0].exists())
        labels = [
            event if isinstance(event, str) else event[0]
            for event in result.events]
        self.assertEqual(
            labels, ["settings-enter", "capture", "settings-exit"])
        source = json.loads(check.PRESET.read_text())
        self.assertEqual(result.events[1][2], source)

    def test_main_validation_failures(self):
        cases_factories = (
            ("sane", lambda cases: cases.__setitem__(
                "one", (np.zeros((100, 100, 3), dtype=np.float32),
                        cases["one"][1], "log")),
             "one: blank/flat frame"),
            ("trace", lambda cases: cases["one"][1].__setitem__(
                "shading", 2),
             "one: shading 2 != 1"),
            ("repeat", lambda cases: cases.__setitem__(
                "repeat", (cases["one"][0].copy() + 1.0,
                           cases["repeat"][1], "log")),
             "cluster capture is not deterministic:"),
            ("off-small", lambda cases: cases.__setitem__(
                "off", (cases["one"][0].copy(),
                        cases["off"][1], "log")),
             "one-light approximation is not close:"),
            ("off-large-mean", lambda cases: cases.__setitem__(
                "off", (cases["one"][0] + 4.0,
                        cases["off"][1], "log")),
             "one-light approximation is not close:"),
            ("off-changed", lambda cases: cases.__setitem__(
                "off", (np.where(
                    np.arange(100)[:, None, None] < 11,
                    cases["one"][0] + 25.0,
                    cases["one"][0]),
                    cases["off"][1], "log")),
             "one-light approximation is not close:"),
            ("color-mean", lambda cases: cases.__setitem__(
                "color", (np.where(
                    np.arange(100)[:, None, None] < 1,
                    cases["one"][0] + 20.0,
                    cases["one"][0]),
                    cases["color"][1], "log")),
             "chromatic split did not change shading:"),
            ("color-changed", lambda cases: cases.__setitem__(
                "color", (cases["one"][0] + 1.0,
                          cases["color"][1], "log")),
             "chromatic split did not change shading:"),
            ("extent-mean", lambda cases: cases.__setitem__(
                "extent", (np.where(
                    np.arange(100)[:, None, None] < 6,
                    cases["one"][0] + 11.0,
                    cases["one"][0]),
                    cases["extent"][1], "log")),
             "extent split did not change shading:"),
            ("extent-changed", lambda cases: cases.__setitem__(
                "extent", (cases["one"][0] + 1.0,
                           cases["extent"][1], "log")),
             "extent split did not change shading:"),
        )
        for label, mutate_cases, expected in cases_factories:
            with self.subTest(label=label):
                cases = valid_main_cases()
                mutate_cases(cases)
                result = self.run_main(cases=cases)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn(expected, result.stderr)
                self.assertEqual(result.events[-1], "settings-exit")
                self.assertFalse(result.roots[0].exists())
        expected_trace = {
            "one": "shading 2 != 1",
            "off": "shading 2 != 8",
            "color": "shading 3 != 2",
            "extent": "shading 3 != 2",
            "cookie": "shading 3 != 2",
            "repeat": "shading 2 != 1",
        }
        for tag, diagnostic in expected_trace.items():
            with self.subTest(trace=tag):
                cases = valid_main_cases()
                cases[tag][1]["shading"] = (
                    3 if tag in ("color", "extent", "cookie") else 2)
                result = self.run_main(cases=cases)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn(f"{tag}: {diagnostic}", result.stderr)
                self.assertEqual(result.events[-1], "settings-exit")
                self.assertFalse(result.roots[0].exists())

    def test_validation_boundary_passes(self):
        def boundary_cases():
            cases = valid_main_cases()
            base = cases["one"][0]
            off_low = base.copy()
            off_low += 0.03
            cases["off"] = (off_low, cases["off"][1], "log")
            cases["color"] = (
                np.where(np.arange(100)[:, None, None] < 1,
                         base + 50.0, base),
                cases["color"][1], "log")
            cases["extent"] = (
                np.where(np.arange(100)[:, None, None] < 5,
                         base + 20.0, base),
                cases["extent"][1], "log")
            return cases

        result = self.run_main(cases=boundary_cases())
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, PASS_LINE)
        cases = valid_main_cases()
        off_high = cases["one"][0] + 3.0
        cases["off"] = (off_high, cases["off"][1], "log")
        result = self.run_main(cases=cases)
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, PASS_LINE)
        cases = valid_main_cases()
        cases["off"] = (
            np.where(np.arange(100)[:, None, None] < 10,
                     cases["one"][0] + 11.0, cases["one"][0]),
            cases["off"][1], "log")
        result = self.run_main(cases=cases)
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, PASS_LINE)
        sane = np.zeros((20, 20, 3), dtype=np.float32)
        sane[:10] = 10.0
        self.assertAlmostEqual(float(sane.mean()), 5.0)
        self.assertAlmostEqual(float(sane.std()), 5.0)
        check.sane("boundary", sane)
        with mock.patch.object(
                check, "image_delta",
                side_effect=[(0.01, 0.10), (0.5, 0.01), (1.0, 0.05)]):
            result = self.run_main(cases=valid_main_cases())
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, PASS_LINE)
        with mock.patch.object(
                check, "image_delta",
                side_effect=[(0.0099, 0.0), (0.5, 0.01), (1.0, 0.05)]):
            result = self.run_main(cases=valid_main_cases())
        self.assertEqual(result.code, 1)
        self.assertIn(
            "one-light approximation is not close:", result.stderr)

    def test_parallel_constants_manifest_makefile_and_cases(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        self.assertEqual(check.CAPTURE_CASES, EXPECTED_CASES)
        manifest = (
            check.audit.ROOT / "scripts" / "fixtures" /
            "check_cpu_tests.txt").read_text().splitlines()
        self.assertIn(
            "python3 -m unittest discover -s scripts -p "
            "test_led_cluster_check.py", manifest)
        makefile_lines = (
            check.audit.ROOT / "Makefile").read_text().splitlines()
        target = makefile_lines.index("led-cluster-check: all")
        recipe = []
        for line in makefile_lines[target + 1:]:
            if not line.startswith("\t"):
                break
            recipe.append(line)
        self.assertIn(
            "\tpython3 -m unittest discover -s scripts -p "
            "test_led_cluster_check.py", recipe)
        self.assertIn(
            "\tDISPLAY=$${DISPLAY:-:1} python3 scripts/led_cluster_check.py",
            recipe)
        self.assertLess(
            recipe.index(
                "\tpython3 -m unittest discover -s scripts -p "
                "test_led_cluster_check.py"),
            recipe.index(
                "\tDISPLAY=$${DISPLAY:-:1} python3 "
                "scripts/led_cluster_check.py"))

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
        self.assertNotIn("GX_LED_CLUSTER_TRACE", raw)
        self.assertNotIn("GX_DOCK_DISABLE", raw)
        self.assertNotIn("GX_SSR_BOUNCES", raw)
        self.assertNotIn("GX_REFLECTION_DEBUG", raw)
        overrides = {
            "GX_FIXED_DT": "0.0166666667",
            "GX_GFX_PRESET_LOAD": "/preset.json",
            "GX_LED_CLUSTER_TRACE": "1",
            "GX_GFX_PANEL_SCENE": "0",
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

    def test_capture_cases_exact_env_args_trace_and_pixels(self):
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
            "GX_SSR_HIZ_LEGACY_FEEDBACK": "1",
            "GX_SSR_NORMAL_FALLBACK_DEG": "60",
            "GX_REFLECTION_DEBUG": "1",
            "GX_LED_CLUSTER_TRACE": "0",
            "GX_MATERIAL_DEBUG_MODE": "baseColorMap",
            "GX_MATERIAL_DEBUG_RESOURCE": "resources/model/primitive/cube.glb",
            "GX_MATERIAL_DEBUG_MATERIAL_INDEX": "0",
        }
        source = sample_source()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            root.mkdir()
            shot = Path(temporary) / "shot.png"
            yy, xx = np.mgrid[0:12, 0:16]
            pixels = np.zeros((12, 16, 3), dtype=np.uint8)
            pixels[..., 0] = (xx * 10).astype(np.uint8)
            pixels[..., 1] = (yy * 10).astype(np.uint8)
            pixels[..., 2] = ((xx + yy) * 5).astype(np.uint8)
            Image.fromarray(pixels, "RGB").save(shot)
            expected_image = pixels.astype(np.float32)
            log = (
                "\x1b[32mLED_CLUSTER: enabled=0 authored=8 shading=8 "
                "clusters=0 merged=0 span=1\n"
                "LED_CLUSTER: enabled=1 authored=8 shading=1 "
                "clusters=1 merged=8 span=9\x1b[0m\n")
            calls = []
            with mock.patch.dict(os.environ, ambient, clear=True):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "settings_preserved",
                        side_effect=AssertionError("capture settings guard")):
                    with mock.patch.object(
                            check.audit, "run_scene",
                            side_effect=lambda *args, **kwargs: (
                                calls.append((args, kwargs)) or
                                SimpleNamespace(stdout=log))) as scene:
                        with mock.patch.object(
                                check.audit, "newest_shot",
                                return_value=shot) as newest:
                            for tag, kind, extra in EXPECTED_CASES:
                                with self.subTest(tag=tag):
                                    document = (
                                        source if kind is None
                                        else check.mutate(source, kind))
                                    image, trace, output_log = check.capture(
                                        root, tag, document, extra)
                                    self.assertEqual(image.dtype, np.float32)
                                    self.assertTrue(
                                        np.array_equal(image, expected_image))
                                    self.assertEqual(trace, {
                                        "enabled": 1, "authored": 8,
                                        "shading": 1, "clusters": 1,
                                        "merged": 8, "span": 9,
                                    })
                                    self.assertEqual(output_log, log.replace(
                                        "\x1b[32m", "").replace(
                                        "\x1b[0m", ""))
                                    self.assertEqual(
                                        json.loads(
                                            (root / f"{tag}.json").read_text()),
                                        document)
                                    self.assertTrue((root / tag).is_dir())
                                    self.assertFalse(
                                        (root / tag / "renderer.log").exists())
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(scene.call_count, len(EXPECTED_CASES))
            self.assertEqual(newest.call_count, len(EXPECTED_CASES))
            self.assertEqual(
                [call.args[0] for call in newest.call_args_list],
                [root / tag for tag, _kind, _extra in EXPECTED_CASES])
            for index, (tag, kind, extra) in enumerate(EXPECTED_CASES):
                with self.subTest(tag=tag):
                    args, kwargs = calls[index]
                    self.assertEqual(args[0], "--gfx")
                    env = args[1]
                    self.assertIsInstance(env, check.audit.SceneEnvironment)
                    expected_env = {
                        "GX_GFX_PRESET_LOAD": str(root / f"{tag}.json"),
                        "GX_FIXED_DT": "0.0166666667",
                        "GX_LED_CLUSTER_TRACE": "1",
                        "GX_GFX_PANEL_SCENE": "0",
                        "GX_GFX_PANEL_INSPECTOR": "0",
                        "GX_GFX_PANEL_LABS": "0",
                        "GX_GFX_PANEL_ASSET": "0",
                        "GX_GFX_PANEL_FOOTER": "0",
                        "GX_SCRIPT_STATE": "0",
                        "GX_SKIP_TESTS": "1",
                    }
                    if extra:
                        expected_env.update(extra)
                    for key, value in expected_env.items():
                        self.assertEqual(env[key], value)
                    for key in (
                        "GX_LOG_FILE", "GX_RUN_TESTS", "GX_RAW_OUTPUT",
                        "GX_GTAO", "GX_WATER_AMBIENT", "GX_DOCK_DISABLE",
                        "GX_SSR_BOUNCES", "GX_SSR_HIZ_LEGACY_FEEDBACK",
                        "GX_SSR_NORMAL_FALLBACK_DEG", "GX_REFLECTION_DEBUG",
                        "GX_MATERIAL_DEBUG_MODE",
                        "GX_MATERIAL_DEBUG_RESOURCE",
                        "GX_MATERIAL_DEBUG_MATERIAL_INDEX",
                    ):
                        self.assertNotIn(key, env)
                    if tag != "off":
                        self.assertNotIn("GX_T_LEDCLUSTER", env)
                    self.assertEqual(kwargs, {
                        "width": check.WIDTH,
                        "height": check.HEIGHT,
                        "fps": None,
                        "frames": check.FRAME,
                        "shot_frame": check.FRAME - 5,
                        "screenshot_dir": root / tag,
                        "timeout": 180,
                        "check": True,
                        "extra_args": ("--gfx-editor",),
                    })

    def test_capture_missing_shot_and_missing_trace_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            root.mkdir()
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(stdout="log\n")):
                with mock.patch.object(
                        check.audit, "newest_shot", return_value=None):
                    with self.assertRaisesRegex(
                            RuntimeError, "one: screenshot missing"):
                        check.capture(root, "one", {"lights": []})
            shot = Path(temporary) / "shot.png"
            Image.new("RGB", (8, 8), (10, 20, 30)).save(shot)
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(stdout="no trace here\n")):
                with mock.patch.object(
                        check.audit, "newest_shot", return_value=shot):
                    with self.assertRaisesRegex(
                            RuntimeError, "one: LED_CLUSTER trace missing"):
                        check.capture(root, "one", {"lights": []})

    def test_capture_cases_submits_exact_order_docs_and_results(self):
        source = sample_source()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            root.mkdir()
            events = []
            pool = FakePool(events)
            with mock.patch.object(
                    check, "mutate", wraps=check.mutate) as mutate:
                with mock.patch.object(
                        check, "ScenarioPool", return_value=pool):
                    results = check.capture_cases(root, source)
                self.assertEqual(
                    mutate.call_args_list,
                    [mock.call(source, "color"),
                     mock.call(source, "extent"),
                     mock.call(source, "cookie")])
        self.assertEqual(
            [submission[0] for submission in pool.submissions],
            list(EXPECTED_CASE_ORDER))
        for index, (key, function, args, kwargs) in enumerate(
                pool.submissions):
            tag, kind, extra = EXPECTED_CASES[index]
            document = source if kind is None else check.mutate(source, kind)
            self.assertEqual(key, tag)
            self.assertIs(function, check.capture)
            self.assertEqual(args, (root, tag, document, extra))
            self.assertEqual(kwargs, {})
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

    def test_capture_cases_failure_cleanup_precedence_interrupts(self):
        source = sample_source()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            root.mkdir()
            results = valid_capture_results()
            results["color"] = RuntimeError("injected color failure")
            events = []
            pool = FakePool(events, results=results)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected color failure"):
                    check.capture_cases(root, source)
            self.assertEqual(pool.result_keys, ["one", "off", "color"])
            self.assertEqual(pool.closed, [True])
            results = valid_capture_results()
            results["one"] = RuntimeError("injected one failure")
            events = []
            pool = FakePool(events, results=results, submit_error="color")
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected one failure"):
                    check.capture_cases(root, source)
            self.assertEqual(pool.result_keys, ["one"])
            self.assertEqual(pool.closed, [True])
            events = []
            pool = FakePool(events, submit_error="color")
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected submit failure"):
                    check.capture_cases(root, source)
            self.assertEqual(pool.result_keys, ["one", "off"])
            self.assertEqual(pool.closed, [True])
            results = valid_capture_results()
            results["one"] = RuntimeError("injected one failure")
            events = []
            pool = FakePool(
                events, results=results, close_error=OSError("close failed"))
            stderr = io.StringIO()
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaisesRegex(
                            RuntimeError, "injected one failure"):
                        check.capture_cases(root, source)
            self.assertEqual(
                stderr.getvalue(),
                "LED_CLUSTER_CHECK: FAIL — close failed\n")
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
                            check.capture_cases(root, source)
                    self.assertEqual(str(caught.exception), message)
                    self.assertEqual(pool.closed, [False])
            class InterruptPool(FakePool):
                def submit(self, key, function, *args, **kwargs):
                    if key == "color":
                        self.events.append(("submit-error", key))
                        raise KeyboardInterrupt("submit interrupt")
                    return super().submit(key, function, *args, **kwargs)
            events = []
            pool = InterruptPool(events, results=results)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "submit interrupt"):
                    check.capture_cases(root, source)
            self.assertEqual(pool.result_keys, [])
            self.assertEqual(pool.closed, [True])
            events = []
            pool = FakePool(
                events, close_error=KeyboardInterrupt("cleanup interrupt"))
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "cleanup interrupt"):
                    check.capture_cases(root, source)
            self.assertEqual(pool.closed, [False])
            events = []
            pool = FakePool(
                events, results=results,
                close_error=KeyboardInterrupt("cleanup interrupt"))
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "cleanup interrupt"):
                    check.capture_cases(root, source)
            self.assertEqual(pool.closed, [True])

    def test_gate_source_manifest_matches_contract(self):
        source = (check.audit.ROOT / "scripts" /
                  "led_cluster_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("no_scene_clean", "scenario_env",
             "    environment = audit.scene_env({}, clean=True)",
             "    environment = audit.scene_env({}, clean=False)"),
            ("no_local_strip", "scenario_env",
             "    strip_scenario_hooks(environment)\n", ""),
            ("no_dock_prefix", None, '"GX_DEBUG_", "GX_DOCK_",',
             '"GX_DEBUG_",'),
            ("no_led_prefix", None, '"GX_HDRDUMP_", "GX_LED_", "GX_LOG_",',
             '"GX_HDRDUMP_", "GX_LOG_",'),
            ("no_material_debug_prefix", None,
             '"GX_LOG_",\n    "GX_MATERIAL_DEBUG_", "GX_PHYSICS_",',
             '"GX_LOG_", "GX_PHYSICS_",'),
            ("no_ssr_prefix", None, '"GX_SSR_", ', ''),
            ("no_reflection_debug_key", None,
             '"GX_REFLECTION_DEBUG", ', ""),
            ("no_run_tests_key", None, '"GX_RUN_TESTS", ', ""),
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
            ("capture_preset", "capture",
             '"GX_GFX_PRESET_LOAD": str(preset)',
             '"GX_GFX_PRESET_LOAD": str(root / "other.json")'),
            ("capture_dt", "capture",
             '"GX_FIXED_DT": "0.0166666667"',
             '"GX_FIXED_DT": "0.0166666666"'),
            ("capture_trace_hook", "capture",
             '"GX_LED_CLUSTER_TRACE": "1"',
             '"GX_LED_CLUSTER_TRACE": "0"'),
            ("capture_panel_scene", "capture",
             '"GX_GFX_PANEL_SCENE": "0"',
             '"GX_GFX_PANEL_SCENE": "1"'),
            ("capture_extra", "capture",
             '    if extra:\n        environment.update(extra)\n', ""),
            ("capture_scene", "capture", '"--gfx"', '"--title"'),
            ("capture_width", "capture", "width=WIDTH", "width=WIDTH - 1"),
            ("capture_height", "capture", "height=HEIGHT",
             "height=HEIGHT - 1"),
            ("capture_fps", "capture", "fps=None", "fps=60"),
            ("capture_frames", "capture", "frames=FRAME", "frames=FRAME - 1"),
            ("capture_shot_frame", "capture", "shot_frame=FRAME - 5",
             "shot_frame=FRAME - 4"),
            ("capture_timeout", "capture", "timeout=180", "timeout=181"),
            ("capture_check", "capture", "check=True", "check=False"),
            ("capture_extra_args", "capture", '("--gfx-editor",)',
             '("--editor",)'),
            ("capture_shot_missing", "capture", "    if shot is None:",
             "    if False:"),
            ("capture_trace_missing", "capture", "    if not matches:",
             "    if False:"),
            ("capture_trace_last", "capture", "matches[-1]", "matches[0]"),
            ("case_order", None,
             '    ("one", None, None),\n'
             '    ("off", None, {"GX_T_LEDCLUSTER": "0"}),',
             '    ("off", None, {"GX_T_LEDCLUSTER": "0"}),\n'
             '    ("one", None, None),'),
            ("case_off_extra", None,
             '    ("off", None, {"GX_T_LEDCLUSTER": "0"}),',
             '    ("off", None, {"GX_T_LEDCLUSTER": "1"}),'),
            ("case_color_kind", None, '    ("color", "color", None),',
             '    ("color", None, None),'),
            ("close_drain", "ScenarioPool.close",
             "            except (KeyboardInterrupt, SystemExit) as error:\n"
             "                if interrupted is None:\n"
             "                    interrupted = error\n"
             "                cancel = True\n"
             "                continue",
             "            except (KeyboardInterrupt, SystemExit):\n"
             "                raise"),
            ("close_cancel", "capture_cases",
             "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("cleanup_empty", "capture_cases",
             "message = str(error) or type(error).__name__",
             "message = str(error)"),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
            ("parallel_jobs", None, "PARALLEL_JOBS = 4", "PARALLEL_JOBS = 1"),
            ("main_missing_guard", "main",
             "    if not audit.BIN.is_file():", "    if False:"),
            ("main_missing_text", "main",
             "LED_CLUSTER_CHECK: missing binary",
             "LED_CLUSTER_CHECK: missing bin"),
            ("main_settings", "main",
             "            with audit.settings_preserved():",
             "            if True:"),
            ("main_error_handler", "main",
             "    except (OSError, ValueError, RuntimeError) as error:",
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
