/*
 *   [gX: scripts/fixtures/rhi_fake_gl/harness.c]
 *   gX — a game engine
 *
 *   Copyright (c) 2026 lanttu, opencode
 *
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *   This file is part of gX. See LICENSE.
 */

//ai: GX-I171 — CPU fake-GL ownership/failure fixture. It exercises the RHI
//    target registry, unit eviction, name reuse and transactional FBO create
//    without a display, driver or real GL context.
/* CPU fake-GL ownership/failure fixture for the RHI target registry, texture
   teardown and FBO lifecycle. No display, driver or real GL context. */
#include <glad.h>

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "rhi/rhi_tex.h"
#include "rhi/rhi_fbo.h"
#include "rhi/rhi_caps.h"
#include "rhi/rhi_buffer_audit.h"
#include "rhi/rhi_enums.h"
#include "rhi/rhi_debug.h"
#include "common/error.h"

gX_I1 g_rhiCallTraceEnabled = 0;
gX_I0 gX_RHI_Debug_CallBegin(const gX_I8 *label, gX_U32 a, gX_U32 b,
    gX_U32 c)
{
    (void)label; (void)a; (void)b; (void)c;
}
gX_I0 gX_RHI_Debug_CallEnd(gX_I0) {}

extern int fake_gl_reuse_names;
extern int fake_gl_fail_gen_texture;
extern int fake_gl_fail_tex_storage;
extern int fake_gl_fail_tex_image;
extern int fake_gl_tex_image_level_mask;
extern int fake_gl_fail_gen_fbo;
extern int fake_gl_incomplete_fbo;
extern int fake_gl_delete_textures;
extern int fake_gl_delete_fbos;
extern int fake_gl_blit_count;
extern int fake_gl_last_blit_src;
extern int fake_gl_last_blit_dst;
extern int fake_gl_gen_texture_count;
void fake_gl_reset(void);

static int g_failures;

#define EXPECT(cond, ...) do { \
    if (!(cond)) { \
        fprintf(stderr, "FAIL %s:%d: ", __FILE__, __LINE__); \
        fprintf(stderr, __VA_ARGS__); \
        fprintf(stderr, "\n"); \
        g_failures++; \
    } \
} while (0)

static gX_RHI_Caps g_caps = {
    .glMajor = 3, .glMinor = 3, .shaderModel = 330,
    .maxTextureUnits = 16, .maxTextureSize = 4096,
    .maxAnisotropy = 16.0f,
    .hasFBO = 1, .hasMSTexture = 1, .hasImmutableStorage = 0
};

const gX_RHI_Caps *gX_RHI_GetCaps(gX_I0)
{
    return &g_caps;
}

void gX_RHI_Caps_Invalidate(gX_I0)
{
}

void gX_TraceLog(gX_I32 logType, const gX_I8 *text, ...)
{
    (void)logType; (void)text;
}

void gX_Error_Set(gX_Error code, const gX_I8 *file, gX_I32 line,
    const gX_I8 *format, ...)
{
    (void)code; (void)file; (void)line; (void)format;
}

void gX_RHI_Debug_Label(gX_U32 identifier, gX_U32 glEnum, const gX_I8 *label)
{
    (void)identifier; (void)glEnum; (void)label;
}

void gX_RHI_BufferAudit_TextureBind(gX_U32 texture, gX_U32 unit,
    gX_U32 target)
{
    (void)texture; (void)unit; (void)target;
}

void gX_RHI_BufferAudit_FboCheck(gX_RHI_BufferAuditBindMode mode,
    gX_U32 requested, gX_U32 cachedDraw, gX_U32 cachedRead, gX_I1 issuedBind)
{
    (void)mode; (void)requested; (void)cachedDraw; (void)cachedRead;
    (void)issuedBind;
}

void gX_RHI_BufferAudit_Clear(gX_U32 mask)
{
    (void)mask;
}

void gX_RHI_BufferAudit_Blit(gX_U32 source, gX_U32 destination,
    gX_U32 srcX, gX_U32 srcY, gX_U32 srcWidth, gX_U32 srcHeight,
    gX_U32 dstX, gX_U32 dstY, gX_U32 dstWidth, gX_U32 dstHeight,
    gX_U32 mask, gX_U32 filter)
{
    (void)source; (void)destination; (void)srcX; (void)srcY;
    (void)srcWidth; (void)srcHeight; (void)dstX; (void)dstY;
    (void)dstWidth; (void)dstHeight; (void)mask; (void)filter;
}

