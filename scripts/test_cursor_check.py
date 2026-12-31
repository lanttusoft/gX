#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I349 — display-free controls for cursor state-machine gate launches,
#   bounded concurrency, ambient-hook isolation, validation and cleanup.

import ast
import contextlib
import hashlib
import io
import json
import os
from types import SimpleNamespace
import threading
from unittest import mock
import unittest

import cursor_check as check


EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_EDITOR_HOST", "GX_AI_INPUT",
    "GX_TOOLS_OPEN", "GX_BG_TEST_EDIT", "GX_SKY_TEST_SAVE",
    "GX_SYNTH_TEST_SAVE", "GX_TEXTWRITER_TEST_EDIT",
    "GX_GFX_PRESET_LOAD", "GX_LOG_FILE", "GX_LOG_CONSOLE",
    "GX_HDRDUMP_FRAME", "GX_HDRDUMP_PATH", "GX_DEBUG_CRASH_TEST",
    "GX_CUBEMAP_HDR_PREFIX", "GX_CURSOR_TRACE", "GX_CURSOR_FAKE",
    "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_GLASS_TEST_MOVE", "GX_GTAO",
    "GX_PHYSICS_FREECAM", "GX_SCRIPT_STATE", "GX_SCRIPT_DIR",
    "GX_WAVETABLE_TEST_SAVE", "GX_THEME_SAVE",
)
EXPECTED_TASKS = (
    ("physics-freecam", "--title", {
        "GX_TOOLS_OPEN": "physics",
        "GX_PHYSICS_FREECAM": "1",
        "GX_AI_INPUT": "2.0 key 256",
    }, 260),
    ("host-over-freecam", "--title", {
        "GX_EDITOR_HOST": "1",
        "GX_TOOLS_OPEN": "physics",
        "GX_PHYSICS_FREECAM": "1",
        "GX_AI_INPUT": "2.0 key 298",
    }, 240),
    ("host", "--gfx", {
        "GX_EDITOR_HOST": "1",
        "GX_EDITOR_WORKSPACE": "Default",
        "GX_AI_INPUT": "2.0 key 298",
    }, 220),
    ("gfx-editor", "--gfx-editor", {}, 90),
    ("title", "--title", {}, 40),
)
EXPECTED_SUBMIT_ORDER = (
    "physics-freecam", "host-over-freecam", "host", "gfx-editor", "title")
EXPECTED_RESULT_ORDER = (
    "title", "gfx-editor", "host", "physics-freecam",
    "host-over-freecam")
PASS_LINE = (
    "CURSOR_CHECK: PASS title/editor/host/freecam states, priorities "
    "and automated pointer safety\n")
EXPECTED_GATE_SOURCE_DIGEST = (
    "2460853533161dd369f66f8ea84fd6a5035a6679f9dc62fd7966bf3d1bfdc57f")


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


TITLE_LOG = (
    "CURSOR: state=UI owner=scene depth=0\n"
    "CURSOR: applied state=UI hidden=0\n")
GFX_LOG = (
    "CURSOR: state=UI owner=tool depth=1\n"
    "CURSOR: applied state=UI hidden=0\n")
HOST_LOG = (
    "CURSOR: state=UI owner=editor-host depth=0\n"
    "CURSOR: state=CAPTURED owner=scene depth=0\n"
    "CURSOR: applied state=CAPTURED hidden=0\n")
PHYSICS_LOG = (
    "CURSOR: state=CAPTURED owner=physics-freecam depth=0\n"
    "CURSOR: state=UI owner=tool depth=1\n"
    "CURSOR: applied state=UI hidden=0\n")
HOST_FREE_LOG = (
    "CURSOR: state=CAPTURED owner=physics-freecam depth=0\n"
    "CURSOR: state=UI owner=editor-host depth=0\n"
    "Tools: runtime tools closed\n"
    "CURSOR: state=UI owner=scene depth=0\n"
    "CURSOR: applied state=UI hidden=0\n")


def valid_results():
    return {
        "title": (0, TITLE_LOG),
        "gfx-editor": (0, GFX_LOG),
        "host": (0, HOST_LOG),
        "physics-freecam": (0, PHYSICS_LOG),
        "host-over-freecam": (0, HOST_FREE_LOG),
    }


