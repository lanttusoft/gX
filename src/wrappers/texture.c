/**********************************************************************************************
*
*   [gX: src/wrappers/texture.c]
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

#include "wrappers_header.h"
#include "../common/enum.h"
#include "../common/path.h"
#include "texture.h"
#include "../common/config.h"
#include "../main.h"
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#ifndef _WIN32
#include <fcntl.h>
#include <unistd.h>
#endif

#include "../rhi/rhi_tex.h"
#include "../rhi/rhi_fbo.h"
#include "../rhi/rhi.h"
#include "../rhi/rhi_bindless.h"
#include "../rhi/rhi_caps.h"
#include "../rhi/rhi_buffer_audit.h"
#include "../rhi/rhi_state.h"

//opencode: bindless texture support flag — set once at GL init
gX_I1 gX_BindlessSupported = 0;

//opencode: PS1 texture tracker (TIM textures in VRAM)

//opencode: PS2 texture side-table (GS VRAM textures) — non-static for wrappers_ps2.c

//opencode: N64 sprite side-table

//ai: GX-I108 — most recent 2D load was the synthetic fallback, not an asset.
gX_I1 gX_Texture_LastLoadFallback = 0;

//opencode: fallback texture for missing files — 4×4 pink checkerboard
static const gX_U8 g_fallbackTexturePixels[64] = {
    255,0,255,255,  0,0,0,255,   255,0,255,255,  0,0,0,255,
    0,0,0,255,     255,0,255,255,  0,0,0,255,   255,0,255,255,
    255,0,255,255,  0,0,0,255,   255,0,255,255,  0,0,0,255,
    0,0,0,255,     255,0,255,255,  0,0,0,255,   255,0,255,255,
};

//ai: E6 — minimal DDS reader for BC1/BC3/BC4/BC5/BC7 payloads. The encoder
//   writes DX10 headers; legacy fourCC is accepted for BC1/BC3/BC5. The
//   loader returns a zero texture when the GPU lacks the required extension,
//   and the caller falls back to the source PNG.
#define GX_DDS_MAGIC 0x20534444u
#define GX_DDS_DX10  0x30315844u
#define GX_DDS_BC1   0x31545844u
#define GX_DDS_BC3   0x35545844u
#define GX_DDS_BC5   0x32495441u /* ATI2 */
#define GX_DDS_BC4   0x31495441u /* ATI1 */

static gX_I1 gX_Texture_PathEndsWith(const gX_I8 *path, const gX_I8 *suffix) {
    if (!path || !suffix) return 0;
    size_t pathLen = strlen(path), suffixLen = strlen(suffix);
    return pathLen >= suffixLen
        && strcmp(path + pathLen - suffixLen, suffix) == 0;
}

static gX_I1 gX_Texture_DDSFormat(gX_U32 fourCC, gX_U32 dxgi,
    gX_I32 *internalFormat, gX_I32 *blockBytes, gX_I1 *isDX10) {
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    *isDX10 = 0;
    if (fourCC == GX_DDS_DX10) {
        *isDX10 = 1;
        switch (dxgi) {
            case 98: case 99:
                if (!caps->hasBPTC) return 0;
                *internalFormat = dxgi == 99 ? 0x8E8D : 0x8E8C;
                *blockBytes = 16;
                return 1;
            case 83: case 84:
                if (!caps->hasRGTC) return 0;
                *internalFormat = dxgi == 84 ? 0x8DBE : 0x8DBD;
                *blockBytes = 16;
                return 1;
            case 80: case 81:
                if (!caps->hasRGTC) return 0;
                *internalFormat = dxgi == 81 ? 0x8DBC : 0x8DBB;
                *blockBytes = 8;
                return 1;
            case 71: case 72:
                *internalFormat = dxgi == 72 ? 0x8C4D : 0x83F1;
                *blockBytes = 8;
                return 1;
            case 77: case 78:
                *internalFormat = dxgi == 78 ? 0x8C4F : 0x83F3;
                *blockBytes = 16;
                return 1;
            default:
                return 0;
        }
    }
    switch (fourCC) {
        case GX_DDS_BC1:
            *internalFormat = 0x83F1;
            *blockBytes = 8;
            return 1;
        case GX_DDS_BC3:
            *internalFormat = 0x83F3;
            *blockBytes = 16;
            return 1;
        case GX_DDS_BC5:
            if (!caps->hasRGTC) return 0;
            *internalFormat = 0x8DBD;
            *blockBytes = 16;
            return 1;
        case GX_DDS_BC4:
            if (!caps->hasRGTC) return 0;
            *internalFormat = 0x8DBB;
            *blockBytes = 8;
            return 1;
        default:
            return 0;
    }
}

