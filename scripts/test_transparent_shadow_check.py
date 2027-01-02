#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the transparent-shadow predicate, fixture and mask bounds.
import ast
import contextlib
import hashlib
import io
import json
import os
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock
from pathlib import Path

import numpy as np

import transparent_shadow_check as check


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
    "GX_WATER_REFRACTION_TRACE", "GX_WATER_REFRACTION_PIXELS",
    "GX_WATER_REFRACTION_MISSING", "GX_WATER_DEPTH_TINT_DIAGNOSTIC",
    "GX_WATER_WADE_AUDIO", "GX_BG_TEST_EDIT", "GX_PHYSICS_TEST_EDIT",
    "GX_SKY_TEST_SAVE", "GX_SYNTH_TEST_SAVE", "GX_TEXTWRITER_TEST_EDIT",
    "GX_WAVETABLE_TEST_SAVE", "GX_GLASS_TEST_MOVE", "GX_GTAO",
    "GX_SCRIPT_DIR", "GX_SCRIPT_SCAN",
)
#ai: GX-I366 slice 1 — mixed control/route witness task order.
EXPECTED_TASK_ORDER = (
    "point_base_pair", "point_glass_pair",
    "point_layered_base_pair", "point_layered_glass_pair",
    "sun_base_pair", "sun_glass_pair",
    "point_mixed_control_pair", "point_mixed_pair",
    "point_layered_mixed_control_pair", "point_layered_mixed_pair",
)
EXPECTED_FIXTURE_CALLS = (
    mock.call(False, False, True, False),
    mock.call(True, False, True, False),
    mock.call(False, False, True, True),
    mock.call(True, False, True, True),
    mock.call(False, False, False, False),
    mock.call(True, False, False, False),
)
ARM_SIZES = {
    "point": (40, 50),
    "point_layered": (45, 54),
    "sun": (35, 60),
}
PASS_LINE = (
    "TRANSPARENT_SHADOW_CHECK: PASS sun diff=0 point diff=0 "
    "layered diff=0 mixed left/blend=4900/0 layered mixed "
    "left/blend=4900/0 (base 1225/1600/2025 px)\n")
EXPECTED_GATE_SOURCE_DIGEST = (
    "e487ea80b2af08ce229ac60edfa065c4af16dfb879464ce66a3bba01c1921853")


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


def valid_arm_images(label="point"):
    shadow_size, visible_size = ARM_SIZES[label]
    base_off = np.zeros((200, 200, 3), dtype=np.float32)
    base_off[80:80 + shadow_size, 80:80 + shadow_size] = 100.0
    base_on = np.zeros((200, 200, 3), dtype=np.float32)
    glass_off = base_off.copy()
    glass_off[0:visible_size, 0:visible_size] = 50.0
    glass_on = base_on.copy()
    glass_on[0:visible_size, 0:visible_size] = 50.0
    return base_off, base_on, glass_off, glass_on


#ai: GX-I366 slice 1 — synthetic mixed-material receiver/control images.
def valid_mixed_pair():
    off = np.zeros((200, 200, 3), dtype=np.float32)
    on = np.zeros((200, 200, 3), dtype=np.float32)
    off[60:130, 10:80] = 200.0
    on[60:130, 10:80] = 80.0
    off[70:100, 100:140] = (220.0, 170.0, 200.0)
    on[70:100, 100:140] = (220.0, 170.0, 200.0)
    return off, on


def valid_mixed_control_pair():
    off, on = valid_mixed_pair()
    off = off.copy()
    on = on.copy()
    off[60:130, 110:170] = 200.0
    on[60:130, 110:170] = 0.0
    return off, on


def expected_mixed_metrics():
    return {
        "left_count": 4900,
        "blend_count": 0,
        "blend_peak": 0.0,
        "visible": 1200,
        "allowed_blend": 24,
        "control_blend_count": 3500,
    }


def valid_results():
    results = {}
    for label in ("point", "point_layered", "sun"):
        base_off, base_on, glass_off, glass_on = valid_arm_images(label)
        results[f"{label}_base_pair"] = (base_off.copy(), base_on.copy())
        results[f"{label}_glass_pair"] = (glass_off.copy(), glass_on.copy())
    control_off, control_on = valid_mixed_control_pair()
    for label in ("point_mixed", "point_layered_mixed"):
        off, on = valid_mixed_pair()
        results[f"{label}_control_pair"] = (
            control_off.copy(), control_on.copy())
        results[f"{label}_pair"] = (off.copy(), on.copy())
    return results


def expected_metrics(label="point"):
    shadow_size, visible_size = ARM_SIZES[label]
    return {
        "base_count": shadow_size * shadow_size,
        "glass_count": shadow_size * shadow_size,
        "mask_diff": 0,
        "allowed": 100,
        "visible": visible_size * visible_size,
    }


