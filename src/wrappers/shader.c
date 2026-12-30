/**********************************************************************************************
* 
*   [wrappers/shader.c]
*   Uses borrowed code from: raylib v5.x
*   All instances are marked with respective labels
*
*   Copyright (c) 2025-2026 lanttu, opencode
* 
*   [raylib]
*   LICENSE: zlib/libpng
*
*   raylib is licensed under an unmodified zlib/libpng license, which is an OSI-certified,
*   BSD-like license that allows static linking with closed source software:
*
*   Copyright (c) 2013-2023 Ramon Santamaria (@raysan5)
*
*   This software is provided "as-is", without any express or implied warranty. In no event
*   will the authors be held liable for any damages arising from the use of this software.
*
*   Permission is granted to anyone to use this software for any purpose, including commercial
*   applications, and to alter it and redistribute it freely, subject to the following restrictions:
*
*     1. The origin of this software must not be misrepresented; you must not claim that you
*     wrote the original software. If you use this software in a product, an acknowledgment
*     in the product documentation would be appreciated but is not required.
*
*     2. Altered source versions must be plainly marked as such, and must not be misrepresented
*     as being the original software.
*
*     3. This notice may not be removed or altered from any source distribution.
*
**********************************************************************************************/
//lanttu: original wrapper for raylib shader functions
#include "wrappers_header.h"
#include "file.h"
#include "shader.h"
#include "../../rhi/rhi_gl.h"
#include "../common/error.h"
#include "text.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "../common/platform.h"
#include "../common/shader_compiler.h"
#include "../common/text.h"
#include "../common/utils/shader.h"
#include "../rhi/rhi.h"
#include "../rhi/rhi_tex.h"
#include "../rhi/rhi_buffer_audit.h"
#include "../main.h"


//opencode: GL program binary cache — skip the driver compile on warm starts.
//   Keyed by the processed source (includes/defines already expanded), the
//   driver identity and the compiler mode; a stale entry can never shadow an
//   edited shader because the key changes with the source text.
#define GX_SHADER_CACHE_MAGIC   0x47534843u /* GSHC */
#define GX_SHADER_CACHE_VERSION 1u
#define GX_SHADER_CACHE_MAX     (8u * 1024u * 1024u)
#define GX_SHADER_CACHE_DIR     "gx_shader_cache"

//opencode: compute a simple hash of the GL driver identifier string.
//   Used to invalidate shader binary caches when the GPU driver changes.
//   DJB2a hash — simple, fast, good enough for cache invalidation.
static gX_U64 gX_Shader_DriverHash(gX_I0)
{
    const gX_I8 *renderer = (const gX_I8*)gX_RHI_GetString(gX_RHI_RENDERER);
    const gX_I8 *version  = (const gX_I8*)gX_RHI_GetString(gX_RHI_VERSION);
    if (!renderer || !version) return 0;

    gX_U64 hash = 5381;
    for (const gX_I8 *p = renderer; *p; p++)
        hash = ((hash << 5) + hash) ^ (gX_U8)*p;
    for (const gX_I8 *p = version; *p; p++)
        hash = ((hash << 5) + hash) ^ (gX_U8)*p;
    return hash;
}

static gX_U64 gX_Shader_HashBytes(gX_U64 hash, const void *data, gX_U64 len)
{
    const gX_U8 *bytes = (const gX_U8*)data;
    for (gX_U64 i = 0; i < len; i++) {
        hash ^= bytes[i];
        hash *= 1099511628211ULL;
    }
    return hash;
}

static gX_U64 gX_Shader_HashString(gX_U64 hash, const gX_I8 *text)
{
    gX_U64 len = text ? (gX_U64)strlen((const char *)text) + 1 : 0;
    hash = gX_Shader_HashBytes(hash, &len, sizeof(len));
    if (len) hash = gX_Shader_HashBytes(hash, text, len);
    return hash;
}

//ai: processed source + driver + dialect fully determine the program. A
//   compiler version bump or a key-format change invalidates old entries.
static gX_U64 gX_Shader_CacheKey(const gX_I8 *vertSrc, const gX_I8 *fragSrc)
{
    gX_U64 hash = 1469598103934665603ULL;
    gX_U32 version = GX_SHADER_CACHE_VERSION;
    gX_U64 driver = gX_Shader_DriverHash();
    gX_U32 mode = 0;
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (caps && caps->isGLES) mode |= 1u;
    if (gX_Shader_Compiler_IsVulkanMode()) mode |= 2u;
    mode |= (gX_U32)(gX_Shader_Compiler_DesktopLegacyGLSL() & 0xffff) << 8;
    hash = gX_Shader_HashBytes(hash, &version, sizeof(version));
    hash = gX_Shader_HashBytes(hash, &driver, sizeof(driver));
    hash = gX_Shader_HashBytes(hash, &mode, sizeof(mode));
    hash = gX_Shader_HashString(hash, vertSrc);
    hash = gX_Shader_HashString(hash, fragSrc);
    return hash;
}

static gX_I1 gX_Shader_CacheEnabled(gX_I0)
{
    static gX_I32 enabled = -1;
    if (enabled < 0) {
        const gX_I8 *guard = getenv("GX_NO_SHADER_CACHE");
        enabled = !(guard && guard[0] && guard[0] != '0');
    }
    return enabled ? 1 : 0;
}

static gX_I1 gX_Shader_TimingEnabled(gX_I0)
{
    static gX_I32 enabled = -1;
    if (enabled < 0) {
        const gX_I8 *trace = getenv("GX_SHADER_TIME");
        enabled = (trace && trace[0] && trace[0] != '0') ? 1 : 0;
    }
    return enabled ? 1 : 0;
}

static gX_F64 gX_Shader_Now(gX_I0)
{
    return gX_Platform_MonotonicSeconds();
}

static gX_I1 gX_Shader_CachePath(gX_U64 key, gX_I8 *out, gX_U32 size, gX_I1 create)
{
    const gX_I8 *work = gX_Directory_Working_Get();
    const gX_I8 *override = getenv("GX_SHADER_CACHE_DIR");
    gX_I8 directory[1024];
    gX_I32 written;
    if (!out || size < 32) return false;
    if (override && override[0]) {
        //ai: GX-I178 — keep disposable shader cache state out of the repo.
        written = snprintf((char *)directory, sizeof(directory), "%s",
            (const char *)override);
    } else {
        if (!work) return false;
        written = snprintf((char *)directory, sizeof(directory), "%s/%s",
            (const char *)work, GX_SHADER_CACHE_DIR);
    }
    if (written <= 0 || written >= (gX_I32)sizeof(directory)) return false;
    if (create) gX_Platform_MakeDirectory((const gX_I8 *)directory);
    written = snprintf((char *)out, size, "%s/%016llx.bin",
        (const char *)directory, (unsigned long long)key);
    return written > 0 && written < (gX_I32)size;
}