static FILE *gX_Texture_Open_DDS(const gX_I8 *path, long *length) {
    *length = 0;
#ifndef _WIN32
    //ai: O_NONBLOCK makes a FIFO/device candidate harmless; fstat then
    //    admits only a regular file. This closes the stat->fopen hang window.
    int fd = open((const char *)path, O_RDONLY | O_NONBLOCK);
    if (fd < 0) return NULL;
    struct stat info;
    if (fstat(fd, &info) != 0 || !S_ISREG(info.st_mode)) {
        close(fd);
        return NULL;
    }
    FILE *file = fdopen(fd, "rb");
    if (!file) { close(fd); return NULL; }
    *length = (long)info.st_size;
    return file;
#else
    struct stat info;
    if (stat((const char *)path, &info) != 0 || !S_ISREG(info.st_mode))
        return NULL;
    FILE *file = fopen((const char *)path, "rb");
    if (!file) return NULL;
    if (fseek(file, 0, SEEK_END) != 0) { fclose(file); return NULL; }
    *length = ftell(file);
    rewind(file);
    return file;
#endif
}

static gX_I32 gX_Texture_FormatHint(gX_I32 internalFormat);

static gX_Texture gX_Texture_Load_DDS(const gX_I8 *path) {
    gX_Texture result = {0};
    long length = 0;
    FILE *file = gX_Texture_Open_DDS(path, &length);
    if (!file) return result;
    if (length < 128 || length > (long)(64 * 1024 * 1024)) { fclose(file); return result; }
    gX_U8 *data = (gX_U8 *)malloc((size_t)length);
    if (!data) { fclose(file); return result; }
    if (fread(data, 1, (size_t)length, file) != (size_t)length) {
        fclose(file); free(data); return result;
    }
    fclose(file);
    if (*(gX_U32 *)data != GX_DDS_MAGIC) { free(data); return result; }

    gX_U32 height = *(gX_U32 *)(data + 12);
    gX_U32 width = *(gX_U32 *)(data + 16);
    gX_U32 mipmaps = *(gX_U32 *)(data + 28);
    gX_U32 fourCC = *(gX_U32 *)(data + 84);
    gX_I32 internalFormat = 0, blockBytes = 0;
    gX_I1 isDX10 = 0;
    gX_U32 dxgi = 0;
    if (fourCC == GX_DDS_DX10) {
        if (length < 148) { free(data); return result; }
        dxgi = *(gX_U32 *)(data + 128);
        if (*(gX_U32 *)(data + 140) > 1) { free(data); return result; }
    }
    if (!gX_Texture_DDSFormat(fourCC, dxgi, &internalFormat, &blockBytes, &isDX10)) {
        free(data);
        return result;
    }
    if (getenv("GX_T_DDS_FORMAT_TRACE"))
        gX_TraceLog(gX_LOG_NOTICE,
            "DDS_FORMAT: fourCC=0x%x dxgi=%u internal=0x%x block=%d",
            (unsigned)fourCC, (unsigned)dxgi, (unsigned)internalFormat,
            blockBytes);
    if (width == 0 || height == 0 || width > 16384 || height > 16384) {
        free(data); return result;
    }
    if (mipmaps == 0) mipmaps = 1;
    if (mipmaps > 16) mipmaps = 16;
    gX_U32 caps2 = *(gX_U32 *)(data + 112);
    if (caps2 & 0x200u) { free(data); return result; } /* cubemap */
    gX_U32 offset = isDX10 ? 148u : 128u;
    gX_U32 id = gX_RHI_Tex_Gen(gX_RHI_TEXTURE_2D, "dds");
    if (id == 0) { free(data); return result; }
    gX_I1 mipOK = 1;
    for (gX_U32 level = 0; level < mipmaps; level++) {
        gX_U32 mipW = width >> level; if (mipW == 0) mipW = 1;
        gX_U32 mipH = height >> level; if (mipH == 0) mipH = 1;
        gX_U32 blocksX = (mipW + 3) / 4;
        gX_U32 blocksY = (mipH + 3) / 4;
        gX_U32 imageSize = blocksX * blocksY * (gX_U32)blockBytes;
        if (offset + imageSize > (gX_U32)length) { mipOK = 0; break; }
        if (gX_RHI_Tex_Compressed2D(id, (gX_I32)level, internalFormat,
                (gX_I32)mipW, (gX_I32)mipH, (gX_I32)imageSize,
                data + offset) != 0) {
            mipOK = 0;
            break;
        }
        offset += imageSize;
    }
    free(data);
    if (!mipOK) {
        gX_RHI_Tex_Delete(id);
        return result;
    }
    //ai: one-level DDS payloads get a runtime mip chain; a partial chain is
    //   clamped to the levels actually present so sampling cannot go
    //   incomplete. Generated levels are accepted only on a GL-clean call.
    gX_I1 mipGenerated = 0;
    if (mipmaps == 1 && (width > 1 || height > 1)) {
        gX_U32 levels = 1, mipW = width, mipH = height;
        while (mipW > 1 || mipH > 1) {
            mipW >>= 1;
            mipH >>= 1;
            if (mipW == 0) mipW = 1;
            if (mipH == 0) mipH = 1;
            levels++;
        }
        gX_I1 mipOk = 1;
#ifndef GX_LEAN_RELEASE
        if (getenv("GX_T_DDS_MIP_FAIL")) mipOk = 0;
#endif
        if (mipOk) {
            while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
            gX_RHI_Tex_GenMipmap(id, gX_RHI_TEXTURE_2D);
            mipOk = gX_RHI_GetError() == gX_RHI_NO_ERROR;
        }
        if (mipOk) {
            mipmaps = levels;
            mipGenerated = 1;
            gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D,
                gX_RHI_TEXTURE_MAX_LEVEL, (gX_I32)(levels - 1));
        } else {
            mipmaps = 1;
            gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D,
                gX_RHI_TEXTURE_MAX_LEVEL, 0);
        }
    } else {
        gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAX_LEVEL,
            (gX_I32)(mipmaps > 0 ? mipmaps - 1 : 0));
    }
    gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER,
        mipmaps > 1 ? gX_RHI_LINEAR_MIPMAP_LINEAR : gX_RHI_LINEAR);
    gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER,
        gX_RHI_LINEAR);
    gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S,
        gX_RHI_REPEAT);
    gX_RHI_Tex_Param(id, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T,
        gX_RHI_REPEAT);
    result.id = id;
    result.width = (gX_I32)width;
    result.height = (gX_I32)height;
    //ai: creation binds through raw GL; resync raylib's texture state so a
    //   later rlEnableTexture() cannot skip a rebind and sample this texture.
    rlActiveTextureSlot(0);
    rlEnableTexture(id);
    rlEnableTexture(0);
    //ai: and invalidate the RHI unit shadow for the same reason.
    gX_RHI_Tex_UnitInit();
    result.mipmaps = (gX_I32)mipmaps;
    result.format = gX_Texture_FormatHint(internalFormat);
    gX_TraceLog(gX_LOG_INFO, "DDS: loaded %s (%ux%u, %u mips, fmt 0x%x)",
        path, width, height, mipmaps, (unsigned)internalFormat);
    gX_TraceLog(gX_LOG_NOTICE,
        "DDS_MIPS: id=%u declared=%u generated=%d maxLevel=%d hint=0x%x",
        id, mipmaps, (gX_I32)mipGenerated,
        gX_RHI_Tex_GetParam(id, gX_RHI_TEXTURE_2D,
            gX_RHI_TEXTURE_MAX_LEVEL), (unsigned)result.format);
    return result;
}

