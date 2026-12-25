/**********************************************************************************************
*
*   [gX: src/rhi/rhi_caps.c]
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


//opencode: RHI capabilities — GL capability detection moved into the RHI
//   layer. Engine code queries gX_RHI_GetCaps() with GL-independent names
//   instead of reading GL version/extensions directly (see gfx/gl_level.h,
//   which now delegates its hardware detection here).
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "rhi_caps.h"
#include "rhi_bindless.h"
#include "rhi_gl.h"
#include "rhi.h"
#include "rhi_state.h"
#include "../common/log.h"
#include "../common/macros.h"

//opencode: extension check via glGetStringi — glGetString(GL_EXTENSIONS) is
//   GL_INVALID_ENUM in core profiles (8 GL errors per startup, fixed in the
//   earlier GetStringi wrapper).
static gX_I1 hasExt(const gX_I8 *name)
{
    gX_I32 numExt = 0;
    gX_RHI_GetIntegerv(GL_NUM_EXTENSIONS, &numExt);
    for (gX_I32 i = 0; i < numExt; i++) {
        const gX_I8 *ext = gX_RHI_GetStringi((gX_U32)i);
        if (ext && strcmp(ext, name) == 0) return 1;
    }
    return 0;
}

//opencode: parse "major.minor" from a version string that may have a textual
//   prefix — desktop GL_VERSION is "4.6.0 NVIDIA...", GLES is "OpenGL ES 3.2
//   Mesa...". sscanf("%d.%d") fails on the ES prefix because %d skips only
//   whitespace, not letters. Scan to the first digit first.
static gX_I0 parseVersion(const gX_I8 *str, gX_I32 *major, gX_I32 *minor)
{
    *major = 0; *minor = 0;
    if (!str) return;
    while (*str && (*str < '0' || *str > '9')) str++;
    if (*str == '\0') return;
    *major = (gX_I32)(*str - '0');
    str++;
    while (*str >= '0' && *str <= '9') {
        *major = *major * 10 + (gX_I32)(*str - '0');
        str++;
    }
    if (*str != '.') return;
    str++;
    *minor = 0;
    while (*str >= '0' && *str <= '9') {
        *minor = *minor * 10 + (gX_I32)(*str - '0');
        str++;
    }
}

static gX_RHI_Caps gX_Caps;
static gX_I1 gX_CapsDetected = 0;

//[ai: idea=GX-I301, reason="software renderer classification and real entry-point probes"]
static gX_I1 gX_RHI_ContainsCI(const gX_I8 *text, const gX_I8 *needle)
{
    if (!text || !needle || !needle[0]) return 0;
    for (const gX_I8 *start = text; *start; start++) {
        const gX_I8 *h = start;
        const gX_I8 *n = needle;
        while (*h && *n) {
            gX_I8 a = *h;
            gX_I8 b = *n;
            if (a >= 'A' && a <= 'Z') a = (gX_I8)(a - 'A' + 'a');
            if (b >= 'A' && b <= 'Z') b = (gX_I8)(b - 'A' + 'a');
            if (a != b) break;
            h++;
            n++;
        }
        if (!*n) return 1;
    }
    return 0;
}

static gX_I1 gX_RHI_IsSoftwareRenderer(const gX_I8 *renderer)
{
    if (!renderer || !renderer[0]) return 0;
    return gX_RHI_ContainsCI(renderer, "llvmpipe")
        || gX_RHI_ContainsCI(renderer, "softpipe")
        || gX_RHI_ContainsCI(renderer, "swrast")
        || gX_RHI_ContainsCI(renderer, "software")
        || gX_RHI_ContainsCI(renderer, "swiftshader")
        || gX_RHI_ContainsCI(renderer, "basic render driver")
        || gX_RHI_ContainsCI(renderer, "gdi generic");
}

static gX_I1 gX_RHI_HasBindlessProcs(gX_I0)
{
    return gX_RHI_GetProcAddress("glGetTextureSamplerHandleARB") != NULL
        && gX_RHI_GetProcAddress("glMakeTextureHandleResidentARB") != NULL
        && gX_RHI_GetProcAddress("glMakeTextureHandleNonResidentARB") != NULL
        && gX_RHI_GetProcAddress("glUniformHandleui64ARB") != NULL;
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I301, reason="clamp detected caps to a tech-spec GPU profile without raising host limits"]
typedef struct gX_RHI_VirtualGpuProfile {
    const gX_I8 *name;
    gX_I32 glMajor;
    gX_I32 glMinor;
    gX_I32 shaderModel;
    gX_I32 maxTextureUnits;
    gX_I32 maxFragmentTextureUnits;
    gX_I32 maxVertexTextureUnits;
    gX_I32 maxTextureSize;
    gX_I32 maxArrayTextureLayers;
    gX_I32 maxUniformComponents;
    gX_I32 maxColorAttachments;
    gX_F32 maxAnisotropy;
    gX_U32 vramMb;
    gX_I1 hasFBO;
    gX_I1 hasTransformFeedback;
    gX_I1 hasTessellation;
    gX_I1 hasShaderSubroutine;
    gX_I1 hasProgramBinary;
    gX_I1 hasBindless;
    gX_I1 hasMultiDrawIndirect;
    gX_I1 hasCompute;
    gX_I1 hasSSBO;
    gX_I1 hasCubeMapArray;
    gX_I1 hasGeometryShaders;
    gX_I1 hasMSTexture;
    gX_I1 hasInstancing;
    gX_I1 hasImmutableStorage;
    gX_I1 hasLayeredShadows;
    gX_I1 hasBPTC;
    gX_I1 hasRGTC;
} gX_RHI_VirtualGpuProfile;

#define GX_RHI_VPROFILE_FULL_FLAGS \
    .hasFBO = 1, .hasTransformFeedback = 1, .hasTessellation = 1, \
    .hasShaderSubroutine = 1, .hasProgramBinary = 1, .hasBindless = 1, \
    .hasMultiDrawIndirect = 1, .hasCompute = 1, .hasSSBO = 1, \
    .hasCubeMapArray = 1, .hasGeometryShaders = 1, .hasMSTexture = 1, \
    .hasInstancing = 1, .hasImmutableStorage = 1, .hasLayeredShadows = 1, \
    .hasBPTC = 1, .hasRGTC = 1

static const gX_RHI_VirtualGpuProfile gX_RHI_VirtualProfiles[] = {
    {
        .name = "gl33-floor",
        .glMajor = 3, .glMinor = 3, .shaderModel = 330,
        .maxTextureUnits = 32, .maxFragmentTextureUnits = 16,
        .maxVertexTextureUnits = 16, .maxTextureSize = 8192,
        .maxArrayTextureLayers = 256, .maxUniformComponents = 1024,
        .maxColorAttachments = 4, .maxAnisotropy = 4.0f, .vramMb = 1024,
        .hasFBO = 1, .hasTransformFeedback = 1, .hasGeometryShaders = 1,
        .hasMSTexture = 1, .hasInstancing = 1, .hasRGTC = 1,
    },
    {
        .name = "hd4000-1gb",
        .glMajor = 4, .glMinor = 2, .shaderModel = 420,
        .maxTextureUnits = 32, .maxFragmentTextureUnits = 16,
        .maxVertexTextureUnits = 16, .maxTextureSize = 16384,
        .maxArrayTextureLayers = 2048, .maxUniformComponents = 1024,
        .maxColorAttachments = 8, .maxAnisotropy = 4.0f, .vramMb = 1024,
        .hasFBO = 1, .hasTransformFeedback = 1, .hasTessellation = 1,
        .hasShaderSubroutine = 1, .hasProgramBinary = 1,
        .hasCubeMapArray = 1, .hasGeometryShaders = 1, .hasMSTexture = 1,
        .hasInstancing = 1, .hasImmutableStorage = 1, .hasRGTC = 1,
    },
    {
        .name = "gtx750ti-2gb",
        .glMajor = 4, .glMinor = 4, .shaderModel = 440,
        .maxTextureUnits = 128, .maxFragmentTextureUnits = 32,
        .maxVertexTextureUnits = 32, .maxTextureSize = 16384,
        .maxArrayTextureLayers = 2048, .maxUniformComponents = 4096,
        .maxColorAttachments = 8, .maxAnisotropy = 16.0f, .vramMb = 2048,
        GX_RHI_VPROFILE_FULL_FLAGS,
    },
    {
        .name = "gtx950-2gb",
        .glMajor = 4, .glMinor = 5, .shaderModel = 450,
        .maxTextureUnits = 128, .maxFragmentTextureUnits = 32,
        .maxVertexTextureUnits = 32, .maxTextureSize = 16384,
        .maxArrayTextureLayers = 2048, .maxUniformComponents = 4096,
        .maxColorAttachments = 8, .maxAnisotropy = 16.0f, .vramMb = 2048,
        GX_RHI_VPROFILE_FULL_FLAGS,
    },
    {
        .name = "gtx1050-2gb",
        .glMajor = 4, .glMinor = 5, .shaderModel = 450,
        .maxTextureUnits = 128, .maxFragmentTextureUnits = 32,
        .maxVertexTextureUnits = 32, .maxTextureSize = 16384,
        .maxArrayTextureLayers = 2048, .maxUniformComponents = 4096,
        .maxColorAttachments = 8, .maxAnisotropy = 16.0f, .vramMb = 2048,
        GX_RHI_VPROFILE_FULL_FLAGS,
    },
    {
        .name = "rx550-2gb",
        .glMajor = 4, .glMinor = 5, .shaderModel = 450,
        .maxTextureUnits = 128, .maxFragmentTextureUnits = 32,
        .maxVertexTextureUnits = 32, .maxTextureSize = 16384,
        .maxArrayTextureLayers = 2048, .maxUniformComponents = 4096,
        .maxColorAttachments = 8, .maxAnisotropy = 16.0f, .vramMb = 2048,
        GX_RHI_VPROFILE_FULL_FLAGS,
    },
    //[ai: idea=GX-I301, reason="proposed reference-card clamps for weak-GPU measurement"]
    {
        .name = "gt210-512mb",
        .glMajor = 3, .glMinor = 3, .shaderModel = 330,
        .maxTextureUnits = 96, .maxFragmentTextureUnits = 32,
        .maxVertexTextureUnits = 32, .maxTextureSize = 8192,
        .maxArrayTextureLayers = 256, .maxUniformComponents = 1024,
        .maxColorAttachments = 8, .maxAnisotropy = 16.0f, .vramMb = 512,
        .hasFBO = 1, .hasTransformFeedback = 1,
        .hasGeometryShaders = 1, .hasMSTexture = 1, .hasInstancing = 1,
        .hasRGTC = 1,
    },
    {
        .name = "gt420-1gb",
        .glMajor = 4, .glMinor = 2, .shaderModel = 420,
        .maxTextureUnits = 96, .maxFragmentTextureUnits = 32,
        .maxVertexTextureUnits = 32, .maxTextureSize = 16384,
        .maxArrayTextureLayers = 2048, .maxUniformComponents = 1024,
        .maxColorAttachments = 8, .maxAnisotropy = 16.0f, .vramMb = 1024,
        .hasFBO = 1, .hasTransformFeedback = 1, .hasTessellation = 1,
        .hasShaderSubroutine = 1, .hasProgramBinary = 1,
        .hasMultiDrawIndirect = 1, .hasCubeMapArray = 1,
        .hasGeometryShaders = 1, .hasMSTexture = 1, .hasInstancing = 1,
        .hasImmutableStorage = 1, .hasBPTC = 1, .hasRGTC = 1,
    },
    {
        .name = "hd7750-1gb",
        .glMajor = 4, .glMinor = 2, .shaderModel = 420,
        .maxTextureUnits = 32, .maxFragmentTextureUnits = 16,
        .maxVertexTextureUnits = 16, .maxTextureSize = 16384,
        .maxArrayTextureLayers = 2048, .maxUniformComponents = 1024,
        .maxColorAttachments = 8, .maxAnisotropy = 16.0f, .vramMb = 1024,
        .hasFBO = 1, .hasTransformFeedback = 1, .hasTessellation = 1,
        .hasShaderSubroutine = 1, .hasProgramBinary = 1,
        .hasMultiDrawIndirect = 1, .hasCubeMapArray = 1,
        .hasGeometryShaders = 1, .hasMSTexture = 1, .hasInstancing = 1,
        .hasImmutableStorage = 1, .hasBPTC = 1, .hasRGTC = 1,
    },
    {
        .name = "hd5770-1gb",
        .glMajor = 4, .glMinor = 4, .shaderModel = 440,
        .maxTextureUnits = 32, .maxFragmentTextureUnits = 16,
        .maxVertexTextureUnits = 16, .maxTextureSize = 16384,
        .maxArrayTextureLayers = 2048, .maxUniformComponents = 1024,
        .maxColorAttachments = 8, .maxAnisotropy = 16.0f, .vramMb = 1024,
        .hasFBO = 1, .hasTransformFeedback = 1, .hasTessellation = 1,
        .hasShaderSubroutine = 1, .hasProgramBinary = 1,
        .hasMultiDrawIndirect = 1, .hasCompute = 1, .hasSSBO = 1,
        .hasCubeMapArray = 1, .hasGeometryShaders = 1, .hasMSTexture = 1,
        .hasInstancing = 1, .hasImmutableStorage = 1, .hasBPTC = 1,
        .hasRGTC = 1,
    },
    {
        .name = "uhd620-2gb",
        .glMajor = 4, .glMinor = 5, .shaderModel = 450,
        .maxTextureUnits = 128, .maxFragmentTextureUnits = 32,
        .maxVertexTextureUnits = 32, .maxTextureSize = 16384,
        .maxArrayTextureLayers = 2048, .maxUniformComponents = 4096,
        .maxColorAttachments = 8, .maxAnisotropy = 16.0f, .vramMb = 2048,
        .hasFBO = 1, .hasTransformFeedback = 1, .hasTessellation = 1,
        .hasShaderSubroutine = 1, .hasProgramBinary = 1,
        .hasMultiDrawIndirect = 1, .hasCompute = 1, .hasSSBO = 1,
        .hasCubeMapArray = 1, .hasGeometryShaders = 1, .hasMSTexture = 1,
        .hasInstancing = 1, .hasImmutableStorage = 1,
        .hasLayeredShadows = 1, .hasBPTC = 1, .hasRGTC = 1,
    },
};

#undef GX_RHI_VPROFILE_FULL_FLAGS

static gX_I1 gX_RHI_EqualsCI(const gX_I8 *a, const gX_I8 *b)
{
    if (!a || !b) return 0;
    while (*a && *b) {
        gX_I8 ca = *a;
        gX_I8 cb = *b;
        if (ca >= 'A' && ca <= 'Z') ca = (gX_I8)(ca - 'A' + 'a');
        if (cb >= 'A' && cb <= 'Z') cb = (gX_I8)(cb - 'A' + 'a');
        if (ca != cb) return 0;
        a++;
        b++;
    }
    return *a == '\0' && *b == '\0';
}

static gX_I32 gX_RHI_ClampI32(gX_I32 actual, gX_I32 cap)
{
    if (actual <= 0 || cap <= 0) return actual;
    return actual < cap ? actual : cap;
}

static gX_U32 gX_RHI_ParsePositiveU32(const gX_I8 *text)
{
    if (!text || !text[0]) return 0;
    gX_U32 value = 0;
    for (const gX_I8 *p = text; *p; p++) {
        if (*p < '0' || *p > '9') return 0;
        value = value * 10u + (gX_U32)(*p - '0');
        if (value > 65536u) return 0;
    }
    return value;
}

static gX_I0 gX_RHI_ApplyVirtualGpu(gX_RHI_Caps *caps)
{
    caps->virtualProfile = NULL;
    caps->virtualVramMb = 0;
    const gX_I8 *name = getenv("GX_VIRTUAL_GPU");
    if (name && name[0]) {
        const gX_RHI_VirtualGpuProfile *profile = NULL;
        for (gX_U32 i = 0; i < sizeof(gX_RHI_VirtualProfiles)
                / sizeof(gX_RHI_VirtualProfiles[0]); i++) {
            if (gX_RHI_EqualsCI(name, gX_RHI_VirtualProfiles[i].name)) {
                profile = &gX_RHI_VirtualProfiles[i];
                break;
            }
        }
        if (!profile) {
            gX_TraceLog(gX_LOG_WARNING,
                "VIRTUAL_GPU: unknown profile '%s' ignored (caps unchanged)",
                (const char *)name);
        } else {
            caps->virtualProfile = profile->name;
            caps->virtualVramMb = profile->vramMb;
            if (caps->glMajor > 0 && (caps->glMajor > profile->glMajor
                    || (caps->glMajor == profile->glMajor
                        && caps->glMinor > profile->glMinor))) {
                caps->glMajor = profile->glMajor;
                caps->glMinor = profile->glMinor;
            }
            if (caps->shaderModel > profile->shaderModel)
                caps->shaderModel = profile->shaderModel;
            caps->hasFBO = caps->hasFBO && profile->hasFBO;
            caps->hasTransformFeedback = caps->hasTransformFeedback
                && profile->hasTransformFeedback;
            caps->hasTessellation = caps->hasTessellation
                && profile->hasTessellation;
            caps->hasShaderSubroutine = caps->hasShaderSubroutine
                && profile->hasShaderSubroutine;
            caps->hasProgramBinary = caps->hasProgramBinary
                && profile->hasProgramBinary;
            caps->hasBindless = caps->hasBindless && profile->hasBindless;
            caps->hasMultiDrawIndirect = caps->hasMultiDrawIndirect
                && profile->hasMultiDrawIndirect;
            caps->hasCompute = caps->hasCompute && profile->hasCompute;
            caps->hasSSBO = caps->hasSSBO && profile->hasSSBO;
            caps->hasCubeMapArray = caps->hasCubeMapArray
                && profile->hasCubeMapArray;
            caps->hasGeometryShaders = caps->hasGeometryShaders
                && profile->hasGeometryShaders;
            caps->hasMSTexture = caps->hasMSTexture && profile->hasMSTexture;
            caps->hasInstancing = caps->hasInstancing && profile->hasInstancing;
            caps->hasImmutableStorage = caps->hasImmutableStorage
                && profile->hasImmutableStorage;
            caps->hasLayeredShadows = caps->hasLayeredShadows
                && profile->hasLayeredShadows;
            caps->hasBPTC = caps->hasBPTC && profile->hasBPTC;
            caps->hasRGTC = caps->hasRGTC && profile->hasRGTC;
            caps->maxTextureUnits = gX_RHI_ClampI32(caps->maxTextureUnits,
                profile->maxTextureUnits);
            caps->maxFragmentTextureUnits = gX_RHI_ClampI32(
                caps->maxFragmentTextureUnits,
                profile->maxFragmentTextureUnits);
            caps->maxVertexTextureUnits = gX_RHI_ClampI32(
                caps->maxVertexTextureUnits, profile->maxVertexTextureUnits);
            caps->maxTextureSize = gX_RHI_ClampI32(caps->maxTextureSize,
                profile->maxTextureSize);
            caps->maxArrayTextureLayers = gX_RHI_ClampI32(
                caps->maxArrayTextureLayers, profile->maxArrayTextureLayers);
            caps->maxUniformComponents = gX_RHI_ClampI32(
                caps->maxUniformComponents, profile->maxUniformComponents);
            caps->maxColorAttachments = gX_RHI_ClampI32(
                caps->maxColorAttachments, profile->maxColorAttachments);
            if (caps->maxAnisotropy > profile->maxAnisotropy)
                caps->maxAnisotropy = profile->maxAnisotropy;
            gX_U32 bones = 0;
            gX_U32 instances = 0;
            gX_RHI_CapsPaletteLimits(caps, &bones, &instances);
            caps->maxBonePalette = (gX_I32)bones;
            caps->maxInstancePalette = (gX_I32)instances;
            gX_TraceLog(gX_LOG_NOTICE,
                "VIRTUAL_GPU: profile=%s vram_mb=%u simulated=1 "
                "(caps clamped; not hardware evidence)",
                (const char *)profile->name, (unsigned)profile->vramMb);
        }
    }
    const gX_I8 *vram = getenv("GX_VIRTUAL_VRAM_MB");
    if (vram && vram[0]) {
        gX_U32 mb = gX_RHI_ParsePositiveU32(vram);
        if (mb == 0) {
            gX_TraceLog(gX_LOG_WARNING,
                "VIRTUAL_GPU: invalid GX_VIRTUAL_VRAM_MB '%s' ignored",
                (const char *)vram);
        } else {
            caps->virtualVramMb = mb;
            gX_TraceLog(gX_LOG_NOTICE,
                "VIRTUAL_GPU: virtual_vram_mb=%u simulated=1",
                (unsigned)mb);
        }
    }
}
#endif

//ai: GX-I237 — derive skin/instance palette sizes from the vertex uniform
//    component budget, reserving headroom for other active uniforms.
GX_NOINLINE_OPTIMIZE_OS
gX_I0 gX_RHI_CapsPaletteLimits(const gX_RHI_Caps *caps,
    gX_U32 *bonesOut, gX_U32 *instancesOut)
{
    static const gX_U16 thresholds[8] = {
        288u, 320u, 384u, 512u, 768u, 1024u, 1792u, 3328u
    };
    gX_U32 comps = (caps && caps->maxUniformComponents > 0)
        ? (gX_U32)caps->maxUniformComponents : 4096u;
    gX_U32 level = 0;
    while (level < 8u && comps >= thresholds[level]) level++;
    gX_U32 bones = level ? (1u << (level - 1u)) : 0u;
    *bonesOut = bones;
    *instancesOut = level > 5u ? bones >> 1 : bones;
}

const gX_RHI_Caps *gX_RHI_GetCaps(gX_I0)
{
    if (gX_CapsDetected) return &gX_Caps;
    gX_CapsDetected = 1;

    // --- GL version strings → major/minor + shaderModel ---
    const gX_I8 *verStr = gX_RHI_GetString(GL_VERSION);
    const gX_I8 *glslStr = gX_RHI_GetString(GL_SHADING_LANGUAGE_VERSION);
    const gX_I8 *rendererStr = gX_RHI_GetString(gX_RHI_RENDERER);
    gX_Caps.isSoftware = gX_RHI_IsSoftwareRenderer(rendererStr);

    //opencode: detect OpenGL ES — GL_VERSION on an ES context reads like
    //   "OpenGL ES 3.2 Mesa 24.x" (or "OpenGL ES-CM" on very old ES2), and
    //   the GLSL string "OpenGL ES GLSL ES 3.20". Desktop reads "4.6" /
    //   "4.60". The ES flag drives the entire feature-level mapping below.
    gX_I1 isGLES = 0;
    if (verStr && strstr(verStr, "OpenGL ES") != NULL) isGLES = 1;
    gX_Caps.isGLES = isGLES;

    gX_I32 major = 0, minor = 0;
    parseVersion(verStr, &major, &minor);
    gX_Caps.glMajor = major;
    gX_Caps.glMinor = minor;

    // GLSL "4.60" → 460, "3.30" → 330, "3.00 ES" → 300, "3.20 ES" → 320
    gX_I32 sMajor = 0, sMinor = 0;
    parseVersion(glslStr, &sMajor, &sMinor);
    gX_Caps.shaderModel = (sMajor > 0) ? (sMajor * 100 + sMinor) : 0;

    // --- numeric limits ---
    gX_RHI_GetIntegerv(GL_MAX_COMBINED_TEXTURE_IMAGE_UNITS, &gX_Caps.maxTextureUnits);
    gX_RHI_GetIntegerv(gX_RHI_MAX_TEXTURE_IMAGE_UNITS, &gX_Caps.maxFragmentTextureUnits);
    gX_RHI_GetIntegerv(gX_RHI_MAX_VERTEX_TEXTURE_IMAGE_UNITS, &gX_Caps.maxVertexTextureUnits);
    gX_RHI_GetIntegerv(GL_MAX_TEXTURE_SIZE, &gX_Caps.maxTextureSize);
    gX_RHI_GetIntegerv(GL_MAX_ARRAY_TEXTURE_LAYERS, &gX_Caps.maxArrayTextureLayers);
    gX_RHI_GetIntegerv(GL_MAX_VERTEX_UNIFORM_COMPONENTS, &gX_Caps.maxUniformComponents);
    gX_U32 paletteBones = 0, paletteInstances = 0;
    gX_RHI_CapsPaletteLimits(&gX_Caps, &paletteBones, &paletteInstances);
    gX_Caps.maxBonePalette = (gX_I32)paletteBones;
    gX_Caps.maxInstancePalette = (gX_I32)paletteInstances;
    gX_RHI_GetIntegerv(GL_MAX_COLOR_ATTACHMENTS, &gX_Caps.maxColorAttachments);
    //ai: anisotropic filtering is an extension limit, not a core version
    //    feature; report 1 (unsupported) unless the extension is present.
    gX_Caps.maxAnisotropy = 1.0f;
    if (hasExt("GL_EXT_texture_filter_anisotropic"))
        gX_RHI_GetFloatv(gX_RHI_MAX_TEXTURE_MAX_ANISOTROPY,
            &gX_Caps.maxAnisotropy);

    // --- feature flags (hardware support, ignores user level gating) ---
    // Base FBO/transform-feedback features (GL 3.0+ / ES 3.0+ or extension):
    gX_Caps.hasFBO = isGLES
        ? (major >= 3 || hasExt("GL_OES_framebuffer_object")
            || hasExt("GL_EXT_framebuffer_object"))
        : (major >= 3 || hasExt("GL_ARB_framebuffer_object")
            || hasExt("GL_EXT_framebuffer_object"));
    gX_Caps.hasTransformFeedback = isGLES
        ? (major >= 3 || hasExt("GL_EXT_transform_feedback"))
        : (major >= 3 || hasExt("GL_EXT_transform_feedback")
            || hasExt("GL_ARB_transform_feedback2"));
    //opencode: program binary is core in ES 3.0+ (glGetProgramBinary); desktop
    //   needs GL 4.1+ or the ARB extension.
    gX_Caps.hasProgramBinary = isGLES
        ? (major >= 3)
        : (major > 4 || (major == 4 && minor >= 1)
            || hasExt("GL_ARB_get_program_binary"));
    //opencode: multisample textures — desktop GL 3.2+; ES 3.1+ only (ES 3.0
    //   has renderbuffer MSAA but no MS textures). glTexImage2DMultisample is
    //   desktop-only; ES uses glTexStorage2DMultisample.
    gX_Caps.hasMSTexture = isGLES ? (sMajor >= 3 && sMinor >= 1) : (major > 3 || (major == 3 && minor >= 2));
    //opencode: geometry shaders — desktop GL 3.2+; ES 3.2+ only (never in
    //   ES 3.0/3.1). The renderer gates .geom loads behind this.
    gX_Caps.hasGeometryShaders = isGLES ? (sMajor >= 3 && sMinor >= 2)
                                         : (major > 3 || (major == 3 && minor >= 2) || hasExt("GL_ARB_geometry_shader4"));
    //opencode: draw instancing is desktop GL 3.1+ (or ARB_draw_instanced)
    //   and GLES 3.0+. The renderer's selected-level policy gates this raw
    //   hardware capability separately in gfx/gl_level.c.
    gX_Caps.hasInstancing = isGLES ? (major >= 3)
                                    : (major > 3 || (major == 3 && minor >= 1)
                                       || hasExt("GL_ARB_draw_instanced"));
    //opencode: immutable texture storage (glTexStorage2D/3D) is desktop
    //   GL 4.2+ or GL_ARB_texture_storage; ES 3.0+ has it in core. The RHI
    //   texture layer falls back to mutable glTexImage allocation without it
    //   (native GL 3.0 has neither the core entry nor, on most Mesas, the
    //   extension — calling the NULL glad pointer would crash).
    gX_Caps.hasImmutableStorage = isGLES ? (major >= 3)
        : (major > 4 || (major == 4 && minor >= 2) || hasExt("GL_ARB_texture_storage"));
    //ai: E5 layered point shadows need a 4.3 context
    //   (ARB_shader_viewport_layer_array).
    gX_Caps.hasLayeredShadows = !isGLES
        && (major > 4 || (major == 4 && minor >= 3)
            || hasExt("GL_ARB_shader_viewport_layer_array"));
    //ai: E6 — RGTC is desktop GL 3.0+; BPTC/BC7 is GL 4.2+ or its ARB extension.
    gX_Caps.hasRGTC = !isGLES
        && (major > 3 || (major == 3 && minor >= 0)
            || hasExt("GL_ARB_texture_compression_rgtc"));
    gX_Caps.hasBPTC = !isGLES
        && (major > 4 || (major == 4 && minor >= 2)
            || hasExt("GL_ARB_texture_compression_bptc"));

    if (isGLES) {
        //opencode: ES level ladder — ES 3.0 → LEVEL_300, ES 3.1 → compute+SSBO,
        //   ES 3.2 → geometry. Desktop-only features (tessellation, bindless,
        //   cube-map arrays) are never available on any ES version.
        gX_I32 lvl = GX_RHI_LEVEL_300;
        if (major > 3 || (major == 3 && minor >= 1)) lvl = GX_RHI_LEVEL_330;
        if (major > 3 || (major == 3 && minor >= 2)) lvl = GX_RHI_LEVEL_400;
        gX_Caps.hasTessellation      = 0;
        gX_Caps.hasShaderSubroutine  = 0;
        gX_Caps.hasBindless          = 0;
        gX_Caps.hasCubeMapArray      = 0;
        gX_Caps.hasMultiDrawIndirect = (lvl >= GX_RHI_LEVEL_330);   // ES 3.1+
        gX_Caps.hasCompute           = (lvl >= GX_RHI_LEVEL_330);   // ES 3.1+
        gX_Caps.hasSSBO              = (lvl >= GX_RHI_LEVEL_330);   // ES 3.1+
    } else {
        gX_I32 lvl = GX_RHI_LEVEL_330;
        if (major > 4 || (major == 4 && minor >= 3)) lvl = GX_RHI_LEVEL_430;
        else if (major > 4 || (major == 4 && minor >= 2)) lvl = GX_RHI_LEVEL_420;
        else if (major > 4 || (major == 4 && minor >= 1)) lvl = GX_RHI_LEVEL_410;
        else if (major >= 4) lvl = GX_RHI_LEVEL_400;

        gX_Caps.hasTessellation      = (lvl >= GX_RHI_LEVEL_400) || hasExt("GL_ARB_tessellation_shader");
        gX_Caps.hasShaderSubroutine  = (lvl >= GX_RHI_LEVEL_400) || hasExt("GL_ARB_shader_subroutine");
        gX_Caps.hasBindless          = hasExt("GL_ARB_bindless_texture")
            && gX_RHI_HasBindlessProcs();
        gX_Caps.hasMultiDrawIndirect = (lvl >= GX_RHI_LEVEL_420) || hasExt("GL_ARB_multi_draw_indirect");
        gX_Caps.hasCompute           = (lvl >= GX_RHI_LEVEL_430) || hasExt("GL_ARB_compute_shader");
        gX_Caps.hasSSBO              = (lvl >= GX_RHI_LEVEL_430) || hasExt("GL_ARB_shader_storage_buffer_object");
        gX_Caps.hasCubeMapArray      = (lvl >= GX_RHI_LEVEL_400) || hasExt("GL_ARB_texture_cube_map_array");
    }
#ifndef GX_LEAN_RELEASE
    gX_RHI_ApplyVirtualGpu(&gX_Caps);
#endif

    gX_TraceLog(gX_LOG_INFO, "RHI caps: %s %d.%d (GLSL %d) units=%d tex=%d uniforms=%d attachments=%d compute=%d ssbo=%d bindless=%d geom=%d ms=%d instancing=%d immStorage=%d software=%d",
        isGLES ? "GLES" : "GL", gX_Caps.glMajor, gX_Caps.glMinor, gX_Caps.shaderModel,
        gX_Caps.maxTextureUnits, gX_Caps.maxTextureSize, gX_Caps.maxUniformComponents,
        gX_Caps.maxColorAttachments, gX_Caps.hasCompute, gX_Caps.hasSSBO, gX_Caps.hasBindless,
        gX_Caps.hasGeometryShaders, gX_Caps.hasMSTexture, gX_Caps.hasInstancing,
        gX_Caps.hasImmutableStorage, (gX_I32)gX_Caps.isSoftware);

    return &gX_Caps;
}

gX_I0 gX_RHI_Caps_Invalidate(gX_I0)
{
    gX_CapsDetected = 0;
    gX_Caps = (gX_RHI_Caps){0};
}

//opencode: desktop legacy-GLSL selector — native GL 3.x reports its real
// GLSL (130/140/150) and the preprocessor matches that dialect; anything
// 330+ (or ES) stays on the production path. Returns 0 for modern contexts.
// The GX_GLSL130 hook deliberately stays opt-in: it lets the GL3.3
// development host compile the 130 dialect while native-context work proceeds.
gX_I32 gX_RHI_Shader_LegacyGLSL(gX_I0)
{
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    const gX_I8 *force = getenv("GX_GLSL130");
    if (!caps || caps->isGLES || caps->shaderModel < 130) return 0;
    if (force && force[0] && force[0] != '0') return 130;
    if (caps->shaderModel < 140) return 130;
    if (caps->shaderModel < 150) return 140;
    if (caps->shaderModel < 330) return 150;
    return 0;
}

//opencode: GLSL #version header for internal hardcoded shaders (ES-aware).
const gX_I8 *gX_RHI_Shader_VersionHeader(gX_I1 isFragment)
{
    if (gX_Caps.isGLES) {
        return isFragment ? "#version 300 es\nprecision highp float;\n" : "#version 300 es\n";
    }
    switch (gX_RHI_Shader_LegacyGLSL()) {
        case 130: return "#version 130\n";
        case 140: return "#version 140\n";
        case 150: return "#version 150\n";
        default: break;
    }
    return "#version 330\n";
}
