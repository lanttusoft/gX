#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I349 slice 6 — IBL state trace hook is cached in Update_Env.
#ai: GX-I171 — source contract for the GL state round-trip, the borrowed
#   default shader and the two RHI boundary fixtures.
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
RHI_DEBUG = (ROOT / "src/rhi/rhi_debug.c").read_text()
RHI_DEBUG_H = (ROOT / "src/rhi/rhi_debug.h").read_text()
RHI_QUERY = (ROOT / "src/rhi/rhi_query.c").read_text()
RHI_BINDLESS = (ROOT / "src/rhi/rhi_bindless.c").read_text()
GL_DRAW = (ROOT / "src/rhi/gl_draw.c").read_text()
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