static gX_I1 gX_Texture_DDSSidecar(const gX_I8 *path, gX_I8 *out, size_t outSize) {
    if (!gX_Texture_PathEndsWith(path, ".png")) return 0;
    size_t length = strlen(path);
    if (length + 5 >= outSize) return 0;
    memcpy(out, path, length - 4);
    memcpy(out + length - 4, ".dds", 5);
    struct stat info;
    return stat(out, &info) == 0 && S_ISREG(info.st_mode);
}

gX_Texture gX_Texture_Load(const gX_I8 *path) {
    gX_Texture_LastLoadFallback = 0;
    gX_I8 resolved[1024];
    const gX_I8 *loadPath = path;
    //ai: external preset asset resolution; fail closed on root escapes.
    gX_I32 overrideResult = gX_Path_ResolveOverride("texture", path, resolved,
        sizeof(resolved));
    if (overrideResult < 0) {
        gX_TraceLog(gX_LOG_ERROR, "TEXTURE: refused unsafe asset path '%s'",
            path ? (const char *)path : "?");
        gX_Texture_LastLoadFallback = 1;
        return gX_Texture_LoadFromData(4, 4, g_fallbackTexturePixels);
    }
    if (overrideResult > 0) {
        loadPath = resolved;
        gX_TraceLog(gX_LOG_TRACE, "TEXTURE: external resolve '%s' -> '%s'",
            path ? (const char *)path : "?", (const char *)loadPath);
    }
    //ai: E6 — prefer a sibling .dds sidecar unless the audit hook disables
    //   it; a failed/unsupported compressed load falls back to the backend.
    gX_Texture textu = {0};
    gX_I8 ddsPath[1024] = {0};
    const gX_I8 *override = getenv("GX_NO_TEXTURE_DDS");
    gX_I1 allowDDS = !(override && override[0] == '1');
    if (allowDDS && loadPath) {
        if (gX_Texture_PathEndsWith(loadPath, ".dds")) {
            snprintf(ddsPath, sizeof(ddsPath), "%s", loadPath);
        } else if (overrideResult > 0) {
            //ai: a sidecar under an external root must pass the same
            //    containment check as the primary path; do not follow a
            //    sibling symlink outside that root.
            gX_I8 relativeDds[1024] = {0};
            if (gX_Texture_DDSSidecar(path, relativeDds,
                    sizeof(relativeDds))) {
                gX_I8 resolvedDds[1024] = {0};
                gX_I32 ddsResult = gX_Path_ResolveOverride("texture",
                    relativeDds, resolvedDds, sizeof(resolvedDds));
                if (ddsResult > 0)
                    snprintf(ddsPath, sizeof(ddsPath), "%s", resolvedDds);
                else if (ddsResult < 0)
                    gX_TraceLog(gX_LOG_WARNING,
                        "TEXTURE: refused unsafe DDS sidecar '%s'",
                        (const char *)relativeDds);
            }
        } else if (!gX_Texture_DDSSidecar(loadPath, ddsPath,
                sizeof(ddsPath))) {
            ddsPath[0] = '\0';
        }
        if (ddsPath[0]) textu = gX_Texture_Load_DDS(ddsPath);
    }
    if (textu.id == 0) {
        //opencode: D12 — backend loader (raylib_Texture_Load handles the GLFW
        //   immutable-storage re-upload internally)
        textu = raylib_Texture_Load(loadPath);
    }
    //opencode: v0.3.8 - guest fallback: registered guest roots may carry the
    //   texture when gX's own resources lack it (loaded from GX_ASSETS dirs)
    if (textu.id == 0) {
        const gX_I8 *guest = gX_Path_GuestFallback("texture", loadPath);
        if (guest) {
            gX_TraceLog(gX_LOG_INFO, "Texture guest fallback '%s' -> '%s'", loadPath ? loadPath : "?", guest);
            textu = raylib_Texture_Load(guest);
        }
    }
    //opencode: fallback — if load failed (id==0), generate pink checkerboard
    if (textu.id == 0) {
        gX_TraceLog(gX_LOG_WARNING, "Texture load failed: %s — using fallback checkerboard", path ? path : "?");
        gX_Texture_LastLoadFallback = 1;
        textu = gX_Texture_LoadFromData(4, 4, g_fallbackTexturePixels);
    }
    return textu;
}

