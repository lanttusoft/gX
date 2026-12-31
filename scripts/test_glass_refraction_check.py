#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the glass routing predicate, source wiring and HDR deltas.
#ai: GX-I260 — paired-frame HDR hook and producer-record controls.
import ast
import contextlib
import hashlib
import io
import json
import os
import struct
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import unittest

import numpy as np

import glass_refraction_check as check


EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_T_HDRDUMP", "GX_T_REFRACTION_TRACE",
    "GX_T_TRANSPARENT_DEPTH_TRACE", "GX_EDITOR_HOST", "GX_GFX_PRESET_LOAD",
    "GX_AI_INPUT", "GX_THEME_SAVE", "GX_LOG_FILE", "GX_LOG_CONSOLE",
    "GX_LOG_CONSOLE_LEVEL", "GX_LOG_MODULE_LEVELS", "GX_LOG_JSON",
    "GX_LOG_ERROR_REPORT", "GX_LOG_TEST_EVENT", "GX_HDRDUMP_FRAME",
    "GX_HDRDUMP_PATH", "GX_HDRDUMP_RT", "GX_DEBUG_CRASH_TEST",
    "GX_DEBUG_WATCH_TEST", "GX_CUBEMAP_HDR_PREFIX",
    "GX_CUBEMAP_HDR_CAPTURE", "GX_WATER_REFRACTION_TEST_TRANSITION",
    "GX_WATER_REFRACTION_TRACE", "GX_WATER_WADE_AUDIO",
    "GX_BG_TEST_EDIT", "GX_PHYSICS_TEST_EDIT", "GX_SKY_TEST_SAVE",
    "GX_SYNTH_TEST_SAVE", "GX_TEXTWRITER_TEST_EDIT", "GX_WAVETABLE_TEST_SAVE",
    "GX_GLASS_TEST_MOVE", "GX_GTAO", "GX_SCRIPT_DIR", "GX_SCRIPT_SCAN",
)
EXPECTED_DEPTH_ARMS = (
    ("blend_off", False, 1.0),
    ("opacity_one", True, 1.0),
    ("opacity_half", True, 0.5),
)
EXPECTED_TASK_ORDER = (
    "blit_accept", "blit_reject",
    "depth_blend_off", "depth_opacity_one", "depth_opacity_half",
    "decal_base", "decal_only", "decal_repair",
    "o0.5_r0_moved", "o0.5_r0_fresh",
    "o0.5_r1_moved", "o0.5_r1_fresh",
    "o1.0_r0_moved", "o1.0_r0_fresh",
    "o1.0_r1_moved", "o1.0_r1_fresh",
)
EXPECTED_PRESET_TASK_ORDER = tuple(
    key for key in EXPECTED_TASK_ORDER if not key.startswith("decal_"))
EXPECTED_HDR_VARIANTS = (
    (0.5, False, "o0.5_r0"),
    (0.5, True, "o0.5_r1"),
    (1.0, False, "o1.0_r0"),
    (1.0, True, "o1.0_r1"),
)
PASS_LINE = (
    "GLASS_REFRACTION_CHECK: PASS native routing, immediate/settled "
    "full-opacity HDR freshness, transparent/repair/decal depth policy, "
    "refraction-effect controls and decal roughness-alpha reset\n")
EXPECTED_GATE_SOURCE_DIGEST = (
    "3cbc5a60a632396f4c582205aa2d5d36ffb62a6c97bd620b1ba40741dca716ee")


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


def finish_depth_log(digest="abc123", nonfar=5000, objects=3,
                     repair_blend="1", repair_depth="0", stages=None,
                     repair=True, accepted=True):
    lines = []
    if accepted:
        lines.append("REFRACTION_BG: frame=13 accepted=1")
    stage_list = check.DEPTH_STAGES if stages is None else stages
    for stage in stage_list:
        count = objects if stage == "decals_after" else 2
        lines.append(
            f"TRANSPARENT_DEPTH: frame=13 stage={stage} hash={digest} "
            f"nonfar={nonfar} objects={count}")
    if repair:
        lines.append(
            f"TRANSPARENT_REPAIR_STATE: frame=13 path=repair mesh=0 "
            f"blend={repair_blend} depthWrite={repair_depth}")
    return "\n".join(lines) + "\n"


def hdr_control(opacity, frame):
    base = 0.1 if opacity == 0.5 else 0.2
    base += 0.01 if frame == 13 else 0.02
    return np.full((40, 40, 3), base, dtype=np.float32)


def hdr_fresh(opacity, frame):
    return hdr_control(opacity, frame) + np.float32(0.6)


def hdr_case_array(opacity, enabled, frame):
    if enabled:
        return hdr_fresh(opacity, frame)
    return hdr_control(opacity, frame)


