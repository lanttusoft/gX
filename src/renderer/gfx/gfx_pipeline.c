/**********************************************************************************************
*
*   [gX: src/renderer/gfx/gfx_pipeline.c]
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


//opencode: DrawTo — full render pipeline orchestrator
//   Extracted from gfx.c to split the 700-line file into logical units.
//   Draws shadow maps, reflections, opaque/transparent passes, effects,
//   and the final blit to the output target.
#include <string.h>
#include <stdlib.h>
#include <math.h>
#include <stdio.h>

#include "../gfx.h"
#include "../renderer.h"
#include "gl_level.h"
#include "display_router.h"
#include "features.h"
#include "fog_volume.h"
#include "fullscreen_pass.h"
//ai: opt-in complete query sets retain native source frame/draw identity.
#include "profile.h"

#include "../../wrappers/wrappers.h"

#include "../../main.h"
#include "../../camera.h"

#include "../../common/log.h"
#include "../../common/alloc.h"
#include "../../common/platform.h"
#include "../../common/utils/shader.h"
//opencode: hunt - SetValue_* prototypes (implicit decl promoted float args to double, zeroing uploads)
#include "../../common/macros.h"
#include "../../common/profiler.h"

#include "../../gxmath/matrix.h"
#include "../../gxmath/constants.h"
#include "../../rhi/rhi_matrix.h" //opencode: v0.1.18 — FXAA pass mvp upload

#include "load.h"
#include "draw.h"
#include "boilerplate.h"
#include "bloom.h"
#include "dof.h"
#include "taa.h"
#include "motionblur.h"
#include "velocity.h"
#include "viewport_grid.h"
#include "../../rhi/gl_state.h"
#include "../../rhi/rhi_state.h"
#include "../../rhi/rhi_fbo.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_tex.h"
#include "../../rhi/rhi_buffer_audit.h"
#include "../../rhi/rhi_debug.h"
//opencode: native RT readback uses the bundled GL pixel-transfer entry points.
#include "../../rhi/rhi_gl.h"
#include "../../rhi/batch.h"
#include "../../common/shader_compiler.h"

//opencode: showcase HUD legend (drawn after the debug overlays)
extern gX_I0 gX_Showcase_DrawHUD(gX_RendererGFX *gfx, gX_RenderTexture *overlayTgt);

//ai: GX-I349 — cache launch-time pipeline diagnostic env hooks once.
typedef struct PipelineEnv
{
    gX_I1 ready;
    gX_I1 rtViewSet;
    gX_I1 rtViewActive;
    gX_I1 rtViewValid;
    gX_I1 rtViewTrace;
    gX_I1 contactEnabled;
    gX_I1 skyPairDirSet;
    gX_I1 skyPairFrameSet;
    gX_I1 skyDirectHdr;
    gX_I1 sceneTargetTrace;
    gX_I1 rayMarchTemporal;
    gX_I1 hdrMipTrace;
    gX_I1 hdrMipRestoreLinear;
    gX_I1 sceneCopySeedSet;
    gX_I1 sceneCopySeedSsr;
    gX_I1 sceneCopySeedScene;
    gX_I1 sceneCopyFail;
    gX_I1 sceneCopyTrace;
    gX_I1 displayPassTrace;
    gX_I1 ssrCompTrace;
    gX_I1 reflectionSourceTrace;
    gX_I1 reflectionSourceStats;
    gX_I1 reflectionSourceFailSet;
    gX_I1 hdrDump;
    gX_I1 presentTrace;
    gX_I1 planarView;
    gX_I1 planarViewTrace;
    gX_I1 ditherAnimate;
    gX_I1 interlaceEnabled;
    gX_I1 interlaceAnimate;
    gX_I32 ditherMode;
    gX_I32 paletteMode;
    gX_I32 interlaceMode;
    gX_F32 ditherSeed;
    gX_F32 ditherStrength;
    gX_F32 interlaceStrength;
    gX_F32 interlacePhase;
    gX_F32 rtViewGain;
    gX_F32 rtViewBias;
    gX_U64 skyPairFrame;
    gX_U64 reflectionSourceFailAt;
    gX_I8 rtViewName[32];
#ifndef GX_LEAN_RELEASE
    gX_I1 ldrFailSet;
    gX_I1 targetFailSet;
    gX_I1 aovDump;
    gX_I1 msaaDepthDump;
    gX_I1 msaaColorDump;
    gX_I1 rayMarchSurfaceDump;
    gX_I1 hdrMipFail;
    gX_I1 hdrMipFailSet;
    gX_I1 skyLutDrawRejectSet;
    gX_I1 sceneCopyDrawFail;
    gX_I1 sceneCopyBatchReject;
    gX_I1 sceneCopyBatchRejectSet;
    //[ai: idea=GX-I364] composite acceptance/blend diagnostic controls.
    gX_I1 ssrCompDrawRejectSet;
    gX_I1 ssrCompBatchRejectSet;
    gX_I1 ssrCompSetupErrorSet;
    gX_I1 ssrCompPendingErrorSet;
    gX_I1 ssrCompErrorSet;
    gX_I1 ssrCompBlendSeed;
    gX_I1 sceneMaskTrace;
    gX_I1 presentClearFail;
    gX_I1 presentCallerSet;
    gX_I1 fxaaDrawReject;
    gX_I1 presentInheritSet;
    gX_I1 presentBlitFail;
    gX_I1 presentBlitFailSet;
    gX_I1 presentSentinelSet;
    gX_I1 msaaPresentDump;
    gX_I1 presentDump;
    gX_I1 paletteBlitFail;
    gX_I1 interlaceBlitFail;
    gX_I1 postfxDump;
    gX_I1 rtDumpDirSet;
    gX_I32 presentSentinelMode;
    gX_U32 presentCallerWidth;
    gX_U32 presentCallerHeight;
    gX_U64 ldrFailAt;
    gX_U64 targetFailAt;
    gX_U64 hdrMipFailAt;
    gX_U64 skyLutDrawRejectAt;
    gX_U64 sceneCopyBatchRejectAt;
    gX_U64 ssrCompDrawRejectAt;
    gX_U64 ssrCompBatchRejectAt;
    gX_U64 ssrCompSetupErrorAt;
    gX_U64 ssrCompPendingErrorAt;
    gX_U64 ssrCompErrorAt;
    gX_U64 presentInheritAt;
    gX_U64 presentBlitFailAt;
    gX_U64 presentSentinelAt;
#endif
} PipelineEnv;

static PipelineEnv pipelineEnv;

static const PipelineEnv *Pipeline_Env(void)
{
    PipelineEnv *env = &pipelineEnv;
    if (env->ready) return env;
    const gX_I8 *hook = getenv("GX_RT_VIEW");
    env->rtViewGain = 1.0f;
    env->rtViewBias = 0.0f;
    if (hook)
    {
        env->rtViewSet = 1;
        if (hook[0])
        {
            env->rtViewActive = 1;
            const gX_I8 *colon = strchr((const char *)hook, ':');
            size_t namelen = colon
                ? (size_t)(colon - hook) : strlen((const char *)hook);
            if (namelen > 0 && namelen < sizeof(env->rtViewName))
            {
                memcpy(env->rtViewName, hook, namelen);
                env->rtViewName[namelen] = '\0';
                if (colon)
                {
                    env->rtViewGain = (gX_F32)atof((const char *)colon + 1);
                    const gX_I8 *colon2 = strchr(
                        (const char *)colon + 1, ':');
                    if (colon2)
                        env->rtViewBias =
                            (gX_F32)atof((const char *)colon2 + 1);
                }
                else if (strcmp((const char *)env->rtViewName,
                        "velocity") == 0)
                {
                    env->rtViewGain = 20.0f;
                    env->rtViewBias = 0.5f;
                }
                env->rtViewValid = 1;
            }
        }
    }
    hook = getenv("GX_T_RTVIEW_TRACE");
    env->rtViewTrace = hook != NULL;
    hook = getenv("GX_T_CONTACT");
    env->contactEnabled = (hook && hook[0] != '\0'
        && hook[0] != '0') ? 1 : 0;
    hook = getenv("GX_SKY_PRECISION_PAIR_DIR");
    env->skyPairDirSet = (hook && hook[0]) ? 1 : 0;
    hook = getenv("GX_SKY_PRECISION_PAIR_FRAME");
    if (hook && hook[0])
    {
        env->skyPairFrameSet = 1;
        env->skyPairFrame = (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_SKY_DIRECT_HDR");
    env->skyDirectHdr = (hook && hook[0] != '0') ? 1 : 0;
    hook = getenv("GX_T_SCENE_TARGET_TRACE");
    env->sceneTargetTrace = hook != NULL;
    hook = getenv("GX_RAYMARCH_TEMPORAL");
    env->rayMarchTemporal = (hook && hook[0] != '0') ? 1 : 0;
    hook = getenv("GX_T_HDR_MIP_TRACE");
    env->hdrMipTrace = hook != NULL;
    hook = getenv("GX_T_HDR_MIP_RESTORE");
    env->hdrMipRestoreLinear =
        !(hook && hook[0] == '0') ? 1 : 0;
    hook = getenv("GX_T_SCENE_COPY_SEED");
    if (hook && hook[0])
    {
        env->sceneCopySeedSet = 1;
        env->sceneCopySeedSsr = (strstr((const char *)hook, "ssr")
            || strstr((const char *)hook, "both")) ? 1 : 0;
        env->sceneCopySeedScene = (strstr((const char *)hook, "scene")
            || strstr((const char *)hook, "both")) ? 1 : 0;
    }
    hook = getenv("GX_T_SCENE_COPY_FAIL");
    env->sceneCopyFail = (hook && hook[0] && hook[0] != '0') ? 1 : 0;
    hook = getenv("GX_T_SCENE_COPY_TRACE");
    env->sceneCopyTrace = hook != NULL;
    hook = getenv("GX_T_DISPLAY_PASS_TRACE");
    env->displayPassTrace = hook != NULL;
    hook = getenv("GX_T_SSR_COMP_TRACE");
    env->ssrCompTrace = hook != NULL;
    hook = getenv("GX_T_REFLECTION_SOURCE_TRACE");
    env->reflectionSourceTrace = hook != NULL;
    hook = getenv("GX_T_REFLECTION_SOURCE_STATS");
    env->reflectionSourceStats = hook != NULL;
    hook = getenv("GX_T_REFLECTION_SOURCE_FAIL_FRAME");
    if (hook && hook[0])
    {
        env->reflectionSourceFailSet = 1;
        env->reflectionSourceFailAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_HDRDUMP");
    env->hdrDump = (hook && hook[0] != '0') ? 1 : 0;
    hook = getenv("GX_T_PRESENT_TRACE");
    env->presentTrace = hook != NULL;
    hook = getenv("GX_PLANAR_VIEW");
    env->planarView = hook != NULL;
    hook = getenv("GX_T_PLANAR_VIEW_TRACE");
    env->planarViewTrace = hook != NULL;
    hook = getenv("GX_T_DITHER_MODE");
    env->ditherMode = (hook && hook[0]) ? atoi((const char *)hook) : 1;
    hook = getenv("GX_T_DITHER_SEED");
    env->ditherSeed = (hook && hook[0])
        ? (gX_F32)atof((const char *)hook) : 0.0f;
    hook = getenv("GX_T_DITHER_STRENGTH");
    env->ditherStrength = (hook && hook[0])
        ? (gX_F32)atof((const char *)hook) : 1.5f;
    hook = getenv("GX_T_DITHER_ANIMATE");
    env->ditherAnimate = (hook && hook[0]
        && atoi((const char *)hook) != 0) ? 1 : 0;
    hook = getenv("GX_T_PALETTE_MODE");
    env->paletteMode = hook ? atoi((const char *)hook) : 0;
    hook = getenv("GX_T_INTERLACE_MODE");
    env->interlaceMode = hook ? atoi((const char *)hook) : 1;
    env->interlaceEnabled = (hook && hook[0]
        && atoi((const char *)hook) > 0) ? 1 : 0;
    hook = getenv("GX_T_INTERLACE_STRENGTH");
    env->interlaceStrength = (hook && hook[0])
        ? (gX_F32)atof((const char *)hook) : 0.35f;
    hook = getenv("GX_T_INTERLACE_PHASE");
    env->interlacePhase = (hook && hook[0])
        ? (gX_F32)atof((const char *)hook) : 0.0f;
    hook = getenv("GX_T_INTERLACE_ANIMATE");
    env->interlaceAnimate = (hook && hook[0]
        && atoi((const char *)hook) != 0) ? 1 : 0;
#ifndef GX_LEAN_RELEASE
    hook = getenv("GX_T_LDR_TARGET_FAIL_FRAME");
    if (hook && hook[0])
    {
        env->ldrFailSet = 1;
        env->ldrFailAt = (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_SCENE_TARGET_FAIL_FRAME");
    if (hook && hook[0])
    {
        env->targetFailSet = 1;
        env->targetFailAt = (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_AOV_DUMP");
    env->aovDump = (hook && hook[0] && hook[0] != '0') ? 1 : 0;
    env->msaaDepthDump = getenv("GX_T_MSAA_DEPTH_DUMP") != NULL;
    env->msaaColorDump = getenv("GX_T_MSAA_COLOR_DUMP") != NULL;
    env->rayMarchSurfaceDump =
        getenv("GX_RAYMARCH_SURFACE_DUMP") != NULL;
    hook = getenv("GX_T_HDR_MIP_FAIL");
    env->hdrMipFail = (hook && hook[0] == '1') ? 1 : 0;
    hook = getenv("GX_T_HDR_MIP_FAIL_FRAME");
    if (hook && hook[0])
    {
        env->hdrMipFailSet = 1;
        env->hdrMipFailAt = (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_SKY_LUT_DRAW_REJECT");
    if (hook && hook[0])
    {
        env->skyLutDrawRejectSet = 1;
        env->skyLutDrawRejectAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_SCENE_COPY_DRAW_FAIL");
    env->sceneCopyDrawFail = (hook && hook[0] == '1') ? 1 : 0;
    hook = getenv("GX_T_SCENE_COPY_BATCH_REJECT");
    env->sceneCopyBatchReject = (hook && hook[0] == '1') ? 1 : 0;
    hook = getenv("GX_T_SCENE_COPY_BATCH_REJECT_FRAME");
    if (hook && hook[0])
    {
        env->sceneCopyBatchRejectSet = 1;
        env->sceneCopyBatchRejectAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_SSR_COMP_DRAW_REJECT_FRAME");
    if (hook && hook[0])
    {
        env->ssrCompDrawRejectSet = 1;
        env->ssrCompDrawRejectAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    //[ai: idea=GX-I364] parse composite batch/setup/error/blend diagnostic hooks.
    hook = getenv("GX_T_SSR_COMP_BATCH_REJECT_FRAME");
    if (hook && hook[0])
    {
        env->ssrCompBatchRejectSet = 1;
        env->ssrCompBatchRejectAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_SSR_COMP_SETUP_ERROR_FRAME");
    if (hook && hook[0])
    {
        env->ssrCompSetupErrorSet = 1;
        env->ssrCompSetupErrorAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_SSR_COMP_PENDING_ERROR_FRAME");
    if (hook && hook[0])
    {
        env->ssrCompPendingErrorSet = 1;
        env->ssrCompPendingErrorAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_SSR_COMP_ERROR_FRAME");
    if (hook && hook[0])
    {
        env->ssrCompErrorSet = 1;
        env->ssrCompErrorAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_SSR_COMP_BLEND_SEED");
    env->ssrCompBlendSeed = (hook && hook[0] && hook[0] != '0') ? 1 : 0;
    hook = getenv("GX_T_SCENE_MASK_TRACE");
    env->sceneMaskTrace = hook != NULL;
    hook = getenv("GX_T_PRESENT_CLEAR_FAIL");
    env->presentClearFail = hook != NULL;
    hook = getenv("GX_T_PRESENT_CALLER_TARGET");
    if (hook && hook[0])
    {
        gX_U32 width = 0;
        gX_U32 height = 0;
        if (sscanf((const char *)hook, "%ux%u", &width, &height) == 2
            && width > 0 && height > 0)
        {
            env->presentCallerSet = 1;
            env->presentCallerWidth = width;
            env->presentCallerHeight = height;
        }
    }
    hook = getenv("GX_T_FXAA_DRAW_REJECT");
    env->fxaaDrawReject = hook != NULL;
    hook = getenv("GX_T_PRESENT_INHERIT_SCISSOR_FRAME");
    if (hook && hook[0])
    {
        env->presentInheritSet = 1;
        env->presentInheritAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_PRESENT_BLIT_FAIL");
    env->presentBlitFail = (hook && hook[0] == '1') ? 1 : 0;
    hook = getenv("GX_T_PRESENT_BLIT_FAIL_FRAME");
    if (hook && hook[0])
    {
        env->presentBlitFailSet = 1;
        env->presentBlitFailAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_PRESENT_SENTINEL_FRAME");
    if (hook && hook[0])
    {
        env->presentSentinelSet = 1;
        env->presentSentinelAt =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_PRESENT_SENTINEL_MODE");
    env->presentSentinelMode = (hook && hook[0]
        && hook[0] == '2') ? 2 : 1;
    env->msaaPresentDump = getenv("GX_T_MSAA_PRESENT_DUMP") != NULL;
    env->presentDump = getenv("GX_T_PRESENT_DUMP") != NULL;
    hook = getenv("GX_T_PALETTE_BLIT_FAIL");
    env->paletteBlitFail = (hook && hook[0] == '1') ? 1 : 0;
    hook = getenv("GX_T_INTERLACE_BLIT_FAIL");
    env->interlaceBlitFail = (hook && hook[0] == '1') ? 1 : 0;
    env->postfxDump = getenv("GX_T_POSTFX_DUMP") != NULL;
    hook = getenv("GX_RT_DUMP_DIR");
    env->rtDumpDirSet = (hook && hook[0]) ? 1 : 0;
#endif
    env->ready = 1;
    return env;
}

//opencode: Step 2 — frame-graph pass table. DrawTo was ~600 lines of inline
//   orchestration; every pass is now one table row {name, enable-predicate,
//   run-fn, input/output tags}, executed in table order. Predicates mirror
//   the old call-site conditions verbatim; run bodies are the old inline
//   blocks moved unchanged (bodies keep their own internal gates, profile
//   zones and debug groups). The five spanning GPU timers (+ the opaque
//   profile span) stay in DrawTo around index ranges — see the segments in
//   DrawTo. reads/writes tags come from docs/gfx_inventory_2026-09.md and
//   feed the load-time table validation (uniqueness/completeness; full
//   dataflow checking is future work).
typedef gX_I0 (*gX_GFX_Pass_Run)(gX_RendererGFX *gfx, gX_RenderTexture *);
typedef gX_I1 (*gX_GFX_Pass_Enabled)(gX_RendererGFX *gfx);
typedef struct gX_GFX_Pass {
    const gX_I8 *name;
    gX_GFX_Pass_Enabled enabled; // NULL = always (body self-gates)
    gX_GFX_Pass_Run run;
    const gX_I8 *reads;
    const gX_I8 *writes;
} gX_GFX_Pass;

//ai: numeric boundaries must track execution-table order, including transparency before SSR inputs.
typedef enum gX_GFX_PassId {
    PASS_SHADOW = 0,
    PASS_REFLECTIONS,
    PASS_SCENE_SETUP,
    //ai: GX-I168 phase 1 — the owner mask must be current before opaque
    //    shading reads it (it was previously a post-transparent diagnostic).
    PASS_PLANAR_OWNER,
    PASS_CLUSTERS,
    PASS_OPAQUE,
    PASS_TERRAIN,
    PASS_VELOCITY,
    PASS_RESOLVE,
    PASS_RAYMARCH_DEPTH,
    PASS_WATER,
    PASS_LABELS,
    PASS_TRANSPARENT,
    PASS_ORACLE_GPU,
    PASS_SSR_INPUTS,
    PASS_SSR,
    PASS_SSR_VIS,
    PASS_SCENE_COPY,
    PASS_SSR_RESOLVE,
    PASS_REFLECTION_SOURCE,
    PASS_SSGI,
    PASS_FOG,
    PASS_BLOOM,
    PASS_DIFFRACTION,
    PASS_GODRAY,
    PASS_DISPLAY,
    PASS_LENSFLARE,
    PASS_SSR_COMP,
    PASS_POSTTARGET,
    PASS_DEPTHVIS,
    PASS_PRESENT,
    //opencode: transparent-background alpha mask — after present so the layer
    //   carries the final frame, before overlays/HUD (they draw on top with
    //   their own alpha, leaving sky pixels transparent).
    PASS_SCENE_MASK,
    PASS_PARTICLES,
    PASS_WEATHER,
    PASS_SPLAT,
    PASS_MOTIONBLUR,
    PASS_DOF,
    PASS_TAA,
    PASS_SSAO,
    PASS_CONTACT,
    //opencode: insert preview after final raster composition, before overlays.
    PASS_ORACLE_PREVIEW,
    PASS_OVERLAYS,
    PASS_HUD,
    //opencode: opt-in final quantization after all presentation overlays.
    PASS_PALETTE,
    //opencode: opt-in final scanline/dot treatment after palette output.
    PASS_INTERLACE,
    PASS_RTVIEW,
    PASS_COUNT
} gX_GFX_PassId;

static gX_I1 Pass_On_SsrVis(gX_RendererGFX *gfx)
{
    return (gfx_common_depth_admitted(&gfx->common)
        && !gfx->viewportGrid.rendering && gfx->state.SHOW_SSR_VISUALIZER
        && gX_RendererGFX_SSR_MapCurrent(&gfx->ssr, maindata.frameCount));
}
//ai: Raw bypasses the optional post chain, but not the in-processing effects
//    (SSAO/SSGI/SSR/contact) that a debug Raw look may solo.
static gX_I1 Pass_On_OptionalPost(gX_RendererGFX *gfx)
{
    return (gfx->common.sceneColorFresh
        && !gfx->state.ENABLE_RAW_OUTPUT) ? 1 : 0;
}
static gX_I1 Pass_On_SceneCopy(gX_RendererGFX *gfx)
{
    return gfx->common.sceneColorFresh
        && gX_RendererGFX_Feature_HasEffects(gfx);
}
//opencode: TAA runs after present; keep compositor-layer resolves on the
//   caller's output RT even when no earlier effect engaged the chain.
static gX_I1 Pass_On_PostTarget(gX_RendererGFX *gfx)
{
    return (gX_RendererGFX_Feature_HasEffects(gfx) || gfx->state.ENABLE_TAA);
}
static gX_I1 Pass_On_SsrBase(gX_RendererGFX *gfx)
{
    return (gfx_common_depth_admitted(&gfx->common)
        && gfx->state.ENABLE_SSR
        && gX_RendererGFX_SSR_MapCurrent(&gfx->ssr, maindata.frameCount));
}
static gX_I1 Pass_On_SsrHdr(gX_RendererGFX *gfx)
{
    return gX_RendererGFX_Feature_SsrHdrEnabled(gfx);
}
static gX_I1 Pass_On_SsrComp(gX_RendererGFX *gfx)
{
    return Pass_On_SsrBase(gfx) && !Pass_On_SsrHdr(gfx)
        && gX_RendererGFX_Feature_SceneCopyCurrent(gfx,
            gX_GFX_SCENE_COPY_BLOOM);
}
static gX_I1 Pass_On_SsrResolve(gX_RendererGFX *gfx)
{
    return Pass_On_SsrBase(gfx) && Pass_On_SsrHdr(gfx);
}
static gX_I1 Pass_On_DepthVis(gX_RendererGFX *gfx)
{
    return gfx_common_depth_admitted(&gfx->common)
        && !gfx->viewportGrid.rendering && gfx->state.SHOW_DEPTH_VISUALIZER;
}
static gX_I1 Pass_On_Particles(gX_RendererGFX *gfx)
{
    return gfx->state.ENABLE_PARTICLES;
}
static gX_I1 Pass_On_Weather(gX_RendererGFX *gfx)
{
    return gfx->state.ENABLE_SNOWFALL || gfx->state.ENABLE_RAIN || gfx->state.ENABLE_FOGSPRITE;
}
static gX_I1 Pass_On_Splat(gX_RendererGFX *gfx)
{
    return gfx->state.ENABLE_SPLAT;
}
static gX_I1 Pass_On_MotionBlur(gX_RendererGFX *gfx)
{
    return gfx_common_depth_admitted(&gfx->common)
        && gfx->common.presentOutcome == GX_GFX_PRESENT_BEAUTY
        && !gfx->state.ENABLE_RAW_OUTPUT && gfx->state.ENABLE_MOTION_BLUR;
}
static gX_I1 Pass_On_Dof(gX_RendererGFX *gfx)
{
    return gfx_common_depth_admitted(&gfx->common)
        && gfx->common.presentOutcome == GX_GFX_PRESENT_BEAUTY
        && !gfx->state.ENABLE_RAW_OUTPUT && gfx->state.ENABLE_DOF;
}
static gX_I1 Pass_On_Taa(gX_RendererGFX *gfx)
{
    return gfx_common_depth_admitted(&gfx->common)
        && !gfx->state.ENABLE_RAW_OUTPUT && gfx->state.ENABLE_TAA;
}
static gX_I1 Pass_On_RtView(gX_RendererGFX *gfx)
{
    gX_I1 hook = Pipeline_Env()->rtViewActive;
    return (gfx->common.sceneColorFresh
        && !gfx->viewportGrid.rendering && hook) ? 1 : 0;
}
static gX_I1 Pass_On_Ssao(gX_RendererGFX *gfx)
{
    return gfx_common_depth_admitted(&gfx->common)
        && gfx->state.ENABLE_SSAO;
}
//opencode: contact shadows (spike 1) — hook-gated (default OFF).
static gX_I1 Pass_On_Contact(gX_RendererGFX *gfx)
{
    return (gfx_common_depth_admitted(&gfx->common)
        && !gfx->viewportGrid.rendering
        && Pipeline_Env()->contactEnabled
        && gfx->contact.map.wrapper.loadingState.loaded) ? 1 : 0;
}
static gX_I1 Pass_On_Ssgi(gX_RendererGFX *gfx)
{
    return gfx_common_depth_admitted(&gfx->common)
        && gX_RendererGFX_Feature_HasSsgi(gfx);
}

//opencode: Step 2 — pass run bodies, moved verbatim from the DrawTo inline
//   sequence (order preserved). Second parameter unnamed unless used.
static gX_I0 Pass_Run_Shadow(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_Shadow");
    GX_PROFILE_ZONE_BEGIN("gfx:shadow");
    gX_RendererGFX_Draw_Shadow(gfx);
    gX_RendererGFX_Draw_PointShadows(gfx);
    //ai: GX-I215 — reflection/cubemap captures consume these current shadow
    //    uniforms; publish them after both shadow producers finish.
    gX_RendererGFX_Shader_UploadWorldShadows(&gfx->shader, gfx);
    gX_RendererGFX_Shadow_TraceAdmission(gfx);
    GX_PROFILE_ZONE_END("gfx:shadow");
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I0 Pass_Run_Reflections(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_Reflections");
    GX_PROFILE_ZONE_BEGIN("gfx:reflections");
    gX_RendererGFX_Draw_Reflections(gfx);
    GX_PROFILE_ZONE_END("gfx:reflections");
    gX_RHI_Debug_PopGroup();
    return;
}

//opencode: paired source capture for the opt-in procedural-sky precision A/B.
//   The alternate HDR draw is taken in this frame, then normal scene setup
//   continues with the selected LDR-seeded or direct-HDR route.
static gX_I1 Pass_WriteSkyPrecisionTarget(const gX_I8 *directory,
    const gX_I8 *name, gX_U64 frame, gX_RenderTexture *target)
{
    gX_U32 width;
    gX_U32 height;
    gX_U32 channels = 4;
    gX_U64 valueCount;
    gX_F32 *pixels;
    gX_I8 path[512];
    FILE *file;
    const gX_I8 magic[8] = {'G', 'X', 'R', 'T', 'F', '3', '2', 0};
    gX_I1 writeOk;
    gX_I1 readOk;
    if (!directory || !directory[0] || !target || target->id == 0) return 0;
    width = (gX_U32)target->texture.width;
    height = (gX_U32)target->texture.height;
    if (width == 0 || height == 0) return 0;
    valueCount = (gX_U64)width * (gX_U64)height * channels;
    pixels = (gX_F32 *)malloc((size_t)(valueCount * sizeof(gX_F32)));
    if (!pixels) return 0;
    snprintf((char *)path, sizeof(path), "%s/%s_%06llu.gxrt",
        (const char *)directory, (const char *)name,
        (unsigned long long)frame);
    file = fopen((const char *)path, "wb");
    if (!file) {
        free(pixels);
        gX_TraceLog_GFX(gX_LOG_WARNING, "SKY_PAIR: cannot open %s", path);
        return 0;
    }
    readOk = gX_RHI_ReadPixelsChecked(target->id, 1, 0, 0, width, height,
        gX_RHI_RGBA, gX_RHI_FLOAT, pixels);
    writeOk = readOk && fwrite(magic, sizeof(magic), 1, file) == 1
        && fwrite(&width, sizeof(width), 1, file) == 1
        && fwrite(&height, sizeof(height), 1, file) == 1
        && fwrite(&channels, sizeof(channels), 1, file) == 1
        && fwrite(pixels, sizeof(gX_F32), (size_t)valueCount, file) == valueCount;
    fclose(file);
    free(pixels);
    if (!writeOk) {
        remove((const char *)path);
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "SKY_PAIR: readback/write rejected %s", path);
        return 0;
    }
    return 1;
}

static gX_I1 Pass_DumpSkyPrecisionPair(gX_RendererGFX *gfx)
{
    static gX_U64 lastPairFrame = (gX_U64)-1;
    const PipelineEnv *env = Pipeline_Env();
    if (!env->skyPairDirSet) return 0;
    const gX_I8 *directory = getenv("GX_SKY_PRECISION_PAIR_DIR");
    gX_U64 frame = env->skyPairFrameSet
        ? env->skyPairFrame : maindata.frameCount;
    if (!directory || !directory[0] || maindata.frameCount != frame
        || frame == lastPairFrame || !gfx->state.ENABLE_PROCEDURAL_SKY
        || gfx->proceduralSky.shader.id == 0
        || !gfx->sceneColorLDR.wrapper.loadingState.loaded
        || !gfx->bloom.hdrScene.wrapper.loadingState.loaded) return 0;
    gX_RendererGFX_Sky_DrawTo(gfx, gfx->bloom.hdrScene.wrapper.rt, 0);
    lastPairFrame = frame;
    if (!Pass_WriteSkyPrecisionTarget(directory, "skyDirectHDR", frame,
            &gfx->bloom.hdrScene.wrapper.rt)
        || !Pass_WriteSkyPrecisionTarget(directory, "skyLdrRGBA8", frame,
            &gfx->sceneColorLDR.wrapper.rt)) {
        gX_TraceLog_GFX(gX_LOG_WARNING, "SKY_PAIR: incomplete source pair at frame %llu",
            (unsigned long long)frame);
    } else {
        gX_TraceLog_GFX(gX_LOG_NOTICE, "SKY_PAIR: captured direct HDR and LDR sources at frame %llu",
            (unsigned long long)frame);
    }
    return 1;
}

//[ai: idea=GX-I336] remember the degraded HDR scene target transition so one
//   warning is emitted on entry and one notice when the target is usable again.
static gX_I1 gfxHdrFallbackActive = 0;

static gX_I0 Pass_Run_SceneSetup(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    const PipelineEnv *env = Pipeline_Env();
    gX_I1 ldrAvailable = gfx->sceneColorLDR.wrapper.loadingState.loaded;
#ifndef GX_LEAN_RELEASE
    gX_I1 ldrFailFrame = env->ldrFailSet
        && maindata.frameCount == env->ldrFailAt;
#else
    gX_I1 ldrFailFrame = 0;
#endif
    gX_I1 ldrLoaded = !ldrFailFrame && ldrAvailable
        && gfx->sceneColorLDR.wrapper.rt.id != 0
        && gfx->sceneColorLDR.wrapper.rt.texture.id != 0
        && gfx->sceneColorLDR.wrapper.rt.texture.width > 0
        && gfx->sceneColorLDR.wrapper.rt.texture.height > 0;
    gX_I1 hdrLoaded = gfx->bloom.hdrScene.wrapper.loadingState.loaded
        && gfx->bloom.hdrScene.wrapper.rt.id != 0
        && gfx->bloom.hdrScene.wrapper.rt.texture.id != 0
        && gfx->bloom.hdrScene.wrapper.rt.texture.width > 0
        && gfx->bloom.hdrScene.wrapper.rt.texture.height > 0;
    gX_I1 msaaLoaded = gfx->bloom.hdrMSAA.wrapper.loadingState.loaded
        && gfx->bloom.hdrMSAA.wrapper.rt.id != 0
        && gfx->bloom.hdrMSAA.wrapper.rt.texture.id != 0;
    gX_RenderTexture *sceneTarget = NULL;
    if (hdrLoaded) {
        sceneTarget = &gfx->bloom.hdrScene.wrapper.rt;
        if (msaaLoaded) sceneTarget = &gfx->bloom.hdrMSAA.wrapper.rt;
    } else if (ldrLoaded) {
        sceneTarget = &gfx->sceneColorLDR.wrapper.rt;
    }
#ifndef GX_LEAN_RELEASE
    gX_I1 targetFailFrame = env->targetFailSet
        && maindata.frameCount == env->targetFailAt;
    if (targetFailFrame) sceneTarget = NULL;
#else
    gX_I1 targetFailFrame = 0;
#endif
    gfx->second.rt = sceneTarget;
    if (!sceneTarget) {
        gfx->common.sceneColorFresh = 0;
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "SCENE_TARGET: frame=%llu ldr=%d hdr=%d forced=%d "
            "target=0 accepted=0",
            (unsigned long long)maindata.frameCount, (gX_I32)ldrLoaded,
            (gX_I32)hdrLoaded, (gX_I32)targetFailFrame);
        return;
    }
    if (ldrLoaded) {
        gX_Drawing_BeginTexture(gfx->sceneColorLDR.wrapper.rt);
            gX_Drawing_ClearBG(gfx->sky.color);
        gX_Drawing_EndTexture();
    }
#ifndef GX_LEAN_RELEASE
    if (ldrFailFrame)
        gfx->sceneColorLDR.wrapper.loadingState.loaded = 0;
#endif
    gX_RendererGFX_Draw_Sky(gfx);
#ifndef GX_LEAN_RELEASE
    if (ldrFailFrame)
        gfx->sceneColorLDR.wrapper.loadingState.loaded = ldrAvailable;
#endif
    gX_I1 pairedSkyDraw = Pass_DumpSkyPrecisionPair(gfx);

    gX_I1 needHdrSceneDepth = gX_RendererGFX_Feature_NeedHdr(gfx);
    if (needHdrSceneDepth && !hdrLoaded) {
        needHdrSceneDepth = false;
        if (!gfxHdrFallbackActive) {
            gfxHdrFallbackActive = 1;
            GX_LOG_EVENT(gX_LOG_MODULE_GFX, gX_LOG_WARNING,
                "gfx", "target_fallback",
                "target=hdrScene fallback=sceneColorLDR reason=unavailable",
                "DrawTo: needHdrSceneDepth but hdrScene not loaded — falling back to sceneColorLDR");
        }
    } else if (gfxHdrFallbackActive) {
        gfxHdrFallbackActive = 0;
        if (needHdrSceneDepth) {
            GX_LOG_EVENT(gX_LOG_MODULE_GFX, gX_LOG_NOTICE,
                "gfx", "target_fallback",
                "target=hdrScene fallback=none reason=recovered",
                "DrawTo: hdrScene loaded — HDR scene depth restored");
        }
    }
    //opencode: Phase 1 — single scene-target selection (was 4 second.rt
    //   writes plus the MSAA handle swap). The seed fills the target with
    //   sky content so water/transparent/labels/decals accumulate there even
    //   with effects off — the final blit reads hdrScene, so this keeps
    //   those passes visible. MSAA renders into the named hdrMSAA target;
    //   resolve copies it to hdrScene (no handle mutation, so every
    //   hdrScene.texture reader stays valid all frame).
    gX_I1 directHdrSky = env->skyDirectHdr
        && gfx->state.ENABLE_PROCEDURAL_SKY
        && gfx->proceduralSky.shader.id > 0
        && hdrLoaded;
    if (directHdrSky) {
        if (sceneTarget != &gfx->bloom.hdrScene.wrapper.rt || !pairedSkyDraw) {
            gX_I1 directAccepted = gX_RendererGFX_Sky_DrawTo(gfx, *sceneTarget, 0);
            gfx->second.skipColorClear = directAccepted ? true : false;
        } else {
            gfx->second.skipColorClear = true;
        }
    } else if (hdrLoaded) {
        gX_I1 seededFromLdr = ldrLoaded && gfx->second.skipColorClear;
        if (seededFromLdr || !gfx->second.skipColorClear) {
            gX_Drawing_BeginTexture(*sceneTarget);
                gX_Drawing_ClearBG(gfx->sky.color);
                if (seededFromLdr)
                    gX_Texture_Draw(gfx->sceneColorLDR.wrapper.rt.texture,
                        (gX_Texture_Draw_Params){
                        .dst = (gX_Rectangle){0, 0, (gX_F32)maindata.renderWidth, (gX_F32)maindata.renderHeight},
                        .tint = gX_WHITE,
                        .scale = {1, 1}
                    });
            gX_Drawing_EndTexture();
        }
    }
    if (env->sceneTargetTrace || targetFailFrame)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SCENE_TARGET: frame=%llu ldr=%d hdr=%d msaa=%d target=%u "
            "accepted=1",
            (unsigned long long)maindata.frameCount, (gX_I32)ldrLoaded,
            (gX_I32)hdrLoaded, (gX_I32)msaaLoaded,
            sceneTarget->texture.id);
    return;
}
static gX_I0 Pass_Run_Opaque(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    //opencode: no MRT drawbuffers — per-pixel roughness rides the color alpha
    //   (the MRT location-1 output is dropped by the NVIDIA driver with the
    //   full VS_OUT interface; see update.c note)
    gX_RendererGFX_Draw_Opaque(gfx);
    return;
}
static gX_I0 Pass_Run_Velocity(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    //opencode: v0.1.38 — motion vectors right after opaque (models' params +
    //   camera are current; consumers TAA/SSGI read it later)
    gX_RendererGFX_Velocity_Draw(gfx);
    //opencode: Paper 2 spike 3 — validate the baked terrain velocity
    //   against the CPU reproject (fresh buffer, hook-gated inside).
    gX_RendererGFX_Terrain_VelocityStats(gfx);
    return;
}
static gX_I0 Pass_Run_Terrain(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    //opencode: Paper 2 spike — marched terrain depth into the scene target
    //   (self-gates on GX_T_TERRAINDEPTH inside; absent by default).
    gX_RendererGFX_Terrain_Draw(gfx);
    return;
}
//ai: reuse the native RT float-readback format for the focused shared-depth oracle.
#ifndef GX_LEAN_RELEASE
static gX_I0 Pass_Dump_RtViewTarget(const gX_I8 *name,
    gX_RenderTexture *target, gX_I1 depthTarget);

//ai: GX-I207 — opt-in temporal AOV dump. Unlike GX_RT_VIEW this does not draw
//    into the canvas, so a temporal capture can keep its beauty backbuffer
//    while dumping the same frame's color, depth and shading normal.
static gX_I0 Pass_Dump_AovBundle(gX_RendererGFX *gfx)
{
    if (!Pipeline_Env()->aovDump) return;
    Pass_Dump_RtViewTarget("aov_color",
        &gfx->bloom.hdrScene.wrapper.rt, 0);
    Pass_Dump_RtViewTarget("aov_depth",
        &gfx->bloom.hdrScene.wrapper.rt, 1);
    if (gX_RendererGFX_SSR_NormalCurrent(&gfx->ssr, maindata.frameCount))
        Pass_Dump_RtViewTarget("aov_normal",
            &gfx->ssr.normalMap.wrapper.rt, 0);
    if (gX_RendererGFX_Velocity_Current(
            &gfx->velocity, maindata.frameCount))
        Pass_Dump_RtViewTarget("aov_velocity",
            &gfx->velocity.map.wrapper.rt, 0);
}
#endif

static gX_I0 Pass_Run_Resolve(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    const PipelineEnv *env = Pipeline_Env();
    //ai: GX-I192 — no admitted scene target means no resolve/freshness.
    if (!gfx->second.rt || gfx->second.rt->id == 0
        || gfx->second.rt->texture.id == 0) {
        gfx->common.sceneColorFresh = 0;
        gfx->common.sceneDepthFresh = 0;
        if (env->sceneTargetTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "MSAA_RESOLVE: frame=%llu skipped=1 accepted=0",
                (unsigned long long)maindata.frameCount);
        return;
    }
    //opencode: resolve MSAA BEFORE water — water samples scene color as a
    //   sampler2D, which is invalid on the multisample texture (Phase 1:
    //   the named hdrMSAA target is never sampled, only resolved here).
    gfx->common.sceneColorFresh = gX_RendererGFX_MSAA_Resolve(gfx);
#ifndef GX_LEAN_RELEASE
    //ai: G02 — dump depth immediately after resolve, before water/SDF writes.
    //ai: P1-1 — dump the resolved color beside it so a failed resolve is
    //    witnessed against the previous scene instead of being accepted.
    if (env->msaaDepthDump)
        Pass_Dump_RtViewTarget("msaa_resolved_depth",
            &gfx->bloom.hdrScene.wrapper.rt, 1);
    if (env->msaaColorDump)
        Pass_Dump_RtViewTarget("msaa_resolved_color",
            &gfx->bloom.hdrScene.wrapper.rt, 0);
#endif
    return;
}

//ai: hybrid SDF enters after MSAA resolve and before water/screen-space
//   consumers, while the raster depth is still the current frame's.
static gX_I1 Pass_On_RaymarchDepth(gX_RendererGFX *gfx)
{
    return gfx_common_depth_admitted(&gfx->common)
        && renderer.state.raymarchDepth != 0 && renderer.raymarch.data
        && renderer.raymarch.amount > 0 && gfx->bloom.hdrScene.wrapper.loadingState.loaded;
}

//ai: depth-tested writes avoid reading any attachment of the active HDR framebuffer.
static gX_I0 Pass_Run_RaymarchDepth(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    //ai: shared depth does not need a full-res shaded march. The hybrid fill
    //   owns SDF color at the module render scale; the depth-only pass keeps
    //   the full-res attachment exact for water/SSR/SSAO/TAA consumers.
    gX_RenderTexture *sceneRT = &gfx->bloom.hdrScene.wrapper.rt;
    //ai: GX-I196 — mode 1 is the color overlay only; draw it here while the
    //   raster depth is fresh. Mode 2 additionally publishes shared depth for
    //   later consumers.
    gX_RendererRaymarch_DrawHybrid(renderer.raymarch.data,sceneRT,sceneRT->depth);
    if (renderer.state.raymarchDepth == 1)
        return;
    gX_RendererRaymarch_DrawSharedDepthOnly(renderer.raymarch.data,sceneRT);
    //ai: ownership follows the resolved shared depth, not raster geometry hidden behind an SDF.
    const PipelineEnv *env = Pipeline_Env();
    if (env->rayMarchTemporal && gfx->state.ENABLE_TAA
        && gX_RendererGFX_Velocity_Current(&gfx->velocity,
            maindata.frameCount))
        gX_RendererRaymarch_DrawSharedTemporal(renderer.raymarch.data,
            &gfx->velocity.map.wrapper.rt,gfx->bloom.hdrScene.wrapper.rt.depth);
#ifndef GX_LEAN_RELEASE
    if (!env->rtViewSet)
    {
        gX_I1 surface = env->rayMarchSurfaceDump;
        Pass_Dump_RtViewTarget(surface ? "hybrid_surface" : "hybrid_depth",
            &gfx->bloom.hdrScene.wrapper.rt,!surface);
    }
#endif
}

static gX_I0 Pass_Run_Water(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    if (!gfx_common_depth_admitted(&gfx->common)) return;
    gX_RHI_Enable(gX_RHI_DEPTH_TEST);
    gX_RendererGFX_Draw_Water(gfx);
    return;
}
static gX_I0 Pass_Run_Labels(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    if (!gfx->common.sceneColorFresh) return;
    gX_RHI_Debug_PushGroup("GFX_TextLabels");
    {
        gX_RenderTexture *target = gX_RendererGFX_Feature_SceneColorTarget(gfx);
        if (target) {
            gX_Drawing_BeginTexture(*target);
                gX_RendererGFX_Draw_TextLabels(gfx);
            gX_Drawing_EndTexture();
        }
    }
    gX_RHI_Debug_PopGroup();
    return;
}
//ai: GX-I168 — visible planar receiver/plane ownership prepass.
static gX_I1 Pass_On_PlanarOwner(gX_RendererGFX *gfx)
{
    return gfx->reflection.planarOwnerEnabled
        && gfx->reflection.planarOwner.wrapper.loadingState.loaded
        && gfx->bloom.hdrScene.wrapper.loadingState.loaded;
}
static gX_I0 Pass_Run_PlanarOwner(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    GX_PROFILE_ZONE_BEGIN("gfx:planar_owner");
    gX_RendererGFX_Planar_DrawOwner(gfx);
    GX_PROFILE_ZONE_END("gfx:planar_owner");
    return;
}
static gX_I0 Pass_Run_SsrInputs(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gfx->ssr.normalMapFrame = 0;
    if (!gfx_common_depth_admitted(&gfx->common)) {
        gfx->common.hdrMipsFrame = 0;
        gfx->ssr.skyLutFrame = 0;
        gfx->ssr.fogLutFrame = 0;
        gfx->ssr.hizFresh = 0;
        return;
    }
    const PipelineEnv *env = Pipeline_Env();
    gfx->ssr.hizFresh = 0;
    //opencode: SSR inputs — color mips (rough-surface blur), sky LUT, Hi-Z chain.
    //   The hdrScene depth itself is NOT mipmapped anymore: the SSR march uses
    //   the dedicated min-reduced Hi-Z chain (R32F) for correct conservative
    //   ray marching (averaged depth mips let rays tunnel through thin walls).
    {
        gX_U32 depthId = gfx->bloom.hdrScene.wrapper.rt.depth.id;
        if (depthId > 0) {
            gX_RHI_Tex_Param(depthId, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_NEAREST);
            gX_RHI_Tex_Param(depthId, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_NEAREST);
            gX_RHI_Tex_Param(depthId, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_COMPARE_MODE, gX_RHI_NONE);
        }
    }
    gX_U32 colorId = gfx->bloom.hdrScene.wrapper.rt.texture.id;
    if (gfx->state.ENABLE_SSR)
        gX_RendererGFX_SSR_DrawNormals(gfx);
#ifndef GX_LEAN_RELEASE
    Pass_Dump_AovBundle(gfx);
#endif
    //ai: GX-I165 — source-map-only runs need the forward id prepass even when
    //    SSR is off; F0-only prepass remains gated by the SSR consumer.
    if (gfx->ssr.sourceMapEnabled
        || (gfx->state.ENABLE_SSR && gfx->ssr.materialF0Enabled))
        gX_RendererGFX_SSR_DrawMaterial(gfx);
    if (gfx->state.ENABLE_SSR)
    {
        if (colorId > 0)
        {
            //ai: GX-I192 — a token is proof of a generated multi-level chain,
            //    not proof that GenMipmap was called.
            gX_I32 mipMaxLevel = gX_RHI_Tex_GetParam(colorId,
                gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAX_LEVEL);
#ifndef GX_LEAN_RELEASE
            gX_I1 mipRejected = env->hdrMipFail
                || (env->hdrMipFailSet
                    && maindata.frameCount == env->hdrMipFailAt);
#else
            gX_I1 mipRejected = 0;
#endif
            gX_I1 mipOk = 0;
            if (!mipRejected && mipMaxLevel >= 1) {
                gX_RHI_Tex_Param(colorId, gX_RHI_TEXTURE_2D,
                    gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR_MIPMAP_LINEAR);
                while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
                gX_RHI_Tex_GenMipmap(colorId, gX_RHI_TEXTURE_2D);
                mipOk = gX_RHI_GetError() == gX_RHI_NO_ERROR;
            }
            if (!mipOk) {
                gX_RHI_Tex_Param(colorId, gX_RHI_TEXTURE_2D,
                    gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR);
                gfx->common.hdrMipsFrame = 0;
            } else {
                gfx->common.hdrMipsFrame = (gX_U32)maindata.frameCount;
            }
            if (env->hdrMipTrace || !mipOk)
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "HDR_MIPS_GEN: frame=%llu tex=%u maxLevel=%d "
                    "rejected=%d accepted=%d token=%llu",
                    (unsigned long long)maindata.frameCount, colorId,
                    mipMaxLevel, (gX_I32)mipRejected, (gX_I32)mipOk,
                    (unsigned long long)gfx->common.hdrMipsFrame);
        }
        if (gfx->ssr.skyLut.wrapper.loadingState.loaded) {
#ifndef GX_LEAN_RELEASE
            //ai: GX-I133 F01 — reject the sky LUT quad to prove a failed base
            //    cannot publish a current fog LUT.
            if (env->skyLutDrawRejectSet
                && maindata.frameCount == env->skyLutDrawRejectAt)
                gX_Drawing_RejectNextScreenQuad();
#endif
            gX_I1 skyProduced = gX_RendererGFX_Sky_DrawTo(gfx,
                gfx->ssr.skyLut.wrapper.rt, 1);
            gfx->ssr.skyLutFrame = skyProduced ? maindata.frameCount : 0;
        } else {
            gfx->ssr.skyLutFrame = 0;
        }
        //opencode: v0.3.8 - fog delta LUT: sky escapes in the SSR carry the
        //   same fog as the direct view (kills the mirror-horizon seam).
        //ai: Raw bypasses fog at the producer as well as the consumer.
        if (gX_RendererGFX_Feature_VolumeFogEnabled(gfx))
            gX_RendererGFX_FogVolume_LutPass(gfx);
        gX_RendererGFX_SSR_HiZ_Chain(gfx);
    }
    else if (colorId > 0)
    {
        //ai: G04 — no SSR means no scene mip consumer; restore level 0.
        gX_RHI_Tex_Param(colorId, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR);
        gfx->common.hdrMipsFrame = 0;
    }
    if (env->hdrMipTrace)
    {
        gX_I32 minFilter = gX_RHI_Tex_GetParam(colorId,
            gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER);
        gX_I32 maxLevel = gX_RHI_Tex_GetParam(colorId,
            gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAX_LEVEL);
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "HDR_MIPS: frame=%llu phase=inputs ssr=%d tex=%u token=%llu "
            "min=0x%x maxLevel=%d",
            (unsigned long long)maindata.frameCount,
            (gX_I32)gfx->state.ENABLE_SSR, colorId,
            (unsigned long long)gfx->common.hdrMipsFrame,
            minFilter, maxLevel);
    }
    gX_GL_DumpState("after_depth_mip");
    return;
}
static gX_I0 Pass_Run_Ssr(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gfx->ssr.resolveFrame = 0;
    if (!gfx_common_depth_admitted(&gfx->common)) {
        gfx->ssr.drewThisFrame = 0;
        gfx->ssr.mapFrame = 0;
        gfx->common.hdrMipsFrame = 0;
        return;
    }
    gX_RHI_Debug_PushGroup("GFX_SSR");
    GX_PROFILE_ZONE_BEGIN("gfx:ssr");
    gX_RendererGFX_Draw_SSR(gfx);
    gX_RendererGFX_SSR_DumpMapStats(gfx);
    GX_PROFILE_ZONE_END("gfx:ssr");
    gX_GL_DumpState("after_ssr_draw");

    //ai: G04 — scene-color mips are pre-fog SSR input only. Restore level 0
    //    for every post-SSR consumer; a retained chain is not current data.
    const PipelineEnv *env = Pipeline_Env();
    gX_I1 restoreLinear = env->hdrMipRestoreLinear;
    gX_U32 colorId = gfx->bloom.hdrScene.wrapper.rt.texture.id;
    if (restoreLinear && colorId > 0)
    {
        gX_RHI_Tex_Param(colorId, gX_RHI_TEXTURE_2D,
            gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR);
        gfx->common.hdrMipsFrame = 0;
    }
    if (env->hdrMipTrace)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "HDR_MIPS: frame=%llu phase=post_ssr filter=%s token=%llu",
            (unsigned long long)maindata.frameCount,
            restoreLinear ? "linear" : "mipmap",
            (unsigned long long)gfx->common.hdrMipsFrame);

    //opencode: close the GFX_SSR debug group here — its pop was inside the
    //   ENABLE_BLOOM-gated effects block, leaking 1 push per frame whenever
    //   bloom was disabled. After 64 frames the debug-group stack overflowed
    //   (GL_STACK_OVERFLOW every frame thereafter).
    gX_RHI_Debug_PopGroup(); // GFX_SSR
    return;
}
static gX_I0 Pass_Run_Transparent(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    if (!gfx->common.sceneColorFresh) return;
    gX_RHI_Debug_PushGroup("GFX_Transparent");
    GX_PROFILE_ZONE_BEGIN("gfx:transparent");
    gX_RendererGFX_Draw_Transparent(gfx);
    //opencode: decals render into hdrScene (with its depth) — previously the
    //   default framebuffer, which never reached the presented canvas
    {
        gX_RenderTexture *decalTarget = gX_RendererGFX_Feature_SceneColorTarget(gfx);
        if (gfx->state.ENABLE_DECALS && gfx->decals.amount > 0 && decalTarget) {
            gX_Drawing_BeginTexture(*decalTarget);
                gX_RendererGFX_Draw_Decals(gfx);
            gX_Drawing_EndTexture();
        } else if (gfx->state.ENABLE_DECALS && gfx->decals.amount > 0) {
            gX_RendererGFX_Draw_Decals(gfx);
        }
    }
    GX_PROFILE_ZONE_END("gfx:transparent");
    gX_RHI_Debug_PopGroup();
    gX_GL_DumpState("before_effects");
    return;
}
static gX_I1 Pass_On_OracleGPU(gX_RendererGFX *gfx)
{
    return gfx->common.sceneColorFresh
        && (gX_RendererGFX_OracleGPU_Enabled()
        || gX_RendererGFX_OracleGPU_ReferenceEnabled(gfx)
        || (gfx->oracleGpu.previewMode != GX_GFX_RAY_PREVIEW_RASTER
            && gX_RendererGFX_OracleGPU_Available()))
        && gfx->bloom.hdrScene.wrapper.loadingState.loaded;
}
static gX_I0 Pass_Run_OracleGPU(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    GX_PROFILE_ZONE_BEGIN("gfx:oracle_gpu");
    gX_RendererGFX_OracleGPU_Draw(gfx);
    GX_PROFILE_ZONE_END("gfx:oracle_gpu");
    return;
}
//opencode: preview is an editor-only override and never runs on the GL33 path.
static gX_I1 Pass_On_OraclePreview(gX_RendererGFX *gfx)
{
    return gfx->common.sceneColorFresh
        && gfx->oracleGpu.previewMode != GX_GFX_RAY_PREVIEW_RASTER
        && gX_RendererGFX_OracleGPU_Available();
}
static gX_I0 Pass_Run_OraclePreview(gX_RendererGFX *gfx,
    gX_RenderTexture *outputRT)
{
    gX_RenderTexture *target = outputRT ? outputRT : &renderer.canvas;
    gX_RendererGFX_OracleGPU_Present(gfx, target);
    return;
}
static gX_I0 Pass_Run_SsrVis(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    GX_PROFILE_ZONE_BEGIN("gfx:ssr_visualizer");
    gX_Drawing_BeginTexture(gfx->bloom.hdrScene.wrapper.rt);
        gX_Rectangle ssrRect = {0, 0, (gX_F32)maindata.renderWidth, (gX_F32)maindata.renderHeight};
        gX_Texture_Draw(gfx->ssr.map.wrapper.rt.texture, (gX_Texture_Draw_Params){
            .dst = ssrRect, .tint = gX_WHITE, .scale = {1, 1}
        });
    gX_Drawing_EndTexture();
    GX_PROFILE_ZONE_END("gfx:ssr_visualizer");
    return;
}
static gX_I0 Pass_Run_Clusters(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    //opencode: v0.5.0 — rebuild the tile light grid every frame OUTSIDE the
    //   effects gate: it feeds the LIGHTING (shader.c binds it when
    //   ENABLE_CLUSTERED), not the post chain. Was inside the gfx_hasEffects
    //   block since v0.3.2, so with the default all-effects-off state the
    //   clustered path never ran (no grid, no consumer — legacy in disguise).
    gX_RendererGFX_LightClusters_Build(gfx);
    return;
}
//ai: G06 test seed — paint a scratch magenta so an unseeded read is visible.
static gX_I1 SceneCopy_ClearMagenta(gX_RenderTexture_Wrapper *Target,
    gX_F32 *outPixel, gX_I1 *outRestored)
{
    for (gX_I32 i = 0; i < 4; i++)
        if (outPixel) outPixel[i] = 0.0f;
    if (outRestored) *outRestored = 0;
    if (!Target || !Target->loadingState.loaded || Target->rt.id == 0)
        return 0;
    gX_I1 scissorWas = gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST);
    gX_I32 scissorBox[4] = {0, 0, 0, 0};
    gX_RHI_GetIntegerv(gX_RHI_SCISSOR_BOX, scissorBox);
    gX_F32 clearWas[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    gX_RHI_GetFloatv(gX_RHI_COLOR_CLEAR_VALUE, clearWas);
    gX_Drawing_BeginTexture(Target->rt);
    gX_Drawing_ClearBG((gX_Color){255, 0, 255, 255});
    gX_Drawing_EndTexture();
    gX_RHI_ClearColor(clearWas[0], clearWas[1], clearWas[2], clearWas[3]);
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
    if (outRestored) *outRestored = restored;
    gX_F32 pixel[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    gX_I1 readOk = gX_RHI_ReadPixelsChecked(Target->rt.id, 1,
        0, 0, 1, 1, gX_RHI_RGBA, gX_RHI_FLOAT, pixel);
    if (outPixel)
        for (gX_I32 i = 0; i < 4; i++) outPixel[i] = pixel[i];
    return restored && readOk && pixel[0] > 0.9f && pixel[1] < 0.1f
        && pixel[2] > 0.9f && pixel[3] > 0.9f;
}

static gX_I0 SceneCopy_Seed(gX_RendererGFX *gfx, const PipelineEnv *env)
{
    if (!env->sceneCopySeedSet) return;
    gX_F32 ssrPixel[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    gX_F32 scenePixel[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    gX_I1 ssrRestored = 0;
    gX_I1 sceneRestored = 0;
    gX_I1 ssrOk = 0;
    gX_I1 sceneOk = 0;
    if (env->sceneCopySeedSsr)
        ssrOk = SceneCopy_ClearMagenta(&gfx->bloom.ssrScene.wrapper,
            ssrPixel, &ssrRestored);
    if (env->sceneCopySeedScene)
        sceneOk = SceneCopy_ClearMagenta(&gfx->bloom.scene.wrapper,
            scenePixel, &sceneRestored);
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "SCENE_COPY_SEED: frame=%llu ssr=%d scene=%d",
        (unsigned long long)maindata.frameCount,
        (gX_I32)env->sceneCopySeedSsr, (gX_I32)env->sceneCopySeedScene);
    if (env->sceneCopySeedSsr)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SCENE_COPY_SEED_CHECK: frame=%llu target=ssr ok=%d "
            "r=%.3f g=%.3f b=%.3f a=%.3f restored=%d",
            (unsigned long long)maindata.frameCount, (gX_I32)ssrOk,
            ssrPixel[0], ssrPixel[1], ssrPixel[2], ssrPixel[3],
            (gX_I32)ssrRestored);
    if (env->sceneCopySeedScene)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SCENE_COPY_SEED_CHECK: frame=%llu target=scene ok=%d "
            "r=%.3f g=%.3f b=%.3f a=%.3f restored=%d",
            (unsigned long long)maindata.frameCount, (gX_I32)sceneOk,
            scenePixel[0], scenePixel[1], scenePixel[2], scenePixel[3],
            (gX_I32)sceneRestored);
}

static gX_I0 Pass_Run_SceneCopy(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    //opencode: hunt - the composite chain (scene copy + compositeTarget)
    //   must engage for ANY effect that reads/writes it, not just the
    //   classic list: motion blur reads compositeTarget (empty canvas
    //   without the chain) and motionblur/dof/particles write back to it,
    //   so with everything else off their output was silently discarded
    //   by the final blit (which never reads canvas). TAA/FXAA are
    //   self-sufficient (write into hdrScene/LDR, the blit sources).
    //ai: G06 — publish the seed this frame; a retained scratch never qualifies.
    const PipelineEnv *env = Pipeline_Env();
    gfx->common.sceneCopyFrame = 0;
    gfx->common.sceneCopyTarget = gX_GFX_SCENE_COPY_NONE;
    SceneCopy_Seed(gfx, env);
    gX_I1 forceFail = env->sceneCopyFail;
    gX_I1 sceneReady = !forceFail
        && gfx->bloom.scene.wrapper.loadingState.loaded
        && gfx->bloom.scene.wrapper.rt.id != 0
        && gfx->bloom.scene.wrapper.rt.texture.id != 0;
    gX_I1 outputValid = outputRT && outputRT->id != 0
        && outputRT->texture.id != 0;
    gX_I1 hdrSsr = gX_RendererGFX_Feature_SsrHdrEligible(gfx);
    gX_RendererGFX_DisplayRouter_SceneCopyResult route = gX_RendererGFX_DisplayRouter_SceneCopy(
        sceneReady, hdrSsr, outputValid);
    if (route == GX_DISPLAY_SCENE_COPY_DIRECT_CALLER) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "DrawTo: composite scratch unavailable; presenting directly");
        gfx->common.compositeTarget = outputRT;
        if (env->sceneCopyTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "SCENE_COPY: frame=%llu route=%d seeded=%d fail=%d draw=-1",
                (unsigned long long)maindata.frameCount, (gX_I32)route,
                gfx->common.sceneCopyTarget, (gX_I32)forceFail);
        return;
    }
    if (route == GX_DISPLAY_SCENE_COPY_DIRECT_CANVAS) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "DrawTo: composite scratch unavailable; presenting directly");
        gfx->common.compositeTarget = &renderer.canvas;
        if (env->sceneCopyTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "SCENE_COPY: frame=%llu route=%d seeded=%d fail=%d draw=-1",
                (unsigned long long)maindata.frameCount, (gX_I32)route,
                gfx->common.sceneCopyTarget, (gX_I32)forceFail);
        return;
    }
    GX_PROFILE_ZONE_BEGIN("gfx:scene_copy");
    gX_Texture srcTex;
    if (gX_RendererGFX_Feature_NeedHdr(gfx) && gfx->bloom.hdrScene.wrapper.loadingState.loaded) {
        srcTex = gfx->bloom.hdrScene.wrapper.rt.texture;
    } else if (gfx->sceneColorLDR.wrapper.loadingState.loaded) {
        srcTex = gfx->sceneColorLDR.wrapper.rt.texture;
    } else {
        srcTex = gfx->bloom.hdrScene.wrapper.rt.texture;
    }
    //opencode: REPLACE write — the hdrScene alpha carries the per-pixel SSR
    //   roughness; a blend would darken the copy (dst*(1-a) + src*a with
    //   a=roughness<1) and the SSR already reads hdrScene directly
    gX_RHI_BlendState scPB;
    gX_RHI_Blend_Save(&scPB);
    gX_RHI_Disable(gX_RHI_BLEND);
    //ai: HDR SSR copies the linear scene into ssrScene, then resolves the SSR
    //    map there before display. The legacy path keeps the post-display
    //    bloom.scene composite. Raw never takes the HDR route, so bloom flags
    //    cannot move SSR across the display boundary.
    gX_RenderTexture *copyTarget = route == GX_DISPLAY_SCENE_COPY_SSR_SCENE
        ? &gfx->bloom.ssrScene.wrapper.rt : &gfx->bloom.scene.wrapper.rt;
    gX_I1 copyDrawOk = 1;
#ifndef GX_LEAN_RELEASE
    if (env->sceneCopyDrawFail) copyDrawOk = 0;
#endif
    while (copyDrawOk && gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
    //[ai: idea=GX-I364] publish the copy only after validated batch submission.
    gX_U32 rejectsBefore = gX_RHI_Validate_DrawRejects();
    gX_U32 pendingBefore = gX_RHI_Validate_PendingErrors();
    gX_I1 copySubmitted = 0;
    gX_Drawing_BeginTexture(*copyTarget);
#ifndef GX_LEAN_RELEASE
    if (copyDrawOk && (env->sceneCopyBatchReject
            || (env->sceneCopyBatchRejectSet
                && maindata.frameCount == env->sceneCopyBatchRejectAt)))
        gX_Batch_RejectNextFlush();
#endif
    if (copyDrawOk)
        gX_Texture_Draw(srcTex, (gX_Texture_Draw_Params){
            .dst = {0, 0, (gX_F32)maindata.renderWidth,
                (gX_F32)maindata.renderHeight},
            .tint = gX_WHITE, .scale = {1, 1}
        });
    if (copyDrawOk)
        copySubmitted = gX_Batch_LastFlushAccepted();
    if (copyDrawOk)
        gX_Batch_Flush();
    gX_Drawing_EndTexture();
    if (copyDrawOk)
    {
        gX_U32 rejects = gX_RHI_Validate_DrawRejects() - rejectsBefore;
        gX_U32 pendingErrors = gX_RHI_Validate_PendingErrors() - pendingBefore;
        gX_U32 glError = gX_RHI_GetError();
        copyDrawOk = copySubmitted && rejects == 0 && pendingErrors == 0
            && glError == gX_RHI_NO_ERROR;
    }
    gX_RHI_Blend_Restore(&scPB);
    GX_PROFILE_ZONE_END("gfx:scene_copy");

    if (!copyDrawOk)
    {
        //ai: P2 — a rejected scene copy must not publish a current scratch or
        //    leave downstream effects reading retained content.
        gfx->common.sceneCopyFrame = 0;
        gfx->common.sceneCopyTarget = gX_GFX_SCENE_COPY_NONE;
        gfx->common.compositeTarget = outputRT ? outputRT : &renderer.canvas;
        if (env->sceneCopyTrace || !copyDrawOk)
            gX_TraceLog_GFX(gX_LOG_ERROR,
                "SCENE_COPY: frame=%llu route=%d seeded=%d fail=%d draw=0",
                (unsigned long long)maindata.frameCount, (gX_I32)route,
                gfx->common.sceneCopyTarget, (gX_I32)forceFail);
        return;
    }

    gfx->common.sceneCopyFrame = (gX_U32)maindata.frameCount;
    gfx->common.sceneCopyTarget = route == GX_DISPLAY_SCENE_COPY_SSR_SCENE
        ? gX_GFX_SCENE_COPY_SSR : gX_GFX_SCENE_COPY_BLOOM;
    if (env->sceneCopyTrace)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SCENE_COPY: frame=%llu route=%d seeded=%d fail=%d draw=1",
            (unsigned long long)maindata.frameCount, (gX_I32)route,
            gfx->common.sceneCopyTarget, (gX_I32)forceFail);
    gfx->common.compositeTarget = &gfx->bloom.scene.wrapper.rt;
    return;
}
static gX_I0 Pass_Run_Bloom(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_Bloom");
    GX_PROFILE_ZONE_BEGIN("gfx:bloom");
    gX_RendererGFX_Bloom_Draw(gfx);
    GX_PROFILE_ZONE_END("gfx:bloom");
    gX_RHI_Debug_PopGroup();
    gX_GL_DumpState("after_bloom");
    return;
}
static gX_I0 Pass_Run_Ssgi(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_SSGI");
    gX_RendererGFX_SSGI_Draw(gfx);
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I1 Pass_On_Diffraction(gX_RendererGFX *gfx)
{
    return gfx->common.sceneColorFresh
        && !gfx->state.ENABLE_RAW_OUTPUT && gfx->state.ENABLE_DIFFRACTION;
}
static gX_I0 Pass_Run_Diffraction(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    GX_PROFILE_ZONE_BEGIN("gfx:diffraction");
    gX_RendererGFX_Diffraction_Draw(gfx);
    GX_PROFILE_ZONE_END("gfx:diffraction");
    return;
}
static gX_I0 Pass_Run_Godray(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_Godray");
    GX_PROFILE_ZONE_BEGIN("gfx:godrays");
    gX_RendererGFX_Godray_Draw(gfx);
    GX_PROFILE_ZONE_END("gfx:godrays");
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I0 Pass_Run_Display(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    if (gfx->common.displayFresh) return;
    gX_RenderTexture *source = gfx->common.hdrComposeTarget;
    if (!source || source->id == 0 || source->texture.id == 0) return;
    gX_RenderTexture *displayTgt = gfx->common.compositeTarget;
    if (!displayTgt || displayTgt->id == 0 || displayTgt->texture.id == 0)
        displayTgt = gfx->bloom.scene.wrapper.loadingState.loaded
            ? &gfx->bloom.scene.wrapper.rt : &renderer.canvas;
    if (!gX_RendererGFX_Display_Draw(gfx, source->texture, displayTgt)) return;
    gfx->common.displayTarget = displayTgt;
    gfx->common.displayFresh = 1;
    {
        static gX_I1 loggedDisplay = 0;
        gX_I1 trace = Pipeline_Env()->displayPassTrace;
        if (!loggedDisplay || trace)
        {
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "DISPLAY_PASS: source=%u target=%u domain=display",
                source->texture.id, displayTgt->texture.id);
            loggedDisplay = 1;
        }
        if (trace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "DISPLAY_SOURCE: frame=%llu source=%u target=%u",
                (unsigned long long)maindata.frameCount,
                source->texture.id, displayTgt->texture.id);
    }
}
static gX_I0 Pass_Run_Lensflare(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_LensFlare");
    GX_PROFILE_ZONE_BEGIN("gfx:lensflare");
    gX_RendererGFX_LensFlare_Draw(gfx);
    GX_PROFILE_ZONE_END("gfx:lensflare");
    gX_RHI_Debug_PopGroup();
    return;
}
//[ai: idea=GX-I364] validate the SSR composite draw and restore exact blend state.
static gX_I1 Pass_Run_SsrComposite(gX_RendererGFX *gfx, gX_RenderTexture *target)
{
    if (!gfx || !target) return 0;
    const PipelineEnv *env = Pipeline_Env();
    gX_RHI_Debug_PushGroup("GFX_SSR_Composite");
    GX_PROFILE_ZONE_BEGIN("gfx:ssr_composite");
    gX_I1 targetValid = target->id != 0 && target->texture.id != 0
        && target->texture.width > 0 && target->texture.height > 0;
    gX_I1 mapValid = gX_RendererGFX_SSR_MapCurrent(&gfx->ssr,
        maindata.frameCount);
    gX_I1 materialResponse = gfx->ssr.materialF0Enabled
        && gX_RendererGFX_SSR_MaterialCurrent(&gfx->ssr,
            maindata.frameCount);
    gX_I1 forceFail = 0;
    while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
#ifndef GX_LEAN_RELEASE
    forceFail = env->ssrCompDrawRejectSet
        && maindata.frameCount == env->ssrCompDrawRejectAt;
    if (env->ssrCompBlendSeed && targetValid && mapValid)
    {
        gX_RHI_Enable(gX_RHI_BLEND);
        if (materialResponse)
            gX_RHI_Blend_Func_Separate(gX_RHI_ONE,
                gX_RHI_ONE_MINUS_SRC_ALPHA, gX_RHI_ONE,
                gX_RHI_ONE_MINUS_SRC_ALPHA);
        else
            gX_RHI_Blend_Func_Separate(gX_RHI_SRC_ALPHA,
                gX_RHI_ONE_MINUS_SRC_ALPHA, gX_RHI_SRC_ALPHA,
                gX_RHI_ONE_MINUS_SRC_ALPHA);
        gX_RHI_Blend_Equation_Separate(gX_RHI_FUNC_REVERSE_SUBTRACT,
            gX_RHI_FUNC_SUBTRACT);
    }
#endif
    gX_RHI_BlendState pb;
    gX_RHI_Blend_Save(&pb);
    gX_RHI_Enable(gX_RHI_BLEND);
    if (materialResponse)
        gX_RHI_Blend_Func_Separate(gX_RHI_ONE, gX_RHI_ONE_MINUS_SRC_ALPHA,
            gX_RHI_ONE, gX_RHI_ONE_MINUS_SRC_ALPHA);
    else
        gX_RHI_Blend_Func_Separate(gX_RHI_SRC_ALPHA,
            gX_RHI_ONE_MINUS_SRC_ALPHA, gX_RHI_SRC_ALPHA,
            gX_RHI_ONE_MINUS_SRC_ALPHA);
    gX_RHI_Blend_Equation_Separate(gX_RHI_FUNC_ADD, gX_RHI_FUNC_ADD);
    gX_RHI_BlendState applied = {0};
    if (env->ssrCompTrace)
        gX_RHI_Blend_Save(&applied);
#ifndef GX_LEAN_RELEASE
    if (env->ssrCompSetupErrorSet
        && maindata.frameCount == env->ssrCompSetupErrorAt)
        gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION);
#endif
    gX_U32 setupError = gX_RHI_GetError();
#ifndef GX_LEAN_RELEASE
    if (env->ssrCompPendingErrorSet
        && maindata.frameCount == env->ssrCompPendingErrorAt)
        gX_RHI_ActiveTexture(0xFFFF);
#endif
    gX_U32 pendingBefore = gX_RHI_Validate_PendingErrors();
    gX_I1 drawSubmitted = 0;
    gX_U32 rejects = 0;
    gX_U32 pendingErrors = 0;
    gX_U32 glError = setupError;
    gX_I1 accepted = 0;
    if (!forceFail && targetValid && mapValid
        && setupError == gX_RHI_NO_ERROR)
    {
        gX_U32 rejectsBefore = gX_RHI_Validate_DrawRejects();
        gX_Drawing_BeginTexture(*target);
#ifndef GX_LEAN_RELEASE
            if (env->ssrCompBatchRejectSet
                && maindata.frameCount == env->ssrCompBatchRejectAt)
                gX_Batch_RejectNextFlush();
#endif
            gX_Texture_Draw(gfx->ssr.map.wrapper.rt.texture,
                (gX_Texture_Draw_Params){
                    .dst = {0, 0,
                        (gX_F32)maindata.renderWidth,
                        (gX_F32)maindata.renderHeight},
                    .tint = gX_WHITE, .scale = {1, 1}
                });
            drawSubmitted = gX_Batch_LastFlushAccepted();
            gX_Batch_Flush();
        gX_Drawing_EndTexture();
        rejects = gX_RHI_Validate_DrawRejects() - rejectsBefore;
        pendingErrors = gX_RHI_Validate_PendingErrors() - pendingBefore;
#ifndef GX_LEAN_RELEASE
        if (env->ssrCompErrorSet
            && maindata.frameCount == env->ssrCompErrorAt)
            gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION);
#endif
        glError = gX_RHI_GetError();
        accepted = drawSubmitted && rejects == 0 && pendingErrors == 0
            && glError == gX_RHI_NO_ERROR;
    }
    gX_RHI_Blend_Restore(&pb);
    gX_RHI_BlendState restored = {0};
    if (env->ssrCompTrace)
        gX_RHI_Blend_Save(&restored);
    if (env->ssrCompTrace)
    {
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SSR_COMP: frame=%llu target=%u accepted=%d draw=%d valid=%d "
            "map=%d rejects=%u glerr=%u pending=%u",
            (unsigned long long)maindata.frameCount, target->texture.id,
            (gX_I32)accepted, (gX_I32)drawSubmitted, (gX_I32)targetValid,
            (gX_I32)mapValid, rejects, glError, pendingErrors);
        gX_I1 restoredMatch = restored.enabled == pb.enabled
            && restored.srcRGB == pb.srcRGB
            && restored.dstRGB == pb.dstRGB
            && restored.srcAlpha == pb.srcAlpha
            && restored.dstAlpha == pb.dstAlpha
            && restored.equationRGB == pb.equationRGB
            && restored.equationAlpha == pb.equationAlpha;
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SSR_COMP_BLEND: frame=%llu applied_enabled=%u applied_src=%u "
            "applied_dst=%u applied_srcA=%u applied_dstA=%u "
            "applied_eq=%u applied_eqA=%u restored_enabled=%u "
            "restored_src=%u restored_dst=%u restored_srcA=%u "
            "restored_dstA=%u restored_eq=%u restored_eqA=%u match=%d",
            (unsigned long long)maindata.frameCount,
            (gX_U32)applied.enabled, applied.srcRGB, applied.dstRGB,
            applied.srcAlpha, applied.dstAlpha, applied.equationRGB,
            applied.equationAlpha, (gX_U32)restored.enabled,
            restored.srcRGB, restored.dstRGB, restored.srcAlpha,
            restored.dstAlpha, restored.equationRGB,
            restored.equationAlpha, (gX_I32)restoredMatch);
    }
    GX_PROFILE_ZONE_END("gfx:ssr_composite");
    gX_RHI_Debug_PopGroup();
    return accepted;
}

static gX_I0 Pass_Run_SsrComp(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    if (!gX_RendererGFX_Feature_SceneCopyCurrent(gfx,
            gX_GFX_SCENE_COPY_BLOOM)) return;
    Pass_Run_SsrComposite(gfx, &gfx->bloom.scene.wrapper.rt);
}

//[ai: idea=GX-I364] resolve evidence stamp only after accepted composite.
static gX_I0 Pass_Run_SsrResolve(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gfx->ssr.resolveFrame = 0;
    if (!gX_RendererGFX_Feature_SceneCopyCurrent(gfx,
            gX_GFX_SCENE_COPY_SSR)) return;
    if (!gfx->bloom.ssrScene.wrapper.loadingState.loaded) return;
    if (Pass_Run_SsrComposite(gfx, &gfx->bloom.ssrScene.wrapper.rt))
        gfx->ssr.resolveFrame = maindata.frameCount;
}

//ai: GX-I165 — forward source id + SSR confidence into one numeric map.
static gX_I0 Pass_Run_ReflectionSource(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    if (!gfx->common.sceneColorFresh
        || !gfx->ssr.sourceMapEnabled
        || !gfx->ssr.sourceMap.wrapper.loadingState.loaded
        || !gfx->ssr.sourceMapShader.loaded
        || gfx->ssr.sourceMapShader.shader.id == 0) return;
    gX_I1 hasMaterial = gX_RendererGFX_SSR_MaterialCurrent(
        &gfx->ssr, maindata.frameCount);
    gX_I1 hasSsr = gX_RendererGFX_SSR_MapCurrent(&gfx->ssr,
        maindata.frameCount);
    gX_Shader shader = gfx->ssr.sourceMapShader.shader;
    gX_RenderTexture *target = &gfx->ssr.sourceMap.wrapper.rt;
    gX_GL_State_Push();
    gX_Drawing_BeginTexture(*target);
        gX_RHI_Shader_Use(shader.id);
        if (gfx->ssr.sourceMapMaterialLoc >= 0 && hasMaterial) {
            gX_RHI_Tex_BindOnUnit(gfx->ssr.materialMap.wrapper.rt.texture.id,
                gX_GFX_TEXUNIT_SCENE);
            gX_RHI_UniformInt(gfx->ssr.sourceMapMaterialLoc,
                gX_GFX_TEXUNIT_SCENE);
        }
        if (gfx->ssr.sourceMapSsrLoc >= 0 && hasSsr) {
            gX_RHI_Tex_BindOnUnit(gfx->ssr.map.wrapper.rt.texture.id,
                gX_GFX_TEXUNIT_DEPTH);
            gX_RHI_UniformInt(gfx->ssr.sourceMapSsrLoc,
                gX_GFX_TEXUNIT_DEPTH);
        }
        if (gfx->ssr.sourceMapHasMaterialLoc >= 0)
            gX_RHI_UniformInt(gfx->ssr.sourceMapHasMaterialLoc,
                hasMaterial ? 1 : 0);
        if (gfx->ssr.sourceMapHasSsrLoc >= 0)
            gX_RHI_UniformInt(gfx->ssr.sourceMapHasSsrLoc, hasSsr ? 1 : 0);
        //ai: GX-I201 — publish only the SSR pass's committed terminal route.
        //    The current march writes the bit to the SSR map depth; this pass
        //    never infers ID 8 from confidence or an owner id.
        gX_I1 routeBit = hasSsr
            && gfx->ssr.map.wrapper.rt.depth.id > 0;
        if (routeBit && gfx->ssr.sourceMapRouteLoc >= 0) {
            gX_RHI_Tex_BindOnUnit(
                gfx->ssr.map.wrapper.rt.depth.id,
                gX_GFX_TEXUNIT_SSR_ROUTE);
            gX_RHI_UniformInt(gfx->ssr.sourceMapRouteLoc,
                gX_GFX_TEXUNIT_SSR_ROUTE);
        }
        if (gfx->ssr.sourceMapHasRouteLoc >= 0)
            gX_RHI_UniformInt(gfx->ssr.sourceMapHasRouteLoc,
                routeBit ? 1 : 0);
        if (gfx->ssr.sourceMapResLoc >= 0)
            gX_RHI_Uniform_Vec2(gfx->ssr.sourceMapResLoc,
                (gX_F32)target->texture.width,
                (gX_F32)target->texture.height);
        const PipelineEnv *env = Pipeline_Env();
        gX_I1 failFrame = env->reflectionSourceFailSet
            && maindata.frameCount == env->reflectionSourceFailAt;
        gX_I1 accepted = 0;
        if (!failFrame) {
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            accepted = gX_Drawing_DrawScreenQuad(0, 0,
                (gX_F32)target->texture.width,
                (gX_F32)target->texture.height);
            accepted = accepted && gX_RHI_GetError() == gX_RHI_NO_ERROR;
        }
    gX_Drawing_EndTexture();
    gX_GL_State_Pop();
    if (accepted)
        gfx->ssr.sourceMapFrame = maindata.frameCount;
    else
        gfx->ssr.sourceMapFrame = 0;
    if (Pipeline_Env()->reflectionSourceTrace || !accepted)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "REFLECTION_SOURCE: frame=%llu accepted=%d",
            (unsigned long long)maindata.frameCount, (gX_I32)accepted);
    if (accepted && Pipeline_Env()->reflectionSourceStats)
    {
        gX_U32 width = target->texture.width;
        gX_U32 height = target->texture.height;
        gX_U64 count = (gX_U64)width * (gX_U64)height;
        gX_U8 *pixels = (gX_U8 *)gX_Malloc((gX_U32)(count * 4u));
        if (pixels) {
            gX_U32 ids[16] = {0};
            gX_GL_State_Push();
            gX_I1 readOk = gX_RHI_ReadPixelsChecked(target->id, 1, 0, 0,
                width, height, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, pixels);
            gX_GL_State_Pop();
            if (!readOk) {
                gX_Free(pixels);
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "REFLECTION_SOURCE_MAP: readback rejected frame=%llu",
                    (unsigned long long)maindata.frameCount);
                return;
            }
            for (gX_U64 i = 0; i < count; i++)
                ids[(gX_U32)pixels[i * 4u] & 15u]++;
            gX_Free(pixels);
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "REFLECTION_SOURCE_MAP: frame=%llu none=%u planar=%u "
                "ssr=%u probeA=%u probeB=%u dynamic=%u sky=%u ibl=%u "
                "fallback=%u",
                (unsigned long long)maindata.frameCount,
                ids[0], ids[1], ids[2], ids[3], ids[4], ids[5],
                ids[6], ids[7], ids[8]);
        }
    }
}
static gX_I0 Pass_Run_Fog(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    if (!gfx_common_depth_admitted(&gfx->common)) return;
    //ai: GX-I112 C2a — generate the fog delta from the resolved linear scene
    //    before bloom. Bloom_Draw adds it to hdrComposite before display; it
    //    must not run after the display transform or sample bloom.scene.
    gX_RHI_Debug_PushGroup("GFX_FogVolume");
    GX_PROFILE_ZONE_BEGIN("gfx:fogvolume");
    gX_RendererGFX_FogVolume_Draw(gfx);
    GX_PROFILE_ZONE_END("gfx:fogvolume");
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I0 Pass_Run_PostTarget(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    gfx->common.compositeTarget = outputRT;
    return;
}
static gX_I0 Pass_Run_DepthVis(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    //opencode: depth visualizer — draw to bloom.scene if available, else hdrScene (post-effects)
    gX_Texture depthTex = {0};
    if (gfx->state.depthVisSource == 2) {
        GX_HEAP_FOREACH(gfx->lights, gX_RendererGFX_Light, dl) {
            if (dl->castShadows && dl->shadowDepth.id > 0) depthTex = dl->shadowDepth;
        }
    } else if (gfx->state.depthVisSource == 1) {
        depthTex = gfx->bloom.hdrScene.wrapper.rt.depth;
    } else if (gfx->sun.camera.map) {
        depthTex = gfx->sun.camera.map->depth;
    }
    gX_RenderTexture *vizRt = NULL;
    if (gfx->bloom.scene.wrapper.loadingState.loaded)
        vizRt = &gfx->bloom.scene.wrapper.rt;
    else if (gfx->bloom.hdrScene.wrapper.loadingState.loaded)
        vizRt = &gfx->bloom.hdrScene.wrapper.rt;
    if (depthTex.id > 0 && vizRt) {
        gX_Drawing_BeginTexture(*vizRt);
            gX_Drawing_BeginShader(gfx->depthVisualizer.shader);
                gX_Shader_SetValue_Float(gfx->depthVisualizer.shader,
                    gfx->depthVisualizer.locations.nearPlaneLoc, camera.frustum.near);
                gX_Shader_SetValue_Float(gfx->depthVisualizer.shader,
                    gfx->depthVisualizer.locations.farPlaneLoc, camera.frustum.far);
                gX_Shader_SetValue_TextureSlot(gfx->depthVisualizer.shader,
                    gfx->depthVisualizer.locations.depthMapLoc, depthTex, gX_GFX_TEXUNIT_SHADOW);
                gX_Drawing_DrawScreenQuad(0, 0, (gX_F32)maindata.renderWidth, (gX_F32)maindata.renderHeight);
            gX_Drawing_EndShader();
        gX_Drawing_EndTexture();
    }
    return;
}
//[ai: idea=GX-I364] HDR selector preserves current-source provenance and
//    rejects a retained SSR scene unless this frame's resolve was accepted.
static gX_I1 Pass_HdrDumpSelect(gX_RendererGFX *gfx, const gX_I8 *hook,
    gX_RenderTexture **outRt, const gX_I8 **outSource)
{
    if (!gfx || !outRt || !outSource) return 0;
    *outRt = NULL;
    *outSource = NULL;
    if (hook && strcmp((const char *)hook, "ssr") == 0)
    {
        if (!gX_RendererGFX_SSR_ResolveCurrent(&gfx->ssr,
                maindata.frameCount)
            || !gfx->bloom.ssrScene.wrapper.loadingState.loaded
            || gfx->bloom.ssrScene.wrapper.rt.id == 0
            || gfx->bloom.ssrScene.wrapper.rt.texture.id == 0
            || gfx->bloom.ssrScene.wrapper.rt.texture.width == 0
            || gfx->bloom.ssrScene.wrapper.rt.texture.height == 0)
            return 0;
        *outRt = &gfx->bloom.ssrScene.wrapper.rt;
        *outSource = (const gX_I8 *)"ssr";
        return 1;
    }
    if (hook && strcmp((const char *)hook, "ldr") == 0
        && gfx->sceneColorLDR.wrapper.loadingState.loaded)
    {
        *outRt = &gfx->sceneColorLDR.wrapper.rt;
        *outSource = (const gX_I8 *)"ldr";
        return 1;
    }
    if (!gfx->bloom.hdrScene.wrapper.loadingState.loaded
        || gfx->bloom.hdrScene.wrapper.rt.id == 0
        || gfx->bloom.hdrScene.wrapper.rt.texture.id == 0)
        return 0;
    *outRt = &gfx->bloom.hdrScene.wrapper.rt;
    *outSource = (const gX_I8 *)"hdrScene";
    return 1;
}

static gX_I0 Pass_HdrDumpRejectReason(gX_RendererGFX *gfx,
    const gX_I8 *hook, const gX_I8 *reason)
{
    const gX_I8 *source = (hook && hook[0]) ? hook
        : (const gX_I8 *)"hdrScene";
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "HDRDUMP_REJECT: frame=%d source=%s reason=%s resolve_frame=%llu",
        (gX_I32)maindata.frameCount, (const char *)source,
        (const char *)reason,
        (unsigned long long)gfx->ssr.resolveFrame);
}

static gX_I0 Pass_HdrDumpReject(gX_RendererGFX *gfx, const gX_I8 *hook)
{
    Pass_HdrDumpRejectReason(gfx, hook, (const gX_I8 *)"current");
}

//[ai: GX-I260 — debug-only multi-frame HDR capture for launch consolidation.]
#ifndef GX_LEAN_RELEASE
static gX_I1 gX_RendererGFX_DumpHDRFrames(gX_RendererGFX *gfx)
{
    const gX_I8 *FrameHook = getenv("GX_HDRDUMP_FRAME");
    const gX_I8 *PathHook = getenv("GX_HDRDUMP_PATH");
    if (!FrameHook || !PathHook) return 0;
    if (!strchr((const char *)FrameHook, ',')
        && !strchr((const char *)PathHook, ',')) return 0;
    static gX_U32 DumpedMask = 0;
    const gX_I8 *RtHook = getenv("GX_HDRDUMP_RT");
    const gX_I1 SsrRequest = RtHook
        && strcmp((const char *)RtHook, "ssr") == 0;
    if (!SsrRequest
        && !gfx->bloom.hdrScene.wrapper.loadingState.loaded) return 1;
    const gX_I8 *Frames = FrameHook;
    const gX_I8 *Paths = PathHook;
    gX_I32 Index = 0;
    gX_I32 CurrentFrame = (gX_I32)maindata.frameCount;
    while (*Frames && *Paths && Index < 32)
    {
        gX_I32 Target = atoi((const char *)Frames);
        while (*Frames && *Frames != ',') Frames++;
        const gX_I8 *PathStart = Paths;
        while (*Paths && *Paths != ',') Paths++;
        size_t PathLength = (size_t)(Paths - PathStart);
        gX_U32 Bit = 1u << (gX_U32)Index;
        gX_I1 Due = (DumpedMask & Bit) == 0 && CurrentFrame >= Target;
        if (SsrRequest && Due && CurrentFrame > Target)
        {
            DumpedMask |= Bit;
            Pass_HdrDumpRejectReason(gfx, RtHook, (const gX_I8 *)"stale-frame");
            Due = 0;
        }
        if (Due)
        {
            DumpedMask |= Bit;
            gX_I8 Path[1024];
            if (PathLength == 0 || PathLength >= sizeof(Path))
            {
                gX_TraceLog_GFX(gX_LOG_ERROR, "HDRDUMP path invalid");
            }
            else
            {
                memcpy(Path, PathStart, PathLength);
                Path[PathLength] = 0;
                gX_RenderTexture *Rt = NULL;
                const gX_I8 *Source = NULL;
                if (!Pass_HdrDumpSelect(gfx, RtHook, &Rt, &Source))
                {
                    Pass_HdrDumpReject(gfx, RtHook);
                }
                else
                {
                    gX_U32 Width = (gX_U32)Rt->texture.width;
                    gX_U32 Height = (gX_U32)Rt->texture.height;
                    gX_U64 PixelsCount = (gX_U64)Width * (gX_U64)Height * 4u;
                    gX_F32 *Pixels = (gX_F32 *)malloc(
                        (size_t)(PixelsCount * sizeof(gX_F32)));
                    if (!Pixels)
                    {
                        gX_TraceLog_GFX(gX_LOG_ERROR,
                            "HDRDUMP allocation failed (%ux%u)",
                            Width, Height);
                    }
                    else
                    {
                        if (!gX_RHI_ReadPixelsChecked(Rt->id, 1, 0, 0,
                                Width, Height, gX_RHI_RGBA, gX_RHI_FLOAT,
                                Pixels))
                        {
                            gX_TraceLog_GFX(gX_LOG_ERROR,
                                "HDRDUMP readback rejected (%ux%u)",
                                Width, Height);
                        }
                        else
                        {
                            const gX_U64 PixelBytes =
                                PixelsCount * sizeof(gX_F32);
                            gX_U8 *Blob = (gX_U8 *)malloc(
                                (size_t)(20u + PixelBytes));
                            if (!Blob)
                            {
                                gX_TraceLog_GFX(gX_LOG_ERROR,
                                    "HDRDUMP allocation failed (%ux%u)",
                                    Width, Height);
                            }
                            else
                            {
                                const gX_I8 Magic[8] = {'G', 'X', 'H', 'D',
                                    'R', '1', 0, 0};
                                gX_U32 Channels = 4;
                                memcpy(Blob, Magic, sizeof(Magic));
                                memcpy(Blob + 8u, &Width, sizeof(Width));
                                memcpy(Blob + 12u, &Height, sizeof(Height));
                                memcpy(Blob + 16u, &Channels,
                                    sizeof(Channels));
                                memcpy(Blob + 20u, Pixels,
                                    (size_t)PixelBytes);
                                if (gX_Platform_WriteFileAtomic(Path, Blob,
                                        20u + PixelBytes, 0) == 0)
                                {
                                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                                        "HDRDUMP path=%s size=%ux%u frame=%d",
                                        Path, Width, Height,
                                        (gX_I32)maindata.frameCount);
                                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                                        "HDRDUMP_SOURCE: frame=%d source=%s "
                                        "tex=%u rt=%u",
                                        (gX_I32)maindata.frameCount, Source,
                                        Rt->texture.id, Rt->id);
                                }
                                else
                                    gX_TraceLog_GFX(gX_LOG_ERROR,
                                        "HDRDUMP write failed: %s "
                                        "size=%ux%u frame=%d",
                                        Path, Width, Height,
                                        (gX_I32)maindata.frameCount);
                                free(Blob);
                            }
                        }
                        free(Pixels);
                    }
                }
            }
        }
        if (*Frames == ',') Frames++;
        if (*Paths == ',') Paths++;
        Index++;
    }
    return 1;
}
#endif

//opencode: Paper 1 M2 — opt-in linear HDR readback for raster/oracle parity.
//   The dump is taken from hdrScene before the final blit and tonemap. The
//   binary payload is GXHDR1 + little-endian width/height/channels + RGBA32F,
//   bottom-left row order as returned by the FBO. Default path is untouched.
static gX_I0 gX_RendererGFX_DumpHDR(gX_RendererGFX *gfx)
{
    if (!Pipeline_Env()->hdrDump) return;
#ifndef GX_LEAN_RELEASE
    if (gX_RendererGFX_DumpHDRFrames(gfx)) return;
#endif
    static gX_I1 dumped = false;
    if (dumped) return;
    gX_I32 targetFrame = 1;
    const gX_I8 *frameHook = getenv("GX_HDRDUMP_FRAME");
    gX_I1 explicitFrame = frameHook && frameHook[0];
    if (explicitFrame) targetFrame = atoi((const char *)frameHook);
    const gX_I8 *rtHook = getenv("GX_HDRDUMP_RT");
    gX_I1 ssrRequest = rtHook && strcmp((const char *)rtHook, "ssr") == 0;
    gX_I32 currentFrame = (gX_I32)maindata.frameCount;
    if (ssrRequest && explicitFrame)
    {
        if (currentFrame < targetFrame) return;
        if (currentFrame > targetFrame)
        {
            Pass_HdrDumpRejectReason(gfx, rtHook,
                (const gX_I8 *)"stale-frame");
            dumped = true;
            return;
        }
    }
    else if (!ssrRequest)
    {
        if (!gfx->bloom.hdrScene.wrapper.loadingState.loaded) return;
        if (currentFrame < targetFrame) return;
    }
    gX_RenderTexture *rt = NULL;
    const gX_I8 *rtSource = NULL;
    if (!Pass_HdrDumpSelect(gfx, rtHook, &rt, &rtSource))
    {
        Pass_HdrDumpReject(gfx, rtHook);
        dumped = true;
        return;
    }
    gX_U32 width = (gX_U32)rt->texture.width;
    gX_U32 height = (gX_U32)rt->texture.height;
    gX_U64 pixelsCount = (gX_U64)width * (gX_U64)height * 4u;
    gX_F32 *pixels = (gX_F32 *)malloc((size_t)(pixelsCount * sizeof(gX_F32)));
    if (!pixels) {
        gX_TraceLog_GFX(gX_LOG_ERROR, "HDRDUMP allocation failed (%ux%u)", width, height);
        dumped = true;
        return;
    }
    if (!gX_RHI_ReadPixelsChecked(rt->id, 1, 0, 0, width, height,
            gX_RHI_RGBA, gX_RHI_FLOAT, pixels)) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "HDRDUMP readback rejected (%ux%u)", width, height);
        free(pixels);
        dumped = true;
        return;
    }

    const gX_I8 *path = getenv("GX_HDRDUMP_PATH");
    if (!path || !path[0]) path = "/tmp/gx_hdr.bin";
    gX_U64 pixelBytes = pixelsCount * sizeof(gX_F32);
    gX_U8 *blob = (gX_U8 *)malloc((size_t)(20u + pixelBytes));
    if (!blob)
    {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "HDRDUMP allocation failed (%ux%u)", width, height);
        free(pixels);
        dumped = true;
        return;
    }
    const gX_I8 magic[8] = {'G', 'X', 'H', 'D', 'R', '1', 0, 0};
    gX_U32 channels = 4;
    memcpy(blob, magic, sizeof(magic));
    memcpy(blob + 8u, &width, sizeof(width));
    memcpy(blob + 12u, &height, sizeof(height));
    memcpy(blob + 16u, &channels, sizeof(channels));
    memcpy(blob + 20u, pixels, (size_t)pixelBytes);
    free(pixels);
    dumped = true;
    if (gX_Platform_WriteFileAtomic(path, blob, 20u + pixelBytes, 0) == 0)
    {
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "HDRDUMP path=%s size=%ux%u frame=%d",
            path, width, height, (gX_I32)maindata.frameCount);
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "HDRDUMP_SOURCE: frame=%d source=%s tex=%u rt=%u",
            (gX_I32)maindata.frameCount, rtSource, rt->texture.id, rt->id);
    }
    else
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "HDRDUMP write failed: %s size=%ux%u frame=%d",
            path, width, height, (gX_I32)maindata.frameCount);
    free(blob);
}

//ai: transparent-background mask predicate — Battle or the opt-in GFX mode
//   use a loaded mask shader; correctness is bound to the compositor path.
static gX_I1 Pass_On_SceneMask(gX_RendererGFX *gfx)
{
    gX_I1 admitted = gfx_common_depth_admitted(&gfx->common)
        && gfx->transparentBackground && gfx->alphaMaskShader.loaded;
#ifndef GX_LEAN_RELEASE
    if (Pipeline_Env()->sceneMaskTrace)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SCENE_MASK_READY: frame=%llu admitted=%d color=%d depth=%d",
            (unsigned long long)maindata.frameCount, (gX_I32)admitted,
            (gX_I32)gfx->common.sceneColorFresh,
            (gX_I32)gfx->common.sceneDepthFresh);
#endif
    return admitted;
}

//opencode: writes the gfx layer's alpha from the scene depth (geometry 1,
//   sky/far 0). The separate blend keeps RGB (ZERO/ONE) and replaces alpha
//   (ONE/ZERO), so no scratch read-back is needed; the raymarch compositor
//   then ALPHA-blends the layer over the backdrop (true compositing).
static gX_I0 Pass_Run_SceneMask(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    if (!gfx_common_depth_admitted(&gfx->common)) return;
    if (!outputRT || outputRT->id == 0) return;
    gX_Texture depthTex = gfx->bloom.hdrScene.wrapper.rt.depth;
    if (depthTex.id == 0 || !gfx->alphaMaskShader.loaded) return;
    gX_F32 width = (gX_F32)outputRT->texture.width;
    gX_F32 height = (gX_F32)outputRT->texture.height;
    if (width <= 0.0f || height <= 0.0f) return;
    gX_Shader shader = gfx->alphaMaskShader.shader;
    gX_RHI_Debug_PushGroup("GFX_SceneMask");
    GX_PROFILE_ZONE_BEGIN("gfx:scene_mask");
    gX_Batch_Flush();
    gX_RendererGFX_Fullscreen_Begin(*outputRT, shader);
        gX_Drawing_BeginBlendCustomSeparate(gX_BLEND_ZERO, gX_BLEND_ONE,
            gX_BLEND_ONE, gX_BLEND_ZERO);
        gX_Matrix mvp = gX_RHI_Matrix_GetProjection();
        gX_RHI_UniformMatrix(gX_RHI_GetUniformLocation(shader.id, "mvp"), 1, 1, &mvp.m0);
        gX_Shader_SetValue_TextureSlot(shader,
            gX_RHI_GetUniformLocation(shader.id, "maskDepth"),
            depthTex, gX_GFX_TEXUNIT_DEPTH);
        gX_RendererGFX_Fullscreen_Draw(0.0f, 0.0f, width, height);
        gX_Drawing_BeginBlend(0);
    gX_RendererGFX_Fullscreen_End();
    GX_PROFILE_ZONE_END("gfx:scene_mask");
    gX_RHI_Debug_PopGroup();
}

//ai: GX-I192 — a present failure publishes only a verified clear of the
//    actual output, never the previous canvas image as a current frame.
static gX_I1 Pass_PresentClear(gX_RenderTexture *outTgt)
{
    if (!outTgt) return 0;
    gX_Batch_Flush();
    gX_I32 savedMask[4] = {1, 1, 1, 1};
    gX_I1 scissor = gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST);
    gX_RHI_GetIntegerv(gX_RHI_COLOR_WRITEMASK, savedMask);
    if (scissor) gX_RHI_Disable(gX_RHI_SCISSOR_TEST);
    gX_RHI_Color_Mask(1, 1, 1, 1);
    while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
    gX_RHI_BindDrawFBO(outTgt->id);
    gX_I1 bound = gX_RHI_GetDrawFBOActual() == outTgt->id;
    gX_I1 drawBufferOk = 1;
    gX_I1 complete = 0;
    gX_I1 cleared = 0;
    if (bound && outTgt->id != 0) {
        gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
        drawBufferOk = gX_RHI_GetError() == gX_RHI_NO_ERROR;
    }
    if (bound && drawBufferOk) {
        complete = gX_RHI_FBO_IsComplete();
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        gX_RHI_ClearColor(0.0f, 0.0f, 0.0f, 1.0f);
        gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT);
        cleared = gX_RHI_GetError() == gX_RHI_NO_ERROR;
    }
    gX_RHI_UnbindDrawFBO();
    gX_RHI_Color_Mask(savedMask[0] != 0, savedMask[1] != 0,
        savedMask[2] != 0, savedMask[3] != 0);
    if (scissor) gX_RHI_Enable(gX_RHI_SCISSOR_TEST);
#ifndef GX_LEAN_RELEASE
    //ai: test hook — report a failed clear after exercising the real clear.
    if (Pipeline_Env()->presentClearFail) return 0;
#endif
    return cleared && complete;
}

//ai: GX-I215 P1-5 — Present scopes inherited scissor, verifies actual split
//    bindings/selectors and can exercise a caller-sized odd output target.
static gX_I0 Pass_Run_Present(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    gfx->common.presentOutcome = GX_GFX_PRESENT_NONE;
    gX_RenderTexture *outTgt = outputRT ? outputRT : &renderer.canvas;
    const PipelineEnv *env = Pipeline_Env();
#ifndef GX_LEAN_RELEASE
    static gX_RenderTexture callerWitness = {0};
    static gX_U32 callerWitnessW = 0;
    static gX_U32 callerWitnessH = 0;
    {
        gX_U32 witnessW = env->presentCallerWidth;
        gX_U32 witnessH = env->presentCallerHeight;
        if (env->presentCallerSet && !outputRT)
        {
            if (callerWitness.id == 0 || callerWitnessW != witnessW
                || callerWitnessH != witnessH)
            {
                if (callerWitness.id != 0)
                    gX_RenderTexture_Unload(callerWitness);
                callerWitness = gX_RenderTexture_Load_HDR(witnessW, witnessH);
                callerWitnessW = witnessW;
                callerWitnessH = witnessH;
            }
            if (callerWitness.id != 0) outTgt = &callerWitness;
        }
    }
#endif
    gX_U32 srcId = 0;
    gX_U32 srcTexId = 0;
    gX_U32 srcW = maindata.renderWidth;
    gX_U32 srcH = maindata.renderHeight;
    //ai: Present consumes only the explicit display result recorded by the
    //    tonemap or genuine LDR route. Falling back to hdrScene here would
    //    present an untreated image after a failed display pass.
    gX_RenderTexture *displayTgt = gfx->common.displayTarget;
    gX_I1 displayValid = displayTgt && displayTgt->id != 0
        && displayTgt->texture.id > 0
        && displayTgt->texture.width > 0
        && displayTgt->texture.height > 0;
    if (gX_RendererGFX_DisplayRouter_Present(gfx->common.displayFresh, displayValid)
        == GX_DISPLAY_PRESENT_DISPLAY) {
        srcId = displayTgt->id;
        srcTexId = displayTgt->texture.id;
        srcW = (gX_U32)displayTgt->texture.width;
        srcH = (gX_U32)displayTgt->texture.height;
    }
    gX_RendererGFX_DumpHDR(gfx);
    if (srcId == 0) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "DrawTo: no fresh display target; presenting a cleared surface");
        gX_I1 cleared = Pass_PresentClear(outTgt);
        gfx->common.presentOutcome = cleared
            ? GX_GFX_PRESENT_CLEARED : GX_GFX_PRESENT_FAILED;
        if (!cleared) gfx->common.displayFresh = 0;
#ifndef GX_LEAN_RELEASE
        if (env->presentTrace || !cleared)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "PRESENT_STATE: frame=%llu displayFresh=%d outcome=%d "
                "route=clear",
                (unsigned long long)maindata.frameCount,
                (gX_I32)gfx->common.displayFresh,
                (gX_I32)gfx->common.presentOutcome);
#endif
        if (!cleared)
            gX_TraceLog_GFX(gX_LOG_ERROR,
                "DrawTo: cleared-surface submission failed");
        if (!outputRT && cleared) {
            gX_Renderer_SetCanvasDrawn(1);
            gX_Renderer_SetCompositorDrawn(1);
        }
        if (env->presentTrace || !cleared)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "PRESENT: frame=%llu source=0 target=%u accepted=%d "
                "route=clear",
                (unsigned long long)maindata.frameCount, outTgt->texture.id,
                (gX_I32)cleared);
    }
    //opencode: v0.1.18 — FXAA on the final composite, rendered into
    //   sceneColorLDR (stale since the seed copy; fully overwritten by next
    //   frame's sky draw). Skipped when the source IS sceneColorLDR (would
    //   be a same-texture read/write feedback loop).
    if (!gfx->state.ENABLE_RAW_OUTPUT && gfx->state.ENABLE_FXAA
        && gfx->fxaaShader.loaded
        && gfx->sceneColorLDR.wrapper.loadingState.loaded
        && gfx->sceneColorLDR.wrapper.rt.id != 0
        && gfx->sceneColorLDR.wrapper.rt.texture.id != 0
        && srcW == maindata.renderWidth && srcH == maindata.renderHeight
        && srcId > 0
        && !gX_RendererGFX_DisplayRouter_SameImage(srcTexId,
            gfx->sceneColorLDR.wrapper.rt.texture.id))
    {
        gX_I1 fxaaAccepted = 1;
        gX_Drawing_BeginTexture(gfx->sceneColorLDR.wrapper.rt);
            gX_Drawing_BeginShader(gfx->fxaaShader.shader);
            {
                gX_Matrix mvp = gX_RHI_Matrix_GetProjection();
                gX_I32 mvpLoc = gX_RHI_GetUniformLocation(gfx->fxaaShader.shader.id, "mvp");
                gX_RHI_UniformMatrix(mvpLoc, 1, 1, &mvp.m0);
            }
            gX_Shader_SetValue_TextureSlot(gfx->fxaaShader.shader,
                gX_RHI_GetUniformLocation(gfx->fxaaShader.shader.id, "sceneTex"),
                (gX_Texture){ .id = srcTexId, .width = (gX_I32)srcW, .height = (gX_I32)srcH },
                gX_GFX_TEXUNIT_SCENE);
            gX_RHI_Uniform_Vec2(gX_RHI_GetUniformLocation(gfx->fxaaShader.shader.id, "resolution"),
                (gX_F32)srcW, (gX_F32)srcH);
            {
                gX_I32 ditherMode = env->ditherMode;
                gX_F32 ditherSeed = env->ditherSeed;
                gX_F32 ditherStrength = env->ditherStrength;
                if (env->ditherAnimate)
                    ditherSeed += (gX_F32)maindata.frameCount;
                if (ditherMode < 0) ditherMode = 0;
                if (ditherMode > 3) ditherMode = 3;
                if (ditherStrength < 0.0f) ditherStrength = 0.0f;
                if (ditherStrength > 4.0f) ditherStrength = 4.0f;
                //ai: palette owns quantization when it is actually eligible;
                //    otherwise FXAA is the one final dither owner.
                if (gX_RendererGFX_Feature_PaletteActive(gfx))
                    ditherMode = 0;
                gX_I32 modeLoc = gX_RHI_GetUniformLocation(gfx->fxaaShader.shader.id, "ditherMode");
                gX_I32 seedLoc = gX_RHI_GetUniformLocation(gfx->fxaaShader.shader.id, "ditherSeed");
                gX_I32 strengthLoc = gX_RHI_GetUniformLocation(gfx->fxaaShader.shader.id, "ditherStrength");
                if (modeLoc >= 0) gX_RHI_UniformInt(modeLoc, ditherMode);
                if (seedLoc >= 0) gX_RHI_Uniform_Float(seedLoc, ditherSeed);
                if (strengthLoc >= 0) gX_RHI_Uniform_Float(strengthLoc, ditherStrength);
            }
#ifndef GX_LEAN_RELEASE
            if (env->fxaaDrawReject)
                gX_Drawing_RejectNextScreenQuad();
#endif
            fxaaAccepted = gX_Drawing_DrawScreenQuad(0, 0,
                (gX_F32)maindata.renderWidth,
                (gX_F32)maindata.renderHeight);
            gX_Drawing_EndShader();
        gX_Drawing_EndTexture();
        if (fxaaAccepted) {
            srcId = gfx->sceneColorLDR.wrapper.rt.id;
            srcTexId = gfx->sceneColorLDR.wrapper.rt.texture.id;
            srcW = maindata.renderWidth;
            srcH = maindata.renderHeight;
        } else {
#ifndef GX_LEAN_RELEASE
            static gX_I1 loggedFxaaReject = 0;
            if (!loggedFxaaReject) {
                loggedFxaaReject = 1;
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "DISPLAY: FXAA draw rejected; retaining display source");
            }
#endif
        }
    }
    if (srcId > 0) {
        gX_U32 dstW = outTgt->texture.width > 0
            ? (gX_U32)outTgt->texture.width : maindata.renderWidth;
        gX_U32 dstH = outTgt->texture.height > 0
            ? (gX_U32)outTgt->texture.height : maindata.renderHeight;
        gX_I1 presentAccepted = 0;
        gX_I1 presentCleared = 0;
        const char *presentRoute = "none";
#ifndef GX_LEAN_RELEASE
        gX_I1 inheritScissor = env->presentInheritSet
            && maindata.frameCount == env->presentInheritAt;
        gX_I1 hookScissorWas = gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST);
        gX_I32 hookScissorBox[4] = {0, 0, 0, 0};
        if (inheritScissor) {
            gX_RHI_GetIntegerv(gX_RHI_SCISSOR_BOX, hookScissorBox);
            gX_RHI_Enable(gX_RHI_SCISSOR_TEST);
            gX_RHI_Scissor(0, 0, 17, 13);
        }
#else
        gX_I1 inheritScissor = 0;
        gX_I1 hookScissorWas = 0;
        gX_I32 hookScissorBox[4] = {0, 0, 0, 0};
#endif
        //ai: compare the attached color image, not just FBO names; a
        //    fallback display may already be on the output target.
        if (gX_RendererGFX_DisplayRouter_SameImage(srcTexId, outTgt->texture.id)) {
            presentAccepted = 1;
            presentRoute = "same";
        } else {
#ifndef GX_LEAN_RELEASE
            gX_I1 forceFail = env->presentBlitFail
                || (env->presentBlitFailSet
                    && maindata.frameCount == env->presentBlitFailAt);
            gX_I32 sentinelMode = 0;
            gX_U32 sentinelRead = 0;
            gX_U32 sentinelDraw = 0;
            if (env->presentSentinelSet
                && maindata.frameCount == env->presentSentinelAt)
                sentinelMode = env->presentSentinelMode;
#else
            gX_I1 forceFail = 0;
            gX_I32 sentinelMode = 0;
            gX_U32 sentinelRead = 0;
            gX_U32 sentinelDraw = 0;
#endif
            if (!forceFail) {
                gX_Batch_Flush();
#ifndef GX_LEAN_RELEASE
                if (sentinelMode != 0) {
                    gX_U32 candidates[4];
                    candidates[0] = gfx->bloom.hdrScene.wrapper.rt.id;
                    candidates[1] = gfx->bloom.scene.wrapper.rt.id;
                    candidates[2] = gfx->bloom.hdrComposite.wrapper.rt.id;
                    candidates[3] = gfx->sceneColorLDR.wrapper.rt.id;
                    for (gX_I32 ci = 0; ci < 4; ci++) {
                        gX_U32 id = candidates[ci];
                        if (id == 0 || id == srcId || id == outTgt->id) continue;
                        if (sentinelRead == 0) sentinelRead = id;
                        else if (id != sentinelRead && sentinelDraw == 0)
                            sentinelDraw = id;
                    }
                    if (sentinelRead != 0 && ((sentinelMode == 2
                            && sentinelDraw != 0) || sentinelMode == 1)) {
                        gX_RHI_InvalidateFBO();
                        gX_RHI_BindReadFBO(srcId);
                        gX_RHI_BindDrawFBO(outTgt->id);
                        gX_RHI_Debug_DesyncBindings(srcId, outTgt->id,
                            sentinelRead,
                            sentinelMode == 2 ? sentinelDraw : outTgt->id);
                        if (env->presentTrace)
                            gX_TraceLog_GFX(gX_LOG_NOTICE,
                                "PRESENT_SENTINEL: frame=%llu mode=%d "
                                "cacheRead=%u cacheDraw=%u actualRead=%u "
                                "actualDraw=%u",
                                (unsigned long long)maindata.frameCount,
                                (gX_I32)sentinelMode, srcId, outTgt->id,
                                sentinelRead,
                                sentinelMode == 2 ? sentinelDraw : outTgt->id);
                    } else {
                        sentinelMode = 0;
                        sentinelRead = 0;
                        sentinelDraw = 0;
                    }
                }
#endif
                gX_I1 scissorWas = gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST);
                if (scissorWas) gX_RHI_Disable(gX_RHI_SCISSOR_TEST);
                gX_I1 copyScissorOff = !gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST);
                while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
                gX_RHI_InvalidateFBO();
                gX_RHI_BindReadFBO(srcId);
                gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_RHI_BindDrawFBO(outTgt->id);
                gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_I32 readSelector = 0;
                gX_I32 drawSelector = 0;
                gX_RHI_GetIntegerv(gX_RHI_READ_BUFFER, &readSelector);
                gX_RHI_GetIntegerv(gX_RHI_DRAW_BUFFER0, &drawSelector);
                gX_I1 selectorsOk = gX_RHI_GetError() == gX_RHI_NO_ERROR
                    && readSelector == gX_RHI_COLOR_ATTACHMENT0
                    && (outTgt->id == 0
                        ? (drawSelector == gX_RHI_BACK
                            || drawSelector == gX_RHI_FRONT
                            || drawSelector == gX_RHI_FRONT_AND_BACK)
                        : drawSelector == gX_RHI_COLOR_ATTACHMENT0);
                gX_U32 actualRead = (gX_U32)gX_RHI_GetReadFBOActual();
                gX_U32 actualDraw = (gX_U32)gX_RHI_GetDrawFBOActual();
                gX_I1 bindOk = actualRead == srcId
                    && actualDraw == outTgt->id;
                gX_I1 complete = gX_RHI_FBO_IsComplete();
                if (bindOk && selectorsOk && complete && copyScissorOff) {
                    gX_RHI_Blit(srcId, outTgt->id, 0, 0, srcW, srcH, 0, 0,
                        dstW, dstH, gX_RHI_COLOR_BUFFER_BIT,
                        gX_RHI_NEAREST);
                    presentAccepted = gX_RHI_GetError() == gX_RHI_NO_ERROR;
                }
                if (scissorWas) gX_RHI_Enable(gX_RHI_SCISSOR_TEST);
                gX_RHI_UnbindReadFBO();
                gX_RHI_UnbindDrawFBO();
#ifndef GX_LEAN_RELEASE
                if (env->presentTrace)
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "PRESENT_COPY: frame=%llu src=%u dst=%u read=%u "
                        "draw=%u size=%ux%u selectors=%d "
                        "scissor_inherited=%d scissor_disabled=%d "
                        "accepted=%d sentinel=%d",
                        (unsigned long long)maindata.frameCount, srcId,
                        outTgt->id, actualRead, actualDraw, dstW, dstH,
                        (gX_I32)selectorsOk, (gX_I32)scissorWas,
                        (gX_I32)copyScissorOff, (gX_I32)presentAccepted,
                        (gX_I32)sentinelMode);
#else
                (void)actualRead;
                (void)actualDraw;
                (void)selectorsOk;
                (void)copyScissorOff;
                (void)scissorWas;
                (void)sentinelMode;
                (void)sentinelRead;
                (void)sentinelDraw;
#endif
                presentRoute = presentAccepted ? "blit" : "blit-failed";
            } else {
                presentRoute = "reject";
            }
            if (!presentAccepted) {
                //ai: fail closed — a failed copy is replaced by a verified
                //    clear of the actual output, not the warm old image.
                gX_I1 cleared = Pass_PresentClear(outTgt);
                presentAccepted = cleared;
                presentCleared = cleared;
                presentRoute = cleared ? "clear" : "none";
            }
        }
#ifndef GX_LEAN_RELEASE
        if (inheritScissor) {
            gX_RHI_Scissor(hookScissorBox[0], hookScissorBox[1],
                hookScissorBox[2], hookScissorBox[3]);
            if (hookScissorWas) gX_RHI_Enable(gX_RHI_SCISSOR_TEST);
            else gX_RHI_Disable(gX_RHI_SCISSOR_TEST);
            gX_I32 restoredBox[4] = {0, 0, 0, 0};
            gX_RHI_GetIntegerv(gX_RHI_SCISSOR_BOX, restoredBox);
            gX_I1 restored = gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST)
                == hookScissorWas;
            if (hookScissorWas)
                restored = restored && restoredBox[0] == hookScissorBox[0]
                    && restoredBox[1] == hookScissorBox[1]
                    && restoredBox[2] == hookScissorBox[2]
                    && restoredBox[3] == hookScissorBox[3];
            if (env->presentTrace)
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "PRESENT_SCISSOR: frame=%llu was=%d restored=%d "
                    "box=%d,%d,%d,%d",
                    (unsigned long long)maindata.frameCount,
                    (gX_I32)hookScissorWas, (gX_I32)restored,
                    restoredBox[0], restoredBox[1], restoredBox[2],
                    restoredBox[3]);
        }
#else
        (void)inheritScissor;
        (void)hookScissorWas;
        (void)hookScissorBox;
#endif
        if (presentAccepted)
            gfx->common.presentOutcome = presentCleared
                ? GX_GFX_PRESENT_CLEARED : GX_GFX_PRESENT_BEAUTY;
        else {
            gfx->common.presentOutcome = GX_GFX_PRESENT_FAILED;
            gfx->common.displayFresh = 0;
        }
#ifndef GX_LEAN_RELEASE
        if (env->presentTrace || !presentAccepted)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "PRESENT_STATE: frame=%llu displayFresh=%d outcome=%d "
                "route=%s",
                (unsigned long long)maindata.frameCount,
                (gX_I32)gfx->common.displayFresh,
                (gX_I32)gfx->common.presentOutcome, presentRoute);
#endif
        if (!outputRT && presentAccepted) {
            gX_Renderer_SetCanvasDrawn(1);
            //opencode: the GFX pipeline composites its own content into the
            //   canvas (final blit + effects) — mark the compositor as drawn
            //   so gX_Renderer_Draw skips gX_Compositor_Draw, which would
            //   otherwise OVERWRITE the canvas with its empty layers/rtPool
            //   → the gfx output vanished (black canvas).
            gX_Renderer_SetCompositorDrawn(1);
        }
        if (env->presentTrace || !presentAccepted)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "PRESENT: frame=%llu source=%u target=%u accepted=%d "
                "route=%s",
                (unsigned long long)maindata.frameCount, srcTexId,
                outTgt->texture.id, (gX_I32)presentAccepted, presentRoute);
        //ai: GX-I176 C11 — present only a validated current capture and
        //    blit the capture's own extent. The old handle-only check could
        //    show a stale RT and stretched a scene-sized source rectangle.
        if (srcId != outTgt->id && !gfx->viewportGrid.rendering
            && env->planarView)
        {
            gX_RendererGFX_PlanarCapture planarView = {0};
            gX_I1 planarValid = gfx->reflection.planarFbo > 0
                && gX_RendererGFX_Planar_GetCapture(gfx, 0, &planarView);
            if (planarValid) {
                gX_Batch_Flush();
                gX_RHI_BindReadFBO(gfx->reflection.planarFbo);
                gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_RHI_BindDrawFBO(outTgt->id);
                gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
                gX_RHI_Blit(gfx->reflection.planarFbo, outTgt->id,
                    0, 0, (gX_I32)planarView.width,
                    (gX_I32)planarView.height, 0, 0, dstW, dstH,
                    gX_RHI_COLOR_BUFFER_BIT, gX_RHI_NEAREST);
                gX_RHI_UnbindReadFBO();
                gX_RHI_UnbindDrawFBO();
            }
            if (env->planarViewTrace)
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "PLANAR_VIEW: plane=0 scene=%llu capture=%llu "
                    "generation=%u valid=%d source=%ux%u dest=%ux%u "
                    "fbo=%u color=%u",
                    (unsigned long long)maindata.frameCount,
                    (unsigned long long)planarView.frame,
                    planarView.generation, planarValid ? 1 : 0,
                    planarValid ? planarView.width : 0,
                    planarValid ? planarView.height : 0, dstW, dstH,
                    planarValid ? gfx->reflection.planarFbo : 0,
                    planarValid ? planarView.color.id : 0);
        }
    }
#ifndef GX_LEAN_RELEASE
    if (env->msaaPresentDump)
        Pass_Dump_RtViewTarget("msaa_present", outTgt, 0);
    else if (env->presentDump)
        Pass_Dump_RtViewTarget("present", outTgt, 0);
#endif
    return;
}
static gX_I0 Pass_Run_Particles(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    //opencode: set compositeTarget for post-blit effects chain — each effect reads the cumulative
    //   result of the previous effect from this target and writes its output back to it.
    //   Previously each effect fell back to hdrScene (the original scene), skipping previous
    //   effects in the chain (e.g., DOF overwrote motion blur).
    gfx->common.compositeTarget = outputRT ? outputRT : &renderer.canvas;

    gX_RHI_Debug_PushGroup("GFX_Particles");
    GX_PROFILE_ZONE_BEGIN("gfx:particles");
    //opencode: draw particles into the composite target (canvas), not the
    //   default framebuffer — otherwise they never reach the presented output
    gX_RenderTexture *particleTgt = gfx->common.compositeTarget ? gfx->common.compositeTarget : &renderer.canvas;
    gX_Drawing_BeginTexture(*particleTgt);
        gX_RendererGFX_Particle_Draw(gfx);
    gX_Drawing_EndTexture();
    GX_PROFILE_ZONE_END("gfx:particles");
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I0 Pass_Run_Weather(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    //opencode: CPU snowfall composites like particles — same post-present
    //   target chaining so earlier effects are preserved underneath.
    gfx->common.compositeTarget = outputRT ? outputRT : &renderer.canvas;
    gX_RHI_Debug_PushGroup("GFX_Weather");
    GX_PROFILE_ZONE_BEGIN("gfx:weather");
    gX_RenderTexture *weatherTgt = gfx->common.compositeTarget ? gfx->common.compositeTarget : &renderer.canvas;
    gX_Drawing_BeginTexture(*weatherTgt);
        gX_RendererGFX_Weather_Draw(gfx);
    gX_Drawing_EndTexture();
    GX_PROFILE_ZONE_END("gfx:weather");
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I0 Pass_Run_Splat(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    //opencode: splat fixture composites like weather — same post-present
    //   target chaining so earlier effects are preserved underneath.
    gfx->common.compositeTarget = outputRT ? outputRT : &renderer.canvas;
    gX_RHI_Debug_PushGroup("GFX_Splat");
    GX_PROFILE_ZONE_BEGIN("gfx:splat");
    gX_RenderTexture *splatTgt = gfx->common.compositeTarget ? gfx->common.compositeTarget : &renderer.canvas;
    gX_Drawing_BeginTexture(*splatTgt);
        gX_RendererGFX_Splat_Draw(gfx);
    gX_Drawing_EndTexture();
    GX_PROFILE_ZONE_END("gfx:splat");
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I0 Pass_Run_MotionBlur(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_MotionBlur");
    GX_PROFILE_ZONE_BEGIN("gfx:motionblur");
    gX_RendererGFX_MotionBlur_Draw(gfx);
    GX_PROFILE_ZONE_END("gfx:motionblur");
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I0 Pass_Run_Dof(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_DOF");
    GX_PROFILE_ZONE_BEGIN("gfx:dof");
    gX_RendererGFX_DOF_Draw(gfx);
    GX_PROFILE_ZONE_END("gfx:dof");
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I0 Pass_Run_Taa(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_TAA");
    GX_PROFILE_ZONE_BEGIN("gfx:taa");
    gX_RendererGFX_TAA_Resolve(gfx);
    GX_PROFILE_ZONE_END("gfx:taa");
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I0 Pass_Run_Ssao(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_SSAO");
    GX_PROFILE_ZONE_BEGIN("gfx:ssao");
    gX_RendererGFX_Draw_SSAO(gfx);
    GX_PROFILE_ZONE_END("gfx:ssao");
    gX_RHI_Debug_PopGroup();
    gX_GL_DumpState("after_ssao");
    return;
}
//opencode: contact shadows (spike 1) — metrology only, no forward use yet.
static gX_I0 Pass_Run_Contact(gX_RendererGFX *gfx, gX_RenderTexture *)
{
    gX_RHI_Debug_PushGroup("GFX_Contact");
    GX_PROFILE_ZONE_BEGIN("gfx:contact");
    gX_RendererGFX_Contact_Draw(gfx);
    GX_PROFILE_ZONE_END("gfx:contact");
    gX_RHI_Debug_PopGroup();
    return;
}
static gX_I0 Pass_Run_Overlays(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    gX_RenderTexture *overlayTgt = outputRT ? outputRT : &renderer.canvas;
    if (!gfx->viewportGrid.rendering)
        gX_RendererGFX_Draw_DebugOverlays(gfx, overlayTgt);
    return;
}
static gX_I0 Pass_Run_Hud(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    //opencode: showcase HUD legend (--showcase) — drawn after the debug
    //   overlays into the same overlay target
    gX_RenderTexture *overlayTgt = outputRT ? outputRT : &renderer.canvas;
    if (!gfx->viewportGrid.rendering)
        gX_Showcase_DrawHUD(gfx, overlayTgt);
    return;
}
static gX_I1 Pass_On_Palette(gX_RendererGFX *gfx)
{
    return gfx->common.sceneColorFresh
        && gX_RendererGFX_Feature_PaletteActive(gfx);
}
//ai: GX-I197 — the final RGB filters may consume scratch only after an
//   accepted, non-aliasing copy; a rejected copy leaves the caller untouched.
static gX_I1 Pass_Copy_For_FinalFilter(gX_RenderTexture *target,
    gX_RenderTexture *scratch, gX_U32 targetWidth, gX_U32 targetHeight,
    gX_U32 scratchWidth, gX_U32 scratchHeight, gX_I1 forceFail)
{
    while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
    if (forceFail) return 0;
    gX_RHI_BindReadFBO(target->id);
    gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);
    gX_RHI_BindDrawFBO(scratch->id);
    gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
    gX_RHI_Blit(target->id, scratch->id, 0, 0, targetWidth, targetHeight,
        0, 0, scratchWidth, scratchHeight,
        gX_RHI_COLOR_BUFFER_BIT, gX_RHI_NEAREST);
    gX_I1 accepted = gX_RHI_GetError() == gX_RHI_NO_ERROR;
    gX_RHI_UnbindReadFBO();
    gX_RHI_UnbindDrawFBO();
    return accepted;
}

//opencode: final opt-in palette quantizer. It runs after present, post-blit
//   effects, overlays, and HUD, using sceneColorLDR as a non-feedback scratch.
static gX_I0 Pass_Run_Palette(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    gX_RenderTexture *target = outputRT ? outputRT : &renderer.canvas;
    gX_RenderTexture *scratch = &gfx->sceneColorLDR.wrapper.rt;
    const PipelineEnv *env = Pipeline_Env();
    gX_I32 paletteMode = env->paletteMode;
    gX_I32 ditherMode = env->ditherMode;
    gX_F32 ditherSeed = env->ditherSeed;
    gX_F32 ditherStrength = env->ditherStrength;
    if (target->id == 0 || scratch->id == 0 || target->id == scratch->id) return;
    if (paletteMode < 1) paletteMode = 1;
    if (paletteMode > 2) paletteMode = 2;
    if (env->ditherAnimate)
        ditherSeed += (gX_F32)maindata.frameCount;
    if (ditherMode < 0) ditherMode = 0;
    if (ditherMode > 3) ditherMode = 3;
    if (ditherStrength < 0.0f) ditherStrength = 0.0f;
    if (ditherStrength > 4.0f) ditherStrength = 4.0f;
    gX_Batch_Flush();
    gX_U32 targetWidth = (gX_U32)target->texture.width;
    gX_U32 targetHeight = (gX_U32)target->texture.height;
    gX_U32 scratchWidth = (gX_U32)scratch->texture.width;
    gX_U32 scratchHeight = (gX_U32)scratch->texture.height;
    if (targetWidth == 0 || targetHeight == 0 || scratchWidth == 0 || scratchHeight == 0) return;
    gX_I1 forceFail = 0;
#ifndef GX_LEAN_RELEASE
    forceFail = env->paletteBlitFail;
#endif
    gX_I1 copyAccepted = Pass_Copy_For_FinalFilter(target, scratch,
        targetWidth, targetHeight, scratchWidth, scratchHeight, forceFail);
    if (!copyAccepted)
    {
#ifndef GX_LEAN_RELEASE
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "FINAL_FILTER_COPY: filter=palette frame=%llu "
            "rejected=1 injected=%d",
            (unsigned long long)maindata.frameCount, (gX_I32)forceFail);
#endif
        return;
    }
    gX_Drawing_BeginTexture(*target);
        gX_Drawing_BeginShader(gfx->paletteShader.shader);
        {
            gX_Matrix mvp = gX_RHI_Matrix_GetProjection();
            gX_RHI_UniformMatrix(gX_RHI_GetUniformLocation(gfx->paletteShader.shader.id, "mvp"),
                1, 1, &mvp.m0);
        }
        gX_Shader_SetValue_TextureSlot(gfx->paletteShader.shader,
            gX_RHI_GetUniformLocation(gfx->paletteShader.shader.id, "sceneTex"),
            scratch->texture, gX_GFX_TEXUNIT_SCENE);
        gX_RHI_UniformInt(gX_RHI_GetUniformLocation(gfx->paletteShader.shader.id, "paletteMode"), paletteMode);
        gX_RHI_UniformInt(gX_RHI_GetUniformLocation(gfx->paletteShader.shader.id, "ditherMode"), ditherMode);
        gX_RHI_Uniform_Float(gX_RHI_GetUniformLocation(gfx->paletteShader.shader.id, "ditherSeed"), ditherSeed);
        gX_RHI_Uniform_Float(gX_RHI_GetUniformLocation(gfx->paletteShader.shader.id, "ditherStrength"), ditherStrength);
        gX_Drawing_DrawScreenQuad(0, 0, (gX_F32)targetWidth, (gX_F32)targetHeight);
        gX_Drawing_EndShader();
    gX_Drawing_EndTexture();
    return;
}
static gX_I1 Pass_On_Interlace(gX_RendererGFX *gfx)
{
    return gfx->common.sceneColorFresh
        && !gfx->state.ENABLE_RAW_OUTPUT
        && Pipeline_Env()->interlaceEnabled
        && gfx->interlaceShader.loaded && gfx->sceneColorLDR.wrapper.loadingState.loaded;
}
//opencode: final opt-in interlacing. It consumes the presented LDR target and
//   uses sceneColorLDR as a non-feedback scratch, like the palette pass.
static gX_I0 Pass_Run_Interlace(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    gX_RenderTexture *target = outputRT ? outputRT : &renderer.canvas;
    gX_RenderTexture *scratch = &gfx->sceneColorLDR.wrapper.rt;
    const PipelineEnv *env = Pipeline_Env();
    gX_I32 interlaceMode = env->interlaceMode;
    gX_F32 interlaceStrength = env->interlaceStrength;
    gX_F32 interlacePhase = env->interlacePhase;
    if (target->id == 0 || scratch->id == 0 || target->id == scratch->id) return;
    if (env->interlaceAnimate)
        interlacePhase += (gX_F32)maindata.frameCount;
    if (interlaceMode < 1) interlaceMode = 1;
    if (interlaceMode > 3) interlaceMode = 3;
    if (interlaceStrength < 0.0f) interlaceStrength = 0.0f;
    if (interlaceStrength > 1.0f) interlaceStrength = 1.0f;
    gX_U32 targetWidth = (gX_U32)target->texture.width;
    gX_U32 targetHeight = (gX_U32)target->texture.height;
    gX_U32 scratchWidth = (gX_U32)scratch->texture.width;
    gX_U32 scratchHeight = (gX_U32)scratch->texture.height;
    if (targetWidth == 0 || targetHeight == 0 || scratchWidth == 0 || scratchHeight == 0) return;
    gX_Batch_Flush();
    gX_I1 forceFail = 0;
#ifndef GX_LEAN_RELEASE
    forceFail = env->interlaceBlitFail;
#endif
    gX_I1 copyAccepted = Pass_Copy_For_FinalFilter(target, scratch,
        targetWidth, targetHeight, scratchWidth, scratchHeight, forceFail);
    if (!copyAccepted)
    {
#ifndef GX_LEAN_RELEASE
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "FINAL_FILTER_COPY: filter=interlace frame=%llu "
            "rejected=1 injected=%d",
            (unsigned long long)maindata.frameCount, (gX_I32)forceFail);
#endif
        return;
    }
    gX_Drawing_BeginTexture(*target);
        gX_Drawing_BeginShader(gfx->interlaceShader.shader);
        {
            gX_Matrix mvp = gX_RHI_Matrix_GetProjection();
            gX_RHI_UniformMatrix(gX_RHI_GetUniformLocation(gfx->interlaceShader.shader.id, "mvp"),
                1, 1, &mvp.m0);
        }
        gX_Shader_SetValue_TextureSlot(gfx->interlaceShader.shader,
            gX_RHI_GetUniformLocation(gfx->interlaceShader.shader.id, "sceneTex"),
            scratch->texture, gX_GFX_TEXUNIT_SCENE);
        gX_RHI_UniformInt(gX_RHI_GetUniformLocation(gfx->interlaceShader.shader.id, "interlaceMode"),
            interlaceMode);
        gX_RHI_Uniform_Float(gX_RHI_GetUniformLocation(gfx->interlaceShader.shader.id, "interlaceStrength"),
            interlaceStrength);
        gX_RHI_Uniform_Float(gX_RHI_GetUniformLocation(gfx->interlaceShader.shader.id, "interlacePhase"),
            interlacePhase);
        gX_Drawing_DrawScreenQuad(0, 0, (gX_F32)targetWidth, (gX_F32)targetHeight);
        gX_Drawing_EndShader();
    gX_Drawing_EndTexture();
    return;
}
#ifndef GX_LEAN_RELEASE
//opencode: Optional native float readback for the RT inspector. Values are
//   dumped only in the requested frame interval; normal renderer runs do no
//   allocation or readback when GX_RT_DUMP_DIR is absent.
static gX_I0 Pass_Dump_RtViewTarget(const gX_I8 *name,
    gX_RenderTexture *target, gX_I1 depthTarget)
{
    static gX_U64 lastDumpFrame = (gX_U64)-1;
    static gX_I8 dumpedNames[16][32];
    static gX_I32 dumpedNameCount = 0;
    if (!Pipeline_Env()->rtDumpDirSet) return;
    const gX_I8 *dumpDir = getenv("GX_RT_DUMP_DIR");
    const gX_I8 *frameHook = getenv("GX_RT_DUMP_FRAME");
    const gX_I8 *countHook = getenv("GX_RT_DUMP_COUNT");
    const gX_I8 *everyHook = getenv("GX_RT_DUMP_EVERY");
    gX_U64 firstFrame;
    gX_U64 frameCount;
    gX_U64 dumpEvery;
    gX_U32 width;
    gX_U32 height;
    gX_U32 channels;
    size_t valueCount;
    gX_F32 *pixels;
    gX_I8 path[512];
    FILE *file;
    const gX_I8 magic[8] = {'G', 'X', 'R', 'T', 'F', '3', '2', 0};
    gX_I1 writeOk;
    if (!dumpDir || !dumpDir[0] || !target) return;
    firstFrame = frameHook && frameHook[0]
        ? (gX_U64)strtoull((const char *)frameHook, NULL, 10)
        : maindata.frameCount;
    frameCount = countHook && countHook[0]
        ? (gX_U64)strtoull((const char *)countHook, NULL, 10) : 1;
    if (frameCount == 0) frameCount = 1;
    dumpEvery = everyHook && everyHook[0]
        ? (gX_U64)strtoull((const char *)everyHook, NULL, 10) : 1;
    if (dumpEvery == 0) dumpEvery = 1;
    if (maindata.frameCount != lastDumpFrame) {
        lastDumpFrame = maindata.frameCount;
        dumpedNameCount = 0;
    }
    if (maindata.frameCount < firstFrame
        || (maindata.frameCount - firstFrame) / dumpEvery >= frameCount
        || ((maindata.frameCount - firstFrame) % dumpEvery) != 0) return;
    for (gX_I32 i = 0; i < dumpedNameCount; i++) {
        if (strncmp((const char *)dumpedNames[i], (const char *)name,
                sizeof(dumpedNames[i])) == 0) return;
    }
    width = target->texture.width;
    height = target->texture.height;
    channels = depthTarget ? 1u : 4u;
    if (width == 0 || height == 0) return;
    valueCount = (size_t)width * (size_t)height * (size_t)channels;
    pixels = (gX_F32 *)malloc(valueCount * sizeof(gX_F32));
    if (!pixels) return;
    snprintf((char *)path, sizeof(path), "%s/%s_%06llu.gxrt",
        (const char *)dumpDir, (const char *)name,
        (unsigned long long)maindata.frameCount);
    file = fopen((const char *)path, "wb");
    if (!file) {
        free(pixels);
        gX_TraceLog_GFX(gX_LOG_WARNING, "RT_DUMP: cannot open %s", path);
        return;
    }
    gX_I1 readOk = gX_RHI_ReadPixelsChecked(target->id,
        depthTarget ? 0 : 1, 0, 0, (gX_I32)width, (gX_I32)height,
        depthTarget ? GL_DEPTH_COMPONENT : GL_RGBA, GL_FLOAT, pixels);
    if (!readOk) {
        free(pixels);
        fclose(file);
        remove((const char *)path);
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "RT_DUMP: readback rejected %s frame=%llu", name,
            (unsigned long long)maindata.frameCount);
        return;
    }
    writeOk = fwrite(magic, sizeof(magic), 1, file) == 1
        && fwrite(&width, sizeof(width), 1, file) == 1
        && fwrite(&height, sizeof(height), 1, file) == 1
        && fwrite(&channels, sizeof(channels), 1, file) == 1
        && fwrite(pixels, sizeof(gX_F32), valueCount, file) == valueCount;
    fclose(file);
    free(pixels);
    if (!writeOk) {
        remove((const char *)path);
        gX_TraceLog_GFX(gX_LOG_WARNING, "RT_DUMP: incomplete write %s", path);
        return;
    }
    if (dumpedNameCount < 16) {
        snprintf((char *)dumpedNames[dumpedNameCount],
            sizeof(dumpedNames[dumpedNameCount]), "%s", (const char *)name);
        dumpedNameCount++;
    }
    gX_TraceLog_GFX(gX_LOG_INFO, "RT_DUMP: %s frame=%llu %ux%u channels=%u",
        name, (unsigned long long)maindata.frameCount, width, height, channels);
}
#endif

static gX_I0 Pass_Run_RtView(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    //opencode: RT inspector — GX_RT_VIEW=name[:gain[:bias]] draws a debug RT
    //   fullscreen. Named views include SSR, AO/SSGI stages, temporal targets,
    //   and fog/LUTs. GX_RT_DUMP_DIR adds opt-in native float readbacks.
    const PipelineEnv *env = Pipeline_Env();
    if (!env->rtViewActive) return;
    if (!gfx->rtview.shader.loaded || !gfx->rtview.locsCached) return;
    if (!env->rtViewValid) return;
    gX_I8 name[32] = {0};
    memcpy(name, env->rtViewName, sizeof(name));
    gX_F32 gain = env->rtViewGain;
    gX_F32 bias = env->rtViewBias;
    gX_Texture srcTex = {0};
    gX_RenderTexture *srcTarget = NULL;
    gX_I1 haveTex = 0;
    gX_I1 depthTarget = 0;
    gX_I32 channelMode = 0;
    if ((!strcmp((const char *)name, "ssr")
            || !strcmp((const char *)name, "ssrNoTAA"))
        && gX_RendererGFX_SSR_MapCurrent(&gfx->ssr,
            maindata.frameCount)) {
        srcTex = gfx->ssr.map.wrapper.rt.texture;
        srcTarget = &gfx->ssr.map.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "reflection_source")
        && gfx->ssr.sourceMapEnabled
        && gfx->ssr.sourceMapFrame == maindata.frameCount
        && gfx->ssr.sourceMap.wrapper.loadingState.loaded) {
        //ai: GX-I190 slice 2a — frame-addressed raw source map (R=class,
        //    G=SSR confidence proxy, B=forward route tag, A=coverage).
        srcTex = gfx->ssr.sourceMap.wrapper.rt.texture;
        srcTarget = &gfx->ssr.sourceMap.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "glass_record")
        && gfx->debugVis.glassRecordFrame == maindata.frameCount
        && gfx->debugVis.glassRecord.wrapper.loadingState.loaded) {
        //ai: GX-I192 — frame-addressed isolated glass interface record.
        srcTex = gfx->debugVis.glassRecord.wrapper.rt.texture;
        srcTarget = &gfx->debugVis.glassRecord.wrapper.rt; haveTex = 1;
    } else if (!strncmp((const char *)name, "planar", 6)
        && (name[6] == '\0' || (name[6] >= '0' && name[6] <= '9'))) {
        //ai: GX-I201 — planar capture inspector. Plane 0 is the legacy shared
        //    target; planes 1+ own their color/depth target. A stale or
        //    unfilled plane is unavailable, not retained content.
        gX_I32 plane = name[6] == '\0' ? 0 : atoi((const char *)name + 6);
        gX_RendererGFX_RenderTexture *target = plane == 0
            ? &gfx->reflection.planar
            : (plane > 0 && plane < GFX_PLANAR_MAX)
                ? &gfx->reflection.planarExtra[plane - 1] : NULL;
        gX_RendererGFX_PlanarCapture capture;
        if (target && gX_RendererGFX_Planar_GetCapture(gfx, plane, &capture)) {
            srcTex = capture.color;
            srcTarget = &target->wrapper.rt; haveTex = 1;
        }
    } else if (!strcmp((const char *)name, "normal")
        && gX_RendererGFX_SSR_NormalCurrent(&gfx->ssr,
            maindata.frameCount)) {
        //opencode: SSR normal-buffer inspector (default-on evaluation
        //   follow-up) — same LAST-pass present pattern as the other names.
        srcTex = gfx->ssr.normalMap.wrapper.rt.texture;
        srcTarget = &gfx->ssr.normalMap.wrapper.rt; haveTex = 1;
    } else if ((!strcmp((const char *)name, "velocity")
            || !strcmp((const char *)name, "velocityStatic"))
        && gX_RendererGFX_Velocity_Current(&gfx->velocity,
            maindata.frameCount)) {
        srcTex = gfx->velocity.map.wrapper.rt.texture;
        srcTarget = &gfx->velocity.map.wrapper.rt; haveTex = 1; channelMode = 2;
    } else if (!strcmp((const char *)name, "ssao")
        && gfx->ssao.map.wrapper.loadingState.loaded) {
        srcTex = gfx->ssao.map.wrapper.rt.texture;
        srcTarget = &gfx->ssao.map.wrapper.rt; haveTex = 1; channelMode = 1;
    } else if (!strcmp((const char *)name, "ssaoBlur")
        && gfx->ssao.blurMap.wrapper.loadingState.loaded) {
        srcTex = gfx->ssao.blurMap.wrapper.rt.texture;
        srcTarget = &gfx->ssao.blurMap.wrapper.rt; haveTex = 1; channelMode = 1;
    } else if (!strcmp((const char *)name, "gtao")
        && gfx->ssao.gtaoFinalTex.id != 0) {
        srcTex = gfx->ssao.gtaoFinalTex; haveTex = 1; channelMode = 1;
        if (srcTex.id == gfx->ssao.gtaoAccumA.wrapper.rt.texture.id)
            srcTarget = &gfx->ssao.gtaoAccumA.wrapper.rt;
        else if (srcTex.id == gfx->ssao.gtaoAccumB.wrapper.rt.texture.id)
            srcTarget = &gfx->ssao.gtaoAccumB.wrapper.rt;
        else srcTarget = &gfx->ssao.blurMap.wrapper.rt;
    } else if (!strcmp((const char *)name, "gtaoHist")) {
        gX_RendererGFX_RenderTexture *target =
            gX_RendererGFX_TemporalHistory_CurrentTarget(&gfx->ssao.gtaoTemporal,
                &gfx->ssao.gtaoAccumA, &gfx->ssao.gtaoAccumB);
        if (target && target->wrapper.loadingState.loaded) {
            srcTex = target->wrapper.rt.texture;
            srcTarget = &target->wrapper.rt; haveTex = 1; channelMode = 1;
        }
    } else if (!strcmp((const char *)name, "gtaoA")
        && gfx->ssao.gtaoAccumA.wrapper.loadingState.loaded) {
        srcTex = gfx->ssao.gtaoAccumA.wrapper.rt.texture;
        srcTarget = &gfx->ssao.gtaoAccumA.wrapper.rt;
        haveTex = 1; channelMode = 1;
    } else if (!strcmp((const char *)name, "gtaoB")
        && gfx->ssao.gtaoAccumB.wrapper.loadingState.loaded) {
        srcTex = gfx->ssao.gtaoAccumB.wrapper.rt.texture;
        srcTarget = &gfx->ssao.gtaoAccumB.wrapper.rt;
        haveTex = 1; channelMode = 1;
    } else if (!strcmp((const char *)name, "ssgiRaw")
        && gfx->ssao.ssgiMap.wrapper.loadingState.loaded) {
        srcTex = gfx->ssao.ssgiMap.wrapper.rt.texture;
        srcTarget = &gfx->ssao.ssgiMap.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "ssgiBlur")
        && gfx->ssao.ssgiBlurMap.wrapper.loadingState.loaded) {
        srcTex = gfx->ssao.ssgiBlurMap.wrapper.rt.texture;
        srcTarget = &gfx->ssao.ssgiBlurMap.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "ssgi")
        && gfx->ssao.ssgiFinalTex.id != 0
        && gfx->ssao.ssgiFinalFrame == maindata.frameCount) {
        srcTex = gfx->ssao.ssgiFinalTex; haveTex = 1;
        if (srcTex.id == gfx->ssao.ssgiAccumA.wrapper.rt.texture.id)
            srcTarget = &gfx->ssao.ssgiAccumA.wrapper.rt;
        else if (srcTex.id == gfx->ssao.ssgiAccumB.wrapper.rt.texture.id)
            srcTarget = &gfx->ssao.ssgiAccumB.wrapper.rt;
        else srcTarget = &gfx->ssao.ssgiBlurMap.wrapper.rt;
    } else if (!strcmp((const char *)name, "ssgiHist")) {
        gX_RendererGFX_RenderTexture *target =
            gX_RendererGFX_TemporalHistory_CurrentTarget(&gfx->ssao.ssgiTemporal,
                &gfx->ssao.ssgiAccumA, &gfx->ssao.ssgiAccumB);
        if (target && target->wrapper.loadingState.loaded) {
            srcTex = target->wrapper.rt.texture;
            srcTarget = &target->wrapper.rt; haveTex = 1;
        }
    } else if (!strcmp((const char *)name, "ssgiA")
        && gfx->ssao.ssgiAccumA.wrapper.loadingState.loaded) {
        srcTex = gfx->ssao.ssgiAccumA.wrapper.rt.texture;
        srcTarget = &gfx->ssao.ssgiAccumA.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "ssgiB")
        && gfx->ssao.ssgiAccumB.wrapper.loadingState.loaded) {
        srcTex = gfx->ssao.ssgiAccumB.wrapper.rt.texture;
        srcTarget = &gfx->ssao.ssgiAccumB.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "fog")
            || !strcmp((const char *)name, "fogNoTAA")) {
        //ai: GX-I143 — only a current main-view write is a valid fog inspector
        //    source; planar-only or retained content is reported as stale.
        gX_I1 fresh = gfx->fogVolume.genMap.wrapper.loadingState.loaded
            && gfx->fogVolume.genFrame == maindata.frameCount
            && gfx->fogVolume.genWriter == 1
            && gfx->fogVolume.genTexId
                == gfx->fogVolume.genMap.wrapper.rt.texture.id;
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "RT_VIEW fog fresh=%d frame=%llu writer=%d",
            (gX_I32)fresh, (unsigned long long)gfx->fogVolume.genFrame,
            gfx->fogVolume.genWriter);
        if (fresh) {
            srcTex = gfx->fogVolume.genMap.wrapper.rt.texture;
            srcTarget = &gfx->fogVolume.genMap.wrapper.rt; haveTex = 1;
        }
    } else if (!strcmp((const char *)name, "skyLut")
        && gfx->ssr.skyLut.wrapper.loadingState.loaded) {
        srcTex = gfx->ssr.skyLut.wrapper.rt.texture;
        srcTarget = &gfx->ssr.skyLut.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "fogLut")) {
        gX_I1 fresh = gX_RendererGFX_FogVolume_LutCurrent(gfx);
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "RT_VIEW fogLut fresh=%d frame=%llu tex=%u",
            (gX_I32)fresh, (unsigned long long)gfx->ssr.fogLutFrame,
            (gX_U32)gfx->ssr.fogLutTexId);
        if (fresh) {
            srcTex = gfx->ssr.fogLut.wrapper.rt.texture;
            srcTarget = &gfx->ssr.fogLut.wrapper.rt; haveTex = 1;
        }
    } else if (!strcmp((const char *)name, "history")) {
        gX_RendererGFX_RenderTexture *taaHistory =
            gX_RendererGFX_TemporalHistory_CurrentTarget(&gfx->taa.temporal,
                &gfx->taa.historyMap, &gfx->taa.resolveMap);
        if (taaHistory && taaHistory->wrapper.loadingState.loaded) {
            srcTex = taaHistory->wrapper.rt.texture;
            srcTarget = &taaHistory->wrapper.rt; haveTex = 1;
        }
    } else if (!strcmp((const char *)name, "taaA")
        && gfx->taa.historyMap.wrapper.loadingState.loaded) {
        srcTex = gfx->taa.historyMap.wrapper.rt.texture;
        srcTarget = &gfx->taa.historyMap.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "taaB")
        && gfx->taa.resolveMap.wrapper.loadingState.loaded) {
        srcTex = gfx->taa.resolveMap.wrapper.rt.texture;
        srcTarget = &gfx->taa.resolveMap.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "mirrorB")
        && gfx->mirror.freshB.wrapper.loadingState.loaded) {
        //opencode: two-mirror inspector — plane-1 bounce RT.
        srcTex = gfx->mirror.freshB.wrapper.rt.texture;
        srcTarget = &gfx->mirror.freshB.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "mirrorHist")
        && gfx->mirror.histB.wrapper.loadingState.loaded) {
        //opencode: two-mirror inspector — plane-1 history RT.
        srcTex = gfx->mirror.histB.wrapper.rt.texture;
        srcTarget = &gfx->mirror.histB.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "mirrorHistA")
        && gfx->mirror.histA.wrapper.loadingState.loaded) {
        //opencode: two-mirror inspector — plane-0 history RT.
        srcTex = gfx->mirror.histA.wrapper.rt.texture;
        srcTarget = &gfx->mirror.histA.wrapper.rt; haveTex = 1;
    } else if (!strcmp((const char *)name, "depth")
        && gfx->bloom.hdrScene.wrapper.loadingState.loaded) {
        srcTex = gfx->bloom.hdrScene.wrapper.rt.depth;
        srcTarget = &gfx->bloom.hdrScene.wrapper.rt;
        haveTex = 1; depthTarget = 1;
    } else if (!strcmp((const char *)name, "resolve")) {
        gX_RendererGFX_RenderTexture *taaResolve =
            gX_RendererGFX_TemporalHistory_CurrentTarget(&gfx->taa.temporal,
                &gfx->taa.historyMap, &gfx->taa.resolveMap);
        if (taaResolve && taaResolve->wrapper.loadingState.loaded) {
            srcTex = taaResolve->wrapper.rt.texture;
            srcTarget = &taaResolve->wrapper.rt; haveTex = 1;
        }
    } else if (!strcmp((const char *)name, "cube")
        && gfx->reflection.cubeUpdatedThisFrame
        && gfx->reflection.cubeReady
        && gfx->reflection.dynamicCubemap.id != 0) {
        srcTex = gfx->reflection.dynamicCubemap; haveTex = 1;
    } else if (!strcmp((const char *)name, "skyCube")
        && gfx->ibl.skyCube.id != 0) {
        srcTex = gfx->ibl.skyCube; haveTex = 1;
    } else if (!strcmp((const char *)name, "iblIrr")
        && gfx->ibl.irradianceMap.id != 0) {
        srcTex = gfx->ibl.irradianceMap; haveTex = 1;
    } else if (!strcmp((const char *)name, "iblPre")
        && gfx->ibl.prefilterMap.id != 0) {
        srcTex = gfx->ibl.prefilterMap; haveTex = 1;
    } else if (!strncmp((const char *)name, "probe", 5)) {
        //opencode: probe grid inspector — GX_RT_VIEW=probe0..probe3.
        unsigned long pi = strtoul((const char *)name + 5, NULL, 10);
        if (pi < (unsigned long)GFX_PROBE_MAX
            && pi < (unsigned long)gfx->reflection.probeCount
            && gfx->reflection.probes[pi].baked
            && gfx->reflection.probes[pi].cube.id != 0) {
            srcTex = gfx->reflection.probes[pi].cube; haveTex = 1;
        }
    }
    if (!haveTex || srcTex.id == 0) return;
#ifndef GX_LEAN_RELEASE
    Pass_Dump_RtViewTarget(name, srcTarget, depthTarget);
#endif
    gX_RenderTexture *outTgt = outputRT ? outputRT : &renderer.canvas;
    GX_PROFILE_ZONE_BEGIN("gfx:rtview");
    gX_Drawing_BeginTexture(*outTgt);
        gX_Shader vs = gfx->rtview.shader.shader;
        gX_Drawing_BeginShader(vs);
        gX_I1 isCube = (strncmp((const char *)name, "probe", 5) == 0
            || !strcmp((const char *)name, "cube")
            || !strcmp((const char *)name, "skyCube")
            || !strcmp((const char *)name, "iblIrr")
            || !strcmp((const char *)name, "iblPre")) ? 1 : 0;
        //ai: GX-I108 — never bind one cube texture to both sampler types on
        //    the same unit. Cube mode parks a complete default 2D texture on
        //    the color unit and binds the cube on its own unit.
        gX_U32 colorTex = srcTex.id;
        if (isCube) {
            colorTex = gX_RHI_Tex_GetDefault();
            if (colorTex != 0) {
                gX_Texture neutral = {0};
                neutral.id = colorTex;
                gX_Shader_SetValue_TextureSlot(vs, gfx->rtview.colorMapLoc,
                    neutral, gX_GFX_TEXUNIT_COLOR);
            } else if (gfx->rtview.colorMapLoc >= 0) {
                gX_Shader_SetValue_Int(vs, gfx->rtview.colorMapLoc,
                    gX_GFX_TEXUNIT_COLOR);
            }
            gX_Shader_SetValue_CubemapSlot(vs, gfx->rtview.cubeMapLoc,
                srcTex, gX_GFX_TEXUNIT_RTVIEW_CUBE);
        } else {
            gX_Shader_SetValue_TextureSlot(vs, gfx->rtview.colorMapLoc,
                srcTex, gX_GFX_TEXUNIT_COLOR);
        }
        if (env->rtViewTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "RT_VIEW_BIND: name=%s cube=%d colorUnit=%d cubeUnit=%d "
                "colorTex=%u cubeTex=%u",
                (const char *)name, (gX_I32)isCube,
                gX_GFX_TEXUNIT_COLOR, gX_GFX_TEXUNIT_RTVIEW_CUBE,
                colorTex, isCube ? srcTex.id : 0);
        gX_Shader_SetValue_Int(vs, gfx->rtview.cubeModeLoc, isCube ? 1 : 0);
        gX_Shader_SetValue_Int(vs, gfx->rtview.channelModeLoc, channelMode);
        gX_Shader_SetValue_Float(vs, gfx->rtview.gainLoc, gain);
        gX_Shader_SetValue_Float(vs, gfx->rtview.biasLoc, bias);
        gX_Drawing_DrawScreenQuad(0, 0, (gX_F32)maindata.renderWidth,
            (gX_F32)maindata.renderHeight);
        gX_Drawing_EndShader();
    gX_Drawing_EndTexture();
    GX_PROFILE_ZONE_END("gfx:rtview");
    return;
}

//opencode: Step 2 — the frame graph. Order = execution order = the old
//   DrawTo inline sequence. See the header comment above the pass types.
static const gX_GFX_Pass s_gfxPasses[PASS_COUNT] = {
    {"shadow",      NULL,               Pass_Run_Shadow,      "models",               "sun.map,csm,pointarray"},
    {"reflections", NULL,               Pass_Run_Reflections, "models,sky",           "planar,cubemap"},
    {"scene_setup", NULL,               Pass_Run_SceneSetup,  "-",                    "LDR,sky,seed,second.rt"},
    //ai: GX-I168 phase 1 — owner mask before opaque; beauty reads it.
    {"planar_owner", Pass_On_PlanarOwner, Pass_Run_PlanarOwner, "models",             "planarOwner"},
    {"clusters",    NULL,               Pass_Run_Clusters,    "lights",               "tile grid"},
    {"opaque",      NULL,               Pass_Run_Opaque,      "models",               "second.rt"},
    {"terrain",     NULL,               Pass_Run_Terrain,     "-",                    "second.rt depth"},
    {"velocity",    NULL,               Pass_Run_Velocity,    "VP matrices",          "velocity.map"},
    {"resolve",     NULL,               Pass_Run_Resolve,     "hdrMSAA",              "hdrScene"},
    {"raymarch_depth", Pass_On_RaymarchDepth, Pass_Run_RaymarchDepth,
        "SDF,camera,hdrScene depth-test", "hdrScene color,depth"},
    {"water",       NULL,               Pass_Run_Water,       "hdrScene,cube,planar", "hdrScene"},
    {"labels",      NULL,               Pass_Run_Labels,      "-",                    "hdrScene"},
    //opencode: transparent before ssr_inputs (was after ssr): the water
    //   precedent - transparents must be IN hdrScene color when the mips
    //   and the march read it, so rays hitting glass sample glass (not
    //   the background behind it) and origins read its color. Backdrop is
    //   unchanged (opaque+water+labels either way); depth still has no
    //   glass (no depth write - origins keep background depth, documented
    //   limitation); clusters/scene_copy/ssgi all run later, unaffected.
    {"transparent", NULL,               Pass_Run_Transparent, "hdrScene",             "hdrScene,refractionBg"},
    {"oracle_gpu",   Pass_On_OracleGPU,  Pass_Run_OracleGPU,   "hdrScene,models",      "hdrScene"},
    {"ssr_inputs",  NULL,               Pass_Run_SsrInputs,   "hdrScene",             "normalMap,mips,skyLut,fogLut,hiz"},
    {"ssr",         NULL,               Pass_Run_Ssr,         "hdrScene,hiz,LUTs",    "ssr.map"},
    {"ssr_vis",     Pass_On_SsrVis,     Pass_Run_SsrVis,      "ssr.map",              "hdrScene"},
    {"scene_copy",  Pass_On_SceneCopy,  Pass_Run_SceneCopy,   "hdrScene/LDR",         "bloom.scene/ssrScene"},
    {"ssr_resolve", Pass_On_SsrResolve, Pass_Run_SsrResolve,  "ssr.map,ssrScene",     "bloom.ssrScene"},
    {"reflection_source", NULL,         Pass_Run_ReflectionSource, "material,ssr.map", "reflectionSource"},
    {"ssgi",        Pass_On_Ssgi,       Pass_Run_Ssgi,        "hdrScene.depth,color", "ssgi.map,accum"},
    {"fog",         Pass_On_OptionalPost, Pass_Run_Fog,       "hdrScene/ssrScene,depth", "fogVolume.genMap"},
    {"bloom",       NULL,               Pass_Run_Bloom,       "hdrScene/ssrScene",    "bloom.scene"},
    {"diffraction", Pass_On_Diffraction, Pass_Run_Diffraction, "hdrComposite",       "hdrComposite,diffraction.map"},
    {"godray",      Pass_On_OptionalPost, Pass_Run_Godray,   "hdrComposite,depth",   "hdrComposite"},
    {"display",     NULL,               Pass_Run_Display,    "hdrComposite/hdrScene", "bloom.scene"},
    {"lensflare",   Pass_On_OptionalPost, Pass_Run_Lensflare, "displayTarget,sceneColorLDR,hdrScene.depth", "displayTarget"},
    {"ssr_comp",    Pass_On_SsrComp,    Pass_Run_SsrComp,     "ssr.map",              "bloom.scene"},
    //opencode: Step 2 — compositeTarget retarget (was DrawTo line 367 inside
    //   the effects block): post-blit effects must accumulate on outputRT,
    //   not on bloom.scene. The TAA-only exception also needs this retarget
    //   because TAA runs after present.
    {"posttarget",  Pass_On_PostTarget, Pass_Run_PostTarget, "outputRT",           "compositeTarget"},
    {"depthvis",    Pass_On_DepthVis,   Pass_Run_DepthVis,    "depth",                "bloom.scene/hdrScene"},
    {"present",     NULL,               Pass_Run_Present,     "bloom.scene/hdr/LDR",  "canvas"},
    {"scene_mask",  Pass_On_SceneMask,  Pass_Run_SceneMask,   "hdrScene.depth",       "canvas alpha"},
    {"particles",   Pass_On_Particles,  Pass_Run_Particles,   "compositeTarget",      "compositeTarget"},
    {"weather",     Pass_On_Weather,    Pass_Run_Weather,     "compositeTarget",      "compositeTarget"},
    {"splat",       Pass_On_Splat,      Pass_Run_Splat,       "compositeTarget",      "compositeTarget"},
    {"motionblur",  Pass_On_MotionBlur, Pass_Run_MotionBlur,  "compositeTarget",      "compositeTarget"},
    {"dof",         Pass_On_Dof,        Pass_Run_Dof,         "compositeTarget",      "compositeTarget"},
    {"taa",         Pass_On_Taa,        Pass_Run_Taa,         "compositeTarget",      "compositeTarget"},
    {"ssao",        Pass_On_Ssao,       Pass_Run_Ssao,        "hdrScene.depth",       "hdrScene"},
    {"contact",     Pass_On_Contact,    Pass_Run_Contact,    "hdrScene.depth",       "contact.map"},
    {"oracle_preview", Pass_On_OraclePreview, Pass_Run_OraclePreview,
        "rayPreview,raster.present", "canvas.preview"},
    {"overlays",    NULL,               Pass_Run_Overlays,    "-",                    "overlayTgt"},
    {"hud",         NULL,               Pass_Run_Hud,         "-",                    "overlayTgt"},
    {"palette",     Pass_On_Palette,    Pass_Run_Palette,     "canvas,sceneColorLDR",   "canvas"},
    {"interlace",   Pass_On_Interlace,  Pass_Run_Interlace,   "canvas,sceneColorLDR",   "canvas"},
    //opencode: inspector is last so it sees this frame's temporal/fog outputs
    //   and captures a clean buffer view without overlays or presentation FX.
    {"rtview",      Pass_On_RtView,     Pass_Run_RtView,       "debug RT",              "canvas"},
};
//[ai: idea=GX-I263, reason="every enabled GFX pass reports a hierarchical pass: zone"]
static gX_I0 Pass_RunRange(gX_RendererGFX *gfx, gX_RenderTexture *outputRT, gX_I32 from, gX_I32 to)
{
    if (from < 0 || to > (gX_I32)PASS_COUNT || from >= to) {
        gX_TraceLog_GFX(gX_LOG_ERROR, "Pass_RunRange: invalid range %d..%d", from, to);
        return;
    }
    for (gX_I32 i = from; i < to; i++) {
        const gX_GFX_Pass *p = &s_gfxPasses[i];
        gX_I8 zoneName[64];
        if (!p->enabled || p->enabled(gfx)) {
            snprintf((char *)zoneName, sizeof(zoneName), "pass:%s",
                (const char *)p->name);
            gX_RHI_BufferAudit_BeginPass(p->name);
            gX_RHI_Debug_BudgetBeginPass(p->name);
            GX_PROFILE_ZONE_BEGIN(zoneName);
            p->run(gfx, outputRT);
            GX_PROFILE_ZONE_END(zoneName);
            gX_RHI_Debug_BudgetEndPass(p->name);
            gX_RHI_BufferAudit_EndPass();
        }
    }
    return;
}

//opencode: name the known GFX render targets in the RHI lifecycle audit so
//   target IDs can be followed across producers, clears, blits, and samples.
static gX_I0 Pass_AuditTarget(const gX_I8 *name,
    gX_RendererGFX_RenderTexture *target)
{
    if (!target || !target->wrapper.loadingState.loaded) return;
    gX_RenderTexture *rt = &target->wrapper.rt;
    gX_RHI_BufferAudit_RegisterTarget(rt->id, rt->texture.id, rt->depth.id,
        rt->texture.width, rt->texture.height, name);
}

static gX_I0 Pass_AuditTargets(gX_RendererGFX *gfx, gX_RenderTexture *outputRT)
{
    if (!gX_RHI_BufferAudit_IsEnabled()) return;
    if (outputRT) {
        gX_RHI_BufferAudit_RegisterTarget(outputRT->id, outputRT->texture.id,
            outputRT->depth.id, outputRT->texture.width, outputRT->texture.height,
            (const gX_I8 *)"outputRT");
    } else {
        gX_RHI_BufferAudit_RegisterTarget(renderer.canvas.id, renderer.canvas.texture.id,
            renderer.canvas.depth.id, renderer.canvas.texture.width,
            renderer.canvas.texture.height, (const gX_I8 *)"renderer.canvas");
    }
    if (gfx->sun.camera.map) {
        gX_RenderTexture *shadowMap = gfx->sun.camera.map;
        gX_RHI_BufferAudit_RegisterTarget(shadowMap->id, shadowMap->texture.id,
            shadowMap->depth.id, shadowMap->texture.width,
            shadowMap->texture.height, (const gX_I8 *)"sun.shadowMap");
    }
    Pass_AuditTarget((const gX_I8 *)"sceneColorLDR", &gfx->sceneColorLDR);
    Pass_AuditTarget((const gX_I8 *)"hdrScene", &gfx->bloom.hdrScene);
    Pass_AuditTarget((const gX_I8 *)"hdrMSAA", &gfx->bloom.hdrMSAA);
    Pass_AuditTarget((const gX_I8 *)"bloom.extract", &gfx->bloom.extract);
    Pass_AuditTarget((const gX_I8 *)"bloom.ping", &gfx->bloom.ping);
    Pass_AuditTarget((const gX_I8 *)"bloom.pong", &gfx->bloom.pong);
    Pass_AuditTarget((const gX_I8 *)"bloom.hdrComposite", &gfx->bloom.hdrComposite);
    Pass_AuditTarget((const gX_I8 *)"bloom.scene", &gfx->bloom.scene);
    Pass_AuditTarget((const gX_I8 *)"bloom.ssrScene", &gfx->bloom.ssrScene);
    Pass_AuditTarget((const gX_I8 *)"bloom.luminance", &gfx->bloom.luminanceRT);
    Pass_AuditTarget((const gX_I8 *)"reflection.planar", &gfx->reflection.planar);
    Pass_AuditTarget((const gX_I8 *)"ssr.map", &gfx->ssr.map);
    Pass_AuditTarget((const gX_I8 *)"ssr.normal", &gfx->ssr.normalMap);
    Pass_AuditTarget((const gX_I8 *)"ssr.skyLut", &gfx->ssr.skyLut);
    Pass_AuditTarget((const gX_I8 *)"ssr.fogLut", &gfx->ssr.fogLut);
    Pass_AuditTarget((const gX_I8 *)"velocity.map", &gfx->velocity.map);
    Pass_AuditTarget((const gX_I8 *)"debugVis.refractionBg", &gfx->debugVis.refractionBg);
    Pass_AuditTarget((const gX_I8 *)"debugVis.glassRecord", &gfx->debugVis.glassRecord);
    Pass_AuditTarget((const gX_I8 *)"csm.map", &gfx->csm.map);
    Pass_AuditTarget((const gX_I8 *)"taa.history", &gfx->taa.historyMap);
    Pass_AuditTarget((const gX_I8 *)"taa.resolve", &gfx->taa.resolveMap);
    Pass_AuditTarget((const gX_I8 *)"motionBlur.map", &gfx->motionBlur.map);
    Pass_AuditTarget((const gX_I8 *)"dof.coc", &gfx->dof.cocMap);
    Pass_AuditTarget((const gX_I8 *)"dof.blur", &gfx->dof.blurMap);
    Pass_AuditTarget((const gX_I8 *)"dof.ping", &gfx->dof.blurPing);
    Pass_AuditTarget((const gX_I8 *)"dof.composite", &gfx->dof.compositeMap);
    Pass_AuditTarget((const gX_I8 *)"ssao.map", &gfx->ssao.map);
    Pass_AuditTarget((const gX_I8 *)"ssao.blur", &gfx->ssao.blurMap);
    Pass_AuditTarget((const gX_I8 *)"gtao.accumA", &gfx->ssao.gtaoAccumA);
    Pass_AuditTarget((const gX_I8 *)"gtao.accumB", &gfx->ssao.gtaoAccumB);
    Pass_AuditTarget((const gX_I8 *)"ssgi.map", &gfx->ssao.ssgiMap);
    Pass_AuditTarget((const gX_I8 *)"ssgi.blur", &gfx->ssao.ssgiBlurMap);
    Pass_AuditTarget((const gX_I8 *)"ssgi.accumA", &gfx->ssao.ssgiAccumA);
    Pass_AuditTarget((const gX_I8 *)"ssgi.accumB", &gfx->ssao.ssgiAccumB);
    Pass_AuditTarget((const gX_I8 *)"fogVolume.gen", &gfx->fogVolume.genMap);
    Pass_AuditTarget((const gX_I8 *)"godray.gen", &gfx->godray.genMap);
    Pass_AuditTarget((const gX_I8 *)"diffraction.map", &gfx->diffraction.map);
    Pass_AuditTarget((const gX_I8 *)"contact.map", &gfx->contact.map);
    Pass_AuditTarget((const gX_I8 *)"mirror.fresh", &gfx->mirror.freshB);
    Pass_AuditTarget((const gX_I8 *)"mirror.histA", &gfx->mirror.histA);
    Pass_AuditTarget((const gX_I8 *)"mirror.histB", &gfx->mirror.histB);
}
//opencode: Step 2 — load-time table validation (uniqueness/completeness of
//   the graph wiring; full input-produced-by-earlier-pass dataflow checking
//   is future work). Runs once on the first frame.
static gX_I0 Pass_ValidateTable(gX_I0)
{
    for (gX_I32 i = 0; i < (gX_I32)PASS_COUNT; i++) {
        if (!s_gfxPasses[i].run) {
            gX_TraceLog_GFX(gX_LOG_ERROR, "Pass table: entry %d has no run fn", i);
            return;
        }
        if (!s_gfxPasses[i].name || !s_gfxPasses[i].reads || !s_gfxPasses[i].writes) {
            gX_TraceLog_GFX(gX_LOG_ERROR, "Pass table: entry %d missing name/reads/writes tags", i);
            return;
        }
        for (gX_I32 j = i + 1; j < (gX_I32)PASS_COUNT; j++) {
            if (!strcmp(s_gfxPasses[i].name, s_gfxPasses[j].name)) {
                gX_TraceLog_GFX(gX_LOG_ERROR, "Pass table: duplicate pass name '%s'", s_gfxPasses[i].name);
                return;
            }
        }
    }
    return;
}
//opencode: Step-3-bis — living frame-graph inventory (GX_PASS_DUMP=1 dumps
//   the table once with live enable-state). String-tag dataflow validation
//   was deliberately NOT built: every historical wiring bug (stale planar
//   sampling, disengaged composite chain, swapped MSAA target) would pass a
//   tag check — the tags document, the gates (matrix/suite/A-B) verify.
static gX_I0 Pass_Dump(gX_RendererGFX *gfx)
{
    const gX_I8 *pd = getenv("GX_PASS_DUMP");
    if (!pd || pd[0] != '1') return;
    for (gX_I32 i = 0; i < (gX_I32)PASS_COUNT; i++) {
        const gX_GFX_Pass *p = &s_gfxPasses[i];
        gX_TraceLog_GFX(gX_LOG_NOTICE, "PASS %02d %-11s %s  reads:{%s} writes:{%s}",
            i, p->name, (!p->enabled || p->enabled(gfx)) ? "ON " : "off", p->reads, p->writes);
    }
}

//ai: profiling partitions the existing ordered pass stream without reordering or repeating any draw.
gX_I0 gX_RendererGFX_DrawTo(gX_RendererGFX *gfx, gX_RenderTexture *outputRT) {
    //opencode: GUI grid owns final presentation for this opt-in mode. Its
    //   inner DrawTo calls supply a tile target and take the normal pipeline.
    if (!outputRT && gX_RendererGFX_ViewportGrid_Enabled()) {
        gX_RendererGFX_ViewportGrid_Draw(gfx);
        return;
    }
    //ai: rebind the render-only camera to the current gameplay pose for this
    //    DrawTo (viewport-grid tiles and caller captures change it per call).
    gX_RendererGFX_ViewEffect_Refresh(gfx);
    //opencode: defer shader hot-reload swaps during the render pass — the
    //   swap deletes the old program, which may be the one currently bound
    //   (Shader_Update runs inside Render_Draw per pass)
    gX_Shader_Compiler_SetDeferSwaps(1);
    { while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {} }
    GX_GL_CHECK();

    //opencode: deferred init for GPU timers (needs GL context)
    if (!gfx->timersInited && maindata.backendLoaded) {
        gX_RHI_Query_Timer_Init(&gfx->timerShadow,     "gfx:shadow");
        gX_RHI_Query_Timer_Init(&gfx->timerReflections, "gfx:reflections");
        gX_RHI_Query_Timer_Init(&gfx->timerOpaque,      "gfx:opaque");
        gX_RHI_Query_Timer_Init(&gfx->timerBloom,       "gfx:bloom");
        gX_RHI_Query_Timer_Init(&gfx->timerSSR,         "gfx:ssr");
        gX_RHI_Query_Timer_Init(&gfx->timerTotal,       "gfx:total");
        gfx->timersInited = 1;
        gX_TraceLog_GFX(gX_LOG_INFO, "GPU timers initialized (ARB_timer_query=%d)",
            gX_RHI_Query_IsAvailable(gX_RHI_TIMESTAMP));
    }
    if (arguments.gfxProfile && !gfx->profileAttempted)
    {
        gfx->profileAttempted = 1;
        gfx->profile = gX_RendererGFX_Profile_Init(arguments.gfxProfilePath);
    }
    //opencode: reset per-frame counters at start of each draw call
    gX_RHI_ResetErrorCount();
    gX_RHI_ResetAllCounters();
    gX_RHI_EventLog_NextFrame();
    gX_RHI_BufferAudit_BeginFrame(maindata.frameCount);
    Pass_AuditTargets(gfx, outputRT);
    //ai: explicit display routing. Start from the final LDR target; scene_copy
    //    may redirect the compose target to bloom.scene. Bloom_Draw records the
    //    fresh display destination for Present.
    gfx->common.displayTarget = NULL;
    gfx->common.displayFresh = 0;
    gfx->common.presentOutcome = GX_GFX_PRESENT_NONE;
    gfx->common.sceneColorFresh = 1;
    gfx->common.hdrComposeTarget = NULL;
    gfx->common.hdrEffectsStaged = 0;
    gfx->common.compositeTarget = gfx->bloom.scene.wrapper.loadingState.loaded
        ? &gfx->bloom.scene.wrapper.rt
        : (outputRT ? outputRT : &renderer.canvas);
    //opencode: raylib/rlgl mutates GL state behind RHI's back (batch flushes,
    //   rlSetBlendMode, texture draws). Invalidate the RHI state caches each
    //   frame so cached skips never fire on stale values. Re-prime is cheap
    //   (6 glIsEnabled on first use).
    gX_RHI_InvalidateCaches();

    if (gfx->timersInited) {
        //opencode: poll last frame before reusing its timestamp query pair.
        gX_RHI_Query_Timer_Get(&gfx->timerShadow);
        gX_RHI_Query_Timer_Get(&gfx->timerReflections);
        gX_RHI_Query_Timer_Get(&gfx->timerOpaque);
        gX_RHI_Query_Timer_Get(&gfx->timerBloom);
        gX_RHI_Query_Timer_Get(&gfx->timerSSR);
        gX_RHI_Query_Timer_Get(&gfx->timerTotal);
        gX_RHI_Query_Timer_Begin(&gfx->timerTotal);
    }

    gX_RendererGFX_Profile_Begin(gfx->profile, maindata.frameCount);
    gX_RHI_Enable(gX_RHI_DEPTH_TEST);

    //opencode: Step 2 — frame-graph validation runs once (uniqueness +
    //   completeness of the pass table; failures log, execution continues).
    //   GX_PASS_DUMP=1 also prints the table with live enable-state.
    {
        static gX_I1 passValidated = 0;
        if (!passValidated) {
            passValidated = 1;
            Pass_ValidateTable();
            Pass_Dump(gfx);
        }
    }

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_SHADOW);
    if (gfx->timersInited) gX_RHI_Query_Timer_Begin(&gfx->timerShadow);
    Pass_RunRange(gfx, outputRT, PASS_SHADOW, PASS_REFLECTIONS);
    if (gfx->timersInited) gX_RHI_Query_Timer_End(&gfx->timerShadow);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_SHADOW);
    GX_GL_CHECK();

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_REFLECTIONS);
    if (gfx->timersInited) gX_RHI_Query_Timer_Begin(&gfx->timerReflections);
    //ai: L01 — scene setup is grouped with reflections; the cluster build is
    //    its own interval and runs before the opaque consumer.
    Pass_RunRange(gfx, outputRT, PASS_REFLECTIONS, PASS_CLUSTERS);
    if (gfx->timersInited) gX_RHI_Query_Timer_End(&gfx->timerReflections);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_REFLECTIONS);
    GX_GL_CHECK();

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_CLUSTERS);
    Pass_RunRange(gfx, outputRT, PASS_CLUSTERS, PASS_OPAQUE);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_CLUSTERS);
    GX_GL_CHECK();

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_OPAQUE);
    if (gfx->timersInited) gX_RHI_Query_Timer_Begin(&gfx->timerOpaque);
    gX_RHI_Debug_PushGroup("GFX_Scene");
    GX_PROFILE_ZONE_BEGIN("gfx:sky_and_opaque");
    Pass_RunRange(gfx, outputRT, PASS_OPAQUE, PASS_LABELS);

    GX_PROFILE_ZONE_END("gfx:sky_and_opaque");
    gX_RHI_Debug_PopGroup();
    if (gfx->timersInited) gX_RHI_Query_Timer_End(&gfx->timerOpaque);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_OPAQUE);
    GX_GL_CHECK();

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_LABELS);
    Pass_RunRange(gfx, outputRT, PASS_LABELS, PASS_TRANSPARENT);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_LABELS);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_TRANSPARENT);
    Pass_RunRange(gfx, outputRT, PASS_TRANSPARENT, PASS_SSR_INPUTS);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_TRANSPARENT);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_SSR_INPUTS);
    Pass_RunRange(gfx, outputRT, PASS_SSR_INPUTS, PASS_SSR);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_SSR_INPUTS);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_SSR);
    if (gfx->timersInited) gX_RHI_Query_Timer_Begin(&gfx->timerSSR);
    Pass_RunRange(gfx, outputRT, PASS_SSR, PASS_SSR_VIS);
    //opencode: end the SSR timer here (was inside the gated effects block —
    //   when bloom was disabled the End query was never issued and its
    //   availability check errored every frame).
    if (gfx->timersInited) gX_RHI_Query_Timer_End(&gfx->timerSSR);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_SSR);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_SSR_VIS);
    Pass_RunRange(gfx, outputRT, PASS_SSR_VIS, PASS_SCENE_COPY);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_SSR_VIS);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_SCENE_COPY);
    Pass_RunRange(gfx, outputRT, PASS_SCENE_COPY, PASS_SSGI);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_SCENE_COPY);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_SSGI);
    Pass_RunRange(gfx, outputRT, PASS_SSGI, PASS_BLOOM);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_SSGI);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_BLOOM);
    if (gfx->timersInited) gX_RHI_Query_Timer_Begin(&gfx->timerBloom);
    Pass_RunRange(gfx, outputRT, PASS_BLOOM, PASS_GODRAY);
    if (gfx->timersInited) gX_RHI_Query_Timer_End(&gfx->timerBloom);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_BLOOM);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_POST);
    Pass_RunRange(gfx, outputRT, PASS_GODRAY, PASS_PRESENT);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_POST);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_COMPOSITE);
    Pass_RunRange(gfx, outputRT, PASS_PRESENT, PASS_SCENE_MASK);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_COMPOSITE);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_POSTFX);
    Pass_RunRange(gfx, outputRT, PASS_SCENE_MASK, PASS_MOTIONBLUR);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_POSTFX);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_MOTIONBLUR);
    Pass_RunRange(gfx, outputRT, PASS_MOTIONBLUR, PASS_DOF);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_MOTIONBLUR);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_DOF);
    Pass_RunRange(gfx, outputRT, PASS_DOF, PASS_TAA);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_DOF);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_TAA);
    Pass_RunRange(gfx, outputRT, PASS_TAA, PASS_SSAO);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_TAA);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_SSAO);
    Pass_RunRange(gfx, outputRT, PASS_SSAO, PASS_CONTACT);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_SSAO);

    gX_RendererGFX_Profile_StageBegin(gfx->profile, GX_GFX_PROFILE_OVERLAYS);
    Pass_RunRange(gfx, outputRT, PASS_CONTACT, PASS_COUNT);
    gX_RendererGFX_Profile_StageEnd(gfx->profile, GX_GFX_PROFILE_OVERLAYS);

#ifndef GX_LEAN_RELEASE
    //ai: GX-I198 — final-canvas witness after the post-blit chain; the
    //    present dump runs before motion blur and DOF publish.
    //ai: GX-I207 — AOV temporal beauty requires a successful presentation;
    //    diagnostic postfx users may still inspect a failed/cleared canvas.
    const PipelineEnv *env = Pipeline_Env();
    gX_I1 aovBeauty = env->aovDump;
    if (env->postfxDump
        && (!aovBeauty || gfx->common.presentOutcome == GX_GFX_PRESENT_BEAUTY))
        Pass_Dump_RtViewTarget((const gX_I8 *)"postfx",
            outputRT ? outputRT : &renderer.canvas, 0);
#endif

    gX_RHI_BufferAudit_EndFrame();


    if (gfx->timersInited) {
        gX_RHI_Query_Timer_End(&gfx->timerTotal);
    }
    gX_RendererGFX_Profile_End(gfx->profile);

    gX_Shader_Compiler_SetDeferSwaps(0);

    {
        gX_Matrix curView = camera.renderView;
        gX_F32 aspect = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
        gX_Matrix curProj = gX_Matrix_Perspective(camera.render3D.fovy * gX_DEG2RAD, aspect, camera.frustum.near, camera.frustum.far);
        gfx->motionBlurPrevVP = gX_Matrix_Multiply(curView, curProj);
        //opencode: TAA's private snapshot AFTER all passes ran (motion blur
        //   overwrote the shared one mid-pipeline) - next frame's fallback
        //   reprojection reads true previous-frame VP from taa.c.
        gfx->taaPrevVP = gfx->motionBlurPrevVP;
    }
}