static gX_I1 gX_Shader_SaveBinary(gX_U32 progId, const gX_I8 *vertSrc, const gX_I8 *fragSrc)
{
    if (!progId || !fragSrc || !gX_Shader_CacheEnabled()) return false;
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (!caps || !caps->hasProgramBinary) return false;
    gX_I32 binLen = 0;
    gX_RHI_GetProgramiv(progId, gX_RHI_PROGRAM_BINARY_LENGTH, &binLen);
    if (binLen <= 0 || (gX_U32)binLen > GX_SHADER_CACHE_MAX) return false;
    gX_U8 *bin = (gX_U8*)malloc((gX_U64)binLen);
    if (!bin) return false;
    gX_U32 format = 0;
    gX_RHI_GetProgramBinary(progId, (gX_U32)binLen, NULL, &format, bin);
    gX_U64 key = gX_Shader_CacheKey(vertSrc, fragSrc);
    gX_I8 path[1200];
    gX_I8 temporary[1280];
    if (!gX_Shader_CachePath(key, path, sizeof(path), 1)) {
        free(bin);
        return false;
    }
    //ai: parallel audits can compile the same shader; publish the entry with
    //   an atomic rename so a reader never sees a partial binary.
    snprintf((char *)temporary, sizeof(temporary), "%s.tmp.%ld",
        (const char *)path, (long)getpid());
    FILE *file = fopen((const char *)temporary, "wb");
    if (!file) { free(bin); return false; }
    gX_U32 magic = GX_SHADER_CACHE_MAGIC;
    gX_U32 version = GX_SHADER_CACHE_VERSION;
    gX_U32 length = (gX_U32)binLen;
    gX_U64 driver = gX_Shader_DriverHash();
    fwrite(&magic, sizeof(magic), 1, file);
    fwrite(&version, sizeof(version), 1, file);
    fwrite(&driver, sizeof(driver), 1, file);
    fwrite(&key, sizeof(key), 1, file);
    fwrite(&format, sizeof(format), 1, file);
    fwrite(&length, sizeof(length), 1, file);
    size_t wrote = fwrite(bin, 1, (size_t)length, file);
    fclose(file);
    free(bin);
    if (wrote != (size_t)length) {
        remove((const char *)temporary);
        return false;
    }
    if (rename((const char *)temporary, (const char *)path) != 0) {
        remove((const char *)temporary);
        return false;
    }
    return true;
}

static gX_U32 gX_Shader_TryLoadBinary(const gX_I8 *vertSrc, const gX_I8 *fragSrc)
{
    if (!fragSrc || !gX_Shader_CacheEnabled()) return 0;
    gX_U64 key = gX_Shader_CacheKey(vertSrc, fragSrc);
    gX_I8 path[1200];
    if (!gX_Shader_CachePath(key, path, sizeof(path), 0)) return 0;
    FILE *file = fopen((const char *)path, "rb");
    if (!file) return 0;

    gX_U32 magic = 0, version = 0, format = 0, length = 0;
    gX_U64 driver = 0, fileKey = 0;
    if (fread(&magic, sizeof(magic), 1, file) != 1
        || fread(&version, sizeof(version), 1, file) != 1
        || fread(&driver, sizeof(driver), 1, file) != 1
        || fread(&fileKey, sizeof(fileKey), 1, file) != 1
        || fread(&format, sizeof(format), 1, file) != 1
        || fread(&length, sizeof(length), 1, file) != 1
        || magic != GX_SHADER_CACHE_MAGIC
        || version != GX_SHADER_CACHE_VERSION
        || driver != gX_Shader_DriverHash()
        || fileKey != key
        || length == 0 || length > GX_SHADER_CACHE_MAX) {
        fclose(file);
        remove((const char *)path);
        return 0;
    }
    gX_U8 *bin = (gX_U8*)malloc((gX_U64)length);
    if (!bin) { fclose(file); return 0; }
    size_t read = fread(bin, 1, (size_t)length, file);
    fclose(file);
    if (read != (size_t)length) {
        free(bin);
        remove((const char *)path);
        return 0;
    }
    gX_U32 prog = gX_RHI_CreateProgram();
    if (!prog) {
        free(bin);
        return 0;
    }
    gX_RHI_ProgramBinary(prog, format, bin, length);
    free(bin);
    gX_I32 status = 0;
    gX_RHI_GetProgramiv(prog, gX_RHI_LINK_STATUS, &status);
    if (status != gX_RHI_TRUE) {
        gX_RHI_Shader_Delete(prog);
        remove((const char *)path);
        return 0;
    }
    return prog;
}

//opencode: raw GLSL 1.30 program loading bypasses raylib's source loader so
// the RHI can bind legacy fragment outputs before link. Recreate raylib's
// standard location table for the wrapper-facing shader contract.
static gX_I0 gX_Shader_PopulateDefaultLocs(Shader *shader)
{
    if (!shader || !shader->id) return;
    shader->locs = (int *)RL_CALLOC(RL_MAX_SHADER_LOCATIONS, sizeof(int));
    if (!shader->locs) return;
    for (gX_I32 i = 0; i < RL_MAX_SHADER_LOCATIONS; i++) shader->locs[i] = -1;
    shader->locs[gX_RHI_SHADER_LOC_VERTEX_POSITION]   = gX_RHI_GetAttribLocation(shader->id, "vertexPosition");
    shader->locs[gX_RHI_SHADER_LOC_VERTEX_TEXCOORD01] = gX_RHI_GetAttribLocation(shader->id, "vertexTexCoord");
    shader->locs[gX_RHI_SHADER_LOC_VERTEX_TEXCOORD02] = gX_RHI_GetAttribLocation(shader->id, "vertexTexCoord2");
    shader->locs[gX_RHI_SHADER_LOC_VERTEX_NORMAL]     = gX_RHI_GetAttribLocation(shader->id, "vertexNormal");
    shader->locs[gX_RHI_SHADER_LOC_VERTEX_TANGENT]    = gX_RHI_GetAttribLocation(shader->id, "vertexTangent");
    shader->locs[gX_RHI_SHADER_LOC_VERTEX_COLOR]      = gX_RHI_GetAttribLocation(shader->id, "vertexColor");
    //ai: GX-I171 — match raylib's custom-shader table on a cache hit; skinned
    //    and instanced draws would otherwise see -1 bone/instance locations.
    shader->locs[gX_RHI_SHADER_LOC_VERTEX_BONEIDS]    = gX_RHI_GetAttribLocation(shader->id, "vertexBoneIndices");
    shader->locs[gX_RHI_SHADER_LOC_VERTEX_BONEWEIGHTS] = gX_RHI_GetAttribLocation(shader->id, "vertexBoneWeights");
    shader->locs[gX_RHI_SHADER_LOC_VERTEX_INSTANCETRANSFORM] = gX_RHI_GetAttribLocation(shader->id, "instanceTransform");
    shader->locs[gX_RHI_SHADER_LOC_MATRIX_MVP]        = gX_RHI_GetUniformLocation(shader->id, "mvp");
    shader->locs[gX_RHI_SHADER_LOC_MATRIX_VIEW]       = gX_RHI_GetUniformLocation(shader->id, "matView");
    shader->locs[gX_RHI_SHADER_LOC_MATRIX_PROJECTION] = gX_RHI_GetUniformLocation(shader->id, "matProjection");
    shader->locs[gX_RHI_SHADER_LOC_MATRIX_MODEL]      = gX_RHI_GetUniformLocation(shader->id, "matModel");
    shader->locs[gX_RHI_SHADER_LOC_MATRIX_NORMAL]     = gX_RHI_GetUniformLocation(shader->id, "matNormal");
    shader->locs[gX_RHI_SHADER_LOC_MATRIX_BONETRANSFORMS] = gX_RHI_GetUniformLocation(shader->id, "boneMatrices");
    shader->locs[gX_RHI_SHADER_LOC_COLOR_DIFFUSE]     = gX_RHI_GetUniformLocation(shader->id, "colDiffuse");
    shader->locs[gX_RHI_SHADER_LOC_MAP_ALBEDO]        = gX_RHI_GetUniformLocation(shader->id, "texture0");
    shader->locs[gX_RHI_SHADER_LOC_MAP_METALNESS]     = gX_RHI_GetUniformLocation(shader->id, "texture1");
    shader->locs[gX_RHI_SHADER_LOC_MAP_NORMAL]        = gX_RHI_GetUniformLocation(shader->id, "texture2");
}

