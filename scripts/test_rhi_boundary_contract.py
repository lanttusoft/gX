#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I349 slice 6 — IBL state trace hook is cached in Update_Env.
#ai: GX-I171 — source contract for the GL state round-trip, the borrowed
#   default shader and the two RHI boundary fixtures.
import re
import subprocess
import tempfile
import unittest

from gfx_editor_sources import editor_source_text
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GL_STATE_C = ROOT / "src/rhi/gl_state.c"
GL_STATE_H = ROOT / "src/rhi/gl_state.h"
RHI_STATE_C = ROOT / "src/rhi/rhi_state.c"
RHI_STATE_H = ROOT / "src/rhi/rhi_state.h"
GFX_SHADER = ROOT / "src/renderer/gfx/shader.c"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"
FAKE_GATE = ROOT / "scripts/rhi_fake_gl_check.py"
GL33_GATE = ROOT / "scripts/rhi_gl33_check.py"
COMPUTE_GATE = ROOT / "scripts/rhi_compute_check.py"
COMPUTE_MAIN = ROOT / "scripts/fixtures/rhi_compute/main.c"
FAKE_HARNESS = ROOT / "scripts/fixtures/rhi_fake_gl/harness.c"
GL33_MAIN = ROOT / "scripts/fixtures/rhi_gl33/main.c"
RHI_TEX = (ROOT / "src/rhi/rhi_tex.c").read_text()
RHI_FBO = (ROOT / "src/rhi/rhi_fbo.c").read_text()
RHI_VALIDATE = (ROOT / "src/rhi/rhi_validate.c").read_text()
RHI_DEPTH_PROBE = (ROOT / "src/rhi/rhi_depth_probe.c").read_text()
RHI_DEBUG = (ROOT / "src/rhi/rhi_debug.c").read_text()
RHI_DEBUG_H = (ROOT / "src/rhi/rhi_debug.h").read_text()
RHI_QUERY = (ROOT / "src/rhi/rhi_query.c").read_text()
RHI_BINDLESS = (ROOT / "src/rhi/rhi_bindless.c").read_text()
GL_DRAW = (ROOT / "src/rhi/gl_draw.c").read_text()
RLGL = (ROOT / "external/raylib/src/rlgl.h").read_text()
RHI_BUF = (ROOT / "src/rhi/rhi_buf.c").read_text()
SCENE = (ROOT / "src/renderer/gfx/scene.c").read_text()
MAIN_LOAD = (ROOT / "src/main_load.c").read_text()
MAIN_LOOP = (ROOT / "src/main_loop.c").read_text()
MAIN_UNLOAD = (ROOT / "src/main_unload.c").read_text()
GFX_DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
GFX_PIPELINE = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
DOF = (ROOT / "src/renderer/gfx/dof.c").read_text()
CONTACT = (ROOT / "src/renderer/gfx/contact.c").read_text()
WATER = (ROOT / "src/renderer/water.c").read_text()
CUBEMAP = (ROOT / "src/renderer/cubemap.c").read_text()
TERRAIN = (ROOT / "src/renderer/gfx/terrain.c").read_text()
GFX_MODEL = (ROOT / "src/renderer/gfx/model.c").read_text()
RAYMARCH = (ROOT / "src/renderer/raymarch.c").read_text()
TEXTURE = (ROOT / "src/wrappers/texture.c").read_text()
UPDATE = (ROOT / "src/renderer/gfx/update.c").read_text()
GFX_EDITOR = editor_source_text()
EDITOR_HOST_GATE = (ROOT / "scripts/editor_host_check.py").read_text()
CMAKE = (ROOT / "CMakeLists.txt").read_text()
RHI_GL = (ROOT / "src/rhi/rhi_gl.h").read_text()
SHADER_COMPILER = (ROOT / "src/common/shader_compiler.c").read_text()
SHADER_WRAPPER = (ROOT / "src/wrappers/shader.c").read_text()
WRAPPERS = (ROOT / "src/wrappers/wrappers.c").read_text()
WRAPPER_SHADER = (ROOT / "src/wrappers/shader.c").read_text()
GLES_GATE = (ROOT / "scripts/rhi_gles_check.py").read_text()
GLES_FIXTURE = (ROOT / "scripts/fixtures/rhi_gles/main.c").read_text()


class RhiBoundaryContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state_c = GL_STATE_C.read_text()
        cls.state_h = GL_STATE_H.read_text()
        cls.shader = GFX_SHADER.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_core_split_binding_restores_use_resolved_getters(self):
        self.assertNotIn("gX_RHI_GetReadFBOResolved() == srcId",
                         GFX_PIPELINE)
        self.assertIn("gX_RHI_GetReadFBOActual()", GFX_PIPELINE)
        self.assertIn("actualRead == srcId", GFX_PIPELINE)
        self.assertIn("gX_RHI_GetDrawFBOActual() == prevFbo", CUBEMAP)
        self.assertIn("gX_RHI_FBO savedFbo = gX_RHI_GetDrawFBOResolved()",
                      UPDATE)
        self.assertIn("gX_RHI_GetDrawFBOActual() == savedFbo", UPDATE)
        self.assertIn("gX_U32 prevFbo = gX_RHI_GetDrawFBOResolved()",
                      GFX_DRAW)

    def test_ibl_restore_is_one_split_snapshot(self):
        start = UPDATE.index("gX_GL_State_Save(&iblBeforeState)")
        start = UPDATE.index("gX_GL_State_Push();", start)
        end = UPDATE.index('if (env->iblStateTrace)', start)
        block = UPDATE[start:end]
        self.assertIn("gX_GL_State_Pop();", block)
        self.assertNotIn("gX_RHI_BindFBO(savedFbo)", block)
        self.assertNotIn("gX_RHI_BindFBO((gX_RHI_FBO)savedFbo)", block)
        self.assertNotIn("gX_RHI_DrawBuffer((gX_U32)savedDrawBuffer)", block)
        self.assertNotIn("gX_RHI_ReadBuffer((gX_U32)savedReadBuffer)", block)

    def test_terrain_rejected_read_cleanup_is_initialized(self):
        start = TERRAIN.index("if (depth && rgba) {")
        cleanup = TERRAIN.index("goto stats_cleanup;", start)
        for token in ("gX_F32 *shArr = NULL;", "gX_F32 *shMap0 = NULL;",
                      "gX_F32 *ssaoBuf = NULL;"):
            self.assertLess(TERRAIN.index(token, start), cleanup)

    def test_lightmap_sampler_restores_after_both_branches(self):
        marker = "restore the lightmap sampler after BOTH draw branches"
        self.assertIn(marker, GFX_MODEL)
        start = GFX_MODEL.index(marker)
        self.assertIn(
            "gX_RHI_Sampler_Bind(gX_GFX_TEXUNIT_LIGHTMAP, 0);",
            GFX_MODEL[start:])

    def test_gfx_reload_is_candidate_first(self):
        source = GFX_SHADER.read_text()
        for token in ("gX_RendererGFX_Shader_LoadInternal",
                      "GFX_SHADER_RELOAD: rejected",
                      "GFX_SHADER_RELOAD: swapped",
                      "GFX_SHADER_INTERFACE: rejected",
                      "GFX_SHADER_COLD_INTERFACE: rejected",
                      "gX_RendererGFX_Shader_InterfaceOk(shader, compiled, 0)",
                      "GX_T_GFX_SHADER_RELOAD_FAIL",
                      "GX_T_GFX_SHADER_INTERFACE_FAIL",
                      "gfx_depth_visualizer.frag", "sky_new.frag",
                      "gfx_tonemap.frag", "gfx_bloom_extract.frag",
                      "gfx_ssr.frag", "gfx_luminance.frag",
                      "gfx_fxaa.frag", "gfx_bloom_composite.frag",
                      "gfx_motionblur.frag", "gfx_taa_resolve.frag",
                      "gfx_ssao_blur.frag", "gfx_gtao.frag",
                      "gfx_gtao_accum.frag", "gfx_ssgi.frag",
                      "gfx_ssgi_blur.frag", "gfx_ssgi_accum.frag",
                      "gfx_hiz.frag", "gfx_dof_coc.frag",
                      "gfx_dof_blur.frag", "gfx_dof_composite.frag",
                      "gfx_ibl_irradiance.frag", "gfx_ibl_prefilter.frag",
                      "gfx_fog_vol_gen.frag", "gfx_fog_vol_blend.frag",
                      "gfx_bloom_blur_h.frag", "gfx_bloom_blur_v.frag",
                      "gfx_palette.frag", "gfx_interlace.frag",
                      "gfx_alpha_mask.frag", "gfx_pointdepth.frag",
                      "gX_RHI_GetActiveUniform", "gX_RHI_FLOAT_MAT4",
                      "gX_RHI_SAMPLER_2D", "gX_RHI_SAMPLER_2D_ARRAY",
                      "gX_RHI_UNSIGNED_INT_SAMPLER_2D"):
            self.assertIn(token, source)

    def test_borrowed_default_is_not_owned(self):
        self.assertIn("SHADER_OWNERSHIP: rejected borrowed/zero program",
                      SHADER_WRAPPER)
        self.assertIn(
            "if (shader.id == 0 || shader.id == gX_RHI_Shader_GetDefault()) return;",
            SHADER_WRAPPER)
        self.assertIn(
            "sw->shader.id != gX_RHI_Shader_GetDefault()", SHADER_WRAPPER)

    def test_diagnostic_readbacks_use_checked_helper(self):
        #ai: GX-I192 — every renderer diagnostic readback is scoped; no raw
        #    read is left outside the RHI helper.
        for name, source in (("dof", DOF), ("contact", CONTACT),
                             ("water", WATER), ("draw", GFX_DRAW),
                             ("pipeline", GFX_PIPELINE), ("cubemap", CUBEMAP),
                             ("raymarch", RAYMARCH)):
            self.assertIn("gX_RHI_ReadPixelsChecked", source, name)
            self.assertNotIn("glReadPixels", source, name)
            self.assertNotIn("gX_RHI_ReadPixels(", source, name)
        self.assertIn("gX_RHI_ReadPixelsChecked(gfx->velocity.map", TERRAIN)
        self.assertIn("TERRAIN_VELOCITY: readback rejected", TERRAIN)
        self.assertNotIn("glReadPixels", TERRAIN)
        self.assertNotIn("gX_RHI_ReadPixels(", TERRAIN)
        self.assertIn("gX_RHI_ReadPixelsChecked(readFbo", TERRAIN)
        self.assertIn("STATS: readback rejected", TERRAIN)
        self.assertIn("stats_cleanup:", TERRAIN)
        for token in ("SKY_PAIR: readback/write rejected",
                      "REFLECTION_SOURCE_MAP: readback rejected"):
            self.assertIn(token, GFX_PIPELINE)
        for token in ("SSR_NORMAL dump readback rejected",
                      "SSR_MAP_STATS: readback rejected",
                      "PLANAR_OWNER_STATS: readback rejected",
                      "PLANAR_OWNER_DUMP: readback rejected",
                      "HIZ_DUMP: readback rejected"):
            self.assertIn(token, GFX_DRAW)
        self.assertIn("CUBEMAP_HDR: readback rejected", CUBEMAP)
        self.assertIn("RAYMARCH_CUBE_PROBE: readback rejected", RAYMARCH)

    def test_mutable_creation_verifies_storage(self):
        for name in ("gX_RHI_Tex_Create2D", "gX_RHI_Tex_CreateCubemap",
                     "gX_RHI_Tex_CreateMultisample"):
            start = RHI_TEX.index(name)
            end = RHI_TEX.index("\n}", start)
            body = RHI_TEX[start:end]
            self.assertIn("glGetTexLevelParameteriv", body, name)
            self.assertIn("glDeleteTextures", body, name)
        rbo = RHI_FBO[RHI_FBO.index("gX_U32 gX_RHI_RBO_Create"):
                      RHI_FBO.index("gX_I0 gX_RHI_RBO_Delete")]
        self.assertIn("glGetRenderbufferParameteriv", rbo)
        self.assertIn("glDeleteRenderbuffers", rbo)

    def test_shader_bind_wrappers_update_typed_shadow(self):
        for name in ("gX_Shader_SetValue_TextureSlot",
                     "gX_Shader_SetValue_CubemapSlot"):
            start = WRAPPER_SHADER.index(name)
            end = WRAPPER_SHADER.index("}", start)
            body = WRAPPER_SHADER[start:end]
            self.assertIn("gX_RHI_Tex_SetUnitTarget", body, name)
        texture = WRAPPER_SHADER[
            WRAPPER_SHADER.index("gX_Shader_SetValue_TextureSlot"):
            WRAPPER_SHADER.index("gX_Shader_SetValue_CubemapSlot")]
        self.assertIn("target = gX_RHI_TEXTURE_2D", texture)
        cube = WRAPPER_SHADER[
            WRAPPER_SHADER.index("gX_Shader_SetValue_CubemapSlot"):
            WRAPPER_SHADER.index("gX_Shader_SetValue_Matrix")]
        self.assertIn("gX_RHI_TEXTURE_CUBE_MAP", cube)

    def test_blend_restore_order(self):
        restore = self.state_c[self.state_c.index("gX_I0 gX_GL_State_Restore"):
            self.state_c.index("gX_I0 gX_GL_State_Push")]
        factors = restore.index("gX_RHI_Blend_Func_Separate")
        equation = restore.index("gX_RHI_Blend_Equation_Separate")
        self.assertLess(factors, equation)

    def test_shared_blend_snapshot_preserves_factors_and_equations(self):
        state_h = RHI_STATE_H.read_text()
        state_c = RHI_STATE_C.read_text()
        self.assertIn("typedef struct gX_RHI_BlendState", state_h)
        for token in ("srcRGB, dstRGB, srcAlpha, dstAlpha",
                      "equationRGB, equationAlpha",
                      "gX_RHI_Blend_Save(gX_RHI_BlendState *state)",
                      "gX_RHI_Blend_Restore(const gX_RHI_BlendState *state)"):
            self.assertIn(token, state_h)
        save = state_c[state_c.index("gX_I0 gX_RHI_Blend_Save"):
            state_c.index("gX_I0 gX_RHI_Blend_Restore")]
        for token in ("gX_RHI_BLEND_SRC_RGB", "gX_RHI_BLEND_DST_RGB",
                      "gX_RHI_BLEND_SRC_ALPHA", "gX_RHI_BLEND_DST_ALPHA",
                      "gX_RHI_BLEND_EQUATION_RGB",
                      "gX_RHI_BLEND_EQUATION_ALPHA"):
            self.assertIn(token, save)
        restore = state_c[state_c.index("gX_I0 gX_RHI_Blend_Restore"):
            state_c.index("gX_I0 gX_RHI_Blend_Equation_Separate")]
        factors = restore.index("gX_RHI_Blend_Func_Separate")
        equation = restore.index("gX_RHI_Blend_Equation_Separate")
        self.assertLess(factors, equation)
        self.assertIn("state->srcAlpha", restore)
        self.assertIn("state->equationAlpha", restore)
        migrated = ("draw.c", "gfx_pipeline.c", "bloom.c", "diffraction.c",
                    "lensflare.c", "fog_volume.c", "godray.c")
        for name in migrated:
            source = (ROOT / "src/renderer/gfx" / name).read_text()
            self.assertIn("gX_RHI_Blend_Save", source, name)
            self.assertIn("gX_RHI_Blend_Restore", source, name)
            for stale in ("GetIntegerv(gX_RHI_BLEND_SRC_RGB",
                          "Blend_Equation((gX_U32)prev",
                          "Blend_Equation((gX_U32)previous"):
                self.assertNotIn(stale, source, name)

    def test_scissor_box_round_trip(self):
        self.assertIn("gX_I32 scissorBox[4];", self.state_h)
        self.assertIn("gX_RHI_SCISSOR_BOX, s->scissorBox", self.state_c)
        self.assertIn("gX_RHI_Scissor(s->scissorBox[0]", self.state_c)
        self.assertIn("DIFF_ARRAY(scissorBox, 4", self.state_c)

    def test_polygon_mode_snapshot_is_initialized(self):
        save = self.state_c[self.state_c.index("gX_I0 gX_GL_State_Save"):
            self.state_c.index("gX_I0 gX_GL_State_Restore")]
        self.assertIn("s->polygonMode[0] = -1;", save)
        self.assertIn("s->polygonMode[1] = -1;", save)
        self.assertIn("if (s->polygonMode[1] == -1)", save)
        restore = self.state_c[self.state_c.index("gX_I0 gX_GL_State_Restore"):
            self.state_c.index("gX_I0 gX_GL_State_Push")]
        self.assertIn("gX_RHI_PolygonMode(gX_RHI_FRONT_AND_BACK", restore)

    def test_borrowed_default_not_registered(self):
        load = self.shader[self.shader.index(
            "static gX_I32 gX_RendererGFX_Shader_LoadInternal("):
            self.shader.index("gX_I32 gX_RendererGFX_Shader_Load(")]
        self.assertIn("GFX_SHADER: rejected borrowed/zero program", load)
        self.assertIn("compiled.id == gX_RHI_Shader_GetDefault()", load)
        self.assertIn("shader->loaded = false;", load)
        self.assertLess(load.index("GFX_SHADER: rejected borrowed/zero program"),
                        load.index("gX_RendererGFX_Shader_Load_Locations"))
        self.assertIn("GFX_SHADER_COLD_INTERFACE: rejected", load)
        self.assertIn(
            "gX_RendererGFX_Shader_InterfaceOk(shader, compiled, 0)", load)
        self.assertLess(
            load.index("gX_RendererGFX_Shader_InterfaceOk(shader, compiled, 0)"),
            load.index("gX_RendererGFX_Shader_Load_Locations(shader)"))
        self.assertIn("gX_Shader_Unload(compiled);", load)
        self.assertIn("gX_GL_RawRegister(shader->shader.id)", load)
        self.assertIn("if (watch && shader->shader.id > 0)", load)
        watch = self.shader[self.shader.index(
            "static gX_I0 gX_RendererGFX_Shader_Watch("):
            self.shader.index(
                "static gX_I32 gX_RendererGFX_Shader_LoadInternal(")]
        self.assertIn("gX_Shader_Compiler_Watch_Ex", watch)
        self.assertIn("shader->shader.id == gX_RHI_Shader_GetDefault()", watch)
        unload = self.shader[self.shader.index(
            "gX_I32 gX_RendererGFX_Shader_Unload"):
            self.shader.index("//update")]
        self.assertIn("shader->shader.id != gX_RHI_Shader_GetDefault()", unload)

    def test_formatted_rt_teardown_routes_through_rhi(self):
        self.assertIn("gX_Texture_RT_TrackRHI(color)", TEXTURE)
        self.assertIn("gX_Texture_RT_IsRhiOwned(rt.texture.id)", TEXTURE)
        self.assertIn(
            "gX_RHI_FBO_DeleteWithAttachments(rt.id, rt.texture.id, rt.depth.id)",
            TEXTURE)
        self.assertIn("raylib_RenderTexture_Unload(rt)", TEXTURE)
        self.assertIn("gX_RHI_FBO_DeleteWithAttachments", RHI_FBO)
        self.assertIn("GL_DRAW_FRAMEBUFFER_BINDING", RHI_FBO)
        self.assertIn("GL_READ_FRAMEBUFFER_BINDING", RHI_FBO)
        unload = TEXTURE[TEXTURE.index("gX_I0 gX_RenderTexture_Unload"):
            TEXTURE.index("gX_I0 gX_RenderTexture_Draw")]
        owned = unload.index("gX_Texture_RT_IsRhiOwned")
        untrack = unload.index("gX_Texture_RT_Untrack")
        branch = unload.index("if (rhiOwned)")
        self.assertLess(owned, untrack)
        self.assertLess(untrack, branch)
        harness = FAKE_HARNESS.read_text()
        self.assertIn("test_formatted_rt_teardown_split", harness)
        self.assertIn("test_formatted_rt_teardown_borrowed", harness)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_formatted_rt_unload", gl33)
        self.assertIn("gX_RenderTexture_Load_Format_Levels", gl33)
        self.assertIn("gX_RenderTexture_Unload(rt)", gl33)

    def test_validation_and_queries_preserve_bindings(self):
        self.assertIn("GL_TEXTURE_BINDING_2D", RHI_VALIDATE)
        self.assertIn("prevTex", RHI_VALIDATE)
        self.assertIn("g_rhiValidateStrict", RHI_VALIDATE)
        self.assertIn("gX_I1 gX_RHI_Validate_PreDraw", RHI_VALIDATE)
        self.assertIn("strict reject", RHI_VALIDATE)
        self.assertGreaterEqual(
            GL_DRAW.count("if (!gX_RHI_Validate_PreDraw"), 6)
        self.assertIn("g_rhiValidateStrict", SCENE)
        self.assertIn("gX_RHI_GetDrawFBOResolved()", RHI_VALIDATE)
        self.assertIn("gX_RHI_Debug_Init();", MAIN_LOAD)
        self.assertIn("arguments.noGlDebug", MAIN_LOAD)
        self.assertNotIn("s_dbgInit", GFX_DRAW)
        self.assertIn("gX_TexBindingPname", RHI_TEX)
        self.assertIn("known != 0 && known != (gX_U32)target", RHI_TEX)
        self.assertIn("gX_TexMaxLevels", RHI_TEX)
        self.assertIn("glGetIntegerv((GLenum)binding, &previous)", RHI_TEX)
        self.assertIn(
            "glBindTexture((GLenum)target, (GLuint)previous)", RHI_TEX)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_tex_query_preserves_binding", gl33)
        self.assertIn("test_validation_preserves_texture_binding", gl33)
        self.assertIn("test_validation_strict_rejects", gl33)
        self.assertIn("g_rhiValidateEnabled", gl33)
        self.assertIn("g_rhiValidateStrict", gl33)

    def test_debug_group_attribution(self):
        for token in ("gX_RHI_Debug_CurrentGroup", "s_debugGroupDepth",
                      "GX_RHI_DEBUG_GROUP_MAX", "group=%s",
                      "GL_DEBUG_OUTPUT_SYNCHRONOUS_ARB"):
            self.assertIn(token, RHI_DEBUG)
        self.assertNotIn("glDebugMessageControlARB", RHI_DEBUG)
        self.assertIn("gX_RHI_Debug_CurrentGroup", RHI_DEBUG_H)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_debug_group_attribution", gl33)
        self.assertIn("pass_alpha", gl33)

    def test_rhi_call_trace(self):
        for token in ("GX_GL_CALL_TRACE", "gX_RHI_Debug_CallBegin",
                      "gX_RHI_Debug_TraceFirst", "RHI_TRACE_FIRST",
                      "GX_RHI_EVENT_CALL"):
            self.assertIn(token, RHI_DEBUG)
        self.assertIn("GX_RHI_CALL_BEGIN", RHI_DEBUG_H)
        self.assertIn("GX_RHI_CALL_BEGIN(\"UseProgram\"", GL_DRAW)
        self.assertIn("GX_RHI_CALL_BEGIN(\"UniformInt\"", GL_DRAW)
        self.assertIn("GX_RHI_CALL_BEGIN(\"BindTexture\"", GL_DRAW)
        self.assertIn("BindTextureRaw", RHI_TEX)
        self.assertIn("gX_RHI_Debug_TraceInit", MAIN_LOAD)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_rhi_call_trace", gl33)
        self.assertIn("gX_RHI_Debug_TraceInit", gl33)
        self.assertIn("RHI_TRACE_FIRST", GL33_GATE.read_text())

    #[ai: idea=GX-I349] live-program fallback and trace guards without observer.
    def test_shader_program_use_cache_and_trace_guards(self):
        def take_draw(marker):
            start = GL_DRAW.index(marker)
            end = GL_DRAW.index("\n}\n", start) + 3
            return GL_DRAW[start:end]

        state_lines = (
            "static gX_U32 g_programSwitchCount = 0;",
            "static gX_U32 g_lastProgramId = 0;",
            "static gX_I1 g_programObserverEnabled = 0;",
            "static gX_I1 g_activeProgramValid = 0;",
            "static gX_U32 g_activeProgramId = 0;",
        )
        for line in state_lines:
            self.assertIn(line, GL_DRAW)
        state = "\n".join(state_lines)
        notify = take_draw("gX_I0 gX_RHI_Shader_NotifyProgramUse")
        enable = take_draw("gX_I0 gX_RHI_Shader_EnableProgramObserver")
        helper = take_draw("gX_I0 gX_RHI_Shader_Use(gX_U32 programId)")
        for token in (
                "gX_I1 transitioned = (programId != g_lastProgramId);",
                "if (transitioned)",
                "g_programSwitchCount++;",
                "if (!g_rhiValidateEnabled)",
                "if (g_programObserverEnabled && g_activeProgramValid",
                "&& g_activeProgramId == programId)",
                "else if (!g_programObserverEnabled && !transitioned)",
                "glGetIntegerv(GL_CURRENT_PROGRAM, &current);",
                "if ((gX_U32)current == programId) bind = 0;",
                "GX_RHI_CALL_BEGIN(\"UseProgram\"",
                "if (bind)",
                "glUseProgram((GLuint)programId);"):
            self.assertIn(token, helper)
        self.assertEqual(
            GL_DRAW.count("if (!s_unitraceInit || s_unitraceOn)"), 10)
        self.assertIn(
            "if (s_uniformTraceEnabled != 0)\n    {\n"
            "        gX_UniformTrace_Check(shader, location, format);\n    }",
            SHADER_WRAPPER)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_shader_program_use_cache", gl33)
        self.assertIn("RHI_SHADER_USE_CACHE: PASS", gl33)
        gate = GL33_GATE.read_text()
        self.assertIn("RHI_SHADER_USE_CACHE: PASS", gate)
        probe = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
