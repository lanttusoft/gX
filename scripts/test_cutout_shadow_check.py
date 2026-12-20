#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the cutout-shadow gate: synthetic mask
#   separation, cutoff controls, fixture wiring and GLB regeneration.
#ai: GX-I261 — paired off/on temporal-capture controls.
"""Unit tests for the alpha-tested cutout shadow gate."""

import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
from unittest import mock
import unittest

import numpy as np

import cutout_shadow_check as check
import gen_foliage_cards as cards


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
                    entries.append({"frame": frame, "path": relative})
                (directory / "capture.json").write_text(
                    json.dumps({"frames": entries}))
                sun = int("GX_T_SHADOWS_FROM" in env)
                point = int("GX_T_POINT_SHADOWS_FROM" in env)
                marker = (f"SHADOW_TEST_ON: frame={check.PAIR_TOGGLE_FRAME} "
                    f"sun={sun} point={point}\n"
                    f"AUTOEXPOSURE_RESET: frame={check.PAIR_TOGGLE_FRAME}")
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

            self.assertEqual(sun_off.shape, (4, 4, 3))
            self.assertEqual(sun_on.shape, (4, 4, 3))
            self.assertEqual(point_off.shape, (4, 4, 3))
            self.assertEqual(point_on.shape, (4, 4, 3))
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
            point_env = calls[1][1]
            self.assertEqual(point_env["GX_T_POINT_SHADOWS_FROM"],
                             str(check.PAIR_TOGGLE_FRAME))
            self.assertNotIn("GX_T_SHADOWS_FROM", point_env)
            preset = json.loads(
                (run / "sun_pair" / "input.json").read_text())
            self.assertIs(preset["state"]["ENABLE_SHADOWS"], False)

    def test_capture_pair_rejects_missing_toggle_or_bad_manifest(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-cutout-pair-", dir="/tmp/opencode") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()

            def bad_run(log_marker=True, bad_frames=False):
                def fake_run(scene, env, **kwargs):
                    directory = Path(env["GX_TEMPORAL_CAPTURE"])
                    (directory / "frames").mkdir(exist_ok=True)
                    entries = []
                    for index, frame in enumerate(
                            (check.PAIR_OFF_FRAME, check.PAIR_ON_FRAME)):
                        relative = f"frames/{index:06d}.png"
                        (directory / relative).write_bytes(b"")
                        entries.append({
                            "frame": frame + (1 if bad_frames else 0),
                            "path": relative})
                    (directory / "capture.json").write_text(
                        json.dumps({"frames": entries}))
                    marker = (
                        f"SHADOW_TEST_ON: frame={check.PAIR_TOGGLE_FRAME} "
                        "sun=1 point=0\n"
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
            with mock.patch.object(
                    check.audit, "run_scene",
                    side_effect=bad_run(bad_frames=True)), \
                    mock.patch.object(
                        check.audit, "load_rgb",
                        side_effect=lambda path: np.zeros(
                            (4, 4, 3), dtype=np.float32)):
                with self.assertRaisesRegex(
                        RuntimeError, "capture frames did not match"):
                    check.capture_pair(
                        run, "bad-frames", check.fixture(0.0, False),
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


if __name__ == "__main__":
    unittest.main()
