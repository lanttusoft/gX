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
        self.assertIn('getenv("GX_T_SCENE_COPY_BATCH_REJECT")', pipeline)
        self.assertIn('getenv("GX_T_SCENE_COPY_BATCH_REJECT_FRAME")', pipeline)
        self.assertIn('gX_Batch_LastFlushAccepted()', pipeline)
        self.assertIn('gX_RHI_Validate_PendingErrors()', pipeline)
        self.assertIn('SCENE_COPY_SEED_CHECK: frame=%llu target=ssr ok=%d',
                      pipeline)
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
        gate = (ROOT / "scripts/ssr_scene_seed_check.py").read_text()
        self.assertIn("SEED_CHECK_RE", gate)
        self.assertIn("seed check failed", gate)
        for token in ("GX_T_SCENE_COPY_BATCH_REJECT",
                      "GX_T_SCENE_COPY_BATCH_REJECT_FRAME",
                      "hdr_batch_reject_frame", "frame=49", "frame=50",
                      "frame=51", "parse_copy_records",
                      "parse_seed_records"):
            self.assertIn(token, gate)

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

    def test_strict_seed_parser_rejects_malformed_and_duplicates(self):
        good_copy = ("SCENE_COPY: frame=100 route=2 seeded=0 fail=0 draw=0")
        self.assertEqual(
            check.parse_copy_records(good_copy)[100][1:], ("2", "0", "0", "0"))
        for bad in (
                "SCENE_COPY: frame=100 route=2 seeded=0 fail=0",
                "SCENE_COPY: frame=100 route=2 seeded=0 fail=0 draw=0 junk",
                good_copy + "\n" + good_copy):
            with self.subTest(copy=bad):
                with self.assertRaises(RuntimeError):
                    check.parse_copy_records(bad)
        with self.assertRaisesRegex(RuntimeError, "malformed"):
            check.require_copy("missing draw", good_copy.replace(
                " draw=0", ""), route=2, seeded=0, fail=0, draw=0)
        good_seed = ("SCENE_COPY_SEED: frame=100 ssr=1 scene=0\n"
                     "SCENE_COPY_SEED_CHECK: frame=100 target=ssr ok=1 "
                     "r=1.000 g=0.000 b=1.000 a=1.000 restored=1")
        seeds, checks = check.parse_seed_records(good_seed)
        self.assertEqual(seeds[100][1:], ("1", "0"))
        self.assertIn((100, "ssr"), checks)
        for bad in (
                "SCENE_COPY_SEED: frame=100 ssr=1 scene=0 junk",
                good_seed + "\nSCENE_COPY_SEED: frame=100 ssr=1 scene=0",
                good_seed + "\nSCENE_COPY_SEED_CHECK: frame=100 "
                "target=ssr ok=1 r=1.000 g=0.000 b=1.000 a=1.000 "
                "restored=1",
                "SCENE_COPY_SEED_CHECK: frame=100 target=ssr ok=1 "
                "r=1.000 g=0.000 b=1.000 a=1.000 restored=1 junk"):
            with self.subTest(seed=bad):
                with self.assertRaises(RuntimeError):
                    check.parse_seed_records(bad)
        with self.assertRaisesRegex(RuntimeError, "seed check"):
            check.require_seed(
                "bad seed", "SCENE_COPY_SEED: frame=100 ssr=1 scene=0\n"
                "SCENE_COPY_SEED_CHECK: frame=100 target=ssr ok=0 "
                "r=0.000 g=0.000 b=0.000 a=1.000 restored=1", 1, 0)


if __name__ == "__main__":
    unittest.main()