typedef void gX_I0;
typedef _Bool gX_I1;
typedef unsigned int gX_U32;
typedef unsigned int GLuint;
typedef int GLint;
typedef unsigned int GLenum;
#define GL_CURRENT_PROGRAM 0x8B8D
static gX_I1 g_rhiValidateEnabled;
static unsigned int probeCurrent;
static int probeGlUseCalls;
static int probeQueryCalls;
static int probeCallBegin;
static int probeCallEnd;
static gX_U32 probeTracePrograms[16];
static void glUseProgram(GLuint program)
{
    probeGlUseCalls++;
    probeCurrent = program;
}
static void glGetIntegerv(GLenum pname, GLint *data)
{
    assert(pname == GL_CURRENT_PROGRAM);
    probeQueryCalls++;
    *data = (GLint)probeCurrent;
}
#define GX_RHI_CALL_BEGIN(label, a, b, c) \
    do { assert((b) == 0 && (c) == 0); \
        assert(strcmp((label), "UseProgram") == 0); \
        probeTracePrograms[probeCallBegin++] = (gX_U32)(a); } while (0)
#define GX_RHI_CALL_END() \
    do { probeCallEnd++; } while (0)
''' + state + notify + enable + helper + r'''
int main(void)
{
    int i;
    const gX_U32 expectedTrace[] = {7u, 7u, 7u, 9u, 0u, 0u, 0u, 0u, 7u};
    gX_RHI_Shader_NotifyProgramUse(99u);
    assert(g_activeProgramId == 99u && g_activeProgramValid);
    gX_RHI_Shader_EnableProgramObserver(0);
    assert(!g_programObserverEnabled && !g_activeProgramValid
        && g_activeProgramId == 0u);
    gX_RHI_Shader_Use(7u);
    assert(probeGlUseCalls == 1 && probeCurrent == 7u);
    assert(probeQueryCalls == 0 && g_programSwitchCount == 1);
    assert(g_lastProgramId == 7u);
    gX_RHI_Shader_Use(7u);
    assert(probeGlUseCalls == 1 && probeQueryCalls == 1);
    assert(g_programSwitchCount == 1);
    probeCurrent = 9u;
    gX_RHI_Shader_Use(7u);
    assert(probeGlUseCalls == 2 && probeQueryCalls == 2
        && probeCurrent == 7u);
    assert(g_programSwitchCount == 1);
    gX_RHI_Shader_Use(9u);
    assert(probeGlUseCalls == 3 && probeQueryCalls == 2
        && probeCurrent == 9u && g_programSwitchCount == 2);
    gX_RHI_Shader_Use(0u);
    assert(probeGlUseCalls == 4 && probeQueryCalls == 2
        && probeCurrent == 0u && g_programSwitchCount == 3);
    gX_RHI_Shader_Use(0u);
    assert(probeGlUseCalls == 4 && probeQueryCalls == 3);
    probeCurrent = 5u;
    gX_RHI_Shader_Use(0u);
    assert(probeGlUseCalls == 5 && probeQueryCalls == 4
        && probeCurrent == 0u);
    g_lastProgramId = 0u;
    g_programSwitchCount = 0;
    probeCurrent = 5u;
    gX_RHI_Shader_Use(0u);
    assert(probeGlUseCalls == 6 && probeQueryCalls == 5
        && probeCurrent == 0u && g_programSwitchCount == 0);
    g_rhiValidateEnabled = 1;
    g_lastProgramId = 7u;
    probeCurrent = 7u;
    gX_RHI_Shader_Use(7u);
    assert(probeGlUseCalls == 7 && probeQueryCalls == 5);
    assert(probeCurrent == 7u);
    g_rhiValidateEnabled = 0;
    assert(probeCallBegin == 9 && probeCallEnd == 9);
    for (i = 0; i < 9; i++)
        assert(probeTracePrograms[i] == expectedTrace[i]);
    puts("RHI_SHADER_USE_CACHE: PASS");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(
                prefix="gx_rhi_shader_use_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", str(path / "probe.c"),
                            "-o", str(path / "probe")], check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            self.assertIn("RHI_SHADER_USE_CACHE: PASS", result.stdout)

    #[ai: idea=GX-I349] notified observer cache skip and coherence probe.
    def test_shader_program_observer_cache_native(self):
        def take_draw(marker):
            start = GL_DRAW.index(marker)
            end = GL_DRAW.index("\n}\n", start) + 3
            return GL_DRAW[start:end]

        state_lines = (
            "static gX_U32 g_programSwitchCount = 0;",
            "static gX_U32 g_lastProgramId = 0;",
            "static gX_I1 g_programObserverEnabled = 0;",
            "static gX_I1 g_activeProgramValid = 0;",
            "static gX_U32 g_activeProgramId = 0;",
        )
        state = "\n".join(state_lines)
        notify = take_draw("gX_I0 gX_RHI_Shader_NotifyProgramUse")
        enable = take_draw("gX_I0 gX_RHI_Shader_EnableProgramObserver")
        helper = take_draw("gX_I0 gX_RHI_Shader_Use(gX_U32 programId)")
        probe = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
typedef void gX_I0;
typedef _Bool gX_I1;
typedef unsigned int gX_U32;
typedef unsigned int GLuint;
typedef int GLint;
typedef unsigned int GLenum;
#define GL_CURRENT_PROGRAM 0x8B8D
static gX_I1 g_rhiValidateEnabled;
static unsigned int probeCurrent;
static int probeGlUseCalls;
static int probeQueryCalls;
static int probeCallBegin;
static int probeCallEnd;
static gX_U32 probeTracePrograms[16];
static void glUseProgram(GLuint program)
{
    probeGlUseCalls++;
    probeCurrent = program;
}
static void glGetIntegerv(GLenum pname, GLint *data)
{
    assert(pname == GL_CURRENT_PROGRAM);
    probeQueryCalls++;
    *data = (GLint)probeCurrent;
}
#define GX_RHI_CALL_BEGIN(label, a, b, c) \
    do { assert((b) == 0 && (c) == 0); \
        assert(strcmp((label), "UseProgram") == 0); \
        probeTracePrograms[probeCallBegin++] = (gX_U32)(a); } while (0)
#define GX_RHI_CALL_END() \
    do { probeCallEnd++; } while (0)
''' + state + notify + enable + helper + r'''
int main(void)
{
    int i;
    const gX_U32 expectedTrace[] = {
        7u, 7u, 7u, 9u, 0u, 0u, 7u, 7u, 7u, 0u, 0u
    };
    assert(!g_programObserverEnabled && !g_activeProgramValid);
    gX_RHI_Shader_EnableProgramObserver(1);
    assert(g_programObserverEnabled && !g_activeProgramValid
        && g_activeProgramId == 0u);
    gX_RHI_Shader_Use(7u);
    assert(probeGlUseCalls == 1 && probeQueryCalls == 0
        && probeCurrent == 7u && g_programSwitchCount == 1);
    assert(g_activeProgramValid && g_activeProgramId == 7u);
    gX_RHI_Shader_Use(7u);
    assert(probeGlUseCalls == 1 && probeQueryCalls == 0
        && g_programSwitchCount == 1);
    probeCurrent = 9u;
    gX_RHI_Shader_NotifyProgramUse(9u);
    assert(g_activeProgramId == 9u && g_activeProgramValid);
    gX_RHI_Shader_Use(7u);
    assert(probeGlUseCalls == 2 && probeQueryCalls == 0
        && probeCurrent == 7u && g_programSwitchCount == 1);
    probeCurrent = 9u;
    gX_RHI_Shader_NotifyProgramUse(9u);
    gX_RHI_Shader_Use(9u);
    assert(probeGlUseCalls == 2 && probeQueryCalls == 0
        && probeCurrent == 9u && g_programSwitchCount == 2);
    probeCurrent = 0u;
    gX_RHI_Shader_NotifyProgramUse(0u);
    gX_RHI_Shader_Use(0u);
    assert(probeGlUseCalls == 2 && probeQueryCalls == 0
        && probeCurrent == 0u && g_programSwitchCount == 3);
    gX_RHI_Shader_Use(0u);
    assert(probeGlUseCalls == 2 && probeQueryCalls == 0
        && g_programSwitchCount == 3);
    gX_RHI_Shader_EnableProgramObserver(0);
    assert(!g_programObserverEnabled && !g_activeProgramValid
        && g_activeProgramId == 0u);
    gX_RHI_Shader_NotifyProgramUse(7u);
    assert(g_activeProgramValid && g_activeProgramId == 7u);
    g_lastProgramId = 7u;
    probeCurrent = 5u;
    gX_RHI_Shader_Use(7u);
    assert(probeGlUseCalls == 3 && probeQueryCalls == 1
        && probeCurrent == 7u && g_programSwitchCount == 3);
    gX_RHI_Shader_EnableProgramObserver(1);
    assert(g_programObserverEnabled && !g_activeProgramValid
        && g_activeProgramId == 0u);
    gX_RHI_Shader_Use(7u);
    assert(probeGlUseCalls == 4 && probeQueryCalls == 1
        && probeCurrent == 7u && g_programSwitchCount == 3);
    g_rhiValidateEnabled = 1;
    gX_RHI_Shader_Use(7u);
    assert(probeGlUseCalls == 5 && probeQueryCalls == 1
        && probeCurrent == 7u && g_programSwitchCount == 3);
    g_rhiValidateEnabled = 0;
    g_lastProgramId = 0u;
    g_programSwitchCount = 0;
    gX_RHI_Shader_Use(0u);
    assert(probeGlUseCalls == 6 && probeQueryCalls == 1
        && probeCurrent == 0u && g_programSwitchCount == 0);
    gX_RHI_Shader_Use(0u);
    assert(probeGlUseCalls == 6 && probeQueryCalls == 1
        && g_programSwitchCount == 0);
    gX_RHI_Shader_EnableProgramObserver(0);
    assert(probeCallBegin == 11 && probeCallEnd == 11);
    for (i = 0; i < 11; i++)
        assert(probeTracePrograms[i] == expectedTrace[i]);
    puts("RHI_SHADER_PROGRAM_OBSERVER: PASS");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(
                prefix="gx_rhi_shader_observer_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", str(path / "probe.c"),
                            "-o", str(path / "probe")], check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            self.assertIn("RHI_SHADER_PROGRAM_OBSERVER: PASS", result.stdout)

    #[ai: idea=GX-I349] observer registration and vendor/direct seam contract.
    def test_shader_program_observer_integration_contract(self):
        wrappers = (ROOT / "src/wrappers/wrappers.c").read_text()
        init = wrappers.index("InitWindow((gX_I32)width")
        ready = wrappers.index("if (!IsWindowReady())", init)
        callback_match = re.search(
            r"rlSetProgramUseCallback\s*\(\s*"
            r"gX_RHI_Shader_NotifyProgramUse\s*\)\s*;", wrappers[ready:])
        self.assertIsNotNone(callback_match)
        callback = ready + callback_match.start()
        enable_match = re.search(
            r"gX_RHI_Shader_EnableProgramObserver\s*\(\s*1\s*\)\s*;",
            wrappers[callback:])
        self.assertIsNotNone(enable_match)
        enable = callback + enable_match.start()
        self.assertLess(ready, callback)
        self.assertLess(callback, enable)
        unload = wrappers.index("gX_I0 gX_Backend_Unload(gX_I0)")
        close = wrappers.index("CloseWindow();", unload)
        unload_body = wrappers[unload:close]
        self.assertRegex(
            unload_body,
            r"rlSetProgramUseCallback\s*\(\s*NULL\s*\)\s*;")
        self.assertRegex(
            unload_body,
            r"gX_RHI_Shader_EnableProgramObserver\s*\(\s*0\s*\)\s*;")
        self.assertIn(
            "typedef void (*rlProgramUseCallback)(unsigned int id);", RLGL)
        self.assertIn(
            "static rlProgramUseCallback rlProgramUseObserver = NULL;", RLGL)
        self.assertIn(
            "void rlSetProgramUseCallback(rlProgramUseCallback callback)",
            RLGL)
        self.assertIn(
            "if (rlProgramUseObserver != NULL) rlProgramUseObserver(id);",
            RLGL)
        self.assertEqual(
            len(re.findall(r"\bglUseProgram\s*\(", RLGL)), 1)
        self.assertIn("static void rlUseProgram(unsigned int id)", RLGL)
        self.assertIn("rlUseProgram(RLGL.State.currentShaderId);", RLGL)
        self.assertEqual(
            len(re.findall(r"\brlUseProgram\s*\(\s*0\s*\)", RLGL)), 3)
        self.assertRegex(
            RHI_VALIDATE,
            r"glUseProgram\s*\(\s*program\s*\)\s*;\s*"
            r"gX_RHI_Shader_NotifyProgramUse\s*\(\s*program\s*\)\s*;")
        self.assertRegex(
            RHI_VALIDATE,
            r"glUseProgram\s*\(\s*\(GLuint\)\s*previous\s*\)\s*;\s*"
            r"gX_RHI_Shader_NotifyProgramUse\s*\(\s*\(gX_U32\)\s*previous"
            r"\s*\)\s*;")
        self.assertRegex(
            RHI_DEPTH_PROBE,
            r"glUseProgram\s*\(\s*Program\s*\)\s*;\s*"
            r"gX_RHI_Shader_NotifyProgramUse\s*\(\s*Program\s*\)\s*;")
        self.assertRegex(
            RHI_DEPTH_PROBE,
            r"glUseProgram\s*\(\s*Programs\[0\]\s*\)\s*;\s*"
            r"gX_RHI_Shader_NotifyProgramUse\s*\(\s*Programs\[0\]\s*\)\s*;")
        direct = {}
        for path in sorted((ROOT / "src").rglob("*")):
            if path.suffix not in (".c", ".h", ".cpp", ".cc", ".cxx",
                                   ".hpp"):
                continue
            matches = re.findall(
                r"\bglUseProgram\s*\(",
                path.read_text(errors="ignore"))
            if matches:
                direct[path.relative_to(ROOT).as_posix()] = len(matches)
        self.assertEqual(direct, {
            "src/rhi/gl_draw.c": 1,
            "src/rhi/rhi_depth_probe.c": 2,
            "src/rhi/rhi_validate.c": 2,
        })
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_shader_program_observer_cache", gl33)
        self.assertIn("RHI_SHADER_PROGRAM_OBSERVER: PASS", gl33)
        self.assertIn("test_raylib_batch_observer", gl33)
        self.assertIn("RAYLIB_BATCH_OBSERVER: PASS", gl33)
        gate = GL33_GATE.read_text()
        self.assertIn("RHI_SHADER_PROGRAM_OBSERVER: PASS", gate)
        self.assertIn("RAYLIB_BATCH_OBSERVER: PASS", gate)

    #[ai: idea=GX-I349] uniform trace guard first-use and shutdown behavior.
    def test_uniform_trace_guard_native(self):
        def take(marker):
            start = SHADER_WRAPPER.index(marker)
            end = SHADER_WRAPPER.index("\n}\n", start) + 3
            return SHADER_WRAPPER[start:end]

        state_start = SHADER_WRAPPER.index(
            "static gX_UniformTraceEntry *s_uniformTrace;")
        state_end = SHADER_WRAPPER.index(
            "static gX_I32 s_uniformTraceEnabled = -1;", state_start)
        state_end += len("static gX_I32 s_uniformTraceEnabled = -1;") + 1
        state = SHADER_WRAPPER[state_start:state_end]
        check_start = SHADER_WRAPPER.index(
            "static gX_I0 gX_UniformTrace_Check(")
        check_end = SHADER_WRAPPER.index("\n}\n", check_start) + 3
        check_impl = SHADER_WRAPPER[check_start:check_end].replace(
            "static gX_I0 gX_UniformTrace_Check(",
            "static gX_I0 gX_UniformTrace_CheckImpl(", 1)
        expected = take("static gX_U32 gX_UniformTrace_Expected(")
        compatible = take("static gX_I1 gX_UniformTrace_Compatible(")
        probe = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef void gX_I0;
typedef _Bool gX_I1;
typedef char gX_I8;
typedef int gX_I32;
typedef unsigned int gX_U32;
typedef float gX_F32;
typedef struct { gX_U32 id; } gX_Shader;
typedef struct { gX_I32 id; } Shader;
typedef struct gX_UniformTraceEntry {
    gX_U32 shader;
    gX_I32 location;
    gX_I32 size;
    gX_U32 type;
    gX_I8 name[96];
    gX_I1 valid;
} gX_UniformTraceEntry;
#define GX_UNIFORM_TRACE_CAPACITY 256
#define gX_LOG_WARNING 0
#define gX_LOG_ERROR 1
#define gX_LOG_NOTICE 2
#define GL_FLOAT 1
#define GL_FLOAT_VEC2 2
#define GL_FLOAT_VEC3 3
#define GL_FLOAT_VEC4 4
#define GL_INT 5
#define GL_INT_VEC2 6
#define GL_INT_VEC3 7
#define GL_INT_VEC4 8
#define GL_SAMPLER_2D 9
#define GL_BOOL 10
#define GL_SAMPLER_CUBE 11
#define GL_SAMPLER_2D_ARRAY 12
#define RL_SHADER_UNIFORM_FLOAT 0
#define RL_SHADER_UNIFORM_VEC2 1
#define RL_SHADER_UNIFORM_VEC3 2
#define RL_SHADER_UNIFORM_VEC4 3
#define RL_SHADER_UNIFORM_INT 4
static int probeWarnings;
static int probeErrors;
static int probeMismatchLogged;
static int probeEnabledLogged;
static int probeNotices;
static int probeChecks;
static int probeEntryCalls;
static int probeEntryValid;
static gX_UniformTraceEntry probeEntry = {7u, 0, 1, 1u, "u", 1};
static void gX_TraceLog(gX_I32 logType, const gX_I8 *text, ...)
{
    if (logType == gX_LOG_WARNING) probeWarnings++;
    else if (logType == gX_LOG_ERROR)
    {
        probeErrors++;
        if (strncmp(text, "UNIFORM_MISMATCH ", 17) == 0)
            probeMismatchLogged++;
    }
    else if (logType == gX_LOG_NOTICE)
    {
        probeNotices++;
        if (strcmp(text, "UNIFORM_TRACE: enabled") == 0)
            probeEnabledLogged++;
    }
}
''' + state + expected + compatible + r'''
static gX_UniformTraceEntry *gX_UniformTrace_Entry(gX_U32 shader,
    gX_I32 location)
{
    (void)shader;
    (void)location;
    probeEntryCalls++;
    return probeEntryValid ? &probeEntry : NULL;
}
''' + check_impl + r'''
static gX_I0 gX_UniformTrace_Check(gX_Shader shader, gX_I32 location,
    gX_I32 format)
{
    probeChecks++;
    gX_UniformTrace_CheckImpl(shader, location, format);
}
''' + take("gX_I0 gX_Shader_Trace_Shutdown(gX_I0)") + r'''
static gX_I1 gX_GL_IsRawProgram(gX_U32 programId)
{
    (void)programId;
    return 1;
}
static gX_I0 gX_RHI_Shader_Use(gX_U32 programId)
{
    (void)programId;
}
static gX_I0 gX_RHI_UniformInt(gX_I32 location, gX_I32 value)
{
    (void)location;
    (void)value;
}
static gX_I0 gX_RHI_Uniform_Float(gX_I32 location, gX_F32 value)
{
    (void)location;
    (void)value;
}
static gX_I0 gX_RHI_Uniform_Vec2(gX_I32 location, gX_F32 x, gX_F32 y)
{
    (void)location;
    (void)x;
    (void)y;
}
static gX_I0 gX_RHI_Uniform_Vec3(gX_I32 location, gX_F32 x, gX_F32 y,
    gX_F32 z)
{
    (void)location;
    (void)x;
    (void)y;
    (void)z;
}
static gX_I0 gX_RHI_UniformVec4(gX_I32 location, gX_U32 count,
    const gX_F32 *value)
{
    (void)location;
    (void)count;
    (void)value;
}
static Shader gX_Shader_ConvertToBackend(gX_Shader shader)
{
    Shader result = {(gX_I32)shader.id};
    return result;
}
static gX_I0 SetShaderValue(Shader shader, gX_I32 location, gX_I0 *ptr,
    gX_I32 format)
{
    (void)shader;
    (void)location;
    (void)ptr;
    (void)format;
}
''' + take("gX_I0 gX_Shader_SetValue(gX_Shader shader,") + r'''
int main(void)
{
    gX_Shader shader = {7u};
    gX_I32 value = 42;
    unsetenv("GX_UNIFORM_TRACE");
    assert(s_uniformTraceEnabled == -1 && s_uniformTrace == NULL);
    gX_Shader_SetValue(shader, 0, &value, RL_SHADER_UNIFORM_INT);
    assert(probeChecks == 1 && s_uniformTraceEnabled == 0);
    assert(s_uniformTrace == NULL && probeEntryCalls == 0);
    gX_Shader_SetValue(shader, 0, &value, RL_SHADER_UNIFORM_INT);
    assert(probeChecks == 1 && s_uniformTraceEnabled == 0);
    gX_Shader_Trace_Shutdown();
    assert(s_uniformTraceEnabled == -1 && s_uniformTrace == NULL);
    setenv("GX_UNIFORM_TRACE", "1", 1);
    probeEntryValid = 1;
    probeEntry.type = GL_FLOAT;
    gX_Shader_SetValue(shader, 0, &value, RL_SHADER_UNIFORM_INT);
    assert(probeChecks == 2 && s_uniformTraceEnabled == 1);
    assert(s_uniformTrace != NULL && probeNotices == 1);
    assert(probeEnabledLogged == 1);
    assert(probeEntryCalls == 1 && probeErrors == 1);
    assert(probeMismatchLogged == 1);
    gX_Shader_SetValue(shader, 0, &value, RL_SHADER_UNIFORM_INT);
    assert(probeChecks == 3 && probeEntryCalls == 2 && probeErrors == 2);
    assert(probeMismatchLogged == 2);
    gX_Shader_Trace_Shutdown();
    unsetenv("GX_UNIFORM_TRACE");
    probeEntryValid = 0;
    gX_Shader_SetValue(shader, 0, &value, RL_SHADER_UNIFORM_INT);
    assert(probeChecks == 4 && s_uniformTraceEnabled == 0);
    assert(s_uniformTrace == NULL && probeEntryCalls == 2);
    gX_Shader_SetValue(shader, 0, &value, RL_SHADER_UNIFORM_INT);
    assert(probeChecks == 4);
    puts("SHADER_TRACE_GUARD: PASS");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(
                prefix="gx_shader_trace_guard_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", str(path / "probe.c"),
                            "-o", str(path / "probe")], check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            self.assertIn("SHADER_TRACE_GUARD: PASS", result.stdout)

    #[ai: idea=GX-I349] unitrace guard first-use and enabled-wrapper behavior.
    def test_unitrace_guard_native(self):
        def take(source, marker):
            start = source.index(marker)
            end = source.index("\n}\n", start) + 3
            return source[start:end]

        state_start = GL_DRAW.index("static gX_I1 s_unitraceInit = 0;")
        state_end = GL_DRAW.index("static void Unitrace_Check(void)",
                                  state_start)
        state = GL_DRAW[state_start:state_end]
        check = take(GL_DRAW, "static void Unitrace_Check(void)")
        up = take(GL_DRAW, "static void Unitrace_Up(gX_I32 loc,").replace(
            "static void Unitrace_Up(gX_I32 loc,",
            "static void Unitrace_UpImpl(gX_I32 loc,", 1)
        wrapper = take(GL_DRAW, "gX_I0 gX_RHI_UniformInt(gX_I32 location,")
        probe = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
typedef void gX_I0;
typedef _Bool gX_I1;
typedef int gX_I32;
typedef unsigned int gX_U32;
typedef int GLint;
typedef unsigned int GLenum;
typedef int GLsizei;
#define GL_CURRENT_PROGRAM 0x8B8D
static int probeUpCalls;
static int probeQueries;
static int probeUniformCalls;
static int probeCurrent;
static void glGetIntegerv(GLenum pname, GLint *data)
{
    assert(pname == GL_CURRENT_PROGRAM);
    probeQueries++;
    *data = (GLint)probeCurrent;
}
static void glUniform1i(GLint location, GLint value)
{
    (void)location;
    (void)value;
    probeUniformCalls++;
}
''' + state + check + up + r'''
static void Unitrace_Up(gX_I32 loc, gX_U32 locCount, const char *kind)
{
    probeUpCalls++;
    Unitrace_UpImpl(loc, locCount, kind);
}
static void gX_RHI_Validate_SamplerUniformChanged(gX_I32 location,
    gX_I32 count)
{
    (void)location;
    (void)count;
}
#define GX_RHI_CALL_BEGIN(label, a, b, c) \
    do { (void)(label); (void)(a); (void)(b); (void)(c); } while (0)
#define GX_RHI_CALL_END() do { } while (0)
''' + wrapper + r'''
int main(void)
{
    unsetenv("GX_UNITRACE");
    gX_RHI_UniformInt(3, 7);
    assert(probeUpCalls == 1 && s_unitraceInit == 1
        && s_unitraceOn == 0);
    assert(probeQueries == 0 && probeUniformCalls == 1);
    gX_RHI_UniformInt(3, 8);
    assert(probeUpCalls == 1 && probeQueries == 0
        && probeUniformCalls == 2);
    s_unitraceInit = 0;
    s_unitraceOn = 0;
    probeCurrent = 9;
    setenv("GX_UNITRACE", "1", 1);
    gX_RHI_UniformInt(4, 10);
    assert(probeUpCalls == 2 && s_unitraceInit == 1
        && s_unitraceOn == 1);
    assert(probeQueries == 1 && probeUniformCalls == 3);
    gX_RHI_UniformInt(4, 11);
    assert(probeUpCalls == 3 && probeQueries == 2
        && probeUniformCalls == 4);
    gX_RHI_UniformInt(-1, 0);
    assert(probeUpCalls == 3 && probeQueries == 2
        && probeUniformCalls == 4);
    puts("RHI_UNITRACE_GUARD: PASS");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(
                prefix="gx_rhi_unitrace_guard_") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", str(path / "probe.c"),
                            "-o", str(path / "probe")], check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            self.assertIn("RHI_UNITRACE_GUARD: PASS", result.stdout)
            self.assertEqual(
                [line for line in result.stderr.splitlines()
                 if "GX_UNITRACE" in line],
                ["GX_UNITRACE up prog=9 loc=4 end=5 kind=int",
                 "GX_UNITRACE up prog=9 loc=4 end=5 kind=int"])

    def test_frame_and_pass_error_budgets(self):
        for token in ("GX_GL_ERROR_BUDGET", "RHI_BUDGET pass=%s",
                      "RHI_BUDGET frame=%llu",
                      "gX_RHI_Debug_BudgetObserveError",
                      "gX_RHI_Debug_BudgetObservePending",
                      "gX_RHI_Debug_BudgetObserveReject"):
            self.assertIn(token, RHI_DEBUG)
        self.assertIn("gX_RHI_Debug_BudgetBeginFrame", MAIN_LOOP)
        self.assertIn("gX_RHI_Debug_BudgetEndFrame", MAIN_LOOP)
        self.assertIn("gX_RHI_Debug_BudgetBeginPass", GFX_PIPELINE)
        self.assertIn("gX_RHI_Debug_BudgetEndPass", GFX_PIPELINE)
        self.assertIn("gX_RHI_Debug_BudgetInit", MAIN_LOAD)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_error_budget", gl33)
        self.assertIn("RHI_BUDGET", GL33_GATE.read_text())

    def test_structured_gl_message_ring(self):
        for token in ("GX_GL_MESSAGE_RING", "GX_GL_MESSAGE_EXPORT",
                      "gX_RHI_Debug_MessageRecord",
                      "gX_RHI_Debug_MessageExport",
                      "gX_JSON_EscapeFile", "RHI_MESSAGE export=%s"):
            self.assertIn(token, RHI_DEBUG)
        self.assertIn("gX_RHI_Debug_MessageInit", MAIN_LOAD)
        self.assertIn("gX_RHI_Debug_MessageShutdown", MAIN_UNLOAD)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_message_ring", gl33)
        self.assertIn("message-ring", GL33_GATE.read_text())

    def test_read_only_state_snapshot(self):
        for token in ("gX_RHI_Debug_CaptureState", "gX_RHI_Debug_DumpState",
                      "RHI_STATE label=%s", "GL_DRAW_FRAMEBUFFER_BINDING",
                      "GL_FRAMEBUFFER_ATTACHMENT_TEXTURE_LAYER"):
            self.assertIn(token, RHI_DEBUG)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_rhi_state_snapshot", gl33)
        self.assertIn("state snapshot drained the pending GL error", gl33)
        self.assertIn("state-snapshot", GL33_GATE.read_text())

    def test_buffer_range_and_index_validation(self):
        for token in ("gX_Buffer_ValidateRange", "GL_BUFFER_SIZE",
                      "Buffer_SubData"):
            self.assertIn(token, RHI_BUF)
        for token in ("gX_Draw_ValidateEbo", "gX_Draw_ValidateBinding",
                      "GL_MAX_UNIFORM_BUFFER_BINDINGS",
                      "GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS",
                      "RHI_VALIDATE: buffer"):
            self.assertIn(token, GL_DRAW)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_buffer_validation", gl33)
        self.assertIn("buffer-validation", GL33_GATE.read_text())

    def test_buffer_ownership_registry(self):
        for token in ("gX_RHI_Buffer_DebugDump",
                      "gX_RHI_Buffer_TrackIndexedBind",
                      "gX_RHI_Buffer_TrackImageBind",
                      "RHI_VALIDATE: buffer %u use after delete",
                      "RHI_BUFFER label=", "glIsBuffer",
                      "allowing the first bind"):
            self.assertIn(token, RHI_BUF)
        for token in ("gX_RHI_Buffer_TrackIndexedBind",
                      "gX_RHI_Buffer_TrackImageBind"):
            self.assertIn(token, GL_DRAW)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_buffer_ownership", gl33)
        self.assertIn("ownership_dump", gl33)
        self.assertIn("ownership_sentinel", gl33)
        self.assertIn("buffer-ownership", GL33_GATE.read_text())

    def test_editor_rhi_panel(self):
        self.assertIn("gfx_rhi_panel", GFX_EDITOR)
        self.assertIn("GFX_RHI_PANEL:", GFX_EDITOR)
        self.assertIn("gX_RHI_Debug_ThreadOwned", GFX_EDITOR)
        self.assertIn("gX_RHI_Debug_CaptureState(&state)", GFX_EDITOR)
        self.assertIn('gX_RHI_Buffer_DebugDump("editor")', GFX_EDITOR)
        self.assertIn(
            "#if gX_ENABLE_RENDERER == 1 && !defined(GX_LEAN_RELEASE)",
            GFX_EDITOR)
        self.assertIn('extern "C"', (ROOT / "src/rhi/rhi_buf.h").read_text())
        self.assertIn("gfx-rhi-panel", EDITOR_HOST_GATE)
        self.assertIn("GFX_RHI_PANEL:", EDITOR_HOST_GATE)

    def test_context_thread_ownership(self):
        for token in ("gX_RHI_Debug_ContextInit",
                      "gX_RHI_Debug_ThreadOwned",
                      "gX_RHI_Debug_AssertThread", "gX_Thread_IsCurrent",
                      "non-owner thread"):
            self.assertIn(token, RHI_DEBUG)
        self.assertIn('gX_RHI_Debug_ContextInit("main")', MAIN_LOAD)
        for token in ("gX_RHI_Debug_AssertThread", "Buffer_Bind",
                      "Buffer_Data"):
            self.assertIn(token, RHI_BUF)
        self.assertIn("gX_RHI_Debug_AssertThread", (ROOT / "src/rhi/rhi_tex.c").read_text())
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_thread_ownership", gl33)
        self.assertIn("foreign_thread_probe", gl33)
        self.assertIn("thread-ownership", GL33_GATE.read_text())

    # [ai: idea=GX-I301, reason="software bit in RHI hardware flags"]
    def test_capability_report_and_portability_guards(self):
        for token in ("gX_RHI_Debug_DumpCaps", "RHI_CAPS hardware gles=",
                      "hasMSTexture", "software=%d"):
            self.assertIn(token, RHI_DEBUG)
        self.assertIn("GX_DUMP_CAPS", MAIN_LOAD)
        self.assertIn('gX_RHI_Debug_DumpCaps("startup")', MAIN_LOAD)
        self.assertIn("gX_Hardware_ReportParallel()", MAIN_LOAD)
        for token in ("isGLES", "caps->hasSSBO"):
            self.assertIn(token, RHI_BUF)
        for token in ("hasCompute", "hasSSBO",
                      "glGetProgramInterfaceiv"):
            self.assertIn(token, RHI_VALIDATE)
        gl33 = GL33_MAIN.read_text()
        self.assertIn('gX_RHI_Debug_DumpCaps("fixture_caps")', gl33)
        self.assertIn("caps-report", GL33_GATE.read_text())

    def test_compute_dispatch_ownership(self):
        for token in ("gX_RHI_Validate_Compute", "RHI_VALIDATE: compute",
                      "GL_SHADER_STORAGE_BLOCK", "GL_BUFFER_DATA_SIZE",
                      "GL_SHADER_STORAGE_BUFFER_SIZE",
                      "glGetInteger64i_v", "GL_IMAGE_BINDING_NAME",
                      "g_rhiValidateCompute"):
            self.assertIn(token, RHI_VALIDATE)
        self.assertIn("GX_VALIDATE_COMPUTE", SCENE)
        for token in ("gX_RHI_Validate_Compute",):
            self.assertIn(token, GL_DRAW)
        fixture = COMPUTE_MAIN.read_text()
        self.assertIn("test_compute_ownership", fixture)
        self.assertIn("compute_small_ssbo", fixture)
        self.assertIn("values[0] == 7u", fixture)
        self.assertIn("pixel[0] == 1.0f", fixture)
        gate = COMPUTE_GATE.read_text()
        self.assertIn("has no buffer", gate)
        self.assertIn("size=4 < required=16", gate)
        self.assertIn("is unbound", gate)

    def test_gles_loader_and_context(self):
        for token in ("option(GX_GLES", 'set(OPENGL_VERSION "ES 3.0"',
                      "external/glad_gles32/src/gles2.c",
                      "external/glad_gles32/include",
                      "-include glad/gles2.h"):
            self.assertIn(token, CMAKE)
        for token in ("#include <glad/gles2.h>",
                      "GX_RHI_GL_DEBUG_AVAILABLE",
                      "GLAD_GL_ES_VERSION_3_2"):
            self.assertIn(token, RHI_GL)
        for token in ("GX_GLSL_ES", "precision highp usampler2D",
                      "#define GX_GLSL_LEGACY 0"):
            self.assertIn(token, SHADER_COMPILER)
        self.assertIn("windowed GLES is disabled", WRAPPERS)
        self.assertIn("gX_Shader_Compiler_SetESMode(1)", MAIN_LOAD)
        self.assertIn("EGL_PLATFORM_SURFACELESS_MESA", GLES_FIXTURE)
        self.assertIn("gladLoadGLES2", GLES_FIXTURE)
        self.assertIn("surfaceless", GLES_GATE)
        self.assertIn("--dev", GLES_GATE)
        self.assertIn("bwrap", GLES_GATE)
        self.assertIn("/dev/dri", GLES_FIXTURE)
        self.assertIn("rhi-gles-check", self.makefile)
        self.assertIn("[gate.rhi-gles]", self.gates)

    def test_object_label_fallbacks(self):
        self.assertIn("gX_RHI_Debug_LabelKind", RHI_DEBUG)
        self.assertIn('"gX_%s_%u"', RHI_DEBUG)
        self.assertIn("if (!label || !label[0]) return;", RHI_DEBUG)
        self.assertIn("gX_RHI_Debug_Label(fbos[i], GL_FRAMEBUFFER, NULL)",
                      RHI_FBO)
        self.assertIn("gX_RHI_Debug_Label(rbo, GL_RENDERBUFFER, NULL)",
                      RHI_FBO)
        self.assertIn("gX_RHI_Debug_Label((gX_U32)id, GL_QUERY, NULL)",
                      RHI_QUERY)
        for token in ('"%s_start"', '"%s_end"'):
            self.assertIn(token, RHI_QUERY)
        self.assertIn('"bindless_default_sampler"', RHI_BINDLESS)
        fixture = COMPUTE_MAIN.read_text()
        for token in ("test_object_labels", "glGetObjectLabel",
                      "RHI_LABELS: PASS"):
            self.assertIn(token, fixture)
        self.assertIn("RHI_LABELS: PASS", COMPUTE_GATE.read_text())

    def test_typed_nan_injection(self):
        for token in ("gX_Validate_NaNInjectUniform",
                      "gX_Validate_NaNComponents",
                      "glUniform1fv", "glUniform2fv", "glUniform3fv",
                      "glUniform4fv", "glUniformMatrix2fv",
                      "glUniformMatrix3fv", "glUniformMatrix4fv"):
            self.assertIn(token, RHI_VALIDATE)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_nan_injection_typing", gl33)
        self.assertIn("int uniform was overwritten", gl33)
        gate = GL33_GATE.read_text()
        self.assertIn("RHI_NAN_INJECT", gate)
        self.assertIn("nan-injection", gate)

    def test_sampler_target_and_format_validation(self):
        for token in ("gX_RHI_Validate_Samplers",
                      "gX_Validate_SamplerShape", "GL_TEXTURE_RED_TYPE",
                      "GL_MAX_COMBINED_TEXTURE_IMAGE_UNITS",
                      "GL_TEXTURE_BINDING_CUBE_MAP",
                      "RHI_VALIDATE: sampler", "g_rhiValidateSamplers",
                      "gX_RHI_Validate_SamplerDirty"):
            self.assertIn(token, RHI_VALIDATE)
        self.assertIn("GX_VALIDATE_SAMPLERS", SCENE)
        self.assertIn("gX_RHI_Validate_SamplerDirty", RHI_TEX)
        for token in ("gX_RHI_Validate_SamplerUniformChanged",
                      "gX_RHI_Validate_ProgramDeleted"):
            self.assertIn(token, GL_DRAW)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_sampler_validation", gl33)
        self.assertIn("sampler_float_on_uint", gl33)
        self.assertIn("sampler-validation", GL33_GATE.read_text())

    def test_mutable_mip_storage_allocates_all_levels(self):
        self.assertIn(
            "for (gX_I32 level = 0; level < levels; level++)", RHI_TEX)
        self.assertIn("level == 0 ? data : NULL", RHI_TEX)
        self.assertIn("Create2D_ImmutableLevels", RHI_TEX)
        harness = FAKE_HARNESS.read_text()
        self.assertIn("test_mutable_mip_storage", harness)
        self.assertIn("fake_gl_tex_image_level_mask", harness)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("GX_NO_IMMUTABLE_STORAGE", gl33)
        self.assertIn("test_mutable_mip_storage", gl33)
        self.assertIn("GL_TEXTURE_MAX_LEVEL", gl33)

    def test_render_target_format_labels(self):
        for token in ("gX_Texture_FormatHint",
                      "gX_PIXELFORMAT_UNCOMPRESSED_GRAYSCALE",
                      "gX_PIXELFORMAT_UNCOMPRESSED_R16",
                      "gX_PIXELFORMAT_UNCOMPRESSED_R32",
                      "gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8",
                      "gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8",
                      "gX_PIXELFORMAT_UNCOMPRESSED_R16G16B16A16",
                      "gX_PIXELFORMAT_UNCOMPRESSED_R32G32B32A32"):
            self.assertIn(token, TEXTURE)
        self.assertIn(
            "rt.texture.format = gX_Texture_FormatHint(internalFormat)",
            TEXTURE)
        self.assertIn("GX_PIXELFORMAT_DEPTH24", TEXTURE)
        gl33 = GL33_MAIN.read_text()
        self.assertIn("test_formatted_rt_format_labels", gl33)
        self.assertIn("gX_PIXELFORMAT_UNCOMPRESSED_GRAYSCALE", gl33)

    def test_fixtures_and_targets_exist(self):
        for path in (FAKE_GATE, GL33_GATE, FAKE_HARNESS, GL33_MAIN,
                     ROOT / "scripts/fixtures/rhi_fake_gl/glad.h",
                     ROOT / "scripts/fixtures/rhi_fake_gl/fake_gl.c"):
            self.assertTrue(path.is_file(), str(path))
        self.assertIn("rhi-fake-gl-check", self.makefile)
        self.assertIn("rhi-gl33-check", self.makefile)
        self.assertIn("[gate.rhi-fake-gl]", self.gates)
        self.assertIn("[gate.rhi-gl33]", self.gates)

    def test_fixture_controls(self):
        harness = FAKE_HARNESS.read_text()
        self.assertIn("fake_gl_fail_gen_fbo", harness)
        self.assertIn("fake_gl_incomplete_fbo", harness)
        self.assertIn("test_name_reuse", harness)
        self.assertIn("test_split_bind_and_blit", harness)
        self.assertIn("test_transactional_bundles", harness)
        self.assertIn("fake_gl_fail_tex_storage", harness)
        main = GL33_MAIN.read_text()
        self.assertIn("GLFW_CONTEXT_VERSION_MAJOR, 3", main)
        self.assertIn("GLFW_CONTEXT_VERSION_MINOR, 3", main)
        self.assertIn("gX_TEXTURE_FILTER_ANISOTROPIC_16X", main)
        self.assertIn("GL_FUNC_SUBTRACT", main)
        self.assertIn("GL_SCISSOR_BOX", main)
        self.assertIn("GL_TEXTURE3", main)
        self.assertIn("GL_TEXTURE_BINDING_CUBE_MAP", main)
        self.assertIn("GL_TEXTURE_BINDING_2D_ARRAY", main)
        self.assertIn("GL_SAMPLER_BINDING", main)
        self.assertIn("GL_VERTEX_ARRAY_BINDING", main)
        self.assertIn("GetBoundOnUnitTarget", harness)
        self.assertIn("gX_RHI_Tex_CreateArrayDepth", RHI_TEX)
        self.assertIn("gX_RHI_Tex_CreateMipped2D", RHI_TEX)
        self.assertIn("gX_RHI_FBO_CreateLayerDepth", RHI_FBO)
        self.assertIn("gX_RHI_DrawBuffer(gX_RHI_NONE)", RHI_FBO)
        self.assertIn("texture2D, texture3D, textureCube", self.state_h)
        self.assertIn("samplerBinding", self.state_h)
        self.assertIn("vertexArray", self.state_h)
        for token in ("gX_RHI_TEXTURE_BINDING_2D",
                      "gX_RHI_TEXTURE_BINDING_CUBE_MAP",
                      "gX_RHI_TEXTURE_BINDING_2D_ARRAY",
                      "gX_RHI_SAMPLER_BINDING", "gX_RHI_VERTEX_ARRAY_BINDING",
                      "gX_RHI_Sampler_Bind", "gX_RHI_VAO_Bind",
                      "gX_RHI_Tex_GetTarget(texCube)"):
            self.assertIn(token, self.state_c)
        self.assertIn("gX_RHI_Tex_SetUnitTarget", RHI_TEX)
        self.assertIn("GetBoundOnUnitTarget", RHI_TEX)
        self.assertIn("gX_RHI_Tex_CreateArrayDepth", UPDATE)
        self.assertIn("gX_RHI_FBO_CreateLayerDepth", UPDATE)
        self.assertIn("gX_RHI_Tex_CreateMipped2D", UPDATE)
        self.assertIn("SSR Hi-Z allocation failed", UPDATE)
        self.assertIn("CSM array allocation failed", UPDATE)


if __name__ == "__main__":
    unittest.main()
