/*
 *   [gX: scripts/fixtures/rhi_gl33/main.c]
 *   gX — a game engine
 *
 *   Copyright (c) 2026 lanttu, opencode
 *
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *   This file is part of gX. See LICENSE.
 */

//ai: GX-I171 — strict GL 3.3 sampler/split-FBO/state round-trip fixture.
/* Strict GL 3.3 round-trip fixture: same-object sampler transitions on a
   single live texture, target-aware 2D-array filtering, and the
   gX_GL_State save/restore contract with split FBO bindings and an
   asymmetric blend equation. Uses the engine's own RHI/wrapper symbols. */
#include <glad.h>
#include <GLFW/glfw3.h>
#include "rlgl.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <utime.h>

#include "common/types.h"
#include "common/enum.h"
#include "common/threading.h"
#include "common/shader_compiler.h"
#include "rhi/rhi.h"
#include "rhi/rhi_tex.h"
#include "rhi/rhi_fbo.h"
#include "rhi/rhi_buf.h"
#include "rhi/rhi_state.h"
#include "rhi/rhi_caps.h"
#include "rhi/rhi_enums.h"
#include "rhi/rhi_validate.h"
#include "rhi/gl_state.h"
#include "wrappers/texture.h"
#include "main.h"

static int g_failures;

#define CHECK_GL(label) do { \
    GLenum err = glGetError(); \
    EXPECT(err == GL_NO_ERROR, "%s: GL error 0x%x", label, err); \
} while (0)

#define EXPECT(cond, ...) do { \
    if (!(cond)) { \
        fprintf(stderr, "FAIL %s:%d: ", __FILE__, __LINE__); \
        fprintf(stderr, __VA_ARGS__); \
        fprintf(stderr, "\n"); \
        g_failures++; \
    } \
} while (0)

/* The fixture owns only a slice of engine state; main data stays zeroed. */
gX_MainData maindata;

static gX_I32 g_foreignOwned = -1;
static gX_I32 g_foreignAssert = -1;
//[ai: idea=GX-I349] live GL call counters for observer witnesses.
static PFNGLUSEPROGRAMPROC g_probeRealUseProgram = NULL;
static PFNGLGETINTEGERVPROC g_probeRealGetIntegerv = NULL;
static gX_I32 g_probeUseProgramCalls = 0;
static gX_I32 g_probeProgramQueries = 0;
static gX_I32 g_probeCallbackCalls = 0;

static void probe_use_program(GLuint program)
{
    g_probeUseProgramCalls++;
    g_probeRealUseProgram(program);
}

static void probe_get_integerv(GLenum pname, GLint *data)
{
    if (pname == GL_CURRENT_PROGRAM) g_probeProgramQueries++;
    g_probeRealGetIntegerv(pname, data);
}

static GLint probe_live_program(void)
{
    GLint current = -1;
    g_probeRealGetIntegerv(GL_CURRENT_PROGRAM, &current);
    return current;
}

static void probe_program_callback(unsigned int id)
{
    g_probeCallbackCalls++;
    gX_RHI_Shader_NotifyProgramUse((gX_U32)id);
}

static gX_I0 *foreign_thread_probe(gX_I0 *arg)
{
    (void)arg;
    g_foreignOwned = (gX_I32)gX_RHI_Debug_ThreadOwned();
    g_foreignAssert = (gX_I32)gX_RHI_Debug_AssertThread("foreign_thread");
    return NULL;
}

static gX_Texture make_texture(gX_U32 id, gX_I32 size, gX_I32 mipmaps)
{
    gX_Texture texture = {0};
    texture.id = id;
    texture.width = size;
    texture.height = size;
    texture.mipmaps = mipmaps;
    return texture;
}

static void test_thread_ownership(void)
{
    EXPECT(gX_RHI_Debug_ThreadOwned() == 1,
        "context did not own the main thread");
    gX_Thread thread = {0};
    EXPECT(gX_Thread_Create(&thread, foreign_thread_probe, NULL) == 0,
        "foreign ownership probe thread did not start");
    EXPECT(gX_Thread_Join(thread) == 0,
        "foreign ownership probe thread did not join");
    EXPECT(g_foreignOwned == 0,
        "foreign thread reported GL ownership");
    EXPECT(g_foreignAssert == 0,
        "foreign thread passed the GL owner assertion");
    EXPECT(gX_RHI_Debug_ThreadOwned() == 1,
        "main thread ownership was not restored");
}

static void test_sampler_transitions(gX_U32 maxAniso)
{
    gX_U32 tex = gX_RHI_Tex_Create2D_ImmutableLevels(64, 64, 5,
        GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, NULL, "sampler");
    EXPECT(tex != 0, "sampler texture creation failed");
    gX_RHI_Tex_GenMipmap(tex, GL_TEXTURE_2D);
    gX_Texture texture = make_texture(tex, 64, 5);

    gX_Texture_SetFilter(texture, gX_TEXTURE_FILTER_ANISOTROPIC_16X);
    gX_F32 wantAniso = maxAniso < 16.0f ? maxAniso : 16.0f;
    gX_I32 min = 0, mag = 0;
    gX_F32 aniso = 0.0f;
    glBindTexture(GL_TEXTURE_2D, tex);
    glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, &min);
    glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, &mag);
    GLfloat value = 0.0f;
    glGetTexParameterfv(GL_TEXTURE_2D, GL_TEXTURE_MAX_ANISOTROPY, &value);
    aniso = value;
    EXPECT(min == GL_LINEAR_MIPMAP_LINEAR, "16x min=0x%x", min);
    EXPECT(mag == GL_LINEAR, "16x mag=0x%x", mag);
    EXPECT(aniso == wantAniso, "16x aniso=%.1f want %.1f", aniso, wantAniso);
    EXPECT(glGetError() == GL_NO_ERROR, "16x sampler raised GL error");

    gX_Texture_SetFilter(texture, gX_TEXTURE_FILTER_TRILINEAR);
    glBindTexture(GL_TEXTURE_2D, tex);
    glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, &min);
    glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, &mag);
    glGetTexParameterfv(GL_TEXTURE_2D, GL_TEXTURE_MAX_ANISOTROPY, &value);
    aniso = value;
    EXPECT(min == GL_LINEAR_MIPMAP_LINEAR, "trilinear min=0x%x", min);
    EXPECT(mag == GL_LINEAR, "trilinear mag=0x%x", mag);
    EXPECT(aniso == 1.0f, "trilinear kept aniso %.1f", aniso);
    EXPECT(glGetError() == GL_NO_ERROR, "trilinear sampler raised GL error");

    gX_Texture_SetFilter(texture, gX_TEXTURE_FILTER_POINT);
    glBindTexture(GL_TEXTURE_2D, tex);
    glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, &min);
    glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, &mag);
    glGetTexParameterfv(GL_TEXTURE_2D, GL_TEXTURE_MAX_ANISOTROPY, &value);
    aniso = value;
    EXPECT(min == GL_NEAREST_MIPMAP_NEAREST, "point min=0x%x", min);
    EXPECT(mag == GL_NEAREST, "point mag=0x%x", mag);
    EXPECT(aniso == 1.0f, "point kept aniso %.1f", aniso);
    EXPECT(glGetError() == GL_NO_ERROR, "point sampler raised GL error");

    gX_U32 array = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D_ARRAY, "sampler_array");
    gX_RHI_Tex_Storage3D(array, gX_RHI_TEXTURE_2D_ARRAY, 1,
        gX_RHI_RGBA8, 32, 32, 4);
    gX_Texture arrayTexture = make_texture(array, 32, 1);
    gX_Texture_SetFilter(arrayTexture, gX_TEXTURE_FILTER_ANISOTROPIC_4X);
    gX_F32 wantArrayAniso = maxAniso < 4.0f ? maxAniso : 4.0f;
    glBindTexture(GL_TEXTURE_2D_ARRAY, array);
    glGetTexParameteriv(GL_TEXTURE_2D_ARRAY, GL_TEXTURE_MIN_FILTER, &min);
    glGetTexParameteriv(GL_TEXTURE_2D_ARRAY, GL_TEXTURE_MAG_FILTER, &mag);
    glGetTexParameterfv(GL_TEXTURE_2D_ARRAY, GL_TEXTURE_MAX_ANISOTROPY,
        &value);
    aniso = value;
    EXPECT(min == GL_LINEAR, "array min=0x%x", min);
    EXPECT(mag == GL_LINEAR, "array mag=0x%x", mag);
    EXPECT(aniso == wantArrayAniso, "array aniso=%.1f want %.1f", aniso,
        wantArrayAniso);
    EXPECT(glGetError() == GL_NO_ERROR, "array sampler raised GL error");

    gX_RHI_Tex_Delete(tex);
    gX_RHI_Tex_Delete(array);
}

static void mutate_state(void)
{
    gX_RHI_Disable(gX_RHI_BLEND);
    gX_RHI_Blend_Equation_Separate(GL_FUNC_ADD, GL_FUNC_ADD);
    gX_RHI_Blend_Func_Separate(GL_ONE, GL_ONE, GL_ONE, GL_ONE);
    gX_RHI_Disable(gX_RHI_CULL_FACE);
    gX_RHI_FrontFace(gX_RHI_CCW);
    gX_RHI_Depth_Write(1);
    gX_RHI_Depth_Func(GL_LESS);
    gX_RHI_Disable(gX_RHI_SCISSOR_TEST);
    gX_RHI_Scissor(0, 0, 1, 1);
    gX_RHI_Viewport(0, 0, 1, 1);
    gX_RHI_Color_Mask(1, 1, 1, 1);
    gX_RHI_PolygonMode(gX_RHI_FRONT_AND_BACK, GL_FILL);
    gX_RHI_Shader_Use(0);
}

