/**********************************************************************************************
*
*   [gX: src/renderer/gfx/ssr.h]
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


#ifndef RENDERER_GFX_SSR_H
#define RENDERER_GFX_SSR_H

#ifdef __cplusplus
extern "C" {
#endif

#include "../../common/types.h"
#include <stdlib.h>
#include "constants.h"
#include "shader.h"
#include "texture.h"

//[ai: idea=GX-I269] SSR state and helpers live here; there is no ssr.c.
//    The principal draw is gX_RendererGFX_Draw_SSR in draw.c (draw.h),
//    dispatched by Pass_Run_Ssr in gfx_pipeline.c; fragment shader:
//    resources/shader/gfx_ssr.frag
//opencode: screen-space reflections — ray-marched reflection from depth buffer.
//   Self-contained sub-struct with RTs, shaders, uniform locations, and tuning.
typedef struct gX_RendererGFX_SSR {
    //opencode: render targets
    gX_RendererGFX_RenderTexture map;           // SSR ray-march output
    gX_RendererGFX_RenderTexture normalMap;     //opencode: opt-in interpolated model normals
    //ai: GX-I164 — opt-in receiver F0 RGB + source id in alpha.
    gX_RendererGFX_RenderTexture materialMap;
    //ai: GX-I165 — per-pixel resolved source id + confidence.
    gX_RendererGFX_RenderTexture sourceMap;
    gX_RendererGFX_RenderTexture skyLut;        // 128x64 equirect sky fallback LUT
    //ai: last frame the procedural sky LUT actually rendered; consumers must
    //    not sample a loaded-but-never-produced or retained LUT.
    gX_U64 skyLutFrame;
    //ai: GX-I176 C08 — texture generation and sky-state token admitted with
    //    the frame stamp; a reload or sky edit invalidates the LUT.
    gX_U32 skyLutTexId;
    gX_U64 skyLutToken;
    gX_RendererGFX_RenderTexture fogLut;        //opencode: v0.3.8 - 128x64 equirect fog delta LUT (sky escapes)
    //ai: last frame the LUT pass actually produced; consumers accept only a
    //    current/previous-frame LUT, never a retained or never-produced one.
    gX_U64 fogLutFrame;
    //ai: GX-I143 — texture generation token for the LUT; a diet/reload that
    //    replaces storage invalidates the frame stamp.
    gX_U32 fogLutTexId;
    //ai: GX-I176 C08 — the fog delta is anchored at this view; a moved
    //    camera cannot reuse an age-one LUT.
    gX_U64 fogLutViewToken;

    //opencode: min-reduced Hi-Z depth chain (dedicated R32F mip pyramid)
    gX_Texture  hizTex;
    gX_U32      hizFbo;
    //ai: reduction scratch prevents sampling hizTex while another mip is
    //    attached (undefined feedback loop).
    gX_Texture  hizScratchTex;
    gX_U32      hizScratchFbo;
    gX_I32      hizLevels;
    gX_I1       hizInited;
    //ai: GX-I188 P1-3 — current-frame build acceptance. A skipped or failed
    //    level invalidates the whole chain; the march must not consume it.
    gX_I1       hizFresh;
    gX_U64      hizFrame;

    //opencode: v0.1.24 — set by Draw_SSR for the frame that actually ran the
    //   ray march. The march is deliberately SKIPPED when a planar-reflection
    //   model owns the reflections (water / showcase-planar), and the map RT
    //   then holds stale content — the composite pass must check this flag
    //   instead of only ENABLE_SSR, or it paints the stale map over the frame.
    gX_I1       drewThisFrame;
    //[ai: idea=GX-I364] current-frame map/resolve evidence stamps.
    gX_U64      mapFrame;
    gX_U64      resolveFrame;
    gX_I1       normalBufferEnabled;            //opencode: GX_SSR_NORMALS=1 opt-in
    gX_I1       normalPass;                     //opencode: main shader emits normal only
    //ai: GX-I226 P2-3 — current-frame normal pass write stamp; allocation
    //    alone is not proof this frame's normals were accepted.
    gX_U64      normalMapFrame;
    gX_U64      materialMapFrame;
    //ai: GX-I164 — opt-in receiver material prepass for SSR F0 identity.
    gX_I1       materialBufferEnabled;
    //ai: GX-I165 — F0 is consumed only with the explicit F0 opt-in; the
    //    source-map debug target can fill the same buffer without changing
    //    SSR beauty.
    gX_I1       materialF0Enabled;
    gX_I1       materialPass;
    //ai: GX-I165 — source-map resolve target/lifetime.
    gX_I1       sourceMapEnabled;
    //ai: GX-I192 — only an accepted source-map draw may be exposed/dumped.
    gX_U64      sourceMapFrame;
    //ai: GX-I155 — opt-in per-receiver local-probe fallback for SSR misses.
    gX_I1       probeFallbackEnabled;
    gX_RendererGFX_Shader sourceMapShader;

    //opencode: shaders
    gX_RendererGFX_Shader shader;               // ray-march SSR
    gX_RendererGFX_Shader hizShader;            // Hi-Z copy + min-reduce

    //opencode: SSR shader uniform locations
    gX_I32  depthMapLoc;
    gX_I32  colorMapLoc;
    gX_I32  normalMapLoc;                       //opencode: interpolated normal input
    gX_I32  hasNormalMapLoc;
    //ai: GX-I164 — receiver F0/source prepass.
    gX_I32  materialMapLoc;
    gX_I32  hasMaterialMapLoc;
    //ai: GX-I165 — source resolve uniforms.
    gX_I32  sourceMapMaterialLoc;
    gX_I32  sourceMapSsrLoc;
    gX_I32  sourceMapHasMaterialLoc;
    gX_I32  sourceMapHasSsrLoc;
    gX_I32  sourceMapResLoc;
    //ai: GX-I201 — current committed-route bit carried by the SSR map depth.
    gX_I32  sourceMapRouteLoc;
    gX_I32  sourceMapHasRouteLoc;
    //ai: GX-I155 — receiver-local probe fallback inputs.
    gX_I32  probeMapLoc[4];
    gX_I32  probePosLoc[4];
    gX_I32  probeCountLoc;
    gX_I32  probeBoxLoc;
    //ai: GX-I155 — forward planar ownership, independent of the aux view.
    gX_I32  hasPlanarOwnerLoc;
    //ai: GX-I168 phase 1 — per-pixel owner-mask reader for defer/aux.
    gX_I32  planarOwnerMapLoc;
    gX_I32  hasPlanarOwnerMapLoc;
    gX_I32  planarOwnerGateLoc;
    gX_I32  planarOwnerIdLoc;
    //ai: GX-I173 phase 3 — opt-in fallback + current per-plane capture mask.
    gX_I32  planarSsrFallbackLoc;
    gX_I32  curvedOwnerFallbackLoc;
    gX_I32  planarCaptureMaskLoc;
    //ai: GX-I173 phase 3 — A-plane coverage proof inputs.
    gX_I32  planarCaptureVPLoc;
    gX_I32  planarCoverageLoc[6];
    //ai: GX-I156 — corrected receiver response on the F0 opt-in path.
    gX_I32  receiverF0ResponseLoc;
    //ai: GX-I156 — planar capture was rendered unexposed.
    gX_I32  captureExposureLoc;
    gX_I32  normalFallbackAngleLoc;             //opencode: opt-in edge fallback threshold
    gX_I32  normalLiftModeLoc;                  //opencode: opt-in lift-off experiment
    gX_I32  normalLiftHybridAngleLoc;           //opencode: hybrid lift angle threshold
    gX_I32  normalAcceptModeLoc;                //opencode: opt-in hit acceptance experiment
    gX_I32  selfPlaneRejectEnabledLoc;          //opencode: edge-ray self-plane A/B
    gX_I32  vpLoc;
    gX_I32  invVPLoc;
    gX_I32  camPosLoc;
    gX_I32  debugModeLoc;
    gX_I32  hizMapLoc;
    gX_I32  skyLutMapLoc;
    gX_I32  hasSkyLutLoc;       //ai: explicit fallback when the LUT is stale
    gX_I32  skyLutFallbackLoc;  //ai: flat sky/clear color fallback
    gX_I32  fogLutMapLoc;       //opencode: v0.3.8
    gX_I32  hasFogLutLoc;       //opencode: v0.3.8
    gX_I32  sunDirLoc;
    gX_I32  sunSizeLoc;
    gX_I32  sunColorLoc;
    gX_I32  waterYLoc;
    gX_I32  waterHalfSizeLoc;
    gX_I32  waterCenterLoc;
    gX_I32  hasWaterLoc;
    gX_I32  waterWaveCountLoc;
    gX_I32  waterWaveDirsLoc;
    gX_I32  waterWaveAmpsLoc;
    gX_I32  waterWaveFreqsLoc;
    gX_I32  waterWaveSpeedsLoc;
    gX_I32  waterWaveSteepsLoc;
    gX_I32  waterRippleCountLoc;
    gX_I32  waterRipplePosLoc;
    gX_I32  waterRippleAmpLoc;
    gX_I32  waterRippleRadiusLoc;
    gX_I32  waterRipplePhaseLoc;
    gX_I32  waterRippleHeightScaleLoc;
    gX_I32  waterTimeLoc;
    gX_I32  envMapLoc;       //opencode: dynamic reflection cubemap fallback (v0.1.11)
    gX_I32  hasEnvMapLoc;
    gX_I32  velMapLoc;       //opencode: M1-b velocity.w glass flag
    gX_I32  hasVelMapLoc;
    gX_I32  glassOnLoc;      //opencode: M1-b gate (GX_T_SSRGLASS)
    //ai: GTAO-derived specular occlusion for reflected radiance.
    gX_I32  ssaoMapLoc;
    gX_I32  enableSpecularOcclusionLoc;
    gX_I32  specularOcclusionLoc;
    gX_I32  specularOcclusionForceAOLoc;
    //ai: cached opt-in shared-hybrid gap traversal control.
    gX_I32  hybridGapTraversalLoc;
    gX_I32  edgeFadeLoc;
    gX_I32  maxBouncesLoc;
    gX_I32  selfDepthFollowLoc;   //ai: GX-I132 bounce self-surface A/B
    gX_I32  secondaryLegacyLoc;   //ai: GX-I209 P1-5 legacy eye-ray A/B
    gX_I32  bounceAttenLoc;

    //opencode: SSR tuning uniform locations
    gX_I32  reducedLoc;         //ai: 1 when the march target is reduced
    gX_I32  maxStepsLoc;
    gX_I32  stepSizeLoc;
    gX_I32  maxDistanceLoc;
    gX_I32  depthBiasLoc;
    gX_I32  opacityLoc;
    gX_I32  planarMapLoc;       //opencode: v0.3.4 auxview
    gX_I32  hasPlanarLoc;       //opencode: v0.3.4 auxview
    gX_I32  planarDepthMapLoc;  //opencode: audit — planar depth validity mask
    gX_I32  hasPlanarDepthLoc;  //opencode: audit — depth-mask enable
    gX_I32  planarVPLoc;        //opencode: v0.3.4 auxview mirror VP
    gX_I32  planeDistLoc;       //opencode: v0.3.6 planar precision
    gX_I32  planeNormalLoc;     //opencode: v0.3.6
    gX_I32  planarDeferLoc;     //opencode: hunt - planar defer switch
    gX_I32  roughnessLoc;
    gX_I32  maxLodLoc;
    gX_I32  maxDepthDeltaLoc;       //opencode: silhouette crossing threshold
    gX_I32  maxDepthDistanceScaleLoc; //opencode: opt-in distance-scale A/B
    gX_I32  worldGapThresholdLoc;   //opencode: world-space hit threshold
    gX_I32  finalDepthThresholdLoc; //opencode: post-bisection depth threshold
    gX_I32  hitFacingThresholdLoc;  //opencode: hit normal facing threshold


    //opencode: Hi-Z shader uniform locations
    gX_I32  hizDepthMapLoc;
    gX_I32  hizHizMapLoc;
    gX_I32  hizModeLoc;
    gX_I32  hizScratchModeLoc;
    gX_I32  hizSrcLevelLoc;

    //opencode: state
    gX_I1   locsCached;
    gX_I1   hizLocsCached;

    //opencode: tuning parameters (was in state; self-contained keeps SSR modular)
    gX_I32  maxSteps;
    gX_F32  stepSize;
    gX_F32  maxDistance;
    gX_F32  depthBias;
    gX_F32  opacity;
    gX_F32  roughness;
    gX_F32  maxLod;
    gX_F32  edgeFade;        //opencode: screen-edge dissolve band (v0.1.11)
    //ai: screen-space reflection march scale (1 full, 2 half, 4 quarter);
    //   the composite upscales the map, so hits stay geometrically correct.
    gX_I32  resolutionDivisor;
    gX_I32  maxBounces;      //opencode: extra ray bounces after the first hit
    gX_F32  bounceAtten;     //opencode: per-bounce energy attenuation
    gX_F32  maxDepthDelta;       //opencode: silhouette crossing threshold
    gX_F32  worldGapThreshold;   //opencode: world-space hit threshold
    gX_F32  finalDepthThreshold; //opencode: post-bisection depth threshold
    gX_F32  hitFacingThreshold;  //opencode: hit normal facing threshold

} gX_RendererGFX_SSR;

typedef struct gX_RendererGFX gX_RendererGFX;

//[ai: idea=GX-I364] single-source clamp helpers for preset, runtime, editor and
//    diagnostic uploads; invalid values stay inside the shader's safe budget.
static inline gX_I32 gX_RendererGFX_SSR_ClampMaxBounces(gX_I32 Value)
{
    if (Value < 0) return 0;
    if (Value > gX_GFX_SSR_MAX_BOUNCE_LIMIT)
        return gX_GFX_SSR_MAX_BOUNCE_LIMIT;
    return Value;
}

static inline gX_F32 gX_RendererGFX_SSR_ClampBounceAtten(gX_F32 Value)
{
    if (!(Value > 0.0f)) return 0.0f;
    if (Value > 1.0f) return 1.0f;
    return Value;
}

static inline gX_F32 gX_RendererGFX_SSR_ClampMaxDistance(gX_F32 Value)
{
    if (!(Value >= gX_GFX_SSR_MIN_DISTANCE))
        return gX_GFX_SSR_MIN_DISTANCE;
    if (Value > gX_GFX_SSR_MAX_DISTANCE_LIMIT)
        return gX_GFX_SSR_MAX_DISTANCE_LIMIT;
    return Value;
}

static inline gX_I32 gX_RendererGFX_SSR_ParseMaxBounces(const gX_I8 *Text)
{
    if (!Text || !Text[0]) return 0;
    long Value = strtol((const char *)Text, NULL, 10);
    if (Value <= 0) return 0;
    if (Value > gX_GFX_SSR_MAX_BOUNCE_LIMIT)
        return gX_GFX_SSR_MAX_BOUNCE_LIMIT;
    return (gX_I32)Value;
}

static inline gX_I0 gX_RendererGFX_SSR_NormalizeBounceSettings(
    gX_RendererGFX_SSR *Ssr)
{
    if (!Ssr) return;
    Ssr->maxBounces = gX_RendererGFX_SSR_ClampMaxBounces(Ssr->maxBounces);
    Ssr->bounceAtten = gX_RendererGFX_SSR_ClampBounceAtten(Ssr->bounceAtten);
    Ssr->maxDistance = gX_RendererGFX_SSR_ClampMaxDistance(Ssr->maxDistance);
}

//ai: GX-I226 P2-3 — a normal-buffer consumer admits only this frame's
//    accepted normal pass, never an allocated retained target.
static inline gX_I1 gX_RendererGFX_SSR_NormalCurrent(
    const gX_RendererGFX_SSR *Ssr, gX_U64 Frame)
{
    return Ssr != 0 && Frame != 0 && Ssr->normalBufferEnabled
        && Ssr->normalMapFrame != 0 && Ssr->normalMapFrame == Frame
        && Ssr->normalMap.wrapper.loadingState.loaded
        && Ssr->normalMap.wrapper.rt.id != 0
        && Ssr->normalMap.wrapper.rt.texture.id != 0;
}

//ai: GX-I285 — material prepass consumers require this frame's accepted pass.
static inline gX_I1 gX_RendererGFX_SSR_MaterialCurrent(
    const gX_RendererGFX_SSR *Ssr, gX_U64 Frame)
{
    return Ssr != 0 && Frame != 0 && Ssr->materialBufferEnabled
        && Ssr->materialMapFrame != 0 && Ssr->materialMapFrame == Frame
        && Ssr->materialMap.wrapper.loadingState.loaded
        && Ssr->materialMap.wrapper.rt.id != 0
        && Ssr->materialMap.wrapper.rt.texture.id != 0;
}

//[ai: idea=GX-I364] evidence consumers admit only an accepted current march
//    and a current HDR SSR resolve; retained or cleared targets fail closed.
static inline gX_I1 gX_RendererGFX_SSR_MapCurrent(
    const gX_RendererGFX_SSR *Ssr, gX_U64 Frame)
{
    return Ssr != 0 && Frame != 0 && Ssr->drewThisFrame
        && Ssr->mapFrame != 0 && Ssr->mapFrame == Frame
        && Ssr->map.wrapper.loadingState.loaded
        && Ssr->map.wrapper.rt.id != 0
        && Ssr->map.wrapper.rt.texture.id != 0
        && Ssr->map.wrapper.rt.texture.width > 0
        && Ssr->map.wrapper.rt.texture.height > 0;
}

static inline gX_I1 gX_RendererGFX_SSR_ResolveCurrent(
    const gX_RendererGFX_SSR *Ssr, gX_U64 Frame)
{
    return Ssr != 0 && Frame != 0 && Ssr->resolveFrame != 0
        && Ssr->resolveFrame == Frame;
}

//[ai: idea=GX-I269] Declaration only; known missing definition tracked by
//    scripts/api_definition_check.py. See gX_RendererGFX_Draw_SSR.
gX_I0 gX_RendererGFX_SSR_CacheLocs(gX_RendererGFX *gfx);

#ifdef __cplusplus
}
#endif

#endif //RENDERER_GFX_SSR_H