gX_Texture gX_Texture_Load_Cubemap(const gX_I8 *path, gX_I32 layout) {
    gX_I8 resolved[1024];
    const gX_I8 *loadPath = path;
    gX_I32 overrideResult = gX_Path_ResolveOverride("texture", path, resolved,
        sizeof(resolved));
    if (overrideResult < 0) return (gX_Texture){0};
    if (overrideResult > 0) loadPath = resolved;
    //opencode: D12 — backend loader
    gX_Texture texture = raylib_Texture_LoadCubemap(loadPath, layout);
    if (texture.id) {
        gX_RHI_Tex_RegisterTarget(texture.id, gX_RHI_TEXTURE_CUBE_MAP);
    }
    return texture;
}

gX_I0 gX_Texture_Unload(gX_Texture tex) {
    //ai: forget the GL target too; texture IDs are reused after deletion and a
    //   stale cube/array mapping would misroute later filter/wrap calls.
    if (tex.id) gX_RHI_Tex_UnregisterTarget(tex.id);
    //opencode: D12 — backend loader
    raylib_Texture_Unload(tex);
}

gX_I0 gX_Texture_SetFilter(gX_Texture texture, gX_I32 filter) {
    //ai: raylib's SetTextureFilter always binds GL_TEXTURE_2D. Route known
    //   cubemap/array targets through the target-aware RHI instead; the old
    //   path made raylib cubemap filtering emit GL_INVALID_OPERATION
    //   "target doesn't match".
    gX_U32 target = gX_RHI_Tex_GetTarget(texture.id);
    if (target == gX_RHI_TEXTURE_2D_MULTISAMPLE) return;
    gX_F32 maxAnisotropy = 1.0f;
    if (texture.id > 0) {
        maxAnisotropy = gX_RHI_GetCaps()->maxAnisotropy;
        if (maxAnisotropy < 1.0f) maxAnisotropy = 1.0f;
    }
    //ai: raylib's 2D anisotropic branch sets only the anisotropy limit and
    //    leaves the loader's nearest min/mag in place. Route anisotropic 2D
    //    through the RHI min/mag path below; keep raylib for point/bilinear/
    //    trilinear, where its min/mag handling is correct.
    if ((target == 0 || target == gX_RHI_TEXTURE_2D)
        && filter < gX_TEXTURE_FILTER_ANISOTROPIC_4X) {
        raylib_Texture_SetFilter(texture, filter);
        //ai: raylib's point/bilinear/trilinear branches never clear a previous
        //    anisotropy limit; reset the same object so a downgrade is total.
        if (texture.id && maxAnisotropy > 1.0f)
            gX_RHI_Tex_Paramf(texture.id, gX_RHI_TEXTURE_2D,
                gX_RHI_TEXTURE_MAX_ANISOTROPY, 1.0f);
        return;
    }
    if (target == 0) target = gX_RHI_TEXTURE_2D;
    gX_I32 minFilter = 0;
    gX_I32 magFilter = 0;
    gX_I32 anisotropy = 1;
    switch (filter) {
        case gX_TEXTURE_FILTER_POINT:
            minFilter = texture.mipmaps > 1
                ? gX_RHI_NEAREST_MIPMAP_NEAREST : gX_RHI_NEAREST;
            magFilter = gX_RHI_NEAREST;
            break;
        case gX_TEXTURE_FILTER_BILINEAR:
            minFilter = texture.mipmaps > 1
                ? gX_RHI_LINEAR_MIPMAP_NEAREST : gX_RHI_LINEAR;
            magFilter = gX_RHI_LINEAR;
            break;
        case gX_TEXTURE_FILTER_TRILINEAR:
            minFilter = texture.mipmaps > 1
                ? gX_RHI_LINEAR_MIPMAP_LINEAR : gX_RHI_LINEAR;
            magFilter = gX_RHI_LINEAR;
            break;
        case gX_TEXTURE_FILTER_ANISOTROPIC_4X:
        case gX_TEXTURE_FILTER_ANISOTROPIC_8X:
        case gX_TEXTURE_FILTER_ANISOTROPIC_16X:
            //ai: anisotropic filtering is trilinear plus the anisotropy limit;
            //    it must also set min/mag or the texture keeps the loader's
            //    point filter (the "nearest normal map" regression).
            minFilter = texture.mipmaps > 1
                ? gX_RHI_LINEAR_MIPMAP_LINEAR : gX_RHI_LINEAR;
            magFilter = gX_RHI_LINEAR;
            anisotropy = filter == gX_TEXTURE_FILTER_ANISOTROPIC_4X ? 4
                : (filter == gX_TEXTURE_FILTER_ANISOTROPIC_8X ? 8 : 16);
            if ((gX_F32)anisotropy > maxAnisotropy)
                anisotropy = (gX_I32)maxAnisotropy;
            break;
        default: return;
    }
    if (minFilter) {
        gX_RHI_Tex_Param(texture.id, (gX_I32)target,
            gX_RHI_TEXTURE_MIN_FILTER, minFilter);
        gX_RHI_Tex_Param(texture.id, (gX_I32)target,
            gX_RHI_TEXTURE_MAG_FILTER, magFilter);
        //ai: always write the limit, including 1 for a non-anisotropic
        //    downgrade, so no object keeps a stale anisotropy multiplier.
        if (maxAnisotropy > 1.0f)
            gX_RHI_Tex_Paramf(texture.id, (gX_I32)target,
                gX_RHI_TEXTURE_MAX_ANISOTROPY, (gX_F32)anisotropy);
    }
}

