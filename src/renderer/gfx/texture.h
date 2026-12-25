/**********************************************************************************************
*
*   [gX: src/renderer/gfx/texture.h]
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


#ifndef RENDERER_GFX_TEXTURE_H
#define RENDERER_GFX_TEXTURE_H

#include "../../common/types.h"
#include "../../common/text.h"
#include "../../common/log.h"
#include "../../wrappers/texture.h"

//opencode: consolidated — embeds Texture_Wrapper instead of duplicating its fields
typedef struct gX_RendererGFX_Texture {
    gX_Texture_Wrapper wrapper;
    //ai: asset identity/lifetime metadata. The heap index remains the stable
    //    compatibility handle for model textureID/preset references.
    gX_I32 refCount;
    gX_U64 assetGeneration;
    //ai: GX-I108 — a failed deferred load latches until the source changes.
    gX_I1 loadFailed;
} gX_RendererGFX_Texture;

//ai: GX-I215 F08 — one readiness rule for planar/beauty injected maps:
//    a USED mismatch slot whose texture id is zero retains the native map.
static inline gX_I1 gfx_injected_texture_ready(
    const gX_RendererGFX_Texture *texture)
{
    return texture && texture->wrapper.texture.id > 0;
}

//opencode: consolidated — embeds RenderTexture_Wrapper instead of duplicating
typedef struct gX_RendererGFX_RenderTexture {
    gX_RenderTexture_Wrapper wrapper;
    gX_I1 hdr;      // use HDR float16 format
    gX_I32 filter;  // texture filter to apply
    //ai: last applied sampler LOD bias; lets a bias-only change replay to a
    //    loaded target without forcing a filter change.
    gX_F32 filterLodBias;
    gX_U32 stencilRbo; //opencode: stencil renderbuffer ID (0 = no stencil)
    //ai: compression-lab diet request — 0 keeps the legacy hdr/LDR format;
    //   colorOnly drops the unused depth attachment when the diet is on.
    gX_I32 dietFormat;
    gX_I1 colorOnly;
    //ai: GX-I176 C08 — equirectangular targets wrap longitude and clamp latitude.
    gX_I1 equirect;
    //ai: G02 — explicit 24-bit depth for targets whose depth is MSAA-resolved;
    //    the driver-chosen legacy depth format can be 32F and break the blit.
    gX_I1 depth24;
    gX_U64 vramBytes;   // estimated color+depth storage for the lab report
    gX_U64 dietEpoch;   // reload generation for the preset/editor diet toggle
    //ai: GX-I234 P3-2 — lifecycle/name-reuse accounting so resize witnesses can
    //    distinguish a fresh owned tuple from a stale or reused GL name.
    gX_U64 loadGeneration;
    gX_U64 retireCount;
    gX_U64 retiredGeneration;
    gX_U64 retiredVramBytes;
    gX_U32 retiredFbo;
    gX_U32 retiredColor;
    gX_U32 retiredDepth;
    gX_U32 nameReuseMask;
} gX_RendererGFX_RenderTexture;

//opencode: forward decl for gX_RendererGFX (defined in gfx.h)
typedef struct gX_RendererGFX gX_RendererGFX;

gX_I32 gX_RendererGFX_Texture_Init(     gX_RendererGFX_Texture *texture);
gX_I32 gX_RendererGFX_Texture_Load(     gX_RendererGFX_Texture *texture);
gX_I32 gX_RendererGFX_Texture_Unload(   gX_RendererGFX_Texture *texture);

//ai: texture-asset identity. Canonicalization removes separators/./.. noise;
//    Find returns an existing 2D asset, Add dedups and retains, Retain/Release
//    drive the explicit lifetime count. Heap indices remain the compatibility
//    handles used by models and presets.
gX_I32 gX_RendererGFX_Texture_CanonicalPath(const gX_I8 *path, gX_I8 *out,
    gX_U32 capacity);
gX_I32 gX_RendererGFX_Texture_Find(gX_RendererGFX *gfx, const gX_I8 *path);
gX_I32 gX_RendererGFX_Texture_Retain(gX_RendererGFX *gfx, gX_I32 index);
gX_I32 gX_RendererGFX_Texture_Release(gX_RendererGFX *gfx, gX_I32 index);

//ai: GX-I112 C1 — make an sRGB-decoding GPU texture from an already-loaded
//    RGBA8 source. RGB is decoded by the sampler; alpha and data maps stay raw.
gX_Texture gX_RendererGFX_Texture_DecodeSRGB(gX_Texture source,
    const gX_I8 *name);

gX_I32 gX_RendererGFX_RenderTexture_Init(  gX_RendererGFX_RenderTexture *map);
//ai: global render-target diet switch. Presets/editor set it; the audit
//   `GX_RT_DIET` env overrides it. Changing the value bumps a generation that
//   makes every render target reload on its next update.
gX_I1  gX_RendererGFX_RT_DietEnabled(gX_I0);
gX_I0  gX_RendererGFX_RT_DietSet(gX_I1 enabled);
gX_U64 gX_RendererGFX_RT_DietEpoch(gX_I0);
gX_U64 gX_RendererGFX_RT_VramBytes(gX_I0);
gX_I0 gX_RendererGFX_RT_VramReserve(gX_U64 bytes);
gX_I0 gX_RendererGFX_RT_VramRelease(gX_U64 bytes);
gX_I32 gX_RendererGFX_RenderTexture_Load(  gX_RendererGFX_RenderTexture *map);
gX_I32 gX_RendererGFX_RenderTexture_Unload(gX_RendererGFX_RenderTexture *map);

gX_I0 gX_RendererGFX_Texture_Update(        gX_RendererGFX_Texture *texture);
gX_I0 gX_RendererGFX_RenderTexture_Update(  gX_RendererGFX_RenderTexture *map);

//opencode: sync global textureFilter to all RT structs and loaded textures.
//   Sets the filter field on every render texture in the GFX struct and applies
//   it to already-loaded GL textures. Called from Load_InitRTs and update loop.
gX_I0 gX_RendererGFX_Textures_ApplyFilter(gX_RendererGFX *gfx);

#endif //RENDERER_GFX_TEXTURE_H