static void test_state_roundtrip(void)
{
    gX_U32 colorA = gX_RHI_Tex_Create2D(32, 32, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "stateA");
    gX_U32 colorB = gX_RHI_Tex_Create2D(32, 32, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "stateB");
    gX_U32 colorC = gX_RHI_Tex_Create2D(32, 32, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "stateC");
    gX_U32 cube = gX_RHI_Tex_CreateCubemap(16, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, "stateCube");
    gX_U32 array = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D_ARRAY, "stateArray");
    gX_RHI_Tex_Storage3D(array, gX_RHI_TEXTURE_2D_ARRAY, 1, GL_RGBA8,
        16, 16, 4);
    GLuint vao = 0;
    GLuint sampler = 0;
    glGenVertexArrays(1, &vao);
    glBindVertexArray(vao);
    glGenSamplers(1, &sampler);
    glBindSampler(3, sampler);
    gX_RHI_ActiveTexture(GL_TEXTURE3);
    gX_RHI_Tex_Bind(colorA, gX_RHI_TEXTURE_2D);
    gX_RHI_Tex_Bind(cube, gX_RHI_TEXTURE_CUBE_MAP);
    gX_RHI_Tex_Bind(array, gX_RHI_TEXTURE_2D_ARRAY);
    gX_RHI_Tex_SetUnit(3, colorA, gX_RHI_TEXTURE_2D);
    gX_RHI_Tex_SetUnit(3, cube, gX_RHI_TEXTURE_CUBE_MAP);
    gX_RHI_Tex_SetUnit(3, array, gX_RHI_TEXTURE_2D_ARRAY);
    gX_RHI_VAO_Bind(vao);
    gX_RHI_Sampler_Bind(3, sampler);
    gX_RHI_FBO a = gX_RHI_FBO_Create(colorA, 0, "stateA");
    gX_RHI_FBO b = gX_RHI_FBO_Create(colorB, 0, "stateB");
    gX_RHI_FBO c = gX_RHI_FBO_Create(colorC, 0, "stateC");

    gX_RHI_BindDrawFBO(a);
    gX_RHI_BindReadFBO(b);
    gX_RHI_Enable(gX_RHI_BLEND);
    gX_RHI_Blend_Func_Separate(GL_SRC_ALPHA, GL_ONE,
        GL_ONE_MINUS_SRC_ALPHA, GL_ZERO);
    gX_RHI_Blend_Equation_Separate(GL_FUNC_SUBTRACT,
        GL_FUNC_REVERSE_SUBTRACT);
    gX_RHI_Enable(gX_RHI_CULL_FACE);
    gX_RHI_Cull_Mode(GL_FRONT);
    gX_RHI_FrontFace(gX_RHI_CW);
    gX_RHI_Enable(gX_RHI_DEPTH_TEST);
    gX_RHI_Depth_Write(0);
    gX_RHI_Depth_Func(GL_LEQUAL);
    gX_RHI_Enable(gX_RHI_SCISSOR_TEST);
    gX_RHI_Scissor(3, 5, 17, 19);
    gX_RHI_Viewport(7, 11, 123, 45);
    gX_RHI_Color_Mask(1, 0, 1, 1);
    gX_RHI_PolygonMode(gX_RHI_FRONT_AND_BACK, GL_LINE);
    gX_RHI_Shader_Use(0);

    CHECK_GL("seed");
    gX_GL_State before = {0};
    gX_GL_State_Save(&before);
    CHECK_GL("save");

    mutate_state();
    CHECK_GL("mutate");
    gX_RHI_ActiveTexture(GL_TEXTURE5);
    gX_RHI_Tex_Bind(colorB, gX_RHI_TEXTURE_2D);
    gX_RHI_Tex_Bind(0, gX_RHI_TEXTURE_CUBE_MAP);
    gX_RHI_Tex_Bind(0, gX_RHI_TEXTURE_2D_ARRAY);
    gX_RHI_VAO_Bind(0);
    gX_RHI_Sampler_Bind(5, 0);
    gX_GL_State_Restore(&before);
    CHECK_GL("restore");

    gX_GL_State after = {0};
    gX_GL_State_Save(&after);
    gX_GL_State_Diff(&before, &after, "gl33_roundtrip");

    GLint equation[2] = {0, 0};
    glGetIntegerv(GL_BLEND_EQUATION_RGB, &equation[0]);
    glGetIntegerv(GL_BLEND_EQUATION_ALPHA, &equation[1]);
    EXPECT(equation[0] == GL_FUNC_SUBTRACT,
        "blend equation RGB=0x%x want 0x%x", equation[0], GL_FUNC_SUBTRACT);
    EXPECT(equation[1] == GL_FUNC_REVERSE_SUBTRACT,
        "blend equation alpha=0x%x want 0x%x", equation[1],
        GL_FUNC_REVERSE_SUBTRACT);

    GLint factors[4] = {0, 0, 0, 0};
    glGetIntegerv(GL_BLEND_SRC_RGB, &factors[0]);
    glGetIntegerv(GL_BLEND_DST_RGB, &factors[1]);
    glGetIntegerv(GL_BLEND_SRC_ALPHA, &factors[2]);
    glGetIntegerv(GL_BLEND_DST_ALPHA, &factors[3]);
    EXPECT(factors[0] == GL_SRC_ALPHA && factors[1] == GL_ONE
        && factors[2] == GL_ONE_MINUS_SRC_ALPHA && factors[3] == GL_ZERO,
        "blend factors lost: %d %d %d %d", factors[0], factors[1],
        factors[2], factors[3]);

    GLint scissor[4] = {0, 0, 0, 0};
    glGetIntegerv(GL_SCISSOR_BOX, scissor);
    EXPECT(scissor[0] == 3 && scissor[1] == 5
        && scissor[2] == 17 && scissor[3] == 19,
        "scissor box lost: %d %d %d %d", scissor[0], scissor[1],
        scissor[2], scissor[3]);

    GLint active = 0, binding2D = 0, bindingCube = 0, bindingArray = 0;
    GLint samplerBinding = 0, vaoBinding = 0;
    glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &binding2D);
    glGetIntegerv(GL_TEXTURE_BINDING_CUBE_MAP, &bindingCube);
    glGetIntegerv(GL_TEXTURE_BINDING_2D_ARRAY, &bindingArray);
    glGetIntegerv(GL_SAMPLER_BINDING, &samplerBinding);
    glGetIntegerv(GL_VERTEX_ARRAY_BINDING, &vaoBinding);
    EXPECT(active == GL_TEXTURE3, "active texture restored as 0x%x",
        active);
    EXPECT(binding2D == (GLint)colorA && bindingCube == (GLint)cube
        && bindingArray == (GLint)array,
        "texture bindings lost: 2D=%d cube=%d array=%d",
        binding2D, bindingCube, bindingArray);
    EXPECT(samplerBinding == (GLint)sampler,
        "sampler binding restored as %d want %u", samplerBinding, sampler);
    EXPECT(vaoBinding == (GLint)vao, "VAO restored as %d want %u",
        vaoBinding, vao);
    EXPECT(gX_RHI_GetDrawFBO() == a, "draw FBO restored as %u want %u",
        gX_RHI_GetDrawFBO(), a);
    EXPECT(gX_RHI_GetReadFBO() == b, "read FBO restored as %u want %u",
        gX_RHI_GetReadFBO(), b);

    gX_GL_State_Push();
    mutate_state();
    gX_GL_State_Pop();
    glGetIntegerv(GL_BLEND_EQUATION_RGB, &equation[0]);
    EXPECT(equation[0] == GL_FUNC_SUBTRACT,
        "nested pop lost blend equation (0x%x)", equation[0]);
    EXPECT(gX_RHI_GetDrawFBO() == a && gX_RHI_GetReadFBO() == b,
        "nested pop lost split FBOs (%u/%u)", gX_RHI_GetDrawFBO(),
        gX_RHI_GetReadFBO());
    EXPECT(glGetError() == GL_NO_ERROR, "state round-trip raised GL error");

    gX_RHI_BindFBO(c);
    gX_RHI_VAO_Bind(0);
    gX_RHI_Sampler_Bind(3, 0);
    glDeleteSamplers(1, &sampler);
    glDeleteVertexArrays(1, &vao);
    gX_RHI_FBO_Delete(a);
    gX_RHI_FBO_Delete(b);
    gX_RHI_FBO_Delete(c);
    gX_RHI_Tex_Delete(colorA);
    gX_RHI_Tex_Delete(colorB);
    gX_RHI_Tex_Delete(colorC);
    gX_RHI_Tex_Delete(cube);
    gX_RHI_Tex_Delete(array);
}

//ai: GX-I215 F09 — a shared blend snapshot must preserve asymmetric RGB/alpha
//   factors and separate equations including a factor-cache hit.
static void check_blend_snapshot(const char *label, gX_U32 srcRGB, gX_U32 dstRGB,
    gX_U32 srcA, gX_U32 dstA, gX_U32 eqRGB, gX_U32 eqA, gX_I1 enabled)
{
    GLint factors[4] = {0, 0, 0, 0};
    GLint equations[2] = {0, 0};
    glGetIntegerv(GL_BLEND_SRC_RGB, &factors[0]);
    glGetIntegerv(GL_BLEND_DST_RGB, &factors[1]);
    glGetIntegerv(GL_BLEND_SRC_ALPHA, &factors[2]);
    glGetIntegerv(GL_BLEND_DST_ALPHA, &factors[3]);
    glGetIntegerv(GL_BLEND_EQUATION_RGB, &equations[0]);
    glGetIntegerv(GL_BLEND_EQUATION_ALPHA, &equations[1]);
    EXPECT((gX_U32)factors[0] == srcRGB && (gX_U32)factors[1] == dstRGB
        && (gX_U32)factors[2] == srcA && (gX_U32)factors[3] == dstA,
        "%s factors=%d/%d/%d/%d want %u/%u/%u/%u", label,
        factors[0], factors[1], factors[2], factors[3],
        srcRGB, dstRGB, srcA, dstA);
    EXPECT((gX_U32)equations[0] == eqRGB && (gX_U32)equations[1] == eqA,
        "%s equations=0x%x/0x%x want 0x%x/0x%x", label,
        equations[0], equations[1], eqRGB, eqA);
    EXPECT((glIsEnabled(GL_BLEND) == GL_TRUE) == (enabled != 0),
        "%s enabled mismatch", label);
}

