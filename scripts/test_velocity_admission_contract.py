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

    def test_normal_freshness_and_inspectors_require_current_write(self):
        ssr_h = (ROOT / "src/renderer/gfx/ssr.h").read_text()
        for token in ("gX_U64      normalMapFrame;",
                      "gX_RendererGFX_SSR_NormalCurrent",
                      "Ssr->normalMapFrame != 0 && Ssr->normalMapFrame == Frame"):
            self.assertIn(token, ssr_h)
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        for token in (
                "gfx->ssr.normalMapFrame = 0;",
                "gX_RendererGFX_SSR_NormalCurrent(&gfx->ssr,\n"
                "            maindata.frameCount)",
                "gX_RendererGFX_SSR_NormalCurrent(&gfx->ssr,\n"
                "            maindata.frameCount)) {\n"
                "        //opencode: SSR normal-buffer inspector",
                "gX_RendererGFX_Velocity_Current(&gfx->velocity,\n"
                "            maindata.frameCount)) {\n"
                "        srcTex = gfx->velocity.map.wrapper.rt.texture;",
                "gX_RendererGFX_SSR_NormalCurrent(&gfx->ssr, maindata.frameCount)"):
            self.assertIn(token, pipeline)
        self.assertNotIn(
            '(!strcmp((const char *)name, "normal")\n'
            '        && gfx->ssr.normalMap.wrapper.loadingState.loaded)',
            pipeline)
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        for token in ("gfx->ssr.normalMapFrame = 0;",
                      "if (accepted) gfx->ssr.normalMapFrame = maindata.frameCount;",
                      'getenv("GX_T_NORMAL_PASS_SKIP_FRAME")',
                      'getenv("GX_T_NORMAL_PASS_FAIL_FRAME")',
                      "SSR_NORMAL_PASS: frame=",
                      "SSR_NORMAL_BIND: frame=",
                      "gX_RendererGFX_SSR_NormalCurrent(&gfx->ssr,\n"
                      "            maindata.frameCount)) return;",
                      "if (!gX_RendererGFX_Render_Draw(&normalRender, gfx))",
                      "accepted = gX_RendererRaymarch_DrawSharedNormals(",
                      "gX_RHI_Validate_DrawRejects() != rejectsBefore"):
            self.assertIn(token, draw)
        model = (ROOT / "src/renderer/gfx/model.c").read_text()
        for token in ("GX_T_MODEL_ZERO_VAO_FRAME",
                      "gfx_model_zero_vao_forced(gfx, depthMode)",
                      "gX_I1 gX_RendererGFX_Model_Draw",
                      "if (!gX_Mesh_Draw(m.meshes[mi], *meshMat, m.transform))"):
            self.assertIn(token, model)
        raymarch = (ROOT / "src/renderer/raymarch.c").read_text()
        raymarch_h = (ROOT / "src/renderer/raymarch.h").read_text()
        for token in ("gX_I1 gX_RendererRaymarch_DrawSharedNormals",
                      "GX_T_RAYMARCH_NORMAL_REJECT_FRAME",
                      "accepted = gX_Drawing_DrawScreenQuad",
                      "return rm_draw_shared(rm,outputRT,3,(gX_Texture){0});"):
            self.assertIn(token, raymarch)
        self.assertIn("gX_I1 gX_RendererRaymarch_DrawSharedNormals",
                      raymarch_h)
        for path in ("src/renderer/gfx/update.c", "src/renderer/gfx/load.c",
                     "src/renderer/gfx/schema.c"):
            self.assertIn("normalMapFrame = 0;",
                          (ROOT / path).read_text())
        editor = (ROOT / "src/tools/gfx/gfx_editor.cpp").read_text()
        self.assertIn("gfx->ssr.normalMapFrame = 0;", editor)

    def test_aov_gate_queries_rejected_inspector_cases(self):
        gate = (ROOT / "scripts/aov_bundle_check.py").read_text()
        for token in ("def capture_probe", "normal_skip", "normal_fail",
                      "GX_T_NORMAL_PASS_SKIP_FRAME",
                      "GX_T_NORMAL_PASS_FAIL_FRAME",
                      "normal_zero_vao", "GX_T_MODEL_ZERO_VAO_FRAME",
                      "normal_raymarch", "GX_T_RAYMARCH_NORMAL_REJECT_FRAME",
                      "GX_GFX_RAYMARCH_DEPTH", "GX_RAYMARCH_DEPTH_TEST",
                      "SSR_NORMAL_BIND: frame=",
                      '"velocityStatic"', "rejected normal inspector",
                      "exposed a skipped retained frame",
                      "normal_view=current velocity_view=current"):
            self.assertIn(token, gate)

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
