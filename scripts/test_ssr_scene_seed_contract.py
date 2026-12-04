#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for G06 scene-copy seed admission.
import unittest

import ssr_scene_seed_check as check


ROOT = check.ROOT


class SsrSceneSeedTests(unittest.TestCase):
    def test_seed_token_is_published_by_scene_copy(self):
        common = (ROOT / "src/renderer/gfx/common.h").read_text()
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("sceneCopyFrame", common)
        self.assertIn("sceneCopyTarget", common)
        self.assertIn("#define gX_GFX_SCENE_COPY_SSR 2", common)
        self.assertIn("gfx->common.sceneCopyFrame = 0;", pipeline)
        self.assertIn("gfx->common.sceneCopyTarget = gX_GFX_SCENE_COPY_NONE;",
                      pipeline)
        self.assertIn("gfx->common.sceneCopyFrame = (gX_U32)maindata.frameCount;",
                      pipeline)
        self.assertIn("gX_GFX_SCENE_COPY_SSR : gX_GFX_SCENE_COPY_BLOOM", pipeline)
        self.assertIn('getenv("GX_T_SCENE_COPY_FAIL")', pipeline)
        self.assertIn('getenv("GX_T_SCENE_COPY_SEED")', pipeline)
        self.assertIn('getenv("GX_T_SCENE_COPY_TRACE")', pipeline)
        self.assertIn('getenv("GX_T_SCENE_COPY_DRAW_FAIL")', pipeline)
        self.assertIn('copyDrawOk', pipeline)
        self.assertIn('SCENE_COPY: frame=%llu route=%d seeded=%d fail=%d '
                      'draw=0', pipeline)

    def test_consumers_require_the_current_seed(self):
        features = (ROOT / "src/renderer/gfx/features.c").read_text()
        self.assertIn("gX_RendererGFX_Feature_SceneCopyCurrent", features)
        self.assertIn("gX_GFX_SCENE_COPY_SSR", features)
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("gX_RendererGFX_Feature_SsrHdrEligible(gfx)", pipeline)
        self.assertIn("gX_GFX_SCENE_COPY_BLOOM", pipeline)
        self.assertIn("Pass_Run_SsrComp", pipeline)
        self.assertIn("Pass_Run_SsrResolve", pipeline)
        self.assertIn("SCENE_COPY_SEED: frame=", pipeline)
        self.assertIn("SCENE_COPY: frame=", pipeline)

    def test_gate_parses_seed_and_failure(self):
        self.assertEqual(
            check.COPY_RE.findall(
                "SCENE_COPY: frame=100 route=4 seeded=0 fail=1 draw=-1")[-1],
            ("100", "4", "0", "1", "-1"))
        self.assertEqual(
            check.SEED_RE.findall(
                "SCENE_COPY_SEED: frame=100 ssr=1 scene=0")[-1],
            ("100", "1", "0"))
        self.assertEqual(check.MAX_MAGENTA_EXTRA, 8)


if __name__ == "__main__":
    unittest.main()