gX_I0 gX_Texture_SetWrap(gX_Texture texture, gX_I32 wrap) {
    //ai: same target rule as filtering; multisample render targets do not
    //   support sampler wrap state.
    gX_U32 target = gX_RHI_Tex_GetTarget(texture.id);
    if (target == gX_RHI_TEXTURE_2D_MULTISAMPLE) return;
    if (target == 0 || target == gX_RHI_TEXTURE_2D) {
        raylib_Texture_SetWrap(texture, wrap);
        return;
    }
    gX_I32 value = 0;
    switch (wrap) {
        case gX_TEXTURE_WRAP_REPEAT: value = gX_RHI_REPEAT; break;
        case gX_TEXTURE_WRAP_CLAMP: value = gX_RHI_CLAMP_TO_EDGE; break;
        case gX_TEXTURE_WRAP_MIRROR_REPEAT: value = gX_RHI_MIRRORED_REPEAT; break;
        case gX_TEXTURE_WRAP_MIRROR_CLAMP: value = gX_RHI_MIRROR_CLAMP_TO_EDGE; break;
        default: return;
    }
    gX_RHI_Tex_Param(texture.id, (gX_I32)target,
        gX_RHI_TEXTURE_WRAP_S, value);
    gX_RHI_Tex_Param(texture.id, (gX_I32)target,
        gX_RHI_TEXTURE_WRAP_T, value);
    //ai: GX-I108 — a cubemap has a third wrap axis; leaving R at the loader
    //    default makes an S/T clamp asymmetric at face corners.
    if (target == gX_RHI_TEXTURE_CUBE_MAP)
        gX_RHI_Tex_Param(texture.id, (gX_I32)target,
            gX_RHI_TEXTURE_WRAP_R, value);
}

//opencode: gX_Texture_Draw, Draw_At, Draw_Fullscreen, Draw_Sprite
//   implemented after the RT tracker below.

//opencode: create texture from raw RGBA8888 pixel data
gX_Texture gX_Texture_LoadFromData(gX_U32 width, gX_U32 height, const gX_U8 *data) {
    Image img = { 0 };
    img.data = (void*)data;
    img.width = (int)width;
    img.height = (int)height;
    img.mipmaps = 1;
    img.format = PIXELFORMAT_UNCOMPRESSED_R8G8B8A8;
    //opencode: D12 — backend loader
    gX_Image gimg = gX_Image_ConvertFromBackend(img);
    return raylib_Texture_LoadFromImage(gimg);
//opencode: PS2 — upload RGBA8888 data to GS VRAM
}

//opencode: texture update wrapper for analog CRT threaded processing
gX_I0 gX_Texture_Update(gX_Texture texture, const gX_I0 *pixels) {
    raylib_Texture_Update(texture, pixels);
}

//opencode: RT texture ID tracker — auto-invert for render textures
//ai: GX-I171 — the parallel byte marks targets created through the RHI so
//    their teardown can evict target/unit/FBO bookkeeping instead of handing
//    the names to raylib's unload path.
static gX_U32 g_rtTextureIds[gX_TEXTURE_RT_TRACKER_MAX];
static gX_U8 g_rtTextureRhi[gX_TEXTURE_RT_TRACKER_MAX];
static gX_U32 g_rtTextureCount = 0;