static gX_U32 g_fboSwitches;

gX_I0 gX_RHI_IncFBOSwitch(gX_I0)
{
    g_fboSwitches++;
}

gX_I0 gX_RHI_GetIntegerv(gX_U32 pname, gX_I32 *data)
{
    glGetIntegerv((GLenum)pname, data);
}

gX_U32 gX_RHI_GetError(gX_I0)
{
    return (gX_U32)glGetError();
}

static void test_registry_and_units(void)
{
    fake_gl_reset();
    gX_RHI_Tex_UnitInit();

    gX_U32 split = gX_RHI_Tex_Create2D(64, 32, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "split");
    gX_U32 cube = gX_RHI_Tex_CreateCubemap(16, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, "cube");
    gX_U32 array = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D_ARRAY, "array");
    gX_RHI_Tex_Storage3D(array, gX_RHI_TEXTURE_2D_ARRAY, 1,
        gX_RHI_DEPTH_COMPONENT24, 32, 32, 4);

    EXPECT(split != 0 && cube != 0 && array != 0,
        "texture creation failed (%u %u %u)", split, cube, array);
    EXPECT(gX_RHI_Tex_GetTarget(split) == gX_RHI_TEXTURE_2D,
        "2D target lost: %u", gX_RHI_Tex_GetTarget(split));
    EXPECT(gX_RHI_Tex_GetTarget(cube) == gX_RHI_TEXTURE_CUBE_MAP,
        "cube target lost: %u", gX_RHI_Tex_GetTarget(cube));
    EXPECT(gX_RHI_Tex_GetTarget(array) == gX_RHI_TEXTURE_2D_ARRAY,
        "array target lost: %u", gX_RHI_Tex_GetTarget(array));
    EXPECT(glGetError() == GL_NO_ERROR,
        "texture setup raised a fake GL error");

    gX_RHI_Tex_SetUnit(3, cube, gX_RHI_TEXTURE_CUBE_MAP);
    gX_RHI_Tex_SetUnit(4, split, gX_RHI_TEXTURE_2D);
    gX_RHI_Tex_SetUnit(2, split, gX_RHI_TEXTURE_2D);
    gX_RHI_Tex_SetUnit(2, cube, gX_RHI_TEXTURE_CUBE_MAP);
    EXPECT(gX_RHI_Tex_GetBoundOnUnitTarget(2, gX_RHI_TEXTURE_2D) == split,
        "unit 2 lost simultaneous 2D binding");
    EXPECT(gX_RHI_Tex_GetBoundOnUnitTarget(2, gX_RHI_TEXTURE_CUBE_MAP)
        == cube, "unit 2 lost simultaneous cube binding");
    EXPECT(gX_RHI_Tex_GetBoundOnUnit(2) == split,
        "unit 2 primary binding should prefer 2D (%u)",
        gX_RHI_Tex_GetBoundOnUnit(2));
    EXPECT(gX_RHI_Tex_GetBoundOnUnit(3) == cube,
        "cube unit binding lost");
    EXPECT(gX_RHI_Tex_GetUnitTarget(3) == gX_RHI_TEXTURE_CUBE_MAP,
        "cube unit target lost");
    EXPECT(gX_RHI_Tex_GetBoundOnUnit(4) == split,
        "2D unit binding lost");

    gX_RHI_Tex_Delete(cube);
    EXPECT(gX_RHI_Tex_GetBoundOnUnitTarget(2, gX_RHI_TEXTURE_CUBE_MAP) == 0,
        "deleted cube stayed on unit 2 target slot");
    EXPECT(gX_RHI_Tex_GetBoundOnUnit(2) == split,
        "cube delete disturbed unit 2 2D binding");
    EXPECT(gX_RHI_Tex_GetTarget(cube) == 0,
        "deleted cube stayed registered as %u",
        gX_RHI_Tex_GetTarget(cube));
    EXPECT(gX_RHI_Tex_GetBoundOnUnit(3) == 0,
        "deleted cube stayed bound on unit 3");
    EXPECT(gX_RHI_Tex_GetBoundOnUnit(4) == split,
        "unrelated unit 4 evicted");
    EXPECT(fake_gl_delete_textures == 1,
        "GL delete not issued once (%d)", fake_gl_delete_textures);

    gX_RHI_Tex_Delete(array);
    EXPECT(gX_RHI_Tex_GetTarget(array) == 0,
        "deleted array stayed registered");
    gX_RHI_Tex_Delete(split);
    EXPECT(gX_RHI_Tex_GetTarget(split) == 0,
        "deleted 2D stayed registered");
    EXPECT(gX_RHI_Tex_GetBoundOnUnit(4) == 0,
        "deleted 2D stayed bound on unit 4");
    EXPECT(gX_RHI_Tex_GetTarget(9999) == 0,
        "unknown id reported a target");
    gX_RHI_Tex_Delete(9999);
    EXPECT(glGetError() == GL_NO_ERROR, "delete of unknown id raised GL error");
}