def decal_arrays():
    base = np.zeros((20, 30, 4), dtype=np.float32)
    only = np.zeros((20, 30, 4), dtype=np.float32)
    mask = np.zeros((20, 30), dtype=bool)
    mask.flat[:550] = True
    only[mask] = 0.5
    only[~mask, 2] = np.float32(2e-6)
    repair = only.copy()
    repair[~mask, 2] = np.float32(1.1e-5)
    return base, only, repair


def expected_decal_metrics():
    base, only, repair = decal_arrays()
    visible = int((np.abs(only - base).max(axis=2) > 1e-5).sum())
    delta = np.abs(repair - only)
    return {
        "visible": visible,
        "rgb_max": float(delta[..., :3].max()),
        "alpha_max": float(delta[..., 3].max()),
        "changed": int((delta.max(axis=2) > 1e-5).sum()),
    }


def valid_checks_results():
    results = {
        "blit_accept": "REFRACTION_BG: frame=13 accepted=1\n",
        "blit_reject": "REFRACTION_BG: frame=13 accepted=0\n",
    }
    for tag, _, _ in check.DEPTH_ARMS:
        results[f"depth_{tag}"] = finish_depth_log()
    base, only, repair = decal_arrays()
    results["decal_base"] = base
    results["decal_only"] = only
    results["decal_repair"] = repair
    for opacity, enabled, base_tag in EXPECTED_HDR_VARIANTS:
        frame_arrays = {
            frame: hdr_case_array(opacity, enabled, frame)
            for frame in check.HDR_FRAMES
        }
        results[base_tag + "_moved"] = {
            frame: array.copy() for frame, array in frame_arrays.items()}
        results[base_tag + "_fresh"] = {
            frame: array.copy() for frame, array in frame_arrays.items()}
    return results


def small_preset():
    return {
        "models": [{"params": {
            "enableRefraction": True,
            "enableBlending": True,
            "blendOpacity": 1.0,
        }}],
        "ssao": {"useGTAO": True},
        "state": {},
    }


class FakePool:
    def __init__(self, events, results=None, close_error=None):
        self.events = events
        self.results = valid_checks_results() if results is None else results
        self.close_error = close_error
        self.submissions = []
        self.submitted = {}
        self.closed = []
        self.result_keys = []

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


def write_hdr(path, width=800, height=600, value=0.0):
    pixels = np.full((height, width, 4), value, dtype=np.float32)
    path.write_bytes(b"GXHDR1\0\0"
        + struct.pack("<III", width, height, 4) + pixels.tobytes())


