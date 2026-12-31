#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the wading-source gate: fixture, trace parsing,
#   required conditions and source wiring.

import ast
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
from unittest import mock
import unittest

import water_wade_check as check


EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_EDITOR_HOST", "GX_GFX_PRESET_LOAD",
    "GX_AI_INPUT", "GX_THEME_SAVE", "GX_LOG_FILE", "GX_LOG_CONSOLE",
    "GX_LOG_CONSOLE_LEVEL", "GX_LOG_MODULE_LEVELS", "GX_LOG_JSON",
    "GX_LOG_ERROR_REPORT", "GX_LOG_TEST_EVENT", "GX_HDRDUMP_FRAME",
    "GX_HDRDUMP_PATH", "GX_HDRDUMP_RT", "GX_DEBUG_CRASH_TEST",
    "GX_DEBUG_WATCH_TEST", "GX_CUBEMAP_HDR_PREFIX",
    "GX_CUBEMAP_HDR_CAPTURE", "GX_WATER_WADE_AUDIO",
    "GX_WATER_WADE_TEST", "GX_WATER_RIPPLE_TRACE",
    "GX_WATER_REFRACTION_TRACE", "GX_BG_TEST_EDIT", "GX_PHYSICS_TEST_EDIT",
    "GX_SKY_TEST_SAVE", "GX_SYNTH_TEST_SAVE", "GX_TEXTWRITER_TEST_EDIT",
    "GX_WAVETABLE_TEST_SAVE",
)
EXPECTED_TASK_ORDER = (
    "fps240", "fps120", "audio_on", "repeat_a", "fps60", "repeat_b",
    "audio_off", "outside", "fps30",
)
EXPECTED_RESULT_ORDER = (
    "fps30", "fps60", "fps120", "fps240", "outside", "repeat_a",
    "repeat_b", "audio_on", "audio_off",
)
EXPECTED_TASKS = (
    ("fps240", 240, -2.0, 2.0, ()),
    ("fps120", 120, -2.0, 2.0, ()),
    ("audio_on", 60, -2.0, 2.0, (("audio", True),)),
    ("repeat_a", 60, -2.0, 2.0, ()),
    ("fps60", 60, -2.0, 2.0, ()),
    ("repeat_b", 60, -2.0, 2.0, ()),
    ("audio_off", 60, -2.0, 2.0, (("audio", False),)),
    ("outside", 30, 5.0, 7.0, ()),
    ("fps30", 30, -2.0, 2.0, ()),
)
EXPECTED_GATE_SOURCE_DIGEST = (
    "53431bee16b60af083f48aa3d8967f6798eaf1151b1957f61ae1afe0c354d6a3")
TRACE_LOG = (
    "\x1b[32mWATER_WADE_TRACE: time=4.000 x=5.500 steps=5 left=2 "
    "right=3 rejected=0 audio=5 phase=0.244 spawned=0\x1b[0m\n")
PASS_LINE = (
    "WATER_WADE_CHECK: PASS steps=5 left=2 right=3 "
    "fps=30/60/120/240 outside=1 accepted/1 rejected "
    "audio=5/0 repeat exact\n")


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


def trace(**overrides):
    value = {
        "time": 4.0,
        "x": 5.5,
        "steps": 5,
        "left": 2,
        "right": 3,
        "rejected": 0,
        "audio": 0,
        "phase": 0.244,
        "spawned": 0,
    }
    value.update(overrides)
    return value


def valid_results():
    results = {f"fps{fps}": trace() for fps in check.FPS_CASES}
    results["outside"] = trace(
        steps=1, left=1, right=0, rejected=1, audio=0)
    results["repeat_a"] = trace()
    results["repeat_b"] = trace()
    results["audio_on"] = trace(audio=5)
    results["audio_off"] = trace(audio=0)
    return results


class FakePool:
    def __init__(self, events, results=None, fail_key=None, close_error=None,
                 inspect_report=True):
        self.events = events
        self.results = valid_results() if results is None else results
        self.fail_key = fail_key
        self.close_error = close_error
        self.inspect_report = inspect_report
        self.submissions = []
        self.submitted = {}
        self.closed = []
        self.result_keys = []
        self.report_exists_at_close = []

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
        if key == self.fail_key:
            value = RuntimeError("injected wade failure")
        else:
            value = self.results[key]
        if isinstance(value, BaseException):
            raise value
        return copy.deepcopy(value)

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.inspect_report and self.submissions:
            run = self.submissions[0][2][0]
            self.report_exists_at_close.append(
                (Path(run) / "report.json").exists())
        if self.close_error is not None:
            raise self.close_error


