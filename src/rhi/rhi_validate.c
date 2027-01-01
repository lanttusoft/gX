/**********************************************************************************************
*
*   [gX: src/rhi/rhi_validate.c]
*   gX — a game engine
*
*   Copyright (c) 2026 lanttu, opencode
*
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*   gX is free software: you can redistribute it and/or modify it under the
*   terms of the GNU General Public License as published by the Free Software
*   Foundation, either version 3 of the License, or (at your option) any later
*   version.
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/


//opencode: RHI Validation — per-draw GL state validation.
#include "rhi_validate.h"
#include "rhi.h"
#include "rhi_debug.h"
#include "rhi_gl.h"
#include "rhi_fbo.h"
#include "rhi_tex.h"
#include "rhi_caps.h"
#include "../common/log.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// ─── Global enable flag ───
gX_I1 g_rhiValidateEnabled = 0;
gX_I1 g_rhiValidateStrict = 0;
#ifndef GX_LEAN_RELEASE
gX_I1 g_rhiValidateSamplers = 0;
gX_I1 g_rhiValidateCompute = 0;
#endif

// ─── NaN check helpers ───
gX_I1 gX_RHI_Validate_IsNaN(gX_F32 value)
{
#ifdef _MSC_VER
    return _isnan(value) ? 1 : 0;
#else
    return isnan(value) ? 1 : 0;
#endif
}

gX_I1 gX_RHI_Validate_IsNaNv(const gX_F32 *values, gX_U32 count)
{
    if (!values) return 0;
    for (gX_U32 i = 0; i < count; i++) {
        if (gX_RHI_Validate_IsNaN(values[i])) return 1;
    }
    return 0;
}

// ─── Check program validity ───
static gX_I1 gX_Validate_Program(gX_U32 programId)
{
    if (programId == 0) {
        //opencode: error hints - validation warnings carry their recipe.
        const gX_I8 *hint = gX_RHI_Hint_For("program=0");
        if (hint) gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: program=0 — draw will be silently skipped | %s", hint);
        else gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: program=0 — draw will be silently skipped");
        return 0;
    }
    if (!glIsProgram((GLuint)programId)) {
        const gX_I8 *hint = gX_RHI_Hint_For("not a valid GL program");
        if (hint) gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: program %u is not a valid GL program (deleted?) | %s", programId, hint);
        else gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: program %u is not a valid GL program (deleted?)", programId);
        return 0;
    }
    return 1;
}

// ─── Check FBO completeness ───
static gX_I1 gX_Validate_FBO(gX_U32 drawFbo)
{
    if (drawFbo == 0) return 1; // default framebuffer — always complete
    if (gX_RHI_FBO_IsComplete()) return 1;
    // Query attachments for diagnostics
    GLint colorTex = 0, depthTex = 0;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
        GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &colorTex);
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT,
        GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &depthTex);
    const gX_I8 *fboHint = gX_RHI_Hint_For("INCOMPLETE");
    if (fboHint) gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: FBO %u INCOMPLETE (color=%d depth=%d) | %s", drawFbo, colorTex, depthTex, fboHint);
    else gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: FBO %u INCOMPLETE (color=%d depth=%d)", drawFbo, colorTex, depthTex);
    return 0;
}

// ─── Check viewport vs FBO size ───
static gX_I1 gX_Validate_Viewport(gX_U32 drawFbo, const gX_I8 *label)
{
    gX_I32 vp[4] = {0};
    glGetIntegerv(GL_VIEWPORT, vp);
    if (vp[2] <= 0 || vp[3] <= 0) {
        const gX_I8 *hint = gX_RHI_Hint_For("degenerate");
        if (hint) gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: viewport %dx%d is degenerate | %s", vp[2], vp[3], hint);
        else gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: viewport %dx%d is degenerate", vp[2], vp[3]);
        return 0;
    }
    if (drawFbo == 0) return 1; // default FB — no size comparison

    //opencode: Step-3-bis — query the attachment type before probing. A
    //   color renderbuffer has no texture level to compare, and binding a
    //   cubemap/multisample texture through TEXTURE_2D would create a probe
    //   error of our own. Pending errors are drained once by PreDraw.
    GLint colorTex = 0, colorType = 0;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
        GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &colorTex);
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
        GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &colorType);
    if (colorTex <= 0 || colorType != GL_TEXTURE) return 1;
    gX_U32 attTarget = gX_RHI_Tex_GetTarget((gX_U32)colorTex);
    if (attTarget != 0 && attTarget != (gX_U32)GL_TEXTURE_2D) return 1;

    GLint texLevel = 0;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
        GL_FRAMEBUFFER_ATTACHMENT_TEXTURE_LEVEL, &texLevel);
    //ai: GX-I171 — the probe is diagnostic; restore the active unit's 2D
    //    binding instead of leaving it cleared.
    GLint prevTex = 0;
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &prevTex);
    glBindTexture(GL_TEXTURE_2D, (GLuint)colorTex);
    GLint fboW = 0, fboH = 0;
    glGetTexLevelParameteriv(GL_TEXTURE_2D, texLevel, GL_TEXTURE_WIDTH, &fboW);
    glGetTexLevelParameteriv(GL_TEXTURE_2D, texLevel, GL_TEXTURE_HEIGHT, &fboH);
    glBindTexture(GL_TEXTURE_2D, (GLuint)prevTex);
    GLenum probeErr = glGetError();
    if (probeErr != GL_NO_ERROR) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_VALIDATE: viewport probe failed 0x%x before draw '%s'",
            probeErr, label ? label : "?");
        return 0;
    }
    if (vp[2] != fboW || vp[3] != fboH) {
        const gX_I8 *hint = gX_RHI_Hint_For("viewport");
        if (hint) gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: viewport %dx%d != FBO %u color tex %dx%d | %s", vp[2], vp[3], drawFbo, fboW, fboH, hint);
        else gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: viewport %dx%d != FBO %u color tex %dx%d", vp[2], vp[3], drawFbo, fboW, fboH);
        return 0;
    }
    return 1;
}

// ─── Check bound texture validity ───
static gX_I1 gX_Validate_Textures(gX_I0)
{
    static const gX_U32 targets[] = {
        gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_3D, gX_RHI_TEXTURE_CUBE_MAP,
        gX_RHI_TEXTURE_2D_ARRAY, gX_RHI_TEXTURE_2D_MULTISAMPLE
    };
    gX_I1 ok = 1;
    //opencode: iterate all engine texture units (up to 31) — the engine binds
    //   shadow maps at 8, IBL at 16, CSM at 22, cookies at 23, etc. Check
    //   every tracked target, not only the first binding on the unit.
    for (gX_U32 ui = 0; ui < GX_RHI_MAX_TEX_UNITS; ui++) {
        gX_U32 checked = 0;
        for (gX_U32 ti = 0; ti < sizeof(targets) / sizeof(targets[0]); ti++) {
            gX_U32 tid = gX_RHI_Tex_GetBoundOnUnitTarget(ui, targets[ti]);
            if (tid == 0) continue;
            checked++;
            if (!glIsTexture((GLuint)tid)) {
                const gX_I8 *hint = gX_RHI_Hint_For("deleted texture");
                if (hint) gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: unit %u bound to invalid tex %u (deleted?) | %s", ui, tid, hint);
                else gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: unit %u bound to invalid tex %u (deleted?)", ui, tid);
                ok = 0;
            }
        }
        if (checked == 0) {
            gX_U32 tid = gX_RHI_Tex_GetBoundOnUnit(ui);
            if (tid != 0 && !glIsTexture((GLuint)tid)) {
                const gX_I8 *hint = gX_RHI_Hint_For("deleted texture");
                if (hint) gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: unit %u bound to invalid tex %u (deleted?) | %s", ui, tid, hint);
                else gX_TraceLog(gX_LOG_WARNING, "RHI_VALIDATE: unit %u bound to invalid tex %u (deleted?)", ui, tid);
                ok = 0;
            }
        }
    }
    return ok;
}

#ifndef GX_LEAN_RELEASE
//ai: GX-I171 — resolve the active program's sampler uniforms and verify the
//    live unit's target/format; the descriptor cache is invalidated by RHI
//    binds, sampler-uniform uploads and program deletion.
// ─── Sampler target/format validation ───
typedef enum {
    GX_VALIDATE_SAMPLER_FLOAT = 0,
    GX_VALIDATE_SAMPLER_INT,
    GX_VALIDATE_SAMPLER_UINT,
    GX_VALIDATE_SAMPLER_SHADOW
} gX_ValidateSamplerClass;

typedef struct {
    GLint location;
    GLint size;
    GLenum type;
    gX_I8 name[96];
} gX_ValidateSamplerUniform;

#define GX_VALIDATE_SAMPLER_MAX 32
#define GX_VALIDATE_SAMPLER_WARN_MAX 64

typedef struct {
    GLuint program;
    GLint count;
    gX_I1 valid;
    gX_I1 checked;
    gX_I1 ok;
    gX_U64 epoch;
    gX_ValidateSamplerUniform items[GX_VALIDATE_SAMPLER_MAX];
} gX_ValidateSamplerCache;

static gX_ValidateSamplerCache s_samplerCache;
static gX_U64 s_samplerEpoch = 1;
static gX_U32 s_samplerWarned[GX_VALIDATE_SAMPLER_WARN_MAX];
static gX_I32 s_samplerWarnedCount;
static gX_I1 s_samplerOverflowWarned;
static gX_I1 s_samplerWasEnabled;

static gX_I1 gX_Validate_SamplerShape(GLenum type, GLenum *target,
    GLenum *binding, gX_ValidateSamplerClass *cls)
{
    *target = 0;
    *binding = 0;
    *cls = GX_VALIDATE_SAMPLER_FLOAT;
    switch (type) {
        case GL_SAMPLER_1D:
            *target = GL_TEXTURE_1D; *binding = GL_TEXTURE_BINDING_1D;
            return 1;
        case GL_SAMPLER_2D:
            *target = GL_TEXTURE_2D; *binding = GL_TEXTURE_BINDING_2D;
            return 1;
        case GL_SAMPLER_3D:
            *target = GL_TEXTURE_3D; *binding = GL_TEXTURE_BINDING_3D;
            return 1;
        case GL_SAMPLER_CUBE:
            *target = GL_TEXTURE_CUBE_MAP;
            *binding = GL_TEXTURE_BINDING_CUBE_MAP;
            return 1;
        case GL_SAMPLER_2D_SHADOW:
            *target = GL_TEXTURE_2D; *binding = GL_TEXTURE_BINDING_2D;
            *cls = GX_VALIDATE_SAMPLER_SHADOW;
            return 1;
        case GL_SAMPLER_2D_ARRAY:
            *target = GL_TEXTURE_2D_ARRAY;
            *binding = GL_TEXTURE_BINDING_2D_ARRAY;
            return 1;
        case GL_SAMPLER_2D_ARRAY_SHADOW:
            *target = GL_TEXTURE_2D_ARRAY;
            *binding = GL_TEXTURE_BINDING_2D_ARRAY;
            *cls = GX_VALIDATE_SAMPLER_SHADOW;
            return 1;
        case GL_SAMPLER_CUBE_SHADOW:
            *target = GL_TEXTURE_CUBE_MAP;
            *binding = GL_TEXTURE_BINDING_CUBE_MAP;
            *cls = GX_VALIDATE_SAMPLER_SHADOW;
            return 1;
        case GL_SAMPLER_CUBE_MAP_ARRAY:
            *target = GL_TEXTURE_CUBE_MAP_ARRAY;
            *binding = GL_TEXTURE_BINDING_CUBE_MAP_ARRAY;
            return 1;
        case GL_SAMPLER_CUBE_MAP_ARRAY_SHADOW:
            *target = GL_TEXTURE_CUBE_MAP_ARRAY;
            *binding = GL_TEXTURE_BINDING_CUBE_MAP_ARRAY;
            *cls = GX_VALIDATE_SAMPLER_SHADOW;
            return 1;
        case GL_SAMPLER_2D_MULTISAMPLE:
            *target = GL_TEXTURE_2D_MULTISAMPLE;
            *binding = GL_TEXTURE_BINDING_2D_MULTISAMPLE;
            return 1;
        case GL_INT_SAMPLER_1D:
            *target = GL_TEXTURE_1D; *binding = GL_TEXTURE_BINDING_1D;
            *cls = GX_VALIDATE_SAMPLER_INT;
            return 1;
        case GL_INT_SAMPLER_2D:
            *target = GL_TEXTURE_2D; *binding = GL_TEXTURE_BINDING_2D;
            *cls = GX_VALIDATE_SAMPLER_INT;
            return 1;
        case GL_INT_SAMPLER_3D:
            *target = GL_TEXTURE_3D; *binding = GL_TEXTURE_BINDING_3D;
            *cls = GX_VALIDATE_SAMPLER_INT;
            return 1;
        case GL_INT_SAMPLER_CUBE:
            *target = GL_TEXTURE_CUBE_MAP;
            *binding = GL_TEXTURE_BINDING_CUBE_MAP;
            *cls = GX_VALIDATE_SAMPLER_INT;
            return 1;
        case GL_INT_SAMPLER_2D_ARRAY:
            *target = GL_TEXTURE_2D_ARRAY;
            *binding = GL_TEXTURE_BINDING_2D_ARRAY;
            *cls = GX_VALIDATE_SAMPLER_INT;
            return 1;
        case GL_INT_SAMPLER_CUBE_MAP_ARRAY:
            *target = GL_TEXTURE_CUBE_MAP_ARRAY;
            *binding = GL_TEXTURE_BINDING_CUBE_MAP_ARRAY;
            *cls = GX_VALIDATE_SAMPLER_INT;
            return 1;
        case GL_INT_SAMPLER_2D_MULTISAMPLE:
            *target = GL_TEXTURE_2D_MULTISAMPLE;
            *binding = GL_TEXTURE_BINDING_2D_MULTISAMPLE;
            *cls = GX_VALIDATE_SAMPLER_INT;
            return 1;
        case GL_UNSIGNED_INT_SAMPLER_1D:
            *target = GL_TEXTURE_1D; *binding = GL_TEXTURE_BINDING_1D;
            *cls = GX_VALIDATE_SAMPLER_UINT;
            return 1;
        case GL_UNSIGNED_INT_SAMPLER_2D:
            *target = GL_TEXTURE_2D; *binding = GL_TEXTURE_BINDING_2D;
            *cls = GX_VALIDATE_SAMPLER_UINT;
            return 1;
        case GL_UNSIGNED_INT_SAMPLER_3D:
            *target = GL_TEXTURE_3D; *binding = GL_TEXTURE_BINDING_3D;
            *cls = GX_VALIDATE_SAMPLER_UINT;
            return 1;
        case GL_UNSIGNED_INT_SAMPLER_CUBE:
            *target = GL_TEXTURE_CUBE_MAP;
            *binding = GL_TEXTURE_BINDING_CUBE_MAP;
            *cls = GX_VALIDATE_SAMPLER_UINT;
            return 1;
        case GL_UNSIGNED_INT_SAMPLER_2D_ARRAY:
            *target = GL_TEXTURE_2D_ARRAY;
            *binding = GL_TEXTURE_BINDING_2D_ARRAY;
            *cls = GX_VALIDATE_SAMPLER_UINT;
            return 1;
        case GL_UNSIGNED_INT_SAMPLER_CUBE_MAP_ARRAY:
            *target = GL_TEXTURE_CUBE_MAP_ARRAY;
            *binding = GL_TEXTURE_BINDING_CUBE_MAP_ARRAY;
            *cls = GX_VALIDATE_SAMPLER_UINT;
            return 1;
        case GL_UNSIGNED_INT_SAMPLER_2D_MULTISAMPLE:
            *target = GL_TEXTURE_2D_MULTISAMPLE;
            *binding = GL_TEXTURE_BINDING_2D_MULTISAMPLE;
            *cls = GX_VALIDATE_SAMPLER_UINT;
            return 1;
        default:
            return 0;
    }
}

static const gX_I8 *gX_Validate_SamplerClassName(gX_ValidateSamplerClass cls)
{
    switch (cls) {
        case GX_VALIDATE_SAMPLER_INT: return "int";
        case GX_VALIDATE_SAMPLER_UINT: return "uint";
        case GX_VALIDATE_SAMPLER_SHADOW: return "shadow";
        default: return "float";
    }
}

static const gX_I8 *gX_Validate_TargetName(GLenum target)
{
    switch (target) {
        case GL_TEXTURE_1D: return "1D";
        case GL_TEXTURE_2D: return "2D";
        case GL_TEXTURE_3D: return "3D";
        case GL_TEXTURE_CUBE_MAP: return "cube";
        case GL_TEXTURE_2D_ARRAY: return "2D array";
        case GL_TEXTURE_CUBE_MAP_ARRAY: return "cube array";
        case GL_TEXTURE_2D_MULTISAMPLE: return "2D multisample";
        default: return "unknown";
    }
}

static GLenum gX_Validate_SamplerQueryTarget(GLenum target)
{
    if (target == GL_TEXTURE_CUBE_MAP) return GL_TEXTURE_CUBE_MAP_POSITIVE_X;
    return target;
}

static gX_I1 gX_Validate_SamplerDepthFormat(GLint format)
{
    switch (format) {
        case GL_DEPTH_COMPONENT:
        case GL_DEPTH_COMPONENT16:
        case GL_DEPTH_COMPONENT24:
        case GL_DEPTH_COMPONENT32:
        case GL_DEPTH_COMPONENT32F:
        case GL_DEPTH24_STENCIL8:
        case GL_DEPTH32F_STENCIL8:
            return 1;
        default:
            return 0;
    }
}

static gX_I0 gX_Validate_SamplerReport(GLuint program, GLint location,
    gX_U32 kind, GLint unit, const gX_I8 *text)
{
    gX_U32 unitKey = unit < 0 ? 0xFFFFFFFFu : (gX_U32)unit;
    gX_U32 key = (gX_U32)program * 2654435761u
        ^ (gX_U32)location * 40503u ^ unitKey * 31u ^ kind;
    for (gX_I32 i = 0; i < s_samplerWarnedCount; i++) {
        if (s_samplerWarned[i] == key) return;
    }
    if (s_samplerWarnedCount < GX_VALIDATE_SAMPLER_WARN_MAX)
        s_samplerWarned[s_samplerWarnedCount++] = key;
    const gX_I8 *hint = gX_RHI_Hint_For((const gX_I8 *)"RHI_VALIDATE: sampler");
    if (hint) gX_TraceLog(gX_LOG_WARNING, "%s | %s", text, hint);
    else gX_TraceLog(gX_LOG_WARNING, "%s", text);
}

static gX_I0 gX_Validate_SamplerLabel(
    const gX_ValidateSamplerUniform *item, GLint element, gX_I8 *out,
    gX_I32 outSize)
{
    if (item->size > 1)
        snprintf((char *)out, (size_t)outSize, "%s[%d]", item->name, element);
    else
        snprintf((char *)out, (size_t)outSize, "%s", item->name);
}

static gX_I0 gX_Validate_SamplerRebuild(GLuint program, GLint uniformCount)
{
    s_samplerCache.program = program;
    s_samplerCache.count = 0;
    s_samplerCache.valid = 0;
    s_samplerCache.checked = 0;
    s_samplerCache.ok = 1;
    s_samplerCache.epoch = 0;
    for (GLint i = 0; i < uniformCount; i++) {
        gX_I8 name[96] = {0};
        GLint size = 0;
        GLenum type = 0;
        GLenum target = 0;
        GLenum binding = 0;
        gX_ValidateSamplerClass cls = GX_VALIDATE_SAMPLER_FLOAT;
        glGetActiveUniform(program, (GLuint)i, (GLsizei)sizeof(name), NULL,
            &size, &type, (GLchar *)name);
        if (!gX_Validate_SamplerShape(type, &target, &binding, &cls))
            continue;
        if (s_samplerCache.count >= GX_VALIDATE_SAMPLER_MAX) {
            if (!s_samplerOverflowWarned) {
                s_samplerOverflowWarned = 1;
                gX_TraceLog(gX_LOG_WARNING,
                    "RHI_VALIDATE: sampler cache full at %d uniforms; "
                    "remaining samplers are not checked",
                    GX_VALIDATE_SAMPLER_MAX);
            }
            break;
        }
        GLint location = glGetUniformLocation(program, name);
        if (location < 0) continue;
        gX_ValidateSamplerUniform *item =
            &s_samplerCache.items[s_samplerCache.count++];
        item->location = location;
        item->size = size > 0 ? size : 1;
        item->type = type;
        snprintf((char *)item->name, sizeof(item->name), "%s", name);
        gX_I8 *bracket = strrchr((char *)item->name, '[');
        if (bracket && strcmp(bracket, "[0]") == 0) *bracket = 0;
    }
    s_samplerCache.valid = 1;
}

gX_I0 gX_RHI_Validate_SamplerDirty(void)
{
    s_samplerEpoch++;
}

gX_I0 gX_RHI_Validate_SamplerUniformChanged(gX_I32 location, gX_I32 count)
{
    if (!g_rhiValidateSamplers || !g_rhiValidateEnabled
        || !s_samplerCache.valid || s_samplerCache.count == 0 || count <= 0)
        return;
    GLint program = 0;
    glGetIntegerv(GL_CURRENT_PROGRAM, &program);
    if ((GLuint)program != s_samplerCache.program) return;
    for (gX_I32 i = 0; i < s_samplerCache.count; i++) {
        GLint base = s_samplerCache.items[i].location;
        GLint size = s_samplerCache.items[i].size;
        if (location < base + size && location + count > base) {
            s_samplerEpoch++;
            return;
        }
    }
}

gX_I0 gX_RHI_Validate_ProgramDeleted(gX_U32 program)
{
    if (!s_samplerCache.valid || s_samplerCache.program != (GLuint)program)
        return;
    s_samplerCache.valid = 0;
    s_samplerCache.checked = 0;
    s_samplerCache.epoch = 0;
    s_samplerEpoch++;
}

gX_I1 gX_RHI_Validate_Samplers(const gX_I8 *label)
{
    if (!g_rhiValidateSamplers || !g_rhiValidateEnabled) {
        s_samplerWasEnabled = 0;
        return 1;
    }
    if (!s_samplerWasEnabled) {
        s_samplerWasEnabled = 1;
        s_samplerEpoch++;
    }
    GLint program = 0;
    glGetIntegerv(GL_CURRENT_PROGRAM, &program);
    if (program == 0) return 1;
    if (!s_samplerCache.valid || s_samplerCache.program != (GLuint)program) {
        if (!glIsProgram((GLuint)program)) return 1;
        GLint uniformCount = 0;
        glGetProgramiv((GLuint)program, GL_ACTIVE_UNIFORMS, &uniformCount);
        gX_Validate_SamplerRebuild((GLuint)program, uniformCount);
    }
    if (s_samplerCache.checked && s_samplerCache.epoch == s_samplerEpoch)
        return s_samplerCache.ok;

    gX_U64 epoch = s_samplerEpoch;
    GLint maxUnits = 0;
    glGetIntegerv(GL_MAX_COMBINED_TEXTURE_IMAGE_UNITS, &maxUnits);
    GLint activeUnit = 0;
    glGetIntegerv(GL_ACTIVE_TEXTURE, &activeUnit);
    GLint savedUnit = activeUnit;
    gX_I1 ok = 1;
    for (gX_I32 i = 0; i < s_samplerCache.count; i++) {
        gX_ValidateSamplerUniform *item = &s_samplerCache.items[i];
        GLenum target = 0;
        GLenum bindingPname = 0;
        gX_ValidateSamplerClass cls = GX_VALIDATE_SAMPLER_FLOAT;
        gX_Validate_SamplerShape(item->type, &target, &bindingPname, &cls);
        for (GLint element = 0; element < item->size; element++) {
            GLint location = item->location + element;
            GLint unit = -1;
            gX_I8 samplerName[96] = {0};
            gX_I8 text[320] = {0};
            gX_Validate_SamplerLabel(item, element, samplerName,
                (gX_I32)sizeof(samplerName));
            glGetUniformiv((GLuint)program, location, &unit);
            if (unit < 0 || unit >= maxUnits) {
                snprintf((char *)text, sizeof(text),
                    "RHI_VALIDATE: sampler '%s' unit=%d out of range [0,%d) "
                    "before draw '%s'", samplerName, unit, maxUnits,
                    label ? label : "?");
                gX_Validate_SamplerReport((GLuint)program, location, 1, unit,
                    text);
                ok = 0;
                continue;
            }
            GLint wantedUnit = GL_TEXTURE0 + unit;
            if (activeUnit != wantedUnit) {
                glActiveTexture((GLenum)wantedUnit);
                activeUnit = wantedUnit;
            }
            GLint binding = 0;
            glGetIntegerv(bindingPname, &binding);
            if (binding == 0) {
                snprintf((char *)text, sizeof(text),
                    "RHI_VALIDATE: sampler '%s' unit=%d expects a %s texture "
                    "but none is bound before draw '%s'", samplerName, unit,
                    gX_Validate_TargetName(target), label ? label : "?");
                gX_Validate_SamplerReport((GLuint)program, location, 2, unit,
                    text);
                ok = 0;
                continue;
            }
            GLboolean isTexture = glIsTexture((GLuint)binding);
            if (!isTexture) {
                snprintf((char *)text, sizeof(text),
                    "RHI_VALIDATE: sampler '%s' unit=%d bound texture %d is "
                    "not valid (deleted?) before draw '%s'", samplerName, unit,
                    binding, label ? label : "?");
                gX_Validate_SamplerReport((GLuint)program, location, 3, unit,
                    text);
                ok = 0;
                continue;
            }
            GLint internalFormat = 0;
            GLenum queryTarget = gX_Validate_SamplerQueryTarget(target);
            glGetTexLevelParameteriv(queryTarget, 0, GL_TEXTURE_INTERNAL_FORMAT,
                &internalFormat);
            if (cls == GX_VALIDATE_SAMPLER_SHADOW) {
                if (!gX_Validate_SamplerDepthFormat(internalFormat)) {
                    snprintf((char *)text, sizeof(text),
                        "RHI_VALIDATE: sampler '%s' unit=%d shadow sampler "
                        "on non-depth format 0x%x before draw '%s'",
                        samplerName, unit, internalFormat,
                        label ? label : "?");
                    gX_Validate_SamplerReport((GLuint)program, location, 4,
                        unit, text);
                    ok = 0;
                }
                continue;
            }
            GLint redType = 0;
            glGetTexLevelParameteriv(queryTarget, 0, GL_TEXTURE_RED_TYPE,
                &redType);
            if (redType == 0) continue;
            gX_I1 mismatch = 0;
            if (cls == GX_VALIDATE_SAMPLER_FLOAT)
                mismatch = redType == GL_INT || redType == GL_UNSIGNED_INT;
            else if (cls == GX_VALIDATE_SAMPLER_INT)
                mismatch = redType != GL_INT;
            else if (cls == GX_VALIDATE_SAMPLER_UINT)
                mismatch = redType != GL_UNSIGNED_INT;
            if (mismatch) {
                snprintf((char *)text, sizeof(text),
                    "RHI_VALIDATE: sampler '%s' unit=%d %s sampler on format "
                    "0x%x (red type 0x%x) before draw '%s'", samplerName, unit,
                    gX_Validate_SamplerClassName(cls), internalFormat, redType,
                    label ? label : "?");
                gX_Validate_SamplerReport((GLuint)program, location, 5, unit,
                    text);
                ok = 0;
            }
        }
    }
    if (activeUnit != savedUnit) glActiveTexture((GLenum)savedUnit);
    s_samplerCache.epoch = epoch;
    s_samplerCache.checked = 1;
    s_samplerCache.ok = ok;
    return ok;
}

//ai: GX-I171 — compute-dispatch ownership preflight. Active SSBO blocks and
//    image uniforms must have live bindings before dispatch; a too-small SSBO
//    is rejected before the driver sees it. Deduplicated once per program and
//    resource.
static gX_U32 s_computeWarned[64];
static gX_I32 s_computeWarnedCount;
static GLint s_maxComputeSsboBindings = -1;
static GLint s_maxComputeImageUnits = -1;

static gX_I1 gX_Validate_ComputeWarnOnce(gX_U32 program, gX_U32 code,
    gX_I32 index)
{
    gX_U32 key = program * 2654435761u ^ code * 40503u
        ^ (gX_U32)index * 31u;
    for (gX_I32 i = 0; i < s_computeWarnedCount; i++) {
        if (s_computeWarned[i] == key) return 0;
    }
    if (s_computeWarnedCount < 64)
        s_computeWarned[s_computeWarnedCount++] = key;
    return 1;
}

static gX_I1 gX_Validate_ComputeImageType(GLenum type)
{
    switch (type) {
        case GL_IMAGE_1D: case GL_IMAGE_2D: case GL_IMAGE_3D:
        case GL_IMAGE_2D_RECT: case GL_IMAGE_CUBE: case GL_IMAGE_BUFFER:
        case GL_IMAGE_1D_ARRAY: case GL_IMAGE_2D_ARRAY:
        case GL_IMAGE_CUBE_MAP_ARRAY: case GL_IMAGE_2D_MULTISAMPLE:
        case GL_IMAGE_2D_MULTISAMPLE_ARRAY:
        case GL_INT_IMAGE_1D: case GL_INT_IMAGE_2D: case GL_INT_IMAGE_3D:
        case GL_INT_IMAGE_2D_RECT: case GL_INT_IMAGE_CUBE:
        case GL_INT_IMAGE_BUFFER: case GL_INT_IMAGE_1D_ARRAY:
        case GL_INT_IMAGE_2D_ARRAY: case GL_INT_IMAGE_CUBE_MAP_ARRAY:
        case GL_INT_IMAGE_2D_MULTISAMPLE:
        case GL_INT_IMAGE_2D_MULTISAMPLE_ARRAY:
        case GL_UNSIGNED_INT_IMAGE_1D: case GL_UNSIGNED_INT_IMAGE_2D:
        case GL_UNSIGNED_INT_IMAGE_3D:
        case GL_UNSIGNED_INT_IMAGE_2D_RECT:
        case GL_UNSIGNED_INT_IMAGE_CUBE:
        case GL_UNSIGNED_INT_IMAGE_BUFFER:
        case GL_UNSIGNED_INT_IMAGE_1D_ARRAY:
        case GL_UNSIGNED_INT_IMAGE_2D_ARRAY:
        case GL_UNSIGNED_INT_IMAGE_CUBE_MAP_ARRAY:
        case GL_UNSIGNED_INT_IMAGE_2D_MULTISAMPLE:
        case GL_UNSIGNED_INT_IMAGE_2D_MULTISAMPLE_ARRAY:
            return 1;
        default:
            return 0;
    }
}

gX_I1 gX_RHI_Validate_Compute(const gX_I8 *label)
{
    if (!g_rhiValidateCompute || !g_rhiValidateEnabled) return 1;
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (!caps || !caps->hasCompute || !caps->hasSSBO) return 1;
    if (!glGetProgramInterfaceiv || !glGetProgramResourceiv
        || !glGetProgramResourceName || !glGetInteger64i_v)
        return 1;
    GLint program = 0;
    glGetIntegerv(GL_CURRENT_PROGRAM, &program);
    if (program == 0) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_VALIDATE: compute '%s' has no program",
            label ? label : "?");
        return 0;
    }
    if (s_maxComputeSsboBindings < 0) {
        glGetIntegerv(GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS,
            &s_maxComputeSsboBindings);
        if (s_maxComputeSsboBindings < 0) s_maxComputeSsboBindings = 0;
    }
    if (s_maxComputeImageUnits < 0) {
        glGetIntegerv(GL_MAX_IMAGE_UNITS, &s_maxComputeImageUnits);
        if (s_maxComputeImageUnits < 0) s_maxComputeImageUnits = 0;
    }
    gX_I1 ok = 1;
    GLint blockCount = 0;
    glGetProgramInterfaceiv((GLuint)program, GL_SHADER_STORAGE_BLOCK,
        GL_ACTIVE_RESOURCES, &blockCount);
    for (GLint i = 0; i < blockCount; i++) {
        gX_I8 name[256] = {0};
        GLenum properties[2] = {GL_BUFFER_BINDING, GL_BUFFER_DATA_SIZE};
        GLint values[2] = {0, 0};
        glGetProgramResourceName((GLuint)program, GL_SHADER_STORAGE_BLOCK,
            (GLuint)i, (GLsizei)sizeof(name), NULL, (GLchar *)name);
        glGetProgramResourceiv((GLuint)program, GL_SHADER_STORAGE_BLOCK,
            (GLuint)i, 2, properties, 2, NULL, values);
        GLint binding = values[0];
        GLint required = values[1];
        if (binding < 0 || binding >= s_maxComputeSsboBindings) {
            if (gX_Validate_ComputeWarnOnce((gX_U32)program, 1, i)) {
                gX_TraceLog(gX_LOG_WARNING,
                    "RHI_VALIDATE: compute '%s' SSBO '%s' binding=%d is "
                    "out of range [0,%d)", label ? label : "?",
                    name, binding, s_maxComputeSsboBindings);
            }
            ok = 0;
            continue;
        }
        GLint bound = 0;
        glGetIntegeri_v(GL_SHADER_STORAGE_BUFFER_BINDING, (GLuint)binding,
            &bound);
        if (bound == 0) {
            if (gX_Validate_ComputeWarnOnce((gX_U32)program, 2, i)) {
                gX_TraceLog(gX_LOG_WARNING,
                    "RHI_VALIDATE: compute '%s' SSBO '%s' binding=%d has no "
                    "buffer", label ? label : "?", name, binding);
            }
            ok = 0;
            continue;
        }
        if (!glIsBuffer((GLuint)bound)) {
            if (gX_Validate_ComputeWarnOnce((gX_U32)program, 3, i)) {
                gX_TraceLog(gX_LOG_WARNING,
                    "RHI_VALIDATE: compute '%s' SSBO '%s' binding=%d buffer=%d "
                    "is not live", label ? label : "?", name, binding, bound);
            }
            ok = 0;
            continue;
        }
        if (required > 0) {
            GLint64 rangeSize = 0;
            glGetInteger64i_v(GL_SHADER_STORAGE_BUFFER_SIZE,
                (GLuint)binding, &rangeSize);
            GLint64 capacity = rangeSize;
            if (capacity <= 0) {
                GLint generic = 0;
                GLint fullSize = 0;
                glGetIntegerv(GL_SHADER_STORAGE_BUFFER_BINDING, &generic);
                glBindBuffer(GL_SHADER_STORAGE_BUFFER, (GLuint)bound);
                glGetBufferParameteriv(GL_SHADER_STORAGE_BUFFER,
                    GL_BUFFER_SIZE, &fullSize);
                glBindBuffer(GL_SHADER_STORAGE_BUFFER, (GLuint)generic);
                capacity = fullSize;
            }
            if (capacity < (GLint64)required) {
                if (gX_Validate_ComputeWarnOnce((gX_U32)program, 4, i)) {
                    gX_TraceLog(gX_LOG_WARNING,
                        "RHI_VALIDATE: compute '%s' SSBO '%s' binding=%d "
                        "size=%lld < required=%d", label ? label : "?", name,
                        binding, (long long)capacity, required);
                }
                ok = 0;
            }
        }
    }
    GLint uniformCount = 0;
    glGetProgramiv((GLuint)program, GL_ACTIVE_UNIFORMS, &uniformCount);
    for (GLint i = 0; i < uniformCount; i++) {
        gX_I8 name[256] = {0};
        GLint size = 0;
        GLenum type = 0;
        glGetActiveUniform((GLuint)program, (GLuint)i, (GLsizei)sizeof(name),
            NULL, &size, &type, (GLchar *)name);
        if (!gX_Validate_ComputeImageType(type)) continue;
        for (GLint element = 0; element < size; element++) {
            gX_I8 elementName[320] = {0};
            if (size > 1) {
                gX_I8 base[256] = {0};
                snprintf((char *)base, sizeof(base), "%s", name);
                gX_I8 *bracket = strrchr((char *)base, '[');
                if (bracket && strcmp(bracket, "[0]") == 0) *bracket = 0;
                snprintf((char *)elementName, sizeof(elementName),
                    "%s[%d]", base, element);
            } else {
                snprintf((char *)elementName, sizeof(elementName), "%s",
                    name);
            }
            GLint location = glGetUniformLocation((GLuint)program,
                elementName);
            if (location < 0) continue;
            GLint unit = -1;
            glGetUniformiv((GLuint)program, location, &unit);
            if (unit < 0 || unit >= s_maxComputeImageUnits) {
                if (gX_Validate_ComputeWarnOnce((gX_U32)program, 5, location)) {
                    gX_TraceLog(gX_LOG_WARNING,
                        "RHI_VALIDATE: compute '%s' image '%s[%d]' unit=%d is "
                        "out of range [0,%d)", label ? label : "?", name,
                        element, unit, s_maxComputeImageUnits);
                }
                ok = 0;
                continue;
            }
            GLint texture = 0;
            glGetIntegeri_v(GL_IMAGE_BINDING_NAME, (GLuint)unit, &texture);
            if (texture == 0) {
                if (gX_Validate_ComputeWarnOnce((gX_U32)program, 6, location)) {
                    gX_TraceLog(gX_LOG_WARNING,
                        "RHI_VALIDATE: compute '%s' image '%s[%d]' unit=%d is "
                        "unbound", label ? label : "?", name, element, unit);
                }
                ok = 0;
            } else if (!glIsTexture((GLuint)texture)) {
                if (gX_Validate_ComputeWarnOnce((gX_U32)program, 7, location)) {
                    gX_TraceLog(gX_LOG_WARNING,
                        "RHI_VALIDATE: compute '%s' image '%s[%d]' unit=%d "
                        "texture=%d is not live", label ? label : "?", name,
                        element, unit, texture);
                }
                ok = 0;
            }
        }
    }
    if (!ok) {
        if (g_rhiValidateStrict) {
            if (gX_Validate_ComputeWarnOnce((gX_U32)program, 8, 0)) {
                const gX_I8 *hint = gX_RHI_Hint_For(
                    (const gX_I8 *)"RHI_VALIDATE: compute");
                if (hint) {
                    gX_TraceLog(gX_LOG_WARNING,
                        "RHI_VALIDATE: compute '%s' dispatch skipped | %s",
                        label ? label : "?", hint);
                } else {
                    gX_TraceLog(gX_LOG_WARNING,
                        "RHI_VALIDATE: compute '%s' dispatch skipped",
                        label ? label : "?");
                }
            }
        } else if (gX_Validate_ComputeWarnOnce((gX_U32)program, 9, 0)) {
            gX_TraceLog(gX_LOG_WARNING,
                "RHI_VALIDATE: compute '%s' reported issues; submission "
                "continues (use GX_VALIDATE=2 to skip)",
                label ? label : "?");
        }
        if (!g_rhiValidateStrict) return 1;
    }
    return ok;
}
#endif

#ifndef GX_LEAN_RELEASE
// ─── NaN injection test — deliberately set float uniforms to NaN ───
//   Used to verify that NaN detection works. Only runs when validation is
//   enabled; uploads use the active uniform's real type and restore the
//   previous program.
static gX_I32 gX_Validate_NaNComponents(GLenum type)
{
    switch (type) {
        case GL_FLOAT: return 1;
        case GL_FLOAT_VEC2: return 2;
        case GL_FLOAT_VEC3: return 3;
        case GL_FLOAT_VEC4: return 4;
        case GL_FLOAT_MAT2: return 4;
        case GL_FLOAT_MAT3: return 9;
        case GL_FLOAT_MAT4: return 16;
        default: return 0;
    }
}

static gX_I1 gX_Validate_NaNInjectUniform(GLint location, GLenum type,
    GLint size)
{
    gX_I32 components = gX_Validate_NaNComponents(type);
    if (location < 0 || components == 0) return 0;
    if (size < 1) size = 1;
    gX_U32 count = (gX_U32)(components * size);
    gX_F32 *values = (gX_F32 *)malloc((size_t)count * sizeof(*values));
    if (!values) return 0;
    for (gX_U32 i = 0; i < count; i++) values[i] = NAN;
    switch (type) {
        case GL_FLOAT: glUniform1fv(location, size, values); break;
        case GL_FLOAT_VEC2: glUniform2fv(location, size, values); break;
        case GL_FLOAT_VEC3: glUniform3fv(location, size, values); break;
        case GL_FLOAT_VEC4: glUniform4fv(location, size, values); break;
        case GL_FLOAT_MAT2:
            glUniformMatrix2fv(location, size, GL_FALSE, values);
            break;
        case GL_FLOAT_MAT3:
            glUniformMatrix3fv(location, size, GL_FALSE, values);
            break;
        case GL_FLOAT_MAT4:
            glUniformMatrix4fv(location, size, GL_FALSE, values);
            break;
        default:
            free(values);
            return 0;
    }
    free(values);
    return 1;
}

static gX_I1 gX_Validate_IsSamplerType(GLenum type)
{
    switch (type) {
        case 0x8B5D: /* GL_SAMPLER_1D */
        case 0x8B5E: /* GL_SAMPLER_2D */
        case 0x8B5F: /* GL_SAMPLER_3D */
        case 0x8B60: /* GL_SAMPLER_CUBE */
        case 0x8B61: /* GL_SAMPLER_1D_SHADOW */
        case 0x8B62: /* GL_SAMPLER_2D_SHADOW */
        case 0x8B63: /* GL_SAMPLER_2D_RECT */
        case 0x8B64: /* GL_SAMPLER_2D_RECT_SHADOW */
        case 0x8DC0: /* GL_SAMPLER_1D_ARRAY */
        case 0x8DC1: /* GL_SAMPLER_2D_ARRAY */
        case 0x8DC3: /* GL_SAMPLER_1D_ARRAY_SHADOW */
        case 0x8DC4: /* GL_SAMPLER_2D_ARRAY_SHADOW */
        case 0x8DC5: /* GL_SAMPLER_CUBE_SHADOW */
        case 0x8DD2: /* GL_SAMPLER_BUFFER */
        case 0x910B: /* GL_SAMPLER_2D_MULTISAMPLE */
        case 0x910C: /* GL_SAMPLER_2D_MULTISAMPLE_ARRAY */
            return 1;
        default:
            return 0;
    }
}

