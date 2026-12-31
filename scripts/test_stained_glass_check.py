#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the backlit stained-glass gate: panel/material
#   slot wiring, ROI comparison bounds and GLB regeneration.
"""Unit tests for the backlit stained-glass panel gate."""

import ast
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np

import audit_common as audit
import gen_stained_glass_panel as panel
import stained_glass_check as check


EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_RUN_TESTS",
    "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_T_HDRDUMP", "GX_EDITOR_HOST",
    "GX_AI_INPUT", "GX_GFX_PRESET_LOAD", "GX_TOOLS_OPEN",
    "GX_BG_TEST_EDIT", "GX_SKY_TEST_SAVE", "GX_SYNTH_TEST_SAVE",
    "GX_TEXTWRITER_TEST_EDIT", "GX_LOG_FILE", "GX_LOG_CONSOLE",
    "GX_HDRDUMP_FRAME", "GX_HDRDUMP_PATH", "GX_DEBUG_CRASH_TEST",
    "GX_CUBEMAP_HDR_PREFIX", "GX_CURSOR_TRACE", "GX_CURSOR_FAKE",
    "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_GLASS_TEST_MOVE", "GX_GTAO",
    "GX_PHYSICS_FREECAM", "GX_SCRIPT_STATE", "GX_SCRIPT_DIR",
    "GX_WAVETABLE_TEST_SAVE", "GX_THEME_SAVE", "GX_RUN_TESTS",
    "GX_SKIP_TESTS",
)
EXPECTED_CASE_ORDER = (
    "both", "off", "color", "normal", "none", "dark", "repeat")
EXPECTED_CASE_ARGS = (
    (check.COLOR, check.NORMAL, True, True),
    (check.COLOR, check.NORMAL, True, False),
    (check.COLOR, None, True, True),
    (None, check.NORMAL, True, True),
    (None, None, True, True),
    (check.COLOR, check.NORMAL, False, True),
    (check.COLOR, check.NORMAL, True, True),
)
EXPECTED_PASS_LINE = (
    "STAINED_GLASS_CHECK: PASS transmission=7200 px(roi) "
    "color=5040 px(roi) normal=1020 px(roi) "
    "both-vs-color=7200 px(roi) both-vs-normal=7200 px(roi) "
    "backlight=15200 px repeat exact\n")
EXPECTED_GATE_SOURCE_DIGEST = (
    "e3a4d640feb7bcc2004d2d1031a3d5abcb0438530979f74ac0fef4cac4b742d2")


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


def valid_capture_results():
    return {tag: f"image:{tag}" for tag in EXPECTED_CASE_ORDER}