class FakePool:
    def __init__(self, events, results=None, close_error=None,
                 layered_log="LAYERED_SHADOWS: active\n",
                 layered_glass_log=None, layered_mixed_log=None,
                 non_layered_log=None):
        self.events = events
        self.results = valid_results() if results is None else results
        self.close_error = close_error
        self.layered_log = layered_log
        self.layered_glass_log = (
            layered_log if layered_glass_log is None else layered_glass_log)
        self.layered_mixed_log = (
            layered_log if layered_mixed_log is None else layered_mixed_log)
        self.non_layered_log = non_layered_log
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
        run = Path(self.submitted[key][1][0])
        directory = run / key
        directory.mkdir(exist_ok=True)
        if key == "point_layered_base_pair":
            text = self.layered_log
        elif key == "point_layered_glass_pair":
            text = self.layered_glass_log
        elif key in ("point_layered_mixed_control_pair",
                     "point_layered_mixed_pair"):
            text = self.layered_mixed_log
        else:
            text = self.non_layered_log
        if key.startswith("point_layered_"):
            if "GL: layered shadows available=" not in text:
                text = "GL: layered shadows available=1\n" + text
        elif text is None:
            text = "GL: layered shadows available=0\nlog\n"
        (directory / "renderer.log").write_text(text)
        return value

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.close_error is not None:
            raise self.close_error


