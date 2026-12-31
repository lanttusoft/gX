#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: synthetic controls for the transparency center-sample and color checks,
#   plus display-free controls for parallel scheduling, isolation and cleanup.
import ast
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np

import transparency_check as check


EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_RUN_TESTS",
    "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_T_HDRDUMP", "GX_T_TRANSPARENCY_ONE",
    "GX_T_TRANSPARENCY_SWAP", "GX_T_BLEND_TRACE", "GX_T_BLEND_INHERIT",
    "GX_EDITOR_HOST", "GX_AI_INPUT", "GX_GFX_PRESET_LOAD",
    "GX_TOOLS_OPEN", "GX_BG_TEST_EDIT", "GX_SKY_TEST_SAVE",
    "GX_SYNTH_TEST_SAVE", "GX_TEXTWRITER_TEST_EDIT",
    "GX_LOG_FILE", "GX_LOG_CONSOLE", "GX_HDRDUMP_FRAME",
    "GX_HDRDUMP_PATH", "GX_DEBUG_CRASH_TEST", "GX_CUBEMAP_HDR_PREFIX",
    "GX_CURSOR_TRACE", "GX_CURSOR_FAKE",
    "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_GLASS_TEST_MOVE", "GX_GTAO",
    "GX_PHYSICS_FREECAM", "GX_SCRIPT_STATE", "GX_SCRIPT_DIR",
    "GX_WAVETABLE_TEST_SAVE", "GX_THEME_SAVE", "GX_RUN_TESTS",
    "GX_SKIP_TESTS",
)
EXPECTED_TASK_ORDER = (
    "front", "back", "both", "swap",
    "mirror_behind", "mirror_front", "mirror_both",
    "rotated_behind", "rotated_front", "rotated_both",
    "capacity_alone", "capacity_129", "blend_trace",
)
EXPECTED_RESULT_ORDER = EXPECTED_TASK_ORDER
EXPECTED_BLEND_FIELDS = {
    "label": "transparent", "enabled": "1", "src": "770", "dst": "1",
    "srcA": "771", "dstA": "0", "eq": "32778", "eqA": "32779",
}
PASS_LINE = (
    "TRANSPARENCY: PASS — overlay front=81/0 back=0/81 both=81/41 "
    "swap=41/81 transformed-sort\n")
EXPECTED_GATE_SOURCE_DIGEST = (
    "a0d6edc6de87563529702044b8e7b3b926628ed75008c083d9c9f9e5d93280d8")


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


def valid_sort_triplet():
    behind = np.broadcast_to(
        (0.2 + 0.01 * np.arange(20))[None, :, None], (20, 20, 3)).copy()
    front = np.broadcast_to(
        (0.2 + 0.01 * np.arange(20))[:, None, None], (20, 20, 3)).copy()
    both = front + 0.25 * behind
    return (
        behind.astype(np.float32),
        front.astype(np.float32),
        both.astype(np.float32),
    )


def valid_capacity_pair():
    alone = np.zeros((20, 20, 3), dtype=np.float32)
    alone[6:14, 6:14] = [0.1, 0.4, 1.0]
    return alone, alone.copy()


def expected_pane(position, scale, color, rotation=None):
    return {
        "path": "resources/model/primitive/cube.glb",
        "params": {
            "pos": position,
            "scale": scale,
            "rotation": rotation or [0, 0, 0],
            "textVisible": False,
            "usePBR": True,
            "doubleSided": True,
            "roughness": 1.0,
            "albedoTint": color,
            "emissiveColor": color,
            "emissiveFactor": 1.0,
            "enableBlending": True,
            "blendOpacity": 0.5,
            "enableReflections": False,
            "receiveSSR": False,
        },
    }


def valid_overlay_images():
    images = {}
    centers = {
        "front": [81.0, 0.0, 0.0],
        "back": [0.0, 81.0, 0.0],
        "both": [81.0, 41.0, 0.0],
        "swap": [41.0, 81.0, 0.0],
    }
    for name, color in centers.items():
        image = np.zeros((64, 64, 3), dtype=np.float32)
        image[28:36, 28:36] = color
        images[name] = image
    return (
        images["front"], images["back"], images["both"], images["swap"])


def valid_results():
    results = {
        "front": np.ones((20, 20, 3), dtype=np.float32),
        "back": np.full((20, 20, 3), 0.8, dtype=np.float32),
        "both": np.full((20, 20, 3), 0.6, dtype=np.float32),
        "swap": np.full((20, 20, 3), 0.4, dtype=np.float32),
    }
    for name in ("mirror", "rotated"):
        behind, front, both = valid_sort_triplet()
        results[f"{name}_behind"] = behind
        results[f"{name}_front"] = front
        results[f"{name}_both"] = both
    alone, crowded = valid_capacity_pair()
    results["capacity_alone"] = alone
    results["capacity_129"] = crowded
    results["blend_trace"] = dict(EXPECTED_BLEND_FIELDS)
    return results


