#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C08 — display-free contract for equirect wrap and LUT tokens.
"""Pin sky texture/token, water age-one admission and fog view tokens."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SSR_H = (ROOT / "src/renderer/gfx/ssr.h").read_text()
DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
WATER = (ROOT / "src/renderer/water.c").read_text()
FOG = (ROOT / "src/renderer/gfx/fog_volume.c").read_text()
TEXTURE_H = (ROOT / "src/renderer/gfx/texture.h").read_text()
TEXTURE_C = (ROOT / "src/renderer/gfx/texture.c").read_text()
UPDATE = (ROOT / "src/renderer/gfx/update.c").read_text()
PIPELINE = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
GATE = (ROOT / "scripts/sky_fog_freshness_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()


class SkyFogFreshnessContract(unittest.TestCase):
    def test_sky_lut_wrap_and_generation(self):
        self.assertIn("equirect", TEXTURE_H)
        self.assertIn("gX_RHI_TEXTURE_WRAP_S, gX_RHI_REPEAT", TEXTURE_C)
        self.assertIn("gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE", TEXTURE_C)
        self.assertIn("EQUIRECT_WRAP", TEXTURE_C)
        self.assertIn("skyLutTexId", SSR_H)
        self.assertIn("skyLutToken", SSR_H)
        self.assertIn("skyLutTexId", DRAW)
        self.assertIn("skyLutToken", DRAW)
        self.assertIn("GX_T_SKY_LUT_TOKEN_LEGACY", DRAW)
        self.assertIn("gfx_sky_state_token", DRAW)

    def test_rejected_sky_draw_does_not_publish_a_base(self):
        self.assertIn("static gX_I1 gfx_sky_upload_and_draw", DRAW)
        self.assertIn("return accepted;", DRAW)
        self.assertIn("GX_T_SKY_LUT_DRAW_REJECT", PIPELINE)
        self.assertIn("sky_reject_fresh", GATE)

    def test_fog_sky_repeat_disables_the_live_hud(self):
        gate = (ROOT / "scripts/fog_sky_check.py").read_text()
        self.assertIn('"GX_T_HUD": "0"', gate)
        self.assertIn("diff-based fixed-repeat audit", gate)

    def test_file_sky_resolved_identity(self):
        gfx_h = (ROOT / "src/renderer/gfx.h").read_text()
        schema = (ROOT / "src/renderer/gfx/schema.c").read_text()
        self.assertIn("skyboxResolved", gfx_h)
        self.assertIn("gX_Path_ResolveOverride(\"texture\"", schema)
        self.assertIn("gfx->sky.skyboxResolved", schema)
        self.assertIn("SkyResolvedChanged", schema)
        self.assertIn("GX_T_SKY_IDENTITY_TRACE", schema)
        texture = (ROOT / "src/renderer/gfx/texture.c").read_text()
        self.assertIn("texture->loadFailed =", texture)
        self.assertIn("retry on source change", texture)
        gate = (ROOT / "scripts/sky_fog_freshness_check.py").read_text()
        self.assertIn("skybox_failure_run", gate)
        self.assertIn("expected 1", gate)

    def test_water_age_one_uses_the_token(self):
        self.assertIn("gX_RendererGFX_Sky_LutFresh(water->gfxRef, 1)", WATER)
        self.assertIn("gX_RendererGFX_Sky_LutFresh", DRAW)
        self.assertIn("gX_RendererGFX_Sky_LutFresh(gfx, 0)", FOG)

    def test_fog_view_token(self):
        self.assertIn("fogLutViewToken", SSR_H)
        self.assertIn("FogVolume_ViewToken", FOG)
        self.assertIn("fogLutViewToken", FOG)
        self.assertIn("FOG_LUT: fresh", FOG)
        self.assertIn("GX_T_FOG_VIEW_EDIT_FRAME", UPDATE)
        self.assertIn("GX_T_SKY_EDIT_FRAME", UPDATE)

    def test_fog_generation_acceptance(self):
        for token in ("GX_T_FOG_GEN_DRAW_REJECT_FRAME",
                      "GX_T_FOG_GEN_GL_FAIL_FRAME",
                      "GX_T_FOG_PLANAR_GEN_DRAW_REJECT_FRAME",
                      "GX_T_FOG_PLANAR_GEN_GL_FAIL_FRAME",
                      "FOG_GEN_ACCEPT", "genOk"):
            self.assertIn(token, FOG)
        for token in ("fog_gen_reject_gen", "main fog rejected generation",
                      "fog_gen_glfail_gen", "GL-error generation",
                      "fog generation did not recover"):
            self.assertIn(token, GATE)

    def test_fog_generation_interface_is_required(self):
        shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        for token in ("fogGenReq",
                      "{\"lutMode\", gX_RHI_INT}",
                      "{\"invProjection\", gX_RHI_FLOAT_MAT4}",
                      "{\"invView\", gX_RHI_FLOAT_MAT4}",
                      "GX_T_SHADER_INTERFACE_OMIT"):
            self.assertIn(token, shader)
        for token in ("FogVolume_GenLocationsReady", "genLocsOk",
                      "GX_T_FOG_GEN_UPLOAD_FAIL_FRAME",
                      "GX_T_FOG_LUT_UPLOAD_FAIL_FRAME",
                      "GX_T_FOG_PLANAR_GEN_UPLOAD_FAIL_FRAME"):
            self.assertIn(token, FOG)
        self.assertIn("fog_interface_log", GATE)

    def test_fog_lut_acceptance(self):
        for token in ("GX_T_FOG_LUT_DRAW_REJECT",
                      "GX_T_FOG_LUT_SECOND_VIEW_REJECT",
                      "lutAccepted", "accepted=%d",
                      "gfx->ssr.fogLutFrame = 0"):
            self.assertIn(token, FOG)
        for token in ("fog_reject_accepts", "fog_two_accepts",
                      "first fog view authorized a rejected second"):
            self.assertIn(token, GATE)

    def test_gate_is_registered(self):
        self.assertIn("[gate.sky-fog-freshness]", MANIFEST)
        self.assertIn("sky-fog-freshness-check", MAKEFILE)
        self.assertIn("SKY_FOG_FRESHNESS_CHECK", GATE)
        self.assertIn("equirect wrap not repeat/clamp", GATE)
        self.assertIn("FOG_LUT", GATE)


if __name__ == "__main__":
    unittest.main()
