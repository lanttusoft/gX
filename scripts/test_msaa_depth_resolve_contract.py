#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G02 — MSAA depth resolve owns a sized format, a post-resolve dump, and a
#   known far-clear fallback instead of retained depth.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
TEXTURE_C = ROOT / "src/renderer/gfx/texture.c"
TEXTURE_H = ROOT / "src/renderer/gfx/texture.h"
LOAD = ROOT / "src/renderer/gfx/load.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
RHI_TEX = ROOT / "src/rhi/rhi_tex.c"
RHI_FBO = ROOT / "src/rhi/rhi_fbo.c"
CHECK = ROOT / "scripts/msaa_depth_resolve_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class MsaaDepthResolveContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.texture_c = TEXTURE_C.read_text()
        cls.texture_h = TEXTURE_H.read_text()
        cls.load = LOAD.read_text()
        cls.pipeline = PIPELINE.read_text()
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
        self.assertIn("GX_T_MSAA_DEPTH_DUMP", block)
        self.assertIn('"msaa_resolved_depth"', block)
        self.assertIn("&gfx->bloom.hdrScene.wrapper.rt, 1", block)

    def test_gate_checks_formats_wedge_and_fallback(self):
        for token in ("MSAA_DEPTH: resolved=", "depth formats differ",
                      "resolved == 1", "in glBlitFramebuffer",
                      "depth.min() < 0.99", "np.all(depth == 1.0)",
                      "GX_T_MSAA_DEPTH_FAIL", "GX_T_MSAA_COLOR_FAIL",
            "color=1", "MSAA_COLOR: color resolve failed",
            "Renderer: llvmpipe"):
            self.assertIn(token, self.check)
        self.assertIn("msaa-depth-resolve-check", self.makefile)
        self.assertIn("check_color_failure", self.check)
        self.assertIn('script = "msaa_depth_resolve_check.py"', self.gates)


if __name__ == "__main__":
    unittest.main()