//opencode: internal compile via shader compiler pipeline
//opencode: null/headless guard — this function is entirely raylib-typed
//   (Shader/LoadShader/LoadShaderFromMemory/GetShaderLocation). It is only
//   called from gX_Shader_Load_Ex (backend-guarded); the null backend never
//   compiles shaders, so provide a zeroed stub instead.
static gX_Shader gX_Shader_Compile(
    const gX_I8 *vertSrc, const gX_I8 *vertLabel,
    const gX_I8 *fragSrc, const gX_I8 *fragLabel,
    const gX_I8 *defines)
{
    gX_U64 vertLen = 0, fragLen = 0;
    gX_I8 *processedVert = NULL;
    gX_I8 *processedFrag = NULL;
    gX_Shader result = {0};
    Shader raylibShader = {0};
    gX_F64 startTime = gX_Shader_TimingEnabled() ? gX_Shader_Now() : 0.0;

    if (vertSrc) {
        //ai: vertex shaders share the injected GL/feature defines; the E5
        //   layered-depth branch is selected in the vertex stage too.
        processedVert = gX_Shader_Compiler_Preprocess(vertSrc, defines, &vertLen);
        //opencode: v0.2.0 — RM heap passes the shader DIRECTORY as vertPath;
        //   readFile() on a directory succeeds on Linux but yields an EMPTY
        //   buffer, and raylib's file-loader fallback would pair the fragment
        //   with RAYLIB's default vertex shader — whose attribute locations
        //   are driver-assigned and DON'T match DrawScreenQuad's fixed VAO
        //   (layout 0/1) → degenerate sub-pixel quads → element shaders
        //   invisible. Instead: treat as "no vertex stage" and CONTINUE so
        //   the gx_default_vert injection at LoadFromMemory applies.
        if (processedVert && vertLen <= 1) {
            free(processedVert);
            processedVert = NULL;
            vertLen = 0;
            gX_TraceLog(gX_LOG_INFO, "SHADER: '%s' is not a vertex source — using gx_default_vert", vertLabel);
        }
    }
    if (fragSrc) {
        processedFrag = gX_Shader_Compiler_Preprocess(fragSrc, defines, &fragLen);
        //opencode: v0.3.8-debug - dump the preprocessed fragment source
        //   (GX_DUMP_SHADER=<label-substring> writes /tmp/gxshader_dump.frag)
        {
            const gX_I8 *dumpName = getenv("GX_DUMP_SHADER");
            if (dumpName && fragLabel && processedFrag && strstr(fragLabel, dumpName)) {
                FILE *df = fopen("/tmp/gxshader_dump.frag", "wb");
                if (df) {
                    fwrite(processedFrag, 1, fragLen > 0 ? (size_t)fragLen : strlen(processedFrag), df);
                    fclose(df);
                    gX_TraceLog(gX_LOG_INFO, "GX_DUMP: preprocessed frag written for %s", fragLabel);
                }
            }
        }
        if (!processedFrag) {
            //opencode: error hints - file fallback carries its recipe.
            const gX_I8 *hint = gX_RHI_Hint_For("cannot open");
            if (hint) gX_TraceLog(gX_LOG_WARNING, "SHADER: preprocessing failed for '%s', falling back to direct load | %s", fragLabel, hint);
            else gX_TraceLog(gX_LOG_WARNING, "SHADER: preprocessing failed for '%s', falling back to direct load", fragLabel);
            free(processedVert);
            //opencode: D12 — backend loader
            return raylib_Shader_Load(vertSrc, fragSrc);
        }
    }

    gX_TraceLog_WRAPPERS(gX_LOG_INFO, "SHADER: compiled '%s' + '%s'", vertLabel, fragLabel);
    //opencode: v0.2.0-era GXRM/GXTRACE debug prints removed (log noise on
    //   every load); GX_TRACE_SHADER_SRC env hook kept for pairing audits:
    if (getenv("GX_TRACE_SHADER_SRC")) {
        fprintf(stderr, "GX_TRACE: vertLabel=%s fragLabel=%s\n", vertLabel ? vertLabel : "(null)", fragLabel ? fragLabel : "(null)");
    }

    //opencode: parse uniforms from processed source for validation
    gX_Shader_Compiler_Uniform uniforms[GX_SHADER_COMPILER_MAX_UNIFORMS];
    gX_U32 uniformCount = 0;

    if (processedVert) {
        gX_Shader_Compiler_ParseUniforms(processedVert, vertLen,
            uniforms, &uniformCount, GX_SHADER_COMPILER_MAX_UNIFORMS);
    }
    if (processedFrag) {
        gX_Shader_Compiler_ParseUniforms(processedFrag, fragLen,
            uniforms, &uniformCount, GX_SHADER_COMPILER_MAX_UNIFORMS);
    }

    //opencode: for fragment-only shaders (processedVert == NULL), supply our
    //   own vertex shader with explicit layout(location=N) qualifiers to match
    //   DrawScreenQuad's hardcoded VAO attrib locations 0 (position) and
    //   1 (texcoord). Raylib's default vertex shader lacks these qualifiers,
    //   causing the driver to assign arbitrary locations that mismatch the VAO.
    //   ES variant uses #version 300 es + precision (desktop 330 is invalid in ES).
    const gX_I1 esMode = gX_RHI_GetCaps() && gX_RHI_GetCaps()->isGLES;
    const gX_I32 legacyGLSL = gX_Shader_Compiler_DesktopLegacyGLSL();
    //opencode: no-layout vertex fallback for the legacy rungs — `in`
    // without locations is valid GLSL on 130, 140 and 150 alike.
    static gX_I8 gx_legacy_vert[256];
    if (legacyGLSL) {
        snprintf(gx_legacy_vert, sizeof(gx_legacy_vert),
            "#version %d\n"
            "in vec3 vertexPosition;\n"
            "in vec2 vertexTexCoord;\n"
            "out vec2 fragTexCoord;\n"
            "uniform mat4 mvp;\n"
            "void main() {\n"
            "    fragTexCoord = vertexTexCoord;\n"
            "    gl_Position = mvp * vec4(vertexPosition, 1.0);\n"
            "}\n", (int)legacyGLSL);
    }
    const char *gx_default_vert = esMode ?
        "#version 300 es\n"
        "precision highp float;\n"
        "layout(location = 0) in vec3 vertexPosition;\n"
        "layout(location = 1) in vec2 vertexTexCoord;\n"
        "out vec2 fragTexCoord;\n"
        "uniform mat4 mvp;\n"
        "void main() {\n"
        "    fragTexCoord = vertexTexCoord;\n"
        "    gl_Position = mvp * vec4(vertexPosition, 1.0);\n"
        "}\n" : legacyGLSL ?
        gx_legacy_vert :
        "#version 330\n"
        "layout(location = 0) in vec3 vertexPosition;\n"
        "layout(location = 1) in vec2 vertexTexCoord;\n"
        "out vec2 fragTexCoord;\n"
        "uniform mat4 mvp;\n"
        "void main() {\n"
        "    fragTexCoord = vertexTexCoord;\n"
        "    gl_Position = mvp * vec4(vertexPosition, 1.0);\n"
        "}\n";
    const gX_I8 *effectiveVert = processedVert
        ? processedVert : (const gX_I8 *)gx_default_vert;

    //ai: the cache key is the exact processed source, so an edited shader
    //   (or a defines/quality change) can never hit a stale binary.
    gX_I1 cacheHit = 0;
    if (fragLabel && !result.id)
    {
        gX_U32 cachedProg = gX_Shader_TryLoadBinary(effectiveVert, processedFrag);
        if (cachedProg)
        {
            Shader cachedShader = {0};
            cachedShader.id = cachedProg;
            //opencode: populate locs array — raylib's LoadShaderFromMemory would
            //   do this after compilation, but the binary cache skips that path.
            //   Without this, all locs are -1 → DrawMesh skips standard uniform
            //   uploads → matView/matProjection remain identity → geometry clips.
            gX_Shader_PopulateDefaultLocs(&cachedShader);
            raylibShader = cachedShader;
            cacheHit = 1;
            gX_TraceLog(gX_LOG_INFO, "SHADER: loaded cached binary for '%s'", fragLabel);
        }
    }

    if (!raylibShader.id)
    {
        //ai: loader-enabled programs use completion polling rather than raylib's
        //   immediate blocking link-status query. Keep the normal location table.
        if ((legacyGLSL || gX_RHI_Shader_HasLoading()) && processedFrag) {
            gX_I8 errorLog[1024] = {0};
            gX_I8 progLabel[32];
            if (legacyGLSL) snprintf(progLabel, sizeof(progLabel), "glsl%d", (int)legacyGLSL);
            else snprintf(progLabel, sizeof(progLabel), "loading");
            raylibShader.id = gX_RHI_Shader_Compile(
                effectiveVert, NULL, processedFrag,
                progLabel, errorLog, sizeof(errorLog));
            if (raylibShader.id) gX_Shader_PopulateDefaultLocs(&raylibShader);
            else gX_TraceLog(gX_LOG_ERROR, "SHADER: GLSL %d compile failed for '%s' + '%s': %s",
                (int)legacyGLSL,
                vertLabel ? vertLabel : "(default)", fragLabel ? fragLabel : "(default)", errorLog);
        } else {
            //opencode: D12 — backend loader
            gX_LogState.backendMode = true;
            raylibShader = gX_Shader_ConvertToBackend(
                raylib_Shader_LoadFromMemory(
                    effectiveVert,
                    processedFrag ? processedFrag : NULL
                ));
            gX_LogState.backendMode = false;
        }
    }

    if (raylibShader.id > 0 && fragLabel && !cacheHit)
    {
        if (gX_Shader_SaveBinary(raylibShader.id, effectiveVert, processedFrag))
            gX_TraceLog(gX_LOG_TRACE, "SHADER: cached binary for '%s'", fragLabel);
    }

    if (raylibShader.id > 0) {
        result = gX_Shader_ConvertFromBackend(raylibShader);
    }
    //opencode: warn on compile failure — both hot-reload and raylib paths failed
    if (result.id == 0) {
        //opencode: error hints - the driver detail sits on the adjacent
        //   [BACKEND] Compile error line (C1503 = unknown name: search path?
        //   hook-gated uniform? varying mismatch?); dump via GX_DUMP_SHADER.
        gX_TraceLog(gX_LOG_ERROR, "SHADER: compile FAILED for '%s' + '%s' | HINT: see [BACKEND] Compile error above; dump: GX_DUMP_SHADER=<substr> writes /tmp/gxshader_dump.frag", vertLabel, fragLabel);
        GX_ERROR_SET(GX_ERR_GL, "shader compile failed: %s + %s", vertLabel,
            fragLabel);
    }

    //opencode: validate all parsed uniforms
    if (result.id > 0 && uniformCount > 0) {
        for (gX_U32 i = 0; i < uniformCount; i++) {
            //opencode: D14 — use the backend-aware location query (RHI on GLFW)
            gX_I32 loc = gX_Shader_GetLocation(result, uniforms[i].name);
            uniforms[i].location = loc;
            if (loc == -1) {
                //opencode: warn on missing uniform (may be legitimately optimized out)
                gX_TraceLog(gX_LOG_TRACE,
                    "SHADER_COMPILER: uniform '%s' (type %s) at line %d not found in '%s'/'%s'",
                    uniforms[i].name, uniforms[i].type, uniforms[i].line,
                    vertLabel ? vertLabel : "(default)",
                    fragLabel ? fragLabel : "(default)");
            } else {
                gX_TraceLog(gX_LOG_TRACE3,
                    "SHADER_COMPILER: uniform '%s' -> location %d",
                    uniforms[i].name, loc);
            }
        }
    }

    if (gX_Shader_TimingEnabled()) {
        gX_F64 elapsed = (gX_Shader_Now() - startTime) * 1000.0;
        gX_TraceLog(gX_LOG_INFO, "SHADER_TIME: %s %.2f ms (%s)",
            fragLabel ? (const char *)fragLabel : "(default)", elapsed,
            cacheHit ? "binary cache" : "compiled");
    }
    gX_Shader_Compiler_FreeSource(processedVert);
    gX_Shader_Compiler_FreeSource(processedFrag);
    return result;
}