def valid_case_images():
    shape = (200, 200, 3)
    none = np.zeros(shape, dtype=np.float32)
    both = none.copy()
    both[40:160, 70:130] = [100.0, 100.0, 100.0]
    off = none.copy()
    color = none.copy()
    color[40:124, 70:130] = [50.0, 50.0, 50.0]
    normal = none.copy()
    normal[40:57, 70:130] = [200.0, 200.0, 200.0]
    dark = none.copy()
    dark[0:40, :] = [10.0, 10.0, 10.0]
    return {
        "both": both,
        "off": off,
        "color": color,
        "normal": normal,
        "none": none,
        "dark": dark,
        "repeat": both.copy(),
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


def parse_glb(data):
    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67 or version != 2 or length != len(data):
        raise AssertionError("invalid GLB header")
    offset = 12
    document = None
    binary = b""
    while offset < length:
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        chunk = data[offset:offset + chunk_length]
        offset += chunk_length
        if chunk_type == 0x4E4F534A:
            document = json.loads(chunk.decode("utf-8"))
        elif chunk_type == 0x004E4942:
            binary = chunk
    if document is None:
        raise AssertionError("missing GLB JSON chunk")
    return document, binary


def accessor_values(document, binary, index, components):
    accessor = document["accessors"][index]
    view = document["bufferViews"][accessor["bufferView"]]
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    values = struct.unpack_from(
        "<%df" % (accessor["count"] * components), binary, start)
    return values


class StainedGlassFixtureTests(unittest.TestCase):
    def panel_entry(self, color, normal):
        document = check.fixture(color, normal)
        return document, document["models"][0]

    def test_both_maps_use_albedo_emission_and_normal_slots(self):
        document, entry = self.panel_entry(check.COLOR, check.NORMAL)
        self.assertEqual(document["textures"],
                         [{"path": check.COLOR}, {"path": check.NORMAL}])
        self.assertEqual(entry["textureID"][:3], [0, 0, 1])
        self.assertEqual(entry["texturePurpose"][:3], [0, 5, 2])
        self.assertEqual(entry["params"]["emissiveFactor"], 0.0)
        self.assertIs(entry["params"]["hasNormalMap"], True)
        self.assertIs(entry["params"]["enableRefraction"], True)
        self.assertIs(entry["params"]["enableBlending"], True)
        self.assertIs(entry["params"]["colorTransmission"], True)
        self.assertEqual(entry["params"]["transmissionTintStrength"], 1.0)
        self.assertEqual(entry["params"]["rotation"], [0.0, 180.0, 0.0])

    def test_color_only_has_no_normal_slot(self):
        document, entry = self.panel_entry(check.COLOR, None)
        self.assertEqual(document["textures"], [{"path": check.COLOR}])
        self.assertEqual(entry["textureID"][:3], [0, 0, -1])
        self.assertIs(entry["params"]["hasNormalMap"], False)

    def test_normal_only_has_no_color_or_emission_slot(self):
        document, entry = self.panel_entry(None, check.NORMAL)
        self.assertEqual(document["textures"], [{"path": check.NORMAL}])
        self.assertEqual(entry["textureID"][:3], [-1, -1, 0])
        self.assertEqual(entry["texturePurpose"][2], 2)
        self.assertIs(entry["params"]["hasNormalMap"], True)

    def test_no_maps_are_fully_disabled(self):
        document, entry = self.panel_entry(None, None)
        self.assertEqual(document["textures"], [])
        self.assertEqual(entry["textureID"], [-1] * 8)
        self.assertEqual(entry["texturePurpose"], [-1] * 8)

    def test_backlight_and_pattern_are_behind_the_panel(self):
        document = check.fixture(check.COLOR, check.NORMAL)
        self.assertEqual(len(document["models"]), 5)
        backlight = document["models"][1]
        self.assertEqual(backlight["name"], "Backlight")
        self.assertEqual(backlight["params"]["emissiveFactor"], 1.0)
        self.assertGreater(backlight["params"]["pos"][2], 0.0)
        self.assertGreater(backlight["params"]["scale"][0], 1.6)
        names = [model["name"] for model in document["models"]]
        self.assertEqual(names[2:], ["Backdrop0", "Backdrop1", "Backdrop2"])
        for backdrop in document["models"][2:]:
            self.assertEqual(backdrop["params"]["emissiveFactor"], 1.0)
            self.assertGreater(backdrop["params"]["pos"][2], 0.0)
        off = check.fixture(check.COLOR, check.NORMAL, False)
        self.assertEqual(len(off["models"]), 1)

    def test_transmission_can_be_disabled(self):
        document = check.fixture(check.COLOR, check.NORMAL,
                                 transmission=False)
        panel = document["models"][0]
        self.assertIs(panel["params"]["colorTransmission"], False)
        self.assertEqual(panel["params"]["transmissionTintStrength"], 1.0)

    def test_source_wiring_is_present(self):
        check.source_checks()

    def test_shadow_and_temporal_effects_stay_off(self):
        document = check.fixture(check.COLOR, check.NORMAL)
        for key in ("ENABLE_SHADOWS", "ENABLE_POINT_SHADOWS", "ENABLE_SSR",
                    "ENABLE_TAA", "ENABLE_SSAO", "ENABLE_BLOOM"):
            self.assertIs(document["state"][key], False)
        self.assertIs(document["state"]["ENABLE_LIGHTING_SPECULAR"], True)


class StainedGlassMetricTests(unittest.TestCase):
    def test_roi_counts_only_inside_the_panel(self):
        base = np.zeros((40, 40, 3), dtype=np.float32)
        changed = base.copy()
        changed[10:20, 16:24] = 20.0
        metrics = check.compare(changed, base)
        self.assertEqual(metrics["changed_2"], 80)
        self.assertEqual(metrics["changed_roi"], 80)
        outside = base.copy()
        outside[0:4, 0:4] = 20.0
        metrics = check.compare(outside, base)
        self.assertEqual(metrics["changed_2"], 16)
        self.assertEqual(metrics["changed_roi"], 0)
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_change("roi", metrics, 1, True)

    def test_exact_repeat_and_shape_guard(self):
        image = np.zeros((32, 32, 3), dtype=np.float32)
        check.require_exact("repeat", check.compare(image, image.copy()))
        changed = image.copy()
        changed[0, 0, 0] = 1.0
        with self.assertRaisesRegex(RuntimeError, "not exact"):
            check.require_exact("repeat", check.compare(changed, image))
        with self.assertRaisesRegex(RuntimeError, "size mismatch"):
            check.compare(np.zeros((8, 8, 3), dtype=np.float32),
                          np.zeros((9, 8, 3), dtype=np.float32))


class StainedGlassPanelTests(unittest.TestCase):
    def test_panel_matches_checked_in_bytes_and_contract(self):
        path = audit.ROOT / check.PANEL
        data = path.read_bytes()
        self.assertEqual(data, panel.encode(*panel.build()))
        document, binary = parse_glb(data)
        material = document["materials"][0]
        self.assertEqual(material["name"], "StainedGlass")
        self.assertIs(material["doubleSided"], True)
        primitive = document["meshes"][0]["primitives"][0]
        self.assertEqual(primitive["attributes"], {
            "POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2, "TANGENT": 3})
        self.assertEqual(document["accessors"][0]["count"], 4)
        self.assertEqual(document["accessors"][4]["count"], 6)
        positions = accessor_values(document, binary, 0, 3)
        texcoords = accessor_values(document, binary, 2, 2)
        self.assertAlmostEqual(min(positions[1::3]), 0.0)
        self.assertAlmostEqual(max(positions[1::3]), panel.HEIGHT, places=5)
        self.assertAlmostEqual(min(texcoords[0::2]), 0.0)
        self.assertAlmostEqual(max(texcoords[0::2]), 1.0)
        self.assertAlmostEqual(min(texcoords[1::2]), 0.0)
        self.assertAlmostEqual(max(texcoords[1::2]), 1.0)

    def test_panel_save_is_byte_stable(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-stained-glass-", dir="/tmp/opencode") as temporary:
            target = panel.save(Path(temporary) / "panel.glb")
            self.assertEqual(target.read_bytes(),
                             (audit.ROOT / check.PANEL).read_bytes())


class StainedGlassParallelTests(unittest.TestCase):
    def test_parallel_constants_manifest_and_capture_cases(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        self.assertEqual(
            check.CAPTURE_CASES,
            tuple(
                (tag, *args)
                for tag, args in zip(EXPECTED_CASE_ORDER, EXPECTED_CASE_ARGS)))
        manifest = (
            check.audit.ROOT / "scripts" / "fixtures" /
            "check_cpu_tests.txt").read_text().splitlines()
        self.assertIn(
            "python3 -m unittest discover -s scripts -p "
            "test_stained_glass_check.py", manifest)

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
        overrides = {
            "GX_FIXED_DT": "0.0166666667",
            "GX_GFX_PRESET_LOAD": "/preset.json",
            "GX_DOCK_TRACE": "1",
            "GX_AI_INPUT": "0.2 key 295 1",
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

    def test_capture_uses_isolated_env_exact_run_args_and_crop(self):
        document = {"name": "preset", "models": []}
        ambient = {
            "GX_SCRIPT_STATE": "/ambient/state.json",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_RUN_TESTS": "1",
            "GX_SKIP_TESTS": "0",
            "GX_RAW_OUTPUT": "1",
            "GX_GTAO": "1",
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run = root / "run"
            run.mkdir()
            binary = root / "gX_build"
            image = np.arange(12 * 16 * 3, dtype=np.float32).reshape(12, 16, 3)
            log = "\x1b[32mGFX_DOCK: probe viewport=(2,3,5,4)\x1b[0m\n"
            with mock.patch.dict(os.environ, ambient, clear=True):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene",
                        return_value=SimpleNamespace(stdout=log)
                ) as scene:
                    with mock.patch.object(
                            check.audit, "newest_shot",
                            return_value=root / "shot.png") as newest:
                        with mock.patch.object(
                                check.audit, "load_rgb",
                                return_value=image) as load:
                            with mock.patch.object(
                                    check.audit, "dock_viewport",
                                    return_value=(2, 3, 5, 4)) as dock:
                                cropped = check.capture(
                                    run, "both", document, binary)
                self.assertEqual(dict(os.environ), before)
            self.assertTrue((run / "both").is_dir())
            self.assertEqual(
                json.loads((run / "both.json").read_text()), document)
            self.assertEqual(
                (run / "both" / "renderer.log").read_text(),
                "GFX_DOCK: probe viewport=(2,3,5,4)\n")
            newest.assert_called_once_with(run / "both")
            load.assert_called_once_with(root / "shot.png")
            dock.assert_called_once_with(
                "GFX_DOCK: probe viewport=(2,3,5,4)\n", 16, 12)
            self.assertTrue(np.array_equal(
                cropped, image[3:7, 2:7]))
            args, kwargs = scene.call_args
            self.assertEqual(args[0], "--gfx")
            env = args[1]
            self.assertIsInstance(env, check.audit.SceneEnvironment)
            self.assertEqual(env["GX_FIXED_DT"], "0.0166666667")
            self.assertEqual(
                env["GX_GFX_PRESET_LOAD"], str(run / "both.json"))
            self.assertEqual(env["GX_DOCK_TRACE"], "1")
            self.assertEqual(env["GX_AI_INPUT"], "0.2 key 295 1")
            self.assertEqual(env["GX_NO_SETTINGS_SAVE"], "1")
            self.assertEqual(env["GX_SCRIPT_STATE"], "0")
            self.assertEqual(env["GX_SKIP_TESTS"], "1")
            for key in ("GX_LOG_FILE", "GX_RUN_TESTS", "GX_RAW_OUTPUT",
                        "GX_GTAO"):
                self.assertNotIn(key, env)
            self.assertEqual(kwargs, {
                "binary": binary,
                "width": check.WIDTH,
                "height": check.HEIGHT,
                "frames": check.FRAME + 1,
                "shot_frame": check.FRAME,
                "screenshot_dir": run / "both",
                "timeout": 180,
                "check": True,
                "extra_args": ("--gfx-editor",),
            })

    def test_capture_gl_error_variants_and_missing_shot(self):
        for label, log in (
            ("debug", "GL_DEBUG [HIGH] bad GL_INVALID_OPERATION\n"),
            ("token", "error GL_INVALID_OPERATION here\n"),
            ("hex", "error code 0x502 here\n"),
        ):
            with self.subTest(label=label):
                with tempfile.TemporaryDirectory() as temporary:
                    run = Path(temporary) / "run"
                    run.mkdir()
                    with mock.patch.object(
                            check.audit, "run_scene",
                            return_value=SimpleNamespace(stdout=log)):
                        with self.assertRaisesRegex(
                                RuntimeError,
                                r"both: 1 GL error line\(s\):"):
                            check.capture(run, "both", {}, Path("/bin/true"))
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(stdout="clean log\n")):
                with mock.patch.object(
                        check.audit, "newest_shot", return_value=None):
                    with self.assertRaisesRegex(
                            RuntimeError, "both: no screenshot"):
                        check.capture(run, "both", {}, Path("/bin/true"))

    def test_capture_cases_submits_exact_order_fixtures_and_results(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            binary = Path(temporary) / "gX_build"
            expected_documents = [
                check.fixture(*args) for args in EXPECTED_CASE_ARGS]
            events = []
            pool = FakePool(events)
            with mock.patch.object(
                    check, "fixture", wraps=check.fixture) as fixture:
                with mock.patch.object(
                        check, "ScenarioPool", return_value=pool):
                    cases = check.capture_cases(run, binary)
                self.assertEqual(
                    fixture.call_args_list,
                    [mock.call(*args) for args in EXPECTED_CASE_ARGS])
        self.assertEqual(
            [submission[0] for submission in pool.submissions],
            list(EXPECTED_CASE_ORDER))
        for index, (key, function, args, kwargs) in enumerate(
                pool.submissions):
            self.assertEqual(key, EXPECTED_CASE_ORDER[index])
            self.assertIs(function, check.capture)
            self.assertEqual(
                args, (run, key, expected_documents[index], binary))
            self.assertEqual(kwargs, {})
        self.assertEqual(pool.result_keys, list(EXPECTED_CASE_ORDER))
        self.assertEqual(
            cases, {tag: f"image:{tag}" for tag in EXPECTED_CASE_ORDER})
        submit_indices = [
            index for index, event in enumerate(events)
            if event[0] == "submit"]
        result_indices = [
            index for index, event in enumerate(events)
            if event[0] == "result"]
        self.assertLess(max(submit_indices), min(result_indices))
        self.assertEqual(events[-1], ("close", False))
        self.assertEqual(pool.closed, [False])

    def test_capture_cases_failure_and_cleanup_error_semantics(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            binary = Path(temporary) / "gX_build"
            results = valid_capture_results()
            results["color"] = RuntimeError("injected capture failure")
            events = []
            pool = FakePool(events, results=results)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected capture failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["both", "off", "color"])
            self.assertEqual(pool.closed, [True])
            self.assertEqual(events[-1], ("close", True))
            events = []
            pool = FakePool(events, submit_error="color")
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected submit failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                ["both", "off"])
            self.assertEqual(
                pool.result_keys, ["both", "off"])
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
                            check.capture_cases(run, binary)
                    self.assertEqual(str(caught.exception), message)
                    self.assertEqual(pool.closed, [False])
                    self.assertEqual(events[-1], ("close", False))
            results = valid_capture_results()
            results["both"] = RuntimeError("injected primary failure")
            events = []
            pool = FakePool(
                events, results=results, close_error=OSError("close failed"))
            stderr = io.StringIO()
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaisesRegex(
                            RuntimeError, "injected primary failure"):
                        check.capture_cases(run, binary)
            self.assertEqual(
                stderr.getvalue(),
                "STAINED_GLASS_CHECK: FAIL — close failed\n")
            self.assertEqual(pool.closed, [True])
            events = []
            results = valid_capture_results()
            results["both"] = KeyboardInterrupt("interrupted")
            pool = FakePool(events, results=results)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaises(KeyboardInterrupt):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.closed, [True])
            events = []
            pool = FakePool(
                events, close_error=KeyboardInterrupt("interrupted"))
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaises(KeyboardInterrupt):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.closed, [False])

    def test_capture_cases_preserves_earlier_capture_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            binary = Path(temporary) / "gX_build"
            real_fixture = check.fixture
            calls = []

            def fake_fixture(*args):
                calls.append(args)
                if args == (check.COLOR, check.NORMAL, True, False):
                    raise RuntimeError("injected off fixture failure")
                return real_fixture(*args)

            results = valid_capture_results()
            results["both"] = RuntimeError("injected both failure")
            events = []
            pool = FakePool(events, results=results)
            with mock.patch.object(
                    check, "fixture", side_effect=fake_fixture):
                with mock.patch.object(
                        check, "ScenarioPool", return_value=pool):
                    with self.assertRaisesRegex(
                            RuntimeError, "injected both failure"):
                        check.capture_cases(run, binary)
            self.assertEqual(len(calls), 2)
            self.assertEqual(pool.result_keys, ["both"])
            self.assertEqual(pool.closed, [True])
            self.assertEqual(events[-1], ("close", True))
            calls.clear()
            events = []
            pool = FakePool(events)
            with mock.patch.object(
                    check, "fixture", side_effect=fake_fixture):
                with mock.patch.object(
                        check, "ScenarioPool", return_value=pool):
                    with self.assertRaisesRegex(
                            RuntimeError, "injected off fixture failure"):
                        check.capture_cases(run, binary)
            self.assertEqual(len(calls), 2)
            self.assertEqual(pool.result_keys, ["both"])
            self.assertEqual(pool.closed, [True])
            results = valid_capture_results()
            results["both"] = RuntimeError("injected both failure")
            events = []
            pool = FakePool(events, results=results, submit_error="off")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected both failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(
                [submission[0] for submission in pool.submissions], ["both"])
            self.assertEqual(pool.result_keys, ["both"])
            self.assertEqual(pool.closed, [True])
            events = []
            pool = FakePool(events, submit_error="off")
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected submit failure"):
                    check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, ["both"])
            self.assertEqual(pool.closed, [True])

    def test_capture_cases_fixture_or_submit_interrupt_is_immediate(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            binary = Path(temporary) / "gX_build"
            real_fixture = check.fixture

            def interrupting_fixture(*args):
                if args == (check.COLOR, check.NORMAL, True, False):
                    raise KeyboardInterrupt("fixture interrupt")
                return real_fixture(*args)

            results = valid_capture_results()
            results["both"] = RuntimeError("injected both failure")
            events = []
            pool = FakePool(events, results=results)
            with mock.patch.object(
                    check, "fixture", side_effect=interrupting_fixture):
                with mock.patch.object(
                        check, "ScenarioPool", return_value=pool):
                    with self.assertRaisesRegex(
                            KeyboardInterrupt, "fixture interrupt"):
                        check.capture_cases(run, binary)
            self.assertEqual(pool.result_keys, [])
            self.assertEqual(pool.closed, [True])
            self.assertEqual(events[-1], ("close", True))

            class InterruptPool(FakePool):
                def submit(self, key, function, *args, **kwargs):
                    if key == "off":
                        self.events.append(("submit-error", key))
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
            self.assertEqual(events[-1], ("close", True))

    def test_checks_success_metrics_report_and_output(self):
        cases = valid_case_images()
        expected = {
            "transmission_off_vs_both": check.compare(
                cases["off"], cases["both"]),
            "color_vs_none": check.compare(
                cases["color"], cases["none"]),
            "normal_vs_none": check.compare(
                cases["normal"], cases["none"]),
            "both_vs_color": check.compare(
                cases["both"], cases["color"]),
            "both_vs_normal": check.compare(
                cases["both"], cases["normal"]),
            "dark_vs_both": check.compare(
                cases["dark"], cases["both"]),
            "repeat": check.compare(
                cases["both"], cases["repeat"]),
        }
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "out"
            events = []

            def fake_source():
                events.append("source")

            def fake_capture(run, binary):
                events.append(("capture", run, binary))
                return cases

            stdout = io.StringIO()
            with mock.patch.object(
                    check, "source_checks", side_effect=fake_source):
                with mock.patch.object(
                        check, "capture_cases", side_effect=fake_capture):
                    with contextlib.redirect_stdout(stdout):
                        result = check.checks(out, Path("/fake/binary"))
            self.assertIsNone(result)
            self.assertEqual(stdout.getvalue(), EXPECTED_PASS_LINE)
            self.assertEqual(events[0], "source")
            self.assertEqual(events[1][0], "capture")
            self.assertEqual(events[1][1].parent, out)
            self.assertEqual(events[1][2], Path("/fake/binary"))
            runs = list(out.iterdir())
            self.assertEqual(len(runs), 1)
            self.assertTrue(runs[0].name.startswith("run_"))
            report = json.loads((runs[0] / "report.json").read_text())
            self.assertEqual(report, expected)

    def test_checks_validation_failures_retain_report(self):
        def set_dark_roi_only(cases):
            cases["dark"] = cases["both"].copy()
            cases["dark"][0:40, :] = [10.0, 10.0, 10.0]

        for label, mutate, expected in (
            ("transmission", lambda cases: cases.update(
                off=cases["both"].copy()),
             "transmission_off_vs_both: panel effect too small:"),
            ("color-vs-none", lambda cases: cases.update(
                color=cases["none"].copy()),
             "color_vs_none: panel effect too small:"),
            ("normal-vs-none", lambda cases: cases.update(
                normal=cases["none"].copy()),
             "normal_vs_none: panel effect too small:"),
            ("both-vs-color", lambda cases: cases.update(
                color=cases["both"].copy()),
             "both_vs_color: panel effect too small:"),
            ("both-vs-normal", lambda cases: cases.update(
                normal=cases["both"].copy()),
             "both_vs_normal: panel effect too small:"),
            ("dark-full", lambda cases: cases.update(
                dark=cases["both"].copy()),
             "dark_vs_both: panel effect too small:"),
            ("dark-roi", set_dark_roi_only,
             "dark_vs_both_roi: panel effect too small:"),
            ("repeat", lambda cases: cases["repeat"].__setitem__(
                (0, 0, 0), 1.0),
             "repeat: repeat is not exact:"),
        ):
            with self.subTest(label=label):
                cases = valid_case_images()
                mutate(cases)
                expected_metrics = {
                    "transmission_off_vs_both": check.compare(
                        cases["off"], cases["both"]),
                    "color_vs_none": check.compare(
                        cases["color"], cases["none"]),
                    "normal_vs_none": check.compare(
                        cases["normal"], cases["none"]),
                    "both_vs_color": check.compare(
                        cases["both"], cases["color"]),
                    "both_vs_normal": check.compare(
                        cases["both"], cases["normal"]),
                    "dark_vs_both": check.compare(
                        cases["dark"], cases["both"]),
                    "repeat": check.compare(
                        cases["both"], cases["repeat"]),
                }
                with tempfile.TemporaryDirectory() as temporary:
                    out = Path(temporary) / "out"
                    stdout = io.StringIO()
                    with mock.patch.object(check, "source_checks"):
                        with mock.patch.object(
                                check, "capture_cases", return_value=cases):
                            with contextlib.redirect_stdout(stdout):
                                with self.assertRaises(RuntimeError) as caught:
                                    check.checks(out, Path("/fake/binary"))
                    message = str(caught.exception)
                    self.assertIn(expected, message)
                    self.assertIn("; evidence retained at ", message)
                    self.assertEqual(stdout.getvalue(), "")
                    runs = list(out.iterdir())
                    self.assertEqual(len(runs), 1)
                    report_path = runs[0] / "report.json"
                    self.assertTrue(report_path.is_file())
                    self.assertEqual(
                        json.loads(report_path.read_text()),
                        expected_metrics)
                    self.assertTrue(
                        message.endswith(str(runs[0])))

    def test_checks_capture_and_report_write_failures(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "out"
            stdout = io.StringIO()
            with mock.patch.object(check, "source_checks"):
                with mock.patch.object(
                        check, "capture_cases",
                        side_effect=RuntimeError("injected capture failure")):
                    with contextlib.redirect_stdout(stdout):
                        with self.assertRaisesRegex(
                                RuntimeError, "injected capture failure"):
                            check.checks(out, Path("/fake/binary"))
            self.assertEqual(stdout.getvalue(), "")
            runs = list(out.iterdir())
            self.assertEqual(len(runs), 1)
            self.assertFalse((runs[0] / "report.json").exists())
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "out"
            cases = valid_case_images()
            with mock.patch.object(check, "source_checks"):
                with mock.patch.object(
                        check, "capture_cases", return_value=cases):
                    with mock.patch.object(
                            Path, "write_text",
                            side_effect=OSError("disk full")):
                        with self.assertRaisesRegex(OSError, "disk full"):
                            check.checks(out, Path("/fake/binary"))
            runs = list(out.iterdir())
            self.assertEqual(len(runs), 1)
            self.assertFalse((runs[0] / "report.json").exists())

    def test_main_missing_binary_errors_and_settings_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stdout = io.StringIO()
            stderr = io.StringIO()
            missing = root / "missing"
            out = root / "out"
            with mock.patch.object(
                    sys, "argv",
                    ["stained_glass_check.py", "--binary", str(missing),
                     "--out", str(out)]):
                with mock.patch.object(check, "checks") as checks:
                    with contextlib.redirect_stdout(stdout):
                        with contextlib.redirect_stderr(stderr):
                            code = check.main()
            self.assertEqual(code, 1)
            self.assertEqual(stdout.getvalue(), "")
            self.assertEqual(
                stderr.getvalue(),
                f"STAINED_GLASS_CHECK: missing binary {missing}\n")
            checks.assert_not_called()
            binary = root / "gX_build"
            binary.write_bytes(b"x")
            events = []

            @contextlib.contextmanager
            def fake_settings():
                events.append("settings-enter")
                try:
                    yield
                finally:
                    events.append("settings-exit")

            def fake_checks(path, selected):
                events.append(("checks", path, selected))

            with mock.patch.object(
                    sys, "argv",
                    ["stained_glass_check.py", "--binary", str(binary),
                     "--out", str(out)]):
                with mock.patch.object(
                        check.audit, "settings_preserved",
                        new=fake_settings):
                    with mock.patch.object(
                            check, "checks", side_effect=fake_checks):
                        with contextlib.redirect_stdout(io.StringIO()):
                            code = check.main()
            self.assertEqual(code, 0)
            self.assertEqual(events, [
                "settings-enter",
                ("checks", out.resolve(), binary.resolve()),
                "settings-exit",
            ])
            for failure in (RuntimeError("boom"), OSError("disk")):
                with self.subTest(failure=type(failure).__name__):
                    events.clear()
                    stderr = io.StringIO()
                    with mock.patch.object(
                            sys, "argv",
                            ["stained_glass_check.py", "--binary",
                             str(binary), "--out", str(out)]):
                        with mock.patch.object(
                                check.audit, "settings_preserved",
                                new=fake_settings):
                            with mock.patch.object(
                                    check, "checks", side_effect=failure):
                                with contextlib.redirect_stdout(io.StringIO()):
                                    with contextlib.redirect_stderr(stderr):
                                        code = check.main()
                    self.assertEqual(code, 1)
                    self.assertEqual(events, [
                        "settings-enter", "settings-exit"])
                    self.assertEqual(
                        stderr.getvalue(),
                        f"STAINED_GLASS_CHECK: FAIL — {failure}\n")

    def test_gate_source_manifest_matches_contract(self):
        source = (check.audit.ROOT / "scripts" /
                  "stained_glass_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("capture_scene", "capture", '"--gfx"', '"--title"'),
            ("capture_frames", "capture", "frames=FRAME + 1",
             "frames=FRAME"),
            ("capture_width", "capture", "width=WIDTH", "width=WIDTH - 1"),
            ("capture_height", "capture", "height=HEIGHT",
             "height=HEIGHT - 1"),
            ("capture_shot_frame", "capture", "shot_frame=FRAME",
             "shot_frame=FRAME + 1"),
            ("capture_timeout", "capture", "timeout=180", "timeout=181"),
            ("capture_check", "capture", "check=True", "check=False"),
            ("capture_editor", "capture", '("--gfx-editor",)',
             '("--editor",)'),
            ("capture_dt", "capture",
             '"GX_FIXED_DT": "0.0166666667"',
             '"GX_FIXED_DT": "0.0166666666"'),
            ("capture_ai", "capture",
             '"GX_AI_INPUT": "0.2 key 295 1"',
             '"GX_AI_INPUT": "0.2 key 295 0"'),
            ("capture_dock", "capture", '"GX_DOCK_TRACE": "1"',
             '"GX_DOCK_TRACE": "0"'),
            ("script_state", "scenario_env",
             '    environment["GX_SCRIPT_STATE"] = "0"',
             '    environment["GX_SCRIPT_STATE"] = "1"'),
            ("skip_tests", "scenario_env",
             '    environment["GX_SKIP_TESTS"] = "1"',
             '    environment["GX_SKIP_TESTS"] = "0"'),
            ("run_tests_key", None, ', "GX_RUN_TESTS",', ','),
            ("cursor_prefix", None,
             '"GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", '
             '"GX_GLASS_",',
             '"GX_BG_", "GX_CUBEMAP_", "GX_DEBUG_", "GX_GLASS_",'),
            ("module_key", "strip_scenario_hooks",
             '                or (key.startswith("GX_") '
             'and key.endswith("_DUMP"))):',
             '                ):'),
            ("close_cancel", "capture_cases",
             "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("cleanup_empty", "capture_cases",
             "message = str(error) or type(error).__name__",
             "message = str(error)"),
            ("source_check", "checks", "    source_checks()\n", "    pass\n"),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
            ("parallel_jobs", None, "PARALLEL_JOBS = 4", "PARALLEL_JOBS = 1"),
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
