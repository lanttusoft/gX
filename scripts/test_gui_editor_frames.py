#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I257 — controls for explicit GUI-editor state-probe frame budgets.
#ai: GX-I259 — controls for deterministic action budgets and action witnesses.
#ai: GX-I349 — controls for private settings environments, bounded scenario
#   concurrency and the submitted/awaited scenario manifest.
import ast
from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
from unittest import mock
import unittest

import gui_editor_check as check


UNDO_ACTIONS = (
    "1.0 move 73 143 200;1.5 click 73 143;"
    "2.5 move 172 10 200;2.9 click 172 10;"
    "3.4 move 190 32 200;3.8 click 190 32;"
    "4.5 move 150 143 200;4.9 click 150 143")
SHORTCUT_ACTIONS = (
    "1.0 move 73 143 200;1.5 click 73 143;"
    "2.5 key 90 0 1;3.5 move 150 143 200;4.0 click 150 143")
NUDGE_ACTIONS = (
    "1.0 move 500 450 200;2.0 key 262;"
    "3.0 move 150 143 200;3.4 click 150 143")

EXPECTED_SUBMIT_KEYS = (
    "undo_save", "shortcut", "nudge", "workflow", "undo_workflow",
    "nested", "tour_175", "tour", "host_redo", "host_undo",
    "tools_markup", "open_save", "add", "guard", "remove_undo",
    "workflow_reopen",
)
EXPECTED_RESULT_KEYS = (
    "open_save", "tools_markup", "tour", "tour_175", "add",
    "remove_undo", "undo_save", "shortcut", "nudge", "undo_workflow",
    "workflow", "workflow_reopen", "host_undo", "host_redo", "nested",
    "guard",
)
EXPECTED_MANIFEST_DIGEST = (
    "bd2b171d1320471c616f859dcce53b1bccfde5ad9dcb04e653a4085f6320dc80")
HELPER_FUNCTIONS = (
    "run", "run_tools", "run_tools_actions", "strip_scenario_hooks",
    "private_settings",
)
EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_TOOLS_OPEN", "GX_TOOLS_SELECT",
    "GX_EDITOR_HOST", "GX_AI_INPUT", "GX_THEME_SAVE", "GX_SKY_TEST_SAVE",
    "GX_LOG_FILE", "GX_LOG_CONSOLE", "GX_LOG_CONSOLE_LEVEL",
    "GX_LOG_MODULE_LEVELS", "GX_LOG_JSON", "GX_LOG_ERROR_REPORT",
    "GX_LOG_TEST_EVENT", "GX_HDRDUMP_FRAME", "GX_HDRDUMP_PATH",
    "GX_HDRDUMP_RT", "GX_DEBUG_CRASH_TEST", "GX_DEBUG_WATCH_TEST",
)
PASS_LINE = (
    "GUI_EDITOR_CHECK: PASS open/save, tour, add, remove+undo, "
    "workflow reopen, host commands, authored-markup preservation, "
    "and shipped-markup harness guard")


def normalize_ast(node):
    if isinstance(node, ast.Constant):
        return ("Constant", type(node.value).__name__, node.value)
    if isinstance(node, ast.Name):
        return ("Name", node.id)
    if isinstance(node, ast.Dict):
        return ("Dict", tuple(
            (normalize_ast(key), normalize_ast(value))
            for key, value in zip(node.keys, node.values)))
    if isinstance(node, ast.List):
        return ("List", tuple(normalize_ast(item) for item in node.elts))
    if isinstance(node, ast.Tuple):
        return ("Tuple", tuple(normalize_ast(item) for item in node.elts))
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise AssertionError("unexpected call target in scenario manifest")
        return ("Call", normalize_ast(node.func),
                tuple(normalize_ast(argument) for argument in node.args),
                tuple((keyword.arg, normalize_ast(keyword.value))
                      for keyword in node.keywords))
    if isinstance(node, ast.Attribute):
        return ("Attribute", normalize_ast(node.value), node.attr)
    if isinstance(node, ast.BinOp):
        return ("BinOp", type(node.op).__name__,
                normalize_ast(node.left), normalize_ast(node.right))
    if isinstance(node, ast.UnaryOp):
        return ("UnaryOp", type(node.op).__name__,
                normalize_ast(node.operand))
    raise AssertionError(
        f"unsupported expression in scenario manifest: {type(node).__name__}")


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


