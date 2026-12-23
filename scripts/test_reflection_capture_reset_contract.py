#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 — preset/scene loads must invalidate retained dynamic-cube and
#   probe-grid captures; a previous-scene teapot must not survive in a mirror.
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
SCENE = ROOT / "src/renderer/gfx/scene.c"
CUBEMAP = ROOT / "src/renderer/cubemap.c"
LOAD = ROOT / "src/renderer/gfx/load.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
GATE = ROOT / "scripts/reflection_systems_lab_check.py"


class ReflectionCaptureResetContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.schema = SCHEMA.read_text()
        cls.scene = SCENE.read_text()
        cls.cubemap = CUBEMAP.read_text()
        cls.cubemap_h = (ROOT / "src/renderer/cubemap.h").read_text()
        cls.load = LOAD.read_text()
        cls.update = UPDATE.read_text()
        cls.gate = GATE.read_text()
        cls.shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        cls.common = (ROOT / "src/renderer/gfx/common.h").read_text()
        cls.reflection = (ROOT / "src/renderer/gfx/reflection.h").read_text()
        cls.gl_draw = (ROOT / "src/rhi/gl_draw.c").read_text()
        cls.cache_audit = (
            ROOT / "scripts/cubemap_cache_audit_check.py").read_text()

    def test_reset_function_deletes_cube_and_probes(self):
        self.assertIn("gX_RendererGFX_Reflection_InvalidateScene", self.draw)
        self.assertIn("gX_RHI_Tex_Delete(gfx->reflection.dynamicCubemap.id)",
                      self.draw)
        self.assertIn("gfx->reflection.cubeReady = false;", self.draw)
        self.assertIn("gfx->reflection.probeCount = 0;", self.draw)
        self.assertIn("gfx->reflection.probesReady = false;", self.draw)
        self.assertIn("REFLECTION_CAPTURE_RESET:", self.draw)

    def test_preset_load_calls_reset(self):
        self.assertIn("gX_RendererGFX_Reflection_InvalidateScene(gfx)",
                      self.schema)
        start = self.schema.index("gX_RendererGFX_IBL_Invalidate(gfx);")
        reset = self.schema.index(
            "gX_RendererGFX_Reflection_InvalidateScene(gfx)", start)
        self.assertGreater(reset, start)

    def test_cubemap_render_error_owner_and_face_acceptance(self):
        self.assertIn("gX_I1 gX_Cubemap_RenderEx", self.cubemap)
        self.assertIn("gX_I1 success = 1;", self.cubemap)
        self.assertIn("if (!gX_RHI_FBO_IsComplete())", self.cubemap)
        self.assertIn("gX_Cubemap_FaceAcceptReset();", self.cubemap)
        self.assertIn("if (!gX_Cubemap_FaceAccepted())", self.cubemap)
        self.assertIn("if (success)\n        gX_RHI_Tex_GenMipmap", self.cubemap)
        self.assertIn("return success;", self.cubemap)
        self.assertIn("typedef gX_I0 (*gX_Cubemap_DrawFace)", self.cubemap_h)
        self.assertNotIn(
            "#ifndef GX_LEAN_RELEASE\nstatic gX_I1 gx_cubemap_face_accepted",
            self.cubemap)
        self.assertNotIn(
            "#ifndef GX_LEAN_RELEASE\ngX_I0 gX_Cubemap_FaceAcceptReset",
            self.cubemap_h)
        face_start = self.draw.index("static gX_I0 gfx_cubemap_draw_face")
        face_end = self.draw.index(
            "//opencode: render a one-time, sky-only cubemap", face_start)
        face = self.draw[face_start:face_end]
        self.assertIn("gX_I1 accepted = 1;", face)
        self.assertIn("gX_I1 modelAccepted = gX_RendererGFX_Model_Draw("
                      "m, cgfx, false);", face)
        self.assertIn("if (!modelAccepted) accepted = 0;", face)
        self.assertIn("gX_Cubemap_FaceAccept(accepted);", face)

    def test_probe_readiness_requires_generation(self):
        self.assertIn("probeGeneration", self.draw)
        self.assertIn("bakedGeneration", self.draw)
        self.assertIn("probeOk", self.draw)
        self.assertIn("check->bakedGeneration", self.draw)
        self.assertIn("PROBE_STATE:", self.draw)

    def test_clear_scene_invalidates_retained_grid(self):
        start = self.scene.index("gX_RendererGFX_ClearScene")
        end = self.scene.index("return 0;", start)
        self.assertIn("gX_RendererGFX_Reflection_InvalidateScene(gfx)",
                      self.scene[start:end])

    def test_gate_checks_reset_rebake_and_probe_state(self):
        self.assertIn("GX_GFX_PRESET_RELOAD", self.gate)
        self.assertIn("REFLECTION_CAPTURE_RESET:", self.gate)
        self.assertIn('stale_log.count("probe grid:") < 2', self.gate)
        self.assertIn("GX_PROBE_GRID", self.gate)
        self.assertIn("PROBE_STATE", self.gate)
        self.assertIn("probe_state", self.gate)
        self.assertIn("probe_gen=", self.gate)
        #ai: GX-I283 — model-level capture rejection witness for probes and cube.
        self.assertIn("GX_T_MODEL_ZERO_VAO_ANY_FRAME", self.gate)
        self.assertIn("model rejection did not block the probe bake", self.gate)
        self.assertIn("failed probe was not retried", self.gate)
        self.assertIn("model rejection did not reject the dynamic cube", self.gate)
        self.assertIn("CUBEMAP_CACHE", self.gate)

    def test_dynamic_cube_reuse_has_complete_key_and_invalidation(self):
        start = self.draw.index("static gX_U64 gfx_cube_cache_signature")
        end = self.draw.index("static gX_I1 gfx_cube_cache_allowed")
        signature = self.draw[start:end]
        for token in (
            "gfx->state", "gfx->sun", "gfx->shadeLights",
            "gfx->lights.amount", "gfx->textures.amount",
            "gfx->models.amount", "model->params",
            "model->model.transform", "skeleton.boneCount",
            "boneMatrices", "material->maps", "cookieRects",
            "cookieAtlasGeneration", "gX_RendererGFX_Shader_FlatSkyActive",
            "skybox.wrapper.loadingState.loaded",
            "skybox.wrapper.texture", "skybox.assetGeneration",
            "shadowState.sunVP", "pointShadowArray",
            "shadowState.sunRequested",
            "sunCurrent ? 1u : 0u",
        ):
            self.assertIn(token, signature)
        self.assertIn(
            "gX_RendererGFX_Shadow_FrameCurrent(\n"
            "            gfx->shadowState.sunFrame, shadowFrame)", signature)
        self.assertIn(
            "gX_RendererGFX_Shadow_FrameCurrent(\n"
            "                    gfx->shadowState.pointFrame[li], shadowFrame)",
            signature)
        for token in (
            "gfx_cube_hash_u64(hash, gfx->shadowState.sunFrame",
            "gfx_cube_hash_u32(hash, (gX_U32)gfx->shadowState.sunFrame",
            "gfx_cube_hash_bytes(hash, &gfx->shadowState.sunFrame",
            "gfx_cube_hash_u64(hash, gfx->shadowState.pointFrame",
            "gfx_cube_hash_bytes(hash, &gfx->shadowState.pointFrame",
        ):
            self.assertNotIn(token, signature)
        for token in (
            "cubeCacheSignature", "cubeCacheQuick", "cubeCacheValid",
            "gfx_cube_cache_signature", "gfx_cube_cache_quick_signature",
            "gfx_cube_cache_allowed", "GX_T_CUBEMAP_REUSE",
            "gfx_cube_hash_bytes", "cubeQuickMatch",
        ):
            self.assertIn(token, self.draw + self.reflection)
        self.assertIn("cubeCacheValid = 0", self.draw)
        self.assertIn("cubeCacheQuick = 0", self.draw)
        self.assertIn("cubeCacheValid = 0", self.load)
        self.assertIn("cubeCacheQuick = 0", self.load)
        self.assertIn("cubeCacheValid = 0", self.update)
        self.assertIn("cubeCacheQuick = 0", self.update)
        self.assertIn("gX_U32      cookieAtlasGeneration", self.common)
        self.assertGreaterEqual(self.shader.count("cookieAtlasGeneration++"), 2)
        self.assertIn("gX_I1 gX_RendererGFX_Shader_FlatSkyActive", self.shader)
        self.assertIn("return Shader_FlatSkyActive(gfx);", self.shader)

    def test_dynamic_cube_reuse_bypasses_diagnostics_and_time_inputs(self):
        start = self.draw.index("static gX_I1 gfx_cube_cache_allowed")
        allowed = self.draw[start:self.draw.index("#endif", start)]
        for token in (
            "GX_CUBEMAP_FACE_DEBUG", "GX_CUBEMAP_HDR_PREFIX",
            "GX_CUBEMAP_STATE_TRACE", "GX_CUBEMAP_TEST",
            "GX_DYNAMIC_ORIGIN_TRACE", "GX_T_ORACLE",
            "GX_T_CAPTURE_SCREEN_SPACE_LEGACY",
            "GX_T_CAPTURE_SCREEN_SPACE_TRACE",
            "GX_PROBE_COVERAGE", "GX_PROBE_PROXY_FIXTURE",
            "GX_PROBE_PROXY_SPLIT",
            "starTwinkle",
        ):
            self.assertIn(token, allowed)
        self.assertIn("gfx_cube_env_present(diagnosticHooks[i])", allowed)
        self.assertIn("gfx_cube_env_present(oracleHooks[i])", allowed)
        signature_start = self.draw.index("static gX_U64 gfx_cube_cache_signature")
        signature = self.draw[signature_start:start]
        for token in ("waveAmplitude", "planarReflection",
                      "enableRefraction"):
            self.assertIn(token, signature)
        self.assertIn("GX_T_CUBEMAP_SKIP_FROM", self.draw)
        self.assertIn("cubeSkip", self.draw)

    def test_face_callback_aggregates_sky_and_raw_rejections(self):
        start = self.draw.index("static gX_I0 gfx_cubemap_draw_face")
        end = self.draw.index("//opencode: render a one-time, sky-only cubemap",
                              start)
        face = self.draw[start:end]
        for token in (
            "accepted = 1;", "gX_I1 skyAccepted", "if (!skyAccepted) accepted = 0;",
            "gX_RHI_Validate_DrawRejects()", "gX_RHI_RawDrawRejects()",
            "gX_RHI_RejectNextRawDraw()", "gX_RHI_ClearNextRawDrawReject()",
            "if (accepted && faceLocal)",
            "gX_Cubemap_FaceAccept(accepted)", "GX_T_CUBEMAP_FACE_SKY_REJECT",
            "GX_T_CUBEMAP_FACE_RAW_REJECT",
        ):
            self.assertIn(token, face)
        self.assertIn("gX_Cubemap_FaceAccepted()", self.cubemap)
        self.assertIn("g_rawDrawRejects++", self.gl_draw)
        self.assertIn("gX_RHI_RawDrawRejects", self.gl_draw)

    def test_runtime_audit_check_witnesses_reload_bypass_and_recovery(self):
        for token in (
            "GX_T_COOKIE_RELOAD_TEST", "GX_T_CUBEMAP_REUSE",
            "failed cookie replacement modified the original asset",
            "out-of-root cookie replacement modified the original asset",
            "cookie replacement touched an existing temporary file",
            "one-shot raw reject escaped zero-eligible capture",
            "six-callback capture on the injected frame",
            "out-of-root cookie replacement was not rejected",
            "binary=str(binary)",
            "GX_CUBEMAP_FACE_DEBUG",
            "GX_T_CAPTURE_SCREEN_SPACE_LEGACY",
            "GX_T_CAPTURE_SCREEN_SPACE_TRACE",
            "GX_T_CUBEMAP_FACE_SKY_REJECT",
            "GX_T_CUBEMAP_FACE_RAW_REJECT",
            "GX_T_MODEL_ZERO_VAO_ANY_FRAME",
            "model rejection frame not rejected once",
            "model rejection did not recover",
            "model rejection recovery image differs from clean control",
            'delta(reload_on_img, reload_off_img)["max"] == 0.0',
            'delta(base_img, off_img)["max"] == 0.0',
            "rejection did not return to reuse",
            "rejection recovery image differs from clean control",
        ):
            self.assertIn(token, self.cache_audit)
        editor = (ROOT / "src/tools/gfx/gfx_editor.cpp").read_text()
        for token in (
            "GX_T_COOKIE_RELOAD_TEST", "COOKIE_RELOAD_TEST:",
            "gX_Platform_RealPath", "gfx_cookie_resolve_path",
            'fopen(tempPath, "wbx")', "resolvedDestination",
            "resolvedSource", "resolvedRoot",
        ):
            self.assertIn(token, editor)


if __name__ == "__main__":
    unittest.main()
