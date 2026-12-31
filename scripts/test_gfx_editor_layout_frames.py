#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I258 — controls for per-hook GFX editor layout frame budgets.
from concurrent.futures import ThreadPoolExecutor
import ast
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

import gfx_editor_layout_check as check


EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_TOOLS_OPEN", "GX_TOOLS_SELECT",
    "GX_EDITOR_HOST", "GX_AI_INPUT", "GX_THEME_SAVE", "GX_SKY_TEST_SAVE",
    "GX_LOG_FILE", "GX_LOG_CONSOLE", "GX_LOG_CONSOLE_LEVEL",
    "GX_LOG_MODULE_LEVELS", "GX_LOG_JSON", "GX_LOG_ERROR_REPORT",
    "GX_LOG_TEST_EVENT", "GX_HDRDUMP_FRAME", "GX_HDRDUMP_PATH",
    "GX_HDRDUMP_RT", "GX_DEBUG_CRASH_TEST", "GX_DEBUG_WATCH_TEST",
    "GX_CUBEMAP_HDR_PREFIX", "GX_CUBEMAP_HDR_CAPTURE",
)
EXPECTED_TASK_ORDER = (
    "1024-125", "1024-100", "1024-150", "1024-175-expert",
    "asset-1024-100", "asset-1024-175",
    "preset-1024-100", "preset-1024-175",
    "preset-document", "preset-close-dirty",
    "preset-close-camera", "preset-close-fog", "preset-close-feature",
    "preset-switch-dirty", "preset-switch-clean", "1600-125",
)
EXPECTED_GATE_SOURCE_DIGEST = (
    "69825bc79cd4ec2cf051334265a3b9b9dc97b0e6ed3713181950a5febcbbe2cd")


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
    parts = []
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.FunctionDef)):
            parts.append(normalize_node(node))
        elif isinstance(node, ast.ClassDef) and node.name == "ScenarioPool":
            parts.append(normalize_node(node))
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


LAYOUT_LOG = (
    "GFX_LAYOUT: window=1024x768 scene=1 inspector=1 stage=300 viewport=1 "
    "pick=1 buttons=1 preset=1 presetW=10/20 labs=1 rows=1 footer=1 10x10\n")
GRID_LOG = (
    "GFX_ASSET_BROWSER: open\n"
    "GFX_ASSET_GRID path=item avail=10 item=5 line=10 height=10\n")
PICKER_LOG = (
    "EDITOR_COMMAND: register gfx.preset.load\n"
    "EDITOR_COMMAND: register gfx.preset.reload\n"
    "EDITOR_COMMAND: register gfx.preset.save\n"
    "EDITOR_PICKER: geometry id=preset window=0,0,100,100 items=1\n"
    "EDITOR_PICKER: item id=a path=x avail=10 item=5\n")
DOCUMENT_LOG = (
    "EDITOR_DOCUMENT: dirty id=gfx.preset\n"
    "EDITOR_DOCUMENT: clean id=gfx.preset\n"
    "GFX_PRESET: close guard=clean\n")
CLOSE_LOG = (
    "GFX_PRESET: close blocked dirty\n"
    "GFX_PRESET: close guard=dirty\n"
    "GFX_PRESET: close prompt\n"
    "EDITOR_MODAL: open id=gfx.close\n"
    "EDITOR_INPUT: owner=modal reason=gfx.close\n")
MUTATION_LOG = (
    "GFX_CAMERA_TEST: added count=1\n"
    "GFX_PRESET: close blocked dirty\n"
    "EDITOR_CLOSE_GUARD: veto id=gfx.preset\n"
    "GFX_PRESET: close prompt\n")
SWITCH_CLEAN_LOG = "EDITOR_HOST: workspace=Sky\n"
SWITCH_DIRTY_LOG = (
    "GFX_PRESET: close blocked dirty\n"
    "EDITOR_HOST: workspace blocked=dirty\n"
    "GFX_PRESET: close prompt\n"
    "EDITOR_MODAL: open id=gfx.close\n"
    "EDITOR_INPUT: owner=modal reason=gfx.close\n"
    "EDITOR_CLOSE_GUARD: veto id=gfx.preset\n")


