#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-2 — pin the draw-acceptance return path and the display/FXAA rejects.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
RHI_H = ROOT / "src/rhi/rhi.h"
RHI_DRAW = ROOT / "src/rhi/gl_draw.c"
DRAWING_H = ROOT / "src/wrappers/drawing.h"
DRAWING_C = ROOT / "src/wrappers/drawing.c"
BLOOM = ROOT / "src/renderer/gfx/bloom.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
CHECK = ROOT / "scripts/gfx_draw_acceptance_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class DrawAcceptanceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rhi_h = RHI_H.read_text()
        cls.rhi_draw = RHI_DRAW.read_text()
        cls.drawing_h = DRAWING_H.read_text()
        cls.drawing_c = DRAWING_C.read_text()
        cls.bloom = BLOOM.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_rhi_draw_arrays_returns_acceptance(self):
        self.assertIn("gX_I1 gX_RHI_DrawArrays", self.rhi_h)
        self.assertIn("gX_I1 gX_RHI_DrawArrays", self.rhi_draw)
        self.assertIn("gX_I1 gX_RHI_DrawArraysInstanced", self.rhi_h)
        self.assertIn("gX_I1 gX_RHI_DrawElementsInstanced", self.rhi_h)
        self.assertIn(
            'if (!gX_RHI_Validate_PreDraw("DrawArrays")) return 0;',
            self.rhi_draw)
        self.assertIn(
            'if (!gX_RHI_Validate_PreDraw("DrawArraysInstanced")) return 0;',
            self.rhi_draw)
        self.assertIn(
            'if (!gX_RHI_Validate_PreDraw("DrawElementsInstanced")) return 0;',
            self.rhi_draw)
        self.assertIn("return 1;", self.rhi_draw)

    def test_screen_quad_returns_acceptance(self):
        self.assertIn("gX_I1 gX_Drawing_DrawScreenQuad", self.drawing_h)
        self.assertIn("gX_I1 gX_Drawing_DrawScreenQuad", self.drawing_c)
        for token in ("s_rejectNextScreenQuad",
                      "gX_Drawing_RejectNextScreenQuad",
                      "gX_RHI_VAO_Delete(vao)",
                      "gX_RHI_Buffer_Delete(vbo)",
                      "gX_I1 accepted = gX_RHI_DrawArrays",
                      "return accepted;"):
            self.assertIn(token, self.drawing_c)

    def test_tonemap_reject_does_not_publish(self):
        for token in ("GX_T_DISPLAY_DRAW_REJECT",
                      "gX_Drawing_RejectNextScreenQuad",
                      "gX_I1 accepted = 0",
                      "accepted = gX_Drawing_DrawScreenQuad",
                      "GX_T_DISPLAY_GL_FAIL",
                      "gX_RHI_GetDrawFBOActual",
                      "gX_RHI_DRAW_BUFFER0",
                      "DISPLAY_DRAW:",
                      "DISPLAY: tonemap draw rejected",
                      "return accepted;"):
            self.assertIn(token, self.bloom)

    def test_fxaa_reject_retains_source(self):
        for token in ("GX_T_FXAA_DRAW_REJECT",
                      "gX_I1 fxaaAccepted",
                      "fxaaAccepted = gX_Drawing_DrawScreenQuad",
                      "if (fxaaAccepted) {",
                      "DISPLAY: FXAA draw rejected"):
            self.assertIn(token, self.pipeline)
        self.assertIn("GX_T_PRESENT_DUMP", self.pipeline)

    def test_bloom_compose_rejects_retained_scratch(self):
        for token in ("GX_T_BLOOM_COMPOSE_FAIL_FRAME", "composeAccepted",
                      "composePublished", "bloomPassesOk",
                      "BLOOM_COMPOSE: frame=", "meterAccepted",
                      "meterRead"):
            self.assertIn(token, self.bloom)
        for token in ("bloom_compose_reject", "BLOOM_COMPOSE: frame=20 "
                      "accepted=0 passes=1", "retained HDR scratch"):
            self.assertIn(token, self.check)

    def test_present_reject_publishes_verified_clear(self):
        for token in ("Pass_PresentClear", "GX_T_PRESENT_BLIT_FAIL_FRAME",
                      "PRESENT: frame=", "presentRoute",
                      "route=%s", "gX_RHI_FBO_IsComplete()"):
            self.assertIn(token, self.pipeline)
        for token in ("present_reject", "warm/failed dump pair missing",
                      "failed present blit left the warm image",
                      "accepted=1 route=clear", "GX_T_PRESENT_CLEAR_FAIL",
                      "PRESENT_STATE: frame=20 displayFresh=0 outcome=3 "
                      "route=none",
                      "failed clear invalidates displayFresh"):
            self.assertIn(token, self.check)

    def test_present_copy_verifies_actual_bindings_and_scissor(self):
        for token in ("GX_T_PRESENT_CALLER_TARGET", "GX_T_PRESENT_TRACE",
                      "PRESENT_COPY: frame=", "scissor_inherited=",
                      "gX_RHI_GetReadFBOActual", "gX_RHI_GetDrawFBOActual",
                      "gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0)",
                      "gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0)",
                      "gX_RHI_READ_BUFFER", "gX_RHI_DRAW_BUFFER0",
                      "readSelector == gX_RHI_COLOR_ATTACHMENT0",
                      "drawSelector == gX_RHI_COLOR_ATTACHMENT0",
                      "selectorsOk", "copyScissorOff",
                      "bindOk && selectorsOk && complete && copyScissorOff",
                      "if (scissorWas) gX_RHI_Disable(gX_RHI_SCISSOR_TEST)",
                      "GX_T_PRESENT_INHERIT_SCISSOR_FRAME",
                      "PRESENT_SCISSOR: frame=",
                      "GX_T_PRESENT_SENTINEL_FRAME",
                      "gX_RHI_Debug_DesyncBindings",
                      "PRESENT_SENTINEL: frame="):
            self.assertIn(token, self.pipeline)
        fbo_c = (ROOT / "src/rhi/rhi_fbo.c").read_text()
        fbo_h = (ROOT / "src/rhi/rhi_fbo.h").read_text()
        for token in ("gX_RHI_GetReadFBOActual", "GL_READ_FRAMEBUFFER_BINDING",
                      "gX_RHI_Debug_DesyncBindings"):
            self.assertIn(token, fbo_c)
        for token in ("gX_RHI_GetReadFBOActual",
                      "gX_RHI_Debug_DesyncBindings"):
            self.assertIn(token, fbo_h)
        for token in ("capture_present_odd", "present_odd_baseline",
                      "present_odd_scissor", "present_odd_sentinel",
                      "present_odd_recover", "961x601",
                      "restricted scissor clipped",
                      "stale FBO tracker",
                      "odd present recovery"):
            self.assertIn(token, self.check)

    def test_rtview_cube_uses_distinct_sampler_units(self):
        constants = (ROOT / "src/renderer/gfx/constants.h").read_text()
        self.assertIn("gX_GFX_TEXUNIT_RTVIEW_CUBE", constants)
        self.assertNotIn(
            "gX_GFX_TEXUNIT_RTVIEW_CUBE    4", constants)
        for token in ("gX_GFX_TEXUNIT_RTVIEW_CUBE",
                      "gX_RHI_Tex_GetDefault()",
                      "RT_VIEW_BIND: name=%s cube=%d",
                      "colorUnit=%d cubeUnit=%d"):
            self.assertIn(token, self.pipeline)
        probe = (ROOT / "scripts/probe_check.py").read_text()
        for token in ("cube RT view did not bind distinct sampler units",
                      "RT_VIEW_BIND: name=probe0 cube=1 colorUnit=4 "
                      "cubeUnit=6", "rtview_cube"):
            self.assertIn(token, probe)

    def test_missing_scene_target_is_not_fresh(self):
        render = (ROOT / "src/renderer/gfx/gfx_render.c").read_text()
        for token in ("RENDER_SCENE: frame=", "skipped=1 target=0"):
            self.assertIn(token, render)
        for token in ("GX_T_SCENE_TARGET_FAIL_FRAME", "SCENE_TARGET: frame=",
                      "MSAA_RESOLVE: frame=", "target=0 accepted=0"):
            self.assertIn(token, self.pipeline)
        for token in ("scene_target_fail", "SCENE_TARGET: frame=20",
                      "MSAA_RESOLVE: frame=20 skipped=1 accepted=0",
                      "RENDER_SCENE: frame=20 skipped=1 target=0",
                      "presented a non-cleared surface"):
            self.assertIn(token, self.check)

    def test_readback_scopes_pack_state_and_fails_closed(self):
        state = (ROOT / "src/rhi/rhi_state.c").read_text()
        for token in ("gX_RHI_ReadPixelsChecked", "GX_T_READBACK_PACK_POISON",
                      "GL_PACK_ROW_LENGTH", "GL_PACK_SKIP_PIXELS",
                      "READBACK: fbo=", "gX_RHI_ReadPixelsDoneFlag",
                      "actualRead == (GLint)readFbo", "sourceReadBuffer"):
            self.assertIn(token, state)
        for token in ("readback_poison", "inherited pack state changed",
                      "readback_fail", "failed readback still wrote"):
            self.assertIn(token, self.check)

    def test_present_dump_requires_current_producer_record(self):
        for token in ("RT_DUMP: present frame=",
                      "present dump producer record missing",
                      "present dump record drifted",
                      "expected one current present dump"):
            self.assertIn(token, self.check)

    def test_ldr_fallback_sky_retained(self):
        for token in ("GX_T_LDR_TARGET_FAIL_FRAME", "ldrFailFrame",
                      "ldrAvailable", "seededFromLdr",
                      "!gfx->second.skipColorClear"):
            self.assertIn(token, self.pipeline)
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        for token in ("skyAccepted", "gfx->second.rt",
                      "gfx->second.skipColorClear = skyAccepted"):
            self.assertIn(token, draw)
        for token in ("check_sky_fallback", "GX_T_LDR_TARGET_FAIL_FRAME",
                      "LDR-failure sky region was erased",
                      "sky_{'image' if image_sky else 'procedural'}_m{msaa}"):
            self.assertIn(token, self.check)

    def test_gate_and_wiring(self):
        for token in ("GX_T_DISPLAY_DRAW_REJECT", "GX_T_FXAA_DRAW_REJECT",
                      "GX_T_PRESENT_DUMP", "rejected tonemap published",
                      "rejected FXAA promoted", "DISPLAY_PASS",
                      "DISPLAY_ROUTE", "hdr=1 ldr=1 producer=1"):
            self.assertIn(token, self.check)
        self.assertIn("DISPLAY_ROUTE: hdr=%d ldr=%d producer=%d", self.bloom)
        self.assertIn("gfx-draw-acceptance-check", self.makefile)
        self.assertIn("[gate.gfx-draw-acceptance]", self.gates)
        self.assertIn('script = "gfx_draw_acceptance_check.py"', self.gates)


if __name__ == "__main__":
    unittest.main()
