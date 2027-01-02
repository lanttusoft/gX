#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — pin the shared point-shadow slot/array lifecycle and the
#    64-slot x 6-face layer arithmetic. Out-of-domain slots are skipped, not
#    clamped onto the last valid light.
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SLOT_CAPACITY = 64
FACES = 6


def slot_admitted(slot):
    return 0 <= slot < SLOT_CAPACITY


def layer(slot, face):
    return slot * FACES + face


def frame_current(stamp, frame):
    return stamp != 0 and stamp == frame


class GfxLightShadowSlotsContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.constants = (ROOT / "src/renderer/gfx/constants.h").read_text()
        cls.light_h = (ROOT / "src/renderer/gfx/light.h").read_text()
        cls.light = (ROOT / "src/renderer/gfx/light.c").read_text()
        cls.draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        cls.shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        cls.gfx = (ROOT / "src/renderer/gfx.c").read_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_capacity_constants(self):
        for token in (
                "#define gX_GFX_LIGHTS_HEAP_MAX   128",
                "#define gX_GFX_MAX_POINT_SHADOW_LIGHTS 64",
                "#define gX_GFX_POINT_SHADOW_ARRAY_SIZE 512"):
            self.assertIn(token, self.constants)
        self.assertEqual(SLOT_CAPACITY * FACES, 384)
        self.assertEqual(layer(63, 5), 383)
        self.assertEqual(layer(63, 5) + 1, 384)

    def test_slot_and_frame_admission(self):
        for token in (
                "static inline gX_I1 gX_RendererGFX_PointShadow_SlotAdmit(gX_U32 slot)",
                "return slot < (gX_U32)gX_GFX_MAX_POINT_SHADOW_LIGHTS;",
                "static inline gX_I1 gX_RendererGFX_Shadow_FrameCurrent(gX_U64 Stamp,",
                "return Stamp != 0 && Stamp == Frame;"):
            self.assertIn(token, self.light_h)
        self.assertTrue(slot_admitted(0))
        self.assertTrue(slot_admitted(63))
        self.assertFalse(slot_admitted(64))
        self.assertFalse(slot_admitted(127))
        self.assertTrue(frame_current(40, 40))
        self.assertFalse(frame_current(0, 0))
        self.assertFalse(frame_current(39, 40))

    def test_producer_and_consumer_use_admission(self):
        self.assertIn(
            "if (!gX_RendererGFX_PointShadow_SlotAdmit(lightIdx))", self.draw)
        # [ai: idea=GX-I366] consumer admission now lives in the shared publication helper.
        self.assertIn(
            "gX_RendererGFX_Shadow_FrameCurrent(\n            gfx->shadowState.pointFrame[slot], shadowFrame)",
            self.shader)
        self.assertIn(
            "gfx_shadow_publish_eval(gfx, li, shadowFrame, &publish);",
            self.shader)
        self.assertIn(
            "gfx_shadow_publish_eval(gfx, slot, shadowFrame, &publish);",
            self.shader)
        self.assertIn(
            "gfx->shadowState.pointFrame[lightIdx] = maindata.frameCount;",
            self.draw)
        self.assertIn("gfx_shadow_attach_layer(light->shadowDepth.id",
                      self.draw)
        self.assertIn("gX_RHI_FBO_AttachLayerChecked", self.draw)
        self.assertIn("lightIdx * 6u + (gX_U32)face", self.draw)

    def test_shared_storage_lifecycle(self):
        for token in (
                "gX_RendererGFX_PointShadow_InitPlaceholder",
                "gX_RendererGFX_PointShadow_InitArray",
                "gX_RendererGFX_PointShadow_CacheLimits",
                "gX_RendererGFX_PointShadow_AdmitLights",
                "gX_U32 layers = maxLights * 6u;",
                "gX_RHI_Tex_Storage3D(tex, gX_RHI_TEXTURE_2D_ARRAY, 1",
                "gX_RHI_FBO_AttachLayer(tex, gX_RHI_DEPTH_ATTACHMENT, 0, 0)",
                "gX_I1 complete = gX_RHI_FBO_IsComplete();",
                "POINT_SHADOW: candidate rejected reason=%s",
                "keeping=%s",
                "GX_T_POINT_SHADOW_MAX_LAYERS",
                "GX_T_POINT_SHADOW_STORAGE_FAIL_ONCE",
                "GX_T_POINT_SHADOW_FBO_FAIL_ONCE",
                "GX_T_POINT_SHADOW_PLACEHOLDER_FIRST",
                "gX_RendererGFX_PointShadow_SlotAdmit(slot)",
                "slot < gfx->common.pointShadowMaxLights",
                "gX_AttachPointShadowToArray",
                "light->shadowDepth.id = gfx->common.pointShadowArray;",
                "gX_DetachShadowResources"):
            self.assertIn(token, self.light)
        self.assertIn("gX_RendererGFX_PointShadow_CacheLimits", self.gfx)
        self.assertIn("slot < gfx->common.pointShadowMaxLights", self.shader)
        self.assertNotIn("gX_RHI_Tex_Delete(gfx->common.pointShadowArray);\n"
                         "        gfx->common.pointShadowArray = 0;", self.light)
        storage_at = self.light.index(
            "gX_RHI_Tex_Storage3D(tex, gX_RHI_TEXTURE_2D_ARRAY, 1")
        retire_at = self.light.index(
            "if (hadPlaceholder && gfx->common.pointShadowArray > 0)")
        self.assertLess(storage_at, retire_at)
        self.assertIn("if (light->castShadows && !light->sun)",
                      self.light)
        self.assertIn("if (!gfx->common.pointShadowInited || gfx->common.pointShadowPlaceholder)",
                      self.light)
        self.assertIn("#define gX_GFX_MAX_POINT_SHADOW_LIGHTS 64",
                      self.constants)
        self.assertIn("#define gX_GFX_POINT_SHADOW_ARRAY_SIZE 512",
                      self.constants)
        self.assertIn("maxArrayTextureLayers", (ROOT / "src/rhi/rhi_caps.h").read_text())
        self.assertIn("GL_MAX_ARRAY_TEXTURE_LAYERS", (ROOT / "src/rhi/rhi_caps.c").read_text())
        self.assertIn("gX_U32      pointShadowMaxLights;", (ROOT / "src/renderer/gfx/common.h").read_text())

    def test_guard_is_wired(self):
        self.assertIn("test_gfx_light_shadow_slots_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