static void test_name_reuse(void)
{
    fake_gl_reset();
    fake_gl_reuse_names = 1;
    gX_RHI_Tex_UnitInit();

    gX_U32 first = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D, "first");
    gX_I32 firstWidth = 0;
    glBindTexture(GL_TEXTURE_2D, first);
    glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_WIDTH, &firstWidth);
    gX_RHI_Tex_Delete(first);
    EXPECT(gX_RHI_Tex_GetTarget(first) == 0, "old target survived delete");

    gX_U32 reused = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D_ARRAY, "reused");
    EXPECT(reused == first, "fake driver did not reuse the freed name (%u/%u)",
        reused, first);
    EXPECT(gX_RHI_Tex_GetTarget(reused) == gX_RHI_TEXTURE_2D_ARRAY,
        "reused name kept stale target %u", gX_RHI_Tex_GetTarget(reused));
}

static void test_fbo_failures(void)
{
    fake_gl_reset();
    gX_U32 color = gX_RHI_Tex_Create2D(64, 64, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "color");
    gX_U32 depth = gX_RHI_Tex_Create2D(64, 64, GL_DEPTH_COMPONENT24,
        GL_DEPTH_COMPONENT, GL_UNSIGNED_INT, NULL, "depth");

    gX_RHI_FBO ok = gX_RHI_FBO_Create(color, depth, "ok");
    EXPECT(ok != 0, "complete FBO creation failed");
    EXPECT(gX_RHI_GetDrawFBO() == ok && gX_RHI_GetReadFBO() == ok,
        "complete FBO not tracked (%u/%u)", gX_RHI_GetDrawFBO(),
        gX_RHI_GetReadFBO());
    EXPECT(gX_RHI_FBO_IsComplete(), "complete FBO reported incomplete");

    fake_gl_fail_gen_fbo = 1;
    gX_RHI_FBO denied = gX_RHI_FBO_Create(color, depth, "denied");
    fake_gl_fail_gen_fbo = 0;
    EXPECT(denied == 0, "name allocation failure returned %u", denied);
    EXPECT(glGetError() == GL_NO_ERROR,
        "name failure left a GL error queued");
    EXPECT(gX_RHI_GetDrawFBO() == ok,
        "name failure clobbered the cached draw FBO (%u/%u)",
        gX_RHI_GetDrawFBO(), ok);

    fake_gl_incomplete_fbo = 1;
    int deletedBefore = fake_gl_delete_fbos;
    gX_RHI_FBO broken = gX_RHI_FBO_Create(color, depth, "broken");
    fake_gl_incomplete_fbo = 0;
    EXPECT(broken == 0, "incomplete FBO published as %u", broken);
    EXPECT(fake_gl_delete_fbos == deletedBefore + 1,
        "incomplete FBO name leaked (%d -> %d)", deletedBefore,
        fake_gl_delete_fbos);
    EXPECT(gX_RHI_GetDrawFBO() == 0 && gX_RHI_GetReadFBO() == 0,
        "incomplete FBO left stale cache (%u/%u)", gX_RHI_GetDrawFBO(),
        gX_RHI_GetReadFBO());

    gX_RHI_FBO_Delete(ok);
    EXPECT(gX_RHI_GetDrawFBO() == 0 && gX_RHI_GetReadFBO() == 0,
        "deleted FBO stayed cached");
    gX_RHI_Tex_Delete(color);
    gX_RHI_Tex_Delete(depth);
}