static gX_I0 gX_Texture_RT_TrackOwnership(gX_U32 texId, gX_I1 rhiOwned) {
    if (texId == 0) return;
    if (g_rtTextureCount >= gX_TEXTURE_RT_TRACKER_MAX) {
        gX_TraceLog(gX_LOG_WARNING, "RT texture tracker full (%d max)", gX_TEXTURE_RT_TRACKER_MAX);
        return;
    }
    g_rtTextureIds[g_rtTextureCount] = texId;
    g_rtTextureRhi[g_rtTextureCount] = rhiOwned ? 1 : 0;
    g_rtTextureCount++;
}

gX_I0 gX_Texture_RT_Track(gX_U32 texId) {
    gX_Texture_RT_TrackOwnership(texId, 0);
}

static gX_I0 gX_Texture_RT_TrackRHI(gX_U32 texId) {
    gX_Texture_RT_TrackOwnership(texId, 1);
}

gX_I0 gX_Texture_RT_Untrack(gX_U32 texId) {
    for (gX_U32 i = 0; i < g_rtTextureCount; i++) {
        if (g_rtTextureIds[i] == texId) {
            --g_rtTextureCount;
            g_rtTextureIds[i] = g_rtTextureIds[g_rtTextureCount];
            g_rtTextureRhi[i] = g_rtTextureRhi[g_rtTextureCount];
            return;
        }
    }
}

static gX_I1 gX_Texture_RT_IsRhiOwned(gX_U32 texId) {
    for (gX_U32 i = 0; i < g_rtTextureCount; i++) {
        if (g_rtTextureIds[i] == texId) return g_rtTextureRhi[i] != 0;
    }
    return 0;
}

gX_I1 gX_Texture_IsRT(gX_U32 texId) {
    for (gX_U32 i = 0; i < g_rtTextureCount; i++) {
        if (g_rtTextureIds[i] == texId) return 1;
    }
    return 0;
}

//opencode: new texture draw API — center-origin convention
gX_I0 gX_Texture_Draw(gX_Texture texture, gX_Texture_Draw_Params params) {
    //opencode: raylib's queued texture quad bypasses the direct RHI bind hooks.
    gX_RHI_BufferAudit_TextureBind(texture.id, 0, gX_RHI_TEXTURE_2D);
    gX_RHI_BufferAudit_Draw((const gX_I8 *)"TextureDraw", 1);
    raylib_Texture_Draw(texture, params);
}

//opencode: draw texture filling the screen (center-origin, fullscreen size)
gX_I0 gX_Texture_Draw_Fullscreen(gX_Texture texture) {
    gX_Texture_Draw_Params p = {
        .dst = {0, 0, (gX_F32)maindata.screenWidth, (gX_F32)maindata.screenHeight},
        .tint = {255, 255, 255, 255},
        .scale = {1.0f, 1.0f}
    };
    gX_Texture_Draw(texture, p);
}

//opencode: draw texture at position at native size
gX_I0 gX_Texture_Draw_At(gX_Texture texture, gX_F32v2 pos) {
    gX_Texture_Draw_Params p = {
        .dst = {pos.x, pos.y, (gX_F32)texture.width, (gX_F32)texture.height},
        .tint = {255, 255, 255, 255},
        .scale = {1.0f, 1.0f}
    };
    gX_Texture_Draw(texture, p);
}

//opencode: sprite draw — center at pos, explicit size, rotation
gX_I0 gX_Texture_Draw_Sprite(gX_Texture texture, gX_F32v2 pos, gX_F32v2 size, gX_F32 rotation) {
    gX_Texture_Draw_Params p = {
        .dst = {pos.x, pos.y, size.x, size.y},
        .tint = {255, 255, 255, 255},
        .scale = {1.0f, 1.0f},
        .rotation = rotation
    };
    gX_Texture_Draw(texture, p);
}

gX_I0 gX_Texture_Draw3D_Params(gX_Texture texture, gX_Texture_Draw_Params params, gX_F32v3 pos) {
    raylib_Texture_Draw3D(texture, params, pos);
}

gX_RenderTexture gX_RenderTexture_Load(gX_U32 width, gX_U32 height) {
    RenderTexture rt = raylib_RenderTexture_Load((gX_I32)width,(gX_I32)height,true,false);
    gX_RenderTexture gxrt = gX_RenderTexture_ConvertFromBackend(rt);
    gX_Texture_RT_Track(gxrt.texture.id);
    //opencode: register backend-created targets for later lifecycle attribution.
    gX_RHI_BufferAudit_RegisterTarget(gxrt.id, gxrt.texture.id, gxrt.depth.id,
        gxrt.texture.width, gxrt.texture.height, NULL);
    return gxrt;
}

//opencode: HDR float16 render texture for bloom/tonemap pipeline
gX_RenderTexture gX_RenderTexture_Load_HDR(gX_U32 width, gX_U32 height) {
    RenderTexture rt = raylib_RenderTexture_Load((gX_I32)width,(gX_I32)height,true,true);
    gX_RenderTexture gxrt = gX_RenderTexture_ConvertFromBackend(rt);
    gX_Texture_RT_Track(gxrt.texture.id);
    //opencode: register HDR backend targets for lifecycle attribution.
    gX_RHI_BufferAudit_RegisterTarget(gxrt.id, gxrt.texture.id, gxrt.depth.id,
        gxrt.texture.width, gxrt.texture.height, NULL);
    return gxrt;
}

