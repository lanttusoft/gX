#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I256 — parser-level controls for the combined Default workspace and
#   tab-rectangle editor-host trace run.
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

import editor_host_check as host


VALID = (
    "EDITOR_HOST: workspace=Default\n"
    "EDITOR_HOST: active=none\n"
    "EDITOR_HOST: tab=Sky x=10 y=0 w=100 h=30\n"
    "EDITOR_HOST: tab=World x=115 y=0 w=100 h=30\n"
    "EDITOR_HOST: tab=Models x=220 y=0 w=100 h=30\n")

EXPECTED_TASK_KEYS = (
    "base", "host", "theme_cli", "sky_editor_float", "toggle",
    "f9_remembered", "f9_editor_close", "gfx", "sky", "background",
    "gfx_base", "gfx_host", "hosted_gfx_menu", "gfx_focus", "gfx_noinsp",
    "gfx_suite", "gfx_focus_suite", "gfx_aux", "gfx_labs", "gfx_rhi_panel",
    "ui_basic", "ui_advanced", "ui_expert", "console_soft", "console_sharp",
    "console_resize", "gfx_preset_dir", "default",
)
EXPECTED_MANIFEST_DIGEST = (
    "7fd796422e46d75fcbc231fddb0869cf8bb2376abd1b37529e1a5d1412a25f6c")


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


HELPER_FUNCTIONS = (
    "run", "check_ui_level", "check_console_240p", "check_console_max",
    "check_console_resize", "check_hosted_gfx_menu",
)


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
    submitted = []
    awaited = []
    direct = []
    bare = []
    waits = []
    closes = []
    cleanups = []
    for node in ast.walk(main):
        if not isinstance(node, ast.Call):
            continue
        if (isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "scenarios"):
            action = node.func.attr
            if action == "wait":
                if node.args or node.keywords:
                    raise AssertionError("scenario wait has arguments")
                waits.append((node.lineno, node.col_offset))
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
            raise AssertionError(f"unexpected scenario action: {action}")
        if (isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "temporary_root"
                and node.func.attr == "cleanup"):
            if node.args or node.keywords:
                raise AssertionError("temporary_root cleanup has arguments")
            cleanups.append((
                node.lineno, node.col_offset,
                (node.lineno, node.col_offset) in finally_calls))
            continue
        if (isinstance(node.func, ast.Name)
                and node.func.id in ("run", "run_markup", "editor")):
            bare.append(node.func.id)
        elif (isinstance(node.func, ast.Name)
              and node.func.id == "check_console_max"):
            arguments = tuple(
                normalize_ast(argument) for argument in node.args)
            keywords = tuple(
                (keyword.arg, normalize_ast(keyword.value))
                for keyword in node.keywords)
            direct.append((
                node.lineno, node.col_offset, node.func.id,
                arguments, keywords))
    helpers = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in HELPER_FUNCTIONS:
            helpers[node.name] = normalize_node(node)
    submitted.sort()
    awaited.sort()
    direct.sort()
    return {
        "submitted": submitted,
        "awaited": awaited,
        "direct": direct,
        "bare": bare,
        "waits": waits,
        "closes": closes,
        "cleanups": cleanups,
        "helpers": helpers,
    }