static void test_mutable_mip_storage(void)
{
    fake_gl_reset();
    gX_RHI_Tex_UnitInit();
    gX_U32 tex = gX_RHI_Tex_Create2D_ImmutableLevels(32, 32, 5,
        GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, NULL, "mutable_mips");
    EXPECT(tex != 0, "mutable mipped texture creation failed");
    EXPECT(gX_RHI_Tex_GetParam(tex, GL_TEXTURE_2D,
        GL_TEXTURE_MAX_LEVEL) == 4,
        "mutable fallback MAX_LEVEL is %d, want 4",
        gX_RHI_Tex_GetParam(tex, GL_TEXTURE_2D, GL_TEXTURE_MAX_LEVEL));
    EXPECT(fake_gl_tex_image_level_mask == 0x1F,
        "mutable fallback allocated levels 0x%x, want 0x1F",
        fake_gl_tex_image_level_mask);
    gX_RHI_Tex_Delete(tex);

    fake_gl_reset();
    tex = gX_RHI_Tex_Create2D_ImmutableLevels(32, 32, 40,
        GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, NULL, "mutable_clamp");
    EXPECT(tex != 0, "oversized mutable mip chain was rejected");
    EXPECT(gX_RHI_Tex_GetParam(tex, GL_TEXTURE_2D,
        GL_TEXTURE_MAX_LEVEL) == 5,
        "clamped MAX_LEVEL is %d, want 5",
        gX_RHI_Tex_GetParam(tex, GL_TEXTURE_2D, GL_TEXTURE_MAX_LEVEL));
    EXPECT(fake_gl_tex_image_level_mask == 0x3F,
        "clamped fallback allocated levels 0x%x, want 0x3F",
        fake_gl_tex_image_level_mask);
    gX_RHI_Tex_Delete(tex);

    fake_gl_reset();
    gX_U32 guard = gX_RHI_Tex_Create2D(8, 8, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "mutable_guard");
    EXPECT(guard != 0, "mutable guard texture creation failed");
    fake_gl_fail_tex_image = 1;
    tex = gX_RHI_Tex_Create2D_ImmutableLevels(32, 32, 5,
        GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, NULL, "mutable_fail");
    EXPECT(tex == 0, "image failure published a mutable texture");
    EXPECT(fake_gl_delete_textures == 1,
        "image failure leaked its texture name (%d)",
        fake_gl_delete_textures);
    GLint binding = 0;
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &binding);
    EXPECT(binding == (GLint)guard,
        "image failure left binding %d, want guard %u", binding, guard);
    fake_gl_fail_tex_image = 0;
    gX_RHI_Tex_Delete(guard);
}

static void test_split_bind_and_blit(void)
{
    fake_gl_reset();
    gX_U32 colorA = gX_RHI_Tex_Create2D(32, 32, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "A");
    gX_U32 colorB = gX_RHI_Tex_Create2D(32, 32, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "B");
    gX_RHI_FBO a = gX_RHI_FBO_Create(colorA, 0, "A");
    gX_RHI_FBO b = gX_RHI_FBO_Create(colorB, 0, "B");

    gX_RHI_BindDrawFBO(a);
    gX_RHI_BindReadFBO(b);
    EXPECT(gX_RHI_GetDrawFBO() == a && gX_RHI_GetReadFBO() == b,
        "split bind lost (%u/%u vs %u/%u)", gX_RHI_GetDrawFBO(),
        gX_RHI_GetReadFBO(), a, b);

    gX_RHI_Blit(b, a, 0, 0, 32, 32, 0, 0, 32, 32,
        GL_COLOR_BUFFER_BIT, GL_NEAREST);
    EXPECT(fake_gl_blit_count == 1, "blit did not reach GL");
    EXPECT(fake_gl_last_blit_src == (int)b,
        "blit source was %d, want %u", fake_gl_last_blit_src, b);
    EXPECT(fake_gl_last_blit_dst == (int)a,
        "blit destination was %d, want %u", fake_gl_last_blit_dst, a);
    EXPECT(gX_RHI_GetDrawFBO() == a && gX_RHI_GetReadFBO() == b,
        "blit destroyed the post-blit split binding (%u/%u)",
        gX_RHI_GetDrawFBO(), gX_RHI_GetReadFBO());

    gX_RHI_BindFBO(a);
    EXPECT(gX_RHI_GetDrawFBO() == a && gX_RHI_GetReadFBO() == a,
        "joint bind did not update both sides");
    gX_RHI_UnbindFBO();
    EXPECT(gX_RHI_GetDrawFBO() == 0 && gX_RHI_GetReadFBO() == 0,
        "unbind left a tracked FBO");

    gX_RHI_FBO_Delete(a);
    gX_RHI_FBO_Delete(b);
    gX_RHI_Tex_Delete(colorA);
    gX_RHI_Tex_Delete(colorB);
}