gX_I0 gX_RHI_DumpProgramSamplers(const gX_I8 *label, gX_U32 program)
{
    if (program == 0 || !glIsProgram((GLuint)program)) return;
    GLint uniformCount = 0;
    glGetProgramiv((GLuint)program, GL_ACTIVE_UNIFORMS, &uniformCount);
    if (uniformCount > 256) uniformCount = 256;
    for (GLint i = 0; i < uniformCount; i++) {
        GLint size = 0, location = -1;
        GLenum type = 0;
        GLchar name[128] = {0};
        GLsizei length = 0;
        glGetActiveUniform((GLuint)program, (GLuint)i, sizeof(name),
            &length, &size, &type, name);
        if (!gX_Validate_IsSamplerType(type)) continue;
        location = glGetUniformLocation((GLuint)program, name);
        if (location < 0) continue;
        for (GLint element = 0; element < size; element++) {
            GLint unit = -1;
            glGetUniformiv((GLuint)program, location + element, &unit);
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "PROGRAM_SAMPLER: label=%s program=%u name=%s unit=%d "
                "type=0x%x",
                label ? label : "?", program, name, unit, (gX_U32)type);
        }
    }
}

//[ai: idea=GX-I349] notify the program observer across temporary validation binds.
gX_I0 gX_RHI_Validate_InjectNaN(gX_U32 program)
{
    if (program == 0 || !g_rhiValidateEnabled) return;
    if (!glIsProgram((GLuint)program)) {
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_NAN_INJECT: program %u is not a GL program", program);
        return;
    }
    GLint previous = 0;
    glGetIntegerv(GL_CURRENT_PROGRAM, &previous);
    if ((gX_U32)previous != program)
    {
        glUseProgram(program);
        gX_RHI_Shader_NotifyProgramUse(program);
    }
    GLint activeCount = 0;
    glGetProgramiv((GLuint)program, GL_ACTIVE_UNIFORMS, &activeCount);
    gX_U32 injected = 0;
    for (GLint i = 0; i < activeCount; i++) {
        gX_I8 name[256] = {0};
        GLenum type = 0;
        GLint size = 0;
        glGetActiveUniform((GLuint)program, (GLuint)i, (GLsizei)sizeof(name),
            NULL, &size, &type, (GLchar *)name);
        GLint location = glGetUniformLocation((GLuint)program, name);
        if (!gX_Validate_NaNInjectUniform(location, type, size)) continue;
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_NAN_INJECT: '%s' type=0x%x size=%d set to NaN (loc=%d)",
            name, type, size, location);
        injected++;
    }
    if ((gX_U32)previous != program)
    {
        glUseProgram((GLuint)previous);
        gX_RHI_Shader_NotifyProgramUse((gX_U32)previous);
    }
    gX_TraceLog(gX_LOG_INFO,
        "RHI_NAN_INJECT: injected NaN into %u of %d active uniforms",
        injected, activeCount);
}
#endif

