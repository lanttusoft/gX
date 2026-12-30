/**********************************************************************************************
*
*   [gX: src/renderer/gfx/bloom.c]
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


//opencode: bloom post-process pipeline — extract bright, blur H+V, composite with HDR scene
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdio.h>
#include "../../rhi/rhi_fbo.h"
#include "../../rhi/rhi_gl.h"
//opencode: hunt - implicit-decl sweep (raw glReadPixels needs GL decls)

#include "../gfx.h"
#include "bloom.h"
#include "display_router.h"
#include "features.h"
#include "fullscreen_pass.h"
#include "../renderer.h"

#include "../../wrappers/wrappers.h"

#include "../../main.h"
#include "../../camera.h"

//ai: GX-I349 — cache launch-time display and bloom env hooks once.
typedef struct BloomEnv
{
    gX_I1 ready;
    gX_I1 noAe;
    gX_I1 tonemapTrace;
#ifndef GX_LEAN_RELEASE
    gX_I1 displayDrawReject;
    gX_I1 displayGlFail;
#endif
    gX_I1 displayPassTrace;
    gX_I1 displayRouteTrace;
    gX_I1 composeAdd;
    gX_I1 composeFailSet;
    gX_I1 composeTrace;
    gX_I1 ditherAnimate;
    gX_I32 tonemapOp;
    gX_I32 ditherMode;
    gX_U64 composeFailFrame;
    gX_F32 ditherSeed;
    gX_F32 ditherStrength;
} BloomEnv;

static BloomEnv bloomEnv;

static const BloomEnv *Bloom_Env(void)
{
    BloomEnv *env = &bloomEnv;
    if (env->ready) return env;
    const gX_I8 *hook = getenv("GX_NO_AE");
    env->noAe = (hook && hook[0] == '1') ? 1 : 0;
    hook = getenv("GX_TONEMAP_OP");
    env->tonemapOp = 0;
    if (hook && hook[0])
    {
        if (strcmp((const char *)hook, "aces") == 0)
            env->tonemapOp = 1;
        else if (strcmp((const char *)hook, "agx") == 0)
            env->tonemapOp = 2;
    }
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
    env->tonemapTrace = getenv("GX_TONEMAP_TRACE") != NULL;
#ifndef GX_LEAN_RELEASE
    env->displayDrawReject = getenv("GX_T_DISPLAY_DRAW_REJECT") != NULL;
    env->displayGlFail = getenv("GX_T_DISPLAY_GL_FAIL") != NULL;
#endif
    env->displayPassTrace = getenv("GX_T_DISPLAY_PASS_TRACE") != NULL;
    env->displayRouteTrace = getenv("GX_T_DISPLAY_ROUTE_TRACE") != NULL;
    hook = getenv("GX_T_BLOOM_COMPOSE_ADD");
    env->composeAdd = (hook && hook[0] == '1') ? 1 : 0;
    hook = getenv("GX_T_BLOOM_COMPOSE_FAIL_FRAME");
    if (hook && hook[0])
    {
        env->composeFailSet = 1;
        env->composeFailFrame = (gX_U64)strtoull(
            (const char *)hook, NULL, 10);
    }
    env->composeTrace = getenv("GX_T_BLOOM_COMPOSE_TRACE") != NULL;
    env->ready = 1;
    return env;
}

//ai: bloom consumes the SSR-resolved linear scene when HDR SSR is active;
//   otherwise the direct HDR scene is unchanged.
static gX_Texture Bloom_SceneTexture(gX_RendererGFX *gfx) {
    if (gX_RendererGFX_Feature_SsrHdrEnabled(gfx))
        return gfx->bloom.ssrScene.wrapper.rt.texture;
    return gfx->bloom.hdrScene.wrapper.rt.texture;
}

//ai: GX-I112 C2c — scene-derived optical effects that must composite into the
//    linear image before display. Lens flare is a declared display-domain
//    overlay and is deliberately excluded.
static gX_I1 Bloom_HdrEffectsActive(gX_RendererGFX *gfx) {
    if (gfx->state.ENABLE_RAW_OUTPUT) return 0;
    return (gfx->state.ENABLE_DIFFRACTION || gfx->state.ENABLE_GODRAYS) ? 1 : 0;
}

#include "../../common/log.h"
#include "../../common/macros.h"
#include "../../common/profiler.h"


#include "../../gxmath/matrix.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_matrix.h"
#include "../../rhi/rhi_state.h"
#include "../../rhi/batch.h"

//opencode: v0.3-M1 — auto exposure. Renders a 64x64 luminance downsample of
//   the HDR scene, readbacks every 10th frame (~16KB), log-averages,
//   Krawczyk key estimation and asymmetric temporal adaptation.
static gX_I0 Bloom_AutoExposure_Update(gX_RendererGFX *gfx)
{
    if (Bloom_Env()->noAe)
    {
        gfx->bloom.meterValid = 0;
        return;
    }
    if (!gfx->bloom.autoExposure) return;
    //ai: Raw is a manual-exposure diagnostic path; do not adapt it.
    if (gfx->state.ENABLE_RAW_OUTPUT) { gfx->bloom.meterValid = 0; return; }
    //ai: exposure is display-owned, so meter whenever a valid HDR scene exists
    //    instead of only while bloom is enabled. An LDR scene has no input.
    if (!gfx->bloom.hdrScene.wrapper.loadingState.loaded
        || !gfx->bloom.luminanceRT.wrapper.loadingState.loaded
        || !gfx->bloom.luminanceShader.loaded
        || gfx->bloom.luminanceShader.shader.id == 0
        || gfx->bloom.luminanceShader.shader.id == gX_RHI_Shader_GetDefault()) {
        gfx->bloom.meterValid = 0;
        return;
    }

    gX_U32 lumW = gfx->bloom.luminanceRT.wrapper.width;
    gX_U32 lumH = gfx->bloom.luminanceRT.wrapper.height;

    // 1. downsample pass — HDR scene -> luminance RT
    if (gfx->bloom.luminanceShader.locsStale)
        gfx->bloom.luminanceInputLoc = -1;
    if (gfx->bloom.luminanceInputLoc < 0) {
        gfx->bloom.luminanceInputLoc = gX_RHI_GetUniformLocation(
            gfx->bloom.luminanceShader.shader.id, "sceneTex");
        gfx->bloom.luminanceShader.locsStale = false;
    }
    gX_I1 meterAccepted = 0;
    gX_Drawing_BeginTexture(gfx->bloom.luminanceRT.wrapper.rt);
        gX_Drawing_BeginShader(gfx->bloom.luminanceShader.shader);
            gX_RHI_Tex_BindOnUnit(Bloom_SceneTexture(gfx).id, gX_GFX_TEXUNIT_SCENE);
            if (gfx->bloom.luminanceInputLoc >= 0)
                gX_RHI_UniformInt(gfx->bloom.luminanceInputLoc, gX_GFX_TEXUNIT_SCENE);
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            meterAccepted = gX_Drawing_DrawScreenQuad(0, 0,
                (gX_F32)lumW, (gX_F32)lumH)
                && gX_RHI_GetError() == gX_RHI_NO_ERROR;
        gX_Drawing_EndShader();
    gX_Drawing_EndTexture();
    if (!meterAccepted) {
        gfx->bloom.meterValid = 0;
        return;
    }

    // 2. cadenced readback + adaptation
    gfx->bloom.luminanceFrame++;
    //opencode: v0.3.5-polish - readback every 4 frames (was 10): the stale
    //   window made exposure visibly lag scene changes
    if ((gfx->bloom.luminanceFrame % 4) != 0) return;

    static float pixels[64 * 64 * 4];
    gX_I1 meterRead = gX_RHI_ReadPixelsChecked(
        gfx->bloom.luminanceRT.wrapper.rt.id, 1, 0, 0, lumW, lumH,
        GL_RGBA, GL_FLOAT, pixels);
    if (!meterRead) {
        gfx->bloom.meterValid = 0;
        return;
    }

    //opencode: v0.3.6 - specular-trimmed log-average: isolated bright
    //   highlights dominated the 64x64 average and pulsed exposure; samples
    //   above 6x the linear mean are clamped before the log domain
    double linSum = 0.0;
    gX_U32 nPix = lumW * lumH;
    for (gX_U32 i = 0; i < nPix; i++)
        linSum += pixels[i * 4 + 0];
    double linMean = linSum / (double)nPix;
    double specCap = fmax(linMean * 6.0, 0.02);
    double logSum = 0.0;
    for (gX_U32 i = 0; i < nPix; i++) {
        float l = pixels[i * 4 + 0];
        if ((double)l > specCap) l = (float)specCap;
        logSum += log2((double)l + 1e-4);
    }
    gfx->bloom.luminanceAvg = (gX_F32)exp2(logSum / (double)nPix);
    //ai: a non-finite meter is not evidence; keep the manual fallback.
    if (!isfinite(gfx->bloom.luminanceAvg)
        || gfx->bloom.luminanceAvg < 0.0f) {
        gfx->bloom.meterValid = 0;
        return;
    }
    gfx->bloom.meterValid = 1;

    // Krawczyk key from measured average
    float key = 1.03f - 2.0f / (2.0f + log2f(gfx->bloom.luminanceAvg + 1.0f));
    float target = key / fmaxf(gfx->bloom.luminanceAvg, 1e-4f);
    target *= gfx->bloom.exposureCompensation;
    target = fminf(fmaxf(target, gfx->bloom.exposureMin), gfx->bloom.exposureMax);

    // asymmetric temporal adaptation: adapt fast toward bright, slow toward dark
    float rate = (target < gfx->bloom.adaptedExposure) ? 1.5f : 0.6f;
    gfx->bloom.adaptedExposure += (target - gfx->bloom.adaptedExposure)
                                  * fminf(fmaxf(rate * (float)gX_FrameTime_Get(), 0.0f), 1.0f);
}

//ai: display exposure has one owner. `exposure` is the authored/manual value,
//    `adaptedExposure` is metered, and Raw always uses the manual value so a
//    bloom-on→off or raw session cannot inherit a frozen adapted number.
gX_F32 gX_RendererGFX_Bloom_EffectiveExposure(gX_RendererGFX *gfx)
{
    if (!gfx) return 1.0f;
    gX_I1 useAdapted = !gfx->state.ENABLE_RAW_OUTPUT
        && gfx->bloom.autoExposure && gfx->bloom.meterValid;
    gX_F32 exposure = useAdapted
        ? gfx->bloom.adaptedExposure : gfx->bloom.exposure;
    //ai: the Reinhard denominator is undefined at exposure -1, and authored
    //    schema/API values are not trusted to be finite or nonnegative.
    if (!isfinite(exposure) || exposure < 0.0f) exposure = 1.0f;
    if (exposure > 64.0f) exposure = 64.0f;
    return exposure;
}

//opencode: one-shot float readback distinguishes non-finite composite inputs
//   from black pixels introduced by the composite shader itself.
static gX_I0 Bloom_DumpCompositeRTStats(const gX_I8 *name, gX_RenderTexture *rt)
{
    gX_U64 pixelCount = (gX_U64)rt->texture.width * (gX_U64)rt->texture.height;
    gX_F32 *pixels = (gX_F32 *)malloc((size_t)(pixelCount * 4 * sizeof(gX_F32)));
    if (!pixels) {
        gX_TraceLog_GFX(gX_LOG_ERROR, "COMPOSITE_TEX_STATS %s allocation failed", name);
        return;
    }
    if (!gX_RHI_ReadPixelsChecked(rt->id, 1, 0, 0,
            rt->texture.width, rt->texture.height,
            GL_RGBA, GL_FLOAT, pixels)) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "COMPOSITE_TEX_STATS %s readback rejected", name);
        free(pixels);
        return;
    }
    gX_U64 nonFinite = 0;
    gX_F32 minValue = 1e30f, maxValue = -1e30f;
    gX_F64 sumValue = 0.0;
    gX_U64 finiteCount = 0;
    for (gX_U64 i = 0; i < pixelCount * 4; i++) {
        if (!isfinite(pixels[i])) {
            nonFinite++;
            continue;
        }
        //opencode: oracle (Paper 1) - HDR mean: unbiasedness must be judged
        //   in linear space (LDR captures clip estimator spikes).
        sumValue += (gX_F64)pixels[i];
        finiteCount++;
        minValue = fminf(minValue, pixels[i]);
        maxValue = fmaxf(maxValue, pixels[i]);
    }
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "COMPOSITE_TEX_STATS %s pixels=%llu finite=[%.6f,%.6f] mean=%.6f nonfinite=%llu",
        name, (unsigned long long)pixelCount, minValue, maxValue,
        finiteCount ? sumValue / (gX_F64)finiteCount : 0.0,
        (unsigned long long)nonFinite);
    //opencode: NaN hunt - spatial locator: 16x10 grid histogram so a few
    //   hundred non-finites can be attributed to scene regions (silhouette
    //   edges? sky? specific models?) instead of just counted.
    if (nonFinite > 0) {
        gX_U64 grid[10][16] = {{0}};
        gX_I32 w = rt->texture.width, h = rt->texture.height;
        for (gX_I32 y = 0; y < h; y++) {
            for (gX_I32 x = 0; x < w; x++) {
                gX_U64 i = ((gX_U64)y * (gX_U64)w + (gX_U64)x) * 4;
                if (!isfinite(pixels[i]) || !isfinite(pixels[i+1])
                    || !isfinite(pixels[i+2]) || !isfinite(pixels[i+3]))
                    grid[(y * 10) / h][(x * 16) / w]++;
            }
        }
        for (gX_I32 gy = 0; gy < 10; gy++)
            for (gX_I32 gx = 0; gx < 16; gx++)
                if (grid[gy][gx] > 0)
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "COMPOSITE_TEX_STATS %s nan-cell x[%d-%d] y[%d-%d] n=%llu",
                        name, gx, gx, gy, gy,
                        (unsigned long long)grid[gy][gx]);
        //opencode: NaN hunt - first bad pixel forensics: channel pattern
        //   (rgb-only = shading add like specular/rim; alpha too = vertex
        //   stage) + depth at the same location (NaN depth = geometry
        //   stage, finite depth = shading stage). Depth read from the RT's
        //   own depth attachment when present.
        for (gX_U64 i = 0; i < pixelCount * 4; i += 4) {
            if (!isfinite(pixels[i]) || !isfinite(pixels[i+1])
                || !isfinite(pixels[i+2]) || !isfinite(pixels[i+3])) {
                gX_U64 px = (i / 4);
                gX_I32 px_x = (gX_I32)(px % (gX_U64)w);
                gX_I32 px_y = (gX_I32)(px / (gX_U64)w);
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "COMPOSITE_TEX_STATS %s first-bad xy=(%d,%d) bits=%08x%08x%08x%08x",
                    name, px_x, h - 1 - px_y,
                    (unsigned)((gX_U32 *)&pixels[i])[0],
                    (unsigned)((gX_U32 *)&pixels[i])[1],
                    (unsigned)((gX_U32 *)&pixels[i])[2],
                    (unsigned)((gX_U32 *)&pixels[i])[3]);
                break;
            }
        }
    }
    free(pixels);
}

//opencode: Step 3 — screen-shader prologue shared by all bloom passes (was
//   6 near-identical mvp-upload blocks). Upload AFTER BeginShader —
//   glUniform targets the current program.
static gX_I0 Bloom_BeginScreenShader(gX_Shader shader)
{
    gX_Drawing_BeginShader(shader);
    gX_Matrix mvp = gX_RHI_Matrix_GetProjection();
    gX_RHI_UniformMatrix(gX_RHI_GetUniformLocation(shader.id, "mvp"), 1, 1, &mvp.m0);
}
//opencode: Step 3 — one blur iteration (was 4 near-identical H/V blocks
//   differing only in dst/shader/src). Quad + res follow the DST size.
static gX_I1 Bloom_BlurPass(gX_RendererGFX *gfx, gX_RenderTexture *dstRT,
    gX_Shader shader, gX_Texture srcTex, gX_I32 inputLoc, gX_I32 resLoc,
    gX_I32 amountLoc)
{
    gX_F32 w = (gX_F32)dstRT->texture.width;
    gX_F32 h = (gX_F32)dstRT->texture.height;
    gX_RendererGFX_Fullscreen_Begin(*dstRT, shader);
        gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT | gX_RHI_DEPTH_BUFFER_BIT | gX_RHI_STENCIL_BUFFER_BIT);
        gX_Drawing_ClearBG((gX_Color){0,0,0,255});
        gX_Shader_SetValue_TextureSlot(shader, inputLoc, srcTex, 0);
        gX_RHI_Uniform_Vec2(resLoc, w, h);
        gX_RHI_Uniform_Float(amountLoc, gfx->bloom.blurAmount);
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        gX_I1 passAccepted = gX_Drawing_DrawScreenQuad(0, 0, w, h)
            && gX_RHI_GetError() == gX_RHI_NO_ERROR;
    gX_RendererGFX_Fullscreen_End();
    return passAccepted;
}

//ai: the loader may substitute the engine default program after a compile
//    failure. A display/compose pass must reject that placeholder rather than
//    treating a non-zero id as a working effect shader.
static gX_I1 Bloom_ShaderReady(const gX_RendererGFX_Shader *shader)
{
    return shader && shader->loaded && shader->shader.id != 0
        && shader->shader.id != gX_RHI_Shader_GetDefault();
}

//ai: GX-I169 — explicit ACES/AgX selection for controlled bloom probes.
static gX_I0 Bloom_TonemapOperators(gX_RendererGFX *gfx, gX_I1 *aces, gX_I1 *agx)
{
    *aces = gfx->state.ENABLE_ACES_TONEMAP;
    *agx = gfx->state.ENABLE_AGX_TONEMAP;
    gX_I32 op = Bloom_Env()->tonemapOp;
    if (op == 1)
    {
        *aces = 1;
        *agx = 0;
    }
    else if (op == 2)
    {
        *aces = 0;
        *agx = 1;
    }
}

//ai: one display-transform draw shared by the raster display pass and the
//    independent ray preview. It owns exposure, the filmic/Raw choice,
//    grading, transfer encode and dither; callers supply a linear HDR source
//    and a display-referred destination.
gX_I1 gX_RendererGFX_Display_Draw(gX_RendererGFX *gfx, gX_Texture source,
    gX_RenderTexture *destination)
{
    if (!gfx) return 0;
    gX_RenderTexture *displayTgt = destination;
    gX_I1 shaderReady = Bloom_ShaderReady(&gfx->bloom.tonemapShader);
    gX_Shader tonemapS = gfx->bloom.tonemapShader.shader;
    gX_I32 sceneLoc = shaderReady
        ? gX_RHI_GetUniformLocation(tonemapS.id, "sceneTex") : -1;
    gX_RendererGFX_DisplayRouter_AdmitResult admit = gX_RendererGFX_DisplayRouter_Admit(
        maindata.backendLoaded ? 1 : 0,
        source.id, source.id, source.width, source.height,
        displayTgt ? displayTgt->id : 0,
        displayTgt ? displayTgt->texture.id : 0,
        displayTgt ? displayTgt->texture.width : 0,
        displayTgt ? displayTgt->texture.height : 0,
        shaderReady ? 1 : 0, sceneLoc >= 0 ? 1 : 0);
    if (admit != GX_DISPLAY_ADMIT_OK) {
        switch (admit) {
            case GX_DISPLAY_ADMIT_NO_BACKEND:
                gX_TraceLog_GFX(gX_LOG_ERROR,
                    "DISPLAY: backend not loaded; scene not presented");
                break;
            case GX_DISPLAY_ADMIT_BAD_SHADER:
                gX_TraceLog_GFX(gX_LOG_ERROR,
                    "DISPLAY: tonemap shader unavailable; scene not display-transformed");
                break;
            case GX_DISPLAY_ADMIT_MISSING_UNIFORM:
                gX_TraceLog_GFX(gX_LOG_ERROR,
                    "DISPLAY: tonemap shader interface incomplete; scene not presented");
                break;
            default:
                gX_TraceLog_GFX(gX_LOG_ERROR,
                    "DISPLAY: invalid source/display target; scene not presented");
                break;
        }
        return 0;
    }

    gX_I1 raw = gfx->state.ENABLE_RAW_OUTPUT;
    gX_I1 aces, agx;
    Bloom_TonemapOperators(gfx, &aces, &agx);
    gX_F32 displayWidth = (gX_F32)displayTgt->texture.width;
    gX_F32 displayHeight = (gX_F32)displayTgt->texture.height;
    gX_I1 targetOk = 0;
    gX_I1 selectorOk = 0;
    gX_I1 stillBound = 0;
    gX_U32 glError = 0;
    gX_Drawing_BeginTexture(*displayTgt);
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        if (displayTgt->id != 0)
            gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);
        gX_I32 drawBuffer = 0;
        gX_RHI_GetIntegerv(gX_RHI_DRAW_BUFFER0, &drawBuffer);
        targetOk = gX_RHI_GetDrawFBOActual() == displayTgt->id ? 1 : 0;
        selectorOk = displayTgt->id == 0
            ? (drawBuffer == gX_RHI_BACK || drawBuffer == gX_RHI_FRONT
                || drawBuffer == gX_RHI_FRONT_AND_BACK)
            : (drawBuffer == gX_RHI_COLOR_ATTACHMENT0);
        Bloom_BeginScreenShader(tonemapS);
        gX_Shader_SetValue_TextureSlot(tonemapS, sceneLoc, source,
            gX_GFX_TEXUNIT_SCENE);
        gX_I32 loc = gX_RHI_GetUniformLocation(tonemapS.id, "exposure");
        if (loc >= 0) gX_RHI_Uniform_Float(loc,
            gX_RendererGFX_Bloom_EffectiveExposure(gfx));
        loc = gX_RHI_GetUniformLocation(tonemapS.id, "vignette");
        if (loc >= 0) gX_RHI_Uniform_Float(loc,
            raw ? 0.0f : gfx->bloom.vignette);
        loc = gX_RHI_GetUniformLocation(tonemapS.id, "saturation");
        if (loc >= 0) gX_RHI_Uniform_Float(loc,
            raw ? 1.0f : gfx->bloom.saturation);
        loc = gX_RHI_GetUniformLocation(tonemapS.id, "contrast");
        if (loc >= 0) gX_RHI_Uniform_Float(loc,
            raw ? 1.0f : gfx->bloom.contrast);
        loc = gX_RHI_GetUniformLocation(tonemapS.id, "enableACES");
        if (loc >= 0) gX_RHI_UniformInt(loc,
            (!raw && aces) ? 1 : 0);
        loc = gX_RHI_GetUniformLocation(tonemapS.id, "enableAgX");
        if (loc >= 0) gX_RHI_UniformInt(loc,
            (!raw && agx) ? 1 : 0);
        loc = gX_RHI_GetUniformLocation(tonemapS.id, "neutralDisplay");
        if (loc >= 0) gX_RHI_UniformInt(loc,
            (!raw && gfx->state.ENABLE_NEUTRAL_DISPLAY) ? 1 : 0);
        loc = gX_RHI_GetUniformLocation(tonemapS.id, "rawDisplay");
        if (loc >= 0) gX_RHI_UniformInt(loc, raw ? 1 : 0);
        loc = gX_RHI_GetUniformLocation(tonemapS.id, "enableGamma");
        if (loc >= 0) gX_RHI_UniformInt(loc,
            gfx->state.ENABLE_GAMMA_CORRECTION ? 1 : 0);

        {
            const BloomEnv *env = Bloom_Env();
            gX_I32 ditherMode = env->ditherMode;
            gX_F32 ditherSeed = env->ditherSeed;
            gX_F32 ditherStrength = env->ditherStrength;
            if (env->ditherAnimate)
                ditherSeed += (gX_F32)maindata.frameCount;
            if (ditherMode < 0) ditherMode = 0;
            if (ditherMode > 3) ditherMode = 3;
            if (ditherStrength < 0.0f) ditherStrength = 0.0f;
            if (ditherStrength > 4.0f) ditherStrength = 4.0f;
            //ai: one final dither owner. Palette wins when it is actually
            //    eligible; FXAA owns the final quantization when it will run;
            //    Raw never dithers.
            gX_I1 fxaaOwnsDither = !raw && gfx->state.ENABLE_FXAA
                && gfx->fxaaShader.loaded
                && gfx->sceneColorLDR.wrapper.loadingState.loaded;
            if (gX_RendererGFX_Feature_PaletteActive(gfx)
                || fxaaOwnsDither || raw)
                ditherMode = 0;
            loc = gX_RHI_GetUniformLocation(tonemapS.id, "ditherMode");
            if (loc >= 0) gX_RHI_UniformInt(loc, ditherMode);
            loc = gX_RHI_GetUniformLocation(tonemapS.id, "ditherSeed");
            if (loc >= 0) gX_RHI_Uniform_Float(loc, ditherSeed);
            loc = gX_RHI_GetUniformLocation(tonemapS.id, "ditherStrength");
            if (loc >= 0) gX_RHI_Uniform_Float(loc, ditherStrength);
        }

        if (Bloom_Env()->tonemapTrace)
        {
            gX_I32 signature = (raw ? 1 : 0)
                | (aces ? 2 : 0)
                | (agx ? 4 : 0)
                | (gfx->state.ENABLE_GAMMA_CORRECTION ? 8 : 0)
                | (gfx->state.ENABLE_NEUTRAL_DISPLAY ? 16 : 0);
            static gX_I32 tracedSignature = -1;
            if (signature != tracedSignature) {
                tracedSignature = signature;
                gX_TraceLog(gX_LOG_NOTICE,
                    "DISPLAY: raw=%d neutral=%d aces=%d agx=%d gamma=%d hdr=%u target=%u",
                    raw, gfx->state.ENABLE_NEUTRAL_DISPLAY,
                    aces, agx,
                    gfx->state.ENABLE_GAMMA_CORRECTION,
                    source.id, displayTgt->texture.id);
            }
        }

        gX_I1 accepted = 0;
        if (targetOk && selectorOk) {
#ifndef GX_LEAN_RELEASE
            if (Bloom_Env()->displayDrawReject)
                gX_Drawing_RejectNextScreenQuad();
#endif
            accepted = gX_Drawing_DrawScreenQuad(0, 0,
                displayWidth, displayHeight);
#ifndef GX_LEAN_RELEASE
            if (Bloom_Env()->displayGlFail)
                gX_RHI_DrawBuffer(0xFFFFFFFFu);
#endif
        }
        glError = gX_RHI_GetError();
        stillBound = gX_RHI_GetDrawFBOActual() == displayTgt->id ? 1 : 0;
        accepted = accepted && targetOk && selectorOk
            && stillBound && glError == gX_RHI_NO_ERROR;
        if (Bloom_Env()->displayPassTrace || !accepted)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "DISPLAY_DRAW: frame=%llu target=%u targetOk=%d "
                "selector=%d bound=%d gl=0x%x accepted=%d",
                (unsigned long long)maindata.frameCount,
                displayTgt->texture.id, targetOk, selectorOk, stillBound,
                glError, accepted);
        gX_Drawing_EndShader();
    gX_Drawing_EndTexture();
#ifndef GX_LEAN_RELEASE
    if (!accepted) {
        static gX_I1 loggedReject = 0;
        if (!loggedReject) {
            loggedReject = 1;
            gX_TraceLog_GFX(gX_LOG_ERROR,
                "DISPLAY: tonemap draw rejected; scene not presented");
        }
    }
#endif
    return accepted;
}

//opencode: SSGI fallback composite — bloom's shader normally adds the
//   accumulated GI, but SSGI must remain visible when bloom is disabled.
//ai: HDR compose + display transform. Bloom (and optional SSGI) are added in
//    linear HDR; gfx_tonemap then performs the one HDR→display boundary. The
//    old fused composite skipped tonemapping entirely when bloom was off.
gX_I0 gX_RendererGFX_Bloom_Draw(gX_RendererGFX *gfx)
{
    GX_PROFILE_ZONE_BEGIN("gfx:bloom");

    if (!gfx->common.sceneColorFresh) {
        static gX_I1 loggedInvalid = 0;
        if (!loggedInvalid) {
            loggedInvalid = 1;
            gX_TraceLog_GFX(gX_LOG_ERROR,
                "DISPLAY: scene color invalid; frame not presented");
        }
        GX_PROFILE_ZONE_END("gfx:bloom");
        return;
    }

    Bloom_AutoExposure_Update(gfx);

    //ai: no HDR target means the scene rendered directly to the LDR target.
    //    That is a legacy linear-UNORM pass-through: RGBA8 storage, exposure,
    //    tone and transfer are not applied. Present it only as that explicit
    //    route, never as encoded beauty or an HDR fallback.
    gX_I1 hdrLoaded = gfx->bloom.hdrScene.wrapper.loadingState.loaded
        && gfx->bloom.hdrScene.wrapper.rt.id != 0
        && gfx->bloom.hdrScene.wrapper.rt.texture.id != 0
        && gfx->bloom.hdrScene.wrapper.rt.texture.width > 0
        && gfx->bloom.hdrScene.wrapper.rt.texture.height > 0;
    gX_I1 ldrValid = gfx->sceneColorLDR.wrapper.loadingState.loaded
        && gfx->sceneColorLDR.wrapper.rt.id != 0
        && gfx->sceneColorLDR.wrapper.rt.texture.id != 0
        && gfx->sceneColorLDR.wrapper.rt.texture.width > 0
        && gfx->sceneColorLDR.wrapper.rt.texture.height > 0;
    gX_RendererGFX_DisplayRouter_ProducerResult producer = gX_RendererGFX_DisplayRouter_Producer(hdrLoaded, ldrValid);
    //ai: P1-5 — record the actual producer choice so the image gate can prove
    //    the LDR branch ran instead of inferring it from a sane frame.
    if (Bloom_Env()->displayRouteTrace)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "DISPLAY_ROUTE: hdr=%d ldr=%d producer=%d",
            (gX_I32)hdrLoaded, (gX_I32)ldrValid, (gX_I32)producer);
    if (producer == GX_DISPLAY_PRODUCER_LDR_UNENCODED) {
        gfx->common.hdrComposeTarget = NULL;
        gfx->common.hdrEffectsStaged = 0;
        gfx->common.displayTarget = &gfx->sceneColorLDR.wrapper.rt;
        gfx->common.displayFresh = 1;
        if (Bloom_Env()->tonemapTrace)
            gX_TraceLog(gX_LOG_NOTICE,
                "DISPLAY: LDR target=%u unencoded=1 exposure=0 transfer=0",
                gfx->sceneColorLDR.wrapper.rt.texture.id);
        GX_PROFILE_ZONE_END("gfx:bloom");
        return;
    }
    if (producer == GX_DISPLAY_PRODUCER_NONE) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "DISPLAY: neither HDR nor LDR scene target is available");
        GX_PROFILE_ZONE_END("gfx:bloom");
        return;
    }

    gX_I1 raw = gfx->state.ENABLE_RAW_OUTPUT;
    gX_Texture sceneTex = Bloom_SceneTexture(gfx);
    //ai: SSGI is an in-processing effect; Raw may solo it even though it
    //    bypasses the optional post chain.
    gX_I1 ssgiActive = gfx->state.ENABLE_SSAO
        && gfx->ssao.useSSGI && gfx->ssao.ssgiFinalTex.id != 0
        && gfx->ssao.ssgiFinalFrame == maindata.frameCount;
    gX_I1 compositeReady = Bloom_ShaderReady(&gfx->bloom.compositeShader);
    gX_I1 compositeValid = gfx->bloom.hdrComposite.wrapper.loadingState.loaded
        && gfx->bloom.hdrComposite.wrapper.rt.id != 0
        && gfx->bloom.hdrComposite.wrapper.rt.texture.id != 0;
    gX_I1 bloomActive = !raw && gfx->state.ENABLE_BLOOM && compositeReady
        && Bloom_ShaderReady(&gfx->bloom.extractShader)
        && Bloom_ShaderReady(&gfx->bloom.blurHShader)
        && Bloom_ShaderReady(&gfx->bloom.blurVShader)
        && gfx->bloom.extract.wrapper.loadingState.loaded
        && gfx->bloom.ping.wrapper.loadingState.loaded
        && gfx->bloom.pong.wrapper.loadingState.loaded
        && compositeValid;
    gX_I1 hdrEffectsActive = Bloom_HdrEffectsActive(gfx);
    //ai: C2c stages a private linear copy whenever an HDR optical effect needs
    //    somewhere to composite; the source scene is never written in place.
    gX_I1 needComposite = bloomActive
        || ((ssgiActive || hdrEffectsActive) && compositeReady && compositeValid);
    gX_I1 hdrEffectsStaged = needComposite && hdrEffectsActive;

    gX_I1 bloomPassesOk = 1;
    gX_I1 composeAccepted = 0;
    //ai: HDR compose only. The display transform is a separate pass so
    //    diffraction and god rays can add to this linear image first.
    if (needComposite)
    {
        gX_Shader compositeS = gfx->bloom.compositeShader.shader;
        if (bloomActive)
        {
            gX_Shader extractS = gfx->bloom.extractShader.shader;
            gX_Shader blurHS = gfx->bloom.blurHShader.shader;
            gX_Shader blurVS = gfx->bloom.blurVShader.shader;

            gX_Drawing_BeginTexture(gfx->bloom.extract.wrapper.rt);
                gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT | gX_RHI_DEPTH_BUFFER_BIT | gX_RHI_STENCIL_BUFFER_BIT);
                gX_Drawing_ClearBG((gX_Color){0,0,0,255});
                Bloom_BeginScreenShader(extractS);
                gX_Shader_SetValue_TextureSlot(extractS,
                    gfx->bloom.extractInputLoc, sceneTex, gX_GFX_TEXUNIT_SCENE);
                gX_RHI_Uniform_Float(gfx->bloom.extractThresholdLoc, gfx->bloom.threshold);
                gX_RHI_Uniform_Float(gfx->bloom.extractKneeLoc, gfx->bloom.knee);
                while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
                bloomPassesOk = gX_Drawing_DrawScreenQuad(0, 0,
                    (gX_F32)gfx->bloom.extract.wrapper.width,
                    (gX_F32)gfx->bloom.extract.wrapper.height)
                    && gX_RHI_GetError() == gX_RHI_NO_ERROR;
                gX_Drawing_EndShader();
            gX_Drawing_EndTexture();

            if (bloomPassesOk) bloomPassesOk = Bloom_BlurPass(gfx,
                &gfx->bloom.ping.wrapper.rt, blurHS,
                gfx->bloom.extract.wrapper.rt.texture,
                gfx->bloom.blurHInputLoc, gfx->bloom.blurHResLoc,
                gfx->bloom.blurHAmountLoc);
            if (bloomPassesOk) bloomPassesOk = Bloom_BlurPass(gfx,
                &gfx->bloom.pong.wrapper.rt, blurVS,
                gfx->bloom.ping.wrapper.rt.texture,
                gfx->bloom.blurVInputLoc, gfx->bloom.blurVResLoc,
                gfx->bloom.blurVAmountLoc);
            if (bloomPassesOk) bloomPassesOk = Bloom_BlurPass(gfx,
                &gfx->bloom.ping.wrapper.rt, blurHS,
                gfx->bloom.pong.wrapper.rt.texture,
                gfx->bloom.blurHInputLoc, gfx->bloom.blurHResLoc,
                gfx->bloom.blurHAmountLoc);
            if (bloomPassesOk) bloomPassesOk = Bloom_BlurPass(gfx,
                &gfx->bloom.pong.wrapper.rt, blurVS,
                gfx->bloom.ping.wrapper.rt.texture,
                gfx->bloom.blurVInputLoc, gfx->bloom.blurVResLoc,
                gfx->bloom.blurVAmountLoc);
        }

        //ai: GX-I141 — compose owns a replace write. Save the incoming blend
        //    state, seed an optional inherited-additive test hook, then force
        //    blending off so stale HDR content cannot accumulate.
        gX_RHI_BlendState composePrev;
        gX_RHI_Blend_Save(&composePrev);
        {
            if (Bloom_Env()->composeAdd)
            {
                static gX_I1 composeAddLogged = 0;
                if (!composeAddLogged)
                {
                    composeAddLogged = 1;
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "BLOOM_COMPOSE add_hook=1 blend_before=%d",
                        (gX_I32)composePrev.enabled);
                }
                gX_RHI_Enable(gX_RHI_BLEND);
                gX_RHI_Blend_Func_Separate(gX_RHI_ONE, gX_RHI_ONE,
                    gX_RHI_ONE, gX_RHI_ONE);
            }
        }
        gX_RHI_Disable(gX_RHI_BLEND);
        gX_Drawing_BeginTexture(gfx->bloom.hdrComposite.wrapper.rt);
            Bloom_BeginScreenShader(compositeS);
            gX_Shader_SetValue_TextureSlot(compositeS,
                gfx->bloom.compositeSceneLoc, sceneTex, gX_GFX_TEXUNIT_SCENE);
            if (bloomActive)
                gX_Shader_SetValue_TextureSlot(compositeS,
                    gfx->bloom.compositeBloomLoc,
                    gfx->bloom.pong.wrapper.rt.texture,
                    gX_GFX_TEXUNIT_BLOOM_BLUR);
            else {
                //ai: SSGI-only compose must never inherit a stale bloom
                //    texture. Bind the neutral default even though intensity
                //    is zero, so a missed uniform upload cannot resurrect the
                //    previous frame's halo.
                gX_Texture neutral = {0};
                neutral.id = gX_RHI_Tex_GetDefault();
                if (neutral.id != 0)
                    gX_Shader_SetValue_TextureSlot(compositeS,
                        gfx->bloom.compositeBloomLoc, neutral,
                        gX_GFX_TEXUNIT_BLOOM_BLUR);
            }
            if (ssgiActive)
                gX_Shader_SetValue_TextureSlot(compositeS,
                    gfx->bloom.compositeSsgiTexLoc,
                    gfx->ssao.ssgiFinalTex, gX_GFX_TEXUNIT_SSGI_HIST);
            {
                gX_I32 intensityLoc = gfx->bloom.compositeIntensityLoc;
                if (intensityLoc < 0)
                    intensityLoc = gX_RHI_GetUniformLocation(
                        compositeS.id, "intensity");
                if (intensityLoc >= 0)
                    gX_RHI_Uniform_Float(intensityLoc,
                        bloomActive ? gfx->bloom.intensity : 0.0f);
            }
            if (gfx->bloom.compositeSsgiGainLoc >= 0)
                gX_RHI_Uniform_Float(gfx->bloom.compositeSsgiGainLoc,
                    ssgiActive ? 1.0f : 0.0f);
            const BloomEnv *env = Bloom_Env();
            gX_I1 composeFailFrame = env->composeFailSet
                && maindata.frameCount == env->composeFailFrame;
            if (!composeFailFrame) {
                while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
                composeAccepted = gX_Drawing_DrawScreenQuad(0, 0,
                    (gX_F32)maindata.renderWidth,
                    (gX_F32)maindata.renderHeight)
                    && gX_RHI_GetError() == gX_RHI_NO_ERROR;
            }
            gX_Drawing_EndShader();
        gX_Drawing_EndTexture();
        gX_RHI_Blend_Restore(&composePrev);
    }

    gX_I1 composePublished = needComposite && composeAccepted
        && bloomPassesOk;
    if (needComposite
        && (Bloom_Env()->composeTrace || !composePublished))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "BLOOM_COMPOSE: frame=%llu accepted=%d passes=%d",
            (unsigned long long)maindata.frameCount,
            (gX_I32)composeAccepted, (gX_I32)bloomPassesOk);
    //ai: exactly one display transform, owned by the separate display pass. It
    //    must run even when bloom and all optional HDR effects are off. A
    //    rejected compose falls back to the uncomposed scene, never the
    //    retained hdrComposite scratch.
    gfx->common.hdrComposeTarget = composePublished
        ? &gfx->bloom.hdrComposite.wrapper.rt
        : (gX_RendererGFX_Feature_SsrHdrEnabled(gfx)
            && gfx->bloom.ssrScene.wrapper.loadingState.loaded
            ? &gfx->bloom.ssrScene.wrapper.rt
            : &gfx->bloom.hdrScene.wrapper.rt);
    gfx->common.hdrEffectsStaged = composePublished && hdrEffectsActive;
    if (Bloom_Env()->composeTrace)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "BLOOM_COMPOSE_TARGET: frame=%llu target=%u scene=%u "
            "composite=%u published=%d",
            (unsigned long long)maindata.frameCount,
            gfx->common.hdrComposeTarget
                ? gfx->common.hdrComposeTarget->texture.id : 0,
            gfx->bloom.hdrScene.wrapper.rt.texture.id,
            gfx->bloom.hdrComposite.wrapper.rt.texture.id,
            (gX_I32)composePublished);

    if (hdrEffectsStaged) {
        static gX_I1 loggedStage = 0;
        if (!loggedStage) {
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "HDR_COMPOSE: target=%u staged=1 effects=%d",
                gfx->common.hdrComposeTarget->texture.id, hdrEffectsActive);
            loggedStage = 1;
        }
    }

    GX_PROFILE_ZONE_END("gfx:bloom");
}
