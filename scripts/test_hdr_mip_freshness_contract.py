#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for G04 HDR mip ownership and consumer LODs.
import unittest

import hdr_mip_freshness_check as check


ROOT = check.ROOT


class HdrMipFreshnessTests(unittest.TestCase):
    def test_scene_target_allocates_real_mips(self):
        texture = (ROOT / "src/renderer/gfx/texture.c").read_text()
        self.assertIn("gX_RenderTexture_Load_Format_Levels", texture)
        self.assertIn("while (extent > 1)", texture)
        self.assertIn("gfx_depth24", texture)
        rhi = (ROOT / "src/rhi/rhi_tex.c").read_text()
        self.assertIn("gX_RHI_Tex_Create2D_ImmutableLevels", rhi)
        self.assertIn("glTexStorage2D(GL_TEXTURE_2D, levels", rhi)
        self.assertIn("GL_TEXTURE_MAX_LEVEL, levels - 1", rhi)
        wrapper = (ROOT / "src/wrappers/texture.c").read_text()
        self.assertIn("gX_RenderTexture_Load_Format_Levels", wrapper)
        self.assertIn("rt.texture.mipmaps = levels < 1 ? 1 : levels", wrapper)

    def test_ssr_mip_lifetime(self):
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("gfx->common.hdrMipsFrame = (gX_U32)maindata.frameCount;",
                      pipeline)
        self.assertIn("gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR_MIPMAP_LINEAR",
                      pipeline)
        self.assertIn("gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR", pipeline)
        self.assertIn("gfx->common.hdrMipsFrame = 0;", pipeline)
        self.assertIn('getenv("GX_T_HDR_MIP_RESTORE")', pipeline)
        self.assertIn('getenv("GX_T_HDR_MIP_TRACE")', pipeline)
        self.assertIn("phase=post_ssr", pipeline)
        common = (ROOT / "src/renderer/gfx/common.h").read_text()
        self.assertIn("hdrMipsFrame", common)

    def test_post_ssr_consumers_use_level_zero(self):
        for name, count in (
                ("gfx_bloom_extract.frag", 1),
                ("gfx_luminance.frag", 4),
                ("gfx_diffraction.frag", 3),
                ("gfx_fog_vol_gen.frag", 1),
                ("gfx_lensflare.frag", 1),
                ("gfx_bloom_composite.frag", 1),
                ("gfx_tonemap.frag", 1)):
            shader = (ROOT / "resources/shader" / name).read_text()
            self.assertGreaterEqual(shader.count("textureLod("), count, name)
            self.assertNotIn("texture(sceneTex", shader, name)
            self.assertNotIn("texture(sceneColor", shader, name)
        ssr = (ROOT / "resources/shader/gfx_ssr.frag").read_text()
        self.assertIn("textureLod(colorMap, uv, 0.0).a", ssr)

    def test_gate_parses_trace(self):
        inputs = ("HDR_MIPS: frame=100 phase=inputs ssr=1 tex=72 token=100 "
                  "min=0x2703 maxLevel=10")
        fields = check.TRACE_RE.findall(inputs)[-1]
        self.assertEqual(fields[0], "100")
        self.assertEqual(fields[1], "inputs")
        self.assertEqual(fields[6], "10")
        post = check.POST_RE.findall(
            "HDR_MIPS: frame=100 phase=post_ssr filter=linear token=0")[-1]
        self.assertEqual(post, ("100", "linear", "0"))


if __name__ == "__main__":
    unittest.main()
