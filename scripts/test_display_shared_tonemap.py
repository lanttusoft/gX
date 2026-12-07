#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I100 slice 3 — raster display and the ray preview share one display
#   transform, and TAA writes only the target that is actually presented.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DisplaySharedTonemapContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bloom_c = (ROOT / "src/renderer/gfx/bloom.c").read_text()
        cls.bloom_h = (ROOT / "src/renderer/gfx/bloom.h").read_text()
        cls.oracle = (ROOT / "src/renderer/gfx/oracle_gpu.c").read_text()
        cls.oracle_h = (ROOT / "src/renderer/gfx/oracle_gpu.h").read_text()
        cls.taa = (ROOT / "src/renderer/gfx/taa.c").read_text()
        cls.pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_one_shared_display_helper(self):
        self.assertIn("gX_RendererGFX_Display_Draw", self.bloom_h)
        self.assertIn("gX_RendererGFX_Display_Draw", self.bloom_c)
        self.assertEqual(
            self.bloom_c.count("gX_I1 gX_RendererGFX_Display_Draw("), 1)
        start = self.bloom_c.index("gX_I0 gX_RendererGFX_Bloom_Draw")
        self.assertNotIn("gX_RendererGFX_Display_Draw", self.bloom_c[start:])
        display_start = self.pipeline.index("static gX_I0 Pass_Run_Display")
        display_end = self.pipeline.index(
            "static gX_I0 Pass_Run_Lensflare", display_start)
        self.assertIn(
            "gX_RendererGFX_Display_Draw(gfx, source->texture, displayTgt)",
            self.pipeline[display_start:display_end])
        self.assertEqual(
            self.bloom_c.count("gX_Drawing_BeginTexture(*displayTgt)"), 1)
        self.assertEqual(
            self.bloom_c.count("gX_I1 accepted = 0"), 1)
        self.assertEqual(
            self.bloom_c.count(
                "accepted = gX_Drawing_DrawScreenQuad(0, 0,"),
            1)
        self.assertEqual(
            self.bloom_c.count("displayWidth, displayHeight)"), 1)
        for token in ("GX_T_DISPLAY_GL_FAIL", "gX_RHI_GetDrawFBOActual",
                      "gX_RHI_DRAW_BUFFER0", "DISPLAY_DRAW:"):
            self.assertIn(token, self.bloom_c)
        for uniform in ("exposure", "vignette", "saturation", "contrast",
                        "enableACES", "enableAgX", "neutralDisplay",
                        "rawDisplay", "enableGamma", "ditherMode"):
            self.assertIn(f'"{uniform}"', self.bloom_c)

    def test_ray_preview_uses_the_shared_transform_and_fails_closed(self):
        self.assertIn(
            "gX_RendererGFX_Display_Draw(gfx, previewTexture,", self.oracle)
        self.assertNotIn("gfx->bloom.compositeShader", self.oracle)
        self.assertNotIn("displaySceneLoc", self.oracle)
        self.assertNotIn("displaySceneLoc", self.oracle_h)
        self.assertNotIn("displayDitherModeLoc", self.oracle_h)
        start = self.oracle.index(
            "gX_RendererGFX_Display_Draw(gfx, previewTexture")
        end = self.oracle.index("targetWidth = target->texture.width", start)
        preview = self.oracle[start:end]
        self.assertIn("return;", preview)
        self.assertNotIn("gX_Texture_Draw(previewTexture", preview)

    def test_taa_writes_only_the_presented_target(self):
        self.assertIn("taaSrc", self.taa)
        self.assertNotIn("gX_Drawing_BeginTexture(renderer.canvas)", self.taa)
        self.assertIn("taaSrc->texture.width", self.taa)
        self.assertIn(".dst = (gX_Rectangle){0, 0, copyW, copyH}", self.taa)

    def test_gate_is_wired(self):
        self.assertIn("test_display_shared_tonemap.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