static void test_formatted_rt_teardown_split(void)
{
    fake_gl_reset();
    gX_RHI_Tex_UnitInit();
    gX_U32 colorA = gX_RHI_Tex_Create2D(32, 32, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "rt_color_a");
    gX_U32 depthA = gX_RHI_Tex_Create2D(32, 32, GL_DEPTH_COMPONENT24,
        GL_DEPTH_COMPONENT, GL_UNSIGNED_INT, NULL, "rt_depth_a");
    gX_U32 colorB = gX_RHI_Tex_Create2D(32, 32, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "rt_color_b");
    gX_U32 depthB = gX_RHI_Tex_Create2D(32, 32, GL_DEPTH_COMPONENT24,
        GL_DEPTH_COMPONENT, GL_UNSIGNED_INT, NULL, "rt_depth_b");
    gX_RHI_FBO a = gX_RHI_FBO_Create(colorA, depthA, "rt_a");
    gX_RHI_FBO b = gX_RHI_FBO_Create(colorB, depthB, "rt_b");
    EXPECT(a != 0 && b != 0 && colorA && depthA && colorB && depthB,
        "formatted-RT fixture creation failed");

    gX_RHI_Tex_SetUnitTarget(5, colorA, gX_RHI_TEXTURE_2D);
    gX_RHI_Tex_SetUnitTarget(6, depthA, gX_RHI_TEXTURE_2D);
    gX_RHI_BindDrawFBO(a);
    gX_RHI_BindReadFBO(b);
    int fboBefore = fake_gl_delete_fbos;
    int textureBefore = fake_gl_delete_textures;
    gX_RHI_FBO_DeleteWithAttachments(a, colorA, depthA);

    EXPECT(fake_gl_delete_fbos == fboBefore + 1,
        "formatted RT FBO delete missing (%d -> %d)", fboBefore,
        fake_gl_delete_fbos);
    EXPECT(fake_gl_delete_textures == textureBefore + 2,
        "formatted RT attachment deletes missing (%d -> %d)",
        textureBefore, fake_gl_delete_textures);
    EXPECT(gX_RHI_Tex_GetTarget(colorA) == 0,
        "deleted color stayed registered");
    EXPECT(gX_RHI_Tex_GetTarget(depthA) == 0,
        "deleted depth stayed registered");
    EXPECT(gX_RHI_Tex_GetBoundOnUnitTarget(5, gX_RHI_TEXTURE_2D) == 0,
        "deleted color stayed on unit 5");
    EXPECT(gX_RHI_Tex_GetBoundOnUnitTarget(6, gX_RHI_TEXTURE_2D) == 0,
        "deleted depth stayed on unit 6");

    GLint draw = -1, read = -1;
    glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw);
    glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read);
    EXPECT(draw == 0, "deleted draw FBO stayed bound (%d)", (int)draw);
    EXPECT(read == (GLint)b, "read binding not preserved (%d vs %u)",
        (int)read, b);
    EXPECT(gX_RHI_GetDrawFBO() == 0 && gX_RHI_GetReadFBO() == b,
        "split cache not restored (%u/%u vs 0/%u)",
        gX_RHI_GetDrawFBO(), gX_RHI_GetReadFBO(), b);

    gX_RHI_BindFBO(b);
    EXPECT(gX_RHI_FBO_IsComplete(), "surviving split FBO incomplete");
    gX_RHI_FBO_DeleteWithAttachments(b, colorB, depthB);
}

