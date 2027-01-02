#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for L05 shadow production stamps and consumer wiring.
import tempfile
import unittest
from pathlib import Path

import shadow_admission_check as check
from water_ripple_check import compile_run


ROOT = check.ROOT


class ShadowAdmissionTests(unittest.TestCase):
    def test_frame_current_predicate(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-shadow-admit-", dir="/tmp/opencode") as temporary:
            source = (ROOT / "src/renderer/gfx/light.h").read_text()
            start = source.index(
                "static inline gX_I1 gX_RendererGFX_Shadow_FrameCurrent")
            end = source.index("\n}", start) + 2
            function = source[start:end]
            harness = r'''
#include <assert.h>
typedef int gX_I1; typedef unsigned long long gX_U64;
''' + function + r'''
int main(void) {
    assert(gX_RendererGFX_Shadow_FrameCurrent(0, 0) == 0);
    assert(gX_RendererGFX_Shadow_FrameCurrent(0, 5) == 0);
    assert(gX_RendererGFX_Shadow_FrameCurrent(5, 5) == 1);
    assert(gX_RendererGFX_Shadow_FrameCurrent(4, 5) == 0);
    assert(gX_RendererGFX_Shadow_FrameCurrent(5, 4) == 0);
    assert(gX_RendererGFX_Shadow_FrameCurrent(~0ULL, ~0ULL) == 1);
}
'''
            compile_run(Path(temporary), "frame_current", harness)

    def test_producer_stamps_only_after_writes(self):
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        stamp = "gfx->shadowState.pointFrame[lightIdx] = maindata.frameCount;"
        self.assertGreaterEqual(draw.count(stamp), 2)
        start = draw.index("gX_RendererGFX_PointShadow_Draw")
        layered = draw.index(stamp, start)
        self.assertGreater(layered, draw.index("if (accepted) {", start))
        legacy = draw.index(stamp, layered + len(stamp))
        self.assertGreater(legacy, draw.rindex("if (accepted) {", start, legacy))
        csm = draw.index("gfx->shadowState.sunCascades = admitted;")
        call = "if (!gX_RendererGFX_Render_Draw(&gfx->first, gfx))"
        self.assertGreater(
            csm,
            draw.rindex(call, draw.index("gX_RendererGFX_Draw_Shadow"), csm))
        self.assertIn("gfx->shadowState.sunCascades = 0;", draw)
        single = draw.index("gfx->shadowState.sunCascades = 1;")
        self.assertGreater(
            single,
            draw.index(call, draw.index(
                "GX_PROFILE_ZONE_BEGIN(\"gfx:shadow\")")))
        for token in ("GX_T_SHADOW_FAIL_SUN_LAYER",
                      "GX_T_SHADOW_FAIL_POINT_SLOT",
                      "GX_T_SHADOW_FAIL_POINT_FACE",
                      "gfx_shadow_fbo_complete",
                      "gX_RHI_Validate_DrawRejects",
                      "SUN_SHADOW_BUILD", "POINT_SHADOW_BUILD"):
            self.assertIn(token, draw)
        self.assertIn('gfx_shadow_skip_from("GX_T_SHADOW_SKIP_SUN")', draw)
        self.assertIn('gfx_shadow_skip_from("GX_T_SHADOW_SKIP_POINT")', draw)
        (ROOT / "src/renderer/gfx.c").read_text().index(
            "memset(&gfx->shadowState, 0, sizeof(gfx->shadowState));")

    def test_layer_rejection_controls(self):
        validate_c = (ROOT / "src/rhi/rhi_validate.c").read_text()
        validate_h = (ROOT / "src/rhi/rhi_validate.h").read_text()
        self.assertIn("gX_RHI_Validate_DrawRejects", validate_c)
        self.assertIn("gX_U32 gX_RHI_Validate_DrawRejects", validate_h)
        self.assertGreaterEqual(validate_c.count("g_drawRejects++;"), 2)
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in ("GX_T_SHADOW_FAIL_SUN_LAYER",
                      "GX_T_SHADOW_FAIL_POINT_SLOT",
                      "GX_T_SHADOW_FAIL_POINT_FACE",
                      "SUN_SHADOW_BUILD", "POINT_SHADOW_BUILD",
                      "surface=2", "source=2", "valid_far_max",
                      "point_pair_fixture", "slots=2", "GX_T_CSM_DEPTH_DUMP",
                      "csm-far", "sun_far_layer", "GX_T_MODEL_ZERO_VAO_FRAME",
                      "sun_zero_vao", "sun zero vao fallback",
                      "sun_zero_vao_recover"):
            self.assertIn(token, gate)

    def test_far_cascade_target_admission_and_propagation(self):
        render = (ROOT / "src/renderer/gfx/gfx_render.c").read_text()
        self.assertIn("gX_I1 gX_RendererGFX_Render_Draw", render)
        for token in ("render->depthMap",
                      "rt->depth.id != 0", "rt->texture.id != 0",
                      "rt->texture.width > 0", "return 0;", "return 1;",
                      "modelAccepted = gX_RendererGFX_Model_Draw(model, gfx",
                      "gX_RHI_Validate_DrawRejects() != validateRejects",
                      "if (!modelAccepted) accepted = 0;"):
            self.assertIn(token, render)
        model = (ROOT / "src/renderer/gfx/model.c").read_text()
        for token in ("gX_I1 gX_RendererGFX_Model_Draw",
                      "GX_T_MODEL_ZERO_VAO_FRAME",
                      "if (m.meshes[mi].vaoId == 0) {",
                      "if (!gX_Mesh_Draw(m.meshes[mi], *meshMat, m.transform))",
                      "return accepted;"):
            self.assertIn(token, model)
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertGreaterEqual(draw.count(
            "if (!gX_RendererGFX_Render_Draw(&gfx->first, gfx))"), 3)
        for token in ("GX_T_CSM_DEPTH_DUMP", "gfx_csm_depth_dump",
                      "CSM_DEPTH_DUMP: frame="):
            self.assertIn(token, draw)

    def test_consumers_require_current_production(self):
        shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        fog = (ROOT / "src/renderer/gfx/fog_volume.c").read_text()
        self.assertIn("gfx->shadowState.sunRequested", fog)
        self.assertIn("requested > sourceCascades", fog)
        terrain = (ROOT / "src/renderer/gfx/terrain.c").read_text()
        self.assertIn("gfx->shadowState.sunCascades", terrain)
        self.assertIn("gfx->shadowState.sunVP", terrain)
        self.assertIn("gfx_upload_world_shadows", shader)
        self.assertIn("gX_RendererGFX_Shader_UploadWorldShadows", shader)
        self.assertIn("const gX_I1 sunShadowCurrent = "
                      "gX_RendererGFX_Shadow_FrameCurrent(", shader)
        self.assertIn("(gfx->state.ENABLE_SHADOWS && sunShadowCurrent) ? 1 : 0",
                      shader)
        self.assertIn("l->cascadeCountLoc,\n        sunShadowCascades", shader)
        self.assertGreaterEqual(
            shader.count("gX_RendererGFX_Shadow_FrameCurrent("), 3)
        self.assertIn("gfx->shadowState.pointFrame[",
                      shader)
        self.assertIn("gX_RendererGFX_Shader_UploadWorldShadows",
                      (ROOT / "src/renderer/gfx/shader.h").read_text())
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("gX_RendererGFX_Shader_UploadWorldShadows(&gfx->shader, gfx);",
                      pipeline)
        shadow = pipeline.index("gX_RendererGFX_Draw_PointShadows(gfx);")
        upload = pipeline.index(
            "gX_RendererGFX_Shader_UploadWorldShadows(&gfx->shader, gfx);")
        trace = pipeline.index("gX_RendererGFX_Shadow_TraceAdmission(gfx);")
        self.assertLess(shadow, upload)
        self.assertLess(upload, trace)
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        self.assertIn('getenv("GX_T_CSM_STORAGE")', update)
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("hash = gfx_cube_hash_u32(hash, sunCurrent ? 1u : 0u);",
                      draw)

    def test_checked_shadow_transactions_and_raw_rejections(self):
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        for token in ("GX_T_SHADOW_BAD_SUN_ATTACH",
                      "GX_T_SHADOW_BAD_POINT_ATTACH",
                      "GX_T_SHADOW_BAD_LAYERED_ATTACH",
                      "GX_T_SHADOW_REJECT_SUN_RAW",
                      "GX_T_SHADOW_REJECT_POINT_RAW",
                      "GX_T_SHADOW_REJECT_LAYERED_RAW",
                      "gfx_shadow_hook_match",
                      "gfx_shadow_attach_layer",
                      "gfx_shadow_attach_layered",
                      "gfx_shadow_raw_rejects",
                      "gfx_shadow_submissions_changed",
                      "gX_RHI_FBO_AttachLayerChecked",
                      "gX_RHI_FBO_AttachLayeredDepthChecked"):
            self.assertIn(token, draw)
        legacy = draw[draw.index("for (int face = 0; face < 6; face++)"):]
        self.assertIn("gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT);", legacy)
        self.assertIn("gX_RHI_GetError() != gX_RHI_NO_ERROR", legacy)
        self.assertIn("gfx_shadow_submissions_changed(rejects, rawRejects)",
                      legacy)
        layered = draw[draw.index("if (layered) {", draw.index(
            "gX_RendererGFX_PointShadow_Draw")):]
        self.assertIn("gX_RendererGFX_Model_PointShadow_DrawInstancedMeshes",
                      layered)
        self.assertIn("gfx_shadow_submissions_changed(rejects, rawRejects)",
                      layered)
        shared = draw[draw.index("gX_RendererGFX_Draw_PointShadows"):]
        self.assertIn("layeredClearOk", shared)
        self.assertIn("gX_RHI_FBO_AttachLayeredDepthChecked", shared)
        gl = (ROOT / "src/rhi/gl_draw.c").read_text()
        self.assertIn("gX_I1 gX_Raw_Mesh_DrawInstanced", gl)
        instanced = gl[gl.index("gX_I1 gX_Raw_Mesh_DrawInstanced"):]
        self.assertIn("g_rawDrawRejects++;", instanced)
        self.assertIn("return 0;", instanced)
        self.assertIn("return 1;", instanced)
        fbo = (ROOT / "src/rhi/rhi_fbo.c").read_text()
        self.assertIn("gX_RHI_FBO_AttachLayerChecked", fbo)
        self.assertIn("gX_RHI_FBO_AttachLayeredDepthChecked", fbo)
        model = (ROOT / "src/renderer/gfx/model.c").read_text()
        self.assertIn("gX_I1 gX_RendererGFX_Model_PointShadow_DrawMeshes", model)
        self.assertIn("gX_I1 gX_RendererGFX_Model_PointShadow_DrawInstancedMeshes", model)
        wrapper = (ROOT / "src/wrappers/model.c").read_text()
        self.assertIn("gX_I1 gX_Mesh_Draw", wrapper)
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in ("GX_T_SHADOW_BAD_SUN_ATTACH",
                      "GX_T_SHADOW_BAD_POINT_ATTACH",
                      "GX_T_SHADOW_BAD_LAYERED_ATTACH",
                      "GX_T_SHADOW_REJECT_SUN_RAW",
                      "GX_T_SHADOW_REJECT_POINT_RAW",
                      "GX_T_SHADOW_REJECT_LAYERED_RAW",
                      "cutout_point_pair_fixture",
                      "layered_point_pair_fixture"):
            self.assertIn(token, gate)

    def test_point_shadow_capacity_and_retry_witnesses(self):
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in (
                "GX_T_POINT_SHADOW_MAX_LAYERS",
                "GX_T_POINT_SHADOW_PLACEHOLDER_FIRST",
                "GX_T_POINT_SHADOW_STORAGE_FAIL_ONCE",
                "GX_T_POINT_SHADOW_FBO_FAIL_ONCE",
                "POINT_SHADOW_LIMIT: max_layers=256 admitted_lights=42",
                "point shadow array created: 512x512 layers=252",
                "POINT_SHADOW_LIMIT: max_layers=6 admitted_lights=1",
                "point shadow array created: 512x512 layers=6 tex=",
                "POINT_SHADOW_LIMIT: max_layers=5 admitted_lights=0",
                "point shadow placeholder created: 8x8 layers=1",
                "candidate rejected reason=storage",
                "candidate rejected reason=fbo",
                "keeping=placeholder",
                "point cap5 fallback",
                "point retry"):
            self.assertIn(token, gate)

    #ai: GX-I366 slice 1 — per-mesh point-shadow caster contract.
    def test_point_shadow_per_mesh_casters(self):
        model = (ROOT / "src/renderer/gfx/model.c").read_text()
        header = (ROOT / "src/renderer/gfx/model.h").read_text()
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        for token in (
                "gfx_model_mesh_primitive_blend",
                "gX_RendererGFX_Model_PointShadow_NeedsPerMesh",
                "gfx->pointDepth.boneMatricesLoc",
                "gX_RendererGFX_Model_MeshSkinning(model,",
                "gX_Raw_Mesh_Draw(model->model.meshes[mi])"):
            self.assertIn(token, model)
        self.assertIn("gX_RendererGFX_Model_PointShadow_NeedsPerMesh", header)
        self.assertIn("gX_RendererGFX_Model_PointShadow_NeedsPerMesh(mp)",
                      draw)
        self.assertEqual(model.count(
            "if (gfx_model_mesh_primitive_blend(model, mi, NULL)) continue;"),
            2)
        self.assertNotIn(
            "gX_RendererGFX_Model_PointShadow_NeedsCutout(mp)", draw)

    def test_fixtures_keep_shadow_state_isolated(self):
        sun = check.fixture(False, True, 1)
        self.assertTrue(sun["state"]["ENABLE_SHADOWS"])
        self.assertFalse(sun["state"]["ENABLE_POINT_SHADOWS"])
        self.assertEqual(sun["csm"]["cascadeCount"], 1)
        point = check.fixture(True, True)
        self.assertFalse(point["state"]["ENABLE_SHADOWS"])
        self.assertTrue(point["state"]["ENABLE_POINT_SHADOWS"])
        self.assertTrue(point["lights"][0]["castShadows"])
        cutout = check.cutout_point_pair_fixture()
        self.assertTrue(cutout["models"][1]["params"]["enableAlphaTest"])
        layered = check.layered_point_pair_fixture()
        self.assertTrue(layered["state"]["ENABLE_LAYERED_SHADOWS"])
        self.assertEqual(len(layered["lights"]), 2)


if __name__ == "__main__":
    unittest.main()
