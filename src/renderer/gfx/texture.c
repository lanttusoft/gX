/**********************************************************************************************
*
*   [gX: src/renderer/gfx/texture.c]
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


#include "texture.h"

#include "../gfx.h"
#include "boilerplate.h"

#include "../../main.h"

#include "../../wrappers/wrappers.h"

#include "../../common/enum.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_state.h"
#include "../../rhi/rhi_tex.h"
#include "../../rhi/rhi_fbo.h"
#include <stdlib.h>
#include <math.h>
//opencode: hunt - implicit-decl sweep

//opencode: GL for glTexParameterf (LOD bias)

//ai: canonical texture identity. Separators, empty components and . / .. are
//    normalized so runtime duplicate paths share one asset. Relative leading
//    .. components are retained; absolute paths clamp at root.
gX_I32 gX_RendererGFX_Texture_CanonicalPath(const gX_I8 *path, gX_I8 *out,
    gX_U32 capacity)
{
    if (!path || !out || capacity < 2 || !path[0]) return -1;
    const gX_I8 *p = path;
    gX_I1 absolute = (p[0] == '/' || p[0] == '\\');
    gX_U32 length = 0;
    if (absolute) out[length++] = '/';
    while (*p) {
        while (*p == '/' || *p == '\\') p++;
        const gX_I8 *start = p;
        while (*p && *p != '/' && *p != '\\') p++;
        gX_U32 count = (gX_U32)(p - start);
        if (count == 0) continue;
        if (count == 1 && start[0] == '.') continue;
        if (count == 2 && start[0] == '.' && start[1] == '.') {
            if (length == 0) {
                if (absolute) continue;
                if (length + 2 >= capacity) return -1;
                memcpy(out + length, "..", 2);
                length += 2;
                continue;
            }
            if (absolute && length == 1) continue;
            gX_I1 lastIsDotDot = (length >= 2 && out[length - 2] == '.'
                && out[length - 1] == '.'
                && (length == 2 || out[length - 3] == '/'));
            if (lastIsDotDot) {
                if (length + 3 >= capacity) return -1;
                out[length++] = '/';
                memcpy(out + length, "..", 2);
                length += 2;
                continue;
            }
            if (out[length - 1] == '/') length--;
            while (length > 0 && out[length - 1] != '/') length--;
            if (absolute && length == 0) out[length++] = '/';
            continue;
        }
        if (length > 0 && out[length - 1] != '/') {
            if (length + 1 >= capacity) return -1;
            out[length++] = '/';
        }
        if (length + count >= capacity) return -1;
        memcpy(out + length, start, count);
        length += count;
    }
    if (length == 0) return -1;
    out[length] = 0;
    return 0;
}

//opencode: helper to apply filter + LOD bias to one GL texture.
//   Updates raylib's filter mode AND sets the mipmap LOD bias.
//   NOTE: depth textures are NOT passed through this function — they must
//   always use GL_NEAREST to avoid depth interpolation artifacts at edges.
static gX_I0 gX_ApplyTexParamsToGL(gX_Texture tex, gX_I32 filter, gX_F32 lodBias)
{
    gX_Texture_SetFilter(tex, filter);
    if (tex.id > 0) {
        //ai: use the object's registered target instead of assuming 2D;
        //    multisample targets reject sampler parameters entirely.
        gX_U32 target = gX_RHI_Tex_GetTarget(tex.id);
        if (target == gX_RHI_TEXTURE_2D_MULTISAMPLE) return;
        if (target == 0) target = gX_RHI_TEXTURE_2D;
        gX_RHI_Tex_Paramf(tex.id, (gX_I32)target, gX_RHI_TEXTURE_LOD_BIAS,
            lodBias);
    }
}

//opencode: apply the global texture filter to all loaded render textures
//   and heap textures. Enumerate every render texture field in the gfx
//   struct, set its .filter field, and re-apply the filter if already loaded.
gX_I0 gX_RendererGFX_Textures_ApplyFilter(gX_RendererGFX *gfx)
{
    gX_I32 filter = gfx->state.textureFilter;
    gX_F32 lodBias = gfx->state.mipmapBias;

    //opencode: helper lambda (well, macro-like pattern) to sync one RT.
    //   Only applies filter to COLOR textures — depth must stay GL_NEAREST.
    //   Depth textures store non-linear Z values; linear filtering interpolates
    //   between foreground and background at edges, producing garbage depth.
#define SYNC_RT(rtField) \
    do { \
        gX_RendererGFX_RenderTexture *rt_ = &gfx->rtField; \
        gX_I32 oldFilter_ = rt_->filter; \
        gX_F32 oldBias_ = rt_->filterLodBias; \
        rt_->filter = filter; \
        rt_->filterLodBias = lodBias; \
        gX_I1 filterDirty_ = oldFilter_ != filter; \
        gX_I1 biasDirty_ = fabsf(oldBias_ - lodBias) > 0.0001f; \
        if (rt_->wrapper.loadingState.loaded \
            && (filterDirty_ || biasDirty_)) { \
            gX_ApplyTexParamsToGL(rt_->wrapper.rt.texture, filter, lodBias); \
            if (getenv("GX_T_TEXTURE_FILTER_TRACE") \
                && rt_->wrapper.rt.texture.id > 0) { \
                gX_U32 id_ = rt_->wrapper.rt.texture.id; \
                gX_TraceLog_GFX(gX_LOG_NOTICE, \
                    "RT_FILTER: rt=%s frame=%llu id=%u filter=%d " \
                    "min=%d mag=%d aniso=%d bias=%.4f", #rtField, \
                    (unsigned long long)maindata.frameCount, id_, filter, \
                    gX_RHI_Tex_GetParam(id_, gX_RHI_TEXTURE_2D, \
                        gX_RHI_TEXTURE_MIN_FILTER), \
                    gX_RHI_Tex_GetParam(id_, gX_RHI_TEXTURE_2D, \
                        gX_RHI_TEXTURE_MAG_FILTER), \
                    gX_RHI_Tex_GetParam(id_, gX_RHI_TEXTURE_2D, \
                        gX_RHI_TEXTURE_MAX_ANISOTROPY), \
                    gX_RHI_Tex_GetParamf(id_, gX_RHI_TEXTURE_2D, \
                        gX_RHI_TEXTURE_LOD_BIAS)); \
            } \
        } \
    } while(0)

    //opencode: HDR scene + bloom chain (hdrMSAA excluded: multisample
    //   textures take no sampler/filter params — SetFilter would GL-error)
    SYNC_RT(bloom.hdrScene);
    SYNC_RT(bloom.extract);
    SYNC_RT(bloom.ping);
    SYNC_RT(bloom.pong);
    SYNC_RT(bloom.hdrComposite);
    SYNC_RT(bloom.scene);

    //opencode: planar reflection
    SYNC_RT(reflection.planar);

    //opencode: SSR
    SYNC_RT(ssr.map);
    //ai: GX-I108 — ssr.normalMap is a per-role data target with point sampling;
    //    the global color filter policy must not reach it.

    //opencode: SSAO chain
    SYNC_RT(ssao.map);
    SYNC_RT(ssao.blurMap);
    SYNC_RT(ssao.gtaoAccumA);
    SYNC_RT(ssao.gtaoAccumB);
    SYNC_RT(ssao.ssgiMap);
    SYNC_RT(ssao.ssgiBlurMap);
    SYNC_RT(ssao.ssgiAccumA);
    SYNC_RT(ssao.ssgiAccumB);

    //opencode: refraction background
    SYNC_RT(debugVis.refractionBg);

    //opencode: god ray gen map
    SYNC_RT(godray.genMap);

    //opencode: volumetric fog gen map
    SYNC_RT(fogVolume.genMap);

    //opencode: motion blur
    SYNC_RT(motionBlur.map);

    //opencode: DOF chain
    SYNC_RT(dof.cocMap);
    SYNC_RT(dof.blurMap);
    SYNC_RT(dof.blurPing);

    //opencode: TAA chain
    SYNC_RT(taa.historyMap);
    SYNC_RT(taa.resolveMap);

    //opencode: CSM cascade shadow map (array texture — no individual RT to sync)

    //opencode: sun shadow map (stored in maps heap at index 0)
    {
        gX_RendererGFX_RenderTexture *sunMap = (gX_RendererGFX_RenderTexture*)gfx->maps.data;
        if (sunMap && gfx->maps.amount > 0) {
            gX_I32 oldF = sunMap->filter;
            gX_F32 oldB = sunMap->filterLodBias;
            sunMap->filter = filter;
            sunMap->filterLodBias = lodBias;
            if (sunMap->wrapper.loadingState.loaded
                && (oldF != filter || fabsf(oldB - lodBias) > 0.0001f)) {
                if (gfx->sun.camera.map) {
                    //opencode: color only — depth stays GL_NEAREST
                    gX_ApplyTexParamsToGL(gfx->sun.camera.map->texture, filter, lodBias);
                }
            }
        }
    }

#undef SYNC_RT

    //opencode: apply filter + LOD bias to loaded file textures in the textures heap
    {
        GX_HEAP_FOREACH(gfx->textures, gX_RendererGFX_Texture, tex) {
            gX_Texture_Wrapper *tw = &tex->wrapper;
            if (tw->loadingState.loaded) {
                //opencode: use deferred filter change via wrapper
                tw->filter = filter;
                tw->filterChanged = true;
                //opencode: apply LOD bias directly (not tracked by wrapper)
                if (tw->texture.id > 0) {
                    gX_U32 target = gX_RHI_Tex_GetTarget(tw->texture.id);
                    if (target == 0) target = gX_RHI_TEXTURE_2D;
                    if (target != gX_RHI_TEXTURE_2D_MULTISAMPLE)
                        gX_RHI_Tex_Paramf(tw->texture.id, (gX_I32)target,
                            gX_RHI_TEXTURE_LOD_BIAS, lodBias);
                }
            }
        }
    }

    //opencode: apply to GFX-owned textures (detail map, cookie fallback)
    if (gfx->detail.map.id > 0) {
        gX_ApplyTexParamsToGL(gfx->detail.map, filter, lodBias);
    }
    if (gfx->common.cookieFallback.id > 0) {
        gX_ApplyTexParamsToGL(gfx->common.cookieFallback, filter, lodBias);
    }
}

gX_Texture gX_RendererGFX_Texture_DecodeSRGB(gX_Texture source,
    const gX_I8 *name)
{
    gX_Texture decoded = {0};
    if (source.id == 0 || source.width <= 0 || source.height <= 0)
        return decoded;
    gX_Image image = gX_Image_LoadFromTexture(source);
    if (!image.data || image.width <= 0 || image.height <= 0) {
        gX_Image_Unload(image);
        gX_TraceLog(gX_LOG_WARNING,
            "TEXTURE: sRGB decode skipped id=%u (readback unavailable)",
            source.id);
        return decoded;
    }
    gX_Image_Format(&image, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8);
    if (image.format != PIXELFORMAT_UNCOMPRESSED_R8G8B8A8) {
        gX_Image_Unload(image);
        gX_TraceLog(gX_LOG_WARNING,
            "TEXTURE: sRGB decode skipped id=%u (not RGBA8)", source.id);
        return decoded;
    }
    gX_I32 minFilter = gX_RHI_Tex_GetParam(source.id,
        gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER);
    gX_I32 magFilter = gX_RHI_Tex_GetParam(source.id,
        gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER);
    gX_I32 wrapS = gX_RHI_Tex_GetParam(source.id,
        gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S);
    gX_I32 wrapT = gX_RHI_Tex_GetParam(source.id,
        gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T);
    gX_U32 width = (gX_U32)image.width;
    gX_U32 height = (gX_U32)image.height;
    gX_I32 levels = 1;
    gX_U32 levelWidth = width;
    gX_U32 levelHeight = height;
    while (levelWidth > 1 || levelHeight > 1) {
        levelWidth >>= 1;
        levelHeight >>= 1;
        if (levelWidth == 0) levelWidth = 1;
        if (levelHeight == 0) levelHeight = 1;
        levels++;
    }
    gX_U32 id = gX_RHI_Tex_Create2D_ImmutableLevels(width, height, levels,
        gX_RHI_SRGB8_ALPHA8, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE,
        image.data, name);
    gX_Image_Unload(image);
    if (id == 0) {
        gX_TraceLog(gX_LOG_WARNING,
            "TEXTURE: sRGB decode failed id=%u (GPU storage unavailable)",
            source.id);
        return decoded;
    }
    gX_I1 mipOk = 1;
#ifndef GX_LEAN_RELEASE
    if (getenv("GX_T_SRGB_MIP_FAIL")) mipOk = 0;
#endif
    if (levels > 1 && mipOk) {
        while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
        gX_RHI_Tex_GenMipmap(id, gX_RHI_TEXTURE_2D);
        mipOk = gX_RHI_GetError() == gX_RHI_NO_ERROR;
    }
    gX_I32 maxLevel = gX_RHI_Tex_GetParam(id, gX_RHI_TEXTURE_2D,
        gX_RHI_TEXTURE_MAX_LEVEL);
    gX_I32 usedLevels = (mipOk && maxLevel >= levels - 1) ? levels : 1;
    if (usedLevels == 1) {
        gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAX_LEVEL, 0);
        maxLevel = 0;
    }
    gX_I32 outMin = minFilter ? minFilter : gX_RHI_LINEAR;
    if (usedLevels > 1) {
        if (minFilter == gX_RHI_NEAREST
            || minFilter == gX_RHI_NEAREST_MIPMAP_NEAREST
            || minFilter == 0x2702)
            outMin = gX_RHI_NEAREST_MIPMAP_NEAREST;
        else
            outMin = gX_RHI_LINEAR_MIPMAP_LINEAR;
    } else if (outMin == gX_RHI_LINEAR_MIPMAP_LINEAR
        || outMin == gX_RHI_LINEAR_MIPMAP_NEAREST) {
        outMin = gX_RHI_LINEAR;
    } else if (outMin == gX_RHI_NEAREST_MIPMAP_NEAREST
        || outMin == 0x2702) {
        outMin = gX_RHI_NEAREST;
    }
    gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, outMin);
    gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER,
        magFilter ? magFilter : gX_RHI_LINEAR);
    gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S,
        wrapS ? wrapS : gX_RHI_REPEAT);
    gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T,
        wrapT ? wrapT : gX_RHI_REPEAT);
    gX_RHI_Tex_UnitInit();
    decoded.id = id;
    decoded.width = (gX_I32)width;
    decoded.height = (gX_I32)height;
    decoded.mipmaps = usedLevels;
    decoded.format = PIXELFORMAT_UNCOMPRESSED_R8G8B8A8;
    gX_TraceLog(gX_LOG_INFO,
        "TEXTURE: sRGB decode id=%u -> id=%u (%ux%u, %d/%d levels, max=%d)",
        source.id, id, width, height, usedLevels, levels, maxLevel);
    return decoded;
}

gX_I32 gX_RendererGFX_Texture_Init(gX_RendererGFX_Texture *texture) {
    texture->wrapper.loadingState.loadAsap = true;
    //opencode: mirror the RenderTexture_Init guard — a stale loaded=true from
    //   reused heap memory blocked the load (preset textures never loaded).
    texture->wrapper.loadingState.loaded = false;
    texture->wrapper.loadingState.reload = false;
    texture->refCount = 1;
    texture->assetGeneration = 1;
    texture->loadFailed = 0;
    return 0;
}

gX_I32 gX_RendererGFX_Texture_Load(gX_RendererGFX_Texture *texture) {
    if (texture->wrapper.isSkybox) {
        texture->wrapper.texture = gX_Texture_Load_Cubemap(texture->wrapper.path,texture->wrapper.skyboxLayout);
        //ai: failed cubemap loads must remain unavailable to the image background.
        texture->wrapper.loadingState.loaded = texture->wrapper.texture.id > 0;
        texture->loadFailed = texture->wrapper.loadingState.loaded ? 0 : 1;
        texture->wrapper.fallback = 0;
        if (texture->loadFailed) {
            //ai: GX-I108 — latch the failure. Retrying the same missing file
            //    every update only repeats the error; a source/path edit
            //    raises loadAsap again and retries deliberately.
            texture->wrapper.loadingState.loadAsap = 0;
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "TEXTURE: skybox load failed path=%s (retry on source change)",
                texture->wrapper.path);
        }
        return texture->wrapper.loadingState.loaded ? 0 : -1;
    }
    else {
        texture->wrapper.texture = gX_Texture_Load(texture->wrapper.path);
        texture->wrapper.fallback = gX_Texture_LastLoadFallback;
    }
    texture->loadFailed = 0;
    texture->wrapper.loadingState.loaded = true;
    return 0;
}

//opencode: explicitly set loaded=false to prevent uninitialized heap memory from blocking Load
gX_I32 gX_RendererGFX_RenderTexture_Init(gX_RendererGFX_RenderTexture *map) {
    map->wrapper.loadingState.loadAsap = true;
    map->wrapper.loadingState.loaded = false;
    map->wrapper.loadingState.reload = false;
    map->wrapper.width = gX_GFX_SHADOW_CUBE_SIZE; //opencode: increased from 1024 for sharper shadows
    map->wrapper.height = gX_GFX_SHADOW_CUBE_SIZE;
    map->filter = gX_TEXTURE_FILTER_BILINEAR; //opencode: default, overridden by gfx->state.textureFilter
    map->filterLodBias = 0.0f;
    map->dietFormat = 0;
    map->colorOnly = 0;
    map->dietEpoch = gX_RendererGFX_RT_DietEpoch();
    map->loadGeneration = 0;
    map->retireCount = 0;
    map->retiredGeneration = 0;
    map->retiredVramBytes = 0;
    map->retiredFbo = 0;
    map->retiredColor = 0;
    map->retiredDepth = 0;
    map->nameReuseMask = 0;
    return 0;
}

//ai: render-target diet switch. The preset/editor field drives it; the
//   `GX_RT_DIET` audit env overrides both sides of an A/B. Every change bumps
//   the generation so all allocated targets reload on the next update.
static gX_I1 gX_RendererGFX_RT_DietValue = 0;
static gX_U64 gX_RendererGFX_RT_DietGeneration = 1;
static gX_I32 gX_RendererGFX_RT_DietEnv = -1;

gX_I1 gX_RendererGFX_RT_DietEnabled(gX_I0) {
    return gX_RendererGFX_RT_DietValue;
}

gX_I0 gX_RendererGFX_RT_DietSet(gX_I1 enabled) {
    if (gX_RendererGFX_RT_DietEnv < 0) {
        const gX_I8 *hook = getenv("GX_RT_DIET");
        gX_RendererGFX_RT_DietEnv = (hook && hook[0] == '1') ? 1 : 0;
    }
    if (gX_RendererGFX_RT_DietEnv) enabled = 1;
    enabled = enabled ? 1 : 0;
    if (enabled != gX_RendererGFX_RT_DietValue)
        gX_RendererGFX_RT_DietGeneration++;
    gX_RendererGFX_RT_DietValue = enabled;
}

gX_U64 gX_RendererGFX_RT_DietEpoch(gX_I0) {
    return gX_RendererGFX_RT_DietGeneration;
}

//ai: upload layout for the sized internal formats the diet can request.
static gX_I1 gX_RendererGFX_RT_FormatLayout(gX_I32 internalFormat,
    gX_I32 *format, gX_I32 *type) {
    switch (internalFormat) {
        case gX_RHI_R8:         *format = gX_RHI_RED;  *type = gX_RHI_UNSIGNED_BYTE; return 1;
        case gX_RHI_R16F:       *format = gX_RHI_RED;  *type = gX_RHI_FLOAT; return 1;
        case gX_RHI_RG16F:      *format = gX_RHI_RG;   *type = gX_RHI_FLOAT; return 1;
        case gX_RHI_R11G11B10F: *format = gX_RHI_RGB;  *type = gX_RHI_FLOAT; return 1;
        case gX_RHI_RGB10_A2:   *format = gX_RHI_RGBA; *type = gX_RHI_UNSIGNED_INT; return 1;
        case gX_RHI_RGBA8:      *format = gX_RHI_RGBA; *type = gX_RHI_UNSIGNED_BYTE; return 1;
        case gX_RHI_RGBA16F:    *format = gX_RHI_RGBA; *type = gX_RHI_FLOAT; return 1;
        default: return 0;
    }
}

//ai: per-pixel storage estimate for the lab's VRAM row (depth counts as 4B).
static gX_U32 gX_RendererGFX_RT_PixelBytes(gX_I32 internalFormat) {
    switch (internalFormat) {
        case gX_RHI_R8: return 1;
        case gX_RHI_R16F: return 2;
        case gX_RHI_RG16F: return 4;
        case gX_RHI_R11G11B10F: return 4;
        case gX_RHI_RGB10_A2: return 4;
        case gX_RHI_RGBA8: return 4;
        case gX_RHI_RGBA16F: return 8;
        case gX_RHI_RGB16F: return 6;
        default: return 4;
    }
}

//[ai: idea=GX-I301, reason="exact tracked target bytes for synthetic VRAM budget"]
static gX_U32 gX_RendererGFX_RT_MipLevels(gX_U32 width, gX_U32 height) {
    gX_U32 extent = width > height ? width : height;
    gX_U32 levels = 1;
    while (extent > 1) {
        extent >>= 1;
        levels++;
    }
    return levels;
}

static gX_U64 gX_RendererGFX_RT_BytesFor(gX_U32 width, gX_U32 height,
    gX_I32 internalFormat, gX_I1 hasDepth, gX_U32 levels) {
    gX_U64 bytesPerPixel = (gX_U64)gX_RendererGFX_RT_PixelBytes(internalFormat);
    gX_U64 bytes = (gX_U64)width * (gX_U64)height * bytesPerPixel;
    gX_U32 mw = width, mh = height;
    for (gX_U32 level = 1; level < levels; level++) {
        mw = mw > 1 ? mw / 2 : 1;
        mh = mh > 1 ? mh / 2 : 1;
        bytes += (gX_U64)mw * (gX_U64)mh * bytesPerPixel;
    }
    if (hasDepth)
        bytes += (gX_U64)width * (gX_U64)height * 4u;
    return bytes;
}

static gX_U64 gX_RendererGFX_RT_TargetBytes(
    const gX_RendererGFX_RenderTexture *map, gX_I32 internalFormat) {
    gX_U32 levels = 1;
    if (map->wrapper.rt.texture.mipmaps > 1)
        levels = (gX_U32)map->wrapper.rt.texture.mipmaps;
    return gX_RendererGFX_RT_BytesFor((gX_U32)map->wrapper.width,
        (gX_U32)map->wrapper.height, internalFormat,
        map->wrapper.rt.depth.id > 0 ? 1 : 0, levels);
}

static gX_U64 gX_RendererGFX_RT_VramTotal = 0;
static gX_I32 gX_RendererGFX_RT_VramTrace = -1;

gX_U64 gX_RendererGFX_RT_VramBytes(gX_I0) {
    return gX_RendererGFX_RT_VramTotal;
}

gX_I0 gX_RendererGFX_RT_VramReserve(gX_U64 bytes) {
    if (bytes > 0) gX_RendererGFX_RT_VramTotal += bytes;
}

gX_I0 gX_RendererGFX_RT_VramRelease(gX_U64 bytes) {
    gX_RendererGFX_RT_VramTotal = gX_RendererGFX_RT_VramTotal >= bytes
        ? gX_RendererGFX_RT_VramTotal - bytes : 0;
}

#ifndef GX_LEAN_RELEASE
static gX_I0 gX_RendererGFX_RT_DenyLoad(gX_RendererGFX_RenderTexture *map) {
    if (map->wrapper.loadingState.loaded || map->wrapper.rt.id != 0) {
        gX_RendererGFX_RenderTexture_Unload(map);
    } else {
        if (map->wrapper.rt.texture.id != 0
            || map->wrapper.rt.depth.id != 0)
            gX_RenderTexture_Unload(map->wrapper.rt);
        if (map->vramBytes > 0) {
            gX_RendererGFX_RT_VramRelease(map->vramBytes);
            map->vramBytes = 0;
        }
    }
    map->wrapper.rt = (gX_RenderTexture){0};
    map->wrapper.loadingState.loaded = false;
    map->wrapper.loadingState.loadAsap = false;
}

static gX_I1 gX_RendererGFX_RT_VirtualAdmit(
    gX_RendererGFX_RenderTexture *map, gX_U32 width, gX_U32 height,
    gX_I32 internalFormat, gX_I1 hasDepth, gX_U32 levels) {
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (!caps || caps->virtualVramMb <= 0) return 1;
    gX_U64 budget = (gX_U64)caps->virtualVramMb * 1024u * 1024u;
    gX_U64 need = gX_RendererGFX_RT_BytesFor(width, height,
        internalFormat, hasDepth, levels);
    if (gX_RendererGFX_RT_VramTotal + need <= budget) return 1;
    gX_TraceLog_GFX(gX_LOG_WARNING,
        "RT_VIRTUAL: denied target %ux%u need=%.3f MB "
        "used=%.3f MB budget=%.3f MB",
        width, height,
        (gX_F64)need / (1024.0 * 1024.0),
        (gX_F64)gX_RendererGFX_RT_VramTotal / (1024.0 * 1024.0),
        (gX_F64)budget / (1024.0 * 1024.0));
    gX_RendererGFX_RT_DenyLoad(map);
    return 0;
}
#endif

static gX_I0 gX_RendererGFX_RT_TrackVram(gX_RendererGFX_RenderTexture *map,
    gX_I32 internalFormat) {
    gX_U64 bytes = gX_RendererGFX_RT_TargetBytes(map, internalFormat);
    map->vramBytes = bytes;
    gX_RendererGFX_RT_VramTotal += bytes;
    if (gX_RendererGFX_RT_VramTrace < 0) {
        const gX_I8 *hook = getenv("GX_RT_MEMORY");
        gX_RendererGFX_RT_VramTrace = (hook && hook[0] == '1') ? 1 : 0;
    }
    if (gX_RendererGFX_RT_VramTrace)
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "RT_MEMORY: +%.3f MB (%ux%u fmt=0x%x depth=%u) total %.3f MB",
            (gX_F64)bytes / (1024.0 * 1024.0), map->wrapper.width,
            map->wrapper.height, internalFormat,
            map->wrapper.rt.depth.id > 0 ? 1u : 0u,
            (gX_F64)gX_RendererGFX_RT_VramTotal / (1024.0 * 1024.0));
}

//ai: a render target is usable only when its handles exist, its color/depth
//    attachments are distinct and the bound framebuffer is complete. The
//    legacy loader logs incomplete FBOs but still returns the handles, so this
//    admission check is the authoritative gate before setting loaded=true.
static gX_I1 gX_RendererGFX_RT_IsUsable(
    const gX_RendererGFX_RenderTexture *map) {
    if (!map) return 0;
    const gX_RenderTexture *rt = &map->wrapper.rt;
    if (rt->id == 0 || rt->texture.id == 0) return 0;
    if (rt->depth.id != 0 && rt->depth.id == rt->texture.id) return 0;
    if (!map->colorOnly && rt->depth.id == 0) return 0;
    //ai: binding the probe target touches both drawings; restore the real
    //    read and draw bindings separately so a split read/draw caller is not
    //    silently collapsed to the draw binding.
    gX_RHI_FBO previousDraw = gX_RHI_GetDrawFBOResolved();
    gX_RHI_FBO previousRead = gX_RHI_GetReadFBOResolved();
    gX_RHI_BindFBO((gX_RHI_FBO)rt->id);
    gX_I1 complete = gX_RHI_FBO_IsComplete();
    gX_RHI_BindDrawFBO(previousDraw);
    gX_RHI_BindReadFBO(previousRead);
    return complete;
}

gX_I32 gX_RendererGFX_RenderTexture_Load(gX_RendererGFX_RenderTexture *map) {
    gX_I1 diet = gX_RendererGFX_RT_DietEnabled();
    gX_I1 colorOnly = (diet && map->colorOnly) ? 1 : 0;
    gX_I1 customLoaded = 0;
    gX_I32 requested = diet ? map->dietFormat : 0;
    gX_I32 effectiveFormat = map->hdr ? gX_RHI_RGBA16F : gX_RHI_RGBA8;
    //ai: G02 — MSAA depth resolve needs the scene and multisample depths to
    //    share a sized format; raylib's unsized depth can resolve to 32F.
    if (map->depth24 && !colorOnly) {
        gX_I32 depthColorFormat = map->hdr ? gX_RHI_RGBA16F : gX_RHI_RGBA8;
        gX_I32 depthColorType = map->hdr ? gX_RHI_FLOAT
            : gX_RHI_UNSIGNED_BYTE;
        //ai: G04 — the HDR scene keeps a real mip chain for SSR roughness;
        //    the depth24 immutable path must not silently clamp MAX_LEVEL to 0.
        gX_U32 levels = map->hdr ? gX_RendererGFX_RT_MipLevels(
            (gX_U32)map->wrapper.width,
            (gX_U32)map->wrapper.height) : 1u;
#ifndef GX_LEAN_RELEASE
        if (!gX_RendererGFX_RT_VirtualAdmit(map,
                (gX_U32)map->wrapper.width, (gX_U32)map->wrapper.height,
                depthColorFormat, 1, levels))
            return -1;
#endif
        map->wrapper.rt = gX_RenderTexture_Load_Format_Levels(
            map->wrapper.width, map->wrapper.height, (gX_I32)levels,
            depthColorFormat, gX_RHI_RGBA, depthColorType, 1, "gfx_depth24");
        if (map->wrapper.rt.id != 0) {
            customLoaded = 1;
            effectiveFormat = depthColorFormat;
        }
    }
    if (!customLoaded && diet && (requested || colorOnly)) {
        gX_I32 internalFormat = requested ? requested : effectiveFormat;
        gX_I32 format = 0;
        gX_I32 type = 0;
        if (gX_RendererGFX_RT_FormatLayout(internalFormat, &format, &type)) {
#ifndef GX_LEAN_RELEASE
            if (!gX_RendererGFX_RT_VirtualAdmit(map,
                    (gX_U32)map->wrapper.width,
                    (gX_U32)map->wrapper.height, internalFormat,
                    colorOnly ? 0 : 1, 1))
                return -1;
#endif
            map->wrapper.rt = gX_RenderTexture_Load_Format(
                map->wrapper.width, map->wrapper.height,
                internalFormat, format, type, colorOnly ? 0 : 1, "gfx_rt_diet");
            if (map->wrapper.rt.id != 0) {
                customLoaded = 1;
                effectiveFormat = internalFormat;
            } else if (requested) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "RT_DIET: format 0x%x unavailable; legacy fallback", requested);
            }
        }
    }
    //ai: a reload leaves a stale non-zero rt.id behind Unload, so success is
    //   tracked explicitly instead of probing the old handle.
    if (!customLoaded) {
        gX_I32 legacyFormat = map->hdr ? gX_RHI_RGBA16F : gX_RHI_RGBA8;
#ifndef GX_LEAN_RELEASE
        if (!gX_RendererGFX_RT_VirtualAdmit(map,
                (gX_U32)map->wrapper.width, (gX_U32)map->wrapper.height,
                legacyFormat, 1, 1))
            return -1;
#endif
        if (map->hdr) map->wrapper.rt = gX_RenderTexture_Load_HDR(map->wrapper.width, map->wrapper.height);
        else          map->wrapper.rt = gX_RenderTexture_Load(map->wrapper.width, map->wrapper.height);
        effectiveFormat = legacyFormat;
    }
    if (!gX_RendererGFX_RT_IsUsable(map)) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "RT_LOAD: rejected incomplete target %ux%u hdr=%d colorOnly=%d "
            "fbo=%u color=%u depth=%u",
            map->wrapper.width, map->wrapper.height, map->hdr ? 1 : 0,
            map->colorOnly ? 1 : 0, map->wrapper.rt.id,
            map->wrapper.rt.texture.id, map->wrapper.rt.depth.id);
        if (map->wrapper.rt.id != 0 || map->wrapper.rt.texture.id != 0)
            gX_RenderTexture_Unload(map->wrapper.rt);
        map->wrapper.rt = (gX_RenderTexture){0};
        map->wrapper.loadingState.loaded = false;
        map->wrapper.loadingState.loadAsap = false;
        return -1;
    }
#ifndef GX_LEAN_RELEASE
    {
        const gX_RHI_Caps *caps = gX_RHI_GetCaps();
        if (caps && caps->virtualVramMb > 0) {
            gX_U64 budget = (gX_U64)caps->virtualVramMb * 1024u * 1024u;
            gX_U64 need = gX_RendererGFX_RT_TargetBytes(map, effectiveFormat);
            if (gX_RendererGFX_RT_VramTotal + need > budget) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "RT_VIRTUAL: denied target %ux%u need=%.3f MB "
                    "used=%.3f MB budget=%.3f MB",
                    map->wrapper.width, map->wrapper.height,
                    (gX_F64)need / (1024.0 * 1024.0),
                    (gX_F64)gX_RendererGFX_RT_VramTotal / (1024.0 * 1024.0),
                    (gX_F64)budget / (1024.0 * 1024.0));
                gX_RendererGFX_RT_DenyLoad(map);
                return -1;
            }
        }
    }
#endif
    //opencode: wrap + filter setup.
    //   CRITICAL: depth texture MUST use GL_NEAREST filtering. Linear filtering
    //   of depth values interpolates between foreground and background depth at
    //   silhouette edges, producing incorrect intermediate depths that break
    //   SSAO (white occlusion at edges), SSR (stripey reflections), DOF CoC
    //   (wrong blur radius), and TAA (depth rejection fails).
    //   The color texture uses map->filter (from gfx->state.textureFilter).
    if (map->wrapper.rt.depth.id > 0) {
        gX_Texture_SetWrap(map->wrapper.rt.depth, gX_TEXTURE_WRAP_CLAMP);
        gX_Texture_SetFilter(map->wrapper.rt.depth, gX_TEXTURE_FILTER_POINT);
        //opencode: ensure depth texture returns raw depth, not shadow comparison result.
        //   rlgl may set GL_TEXTURE_COMPARE_MODE = GL_COMPARE_R_TO_TEXTURE on depth
        //   textures (for shadow map samplers), causing sampler2D reads to return 0/1.
        //ai: multisample targets reject the 2D target/compare parameters.
        if (gX_RHI_Tex_GetTarget(map->wrapper.rt.depth.id)
                != gX_RHI_TEXTURE_2D_MULTISAMPLE) {
            gX_RHI_Tex_Param(map->wrapper.rt.depth.id, gX_RHI_TEXTURE_2D,
                gX_RHI_TEXTURE_COMPARE_MODE, gX_RHI_NONE);
        }
    }
    gX_Texture_SetWrap(map->wrapper.rt.texture, gX_TEXTURE_WRAP_CLAMP);
    if (map->equirect) {
        gX_RHI_Tex_Param(map->wrapper.rt.texture.id, gX_RHI_TEXTURE_2D,
            gX_RHI_TEXTURE_WRAP_S, gX_RHI_REPEAT);
        gX_RHI_Tex_Param(map->wrapper.rt.texture.id, gX_RHI_TEXTURE_2D,
            gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
        if (getenv("GX_EQUIRECT_WRAP_TRACE"))
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "EQUIRECT_WRAP: tex=%u s=%d t=%d",
                map->wrapper.rt.texture.id,
                gX_RHI_Tex_GetParam(map->wrapper.rt.texture.id,
                    gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S),
                gX_RHI_Tex_GetParam(map->wrapper.rt.texture.id,
                    gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T));
    }
    gX_Texture_SetFilter(map->wrapper.rt.texture, map->filter);
    //ai: a target loaded after the policy change must replay the current LOD
    //    bias too, not only the filter mode.
    if (map->wrapper.rt.texture.id > 0)
        gX_RHI_Tex_Paramf(map->wrapper.rt.texture.id, gX_RHI_TEXTURE_2D,
            gX_RHI_TEXTURE_LOD_BIAS, map->filterLodBias);
    if (map->wrapper.rt.id != 0)
        gX_RendererGFX_RT_TrackVram(map, effectiveFormat);

    //opencode: add stencil renderbuffer to HDR scene FBO (for stencil testing)
    //   Re-binds the FBO to attach a stencil renderbuffer alongside the depth texture.
    //opencode: stencil renderbuffer disabled — separate GL_STENCIL_INDEX8
    //   renderbuffer + depth TEXTURE is unsupported on many GL implementations
    //   (FBO becomes incomplete). Planar reflections fall back gracefully.

    map->wrapper.loadingState.loaded = true;
    map->loadGeneration++;
    map->nameReuseMask = 0;
    if (map->retireCount > 0
        && map->retiredGeneration + 1 == map->loadGeneration) {
        if (map->retiredFbo != 0 && map->wrapper.rt.id == map->retiredFbo)
            map->nameReuseMask |= 1u;
        if (map->retiredColor != 0
            && map->wrapper.rt.texture.id == map->retiredColor)
            map->nameReuseMask |= 2u;
        if (map->retiredDepth != 0
            && map->wrapper.rt.depth.id == map->retiredDepth)
            map->nameReuseMask |= 4u;
    }
    //ai: keep the load/reload state machine explicit; a successful load
    //    consumes the request, a resize/diet path raises it again.
    map->wrapper.loadingState.loadAsap = false;
    return 0;
}

gX_I32 gX_RendererGFX_Texture_Unload(gX_RendererGFX_Texture *texture) {
    if (texture->wrapper.loadingState.loaded) gX_Texture_Unload(texture->wrapper.texture);
    texture->wrapper.loadingState.loaded = false;
    return 0;
}

gX_I32 gX_RendererGFX_RenderTexture_Unload(gX_RendererGFX_RenderTexture *map) {
    gX_I1 hadTuple = map->wrapper.loadingState.loaded
        || map->wrapper.rt.id != 0 || map->wrapper.rt.texture.id != 0
        || map->wrapper.rt.depth.id != 0;
    gX_U32 oldFbo = map->wrapper.rt.id;
    gX_U32 oldColor = map->wrapper.rt.texture.id;
    gX_U32 oldDepth = map->wrapper.rt.depth.id;
    gX_U64 oldVram = map->vramBytes;
    //ai: G09 — a stale handle can survive loaded=false after an old resize;
    //    delete it before the next load overwrites it, then clear the tuple.
    if (map->wrapper.loadingState.loaded || map->wrapper.rt.id != 0) {
        gX_RenderTexture_Unload(map->wrapper.rt);
        map->wrapper.rt = (gX_RenderTexture){0};
    }
    //opencode: delete stencil renderbuffer
    if (map->stencilRbo > 0) { gX_RHI_RBO_Delete(map->stencilRbo); map->stencilRbo = 0; }
    if (map->vramBytes > 0) {
        gX_RendererGFX_RT_VramRelease(map->vramBytes);
        map->vramBytes = 0;
    }
    if (hadTuple) {
        map->retireCount++;
        map->retiredGeneration = map->loadGeneration;
        map->retiredFbo = oldFbo;
        map->retiredColor = oldColor;
        map->retiredDepth = oldDepth;
        map->retiredVramBytes = oldVram;
        map->nameReuseMask = 0;
    }
    map->wrapper.loadingState.loaded = false;
    return 0;
}


gX_I0 gX_RendererGFX_Texture_Update(gX_RendererGFX_Texture *texture) {
    if (texture->wrapper.loadingState.loadAsap && maindata.backendLoaded && !(texture->wrapper.loadingState.loaded)) {
        gX_RendererGFX_Texture_Load(texture);
    }
    //ai: GFX owns this lifecycle, so deferred sampler changes cannot depend on the generic wrapper updater.
    if (texture->wrapper.loadingState.loaded && texture->wrapper.texture.id > 0)
    {
        if (texture->wrapper.filterChanged)
        {
            gX_Texture_SetFilter(texture->wrapper.texture, texture->wrapper.filter);
            texture->wrapper.filterChanged = false;
        }
        if (texture->wrapper.wrapChanged)
        {
            gX_Texture_SetWrap(texture->wrapper.texture, texture->wrapper.wrap);
            texture->wrapper.wrapChanged = false;
        }
    }
#ifndef GX_LEAN_RELEASE
    {
        const gX_I8 *zeroPath = getenv("GX_T_TEXTURE_ZERO_ID_PATH");
        if (zeroPath && zeroPath[0]
            && strcmp((const char *)texture->wrapper.path,
                (const char *)zeroPath) == 0) {
            texture->wrapper.texture.id = 0;
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "TEXTURE_ZERO_ID: path=%s", texture->wrapper.path);
        }
    }
#endif
}

gX_I0 gX_RendererGFX_RenderTexture_Update(gX_RendererGFX_RenderTexture *map) {
    //ai: a preset/editor diet toggle invalidates every allocated target; the
    //   reload happens lazily here with the new format requests.
    gX_U64 epoch = gX_RendererGFX_RT_DietEpoch();
    if (map->dietEpoch != epoch) {
        if (map->wrapper.loadingState.loaded)
            gX_RendererGFX_RenderTexture_Unload(map);
        map->wrapper.loadingState.loaded = false;
        map->wrapper.loadingState.loadAsap = true;
        map->wrapper.loadingState.reload = false;
        map->dietEpoch = epoch;
    }
    if (map->wrapper.loadingState.loadAsap && maindata.backendLoaded && !(map->wrapper.loadingState.loaded)) {
        gX_RendererGFX_RenderTexture_Load(map);
    }
}

static gX_I32 gfx_texture_canonical_at(gX_RendererGFX_Texture *tex,
    gX_I8 *out, gX_U32 capacity)
{
    if (!tex) return -1;
    return gX_RendererGFX_Texture_CanonicalPath(tex->wrapper.path, out,
        capacity);
}

gX_I32 gX_RendererGFX_Texture_Find(gX_RendererGFX *gfx, const gX_I8 *path) {
    if (!gfx || !path) return -1;
    gX_I8 canonical[sizeof(((gX_RendererGFX_Texture *)0)->wrapper.path)];
    if (gX_RendererGFX_Texture_CanonicalPath(path, canonical,
            sizeof(canonical)) != 0) return -1;
    for (gX_U32 index = 0; index < gfx->textures.amount; index++) {
        if (!gfx->textures.meta[index].USED) continue;
        gX_RendererGFX_Texture *tex =
            gX_Heap_SeekPtr_Index(&gfx->textures, index);
        if (!tex || tex->wrapper.isSkybox) continue;
        gX_I8 stored[sizeof(((gX_RendererGFX_Texture *)0)->wrapper.path)];
        if (gfx_texture_canonical_at(tex, stored, sizeof(stored)) != 0)
            continue;
        if (strcmp(stored, canonical) == 0) return (gX_I32)index;
    }
    return -1;
}

//opencode: dynamic scene management via heap
gX_I32 gX_RendererGFX_Texture_Add(gX_RendererGFX *gfx, const gX_I8 *path) {
    if (!gfx || !path || !path[0]) return -1;
    gX_I8 canonical[sizeof(((gX_RendererGFX_Texture *)0)->wrapper.path)];
    if (gX_RendererGFX_Texture_CanonicalPath(path, canonical,
            sizeof(canonical)) != 0) return -1;
    gX_I32 existing = gX_RendererGFX_Texture_Find(gfx, canonical);
    if (existing >= 0) {
        gX_RendererGFX_Texture *found =
            gX_Heap_SeekPtr_Index(&gfx->textures, (gX_U32)existing);
        if (found) found->refCount++;
        return existing;
    }
    gX_RendererGFX_Texture *tex = gX_Heap_Add_FirstEmpty_NoPtr(&gfx->textures);
    if (!tex) return -1;
    gX_RendererGFX_Texture_Init(tex);
    strcpy(tex->wrapper.path, canonical);
    return (gX_I32)((gX_U8*)tex - (gX_U8*)gfx->textures.data) / (gX_I32)sizeof(gX_RendererGFX_Texture);
}

gX_I32 gX_RendererGFX_Texture_Retain(gX_RendererGFX *gfx, gX_I32 index) {
    if (!gfx || index < 0 || (gX_U32)index >= gfx->textures.amount) return -1;
    if (!gfx->textures.meta[index].USED) return -1;
    gX_RendererGFX_Texture *tex =
        gX_Heap_SeekPtr_Index(&gfx->textures, (gX_U32)index);
    if (!tex) return -1;
    tex->refCount++;
    return tex->refCount;
}

gX_I32 gX_RendererGFX_Texture_Release(gX_RendererGFX *gfx, gX_I32 index) {
    if (!gfx || index < 0 || (gX_U32)index >= gfx->textures.amount) return -1;
    if (!gfx->textures.meta[index].USED) return -1;
    gX_RendererGFX_Texture *tex =
        gX_Heap_SeekPtr_Index(&gfx->textures, (gX_U32)index);
    if (!tex) return -1;
    if (tex->refCount > 1) {
        tex->refCount--;
        return tex->refCount;
    }
    if (tex->wrapper.loadingState.loaded) gX_RendererGFX_Texture_Unload(tex);
    gX_Heap_Remove_Index_NoPtr(&gfx->textures, (gX_U32)index);
    return 0;
}

gX_I32 gX_RendererGFX_Texture_Remove(gX_RendererGFX *gfx, gX_U32 index) {
    if (index >= gfx->textures.amount) return -1;
    gX_RendererGFX_Texture *tex = gX_Heap_SeekPtr_Index(&gfx->textures, index);
    if (tex && tex->wrapper.loadingState.loaded) gX_RendererGFX_Texture_Unload(tex);
    gX_Heap_Remove_Index_NoPtr(&gfx->textures, index);
    return 0;
}

gX_I32 gX_RendererGFX_Texture_RemoveAll(gX_RendererGFX *gfx) {
    GX_HEAP_FOREACH(gfx->textures, gX_RendererGFX_Texture, tex) {
        if (tex->wrapper.loadingState.loaded) gX_RendererGFX_Texture_Unload(tex);
    }
    GX_HEAP_REMOVE_ALL(gfx->textures);
    return 0;
}
