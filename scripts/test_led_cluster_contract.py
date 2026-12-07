#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I093 contract. The authored light heap stays the editor/shadow source;
#   only the transient shade list is clustered. Shadow casters, cookie owners,
#   chromatic outliers and over-extended groups must split.

from pathlib import Path
import json
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
LIGHT_C = ROOT / "src/renderer/gfx/light.c"
LIGHT_H = ROOT / "src/renderer/gfx/light.h"
CONSTANTS = ROOT / "src/renderer/gfx/constants.h"
SHADER = ROOT / "src/renderer/gfx/shader.c"
CLUSTERS = ROOT / "src/renderer/gfx/clusters.c"
FOG = ROOT / "src/renderer/gfx/fog_volume.c"
TERRAIN = ROOT / "src/renderer/gfx/terrain.c"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
LOAD = ROOT / "src/renderer/gfx/load.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
GATE = ROOT / "scripts/led_cluster_check.py"
PRESET = ROOT / "resources/tools/gfx_led_cluster_lab.json"


class LedClusterContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.light_c = LIGHT_C.read_text()
        cls.light_h = LIGHT_H.read_text()
        cls.constants = CONSTANTS.read_text()
        cls.shader = SHADER.read_text()
        cls.clusters = CLUSTERS.read_text()
        cls.fog = FOG.read_text()
        cls.terrain = TERRAIN.read_text()
        cls.schema = SCHEMA.read_text()
        cls.load = LOAD.read_text()
        cls.update = UPDATE.read_text()
        cls.editor = editor_source_text()
        cls.gate = GATE.read_text()
        cls.preset = json.loads(PRESET.read_text())

    def test_transient_list_is_separate_from_authored_lights(self):
        for required in ("GX_GFX_MAX_SHADE_LIGHTS",
                         "gX_RendererGFX_ShadeLight",
                         "gX_RendererGFX_ShadeLights",
                         "gX_RendererGFX_LightShading_Build"):
            self.assertIn(required, self.constants + self.light_h)
        self.assertIn("gfx->shadeLights", self.light_c)
        self.assertIn("LightShading_Build(gfx)", self.update)

    def test_shadow_and_cookie_owners_are_never_merged(self):
        self.assertIn("light->castShadows || light->cookieEnabled", self.light_c)
        self.assertIn("gX_RendererGFX_ShadeLights *shadeLights",
                      self.shader)
        self.assertIn("shadeLights->used[slot]", self.shader)
        self.assertIn("gX_RendererGFX_ShadeLights *shade", self.clusters)
        self.assertIn("gfx->shadeLights", self.fog)
        self.assertIn("gfx->shadeLights", self.terrain)

    def test_cluster_heuristic_has_radius_color_and_extent_limits(self):
        for token in ("GX_LED_CLUSTER_CORE_LEVEL",
                      "GX_LED_CLUSTER_DISTANCE_FRACTION",
                      "GX_LED_CLUSTER_CHROMA_DISTANCE",
                      "GX_LED_CLUSTER_RADIUS_RATIO",
                      "GX_LED_CLUSTER_EXTENT_MAX",
                      "GX_LED_CLUSTER_EXTENT_FRACTION",
                      "gx_led_core_radius",
                      "gx_led_chroma_distance",
                      "gx_led_group_extent"):
            self.assertIn(token, self.light_c)
        self.assertIn("memberCount", self.light_h)

    def test_state_default_hook_and_editor_control(self):
        self.assertIn("ENABLE_LED_CLUSTER", self.schema)
        self.assertIn("ENABLE_LED_CLUSTER = true", self.load)
        self.assertIn("GX_T_LEDCLUSTER", self.update)
        self.assertIn("LED cluster light LOD", self.editor)
        self.assertIn("GX_LED_CLUSTER_TRACE", self.light_c)

    def test_fixture_and_gate_cover_split_and_repeat(self):
        lights = self.preset["lights"]
        self.assertEqual(len(lights), 8)
        self.assertTrue(all(light.get("type") == 1 for light in lights))
        self.assertTrue(all(not light.get("castShadows", False)
                            for light in lights))
        self.assertTrue(all(not light.get("cookieEnabled", False)
                            for light in lights))
        for token in ("GX_T_LEDCLUSTER", "color", "extent", "cookie",
                      "repeat", "shading"):
            self.assertIn(token, self.gate)


if __name__ == "__main__":
    unittest.main()
