/**********************************************************************************************
*
*   [gX: src/rhi/rhi_tex.c]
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


//opencode: RHI Texture — centralized texture lifecycle management.
#include "rhi_tex.h"
#include "rhi_debug.h"
#include "rhi_caps.h"
#include "rhi_buffer_audit.h"
#include "rhi_state.h"
#include "rhi_validate.h"

#include <stdlib.h>
#include <string.h>
#include "rhi_gl.h"
#include "../common/log.h"
#include "../common/error.h"

//opencode: texture unit shadow table — tracks which texture is bound to each unit
#define GX_RHI_MAX_TEX_UNITS 32
static gX_U32 g_texUnits[GX_RHI_MAX_TEX_UNITS];
static gX_U32 g_texUnitTargets[GX_RHI_MAX_TEX_UNITS];
#define GX_RHI_TEX_BIND_SLOTS 5
static gX_U32 g_texTargetUnits[GX_RHI_MAX_TEX_UNITS][GX_RHI_TEX_BIND_SLOTS];

//opencode: per-texture target registry — records the GL target each texture
//   was created with. BindOnUnit uses it to avoid binding e.g. a 2D ARRAY
//   texture through GL_TEXTURE_2D (GL_INVALID_OPERATION "target doesn't
//   match" — was flooded per-frame by the CSM array bind).
#define GX_RHI_TEX_TARGET_REG_MAX 1024
static gX_U32 g_texTargetReg[GX_RHI_TEX_TARGET_REG_MAX];
static gX_U32 g_texTargetVal[GX_RHI_TEX_TARGET_REG_MAX];
static gX_U32 g_texTargetCount = 0;
static gX_I1 g_texTargetFull = 0;

static gX_I1 gX_TexTarget_Register(gX_U32 texId, gX_U32 target) {
    if (texId == 0) return 0;
    for (gX_U32 i = 0; i < g_texTargetCount; i++) {
        if (g_texTargetReg[i] == texId) { g_texTargetVal[i] = target; return 1; }
    }
    if (g_texTargetCount < GX_RHI_TEX_TARGET_REG_MAX) {
        g_texTargetReg[g_texTargetCount] = texId;
        g_texTargetVal[g_texTargetCount] = target;
        g_texTargetCount++;
        return 1;
    }
    if (!g_texTargetFull) {
        g_texTargetFull = 1;
        GX_ERROR_SET(GX_ERR_STATE,
            "texture target registry full (%u entries); new targets are unregistered",
            (unsigned)GX_RHI_TEX_TARGET_REG_MAX);
    }
    return 0;
}

static gX_U32 gX_TexTarget_Lookup(gX_U32 texId) {
    for (gX_U32 i = 0; i < g_texTargetCount; i++) {
        if (g_texTargetReg[i] == texId) return g_texTargetVal[i];
    }
    return 0;
}

gX_U32 gX_RHI_Tex_GetTarget(gX_U32 texId) {
    return gX_TexTarget_Lookup(texId);
}

gX_I0 gX_RHI_Tex_RegisterTarget(gX_U32 texId, gX_U32 target) {
    gX_TexTarget_Register(texId, target);
}

gX_I1 gX_RHI_Tex_TargetRegistryFull(gX_I0) {
    return g_texTargetFull;
}

gX_I0 gX_RHI_Tex_UnregisterTarget(gX_U32 texId) {
    for (gX_U32 i = 0; i < g_texTargetCount; i++) {
        if (g_texTargetReg[i] == texId) {
            g_texTargetReg[i] = g_texTargetReg[--g_texTargetCount];
            g_texTargetVal[i] = g_texTargetVal[g_texTargetCount];
            return;
        }
    }
}

static gX_I32 gX_TexBindingSlot(gX_U32 target) {
    switch (target) {
        case gX_RHI_TEXTURE_2D: return 0;
        case gX_RHI_TEXTURE_3D: return 1;
        case gX_RHI_TEXTURE_2D_ARRAY: return 2;
        case gX_RHI_TEXTURE_CUBE_MAP: return 3;
        case gX_RHI_TEXTURE_2D_MULTISAMPLE: return 4;
        default: return -1;
    }
}

static gX_U32 gX_TexBindingTarget(gX_I32 slot) {
    switch (slot) {
        case 0: return gX_RHI_TEXTURE_2D;
        case 1: return gX_RHI_TEXTURE_3D;
        case 2: return gX_RHI_TEXTURE_2D_ARRAY;
        case 3: return gX_RHI_TEXTURE_CUBE_MAP;
        case 4: return gX_RHI_TEXTURE_2D_MULTISAMPLE;
        default: return 0;
    }
}

static gX_U32 gX_TexBindingPname(gX_I32 target) {
    switch (target) {
        case gX_RHI_TEXTURE_2D: return gX_RHI_TEXTURE_BINDING_2D;
        case gX_RHI_TEXTURE_3D: return gX_RHI_TEXTURE_BINDING_3D;
        case gX_RHI_TEXTURE_2D_ARRAY: return gX_RHI_TEXTURE_BINDING_2D_ARRAY;
        case gX_RHI_TEXTURE_CUBE_MAP: return gX_RHI_TEXTURE_BINDING_CUBE_MAP;
        case gX_RHI_TEXTURE_2D_MULTISAMPLE:
            return gX_RHI_TEXTURE_BINDING_2D_MULTISAMPLE;
        default: return 0;
    }
}

gX_I0 gX_RHI_Tex_UnitInit(gX_I0) {
    gX_RHI_Validate_SamplerDirty();
    memset(g_texUnits, 0, sizeof(g_texUnits));
    memset(g_texUnitTargets, 0, sizeof(g_texUnitTargets));
    memset(g_texTargetUnits, 0, sizeof(g_texTargetUnits));
}

gX_U32 gX_RHI_Tex_GetBoundOnUnit(gX_U32 slot) {
    if (slot >= GX_RHI_MAX_TEX_UNITS) return 0;
    for (gX_I32 binding = 0; binding < GX_RHI_TEX_BIND_SLOTS; binding++)
        if (g_texTargetUnits[slot][binding] != 0)
            return g_texTargetUnits[slot][binding];
    return g_texUnits[slot];
}

gX_U32 gX_RHI_Tex_GetUnitTarget(gX_U32 slot) {
    if (slot >= GX_RHI_MAX_TEX_UNITS) return 0;
    for (gX_I32 binding = 0; binding < GX_RHI_TEX_BIND_SLOTS; binding++)
        if (g_texTargetUnits[slot][binding] != 0)
            return gX_TexBindingTarget(binding);
    return g_texUnitTargets[slot];
}

gX_U32 gX_RHI_Tex_GetBoundOnUnitTarget(gX_U32 slot, gX_U32 target) {
    gX_I32 binding = gX_TexBindingSlot(target);
    if (slot >= GX_RHI_MAX_TEX_UNITS || binding < 0) return 0;
    return g_texTargetUnits[slot][binding];
}

gX_I0 gX_RHI_Tex_SetUnit(gX_U32 slot, gX_U32 texId, gX_U32 target) {
    if (slot >= GX_RHI_MAX_TEX_UNITS) return;
    gX_RHI_Validate_SamplerDirty();
    //opencode: detect target attachment reads and framebuffer feedback loops.
    gX_RHI_BufferAudit_TextureBind(texId, slot, target);
    //ai: normal bind churn overwrites occupied units; keep the diagnostic at
    //   TRACE so warning-only runs do not fill with expected cache events.
    if (g_texUnits[slot] != 0 && g_texUnits[slot] != texId) {
        //opencode: deduplicate repeated same-triplet warnings — only log once per unique collision
        static gX_U32 warned[64], warnedCount = 0;
        //opencode: full 32-bit key — the old (slot<<24)|(tex<<12)|texId truncated
        //   texture IDs to 12 bits, aliasing distinct collisions.
        gX_U32 key = (slot << 24) ^ (g_texUnits[slot] * 31u) ^ texId;
        gX_I1 seen = 0;
        for (gX_U32 i = 0; i < warnedCount; i++) {
            if (warned[i] == key) { seen = 1; break; }
        }
        if (!seen && warnedCount < 64) {
            warned[warnedCount++] = key;
            gX_TraceLog(gX_LOG_TRACE, "RHI_TEX: unit %u overwritten: tex %u \xe2\x86\x92 %u", slot, g_texUnits[slot], texId);
        }
    }
    g_texUnits[slot] = texId;
    g_texUnitTargets[slot] = target;
    {
        gX_I32 binding = gX_TexBindingSlot(target);
        if (binding >= 0) g_texTargetUnits[slot][binding] = texId;
    }
}

gX_I0 gX_RHI_Tex_SetUnitTarget(gX_U32 slot, gX_U32 texId, gX_U32 target) {
    gX_I32 binding;
    if (slot >= GX_RHI_MAX_TEX_UNITS) return;
    gX_RHI_Validate_SamplerDirty();
    binding = gX_TexBindingSlot(target);
    if (binding < 0) return;
    g_texTargetUnits[slot][binding] = texId;
    if (texId != 0) {
        g_texUnits[slot] = texId;
        g_texUnitTargets[slot] = target;
    }
}

gX_I0 gX_RHI_Tex_ClearUnit(gX_U32 slot) {
    if (slot >= GX_RHI_MAX_TEX_UNITS) return;
    gX_RHI_Validate_SamplerDirty();
    g_texUnits[slot] = 0;
    g_texUnitTargets[slot] = 0;
    for (gX_I32 i = 0; i < GX_RHI_TEX_BIND_SLOTS; i++)
        g_texTargetUnits[slot][i] = 0;
}

//opencode: on texture delete, clear any units that reference this texture
gX_I0 gX_RHI_Tex_EvictUnits(gX_U32 texId) {
    gX_RHI_Validate_SamplerDirty();
    for (gX_U32 i = 0; i < GX_RHI_MAX_TEX_UNITS; i++) {
        if (g_texUnits[i] == texId) {
            g_texUnits[i] = 0;
            g_texUnitTargets[i] = 0;
        }
        for (gX_I32 binding = 0; binding < GX_RHI_TEX_BIND_SLOTS; binding++)
            if (g_texTargetUnits[i][binding] == texId)
                g_texTargetUnits[i][binding] = 0;
    }
}

gX_I0 gX_RHI_Sampler_Bind(gX_U32 unit, gX_U32 sampler) {
    if (!gX_RHI_Debug_AssertThread("Sampler_Bind")) return;
    gX_RHI_Validate_SamplerDirty();
    glBindSampler(unit, sampler);
}

gX_U32 gX_RHI_Sampler_Create(gX_I32 minFilter, gX_I32 magFilter,
    gX_I32 wrapS, gX_I32 wrapT, gX_I32 wrapR) {
    GLuint sampler = 0;
    glGenSamplers(1, &sampler);
    if (sampler == 0) return 0;
    glSamplerParameteri(sampler, GL_TEXTURE_MIN_FILTER, minFilter);
    glSamplerParameteri(sampler, GL_TEXTURE_MAG_FILTER, magFilter);
    glSamplerParameteri(sampler, GL_TEXTURE_WRAP_S, wrapS);
    glSamplerParameteri(sampler, GL_TEXTURE_WRAP_T, wrapT);
    glSamplerParameteri(sampler, GL_TEXTURE_WRAP_R, wrapR);
    return (gX_U32)sampler;
}

gX_I0 gX_RHI_Sampler_Delete(gX_U32 sampler) {
    if (sampler == 0) return;
    glDeleteSamplers(1, (const GLuint *)&sampler);
}

gX_U32 gX_RHI_Tex_Create2D(gX_U32 width, gX_U32 height,
    gX_I32 internalFormat, gX_I32 format, gX_I32 type, const void *data,
    const gX_I8 *name)
{
    gX_RHI_Validate_SamplerDirty();
    gX_U32 tex = 0;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    //opencode: tight packing during upload — matches Create2D_Immutable so
    //   tightly-packed RGBA sources (row stride = width*4) upload correctly
    //   regardless of the caller's GL_UNPACK_ALIGNMENT.
    GLint prevAlign;
    glGetIntegerv(GL_UNPACK_ALIGNMENT, &prevAlign);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    glTexImage2D(GL_TEXTURE_2D, 0, internalFormat, (gX_I32)width, (gX_I32)height, 0, format, type, data);
    glPixelStorei(GL_UNPACK_ALIGNMENT, prevAlign);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAX_LEVEL, 0);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    //ai: GX-I108 — a generated name is not a successful allocation. Verify
    //    the actual level-0 storage before publishing the handle.
    GLint storedW = 0, storedH = 0;
    glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_WIDTH, &storedW);
    glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_HEIGHT, &storedH);
    if (!glIsTexture(tex) || storedW != (GLint)width
        || storedH != (GLint)height) {
        GX_ERROR_SET(GX_ERR_GL,
            "Create2D storage rejected %ux%u (stored %dx%d)",
            width, height, storedW, storedH);
        glDeleteTextures(1, &tex);
        return 0;
    }
    gX_RHI_Debug_Label(tex, GL_TEXTURE, name);
    gX_TexTarget_Register(tex, GL_TEXTURE_2D);
    return tex;
}

gX_U32 gX_RHI_Tex_Gen(gX_U32 target, const gX_I8 *name) {
    gX_RHI_Validate_SamplerDirty();
    gX_U32 tex = 0;
    glGenTextures(1, &tex);
    //opencode: bind before labeling — NVIDIA's glObjectLabel rejects names
    //   without storage ("unknown texture object"); binding creates the object.
    glBindTexture((GLenum)target, tex);
    gX_RHI_Debug_Label(tex, GL_TEXTURE, name);
    gX_TexTarget_Register(tex, target);
    return tex;
}

//opencode: immutable-storage gate — glTexStorage2D/3D needs GL 4.2+,
//   ES 3.0+, or GL_ARB_texture_storage. GX_NO_IMMUTABLE_STORAGE=1 forces the
//   mutable path on a capable host so the fallback is testable without a
//   native GL 3.0 context.
static gX_I1 gX_TexHasImmutableStorage(gX_I0)
{
    const gX_I8 *force = getenv("GX_NO_IMMUTABLE_STORAGE");
    if (force && force[0] && force[0] != '0') return 0;
    {
        const gX_RHI_Caps *caps = gX_RHI_GetCaps();
        if (!caps) return 0;
        return caps->hasImmutableStorage;
    }
}

//opencode: log the mutable fallback once per process — per-texture logging
//   would flood loads that allocate several depth arrays.
static gX_I0 gX_TexFallback_Note(const gX_I8 *what)
{
    static gX_I1 noted = 0;
    if (noted) return;
    noted = 1;
    gX_TraceLog(gX_LOG_WARNING, "RHI_TEX: immutable storage unavailable — mutable fallback for %s",
        what ? what : "?");
}

//opencode: derive TexImage format/type from a sized internal format for the
//   mutable fallback. Covers every internal format the engine passes to the
//   Storage entry points (RGBA8, R32F, RGB16F, DEPTH_COMPONENT24). Returns 1
//   on success, 0 when the format is unknown (caller must fail loudly).
static gX_I0 gX_TexStorage_DrainPending(const gX_I8 *operation);
static gX_I32 gX_TexStorage_CheckGL(gX_U32 texId, gX_I32 target,
    gX_I32 levels, const gX_I8 *operation);

static gX_I1 gX_TexFallbackFormatType(gX_I32 internalFormat, gX_I32 *format, gX_I32 *type)
{
    switch (internalFormat) {
        case gX_RHI_RGBA8:
        case gX_RHI_SRGB8_ALPHA8:
            *format = gX_RHI_RGBA; *type = gX_RHI_UNSIGNED_BYTE; return 1;
        case gX_RHI_RGB8:
            *format = gX_RHI_RGB; *type = gX_RHI_UNSIGNED_BYTE; return 1;
        case gX_RHI_R32F:
            *format = gX_RHI_RED; *type = gX_RHI_FLOAT; return 1;
        case gX_RHI_RGB16F:
            *format = gX_RHI_RGB; *type = gX_RHI_HALF_FLOAT; return 1;
        case gX_RHI_RGBA16F:
            *format = gX_RHI_RGBA; *type = gX_RHI_HALF_FLOAT; return 1;
        case gX_RHI_DEPTH_COMPONENT24:
        case gX_RHI_DEPTH_COMPONENT:
            *format = gX_RHI_DEPTH_COMPONENT; *type = gX_RHI_UNSIGNED_INT; return 1;
        default:
            break;
    }
    return 0;
}

static gX_I32 gX_TexMaxLevels(gX_U32 width, gX_U32 height)
{
    gX_I32 levels = 1;
    gX_U32 extent = width > height ? width : height;
    while (extent > 1) {
        extent >>= 1;
        levels++;
    }
    return levels;
}

gX_U32 gX_RHI_Tex_Create2D_ImmutableLevels(gX_U32 width, gX_U32 height,
    gX_I32 levels, gX_I32 internalFormat, gX_I32 format, gX_I32 type,
    const void *data, const gX_I8 *name)
{
    gX_RHI_Validate_SamplerDirty();
    gX_U32 tex = 0;
    if (levels < 1) levels = 1;
    gX_I32 maxLevels = gX_TexMaxLevels(width, height);
    if (levels > maxLevels) levels = maxLevels;
    gX_TexStorage_DrainPending("Create2D_ImmutableLevels");
    GLint previous = 0;
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &previous);
    glGenTextures(1, &tex);
    if (tex == 0) return 0;
    glBindTexture(GL_TEXTURE_2D, tex);
    GLint prevAlign;
    glGetIntegerv(GL_UNPACK_ALIGNMENT, &prevAlign);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    if (gX_TexHasImmutableStorage()) {
        glTexStorage2D(GL_TEXTURE_2D, levels, internalFormat, (gX_I32)width, (gX_I32)height);
        if (data) glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, (gX_I32)width, (gX_I32)height, format, type, data);
    } else {
        //ai: GX-I171 — native GL 3.0 without ARB_texture_storage has no
        //    glTexStorage2D. Allocate every advertised level, not only level
        //    0, or MAX_LEVEL claims mips that do not exist and mipmap
        //    sampling goes incomplete.
        gX_TexFallback_Note("Create2D_Immutable");
        for (gX_I32 level = 0; level < levels; level++) {
            gX_U32 lw = width >> level; if (lw == 0) lw = 1;
            gX_U32 lh = height >> level; if (lh == 0) lh = 1;
            glTexImage2D(GL_TEXTURE_2D, level, internalFormat,
                (GLsizei)lw, (GLsizei)lh, 0, format, type,
                level == 0 ? data : NULL);
        }
    }
    glPixelStorei(GL_UNPACK_ALIGNMENT, prevAlign);
    if (gX_TexStorage_CheckGL(tex, GL_TEXTURE_2D, levels,
            "Create2D_ImmutableLevels") != 0) {
        gX_RHI_Tex_Delete(tex);
        glBindTexture(GL_TEXTURE_2D, (GLuint)previous);
        return 0;
    }
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAX_LEVEL, levels - 1);
    gX_RHI_Debug_Label(tex, GL_TEXTURE, name);
    gX_TexTarget_Register(tex, GL_TEXTURE_2D);
    return tex;
}

gX_U32 gX_RHI_Tex_Create2D_Immutable(gX_U32 width, gX_U32 height,
    gX_I32 internalFormat, gX_I32 format, gX_I32 type, const void *data,
    const gX_I8 *name)
{
    return gX_RHI_Tex_Create2D_ImmutableLevels(width, height, 1,
        internalFormat, format, type, data, name);
}

gX_U32 gX_RHI_Tex_CreateCubemap(gX_U32 size,
    gX_I32 internalFormat, gX_I32 format, gX_I32 type, const gX_I8 *name)
{
    gX_RHI_Validate_SamplerDirty();
    gX_U32 tex = 0;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_CUBE_MAP, tex);
    for (gX_I32 i = 0; i < 6; i++)
        glTexImage2D(GL_TEXTURE_CUBE_MAP_POSITIVE_X + i, 0, internalFormat,
            (gX_I32)size, (gX_I32)size, 0, format, type, NULL);
    //ai: GX-I108 — every cube face must have real storage before the handle
    //    is exposed to sky/IBL/probe consumers.
    for (gX_I32 i = 0; i < 6; i++) {
        GLint storedW = 0, storedH = 0;
        glGetTexLevelParameteriv(GL_TEXTURE_CUBE_MAP_POSITIVE_X + i, 0,
            GL_TEXTURE_WIDTH, &storedW);
        glGetTexLevelParameteriv(GL_TEXTURE_CUBE_MAP_POSITIVE_X + i, 0,
            GL_TEXTURE_HEIGHT, &storedH);
        if (storedW != (GLint)size || storedH != (GLint)size) {
            GX_ERROR_SET(GX_ERR_GL,
                "CreateCubemap face %d storage rejected (stored %dx%d)",
                i, storedW, storedH);
            glDeleteTextures(1, &tex);
            return 0;
        }
    }
    gX_RHI_Debug_Label(tex, GL_TEXTURE, name);
    gX_TexTarget_Register(tex, GL_TEXTURE_CUBE_MAP);
    return tex;
}

gX_I0 gX_RHI_Tex_Param(gX_U32 texId, gX_I32 target, gX_I32 pname, gX_I32 param) {
    gX_RHI_Validate_SamplerDirty();
    if (texId) glBindTexture((gX_U32)target, texId);
    glTexParameteri(target, pname, param);
}

gX_I32 gX_RHI_Tex_GetParam(gX_U32 texId, gX_I32 target, gX_I32 pname) {
    GLint value = 0;
    GLint previous = 0;
    gX_U32 binding = gX_TexBindingPname(target);
    if (texId == 0 || binding == 0) return 0;
    gX_U32 known = gX_RHI_Tex_GetTarget(texId);
    if (known != 0 && known != (gX_U32)target) return 0;
    glGetIntegerv((GLenum)binding, &previous);
    glBindTexture((GLenum)target, texId);
    glGetTexParameteriv((GLenum)target, (GLenum)pname, &value);
    glBindTexture((GLenum)target, (GLuint)previous);
    return (gX_I32)value;
}

gX_F32 gX_RHI_Tex_GetParamf(gX_U32 texId, gX_I32 target, gX_I32 pname) {
#if defined(GX_GLES)
    if (pname == gX_RHI_TEXTURE_LOD_BIAS) return 0.0f;
#endif
    GLfloat value = 0.0f;
    GLint previous = 0;
    gX_U32 binding = gX_TexBindingPname(target);
    if (texId == 0 || binding == 0) return 0.0f;
    gX_U32 known = gX_RHI_Tex_GetTarget(texId);
    if (known != 0 && known != (gX_U32)target) return 0.0f;
    glGetIntegerv((GLenum)binding, &previous);
    glBindTexture((GLenum)target, texId);
    glGetTexParameterfv((GLenum)target, (GLenum)pname, &value);
    glBindTexture((GLenum)target, (GLuint)previous);
    return (gX_F32)value;
}

gX_I32 gX_RHI_Tex_InternalFormat(gX_U32 texId, gX_I32 target) {
    GLint format = 0;
    gX_I32 previous = 0;
    if (texId == 0) return 0;
    gX_I32 binding = (target == gX_RHI_TEXTURE_2D_MULTISAMPLE)
        ? gX_RHI_TEXTURE_BINDING_2D_MULTISAMPLE : gX_RHI_TEXTURE_BINDING_2D;
    gX_RHI_GetIntegerv((gX_U32)binding, &previous);
    glBindTexture((GLenum)target, texId);
    glGetTexLevelParameteriv((GLenum)target, 0, GL_TEXTURE_INTERNAL_FORMAT,
        &format);
    glBindTexture((GLenum)target, (GLuint)previous);
    return (gX_I32)format;
}

gX_I0 gX_RHI_Tex_GenMipmap(gX_U32 texId, gX_U32 target) {
    gX_RHI_Validate_SamplerDirty();
    if (texId) glBindTexture((GLenum)target, texId);
    glGenerateMipmap((GLenum)target);
}

gX_I0 gX_RHI_Tex_Delete(gX_U32 texId) {
    if (texId == 0) return;
    if (!gX_RHI_Debug_AssertThread("Tex_Delete")) return;
    gX_RHI_Tex_EvictUnits(texId);
    gX_RHI_Tex_UnregisterTarget(texId);
    glDeleteTextures(1, &texId);
}

gX_U32 gX_RHI_Tex_CreateMultisample(gX_U32 samples, gX_I32 internalFormat,
    gX_U32 w, gX_U32 h, const gX_I8 *name)
{
    gX_RHI_Validate_SamplerDirty();
    //opencode: multisample textures require desktop GL 3.2+ or ES 3.1+.
    //   On ES 3.0 (renderbuffer MSAA only) return 0 so callers fall back to
    //   a single-sampled path instead of calling glTexImage2DMultisample
    //   (which does not exist in the ES 3.0 API).
    if (!gX_RHI_GetCaps()->hasMSTexture) return 0;
    gX_U32 tex = 0;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D_MULTISAMPLE, tex);
#if defined(GX_GLES)
    glTexStorage2DMultisample(GL_TEXTURE_2D_MULTISAMPLE, (gX_I32)samples,
        (GLenum)internalFormat, (gX_I32)w, (gX_I32)h, GL_TRUE);
#else
    glTexImage2DMultisample(GL_TEXTURE_2D_MULTISAMPLE, (gX_I32)samples,
        (GLenum)internalFormat, (gX_I32)w, (gX_I32)h, GL_TRUE);
#endif
    //opencode: NO tex params for MSAA — GL_TEXTURE_MIN_FILTER/MAG_FILTER
    //   are invalid for GL_TEXTURE_2D_MULTISAMPLE (generates GL_INVALID_ENUM).
    GLint storedW = 0, storedH = 0;
    glGetTexLevelParameteriv(GL_TEXTURE_2D_MULTISAMPLE, 0,
        GL_TEXTURE_WIDTH, &storedW);
    glGetTexLevelParameteriv(GL_TEXTURE_2D_MULTISAMPLE, 0,
        GL_TEXTURE_HEIGHT, &storedH);
    glBindTexture(GL_TEXTURE_2D_MULTISAMPLE, 0);
    if (storedW != (GLint)w || storedH != (GLint)h) {
        GX_ERROR_SET(GX_ERR_GL,
            "CreateMultisample storage rejected %ux%u (stored %dx%d)",
            w, h, storedW, storedH);
        glDeleteTextures(1, &tex);
        return 0;
    }
    gX_RHI_Debug_Label(tex, GL_TEXTURE, name);
    gX_TexTarget_Register(tex, GL_TEXTURE_2D_MULTISAMPLE);
    return tex;
}

gX_I0 gX_RHI_Tex_Upload(gX_U32 texId, gX_I32 target, gX_I32 level,
    gX_I32 x, gX_I32 y, gX_U32 w, gX_U32 h,
    gX_I32 format, gX_I32 type, const void *data)
{
    if (!gX_RHI_Debug_AssertThread("Tex_Upload")) return;
    gX_RHI_Validate_SamplerDirty();
    if (texId) {
        //opencode: glBindTexture accepts only top-level targets — a cube FACE
        //   target (POSITIVE_X..NEGATIVE_Z) is GL_INVALID_ENUM. Bind the cubemap
        //   instead; glTexSubImage2D accepts the face target for uploads.
        gX_U32 bindTarget = (gX_U32)target;
        if (bindTarget >= GL_TEXTURE_CUBE_MAP_POSITIVE_X && bindTarget <= GL_TEXTURE_CUBE_MAP_NEGATIVE_Z)
            bindTarget = GL_TEXTURE_CUBE_MAP;
        glBindTexture((GLenum)bindTarget, texId);
    }
    glTexSubImage2D(target, level, x, y, (gX_I32)w, (gX_I32)h, format, type, data);
}

gX_I0 gX_RHI_Tex_Paramf(gX_U32 texId, gX_I32 target, gX_I32 pname, gX_F32 param) {
#if defined(GX_GLES)
    if (pname == gX_RHI_TEXTURE_LOD_BIAS) return;
#endif
    gX_RHI_Validate_SamplerDirty();
    if (texId) glBindTexture((gX_U32)target, texId);
    glTexParameterf(target, pname, param);
}

gX_I0 gX_RHI_Tex_Paramfv(gX_U32 texId, gX_I32 target, gX_I32 pname, const gX_F32 *param) {
    gX_RHI_Validate_SamplerDirty();
    if (texId) glBindTexture((gX_U32)target, texId);
    glTexParameterfv(target, pname, param);
}

//ai: RC-M1 — storage entry points must reject invalid dimensions before GL and
//   convert a post-call GL error into a real failure with a stable code.
static gX_I32 gX_TexStorage_Validate(gX_U32 texId, gX_I32 target, gX_I32 levels,
    gX_U32 w, gX_U32 h, gX_U32 depth)
{
    if (texId != 0 && levels >= 1 && w != 0 && h != 0 && depth != 0) return 0;
    GX_ERROR_SET(GX_ERR_INVALID,
        "invalid texture storage: tex=%u target=0x%x levels=%d size=%ux%ux%u",
        texId, target, levels, w, h, depth);
    return -1;
}

static gX_I0 gX_TexStorage_DrainPending(const gX_I8 *operation)
{
    gX_U32 pending = gX_RHI_GetError();
    if (pending == GL_NO_ERROR) return;
    gX_U32 count = 1;
    while (gX_RHI_GetError() != GL_NO_ERROR) count++;
    gX_TraceLog(gX_LOG_WARNING,
        "RHI_TEX: %u pending GL error(s), first 0x%x, before %s",
        count, pending, operation ? operation : "?");
}

static gX_I32 gX_TexStorage_CheckGL(gX_U32 texId, gX_I32 target,
    gX_I32 levels, const gX_I8 *operation)
{
    gX_U32 error = gX_RHI_GetError();
    if (error == GL_NO_ERROR) return 0;
    GX_ERROR_SET(GX_ERR_GL,
        "%s failed: tex=%u target=0x%x levels=%d gl=0x%x",
        operation ? operation : "texture storage", texId, target, levels, error);
    return -1;
}

gX_I32 gX_RHI_Tex_Storage3D(gX_U32 texId, gX_I32 target, gX_I32 levels,
    gX_I32 internalFormat, gX_U32 w, gX_U32 h, gX_U32 depth)
{
    gX_RHI_Validate_SamplerDirty();
    if (gX_TexStorage_Validate(texId, target, levels, w, h, depth) != 0) return -1;
    gX_TexStorage_DrainPending("Storage3D");
    if (texId) glBindTexture((GLenum)target, texId);
    if (gX_TexHasImmutableStorage()) {
        glTexStorage3D((GLenum)target, (GLint)levels, (GLenum)internalFormat,
            (GLsizei)w, (GLsizei)h, (GLsizei)depth);
        if (gX_TexStorage_CheckGL(texId, target, levels, "Storage3D") != 0) return -1;
        gX_TexTarget_Register(texId, (gX_U32)target);
        return 0;
    }
    //opencode: mutable fallback for pre-4.2 desktop GL — one glTexImage3D
    //   per mip level (all live callers use levels=1). Mutable textures need
    //   an explicit MAX_LEVEL, or a mipmap-minified sample reads past the
    //   defined levels and the texture goes incomplete.
    {
        gX_I32 format = 0, type = 0;
        if (!gX_TexFallbackFormatType(internalFormat, &format, &type)) {
            GX_ERROR_SET(GX_ERR_UNSUPPORTED,
                "Storage3D fallback has no format mapping for internal 0x%x",
                (unsigned)internalFormat);
            return -1;
        }
        gX_TexFallback_Note("Storage3D");
        for (gX_I32 level = 0; level < levels; level++) {
            gX_U32 lw = w >> level; if (lw == 0) lw = 1;
            gX_U32 lh = h >> level; if (lh == 0) lh = 1;
            glTexImage3D((GLenum)target, level, internalFormat,
                (GLsizei)lw, (GLsizei)lh, (GLsizei)depth, 0,
                (GLenum)format, (GLenum)type, NULL);
        }
        glTexParameteri((GLenum)target, GL_TEXTURE_MAX_LEVEL, levels - 1);
        if (gX_TexStorage_CheckGL(texId, target, levels, "Storage3D") != 0) return -1;
        gX_TexTarget_Register(texId, (gX_U32)target);
        return 0;
    }
}

//opencode: immutable 2D/cubemap storage (glTexStorage2D) — defines ALL mip
//   levels atomically. Required for cubemaps rendered per-face-per-mip:
//   mutable glTexImage2D mip allocation was unreliable on NVIDIA (levels
//   stayed undefined despite no GL error). Without immutable storage
//   (pre-4.2 desktop GL) the RHI falls back to per-mip glTexImage2D with an
//   explicit MAX_LEVEL so the texture stays complete.
//ai: E6 compressed upload — the caller owns the block payload and the
//   internal format; this wrapper only binds and reports GL errors.
gX_I32 gX_RHI_Tex_Compressed2D(gX_U32 texId, gX_I32 level,
    gX_I32 internalFormat, gX_I32 w, gX_I32 h, gX_I32 imageSize,
    const void *data)
{
    if (texId == 0 || w <= 0 || h <= 0 || imageSize <= 0 || !data) return -1;
    gX_RHI_Validate_SamplerDirty();
    glBindTexture(GL_TEXTURE_2D, (GLuint)texId);
    gX_TexTarget_Register(texId, (gX_U32)GL_TEXTURE_2D);
    glCompressedTexImage2D(GL_TEXTURE_2D, (GLint)level,
        (GLenum)internalFormat, (GLsizei)w, (GLsizei)h, 0,
        (GLsizei)imageSize, data);
    return glGetError() == GL_NO_ERROR ? 0 : -1;
}

gX_I32 gX_RHI_Tex_Storage2D(gX_U32 texId, gX_I32 target, gX_I32 levels,
    gX_I32 internalFormat, gX_U32 w, gX_U32 h)
{
    gX_RHI_Validate_SamplerDirty();
    if (gX_TexStorage_Validate(texId, target, levels, w, h, 1) != 0) return -1;
    gX_TexStorage_DrainPending("Storage2D");
    if (texId) glBindTexture((GLenum)target, texId);
    if (gX_TexHasImmutableStorage()) {
        glTexStorage2D((GLenum)target, (GLint)levels, (GLenum)internalFormat,
            (GLsizei)w, (GLsizei)h);
        if (gX_TexStorage_CheckGL(texId, target, levels, "Storage2D") != 0) return -1;
        gX_TexTarget_Register(texId, (gX_U32)target);
        return 0;
    }
    {
        gX_I32 format = 0, type = 0;
        if (!gX_TexFallbackFormatType(internalFormat, &format, &type)) {
            GX_ERROR_SET(GX_ERR_UNSUPPORTED,
                "Storage2D fallback has no format mapping for internal 0x%x",
                (unsigned)internalFormat);
            return -1;
        }
        gX_TexFallback_Note("Storage2D");
        if ((gX_U32)target == (gX_U32)gX_RHI_TEXTURE_CUBE_MAP) {
            for (gX_I32 face = 0; face < 6; face++) {
                for (gX_I32 level = 0; level < levels; level++) {
                    gX_U32 lw = w >> level; if (lw == 0) lw = 1;
                    gX_U32 lh = h >> level; if (lh == 0) lh = 1;
                    glTexImage2D(GL_TEXTURE_CUBE_MAP_POSITIVE_X + face, level,
                        internalFormat, (GLsizei)lw, (GLsizei)lh, 0,
                        (GLenum)format, (GLenum)type, NULL);
                }
            }
        } else {
            for (gX_I32 level = 0; level < levels; level++) {
                gX_U32 lw = w >> level; if (lw == 0) lw = 1;
                gX_U32 lh = h >> level; if (lh == 0) lh = 1;
                glTexImage2D((GLenum)target, level, internalFormat,
                    (GLsizei)lw, (GLsizei)lh, 0,
                    (GLenum)format, (GLenum)type, NULL);
            }
        }
        glTexParameteri((GLenum)target, GL_TEXTURE_MAX_LEVEL, levels - 1);
        if (gX_TexStorage_CheckGL(texId, target, levels, "Storage2D") != 0) return -1;
        gX_TexTarget_Register(texId, (gX_U32)target);
        return 0;
    }
}

//ai: GX-I171 — transactional callers get no partial texture on failure.
gX_U32 gX_RHI_Tex_CreateArrayDepth(gX_U32 w, gX_U32 h, gX_U32 layers,
    gX_I32 internalFormat, const gX_I8 *name)
{
    gX_U32 tex = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D_ARRAY, name);
    if (tex == 0) return 0;
    if (gX_RHI_Tex_Storage3D(tex, gX_RHI_TEXTURE_2D_ARRAY, 1,
            internalFormat, w, h, layers) != 0) {
        gX_RHI_Tex_Delete(tex);
        return 0;
    }
    return tex;
}

gX_U32 gX_RHI_Tex_CreateMipped2D(gX_U32 w, gX_U32 h, gX_I32 levels,
    gX_I32 internalFormat, const gX_I8 *name)
{
    gX_U32 tex = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D, name);
    if (tex == 0) return 0;
    if (gX_RHI_Tex_Storage2D(tex, gX_RHI_TEXTURE_2D, levels,
            internalFormat, w, h) != 0) {
        gX_RHI_Tex_Delete(tex);
        return 0;
    }
    return tex;
}

gX_I0 gX_RHI_Tex_Bind(gX_U32 texId, gX_I32 target) {
    if (!gX_RHI_Debug_AssertThread("Tex_Bind")) return;
    gX_RHI_Validate_SamplerDirty();
    GX_RHI_CALL_BEGIN("BindTextureRaw", texId, (gX_U32)target, 0);
    glBindTexture((GLenum)target, texId);
    GX_RHI_CALL_END();
}

gX_I0 gX_RHI_ActiveTexture(gX_U32 unit) {
    if (!gX_RHI_Debug_AssertThread("ActiveTexture")) return;
    glActiveTexture((GLenum)unit);
}