gX_Shader gX_Shader_Load(const gX_I8 *vertpath, const gX_I8 *fragpath) {
    return gX_Shader_Load_Ex(vertpath, fragpath, NULL);
}

gX_Shader gX_Shader_Load_Ex(const gX_I8 *vertpath, const gX_I8 *fragpath, const gX_I8 *defines) {
    if (!vertpath && !fragpath) {
        gX_Shader nullShader = {0};
        return nullShader;
    }
    gX_Shader shader = gX_Shader_Compile(vertpath, vertpath, fragpath, fragpath, defines);
    //opencode: fallback — if shader compile failed, use raylib's built-in default shader
    if (shader.id == 0) {
        gX_TraceLog(gX_LOG_WARNING, "Shader compile failed: %s/%s — using default shader",
            vertpath ? vertpath : "?", fragpath ? fragpath : "?");
        if (shader.locs && shader.locs != gX_RHI_Shader_GetDefaultLocs())
            free(shader.locs);
        shader.id = gX_RHI_Shader_GetDefault();
        //opencode: the fallback must carry valid locs too — attaching this
        //   shader to a model material and drawing with NULL locs derefs
        //   material.shader.locs in raylib_Mesh_Draw (battle stage crash).
        shader.locs = gX_RHI_Shader_GetDefaultLocs();
    }
    return shader;
}

//opencode: Shader Feature Level System — template registry and level compile

typedef struct {
    gX_ShaderType type;
    const gX_I8  *name;
    const gX_I8  *vertPath;
    const gX_I8  *fragPath;
    gX_U32        levelCap;
    gX_I1         canSkipLevel;
} gX_ShaderTemplate;

#define SHADER_PATH "/shader/"