//opencode: raylib's RenderTexture2D depth convention (DEPTH_COMPONENT_24BIT).
#define GX_PIXELFORMAT_DEPTH24 19

//ai: GX-I171 — the public gX_Texture format field is a raylib-compatible
//    family hint, not a bit-exact storage descriptor. Map exact layouts where
//    raylib has one; RG16F, R11G11B10F and RGB10_A2 have no exact enum and
//    use the nearest 16F/8-bit family. Unknown formats return 0 rather than
//    inventing a layout.
static gX_I32 gX_Texture_FormatHint(gX_I32 internalFormat)
{
    switch (internalFormat) {
        case gX_RHI_R8:
            return gX_PIXELFORMAT_UNCOMPRESSED_GRAYSCALE;
        case gX_RHI_R16F:
            return gX_PIXELFORMAT_UNCOMPRESSED_R16;
        case gX_RHI_R32F:
            return gX_PIXELFORMAT_UNCOMPRESSED_R32;
        case gX_RHI_RGB8:
            return gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8;
        case gX_RHI_RGBA8:
        case gX_RHI_SRGB8_ALPHA8:
        case gX_RHI_RGB10_A2:
            return gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8;
        case gX_RHI_RG16F:
        case gX_RHI_R11G11B10F:
        case gX_RHI_RGBA16F:
            return gX_PIXELFORMAT_UNCOMPRESSED_R16G16B16A16;
        case gX_RHI_RGB16F:
            return gX_PIXELFORMAT_UNCOMPRESSED_R16G16B16;
        case gX_RHI_RGBA32F:
            return gX_PIXELFORMAT_UNCOMPRESSED_R32G32B32A32;
        default:
            return 0;
    }
}

//ai: format-aware render-target creation. Used by the compression lab's
//   auxiliary-buffer diet: immutable sized storage, an optional depth
//   attachment (most fullscreen targets never read one), and an empty
//   struct on an incomplete FBO so the caller can fall back to the legacy
//   loader instead of rendering into an unusable target.
gX_RenderTexture gX_RenderTexture_Load_Format_Levels(gX_U32 width,
    gX_U32 height, gX_I32 levels, gX_I32 internalFormat, gX_I32 format,
    gX_I32 type, gX_I1 depth, const gX_I8 *name) {
    gX_RenderTexture rt = {0};
    gX_U32 color = gX_RHI_Tex_Create2D_ImmutableLevels(width, height,
        levels, internalFormat, format, type, NULL, name);
    if (!color) return rt;
    gX_U32 depthTex = 0;
    if (depth) {
        depthTex = gX_RHI_Tex_Create2D_Immutable(width, height,
            gX_RHI_DEPTH_COMPONENT24, gX_RHI_DEPTH_COMPONENT,
            gX_RHI_UNSIGNED_INT, NULL, name);
        if (!depthTex) {
            gX_RHI_Tex_Delete(color);
            return rt;
        }
    }
    gX_RHI_FBO fbo = gX_RHI_FBO_Create(color, depthTex, name);
    if (!fbo) {
        gX_RHI_Tex_Delete(color);
        if (depthTex) gX_RHI_Tex_Delete(depthTex);
        return rt;
    }
    //ai: match the legacy loader's opaque-black initialization. Some targets
    //   (TAA history) are sampled before their first authored clear, so
    //   undefined storage would leak into temporal accumulation.
    gX_RHI_ClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    gX_RHI_Clear(gX_RHI_COLOR_BUFFER_BIT);
    gX_RHI_UnbindFBO();
    rt.id = fbo;
    rt.texture.id = color;
    rt.texture.width = (gX_I32)width;
    rt.texture.height = (gX_I32)height;
    rt.texture.mipmaps = levels < 1 ? 1 : levels;
    rt.texture.format = gX_Texture_FormatHint(internalFormat);
    if (depthTex) {
        rt.depth.id = depthTex;
        rt.depth.width = (gX_I32)width;
        rt.depth.height = (gX_I32)height;
        rt.depth.mipmaps = 1;
        rt.depth.format = GX_PIXELFORMAT_DEPTH24;
    }
    gX_Texture_RT_TrackRHI(color);
    gX_RHI_BufferAudit_RegisterTarget(rt.id, color, depthTex, width, height, name);
    return rt;
}

gX_RenderTexture gX_RenderTexture_Load_Format(gX_U32 width, gX_U32 height,
    gX_I32 internalFormat, gX_I32 format, gX_I32 type, gX_I1 depth,
    const gX_I8 *name) {
    return gX_RenderTexture_Load_Format_Levels(width, height, 1,
        internalFormat, format, type, depth, name);
}