static void test_blend_state_snapshot(void)
{
    gX_RHI_Enable(gX_RHI_BLEND);
    gX_RHI_Blend_Func_Separate(GL_SRC_ALPHA, GL_ONE,
        GL_ONE_MINUS_SRC_ALPHA, GL_ZERO);
    gX_RHI_Blend_Equation_Separate(GL_FUNC_SUBTRACT,
        GL_FUNC_REVERSE_SUBTRACT);
    gX_RHI_BlendState saved = {0};
    gX_RHI_Blend_Save(&saved);
    EXPECT(saved.enabled == 1 && saved.srcRGB == GL_SRC_ALPHA
        && saved.dstRGB == GL_ONE && saved.srcAlpha == GL_ONE_MINUS_SRC_ALPHA
        && saved.dstAlpha == GL_ZERO && saved.equationRGB == GL_FUNC_SUBTRACT
        && saved.equationAlpha == GL_FUNC_REVERSE_SUBTRACT,
        "snapshot fields did not capture asymmetric blend state");
    gX_RHI_Blend_Func_Separate(GL_ONE, GL_ONE, GL_ONE, GL_ONE);
    gX_RHI_Blend_Func_Separate(GL_SRC_ALPHA, GL_ONE,
        GL_ONE_MINUS_SRC_ALPHA, GL_ZERO);
    gX_RHI_Disable(gX_RHI_BLEND);
    gX_RHI_Blend_Restore(&saved);
    check_blend_snapshot("enabled-cache", GL_SRC_ALPHA, GL_ONE,
        GL_ONE_MINUS_SRC_ALPHA, GL_ZERO, GL_FUNC_SUBTRACT,
        GL_FUNC_REVERSE_SUBTRACT, 1);

    gX_RHI_Disable(gX_RHI_BLEND);
    gX_RHI_Blend_Func_Separate(GL_ONE, GL_ZERO, GL_ZERO, GL_ONE);
    gX_RHI_Blend_Equation_Separate(GL_FUNC_SUBTRACT,
        GL_FUNC_REVERSE_SUBTRACT);
    gX_RHI_BlendState disabled = {0};
    gX_RHI_Blend_Save(&disabled);
    gX_RHI_Enable(gX_RHI_BLEND);
    gX_RHI_Blend_Func_Separate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA,
        GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA);
    gX_RHI_Blend_Equation_Separate(GL_FUNC_ADD, GL_FUNC_ADD);
    gX_RHI_Blend_Restore(&disabled);
    check_blend_snapshot("disabled", GL_ONE, GL_ZERO, GL_ZERO, GL_ONE,
        GL_FUNC_SUBTRACT, GL_FUNC_REVERSE_SUBTRACT, 0);
    EXPECT(glGetError() == GL_NO_ERROR,
        "blend snapshot round-trip raised GL error");
    printf("BLEND_STATE_ROUNDTRIP: PASS inclusive cache-hit\n");
    gX_RHI_Disable(gX_RHI_BLEND);
    gX_RHI_Blend_Func_Separate(GL_ONE, GL_ZERO, GL_ONE, GL_ZERO);
    gX_RHI_Blend_Equation_Separate(GL_FUNC_ADD, GL_FUNC_ADD);
}

static void test_formatted_rt_unload(void)
{
    gX_U32 guardColor = gX_RHI_Tex_Create2D_Immutable(32, 32,
        gX_RHI_RGBA8, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, NULL, "rt_guard");
    gX_RHI_FBO guard = gX_RHI_FBO_Create(guardColor, 0, "rt_guard");
    gX_RenderTexture rt = gX_RenderTexture_Load_Format_Levels(32, 32, 1,
        gX_RHI_RGBA8, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, 1, "formatted_rt");
    EXPECT(guardColor && guard && rt.id && rt.texture.id && rt.depth.id,
        "formatted RT fixture creation failed (fbo=%u color=%u depth=%u)",
        rt.id, rt.texture.id, rt.depth.id);

    gX_RHI_Tex_SetUnitTarget(4, rt.texture.id, gX_RHI_TEXTURE_2D);
    gX_RHI_Tex_SetUnitTarget(5, rt.depth.id, gX_RHI_TEXTURE_2D);
    gX_RHI_BindDrawFBO(rt.id);
    gX_RHI_BindReadFBO(guard);
    gX_RenderTexture_Unload(rt);

    EXPECT(gX_RHI_Tex_GetTarget(rt.texture.id) == 0,
        "formatted RT color stayed registered");
    EXPECT(gX_RHI_Tex_GetTarget(rt.depth.id) == 0,
        "formatted RT depth stayed registered");
    EXPECT(gX_RHI_Tex_GetBoundOnUnitTarget(4, gX_RHI_TEXTURE_2D) == 0,
        "formatted RT color stayed on unit 4");
    EXPECT(gX_RHI_Tex_GetBoundOnUnitTarget(5, gX_RHI_TEXTURE_2D) == 0,
        "formatted RT depth stayed on unit 5");

    GLint draw = -1, read = -1;
    glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw);
    glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read);
    EXPECT(draw == 0, "formatted RT draw binding stayed %d", (int)draw);
    EXPECT(read == (GLint)guard, "formatted RT read binding lost (%d vs %u)",
        (int)read, guard);
    EXPECT(gX_RHI_GetDrawFBO() == 0 && gX_RHI_GetReadFBO() == guard,
        "formatted RT split cache not restored (%u/%u vs 0/%u)",
        gX_RHI_GetDrawFBO(), gX_RHI_GetReadFBO(), guard);
    gX_RHI_BindFBO(guard);
    EXPECT(gX_RHI_FBO_IsComplete(), "formatted RT guard became incomplete");
    EXPECT(glGetError() == GL_NO_ERROR,
        "formatted RT unload raised a GL error");
    gX_RHI_FBO_Delete(guard);
    gX_RHI_Tex_Delete(guardColor);
}

static void test_mutable_mip_storage(void)
{
    setenv("GX_NO_IMMUTABLE_STORAGE", "1", 1);
    gX_U32 tex = gX_RHI_Tex_Create2D_ImmutableLevels(32, 32, 5,
        gX_RHI_RGBA8, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, NULL,
        "mutable_mips");
    unsetenv("GX_NO_IMMUTABLE_STORAGE");
    EXPECT(tex != 0, "mutable mipped texture creation failed");

    glBindTexture(GL_TEXTURE_2D, tex);
    GLint maxLevel = 0, levelWidth = 0, minFilter = 0;
    glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MAX_LEVEL, &maxLevel);
    glGetTexLevelParameteriv(GL_TEXTURE_2D, 4, GL_TEXTURE_WIDTH,
        &levelWidth);
    EXPECT(maxLevel == 4, "mutable MAX_LEVEL is %d, want 4", maxLevel);
    EXPECT(levelWidth == 2, "mutable level 4 width is %d, want 2",
        levelWidth);

    gX_Texture texture = make_texture(tex, 32, 5);
    gX_Texture_SetFilter(texture, gX_TEXTURE_FILTER_TRILINEAR);
    glBindTexture(GL_TEXTURE_2D, tex);
    glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, &minFilter);
    EXPECT(minFilter == GL_LINEAR_MIPMAP_LINEAR,
        "mutable trilinear min filter is 0x%x", minFilter);
    EXPECT(glGetError() == GL_NO_ERROR,
        "mutable mip storage raised a GL error");
    gX_RHI_Tex_Delete(tex);
}

static void test_formatted_rt_format_labels(void)
{
    typedef struct {
        gX_I32 internal;
        gX_I32 format;
        gX_I32 type;
        gX_I32 expected;
        const gX_I8 *name;
    } LabelCase;
    const LabelCase cases[] = {
        {gX_RHI_R8, gX_RHI_RED, gX_RHI_UNSIGNED_BYTE,
            gX_PIXELFORMAT_UNCOMPRESSED_GRAYSCALE, "label_r8"},
        {gX_RHI_R16F, gX_RHI_RED, gX_RHI_HALF_FLOAT,
            gX_PIXELFORMAT_UNCOMPRESSED_R16, "label_r16f"},
        {gX_RHI_R32F, gX_RHI_RED, gX_RHI_FLOAT,
            gX_PIXELFORMAT_UNCOMPRESSED_R32, "label_r32f"},
        {gX_RHI_RGB8, gX_RHI_RGB, gX_RHI_UNSIGNED_BYTE,
            gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8, "label_rgb8"},
        {gX_RHI_RGBA8, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE,
            gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8, "label_rgba8"},
        {gX_RHI_SRGB8_ALPHA8, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE,
            gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8, "label_srgb8"},
        {gX_RHI_RG16F, gX_RHI_RG, gX_RHI_HALF_FLOAT,
            gX_PIXELFORMAT_UNCOMPRESSED_R16G16B16A16, "label_rg16f"},
        {gX_RHI_R11G11B10F, gX_RHI_RGB, gX_RHI_FLOAT,
            gX_PIXELFORMAT_UNCOMPRESSED_R16G16B16A16, "label_r11g11b10f"},
        {gX_RHI_RGB10_A2, gX_RHI_RGBA, gX_RHI_UNSIGNED_INT,
            gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8, "label_rgb10a2"},
        {gX_RHI_RGB16F, gX_RHI_RGB, gX_RHI_HALF_FLOAT,
            gX_PIXELFORMAT_UNCOMPRESSED_R16G16B16, "label_rgb16f"},
        {gX_RHI_RGBA16F, gX_RHI_RGBA, gX_RHI_HALF_FLOAT,
            gX_PIXELFORMAT_UNCOMPRESSED_R16G16B16A16, "label_rgba16f"},
        {gX_RHI_RGBA32F, gX_RHI_RGBA, gX_RHI_FLOAT,
            gX_PIXELFORMAT_UNCOMPRESSED_R32G32B32A32, "label_rgba32f"},
    };
    for (gX_U32 i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        const LabelCase *c = &cases[i];
        gX_RenderTexture rt = gX_RenderTexture_Load_Format_Levels(
            16, 16, 1, c->internal, c->format, c->type, 0, c->name);
        EXPECT(rt.id && rt.texture.id, "%s creation failed", c->name);
        EXPECT(rt.texture.format == c->expected,
            "%s format hint %d, want %d", c->name, rt.texture.format,
            c->expected);
        gX_RenderTexture_Unload(rt);
    }
    EXPECT(glGetError() == GL_NO_ERROR,
        "format-label targets raised a GL error");
}

static gX_U32 make_strict_test_program(void)
{
    static const char *vert =
        "#version 330\n"
        "layout(location = 0) in vec3 vertexPosition;\n"
        "void main() { gl_Position = vec4(vertexPosition, 1.0); }\n";
    static const char *frag =
        "#version 330\n"
        "out vec4 fragColor;\n"
        "void main() { fragColor = vec4(1.0); }\n";
    gX_I8 error[512] = {0};
    return gX_RHI_Shader_Compile((const gX_I8 *)vert, NULL,
        (const gX_I8 *)frag, "strict_test", error, sizeof(error));
}

static gX_U32 make_sampler_test_program(void)
{
    static const char *vert =
        "#version 330\n"
        "layout(location = 0) in vec3 vertexPosition;\n"
        "void main() { gl_Position = vec4(vertexPosition, 1.0); }\n";
    static const char *frag =
        "#version 330\n"
        "uniform sampler2D texFloat;\n"
        "uniform usampler2D texUint;\n"
        "uniform samplerCube texCube;\n"
        "uniform sampler2DShadow texShadow;\n"
        "out vec4 fragColor;\n"
        "void main() {\n"
        "    vec4 a = texture(texFloat, vec2(0.5));\n"
        "    uvec4 b = texture(texUint, vec2(0.5));\n"
        "    vec4 c = texture(texCube, vec3(0.0, 0.0, 1.0));\n"
        "    float d = texture(texShadow, vec3(0.5));\n"
        "    fragColor = a + vec4(b) + c + vec4(d);\n"
        "}\n";
    gX_I8 error[512] = {0};
    return gX_RHI_Shader_Compile((const gX_I8 *)vert, NULL,
        (const gX_I8 *)frag, "sampler_test", error, sizeof(error));
}

