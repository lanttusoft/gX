/**********************************************************************************************
*
*   [gX: src/renderer/gfx/draw.c]
*   gX — a game engine
*
*   Copyright (c) 2025-2026 lanttu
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


//opencode: extracted from gfx.c DrawTo — per-pass draw wrappers
#include <stddef.h>
#include <string.h>
#include <math.h>
#include <stdio.h>

#include "../../common/log.h"
#include "../../common/alloc.h"
//ai: debug-only live depth allocation diagnostics; Release contains no probe hook.
#include "../../rhi/rhi_depth_probe.h"
#include "../../common/macros.h"
#include "../../common/profiler.h"
#include "../../common/path.h"
#include "../../common/platform.h"
#include "../../common/utils.h"
#include "../../common/utils/shader.h"
#include "../../gxmath/matrix.h"
#include "../../gxmath/constants.h"
#include "../gfx.h"
#include "glass_contract.h"
#include "../renderer.h"
#include "../../main.h"
#include "../../camera.h"
#include "../../wrappers/wrappers.h"
//opencode: gX — game/ephemeris dropped
//#include "../../game/ephemeris.h"
//#include "../../game/game.h"
#include "../cubemap.h"
#include "draw.h"
#include "boilerplate.h"
#include "motion_path.h"
#include "bloom.h"
#include "features.h"
#include "gl_level.h"
#include "dof.h"
#include "taa.h"
#include "motionblur.h"
#include "../../common/utils/billboard.h" //opencode: billboard markers
#include "../../rhi/rhi_fbo.h"
#include "../../rhi/rhi_gl.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_matrix.h"
#include "../../rhi/rhi_state.h"
#include "../../rhi/rhi_tex.h"
#include "../../rhi/rhi_buffer_audit.h"
#include "../../rhi/rhi_validate.h"
#include "../../rhi/batch.h"
#include "reflection_plane.h"
#include "rt_helpers.h"
//opencode: hunt - implicit-decl sweep

static gX_RendererGFX_Shader g_planarShader;
//opencode: v0.3.8 - planar pass depth as a SAMPLEABLE texture (was an RBO,
//   which the fog gen cannot read); owned here, consumed by PlanarFog
static gX_U32 g_planarDepthTex = 0;
#include <stdlib.h>
#include "../../rhi/gl_state.h"

//[ai: idea=GX-I349] cache hot draw-pass diagnostic hooks once per process.
typedef struct DrawEnv
{
    gX_I1 ready;
    gX_I1 shadowAdmitTrace;
#if !defined(GX_GLES)
    gX_I1 planarDepthStats;
#endif
    gX_I1 reflectionCaptureTrace;
    gX_I32 planarMax;
    gX_I1 cubemapSkipSet;
    gX_U64 cubemapSkipFrame;
    gX_I1 dynamicOriginTrace;
    gX_I1 ssrMapStats;
    gX_I1 ssrMarchTrace;
    gX_I1 ssrDeferSet;
    gX_I32 ssrDefer;
#ifndef GX_LEAN_RELEASE
    gX_I1 blendInherit;
    gX_I1 blendTrace;
    gX_I1 planarCaptureTrace;
    gX_I1 cubemapReuseTrace;
    gX_I1 depthPrecisionProbe;
    gX_I1 drawProgramTrace;
    gX_I1 ssrMapPoisonRejectSet;
    gX_U64 ssrMapPoisonRejectAt;
    gX_I1 ssrMarchSetupErrorSet;
    gX_U64 ssrMarchSetupErrorAt;
    gX_I1 ssrMarchPendingErrorSet;
    gX_U64 ssrMarchPendingErrorAt;
#endif
} DrawEnv;

static DrawEnv drawEnv;

static const DrawEnv *Draw_Env(gX_I0)
{
    DrawEnv *env = &drawEnv;
    if (env->ready) return env;
    env->shadowAdmitTrace = getenv("GX_T_SHADOW_ADMIT_TRACE") != NULL;
#if !defined(GX_GLES)
    env->planarDepthStats = getenv("GX_T_PLANAR_DEPTH_STATS") != NULL;
#endif
    env->reflectionCaptureTrace =
        getenv("GX_T_REFLECTION_CAPTURE_TRACE") != NULL;
    env->planarMax = GFX_PLANAR_MAX;
    {
        const gX_I8 *limitHook = getenv("GX_PLANAR_MAX");
        if (limitHook && limitHook[0])
        {
            gX_I32 requested = atoi((const char *)limitHook);
            if (requested >= 1 && requested <= GFX_PLANAR_MAX)
                env->planarMax = requested;
        }
    }
    {
        const gX_I8 *cubeSkipHook = getenv("GX_T_CUBEMAP_SKIP_FROM");
        if (cubeSkipHook && cubeSkipHook[0])
        {
            env->cubemapSkipSet = 1;
            env->cubemapSkipFrame = (gX_U64)strtoull(
                (const char *)cubeSkipHook, NULL, 10);
        }
    }
    env->dynamicOriginTrace = getenv("GX_DYNAMIC_ORIGIN_TRACE") != NULL;
    env->ssrMapStats = getenv("GX_T_SSR_MAP_STATS") != NULL;
    env->ssrMarchTrace = getenv("GX_T_SSR_MARCH_TRACE") != NULL;
    {
        const gX_I8 *deferHook = getenv("GX_T_DEFER");
        if (deferHook && deferHook[0])
        {
            env->ssrDeferSet = 1;
            env->ssrDefer = atoi((const char *)deferHook);
        }
    }
#ifndef GX_LEAN_RELEASE
    {
        const gX_I8 *hook = getenv("GX_T_BLEND_INHERIT");
        env->blendInherit = (hook && hook[0] == '1') ? 1 : 0;
    }
    {
        const gX_I8 *hook = getenv("GX_T_BLEND_TRACE");
        env->blendTrace = (hook && hook[0] == '1') ? 1 : 0;
    }
    env->planarCaptureTrace =
        getenv("GX_T_PLANAR_CAPTURE_TRACE") != NULL;
    env->cubemapReuseTrace = getenv("GX_T_CUBEMAP_REUSE_TRACE") != NULL;
    {
        const gX_I8 *probe = getenv("GX_DEPTH_PRECISION_PROBE");
        env->depthPrecisionProbe = (probe && probe[0] == '1') ? 1 : 0;
    }
    env->drawProgramTrace = getenv("GX_T_DRAW_PROGRAM_TRACE") != NULL;
    {
        const gX_I8 *hook = getenv("GX_T_SSR_MAP_POISON_REJECT_FRAME");
        if (hook && hook[0])
        {
            env->ssrMapPoisonRejectSet = 1;
            env->ssrMapPoisonRejectAt = (gX_U64)strtoull(
                (const char *)hook, NULL, 10);
        }
    }
    {
        const gX_I8 *hook = getenv("GX_T_SSR_MARCH_SETUP_ERROR_FRAME");
        if (hook && hook[0])
        {
            env->ssrMarchSetupErrorSet = 1;
            env->ssrMarchSetupErrorAt = (gX_U64)strtoull(
                (const char *)hook, NULL, 10);
        }
    }
    {
        const gX_I8 *hook = getenv("GX_T_SSR_MARCH_PENDING_ERROR_FRAME");
        if (hook && hook[0])
        {
            env->ssrMarchPendingErrorSet = 1;
            env->ssrMarchPendingErrorAt = (gX_U64)strtoull(
                (const char *)hook, NULL, 10);
        }
    }
#endif
    env->ready = 1;
    return env;
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I349] cache the launch-time glass debug admission once per process.
typedef struct GlassDebugEnv
{
    gX_I1 ready;
    gX_I1 admitted;
} GlassDebugEnv;

static GlassDebugEnv glassDebugEnv;
#endif

//[ai: idea=GX-I349] single shared glass-debug admission cache for all callers.
gX_I1 gX_RendererGFX_GlassRecordAdmitted(gX_I0)
{
#ifndef GX_LEAN_RELEASE
    GlassDebugEnv *env = &glassDebugEnv;
    if (!env->ready)
    {
        const gX_I8 *hook = getenv("GX_T_GLASS_DEBUG");
        env->admitted = (hook && hook[0] == '1') ? 1 : 0;
        env->ready = 1;
    }
    return env->admitted;
#else
    return 0;
#endif
}

//opencode: cubemap draw state — set by Draw_Reflections before rendering
static gX_RendererGFX *g_cubemap_gfx = NULL;
//ai: classify capture contents across all six callback invocations.
static gX_I1 g_cubemap_hasLocal = 0;
#ifndef GX_LEAN_RELEASE
//ai: GX-I212 P1 — diagnostic callback count for cache/diagnostic witnesses.
static gX_U32 g_cubemap_face_calls = 0;
#endif
//opencode: sky-only IBL capture — skip models and use the capture's own size.
static gX_I1 g_cubemap_sky_only = 0;
static gX_U32 g_cubemap_render_size = 0;

#ifndef GX_LEAN_RELEASE
//ai: GX-I215 F09 — opt-in asymmetric inherited blend seed/trace for pass restore witnesses.
static gX_I0 gfx_blend_test_seed(const char *label)
{
    (void)label;
    if (!Draw_Env()->blendInherit) return;
    gX_RHI_Enable(gX_RHI_BLEND);
    gX_RHI_Blend_Func_Separate(gX_RHI_SRC_ALPHA, gX_RHI_ONE,
        gX_RHI_ONE_MINUS_SRC_ALPHA, gX_RHI_ZERO);
    gX_RHI_Blend_Equation_Separate(gX_RHI_FUNC_SUBTRACT,
        gX_RHI_FUNC_REVERSE_SUBTRACT);
}

static gX_I0 gfx_blend_test_trace(const char *label)
{
    if (!Draw_Env()->blendTrace) return;
    gX_RHI_BlendState state = {0};
    gX_RHI_Blend_Save(&state);
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "BLEND_TRACE: label=%s enabled=%u src=%u dst=%u srcA=%u dstA=%u eq=%u eqA=%u",
        label, (gX_U32)state.enabled, state.srcRGB, state.dstRGB,
        state.srcAlpha, state.dstAlpha, state.equationRGB,
        state.equationAlpha);
}
#define GFX_BLEND_SEED(label) gfx_blend_test_seed(label)
#define GFX_BLEND_TRACE(label) gfx_blend_test_trace(label)
#else
#define GFX_BLEND_SEED(label) ((gX_I0)0)
#define GFX_BLEND_TRACE(label) ((gX_I0)0)
#endif

//ai: GX-I168 phase 1 — forward declaration: cubemap capture runs before the
//    planar helper definition but must exclude only admitted mirrors.
static gX_I1 gfx_model_planar_source(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model);

//ai: compile-isolated coverage experiment; default builds contain no readback hooks.
#if defined(GX_PROBE_COVERAGE_EXPERIMENT)
static gX_I1 gfx_probe_proxy_split_enabled(gX_I0)
{
    const gX_I8 *fixture = getenv("GX_PROBE_PROXY_FIXTURE");
    const gX_I8 *split = getenv("GX_PROBE_PROXY_SPLIT");
    const gX_I8 *coverage = getenv("GX_PROBE_COVERAGE");
    return fixture && strcmp((const char *)fixture, "1") == 0
        && split && strcmp((const char *)split, "1") == 0
        && coverage && strcmp((const char *)coverage, "2") == 0;
}

static gX_I32 gfx_probe_coverage_mode(gX_I0)
{
    const gX_I8 *hook = getenv("GX_PROBE_COVERAGE");
    if (hook && strcmp((const char *)hook, "2") == 0) return 2;
    return hook && strcmp((const char *)hook, "1") == 0 ? 1 : 0;
}

static gX_I0 gfx_probe_coverage_uniform(gX_Shader shader, gX_I32 mode)
{
    gX_RHI_Shader_Use(shader.id);
    gX_RHI_UniformInt(gX_RHI_GetUniformLocation(shader.id,
        (const gX_I8 *)"gXProbeCoverageCapture"), mode);
}

static gX_I0 gfx_probe_coverage_dump(gX_Camera3D *faceCam, gX_I32 faceIndex, gX_I32 mode)
{
    const gX_I8 *directory = getenv("GX_PROBE_COVERAGE_DIR");
    if (!directory || !directory[0]) return;
    if (maindata.frameCount < 30 || maindata.frameCount > 33) return;
    gX_I32 viewport[4];
    gX_RHI_GetIntegerv(gX_RHI_VIEWPORT, viewport);
    gX_U32 width = (gX_U32)viewport[2];
    gX_U32 height = (gX_U32)viewport[3];
    size_t count = (size_t)width * height * 4;
    gX_F32 *pixels = malloc(count * sizeof(gX_F32));
    if (!pixels)
    {
        gX_TraceLog_GFX(gX_LOG_ERROR, "PROBE_COVERAGE: readback allocation failed");
        return;
    }
    gX_U32 readFbo = gX_RHI_GetReadFBOResolved();
    if (!gX_RHI_ReadPixelsChecked(readFbo, readFbo != 0, 0, 0, width, height,
            gX_RHI_RGBA, gX_RHI_FLOAT, pixels)) {
        gX_TraceLog_GFX(gX_LOG_ERROR, "PROBE_COVERAGE: readback rejected");
        free(pixels);
        return;
    }
    gX_I8 path[512];
    snprintf((char *)path, sizeof(path), "%s/%llu_%g_%g_%g_%d.bin",
        (const char *)directory, (unsigned long long)maindata.frameCount,
        faceCam->position.x, faceCam->position.y, faceCam->position.z, faceIndex);
    FILE *file = fopen((const char *)path, "wb");
    gX_I1 ok = 0;
    if (file)
    {
        const gX_I8 *magic = (const gX_I8 *)(mode == 2 ? "GXDVF32" : "GXCVF32");
        gX_F32 origin[3] = {faceCam->position.x, faceCam->position.y, faceCam->position.z};
        ok = fwrite(magic, 8, 1, file) == 1
            && fwrite(&width, 4, 1, file) == 1
            && fwrite(&height, 4, 1, file) == 1
            && fwrite(&faceIndex, 4, 1, file) == 1
            && fwrite(origin, sizeof(origin), 1, file) == 1
            && fwrite(pixels, sizeof(gX_F32), count, file) == count;
        fclose(file);
    }
    free(pixels);
    if (!ok) gX_TraceLog_GFX(gX_LOG_ERROR, "PROBE_COVERAGE: dump failed %s", path);
}
#endif

//opencode: v0.1.16 — forward decl: procedural sky inner draw (defined below the
//   cubemap face callback, which uses it)
//ai: GX-I133 F01 — propagate the quad result so a rejected sky LUT does not
//    publish a current fog base.
static gX_I1 gfx_sky_upload_and_draw(gX_RendererGFX *gfx, gX_F32 w, gX_F32 h,
                                     gX_I1 equirect,
                                     gX_F32v3 cpos, gX_F32v3 ctarget, gX_F32v3 cup,
                                     gX_F32 fovy, gX_I1 ImageBackground);

//ai: the planar capture must draw its sky from the mirrored camera, not the
//    main camera; otherwise the mirror RT contains the main view's sky/ground
//    band while its models are mirrored (GX-I173 planar sky witness).
static gX_I1 gfx_sky_draw_to_camera(gX_RendererGFX *gfx,
    gX_RenderTexture target, gX_I1 equirect, gX_Camera3D *cam,
    gX_I1 ImageBackground);

//opencode: Phase 1 — MSAA resolve: copy the NAMED hdrMSAA target into
//   hdrScene. No handle swapping (the old MSAA_Bind rewrote hdrScene's
//   ids mid-frame); hdrScene keeps single-sample handles all frame, so
//   every hdrScene.texture reader stays valid. No-op when MSAA is off.
gX_I1 gX_RendererGFX_MSAA_Resolve(gX_RendererGFX *gfx)
{
    if (!gfx->bloom.hdrMSAA.wrapper.loadingState.loaded) {
        gfx->common.sceneDepthFresh = 1;
        return 1;
    }
    gX_U32 msaaFbo = gfx->bloom.hdrMSAA.wrapper.rt.id;
    gX_U32 dstFbo = gfx->bloom.hdrScene.wrapper.rt.id;
    if (msaaFbo == 0 || dstFbo == 0) {
        gfx->common.sceneDepthFresh = 1;
        return 1;
    }
    gX_U32 w = (gX_U32)maindata.renderWidth;
    gX_U32 h = (gX_U32)maindata.renderHeight;
    gX_RHI_FBO prevDraw = gX_RHI_GetDrawFBOResolved();
    gX_RHI_FBO prevRead = gX_RHI_GetReadFBOResolved();

    gX_Batch_Flush();
    gX_I1 prevScissor = gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST);
    if (prevScissor) gX_RHI_Disable(gX_RHI_SCISSOR_TEST);
    //opencode: MSAA resolve as two single-aspect blits (color, then depth).
    //   A combined COLOR+DEPTH multisample-resolve blit raises
    //   GL_INVALID_OPERATION on llvmpipe (Mesa) — the dst kept its cleared
    //   black while the render itself was fine ("llvmpipe blank composite",
    //   2026-09-07). Split blits are legal on every driver; color lands
    //   first so a depth-blit failure can never blank the frame.
#ifndef GX_LEAN_RELEASE
    const gX_I8 *forceColorFail = getenv("GX_T_MSAA_COLOR_FAIL");
    const gX_I8 *forceColorFailFrame = getenv("GX_T_MSAA_COLOR_FAIL_FRAME");
    gX_I1 colorFail = (forceColorFail && forceColorFail[0] == '1')
        || (forceColorFailFrame && forceColorFailFrame[0]
            && maindata.frameCount == (gX_U64)strtoull(
                (const char *)forceColorFailFrame, NULL, 10));
#else
    gX_I1 colorFail = 0;
#endif
    gX_I1 colorOk = 0;
    while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
    if (!colorFail) {
        gX_RHI_Blit(msaaFbo, dstFbo, 0, 0, w, h, 0, 0, w, h,
            gX_RHI_COLOR_BUFFER_BIT, gX_RHI_NEAREST);
        colorOk = gX_RHI_GetError() == gX_RHI_NO_ERROR;
    }
    gX_I1 colorCleared = 1;
#ifndef GX_LEAN_RELEASE
    const gX_I8 *forceClearFail = getenv("GX_T_MSAA_COLOR_CLEAR_FAIL");
    if (forceClearFail && forceClearFail[0] == '1')
        colorCleared = 0;
#endif
    if (!colorOk && colorCleared) {
        gX_I32 savedMask[4] = {1, 1, 1, 1};
        gX_RHI_GetIntegerv(gX_RHI_COLOR_WRITEMASK, savedMask);
        gX_RHI_Color_Mask(1, 1, 1, 1);
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        gX_RHI_BindFBO(dstFbo);
        gX_I1 bound = gX_RHI_GetDrawFBOActual() == dstFbo;
        gX_I1 drawBufferOk = 1;
        if (bound) {
            gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
            drawBufferOk = gX_RHI_GetError() == gX_RHI_NO_ERROR;
        }
        if (bound && drawBufferOk) {
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            gX_RHI_ClearColor(0.0f, 0.0f, 0.0f, 1.0f);
            gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT);
            colorCleared = gX_RHI_GetError() == gX_RHI_NO_ERROR;
        } else {
            colorCleared = 0;
        }
        gX_RHI_Color_Mask(savedMask[0] != 0, savedMask[1] != 0,
            savedMask[2] != 0, savedMask[3] != 0);
    }
    //ai: G02 — the scene and multisample depths must share a sized format.
    //    Probe the actual blit and fall back to a known far clear instead of
    //    consuming retained depth if the formats differ or the blit fails.
    gX_I1 depthResolved = 0;
    gX_I1 depthCleared = 0;
    gX_I32 sceneFormat = gX_RHI_Tex_InternalFormat(
        gfx->bloom.hdrScene.wrapper.rt.depth.id, gX_RHI_TEXTURE_2D);
    gX_I32 msaaFormat = gX_RHI_Tex_InternalFormat(
        gfx->bloom.hdrMSAA.wrapper.rt.depth.id,
        gX_RHI_TEXTURE_2D_MULTISAMPLE);
#ifndef GX_LEAN_RELEASE
    const gX_I8 *forceFail = getenv("GX_T_MSAA_DEPTH_FAIL");
    const gX_I8 *forceFailFrame = getenv("GX_T_MSAA_DEPTH_FAIL_FRAME");
    gX_I1 depthFail = (forceFail && forceFail[0] == '1')
        || (forceFailFrame && forceFailFrame[0]
            && maindata.frameCount == (gX_U64)strtoull(
                (const char *)forceFailFrame, NULL, 10));
#else
    gX_I1 depthFail = 0;
#endif
    if (colorOk && sceneFormat > 0 && sceneFormat == msaaFormat
        && !depthFail) {
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        gX_RHI_Blit(msaaFbo, dstFbo, 0, 0, w, h, 0, 0, w, h,
            gX_RHI_DEPTH_BUFFER_BIT, gX_RHI_NEAREST);
        depthResolved = gX_RHI_GetError() == gX_RHI_NO_ERROR;
    }
    if (!depthResolved) {
        //ai: GX-I192 — the far-clear fallback is accepted only after a
        //    verified bind and GL-clean clear of the actual depth target.
        gX_RHI_BindFBO(dstFbo);
        gX_I1 depthBound = gX_RHI_GetDrawFBOActual() == dstFbo;
        if (depthBound) {
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            gX_RHI_Depth_Write(1);
            gX_RHI_ClearDepth(1.0);
            gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT);
            depthCleared = gX_RHI_GetError() == gX_RHI_NO_ERROR;
        }
    }
    gfx->common.sceneDepthFresh = depthResolved || depthCleared;
    gX_I1 depthOk = depthResolved || depthCleared;
    if (prevScissor) gX_RHI_Enable(gX_RHI_SCISSOR_TEST);
    gX_RHI_BindDrawFBO(prevDraw);
    gX_RHI_BindReadFBO(prevRead);
#ifndef GX_LEAN_RELEASE
    {
        static gX_I32 loggedDepthOk = -1;
        static gX_I32 loggedColorOk = -1;
        const gX_I8 *trace = getenv("GX_T_MSAA_DEPTH_TRACE");
        if (!colorOk && loggedColorOk != 0) {
            loggedColorOk = 0;
            gX_TraceLog_GFX(gX_LOG_WARNING,
                colorCleared
                    ? "MSAA_COLOR: color resolve failed — scene color cleared"
                    : "MSAA_COLOR: color resolve failed — known clear failed; scene invalidated");
        }
        if (trace || loggedDepthOk != (gX_I32)depthOk) {
            loggedDepthOk = (gX_I32)depthOk;
            gX_TraceLog_GFX(depthOk ? gX_LOG_NOTICE : gX_LOG_WARNING,
                "MSAA_DEPTH: resolved=%d cleared=%d fallback=%s scene=%u/%d msaa=%u/%d color=%d",
                (gX_I32)depthResolved, (gX_I32)depthCleared,
                depthResolved ? "none" : "clear_far",
                gfx->bloom.hdrScene.wrapper.rt.depth.id, sceneFormat,
                gfx->bloom.hdrMSAA.wrapper.rt.depth.id, msaaFormat,
                (gX_I32)colorOk, (gX_I32)colorCleared);
        }
    }
#endif
    return colorOk;
}

//ai: GX-I176 C01 — diagnostic control: let capture geometry read main-view
//    screen-space inputs instead of the nonclustered capture path.
static gX_I1 gfx_capture_screen_space_legacy(void)
{
    const gX_I8 *hook = getenv("GX_T_CAPTURE_SCREEN_SPACE_LEGACY");
    return (hook && hook[0] == '1') ? 1 : 0;
}

//ai: GX-I176 C09 — one active jittered projection for raster-aligned
//   consumers; the legacy flag keeps the unjittered control.
static gX_Matrix gfx_projection_jittered(gX_RendererGFX *gfx, gX_I1 legacy)
{
    gX_F32 aspect = (gX_F32)maindata.renderWidth
        / (gX_F32)maindata.renderHeight;
    gX_Matrix projection = gX_Matrix_Perspective(
        camera.render3D.fovy * gX_DEG2RAD, aspect,
        camera.frustum.near, camera.frustum.far);
    if (!gfx || legacy) return projection;
    gX_Matrix jitter = gX_Matrix_Translate(
        gfx->taa.jitter.x, gfx->taa.jitter.y, 0.0f);
    return gX_Matrix_Multiply(projection, jitter);
}

#ifndef GX_LEAN_RELEASE
//ai: GX-I212 P1 — diagnostic-only one-frame sky/raw reject on face 0.
static gX_I1 gfx_cubemap_face_reject_frame(const gX_I8 *name, gX_I32 faceIndex)
{
    if (faceIndex != 0) return 0;
    const gX_I8 *hook = getenv(name);
    if (!hook || !hook[0]) return 0;
    char *end = NULL;
    unsigned long long frame = strtoull((const char *)hook, &end, 10);
    if (end == (const char *)hook) return 0;
    return frame == (unsigned long long)maindata.frameCount ? 1 : 0;
}
#endif

//opencode: cubemap face draw callback — renders GFX models + skybox for one face
//ai: GX-I212 P1 — non-Lean callback reports acceptance via cubemap face state.
static gX_I0 gfx_cubemap_draw_face(gX_Camera3D *faceCam, gX_I32 faceIndex)
{
    gX_RendererGFX *cgfx = g_cubemap_gfx;
    if (!cgfx) return;
    gX_I1 accepted = 1;
#ifndef GX_LEAN_RELEASE
    g_cubemap_face_calls++;
    gX_I1 faceLocal = 0;
    gX_U32 rejectsBefore = gX_RHI_Validate_DrawRejects();
    gX_U32 rawRejectsBefore = gX_RHI_RawDrawRejects();
#endif
    gX_F32 captureSize = (gX_F32)(g_cubemap_render_size > 0
        ? g_cubemap_render_size : cgfx->reflection.cubeSize);
#if defined(GX_PROBE_COVERAGE_EXPERIMENT)
    gX_I1 drawSky = cgfx->state.ENABLE_PROCEDURAL_SKY;
    if (gfx_probe_proxy_split_enabled() && !cgfx->state.ENABLE_SSR) drawSky = 0;
    gX_I32 coverage = gfx_probe_coverage_mode();
    if (coverage)
    {
        gX_RHI_ClearColor(0.0f, 0.0f, 0.0f, 0.0f);
        gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT);
        gfx_probe_coverage_uniform(cgfx->proceduralSky.shader, coverage);
        gX_Drawing_BeginBlendCustomSeparate(gX_BLEND_ONE, gX_BLEND_ZERO,
            gX_BLEND_ONE, gX_BLEND_ZERO);
    }
#endif

    //opencode: v0.1.16 — procedural sky into the face (before the models).
    //   The old clear color was the only "sky" — flat (200,200,255) gray-blue,
    //   which washed the water + model reflections. The sky quad needs the 2D
    //   ortho state (BeginTexture's) and depth test/write off so it only fills
    //   the background; the models come after with Begin3D re-enabling depth.
#if defined(GX_PROBE_COVERAGE_EXPERIMENT)
    if (drawSky && cgfx->proceduralSky.shader.id > 0)
#else
    if (cgfx->state.ENABLE_PROCEDURAL_SKY && cgfx->proceduralSky.shader.id > 0)
#endif
    {
        gX_RHI_Disable(gX_RHI_DEPTH_TEST);
        gX_RHI_Depth_Write(0);
        gX_RHI_Matrix_Mode(GX_RHI_MATRIX_PROJECTION);
        gX_RHI_Matrix_LoadIdentity();
        gX_RHI_Matrix_Ortho(0, captureSize, captureSize, 0, 0.0, 1.0);
        gX_RHI_Matrix_Mode(GX_RHI_MATRIX_MODELVIEW);
        gX_RHI_Matrix_LoadIdentity();
#ifndef GX_LEAN_RELEASE
        if (gfx_cubemap_face_reject_frame(
                (const gX_I8 *)"GX_T_CUBEMAP_FACE_SKY_REJECT", faceIndex))
            gX_Drawing_RejectNextScreenQuad();
#endif
        gX_I1 skyAccepted = gfx_sky_upload_and_draw(cgfx, captureSize,
                                captureSize, 0,
                                (gX_F32v3){0.0f, 0.0f, 0.0f},
                                gX_CUBEMAP_TARGETS[faceIndex],
                                gX_CUBEMAP_UPS[faceIndex], 90.0f, 0);
        if (!skyAccepted) accepted = 0;
        gX_RHI_Enable(gX_RHI_DEPTH_TEST);
        gX_RHI_Depth_Write(1);
    }
    //opencode: the IBL sky capture stops after the procedural sky; models are
    //   not environment light and would darken/tint the irradiance map.
    if (g_cubemap_sky_only)
    {
        gX_Batch_Flush();
#ifndef GX_LEAN_RELEASE
        if (gX_RHI_Validate_DrawRejects() != rejectsBefore
            || gX_RHI_RawDrawRejects() != rawRejectsBefore) accepted = 0;
#endif
        gX_Cubemap_FaceAccept(accepted);
        return;
    }

#if defined(GX_PROBE_COVERAGE_EXPERIMENT)
    if (coverage)
    {
        gX_Batch_Flush();
        gfx_probe_coverage_uniform(cgfx->proceduralSky.shader, 0);
        if (coverage == 1) gX_Drawing_BeginBlend(0);
        gfx_probe_coverage_uniform(cgfx->shader.shader, coverage);
    }
#endif
    gX_Drawing_Begin3D(*faceCam);
    //opencode: cubemap faces use both matrix stacks because the raylib model
    //   path and the RHI shader path must see the same face camera.
    {
        gX_Matrix faceView = gX_Matrix_LookAt(faceCam->position, faceCam->target, faceCam->up);
        gX_Matrix faceProjection = gX_Matrix_Perspective(faceCam->fovy * gX_DEG2RAD,
            1.0f, 0.01f, 1000.0f);
        gX_RHI_Matrix_SetModelview(faceView);
        gX_RHI_Matrix_SetProjection(faceProjection);
        gX_GL_Matrix_SetModelView(faceView);
        gX_GL_Matrix_SetProjection(faceProjection);
        gX_RHI_Shader_Use(cgfx->shader.shader.id);
        if (cgfx->shader.locations.matViewLoc >= 0)
            gX_RHI_UniformMatrix(cgfx->shader.locations.matViewLoc, 1, 1, &faceView.m0);
        if (cgfx->shader.locations.matProjectionLoc >= 0)
            gX_RHI_UniformMatrix(cgfx->shader.locations.matProjectionLoc, 1, 1, &faceProjection.m0);
        if (cgfx->shader.locations.viewPosLoc >= 0)
            gX_Shader_SetValue_V3(cgfx->shader.shader,
                cgfx->shader.locations.viewPosLoc, faceCam->position);
    }

    //ai: cubemap faces are probe views, not the shaken main view; swap only
    //    the render-only camera and restore it before the opaque pass.
    gX_Camera3D mainRenderCam = camera.render3D;
    gX_Matrix mainRenderView = camera.renderView;
    gX_I1 frustumCulling = cgfx->state.ENABLE_FRUSTUM_CULLING;
    camera.render3D = *faceCam;
    camera.renderView = gX_Matrix_LookAt(faceCam->position, faceCam->target,
        faceCam->up);
    cgfx->state.ENABLE_FRUSTUM_CULLING = false;
    gX_RendererGFX_Shader_SetCaptureScreenSpace(cgfx,
        gfx_capture_screen_space_legacy());
#ifndef GX_LEAN_RELEASE
    if (gfx_cubemap_face_reject_frame(
            (const gX_I8 *)"GX_T_CUBEMAP_FACE_RAW_REJECT", faceIndex))
        gX_RHI_RejectNextRawDraw();
#endif
    GX_HEAP_FOREACH(cgfx->models, gX_RendererGFX_Model, m) {
        if (!m->loaded) continue;
        if (m->params.enableReflections
            || gfx_model_planar_source(cgfx, m)) continue;
#ifndef GX_LEAN_RELEASE
        faceLocal = 1;
#else
        g_cubemap_hasLocal = 1;
#endif
        gX_I1 modelAccepted = gX_RendererGFX_Model_Draw(m, cgfx, false);
        if (!modelAccepted) accepted = 0;
    }
    cgfx->state.ENABLE_FRUSTUM_CULLING = frustumCulling;
    camera.render3D = mainRenderCam;
    camera.renderView = mainRenderView;
    gX_RendererGFX_Shader_SetCaptureScreenSpace(cgfx, 1);
    gX_Batch_Flush();
#ifndef GX_LEAN_RELEASE
    gX_RHI_ClearNextRawDrawReject();
    if (gX_RHI_Validate_DrawRejects() != rejectsBefore
        || gX_RHI_RawDrawRejects() != rawRejectsBefore) accepted = 0;
    if (accepted && faceLocal) g_cubemap_hasLocal = 1;
#endif

#if defined(GX_PROBE_COVERAGE_EXPERIMENT)
    if (coverage)
    {
        gfx_probe_coverage_dump(faceCam, faceIndex, coverage);
        gfx_probe_coverage_uniform(cgfx->shader.shader, 0);
        gX_Drawing_BeginBlend(0);
    }
#endif
    gX_Drawing_End3D();
    //opencode: leave raylib's matrix state aligned with the main camera; the
    //   following opaque pass still uses raylib_Mesh_Draw for model uploads.
    {
        gX_Matrix mainView = camera.renderView;
        gX_F32 aspect = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
        gX_Matrix mainProjection = gX_Matrix_Perspective(
            camera.render3D.fovy * gX_DEG2RAD, aspect,
            camera.frustum.near, camera.frustum.far);
        gX_GL_Matrix_SetModelView(mainView);
        gX_GL_Matrix_SetProjection(mainProjection);
    }
    gX_Cubemap_FaceAccept(accepted);
}

//opencode: render a one-time, sky-only cubemap for PBR image-based lighting.
//   The static image skybox is commonly much darker than the visible
//   procedural sky; using it made metals black and dielectrics read like
//   porcelain. This capture contains the procedural sky only (no models).
gX_I0 gX_RendererGFX_IBL_Invalidate(gX_RendererGFX *gfx)
{
    if (!gfx) return;
    gfx->ibl.ready = 0;
    gfx->ibl.skyCubeReady = 0;
    gfx->ibl.failed = 0;
    gfx->ibl.sourceHash = 0;
    gfx->ibl.refreshPending = 0;
    gfx->ibl.refreshRequested = 0;
    gfx->ibl.refreshSettleFrames = 0;
    gfx->ibl.refreshFrame = 0;
    gfx->ibl.refreshChangeFrame = 0;
    gfx->reflection.cubeUpdatedThisFrame = 0;
}

gX_I0 gX_RendererGFX_IBL_PrepareSkyCube(gX_RendererGFX *gfx)
{
    if (!gfx || !gfx->state.ENABLE_ENV_AMBIENT) return;
    if (!gfx->state.ENABLE_PROCEDURAL_SKY) return;
    if (gfx->ibl.skyCubeReady && gfx->ibl.skyCube.id > 0) return;
    if (gfx->proceduralSky.shader.id == 0) return;
    const gX_U32 size = 64;
    if (gfx->ibl.skyCube.id == 0) {
        gX_U32 id = gX_RHI_Tex_CreateCubemap(size, gX_RHI_RGB16F,
            gX_RHI_RGB, gX_RHI_FLOAT, (const gX_I8 *)"ibl_sky_cube");
        if (id == 0) return;
        gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_CUBE_MAP,
            gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR);
        gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_CUBE_MAP,
            gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_LINEAR);
        gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_CUBE_MAP,
            gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
        gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_CUBE_MAP,
            gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
        gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_CUBE_MAP,
            gX_RHI_TEXTURE_WRAP_R, gX_RHI_CLAMP_TO_EDGE);
        gfx->ibl.skyCube = (gX_Texture){
            .id = id, .width = (gX_I32)size, .height = (gX_I32)size,
            .mipmaps = 1, .format = gX_RHI_RGB16F};
    }
    gX_U32 fbo = 0, depthRbo = 0;
    gX_RHI_FBO_Gen(1, &fbo);
    depthRbo = gX_RHI_RBO_Create(size, size, gX_RHI_DEPTH_COMPONENT24);
    if (fbo == 0 || depthRbo == 0) {
        if (fbo) gX_RHI_FBO_Delete(fbo);
        if (depthRbo) gX_RHI_RBO_Delete(depthRbo);
        return;
    }
    gX_RHI_BindFBO(fbo);
    gX_RHI_FBO_AttachDepthRBO(depthRbo);
    gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
    gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
    if (!gX_RHI_FBO_IsComplete()) {
        gX_TraceLog_GFX(gX_LOG_ERROR, "IBL sky cube FBO incomplete");
        gX_RHI_FBO_Delete(fbo);
        gX_RHI_RBO_Delete(depthRbo);
        gX_RHI_UnbindFBO();
        return;
    }
    g_cubemap_gfx = gfx;
    g_cubemap_hasLocal = 0;
    g_cubemap_sky_only = 1;
    g_cubemap_render_size = size;
    gX_I1 skyOk = gX_Cubemap_RenderEx(gfx->ibl.skyCube, size,
        (gX_F32v3){0.0f, 0.0f, 0.0f},
        (gX_F32v3){0.0f, 0.0f, 0.0f},
        gfx_cubemap_draw_face, fbo, depthRbo);
    g_cubemap_sky_only = 0;
    g_cubemap_render_size = 0;
    gX_RHI_FBO_Delete(fbo);
    gX_RHI_RBO_Delete(depthRbo);
    //ai: GX-I173 — never publish a partially written sky cube as ready.
    gfx->ibl.skyCubeReady = skyOk;
    if (skyOk)
        gX_TraceLog_GFX(gX_LOG_NOTICE, "IBL sky cube captured (%ux%u)", size, size);
    else
        gX_TraceLog_GFX(gX_LOG_WARNING, "IBL sky cube capture failed (%ux%u)", size, size);
}

//ai: E5 layered point shadows — selected by the preset/editor field, the
//   audit env overrides it, and only static casters take the instanced path.
static gX_I1 gX_RendererGFX_PointShadow_AllStatic(gX_RendererGFX *gfx) {
    GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, model) {
        if (!model->loaded) continue;
        for (gX_I32 mi = 0; mi < model->model.meshCount; mi++)
            if (model->model.meshes[mi].boneIndices != NULL
                || model->model.meshes[mi].boneWeights != NULL)
                return 0;
    }
    return 1;
}

static gX_I1 gX_RendererGFX_PointShadow_LayeredWanted(gX_RendererGFX *gfx) {
    static gX_I32 hook = -2;
    if (hook == -2) {
        const gX_I8 *value = getenv("GX_LAYERED_SHADOWS");
        hook = value ? (value[0] == '1' ? 1 : 0) : -1;
    }
    gX_I1 wanted = hook >= 0 ? (hook == 1)
        : (gfx->state.ENABLE_LAYERED_SHADOWS != 0);
    return wanted && gX_GL.hasLayeredShadows && gX_GL.hasInstancing;
}

//ai: L05 test hook — skip the producer from the named frame onward so a warm
//    retained map can be tested for stale admission. Optional start:end
//    window lets a gate prove recovery after a skipped span.
static gX_I1 gfx_shadow_skip_from(const char *name)
{
    const gX_I8 *value = getenv(name);
    if (!value || !value[0] || value[0] == '0') return 0;
    gX_U64 frame = maindata.frameCount;
#ifndef GX_LEAN_RELEASE
    const gX_I8 *colon = strchr((const char *)value, ':');
    if (colon) {
        gX_U64 start = (gX_U64)strtoull((const char *)value, NULL, 10);
        gX_U64 finish = (gX_U64)strtoull((const char *)colon + 1, NULL, 10);
        return frame >= start && frame < finish;
    }
#endif
    return frame >= (gX_U64)strtoull((const char *)value, NULL, 10);
}

//ai: P1-4 test hook — index of the cascade/face/slot the producer must treat
//    as rejected. Unset or negative means no injected failure.
static gX_I32 gfx_shadow_fail_index(const char *name)
{
    const gX_I8 *value = getenv(name);
    if (!value || !value[0]) return -1;
    return (gX_I32)strtol((const char *)value, NULL, 10);
}

#ifndef GX_LEAN_RELEASE
//ai: GX-I215 F05 — optional index[:start[:end]] window for failure hooks.
static gX_I1 gfx_shadow_hook_match(const char *name, gX_I32 index)
{
    const gX_I8 *value = getenv(name);
    if (!value || !value[0]) return 0;
    const char *text = (const char *)value;
    char *end = NULL;
    gX_I32 target = (gX_I32)strtol(text, &end, 10);
    if (end == text || target != index) return 0;
    if (*end != ':') return 1;
    gX_U64 start = (gX_U64)strtoull(end + 1, &end, 10);
    if (*end != ':') return maindata.frameCount >= start;
    gX_U64 finish = (gX_U64)strtoull(end + 1, NULL, 10);
    return maindata.frameCount >= start && maindata.frameCount < finish;
}
#define GFX_SHADOW_BAD_ATTACH(name, index) gfx_shadow_hook_match(name, index)
#define GFX_SHADOW_REJECT_RAW(name, index) gfx_shadow_hook_match(name, index)
#else
#define GFX_SHADOW_BAD_ATTACH(name, index) ((gX_I1)0)
#define GFX_SHADOW_REJECT_RAW(name, index) ((gX_I1)0)
#endif

static gX_U32 gfx_shadow_raw_rejects(void)
{
#ifndef GX_LEAN_RELEASE
    return gX_RHI_RawDrawRejects();
#else
    return 0;
#endif
}

static gX_I0 gfx_shadow_reject_next_raw(void)
{
#ifndef GX_LEAN_RELEASE
    gX_RHI_RejectNextRawDraw();
#endif
}

//ai: GX-I215 F05 — one shadow transaction watches both validation and raw
//    mesh submission rejections; either channel invalidates publication.
static gX_I1 gfx_shadow_submissions_changed(gX_U32 validateRejects,
    gX_U32 rawRejects)
{
    if (gX_RHI_Validate_DrawRejects() != validateRejects) return 1;
#ifndef GX_LEAN_RELEASE
    if (gX_RHI_RawDrawRejects() != rawRejects) return 1;
#else
    (void)rawRejects;
#endif
    return 0;
}

//ai: GX-I215 F05 — checked depth attachments; a forced-bad hook uses an
//    invalid layer/texture so GL reports an error while the old complete
//    attachment stays bound, proving publication does not consume stale layers.
static gX_I1 gfx_shadow_attach_layer(gX_U32 tex, gX_I32 layer, gX_I1 bad)
{
    if (bad)
        return gX_RHI_FBO_AttachLayerChecked(tex, gX_RHI_DEPTH_ATTACHMENT, 0,
            0x3fffffff);
    return gX_RHI_FBO_AttachLayerChecked(tex, gX_RHI_DEPTH_ATTACHMENT, 0,
        layer);
}

static gX_I1 gfx_shadow_attach_layered(gX_U32 tex, gX_I1 bad)
{
    if (bad)
        return gX_RHI_FBO_AttachLayeredDepthChecked(0x7fffffffu);
    return gX_RHI_FBO_AttachLayeredDepthChecked(tex);
}

static gX_I1 gfx_shadow_fbo_complete(gX_U32 fbo)
{
    if (fbo == 0) return 0;
    gX_I32 previous = 0;
    gX_RHI_GetIntegerv(gX_RHI_DRAW_FRAMEBUFFER_BINDING, &previous);
    gX_RHI_BindFBO(fbo);
    gX_I1 complete = gX_RHI_FBO_IsComplete();
    gX_RHI_BindFBO((gX_U32)previous);
    return complete;
}

//opencode: point light shadow cubemap depth pass (6 faces, raw OpenGL)
//[ai: idea=GX-I366] route cutout, skinned and mixed-BLEND models through the
//   per-mesh raw loop; generic casters reset cutout and skinning state first.
static gX_I0 gX_RendererGFX_PointShadow_Draw(gX_RendererGFX *gfx,
    gX_RendererGFX_Light *light, gX_I1 layeredClearOk)
{
    if (gfx_shadow_skip_from("GX_T_SHADOW_SKIP_POINT")) return;
    if (!light->castShadows || light->shadowFboID == 0) return;
    //ai: L03 — the shared array has 64 six-layer ranges. A slot beyond it is
    //    not a consumer and must not overwrite the last admitted light.
    gX_U32 lightIdx = (gX_U32)(light - (gX_RendererGFX_Light*)gfx->lights.data);
    if (!gX_RendererGFX_PointShadow_SlotAdmit(lightIdx)) {
        static gX_I32 loggedSlot = -1;
        if (loggedSlot != (gX_I32)lightIdx) {
            loggedSlot = (gX_I32)lightIdx;
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "POINT_SHADOW: skip authored slot %u (limit %u)",
                lightIdx, (gX_U32)gX_GFX_MAX_POINT_SHADOW_LIGHTS);
        }
        return;
    }
    if (lightIdx >= gfx->common.pointShadowMaxLights) return;
    gX_TraceLog(gX_LOG_TRACE2, "SHADOW: point pass at (%.1f,%.1f,%.1f) size=%u",
        (gX_F64)light->pos.x, (gX_F64)light->pos.y, (gX_F64)light->pos.z,
        light->shadowSize);
    if (!gfx->pointDepth.shader.loaded || gfx->pointDepth.shader.shader.id == 0) return;

    //ai: P1-4 — this slot is published only after all six faces (or the one
    //    layered submission) are accepted. Clear a same-frame stamp first so
    //    a failed rewrite cannot leave an earlier admission standing.
    const gX_I32 failSlot = gfx_shadow_fail_index("GX_T_SHADOW_FAIL_POINT_SLOT");
    const gX_I32 failFace = gfx_shadow_fail_index("GX_T_SHADOW_FAIL_POINT_FACE");
    const gX_I1 forcedFail = failFace >= 0
        && (failSlot < 0 || failSlot == (gX_I32)lightIdx);
    gfx->shadowState.pointFrame[lightIdx] = 0;

    gX_U32 prevFbo = gX_RHI_GetDrawFBOResolved();
    gX_RHI_UnbindFBO();

    // Save OpenGL state that we will modify
    gX_GL_State_Push();

    gX_RHI_BindFBO(light->shadowFboID);
    gX_RHI_Viewport(0, 0, light->shadowSize, light->shadowSize);

    gX_RHI_Enable(gX_RHI_DEPTH_TEST);
    gX_RHI_Depth_Func(gX_RHI_LESS);
    gX_RHI_Disable(gX_RHI_CULL_FACE); // render both sides for the shadow cube

    //opencode: the light's layer base in the shared 2D array — layer = lightIdx*6+face

    //ai: E5 lab path — one instanced pass writes all six layers through
    //   gl_Layer. Static casters only; a skinned model falls back to the
    //   legacy six-pass path for that light.
    gX_I1 layeredWanted = gX_RendererGFX_PointShadow_LayeredWanted(gfx);
    gX_I1 layered = layeredWanted
        && gX_RendererGFX_PointShadow_AllStatic(gfx);
    if (layeredWanted && !layered)
    {
        static gX_I1 fallbackLogged = 0;
        if (!fallbackLogged)
        {
            fallbackLogged = 1;
            gX_TraceLog(gX_LOG_NOTICE,
                "LAYERED_SHADOWS: fallback=skinned");
        }
    }

    if (layered) {
        static gX_I1 layeredLogged = 0;
        if (!layeredLogged) {
            gX_TraceLog(gX_LOG_NOTICE,
                "LAYERED_SHADOWS: active — six point-shadow faces in one instanced pass");
            layeredLogged = 1;
        }
        gX_I1 accepted = !forcedFail && layeredClearOk;
        gX_U32 rejects = gX_RHI_Validate_DrawRejects();
        gX_U32 rawRejects = gfx_shadow_raw_rejects();
        gX_I1 badAttach = GFX_SHADOW_BAD_ATTACH(
            "GX_T_SHADOW_BAD_LAYERED_ATTACH", (gX_I32)lightIdx);
        if (!gfx_shadow_attach_layered(light->shadowDepth.id, badAttach))
            accepted = 0;
        if (accepted && !gfx_shadow_fbo_complete(light->shadowFboID))
            accepted = 0;
        if (accepted && GFX_SHADOW_REJECT_RAW("GX_T_SHADOW_REJECT_LAYERED_RAW",
                (gX_I32)lightIdx))
            gfx_shadow_reject_next_raw();
        if (accepted) {
            gX_RHI_Shader_Use(gfx->pointDepth.shader.shader.id);
            if (gfx->pointDepth.lightPosLoc >= 0)
                gX_Shader_SetValue_V3(gfx->pointDepth.shader.shader,
                    gfx->pointDepth.lightPosLoc, light->pos);
            if (gfx->pointDepth.farPlaneLoc >= 0)
                gX_Shader_SetValue_Float(gfx->pointDepth.shader.shader,
                    gfx->pointDepth.farPlaneLoc, light->shadowFar);
            if (gfx->pointDepth.useSkinningLoc >= 0)
                gX_Shader_SetValue_Int(gfx->pointDepth.shader.shader,
                    gfx->pointDepth.useSkinningLoc, 0);
            if (gfx->pointDepth.layeredLoc >= 0)
                gX_Shader_SetValue_Int(gfx->pointDepth.shader.shader,
                    gfx->pointDepth.layeredLoc, 1);
            if (gfx->pointDepth.layerBaseLoc >= 0)
                gX_Shader_SetValue_Int(gfx->pointDepth.shader.shader,
                    gfx->pointDepth.layerBaseLoc, (gX_I32)(lightIdx * 6u));
            if (gfx->pointDepth.layeredMatsLoc >= 0)
                gX_RHI_UniformMatrix(gfx->pointDepth.layeredMatsLoc, 6, 1,
                    &light->shadowViews[0].m0);
            GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, mp) {
                if (!mp->loaded) continue;
                //ai: L04 — layered point shadows use the same post-capture glass
                //    exclusion as the six-pass route; cutout stays per-mesh.
                if (!gfx_shadow_caster(mp->params.enableRefraction,
                        mp->params.enableBlending, mp->params.blendOpacity,
                        gfx->state.shaderQuality)) continue;
                gX_Matrix tmat = gX_Matrix_Translate(mp->params.pos.x,
                    mp->params.pos.y, mp->params.pos.z);
                gX_Matrix rmat = gX_Matrix_RotateXYZ((gX_F32v3){
                    mp->params.rotation.x * gX_DEG2RAD,
                    mp->params.rotation.y * gX_DEG2RAD,
                    mp->params.rotation.z * gX_DEG2RAD
                });
                gX_Matrix smat = gX_Matrix_Scale(mp->params.scale.x,
                    mp->params.scale.y, mp->params.scale.z);
                gX_Matrix trsPoint = gX_Matrix_Multiply(smat, rmat);
                trsPoint = gX_Matrix_Multiply(trsPoint, tmat);
                if (mp->aabbValid) {
                    gX_Matrix invTrs = gX_Matrix_Invert(trsPoint);
                    gX_F32v3 lightLocal = gX_F32v3_Transform(light->pos, invTrs);
                    if (lightLocal.x >= mp->aabbMin[0] && lightLocal.x <= mp->aabbMax[0]
                        && lightLocal.y >= mp->aabbMin[1] && lightLocal.y <= mp->aabbMax[1]
                        && lightLocal.z >= mp->aabbMin[2] && lightLocal.z <= mp->aabbMax[2])
                        continue;
                }
                if (gfx->pointDepth.matModelLoc >= 0)
                    gX_Shader_SetValue_Matrix(gfx->pointDepth.shader.shader,
                        gfx->pointDepth.matModelLoc, trsPoint);
                if (!gX_RendererGFX_Model_PointShadow_DrawInstancedMeshes(mp, gfx))
                    accepted = 0;
            }
            if (gfx->pointDepth.layeredLoc >= 0)
                gX_Shader_SetValue_Int(gfx->pointDepth.shader.shader,
                    gfx->pointDepth.layeredLoc, 0);
        }
#ifndef GX_LEAN_RELEASE
        gX_RHI_ClearNextRawDrawReject();
#endif
        if (accepted && gfx_shadow_submissions_changed(rejects, rawRejects))
            accepted = 0;
        gX_RHI_UnbindFBO();
        gX_RHI_BindFBO(prevFbo);
        gX_GL_State_Pop();
        if (accepted) {
            gfx->shadowState.pointFrame[lightIdx] = maindata.frameCount;
        } else {
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "POINT_SHADOW_BUILD: frame=%llu slot=%u layered=1 accepted=0",
                (unsigned long long)maindata.frameCount, lightIdx);
        }
        return;
    }

    gX_I1 accepted = !forcedFail;
    gX_I32 failedFace = -1;
    for (int face = 0; face < 6; face++)
    {
        if (forcedFail && face == failFace) {
            accepted = 0;
            failedFace = face;
            break;
        }
        //opencode: attach the (lightIdx*6+face) array layer as the depth target
        gX_I32 faceIndex = (gX_I32)(lightIdx * 6u) + face;
        gX_I1 badAttach = GFX_SHADOW_BAD_ATTACH(
            "GX_T_SHADOW_BAD_POINT_ATTACH", faceIndex);
        if (!gfx_shadow_attach_layer(light->shadowDepth.id,
                lightIdx * 6u + (gX_U32)face, badAttach)) {
            accepted = 0;
            failedFace = face;
            break;
        }
        if (!gfx_shadow_fbo_complete(light->shadowFboID)) {
            accepted = 0;
            failedFace = face;
            break;
        }

        gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT);
        if (gX_RHI_GetError() != gX_RHI_NO_ERROR) {
            accepted = 0;
            failedFace = face;
            break;
        }
        gX_U32 rejects = gX_RHI_Validate_DrawRejects();
        gX_U32 rawRejects = gfx_shadow_raw_rejects();
        if (GFX_SHADOW_REJECT_RAW("GX_T_SHADOW_REJECT_POINT_RAW",
                faceIndex))
            gfx_shadow_reject_next_raw();
        gX_I1 faceAccepted = 1;

        //opencode: activate the point depth shader BEFORE uniform uploads —
        //   glUniform* targets the CURRENT program; with none active the
        //   uploads fail with GL_INVALID_OPERATION (shadows stayed empty)
        gX_RHI_Shader_Use(gfx->pointDepth.shader.shader.id);
        if (gfx->pointDepth.lightSpaceLoc >= 0)
            gX_Shader_SetValue_Matrix(gfx->pointDepth.shader.shader, gfx->pointDepth.lightSpaceLoc, light->shadowViews[face]);
        if (gfx->pointDepth.lightPosLoc >= 0)
            gX_Shader_SetValue_V3(gfx->pointDepth.shader.shader, gfx->pointDepth.lightPosLoc, light->pos);
        if (gfx->pointDepth.farPlaneLoc >= 0)
            gX_Shader_SetValue_Float(gfx->pointDepth.shader.shader, gfx->pointDepth.farPlaneLoc, light->shadowFar);

        GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, mp) {
            if (!mp->loaded) continue;
            if (!gfx_shadow_caster(mp->params.enableRefraction,
                    mp->params.enableBlending, mp->params.blendOpacity,
                    gfx->state.shaderQuality)) continue;
            gX_Model md2 = mp->model;
            gX_Model_AttachShader(&md2, gfx->pointDepth.shader.shader);
            //opencode: include rotation in SRT matrix including rotation
            gX_Matrix tmat = gX_Matrix_Translate(mp->params.pos.x, mp->params.pos.y, mp->params.pos.z);
            gX_Matrix rmat = gX_Matrix_RotateXYZ((gX_F32v3){
                mp->params.rotation.x * gX_DEG2RAD,
                mp->params.rotation.y * gX_DEG2RAD,
                mp->params.rotation.z * gX_DEG2RAD
            });
            gX_Matrix smat = gX_Matrix_Scale(mp->params.scale.x, mp->params.scale.y, mp->params.scale.z);
            gX_Matrix trsPoint = gX_Matrix_Multiply(smat, rmat);  // S·R
            trsPoint = gX_Matrix_Multiply(trsPoint, tmat);         // (S·R)·T
            //opencode: skip casters whose bounds contain the light — an
            //   enclosing caster (the lamp bulb around a point light is the
            //   common case) blocks every direction and blackens the whole
            //   scene. Test in the model's local space via the inverse TRS.
            if (mp->aabbValid) {
                gX_Matrix invTrs = gX_Matrix_Invert(trsPoint);
                gX_F32v3 lightLocal = gX_F32v3_Transform(light->pos, invTrs);
                if (lightLocal.x >= mp->aabbMin[0] && lightLocal.x <= mp->aabbMax[0]
                    && lightLocal.y >= mp->aabbMin[1] && lightLocal.y <= mp->aabbMax[1]
                    && lightLocal.z >= mp->aabbMin[2] && lightLocal.z <= mp->aabbMax[2]) {
                    continue;
                }
            }
            //opencode: upload matModel to point depth shader — same fix as sun shadow
            //   (matModel was left as zero matrix, causing empty cubemap depth → no point shadows)
            if (gfx->pointDepth.matModelLoc >= 0)
                gX_Shader_SetValue_Matrix(gfx->pointDepth.shader.shader, gfx->pointDepth.matModelLoc, trsPoint);
            gX_Matrix saveT = md2.transform;
            md2.transform = trsPoint;
            if (gX_RendererGFX_Model_PointShadow_NeedsPerMesh(mp))
            {
                if (!gX_RendererGFX_Model_PointShadow_DrawMeshes(mp, gfx))
                    faceAccepted = 0;
            }
            else
            {
                gX_RendererGFX_Model_PointShadow_DisableCutout(gfx);
                if (gfx->pointDepth.useSkinningLoc >= 0)
                    gX_RHI_UniformInt(gfx->pointDepth.useSkinningLoc, 0);
                gX_Model_Parameters params = { 0 };
                params.scale = 1.0f;
                params.color = gX_WHITE;
                gX_Model_Draw_Parameters(md2, params);
            }
            md2.transform = saveT;
        }
        gX_Batch_Flush();
#ifndef GX_LEAN_RELEASE
        gX_RHI_ClearNextRawDrawReject();
#endif
        if (!faceAccepted
            || gfx_shadow_submissions_changed(rejects, rawRejects)) {
            accepted = 0;
            failedFace = face;
            break;
        }
    }

    //opencode: restore the main shader into the shared materials — the attach
    //   above wrote the pointDepth shader into the models' shared material
    //   structs (gX_Model is a shallow copy), which corrupted downstream draws
    //   (the floor rendered through the depth shader = dark)
    {
        GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, rmp) {
            if (!rmp->loaded || rmp->model.materialCount <= 0) continue;
            gX_Model_AttachShader(&rmp->model, gfx->shader.shader);
        }
    }

    // Restore state
    gX_RHI_UnbindFBO();
    gX_RHI_BindFBO(prevFbo);
    gX_GL_State_Pop();
    if (accepted) {
        gfx->shadowState.pointFrame[lightIdx] = maindata.frameCount;
    } else {
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "POINT_SHADOW_BUILD: frame=%llu slot=%u layered=0 accepted=0 face=%d",
            (unsigned long long)maindata.frameCount, lightIdx, failedFace);
    }
}

//opencode: v0.3-M4 — SSGI gather pass (experimental, GX_SSGI=1)
//ai: SSGI shares the authored normal-separation bias, with no preset/value changes.
gX_I0 gX_RendererGFX_SSGI_Draw(gX_RendererGFX *gfx)
{
    if (!gfx->ssao.useSSGI) return;
    if (!gfx->ssao.ssgiShader.loaded || !gfx->ssao.ssgiMap.wrapper.loadingState.loaded) return;
    if (!gfx->bloom.hdrScene.wrapper.loadingState.loaded) return;

    GX_PROFILE_ZONE_BEGIN("gfx:ssgi");

    gfx->ssao.ssgiFinalFrame = 0;
    gX_Texture ssgiFallback = (gX_Texture){0};
    gX_I1 ssgiGatherAccepted = 0;
    gX_I1 ssgiBlurAccepted = 0;
    gX_I1 ssgiAccumAccepted = 0;
    gX_I1 ssgiForceReject = 0;
#ifndef GX_LEAN_RELEASE
    {
        const gX_I8 *rejectHook = getenv("GX_T_SSGI_DRAW_REJECT");
        if (rejectHook && rejectHook[0]
            && maindata.frameCount == (gX_U64)strtoull(
                (const char *)rejectHook, NULL, 10))
            ssgiForceReject = 1;
    }
#endif

    const gX_I8 *aoLegacyHook = getenv("GX_T_AO_LEGACY_JITTER");
    gX_I1 aoLegacy = aoLegacyHook && aoLegacyHook[0] == '1';
    gX_Matrix proj = gfx_projection_jittered(gfx, aoLegacy);
    gX_Matrix invProj = gX_Matrix_Invert(proj);
    if (getenv("GX_T_JITTER_BOUNDARY_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "JITTER_BOUNDARY: path=ssgi jitter=(%.6f,%.6f) legacy=%d applied=%d",
            gfx->taa.jitter.x, gfx->taa.jitter.y, aoLegacy ? 1 : 0,
            aoLegacy ? 0 : 1);
    gX_I32 gw = gfx->ssao.ssgiMap.wrapper.width;
    gX_I32 gh = gfx->ssao.ssgiMap.wrapper.height;

    if (gfx->ssao.ssgiSceneColorLoc < 0)
        gfx->ssao.ssgiSceneColorLoc = gX_Shader_GetLocation(gfx->ssao.ssgiShader.shader, "sceneColor");

    gX_Drawing_BeginTexture(gfx->ssao.ssgiMap.wrapper.rt);
        gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
        gX_Shader giS = gfx->ssao.ssgiShader.shader;
        gX_Drawing_BeginShader(giS);
        gX_Shader_SetValue_TextureSlot(giS, gfx->ssao.ssgiSceneColorLoc,
            gfx->bloom.hdrScene.wrapper.rt.texture, gX_GFX_TEXUNIT_SCENE);
        gX_Shader_SetValue_TextureSlot(giS, gfx->ssao.ssgiDepthLoc,
            gfx->bloom.hdrScene.wrapper.rt.depth, gX_GFX_TEXUNIT_DEPTH);
        gX_Shader_SetValue_Matrix(giS, gfx->ssao.ssgiInvProjLoc, invProj);
        gX_Shader_SetValue_Matrix(giS, gfx->ssao.ssgiProjLoc, proj);
        gX_Shader_SetValue_V2(giS, gfx->ssao.ssgiResLoc, (gX_F32v2){(gX_F32)gw, (gX_F32)gh});
        gX_Shader_SetValue_Float(giS, gfx->ssao.ssgiRadiusLoc, gfx->ssao.radius * 2.0f);
        if (gfx->ssao.ssgiBiasLoc >= 0)
            gX_Shader_SetValue_Float(giS, gfx->ssao.ssgiBiasLoc, gfx->ssao.bias);
        if (gfx->ssao.ssgiThicknessLoc >= 0)
            gX_Shader_SetValue_Float(giS, gfx->ssao.ssgiThicknessLoc, gfx->ssao.thickness);
        gX_Shader_SetValue_Float(giS, gfx->ssao.ssgiIntensityLoc, gfx->ssao.ssgiIntensity);
        //opencode: v0.3.4-fix - ensure the gather program is current before
        //   uniform uploads / draw (intervening batch activity can leave a
        //   different program bound; then uploads + rasterization no-op)
        gX_RHI_Shader_Use((gX_U32)giS.id);
        //opencode: Step 3 — previous frame's accumulated GI for multibounce
        //   (parity pair shared with the accum write below)
        if (gfx->ssao.ssgiPrevLoc >= 0
            && gfx->ssao.ssgiAccumA.wrapper.loadingState.loaded
            && gfx->ssao.ssgiAccumB.wrapper.loadingState.loaded) {
            gX_RendererGFX_RenderTexture *prevAcc =
                gX_RendererGFX_TemporalHistory_CurrentTarget(&gfx->ssao.ssgiTemporal,
                    &gfx->ssao.ssgiAccumA, &gfx->ssao.ssgiAccumB);
            gX_Shader_SetValue_TextureSlot(giS, gfx->ssao.ssgiPrevLoc,
                prevAcc->wrapper.rt.texture, gX_GFX_TEXUNIT_SSGI_PREV);
        }
        if (gfx->ssao.ssgiBounceLoc >= 0)
            gX_Shader_SetValue_Float(giS, gfx->ssao.ssgiBounceLoc, gfx->ssao.ssgiBounceGain);
        //opencode: oracle (Paper 1) - temporal gather rays. The v0.3-M4
        //   accum pass blends 80/20 history every frame, so static taps
        //   converge TO the gather noise instead of averaging it out (the
        //   A1/B1 checker hunt: SSGI cells halved only once rotation runs).
        //   Default ON (frameCount-seeded: bit-stable across runs, converging
        //   within a run); GX_T_ORACLESEED=0 forces static for audits.
        //   SSR/GTAO/PCF keep their own default-off hooks (no temporal
        //   consumer wired there).
        {
            const gX_I8 *seedHook = getenv("GX_T_ORACLESEED");
            gX_I1 seedOn = (seedHook && seedHook[0] == '0') ? 0 : 1;
            if (gfx->ssao.ssgiSeedLoc >= 0)
                gX_Shader_SetValue_Float(giS, gfx->ssao.ssgiSeedLoc,
                    (gX_F32)maindata.frameCount);
            if (gfx->ssao.ssgiSeedActiveLoc >= 0)
                gX_Shader_SetValue_Int(giS, gfx->ssao.ssgiSeedActiveLoc, seedOn);
        }

        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
#ifndef GX_LEAN_RELEASE
        if (ssgiForceReject) gX_Drawing_RejectNextScreenQuad();
#endif
        ssgiGatherAccepted = gX_Drawing_DrawScreenQuad(0, 0,
            (gX_F32)gw, (gX_F32)gh)
            && gX_RHI_GetError() == gX_RHI_NO_ERROR;
        gX_Drawing_EndShader();
    gX_Drawing_EndTexture();
    if (ssgiGatherAccepted)
        ssgiFallback = gfx->ssao.ssgiMap.wrapper.rt.texture;

    //opencode: Phase2a — depth-guided spatial blur into ssgiBlurMap
    if (ssgiGatherAccepted
        && gfx->ssao.ssgiBlurShader.loaded && gfx->ssao.ssgiBlurMap.wrapper.loadingState.loaded) {
        gX_Drawing_BeginTexture(gfx->ssao.ssgiBlurMap.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){0, 0, 0, 255});
            gX_Shader blS = gfx->ssao.ssgiBlurShader.shader;
            gX_Drawing_BeginShader(blS);
            gX_Shader_SetValue_TextureSlot(blS, gfx->ssao.ssgiBlurMapLoc,
                gfx->ssao.ssgiMap.wrapper.rt.texture, gX_GFX_TEXUNIT_SSGI_RAW);
            gX_Shader_SetValue_TextureSlot(blS, gfx->ssao.ssgiBlurDepthLoc,
                gfx->bloom.hdrScene.wrapper.rt.depth, gX_GFX_TEXUNIT_DEPTH);
            gX_Shader_SetValue_V2(blS, gfx->ssao.ssgiBlurResLoc,
                (gX_F32v2){(gX_F32)gfx->ssao.ssgiBlurMap.wrapper.width,
                           (gX_F32)gfx->ssao.ssgiBlurMap.wrapper.height});
            //opencode: v0.3.5-polish - linearized edge-stops need the real
            //   depth range (raw buffer values stop far surfaces too late)
            if (gfx->ssao.ssgiBlurNearLoc < 0)
                gfx->ssao.ssgiBlurNearLoc = gX_Shader_GetLocation(blS, "cameraNear");
            if (gfx->ssao.ssgiBlurFarLoc < 0)
                gfx->ssao.ssgiBlurFarLoc = gX_Shader_GetLocation(blS, "cameraFar");
            if (gfx->ssao.ssgiBlurNearLoc >= 0)
                gX_Shader_SetValue_Float(blS, gfx->ssao.ssgiBlurNearLoc,
                    camera.frustum.near);
            if (gfx->ssao.ssgiBlurFarLoc >= 0)
                gX_Shader_SetValue_Float(blS, gfx->ssao.ssgiBlurFarLoc,
                    camera.frustum.far);
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            ssgiBlurAccepted = gX_Drawing_DrawScreenQuad(0, 0,
                (gX_F32)gfx->ssao.ssgiBlurMap.wrapper.width,
                (gX_F32)gfx->ssao.ssgiBlurMap.wrapper.height)
                && gX_RHI_GetError() == gX_RHI_NO_ERROR;
            gX_Drawing_EndShader();
        gX_Drawing_EndTexture();
    }
    if (ssgiBlurAccepted)
        ssgiFallback = gfx->ssao.ssgiBlurMap.wrapper.rt.texture;

    //opencode: Phase2b — temporal accumulation (velocity reproject + clamp)
    if (ssgiFallback.id != 0
        && gfx->ssao.ssgiAccumShader.loaded
        && gfx->ssao.ssgiAccumA.wrapper.loadingState.loaded
        && gfx->ssao.ssgiAccumB.wrapper.loadingState.loaded) {
        gX_RendererGFX_TemporalHistoryTargets temporalTargets;
        if (!gX_RendererGFX_TemporalHistory_BeginPass(&gfx->ssao.ssgiTemporal,
                &gfx->ssao.ssgiAccumA, &gfx->ssao.ssgiAccumB, &temporalTargets)) {
            gfx->ssao.ssgiFinalTex = ssgiFallback;
            gfx->ssao.ssgiFinalFrame = maindata.frameCount;
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "SSGI_FINAL: frame=%llu accepted=%d stage=%s tex=%u",
                (unsigned long long)maindata.frameCount,
                (gX_I32)ssgiGatherAccepted,
                ssgiBlurAccepted ? "blur" : "raw",
                gfx->ssao.ssgiFinalTex.id);
            GX_PROFILE_ZONE_END("gfx:ssgi");
            return;
        }
        gX_RenderTexture *dst = &temporalTargets.write->wrapper.rt;
        gX_RenderTexture *hist = &temporalTargets.read->wrapper.rt;
        gX_Texture ssgiAccumSrc = ssgiBlurAccepted
            ? gfx->ssao.ssgiBlurMap.wrapper.rt.texture
            : gfx->ssao.ssgiMap.wrapper.rt.texture;
        gX_Drawing_BeginTexture(*dst);
            gX_Shader acS = gfx->ssao.ssgiAccumShader.shader;
            gX_Drawing_BeginShader(acS);
            gX_Shader_SetValue_TextureSlot(acS, gfx->ssao.ssgiAccCurLoc,
                ssgiAccumSrc, gX_GFX_TEXUNIT_SSGI_BLUR);
            gX_Shader_SetValue_TextureSlot(acS, gfx->ssao.ssgiAccHistLoc,
                hist->texture, gX_GFX_TEXUNIT_SSGI_HIST);
            if (gfx->ssao.ssgiAccHistoryValidLoc >= 0)
                gX_Shader_SetValue_Int(acS, gfx->ssao.ssgiAccHistoryValidLoc,
                    gfx->ssao.ssgiTemporal.historyValid ? 1 : 0);
            if (gX_RendererGFX_Velocity_Current(&gfx->velocity,
                    maindata.frameCount)) {
                gX_Shader_SetValue_TextureSlot(acS, gfx->ssao.ssgiAccVelLoc,
                    gfx->velocity.map.wrapper.rt.texture, gX_GFX_TEXUNIT_VELOCITY);
                gX_Shader_SetValue_Int(acS, gfx->ssao.ssgiAccHasVelLoc, 1);
            } else {
                gX_Shader_SetValue_Int(acS, gfx->ssao.ssgiAccHasVelLoc, 0);
            }
            gX_Shader_SetValue_V2(acS, gfx->ssao.ssgiAccResLoc,
                (gX_F32v2){(gX_F32)dst->texture.width, (gX_F32)dst->texture.height});
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            ssgiAccumAccepted = gX_Drawing_DrawScreenQuad(0, 0,
                (gX_F32)dst->texture.width, (gX_F32)dst->texture.height)
                && gX_RHI_GetError() == gX_RHI_NO_ERROR;
        gX_Drawing_EndShader();
        gX_Drawing_EndTexture();
        if (ssgiAccumAccepted) {
            gX_RendererGFX_TemporalHistory_CommitPass(&gfx->ssao.ssgiTemporal);
            gfx->ssao.ssgiFinalTex = dst->texture;
        } else {
            gX_RendererGFX_TemporalHistory_RejectPass(&gfx->ssao.ssgiTemporal);
            gfx->ssao.ssgiFinalTex = ssgiFallback;
        }
        gfx->ssao.ssgiFinalFrame = maindata.frameCount;
    }
    else if (ssgiFallback.id != 0) {
        gfx->ssao.ssgiFinalTex = ssgiFallback;
        gfx->ssao.ssgiFinalFrame = maindata.frameCount;
    } else {
        gfx->ssao.ssgiFinalTex = (gX_Texture){0};
        gfx->ssao.ssgiFinalFrame = 0;
    }

    if (getenv("GX_T_SSGI_FINAL_TRACE")
        || !ssgiGatherAccepted || !ssgiBlurAccepted || !ssgiAccumAccepted)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SSGI_FINAL: frame=%llu accepted=%d/%d/%d stage=%s tex=%u",
            (unsigned long long)maindata.frameCount,
            (gX_I32)ssgiGatherAccepted, (gX_I32)ssgiBlurAccepted,
            (gX_I32)ssgiAccumAccepted,
            gfx->ssao.ssgiFinalTex.id == 0 ? "none"
                : (ssgiAccumAccepted ? "accum"
                    : (ssgiBlurAccepted ? "blur" : "raw")),
            gfx->ssao.ssgiFinalTex.id);
    GX_PROFILE_ZONE_END("gfx:ssgi");
}

//opencode: SSAO compute pass — reads scene depth, reconstructs view-space
//   normals from depth gradient, samples hemisphere points weighted by
//   per-pixel noise rotation, writes occlusion factor to ssaoMap. Followed
//   by a 4x4 edge-aware blur that uses depth to avoid bleeding across
//   silhouette edges.
//ai: GTAO normal-separation bias uses the existing authored value, with no preset changes.
//ai: upload temporal validity so the first pass after reset uses only its spatial input.
//ai: GTAO accumulation stores current depth and validates each reprojected history tap.
static gX_I0 gX_RendererGFX_SSAO_Draw(gX_RendererGFX *gfx)
{
    if (!gfx->ssao.blurShader.loaded) return;
    if (!gfx->ssao.map.wrapper.loadingState.loaded || !gfx->ssao.blurMap.wrapper.loadingState.loaded) return;
    if (!gfx->bloom.hdrScene.wrapper.loadingState.loaded) return; //opencode: need scene depth

    //opencode: compute view + projection matrices
    const gX_I8 *aoLegacyHook = getenv("GX_T_AO_LEGACY_JITTER");
    gX_I1 aoLegacy = aoLegacyHook && aoLegacyHook[0] == '1';
    gX_Matrix proj = gfx_projection_jittered(gfx, aoLegacy);
    //opencode: invProj for view-space reconstruction from NDC.
    //   CRITICAL: must be inverse(projection) NOT inverse(view*projection).
    gX_Matrix invProj = gX_Matrix_Invert(proj);
    if (getenv("GX_T_JITTER_BOUNDARY_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "JITTER_BOUNDARY: path=gtao jitter=(%.6f,%.6f) legacy=%d applied=%d",
            gfx->taa.jitter.x, gfx->taa.jitter.y, aoLegacy ? 1 : 0,
            aoLegacy ? 0 : 1);

    //ai: GX-I197 — each GTAO stage publishes only after an accepted draw;
    //    rejected gather/blur/accumulation must not be committed as current.
    gX_I1 gatherOk = 0;
    gX_I1 blurOk = 0;
    gX_I1 accumOk = 0;
    //opencode: v0.3-M2 — GTAO mode: horizon-scan AO into ssao.map, then the
    //   shared edge-aware blur below runs unchanged.
    if (gfx->ssao.useGTAO && gfx->ssao.gtaoShader.loaded) {
        gX_Matrix proj2 = proj; // same perspective as legacy path
        gX_Drawing_BeginTexture(gfx->ssao.map.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){255, 255, 255, 255});
            gX_Shader gtaoS = gfx->ssao.gtaoShader.shader;
            gX_Drawing_BeginShader(gtaoS);
            gX_Shader_SetValue_TextureSlot(gtaoS, gfx->ssao.gtaoDepthMapLoc,
                gfx->bloom.hdrScene.wrapper.rt.depth, gX_GFX_TEXUNIT_DEPTH);
            gX_Shader_SetValue_Matrix(gtaoS, gfx->ssao.gtaoInvProjLoc, invProj);
            gX_Shader_SetValue_Matrix(gtaoS, gfx->ssao.gtaoProjLoc, proj2);
            gX_Shader_SetValue_V2(gtaoS, gfx->ssao.gtaoResolutionLoc,
                (gX_F32v2){(gX_F32)gfx->ssao.map.wrapper.width,
                           (gX_F32)gfx->ssao.map.wrapper.height});
            gX_Shader_SetValue_Float(gtaoS, gfx->ssao.gtaoRadiusLoc, gfx->ssao.radius);
            if (gfx->ssao.gtaoBiasLoc >= 0)
                gX_Shader_SetValue_Float(gtaoS, gfx->ssao.gtaoBiasLoc, gfx->ssao.bias);
            if (gfx->ssao.gtaoThicknessLoc >= 0)
                gX_Shader_SetValue_Float(gtaoS, gfx->ssao.gtaoThicknessLoc, gfx->ssao.thickness);
            gX_Shader_SetValue_Float(gtaoS, gfx->ssao.gtaoStrengthLoc, gfx->ssao.strength);
            //opencode: oracle (Paper 1) - temporal AO rays. Default ON
            //   (frameCount-seeded, bit-stable; the accum below converges
            //   the rotation instead of flickering). GX_T_ORACLESEED=0
            //   forces static taps for audits (mirrors SSGI semantics;
            //   GTAO previously defaulted off with no temporal consumer).
            {
                const gX_I8 *seedHook = getenv("GX_T_ORACLESEED");
                gX_I1 seedOn = (seedHook && seedHook[0] == '0') ? 0 : 1;
                if (gfx->ssao.gtaoSeedLoc >= 0)
                    gX_Shader_SetValue_Float(gtaoS, gfx->ssao.gtaoSeedLoc,
                        (gX_F32)maindata.frameCount);
                if (gfx->ssao.gtaoSeedActiveLoc >= 0)
                    gX_Shader_SetValue_Int(gtaoS, gfx->ssao.gtaoSeedActiveLoc, seedOn);
            }
#ifndef GX_LEAN_RELEASE
            const gX_I8 *gatherReject =
                getenv("GX_T_GTAO_GATHER_REJECT_FRAME");
            if (gatherReject && gatherReject[0]
                && maindata.frameCount == strtoull(
                    (const char *)gatherReject, NULL, 10)) {
                gX_Drawing_RejectNextScreenQuad();
            }
#endif
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            gatherOk = gX_Drawing_DrawScreenQuad(0, 0,
                (gX_F32)gfx->ssao.map.wrapper.width,
                (gX_F32)gfx->ssao.map.wrapper.height)
                && gX_RHI_GetError() == gX_RHI_NO_ERROR;
            gX_Drawing_EndShader();
        gX_Drawing_EndTexture();
    }
    else
    //opencode: Step 3 — legacy kernel fallback deleted (A/B vs GTAO:
    //   pixel-identical, frac=0.0001; gfx_ssao.frag removed). Neutral white
    //   = no occlusion, the correct degraded state when GTAO is unavailable.
    {
        gX_Drawing_BeginTexture(gfx->ssao.map.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){255, 255, 255, 255});
        gX_Drawing_EndTexture();
    }

    //opencode: 2) 4x4 edge-aware blur. A rejected gather leaves the map
    //   white; do not let a blur draw turn that into accepted history.
    gX_Drawing_BeginTexture(gfx->ssao.blurMap.wrapper.rt);
        gX_Drawing_ClearBG((gX_Color){255, 255, 255, 255}); // white = no occlusion (avoids flash)
        blurOk = 0;
        if (gatherOk) {
            gX_Shader blurS = gfx->ssao.blurShader.shader;
            gX_Drawing_BeginShader(blurS);
            //opencode: bind uniforms AFTER BeginShader
            gX_Shader_SetValue_TextureSlot(blurS, gfx->ssao.blurMapLoc,
                gfx->ssao.map.wrapper.rt.texture, gX_GFX_TEXUNIT_AUX);
            gX_Shader_SetValue_TextureSlot(blurS, gfx->ssao.blurDepthMapLoc,
                gfx->bloom.hdrScene.wrapper.rt.depth, gX_GFX_TEXUNIT_DEPTH);
            gX_Shader_SetValue_V2(blurS, gfx->ssao.blurResolutionLoc,
                (gX_F32v2){(gX_F32)gfx->ssao.blurMap.wrapper.width,
                           (gX_F32)gfx->ssao.blurMap.wrapper.height});
            gX_Shader_SetValue_Float(blurS, gfx->ssao.blurEdgeThresholdLoc,
                gX_GFX_SSAO_EDGE_THRESHOLD);
#ifndef GX_LEAN_RELEASE
            const gX_I8 *blurReject =
                getenv("GX_T_GTAO_BLUR_REJECT_FRAME");
            if (blurReject && blurReject[0]
                && maindata.frameCount == strtoull(
                    (const char *)blurReject, NULL, 10)) {
                gX_Drawing_RejectNextScreenQuad();
            }
#endif
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            blurOk = gX_Drawing_DrawScreenQuad(0, 0,
                (gX_F32)gfx->ssao.blurMap.wrapper.width,
                (gX_F32)gfx->ssao.blurMap.wrapper.height)
                && gX_RHI_GetError() == gX_RHI_NO_ERROR;
            gX_Drawing_EndShader();
        }
    gX_Drawing_EndTexture();

    //opencode: 3) GTAO temporal accumulation (SSGI-Phase2 mirror): blend
    //   the denoised current with reprojected history (parity pair).
    //   Converges the default-ON oracle rotation; falls back to blurMap.
    if (gatherOk && blurOk && gfx->ssao.gtaoAccumShader.loaded
        && gfx->ssao.gtaoAccumA.wrapper.loadingState.loaded
        && gfx->ssao.gtaoAccumB.wrapper.loadingState.loaded) {
        gX_RendererGFX_TemporalHistoryTargets temporalTargets;
        if (!gX_RendererGFX_TemporalHistory_BeginPass(&gfx->ssao.gtaoTemporal,
                &gfx->ssao.gtaoAccumA, &gfx->ssao.gtaoAccumB, &temporalTargets)) {
            gfx->ssao.gtaoFinalTex = gfx->ssao.blurMap.wrapper.rt.texture;
            gfx->ssao.gtaoFinalEpoch = gX_RendererGFX_RT_DietEpoch();
            return;
        }
        gX_RenderTexture *dst = &temporalTargets.write->wrapper.rt;
        gX_RenderTexture *hist = &temporalTargets.read->wrapper.rt;
        gX_Drawing_BeginTexture(*dst);
            gX_Shader acS = gfx->ssao.gtaoAccumShader.shader;
            gX_Drawing_BeginShader(acS);
            gX_RHI_Shader_Use((gX_U32)acS.id);
            gX_Shader_SetValue_TextureSlot(acS, gfx->ssao.gtaoAccCurLoc,
                gfx->ssao.blurMap.wrapper.rt.texture, gX_GFX_TEXUNIT_GTAO_ACCUM_CUR);
            gX_Shader_SetValue_TextureSlot(acS, gfx->ssao.gtaoAccHistLoc,
                hist->texture, gX_GFX_TEXUNIT_GTAO_ACCUM_HIST);
            gX_Shader_SetValue_TextureSlot(acS, gfx->ssao.gtaoAccDepthMapLoc,
                gfx->bloom.hdrScene.wrapper.rt.depth, gX_GFX_TEXUNIT_DEPTH);
            if (gfx->ssao.gtaoAccHistoryValidLoc >= 0)
                gX_Shader_SetValue_Int(acS, gfx->ssao.gtaoAccHistoryValidLoc,
                    gfx->ssao.gtaoTemporal.historyValid ? 1 : 0);
            if (gX_RendererGFX_Velocity_Current(&gfx->velocity,
                    maindata.frameCount)) {
                gX_Shader_SetValue_TextureSlot(acS, gfx->ssao.gtaoAccVelLoc,
                    gfx->velocity.map.wrapper.rt.texture, gX_GFX_TEXUNIT_VELOCITY);
                gX_Shader_SetValue_Int(acS, gfx->ssao.gtaoAccHasVelLoc, 1);
            } else {
                gX_Shader_SetValue_Int(acS, gfx->ssao.gtaoAccHasVelLoc, 0);
            }
            if (gfx->ssao.gtaoAccCameraMovedLoc >= 0)
                gX_Shader_SetValue_Int(acS, gfx->ssao.gtaoAccCameraMovedLoc,
                    gX_RendererGFX_Velocity_Current(&gfx->velocity,
                        maindata.frameCount)
                        && gfx->velocity.cameraMoved ? 1 : 0);
            gX_Shader_SetValue_V2(acS, gfx->ssao.gtaoAccResLoc,
                (gX_F32v2){(gX_F32)dst->texture.width, (gX_F32)dst->texture.height});
#ifndef GX_LEAN_RELEASE
            const gX_I8 *accumReject =
                getenv("GX_T_GTAO_ACCUM_REJECT_FRAME");
            if (accumReject && accumReject[0]
                && maindata.frameCount == strtoull(
                    (const char *)accumReject, NULL, 10)) {
                gX_Drawing_RejectNextScreenQuad();
            }
#endif
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
#ifndef GX_LEAN_RELEASE
            const gX_I8 *glFail =
                getenv("GX_T_GTAO_ACCUM_GL_FAIL_FRAME");
            if (glFail && glFail[0]
                && maindata.frameCount == strtoull(
                    (const char *)glFail, NULL, 10))
                gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION);
#endif
            accumOk = gX_Drawing_DrawScreenQuad(0, 0,
                (gX_F32)dst->texture.width, (gX_F32)dst->texture.height)
                && gX_RHI_GetError() == gX_RHI_NO_ERROR;
            gX_Drawing_EndShader();
        gX_Drawing_EndTexture();
        if (accumOk) {
            gX_RendererGFX_TemporalHistory_CommitPass(&gfx->ssao.gtaoTemporal);
            gfx->ssao.gtaoFinalTex = dst->texture;
        } else {
            //ai: GX-I197 — clear the in-flight pass and invalidate history so
            //    a rejected accumulation cannot block the next frame.
            gX_RendererGFX_TemporalHistory_RejectPass(&gfx->ssao.gtaoTemporal);
            gfx->ssao.gtaoFinalTex = gfx->ssao.blurMap.wrapper.rt.texture;
        }
        gfx->ssao.gtaoFinalEpoch = gX_RendererGFX_RT_DietEpoch();
    }
    else {
        gfx->ssao.gtaoFinalTex = gfx->ssao.blurMap.wrapper.rt.texture;
        gfx->ssao.gtaoFinalEpoch = gX_RendererGFX_RT_DietEpoch();
    }
#ifndef GX_LEAN_RELEASE
    {
        const gX_I8 *acceptTrace = getenv("GX_T_GTAO_ACCEPT_TRACE");
        if (acceptTrace && acceptTrace[0]) {
            const gX_I8 *final = accumOk ? (const gX_I8 *)"accum"
                : ((!gatherOk || !blurOk) ? (const gX_I8 *)"neutral"
                    : (const gX_I8 *)"blur");
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "GTAO_ACCEPT frame=%llu gather=%d blur=%d accum=%d "
                "commit=%d final=%s",
                (unsigned long long)maindata.frameCount, gatherOk, blurOk,
                accumOk, accumOk, final);
        }
    }
#endif
}

//ai: GX-I215 — native CSM layer readback witness for far-cascade admission.
//    Opt-in only; reads the depth-only layers through the shared array FBO.
#ifndef GX_LEAN_RELEASE
static gX_I0 gfx_csm_depth_dump(gX_RendererGFX *gfx, gX_I32 count)
{
    const gX_I8 *directory = getenv("GX_T_CSM_DEPTH_DUMP");
    if (!directory || !directory[0] || !gfx || count <= 1) return;
    const gX_I8 *frameHook = getenv("GX_T_CSM_DEPTH_DUMP_FRAME");
    gX_U64 targetFrame = frameHook && frameHook[0]
        ? (gX_U64)strtoull((const char *)frameHook, NULL, 10)
        : maindata.frameCount;
    if (maindata.frameCount != targetFrame) return;
    gX_U32 width = (gX_U32)gfx->csm.map.wrapper.rt.texture.width;
    gX_U32 height = (gX_U32)gfx->csm.map.wrapper.rt.texture.height;
    if (width == 0 || height == 0 || gfx->csm.fboId == 0
        || gfx->csm.arrayTexId == 0) return;
    size_t pixelCount = (size_t)width * (size_t)height;
    gX_F32 *pixels = (gX_F32 *)malloc(pixelCount * sizeof(gX_F32));
    if (!pixels) return;
    gX_I32 previousDraw = 0;
    gX_RHI_GetIntegerv(gX_RHI_DRAW_FRAMEBUFFER_BINDING, &previousDraw);
    for (gX_I32 layer = 1; layer < count; layer++)
    {
        gX_RHI_BindFBO(gfx->csm.fboId);
        gX_RHI_FBO_AttachLayer(gfx->csm.arrayTexId, gX_RHI_DEPTH_ATTACHMENT, 0, layer);
        gX_I1 readOk = gX_RHI_ReadPixelsChecked(gfx->csm.fboId, 0, 0, 0,
            width, height, gX_RHI_DEPTH_COMPONENT, gX_RHI_FLOAT, pixels);
        if (!readOk) {
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "CSM_DEPTH_DUMP: readback rejected frame=%llu layer=%d",
                (unsigned long long)maindata.frameCount, layer);
            continue;
        }
        gX_F32 minimum = 1.0f, maximum = 0.0f;
        gX_U64 nonclear = 0;
        for (size_t i = 0; i < pixelCount; i++) {
            gX_F32 d = pixels[i];
            if (d < minimum) minimum = d;
            if (d > maximum) maximum = d;
            if (d < 0.999999f) nonclear++;
        }
        gX_I8 path[512];
        snprintf((char *)path, sizeof(path), "%s/csm_layer%u_%06llu.gxrt",
            (const char *)directory, (gX_U32)layer,
            (unsigned long long)maindata.frameCount);
        FILE *file = fopen((const char *)path, "wb");
        gX_I1 writeOk = 0;
        if (file) {
            gX_U32 header[3] = {width, height, 1u};
            const gX_I8 magic[8] = {'G','X','R','T','F','3','2',0};
            writeOk = fwrite(magic, sizeof(magic), 1, file) == 1
                && fwrite(header, sizeof(header[0]), 3, file) == 3
                && fwrite(pixels, sizeof(gX_F32), pixelCount, file) == pixelCount;
            if (fclose(file) != 0) writeOk = 0;
            if (!writeOk) remove((const char *)path);
        }
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "CSM_DEPTH_DUMP: frame=%llu layer=%d size=%ux%u min=%.6f "
            "max=%.6f nonclear=%llu accepted=%d path=%s",
            (unsigned long long)maindata.frameCount, layer, width, height,
            minimum, maximum, (unsigned long long)nonclear,
            (gX_I32)writeOk, path);
    }
    gX_RHI_BindFBO((gX_U32)previousDraw);
    gX_RHI_FBO_AttachLayer(gfx->csm.arrayTexId, gX_RHI_DEPTH_ATTACHMENT, 0, 0);
    free(pixels);
}
#endif

//[ai: idea=GX-I366] render and trace per-cascade fitted sun/CSM volumes.
gX_I0 gX_RendererGFX_Draw_Shadow(gX_RendererGFX *gfx)
{

    if (gfx_shadow_skip_from("GX_T_SHADOW_SKIP_SUN")) return;
    //opencode: shadow depth pass — skip entirely when shadows disabled
    if (gfx->state.ENABLE_SHADOWS)
    {
        //opencode: diagnostic — check that depth shader and shadow map are ready
        if (gfx->depth.shader.id == 0 || !gfx->depth.loaded) {
            gX_TraceLog(gX_LOG_WARNING, "gfx:shadow: depth shader not loaded (id=%u loaded=%d)",
                gfx->depth.shader.id, gfx->depth.loaded);
            return;
        }
        if (!gfx->sun.camera.map || gfx->sun.camera.map->depth.id == 0) {
            gX_TraceLog(gX_LOG_WARNING, "gfx:shadow: shadow map RT not ready");
            return;
        }
        //ai: P1-4 — a failed layer publishes only the accepted prefix; layer
        //    zero failing publishes no sun map at all.
        const gX_I32 failLayer = gfx_shadow_fail_index(
            "GX_T_SHADOW_FAIL_SUN_LAYER");
        //opencode: CSM-aware shadow depth pass. Cascade 0 renders into the
        //   regular sun shadow map (the shader samples shadowMap for layer 0);
        //   cascades 1..N-1 render into 2D-array layers 1..N-1.
        if (gfx->csm.cascadeCount > 1 && gfx->csm.fboId > 0 && gfx->csm.arrayTexId > 0)
        {
            GX_PROFILE_ZONE_BEGIN("gfx:csm_shadow");
            //opencode: Step-3-bis — scoped save/restore (NOT the MSAA class
            //   of bug): the 6 camera/rt saves below are all restored after
            //   the loop in this same block, with no early exits between —
            //   no cross-pass aliasing. Keep save/restore paired if touched.
            gX_F32 savedSize = gfx->sun.camera.size;
            gX_F32 savedNear = gfx->sun.camera.near;
            gX_F32 savedFar = gfx->sun.camera.far;
            gX_F32v3 savedTarget = gfx->sun.camera.camera3D.target;
            gX_F32v3 savedPosition = gfx->sun.camera.camera3D.position;
            gX_Matrix savedView = gfx->sun.camera.view;
            gX_Matrix savedProjection = gfx->sun.camera.projection;
            gX_Matrix savedVP = gfx->sun.camera.viewProjection;
            gX_RenderTexture *savedRT = gfx->sun.camera.map;
            gX_RenderTexture *savedFirstRT = gfx->first.rt;

            gX_I32 count = gfx->csm.cascadeCount;
            if (count > 4) count = 4;
            gX_I32 admitted = 0;
            gX_I1 ok = failLayer != 0;

            gfx->first.rt = gfx->sun.camera.map;
            gfx->sun.camera.camera3D.target = gfx->csm.centers[0];
            gfx->sun.camera.size = gfx->csm.frustumSizes[0];
            gfx->sun.camera.near = gfx->csm.nearPlanes[0];
            gfx->sun.camera.far = gfx->csm.farPlanes[0];
            gX_RendererGFX_Light_Update(gfx, &gfx->sun);
            if (ok && !gfx_shadow_fbo_complete(gfx->sun.camera.map->id))
                ok = 0;
            if (ok)
            {
                gX_U32 rejects = gX_RHI_Validate_DrawRejects();
                gX_I1 drawOk = 1;
                gX_U32 rawRejects = gfx_shadow_raw_rejects();
#ifndef GX_LEAN_RELEASE
                if (GFX_SHADOW_REJECT_RAW("GX_T_SHADOW_REJECT_SUN_RAW", 0))
                    gfx_shadow_reject_next_raw();
#endif
                if (!gX_RendererGFX_Render_Draw(&gfx->first, gfx))
                    drawOk = 0;
#ifndef GX_LEAN_RELEASE
                gX_RHI_ClearNextRawDrawReject();
#endif
                if (!drawOk || gfx_shadow_submissions_changed(rejects, rawRejects))
                    ok = 0;
            }
            if (ok)
            {
                gfx->csm.vps[0] = gfx->sun.camera.viewProjection;
                admitted = 1;
            }

            //opencode: cascades 1..N-1 render into array layers via the shared FBO
            for (gX_I32 ci = 1; ok && ci < count; ci++)
            {
                if (ci == failLayer) {
                    ok = 0;
                    break;
                }
                gfx->sun.camera.camera3D.target = gfx->csm.centers[ci];
                gfx->sun.camera.size = gfx->csm.frustumSizes[ci];
                gfx->sun.camera.near = gfx->csm.nearPlanes[ci];
                gfx->sun.camera.far = gfx->csm.farPlanes[ci];
                gX_RendererGFX_Light_Update(gfx, &gfx->sun);

                gfx->sun.camera.map = &gfx->csm.map.wrapper.rt;
                gfx->first.rt = gfx->sun.camera.map;
                gX_RHI_BindFBO(gfx->csm.fboId);
                gX_I1 badAttach = GFX_SHADOW_BAD_ATTACH(
                    "GX_T_SHADOW_BAD_SUN_ATTACH", ci);
                if (!gfx_shadow_attach_layer(gfx->csm.arrayTexId, ci,
                        badAttach)) {
                    ok = 0;
                    break;
                }
                if (!gfx_shadow_fbo_complete(gfx->csm.fboId)) {
                    ok = 0;
                    break;
                }
                gX_U32 rejects = gX_RHI_Validate_DrawRejects();
                gX_U32 rawRejects = gfx_shadow_raw_rejects();
                if (GFX_SHADOW_REJECT_RAW("GX_T_SHADOW_REJECT_SUN_RAW", ci))
                    gfx_shadow_reject_next_raw();
                gX_I1 drawOk = 1;
                if (!gX_RendererGFX_Render_Draw(&gfx->first, gfx))
                    drawOk = 0;
#ifndef GX_LEAN_RELEASE
                gX_RHI_ClearNextRawDrawReject();
#endif
                if (!drawOk || gfx_shadow_submissions_changed(rejects, rawRejects)) {
                    ok = 0;
                    break;
                }

                gfx->csm.vps[ci] = gfx->sun.camera.viewProjection;
                admitted = ci + 1;
            }

            gfx->sun.camera.size = savedSize;
            gfx->sun.camera.near = savedNear;
            gfx->sun.camera.far = savedFar;
            gfx->sun.camera.camera3D.target = savedTarget;
            gfx->sun.camera.camera3D.position = savedPosition;
            gfx->sun.camera.view = savedView;
            gfx->sun.camera.projection = savedProjection;
            gfx->sun.camera.viewProjection = savedVP;
            gfx->sun.camera.map = savedRT;
            gfx->first.rt = savedFirstRT;

            gfx->shadowState.sunRequested = count;
            if (admitted > 0)
            {
                gfx->shadowState.sunFrame = maindata.frameCount;
                gfx->shadowState.sunCascades = admitted;
                for (gX_I32 ci = 0; ci < admitted; ci++)
                    gfx->shadowState.sunVP[ci] = gfx->csm.vps[ci];
            }
            else
            {
                gfx->shadowState.sunFrame = 0;
                gfx->shadowState.sunCascades = 0;
            }
            if (failLayer >= 0 || !ok || getenv("GX_T_SHADOW_BUILD_TRACE"))
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "SUN_SHADOW_BUILD: frame=%llu accepted=%d admitted=%d requested=%d fail_layer=%d",
                    (unsigned long long)maindata.frameCount, (gX_I32)ok,
                    admitted, count, failLayer);
            if (getenv("GX_T_SHADOW_BUILD_TRACE"))
            {
                for (gX_I32 ci = 0; ci < count; ci++)
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "CSM_VOLUME: frame=%llu cascade=%d target=%.6f,%.6f,%.6f size=%.6f near=%.6f far=%.6f",
                        (unsigned long long)maindata.frameCount, ci,
                        (gX_F64)gfx->csm.centers[ci].x,
                        (gX_F64)gfx->csm.centers[ci].y,
                        (gX_F64)gfx->csm.centers[ci].z,
                        (gX_F64)gfx->csm.frustumSizes[ci],
                        (gX_F64)gfx->csm.nearPlanes[ci],
                        (gX_F64)gfx->csm.farPlanes[ci]);
            }
#ifndef GX_LEAN_RELEASE
            gfx_csm_depth_dump(gfx, count);
#endif

            GX_PROFILE_ZONE_END("gfx:csm_shadow");
        }
        else
        {
            GX_PROFILE_ZONE_BEGIN("gfx:shadow");
            gX_I1 ok = failLayer != 0;
            if (ok && !gfx_shadow_fbo_complete(gfx->sun.camera.map->id))
                ok = 0;
            if (ok)
            {
                gX_U32 rejects = gX_RHI_Validate_DrawRejects();
                gX_U32 rawRejects = gfx_shadow_raw_rejects();
                if (GFX_SHADOW_REJECT_RAW("GX_T_SHADOW_REJECT_SUN_RAW", 0))
                    gfx_shadow_reject_next_raw();
                gX_I1 drawOk = 1;
                if (!gX_RendererGFX_Render_Draw(&gfx->first, gfx)) // sun shadow map (single cascade)
                    drawOk = 0;
#ifndef GX_LEAN_RELEASE
                gX_RHI_ClearNextRawDrawReject();
#endif
                if (!drawOk || gfx_shadow_submissions_changed(rejects, rawRejects)) ok = 0;
            }
            gfx->shadowState.sunRequested = 1;
            if (ok)
            {
                gfx->shadowState.sunFrame = maindata.frameCount;
                gfx->shadowState.sunCascades = 1;
                gfx->shadowState.sunVP[0] = gfx->sun.camera.viewProjection;
            }
            else
            {
                gfx->shadowState.sunFrame = 0;
                gfx->shadowState.sunCascades = 0;
            }
            if (failLayer >= 0 || !ok || getenv("GX_T_SHADOW_BUILD_TRACE"))
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "SUN_SHADOW_BUILD: frame=%llu accepted=%d admitted=%d requested=1 fail_layer=%d",
                    (unsigned long long)maindata.frameCount, (gX_I32)ok,
                    ok ? 1 : 0, failLayer);
            if (getenv("GX_T_SHADOW_BUILD_TRACE"))
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "CSM_VOLUME: frame=%llu cascade=0 target=%.6f,%.6f,%.6f size=%.6f near=%.6f far=%.6f",
                    (unsigned long long)maindata.frameCount,
                    (gX_F64)gfx->csm.centers[0].x,
                    (gX_F64)gfx->csm.centers[0].y,
                    (gX_F64)gfx->csm.centers[0].z,
                    (gX_F64)gfx->csm.frustumSizes[0],
                    (gX_F64)gfx->csm.nearPlanes[0],
                    (gX_F64)gfx->csm.farPlanes[0]);
            GX_PROFILE_ZONE_END("gfx:shadow");
        }
    }

}

//opencode: reproduce the material-map portion of the main model draw for the raw planar-fill path.
//[ai: reason="planar parity excludes the default texture and honors authored map toggles"]
static gX_I0 gfx_planar_capture_mesh_maps(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, gX_Material *material, gX_I32 meshIndex)
{
    if (!gfx || !model) return;
    gX_Texture maps[gX_GFX_MAX_MATERIAL_MAPS] = {{0}};
    if (material && material->maps) {
        for (gX_I32 mapIndex = 0; mapIndex < gX_GFX_MAX_MATERIAL_MAPS; mapIndex++)
            maps[mapIndex] = material->maps[mapIndex].texture;
    }
    for (gX_I32 textureSlot = 0; textureSlot < gX_GFX_MODEL_TEXTURE_SLOTS; textureSlot++) {
        gX_I32 purpose = model->texturePurpose[textureSlot];
        gX_I32 textureIndex = model->textureID[textureSlot];
        if (purpose < 0 || purpose >= gX_GFX_MAX_MATERIAL_MAPS || textureIndex < 0
            || (gX_U32)textureIndex >= gfx->textures.amount
            || !gfx->textures.meta[textureIndex].USED) continue;
        gX_RendererGFX_Texture *texture = gX_Heap_SeekPtr_Index(&gfx->textures,
            (gX_U32)textureIndex);
        if (gfx_injected_texture_ready(texture))
            maps[purpose] = texture->wrapper.texture;
    }
    if (model->params.injectedNormalMapID >= 0
        && (gX_U32)model->params.injectedNormalMapID < gfx->textures.amount
        && gfx->textures.meta[model->params.injectedNormalMapID].USED) {
        gX_RendererGFX_Texture *texture = gX_Heap_SeekPtr_Index(&gfx->textures,
            (gX_U32)model->params.injectedNormalMapID);
        if (gfx_injected_texture_ready(texture))
            maps[gX_MATERIAL_MAP_NORMAL] = texture->wrapper.texture;
    }
    //ai: the planar/mirror capture uses the same fragment shader; bind the
    //    logo overlay on the shared main-model detail units.
    gX_I1 planarDetailNormal = false;
    gX_I1 planarDetailHeight = false;
    if (model->params.injectedDetailNormalMapID >= 0
        && gfx->shader.locations.detailNormalMapLoc >= 0
        && (gX_U32)model->params.injectedDetailNormalMapID < gfx->textures.amount
        && gfx->textures.meta[model->params.injectedDetailNormalMapID].USED) {
        gX_RendererGFX_Texture *texture = gX_Heap_SeekPtr_Index(&gfx->textures,
            (gX_U32)model->params.injectedDetailNormalMapID);
        if (texture) {
            gX_Shader_SetValue_TextureSlot(gfx->shader.shader,
                gfx->shader.locations.detailNormalMapLoc,
                texture->wrapper.texture,
                gfx_shader_tex_unit(gX_GFX_TEXUNIT_DETAIL_NORMAL));
            planarDetailNormal = true;
        }
    }
    if (model->params.injectedDetailHeightMapID >= 0
        && gfx->shader.locations.detailHeightMapLoc >= 0
        && (gX_U32)model->params.injectedDetailHeightMapID < gfx->textures.amount
        && gfx->textures.meta[model->params.injectedDetailHeightMapID].USED) {
        gX_RendererGFX_Texture *texture = gX_Heap_SeekPtr_Index(&gfx->textures,
            (gX_U32)model->params.injectedDetailHeightMapID);
        if (texture) {
            gX_Shader_SetValue_TextureSlot(gfx->shader.shader,
                gfx->shader.locations.detailHeightMapLoc,
                texture->wrapper.texture,
                gfx_shader_tex_unit(gX_GFX_TEXUNIT_DETAIL_HEIGHT));
            planarDetailHeight = true;
        }
    }
    if (meshIndex >= 0 && meshIndex < gX_GFX_MODEL_MESH_MASK) {
        gX_I32 mask = model->params.materialMeshMask[meshIndex];
        if ((mask & gX_GFX_MMASK_ALBEDO_MAP)
            && model->params.effectiveAlbedoMap[meshIndex] > 0)
            maps[gX_MATERIAL_MAP_ALBEDO].id =
                (gX_U32)model->params.effectiveAlbedoMap[meshIndex];
        if ((mask & gX_GFX_MMASK_EMISSIVE_MAP)
            && model->params.effectiveEmissiveMap[meshIndex] > 0)
            maps[gX_MATERIAL_MAP_EMISSION].id =
                (gX_U32)model->params.effectiveEmissiveMap[meshIndex];
    }
    gX_U32 defaultTexture = gX_RHI_Tex_GetDefault();
    gX_I1 hasAlbedoMap = model->params.hasAlbedoMap
        && maps[gX_MATERIAL_MAP_ALBEDO].id > 0
        && maps[gX_MATERIAL_MAP_ALBEDO].id != defaultTexture;
    gX_I1 hasMetalnessMap = model->params.hasMetalnessMap
        && maps[gX_MATERIAL_MAP_METALNESS].id > 0
        && maps[gX_MATERIAL_MAP_METALNESS].id != defaultTexture;
    gX_I1 hasNormalMap = model->params.hasNormalMap
        && maps[gX_MATERIAL_MAP_NORMAL].id > 0
        && maps[gX_MATERIAL_MAP_NORMAL].id != defaultTexture;
    gX_I1 hasHeightMap = model->params.hasHeightMap
        && maps[gX_MATERIAL_MAP_HEIGHT].id > 0
        && maps[gX_MATERIAL_MAP_HEIGHT].id != defaultTexture;
    gX_I1 hasEmissiveMap = model->params.hasEmissiveMap
        && maps[gX_MATERIAL_MAP_EMISSION].id > 0
        && maps[gX_MATERIAL_MAP_EMISSION].id != defaultTexture;
    gX_I1 hasRoughnessMap = model->params.hasRoughnessMap
        && maps[gX_MATERIAL_MAP_ROUGHNESS].id > 0
        && maps[gX_MATERIAL_MAP_ROUGHNESS].id != defaultTexture;
    gX_I1 hasAoMap = model->params.hasAoMap
        && maps[gX_MATERIAL_MAP_OCCLUSION].id > 0
        && maps[gX_MATERIAL_MAP_OCCLUSION].id != defaultTexture;
    gX_RendererGFX_ShaderLocs *locations = &gfx->shader.locations;
    gX_Shader shader = gfx->shader.shader;
    gX_Shader_SetValue_Int(shader, locations->hasAlbedoMapLoc, hasAlbedoMap);
    gX_Shader_SetValue_Int(shader, locations->hasMetalnessMapLoc, hasMetalnessMap);
    gX_Shader_SetValue_Int(shader, locations->hasNormalMapLoc, hasNormalMap);
    gX_Shader_SetValue_Int(shader, locations->hasHeightMapLoc, hasHeightMap);
    gX_Shader_SetValue_Int(shader, locations->hasDetailNormalMapLoc,
        planarDetailNormal && model->params.hasDetailNormalMap);
    gX_Shader_SetValue_Int(shader, locations->hasDetailHeightMapLoc,
        planarDetailHeight && model->params.hasDetailHeightMap);
    gX_Shader_SetValue_V2(shader, locations->detailNormalMapScaleLoc,
        model->params.detailNormalMapScale);
    gX_Shader_SetValue_V2(shader, locations->detailNormalMapOffsetLoc,
        model->params.detailNormalMapOffset);
    gX_Shader_SetValue_Float(shader, locations->detailNormalMapFactorLoc,
        model->params.detailNormalMapFactor);
    gX_Shader_SetValue_Float(shader, locations->detailNormalMixLoc,
        model->params.detailNormalMix);
    gX_Shader_SetValue_V2(shader, locations->detailHeightMapScaleLoc,
        model->params.detailHeightMapScale);
    gX_Shader_SetValue_V2(shader, locations->detailHeightMapOffsetLoc,
        model->params.detailHeightMapOffset);
    gX_Shader_SetValue_Float(shader, locations->detailHeightMapFactorLoc,
        model->params.detailHeightMapFactor);
    gX_Shader_SetValue_Int(shader, locations->hasEmissiveMapLoc, hasEmissiveMap);
    gX_Shader_SetValue_Int(shader, locations->hasRoughnessMapLoc, hasRoughnessMap);
    gX_Shader_SetValue_Int(shader, locations->hasAoMapLoc, hasAoMap);
    if (material && material->shader.locs) {
        for (gX_I32 mapIndex = 0; mapIndex < gX_GFX_MAX_MATERIAL_MAPS; mapIndex++) {
            gX_I32 location = material->shader.locs[15 + mapIndex];
            if (location < 0 || maps[mapIndex].id == 0) continue;
            if (mapIndex == gX_MATERIAL_MAP_CUBEMAP)
                gX_Shader_SetValue_CubemapSlot(shader, location, maps[mapIndex], mapIndex);
            else
                gX_Shader_SetValue_TextureSlot(shader, location, maps[mapIndex], mapIndex);
        }
    }
    if (model->params.hasGlossMap && model->params.glossMapID >= 0
        && (gX_U32)model->params.glossMapID < gfx->textures.amount
        && gfx->textures.meta[model->params.glossMapID].USED) {
        gX_RendererGFX_Texture *texture = gX_Heap_SeekPtr_Index(&gfx->textures,
            (gX_U32)model->params.glossMapID);
        if (texture) {
            gX_Shader_SetValue_Int(shader, locations->hasGlossMapLoc, 1);
            gX_RHI_Tex_BindOnUnit(texture->wrapper.texture.id,
                gX_GFX_TEXUNIT_GLOSS);
            gX_RHI_Shader_Use(shader.id);
            gX_RHI_UniformInt(locations->glossMapLoc, gX_GFX_TEXUNIT_GLOSS);
        }
    } else {
        gX_Shader_SetValue_Int(shader, locations->hasGlossMapLoc, 0);
    }
}

gX_I0 gX_RendererGFX_Draw_PointShadows(gX_RendererGFX *gfx)
{

    // Point light shadows: depth cubemap rendering
    if (gfx->state.ENABLE_POINT_SHADOWS)
    {
        //ai: layered lights write disjoint 6-layer ranges, so clear the whole
        //   array once. A per-light glClear would wipe every earlier light's
        //   layers (glClear ignores gl_Layer and clears all layers).
        gX_I1 layeredClearOk = 1;
        if (gX_RendererGFX_PointShadow_LayeredWanted(gfx)
            && gX_RendererGFX_PointShadow_AllStatic(gfx)
            && gfx->common.pointShadowFbo > 0) {
            gX_RHI_BindFBO(gfx->common.pointShadowFbo);
            if (!gX_RHI_FBO_AttachLayeredDepthChecked(
                    gfx->common.pointShadowArray))
                layeredClearOk = 0;
            if (layeredClearOk
                && !gfx_shadow_fbo_complete(gfx->common.pointShadowFbo))
                layeredClearOk = 0;
            if (layeredClearOk) {
                gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT);
                if (gX_RHI_GetError() != gX_RHI_NO_ERROR)
                    layeredClearOk = 0;
            }
            gX_RHI_UnbindFBO();
        }
        GX_HEAP_FOREACH(gfx->lights, gX_RendererGFX_Light, light) {
            if (light->castShadows && !light->sun)
            {
                gX_RendererGFX_PointShadow_Draw(gfx, light,
                    layeredClearOk);
            }
        }
    }

}

//ai: GX-I174 — one validated sun/CSM tuple. A current producer stamp is
//    necessary; the cascade array and 2D map must also be present. Consumers
//    that bypass this helper are the bug GX-I174 records.
gX_I1 gX_RendererGFX_Shadow_GetSun(gX_RendererGFX *gfx,
    gX_RendererGFX_ShadowSun *out)
{
    if (!gfx || !out) return 0;
    gX_U64 frame = maindata.frameCount;
    if (!gX_RendererGFX_Shadow_FrameCurrent(
            gfx->shadowState.sunFrame, frame)) return 0;
    gX_I32 cascades = gfx->shadowState.sunCascades;
    if (cascades < 1 || cascades > 4) return 0;
    if (!gfx->sun.camera.map || gfx->sun.camera.map->depth.id == 0)
        return 0;
    gX_U32 map0Tex = gfx->sun.camera.map->depth.id;
    gX_U32 map0Target = gX_RHI_Tex_GetTarget(map0Tex);
    if (map0Target != 0 && map0Target != gX_RHI_TEXTURE_2D) return 0;
    gX_U32 arrayTex = 0;
    if (cascades > 1) {
        arrayTex = gfx->csm.arrayTexId;
        if (arrayTex == 0) return 0;
    }
    memset(out, 0, sizeof(*out));
    out->current = 1;
    out->cascades = cascades;
    for (gX_I32 i = 0; i < cascades; i++)
        out->vp[i] = gfx->shadowState.sunVP[i];
    out->lightSpace = out->vp[0];
    out->map0Tex = map0Tex;
    out->arrayTex = arrayTex;
    out->mapWidth = gfx->sun.camera.map->depth.width;
    out->mapHeight = gfx->sun.camera.map->depth.height;
    return 1;
}

//ai: L05 — report post-production admission, not the requested allocation.
gX_I0 gX_RendererGFX_Shadow_TraceAdmission(gX_RendererGFX *gfx)
{
    if (!Draw_Env()->shadowAdmitTrace) return;
    gX_U64 frame = maindata.frameCount;
    gX_I1 sunCurrent = gX_RendererGFX_Shadow_FrameCurrent(
        gfx->shadowState.sunFrame, frame);
    gX_U32 pointCurrent = 0;
    gX_U32 pointSlots = 0;
    for (gX_U32 pi = 0; pi < gX_GFX_MAX_POINT_SHADOW_LIGHTS; pi++)
        if (gX_RendererGFX_Shadow_FrameCurrent(
                gfx->shadowState.pointFrame[pi], frame)) {
            pointCurrent++;
            if (pi < 32) pointSlots |= (1u << pi);
        }
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "SHADOW_ADMIT: frame=%llu sun=%d cascades=%d surface=%d point=%u slots=%u requested=%d",
        (unsigned long long)frame, sunCurrent ? 1 : 0,
        sunCurrent ? gfx->shadowState.sunCascades : 0,
        sunCurrent ? gfx->shadowState.sunCascades : 0, pointCurrent,
        pointSlots, gfx->csm.cascadeCount);
}

//ai: multi-plane receiver helpers. Plane equality uses the same world-space
//    normal/distance pair that the capture loop stored this frame.
gX_I32 gX_RendererGFX_Planar_IndexForModel(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model)
{
    if (!gfx || !model || gfx->reflection.planarCount <= 0) return -1;
    gX_F32v3 normal;
    gX_F32 distance;
    if (!gfx_reflection_plane_world(model, &normal, &distance)) return -1;
    for (gX_I32 plane = 0; plane < gfx->reflection.planarCount; plane++)
    {
        gX_F32v3 stored = gfx->reflection.planarNormal[plane];
        if (gX_F32v3_Dot(normal, stored) > 0.9995f
            && fabsf(distance - gfx->reflection.planarDist[plane]) < 0.002f)
            return plane;
    }
    //ai: GX-I168 phase 2 — no plane-0 substitution for an unmatched model.
    return -1;
}

//ai: GX-I168 phase 1 — a planar receiver must be geometrically flat enough
//    for the one-plane capture. Use the model AABB's thin-axis ratio (the
//    same 0.12 threshold the editor reports) unless the authored curved
//    approximation explicitly accepts a non-planar surface.
gX_I1 gX_RendererGFX_Planar_ModelAdmitted(
    const gX_RendererGFX_Model *model)
{
    if (!model || !model->loaded || !model->aabbValid) return 0;
    if (model->params.nonPlanarReflection) return 1;
    gX_F32 extent[3] = {
        (model->aabbMax[0] - model->aabbMin[0]) * fabsf(model->params.scale.x),
        (model->aabbMax[1] - model->aabbMin[1]) * fabsf(model->params.scale.y),
        (model->aabbMax[2] - model->aabbMin[2]) * fabsf(model->params.scale.z)
    };
    gX_F32 maxExtent = fmaxf(fmaxf(extent[0], extent[1]), extent[2]);
    gX_F32 minExtent = fminf(fminf(extent[0], extent[1]), extent[2]);
    gX_I1 admitted = maxExtent >= 0.000001f
        && (minExtent / maxExtent) <= 0.12f;
    const gX_I8 *trace = getenv("GX_T_PLANAR_ADMIT_TRACE");
    if (trace && trace[0])
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "PLANAR_ADMIT: path=%s loaded=%d aabb=%d ext=%.4f,%.4f,%.4f "
            "ratio=%.4f admitted=%d",
            model->path, model->loaded ? 1 : 0, model->aabbValid ? 1 : 0,
            extent[0], extent[1], extent[2],
            maxExtent > 0.000001f ? minExtent / maxExtent : -1.0f,
            admitted);
    return admitted;
}

//ai: GX-I168 phase 1 — a planar-flagged model is a mirror source/receiver
//    only when the gate admits it as flat. Non-admitted models still draw
//    normally and may appear in a mirror, but they do not define a plane.
static gX_I1 gfx_model_planar_plane_eligible(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model)
{
    if (!gfx || !model) return 0;
    //ai: GX-I201 — refractive/sub-opacity surfaces are forward-owned. They may
    //    appear in a capture, but they do not define or receive a planar plane.
    if (gfx_glass_post_capture(model->params.enableRefraction,
            model->params.enableBlending, model->params.blendOpacity,
            gfx->state.shaderQuality)) return 0;
    if (gfx->reflection.planarOwnerGate
        && !gX_RendererGFX_Planar_ModelAdmitted(model)) return 0;
    return 1;
}

static gX_I1 gfx_model_planar_source(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model)
{
    return model && model->params.planarReflection
        && gfx_model_planar_plane_eligible(gfx, model);
}

//ai: GX-I201 — an explicit reflection source may be fill-only: it defines an
//    auxiliary mirror view without being a forward planar receiver.
static gX_I1 gfx_model_reflection_source(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model)
{
    return model && model->params.reflectionSource
        && gfx_model_planar_plane_eligible(gfx, model);
}

//ai: GX-I168 phase 2 — diagnostic capture rejection for the no-fallback
//    witness; unset in normal runs.
static gX_I1 gfx_planar_capture_failed(gX_I32 plane)
{
    const gX_I8 *hook = getenv("GX_T_PLANAR_CAPTURE_FAIL");
    if (!hook || !hook[0]) return 0;
#ifndef GX_LEAN_RELEASE
    const gX_I8 *at = strchr((const char *)hook, '@');
    if (at) {
        gX_U64 frame = strtoull((const char *)at + 1, NULL, 10);
        if (maindata.frameCount != frame) return 0;
    }
#endif
    return atoi((const char *)hook) == plane;
}

//ai: GX-I209 P1-3 — a rejected raw mesh draw must not stamp a fresh planar
//    capture. The hook is diagnostic-only; production uses the draw result.
static gX_I1 gfx_planar_raw_rejected(gX_I32 plane)
{
#ifndef GX_LEAN_RELEASE
    const gX_I8 *hook = getenv("GX_T_PLANAR_RAW_REJECT");
    if (hook && hook[0]) {
        const gX_I8 *at = strchr((const char *)hook, '@');
        if (at) {
            gX_U64 frame = strtoull((const char *)at + 1, NULL, 10);
            if (maindata.frameCount != frame) return 0;
        }
        return atoi((const char *)hook) == plane;
    }
#endif
    (void)plane;
    return 0;
}

//ai: GX-I285 — a rejected requested planar sky quad invalidates the capture.
static gX_I1 gfx_planar_sky_reject_frame(void)
{
#ifndef GX_LEAN_RELEASE
    const gX_I8 *hook = getenv("GX_T_PLANAR_SKY_DRAW_REJECT");
    if (hook && hook[0]) {
        gX_U64 start = strtoull((const char *)hook, NULL, 10);
        const gX_I8 *sep = strchr((const char *)hook, ':');
        if (sep) {
            gX_U64 end = strtoull((const char *)sep + 1, NULL, 10);
            return maindata.frameCount >= start
                && maindata.frameCount < end;
        }
        return maindata.frameCount == start;
    }
#endif
    return 0;
}

//ai: GX-I283 — a zero-VAO mesh in the raw planar capture traversal rejects
//    the whole plane capture instead of silently publishing a partial image.
static gX_I1 gfx_planar_zero_vao_forced(gX_I32 plane)
{
#ifndef GX_LEAN_RELEASE
    const gX_I8 *hook = getenv("GX_T_PLANAR_ZERO_VAO");
    if (hook && hook[0]) {
        const gX_I8 *at = strchr((const char *)hook, '@');
        if (at) {
            gX_U64 frame = strtoull((const char *)at + 1, NULL, 10);
            if (maindata.frameCount != frame) return 0;
        }
        return atoi((const char *)hook) == plane;
    }
#endif
    (void)plane;
    return 0;
}

//ai: GX-I168 phase 2 — a capture is usable only while its color, sampleable
//    depth, extent, VP and writer generation all describe the same current
//    plane. No fallback to plane 0 and no retained partial tuple.
gX_I1 gX_RendererGFX_Planar_GetCapture(gX_RendererGFX *gfx, gX_I32 plane,
    gX_RendererGFX_PlanarCapture *out)
{
    const gX_I8 *reason = NULL;
    const gX_RendererGFX_RenderTexture *rt = (gfx && plane >= 0
        && plane < GFX_PLANAR_MAX && plane == 0)
        ? &gfx->reflection.planar
        : (gfx && plane > 0 && plane < GFX_PLANAR_MAX)
            ? &gfx->reflection.planarExtra[plane - 1] : NULL;
    if (!gfx || !out || plane < 0 || plane >= GFX_PLANAR_MAX
        || plane >= gfx->reflection.planarCount) reason = "args";
    else if (gfx_planar_capture_failed(plane)) reason = "failed";
    else if (!gfx->reflection.planarFilled[plane]) reason = "unfilled";
    else if (gfx->reflection.planarCaptureFrame[plane] != maindata.frameCount)
        reason = "stale-frame";
    else if (gfx->reflection.planarCaptureGeneration[plane]
        != gfx->reflection.planarGeneration) reason = "stale-generation";
    else if (!rt || !rt->wrapper.loadingState.loaded
        || rt->wrapper.rt.texture.id == 0) reason = "rt";
    else if (rt->wrapper.rt.texture.width == 0
        || rt->wrapper.rt.texture.height == 0
        || gfx->reflection.planarDepthTex[plane] == 0) reason = "depth";
    else if (gfx->reflection.planarDepthWidth[plane]
            != rt->wrapper.rt.texture.width
        || gfx->reflection.planarDepthHeight[plane]
            != rt->wrapper.rt.texture.height) reason = "depth-extent";
    if (reason) {
#ifndef GX_LEAN_RELEASE
        if (Draw_Env()->planarCaptureTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "PLANAR_GETCAP_FAIL: frame=%llu plane=%d reason=%s "
                "filled=%d capture_frame=%llu gen=%u/%u depth=%u "
                "dw=%u dh=%u loaded=%d tex=%u w=%u h=%u",
                (unsigned long long)maindata.frameCount, plane, reason,
                gfx ? (gX_I32)gfx->reflection.planarFilled[plane] : -1,
                gfx ? (unsigned long long)gfx->reflection.planarCaptureFrame[plane] : 0,
                gfx ? gfx->reflection.planarCaptureGeneration[plane] : 0,
                gfx ? gfx->reflection.planarGeneration : 0,
                gfx ? gfx->reflection.planarDepthTex[plane] : 0,
                gfx ? gfx->reflection.planarDepthWidth[plane] : 0,
                gfx ? gfx->reflection.planarDepthHeight[plane] : 0,
                rt ? (gX_I32)rt->wrapper.loadingState.loaded : -1,
                rt ? rt->wrapper.rt.texture.id : 0,
                rt ? rt->wrapper.rt.texture.width : 0,
                rt ? rt->wrapper.rt.texture.height : 0);
#endif
        return 0;
    }
    gX_U32 width = rt->wrapper.rt.texture.width;
    gX_U32 height = rt->wrapper.rt.texture.height;
    memset(out, 0, sizeof(*out));
    out->plane = plane;
    out->color = rt->wrapper.rt.texture;
    out->depthTex = gfx->reflection.planarDepthTex[plane];
    out->width = width;
    out->height = height;
    out->mvp = gfx->reflection.planarMvp[plane];
    out->normal = gfx->reflection.planarNormal[plane];
    out->dist = gfx->reflection.planarDist[plane];
    out->frame = gfx->reflection.planarCaptureFrame[plane];
    out->generation = gfx->reflection.planarCaptureGeneration[plane];
    return 1;
}

gX_Texture gX_RendererGFX_Planar_Texture(gX_RendererGFX *gfx, gX_I32 plane)
{
    if (!gfx || plane < 0 || plane >= gfx->reflection.planarCount
        || !gfx->reflection.planarFilled[plane]) return (gX_Texture){0};
    if (plane > 0)
        return gfx->reflection.planarExtra[plane - 1].wrapper.rt.texture;
    return gfx->reflection.planar.wrapper.rt.texture;
}

gX_Matrix gX_RendererGFX_Planar_Mvp(gX_RendererGFX *gfx, gX_I32 plane)
{
    if (!gfx || plane < 0 || plane >= gfx->reflection.planarCount
        || !gfx->reflection.planarFilled[plane]) return gX_Matrix_Identity();
    return gfx->reflection.planarMvp[plane];
}

#ifndef GX_LEAN_RELEASE
//ai: dynamic-cube reuse key — every input drawn into a face (origin, sky/sun,
//    lights, state, model transforms/materials, cookies) contributes. Reuse is
//    disabled for diagnostic hooks and for animated night-star twinkle.
//ai: GX-I349 — direct scalar mixing avoids per-byte cache-key loops.
static gX_U64 gfx_cube_hash_u32(gX_U64 hash, gX_U32 value)
{
    hash ^= (gX_U64)value;
    hash *= 1099511628211ULL;
    hash ^= hash >> 32;
    return hash;
}

static gX_U64 gfx_cube_hash_u64(gX_U64 hash, gX_U64 value)
{
    hash ^= value;
    hash *= 1099511628211ULL;
    hash ^= hash >> 32;
    return hash;
}

static gX_U64 gfx_cube_hash_f32(gX_U64 hash, gX_F32 value)
{
    gX_U32 bits = 0;
    memcpy(&bits, &value, sizeof(bits));
    return gfx_cube_hash_u32(hash, bits);
}

//ai: GX-I349 — word-wise block hashing bounds cache-hit CPU cost.
static gX_U64 gfx_cube_hash_bytes(gX_U64 hash, const void *data, size_t size)
{
    if (size == 0) return hash;
    const gX_U8 *bytes = (const gX_U8 *)data;
    size_t i = 0;
    for (; i + 32 <= size; i += 32)
    {
        gX_U64 word0 = 0, word1 = 0, word2 = 0, word3 = 0;
        memcpy(&word0, bytes + i, sizeof(word0));
        memcpy(&word1, bytes + i + 8, sizeof(word1));
        memcpy(&word2, bytes + i + 16, sizeof(word2));
        memcpy(&word3, bytes + i + 24, sizeof(word3));
        hash ^= word0;
        hash *= 1099511628211ULL;
        hash ^= hash >> 32;
        hash ^= word1;
        hash *= 1099511628211ULL;
        hash ^= hash >> 32;
        hash ^= word2;
        hash *= 1099511628211ULL;
        hash ^= hash >> 32;
        hash ^= word3;
        hash *= 1099511628211ULL;
        hash ^= hash >> 32;
    }
    for (; i + 8 <= size; i += 8)
    {
        gX_U64 word = 0;
        memcpy(&word, bytes + i, sizeof(word));
        hash ^= word;
        hash *= 1099511628211ULL;
        hash ^= hash >> 32;
    }
    if (i < size)
    {
        gX_U64 tail = 0;
        memcpy(&tail, bytes + i, size - i);
        hash ^= tail;
        hash *= 1099511628211ULL;
        hash ^= hash >> 32;
    }
    return hash;
}

static gX_U64 gfx_cube_hash_string(gX_U64 hash, const gX_I8 *text)
{
    if (!text) return gfx_cube_hash_u32(hash, 0xFFFFFFFFu);
    while (*text) {
        hash ^= (gX_U8)*text++;
        hash *= 1099511628211ULL;
    }
    return gfx_cube_hash_u32(hash, 0);
}

static gX_U64 gfx_cube_hash_texture(gX_U64 hash, const gX_Texture *texture)
{
    if (!texture) return gfx_cube_hash_u32(hash, 0);
    hash = gfx_cube_hash_u32(hash, texture->id);
    hash = gfx_cube_hash_u32(hash, (gX_U32)texture->width);
    hash = gfx_cube_hash_u32(hash, (gX_U32)texture->height);
    hash = gfx_cube_hash_u32(hash, (gX_U32)texture->mipmaps);
    hash = gfx_cube_hash_u32(hash, (gX_U32)texture->format);
    return hash;
}

//ai: GX-I349 — skip unused override slots while keeping fixed parameter ranges.
static gX_U64 gfx_cube_hash_model_params(gX_U64 hash,
    const gX_RendererGFX_Model_Parameters *params)
{
    hash = gfx_cube_hash_bytes(hash, params,
        offsetof(gX_RendererGFX_Model_Parameters, materialOverrides));
    gX_I32 overrideCount = params->materialOverrideCount;
    if (overrideCount < 0) overrideCount = 0;
    if (overrideCount > gX_GFX_MATERIAL_OVERRIDES)
        overrideCount = gX_GFX_MATERIAL_OVERRIDES;
    hash = gfx_cube_hash_u32(hash, (gX_U32)overrideCount);
    for (gX_I32 oi = 0; oi < overrideCount; oi++)
        hash = gfx_cube_hash_bytes(hash, &params->materialOverrides[oi],
            sizeof(params->materialOverrides[oi]));
    hash = gfx_cube_hash_bytes(hash,
        (const gX_U8 *)params
            + offsetof(gX_RendererGFX_Model_Parameters,
                materialOverrideCount),
        sizeof(*params)
            - offsetof(gX_RendererGFX_Model_Parameters,
                materialOverrideCount));
    return hash;
}

//ai: GX-I212 P2 — presence-based diagnostic bypass matches consumer rules.
static gX_I1 gfx_cube_env_present(const gX_I8 *name)
{
    return getenv(name) != NULL;
}

//ai: GX-I212 P2 — cheap origin/clear prefix skips full hashing on moving misses.
static gX_U64 gfx_cube_cache_quick_signature(gX_RendererGFX *gfx,
    gX_F32v3 cubePos, gX_F32 cubeSize, gX_F32v3 clearCol)
{
    gX_U64 hash = 1469598103934665603ULL;
    hash = gfx_cube_hash_f32(hash, cubePos.x);
    hash = gfx_cube_hash_f32(hash, cubePos.y);
    hash = gfx_cube_hash_f32(hash, cubePos.z);
    hash = gfx_cube_hash_f32(hash, cubeSize);
    hash = gfx_cube_hash_f32(hash, clearCol.x);
    hash = gfx_cube_hash_f32(hash, clearCol.y);
    hash = gfx_cube_hash_f32(hash, clearCol.z);
    hash = gfx_cube_hash_u32(hash, gfx->reflection.dynamicCubemap.id);
    hash = gfx_cube_hash_u32(hash, gfx->reflection.cubeFboID);
    hash = gfx_cube_hash_u32(hash, gfx->reflection.cubeDepthRbo);
    return hash ? hash : 1;
}

static gX_U64 gfx_cube_cache_signature(gX_RendererGFX *gfx,
    gX_F32v3 cubePos, gX_F32 cubeSize, gX_F32v3 clearCol)
{
    gX_U64 hash = 1469598103934665603ULL;
    hash = gfx_cube_hash_f32(hash, cubePos.x);
    hash = gfx_cube_hash_f32(hash, cubePos.y);
    hash = gfx_cube_hash_f32(hash, cubePos.z);
    hash = gfx_cube_hash_f32(hash, cubeSize);
    hash = gfx_cube_hash_f32(hash, clearCol.x);
    hash = gfx_cube_hash_f32(hash, clearCol.y);
    hash = gfx_cube_hash_f32(hash, clearCol.z);
    hash = gfx_cube_hash_u32(hash, gfx->reflection.dynamicCubemap.id);
    hash = gfx_cube_hash_u32(hash, gfx->reflection.cubeFboID);
    hash = gfx_cube_hash_u32(hash, gfx->reflection.cubeDepthRbo);
    hash = gfx_cube_hash_bytes(hash, &gfx->state, sizeof(gfx->state));
    hash = gfx_cube_hash_u32(hash, (gX_U32)gfx->shader.shader.id);
    hash = gfx_cube_hash_bytes(hash, &gfx->transparentBackground,
        sizeof(gfx->transparentBackground));
    hash = gfx_cube_hash_bytes(hash, &gfx->fog, sizeof(gfx->fog));
    hash = gfx_cube_hash_bytes(hash, &gfx->detail, sizeof(gfx->detail));
    hash = gfx_cube_hash_bytes(hash, &gfx->csm, sizeof(gfx->csm));
    hash = gfx_cube_hash_bytes(hash, &gfx->sun, sizeof(gfx->sun));
    //ai: GX-I215 — hash the admitted shadow tuple, not retained request state.
    //    A skipped producer leaves last-frame stamps/cascades/VP behind; the
    //    cube must recapture when current admission changes and stay reusable
    //    while admitted content is unchanged across frames.
    hash = gfx_cube_hash_u32(hash, gfx->shadowState.sunRequested);
    {
        gX_U64 shadowFrame = maindata.frameCount;
        gX_I1 sunCurrent = gX_RendererGFX_Shadow_FrameCurrent(
            gfx->shadowState.sunFrame, shadowFrame);
        gX_I32 sunCascades = sunCurrent ? gfx->shadowState.sunCascades : 0;
        hash = gfx_cube_hash_u32(hash, sunCurrent ? 1u : 0u);
        hash = gfx_cube_hash_u32(hash, (gX_U32)sunCascades);
        if (sunCurrent) {
            for (gX_I32 ci = 0; ci < sunCascades && ci < 4; ci++)
                hash = gfx_cube_hash_bytes(hash, &gfx->shadowState.sunVP[ci],
                    sizeof(gfx->shadowState.sunVP[ci]));
        }
        const gX_RendererGFX_Light *shadowLights =
            (const gX_RendererGFX_Light *)gfx->lights.data;
        for (gX_U32 li = 0; li < gX_GFX_MAX_POINT_SHADOW_LIGHTS; li++) {
            gX_I1 admitted = shadowLights && li < gfx->lights.amount
                && li < gX_GFX_MAX_LIGHTS
                && gfx->state.ENABLE_POINT_SHADOWS
                && gfx->lights.meta[li].USED
                && gX_RendererGFX_PointShadow_SlotAdmit(li)
                && gX_RendererGFX_Shadow_FrameCurrent(
                    gfx->shadowState.pointFrame[li], shadowFrame)
                && shadowLights[li].castShadows
                && shadowLights[li].shadowDepth.id > 0;
            hash = gfx_cube_hash_u32(hash, admitted ? 1u : 0u);
            if (admitted)
                hash = gfx_cube_hash_f32(hash, shadowLights[li].shadowFar);
        }
    }
    hash = gfx_cube_hash_f32(hash, gfx->reflection.bias);
    hash = gfx_cube_hash_u32(hash,
        (gX_U32)gfx->reflection.planarOwnerPass);
    hash = gfx_cube_hash_u32(hash,
        (gX_U32)gfx->reflection.planarOwnerGate);
    hash = gfx_cube_hash_u32(hash, (gX_U32)gfx->reflection.planarCount);
    hash = gfx_cube_hash_u32(hash, (gX_U32)gfx->ssr.normalPass);
    hash = gfx_cube_hash_u32(hash, (gX_U32)gfx->ssr.materialPass);
    hash = gfx_cube_hash_u32(hash, (gX_U32)gfx->proceduralSky.shader.id);
    hash = gfx_cube_hash_u32(hash,
        (gX_U32)gX_RendererGFX_Shader_FlatSkyActive(gfx));
    hash = gfx_cube_hash_bytes(hash, &gfx->sky.color,
        sizeof(gfx->sky.color));
    hash = gfx_cube_hash_f32(hash, gfx->sky.strength);
    hash = gfx_cube_hash_bytes(hash, &gfx->sky.visibleImageSky,
        sizeof(gfx->sky.visibleImageSky));
    hash = gfx_cube_hash_u32(hash,
        (gX_U32)gfx->sky.skybox.wrapper.loadingState.loaded);
    hash = gfx_cube_hash_texture(hash, &gfx->sky.skybox.wrapper.texture);
    hash = gfx_cube_hash_u64(hash, gfx->sky.skybox.assetGeneration);
    hash = gfx_cube_hash_f32(hash, gfx->sky.altitude);
    hash = gfx_cube_hash_f32(hash, gfx->sky.turbidity);
    hash = gfx_cube_hash_f32(hash, gfx->sky.density);
    hash = gfx_cube_hash_f32(hash, gfx->sky.hue);
    hash = gfx_cube_hash_f32(hash, gfx->sky.horizon);
    hash = gfx_cube_hash_f32(hash, gfx->sky.sunIntensity);
    hash = gfx_cube_hash_f32(hash, gfx->sky.contrast);
    hash = gfx_cube_hash_f32(hash, gfx->sky.starDensity);
    hash = gfx_cube_hash_f32(hash, gfx->sky.starBrightness);
    hash = gfx_cube_hash_f32(hash, gfx->sky.starTwinkle);
    hash = gfx_cube_hash_bytes(hash, &gfx->shadeLights,
        sizeof(gfx->shadeLights));
    hash = gfx_cube_hash_u32(hash, gfx->common.cookieAtlasTex);
    hash = gfx_cube_hash_bytes(hash, &gfx->common.cookieAtlasDirty,
        sizeof(gfx->common.cookieAtlasDirty));
    hash = gfx_cube_hash_u32(hash, gfx->common.cookieAtlasGeneration);
    hash = gfx_cube_hash_bytes(hash, gfx->common.cookieRects,
        sizeof(gfx->common.cookieRects));
    hash = gfx_cube_hash_u32(hash, gfx->common.cookieFallback.id);
    hash = gfx_cube_hash_u32(hash, gfx->common.pointShadowArray);
    hash = gfx_cube_hash_u32(hash, (gX_U32)gfx->common.pointShadowSize);
    hash = gfx_cube_hash_u32(hash, (gX_U32)gfx->common.pointShadowInited);
    hash = gfx_cube_hash_u32(hash, (gX_U32)gfx->common.pointShadowMaxLights);
    hash = gfx_cube_hash_u32(hash,
        (gX_U32)gfx->common.pointShadowPlaceholder);
    hash = gfx_cube_hash_u32(hash, gfx->lightmapSampler);
    hash = gfx_cube_hash_u32(hash, gfx->lights.amount);
    if (gfx->lights.data && gfx->lights.meta) {
        const gX_RendererGFX_Light *authored =
            (const gX_RendererGFX_Light *)gfx->lights.data;
        for (gX_U32 li = 0; li < gfx->lights.amount; li++) {
            gX_I1 used = gfx->lights.meta[li].USED ? 1 : 0;
            hash = gfx_cube_hash_u32(hash, used ? 1u : 0u);
            if (used)
                hash = gfx_cube_hash_bytes(hash, &authored[li],
                    sizeof(authored[li]));
        }
    }
    hash = gfx_cube_hash_u32(hash, gfx->textures.amount);
    if (gfx->textures.data && gfx->textures.meta) {
        for (gX_U32 ti = 0; ti < gfx->textures.amount; ti++) {
            gX_I1 used = gfx->textures.meta[ti].USED ? 1 : 0;
            hash = gfx_cube_hash_u32(hash, used ? 1u : 0u);
            if (!used) continue;
            gX_RendererGFX_Texture *texture =
                (gX_RendererGFX_Texture *)gX_Heap_SeekPtr_Index(
                    &gfx->textures, ti);
            if (!texture) continue;
            hash = gfx_cube_hash_texture(hash, &texture->wrapper.texture);
            hash = gfx_cube_hash_u64(hash,
                (gX_U64)texture->wrapper.loadingState.loaded);
            hash = gfx_cube_hash_u32(hash,
                (gX_U32)texture->wrapper.filter);
            hash = gfx_cube_hash_u32(hash, (gX_U32)texture->wrapper.wrap);
            hash = gfx_cube_hash_u64(hash, texture->assetGeneration);
        }
    }
    hash = gfx_cube_hash_u32(hash, gfx->models.amount);
    for (gX_U32 mi = 0; mi < gfx->models.amount; mi++) {
        if (!gfx->models.meta || !gfx->models.meta[mi].USED) {
            hash = gfx_cube_hash_u32(hash, 0);
            continue;
        }
        gX_RendererGFX_Model *model =
            (gX_RendererGFX_Model *)gX_Heap_SeekPtr_Index(&gfx->models, mi);
        if (!model) {
            hash = gfx_cube_hash_u32(hash, 0);
            continue;
        }
        if (model->loaded
            && !(model->params.enableReflections
                || gfx_model_planar_source(gfx, model))) {
            if (model->params.waveAmplitude > 0.001f
                || model->params.planarReflection
                || model->params.enableRefraction) return 0;
        }
        hash = gfx_cube_hash_u32(hash, 1);
        hash = gfx_cube_hash_u32(hash, mi);
        hash = gfx_cube_hash_u32(hash, model->uid);
        hash = gfx_cube_hash_bytes(hash, &model->loadAsap,
            sizeof(model->loadAsap));
        hash = gfx_cube_hash_bytes(hash, &model->loaded,
            sizeof(model->loaded));
        hash = gfx_cube_hash_bytes(hash, &model->reload,
            sizeof(model->reload));
        hash = gfx_cube_hash_bytes(hash, &model->asyncLoading,
            sizeof(model->asyncLoading));
        hash = gfx_cube_hash_u32(hash, model->asyncRequest);
        hash = gfx_cube_hash_string(hash, model->path);
        hash = gfx_cube_hash_string(hash, model->loadedPath);
        hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)model->glbData);
        if (!model->loaded) continue;
        hash = gfx_cube_hash_bytes(hash, &model->useTextures,
            sizeof(model->useTextures));
        hash = gfx_cube_hash_bytes(hash, &model->depthMode,
            sizeof(model->depthMode));
        hash = gfx_cube_hash_u32(hash, (gX_U32)model->materialFilter);
        hash = gfx_cube_hash_bytes(hash, model->textureID,
            sizeof(model->textureID));
        hash = gfx_cube_hash_bytes(hash, model->texturePurpose,
            sizeof(model->texturePurpose));
        hash = gfx_cube_hash_model_params(hash, &model->params);
        hash = gfx_cube_hash_bytes(hash, &model->model.transform,
            sizeof(model->model.transform));
        hash = gfx_cube_hash_u32(hash,
            (gX_U32)model->model.skeleton.boneCount);
        hash = gfx_cube_hash_u64(hash,
            (gX_U64)(size_t)model->model.currentPose);
        hash = gfx_cube_hash_u64(hash,
            (gX_U64)(size_t)model->model.boneMatrices);
        if (model->model.skeleton.boneCount > 0) {
            if (model->model.currentPose)
                hash = gfx_cube_hash_bytes(hash, model->model.currentPose,
                    (size_t)model->model.skeleton.boneCount
                        * sizeof(gX_Transform));
            gX_I32 uploadBones = gX_Skin_UploadBoneCount(
                model->model.skeleton.boneCount);
            const gX_RHI_Caps *caps = gX_RHI_GetCaps();
            if (caps && caps->maxBonePalette > 0
                && uploadBones > caps->maxBonePalette)
                uploadBones = caps->maxBonePalette;
            if (model->model.boneMatrices && uploadBones > 0)
                hash = gfx_cube_hash_bytes(hash, model->model.boneMatrices,
                    (size_t)uploadBones * sizeof(gX_Matrix));
        }
        hash = gfx_cube_hash_u32(hash, (gX_U32)model->model.meshCount);
        hash = gfx_cube_hash_u32(hash, (gX_U32)model->model.materialCount);
        hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)model->model.meshes);
        hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)model->model.materials);
        hash = gfx_cube_hash_u64(hash,
            (gX_U64)(size_t)model->model.meshMaterial);
        for (gX_I32 meshIndex = 0; meshIndex < model->model.meshCount;
                meshIndex++) {
            gX_Mesh *mesh = &model->model.meshes[meshIndex];
            hash = gfx_cube_hash_u32(hash, (gX_U32)mesh->vertexCount);
            hash = gfx_cube_hash_u32(hash, (gX_U32)mesh->triangleCount);
            hash = gfx_cube_hash_u32(hash, mesh->boneCount);
            hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)mesh->vertices);
            hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)mesh->texcoords);
            hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)mesh->texcoords2);
            hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)mesh->normals);
            hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)mesh->tangents);
            hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)mesh->colors);
            hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)mesh->indices);
            hash = gfx_cube_hash_u64(hash,
                (gX_U64)(size_t)mesh->boneIndices);
            hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)mesh->boneWeights);
            hash = gfx_cube_hash_u64(hash,
                (gX_U64)(size_t)mesh->animVertices);
            hash = gfx_cube_hash_u64(hash,
                (gX_U64)(size_t)mesh->animNormals);
            hash = gfx_cube_hash_u32(hash, mesh->vaoId);
            hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)mesh->vboId);
            if (model->model.meshMaterial)
                hash = gfx_cube_hash_u32(hash,
                    (gX_U32)model->model.meshMaterial[meshIndex]);
        }
        for (gX_I32 matIndex = 0; matIndex < model->model.materialCount;
                matIndex++) {
            gX_Material *material = &model->model.materials[matIndex];
            hash = gfx_cube_hash_u32(hash, (gX_U32)material->shader.id);
            hash = gfx_cube_hash_bytes(hash, material->params,
                sizeof(material->params));
            hash = gfx_cube_hash_u64(hash, (gX_U64)(size_t)material->maps);
            if (!material->maps) continue;
            for (gX_I32 mapIndex = 0;
                    mapIndex <= gX_MATERIAL_MAP_BRDF; mapIndex++) {
                gX_MaterialMap *map = &material->maps[mapIndex];
                hash = gfx_cube_hash_texture(hash, &map->texture);
                hash = gfx_cube_hash_bytes(hash, &map->color,
                    sizeof(map->color));
                hash = gfx_cube_hash_f32(hash, map->value);
            }
        }
    }
    return hash ? hash : 1;
}

//ai: GX-I212 P2 — diagnostic/oracle activation bypasses conservatively on presence.
//ai: GX-I349 — launch-time hook presence is cached once per process.
static gX_I1 gfx_cube_cache_allowed(gX_RendererGFX *gfx)
{
    static gX_I1 hookStateChecked = 0;
    static gX_I1 hookStateBlocked = 0;
    if (!gfx) return 0;
    static const gX_I8 *const diagnosticHooks[] = {
        (const gX_I8 *)"GX_CUBEMAP_FACE_DEBUG",
        (const gX_I8 *)"GX_CUBEMAP_HDR_PREFIX",
        (const gX_I8 *)"GX_CUBEMAP_HDR_CAPTURE",
        (const gX_I8 *)"GX_CUBEMAP_STATE_TRACE",
        (const gX_I8 *)"GX_DYNAMIC_ORIGIN_TRACE",
        (const gX_I8 *)"GX_CUBEMAP_TEST",
        (const gX_I8 *)"GX_T_CAPTURE_SCREEN_SPACE_LEGACY",
        (const gX_I8 *)"GX_T_CAPTURE_SCREEN_SPACE_TRACE",
        (const gX_I8 *)"GX_PROBE_COVERAGE",
        (const gX_I8 *)"GX_PROBE_COVERAGE_DIR",
        (const gX_I8 *)"GX_PROBE_PROXY_FIXTURE",
        (const gX_I8 *)"GX_PROBE_PROXY_SPLIT",
        (const gX_I8 *)"GX_PROBE_PROXY_DIAGNOSTIC",
        (const gX_I8 *)"GX_PROBE_PROXY_SKY_DIRECTION"
    };
    static const gX_I8 *const oracleHooks[] = {
        (const gX_I8 *)"GX_T_ORACLE",
        (const gX_I8 *)"GX_T_ORACLE_BOUNCE",
        (const gX_I8 *)"GX_T_ORACLEEST",
        (const gX_I8 *)"GX_T_ORACLE_GGX",
        (const gX_I8 *)"GX_T_ORACLE_GPU",
        (const gX_I8 *)"GX_T_ORACLE_GPU_BOUNCES",
        (const gX_I8 *)"GX_T_ORACLE_GPU_PREVIEW",
        (const gX_I8 *)"GX_T_ORACLE_GPU_PREVIEW_WIDTH",
        (const gX_I8 *)"GX_T_ORACLE_GPU_REFERENCE",
        (const gX_I8 *)"GX_T_ORACLE_GPU_REFERENCE_ALL",
        (const gX_I8 *)"GX_T_ORACLE_GPU_REFERENCE_BOUNCES",
        (const gX_I8 *)"GX_T_ORACLE_GPU_REFERENCE_ONLY",
        (const gX_I8 *)"GX_T_ORACLE_GPU_REFERENCE_TRACE",
        (const gX_I8 *)"GX_T_ORACLE_GPU_REFLECTION",
        (const gX_I8 *)"GX_T_ORACLE_MATTE",
        (const gX_I8 *)"GX_T_ORACLE_POINTS",
        (const gX_I8 *)"GX_T_ORACLEPATH",
        (const gX_I8 *)"GX_T_ORACLERAYS",
        (const gX_I8 *)"GX_T_ORACLESEED"
    };
    if (!hookStateChecked)
    {
        hookStateChecked = 1;
        const gX_I8 *optOut = getenv("GX_T_CUBEMAP_REUSE");
        if (optOut && optOut[0] == '0') hookStateBlocked = 1;
        if (!hookStateBlocked)
        {
            for (size_t i = 0;
                    i < sizeof(diagnosticHooks) / sizeof(diagnosticHooks[0]);
                    i++)
            {
                if (gfx_cube_env_present(diagnosticHooks[i]))
                {
                    hookStateBlocked = 1;
                    break;
                }
            }
        }
        if (!hookStateBlocked)
        {
            for (size_t i = 0;
                    i < sizeof(oracleHooks) / sizeof(oracleHooks[0]); i++)
            {
                if (gfx_cube_env_present(oracleHooks[i]))
                {
                    hookStateBlocked = 1;
                    break;
                }
            }
        }
    }
    if (hookStateBlocked) return 0;
    if (gfx->state.ENABLE_PROCEDURAL_SKY && gfx->sky.starDensity > 0.0f
        && gfx->sky.starBrightness > 0.0f && gfx->sky.starTwinkle != 0.0f) {
        gX_F32 dx = gfx->sun.dir.x, dy = gfx->sun.dir.y,
            dz = gfx->sun.dir.z;
        gX_F32 len2 = dx * dx + dy * dy + dz * dz;
        gX_F32 sunY = len2 > 1e-12f ? -dy / sqrtf(len2) : 1.0f;
        gX_F32 dayFactor = sunY * 0.55f + 0.55f;
        if (dayFactor < 0.0f) dayFactor = 0.0f;
        if (dayFactor > 1.0f) dayFactor = 1.0f;
        if (dayFactor < 0.3f) return 0;
    }
    return 1;
}
#endif

//ai: GX-I173 — preset/scene changes invalidate retained environment captures.
//    Probe-grid and dynamic-cube faces are not per-frame; a stale teapot from
//    the previous scene otherwise reappears inside the new mirror balls.
gX_I0 gX_RendererGFX_Reflection_InvalidateScene(gX_RendererGFX *gfx)
{
    if (!gfx) return;
    if (gfx->reflection.cubeFboID > 0)
        gX_RHI_FBO_Delete(gfx->reflection.cubeFboID);
    if (gfx->reflection.cubeDepthRbo > 0)
        gX_RHI_RBO_Delete(gfx->reflection.cubeDepthRbo);
    if (gfx->reflection.dynamicCubemap.id > 0)
        gX_RHI_Tex_Delete(gfx->reflection.dynamicCubemap.id);
    gfx->reflection.cubeFboID = 0;
    gfx->reflection.cubeDepthRbo = 0;
    gfx->reflection.dynamicCubemap.id = 0;
    gfx->reflection.cubeReady = false;
    gfx->reflection.cubeUpdatedThisFrame = false;
#ifndef GX_LEAN_RELEASE
    gfx->reflection.cubeCacheSignature = 0;
    gfx->reflection.cubeCacheQuick = 0;
    gfx->reflection.cubeCacheValid = 0;
#endif
    for (gX_U32 pi = 0; pi < (gX_U32)GFX_PROBE_MAX; pi++) {
        if (gfx->reflection.probes[pi].fboID > 0)
            gX_RHI_FBO_Delete(gfx->reflection.probes[pi].fboID);
        if (gfx->reflection.probes[pi].depthRbo > 0)
            gX_RHI_RBO_Delete(gfx->reflection.probes[pi].depthRbo);
        if (gfx->reflection.probes[pi].cube.id > 0)
            gX_RHI_Tex_Delete(gfx->reflection.probes[pi].cube.id);
        gfx->reflection.probes[pi].fboID = 0;
        gfx->reflection.probes[pi].depthRbo = 0;
        gfx->reflection.probes[pi].cube.id = 0;
        gfx->reflection.probes[pi].baked = false;
        gfx->reflection.probes[pi].bakedGeneration = 0;
        gfx->reflection.probes[pi].skyOnly = false;
    }
    gfx->reflection.probeCount = 0;
    gfx->reflection.probesReady = false;
    gfx->reflection.nextProbe = 0;
    gfx->reflection.filledThisFrame = false;
    gfx->reflection.probeGeneration++;
    gX_RendererGFX_Mirror_Invalidate(gfx);
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "REFLECTION_CAPTURE_RESET: frame=%llu probes=0 cube=0 generation=%u",
        (unsigned long long)maindata.frameCount,
        gfx->reflection.probeGeneration);
}

//ai: GX-I168 — release the sampleable per-plane capture depth.
gX_I0 gX_RendererGFX_Planar_DepthCleanup(gX_RendererGFX *gfx)
{
    if (!gfx) return;
    for (gX_I32 plane = 0; plane < GFX_PLANAR_MAX; plane++) {
        gX_U32 id = gfx->reflection.planarDepthTex[plane];
        if (id == 0) continue;
        if (plane == 0 && id == g_planarDepthTex) g_planarDepthTex = 0;
        gX_RHI_Tex_Delete(id);
        gfx->reflection.planarDepthTex[plane] = 0;
    }
    if (g_planarDepthTex > 0) {
        gX_RHI_Tex_Delete(g_planarDepthTex);
        g_planarDepthTex = 0;
    }
    if (gfx->reflection.planarBounceDepthTex > 0)
        gX_RHI_Tex_Delete(gfx->reflection.planarBounceDepthTex);
    gfx->reflection.planarBounceDepthTex = 0;
    gfx->reflection.planarBounceDepthWidth = 0;
    gfx->reflection.planarBounceDepthHeight = 0;
    gfx->reflection.planarBounceFrame = 0;
    for (gX_I32 plane = 0; plane < GFX_PLANAR_MAX; plane++) {
        gX_U32 id = gfx->reflection.planarCoverageDepthTex[plane];
        if (id > 0) gX_RHI_Tex_Delete(id);
        gfx->reflection.planarCoverageDepthTex[plane] = 0;
        gfx->reflection.planarDepthWidth[plane] = 0;
        gfx->reflection.planarDepthHeight[plane] = 0;
        gfx->reflection.planarCaptureFrame[plane] = 0;
        gfx->reflection.planarCaptureGeneration[plane] = 0;
        gfx->reflection.planarCoverageWidth[plane] = 0;
        gfx->reflection.planarCoverageHeight[plane] = 0;
        gfx->reflection.planarCoverageFrame[plane] = 0;
    }
    gfx->reflection.planarGeneration++;
    if (gfx->reflection.planarGeneration == 0)
        gfx->reflection.planarGeneration = 1;
}

//ai: GX-I168 — sample each filled plane's capture depth and report its range.
static gX_I0 gfx_planar_depth_stats(gX_RendererGFX *gfx)
{
#if defined(GX_GLES)
    (void)gfx;
    return;
#else
    if (!Draw_Env()->planarDepthStats) return;
    GLint previousTexture = 0;
    GLint previousActive = GL_TEXTURE0;
    glGetIntegerv(GL_ACTIVE_TEXTURE, &previousActive);
    glActiveTexture(GL_TEXTURE0);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &previousTexture);
    for (gX_I32 plane = 0; plane < gfx->reflection.planarCount; plane++) {
        gX_U32 width = gfx->reflection.planarDepthWidth[plane];
        gX_U32 height = gfx->reflection.planarDepthHeight[plane];
        if (width == 0 || height == 0) continue;
        gX_U64 count = (gX_U64)width * (gX_U64)height;
        gX_U32 texture = gfx->reflection.planarDepthTex[plane];
        if (texture == 0 || !gfx->reflection.planarFilled[plane]) continue;
        gX_F32 *pixels = (gX_F32 *)gX_Malloc((gX_U32)(count * sizeof(gX_F32)));
        if (!pixels) break;
        glBindTexture(GL_TEXTURE_2D, texture);
        glGetTexImage(GL_TEXTURE_2D, 0, GL_DEPTH_COMPONENT, GL_FLOAT, pixels);
        gX_F32 minimum = 1.0f;
        gX_F32 maximum = 0.0f;
        gX_U64 geometry = 0;
        gX_U64 finite = 0;
        for (gX_U64 index = 0; index < count; index++) {
            gX_F32 value = pixels[index];
            if (!isfinite(value)) continue;
            finite++;
            if (value < minimum) minimum = value;
            if (value > maximum) maximum = value;
            if (value < 0.999f) geometry++;
        }
        gX_U64 coverageGeometry = 0;
        gX_U64 holes = 0;
        gX_U32 coverageTexture =
            gfx->reflection.planarCoverageDepthTex[plane];
        if (coverageTexture > 0
            && gfx->reflection.planarCoverageWidth[plane] == width
            && gfx->reflection.planarCoverageHeight[plane] == height) {
            gX_F32 *coverage = (gX_F32 *)gX_Malloc(
                (gX_U32)(count * sizeof(gX_F32)));
            if (coverage) {
                glBindTexture(GL_TEXTURE_2D, coverageTexture);
                glGetTexImage(GL_TEXTURE_2D, 0, GL_DEPTH_COMPONENT,
                    GL_FLOAT, coverage);
                for (gX_U64 index = 0; index < count; index++) {
                    gX_F32 value = coverage[index];
                    if (!isfinite(value)) continue;
                    if (value < 0.999f) coverageGeometry++;
                    if (value < 0.999f && value < pixels[index] - 0.002f)
                        holes++;
                }
                gX_Free(coverage);
            }
        }
        gX_Free(pixels);
        gX_Texture color = (plane == 0)
            ? gfx->reflection.planar.wrapper.rt.texture
            : gfx->reflection.planarExtra[plane - 1].wrapper.rt.texture;
        gX_F64 colorMean[3] = {0.0, 0.0, 0.0};
        if (color.id > 0) {
            gX_F32 *rgba = (gX_F32 *)gX_Malloc(
                (gX_U32)(count * 4u * sizeof(gX_F32)));
            if (rgba) {
                glBindTexture(GL_TEXTURE_2D, color.id);
                glGetTexImage(GL_TEXTURE_2D, 0, GL_RGBA, GL_FLOAT, rgba);
                for (gX_U64 index = 0; index < count; index++) {
                    colorMean[0] += rgba[index * 4u + 0u];
                    colorMean[1] += rgba[index * 4u + 1u];
                    colorMean[2] += rgba[index * 4u + 2u];
                }
                gX_Free(rgba);
                colorMean[0] /= (gX_F64)count;
                colorMean[1] /= (gX_F64)count;
                colorMean[2] /= (gX_F64)count;
            }
        }
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "PLANAR_DEPTH_STATS: frame=%llu plane=%d tex=%u size=%ux%u "
            "min=%.6f max=%.6f geometry=%llu finite=%llu "
            "coverage_geometry=%llu holes=%llu "
            "color=%.6f,%.6f,%.6f",
            (unsigned long long)maindata.frameCount, plane, texture,
            width, height, minimum, maximum,
            (unsigned long long)geometry, (unsigned long long)finite,
            (unsigned long long)coverageGeometry, (unsigned long long)holes,
            colorMean[0], colorMean[1], colorMean[2]);
    }
    glBindTexture(GL_TEXTURE_2D, (GLuint)previousTexture);
    glActiveTexture((GLenum)previousActive);
#endif
}

//[ai: idea=GX-I364] diagnostic poison injected before nested raw planar fills.
static gX_I0 gfx_planar_raw_fill_poison(gX_RendererGFX *gfx)
{
#ifndef GX_LEAN_RELEASE
    const gX_I8 *hook = getenv("GX_T_PLANAR_RAW_POISON");
    if (!hook || !hook[0]) return;
    const gX_RendererGFX_Shader *shader = &gfx->shader;
    if (strcmp((const char *)hook, "strength0") == 0)
    {
        if (shader->locations.planarReflectionStrengthLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader,
                shader->locations.planarReflectionStrengthLoc, 0.0f);
    }
    else if (strcmp((const char *)hook, "strength1") == 0)
    {
        if (shader->locations.planarReflectionStrengthLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader,
                shader->locations.planarReflectionStrengthLoc, 1.0f);
    }
    else if (strcmp((const char *)hook, "owner") == 0)
    {
        if (shader->locations.planarOwnerGateLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.planarOwnerGateLoc, 1);
        if (shader->locations.hasPlanarOwnerMapLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.hasPlanarOwnerMapLoc, 1);
        if (shader->locations.planarOwnerIdLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.planarOwnerIdLoc, 1);
    }
    else if (strcmp((const char *)hook, "depth") == 0)
    {
        if (shader->locations.hasPlanarDepthLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.hasPlanarDepthLoc, 1);
        if (shader->locations.planarDepthMapLoc >= 0
            && gfx->bloom.hdrScene.wrapper.rt.depth.id > 0)
            gX_Shader_SetValue_TextureSlot(shader->shader,
                shader->locations.planarDepthMapLoc,
                gfx->bloom.hdrScene.wrapper.rt.depth,
                gX_GFX_TEXUNIT_PLANAR_DEPTH_MAIN);
    }
    else if (strcmp((const char *)hook, "fallback") == 0)
    {
        if (shader->locations.planarReflectionLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.planarReflectionLoc, 0);
        if (shader->locations.nonPlanarReflectionLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.nonPlanarReflectionLoc, 1);
        if (shader->locations.waveAmplitudeLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader,
                shader->locations.waveAmplitudeLoc, 0.5f);
        if (shader->locations.probeBlendBLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader,
                shader->locations.probeBlendBLoc, 0.85f);
        if (shader->locations.cubePosLoc >= 0)
            gX_Shader_SetValue_V3(shader->shader,
                shader->locations.cubePosLoc,
                (gX_F32v3){3.0f, 2.0f, -1.0f});
        if (shader->locations.cubePosBLoc >= 0)
            gX_Shader_SetValue_V3(shader->shader,
                shader->locations.cubePosBLoc,
                (gX_F32v3){-2.0f, 1.0f, 3.0f});
        if (shader->locations.cubeSizeLoc >= 0)
            gX_Shader_SetValue_V3(shader->shader,
                shader->locations.cubeSizeLoc,
                (gX_F32v3){1.0f, 1.0f, 1.0f});
        if (shader->locations.reflectionSourceLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.reflectionSourceLoc, 0);
        if (shader->locations.planarOwnerPassLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.planarOwnerPassLoc, 1);
        if (shader->locations.planarOwnerCurvedLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.planarOwnerCurvedLoc, 1);
        if (shader->locations.ssrMaterialPassLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.ssrMaterialPassLoc, 1);
        if (shader->locations.ssrNormalPassLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.ssrNormalPassLoc, 1);
        if (shader->locations.curvedNormalWeightLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.curvedNormalWeightLoc, 1);
        if (shader->locations.gX_UseSkinningLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader,
                shader->locations.gX_UseSkinningLoc, 1);
        gX_Texture envCube = gfx->sky.skybox.wrapper.texture;
        if (envCube.id == 0) envCube = gfx->ibl.dummyCubemap;
        gX_Texture staleCube = gfx->ibl.dummyCubemap;
        if (staleCube.id == 0 || staleCube.id == envCube.id)
            staleCube = gfx->reflection.dynamicCubemap;
        if (staleCube.id == 0 || staleCube.id == envCube.id)
            staleCube = gfx->sky.skybox.wrapper.texture;
        if (staleCube.id > 0 && staleCube.id != envCube.id)
        {
            if (shader->locations.cubeMapLoc >= 0)
                gX_Shader_SetValue_CubemapSlot(shader->shader,
                    shader->locations.cubeMapLoc, staleCube,
                    gX_MATERIAL_MAP_CUBEMAP);
            if (shader->locations.cubeMapBLoc >= 0)
                gX_Shader_SetValue_CubemapSlot(shader->shader,
                    shader->locations.cubeMapBLoc, staleCube,
                    gX_MATERIAL_MAP_CUBEMAP);
        }
        else
        {
            gX_RHI_Shader_Use(shader->shader.id);
            if (shader->locations.cubeMapLoc >= 0)
                gX_RHI_UniformInt(shader->locations.cubeMapLoc,
                    gX_MATERIAL_MAP_CUBEMAP);
            if (shader->locations.cubeMapBLoc >= 0)
                gX_RHI_UniformInt(shader->locations.cubeMapBLoc,
                    gX_MATERIAL_MAP_CUBEMAP);
        }
        gX_RHI_Shader_Use(shader->shader.id);
        gX_I32 skyALoc = gX_RHI_GetUniformLocation(shader->shader.id,
            (const gX_I8 *)"gXProbeSkyOnlyA");
        gX_I32 skyBLoc = gX_RHI_GetUniformLocation(shader->shader.id,
            (const gX_I8 *)"gXProbeSkyOnlyB");
        if (skyALoc >= 0) gX_RHI_UniformInt(skyALoc, 1);
        if (skyBLoc >= 0) gX_RHI_UniformInt(skyBLoc, 1);
    }
#else
    (void)gfx;
#endif
}

//[ai: idea=GX-I364] raw planar fills own their complete nested shader state.
static gX_I0 gfx_planar_raw_fill_common(gX_RendererGFX *gfx,
    const gX_RendererGFX_Model *model)
{
    const gX_RendererGFX_Shader *shader = &gfx->shader;
    if (shader->locations.planarReflectionLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.planarReflectionLoc, 1);
    if (shader->locations.nonPlanarReflectionLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.nonPlanarReflectionLoc, 0);
    if (shader->locations.planarOwnerGateLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.planarOwnerGateLoc, 0);
    if (shader->locations.hasPlanarOwnerMapLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.hasPlanarOwnerMapLoc, 0);
    if (shader->locations.planarOwnerIdLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.planarOwnerIdLoc, 0);
    if (shader->locations.planarOwnerPassLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.planarOwnerPassLoc, 0);
    if (shader->locations.planarOwnerCurvedLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.planarOwnerCurvedLoc, 0);
    if (shader->locations.ssrMaterialPassLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.ssrMaterialPassLoc, 0);
    if (shader->locations.ssrNormalPassLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.ssrNormalPassLoc, 0);
    if (shader->locations.curvedNormalWeightLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.curvedNormalWeightLoc, 0);
    if (shader->locations.gX_UseSkinningLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.gX_UseSkinningLoc, 0);
    if (shader->locations.planarReflectionStrengthLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader,
            shader->locations.planarReflectionStrengthLoc,
            model->params.planarReflectionStrength);
    if (shader->locations.hasPlanarDepthLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.hasPlanarDepthLoc, 0);
    if (shader->locations.waveAmplitudeLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader,
            shader->locations.waveAmplitudeLoc, 0.0f);
    if (shader->locations.probeBlendBLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader,
            shader->locations.probeBlendBLoc, 0.0f);
    if (shader->locations.cubePosLoc >= 0)
        gX_Shader_SetValue_V3(shader->shader,
            shader->locations.cubePosLoc, (gX_F32v3){0.0f, 0.0f, 0.0f});
    if (shader->locations.cubePosBLoc >= 0)
        gX_Shader_SetValue_V3(shader->shader,
            shader->locations.cubePosBLoc, (gX_F32v3){0.0f, 0.0f, 0.0f});
    if (shader->locations.cubeSizeLoc >= 0)
        gX_Shader_SetValue_V3(shader->shader,
            shader->locations.cubeSizeLoc, (gX_F32v3){50.0f, 12.0f, 50.0f});
    gX_Texture envCube = gfx->sky.skybox.wrapper.texture;
    if (envCube.id == 0) envCube = gfx->ibl.dummyCubemap;
    if (envCube.id > 0 && shader->locations.cubeMapLoc >= 0)
        gX_Shader_SetValue_CubemapSlot(shader->shader,
            shader->locations.cubeMapLoc, envCube, gX_GFX_TEXUNIT_SKYBOX);
    if (envCube.id > 0 && shader->locations.cubeMapBLoc >= 0)
        gX_Shader_SetValue_CubemapSlot(shader->shader,
            shader->locations.cubeMapBLoc, envCube, gX_GFX_TEXUNIT_SKYBOX);
    if (shader->locations.reflectionSourceLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.reflectionSourceLoc,
            gX_REFLECTION_SOURCE_PLANAR);
    if (shader->locations.mirrorFillLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.mirrorFillLoc, 1);
    gX_RHI_Shader_Use(shader->shader.id);
    if (shader->locations.planarDepthMapLoc >= 0)
        gX_RHI_UniformInt(shader->locations.planarDepthMapLoc,
            gX_GFX_TEXUNIT_PLANAR_DEPTH_MAIN);
    gX_RHI_Tex_BindOnUnit(0, gX_GFX_TEXUNIT_PLANAR_DEPTH_MAIN);
    gX_I32 skyALoc = gX_RHI_GetUniformLocation(shader->shader.id,
        (const gX_I8 *)"gXProbeSkyOnlyA");
    gX_I32 skyBLoc = gX_RHI_GetUniformLocation(shader->shader.id,
        (const gX_I8 *)"gXProbeSkyOnlyB");
    if (skyALoc >= 0) gX_RHI_UniformInt(skyALoc, 0);
    if (skyBLoc >= 0) gX_RHI_UniformInt(skyBLoc, 0);
}

static gX_I0 gfx_planar_raw_fill_depth(gX_RendererGFX *gfx,
    const gX_RendererGFX_PlanarCapture *capture)
{
#ifndef GX_LEAN_RELEASE
    const gX_I8 *skip = getenv("GX_T_PLANAR_RAW_NO_DEPTH");
    if (skip && skip[0] && skip[0] != '0') return;
#endif
    if (!capture || capture->depthTex == 0
        || gfx->shader.locations.planarDepthMapLoc < 0) return;
    gX_Texture depth = {0};
    depth.id = capture->depthTex;
    depth.width = (gX_I32)capture->width;
    depth.height = (gX_I32)capture->height;
    gX_Shader_SetValue_TextureSlot(gfx->shader.shader,
        gfx->shader.locations.planarDepthMapLoc, depth,
        gX_GFX_TEXUNIT_PLANAR_DEPTH_MAIN);
    if (gfx->shader.locations.hasPlanarDepthLoc >= 0)
        gX_Shader_SetValue_Int(gfx->shader.shader,
            gfx->shader.locations.hasPlanarDepthLoc, 1);
}

#ifndef GX_LEAN_RELEASE
static gX_F32 gfx_planar_raw_uniform_float(gX_RendererGFX *gfx,
    gX_I32 location)
{
    gX_F32 value = 0.0f;
    if (location < 0) return 0.0f;
    gX_RHI_GetUniformfv(gfx->shader.shader.id, location, 1, &value);
    return value;
}

static gX_I32 gfx_planar_raw_uniform_int(gX_RendererGFX *gfx,
    gX_I32 location)
{
    gX_I32 value = 0;
    if (location < 0) return 0;
    gX_RHI_GetUniformiv(gfx->shader.shader.id, location, 1, &value);
    return value;
}

static gX_U32 gfx_planar_raw_bound_texture(gX_U32 unit, gX_U32 target)
{
    gX_I32 previousActive = (gX_I32)gX_RHI_TEXTURE0;
    gX_I32 binding = 0;
    gX_I32 pname = (target == gX_RHI_TEXTURE_CUBE_MAP)
        ? (gX_I32)gX_RHI_TEXTURE_BINDING_CUBE_MAP
        : (gX_I32)gX_RHI_TEXTURE_BINDING_2D;
    gX_RHI_GetIntegerv(gX_RHI_ACTIVE_TEXTURE, &previousActive);
    gX_RHI_ActiveTexture((gX_U32)(gX_RHI_TEXTURE0 + unit));
    gX_RHI_GetIntegerv((gX_U32)pname, &binding);
    gX_RHI_ActiveTexture((gX_U32)previousActive);
    return (gX_U32)binding;
}

static gX_I0 gfx_planar_raw_fill_trace(gX_RendererGFX *gfx,
    const gX_RendererGFX_Model *model,
    const gX_RendererGFX_PlanarCapture *capture, const gX_I8 *kind,
    gX_I32 capturePlane, gX_I32 sourcePlane)
{
    if (!getenv("GX_T_PLANAR_RAW_TRACE")) return;
    const gX_RendererGFX_Shader *shader = &gfx->shader;
    gX_RHI_Shader_Use(shader->shader.id);
    gX_F32 cubePos[3] = {0.0f, 0.0f, 0.0f};
    gX_F32 cubePosB[3] = {0.0f, 0.0f, 0.0f};
    gX_F32 cubeSize[3] = {0.0f, 0.0f, 0.0f};
    if (shader->locations.cubePosLoc >= 0)
        gX_RHI_GetUniformfv(shader->shader.id,
            shader->locations.cubePosLoc, 3, cubePos);
    if (shader->locations.cubePosBLoc >= 0)
        gX_RHI_GetUniformfv(shader->shader.id,
            shader->locations.cubePosBLoc, 3, cubePosB);
    if (shader->locations.cubeSizeLoc >= 0)
        gX_RHI_GetUniformfv(shader->shader.id,
            shader->locations.cubeSizeLoc, 3, cubeSize);
    gX_I32 skyALoc = gX_RHI_GetUniformLocation(shader->shader.id,
        (const gX_I8 *)"gXProbeSkyOnlyA");
    gX_I32 skyBLoc = gX_RHI_GetUniformLocation(shader->shader.id,
        (const gX_I8 *)"gXProbeSkyOnlyB");
    gX_I32 skyA = 0;
    gX_I32 skyB = 0;
    if (skyALoc >= 0)
        gX_RHI_GetUniformiv(shader->shader.id, skyALoc, 1, &skyA);
    if (skyBLoc >= 0)
        gX_RHI_GetUniformiv(shader->shader.id, skyBLoc, 1, &skyB);
    gX_U32 missing = 0;
    if (shader->locations.planarReflectionLoc < 0) missing++;
    if (shader->locations.nonPlanarReflectionLoc < 0) missing++;
    if (shader->locations.planarOwnerGateLoc < 0) missing++;
    if (shader->locations.hasPlanarOwnerMapLoc < 0) missing++;
    if (shader->locations.planarOwnerIdLoc < 0) missing++;
    if (shader->locations.planarOwnerPassLoc < 0) missing++;
    if (shader->locations.planarOwnerCurvedLoc < 0) missing++;
    if (shader->locations.ssrMaterialPassLoc < 0) missing++;
    if (shader->locations.ssrNormalPassLoc < 0) missing++;
    if (shader->locations.curvedNormalWeightLoc < 0) missing++;
    if (shader->locations.gX_UseSkinningLoc < 0) missing++;
    if (shader->locations.planarReflectionStrengthLoc < 0) missing++;
    if (shader->locations.hasPlanarDepthLoc < 0) missing++;
    if (shader->locations.planarDepthMapLoc < 0) missing++;
    if (shader->locations.waveAmplitudeLoc < 0) missing++;
    if (shader->locations.probeBlendBLoc < 0) missing++;
    if (shader->locations.cubePosLoc < 0) missing++;
    if (shader->locations.cubePosBLoc < 0) missing++;
    if (shader->locations.cubeSizeLoc < 0) missing++;
    if (shader->locations.cubeMapLoc < 0) missing++;
    if (shader->locations.cubeMapBLoc < 0) missing++;
    if (shader->locations.reflectionSourceLoc < 0) missing++;
    if (shader->locations.mirrorFillLoc < 0) missing++;
    if (skyALoc < 0) missing++;
    if (skyBLoc < 0) missing++;
    gX_U32 depthTex = gfx_planar_raw_bound_texture(
        gX_GFX_TEXUNIT_PLANAR_DEPTH_MAIN, gX_RHI_TEXTURE_2D);
    gX_U32 cubeTex = gfx_planar_raw_bound_texture(
        gX_GFX_TEXUNIT_SKYBOX, gX_RHI_TEXTURE_CUBE_MAP);
    gX_Texture envCube = gfx->sky.skybox.wrapper.texture;
    if (envCube.id == 0) envCube = gfx->ibl.dummyCubemap;
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "PLANAR_RAW_FILL: frame=%llu kind=%s capture_plane=%d source=%d "
        "capture_plane_id=%d path=\"%s\" missing=%u strength=%.6f "
        "planar=%d nonplanar=%d owner_gate=%d owner_map=%d owner_id=%d "
        "owner_pass=%d owner_curved=%d ssr_material=%d ssr_normal=%d "
        "curved_weight=%d skinning=%d has_depth=%d depth_tex=%u depth_w=%u "
        "depth_h=%u depth_expected=%u depth_unit=%d wave=%.6f "
        "probe_blend=%.6f cube_tex=%u cube_expected=%u cube_unit=%d "
        "cube_unit_b=%d sky_a=%d sky_b=%d cube_pos=%.3f,%.3f,%.3f "
        "cube_pos_b=%.3f,%.3f,%.3f cube_size=%.3f,%.3f,%.3f "
        "reflection_source=%d mirror_fill=%d",
        (unsigned long long)maindata.frameCount, (const char *)kind,
        capturePlane, sourcePlane, capture ? capture->plane : -1,
        (const char *)model->path, missing,
        (double)gfx_planar_raw_uniform_float(gfx,
            shader->locations.planarReflectionStrengthLoc),
        gfx_planar_raw_uniform_int(gfx, shader->locations.planarReflectionLoc),
        gfx_planar_raw_uniform_int(gfx,
            shader->locations.nonPlanarReflectionLoc),
        gfx_planar_raw_uniform_int(gfx, shader->locations.planarOwnerGateLoc),
        gfx_planar_raw_uniform_int(gfx, shader->locations.hasPlanarOwnerMapLoc),
        gfx_planar_raw_uniform_int(gfx, shader->locations.planarOwnerIdLoc),
        gfx_planar_raw_uniform_int(gfx, shader->locations.planarOwnerPassLoc),
        gfx_planar_raw_uniform_int(gfx,
            shader->locations.planarOwnerCurvedLoc),
        gfx_planar_raw_uniform_int(gfx,
            shader->locations.ssrMaterialPassLoc),
        gfx_planar_raw_uniform_int(gfx, shader->locations.ssrNormalPassLoc),
        gfx_planar_raw_uniform_int(gfx,
            shader->locations.curvedNormalWeightLoc),
        gfx_planar_raw_uniform_int(gfx, shader->locations.gX_UseSkinningLoc),
        gfx_planar_raw_uniform_int(gfx, shader->locations.hasPlanarDepthLoc),
        depthTex, capture ? capture->width : 0u,
        capture ? capture->height : 0u,
        capture ? capture->depthTex : 0u,
        gfx_planar_raw_uniform_int(gfx, shader->locations.planarDepthMapLoc),
        (double)gfx_planar_raw_uniform_float(gfx,
            shader->locations.waveAmplitudeLoc),
        (double)gfx_planar_raw_uniform_float(gfx,
            shader->locations.probeBlendBLoc),
        cubeTex, envCube.id,
        gfx_planar_raw_uniform_int(gfx, shader->locations.cubeMapLoc),
        gfx_planar_raw_uniform_int(gfx, shader->locations.cubeMapBLoc),
        skyA, skyB, (double)cubePos[0], (double)cubePos[1],
        (double)cubePos[2], (double)cubePosB[0], (double)cubePosB[1],
        (double)cubePosB[2], (double)cubeSize[0], (double)cubeSize[1],
        (double)cubeSize[2],
        gfx_planar_raw_uniform_int(gfx, shader->locations.reflectionSourceLoc),
        gfx_planar_raw_uniform_int(gfx, shader->locations.mirrorFillLoc));
}

static gX_I0 gfx_planar_raw_fill_depth_table(gX_RendererGFX *gfx)
{
    if (!getenv("GX_T_PLANAR_RAW_TRACE")) return;
    for (gX_I32 plane = 0;
        plane < gfx->reflection.planarCount && plane < GFX_PLANAR_MAX;
        plane++)
    {
        gX_U32 tex = gfx->reflection.planarDepthTex[plane];
        if (tex == 0) continue;
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "PLANAR_RAW_DEPTH_TABLE: frame=%llu plane=%d tex=%u "
            "size=%ux%u",
            (unsigned long long)maindata.frameCount, plane, tex,
            gfx->reflection.planarDepthWidth[plane],
            gfx->reflection.planarDepthHeight[plane]);
    }
}

#endif

gX_I0 gX_RendererGFX_Draw_Reflections(gX_RendererGFX *gfx)
{
    const DrawEnv *env = Draw_Env();

    //opencode: PBR IBL source — generated once from the procedural sky. This
    //   must run before the dynamic scene cube so the next update can generate
    //   irradiance/prefilter from a sky-only environment.
    gX_RendererGFX_IBL_PrepareSkyCube(gfx);
    //opencode: reflection audit — freshness flags reset EVERY frame, outside
    //   the ENABLE_REFLECTIONS gate: disabling reflections mid-run left
    //   filledThisFrame true forever, so the SSR aux path sampled a stale
    //   planar RT as if fresh (same class as the v0.1.25 cubeReady note).
    //   cubeUpdatedThisFrame was declared but never written at all.
    gfx->reflection.filledThisFrame = false;
    gfx->reflection.cubeUpdatedThisFrame = false;
    //ai: ownership is per frame, not retained from the last capture. Reset it
    //    outside the capture gate so disabling planar cannot leave a stale
    //    multi-plane count that suppresses the authored SSR mask.
    gfx->reflection.planarCount = 0;
    for (gX_I32 plane = 0; plane < GFX_PLANAR_MAX; plane++)
        gfx->reflection.planarFilled[plane] = 0;
    gfx->reflection.planarBounceFilled = 0;
    gfx->reflection.planarBounceIndex = -1;
    gfx->reflection.planarBounceFrame = 0;
#if defined(GX_PROBE_COVERAGE_EXPERIMENT)
    if (gfx_probe_proxy_split_enabled() && !gfx->state.ENABLE_SSR
        && gfx->state.ENABLE_PROCEDURAL_SKY && gfx->proceduralSky.shader.id > 0)
    {
        if (!gfx->ssr.skyLut.wrapper.loadingState.loaded)
        {
            gfx->ssr.skyLut.wrapper.width = 1024;
            gfx->ssr.skyLut.wrapper.height = 512;
            gX_RendererGFX_RenderTexture_Update(&gfx->ssr.skyLut);
        }
        if (gfx->ssr.skyLut.wrapper.loadingState.loaded)
        {
            gX_RHI_Tex_Param(gfx->ssr.skyLut.wrapper.rt.texture.id,
                gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S, gX_RHI_REPEAT);
            gX_RHI_Tex_Param(gfx->ssr.skyLut.wrapper.rt.texture.id,
                gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
            const gX_I8 *directionHook = getenv("GX_PROBE_PROXY_SKY_DIRECTION");
            gX_I1 directionOnly = directionHook && strcmp((const char *)directionHook, "1") == 0;
            gX_RHI_Shader_Use(gfx->proceduralSky.shader.id);
            gX_RHI_UniformInt(gX_RHI_GetUniformLocation(gfx->proceduralSky.shader.id,
                (const gX_I8 *)"gXProbeSkyDirectionCapture"), directionOnly ? 1 : 0);
            gX_RendererGFX_Sky_DrawTo(gfx, gfx->ssr.skyLut.wrapper.rt, 1);
            gX_RHI_Shader_Use(gfx->proceduralSky.shader.id);
            gX_RHI_UniformInt(gX_RHI_GetUniformLocation(gfx->proceduralSky.shader.id,
                (const gX_I8 *)"gXProbeSkyDirectionCapture"), 0);
        }
    }
#endif
    //opencode: planar capture is independent of environment reflections and SSR.
    gX_I1 planarCaptureEnabled = gfx->state.ENABLE_PLANAR_REFLECTIONS
        || (gfx->state.ENABLE_SSR && gfx->state.ENABLE_SSR_AUXVIEW);
    if (planarCaptureEnabled)
    {
        GX_PROFILE_ZONE_BEGIN("gfx:planar_reflection");
        //ai: GX-I156 — capture owner: keep planar radiance unexposed; the
        //    forward receiver applies state.exposure once.
        gX_F32 captureSavedExposure = gfx->state.exposure;
        gX_I32 captureExposureLoc = gfx->shader.locations.exposureLoc;
        if (gfx->reflection.captureExposureEnabled) {
            gfx->state.exposure = 1.0f;
            if (captureExposureLoc >= 0)
                gX_Shader_SetValue_Float(gfx->shader.shader,
                    captureExposureLoc, 1.0f);
        }
        if (env->reflectionCaptureTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "REFLECTION_CAPTURE: frame=%llu enabled=%d saved=%.3f active=%.3f",
                (unsigned long long)maindata.frameCount,
                (gX_I32)gfx->reflection.captureExposureEnabled,
                captureSavedExposure, gfx->state.exposure);
        gfx->reflection.filledThisFrame = false;
        gX_I1 needRefl = false;
        gX_F32 planeDist = -1.0f;
        gX_F32v3 planeNormal = {0, 1, 0};
        //opencode: v0.3.4-auxview - --reflectrow forces the mirror fill as an
        //   UNCONSUMED shadow auxiliary: its content feeds SSR miss pixels,
        //   standard.frag never samples it (no model opts in)
        extern gX_MainArguments arguments;
        if (!needRefl && arguments.showcaseReflectRow
            && gfx->state.ENABLE_SSR && gfx->state.ENABLE_SSR_AUXVIEW) {
            needRefl = true;
            planeDist = 0.075f;
            planeNormal.x = 0.0f; planeNormal.y = 1.0f; planeNormal.z = 0.0f;
        }
        //opencode: two-mirror pair — collect tagged planes in tag order when
        //   the feedback RTs are ready. Runs before legacy first-match (the
        //   pair slabs carry planarReflection too); single-plane scenes keep
        //   the legacy path, byte-identical (mirrorPair defaults 0).
        gX_F32 pairDist[2] = {-1.0f, -1.0f};
        gX_F32v3 pairNormal[2] = {{0.0f, 1.0f, 0.0f}, {0.0f, 1.0f, 0.0f}};
        gX_I32 pairCount = 0;
        if (!needRefl && gfx->state.ENABLE_PLANAR_REFLECTIONS
            && gX_RendererGFX_Mirror_Active(gfx)) {
            //ai: validate exactly one loaded receiver per tag before writing
            //    the two-entry plane arrays. The old scan counted duplicate A
            //    or B slots and could write pairNormal[2]/pairDist[2].
            static gX_I1 pairTagWarning = 0;
            gX_I1 pairValid = 1;
            //ai: GX-I202 — the tagged pair is an exclusive A/B scene. An
            //    unrelated ordinary planar receiver would be displaced by the
            //    pair-only capture path, so fail closed to regular per-plane
            //    captures instead of silently dropping that mirror. Detect it
            //    in the existing tag scan to keep the lean payload in cap.
            gX_I1 pairMixed = 0;
            for (gX_I32 tag = 1; tag <= 2; tag++) {
                gX_I32 matches = 0;
                GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, pmodel) {
                    if (!pmodel->loaded) continue;
                    if (!gfx_model_planar_source(gfx, pmodel)) continue;
                    if (pmodel->params.mirrorPair == 0
                        || pmodel->params.mirrorPair > 2)
                        pairMixed = 1;
                    if (pmodel->params.mirrorPair != tag) continue;
                    matches++;
                    if (matches == 1) {
                        if (!gfx_reflection_plane_world(pmodel,
                                &pairNormal[tag - 1], &pairDist[tag - 1])) {
                            pairNormal[tag - 1].x = 0.0f;
                            pairNormal[tag - 1].y = 1.0f;
                            pairNormal[tag - 1].z = 0.0f;
                            pairDist[tag - 1] = 0.0f;
                        }
                    }
                }
                if (matches != 1) {
                    pairValid = 0;
                    break;
                }
            }
            gX_I1 pairDisabledByMix = 0;
            if (pairValid && pairMixed) {
                pairValid = 0;
                pairDisabledByMix = 1;
#ifndef GX_LEAN_RELEASE
                static gX_I1 pairMixedWarning = 0;
                if (!pairMixedWarning) {
                    gX_TraceLog_GFX(gX_LOG_WARNING,
                        "MIRROR: tagged pair requires an exclusive A/B scene; "
                        "unrelated planar receivers present, pair disabled");
                    pairMixedWarning = 1;
                }
#endif
            }
            if (pairValid) {
                pairCount = 2;
                needRefl = true;
                pairTagWarning = 0;
            } else {
                pairCount = 0;
                if (!pairDisabledByMix && !pairTagWarning) {
                    gX_TraceLog_GFX(gX_LOG_WARNING,
                        "MIRROR: pair tags require exactly one loaded A and B "
                        "receiver; tagged pair disabled");
                    pairTagWarning = 1;
                }
            }
        }
        //ai: GX-I176 C02 — validate pair history after the tagged planes are
        //    known, so a slab move/rotation or a skipped capture frame clears
        //    both sides before either view samples the other's history.
        gX_RendererGFX_Mirror_BeginFrame(gfx,
            pairCount == 2 ? pairNormal : NULL,
            pairCount == 2 ? pairDist : NULL,
            pairCount);
        //ai: group untagged planar receivers by their world plane. Up to
        //    GFX_PLANAR_MAX unique planes are captured independently; plane 0
        //    keeps the legacy target. A larger scene keeps the first six and
        //    reports the overflow instead of silently aliasing every mirror.
        gX_I32 planarOverflow = 0;
        gX_I32 planarSeen = 0;
        gX_I32 planarLimit = env->planarMax;
        if (!needRefl && pairCount != 2) {
            //ai: an explicit SSR auxiliary source owns plane 0. Untagged
            //    planar receivers are added after it, so a wall mirror cannot
            //    silently replace the source plane used by SSR.
            if (gfx->state.ENABLE_SSR && gfx->state.ENABLE_SSR_AUXVIEW) {
                GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, amodel) {
                    if (!amodel->loaded || amodel->params.mirrorPair != 0
                        || !gfx_model_reflection_source(gfx, amodel))
                        continue;
                    if (gfx->reflection.planarCount != 0) continue;
                    gX_F32v3 normal;
                    gX_F32 distance;
                    if (!gfx_reflection_plane_world(amodel, &normal, &distance)) {
                        normal.x = 0.0f; normal.y = 1.0f; normal.z = 0.0f;
                        distance = 0.0f;
                    }
                    gfx->reflection.planarNormal[0] = normal;
                    gfx->reflection.planarDist[0] = distance;
                    gfx->reflection.planarCount = 1;
                    needRefl = true;
                }
            }
            //ai: group untagged planar receivers by their world plane. Up to
            //    GFX_PLANAR_MAX total planes are captured; plane 0 may be the
            //    explicit SSR source. Rejected planes stay in a local seen
            //    list so duplicate overflow receivers do not inflate the count.
            gX_F32v3 seenNormal[16];
            gX_F32 seenDist[16];
            gX_I32 seenCount = 0;
            planarSeen = gfx->reflection.planarCount;
            for (gX_I32 plane = 0;
                plane < gfx->reflection.planarCount && plane < 16; plane++) {
                seenNormal[plane] = gfx->reflection.planarNormal[plane];
                seenDist[plane] = gfx->reflection.planarDist[plane];
                seenCount = plane + 1;
            }
            if (gfx->state.ENABLE_PLANAR_REFLECTIONS) {
                GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, pmodel) {
                    if (!pmodel->loaded || !gfx_model_planar_source(gfx, pmodel))
                        continue;
                    if (pairCount == 2 && pmodel->params.mirrorPair > 0)
                        continue;
                    gX_F32v3 normal;
                    gX_F32 distance;
                    if (!gfx_reflection_plane_world(pmodel, &normal, &distance))
                        continue;
                    gX_I1 found = 0;
                    for (gX_I32 plane = 0;
                        plane < gfx->reflection.planarCount; plane++) {
                        if (gX_F32v3_Dot(normal,
                                gfx->reflection.planarNormal[plane]) > 0.9995f
                            && fabsf(distance
                                - gfx->reflection.planarDist[plane]) < 0.002f) {
                            found = 1;
                            break;
                        }
                    }
                    if (!found) {
                        for (gX_I32 plane = 0; plane < seenCount; plane++) {
                            if (gX_F32v3_Dot(normal, seenNormal[plane]) > 0.9995f
                                && fabsf(distance - seenDist[plane]) < 0.002f) {
                                found = 1;
                                break;
                            }
                        }
                    }
                    if (found) continue;
                    planarSeen++;
                    if (seenCount < 16) {
                        seenNormal[seenCount] = normal;
                        seenDist[seenCount] = distance;
                        seenCount++;
                    }
                    if (gfx->reflection.planarCount >= planarLimit) {
                        planarOverflow = 1;
                        continue;
                    }
                    gX_I32 plane = gfx->reflection.planarCount++;
                    gfx->reflection.planarNormal[plane] = normal;
                    gfx->reflection.planarDist[plane] = distance;
                }
            }
            if (gfx->reflection.planarCount > 0) {
                needRefl = true;
                planeNormal = gfx->reflection.planarNormal[0];
                planeDist = gfx->reflection.planarDist[0];
            }
            if (planarOverflow) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "PLANAR: %d unique planes exceed the %d-plane budget; "
                    "extra receivers are not captured (no plane-0 fallback)",
                    planarSeen, planarLimit);
            }
        }
        if (needRefl && pairCount != 2
            && gfx->reflection.planarCount == 0) {
            gfx->reflection.planarCount = 1;
            gfx->reflection.planarNormal[0] = planeNormal;
            gfx->reflection.planarDist[0] = planeDist;
        }
        if (needRefl && gfx->reflection.planar.wrapper.loadingState.loaded)
        {
        //ai: the planar capture uses the mirror VP for sampling. The main
        //    frame applies Halton jitter in standard.vert; leaving it on here
        //    makes the captured image disagree with the stored unjittered
        //    mirror VP, which TAA resolves as a sub-pixel wobble. Capture
        //    unjittered (like the cubemap/probe passes) and restore before
        //    the main forward pass.
        gX_I1 planarJitterZeroed = false;
        if (gfx->shader.locations.taaJitterLoc >= 0) {
            gX_Shader_SetValue_V2(gfx->shader.shader,
                gfx->shader.locations.taaJitterLoc,
                (gX_F32v2){0.0f, 0.0f});
            planarJitterZeroed = true;
        }
        //opencode: two-mirror plane loop — one render per facing plane.
        //   pairCount==0 keeps the legacy single render (planeDist/Normal
        //   from above); interior indentation is unchanged by the wrap.
        //ai: the same loop now covers each unique untagged receiver plane.
        gX_I32 multiCount = (pairCount == 2) ? 0 : gfx->reflection.planarCount;
        gX_I32 planeRenders = (pairCount == 2) ? 2
            : (multiCount > 1 ? multiCount : 1);
        //ai: opt-in two-bounce prototype. One receiver plane gets a second
        //    target rendered from the immutable first-bounce images; see
        //    GX_PLANAR_BOUNCES. The tagged A/B feedback path stays separate.
        gX_I32 planarBounces = 1;
        {
            const gX_I8 *hook = getenv("GX_PLANAR_BOUNCES");
            if (hook && hook[0]) {
                gX_I32 requested = atoi((const char *)hook);
                if (requested >= 1 && requested <= 2) planarBounces = requested;
            }
        }
        gX_I32 bounceIndex = -1;
        if (planarBounces >= 2 && pairCount != 2 && multiCount > 1) {
            gX_I32 requested = 1;
            const gX_I8 *hook = getenv("GX_PLANAR_BOUNCE_PLANE");
            if (hook && hook[0]) requested = atoi((const char *)hook);
            if (requested < 0 || requested >= multiCount)
                requested = multiCount > 1 ? 1 : 0;
            bounceIndex = requested;
            const gX_I8 *failHook = getenv("GX_PLANAR_BOUNCE_FAIL");
            if (failHook && failHook[0] && failHook[0] != '0')
                bounceIndex = -1;
        }
        gfx->reflection.planarBounceIndex = bounceIndex;
        gX_I32 passCount = planeRenders + (bounceIndex >= 0 ? 1 : 0);
        for (gX_I32 iteration = 0; iteration < passCount; iteration++) {
            gX_I1 bouncePass = (iteration >= planeRenders);
            gX_I32 planeIndex = bouncePass ? bounceIndex : iteration;
            //ai: GX-I209 P1-3 — a rejected raw mesh draw invalidates the
            //    whole plane capture; freshness is stamped only after this.
            gX_I1 planarDrawOk = 1;
            if (pairCount == 2) {
                planeDist = pairDist[planeIndex];
                planeNormal = pairNormal[planeIndex];
                gfx->mirror.renderingPlane = planeIndex;
            } else if (multiCount > 1) {
                if (planeIndex >= multiCount) break;
                planeDist = gfx->reflection.planarDist[planeIndex];
                planeNormal = gfx->reflection.planarNormal[planeIndex];
                gfx->mirror.renderingPlane = -1;
            }
            gX_RenderTexture *planeRT = (pairCount == 2)
                ? gX_RendererGFX_Mirror_PlaneTarget(gfx, planeIndex)
                : bouncePass
                    ? &gfx->reflection.planarBounce.wrapper.rt
                    : (planeIndex > 0)
                        ? &gfx->reflection.planarExtra[planeIndex - 1].wrapper.rt
                        : &gfx->reflection.planar.wrapper.rt;
            gX_U32 captureFbo = 0;
            gX_U32 captureColorDepth = 0;
            gX_U32 coverageDepth = 0;
            gX_U32 captureRestoreFbo = 0;
            //ai: extra planes and the bounce target allocate lazily at the
            //    live render size. A failed load skips that plane.
            if (bouncePass) {
                gX_RendererGFX_RenderTexture *bounce =
                    &gfx->reflection.planarBounce;
                if (bounce->wrapper.width != (gX_U32)maindata.renderWidth
                    || bounce->wrapper.height != (gX_U32)maindata.renderHeight) {
                    gX_RendererGFX_RT_ReloadSized(bounce,
                        (gX_U32)maindata.renderWidth,
                        (gX_U32)maindata.renderHeight);
                    gX_RendererGFX_RenderTexture_Update(bounce);
                }
                if (!bounce->wrapper.loadingState.loaded) {
                    gX_RendererGFX_RenderTexture_Update(bounce);
                    if (!bounce->wrapper.loadingState.loaded) {
                        gX_TraceLog_GFX(gX_LOG_WARNING,
                            "PLANAR: bounce target unavailable");
                        continue;
                    }
                }
            } else if (planeIndex > 0 && pairCount != 2) {
                gX_RendererGFX_RenderTexture *extra =
                    &gfx->reflection.planarExtra[planeIndex - 1];
                if (extra->wrapper.width != (gX_U32)maindata.renderWidth
                    || extra->wrapper.height != (gX_U32)maindata.renderHeight) {
                    gX_RendererGFX_RT_ReloadSized(extra,
                        (gX_U32)maindata.renderWidth,
                        (gX_U32)maindata.renderHeight);
                    gX_RendererGFX_RenderTexture_Update(extra);
                }
                if (!extra->wrapper.loadingState.loaded) {
                    gX_RendererGFX_RenderTexture_Update(extra);
                    if (!extra->wrapper.loadingState.loaded) {
                        gX_TraceLog_GFX(gX_LOG_WARNING,
                            "PLANAR: plane=%d target unavailable", planeIndex);
                        continue;
                    }
                }
            }
            //ai: never advertise a zero-sized/zero-id target as a capture.
            if (planeRT->texture.id == 0 || planeRT->texture.width <= 0
                || planeRT->texture.height <= 0) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "PLANAR: plane=%d target unavailable (id=%u %dx%d)",
                    planeIndex, planeRT->texture.id,
                    planeRT->texture.width, planeRT->texture.height);
                continue;
            }
            //ai: GX-I176 C09 — the unjittered planar sky and the jitter-free
            //    mirror VP both use the scene extent; a target with another
            //    aspect would disagree even after the sky's own RT aspect.
            if ((gX_U64)planeRT->texture.width * (gX_U64)maindata.renderHeight
                != (gX_U64)planeRT->texture.height
                    * (gX_U64)maindata.renderWidth) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "PLANAR: plane=%d target aspect %dx%d != scene %dx%d",
                    planeIndex, planeRT->texture.width,
                    planeRT->texture.height, maindata.renderWidth,
                    maindata.renderHeight);
                continue;
            }
            gX_Drawing_BeginTexture(*planeRT);
            gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT | gX_RHI_DEPTH_BUFFER_BIT | gX_RHI_STENCIL_BUFFER_BIT);
            //opencode: audit — clear to the scene bg (sky.color, same as the
            //   main pass ClearBG) instead of gray: empty mirror pixels that
            //   escape the depth mask read as scene, not a brown veil.
            gX_Drawing_ClearBG(gfx->sky.color);
            gX_Drawing_ClearBG(gfx->sky.color);
            //ai: GX-I176 C06 — close the initial clear scope before the
            //    dedicated geometry target opens; the sky is nested inside it.
            gX_Drawing_EndTexture();
            {
                gX_I32 restoreFbo = 0;
                gX_RHI_GetIntegerv(gX_RHI_DRAW_FRAMEBUFFER_BINDING,
                    &restoreFbo);
                captureRestoreFbo = (gX_U32)restoreFbo;
            }

            // Mirror camera across the plane — general plane form: dot(n,x) = d
            gX_F32v3 camPos  = camera.render3D.position;
            gX_F32v3 camTgt = camera.render3D.target;
            gX_F32v3 camUp  = camera.render3D.up;
            gX_F32v3 n = planeNormal;
            gX_Camera3D mirrorCam = camera.render3D;
            gX_F32 dPos = gX_F32v3_Dot(camPos, n) - planeDist;
            gX_F32 dTgt = gX_F32v3_Dot(camTgt, n) - planeDist;
            gX_F32 dUp  = gX_F32v3_Dot(camUp, n);
            mirrorCam.position = gX_F32v3_Sub(camPos, gX_F32v3_MulScalar(n, 2.0f * dPos));
            mirrorCam.target   = gX_F32v3_Sub(camTgt, gX_F32v3_MulScalar(n, 2.0f * dTgt));
            mirrorCam.up       = gX_F32v3_Sub(camUp,  gX_F32v3_MulScalar(n, 2.0f * dUp));

            // Compute mirrored view-projection matrix for the shader
            gX_Matrix reflView = gX_Matrix_LookAt(mirrorCam.position, mirrorCam.target, mirrorCam.up);
            gX_F32 aspect = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
            gX_Matrix reflProj = gX_Matrix_Perspective(camera.render3D.fovy * gX_DEG2RAD, aspect,
                camera.frustum.near, camera.frustum.far);
            gX_Matrix reflMvp = gX_Matrix_Multiply(reflView, reflProj);
            //opencode: two-mirror — plane 0 keeps the legacy shared mvp for
            //   oracle parity; both planes store per-plane mvps for sampling.
            if (bouncePass) {
                gfx->reflection.planarBounceMvp = reflMvp;
                gfx->reflection.planarBounceNormal = planeNormal;
                gfx->reflection.planarBounceDist = planeDist;
            } else {
                if (planeIndex == 0) gfx->reflection.mvp = reflMvp;
                gX_RendererGFX_Mirror_StoreMvp(gfx, planeIndex, &reflMvp);
                gfx->reflection.planarMvp[planeIndex] = reflMvp;
                gfx->reflection.planarNormal[planeIndex] = planeNormal;
                gfx->reflection.planarDist[planeIndex] = planeDist;
                if (planeIndex == 0 || pairCount == 2) {
                    gfx->reflection.planeDist = planeDist;
                    gfx->reflection.planeNormal = planeNormal;
                }
            }
            //opencode: oracle calibration - verbatim mirror matrix + camera +
            //   frustum so an offline CPU oracle can verify the planar chain
            //   without reimplementing gxmath (row-major m0..m15, upload uses
            //   transpose=1 so the shader sees these exact rows). Periodic
            //   (every 30 frames) so the oracle can detect camera drift
            //   between startup and the capture frame.
            {
                static gX_U64 oracleLastDump = 0;
                if (maindata.frameCount - oracleLastDump >= 30) {
                    oracleLastDump = maindata.frameCount;
                    gX_Matrix m = gfx->reflection.mvp;
                    gX_TraceLog(gX_LOG_NOTICE,
                        "ORACLEDUMP f=%llu mvp=%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f "
                        "plane=%.4f n=(%.2f,%.2f,%.2f) "
                        "cam=(%.4f,%.4f,%.4f) tgt=(%.4f,%.4f,%.4f) up=(%.2f,%.2f,%.2f) fovy=%.3f near=%.4f far=%.1f size=%dx%d",
                        (unsigned long long)maindata.frameCount,
                        m.m0, m.m1, m.m2, m.m3, m.m4, m.m5, m.m6, m.m7,
                        m.m8, m.m9, m.m10, m.m11, m.m12, m.m13, m.m14, m.m15,
                        planeDist, planeNormal.x, planeNormal.y, planeNormal.z,
                        camPos.x, camPos.y, camPos.z,
                        camTgt.x, camTgt.y, camTgt.z,
                        camUp.x, camUp.y, camUp.z, camera.render3D.fovy,
                        camera.frustum.near, camera.frustum.far,
                        maindata.renderWidth, maindata.renderHeight);
                }
            }

            //opencode: v0.1.29 — REWRITTEN pass structure (single Begin3D/
            //   End3D pair). The old interleaving pushed 3D state before the
            //   sky and re-entered after it, leaving an unbalanced state-stack
            //   entry that corrupted every following pass (flat frames).
            //   Correct order:
            //     1. bind RT + clear
            //     2. sky (its own Begin/End texture cycle — ends unbound!)
            //     3. re-bind RT (Sky_DrawTo's EndTexture went to FBO 0,
            //        verified by staged readback — this unbind was THE reason
            //        models painted the screen instead of the reflection)
            //     4. ONE Begin3D(mirrorCam) + mirror-matrix upload
            //     5. models (cubemap-face pattern), flush
            //     6. End3D + EndTexture
            gX_I32 prevCullRefl = gX_RHI_BACK;
            gX_RHI_GetIntegerv(gX_RHI_CULL_FACE_MODE, &prevCullRefl);
            //opencode: v0.1.29 — mirror the PROVEN RenderEx context exactly:
            //   dedicated FBO with depth RBO + explicit draw/read buffers,
            //   color attachment = the SAME planar texture the wrapper FBO
            //   uses (legal: never bound simultaneously). The wrapper FBO
            //   served the sky fine but model draws produced zero fragments
            //   through it in every combination tested.
            //opencode: two-mirror — plane 1 renders into its own RT FBO
            //   (no shared depth-texture apparatus); plane 0 keeps the
            //   proven dedicated FBO path exactly.
            if (bouncePass) {
                //ai: GX-I176 C02 — the bounce image owns a private D24. The
                //    old pass attached planarDepthTex[bounce plane], so the
                //    second bounce overwrote the first-bounce depth that other
                //    consumers still pair with the first-bounce color.
                static gX_U32 s_bounceFbo = 0;
                static gX_U32 s_bounceColor = 0;
                static gX_U32 s_bounceDepth = 0;
                static gX_I32 s_bounceWidth = 0;
                static gX_I32 s_bounceHeight = 0;
                gX_I32 bw = (gX_I32)planeRT->texture.width;
                gX_I32 bh = (gX_I32)planeRT->texture.height;
                if (s_bounceFbo == 0 || bw != s_bounceWidth
                    || bh != s_bounceHeight) {
                    if (s_bounceFbo > 0) gX_RHI_FBO_Delete(s_bounceFbo);
                    s_bounceFbo = 0;
                    s_bounceColor = 0;
                    s_bounceDepth = 0;
                    gX_RHI_FBO_Gen(1, &s_bounceFbo);
                    gX_RHI_BindFBO(s_bounceFbo);
                    gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
                    gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
                    s_bounceWidth = bw;
                    s_bounceHeight = bh;
                }
                if (s_bounceFbo == 0) {
                    gX_TraceLog_GFX(gX_LOG_ERROR,
                        "PLANAR: bounce FBO unavailable");
                    continue;
                }
                gX_U32 depthTex = gfx->reflection.planarBounceDepthTex;
                if (depthTex == 0
                    || (gX_I32)gfx->reflection.planarBounceDepthWidth != bw
                    || (gX_I32)gfx->reflection.planarBounceDepthHeight != bh) {
                    if (depthTex > 0) gX_RHI_Tex_Delete(depthTex);
                    depthTex = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D,
                        (const gX_I8 *)"planar_bounce_depth");
                    gX_RHI_Tex_Storage2D(depthTex, gX_RHI_TEXTURE_2D, 1,
                        gX_RHI_DEPTH_COMPONENT24, (gX_U32)bw, (gX_U32)bh);
                    gX_RHI_Tex_Param(depthTex, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
                    gX_RHI_Tex_Param(depthTex, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
                    gX_RHI_Tex_Param(depthTex, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_COMPARE_MODE, gX_RHI_NONE);
                    gfx->reflection.planarBounceDepthTex = depthTex;
                    gfx->reflection.planarBounceDepthWidth = (gX_U32)bw;
                    gfx->reflection.planarBounceDepthHeight = (gX_U32)bh;
                    s_bounceDepth = 0;
                }
                gX_U32 bTex = planeRT->texture.id;
                if (bTex != 0 && (bTex != s_bounceColor
                        || depthTex != s_bounceDepth)) {
                    gX_RHI_BindFBO(s_bounceFbo);
                    gX_RHI_FBO_AttachTexture(bTex,
                        gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D);
                    gX_RHI_FBO_AttachTexture(depthTex,
                        gX_RHI_DEPTH_ATTACHMENT, gX_RHI_TEXTURE_2D);
                    s_bounceColor = bTex;
                    s_bounceDepth = depthTex;
                } else {
                    gX_RHI_BindFBO(s_bounceFbo);
                }
                captureFbo = s_bounceFbo;
                captureColorDepth = depthTex;
                gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT);
                if (getenv("GX_T_PLANAR_BOUNCE_TRACE"))
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "PLANAR_BOUNCE_DEPTH: frame=%llu plane=%d color=%u "
                        "depth=%u first=%u size=%dx%d complete=%d",
                        (unsigned long long)maindata.frameCount, planeIndex,
                        bTex, depthTex,
                        gfx->reflection.planarDepthTex[planeIndex],
                        bw, bh, gX_RHI_FBO_IsComplete() ? 1 : 0);
            } else if (planeIndex == 0) {
                //opencode: v0.1.33 — re-attach EVERY frame: the wrapper can
                //   recreate its color texture (resize/reload), orphaning a
                //   once-cached attachment. Symptom was a FROZEN reflection
                //   image that never responded to shader/material changes.
                static gX_U32 s_planarFbo = 0;
                static gX_U32 s_attachedTexId = 0;
                static gX_U32 s_planarDepthWidth = 0;
                static gX_U32 s_planarDepthHeight = 0;
                gX_U32 planarWidth = (gX_U32)maindata.renderWidth;
                gX_U32 planarHeight = (gX_U32)maindata.renderHeight;
                if (s_planarFbo == 0) {
                    gX_RHI_FBO_Gen(1, &s_planarFbo);
                    gfx->reflection.planarFbo = s_planarFbo;
                }
                if (s_planarFbo == 0) {
                    gX_TraceLog_GFX(gX_LOG_ERROR, "PLANAR: plane 0 FBO unavailable");
                    continue;
                }
                //ai: the planar colour RT is recreated on resize, so a
                //   once-allocated depth texture leaves the FBO incomplete or
                //   the SSR validity mask reading stale depth. Recreate depth
                //   with the colour attachment and force a full reattach.
                if (g_planarDepthTex == 0
                    || planarWidth != s_planarDepthWidth
                    || planarHeight != s_planarDepthHeight)
                {
                    if (g_planarDepthTex > 0) {
                        if (gfx->reflection.planarDepthTex[0] == g_planarDepthTex)
                            gfx->reflection.planarDepthTex[0] = 0;
                        gX_RHI_Tex_Delete(g_planarDepthTex);
                    }
                    g_planarDepthTex = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D, "planar_depth");
                    gX_RHI_Tex_Storage2D(g_planarDepthTex, gX_RHI_TEXTURE_2D, 1,
                        gX_RHI_DEPTH_COMPONENT24, planarWidth, planarHeight);
                    gX_RHI_Tex_Param(g_planarDepthTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
                    gX_RHI_Tex_Param(g_planarDepthTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
                    gX_RHI_Tex_Param(g_planarDepthTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_COMPARE_MODE, gX_RHI_NONE);
                    s_planarDepthWidth = planarWidth;
                    s_planarDepthHeight = planarHeight;
                    s_attachedTexId = 0;
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "PLANAR: depth resize %ux%u", planarWidth, planarHeight);
                }
                gfx->reflection.planarDepthTex[0] = g_planarDepthTex;
                gfx->reflection.planarDepthWidth[0] = planarWidth;
                gfx->reflection.planarDepthHeight[0] = planarHeight;
                captureFbo = s_planarFbo;
                captureColorDepth = g_planarDepthTex;
                gX_U32 curTex = gfx->reflection.planar.wrapper.rt.texture.id;
                if (curTex != 0 && curTex != s_attachedTexId) {
                    gX_RHI_BindFBO(s_planarFbo);
                    gX_RHI_FBO_AttachTexture(curTex, gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D);
                    //opencode: v0.3.8 - depth attached as the sampleable
                    //   texture (replaces the old RBO attachment)
                    gX_RHI_FBO_AttachTexture(g_planarDepthTex, gX_RHI_DEPTH_ATTACHMENT, gX_RHI_TEXTURE_2D);
                    s_attachedTexId = curTex;
                    gX_TraceLog_GFX(gX_LOG_NOTICE, "PLANAR: fbo=%u tex=%u complete=%d",
                        s_planarFbo, curTex, gX_RHI_FBO_IsComplete());
                } else {
                    gX_RHI_BindFBO(s_planarFbo);
                }
                //ai: GX-I176 C06 — select the dedicated FBO's draw/read buffers
                //    only after it is bound.
                gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
                //opencode: audit — the depth texture is exclusive to this
                //   FBO (the wrapper-FBO clear above never touches it): clear
                //   it here or it holds garbage and the SSR depth-validity
                //   mask reads everywhere-valid. Color is already cleared.
                gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT);
            } else {
                //ai: GX-I168 — extra planes use the same scratch FBO recipe,
                //    but each plane owns a sampleable D24 depth texture for the
                //    coverage comparison.
                static gX_U32 s_mirrorFboB = 0;
                static gX_U32 s_mirrorAttachedB = 0;
                static gX_U32 s_mirrorDepthAttachedB = 0;
                static gX_I32 s_mirrorWB = 0;
                static gX_I32 s_mirrorHB = 0;
                gX_I32 bw = (gX_I32)planeRT->texture.width;
                gX_I32 bh = (gX_I32)planeRT->texture.height;
                if (s_mirrorFboB == 0 || bw != s_mirrorWB || bh != s_mirrorHB) {
                    if (s_mirrorFboB > 0) gX_RHI_FBO_Delete(s_mirrorFboB);
                    s_mirrorFboB = 0;
                    s_mirrorAttachedB = 0;
                    s_mirrorDepthAttachedB = 0;
                    gX_RHI_FBO_Gen(1, &s_mirrorFboB);
                    gX_RHI_BindFBO(s_mirrorFboB);
                    gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
                    gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
                    s_mirrorWB = bw;
                    s_mirrorHB = bh;
                }
                if (s_mirrorFboB == 0) {
                    gX_TraceLog_GFX(gX_LOG_ERROR,
                        "PLANAR: plane=%d scratch FBO unavailable", planeIndex);
                    continue;
                }
                gX_U32 depthTex = gfx->reflection.planarDepthTex[planeIndex];
                if (depthTex == 0
                    || (gX_I32)gfx->reflection.planarDepthWidth[planeIndex] != bw
                    || (gX_I32)gfx->reflection.planarDepthHeight[planeIndex] != bh) {
                    if (depthTex > 0) gX_RHI_Tex_Delete(depthTex);
                    depthTex = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D,
                        (const gX_I8 *)"planar_depth_extra");
                    gX_RHI_Tex_Storage2D(depthTex, gX_RHI_TEXTURE_2D, 1,
                        gX_RHI_DEPTH_COMPONENT24, (gX_U32)bw, (gX_U32)bh);
                    gX_RHI_Tex_Param(depthTex, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
                    gX_RHI_Tex_Param(depthTex, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
                    gX_RHI_Tex_Param(depthTex, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_COMPARE_MODE, gX_RHI_NONE);
                    gfx->reflection.planarDepthTex[planeIndex] = depthTex;
                    gfx->reflection.planarDepthWidth[planeIndex] = (gX_U32)bw;
                    gfx->reflection.planarDepthHeight[planeIndex] = (gX_U32)bh;
                    s_mirrorDepthAttachedB = 0;
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "PLANAR_DEPTH: plane=%d tex=%u size=%dx%d",
                        planeIndex, depthTex, bw, bh);
                }
                gX_U32 bTex = planeRT->texture.id;
                if (bTex != 0 && (bTex != s_mirrorAttachedB
                        || depthTex != s_mirrorDepthAttachedB)) {
                    gX_RHI_BindFBO(s_mirrorFboB);
                    gX_RHI_FBO_AttachTexture(bTex, gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D);
                    gX_RHI_FBO_AttachTexture(depthTex, gX_RHI_DEPTH_ATTACHMENT, gX_RHI_TEXTURE_2D);
                    s_mirrorAttachedB = bTex;
                    s_mirrorDepthAttachedB = depthTex;
                    gX_TraceLog_GFX(gX_LOG_NOTICE, "MIRROR-B: fbo=%u tex=%u complete=%d",
                        s_mirrorFboB, bTex, gX_RHI_FBO_IsComplete());
                } else {
                    gX_RHI_BindFBO(s_mirrorFboB);
                }
                captureFbo = s_mirrorFboB;
                captureColorDepth = depthTex;
                gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT);
            }
            if (!gX_RHI_FBO_IsComplete()) {
                gX_TraceLog_GFX(gX_LOG_ERROR,
                    "PLANAR: plane=%d capture FBO incomplete; not marked fresh",
                    planeIndex);
                continue;
            }
            if (gfx->reflection.planarCoverageEnabled && !bouncePass
                && pairCount != 2) {
                coverageDepth =
                    gfx->reflection.planarCoverageDepthTex[planeIndex];
                gX_I32 cw = planeRT->texture.width;
                gX_I32 ch = planeRT->texture.height;
                if (coverageDepth == 0
                    || (gX_I32)gfx->reflection.planarCoverageWidth[planeIndex] != cw
                    || (gX_I32)gfx->reflection.planarCoverageHeight[planeIndex] != ch) {
                    if (coverageDepth > 0) gX_RHI_Tex_Delete(coverageDepth);
                    coverageDepth = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D,
                        (const gX_I8 *)"planar_coverage_depth");
                    gX_RHI_Tex_Storage2D(coverageDepth, gX_RHI_TEXTURE_2D, 1,
                        gX_RHI_DEPTH_COMPONENT24, (gX_U32)cw, (gX_U32)ch);
                    gX_RHI_Tex_Param(coverageDepth, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
                    gX_RHI_Tex_Param(coverageDepth, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
                    gX_RHI_Tex_Param(coverageDepth, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_COMPARE_MODE, gX_RHI_NONE);
                    gfx->reflection.planarCoverageDepthTex[planeIndex] =
                        coverageDepth;
                    gfx->reflection.planarCoverageWidth[planeIndex] = (gX_U32)cw;
                    gfx->reflection.planarCoverageHeight[planeIndex] = (gX_U32)ch;
                    gfx->reflection.planarCoverageFrame[planeIndex] = 0;
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "PLANAR_COVERAGE_DEPTH: plane=%d tex=%u size=%dx%d",
                        planeIndex, coverageDepth, cw, ch);
                }
            }
            //ai: GX-I176 C06 — the geometry scope must name the dedicated FBO
            //    actually bound, not the wrapper FBO that was only used for
            //    the initial clear and sky.
            gX_RenderTexture captureTarget = *planeRT;
            captureTarget.id = captureFbo;
            captureTarget.depth.id = captureColorDepth;
            gX_RHI_BindFBO(captureRestoreFbo);
            gX_RHI_InvalidateFBO();
            gX_Drawing_BeginTexture(captureTarget);
            //ai: GX-I176 C06 — the sky is a nested target inside the dedicated
            //    geometry scope; EndTexture must restore this FBO/viewport/
            //    projection, not unbind to the default framebuffer.
            //ai: GX-I176 C09 — the planar sky is intentionally unjittered (the
            //    mirror capture zeros TAA jitter); it uses the scene aspect
            //    checked above so geometry VP and sky agree.
            {
                const gX_I8 *legacySky = getenv("GX_T_PLANAR_SKY_LEGACY");
                gX_Camera3D *skyCam = (legacySky && legacySky[0] == '1')
                    ? &camera.render3D : &mirrorCam;
#ifndef GX_LEAN_RELEASE
                if (gfx_planar_sky_reject_frame())
                    gX_Drawing_RejectNextScreenQuad();
#endif
                gX_I1 skyAccepted = gfx_sky_draw_to_camera(gfx, *planeRT,
                    0, skyCam, 0);
                if (gfx->state.ENABLE_PROCEDURAL_SKY && !skyAccepted)
                    planarDrawOk = 0;
            }
            if (getenv("GX_T_PLANAR_SKY_EXTENT_TRACE"))
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "PLANAR_SKY_EXTENT: frame=%llu target=%dx%d render=%dx%d",
                    (unsigned long long)maindata.frameCount,
                    planeRT->texture.width, planeRT->texture.height,
                    maindata.renderWidth, maindata.renderHeight);
            gX_RHI_Viewport(0, 0, (gX_I32)planeRT->texture.width, (gX_I32)planeRT->texture.height);
            gX_Drawing_Begin3D(mirrorCam);
            //opencode: two-mirror — Begin3D resets the viewport to window
            //   size; re-assert the plane RT size (plane 0 identical values).
            gX_RHI_Viewport(0, 0, (gX_I32)planeRT->texture.width, (gX_I32)planeRT->texture.height);

            {
                //opencode: v0.1.32 — NO Shader_Update here! Its hot-reload
                //   check can swap shader->shader.id MID-PASS: uniforms uploaded
                //   before the swap land on the dead program while the draw runs
                //   on the new one — default-material shading bug. Globals were
                //   already uploaded by the update phase; only the mirror
                //   view/projection need refreshing here.
                gX_RHI_Shader_Use(gfx->shader.shader.id);
                gX_Matrix rvM = gX_Matrix_LookAt(mirrorCam.position, mirrorCam.target, mirrorCam.up);
                gX_F32 ra = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
                gX_Matrix rpM = gX_Matrix_Perspective(mirrorCam.fovy * gX_DEG2RAD, ra,
                    camera.frustum.near, camera.frustum.far);
                if (gfx->shader.locations.matViewLoc >= 0)
                    gX_RHI_UniformMatrix(gfx->shader.locations.matViewLoc, 1, 1, &rvM.m0);
                if (gfx->shader.locations.matProjectionLoc >= 0)
                    gX_RHI_UniformMatrix(gfx->shader.locations.matProjectionLoc, 1, 1, &rpM.m0);
            }
            if (coverageDepth > 0) {
                //ai: GX-I168 — coverage-only depth: include the other planar
                //    receivers, exclude the source plane. The depth shader
                //    reads matLightSpace, so point it at the mirror VP.
                gX_Matrix covView = gX_Matrix_LookAt(mirrorCam.position,
                    mirrorCam.target, mirrorCam.up);
                gX_F32 covAspect = (gX_F32)maindata.renderWidth
                    / (gX_F32)maindata.renderHeight;
                gX_Matrix covProj = gX_Matrix_Perspective(
                    mirrorCam.fovy * gX_DEG2RAD, covAspect,
                    camera.frustum.near, camera.frustum.far);
                gX_Matrix covVP = gX_Matrix_Multiply(covView, covProj);
                gX_RHI_BindFBO(captureFbo);
                gX_RHI_FBO_AttachTexture(coverageDepth,
                    gX_RHI_DEPTH_ATTACHMENT, gX_RHI_TEXTURE_2D);
                gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT);
                gX_RHI_Color_Mask(0, 0, 0, 0);
                gX_I32 covPrevFront = (gX_I32)gX_RHI_CCW;
                gX_RHI_GetIntegerv(gX_RHI_FRONT_FACE, &covPrevFront);
                const gX_I8 *covFlip = getenv("GX_T_PLANAR_COVERAGE_FLIP");
                gX_RHI_FrontFace((covFlip && covFlip[0] == '1')
                    ? gX_RHI_CW : gX_RHI_CCW);
                gX_Matrix covSavedSunVP = gfx->sun.camera.viewProjection;
                gfx->sun.camera.viewProjection = covVP;
                gX_I1 covSavedFrustum = gfx->state.ENABLE_FRUSTUM_CULLING;
                gX_I1 covSavedOcclusion = gfx->state.ENABLE_OCCLUSION_CULLING;
                gfx->state.ENABLE_FRUSTUM_CULLING = 0;
                gfx->state.ENABLE_OCCLUSION_CULLING = 0;
                gfx->reflection.planarCoverageFrame[planeIndex] = 0;
                gfx->reflection.planarCoveragePass = 1;
                gX_I32 covDrawn = 0;
                gX_I32 covSkipped = 0;
                gX_I1 covOk = 1;
                GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, cmodel) {
                    if (!cmodel->loaded) continue;
                    gX_I32 covPlane =
                        gX_RendererGFX_Planar_IndexForModel(gfx, cmodel);
                    if (!gfx_model_planar_source(gfx, cmodel)
                        || covPlane < 0 || covPlane == planeIndex) {
                        covSkipped++;
                        continue;
                    }
                    if (gfx_glass_post_capture(cmodel->params.enableRefraction,
                            cmodel->params.enableBlending,
                            cmodel->params.blendOpacity,
                            gfx->state.shaderQuality)) {
                        covSkipped++;
                        continue;
                    }
                    covDrawn++;
                    if (!gX_RendererGFX_Model_Draw(cmodel, gfx, true))
                        covOk = 0;
                }
                gfx->reflection.planarCoveragePass = 0;
                if (covOk)
                    gfx->reflection.planarCoverageFrame[planeIndex] =
                        maindata.frameCount;
                if (getenv("GX_T_PLANAR_COVERAGE_TRACE"))
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "PLANAR_COVERAGE_DRAW: frame=%llu plane=%d "
                        "fbo=%u depth=%u drawn=%d skipped=%d accepted=%d",
                        (unsigned long long)maindata.frameCount, planeIndex,
                        captureFbo, coverageDepth, covDrawn, covSkipped,
                        (gX_I32)covOk);
                gfx->state.ENABLE_FRUSTUM_CULLING = covSavedFrustum;
                gfx->state.ENABLE_OCCLUSION_CULLING = covSavedOcclusion;
                gfx->sun.camera.viewProjection = covSavedSunVP;
                gX_RHI_FrontFace((gX_U32)covPrevFront);
                gX_RHI_Color_Mask(1, 1, 1, 1);
                gX_RHI_BindFBO(captureFbo);
                gX_RHI_FBO_AttachTexture(captureColorDepth,
                    gX_RHI_DEPTH_ATTACHMENT, gX_RHI_TEXTURE_2D);
                gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT);
            }

            //opencode: v0.1.30 — break the FEEDBACK LOOP: unit 19 (reflTex)
            //   still holds the planar RT texture from the previous frame's
            //   floor draw; drawing INTO that RT while a sampler references it
            //   yields undefined content (the gray/khaki garbage seen in the
            //   RT dump) plus GL_INVALID_OPERATION.
            gX_RHI_Tex_BindOnUnit(0, gX_GFX_TEXUNIT_REFLECTION); //opencode: break feedback loop
            gX_RHI_InvalidateCaches();

            //opencode: v0.1.33 — RAW drawing through a dedicated program with
            //   ZERO raylib interference: only matrices + solid color. This
            //   isolates planar rasterization from all uniform/type-mismatch
            //   hazards (NVIDIA debug showed component-count errors from
            //   raylib_Mesh_Draw's loc-based uploads in this offscreen pass).
            //ai: keep a valid program bound while the optional planar debug
            //    program is initialized; the display/HDR path may have ended
            //    with no active program.
            gX_RHI_Shader_Use(gfx->shader.shader.id);
            {
                if (maindata.backendLoaded && !g_planarShader.loaded) {
                    gX_RendererGFX_Shader_Init(&g_planarShader,
                        GX_PATH("shader", "planar_debug.vert"),
                        GX_PATH("shader", "planar_debug.frag"));
                    g_planarShader.loadAsap = true;
                }
                if (maindata.backendLoaded && !g_planarShader.loaded) {
                    gX_RendererGFX_Shader_Load(&g_planarShader);
                    if (g_planarShader.shader.id > 0)
                        gX_GL_RawRegister(g_planarShader.shader.id);
                }
            }
            //opencode: mirror camera winding - LookAt re-orthogonalizes the
            //   reflected camera into a proper right-handed basis. The
            //   original mesh winding therefore remains CCW; changing it to
            //   CW selects the cube's interior/back faces in the mirror RT.
            //   Scoped save/set/restore around both model loops (solid +
            //   full-lit); sky already drawn above with default winding.
            gX_I32 prevFrontFace = (gX_I32)gX_RHI_CCW;
            gX_RHI_GetIntegerv(gX_RHI_FRONT_FACE, &prevFrontFace);
            gX_RHI_FrontFace(gX_RHI_CCW);
            //opencode: linear mirror fill - skip tonemap/exposure/SSAO in
            //   the RT so content is tonemapped once, in main. Scoped with
            //   the mirror front-face state (bind-then-set: model draws rebind programs).
            gX_RHI_Shader_Use(gfx->shader.shader.id);
            //opencode: lighting/specular view terms must use the mirrored camera in this pass.
            if (gfx->shader.locations.viewPosLoc >= 0)
                gX_Shader_SetValue_V3(gfx->shader.shader,
                    gfx->shader.locations.viewPosLoc, mirrorCam.position);
            if (gfx->shader.locations.cameraPositionLoc >= 0)
                gX_Shader_SetValue_V3(gfx->shader.shader,
                    gfx->shader.locations.cameraPositionLoc, mirrorCam.position);
            if (gfx->shader.locations.mirrorFillLoc >= 0)
                gX_RHI_UniformInt(gfx->shader.locations.mirrorFillLoc, 1);
            //opencode: the optional SSR normal pre-pass shares this shader and
            //   leaves ssrNormalPass=1 on its final model. Clear that sticky
            //   per-program flag before the next frame's planar fill, or the
            //   mirror RT is replaced with encoded normals.
            if (gfx->shader.locations.ssrNormalPassLoc >= 0)
                gX_RHI_UniformInt(gfx->shader.locations.ssrNormalPassLoc, 0);
            //opencode: v0.3.4-polish - full-lit mirror view by default
            //   (same lit-model pattern as the cubemap face callback), with
            //   the v0.1.33 solid-color path kept behind GX_PLANAR_DEBUG=1.
            if (getenv("GX_PLANAR_DEBUG")) {
                if (!g_planarShader.loaded || g_planarShader.shader.id == 0) {
                    gX_TraceLog_GFX(gX_LOG_WARNING, "PLANAR: shader not ready");
                } else {
                gX_U32 pid2 = g_planarShader.shader.id;
                gX_RHI_Shader_Use(pid2);
                gX_Matrix rvM = gX_Matrix_LookAt(mirrorCam.position, mirrorCam.target, mirrorCam.up);
                gX_F32 ra = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
                gX_Matrix rpM = gX_Matrix_Perspective(mirrorCam.fovy * gX_DEG2RAD, ra,
                    camera.frustum.near, camera.frustum.far);
                gX_I32 mvL = gX_RHI_GetUniformLocation(pid2, "matView");
                gX_I32 mpL = gX_RHI_GetUniformLocation(pid2, "matProjection");
                if (mvL >= 0) gX_RHI_UniformMatrix(mvL, 1, 1, &rvM.m0);
                if (mpL >= 0) gX_RHI_UniformMatrix(mpL, 1, 1, &rpM.m0);
                GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, rmodel) {
                    if (!rmodel->loaded) continue;
                    if (rmodel->params.excludeFromPlanarCapture) continue;
                    if (bouncePass) {
                        if (rmodel->params.reflectionSource) continue;
                        if (gfx_model_planar_source(gfx, rmodel)
                            && rmodel->params.mirrorPair > 0) continue;
                        if (gfx_model_planar_source(gfx, rmodel)) {
                            gX_I32 sourcePlane =
                                gX_RendererGFX_Planar_IndexForModel(gfx, rmodel);
                            if (sourcePlane == bounceIndex) continue;
                            gX_RendererGFX_PlanarCapture sourceCapture;
                            if (!gX_RendererGFX_Planar_GetCapture(gfx,
                                    sourcePlane, &sourceCapture)) continue;
                            (void)sourceCapture;
                        }
                    } else {
                        if (gfx_model_planar_source(gfx, rmodel)
                            && !gX_RendererGFX_Mirror_IsCounterpart(gfx, rmodel->params.mirrorPair)) continue;
                        if (rmodel->params.reflectionSource) continue;
                    }
                    {
                        gX_I32 ucL = gX_RHI_GetUniformLocation(pid2, "uColor");
                        if (ucL >= 0) {
                            gX_Color ec = rmodel->params.emissiveColor;
                            if (!ec.r && !ec.g && !ec.b)
                                ec = (gX_Color){230, 230, 235, 255};
                            gX_F32 uc[4] = { ec.r / 255.0f, ec.g / 255.0f,
                                             ec.b / 255.0f, 1.0f };
                            gX_RHI_UniformVec4(ucL, 1, uc);
                        }
                    }
                    gX_Matrix smat = gX_Matrix_Scale(rmodel->params.scale.x, rmodel->params.scale.y, rmodel->params.scale.z);
                    gX_Matrix rmat = gX_Matrix_RotateXYZ((gX_F32v3){
                        rmodel->params.rotation.x * gX_DEG2RAD,
                        rmodel->params.rotation.y * gX_DEG2RAD,
                        rmodel->params.rotation.z * gX_DEG2RAD});
                    gX_Matrix tmat = gX_Matrix_Translate(rmodel->params.pos.x, rmodel->params.pos.y, rmodel->params.pos.z);
                    gX_Matrix trs = gX_Matrix_Multiply(smat, rmat);
                    trs = gX_Matrix_Multiply(trs, tmat);
                    gX_I32 mmL = gX_RHI_GetUniformLocation(pid2, "gX_ModelMatrix");
                    if (mmL >= 0) gX_RHI_UniformMatrix(mmL, 1, 1, &trs.m0);
                    gX_Model m = rmodel->model;
                    for (gX_I32 mi = 0; mi < m.meshCount; mi++) {
                        if (m.meshes[mi].vaoId == 0
                            || gfx_planar_zero_vao_forced(planeIndex)) {
                            planarDrawOk = 0;
                            continue;
                        }
                        if (gfx_planar_raw_rejected(planeIndex)
                            || !gX_Raw_Mesh_Draw(m.meshes[mi]))
                            planarDrawOk = 0;
                    }
                }
                }
            } else {
                // full-lit path — mirror camera already applied to
                // gfx->shader.id by the v0.1.32 block above; draw models with
                // the standard pipeline exactly like the cubemap faces do.
                //opencode: candidate A — RAW draws. gX_Model_Draw_Parameters
                //   routes DrawEx -> raylib_Mesh_Draw DIRECTLY, bypassing the
                //   raw-program check that saves the main pass; its rlgl-stack
                //   matrix uploads stomped the mirror view/proj with 2D-ortho
                //   leftovers (trace 20115-16) so the fill rasterized nothing
                //   (sky-only RT). Raw path mirrors the solid branch; mirror
                //   + model matrices uploaded above stay intact. Material
                //   diffuse color uploaded explicitly (raylib did it).
                //ai: the raw planar fill reuses the standard program but can
                //    arrive after a display/HDR pass has unbound it. Bind it
                //    explicitly before any uniform upload or draw.
                gX_RHI_Shader_Use(gfx->shader.shader.id);
                //opencode: map flags OFF — the raw path skips Model_Draw's
                //   per-model flag uploads, leaving STALE hasAlbedoMap=1
                //   behind: albedo *= black (unbound map units) while flat
                //   ambient survives => hue-free ghosts (red-albedo probe:
                //   105 uploads, zero red px). Demo GLBs carry no textures,
                //   so forcing off loses nothing and restores albedo.
                if (gfx->shader.locations.hasAlbedoMapLoc >= 0)
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.hasAlbedoMapLoc, 0);
                if (gfx->shader.locations.hasMetalnessMapLoc >= 0)
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.hasMetalnessMapLoc, 0);
                if (gfx->shader.locations.hasNormalMapLoc >= 0)
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.hasNormalMapLoc, 0);
                if (gfx->shader.locations.hasHeightMapLoc >= 0)
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.hasHeightMapLoc, 0);
                if (gfx->shader.locations.hasRoughnessMapLoc >= 0)
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.hasRoughnessMapLoc, 0);
                if (gfx->shader.locations.hasAoMapLoc >= 0)
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.hasAoMapLoc, 0);
                if (gfx->shader.locations.hasEmissiveMapLoc >= 0)
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.hasEmissiveMapLoc, 0);
                if (gfx->shader.locations.hasGlossMapLoc >= 0)
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.hasGlossMapLoc, 0);
                //opencode: planar fill uses a raw draw path, so explicitly
                //   clear the per-model lightmap gate before its model loop.
                if (gfx->shader.locations.hasLightmapLoc >= 0) {
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.hasLightmapLoc, 0);
                }
                //opencode: mirror must WRITE (replace), not blend — the fill
                //   inherits leftover blend state, and the fragment alpha
                //   carries ssrRoughness (~0.02 for the mirror cube), so a
                //   blended fill contributes ~2% cube over 98% background
                //   (planar fidelity 0%, pale ghosts). Same save/disable/
                //   restore idiom as the Hi-Z chain below.
                gX_I1 fillPB_Blend = gX_RHI_IsEnabled(gX_RHI_BLEND);
                gX_RHI_Disable(gX_RHI_BLEND);
                gX_RendererGFX_Shader_SetCaptureScreenSpace(gfx,
                    gfx_capture_screen_space_legacy());
                //ai: clip the planar fill to the reflective side. Without this,
                //    an object crossing the plane contributes its below-plane
                //    half to the mirror as an opposite-side ghost.
                gX_I32 clipEnableLoc = gX_RHI_GetUniformLocation(
                    gfx->shader.shader.id, "gX_PlanarClipEnabled");
                gX_I32 clipPlaneLoc = gX_RHI_GetUniformLocation(
                    gfx->shader.shader.id, "gX_PlanarClip");
                if (clipEnableLoc >= 0 && clipPlaneLoc >= 0
                    && !getenv("GX_PLANAR_NO_CLIP")) {
                    gX_F32 clipPlane[4] = {planeNormal.x, planeNormal.y,
                        planeNormal.z, planeDist};
                    gX_RHI_Shader_Use(gfx->shader.shader.id);
                    gX_RHI_UniformInt(clipEnableLoc, 1);
                    gX_RHI_UniformVec4(clipPlaneLoc, 1, clipPlane);
                }
                GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, rmodel) {
                    if (!rmodel->loaded) continue;
                    if (rmodel->params.excludeFromPlanarCapture) continue;
                    if (bouncePass) {
                        if (rmodel->params.reflectionSource) continue;
                        if (gfx_model_planar_source(gfx, rmodel)
                            && rmodel->params.mirrorPair > 0) continue;
                        if (gfx_model_planar_source(gfx, rmodel)) {
                            gX_I32 sourcePlane =
                                gX_RendererGFX_Planar_IndexForModel(gfx, rmodel);
                            if (sourcePlane == bounceIndex) continue;
                            gX_RendererGFX_PlanarCapture sourceCapture;
                            if (!gX_RendererGFX_Planar_GetCapture(gfx,
                                    sourcePlane, &sourceCapture)) continue;
                            (void)sourceCapture;
                        }
                    } else {
                        if (gfx_model_planar_source(gfx, rmodel)
                            && !gX_RendererGFX_Mirror_IsCounterpart(gfx, rmodel->params.mirrorPair)) continue;
                        if (rmodel->params.reflectionSource) continue;
                    }
                    //ai: planar fill honors the model's double-sided/flip controls.
                    gX_I1 modelCullWas = gX_RHI_IsEnabled(gX_RHI_CULL_FACE);
                    gX_I32 modelCullMode = 0;
                    gX_RHI_GetIntegerv(gX_RHI_CULL_FACE_MODE, &modelCullMode);
                    if (rmodel->params.doubleSided)
                        gX_RHI_Disable(gX_RHI_CULL_FACE);
                    if (gfx->shader.locations.flipNormalsLoc >= 0)
                        gX_Shader_SetValue_Int(gfx->shader.shader,
                            gfx->shader.locations.flipNormalsLoc,
                            rmodel->params.flipNormals ? 1 : 0);
                    gX_Model md = rmodel->model;
                    gX_Material fillDefaultMat = {0};
                    static gX_MaterialMap fillDefaultMaps[12] = {0};
                    fillDefaultMat.maps = fillDefaultMaps;
                    fillDefaultMat.shader = gfx->shader.shader;
                    fillDefaultMat.maps[gX_MATERIAL_MAP_ALBEDO].color = (gX_Color){200, 200, 200, 255};
                    gX_I1 lightmapEnabled = rmodel->params.hasLightmap;
                    if (lightmapEnabled) {
                        for (gX_I32 lmi = 0; lmi < md.meshCount; lmi++) {
                            if (md.meshes[lmi].texcoords2 == NULL) {
                                lightmapEnabled = 0;
                                break;
                            }
                        }
                    }
                    gX_Model_AttachShader(&md, gfx->shader.shader);
                    //opencode: mirror raw draws bypass Model_Draw's lightmap
                    //   binding, so reproduce the explicit unit-26 setup here.
                    if (gfx->shader.locations.hasLightmapLoc >= 0)
                        gX_Shader_SetValue_Int(gfx->shader.shader,
                            gfx->shader.locations.hasLightmapLoc, 0);
                    if (gfx->shader.locations.lightmapStrengthLoc >= 0)
                        gX_Shader_SetValue_Float(gfx->shader.shader,
                            gfx->shader.locations.lightmapStrengthLoc,
                            rmodel->params.lightmapStrength);
                    if (gfx->shader.locations.lightmapScaleLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.lightmapScaleLoc,
                            rmodel->params.lightmapScale);
                    if (gfx->shader.locations.lightmapOffsetLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.lightmapOffsetLoc,
                            rmodel->params.lightmapOffset);
                    if (gfx->shader.locations.albedoMapScaleLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.albedoMapScaleLoc,
                            rmodel->params.albedoMapScale);
                    if (gfx->shader.locations.albedoMapOffsetLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.albedoMapOffsetLoc,
                            rmodel->params.albedoMapOffset);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.albedoMapFactorLoc,
                        rmodel->params.albedoMapFactor);
                    if (gfx->shader.locations.metalnessMapScaleLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.metalnessMapScaleLoc,
                            rmodel->params.metalnessMapScale);
                    if (gfx->shader.locations.metalnessMapOffsetLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.metalnessMapOffsetLoc,
                            rmodel->params.metalnessMapOffset);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.metalnessMapFactorLoc,
                        rmodel->params.metalnessMapFactor);
                    if (gfx->shader.locations.normalMapScaleLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.normalMapScaleLoc,
                            rmodel->params.normalMapScale);
                    if (gfx->shader.locations.normalMapOffsetLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.normalMapOffsetLoc,
                            rmodel->params.normalMapOffset);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.normalMapFactorLoc,
                        rmodel->params.normalMapFactor);
                    if (gfx->shader.locations.heightMapScaleLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.heightMapScaleLoc,
                            rmodel->params.heightMapScale);
                    if (gfx->shader.locations.heightMapOffsetLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.heightMapOffsetLoc,
                            rmodel->params.heightMapOffset);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.heightMapFactorLoc,
                        rmodel->params.heightMapFactor);
                    if (gfx->shader.locations.parallaxModeLoc >= 0)
                        gX_Shader_SetValue_Int(gfx->shader.shader,
                            gfx->shader.locations.parallaxModeLoc,
                            rmodel->params.parallaxMode);
                    if (gfx->shader.locations.roughnessMapScaleLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.roughnessMapScaleLoc,
                            rmodel->params.roughnessMapScale);
                    if (gfx->shader.locations.roughnessMapOffsetLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.roughnessMapOffsetLoc,
                            rmodel->params.roughnessMapOffset);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.roughnessMapFactorLoc,
                        rmodel->params.roughnessMapFactor);
                    if (gfx->shader.locations.aoMapScaleLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.aoMapScaleLoc,
                            rmodel->params.aoMapScale);
                    if (gfx->shader.locations.aoMapOffsetLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.aoMapOffsetLoc,
                            rmodel->params.aoMapOffset);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.aoMapFactorLoc,
                        rmodel->params.aoMapFactor);
                    if (gfx->shader.locations.emissiveMapScaleLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.emissiveMapScaleLoc,
                            rmodel->params.emissiveMapScale);
                    if (gfx->shader.locations.emissiveMapOffsetLoc >= 0)
                        gX_Shader_SetValue_V2(gfx->shader.shader,
                            gfx->shader.locations.emissiveMapOffsetLoc,
                            rmodel->params.emissiveMapOffset);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.emissiveMapFactorLoc,
                        rmodel->params.emissiveMapFactor);
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.enableAlphaTestLoc,
                        rmodel->params.enableAlphaTest);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.alphaCutoffLoc,
                        rmodel->params.alphaCutoff);
                    if (lightmapEnabled
                        && rmodel->params.lightmapID >= 0
                        && (gX_U32)rmodel->params.lightmapID < gfx->textures.amount
                        && gfx->textures.meta[rmodel->params.lightmapID].USED) {
                        gX_RendererGFX_Texture *lightmap = gX_Heap_SeekPtr_Index(&gfx->textures,
                            (gX_U32)rmodel->params.lightmapID);
                        if (lightmap && lightmap->wrapper.loadingState.loaded
                            && lightmap->wrapper.texture.id > 0
                            && gfx->shader.locations.lightmapMapLoc >= 0) {
                            gX_Texture_SetWrap(lightmap->wrapper.texture, gX_TEXTURE_WRAP_CLAMP);
                            gX_RHI_Tex_BindOnUnit(lightmap->wrapper.texture.id,
                                gX_GFX_TEXUNIT_LIGHTMAP);
                            gX_RHI_Shader_Use(gfx->shader.shader.id);
                            gX_RHI_UniformInt(gfx->shader.locations.lightmapMapLoc,
                                gX_GFX_TEXUNIT_LIGHTMAP);
                            if (gfx->shader.locations.hasLightmapLoc >= 0)
                                gX_RHI_UniformInt(gfx->shader.locations.hasLightmapLoc, 1);
                        }
                    }
                    //opencode: per-model shading uniforms — the raw path
                    //   skips Model_Draw's uploads, leaving STALE main-pass
                    //   values behind (emissive/metal/roughness of whatever
                    //   drew last). The mirror then shades wrong: the diag
                    //   magenta cube rendered dark olive, so planar fidelity
                    //   scored 0%. Same setters as the main path.
                    if (gfx->shader.locations.usePBRLoc >= 0)
                        gX_Shader_SetValue_Int(gfx->shader.shader,
                            gfx->shader.locations.usePBRLoc, rmodel->params.usePBR);
                    if (gfx->shader.locations.lightingModelLoc >= 0)
                        gX_Shader_SetValue_Int(gfx->shader.shader,
                            gfx->shader.locations.lightingModelLoc,
                            gX_RendererGFX_Model_LightingModel(gfx, rmodel));
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.albedoFactorLoc, rmodel->params.albedo);
                    //opencode: planar fill carries the tinted albedo too —
                    //   without it, tinted models reflect stale main-pass
                    //   colors (same helper as the main draw, incl. GX_TINT).
                    {
                        gX_Material *fillMat = NULL;
                        if (md.meshMaterial != NULL && md.materialCount > 0) {
                            gX_U32 fillMatIdx = (gX_U32)md.meshMaterial[0];
                            if (fillMatIdx < (gX_U32)md.materialCount)
                                fillMat = &md.materials[fillMatIdx];
                        }
                        if (fillMat == NULL) fillMat = &fillDefaultMat;
                        gX_Shader_SetValue_Color(gfx->shader.shader,
                            gfx->shader.locations.albedoColorLoc,
                            gX_RendererGFX_AlbedoTint_Apply(
                                fillMat->maps[gX_MATERIAL_MAP_ALBEDO].color,
                                rmodel->params.albedo,
                                rmodel->params.useTopTint
                                    ? (gX_Color){255, 255, 255, 255}
                                    : rmodel->params.albedoTint));
                    }
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.metalnessFactorLoc, rmodel->params.metalness);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.modelShininessLoc, rmodel->params.shininess);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.roughnessLoc, rmodel->params.roughness);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.emissiveFactorLoc, rmodel->params.emissiveFactor);
                    if (gfx->shader.locations.emissiveColorLoc >= 0)
                        gX_Shader_SetValue_Color(gfx->shader.shader,
                            gfx->shader.locations.emissiveColorLoc, rmodel->params.emissiveColor);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.blendOpacityLoc, 1.0f);
                    if (gfx->shader.locations.specularColorLoc >= 0)
                        gX_Shader_SetValue_V3(gfx->shader.shader,
                            gfx->shader.locations.specularColorLoc, rmodel->params.specularColor);
                    gX_Shader_SetValue_Float(gfx->shader.shader,
                        gfx->shader.locations.aoLoc, rmodel->params.ao);
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.planarReflectionLoc, 0);
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.enableRefractionLoc, 0);
                    if (gfx->shader.locations.nonPlanarReflectionLoc >= 0)
                        gX_Shader_SetValue_Int(gfx->shader.shader,
                            gfx->shader.locations.nonPlanarReflectionLoc, 0);
                    gX_Shader_SetValue_Int(gfx->shader.shader,
                        gfx->shader.locations.enableReflectionsLoc,
                        rmodel->params.enableReflections && gfx->state.ENABLE_REFLECTIONS);
                    //opencode: two-mirror counterpart — the facing slab draws
                    //   in the other plane's view sampling its history bounce
                    //   (last frame) with that history's MVP. Full-lit fill
                    //   only; the solid debug path keeps flat colors.
                    if (gX_RendererGFX_Mirror_IsCounterpart(gfx, rmodel->params.mirrorPair)) {
                        gX_I32 other = (rmodel->params.mirrorPair == 1) ? 1 : 0;
                        const gX_I8 *swapHook = getenv(
                            "GX_T_MIRROR_HISTORY_SWAP");
                        if (swapHook && swapHook[0] == '1') other = 1 - other;
                        gX_Texture histTex =
                            gX_RendererGFX_Mirror_HistTex(gfx, other);
                        if (gfx->shader.locations.planarReflectionLoc >= 0)
                            gX_Shader_SetValue_Int(gfx->shader.shader,
                                gfx->shader.locations.planarReflectionLoc, 1);
                        gfx_planar_raw_fill_poison(gfx);
                        gfx_planar_raw_fill_common(gfx, rmodel);
                        //opencode: the plane-membership gate (standard.frag)
                        //   tests the slab's own plane — the raw fill never
                        //   uploads it, so without this the sample always
                        //   falls back to the cubemap and the loop silently
                        //   measures nothing (energy arms identical).
                        gX_F32v3 counterpartNormal = rmodel->params.reflectionNormal;
                        gX_F32 counterpartDistance = rmodel->params.reflectionPlaneHeight;
                        if (!gfx_reflection_plane_world(rmodel,
                                &counterpartNormal, &counterpartDistance)) {
                            counterpartNormal = (gX_F32v3){0.0f, 1.0f, 0.0f};
                            counterpartDistance = 0.0f;
                        }
                        if (gfx->shader.locations.reflectionPlaneNormalLoc >= 0)
                            gX_Shader_SetValue_V3(gfx->shader.shader,
                                gfx->shader.locations.reflectionPlaneNormalLoc,
                                counterpartNormal);
                        if (gfx->shader.locations.reflectionPlaneHeightLoc >= 0)
                            gX_Shader_SetValue_Float(gfx->shader.shader,
                                gfx->shader.locations.reflectionPlaneHeightLoc,
                                counterpartDistance);
                        if (gfx->shader.locations.reflTexLoc >= 0)
                            gX_Shader_SetValue_TextureSlot(gfx->shader.shader,
                                gfx->shader.locations.reflTexLoc,
                                histTex,
                                gX_GFX_TEXUNIT_REFLECTION);
                        if (gfx->shader.locations.reflMVPLoc >= 0)
                            gX_Shader_SetValue_Matrix(gfx->shader.shader,
                                gfx->shader.locations.reflMVPLoc,
                                gX_RendererGFX_Mirror_HistMvp(gfx, other));
                        if (getenv("GX_T_MIRROR_HISTORY_TRACE"))
                            gX_TraceLog_GFX(gX_LOG_NOTICE,
                                "MIRROR_HISTORY: frame=%llu capture=%d "
                                "model=%d other=%d tex=%u",
                                (unsigned long long)maindata.frameCount,
                                planeIndex, rmodel->params.mirrorPair, other,
                                histTex.id);
#ifndef GX_LEAN_RELEASE
                        gfx_planar_raw_fill_trace(gfx, rmodel, NULL,
                            (const gX_I8 *)"pair", planeIndex, other);
#endif
                    }
                    //ai: bounce pass includes other planar receivers and
                    //    binds their immutable first-bounce target. The
                    //    receiving plane itself is excluded above.
                    if (bouncePass && gfx_model_planar_source(gfx, rmodel)
                        && rmodel->params.mirrorPair == 0) {
                        gX_I32 sourcePlane =
                            gX_RendererGFX_Planar_IndexForModel(gfx, rmodel);
                        gX_RendererGFX_PlanarCapture sourceCapture;
                        if (sourcePlane != bounceIndex
                            && gX_RendererGFX_Planar_GetCapture(gfx,
                                sourcePlane, &sourceCapture)) {
                            gX_F32v3 sourceNormal =
                                rmodel->params.reflectionNormal;
                            gX_F32 sourceDistance =
                                rmodel->params.reflectionPlaneHeight;
                            if (!gfx_reflection_plane_world(rmodel,
                                    &sourceNormal, &sourceDistance)) {
                                sourceNormal = (gX_F32v3){0.0f, 1.0f, 0.0f};
                                sourceDistance = 0.0f;
                            }
                            if (gfx->shader.locations.planarReflectionLoc >= 0)
                                gX_Shader_SetValue_Int(gfx->shader.shader,
                                    gfx->shader.locations.planarReflectionLoc, 1);
                            gfx_planar_raw_fill_poison(gfx);
                            gfx_planar_raw_fill_common(gfx, rmodel);
                            gfx_planar_raw_fill_depth(gfx, &sourceCapture);
                            if (gfx->shader.locations.reflectionPlaneNormalLoc >= 0)
                                gX_Shader_SetValue_V3(gfx->shader.shader,
                                    gfx->shader.locations.reflectionPlaneNormalLoc,
                                    sourceNormal);
                            if (gfx->shader.locations.reflectionPlaneHeightLoc >= 0)
                                gX_Shader_SetValue_Float(gfx->shader.shader,
                                    gfx->shader.locations.reflectionPlaneHeightLoc,
                                    sourceDistance);
                            if (gfx->shader.locations.nonPlanarReflectionLoc >= 0)
                                gX_Shader_SetValue_Int(gfx->shader.shader,
                                    gfx->shader.locations.nonPlanarReflectionLoc, 0);
                            if (gfx->shader.locations.reflTexLoc >= 0)
                                gX_Shader_SetValue_TextureSlot(gfx->shader.shader,
                                    gfx->shader.locations.reflTexLoc,
                                    sourceCapture.color,
                                    gX_GFX_TEXUNIT_REFLECTION);
                            if (gfx->shader.locations.reflMVPLoc >= 0)
                                gX_Shader_SetValue_Matrix(gfx->shader.shader,
                                    gfx->shader.locations.reflMVPLoc,
                                    sourceCapture.mvp);
#ifndef GX_LEAN_RELEASE
                            gfx_planar_raw_fill_trace(gfx, rmodel,
                                &sourceCapture, (const gX_I8 *)"bounce",
                                planeIndex, sourcePlane);
#endif
                        }
                    }
                    gX_Matrix smat = gX_Matrix_Scale(rmodel->params.scale.x, rmodel->params.scale.y, rmodel->params.scale.z);
                    gX_Matrix rmat = gX_Matrix_RotateXYZ((gX_F32v3){
                        rmodel->params.rotation.x * gX_DEG2RAD,
                        rmodel->params.rotation.y * gX_DEG2RAD,
                        rmodel->params.rotation.z * gX_DEG2RAD});
                    gX_Matrix tmat = gX_Matrix_Translate(rmodel->params.pos.x, rmodel->params.pos.y, rmodel->params.pos.z);
                    gX_Matrix trs = gX_Matrix_Multiply(smat, rmat);
                    trs = gX_Matrix_Multiply(trs, tmat);
                    //opencode: standard.vert positions planar-fill models through gX_ModelMatrix.
                    if (gfx->shader.locations.gX_ModelMatrixLoc >= 0)
                        gX_Shader_SetValue_Matrix(gfx->shader.shader,
                            gfx->shader.locations.gX_ModelMatrixLoc, trs);
                    //opencode: per-mesh diffuse color (raylib_Mesh_Draw did
                    //   this per mesh-material; one upload per model tinted
                    //   multi-material models monochrome).
                    for (gX_I32 mi = 0; mi < md.meshCount; mi++) {
                        if (md.meshes[mi].vaoId == 0
                            || gfx_planar_zero_vao_forced(planeIndex)) {
                            planarDrawOk = 0;
                            continue;
                        }
                        //opencode: per-mesh file base color (also the base
                        //   for the sidecar surface override below).
                        gX_Color dc = (gX_Color){200, 200, 200, 255};
                        if (md.materialCount > 0 && md.meshMaterial != NULL) {
                            gX_U32 dcIdx = (gX_U32)md.meshMaterial[mi];
                            if (dcIdx >= (gX_U32)md.materialCount) dcIdx = 0;
                            if (md.materials[dcIdx].maps)
                                dc = md.materials[dcIdx].maps[gX_MATERIAL_MAP_ALBEDO].color;
                        }
                        gX_Material *meshMat = &fillDefaultMat;
                        if (md.materialCount > 0 && md.meshMaterial != NULL) {
                            gX_U32 meshMaterialIndex = (gX_U32)md.meshMaterial[mi];
                            if (meshMaterialIndex < (gX_U32)md.materialCount)
                                meshMat = &md.materials[meshMaterialIndex];
                        }
                        gX_Shader_SetValue_Color(gfx->shader.shader,
                            gfx->shader.locations.albedoColorLoc,
                            gX_RendererGFX_AlbedoTint_Apply(dc,
                                rmodel->params.albedo,
                                rmodel->params.useTopTint
                                    ? (gX_Color){255, 255, 255, 255}
                                    : rmodel->params.albedoTint));
                        if (meshMat->maps)
                            gX_Shader_SetValue_Color(gfx->shader.shader,
                                gfx->shader.locations.metalnessColorLoc,
                                meshMat->maps[gX_MATERIAL_MAP_METALNESS].color);
                        if (md.materialCount > 0 && md.meshMaterial != NULL
                            && gfx->shader.shader.locs != NULL
                            && gfx->shader.shader.locs[12] >= 0) {
                            gX_Shader_SetValue_Color(gfx->shader.shader,
                                gfx->shader.shader.locs[12], dc);
                        }
                        gX_RendererGFX_Model_MeshSurface(rmodel, gfx->shader.shader,
                            dc, gfx->shader.locations.albedoColorLoc,
                            gfx->shader.locations.roughnessLoc,
                            gfx->shader.locations.metalnessFactorLoc, mi,
                            NULL, NULL, NULL);
                        gX_RendererGFX_Model_MeshEmissive(rmodel, gfx->shader.shader,
                            gfx->shader.locations.emissiveFactorLoc,
                            gfx->shader.locations.emissiveColorLoc, mi);
                        gfx_planar_capture_mesh_maps(gfx, rmodel, meshMat, mi);
                        if (gfx_planar_raw_rejected(planeIndex)
                            || !gX_Raw_Mesh_Draw(md.meshes[mi]))
                            planarDrawOk = 0;
                    }
                    if (rmodel->params.doubleSided) {
                        if (modelCullWas) {
                            gX_RHI_Enable(gX_RHI_CULL_FACE);
                            gX_RHI_Cull_Mode((gX_U32)modelCullMode);
                        } else {
                            gX_RHI_Disable(gX_RHI_CULL_FACE);
                        }
                    }
                }
                gX_RendererGFX_Shader_SetCaptureScreenSpace(gfx, 1);
                if (clipEnableLoc >= 0)
                    gX_RHI_UniformInt(clipEnableLoc, 0);
                if (fillPB_Blend) gX_RHI_Enable(gX_RHI_BLEND);
                gX_Batch_Flush();
                //opencode: two-mirror — terrain march, stats, and fog stay
                //   plane-0-only (plane 1 documents the gap: unfogged fill,
                //   no terrain march). Legacy scenes always take this branch.
                if (planeIndex == 0) {
                //opencode: planar terrain — mirrored march into the planar
                //   FBO under the models (own FrontFace/ortho/blend save +
                //   restore). GX_T_TERRAINMIRROR=0 kills the mirror march
                //   only (perf knob for the +1 fullscreen march; stats
                //   then meter its absence).
                {
                    const gX_I8 *tm = getenv("GX_T_TERRAINMIRROR");
                    if (!tm || tm[0] != '0')
                        gX_RendererGFX_Terrain_DrawMirror(gfx, gfx->reflection.mvp);
                }
                }
            }
            gX_RHI_FrontFace((gX_U32)prevFrontFace);
            gX_RHI_Shader_Use(gfx->shader.shader.id);
            if (gfx->shader.locations.mirrorFillLoc >= 0)
                gX_RHI_UniformInt(gfx->shader.locations.mirrorFillLoc, 0);
            if (gfx->shader.locations.viewPosLoc >= 0)
                gX_Shader_SetValue_V3(gfx->shader.shader,
                    gfx->shader.locations.viewPosLoc, camera.render3D.position);
            if (gfx->shader.locations.cameraPositionLoc >= 0)
                gX_Shader_SetValue_V3(gfx->shader.shader,
                    gfx->shader.locations.cameraPositionLoc, camera.render3D.position);

            gX_Drawing_End3D();
            gX_RHI_Cull_Mode((gX_U32)prevCullRefl);
            gX_Drawing_EndTexture();
            if (!planarDrawOk) {
                //ai: GX-I209 P1-3 — a rejected mesh draw leaves a partial
                //    capture; fail closed and never publish it as current.
                if (bouncePass) {
                    gfx->reflection.planarBounceFilled = 0;
                    gfx->reflection.planarBounceFrame = 0;
                } else {
                    if (pairCount == 2) {
                        if (planeIndex == 0) gfx->mirror.freshValidA = 0;
                        else if (planeIndex == 1) gfx->mirror.freshValidB = 0;
                    }
                    if (planeIndex == 0)
                        gfx->reflection.filledThisFrame = false;
                    if (planeIndex < GFX_PLANAR_MAX) {
                        gfx->reflection.planarFilled[planeIndex] = 0;
                        gfx->reflection.planarCaptureFrame[planeIndex] = 0;
                        gfx->reflection.planarCaptureGeneration[planeIndex] = 0;
                    }
                }
#ifndef GX_LEAN_RELEASE
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "PLANAR: plane=%d bounce=%d raw draw rejected; "
                    "not marked fresh",
                    planeIndex, (gX_I32)bouncePass);
#endif
            } else if (bouncePass) {
                gfx->reflection.planarBounceFilled = 1;
                gfx->reflection.planarBounceFrame = maindata.frameCount;
                if ((maindata.frameCount % 30) == 0) {
                    gX_TraceLog_GFX(gX_LOG_INFO,
                        "PLANAR: bounce plane=%d/%d n=(%.2f,%.2f,%.2f) "
                        "d=%.3f tex=%u",
                        planeIndex, multiCount, planeNormal.x, planeNormal.y,
                        planeNormal.z, planeDist, planeRT->texture.id);
                }
            } else {
                //ai: GX-I176 C02 — pair commit needs a successful write from
                //    both sides; a half-filled pair clears instead of
                //    sampling one stale history image.
                if (pairCount == 2) {
                    if (planeIndex == 0) gfx->mirror.freshValidA = 1;
                    else if (planeIndex == 1) gfx->mirror.freshValidB = 1;
                }
                //ai: plane 0 owns the shared aux/freshness flag; an extra
                //    that succeeded cannot make a failed plane 0 look usable.
                if (planeIndex == 0)
                    gfx->reflection.filledThisFrame = true;
                if (planeIndex < GFX_PLANAR_MAX) {
                    gfx->reflection.planarFilled[planeIndex] = 1;
                    //ai: GX-I168 phase 2 — pair planes use their own history
                    //    contract; regular captures publish a validated
                    //    frame/generation tuple.
                    if (pairCount != 2) {
                        gfx->reflection.planarCaptureFrame[planeIndex] =
                            maindata.frameCount;
                        gfx->reflection.planarCaptureGeneration[planeIndex] =
                            gfx->reflection.planarGeneration;
                    }
                }
                if (multiCount > 1 && (maindata.frameCount % 30) == 0) {
                    gX_TraceLog_GFX(gX_LOG_INFO,
                        "PLANAR: plane=%d/%d n=(%.2f,%.2f,%.2f) d=%.3f tex=%u",
                        planeIndex, multiCount, planeNormal.x, planeNormal.y,
                        planeNormal.z, planeDist, planeRT->texture.id);
                }
            }
            if (planeIndex == 0 && !bouncePass) {
            //opencode: planar terrain stats — validate the mirrored march
            //   against the CPU oracle (before planar-fog modifies color).
            gX_RendererGFX_Terrain_PlanarStats(gfx, gfx->reflection.planarFbo);
            //opencode: v0.3.8 - fog the planar reflection: the mirrored view
            //   rendered unfogged, so the fogged direct view beside the
            //   unfogged reflection painted a hard seam at the mirror horizon.
            //   Re-run the fog gen with the mirrored camera and composite the
            //   delta into the planar RT BEFORE the model pass samples it.
            if (gX_RendererGFX_Feature_VolumeFogEnabled(gfx)
                && g_planarDepthTex > 0
                && gfx->reflection.planar.wrapper.loadingState.loaded) {
                gX_Matrix planarView = gX_Matrix_LookAt(mirrorCam.position, mirrorCam.target, mirrorCam.up);
                gX_F32 pa = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
                gX_Matrix planarProj = gX_Matrix_Perspective(mirrorCam.fovy * gX_DEG2RAD, pa,
                    camera.frustum.near, camera.frustum.far);
                gX_RendererGFX_FogVolume_PlanarFog(gfx,
                    mirrorCam.position, mirrorCam.fovy,
                    gX_Matrix_Invert(planarView), gX_Matrix_Invert(planarProj),
                    g_planarDepthTex);
            }
            }
        //opencode: two-mirror plane loop close (interior indent unchanged).
        }
        //ai: restore the main-frame jitter after every planar target has been
        //    captured; the forward pass must still render jittered for TAA.
        if (planarJitterZeroed)
            gX_Shader_SetValue_V2(gfx->shader.shader,
                gfx->shader.locations.taaJitterLoc, gfx->taa.jitter);
        //opencode: two-mirror feedback commit — fresh bounces to history
        //   with energy decay (pair scenes only; legacy untouched).
        if (pairCount == 2) gX_RendererGFX_Mirror_Commit(gfx);
#ifndef GX_LEAN_RELEASE
        gfx_planar_raw_fill_depth_table(gfx);
#endif
        }
        gfx_planar_depth_stats(gfx);
        gfx->state.exposure = captureSavedExposure;
        if (gfx->reflection.captureExposureEnabled && captureExposureLoc >= 0)
            gX_Shader_SetValue_Float(gfx->shader.shader,
                captureExposureLoc, captureSavedExposure);
        GX_PROFILE_ZONE_END("gfx:planar_reflection");
    }

    //opencode: dynamic cubemap render — update each frame for SSR fallback / model reflections.
    //   Gated on an actual reflective model existing: with ENABLE_REFLECTIONS on but no
    //   model sampling the cubemap (the demo scene has none), this still re-rendered the
    //   whole scene 6x per frame with the raw draw path — which never binds the SSAO map,
    //   leaving unit 12 stale and corrupting the following opaque pass (blue/purple speckle
    //   on surfaces when SSAO was on).
    //   v0.1.11: SSR is now a cubemap consumer too (env fallback) — render when SSR is on.
    //ai: G08 — water is a cubemap consumer too; a water-only scene must not
    //    sample a never-rendered or retired face set.
    gX_I1 cubeSkip = env->cubemapSkipSet
        && maindata.frameCount >= env->cubemapSkipFrame;
    gX_I1 waterUsesCubeOuter = gfx->state.ENABLE_WATER
        && gfx->water.loadingstate.loaded;
    if (!cubeSkip && gfx->reflection.cubeReady
        && (gfx->state.ENABLE_REFLECTIONS
            || gfx->state.ENABLE_PLANAR_REFLECTIONS
            || gfx->state.ENABLE_SSR || waterUsesCubeOuter))
    {
        //opencode: v0.1.36 — per-surface gating (reflection pack Phase B):
        //   classify WHY the cubemap would be consumed before rendering 6
        //   faces. Consumers: (a) models sampling it directly
        //   (params.enableReflections), (b) SSR env fallback whenever the
        //   SSR pass runs, (c) IBL fallback while ibl maps are absent.
        //   (hunt: the old (b) clause excluded planar scenes because the
        //   march was skipped there; the march runs everywhere now, so the
        //   exclusion is gone - otherwise planar scenes would starve the
        //   env fallback down to the sky LUT.)
        //   A planar-only scene with no reflective models previously rendered
        //   the cubemap every frame for zero visual effect.
        gX_I1 anyReflective = false;
        GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, cm) {
            if (!cm->loaded) continue;
            //opencode: planar models consume the env cubemap through the
            //   projective fallback (grazing angles), so they must trigger
            //   the cube render like env-reflective models do.
            if (cm->params.enableReflections
                || gfx_model_planar_source(gfx, cm)) { anyReflective = true; break; }
        }
        gX_I1 ssrPassWillRun = gfx->state.ENABLE_SSR;
        //opencode: v0.1.37 — the water pass samples the dynamic cubemap for
        //   its sky reflection (water.c skyBoxLoc path); a water-only scene
        //   with SSR off must still render the faces or the reflection goes
        //   black (skybox fallback missing).
        gX_I1 waterUsesCube = gfx->state.ENABLE_WATER && gfx->water.loadingstate.loaded;
        //[ai: reason="unused dynamic cubemap: IBL fallback only runs while environment ambient is enabled"]
        gX_I1 iblFallback = gfx->state.ENABLE_ENV_AMBIENT && !gfx->ibl.ready;
        gX_I1 cubemapNeeded = anyReflective || ssrPassWillRun || iblFallback
                               || waterUsesCube;
        if (cubemapNeeded)
        {
        //opencode: v0.1.21 — cubemap updates EVERY frame (was every 2nd,
        //   v0.1.13). The cadence was the direct driver of an interactive
        //   period-2 flicker once sun shadows were enabled (v0.1.19): on
        //   update frames RenderEx leaves the main program current, on skip
        //   frames the depth shader stays current, and some downstream uniform
        //   upload without an explicit bind lands in different programs per
        //   parity — flipping shadow/AO output for exactly half the frames.
        //   Every-frame updates make the pipeline state identical per frame.
        //   Cost: reflections median ~1.36ms vs ~1.15ms avg before (+~0.4ms).
        static gX_U32 s_cubeFrame = 0;
        (void)s_cubeFrame;
        {
        GX_PROFILE_ZONE_BEGIN("gfx:cubemap");

        //opencode: cubemap position — reflect camera across the reflective plane
        gX_F32v3 cubePos = camera.render3D.position;
        {
            GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, cm) {
                if (!cm->loaded) continue;
                if (cm->params.enableReflections
                    || gfx_model_planar_source(gfx, cm))
                {
                    gX_F32v3 n = cm->params.reflectionNormal;
                    gX_F32 planeDist = cm->params.reflectionPlaneHeight;
                    if (!gfx_reflection_plane_world(cm, &n, &planeDist)) {
                        n = (gX_F32v3){0.0f, 1.0f, 0.0f};
                        planeDist = 0.0f;
                    }
                    gX_F32 d = gX_F32v3_Dot(cubePos, n) - planeDist;
                    cubePos = gX_F32v3_Sub(cubePos, gX_F32v3_MulScalar(n, 2.0f * d));
                    break;
                }
            }
        }

        // Disable specular for cubemap render to avoid seam highlights.
        //opencode: v0.3.8 - explicit Use first: glUniform lands on the
        //   CURRENTLY bound program, and at this point the standard shader
        //   is not necessarily active (the gate silently no-opped otherwise).
        gX_RHI_Shader_Use(gfx->shader.shader.id);
        gX_Shader_SetValue_Int(gfx->shader.shader, gfx->shader.locations.enableLightingSpecularLoc, 0);

        //opencode: v0.3.8 - break the env-cubemap recursion: scene draws inside
        //   the cubemap pass sampled the PREVIOUS frame's cubemap through
        //   enableReflections, so a mirror floor baked a reflection of its own
        //   reflection every frame - the converged recursive "tunnel" read as
        //   concentric ghost rectangles on reflective surfaces (top-down view
        //   of the showcase slab). Sky-only env inside the pass; the main
        //   render's single-bounce env reflection is unaffected.
        gX_Shader_SetValue_Int(gfx->shader.shader, gfx->shader.locations.enableReflectionsLoc, 0);
        //opencode: v0.3.8 - IBL gate too: the slab's mirror term rides the
        //   split-sum prefilter map (derived from the same dynamic cubemap),
        //   which enableReflections does not cover.
        gX_Shader_SetValue_Float(gfx->shader.shader, gfx->shader.locations.envAmbientFactorLoc, 0.0f);

        //opencode: TAA jitter must not leak into the environment capture —
        //   the cubemap is view-independent (IBL/env fallback), so per-frame
        //   sub-pixel offsets made the env reflection shimmer under TAA
        //   (measured: y2k floor 98.6% pixels changing >2/frame with SSR off).
        //   Zero for the 6 faces, restore the main-frame jitter after.
        gX_Shader_SetValue_V2(gfx->shader.shader, gfx->shader.locations.taaJitterLoc,
            (gX_F32v2){0.0f, 0.0f});


        // Store gfx pointer for the static callback
        g_cubemap_gfx = gfx;
        g_cubemap_hasLocal = 0;

        gX_F32v3 clearCol = {
            (gX_F32)gfx->sky.color.r / 255.0f,
            (gX_F32)gfx->sky.color.g / 255.0f,
            (gX_F32)gfx->sky.color.b / 255.0f
        };

        //ai: GX-I212 P1/P2 — publish capture reuse only after accepted, keyed faces.
        gX_I1 cubeOk = 1;
#ifndef GX_LEAN_RELEASE
        gX_I1 cubeReused = 0;
        gX_I1 cubeCacheEligible = gfx_cube_cache_allowed(gfx);
        gX_U64 cubeSignature = 0;
        gX_U64 cubeQuick = 0;
        gX_I1 cubeQuickMatch = 0;
        if (cubeCacheEligible) {
            cubeQuick = gfx_cube_cache_quick_signature(gfx, cubePos,
                gfx->reflection.cubeSize, clearCol);
            cubeQuickMatch = gfx->reflection.cubeCacheQuick == cubeQuick;
            //ai: GX-I212 P2 — defer full scene signature until the quick key matches.
            if (cubeQuickMatch) {
                cubeSignature = gfx_cube_cache_signature(gfx, cubePos,
                    gfx->reflection.cubeSize, clearCol);
                if (cubeSignature == 0) {
                    cubeCacheEligible = 0;
                } else if (gfx->reflection.cubeCacheValid
                    && gfx->reflection.cubeCacheSignature == cubeSignature) {
                    cubeReused = 1;
                }
            }
        }
        g_cubemap_face_calls = 0;
        if (!cubeReused) {
#endif
            cubeOk = gX_Cubemap_RenderEx(gfx->reflection.dynamicCubemap,
                                gfx->reflection.cubeSize, cubePos, clearCol,
                                &gfx_cubemap_draw_face,
                                gfx->reflection.cubeFboID, gfx->reflection.cubeDepthRbo);
#ifndef GX_LEAN_RELEASE
            if (cubeOk && cubeCacheEligible && cubeSignature != 0) {
                gfx->reflection.cubeCacheSignature = cubeSignature;
                gfx->reflection.cubeCacheQuick = cubeQuick;
                gfx->reflection.cubeCacheValid = 1;
            } else {
                gfx->reflection.cubeCacheQuick = cubeCacheEligible
                    ? cubeQuick : 0;
                gfx->reflection.cubeCacheValid = 0;
            }
        }
#endif
        //ai: GX-I176 C03 — retain the origin only with the completed texture;
        //    consumers reject a non-current cube instead of inventing an eye.
        if (cubeOk) {
            gfx->reflection.dynamicCapturePosition = cubePos;
#ifndef GX_LEAN_RELEASE
            if (!cubeReused)
#endif
                gfx->reflection.dynamicSkyOnly = !g_cubemap_hasLocal;
        } else {
            gfx->reflection.dynamicSkyOnly = 0;
        }
#ifndef GX_LEAN_RELEASE
        if (env->cubemapReuseTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "CUBEMAP_CACHE: frame=%llu reused=%d eligible=%d ok=%d "
                "callbacks=%u",
                (unsigned long long)maindata.frameCount, cubeReused ? 1 : 0,
                cubeCacheEligible ? 1 : 0, cubeOk ? 1 : 0,
                g_cubemap_face_calls);
#endif
        if (env->dynamicOriginTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "DYNAMIC_CAPTURE: frame=%llu pos=(%.4f,%.4f,%.4f) ok=%d "
                "skyOnly=%d", (unsigned long long)maindata.frameCount,
                cubePos.x, cubePos.y, cubePos.z, cubeOk ? 1 : 0,
                gfx->reflection.dynamicSkyOnly ? 1 : 0);

        // Restore specular for main render
        gX_Shader_SetValue_Int(gfx->shader.shader, gfx->shader.locations.enableLightingSpecularLoc,
            gfx->state.ENABLE_LIGHTING_SPECULAR ? 1 : 0);
        gX_Shader_SetValue_Int(gfx->shader.shader, gfx->shader.locations.enableReflectionsLoc,
            gfx->state.ENABLE_REFLECTIONS ? 1 : 0);
        gX_Shader_SetValue_Float(gfx->shader.shader, gfx->shader.locations.envAmbientFactorLoc,
            gfx->state.ENABLE_ENV_AMBIENT ? gfx->state.envAmbientFactor : 0.0f);
        gX_Shader_SetValue_V2(gfx->shader.shader, gfx->shader.locations.taaJitterLoc,
            gfx->taa.jitter);
        //opencode: reflection audit — the 6 faces just rendered; consumers
        //   gate on this (not sticky cubeReady) so skipped frames fall back
        //   to the sky LUT instead of sampling stale faces.
        gfx->reflection.cubeUpdatedThisFrame = cubeOk;

        GX_PROFILE_ZONE_END("gfx:cubemap");
        }

        //opencode: probe grid MVP-1 — own guard, decoupled from cubemapNeeded:
        //   baking into empty early frames (deferred loads still in flight)
        //   then going static would freeze black faces (observed). Bake one
        //   probe per frame once a direct consumer is loaded AND past the
        //   load-settle floor (frame 30, deterministic); static afterwards
        //   unless GX_PROBE_REFRESH=N re-renders one probe every N frames.
        //   Mutes mirror the dynamic capture above (no recursive env).
        if (gfx->reflection.probeCount > 0 && maindata.frameCount >= 30) {
            //opencode: probe consumers mirror the cubemap gate (direct and
            //   planar models both sample the env cubemap now).
            gX_I1 haveConsumer = gfx->state.ENABLE_SSR
                && gfx->ssr.probeFallbackEnabled;
            if (!haveConsumer) {
                GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, pm) {
                    if (!pm->loaded) continue;
                    if (pm->params.enableReflections
                        || gfx_model_planar_source(gfx, pm)) {
                        haveConsumer = true; break;
                    }
                }
            }
            gX_I1 needBake = !gfx->reflection.probesReady && haveConsumer;
            const gX_I8 *refreshHook = getenv("GX_PROBE_REFRESH");
            gX_I32 refreshEvery = (refreshHook && atoi((const char *)refreshHook) > 0)
                ? (gX_I32)atoi((const char *)refreshHook) : 0;
            gX_I1 needRefresh = (!needBake && haveConsumer && refreshEvery > 0
                && (maindata.frameCount % (gX_U64)refreshEvery) == 0);
            if (needBake || needRefresh) {
                gX_U32 pi = gfx->reflection.nextProbe % gfx->reflection.probeCount;
                gX_RendererGFX_Probe *probe = &gfx->reflection.probes[pi];
                GX_PROFILE_ZONE_BEGIN("gfx:probe");
                gX_RHI_Shader_Use(gfx->shader.shader.id);
                gX_Shader_SetValue_Int(gfx->shader.shader, gfx->shader.locations.enableLightingSpecularLoc, 0);
                gX_Shader_SetValue_Int(gfx->shader.shader, gfx->shader.locations.enableReflectionsLoc, 0);
                gX_Shader_SetValue_Float(gfx->shader.shader, gfx->shader.locations.envAmbientFactorLoc, 0.0f);
                //opencode: probes are view-independent captures too — no TAA
                //   jitter (same leak class as the dynamic cubemap above).
                gX_Shader_SetValue_V2(gfx->shader.shader, gfx->shader.locations.taaJitterLoc,
                    (gX_F32v2){0.0f, 0.0f});
                gX_F32v3 probeClear = {
                    (gX_F32)gfx->sky.color.r / 255.0f,
                    (gX_F32)gfx->sky.color.g / 255.0f,
                    (gX_F32)gfx->sky.color.b / 255.0f
                };
                g_cubemap_gfx = gfx;
                g_cubemap_hasLocal = 0;
                gX_I1 probeOk = gX_Cubemap_RenderEx(probe->cube,
                    gfx->reflection.probeSize, probe->pos, probeClear,
                    &gfx_cubemap_draw_face,
                    probe->fboID, probe->depthRbo);
                probe->baked = probeOk;
                probe->bakedGeneration = probeOk
                    ? gfx->reflection.probeGeneration : 0;
                probe->skyOnly = probeOk && !g_cubemap_hasLocal;
                gX_Shader_SetValue_Int(gfx->shader.shader, gfx->shader.locations.enableLightingSpecularLoc,
                    gfx->state.ENABLE_LIGHTING_SPECULAR ? 1 : 0);
                gX_Shader_SetValue_Int(gfx->shader.shader, gfx->shader.locations.enableReflectionsLoc,
                    gfx->state.ENABLE_REFLECTIONS ? 1 : 0);
                gX_Shader_SetValue_Float(gfx->shader.shader, gfx->shader.locations.envAmbientFactorLoc,
                    gfx->state.ENABLE_ENV_AMBIENT ? gfx->state.envAmbientFactor : 0.0f);
                gX_Shader_SetValue_V2(gfx->shader.shader, gfx->shader.locations.taaJitterLoc,
                    gfx->taa.jitter);
                GX_PROFILE_ZONE_END("gfx:probe");
                gfx->reflection.nextProbe = (pi + 1) % gfx->reflection.probeCount;
                //ai: GX-I173 — readiness requires every allocated probe to
                //    hold a successful capture from the current generation.
                gX_I1 allBaked = true;
                for (gX_U32 qi = 0; qi < gfx->reflection.probeCount; qi++) {
                    gX_RendererGFX_Probe *check = &gfx->reflection.probes[qi];
                    if (!check->baked
                        || check->bakedGeneration
                            != gfx->reflection.probeGeneration) {
                        allBaked = false;
                        break;
                    }
                }
                gfx->reflection.probesReady = allBaked;
                if (getenv("GX_T_PROBE_TRACE"))
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "PROBE_STATE: frame=%llu index=%u ok=%d "
                        "ready=%d generation=%u",
                        (unsigned long long)maindata.frameCount, pi,
                        probeOk ? 1 : 0,
                        gfx->reflection.probesReady ? 1 : 0,
                        gfx->reflection.probeGeneration);
            }
        }
    }
    }

}

//opencode: shared procedural sky draw — fullscreen (equirect=0) or the SSR
//   equirect LUT pass (equirect=1, target size = LUT size, camera-independent).
//   res uniform = target size so gl_FragCoord/res matches the render target.
//   v0.1.16 — camera params are explicit (cpos/ctarget/cup/fovy, final FOV
//   INCLUDING any multiplier): the reflection cubemap faces pass their face
//   orientation with FOV exactly 90 (the main-view multiplier must not apply).
static gX_I1 gfx_sky_upload_and_draw(gX_RendererGFX *gfx, gX_F32 w, gX_F32 h,
                                     gX_I1 equirect,
                                     gX_F32v3 cpos, gX_F32v3 ctarget, gX_F32v3 cup,
                                     gX_F32 fovy, gX_I1 ImageBackground)
{
    if (gfx->proceduralSky.shader.id == 0) return 0;
    if (!gfx->state.ENABLE_PROCEDURAL_SKY && !ImageBackground) return 0;

    //opencode: ----- procedural Rayleigh sky (sky_new.frag) -----
    //opencode: cache procedural sky uniform locations once
    static gX_U32 skyCachedShaderId = 0;
    gX_I1 skyLocsCached = (skyCachedShaderId == gfx->proceduralSky.shader.id && skyCachedShaderId != 0);
    static gX_I32 skyTimeLoc, skyFovLoc, skyResLoc, skyCposLoc, skyCtargetLoc, skyCupLoc;
    static gX_I32 skySunDirLoc, skyAtmosLoc, skyDensityLoc, skyHueLoc, skyHorizonLoc, skySunSizeLoc, skySunIntensityLoc;
    static gX_I32 skyContrastLoc;
    static gX_I32 skyGroundOffsetLoc;
    static gX_I32 skyStarDensityLoc, skyStarBrightnessLoc, skyStarTwinkleLoc;
    static gX_I32 skyMoonDirLoc, skyMoonSizeLoc, skyMoonBrightnessLoc;
    static gX_I32 skyPlanetCountLoc;
    static gX_I32 skyPlanetDirLocs[4], skyPlanetSizeLocs[4], skyPlanetColorLocs[4], skyPlanetBrightnessLocs[4];
    static gX_I32 skyEquirectLoc = -1;
    if (!skyLocsCached)
    {
        gX_Shader shaC = gfx->proceduralSky.shader;
        skyTimeLoc        = gX_Shader_GetLocation(shaC, "time");
        skyFovLoc         = gX_Shader_GetLocation(shaC, "cfov");
        skyResLoc         = gX_Shader_GetLocation(shaC, "res");
        skyCposLoc        = gX_Shader_GetLocation(shaC, "cpos");
        skyCtargetLoc     = gX_Shader_GetLocation(shaC, "ctarget");
        skyCupLoc         = gX_Shader_GetLocation(shaC, "cup");
        skySunDirLoc      = gX_Shader_GetLocation(shaC, "sunDir");
        skyAtmosLoc       = gX_Shader_GetLocation(shaC, "atmosphereState");
        skyDensityLoc     = gX_Shader_GetLocation(shaC, "skyDensity");
        skyHueLoc         = gX_Shader_GetLocation(shaC, "skyHue");
        skyHorizonLoc     = gX_Shader_GetLocation(shaC, "horizonGlow");
        skySunSizeLoc     = gX_Shader_GetLocation(shaC, "sunDiskSize");
        skySunIntensityLoc = gX_Shader_GetLocation(shaC, "sunDiskIntensity");
        skyContrastLoc    = gX_Shader_GetLocation(shaC, "skyContrast");
        skyGroundOffsetLoc = gX_Shader_GetLocation(shaC, "gXSkyGroundOffset");
        // Starfield locations
        skyStarDensityLoc    = gX_Shader_GetLocation(shaC, "starDensity");
        skyStarBrightnessLoc = gX_Shader_GetLocation(shaC, "starBrightness");
        skyStarTwinkleLoc    = gX_Shader_GetLocation(shaC, "starTwinkleSpeed");
        // Moon locations
        skyMoonDirLoc      = gX_Shader_GetLocation(shaC, "moonDir");
        skyMoonSizeLoc     = gX_Shader_GetLocation(shaC, "moonSize");
        skyMoonBrightnessLoc = gX_Shader_GetLocation(shaC, "moonBrightness");
        // Planet locations
        skyPlanetCountLoc = gX_Shader_GetLocation(shaC, "planetCount");
        for (gX_I32 pi = 0; pi < 4; pi++)
        {
            gX_I8 name[64];
            snprintf(name, sizeof(name), "planetDir[%i]", pi);
            skyPlanetDirLocs[pi] = gX_Shader_GetLocation(shaC, name);
            snprintf(name, sizeof(name), "planetSize[%i]", pi);
            skyPlanetSizeLocs[pi] = gX_Shader_GetLocation(shaC, name);
            snprintf(name, sizeof(name), "planetColor[%i]", pi);
            skyPlanetColorLocs[pi] = gX_Shader_GetLocation(shaC, name);
            snprintf(name, sizeof(name), "planetBrightness[%i]", pi);
            skyPlanetBrightnessLocs[pi] = gX_Shader_GetLocation(shaC, name);
        }
        skyEquirectLoc    = gX_Shader_GetLocation(shaC, "skyEquirect");
        skyCachedShaderId = gfx->proceduralSky.shader.id;
        skyLocsCached = true;
    }
    gX_Shader sha = gfx->proceduralSky.shader;
    gX_Drawing_BeginShader(sha);
    //ai: reset the image selector on every draw, including capture and LUT draws.
    gX_Shader_SetValue_Int(sha, gX_Shader_GetLocation(sha, "visibleImageSky"), ImageBackground);
    if (ImageBackground)
        gX_Shader_SetValue_CubemapSlot(sha, gX_Shader_GetLocation(sha, "visibleSkyCube"),
            gfx->sky.skybox.wrapper.texture, gX_GFX_TEXUNIT_SHADOW);
    //opencode: bind uniforms AFTER BeginShader
    gX_F32 t = (gX_F32)maindata.simulationTime;
    gX_F32v2 res = { w, h };
    gX_Shader_SetValue_Float(sha, skyTimeLoc, t);
    gX_Shader_SetValue_Float(sha, skyFovLoc, fminf(fovy, GX_SKY_FOV_MAX));
    gX_Shader_SetValue_V2(   sha, skyResLoc, res);
    gX_Shader_SetValue_V3(   sha, skyCposLoc, cpos);
    gX_Shader_SetValue_V3(   sha, skyCtargetLoc, ctarget);
    gX_Shader_SetValue_V3(   sha, skyCupLoc, cup);
    //opencode: sky sun direction — always match scene light direction
    //   The sky shader expects direction FROM scene TO sun, which is -sun.dir.
    //   Using the ephemeris here would decouple sky from scene lighting.
    gX_F32v3 skySunDir = gX_F32v3_Scale(gfx->sun.dir, -1.0f);
    gX_Shader_SetValue_V3(   sha, skySunDirLoc, skySunDir);
    gX_Shader_SetValue_V2(sha, skyAtmosLoc, (gX_F32v2){gfx->sky.altitude, gfx->sky.turbidity});
    gX_Shader_SetValue_Float(sha, skyDensityLoc, gfx->sky.density);
    gX_Shader_SetValue_Float(sha, skyHueLoc, gfx->sky.hue);
    gX_Shader_SetValue_Float(sha, skyHorizonLoc, gfx->sky.horizon); //opencode: v0.1.20 — stronger limb brightening (was 0.5; the pale band read unfinished)
    gX_Shader_SetValue_Float(sha, skySunSizeLoc, gX_GFX_SUN_DISK_SIZE);
    gX_Shader_SetValue_Float(sha, skySunIntensityLoc, gfx->sky.sunIntensity); // subtle sun disk
    gX_Shader_SetValue_Float(sha, skyContrastLoc, gfx->sky.contrast); // moderate contrast
    {
        //ai: GX-I173 — diagnostic only; shifts the procedural ground blend.
        const gX_I8 *groundOffset = getenv("GX_T_SKY_GROUND_OFFSET");
        gX_F32 offset = groundOffset && groundOffset[0]
            ? (gX_F32)atof((const char *)groundOffset) : 0.0f;
        gX_Shader_SetValue_Float(sha, skyGroundOffsetLoc, offset);
    }
    gX_Shader_SetValue_Float(sha, skyStarDensityLoc, gfx->sky.starDensity);
    gX_Shader_SetValue_Float(sha, skyStarBrightnessLoc, gfx->sky.starBrightness);
    gX_Shader_SetValue_Float(sha, skyStarTwinkleLoc, gfx->sky.starTwinkle);
    gX_F32v3 moonDir;
    gX_F32 moonSz = gX_GFX_MOON_SIZE;
    gX_F32 moonBr = 0.5f;
    //opencode: gX — game/ephemeris dropped; static moon defaults
    moonDir = (gX_F32v3){0.0f, 0.3f, -0.9f};
    gX_Shader_SetValue_V3(sha, skyMoonDirLoc, moonDir);
    gX_Shader_SetValue_Float(sha, skyMoonSizeLoc, moonSz);
    gX_Shader_SetValue_Float(sha, skyMoonBrightnessLoc, moonBr);
    gX_I32 plCount = 0;
    gX_F32v3 plDirs[4];
    gX_F32 plSizes[4];
    gX_F32v3 plColors[4];
    gX_F32 plBrights[4];
    //opencode: gX — game/ephemeris dropped; static planet defaults
    const gX_I8 *plNames[] = {"Venus", "Mars", "Mercury", "Jupiter"};
    for (gX_I32 pi = 0; pi < 4; pi++)
    {
        (void)plNames[pi];
        plDirs[pi] = (gX_F32v3){0.0f, 0.0f, 1.0f};
        plSizes[pi] = 200.0f;
        plColors[pi] = (gX_F32v3){1.0f, 0.8f, 0.6f};
        plBrights[pi] = 1.0f;
    }
    gX_Shader_SetValue_Int(sha, skyPlanetCountLoc, plCount);
    for (gX_I32 pi = 0; pi < 4; pi++)
    {
        gX_Shader_SetValue_V3(sha, skyPlanetDirLocs[pi], plDirs[pi]);
        gX_Shader_SetValue_Float(sha, skyPlanetSizeLocs[pi], plSizes[pi]);
        gX_Shader_SetValue_V3(sha, skyPlanetColorLocs[pi], plColors[pi]);
        gX_Shader_SetValue_Float(sha, skyPlanetBrightnessLocs[pi], plBrights[pi]);
    }
    if (skyEquirectLoc >= 0)
        gX_Shader_SetValue_Int(sha, skyEquirectLoc, equirect ? 1 : 0);
    //opencode: the procedural sky vertex path needs its own ortho MVP — the
    //   cubemap/RT callers do not go through BeginTexture's matrix setup.
    gX_I32 skyMvpLoc = gX_Shader_GetLocation(sha, "mvp");
    if (skyMvpLoc >= 0) {
        gX_Matrix skyOrtho = gX_Matrix_Ortho(0.0f, w, h, 0.0f, 0.0f, 1.0f);
        gX_Shader_SetValue_Matrix(sha, skyMvpLoc, skyOrtho);
    }
    gX_I1 accepted = gX_Drawing_DrawScreenQuad(0, 0, w, h);
    gX_Drawing_EndShader();
    return accepted;
}

//ai: only the scene background may opt into the loaded image; public LUT/capture calls remain procedural.
static gX_I1 gfx_sky_draw_to_camera(gX_RendererGFX *gfx,
    gX_RenderTexture target, gX_I1 equirect, gX_Camera3D *cam,
    gX_I1 ImageBackground)
{
    if (gfx->proceduralSky.shader.id == 0) return 0;
    if (!gfx->state.ENABLE_PROCEDURAL_SKY && !ImageBackground) return 0;
    if (target.id == 0 || !cam) return 0;

    gX_I1 accepted = 0;
    gX_Drawing_BeginTexture(target);
        gX_Drawing_ClearBG(gfx->sky.color);
        //opencode: rotation-only sky camera — position at origin, direction from view matrix
        gX_Matrix viewNoTrans = gX_Camera_GetViewNoTranslate(cam);
        gX_F32v3 skyFwd = {-viewNoTrans.m2, -viewNoTrans.m6, -viewNoTrans.m10};
        accepted = gfx_sky_upload_and_draw(gfx,
            (gX_F32)target.texture.width, (gX_F32)target.texture.height,
            equirect, (gX_F32v3){0.0f, 0.0f, 0.0f}, skyFwd,
            cam->up, cam->fovy * GX_SKY_FOV_MULTIPLIER, ImageBackground);
    gX_Drawing_EndTexture();
    return accepted;
}

static gX_U64 gfx_sky_hash_u32(gX_U64 hash, gX_U32 value)
{
    for (gX_I32 index = 0; index < 4; index++)
    {
        hash ^= (value >> (index * 8)) & 0xffu;
        hash *= 1099511628211ULL;
    }
    return hash;
}

static gX_U64 gfx_sky_hash_f32(gX_U64 hash, gX_F32 value)
{
    gX_U32 bits = 0;
    memcpy(&bits, &value, sizeof(bits));
    return gfx_sky_hash_u32(hash, bits);
}

//ai: GX-I176 C08 — sky generation excludes the animated clock (age-one cloud
//    phase is admitted) but covers every authored/base input the LUT bakes.
static gX_U64 gfx_sky_state_token(gX_RendererGFX *gfx)
{
    gX_U64 hash = 1469598103934665603ULL;
    if (!gfx) return 1;
    hash = gfx_sky_hash_u32(hash,
        (gX_U32)gfx->proceduralSky.shader.id);
    hash = gfx_sky_hash_f32(hash, gfx->sun.dir.x);
    hash = gfx_sky_hash_f32(hash, gfx->sun.dir.y);
    hash = gfx_sky_hash_f32(hash, gfx->sun.dir.z);
    hash = gfx_sky_hash_f32(hash, gfx->sky.altitude);
    hash = gfx_sky_hash_f32(hash, gfx->sky.turbidity);
    hash = gfx_sky_hash_f32(hash, gfx->sky.density);
    hash = gfx_sky_hash_f32(hash, gfx->sky.hue);
    hash = gfx_sky_hash_f32(hash, gfx->sky.horizon);
    hash = gfx_sky_hash_f32(hash, gfx->sky.sunIntensity);
    hash = gfx_sky_hash_f32(hash, gfx->sky.contrast);
    hash = gfx_sky_hash_f32(hash, gfx->sky.starDensity);
    hash = gfx_sky_hash_f32(hash, gfx->sky.starBrightness);
    hash = gfx_sky_hash_f32(hash, gfx->sky.starTwinkle);
    {
        const gX_I8 *ground = getenv("GX_T_SKY_GROUND_OFFSET");
        gX_F32 offset = ground && ground[0]
            ? (gX_F32)atof((const char *)ground) : 0.0f;
        hash = gfx_sky_hash_f32(hash, offset);
    }
    return hash ? hash : 1;
}

static gX_I1 gfx_sky_draw_to(gX_RendererGFX *gfx, gX_RenderTexture target, gX_I1 equirect, gX_I1 ImageBackground)
{
    gX_I1 ok = gfx_sky_draw_to_camera(gfx, target, equirect,
        &camera.render3D, ImageBackground);
    if (ok && equirect && gfx
        && target.id == gfx->ssr.skyLut.wrapper.rt.id
        && target.texture.id == gfx->ssr.skyLut.wrapper.rt.texture.id) {
        gfx->ssr.skyLutTexId = target.texture.id;
        gfx->ssr.skyLutToken = gfx_sky_state_token(gfx);
    }
    return ok;
}

//ai: preserve the existing procedural offscreen sky contract.
gX_I1 gX_RendererGFX_Sky_DrawTo(gX_RendererGFX *gfx, gX_RenderTexture target, gX_I1 equirect)
{
    return gfx_sky_draw_to(gfx, target, equirect, 0);
}

gX_I1 gX_RendererGFX_Sky_LutFresh(gX_RendererGFX *gfx, gX_I1 allowPrevious)
{
    if (!gfx || gfx->ssr.skyLutFrame == 0) return 0;
    if (gfx->ssr.skyLutTexId == 0
        || gfx->ssr.skyLutTexId
            != gfx->ssr.skyLut.wrapper.rt.texture.id) return 0;
    {
        const gX_I8 *legacyToken = getenv(
            "GX_T_SKY_LUT_TOKEN_LEGACY");
        gX_I1 tokenLegacy = legacyToken && legacyToken[0] == '1';
        if (!tokenLegacy && (gfx->ssr.skyLutToken == 0
                || gfx->ssr.skyLutToken != gfx_sky_state_token(gfx)))
            return 0;
    }
    if (maindata.frameCount < gfx->ssr.skyLutFrame) return 0;
    gX_U64 age = maindata.frameCount - gfx->ssr.skyLutFrame;
    return (age == 0 || (allowPrevious && age == 1)) ? 1 : 0;
}

gX_I0 gX_RendererGFX_Draw_Sky(gX_RendererGFX *gfx)
{

    //opencode: determine which sky renderer to use — procedural takes priority over cubemap
    //opencode: procedural sky is the only sky path — the cubemap skybox
    //   (gfx_sky shader + skyboxModel) was removed: its shader was never
    //   initialized (id=0) and gfx_sky.frag no longer exists, so the branch
    //   was dead/broken anyway.
    gX_I1 drawProcedural = (gfx->state.ENABLE_PROCEDURAL_SKY && gfx->proceduralSky.shader.id > 0);
    //ai: unavailable images fall back to the legacy procedural/clear background.
    gX_I1 ImageBackground = gfx->sky.visibleImageSky
        && gfx->state.ENABLE_SKYBOX && gfx->sky.skybox.wrapper.loadingState.loaded
        && gfx->sky.skybox.wrapper.texture.id > 0 && gfx->proceduralSky.shader.id > 0;

    if (drawProcedural || ImageBackground)
    {
        GX_PROFILE_ZONE_BEGIN("gfx:sky");
        //ai: GX-I215 F07 — draw fallback sky directly into the selected scene
        //    target when the LDR seed target is unavailable; publish skip-clear
        //    only when the sky submission was accepted.
        gX_RenderTexture skyTarget;
        if (gfx->sceneColorLDR.wrapper.loadingState.loaded)
            skyTarget = gfx->sceneColorLDR.wrapper.rt;
        else if (gfx->second.rt && gfx->second.rt->id != 0
            && gfx->second.rt->texture.id != 0)
            skyTarget = *gfx->second.rt;
        else
            skyTarget = gfx->bloom.hdrScene.wrapper.rt;
        gX_I1 skyAccepted = gfx_sky_draw_to(gfx, skyTarget, 0, ImageBackground);
        // Clear depth only — preserve sky color in the selected RT for model pass
        gfx->second.skipColorClear = skyAccepted ? true : false;
        GX_PROFILE_ZONE_END("gfx:sky");
    }
    else
    {
        //opencode: no sky drawn — the seed copy (sceneColorLDR → hdrScene) in the
        //   pipeline fills the target every frame, so a color clear is safe now.
        //   Keep skipColorClear=false so the opaque pass re-clears normally.
        gfx->second.skipColorClear = false;
    }

}

//ai: opt-in precision hook queries scene/MSAA allocations before the normal opaque draw.
gX_I0 gX_RendererGFX_Draw_Opaque(gX_RendererGFX *gfx)
{

#ifndef GX_LEAN_RELEASE
    static gX_I1 DepthProbed = false;
    if (!DepthProbed && Draw_Env()->depthPrecisionProbe
        && gfx->bloom.hdrScene.wrapper.loadingState.loaded && gfx->bloom.hdrMSAA.wrapper.loadingState.loaded)
    {
        DepthProbed = true;
        gX_RHI_Depth_Probe(gfx->bloom.hdrScene.wrapper.rt.depth.id,gfx->bloom.hdrMSAA.wrapper.rt.depth.id);
    }
#endif

    GX_PROFILE_ZONE_BEGIN("gfx:opaque_pass");
    gX_RendererGFX_Render_Draw(&gfx->second, gfx);
#ifndef GX_LEAN_RELEASE
    {
        static gX_U64 tracedFrame = (gX_U64)-1;
        if (Draw_Env()->drawProgramTrace
            && tracedFrame != maindata.frameCount) {
            tracedFrame = maindata.frameCount;
            gX_TraceLog(gX_LOG_NOTICE,
                "DRAW_PROGRAM: standard id=%u frame=%llu",
                gfx->shader.shader.id,
                (unsigned long long)maindata.frameCount);
        }
    }
#endif
    GX_PROFILE_ZONE_END("gfx:opaque_pass");

}

gX_I0 gX_RendererGFX_Draw_Water(gX_RendererGFX *gfx)
{
    if (!gfx->state.ENABLE_WATER || !gfx->water.loadingstate.loaded) return;
    GX_PROFILE_ZONE_BEGIN("gfx:water");

    // Set GFX reference for sun/cubemap access
    gfx->water.gfxRef = gfx;

    gX_Matrix viewMat = camera.renderView;
    const gX_I8 *waterLegacyHook = getenv("GX_T_WATER_LEGACY_JITTER");
    gX_I1 waterLegacy = waterLegacyHook && waterLegacyHook[0] == '1';
    gX_Matrix projMat = gfx_projection_jittered(gfx, waterLegacy);
    if (getenv("GX_T_JITTER_BOUNDARY_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "JITTER_BOUNDARY: path=water jitter=(%.6f,%.6f) legacy=%d applied=%d",
            gfx->taa.jitter.x, gfx->taa.jitter.y, waterLegacy ? 1 : 0,
            waterLegacy ? 0 : 1);

    gX_RenderTexture *waterTarget = gX_RendererGFX_Feature_SceneColorTarget(gfx);
    if (!waterTarget) {
        GX_PROFILE_ZONE_END("gfx:water");
        return;
    }
    gX_RendererWater_DrawTo(&gfx->water, waterTarget,
                             &camera.render3D, &viewMat, &projMat);

    GX_PROFILE_ZONE_END("gfx:water");
}

//opencode: opt-in SSR normal target readback for encoding/coverage probes.
//ai: the legacy payload is GXNRM1 + little-endian width/height/channels + an
//   RGBA8 conversion in bottom-left ReadPixels order. Use the native-float RT
//   inspector for storage precision; this compatibility dump is unchanged.
//   It is inert unless GX_SSR_NORMAL_DUMP is set.
static gX_I0 gX_RendererGFX_SSR_DumpNormals(gX_RendererGFX *gfx)
{
    const gX_I8 *hook = getenv("GX_SSR_NORMAL_DUMP");
    if (!hook || hook[0] == '0') return;
    if (!gX_RendererGFX_SSR_NormalCurrent(&gfx->ssr,
            maindata.frameCount)) return;
    static gX_U32 dumpedTexture = 0;
    gX_U32 textureId = gfx->ssr.normalMap.wrapper.rt.texture.id;
    if (textureId == 0 || textureId == dumpedTexture) return;
    gX_U32 width = (gX_U32)gfx->ssr.normalMap.wrapper.rt.texture.width;
    gX_U32 height = (gX_U32)gfx->ssr.normalMap.wrapper.rt.texture.height;
    gX_U64 byteCount = (gX_U64)width * (gX_U64)height * 4u;
    gX_U8 *pixels = (gX_U8 *)malloc((size_t)byteCount);
    if (!pixels) {
        gX_TraceLog_GFX(gX_LOG_ERROR, "SSR_NORMAL dump allocation failed (%ux%u)", width, height);
        dumpedTexture = textureId;
        return;
    }
    if (!gX_RHI_ReadPixelsChecked(gfx->ssr.normalMap.wrapper.rt.id, 1,
            0, 0, width, height, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, pixels)) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "SSR_NORMAL dump readback rejected (%ux%u)", width, height);
        free(pixels);
        dumpedTexture = textureId;
        return;
    }
    const gX_I8 *path = hook;
    if (!strcmp((const char *)hook, "1")) path = "/tmp/gx_ssr_normals.rgba";
    FILE *file = fopen((const char *)path, "wb");
    if (!file) {
        gX_TraceLog_GFX(gX_LOG_ERROR, "SSR_NORMAL dump open failed: %s", path);
        free(pixels);
        dumpedTexture = textureId;
        return;
    }
    const gX_I8 magic[8] = {'G', 'X', 'N', 'R', 'M', '1', 0, 0};
    gX_U32 channels = 4;
    fwrite(magic, sizeof(magic), 1, file);
    fwrite(&width, sizeof(width), 1, file);
    fwrite(&height, sizeof(height), 1, file);
    fwrite(&channels, sizeof(channels), 1, file);
    fwrite(pixels, 1, (size_t)byteCount, file);
    fclose(file);
    free(pixels);
    dumpedTexture = textureId;
    gX_TraceLog_GFX(gX_LOG_NOTICE, "SSR_NORMAL dump path=%s size=%ux%u tex=%u",
        path, width, height, textureId);
}

//ai: GX-I226 P2-3 — raw reject snapshot keeps the normal write stamp honest.
static gX_U32 ssr_normal_raw_rejects(void)
{
#ifndef GX_LEAN_RELEASE
    return gX_RHI_RawDrawRejects();
#else
    return 0;
#endif
}

//opencode: opt-in SSR shading-normal pass. It reuses the production model
//ai: shader and vertex path render into a separate RGBA16F target so exact
//   encoded zero components and interpolated normals survive reconstruction.
gX_I0 gX_RendererGFX_SSR_DrawNormals(gX_RendererGFX *gfx)
{
    gfx->ssr.normalMapFrame = 0;
    if (!gfx->ssr.normalBufferEnabled
        || !gfx->ssr.normalMap.wrapper.loadingState.loaded
        || gfx->ssr.normalMap.wrapper.rt.id == 0
        || gfx->ssr.normalMap.wrapper.rt.texture.id == 0) return;
#ifndef GX_LEAN_RELEASE
    const gX_I8 *skipHook = getenv("GX_T_NORMAL_PASS_SKIP_FRAME");
    gX_I1 forcedSkip = skipHook && skipHook[0]
        && maindata.frameCount == (gX_U64)strtoull(
            (const char *)skipHook, NULL, 10);
    const gX_I8 *failHook = getenv("GX_T_NORMAL_PASS_FAIL_FRAME");
    gX_I1 forcedFail = failHook && failHook[0]
        && maindata.frameCount == (gX_U64)strtoull(
            (const char *)failHook, NULL, 10);
    if (forcedSkip) {
        if (getenv("GX_T_SSR_NORMAL_TRACE"))
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "SSR_NORMAL_PASS: frame=%llu accepted=0 skipped=1 failed=0",
                (unsigned long long)maindata.frameCount);
        return;
    }
#else
    gX_I1 forcedFail = 0;
#endif

    static gX_U32 filteredTexture = 0;
    gX_U32 normalTexture = gfx->ssr.normalMap.wrapper.rt.texture.id;
    if (normalTexture != filteredTexture) {
        gX_Texture_SetFilter(gfx->ssr.normalMap.wrapper.rt.texture,
            gX_TEXTURE_FILTER_POINT);
        filteredTexture = normalTexture;
        if (getenv("GX_T_ROLE_FILTER_TRACE"))
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "RT_ROLE_FILTER: rt=ssr.normalMap id=%u min=0x%x",
                normalTexture,
                gX_RHI_Tex_GetParam(normalTexture, gX_RHI_TEXTURE_2D,
                    gX_RHI_TEXTURE_MIN_FILTER));
    }

    gX_U32 rejectsBefore = gX_RHI_Validate_DrawRejects();
    gX_U32 rawBefore = ssr_normal_raw_rejects();
    gX_RendererGFX_Render normalRender = gfx->second;
    gX_Color clearNormal = (gX_Color){0, 0, 0, 0};
    normalRender.rt = &gfx->ssr.normalMap.wrapper.rt;
    normalRender.clearColor = &clearNormal;
    normalRender.skipBlended = true;
    normalRender.skipOcclusion = true;
    //opencode: normal RTs have their own depth attachment. Clear both buffers
    //   before the shared render loop; otherwise its first depth-tested draw
    //   sees undefined depth and coverage varies by driver/frame.
    gX_I1 targetOk = 0;
    gX_Drawing_BeginTexture(*(normalRender.rt));
        gX_Drawing_ClearBG(clearNormal);
        gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT | gX_RHI_STENCIL_BUFFER_BIT);
        targetOk = gX_RHI_GetDrawFBOActual() == normalRender.rt->id
            && gX_RHI_FBO_IsComplete();
    gX_Drawing_EndTexture();
    normalRender.skipColorClear = true;
    normalRender.depthMap = false;

    gX_I1 accepted = targetOk;
    if (targetOk) {
        gX_I1 blendWasEnabled = gX_RHI_IsEnabled(gX_RHI_BLEND);
        gX_RHI_Disable(gX_RHI_BLEND);
        gfx->ssr.normalPass = true;
        if (!gX_RendererGFX_Render_Draw(&normalRender, gfx))
            accepted = 0;
        gfx->ssr.normalPass = false;
        //ai: GX-I165 — the uniform is program state, not the CPU flag; clear it so
        //    a later draw on the same program cannot inherit the data-only branch.
        if (gfx->shader.locations.ssrNormalPassLoc >= 0)
            gX_Shader_SetValue_Int(gfx->shader.shader,
                gfx->shader.locations.ssrNormalPassLoc, 0);
        if (blendWasEnabled) gX_RHI_Enable(gX_RHI_BLEND);
    }
    if (gX_RHI_Validate_DrawRejects() != rejectsBefore
        || ssr_normal_raw_rejects() != rawBefore)
        accepted = 0;
    if (forcedFail) accepted = 0;
    //ai: SDF normals compete against raster normals through this target's private depth.
    if (accepted && renderer.state.raymarchDepth == 2
        && renderer.raymarch.data && renderer.raymarch.amount > 0)
        accepted = gX_RendererRaymarch_DrawSharedNormals(renderer.raymarch.data,
            &gfx->ssr.normalMap.wrapper.rt);
    if (gX_RHI_Validate_DrawRejects() != rejectsBefore
        || ssr_normal_raw_rejects() != rawBefore)
        accepted = 0;
    if (accepted) gfx->ssr.normalMapFrame = maindata.frameCount;
#ifndef GX_LEAN_RELEASE
    if (getenv("GX_T_SSR_NORMAL_TRACE") || !accepted)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SSR_NORMAL_PASS: frame=%llu accepted=%d target=%d skipped=0 "
            "failed=%d rejects=%u raw=%u",
            (unsigned long long)maindata.frameCount, (gX_I32)accepted,
            (gX_I32)targetOk, (gX_I32)forcedFail,
            gX_RHI_Validate_DrawRejects() - rejectsBefore,
            ssr_normal_raw_rejects() - rawBefore);
#endif
    gX_RendererGFX_SSR_DumpNormals(gfx);
}

//[ai: idea=GX-I364] frame-addressed raw SSR map dump path and current-frame gate.
static gX_I1 ssr_map_dump_path(const gX_I8 *pattern, gX_U64 frame,
    gX_I8 *out, size_t outSize)
{
    if (!pattern || !out || outSize == 0) return 0;
    const gX_I8 *token = strstr((const char *)pattern, "{frame}");
    if (!token)
    {
        int written = snprintf((char *)out, outSize, "%s",
            (const char *)pattern);
        return written > 0 && (size_t)written < outSize;
    }
    size_t prefix = (size_t)(token - pattern);
    const gX_I8 *suffix = token + 7;
    gX_I8 digits[32] = {0};
    int digitCount = snprintf((char *)digits, sizeof(digits), "%06llu",
        (unsigned long long)frame);
    if (digitCount <= 0) return 0;
    size_t suffixLength = strlen((const char *)suffix);
    if (prefix + (size_t)digitCount + suffixLength >= outSize) return 0;
    memcpy(out, pattern, prefix);
    memcpy(out + prefix, digits, (size_t)digitCount);
    memcpy(out + prefix + (size_t)digitCount, suffix, suffixLength + 1);
    return 1;
}

//ai: GX-I164 — debug-only numeric readback of the accepted current SSR map.
gX_I0 gX_RendererGFX_SSR_DumpMapStats(gX_RendererGFX *gfx)
{
    if (!Draw_Env()->ssrMapStats
        || !gfx->ssr.map.wrapper.loadingState.loaded) return;
    if (!gX_RendererGFX_SSR_MapCurrent(&gfx->ssr, maindata.frameCount))
    {
        if (gfx->state.ENABLE_SSR)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "SSR_MAP_STATS_REJECT: frame=%llu accepted=%d map_frame=%llu "
                "loaded=%d",
                (unsigned long long)maindata.frameCount,
                (gX_I32)gfx->ssr.drewThisFrame,
                (unsigned long long)gfx->ssr.mapFrame,
                (gX_I32)gfx->ssr.map.wrapper.loadingState.loaded);
        return;
    }
    gX_U32 width = gfx->ssr.map.wrapper.width;
    gX_U32 height = gfx->ssr.map.wrapper.height;
    if (width == 0 || height == 0) return;
    gX_U64 count = (gX_U64)width * (gX_U64)height;
    if (count > ((gX_U64)0xFFFFFFFFu - 16u)
            / (gX_U64)(4u * sizeof(gX_F32)))
    {
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "SSR_MAP_STATS: extent too large (%ux%u)", width, height);
        return;
    }
    gX_F32 *pixels = (gX_F32 *)gX_Malloc(
        (gX_U32)(count * 4u * sizeof(gX_F32)));
    if (!pixels) return;
    if (!gX_RHI_ReadPixelsChecked(gfx->ssr.map.wrapper.rt.id, 1,
            0, 0, width, height, gX_RHI_RGBA, gX_RHI_FLOAT, pixels))
    {
        gX_TraceLog_GFX(gX_LOG_WARNING, "SSR_MAP_STATS: readback rejected");
        gX_Free(pixels);
        return;
    }
    {
        const gX_I8 *dump = getenv("GX_T_SSR_MAP_DUMP");
        if (dump && dump[0])
        {
            gX_I8 path[1024] = {0};
            if (ssr_map_dump_path(dump, maindata.frameCount, path,
                    sizeof(path)))
            {
                gX_U64 pixelBytes = count * 4u * sizeof(gX_F32);
                gX_U8 *blob = (gX_U8 *)malloc((size_t)(16u + pixelBytes));
                if (!blob)
                    gX_TraceLog_GFX(gX_LOG_WARNING,
                        "SSR_MAP_DUMP_FAIL: frame=%llu path=%s "
                        "reason=alloc",
                        (unsigned long long)maindata.frameCount, path);
                else
                {
                    gX_U8 magic[8] = {'S','S','R','M','A','P','0','1'};
                    gX_U32 extent[2] = {width, height};
                    memcpy(blob, magic, sizeof(magic));
                    memcpy(blob + sizeof(magic), extent, sizeof(extent));
                    memcpy(blob + 16u, pixels, (size_t)pixelBytes);
                    if (gX_Platform_WriteFileAtomic(path, blob,
                            16u + pixelBytes, 0) == 0)
                        gX_TraceLog_GFX(gX_LOG_NOTICE,
                            "SSR_MAP_DUMP: frame=%llu path=%s size=%ux%u",
                            (unsigned long long)maindata.frameCount, path,
                            width, height);
                    else
                        gX_TraceLog_GFX(gX_LOG_WARNING,
                            "SSR_MAP_DUMP_FAIL: frame=%llu path=%s "
                            "reason=write",
                            (unsigned long long)maindata.frameCount, path);
                    free(blob);
                }
            }
            else
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "SSR_MAP_DUMP_FAIL: frame=%llu path=%s reason=path",
                    (unsigned long long)maindata.frameCount, path);
        }
    }
    gX_F64 sum[4] = {0.0, 0.0, 0.0, 0.0};
    for (gX_U64 i = 0; i < count; i++)
    {
        sum[0] += pixels[i * 4u + 0u];
        sum[1] += pixels[i * 4u + 1u];
        sum[2] += pixels[i * 4u + 2u];
        sum[3] += pixels[i * 4u + 3u];
    }
    gX_Free(pixels);
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "SSR_MAP_STATS: frame=%llu size=%ux%u mean=%.6f,%.6f,%.6f,%.6f",
        (unsigned long long)maindata.frameCount, width, height,
        sum[0] / (gX_F64)count, sum[1] / (gX_F64)count,
        sum[2] / (gX_F64)count, sum[3] / (gX_F64)count);
}

//ai: GX-I164 — receiver F0/source prepass for the SSR material contract.
gX_I0 gX_RendererGFX_SSR_DrawMaterial(gX_RendererGFX *gfx)
{
    if (getenv("GX_T_REFLECTION_MATERIAL_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SSR_MATERIAL: frame=%llu enabled=%d loaded=%d tex=%u",
            (unsigned long long)maindata.frameCount,
            (gX_I32)gfx->ssr.materialBufferEnabled,
            (gX_I32)gfx->ssr.materialMap.wrapper.loadingState.loaded,
            gfx->ssr.materialMap.wrapper.rt.texture.id);
    if (!gfx->ssr.materialBufferEnabled
        || !gfx->ssr.materialMap.wrapper.loadingState.loaded) return;

    gX_RendererGFX_Render materialRender = gfx->second;
    gX_Color clearMaterial = (gX_Color){0, 0, 0, 0};
    materialRender.rt = &gfx->ssr.materialMap.wrapper.rt;
    materialRender.clearColor = &clearMaterial;
    materialRender.skipBlended = true;
    materialRender.skipOcclusion = true;
    materialRender.depthMap = false;
    gX_Drawing_BeginTexture(*(materialRender.rt));
        gX_Drawing_ClearBG(clearMaterial);
        gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT | gX_RHI_STENCIL_BUFFER_BIT);
    gX_Drawing_EndTexture();
    materialRender.skipColorClear = true;

    gX_I1 blendWasEnabled = gX_RHI_IsEnabled(gX_RHI_BLEND);
    gX_RHI_Disable(gX_RHI_BLEND);
    gX_GL_State_Push();
    gfx->ssr.materialPass = true;
    gX_I1 materialAccepted = gX_RendererGFX_Render_Draw(
        &materialRender, gfx);
    gfx->ssr.materialPass = false;
    gfx->ssr.materialMapFrame = materialAccepted
        ? maindata.frameCount : 0;
    //ai: GX-I165 — clear the program-side flag after the data prepass; a
    //    later draw that does not re-upload it must not render F0/source data.
    if (gfx->shader.locations.ssrMaterialPassLoc >= 0)
        gX_Shader_SetValue_Int(gfx->shader.shader,
            gfx->shader.locations.ssrMaterialPassLoc, 0);
    gX_GL_State_Pop();
    if (blendWasEnabled) gX_RHI_Enable(gX_RHI_BLEND);
    if (getenv("GX_T_REFLECTION_MATERIAL_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SSR_MATERIAL: frame=%llu enabled=%d loaded=%d tex=%u "
            "accepted=%d",
            (unsigned long long)maindata.frameCount,
            (gX_I32)gfx->ssr.materialBufferEnabled, 1,
            gfx->ssr.materialMap.wrapper.rt.texture.id,
            (gX_I32)materialAccepted);
}

//ai: GX-I168 — visible planar receiver/plane ownership probe. Draws every
//    opaque model into a private depth buffer; planar models write plane id +
//    on-plane confidence, non-planar models write zero but still occlude.
gX_I0 gX_RendererGFX_Planar_DrawOwner(gX_RendererGFX *gfx)
{
    if (!gfx || !gfx->reflection.planarOwnerEnabled
        || !gfx->reflection.planarOwner.wrapper.loadingState.loaded) return;
    gX_RendererGFX_Render ownerRender = gfx->second;
    gX_Color clearOwner = (gX_Color){0, 0, 0, 0};
    ownerRender.rt = &gfx->reflection.planarOwner.wrapper.rt;
    ownerRender.clearColor = &clearOwner;
    ownerRender.skipBlended = true;
    ownerRender.skipOcclusion = true;
    ownerRender.depthMap = false;
    gX_Drawing_BeginTexture(*(ownerRender.rt));
        gX_Drawing_ClearBG(clearOwner);
        gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT | gX_RHI_STENCIL_BUFFER_BIT);
    gX_Drawing_EndTexture();
    ownerRender.skipColorClear = true;
    gX_I1 blendWasEnabled = gX_RHI_IsEnabled(gX_RHI_BLEND);
    gX_RHI_Disable(gX_RHI_BLEND);
    gX_GL_State_Push();
    gfx->reflection.planarOwnerPass = true;
    gX_I1 ownerAccepted = gX_RendererGFX_Render_Draw(&ownerRender, gfx);
    gfx->reflection.planarOwnerPass = false;
    if (gfx->shader.locations.planarOwnerPassLoc >= 0)
        gX_Shader_SetValue_Int(gfx->shader.shader,
            gfx->shader.locations.planarOwnerPassLoc, 0);
    gX_GL_State_Pop();
    if (blendWasEnabled) gX_RHI_Enable(gX_RHI_BLEND);
    gfx->reflection.planarOwnerFrame = ownerAccepted
        ? maindata.frameCount : 0;

    if (getenv("GX_T_PLANAR_OWNER_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "PLANAR_OWNER: frame=%llu size=%ux%u accepted=%d",
            (unsigned long long)maindata.frameCount,
            gfx->reflection.planarOwner.wrapper.width,
            gfx->reflection.planarOwner.wrapper.height,
            (gX_I32)ownerAccepted);
    if (getenv("GX_T_PLANAR_OWNER_STATS")) {
        gX_U32 width = gfx->reflection.planarOwner.wrapper.width;
        gX_U32 height = gfx->reflection.planarOwner.wrapper.height;
        gX_U64 count = (gX_U64)width * (gX_U64)height;
        gX_U8 *pixels = (gX_U8 *)gX_Malloc((gX_U32)(count * 4u));
        if (!pixels) return;
        if (!gX_RHI_ReadPixelsChecked(gfx->reflection.planarOwner.wrapper.rt.id,
                1, 0, 0, width, height, gX_RHI_RGBA,
                gX_RHI_UNSIGNED_BYTE, pixels)) {
            gX_Free(pixels);
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "PLANAR_OWNER_STATS: readback rejected frame=%llu",
                (unsigned long long)maindata.frameCount);
            return;
        }
        gX_U64 ids[GFX_PLANAR_MAX + 1] = {0};
        gX_U64 onPlane[GFX_PLANAR_MAX + 1] = {0};
        gX_U64 curvedOwner = 0;
        gX_U64 flatOwner = 0;
        for (gX_U64 index = 0; index < count; index++) {
            gX_U32 id = pixels[index * 4u];
            if (id > GFX_PLANAR_MAX) id = 0;
            ids[id]++;
            if (pixels[index * 4u + 1u] > 127u) onPlane[id]++;
            gX_U8 ownerClass = pixels[index * 4u + 3u];
            if (ownerClass > 64u && ownerClass < 192u) curvedOwner++;
            else if (ownerClass >= 192u) flatOwner++;
        }
        gX_Free(pixels);
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "PLANAR_OWNER_STATS: frame=%llu size=%ux%u "
            "ids=%llu,%llu,%llu,%llu,%llu,%llu,%llu "
            "onplane=%llu,%llu,%llu,%llu,%llu,%llu",
            (unsigned long long)maindata.frameCount, width, height,
            (unsigned long long)ids[0], (unsigned long long)ids[1],
            (unsigned long long)ids[2], (unsigned long long)ids[3],
            (unsigned long long)ids[4], (unsigned long long)ids[5],
            (unsigned long long)ids[6],
            (unsigned long long)onPlane[1], (unsigned long long)onPlane[2],
            (unsigned long long)onPlane[3], (unsigned long long)onPlane[4],
            (unsigned long long)onPlane[5], (unsigned long long)onPlane[6]);
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "PLANAR_OWNER_CURVED: frame=%llu curved=%llu flat=%llu",
            (unsigned long long)maindata.frameCount,
            (unsigned long long)curvedOwner, (unsigned long long)flatOwner);
    }
    //ai: GX-I173 phase 3 — opt-in owner dump for the fallback ROI gate.
    //    Raw RGBA8 rows in GL readback order (bottom-up), with an 8-byte
    //    magic plus width/height.
    {
        const gX_I8 *dump = getenv("GX_T_PLANAR_OWNER_DUMP");
        if (dump && dump[0]) {
            gX_U32 width = gfx->reflection.planarOwner.wrapper.width;
            gX_U32 height = gfx->reflection.planarOwner.wrapper.height;
            gX_U64 count = (gX_U64)width * (gX_U64)height;
            gX_U8 *pixels = (gX_U8 *)gX_Malloc((gX_U32)(count * 4u));
            if (pixels) {
                if (!gX_RHI_ReadPixelsChecked(
                        gfx->reflection.planarOwner.wrapper.rt.id, 1,
                        0, 0, width, height, gX_RHI_RGBA,
                        gX_RHI_UNSIGNED_BYTE, pixels)) {
                    gX_TraceLog_GFX(gX_LOG_WARNING,
                        "PLANAR_OWNER_DUMP: readback rejected");
                    gX_Free(pixels);
                    return;
                }
                FILE *file = fopen((const char *)dump, "wb");
                if (file) {
                    gX_U8 magic[8] = {'P','L','A','N','O','W','0','1'};
                    gX_U32 extent[2] = {width, height};
                    fwrite(magic, 1, sizeof(magic), file);
                    fwrite(extent, sizeof(gX_U32), 2, file);
                    fwrite(pixels, 4, (size_t)count, file);
                    fclose(file);
                } else {
                    gX_TraceLog_GFX(gX_LOG_WARNING,
                        "PLANAR_OWNER_DUMP: cannot open %s", dump);
                }
                gX_Free(pixels);
            }
        }
    }
}

//ai: opt-in native Hi-Z dump for the min-reduction known-answer gate.
//    Writes level 0 and every reduced level as R32F rows in GL readback order.
static gX_I0 gfx_hiz_dump_levels(gX_RendererGFX *gfx)
{
    const gX_I8 *path = getenv("GX_HIZ_DUMP");
    if (!path || !path[0]) return;
    if (!gfx || !gfx->ssr.hizInited || gfx->ssr.hizTex.id == 0
        || gfx->ssr.hizFbo == 0) return;

    FILE *file = fopen((const char *)path, "wb");
    if (!file)
    {
        gX_TraceLog_GFX(gX_LOG_WARNING, "HIZ_DUMP: cannot open %s", path);
        return;
    }
    gX_U32 width = maindata.renderWidth;
    gX_U32 height = maindata.renderHeight;
    gX_U32 levels = (gX_U32)gfx->ssr.hizLevels;
    gX_U8 magic[8] = {'H','I','Z','D','0','0','0','1'};
    fwrite(magic, sizeof(magic), 1, file);
    fwrite(&width, sizeof(width), 1, file);
    fwrite(&height, sizeof(height), 1, file);
    fwrite(&levels, sizeof(levels), 1, file);
    for (gX_I32 level = 0; level < gfx->ssr.hizLevels; level++)
    {
        gX_U32 levelWidth = width >> level;
        gX_U32 levelHeight = height >> level;
        if (levelWidth == 0) levelWidth = 1;
        if (levelHeight == 0) levelHeight = 1;
        gX_U64 count = (gX_U64)levelWidth * (gX_U64)levelHeight;
        gX_F32 *pixels = (gX_F32 *)gX_Malloc((gX_U32)(count * sizeof(gX_F32)));
        if (!pixels) break;
        gX_RHI_FBO_AttachTextureLevel(gfx->ssr.hizTex.id,
            gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D, level);
        if (!gX_RHI_ReadPixelsChecked(gfx->ssr.hizFbo, 1, 0, 0,
                levelWidth, levelHeight, gX_RHI_RED, gX_RHI_FLOAT, pixels)) {
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "HIZ_DUMP: readback rejected level=%d", level);
            gX_Free(pixels);
            break;
        }
        fwrite(&levelWidth, sizeof(levelWidth), 1, file);
        fwrite(&levelHeight, sizeof(levelHeight), 1, file);
        fwrite(pixels, sizeof(gX_F32), (size_t)count, file);
        gX_Free(pixels);
    }
    fclose(file);
}

static gX_I1 gfx_hiz_draw(gX_F32 width, gX_F32 height)
{
    while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
    gX_I1 accepted = gX_Drawing_DrawScreenQuad(0, 0, width, height);
    return accepted && gX_RHI_GetError() == gX_RHI_NO_ERROR;
}

gX_I1 gX_RendererGFX_SSR_HiZ_Chain(gX_RendererGFX *gfx)
{
    gfx->ssr.hizFresh = 0;
    if (!gfx->ssr.hizInited || gfx->ssr.hizTex.id == 0 || gfx->ssr.hizFbo == 0)
        return 0;
    if (!gfx->ssr.hizShader.loaded || !gfx->ssr.hizShader.shader.id)
        return 0;

    const gX_I8 *skipHook = getenv("GX_T_HIZ_SKIP_BUILD");
    const gX_I8 *skipFrameHook = getenv("GX_T_HIZ_SKIP_FRAME");
    const gX_I8 *failLevelHook = getenv("GX_T_HIZ_FAIL_LEVEL");
    const gX_I8 *failFrameHook = getenv("GX_T_HIZ_FAIL_FRAME");
    gX_I1 skip = (skipHook && skipHook[0] == '1')
        || (skipFrameHook && skipFrameHook[0]
            && maindata.frameCount == (gX_U64)strtoull(
                (const char *)skipFrameHook, NULL, 10));
    gX_I32 failLevel = (failLevelHook && failLevelHook[0])
        ? atoi((const char *)failLevelHook) : -1;
    gX_I1 failFrame = failFrameHook && failFrameHook[0]
        && maindata.frameCount == (gX_U64)strtoull(
            (const char *)failFrameHook, NULL, 10);
    gX_I1 failLevelActive = failLevel >= 0
        && (!(failFrameHook && failFrameHook[0]) || failFrame);
    const gX_I8 *trace = getenv("GX_T_HIZ_TRACE");

    gX_U32 w = maindata.renderWidth;
    gX_U32 h = maindata.renderHeight;
    gX_Batch_Flush();
    if (skip) {
        if (trace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "HIZ_BUILD: frame=%llu fresh=0 levels=%d skip=1",
                (unsigned long long)maindata.frameCount,
                gfx->ssr.hizLevels);
        return 0;
    }

    //ai: whole-chain save/restore — blend alpha, viewport, program, active
    //    texture, and the previous FBO must all survive the Hi-Z pass.
    gX_GL_State_Push();
    gX_Matrix savedProjection = gX_RHI_Matrix_GetProjection();
    gX_RHI_Disable(gX_RHI_BLEND);
    gX_I1 ok = 1;

    gX_Shader hz = gfx->ssr.hizShader.shader;
    gX_RHI_BindFBO(gfx->ssr.hizFbo);
    gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
    gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
    gX_RHI_Shader_Use(hz.id);
    gX_Shader_SetValue_TextureSlot(hz, gfx->ssr.hizDepthMapLoc, gfx->bloom.hdrScene.wrapper.rt.depth, gX_GFX_TEXUNIT_DEPTH);
    gX_Shader_SetValue_TextureSlot(hz, gfx->ssr.hizHizMapLoc, gfx->ssr.hizTex, gX_GFX_TEXUNIT_HIZ);

    //ai: GX-I130 — the exact 2x2/clamped-odd reduction is the default. The
    //    legacy reduction remains an explicit A/B control.
    gX_I1 hizScratchFix = 1;
    {
        const gX_I8 *hook = getenv("GX_SSR_HIZ_SCRATCH");
        if (hook && hook[0]) hizScratchFix = atoi((const char *)hook) != 0;
    }
    if (gfx->ssr.hizScratchModeLoc >= 0)
        gX_Shader_SetValue_Int(hz, gfx->ssr.hizScratchModeLoc,
            hizScratchFix ? 1 : 0);

    //opencode: level 0 — exact copy of the hdrScene depth
    gX_RHI_BindFBO(gfx->ssr.hizFbo);
    gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
    gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
    gX_RHI_FBO_AttachTextureLevel(gfx->ssr.hizTex.id, gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D, 0);
    gX_RHI_Viewport(0, 0, (gX_I32)w, (gX_I32)h);
    gX_Shader_SetValue_Int(hz, gfx->ssr.hizModeLoc, 0);
    gX_Shader_SetValue_Int(hz, gfx->ssr.hizSrcLevelLoc, 0);
    if (hizScratchFix)
        gX_RHI_Matrix_SetProjection(gX_Matrix_Ortho(
            0.0f, (gX_F32)w, (gX_F32)h, 0.0f, 0.0f, 1.0f));
    if (!gfx_hiz_draw((gX_F32)w, (gX_F32)h))
        ok = 0;

    if (ok && hizScratchFix)
    {
        //ai: reduce into scratch, then copy scratch into the destination mip.
        //    The admitted default still uses the legacy single-texture pass
        //    until the corrected chain clears the visual reflection suite.
        for (gX_I32 lvl = 1; lvl < gfx->ssr.hizLevels; lvl++)
        {
            if ((failLevelActive && lvl == failLevel) || failFrame) {
                ok = 0;
                break;
            }
            gX_U32 lw = ((gX_U32)w >> lvl) > 0 ? ((gX_U32)w >> lvl) : 1;
            gX_U32 lh = ((gX_U32)h >> lvl) > 0 ? ((gX_U32)h >> lvl) : 1;

            gX_RHI_Matrix_SetProjection(gX_Matrix_Ortho(
                0.0f, (gX_F32)lw, (gX_F32)lh, 0.0f, 0.0f, 1.0f));
            gX_RHI_BindFBO(gfx->ssr.hizScratchFbo);
            gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
            gX_RHI_FBO_AttachTextureLevel(gfx->ssr.hizScratchTex.id,
                gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D, 0);
            gX_RHI_Viewport(0, 0, (gX_I32)lw, (gX_I32)lh);
            gX_Shader_SetValue_TextureSlot(hz, gfx->ssr.hizHizMapLoc,
                gfx->ssr.hizTex, gX_GFX_TEXUNIT_HIZ);
            gX_Shader_SetValue_Int(hz, gfx->ssr.hizModeLoc, 1);
            gX_Shader_SetValue_Int(hz, gfx->ssr.hizSrcLevelLoc, lvl - 1);
            if (!gfx_hiz_draw((gX_F32)lw, (gX_F32)lh)) {
                ok = 0;
                break;
            }

            gX_RHI_BindFBO(gfx->ssr.hizFbo);
            gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
            gX_RHI_FBO_AttachTextureLevel(gfx->ssr.hizTex.id,
                gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D, lvl);
            gX_Shader_SetValue_TextureSlot(hz, gfx->ssr.hizHizMapLoc,
                gfx->ssr.hizScratchTex, gX_GFX_TEXUNIT_HIZ);
            gX_Shader_SetValue_Int(hz, gfx->ssr.hizModeLoc, 2);
            gX_Shader_SetValue_Int(hz, gfx->ssr.hizSrcLevelLoc, 0);
            if (!gfx_hiz_draw((gX_F32)lw, (gX_F32)lh)) {
                ok = 0;
                break;
            }
        }
    }
    else if (ok)
    {
        //ai: default legacy math, but feed every reduction from a scratch
        //    copy of the source mip so the attached Hi-Z texture is never
        //    sampled (undefined feedback). GX_SSR_HIZ_LEGACY_FEEDBACK=1 keeps
        //    the old same-texture sampling as an A/B control.
        const gX_I8 *feedbackHook = getenv("GX_SSR_HIZ_LEGACY_FEEDBACK");
        gX_I1 feedback = (feedbackHook && feedbackHook[0] == '1');
        if (getenv("GX_HIZ_ISOLATE_TRACE"))
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "HIZ_ISOLATE: feedback=%d levels=%d scratch_levels=%d",
                (gX_I32)feedback, gfx->ssr.hizLevels,
                gfx->ssr.hizLevels);
        for (gX_I32 lvl = 1; lvl < gfx->ssr.hizLevels; lvl++)
        {
            if ((failLevelActive && lvl == failLevel) || failFrame) {
                ok = 0;
                break;
            }
            gX_U32 lw = ((gX_U32)w >> lvl) > 0 ? ((gX_U32)w >> lvl) : 1;
            gX_U32 lh = ((gX_U32)h >> lvl) > 0 ? ((gX_U32)h >> lvl) : 1;
            gX_U32 sw = ((gX_U32)w >> (lvl - 1)) > 0
                ? ((gX_U32)w >> (lvl - 1)) : 1;
            gX_U32 sh = ((gX_U32)h >> (lvl - 1)) > 0
                ? ((gX_U32)h >> (lvl - 1)) : 1;
            if (!feedback)
            {
                gX_RHI_BindFBO(gfx->ssr.hizFbo);
                gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_RHI_FBO_AttachTextureLevel(gfx->ssr.hizTex.id,
                    gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D, lvl - 1);
                gX_RHI_BindFBO(gfx->ssr.hizScratchFbo);
                gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_RHI_FBO_AttachTextureLevel(gfx->ssr.hizScratchTex.id,
                    gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D, lvl - 1);
                gX_RHI_Viewport(0, 0, (gX_I32)sw, (gX_I32)sh);
                gX_RHI_Blit(gfx->ssr.hizFbo, gfx->ssr.hizScratchFbo,
                    0, 0, sw, sh, 0, 0, sw, sh,
                    gX_RHI_COLOR_BUFFER_BIT, gX_RHI_NEAREST);
                if (gX_RHI_GetError() != gX_RHI_NO_ERROR) {
                    ok = 0;
                    break;
                }
            }
            gX_RHI_BindFBO(gfx->ssr.hizFbo);
            gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
            gX_RHI_FBO_AttachTextureLevel(gfx->ssr.hizTex.id,
                gX_RHI_COLOR_ATTACHMENT0, gX_RHI_TEXTURE_2D, lvl);
            gX_RHI_Viewport(0, 0, (gX_I32)lw, (gX_I32)lh);
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT);
            if (gX_RHI_GetError() != gX_RHI_NO_ERROR) {
                ok = 0;
                break;
            }
            gX_Shader_SetValue_TextureSlot(hz, gfx->ssr.hizHizMapLoc,
                feedback ? gfx->ssr.hizTex : gfx->ssr.hizScratchTex,
                gX_GFX_TEXUNIT_HIZ);
            gX_Shader_SetValue_Int(hz, gfx->ssr.hizModeLoc, 1);
            gX_Shader_SetValue_Int(hz, gfx->ssr.hizSrcLevelLoc,
                lvl - 1);
            if (!gfx_hiz_draw((gX_F32)lw, (gX_F32)lh)) {
                ok = 0;
                break;
            }
        }
    }

    gfx_hiz_dump_levels(gfx);
    //ai: restore the RHI matrix stack, not only the backend projection saved
    //    by gX_GL_State_Push; otherwise later screen-quad passes inherit the
    //    last 1x1 Hi-Z ortho.
    gX_RHI_Matrix_SetProjection(savedProjection);
    gX_GL_State_Pop();
    gX_GL_DumpState("after_hiz_chain");
    gfx->ssr.hizFresh = ok;
    if (ok) gfx->ssr.hizFrame = maindata.frameCount;
    if (trace || !ok)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "HIZ_BUILD: frame=%llu fresh=%d levels=%d fail_level=%d fail_frame=%d",
            (unsigned long long)maindata.frameCount, (gX_I32)ok,
            gfx->ssr.hizLevels, failLevel, (gX_I32)failFrame);
    return ok;
}

//[ai: idea=GX-I364] preset/runtime and hook bounce fields share one clamp.
gX_I0 gX_RendererGFX_Draw_SSR(gX_RendererGFX *gfx)
{
    const DrawEnv *env = Draw_Env();
    gfx->ssr.drewThisFrame = 0;
    gfx->ssr.mapFrame = 0;
    //opencode: SSR — screen-space reflections pass
    //opencode: hunt - the M2-era !sceneHasPlanarRefl skip is GONE: it
    //   silently disabled the whole march (plus aux fallback, vp/invVP/
    //   planarVP uploads and every diagnostic mode) whenever any planar
    //   surface existed. The march runs whenever SSR is enabled; the
    //   composite's confidence-weighted replace blend lets march content
    //   win where confident and forward-planar show through elsewhere.
    //opencode: hunt - planar defer flag: 1 when a forward-planar mirror
    //   owns some surface, so confident march hits on plane pixels defer
    //   to the exact mirror (ssrPlanarDefer uniform, uploaded with the
    //   other SSR uniforms below).
    gX_I32 ssrPlanarDefer = 0;
    {
        //ai: GX-I209 P1-1 — defer belongs to a captured forward planar plane
        //    and needs the per-pixel owner map; proximity alone can suppress
        //    SSR on a nonreceiver or rejected sibling. The owner gate is the
        //    exact path, so the legacy approximation fails closed.
        if (gfx->state.ENABLE_PLANAR_REFLECTIONS
            && (gfx->reflection.planarOwnerGate
                || gfx->reflection.planarSsrFallback > 0)
            && gfx->reflection.planarCount > 0)
            ssrPlanarDefer = 1;
        //opencode: hunt - GX_T_DEFER forces the defer switch for A/B runs
        if (env->ssrDeferSet) ssrPlanarDefer = env->ssrDefer;
        //opencode: hunt - one-shot gate audit (dead visualizer triage)
        {
            static gX_I1 ssrGateAudit = 0;
            if (!ssrGateAudit) { ssrGateAudit = 1;
                gX_TraceLog(gX_LOG_NOTICE, "SSRAUDIT gate ssr=%d shloaded=%d maploaded=%d hiz=%d fresh=%d",
                    (int)gfx->state.ENABLE_SSR, (int)gfx->ssr.shader.loaded,
                    (int)gfx->ssr.map.wrapper.loadingState.loaded,
                    (int)gfx->ssr.hizInited, (int)gfx->ssr.hizFresh);
            }
        }
        if (
            gfx->state.ENABLE_SSR && gfx->ssr.shader.loaded && gfx->ssr.map.wrapper.loadingState.loaded &&
            gfx->ssr.hizInited && gfx->ssr.hizFresh)
        {
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        GX_PROFILE_ZONE_BEGIN("gfx:ssr");
        //opencode: SSR ray-march must WRITE (replace), not blend — the shader
        //   outputs non-premultiplied RGBA with alpha=confidence; GL blending
        //   would premultiply the map (composite then double-blends → dim
        //   reflections) and bleed stale pixels into the cleared target.
        GFX_BLEND_SEED("ssr");
        gX_RHI_BlendState ssrPB;
        gX_RHI_Blend_Save(&ssrPB);
        gX_RHI_Disable(gX_RHI_BLEND);
        gX_Drawing_BeginTexture(gfx->ssr.map.wrapper.rt);
            gX_Drawing_ClearBG((gX_Color){0,0,0,0});

            // Compute view-projection and inverse
            // (GX_PROFILE_ZONE_END at line 809 after the texture draw)
            gX_Matrix view = camera.renderView;
            //opencode: TAA jitter — reconstruction and taps share the
            //   jittered frame used by standard.vert.
            gX_Matrix projJ = gfx_projection_jittered(gfx, 0);
            gX_Matrix vp = gX_Matrix_Multiply(view, projJ);
            gX_Matrix invVP = gX_Matrix_Invert(vp);

            gX_Shader sha = gfx->ssr.shader.shader;
            gX_Drawing_BeginShader(sha);
            //ai: preserve legacy sky termination; only shared-hybrid SSR traverses background gaps.
            gX_Shader_SetValue_Int(sha,gfx->ssr.hybridGapTraversalLoc,
                renderer.state.raymarchDepth == 2);
            //opencode: bind uniforms AFTER BeginShader
            gX_Shader_SetValue_TextureSlot(sha, gfx->ssr.depthMapLoc, gfx->bloom.hdrScene.wrapper.rt.depth, gX_GFX_TEXUNIT_DEPTH);
            gX_Shader_SetValue_TextureSlot(sha, gfx->ssr.colorMapLoc, gfx->bloom.hdrScene.wrapper.rt.texture, gX_GFX_TEXUNIT_COLOR);
            //opencode: SSR normal target lives on a high texture unit; bind it
            //   through raw GL because raylib's rlSetTexture path is limited
            //   to units 0-11 on the supported GL configurations.
            gX_I1 normalFresh = gX_RendererGFX_SSR_NormalCurrent(
                &gfx->ssr, maindata.frameCount);
            if (normalFresh && gfx->ssr.normalMapLoc >= 0) {
                gX_RHI_Tex_BindOnUnit(gfx->ssr.normalMap.wrapper.rt.texture.id,
                    gX_GFX_TEXUNIT_SSR_NORMAL);
                gX_RHI_Shader_Use(sha.id);
                gX_RHI_UniformInt(gfx->ssr.normalMapLoc, gX_GFX_TEXUNIT_SSR_NORMAL);
                if (gfx->ssr.hasNormalMapLoc >= 0)
                    gX_RHI_UniformInt(gfx->ssr.hasNormalMapLoc, 1);
            } else if (gfx->ssr.hasNormalMapLoc >= 0) {
                gX_RHI_Shader_Use(sha.id);
                gX_RHI_UniformInt(gfx->ssr.hasNormalMapLoc, 0);
            }
#ifndef GX_LEAN_RELEASE
            if (getenv("GX_T_SSR_NORMAL_TRACE"))
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "SSR_NORMAL_BIND: frame=%llu fresh=%d bound=%d loc=%d",
                    (unsigned long long)maindata.frameCount,
                    (gX_I32)normalFresh,
                    (gX_I32)(normalFresh && gfx->ssr.normalMapLoc >= 0),
                    gfx->ssr.normalMapLoc);
#endif
            //ai: GX-I164 — receiver F0/source prepass.
            const gX_I8 *materialBindHook = getenv("GX_T_REFLECTION_MATERIAL_BIND");
            gX_I1 materialFresh = gX_RendererGFX_SSR_MaterialCurrent(
                &gfx->ssr, maindata.frameCount);
            gX_I1 materialBound = gfx->ssr.materialF0Enabled
                && materialFresh
                && !(materialBindHook && materialBindHook[0] == '0');
            if (materialBound && gfx->ssr.materialMapLoc >= 0) {
                gX_RHI_Tex_BindOnUnit(gfx->ssr.materialMap.wrapper.rt.texture.id,
                    gX_GFX_TEXUNIT_SSR_MATERIAL);
                gX_RHI_Shader_Use(sha.id);
                gX_RHI_UniformInt(gfx->ssr.materialMapLoc,
                    gX_GFX_TEXUNIT_SSR_MATERIAL);
                if (gfx->ssr.hasMaterialMapLoc >= 0)
                    gX_RHI_UniformInt(gfx->ssr.hasMaterialMapLoc, 1);
            } else if (gfx->ssr.hasMaterialMapLoc >= 0) {
                gX_RHI_Shader_Use(sha.id);
                gX_RHI_UniformInt(gfx->ssr.hasMaterialMapLoc, 0);
            }
            if (getenv("GX_T_REFLECTION_MATERIAL_TRACE"))
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "SSR_MATERIAL_BIND: frame=%llu has=%d f0=%d tex=%u",
                    (unsigned long long)maindata.frameCount,
                    (gX_I32)materialBound,
                    (gX_I32)(gfx->ssr.materialF0Enabled && materialFresh),
                    gfx->ssr.materialMap.wrapper.rt.texture.id);
            if (gfx->ssr.normalFallbackAngleLoc >= 0) {
                const gX_I8 *fallbackHook = getenv("GX_SSR_NORMAL_FALLBACK_DEG");
                if (fallbackHook && fallbackHook[0]) {
                    gX_F32 fallbackAngle = 0.0f;
                    fallbackAngle = (gX_F32)atof((const char *)fallbackHook) * gX_DEG2RAD;
                    if (fallbackAngle < 0.0f) fallbackAngle = 0.0f;
                    if (fallbackAngle > (90.0f * gX_DEG2RAD)) fallbackAngle = 90.0f * gX_DEG2RAD;
                    gX_RHI_Uniform_Float(gfx->ssr.normalFallbackAngleLoc, fallbackAngle);
                }
            }
            if (gfx->ssr.normalLiftModeLoc >= 0) {
                const gX_I8 *liftHook = getenv("GX_SSR_NORMAL_LIFTOFF_MODE");
                if (liftHook && liftHook[0]) {
                    gX_I32 liftMode = atoi((const char *)liftHook);
                    if (liftMode < 0) liftMode = 0;
                    if (liftMode > 4) liftMode = 4;
                    gX_RHI_UniformInt(gfx->ssr.normalLiftModeLoc, liftMode);
                }
            }
            if (gfx->ssr.normalLiftHybridAngleLoc >= 0) {
                const gX_I8 *hybridHook = getenv("GX_SSR_NORMAL_LIFTOFF_DEG");
                if (hybridHook && hybridHook[0]) {
                    gX_F32 hybridAngle = (gX_F32)atof((const char *)hybridHook) * gX_DEG2RAD;
                    if (hybridAngle < 0.0f) hybridAngle = 0.0f;
                    if (hybridAngle > (90.0f * gX_DEG2RAD)) hybridAngle = 90.0f * gX_DEG2RAD;
                    gX_RHI_Uniform_Float(gfx->ssr.normalLiftHybridAngleLoc, hybridAngle);
                }
            }
            if (gfx->ssr.normalAcceptModeLoc >= 0) {
                const gX_I8 *acceptHook = getenv("GX_SSR_NORMAL_ACCEPT_MODE");
                if (acceptHook && acceptHook[0]) {
                    gX_I32 acceptMode = atoi((const char *)acceptHook);
                    if (acceptMode < 0) acceptMode = 0;
                    if (acceptMode > 1) acceptMode = 1;
                    gX_RHI_UniformInt(gfx->ssr.normalAcceptModeLoc, acceptMode);
                }
            }
            //opencode: leave near-origin rejection enabled unless an edge-ray A/B opts out.
            if (gfx->ssr.selfPlaneRejectEnabledLoc >= 0) {
                const gX_I8 *selfPlaneHook = getenv("GX_SSR_SELFPLANE_REJECT");
                if (selfPlaneHook && selfPlaneHook[0]) {
                    gX_I32 selfPlaneEnabled = atoi((const char *)selfPlaneHook) != 0;
                    gX_RHI_UniformInt(gfx->ssr.selfPlaneRejectEnabledLoc, selfPlaneEnabled);
                }
            }
            if (gfx->ssr.hizMapLoc >= 0 && gfx->ssr.hizTex.id > 0)
                gX_Shader_SetValue_TextureSlot(sha, gfx->ssr.hizMapLoc, gfx->ssr.hizTex, gX_GFX_TEXUNIT_HIZ);
            {
                gX_I1 skyFresh = gX_RendererGFX_Sky_LutFresh(gfx, 0);
                if (gfx->ssr.skyLutMapLoc >= 0) {
                    gX_U32 skyTex = (skyFresh
                        && gfx->ssr.skyLut.wrapper.loadingState.loaded)
                        ? gfx->ssr.skyLut.wrapper.rt.texture.id
                        : gX_RHI_Tex_GetDefault();
                    if (skyTex != 0)
                        gX_Shader_SetValue_TextureSlot(sha,
                            gfx->ssr.skyLutMapLoc,
                            (gX_Texture){.id = skyTex},
                            gX_GFX_TEXUNIT_SKY_LUT);
                }
                if (gfx->ssr.hasSkyLutLoc >= 0)
                    gX_RHI_UniformInt(gfx->ssr.hasSkyLutLoc,
                        skyFresh ? 1 : 0);
                if (gfx->ssr.skyLutFallbackLoc >= 0)
                    gX_RHI_Uniform_Vec3(gfx->ssr.skyLutFallbackLoc,
                        gfx->sky.color.r / 255.0f,
                        gfx->sky.color.g / 255.0f,
                        gfx->sky.color.b / 255.0f);
            }
            //opencode: v0.1.11 — dynamic reflection cubemap as the env fallback
            //   (captures behind-camera geometry; sky LUT used only when unavailable)
            gX_I1 ssrHasEnv = (gfx->reflection.cubeUpdatedThisFrame && gfx->reflection.dynamicCubemap.id > 0);
            gX_Texture ssrEnvTex = gfx->reflection.dynamicCubemap;
            gX_I1 legacyProbe = 0;
            //ai: GX-I155 — preserve the HEAD grid-on/fallback-off route.
            if (!gfx->ssr.probeFallbackEnabled
                && gfx->reflection.probesReady
                && gfx->reflection.probeCount > 0) {
                gX_F32 bestD = -1.0f;
                for (gX_U32 epi = 0; epi < gfx->reflection.probeCount; epi++) {
                    gX_RendererGFX_Probe *ep = &gfx->reflection.probes[epi];
                    if (!ep->baked || ep->cube.id == 0) continue;
                    gX_F32v3 ed = gX_F32v3_Sub(camera.render3D.position, ep->pos);
                    gX_F32 dist = gX_F32v3_Length(ed);
                    if (bestD < 0.0f || dist < bestD) {
                        bestD = dist;
                        ssrEnvTex = ep->cube;
                    }
                }
                if (bestD >= 0.0f) {
                    ssrHasEnv = true;
                    legacyProbe = 1;
                }
            }
            //opencode: SSR lab - force the dynamic-cube miss path without
            //   changing the scene's forward reflection state.
            { const gX_I8 *se = getenv("GX_T_SSRENV"); if (se && se[0] == '0') ssrHasEnv = false; }
            if (gfx->ssr.envMapLoc >= 0) {
                //ai: GX-I108 — an active sampler must be complete even when
                //    the shader takes the no-env branch. Park the 1x1 dummy
                //    cube on the env unit; never leave a stale cube bound.
                gX_Texture envBind = ssrHasEnv
                    ? ssrEnvTex : gfx->ibl.dummyCubemap;
                if (envBind.id != 0)
                    gX_Shader_SetValue_CubemapSlot(sha,
                        gfx->ssr.envMapLoc, envBind,
                        gX_GFX_TEXUNIT_SSR_ENV);
                else
                    gX_Shader_SetValue_Int(sha, gfx->ssr.envMapLoc,
                        gX_GFX_TEXUNIT_SSR_ENV);
                if (getenv("GX_T_SSR_ENV_TRACE"))
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "SSR_ENV_BIND: frame=%llu hasEnv=%d dummy=%d "
                        "tex=%u unit=%u",
                        (unsigned long long)maindata.frameCount,
                        (gX_I32)ssrHasEnv,
                        (gX_I32)(envBind.id == gfx->ibl.dummyCubemap.id),
                        envBind.id, gX_GFX_TEXUNIT_SSR_ENV);
            }
            if (gfx->ssr.hasEnvMapLoc >= 0)
                gX_Shader_SetValue_Int(sha, gfx->ssr.hasEnvMapLoc, ssrHasEnv ? 1 : 0);
            //ai: GX-I155 — receiver-local probe fallback. The shader selects the
            //    nearest two baked probes per pixel and box-projects the exit
            //    ray; this is opt-in so the default dynamic/sky path is unchanged.
            {
                static const gX_U32 probeUnits[4] = {
                    gX_GFX_TEXUNIT_SSR_PROBE0, gX_GFX_TEXUNIT_SSR_PROBE1,
                    gX_GFX_TEXUNIT_SSR_PROBE2, gX_GFX_TEXUNIT_SSR_PROBE3};
                gX_RendererGFX_Probe *boundProbes[4] = {0};
                gX_U32 probeCount = 0;
                if (gfx->ssr.probeFallbackEnabled && gfx->reflection.probesReady) {
                    for (gX_U32 epi = 0; epi < gfx->reflection.probeCount
                        && probeCount < 4; epi++) {
                        gX_RendererGFX_Probe *ep = &gfx->reflection.probes[epi];
                        if (!ep->baked) continue;
                        if (ep->cube.id == 0) continue;
                        boundProbes[probeCount++] = ep;
                    }
                }
                gX_Texture probeFallback = gfx->ibl.dummyCubemap;
                if (probeCount > 0) probeFallback = boundProbes[0]->cube;
                for (gX_U32 pi = 0; pi < 4; pi++) {
                    gX_Texture cube = probeFallback;
                    gX_F32v3 pos = {0.0f, 0.0f, 0.0f};
                    if (pi < probeCount) {
                        cube = boundProbes[pi]->cube;
                        pos = boundProbes[pi]->pos;
                    }
                    if (cube.id > 0) {
                        gX_RHI_Tex_BindOnUnit(cube.id, probeUnits[pi]);
                        if (gfx->ssr.probeMapLoc[pi] >= 0) {
                            gX_RHI_Shader_Use(sha.id);
                            gX_RHI_UniformInt(gfx->ssr.probeMapLoc[pi],
                                (gX_I32)probeUnits[pi]);
                        }
                    }
                    if (gfx->ssr.probePosLoc[pi] >= 0)
                        gX_RHI_Uniform_Vec3(gfx->ssr.probePosLoc[pi],
                            pos.x, pos.y, pos.z);
                }
                if (gfx->ssr.probeCountLoc >= 0)
                    gX_RHI_UniformInt(gfx->ssr.probeCountLoc, (gX_I32)probeCount);
                if (gfx->ssr.probeBoxLoc >= 0)
                    gX_RHI_Uniform_Vec3(gfx->ssr.probeBoxLoc, 50.0f, 12.0f, 50.0f);
                if (getenv("GX_T_SSR_PROBE_TRACE"))
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "SSR_PROBE: frame=%llu enabled=%d ready=%d count=%u legacy=%d fallback=%u",
                        (unsigned long long)maindata.frameCount,
                        (gX_I32)gfx->ssr.probeFallbackEnabled,
                        (gX_I32)gfx->reflection.probesReady,
                        probeCount, (gX_I32)legacyProbe, probeFallback.id);
            }
            //opencode: M1-b — velocity.w glass flag for the env-escape
            //   (dedicated SSR unit: 21 collides with FOG_LUT later in
            //   this same draw; safe default when the map is missing =
            //   march everything, pre-M1-b).
            //ai: G07 — a retained warm map is not current data.
            gX_I1 velocityCurrent = gX_RendererGFX_Velocity_Current(
                &gfx->velocity, maindata.frameCount);
            if (getenv("GX_T_VELOCITY_ADMIT_TRACE"))
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "SSR_VELOCITY: frame=%llu admitted=%d written=%llu "
                    "hasPrev=%d loaded=%d",
                    (unsigned long long)maindata.frameCount,
                    (gX_I32)velocityCurrent,
                    (unsigned long long)gfx->velocity.writtenFrame,
                    (gX_I32)gfx->velocity.hasPrevVP,
                    (gX_I32)gfx->velocity.map.wrapper.loadingState.loaded);
            if (velocityCurrent) {
                gX_Shader_SetValue_TextureSlot(sha, gfx->ssr.velMapLoc,
                    gfx->velocity.map.wrapper.rt.texture, gX_GFX_TEXUNIT_SSR_VELOCITY);
                if (gfx->ssr.hasVelMapLoc >= 0)
                    gX_Shader_SetValue_Int(sha, gfx->ssr.hasVelMapLoc, 1);
            } else if (gfx->ssr.hasVelMapLoc >= 0) {
                gX_Shader_SetValue_Int(sha, gfx->ssr.hasVelMapLoc, 0);
            }
            {
                const gX_I8 *sg = getenv("GX_T_SSRGLASS");
                if (gfx->ssr.glassOnLoc >= 0)
                    gX_Shader_SetValue_Int(sha, gfx->ssr.glassOnLoc,
                        (sg && sg[0] == '0') ? 0 : 1);
            }
            //opencode: v0.3.8 - fog delta LUT binding (gated on fog being
            //   enabled: an unrendered LUT would add garbage to escapes)
            //ai: GX-I143 — SSR runs after the LUT producer and requires the
            //    current draw/generation; forward IBL keeps the age-one policy.
            gX_I1 ssrFogLut = gX_RendererGFX_FogVolume_LutCurrent(gfx);
            {
                const gX_I8 *fogTrace = getenv("GX_SSR_FOG_TRACE");
                if (fogTrace && fogTrace[0])
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "SSR_FOG_LUT current=%d age=%llu tex=%u",
                        (gX_I32)ssrFogLut,
                        (unsigned long long)(maindata.frameCount
                            >= gfx->ssr.fogLutFrame
                            ? maindata.frameCount - gfx->ssr.fogLutFrame
                            : 0),
                        (gX_U32)gfx->ssr.fogLutTexId);
            }
            if (ssrFogLut
                && gfx->ssr.fogLutMapLoc >= 0
                && gfx->ssr.fogLut.wrapper.loadingState.loaded) {
                gX_Shader_SetValue_TextureSlot(sha, gfx->ssr.fogLutMapLoc,
                    gfx->ssr.fogLut.wrapper.rt.texture, gX_GFX_TEXUNIT_FOG_LUT);
                gX_RHI_UniformInt(gfx->ssr.fogLutMapLoc, gX_GFX_TEXUNIT_FOG_LUT);
                if (gfx->ssr.hasFogLutLoc >= 0)
                    gX_RHI_UniformInt(gfx->ssr.hasFogLutLoc, 1);
            } else if (gfx->ssr.hasFogLutLoc >= 0) {
                gX_Shader_SetValue_Int(sha, gfx->ssr.hasFogLutLoc, 0);
            }
            if (gfx->ssr.edgeFadeLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.edgeFadeLoc, gfx->ssr.edgeFade);
            if (gfx->ssr.selfDepthFollowLoc >= 0)
            {
                gX_I32 follow = 1;
                const gX_I8 *followHook = getenv("GX_SSR_SELF_FOLLOW");
                if (followHook && followHook[0])
                    follow = atoi((const char *)followHook) != 0;
                gX_Shader_SetValue_Int(sha, gfx->ssr.selfDepthFollowLoc, follow);
            }
#ifndef GX_LEAN_RELEASE
            if (gfx->ssr.secondaryLegacyLoc >= 0)
            {
                const gX_I8 *legacyHook =
                    getenv("GX_T_SSR_SECONDARY_LEGACY");
                gX_Shader_SetValue_Int(sha, gfx->ssr.secondaryLegacyLoc,
                    legacyHook && legacyHook[0] == '1' ? 1 : 0);
            }
#endif
            if (gfx->ssr.maxBouncesLoc >= 0)
            {
                gX_I32 bounces = gX_RendererGFX_SSR_ClampMaxBounces(
                    gfx->ssr.maxBounces);
                const gX_I8 *bounceHook = getenv("GX_SSR_BOUNCES");
                if (bounceHook && bounceHook[0])
                    bounces = gX_RendererGFX_SSR_ParseMaxBounces(bounceHook);
                gX_Shader_SetValue_Int(sha, gfx->ssr.maxBouncesLoc, bounces);
            }
            if (gfx->ssr.bounceAttenLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.bounceAttenLoc,
                    gX_RendererGFX_SSR_ClampBounceAtten(gfx->ssr.bounceAtten));
            if (gfx->ssr.sunDirLoc >= 0)
                gX_Shader_SetValue_V3(sha, gfx->ssr.sunDirLoc, gX_F32v3_Scale(gfx->sun.dir, -1.0f));
            if (gfx->ssr.sunSizeLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.sunSizeLoc, 0.55f);
            //opencode: vec4 — the generic SetValues path uploads sunColor as a gX_Color
            if (gfx->ssr.sunColorLoc >= 0)
                gX_Shader_SetValue_Color(sha, gfx->ssr.sunColorLoc, (gX_Color){255, 242, 217, 255});
            //opencode: water exclusion — SSR must not paint over the water pass's
            //   own planar reflection
            gX_I1 ssrHasWater = (gfx->state.ENABLE_WATER && gfx->water.loadingstate.loaded);
            if (gfx->ssr.hasWaterLoc >= 0)
                gX_Shader_SetValue_Int(sha, gfx->ssr.hasWaterLoc, ssrHasWater ? 1 : 0);
            if (gfx->ssr.waterYLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.waterYLoc, gfx->water.planeHeight);
            if (gfx->ssr.waterHalfSizeLoc >= 0) {
                //ai: SSR follows the visible pool; the default plane keeps its
                //    legacy 0.5-unit raster margin instead of the 2-unit fade.
                gX_F32 ssrHalfSize = gfx->water.poolHalfSize
                    + GX_WATER_POOL_EDGE_MARGIN;
                gX_F32 planeHalfSize = GX_WATER_PLANE_SIZE_X * 0.5f + 0.5f;
                if (ssrHalfSize > planeHalfSize) ssrHalfSize = planeHalfSize;
                gX_Shader_SetValue_Float(sha, gfx->ssr.waterHalfSizeLoc,
                    ssrHalfSize);
            }
            if (gfx->ssr.waterCenterLoc >= 0)
                gX_Shader_SetValue_V2(sha, gfx->ssr.waterCenterLoc,
                    gfx->water.poolCenter);
            //opencode: v0.1.15 — water SSR wave/ripple uniforms (analytic normal).
            //   Wave dirs/params match water_upload_uniforms (dirs in radians).
            if (ssrHasWater) {
                //ai: GX-I364 — upload all authored waves; SSR ray math keeps
                //    its three-broad-wave cap while ownership matches water.vert.
                if (gfx->ssr.waterWaveCountLoc >= 0) {
                    gX_I32 waveCount = gfx->water.waveCount;
                    if (waveCount < 0) waveCount = 0;
                    if (waveCount > GX_WATER_MAX_WAVES)
                        waveCount = GX_WATER_MAX_WAVES;
                    gX_Shader_SetValue_Int(sha, gfx->ssr.waterWaveCountLoc,
                        waveCount);
                }
                if (gfx->ssr.waterTimeLoc >= 0)
                    gX_Shader_SetValue_Float(sha, gfx->ssr.waterTimeLoc, (gX_F32)maindata.simulationTime);
                for (gX_I32 wi = 0; wi < gfx->water.waveCount && wi < GX_WATER_MAX_WAVES; wi++) {
                    gX_F32v2 wdir = { cosf(gfx->water.waveDirections[wi]), sinf(gfx->water.waveDirections[wi]) };
                    if (gfx->ssr.waterWaveDirsLoc >= 0)
                        gX_Shader_SetValue_V2(sha, gfx->ssr.waterWaveDirsLoc + wi, wdir);
                    if (gfx->ssr.waterWaveAmpsLoc >= 0)
                        gX_Shader_SetValue_Float(sha, gfx->ssr.waterWaveAmpsLoc + wi, gfx->water.waveAmplitudes[wi]);
                    if (gfx->ssr.waterWaveFreqsLoc >= 0)
                        gX_Shader_SetValue_Float(sha, gfx->ssr.waterWaveFreqsLoc + wi, gfx->water.waveFrequencies[wi]);
                    if (gfx->ssr.waterWaveSpeedsLoc >= 0)
                        gX_Shader_SetValue_Float(sha, gfx->ssr.waterWaveSpeedsLoc + wi, gfx->water.waveSpeeds[wi]);
                    if (gfx->ssr.waterWaveSteepsLoc >= 0)
                        gX_Shader_SetValue_Float(sha, gfx->ssr.waterWaveSteepsLoc + wi, gfx->water.waveSteepness[wi]);
                }
                if (gfx->ssr.waterRippleCountLoc >= 0)
                    gX_Shader_SetValue_Int(sha, gfx->ssr.waterRippleCountLoc, gfx->water.rippleCount);
                if (gfx->ssr.waterRippleHeightScaleLoc >= 0)
                    gX_Shader_SetValue_Float(sha, gfx->ssr.waterRippleHeightScaleLoc,
                        gfx->water.rippleHeightScale);
                for (gX_I32 ri = 0; ri < gfx->water.rippleCount && ri < GX_WATER_MAX_RIPPLES; ri++) {
                    if (gfx->ssr.waterRipplePosLoc >= 0)
                        gX_Shader_SetValue_V2(sha, gfx->ssr.waterRipplePosLoc + ri, gfx->water.ripplePos[ri]);
                    if (gfx->ssr.waterRippleAmpLoc >= 0)
                        gX_Shader_SetValue_Float(sha, gfx->ssr.waterRippleAmpLoc + ri, gfx->water.rippleAmp[ri]);
                    if (gfx->ssr.waterRippleRadiusLoc >= 0)
                        gX_Shader_SetValue_Float(sha, gfx->ssr.waterRippleRadiusLoc + ri, gfx->water.rippleRadius[ri]);
                    if (gfx->ssr.waterRipplePhaseLoc >= 0)
                        gX_Shader_SetValue_Float(sha, gfx->ssr.waterRipplePhaseLoc + ri, gfx->water.ripplePhase[ri]);
                }
            }
            gX_Shader_SetValue_Matrix(sha, gfx->ssr.vpLoc, vp);
            gX_Shader_SetValue_Matrix(sha, gfx->ssr.invVPLoc, invVP);
            gX_Shader_SetValue_V3(sha, gfx->ssr.camPosLoc, camera.render3D.position);
            if (gfx->ssr.reducedLoc >= 0)
                gX_Shader_SetValue_Int(sha, gfx->ssr.reducedLoc,
                    gfx->ssr.map.wrapper.width < maindata.renderWidth ? 1 : 0);
            if (gfx->ssr.maxStepsLoc >= 0)
                gX_Shader_SetValue_Int(sha, gfx->ssr.maxStepsLoc, gfx->ssr.maxSteps);
            if (gfx->ssr.stepSizeLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.stepSizeLoc, gfx->ssr.stepSize);
            if (gfx->ssr.maxDistanceLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.maxDistanceLoc,
                    gX_RendererGFX_SSR_ClampMaxDistance(gfx->ssr.maxDistance));
            if (gfx->ssr.depthBiasLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.depthBiasLoc, gfx->ssr.depthBias);
            if (gfx->ssr.opacityLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.opacityLoc, gfx->ssr.opacity);
            if (gfx->ssr.roughnessLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.roughnessLoc, gfx->ssr.roughness);
            if (gfx->ssr.maxLodLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.maxLodLoc, gfx->ssr.maxLod);
            if (gfx->ssr.maxDepthDeltaLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.maxDepthDeltaLoc, gfx->ssr.maxDepthDelta);
            //opencode: preserve the existing range scale; allow opt-in distance sweeps.
            if (gfx->ssr.maxDepthDistanceScaleLoc >= 0) {
                const gX_I8 *distanceScaleHook = getenv("GX_T_MAXDEPTH_SCALE");
                if (distanceScaleHook && distanceScaleHook[0]) {
                    gX_F32 distanceScale = (gX_F32)atof((const char *)distanceScaleHook);
                    if (distanceScale < 0.0f) distanceScale = 0.0f;
                    if (distanceScale > 4.0f) distanceScale = 4.0f;
                    gX_Shader_SetValue_Float(sha, gfx->ssr.maxDepthDistanceScaleLoc, distanceScale);
                }
            }
            if (gfx->ssr.worldGapThresholdLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.worldGapThresholdLoc, gfx->ssr.worldGapThreshold);
            if (gfx->ssr.finalDepthThresholdLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.finalDepthThresholdLoc, gfx->ssr.finalDepthThreshold);
            if (gfx->ssr.hitFacingThresholdLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.hitFacingThresholdLoc, gfx->ssr.hitFacingThreshold);
            //opencode: v0.3.4-auxview - bind the mirrored-camera RT so SSR
            //   miss pixels on flat dominant planes can route there instead
            //   of the parallax-less env cubemap. UVs are the unflipped
            //   projective mapping (same convention as the verified direct
            //   path; the old y-flip compensated upside-down RT content and
            //   re-inverts it now that the fill winding is fixed). Opt-out
            //   via GX_PLANAR_AUX=0 (env fallback, v0.6.26 look).
            //ai: one aux RT can represent only one plane. Multi-plane scenes
            //    must fall through to env for non-planar SSR receivers rather
            //    than sampling plane 0 as if it were their own plane.
            //ai: GX-I168 phase 2 — aux receives only a validated plane-0
            //    tuple. Pair A/B keeps its dedicated history binding; an
            //    incomplete regular capture disables aux instead of aliasing.
            gX_RendererGFX_PlanarCapture planarCapture0 = {0};
            gX_I1 planarCapture0Valid =
                gX_RendererGFX_Planar_GetCapture(gfx, 0, &planarCapture0);
            //ai: GX-I202 — an incomplete/odd-resize pair must not supply
            //    SSR aux/defer from A; forward binding already requires the
            //    current committed pair.
            gX_I1 planarPairAux = gfx->reflection.planarCount == 0
                && gX_RendererGFX_Mirror_Current(gfx);
            gX_I1 planarAuxValid = planarCapture0Valid || planarPairAux;
            gX_I1 planarAuxOn = gfx->reflection.planarCount <= 1
                && planarAuxValid;
            {
                const char *ae = getenv("GX_PLANAR_AUX");
                if (ae != NULL && ae[0] == '0') planarAuxOn = 0;
            }
            //ai: GX-I364 — exact owner-map authority is independent of plane
            //    0/pair aux admission; per-pixel defer also requires a current
            //    capture bit in the shader.
            gX_I1 ownerGateOn = gfx->reflection.planarOwnerGate;
            gX_I1 fallbackOn = gfx->reflection.planarSsrFallback > 0;
            gX_I1 exactOwnerMode = ownerGateOn || fallbackOn;
            gX_I1 ownerMapReady = exactOwnerMode
                && gfx->reflection.planarOwner.wrapper.loadingState.loaded
                && gfx->reflection.planarOwnerFrame == maindata.frameCount;
            if (getenv("GX_T_PLANAR_FALLBACK_NOMAP"))
                ownerMapReady = 0;
            gX_I1 hasPlanarOwner = ssrPlanarDefer
                && (exactOwnerMode ? ownerMapReady : planarAuxValid);
            //ai: GX-I155 — planar suppression follows a current forward-planar
            //    capture, not the optional aux view.
            //ai: GX-I201 — use the validated plane-0/pair tuple, not a
            //    sibling plane's fill flag. A rejected plane must keep SSR.
            //ai: GX-I201 — the defer test needs the current plane even when
            //    the optional aux view is off; otherwise a vertical/tilted
            //    mirror tests the default horizontal plane and keeps SSR.
            {
                gX_F32 ownerPlaneD = 0.0f;
                gX_F32v3 ownerPlaneN = {0.0f, 1.0f, 0.0f};
                if (planarCapture0Valid) {
                    ownerPlaneD = planarCapture0.dist;
                    ownerPlaneN = planarCapture0.normal;
                } else if (planarPairAux) {
                    ownerPlaneD = gfx->reflection.planarDist[0];
                    ownerPlaneN = gfx->reflection.planarNormal[0];
                    const gX_I8 *legacyPair = getenv(
                        "GX_T_SSR_AUX_PAIR_LEGACY");
                    if (legacyPair && legacyPair[0] == '1') {
                        ownerPlaneD = gfx->reflection.planeDist;
                        ownerPlaneN = gfx->reflection.planeNormal;
                    }
                }
                if (planarAuxValid) {
                    if (gfx->ssr.planeDistLoc >= 0)
                        gX_Shader_SetValue_Float(sha, gfx->ssr.planeDistLoc,
                            ownerPlaneD);
                    if (gfx->ssr.planeNormalLoc >= 0)
                        gX_Shader_SetValue_V3(sha, gfx->ssr.planeNormalLoc,
                            ownerPlaneN);
                }
            }
            if (gfx->ssr.hasPlanarOwnerLoc >= 0)
                gX_Shader_SetValue_Int(sha, gfx->ssr.hasPlanarOwnerLoc,
                    hasPlanarOwner ? 1 : 0);
#ifndef GX_LEAN_RELEASE
            if (getenv("GX_SSR_AUX_TRACE"))
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "SSR_OWNER: frame=%llu planes=%d capture0=%d "
                    "auxValid=%d owner=%d defer=%d state=%d gate=%d "
                    "ownerMap=%d exactOwner=%d",
                    (unsigned long long)maindata.frameCount,
                    gfx->reflection.planarCount, planarCapture0Valid,
                    planarAuxValid, hasPlanarOwner ? 1 : 0, ssrPlanarDefer,
                    (gX_I32)gfx->state.ENABLE_PLANAR_REFLECTIONS,
                    (gX_I32)gfx->reflection.planarOwnerGate,
                    ownerMapReady ? 1 : 0, exactOwnerMode ? 1 : 0);
#endif
            //ai: GX-I168 phase 1 — bind the visible owner mask to SSR.
            //    Missing/stale owner data keeps the gate on with no map so
            //    the shader fails closed instead of sampling plane 0.
            {
                if (gfx->ssr.planarOwnerGateLoc >= 0)
                    gX_Shader_SetValue_Int(sha,
                        gfx->ssr.planarOwnerGateLoc, ownerGateOn ? 1 : 0);
                if (gfx->ssr.hasPlanarOwnerMapLoc >= 0)
                    gX_Shader_SetValue_Int(sha,
                        gfx->ssr.hasPlanarOwnerMapLoc,
                        ownerMapReady ? 1 : 0);
                if (gfx->ssr.planarOwnerIdLoc >= 0)
                    gX_Shader_SetValue_Int(sha,
                        gfx->ssr.planarOwnerIdLoc, 1);
                // The terminal hit reuses the corrected F0/premultiplied
                // response; without that opt-in the legacy alpha path would
                // apply the receiver weight twice. Fail closed, not weaker.
                gX_I1 coverageReady =
                    gfx->reflection.planarCoverageEnabled;
                gX_I32 captureMask = 0;
                gX_Matrix captureVP[GFX_PLANAR_MAX];
                for (gX_I32 plane = 0; plane < GFX_PLANAR_MAX; plane++)
                    captureVP[plane] = gX_Matrix_Identity();
                for (gX_I32 plane = 0; plane < GFX_PLANAR_MAX; plane++) {
                    gX_RendererGFX_PlanarCapture capture = {0};
                    if (!gX_RendererGFX_Planar_GetCapture(
                            gfx, plane, &capture)) continue;
                    captureMask |= 1 << plane;
                    captureVP[plane] = capture.mvp;
                    if (!fallbackOn) continue;
                    gX_U32 coverageDepth =
                        gfx->reflection.planarCoverageDepthTex[plane];
                    if (coverageDepth == 0
                        || gfx->reflection.planarCoverageWidth[plane]
                            != capture.width
                        || gfx->reflection.planarCoverageHeight[plane]
                            != capture.height
                        || gfx->reflection.planarCoverageFrame[plane]
                            != maindata.frameCount)
                        coverageReady = 0;
                }
                gX_I1 fallbackEffective = fallbackOn && ownerMapReady
                    && gfx->ssr.materialF0Enabled
                    && gX_RendererGFX_SSR_MaterialCurrent(
                        &gfx->ssr, maindata.frameCount)
                    && coverageReady;
                if (gfx->ssr.planarSsrFallbackLoc >= 0)
                    gX_Shader_SetValue_Int(sha,
                        gfx->ssr.planarSsrFallbackLoc,
                        fallbackEffective
                            ? gfx->reflection.planarSsrFallback : 0);
                if (gfx->ssr.curvedOwnerFallbackLoc >= 0) {
                    const gX_I8 *curvedHook = getenv("GX_T_CURVED_OWNER_FALLBACK");
                    gX_I1 curvedOn = curvedHook && curvedHook[0]
                        && strcmp((const char *)curvedHook, "0") != 0;
                    gX_Shader_SetValue_Int(sha,
                        gfx->ssr.curvedOwnerFallbackLoc, curvedOn ? 1 : 0);
                }
                if (fallbackEffective && gfx->ssr.planarCaptureVPLoc >= 0)
                    gX_RHI_UniformMatrix(gfx->ssr.planarCaptureVPLoc,
                        (gX_U32)GFX_PLANAR_MAX, 1, &captureVP[0].m0);
                if (fallbackEffective) {
                    const gX_I8 *covPlaneHook =
                        getenv("GX_T_PLANAR_FALLBACK_COVERAGE_PLANE");
                    gX_I32 forcedCov = (covPlaneHook && covPlaneHook[0])
                        ? atoi((const char *)covPlaneHook) : -1;
                    if (forcedCov < 0 || forcedCov >= GFX_PLANAR_MAX)
                        forcedCov = -1;
                    for (gX_I32 plane = 0; plane < GFX_PLANAR_MAX; plane++) {
                        gX_U32 coverageDepth =
                            gfx->reflection.planarCoverageDepthTex[plane];
                        if (forcedCov >= 0)
                            coverageDepth =
                                gfx->reflection.planarCoverageDepthTex[forcedCov];
                        if (coverageDepth == 0
                            || gfx->ssr.planarCoverageLoc[plane] < 0)
                            continue;
                        gX_RHI_Tex_BindOnUnit(coverageDepth,
                            (gX_U32)(gX_GFX_TEXUNIT_PLANAR_COVERAGE_BASE
                                + plane));
                        gX_Shader_SetValue_Int(sha,
                            gfx->ssr.planarCoverageLoc[plane],
                            gX_GFX_TEXUNIT_PLANAR_COVERAGE_BASE + plane);
                    }
                }
                {
                    const gX_I8 *maskHook =
                        getenv("GX_T_PLANAR_FALLBACK_MASK");
                    if (maskHook && maskHook[0])
                        captureMask = atoi((const char *)maskHook);
                }
                if (gfx->ssr.planarCaptureMaskLoc >= 0)
                    gX_Shader_SetValue_Int(sha,
                        gfx->ssr.planarCaptureMaskLoc, captureMask);
                if (ownerMapReady
                    && gfx->ssr.planarOwnerMapLoc >= 0) {
                    gX_Shader_SetValue_TextureSlot(sha,
                        gfx->ssr.planarOwnerMapLoc,
                        gfx->reflection.planarOwner.wrapper.rt.texture,
                        gX_GFX_TEXUNIT_PLANAR_OWNER_SSR);
                }
                if (getenv("GX_T_PLANAR_SSR_FALLBACK_TRACE"))
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "PLANAR_SSR_FALLBACK: frame=%llu enabled=%d map=%d "
                        "f0=%d coverage=%d capture_mask=0x%x defer=%d "
                        "planar=%d owner=%d",
                        (unsigned long long)maindata.frameCount,
                        fallbackEffective ? 1 : 0, ownerMapReady ? 1 : 0,
                        gfx->ssr.materialF0Enabled ? 1 : 0,
                        coverageReady ? 1 : 0, (gX_U32)captureMask,
                        ssrPlanarDefer,
                        gfx->reflection.planarCount,
                        (gX_I32)gfx->reflection.filledThisFrame);
            }
            if (gfx->ssr.receiverF0ResponseLoc >= 0)
                gX_Shader_SetValue_Int(sha, gfx->ssr.receiverF0ResponseLoc,
                    (gfx->ssr.materialF0Enabled
                        && gX_RendererGFX_SSR_MaterialCurrent(
                            &gfx->ssr, maindata.frameCount)) ? 1 : 0);
            if (gfx->ssr.captureExposureLoc >= 0)
                gX_Shader_SetValue_Float(sha, gfx->ssr.captureExposureLoc,
                    gfx->reflection.captureExposureEnabled
                        ? gfx->state.exposure : 1.0f);
            {
                const gX_I8 *auxTrace = getenv("GX_SSR_AUX_TRACE");
                if (auxTrace && auxTrace[0])
                {
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "SSR_AUX planes=%d enabled=%d filled=%d valid=%d",
                        gfx->reflection.planarCount,
                        (planarAuxOn && gfx->state.ENABLE_SSR_AUXVIEW) ? 1 : 0,
                        (gX_I32)gfx->reflection.filledThisFrame,
                        planarAuxValid ? 1 : 0);
                }
            }
            if (planarAuxOn && gfx->state.ENABLE_SSR_AUXVIEW
                && gfx->ssr.planarMapLoc >= 0) {
                gX_Texture ptex = {0};
                gX_U32 depthTex = 0;
                gX_Matrix planeMvp = gX_Matrix_Identity();
                gX_F32 planeD = 0.0f;
                gX_F32v3 planeN = {0.0f, 1.0f, 0.0f};
                if (planarCapture0Valid) {
                    ptex = planarCapture0.color;
                    depthTex = planarCapture0.depthTex;
                    planeMvp = planarCapture0.mvp;
                    planeD = planarCapture0.dist;
                    planeN = planarCapture0.normal;
                } else {
                    // Pair A/B legacy history target.
                    ptex = gfx->reflection.planar.wrapper.rt.texture;
                    depthTex = g_planarDepthTex;
                    planeMvp = gfx->reflection.mvp;
                    //ai: GX-I176 C02 — pair aux must use A's own current n,d;
                    //    the shared planeNormal/Dist end with B after the pair
                    //    loop. The legacy hook keeps the mixed control.
                    planeD = gfx->reflection.planarDist[0];
                    planeN = gfx->reflection.planarNormal[0];
                    {
                        const gX_I8 *legacyPair = getenv(
                            "GX_T_SSR_AUX_PAIR_LEGACY");
                        if (legacyPair && legacyPair[0] == '1') {
                            planeD = gfx->reflection.planeDist;
                            planeN = gfx->reflection.planeNormal;
                        }
                    }
                }
                gX_Shader_SetValue_TextureSlot(sha, gfx->ssr.planarMapLoc,
                    ptex, gX_GFX_TEXUNIT_SSR_PLANAR);
                //opencode: audit — planar depth validity mask: empty mirror
                //   pixels (depth clear = far) fall through to env instead of
                //   painting the clear color as a brown veil / dark tiles.
                if (gfx->ssr.planarDepthMapLoc >= 0 && depthTex > 0) {
                    gX_Texture pdtex = {0};
                    pdtex.id = depthTex;
                    pdtex.width = (gX_I16)maindata.renderWidth;
                    pdtex.height = (gX_I16)maindata.renderHeight;
                    gX_Shader_SetValue_TextureSlot(sha, gfx->ssr.planarDepthMapLoc,
                        pdtex, gX_GFX_TEXUNIT_SSR_PLANAR_DEPTH);
                }
                if (gfx->ssr.hasPlanarDepthLoc >= 0)
                    gX_Shader_SetValue_Int(sha, gfx->ssr.hasPlanarDepthLoc,
                        (depthTex > 0) ? 1 : 0);
                if (gfx->ssr.hasPlanarLoc >= 0)
                    gX_Shader_SetValue_Int(sha, gfx->ssr.hasPlanarLoc, 1);
                gX_Shader_SetValue_Matrix(sha, gfx->ssr.planarVPLoc,
                    planeMvp);
                if (gfx->ssr.planeDistLoc >= 0)
                    gX_Shader_SetValue_Float(sha, gfx->ssr.planeDistLoc,
                        planeD);
                if (gfx->ssr.planeNormalLoc >= 0)
                    gX_Shader_SetValue_V3(sha, gfx->ssr.planeNormalLoc,
                        planeN);
                if (getenv("GX_SSR_AUX_TRACE"))
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "SSR_AUX_TUPLE: pair=%d n=(%.3f,%.3f,%.3f) d=%.3f",
                        planarPairAux ? 1 : 0, planeN.x, planeN.y, planeN.z,
                        planeD);
            } else if (gfx->ssr.hasPlanarLoc >= 0) {
                gX_Shader_SetValue_Int(sha, gfx->ssr.hasPlanarLoc, 0);
            }
            //opencode: hunt - planar defer switch (unconditional: governs
            //   march hits whether or not the aux fallback is armed)
            if (gfx->ssr.planarDeferLoc >= 0)
                gX_Shader_SetValue_Int(sha, gfx->ssr.planarDeferLoc, ssrPlanarDefer);
            //opencode: SSR debug mode — 0=normal, 1=normals, 2=reflectDir, 3=depth,
            //   4=hitQuality, 5=stateMachine, 7=confidence
            //   ssrDebugMode > 0 overrides SHOW_SSR_VISUALIZER for AI probing
            gX_I32 dbgMode = (gfx->state.ssrDebugMode > 0) ? gfx->state.ssrDebugMode :
                             (gfx->state.SHOW_SSR_VISUALIZER ? 1 : 0);
            //ai: fixed-camera route attribution hook for the SSR audit gate.
            {
                const gX_I8 *dbgHook = getenv("GX_T_SSRDEBUG");
                if (dbgHook && dbgHook[0]) dbgMode = atoi((const char *)dbgHook);
            }
            //opencode: hunt - one-shot debug-path audit (dead visualizer triage)
            {
                static gX_I1 dbgAudited = 0;
                if (!dbgAudited) { dbgAudited = 1;
                    gX_TraceLog(gX_LOG_NOTICE, "SSRAUDIT state=%d loc=%d prog=%u",
                        (int)dbgMode, (int)gfx->ssr.debugModeLoc,
                        (unsigned)gfx->ssr.shader.shader.id);
                }
            }
            if (gfx->ssr.debugModeLoc >= 0)
                gX_Shader_SetValue_Int(sha, gfx->ssr.debugModeLoc, dbgMode);
            //ai: bind the same GTAO term the forward PBR path uses. Unit 12
            //    is free inside the SSR pass (depth/color/hiz/env/planar use
            //    3/4/22/24/30); raw bind because raylib's slot path stops at 11.
            {
                static gX_I1 specResolved = 0;
                static gX_F32 specStrength = 0.0f;
                static gX_F32 specForceAO = -1.0f;
                if (!specResolved) {
                    specResolved = 1;
                    const gX_I8 *hook = getenv("GX_T_SPECOCCL_SSR");
                    if (!hook || !hook[0]) hook = getenv("GX_T_SPECOCCL");
                    if (hook && hook[0]) specStrength = (gX_F32)atof((const char *)hook);
                    if (specStrength < 0.0f) specStrength = 0.0f;
                    if (specStrength > 1.0f) specStrength = 1.0f;
                    hook = getenv("GX_T_SPECOCCL_FORCE_AO");
                    if (hook && hook[0]) specForceAO = (gX_F32)atof((const char *)hook);
                    if (specForceAO < 0.0f) specForceAO = -1.0f;
                    if (specForceAO > 1.0f) specForceAO = 1.0f;
                }
                if (gfx->ssr.specularOcclusionLoc >= 0)
                    gX_Shader_SetValue_Float(sha, gfx->ssr.specularOcclusionLoc,
                        specStrength);
                if (gfx->ssr.specularOcclusionForceAOLoc >= 0)
                    gX_Shader_SetValue_Float(sha, gfx->ssr.specularOcclusionForceAOLoc,
                        specForceAO);
                gX_Texture aoTex = {0};
                gX_I1 aoOn = 0;
                if (gfx->state.ENABLE_SSAO
                    && gfx->ssao.blurMap.wrapper.loadingState.loaded) {
                    aoTex = gfx->ssao.blurMap.wrapper.rt.texture;
                    aoOn = (aoTex.id > 0) ? 1 : 0;
                }
                //ai: keep the sampler valid even when the branch is disabled
                //    (unit 0 would otherwise collide with a material texture).
                gX_Texture bindTex = aoOn
                    ? aoTex : gfx->bloom.hdrScene.wrapper.rt.texture;
                if (gfx->ssr.ssaoMapLoc >= 0 && bindTex.id > 0) {
                    gX_RHI_Tex_BindOnUnit(bindTex.id, gX_GFX_TEXUNIT_SSAO);
                    gX_RHI_Shader_Use(sha.id);
                    gX_RHI_UniformInt(gfx->ssr.ssaoMapLoc, gX_GFX_TEXUNIT_SSAO);
                }
                if (gfx->ssr.enableSpecularOcclusionLoc >= 0)
                    gX_RHI_UniformInt(gfx->ssr.enableSpecularOcclusionLoc, aoOn);
            }
            //opencode: GLFW — use direct GL quad instead of rlgl batch
            const gX_I8 *marchFailHook = getenv("GX_T_SSR_MARCH_FAIL");
            const gX_I8 *marchFailFrameHook = getenv("GX_T_SSR_MARCH_FAIL_FRAME");
            gX_I1 marchFail = (marchFailHook && marchFailHook[0] == '1')
                || (marchFailFrameHook && marchFailFrameHook[0]
                    && maindata.frameCount == (gX_U64)strtoull(
                        (const char *)marchFailFrameHook, NULL, 10));
            gX_I1 marchAccepted = 0;
            //ai: GX-I201 — source-map mode records the committed-route bit in
            //    the SSR map depth. GL_ALWAYS plus a write on every fragment
            //    keeps the bit current without a separate depth clear.
            gX_I1 routeDepth = gfx->ssr.sourceMapEnabled
                && gfx->ssr.map.wrapper.rt.depth.id > 0;
            gX_I1 prevDepthTest = gX_RHI_IsEnabled(gX_RHI_DEPTH_TEST);
            gX_I1 prevDepthMask = 1;
            gX_I32 prevDepthFunc = gX_RHI_LESS;
            if (routeDepth) {
                gX_RHI_GetBooleanv(gX_RHI_DEPTH_WRITEMASK, &prevDepthMask);
                gX_RHI_GetIntegerv(gX_RHI_DEPTH_FUNC, &prevDepthFunc);
                gX_RHI_Enable(gX_RHI_DEPTH_TEST);
                gX_RHI_Depth_Func(gX_RHI_ALWAYS);
                gX_RHI_Depth_Write(1);
            }
//[ai: idea=GX-I364] setup/pending/draw-reject acceptance controls.
#ifndef GX_LEAN_RELEASE
            if (env->ssrMarchSetupErrorSet
                && maindata.frameCount == env->ssrMarchSetupErrorAt)
                gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION);
#endif
            gX_U32 setupError = gX_RHI_GetError();
            if (setupError != gX_RHI_NO_ERROR)
                while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            gX_I1 attemptDraw = setupError == gX_RHI_NO_ERROR;
#ifndef GX_LEAN_RELEASE
            if (attemptDraw && marchFail)
                gX_Drawing_RejectNextScreenQuad();
#else
            if (marchFail) attemptDraw = 0;
#endif
            if (attemptDraw) {
                gX_U32 rejectsBefore = gX_RHI_Validate_DrawRejects();
#ifndef GX_LEAN_RELEASE
                if (env->ssrMarchPendingErrorSet
                    && maindata.frameCount == env->ssrMarchPendingErrorAt)
                    gX_RHI_ActiveTexture(0xFFFF);
#endif
                gX_U32 pendingBefore = gX_RHI_Validate_PendingErrors();
                gX_I1 drawSubmitted = gX_Drawing_DrawScreenQuad(0, 0,
                    (gX_F32)gfx->ssr.map.wrapper.width,
                    (gX_F32)gfx->ssr.map.wrapper.height);
                gX_U32 rejects = gX_RHI_Validate_DrawRejects() - rejectsBefore;
                gX_U32 pendingErrors =
                    gX_RHI_Validate_PendingErrors() - pendingBefore;
                gX_U32 glError = gX_RHI_GetError();
                marchAccepted = drawSubmitted && rejects == 0
                    && pendingErrors == 0 && glError == gX_RHI_NO_ERROR;
            }
            if (routeDepth) {
                gX_RHI_Depth_Func((gX_U32)prevDepthFunc);
                gX_RHI_Depth_Write(prevDepthMask);
                if (!prevDepthTest) gX_RHI_Disable(gX_RHI_DEPTH_TEST);
            }
            gX_Drawing_EndShader();
        gX_Drawing_EndTexture();
        if (marchAccepted && gX_RHI_GetError() != gX_RHI_NO_ERROR)
            marchAccepted = 0;
        gfx->ssr.drewThisFrame = marchAccepted;
        gfx->ssr.mapFrame = marchAccepted ? maindata.frameCount : 0;
        gX_RHI_Blend_Restore(&ssrPB);
        GFX_BLEND_TRACE("ssr");
        GX_PROFILE_ZONE_END("gfx:ssr");
        if (env->ssrMarchTrace || !marchAccepted)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "SSR_MARCH: frame=%llu accepted=%d fresh=%d",
                (unsigned long long)maindata.frameCount,
                (gX_I32)marchAccepted, (gX_I32)gfx->ssr.hizFresh);
        } else {
            //opencode: v0.1.24 — skipped frames must clear the flag so the
            //   composite pass never blends stale map content (black-frame bug)
            gfx->ssr.drewThisFrame = 0;
            if (env->ssrMarchTrace)
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "SSR_MARCH: frame=%llu accepted=0 fresh=%d skipped=1",
                    (unsigned long long)maindata.frameCount,
                    (gX_I32)gfx->ssr.hizFresh);
            gX_TraceLog_GFX(gX_LOG_DEBUG, "SSR draw: SKIPPED (enable=%d shader=%d rt=%d loaded=%d)",
                gfx->state.ENABLE_SSR, gfx->ssr.shader.loaded,
                gfx->ssr.map.wrapper.loadingState.loaded, gfx->ssr.shader.shader.id);
        }
    }
//[ai: idea=GX-I364] rejected-map poison witness with state restore/readback.
#ifndef GX_LEAN_RELEASE
    if (!gfx->ssr.drewThisFrame && gfx->state.ENABLE_SSR
        && env->ssrMapPoisonRejectSet
        && maindata.frameCount == env->ssrMapPoisonRejectAt
        && gfx->ssr.map.wrapper.loadingState.loaded
        && gfx->ssr.map.wrapper.rt.id != 0)
    {
        gX_I1 scissorWas = gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST);
        gX_I32 scissorBox[4] = {0, 0, 0, 0};
        gX_RHI_GetIntegerv(gX_RHI_SCISSOR_BOX, scissorBox);
        gX_F32 clearWas[4] = {0.0f, 0.0f, 0.0f, 0.0f};
        gX_RHI_GetFloatv(gX_RHI_COLOR_CLEAR_VALUE, clearWas);
        gX_Drawing_BeginTexture(gfx->ssr.map.wrapper.rt);
        gX_Drawing_ClearBG((gX_Color){255, 0, 255, 255});
        gX_Drawing_EndTexture();
        gX_RHI_ClearColor(clearWas[0], clearWas[1], clearWas[2],
            clearWas[3]);
        gX_RHI_Scissor(scissorBox[0], scissorBox[1], scissorBox[2],
            scissorBox[3]);
        if (scissorWas) gX_RHI_Enable(gX_RHI_SCISSOR_TEST);
        else gX_RHI_Disable(gX_RHI_SCISSOR_TEST);
        gX_I1 scissorNow = gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST);
        gX_I32 boxNow[4] = {0, 0, 0, 0};
        gX_RHI_GetIntegerv(gX_RHI_SCISSOR_BOX, boxNow);
        gX_F32 clearNow[4] = {0.0f, 0.0f, 0.0f, 0.0f};
        gX_RHI_GetFloatv(gX_RHI_COLOR_CLEAR_VALUE, clearNow);
        gX_I1 restored = scissorNow == scissorWas
            && boxNow[0] == scissorBox[0] && boxNow[1] == scissorBox[1]
            && boxNow[2] == scissorBox[2] && boxNow[3] == scissorBox[3]
            && fabsf(clearNow[0] - clearWas[0]) <= 1.0e-6f
            && fabsf(clearNow[1] - clearWas[1]) <= 1.0e-6f
            && fabsf(clearNow[2] - clearWas[2]) <= 1.0e-6f
            && fabsf(clearNow[3] - clearWas[3]) <= 1.0e-6f;
        gX_F32 pixel[4] = {0.0f, 0.0f, 0.0f, 0.0f};
        gX_I1 readOk = gX_RHI_ReadPixelsChecked(
            gfx->ssr.map.wrapper.rt.id, 1, 0, 0, 1, 1, gX_RHI_RGBA,
            gX_RHI_FLOAT, pixel);
        gX_I1 poisonOk = restored && readOk && pixel[0] > 0.9f
            && pixel[1] < 0.1f && pixel[2] > 0.9f && pixel[3] > 0.9f;
        if (poisonOk)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "SSR_MAP_POISON: frame=%llu phase=rejected-map ok=1 "
                "r=%.3f g=%.3f b=%.3f a=%.3f restored=1",
                (unsigned long long)maindata.frameCount,
                pixel[0], pixel[1], pixel[2], pixel[3]);
        else
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "SSR_MAP_POISON_FAIL: frame=%llu phase=rejected-map ok=0 "
                "read=%d restored=%d r=%.3f g=%.3f b=%.3f a=%.3f",
                (unsigned long long)maindata.frameCount,
                (gX_I32)readOk, (gX_I32)restored,
                pixel[0], pixel[1], pixel[2], pixel[3]);
    }
#endif
}

//ai: GX-I215 — opt-in scene-depth state witness around translucent stages.
#ifndef GX_LEAN_RELEASE
static gX_I0 gfx_transparent_depth_trace(gX_RenderTexture *target,
    const gX_I8 *stage, gX_U32 objects)
{
    const gX_I8 *hook = getenv("GX_T_TRANSPARENT_DEPTH_TRACE");
    if (!hook || hook[0] != '1' || !target || target->id == 0) return;
    const gX_I8 *frameHook = getenv("GX_T_TRANSPARENT_DEPTH_FRAME");
    gX_U64 frame = frameHook && frameHook[0]
        ? (gX_U64)strtoull((const char *)frameHook, NULL, 10)
        : maindata.frameCount;
    if (maindata.frameCount != frame) return;
    gX_U32 width = (gX_U32)target->texture.width;
    gX_U32 height = (gX_U32)target->texture.height;
    if (width == 0 || height == 0) return;
    size_t count = (size_t)width * (size_t)height;
    gX_F32 *pixels = (gX_F32 *)malloc(count * sizeof(gX_F32));
    if (!pixels) return;
    if (!gX_RHI_ReadPixelsChecked(target->id, 0, 0, 0, width, height,
            gX_RHI_DEPTH_COMPONENT, gX_RHI_FLOAT, pixels)) {
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "TRANSPARENT_DEPTH: frame=%llu stage=%s readback=0",
            (unsigned long long)maindata.frameCount,
            stage ? stage : (const gX_I8 *)"?");
        free(pixels);
        return;
    }
    gX_U64 hash = 1469598103934665603ULL;
    gX_U64 nonfar = 0;
    for (size_t i = 0; i < count; i++) {
        gX_U32 bits = 0;
        memcpy(&bits, &pixels[i], sizeof(bits));
        hash ^= bits;
        hash *= 1099511628211ULL;
        if (pixels[i] < 0.999999f) nonfar++;
    }
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "TRANSPARENT_DEPTH: frame=%llu stage=%s hash=%016llx nonfar=%llu "
        "objects=%u",
        (unsigned long long)maindata.frameCount,
        stage ? stage : (const gX_I8 *)"?",
        (unsigned long long)hash, (unsigned long long)nonfar, objects);
    free(pixels);
}
#endif

//ai: GX-I215 F06 — the nearest-distance key uses the full SRT world AABB so
//    rotated and negatively scaled transparent geometry sorts like it draws.
static gX_F32 gfx_transparent_nearest_distance2(
    const gX_RendererGFX_Model *model, gX_F32v3 camPos)
{
    if (!model->aabbValid) {
        gX_F32v3 delta = gX_F32v3_Sub(model->params.pos, camPos);
        return gX_F32v3_Dot(delta, delta);
    }
    gX_Matrix world = gX_RendererGFX_Model_WorldMatrix(model);
    gX_F32 mn[3] = {INFINITY, INFINITY, INFINITY};
    gX_F32 mx[3] = {-INFINITY, -INFINITY, -INFINITY};
    for (gX_U32 corner = 0; corner < 8; corner++) {
        gX_F32v3 point = {
            (corner & 1) ? model->aabbMax[0] : model->aabbMin[0],
            (corner & 2) ? model->aabbMax[1] : model->aabbMin[1],
            (corner & 4) ? model->aabbMax[2] : model->aabbMin[2]};
        point = gX_F32v3_Transform(point, world);
        mn[0] = fminf(mn[0], point.x);
        mn[1] = fminf(mn[1], point.y);
        mn[2] = fminf(mn[2], point.z);
        mx[0] = fmaxf(mx[0], point.x);
        mx[1] = fmaxf(mx[1], point.y);
        mx[2] = fmaxf(mx[2], point.z);
    }
    gX_F32 dx = (camPos.x < mn[0]) ? mn[0] - camPos.x : (camPos.x > mx[0]) ? camPos.x - mx[0] : 0.0f;
    gX_F32 dy = (camPos.y < mn[1]) ? mn[1] - camPos.y : (camPos.y > mx[1]) ? camPos.y - mx[1] : 0.0f;
    gX_F32 dz = (camPos.z < mn[2]) ? mn[2] - camPos.z : (camPos.z > mx[2]) ? camPos.z - mx[2] : 0.0f;
    return dx*dx + dy*dy + dz*dz;
}

//opencode: mark the complete refraction-background copy before transparent samples.
//ai: all active refractive surfaces, including full opacity, draw only after the same-frame copy.
gX_I0 gX_RendererGFX_Draw_Transparent(gX_RendererGFX *gfx)
{
    GFX_BLEND_SEED("transparent");
    gfx->debugVis.refractionReady = false;
    gfx->debugVis.glassRecordFrame = 0;
    gX_RenderTexture *transparentTarget = gX_RendererGFX_Feature_SceneColorTarget(gfx);
    if (!transparentTarget) return;
    gX_I1 glassDebug = gX_RendererGFX_GlassRecordAdmitted();
    gX_RendererGFX_RenderTexture *glassRecord = &gfx->debugVis.glassRecord;
    gX_I1 glassRecordLoaded = glassDebug
        && glassRecord->wrapper.loadingState.loaded
        && glassRecord->wrapper.rt.id != 0
        && glassRecord->wrapper.rt.texture.id != 0
        && glassRecord->wrapper.rt.depth.id != 0
        && glassRecord->wrapper.rt.texture.width == (gX_U32)maindata.renderWidth
        && glassRecord->wrapper.rt.texture.height == (gX_U32)maindata.renderHeight;

    //opencode: refractive/transparent pass — depth-sorted back-to-front
    {
        GX_PROFILE_ZONE_BEGIN("gfx:transparent");
        // Copy scene to refraction background texture
        //opencode: Phase 1b — skip the full-res copy when no refractive
        //   model exists (sole readers are refractive models, model.c:748).
        {
            gX_I1 needRefraction = 0;
            GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, rm) {
                if (!needRefraction && rm->loaded && rm->params.enableRefraction) needRefraction = 1;
            }
            if (needRefraction && gfx->debugVis.refractionBg.wrapper.loadingState.loaded
                && gfx->bloom.hdrScene.wrapper.loadingState.loaded
                && gfx->debugVis.refractionBg.wrapper.rt.id > 0
                && gfx->bloom.hdrScene.wrapper.rt.id > 0
                && gfx->debugVis.refractionBg.wrapper.rt.texture.id > 0
                && gfx->bloom.hdrScene.wrapper.rt.texture.id > 0
                && gfx->debugVis.refractionBg.wrapper.rt.texture.id != gfx->bloom.hdrScene.wrapper.rt.texture.id
                && gfx->debugVis.refractionBg.wrapper.rt.id != gfx->bloom.hdrScene.wrapper.rt.id
                && gfx->debugVis.refractionBg.wrapper.rt.texture.width == gfx->bloom.hdrScene.wrapper.rt.texture.width
                && gfx->debugVis.refractionBg.wrapper.rt.texture.height == gfx->bloom.hdrScene.wrapper.rt.texture.height)
            {
                gX_Batch_Flush();
                gX_I32 Read = 0, Draw = 0;
                gX_RHI_GetIntegerv(gX_RHI_READ_FRAMEBUFFER_BINDING, &Read);
                gX_RHI_GetIntegerv(gX_RHI_DRAW_FRAMEBUFFER_BINDING, &Draw);
                gX_I1 Scissor = gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST);
                gX_RHI_Disable(gX_RHI_SCISSOR_TEST);
                gX_U32 Width = gfx->bloom.hdrScene.wrapper.rt.texture.width;
                gX_U32 Height = gfx->bloom.hdrScene.wrapper.rt.texture.height;
#ifndef GX_LEAN_RELEASE
                const gX_I8 *refractionFail =
                    getenv("GX_T_REFRACTION_BLIT_FAIL");
                const gX_I8 *refractionFailFrame =
                    getenv("GX_T_REFRACTION_BLIT_FAIL_FRAME");
                gX_I1 forceFail = (refractionFail && refractionFail[0] == '1')
                    || (refractionFailFrame && refractionFailFrame[0]
                        && maindata.frameCount == (gX_U64)strtoull(
                            (const char *)refractionFailFrame, NULL, 10));
                while (!forceFail && gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
#endif
                gX_I1 blitOk = 0;
#ifndef GX_LEAN_RELEASE
                if (!forceFail)
#endif
                {
                    gX_RHI_Blit(gfx->bloom.hdrScene.wrapper.rt.id, gfx->debugVis.refractionBg.wrapper.rt.id,
                        0, 0, Width, Height, 0, 0, Width, Height, gX_RHI_COLOR_BUFFER_BIT, gX_RHI_NEAREST);
                    blitOk = gX_RHI_GetError() == gX_RHI_NO_ERROR;
                }
                gX_RHI_BindReadFBO((gX_U32)Read);
                gX_RHI_BindDrawFBO((gX_U32)Draw);
                if (Scissor) gX_RHI_Enable(gX_RHI_SCISSOR_TEST);
                if (blitOk)
                {
                    gX_RHI_BufferAudit_MarkFullWrite(
                        gfx->debugVis.refractionBg.wrapper.rt.id,
                        gX_RHI_COLOR_BUFFER_BIT);
                    gfx->debugVis.refractionReady = true;
                }
                if (getenv("GX_T_REFRACTION_TRACE") || !blitOk)
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "REFRACTION_BG: frame=%llu accepted=%d",
                        (unsigned long long)maindata.frameCount,
                        (gX_I32)blitOk);
            }
        }

        // Collect transparent models and sort by camera distance (back-to-front)
        gX_RendererGFX_Model *modelPtrs = (gX_RendererGFX_Model*)gfx->models.data;
        gX_U32 transparentIndices[gX_GFX_MAX_TRANSPARENT];
        gX_F32 transparentDists[gX_GFX_MAX_TRANSPARENT];
        gX_U32 transparentCount = 0;

        gX_F32v3 camPos = camera.render3D.position;
        for (gX_U32 mi = 0; mi < gfx->models.amount && transparentCount < gX_GFX_MAX_TRANSPARENT; mi++)
        {
            if (!gfx->models.meta[mi].USED || !modelPtrs[mi].loaded) continue;
            if (!gfx_glass_post_capture(modelPtrs[mi].params.enableRefraction,
                modelPtrs[mi].params.enableBlending, modelPtrs[mi].params.blendOpacity,
                gfx->state.shaderQuality)) continue;
            //opencode: sort by squared distance to the NEAREST point of the
            //   world-space AABB — model-center distance mis-orders large
            //   transparent objects (wide buildings, tall glass walls) when
            //   the camera is near or inside their footprint, causing wrong
            //   overlap at scene boundaries.
            transparentDists[transparentCount] =
                gfx_transparent_nearest_distance2(&modelPtrs[mi], camPos);
            transparentIndices[transparentCount] = mi;
            transparentCount++;
        }

        // Bubble sort by distance (farthest first — small N, simple sort)
        for (gX_U32 a = 0; a < transparentCount; a++)
        {
            for (gX_U32 b = a + 1; b < transparentCount; b++)
            {
                if (transparentDists[a] < transparentDists[b])
                {
                    gX_F32 tmpD = transparentDists[a];
                    transparentDists[a] = transparentDists[b];
                    transparentDists[b] = tmpD;
                    gX_U32 tmpI = transparentIndices[a];
                    transparentIndices[a] = transparentIndices[b];
                    transparentIndices[b] = tmpI;
                }
            }
        }

        //ai: GX-I192 — the record is a private cleared target. A rejected
        //    pre-glass copy leaves it at the unambiguous zero record, while
        //    ordinary transparency still draws below.
        gX_I1 recordAccepted = 0;
        gX_U32 recordDraws = 0;
        if (glassRecordLoaded)
        {
            gX_I1 prevScissor = gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST);
            if (prevScissor) gX_RHI_Disable(gX_RHI_SCISSOR_TEST);
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            gX_Drawing_BeginTexture(glassRecord->wrapper.rt);
                gX_RHI_ClearColor(0.0f, 0.0f, 0.0f, 0.0f);
                gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT);
            gX_Drawing_EndTexture();
            gX_I1 recordClear = gX_RHI_GetError() == gX_RHI_NO_ERROR;
            gX_I1 recordDepth = 1;
            if (recordClear && gfx->debugVis.refractionReady)
            {
                gX_I32 Read = 0, Draw = 0;
                gX_RHI_GetIntegerv(gX_RHI_READ_FRAMEBUFFER_BINDING, &Read);
                gX_RHI_GetIntegerv(gX_RHI_DRAW_FRAMEBUFFER_BINDING, &Draw);
                gX_RHI_BindReadFBO(gfx->bloom.hdrScene.wrapper.rt.id);
                gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_RHI_BindDrawFBO(glassRecord->wrapper.rt.id);
                gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_I1 complete = gX_RHI_FBO_IsComplete();
                gX_U32 Width = gfx->bloom.hdrScene.wrapper.rt.texture.width;
                gX_U32 Height = gfx->bloom.hdrScene.wrapper.rt.texture.height;
                while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
                gX_RHI_Blit(gfx->bloom.hdrScene.wrapper.rt.id,
                    glassRecord->wrapper.rt.id, 0, 0, Width, Height,
                    0, 0, Width, Height, gX_RHI_DEPTH_BUFFER_BIT,
                    gX_RHI_NEAREST);
                recordDepth = complete
                    && gX_RHI_GetError() == gX_RHI_NO_ERROR;
                gX_RHI_BindDrawFBO((gX_U32)Draw);
                gX_RHI_BindReadFBO((gX_U32)Read);
            }
            gX_I1 recordDrawOk = 1;
            if (recordClear && recordDepth && gfx->debugVis.refractionReady
                && transparentCount > 0)
            {
                gX_RHI_BlendState prevBlend;
                gX_RHI_Blend_Save(&prevBlend);
                gX_I1 prevDepthMask = 1;
                gX_I1 prevDepthTest = gX_RHI_IsEnabled(gX_RHI_DEPTH_TEST);
                gX_RHI_GetBooleanv(gX_RHI_DEPTH_WRITEMASK, &prevDepthMask);
                gX_RHI_Enable(gX_RHI_BLEND);
                gX_RHI_Blend_Func_Separate(gX_RHI_ONE, gX_RHI_ZERO,
                    gX_RHI_ONE, gX_RHI_ZERO);
                gX_RHI_Enable(gX_RHI_DEPTH_TEST);
                gfx->state.glassRecordPass = 1;
                while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
                gX_Drawing_BeginTexture(glassRecord->wrapper.rt);
                    gX_Drawing_Begin3D(camera.render3D);
                    gX_RHI_Depth_Write(0);
                    for (gX_U32 ti = 0; ti < transparentCount; ti++)
                    {
                        gX_U32 mi = transparentIndices[ti];
                        if (!modelPtrs[mi].params.enableRefraction) continue;
                        if (!gX_RendererGFX_Model_Draw(
                                &modelPtrs[mi], gfx, false))
                            recordDrawOk = 0;
                        recordDraws++;
                    }
                    gX_Drawing_End3D();
                gX_Drawing_EndTexture();
                gfx->state.glassRecordPass = 0;
                recordDrawOk = recordDrawOk
                    && gX_RHI_GetError() == gX_RHI_NO_ERROR;
                gX_RHI_Blend_Restore(&prevBlend);
                gX_RHI_Depth_Write(prevDepthMask);
                if (!prevDepthTest) gX_RHI_Disable(gX_RHI_DEPTH_TEST);
            }
            recordAccepted = recordClear && recordDepth && recordDrawOk;
            if (recordAccepted)
                gfx->debugVis.glassRecordFrame = maindata.frameCount;
            if (getenv("GX_T_GLASS_RECORD_TRACE") || !recordAccepted)
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "GLASS_RECORD: frame=%llu copy=%d clear=%d depth=%d "
                    "draws=%u transparent=%u accepted=%d",
                    (unsigned long long)maindata.frameCount,
                    (gX_I32)gfx->debugVis.refractionReady,
                    (gX_I32)recordClear, (gX_I32)recordDepth,
                    recordDraws, transparentCount, (gX_I32)recordAccepted);
            if (prevScissor) gX_RHI_Enable(gX_RHI_SCISSOR_TEST);
        }
        else if (glassDebug)
        {
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "GLASS_RECORD: frame=%llu loaded=0 transparent=%u accepted=0",
                (unsigned long long)maindata.frameCount, transparentCount);
        }

        // Draw transparent models back-to-front.
        if (transparentCount > 0)
        {
#ifndef GX_LEAN_RELEASE
            gfx_transparent_depth_trace(transparentTarget, "beauty_before",
                transparentCount);
#endif
            gX_RHI_BlendState prevBlend;
            gX_RHI_Blend_Save(&prevBlend);
            gX_I1 prevDepthMask = 1;
            gX_I1 prevDepthTest = gX_RHI_IsEnabled(gX_RHI_DEPTH_TEST);
            gX_RHI_GetBooleanv(gX_RHI_DEPTH_WRITEMASK, &prevDepthMask);
            gX_RHI_Enable(gX_RHI_BLEND);
            //ai: the isolated record owns the replace policy; beauty keeps
            //    ordinary alpha blending even in the debug arm.
            gX_RHI_Blend_Func_Separate(gX_RHI_SRC_ALPHA,
                gX_RHI_ONE_MINUS_SRC_ALPHA, gX_RHI_SRC_ALPHA,
                gX_RHI_ONE_MINUS_SRC_ALPHA);

            gX_RHI_Enable(gX_RHI_DEPTH_TEST);
            gX_Drawing_BeginTexture(*transparentTarget);
            gX_Drawing_Begin3D(camera.render3D);
            //ai: GX-I215 — Begin3D re-enables depth writes; transparent
            //    beauty must not write scene depth for SSR/AO/DOF/TAA.
            gX_RHI_Depth_Write(0);

            for (gX_U32 ti = 0; ti < transparentCount; ti++)
            {
                gX_U32 mi = transparentIndices[ti];
                gX_RendererGFX_Model_Draw(&modelPtrs[mi], gfx, false);
            }

            gX_Drawing_End3D();
            gX_Drawing_EndTexture();
#ifndef GX_LEAN_RELEASE
            gfx_transparent_depth_trace(transparentTarget, "beauty_after",
                transparentCount);
#endif

            //opencode: M1 - roughness-alpha repair pass. Pass 1 leaves
            //   blended opacity in hdrScene alpha, which SSR reads as
            //   roughness (pxRough corruption). Pass 2 rewrites alpha with
            //   material roughness: RGB preserved (ZERO/ONE), alpha replaced
            //   (ONE/ZERO). The roughnessAlpha uniform makes standard.frag
            //   emit ssrRoughness while keeping pass-1 coverage exactly
            //   (same blendOpacity -> same alpha-test). Same back-to-front
            //   order, so the front surface's roughness wins. Depth test
            //   unchanged (no write), so identical pixels are covered.
            gfx->state.transparentRoughnessPass = 1;
            {
#ifndef GX_LEAN_RELEASE
                gfx_transparent_depth_trace(transparentTarget, "repair_before",
                    transparentCount);
#endif
                gX_Drawing_BeginTexture(*transparentTarget);
                gX_Drawing_Begin3D(camera.render3D);
                //ai: GX-I215 — the repair pass owns its blend policy and
                //    depth mask: preserve RGB, replace alpha, never write
                //    depth.
                gX_RHI_Enable(gX_RHI_BLEND);
                gX_RHI_Blend_Func_Separate(gX_RHI_ZERO, gX_RHI_ONE,
                    gX_RHI_ONE, gX_RHI_ZERO);
                gX_RHI_Depth_Write(0);
                for (gX_U32 ti = 0; ti < transparentCount; ti++) {
                    gX_U32 mi = transparentIndices[ti];
                    gX_RendererGFX_Model_Draw(&modelPtrs[mi], gfx, false);
                }
                gX_Drawing_End3D();
                gX_Drawing_EndTexture();
            }
#ifndef GX_LEAN_RELEASE
            gfx_transparent_depth_trace(transparentTarget, "repair_after",
                transparentCount);
#endif
            gfx->state.transparentRoughnessPass = 0;

            if (!prevDepthTest) gX_RHI_Disable(gX_RHI_DEPTH_TEST);
            gX_RHI_Blend_Restore(&prevBlend);
            gX_RHI_Depth_Write(prevDepthMask);
        }
        gfx->debugVis.refractionReady = false;
        GX_PROFILE_ZONE_END("gfx:transparent");
    }
    GFX_BLEND_TRACE("transparent");

}

gX_I0 gX_RendererGFX_Draw_Decals(gX_RendererGFX *gfx)
{

    //opencode: decal draw — alpha-blended quads for bullet holes, blood, etc.
    if (gfx->state.ENABLE_DECALS && gfx->decals.amount > 0)
    {
        GX_PROFILE_ZONE_BEGIN("gfx:decals");
#ifndef GX_LEAN_RELEASE
        gX_RenderTexture *decalDepthTarget =
            gX_RendererGFX_Feature_SceneColorTarget(gfx);
        gfx_transparent_depth_trace(decalDepthTarget, "decals_before",
            gfx->decals.amount);
#endif
        gX_RHI_BlendState prevBlend;
        gX_RHI_Blend_Save(&prevBlend);
        gX_I1 prevDepthTest = gX_RHI_IsEnabled(gX_RHI_DEPTH_TEST);
        gX_I1 prevDepthMask = 1;
        gX_RHI_GetBooleanv(gX_RHI_DEPTH_WRITEMASK, &prevDepthMask);
        gX_RHI_Enable(gX_RHI_DEPTH_TEST);
        gX_RHI_Depth_Write(0);
        gX_RHI_Enable(gX_RHI_BLEND);
        gX_RHI_Blend_Func_Separate(gX_RHI_SRC_ALPHA, gX_RHI_ONE_MINUS_SRC_ALPHA, gX_RHI_SRC_ALPHA, gX_RHI_ONE_MINUS_SRC_ALPHA);
        gX_Drawing_Begin3D(camera.render3D);
        //ai: GX-I215 — decals must not write scene depth after Begin3D.
        gX_RHI_Depth_Write(0);
        //opencode: draw through the GFX main shader (marker pattern), NOT
        //   the default material: DrawModelEx binds the default program and
        //   leaks it, darkening every later pass (verified in-capture), and
        //   reads stale rlgl matrices the RHI migration no longer maintains.
        //   Raw draws keep the active program; uploads are explicit below.
        gX_Shader sha = gfx->shader.shader;
        gX_RendererGFX_ShaderLocs *locs = &gfx->shader.locations;
        gX_RHI_Shader_Use(sha.id);
#ifndef GX_LEAN_RELEASE
        gX_U32 decalsDrawn = 0;
#endif
        GX_HEAP_FOREACH(gfx->decals, gX_RendererGFX_Decal, d) {
            gX_Model decalCopy = gfx->decalQuad;
            //opencode: decal transform via Multiply constructors (same
            //   idiom as the light markers - hand-written brace literals
            //   scramble translation: gX_Matrix stores column-major with
            //   interleaved slots m0,m4,m8,m12.., so a row-major literal
            //   strands pos in the perspective row and T reads (0,0,0)).
            //   Align quad +Y onto the decal normal (axis-angle; identity
            //   when aligned, 180 deg about X when opposed), spin around
            //   the normal, scale, translate. det>0 throughout.
            gX_F32v3 yAxis = {0.0f, 1.0f, 0.0f};
            gX_F32v3 axis = gX_F32v3_Cross(yAxis, d->normal);
            gX_Matrix align = gX_Matrix_Identity();
            if (gX_F32v3_Dot(axis, axis) > 0.000001f) {
                axis = gX_F32v3_Normalize(axis);
                align = gX_Matrix_Rotate(axis, gX_F32v3_Angle(yAxis, d->normal));
            } else if (d->normal.y < 0.0f) {
                align = gX_Matrix_Rotate((gX_F32v3){1.0f, 0.0f, 0.0f}, 3.14159265f);
            }
            gX_Matrix spin = gX_Matrix_Rotate(d->normal, d->rotation);
            gX_Matrix smat = gX_Matrix_Scale(d->size, d->size, d->size);
            gX_Matrix tmat = gX_Matrix_Translate(d->pos.x, d->pos.y, d->pos.z);
            decalCopy.transform = gX_Matrix_Multiply(gX_Matrix_Multiply(gX_Matrix_Multiply(smat, align), spin), tmat);
            //opencode: deterministic matte-white material (the program
            //   otherwise keeps the last model's maps/factors: stale albedo
            //   maps tinted quads red, stale cutout flags discarded them).
            //   blendOpacity carries the decal alpha (capped below 1 so the
            //   shader writes color.a instead of the SSR-roughness data
            //   channel). Textured decals resolve textureIndex through the
            //   gfx->textures heap (resource-dir texture, harness-loaded):
            //   albedo override on unit 0 via locs[15], same binding as the
            //   material path (model.c maps loop, mi=ALBEDO). Unloaded/
            //   invalid index falls back to matte (never a stale map: the
            //   hasAlbedoMap flag gates the sampler).
            gX_RendererGFX_Texture *dtex = NULL;
            //opencode: GX_T_DECALTEX=0 forces the matte fallback (textured
            //   vs matte A/B: proves the sampler reads the texture rather
            //   than a stale/white map).
            gX_I1 decalTexOn = 1;
            {
                const char *dte = getenv("GX_T_DECALTEX");
                if (dte != NULL && dte[0] == '0') decalTexOn = 0;
            }
            if (decalTexOn && d->textureIndex >= 0) {
                gX_RendererGFX_Texture *cand = gX_Heap_SeekPtr_Index(&gfx->textures,
                    (gX_U32)d->textureIndex);
                if (cand && gfx->textures.meta[d->textureIndex].USED
                    && cand->wrapper.loadingState.loaded
                    && cand->wrapper.texture.id > 0) dtex = cand;
            }
            if (locs->gX_ModelMatrixLoc >= 0)
                gX_Shader_SetValue_Matrix(sha, locs->gX_ModelMatrixLoc, decalCopy.transform);
            gX_Shader_SetValue_Color(sha, locs->albedoColorLoc, d->color);
            gX_Shader_SetValue_Float(sha, locs->albedoFactorLoc, 1.0f);
            gX_Shader_SetValue_Int(sha, locs->hasAlbedoMapLoc, dtex ? 1 : 0);
            if (dtex) {
                gX_Shader_SetValue_V2(sha, locs->albedoMapScaleLoc,
                    (gX_F32v2){1.0f, 1.0f});
                gX_Shader_SetValue_V2(sha, locs->albedoMapOffsetLoc,
                    (gX_F32v2){0.0f, 0.0f});
                gX_Shader_SetValue_Float(sha, locs->albedoMapFactorLoc, 1.0f);
                if (gfx->shader.shader.locs != NULL
                    && gfx->shader.shader.locs[15] >= 0)
                    gX_Shader_SetValue_TextureSlot(sha, gfx->shader.shader.locs[15],
                        dtex->wrapper.texture, gX_MATERIAL_MAP_ALBEDO);
            }
            gX_Shader_SetValue_Int(sha, locs->hasMetalnessMapLoc, 0);
            gX_Shader_SetValue_Int(sha, locs->hasNormalMapLoc, 0);
            gX_Shader_SetValue_Int(sha, locs->hasRoughnessMapLoc, 0);
            gX_Shader_SetValue_Int(sha, locs->hasEmissiveMapLoc, 0);
            gX_Shader_SetValue_Int(sha, locs->hasAoMapLoc, 0);
            gX_Shader_SetValue_Int(sha, locs->hasHeightMapLoc, 0);
            if (locs->hasGlossMapLoc >= 0)
                gX_Shader_SetValue_Int(sha, locs->hasGlossMapLoc, 0);
            gX_Shader_SetValue_Float(sha, locs->metalnessFactorLoc, 0.0f);
            gX_Shader_SetValue_Float(sha, locs->roughnessLoc, 1.0f);
            gX_Shader_SetValue_Float(sha, locs->modelShininessLoc, 8.0f);
            gX_Shader_SetValue_Float(sha, locs->aoLoc, 1.0f);
            gX_Shader_SetValue_Color(sha, locs->emissiveColorLoc,
                d->snowLayer ? gX_WHITE : gX_BLACK);
            gX_Shader_SetValue_Float(sha, locs->emissiveFactorLoc,
                d->snowLayer ? 0.40f : 0.0f);
            gX_Shader_SetValue_Int(sha, locs->enableAlphaTestLoc, 0);
            gX_Shader_SetValue_Int(sha, locs->enableRefractionLoc, 0);
            gX_Shader_SetValue_Int(sha, locs->planarReflectionLoc, 0);
            if (locs->nonPlanarReflectionLoc >= 0)
                gX_Shader_SetValue_Int(sha, locs->nonPlanarReflectionLoc, 0);
            gX_Shader_SetValue_Int(sha, locs->enableReflectionsLoc, 0);
            if (locs->usePBRLoc >= 0)
                gX_Shader_SetValue_Int(sha, locs->usePBRLoc, 1);
            //ai: decals keep their existing forced-PBR shading through the
            //    explicit model selector, not the legacy alias.
            if (locs->lightingModelLoc >= 0)
                gX_Shader_SetValue_Int(sha, locs->lightingModelLoc,
                    gX_LIGHTING_MODEL_PBR);
            gX_Shader_SetValue_Float(sha, locs->blendOpacityLoc,
                (d->alpha >= 1.0f) ? 0.998f : d->alpha);
            //ai: GX-I215 F04 — decals never emit SSR roughness alpha; reset the
            //    uniform so a preceding transparent repair pass cannot change
            //    decal coverage/blend weight through inherited state.
            if (locs->roughnessAlphaLoc >= 0)
                gX_Shader_SetValue_Int(sha, locs->roughnessAlphaLoc, 0);
            for (gX_I32 mi = 0; mi < decalCopy.meshCount; mi++) {
                if (decalCopy.meshes[mi].vaoId == 0) continue;
                gX_Raw_Mesh_Draw(decalCopy.meshes[mi]);
#ifndef GX_LEAN_RELEASE
                decalsDrawn++;
#endif
            }
        }
        gX_Drawing_End3D();
#ifndef GX_LEAN_RELEASE
        gfx_transparent_depth_trace(decalDepthTarget, "decals_after",
            decalsDrawn);
#endif
        if (!prevDepthTest) gX_RHI_Disable(gX_RHI_DEPTH_TEST);
        gX_RHI_Blend_Restore(&prevBlend);
        gX_RHI_Depth_Write(prevDepthMask);
        GX_PROFILE_ZONE_END("gfx:decals");
    }

}

gX_I0 gX_RendererGFX_Draw_SSAO(gX_RendererGFX *gfx)
{

    //opencode: SSAO compute (reads hdrScene.depth, writes ssaoBlurMap)
    if (gfx->state.ENABLE_SSAO)
    {
        GX_PROFILE_ZONE_BEGIN("gfx:ssao");
        gX_RendererGFX_SSAO_Draw(gfx);
        GX_PROFILE_ZONE_END("gfx:ssao");
    }

}

//opencode: lazily load or replace a model's custom label font. A failed load
//   falls back to the engine default; the font is released on model unload.
static gX_Font gfx_model_label_font(gX_RendererGFX_Model *model)
{
    if (strcmp(model->textFontPathLoaded, model->params.textFontPath) != 0) {
        if (model->textFontLoaded) {
            gX_Font_Unload(model->textFont);
            model->textFont = (gX_Font){0};
            model->textFontLoaded = 0;
        }
        strncpy(model->textFontPathLoaded, model->params.textFontPath,
            sizeof(model->textFontPathLoaded) - 1);
        model->textFontPathLoaded[sizeof(model->textFontPathLoaded) - 1] = 0;
        if (model->params.textFontPath[0]) {
            gX_Font font = gX_Font_Load(model->params.textFontPath);
            if (gX_Font_IsReady(font)) {
                model->textFont = font;
                model->textFontLoaded = 1;
                gX_TraceLog(gX_LOG_INFO, "GfxEd: label font loaded '%s'",
                    model->params.textFontPath);
            } else {
                gX_TraceLog(gX_LOG_WARNING, "GfxEd: label font failed '%s'",
                    model->params.textFontPath);
            }
        }
    }
    return model->textFontLoaded ? model->textFont : gX_Font_GetDefault();
}

//opencode: 3D text labels — separate pass after opaque to avoid GL state corruption
//   from raylib's text/font rendering (changes shader, depth, blend, cull state).
//   NOTE: text may not appear on MSAA FBO due to raylib's internal batch flushing.
//   If missing, use the DebugOverlays overlay target instead.
//ai: optionally fit the quad to the raster texture aspect instead of stretching its glyphs.
static gX_F32v2 gfx_label_size(const gX_RendererGFX_Model *Model)
{
    gX_F32v2 Size = Model->params.textWorldSize;
    if (!isfinite(Size.x) || Size.x <= 0.0f) Size.x = 2.0f;
    if (!isfinite(Size.y) || Size.y <= 0.0f) Size.y = 0.5f;
    if (Model->params.textFit)
    {
        if (Size.x / Size.y > 8.0f) Size.x = Size.y * 8.0f;
        else Size.y = Size.x / 8.0f;
    }
    return Size;
}

//ai: transformed local AABB corners supply a moving/rotating model's top; existing anchor mode is unchanged.
static gX_F32v3 gfx_label_position(const gX_RendererGFX_Model *Model, gX_F32v2 Size)
{
    gX_F32v3 Position = Model->params.pos;
    if (Model->params.textAnchorTop)
    {
        if (Model->aabbValid)
        {
            gX_Matrix World = gX_RendererGFX_Model_WorldMatrix(Model);
            gX_F32v3 Min = {INFINITY, INFINITY, INFINITY};
            gX_F32v3 Max = {-INFINITY, -INFINITY, -INFINITY};
            for (gX_U32 Corner = 0; Corner < 8; Corner++)
            {
                gX_F32v3 Point = {
                    Corner & 1 ? Model->aabbMax[0] : Model->aabbMin[0],
                    Corner & 2 ? Model->aabbMax[1] : Model->aabbMin[1],
                    Corner & 4 ? Model->aabbMax[2] : Model->aabbMin[2]};
                Point = gX_F32v3_Transform(Point, World);
                Min.x = fminf(Min.x, Point.x); Min.z = fminf(Min.z, Point.z);
                Max.x = fmaxf(Max.x, Point.x); Max.y = fmaxf(Max.y, Point.y);
                Max.z = fmaxf(Max.z, Point.z);
            }
            Position = (gX_F32v3){(Min.x + Max.x) * 0.5f, Max.y, (Min.z + Max.z) * 0.5f};
        }
        Position.y += fmaxf(0.0f, Model->params.textGap) + Size.y * 0.5f;
    }
    return gX_F32v3_Add(Position, Model->params.textOffset);
}

//ai: billboard and flat labels share the same authored world-axis offset and optional top anchor/style.
gX_I0 gX_RendererGFX_Draw_TextLabels(gX_RendererGFX *gfx)
{
    gX_RendererGFX_Model *modelPtrs = (gX_RendererGFX_Model*)gfx->models.data;
    //ai: restore the caller's depth/write/blend/program/FBO/viewport state,
    //    not a guessed opaque-pass default.
    gX_GL_State_Push();
    gX_Drawing_Begin3D(camera.render3D);
    //opencode: the billboard quads are raylib mesh draws, which read rlgl's
    //   matrices; Begin3D only sets the RHI stack, so sync rlgl to the camera
    //   state or the quads transform with stale 2D/GUI matrices.
    gX_GL_Matrix_SetProjection(gX_RHI_Matrix_GetProjection());
    gX_GL_Matrix_SetModelView(gX_RHI_Matrix_GetModelview());
    //opencode: labels are annotations — draw them with depth test and write
    //   off so a label centered on a model's origin is not hidden inside its
    //   own mesh (and cannot pollute the scene depth the SSR Hi-Z reads).
    gX_RHI_Disable(gX_RHI_DEPTH_TEST);
    gX_RHI_Depth_Write(0);
    for (gX_U32 bi = 0; bi < gfx->models.amount; bi++)
    {
        if (!gfx->models.meta[bi].USED || !modelPtrs[bi].loaded) continue;
        if (!modelPtrs[bi].params.textVisible) continue;
        if (modelPtrs[bi].params.textString[0] == '\0') continue;
        gX_Font labelFont = gfx_model_label_font(&modelPtrs[bi]);
        gX_F32v2 LabelSize = gfx_label_size(&modelPtrs[bi]);
        gX_F32v3 LabelPosition = gfx_label_position(&modelPtrs[bi], LabelSize);
        if (modelPtrs[bi].params.textBillboard) {
            gX_Billboard_Text_Draw_Styled(LabelPosition, LabelSize,
                modelPtrs[bi].params.textString, modelPtrs[bi].params.textFontSize,
                modelPtrs[bi].params.textColor, camera.render3D.position, labelFont,
                modelPtrs[bi].params.textShadowColor,
                modelPtrs[bi].params.textShadowPixels,
                modelPtrs[bi].params.textSpacing);
        } else {
            gX_Text3D_Draw_Styled(LabelPosition, LabelSize,
                modelPtrs[bi].params.rotation, modelPtrs[bi].params.textString,
                modelPtrs[bi].params.textFontSize, modelPtrs[bi].params.textColor,
                labelFont, modelPtrs[bi].params.textShadowColor,
                modelPtrs[bi].params.textShadowPixels,
                modelPtrs[bi].params.textSpacing);
        }
    }
    gX_Drawing_End3D();
    gX_GL_State_Pop();
}

//ai: explicit Y-up orbit preview. gX_Circle3D_Draw builds from a Z-up base;
//   deriving the plane basis here keeps XY/XZ/YZ labels aligned with the
//   Y-up world and the light/model orbit evaluator.
static gX_I0 gfx_orbit_circle_preview(gX_F32v3 center, gX_F32 radius,
    gX_I32 plane, gX_Color color)
{
    gX_F32v3 normal = plane == 0 ? (gX_F32v3){0.0f, 0.0f, 1.0f}
        : plane == 2 ? (gX_F32v3){1.0f, 0.0f, 0.0f}
        : (gX_F32v3){0.0f, 1.0f, 0.0f};
    gX_F32v3 helper = fabsf(normal.y) > 0.9f
        ? (gX_F32v3){1.0f, 0.0f, 0.0f}
        : (gX_F32v3){0.0f, 1.0f, 0.0f};
    gX_F32v3 u = gX_F32v3_Normalize(gX_F32v3_Cross(helper, normal));
    gX_F32v3 v = gX_F32v3_Cross(normal, u);
    gX_Batch_Begin(GX_BATCH_LINES);
    gX_Batch_Color4ub(color.r, color.g, color.b, color.a);
    for (gX_I32 step = 0; step < 36; step++)
    {
        gX_F32 a0 = (gX_F32)step * (2.0f * gX_PI / 36.0f);
        gX_F32 a1 = (gX_F32)(step + 1) * (2.0f * gX_PI / 36.0f);
        gX_F32v3 p0 = gX_F32v3_Add(center, gX_F32v3_Add(
            gX_F32v3_MulScalar(u, cosf(a0) * radius),
            gX_F32v3_MulScalar(v, sinf(a0) * radius)));
        gX_F32v3 p1 = gX_F32v3_Add(center, gX_F32v3_Add(
            gX_F32v3_MulScalar(u, cosf(a1) * radius),
            gX_F32v3_MulScalar(v, sinf(a1) * radius)));
        gX_Batch_Vertex3f(p0.x, p0.y, p0.z);
        gX_Batch_Vertex3f(p1.x, p1.y, p1.z);
    }
    gX_Batch_End();
}

//opencode: preview one authored waypoint path — straight spans, or sampled
//   Bezier spans with dim handle lines (out and in) when the handles are
//   enabled. The in side mirrors the out side unless the handles are authored
//   independently, matching the evaluator.
static gX_I0 gfx_motion_path_preview(const gX_F32 *waypoints,
    const gX_F32 *tangents, const gX_F32 *tangentsIn, gX_I1 independent,
    gX_I1 bezier, gX_I32 count, gX_I32 maxWaypoints, gX_Color color)
{
    if (!waypoints || count < 2) return;
    if (count > maxWaypoints) count = maxWaypoints;
    for (gX_I32 wi = 0; wi + 1 < count; wi++)
    {
        gX_F32v3 from = {waypoints[wi * 3], waypoints[wi * 3 + 1],
            waypoints[wi * 3 + 2]};
        gX_F32v3 to = {waypoints[(wi + 1) * 3], waypoints[(wi + 1) * 3 + 1],
            waypoints[(wi + 1) * 3 + 2]};
        if (bezier && tangents)
        {
            gX_F32v3 handle0 = {tangents[wi * 3], tangents[wi * 3 + 1],
                tangents[wi * 3 + 2]};
            const gX_F32 *inHandle = (independent && tangentsIn)
                ? &tangentsIn[(wi + 1) * 3] : &tangents[(wi + 1) * 3];
            gX_F32v3 handle1 = {inHandle[0], inHandle[1], inHandle[2]};
            gX_F32v3 previous = from;
            for (gX_I32 step = 1; step <= 12; step++)
            {
                gX_F32 t = (gX_F32)step / 12.0f;
                gX_F32v3 point = gX_MotionPath_Bezier_Point(from, to, handle0,
                    handle1, t);
                gX_Line3D_Draw((gX_Line3D){previous, point, 0.02f}, color);
                previous = point;
            }
        }
        else
        {
            gX_Line3D_Draw((gX_Line3D){from, to, 0.02f}, color);
        }
    }
    if (bezier && tangents)
    {
        gX_Color handleColor = {color.r, color.g, color.b, 90};
        for (gX_I32 wi = 0; wi < count; wi++)
        {
            gX_F32v3 point = {waypoints[wi * 3], waypoints[wi * 3 + 1],
                waypoints[wi * 3 + 2]};
            gX_F32v3 out = {point.x + tangents[wi * 3],
                point.y + tangents[wi * 3 + 1],
                point.z + tangents[wi * 3 + 2]};
            gX_Line3D_Draw((gX_Line3D){point, out, 0.02f}, handleColor);
            const gX_F32 *inHandle = (independent && tangentsIn)
                ? &tangentsIn[wi * 3] : &tangents[wi * 3];
            gX_F32v3 in = {point.x - inHandle[0], point.y - inHandle[1],
                point.z - inHandle[2]};
            gX_Line3D_Draw((gX_Line3D){point, in, 0.02f}, handleColor);
        }
    }
}

//opencode: bind-pose bone world matrix, resolving parents in any array order
static gX_Matrix gfx_skeleton_bone_world(gX_ModelSkeleton *skel, gX_I32 bone,
    gX_Matrix *world, gX_I1 *resolved, gX_I32 count, gX_I32 depth)
{
    if (bone < 0 || bone >= count || depth > count) return gX_Matrix_Identity();
    if (resolved[bone]) return world[bone];
    gX_Transform *bind = &skel->bindPose[bone];
    gX_Matrix local = gX_Matrix_Multiply(
        gX_Matrix_Multiply(
            gX_Matrix_Scale(bind->scale.x, bind->scale.y, bind->scale.z),
            gX_F32Qua_ToMatrix(bind->rotation)),
        gX_Matrix_Translate(bind->translation.x, bind->translation.y,
            bind->translation.z));
    gX_Matrix parent = gfx_skeleton_bone_world(skel, skel->bones[bone].parent,
        world, resolved, count, depth + 1);
    world[bone] = gX_Matrix_Multiply(local, parent);
    resolved[bone] = 1;
    return world[bone];
}

//opencode: enabled point-light circle paths are previewed with other 3D helpers.
gX_I0 gX_RendererGFX_Draw_DebugOverlays(gX_RendererGFX *gfx, gX_RenderTexture *overlayTgt)
{
    gX_Drawing_BeginTexture(*overlayTgt);
        //opencode: clear canvas depth — stale from bloom composite (2D, no depth write)
        gX_RHI_Clear(gX_RHI_DEPTH_BUFFER_BIT);
        //opencode: 3D light markers — emissive spheres using the GFX main shader.
        //   Lighting and blending are disabled for readable overlay colors, then
        //   restored so subsequent 3D draws are unaffected.
        if (gfx->state.SHOW_LIGHT_MARKERS && gfx->common.sphereMarkerLoaded)
        {
            gX_Drawing_Begin3D(camera.render3D);
            gX_RendererGFX_Light *lightPtrs = gfx->lights.data;
                gX_Shader sha = gfx->shader.shader;
                gX_RendererGFX_ShaderLocs *locs = &gfx->shader.locations;

                //opencode: disable lighting and enable emissive for markers
                gX_I1 prevAmbient  = gfx->state.ENABLE_LIGHTING_AMBIENT;
                gX_I1 prevDiffuse  = gfx->state.ENABLE_LIGHTING_DIFFUSE;
                gX_I1 prevSpecular = gfx->state.ENABLE_LIGHTING_SPECULAR;
                gX_I1 prevBlend = gX_RHI_IsEnabled(gX_RHI_BLEND);
                gX_Shader_SetValue_Int(sha, locs->enableLightingAmbientLoc, 0);
                gX_Shader_SetValue_Int(sha, locs->enableLightingDiffuseLoc, 0);
                gX_Shader_SetValue_Int(sha, locs->enableLightingSpecularLoc, 0);
                gX_Shader_SetValue_Int(sha, locs->lightMarkerModeLoc, 1);
                gX_RHI_Disable(gX_RHI_BLEND);

                for (gX_U32 i = 0; i < gfx->lights.amount; i++)
                {
                    if (!gfx->lights.meta[i].USED) continue;

                    //opencode: compact size and emissive response follow light brightness.
                    gX_F32 brightness = lightPtrs[i].brightness;
                    if (brightness < 0.0f) brightness = 0.0f;
                    gX_F32 sizeFactor = logf(1.0f + brightness)
                        / logf(1.0f + gX_GFX_MARKER_BRIGHTNESS_MAX);
                    if (sizeFactor > 1.0f) sizeFactor = 1.0f;
                    gX_F32 s = gX_GFX_MARKER_SIZE_MIN
                        + (gX_GFX_MARKER_SIZE - gX_GFX_MARKER_SIZE_MIN) * sizeFactor;
                    gX_Model sphere = gfx->common.sphereMarker;
                    gX_Matrix smat = gX_Matrix_Scale(s, s, s);
                    gX_Matrix tmat = gX_Matrix_Translate(lightPtrs[i].pos.x, lightPtrs[i].pos.y, lightPtrs[i].pos.z);
                    sphere.transform = gX_Matrix_Multiply(smat, tmat);

                    //opencode: standard.vert positions markers through gX_ModelMatrix.
                    if (locs->gX_ModelMatrixLoc >= 0)
                        gX_Shader_SetValue_Matrix(sha, locs->gX_ModelMatrixLoc, sphere.transform);

                    //opencode: set emissive glow + flat albedo
                    gX_Color litColor = lightPtrs[i].color;
                    litColor.a = 255;
                    gX_Shader_SetValue_Color(sha, locs->emissiveColorLoc, litColor);
                    gX_F32 emissive = 0.6f * brightness;
                    if (emissive > gX_GFX_MARKER_EMISSIVE_MAX)
                        emissive = gX_GFX_MARKER_EMISSIVE_MAX;
                    gX_Shader_SetValue_Float(sha, locs->emissiveFactorLoc, emissive);
                    gX_Shader_SetValue_Color(sha, locs->albedoColorLoc, litColor);
                    gX_Shader_SetValue_Float(sha, locs->albedoFactorLoc, 0.3f);

                    //opencode: draw directly so DrawModelEx cannot replace the active shader state.
                    for (gX_I32 mi = 0; mi < sphere.meshCount; mi++) {
                        if (sphere.meshes[mi].vaoId == 0) continue;
                        gX_Raw_Mesh_Draw(sphere.meshes[mi]);
                    }
                }

                //opencode: restore lighting state
                gX_Shader_SetValue_Int(sha, locs->lightMarkerModeLoc, 0);
                gX_Shader_SetValue_Int(sha, locs->enableLightingAmbientLoc, prevAmbient);
                gX_Shader_SetValue_Int(sha, locs->enableLightingDiffuseLoc, prevDiffuse);
                gX_Shader_SetValue_Int(sha, locs->enableLightingSpecularLoc, prevSpecular);
                if (prevBlend) gX_RHI_Enable(gX_RHI_BLEND);
            gX_Drawing_End3D();
        }

        //opencode: geometry shader demo — renders a test cube with geo explode effect
        if (gfx->state.ENABLE_GEO_DEMO && gfx->geoDemo.loaded && gfx->geoDemo.program.id > 0)
        {
            gX_Drawing_Begin3D(camera.render3D);
            gX_Model m = gfx->geoDemo.model;
            // Position the cube to the right of the scene center
            gX_Matrix modelMat = gX_Matrix_Multiply(
                gX_Matrix_Scale(1.2f, 1.2f, 1.2f),
                gX_Matrix_Translate(2.5f, 0.0f, 0.0f));
            gX_Matrix viewMat = gX_Matrix_LookAt(
                camera.render3D.position,
                camera.render3D.target,
                camera.render3D.up);
            gX_F32 fov = camera.render3D.fovy * gX_DEG2RAD;
            gX_F32 aspect = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
            gX_Matrix projMat = gX_Matrix_Perspective(fov, aspect, 0.1f, 100.0f);

            gX_RHI_Shader_Use(gfx->geoDemo.program.id);
            gX_Shader_SetValue_Matrix(gfx->geoDemo.program, gfx->geoDemo.matModelLoc, modelMat);
            gX_Shader_SetValue_Matrix(gfx->geoDemo.program, gfx->geoDemo.matViewLoc, viewMat);
            gX_Shader_SetValue_Matrix(gfx->geoDemo.program, gfx->geoDemo.matProjectionLoc, projMat);
            gX_Shader_SetValue_Float(gfx->geoDemo.program, gfx->geoDemo.explodeLoc, gfx->geoDemo.explodeFactor);
            gX_Shader_SetValue_V3(gfx->geoDemo.program, gfx->geoDemo.viewPosLoc, camera.render3D.position);

            // Attach geo shader and draw
            gX_Model_AttachShader(&m, gfx->geoDemo.program);
            gX_Model_Draw_Parameters(m, (gX_Model_Parameters){
                .position = {0, 0, 0},
                .scale    = 1.0f,
                .color    = gX_WHITE
            });
            gX_Drawing_End3D();
        }

        //opencode: debug visualizations (grid, gizmo, bounding boxes)
        {
            gX_Drawing_Begin3D(camera.render3D);
            if (gfx->state.SHOW_GRID)
            {
                gX_Grid_Draw(20, 1.0f);
            }
            gX_RendererGFX_Light *orbitLights = gfx->lights.data;
            for (gX_U32 li = 0; li < gfx->lights.amount; li++) {
                if (!gfx->lights.meta[li].USED || !orbitLights[li].orbitEnabled
                    || orbitLights[li].type != 1)
                    continue;
                gX_Color pathColor = orbitLights[li].color;
                pathColor.a = 160;
                if (orbitLights[li].pathMode == 1
                    && orbitLights[li].pathWaypointCount >= 2) {
                    gfx_motion_path_preview(orbitLights[li].pathWaypoints,
                        orbitLights[li].pathTangents,
                        orbitLights[li].pathTangentsIn,
                        orbitLights[li].pathHandlesIndependent,
                        orbitLights[li].pathBezier,
                        orbitLights[li].pathWaypointCount, gX_GFX_LIGHT_WAYPOINTS,
                        pathColor);
                    continue;
                }
                if (orbitLights[li].orbitRadius <= 0.0f) continue;
                gfx_orbit_circle_preview(orbitLights[li].orbitCenter,
                    orbitLights[li].orbitRadius, orbitLights[li].orbitPlane,
                    pathColor);
            }
            //opencode: authored model motion paths share the light preview style.
            gX_RendererGFX_Model *orbitModels = (gX_RendererGFX_Model*)gfx->models.data;
            for (gX_U32 mi = 0; mi < gfx->models.amount; mi++) {
                if (!gfx->models.meta[mi].USED || !orbitModels[mi].loaded
                    || !orbitModels[mi].params.orbitEnabled)
                    continue;
                gX_RendererGFX_Model_Parameters *pathParams = &orbitModels[mi].params;
                if (pathParams->pathMode == 1 && pathParams->pathWaypointCount >= 2) {
                    gfx_motion_path_preview(pathParams->pathWaypoints,
                        pathParams->pathTangents, pathParams->pathTangentsIn,
                        pathParams->pathHandlesIndependent,
                        pathParams->pathBezier,
                        pathParams->pathWaypointCount, gX_GFX_MODEL_WAYPOINTS,
                        (gX_Color){120, 200, 255, 160});
                    continue;
                }
                if (pathParams->orbitRadius <= 0.0f) continue;
                gfx_orbit_circle_preview(pathParams->orbitCenter,
                    pathParams->orbitRadius, pathParams->orbitPlane,
                    (gX_Color){120, 200, 255, 160});
            }
            if (gfx->state.SHOW_GIZMO)
            {
                gX_F32 gs = 2.0f;
                gX_Line3D_Draw((gX_Line3D){{-gs,0,0},{gs,0,0},0.05f}, (gX_Color){255,0,0,255});
                gX_Line3D_Draw((gX_Line3D){{0,-gs,0},{0,gs,0},0.05f}, (gX_Color){0,255,0,255});
                gX_Line3D_Draw((gX_Line3D){{0,0,-gs},{0,0,gs},0.05f}, (gX_Color){0,0,255,255});
            }
            if (gfx->state.SHOW_BOUNDING_BOX)
            {
                gX_RendererGFX_Model *modelPtrs = (gX_RendererGFX_Model*)gfx->models.data;
                for (gX_U32 bi = 0; bi < gfx->models.amount; bi++)
                {
                    if (!gfx->models.meta[bi].USED || !modelPtrs[bi].loaded) continue;
                    gX_Cube bc = { modelPtrs[bi].params.pos, modelPtrs[bi].params.scale };
                    gX_Cube_Draw(bc, (gX_Color){255, 255, 0, 80});
                }
            }
            //opencode: bind-pose skeleton overlay for rigged models (joint cubes
            //   plus parent links), matching the inspector's read-only scope.
            if (gfx->state.SHOW_SKELETON)
            {
                gX_Matrix boneWorld[gX_GFX_SKELETON_MAX_BONES];
                gX_I1 boneResolved[gX_GFX_SKELETON_MAX_BONES];
                gX_RendererGFX_Model *skelModels = (gX_RendererGFX_Model*)gfx->models.data;
                for (gX_U32 mi = 0; mi < gfx->models.amount; mi++)
                {
                    if (!gfx->models.meta[mi].USED || !skelModels[mi].loaded) continue;
                    gX_ModelSkeleton *skel = &skelModels[mi].model.skeleton;
                    if (skel->boneCount <= 0 || !skel->bones || !skel->bindPose) continue;
                    gX_I32 count = skel->boneCount;
                    if (count > gX_GFX_SKELETON_MAX_BONES) count = gX_GFX_SKELETON_MAX_BONES;
                    for (gX_I32 bi = 0; bi < count; bi++) boneResolved[bi] = 0;
                    for (gX_I32 bi = 0; bi < count; bi++)
                        gfx_skeleton_bone_world(skel, bi, boneWorld, boneResolved, count, 0);
                    gX_Matrix trs = gX_RendererGFX_Model_WorldMatrix(&skelModels[mi]);
                    gX_F32 jointSize = gX_GFX_SKELETON_JOINT_SIZE;
                    if (skelModels[mi].aabbValid)
                    {
                        gX_F32 extent = 0.0f;
                        const gX_F32 axisScale[3] = {
                            fabsf(skelModels[mi].params.scale.x),
                            fabsf(skelModels[mi].params.scale.y),
                            fabsf(skelModels[mi].params.scale.z)
                        };
                        for (gX_I32 axis = 0; axis < 3; axis++)
                        {
                            gX_F32 size = skelModels[mi].aabbMax[axis]
                                - skelModels[mi].aabbMin[axis];
                            if (size * axisScale[axis] > extent)
                                extent = size * axisScale[axis];
                        }
                        jointSize = extent * gX_GFX_SKELETON_JOINT_RATIO;
                        if (jointSize < gX_GFX_SKELETON_JOINT_MIN)
                            jointSize = gX_GFX_SKELETON_JOINT_MIN;
                        if (jointSize > gX_GFX_SKELETON_JOINT_MAX)
                            jointSize = gX_GFX_SKELETON_JOINT_MAX;
                    }
                    for (gX_I32 bi = 0; bi < count; bi++)
                    {
                        gX_F32v3 pos = gX_F32v3_Transform((gX_F32v3){0, 0, 0},
                            boneWorld[bi]);
                        pos = gX_F32v3_Transform(pos, trs);
                        gX_Cube_Draw((gX_Cube){pos, {jointSize, jointSize, jointSize}},
                            (gX_Color){255, 196, 64, 255});
                        gX_I32 parentIndex = skel->bones[bi].parent;
                        if (parentIndex >= 0 && parentIndex < count)
                        {
                            gX_F32v3 parentPos = gX_F32v3_Transform((gX_F32v3){0, 0, 0},
                                boneWorld[parentIndex]);
                            parentPos = gX_F32v3_Transform(parentPos, trs);
                            gX_Line3D_Draw((gX_Line3D){parentPos, pos, jointSize * 0.2f},
                                (gX_Color){120, 200, 255, 255});
                        }
                    }
                }
            }
            gX_Drawing_End3D();
        }
    gX_Drawing_EndTexture();

}
