#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for G25 fog shadow-copy admission and reset arms.
import unittest

import numpy as np

import fog_shadow_admission_check as check


ROOT = check.ROOT


class FogShadowAdmissionTests(unittest.TestCase):
    def test_copies_require_current_source(self):
        source = (ROOT / "src/renderer/gfx/fog_volume.c").read_text()
        self.assertIn(
            "gX_RendererGFX_Shadow_FrameCurrent(\n"
            "            gfx->shadowState.sunFrame, frame)", source)
        self.assertIn(
            "gX_RendererGFX_Shadow_FrameCurrent(\n"
            "                    gfx->shadowState.pointFrame[li], frame)", source)
        self.assertIn("gfx->fogVolume.csmCopyCount = 0;", source)
        self.assertIn("gfx->fogVolume.csmCopyCount = 1;", source)
        self.assertIn("gfx->fogVolume.csmCopyCount = ci + 1;", source)
        self.assertIn("gfx->fogVolume.csmCopyFrame = (gX_U32)frame;", source)
        self.assertIn(
            "gfx->fogVolume.csmCopyFrame != (gX_U32)maindata.frameCount", source)
        self.assertEqual(source.count("FogVolume_UploadShadowAdmission(gfx);"), 3)
        self.assertNotIn(
            "gX_RHI_UniformInt(gfx->fogVolume.genCascadeCountLoc, "
            "gfx->csm.cascadeCount);", source)

    def test_fault_and_transition_hooks(self):
        source = (ROOT / "src/renderer/gfx/fog_volume.c").read_text()
        self.assertIn('getenv("GX_T_FOG_CSM_COPY_FAIL")', source)
        self.assertIn('getenv("GX_T_FOG_CSM_ATTACH_FAIL")', source)
        self.assertIn('getenv("GX_T_FOG_PT_COPY_FAIL")', source)
        self.assertIn('getenv("GX_T_FOG_PT_COPY_FACE_FAIL")', source)
        self.assertIn('getenv("GX_T_FOG_PT_ATTACH_FAIL")', source)
        self.assertIn('getenv("GX_T_FOG_SHADOW_TRACE")', source)
        self.assertIn("attach_failed=%d", source)
        gate = (ROOT / "scripts/fog_shadow_admission_check.py").read_text()
        for token in ("GX_T_FOG_CSM_ATTACH_FAIL", "GX_T_FOG_PT_ATTACH_FAIL",
                      "csm attach fail", "point attach fail"):
            self.assertIn(token, gate)
        self.assertIn("csmCopyValidFar", source)
        self.assertIn("gX_RHI_FBO_IsComplete()", source)
        self.assertIn("gX_RHI_GetError()", source)
        self.assertIn("gfx->fogVolume.ptShadowTiles[n * 4 + 3] = 0.0f;", source)
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        self.assertIn('getenv("GX_T_CSM_TRANSITION")', update)
        shader = (ROOT / "resources/shader/gfx_fog_vol_gen.frag").read_text()
        self.assertIn("uniform int   shadowEnabled = 1;", shader)
        self.assertIn("if (shadowEnabled == 0) return 1.0;", shader)
        self.assertIn("uniform float csmValidFar", shader)
        self.assertIn("if (t > csmValidFar) return 1.0;", shader)

    #[ai: idea=GX-I366] fog point-shadow range gating and live controls.
    def test_point_shadow_range_gate_contract(self):
        source = (ROOT / "src/renderer/gfx/fog_volume.c").read_text()
        header = (ROOT / "src/renderer/gfx/fog_volume.h").read_text()
        shader = (ROOT / "resources/shader/gfx_fog_vol_gen.frag").read_text()
        gate = (ROOT / "scripts/fog_shadow_admission_check.py").read_text()
        self.assertIn("ptShadowRanges[GX_FOGVOL_MAX_POINT_LIGHTS]",
                      header)
        self.assertIn("genPointShadowRangeLoc", header)
        self.assertIn("uniform float fogPointShadowRange[8];", shader)
        self.assertIn("ld <= ptTile.y", shader)
        self.assertIn("(ptRange <= 0.0 || ld <= ptRange)", shader)
        self.assertIn("gfx->fogVolume.ptShadowRanges[n] = l->shadowRange;",
                      source)
        self.assertIn("gfx->fogVolume.ptShadowRanges[n] = 0.0f;", source)
        self.assertIn(
            "gX_RHI_Uniform_FloatArray(gfx->fogVolume.genPointShadowRangeLoc,",
            source)
        self.assertIn("tileRange0=%.3f", source)
        for token in ("require_fog_effect", "FOG_EFFECT_MIN_CHANGED",
                      "FOG_EFFECT_MIN_MAX", "require_fog_fallback",
                      "FOG_FALLBACK_MAX_MEAN", "FOG_FALLBACK_MAX_CHANGED",
                      "point fog shadows", "point_range_on",
                      "point range positive", "point range fallback",
                      "tile_range=25.0", "tile_range=0.01"):
            self.assertIn(token, gate)

    #[ai: idea=GX-I247, reason="pin fitted atlas capacity, transactional init and half-texel inset"]
    def test_point_atlas_size_transaction_and_texel_contract(self):
        source = (ROOT / "src/renderer/gfx/fog_volume.c").read_text()
        header = (ROOT / "src/renderer/gfx/fog_volume.h").read_text()
        shader = (ROOT / "resources/shader/gfx_fog_vol_gen.frag").read_text()
        gate = (ROOT / "scripts/fog_shadow_admission_check.py").read_text()
        body = source[
            source.index("static gX_I0 FogVolume_UpdatePointShadowCopies"):
            source.index("gX_I0 gX_RendererGFX_FogVolume_TraceShadowAdmission")]
        self.assertIn("ptShadowAtlasTile;", header)
        self.assertNotIn("gX_GFX_POINT_SHADOW_ARRAY_SIZE", source)
        for token in (
            "const gX_RHI_Caps *caps = gX_RHI_GetCaps();",
            "caps->maxTextureSize > 0",
            "GX_T_FOG_PT_ATLAS_MAX_TEX",
            "GX_T_FOG_PT_ATLAS_STORAGE_FAIL_ONCE",
            "GX_T_FOG_PT_ATLAS_FBO_FAIL_ONCE",
            "GX_T_FOG_PT_ATLAS_INCOMPLETE_FAIL_ONCE",
            "p = (gX_U32)gfx->common.pointShadowSize;",
            "tile = maxTex / (6u * (gX_U32)GX_FOGVOL_MAX_PT_SHADOW);",
            "if (tile > p) tile = p;",
            "tileSize = gfx->fogVolume.ptShadowAtlasTile;",
            "gX_U32 dx = (gX_U32)(slot * 6 + f) * tileSize;",
            "0, 0, p, p, dx, 0, tileSize, tileSize,",
            "gX_RHI_Tex_Delete(tex);",
            "gX_RHI_FBO_Delete(atlasFbo);",
            "gX_RHI_FBO_Delete(srcFbo);",
            "gfx->fogVolume.ptShadowAtlasTile = 0;",
            "gfx->fogVolume.ptShadowInited = 0;",
        ):
            self.assertIn(token, body)
        self.assertIn("1.0f / (gX_F32)(6 * GX_FOGVOL_MAX_PT_SHADOW)",
                      source)
        self.assertLess(
            body.index("gX_RHI_FBO_IsComplete()"),
            body.index("ptShadowInited = 1;"))
        self.assertEqual(body.count("ptShadowInited = 1;"), 1)
        for token in (
            "float tilePx = float(textureSize(fogPointShadowAtlas, 0).y);",
            "float inset = 0.5 / max(tilePx, 1.0);",
            "uv = clamp(uv, vec2(inset), vec2(1.0 - inset));",
        ):
            self.assertIn(token, shader)
        for token in (
            "def atlas_init",
            "def require_atlas_retry",
            "GX_T_FOG_PT_ATLAS_MAX_TEX",
            "GX_T_FOG_PT_ATLAS_STORAGE_FAIL_ONCE",
            "GX_T_FOG_PT_ATLAS_FBO_FAIL_ONCE",
            "GX_T_FOG_PT_ATLAS_INCOMPLETE_FAIL_ONCE",
            "PTSHADOW: atlas init rejected reason=",
            "point cap23 fallback",
            "point init retry",
        ):
            self.assertIn(token, gate)

    def test_fixtures_isolate_shadow_sources(self):
        csm = check.fixture(cascades=2)
        self.assertTrue(csm["state"]["ENABLE_VOLUME_FOG"])
        self.assertFalse(csm["state"]["ENABLE_FOG"])
        self.assertEqual(csm["csm"]["cascadeCount"], 2)
        self.assertTrue(csm["state"]["ENABLE_SHADOWS"])
        off = check.sun_off()
        self.assertFalse(off["state"]["ENABLE_SHADOWS"])
        self.assertFalse(off["sun"]["castShadows"])
        point = check.fixture(point=True)
        self.assertTrue(point["state"]["ENABLE_POINT_SHADOWS"])
        self.assertFalse(point["state"]["ENABLE_SHADOWS"])
        self.assertTrue(point["lights"][0]["castShadows"])
        point_off = check.point_off()
        self.assertFalse(point_off["state"]["ENABLE_POINT_SHADOWS"])
        self.assertFalse(point_off["lights"][0]["castShadows"])


    #[ai: idea=GX-I366] fog-only effect control rejects identical frames and accepts subtle darkening.
    def test_fog_effect_control_rejects_identical_frames(self):
        image = np.full((100, 100, 3), 128, dtype=np.uint8)
        with self.assertRaisesRegex(
                RuntimeError, "fog shadow response too small"):
            check.require_fog_effect("synthetic", image, image.copy())
        effect = image.copy()
        effect[30:50, 20:80] = 126
        mean, changed, maximum = check.require_fog_effect(
            "synthetic", effect, image)
        self.assertGreater(mean, 0.0)
        self.assertGreaterEqual(changed, 500)
        self.assertGreaterEqual(maximum, 2)

    #[ai: idea=GX-I366] fog range fallback rejects residual one-level fog shadows.
    def test_fog_range_fallback_rejects_residual_shadows(self):
        image = np.full((100, 100, 3), 128, dtype=np.uint8)
        self.assertEqual(
            check.require_fog_fallback("synthetic", image, image.copy()),
            (0.0, 0.0, 0))
        residual = image.copy()
        residual[30:35, 20:40] = 127
        with self.assertRaisesRegex(
                RuntimeError, "fog range fallback differs"):
            check.require_fog_fallback("synthetic", residual, image)

if __name__ == "__main__":
    unittest.main()