static gX_U32 make_nan_test_program(void)
{
    static const char *vert =
        "#version 330\n"
        "layout(location = 0) in vec3 vertexPosition;\n"
        "void main() { gl_Position = vec4(vertexPosition, 1.0); }\n";
    static const char *frag =
        "#version 330\n"
        "uniform float f;\n"
        "uniform vec2 v2;\n"
        "uniform vec3 v3;\n"
        "uniform vec4 v4;\n"
        "uniform mat4 m4;\n"
        "uniform float arr[3];\n"
        "uniform int i;\n"
        "out vec4 fragColor;\n"
        "void main() {\n"
        "    float s = f + v2.x + v3.x + v4.x + m4[0][0]\n"
        "        + arr[0] + arr[1] + arr[2] + float(i);\n"
        "    fragColor = vec4(s);\n"
        "}\n";
    gX_I8 error[512] = {0};
    return gX_RHI_Shader_Compile((const gX_I8 *)vert, NULL,
        (const gX_I8 *)frag, "nan_test", error, sizeof(error));
}

static void test_nan_injection_typing(void)
{
    gX_U32 program = make_nan_test_program();
    EXPECT(program != 0, "NaN injection fixture program failed");
    g_rhiValidateEnabled = 1;
    gX_RHI_Shader_Use(program);
    gX_I32 locF = gX_RHI_GetUniformLocation(program, "f");
    gX_I32 locV2 = gX_RHI_GetUniformLocation(program, "v2");
    gX_I32 locV3 = gX_RHI_GetUniformLocation(program, "v3");
    gX_I32 locV4 = gX_RHI_GetUniformLocation(program, "v4");
    gX_I32 locM4 = gX_RHI_GetUniformLocation(program, "m4");
    gX_I32 locArr = gX_RHI_GetUniformLocation(program, "arr");
    gX_I32 locI = gX_RHI_GetUniformLocation(program, "i");
    EXPECT(locF >= 0 && locV2 >= 0 && locV3 >= 0 && locV4 >= 0
        && locM4 >= 0 && locArr >= 0 && locI >= 0,
        "NaN injection uniform lookup failed");
    gX_RHI_Uniform_Float(locF, 1.0f);
    gX_RHI_Uniform_Vec2(locV2, 1.0f, 2.0f);
    gX_RHI_Uniform_Vec3(locV3, 1.0f, 2.0f, 3.0f);
    gX_F32 v4[4] = {1.0f, 2.0f, 3.0f, 4.0f};
    gX_RHI_UniformVec4(locV4, 1, v4);
    gX_F32 m4[16] = {1.0f, 0.0f, 0.0f, 0.0f,
        0.0f, 1.0f, 0.0f, 0.0f,
        0.0f, 0.0f, 1.0f, 0.0f,
        0.0f, 0.0f, 0.0f, 1.0f};
    gX_RHI_UniformMatrix(locM4, 1, 0, m4);
    gX_F32 arr[3] = {1.0f, 2.0f, 3.0f};
    gX_RHI_Uniform_FloatArray(locArr, 3, arr);
    gX_RHI_UniformInt(locI, 7);
    EXPECT(glGetError() == GL_NO_ERROR,
        "NaN injection setup raised a GL error");

    gX_RHI_Shader_Use(0);
    gX_RHI_Validate_InjectNaN(program);
    GLint current = -1;
    glGetIntegerv(GL_CURRENT_PROGRAM, &current);
    EXPECT(current == 0,
        "NaN injection did not restore the previous program");
    gX_RHI_Shader_Use(program);
    gX_F32 f = 0.0f;
    glGetUniformfv(program, locF, &f);
    EXPECT(isnan(f), "scalar float was not injected");
    gX_F32 v2[2] = {0};
    glGetUniformfv(program, locV2, v2);
    EXPECT(isnan(v2[0]) && isnan(v2[1]), "vec2 was not fully injected");
    gX_F32 v3[3] = {0};
    glGetUniformfv(program, locV3, v3);
    EXPECT(isnan(v3[0]) && isnan(v3[1]) && isnan(v3[2]),
        "vec3 was not fully injected");
    gX_F32 readV4[4] = {0};
    glGetUniformfv(program, locV4, readV4);
    EXPECT(isnan(readV4[0]) && isnan(readV4[1]) && isnan(readV4[2])
        && isnan(readV4[3]), "vec4 was not fully injected");
    gX_F32 readM4[16] = {0};
    glGetUniformfv(program, locM4, readM4);
    gX_I1 matrixNaN = 1;
    for (gX_I32 i = 0; i < 16; i++) {
        if (!isnan(readM4[i])) matrixNaN = 0;
    }
    EXPECT(matrixNaN, "mat4 was not fully injected");
    gX_F32 readArr[3] = {0};
    for (gX_I32 i = 0; i < 3; i++) {
        glGetUniformfv(program, locArr + i, &readArr[i]);
    }
    EXPECT(isnan(readArr[0]) && isnan(readArr[1]) && isnan(readArr[2]),
        "float array was not fully injected (%g/%g/%g)",
        readArr[0], readArr[1], readArr[2]);
    gX_I32 intValue = 0;
    glGetUniformiv(program, locI, &intValue);
    EXPECT(intValue == 7, "int uniform was overwritten by NaN injection");
    EXPECT(glGetError() == GL_NO_ERROR,
        "NaN injection raised a GL error");
    gX_RHI_Shader_Use(0);
    gX_RHI_Shader_Delete(program);
    g_rhiValidateEnabled = 0;
}

//[ai: idea=GX-I349] live GL program-use cache, desync recovery and reset witness.
static void test_shader_program_use_cache(void)
{
    gX_U32 program = make_nan_test_program();
    gX_U32 expectedIds[7] = {0u, 0u, 0u, 0u, 0u, 0u, 0u};
    GLint current = -1;
    gX_U32 i;
    EXPECT(program != 0, "shader-use cache fixture program failed");
    setenv("GX_GL_CALL_TRACE", "1", 1);
    gX_RHI_Debug_TraceInit();
    gX_RHI_EventLog_Clear();
    gX_RHI_ResetAllCounters();
    gX_RHI_Shader_Use(program);
    glGetIntegerv(GL_CURRENT_PROGRAM, &current);
    EXPECT((gX_U32)current == program,
        "shader-use cache did not bind program");
    gX_RHI_Shader_Use(program);
    glGetIntegerv(GL_CURRENT_PROGRAM, &current);
    EXPECT((gX_U32)current == program,
        "shader-use cache lost repeated program");
    glUseProgram(0);
    gX_RHI_Shader_Use(program);
    glGetIntegerv(GL_CURRENT_PROGRAM, &current);
    EXPECT((gX_U32)current == program,
        "shader-use cache did not recover external program change");
    gX_RHI_Shader_Use(0);
    glGetIntegerv(GL_CURRENT_PROGRAM, &current);
    EXPECT(current == 0, "shader-use cache did not bind zero program");
    gX_RHI_Shader_Use(0);
    glGetIntegerv(GL_CURRENT_PROGRAM, &current);
    EXPECT(current == 0,
        "shader-use cache repeated zero bind failed");
    EXPECT(gX_RHI_GetAndResetProgramSwitches() == 2,
        "shader-use cache changed switch count");
    gX_RHI_Shader_Use(program);
    gX_RHI_ResetAllCounters();
    gX_RHI_Shader_Use(0);
    glGetIntegerv(GL_CURRENT_PROGRAM, &current);
    EXPECT(current == 0,
        "shader-use cache did not clear before counter reset bind");
    EXPECT(gX_RHI_GetAndResetProgramSwitches() == 0,
        "shader-use cache changed reset switch count");
    EXPECT(gX_RHI_EventLog_Count() == 7,
        "shader-use cache emitted %u trace events, want 7",
        (unsigned)gX_RHI_EventLog_Count());
    if (gX_RHI_EventLog_Count() == 7)
    {
        expectedIds[0] = program;
        expectedIds[1] = program;
        expectedIds[2] = program;
        expectedIds[5] = program;
        for (i = 0; i < 7; i++)
        {
            const gX_RHI_Event *event = gX_RHI_EventLog_At(i);
            EXPECT(event && event->type == GX_RHI_EVENT_CALL
                && strcmp(event->label, "UseProgram") == 0
                && event->id0 == expectedIds[i]
                && event->id1 == 0 && event->id2 == 0,
                "shader-use cache trace event %u mismatch", (unsigned)i);
        }
    }
    unsetenv("GX_GL_CALL_TRACE");
    gX_RHI_Debug_TraceInit();
    gX_RHI_EventLog_Clear();
    EXPECT(glGetError() == GL_NO_ERROR,
        "shader-use cache raised a GL error");
    gX_RHI_Shader_Delete(program);
    puts("RHI_SHADER_USE_CACHE: PASS");
}