class TransparentShadowTests(unittest.TestCase):
    def test_native_routing_predicate(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-shadow-routing-", dir="/tmp/opencode") as temporary:
            check.native(Path(temporary))

    def test_source_wiring(self):
        check.source_checks()

    def test_point_fixture_has_refractive_glass_and_caster(self):
        document = check.fixture(True, True, True)
        self.assertEqual(len(document["models"]), 3)
        glass = document["models"][2]["params"]
        self.assertTrue(glass["enableRefraction"])
        self.assertTrue(glass["enableBlending"])
        self.assertEqual(glass["blendOpacity"], 1.0)
        self.assertTrue(document["lights"][0]["castShadows"])
        self.assertTrue(document["state"]["ENABLE_POINT_SHADOWS"])

    def test_layered_fixture_requests_layer_path(self):
        document = check.fixture(True, True, True, layered=True)
        self.assertTrue(document["state"]["ENABLE_LAYERED_SHADOWS"])
        self.assertTrue(document["state"]["ENABLE_POINT_SHADOWS"])
        self.assertTrue(document["models"][2]["params"]["enableRefraction"])

    def test_sun_fixture_enables_sun_shadows_only(self):
        document = check.fixture(False, True, False)
        self.assertEqual(document["lights"], [])
        self.assertTrue(document["sun"]["castShadows"])
        self.assertTrue(document["state"]["ENABLE_SHADOWS"])
        self.assertFalse(document["state"]["ENABLE_POINT_SHADOWS"])

    def test_shadow_metrics_accept_identical_masks(self):
        base_off = np.zeros((200, 200, 3), dtype=np.float32)
        base_off[80:120, 80:120] = 100.0
        base_on = np.zeros((200, 200, 3), dtype=np.float32)
        glass_off = base_off.copy()
        glass_off[0:50, 0:50] = 50.0
        glass_on = base_on.copy()
        metrics = check.shadow_metrics(
            base_off, base_on, glass_off, glass_on)
        self.assertEqual(metrics["base_count"], 1600)
        self.assertEqual(metrics["mask_diff"], 0)
        self.assertGreaterEqual(metrics["visible"], 1000)
        check.require_shadow_match("synthetic", metrics)

    def test_extra_glass_shadow_is_rejected(self):
        base_off = np.zeros((200, 200, 3), dtype=np.float32)
        base_off[80:120, 80:120] = 100.0
        base_on = np.zeros((200, 200, 3), dtype=np.float32)
        glass_off = base_off.copy()
        glass_off[0:50, 0:50] = 50.0
        glass_off[140:180, 140:180] = 100.0
        glass_on = base_on.copy()
        metrics = check.shadow_metrics(
            base_off, base_on, glass_off, glass_on)
        self.assertGreater(metrics["mask_diff"], metrics["allowed"])
        with self.assertRaisesRegex(RuntimeError, "glass changed the shadow mask"):
            check.require_shadow_match("synthetic", metrics)

    #ai: GX-I366 slice 1 — mixed material metrics and negative controls.
    def test_mixed_metrics_accept_and_reject_blend_shadow(self):
        off, on = valid_mixed_pair()
        control_off, control_on = valid_mixed_control_pair()
        metrics = check.mixed_metrics(off, on, control_off, control_on)
        self.assertEqual(metrics, expected_mixed_metrics())
        check.require_mixed_metrics("synthetic", metrics)
        shadowed_off = off.copy()
        shadowed_off[60:130, 110:170] = 200.0
        shadowed = check.mixed_metrics(
            shadowed_off, on, control_off, control_on)
        self.assertGreater(shadowed["blend_count"],
                           shadowed["allowed_blend"])
        with self.assertRaisesRegex(RuntimeError,
                                    "mixed BLEND primitive cast shadow"):
            check.require_mixed_metrics("synthetic", shadowed)
        missing = check.mixed_metrics(off, off, control_off, control_on)
        with self.assertRaisesRegex(RuntimeError,
                                    "mixed opaque primitive shadow missing"):
            check.require_mixed_metrics("synthetic", missing)
        no_visible_off = off.copy()
        no_visible_off[70:100, 100:140] = 0.0
        no_visible = check.mixed_metrics(
            no_visible_off, on, control_off, control_on)
        with self.assertRaisesRegex(RuntimeError,
                                    "BLEND primitive did not affect the scene"):
            check.require_mixed_metrics("synthetic", no_visible)
        misplaced_off = off.copy()
        misplaced_off[70:100, 100:140] = 0.0
        misplaced_off[70:100, 10:50] = (220.0, 170.0, 200.0)
        misplaced = check.mixed_metrics(
            misplaced_off, on, control_off, control_on)
        self.assertEqual(misplaced["visible"], 0)
        with self.assertRaisesRegex(RuntimeError,
                                    "BLEND primitive did not affect the scene"):
            check.require_mixed_metrics("synthetic", misplaced)
        no_control = check.mixed_metrics(off, on, off, on)
        self.assertEqual(no_control["control_blend_count"], 0)
        with self.assertRaisesRegex(
                RuntimeError,
                "mixed opaque control did not cast blend-side shadow"):
            check.require_mixed_metrics("synthetic", no_control)

    #ai: GX-I366 slice 1 — mixed GLB fixture, opaque control and triangle winding.
    def test_mixed_glb_fixture_is_opaque_plus_blend(self):
        document, binary = check.build_mixed_glb()
        self.assertEqual([material["name"] for material in document["materials"]],
                         ["Opaque", "Blend"])
        self.assertNotIn("alphaMode", document["materials"][0])
        self.assertEqual(document["materials"][1]["alphaMode"], "BLEND")
        self.assertEqual(len(document["meshes"][0]["primitives"]), 2)
        self.assertEqual(len(document["meshes"][0]["primitives"]),
                         len(document["materials"]))
        self.assertEqual(binary, check.build_mixed_glb()[1])
        control, control_binary = check.build_mixed_glb(False)
        self.assertNotIn("alphaMode", control["materials"][1])
        self.assertEqual(control["materials"][1]["pbrMetallicRoughness"]
                         ["baseColorFactor"][3], 1.0)
        self.assertEqual(control_binary, check.build_mixed_glb(False)[1])

        def accessor(doc, blob, index, width):
            entry = doc["accessors"][index]
            view = doc["bufferViews"][entry["bufferView"]]
            start = view.get("byteOffset", 0) + entry.get("byteOffset", 0)
            if entry["componentType"] == 5126:
                values = np.frombuffer(
                    blob, dtype="<f4", count=entry["count"] * width,
                    offset=start)
            else:
                values = np.frombuffer(
                    blob, dtype="<u2", count=entry["count"] * width,
                    offset=start)
            return values.reshape(-1, width) if width > 1 else values

        for primitive in document["meshes"][0]["primitives"]:
            positions = accessor(document, binary,
                                 primitive["attributes"]["POSITION"], 3)
            normals = accessor(document, binary,
                               primitive["attributes"]["NORMAL"], 3)
            indices = accessor(document, binary, primitive["indices"], 1)
            for a, b, c in indices.astype(int).reshape(-1, 3):
                cross = np.cross(positions[b] - positions[a],
                                 positions[c] - positions[a])
                self.assertGreater(float(np.dot(cross, normals[a])), 0.0)

        with tempfile.TemporaryDirectory(
                prefix="gx-mixed-glb-", dir="/tmp/opencode") as temporary:
            path = check.write_mixed_glb(Path(temporary) / "mixed.glb")
            self.assertEqual(path.read_bytes(), check.write_mixed_glb(
                Path(temporary) / "mixed2.glb").read_bytes())
            control_path = check.write_mixed_glb(
                Path(temporary) / "control.glb", False)
            self.assertEqual(control_path.read_bytes(), check.write_mixed_glb(
                Path(temporary) / "control2.glb", False).read_bytes())
            fixture = check.mixed_fixture(path, True, True)
        self.assertEqual(fixture["models"][1]["path"], str(path))
        self.assertEqual(fixture["models"][1]["name"], "MixedCaster")
        self.assertIs(fixture["state"]["ENABLE_POINT_SHADOWS"], False)
        self.assertTrue(fixture["state"]["ENABLE_LAYERED_SHADOWS"])
        self.assertEqual(fixture["lights"][0]["type"], 1)

    # [ai: idea=GX-I349] paired shadow temporal-capture control.
    def test_capture_pair_uses_temporal_frames_and_shadow_toggle(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-transparent-pair-") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            calls = []
            dock = "GFX_DOCK: probe viewport=(1,2,3,4)"

            def fake_run(scene, env, **kwargs):
                directory = Path(env["GX_TEMPORAL_CAPTURE"])
                frames = directory / "frames"
                frames.mkdir(exist_ok=True)
                entries = []
                for index, frame in enumerate((40, 79)):
                    relative = f"frames/{index:06d}.png"
                    (directory / relative).write_bytes(b"")
                    entries.append({
                        "index": index, "frame": frame, "path": relative})
                (directory / "capture.json").write_text(
                    json.dumps({"frames": entries}))
                sun = int("GX_T_SHADOWS_FROM" in env)
                point = int("GX_T_POINT_SHADOWS_FROM" in env)
                marker = (
                    f"SHADOW_TEST_ON: frame=40 sun={sun} point={point}\n"
                    "AUTOEXPOSURE_RESET: frame=40\n" + dock)
                calls.append((scene, env, kwargs))
                return SimpleNamespace(stdout=marker)

            def fake_load(path):
                value = 10.0 if Path(path).name == "000000.png" else 20.0
                return np.full((8, 8, 3), value, dtype=np.float32)

            ambient = {
                "GX_LAYERED_SHADOWS": "1",
                "GX_GL43_CONTEXT": "1",
                "GX_GLASS_TEST_MOVE": "camera",
                "GX_GTAO": "0",
                "GX_SCRIPT_DIR": "/ambient/scripts",
                "GX_SCRIPT_STATE": "/ambient/state.json",
                "GX_LOG_FILE": "/ambient/log.txt",
                "GX_WATER_DEPTH_TINT_DIAGNOSTIC": "1",
                "GX_RAW_OUTPUT": "1",
            }
            with mock.patch.dict(os.environ, ambient):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene", side_effect=fake_run), \
                        mock.patch.object(
                            check.audit, "load_rgb", side_effect=fake_load):
                    sun_off, sun_on = check.capture_pair(
                        run, "sun_pair", check.fixture(False, False, False),
                        Path("/unused"), False)
                    point_off, point_on = check.capture_pair(
                        run, "point_pair", check.fixture(False, False, True),
                        Path("/unused"), True)
                    lay_off, lay_on = check.capture_pair(
                        run, "layered_pair",
                        check.fixture(True, False, True, True),
                        Path("/unused"), True, True)
                self.assertEqual(dict(os.environ), before)

            self.assertEqual(sun_off.shape, (4, 3, 3))
            self.assertEqual(sun_on.shape, (4, 3, 3))
            self.assertTrue(np.all(sun_off == 10.0))
            self.assertTrue(np.all(sun_on == 20.0))
            self.assertEqual(point_off.shape, (4, 3, 3))
            self.assertEqual(point_on.shape, (4, 3, 3))
            self.assertTrue(np.all(point_off == 10.0))
            self.assertTrue(np.all(point_on == 20.0))
            self.assertEqual(lay_off.shape, (4, 3, 3))
            self.assertEqual(lay_on.shape, (4, 3, 3))
            sun_env = calls[0][1]
            self.assertEqual(sun_env["GX_T_SHADOWS_FROM"], "40")
            self.assertEqual(sun_env["GX_T_AUTOEXPOSURE_RESET_FROM"], "40")
            self.assertNotIn("GX_T_POINT_SHADOWS_FROM", sun_env)
            self.assertEqual(sun_env["GX_CAPTURE_START"], "40")
            self.assertEqual(sun_env["GX_CAPTURE_FRAMES"], "2")
            self.assertEqual(sun_env["GX_CAPTURE_EVERY"], "39")
            self.assertEqual(calls[0][2]["frames"], 80)
            self.assertEqual(calls[0][2]["shot_frame"], 40)
            self.assertTrue(calls[0][2]["screenshot_after"])
            self.assertEqual(calls[0][2]["profile_label"],
                             "transparent-shadow:sun_pair")
            for env in (sun_env, calls[1][1], calls[2][1]):
                self.assertIsInstance(env, check.audit.SceneEnvironment)
                self.assertEqual(env["GX_SCRIPT_STATE"], "0")
                for key in ("GX_GLASS_TEST_MOVE", "GX_GTAO",
                            "GX_SCRIPT_DIR", "GX_LOG_FILE",
                            "GX_WATER_DEPTH_TINT_DIAGNOSTIC",
                            "GX_RAW_OUTPUT"):
                    self.assertNotIn(key, env)
            self.assertNotIn("GX_LAYERED_SHADOWS", sun_env)
            self.assertNotIn("GX_GL43_CONTEXT", sun_env)
            point_env = calls[1][1]
            self.assertEqual(point_env["GX_T_POINT_SHADOWS_FROM"], "40")
            self.assertNotIn("GX_T_SHADOWS_FROM", point_env)
            self.assertNotIn("GX_LAYERED_SHADOWS", point_env)
            self.assertNotIn("GX_GL43_CONTEXT", point_env)
            lay_env = calls[2][1]
            self.assertEqual(lay_env["GX_T_POINT_SHADOWS_FROM"], "40")
            self.assertNotIn("GX_T_SHADOWS_FROM", lay_env)
            self.assertEqual(lay_env["GX_LAYERED_SHADOWS"], "1")
            self.assertEqual(lay_env["GX_GL43_CONTEXT"], "1")
            preset = json.loads(
                (run / "sun_pair" / "input.json").read_text())
            self.assertIs(preset["state"]["ENABLE_SHADOWS"], False)
            self.assertIs(preset["state"]["ENABLE_POINT_SHADOWS"], False)
            self.assertEqual(
                [entry["frame"] for entry in json.loads(
                    (run / "sun_pair" / "capture.json").read_text())["frames"]],
                [40, 79])

    def test_capture_pair_rejects_missing_witness_or_bad_manifest(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-transparent-pair-") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()

            def bad_run(log_marker=True, reset_marker=True,
                        bad_frames=False, bad_index=False, bad_paths=False,
                        missing_manifest=False, missing_image=False):
                def fake_run(scene, env, **kwargs):
                    directory = Path(env["GX_TEMPORAL_CAPTURE"])
                    (directory / "frames").mkdir(exist_ok=True)
                    entries = []
                    for index, frame in enumerate((40, 79)):
                        relative = f"frames/{index:06d}.png"
                        if not (bad_paths and index == 1):
                            (directory / relative).write_bytes(b"")
                        entries.append({
                            "index": (index + (1 if bad_index
                                               and index == 0 else 0)),
                            "frame": frame + (1 if bad_frames else 0),
                            "path": ("../escaped.png" if bad_paths
                                     and index == 1 else relative)})
                    if not missing_manifest:
                        (directory / "capture.json").write_text(
                            json.dumps({"frames": entries}))
                    lines = []
                    if log_marker:
                        lines.append("SHADOW_TEST_ON: frame=40 sun=1 point=0")
                    if reset_marker:
                        lines.append("AUTOEXPOSURE_RESET: frame=40")
                    if missing_image:
                        (directory / "frames" / "000001.png").unlink(
                            missing_ok=True)
                    lines.append("GFX_DOCK: probe viewport=(1,2,3,4)")
                    return SimpleNamespace(stdout="\n".join(lines))
                return fake_run

            cases = (
                ({"log_marker": False}, "shadow toggle witness missing"),
                ({"reset_marker": False},
                 "auto-exposure reset witness missing"),
                ({"bad_frames": True}, "capture frames did not match"),
                ({"bad_index": True}, "capture indices did not match"),
                ({"bad_paths": True}, "capture paths did not match"),
                ({"missing_manifest": True},
                 "temporal capture manifest missing"),
                ({"missing_image": True}, "capture frame missing"),
            )
            for index, (options, pattern) in enumerate(cases):
                with mock.patch.object(
                        check.audit, "run_scene",
                        side_effect=bad_run(**options)), \
                        mock.patch.object(
                            check.audit, "load_rgb",
                            side_effect=lambda path: np.zeros(
                                (4, 4, 3), dtype=np.float32)):
                    with self.assertRaisesRegex(RuntimeError, pattern):
                        check.capture_pair(
                            run, f"bad-{index}",
                            check.fixture(False, False, False),
                            Path("/unused"), False)


class TransparentShadowParallelTests(unittest.TestCase):
    def run_checks(self, fake):
        with tempfile.TemporaryDirectory(
                prefix="gx-shadow-checks-", dir="/tmp/opencode") as tmp:
            out = Path(tmp) / "out"
            stdout = io.StringIO()
            stderr = io.StringIO()
            native_mock = mock.Mock(
                side_effect=lambda _run: fake.events.append(("native",)))
            source_mock = mock.Mock(
                side_effect=lambda: fake.events.append(("source",)))

            def fixture_doc(glass, shadows, point, layered=False):
                return {
                    "glass": glass, "shadows": shadows, "point": point,
                    "layered": layered,
                }

            fixture_mock = mock.Mock(side_effect=fixture_doc)
            mixed_mock = mock.Mock(side_effect=lambda path, point=True,
                                   layered=False: {
                                       "mixed": str(path), "point": point,
                                       "layered": layered})
            error = None
            report = None
            report_count = 0
            with mock.patch.object(
                    check, "ScenarioPool", return_value=fake):
                with mock.patch.object(check, "native", native_mock):
                    with mock.patch.object(
                            check, "source_checks", source_mock):
                        with mock.patch.object(
                                check, "fixture", fixture_mock):
                            with mock.patch.object(
                                    check, "mixed_fixture", mixed_mock):
                                with contextlib.redirect_stdout(stdout):
                                    with contextlib.redirect_stderr(stderr):
                                        try:
                                            check.checks(
                                                out, Path("/fake/gX_build"))
                                        except BaseException as caught:
                                            error = caught
            if out.exists():
                reports = sorted(out.glob("run_*/report.json"))
                report_count = len(reports)
                if reports:
                    report = json.loads(reports[0].read_text())
            return {
                "error": error,
                "stdout": stdout.getvalue(),
                "stderr": stderr.getvalue(),
                "report": report,
                "report_count": report_count,
                "events": fake.events,
                "native_mock": native_mock,
                "source_mock": source_mock,
                "fixture_mock": fixture_mock,
                "mixed_mock": mixed_mock,
            }

    def test_parallel_constants_manifest_and_cpu_entry(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(
            (check.WIDTH, check.HEIGHT, check.FRAME,
             check.PAIR_OFF_FRAME, check.PAIR_ON_FRAME,
             check.PAIR_TOGGLE_FRAME),
            (1024, 768, 40, 40, 79, 40))
        self.assertEqual(
            (check.SHADOW_DELTA, check.ROI_TOP, check.ROI_BOTTOM,
             check.ROI_X0, check.ROI_X1),
            (15.0, 0.30, 0.95, 0.05, 0.95))
        manifest = (
            check.ROOT / "scripts" / "fixtures" /
            "check_cpu_tests.txt").read_text().splitlines()
        self.assertIn(
            "python3 -m unittest discover -s scripts "
            "-p test_transparent_shadow_check.py", manifest)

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
        self.assertNotIn("GX_SCRIPT_STATE", raw)
        overrides = {
            "GX_FIXED_DT": "0.0166666667",
            "GX_GFX_PRESET_LOAD": "/scenario/preset.json",
            "GX_T_SHADOWS_FROM": "40",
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

    def test_checks_success_submits_and_validates_in_order(self):
        events = []
        fake = FakePool(events)
        outcome = self.run_checks(fake)
        self.assertIsNone(outcome["error"])
        self.assertEqual(outcome["stdout"], PASS_LINE)
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(events[0], ("native",))
        self.assertEqual(events[1], ("source",))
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
        self.assertEqual(outcome["report_count"], 1)
        self.assertEqual(outcome["report"], {
            "point": expected_metrics("point"),
            "point_layered": expected_metrics("point_layered"),
            "sun": expected_metrics("sun"),
            "point_mixed": expected_mixed_metrics(),
            "point_layered_mixed": expected_mixed_metrics(),
        })
        self.assertEqual(
            outcome["fixture_mock"].call_args_list,
            list(EXPECTED_FIXTURE_CALLS))
        run = fake.submissions[0][2][0]
        outcome["native_mock"].assert_called_once_with(run)
        outcome["source_mock"].assert_called_once_with()
        binary = Path("/fake/gX_build")
        fixture_args = [
            call.args for call in outcome["fixture_mock"].call_args_list]
        expected_specs = (
            ("point_base_pair", True, False),
            ("point_glass_pair", True, False),
            ("point_layered_base_pair", True, True),
            ("point_layered_glass_pair", True, True),
            ("sun_base_pair", False, False),
            ("sun_glass_pair", False, False),
        )
        for submission, fixture_call, (tag, point, layered) in zip(
                fake.submissions[:6], fixture_args, expected_specs):
            key, function, args, kwargs = submission
            self.assertEqual(key, tag)
            self.assertIs(function, check.capture_pair)
            self.assertEqual(args, (
                run, tag,
                {"glass": fixture_call[0], "shadows": fixture_call[1],
                 "point": fixture_call[2], "layered": fixture_call[3]},
                binary, point, layered))
            self.assertEqual(kwargs, {})
        self.assertEqual(
            fixture_args,
            [(call.args[0], call.args[1], call.args[2], call.args[3])
             for call in EXPECTED_FIXTURE_CALLS])
        mixed_glb = run / "mixed_caster.glb"
        mixed_control = run / "mixed_control.glb"
        mixed_specs = (
            ("point_mixed_control_pair", mixed_control, False),
            ("point_mixed_pair", mixed_glb, False),
            ("point_layered_mixed_control_pair", mixed_control, True),
            ("point_layered_mixed_pair", mixed_glb, True),
        )
        for submission, (tag, path, layered) in zip(
                fake.submissions[6:], mixed_specs):
            key, function, args, kwargs = submission
            self.assertEqual(key, tag)
            self.assertIs(function, check.capture_pair)
            self.assertEqual(args, (
                run, tag,
                {"mixed": str(path), "point": True, "layered": layered},
                binary, True, layered))
            self.assertEqual(kwargs, {})
        self.assertEqual(
            outcome["mixed_mock"].call_args_list,
            [mock.call(mixed_control, True, False),
             mock.call(mixed_glb, True, False),
             mock.call(mixed_control, True, True),
             mock.call(mixed_glb, True, True)])

    def test_checks_task_failure_cancels_pool_and_skips_report(self):
        events = []
        results = valid_results()
        results["point_glass_pair"] = RuntimeError(
            "injected shadow failure")
        fake = FakePool(events, results=results)
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], RuntimeError)
        self.assertEqual(str(outcome["error"]), "injected shadow failure")
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(
            fake.result_keys, ["point_base_pair", "point_glass_pair"])
        self.assertEqual(fake.closed, [True])
        self.assertEqual(outcome["events"][-1], ("close", True))
        self.assertEqual(outcome["report_count"], 0)

    def test_checks_layered_activation_and_validation_failures(self):
        events = []
        fake = FakePool(events, layered_log="no layer marker\n")
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], RuntimeError)
        self.assertIn("point_layered: layered path did not activate",
                      str(outcome["error"]))
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(fake.result_keys, list(EXPECTED_TASK_ORDER[:4]))
        self.assertEqual(fake.closed, [True])
        self.assertEqual(outcome["report_count"], 1)
        self.assertEqual(list(outcome["report"]), ["point"])

        events = []
        fake = FakePool(
            events, layered_glass_log="no glass layer marker\n")
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], RuntimeError)
        self.assertIn("point_layered: layered path did not activate",
                      str(outcome["error"]))
        self.assertEqual(fake.result_keys, list(EXPECTED_TASK_ORDER[:4]))
        self.assertEqual(fake.closed, [True])
        self.assertEqual(list(outcome["report"]), ["point"])

        events = []
        fake = FakePool(
            events, layered_mixed_log="no mixed layer marker\n")
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], RuntimeError)
        self.assertIn("point_layered_mixed: layered path did not activate",
                      str(outcome["error"]))
        self.assertEqual(fake.result_keys, list(EXPECTED_TASK_ORDER))
        self.assertEqual(fake.closed, [True])
        self.assertEqual(list(outcome["report"]), [
            "point", "point_layered", "sun", "point_mixed"])

        events = []
        fake = FakePool(
            events, non_layered_log=(
                "GL: layered shadows available=1\n"
                "LAYERED_SHADOWS: active\n"))
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], RuntimeError)
        self.assertIn("point: layered path activated unexpectedly",
                      str(outcome["error"]))
        self.assertEqual(fake.result_keys, list(EXPECTED_TASK_ORDER[:2]))
        self.assertEqual(fake.closed, [True])
        self.assertEqual(outcome["report_count"], 0)

        events = []
        fake = FakePool(
            events, layered_log=(
                "GL: layered shadows available=1\n"
                "LAYERED_SHADOWS: active\n"
                "LAYERED_SHADOWS: fallback=skinned\n"))
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], RuntimeError)
        self.assertIn("unexpected skinned fallback on static fixture",
                      str(outcome["error"]))
        self.assertEqual(fake.result_keys, list(EXPECTED_TASK_ORDER[:4]))
        self.assertEqual(fake.closed, [True])
        self.assertEqual(outcome["report_count"], 1)

        events = []
        fake = FakePool(
            events, non_layered_log=(
                "GL: layered shadows available=0\n"
                "LAYERED_SHADOWS: fallback=skinned\n"))
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], RuntimeError)
        self.assertIn("unexpected skinned fallback on static fixture",
                      str(outcome["error"]))
        self.assertEqual(fake.result_keys, list(EXPECTED_TASK_ORDER[:2]))
        self.assertEqual(fake.closed, [True])
        self.assertEqual(outcome["report_count"], 0)

        zero = np.zeros((200, 200, 3), dtype=np.float32)
        for label in ("point", "point_layered", "sun"):
            with self.subTest(validation_arm=label):
                results = valid_results()
                results[f"{label}_base_pair"] = (zero, zero)
                results[f"{label}_glass_pair"] = (zero, zero)
                events = []
                fake = FakePool(events, results=results)
                outcome = self.run_checks(fake)
                self.assertIsInstance(outcome["error"], RuntimeError)
                self.assertIn(
                    f"{label}: opaque caster shadow too small (0 px)",
                    str(outcome["error"]))
                self.assertEqual(outcome["stdout"], "")
                self.assertEqual(outcome["stderr"], "")
                self.assertEqual(fake.result_keys, list(EXPECTED_TASK_ORDER))
                self.assertEqual(fake.closed, [True])
                self.assertEqual(outcome["report_count"], 1)
                self.assertEqual(
                    list(outcome["report"]),
                    ["point", "point_layered", "sun", "point_mixed",
                     "point_layered_mixed"])
                for arm in ("point", "point_layered", "sun"):
                    if arm == label:
                        self.assertEqual(outcome["report"][arm], {
                            "base_count": 0, "glass_count": 0,
                            "mask_diff": 0, "allowed": 100,
                            "visible": 0})
                    else:
                        self.assertEqual(
                            outcome["report"][arm],
                            expected_metrics(arm))
                for arm in ("point_mixed", "point_layered_mixed"):
                    self.assertEqual(outcome["report"][arm],
                                     expected_mixed_metrics())

    def test_require_shadow_match_rejects_small_or_invisible_controls(self):
        with self.assertRaisesRegex(
                RuntimeError, "opaque caster shadow too small"):
            check.require_shadow_match("small", {
                "base_count": 999, "glass_count": 1000, "mask_diff": 0,
                "allowed": 100, "visible": 2000})
        with self.assertRaisesRegex(
                RuntimeError, "glass model did not affect the scene"):
            check.require_shadow_match("invisible", {
                "base_count": 1000, "glass_count": 1000, "mask_diff": 0,
                "allowed": 100, "visible": 999})

    def test_checks_cleanup_errors_and_primary_preservation(self):
        zero = np.zeros((200, 200, 3), dtype=np.float32)
        bad_point = valid_results()
        bad_point["point_base_pair"] = (zero, zero)
        bad_point["point_glass_pair"] = (zero, zero)
        for name, configure, expected_error, expected_stderr, cancel, reports in (
            ("success-close", {"close_error": OSError("close failed")},
             "close failed", "", False, 1),
            ("success-empty-close", {"close_error": OSError()},
             "OSError", "", False, 1),
            ("task-close", {"results": {
                **valid_results(),
                "point_glass_pair": RuntimeError(
                    "injected shadow failure"),
            }, "close_error": OSError("close failed")},
             "injected shadow failure",
             "TRANSPARENT_SHADOW_CHECK: FAIL — close failed", True, 0),
            ("validation-empty-close", {"results": bad_point,
                                        "close_error": OSError()},
             "opaque caster shadow too small",
             "TRANSPARENT_SHADOW_CHECK: FAIL — OSError", True, 1),
            ("interrupt-result", {"results": {
                **valid_results(),
                "point_glass_pair": KeyboardInterrupt("interrupted"),
            }},
             "interrupted", "", True, 0),
        ):
            with self.subTest(name=name):
                events = []
                fake = FakePool(events, **configure)
                outcome = self.run_checks(fake)
                self.assertIsInstance(outcome["error"], BaseException)
                self.assertIn(expected_error, str(outcome["error"]))
                self.assertEqual(outcome["stdout"], "")
                if expected_stderr:
                    self.assertIn(expected_stderr, outcome["stderr"])
                else:
                    self.assertEqual(outcome["stderr"], "")
                self.assertEqual(fake.closed, [cancel])
                self.assertEqual(outcome["report_count"], reports)

    def test_checks_interrupt_during_close_propagates(self):
        events = []
        fake = FakePool(
            events, close_error=KeyboardInterrupt("interrupted"))
        outcome = self.run_checks(fake)
        self.assertIsInstance(outcome["error"], KeyboardInterrupt)
        self.assertEqual(str(outcome["error"]), "interrupted")
        self.assertEqual(outcome["stdout"], "")
        self.assertEqual(outcome["stderr"], "")
        self.assertEqual(fake.closed, [False])
        self.assertEqual(outcome["report_count"], 1)

    def test_source_checks_rejects_missing_wiring(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-shadow-source-", dir="/tmp/opencode") as tmp:
            root = Path(tmp)
            for relative in (
                    "src/renderer/gfx/glass_contract.h",
                    "src/renderer/gfx/gfx_render.c",
                    "src/renderer/gfx/draw.c",
                    "src/renderer/gfx/model.c"):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("")
            with mock.patch.object(check, "ROOT", root):
                with self.assertRaisesRegex(
                        RuntimeError,
                        "shared transparency predicates are missing"):
                    check.source_checks()

    def test_gate_source_manifest_matches_contract(self):
        source = (check.ROOT / "scripts" /
                  "transparent_shadow_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("capture_frames", "capture_pair",
             "frames=PAIR_ON_FRAME + 1", "frames=PAIR_ON_FRAME + 2"),
            ("capture_shot", "capture_pair",
             "shot_frame=PAIR_OFF_FRAME", "shot_frame=PAIR_OFF_FRAME + 1"),
            ("capture_timeout", "capture_pair", "timeout=180",
             "timeout=181"),
            ("capture_editor", "capture_pair", '"--gfx-editor"',
             '"--gfx"'),
            ("capture_every", "capture_pair",
             '"GX_CAPTURE_EVERY": str(PAIR_ON_FRAME - PAIR_OFF_FRAME),',
             '"GX_CAPTURE_EVERY": str(PAIR_ON_FRAME - PAIR_OFF_FRAME + 1),'),
            ("capture_frames_hook", "capture_pair",
             '"GX_CAPTURE_FRAMES": "2",', '"GX_CAPTURE_FRAMES": "3",'),
            ("script_state", "scenario_env",
             'environment["GX_SCRIPT_STATE"] = "0"',
             'environment["GX_SCRIPT_STATE"] = "1"'),
            ("water_prefix", None,
             '"GX_TEXTWRITER_", "GX_THEME_", "GX_WATER_", "GX_WAVETABLE_",',
             '"GX_TEXTWRITER_", "GX_THEME_", "GX_WAVETABLE_",'),
            ("layered_marker", None,
             'LAYERED_MARKER = "LAYERED_SHADOWS: active"',
             'LAYERED_MARKER = "LAYERED_SHADOWS: inactive"'),
            ("shadow_delta", None, "SHADOW_DELTA = 15.0",
             "SHADOW_DELTA = 14.0"),
            ("roi_top", None, "ROI_TOP = 0.30", "ROI_TOP = 0.31"),
            ("mixed_left_boundary", None, "MIXED_LEFT_X1 = 0.45",
             "MIXED_LEFT_X1 = 0.50"),
            ("mixed_blend_visible", "require_mixed_metrics",
             'if metrics["visible"] < MIXED_MIN_VISIBLE:',
             'if metrics["visible"] < 1:'),
            ("mixed_control_required", "require_mixed_metrics",
             'if metrics["control_blend_count"] < MIXED_MIN_CONTROL:',
             'if metrics["control_blend_count"] < 0:'),
            ("close_cancel", "checks", "scenarios.close(cancel=failed)",
             "scenarios.close(cancel=False)"),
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
