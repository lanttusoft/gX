#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I255 — controls for deterministic editor-input frame budgets and the
#   run() default wiring.
#ai: GX-I349 — controls for private settings environments, bounded scenario
#   concurrency and the submitted/awaited scenario manifest.
import ast
import contextlib
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from unittest import mock
import unittest

import editor_input_check as check


EXPECTED_SCENARIO_KEYS = (
    "wheel_panel", "wheel_canvas", "pan_panel", "pan_canvas",
    "reload_pan", "reload_solo_pre_clean", "reload_solo_pre_solo",
    "reload_solo_clean_hidden", "reload_solo_clean_shown",
    "reload_solo_masked", "scene_response_shown", "scene_response_hidden",
    "scene_response_stale", "editor_x", "host_close", "esc_close",
    "esc_twice", "bg_restore", "theme_dirty", "bg_dirty", "physics_dirty",
    "tw_dirty", "sky_dirty", "sky_clock", "sky_save", "sky_save_fail",
    "wt_dirty", "wt_save", "wt_save_fail", "wt_sibling", "synth_dirty",
    "synth_save", "synth_save_fail", "gui_noop", "gui_dirty", "m8_report",
    "m8_redo", "m8_palette_ref", "m8_palette", "tw_noop", "tw_command",
    "gfx_switch", "synth_switch", "gfx_modal", "theme_open", "theme_undo",
    "theme_modal", "f9_dirty", "ws_default", "palette_open", "palette_run",
    "modal_close", "report_mouse", "report_keys", "owner_title", "owner_gfx",
    "owner_report", "owner_picker",
)
EXPECTED_MANIFEST_DIGEST = (
    "36c3eeea09195f09cf68cefe9431d673a316959c44d0daf2d32646d66432bf4d")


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


def scenario_manifest(source):
    tree = ast.parse(source)
    main = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "main")
    submitted = []
    awaited = []
    bare = []
    for node in ast.walk(main):
        if not isinstance(node, ast.Call):
            continue
        if (isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "scenarios"):
            action = node.func.attr
            if action not in ("run", "markup", "result"):
                raise AssertionError(f"unexpected scenario action: {action}")
            if not node.args:
                raise AssertionError("scenario call has no key")
            key = node.args[0]
            if not isinstance(key, ast.Constant):
                raise AssertionError("scenario key is not a constant")
            if not isinstance(key.value, str):
                raise AssertionError("scenario key is not a string")
            if action == "result":
                if len(node.args) != 1 or node.keywords:
                    raise AssertionError("scenario result has extra arguments")
                awaited.append(
                    (node.lineno, node.col_offset, action, key.value, (), ()))
                continue
            arguments = tuple(
                normalize_ast(argument) for argument in node.args[1:])
            keywords = tuple(
                (keyword.arg, normalize_ast(keyword.value))
                for keyword in node.keywords)
            submitted.append(
                (node.lineno, node.col_offset, action, key.value,
                 arguments, keywords))
        elif (isinstance(node.func, ast.Name)
              and node.func.id in ("run", "run_markup", "editor")):
            bare.append(node.func.id)
    submitted.sort()
    awaited.sort()
    return submitted, awaited, bare