//ai: GX-I171 — drain the whole pending error queue once, before probes, so
//    an earlier call cannot be mistaken for a probe failure or survive into
//    the next draw.
static gX_U32 g_validatePendingErrors = 0;

static gX_I1 gX_Validate_DrainPending(const gX_I8 *label)
{
    GLenum first = glGetError();
    if (first == GL_NO_ERROR) return 1;
    gX_U32 count = 1;
    while (glGetError() != GL_NO_ERROR) count++;
    g_validatePendingErrors++;
    const gX_I8 *hint = gX_RHI_Hint_For("pending GL error");
    if (hint) gX_TraceLog(gX_LOG_WARNING,
        "RHI_VALIDATE: %u pending GL error(s), first 0x%x before draw '%s' | %s",
        count, first, label ? label : "?", hint);
    else gX_TraceLog(gX_LOG_WARNING,
        "RHI_VALIDATE: %u pending GL error(s), first 0x%x before draw '%s'",
        count, first, label ? label : "?");
    gX_RHI_Debug_BudgetObservePending((gX_U32)first, label);
#ifndef GX_LEAN_RELEASE
    gX_RHI_Debug_TraceFirst("pending", (gX_U32)first, label);
#endif
    return 0;
}

// ─── Per-draw validation entry point ───
//ai: P1-4 — shadow layer acceptance consumes this counter instead of
//    inferring success from the requested target or a retained map.
static gX_U32 g_drawRejects = 0;

