#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I112 C2a — volume fog must generate against the resolved linear scene
#   before bloom and composite into hdrComposite before the display transform.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
FOG_C = ROOT / "src/renderer/gfx/fog_volume.c"
FOG_H = ROOT / "src/renderer/gfx/fog_volume.h"
BLOOM_C = ROOT / "src/renderer/gfx/bloom.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
DRAW = ROOT / "src/renderer/gfx/draw.c"
SHADER = ROOT / "src/renderer/gfx/shader.c"
SSR_H = ROOT / "src/renderer/gfx/ssr.h"
UPDATE = ROOT / "src/renderer/gfx/update.c"
LOAD = ROOT / "src/renderer/gfx/load.c"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
FX_PANEL = ROOT / "src/tools/gfx/fx_panel.cpp"
CHECK = ROOT / "scripts/fog_volume_check.py"
MAKEFILE = ROOT / "Makefile"
CONTRACT = ROOT / "docs/gfx_pipeline_contract.md"


class FogHdrContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fog = FOG_C.read_text()
        cls.header = FOG_H.read_text()
        cls.bloom = BLOOM_C.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.draw = DRAW.read_text()
        cls.shader = SHADER.read_text()
        cls.ssr_header = SSR_H.read_text()
        cls.update = UPDATE.read_text()
        cls.load = LOAD.read_text()
        cls.schema = SCHEMA.read_text()
        cls.fx_panel = FX_PANEL.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.contract = CONTRACT.read_text()

    def test_generation_uses_linear_scene_and_no_ldr_cap(self):
        self.assertIn("gX_Texture linearScene", self.fog)
        self.assertIn("gX_RHI_Tex_BindOnUnit(linearScene.id", self.fog)
        self.assertIn("gX_RHI_UniformInt(gfx->fogVolume.genClampLdrLoc, 0)",
                      self.fog)
        self.assertIn("fogVolume.genFrame", self.fog)
        self.assertIn("gX_U64 genFrame", self.header)
        start = self.fog.index("gX_I0 gX_RendererGFX_FogVolume_Draw")
        end = self.fog.index("gX_I1 gX_RendererGFX_FogVolume_LutFresh", start)
        draw = self.fog[start:end]
        self.assertNotIn("gfx->bloom.scene.wrapper.rt.texture.id", draw)
        self.assertIn("FOG: gen linear", draw)

    def test_fog_and_lut_consumers_require_current_generation(self):
        #ai: GX-I143 — a loaded target is not fresh by itself. The producer
        #    stamps frame/writer/texture generation; SSR and the inspector
        #    require the current main-view generation, while forward IBL keeps
        #    the documented age-one allowance.
        for token in ("gX_I32 genWriter", "gX_U32 genTexId",
                      "gX_RendererGFX_FogVolume_LutCurrent"):
            self.assertIn(token, self.header)
        self.assertIn("gX_U32 fogLutTexId", self.ssr_header)
        for token in ("GX_T_FOG_SKIP_MAIN", "GX_T_FOG_SKIP_LUT",
                      "GX_T_FOG_SKIP_LUT_FROM", "GX_T_FOG_SKIP_PLANAR"):
            self.assertIn(token, self.fog)
            self.assertIn(token, self.check)
        self.assertIn("genWriter = 1", self.fog)
        self.assertIn("genWriter = 2", self.fog)
        self.assertIn("fogLutTexId = gfx->ssr.fogLut.wrapper.rt.texture.id",
                      self.fog)
        current = self.fog[
            self.fog.index("gX_I1 gX_RendererGFX_FogVolume_LutCurrent"):
            self.fog.index("gX_I0 gX_RendererGFX_FogVolume_LutPass")]
        self.assertIn("gfx->ssr.fogLutFrame != maindata.frameCount", current)
        self.assertIn("gfx->ssr.fogLutTexId", current)

        ssr = self.draw[
            self.draw.index("gX_I0 gX_RendererGFX_Draw_SSR"):
            self.draw.index("gX_I0 gX_RendererGFX_Draw_Transparent")]
        self.assertIn("gX_RendererGFX_FogVolume_LutCurrent", ssr)
        self.assertIn("SSR_FOG_LUT current=", ssr)
        self.assertNotIn("gX_RendererGFX_FogVolume_LutFresh", ssr)
        self.assertIn("gX_RendererGFX_FogVolume_LutFresh", self.shader)

        for token in ("RT_VIEW fog fresh=", "genWriter == 1",
                      "RT_VIEW fogLut fresh=",
                      "gX_RendererGFX_FogVolume_LutCurrent"):
            self.assertIn(token, self.pipeline)
        self.assertIn("fogLutTexId = 0", self.update)
        self.assertGreaterEqual(self.update.count("genWriter = 0"), 2)
        self.assertIn("fogLutTexId = 0", self.load)
        self.assertIn("genWriter = 0", self.load)
        self.assertIn("fogLutTexId = 0", self.schema)
        self.assertIn("genWriter = 0", self.schema)
        for token in ("RT_VIEW fog fresh=1", "RT_VIEW fog fresh=0",
                      "RT_VIEW fogLut fresh=1", "RT_VIEW fogLut fresh=0",
                      "SSR_FOG_LUT current=", "fog_retained",
                      "fogLut_retained", "ssr_fog_one", "ssr_fog_two",
                      'fresh_hits[-1] != ("1", "0")',
                      'one_hits[-1] != ("0", "1")',
                      'two_hits[-1] != ("0", "2")',
                      "freshness: fog=current/stale"):
            self.assertIn(token, self.check)

    def test_composite_is_in_linear_scene_before_display(self):
        self.assertIn("fogTarget", self.fog)
        self.assertIn("FOG: composite hdr", self.fog)
        self.assertIn("alpha=preserve", self.fog)
        self.assertIn("gX_RHI_Blend_Func_Separate(gX_RHI_ONE, gX_RHI_ONE,",
                      self.fog)
        self.assertIn("gX_RHI_ZERO, gX_RHI_ONE", self.fog)
        self.assertNotIn("Bloom_AddVolumeFog", self.bloom)

    def test_fog_pass_precedes_bloom(self):
        fog = self.pipeline.index('{"fog",')
        bloom = self.pipeline.index('{"bloom",')
        self.assertLess(fog, bloom)
        self.assertNotIn(
            '{"fog",         Pass_On_OptionalPost, Pass_Run_Fog,       "bloom.scene',
            self.pipeline)

    def test_visible_defaults_enables_volume_fog(self):
        start = self.fx_panel.index(
            "static gX_I0 gfx_fogvolume_visible_defaults")
        end = self.fx_panel.index("\n}\n", start)
        block = self.fx_panel[start:end]
        for token in ("gfx->fogVolume.density = 0.003f;",
                      "gfx->fogVolume.heightFalloff = 1.2f;",
                      "gfx->fogVolume.scattering = 1.0f;",
                      "gfx->fogVolume.hgAsymmetry = 0.85f;",
                      "gfx->fogVolume.matchSceneFog = 1;",
                      "gX_Tools_Gfx_MarkEdited();",
                      'gfx_fx_feature_set(gfx, (const gX_I8 *)"volume-fog", 1);'):
            self.assertIn(token, block)
        self.assertIn('if (ImGui::Button("visible defaults"))\n'
                      '        gfx_fogvolume_visible_defaults(gfx);',
                      self.fx_panel)
        self.assertIn("enables volume fog", self.fx_panel)

    def test_gate_and_docs_pin_the_path(self):
        for needle in ("FOG: gen linear", "clamp=0", "FOG: composite hdr"):
            self.assertIn(needle, self.check)
        self.assertIn("test_fog_hdr_contract.py", self.makefile)
        self.assertIn("linear HDR", self.contract)
        self.assertIn("before display", self.contract)


if __name__ == "__main__":
    unittest.main()