static const gX_ShaderTemplate gX_shader_templates[GX_SHADER_TYPE_COUNT] = {
    {GX_SHADER_TYPE_STANDARD, "standard", "resources" SHADER_PATH "standard.vert", "resources" SHADER_PATH "standard.frag", 5, 1},
    {GX_SHADER_TYPE_DEPTH, "depth", "resources" SHADER_PATH "gfx_depth.vert", "resources" SHADER_PATH "gfx_depth.frag", 0, 0},
    //ai: GX-I111 — legacy registry uses the production fullscreen sky; the
    //    old sky.vert does not exist and sky.frag is stale.
    {GX_SHADER_TYPE_SKY, "sky", NULL, "resources" SHADER_PATH "sky_new.frag", 3, 1},
    {GX_SHADER_TYPE_WATER, "water", "resources" SHADER_PATH "water.vert", "resources" SHADER_PATH "water.frag", 3, 1},
    {GX_SHADER_TYPE_MAP, "map", "resources" SHADER_PATH "map.vert", "resources" SHADER_PATH "map.frag", 4, 1},
    {GX_SHADER_TYPE_WIREFRAME, "wireframe", "resources" SHADER_PATH "wireframe.vert", "resources" SHADER_PATH "wireframe.frag", 0, 0},
    {GX_SHADER_TYPE_PARTICLE, "particle", "resources" SHADER_PATH "particle.vert", "resources" SHADER_PATH "particle.frag", 3, 1},
    {GX_SHADER_TYPE_BILLBOARD, "billboard", "resources" SHADER_PATH "billboard.vert", "resources" SHADER_PATH "billboard.frag", 2, 1},
    // Fixed-function shaders (post-process, depth viz) — no level variation
    {GX_SHADER_TYPE_DEPTH_VISUALIZER, "depth_visualizer", "resources" SHADER_PATH "gfx_depth_visualizer.vert", "resources" SHADER_PATH "gfx_depth_visualizer.frag", 0, 0},
    {GX_SHADER_TYPE_POST_BLUR, "blur", "resources" SHADER_PATH "postprocess/blur.vert", "resources" SHADER_PATH "postprocess/blur.frag", 0, 0},
    {GX_SHADER_TYPE_POST_TONEMAP, "tonemap", "resources" SHADER_PATH "postprocess/tonemap.vert", "resources" SHADER_PATH "postprocess/tonemap.frag", 0, 0},
    {GX_SHADER_TYPE_POST_BLOOM, "bloom", "resources" SHADER_PATH "postprocess/bloom.vert", "resources" SHADER_PATH "postprocess/bloom.frag", 0, 0},
    {GX_SHADER_TYPE_POST_SSAO, "ssao", "resources" SHADER_PATH "postprocess/ssao.vert", "resources" SHADER_PATH "postprocess/ssao.frag", 0, 0},
    {GX_SHADER_TYPE_POST_SSR, "ssr", "resources" SHADER_PATH "postprocess/ssr.vert", "resources" SHADER_PATH "postprocess/ssr.frag", 0, 0},
    {GX_SHADER_TYPE_POST_COMPOSITE, "composite", "resources" SHADER_PATH "postprocess/composite.vert", "resources" SHADER_PATH "postprocess/composite.frag", 0, 0},
};

//opencode: compile a shader type at a given feature level
gX_Shader gX_Shader_Compile_Level(gX_ShaderType type, gX_F32 level, gX_U32 extraFlags, const gX_I8 *customDefines) {
    gX_Shader result = {0};

    if (type < 0 || type >= GX_SHADER_TYPE_COUNT) {
        gX_TraceLog(gX_LOG_ERROR, "SHADER_FEATURE: invalid shader type %d", type);
        return result;
    }

    // Look up template
    if (type >= GX_SHADER_TYPE_COUNT || !gX_shader_templates[type].name) {
        gX_TraceLog(gX_LOG_ERROR, "SHADER_FEATURE: no template for type %d", type);
        return result;
    }
    const gX_ShaderTemplate *tmpl = &gX_shader_templates[type];

    // Resolve actual level: min(desired, template cap, backend cap, force override)
    const gX_BackendShaderCaps *caps = gX_Shader_GetBackendCaps();
    gX_U32 actualLevel = (gX_U32)level;
    if (actualLevel > tmpl->levelCap) actualLevel = tmpl->levelCap;
    if (actualLevel > caps->maxLevel[type]) actualLevel = caps->maxLevel[type];
    gX_I32 forced = gX_Shader_GetForcedLevel();
    if (forced >= 0 && (gX_U32)forced < actualLevel) actualLevel = (gX_U32)forced;

    // Build defines string: feature flags + custom defines
    gX_U32 flags = 0;
    if (tmpl->canSkipLevel)
        flags = gX_Shader_FlagsFromLevel((gX_F32)actualLevel, extraFlags);

    gX_I8 *featureDefines = gX_Shader_FlagsToDefines(flags);
    gX_I8 *combinedDefines = NULL;

    if (featureDefines && customDefines) {
        combinedDefines = (gX_I8*)calloc(1, (size_t)(strlen(featureDefines) + strlen(customDefines) + 2));
        if (combinedDefines) {
            strcpy(combinedDefines, featureDefines);
            strcat(combinedDefines, customDefines);
        }
    } else if (featureDefines) {
        combinedDefines = featureDefines;
        featureDefines = NULL; // ownership transferred
    } else if (customDefines) {
        combinedDefines = (gX_I8*)strdup(customDefines);
    }

    // Compile via existing raylib path
    const gX_I8 *vertPath = tmpl->vertPath;
    const gX_I8 *fragPath = tmpl->fragPath;
#ifndef GX_LEAN_RELEASE
    //ai: GX-I232 P2-5 — compile a real alternate standard source for cold
    //    admission witnesses; the owner paths still classify the program.
    if (type == GX_SHADER_TYPE_STANDARD) {
        const gX_I8 *vertOverride = getenv("GX_T_SHADER_STANDARD_VERT");
        const gX_I8 *fragOverride = getenv("GX_T_SHADER_STANDARD_FRAG");
        if (vertOverride && vertOverride[0]) vertPath = vertOverride;
        if (fragOverride && fragOverride[0]) fragPath = fragOverride;
    }
#endif
    result = gX_Shader_Load_Ex(vertPath, fragPath, combinedDefines);

    gX_TraceLog(gX_LOG_INFO, "SHADER_FEATURE: type=%s level=%u (desired=%g) flags=0x%x shader=%u caps[type]=%u",
        tmpl->name, actualLevel, (double)level, flags, result.id, caps->maxLevel[type]);

    free(featureDefines);
    if (combinedDefines && combinedDefines != featureDefines) free(combinedDefines);

    return result;
}