gX_U32 gX_RHI_Validate_DrawRejects(void)
{
    return g_drawRejects;
}

gX_U32 gX_RHI_Validate_PendingErrors(void)
{
    return g_validatePendingErrors;
}

gX_I1 gX_RHI_Validate_PreDraw(const gX_I8 *label)
{
    gX_I1 ok = 1;
    if (!gX_RHI_Debug_AssertThread(label)) {
        g_drawRejects++;
        return 0;
    }
    if (!g_rhiValidateEnabled) return 1;

    GLint curProg = 0;
    glGetIntegerv(GL_CURRENT_PROGRAM, &curProg);

    //ai: resolve an invalidated cache by querying GL; gX_RHI_GetDrawFBO()
    //    reports the sentinel as 0 and would skip FBO checks after BeginTexture.
    gX_RHI_FBO drawFbo = gX_RHI_GetDrawFBOResolved();

    if (!gX_Validate_DrainPending(label)) ok = 0;

    if (!gX_Validate_Program((gX_U32)curProg)) ok = 0;
    if (!gX_Validate_FBO((gX_U32)drawFbo)) ok = 0;
    if (!gX_Validate_Viewport((gX_U32)drawFbo, label)) ok = 0;
    if (!gX_Validate_Textures()) ok = 0;
    if (!gX_RHI_Validate_Samplers(label)) ok = 0;

    if (!ok && g_rhiValidateStrict) {
        g_drawRejects++;
        gX_RHI_Debug_BudgetObserveReject(label);
        gX_TraceLog(gX_LOG_WARNING,
            "RHI_VALIDATE: strict reject before draw '%s'",
            label ? label : "?");
        return 0;
    }
    return 1;
}