def scenario_manifest(source):
    tree = ast.parse(source)
    main = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "main")
    finally_calls = set()
    for node in ast.walk(main):
        if isinstance(node, ast.Try):
            for statement in node.finalbody:
                for child in ast.walk(statement):
                    if isinstance(child, ast.Call):
                        finally_calls.add((child.lineno, child.col_offset))
    setup = None
    for node in main.body:
        if not isinstance(node, ast.Try):
            continue
        for index, statement in enumerate(node.body):
            if (isinstance(statement, ast.Expr)
                    and isinstance(statement.value, ast.Call)
                    and isinstance(statement.value.func, ast.Attribute)
                    and isinstance(statement.value.func.value, ast.Name)
                    and statement.value.func.value.id == "scenarios"
                    and statement.value.func.attr == "submit"):
                setup = normalize_node(node.body[:index])
                break
        if setup is not None:
            break
    if setup is None:
        raise AssertionError("scenario submission block not found")
    submitted = []
    awaited = []
    bare = []
    closes = []
    cleanups = []
    probe_unlinks = []
    for node in ast.walk(main):
        if not isinstance(node, ast.Call):
            continue
        if (isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "scenarios"):
            action = node.func.attr
            if action == "submit":
                if len(node.args) < 2:
                    raise AssertionError("scenario submit has no function")
                key = node.args[0]
                function = node.args[1]
                if not isinstance(key, ast.Constant):
                    raise AssertionError("scenario key is not a constant")
                if not isinstance(key.value, str):
                    raise AssertionError("scenario key is not a string")
                if not isinstance(function, ast.Name):
                    raise AssertionError("scenario function is not a name")
                arguments = tuple(
                    normalize_ast(argument) for argument in node.args[2:])
                keywords = tuple(
                    (keyword.arg, normalize_ast(keyword.value))
                    for keyword in node.keywords)
                submitted.append((
                    node.lineno, node.col_offset, key.value, function.id,
                    arguments, keywords))
                continue
            if action == "result":
                if len(node.args) != 1 or node.keywords:
                    raise AssertionError("scenario result has extra arguments")
                key = node.args[0]
                if not isinstance(key, ast.Constant):
                    raise AssertionError("result key is not a constant")
                if not isinstance(key.value, str):
                    raise AssertionError("result key is not a string")
                awaited.append((node.lineno, node.col_offset, key.value))
                continue
            if action == "close":
                if node.args:
                    raise AssertionError("scenario close has positional args")
                keywords = tuple(
                    (keyword.arg, normalize_ast(keyword.value))
                    for keyword in node.keywords)
                closes.append((
                    node.lineno, node.col_offset, keywords,
                    (node.lineno, node.col_offset) in finally_calls))
                continue
            raise AssertionError(f"unexpected scenario action: {action}")
        if (isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "temporary"
                and node.func.attr == "cleanup"):
            if node.args or node.keywords:
                raise AssertionError("temporary cleanup has arguments")
            cleanups.append((
                node.lineno, node.col_offset,
                (node.lineno, node.col_offset) in finally_calls))
            continue
        if (isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "probe"
                and node.func.attr == "unlink"):
            probe_unlinks.append((
                node.lineno, node.col_offset,
                (node.lineno, node.col_offset) in finally_calls))
            continue
        if (isinstance(node.func, ast.Name)
                and node.func.id in ("run", "run_tools", "run_tools_actions")):
            bare.append(node.func.id)
    helpers = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in HELPER_FUNCTIONS:
            helpers[node.name] = normalize_node(node)
    submitted.sort()
    awaited.sort()
    return {
        "submitted": submitted,
        "awaited": awaited,
        "bare": bare,
        "closes": closes,
        "cleanups": cleanups,
        "probe_unlinks": probe_unlinks,
        "setup": setup,
        "helpers": helpers,
    }