class FixtureTests(unittest.TestCase):
    def test_fixture_sets_flat_bounded_water(self):
        document = check.fixture()
        water = document["water"]
        self.assertEqual(water["poolHalfSize"], 6.0)
        self.assertEqual(water["waveCount"], 0)
        self.assertEqual(water["automaticRipples"], False)
        self.assertEqual(document["state"]["ENABLE_WATER"], True)
        self.assertEqual(document["state"]["ENABLE_SSR"], False)


class TraceTests(unittest.TestCase):
    def test_parse_trace(self):
        log = ("x\nWATER_WADE_TRACE: time=0.983 x=1.933 steps=5 left=2 "
               "right=3 rejected=0 audio=5 phase=0.244 spawned=0\n")
        trace = check.parse_trace(log)
        self.assertEqual(trace["steps"], 5)
        self.assertEqual(trace["left"], 2)
        self.assertEqual(trace["right"], 3)
        self.assertEqual(trace["rejected"], 0)
        self.assertEqual(trace["audio"], 5)
        self.assertAlmostEqual(trace["x"], 1.933)

    def test_missing_trace_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.parse_trace("no trace")

    def test_require(self):
        check.require(True, "ok")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            check.require(False, "failed")


class SourceWiringTests(unittest.TestCase):
    def test_source_wiring(self):
        check.source_checks()

    def test_source_checks_rejects_missing_wiring(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "src" / "renderer").mkdir(parents=True)
            (root / "src" / "renderer" / "water.h").write_text("")
            (root / "src" / "renderer" / "water.c").write_text("")
            with mock.patch.object(check.audit, "ROOT", root):
                with self.assertRaisesRegex(
                        RuntimeError, "wading-source wiring missing"):
                    check.source_checks()


