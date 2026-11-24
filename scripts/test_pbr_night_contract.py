#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: PBR night source contract. IBL must be rebuilt from the current scene,
#   never from a disabled image-skybox asset or a pre-preset environment.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
UPDATE = ROOT / "src/renderer/gfx/update.c"
DRAW = ROOT / "src/renderer/gfx/draw.c"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
CHECK = ROOT / "scripts/pbr_night_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"
CONTRACT = ROOT / "docs/gfx_pipeline_contract.md"


class PbrNightContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.update = UPDATE.read_text()
        cls.draw = DRAW.read_text()
        cls.schema = SCHEMA.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()
        cls.contract = CONTRACT.read_text()

    def test_ibl_source_respects_skybox_and_dynamic_cube(self):
        for token in ("iblImageSky", "gfx->state.ENABLE_SKYBOX",
                      "iblSourceTex = gfx->reflection.dynamicCubemap.id",
                      'iblSource = "dynamic"', "gX_U32 skyboxId = iblSourceTex;",
                      "GX_IBL_SOURCE_TRACE", "IBL_SOURCE frame="):
            self.assertIn(token, self.update)
        self.assertIn("gfx->sky.skybox.wrapper.texture.id", self.update)

    def test_preset_and_scene_changes_invalidate_ibl(self):
        self.assertIn("gX_RendererGFX_IBL_Invalidate(gfx);", self.schema)
        self.assertIn("gX_RendererGFX_IBL_Invalidate(gfx);", self.update)
        self.assertIn("gX_RendererGFX_IBL_Invalidate(gX_RendererGFX *gfx)",
                      self.draw)
        self.assertIn("gfx->ibl.ready = 0;", self.draw)
        self.assertIn("gfx->reflection.cubeUpdatedThisFrame = 0;", self.draw)

    def test_gate_checks_dark_source_and_lit_response(self):
        for token in ('source == "image"',
                      "disabled image skybox still supplied",
                      "did not regenerate IBL from the dynamic cube",
                      "dark PBR teapot is still environment-lit",
                      "point light did not produce a PBR response"):
            self.assertIn(token, self.check)
        self.assertIn("pbr-night-check", self.makefile)
        self.assertIn('script = "pbr_night_check.py"', self.gates)
        self.assertIn("disabled image-skybox", self.contract)


if __name__ == "__main__":
    unittest.main()