//opencode: geometry shader load — compiles V+G+F using raw OpenGL via glad.
//   Bypasses raylib's LoadShaderFromMemory (which only supports V+F).
//   Falls back to standard V+F if geometry path is NULL or empty.
gX_Shader gX_Shader_Load_Geo(const gX_I8 *vertpath, const gX_I8 *geopath, const gX_I8 *fragpath) {
    if (!geopath || geopath[0] == '\0') {
        gX_TraceLog(gX_LOG_NOTICE, "SHADER: no geometry shader path, falling back to V+F");
        return gX_Shader_Load(vertpath, fragpath);
    }
    if (!vertpath && !fragpath) {
        gX_Shader nullShader = {0};
        return nullShader;
    }

    // Preprocess sources through the shader compiler pipeline
    gX_U64 vertLen = 0, geoLen = 0, fragLen = 0;
    gX_I8 *processedVert = vertpath ? gX_Shader_Compiler_Preprocess(vertpath, NULL, &vertLen) : NULL;
    gX_I8 *processedGeo  = gX_Shader_Compiler_Preprocess(geopath,  NULL, &geoLen);
    gX_I8 *processedFrag = fragpath ? gX_Shader_Compiler_Preprocess(fragpath, NULL, &fragLen) : NULL;

    // Fall back to V+F if any preprocessing failed
    if ((vertpath && !processedVert) || (fragpath && !processedFrag) || !processedGeo) {
        gX_TraceLog(gX_LOG_WARNING, "SHADER: geo preprocessing failed, falling back to V+F");
        gX_Shader_Compiler_FreeSource(processedVert);
        gX_Shader_Compiler_FreeSource(processedGeo);
        gX_Shader_Compiler_FreeSource(processedFrag);
        return gX_Shader_Load(vertpath, fragpath);
    }

    gX_TraceLog(gX_LOG_INFO, "SHADER: compiling geometry shader '%s' + '%s' + '%s'",
        vertpath ? vertpath : "(default)", geopath, fragpath ? fragpath : "(default)");

    //opencode: compile via RHI (V+G+F, attrib binding, error capture, link)
    gX_Shader result = {0};
    gX_I8 rhiError[1024] = {0};
    gX_U32 programId = gX_RHI_Shader_Compile(processedVert, processedGeo, processedFrag,
        "shader", rhiError, sizeof(rhiError));
    if (programId == 0) {
        gX_TraceLog(gX_LOG_ERROR, "SHADER: compile/link FAILED (vert=%s geo=%s frag=%s): %s",
            vertpath ? vertpath : "none", geopath ? geopath : "none",
            fragpath ? fragpath : "none", rhiError);
        gX_Shader_Compiler_FreeSource(processedVert);
        gX_Shader_Compiler_FreeSource(processedGeo);
        gX_Shader_Compiler_FreeSource(processedFrag);
        return result;
    }

    // Build gX_Shader result (locs array matching raylib convention)
    if (programId > 0) {
        gX_I32 *locs = (gX_I32 *)RL_CALLOC(RL_MAX_SHADER_LOCATIONS, sizeof(gX_I32));
        if (locs) {
            for (gX_I32 i = 0; i < RL_MAX_SHADER_LOCATIONS; i++) locs[i] = -1;
        }
        result.id = programId;
        result.locs = locs;
        //opencode: watch for hot-reload with geo path
        gX_Shader_Compiler_Watch_Ex(result, vertpath, fragpath, geopath, NULL, NULL);
        gX_TraceLog(gX_LOG_NOTICE, "SHADER: geometry shader loaded id=%u (%s + %s + %s)",
            programId,
            vertpath ? vertpath : "(default)",
            geopath,
            fragpath ? fragpath : "(default)");
    } else {
        // Fallback on link failure
        gX_TraceLog(gX_LOG_WARNING, "SHADER: geometry link failed, falling back to V+F");
        result = gX_Shader_Load(vertpath, fragpath);
    }

    gX_Shader_Compiler_FreeSource(processedVert);
    gX_Shader_Compiler_FreeSource(processedGeo);
    gX_Shader_Compiler_FreeSource(processedFrag);
    return result;
}

gX_I0 gX_Shader_Unload(gX_Shader shader) {
    //opencode: D12 — backend loader (skips if never compiled: id=0 avoids
    //   double-free in raylib's UnloadShader)
    if (shader.id == 0 || shader.id == gX_RHI_Shader_GetDefault()) return;
    gX_LogState.backendMode = true;
    raylib_Shader_Unload(shader);
    gX_LogState.backendMode = false;
}

gX_I32 gX_Shader_GetLocation( gX_Shader shader, const gX_I8 *locName) {
    gX_I32 loc = 0;
    gX_TraceLog_WRAPPERS(gX_LOG_TRACE3,"Getting shader location");
    gX_TraceLog_WRAPPERS(gX_LOG_TRACE3,"Name %s",locName);
    gX_TraceLog_WRAPPERS(gX_LOG_TRACE4,"Converting shader");
    Shader sha = gX_Shader_ConvertToBackend(shader);
    gX_LogState.backendMode = true;
    loc = GetShaderLocation(sha,locName);
    gX_LogState.backendMode = false;
    gX_TraceLog_WRAPPERS(gX_LOG_TRACE3,"Getting location done");
    //opencode: GX_UNITRACE — same audit line as the RHI query path so the
    //   analyzer sees wrapper-queried locs (standard/taa/velocity shaders).
    {
        static gX_I1 unitraceInit = 0;
        static gX_I1 unitraceOn = 0;
        if (!unitraceInit) {
            unitraceInit = 1;
            {
                const char *e = getenv("GX_UNITRACE");
                unitraceOn = (e && e[0] != '0') ? 1 : 0;
            }
        }
        if (unitraceOn) {
            fprintf(stderr, "GX_UNITRACE loc prog=%u name=%s loc=%d\n",
                (unsigned)shader.id, locName ? (const char *)locName : "?",
                (int)loc);
        }
    }
    return loc;
}

//opencode: backend-agnostic attribute location query (GetShaderLocation only finds uniforms)
gX_I32 gX_Shader_GetLocationAttrib(gX_Shader shader, const gX_I8 *attribName) {
    gX_I32 loc = 0;
    Shader sha = gX_Shader_ConvertToBackend(shader);
    gX_LogState.backendMode = true;
    loc = GetShaderLocationAttrib(sha,attribName);
    gX_LogState.backendMode = false;
    return loc;
}


//opencode: opt-in uniform-type attribution. A wrong-type upload otherwise
//   surfaces only as GL_INVALID_OPERATION with no shader/uniform name.
typedef struct gX_UniformTraceEntry {
    gX_U32 shader;
    gX_I32 location;
    gX_I32 size;
    gX_U32 type;
    gX_I8  name[96];
    gX_I1  valid;
} gX_UniformTraceEntry;

//ai: the uniform trace is a diagnostic-only cache; keep its 29.7 KiB off the
//   Release BSS and allocate it only when GX_UNIFORM_TRACE asks for it.
#define GX_UNIFORM_TRACE_CAPACITY 256
static gX_UniformTraceEntry *s_uniformTrace;
static gX_I32 s_uniformTraceUsed = 0;
static gX_I32 s_uniformTraceEnabled = -1;

static gX_U32 gX_UniformTrace_Expected(gX_I32 format)
{
    switch (format) {
        case 0: return GL_FLOAT;
        case 1: return GL_FLOAT_VEC2;
        case 2: return GL_FLOAT_VEC3;
        case 3: return GL_FLOAT_VEC4;
        case 4: return GL_INT;
        case 5: return GL_INT_VEC2;
        case 6: return GL_INT_VEC3;
        case 7: return GL_INT_VEC4;
        case 8: return GL_SAMPLER_2D;
        default: return 0;
    }
}

static gX_I1 gX_UniformTrace_Compatible(gX_U32 shaderType, gX_I32 format)
{
    if (shaderType == gX_UniformTrace_Expected(format)) return 1;
    if (format == 4
        && (shaderType == GL_BOOL || shaderType == GL_SAMPLER_2D
            || shaderType == GL_SAMPLER_CUBE || shaderType == GL_SAMPLER_2D_ARRAY))
        return 1;
    return 0;
}