class WaterWadeParallelTests(unittest.TestCase):
    def run_checks(self, fake):
        events = fake.events
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "out"
            stdout = io.StringIO()
            stderr = io.StringIO()
            error = None
            report = None
            report_count = 0
            source_mock = mock.Mock(
                side_effect=lambda: events.append(("source",)))
            try:
                with mock.patch.object(
                        check, "ScenarioPool", return_value=fake):
                    with mock.patch.object(
                            check, "source_checks", source_mock):
                        with contextlib.redirect_stdout(stdout):
                            with contextlib.redirect_stderr(stderr):
                                check.checks(out, Path("/fake/gX_build"))
            except BaseException as caught:
                error = caught
            if out.exists():
                for run in sorted(path for path in out.iterdir()
                                  if path.is_dir()):
                    report_path = run / "report.json"
                    if report_path.exists():
                        report_count += 1
                        report = json.loads(report_path.read_text())
            return {
                "error": error,
                "stdout": stdout.getvalue(),
                "stderr": stderr.getvalue(),
                "report": report,
                "report_count": report_count,
                "events": events,
                "source_checks": source_mock,
            }

    def test_parallel_constants_and_task_manifest(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.FPS_CASES, (30, 60, 120, 240))
        self.assertEqual(check.TASKS, EXPECTED_TASKS)
        self.assertEqual(
            tuple(task[0] for task in check.TASKS), EXPECTED_TASK_ORDER)
        self.assertEqual(len(set(EXPECTED_TASK_ORDER)), 9)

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
        ambient["GX_T_HDRDUMP"] = "1"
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
        self.assertEqual(raw["GX_SCRIPT_STATE"], "/ambient/state.json")
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            environment = check.scenario_env({
                "GX_GFX_PRESET_LOAD": "/scenario/preset.json",
                "GX_WATER_WADE_TEST": "1",
                "GX_FIXED_DT": "0.016",
                "GX_SCRIPT_STATE": None,
            })
            self.assertEqual(dict(os.environ), before)
        overrides = {
            "GX_GFX_PRESET_LOAD", "GX_WATER_WADE_TEST", "GX_FIXED_DT",
            "GX_SCRIPT_STATE",
        }
        for key in (*AMBIENT_PREFIX_HOOKS, *check.SCENARIO_HOOK_KEYS,
                    "GX_PASS_DUMP", "GX_T_HDRDUMP"):
            if key in overrides:
                continue
            self.assertNotIn(key, environment, key)
        self.assertEqual(environment["GX_GFX_PRESET_LOAD"],
                         "/scenario/preset.json")
        self.assertEqual(environment["GX_WATER_WADE_TEST"], "1")
        self.assertEqual(environment["GX_FIXED_DT"], "0.016")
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

    def test_run_case_builds_isolated_env_and_log(self):
        ambient = {
            "GX_WATER_WADE_AUDIO": "1",
            "GX_WATER_RIPPLE_TRACE": "1",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_FIXED_DT": "0.5",
            "GX_GFX_PRESET_LOAD": "/ambient/preset.json",
            "GX_SCRIPT_STATE": "/ambient/state.json",
        }
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            binary = Path("/fake/gX_build")
            fixture_doc = {"water": {"poolHalfSize": 6.0}}
            with mock.patch.dict(os.environ, ambient, clear=False):
                before = dict(os.environ)
                with mock.patch.object(
                        check, "fixture", return_value=fixture_doc):
                    with mock.patch.object(
                            check.audit, "run_scene",
                            return_value=mock.Mock(
                                returncode=0, stdout=TRACE_LOG)) as scene:
                        result = check.run_case(
                            run, "audio_on", 60, -2.0, 2.0, binary,
                            z=1.5, duration=2.0, audio=True)
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(result, trace(audio=5))
            self.assertEqual(
                json.loads((run / "audio_on.json").read_text()),
                fixture_doc)
            self.assertEqual(
                (run / "audio_on.log").read_text(),
                "WATER_WADE_TRACE: time=4.000 x=5.500 steps=5 left=2 "
                "right=3 rejected=0 audio=5 phase=0.244 spawned=0\n")
            self.assertEqual(scene.call_count, 1)
            args, kwargs = scene.call_args
            self.assertEqual(args[0], "--gfx")
            environment = args[1]
            self.assertIsInstance(
                environment, check.audit.SceneEnvironment)
            self.assertEqual(
                environment["GX_GFX_PRESET_LOAD"],
                str(run / "audio_on.json"))
            self.assertEqual(
                environment["GX_FIXED_DT"], str(1.0 / 60))
            self.assertEqual(environment["GX_WATER_WADE_TEST"], "1")
            self.assertEqual(environment["GX_WATER_WADE_TRACE"], "1")
            self.assertEqual(environment["GX_WATER_WADE_START"], "-2.0")
            self.assertEqual(environment["GX_WATER_WADE_END"], "2.0")
            self.assertEqual(environment["GX_WATER_WADE_Z"], "1.5")
            self.assertEqual(
                environment["GX_WATER_WADE_DURATION"], "2.0")
            self.assertEqual(environment["GX_WATER_WADE_AUDIO"], "1")
            self.assertEqual(environment["GX_SCRIPT_STATE"], "0")
            for key in ("GX_WATER_RIPPLE_TRACE", "GX_LOG_FILE"):
                self.assertNotIn(key, environment)
            self.assertEqual(kwargs, {
                "binary": binary,
                "width": 1024,
                "height": 768,
                "frames": 62,
                "timeout": 120,
                "check": True,
                "extra_args": ("--gfx-editor",),
            })
            with mock.patch.dict(os.environ, ambient, clear=False):
                before = dict(os.environ)
                with mock.patch.object(
                        check, "fixture", return_value=fixture_doc):
                    with mock.patch.object(
                            check.audit, "run_scene",
                            return_value=mock.Mock(
                                returncode=0, stdout=TRACE_LOG)) as scene:
                        check.run_case(run, "audio_off", 30, 5.0, 7.0,
                                       binary, audio=False)
                self.assertEqual(dict(os.environ), before)
            _, kwargs = scene.call_args
            environment = scene.call_args.args[1]
            self.assertNotIn("GX_WATER_WADE_AUDIO", environment)
            self.assertEqual(kwargs["frames"], 32)

    def test_run_case_propagates_scene_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            with mock.patch.object(
                    check, "fixture", return_value={"water": {}}):
                with mock.patch.object(
                        check.audit, "run_scene",
                        side_effect=OSError("scene failed")):
                    with self.assertRaisesRegex(OSError, "scene failed"):
                        check.run_case(
                            run, "fps30", 30, -2.0, 2.0,
                            Path("/fake/gX_build"))

    def test_checks_success_submits_balanced_and_resolves_in_order(self):
        events = []
        fake = FakePool(events)
        outcome = self.run_checks(fake)
        self.assertIsNone(outcome["error"])
        self.assertEqual(outcome["stdout"], PASS_LINE)
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(outcome["report_count"], 1)
        outcome["source_checks"].assert_called_once_with()
        self.assertEqual(outcome["events"][0], ("source",))
        self.assertEqual(outcome["report"], {
            "fps": {str(fps): trace() for fps in check.FPS_CASES},
            "outside": trace(
                steps=1, left=1, right=0, rejected=1, audio=0),
            "audio_on": trace(audio=5),
            "audio_off": trace(audio=0),
            "repeat_exact": True,
        })
        self.assertEqual(
            [submission[0] for submission in fake.submissions],
            list(EXPECTED_TASK_ORDER))
        options_by_tag = {
            tag: dict(options)
            for tag, _, _, _, options in EXPECTED_TASKS
        }
        run_paths = set()
        for submission, (tag, fps, start, end, options) in zip(
                fake.submissions, EXPECTED_TASKS):
            key, function, args, kwargs = submission
            self.assertEqual(key, tag)
            self.assertIs(function, check.run_case)
            self.assertEqual(kwargs, options_by_tag[tag])
            self.assertEqual(len(args), 6)
            run, arg_tag, arg_fps, arg_start, arg_end, arg_binary = args
            run_paths.add(run)
            self.assertTrue(run.name.startswith("run_"))
            self.assertEqual(arg_tag, tag)
            self.assertEqual(arg_fps, fps)
            self.assertEqual(arg_start, start)
            self.assertEqual(arg_end, end)
            self.assertEqual(arg_binary, Path("/fake/gX_build"))
        self.assertEqual(len(run_paths), 1)
        self.assertEqual(fake.result_keys, list(EXPECTED_RESULT_ORDER))
        submit_indices = [
            index for index, event in enumerate(events)
            if event[0] == "submit"]
        result_indices = [
            index for index, event in enumerate(events)
            if event[0] == "result"]
        close_index = events.index(("close", False))
        self.assertLess(max(submit_indices), min(result_indices))
        self.assertLess(max(result_indices), close_index)
        self.assertEqual(fake.closed, [False])
        self.assertEqual(fake.report_exists_at_close, [False])

    def test_task_failure_cancels_pool_and_skips_report(self):
        events = []
        fake = FakePool(events, fail_key="fps60")
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], RuntimeError)
        self.assertEqual(str(outcome["error"]), "injected wade failure")
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["report_count"], 0)
        self.assertEqual(fake.closed, [True])
        self.assertEqual(fake.result_keys, ["fps30", "fps60"])
        self.assertEqual(outcome["events"][-1], ("close", True))

    def test_validation_rejects_bad_traces(self):
        def all_fps(**overrides):
            return {
                f"fps{fps}": trace(**overrides)
                for fps in check.FPS_CASES
            }

        cases = []
        results = valid_results()
        results["fps30"] = trace(steps=3)
        cases.append(("base-steps", results,
                      "inside path produced too few steps"))
        results = valid_results()
        results["fps60"] = trace(steps=6)
        cases.append(("cadence", results, "cadence changed at 60 fps"))
        results = valid_results()
        results["fps60"] = trace(left=3, right=2)
        cases.append(("alternation", results,
                      "foot alternation changed at 60 fps"))
        results = valid_results()
        results["fps60"] = trace(rejected=1)
        cases.append(("rejected", results,
                      "inside path stepped outside the pool at 60 fps"))
        results = valid_results()
        results.update(all_fps(left=4, right=0))
        cases.append(("feet", results, "feet did not alternate"))
        results = valid_results()
        results["outside"] = trace(
            steps=1, left=1, right=0, rejected=0)
        cases.append(("outside-rejected", results,
                      "outside path did not reject a footstep"))
        results = valid_results()
        results["outside"] = trace(
            steps=0, left=1, right=0, rejected=1)
        cases.append(("outside-steps", results,
                      "outside path rejected every in-pool step"))
        results = valid_results()
        results["repeat_b"] = trace(x=5.6)
        cases.append(("repeat", results,
                      "wading trace is not deterministic"))
        results = valid_results()
        results["audio_on"] = trace(audio=4)
        cases.append(("audio-mismatch", results,
                      "audio hook missed an accepted step"))
        results = valid_results()
        results["audio_on"] = trace(steps=0, audio=0)
        cases.append(("audio-positive", results,
                      "audio hook missed an accepted step"))
        results = valid_results()
        results["audio_off"] = trace(audio=1)
        cases.append(("audio-fired", results,
                      "audio hook fired while disabled"))
        for name, results, message in cases:
            with self.subTest(name=name):
                events = []
                fake = FakePool(events, results=results)
                outcome = self.run_checks(fake)
                self.assertIsInstance(outcome["error"], RuntimeError)
                self.assertIn(message, str(outcome["error"]))
                self.assertEqual(outcome["stdout"], "")
                self.assertEqual(outcome["report_count"], 0)
                self.assertEqual(fake.closed, [True])
                self.assertEqual(
                    fake.result_keys, list(EXPECTED_RESULT_ORDER))

    def test_checks_cleanup_errors_and_primary_preservation(self):
        for name, configure, expected_error, expected_stderr, cancel in (
            ("success-close", {"close_error": OSError("close failed")},
             "close failed", "", False),
            ("success-empty-close", {"close_error": OSError()},
             "OSError", "", False),
            ("task-close", {"fail_key": "fps60",
                             "close_error": OSError("close failed")},
             "injected wade failure",
             "WATER_WADE_CHECK: FAIL — close failed", True),
            ("validation-empty-close", {"results": {
                **valid_results(),
                "fps30": trace(steps=3),
            }, "close_error": OSError()},
             "inside path produced too few steps",
             "WATER_WADE_CHECK: FAIL — OSError", True),
            ("interrupt-result", {"results": {
                **valid_results(),
                "fps60": KeyboardInterrupt("interrupted"),
            }},
             "interrupted", "", True),
        ):
            with self.subTest(name=name):
                events = []
                fake = FakePool(events, **configure)
                outcome = self.run_checks(fake)
                self.assertIsInstance(outcome["error"], BaseException)
                self.assertIn(expected_error, str(outcome["error"]))
                self.assertEqual(outcome["stdout"], "")
                self.assertEqual(outcome["report_count"], 0)
                if expected_stderr:
                    self.assertIn(expected_stderr, outcome["stderr"])
                else:
                    self.assertEqual(outcome["stderr"], "")
                self.assertEqual(fake.closed, [cancel])

    def test_checks_interrupt_during_close_propagates(self):
        events = []
        fake = FakePool(
            events, close_error=KeyboardInterrupt("interrupted"))
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], KeyboardInterrupt)
        self.assertEqual(str(outcome["error"]), "interrupted")
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["report_count"], 0)
        self.assertEqual(fake.closed, [False])

    def test_gate_source_manifest_matches_contract(self):
        source = (check.audit.ROOT / "scripts" /
                  "water_wade_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("run_frames", "run_case", "frames=fps + 2",
             "frames=fps + 3"),
            ("run_timeout", "run_case", "timeout=120", "timeout=121"),
            ("run_width", "run_case", "width=1024", "width=1023"),
            ("run_editor_arg", "run_case", '"--gfx-editor"',
             '"--gfx-editor", "--other"'),
            ("run_audio", "run_case",
             'environment["GX_WATER_WADE_AUDIO"] = "1"',
             'environment["GX_WATER_WADE_AUDIO"] = "0"'),
            ("script_state", "scenario_env",
             'environment["GX_SCRIPT_STATE"] = "0"',
             'environment["GX_SCRIPT_STATE"] = "1"'),
            ("water_prefix", None, '"GX_WATER_", "GX_WAVETABLE_",',
             '"GX_WAVETABLE_",'),
            ("task_order", None,
             '    ("fps240", 240, -2.0, 2.0, ()),\n'
             '    ("fps120", 120, -2.0, 2.0, ()),',
             '    ("fps120", 120, -2.0, 2.0, ()),\n'
             '    ("fps240", 240, -2.0, 2.0, ()),'),
            ("task_audio", None,
             '    ("audio_on", 60, -2.0, 2.0, (("audio", True),)),',
             '    ("audio_on", 60, -2.0, 2.0, (("audio", False),)),'),
            ("validation_threshold", "checks",
             'require(base["steps"] >= 4,',
             'require(base["steps"] >= 5,'),
            ("close_cancel", "checks",
             "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("main_guard", None,
             'if __name__ == "__main__":\n    sys.exit(main())',
             'if False:\n    sys.exit(main())'),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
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