class GlassRefractionTests(unittest.TestCase):
    def test_native_routing_predicate(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-routing-", dir="/tmp/opencode") as temporary:
            check.routing(Path(temporary))

    def test_source_wiring(self):
        check.source_checks()

    def test_fixture_has_one_full_opacity_refractive_model(self):
        preset, index = check.fixture()
        refractive = [i for i, model in enumerate(preset['models'])
                      if model['params'].get('enableRefraction')]
        self.assertEqual(refractive, [index])
        params = preset['models'][index]['params']
        self.assertTrue(params['enableBlending'])
        self.assertEqual(params['blendOpacity'], 1.0)

    def test_decal_fixture_toggles_off_roi_transparent_predecessor(self):
        plain = check.decal_fixture(True, False)
        after = check.decal_fixture(True, True)
        self.assertEqual(len(plain['decals']), 1)
        self.assertEqual(len(plain['models']), 1)
        self.assertTrue(plain['state']['ENABLE_DECALS'])
        self.assertEqual(len(after['models']), 2)
        model = after['models'][1]['params']
        self.assertTrue(model['enableBlending'])
        self.assertLess(model['blendOpacity'], 0.999)

    def test_compare_reports_max_mean_and_changed_pixels(self):
        moved = np.zeros((2, 3, 3), dtype=np.float32)
        fresh = moved.copy()
        fresh[0, 1] = (0.5, 0.0, 0.0)
        metrics = check.compare(moved, fresh)
        self.assertAlmostEqual(metrics['max'], 0.5)
        self.assertAlmostEqual(metrics['mean'], 0.5 / 18.0)
        self.assertEqual(metrics['changed_1e-5'], 1)

    def test_hdr_pair_captures_both_frames_in_one_launch(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-hdr-", dir="/tmp/opencode") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            preset, _ = check.fixture()
            calls = []

            def fake_run(scene, env, **kwargs):
                frames = [int(item) for item in env["GX_HDRDUMP_FRAME"].split(",")]
                paths = env["GX_HDRDUMP_PATH"].split(",")
                self.assertEqual(frames, [13, 29])
                self.assertEqual(len(paths), 2)
                log = []
                for frame, path in zip(frames, paths):
                    write_hdr(Path(path))
                    log.append(
                        f"HDRDUMP path={path} size=800x600 frame={frame}")
                if env.get("GX_WATER_REFRACTION_TEST_TRANSITION") == "1":
                    log.append("WATER_REFRACTION_TEST_TRANSITION: frame=12")
                calls.append((scene, env, kwargs))
                return SimpleNamespace(stdout="\n".join(log))

            ambient = {
                "GX_WATER_REFRACTION_TEST_TRANSITION": "1",
                "GX_LOG_FILE": "/ambient/glass-hdr.log",
            }
            with mock.patch.dict(os.environ, ambient, clear=False):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene", side_effect=fake_run):
                    moved = check.hdr_pair(
                        run, "moved", preset, Path("/unused"), True)
                    fresh = check.hdr_pair(
                        run, "fresh", preset, Path("/unused"), False)
                self.assertEqual(dict(os.environ), before)

            self.assertIsInstance(
                calls[0][1], check.audit.SceneEnvironment)
            self.assertEqual(calls[0][1]["GX_SCRIPT_STATE"], "0")
            self.assertEqual(calls[1][1]["GX_SCRIPT_STATE"], "0")
            self.assertNotIn("GX_LOG_FILE", calls[0][1])
            self.assertEqual(set(moved), {13, 29})
            self.assertEqual(set(fresh), {13, 29})
            self.assertEqual(moved[13].shape, (600, 800, 3))
            self.assertEqual(calls[0][2]["frames"], 30)
            self.assertEqual(calls[0][2]["width"], 1024)
            self.assertEqual(calls[0][2]["height"], 768)
            self.assertEqual(
                calls[0][1]["GX_WATER_REFRACTION_TEST_TRANSITION"], "1")
            self.assertEqual(calls[1][2]["frames"], 30)
            self.assertEqual(calls[1][2]["width"], 800)
            self.assertEqual(calls[1][2]["height"], 600)
            self.assertNotIn(
                "GX_WATER_REFRACTION_TEST_TRANSITION", calls[1][1])
            fresh_input = json.loads(
                (run / "fresh" / "input.json").read_text())
            self.assertEqual(
                fresh_input["camera"]["position"][0], 0.75)

    def test_hdr_pair_requires_producer_records(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-hdr-", dir="/tmp/opencode") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            preset, _ = check.fixture()

            def fake_run(scene, env, **kwargs):
                for path in env["GX_HDRDUMP_PATH"].split(","):
                    write_hdr(Path(path))
                return SimpleNamespace(stdout="")

            with mock.patch.object(
                    check.audit, "run_scene", side_effect=fake_run):
                with self.assertRaisesRegex(
                        RuntimeError, "HDR dump producer record missing"):
                    check.hdr_pair(
                        run, "missing", preset, Path("/unused"), False)

    def test_load_hdr_rejects_bad_identity_and_nonfinite(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-hdr-", dir="/tmp/opencode") as temporary:
            path = Path(temporary) / "hdr.bin"
            log = f"HDRDUMP path={path} size=800x600 frame=13"
            write_hdr(path, 160, 120)
            with self.assertRaisesRegex(
                    RuntimeError, "Wrong HDR capture identity/size"):
                check.load_hdr(path, log, 13)
            write_hdr(path, value=float("nan"))
            with self.assertRaisesRegex(
                    RuntimeError, "Non-finite glass HDR evidence"):
                check.load_hdr(path, log, 13)


class GlassRefractionParallelTests(unittest.TestCase):
    def run_checks_run(self, fake, preset_path=None, keep_ao=False):
        preset_doc = small_preset()
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-checks-", dir="/tmp/opencode") as tmp:
            run = Path(tmp) / "run"
            run.mkdir()
            stdout = io.StringIO()
            stderr = io.StringIO()
            native_mock = mock.Mock(
                side_effect=lambda _run: fake.events.append(("native",)))
            fixture_mock = mock.Mock(return_value=(preset_doc, 0))
            decal_docs = (
                {"tag": "base", "args": (False, False)},
                {"tag": "only", "args": (True, False)},
                {"tag": "repair", "args": (True, True)},
            )
            decal_mock = mock.Mock(side_effect=decal_docs)
            error = None
            with mock.patch.object(check, "native", native_mock):
                with mock.patch.object(check, "fixture", fixture_mock):
                    with mock.patch.object(
                            check, "decal_fixture", decal_mock):
                        with mock.patch.object(
                                check, "ScenarioPool",
                                return_value=fake):
                            with contextlib.redirect_stdout(stdout):
                                with contextlib.redirect_stderr(stderr):
                                    try:
                                        check.checks_run(
                                            run, Path("/fake/gX_build"),
                                            preset_path, keep_ao)
                                    except BaseException as caught:
                                        error = caught
            files = {}
            for name in ("report.json", "depth_report.json",
                         "decal_report.json"):
                path = run / name
                if path.exists():
                    files[name] = json.loads(path.read_text())
            return {
                "error": error,
                "stdout": stdout.getvalue(),
                "stderr": stderr.getvalue(),
                "run": run,
                "files": files,
                "preset_doc": preset_doc,
                "decal_docs": decal_docs,
                "native_mock": native_mock,
                "fixture_mock": fixture_mock,
                "decal_mock": decal_mock,
                "events": fake.events,
            }

    def test_parallel_constants_and_manifest(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.DEPTH_STAGES, (
            "beauty_before", "beauty_after", "repair_before",
            "repair_after", "decals_before", "decals_after"))
        self.assertEqual(check.DEPTH_ARMS, EXPECTED_DEPTH_ARMS)
        self.assertEqual(len(EXPECTED_TASK_ORDER), 16)
        self.assertEqual(len(EXPECTED_PRESET_TASK_ORDER), 13)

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
        for key in ("GX_SCRIPT_STATE", "GX_SCRIPT_DIR", "GX_SCRIPT_SCAN",
                    "GX_GLASS_TEST_MOVE", "GX_GTAO"):
            self.assertNotIn(key, raw)
        overrides = {
            "GX_FIXED_DT": "0.0166666667",
            "GX_GFX_PRESET_LOAD": "/scenario/preset.json",
            "GX_WATER_REFRACTION_TEST_TRANSITION": "1",
            "GX_T_TRANSPARENT_DEPTH_TRACE": "1",
            "GX_SCRIPT_STATE": None,
        }
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            environment = check.scenario_env(overrides)
            self.assertEqual(dict(os.environ), before)
        skip = {
            "GX_FIXED_DT", "GX_GFX_PRESET_LOAD", "GX_SCRIPT_STATE",
            "GX_WATER_REFRACTION_TEST_TRANSITION",
            "GX_T_TRANSPARENT_DEPTH_TRACE",
        }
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

    def test_capture_helpers_use_isolated_env_without_mutation(self):
        ambient = {
            "GX_WATER_REFRACTION_TEST_TRANSITION": "1",
            "GX_WATER_REFRACTION_TRACE": "1",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_FIXED_DT": "9",
            "GX_GFX_PRESET_LOAD": "/ambient/preset.json",
            "GX_T_REFRACTION_TRACE": "0",
            "GX_SCRIPT_STATE": "/ambient/state.json",
        }
        preset = small_preset()
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-captures-", dir="/tmp/opencode") as tmp:
            run = Path(tmp) / "run"
            run.mkdir()
            with mock.patch.dict(os.environ, ambient, clear=False):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene",
                        return_value=SimpleNamespace(
                            stdout="\x1b[32mlog line\x1b[0m\n")) as scene:
                    log = check.blit_trace(
                        run, "blit_accept", preset, 0, {}, Path("/unused"))
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(log, "log line\n")
            self.assertEqual(scene.call_count, 1)
            args, kwargs = scene.call_args
            self.assertEqual(args[0], "--gfx")
            env = args[1]
            self.assertIsInstance(env, check.audit.SceneEnvironment)
            self.assertEqual(env["GX_FIXED_DT"], "0.0166666667")
            self.assertEqual(env["GX_T_REFRACTION_TRACE"], "1")
            self.assertEqual(env["GX_SCRIPT_STATE"], "0")
            for key in ("GX_WATER_REFRACTION_TEST_TRANSITION",
                        "GX_WATER_REFRACTION_TRACE", "GX_LOG_FILE"):
                self.assertNotIn(key, env)
            self.assertEqual(kwargs["width"], 800)
            self.assertEqual(kwargs["height"], 600)
            self.assertEqual(kwargs["frames"], 14)
            self.assertEqual(kwargs["timeout"], 120)
            self.assertEqual(kwargs["extra_args"], ("--gfx-editor",))
            self.assertEqual(
                json.loads((run / "blit_accept.json").read_text()),
                {**preset, "models": [{**preset["models"][0], "params": {
                    **preset["models"][0]["params"],
                    "blendOpacity": 1.0, "enableRefraction": True}}]})
            self.assertEqual(
                (run / "blit_accept.log").read_text(), "log line\n")
            with mock.patch.dict(os.environ, ambient, clear=False):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene",
                        return_value=SimpleNamespace(
                            stdout="depth log\n")) as scene:
                    log = check.depth_capture(
                        run, "blend_off", False, 1.0, preset, 0,
                        Path("/unused"))
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(log, "depth log\n")
            args, kwargs = scene.call_args
            env = args[1]
            self.assertEqual(env["GX_T_TRANSPARENT_DEPTH_TRACE"], "1")
            self.assertEqual(env["GX_T_TRANSPARENT_DEPTH_FRAME"], "13")
            self.assertEqual(env["GX_T_REFRACTION_TRACE"], "1")
            self.assertEqual(env["GX_SCRIPT_STATE"], "0")
            self.assertNotIn("GX_WATER_REFRACTION_TRACE", env)
            self.assertEqual(kwargs["timeout"], 180)
            self.assertEqual(kwargs["frames"], 14)
            self.assertEqual(kwargs["width"], 800)
            self.assertEqual(
                (run / "depth_blend_off.log").read_text(), "depth log\n")
            depth_input = json.loads(
                (run / "depth_blend_off.json").read_text())
            self.assertTrue(depth_input["state"]["ENABLE_DECALS"])
            self.assertEqual(len(depth_input["decals"]), 1)
            self.assertEqual(
                depth_input["models"][0]["params"]["refractiveIndex"], 1.5)

    def test_decal_capture_uses_isolated_env_without_mutation(self):
        ambient = {
            "GX_HDRDUMP_FRAME": "99",
            "GX_HDRDUMP_PATH": "/ambient/hdr.bin",
            "GX_LOG_FILE": "/ambient/log.txt",
            "GX_WATER_REFRACTION_TRACE": "1",
            "GX_SCRIPT_STATE": "/ambient/state.json",
        }
        preset = check.decal_fixture(True, False)
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-decal-capture-", dir="/tmp/opencode") as tmp:
            run = Path(tmp)
            with mock.patch.dict(os.environ, ambient, clear=False):
                before = dict(os.environ)

                def fake_run(scene, env, **kwargs):
                    write_hdr(Path(env["GX_HDRDUMP_PATH"]), value=0.5)
                    return SimpleNamespace(stdout="\x1b[32mdecal log\x1b[0m\n")

                with mock.patch.object(
                        check.audit, "run_scene",
                        side_effect=fake_run) as scene:
                    array = check.decal_capture(
                        run, "decal_only", preset, Path("/unused"))
                self.assertEqual(dict(os.environ), before)
            self.assertEqual(array.shape, (600, 800, 4))
            self.assertTrue(np.all(array == 0.5))
            args, kwargs = scene.call_args
            env = args[1]
            self.assertIsInstance(env, check.audit.SceneEnvironment)
            self.assertEqual(env["GX_T_HDRDUMP"], "1")
            self.assertEqual(env["GX_HDRDUMP_FRAME"], "13")
            self.assertEqual(
                env["GX_HDRDUMP_PATH"],
                str(run / "decal_only" / "hdr.bin"))
            self.assertEqual(env["GX_SCRIPT_STATE"], "0")
            for key in ("GX_LOG_FILE", "GX_WATER_REFRACTION_TRACE"):
                self.assertNotIn(key, env)
            self.assertEqual(kwargs["width"], 800)
            self.assertEqual(kwargs["height"], 600)
            self.assertEqual(kwargs["frames"], 14)
            self.assertEqual(
                (run / "decal_only" / "renderer.log").read_text(),
                "decal log\n")

    def test_checks_run_success_submits_all_and_validates_in_order(self):
        events = []
        fake = FakePool(events)
        outcome = self.run_checks_run(fake)
        self.assertIsNone(outcome["error"])
        self.assertEqual(outcome["stdout"], PASS_LINE)
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(events[0], ("native",))
        self.assertEqual(
            outcome["events"][1], ("submit", EXPECTED_TASK_ORDER[0]))
        self.assertEqual(
            [submission[0] for submission in fake.submissions],
            list(EXPECTED_TASK_ORDER))
        self.assertEqual(fake.result_keys, list(EXPECTED_TASK_ORDER))
        submit_indices = [
            index for index, event in enumerate(events)
            if event[0] == "submit"]
        result_indices = [
            index for index, event in enumerate(events)
            if event[0] == "result"]
        self.assertLess(max(submit_indices), min(result_indices))
        self.assertEqual(events[-1], ("close", False))
        self.assertEqual(fake.closed, [False])
        outcome["native_mock"].assert_called_once_with(outcome["run"])
        outcome["fixture_mock"].assert_called_once_with()
        self.assertEqual(
            outcome["decal_mock"].call_args_list,
            [mock.call(False, False), mock.call(True, False),
             mock.call(True, True)])
        submitted = {
            key: (function, args, kwargs)
            for key, function, args, kwargs in fake.submissions
        }
        run = outcome["run"]
        binary = Path("/fake/gX_build")
        preset = outcome["preset_doc"]
        self.assertEqual(
            submitted["blit_accept"],
            (check.blit_trace,
             (run, "blit_accept", preset, 0, {}, binary), {}))
        self.assertEqual(
            submitted["blit_reject"],
            (check.blit_trace,
             (run, "blit_reject", preset, 0,
              {"GX_T_REFRACTION_BLIT_FAIL": "1"}, binary), {}))
        for tag, blending, opacity in EXPECTED_DEPTH_ARMS:
            self.assertEqual(
                submitted[f"depth_{tag}"],
                (check.depth_capture,
                 (run, tag, blending, opacity, preset, 0, binary), {}))
        for doc in outcome["decal_docs"]:
            key = f"decal_{doc['tag']}"
            if doc["tag"] == "base":
                key = "decal_base"
            elif doc["tag"] == "only":
                key = "decal_only"
            else:
                key = "decal_repair"
            self.assertEqual(
                submitted[key],
                (check.decal_capture, (run, key, doc, binary), {}))
        for opacity, enabled, base_tag in EXPECTED_HDR_VARIANTS:
            moved_function, moved_args, moved_kwargs = submitted[
                base_tag + "_moved"]
            fresh_function, fresh_args, fresh_kwargs = submitted[
                base_tag + "_fresh"]
            self.assertIs(moved_function, check.hdr_pair)
            self.assertIs(fresh_function, check.hdr_pair)
            self.assertEqual(moved_kwargs, {})
            self.assertEqual(fresh_kwargs, {})
            moved_variant = moved_args[2]
            self.assertIs(moved_variant, fresh_args[2])
            self.assertEqual(moved_args[0], run)
            self.assertEqual(moved_args[1], base_tag + "_moved")
            self.assertEqual(moved_args[3], binary)
            self.assertIs(moved_args[4], True)
            self.assertEqual(fresh_args[1], base_tag + "_fresh")
            self.assertIs(fresh_args[4], False)
            params = moved_variant["models"][0]["params"]
            self.assertEqual(params["blendOpacity"], opacity)
            self.assertIs(params["enableRefraction"], enabled)
            self.assertEqual(moved_variant["ssao"], {
                "useSSGI": False, "useGTAO": False})
        expected_depth = {
            tag: {"hash": "abc123", "nonfar": 5000, "repair_draws": 1}
            for tag, _, _ in EXPECTED_DEPTH_ARMS
        }
        self.assertEqual(
            outcome["files"]["depth_report.json"], expected_depth)
        self.assertEqual(
            outcome["files"]["decal_report.json"],
            expected_decal_metrics())
        expected_metrics = {}
        for opacity, enabled, base_tag in EXPECTED_HDR_VARIANTS:
            for frame in check.HDR_FRAMES:
                array = hdr_case_array(opacity, enabled, frame)
                expected_metrics[f"{base_tag}_f{frame}"] = check.compare(
                    array, array)
                if enabled:
                    expected_metrics[f"effect_o{opacity}_f{frame}"] = (
                        check.compare(hdr_fresh(opacity, frame),
                                      hdr_control(opacity, frame)))
        self.assertEqual(outcome["files"]["report.json"], expected_metrics)

    def test_checks_run_preset_path_skips_decal_and_keeps_ao_flag(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-preset-", dir="/tmp/opencode") as tmp:
            preset_path = Path(tmp) / "preset.json"
            preset_path.write_text(json.dumps(small_preset()))
            for keep_ao in (True, False):
                with self.subTest(keep_ao=keep_ao):
                    events = []
                    fake = FakePool(events)
                    outcome = self.run_checks_run(
                        fake, preset_path=preset_path, keep_ao=keep_ao)
                    self.assertIsNone(outcome["error"])
                    self.assertEqual(outcome["stdout"], PASS_LINE)
                    self.assertEqual(outcome["stderr"], "")
                    self.assertEqual(
                        [submission[0] for submission in fake.submissions],
                        list(EXPECTED_PRESET_TASK_ORDER))
                    self.assertEqual(
                        fake.result_keys, list(EXPECTED_PRESET_TASK_ORDER))
                    outcome["fixture_mock"].assert_not_called()
                    outcome["decal_mock"].assert_not_called()
                    self.assertNotIn("decal_report.json", outcome["files"])
                    self.assertIn("depth_report.json", outcome["files"])
                    self.assertIn("report.json", outcome["files"])
                    self.assertEqual(fake.closed, [False])
                    submitted = {
                        key: (function, args, kwargs)
                        for key, function, args, kwargs in fake.submissions
                    }
                    for _, _, base_tag in EXPECTED_HDR_VARIANTS:
                        variant = submitted[base_tag + "_moved"][1][2]
                        self.assertEqual(variant["ssao"], {
                            "useGTAO": keep_ao, "useSSGI": False})

    def test_checks_run_task_failure_cancels_pool_and_skips_reports(self):
        events = []
        results = valid_checks_results()
        results["blit_reject"] = RuntimeError("injected blit failure")
        fake = FakePool(events, results=results)
        outcome = self.run_checks_run(fake)
        self.assertIsInstance(outcome["error"], RuntimeError)
        self.assertEqual(str(outcome["error"]), "injected blit failure")
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(fake.result_keys, ["blit_accept", "blit_reject"])
        self.assertEqual(fake.closed, [True])
        self.assertEqual(outcome["events"][-1], ("close", True))
        self.assertEqual(outcome["files"], {})

    def test_checks_run_hdr_bound_failures_retain_report(self):
        def zero_effect(results):
            for key in ("o0.5_r1_moved", "o0.5_r1_fresh"):
                results[key].update({
                    frame: hdr_control(0.5, frame)
                    for frame in check.HDR_FRAMES})

        def freshness_mismatch(results):
            results["o0.5_r0_moved"][13] = (
                hdr_control(0.5, 13) + np.float32(0.5))

        for name, mutate, expected in (
            ("freshness", freshness_mismatch, "['o0.5_r0_f13']"),
            ("effect", zero_effect, "effect_o0.5_f13"),
        ):
            with self.subTest(name=name):
                events = []
                results = valid_checks_results()
                mutate(results)
                fake = FakePool(events, results=results)
                outcome = self.run_checks_run(fake)
                self.assertIsInstance(outcome["error"], RuntimeError)
                self.assertIn("HDR freshness/effect bound failed", str(
                    outcome["error"]))
                self.assertIn(expected, str(outcome["error"]))
                self.assertEqual(outcome["stdout"], "")
                self.assertEqual(outcome["stderr"], "")
                self.assertEqual(fake.closed, [True])
                self.assertIn("report.json", outcome["files"])

    def test_validate_blit_controls_reject_bad_logs(self):
        check.validate_blit_accept("REFRACTION_BG: accepted=1")
        check.validate_blit_reject("REFRACTION_BG: accepted=0")
        for bad in ("", "REFRACTION_BG: accepted=0", "accepted=1"):
            with self.assertRaisesRegex(
                    RuntimeError,
                    "refraction copy did not publish an accepted blit"):
                check.validate_blit_accept(bad)
        with self.assertRaisesRegex(
                RuntimeError, "rejected refraction blit was still published"):
            check.validate_blit_reject("REFRACTION_BG: accepted=1")

    def test_validate_depth_log_rejects_bad_traces(self):
        good = finish_depth_log()
        self.assertEqual(
            check.validate_depth_log("blend_off", good),
            {"hash": "abc123", "nonfar": 5000, "repair_draws": 1})
        duplicate = finish_depth_log()
        stage_line = (
            "TRANSPARENT_DEPTH: frame=13 stage=beauty_before "
            "hash=abc123 nonfar=5000 objects=2")
        duplicate = duplicate.replace(
            stage_line, stage_line + "\n" + stage_line, 1)
        cases = (
            ("no-accepted", finish_depth_log(accepted=False),
             "refraction pre-copy was not accepted"),
            ("duplicate", duplicate,
             "duplicate depth stage beauty_before"),
            ("incomplete", finish_depth_log(
                stages=check.DEPTH_STAGES[:-1]), "incomplete depth trace"),
            ("hash", good.replace(
                "stage=beauty_after hash=abc123",
                "stage=beauty_after hash=def456"),
             "transparent/repair/decal wrote scene depth"),
            ("nonfar", finish_depth_log(nonfar=999),
             "baseline depth is empty"),
            ("no-decals", finish_depth_log(objects=0),
             "decal did not draw"),
            ("no-repair", finish_depth_log(repair=False),
             "repair blend/depth policy wrong"),
            ("repair-blend", finish_depth_log(repair_blend="0"),
             "repair blend/depth policy wrong"),
            ("repair-depth", finish_depth_log(repair_depth="1"),
             "repair blend/depth policy wrong"),
        )
        for name, log, message in cases:
            with self.subTest(name=name):
                with self.assertRaisesRegex(RuntimeError, message):
                    check.validate_depth_log("blend_off", log)

    def test_record_decal_metrics_rejects_bad_controls(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-decal-", dir="/tmp/opencode") as tmp:
            run = Path(tmp)
            base = np.zeros((20, 30, 4), dtype=np.float32)
            changed = np.ones((20, 30, 4), dtype=np.float32)
            metrics = check.record_decal_metrics(
                run, base, changed, changed.copy())
            self.assertEqual(metrics, {
                "visible": 600, "rgb_max": 0.0, "alpha_max": 0.0,
                "changed": 0})
            self.assertEqual(
                json.loads((run / "decal_report.json").read_text()),
                metrics)
            with self.assertRaisesRegex(
                    RuntimeError, "Decal witness did not cover"):
                check.record_decal_metrics(
                    run, base, base.copy(), base.copy())
            self.assertIn("decal_report.json", [
                path.name for path in run.iterdir()])
            rgb_bad = changed.copy()
            rgb_bad[0, 0, 0] += 1e-4
            with self.assertRaisesRegex(
                    RuntimeError, "Decal inherited roughness-alpha state"):
                check.record_decal_metrics(run, base, changed, rgb_bad)
            alpha_bad = changed.copy()
            alpha_bad[0, 0, 3] += 1e-4
            with self.assertRaisesRegex(
                    RuntimeError, "Decal inherited roughness-alpha state"):
                check.record_decal_metrics(run, base, changed, alpha_bad)

    def test_checks_run_cleanup_errors_and_primary_preservation(self):
        for name, configure, expected_error, expected_stderr, cancel in (
            ("success-close", {"close_error": OSError("close failed")},
             "close failed", "", False),
            ("success-empty-close", {"close_error": OSError()},
             "OSError", "", False),
            ("task-close", {"results": {
                **valid_checks_results(),
                "blit_reject": RuntimeError("injected blit failure"),
            }, "close_error": OSError("close failed")},
             "injected blit failure",
             "GLASS_REFRACTION_CHECK: FAIL — close failed", True),
            ("validation-empty-close", {"results": {
                **valid_checks_results(),
                "blit_accept": "REFRACTION_BG: accepted=0",
            }, "close_error": OSError()},
             "refraction copy did not publish an accepted blit",
             "GLASS_REFRACTION_CHECK: FAIL — OSError", True),
            ("interrupt-result", {"results": {
                **valid_checks_results(),
                "blit_reject": KeyboardInterrupt("interrupted"),
            }},
             "interrupted", "", True),
        ):
            with self.subTest(name=name):
                events = []
                fake = FakePool(events, **configure)
                outcome = self.run_checks_run(fake)
                self.assertIsInstance(outcome["error"], BaseException)
                self.assertIn(expected_error, str(outcome["error"]))
                self.assertEqual(outcome["stdout"], "")
                if expected_stderr:
                    self.assertIn(expected_stderr, outcome["stderr"])
                else:
                    self.assertEqual(outcome["stderr"], "")
                self.assertEqual(fake.closed, [cancel])
                if name.startswith("success"):
                    self.assertIn("report.json", outcome["files"])
                else:
                    self.assertEqual(outcome["files"], {})

    def test_checks_run_interrupt_during_close_propagates(self):
        events = []
        fake = FakePool(
            events, close_error=KeyboardInterrupt("interrupted"))
        outcome = self.run_checks_run(fake)
        self.assertIsInstance(outcome["error"], KeyboardInterrupt)
        self.assertEqual(str(outcome["error"]), "interrupted")
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(fake.closed, [False])
        self.assertIn("report.json", outcome["files"])

    def test_gate_source_manifest_matches_contract(self):
        source = (check.audit.ROOT / "scripts" /
                  "glass_refraction_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("hdr_frames", "hdr_pair", "frames=max(frames) + 1",
             "frames=max(frames) + 2"),
            ("hdr_width", "hdr_pair", "width=1024 if moved else 800",
             "width=1025 if moved else 800"),
            ("depth_timeout", "depth_capture", "timeout=180", "timeout=181"),
            ("blit_timeout", "blit_trace", "timeout=120", "timeout=121"),
            ("blit_editor_arg", "blit_trace", "'--gfx-editor'",
             "'--gfx'"),
            ("script_state", "scenario_env",
             'environment["GX_SCRIPT_STATE"] = "0"',
             'environment["GX_SCRIPT_STATE"] = "1"'),
            ("water_prefix", None, '"GX_WATER_", "GX_WAVETABLE_",',
             '"GX_WAVETABLE_",'),
            ("depth_arms", None,
             "DEPTH_ARMS = (\n"
             "    ('blend_off', False, 1.0),\n"
             "    ('opacity_one', True, 1.0),",
             "DEPTH_ARMS = (\n"
             "    ('opacity_one', True, 1.0),\n"
             "    ('blend_off', False, 1.0),"),
            ("close_cancel", "checks_run",
             "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
            ("hdr_threshold", "checks_run",
             "metrics[tag]['max'] > 0.0011",
             "metrics[tag]['max'] > 0.0022"),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
            ("main_guard", None,
             "if __name__ == '__main__':",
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


if __name__ == '__main__':
    unittest.main()