class FakePool:
    def __init__(self, events, results=None, close_error=None):
        self.events = events
        self.results = valid_results() if results is None else results
        self.close_error = close_error
        self.submissions = []
        self.submitted = {}
        self.result_keys = []
        self.closed = []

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


class CursorHelperTests(unittest.TestCase):
    def test_states_and_priorities(self):
        self.assertEqual(check.states(TITLE_LOG), [("UI", "scene", 0)])
        self.assertEqual(check.last_state(GFX_LOG), ("UI", "tool"))
        self.assertTrue(check.has_state(HOST_LOG, "UI", "editor-host"))
        self.assertFalse(check.has_state(HOST_LOG, "UI", "tool"))
        with self.assertRaisesRegex(RuntimeError, "no cursor state trace"):
            check.last_state("no trace")

    def test_automation_safety_check(self):
        check.assert_automation_safe(TITLE_LOG)
        check.assert_automation_safe(HOST_FREE_LOG)
        with self.assertRaisesRegex(
                RuntimeError,
                "automated run locked the OS cursor \\(UI hidden=1\\)"):
            check.assert_automation_safe(
                TITLE_LOG + "CURSOR: applied state=UI hidden=1\n")
        with self.assertRaisesRegex(
                RuntimeError, "missing cursor applied trace"):
            check.assert_automation_safe(
                "CURSOR: state=UI owner=scene depth=0\n")