def scenario_digest(submitted):
    payload = [
        [action, key, arguments, keywords]
        for _, _, action, key, arguments, keywords in submitted
    ]
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class EditorInputFrameBudgetTests(unittest.TestCase):
    def test_script_budget_uses_latest_timestamp(self):
        cases = (
            (None, 200),
            ("", 200),
            ("0.3 move 850 400 100; 0.5 wheel 1.0", 90),
            ("1.0 key 256", 120),
            ("1.0 key 256; 2.0 key 256", 180),
            ("1.2 move 290 30 100; 1.5 click 290 30", 150),
            ("0.5 key 299 1; 4.9 move 150 143 200", 200),
            ("1.0 key 256; 3.0 click 350 415", 200),
        )
        for script, expected in cases:
            with self.subTest(script=script):
                self.assertEqual(check.frames_for_script(script), expected)

    def test_last_seconds_ignores_malformed_segments(self):
        self.assertEqual(
            check.script_last_seconds("bad; 1.5 key 256; ; later"),
            1.5)
        self.assertEqual(check.script_last_seconds(None), 0.0)

    def test_run_uses_script_budget_when_frames_omitted(self):
        result = mock.Mock(stdout="")
        fake_env = contextlib.nullcontext(Path("/tmp/fake/settings.json"))
        with mock.patch.object(
                check, "private_settings", return_value=fake_env):
            with mock.patch.object(
                    check.audit, "run_scene", return_value=result) as scene:
                check.editor("1.0 key 256")
        args, kwargs = scene.call_args
        self.assertEqual(args[0], "--title")
        self.assertEqual(args[1]["GX_SETTINGS_PATH"],
                         "/tmp/fake/settings.json")
        self.assertEqual(kwargs["frames"], 120)
        self.assertEqual(kwargs["shot_frame"], 180)

    def test_palette_budget_is_explicit(self):
        self.assertEqual(check.PALETTE_FRAMES, 60)
        self.assertEqual(check.frames_for_script(None), 200)

    def test_explicit_frames_override_script_budget(self):
        result = mock.Mock(stdout="")
        fake_env = contextlib.nullcontext(Path("/tmp/fake/settings.json"))
        with mock.patch.object(
                check, "private_settings", return_value=fake_env):
            with mock.patch.object(
                    check.audit, "run_scene", return_value=result) as scene:
                check.run({"GX_AI_INPUT": "1.0 key 256"}, frames=40)
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["frames"], 40)

    def test_run_uses_private_settings_without_env_mutation(self):
        result = mock.Mock(stdout="")
        observed = []
        ambient = {
            "GX_SETTINGS_PATH": "/ambient/settings.json",
            "GX_T_AMBIENT_HOOK": "1",
            "GX_THEME_SAVE": "/ambient/theme.json",
            "GX_THEME_TEST_SAVE_ACTIVE": "1",
            "GX_SKY_TEST_SAVE": "/ambient/sky.json",
            "GX_WAVETABLE_TEST_SAVE": "/ambient/wt.f32",
            "GX_SYNTH_TEST_SAVE": "/ambient/synth.json",
            "GX_BG_TEST_EDIT": "1",
            "GX_PHYSICS_TEST_EDIT": "1",
            "GX_TEXTWRITER_TEST_EDIT": "1",
        }

        def fake_run_scene(scene, environment, **kwargs):
            settings = Path(environment["GX_SETTINGS_PATH"])
            observed.append((
                settings,
                settings.parent.is_dir(),
                settings.exists(),
                isinstance(environment, check.audit.SceneEnvironment),
                dict(environment)))
            self.assertEqual(
                os.environ.get("GX_SETTINGS_PATH"),
                "/ambient/settings.json")
            return result

        with mock.patch.dict(os.environ, ambient, clear=False):
            with mock.patch.object(
                    check.audit, "run_scene", side_effect=fake_run_scene):
                check.run({"GX_AI_INPUT": "1.0 key 256"})
                check.run({"GX_AI_INPUT": "1.0 key 256"})
                check.run({
                    "GX_AI_INPUT": "1.0 key 256",
                    "GX_THEME_SAVE": "/explicit/theme.json",
                    "GX_SKY_TEST_SAVE": "/explicit/sky.json",
                })
            self.assertEqual(
                os.environ["GX_SETTINGS_PATH"], "/ambient/settings.json")
            self.assertEqual(
                os.environ["GX_THEME_SAVE"], "/ambient/theme.json")
        self.assertEqual(len(observed), 3)
        self.assertNotEqual(observed[0][0], observed[1][0])
        for settings, parent_exists, file_exists, scene_env, environment in observed:
            self.assertTrue(parent_exists)
            self.assertFalse(file_exists)
            self.assertTrue(scene_env)
            self.assertNotEqual(settings, Path("/ambient/settings.json"))
            for key in (
                    "GX_T_AMBIENT_HOOK", "GX_THEME_TEST_SAVE_ACTIVE",
                    "GX_WAVETABLE_TEST_SAVE", "GX_SYNTH_TEST_SAVE",
                    "GX_BG_TEST_EDIT", "GX_PHYSICS_TEST_EDIT",
                    "GX_TEXTWRITER_TEST_EDIT"):
                self.assertFalse(key in environment, key)
        self.assertIsNone(observed[0][4].get("GX_THEME_SAVE"))
        self.assertIsNone(observed[1][4].get("GX_THEME_SAVE"))
        self.assertEqual(
            observed[2][4]["GX_THEME_SAVE"], "/explicit/theme.json")
        self.assertEqual(
            observed[2][4]["GX_SKY_TEST_SAVE"], "/explicit/sky.json")
        for settings, *_ in observed:
            self.assertFalse(settings.parent.exists())

    def test_concurrent_runs_keep_distinct_live_settings(self):
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        live = []
        after = []

        def fake_run_scene(scene, environment, **kwargs):
            settings = Path(environment["GX_SETTINGS_PATH"])
            with lock:
                live.append((
                    settings, settings.parent.is_dir(), settings.exists()))
            self.assertEqual(
                os.environ.get("GX_SETTINGS_PATH"),
                "/ambient/settings.json")
            barrier.wait(timeout=5)
            with lock:
                after.append((settings, settings.parent.is_dir()))
            return mock.Mock(stdout="")

        with mock.patch.dict(
                os.environ,
                {"GX_SETTINGS_PATH": "/ambient/settings.json"},
                clear=False):
            with mock.patch.object(
                    check.audit, "run_scene", side_effect=fake_run_scene):
                with ThreadPoolExecutor(max_workers=2) as executor:
                    futures = [
                        executor.submit(
                            check.run, {"GX_AI_INPUT": "1.0 key 256"})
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

    def test_run_markup_uses_private_settings_without_env_mutation(self):
        result = subprocess.CompletedProcess([], 0, stdout="ok\n")
        captured = {}
        ambient = {
            "GX_SETTINGS_PATH": "/ambient/settings.json",
            "GX_T_AMBIENT_HOOK": "1",
            "GX_THEME_SAVE": "/ambient/theme.json",
            "GX_THEME_TEST_SAVE_ACTIVE": "1",
            "GX_SKY_TEST_SAVE": "/ambient/sky.json",
            "GX_WAVETABLE_TEST_SAVE": "/ambient/wt.f32",
            "GX_SYNTH_TEST_SAVE": "/ambient/synth.json",
            "GX_BG_TEST_EDIT": "1",
            "GX_PHYSICS_TEST_EDIT": "1",
            "GX_TEXTWRITER_TEST_EDIT": "1",
        }

        def fake_run(command, **kwargs):
            environment = kwargs["env"]
            settings = Path(environment["GX_SETTINGS_PATH"])
            captured["command"] = command
            captured["env"] = environment
            captured["settings"] = settings
            captured["during"] = (
                settings.parent.is_dir(), settings.exists())
            self.assertEqual(
                os.environ.get("GX_SETTINGS_PATH"),
                "/ambient/settings.json")
            self.assertEqual(
                os.environ.get("GX_THEME_SAVE"), "/ambient/theme.json")
            return result

        with mock.patch.dict(os.environ, ambient, clear=False):
            with mock.patch.object(check.subprocess, "run",
                                   side_effect=fake_run):
                log = check.run_markup(
                    "markup.json", "0.5 key 256",
                    extra={"GX_TEST_EXTRA": "7",
                           "GX_SKY_TEST_SAVE": "/explicit/sky.json"},
                    frames=12)
            self.assertEqual(
                os.environ["GX_SETTINGS_PATH"], "/ambient/settings.json")
            self.assertEqual(
                os.environ["GX_THEME_SAVE"], "/ambient/theme.json")
        self.assertEqual(log, "ok\n")
        self.assertEqual(captured["env"]["GX_TEST_EXTRA"], "7")
        self.assertEqual(captured["env"]["GX_FRAMES"], "12")
        self.assertEqual(captured["env"]["GX_NO_SETTINGS_SAVE"], "1")
        self.assertEqual(
            captured["env"]["GX_SKY_TEST_SAVE"], "/explicit/sky.json")
        for key in (
                "GX_T_AMBIENT_HOOK", "GX_THEME_SAVE",
                "GX_THEME_TEST_SAVE_ACTIVE", "GX_WAVETABLE_TEST_SAVE",
                "GX_SYNTH_TEST_SAVE", "GX_BG_TEST_EDIT",
                "GX_PHYSICS_TEST_EDIT", "GX_TEXTWRITER_TEST_EDIT"):
            self.assertFalse(key in captured["env"], key)
        self.assertEqual(captured["during"], (True, False))
        self.assertFalse(captured["settings"].parent.exists())
        self.assertNotEqual(
            captured["settings"], Path("/ambient/settings.json"))
        self.assertIn("--tools", captured["command"])

    def test_scenario_pool_runs_independent_tasks_concurrently(self):
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        active = 0
        peak = 0
        calls = {}

        def fake_run(environment, **kwargs):
            nonlocal active, peak
            calls[environment["TAG"]] = kwargs
            with lock:
                active += 1
                peak = max(peak, active)
            barrier.wait(timeout=5)
            with lock:
                active -= 1
            return environment["TAG"]

        with mock.patch.object(check, "run", side_effect=fake_run):
            with check.ScenarioPool(jobs=2) as pool:
                pool.run("one", {"TAG": "one"})
                pool.run("two", {"TAG": "two"},
                         frames=12, scene="--gfx")
                self.assertEqual(pool.result("two"), "two")
                self.assertEqual(pool.result("one"), "one")
        self.assertEqual(peak, 2)
        self.assertEqual(calls, {
            "one": {},
            "two": {"frames": 12, "scene": "--gfx"},
        })

    def test_scenario_pool_dispatches_markup_tasks_by_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first.json"
            second = root / "second.json"
            calls = []

            def fake_markup(markup, actions, **kwargs):
                calls.append((markup, actions, kwargs))
                return f"log:{markup.name}"

            with mock.patch.object(check, "run_markup",
                                   side_effect=fake_markup):
                with check.ScenarioPool(jobs=2) as pool:
                    pool.markup(
                        "first", first, "1.0 key 256", frames=12,
                        screenshot=root / "shot", shot_frame=3)
                    pool.markup("second", second, "2.0 key 256")
                    self.assertEqual(pool.result("first"), "log:first.json")
                    self.assertEqual(pool.result("second"), "log:second.json")
            self.assertIn((first, "1.0 key 256", {
                "frames": 12, "screenshot": root / "shot", "shot_frame": 3,
            }), calls)
            self.assertIn((second, "2.0 key 256", {}), calls)

    def test_scenario_pool_rejects_duplicate_and_unknown_keys(self):
        with mock.patch.object(check, "run", return_value="ok"):
            with check.ScenarioPool(jobs=1) as pool:
                pool.run("same", {})
                with self.assertRaisesRegex(
                        ValueError, "duplicate scenario key: same"):
                    pool.run("same", {})
                with self.assertRaisesRegex(
                        KeyError, "unknown scenario key"):
                    pool.result("missing")
                self.assertEqual(pool.result("same"), "ok")

    def test_scenario_pool_propagates_worker_error(self):
        def explode(environment, **kwargs):
            raise RuntimeError("boom")

        with mock.patch.object(check, "run", side_effect=explode):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                with check.ScenarioPool(jobs=1) as pool:
                    pool.run("bad", {})
                    pool.result("bad")
        self.assertIsNone(pool._executor)

    def test_main_submits_and_awaits_matching_scenario_keys(self):
        source = Path(check.__file__).read_text(encoding="utf-8")
        submitted, awaited, bare = scenario_manifest(source)
        self.assertEqual(bare, [])
        self.assertEqual(len(submitted), len(EXPECTED_SCENARIO_KEYS))
        self.assertEqual(
            sum(1 for entry in submitted if entry[2] == "run"), 45)
        self.assertEqual(
            sum(1 for entry in submitted if entry[2] == "markup"), 13)
        self.assertEqual(
            [entry[3] for entry in submitted], list(EXPECTED_SCENARIO_KEYS))
        self.assertEqual(
            [entry[3] for entry in awaited], list(EXPECTED_SCENARIO_KEYS))
        self.assertTrue(all(entry[2] == "result" for entry in awaited))
        self.assertEqual(scenario_digest(submitted), EXPECTED_MANIFEST_DIGEST)

    def test_scenario_manifest_rejects_launch_mutations(self):
        source = Path(check.__file__).read_text(encoding="utf-8")
        submitted, _, bare = scenario_manifest(source)
        self.assertEqual(bare, [])
        base_digest = scenario_digest(submitted)
        self.assertEqual(base_digest, EXPECTED_MANIFEST_DIGEST)
        mutations = (
            ("action",
             '"1.0 move 500 450 200; 1.5 key 262 1; 1.8 key 262 1"',
             '"1.0 move 500 450 200; 1.5 key 262 1; 1.9 key 262 1"', 1),
            ("frames", "frames=175)", "frames=176)", 1),
            ("scene", 'scene="--gfx"', 'scene="--title"', 2),
            ("screenshot",
             'screenshot=root / "reload-solo-pre-clean"',
             'screenshot=root / "reload-solo-other"', 1),
            ("paired_replacement",
             '"wheel_panel"', '"wheel_canvas"', 2),
        )
        for name, old, new, count in mutations:
            with self.subTest(name=name):
                self.assertEqual(source.count(old), count)
                mutated = source.replace(old, new)
                self.assertNotEqual(mutated, source)
                changed, _, changed_bare = scenario_manifest(mutated)
                self.assertEqual(changed_bare, [])
                self.assertNotEqual(
                    scenario_digest(changed), base_digest)


if __name__ == "__main__":
    unittest.main()
