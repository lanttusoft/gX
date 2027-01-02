#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the cutout-shadow gate: synthetic mask
#   separation, cutoff controls, fixture wiring and GLB regeneration.
#ai: GX-I261 — paired off/on temporal-capture controls.
"""Unit tests for the alpha-tested cutout shadow gate."""

from concurrent.futures import ThreadPoolExecutor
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
from unittest import mock
import unittest

import numpy as np

import cutout_shadow_check as check
import gen_foliage_cards as cards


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
)
#ai: GX-I366 slice 1 — source-MASK and layered cutout witness order.
EXPECTED_PAIR_ORDER = tuple(
    f"{mode}_{tag}" for mode in ("sun", "point", "point_layered")
    for tag in ("opaque", "cutout", "discard", "albedo", "cutout_repeat")
) + ("point_source_mask", "point_layered_source_mask")
EXPECTED_GATE_SOURCE_DIGEST = (
    "fa9607771342bb1ef64c3786d98b30f0d1d321151c6531ea8999bef2267aff45")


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


SIZE = 240
OPAQUE_RECT = (90, 150, 60, 180)
HOLE_STRIPES = (
    (90, 150, 80, 88),
    (90, 150, 100, 108),
    (90, 150, 120, 128),
    (90, 150, 140, 148),
)


def floor_image(shadow=None, holes=(), dark=None):
    data = np.full((SIZE, SIZE), 200.0, dtype=np.float32)
    if shadow:
        y0, y1, x0, x1 = shadow
        data[y0:y1, x0:x1] = 80.0
    for hy0, hy1, hx0, hx1 in holes:
        data[hy0:hy1, hx0:hx1] = 200.0
    if dark:
        y0, y1, x0, x1 = dark
        data[y0:y1, x0:x1] = 5.0
    return data


def matrix():
    opaque_off = floor_image()
    opaque_on = floor_image(OPAQUE_RECT)
    cutout_off = floor_image()
    cutout_on = floor_image(OPAQUE_RECT, HOLE_STRIPES)
    discard_off = floor_image()
    discard_on = floor_image()
    repeat_on = cutout_on.copy()
    return (opaque_off, opaque_on, cutout_off, cutout_on,
            discard_off, discard_on, repeat_on)


def measured(matrix_values):
    return check.metrics(*matrix_values)


class CutoutShadowMetricsTests(unittest.TestCase):
    def test_cutout_separates_from_opaque(self):
        result = measured(matrix())
        self.assertGreater(result["opaque_count"], 3000)
        self.assertGreater(result["cutout_count"], 800)
        self.assertLess(result["ratio"], 0.9)
        self.assertGreater(result["holes"], 300)
        self.assertEqual(result["outside"], 0)
        self.assertEqual(result["discard_count"], 0)
        check.require_metrics(result)

    def test_identical_cutout_is_rejected(self):
        values = list(matrix())
        values[3] = values[1].copy()
        with self.assertRaisesRegex(RuntimeError, "ratio"):
            check.require_metrics(measured(values))

    def test_empty_cutout_shadow_is_rejected(self):
        values = list(matrix())
        values[3] = floor_image()
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.require_metrics(measured(values))

    def test_shadow_outside_opaque_silhouette_is_rejected(self):
        values = list(matrix())
        values[3] = floor_image(OPAQUE_RECT, HOLE_STRIPES)
        values[3][170:190, 60:100] = 80.0
        with self.assertRaisesRegex(RuntimeError, "leaked"):
            check.require_metrics(measured(values))

    def test_cutoff_above_one_removes_the_shadow(self):
        values = list(matrix())
        values[5] = values[1].copy()
        with self.assertRaisesRegex(RuntimeError, "cutoff 1.01"):
            check.require_metrics(measured(values))

    def test_repeat_mismatch_is_rejected(self):
        values = list(matrix())
        values[6] = values[6].copy()
        values[6][100, 100] += 2.0
        with self.assertRaisesRegex(RuntimeError, "identical"):
            check.require_metrics(measured(values))

    def test_tiny_opaque_shadow_is_rejected(self):
        values = list(matrix())
        values[1] = floor_image((90, 92, 60, 62))
        with self.assertRaisesRegex(RuntimeError, "too small"):
            check.require_metrics(measured(values))

    def test_dark_card_pixels_are_not_floor(self):
        values = list(matrix())
        values[1] = values[1].copy()
        values[1][OPAQUE_RECT[0]:OPAQUE_RECT[1], 40:60] = 5.0
        values[0] = values[0].copy()
        values[0][OPAQUE_RECT[0]:OPAQUE_RECT[1], 40:60] = 5.0
        result = measured(values)
        self.assertEqual(result["opaque_count"],
                         (OPAQUE_RECT[1] - OPAQUE_RECT[0])
                         * (OPAQUE_RECT[3] - OPAQUE_RECT[2]))

    def test_shadow_outside_roi_is_ignored(self):
        values = list(matrix())
        values[1] = values[1].copy()
        values[1][0:40, 60:180] = 80.0
        self.assertEqual(measured(values)["opaque_count"],
                         (OPAQUE_RECT[1] - OPAQUE_RECT[0])
                         * (OPAQUE_RECT[3] - OPAQUE_RECT[2]))

    def test_shape_mismatch_is_rejected(self):
        values = list(matrix())
        values[5] = np.zeros((SIZE + 1, SIZE), dtype=np.float32)
        with self.assertRaisesRegex(RuntimeError, "size mismatch"):
            measured(values)