def scenario_digest(manifest):
    payload = {
        "submit": [
            [key, function, arguments, keywords]
            for _, _, key, function, arguments, keywords
            in manifest["submitted"]
        ],
        "direct": [
            [function, arguments, keywords]
            for _, _, function, arguments, keywords in manifest["direct"]
        ],
        "helpers": manifest["helpers"],
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()

class EditorHostTraceTests(unittest.TestCase):
    def test_valid_trace_passes_both_checks(self):
        host.validate_default_workspace(VALID)
        tabs = host.validate_tab_rects(VALID)
        self.assertEqual([tab[0] for tab in tabs], ["Sky", "World", "Models"])

    def test_missing_workspace_is_rejected(self):
        log = VALID.replace("EDITOR_HOST: workspace=Default\n", "")
        with self.assertRaisesRegex(RuntimeError, "was not applied"):
            host.validate_default_workspace(log)

    def test_unexpected_active_editor_is_rejected(self):
        log = VALID.replace("active=none", "active=Sky")
        with self.assertRaisesRegex(RuntimeError, "unexpectedly opened"):
            host.validate_default_workspace(log)

    def test_missing_tab_trace_is_rejected(self):
        log = VALID.replace("tab=Sky", "tab=Other")
        with self.assertRaisesRegex(RuntimeError, "trace missing"):
            host.validate_tab_rects(log)

    def test_too_few_tab_rects_are_rejected(self):
        log = (
            "EDITOR_HOST: tab=Sky x=10 y=0 w=100 h=30\n"
            "EDITOR_HOST: tab=World x=115 y=0 w=100 h=30\n")
        with self.assertRaisesRegex(RuntimeError, "rects missing"):
            host.validate_tab_rects(log)

    def test_wide_tab_is_rejected(self):
        log = VALID.replace("w=100", "w=201", 1)
        with self.assertRaisesRegex(RuntimeError, "too wide"):
            host.validate_tab_rects(log)

    def test_overlapping_tabs_are_rejected(self):
        log = VALID.replace("x=115", "x=105", 1)
        with self.assertRaisesRegex(RuntimeError, "overlaps"):
            host.validate_tab_rects(log)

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

        with host.ScenarioPool(jobs=2) as pool:
            pool.submit("one", fake, "one")
            pool.submit("two", fake, "two", frames=12, shot=3)
            self.assertEqual(pool.result("two"), "result:two")
            self.assertEqual(pool.result("one"), "result:one")
        self.assertEqual(peak, 2)
        self.assertEqual(calls, {
            "one": {},
            "two": {"frames": 12, "shot": 3},
        })

    def test_scenario_pool_wait_preserves_worker_errors(self):
        def fail():
            raise RuntimeError("boom")

        with host.ScenarioPool(jobs=1) as pool:
            pool.submit("bad", fail)
            pool.wait()
            with self.assertRaisesRegex(RuntimeError, "boom"):
                pool.result("bad")

    def test_scenario_pool_wait_blocks_until_worker_finishes(self):
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        waited = threading.Event()

        def slow():
            started.set()
            self.assertTrue(release.wait(timeout=5))
            finished.set()
            return "slow"

        with host.ScenarioPool(jobs=1) as pool:
            pool.submit("slow", slow)
            self.assertTrue(started.wait(timeout=5))

            def waiter():
                pool.wait()
                waited.set()

            thread = threading.Thread(target=waiter)
            thread.start()
            self.assertFalse(waited.wait(timeout=0.05))
            self.assertFalse(finished.is_set())
            release.set()
            self.assertTrue(waited.wait(timeout=5))
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertTrue(finished.is_set())
            self.assertEqual(pool.result("slow"), "slow")

    def test_scenario_pool_close_cancels_only_on_error(self):
        with mock.patch.object(host, "ThreadPoolExecutor") as executor_class:
            pool = host.ScenarioPool(jobs=1)
            executor = executor_class.return_value
            self.assertFalse(pool.__exit__(None, None, None))
            executor.shutdown.assert_called_once_with(
                wait=True, cancel_futures=False)
            pool.close()
            self.assertEqual(executor.shutdown.call_count, 1)
        with mock.patch.object(host, "ThreadPoolExecutor") as executor_class:
            pool = host.ScenarioPool(jobs=1)
            executor = executor_class.return_value
            self.assertFalse(
                pool.__exit__(RuntimeError, RuntimeError("boom"), None))
            executor.shutdown.assert_called_once_with(
                wait=True, cancel_futures=True)

    def test_scenario_pool_default_jobs_is_bounded(self):
        self.assertEqual(host.PARALLEL_JOBS, 4)
        pool = host.ScenarioPool()
        try:
            self.assertEqual(pool.jobs, 4)
        finally:
            pool.close()

    def test_scenario_pool_rejects_duplicate_and_unknown_keys(self):
        with host.ScenarioPool(jobs=1) as pool:
            pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                    ValueError, "duplicate scenario key: same"):
                pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                    KeyError, "unknown scenario key"):
                pool.result("missing")
            self.assertEqual(pool.result("same"), "ok")

    def test_scenario_environment_strips_ambient_save_hooks(self):
        ambient = {
            "GX_THEME_SAVE": "/ambient/theme.json",
            "GX_THEME_TEST_SAVE_ACTIVE": "1",
            "GX_SKY_TEST_SAVE": "/ambient/sky.json",
            "GX_WAVETABLE_TEST_SAVE": "/ambient/wt.f32",
            "GX_SYNTH_TEST_SAVE": "/ambient/synth.json",
            "GX_BG_TEST_EDIT": "1",
            "GX_PHYSICS_TEST_EDIT": "1",
            "GX_TEXTWRITER_TEST_EDIT": "1",
            "GX_T_AMBIENT_HOOK": "1",
            "GX_EDITOR_HOST": "1",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_LOG_FILE_BUFFERED": "1",
            "GX_LOG_FILE_LEVEL": "debug",
            "GX_GL_MESSAGE_EXPORT": "/ambient/messages.json",
            "GX_DUMP_SHADER": "ambient",
            "GX_PROFILE_TRACE": "/ambient/profile.json",
            "GX_PROFILE_TRACE_EVENTS": "1024",
        }
        with mock.patch.dict(os.environ, ambient, clear=False):
            stripped = host.scenario_environment({})
            environment = host.scenario_environment({
                "GX_SKY_TEST_SAVE": "/explicit/sky.json",
                "GX_THEME_SAVE": None,
                "GX_DUMP_SHADER": "explicit",
                "GX_EDITOR_HOST": "0",
            })
            self.assertEqual(
                os.environ["GX_THEME_SAVE"], "/ambient/theme.json")
            self.assertEqual(
                os.environ["GX_LOG_FILE"], "/ambient/log.txt")
        self.assertIsInstance(environment, host.audit.SceneEnvironment)
        self.assertFalse("GX_DUMP_SHADER" in stripped, "GX_DUMP_SHADER")
        self.assertEqual(environment["GX_SKY_TEST_SAVE"],
                         "/explicit/sky.json")
        self.assertEqual(environment["GX_DUMP_SHADER"], "explicit")
        self.assertEqual(environment["GX_EDITOR_HOST"], "0")
        for key in (
                "GX_THEME_SAVE", "GX_THEME_TEST_SAVE_ACTIVE",
                "GX_WAVETABLE_TEST_SAVE", "GX_SYNTH_TEST_SAVE",
                "GX_BG_TEST_EDIT", "GX_PHYSICS_TEST_EDIT",
                "GX_TEXTWRITER_TEST_EDIT", "GX_T_AMBIENT_HOOK",
                "GX_LOG_FILE", "GX_LOG_FILE_BUFFERED",
                "GX_LOG_FILE_LEVEL", "GX_GL_MESSAGE_EXPORT",
                "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS"):
            self.assertFalse(key in environment, key)

    def test_run_uses_private_settings_without_env_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            captured = {}
            result = mock.Mock(stdout="log\n", returncode=0)

            def fake_run_scene(scene, environment, **kwargs):
                settings = Path(environment["GX_SETTINGS_PATH"])
                captured["scene"] = scene
                captured["env"] = environment
                captured["kwargs"] = kwargs
                captured["settings"] = settings
                captured["during"] = (
                    settings.parent.is_dir(), settings.exists())
                self.assertEqual(
                    os.environ.get("GX_SETTINGS_PATH"),
                    "/ambient/settings.json")
                self.assertEqual(
                    os.environ.get("GX_THEME_SAVE"),
                    "/ambient/theme.json")
                return result

            ambient = {
                "GX_SETTINGS_PATH": "/ambient/settings.json",
                "GX_THEME_SAVE": "/ambient/theme.json",
                "GX_SKY_TEST_SAVE": "/ambient/sky.json",
                "GX_T_AMBIENT_HOOK": "1",
                "GX_LOG_FILE": "/ambient/log.txt",
                "GX_PROFILE_TRACE": "/ambient/profile.json",
            }
            with mock.patch.object(host, "OUT", root / "out"):
                with mock.patch.dict(os.environ, ambient, clear=False):
                    with mock.patch.object(
                            host.audit, "run_scene",
                            side_effect=fake_run_scene):
                        code, log, image = host.run(
                            "base", "--title",
                            {"GX_EDITOR_HOST": "1",
                             "GX_THEME_SAVE": "/explicit/theme.json"},
                            frames=12, shot=5, extra_args=("arg",))
                    self.assertEqual(
                        os.environ["GX_SETTINGS_PATH"],
                        "/ambient/settings.json")
                    self.assertEqual(
                        os.environ["GX_THEME_SAVE"],
                        "/ambient/theme.json")
        self.assertEqual((code, log, image), (0, "log\n", None))
        self.assertEqual(captured["scene"], "--title")
        self.assertEqual(captured["during"], (True, False))
        env = captured["env"]
        self.assertEqual(env["GX_EDITOR_HOST"], "1")
        self.assertEqual(env["GX_THEME_SAVE"], "/explicit/theme.json")
        self.assertEqual(env["GX_FRAMES"], "12")
        self.assertEqual(env["GX_FIXED_DT"], "0.0166666667")
        self.assertEqual(env["GX_NO_SETTINGS_SAVE"], "1")
        for key in (
                "GX_SKY_TEST_SAVE", "GX_T_AMBIENT_HOOK",
                "GX_LOG_FILE", "GX_PROFILE_TRACE"):
            self.assertFalse(key in env, key)
        self.assertNotEqual(
            captured["settings"], Path("/ambient/settings.json"))
        self.assertFalse(captured["settings"].parent.exists())
        kwargs = captured["kwargs"]
        self.assertEqual(kwargs["width"], host.WIDTH)
        self.assertEqual(kwargs["height"], host.HEIGHT)
        self.assertIsNone(kwargs["fps"])
        self.assertEqual(kwargs["frames"], 12)
        self.assertEqual(kwargs["shot_frame"], 5)
        self.assertEqual(kwargs["screenshot_dir"], root / "out" / "base")
        self.assertEqual(kwargs["timeout"], 150)
        self.assertFalse(kwargs["check"])
        self.assertEqual(kwargs["extra_args"], ("arg",))
        self.assertEqual(kwargs["profile_label"],
                         "editor-host:base:--title")

    def test_concurrent_runs_keep_distinct_live_settings(self):
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        live = []
        after = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def fake_run_scene(scene, environment, **kwargs):
                settings = Path(environment["GX_SETTINGS_PATH"])
                with lock:
                    live.append((
                        settings, settings.parent.is_dir(),
                        settings.exists()))
                self.assertEqual(
                    os.environ.get("GX_SETTINGS_PATH"),
                    "/ambient/settings.json")
                barrier.wait(timeout=5)
                with lock:
                    after.append((settings, settings.parent.is_dir()))
                return mock.Mock(stdout="", returncode=0)

            with mock.patch.object(host, "OUT", root / "out"):
                with mock.patch.dict(
                        os.environ,
                        {"GX_SETTINGS_PATH": "/ambient/settings.json"},
                        clear=False):
                    with mock.patch.object(
                            host.audit, "run_scene",
                            side_effect=fake_run_scene):
                        with ThreadPoolExecutor(max_workers=2) as executor:
                            futures = [
                                executor.submit(
                                    host.run, "tag", "--title", {})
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

    def test_console_resize_returns_metrics_without_printing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(host, "OUT", root / "out"):
                calls = []

                def fake_run_scene(scene, environment, **kwargs):
                    calls.append((scene, environment, kwargs))
                    shot_dir = Path(kwargs["screenshot_dir"])
                    shot_dir.mkdir(parents=True, exist_ok=True)
                    image = host.audit.Image.new(
                        "RGB", (host.WIDTH, host.HEIGHT), (20, 30, 40))
                    image.save(shot_dir / "gXss_test.png")
                    audit_path = Path(environment["GX_GFX_BUFFER_AUDIT"])
                    audit_path.parent.mkdir(parents=True, exist_ok=True)
                    lines = [
                        f"frame=10 op=frame_target_summary target=target{i} "
                        f"size=1024x768"
                        for i in range(25)
                    ]
                    audit_path.write_text("\n".join(lines) + "\n")
                    return mock.Mock(returncode=0, stdout="")

                stdout = io.StringIO()
                with mock.patch.dict(
                        os.environ,
                        {"GX_THEME_SAVE": "/ambient/theme.json"},
                        clear=False):
                    with mock.patch.object(
                            host.audit, "run_scene",
                            side_effect=fake_run_scene):
                        with contextlib.redirect_stdout(stdout):
                            result = host.check_console_resize()
        self.assertEqual(result, (25, 0.0))
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1]["GX_VIRTUAL_WIDTH"], "320")
        self.assertEqual(calls[1][1]["GX_RESIZE_TEST"], "320x240")
        for _, environment, _ in calls:
            self.assertFalse("GX_THEME_SAVE" in environment, "leak")

    def test_main_failure_cancels_pool_before_cleaning_root(self):
        created = {}
        events = []
        real_temporary_directory = tempfile.TemporaryDirectory

        def tracking_temporary_directory(*args, **kwargs):
            holder = real_temporary_directory(*args, **kwargs)
            created["path"] = Path(holder.name)
            original_cleanup = holder.cleanup

            def cleanup():
                events.append(("cleanup", None))
                original_cleanup()

            holder.cleanup = cleanup
            return holder

        class FailingPool:
            def __init__(self, jobs=None):
                self.jobs = jobs

            def submit(self, key, function, *args, **kwargs):
                pass

            def result(self, key):
                if key == "base":
                    raise RuntimeError("injected failure")
                raise AssertionError(f"unexpected result request: {key}")

            def wait(self):
                pass

            def close(self, cancel=False):
                events.append(("close", cancel))

        stderr = io.StringIO()
        fake_bin = mock.Mock()
        fake_bin.is_file.return_value = True
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(host, "OUT", Path(directory) / "out"):
                with mock.patch.object(host.audit, "BIN", fake_bin):
                    with mock.patch.object(host, "ScenarioPool", FailingPool):
                        with mock.patch.object(
                                host.tempfile, "TemporaryDirectory",
                                tracking_temporary_directory):
                            with contextlib.redirect_stderr(stderr):
                                code = host.main()
        self.assertEqual(code, 1)
        self.assertIn("EDITOR_HOST_CHECK: FAIL — injected failure",
                      stderr.getvalue())
        self.assertEqual(events, [("close", True), ("cleanup", None)])
        self.assertFalse(created["path"].exists())

    def test_main_submits_and_awaits_matching_scenario_keys(self):
        source = Path(host.__file__).read_text(encoding="utf-8")
        manifest = scenario_manifest(source)
        submitted = manifest["submitted"]
        awaited = manifest["awaited"]
        direct = manifest["direct"]
        self.assertEqual(manifest["bare"], [])
        self.assertEqual(len(submitted), len(EXPECTED_TASK_KEYS))
        self.assertEqual(
            [entry[2] for entry in submitted], list(EXPECTED_TASK_KEYS))
        self.assertEqual(len(awaited), len(EXPECTED_TASK_KEYS))
        self.assertEqual(
            [entry[2] for entry in awaited], list(EXPECTED_TASK_KEYS))
        self.assertEqual(len(direct), 4)
        self.assertEqual(
            [entry[3][0][2] for entry in direct],
            ["console-max-320", "console-max-1024",
             "console-full-320", "console-full-1024"])
        self.assertEqual(len(manifest["waits"]), 1)
        self.assertLess(
            max(entry[0] for entry in submitted), manifest["waits"][0][0])
        self.assertLess(manifest["waits"][0][0], direct[0][0])
        self.assertEqual(len(manifest["closes"]), 1)
        close_line, _, close_kwargs, close_finally = manifest["closes"][0]
        self.assertTrue(close_finally)
        self.assertEqual(close_kwargs, (("cancel", ("Name", "failed")),))
        self.assertEqual(len(manifest["cleanups"]), 1)
        cleanup_line, _, cleanup_finally = manifest["cleanups"][0]
        self.assertTrue(cleanup_finally)
        self.assertLess(close_line, cleanup_line)
        self.assertEqual(set(manifest["helpers"]), set(HELPER_FUNCTIONS))
        self.assertEqual(scenario_digest(manifest), EXPECTED_MANIFEST_DIGEST)

    def test_scenario_manifest_rejects_launch_mutations(self):
        source = Path(host.__file__).read_text(encoding="utf-8")
        manifest = scenario_manifest(source)
        base_digest = scenario_digest(manifest)
        self.assertEqual(base_digest, EXPECTED_MANIFEST_DIGEST)
        mutations = (
            ("action",
             '"1.0 key 298;2.0 key 298"',
             '"1.0 key 298;2.1 key 298"', 1),
            ("frames", "frames=200, shot=150", "frames=201, shot=150", 1),
            ("scene", '"--sky-editor"', '"--title"', 1),
            ("extra", '"GX_GFX_PANEL_LABS": "3"',
             '"GX_GFX_PANEL_LABS": "7"', 1),
            ("direct",
             'check_console_max("console-max-320", True)',
             'check_console_max("console-max-321", True)', 1),
            ("paired_replacement",
             '"gfx_suite"', '"gfx_focus_suite"', 2),
            ("helper_resize_shot", "shot_frame=90", "shot_frame=89", 1),
            ("helper_console_frames",
             "frames=240, screenshot_dir=None",
             "frames=241, screenshot_dir=None", 1),
        )
        for name, old, new, count in mutations:
            with self.subTest(name=name):
                self.assertEqual(source.count(old), count)
                mutated = source.replace(old, new)
                self.assertNotEqual(mutated, source)
                changed = scenario_manifest(mutated)
                self.assertEqual(changed["bare"], [])
                self.assertNotEqual(
                    scenario_digest(changed), base_digest)

        no_wait = source.replace("        scenarios.wait()\n", "", 1)
        self.assertNotEqual(no_wait, source)
        self.assertEqual(scenario_manifest(no_wait)["waits"], [])
        anchor = "        #ai: a runtime virtual-resolution change"
        moved = no_wait.replace(anchor, "        scenarios.wait()\n" + anchor, 1)
        self.assertNotEqual(moved, no_wait)
        moved_manifest = scenario_manifest(moved)
        self.assertGreater(
            moved_manifest["waits"][0][0],
            moved_manifest["direct"][0][0])
        early = no_wait.replace(
            "        scenarios = ScenarioPool()\n",
            "        scenarios = ScenarioPool()\n        scenarios.wait()\n",
            1)
        self.assertNotEqual(early, no_wait)
        early_manifest = scenario_manifest(early)
        self.assertLess(
            early_manifest["waits"][0][0],
            max(entry[0] for entry in early_manifest["submitted"]))

        close_block = (
            "        if scenarios is not None:\n"
            "            scenarios.close(cancel=failed)\n")
        no_close = source.replace(close_block, "", 1)
        self.assertNotEqual(no_close, source)
        self.assertEqual(scenario_manifest(no_close)["closes"], [])
        cleanup_block = (
            "        if temporary_root is not None:\n"
            "            temporary_root.cleanup()\n")
        swapped = source.replace(
            close_block + cleanup_block,
            cleanup_block + close_block, 1)
        self.assertNotEqual(swapped, source)
        swapped_manifest = scenario_manifest(swapped)
        self.assertTrue(swapped_manifest["closes"][0][3])
        self.assertTrue(swapped_manifest["cleanups"][0][2])
        self.assertGreater(
            swapped_manifest["closes"][0][0],
            swapped_manifest["cleanups"][0][0])
        no_cancel = source.replace(
            "scenarios.close(cancel=failed)",
            "scenarios.close(cancel=False)", 1)
        self.assertNotEqual(no_cancel, source)
        self.assertNotEqual(
            scenario_manifest(no_cancel)["closes"][0][2],
            manifest["closes"][0][2])

if __name__ == "__main__":
    unittest.main()