class FakePool:
    def __init__(self, events=None, results=None, close_error=None,
                 submit_error=None):
        self.events = [] if events is None else events
        self.results = valid_results() if results is None else results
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


class TransparencyTests(unittest.TestCase):
    def test_capture_directory_ignores_previous_run_shots(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            stale = root / "transparency" / "front"
            stale.mkdir(parents=True)
            (stale / "gXss_stale.png").write_bytes(b"previous-run")
            run = root / "transparency" / "run_current"
            directory = check.capture_directory(run, "front")
            self.assertEqual(directory, run / "front")
            self.assertEqual(list(directory.iterdir()), [])

    def test_direct_invocation_uses_run_private_scratch(self):
        source = (Path(__file__).resolve().parent /
                  "transparency_check.py").read_text()
        self.assertIn('with audit.scratch_run("transparency", root=OUT) as run',
                      source)
        self.assertIn("front, back, both, swap = checks(run)", source)
        self.assertIn('directory = Path(run) / name', source)
        self.assertNotIn("directory = OUT / name", source)
        self.assertNotIn("gx-transparency-", source)

    def test_center_sample_averages_eight_by_eight(self):
        image = np.zeros((100, 100, 3), dtype=np.float32)
        image[46:54, 46:54] = 10.0
        value = check.center_rgb(image)
        self.assertAlmostEqual(float(value[0]), 10.0)

    def test_check_color_accepts_valid(self):
        check.check_color("ok", (80.0, 20.0, 0.0),
                          lambda r, g, b: r > 40 and g < 30 and b < 5)

    def test_check_color_rejects_invalid(self):
        with self.assertRaises(RuntimeError):
            check.check_color("bad", (80.0, 40.0, 0.0),
                              lambda r, g, b: r > 40 and g < 30 and b < 5)

    def test_sort_fixture_covers_mirror_and_rotation(self):
        red = check.sort_pane([0, 0, 1.0], [1.5, 1.5, 0.05], [255, 20, 20, 255])
        green = check.sort_pane([0, 0, 0.4], [-1.5, 1.5, 0.05],
                                [20, 255, 20, 255], [0.0, 45.0, 0.0])
        preset = check.sort_preset([1.8, 0.0, -6.0], [0.2, 0.0, 0.7], [red, green])
        self.assertEqual(len(preset["models"]), 2)
        self.assertTrue(all(model["params"]["doubleSided"] for model in preset["models"]))
        self.assertTrue(all(model["params"]["enableBlending"] for model in preset["models"]))
        self.assertLess(green["params"]["scale"][0], 0.0)
        self.assertNotEqual(green["params"]["rotation"], [0, 0, 0])

    def test_capacity_center_rejects_dropped_129th(self):
        alone = np.zeros((32, 32, 3), dtype=np.float32)
        alone[12:20, 12:20] = [0.1, 0.4, 1.0]
        expected, actual = check.check_capacity_images(
            "ok", alone, alone.copy())
        self.assertGreater(float(actual.max()), 0.5)
        self.assertEqual(expected.tolist(), actual.tolist())
        with self.assertRaises(RuntimeError):
            check.check_capacity_images(
                "dropped", alone, np.zeros_like(alone))
        tiny = np.zeros((7, 7, 3), dtype=np.float32)
        with self.assertRaisesRegex(
                RuntimeError, "tiny: capture too small"):
            check.check_capacity_images("tiny", tiny, tiny)

    #ai: GX-I251 — transparent sort workspace covers model heap capacity and
    #    the gate invokes the 129-model visible-color witness.
    def test_transparent_capacity_covers_model_heap(self):
        root = Path(__file__).resolve().parent.parent
        constants = (root / "src/renderer/gfx/constants.h").read_text()
        draw = (root / "src/renderer/gfx/draw.c").read_text()
        source = (root / "scripts/transparency_check.py").read_text()
        self.assertIn(
            "#define gX_GFX_MAX_TRANSPARENT        gX_GFX_MODELS_HEAP_MAX",
            constants)
        self.assertIn("transparentIndices[gX_GFX_MAX_TRANSPARENT]", draw)
        self.assertIn("transparentCount < gX_GFX_MAX_TRANSPARENT", draw)
        self.assertIn("for index in range(128)", source)
        self.assertIn('check_capacity_images(\n        "transparent 129th"',
                      source)
        self.assertIn("validate_capacity(scenarios, run)", source)

    def test_transparent_sort_uses_world_aabb_helper(self):
        draw = (Path(__file__).resolve().parent.parent /
                "src/renderer/gfx/draw.c").read_text()
        self.assertIn("gfx_transparent_nearest_distance2(&modelPtrs[mi], camPos)", draw)
        helper = draw[draw.index("gfx_transparent_nearest_distance2("):
                      draw.index("gX_RendererGFX_Draw_Transparent")]
        self.assertIn("gX_RendererGFX_Model_WorldMatrix(model)", helper)
        self.assertIn("corner < 8", helper)
        self.assertIn("mn[0] = fminf", helper)

    def test_parallel_constants_manifest_and_pool(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        manifest = (
            check.audit.ROOT / "scripts" / "fixtures" /
            "check_cpu_tests.txt").read_text().splitlines()
        self.assertIn(
            "python3 -m unittest discover -s scripts -p "
            "test_transparency_check.py", manifest)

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
            "GX_T_TRANSPARENCY_ONE": "front",
            "GX_T_BLEND_TRACE": "1",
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
        self.assertEqual(environment["GX_SKIP_TESTS"], "1")
        self.assertEqual(environment["GX_UI_LEVEL"], "advanced")
        self.assertEqual(environment["GX_EDITOR_DEFAULT_SCENE"], "0")
        self.assertEqual(environment["GX_AUDIT_WINDOW"], "hidden")
        self.assertEqual(environment["TZ"], "UTC")
        self.assertEqual(environment["LC_ALL"], "C")
        self.assertEqual(environment["LANG"], "C")

    def test_capture_uses_isolated_env_and_exact_run_args(self):
        ambient = {
            "GX_SCRIPT_STATE": "/ambient/state.json",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_T_HDRDUMP": "1",
            "GX_RAW_OUTPUT": "1",
            "GX_GTAO": "1",
            "GX_RUN_TESTS": "1",
            "GX_SKIP_TESTS": "0",
        }
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            sentinel = np.zeros((8, 8, 3), dtype=np.float32)
            with mock.patch.dict(os.environ, ambient, clear=True):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene",
                        return_value=SimpleNamespace(
                            returncode=0, stdout="log\n")) as scene:
                    with mock.patch.object(
                            check.audit, "newest_shot",
                            return_value=Path("shot.png")):
                        with mock.patch.object(
                                check.audit, "load_rgb",
                                return_value=sentinel) as load:
                            image = check.capture(
                                run, "front",
                                {"GX_T_TRANSPARENCY_ONE": "front"})
                self.assertEqual(dict(os.environ), before)
            self.assertIs(image, sentinel)
            load.assert_called_once_with(Path("shot.png"))
            args, kwargs = scene.call_args
            self.assertEqual(args[0], "--transparency-lab")
            env = args[1]
            self.assertIsInstance(env, check.audit.SceneEnvironment)
            self.assertEqual(env["GX_SCRIPT_STATE"], "0")
            self.assertEqual(env["GX_SKIP_TESTS"], "1")
            self.assertEqual(env["GX_NO_SETTINGS_SAVE"], "1")
            self.assertEqual(env["GX_FIXED_DT"], "0.0166666667")
            self.assertEqual(env["GX_T_TRANSPARENCY_ONE"], "front")
            for key in ("GX_LOG_FILE", "GX_T_HDRDUMP", "GX_RAW_OUTPUT",
                        "GX_GTAO", "GX_RUN_TESTS"):
                self.assertNotIn(key, env)
            self.assertEqual(kwargs, {
                "width": 1024,
                "height": 768,
                "frames": 20,
                "fps": 60,
                "shot_frame": 15,
                "screenshot_dir": run / "front",
                "timeout": 180,
                "check": True,
            })

    def test_capture_missing_shot_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(stdout="engine output")):
                with mock.patch.object(
                        check.audit, "newest_shot", return_value=None):
                    with self.assertRaisesRegex(
                            RuntimeError,
                            "no capture for front: engine output"):
                        check.capture(run, "front", {})

    def test_sort_capture_uses_isolated_env_and_exact_args(self):
        payload = (
            b"GXHDR1\0\0" + struct.pack("<III", 800, 600, 4) +
            np.zeros((600, 800, 4), dtype="<f4").tobytes())
        preset = check.sort_preset([0, 0, -6], [0, 0, 0], [
            check.sort_pane([0, 0, 0], [1, 1, 1], [255, 0, 0, 255])])
        ambient = {
            "GX_SCRIPT_STATE": "/ambient/state.json",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_HDRDUMP_PATH": "/ambient/hdr.bin",
            "GX_T_HDRDUMP": "1",
            "GX_RAW_OUTPUT": "1",
            "GX_GTAO": "1",
            "GX_RUN_TESTS": "1",
            "GX_SKIP_TESTS": "0",
        }
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()

            def fake_run(scene, env, **kwargs):
                self.assertEqual(scene, "--gfx")
                Path(env["GX_HDRDUMP_PATH"]).write_bytes(payload)
                return SimpleNamespace(stdout="\x1b[32mrenderer\x1b[0m\n")

            with mock.patch.dict(os.environ, ambient, clear=True):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene", side_effect=fake_run
                ) as scene:
                    array = check.sort_capture(run, "mirror_behind", preset)
                self.assertEqual(dict(os.environ), before)
            directory = run / "mirror_behind"
            self.assertEqual(
                json.loads((directory / "input.json").read_text()), preset)
            self.assertEqual(
                (directory / "renderer.log").read_text(), "renderer\n")
            self.assertEqual(array.shape, (600, 800, 4))
            self.assertTrue(np.isfinite(array).all())
            args, kwargs = scene.call_args
            self.assertEqual(args[0], "--gfx")
            env = args[1]
            self.assertIsInstance(env, check.audit.SceneEnvironment)
            self.assertEqual(env["GX_SCRIPT_STATE"], "0")
            self.assertEqual(env["GX_FIXED_DT"], "0.0166666667")
            self.assertEqual(
                env["GX_GFX_PRESET_LOAD"], str(directory / "input.json"))
            self.assertEqual(env["GX_T_HDRDUMP"], "1")
            self.assertEqual(env["GX_HDRDUMP_FRAME"], "13")
            self.assertEqual(env["GX_HDRDUMP_PATH"], str(directory / "hdr.bin"))
            self.assertEqual(env["GX_SKIP_TESTS"], "1")
            for key in ("GX_LOG_FILE", "GX_RAW_OUTPUT", "GX_GTAO",
                        "GX_RUN_TESTS"):
                self.assertNotIn(key, env)
            self.assertEqual(kwargs, {
                "width": 800,
                "height": 600,
                "fps": None,
                "frames": 14,
                "timeout": 180,
                "check": True,
                "extra_args": ("--gfx-editor",),
            })

    def test_sort_capture_rejects_bad_hdr(self):
        preset = check.sort_preset([0, 0, -6], [0, 0, 0], [
            check.sort_pane([0, 0, 0], [1, 1, 1], [255, 0, 0, 255])])
        for label, payload, message in (
            ("identity",
             b"BADHDR1\0" + struct.pack("<III", 800, 600, 4) +
             bytes(800 * 600 * 16),
             "Wrong transparent sort HDR capture identity/size"),
            ("dimensions",
             b"GXHDR1\0\0" + struct.pack("<III", 800, 599, 4) +
             bytes(64),
             "Wrong transparent sort HDR capture identity/size"),
            ("channels",
             b"GXHDR1\0\0" + struct.pack("<III", 800, 600, 3) +
             bytes(64),
             "Wrong transparent sort HDR capture identity/size"),
            ("nonfinite",
             b"GXHDR1\0\0" + struct.pack("<III", 800, 600, 4) +
             np.full((600, 800, 4), np.nan, dtype="<f4").tobytes(),
             "Non-finite transparent sort HDR evidence"),
        ):
            with self.subTest(label=label):
                with tempfile.TemporaryDirectory() as temporary:
                    run = Path(temporary) / "run"
                    run.mkdir()

                    def fake_run(scene, env, **kwargs):
                        Path(env["GX_HDRDUMP_PATH"]).write_bytes(payload)
                        return SimpleNamespace(stdout="log\n")

                    with mock.patch.object(
                            check.audit, "run_scene", side_effect=fake_run):
                        with self.assertRaisesRegex(RuntimeError, message):
                            check.sort_capture(run, "bad", preset)

    def test_blend_trace_capture_env_parser_and_errors(self):
        trace = (
            "\x1b[32mBLEND_TRACE: label=transparent enabled=1 src=770 "
            "dst=1 srcA=771 dstA=0 eq=32778 eqA=32779\x1b[0m\n")
        ambient = {
            "GX_SCRIPT_STATE": "/ambient/state.json",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_RAW_OUTPUT": "1",
            "GX_GTAO": "1",
            "GX_RUN_TESTS": "1",
            "GX_SKIP_TESTS": "0",
        }
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            with mock.patch.dict(os.environ, ambient, clear=True):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene",
                        return_value=SimpleNamespace(stdout=trace)
                ) as scene:
                    fields = check.blend_trace_capture(run, "transparent")
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(fields, EXPECTED_BLEND_FIELDS)
            args, kwargs = scene.call_args
            self.assertEqual(args[0], "--transparency-lab")
            env = args[1]
            self.assertIsInstance(env, check.audit.SceneEnvironment)
            self.assertEqual(env["GX_SCRIPT_STATE"], "0")
            self.assertEqual(env["GX_SKIP_TESTS"], "1")
            self.assertEqual(env["GX_NO_SETTINGS_SAVE"], "1")
            self.assertEqual(env["GX_FIXED_DT"], "0.0166666667")
            self.assertEqual(env["GX_T_BLEND_INHERIT"], "1")
            self.assertEqual(env["GX_T_BLEND_TRACE"], "1")
            for key in ("GX_LOG_FILE", "GX_RAW_OUTPUT", "GX_GTAO",
                        "GX_RUN_TESTS"):
                self.assertNotIn(key, env)
            self.assertEqual(kwargs, {
                "width": 1024,
                "height": 768,
                "frames": 20,
                "fps": 60,
                "shot_frame": 15,
                "screenshot_dir": run / "blend_trace",
                "timeout": 180,
                "check": True,
            })
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(stdout="no trace\n")):
                with self.assertRaisesRegex(
                        RuntimeError,
                        "no transparent blend restore trace"):
                    check.blend_trace_capture(run, "transparent")
            bad = trace.replace("dst=1", "dst=2")
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(stdout=bad)):
                with self.assertRaisesRegex(
                        RuntimeError,
                        "transparent blend restore diverged"):
                    check.blend_trace_capture(run, "transparent")

    def test_submit_tasks_manifest_order_and_presets(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            pool = FakePool()
            check.submit_tasks(pool, run)
        self.assertEqual(
            [submission[0] for submission in pool.submissions],
            list(EXPECTED_TASK_ORDER))
        captures = {
            "front": {"GX_T_TRANSPARENCY_ONE": "front"},
            "back": {"GX_T_TRANSPARENCY_ONE": "back"},
            "both": {},
            "swap": {"GX_T_TRANSPARENCY_SWAP": "1"},
        }
        for key, function, args, kwargs in pool.submissions[:4]:
            self.assertIs(function, check.capture)
            self.assertEqual(args, (run, key, captures[key]))
            self.assertEqual(kwargs, {})
        for key, function, args, kwargs in pool.submissions[4:12]:
            self.assertIs(function, check.sort_capture)
            self.assertEqual(args[0:2], (run, key))
            preset = args[2]
            expected_models = 2 if key.endswith("_both") else 1
            if key == "capacity_129":
                expected_models = 129
            self.assertEqual(len(preset["models"]), expected_models, key)
            self.assertEqual(preset["name"],
                             "Transparent sort AABB witness")
            self.assertEqual(kwargs, {})
        self.assertEqual(pool.submissions[10][0], "capacity_alone")
        self.assertEqual(pool.submissions[11][0], "capacity_129")
        capacity_alone = pool.submissions[10][2][2]
        capacity_129 = pool.submissions[11][2][2]
        self.assertEqual(len(capacity_alone["models"]), 1)
        self.assertEqual(len(capacity_129["models"]), 129)
        presets = {
            submission[0]: submission[2][2]
            for submission in pool.submissions[4:12]}
        red = [255, 20, 20, 255]
        green = [20, 255, 20, 255]
        red_behind = expected_pane(
            [0.0, 0.0, 1.0], [1.5, 1.5, 0.05], red)
        green_mirror = expected_pane(
            [0.0, 0.0, 0.4], [-1.5, 1.5, 0.05], green)
        red_plane = expected_pane(
            [0.0, 0.0, -1.45], [2.0, 2.0, 0.05], red)
        green_rotated = expected_pane(
            [0.0, 0.0, 0.0], [3.0, 1.0, 0.05], green, [0.0, 45.0, 0.0])
        visible = expected_pane(
            [0.0, 0.0, 0.0], [2.0, 2.0, 0.05], [20, 80, 255, 255])
        blockers = [
            expected_pane(
                [900.0 + index * 4.0, 0.0, 0.0],
                [0.5, 0.5, 0.05], red)
            for index in range(128)
        ]

        def assert_preset(name, camera, target, models):
            preset = presets[name]
            self.assertEqual(preset["camera"], {
                "position": camera,
                "target": target,
                "up": [0, 1, 0],
                "fovy": 45,
                "projection": 0,
            })
            self.assertEqual(preset["models"], models)

        assert_preset("mirror_behind", [1.8, 0.0, -6.0],
                      [0.2, 0.0, 0.7], [red_behind])
        assert_preset("mirror_front", [1.8, 0.0, -6.0],
                      [0.2, 0.0, 0.7], [green_mirror])
        assert_preset("mirror_both", [1.8, 0.0, -6.0],
                      [0.2, 0.0, 0.7], [red_behind, green_mirror])
        assert_preset("rotated_behind", [0.0, 0.0, -6.0],
                      [0.0, 0.0, 0.0], [red_plane])
        assert_preset("rotated_front", [0.0, 0.0, -6.0],
                      [0.0, 0.0, 0.0], [green_rotated])
        assert_preset("rotated_both", [0.0, 0.0, -6.0],
                      [0.0, 0.0, 0.0], [red_plane, green_rotated])
        assert_preset("capacity_alone", [0.0, 0.0, -6.0],
                      [0.0, 0.0, 0.0], [visible])
        assert_preset("capacity_129", [0.0, 0.0, -6.0],
                      [0.0, 0.0, 0.0], blockers + [visible])
        self.assertEqual(
            presets["capacity_alone"]["models"][0],
            presets["capacity_129"]["models"][-1])
        self.assertEqual(
            pool.submissions[12],
            ("blend_trace", check.blend_trace_capture, (run, "transparent"), {}))

    def test_checks_success_orders_and_writes_reports(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            events = []
            pool = FakePool(events)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                front, back, both, swap = check.checks(run)
            sort_data = (run / "sort_report.json").read_text()
            capacity_data = (run / "capacity_report.json").read_text()
        self.assertIs(front, pool.results["front"])
        self.assertIs(back, pool.results["back"])
        self.assertIs(both, pool.results["both"])
        self.assertIs(swap, pool.results["swap"])
        self.assertEqual(pool.result_keys, list(EXPECTED_RESULT_ORDER))
        self.assertEqual(
            [submission[0] for submission in pool.submissions],
            list(EXPECTED_TASK_ORDER))
        submit_indices = [
            index for index, event in enumerate(events)
            if event[0] == "submit"]
        result_indices = [
            index for index, event in enumerate(events)
            if event[0] == "result"]
        self.assertLess(max(submit_indices), min(result_indices))
        self.assertEqual(events[-1], ("close", False))
        self.assertEqual(pool.closed, [False])
        sort_report = json.loads(sort_data)
        self.assertEqual(list(sort_report), ["mirror", "rotated"])
        for name in ("mirror", "rotated"):
            metrics = sort_report[name]
            self.assertEqual(metrics["overlap_pixels"], 400)
            self.assertAlmostEqual(metrics["correct_q"], 0.25, places=4)
            self.assertAlmostEqual(metrics["correct_rms"], 0.0, places=6)
            self.assertAlmostEqual(metrics["wrong_q"], 0.2776, places=3)
            self.assertGreater(metrics["wrong_rms"], 0.05)
        capacity = json.loads(capacity_data)
        self.assertEqual(capacity["models"], 129)
        self.assertTrue(np.allclose(
            capacity["solo_center"], [0.1, 0.4, 1.0], atol=1e-5))
        self.assertTrue(np.allclose(
            capacity["crowded_center"], [0.1, 0.4, 1.0], atol=1e-5))

    def test_checks_validation_failures_and_order(self):
        cases = (
            ("mirror-overlap", {
                "mirror_behind": np.zeros((20, 20, 3), dtype=np.float32),
            }, "mirror control has insufficient overlap: 0",
             list(EXPECTED_RESULT_ORDER[:7])),
            ("rotated-mismatch", {
                "rotated_behind": np.ones((20, 20, 3), dtype=np.float32),
                "rotated_front": np.ones((20, 20, 3), dtype=np.float32),
                "rotated_both": np.ones((20, 20, 3), dtype=np.float32),
            }, "rotated transparent order mismatch",
             list(EXPECTED_RESULT_ORDER[:10])),
            ("capacity-dropped", {
                "capacity_129": np.zeros((20, 20, 3), dtype=np.float32),
            }, "transparent 129th: center RGB", list(EXPECTED_RESULT_ORDER[:12])),
            ("capacity-invisible", {
                "capacity_alone": np.zeros((20, 20, 3), dtype=np.float32),
                "capacity_129": np.zeros((20, 20, 3), dtype=np.float32),
            }, "transparent 129th: solo target is not visible",
             list(EXPECTED_RESULT_ORDER[:12])),
            ("capacity-worker", {
                "capacity_alone": RuntimeError(
                    "injected capacity failure"),
            }, "injected capacity failure",
             list(EXPECTED_RESULT_ORDER[:11])),
            ("blend-trace", {
                "blend_trace": RuntimeError(
                    "no transparent blend restore trace"),
            }, "no transparent blend restore trace",
             list(EXPECTED_RESULT_ORDER)),
            ("front-worker", {
                "front": RuntimeError("injected front failure"),
            }, "injected front failure", ["front"]),
            ("mirror-worker", {
                "mirror_front": RuntimeError("injected sort failure"),
            }, "injected sort failure",
             list(EXPECTED_RESULT_ORDER[:6])),
        )
        for label, overrides, message, keys in cases:
            with self.subTest(label=label):
                results = valid_results()
                results.update(overrides)
                with tempfile.TemporaryDirectory() as temporary:
                    run = Path(temporary) / "run"
                    run.mkdir()
                    events = []
                    pool = FakePool(events, results=results)
                    with mock.patch.object(
                            check, "ScenarioPool", return_value=pool):
                        with self.assertRaises(RuntimeError) as caught:
                            check.checks(run)
                    self.assertIn(message, str(caught.exception))
                    self.assertEqual(pool.result_keys, keys)
                    self.assertEqual(pool.closed, [True])
                    self.assertEqual(events[-1], ("close", True))
                    if label in ("mirror-overlap", "rotated-mismatch",
                                 "front-worker", "mirror-worker"):
                        self.assertFalse((run / "sort_report.json").exists())
                    else:
                        self.assertTrue((run / "sort_report.json").exists())
                    if label in ("capacity-dropped", "capacity-invisible",
                                 "capacity-worker"):
                        self.assertFalse(
                            (run / "capacity_report.json").exists())
                    elif label not in ("mirror-overlap", "rotated-mismatch",
                                       "front-worker", "mirror-worker"):
                        self.assertTrue(
                            (run / "capacity_report.json").exists())

    def test_checks_cleanup_error_and_interrupt_semantics(self):
        for label, close_error, message in (
            ("close", OSError("close failed"), "close failed"),
            ("empty", OSError(), "OSError"),
        ):
            with self.subTest(label=label):
                with tempfile.TemporaryDirectory() as temporary:
                    run = Path(temporary) / "run"
                    run.mkdir()
                    events = []
                    pool = FakePool(events, close_error=close_error)
                    with mock.patch.object(
                            check, "ScenarioPool", return_value=pool):
                        with self.assertRaises(RuntimeError) as caught:
                            check.checks(run)
                    self.assertEqual(str(caught.exception), message)
                    self.assertEqual(pool.closed, [False])
                    self.assertEqual(events[-1], ("close", False))
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            results = valid_results()
            results["front"] = RuntimeError("injected front failure")
            events = []
            pool = FakePool(events, results=results,
                            close_error=OSError("close failed"))
            stderr = io.StringIO()
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaises(RuntimeError) as caught:
                        check.checks(run)
            self.assertEqual(str(caught.exception),
                             "injected front failure")
            self.assertEqual(
                stderr.getvalue(),
                "TRANSPARENCY: FAIL — close failed\n")
            self.assertEqual(pool.closed, [True])
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            results = valid_results()
            results["front"] = KeyboardInterrupt("interrupted")
            events = []
            pool = FakePool(events, results=results)
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaises(KeyboardInterrupt):
                    check.checks(run)
            self.assertEqual(pool.closed, [True])
            events = []
            pool = FakePool(events, close_error=KeyboardInterrupt("interrupted"))
            with mock.patch.object(
                    check, "ScenarioPool", return_value=pool):
                with self.assertRaises(KeyboardInterrupt):
                    check.checks(run)
            self.assertEqual(pool.closed, [False])

    def test_checks_partial_submission_and_report_write_failures(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            events = []
            pool = FakePool(events, submit_error="both")
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with self.assertRaisesRegex(
                        RuntimeError, "injected submit failure"):
                    check.checks(run)
            self.assertEqual(
                [submission[0] for submission in pool.submissions],
                ["front", "back"])
            self.assertEqual(pool.result_keys, [])
            self.assertEqual(pool.closed, [True])
            self.assertEqual(events[-1], ("close", True))
            self.assertFalse((run / "sort_report.json").exists())
            self.assertFalse((run / "capacity_report.json").exists())
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            events = []
            pool = FakePool(events)
            with mock.patch.object(check, "ScenarioPool", return_value=pool):
                with mock.patch.object(
                        Path, "write_text",
                        side_effect=OSError("disk full")):
                    with self.assertRaisesRegex(OSError, "disk full"):
                        check.checks(run)
            self.assertEqual(
                pool.result_keys, list(EXPECTED_RESULT_ORDER[:10]))
            self.assertEqual(pool.closed, [True])
            self.assertEqual(events[-1], ("close", True))
            self.assertFalse((run / "capacity_report.json").exists())

    def test_main_overlay_success_scratch_and_output(self):
        patcher = mock.patch.dict(os.environ, {"GX_KEEP_EVIDENCE": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "transparency"
            images = valid_overlay_images()
            observed = []

            def fake_checks(run):
                (run / "marker").write_text("kept only on failure")
                return images

            real_check_color = check.check_color

            def spy_check_color(label, value, requirement):
                observed.append((
                    label, list(out.iterdir()) if out.exists() else []))
                return real_check_color(label, value, requirement)

            stdout = io.StringIO()
            with mock.patch.object(check, "OUT", out):
                with mock.patch.object(
                        check, "checks", side_effect=fake_checks):
                    with mock.patch.object(
                            check, "check_color",
                            side_effect=spy_check_color):
                        with contextlib.redirect_stdout(stdout):
                            code = check.main()
            self.assertEqual(code, 0)
            self.assertEqual(stdout.getvalue(), PASS_LINE)
            self.assertEqual(
                [label for label, _ in observed],
                ["front-only", "back-only", "both", "swap"])
            for _label, contents in observed:
                self.assertEqual(contents, [])
            self.assertTrue(out.exists())
            self.assertEqual(list(out.iterdir()), [])

    def test_main_overlay_failures_after_scratch_cleanup(self):
        patcher = mock.patch.dict(os.environ, {"GX_KEEP_EVIDENCE": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)
        cases = (
            ("front-color", "front", [20.0, 0.0, 0.0], (0, 0),
             "front-only: center RGB 20.0,0.0,0.0"),
            ("both-green", "both", [81.0, 0.0, 0.0], (0, 0),
             "both: center RGB 81.0,0.0,0.0"),
            ("corner", "front", [5.0, 0.0, 0.0], (4, 4),
             "background corner (4,4) is not black"),
        )
        for label, image_name, color, coordinate, message in cases:
            with self.subTest(label=label):
                with tempfile.TemporaryDirectory() as temporary:
                    out = Path(temporary) / "transparency"
                    front, back, both, swap = valid_overlay_images()
                    images = {
                        "front": front, "back": back,
                        "both": both, "swap": swap}
                    if label == "corner":
                        images[image_name][coordinate[0], coordinate[1]] = color
                    else:
                        images[image_name][28:36, 28:36] = color
                    returned = (
                        images["front"], images["back"],
                        images["both"], images["swap"])
                    stdout = io.StringIO()

                    def fake_checks(run):
                        (run / "marker").write_text("removed on success")
                        return returned

                    with mock.patch.object(check, "OUT", out):
                        with mock.patch.object(
                                check, "checks", side_effect=fake_checks):
                            with contextlib.redirect_stdout(stdout):
                                with self.assertRaises(RuntimeError) as caught:
                                    check.main()
                    self.assertIn(message, str(caught.exception))
                    self.assertEqual(stdout.getvalue(), "")
                    self.assertTrue(out.exists())
                    self.assertEqual(list(out.iterdir()), [])

    def test_main_worker_failure_retains_scratch(self):
        patcher = mock.patch.dict(os.environ, {"GX_KEEP_EVIDENCE": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "transparency"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch.object(check, "OUT", out):
                with mock.patch.object(
                        check, "checks",
                        side_effect=RuntimeError("worker failure")):
                    with contextlib.redirect_stdout(stdout):
                        with contextlib.redirect_stderr(stderr):
                            with self.assertRaisesRegex(
                                    RuntimeError, "worker failure"):
                                check.main()
            self.assertEqual(stdout.getvalue(), "")
            self.assertIn("EVIDENCE: failure evidence kept at", stderr.getvalue())
            runs = list(out.iterdir())
            self.assertEqual(len(runs), 1)
            self.assertTrue(runs[0].is_dir())

    def test_gate_source_manifest_matches_contract(self):
        source = (check.audit.ROOT / "scripts" /
                  "transparency_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("capture_frames", "capture", "frames=20,", "frames=19,"),
            ("capture_width", "capture", "width=WIDTH,", "width=WIDTH - 1,"),
            ("capture_shot", "capture", "shot_frame=FRAME,",
             "shot_frame=FRAME + 1,"),
            ("capture_check", "capture", "check=True", "check=False"),
            ("sort_frames", "sort_capture", "frames=14,", "frames=15,"),
            ("sort_width", "sort_capture", "width=800,", "width=799,"),
            ("sort_editor", "sort_capture", '("--gfx-editor",)',
             '("--editor",)'),
            ("script_state", "scenario_env",
             'environment["GX_SCRIPT_STATE"] = "0"',
             'environment["GX_SCRIPT_STATE"] = "1"'),
            ("cursor_prefix", None,
             '"GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", '
             '"GX_GLASS_",',
             '"GX_BG_", "GX_CUBEMAP_", "GX_DEBUG_", "GX_GLASS_",'),
            ("gtao_key", None,
             '"GX_GLASS_TEST_MOVE", "GX_GTAO",',
             '"GX_GLASS_TEST_MOVE",'),
            ("run_tests_key", None,
             ', "GX_RUN_TESTS",', ','),
            ("skip_tests", "scenario_env",
             '    environment["GX_SKIP_TESTS"] = "1"\n', ''),
            ("swap_hook", "submit_tasks",
             '"GX_T_TRANSPARENCY_SWAP": "1"',
             '"GX_T_TRANSPARENCY_SWAP": "0"'),
            ("capacity_count", "capacity_case", "range(128)", "range(127)"),
            ("sort_threshold", "sort_pair_metrics",
             "0.05 < correct_q < 0.95", "0.04 < correct_q < 0.95"),
            ("capacity_delta", "check_capacity_images",
             "delta > 0.005", "delta > 0.006"),
            ("close_cancel", "checks", "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("cleanup_empty", "checks",
             "message = str(error) or type(error).__name__",
             "message = str(error)"),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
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