class CursorParallelTests(unittest.TestCase):
    def run_main(self, fake):
        stdout = io.StringIO()
        stderr = io.StringIO()
        error = None
        code = None
        bin_mock = mock.Mock(is_file=mock.Mock(return_value=True))
        with mock.patch.object(check.audit, "BIN", bin_mock):
            with mock.patch.object(
                    check, "ScenarioPool", return_value=fake):
                with contextlib.redirect_stdout(stdout):
                    with contextlib.redirect_stderr(stderr):
                        try:
                            code = check.main()
                        except BaseException as caught:
                            error = caught
        return {
            "code": code,
            "error": error,
            "stdout": stdout.getvalue(),
            "stderr": stderr.getvalue(),
            "events": fake.events,
        }

    def test_parallel_constants_manifest_and_cpu_entry(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.TASKS, EXPECTED_TASKS)
        self.assertEqual(
            tuple(task[0] for task in check.TASKS), EXPECTED_SUBMIT_ORDER)
        self.assertEqual(len(set(EXPECTED_SUBMIT_ORDER)), 5)
        self.assertEqual(
            check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        manifest = (
            check.audit.ROOT / "scripts" / "fixtures" /
            "check_cpu_tests.txt").read_text().splitlines()
        self.assertIn(
            "python3 -m unittest discover -s scripts -p test_cursor_check.py",
            manifest)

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
            "GX_CURSOR_TRACE": "1",
            "GX_FIXED_DT": "0.0166666667",
            "GX_EDITOR_HOST": "1",
            "GX_PHYSICS_FREECAM": "1",
            "GX_SCRIPT_STATE": None,
        }
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            environment = check.scenario_env(overrides)
            self.assertEqual(dict(os.environ), before)
        self.assertIsInstance(environment, check.audit.SceneEnvironment)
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

    def test_run_builds_isolated_env_and_strips_ansi(self):
        ambient = {
            "GX_CURSOR_TRACE": "0",
            "GX_CURSOR_FAKE": "1",
            "GX_PHYSICS_FREECAM": "0",
            "GX_EDITOR_HOST": "0",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_GLASS_TEST_MOVE": "camera",
            "GX_SCRIPT_STATE": "/ambient/state.json",
            "GX_RAW_OUTPUT": "1",
        }
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(
                        returncode=0,
                        stdout="\x1b[32mCURSOR: state=UI owner=tool "
                               "depth=1\x1b[0m\n")) as scene:
                code, log = check.run(
                    "physics-freecam", "--title", {
                        "GX_TOOLS_OPEN": "physics",
                        "GX_PHYSICS_FREECAM": "1",
                        "GX_AI_INPUT": "2.0 key 256",
                    }, frames=260)
            self.assertEqual(dict(os.environ), before)
        self.assertEqual(code, 0)
        self.assertEqual(log, "CURSOR: state=UI owner=tool depth=1\n")
        args, kwargs = scene.call_args
        self.assertEqual(args[0], "--title")
        env = args[1]
        self.assertIsInstance(env, check.audit.SceneEnvironment)
        self.assertEqual(env["GX_CURSOR_TRACE"], "1")
        self.assertEqual(env["GX_FIXED_DT"], "0.0166666667")
        self.assertEqual(env["GX_FRAMES"], "260")
        self.assertEqual(env["GX_NO_SETTINGS_SAVE"], "1")
        self.assertEqual(env["GX_TOOLS_OPEN"], "physics")
        self.assertEqual(env["GX_PHYSICS_FREECAM"], "1")
        self.assertEqual(env["GX_AI_INPUT"], "2.0 key 256")
        self.assertEqual(env["GX_SCRIPT_STATE"], "0")
        for key in ("GX_CURSOR_FAKE", "GX_EDITOR_HOST", "GX_LOG_FILE",
                    "GX_GLASS_TEST_MOVE", "GX_RAW_OUTPUT"):
            self.assertNotIn(key, env)
        self.assertEqual(kwargs, {
            "width": 1024,
            "height": 768,
            "fps": None,
            "frames": 260,
            "timeout": 180,
            "check": False,
        })

    def test_main_success_submits_balanced_and_validates_in_order(self):
        events = []
        fake = FakePool(events)
        outcome = self.run_main(fake)
        self.assertIsNone(outcome["error"])
        self.assertEqual(outcome["code"], 0)
        self.assertEqual(outcome["stdout"], PASS_LINE)
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(
            [submission[0] for submission in fake.submissions],
            list(EXPECTED_SUBMIT_ORDER))
        self.assertEqual(fake.result_keys, list(EXPECTED_RESULT_ORDER))
        submit_indices = [
            index for index, event in enumerate(events)
            if event[0] == "submit"]
        result_indices = [
            index for index, event in enumerate(events)
            if event[0] == "result"]
        self.assertLess(max(submit_indices), min(result_indices))
        self.assertEqual(events[-1], ("close", False))
        self.assertEqual(fake.closed, [False])
        tasks = {tag: (scene, extra, frames)
                 for tag, scene, extra, frames in EXPECTED_TASKS}
        for submission in fake.submissions:
            key, function, args, kwargs = submission
            self.assertIs(function, check.run)
            scene, extra, frames = tasks[key]
            self.assertEqual(args, (key, scene, extra))
            self.assertEqual(kwargs, {"frames": frames})

    def test_main_missing_binary(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        bin_mock = mock.Mock(is_file=mock.Mock(return_value=False))
        with mock.patch.object(check.audit, "BIN", bin_mock):
            with mock.patch.object(check, "ScenarioPool") as pool_class:
                with contextlib.redirect_stdout(stdout):
                    with contextlib.redirect_stderr(stderr):
                        code = check.main()
        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(
            stderr.getvalue(),
            "CURSOR_CHECK: FAIL — missing binary\n")
        pool_class.assert_not_called()

    def test_validation_failures(self):
        title_wrong = (
            "CURSOR: state=CAPTURED owner=scene depth=0\n"
            "CURSOR: applied state=CAPTURED hidden=0\n")
        host_no_claim = (
            "CURSOR: state=CAPTURED owner=scene depth=0\n"
            "CURSOR: applied state=CAPTURED hidden=0\n")
        host_wrong_close = (
            HOST_LOG + "CURSOR: state=UI owner=editor-host depth=0\n")
        free_no_claim = (
            "CURSOR: state=CAPTURED owner=other depth=0\n"
            "CURSOR: state=UI owner=tool depth=1\n"
            "CURSOR: applied state=UI hidden=0\n")
        free_wrong_exit = (
            PHYSICS_LOG + "CURSOR: state=CAPTURED owner=physics-freecam "
            "depth=0\n")
        host_free_no_host = PHYSICS_LOG
        host_free_no_free = (
            "CURSOR: state=UI owner=editor-host depth=0\n"
            "Tools: runtime tools closed\n"
            "CURSOR: state=UI owner=scene depth=0\n"
            "CURSOR: applied state=UI hidden=0\n")
        host_free_no_close = HOST_FREE_LOG.replace(
            "Tools: runtime tools closed\n", "")
        host_free_wrong_exit = (
            HOST_FREE_LOG + "CURSOR: state=CAPTURED owner=physics-freecam "
            "depth=0\n")
        cases = (
            ("title-code", "title", (1, TITLE_LOG),
             "title run failed (1)"),
            ("title-state", "title", (0, title_wrong),
             "title cursor state ('CAPTURED', 'scene')"),
            ("title-unsafe", "title", (
                0, TITLE_LOG + "CURSOR: applied state=UI hidden=1\n"),
             "automated run locked the OS cursor (UI hidden=1)"),
            ("gfx-code", "gfx-editor", (2, GFX_LOG),
             "gfx editor run failed (2)"),
            ("gfx-state", "gfx-editor", (0, TITLE_LOG),
             "gfx editor cursor state ('UI', 'scene')"),
            ("gfx-unsafe", "gfx-editor", (
                0, GFX_LOG + "CURSOR: applied state=UI hidden=1\n"),
             "automated run locked the OS cursor (UI hidden=1)"),
            ("host-code", "host", (3, HOST_LOG), "host run failed (3)"),
            ("host-claim", "host", (0, host_no_claim),
             "host never claimed the cursor"),
            ("host-close", "host", (0, host_wrong_close),
             "host close cursor state ('UI', 'editor-host')"),
            ("host-unsafe", "host", (
                0, HOST_LOG + "CURSOR: applied state=CAPTURED hidden=1\n"),
             "automated run locked the OS cursor (CAPTURED hidden=1)"),
            ("free-code", "physics-freecam", (4, PHYSICS_LOG),
             "physics freecam run failed (4)"),
            ("free-claim", "physics-freecam", (0, free_no_claim),
             "free camera never captured the cursor"),
            ("free-exit", "physics-freecam", (0, free_wrong_exit),
             "freecam exit cursor state ('CAPTURED', 'physics-freecam')"),
            ("free-unsafe", "physics-freecam", (
                0, PHYSICS_LOG + "CURSOR: applied state=UI hidden=1\n"),
             "automated run locked the OS cursor (UI hidden=1)"),
            ("host-free-code", "host-over-freecam", (5, HOST_FREE_LOG),
             "host/freecam run failed (5)"),
            ("host-free-host", "host-over-freecam", (0, host_free_no_host),
             "host did not outrank the free camera"),
            ("host-free-free", "host-over-freecam", (0, host_free_no_free),
             "free camera did not claim the cursor first"),
            ("host-free-close", "host-over-freecam", (0, host_free_no_close),
             "F9 did not close the active Physics editor"),
            ("host-free-exit", "host-over-freecam",
             (0, host_free_wrong_exit),
             "host over freecam exit state ('CAPTURED', 'physics-freecam')"),
            ("host-free-unsafe", "host-over-freecam", (
                0, HOST_FREE_LOG + "CURSOR: applied state=UI hidden=1\n"),
             "automated run locked the OS cursor (UI hidden=1)"),
        )
        for name, key, value, message in cases:
            with self.subTest(name=name):
                results = valid_results()
                results[key] = value
                events = []
                fake = FakePool(events, results=results)
                outcome = self.run_main(fake)
                self.assertIsNone(outcome["error"])
                self.assertEqual(outcome["code"], 1)
                self.assertEqual(outcome["stdout"], "")
                self.assertIn(f"CURSOR_CHECK: FAIL — {message}",
                              outcome["stderr"])
                self.assertEqual(fake.closed, [True])
                self.assertEqual(events[-1], ("close", True))

    def test_task_failure_and_cleanup_errors(self):
        for name, configure, expected_primary, expected_stderr, cancel in (
            ("task-close", {"results": {
                **valid_results(),
                "title": RuntimeError("injected cursor failure"),
            }, "close_error": OSError("close failed")},
             "injected cursor failure",
             "CURSOR_CHECK: FAIL — close failed\n"
             "CURSOR_CHECK: FAIL — injected cursor failure\n", True),
            ("validation-close", {"results": {
                **valid_results(), "title": (1, TITLE_LOG),
            }, "close_error": OSError()},
             "title run failed (1)",
             "CURSOR_CHECK: FAIL — OSError\n"
             "CURSOR_CHECK: FAIL — title run failed (1)\n", True),
        ):
            with self.subTest(name=name):
                events = []
                fake = FakePool(events, **configure)
                outcome = self.run_main(fake)
                self.assertIsNone(outcome["error"])
                self.assertEqual(outcome["code"], 1)
                self.assertEqual(outcome["stdout"], "")
                self.assertIn(expected_primary, outcome["stderr"])
                self.assertEqual(outcome["stderr"], expected_stderr)
                self.assertEqual(fake.closed, [cancel])
                self.assertEqual(events[-1], ("close", True))

    def test_success_cleanup_errors(self):
        for name, close_error, message in (
            ("close", OSError("close failed"), "close failed"),
            ("empty", OSError(), "OSError"),
        ):
            with self.subTest(name=name):
                events = []
                fake = FakePool(events, close_error=close_error)
                outcome = self.run_main(fake)
                self.assertIsNone(outcome["error"])
                self.assertEqual(outcome["code"], 1)
                self.assertEqual(outcome["stdout"], "")
                self.assertEqual(
                    outcome["stderr"],
                    f"CURSOR_CHECK: FAIL — {message}\n")
                self.assertEqual(fake.closed, [False])
                self.assertEqual(events[-1], ("close", False))

    def test_interrupts_propagate_and_cancel(self):
        events = []
        fake = FakePool(events, results={
            **valid_results(),
            "title": KeyboardInterrupt("interrupted"),
        })
        outcome = self.run_main(fake)
        self.assertIsInstance(outcome["error"], KeyboardInterrupt)
        self.assertIsNone(outcome["code"])
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(fake.closed, [True])
        self.assertEqual(events[-1], ("close", True))

        events = []
        fake = FakePool(
            events, close_error=KeyboardInterrupt("interrupted"))
        outcome = self.run_main(fake)
        self.assertIsInstance(outcome["error"], KeyboardInterrupt)
        self.assertIsNone(outcome["code"])
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(fake.closed, [False])
        self.assertEqual(events[-1], ("close", False))

    def test_gate_source_manifest_matches_contract(self):
        source = (check.audit.ROOT / "scripts" /
                  "cursor_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("run_frames", "run", '"GX_FRAMES": str(frames),',
             '"GX_FRAMES": str(frames + 1),'),
            ("run_fixed_dt", "run",
             '"GX_FIXED_DT": "0.0166666667",',
             '"GX_FIXED_DT": "0.0166666666",'),
            ("run_scene_frames", "run", "fps=None, frames=frames,",
             "fps=None, frames=frames + 1,"),
            ("run_timeout", "run", "timeout=180,", "timeout=181,"),
            ("run_check", "run", "check=False", "check=True"),
            ("script_state", "scenario_env",
             'environment["GX_SCRIPT_STATE"] = "0"',
             'environment["GX_SCRIPT_STATE"] = "1"'),
            ("cursor_prefix", None,
             '"GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", ',
             '"GX_BG_", "GX_CUBEMAP_", "GX_DEBUG_", '),
            ("task_order", None,
             '    ("physics-freecam", "--title", {\n'
             '        "GX_TOOLS_OPEN": "physics",\n'
             '        "GX_PHYSICS_FREECAM": "1",\n'
             '        "GX_AI_INPUT": "2.0 key 256",\n'
             '    }, 260),\n'
             '    ("host-over-freecam", "--title", {',
             '    ("host-over-freecam", "--title", {\n'
             '        "GX_EDITOR_HOST": "1",\n'
             '        "GX_TOOLS_OPEN": "physics",\n'
             '        "GX_PHYSICS_FREECAM": "1",\n'
             '        "GX_AI_INPUT": "2.0 key 298",\n'
             '    }, 240),\n'
             '    ("physics-freecam", "--title", {'),
            ("task_frames", None,
             '    ("gfx-editor", "--gfx-editor", {}, 90),',
             '    ("gfx-editor", "--gfx-editor", {}, 91),'),
            ("title_state", "checks",
             'if last_state(log) != ("UI", "scene"):\n'
             '            raise RuntimeError(f"title cursor state '
             '{last_state(log)}")',
             'if last_state(log) != ("UI", "scene"):\n'
             '            raise RuntimeError("wrong title")'),
            ("missing_applied_guard", "assert_automation_safe",
             "    if not applied:\n"
             "        raise RuntimeError(\"missing cursor applied trace\")\n",
             ""),
            ("close_cancel", "checks", "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("cleanup_empty", "checks",
             "message = str(error) or type(error).__name__",
             "message = str(error)"),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
            ("main_guard", None, 'if __name__ == "__main__":',
             "if False:"),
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
