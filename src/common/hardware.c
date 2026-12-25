/**********************************************************************************************
*
*   [gX: src/common/hardware.c]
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


//ai: hardware requirement tiers + the runtime capability report. The tier
//   rules are deliberately feature-based (what the engine can run), so they
//   are portable and unit-testable; docs/hardware.md adds example hardware.

#include "hardware.h"

#include <stdio.h>
#include <string.h>

#include "log.h"
#include "../rhi/rhi.h"
#include "../rhi/rhi_state.h"
#include "../rhi/rhi_debug.h"
#include "../wrappers/window.h"

const gX_I8 *gX_Hardware_Tier_String(gX_HardwareTier tier)
{
    switch (tier) {
        case gX_HW_TIER_BELOW_MINIMUM: return "below-minimum";
        case gX_HW_TIER_MINIMUM:       return "minimum";
        case gX_HW_TIER_STANDARD:      return "standard";
        case gX_HW_TIER_RECOMMENDED:   return "recommended";
        default:                       return "unknown";
    }
}

//[ai: idea=GX-I301, reason="branch-specific tier reasons and renderer class"]
static gX_I1 hw_meets_shader_base(const gX_RHI_Caps *caps)
{
    if (!caps) return false;
    if (caps->isGLES) return caps->shaderModel >= 300;
    return caps->shaderModel >= 330;
}

static gX_I1 hw_is_recommended(const gX_RHI_Caps *caps)
{
    //ai: capability-driven — the default desktop core context may advertise
    //   3.3 while ARB extensions carry the real features, so the tier follows
    //   the probed flags, not the version string.
    if (caps->isGLES) return false;
    return caps->hasCompute && caps->hasSSBO && caps->hasBindless
        && caps->hasCubeMapArray && caps->hasTessellation;
}

static gX_I1 hw_is_standard(const gX_RHI_Caps *caps)
{
    if (caps->hasCompute && caps->hasSSBO) return true;
    if (!caps->isGLES && caps->glMajor == 4 && caps->glMinor >= 2)
        return true;
    return false;
}

gX_HardwareTier gX_Hardware_Tier_Classify(const gX_RHI_Caps *caps,
    gX_I8 *reason, gX_U32 reasonSize)
{
    if (reason && reasonSize > 0) reason[0] = '\0';
    if (!caps) {
        if (reason && reasonSize > 0)
            snprintf((char *)reason, reasonSize, "no RHI capability data");
        return gX_HW_TIER_BELOW_MINIMUM;
    }
    gX_I1 shaderOk = hw_meets_shader_base(caps);
    if (!shaderOk || !caps->hasFBO) {
        if (reason && reasonSize > 0) {
            const char *label = caps->isGLES ? "GLSL ES 300" : "GLSL 330";
            if (!shaderOk && !caps->hasFBO)
                snprintf((char *)reason, reasonSize,
                    "needs %s shader support (found %d) and framebuffer objects",
                    label, caps->shaderModel);
            else if (!shaderOk)
                snprintf((char *)reason, reasonSize,
                    "needs %s shader support (found %d)",
                    label, caps->shaderModel);
            else
                snprintf((char *)reason, reasonSize,
                    "needs framebuffer objects");
        }
        return gX_HW_TIER_BELOW_MINIMUM;
    }
    if (hw_is_recommended(caps)) {
        if (reason && reasonSize > 0) {
            snprintf((char *)reason, reasonSize,
                "full feature set: compute + SSBO + bindless + cube-map "
                "arrays + tessellation");
        }
        return gX_HW_TIER_RECOMMENDED;
    }
    if (hw_is_standard(caps)) {
        if (reason && reasonSize > 0) {
            if (caps->hasCompute && caps->hasSSBO)
                snprintf((char *)reason, reasonSize,
                    "compute + SSBO available (GPU light culling, compute "
                    "effects)");
            else
                snprintf((char *)reason, reasonSize,
                    "desktop GL 4.2+ raster path (compute+SSBO tier "
                    "unavailable)");
        }
        return gX_HW_TIER_STANDARD;
    }
    if (reason && reasonSize > 0) {
        snprintf((char *)reason, reasonSize,
            "forward renderer + GUI; compute+SSBO tier unavailable");
    }
    return gX_HW_TIER_MINIMUM;
}

//[ai: idea=GX-I301, reason="expose software rasterizers without guessing acceleration"]
static const gX_I8 *hw_renderer_class(const gX_RHI_Caps *caps,
    const gX_I8 *renderer)
{
    if (!caps || !renderer || !renderer[0]) return (const gX_I8 *)"unknown";
    return caps->isSoftware ? (const gX_I8 *)"software"
                            : (const gX_I8 *)"hardware";
}

gX_I0 gX_Hardware_Report(gX_I0)
{
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (!caps) {
        gX_TraceLog(gX_LOG_ERROR, "HW_REPORT: no RHI caps (context missing)");
        return;
    }
    const gX_I8 *vendor = gX_RHI_GetString(gX_RHI_VENDOR);
    const gX_I8 *renderer = gX_RHI_GetString(gX_RHI_RENDERER);
    const gX_I8 *version = gX_RHI_GetString(gX_RHI_VERSION);
    const gX_I8 *shading = gX_RHI_GetString(gX_RHI_SHADING_LANGUAGE_VERSION);
    gX_TraceLog(gX_LOG_NOTICE, "HW_REPORT: vendor=\"%s\" renderer=\"%s\" "
        "version=\"%s\" glsl=\"%s\"",
        vendor ? (const char *)vendor : "?",
        renderer ? (const char *)renderer : "?",
        version ? (const char *)version : "?",
        shading ? (const char *)shading : "?");
    gX_TraceLog(gX_LOG_NOTICE, "HW_REPORT: gl=%d.%d es=%d shader=%d",
        caps->glMajor, caps->glMinor, (gX_I32)caps->isGLES,
        caps->shaderModel);
    gX_TraceLog(gX_LOG_NOTICE, "HW_REPORT: flags compute=%d ssbo=%d "
        "bindless=%d tess=%d subroutine=%d cubemaparray=%d immutable=%d "
        "mstex=%d instancing=%d geometry=%d multidraw=%d programbinary=%d "
        "transformfeedback=%d fbo=%d",
        (gX_I32)caps->hasCompute, (gX_I32)caps->hasSSBO,
        (gX_I32)caps->hasBindless, (gX_I32)caps->hasTessellation,
        (gX_I32)caps->hasShaderSubroutine, (gX_I32)caps->hasCubeMapArray,
        (gX_I32)caps->hasImmutableStorage, (gX_I32)caps->hasMSTexture,
        (gX_I32)caps->hasInstancing, (gX_I32)caps->hasGeometryShaders,
        (gX_I32)caps->hasMultiDrawIndirect, (gX_I32)caps->hasProgramBinary,
        (gX_I32)caps->hasTransformFeedback, (gX_I32)caps->hasFBO);
    gX_TraceLog(gX_LOG_NOTICE, "HW_REPORT: limits texture_units=%d "
        "texture_size=%d color_attachments=%d uniform_components=%d",
        caps->maxTextureUnits, caps->maxTextureSize,
        caps->maxColorAttachments, caps->maxUniformComponents);
    gX_TraceLog(gX_LOG_NOTICE, "HW_REPORT: renderer_class=%s",
        (const char *)hw_renderer_class(caps, renderer));
#ifndef GX_LEAN_RELEASE
    if (caps->virtualProfile || caps->virtualVramMb > 0) {
        gX_TraceLog(gX_LOG_NOTICE,
            "HW_REPORT: virtual_gpu=%s vram_mb=%u simulated=1",
            caps->virtualProfile ? (const char *)caps->virtualProfile : "none",
            (unsigned)caps->virtualVramMb);
    }
#endif
    gX_I8 reason[192];
    gX_HardwareTier tier = gX_Hardware_Tier_Classify(caps, reason,
        sizeof(reason));
    gX_TraceLog(gX_LOG_NOTICE, "HW_REPORT: tier=%s reason=\"%s\"",
        (const char *)gX_Hardware_Tier_String(tier), (const char *)reason);
}

// [ai: GX-I185 parallel raylib/RHI GL report; debug-only, no behavior change.]
#ifndef GX_LEAN_RELEASE
gX_I0 gX_Hardware_ReportParallel(gX_I0)
{
    if (!gX_RHI_Debug_ContextReady()) {
        gX_TraceLog(gX_LOG_WARNING,
            "RAYLIB_GL: RHI context not ready or not owner");
        return;
    }
    gX_BackendGlInfo backend = {0};
    gX_Backend_GlInfo(&backend);
    if (!backend.gpuReady) {
        gX_TraceLog(gX_LOG_WARNING,
            "RAYLIB_GL: compiled=%d.%d es=%d gpuReady=0 (context not ready)",
            backend.compiledMajor, backend.compiledMinor, backend.compiledES);
        return;
    }
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (!caps) return;
    gX_I32 viewport[4] = {0, 0, 0, 0};
    gX_I32 drawFbo = -1;
    gX_RHI_GetIntegerv(gX_RHI_VIEWPORT, viewport);
    gX_RHI_GetIntegerv(gX_RHI_DRAW_FRAMEBUFFER_BINDING, &drawFbo);
    gX_F32v2 dpi = gX_Window_GetScaleDPI();
    gX_TraceLog(gX_LOG_NOTICE,
        "RAYLIB_GL: compiled=%d.%d es=%d gpuReady=%d fbCache=%dx%d render=%dx%d "
        "screen=%dx%d dpi=%.2fx%.2f", backend.compiledMajor,
        backend.compiledMinor, backend.compiledES, backend.gpuReady,
        backend.framebufferWidth, backend.framebufferHeight,
        gX_GetRenderWidth(), gX_GetRenderHeight(), gX_GetScreenWidth(),
        gX_GetScreenHeight(), dpi.x, dpi.y);
    gX_TraceLog(gX_LOG_NOTICE,
        "RAYLIB_GL: state activeFbo=%u defaultShader=%u defaultTexture=%u "
        "defaultVS=%u defaultFS=%u", backend.activeFramebuffer,
        backend.defaultShaderId, backend.defaultTextureId,
        backend.defaultVShaderId, backend.defaultFShaderId);
    gX_TraceLog(gX_LOG_NOTICE,
        "RAYLIB_GL: support vao=%d instancing=%d texNPOT=%d texDepth=%d "
        "texFloat32=%d texFloat16=%d texCompDXT=%d texCompETC1=%d "
        "texCompETC2=%d texCompPVRT=%d texCompASTC=%d texMirrorClamp=%d "
        "texAniso=%d compute=%d ssbo=%d aniso=%.2f raylibDepthBits=%d",
        backend.vao, backend.instancing, backend.texNPOT, backend.texDepth,
        backend.texFloat32, backend.texFloat16, backend.texCompDXT,
        backend.texCompETC1, backend.texCompETC2, backend.texCompPVRT,
        backend.texCompASTC, backend.texMirrorClamp, backend.texAnisoFilter,
        backend.computeShader, backend.ssbo, backend.maxAnisotropy,
        backend.maxDepthBits);
    gX_TraceLog(gX_LOG_NOTICE,
        "RAYLIB_GL: compare api=%d.%d/%d.%d es=%d/%d fbCache=%dx%d viewport=%dx%d "
        "fbo=%u/%d compute=%d/%d ssbo=%d/%d instancing=%d/%d "
        "aniso=%.2f/%.2f", backend.compiledMajor, backend.compiledMinor,
        caps->glMajor, caps->glMinor, backend.compiledES, (gX_I32)caps->isGLES,
        backend.framebufferWidth, backend.framebufferHeight, viewport[2],
        viewport[3], backend.activeFramebuffer, drawFbo,
        backend.computeShader, (gX_I32)caps->hasCompute, backend.ssbo,
        (gX_I32)caps->hasSSBO, backend.instancing,
        (gX_I32)caps->hasInstancing, backend.maxAnisotropy,
        caps->maxAnisotropy);
}
#endif