//[ai: idea=GX-I349] live observer cache, raylib notification and query witness.
static void test_shader_program_observer_cache(void)
{
    gX_U32 program = make_nan_test_program();
    EXPECT(program != 0, "shader observer fixture program failed");
    if (program == 0) return;
    gX_RHI_Shader_EnableProgramObserver(0);
    rlSetProgramUseCallback(NULL);
    gX_RHI_ResetAllCounters();
    g_rhiValidateEnabled = 0;
    g_probeUseProgramCalls = 0;
    g_probeProgramQueries = 0;
    g_probeRealUseProgram = glad_glUseProgram;
    g_probeRealGetIntegerv = glad_glGetIntegerv;
    EXPECT(g_probeRealUseProgram != NULL && g_probeRealGetIntegerv != NULL,
        "shader observer fixture missed GL entry points");
    if (g_probeRealUseProgram == NULL || g_probeRealGetIntegerv == NULL)
    {
        gX_RHI_Shader_Delete(program);
        return;
    }
    glad_glUseProgram = probe_use_program;
    glad_glGetIntegerv = probe_get_integerv;
    rlSetProgramUseCallback(gX_RHI_Shader_NotifyProgramUse);
    gX_RHI_Shader_EnableProgramObserver(1);

    gX_RHI_Shader_Use(program);
    EXPECT(g_probeUseProgramCalls == 1 && g_probeProgramQueries == 0
        && probe_live_program() == (GLint)program,
        "shader observer did not bind unknown active program");
    gX_RHI_Shader_Use(program);
    EXPECT(g_probeUseProgramCalls == 1 && g_probeProgramQueries == 0
        && probe_live_program() == (GLint)program,
        "shader observer repeated bind queried or rebound");

    rlEnableShader(0);
    EXPECT(g_probeUseProgramCalls == 2 && g_probeProgramQueries == 0
        && probe_live_program() == 0,
        "raylib shader disable did not reach GL");
    gX_RHI_Shader_Use(0);
    EXPECT(g_probeUseProgramCalls == 2 && g_probeProgramQueries == 0
        && probe_live_program() == 0,
        "raylib shader notification did not update program cache");
    rlEnableShader(program);
    EXPECT(g_probeUseProgramCalls == 3 && g_probeProgramQueries == 0
        && probe_live_program() == (GLint)program,
        "raylib shader enable did not reach GL");
    gX_RHI_Shader_Use(program);
    EXPECT(g_probeUseProgramCalls == 3 && g_probeProgramQueries == 0
        && probe_live_program() == (GLint)program,
        "raylib enabled program was rebound without query");
    rlDisableShader();
    EXPECT(g_probeUseProgramCalls == 4 && g_probeProgramQueries == 0
        && probe_live_program() == 0,
        "raylib shader disable did not unbind");
    gX_RHI_Shader_Use(0);
    gX_RHI_Shader_Use(0);
    EXPECT(g_probeUseProgramCalls == 4 && g_probeProgramQueries == 0
        && probe_live_program() == 0,
        "raylib zero notification was queried or rebound");
    EXPECT(gX_RHI_GetAndResetProgramSwitches() == 4,
        "shader observer changed switch count");

    gX_RHI_Shader_Use(program);
    gX_RHI_ResetAllCounters();
    gX_RHI_Shader_Use(0);
    EXPECT(g_probeUseProgramCalls == 6 && g_probeProgramQueries == 0
        && probe_live_program() == 0,
        "shader observer reset did not bind zero without query");
    EXPECT(gX_RHI_GetAndResetProgramSwitches() == 0,
        "shader observer changed reset switch count");

    gX_RHI_Shader_Use(program);
    g_rhiValidateEnabled = 1;
    gX_RHI_Shader_Use(program);
    EXPECT(g_probeUseProgramCalls == 8 && g_probeProgramQueries == 0
        && probe_live_program() == (GLint)program,
        "shader observer changed validation-enabled unconditional bind");
    g_rhiValidateEnabled = 0;

    gX_RHI_Shader_EnableProgramObserver(0);
    gX_RHI_Shader_Use(program);
    EXPECT(g_probeUseProgramCalls == 8 && g_probeProgramQueries == 1
        && probe_live_program() == (GLint)program,
        "shader observer disable did not restore live query");
    glUseProgram(0);
    gX_RHI_Shader_Use(program);
    EXPECT(g_probeUseProgramCalls == 10 && g_probeProgramQueries == 2
        && probe_live_program() == (GLint)program,
        "shader observer fallback did not repair external desync");

    rlSetProgramUseCallback(NULL);
    gX_RHI_Shader_EnableProgramObserver(0);
    glad_glUseProgram = g_probeRealUseProgram;
    glad_glGetIntegerv = g_probeRealGetIntegerv;
    g_probeRealUseProgram = NULL;
    g_probeRealGetIntegerv = NULL;
    gX_RHI_Shader_Use(0);
    EXPECT(glGetError() == GL_NO_ERROR,
        "shader observer raised a GL error");
    gX_RHI_Shader_Delete(program);
    puts("RHI_SHADER_PROGRAM_OBSERVER: PASS");
}

//[ai: idea=GX-I349] live raylib batch bind/unbind and callback removal witness.
static void test_raylib_batch_observer(void)
{
    gX_RHI_Shader_EnableProgramObserver(0);
    rlSetProgramUseCallback(NULL);
    g_probeUseProgramCalls = 0;
    g_probeProgramQueries = 0;
    g_probeCallbackCalls = 0;
    rlLoadExtensions((void *)glfwGetProcAddress);
    g_probeRealUseProgram = glad_glUseProgram;
    g_probeRealGetIntegerv = glad_glGetIntegerv;
    EXPECT(g_probeRealUseProgram != NULL && g_probeRealGetIntegerv != NULL,
        "raylib batch observer fixture missed GL entry points");
    if (g_probeRealUseProgram == NULL || g_probeRealGetIntegerv == NULL)
        return;
    glad_glUseProgram = probe_use_program;
    glad_glGetIntegerv = probe_get_integerv;
    while (glGetError() != GL_NO_ERROR)
    {
    }
    rlSetProgramUseCallback(probe_program_callback);
    gX_RHI_Shader_EnableProgramObserver(1);
    rlglInit(64, 64);
    EXPECT(rlGetShaderIdDefault() != 0,
        "raylib batch default shader missing");
    g_probeUseProgramCalls = 0;
    g_probeProgramQueries = 0;
    g_probeCallbackCalls = 0;
    rlBegin(RL_TRIANGLES);
    rlColor4ub(255, 255, 255, 255);
    rlVertex3f(-1.0f, -1.0f, 0.0f);
    rlVertex3f(1.0f, -1.0f, 0.0f);
    rlVertex3f(0.0f, 1.0f, 0.0f);
    rlEnd();
    rlDrawRenderBatchActive();
    EXPECT(g_probeUseProgramCalls == 2 && g_probeProgramQueries == 0
        && g_probeCallbackCalls == 2 && probe_live_program() == 0,
        "raylib batch flush bind/unbind notification changed");
    gX_RHI_Shader_Use(0);
    EXPECT(g_probeUseProgramCalls == 2 && g_probeProgramQueries == 0
        && probe_live_program() == 0,
        "post-batch RHI program request did not use notified zero cache");
    rlSetProgramUseCallback(NULL);
    g_probeCallbackCalls = 0;
    rlDisableShader();
    EXPECT(g_probeUseProgramCalls == 3 && g_probeProgramQueries == 0
        && g_probeCallbackCalls == 0 && probe_live_program() == 0,
        "raylib callback removal did not stop notifications");
    gX_RHI_Shader_EnableProgramObserver(0);
    glad_glUseProgram = g_probeRealUseProgram;
    glad_glGetIntegerv = g_probeRealGetIntegerv;
    g_probeRealUseProgram = NULL;
    g_probeRealGetIntegerv = NULL;
    rlglClose();
    EXPECT(glGetError() == GL_NO_ERROR,
        "raylib batch observer raised a GL error");
    puts("RAYLIB_BATCH_OBSERVER: PASS");
}

static void test_sampler_validation(void)
{
    gX_U32 rgba = gX_RHI_Tex_Create2D_Immutable(4, 4, GL_RGBA8,
        GL_RGBA, GL_UNSIGNED_BYTE, NULL, "sampler_rgba");
    gX_U32 rui = gX_RHI_Tex_Create2D_Immutable(4, 4, GL_R32UI,
        GL_RED_INTEGER, GL_UNSIGNED_INT, NULL, "sampler_r32ui");
    gX_U32 cube = gX_RHI_Tex_CreateCubemap(4, GL_RGBA8,
        GL_RGBA, GL_UNSIGNED_BYTE, "sampler_cube");
    gX_U32 depth = gX_RHI_Tex_Create2D_Immutable(4, 4,
        GL_DEPTH_COMPONENT24, GL_DEPTH_COMPONENT, GL_UNSIGNED_INT, NULL,
        "sampler_depth");
    gX_U32 program = make_sampler_test_program();
    EXPECT(rgba && rui && cube && depth && program,
        "sampler validation fixture creation failed");
    gX_RHI_Tex_BindCubemapOnUnit(0, 0);
    gX_RHI_Tex_BindOnUnit(rgba, 0);
    gX_RHI_Tex_BindOnUnit(rui, 1);
    gX_RHI_Tex_BindOnUnit(cube, 2);
    gX_RHI_Tex_BindOnUnit(depth, 3);
    gX_RHI_Shader_Use(program);
    gX_I32 locFloat = gX_RHI_GetUniformLocation(program, "texFloat");
    gX_I32 locUint = gX_RHI_GetUniformLocation(program, "texUint");
    gX_I32 locCube = gX_RHI_GetUniformLocation(program, "texCube");
    gX_I32 locShadow = gX_RHI_GetUniformLocation(program, "texShadow");
    EXPECT(locFloat >= 0 && locUint >= 0 && locCube >= 0 && locShadow >= 0,
        "sampler validation uniform lookup failed");
    gX_RHI_UniformInt(locFloat, 0);
    gX_RHI_UniformInt(locUint, 1);
    gX_RHI_UniformInt(locCube, 2);
    gX_RHI_UniformInt(locShadow, 3);
    g_rhiValidateEnabled = 1;
    g_rhiValidateSamplers = 1;
    g_rhiValidateStrict = 0;
    gX_RHI_ActiveTexture(GL_TEXTURE7);
    EXPECT(gX_RHI_Validate_Samplers("sampler_good") == 1,
        "sampler validation rejected a matching target/format set");
    GLint active = 0;
    glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
    EXPECT(active == GL_TEXTURE7,
        "sampler validation did not restore the active texture unit");
    gX_RHI_UniformInt(locFloat, 1);
    EXPECT(gX_RHI_Validate_Samplers("sampler_float_on_uint") == 0,
        "float sampler on an integer texture was accepted");
    gX_RHI_UniformInt(locFloat, 0);
    gX_RHI_UniformInt(locUint, 0);
    EXPECT(gX_RHI_Validate_Samplers("sampler_uint_on_float") == 0,
        "uint sampler on a float texture was accepted");
    gX_RHI_UniformInt(locUint, 1);
    gX_RHI_UniformInt(locCube, 0);
    EXPECT(gX_RHI_Validate_Samplers("sampler_missing_cube") == 0,
        "missing cube target on the sampler unit was accepted");
    gX_RHI_UniformInt(locCube, 2);
    gX_RHI_UniformInt(locShadow, 0);
    EXPECT(gX_RHI_Validate_Samplers("sampler_shadow_color") == 0,
        "shadow sampler on a color texture was accepted");
    gX_RHI_UniformInt(locShadow, 3);
    EXPECT(gX_RHI_Validate_Samplers("sampler_restored") == 1,
        "sampler validation did not recover after restoring valid state");
    GLenum samplerErr = glGetError();
    EXPECT(samplerErr == GL_NO_ERROR,
        "sampler validation left a GL error 0x%x", samplerErr);
    g_rhiValidateSamplers = 0;
    g_rhiValidateEnabled = 0;
    gX_RHI_ActiveTexture(GL_TEXTURE0);
    gX_RHI_Shader_Use(0);
    gX_RHI_Shader_Delete(program);
    gX_RHI_Tex_Delete(rgba);
    gX_RHI_Tex_Delete(rui);
    gX_RHI_Tex_Delete(cube);
    gX_RHI_Tex_Delete(depth);
}