def scenario_digest(manifest):
    payload = {
        "submit": [
            [key, function, arguments, keywords]
            for _, _, key, function, arguments, keywords
            in manifest["submitted"]
        ],
        "setup": manifest["setup"],
        "helpers": manifest["helpers"],
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def assert_scenario_contract(test_case, source):
    manifest = scenario_manifest(source)
    submitted = manifest["submitted"]
    awaited = manifest["awaited"]
    test_case.assertEqual(manifest["bare"], [])
    test_case.assertEqual(len(submitted), len(EXPECTED_SUBMIT_KEYS))
    test_case.assertEqual(
        [entry[2] for entry in submitted], list(EXPECTED_SUBMIT_KEYS))
    test_case.assertEqual(len(awaited), len(EXPECTED_RESULT_KEYS))
    test_case.assertEqual(
        [entry[2] for entry in awaited], list(EXPECTED_RESULT_KEYS))
    submit_lines = {entry[2]: entry[0] for entry in submitted}
    result_lines = {entry[2]: entry[0] for entry in awaited}
    test_case.assertLess(
        result_lines["workflow"], submit_lines["workflow_reopen"],
        "workflow_reopen must be submitted after the workflow result")
    test_case.assertLess(
        submit_lines["workflow_reopen"], result_lines["workflow_reopen"],
        "workflow_reopen must be awaited after its submission")
    test_case.assertEqual(
        len(manifest["closes"]), 1, "expected one scenario close")
    close_line, _, close_kwargs, close_finally = manifest["closes"][0]
    test_case.assertTrue(close_finally, "scenario close must be in finally")
    test_case.assertEqual(close_kwargs, (("cancel", ("Name", "failed")),))
    test_case.assertEqual(
        len(manifest["cleanups"]), 1, "expected one temporary cleanup")
    cleanup_line, _, cleanup_finally = manifest["cleanups"][0]
    test_case.assertTrue(
        cleanup_finally, "temporary cleanup must be in finally")
    test_case.assertEqual(
        len(manifest["probe_unlinks"]), 2,
        "expected setup and finally probe unlinks")
    finally_probes = [
        entry for entry in manifest["probe_unlinks"] if entry[2]]
    test_case.assertEqual(
        len(finally_probes), 1, "expected one finally probe unlink")
    final_probe_line = finally_probes[0][0]
    test_case.assertLess(
        close_line, final_probe_line,
        "probe unlink must follow scenario pool close")
    test_case.assertLess(
        final_probe_line, cleanup_line,
        "probe unlink must precede temporary cleanup")
    submit_index = source.index("scenarios.submit(")
    for token in ("shipped_hello =", "undo_before =", "workflow_orig =",
                  "nested_before =", "probe.unlink(missing_ok=True)"):
        test_case.assertIn(token, source)
        test_case.assertLess(
            source.index(token), submit_index,
            f"setup token {token} must precede scenario submissions")
    return manifest


def recording_temporary_directory(events, cleanup_error=None):
    real_directory = tempfile.TemporaryDirectory

    class RecordingTemporaryDirectory:
        def __init__(self, *args, **kwargs):
            self.holder = real_directory(*args, **kwargs)
            self.name = self.holder.name

        def cleanup(self):
            events.append("cleanup")
            self.holder.cleanup()
            if cleanup_error is not None:
                raise cleanup_error

    return RecordingTemporaryDirectory


class RecordingProbe:
    def __init__(self, fail_on_call=None, message="probe unlink failed"):
        self.calls = []
        self.fail_on_call = fail_on_call
        self.message = message

    def unlink(self, missing_ok=False):
        self.calls.append(missing_ok)
        if self.fail_on_call == len(self.calls):
            raise OSError(self.message)

    def exists(self):
        return False


class SuccessScenarioPool:
    def __init__(self, jobs=None, close_error=None):
        self.jobs = jobs
        self.close_error = close_error
        self.submitted = {}
        self.order = []
        self.events = []
        self.closed = []
        self.action_fixtures = {}
        self.host_fixtures = {}

    def submit(self, key, function, *args, **kwargs):
        self.assert_not_duplicate(key)
        self.order.append(key)
        self.submitted[key] = (function, args, kwargs)
        self.events.append(("submit", key))
        demo = self.demo_bytes()
        if key in ("undo_save", "shortcut", "nudge", "undo_workflow",
                   "workflow", "nested"):
            target = Path(args[0])
            shots = Path(args[1])
            self.action_fixtures[key] = {
                "target": str(target),
                "target_exists": target.is_file(),
                "shots": str(shots),
                "shots_exists": shots.is_dir(),
                "matches_demo": (target.is_file()
                                 and target.read_bytes() == demo),
            }
        elif key in ("host_undo", "host_redo"):
            target = Path(kwargs["markup"])
            self.host_fixtures[key] = {
                "target": str(target),
                "target_exists": target.is_file(),
                "matches_demo": (target.is_file()
                                 and target.read_bytes() == demo),
            }

    def assert_not_duplicate(self, key):
        if key in self.submitted:
            raise ValueError(f"duplicate scenario key: {key}")

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.close_error is not None:
            raise self.close_error

    @staticmethod
    def write_json(path, payload):
        Path(path).write_text(json.dumps(payload), encoding="utf-8")

    @staticmethod
    def demo_bytes():
        return (check.ROOT / "resources" / "tools" /
                "tools_demo.json").read_bytes()

    @staticmethod
    def shipped_values():
        payload = json.loads(
            SuccessScenarioPool.demo_bytes().decode("utf-8"))
        hello = next(element for element in payload["elements"]
                     if element.get("name") == "hello")
        return hello["gx"]

    def result(self, key):
        self.events.append(("result", key))
        function, args, kwargs = self.submitted[key]
        if key == "undo_save":
            target = args[0]
            names = ("bg", "hello", "stripe", "gradient")
            self.write_json(target, {"elements": [
                {"name": name} for name in names]})
            return (f"Tools: duplicated element 1 -> 4\n"
                    f"Tools: markup saved '{target}'\n")
        if key == "shortcut":
            target = args[0]
            names = ("bg", "hello", "stripe", "gradient")
            self.write_json(target, {"elements": [
                {"name": name} for name in names]})
            return (f"Tools: duplicated element 1 -> 4\n"
                    f"Tools: markup saved '{target}'\n")
        if key == "nudge":
            target = args[0]
            hello = {"name": "hello", "gx": 987654.0}
            self.write_json(target, {"elements": [
                {"name": "bg"}, hello, {"name": "stripe"},
                {"name": "gradient"}]})
            return f"Tools: markup saved '{target}'\n"
        if key == "undo_workflow":
            target = args[0]
            hello = {"name": "hello", "gx": self.shipped_values()}
            self.write_json(target, {"elements": [
                {"name": "bg"}, hello, {"name": "stripe"},
                {"name": "gradient"}]})
            return (f"Tools: undo canvas=0\n"
                    f"Tools: markup saved '{target}'\n")
        if key == "workflow":
            target = args[0]
            hello = {
                "name": "hello",
                "gx": 987654.0,
                "textPresent": True,
                "statePresent": True,
                "renderPresent": True,
                "colorPresent": True,
                "extrasPresent": True,
            }
            self.write_json(target, {"elements": [
                {"name": "bg"}, hello, {"name": "stripe"},
                {"name": "gradient"}]})
            return (f"Tools: undo canvas=0\nTools: redo canvas=0\n"
                    f"Tools: markup saved '{target}'\n")
        if key == "nested":
            target = args[0]
            payload = {
                "css": "resources/style/guitester.css",
                "script": "resources/script/hello.as",
                "elements": [{
                    "name": "root",
                    "class": "root-class",
                    "style": "color: red",
                    "display": "flex-col",
                    "justify": "center",
                    "align": "end",
                    "gap": 0.5,
                    "paddingTop": 0.25,
                    "paddingRight": 0.5,
                    "paddingBottom": 0.75,
                    "paddingLeft": 1.0,
                    "wrap": True,
                    "onclick": "rootClicked",
                    "children": [
                        {
                            "name": "child",
                            "text": "Nested child",
                            "onclick": "childClicked",
                        },
                        {
                            "name": "inner",
                            "display": "flex-row",
                            "children": [{
                                "name": "grandchild",
                                "text": "Grandchild",
                            }],
                        },
                    ],
                }],
            }
            self.write_json(target, payload)
            return f"Tools: markup saved '{target}'\n"
        if key == "open_save":
            save_path = args[1]["GX_TOOLS_SAVE"]
            self.write_json(save_path, {"elements": [{
                "statePresent": True,
                "renderPresent": True,
                "colorPresent": True,
                "extrasPresent": True,
            }]})
            return (
                "Tools: GUI editor headless snapshot saved\n"
                "GUI_EDITOR_TREE: canvas=0 elements=4 named=4 labeled=4\n")
        if key == "tools_markup":
            return (
                "GUI editor deferred open applied (canvas 0, 4 elements)\n"
                "GUI_EDITOR_TREE: canvas=0 elements=4 named=4 labeled=4\n")
        if key == "tour" or key == "tour_175":
            return (
                "GUI_EDITOR_TITLE: left=Editor - Elements###editor_elements "
                "right=Properties###editor_properties\n"
                "Tools: editor tour opened step=0\n"
                "TOOLS: editor tour step=0 window=800x350 "
                "next_right=760 skip_right=780 window_right=800\n")
        if key == "add":
            return (
                "Tools: deferred hooks applied "
                "(add=1 rm=0 undo=0 redo=0) used 4 -> 5 (amount 1)\n")
        if key == "remove_undo":
            return (
                "Tools: removed element 2\n"
                "Tools: deferred hooks applied "
                "(add=0 rm=1 undo=1 redo=0) used 5 -> 5 (amount 1)\n")
        if key == "host_undo":
            target = kwargs["markup"]
            names = ("bg", "hello", "stripe", "gradient")
            self.write_json(target, {"elements": [
                {"name": name} for name in names]})
            return (
                "EDITOR_HOST: command frame=20 id=editor.undo ok=1\n"
                "EDITOR_HOST: command frame=40 id=editor.save ok=1\n"
                "Tools: undo canvas=0\n"
                f"Tools: markup saved '{target}'\n")
        if key == "host_redo":
            target = kwargs["markup"]
            self.write_json(target, {"elements": [
                {"name": name} for name in
                ("bg", "hello", "stripe", "gradient", "added")]})
            return (
                "EDITOR_HOST: command frame=35 id=editor.redo ok=1\n"
                "Tools: redo canvas=0\n"
                f"Tools: markup saved '{target}'\n")
        if key == "workflow_reopen":
            workflow_path = Path(kwargs["markup"])
            reopen_path = kwargs["extra"]["GX_TOOLS_SAVE"]
            saved = json.loads(workflow_path.read_text(encoding="utf-8"))
            self.write_json(reopen_path, saved)
            return (
                "GUI_EDITOR_TREE: canvas=0 elements=4 named=4 labeled=4\n"
                "headless snapshot saved\n")
        if key == "guard":
            return "refusing to overwrite shipped GUI markup\n"
        raise AssertionError(f"unexpected scenario key: {key}")


class GuiEditorFrameBudgetTests(unittest.TestCase):
    def test_state_probe_constants(self):
        self.assertEqual(check.STATE_FRAMES, 40)
        self.assertEqual(check.TOOLS_STATE_FRAMES, 60)
        self.assertEqual(check.TOUR_FRAMES, 90)
        self.assertEqual(check.ACTION_TAIL_FRAMES, 5)
        self.assertEqual(
            check.GUARD_PROBE_RELATIVE,
            "resources/tools/gui_editor_guard_probe.json")
        self.assertEqual(
            check.GUARD_PROBE, check.ROOT / check.GUARD_PROBE_RELATIVE)

    def test_action_frame_budgets(self):
        self.assertEqual(check.action_frame_budget(UNDO_ACTIONS), (354, 359))
        self.assertEqual(
            check.action_frame_budget(SHORTCUT_ACTIONS), (300, 305))
        self.assertEqual(check.action_frame_budget(NUDGE_ACTIONS), (264, 269))

    def test_run_propagates_explicit_frames(self):
        fake = mock.Mock(returncode=0, stdout="")
        with mock.patch.object(
                check.gate_profile, "run", return_value=fake) as scene:
            log = check.run(
                "open-save", {"GX_TOOLS_SELECT": "1"},
                frames=check.STATE_FRAMES)
        self.assertEqual(log, "")
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "40")
        self.assertEqual(kwargs["label"], "gui-editor:open-save")

    def test_run_tools_propagates_explicit_frames(self):
        fake = mock.Mock(returncode=0, stdout="")
        with mock.patch.object(
                check.gate_profile, "run", return_value=fake) as scene:
            check.run_tools("tools-markup", frames=check.TOOLS_STATE_FRAMES)
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "60")
        self.assertEqual(kwargs["label"], "gui-editor-tools:tools-markup")

    def test_actions_use_derived_shot_and_frame_budget(self):
        fake = mock.Mock(returncode=0, stdout="")
        with mock.patch.object(
                check.gate_profile, "run", return_value=fake) as scene:
            check.run_tools_actions(
                "tools.json", "/tmp/opencode/shots", UNDO_ACTIONS)
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "359")
        self.assertEqual(kwargs["env"]["GX_SHOT_FRAME"], "354")
        self.assertEqual(kwargs["env"]["GX_AI_INPUT"], UNDO_ACTIONS)
        self.assertEqual(kwargs["label"], "gui-editor-tools-actions")
        with mock.patch.object(
                check.gate_profile, "run", return_value=fake) as scene:
            check.run_tools_actions(
                "tools.json", "/tmp/opencode/shots", NUDGE_ACTIONS)
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "269")
        self.assertEqual(kwargs["env"]["GX_SHOT_FRAME"], "264")

    def test_action_witnesses_accept_expected_log(self):
        target = "/tmp/opencode/undo.json"
        log = (
            "Tools: duplicated element 1 -> 4\n"
            f"Tools: markup saved '{target}'\n")
        check.require_action_witnesses(log, target, "undo", duplicate=True)
        check.require_action_witnesses(
            f"Tools: markup saved '{target}'\n", target, "nudge")

    def test_action_witnesses_reject_missing_log(self):
        target = "/tmp/opencode/undo.json"
        with self.assertRaisesRegex(RuntimeError, "duplicate action witness"):
            check.require_action_witnesses(
                f"Tools: markup saved '{target}'\n", target, "undo",
                duplicate=True)
        with self.assertRaisesRegex(RuntimeError, "save action witness"):
            check.require_action_witnesses(
                "Tools: duplicated element 1 -> 4\n", target, "undo",
                duplicate=True)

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
            pool.submit("one", fake, "one")
            pool.submit("two", fake, "two", frames=12, shot=3)
            self.assertEqual(pool.result("two"), "result:two")
            self.assertEqual(pool.result("one"), "result:one")
        self.assertEqual(peak, 2)
        self.assertEqual(calls, {
            "one": {},
            "two": {"frames": 12, "shot": 3},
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
            with self.assertRaisesRegex(
                    KeyError, "unknown scenario key"):
                pool.result("missing")
            self.assertEqual(pool.result("same"), "ok")

    def test_scenario_environment_strips_ambient_hooks(self):
        self.assertEqual(
            check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        ambient = {"GX_SETTINGS_PATH": "/ambient/settings.json"}
        for index, key in enumerate(
                AMBIENT_PREFIX_HOOKS + check.SCENARIO_HOOK_KEYS):
            ambient[key] = (
                "0" if key == "GX_LOG_CONSOLE" else f"/ambient/hook-{index}")
        with mock.patch.dict(os.environ, ambient, clear=False):
            environment = dict(os.environ)
            check.strip_scenario_hooks(environment)
            self.assertEqual(
                os.environ["GX_SETTINGS_PATH"], "/ambient/settings.json")
        for key in (*AMBIENT_PREFIX_HOOKS, *check.SCENARIO_HOOK_KEYS):
            self.assertFalse(key in environment, key)

    def test_helpers_use_private_settings_without_env_mutation(self):
        fake = mock.Mock(returncode=0, stdout="log\n")
        observed = []
        ambient = {"GX_SETTINGS_PATH": "/ambient/settings.json"}
        for index, key in enumerate(
                AMBIENT_PREFIX_HOOKS + check.SCENARIO_HOOK_KEYS):
            ambient[key] = (
                "0" if key == "GX_LOG_CONSOLE" else f"/ambient/hook-{index}")

        def fake_run(command, **kwargs):
            environment = kwargs["env"]
            settings = Path(environment["GX_SETTINGS_PATH"])
            observed.append((
                command, dict(environment), settings,
                settings.parent.is_dir(), settings.exists()))
            self.assertEqual(
                os.environ["GX_SETTINGS_PATH"], "/ambient/settings.json")
            return fake

        with mock.patch.dict(os.environ, ambient, clear=False):
            with mock.patch.object(
                    check.gate_profile, "run", side_effect=fake_run):
                check.run("open-save", {"GX_TOOLS_SELECT": "1",
                                       "GX_THEME_SAVE": "/explicit/theme.json"},
                          frames=check.STATE_FRAMES)
                check.run_tools("tools-markup", frames=30,
                                extra={"GX_TOOLS_OPEN": "editor",
                                       "GX_SKY_TEST_SAVE": "/explicit/sky.json"})
                check.run_tools_actions(
                    "tools.json", "/tmp/opencode/shots", NUDGE_ACTIONS)
            self.assertEqual(
                os.environ["GX_SETTINGS_PATH"], "/ambient/settings.json")
            self.assertEqual(
                os.environ["GX_THEME_SAVE"], ambient["GX_THEME_SAVE"])
        self.assertEqual(len(observed), 3)
        settings_paths = [entry[2] for entry in observed]
        self.assertEqual(len(set(settings_paths)), 3)
        for command, environment, settings, parent, exists in observed:
            self.assertTrue(parent)
            self.assertFalse(exists)
            self.assertFalse(settings.parent.exists())
            self.assertNotEqual(settings, Path("/ambient/settings.json"))
            for key in ("GX_T_AMBIENT_HOOK",
                        "GX_LOG_CONSOLE", "GX_LOG_CONSOLE_LEVEL",
                        "GX_LOG_MODULE_LEVELS", "GX_LOG_JSON",
                        "GX_LOG_ERROR_REPORT", "GX_LOG_TEST_EVENT",
                        "GX_HDRDUMP_FRAME", "GX_HDRDUMP_PATH",
                        "GX_HDRDUMP_RT", "GX_DEBUG_CRASH_TEST",
                        "GX_DEBUG_WATCH_TEST", *check.SCENARIO_HOOK_KEYS):
                self.assertFalse(key in environment, key)
        self.assertEqual(observed[0][1]["GX_THEME_SAVE"],
                         "/explicit/theme.json")
        self.assertEqual(observed[1][1]["GX_TOOLS_OPEN"], "editor")
        self.assertEqual(observed[1][1]["GX_SKY_TEST_SAVE"],
                         "/explicit/sky.json")
        self.assertTrue(all(command[0].endswith("gX_build")
                            for command, *_ in observed))
        self.assertEqual(observed[1][0][1:3],
                         ["--tools", "resources/tools/tools_demo.json"])
        self.assertEqual(observed[2][0][1:3], ["--tools", "tools.json"])
        self.assertEqual(observed[0][1]["GX_FRAMES"], "40")
        self.assertEqual(observed[1][1]["GX_FRAMES"], "30")
        self.assertEqual(observed[2][1]["GX_FRAMES"], "269")

    def test_concurrent_runs_keep_distinct_live_settings(self):
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        live = []
        after = []

        def fake_run(command, **kwargs):
            settings = Path(kwargs["env"]["GX_SETTINGS_PATH"])
            with lock:
                live.append((
                    settings, settings.parent.is_dir(), settings.exists()))
            self.assertEqual(
                os.environ.get("GX_SETTINGS_PATH"),
                "/ambient/settings.json")
            barrier.wait(timeout=5)
            with lock:
                after.append((settings, settings.parent.is_dir()))
            return mock.Mock(returncode=0, stdout="")

        with mock.patch.dict(
                os.environ,
                {"GX_SETTINGS_PATH": "/ambient/settings.json"},
                clear=False):
            with mock.patch.object(
                    check.gate_profile, "run", side_effect=fake_run):
                with ThreadPoolExecutor(max_workers=2) as executor:
                    futures = [
                        executor.submit(
                            check.run, "tour", {"GX_TOUR": "force"})
                        for _ in range(2)
                    ]
                    for future in futures:
                        future.result()
        paths = [entry[0] for entry in live]
        self.assertEqual(len(paths), 2)
        self.assertNotEqual(paths[0], paths[1])
        for path, parent_exists, file_exists in live:
            self.assertTrue(parent_exists)
            self.assertFalse(file_exists)
        self.assertTrue(all(parent_exists for _, parent_exists in after))
        for path in paths:
            self.assertFalse(path.parent.exists())

    def test_helper_error_removes_private_settings(self):
        observed = []

        def failing_run(command, **kwargs):
            settings = Path(kwargs["env"]["GX_SETTINGS_PATH"])
            observed.append((settings, settings.parent.is_dir(),
                             settings.exists()))
            raise OSError("run failed")

        ambient = {
            "GX_SETTINGS_PATH": "/ambient/settings.json",
            "GX_T_AMBIENT_HOOK": "1",
        }
        with mock.patch.dict(os.environ, ambient, clear=False):
            with mock.patch.object(
                    check.gate_profile, "run", side_effect=failing_run):
                with self.assertRaisesRegex(OSError, "run failed"):
                    check.run("tour", {"GX_TOUR": "force"})
                with self.assertRaisesRegex(OSError, "run failed"):
                    check.run_tools("tour", frames=10)
                with self.assertRaisesRegex(OSError, "run failed"):
                    check.run_tools_actions(
                        "tools.json", "/tmp/opencode/shots", NUDGE_ACTIONS)
            self.assertEqual(
                os.environ["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertEqual(len(observed), 3)
        paths = [entry[0] for entry in observed]
        self.assertEqual(len(set(paths)), 3)
        for path, parent_exists, file_exists in observed:
            self.assertTrue(parent_exists)
            self.assertFalse(file_exists)
            self.assertFalse(path.parent.exists())
            self.assertNotEqual(path, Path("/ambient/settings.json"))

    def test_private_settings_cleanup_failure_preserves_primary(self):
        fake = mock.Mock(returncode=0, stdout="")
        cleanup_error = OSError("settings cleanup failed")
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(
                    check.audit, "SCRATCH", Path(directory) / "scratch"):
                with mock.patch.object(
                        check.shutil, "rmtree", side_effect=cleanup_error):
                    with self.assertRaisesRegex(
                            OSError, "settings cleanup failed"):
                        with check.private_settings():
                            pass
                    stderr = io.StringIO()
                    with contextlib.redirect_stderr(stderr):
                        with self.assertRaisesRegex(
                                RuntimeError, "primary failure"):
                            with check.private_settings():
                                raise RuntimeError("primary failure")
                    self.assertIn(
                        "GUI_EDITOR_CHECK: FAIL — settings cleanup failed",
                        stderr.getvalue())
                    with mock.patch.object(
                            check.gate_profile, "run", return_value=fake):
                        with self.assertRaisesRegex(
                                OSError, "settings cleanup failed"):
                            check.run("tour", {"GX_TOUR": "force"})

    def test_helper_nonzero_exit_preserved_when_settings_cleanup_fails(self):
        failed = mock.Mock(returncode=7, stdout="engine failed\n")
        cases = (
            ("run", lambda: check.run(
                "tour", {"GX_TOUR": "force"}), "tour: editor exited 7"),
            ("run_tools", lambda: check.run_tools(
                "tools-markup"), "tools-markup: editor exited 7"),
            ("run_tools_actions", lambda: check.run_tools_actions(
                "tools.json", "/tmp/opencode/shots", NUDGE_ACTIONS),
             "action probe exited 7"),
        )
        for name, call, message in cases:
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as directory:
                    stderr = io.StringIO()
                    with mock.patch.object(
                            check.audit, "SCRATCH",
                            Path(directory) / "scratch"):
                        with mock.patch.object(
                                check.gate_profile, "run",
                                return_value=failed):
                            with mock.patch.object(
                                    check.shutil, "rmtree",
                                    side_effect=OSError(
                                        "settings cleanup failed")):
                                with contextlib.redirect_stderr(stderr):
                                    with self.assertRaisesRegex(
                                            RuntimeError, message):
                                        call()
                    self.assertIn(
                        "GUI_EDITOR_CHECK: FAIL — settings cleanup failed",
                        stderr.getvalue())

    def run_mocked_main(self, pool_factory, probe=None,
                        temporary_class=None, catch=False):
        stdout = io.StringIO()
        stderr = io.StringIO()
        real_directory = tempfile.TemporaryDirectory
        fake_bin = mock.Mock()
        fake_bin.is_file.return_value = True
        code = None
        error = None
        with real_directory() as directory:
            if probe is None:
                probe = Path(directory) / "guard-probe.json"
            if temporary_class is None:
                temporary_class = real_directory
            with mock.patch.object(check, "BIN", fake_bin):
                with mock.patch.object(
                        check, "SCRATCH", Path(directory) / "scratch"):
                    with mock.patch.object(check, "GUARD_PROBE", probe):
                        with mock.patch.object(
                                check, "ScenarioPool", pool_factory):
                            with mock.patch.object(
                                    check.tempfile, "TemporaryDirectory",
                                    temporary_class):
                                with contextlib.redirect_stdout(stdout):
                                    with contextlib.redirect_stderr(stderr):
                                        try:
                                            code = check.main()
                                        except BaseException as caught:
                                            if not catch:
                                                raise
                                            error = caught
        return code, error, stdout.getvalue(), stderr.getvalue()

    def test_main_success_records_submissions_and_fixtures(self):
        pools = []

        def factory(*args, **kwargs):
            pool = SuccessScenarioPool(*args, **kwargs)
            pools.append(pool)
            return pool

        events = []
        code, error, stdout, stderr = self.run_mocked_main(
            factory, temporary_class=recording_temporary_directory(events))
        self.assertIsNone(error)
        self.assertEqual(code, 0)
        self.assertEqual(stdout, PASS_LINE + "\n")
        self.assertEqual(stderr, "")
        self.assertEqual(len(pools), 1)
        pool = pools[0]
        self.assertEqual(pool.order, list(EXPECTED_SUBMIT_KEYS))
        self.assertEqual(pool.closed, [False])
        self.assertEqual(events, ["cleanup"])
        self.assertLess(
            pool.events.index(("result", "workflow")),
            pool.events.index(("submit", "workflow_reopen")))
        self.assertLess(
            pool.events.index(("submit", "workflow_reopen")),
            pool.events.index(("result", "workflow_reopen")))
        action_keys = (
            "undo_save", "shortcut", "nudge", "workflow", "undo_workflow",
            "nested",
        )
        targets = [pool.action_fixtures[key]["target"]
                   for key in action_keys]
        shots = [pool.action_fixtures[key]["shots"]
                 for key in action_keys]
        self.assertEqual(len(set(targets)), len(action_keys))
        self.assertEqual(len(set(shots)), len(action_keys))
        for key in action_keys:
            entry = pool.action_fixtures[key]
            self.assertTrue(entry["target_exists"], key)
            self.assertTrue(entry["shots_exists"], key)
            if key != "nested":
                self.assertTrue(entry["matches_demo"], key)
        for key in ("host_undo", "host_redo"):
            self.assertTrue(pool.host_fixtures[key]["target_exists"])
            self.assertTrue(pool.host_fixtures[key]["matches_demo"])
        all_targets = targets + [
            pool.host_fixtures["host_undo"]["target"],
            pool.host_fixtures["host_redo"]["target"],
        ]
        self.assertEqual(len(set(all_targets)), len(action_keys) + 2)

    def test_main_success_cleanup_failures_suppress_pass(self):
        cases = (
            ("probe", OSError("probe unlink failed"), None),
            ("close", OSError("close failed"), None),
            ("temporary", None, OSError("temp cleanup failed")),
        )
        for name, cleanup_error, temporary_error in cases:
            with self.subTest(name=name):
                pools = []

                def factory(*args, **kwargs):
                    close_error = (cleanup_error
                                   if name == "close" else None)
                    pool = SuccessScenarioPool(
                        *args, close_error=close_error, **kwargs)
                    pools.append(pool)
                    return pool

                probe = RecordingProbe(
                    fail_on_call=2 if name == "probe" else None,
                    message=(str(cleanup_error) if name == "probe"
                             else "probe unlink failed"))
                events = []
                temporary_class = recording_temporary_directory(
                    events, cleanup_error=temporary_error)
                code, error, stdout, stderr = self.run_mocked_main(
                    factory, probe=probe,
                    temporary_class=temporary_class)
                self.assertIsNone(error)
                self.assertEqual(code, 1)
                self.assertEqual(stdout, "")
                expected_error = cleanup_error or temporary_error
                self.assertIn(
                    f"GUI_EDITOR_CHECK: FAIL — {expected_error}",
                    stderr)
                self.assertEqual(pools[0].closed, [False])
                self.assertEqual(probe.calls, [True, True])
                self.assertEqual(events, ["cleanup"])

    def test_main_interrupt_preserves_exception_and_cleans_up(self):
        for primary in (KeyboardInterrupt(), SystemExit(7)):
            with self.subTest(primary=type(primary).__name__):
                events = []

                class InterruptPool:
                    def __init__(self, jobs=None):
                        self.closed = []

                    def submit(self, key, function, *args, **kwargs):
                        return None

                    def result(self, key):
                        raise primary

                    def close(self, cancel=False):
                        self.closed.append(cancel)
                        events.append(("close", cancel))

                probe = RecordingProbe(fail_on_call=2)
                temporary_class = recording_temporary_directory(events)
                code, error, stdout, stderr = self.run_mocked_main(
                    lambda *args, **kwargs: InterruptPool(),
                    probe=probe, temporary_class=temporary_class,
                    catch=True)
                self.assertIsNone(code)
                self.assertIs(error, primary)
                self.assertEqual(stdout, "")
                self.assertIn(
                    "GUI_EDITOR_CHECK: FAIL — probe unlink failed",
                    stderr)
                self.assertEqual(probe.calls, [True, True])
                self.assertEqual(events, [("close", True), "cleanup"])

    def test_main_failure_closes_pool_before_cleanup(self):
        events = []
        real_temporary_directory = tempfile.TemporaryDirectory

        class TrackingTemporaryDirectory:
            def __init__(self, *args, **kwargs):
                self.holder = real_temporary_directory(*args, **kwargs)
                self.name = self.holder.name

            def cleanup(self):
                events.append("cleanup")
                self.holder.cleanup()

        class FailingPool:
            def __init__(self, jobs=None):
                self.jobs = jobs
                self.submitted = []

            def submit(self, key, function, *args, **kwargs):
                self.submitted.append(key)

            def result(self, key):
                if key == "open_save":
                    raise RuntimeError("injected failure")
                raise AssertionError(f"unexpected result request: {key}")

            def close(self, cancel=False):
                events.append(("close", cancel))

        stderr = io.StringIO()
        fake_bin = mock.Mock()
        fake_bin.is_file.return_value = True
        with tempfile.TemporaryDirectory() as directory:
            probe = Path(directory) / "guard-probe.json"
            probe.write_text("ambient sentinel", encoding="utf-8")
            with mock.patch.object(check, "BIN", fake_bin):
                with mock.patch.object(
                        check, "SCRATCH", Path(directory) / "scratch"):
                    with mock.patch.object(check, "GUARD_PROBE", probe):
                        with mock.patch.object(
                                check, "ScenarioPool", FailingPool):
                            with mock.patch.object(
                                    check.tempfile, "TemporaryDirectory",
                                    TrackingTemporaryDirectory):
                                with contextlib.redirect_stderr(stderr):
                                    code = check.main()
            self.assertFalse(probe.exists())
        self.assertEqual(code, 1)
        self.assertIn("GUI_EDITOR_CHECK: FAIL — injected failure",
                      stderr.getvalue())
        self.assertEqual(events, [("close", True), "cleanup"])

    def test_main_reports_unlink_failure_and_still_cleans_up(self):
        events = []
        real_temporary_directory = tempfile.TemporaryDirectory

        class TrackingTemporaryDirectory:
            def __init__(self, *args, **kwargs):
                self.holder = real_temporary_directory(*args, **kwargs)
                self.name = self.holder.name

            def cleanup(self):
                events.append("cleanup")
                self.holder.cleanup()

        class FailingPool:
            def __init__(self, jobs=None):
                self.jobs = jobs

            def submit(self, key, function, *args, **kwargs):
                return None

            def result(self, key):
                if key == "open_save":
                    raise RuntimeError("injected failure")
                raise AssertionError(f"unexpected result request: {key}")

            def close(self, cancel=False):
                events.append(("close", cancel))

        class FailingUnlinkProbe:
            def __init__(self):
                self.unlinks = 0

            def unlink(self, missing_ok=False):
                self.unlinks += 1
                events.append(("probe", self.unlinks))
                if self.unlinks > 1:
                    raise OSError("probe unlink failed")

            def exists(self):
                return False

        stderr = io.StringIO()
        fake_bin = mock.Mock()
        fake_bin.is_file.return_value = True
        probe = FailingUnlinkProbe()
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(check, "BIN", fake_bin):
                with mock.patch.object(
                        check, "SCRATCH", Path(directory) / "scratch"):
                    with mock.patch.object(check, "GUARD_PROBE", probe):
                        with mock.patch.object(
                                check, "ScenarioPool", FailingPool):
                            with mock.patch.object(
                                    check.tempfile, "TemporaryDirectory",
                                    TrackingTemporaryDirectory):
                                with contextlib.redirect_stderr(stderr):
                                    code = check.main()
        self.assertEqual(code, 1)
        self.assertIn("GUI_EDITOR_CHECK: FAIL — injected failure",
                      stderr.getvalue())
        self.assertIn("GUI_EDITOR_CHECK: FAIL — probe unlink failed",
                      stderr.getvalue())
        self.assertEqual(events, [
            ("probe", 1), ("close", True), ("probe", 2), "cleanup"])

    def test_main_submits_and_awaits_matching_scenario_keys(self):
        source = Path(check.__file__).read_text(encoding="utf-8")
        manifest = assert_scenario_contract(self, source)
        self.assertEqual(scenario_digest(manifest), EXPECTED_MANIFEST_DIGEST)

    def test_scenario_manifest_rejects_launch_mutations(self):
        source = Path(check.__file__).read_text(encoding="utf-8")
        manifest = scenario_manifest(source)
        base_digest = scenario_digest(manifest)
        self.assertEqual(base_digest, EXPECTED_MANIFEST_DIGEST)
        mutations = (
            ("action", "200;2.0 key 262;", "200;2.0 key 263;", 1),
            ("frames", "frames=80,", "frames=81,", 1),
            ("extra", '"GX_TOOLS_FILTER": "button"',
             '"GX_TOOLS_FILTER": "label"', 1),
            ("tag", '"host-undo", frames=80,', '"host-undo-x", frames=80,', 1),
            ("reopen_frames",
             "frames=TOOLS_STATE_FRAMES, markup=workflow_path",
             "frames=TOOLS_STATE_FRAMES + 1, markup=workflow_path", 1),
            ("paired_replacement", '"nudge"', '"shortcut"', 2),
            ("helper_timeout",
             "stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)",
             "stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=181)",
             1),
            ("helper_width", '"--screenWidth", "1024",',
             '"--screenWidth", "1023",', 1),
            ("fixture_path", '"shortcut-shots"', '"undo-shots"', 1),
            ("fixture_copy",
             'shutil.copyfile(ROOT / "resources" / "tools" / "tools_demo.json",\n'
             "            workflow_path)",
             'shutil.copyfile(ROOT / "resources" / "tools" / "tools_demo.json",\n'
             "            shortcut_path)", 1),
            ("fixture_payload", '"text": "Grandchild",',
             '"text": "Grandchild-x",', 1),
        )
        for name, old, new, count in mutations:
            with self.subTest(name=name):
                self.assertEqual(source.count(old), count)
                mutated = source.replace(old, new)
                self.assertNotEqual(mutated, source)
                changed = scenario_manifest(mutated)
                self.assertEqual(changed["bare"], [])
                self.assertNotEqual(scenario_digest(changed), base_digest)

        pre_line = "        nested_before = nested_path.read_bytes()\n"
        self.assertEqual(source.count(pre_line), 1)
        removed = source.replace(pre_line, "", 1)
        anchor = '        log = scenarios.result("open_save")\n'
        self.assertEqual(removed.count(anchor), 1)
        late = removed.replace(anchor, pre_line + anchor, 1)
        self.assertGreater(late.index("nested_before ="),
                           late.index("scenarios.submit("))
        with self.assertRaisesRegex(
                AssertionError, "must precede scenario submissions"):
            assert_scenario_contract(self, late)
        swapped = source.replace(
            "            try:\n"
            "                try:\n"
            "                    probe.unlink(missing_ok=True)\n"
            "                except Exception as error:\n"
            "                    cleanup_errors.append(error)\n"
            "            finally:\n"
            "                try:\n"
            "                    temporary.cleanup()\n"
            "                except Exception as error:\n"
            "                    cleanup_errors.append(error)\n",
            "            try:\n"
            "                try:\n"
            "                    temporary.cleanup()\n"
            "                except Exception as error:\n"
            "                    cleanup_errors.append(error)\n"
            "            finally:\n"
            "                try:\n"
            "                    probe.unlink(missing_ok=True)\n"
            "                except Exception as error:\n"
            "                    cleanup_errors.append(error)\n", 1)
        self.assertNotEqual(swapped, source)
        with self.assertRaisesRegex(
                AssertionError, "probe unlink must precede temporary cleanup"):
            assert_scenario_contract(self, swapped)
        submit_start = source.index(
            '        scenarios.submit("workflow_reopen"')
        submit_end = source.index(
            '        reopen_log = scenarios.result("workflow_reopen")',
            submit_start)
        workflow_submit = source[submit_start:submit_end]
        without_submit = source[:submit_start] + source[submit_end:]
        workflow_anchor = '        workflow_log = scenarios.result("workflow")\n'
        self.assertEqual(without_submit.count(workflow_anchor), 1)
        premature = without_submit.replace(
            workflow_anchor, workflow_submit + workflow_anchor, 1)
        with self.assertRaisesRegex(
                AssertionError,
                "workflow_reopen must be submitted after the workflow result"):
            assert_scenario_contract(self, premature)


if __name__ == "__main__":
    unittest.main()
