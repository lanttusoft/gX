#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I349 slice 6 — dump hooks are cached in Pipeline_Env.
#ai: G02 — MSAA depth resolve owns a sized format, a post-resolve dump, and a
#   known far-clear fallback instead of retained depth.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
COMMON = ROOT / "src/renderer/gfx/common.h"
BLOOM = ROOT / "src/renderer/gfx/bloom.c"
TEXTURE_C = ROOT / "src/renderer/gfx/texture.c"
TEXTURE_H = ROOT / "src/renderer/gfx/texture.h"
LOAD = ROOT / "src/renderer/gfx/load.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
SHOWCASE = ROOT / "src/renderer/gfx/showcase.c"
RHI_TEX = ROOT / "src/rhi/rhi_tex.c"
RHI_FBO = ROOT / "src/rhi/rhi_fbo.c"
CHECK = ROOT / "scripts/msaa_depth_resolve_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class MsaaDepthResolveContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.common = COMMON.read_text()
        cls.bloom = BLOOM.read_text()
        cls.texture_c = TEXTURE_C.read_text()
        cls.texture_h = TEXTURE_H.read_text()
        cls.load = LOAD.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.showcase = SHOWCASE.read_text()
        cls.rhi_tex = RHI_TEX.read_text()
        cls.rhi_fbo = RHI_FBO.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_scene_depth_has_a_sized_format(self):
        self.assertIn("gX_I1 depth24", self.texture_h)
        self.assertIn("map->depth24 && !colorOnly", self.texture_c)
        self.assertIn("gX_RenderTexture_Load_Format", self.texture_c)
        self.assertIn('"gfx_depth24"', self.texture_c)
        self.assertIn("gfx->bloom.hdrScene.depth24 = 1;", self.load)

    def test_resolve_probes_the_actual_blit(self):
        for token in ("MSAA_DEPTH: resolved=", "GX_T_MSAA_DEPTH_FAIL",
                      "GX_T_MSAA_COLOR_FAIL", "MSAA_COLOR: color resolve failed",
                      "gX_RHI_GetError()", "gX_RHI_ClearDepth(1.0)",
                      "gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT)",
                      "gX_RHI_Tex_InternalFormat", "colorOk",
                      "gX_RHI_BindDrawFBO(prevDraw)",
                      "gX_RHI_BindReadFBO(prevRead)"):
            self.assertIn(token, self.draw)
        self.assertIn("gX_RHI_Tex_InternalFormat", self.rhi_tex)
        self.assertIn("gX_RHI_ClearDepth", self.rhi_fbo)
        self.assertIn("colorTex == 0 || depthTex == 0", self.load)
        self.assertIn("gX_RHI_FBO_Gen(1, &fbo) != 0 || fbo == 0", self.load)
        self.assertIn("gX_RHI_BindDrawFBO(prevDraw)", self.load)
        self.assertIn("gX_RHI_Tex_Delete(depthTex)", self.load)

    def test_depth_dump_is_immediately_after_resolve(self):
        start = self.pipeline.index("static gX_I0 Pass_Run_Resolve")
        end = self.pipeline.index("Pass_Run_RaymarchDepth", start)
        block = self.pipeline[start:end]
        self.assertIn("gX_RendererGFX_MSAA_Resolve(gfx);", block)
        self.assertIn("env->msaaDepthDump", block)
        self.assertIn("GX_T_MSAA_DEPTH_DUMP", self.pipeline)
        self.assertIn('"msaa_resolved_depth"', block)
        self.assertIn("&gfx->bloom.hdrScene.wrapper.rt, 1", block)

    def test_failed_color_clears_and_rejects_stale_scene(self):
        for token in ("gX_RHI_GetReadFBOResolved",
                      "GX_T_MSAA_COLOR_FAIL_FRAME",
                      "GX_T_MSAA_COLOR_CLEAR_FAIL",
                      "GX_T_MSAA_DEPTH_FAIL_FRAME",
                      "scene color cleared", "return colorOk",
                      "gX_RHI_ClearColor(0.0f, 0.0f, 0.0f, 1.0f)",
                      "gX_RHI_COLOR_WRITEMASK", "prevScissor",
                      "colorCleared", "cleared=%d", "drawBufferOk",
                      "gX_RHI_GetDrawFBOActual() == dstFbo",
                      "gX_RHI_GetReadFBOResolved()",
                      "gX_RHI_Color_Mask(1, 1, 1, 1)"):
            self.assertIn(token, self.draw)
        self.assertIn("gX_RHI_GetReadFBOResolved", self.rhi_fbo)
        self.assertIn("gX_RHI_GetDrawFBOActual", self.rhi_fbo)
        self.assertIn("sceneColorFresh", self.common)
        for token in ("sceneColorFresh = 1", "GX_T_MSAA_COLOR_DUMP",
                      "GX_T_MSAA_PRESENT_DUMP", '"msaa_resolved_color"',
                      '"msaa_present"', "gfx->ssr.drewThisFrame = 0;",
                      "gfx->ssr.skyLutFrame = 0;", "gX_RHI_ReadPixelsChecked(target->id",
                      "gX_RHI_GetDrawFBOActual() == outTgt->id"):
            self.assertIn(token, self.pipeline)
        self.assertGreaterEqual(
            self.pipeline.count("if (!gfx->common.sceneColorFresh) return;"),
            2)
        self.assertIn("!gfx->common.sceneColorFresh\n        || !gfx->ssr.sourceMapEnabled",
                      self.pipeline)
        for token in (
                "sceneColorFresh\n        && !gfx->viewportGrid.rendering && hook",
                "sceneColorFresh\n        && gfx->oracleGpu.previewMode",
                "sceneColorFresh\n        && gX_RendererGFX_Feature_PaletteActive",
                "sceneColorFresh\n        && !gfx->state.ENABLE_RAW_OUTPUT",
                "gfx_common_depth_admitted(&gfx->common)"):
            self.assertIn(token, self.pipeline)
        self.assertIn("gfx_common_depth_admitted", self.common)
        self.assertIn("common->sceneColorFresh && common->sceneDepthFresh",
                      self.common)
        self.assertGreaterEqual(
            self.pipeline.count("gfx_common_depth_admitted(&gfx->common)"), 12)
        for block in ("Pass_On_SsrBase", "Pass_On_Ssao", "Pass_On_Contact",
                      "Pass_On_SceneMask", "Pass_Run_Fog", "Pass_Run_SceneMask"):
            start = self.pipeline.index("static gX_I1 " + block
                if block.startswith("Pass_On_") else "static gX_I0 " + block)
            body = self.pipeline[start:start + 700]
            self.assertIn("gfx_common_depth_admitted(&gfx->common)", body,
                          block)
        contact = (ROOT / "src/renderer/gfx/contact.c").read_text()
        self.assertIn("if (!gfx_common_depth_admitted(&gfx->common)) return;",
                      contact)
        for token in ("SCENE_MASK_READY: frame=", "GX_T_SCENE_MASK_TRACE"):
            self.assertIn(token, self.pipeline)
        self.assertIn("s_debugView > 0 && gfx->common.sceneColorFresh",
                      self.showcase)
        for token in ("sceneColorFresh", "frame not presented"):
            self.assertIn(token, self.bloom)

    def test_gate_checks_formats_wedge_and_fallback(self):
        for token in ("MSAA_DEPTH: resolved=", "depth formats differ",
                      "resolved == 1", "in glBlitFramebuffer",
                      "depth.min() < 0.99", "np.all(depth == 1.0)",
                      "GX_T_MSAA_DEPTH_FAIL", "GX_T_MSAA_COLOR_FAIL",
                      "GX_T_MSAA_COLOR_FAIL_FRAME",
                      "GX_T_MSAA_DEPTH_FAIL_FRAME",
                      "GX_T_MSAA_PRESENT_DUMP", "GX_T_MSAA_COLOR_CLEAR_FAIL",
                      "check_color_failure", "check_cut_reference",
                      "check_color_failure_after_warm",
                      "check_stale_source_not_presented",
                      "check_color_failure_depth_consumers",
                      "check_depth_failure_after_warm", "read_color",
                      "SCENE_MASK_READY: frame=20 admitted=0 color=0 depth=1",
                      "SSAO consumed depth-only freshness",
                      "contact shadow consumed depth-only freshness",
                      "scene mask consumed depth-only freshness",
                      "SCENE_MASK_READY: frame=20 admitted=1 color=1 depth=1",
                      "check_depth_failure_depth_consumers",
                      "depth-only failure suppressed SSAO with fresh color",
                      "SCENE_COPY: frame=20",
                      "color=1", "MSAA_COLOR: color resolve failed",
                      "Present retained warm scene A",
                      "resolve did not recover after the one-shot failure",
                      "resolve did not recover to the reference frame 21",
                      "Present did not recover close to the reference frame 21",
                      "did not match the no-failure scene B",
                      "Present did not match the no-failure scene B",
                      "Renderer: llvmpipe"):
            self.assertIn(token, self.check)
        self.assertIn("msaa-depth-resolve-check", self.makefile)
        self.assertIn('script = "msaa_depth_resolve_check.py"', self.gates)


if __name__ == "__main__":
    unittest.main()
