#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I100 display failure-route contract. Targets and programs must be
#   checked before they are marked fresh; Present consumes only the explicit
#   display result and blits the real source extent; the display intermediate
#   is not an optional effect.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
TEXTURE = ROOT / "src/renderer/gfx/texture.c"
BLOOM = ROOT / "src/renderer/gfx/bloom.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
GFX = ROOT / "src/renderer/gfx.c"
MAKEFILE = ROOT / "Makefile"


class DisplayRoutingContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.texture = TEXTURE.read_text()
        cls.bloom = BLOOM.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.update = UPDATE.read_text()
        cls.gfx = GFX.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_render_targets_are_admitted_before_loaded(self):
        self.assertIn("gX_RendererGFX_RT_IsUsable", self.texture)
        self.assertIn("gX_RHI_FBO_IsComplete", self.texture)
        self.assertIn("map->wrapper.loadingState.loadAsap = false", self.texture)
        self.assertIn("gX_TraceLog_GFX(gX_LOG_ERROR,\n            \"RT_LOAD: rejected incomplete target", self.texture)
        self.assertIn("previousRead", self.texture)
        self.assertIn("gX_RHI_BindReadFBO(previousRead)", self.texture)

    def test_display_program_and_freshness_are_validated(self):
        self.assertIn("Bloom_ShaderReady", self.bloom)
        self.assertIn("gX_RHI_Shader_GetDefault", self.bloom)
        self.assertIn("tonemap shader unavailable", self.bloom)
        self.assertIn("gfx->common.displayFresh = 1", self.bloom)

    def test_display_uses_target_extent(self):
        self.assertIn("displayWidth = (gX_F32)displayTgt->texture.width", self.bloom)
        self.assertIn("gX_Drawing_DrawScreenQuad(0, 0,", self.bloom)
        self.assertIn("displayWidth, displayHeight)", self.bloom)
        self.assertIn("return accepted;", self.bloom)
        self.assertIn("srcW = (gX_U32)displayTgt->texture.width", self.pipeline)
        self.assertIn("0, 0, srcW, srcH, 0, 0,", self.pipeline)
        self.assertIn("dstW, dstH, gX_RHI_COLOR_BUFFER_BIT", self.pipeline)

    def test_present_has_no_untransformed_hdr_fallback(self):
        start = self.pipeline.index("static gX_I1 Pass_PresentClear")
        end = self.pipeline.index("static gX_I0 Pass_Run_Hud", start)
        present = self.pipeline[start:end]
        self.assertNotIn("srcId = gfx->bloom.hdrScene.wrapper.rt.id", present)
        self.assertNotIn("srcId = gfx->bloom.scene.wrapper.rt.id", present)
        self.assertIn("no fresh display target", present)
        self.assertIn("gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT)", present)
        self.assertIn("Pass_PresentClear(outTgt)", present)

    def test_display_intermediate_and_hdr_composite_lifecycle(self):
        self.assertEqual(self.update.count(
            "gX_RendererGFX_RenderTexture_Update(&gfx->bloom.scene);"), 1)
        effects = self.update.index("gX_RendererGFX_Feature_HasEffects(gfx)")
        scene = self.update.index(
            "gX_RendererGFX_RenderTexture_Update(&gfx->bloom.scene);")
        self.assertGreater(scene, effects)
        self.assertIn("SYNC_RT(bloom.hdrComposite)", self.texture)
        self.assertIn('"bloom.hdrComposite"', self.pipeline)
        for shader in ("extractShader", "blurHShader", "blurVShader",
                       "compositeShader", "tonemapShader", "luminanceShader"):
            self.assertIn(f"gX_RendererGFX_Shader_Unload(&gfx->bloom.{shader})",
                          self.gfx)

    def test_gate_is_wired(self):
        self.assertIn("test_display_routing_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