gX_I0 gX_RenderTexture_Unload(gX_RenderTexture rt) {
    //ai: GX-I171 — RHI-created formatted targets own their color, depth and
    //    FBO names, so delete them through the RHI tracker. Legacy raylib
    //    targets keep the backend unload path.
    gX_I1 rhiOwned = gX_Texture_RT_IsRhiOwned(rt.texture.id);
    //opencode: release audit metadata with the underlying render target.
    gX_RHI_BufferAudit_UnregisterTarget(rt.id);
    gX_Texture_RT_Untrack(rt.texture.id);
    if (rhiOwned) {
        gX_RHI_FBO_DeleteWithAttachments(rt.id, rt.texture.id, rt.depth.id);
        return;
    }
    //opencode: D12 — backend loader
    raylib_RenderTexture_Unload(rt);
}

gX_I0 gX_RenderTexture_Draw(gX_RenderTexture rt) {
    //opencode: D10 — draw via the RHI texture path (replaces raylib DrawTexture)
    gX_Texture_Draw_Params p = {0};
    p.dst = (gX_Rectangle){0, 0, (gX_F32)rt.texture.width, (gX_F32)rt.texture.height};
    p.scale = (gX_F32v2){1.0f, 1.0f};
    p.tint = (gX_Color){255, 255, 255, 255};
    gX_Texture_Draw(rt.texture, p);
}

//opencode: Texture_Wrapper implementation (moved from common/utils.c)

gX_I0 gX_Texture_Wrapper_Load(gX_Texture_Wrapper *tw) {
    gX_TraceLog(gX_LOG_TRACE3,"Texture_Wrapper_Load");
    if (tw->isSkybox) {
        tw->texture = gX_Texture_Load_Cubemap(tw->path,tw->skyboxLayout);
    }
    else {
        tw->texture = gX_Texture_Load(tw->path);
    }
    tw->loadingState.loaded = true;
}

gX_I0 gX_Texture_Wrapper_Unload(gX_Texture_Wrapper *tw) {
    gX_TraceLog(gX_LOG_TRACE3,"Texture_Wrapper_Unload");
    //opencode: release bindless handle before unloading the GL texture
    if (tw->handleResident && tw->bindlessHandle != 0) {
        gX_Texture_ReleaseHandle(tw->bindlessHandle);
    }
    tw->bindlessHandle = 0;
    tw->handleResident = false;
    gX_Texture_Unload(tw->texture);
    tw->loadingState.loaded = false;
}

gX_I0 gX_Texture_Wrapper_Update(gX_Texture_Wrapper *tw) {
    gX_I1 loadasapstate = (maindata.backendLoaded && tw->loadingState.loadAsap);
    gX_I1 loadbeforestate = false;
    gX_I1 unloadafterstate = false;
    if ((tw->loadingState.load || loadasapstate || loadbeforestate) && !(tw->loadingState.loaded)) {
        gX_Texture_Wrapper_Load(tw);
    }
    if ((tw->loadingState.unload || unloadafterstate) && tw->loadingState.loaded) {
        gX_Texture_Wrapper_Unload(tw);
    }
    if (tw->loadingState.reload && tw->loadingState.loaded) {
        gX_Texture_Wrapper_Unload(tw);
        gX_Texture_Wrapper_Load(tw);
    }
    if (tw->filterChanged && tw->loadingState.loaded) {
        gX_Texture_SetFilter(tw->texture,tw->filter);
        tw->filterChanged = false;
    }
    if (tw->wrapChanged && tw->loadingState.loaded) {
        gX_Texture_SetWrap(tw->texture,tw->wrap);
        tw->wrapChanged = false;
    }

    //opencode: generate bindless handle after texture is first loaded
    if (tw->loadingState.loaded && tw->bindlessHandle == 0 && gX_BindlessSupported && tw->texture.id > 0) {
        tw->bindlessHandle = gX_Texture_GetHandle(tw->texture);
        if (tw->bindlessHandle != 0) {
            gX_Texture_MakeResident(tw->bindlessHandle);
            tw->handleResident = true;
        }
    }
}

//opencode: bindless texture — machinery lives in RHI (rhi_bindless.c);
//   the extension's function pointers are loaded via the backend
//   proc-address callback. These wrappers only delegate.

gX_I0 gX_Bindless_CheckSupport(gX_I0)
{
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (caps && !caps->hasBindless) {
        gX_BindlessSupported = 0;
        return;
    }
    gX_BindlessSupported = gX_RHI_Bindless_Init();
}

gX_U64 gX_Texture_GetHandle(gX_Texture texture)
{
    if (!gX_BindlessSupported || texture.id == 0) return 0;
    return gX_RHI_Bindless_GetHandle(texture.id, 0);
}

gX_I1 gX_Texture_MakeResident(gX_U64 handle)
{
    if (!gX_BindlessSupported) return 0;
    return gX_RHI_Bindless_MakeResident(handle);
}

gX_I0 gX_Texture_ReleaseHandle(gX_U64 handle)
{
    if (!gX_BindlessSupported) return;
    gX_RHI_Bindless_Release(handle);
}

gX_I0 gX_Shader_SetValue_Handle64(gX_Shader shader, gX_I32 loc, gX_U64 handle)
{
    if (loc < 0 || shader.id == 0) return;
    gX_RHI_Shader_Use(shader.id);
    gX_RHI_Bindless_UniformHandle64(loc, handle);
}