static void test_formatted_rt_teardown_borrowed(void)
{
    fake_gl_reset();
    gX_RHI_Tex_UnitInit();
    gX_U32 color = gX_RHI_Tex_Create2D(32, 32, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "rt_color");
    gX_U32 borrowed = gX_RHI_Tex_Create2D(32, 32, GL_DEPTH_COMPONENT24,
        GL_DEPTH_COMPONENT, GL_UNSIGNED_INT, NULL, "borrowed_depth");
    gX_RHI_FBO fbo = gX_RHI_FBO_Create(color, borrowed, "borrowed_rt");
    EXPECT(fbo != 0 && color && borrowed,
        "borrowed-depth fixture creation failed");
    gX_RHI_Tex_SetUnitTarget(7, borrowed, gX_RHI_TEXTURE_2D);
    gX_RHI_BindFBO(fbo);
    int textureBefore = fake_gl_delete_textures;
    gX_RHI_FBO_DeleteWithAttachments(fbo, color, 0);

    EXPECT(fake_gl_delete_textures == textureBefore + 1,
        "borrowed depth was deleted (%d -> %d)", textureBefore,
        fake_gl_delete_textures);
    EXPECT(gX_RHI_Tex_GetTarget(borrowed) == gX_RHI_TEXTURE_2D,
        "borrowed depth lost its target registration");
    EXPECT(gX_RHI_Tex_GetBoundOnUnitTarget(7, gX_RHI_TEXTURE_2D) == borrowed,
        "borrowed depth was evicted from unit 7");
    gX_RHI_BindFBO(0);
    gX_RHI_Tex_Delete(borrowed);
}

static void test_transactional_bundles(void)
{
    fake_gl_reset();
    gX_RHI_Tex_UnitInit();
    gX_U32 array = gX_RHI_Tex_CreateArrayDepth(64, 64, 4,
        GL_DEPTH_COMPONENT24, "array");
    EXPECT(array != 0, "array-depth helper failed");
    EXPECT(gX_RHI_Tex_GetTarget(array) == gX_RHI_TEXTURE_2D_ARRAY,
        "array-depth helper lost target %u", gX_RHI_Tex_GetTarget(array));

    gX_RHI_FBO prevA = gX_RHI_FBO_Create(0, 0, "prevA");
    gX_RHI_FBO prevB = gX_RHI_FBO_Create(0, 0, "prevB");
    gX_RHI_BindDrawFBO(prevA);
    gX_RHI_BindReadFBO(prevB);
    gX_RHI_FBO layer = gX_RHI_FBO_CreateLayerDepth(array, 0, "layer");
    EXPECT(layer != 0, "layer-depth FBO creation failed");
    EXPECT(gX_RHI_GetDrawFBO() == prevA && gX_RHI_GetReadFBO() == prevB,
        "layer-depth helper broke split restore (%u/%u vs %u/%u)",
        gX_RHI_GetDrawFBO(), gX_RHI_GetReadFBO(), prevA, prevB);
    gX_RHI_FBO_Delete(layer);
    gX_RHI_FBO_Delete(prevA);
    gX_RHI_FBO_Delete(prevB);
    gX_RHI_Tex_Delete(array);

    fake_gl_reset();
    fake_gl_fail_gen_texture = 1;
    EXPECT(gX_RHI_Tex_CreateArrayDepth(64, 64, 4,
        GL_DEPTH_COMPONENT24, "array") == 0,
        "texture name failure published an array");

    fake_gl_reset();
    fake_gl_fail_tex_storage = 1;
    EXPECT(gX_RHI_Tex_CreateArrayDepth(64, 64, 4,
        GL_DEPTH_COMPONENT24, "array") == 0,
        "storage failure published an array");
    EXPECT(fake_gl_delete_textures == 1,
        "storage failure leaked its texture name (%d)",
        fake_gl_delete_textures);
    EXPECT(gX_RHI_Tex_CreateMipped2D(32, 32, 6, GL_RGBA8, "hiz") == 0,
        "storage failure published a mipped texture");
    EXPECT(fake_gl_delete_textures == 2,
        "mipped storage failure leaked its name (%d)",
        fake_gl_delete_textures);

    fake_gl_reset();
    array = gX_RHI_Tex_CreateArrayDepth(64, 64, 4,
        GL_DEPTH_COMPONENT24, "array");
    fake_gl_fail_gen_fbo = 1;
    EXPECT(gX_RHI_FBO_CreateLayerDepth(array, 0, "layer") == 0,
        "FBO name failure published a layer FBO");
    fake_gl_fail_gen_fbo = 0;
    gX_RHI_Tex_Delete(array);

    fake_gl_reset();
    array = gX_RHI_Tex_CreateArrayDepth(64, 64, 4,
        GL_DEPTH_COMPONENT24, "array");
    fake_gl_incomplete_fbo = 1;
    EXPECT(gX_RHI_FBO_CreateLayerDepth(array, 0, "layer") == 0,
        "incomplete layer FBO was published");
    fake_gl_incomplete_fbo = 0;
    EXPECT(fake_gl_delete_fbos == 1,
        "incomplete layer FBO name leaked (%d)", fake_gl_delete_fbos);
    gX_RHI_Tex_Delete(array);
}