def fake(stdout):
    return mock.Mock(returncode=0, stdout=stdout)


class GfxEditorLayoutFrameTests(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(check.LAYOUT_FRAMES, 65)
        self.assertEqual(check.DOCUMENT_FRAMES, 40)
        self.assertEqual(check.CLOSE_FRAMES, 40)
        self.assertEqual(check.MUTATION_FRAMES, 65)
        self.assertEqual(check.SWITCH_FRAMES, 40)

    def test_layout_window_frame_budget(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(LAYOUT_LOG)) as scene:
            check.run("1024-100", 1024, 768, "1.00", "advanced")
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "65")
        self.assertEqual(kwargs["label"], "layout:1024-100")

    def test_explicit_layout_frames_override(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(LAYOUT_LOG)) as scene:
            check.run("1024-100", 1024, 768, "1.00", "advanced", frames=40)
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "40")

    def test_grid_and_picker_budgets(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(GRID_LOG)) as scene:
            check.check_asset_grid("grid", 1024, 768, "1.00")
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "65")
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(PICKER_LOG)) as scene:
            check.check_preset_picker("picker", 1024, 768, "1.00")
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "65")

    def test_document_and_close_budgets(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(DOCUMENT_LOG)) as scene:
            check.check_preset_document("document")
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "40")
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(CLOSE_LOG)) as scene:
            check.check_preset_close("close")
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "40")

    def test_mutation_budget(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(MUTATION_LOG)) as scene:
            check.check_preset_mutation(
                "mutation", {"GX_GFX_CAMERA_TEST": "1"},
                "GFX_CAMERA_TEST: added count=")
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "65")

    def test_switch_budgets(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(SWITCH_CLEAN_LOG)) as scene:
            check.check_preset_switch("switch-clean", False)
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "40")
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(SWITCH_DIRTY_LOG)) as scene:
            check.check_preset_switch("switch-dirty", True)
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "40")

    def assert_check_rejects(self, function, args, log, message):
        with mock.patch.object(
                check.gate_profile, "run", return_value=fake(log)):
            with self.assertRaises(RuntimeError) as raised:
                function(*args)
        self.assertEqual(str(raised.exception), message)

    def test_validation_rejects_malformed_logs(self):
        cases = (
            ("grid-open", check.check_asset_grid, ("grid", 1024, 768, "1.00"),
             GRID_LOG.replace("GFX_ASSET_BROWSER: open\n", ""),
             "grid: asset browser did not open"),
            ("grid-trace", check.check_asset_grid,
             ("grid", 1024, 768, "1.00"),
             GRID_LOG.replace("GFX_ASSET_GRID", "GFX_OTHER"),
             "grid: asset grid trace missing"),
            ("grid-item", check.check_asset_grid,
             ("grid", 1024, 768, "1.00"),
             GRID_LOG.replace("avail=10 item=5", "avail=10 item=12"),
             "grid: grid path 'item' is 12px in a 10px cell"),
            ("grid-height", check.check_asset_grid,
             ("grid", 1024, 768, "1.00"),
             GRID_LOG.replace("line=10 height=10", "line=10 height=17"),
             "grid: grid path 'item' wraps to 17px (line 10px)"),
            ("picker-command", check.check_preset_picker,
             ("picker", 1024, 768, "1.00"),
             PICKER_LOG.replace(
                 "EDITOR_COMMAND: register gfx.preset.save\n", ""),
             "picker: command gfx.preset.save was not registered"),
            ("picker-geometry", check.check_preset_picker,
             ("picker", 1024, 768, "1.00"),
             PICKER_LOG.replace(
                 "window=0,0,100,100", "window=0,0,2000,100"),
             "picker: picker window 0,0,2000,100 leaves the display"),
            ("picker-empty", check.check_preset_picker,
             ("picker", 1024, 768, "1.00"),
             PICKER_LOG.replace("items=1", "items=0"),
             "picker: picker has no preset items"),
            ("picker-items", check.check_preset_picker,
             ("picker", 1024, 768, "1.00"),
             PICKER_LOG.replace(
                 "EDITOR_PICKER: item id=a path=x avail=10 item=5\n", ""),
             "picker: picker item trace missing"),
            ("picker-row", check.check_preset_picker,
             ("picker", 1024, 768, "1.00"),
             PICKER_LOG.replace("avail=10 item=5", "avail=10 item=27"),
             "picker: picker path 'x' is 27px in a 10px row"),
            ("document-dirty", check.check_preset_document, ("document",),
             DOCUMENT_LOG.replace(
                 "EDITOR_DOCUMENT: clean id=gfx.preset\n", ""),
             "document: preset load did not clear dirty state"),
            ("document-close", check.check_preset_document, ("document",),
             DOCUMENT_LOG.replace("GFX_PRESET: close guard=clean\n", ""),
             "document: clean preset did not allow close"),
            ("close-prompt", check.check_preset_close, ("close",),
             CLOSE_LOG.replace("GFX_PRESET: close prompt\n", ""),
             "close: dirty close did not open the prompt"),
            ("close-modal", check.check_preset_close, ("close",),
             CLOSE_LOG.replace(
                 "EDITOR_INPUT: owner=modal reason=gfx.close\n", ""),
             "close: dirty close did not raise the modal input owner"),
            ("mutation-marker", check.check_preset_mutation,
             ("mutation", {"GX_GFX_CAMERA_TEST": "1"},
              "GFX_CAMERA_TEST: added count="),
             MUTATION_LOG.replace(
                 "GFX_CAMERA_TEST: added count=1\n", ""),
             "mutation: real mutation was not applied"),
            ("mutation-teardown", check.check_preset_mutation,
             ("mutation", {"GX_GFX_CAMERA_TEST": "1"},
              "GFX_CAMERA_TEST: added count="),
             MUTATION_LOG + "Tools: runtime tools closed\n",
             "mutation: dirty mutation allowed teardown"),
            ("mutation-guard", check.check_preset_mutation,
             ("mutation", {"GX_GFX_CAMERA_TEST": "1"},
              "GFX_CAMERA_TEST: added count="),
             MUTATION_LOG.replace(
                 "EDITOR_CLOSE_GUARD: veto id=gfx.preset\n", ""),
             "mutation: dirty mutation bypassed the close-guard registry"),
            ("switch-dirty-leak", check.check_preset_switch,
             ("switch-dirty", True),
             SWITCH_DIRTY_LOG + "EDITOR_HOST: workspace=Sky\n",
             "switch-dirty: workspace switched despite the dirty preset"),
            ("switch-dirty-blocked", check.check_preset_switch,
             ("switch-dirty", True),
             SWITCH_DIRTY_LOG.replace(
                 "EDITOR_HOST: workspace blocked=dirty\n", ""),
             "switch-dirty: workspace switch did not report the dirty block"),
            ("switch-clean-modal", check.check_preset_switch,
             ("switch-clean", False),
             SWITCH_CLEAN_LOG + "EDITOR_MODAL: open id=gfx.close\n",
             "switch-clean: clean switch registered a close modal"),
            ("switch-clean-missing", check.check_preset_switch,
             ("switch-clean", False), "",
             "switch-clean: clean workspace switch did not complete"),
        )
        for name, function, args, log, message in cases:
            with self.subTest(name=name):
                self.assert_check_rejects(function, args, log, message)


