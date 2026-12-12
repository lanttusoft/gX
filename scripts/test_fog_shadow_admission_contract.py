#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for G25 fog shadow-copy admission and reset arms.
import unittest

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


if __name__ == "__main__":
    unittest.main()
