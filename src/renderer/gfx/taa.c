/**********************************************************************************************
*
*   [gX: src/renderer/gfx/taa.c]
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


//opencode: TAA resolve — temporal accumulation with jitter + history
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "../gfx.h"
#include "taa.h"
#include "../renderer.h"
#include "boilerplate.h"

#include "../../wrappers/wrappers.h"

#include "../../main.h"
#include "../../camera.h"

#include "../../common/log.h"
#include "../../common/utils/shader.h"
//opencode: hunt - SetValue_* prototypes (implicit decl promoted float args to double, zeroing uploads)
#include "../../common/macros.h"
#include "../../common/profiler.h"


#include "../../gxmath/matrix.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_fbo.h"
#include "../../rhi/rhi_gl.h"
#include "../../rhi/rhi_state.h"
//ai: flush pending presentation draws before changing data-target blend state.
#include "../../rhi/batch.h"
//ai: opt-in sampler-identity trace uses the RHI texture query path.
#include "../../rhi/rhi_tex.h"
//opencode: hunt - implicit-decl sweep

//ai: P1-6 — one-shot second-view rejection probe. It is set only by the
//    GX_T_TAA_SECOND_VIEW_REJECT gate hook, never by production code.
static gX_I1 s_taaSecondViewReject = 0;

//ai: authored TAA weights are 60 Hz reference weights. At lower frame rates the
//   per-frame history weight must fall so the wall-clock trail stays bounded;
//   at higher rates it must rise to preserve convergence. Clamp pathological
//   dt values and keep the authored value authoritative in the UI/preset.
gX_F32 gX_RendererGFX_TAA_TimeCorrect(gX_F32 base, gX_F32 deltaTime)
{
    if (!isfinite(base)) base = 0.85f;
    if (base < 0.0f) base = 0.0f;
    if (base > 0.999f) base = 0.999f;
    if (!isfinite(deltaTime) || deltaTime <= 0.0f) deltaTime = 1.0f / 60.0f;
    if (deltaTime < 1.0f / 240.0f) deltaTime = 1.0f / 240.0f;
    if (deltaTime > 1.0f / 15.0f) deltaTime = 1.0f / 15.0f;
    return powf(base, deltaTime * 60.0f);
}

//ai: history is only comparable while the feature set that produced it is
//   unchanged; a preset toggle changes reflection/fog content discontinuously.
//   Planar layout and per-model reflection ownership are part of that set:
//   joining/splitting/moving a mirror changes the sampled image without a
//   camera or feature-boolean change.
static gX_U32 gX_RendererGFX_TAA_HashU32(gX_U32 signature, gX_U32 value)
{
    return (signature ^ value) * 16777619u;
}

static gX_U32 gX_RendererGFX_TAA_HashF32(gX_U32 signature, gX_F32 value)
{
    gX_U32 bits = 0;
    memcpy(&bits, &value, sizeof(bits));
    return gX_RendererGFX_TAA_HashU32(signature, bits);
}

static gX_U32 gX_RendererGFX_TAA_FeatureSignature(const gX_RendererGFX *gfx)
{
    gX_U32 signature = 2166136261u;
    const gX_U32 flags[] = {
        gfx->state.ENABLE_TAA ? 1u : 0u,
        gfx->state.ENABLE_REFLECTIONS ? 1u : 0u,
        gfx->state.ENABLE_SSR ? 1u : 0u,
        gfx->state.ENABLE_SSR_AUXVIEW ? 1u : 0u,
        gfx->state.ENABLE_PLANAR_REFLECTIONS ? 1u : 0u,
        gfx->state.ENABLE_FOG ? 1u : 0u,
        gfx->state.ENABLE_VOLUME_FOG ? 1u : 0u,
        gfx->state.ENABLE_GODRAYS ? 1u : 0u,
        //ai: live atmosphere/sky edits change the presented image without a
        //    feature boolean change; invalidate before the next jitter.
        gfx->state.ENABLE_PROCEDURAL_SKY ? 1u : 0u,
        gfx->state.ENABLE_SKYBOX ? 1u : 0u,
        gfx->sky.visibleImageSky ? 1u : 0u,
        gfx->fog.matchVoidColor ? 1u : 0u,
        //ai: display-transform changes invalidate temporal history too.
        gfx->state.ENABLE_RAW_OUTPUT ? 1u : 0u,
        gfx->state.ENABLE_GAMMA_CORRECTION ? 1u : 0u,
        gfx->state.ENABLE_ACES_TONEMAP ? 1u : 0u,
        gfx->state.ENABLE_AGX_TONEMAP ? 1u : 0u,
        gfx->state.ENABLE_NEUTRAL_DISPLAY ? 1u : 0u,
        //ai: a view-effect toggle or Reduce Motion transition is a view cut.
        gfx->viewEffect.enabled ? 1u : 0u,
        gfx->viewEffect.active ? 1u : 0u,
        gfx->viewEffect.reducedMotion ? 1u : 0u
    };
    for (gX_U32 index = 0; index < sizeof(flags) / sizeof(flags[0]); index++)
        signature = gX_RendererGFX_TAA_HashU32(signature, flags[index]);
    signature = gX_RendererGFX_TAA_HashU32(signature, gfx->viewEffect.seed);
    //ai: display-referred grading and a manual gain change alter the history
    //    image; continuous auto-exposure motion stays out of the signature.
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->bloom.vignette);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->bloom.saturation);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->bloom.contrast);
    //ai: fog/sky ranges, colors and volume controls are part of the history
    //    image even when no ENABLE_* flag changes.
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->fog.near);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->fog.far);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->fog.heightDensity);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->fog.heightBase);
    signature = gX_RendererGFX_TAA_HashU32(signature, gfx->fog.color.r);
    signature = gX_RendererGFX_TAA_HashU32(signature, gfx->fog.color.g);
    signature = gX_RendererGFX_TAA_HashU32(signature, gfx->fog.color.b);
    signature = gX_RendererGFX_TAA_HashU32(signature, gfx->sky.color.r);
    signature = gX_RendererGFX_TAA_HashU32(signature, gfx->sky.color.g);
    signature = gX_RendererGFX_TAA_HashU32(signature, gfx->sky.color.b);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->fogVolume.density);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->fogVolume.scattering);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->fogVolume.heightFalloff);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->fogVolume.hgAsymmetry);
    signature = gX_RendererGFX_TAA_HashU32(signature, gfx->fogVolume.color.r);
    signature = gX_RendererGFX_TAA_HashU32(signature, gfx->fogVolume.color.g);
    signature = gX_RendererGFX_TAA_HashU32(signature, gfx->fogVolume.color.b);
    signature = gX_RendererGFX_TAA_HashU32(signature,
        gfx->fogVolume.matchSceneFog ? 1u : 0u);
    signature = gX_RendererGFX_TAA_HashU32(signature,
        gfx->fogVolume.enablePointLights ? 1u : 0u);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->godray.density);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->godray.decay);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->godray.weight);
    signature = gX_RendererGFX_TAA_HashF32(signature, gfx->godray.exposure);
    if (!gfx->bloom.autoExposure || gfx->state.ENABLE_RAW_OUTPUT
        || !gfx->bloom.meterValid)
        signature = gX_RendererGFX_TAA_HashF32(signature, gfx->bloom.exposure);
    //ai: per-plane ownership — count, plane, and two-bounce receiver.
    signature = gX_RendererGFX_TAA_HashU32(signature,
        (gX_U32)gfx->reflection.planarCount);
    for (gX_I32 plane = 0; plane < gfx->reflection.planarCount
            && plane < GFX_PLANAR_MAX; plane++) {
        signature = gX_RendererGFX_TAA_HashF32(signature,
            gfx->reflection.planarNormal[plane].x);
        signature = gX_RendererGFX_TAA_HashF32(signature,
            gfx->reflection.planarNormal[plane].y);
        signature = gX_RendererGFX_TAA_HashF32(signature,
            gfx->reflection.planarNormal[plane].z);
        signature = gX_RendererGFX_TAA_HashF32(signature,
            gfx->reflection.planarDist[plane]);
        signature = gX_RendererGFX_TAA_HashU32(signature,
            gfx->reflection.planarFilled[plane] ? 1u : 0u);
    }
    signature = gX_RendererGFX_TAA_HashU32(signature,
        (gX_U32)gfx->reflection.planarBounceIndex);
    //ai: per-model reflection ownership — plane toggles, pair tags, source and
    //   capture-exclusion edits change the reflected image without a state flag.
    GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, model) {
        if (!model->loaded) continue;
        gX_U32 ownership = (model->params.planarReflection ? 1u : 0u)
            | (model->params.enableReflections ? 2u : 0u)
            | (model->params.reflectionSource ? 4u : 0u)
            | (model->params.excludeFromPlanarCapture ? 8u : 0u);
        signature = gX_RendererGFX_TAA_HashU32(signature, ownership);
        signature = gX_RendererGFX_TAA_HashU32(signature,
            (gX_U32)model->params.mirrorPair);
        //ai: GX-I176 C02 — pair history follows the authored plane, which is
        //    not part of planarCount; hash it so a moved/turned slab cannot
        //    reuse the old reflected image.
        if (model->params.planarReflection) {
            signature = gX_RendererGFX_TAA_HashF32(signature,
                model->params.reflectionNormal.x);
            signature = gX_RendererGFX_TAA_HashF32(signature,
                model->params.reflectionNormal.y);
            signature = gX_RendererGFX_TAA_HashF32(signature,
                model->params.reflectionNormal.z);
            signature = gX_RendererGFX_TAA_HashF32(signature,
                model->params.reflectionPlaneHeight);
        }
    }
    return signature;
}

//ai: reset both temporal targets on a scene/preset/feature discontinuity. The
//   maps are cleared before the next resolve; the Halton sample index survives
//   unless the oracle's running average needs a fresh sample count.
gX_I0 gX_RendererGFX_TAA_Reset(gX_RendererGFX *gfx)
{
    if (!gfx) return;
    gX_I32 sampleIndex = gfx->taa.temporal.frameIndex;
    gX_RendererGFX_TemporalHistory_Reset(&gfx->taa.temporal);
    const gX_I8 *oracle = getenv("GX_T_ORACLE");
    gfx->taa.temporal.frameIndex = (oracle && oracle[0] != '0') ? 0 : sampleIndex;
    gfx->taa.jitter = (gX_F32v2){0.0f, 0.0f};
    gfx->taa.prevJitter = (gX_F32v2){0.0f, 0.0f};
}

//ai: compare the history signature before the frame's jitter is chosen. A
//    live atmosphere/sky/preset edit then invalidates history and starts the
//    new look with a fresh jitter instead of one frame of the old jitter.
gX_I0 gX_RendererGFX_TAA_CheckHistory(gX_RendererGFX *gfx)
{
    if (!gfx) return;
    gX_U32 signature = gX_RendererGFX_TAA_FeatureSignature(gfx);
    if (signature == gfx->taa.historySignature) return;
    if (getenv("GX_TAA_FEATURE_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "TAA_FEATURE_TRACE old=%u new=%u planes=%d models=%u",
            gfx->taa.historySignature, signature,
            gfx->reflection.planarCount, (gX_U32)gfx->models.amount);
    gfx->taa.historySignature = signature;
    gX_RendererGFX_TAA_Reset(gfx);
}

//ai: inspect object bytes via memcpy, not pointer arithmetic across individual matrix members.
static gX_I1 gX_RendererGFX_TAA_MatrixFinite(gX_Matrix Matrix)
{
    gX_F32 Values[16];
    memcpy(Values,&Matrix,sizeof(Values));
    for (gX_U32 Index = 0; Index < 16; Index++)
        if (!isfinite(Values[Index])) return false;
    return true;
}

//ai: P1-6 — resolve admission is observable without reading pixels; accepted
//    commits advance index/parity/stamp once, rejects leave them and invalidate
//    history so a same-frame earlier view cannot authorize the failed one.
static gX_I0 TAA_TraceResolve(gX_RendererGFX *gfx, gX_I1 accepted,
    const char *reason)
{
    if (accepted && !getenv("GX_T_TAA_RESOLVE_TRACE")) return;
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "TAA_RESOLVE: frame=%llu accepted=%d reason=%s index=%d parity=%d "
        "last=%llu history=%d clear=%d",
        (unsigned long long)maindata.frameCount, (gX_I32)accepted,
        reason ? reason : "?",
        gX_RendererGFX_TemporalHistory_FrameIndex(&gfx->taa.temporal),
        (gX_I32)gfx->taa.temporal.parity,
        (unsigned long long)gfx->taa.lastResolveFrame,
        (gX_I32)gfx->taa.temporal.historyValid,
        (gX_I32)gfx->taa.temporal.clearPending);
}

//ai: oracle count converts before incrementing; unsafe matrices bypass reprojection without non-finite uploads.
// Opt-in inverse and skipped/aborted-pass fixtures never change the beauty camera.
// Retained history requires a consecutive committed resolve, not merely a previous pipeline save.
gX_I0 gX_RendererGFX_TAA_Resolve(gX_RendererGFX *gfx)
{
    GX_PROFILE_ZONE_BEGIN("gfx:taa");

    //ai: safety net if a caller changed state between Update and Resolve.
    //    The normal path already checked before jitter selection.
    gX_RendererGFX_TAA_CheckHistory(gfx);

    if (!gfx->state.ENABLE_TAA || !gfx->taa.locsCached
        || !gfx->taa.historyMap.wrapper.loadingState.loaded
        || !gfx->taa.resolveMap.wrapper.loadingState.loaded
        || !gfx->bloom.hdrScene.wrapper.loadingState.loaded)
    {
        GX_PROFILE_ZONE_END("gfx:taa");
        return;
    }

    //ai: GX-I192 — Present publishes only current beauty. A verified clear or
    //    a failed copy is not scene history; reject it instead of accumulating
    //    the canvas fallback (or retained output) into TAA.
    if (gfx->common.presentOutcome != GX_GFX_PRESENT_BEAUTY) {
        gX_RendererGFX_TemporalHistory_RejectPass(&gfx->taa.temporal);
        TAA_TraceResolve(gfx, 0,
            gfx->common.presentOutcome == GX_GFX_PRESENT_CLEARED
                ? "present-clear" : "present-fail");
        GX_PROFILE_ZONE_END("gfx:taa");
        return;
    }

    //ai: a reset requested after the update-time clear (preset load or a
    //   feature change) must clear here, not skip the resolve: skipping loses
    //   a sample and shifts the Halton jitter phase for the rest of the run.
    if (gX_RendererGFX_TemporalHistory_NeedsClear(&gfx->taa.temporal))
    {
        gX_Drawing_BeginTexture(gfx->taa.historyMap.wrapper.rt);
        gX_Drawing_ClearBG((gX_Color){0, 0, 0, 0});
        gX_Drawing_EndTexture();
        gX_Drawing_BeginTexture(gfx->taa.resolveMap.wrapper.rt);
        gX_Drawing_ClearBG((gX_Color){0, 0, 0, 0});
        gX_Drawing_EndTexture();
        gX_RendererGFX_TemporalHistory_MarkCleared(&gfx->taa.temporal);
    }

    const gX_I8 *GapHook = getenv("GX_TAA_HISTORY_GAP");
    gX_I32 GapProbe = GapHook && maindata.frameCount == 19 ? atoi((const char *)GapHook) : 0;
    if (GapProbe == 1)
    {
        gX_TraceLog_GFX(gX_LOG_NOTICE,"TAA_GAP_TRACE kind=1 last=%llu",(unsigned long long)gfx->taa.lastResolveFrame);
        GX_PROFILE_ZONE_END("gfx:taa");
        return;
    }

    const gX_I8 *temporalHook = getenv("GX_RAYMARCH_TEMPORAL");
    gX_I1 hybridActive = temporalHook && temporalHook[0] != '0'
        && renderer.state.raymarchDepth == 2 && renderer.raymarch.data && renderer.raymarch.amount;
    gX_U64 signature = hybridActive
        ? gX_RendererRaymarch_Temporal_Signature(renderer.raymarch.data) : 0;
    gX_I1 historyReset = hybridActive != gfx->taa.hybridHistoryActive
        || (hybridActive && signature != gfx->taa.hybridSignature)
        || (gfx->taa.temporal.historyValid && maindata.frameCount != gfx->taa.lastResolveFrame + 1);
    if (historyReset)
    {
        gX_RendererGFX_TemporalHistory_Reset(&gfx->taa.temporal);
        gX_Drawing_BeginTexture(gfx->taa.historyMap.wrapper.rt);
        gX_Drawing_ClearBG((gX_Color){0,0,0,0});
        gX_Drawing_EndTexture();
        gX_Drawing_BeginTexture(gfx->taa.resolveMap.wrapper.rt);
        gX_Drawing_ClearBG((gX_Color){0,0,0,0});
        gX_Drawing_EndTexture();
        gX_RendererGFX_TemporalHistory_MarkCleared(&gfx->taa.temporal);
    }
    gfx->taa.hybridHistoryActive = hybridActive;
    gfx->taa.hybridSignature = signature;

    gX_RendererGFX_TemporalHistoryTargets temporalTargets;
    if (!gX_RendererGFX_TemporalHistory_BeginPass(&gfx->taa.temporal,
            &gfx->taa.historyMap, &gfx->taa.resolveMap, &temporalTargets)) {
        GX_PROFILE_ZONE_END("gfx:taa");
        return;
    }
    gX_RendererGFX_RenderTexture *taaHistory = temporalTargets.read;
    gX_RendererGFX_RenderTexture *taaResolve = temporalTargets.write;
    if (GapProbe == 2)
    {
        gX_RendererGFX_TemporalHistory_AbortPass(&gfx->taa.temporal);
        gX_TraceLog_GFX(gX_LOG_NOTICE,"TAA_GAP_TRACE kind=2 last=%llu",(unsigned long long)gfx->taa.lastResolveFrame);
        GX_PROFILE_ZONE_END("gfx:taa");
        return;
    }

    //opencode: post-blit source convention (see Particles/MotionBlur/Dof):
    //   posttarget retargets compositeTarget to outputRT (NULL on the canvas
    //   path), and each post-blit pass re-resolves NULL to the canvas itself.
    //   The old hdrScene fallback resolved the pre-composite buffer, so TAA
    //   silently discarded every composite-stage effect (SSR/bloom/fog) and
    //   pasted the raw frame over the presented canvas (measured 2026-09-15:
    //   TAA-on output pixel-identical to SSR-off). The canvas holds this
    //   frame's presented composite here (present runs before TAA;
    //   overlays/HUD run after), which is the correct accumulation input.
    gX_RenderTexture *taaSrc = gfx->common.compositeTarget ? gfx->common.compositeTarget : &renderer.canvas;
    gX_F32v2 res = {(gX_F32)maindata.renderWidth, (gX_F32)maindata.renderHeight};
    gX_F32 deltaTime = (gX_F32)gX_FrameTime_Get();
    gX_F32 authoredBlend = gfx->taa.blendFactor;
    gX_F32 effectiveBlend = gX_RendererGFX_TAA_TimeCorrect(authoredBlend, deltaTime);
    gX_F32 effectiveStatic = gX_RendererGFX_TAA_TimeCorrect(0.95f, deltaTime);
    {
        const gX_I8 *blendTrace = getenv("GX_TAA_BLEND_TRACE");
        if (blendTrace) {
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "TAA_BLEND dt=%.9g authored=%.9g effective=%.9g static=%.9g blendLoc=%d staticLoc=%d",
                deltaTime, authoredBlend, effectiveBlend, effectiveStatic,
                gfx->taa.blendFactorLoc, gfx->taa.staticBlendFactorLoc);
        }
    }
    //opencode: oracle (Paper 1) - INPUT witness: taaSrc RGB mean BEFORE the
    //   resolve draws (the routing copy overwrites taaSrc post-resolve, so a
    //   late read would witness our own output, not the fresh render).
    static gX_F64 s_oracleInputMean = -1.0;
    //opencode: oracle (Paper 1) - full snapshots for the hull check
    //   (entry input + entry history; resolve read at end).
    static gX_F32 *s_snapIn = NULL;
    static gX_F32 *s_snapHist = NULL;
    static gX_U64 s_snapN = 0;
    {
        const gX_I8 *oracleStats = getenv("GX_T_ORACLE");
        const gX_I8 *taaStats = getenv("GX_T_TAASTATS");
        if (((oracleStats && oracleStats[0] != '0') || (taaStats && taaStats[0] != '0'))
            && (maindata.frameCount % 10) == 0 && maindata.frameCount > 0 && taaSrc) {
            gX_U64 inW = taaSrc->texture.width;
            gX_U64 inH = taaSrc->texture.height;
            gX_U64 inN = inW * inH;
            gX_F32 *inPx = (gX_F32 *)malloc((size_t)(inN * 4 * sizeof(gX_F32)));
            if (inPx) {
                if (gX_RHI_ReadPixelsChecked(taaSrc->id, 1, 0, 0,
                        (gX_I32)inW, (gX_I32)inH,
                        GL_RGBA, GL_FLOAT, inPx)) {
                gX_F64 inAcc = 0.0;
                for (gX_U64 i = 0; i < inN; i++)
                    inAcc += (gX_F64)inPx[i * 4]
                        + (gX_F64)inPx[i * 4 + 1]
                        + (gX_F64)inPx[i * 4 + 2];
                s_oracleInputMean = inAcc / (gX_F64)(inN * 3);
                //opencode: oracle (Paper 1) - retain full input snapshot.
                if (s_snapN != inN) {
                    free(s_snapIn);
                    free(s_snapHist);
                    s_snapIn = (gX_F32 *)malloc((size_t)(inN * 4 * sizeof(gX_F32)));
                    s_snapHist = (gX_F32 *)malloc((size_t)(inN * 4 * sizeof(gX_F32)));
                    s_snapN = (s_snapIn && s_snapHist) ? inN : 0;
                }
                if (s_snapN == inN && s_snapIn)
                    memcpy(s_snapIn, inPx, (size_t)(inN * 4 * sizeof(gX_F32)));
                }
                free(inPx);
            }
        }
    }
    //opencode: oracle (Paper 1) - snapshot historyMap as the shader will
    //   read it (before the resolve draws + copies overwrite it).
    {
        const gX_I8 *oracleStats = getenv("GX_T_ORACLE");
        const gX_I8 *taaStats = getenv("GX_T_TAASTATS");
        if (((oracleStats && oracleStats[0] != '0') || (taaStats && taaStats[0] != '0'))
            && (maindata.frameCount % 10) == 0 && maindata.frameCount > 0
            && s_snapN > 0
            && gfx->taa.historyMap.wrapper.loadingState.loaded) {
            gX_U64 hW = gfx->taa.historyMap.wrapper.rt.texture.width;
            gX_U64 hH = gfx->taa.historyMap.wrapper.rt.texture.height;
            if (hW * hH == s_snapN) {
                if (!gX_RHI_ReadPixelsChecked(
                        gfx->taa.historyMap.wrapper.rt.id, 1, 0, 0,
                        (gX_I32)hW, (gX_I32)hH, GL_RGBA, GL_FLOAT,
                        s_snapHist))
                    memset(s_snapHist, 0,
                        (size_t)(s_snapN * 4 * sizeof(gX_F32)));
            }
        }
    }

    // Compute inverse VP for world position reconstruction
    gX_Matrix curView = camera.renderView;
    gX_F32 curAspect = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
    gX_Matrix curProj = gX_Matrix_Perspective(camera.render3D.fovy * gX_DEG2RAD, curAspect,
        camera.frustum.near, camera.frustum.far);
    gX_Matrix curVP = gX_Matrix_Multiply(curView, curProj);
    const gX_I8 *UnsafeProbe = getenv("GX_TAA_UNSAFE_REPROJECTION");
    if (UnsafeProbe && strcmp((const char *)UnsafeProbe,"singular") == 0) curVP = (gX_Matrix){0};
    gX_Matrix invVP = gX_Matrix_Invert(curVP);
    gX_Matrix PreviousVP = gfx->taaPrevVP;
    if (UnsafeProbe)
    {
        if (strcmp((const char *)UnsafeProbe,"worldzero") == 0) invVP = (gX_Matrix){0};
        if (strcmp((const char *)UnsafeProbe,"worldtiny") == 0)
        {
            invVP = gX_Matrix_Identity();
            invVP.m15 = 1.0e-5f;
        }
        if (strcmp((const char *)UnsafeProbe,"prevzero") == 0) PreviousVP = (gX_Matrix){0};
        if (strcmp((const char *)UnsafeProbe,"prevnegative") == 0) PreviousVP.m15 = -1000.0f;
        if (strcmp((const char *)UnsafeProbe,"worldoverflow") == 0
            || strcmp((const char *)UnsafeProbe,"prevoverflow") == 0)
        {
            gX_Matrix Overflow = gX_Matrix_Identity();
            Overflow.m0 = Overflow.m5 = Overflow.m10 = 1.0e38f;
            Overflow.m15 = 1.0e-4f;
            if (strcmp((const char *)UnsafeProbe,"worldoverflow") == 0) invVP = Overflow;
            else PreviousVP = Overflow;
        }
        if (strcmp((const char *)UnsafeProbe,"nan") == 0) invVP.m0 = NAN;
        if (strcmp((const char *)UnsafeProbe,"inf") == 0) PreviousVP.m0 = INFINITY;
    }
    gX_I1 ReprojectionValid = gX_RendererGFX_TAA_MatrixFinite(curVP)
        && gX_RendererGFX_TAA_MatrixFinite(invVP) && gX_RendererGFX_TAA_MatrixFinite(PreviousVP);
    if (!ReprojectionValid)
    {
        invVP = gX_Matrix_Identity();
        PreviousVP = gX_Matrix_Identity();
    }

    // TAA resolve: read from composited output, blend with history
    //ai: history alpha is depth metadata, never a coverage weight for framebuffer blending.
    gX_Batch_Flush();
    gX_I1 prevBlendTAA = gX_RHI_IsEnabled(gX_RHI_BLEND);
    //ai: fullscreen color/depth-metadata writes must not test against stale private RT depth.
    gX_I1 prevDepthTAA = gX_RHI_IsEnabled(gX_RHI_DEPTH_TEST);
    //ai: fullscreen data writes have no meaningful front/back surface ownership.
    gX_I1 prevCullTAA = gX_RHI_IsEnabled(gX_RHI_CULL_FACE);
    gX_I1 prevDepthWriteTAA = false;
    gX_RHI_GetBooleanv(gX_RHI_DEPTH_WRITEMASK,&prevDepthWriteTAA);
    gX_RHI_Disable(gX_RHI_BLEND);
    gX_RHI_Disable(gX_RHI_DEPTH_TEST);
    gX_RHI_Disable(gX_RHI_CULL_FACE);
    gX_RHI_Depth_Write(0);
    gX_I1 taaAccepted = 0;
    gX_Drawing_BeginTexture(taaResolve->wrapper.rt);
        gX_Shader ts = gfx->taa.resolveShader.shader;
        gX_Drawing_BeginShader(ts);
        //opencode: bind uniforms AFTER BeginShader
        gX_Shader_SetValue_TextureSlot(ts, gfx->taa.colorMapLoc, taaSrc->texture, gX_GFX_TEXUNIT_COLOR);
        gX_Shader_SetValue_TextureSlot(ts, gfx->taa.depthMapLoc, gfx->bloom.hdrScene.wrapper.rt.depth, gX_GFX_TEXUNIT_DEPTH);
        gX_Shader_SetValue_TextureSlot(ts, gfx->taa.historyMapLoc, taaHistory->wrapper.rt.texture, gX_GFX_TEXUNIT_AUX);
        gX_Shader_SetValue_Int(ts, gfx->taa.reprojectionValidLoc, (gX_I32)ReprojectionValid);
        gX_Shader_SetValue_Matrix(ts, gfx->taa.prevVPLoc, PreviousVP);
        gX_Shader_SetValue_Matrix(ts, gfx->taa.invVPLoc, invVP);
        gX_Shader_SetValue_V2(ts, gfx->taa.resolutionLoc, res);
        gX_Shader_SetValue_Float(ts, gfx->taa.blendFactorLoc, effectiveBlend);
        if (gfx->taa.staticBlendFactorLoc >= 0)
            gX_Shader_SetValue_Float(ts, gfx->taa.staticBlendFactorLoc,
                effectiveStatic);
        //opencode: oracle spike (Paper 1) - GX_T_ORACLE=1 turns the EMA into
        //   a running average (weight 1-1/N): static scenes must converge
        //   pixel-stable (variance -> 0). Jitter keeps running (Halton), so
        //   this accumulates genuinely varying samples, not identical
        //   frames. History starts empty at launch; enable from launch.
        {
            const gX_I8 *oracle = getenv("GX_T_ORACLE");
            if (oracle && oracle[0] != '0') {
                gX_F32 n = (gX_F32)gX_RendererGFX_TemporalHistory_FrameIndex(&gfx->taa.temporal) + 1.0f;
                if (n < 1.0f) n = 1.0f;
                gX_Shader_SetValue_Float(ts, gfx->taa.blendFactorLoc,
                    1.0f - 1.0f / n);
                //opencode: oracle (Paper 1) - clamp bypass rides the same
                //   hook: production TAA (hook off) keeps clamping.
                if (gfx->taa.oracleAccumLoc >= 0)
                    gX_Shader_SetValue_Int(ts, gfx->taa.oracleAccumLoc, 1);
                static gX_I1 oracleLogged = 0;
                if (!oracleLogged) { oracleLogged = 1;
                    gX_TraceLog(gX_LOG_NOTICE, "ORACLE spike active: running-average resolve"); }
            } else if (gfx->taa.oracleAccumLoc >= 0) {
                gX_Shader_SetValue_Int(ts, gfx->taa.oracleAccumLoc, 0);
            }
        }
        gX_Shader_SetValue_V2(ts, gfx->taa.jitterLoc, gfx->taa.jitter);
        gX_Shader_SetValue_V2(ts, gfx->taa.prevJitterLoc, gfx->taa.prevJitter);
        //ai: default resolve output is unchanged; native probes inspect actual consumer coordinates.
        const gX_I8 *hybridDebug = getenv("GX_TAA_REPROJECTION_DEBUG");
        const gX_I8 *hybridDebugFrame = getenv("GX_TAA_REPROJECTION_DEBUG_FRAME");
        gX_I1 debugFrameActive = !hybridDebugFrame
            || maindata.frameCount == (gX_U64)strtoull(hybridDebugFrame,NULL,10);
        gX_Shader_SetValue_Int(ts,gfx->taa.hybridReprojectionDebugLoc,
            hybridDebug && debugFrameActive ? atoi(hybridDebug) : 0);
        //ai: pin the consumer's jitter phase in retained analytic reprojection probes.
        const gX_I8 *reprojectionTrace = getenv("GX_T_VELOCITY_TRACE");
        if (reprojectionTrace && maindata.frameCount == (gX_U64)strtoull(reprojectionTrace,NULL,10))
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "TAA_REPROJECTION_TRACE jitter=(%.9g,%.9g) prevJitter=(%.9g,%.9g)",
                gfx->taa.jitter.x,gfx->taa.jitter.y,gfx->taa.prevJitter.x,gfx->taa.prevJitter.y);
        //opencode: v0.1.38 — motion vectors from the dedicated buffer when it
        //   rendered this frame; the depth-reconstruction fallback stays.
        //opencode: velocity-path probe (GX_T_NOVELOCITY=1 forces the
        //   depth-reconstruction fallback; the velocity pass re-sets
        //   hasPrevVP every draw, so the hook must live here, not in Update).
        gX_I1 noVelocity = (getenv("GX_T_NOVELOCITY") != NULL
            && getenv("GX_T_NOVELOCITY")[0] != '0');
        gX_I1 velocityCurrent = gX_RendererGFX_Velocity_Current(
            &gfx->velocity, maindata.frameCount);
        if (getenv("GX_T_VELOCITY_ADMIT_TRACE"))
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "TAA_VELOCITY: frame=%llu admitted=%d written=%llu "
                "hasPrev=%d loaded=%d",
                (unsigned long long)maindata.frameCount,
                (gX_I32)velocityCurrent,
                (unsigned long long)gfx->velocity.writtenFrame,
                (gX_I32)gfx->velocity.hasPrevVP,
                (gX_I32)gfx->velocity.map.wrapper.loadingState.loaded);
        if (velocityCurrent) {
            if (gfx->taa.velocityMapLoc >= 0)
                gX_Shader_SetValue_TextureSlot(ts, gfx->taa.velocityMapLoc,
                    gfx->velocity.map.wrapper.rt.texture, gX_GFX_TEXUNIT_VELOCITY);
            if (gfx->taa.hasVelocityLoc >= 0)
                gX_Shader_SetValue_Int(ts, gfx->taa.hasVelocityLoc, noVelocity ? 2 : 1);
        } else if (gfx->taa.hasVelocityLoc >= 0) {
            gX_Shader_SetValue_Int(ts, gfx->taa.hasVelocityLoc, 0);
        }
        //ai: retain sampler/FBO identity to distinguish history sampling from an analytic rejection error.
        if (reprojectionTrace && maindata.frameCount == (gX_U64)strtoull(reprojectionTrace,NULL,10))
        {
            gX_I32 historyUnit = -1;
            gX_I32 historyBinding = 0;
            gX_RHI_GetUniformiv(ts.id,gfx->taa.historyMapLoc,1,&historyUnit);
            gX_RHI_InvalidateCaches();
            gX_RHI_ActiveTexture(gX_RHI_TEXTURE0 + gX_GFX_TEXUNIT_AUX);
            gX_RHI_GetIntegerv(gX_RHI_TEXTURE_BINDING_2D,&historyBinding);
            gX_RHI_ActiveTexture(gX_RHI_TEXTURE0);
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "TAA_REPROJECTION_TRACE history read=%u write=%u unit=%d bound=%d reset=%d attachment=(%u,%u)",
                taaHistory->wrapper.rt.texture.id,taaResolve->wrapper.rt.texture.id,
                historyUnit,historyBinding,(gX_I32)historyReset,
                gX_RHI_FBO_ColorName(taaHistory->wrapper.rt.id),
                gX_RHI_FBO_ColorName(taaResolve->wrapper.rt.id));
        }
        //ai: isolate pending setup errors from the immediate fullscreen draw in retained probes.
        if (reprojectionTrace && maindata.frameCount == (gX_U64)strtoull(reprojectionTrace,NULL,10))
            gX_TraceLog_GFX(gX_LOG_NOTICE,"TAA_REPROJECTION_TRACE before draw error=0x%x",gX_RHI_GetError());
#ifndef GX_LEAN_RELEASE
        {
            gX_I1 taaForceReject = s_taaSecondViewReject;
            const gX_I8 *taaRejectHook = getenv("GX_T_TAA_DRAW_REJECT");
            if (taaRejectHook && taaRejectHook[0]
                && maindata.frameCount == (gX_U64)strtoull(
                    (const char *)taaRejectHook, NULL, 10))
                taaForceReject = 1;
            if (taaForceReject) gX_Drawing_RejectNextScreenQuad();
        }
#endif
        taaAccepted = gX_Drawing_DrawScreenQuad(0, 0,
            (gX_F32)maindata.renderWidth, (gX_F32)maindata.renderHeight);
        if (reprojectionTrace && maindata.frameCount == (gX_U64)strtoull(reprojectionTrace,NULL,10))
            gX_TraceLog_GFX(gX_LOG_NOTICE,"TAA_REPROJECTION_TRACE after draw error=0x%x",gX_RHI_GetError());
        //ai: compare the immediate resolve output with the later inspector, before any history copies.
        if (reprojectionTrace && maindata.frameCount == (gX_U64)strtoull(reprojectionTrace,NULL,10))
        {
            gX_I32 debugValue = -1;
            gX_I32 actualProgram = 0;
            gX_F32 sample[4] = {0};
            gX_RHI_GetUniformiv(ts.id,gfx->taa.hybridReprojectionDebugLoc,1,&debugValue);
            gX_RHI_GetIntegerv(gX_RHI_CURRENT_PROGRAM,&actualProgram);
            if (!gX_RHI_ReadPixelsChecked(taaResolve->wrapper.rt.id, 1,
                    maindata.renderWidth/2, maindata.renderHeight/2,
                    1, 1, gX_RHI_RGBA, gX_RHI_FLOAT, sample)) {
                sample[0] = sample[1] = sample[2] = sample[3] = 0;
            }
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "TAA_REPROJECTION_TRACE immediate debug=%d loc=%d program=%u actual=%d fbo=%u depth=%d stencil=%d scissor=%d center=(%.9g,%.9g,%.9g,%.9g)",
                debugValue,gfx->taa.hybridReprojectionDebugLoc,ts.id,actualProgram,
                gX_RHI_GetDrawFBOResolved(),(gX_I32)gX_RHI_IsEnabled(gX_RHI_DEPTH_TEST),
                (gX_I32)gX_RHI_IsEnabled(gX_RHI_STENCIL_TEST),(gX_I32)gX_RHI_IsEnabled(gX_RHI_SCISSOR_TEST),
                sample[0],sample[1],sample[2],sample[3]);
        }
        gX_Drawing_EndShader();
    gX_Drawing_EndTexture();

    if (!taaAccepted)
    {
        //ai: P1-6 — a rejected resolve has not written taaResolve. Do not
        //    copy beauty/history, advance parity/index or move the stamp.
        if (prevBlendTAA) gX_RHI_Enable(gX_RHI_BLEND);
        if (prevDepthTAA) gX_RHI_Enable(gX_RHI_DEPTH_TEST);
        if (prevCullTAA) gX_RHI_Enable(gX_RHI_CULL_FACE);
        gX_RHI_Depth_Write(prevDepthWriteTAA);
        gX_RendererGFX_TemporalHistory_RejectPass(&gfx->taa.temporal);
        TAA_TraceResolve(gfx, 0,
            s_taaSecondViewReject ? "second_view" : "draw");
        GX_PROFILE_ZONE_END("gfx:taa");
        return;
    }

    // Copy TAA resolve result to composited output AND to history buffer (defensively disable blend)
    gX_RHI_Disable(gX_RHI_BLEND);
    //ai: the beauty copy follows the actual presented target extent; a
    //    smaller caller RT must not crop and a larger one must not receive a
    //    partial image. The private history copy stays at resolve extent.
    gX_F32 copyW = taaSrc->texture.width > 0
        ? (gX_F32)taaSrc->texture.width : res.x;
    gX_F32 copyH = taaSrc->texture.height > 0
        ? (gX_F32)taaSrc->texture.height : res.y;
    //ai: the resolve alpha carries private depth metadata; preserve the
    //    presented target's alpha (scene mask/coverage) on the beauty copy.
    gX_I32 savedColorMask[4];
    gX_RHI_GetIntegerv(gX_RHI_COLOR_WRITEMASK, savedColorMask);
    gX_RHI_Color_Mask(1, 1, 1, 0);
    // First copy to output
    gX_Drawing_BeginTexture(*taaSrc);
        gX_Texture_Draw(taaResolve->wrapper.rt.texture, (gX_Texture_Draw_Params){
            .dst = (gX_Rectangle){0, 0, copyW, copyH},
            .tint = gX_WHITE,
            .scale = {1, 1}
        });
    gX_Drawing_EndTexture();
    gX_RHI_Color_Mask(savedColorMask[0] != 0, savedColorMask[1] != 0,
        savedColorMask[2] != 0, savedColorMask[3] != 0);
    // Then copy to history for next frame
    if (taaResolve != &gfx->taa.historyMap) {
        gX_Drawing_BeginTexture(gfx->taa.historyMap.wrapper.rt);
            gX_Texture_Draw(taaResolve->wrapper.rt.texture, (gX_Texture_Draw_Params){
                .dst = (gX_Rectangle){0, 0, res.x, res.y},
                .tint = gX_WHITE,
                .scale = {1, 1}
            });
        gX_Drawing_EndTexture();
    }
    //ai: the resolve above already wrote taaSrc, which is the actual presented
    //    target (the caller RT when one was supplied, the canvas otherwise).
    //    A second canvas copy overwrites unrelated compositor content.
    if (prevBlendTAA) gX_RHI_Enable(gX_RHI_BLEND);
    if (prevDepthTAA) gX_RHI_Enable(gX_RHI_DEPTH_TEST);
    if (prevCullTAA) gX_RHI_Enable(gX_RHI_CULL_FACE);
    gX_RHI_Depth_Write(prevDepthWriteTAA);

    gX_RendererGFX_TemporalHistory_CommitPass(&gfx->taa.temporal);
    gfx->taa.lastResolveFrame = maindata.frameCount;
    TAA_TraceResolve(gfx, 1, "commit");

#ifndef GX_LEAN_RELEASE
    {
        //ai: P1-6 — exercise a second view in the same frame. Its rejection
        //    invalidates the first view's just-committed history, so the
        //    shared frame stamp cannot authorize the failed view.
        const gX_I8 *secondView = getenv("GX_T_TAA_SECOND_VIEW_REJECT");
        if (!s_taaSecondViewReject && secondView && secondView[0]
            && maindata.frameCount == (gX_U64)strtoull(
                (const char *)secondView, NULL, 10)) {
            s_taaSecondViewReject = 1;
            gX_RendererGFX_TAA_Resolve(gfx);
            s_taaSecondViewReject = 0;
        }
    }
#endif

    //opencode: oracle spike (Paper 1) - per-10th-frame resolveMap float
    //   readback: mean abs update magnitude vs the previous snapshot.
    //   Gated on GX_T_ORACLE or GX_T_TAASTATS (stats without the weight
    //   override, for EMA-vs-oracle series contrast). Default runs pay
    //   nothing; the pipeline stall is accepted (correctness instrument).
    {
        const gX_I8 *oracleStats = getenv("GX_T_ORACLE");
        const gX_I8 *taaStats = getenv("GX_T_TAASTATS");
        if (((oracleStats && oracleStats[0] != '0') || (taaStats && taaStats[0] != '0'))
            && (maindata.frameCount % 10) == 0 && maindata.frameCount > 0) {
            static gX_F32 *prevSnap = NULL;
            static gX_U64 prevCount = 0;
             gX_U64 pxCount = (gX_U64)taaResolve->wrapper.rt.texture.width
                 * (gX_U64)taaResolve->wrapper.rt.texture.height;
            if (prevCount != pxCount) {
                free(prevSnap);
                prevSnap = (gX_F32 *)calloc((size_t)(pxCount * 4), sizeof(gX_F32));
                prevCount = prevSnap ? pxCount : 0;
            }
            if (prevSnap) {
                gX_F32 *pixels = (gX_F32 *)malloc((size_t)(pxCount * 4 * sizeof(gX_F32)));
                if (pixels) {
                    if (gX_RHI_ReadPixelsChecked(
                            taaResolve->wrapper.rt.id, 1, 0, 0,
                            taaResolve->wrapper.rt.texture.width,
                            taaResolve->wrapper.rt.texture.height,
                            GL_RGBA, GL_FLOAT, pixels)) {
                    gX_F64 acc = 0.0;
                    gX_F64 meanAcc = 0.0;
                    for (gX_U64 i = 0; i < pxCount * 4; i++)
                        acc += fabs((gX_F64)pixels[i] - (gX_F64)prevSnap[i]);
                    //opencode: oracle (Paper 1) - resolveMap RGB mean per
                    //   snapshot: drift-down = per-frame leak, rise-to-low-
                    //   limit = biased mixing. RGB only (alpha = roughness).
                    for (gX_U64 i = 0; i < pxCount; i++)
                        meanAcc += (gX_F64)pixels[i * 4]
                            + (gX_F64)pixels[i * 4 + 1]
                            + (gX_F64)pixels[i * 4 + 2];
                    meanAcc /= (gX_F64)(pxCount * 3);
                    //opencode: oracle (Paper 1) - historyMap RGB mean, read at
                    //   ENTRY (as the shader samples it). NOTE: an end-of-pass
                    //   read aliases the just-written copy (tautological);
                    //   entry-vs-prior-resolve is the genuine roundtrip check.
                    gX_F64 histMean = -1.0;
                    if (s_snapN == pxCount && s_snapHist) {
                        gX_F64 hAcc = 0.0;
                        for (gX_U64 i = 0; i < pxCount; i++)
                            hAcc += (gX_F64)s_snapHist[i * 4]
                                + (gX_F64)s_snapHist[i * 4 + 1]
                                + (gX_F64)s_snapHist[i * 4 + 2];
                        histMean = hAcc / (gX_F64)(pxCount * 3);
                    }
                    //opencode: oracle (Paper 1) - convex-hull membership per
                    //   pixel: output must lie in [min(c,h), max(c,h)] + F16
                    //   slack, for ANY weight in [0,1], ANY path (rejects
                    //   output current = inside hull). Violations = the mix
                    //   did not execute as written. Weight-free, robust.
                    gX_U64 hullViol = 0;
                    gX_F64 hullDevSum = 0.0;
                    if (s_snapN == pxCount && s_snapIn && s_snapHist) {
                        for (gX_U64 i = 0; i < pxCount; i++) {
                            for (gX_U64 ch = 0; ch < 3; ch++) {
                                gX_F64 c = (gX_F64)s_snapIn[i * 4 + ch];
                                gX_F64 h = (gX_F64)s_snapHist[i * 4 + ch];
                                gX_F64 o = (gX_F64)pixels[i * 4 + ch];
                                gX_F64 lo = c < h ? c : h;
                                gX_F64 hi = c > h ? c : h;
                                gX_F64 slack = 0.001 * (1.0 + (hi > lo ? hi : lo));
                                if (o < lo - slack || o > hi + slack) {
                                    hullViol++;
                                    hullDevSum += (o < lo) ? (lo - o) : (o - hi);
                                }
                            }
                        }
                    }
                    gX_TraceLog(gX_LOG_NOTICE, "ORACLESTATS f=%llu updatemag=%.6f rgbmean=%.6f inputmean=%.6f histmean=%.6f hullviol=%.6f hulldev=%.6f",
                        (unsigned long long)maindata.frameCount,
                        acc / (gX_F64)(pxCount * 4), meanAcc, s_oracleInputMean, histMean,
                        (gX_F64)hullViol / (gX_F64)(pxCount * 3),
                        hullViol ? hullDevSum / (gX_F64)hullViol : 0.0);
                    memcpy(prevSnap, pixels, (size_t)(pxCount * 4 * sizeof(gX_F32)));
                    }
                    free(pixels);
                }
            }
        }
    }

    GX_PROFILE_ZONE_END("gfx:taa");
}

gX_I0 gX_RendererGFX_TAA_CacheLocs(gX_RendererGFX *gfx)
{
    if (!gfx->taa.locsCached && gfx->taa.resolveShader.loaded)
    {
        gX_Shader ts = gfx->taa.resolveShader.shader;
        gfx->taa.colorMapLoc    = gX_Shader_GetLocation(ts, "colorMap");
        gfx->taa.depthMapLoc    = gX_Shader_GetLocation(ts, "depthMap");
        gfx->taa.historyMapLoc  = gX_Shader_GetLocation(ts, "historyMap");
        gfx->taa.prevVPLoc      = gX_Shader_GetLocation(ts, "prevVP");
        gfx->taa.invVPLoc       = gX_Shader_GetLocation(ts, "invVP");
        gfx->taa.reprojectionValidLoc = gX_Shader_GetLocation(ts, "reprojectionValid");
        gfx->taa.resolutionLoc  = gX_Shader_GetLocation(ts, "resolution");
        gfx->taa.blendFactorLoc = gX_Shader_GetLocation(ts, "blendFactor");
        gfx->taa.staticBlendFactorLoc = gX_Shader_GetLocation(ts, "staticBlendFactor");
        gfx->taa.jitterLoc      = gX_Shader_GetLocation(ts, "jitter");
        gfx->taa.prevJitterLoc  = gX_Shader_GetLocation(ts, "prevJitter");
        gfx->taa.velocityMapLoc = gX_Shader_GetLocation(ts, "velocityMap");
        gfx->taa.hasVelocityLoc = gX_Shader_GetLocation(ts, "hasVelocityBuffer");
        gfx->taa.oracleAccumLoc = gX_Shader_GetLocation(ts, "oracleAccum");
        gfx->taa.locsCached = true;
    }
}