static void test_validation_strict_rejects(void)
{
    gX_U32 color = gX_RHI_Tex_Create2D_Immutable(16, 16, gX_RHI_RGBA8,
        gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, NULL, "strict_color");
    gX_RHI_FBO fbo = gX_RHI_FBO_Create(color, 0, "strict_fbo");
    gX_U32 program = make_strict_test_program();
    EXPECT(color && fbo && program,
        "strict validation fixture creation failed");
    gX_RHI_BindFBO(fbo);
    gX_RHI_Viewport(0, 0, 16, 16);
    gX_RHI_Shader_Use(program);
    gX_RHI_Tex_Delete(color);
    //ai: BeginTexture invalidates the FBO cache; the validator must query GL
    //    instead of accepting FBO 0 and skipping the completeness check.
    gX_RHI_InvalidateFBO();

    g_rhiValidateEnabled = 1;
    g_rhiValidateStrict = 0;
    EXPECT(gX_RHI_Validate_PreDraw("strict_log") == 1,
        "default validation should log, not reject");
    g_rhiValidateStrict = 1;
    EXPECT(gX_RHI_Validate_PreDraw("strict_reject") == 0,
        "strict validation did not reject an invalidated incomplete FBO");
    EXPECT(gX_RHI_DrawArrays(gX_RHI_TRIANGLES, 0, 3) == 0,
        "strict-rejected draw reported acceptance");
    g_rhiValidateStrict = 0;
    g_rhiValidateEnabled = 0;

    gX_RHI_BindFBO(0);
    gX_RHI_FBO_Delete(fbo);
    gX_RHI_Shader_Use(0);
    gX_RHI_Shader_Delete(program);
    EXPECT(glGetError() == GL_NO_ERROR,
        "strict validation raised a GL error");
}

static void test_rhi_call_trace(void)
{
    setenv("GX_GL_CALL_TRACE", "1", 1);
    gX_RHI_Debug_TraceInit();
    EXPECT(g_rhiCallTraceEnabled == 1, "call trace did not arm");
    gX_RHI_EventLog_Clear();
    gX_RHI_Debug_CallBegin("trace_probe", 11, 22, 33);
    EXPECT(gX_RHI_EventLog_Count() == 1,
        "call trace did not push an event");
    const gX_RHI_Event *event = gX_RHI_EventLog_At(0);
    EXPECT(event && event->type == GX_RHI_EVENT_CALL,
        "call trace event type is not CALL");
    EXPECT(event && strcmp(event->label, "trace_probe") == 0,
        "call trace label lost");
    EXPECT(event && event->id0 == 11 && event->id1 == 22
        && event->id2 == 33,
        "call trace arguments lost");
    gX_RHI_Debug_CallEnd();
    gX_RHI_Shader_Use(0);
    const gX_RHI_Event *use = gX_RHI_EventLog_At(1);
    EXPECT(gX_RHI_EventLog_Count() >= 2 && use
        && strcmp(use->label, "UseProgram") == 0,
        "instrumented UseProgram did not enter the call trace");
    gX_RHI_Debug_TraceFirst("fixture", 7, "detail");
    unsetenv("GX_GL_CALL_TRACE");
    gX_RHI_Debug_TraceInit();
    EXPECT(glGetError() == GL_NO_ERROR,
        "call trace raised a GL error");
}

static void test_buffer_validation(void)
{
    gX_U32 ebo = gX_RHI_Buffer_Create("validate_ebo");
    gX_U32 vao = gX_RHI_VAO_Create("validate_vao");
    gX_U16 indices[3] = {0, 1, 2};
    EXPECT(ebo && vao, "buffer validation fixture creation failed");
    gX_RHI_VAO_Bind(vao);
    gX_RHI_Buffer_Bind(GL_ELEMENT_ARRAY_BUFFER, ebo);
    gX_RHI_Buffer_Data(GL_ELEMENT_ARRAY_BUFFER, sizeof(indices), indices,
        GL_STATIC_DRAW);
    g_rhiValidateEnabled = 1;
    g_rhiValidateStrict = 1;

    gX_RHI_DrawElements(GL_TRIANGLES, 6, GL_UNSIGNED_SHORT, NULL);
    EXPECT(glGetError() == GL_NO_ERROR,
        "buffer draw validation let an oversized index range reach GL");
    gX_U8 bytes[8] = {0};
    gX_RHI_Buffer_SubData(GL_ELEMENT_ARRAY_BUFFER, 4, 4, bytes);
    EXPECT(glGetError() == GL_NO_ERROR,
        "buffer range validation let an oversized subdata reach GL");
    gX_RHI_Buffer_SubData(GL_ELEMENT_ARRAY_BUFFER, 0, 4, bytes);

    gX_U32 ubo = gX_RHI_Buffer_Create("validate_ubo");
    GLint maxUbo = 0;
    glGetIntegerv(GL_MAX_UNIFORM_BUFFER_BINDINGS, &maxUbo);
    gX_RHI_UBO_Bind(ubo, (gX_U32)maxUbo);
    EXPECT(glGetError() == GL_NO_ERROR,
        "UBO binding validation let an out-of-range index reach GL");

    g_rhiValidateStrict = 0;
    g_rhiValidateEnabled = 0;
    gX_RHI_VAO_Bind(0);
    gX_RHI_Buffer_Bind(GL_ELEMENT_ARRAY_BUFFER, 0);
    gX_RHI_Buffer_Delete(ebo);
    gX_RHI_Buffer_Delete(ubo);
    gX_RHI_VAO_Delete(vao);
}

static void test_buffer_ownership(void)
{
    g_rhiValidateEnabled = 1;
    g_rhiValidateStrict = 0;

    gX_U32 sentinel = gX_RHI_Buffer_Create("ownership_sentinel");
    EXPECT(sentinel != 0, "ownership sentinel creation failed");
    gX_RHI_Buffer_Bind(GL_ARRAY_BUFFER, sentinel);
    gX_RHI_Buffer_Data(GL_ARRAY_BUFFER, 16, NULL, GL_DYNAMIC_DRAW);
    GLuint fresh = 0;
    glGenBuffers(1, &fresh);
    gX_RHI_Buffer_Bind(GL_ARRAY_BUFFER, (gX_U32)fresh);
    GLint current = 0;
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &current);
    EXPECT(current == (GLint)fresh,
        "fresh raw buffer name was rejected before its first bind");
    gX_RHI_Buffer_Data(GL_ARRAY_BUFFER, 8, NULL, GL_DYNAMIC_DRAW);
    gX_RHI_Buffer_Bind(GL_ARRAY_BUFFER, sentinel);
    GLint sentinelSize = 0;
    glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &sentinelSize);
    EXPECT(sentinelSize == 16,
        "fresh buffer upload overwrote the sentinel (size=%d)",
        sentinelSize);
    gX_RHI_Buffer_Bind(GL_ARRAY_BUFFER, 0);
    glDeleteBuffers(1, &fresh);
    gX_RHI_Buffer_Delete(sentinel);

    GLuint foreign = 0;
    glGenBuffers(1, &foreign);
    glBindBuffer(GL_ARRAY_BUFFER, foreign);
    glBufferData(GL_ARRAY_BUFFER, 16, NULL, GL_DYNAMIC_DRAW);
    gX_RHI_Buffer_Bind(GL_ARRAY_BUFFER, (gX_U32)foreign);
    EXPECT(glGetError() == GL_NO_ERROR,
        "foreign buffer bind raised a GL error");
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glDeleteBuffers(1, &foreign);
    gX_RHI_Buffer_Bind(GL_ARRAY_BUFFER, (gX_U32)foreign);
    EXPECT(glGetError() == GL_NO_ERROR,
        "deleted foreign buffer bind reached GL");

    gX_U32 owned = gX_RHI_Buffer_Create("ownership_buf");
    EXPECT(owned != 0, "ownership buffer creation failed");
    gX_RHI_Buffer_Bind(GL_ARRAY_BUFFER, owned);
    gX_RHI_Buffer_Data(GL_ARRAY_BUFFER, 16, NULL, GL_DYNAMIC_DRAW);
    gX_RHI_UBO_Bind(owned, 0);
    EXPECT(glGetError() == GL_NO_ERROR,
        "ownership UBO bind raised a GL error");
    gX_RHI_Buffer_DebugDump("ownership_live");
    gX_RHI_Buffer_Delete(owned);
    gX_RHI_Buffer_Bind(GL_ARRAY_BUFFER, owned);
    EXPECT(glGetError() == GL_NO_ERROR,
        "deleted owned buffer bind reached GL");
    gX_RHI_UBO_Bind(owned, 0);
    EXPECT(glGetError() == GL_NO_ERROR,
        "deleted owned UBO bind reached GL");
    gX_RHI_Buffer_Bind(GL_ARRAY_BUFFER, 0);
    gX_RHI_Buffer_Data(GL_ARRAY_BUFFER, 16, NULL, GL_DYNAMIC_DRAW);
    EXPECT(glGetError() == GL_NO_ERROR,
        "unbound Buffer_Data reached GL");
    gX_RHI_UBO_Bind(0, 0);
    gX_RHI_Buffer_Delete(owned);
    gX_RHI_Buffer_DebugDump("ownership_dump");
    EXPECT(glGetError() == GL_NO_ERROR,
        "buffer ownership checks raised a GL error");
    g_rhiValidateEnabled = 0;
}

static void test_rhi_state_snapshot(void)
{
    gX_U32 colorA = gX_RHI_Tex_Create2D_Immutable(16, 16, gX_RHI_RGBA8,
        gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, NULL, "snap_color_a");
    gX_U32 colorB = gX_RHI_Tex_Create2D_Immutable(16, 16, gX_RHI_RGBA8,
        gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, NULL, "snap_color_b");
    gX_RHI_FBO draw = gX_RHI_FBO_Create(colorA, 0, "snap_draw");
    gX_RHI_FBO read = gX_RHI_FBO_Create(colorB, 0, "snap_read");
    GLuint vao = 0, sampler = 0;
    glGenVertexArrays(1, &vao);
    glBindVertexArray(vao);
    glGenSamplers(1, &sampler);
    glBindSampler(2, sampler);
    gX_RHI_ActiveTexture(GL_TEXTURE2);
    gX_RHI_Tex_Bind(colorB, gX_RHI_TEXTURE_2D);
    gX_RHI_BindDrawFBO(draw);
    gX_RHI_BindReadFBO(read);
    gX_RHI_Viewport(2, 3, 16, 17);
    gX_RHI_InvalidateFBO();
    glEnable(0xDEAD);
    gX_RHI_DebugSnapshot snapshot;
    gX_RHI_Debug_CaptureState(&snapshot);
    GLenum pending = glGetError();
    EXPECT(pending == GL_INVALID_ENUM,
        "state snapshot drained the pending GL error (0x%x)", pending);
    EXPECT(snapshot.drawFbo == draw && snapshot.readFbo == read,
        "state snapshot live FBOs %u/%u, want %u/%u",
        snapshot.drawFbo, snapshot.readFbo, draw, read);
    EXPECT(snapshot.cachedDrawFbo == 0 && snapshot.drawCacheUnknown == 1,
        "state snapshot missed the invalidated draw cache");
    EXPECT(snapshot.colorName == colorA && snapshot.colorType == GL_TEXTURE
        && snapshot.colorLevel == 0,
        "state snapshot color attachment lost");
    EXPECT(snapshot.vao == vao && snapshot.sampler == sampler,
        "state snapshot VAO/sampler lost");
    EXPECT(snapshot.activeTexture == GL_TEXTURE2
        && snapshot.texture2D == colorB,
        "state snapshot texture unit lost");
    EXPECT(snapshot.viewport[0] == 2 && snapshot.viewport[1] == 3
        && snapshot.viewport[2] == 16 && snapshot.viewport[3] == 17,
        "state snapshot viewport lost");
    gX_RHI_Debug_DumpState("fixture_snapshot");

    gX_RHI_BindFBO(0);
    gX_RHI_VAO_Bind(0);
    gX_RHI_Sampler_Bind(2, 0);
    gX_RHI_ActiveTexture(GL_TEXTURE0);
    glDeleteSamplers(1, &sampler);
    glDeleteVertexArrays(1, &vao);
    gX_RHI_FBO_Delete(draw);
    gX_RHI_FBO_Delete(read);
    gX_RHI_Tex_Delete(colorA);
    gX_RHI_Tex_Delete(colorB);
}