static void test_resolved_split_binding(void)
{
    fake_gl_reset();
    gX_RHI_Tex_UnitInit();
    gX_U32 color = gX_RHI_Tex_Create2D(32, 32, GL_RGBA8, GL_RGBA,
        GL_UNSIGNED_BYTE, NULL, "resolved");
    gX_RHI_FBO draw = gX_RHI_FBO_Create(color, 0, "draw");
    gX_RHI_FBO read = gX_RHI_FBO_Create(color, 0, "read");
    gX_RHI_BindDrawFBO(draw);
    gX_RHI_BindReadFBO(read);
    gX_RHI_InvalidateFBO();
    EXPECT(gX_RHI_GetReadFBO() == 0,
        "invalidated read cache did not report default");
    EXPECT(gX_RHI_GetReadFBOResolved() == read,
        "resolved read query lost %u (got %u)", read,
        gX_RHI_GetReadFBOResolved());
    EXPECT(gX_RHI_GetDrawFBOResolved() == draw,
        "resolved draw query lost %u (got %u)", draw,
        gX_RHI_GetDrawFBOResolved());
    EXPECT(gX_RHI_GetDrawFBOActual() == draw,
        "actual draw query lost %u (got %u)", draw,
        gX_RHI_GetDrawFBOActual());

    gX_U32 array = gX_RHI_Tex_CreateArrayDepth(64, 64, 4,
        GL_DEPTH_COMPONENT24, "array");
    gX_RHI_FBO layer = gX_RHI_FBO_CreateLayerDepth(array, 0, "layer");
    EXPECT(layer != 0, "resolved split layer-depth creation failed");
    EXPECT(gX_RHI_GetDrawFBO() == draw && gX_RHI_GetReadFBO() == read,
        "resolved split restore lost %u/%u (got %u/%u)", draw, read,
        gX_RHI_GetDrawFBO(), gX_RHI_GetReadFBO());

    gX_RHI_FBO_Delete(layer);
    gX_RHI_FBO_Delete(draw);
    gX_RHI_FBO_Delete(read);
    gX_RHI_Tex_Delete(color);
    gX_RHI_Tex_Delete(array);
}

static void test_empty_create(void)
{
    fake_gl_reset();
    gX_RHI_FBO black = gX_RHI_FBO_Create(0, 0, "black");
    EXPECT(black != 0, "colorless FBO creation failed");
    EXPECT(gX_RHI_FBO_IsComplete(), "colorless FBO reported incomplete");
    gX_RHI_FBO_Delete(black);
    EXPECT(fake_gl_delete_fbos == 1, "colorless FBO delete missing");
}

int main(void)
{
    test_registry_and_units();
    test_name_reuse();
    test_fbo_failures();
    test_transactional_bundles();
    test_mutable_mip_storage();
    test_split_bind_and_blit();
    test_formatted_rt_teardown_split();
    test_formatted_rt_teardown_borrowed();
    test_resolved_split_binding();
    test_empty_create();

    if (g_failures != 0) {
        fprintf(stderr, "RHI_FAKE_GL_CHECK: FAIL (%d assertions)\n", g_failures);
        return 1;
    }
    printf("RHI_FAKE_GL_CHECK: PASS scenarios=10 fbo_switches=%u\n",
        g_fboSwitches);
    return 0;
}
