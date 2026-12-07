#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I100 slice 2 — Raw is a reversible effective mask, in-processing SSGI
#   stays soloable, fog producers/consumers agree, and display exposure has
#   separate manual and adapted owners.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]


class DisplayEffectiveMaskContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.features_c = (ROOT / "src/renderer/gfx/features.c").read_text()
        cls.features_h = (ROOT / "src/renderer/gfx/features.h").read_text()
        cls.bloom_c = (ROOT / "src/renderer/gfx/bloom.c").read_text()
        cls.bloom_h = (ROOT / "src/renderer/gfx/bloom.h").read_text()
        cls.pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        cls.shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        cls.draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        cls.fog = (ROOT / "src/renderer/gfx/fog_volume.c").read_text()
        cls.water = (ROOT / "src/renderer/water.c").read_text()
        cls.update = (ROOT / "src/renderer/gfx/update.c").read_text()
        cls.editor = editor_source_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def look_panel(self):
        start = self.editor.index("static gX_I0 gfx_look_panel(")
        end = self.editor.index("static gX_I0 gfx_quality_panel(", start)
        return self.editor[start:end]

    def test_raw_fog_producers_and_consumers_share_the_mask(self):
        for predicate in ("gX_RendererGFX_Feature_FogEnabled",
                          "gX_RendererGFX_Feature_VolumeFogEnabled"):
            self.assertIn(predicate, self.features_h)
            self.assertIn(predicate, self.features_c)
        self.assertIn("gX_RendererGFX_Feature_FogEnabled(gfx)", self.shader)
        self.assertIn("gX_RendererGFX_Feature_VolumeFogEnabled(gfx)",
                      self.shader)
        #ai: GX-I143 — SSR shares the mask through LutCurrent instead of an
        #    inline predicate; planar fog keeps the direct predicate.
        self.assertEqual(self.draw.count(
            "gX_RendererGFX_Feature_VolumeFogEnabled(gfx)"), 1)
        self.assertIn("gX_RendererGFX_FogVolume_LutCurrent(gfx)", self.draw)
        lut_start = self.fog.index(
            "gX_I1 gX_RendererGFX_FogVolume_LutCurrent")
        lut_end = self.fog.index(
            "gX_I0 gX_RendererGFX_FogVolume_LutPass", lut_start)
        self.assertIn("gX_RendererGFX_Feature_VolumeFogEnabled(gfx)",
                      self.fog[lut_start:lut_end])
        self.assertIn("gX_RendererGFX_Feature_FogEnabled(water->gfxRef)",
                      self.water)
        self.assertEqual(self.fog.count(
            "if (!gX_RendererGFX_Feature_VolumeFogEnabled(gfx)) return;"), 5)
        self.assertNotIn("if (!gfx->state.ENABLE_VOLUME_FOG) return;",
                         self.fog)
        self.assertIn("gX_RendererGFX_Feature_VolumeFogEnabled(gfx))\n"
                      "            gX_RendererGFX_FogVolume_LutPass(gfx);",
                      self.pipeline)

    def test_ssgi_solo_survives_raw(self):
        start = self.bloom_c.index("gX_I1 ssgiActive")
        end = self.bloom_c.index("gX_I1 compositeReady", start)
        self.assertNotIn("!raw", self.bloom_c[start:end])
        self.assertIn(
            "(ssgiActive || hdrEffectsActive) && compositeReady",
            self.bloom_c)

    def test_ssr_hdr_routing_is_one_predicate(self):
        self.assertIn("gX_RendererGFX_Feature_SsrHdrEnabled",
                      self.features_h)
        self.assertIn("gX_RendererGFX_Feature_SsrHdrEnabled",
                      self.features_c)
        self.assertNotIn("gfx->state.SSR_HDR", self.pipeline)
        self.assertLess(
            self.pipeline.index("Pass_On_SsrHdr"),
            self.pipeline.index(
                "gX_RendererGFX_Feature_SsrHdrEnabled(gfx)"))
        self.assertIn("if (gX_RendererGFX_Feature_SsrHdrEnabled(gfx))\n"
                      "        return gfx->bloom.ssrScene.wrapper.rt.texture;",
                      self.bloom_c)
        self.assertIn("gX_RendererGFX_DisplayRouter_SceneCopy(", self.pipeline)
        self.assertIn("route == GX_DISPLAY_SCENE_COPY_SSR_SCENE",
                      self.pipeline)
        self.assertIn("gX_RendererGFX_Feature_SsrHdrEnabled", self.pipeline)

    def test_raw_look_is_reversible(self):
        panel = self.look_panel()
        self.assertIn("Raw look (bypass optional post)", panel)
        self.assertIn(
            "ENABLE_RAW_OUTPUT = gfx->state.ENABLE_RAW_OUTPUT ? 0 : 1",
            panel)
        for flag in ("ENABLE_BLOOM", "ENABLE_TAA", "ENABLE_SSR",
                     "ENABLE_SSAO", "ENABLE_VOLUME_FOG"):
            self.assertNotIn(f"{flag} = 0", panel)

    def test_exposure_has_separate_manual_and_adapted_owners(self):
        self.assertIn("gX_RendererGFX_Bloom_EffectiveExposure", self.bloom_h)
        self.assertIn("gX_RendererGFX_Bloom_EffectiveExposure", self.bloom_c)
        self.assertNotIn("gfx->bloom.exposure = gfx->bloom.adaptedExposure;",
                         self.bloom_c)
        exposure = self.bloom_c[
            self.bloom_c.index(
                "gX_F32 gX_RendererGFX_Bloom_EffectiveExposure"):]
        self.assertIn("!isfinite(exposure) || exposure < 0.0f", exposure)
        self.assertIn("exposure > 64.0f", exposure)
        self.assertIn("gX_RendererGFX_Bloom_EffectiveExposure(gfx));",
                      self.bloom_c)
        self.assertIn("manual exposure", self.editor)
        self.assertIn("if (gfx->bloom.autoExposure)\n"
                      "        gX_RendererGFX_Shader_Update(&gfx->bloom.luminanceShader, gfx);",
                      self.update)
        self.assertIn("if (gfx->bloom.autoExposure) {", self.update)

    def test_gate_is_wired(self):
        self.assertIn("test_display_effective_mask.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