static void test_message_ring(void)
{
    const gX_I8 *path = (const gX_I8 *)"/tmp/opencode/rhi_message_test.jsonl";
    setenv("GX_GL_MESSAGE_RING", "4", 1);
    setenv("GX_GL_MESSAGE_EXPORT", (const char *)path, 1);
    gX_RHI_Debug_MessageInit();
    gX_RHI_Debug_BudgetBeginFrame(3);
    gX_RHI_Debug_PushGroup("msg_group");
    for (gX_U32 i = 0; i < 6; i++) {
        gX_I8 text[32];
        snprintf((char *)text, sizeof(text), "message %u", i);
        gX_RHI_Debug_MessageRecord(GL_DEBUG_SOURCE_API,
            GL_DEBUG_TYPE_ERROR, 40u + i, GL_DEBUG_SEVERITY_HIGH, text);
    }
    gX_RHI_Debug_PopGroup();
    EXPECT(gX_RHI_Debug_MessageCount() == 4,
        "message ring count is %u, want 4",
        gX_RHI_Debug_MessageCount());
    const gX_RHI_DebugMessage *first = gX_RHI_Debug_MessageAt(0);
    EXPECT(first && first->sequence == 2
        && strcmp(first->text, "message 2") == 0,
        "message ring wrap lost the oldest retained entry");
    EXPECT(first && first->frame == 3,
        "message ring frame is %llu, want 3",
        first ? (unsigned long long)first->frame : 0);
    EXPECT(first && strcmp(first->group, "msg_group") == 0,
        "message ring group lost");

    gX_RHI_Debug_MessageRecord(GL_DEBUG_SOURCE_API, GL_DEBUG_TYPE_ERROR,
        99, GL_DEBUG_SEVERITY_HIGH, "quote \"x\"");
    EXPECT(gX_RHI_Debug_MessageExport(path) == 1,
        "message ring export failed");
    FILE *file = fopen((const char *)path, "rb");
    gX_I8 buffer[2048] = {0};
    size_t read = file ? fread(buffer, 1, sizeof(buffer) - 1, file) : 0;
    if (file) fclose(file);
    EXPECT(read > 0, "message ring export is empty");
    EXPECT(strstr((char *)buffer, "\"seq\":3") != NULL,
        "message ring export lost logical order");
    EXPECT(strstr((char *)buffer, "\"group\":\"msg_group\"") != NULL,
        "message ring export lost the group");
    EXPECT(strstr((char *)buffer, "quote \\\"x\\\"") != NULL,
        "message ring export did not escape quotes");
    remove((const char *)path);
    unsetenv("GX_GL_MESSAGE_EXPORT");
    unsetenv("GX_GL_MESSAGE_RING");
    gX_RHI_Debug_MessageShutdown();
    EXPECT(glGetError() == GL_NO_ERROR,
        "message ring raised a GL error");
}

static void test_error_budget(void)
{
    setenv("GX_GL_ERROR_BUDGET", "1", 1);
    gX_RHI_Debug_BudgetInit();
    gX_RHI_Debug_BudgetBeginFrame(7);
    gX_RHI_Debug_BudgetBeginPass("budget_pass");
    gX_RHI_Debug_BudgetObserveError(GL_DEBUG_TYPE_ERROR,
        GL_DEBUG_SEVERITY_HIGH);
    gX_RHI_Debug_BudgetObservePending(0x502, "budget_pass");
    gX_RHI_Debug_BudgetObserveReject("budget_pass");
    gX_RHI_Debug_BudgetEndPass("budget_pass");
    gX_RHI_Debug_BudgetEndFrame();
    unsetenv("GX_GL_ERROR_BUDGET");
    gX_RHI_Debug_BudgetInit();
    EXPECT(glGetError() == GL_NO_ERROR,
        "error budget raised a GL error");
}

static void test_debug_group_attribution(void)
{
    EXPECT(strcmp(gX_RHI_Debug_CurrentGroup(), "") == 0,
        "debug group stack was not empty at start");
    gX_RHI_Debug_PushGroup("pass_alpha");
    EXPECT(strcmp(gX_RHI_Debug_CurrentGroup(), "pass_alpha") == 0,
        "debug group push lost the name");
    gX_RHI_Debug_PushGroup("nested");
    EXPECT(strcmp(gX_RHI_Debug_CurrentGroup(), "nested") == 0,
        "nested debug group lost the name");
    gX_RHI_Debug_PopGroup();
    EXPECT(strcmp(gX_RHI_Debug_CurrentGroup(), "pass_alpha") == 0,
        "debug group pop did not restore the parent");
    gX_RHI_Debug_PopGroup();
    EXPECT(strcmp(gX_RHI_Debug_CurrentGroup(), "") == 0,
        "debug group stack did not empty");

    gX_RHI_Debug_PushGroup("parent");
    gX_RHI_Debug_PushGroup(NULL);
    EXPECT(strcmp(gX_RHI_Debug_CurrentGroup(), "") == 0,
        "NULL debug group did not push an empty scope");
    gX_RHI_Debug_PopGroup();
    EXPECT(strcmp(gX_RHI_Debug_CurrentGroup(), "parent") == 0,
        "NULL debug group pop removed the parent");
    gX_RHI_Debug_PopGroup();

    static const gX_I8 *groups[] = {"g0", "g1", "g2", "g3", "g4",
        "g5", "g6", "g7", "g8", "g9"};
    for (gX_U32 i = 0; i < 10; i++)
        gX_RHI_Debug_PushGroup(groups[i]);
    EXPECT(strcmp(gX_RHI_Debug_CurrentGroup(), "g7") == 0,
        "overflow debug group did not report the last admitted scope");
    for (gX_U32 i = 0; i < 10; i++)
        gX_RHI_Debug_PopGroup();
    EXPECT(strcmp(gX_RHI_Debug_CurrentGroup(), "") == 0,
        "overflow debug group stack did not empty");
    EXPECT(glGetError() == GL_NO_ERROR,
        "debug group operations raised a GL error");
}

static void test_tex_query_preserves_binding(void)
{
    gX_U32 a = gX_RHI_Tex_Create2D_Immutable(16, 16, gX_RHI_RGBA8,
        gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, NULL, "query_a");
    gX_U32 b = gX_RHI_Tex_Create2D_Immutable(16, 16, gX_RHI_RGBA8,
        gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, NULL, "query_b");
    EXPECT(a && b, "query texture creation failed");
    gX_RHI_Tex_BindOnUnit(b, 0);
    GLint before = 0, after = 0;
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &before);
    (void)gX_RHI_Tex_GetParam(a, gX_RHI_TEXTURE_2D, GL_TEXTURE_MIN_FILTER);
    (void)gX_RHI_Tex_GetParamf(a, gX_RHI_TEXTURE_2D, GL_TEXTURE_LOD_BIAS);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &after);
    EXPECT(before == (GLint)b && after == before,
        "texture query changed the binding (%d -> %d, want %u)",
        before, after, b);
    EXPECT(glGetError() == GL_NO_ERROR,
        "texture query raised a GL error");
    gX_RHI_Tex_Delete(a);
    gX_RHI_Tex_Delete(b);
}

static void test_validation_preserves_texture_binding(void)
{
    gX_U32 color = gX_RHI_Tex_Create2D_Immutable(64, 64, gX_RHI_RGBA8,
        gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, NULL, "validate_color");
    gX_U32 guard = gX_RHI_Tex_Create2D_Immutable(64, 64, gX_RHI_RGBA8,
        gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, NULL, "validate_guard");
    gX_RHI_FBO fbo = gX_RHI_FBO_Create(color, 0, "validate_fbo");
    EXPECT(color && guard && fbo, "validation fixture creation failed");

    gX_RHI_Tex_BindOnUnit(guard, 0);
    gX_RHI_BindFBO(fbo);
    gX_RHI_Viewport(0, 0, 32, 32);
    g_rhiValidateEnabled = 1;
    gX_RHI_Validate_PreDraw("binding_fixture");
    g_rhiValidateEnabled = 0;

    GLint bound = 0;
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &bound);
    EXPECT(bound == (GLint)guard,
        "validation probe left binding %d, want %u", bound, guard);
    EXPECT(glGetError() == GL_NO_ERROR,
        "validation probe raised a GL error");

    gX_RHI_BindFBO(0);
    gX_RHI_FBO_Delete(fbo);
    gX_RHI_Tex_Delete(color);
    gX_RHI_Tex_Delete(guard);
}

//ai: GX-I249 — hot-reload dependency closure across nested includes, fragment-
//    only stages, long resolved paths, and dependency rebuilding after reload.
static int watch_write_file(const char *path, const char *text, time_t stamp)
{
    FILE *file = fopen(path, "wb");
    if (!file) return 0;
    fputs(text, file);
    fclose(file);
    if (stamp > 0) {
        struct utimbuf times;
        times.actime = stamp;
        times.modtime = stamp;
        if (utime(path, &times) != 0) return 0;
    }
    return 1;
}

static gX_U32 watch_compile_fragment(const char *fragPath, char *error,
    size_t errorSize)
{
    static const char *vert =
        "#version 330\n"
        "layout(location = 0) in vec3 vertexPosition;\n"
        "void main() { gl_Position = vec4(vertexPosition, 1.0); }\n";
    gX_U64 length = 0;
    gX_I8 *fragment = gX_Shader_Compiler_Preprocess(
        (const gX_I8 *)fragPath, NULL, &length);
    if (!fragment) return 0;
    gX_U32 program = gX_RHI_Shader_Compile((const gX_I8 *)vert, NULL,
        fragment, "watch_reload", error, errorSize);
    gX_Shader_Compiler_FreeSource(fragment);
    return program;
}

static void watch_wait_reload_window(void)
{
    struct timespec delay;
    delay.tv_sec = 0;
    delay.tv_nsec = 550000000L;
    nanosleep(&delay, NULL);
}