static gX_UniformTraceEntry *gX_UniformTrace_Entry(gX_U32 shader, gX_I32 location)
{
    if (!s_uniformTrace) return NULL;
    for (gX_I32 index = 0; index < s_uniformTraceUsed; index++) {
        gX_UniformTraceEntry *entry = &s_uniformTrace[index];
        if (entry->shader == shader && location >= entry->location
            && location < entry->location + entry->size)
            return entry;
    }
    gX_I32 active = 0;
    glGetProgramiv(shader, GL_ACTIVE_UNIFORMS, &active);
    for (gX_I32 index = 0; index < active; index++) {
        gX_I8 name[96] = {0};
        gX_I32 size = 0;
        gX_U32 type = 0;
        glGetActiveUniform(shader, (gX_U32)index, (gX_I32)sizeof(name),
            NULL, &size, &type, name);
        gX_I32 base = glGetUniformLocation(shader, name);
        if (base < 0 || location < base || location >= base + size) continue;
        if (s_uniformTraceUsed >= GX_UNIFORM_TRACE_CAPACITY) return NULL;
        gX_UniformTraceEntry *entry = &s_uniformTrace[s_uniformTraceUsed++];
        entry->shader = shader;
        entry->location = base;
        entry->size = size;
        entry->type = type;
        entry->valid = 1;
        snprintf(entry->name, sizeof(entry->name), "%s", name);
        return entry;
    }
    return NULL;
}

static gX_I0 gX_UniformTrace_Check(gX_Shader shader, gX_I32 location, gX_I32 format)
{
    if (s_uniformTraceEnabled < 0) {
        s_uniformTraceEnabled = getenv("GX_UNIFORM_TRACE") != NULL;
        if (s_uniformTraceEnabled) {
            s_uniformTrace = (gX_UniformTraceEntry *)calloc(
                GX_UNIFORM_TRACE_CAPACITY, sizeof(*s_uniformTrace));
            if (!s_uniformTrace) {
                s_uniformTraceEnabled = 0;
                gX_TraceLog(gX_LOG_WARNING,
                    "UNIFORM_TRACE: allocation failed");
                return;
            }
            gX_TraceLog(gX_LOG_NOTICE, "UNIFORM_TRACE: enabled");
        }
    }
    if (!s_uniformTraceEnabled || !s_uniformTrace) return;
    gX_UniformTraceEntry *entry = gX_UniformTrace_Entry(shader.id, location);
    if (!entry) return;
    if (!gX_UniformTrace_Compatible(entry->type, format))
        gX_TraceLog(gX_LOG_ERROR,
            "UNIFORM_MISMATCH shader=%u name=%s loc=%d expected=0x%x upload=0x%x",
            (unsigned)shader.id, entry->name, (int)location,
            (unsigned)entry->type, (unsigned)gX_UniformTrace_Expected(format));
}

gX_I0 gX_Shader_Trace_Shutdown(gX_I0) {
    free(s_uniformTrace);
    s_uniformTrace = NULL;
    s_uniformTraceUsed = 0;
    s_uniformTraceEnabled = -1;
}

//[ai: idea=GX-I349] skip uniform trace checks once the lazy probe resolves disabled.
gX_I0 gX_Shader_SetValue(gX_Shader shader, gX_I32 location, gX_I0 *ptr, gX_I32 format) {
    //opencode: deferred shader wrappers expose locations before their GPU
    //   program is ready; never upload uniforms through program 0.
    if (location < 0 || shader.id == 0) return;
    if (s_uniformTraceEnabled != 0)
    {
        gX_UniformTrace_Check(shader, location, format);
    }
    if (gX_GL_IsRawProgram(shader.id)) {
        gX_RHI_Shader_Use(shader.id);
        switch (format) {
            case RL_SHADER_UNIFORM_INT:    gX_RHI_UniformInt(location, ((gX_I32*)ptr)[0]); break;
            case RL_SHADER_UNIFORM_FLOAT:  gX_RHI_Uniform_Float(location, ((gX_F32*)ptr)[0]); break;
            case RL_SHADER_UNIFORM_VEC2:   gX_RHI_Uniform_Vec2(location, ((gX_F32*)ptr)[0], ((gX_F32*)ptr)[1]); break;
            case RL_SHADER_UNIFORM_VEC3:   gX_RHI_Uniform_Vec3(location, ((gX_F32*)ptr)[0], ((gX_F32*)ptr)[1], ((gX_F32*)ptr)[2]); break;
            case RL_SHADER_UNIFORM_VEC4:   gX_RHI_UniformVec4(location, 1, (const gX_F32*)ptr); break;
            default: break;
        }
    } else {
        Shader sha = gX_Shader_ConvertToBackend(shader);
        SetShaderValue(sha,location,ptr,format);
    }
}

gX_I0 gX_Shader_SetValue_Array(gX_Shader shader, gX_I32 location, gX_I0 *ptr, gX_I32 format, gX_U32 amount) {
    //opencode: match scalar setter guard for deferred/unloaded programs.
    if (location < 0 || amount == 0 || shader.id == 0) return;
    if (gX_GL_IsRawProgram(shader.id)) {
        gX_RHI_Shader_Use(shader.id);
        switch (format) {
            case RL_SHADER_UNIFORM_INT:    gX_RHI_Uniform_IntArray(location, amount, (const gX_I32*)ptr); break;
            case RL_SHADER_UNIFORM_FLOAT:  gX_RHI_Uniform_FloatArray(location, amount, (const gX_F32*)ptr); break;
            case RL_SHADER_UNIFORM_VEC2:   gX_RHI_Uniform_Vec2Array(location, amount, (const gX_F32*)ptr); break;
            case RL_SHADER_UNIFORM_VEC3:   gX_RHI_Uniform_Vec3Array(location, amount, (const gX_F32*)ptr); break;
            case RL_SHADER_UNIFORM_VEC4:   gX_RHI_UniformVec4(location, amount, (const gX_F32*)ptr); break;
            default: break;
        }
    } else {
        Shader sha = gX_Shader_ConvertToBackend(shader);
        SetShaderValueV(sha,location,ptr,format,(gX_I32)amount);
    }
}

gX_I0 gX_Shader_SetValue_Texture(gX_Shader shader, gX_I32 location, gX_Texture texture) {
    //opencode: texture uploads also occur during deferred shader loading.
    if (location < 0 || shader.id == 0) return;
    if (gX_GL_IsRawProgram(shader.id)) {
        gX_RHI_Shader_Use(shader.id);
        gX_RHI_UniformInt(location, 0);
        gX_RHI_Tex_BindOnUnit(texture.id, 0);
    } else {
        Shader sha = gX_Shader_ConvertToBackend(shader);
        Texture tex = gX_Texture_ConvertToBackend(texture);
        SetShaderValueTexture(sha,location,tex);
    }
}

gX_I0 gX_Shader_SetValue_TextureSlot(gX_Shader shader, gX_I32 location, gX_Texture texture, gX_I32 slot) {
    if (!gX_Shader_AdmitSamplerSlot(slot)) return;
    //opencode: raylib's slot wrapper binds directly through rlgl, outside RHI texture hooks.
    gX_U32 target = gX_RHI_Tex_GetTarget(texture.id);
    if (target == 0) target = gX_RHI_TEXTURE_2D;
    //ai: GX-I108 — keep the typed RHI sampler shadow in sync with the wrapper
    //    bind; otherwise validation and unit consumers see the previous slot.
    gX_RHI_Tex_SetUnitTarget((gX_U32)slot, texture.id, target);
    gX_RHI_BufferAudit_TextureBind(texture.id, (gX_U32)slot, target);
    raylib_Shader_SetValueTextureSlot(shader, location, texture, slot);
}

gX_I0 gX_Shader_SetValue_Cubemap(gX_Shader shader, gX_I32 location, gX_Texture texture) {
    //ai: a dead/optimized-out uniform returns -1; never target location 0.
    if (location < 0 || shader.id == 0 || texture.id == 0) return;
    raylib_Shader_SetValueCubemap(shader,location,texture);
}

