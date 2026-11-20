/**********************************************************************************************
*
*   [gX: src/renderer/gfx/display_router.h]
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

//ai: pure display admission/routing decisions shared by the renderer and the
//    CPU truth-table gate. No GL/engine types so the audit can compile and run
//    this header standalone.

#ifndef RENDERER_GFX_DISPLAY_ROUTER_H
#define RENDERER_GFX_DISPLAY_ROUTER_H

#ifdef __cplusplus
extern "C" {
#endif

typedef enum gX_RendererGFX_DisplayRouter_AdmitResult {
    GX_DISPLAY_ADMIT_OK = 0,
    GX_DISPLAY_ADMIT_NO_BACKEND,
    GX_DISPLAY_ADMIT_BAD_SOURCE,
    GX_DISPLAY_ADMIT_BAD_DEST,
    GX_DISPLAY_ADMIT_ALIASED,
    GX_DISPLAY_ADMIT_BAD_SHADER,
    GX_DISPLAY_ADMIT_MISSING_UNIFORM
} gX_RendererGFX_DisplayRouter_AdmitResult;

static inline gX_RendererGFX_DisplayRouter_AdmitResult gX_RendererGFX_DisplayRouter_Admit(
    int backendLoaded,
    unsigned sourceId, unsigned sourceTextureId, int sourceWidth,
    int sourceHeight,
    unsigned destFboId, unsigned destTextureId, int destWidth,
    int destHeight,
    int shaderReady, int hasSceneUniform)
{
    if (!backendLoaded) return GX_DISPLAY_ADMIT_NO_BACKEND;
    if (sourceId == 0 || sourceTextureId == 0
        || sourceWidth <= 0 || sourceHeight <= 0)
        return GX_DISPLAY_ADMIT_BAD_SOURCE;
    if (destFboId == 0 || destTextureId == 0
        || destWidth <= 0 || destHeight <= 0)
        return GX_DISPLAY_ADMIT_BAD_DEST;
    if (sourceTextureId == destTextureId)
        return GX_DISPLAY_ADMIT_ALIASED;
    if (!shaderReady) return GX_DISPLAY_ADMIT_BAD_SHADER;
    if (!hasSceneUniform) return GX_DISPLAY_ADMIT_MISSING_UNIFORM;
    return GX_DISPLAY_ADMIT_OK;
}

//ai: producer route. A loaded HDR scene always takes the display transform.
//    LDR_UNENCODED is the legacy direct route: the scene shader wrote RGBA8
//    linear-UNORM, clipped at 1, with no exposure/tone/transfer. It is a real
//    producer but not encoded display beauty and not parity with Neutral.
typedef enum gX_RendererGFX_DisplayRouter_ProducerResult {
    GX_DISPLAY_PRODUCER_NONE = 0,
    GX_DISPLAY_PRODUCER_HDR,
    GX_DISPLAY_PRODUCER_LDR_UNENCODED
} gX_RendererGFX_DisplayRouter_ProducerResult;

static inline gX_RendererGFX_DisplayRouter_ProducerResult gX_RendererGFX_DisplayRouter_Producer(
    int hdrLoaded, int ldrValid)
{
    if (hdrLoaded) return GX_DISPLAY_PRODUCER_HDR;
    if (ldrValid) return GX_DISPLAY_PRODUCER_LDR_UNENCODED;
    return GX_DISPLAY_PRODUCER_NONE;
}

//ai: Present consumes only a fresh, validated display result. Stale or
//    invalid metadata is a clear, not an untreated-HDR fallback.
typedef enum gX_RendererGFX_DisplayRouter_PresentResult {
    GX_DISPLAY_PRESENT_NONE = 0,
    GX_DISPLAY_PRESENT_DISPLAY
} gX_RendererGFX_DisplayRouter_PresentResult;

static inline gX_RendererGFX_DisplayRouter_PresentResult gX_RendererGFX_DisplayRouter_Present(
    int displayFresh, int displayValid)
{
    return (displayFresh && displayValid)
        ? GX_DISPLAY_PRESENT_DISPLAY : GX_DISPLAY_PRESENT_NONE;
}

//ai: compare attached color images, not FBO names. Zero is not an image.
static inline int gX_RendererGFX_DisplayRouter_SameImage(unsigned a, unsigned b)
{
    return (a != 0 && a == b) ? 1 : 0;
}

//ai: composite-scratch route. Missing scratch falls back to the explicit
//    caller/canvas; it never invents an unrelated target.
typedef enum gX_RendererGFX_DisplayRouter_SceneCopyResult {
    GX_DISPLAY_SCENE_COPY_CANVAS = 0,
    GX_DISPLAY_SCENE_COPY_SCENE,
    GX_DISPLAY_SCENE_COPY_SSR_SCENE,
    GX_DISPLAY_SCENE_COPY_DIRECT_CALLER,
    GX_DISPLAY_SCENE_COPY_DIRECT_CANVAS
} gX_RendererGFX_DisplayRouter_SceneCopyResult;

static inline gX_RendererGFX_DisplayRouter_SceneCopyResult gX_RendererGFX_DisplayRouter_SceneCopy(
    int sceneReady, int prebloomEligible, int outputValid)
{
    if (!sceneReady)
        return outputValid
            ? GX_DISPLAY_SCENE_COPY_DIRECT_CALLER
            : GX_DISPLAY_SCENE_COPY_DIRECT_CANVAS;
    if (prebloomEligible) return GX_DISPLAY_SCENE_COPY_SSR_SCENE;
    return GX_DISPLAY_SCENE_COPY_SCENE;
}

#ifdef __cplusplus
}
#endif

#endif //RENDERER_GFX_DISPLAY_ROUTER_H
