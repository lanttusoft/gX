#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for L05 shadow production stamps and consumer wiring.
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import numpy as np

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

    #[ai: idea=GX-I366] live range/far strip, strict route/trace and cookie controls.
    def test_range_far_strip_source_and_trace_controls(self):
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in (
                "RANGE_MODELS = (\"pbr\", \"phong\")",
                "RANGE_ARMS = {",
                "\"cast_off\":",
                "\"skipped\":",
                "\"dark\":",
                "GX_T_SHADOW_SKIP_POINT",
                "RANGE_SHADOWED = {",
                "RANGE_TRACE_CPU",
                "RANGE_TRACE_COMPUTE",
                "compute dispatch",
                "cpu dispatch",
                "RANGE_TRACE_GL",
                "def route_env(route, extra=None):",
                "def range_capture_arm(run, model, arm, route):",
                "arm_env = route_env(route,",
                "def cookie_env(route, extra=None):",
                "return route_env(route,",
                "GX_GL_LEVEL",
                "GX_GL43_CONTEXT",
                "GX_GL30_CONTEXT",
                "GX_GL31_CONTEXT",
                "GX_GL32_CONTEXT",
                "dispatch tuple",
                "nonintegral SHADOW_SSBO flags",
                "malformed numeric",
                "COOKIE_DARK_ROI",
                "COOKIE_WHITE_ROI",
                "cookie_response_metrics",
                "cookie_transition_marker",
                "delayed cookie clearing",
                "missing frame-{COOKIE_OFF_FROM} cookie state",
                "missing frame-{COOKIE_OFF_FROM} SSBO state",
                "GX_NO_AE",
                "GX_T_SHADOW_UNIFORM_TRACE",
                "GX_T_CLUSTER_TRACE",
                "GX_NO_CLUSTER",
                "GX_NO_COMPUTE",
                "GX_LAYERED_SHADOWS",
                "--expect-route",
                "SHADOW_RANGE_FAR: PASS",
                "SHADOW_COOKIE: PASS",
                "CLUSTERS: Init ran",
                "GL: detected version",
                "compute cull kernel loaded",
                "SHADOW_SSBO",
                "range_project",
                "range_patches",
                "range_traces",
                "range_route",
                "range_parse_traces",
                "stamps_point",
                "blocked",
                "free",
                "cookie_checks",
                "GX_T_COOKIES_FROM",
                "GX_T_COOKIE_STAGING_FAIL",
                "COOKIE_ATLAS: staging allocation failed; publication aborted",
                "GL_DEBUG"):
            self.assertIn(token, gate)
        shader_c = (ROOT / "src/renderer/gfx/shader.c").read_text()
        self.assertIn(
            "SHADOW_SSBO: frame=%llu stage=%s flags=%.9g", shader_c)
        for name, value in (
                ("unlimited", (13.5, 0.0, 0)),
                ("range", (13.5, 5.2, 0)),
                ("far", (7.8, 0.0, 0)),
                ("both", (7.8, 5.2, 0)),
                ("cast_off", (0.0, 0.0, 0)),
                ("skipped", (0.0, 0.0, 0)),
                ("dark", (0.0, 0.0, 1))):
            self.assertEqual(check.range_expected(name), value)

        def uniform_line(frame=check.FRAME, stage="post-shadow",
                         stamps_point=1, point_far=7.8, point_range=5.2,
                         cookie=0, rect=(0.0, 0.0, 0.0, 0.0)):
            rect_text = ",".join(f"{value:.4f}" for value in rect)
            return (
                f"SHADOW_UNIFORMS: frame={frame} stage={stage} program=1 "
                f"stamps_sun=0 stamps_cascades=0 stamps_point={stamps_point} "
                f"enable=0 cascades=0 near=0.100 far=1000.000 "
                f"split0=10.000 split1=30.000 split2=60.000 "
                f"pointFar0={point_far:.3f} pointRange0={point_range:.3f} "
                f"cookie0={cookie} cookieRect0={rect_text} "
                f"vp0m0=0.00000 vp1m0=0.00000\n")

        def ssbo_line(stage="post-shadow", flags=2, rng=5.2, far=7.8,
                      rect=(0.0, 0.0, 0.0, 0.0)):
            rect_text = ",".join(f"{value:.4f}" for value in rect)
            return (
                f"SHADOW_SSBO: frame={check.FRAME} stage={stage} "
                f"flags={flags:.9g} range={rng:.3f} far={far:.3f} "
                f"rect={rect_text}\n")

        uniform = (
            uniform_line(stage="setvalues", stamps_point=0, point_far=0.0,
                         point_range=0.0)
            + uniform_line()
            + uniform_line(stage="setvalues"))
        check.range_traces(uniform, "uniform", "both", "uniform")
        compute_uniform = (
            uniform_line(stage="setvalues", stamps_point=0, point_far=0.0,
                         point_range=0.0)
            + uniform_line(point_far=0.0, point_range=0.0)
            + uniform_line(stage="setvalues", point_far=0.0, point_range=0.0))
        compute = (
            compute_uniform
            + ssbo_line(stage="setvalues", rng=0.0, far=0.0)
            + ssbo_line()
            + ssbo_line(stage="setvalues"))
        check.range_traces(compute, "compute", "both", "compute")
        dark_uniform = (
            uniform_line(stage="setvalues", stamps_point=0, point_far=0.0,
                         point_range=0.0, cookie=1,
                         rect=(0.0, 0.0, 0.125, 0.125))
            + uniform_line(stamps_point=0, point_far=0.0, point_range=0.0,
                           cookie=1, rect=(0.0, 0.0, 0.125, 0.125)))
        dark_compute = (
            dark_uniform
            + ssbo_line(stage="setvalues", flags=4, rng=0.0, far=0.0,
                        rect=(0.0, 0.0, 0.125, 0.125))
            + ssbo_line(flags=4, rng=0.0, far=0.0,
                        rect=(0.0, 0.0, 0.125, 0.125)))
        check.range_traces(dark_compute, "compute-dark", "dark", "compute")
        cases = (
                ("far mismatch", uniform.replace("7.800", "13.500"),
                 "uniform", "both", "uniform",
                 "uniform point shadow tuple"),
                ("range mismatch", uniform.replace("5.200", "0.000"),
                 "uniform", "both", "uniform",
                 "uniform point shadow tuple"),
                ("missing post-shadow uniform",
                 uniform.replace("post-shadow", "setvalues"),
                 "uniform", "both", "uniform", "post-shadow uniform"),
                ("missing post-shadow ssbo",
                 compute_uniform
                 + ssbo_line(stage="setvalues", rng=0.0, far=0.0),
                 "compute", "both", "compute", "post-shadow SSBO"),
                ("missing ssbo", compute_uniform, "compute", "both",
                 "compute", "missing SHADOW_SSBO"),
                ("uniform ssbo leak",
                 uniform + ssbo_line(), "uniform", "both", "uniform",
                 "uniform route emitted SHADOW_SSBO"),
                ("ssbo far mismatch", compute.replace("far=7.800",
                                                      "far=0.000"),
                 "compute", "both", "compute", "SSBO point shadow tuple"),
                ("ssbo exact flags", compute.replace("flags=2 ", "flags=6 ", 1),
                 "compute", "both", "compute", "SSBO flags/rect mismatch"),
                ("ssbo cookie bit", dark_compute.replace("flags=4 ", "flags=0 ", 1),
                 "compute-dark", "dark", "compute",
                 "SSBO flags/rect mismatch"),
                ("ssbo cookie rect", dark_compute.replace(
                    "0.1250,0.1250", "0.0000,0.0000"),
                 "compute-dark", "dark", "compute",
                 "SSBO flags/rect mismatch"),
                ("pre-shadow not cleared",
                 uniform.replace(
                     uniform_line(stage="setvalues", stamps_point=0,
                                  point_far=0.0, point_range=0.0, cookie=0),
                     uniform_line(stage="setvalues", stamps_point=0,
                                  point_far=7.8, point_range=5.2, cookie=0)),
                 "uniform", "both", "uniform",
                 "pre-shadow range/far not cleared"),
                ("malformed trailing record",
                 uniform + "SHADOW_UNIFORMS: frame=40 truncated\n",
                 "uniform", "both", "uniform", "malformed SHADOW_UNIFORMS"),
                ("nonfinite trace",
                 uniform.replace("pointRange0=5.200", "pointRange0=nan"),
                 "uniform", "both", "uniform", "nonfinite pointRange0"),
                ("stale frame only",
                 uniform.replace("frame=40", "frame=39"),
                 "uniform", "both", "uniform", "frame-40 uniform"),
                ("duplicate post-shadow",
                 uniform + uniform_line(),
                 "uniform", "both", "uniform", "one post-shadow uniform"),
                ("malformed numeric uniform",
                 uniform.replace("pointRange0=5.200", "pointRange0=bad"),
                 "uniform", "both", "uniform",
                 "malformed numeric pointRange0"),
                ("extra cookie rect component",
                 uniform.replace(
                     "cookieRect0=0.0000,0.0000,0.0000,0.0000",
                     "cookieRect0=0.0000,0.0000,0.0000,0.0000,0.0000"),
                 "uniform", "both", "uniform",
                 "malformed numeric cookieRect0"),
                ("malformed numeric SSBO",
                 compute.replace("range=5.200", "range=bad", 1),
                 "compute", "both", "compute",
                 "malformed numeric SSBO range"),
                ("extra SSBO rect component",
                 compute.replace(
                     "rect=0.0000,0.0000,0.0000,0.0000",
                     "rect=0.0000,0.0000,0.0000,0.0000,0.0000", 1),
                 "compute", "both", "compute",
                 "malformed numeric SSBO rect"),
                ("fractional SSBO flags",
                 compute.replace("flags=2 ", "flags=1.75 ", 1),
                 "compute", "both", "compute",
                 "nonintegral SHADOW_SSBO flags"),
                ("float32-adjacent SSBO flags",
                 compute.replace("flags=2 ", "flags=1.99999988 ", 1),
                 "compute", "both", "compute",
                 "nonintegral SHADOW_SSBO flags"),
        )
        for label, log, tag, arm, route, pattern in cases:
            with self.subTest(case=label):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    check.range_traces(log, tag, arm, route)

        gl_uniform = (
            "<t> [ INFO ] GL: detected version 3.3 (GLSL 3.30) — "
            "level 330, user=330, tess=0 compute=0 ssbo=0 bindless=0 "
            "geom=1 msaaTex=1 instancing=1\n")
        gl_compute = (
            "<t> [ INFO ] GL: detected version 4.3 (GLSL 4.30) — "
            "level 430, user=430, tess=0 compute=1 ssbo=1 bindless=0 "
            "geom=1 msaaTex=1 instancing=1\n")
        uniform_route_log = (
            gl_uniform
            + "CLUSTERS: Init ran (GX_COMPUTE=0)\n"
            + "CLUSTERS: build frame=40 tiles=64x48 span=1\n"
            + "CLUSTERS: cpu dispatch frame=40 tiles=64x48 span=1\n")
        self.assertEqual(
            check.range_route(uniform_route_log, "u", "uniform"), "uniform")
        compute_route_log = (
            gl_compute
            + "CLUSTERS: Init ran (GX_COMPUTE=1)\n"
            + "CLUSTERS: compute cull kernel loaded (id=37)\n"
            + "CLUSTERS: build frame=40 tiles=64x48 span=1\n"
            + "CLUSTERS: compute dispatch frame=40 tiles=64x48 span=1\n")
        self.assertEqual(
            check.range_route(compute_route_log, "c", "compute"), "compute")
        route_cases = (
                (uniform_route_log, "compute", "init route"),
                (uniform_route_log + compute_route_log, "uniform",
                 "duplicate CLUSTERS init"),
                (uniform_route_log.replace("compute=0 ssbo=0",
                                           "compute=1 ssbo=1"),
                 "uniform", "conflicting GL capability records"),
                (uniform_route_log + gl_compute,
                 "uniform", "conflicting GL capability records"),
                (compute_route_log.replace(
                    "CLUSTERS: compute cull kernel loaded (id=37)\n", ""),
                 "compute", "compute route kernel load mismatch"),
                (uniform_route_log.replace("tiles=64x48 span=1",
                                           "tiles=64x48 span=0"),
                 "uniform", "invalid CLUSTERS build values"),
                (uniform_route_log.replace(
                    "CLUSTERS: build frame=40 tiles=64x48 span=1",
                    "CLUSTERS: build frame=40 tiles=64x48 span=2"),
                 "uniform", "missing frame-40 cluster build"),
                (uniform_route_log.replace(
                    "CLUSTERS: build frame=40 tiles=64x48 span=1",
                    "CLUSTERS: build frame=40 bad"),
                 "uniform", "malformed CLUSTERS build"),
                (uniform_route_log + "CLUSTERS: build frame=40 "
                 "tiles=32x24 span=1\n", "uniform",
                 "duplicate/conflicting CLUSTERS build record"),
                (uniform_route_log.replace(
                    "CLUSTERS: Init ran (GX_COMPUTE=0)",
                    "CLUSTERS: Init ran (GX_COMPUTE=0) extra"),
                 "uniform", "malformed CLUSTERS init marker"),
                (uniform_route_log.replace(
                    "CLUSTERS: cpu dispatch frame=40 tiles=64x48 span=1\n",
                    ""), "uniform", "missing frame-40 CPU dispatch"),
                (uniform_route_log
                 + "CLUSTERS: compute dispatch frame=40 tiles=64x48 span=1\n",
                 "uniform", "uniform route loaded/dispatched compute kernel"),
                (compute_route_log.replace(
                    "CLUSTERS: compute dispatch frame=40 tiles=64x48 span=1",
                    "CLUSTERS: compute dispatch frame=40 bad"),
                 "compute", "malformed dispatch trace"),
                (compute_route_log
                 + "CLUSTERS: cpu dispatch frame=40 tiles=64x48 span=1\n",
                 "compute", "compute route emitted CPU dispatch fallback"),
                (compute_route_log + compute_route_log,
                 "compute", "duplicate CLUSTERS init"),
                (uniform_route_log.replace(
                    "CLUSTERS: cpu dispatch frame=40 tiles=64x48 span=1",
                    "CLUSTERS: cpu dispatch frame=40 tiles=32x24 span=2"),
                 "uniform", "dispatch tuple"),
                (compute_route_log.replace(
                    "CLUSTERS: compute dispatch frame=40 tiles=64x48 span=1",
                    "CLUSTERS: compute dispatch frame=40 tiles=32x24 span=2"),
                 "compute", "dispatch tuple"),
        )
        for log, expected, pattern in route_cases:
            with self.subTest(route_case=pattern):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    check.range_route(log, "r", expected)

    #[ai: idea=GX-I366] positive free-receiver and cookie source contracts.
    def test_range_positive_control_and_cookie_source_contract(self):
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in (
                '"blocked"', '"free"',
                'for key, sign in (("blocked", 1.0), ("free", -1.0))',
                "if key == \"blocked\" and index in RANGE_SHADOWED[arm]:",
                "COOKIE_RECT", "COOKIE_ZERO", "COOKIE_DARK_MIN",
                "COOKIE_WHITE_TOL", "COOKIE_DARK_ROI", "COOKIE_WHITE_ROI",
                "cookie_response_metrics", "cookie_transition_marker",
                "cookie_halves.png", "type\": 2",
                "cookie_transition", "cookie_unready",
                "GX_T_COOKIES_FROM", "COOKIE_OFF_FROM = 20",
                "cookie_trace_rows", "pre-transition uniform cookie state",
                "pre-transition SSBO cookie state",
                "delayed cookie clearing", "GX_NO_AE"):
            self.assertIn(token, gate)
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        for token in ("GX_T_COOKIES_FROM", "cookiesFromSet",
                      "COOKIE_TEST_OFF: frame=%llu",
                      "Gfx->state.ENABLE_COOKIES = 0;"):
            self.assertIn(token, update)
        self.assertIn("range_checks(run, expect_route)", gate)
        self.assertIn("cookie_checks(run, expect_route)", gate)

    #[ai: idea=GX-I366] cookie transition timing and asymmetric response controls.
    def test_cookie_transition_and_asymmetric_response_controls(self):
        def uniform_line(frame, cookie=0, rect=(0.0, 0.0, 0.0, 0.0),
                         stage="post-shadow"):
            rect_text = ",".join(f"{value:.4f}" for value in rect)
            return (
                f"SHADOW_UNIFORMS: frame={frame} stage={stage} program=1 "
                f"stamps_sun=0 stamps_cascades=0 stamps_point=0 enable=0 "
                f"cascades=0 near=0.100 far=1000.000 split0=10.000 "
                f"split1=30.000 split2=60.000 pointFar0=0.000 "
                f"pointRange0=0.000 cookie0={cookie} "
                f"cookieRect0={rect_text} vp0m0=0.00000 vp1m0=0.00000\n")

        def ssbo_line(frame, flags=0, rect=(0.0, 0.0, 0.0, 0.0),
                      stage="post-shadow"):
            rect_text = ",".join(f"{value:.4f}" for value in rect)
            return (
                f"SHADOW_SSBO: frame={frame} stage={stage} "
                f"flags={flags:.9g} range=0.000 far=0.000 "
                f"rect={rect_text}\n")

        active_rect = check.COOKIE_RECT
        zero_rect = check.COOKIE_ZERO
        on_log = uniform_line(check.FRAME, cookie=1, rect=active_rect)
        off_log = uniform_line(check.FRAME, cookie=0, rect=zero_rect)
        check.cookie_trace_rows(on_log, "on", "uniform", True, False)
        check.cookie_trace_rows(off_log, "off", "uniform", False, False)

        uniform_transition = (
            uniform_line(check.COOKIE_OFF_FROM - 1, cookie=1,
                         rect=active_rect, stage="setvalues")
            + "COOKIE_TEST_OFF: frame=20\n"
            + uniform_line(check.COOKIE_OFF_FROM, cookie=0,
                           rect=zero_rect, stage="setvalues")
            + uniform_line(check.FRAME, cookie=0, rect=zero_rect))
        check.cookie_trace_rows(uniform_transition, "ut", "uniform",
                                False, True)

        compute_transition = (
            uniform_line(check.COOKIE_OFF_FROM - 1, cookie=1,
                         rect=active_rect, stage="setvalues")
            + uniform_line(check.COOKIE_OFF_FROM, cookie=0,
                           rect=zero_rect, stage="setvalues")
            + uniform_line(check.FRAME, cookie=0, rect=zero_rect)
            + ssbo_line(check.COOKIE_OFF_FROM - 1, flags=4,
                        rect=active_rect, stage="setvalues")
            + "COOKIE_TEST_OFF: frame=20\n"
            + ssbo_line(check.COOKIE_OFF_FROM, flags=0, rect=zero_rect,
                        stage="setvalues")
            + ssbo_line(check.FRAME, flags=0, rect=zero_rect))
        check.cookie_trace_rows(compute_transition, "ct", "compute",
                                False, True)

        delayed_uniform = uniform_transition.replace(
            uniform_line(check.COOKIE_OFF_FROM, cookie=0,
                         rect=zero_rect, stage="setvalues"),
            uniform_line(check.COOKIE_OFF_FROM, cookie=1,
                         rect=active_rect, stage="setvalues"))
        delayed_compute = compute_transition.replace(
            ssbo_line(check.COOKIE_OFF_FROM, flags=0, rect=zero_rect,
                      stage="setvalues"),
            ssbo_line(check.COOKIE_OFF_FROM, flags=4, rect=active_rect,
                      stage="setvalues"))
        cookie_cases = (
            (delayed_uniform, "uniform", "uniform transition delayed"),
            (delayed_compute, "compute", "SSBO transition delayed"),
            (uniform_transition.replace("COOKIE_TEST_OFF: frame=20", ""),
             "uniform", "expected one COOKIE_TEST_OFF marker"),
            (uniform_transition + "COOKIE_TEST_OFF: frame=20\n",
             "uniform", "expected one COOKIE_TEST_OFF marker"),
            (uniform_transition.replace("COOKIE_TEST_OFF: frame=20",
                                        "COOKIE_TEST_OFF: frame=21"),
             "uniform", "COOKIE_TEST_OFF frame=21 expected 20"),
            (uniform_transition.replace(
                uniform_line(check.COOKIE_OFF_FROM, cookie=0,
                             rect=zero_rect, stage="setvalues"), ""),
             "uniform", "missing frame-20 cookie state"),
            (compute_transition.replace(
                ssbo_line(check.COOKIE_OFF_FROM, flags=0, rect=zero_rect,
                          stage="setvalues"), ""),
             "compute", "missing frame-20 SSBO state"),
            (uniform_transition.replace(
                uniform_line(check.COOKIE_OFF_FROM - 1, cookie=1,
                             rect=active_rect, stage="setvalues"), ""),
             "uniform", "missing frame-19 cookie state"),
            (uniform_transition.replace("cookie0=1", "cookie0=0", 1),
             "uniform", "pre-transition uniform cookie state"),
            (compute_transition.replace("flags=4 ", "flags=0 ", 1),
             "compute", "pre-transition SSBO cookie state"),
        )
        for log, route, pattern in cookie_cases:
            with self.subTest(cookie_case=pattern):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    check.cookie_trace_rows(log, "neg", route, False, True)

        height, width = 100, 100
        off = np.full((height, width, 3), 200, dtype=np.uint8)
        on = off.copy()
        dark_y0, dark_y1 = (int(height * 0.30), int(height * 0.68))
        white_y0, white_y1 = (int(height * 0.30), int(height * 0.68))
        dark_x0, dark_x1 = (int(width * 0.55), int(width * 0.63))
        white_x0, white_x1 = (int(width * 0.36), int(width * 0.44))
        on[dark_y0:dark_y1, dark_x0:dark_x1] = 0
        metrics = check.cookie_response_metrics(on, off)
        self.assertAlmostEqual(metrics["dark_attenuation"], 200.0, places=4)
        self.assertAlmostEqual(metrics["white_delta"], 0.0, places=4)
        black = np.zeros_like(off)
        inverted = off.copy()
        inverted[dark_y0:dark_y1, dark_x0:dark_x1] = 200
        inverted[white_y0:white_y1, white_x0:white_x1] = 0
        dimmed = off.copy()
        dimmed[dark_y0:dark_y1, dark_x0:dark_x1] = 0
        dimmed[white_y0:white_y1, white_x0:white_x1] = 120
        image_cases = (
            (black, "white half direct lighting not preserved"),
            (inverted, "dark half not attenuated"),
            (dimmed, "white half direct lighting not preserved"),
        )
        for image, pattern in image_cases:
            with self.subTest(cookie_image=pattern):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    check.cookie_response_metrics(image, off)

    #[ai: idea=GX-I366] strict route capability and dispatch controls.
    def test_strict_route_capability_and_dispatch_controls(self):
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in ("instancing=", "malformed GL capability record",
                      "missing frame-{FRAME} dispatch",
                      "duplicate dispatch record", "dispatch tuple"):
            self.assertIn(token, gate)
        gl_uniform = (
            "<t> [ INFO ] GL: detected version 3.3 (GLSL 3.30) — "
            "level 330, user=330, tess=0 compute=0 ssbo=0 bindless=0 "
            "geom=1 msaaTex=1 instancing=1\n")
        gl_compute = (
            "<t> [ INFO ] GL: detected version 4.3 (GLSL 4.30) — "
            "level 430, user=430, tess=0 compute=1 ssbo=1 bindless=0 "
            "geom=1 msaaTex=1 instancing=1\n")
        uniform = (
            gl_uniform
            + "CLUSTERS: Init ran (GX_COMPUTE=0)\n"
            + "CLUSTERS: build frame=40 tiles=64x48 span=1\n"
            + "CLUSTERS: cpu dispatch frame=40 tiles=64x48 span=1\n")
        compute = (
            gl_compute
            + "CLUSTERS: Init ran (GX_COMPUTE=1)\n"
            + "CLUSTERS: compute cull kernel loaded (id=37)\n"
            + "CLUSTERS: build frame=40 tiles=64x48 span=1\n"
            + "CLUSTERS: compute dispatch frame=40 tiles=64x48 span=1\n")
        self.assertEqual(check.range_route(uniform, "u", "uniform"),
                         "uniform")
        self.assertEqual(check.range_route(compute, "c", "compute"),
                         "compute")
        cases = (
            (uniform.replace("instancing=1", "instancing=1 extra"),
             "uniform", "malformed GL capability record"),
            (uniform + gl_compute, "uniform",
             "conflicting GL capability records"),
            (compute.replace(
                "CLUSTERS: compute dispatch frame=40 tiles=64x48 span=1\n",
                ""), "compute", "missing frame-40 dispatch"),
            (compute + "CLUSTERS: compute dispatch frame=40 tiles=64x48 "
             "span=1\n", "compute", "duplicate dispatch record"),
            (compute.replace(
                "CLUSTERS: compute dispatch frame=40 tiles=64x48 span=1",
                "CLUSTERS: compute dispatch frame=40 tiles=64x48 span=1 x"),
             "compute", "malformed dispatch trace"),
            (compute.replace(
                "CLUSTERS: compute dispatch frame=40 tiles=64x48 span=1",
                "CLUSTERS: compute dispatch frame=40 tiles=1x1 span=1"),
             "compute", "dispatch tuple"),
            (uniform.replace(
                "CLUSTERS: cpu dispatch frame=40 tiles=64x48 span=1",
                "CLUSTERS: cpu dispatch frame=40 tiles=64x48 span=2"),
             "uniform", "dispatch tuple"),
            (compute + "CLUSTERS: build frame=40 tiles=64x48 span=1\n",
             "compute", "duplicate/conflicting CLUSTERS build record"),
            (uniform.replace(
                "CLUSTERS: build frame=40 tiles=64x48 span=1",
                "CLUSTERS: build frame=40 tiles=64x48 span=1 x"),
             "uniform", "malformed CLUSTERS build"),
        )
        for log, route, pattern in cases:
            with self.subTest(route_case=pattern):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    check.range_route(log, "r", route)

    #[ai: idea=GX-I366] route env pins GL level/context against hostile ambient inputs.
    def test_route_env_pins_gl_level_and_context(self):
        hostile = {
            "GX_GL_LEVEL": "430",
            "GX_GL43_CONTEXT": "1",
            "GX_GL30_CONTEXT": "1",
            "GX_GL31_CONTEXT": "1",
            "GX_GL32_CONTEXT": "1",
        }
        with mock.patch.dict(os.environ, hostile, clear=False):
            uniform = check.audit.scene_env(
                check.route_env("uniform"), clean=True)
            compute = check.audit.scene_env(
                check.route_env("compute"), clean=True)
            cookie = check.cookie_env("uniform")
        self.assertEqual(uniform["GX_GL_LEVEL"], "330")
        self.assertEqual(uniform["GX_GL43_CONTEXT"], "0")
        self.assertEqual(compute["GX_GL_LEVEL"], "430")
        self.assertEqual(compute["GX_GL43_CONTEXT"], "1")
        self.assertEqual(cookie["GX_GL_LEVEL"], "330")
        self.assertEqual(cookie["GX_GL43_CONTEXT"], "0")
        for environment in (uniform, compute):
            for key in ("GX_GL30_CONTEXT", "GX_GL31_CONTEXT",
                        "GX_GL32_CONTEXT"):
                self.assertEqual(environment[key], "0")

    #[ai: idea=GX-I366] CSM projection witness parser and source controls.
    def test_csm_projection_witness_controls(self):
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in (
                "def csm_projection_fixture(",
                "def csm_volumes(",
                "def csm_view_depth(",
                "def csm_projection_checks(",
                "csm_projection_checks(run, expect_route)",
                "CSM_VOLUME_RE = re.compile(",
                "SHADOW_CSM_PROJECTION: PASS",
                "single_translated", "single_rotated",
                "camera_cascade0", "camera_cascade1",
                "csm_caster_position", "csm_expected_volume",
                "csm_require_volume", "csm_volume_covers",
                "csm_project_relative", "csm_patch_mean",
                "far_shadow_depth", "projected shadow patch too weak",
                "projected shadow patch did not clear",
                "layer-1 failure kept",
                '"usePBR": True, "lightingModel": 4',
                "(3, (2.0, 3.0, 4.0, 100.0))",
                "sun_far_dump", "(10.0, 12.0, 16.0, 100.0)"):
            self.assertIn(token, gate)

        def line(frame=check.FRAME, cascade=0, target=(24.0, 0.5, -12.0),
                 size=8.0, near=0.05, far=20.0):
            return (
                f"CSM_VOLUME: frame={frame} cascade={cascade} "
                f"target={target[0]:.6f},{target[1]:.6f},{target[2]:.6f} "
                f"size={size:.6f} near={near:.6f} far={far:.6f}\n")

        valid = line(cascade=0) + line(cascade=1, target=(25.0, 1.0, -13.0))
        parsed = check.csm_volumes(valid, "valid", 2)
        self.assertEqual(set(parsed), {0, 1})
        self.assertAlmostEqual(parsed[0]["size"], 8.0, places=5)
        self.assertEqual(parsed[1]["target"], (25.0, 1.0, -13.0))
        self.assertLess(
            check.csm_view_depth((0.0, 5.0, 7.0)),
            10.0)
        self.assertGreater(
            check.csm_view_depth((0.0, 8.0, 16.0)),
            10.0)

        cases = (
            (line(cascade=0), "missing cascade",
             r"frame-40 CSM cascades \[0\] expected \[0, 1\]"),
            (valid + line(cascade=2), "extra cascade",
             r"frame-40 CSM cascades \[0, 1, 2\] expected \[0, 1\]"),
            (valid + line(cascade=0), "duplicate record",
             "duplicate CSM_VOLUME record"),
            (valid.replace("CSM_VOLUME:", "CSM_VOLUME: CSM_VOLUME:", 1),
             "duplicate marker", "duplicate CSM_VOLUME marker"),
            (valid.replace("target=24.000000", "target=bad", 1),
             "malformed numeric", "malformed CSM_VOLUME trace"),
            (valid.replace("far=20.000000", "far=20.000000 extra", 1),
             "trailing suffix", "malformed CSM_VOLUME trace"),
            (valid.replace("size=8.000000", "size=0.000000", 1),
             "zero size", "invalid CSM volume depth/size"),
            (valid.replace("near=0.050000 far=20.000000",
                           "near=25.000000 far=20.000000", 1),
             "inverted depth", "invalid CSM volume depth/size"),
            ("", "missing trace", r"frame-40 CSM cascades \[\] expected \[0, 1\]"),
        )
        for log, label, pattern in cases:
            with self.subTest(case=label):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    check.csm_volumes(log, "negative", 2)

        expected = {
            "target": (24.0, 0.5, -12.0),
            "size": 8.0,
            "near": 0.05,
            "far": 20.0,
        }
        check.csm_require_volume("valid", dict(expected), expected)
        wrong_cases = (
            ("target", "target", {**expected, "target": (24.1, 0.5, -12.0)}),
            ("size", "size", {**expected, "size": 8.2}),
            ("near doubled", "near", {**expected, "near": 0.1}),
            ("near outside", "near", {**expected, "near": 0.2}),
            ("far", "far", {**expected, "far": 20.3}),
        )
        for label, key, actual in wrong_cases:
            with self.subTest(volume=label):
                with self.assertRaisesRegex(RuntimeError, key):
                    check.csm_require_volume("negative", actual, expected)

        fixture = check.csm_projection_fixture(shadows=True, cascades=1)
        caster_scale = check.CSM_PROJECTION_CASTER_SCALE
        self.assertEqual(fixture["models"][1]["params"]["scale"],
                         [caster_scale] * 3)
        caster = check.csm_caster_position(0.0)
        model_points = check.csm_model_points(0.0)
        for corner in range(8):
            expected_corner = [
                caster[axis] + (caster_scale if corner & (1 << axis)
                                else -caster_scale)
                for axis in range(3)]
            self.assertTrue(any(
                np.allclose(point, expected_corner)
                for point in model_points))

        basis = check.csm_light_basis()
        aspect = check.WIDTH / check.HEIGHT
        split0 = check.CSM_PROJECTION_DISTANCES[0]
        blend_end = split0 * (1.0 + 0.1 * check.CSM_PROJECTION_BLEND_SCALE)
        near_corners = check.csm_slice_corners(
            check.CSM_PROJECTION_CAMERA_FAR, check.CSM_PROJECTION_NEAR,
            blend_end, aspect)
        far_corners = check.csm_slice_corners(
            check.CSM_PROJECTION_CAMERA_FAR, split0,
            check.CSM_PROJECTION_DISTANCES[1], aspect)
        near_volume = check.csm_expected_volume(
            basis, near_corners, near_corners)
        far_volume = check.csm_expected_volume(
            basis, far_corners, far_corners)
        self.assertTrue(check.csm_volume_covers(
            basis, near_volume, near_corners))
        self.assertTrue(check.csm_volume_covers(
            basis, far_volume, far_corners))
        self.assertFalse(check.csm_volume_covers(
            basis, near_volume, far_corners))
        undersized = {**far_volume, "size": far_volume["size"] * 0.5}
        self.assertFalse(check.csm_volume_covers(
            basis, undersized, far_corners))
        _direction, right, _up = basis
        displacement = far_volume["size"] * 2.0
        target = far_volume["target"]
        displaced = {
            **far_volume,
            "target": (target[0] + right[0] * displacement,
                       target[1] + right[1] * displacement,
                       target[2] + right[2] * displacement),
        }
        self.assertFalse(check.csm_volume_covers(
            basis, displaced, far_corners))

    #[ai: idea=GX-I366] partial-prefix policy, trace parser and Phong CSM controls.
    def test_csm_prefix_policy_and_phong_controls(self):
        gate = (ROOT / "scripts/shadow_admission_check.py").read_text()
        for token in (
                "CSM_UPLOAD_RE = re.compile(",
                "def csm_upload_rows(",
                "def csm_expected_upload_splits(",
                "def csm_prefix_trace(",
                "def csm_prefix_splits(",
                "def csm_prefix_fixture(",
                "def csm_prefix_checks(",
                "def csm_zero_vp_hash(",
                "def phong_csm_fixture(",
                "def phong_csm_checks(",
                "SHADOW_CSM_PREFIX: PASS",
                "SHADOW_CSM_PHONG: PASS",
                "phong band ",
                "phong diffuse weights",
                "phong specular weights",
                "if diffuse_mean < 20.0 or diffuse_max < 30.0:",
                "if spec_count < 1000:",
                "if spec_mean < 15.0 or spec_max < 25.0:",
                "spec_mask = shadow_mask",
                "if int(spec_outside.sum()) < 1000:",
                "if abs(patch_off - patch_fail) > 3.0:",
                "in-coverage shadow control was lost",
                "in-coverage shadow control too weak",
                "CSM_PREFIX_NEAR_CASTER_LOCAL",
                "expected_valid_far=splits[fail_layer - 1]",
                "if abs(row[\"valid_far\"] - expected_valid_far) > 1.0e-3:",
                "CSM_BAND_SPLITS = (",
                "CSM_PREFIX_SPLITS = (2.0, 4.0, 6.0, 20.0)",
                "csm_prefix_checks(run, expect_route)",
                "phong_csm_checks(run, expect_route)"):
            self.assertIn(token, gate)

        csm_h = (ROOT / "src/renderer/gfx/csm.h").read_text()
        start = csm_h.index("static inline gX_F32 gfx_csm_valid_far")
        end = csm_h.index("\n#ifdef __cplusplus", start)
        helpers = csm_h[start:end]
        harness = r'''
#include <assert.h>
#include <math.h>
typedef int gX_I32;
typedef void gX_I0;
typedef float gX_F32;
''' + helpers + r'''
int main(void)
{
    const gX_F32 splits[4] = {10.0f, 30.0f, 60.0f, 100.0f};
    gX_F32 out[3] = {0.0f, 0.0f, 0.0f};
    assert(gfx_csm_valid_far(4, 4, splits) > 1.0e29f);
    assert(fabsf(gfx_csm_valid_far(3, 4, splits) - 60.0f) < 1.0e-4f);
    assert(fabsf(gfx_csm_valid_far(2, 4, splits) - 30.0f) < 1.0e-4f);
    assert(fabsf(gfx_csm_valid_far(1, 4, splits) - 10.0f) < 1.0e-4f);
    assert(gfx_csm_valid_far(0, 4, splits) == 0.0f);
    gfx_csm_upload_splits(4, 4, splits, out);
    assert(out[0] == 10.0f && out[1] == 30.0f && out[2] == 60.0f);
    gfx_csm_upload_splits(3, 4, splits, out);
    assert(out[0] == 10.0f && out[1] == 30.0f && out[2] == 60.0f);
    gfx_csm_upload_splits(2, 4, splits, out);
    assert(out[0] == 10.0f && out[1] == 30.0f && out[2] == 30.0f);
    gfx_csm_upload_splits(1, 4, splits, out);
    assert(out[0] == 10.0f && out[1] == 10.0f && out[2] == 10.0f);
    gfx_csm_upload_splits(2, 2, splits, out);
    assert(out[0] == 10.0f && out[1] == 30.0f && out[2] == 60.0f);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(
                prefix="gx-csm-prefix-", dir="/tmp/opencode") as temporary:
            compile_run(Path(temporary), "csm_prefix", harness)

        zero_hash = f"{check.csm_zero_vp_hash():08x}"
        def upload_line(frame=check.FRAME, stage="post-shadow",
                        requested=4, admitted=4, partial=0,
                        valid_far="1e30", splits=(10.0, 30.0, 60.0),
                        vp_m0=(1.0, 2.0, 3.0, 4.0),
                        hashes=("0000000a", "0000000b",
                                "0000000c", "0000000d")):
            return (
                f"CSM_UPLOAD: frame={frame} stage={stage} "
                f"requested={requested} admitted={admitted} "
                f"partial={partial} valid_far={valid_far} "
                f"split0={splits[0]:.6f} split1={splits[1]:.6f} "
                f"split2={splits[2]:.6f} "
                f"vp0m0={vp_m0[0]:.6f} vp0h={hashes[0]} "
                f"vp1m0={vp_m0[1]:.6f} vp1h={hashes[1]} "
                f"vp2m0={vp_m0[2]:.6f} vp2h={hashes[2]} "
                f"vp3m0={vp_m0[3]:.6f} vp3h={hashes[3]}\n")

        full_line = upload_line()
        full_rows = check.csm_upload_rows(full_line, "full")
        self.assertEqual(len(full_rows), 1)
        self.assertEqual(full_rows[0]["admitted"], 4)
        self.assertEqual(check.csm_expected_upload_splits(
            1, 4, [10.0, 30.0, 60.0, 100.0]), (10.0, 10.0, 10.0))
        self.assertEqual(check.csm_expected_upload_splits(
            2, 4, [10.0, 30.0, 60.0, 100.0]), (10.0, 30.0, 30.0))
        self.assertEqual(check.csm_expected_upload_splits(
            4, 4, [10.0, 30.0, 60.0, 100.0]), (10.0, 30.0, 60.0))
        base = check.csm_prefix_trace(
            full_line, "full", 4, 4, [10.0, 30.0, 60.0],
            expected_valid_far=None, base=None)
        fail2 = upload_line(
            requested=4, admitted=2, partial=1, valid_far="30",
            splits=(10.0, 30.0, 30.0), vp_m0=(1.0, 2.0, 0.0, 0.0),
            hashes=("0000000a", "0000000b", zero_hash, zero_hash))
        check.csm_prefix_trace(
            fail2, "fail2", 4, 2, [10.0, 30.0, 60.0],
            expected_valid_far=30.0, base=base)

        parse_cases = (
            ("", "missing post-shadow CSM_UPLOAD"),
            (full_line.replace("CSM_UPLOAD:", "CSM_UPLOAD: CSM_UPLOAD:", 1),
             "duplicate CSM_UPLOAD marker"),
            (full_line.replace("requested=4", "requested=bad", 1),
             "malformed CSM_UPLOAD trace"),
            (full_line.replace("partial=0", "partial=1", 1),
             "bad CSM_UPLOAD partial flag"),
            (full_line.replace("frame=40 stage=post-shadow",
                               "frame=40 stage=setvalues", 1),
             "missing post-shadow CSM_UPLOAD"),
            (full_line.replace("admitted=4", "admitted=5", 1),
             "bad CSM_UPLOAD cascade count"),
        )
        for log, pattern in parse_cases:
            with self.subTest(csm_upload=pattern):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    check.csm_prefix_trace(
                        log, "negative", 4, 4, [10.0, 30.0, 60.0],
                        expected_valid_far=None, base=None)

        trace_cases = (
            (fail2.replace("valid_far=30", "valid_far=60", 1),
             "valid_far"),
            (fail2.replace("split2=30.000000", "split2=60.000000", 1),
             "split2"),
            (fail2.replace("vp1m0=2.000000", "vp1m0=2.500000", 1),
             "does not match full cascade VP"),
            (fail2.replace("vp1h=0000000b", "vp1h=0000000c", 1),
             "does not match full cascade VP"),
            (fail2.replace("vp2m0=0.000000", "vp2m0=1.000000", 1),
             "unadmitted vp2 not zero"),
            (fail2.replace("vp3h=" + zero_hash, "vp3h=0000000d", 1),
             "unadmitted vp3 not zero"),
        )
        for log, pattern in trace_cases:
            with self.subTest(csm_trace=pattern):
                with self.assertRaisesRegex(RuntimeError, pattern):
                    check.csm_prefix_trace(
                        log, "negative", 4, 2, [10.0, 30.0, 60.0],
                        expected_valid_far=30.0, base=base)

        shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        terrain = (ROOT / "src/renderer/gfx/terrain.c").read_text()
        terrain_shader = (
            ROOT / "resources/shader/gfx_terrain_depth.frag").read_text()
        frag = (ROOT / "resources/shader/standard.frag").read_text()
        for token in (
                "gfx_csm_valid_far(", "gfx_csm_upload_splits(",
                "sunShadowRequested > sunShadowCascades",
                "CSM_UPLOAD: frame=%llu stage=%s requested=%d admitted=%d",
                "vp0h=%08x", "l->csmValidFarLoc"):
            self.assertIn(token, shader)
        for token in (
                "gfx_csm_valid_far(", "gfx_csm_upload_splits(",
                "shValidFarLoc", "gfx->shadowState.sunRequested"):
            self.assertIn(token, terrain)
        for token in (
                "float gX_SunShadowSample(",
                "gX_SunShadowSample(fs_in.fragPosition",
                "vDist > csmValidFar",
                "vDist > csmSplits.x && cascadeCount >= 2",
                "shadowDiffuseAttn = 1.0 - shadowDiffuseBias * shadow",
                "shadowSpecularAttn = 1.0 - shadowSpecularBias * shadow"):
            self.assertIn(token, frag)
        self.assertNotIn("1.0 - shadow * 0.85", frag)
        self.assertNotIn("float shadowAttn = 1.0 - shadow * 0.85", frag)
        for token in (
                "uniform float csmValidFar = 1.0e30;",
                "vDist > csmValidFar",
                "vDist > csmSplits.x && cascadeCount >= 2"):
            self.assertIn(token, terrain_shader)

if __name__ == "__main__":
    unittest.main()
