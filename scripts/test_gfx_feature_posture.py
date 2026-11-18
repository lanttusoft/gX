#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: shipped GFX posture — exact/planar/env first; SSR and TAA are explicit
#   exceptions. The default editor/art/showcase presets stay clean; reflective
#   labs retain SSR so the technique remains demonstrable.

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "resources" / "tools"
SHOWCASE = ROOT / "src/renderer/gfx/showcase.c"
LOAD = ROOT / "src/renderer/gfx/load.c"
SCENE = ROOT / "src/renderer/gfx/scene.c"
STUDY = ROOT / "docs/gfx_feature_study.md"

DEFAULT_SSR_OFF = (
    "gfx_editor.json",
    "gfx_materials.json",
    "art2.json",
    "aero.json",
    "gfx_showcase.json",
    "gfx_y2k.json",
)
LAB_SSR_ON = (
    "gfx_reflection_lab.json",
    "axis_mirrors_ssr.json",
    "rgb_balls.json",
)


class FeaturePostureContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.showcase = SHOWCASE.read_text()
        cls.load = LOAD.read_text()
        cls.scene = SCENE.read_text()
        cls.study = STUDY.read_text() if STUDY.is_file() else ""

    def preset_state(self, name):
        return json.loads((TOOLS / name).read_text())["state"]

    def test_default_presets_do_not_enable_ssr(self):
        for name in DEFAULT_SSR_OFF:
            state = self.preset_state(name)
            self.assertIs(state.get("ENABLE_SSR"), False, name)

    def test_y2k_preset_does_not_enable_taa(self):
        self.assertIs(self.preset_state("gfx_y2k.json").get("ENABLE_TAA"),
                      False)

    def test_reflection_labs_keep_ssr_available(self):
        for name in LAB_SSR_ON:
            state = self.preset_state(name)
            self.assertIs(state.get("ENABLE_SSR"), True, name)

    def test_engine_defaults_are_off(self):
        self.assertRegex(self.load,
                         r"gfx->state\.ENABLE_TAA = false;")
        self.assertRegex(self.load,
                         r"gfx->state\.ENABLE_SSR = false;")

    def test_showcase_defaults_are_opt_in(self):
        self.assertIn("targeted metal/irregular-receiver fallback",
                      self.showcase)
        self.assertIn("arguments.showcaseY2K ? 0 : 1", self.showcase)
        self.assertIn("gfx->state.ENABLE_TAA = false;", self.showcase)
        self.assertIn("s->metalness >= 0.5f", self.scene)
        self.assertIn("m->params.receiveSSR", self.scene)
        self.assertIn("GX_T_SSR", self.showcase)
        self.assertIn("GX_T_TAA", self.showcase)

    def test_study_states_the_exception_policy(self):
        self.assertTrue(self.study)
        self.assertIn("Default posture: exact first", self.study)
        self.assertIn("SSR and TAA are not default quality switches",
                      self.study)
        self.assertIn("GX-I089", self.study)
        self.assertIn("GX-I090", self.study)


if __name__ == "__main__":
    unittest.main()
