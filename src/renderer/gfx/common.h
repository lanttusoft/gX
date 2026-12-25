/**********************************************************************************************
*
*   [gX: src/renderer/gfx/common.h]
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



#ifndef RENDERER_GFX_COMMON_H
#define RENDERER_GFX_COMMON_H

#ifdef __cplusplus
extern "C" {
#endif

#include "constants.h"
#include "../../common/types.h"

//ai: G06 — which composite scratch the scene-copy pass seeded this frame.
#define gX_GFX_SCENE_COPY_NONE 0
#define gX_GFX_SCENE_COPY_BLOOM 1
#define gX_GFX_SCENE_COPY_SSR 2

//opencode: shared utilities used across the GFX pipeline.
//   These don't belong to any single subsystem.
#define GX_GFX_PRESENT_NONE 0
#define GX_GFX_PRESENT_BEAUTY 1
#define GX_GFX_PRESENT_CLEARED 2
#define GX_GFX_PRESENT_FAILED 3

typedef struct gX_RendererGFX_Common {
    gX_Texture  cookieFallback;
    //opencode: cookie atlas — packs all enabled light cookies into one
    //   texture (8x8 grid of 256px cells) so every spot light gets its own
    //   cookie instead of the first-enabled-only single sampler.
    gX_U32      cookieAtlasTex;
    gX_I1       cookieAtlasDirty;
    gX_I1       cookieAtlasReady;
#ifndef GX_LEAN_RELEASE
    //ai: GX-I212 P1 — monotonic cookie atlas content generation for capture-cache keys.
    gX_U32      cookieAtlasGeneration;
#endif
#ifdef GX_COMPUTE
    gX_Rectangle cookieRects[gX_GFX_MAX_LIGHTS_SSBO]; //opencode: v0.5.2 — atlas rects for the SSBO range
#else
    gX_Rectangle cookieRects[gX_GFX_MAX_LIGHTS];
#endif
    //opencode: shared point shadow 2D array (6 layers per shadow light)
    gX_U32      pointShadowArray;
    gX_U32      pointShadowFbo;
    gX_I32      pointShadowSize;
    gX_I1       pointShadowInited;
    //opencode: Phase 1b — placeholder mode: pointShadowArray is a tiny
    //   1-layer array (sampler stays valid, farPlanes=0 → never sampled)
    //   until the first shadow-casting point light upgrades it to full.
    gX_I1       pointShadowPlaceholder;
    //ai: GX-I235 — cached hardware array-layer admission and runtime light cap.
    gX_U32      pointShadowMaxLayers;
#ifndef GX_LEAN_RELEASE
    //ai: GX-I235/GX-I301 — runtime array-layer admission, synthetic VRAM budget
    //    and failure fallback. A denied first promotion still creates the tiny
    //    placeholder so the sampler stays valid.
    gX_U64 pointShadowVramBytes;
#endif
    gX_U32      pointShadowMaxLights;
    gX_RenderTexture *compositeTarget;
    //ai: GX-I112 C2c — Bloom owns HDR compose, the display pass owns the one
    //    transform. hdrComposeTarget is the linear image optical effects may
    //    extend; hdrEffectsStaged means it is a private composite copy, not
    //    the source scene itself.
    gX_RenderTexture *hdrComposeTarget;
    gX_I1 hdrEffectsStaged;
    //ai: explicit display routing. The display pass records its fresh
    //    destination here; Present must prefer it over inference from feature
    //    flags or target allocation.
    gX_RenderTexture *displayTarget;
    gX_I1 displayFresh;
    //ai: GX-I192 — per-draw Present outcome: none/beauty/cleared/failed.
    //    TAA history is admitted only for current beauty.
    gX_I32 presentOutcome;
    //ai: P1-1 — MSAA color resolve acceptance for the current frame. A failed
    //    resolve clears hdrScene and must never be admitted as a fresh scene.
    gX_I1 sceneColorFresh;
    //ai: GX-I192 — resolved or verified far-cleared scene depth for the frame.
    gX_I1 sceneDepthFresh;
    //ai: G06 — current frame's scene-copy seed; stale seeds never admit SSR.
    gX_U32 sceneCopyFrame;
    gX_I32 sceneCopyTarget;
    //ai: G04 — scene-color mips are an SSR-internal pre-fog chain.
    gX_U64 hdrMipsFrame;
    gX_Model    sphereMarker;
    gX_I1       sphereMarkerLoaded;
    gX_I1       demoSceneAdded;    //opencode: --gfx/--showcase demo content added once
    gX_I1       battleScene;
    gX_I1       physicsScene;      //ai: physics sandbox owns the heap content
    gX_I32      pickedModelIndex;
} gX_RendererGFX_Common;

//ai: GX-I215 P1-3 — depth consumers require current color acceptance too.
static inline gX_I1 gfx_common_depth_admitted(
    const gX_RendererGFX_Common *common)
{
    return common && common->sceneColorFresh && common->sceneDepthFresh;
}

#ifdef __cplusplus
}
#endif

#endif //RENDERER_GFX_COMMON_H