class CutoutFixtureTests(unittest.TestCase):
    def test_cutout_fixture_carries_the_mask_and_cutoff(self):
        document = check.fixture(0.5, True)
        cards_entry = next(entry for entry in document["models"]
                           if entry.get("name") == "FoliageCards")
        params = cards_entry["params"]
        self.assertEqual(cards_entry["path"], check.CARDS)
        self.assertIs(params["enableAlphaTest"], True)
        self.assertIs(params["hasAlbedoMap"], True)
        self.assertEqual(params["alphaCutoff"], 0.5)
        override = params["materialOverrides"][0]
        self.assertEqual(override["material"], "FoliageCard")
        self.assertEqual(override["albedoMap"], check.CUTOUT)
        self.assertIs(document["state"]["ENABLE_SHADOWS"], True)
        self.assertIs(document["state"]["ENABLE_POINT_SHADOWS"], False)
        self.assertIs(document["sun"]["castShadows"], True)

    def test_cutoff_zero_is_the_opaque_control(self):
        document = check.fixture(0.0, False)
        cards_entry = next(entry for entry in document["models"]
                           if entry.get("name") == "FoliageCards")
        self.assertEqual(cards_entry["params"]["alphaCutoff"], 0.0)
        self.assertIs(document["state"]["ENABLE_SHADOWS"], False)
        floor = document["models"][0]
        self.assertIs(floor["params"]["enableAlphaTest"], False)
        self.assertIs(check.fixture(0.5, True, albedo_map=False)[
            "models"][1]["params"]["hasAlbedoMap"], False)

    def test_point_fixture_uses_the_point_shadow_path(self):
        document = check.fixture(0.5, True, "point")
        self.assertIs(document["state"]["ENABLE_POINT_SHADOWS"], True)
        self.assertIs(document["state"]["ENABLE_SHADOWS"], False)
        self.assertIs(document["sun"]["castShadows"], False)
        self.assertEqual(len(document["lights"]), 1)
        light = document["lights"][0]
        self.assertIs(light["castShadows"], True)
        self.assertEqual(light["type"], 1)
        self.assertEqual(light["shadowSize"], 512)
        self.assertEqual(light["shadowFar"], 40.0)

    def test_point_fixture_off_has_no_shadow_pass(self):
        document = check.fixture(0.5, False, "point")
        self.assertIs(document["state"]["ENABLE_POINT_SHADOWS"], False)
        self.assertIs(document["state"]["ENABLE_SHADOWS"], False)
        self.assertIs(document["state"]["ENABLE_LAYERED_SHADOWS"], False)

    def test_point_layered_fixture_requests_the_layered_path(self):
        document = check.fixture(0.5, True, "point_layered")
        self.assertIs(document["state"]["ENABLE_POINT_SHADOWS"], True)
        self.assertIs(document["state"]["ENABLE_SHADOWS"], False)
        self.assertIs(document["state"]["ENABLE_LAYERED_SHADOWS"], True)
        self.assertEqual(len(document["lights"]), 1)
        self.assertEqual(document["lights"][0]["type"], 1)
        off = check.fixture(0.5, False, "point_layered")
        self.assertIs(off["state"]["ENABLE_POINT_SHADOWS"], False)

    #ai: GX-I366 slice 1 — source GLB MASK fixture with model alpha testing off.
    def test_source_mask_fixture_disables_model_alpha_testing(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-source-mask-", dir="/tmp/opencode") as temporary:
            path = check.build_source_mask_cards(
                Path(temporary) / "masked.glb")
            source = (check.ROOT / check.CARDS).read_bytes()
            built = path.read_bytes()
            self.assertEqual(built[:4], source[:4])
            generated, generated_binary = parse_glb(built)
            original, original_binary = parse_glb(source)
            material = generated["materials"][0]
            self.assertEqual(material["alphaMode"], "MASK")
            self.assertEqual(material["alphaCutoff"],
                             check.SOURCE_MASK_CUTOFF)
            self.assertEqual(generated["accessors"],
                             original["accessors"])
            self.assertEqual(generated["meshes"], original["meshes"])
            self.assertEqual(generated_binary, original_binary)
        document = check.fixture(
            check.MODEL_MASK_CUTOFF, False, "point", True, path, True)
        cards = next(entry for entry in document["models"]
                     if entry.get("name") == "FoliageCards")
        self.assertEqual(cards["path"], str(path))
        self.assertIs(cards["params"]["enableAlphaTest"], False)
        self.assertIs(cards["params"]["hasAlbedoMap"], True)
        self.assertEqual(cards["params"]["alphaCutoff"],
                         check.MODEL_MASK_CUTOFF)
        self.assertNotEqual(check.MODEL_MASK_CUTOFF,
                            check.SOURCE_MASK_CUTOFF)
        self.assertEqual(
            cards["params"]["materialOverrides"][0]["albedoMap"],
            check.CUTOUT)
        default = check.fixture(0.5, False, "point")
        default_cards = next(entry for entry in default["models"]
                             if entry.get("name") == "FoliageCards")
        self.assertIs(default_cards["params"]["enableAlphaTest"], True)
        self.assertEqual(default_cards["path"], check.CARDS)

    def test_floor_does_not_inherit_the_card_override(self):
        document = check.fixture(0.5, True)
        self.assertEqual(document["models"][0]["params"]["materialOverrides"], [])
        self.assertEqual(document["models"][0]["path"],
                         "resources/model/primitive/cube.glb")

    def test_source_wiring_is_present(self):
        check.source_checks()

    def test_gl_error_regex_catches_the_driver_failure(self):
        self.assertTrue(check.GL_ERROR.search(
            "GL_DEBUG [HIGH] src=0x824C id=7 GL_INVALID_OPERATION"))
        self.assertTrue(check.GL_ERROR.search("renderer: 0x502"))
        self.assertFalse(check.GL_ERROR.search("clean renderer log"))

    def test_capture_pair_uses_temporal_frames_and_shadow_toggle(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-cutout-pair-", dir="/tmp/opencode") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            calls = []

            def fake_run(scene, env, **kwargs):
                directory = Path(env["GX_TEMPORAL_CAPTURE"])
                frames = directory / "frames"
                frames.mkdir(exist_ok=True)
                entries = []
                for index, frame in enumerate(
                        (check.PAIR_OFF_FRAME, check.PAIR_ON_FRAME)):
                    relative = f"frames/{index:06d}.png"
                    (directory / relative).write_bytes(b"")
                    entries.append({"frame": frame, "index": index,
                                    "path": relative})
                (directory / "capture.json").write_text(
                    json.dumps({"frames": entries}))
                sun = int("GX_T_SHADOWS_FROM" in env)
                point = int("GX_T_POINT_SHADOWS_FROM" in env)
                marker = (f"SHADOW_TEST_ON: frame={check.PAIR_TOGGLE_FRAME} "
                    f"sun={sun} point={point}\n"
                    f"AUTOEXPOSURE_RESET: frame={check.PAIR_TOGGLE_FRAME}")
                if env.get("GX_LAYERED_SHADOWS") == "1":
                    marker += ("\nGL: layered shadows available=1"
                               "\nLAYERED_SHADOWS: active")
                else:
                    marker += "\nGL: layered shadows available=0"
                calls.append((scene, env, kwargs))
                return SimpleNamespace(stdout=marker)

            with mock.patch.object(
                    check.audit, "run_scene", side_effect=fake_run), \
                    mock.patch.object(
                        check.audit, "load_rgb",
                        side_effect=lambda path: np.zeros(
                            (4, 4, 3), dtype=np.float32)):
                sun_off, sun_on = check.capture_pair(
                    run, "sun_pair", check.fixture(0.0, False, "sun"),
                    Path("/unused"), "sun")
                point_off, point_on = check.capture_pair(
                    run, "point_pair", check.fixture(0.5, False, "point"),
                    Path("/unused"), "point")
                layered_off, layered_on = check.capture_pair(
                    run, "layered_pair",
                    check.fixture(0.5, False, "point_layered"),
                    Path("/unused"), "point_layered")

            self.assertEqual(sun_off.shape, (4, 4, 3))
            self.assertEqual(sun_on.shape, (4, 4, 3))
            self.assertEqual(point_off.shape, (4, 4, 3))
            self.assertEqual(point_on.shape, (4, 4, 3))
            self.assertEqual(layered_off.shape, (4, 4, 3))
            self.assertEqual(layered_on.shape, (4, 4, 3))
            sun_env = calls[0][1]
            self.assertEqual(
                sun_env["GX_T_SHADOWS_FROM"], str(check.PAIR_TOGGLE_FRAME))
            self.assertEqual(
                sun_env["GX_T_AUTOEXPOSURE_RESET_FROM"],
                str(check.PAIR_TOGGLE_FRAME))
            self.assertNotIn("GX_T_POINT_SHADOWS_FROM", sun_env)
            self.assertEqual(
                sun_env["GX_CAPTURE_START"], str(check.PAIR_OFF_FRAME))
            self.assertEqual(sun_env["GX_CAPTURE_FRAMES"], "2")
            self.assertEqual(
                sun_env["GX_CAPTURE_EVERY"],
                str(check.PAIR_ON_FRAME - check.PAIR_OFF_FRAME))
            self.assertEqual(calls[0][2]["frames"], check.PAIR_ON_FRAME + 1)
            self.assertEqual(calls[0][2]["shot_frame"], check.PAIR_OFF_FRAME)
            self.assertTrue(calls[0][2]["screenshot_after"])
            self.assertEqual(calls[0][2]["profile_label"],
                             "cutout:sun_pair")
            self.assertEqual(sun_env["GX_UI_LEVEL"], "advanced")
            self.assertEqual(sun_env["GX_EDITOR_DEFAULT_SCENE"], "0")
            point_env = calls[1][1]
            self.assertEqual(point_env["GX_UI_LEVEL"], "advanced")
            self.assertEqual(point_env["GX_EDITOR_DEFAULT_SCENE"], "0")
            self.assertEqual(point_env["GX_T_POINT_SHADOWS_FROM"],
                             str(check.PAIR_TOGGLE_FRAME))
            self.assertNotIn("GX_T_SHADOWS_FROM", point_env)
            self.assertNotIn("GX_LAYERED_SHADOWS", point_env)
            self.assertNotIn("GX_GL43_CONTEXT", point_env)
            layered_env = calls[2][1]
            self.assertEqual(layered_env["GX_T_POINT_SHADOWS_FROM"],
                             str(check.PAIR_TOGGLE_FRAME))
            self.assertNotIn("GX_T_SHADOWS_FROM", layered_env)
            self.assertEqual(layered_env["GX_LAYERED_SHADOWS"], "1")
            self.assertEqual(layered_env["GX_GL43_CONTEXT"], "1")
            preset = json.loads(
                (run / "sun_pair" / "input.json").read_text())
            self.assertIs(preset["state"]["ENABLE_SHADOWS"], False)
            layered_preset = json.loads(
                (run / "layered_pair" / "input.json").read_text())
            self.assertIs(
                layered_preset["state"]["ENABLE_LAYERED_SHADOWS"], True)
            self.assertIs(
                layered_preset["state"]["ENABLE_POINT_SHADOWS"], False)

    #ai: GX-I366 slice 1 — route capability/activation asymmetries are rejected.
    def test_capture_pair_rejects_route_mismatch(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-cutout-route-", dir="/tmp/opencode") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()

            def fake_run(marker):
                def run_scene(scene, env, **kwargs):
                    directory = Path(env["GX_TEMPORAL_CAPTURE"])
                    frames = directory / "frames"
                    frames.mkdir(exist_ok=True)
                    entries = []
                    for index, frame in enumerate(
                            (check.PAIR_OFF_FRAME, check.PAIR_ON_FRAME)):
                        relative = f"frames/{index:06d}.png"
                        (directory / relative).write_bytes(b"")
                        entries.append({"frame": frame, "index": index,
                                        "path": relative})
                    (directory / "capture.json").write_text(
                        json.dumps({"frames": entries}))
                    return SimpleNamespace(stdout=marker)
                return run_scene

            base = (f"SHADOW_TEST_ON: frame={check.PAIR_TOGGLE_FRAME} "
                    "sun=0 point=1\n"
                    f"AUTOEXPOSURE_RESET: frame={check.PAIR_TOGGLE_FRAME}\n")
            cases = (
                ("point", base + "GL: layered shadows available=1\n"
                 "LAYERED_SHADOWS: active\n",
                 "layered path activated unexpectedly"),
                ("point", base + "LAYERED_SHADOWS: active\n",
                 "layered capability witness missing"),
                ("point_layered", base + "GL: layered shadows available=0\n"
                 "LAYERED_SHADOWS: active\n",
                 "layered path did not activate"),
                ("point_layered", base + "GL: layered shadows available=1\n",
                 "layered path did not activate"),
                ("point_layered", base + "GL: layered shadows available=1\n"
                 "LAYERED_SHADOWS: active\n"
                 "LAYERED_SHADOWS: fallback=skinned\n",
                 "unexpected skinned fallback"),
                ("point", base + "GL: layered shadows available=0\n"
                 "LAYERED_SHADOWS: fallback=skinned\n",
                 "unexpected skinned fallback"),
            )
            for index, (mode, marker, expected) in enumerate(cases):
                with self.subTest(mode=mode, expected=expected):
                    with mock.patch.object(
                            check.audit, "run_scene",
                            side_effect=fake_run(marker)), \
                            mock.patch.object(
                                check.audit, "load_rgb",
                                side_effect=lambda path: np.zeros(
                                    (4, 4, 3), dtype=np.float32)):
                        with self.assertRaisesRegex(RuntimeError, expected):
                            check.capture_pair(
                                run, f"route-{index}",
                                check.fixture(0.5, False, mode),
                                Path("/unused"), mode)

    def test_capture_pair_rejects_missing_toggle_or_bad_manifest(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-cutout-pair-", dir="/tmp/opencode") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()

            def bad_run(log_marker=True, bad_frames=False,
                        bad_index=False, bad_paths=False):
                def fake_run(scene, env, **kwargs):
                    directory = Path(env["GX_TEMPORAL_CAPTURE"])
                    (directory / "frames").mkdir(exist_ok=True)
                    entries = []
                    for index, frame in enumerate(
                            (check.PAIR_OFF_FRAME, check.PAIR_ON_FRAME)):
                        relative = f"frames/{index:06d}.png"
                        if not (bad_paths and index == 1):
                            (directory / relative).write_bytes(b"")
                        entries.append({
                            "frame": frame + (1 if bad_frames else 0),
                            "index": index + (1 if bad_index and index == 0
                                              else 0),
                            "path": ("../escaped.png" if bad_paths
                                     and index == 1 else relative)})
                    (directory / "capture.json").write_text(
                        json.dumps({"frames": entries}))
                    marker = (
                        f"SHADOW_TEST_ON: frame={check.PAIR_TOGGLE_FRAME} "
                        "sun=1 point=0\n"
                        "GL: layered shadows available=0\n"
                        f"AUTOEXPOSURE_RESET: frame={check.PAIR_TOGGLE_FRAME}"
                    ) if log_marker else "clean renderer log"
                    return SimpleNamespace(stdout=marker)
                return fake_run

            with mock.patch.object(
                    check.audit, "run_scene",
                    side_effect=bad_run(log_marker=False)), \
                    mock.patch.object(
                        check.audit, "load_rgb",
                        side_effect=lambda path: np.zeros(
                            (4, 4, 3), dtype=np.float32)):
                with self.assertRaisesRegex(
                        RuntimeError, "shadow toggle witness missing"):
                    check.capture_pair(
                        run, "no-marker", check.fixture(0.0, False),
                        Path("/unused"), "sun")
            for label, options, pattern in (
                ("bad-frames", {"bad_frames": True},
                 "capture frames did not match"),
                ("bad-index", {"bad_index": True},
                 "capture indices did not match"),
                ("bad-paths", {"bad_paths": True},
                 "capture paths did not match"),
            ):
                with mock.patch.object(
                        check.audit, "run_scene",
                        side_effect=bad_run(**options)), \
                        mock.patch.object(
                            check.audit, "load_rgb",
                            side_effect=lambda path: np.zeros(
                                (4, 4, 3), dtype=np.float32)):
                    with self.assertRaisesRegex(RuntimeError, pattern):
                        check.capture_pair(
                            run, label, check.fixture(0.0, False),
                            Path("/unused"), "sun")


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
    if accessor["componentType"] == 5126:
        values = struct.unpack_from(
            "<%df" % (accessor["count"] * components), binary, start)
    else:
        values = struct.unpack_from(
            "<%dH" % (accessor["count"] * components), binary, start)
    return values


class FoliageCardsFixtureTests(unittest.TestCase):
    def test_generated_cards_match_the_checked_in_bytes(self):
        path = check.ROOT / check.CARDS
        self.assertEqual(path.read_bytes(), cards.encode(*cards.build()))

    def test_regeneration_is_byte_stable(self):
        self.assertEqual(cards.encode(*cards.build()),
                         cards.encode(*cards.build()))

    def test_generated_cards_save_to_the_fixture(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-foliage-cards-", dir="/tmp/opencode") as temporary:
            target = cards.save(Path(temporary) / "cards.glb")
            self.assertEqual(target.read_bytes(),
                             (check.ROOT / check.CARDS).read_bytes())

    def test_cards_glb_contract(self):
        document, binary = parse_glb((check.ROOT / check.CARDS).read_bytes())
        material = document["materials"][0]
        self.assertEqual(material["name"], "FoliageCard")
        self.assertIs(material["doubleSided"], True)
        primitive = document["meshes"][0]["primitives"][0]
        self.assertEqual(primitive["attributes"], {
            "POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2, "TANGENT": 3})
        self.assertEqual(document["accessors"][0]["count"], 12)
        self.assertEqual(document["accessors"][4]["count"], 18)
        positions = accessor_values(document, binary, 0, 3)
        texcoords = accessor_values(document, binary, 2, 2)
        normals = accessor_values(document, binary, 1, 3)
        self.assertAlmostEqual(min(positions[1::3]), 0.0)
        self.assertAlmostEqual(max(positions[1::3]), cards.CARD_HEIGHT,
                               places=5)
        self.assertAlmostEqual(min(texcoords[0::2]), 0.0)
        self.assertAlmostEqual(max(texcoords[0::2]), 1.0)
        self.assertAlmostEqual(min(texcoords[1::2]), 0.0)
        self.assertAlmostEqual(max(texcoords[1::2]), 1.0)
        for card_index in range(cards.CARD_COUNT):
            base = card_index * 4
            self.assertEqual(texcoords[base * 2:base * 2 + 8],
                             (0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0))
            card_normal = normals[base * 3:base * 3 + 3]
            for vertex in range(1, 4):
                offset = (base + vertex) * 3
                self.assertEqual(normals[offset:offset + 3], card_normal)
        unique = {tuple(round(value, 6) for value in normals[i:i + 3])
                  for i in range(0, len(normals), 3)}
        self.assertEqual(len(unique), cards.CARD_COUNT)


class ParallelSuccessPool:
    def __init__(self, events, jobs=None, fail_key=None, close_error=None):
        self.events = events
        self.jobs = jobs
        self.fail_key = fail_key
        self.close_error = close_error
        self.order = []
        self.submitted = {}
        self.closed = []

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
            raise RuntimeError("injected pair failure")
        index = self.order.index(key)
        off = np.full((2, 2, 3), float(index), dtype=np.float32)
        on = np.full((2, 2, 3), float(index) + 0.5, dtype=np.float32)
        return off, on

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.close_error is not None:
            raise self.close_error


class CutoutShadowParallelTests(unittest.TestCase):
    def test_gate_constants(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.WIDTH, 1024)
        self.assertEqual(check.HEIGHT, 768)
        self.assertEqual(check.FRAME, 40)
        self.assertEqual(check.PAIR_OFF_FRAME, 40)
        self.assertEqual(check.PAIR_ON_FRAME, 79)
        self.assertEqual(check.PAIR_TOGGLE_FRAME, 40)
        self.assertEqual(check.PAIR_SPECS, (
            ("opaque", 0.0, True, "opaque_off", "opaque_on"),
            ("cutout", 0.5, True, "cutout_off", "cutout_on"),
            ("discard", 1.01, True, "discard_off", "discard_on"),
            ("albedo", 0.5, False, "albedo_off_base", "albedo_off"),
            ("cutout_repeat", 0.5, True, None, "cutout_repeat"),
        ))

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
        })
        extra_prefixes = (
            "GX_LOG_", "GX_HDRDUMP_", "GX_DEBUG_", "GX_THEME_", "GX_SKY_",
            "GX_WAVETABLE_", "GX_SYNTH_", "GX_BG_", "GX_PHYSICS_",
            "GX_TEXTWRITER_",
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
                "GX_GFX_PRESET_LOAD": "explicit.json",
                "GX_TEMPORAL_CAPTURE": "explicit-dir",
                "GX_HDRDUMP_FRAME": "29",
                "GX_HDRDUMP_PATH": "explicit.bin",
                "GX_RAW_OUTPUT": "1",
                "GX_T_HDRDUMP": "1",
                "GX_T_SHADOWS_FROM": "40",
            })
            self.assertEqual(
                os.environ["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertIsInstance(
            environment, check.audit.SceneEnvironment)
        for key in (*AMBIENT_PREFIX_HOOKS, *check.SCENARIO_HOOK_KEYS,
                    "GX_PASS_DUMP"):
            if key in ("GX_HDRDUMP_FRAME", "GX_HDRDUMP_PATH",
                       "GX_RAW_OUTPUT"):
                continue
            self.assertNotIn(key, environment, key)
        self.assertEqual(environment["GX_GFX_PRESET_LOAD"], "explicit.json")
        self.assertEqual(environment["GX_TEMPORAL_CAPTURE"], "explicit-dir")
        self.assertEqual(environment["GX_HDRDUMP_FRAME"], "29")
        self.assertEqual(environment["GX_HDRDUMP_PATH"], "explicit.bin")
        self.assertEqual(environment["GX_RAW_OUTPUT"], "1")
        self.assertEqual(environment["GX_T_HDRDUMP"], "1")
        self.assertEqual(environment["GX_T_SHADOWS_FROM"], "40")
        self.assertEqual(
            environment["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertEqual(environment["GX_UI_LEVEL"], "advanced")
        self.assertEqual(environment["GX_EDITOR_DEFAULT_SCENE"], "0")
        self.assertEqual(environment["GX_SKIP_TESTS"], "1")
        self.assertEqual(environment["GX_NO_SETTINGS_SAVE"], "1")
        self.assertEqual(environment["GX_AUDIT_WINDOW"], "hidden")

    #ai: GX-I366 slice 1 — source MASK witness and layered route checks.
    def test_checks_run_submits_and_awaits_pairs_in_order(self):
        events = []
        pools = []
        fixture_calls = []
        metric_calls = []
        mask_calls = []
        validation_calls = []
        source_metric_calls = []
        source_validation_calls = []
        metric = {
            "opaque_count": 5000,
            "cutout_count": 2000,
            "holes": 500,
            "ratio": 0.4,
            "outside": 0,
            "discard_count": 0,
            "repeat_max": 0.0,
            "repeat_mask": 0,
        }
        source_metric = {
            "opaque_count": 4000,
            "mask_count": 2000,
            "ratio": 0.5,
            "holes": 500,
            "outside": 0,
        }

        def fake_fixture(cutoff, shadows, mode="sun", albedo_map=True,
                         cards=None, source_mask=False):
            fixture_calls.append((cutoff, shadows, mode, albedo_map,
                                  None if cards is None else str(cards),
                                  source_mask))
            events.append(("fixture", cutoff, mode, albedo_map))
            return {
                "cutoff": cutoff,
                "shadows": shadows,
                "mode": mode,
                "albedo_map": albedo_map,
                "cards": None if cards is None else str(cards),
                "source_mask": source_mask,
            }

        def factory(*args, **kwargs):
            pool = ParallelSuccessPool(events)
            pools.append(pool)
            return pool

        real_dumps = json.dumps

        def recording_dumps(*args, **kwargs):
            if kwargs.get("indent") == 2:
                events.append(("report", None))
            return real_dumps(*args, **kwargs)

        def fake_metrics(*args):
            metric_calls.append(tuple(float(arg.flat[0]) for arg in args))
            events.append(("metrics", len(metric_calls)))
            return dict(metric)

        def fake_mask(off, on):
            mask_calls.append((float(off.flat[0]), float(on.flat[0])))
            return np.zeros((4, 4), dtype=bool)

        def fake_require(result, mode):
            validation_calls.append((float(result["opaque_count"]), mode))
            events.append(("validate", mode))

        def fake_source_metrics(*args):
            source_metric_calls.append(
                tuple(float(arg.flat[0]) for arg in args))
            return dict(source_metric)

        def fake_require_source(result, label):
            source_validation_calls.append(
                (float(result["opaque_count"]), label))

        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "run"
            run.mkdir()
            with mock.patch.object(
                    check, "source_checks", return_value=None):
                with mock.patch.object(
                        check, "fixture", side_effect=fake_fixture):
                    with mock.patch.object(
                            check, "ScenarioPool", side_effect=factory):
                        with mock.patch.object(
                                check, "metrics", side_effect=fake_metrics):
                            with mock.patch.object(
                                    check, "shadow_mask",
                                    side_effect=fake_mask):
                                with mock.patch.object(
                                        check, "require_metrics",
                                        side_effect=fake_require):
                                    with mock.patch.object(
                                            check, "source_mask_metrics",
                                            side_effect=fake_source_metrics):
                                        with mock.patch.object(
                                                check,
                                                "require_source_mask_metrics",
                                                side_effect=
                                                fake_require_source):
                                            with mock.patch.object(
                                                    check.json, "dumps",
                                                    side_effect=
                                                    recording_dumps):
                                                with contextlib.redirect_stdout(
                                                        stdout):
                                                    check.checks_run(
                                                        run, Path("/unused"))
            report = json.loads((run / "report.json").read_text())
        self.assertEqual(len(pools), 1)
        pool = pools[0]
        self.assertEqual(pool.order, list(EXPECTED_PAIR_ORDER))
        result_order = [event[1] for event in events
                        if isinstance(event, tuple) and event[0] == "result"]
        self.assertEqual(result_order, list(EXPECTED_PAIR_ORDER))
        self.assertEqual(pool.closed, [False])
        mask_cards = str(run / "foliage_source_mask.glb")
        self.assertEqual(fixture_calls, [
            (cutoff, False, mode, albedo, None, False)
            for mode in ("sun", "point", "point_layered")
            for _, cutoff, albedo, _, _ in check.PAIR_SPECS
        ] + [
            (check.MODEL_MASK_CUTOFF, False, mode, True, mask_cards, True)
            for mode in ("point", "point_layered")
        ])
        submit_indices = [index for index, event in enumerate(events)
                          if isinstance(event, tuple)
                          and event[0] == "submit"]
        result_indices = [index for index, event in enumerate(events)
                          if isinstance(event, tuple)
                          and event[0] == "result"]
        self.assertEqual(len(submit_indices), 17)
        self.assertEqual(len(result_indices), 17)
        first_submit = min(submit_indices)
        self.assertLess(max(submit_indices), min(result_indices))
        for index, event in enumerate(events):
            if isinstance(event, tuple) and event[0] == "fixture":
                self.assertLess(index, first_submit)
        sun_results = [index for index, event in enumerate(events)
                       if isinstance(event, tuple) and event[0] == "result"
                       and event[1].startswith("sun_")]
        point_results = [index for index, event in enumerate(events)
                         if isinstance(event, tuple) and event[0] == "result"
                         and event[1].startswith("point_")
                         and not event[1].startswith("point_layered_")
                         and event[1] != "point_source_mask"]
        layered_results = [index for index, event in enumerate(events)
                           if isinstance(event, tuple) and event[0] == "result"
                           and event[1].startswith("point_layered_")
                           and event[1] != "point_layered_source_mask"]
        source_results = [index for index, event in enumerate(events)
                          if isinstance(event, tuple) and event[0] == "result"
                          and event[1].endswith("_source_mask")]
        metrics_indices = [index for index, event in enumerate(events)
                           if isinstance(event, tuple)
                           and event[0] == "metrics"]
        validation_indices = [index for index, event in enumerate(events)
                              if isinstance(event, tuple)
                              and event[0] == "validate"]
        self.assertEqual(len(metrics_indices), 3)
        self.assertEqual(len(validation_indices), 3)
        self.assertLess(max(sun_results), metrics_indices[0])
        self.assertLess(metrics_indices[0], validation_indices[0])
        self.assertLess(validation_indices[0], min(point_results))
        self.assertLess(max(point_results), metrics_indices[1])
        self.assertLess(metrics_indices[1], validation_indices[1])
        self.assertLess(validation_indices[1], min(layered_results))
        self.assertLess(max(layered_results), metrics_indices[2])
        self.assertLess(metrics_indices[2], validation_indices[2])
        self.assertLess(validation_indices[2], min(source_results))
        close_index = next(index for index, event in enumerate(events)
                           if isinstance(event, tuple)
                           and event[0] == "close")
        report_index = next(index for index, event in enumerate(events)
                            if isinstance(event, tuple)
                            and event[0] == "report")
        self.assertLess(max(source_results), close_index)
        self.assertLess(close_index, report_index)
        self.assertEqual(len(source_metric_calls), 2)
        self.assertEqual(source_validation_calls, [
            (4000.0, "point_source_mask"),
            (4000.0, "point_layered_source_mask"),
        ])
        self.assertEqual(metric_calls, [
            (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 4.5),
            (5.0, 5.5, 6.0, 6.5, 7.0, 7.5, 9.5),
            (10.0, 10.5, 11.0, 11.5, 12.0, 12.5, 14.5),
        ])
        self.assertEqual(mask_calls, [
            (0.0, 0.5), (3.0, 3.5), (5.0, 5.5), (8.0, 8.5),
            (10.0, 10.5), (13.0, 13.5),
        ])
        self.assertEqual(validation_calls, [
            (5000.0, "sun"), (5000.0, "point"),
            (5000.0, "point_layered"),
        ])
        for key in EXPECTED_PAIR_ORDER[:-2]:
            function, args, kwargs = pool.submitted[key]
            self.assertIs(function, check.capture_pair)
            tag = next(entry[0] for entry in check.PAIR_SPECS
                       if key.endswith("_" + entry[0]))
            mode = key[:-(len(tag) + 1)]
            spec = next(entry for entry in check.PAIR_SPECS
                        if entry[0] == tag)
            _, cutoff, albedo, _, _ = spec
            self.assertEqual(args[0], run)
            self.assertEqual(args[1], f"{mode}_{tag}_pair")
            self.assertEqual(args[2], {
                "cutoff": cutoff,
                "shadows": False,
                "mode": mode,
                "albedo_map": albedo,
                "cards": None,
                "source_mask": False,
            })
            self.assertEqual(args[3], Path("/unused"))
            self.assertEqual(args[4], mode)
            self.assertEqual(kwargs, {})
        for mode in ("point", "point_layered"):
            key = f"{mode}_source_mask"
            function, args, kwargs = pool.submitted[key]
            self.assertIs(function, check.capture_pair)
            self.assertEqual(args[0], run)
            self.assertEqual(args[1], f"{key}_pair")
            self.assertEqual(args[2], {
                "cutoff": check.MODEL_MASK_CUTOFF,
                "shadows": False,
                "mode": mode,
                "albedo_map": True,
                "cards": mask_cards,
                "source_mask": True,
            })
            self.assertEqual(args[3], Path("/unused"))
            self.assertEqual(args[4], mode)
            self.assertEqual(kwargs, {})
        self.assertEqual(report["sun"]["opaque_count"], 5000)
        self.assertEqual(report["point"]["albedo_off_mask"], 0)
        self.assertEqual(report["point_layered"]["albedo_off_mask"], 0)
        self.assertEqual(report["point_source_mask"]["mask_count"], 2000)
        self.assertEqual(report["point_layered_source_mask"]["ratio"], 0.5)
        output = stdout.getvalue()
        self.assertIn("CUTOUT_SHADOW_CHECK: PASS sun opaque=5000", output)
        self.assertIn("point opaque=5000", output)
        self.assertIn("point_layered opaque=5000", output)
        self.assertIn("source_mask point=2000", output)

    def test_checks_run_failure_closes_pool_cancel_and_preserves_primary(self):
        events = []
        pools = []

        def factory(*args, **kwargs):
            pool = ParallelSuccessPool(
                events, fail_key="sun_cutout",
                close_error=OSError("close cleanup failed"))
            pools.append(pool)
            return pool

        stderr = io.StringIO()
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "run"
            run.mkdir()
            with mock.patch.object(
                    check, "source_checks", return_value=None):
                with mock.patch.object(
                        check, "fixture", return_value={"fixture": True}):
                    with mock.patch.object(
                            check, "ScenarioPool", side_effect=factory):
                        with mock.patch.object(
                                check, "metrics", return_value={}):
                            with contextlib.redirect_stderr(stderr):
                                with contextlib.redirect_stdout(stdout):
                                    with self.assertRaisesRegex(
                                            RuntimeError,
                                            "injected pair failure"):
                                        check.checks_run(
                                            run, Path("/unused"))
            self.assertFalse((run / "report.json").is_file())
        self.assertEqual(pools[0].order, list(EXPECTED_PAIR_ORDER))
        self.assertEqual(pools[0].closed, [True])
        self.assertIn(
            "CUTOUT_SHADOW_CHECK: FAIL — close cleanup failed",
            stderr.getvalue())
        self.assertNotIn("CUTOUT_SHADOW_CHECK: PASS", stdout.getvalue())

    def test_checks_run_validation_failure_cancels_pool(self):
        events = []
        pools = []
        validation_modes = []

        def factory(*args, **kwargs):
            pool = ParallelSuccessPool(events)
            pools.append(pool)
            return pool

        def reject_bad(result, mode):
            validation_modes.append(mode)
            if mode == "point_layered":
                raise RuntimeError("metric validation rejected")

        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "run"
            run.mkdir()
            with mock.patch.object(
                    check, "source_checks", return_value=None):
                with mock.patch.object(
                        check, "fixture", return_value={"fixture": True}):
                    with mock.patch.object(
                            check, "ScenarioPool", side_effect=factory):
                        with mock.patch.object(
                                check, "metrics",
                                side_effect=lambda *args: {
                                    "opaque_count": 5000,
                                    "cutout_count": 2000,
                                    "holes": 500,
                                    "ratio": 0.4,
                                    "outside": 0,
                                    "discard_count": 0,
                                    "repeat_max": 0.0,
                                    "repeat_mask": 0,
                                }):
                            with mock.patch.object(
                                    check, "shadow_mask",
                                    side_effect=lambda *args: np.zeros(
                                        (4, 4), dtype=bool)):
                                with mock.patch.object(
                                        check, "require_metrics",
                                        side_effect=reject_bad):
                                    with contextlib.redirect_stdout(stdout):
                                        with self.assertRaisesRegex(
                                                RuntimeError,
                                                "metric validation rejected"):
                                            check.checks_run(
                                                run, Path("/unused"))
            self.assertFalse((run / "report.json").is_file())
        self.assertEqual(validation_modes, ["sun", "point", "point_layered"])
        self.assertEqual(pools[0].closed, [True])
        self.assertEqual(pools[0].order, list(EXPECTED_PAIR_ORDER))
        self.assertNotIn("CUTOUT_SHADOW_CHECK: PASS", stdout.getvalue())

    def test_gate_source_manifest_matches_contract(self):
        source = (check.ROOT / "scripts" /
                  "cutout_shadow_check.py").read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = (
            ("frames", "capture_pair", "frames=PAIR_ON_FRAME + 1,",
             "frames=PAIR_ON_FRAME + 2,"),
            ("timeout", "capture_pair", "screenshot_after=True, timeout=180,",
             "screenshot_after=True, timeout=181,"),
            ("editor_arg", "capture_pair", 'extra_args=("--gfx-editor",)',
             'extra_args=("--gfx-editor", "--changed")'),
            ("fixed_dt", "capture_pair", '"GX_FIXED_DT": "0.0166666667"',
             '"GX_FIXED_DT": "0.02"'),
            ("capture_every", "capture_pair",
             '"GX_CAPTURE_EVERY": str(PAIR_ON_FRAME - PAIR_OFF_FRAME)',
             '"GX_CAPTURE_EVERY": str(PAIR_ON_FRAME)'),
            ("layered_marker", None,
             'LAYERED_MARKER = "LAYERED_SHADOWS: active"',
             'LAYERED_MARKER = "LAYERED_SHADOWS: inactive"'),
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