def layout_rows():
    def row(width, height, stage, footer, footer_h, footer_w, rows=1):
        return {
            "windowW": width,
            "windowH": height,
            "scene": 1,
            "inspector": 1,
            "stage": stage,
            "viewport": 1,
            "pick": 1,
            "buttons": 1,
            "preset": 1,
            "presetTextW": 10,
            "presetFieldW": 20,
            "labs": 1,
            "rows": rows,
            "footer": footer,
            "footerH": footer_h,
            "footerW": footer_w,
        }
    return {
        "1024-125": row(1024, 768, 300, 1, 80, 300),
        "1024-100": row(1024, 768, 300, 1, 60, 300),
        "1024-150": row(1024, 768, 200, 0, 0, 0),
        "1024-175-expert": row(1024, 768, 150, 0, 0, 0, rows=3),
        "1600-125": row(1600, 900, 600, 2, 100, 600),
    }


class LayoutSuccessPool:
    def __init__(self, events, jobs=None, rows=None, fail_key=None,
                 close_error=None, settings_path=None,
                 change_settings_key=None, change_settings_on_close=False):
        self.events = events
        self.jobs = jobs
        self.rows = rows if rows is not None else layout_rows()
        self.fail_key = fail_key
        self.close_error = close_error
        self.settings_path = settings_path
        self.change_settings_key = change_settings_key
        self.change_settings_on_close = change_settings_on_close
        self.order = []
        self.submitted = {}
        self.closed = []
        self.settings_changed = False

    def submit(self, key, function, *args, **kwargs):
        if key in self.submitted:
            raise ValueError(f"duplicate scenario key: {key}")
        self.order.append(key)
        self.submitted[key] = (function, args, kwargs)
        self.events.append(("submit", key))

    def result(self, key):
        if key not in self.submitted:
            raise KeyError(f"unknown scenario key: {key}")
        self.events.append(("result", key))
        if key == self.fail_key:
            raise RuntimeError("injected layout failure")
        if key == self.change_settings_key and not self.settings_changed:
            self.settings_changed = True
            self.settings_path.write_bytes(b"changed settings")
        return self.rows.get(key)

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.change_settings_on_close:
            self.settings_path.write_bytes(b"changed during close")
        if self.close_error is not None:
            raise self.close_error


