/**********************************************************************************************
*
*   [gX: src/renderer/gfx/ibl.h]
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



#ifndef RENDERER_GFX_IBL_H
#define RENDERER_GFX_IBL_H

#ifdef __cplusplus
extern "C" {
#endif

#include "../../common/types.h"
#include "shader.h"

typedef struct gX_RendererGFX_IBL {
    gX_Texture  irradianceMap;
    gX_Texture  prefilterMap;
    gX_Texture  brdfLut;
    gX_Texture  dummyCubemap;
    //opencode: sky-only capture of the procedural sky, used as the IBL source
    //   instead of the static image skybox (which is often much darker than
    //   the visible procedural sky and made PBR metals read as black).
    gX_Texture  skyCube;
    gX_RendererGFX_Shader brdfShader;
    gX_RendererGFX_Shader irradianceShader;
    gX_RendererGFX_Shader prefilterShader;
    gX_I1       ready;
    gX_I1       skyCubeReady;
    gX_I1       failed; //opencode: set on FBO failure — stops per-frame retry storm
    //ai: live procedural-sky refresh — a settled hash change invalidates the
    //   sky cube + convolution maps without rebuilding the BRDF LUT.
    gX_U64      sourceHash;
    gX_U64      refreshFrame;
    gX_U64      refreshChangeFrame;
    gX_I32      refreshSettleFrames;
    gX_I32      refreshCount;
    gX_I1       refreshPending;
    //ai: double-buffered refresh — the previous irradiance/prefilter pair
    //   stays bound while the replacement is generated, so a live sky/sun
    //   edit never falls back to the dummy cubemap for a frame.
    gX_I1       refreshRequested;
} gX_RendererGFX_IBL;

struct gX_RendererGFX;
gX_I0 gX_RendererGFX_IBL_PrepareSkyCube(struct gX_RendererGFX *gfx);
//ai: drop the generated IBL pair/source token so the next frame rebuilds it
//    from the current preset environment instead of the previous scene.
gX_I0 gX_RendererGFX_IBL_Invalidate(struct gX_RendererGFX *gfx);

#ifdef __cplusplus
}
#endif

#endif //RENDERER_GFX_IBL_H