gX_I0 gX_Shader_SetValue_CubemapSlot(gX_Shader shader, gX_I32 location, gX_Texture texture, gX_I32 slot) {
    if (location < 0 || shader.id == 0 || texture.id == 0) return;
    if (!gX_Shader_AdmitSamplerSlot(slot)) return;
    //ai: GX-I108 — the cubemap wrapper is a typed bind too; update the shadow
    //    before raylib performs the actual GL bind.
    gX_RHI_Tex_SetUnitTarget((gX_U32)slot, texture.id,
        gX_RHI_TEXTURE_CUBE_MAP);
    //opencode: record cubemap slot reads performed by the raylib shader wrapper.
    gX_RHI_BufferAudit_TextureBind(texture.id, (gX_U32)slot, gX_RHI_TEXTURE_CUBE_MAP);
    raylib_Shader_SetValueCubemapSlot(shader, location, texture, slot);
}

gX_I0 gX_Shader_SetValue_Matrix(gX_Shader shader, gX_I32 location, gX_Matrix matrix) {
    //opencode: avoid matrix uploads against an unloaded shader program.
    if (location < 0 || shader.id == 0) return;
    if (gX_GL_IsRawProgram(shader.id)) {
        gX_RHI_Shader_Use(shader.id);
        gX_RHI_UniformMatrix(location, 1, 1, &matrix.m0);
    } else {
        Shader sha = gX_Shader_ConvertToBackend(shader);
        Matrix mat = gX_Matrix_ConvertToBackend(matrix);
        SetShaderValueMatrix(sha,location,mat);
    }
}

//opencode: Shader_Wrapper implementation (moved from common/utils/shader.c)

gX_I0 gX_Shader_Wrapper_Load(gX_Shader_Wrapper *sw) {
    const gX_I8 *vertString = 0;
    const gX_I8 *fragString = 0;
    if (getenv("GX_TRACE_SHADER_SRC"))   //opencode: TEMP debug — raw wrapper paths
        fprintf(stderr, "GX_WRAP: pathVert=[%s] pathFrag=[%s] uDV=%d uDF=%d\n",
            sw->pathVert, sw->pathFrag, (int)sw->useDefaultVert, (int)sw->useDefaultFrag);
    if (!(sw->useDefaultVert)) vertString = gX_Text_Format(sw->pathVert, sw->version);
    if (!(sw->useDefaultFrag)) fragString = gX_Text_Format(sw->pathFrag, sw->version);
    if (sw->defines[0] != '\0') {
        sw->shader = gX_Shader_Load_Ex(vertString, fragString, sw->defines);
    } else {
        sw->shader = gX_Shader_Load(vertString, fragString);
    }
    gX_Shader_Locations_Get(&sw->locs, &sw->shader);
    if (sw->shader.id == 0
        || sw->shader.id == gX_RHI_Shader_GetDefault()) {
        gX_TraceLog(gX_LOG_WARNING,
            "SHADER_OWNERSHIP: rejected borrowed/zero program id=%u "
            "vert=%s frag=%s", sw->shader.id,
            sw->pathVert, sw->pathFrag);
        sw->shader = (gX_Shader){0};
        sw->locs = (gX_Shader_Locations){0};
        sw->loadingState.loaded = false;
        sw->loadingState.load = false;
        sw->loadingState.loadAsap = false;
        return;
    }
    sw->loadingState.loaded = true;
    if (vertString || fragString) {
        gX_Shader_Compiler_Watch(sw->shader, vertString, fragString);
        if (sw->defines[0] != '\0') {
            gX_Shader_Compiler_SetDefines(sw->shader, sw->defines);
        }
    }
}

gX_I0 gX_Shader_Wrapper_Unload(gX_Shader_Wrapper *sw) {
    if (sw->shader.id > 0
        && sw->shader.id != gX_RHI_Shader_GetDefault())
        gX_Shader_Compiler_Unwatch(sw->shader);
    gX_Shader_Unload(sw->shader);
    sw->loadingState.loaded = false;
}

//ai: GX-I111 — candidate reload transaction. The old program and locs stay
//    live until a real owned candidate has loaded; a rejected candidate never
//    retires the last good handle.
gX_I1 gX_Shader_Wrapper_Reload_Validated(gX_Shader_Wrapper *sw,
    gX_Shader_Wrapper_Validate validate, gX_I0 *userData) {
    if (!sw) return 0;
    if (!maindata.backendLoaded || !sw->loadingState.loaded) {
        sw->loadingState.load = true;
        sw->loadingState.loadAsap = true;
        return 1;
    }
    if (getenv("GX_T_SHADER_RELOAD_FAIL")) {
        gX_TraceLog(gX_LOG_WARNING,
            "SHADER_RELOAD: forced rejection vert=%s frag=%s — keeping id=%u",
            sw->pathVert, sw->pathFrag, sw->shader.id);
        return 0;
    }
    gX_Shader_Wrapper candidate = *sw;
    candidate.shader = (gX_Shader){0};
    candidate.locs = (gX_Shader_Locations){0};
    candidate.loadingState = (gX_LoadingState){0};
    candidate.loadingState.load = true;
    gX_Shader_Wrapper_Load(&candidate);
    if (!candidate.loadingState.loaded || candidate.shader.id == 0) {
        gX_TraceLog(gX_LOG_WARNING,
            "SHADER_RELOAD: candidate rejected vert=%s frag=%s — keeping id=%u",
            sw->pathVert, sw->pathFrag, sw->shader.id);
        return 0;
    }
    if (validate && !validate(candidate.shader, userData)) {
        gX_TraceLog(gX_LOG_WARNING,
            "SHADER_INTERFACE: rejected vert=%s frag=%s — keeping id=%u",
            sw->pathVert, sw->pathFrag, sw->shader.id);
        gX_Shader_Wrapper_Unload(&candidate);
        return 0;
    }
    gX_U32 oldId = sw->shader.id;
    gX_Shader_Wrapper_Unload(sw);
    *sw = candidate;
    sw->loadingState.loaded = true;
    sw->loadingState.load = false;
    sw->loadingState.loadAsap = false;
    sw->loadingState.reload = false;
    gX_TraceLog(gX_LOG_NOTICE,
        "SHADER_RELOAD: swapped id=%u -> id=%u", oldId, sw->shader.id);
    return 1;
}

gX_I1 gX_Shader_Wrapper_Reload(gX_Shader_Wrapper *sw) {
    return gX_Shader_Wrapper_Reload_Validated(sw, NULL, NULL);
}

gX_I0 gX_Shader_Wrapper_Update(gX_Shader_Wrapper *sw) {
    gX_I1 loadasapstate = (maindata.backendLoaded && sw->loadingState.loadAsap);
    gX_I1 loadbeforestate = false;
    gX_I1 unloadafterstate = false;
    if ((sw->loadingState.load || loadasapstate || loadbeforestate) && !(sw->loadingState.loaded)) {
        gX_Shader_Wrapper_Load(sw);
    }
    if (maindata.backendLoaded && sw->loadingState.loaded && sw->shader.id > 0) {
        if (gX_Shader_Compiler_CheckReload(&sw->shader)) {
            gX_Shader_Locations_Get(&sw->locs, &sw->shader);
        }
    }
    if ((sw->loadingState.unload || unloadafterstate) && sw->loadingState.loaded) {
        gX_Shader_Wrapper_Unload(sw);
    }
    if (sw->loadingState.reload && sw->loadingState.loaded) {
        gX_Shader_Wrapper_Unload(sw);
        gX_Shader_Wrapper_Load(sw);
    }
}