static void test_shader_watch_reload(void)
{
    char root[160], common[192], deps[192], longBase[192], longDir[512];
    char inner[256], outer[256], dep[256], extra[256], mainPath[256];
    char longLeaf[768], component[240], line[128], error[512];
    char shortFrag[1024], extraFrag[1024];
    snprintf(root, sizeof(root), "/tmp/gx_rhi_watch_%ld", (long)getpid());
    if (mkdir(root, 0700) != 0) {
        EXPECT(0, "watch fixture could not create %s", root);
        return;
    }
    snprintf(common, sizeof(common), "%s/common", root);
    snprintf(deps, sizeof(deps), "%s/deps", root);
    snprintf(longBase, sizeof(longBase), "%s/long", root);
    if (mkdir(common, 0700) != 0 || mkdir(deps, 0700) != 0
        || mkdir(longBase, 0700) != 0) {
        EXPECT(0, "watch fixture could not create directories");
        return;
    }
    memset(component, 'a', 230);
    component[230] = '\0';
    snprintf(longDir, sizeof(longDir), "%s/%s", longBase, component);
    if (mkdir(longDir, 0700) != 0) {
        EXPECT(0, "watch fixture could not create long directory");
        return;
    }
    time_t stamp = time(NULL) + 100;
    snprintf(inner, sizeof(inner), "%s/inner.glsl", common);
    snprintf(outer, sizeof(outer), "%s/outer.glsl", common);
    snprintf(longLeaf, sizeof(longLeaf), "%s/leaf.glsl", longDir);
    snprintf(extra, sizeof(extra), "%s/extra.glsl", root);
    snprintf(mainPath, sizeof(mainPath), "%s/main.frag", root);
    EXPECT(watch_write_file(inner, "#define GX_RHI_WATCH 1.0\n", 0),
        "watch inner write failed");
    EXPECT(watch_write_file(outer, "#include \"inner.glsl\"\n", 0),
        "watch outer write failed");
    for (int i = 1; i <= 5; i++) {
        snprintf(dep, sizeof(dep), "%s/d%d.glsl", deps, i);
        snprintf(line, sizeof(line), "#define GX_RHI_D%d 1.0\n", i);
        EXPECT(watch_write_file(dep, line, 0), "watch dep write failed");
    }
    EXPECT(watch_write_file(longLeaf, "#define GX_RHI_LONG 1.0\n", 0),
        "watch long write failed");
    EXPECT(watch_write_file(extra, "#define GX_RHI_EXTRA 1.0\n", 0),
        "watch extra write failed");
    snprintf(shortFrag, sizeof(shortFrag),
        "#version 330\n"
        "#include \"common/outer.glsl\"\n"
        "#include \"deps/d1.glsl\"\n"
        "#include \"deps/d2.glsl\"\n"
        "#include \"deps/d3.glsl\"\n"
        "#include \"deps/d4.glsl\"\n"
        "#include \"deps/d5.glsl\"\n"
        "#include \"long/%s/leaf.glsl\"\n"
        "out vec4 fragColor;\n"
        "void main() { fragColor = vec4(GX_RHI_WATCH); }\n", component);
    snprintf(extraFrag, sizeof(extraFrag),
        "#version 330\n"
        "#include \"common/outer.glsl\"\n"
        "#include \"deps/d1.glsl\"\n"
        "#include \"deps/d2.glsl\"\n"
        "#include \"deps/d3.glsl\"\n"
        "#include \"deps/d4.glsl\"\n"
        "#include \"deps/d5.glsl\"\n"
        "#include \"long/%s/leaf.glsl\"\n"
        "#include \"extra.glsl\"\n"
        "out vec4 fragColor;\n"
        "void main() { fragColor = vec4(GX_RHI_WATCH); }\n", component);
    EXPECT(watch_write_file(mainPath, shortFrag, 0),
        "watch main write failed");

    error[0] = '\0';
    gX_Shader shader = {0};
    shader.id = watch_compile_fragment(mainPath, error, sizeof(error));
    EXPECT(shader.id != 0, "watch initial compile failed: %s", error);
    if (shader.id == 0) return;
    gX_Shader_Compiler_Watch_Ex(shader, NULL, (const gX_I8 *)mainPath,
        NULL, NULL, NULL);
    EXPECT(gX_Shader_Compiler_GetDependencyCount(shader) == 8,
        "fragment-only closure count=%d want 8",
        gX_Shader_Compiler_GetDependencyCount(shader));

    snprintf(dep, sizeof(dep), "%s/d5.glsl", deps);
    EXPECT(watch_write_file(dep, "#define GX_RHI_D5 0.5\n", stamp++),
        "watch dep mutation failed");
    gX_U32 previous = shader.id;
    EXPECT(gX_Shader_Compiler_CheckReload(&shader) == 1,
        "fifth include change did not reload");
    EXPECT(shader.id != previous && shader.id != 0,
        "fifth include reload did not publish a new program");

    watch_wait_reload_window();
    EXPECT(watch_write_file(longLeaf, "#define GX_RHI_LONG 0.5\n", stamp++),
        "watch long mutation failed");
    previous = shader.id;
    EXPECT(gX_Shader_Compiler_CheckReload(&shader) == 1,
        "long resolved include change did not reload");
    EXPECT(shader.id != previous && shader.id != 0,
        "long include reload did not publish a new program");

    watch_wait_reload_window();
    EXPECT(watch_write_file(mainPath, extraFrag, stamp++),
        "watch source rewrite failed");
    previous = shader.id;
    EXPECT(gX_Shader_Compiler_CheckReload(&shader) == 1,
        "source rewrite adding an include did not reload");
    EXPECT(shader.id != previous && shader.id != 0,
        "include rewrite reload did not publish a new program");
    EXPECT(gX_Shader_Compiler_GetDependencyCount(shader) == 9,
        "rebuilt closure count=%d want 9",
        gX_Shader_Compiler_GetDependencyCount(shader));

    watch_wait_reload_window();
    EXPECT(watch_write_file(extra, "#define GX_RHI_EXTRA 0.5\n", stamp++),
        "watch extra mutation failed");
    previous = shader.id;
    EXPECT(gX_Shader_Compiler_CheckReload(&shader) == 1,
        "rebuilt include dependency did not reload");
    EXPECT(shader.id != previous && shader.id != 0,
        "rebuilt include reload did not publish a new program");

    watch_wait_reload_window();
    EXPECT(watch_write_file(mainPath, shortFrag, stamp++),
        "watch source revert failed");
    previous = shader.id;
    EXPECT(gX_Shader_Compiler_CheckReload(&shader) == 1,
        "source rewrite removing an include did not reload");
    EXPECT(shader.id != previous && shader.id != 0,
        "removed include reload did not publish a new program");
    EXPECT(gX_Shader_Compiler_GetDependencyCount(shader) == 8,
        "shrunk closure count=%d want 8",
        gX_Shader_Compiler_GetDependencyCount(shader));

    watch_wait_reload_window();
    EXPECT(watch_write_file(extra, "#define GX_RHI_EXTRA 0.25\n", stamp++),
        "watch removed extra mutation failed");
    previous = shader.id;
    EXPECT(gX_Shader_Compiler_CheckReload(&shader) == 0,
        "removed include dependency still triggered a reload");
    EXPECT(shader.id == previous,
        "removed include changed the live program");

    gX_Shader_Compiler_Unwatch(shader);
    if (shader.id != 0) gX_RHI_Shader_Delete(shader.id);
    free(shader.locs);

    remove(mainPath);
    remove(extra);
    remove(longLeaf);
    for (int i = 1; i <= 5; i++) {
        snprintf(dep, sizeof(dep), "%s/d%d.glsl", deps, i);
        remove(dep);
    }
    remove(outer);
    remove(inner);
    rmdir(deps);
    rmdir(common);
    rmdir(longDir);
    rmdir(longBase);
    rmdir(root);
}

int main(void)
{
    rlGlDiagnostics preInit;
    rlGetGlDiagnostics(&preInit);
    EXPECT(preInit.gpuReady == 0,
        "pre-init raylib diagnostics reported a ready GPU");
    if (!glfwInit()) {
        fprintf(stderr, "RHI_GL33_CHECK: FAIL — glfwInit\n");
        return 1;
    }
    glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR, 3);
    glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR, 3);
    glfwWindowHint(GLFW_OPENGL_PROFILE, GLFW_OPENGL_CORE_PROFILE);
    glfwWindowHint(GLFW_VISIBLE, GLFW_FALSE);
    GLFWwindow *window = glfwCreateWindow(64, 64, "gx-rhi-gl33", NULL, NULL);
    if (!window) {
        fprintf(stderr, "RHI_GL33_CHECK: FAIL — window/context\n");
        glfwTerminate();
        return 1;
    }
    glfwMakeContextCurrent(window);
    if (!gladLoadGL((GLADloadfunc)glfwGetProcAddress)) {
        fprintf(stderr, "RHI_GL33_CHECK: FAIL — gladLoadGL\n");
        glfwDestroyWindow(window);
        glfwTerminate();
        return 1;
    }

    const char *version = (const char *)glGetString(GL_VERSION);
    printf("RHI_GL33_CHECK: context=%s\n", version ? version : "?");
    EXPECT(version && strncmp(version, "3.3", 3) == 0,
        "context is not strict GL 3.3: %s", version ? version : "?");

    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    EXPECT(caps && caps->glMajor == 3 && caps->glMinor == 3,
        "caps report %d.%d", caps ? caps->glMajor : -1,
        caps ? caps->glMinor : -1);
    gX_RHI_Debug_ContextInit("fixture");
    gX_RHI_Debug_DumpCaps("fixture_caps");
    test_thread_ownership();

    test_sampler_transitions(caps->maxAnisotropy);
    test_state_roundtrip();
    test_blend_state_snapshot();
    test_formatted_rt_unload();
    test_formatted_rt_format_labels();
    test_mutable_mip_storage();
    test_rhi_call_trace();
    test_shader_program_use_cache();
    test_shader_program_observer_cache();
    test_buffer_ownership();
    test_buffer_validation();
    test_nan_injection_typing();
    test_rhi_state_snapshot();
    test_message_ring();
    test_error_budget();
    test_debug_group_attribution();
    test_tex_query_preserves_binding();
    test_validation_preserves_texture_binding();
    test_sampler_validation();
    test_validation_strict_rejects();
    test_shader_watch_reload();
    test_raylib_batch_observer();

    glfwDestroyWindow(window);
    glfwTerminate();
    if (g_failures != 0) {
        fprintf(stderr, "RHI_GL33_CHECK: FAIL (%d assertions)\n", g_failures);
        return 1;
    }
    printf("RHI_GL33_CHECK: PASS sampler=2D/array state=blend/scissor/fbo shader-watch=closure/reload\n");
    return 0;
}