class GfxEditorLayoutParallelTests(unittest.TestCase):
    def test_parallel_constants(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.LAYOUT_FRAMES, 65)
        self.assertEqual(check.DOCUMENT_FRAMES, 40)
        self.assertEqual(check.CLOSE_FRAMES, 40)
        self.assertEqual(check.MUTATION_FRAMES, 65)
        self.assertEqual(check.SWITCH_FRAMES, 40)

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
        ambient.update({
            "GX_GFX_PRESET_LOAD": "/ambient/preset.json",
            "GX_T_HDRDUMP": "1",
            "GX_PASS_DUMP": "/ambient/pass.dump",
            "GX_UI_LEVEL": "expert",
            "GX_SCRIPT_STATE": "/ambient/state.json",
        })
        extra_prefixes = (
            "GX_LOG_", "GX_HDRDUMP_", "GX_DEBUG_", "GX_THEME_", "GX_SKY_",
            "GX_WAVETABLE_", "GX_SYNTH_", "GX_BG_", "GX_PHYSICS_",
            "GX_TEXTWRITER_", "GX_CUBEMAP_",
        )
        raw = dict(ambient)
        check.strip_scenario_hooks(raw)
        for key in list(raw):
            if key in check.SCENARIO_HOOK_KEYS or key.startswith(extra_prefixes):
                self.fail(f"extra hook survived direct strip: {key}")
            if key.startswith("GX_") and key.endswith("_DUMP"):
                self.fail(f"dump suffix survived direct strip: {key}")
        self.assertEqual(raw["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertEqual(raw["GX_T_AMBIENT_HOOK"], ambient["GX_T_AMBIENT_HOOK"])
        self.assertEqual(raw["GX_AI_INPUT"], ambient["GX_AI_INPUT"])
        with mock.patch.dict(os.environ, ambient, clear=True):
            environment = check.scenario_env({
                "GX_FRAMES": "65",
                "GX_UI_SCALE": "1.00",
                "GX_UI_LEVEL": "advanced",
                "GX_GFX_LAYOUT_TRACE": "1",
                "GX_HDRDUMP_FRAME": "29",
                "GX_RAW_OUTPUT": "1",
            })
            self.assertEqual(
                os.environ["GX_SETTINGS_PATH"], "/ambient/settings.json")
        for key in (*AMBIENT_PREFIX_HOOKS, *check.SCENARIO_HOOK_KEYS,
                    "GX_PASS_DUMP", "GX_GFX_PRESET_LOAD", "GX_T_HDRDUMP"):
            if key in ("GX_HDRDUMP_FRAME", "GX_RAW_OUTPUT"):
                continue
            self.assertNotIn(key, environment, key)
        self.assertEqual(environment["DISPLAY"], ":1")
        self.assertEqual(environment["GX_AUDIT_WINDOW"], "hidden")
        self.assertEqual(environment["GX_NO_SETTINGS_SAVE"], "1")
        self.assertEqual(environment["GX_SKIP_TESTS"], "1")
        self.assertEqual(environment["GX_DOCK_DISABLE"], "1")
        self.assertEqual(environment["GX_SCRIPT_STATE"], "0")
        self.assertEqual(environment["GX_FRAMES"], "65")
        self.assertEqual(environment["GX_UI_SCALE"], "1.00")
        self.assertEqual(environment["GX_UI_LEVEL"], "advanced")
        self.assertEqual(environment["GX_GFX_LAYOUT_TRACE"], "1")
        self.assertEqual(environment["GX_HDRDUMP_FRAME"], "29")
        self.assertEqual(environment["GX_RAW_OUTPUT"], "1")
        self.assertEqual(
            environment["GX_SETTINGS_PATH"], "/ambient/settings.json")

    def test_main_success_submits_and_validates_in_order(self):
        events = []
        pools = []
        rows = layout_rows()
        real_require = check.require

        def recording_require(condition, message):
            events.append(("require", message))
            return real_require(condition, message)

        def factory(*args, **kwargs):
            pool = LayoutSuccessPool(events, rows=rows)
            pools.append(pool)
            return pool

        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "settings.json"
            settings.write_bytes(b"original settings")
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch.object(check, "SETTINGS", settings):
                with mock.patch.object(
                        check, "BIN", mock.Mock(
                            is_file=mock.Mock(return_value=True))):
                    with mock.patch.object(
                            check, "ScenarioPool", side_effect=factory):
                        with mock.patch.object(
                                check, "require",
                                side_effect=recording_require):
                            with contextlib.redirect_stdout(stdout):
                                with contextlib.redirect_stderr(stderr):
                                    code = check.main()
            self.assertEqual(settings.read_bytes(), b"original settings")
        self.assertEqual(code, 0)
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(len(pools), 1)
        pool = pools[0]
        self.assertEqual(pool.order, list(EXPECTED_TASK_ORDER))
        self.assertEqual(pool.closed, [False])
        result_order = [event[1] for event in events
                        if isinstance(event, tuple) and event[0] == "result"]
        self.assertEqual(result_order, list(EXPECTED_TASK_ORDER))
        submit_indices = [index for index, event in enumerate(events)
                          if isinstance(event, tuple)
                          and event[0] == "submit"]
        result_indices = [index for index, event in enumerate(events)
                          if isinstance(event, tuple)
                          and event[0] == "result"]
        self.assertLess(max(submit_indices), min(result_indices))
        require_indices = [index for index, event in enumerate(events)
                           if isinstance(event, tuple)
                           and event[0] == "require"]
        close_index = next(index for index, event in enumerate(events)
                           if isinstance(event, tuple)
                           and event[0] == "close")
        self.assertTrue(require_indices)
        self.assertLess(max(require_indices), close_index)
        expected_tasks = {
            "1024-125": (check.run,
                         ("1024-125", 1024, 768, "1.25", "advanced")),
            "1024-100": (check.run,
                         ("1024-100", 1024, 768, "1.00", "advanced")),
            "1024-150": (check.run,
                         ("1024-150", 1024, 768, "1.50", "advanced")),
            "1024-175-expert": (check.run,
                                ("1024-175-expert", 1024, 768, "1.75",
                                 "expert")),
            "asset-1024-100": (check.check_asset_grid,
                               ("asset-1024-100", 1024, 768, "1.00")),
            "asset-1024-175": (check.check_asset_grid,
                               ("asset-1024-175", 1024, 768, "1.75")),
            "preset-1024-100": (check.check_preset_picker,
                                ("preset-1024-100", 1024, 768, "1.00")),
            "preset-1024-175": (check.check_preset_picker,
                                ("preset-1024-175", 1024, 768, "1.75")),
            "preset-document": (check.check_preset_document,
                                ("preset-document",)),
            "preset-close-dirty": (check.check_preset_close,
                                   ("preset-close-dirty",)),
            "preset-close-camera": (
                check.check_preset_mutation,
                ("preset-close-camera", {"GX_GFX_CAMERA_TEST": "1"},
                 "GFX_CAMERA_TEST: added count=")),
            "preset-close-fog": (
                check.check_preset_mutation,
                ("preset-close-fog",
                 {"GX_GFX_PANEL_LABS": "0x8", "GX_GFX_FOG_TEST": "1"},
                 "GFX_FOG_TEST: visible defaults set")),
            "preset-close-feature": (
                check.check_preset_mutation,
                ("preset-close-feature",
                 {"GX_GFX_PANEL_LABS": "0x20", "GX_GFX_FEATURE_TEST": "1"},
                 "GFX_FEATURE_TEST: toggled bloom")),
            "preset-switch-dirty": (check.check_preset_switch,
                                    ("preset-switch-dirty", True)),
            "preset-switch-clean": (check.check_preset_switch,
                                    ("preset-switch-clean", False)),
            "1600-125": (check.run,
                         ("1600-125", 1600, 900, "1.25", "advanced")),
        }
        for key, (function, expected_args) in expected_tasks.items():
            task_function, args, kwargs = pool.submitted[key]
            self.assertIs(task_function, function)
            self.assertEqual(tuple(args), expected_args)
            self.assertEqual(kwargs, {})
        output = stdout.getvalue()
        self.assertEqual(
            output,
            "GFX_EDITOR_LAYOUT_CHECK: PASS scene/preset/lab rows fit at "
            "1024/1600 and 100/125/150/175% scale; the 1024 footer is "
            "condensed; asset paths ellipsize, preset picker rows fit, preset "
            "dirty state clears on load and dirty close prompts\n")

    def test_main_task_failure_and_validation_failure_cancel_pool(self):
        for name, configure, message in (
            ("task", {"fail_key": "1024-100"},
             "GFX_EDITOR_LAYOUT_CHECK: FAIL — injected layout failure"),
            ("validation",
             {"rows": {**layout_rows(), "1024-125": {
                 **layout_rows()["1024-125"], "footer": 0}}},
             "GFX_EDITOR_LAYOUT_CHECK: FAIL — "
             "1024-125: footer mode 0 is not minimal"),
        ):
            with self.subTest(name=name):
                events = []
                pools = []

                def factory(*args, **kwargs):
                    pool = LayoutSuccessPool(events, **configure)
                    pools.append(pool)
                    return pool

                with tempfile.TemporaryDirectory() as directory:
                    settings = Path(directory) / "settings.json"
                    settings.write_bytes(b"original settings")
                    stdout = io.StringIO()
                    stderr = io.StringIO()
                    with mock.patch.object(check, "SETTINGS", settings):
                        with mock.patch.object(
                                check, "BIN", mock.Mock(
                                    is_file=mock.Mock(return_value=True))):
                            with mock.patch.object(
                                    check, "ScenarioPool",
                                    side_effect=factory):
                                with contextlib.redirect_stdout(stdout):
                                    with contextlib.redirect_stderr(stderr):
                                        code = check.main()
                self.assertEqual(code, 1)
                self.assertEqual(stdout.getvalue(), "")
                self.assertIn(message, stderr.getvalue())
                self.assertEqual(pools[0].order, list(EXPECTED_TASK_ORDER))
                self.assertEqual(pools[0].closed, [True])
                self.assertEqual(events[-1], ("close", True))

    def test_main_settings_guard_and_cleanup_errors(self):
        for name, configure, message in (
            ("settings_change", {"change_settings_key": "asset-1024-100"},
             "GFX_EDITOR_LAYOUT_CHECK: FAIL — "
             "resources/settings.json changed"),
            ("settings_change_on_close",
             {"change_settings_on_close": True},
             "GFX_EDITOR_LAYOUT_CHECK: FAIL — "
             "resources/settings.json changed"),
            ("close_error", {"close_error": OSError("close failed")},
             "GFX_EDITOR_LAYOUT_CHECK: FAIL — close failed"),
            ("empty_close_error", {"close_error": OSError()},
             "GFX_EDITOR_LAYOUT_CHECK: FAIL — OSError"),
        ):
            with self.subTest(name=name):
                events = []
                pools = []

                def factory(*args, **kwargs):
                    pool = LayoutSuccessPool(events, **configure)
                    if "settings_path" in kwargs:
                        raise AssertionError("unexpected settings kwargs")
                    pool.settings_path = settings
                    pools.append(pool)
                    return pool

                with tempfile.TemporaryDirectory() as directory:
                    settings = Path(directory) / "settings.json"
                    settings.write_bytes(b"original settings")
                    stdout = io.StringIO()
                    stderr = io.StringIO()
                    with mock.patch.object(check, "SETTINGS", settings):
                        with mock.patch.object(
                                check, "BIN", mock.Mock(
                                    is_file=mock.Mock(return_value=True))):
                            with mock.patch.object(
                                    check, "ScenarioPool",
                                    side_effect=factory):
                                with contextlib.redirect_stdout(stdout):
                                    with contextlib.redirect_stderr(stderr):
                                        code = check.main()
                self.assertEqual(code, 1)
                self.assertEqual(stdout.getvalue(), "")
                self.assertIn(message, stderr.getvalue())
                self.assertEqual(pools[0].closed, [False])
                self.assertEqual(events[-1], ("close", False))

    def test_main_cleanup_error_preserves_primary_failure(self):
        events = []
        pools = []

        def factory(*args, **kwargs):
            pool = LayoutSuccessPool(
                events, fail_key="1024-100",
                close_error=OSError("close failed"))
            pools.append(pool)
            return pool

        stderr = io.StringIO()
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "settings.json"
            settings.write_bytes(b"original settings")
            with mock.patch.object(check, "SETTINGS", settings):
                with mock.patch.object(
                        check, "BIN", mock.Mock(
                            is_file=mock.Mock(return_value=True))):
                    with mock.patch.object(
                            check, "ScenarioPool", side_effect=factory):
                        with contextlib.redirect_stderr(stderr):
                            with contextlib.redirect_stdout(stdout):
                                code = check.main()
        self.assertEqual(code, 1)
        self.assertIn(
            "GFX_EDITOR_LAYOUT_CHECK: FAIL — injected layout failure",
            stderr.getvalue())
        self.assertIn(
            "GFX_EDITOR_LAYOUT_CHECK: FAIL — close failed",
            stderr.getvalue())
        self.assertEqual(pools[0].closed, [True])

    def test_main_base_exception_with_cleanup_error(self):
        events = []

        def factory(*args, **kwargs):
            return LayoutSuccessPool(
                events, close_error=OSError("close failed"))

        stderr = io.StringIO()
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "settings.json"
            settings.write_bytes(b"original settings")
            with mock.patch.object(check, "SETTINGS", settings):
                with mock.patch.object(
                        check, "BIN", mock.Mock(
                            is_file=mock.Mock(return_value=True))):
                    with mock.patch.object(
                            check, "ScenarioPool", side_effect=factory):
                        with mock.patch.object(
                                check, "require",
                                side_effect=ValueError("first")):
                            with contextlib.redirect_stderr(stderr):
                                with contextlib.redirect_stdout(stdout):
                                    with self.assertRaisesRegex(
                                            ValueError, "first"):
                                        check.main()
        self.assertIn(
            "GFX_EDITOR_LAYOUT_CHECK: FAIL — close failed",
            stderr.getvalue())
        self.assertNotIn("GFX_EDITOR_LAYOUT_CHECK: PASS", stdout.getvalue())
        self.assertEqual(events[-1], ("close", True))

    def test_main_interrupted_cleanup_still_snapshots_settings(self):
        events = []

        def factory(*args, **kwargs):
            return LayoutSuccessPool(
                events, close_error=KeyboardInterrupt("interrupted"))

        settings = mock.Mock()
        settings.exists.return_value = True
        settings.read_bytes.side_effect = [b"before", b"after"]
        stderr = io.StringIO()
        stdout = io.StringIO()
        with mock.patch.object(check, "SETTINGS", settings):
            with mock.patch.object(
                    check, "BIN", mock.Mock(
                        is_file=mock.Mock(return_value=True))):
                with mock.patch.object(
                        check, "ScenarioPool", side_effect=factory):
                    with contextlib.redirect_stderr(stderr):
                        with contextlib.redirect_stdout(stdout):
                            with self.assertRaisesRegex(
                                    KeyboardInterrupt, "interrupted"):
                                check.main()
        self.assertEqual(settings.read_bytes.call_count, 2)
        self.assertEqual(events[-1], ("close", False))
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(stdout.getvalue(), "")

    def test_gate_source_manifest_matches_contract(self):
        source = (check.ROOT / "scripts" /
                  "gfx_editor_layout_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("run_frames", "run", '"GX_FRAMES": str(frames),',
             '"GX_FRAMES": str(frames + 1),'),
            ("grid_timeout", "check_asset_grid", "timeout=120",
             "timeout=121"),
            ("picker_flag", "check_preset_picker",
             '"GX_GFX_PRESET_PICKER": "1"', '"GX_GFX_PRESET_PICKER": "0"'),
            ("document_load", "check_preset_document",
             '"GX_GFX_PRESET_LOAD": "resources/tools/gfx_showcase.json"',
             '"GX_GFX_PRESET_LOAD": "resources/tools/other.json"'),
            ("close_flag", "check_preset_close",
             '"GX_GFX_PRESET_CLOSE": "1"', '"GX_GFX_PRESET_CLOSE": "0"'),
            ("mutation_close", "check_preset_mutation",
             '"GX_EDITOR_CLOSE": "1"', '"GX_EDITOR_CLOSE": "0"'),
            ("switch_suite", "check_preset_switch",
             '"GX_EDITOR_SUITE_SWITCH": "Sky"',
             '"GX_EDITOR_SUITE_SWITCH": "Title"'),
            ("main_task_arg", "main", '"GX_GFX_PANEL_LABS": "0x8"',
             '"GX_GFX_PANEL_LABS": "0x10"'),
            ("script_state", "scenario_env", '"GX_SCRIPT_STATE": "0",',
             '"GX_SCRIPT_STATE": "1",'),
            ("cubemap_prefix", None,
             '"GX_BG_", "GX_CUBEMAP_", "GX_DEBUG_"',
             '"GX_BG_", "GX_DEBUG_"'),
            ("cleanup_empty_message", "main",
             "message = str(error) or type(error).__name__",
             "message = str(error)"),
            ("cleanup_failure_truthiness", "main",
             "if failure is not None:", "if failure:"),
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
