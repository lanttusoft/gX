#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I100 P2 — output ownership, color-image identity, TAA alpha, dither
#   ownership, palette eligibility and exposure-meter validity.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DisplayOutputOwnershipContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        cls.bloom_c = (ROOT / "src/renderer/gfx/bloom.c").read_text()
        cls.bloom_h = (ROOT / "src/renderer/gfx/bloom.h").read_text()
        cls.taa = (ROOT / "src/renderer/gfx/taa.c").read_text()
        cls.features_c = (ROOT / "src/renderer/gfx/features.c").read_text()
        cls.features_h = (ROOT / "src/renderer/gfx/features.h").read_text()
        cls.texture = (ROOT / "src/renderer/gfx/texture.c").read_text()
        cls.update = (ROOT / "src/renderer/gfx/update.c").read_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_missing_composite_scratch_fails_closed(self):
        self.assertIn("composite scratch unavailable", self.pipeline)
        self.assertIn("gfx->common.compositeTarget = outputRT;", self.pipeline)
        self.assertIn("gfx->common.compositeTarget = &renderer.canvas;",
                      self.pipeline)
        self.assertIn("gfx->bloom.scene.wrapper.loadingState.loaded",
                      self.pipeline)
        self.assertIn("gfx->bloom.ssrScene.wrapper.loadingState.loaded",
                      self.features_c)
        self.assertNotIn("!gfx->bloom.scene.wrapper.loadingState.loaded",
                         self.features_c)

    def test_present_and_fxaa_compare_color_identity(self):
        self.assertIn("gX_RendererGFX_DisplayRouter_SameImage(srcTexId, outTgt->texture.id)",
                      self.pipeline)
        self.assertIn("gX_RendererGFX_DisplayRouter_SameImage(srcTexId,", self.pipeline)
        self.assertIn("gfx->sceneColorLDR.wrapper.loadingState.loaded",
                      self.pipeline)
        self.assertIn("srcTexId = gfx->sceneColorLDR.wrapper.rt.texture.id;",
                      self.pipeline)

    def test_taa_preserves_alpha_and_grading_history(self):
        self.assertIn("gX_RHI_Color_Mask(1, 1, 1, 0)", self.taa)
        self.assertIn("gX_RHI_Color_Mask(savedColorMask[0] != 0",
                      self.taa)
        self.assertIn("taaSrc->texture.width", self.taa)
        for field in ("vignette", "saturation", "contrast"):
            self.assertIn(
                f"gX_RendererGFX_TAA_HashF32(signature, gfx->bloom.{field})",
                self.taa)
        self.assertIn("gfx->bloom.exposure", self.taa)

    def test_dither_has_one_final_owner(self):
        self.assertIn("gX_RendererGFX_Feature_PaletteActive(gfx)",
                      self.bloom_c)
        self.assertIn("fxaaOwnsDither", self.bloom_c)
        self.assertIn("gX_RendererGFX_Feature_PaletteActive(gfx)",
                      self.pipeline)
        self.assertIn("if (gX_RendererGFX_Feature_PaletteActive(gfx))",
                      self.pipeline)

    def test_exposure_meter_falls_back_to_manual(self):
        self.assertIn("meterValid", self.bloom_h)
        self.assertIn("gfx->bloom.meterValid = 1;", self.bloom_c)
        self.assertIn("gfx->bloom.meterValid = 0;", self.bloom_c)
        self.assertIn("useAdapted", self.bloom_c)
        self.assertIn("gX_RHI_Shader_GetDefault", self.bloom_c)

    def test_palette_predicate_is_actual_eligibility(self):
        self.assertIn("gX_RendererGFX_Feature_PaletteActive", self.features_h)
        self.assertIn("gX_RendererGFX_Feature_PaletteActive", self.features_c)
        self.assertIn("gfx->paletteShader.loaded", self.features_c)
        self.assertIn("gfx->sceneColorLDR.wrapper.loadingState.loaded",
                      self.features_c)

    def test_render_target_probe_restores_read_binding(self):
        self.assertIn("gX_RHI_GetReadFBO", self.texture)
        self.assertIn("gX_RHI_BindReadFBO(previousRead)", self.texture)
        self.assertIn("map->wrapper.loadingState.loaded = true;", self.texture)
        self.assertIn("map->wrapper.loadingState.loadAsap = false;",
                      self.texture)
        #ai: G09 — velocity resize owns an unload-then-reload helper.
        self.assertIn(
            "gX_RendererGFX_RT_ReloadSized(&gfx->velocity.map",
            self.update)

    def test_gate_is_wired(self):
        self.assertIn("test_display_output_ownership.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
