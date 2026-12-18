#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for G07 velocity current-write admission and hooks.
import unittest

import velocity_admission_check as check


ROOT = check.ROOT


class VelocityAdmissionTests(unittest.TestCase):
    def test_producer_stamp_and_failure_paths(self):
        header = (ROOT / "src/renderer/gfx/velocity.h").read_text()
        source = (ROOT / "src/renderer/gfx/velocity.c").read_text()
        self.assertIn("gX_U64     writtenFrame;", header)
        self.assertIn("Velocity->writtenFrame != 0", header)
        self.assertIn("Velocity->writtenFrame == Frame", header)
        self.assertIn("gfx->velocity.writtenFrame = 0;", source)
        self.assertIn("gfx->velocity.writtenFrame = maindata.frameCount;", source)
        self.assertIn('getenv("GX_T_VELOCITY_SKIP_FROM")', source)
        self.assertIn("velocity_invalidate_continuity", source)
        self.assertIn("gfx->velocity.hasPrevVP = false;", source)
        self.assertIn("model->prevModelValid = false;", source)
        self.assertIn('getenv("GX_T_VELOCITY_ZERO_VAO_FRAME")', source)
        self.assertIn('getenv("GX_T_VELOCITY_REJECT_RAW_FRAME")', source)
        self.assertIn("gX_Raw_Mesh_Draw(zeroMesh)", source)
        self.assertIn("gX_RHI_Validate_DrawRejects() != validateRejectsBefore",
                      source)
        self.assertGreaterEqual(source.count("velocity_invalidate_continuity(gfx)"), 4)
        self.assertLess(
            source.index("gfx->velocity.writtenFrame = 0;"),
            source.index("gfx->velocity.writtenFrame = maindata.frameCount;"))
        terrain = (ROOT / "src/renderer/gfx/terrain.c").read_text()
        particle = (ROOT / "src/renderer/gfx/particle.c").read_text()
        self.assertIn("gX_I1 gX_RendererGFX_Terrain_VelocityQuad", terrain)
        self.assertIn("gX_I1 gX_RendererGFX_Particle_DrawVelocity", particle)
        self.assertIn("accepted = gX_Drawing_DrawScreenQuad", terrain)
        self.assertIn("gX_I1 accepted = gX_RHI_DrawArrays", particle)
        check = (ROOT / "scripts/velocity_admission_check.py").read_text()
        for token in ("zero_vao", "raw_reject", "zero_vao_recover",
                      "VELOCITY_DRAW: frame=",
                      "recovery reused stale transform continuity",
                      "zero-VAO rejection did not invalidate velocity"):
            self.assertIn(token, check)

    def test_consumers_require_current_stamp(self):
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("gX_RendererGFX_Velocity_Current(\n"
                      "                &gfx->velocity, maindata.frameCount)",
                      draw)
        self.assertGreaterEqual(
            draw.count("gX_RendererGFX_Velocity_Current(&gfx->velocity,\n"
                       "                    maindata.frameCount)"), 2)
        taa = (ROOT / "src/renderer/gfx/taa.c").read_text()
        self.assertIn("gX_RendererGFX_Velocity_Current(\n"
                      "            &gfx->velocity, maindata.frameCount)", taa)
        motion = (ROOT / "src/renderer/gfx/motionblur.c").read_text()
        self.assertIn("gX_RendererGFX_Velocity_Current(\n"
                      "                &gfx->velocity, maindata.frameCount)", motion)
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("gX_RendererGFX_Velocity_Current(&gfx->velocity,\n"
                      "            maindata.frameCount)", pipeline)
        self.assertIn('getenv("GX_T_VELOCITY_ADMIT_TRACE")', draw)
        self.assertIn('getenv("GX_T_VELOCITY_ADMIT_TRACE")', taa)

    def test_transition_hooks_and_resets(self):
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        self.assertIn('getenv("GX_T_TAA_OFF_FROM")', update)
        self.assertIn("gfx->velocity.writtenFrame = 0;", update)
        load = (ROOT / "src/renderer/gfx/load.c").read_text()
        self.assertIn("gfx->velocity.writtenFrame = 0;", load)

    def test_fixtures_disable_other_vector_consumers(self):
        cold = check.fixture(False)
        self.assertFalse(cold["state"]["ENABLE_TAA"])
        self.assertFalse(cold["state"]["ENABLE_SSAO"])
        self.assertFalse(cold["ssao"]["useSSGI"])
        self.assertFalse(cold["ssao"]["useGTAO"])
        warm = check.fixture(True)
        self.assertTrue(warm["state"]["ENABLE_TAA"])
        self.assertFalse(warm["ssao"]["useSSGI"])


if __name__ == "__main__":
    unittest.main()
