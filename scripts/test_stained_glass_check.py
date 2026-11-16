#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the backlit stained-glass gate: panel/material
#   slot wiring, ROI comparison bounds and GLB regeneration.
"""Unit tests for the backlit stained-glass panel gate."""

import json
from pathlib import Path
import struct
import tempfile
import unittest

import numpy as np

import audit_common as audit
import gen_stained_glass_panel as panel
import stained_glass_check as check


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


if __name__ == "__main__":
    unittest.main()
