/**********************************************************************************************
* 
*   [wrappers/model.c]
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
//lanttu: original wrapper for raylib model/material/mesh functions
#include "wrappers_header.h"
#include "texture.h"
#include "../common/path.h"
#include "../common/platform.h"
#include "../common/enum.h"
#include "model.h"
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <strings.h>
#include <math.h>
#include <pthread.h>
#include "../rhi/rhi.h"
#include "../rhi/rhi_matrix.h"
#include "../rhi/rhi_state.h"
#include "../rhi/rhi_tex.h"
//opencode: hunt - implicit-decl sweep
#include "../rhi/rhi_mesh.h"
#include "../gxmath/matrix.h"
#include "../gxmath/constants.h"
#include "../gxmath/vector3.h"
#include "../main.h"
#include "../backend/raylib/raylib_wrappers_model.h"
#include "../external/tinyobj_loader_c.h"

//opencode: PS2 stub — model rendering deferred

//opencode: threaded OBJ loader — moves CPU-bound tinyobj parse off the main
//   thread. A shared, lazily-created worker pool parses into per-slot buffers;
//   the main thread creates raylib Meshes from the buffer and uploads to GPU.
//   Only active for .obj files over GX_GFX_MODEL_SIZE_WARN (5MB).
#include "../common/threading.h"
#include "../rhi/rhi_buf.h"

#define GX_MODEL_ASYNC_MAX 4

typedef struct gX_Model_AsyncMaterial {
    gX_F32 diffuse[3];
    gX_F32 specular[3];
    gX_F32 emission[3];
    gX_F32 shininess;
    gX_I8  texPath[1024];
    gX_I8  specularTexPath[1024];
    gX_I8  bumpTexPath[1024];
    gX_I8  heightTexPath[1024];
} gX_Model_AsyncMaterial;

typedef struct gX_Model_AsyncSlot {
    gX_I8  path[512];
    gX_I8  loadPath[1024];
    gX_U32 request;
    gX_I1  busy;
    gX_I1  abandoned;
    gX_AtomicI32 done;
    // Parsed data (filled by worker thread, consumed by main thread)
    gX_F32 *positions;
    gX_F32 *normals;
    gX_F32 *texcoords;
    gX_U32  vertexCount;
    gX_U32  triangleCount;
    gX_I32 *materialIds;
    gX_I32  materialCount;
    gX_I32 *meshIds;
    gX_I32 *meshMaterialIds;
    gX_U32  meshCount;
    gX_Model_AsyncMaterial *materials;
    gX_I8   errorMsg[256];
    gX_I8   warningMsg[256];
} gX_Model_AsyncSlot;

static gX_Model_AsyncSlot gX_modelAsyncQueue[GX_MODEL_ASYNC_MAX];
static pthread_mutex_t gX_modelAsyncMutex = PTHREAD_MUTEX_INITIALIZER;
static gX_U32 gX_modelAsyncRequestSeq;

//opencode: shared master-worker pool — lazily created on the first async
//   parse, two CPU workers, never touches GL.
static gX_ThreadPool gX_modelAsyncPool;
static gX_I1 gX_modelAsyncPoolReady = 0;

static gX_I0 gX_Model_AsyncPoolWork(gX_I0 *arg);
static gX_I0 gX_Model_AsyncSlotFreePayload(gX_Model_AsyncSlot *slot);
static gX_I1 gX_Model_TrackOwnedTexture(gX_Model *model, gX_U32 textureID);
static gX_I0 gX_Model_UnloadOwnedTextures(gX_Model *model);

static gX_I1 gX_Model_EnsurePool(gX_I0)
{
    if (gX_modelAsyncPoolReady) return 1;
    if (gX_ThreadPool_Create(&gX_modelAsyncPool, 2, gX_Model_AsyncPoolWork, 0) != 0) {
        gX_TraceLog(gX_LOG_ERROR, "MODEL: async pool create failed");
        return 0;
    }
    gX_modelAsyncPoolReady = 1;
    return 1;
}

gX_I1 gX_Model_ObjCountsValid(gX_U64 vertexCount) {
    if (vertexCount < 3 || (vertexCount % 3u) != 0u) return 0;
    //ai: GX-I175 — async uploads pass gX_U32 byte counts to the RHI.
    if (vertexCount > (gX_U64)(0xFFFFFFFFu / (3 * sizeof(gX_F32)))) return 0;
    if (vertexCount > (gX_U64)(0xFFFFFFFFu / (2 * sizeof(gX_F32)))) return 0;
    if (vertexCount > (gX_U64)(0xFFFFFFFFu / (4 * sizeof(gX_U8)))) return 0;
    if (vertexCount > (gX_U64)(SIZE_MAX / (3 * sizeof(gX_F32)))) return 0;
    if (vertexCount > (gX_U64)(SIZE_MAX / (2 * sizeof(gX_F32)))) return 0;
    if (vertexCount > (gX_U64)(SIZE_MAX / (4 * sizeof(gX_U8)))) return 0;
    return 1;
}

gX_I32 gX_Model_ObjRawProbe(const gX_I8 *text, gX_U32 length,
    gX_U32 *faces, gX_U32 *corners, gX_U32 *shapeLength)
{
    tinyobj_attrib_t attrib = {0};
    tinyobj_shape_t *shapes = NULL;
    unsigned int shapeCount = 0;
    tinyobj_material_t *materials = NULL;
    unsigned int materialCount = 0;
    int ret;
    if (faces) *faces = 0;
    if (corners) *corners = 0;
    if (shapeLength) *shapeLength = 0;
    if (!text || length == 0) return 1;
    ret = tinyobj_parse_obj(&attrib, &shapes, &shapeCount, &materials,
        &materialCount, text, length, 0);
    if (ret == TINYOBJ_SUCCESS) {
        if (faces) *faces = attrib.num_faces;
        if (corners) *corners = attrib.num_face_num_verts;
        if (shapeLength && shapeCount > 0)
            *shapeLength = shapes[0].emitted_face_length;
    }
    tinyobj_attrib_free(&attrib);
    tinyobj_shapes_free(shapes, shapeCount);
    tinyobj_materials_free(materials, materialCount);
    return ret;
}

gX_I0 gX_Model_ObjFree(gX_Model_ObjData *data) {
    if (!data) return;
    free(data->positions);
    free(data->normals);
    free(data->texcoords);
    free(data->materialIds);
    free(data->meshIds);
    free(data->meshMaterialIds);
    *data = (gX_Model_ObjData){0};
}

gX_I1 gX_Model_PathIsObj(const gX_I8 *path) {
    const gX_I8 *extension = path ? strrchr((const char *)path, '.') : NULL;
    return extension && strcasecmp((const char *)extension, ".obj") == 0;
}

//ai: deindex OBJ faces into triangle soup. Positions and attributes use
//    independent OBJ index streams; copying attrib.num_vertices for every
//    stream overruns shared/missing normals and UVs (M11F-01). A missing
//    stream stays NULL and a missing entry carries a NaN sentinel so the
//    renderer can generate only the absent attributes.
static gX_I32 gX_Model_ObjParseInternal(const gX_I8 *text, gX_U32 length,
    gX_Model_ObjData *out, gX_I1 allowMtl) {
    gX_I32 result = 0;
    gX_U64 totalFaceVerts = 0;
    gX_U32 outVertex = 0;
    gX_U32 faceVertex = 0;
    gX_U32 meshCount = 0;
    gX_I1 anyNormals;
    gX_I1 anyUVs;
    gX_F32 *positions = NULL;
    gX_F32 *normals = NULL;
    gX_F32 *texcoords = NULL;
    gX_I32 *materialIds = NULL;
    gX_I32 *meshIds = NULL;
    gX_I32 *meshMaterialIds = NULL;
    tinyobj_attrib_t attrib = {0};
    tinyobj_shape_t *shapes = NULL;
    unsigned int shapeCount = 0;
    tinyobj_material_t *materials = NULL;
    unsigned int materialCount = 0;
    if (!text || length == 0 || !out) return 1;
    *out = (gX_Model_ObjData){0};

    int ret = tinyobj_parse_obj(&attrib, &shapes, &shapeCount, &materials,
        &materialCount, text, length, TINYOBJ_FLAG_TRIANGULATE
        | (allowMtl ? 0u : (unsigned int)TINYOBJ_FLAG_NO_MTL));
    if (ret != TINYOBJ_SUCCESS) {
        result = 2;
        goto obj_parse_done;
    }
    if (!attrib.vertices || !attrib.faces || !attrib.face_num_verts
        || attrib.num_vertices == 0 || attrib.num_faces == 0) {
        result = 3;
        goto obj_parse_done;
    }
    for (gX_U32 face = 0; face < attrib.num_faces; face++) {
        if (attrib.face_num_verts[face] != 3) {
            result = 4;
            goto obj_parse_done;
        }
        totalFaceVerts += 3;
    }
    if (totalFaceVerts == 0 || totalFaceVerts != attrib.num_face_num_verts
        || totalFaceVerts > 0xFFFFFFFFu
        || !gX_Model_ObjCountsValid(totalFaceVerts)) {
        result = 5;
        goto obj_parse_done;
    }

    anyNormals = (attrib.normals != NULL && attrib.num_normals > 0);
    anyUVs = (attrib.texcoords != NULL && attrib.num_texcoords > 0);
    positions = (gX_F32*)calloc((size_t)totalFaceVerts * 3,
        sizeof(gX_F32));
    materialIds = (gX_I32*)calloc((size_t)attrib.num_faces, sizeof(gX_I32));
    meshIds = (gX_I32*)calloc((size_t)attrib.num_faces, sizeof(gX_I32));
    meshMaterialIds = (gX_I32*)calloc((size_t)attrib.num_faces,
        sizeof(gX_I32));
    if (anyNormals) normals = (gX_F32*)malloc(
        (size_t)totalFaceVerts * 3 * sizeof(gX_F32));
    if (anyUVs) texcoords = (gX_F32*)malloc(
        (size_t)totalFaceVerts * 2 * sizeof(gX_F32));
    if (!positions || !materialIds || !meshIds || !meshMaterialIds
        || (anyNormals && !normals) || (anyUVs && !texcoords)) {
        result = 6;
        goto obj_parse_done;
    }
    if (normals) {
        for (gX_U64 i = 0; i < (gX_U64)totalFaceVerts * 3; i++)
            normals[i] = (gX_F32)NAN;
    }
    if (texcoords) {
        for (gX_U64 i = 0; i < (gX_U64)totalFaceVerts * 2; i++)
            texcoords[i] = (gX_F32)NAN;
    }

    for (gX_U32 face = 0; face < attrib.num_faces; face++) {
        materialIds[face] = attrib.material_ids
            ? attrib.material_ids[face] : -1;
        for (gX_U32 corner = 0; corner < 3; corner++) {
            tinyobj_vertex_index_t index = attrib.faces[faceVertex++];
            if (index.v_idx < 0
                || (gX_U32)index.v_idx >= attrib.num_vertices
                || index.v_idx == (int)TINYOBJ_BAD_INDEX) {
                result = 7;
                goto obj_parse_done;
            }
            if (index.vt_idx != (int)TINYOBJ_INVALID_INDEX
                && (index.vt_idx < 0
                    || (gX_U32)index.vt_idx >= attrib.num_texcoords
                    || index.vt_idx == (int)TINYOBJ_BAD_INDEX)) {
                result = 7;
                goto obj_parse_done;
            }
            if (index.vn_idx != (int)TINYOBJ_INVALID_INDEX
                && (index.vn_idx < 0
                    || (gX_U32)index.vn_idx >= attrib.num_normals
                    || index.vn_idx == (int)TINYOBJ_BAD_INDEX)) {
                result = 7;
                goto obj_parse_done;
            }
            positions[outVertex * 3 + 0] = attrib.vertices[index.v_idx * 3 + 0];
            positions[outVertex * 3 + 1] = attrib.vertices[index.v_idx * 3 + 1];
            positions[outVertex * 3 + 2] = attrib.vertices[index.v_idx * 3 + 2];

            if (normals && index.vn_idx != (int)TINYOBJ_INVALID_INDEX) {
                normals[outVertex * 3 + 0] = attrib.normals[index.vn_idx * 3 + 0];
                normals[outVertex * 3 + 1] = attrib.normals[index.vn_idx * 3 + 1];
                normals[outVertex * 3 + 2] = attrib.normals[index.vn_idx * 3 + 2];
            }
            if (texcoords && index.vt_idx != (int)TINYOBJ_INVALID_INDEX) {
                texcoords[outVertex * 2 + 0] = attrib.texcoords[index.vt_idx * 2 + 0];
                texcoords[outVertex * 2 + 1] = 1.0f
                    - attrib.texcoords[index.vt_idx * 2 + 1];
            }
            outVertex++;
        }
    }

    {
        unsigned int nextShape = 1;
        unsigned int nextShapeEnd = attrib.num_faces;
        int lastMaterial = -1;
        gX_I32 meshIndex = 0;
        if (shapeCount > 1) nextShapeEnd = shapes[nextShape].emitted_face_offset;
        for (gX_U32 face = 0; face < attrib.num_faces; face++) {
            gX_I1 newMesh = 0;
            gX_I32 material = attrib.material_ids
                ? attrib.material_ids[face] : -1;
            if (face >= nextShapeEnd) {
                nextShape++;
                if (nextShape < shapeCount)
                    nextShapeEnd = shapes[nextShape].emitted_face_offset;
                else nextShapeEnd = attrib.num_faces;
                newMesh = 1;
            } else if (lastMaterial != -1 && material != lastMaterial) {
                newMesh = 1;
            }
            lastMaterial = material;
            if (newMesh) meshIndex++;
            if (meshIndex >= (gX_I32)attrib.num_faces) {
                result = 8;
                goto obj_parse_done;
            }
            meshIds[face] = meshIndex;
            meshMaterialIds[meshIndex] =
                (lastMaterial >= 0 && lastMaterial < (int)materialCount)
                ? lastMaterial : 0;
        }
        meshCount = (gX_U32)(meshIndex + 1);
    }

    out->positions = positions;
    out->normals = normals;
    out->texcoords = texcoords;
    out->materialIds = materialIds;
    out->meshIds = meshIds;
    out->meshMaterialIds = meshMaterialIds;
    out->meshCount = meshCount;
    out->vertexCount = (gX_U32)totalFaceVerts;
    out->triangleCount = (gX_U32)(totalFaceVerts / 3);
    positions = NULL;
    normals = NULL;
    texcoords = NULL;
    materialIds = NULL;
    meshIds = NULL;
    meshMaterialIds = NULL;

obj_parse_done:
    free(positions);
    free(normals);
    free(texcoords);
    free(materialIds);
    free(meshIds);
    free(meshMaterialIds);
    tinyobj_attrib_free(&attrib);
    tinyobj_shapes_free(shapes, shapeCount);
    tinyobj_materials_free(materials, materialCount);
    return result;
}

gX_I32 gX_Model_ObjParse(const gX_I8 *text, gX_U32 length,
    gX_Model_ObjData *out) {
    return gX_Model_ObjParseInternal(text, length, out, 0);
}

//ai: GX-I175 — resolve an OBJ-relative sidecar path without changing the
//    worker CWD; MTL/texture loads use the returned absolute path.
static gX_I0 gX_Model_ObjDirname(const gX_I8 *path, gX_I8 *out, gX_U32 cap)
{
    const gX_I8 *slash = path ? strrchr((const char *)path, '/') : NULL;
    const gX_I8 *backslash = path ? strrchr((const char *)path, '\\') : NULL;
    if (backslash && (!slash || backslash > slash)) slash = backslash;
    size_t length = slash ? (size_t)(slash - path) : 1;
    if (!out || cap == 0) return;
    if (!slash) {
        snprintf((char *)out, cap, ".");
        return;
    }
    if (length >= cap) length = cap - 1;
    memcpy(out, path, length);
    out[length] = '\0';
}

static gX_I1 gX_Model_ObjResolve(const gX_I8 *baseFile, const gX_I8 *name,
    gX_I8 *out, gX_U32 cap)
{
    gX_I8 directory[1024];
    if (!name || !name[0] || !out || cap == 0) return 0;
    gX_I32 written;
    gX_I1 absolute = 0;
#if defined(_WIN32)
    if (name[0] == '\\' && name[1] == '\\') absolute = 1;
    else if (name[0] == '/' || name[0] == '\\') absolute = 1;
    else if (name[0] != '\0' && name[1] == ':'
        && (name[2] == '/' || name[2] == '\\')) absolute = 1;
    if (name[0] != '\0' && name[1] == ':'
        && name[2] != '/' && name[2] != '\\')
        return 0;
    if (name[0] == '\\' && name[1] != '\\'
        && baseFile && baseFile[1] == ':') {
        written = snprintf((char *)out, cap, "%c:%s", baseFile[0],
            (const char *)name);
        if (written < 0 || (gX_U32)written >= cap) {
            out[0] = '\0';
            return 0;
        }
        return 1;
    }
#else
    absolute = (name[0] == '/');
#endif
    if (absolute) {
        written = snprintf((char *)out, cap, "%s", (const char *)name);
        if (written < 0 || (gX_U32)written >= cap) {
            out[0] = '\0';
            return 0;
        }
        return 1;
    }
    gX_Model_ObjDirname(baseFile, directory, sizeof(directory));
    written = snprintf((char *)out, cap, "%s/%s", (const char *)directory,
        (const char *)name);
    if (written < 0 || (gX_U32)written >= cap) {
        out[0] = '\0';
        return 0;
    }
    return 1;
}

static gX_I1 gX_Model_ObjResolveTexture(gX_Model_AsyncSlot *slot,
    const gX_I8 *objPath, const gX_I8 *name, gX_I8 *out, gX_U32 cap)
{
    if (!name || !name[0]) return 0;
    if (!gX_Model_ObjResolve(objPath, name, out, cap)) {
        if (slot && !slot->warningMsg[0])
            snprintf((char *)slot->warningMsg, sizeof(slot->warningMsg),
                "map path too long or invalid: %.200s", (const char *)name);
        return 0;
    }
    return 1;
}

static gX_I1 gX_Model_ObjMtlRange(const gX_I8 *text, gX_U32 length,
    gX_U32 *valueStart, gX_U32 *valueEnd)
{
    gX_U32 at = 0;
    gX_U32 lastStart = 0;
    gX_U32 lastEnd = 0;
    gX_I1 found = 0;
    if (!text) return 0;
    while (at < length) {
        gX_U32 end = at;
        gX_U32 start = at;
        while (end < length && text[end] != '\n' && text[end] != '\r') end++;
        while (start < end && (text[start] == ' ' || text[start] == '\t'))
            start++;
        if (end - start > 7 && strncmp((const char *)&text[start], "mtllib", 6) == 0
            && (text[start + 6] == ' ' || text[start + 6] == '\t')) {
            gX_U32 value = start + 6;
            gX_U32 endValue = end;
            while (value < endValue && (text[value] == ' ' || text[value] == '\t'))
                value++;
            while (endValue > value && (text[endValue - 1] == ' '
                    || text[endValue - 1] == '\t'))
                endValue--;
            if (endValue - value > 1 && text[value] == '"'
                && text[endValue - 1] == '"') {
                value++;
                endValue--;
            }
            if (endValue > value) {
                lastStart = value;
                lastEnd = endValue;
                found = 1;
            }
        }
        at = end + 1;
        while (at < length && (text[at] == '\n' || text[at] == '\r')) at++;
    }
    if (!found) return 0;
    if (valueStart) *valueStart = lastStart;
    if (valueEnd) *valueEnd = lastEnd;
    return 1;
}

static gX_I1 gX_Model_ObjFindMtlLib(const gX_I8 *text, gX_U32 length,
    gX_I8 *out, gX_U32 cap)
{
    gX_U32 start = 0, end = 0;
    if (!out || cap == 0) return 0;
    if (!gX_Model_ObjMtlRange(text, length, &start, &end)) return 0;
    if (end - start >= cap) return 0;
    memcpy(out, &text[start], end - start);
    out[end - start] = '\0';
    return 1;
}

static gX_I1 gX_Model_ObjRewriteMtlLib(const gX_I8 *text, gX_U32 length,
    const gX_I8 *mtlPath, gX_I8 **out, gX_U32 *outLength)
{
    gX_U32 start = 0, end = 0;
    gX_U64 pathLength;
    gX_U64 newLength;
    gX_I8 *rewritten;
    if (!text || !mtlPath || !out || !outLength) return 0;
    if (!gX_Model_ObjMtlRange(text, length, &start, &end)) return 0;
    pathLength = strlen((const char *)mtlPath);
    newLength = (gX_U64)length - (end - start) + pathLength;
    if (newLength > 0xFFFFFFFFULL) return 0;
    rewritten = (gX_I8 *)malloc((size_t)newLength + 1);
    if (!rewritten) return 0;
    memcpy(rewritten, text, start);
    memcpy(&rewritten[start], mtlPath, (size_t)pathLength);
    memcpy(&rewritten[start + pathLength], &text[end],
        (size_t)(length - end));
    rewritten[newLength] = '\0';
    *out = rewritten;
    *outLength = (gX_U32)newLength;
    return 1;
}

//ai: GX-I175 — 1 = materials copied, 0 = nonfatal sidecar miss, -1 = OOM.
static gX_I32 gX_Model_AsyncParseMaterial(gX_Model_AsyncSlot *slot,
    const gX_I8 *objPath, const gX_I8 *mtlPath)
{
    tinyobj_material_t *materials = NULL;
    unsigned int count = 0;
    gX_I32 parseResult;
    if (!mtlPath || !mtlPath[0]) return 0;
    if (getenv("GX_T_MODEL_ASYNC_MTL_FAIL")) return -1;
    parseResult = tinyobj_parse_mtl_file(&materials, &count,
        (const char *)mtlPath);
    if (parseResult != TINYOBJ_SUCCESS || count == 0
        || count > 0x7FFFFFFFu) {
        tinyobj_materials_free(materials, count);
        return parseResult == TINYOBJ_ERROR_OUT_OF_MEMORY ? -1 : 0;
    }
    slot->materials = (gX_Model_AsyncMaterial *)calloc(count,
        sizeof(gX_Model_AsyncMaterial));
    if (!slot->materials) {
        tinyobj_materials_free(materials, count);
        return -1;
    }
    slot->materialCount = (gX_I32)count;
    for (unsigned int i = 0; i < count; i++) {
        slot->materials[i].diffuse[0] = materials[i].diffuse[0];
        slot->materials[i].diffuse[1] = materials[i].diffuse[1];
        slot->materials[i].diffuse[2] = materials[i].diffuse[2];
        slot->materials[i].specular[0] = materials[i].specular[0];
        slot->materials[i].specular[1] = materials[i].specular[1];
        slot->materials[i].specular[2] = materials[i].specular[2];
        slot->materials[i].emission[0] = materials[i].emission[0];
        slot->materials[i].emission[1] = materials[i].emission[1];
        slot->materials[i].emission[2] = materials[i].emission[2];
        slot->materials[i].shininess = materials[i].shininess;
        gX_Model_ObjResolveTexture(slot, objPath,
            (const gX_I8 *)materials[i].diffuse_texname,
            slot->materials[i].texPath, sizeof(slot->materials[i].texPath));
        gX_Model_ObjResolveTexture(slot, objPath,
            (const gX_I8 *)materials[i].specular_texname,
            slot->materials[i].specularTexPath,
            sizeof(slot->materials[i].specularTexPath));
        gX_Model_ObjResolveTexture(slot, objPath,
            (const gX_I8 *)materials[i].bump_texname,
            slot->materials[i].bumpTexPath,
            sizeof(slot->materials[i].bumpTexPath));
        gX_Model_ObjResolveTexture(slot, objPath,
            (const gX_I8 *)materials[i].displacement_texname,
            slot->materials[i].heightTexPath,
            sizeof(slot->materials[i].heightTexPath));
    }
    tinyobj_materials_free(materials, count);
    return 1;
}

static gX_Color gX_Model_AsyncColor(const gX_F32 *rgb) {
    return (gX_Color){
        (gX_U8)(rgb[0] * 255.0f + 0.5f),
        (gX_U8)(rgb[1] * 255.0f + 0.5f),
        (gX_U8)(rgb[2] * 255.0f + 0.5f), 255};
}

static gX_I1 gX_Model_AsyncSetTexture(gX_Model *result, gX_Material *material,
    gX_I32 slot, const gX_I8 *path)
{
    gX_Texture texture;
    const gX_I8 *slotName = "?";
    if (!result || !material || !material->maps
        || !path || !path[0]) return 0;
    if (slot == gX_MATERIAL_MAP_ALBEDO) slotName = "albedo";
    else if (slot == gX_MATERIAL_MAP_METALNESS) slotName = "metalness";
    else if (slot == gX_MATERIAL_MAP_NORMAL) slotName = "normal";
    else if (slot == gX_MATERIAL_MAP_HEIGHT) slotName = "height";
    texture = raylib_Texture_Load(path);
    if (getenv("GX_T_MODEL_ASYNC_MATERIAL_TRACE"))
        gX_TraceLog(gX_LOG_NOTICE,
            "MODEL_ASYNC_MAP_LOAD: slot=%s id=%u source=%s",
            slotName, texture.id, (const char *)path);
    if (texture.id == 0) return 0;
    if (!gX_Model_TrackOwnedTexture(result, texture.id)) {
        gX_Texture_Unload(texture);
        return 0;
    }
    material->maps[slot].texture = texture;
    gX_RHI_Tex_GenMipmap(texture.id, gX_RHI_TEXTURE_2D);
    gX_RHI_Tex_Param(texture.id, gX_RHI_TEXTURE_2D,
        gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR_MIPMAP_LINEAR);
    return 1;
}

static gX_I0 gX_Model_AsyncApplyMaterial(gX_Model *result,
    gX_Material *material, const gX_Model_AsyncMaterial *source)
{
    gX_I1 albedoLoaded = 0;
    if (!result || !material || !material->maps || !source) return;
    material->maps[gX_MATERIAL_MAP_ALBEDO].value = 0.0f;
    albedoLoaded = source->texPath[0]
        && gX_Model_AsyncSetTexture(result, material,
            gX_MATERIAL_MAP_ALBEDO, source->texPath);
    material->maps[gX_MATERIAL_MAP_ALBEDO].color = albedoLoaded
        ? (gX_Color){255, 255, 255, 255}
        : gX_Model_AsyncColor(source->diffuse);
    //ai: raylib aliases MATERIAL_MAP_SPECULAR to gX metalness slot 1.
    material->maps[gX_MATERIAL_MAP_METALNESS].color =
        gX_Model_AsyncColor(source->specular);
    material->maps[gX_MATERIAL_MAP_METALNESS].value = 0.0f;
    gX_Model_AsyncSetTexture(result, material,
        gX_MATERIAL_MAP_METALNESS, source->specularTexPath);
    material->maps[gX_MATERIAL_MAP_NORMAL].color =
        (gX_Color){255, 255, 255, 255};
    material->maps[gX_MATERIAL_MAP_NORMAL].value = source->shininess;
    gX_Model_AsyncSetTexture(result, material,
        gX_MATERIAL_MAP_NORMAL, source->bumpTexPath);
    material->maps[gX_MATERIAL_MAP_EMISSION].color =
        gX_Model_AsyncColor(source->emission);
    gX_Model_AsyncSetTexture(result, material,
        gX_MATERIAL_MAP_HEIGHT, source->heightTexPath);
}

static gX_I0 *gX_Model_AsyncThreadFunc(gX_I0 *arg)
{
    gX_Model_AsyncSlot *slot = (gX_Model_AsyncSlot*)arg;
    const gX_I8 *loadPath = slot->loadPath[0] ? slot->loadPath : slot->path;
    // Read the file into memory
    FILE *f = fopen(loadPath, "rb");
    if (!f) { snprintf(slot->errorMsg, sizeof(slot->errorMsg), "Cannot open %.200s", loadPath); gX_AtomicI32_Store(&slot->done, 1); return NULL; }
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); snprintf(slot->errorMsg, sizeof(slot->errorMsg), "Cannot seek %.200s", loadPath); gX_AtomicI32_Store(&slot->done, 1); return NULL; }
    long fileLen = ftell(f);
    if (fileLen <= 0 || (gX_U64)fileLen > 0xFFFFFFFFULL) { fclose(f); snprintf(slot->errorMsg, sizeof(slot->errorMsg), "Invalid file size"); gX_AtomicI32_Store(&slot->done, 1); return NULL; }
    if (fseek(f, 0, SEEK_SET) != 0) { fclose(f); snprintf(slot->errorMsg, sizeof(slot->errorMsg), "Cannot seek %.200s", slot->path); gX_AtomicI32_Store(&slot->done, 1); return NULL; }
    char *fileText = (char*)malloc((gX_U64)fileLen + 1);
    if (!fileText) { fclose(f); snprintf(slot->errorMsg, sizeof(slot->errorMsg), "Out of memory"); gX_AtomicI32_Store(&slot->done, 1); return NULL; }
    size_t readBytes = fread(fileText, 1, (gX_U64)fileLen, f);
    fclose(f);
    if (readBytes != (size_t)fileLen) {
        free(fileText);
        snprintf(slot->errorMsg, sizeof(slot->errorMsg), "Cannot read %.200s", slot->path);
        gX_AtomicI32_Store(&slot->done, 1); return NULL;
    }
    fileText[fileLen] = '\0';

    gX_Model_ObjData parsed = {0};
    gX_I8 mtlName[512];
    gX_I8 mtlPath[1024];
    gX_I1 hasMtl = gX_Model_ObjFindMtlLib(fileText, (gX_U32)fileLen,
        mtlName, sizeof(mtlName))
        && gX_Model_ObjResolve(loadPath, mtlName, mtlPath, sizeof(mtlPath));
    gX_I8 *parseText = fileText;
    gX_U32 parseLength = (gX_U32)fileLen;
    if (hasMtl) {
        gX_I32 materialResult = gX_Model_AsyncParseMaterial(slot, loadPath,
            mtlPath);
        if (materialResult < 0) {
            free(fileText);
            snprintf(slot->errorMsg, sizeof(slot->errorMsg),
                "Out of memory parsing MTL");
            gX_AtomicI32_Store(&slot->done, 1);
            return NULL;
        }
        if (!gX_Model_ObjRewriteMtlLib(fileText, (gX_U32)fileLen, mtlPath,
                &parseText, &parseLength)) {
            free(fileText);
            snprintf(slot->errorMsg, sizeof(slot->errorMsg),
                "Out of memory rewriting MTL path");
            gX_AtomicI32_Store(&slot->done, 1);
            return NULL;
        }
    }
    gX_I32 parseError = gX_Model_ObjParseInternal(parseText, parseLength,
        &parsed, hasMtl);
    if (parseText != fileText) free(parseText);
    free(fileText);
    if (parseError) {
        snprintf(slot->errorMsg, sizeof(slot->errorMsg), "OBJ parse/deindex error %d", parseError);
        gX_AtomicI32_Store(&slot->done, 1); return NULL;
    }

    slot->positions = parsed.positions;
    slot->normals = parsed.normals;
    slot->texcoords = parsed.texcoords;
    slot->materialIds = parsed.materialIds;
    slot->meshIds = parsed.meshIds;
    slot->meshMaterialIds = parsed.meshMaterialIds;
    slot->meshCount = parsed.meshCount;
    slot->vertexCount = parsed.vertexCount;
    slot->triangleCount = parsed.triangleCount;
    //ai: GX-I175 — a request cancelled during parse is reclaimed here.
    pthread_mutex_lock(&gX_modelAsyncMutex);
    if (slot->abandoned)
        gX_Model_AsyncSlotFreePayload(slot);
    else
        gX_AtomicI32_Store(&slot->done, 1);
    pthread_mutex_unlock(&gX_modelAsyncMutex);
    return NULL;
}

static gX_I0 gX_Model_AsyncPoolWork(gX_I0 *arg)
{
    gX_Model_AsyncThreadFunc(arg);
}

//opencode: release a slot that never reached the worker.
static gX_I0 gX_Model_AsyncSlotReset(gX_Model_AsyncSlot *slot)
{
    if (!slot) return;
    pthread_mutex_lock(&gX_modelAsyncMutex);
    memset(slot, 0, sizeof(*slot));
    pthread_mutex_unlock(&gX_modelAsyncMutex);
}

//ai: GX-I175 — cancel/consume must release every worker-owned buffer.
static gX_I0 gX_Model_AsyncSlotFreePayload(gX_Model_AsyncSlot *slot)
{
    free(slot->positions);
    free(slot->normals);
    free(slot->texcoords);
    free(slot->materialIds);
    free(slot->meshIds);
    free(slot->meshMaterialIds);
    free(slot->materials);
    memset(slot, 0, sizeof(*slot));
}

static gX_U32 gX_Model_AsyncNextRequest(void)
{
    gX_U32 request;
    gX_I1 collision;
    do {
        gX_modelAsyncRequestSeq++;
        if (gX_modelAsyncRequestSeq == 0) gX_modelAsyncRequestSeq = 1;
        request = gX_modelAsyncRequestSeq;
        collision = 0;
        for (gX_I32 i = 0; i < GX_MODEL_ASYNC_MAX; i++) {
            if (gX_modelAsyncQueue[i].busy
                && gX_modelAsyncQueue[i].request == request) {
                collision = 1;
                break;
            }
        }
    } while (collision);
    return request;
}

//opencode: queue CPU-bound parsing on the shared pool
gX_U32 gX_Model_AsyncLoadStart(const gX_I8 *path)
{
    gX_U32 request = 0;
    if (!path || !path[0]) return 0;
    if (strlen((const char *)path) >= sizeof(gX_modelAsyncQueue[0].path)) {
        gX_TraceLog(gX_LOG_WARNING, "MODEL: async path too long, skipping");
        return 0;
    }
    //ai: GX-I175 — admission witness: a forced rejection must fall back to
    //    the sync loader, not leave the caller waiting on a pending flag.
    {
        const gX_I8 *failHook = getenv("GX_T_MODEL_ASYNC_QUEUE_FAIL");
        if (failHook && failHook[0] == '1') {
            gX_TraceLog(gX_LOG_WARNING,
                "MODEL: async admission rejected for '%s'", path);
            return 0;
        }
    }
    gX_Model_AsyncSlot *slot = NULL;
    pthread_mutex_lock(&gX_modelAsyncMutex);
    for (gX_I32 i = 0; i < GX_MODEL_ASYNC_MAX; i++) {
        gX_Model_AsyncSlot *candidate = &gX_modelAsyncQueue[i];
        //ai: GX-I175 — reclaim a cancelled request once its worker finishes.
        if (candidate->busy && candidate->abandoned
            && gX_AtomicI32_Load(&candidate->done))
            gX_Model_AsyncSlotFreePayload(candidate);
        if (!candidate->busy && !slot) slot = candidate;
    }
    if (slot) {
        memset(slot, 0, sizeof(*slot));
        snprintf((char *)slot->path, sizeof(slot->path), "%s",
            (const char *)path);
        slot->request = gX_Model_AsyncNextRequest();
        slot->busy = true;
        gX_AtomicI32_Init(&slot->done, 0);
        request = slot->request;
    }
    pthread_mutex_unlock(&gX_modelAsyncMutex);
    if (!slot) { gX_TraceLog(gX_LOG_WARNING, "MODEL: async queue full"); return 0; }
    {
        gX_I8 resolved[1024];
        gX_I32 overrideResult = gX_Path_ResolveOverride("model", path,
            resolved, sizeof(resolved));
        if (overrideResult < 0) {
            snprintf(slot->errorMsg, sizeof(slot->errorMsg),
                "Refused unsafe asset path %.200s", path);
            gX_AtomicI32_Store(&slot->done, 1);
            gX_Model_AsyncSlotReset(slot);
            return 0;
        }
        gX_I32 copied;
        if (overrideResult > 0) {
            copied = snprintf((char *)slot->loadPath,
                sizeof(slot->loadPath), "%s", (const char *)resolved);
        } else {
            const gX_I8 *guest = gX_Path_GuestFallback("model", path);
            copied = snprintf((char *)slot->loadPath,
                sizeof(slot->loadPath), "%s",
                guest ? (const char *)guest : (const char *)path);
        }
        if (copied <= 0 || (gX_U32)copied >= sizeof(slot->loadPath)) {
            snprintf(slot->errorMsg, sizeof(slot->errorMsg),
                "Resolved path too long");
            gX_AtomicI32_Store(&slot->done, 1);
            gX_Model_AsyncSlotReset(slot);
            return 0;
        }
        {
            //ai: GX-I175 — pin the worker path against a sync LoadOBJ CWD change.
            gX_I8 real[1024];
            if (gX_Platform_RealPath(slot->loadPath, real, sizeof(real)) == 0)
                snprintf((char *)slot->loadPath, sizeof(slot->loadPath),
                    "%s", (const char *)real);
        }
    }
    if (!gX_Model_EnsurePool()) {
        snprintf(slot->errorMsg, sizeof(slot->errorMsg), "Cannot create async pool");
        gX_AtomicI32_Store(&slot->done, 1);
        gX_Model_AsyncSlotReset(slot);
        return 0;
    }
    if (gX_ThreadPool_Submit(&gX_modelAsyncPool, slot) != 0) {
        snprintf(slot->errorMsg, sizeof(slot->errorMsg), "Cannot queue async parse");
        gX_AtomicI32_Store(&slot->done, 1);
        gX_TraceLog(gX_LOG_ERROR, "MODEL: async queue full for '%s'", path);
        gX_Model_AsyncSlotReset(slot);
        return 0;
    }
    gX_TraceLog(gX_LOG_INFO, "MODEL: async parse queued for '%s'", path);
    return request;
}

//opencode: check if an async OBJ load has completed
gX_I1 gX_Model_AsyncLoadIsDone(gX_U32 request)
{
    gX_I1 done = true;
    if (request == 0) return true;
    pthread_mutex_lock(&gX_modelAsyncMutex);
    for (gX_I32 i = 0; i < GX_MODEL_ASYNC_MAX; i++) {
        gX_Model_AsyncSlot *slot = &gX_modelAsyncQueue[i];
        if (slot->busy && slot->request == request) {
            done = gX_AtomicI32_Load(&slot->done) != 0;
            break;
        }
    }
    pthread_mutex_unlock(&gX_modelAsyncMutex);
    return done;
}

//ai: GX-I175 — unload/remove abandons a pending request so it cannot
//    exhaust the queue or be consumed by a later model.
gX_I0 gX_Model_AsyncLoadCancel(gX_U32 request)
{
    if (request == 0) return;
    pthread_mutex_lock(&gX_modelAsyncMutex);
    for (gX_I32 i = 0; i < GX_MODEL_ASYNC_MAX; i++) {
        gX_Model_AsyncSlot *slot = &gX_modelAsyncQueue[i];
        if (!slot->busy || slot->request != request) continue;
        if (gX_AtomicI32_Load(&slot->done))
            gX_Model_AsyncSlotFreePayload(slot);
        else
            slot->abandoned = true;
        break;
    }
    pthread_mutex_unlock(&gX_modelAsyncMutex);
}

static gX_I32 gX_Model_AsyncMaterialOf(const gX_Model_AsyncSlot *slot,
    gX_U32 triangle)
{
    gX_I32 material;
    if (!slot->materialIds || slot->materialCount <= 0) return -1;
    material = slot->materialIds[triangle];
    if (material < 0 || material >= slot->materialCount) return -1;
    return material;
}

//ai: GX-I175 — split async triangles on the sync loader's mesh runs: object
//    boundaries and material changes, not global material buckets.
static gX_Model gX_Model_AsyncBuildSplit(gX_Model_AsyncSlot *slot,
    const gX_I8 *path, gX_I1 *failed)
{
    gX_Model result = {0};
    gX_U32 triangleCount = slot->triangleCount;
    gX_I32 materialCount = slot->materialCount;
    gX_I32 modelMaterialCount = materialCount > 0 ? materialCount : 1;
    gX_U32 meshCount = slot->meshCount;
    gX_U32 *triangleCounts = NULL;
    gX_U32 *triangleUsed = NULL;
    if (failed) *failed = 0;
    if (meshCount > 1 && (!slot->meshIds || !slot->meshMaterialIds)) {
        if (failed) *failed = 1;
        return result;
    }
    if (!slot->positions || triangleCount == 0 || meshCount <= 1)
        return result;

    result.transform = gX_Matrix_Identity();
    result.meshCount = (gX_I32)meshCount;
    result.meshMaterial = (gX_I32 *)calloc((size_t)meshCount,
        sizeof(gX_I32));
    result.meshes = (gX_Mesh *)calloc((size_t)meshCount, sizeof(gX_Mesh));
    result.materialCount = modelMaterialCount;
    result.materials = (gX_Material *)calloc((size_t)modelMaterialCount,
        sizeof(gX_Material));
    triangleCounts = (gX_U32 *)calloc((size_t)meshCount, sizeof(gX_U32));
    triangleUsed = (gX_U32 *)calloc((size_t)meshCount, sizeof(gX_U32));
    if (!result.meshMaterial || !result.meshes || !result.materials
        || !triangleCounts || !triangleUsed) {
        if (failed) *failed = 1;
        goto split_fail;
    }
    for (gX_U32 mesh = 0; mesh < meshCount; mesh++) {
        gX_I32 material = slot->meshMaterialIds[mesh];
        result.meshMaterial[mesh] = (material >= 0
            && material < modelMaterialCount) ? material : 0;
    }
    for (gX_U32 t = 0; t < triangleCount; t++) {
        gX_I32 mesh = slot->meshIds[t];
        if (mesh < 0 || (gX_U32)mesh >= meshCount) {
            if (failed) *failed = 1;
            goto split_fail;
        }
        triangleCounts[mesh]++;
    }
    for (gX_U32 mesh = 0; mesh < meshCount; mesh++) {
        gX_U32 vertexCount = triangleCounts[mesh] * 3;
        if (triangleCounts[mesh] == 0 || vertexCount / 3 != triangleCounts[mesh])
        {
            if (failed) *failed = 1;
            goto split_fail;
        }
        result.meshes[mesh].vertexCount = (gX_I32)vertexCount;
        result.meshes[mesh].triangleCount = (gX_I32)triangleCounts[mesh];
        result.meshes[mesh].vertices = (gX_F32 *)malloc(
            sizeof(gX_F32) * 3 * vertexCount);
        if (slot->normals)
            result.meshes[mesh].normals = (gX_F32 *)malloc(
                sizeof(gX_F32) * 3 * vertexCount);
        if (slot->texcoords)
            result.meshes[mesh].texcoords = (gX_F32 *)malloc(
                sizeof(gX_F32) * 2 * vertexCount);
        if (!result.meshes[mesh].vertices
            || (slot->normals && !result.meshes[mesh].normals)
            || (slot->texcoords && !result.meshes[mesh].texcoords)) {
            if (failed) *failed = 1;
            goto split_fail;
        }
    }
    for (gX_U32 t = 0; t < triangleCount; t++) {
        gX_I32 mesh = slot->meshIds[t];
        gX_U32 dest = triangleUsed[mesh] * 3;
        memcpy(&result.meshes[mesh].vertices[dest * 3],
            &slot->positions[t * 9], sizeof(gX_F32) * 9);
        if (slot->normals)
            memcpy(&result.meshes[mesh].normals[dest * 3],
                &slot->normals[t * 9], sizeof(gX_F32) * 9);
        if (slot->texcoords)
            memcpy(&result.meshes[mesh].texcoords[dest * 2],
                &slot->texcoords[t * 6], sizeof(gX_F32) * 6);
        triangleUsed[mesh]++;
    }
    for (gX_U32 mesh = 0; mesh < meshCount; mesh++) {
        gX_RHI_Mesh_Upload((gX_Mesh *)&result.meshes[mesh], false);
        if (!result.meshes[mesh].vboId || result.meshes[mesh].vaoId == 0) {
            if (failed) *failed = 1;
            goto split_fail;
        }
    }
    {
        const char *failHook = getenv("GX_T_MODEL_ASYNC_MATERIAL_FAIL_AT");
        gX_I32 failAt = (failHook && failHook[0])
            ? (gX_I32)strtol(failHook, NULL, 10) : 0;
        for (gX_I32 m = 0; m < modelMaterialCount; m++) {
            result.materials[m] = (failAt == m + 1)
                ? (gX_Material){0} : gX_Material_LoadDefault();
            if (!result.materials[m].maps) {
                if (failed) *failed = 1;
                goto split_fail;
            }
            if (m < materialCount)
                gX_Model_AsyncApplyMaterial(&result, &result.materials[m],
                    &slot->materials[m]);
        }
    }
    if (getenv("GX_T_MODEL_ASYNC_SPLIT_FAIL")) {
        if (failed) *failed = 1;
        goto split_fail;
    }
    if (getenv("GX_T_MODEL_ASYNC_MATERIAL_TRACE") && materialCount > 0
        && slot->materials)
        gX_TraceLog(gX_LOG_NOTICE,
            "MODEL_ASYNC_MATERIAL: path=%s count=%d meshes=%u "
            "diffuse=(%.3f,%.3f,%.3f) textures=%d",
            path, materialCount, meshCount, slot->materials[0].diffuse[0],
            slot->materials[0].diffuse[1], slot->materials[0].diffuse[2],
            result.ownedTextureCount);
    if (getenv("GX_T_MODEL_ASYNC_MATERIAL_TRACE")) {
        for (gX_U32 mesh = 0; mesh < meshCount; mesh++)
            gX_TraceLog(gX_LOG_NOTICE,
                "MODEL_ASYNC_SPLIT: mesh=%u verts=%d tris=%d material=%d",
                mesh, result.meshes[mesh].vertexCount,
                result.meshes[mesh].triangleCount,
                result.meshMaterial[mesh]);
    }
    if (getenv("GX_T_MODEL_TEXTURE_TRACE"))
        gX_TraceLog(gX_LOG_NOTICE, "MODEL_TEXTURE_OWN: path=%s count=%d",
            path, result.ownedTextureCount);
    free(triangleCounts);
    free(triangleUsed);
    return result;

split_fail:
    free(triangleCounts);
    free(triangleUsed);
    if (!result.meshes) result.meshCount = 0;
    if (!result.materials) result.materialCount = 0;
    gX_Model_Unload(result);
    return (gX_Model){0};
}

//opencode: retrieve parsed OBJ data (main thread) and create a raylib Model from it.
//   Must be called after AsyncLoadIsDone returns true. Frees the async slot.
gX_Model gX_Model_AsyncLoadFinish(gX_U32 request)
{
    gX_Model result = {0};
    Mesh rlMesh = {0};
    Model rlModel = {0};
    gX_Model_AsyncSlot taken = {0};
    gX_Model_AsyncSlot *slot = NULL;
    if (request == 0) return result;
    pthread_mutex_lock(&gX_modelAsyncMutex);
    for (gX_I32 i = 0; i < GX_MODEL_ASYNC_MAX; i++) {
        if (gX_modelAsyncQueue[i].busy
            && gX_modelAsyncQueue[i].request == request) {
            slot = &gX_modelAsyncQueue[i]; break;
        }
    }
    if (slot && gX_AtomicI32_Load(&slot->done) && !slot->abandoned) {
        //ai: GX-I175 — move the completed payload out under the mutex so a
        //    cancel or a new request cannot reclaim the slot during upload.
        taken = *slot;
        memset(slot, 0, sizeof(*slot));
    } else if (slot && slot->abandoned
        && gX_AtomicI32_Load(&slot->done)) {
        gX_Model_AsyncSlotFreePayload(slot);
    }
    pthread_mutex_unlock(&gX_modelAsyncMutex);
    if (!taken.busy) return result;
    slot = &taken;

    if (slot->warningMsg[0])
        gX_TraceLog(gX_LOG_WARNING, "MODEL: %s", slot->warningMsg);
    if (slot->errorMsg[0]) {
        gX_TraceLog(gX_LOG_ERROR, "MODEL: async load failed for '%s': %s",
            slot->path, slot->errorMsg);
        goto cleanup;
    }
    if (!slot->positions || slot->vertexCount == 0) {
        gX_TraceLog(gX_LOG_ERROR, "MODEL: async load returned no vertices for '%s'",
            slot->path);
        goto cleanup;
    }

    if (slot->meshCount > 1 && slot->meshIds) {
        gX_I1 splitFailed = 0;
        result = gX_Model_AsyncBuildSplit(slot, slot->path, &splitFailed);
        if (splitFailed) {
            gX_TraceLog(gX_LOG_ERROR,
                "MODEL: async material split OOM for '%s'", slot->path);
            goto cleanup;
        }
        if (result.meshCount > 0) goto cleanup;
    }

    // Create raylib Mesh from the parsed vertex data
    rlMesh.vertexCount = (int)slot->vertexCount;
    rlMesh.triangleCount = (int)slot->triangleCount;
    rlMesh.vertices = slot->positions;     // transfer ownership
    rlMesh.normals   = slot->normals;
    rlMesh.texcoords = slot->texcoords;
    gX_RHI_Mesh_Upload((gX_Mesh *)&rlMesh, false);
    if (!rlMesh.vboId || rlMesh.vaoId == 0) {
        gX_TraceLog(gX_LOG_ERROR,
            "MODEL: async GPU upload failed for '%s'", slot->path);
        gX_RHI_Mesh_Delete((gX_Mesh *)&rlMesh);
        goto cleanup;
    }

    // Build raylib Model from the mesh
    //opencode: D12 — backend loader
    rlModel = gX_Model_ConvertToBackend(raylib_Model_LoadFromMesh(gX_Mesh_ConvertFromBackend(rlMesh)));
    if (rlModel.meshCount > 0 && rlModel.meshes) {
        rlModel.meshes[0] = rlMesh; // replace with our uploaded mesh
    }
    result = gX_Model_ConvertFromBackend(rlModel);
    if (result.meshCount == 0)
        gX_RHI_Mesh_Delete((gX_Mesh *)&rlMesh);
    if (result.meshCount > 0) {
        gX_I32 usedMaterial = gX_Model_AsyncMaterialOf(slot, 0);
        if (usedMaterial < 0) {
            for (gX_U32 triangle = 1; triangle < slot->triangleCount;
                    triangle++) {
                usedMaterial = gX_Model_AsyncMaterialOf(slot, triangle);
                if (usedMaterial >= 0) break;
            }
        }
        gX_I32 sourceMaterial = (usedMaterial >= 0
            && usedMaterial < slot->materialCount) ? usedMaterial : 0;
        if (usedMaterial >= 0 && usedMaterial < result.materialCount
            && result.meshMaterial)
            result.meshMaterial[0] = usedMaterial;
        if (slot->materialCount > 0 && slot->materials
            && result.materialCount > 0 && result.materials) {
            gX_Model_AsyncApplyMaterial(&result, &result.materials[0],
                &slot->materials[sourceMaterial]);
            if (getenv("GX_T_MODEL_ASYNC_MATERIAL_TRACE"))
                gX_TraceLog(gX_LOG_NOTICE,
                    "MODEL_ASYNC_MATERIAL: path=%s count=%d "
                    "diffuse=(%.3f,%.3f,%.3f) tex=%d textures=%d",
                    slot->path, slot->materialCount,
                    slot->materials[sourceMaterial].diffuse[0],
                    slot->materials[sourceMaterial].diffuse[1],
                    slot->materials[sourceMaterial].diffuse[2],
                    result.materials[0].maps
                        && result.materials[0].maps[gX_MATERIAL_MAP_ALBEDO]
                            .texture.id > 0 ? 1 : 0,
                    result.ownedTextureCount);
        }
        if (getenv("GX_T_MODEL_TEXTURE_TRACE"))
            gX_TraceLog(gX_LOG_NOTICE, "MODEL_TEXTURE_OWN: path=%s count=%d",
                slot->path, result.ownedTextureCount);
        //opencode: the model now owns the uploaded mesh vertex arrays; do
        //   not free them again at cleanup (UnloadModel would double-free).
        slot->positions = NULL;
        slot->normals = NULL;
        slot->texcoords = NULL;
    }

cleanup:
    if (result.meshCount > 0)
        gX_Model_PrepareAttributes(&result, slot->path);
    gX_Model_AsyncSlotFreePayload(slot);
    return result;
}

//opencode: N64 stub — no threads/tinyobj on N64; callers treat as done.

//opencode: diagnostic flags — see forensic thought 008 (disabled by default,
//   re-enable by setting the function body to return 1 for debugging)
gX_I1 gX_DIAG_GFX_PIPELINE_GET(void);
gX_I1 gX_DIAG_GFX_PIPELINE_SET(gX_I1 v);
gX_I1 gX_DIAG_GFX_SHADER_STATE_GET(void);
gX_I1 gX_DIAG_GFX_SHADER_STATE_SET(gX_I1 v);
static gX_I1 s_gX_DIAG = 0;
gX_I1 gX_DIAG_GFX_PIPELINE_GET(void) { return s_gX_DIAG; }
gX_I1 gX_DIAG_GFX_PIPELINE_SET(gX_I1 v) { s_gX_DIAG = v; return v; }
gX_I1 gX_DIAG_GFX_SHADER_STATE_GET(void) { return s_gX_DIAG; }
gX_I1 gX_DIAG_GFX_SHADER_STATE_SET(gX_I1 v) { s_gX_DIAG = v; return v; }

gX_Material gX_Material_LoadDefault(gX_I0) {
    return raylib_Material_LoadDefault();
}

gX_Mesh gX_Mesh_GenCube(gX_F32 width, gX_F32 height, gX_F32 length) {
    gX_TraceLog_WRAPPERS(gX_LOG_INFO,"Generating cube mesh");
    Mesh mes = GenMeshCube(width,height,length);
    gX_Mesh mesh = gX_Mesh_ConvertFromBackend(mes);
    return mesh;
}

//opencode: added GenPlane for water renderer
gX_Mesh gX_Mesh_GenPlane(gX_F32 width, gX_F32 length, gX_I32 resX, gX_I32 resZ) {
    Mesh mes = GenMeshPlane(width, length, resX, resZ);
    return gX_Mesh_ConvertFromBackend(mes);
}

//opencode: added GenCylinder implementation for clock renderer
gX_Mesh gX_Mesh_GenCylinder(gX_F32 radius, gX_F32 height, gX_I32 slices) {
    Mesh mes = GenMeshCylinder(radius, height, slices);
    return gX_Mesh_ConvertFromBackend(mes);
}

//ai: Z-aligned cylinder mesh — raylib generates Y-aligned cylinders while
//   ODE's cylinder geometry (and so the gX cylinder body) runs along Z;
//   rotating the generated vertices about X keeps physics and pixels
//   aligned without a render-side base rotation.
gX_Mesh gX_Mesh_GenCylinderZ(gX_F32 radius, gX_F32 height, gX_I32 slices) {
    Mesh mes = GenMeshCylinder(radius, height, slices);
    for (int v = 0; v < mes.vertexCount; v++) {
        gX_F32 x = mes.vertices[v * 3 + 0];
        gX_F32 y = mes.vertices[v * 3 + 1];
        gX_F32 z = mes.vertices[v * 3 + 2];
        mes.vertices[v * 3 + 0] = x;
        mes.vertices[v * 3 + 1] = z;
        mes.vertices[v * 3 + 2] = -y;
        if (mes.normals) {
            gX_F32 nx = mes.normals[v * 3 + 0];
            gX_F32 ny = mes.normals[v * 3 + 1];
            gX_F32 nz = mes.normals[v * 3 + 2];
            mes.normals[v * 3 + 0] = nx;
            mes.normals[v * 3 + 1] = nz;
            mes.normals[v * 3 + 2] = -ny;
        }
    }
    return gX_Mesh_ConvertFromBackend(mes);
}

//ai: height-grid mesh — the visual twin of a wrapper heightfield: the
//   heights are row-major (x fastest, same as gX_PhysicsWorld_AddHeightfield)
//   and `size` scales (width, height, depth); the field is centered like the
//   collider. Normals come from the triangle faces.
gX_Mesh gX_Mesh_GenHeightGrid(const gX_F32 *heights, gX_I32 widthSamples,
    gX_I32 depthSamples, gX_F32v3 size) {
    Mesh mes = {0};
    if (!heights || widthSamples < 2 || depthSamples < 2)
        return gX_Mesh_ConvertFromBackend(mes);
    gX_I64 vertexCount64 = (gX_I64)widthSamples * (gX_I64)depthSamples;
    gX_I64 indexCount64 = ((gX_I64)widthSamples - 1)
        * ((gX_I64)depthSamples - 1) * 6;
    if (vertexCount64 > 65535 || indexCount64 > 2147483647LL)
        return gX_Mesh_ConvertFromBackend(mes);
    gX_I32 vertexCount = (gX_I32)vertexCount64;
    gX_I32 indexCount = (gX_I32)indexCount64;
    mes.vertexCount = vertexCount;
    mes.triangleCount = indexCount / 3;
    mes.vertices = (float *)MemAlloc((unsigned int)(vertexCount * 3)
        * sizeof(float));
    mes.normals = (float *)MemAlloc((unsigned int)(vertexCount * 3)
        * sizeof(float));
    mes.texcoords = (float *)MemAlloc((unsigned int)(vertexCount * 2)
        * sizeof(float));
    mes.indices = (unsigned short *)MemAlloc((unsigned int)indexCount
        * sizeof(unsigned short));
    if (!mes.vertices || !mes.normals || !mes.texcoords || !mes.indices) {
        if (mes.vertices) MemFree(mes.vertices);
        if (mes.normals) MemFree(mes.normals);
        if (mes.texcoords) MemFree(mes.texcoords);
        if (mes.indices) MemFree(mes.indices);
        Mesh empty = {0};
        return gX_Mesh_ConvertFromBackend(empty);
    }
    for (gX_I32 i = 0; i < widthSamples; i++) {
        for (gX_I32 j = 0; j < depthSamples; j++) {
            gX_I32 v = i * depthSamples + j;
            gX_F32 u = (gX_F32)i / (gX_F32)(widthSamples - 1);
            gX_F32 w = (gX_F32)j / (gX_F32)(depthSamples - 1);
            mes.vertices[v * 3 + 0] = (u - 0.5f) * size.x;
            mes.vertices[v * 3 + 1] = heights[v] * size.y;
            mes.vertices[v * 3 + 2] = (w - 0.5f) * size.z;
            mes.texcoords[v * 2 + 0] = u;
            mes.texcoords[v * 2 + 1] = w;
            mes.normals[v * 3 + 0] = 0.0f;
            mes.normals[v * 3 + 1] = 1.0f;
            mes.normals[v * 3 + 2] = 0.0f;
        }
    }
    gX_I32 index = 0;
    for (gX_I32 i = 0; i < widthSamples - 1; i++) {
        for (gX_I32 j = 0; j < depthSamples - 1; j++) {
            unsigned short a = (unsigned short)(i * depthSamples + j);
            unsigned short b = (unsigned short)((i + 1) * depthSamples + j);
            unsigned short c = (unsigned short)((i + 1) * depthSamples + j + 1);
            unsigned short d = (unsigned short)(i * depthSamples + j + 1);
            mes.indices[index++] = a;
            mes.indices[index++] = b;
            mes.indices[index++] = c;
            mes.indices[index++] = a;
            mes.indices[index++] = c;
            mes.indices[index++] = d;
        }
    }
    //ai: face normals (the flat grid needs no smoothing for terrain).
    for (gX_I32 t = 0; t < mes.triangleCount; t++) {
        unsigned short ia = mes.indices[t * 3 + 0];
        unsigned short ib = mes.indices[t * 3 + 1];
        unsigned short ic = mes.indices[t * 3 + 2];
        gX_F32 ax = mes.vertices[ia * 3], ay = mes.vertices[ia * 3 + 1],
            az = mes.vertices[ia * 3 + 2];
        gX_F32 bx = mes.vertices[ib * 3], by = mes.vertices[ib * 3 + 1],
            bz = mes.vertices[ib * 3 + 2];
        gX_F32 cx = mes.vertices[ic * 3], cy = mes.vertices[ic * 3 + 1],
            cz = mes.vertices[ic * 3 + 2];
        gX_F32 e1x = bx - ax, e1y = by - ay, e1z = bz - az;
        gX_F32 e2x = cx - ax, e2y = cy - ay, e2z = cz - az;
        gX_F32 nx = e1y * e2z - e1z * e2y;
        gX_F32 ny = e1z * e2x - e1x * e2z;
        gX_F32 nz = e1x * e2y - e1y * e2x;
        gX_F32 len = sqrtf(nx * nx + ny * ny + nz * nz);
        if (len > 1e-6f) {
            nx /= len;
            ny /= len;
            nz /= len;
        } else {
            nx = 0.0f;
            ny = 1.0f;
            nz = 0.0f;
        }
        mes.normals[ia * 3 + 0] = nx;
        mes.normals[ia * 3 + 1] = ny;
        mes.normals[ia * 3 + 2] = nz;
        mes.normals[ib * 3 + 0] = nx;
        mes.normals[ib * 3 + 1] = ny;
        mes.normals[ib * 3 + 2] = nz;
        mes.normals[ic * 3 + 0] = nx;
        mes.normals[ic * 3 + 1] = ny;
        mes.normals[ic * 3 + 2] = nz;
    }
    return gX_Mesh_ConvertFromBackend(mes);
}

gX_Mesh gX_Mesh_GenSphere(gX_F32 radius, gX_I32 rings, gX_I32 slices) {
    gX_TraceLog_WRAPPERS(gX_LOG_INFO,"Generating sphere mesh");
    //Mesh mes = GenMeshSphere(radius,rings,slices);
    gX_Mesh mesh = raylib_Mesh_GenSphere(radius,rings,slices);
    //gX_TraceLog(gX_LOG_DEBUG,"WRAPPERS: mes.vboId %i",mes.vboId);
    gX_TraceLog_WRAPPERS(gX_LOG_DEBUG,"done1");
    //gX_Mesh mesh = gX_MeshPtr_ConvertFromBackend(&mes);
    gX_TraceLog_WRAPPERS(gX_LOG_DEBUG,"done2");
    return mesh;
}

//opencode: generic torus primitive
gX_Mesh gX_Mesh_GenTorus(gX_F32 radius, gX_F32 size, gX_I32 radSeq, gX_I32 sides) {
    Mesh mes = GenMeshTorus(radius, size, radSeq, sides);
    return gX_Mesh_ConvertFromBackend(mes);
}

//opencode: generic torus-knot primitive
gX_Mesh gX_Mesh_GenKnot(gX_F32 radius, gX_F32 size, gX_I32 radSeq, gX_I32 sides) {
    Mesh mes = GenMeshKnot(radius, size, radSeq, sides);
    return gX_Mesh_ConvertFromBackend(mes);
}

gX_I0 gX_Mesh_Unload(gX_Mesh mesh) {
    //opencode: D12 — backend loader
    raylib_Mesh_Unload(mesh);
}

gX_I1 gX_Mesh_Draw(gX_Mesh mesh, gX_Material material, gX_Matrix transform) {
    //opencode: routing — check if the material's shader program is registered for raw draw.
    if (gX_GL_IsRawProgram((gX_U32)material.shader.id)) {
        return gX_Raw_Mesh_Draw(mesh);
    } else {
        raylib_Mesh_Draw(mesh, material, transform);
        return 1;
    }
}

gX_I0 gX_Mesh_GenTangents(gX_Mesh *mesh) {
    //GenMeshTangents((Mesh*)mesh);
    raylib_Mesh_GenTangents(mesh);
}

//ai: GX-I175 — own only file textures created by this OBJ/MTL load.
static gX_I1 gX_Model_TrackOwnedTexture(gX_Model *model, gX_U32 textureID) {
    gX_U32 defaultTexture = gX_RHI_Tex_GetDefault();
    gX_U32 *grown;
    if (!textureID || textureID == defaultTexture) return 1;
    for (gX_I32 i = 0; i < model->ownedTextureCount; i++)
        if (model->ownedTextureIDs[i] == textureID) return 1;
    grown = (gX_U32 *)realloc(model->ownedTextureIDs,
        (size_t)(model->ownedTextureCount + 1) * sizeof(gX_U32));
    if (!grown) return 0;
    model->ownedTextureIDs = grown;
    model->ownedTextureIDs[model->ownedTextureCount++] = textureID;
    if (getenv("GX_T_MODEL_TEXTURE_TRACE"))
        gX_TraceLog(gX_LOG_NOTICE,
            "MODEL_TEXTURE_ID: id=%u default=%u", textureID, defaultTexture);
    return 1;
}

static gX_I0 gX_Model_ClearTextureID(gX_Model *model, gX_U32 textureID) {
    for (gX_I32 material = 0; material < model->materialCount; material++) {
        if (!model->materials[material].maps) continue;
        for (gX_I32 map = 0; map < 11; map++) {
            if (model->materials[material].maps[map].texture.id == textureID)
                model->materials[material].maps[map].texture = (gX_Texture){0};
        }
    }
}

static gX_I0 gX_Model_UnloadOwnedTextures(gX_Model *model) {
    if (!model->ownedTextureIDs) return;
    for (gX_I32 i = 0; i < model->ownedTextureCount; i++) {
        gX_U32 textureID = model->ownedTextureIDs[i];
        if (textureID && textureID != gX_RHI_Tex_GetDefault()) {
            gX_Texture texture = {0};
            texture.id = textureID;
            gX_Texture_Unload(texture);
        }
    }
    if (getenv("GX_T_MODEL_TEXTURE_TRACE"))
        gX_TraceLog(gX_LOG_NOTICE, "MODEL_TEXTURE_UNLOAD: count=%d",
            model->ownedTextureCount);
    free(model->ownedTextureIDs);
    model->ownedTextureIDs = NULL;
    model->ownedTextureCount = 0;
}

static gX_I0 gX_Model_GenerateMissingUVs(gX_Model *model,
    const gX_I8 *path)
{
    gX_I32 generated = 0;
    for (gX_U32 mi = 0; mi < (gX_U32)model->meshCount; mi++)
    {
        gX_Mesh *mesh = &model->meshes[mi];
        gX_U32 vc = (gX_U32)mesh->vertexCount;
        gX_U32 missing = 0;
        if (mesh->vertices == NULL || vc < 1) continue;
        if (mesh->texcoords != NULL)
        {
            for (gX_U32 v = 0; v < vc * 2; v++)
                if (!isfinite(mesh->texcoords[v])) missing++;
        }
        else missing = vc * 2;
        if (missing == 0) continue;
        gX_F32 min[3] = {mesh->vertices[0], mesh->vertices[1], mesh->vertices[2]};
        gX_F32 max[3] = {min[0], min[1], min[2]};
        for (gX_U32 v = 1; v < vc; v++)
        {
            for (gX_I32 axis = 0; axis < 3; axis++)
            {
                gX_F32 value = mesh->vertices[v * 3 + axis];
                if (value < min[axis]) min[axis] = value;
                if (value > max[axis]) max[axis] = value;
            }
        }
        gX_F32 center[3] = {
            (min[0] + max[0]) * 0.5f,
            (min[1] + max[1]) * 0.5f,
            (min[2] + max[2]) * 0.5f};
        gX_F32 *uv = mesh->texcoords;
        gX_I1 generatedAll = (uv == NULL);
        if (uv == NULL)
        {
            uv = (gX_F32*)malloc((size_t)vc * 2 * sizeof(gX_F32));
            if (!uv) {
                gX_TraceLog(gX_LOG_WARNING,
                    "MODEL: UV fallback allocation failed for mesh %u", mi);
                continue;
            }
            mesh->texcoords = uv;
        }
        for (gX_U32 v = 0; v < vc; v++)
        {
            if (!generatedAll && isfinite(uv[v * 2 + 0])
                && isfinite(uv[v * 2 + 1])) continue;
            gX_F64 dx = (gX_F64)mesh->vertices[v * 3 + 0] - center[0];
            gX_F64 dy = (gX_F64)mesh->vertices[v * 3 + 1] - center[1];
            gX_F64 dz = (gX_F64)mesh->vertices[v * 3 + 2] - center[2];
            gX_F64 radius = sqrt(dx * dx + dy * dy + dz * dz);
            gX_F32 u = 0.5f;
            gX_F32 t = 0.5f;
            if (isfinite(radius) && radius > 1.0e-8) {
                gX_F64 y = dy / radius;
                if (y > 1.0) y = 1.0;
                if (y < -1.0) y = -1.0;
                u = (gX_F32)(0.5 + atan2(dz, dx)
                    / (2.0 * 3.14159265358979323846));
                t = (gX_F32)(0.5 - asin(y) / 3.14159265358979323846);
            }
            if (!isfinite(u)) u = 0.5f;
            if (!isfinite(t)) t = 0.5f;
            uv[v * 2 + 0] = u;
            uv[v * 2 + 1] = t;
        }
        if (mesh->vaoId > 0 && mesh->vboId != NULL)
        {
            gX_RHI_VAO_Bind(mesh->vaoId);
            if (mesh->vboId[1] == 0)
                mesh->vboId[1] = gX_RHI_Buffer_Create("mesh_texcoord");
            gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, mesh->vboId[1]);
            gX_RHI_Buffer_Data(gX_RHI_ARRAY_BUFFER,
                (gX_U32)(vc * 2 * sizeof(gX_F32)), uv, gX_RHI_STATIC_DRAW);
            gX_RHI_Attrib_Pointer(1, 2, gX_RHI_FLOAT, 0, 0, NULL);
            gX_RHI_Attrib_Enable(1);
            gX_RHI_VAO_Bind(0);
            gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, 0);
        }
        generated++;
    }
    if (generated > 0)
        gX_TraceLog(gX_LOG_INFO,
            "UVGEN: '%s' generated spherical TEXCOORD_0 for %d mesh(es)",
            path ? (const char *)path : "?", generated);
}

static gX_I0 gX_Model_SanitizeMissingNormals(gX_Mesh *mesh)
{
    if (mesh->normals == NULL) return;
    for (int v = 0; v < mesh->vertexCount; v++) {
        if (!isfinite(mesh->normals[v * 3])
            || !isfinite(mesh->normals[v * 3 + 1])
            || !isfinite(mesh->normals[v * 3 + 2])) {
            mesh->normals[v * 3] = 0.0f;
            mesh->normals[v * 3 + 1] = 1.0f;
            mesh->normals[v * 3 + 2] = 0.0f;
        }
    }
}

//ai: GX-I175 — smooth normal generation for vertices an importer left absent.
static gX_I0 gX_Model_GenerateSmoothNormals(gX_Mesh *mesh)
{
    //opencode: smooth normals — weld by quantized position (hash
    //   buckets, O(n)) and average normalized face normals, so
    //   normal-less OBJs (smooth-shaded in Blender, exported
    //   without vn) render smooth instead of faceted. Vertices
    //   sharing a position but differing in UV stay split (seams
    //   preserved). Indexed meshes resolve faces via indices;
    //   soup meshes use sequential triples.
    {
        gX_U32 nverts = (gX_U32)mesh->vertexCount;
        gX_U32 indexCount = (mesh->indices != NULL && mesh->triangleCount > 0)
            ? (gX_U32)mesh->triangleCount * 3 : nverts;
        gX_U32 buckets = 4096;
        while (buckets < nverts && buckets < (1u << 20)) buckets <<= 1;
        gX_I32 *weldHead = (gX_I32*)malloc((size_t)buckets * sizeof(gX_I32));
        gX_I32 *weldNext = (gX_I32*)malloc((size_t)nverts * sizeof(gX_I32));
        gX_U32 *weldRep = (gX_U32*)malloc((size_t)nverts * sizeof(gX_U32));
        if (weldHead && weldNext && weldRep) {
            for (gX_U32 b = 0; b < buckets; b++) weldHead[b] = -1;
            for (gX_U32 v = 0; v < nverts; v++) {
                weldNext[v] = -1;
                weldRep[v] = v;
                gX_F32 *p = &mesh->vertices[v * 3];
                gX_F32 sx = p[0] * 1000.0f;
                gX_F32 sy = p[1] * 1000.0f;
                gX_F32 sz = p[2] * 1000.0f;
                const gX_F32 limit = 2.0e9f;
                gX_I32 qx = 0;
                gX_I32 qy = 0;
                gX_I32 qz = 0;
                if (isfinite(sx))
                    qx = (gX_I32)(sx > limit ? limit
                        : sx < -limit ? -limit : sx);
                if (isfinite(sy))
                    qy = (gX_I32)(sy > limit ? limit
                        : sy < -limit ? -limit : sy);
                if (isfinite(sz))
                    qz = (gX_I32)(sz > limit ? limit
                        : sz < -limit ? -limit : sz);
                gX_U32 h = (((gX_U32)qx * 1973u)
                    ^ ((gX_U32)qy * 9277u)
                    ^ ((gX_U32)qz * 26699u)) & (buckets - 1);
                gX_I32 found = -1;
                gX_I32 probes = 0;
                for (gX_I32 u = weldHead[h]; u >= 0
                    && probes < 64; u = weldNext[(gX_U32)u]) {
                    gX_F32 *q = &mesh->vertices[(gX_U32)u * 3];
                    probes++;
                    if (q[0] == p[0] && q[1] == p[1] && q[2] == p[2]) {
                        gX_I1 uvSame = 1;
                        if (mesh->texcoords != NULL) {
                            gX_F32 *t0 = &mesh->texcoords[(gX_U32)u * 2];
                            gX_F32 *t1 = &mesh->texcoords[v * 2];
                            if (t0[0] != t1[0] || t0[1] != t1[1]) uvSame = 0;
                        }
                        if (uvSame) { found = u; break; }
                    }
                }
                if (found >= 0) {
                    weldRep[v] = weldRep[(gX_U32)found];
                } else {
                    weldNext[v] = weldHead[h];
                    weldHead[h] = (gX_I32)v;
                }
            }
            for (gX_U32 f = 0; f + 2 < indexCount; f += 3) {
                gX_U32 i0, i1, i2;
                if (mesh->indices != NULL && mesh->triangleCount > 0) {
                    gX_U16 *idx = (gX_U16*)mesh->indices;
                    i0 = idx[f]; i1 = idx[f + 1]; i2 = idx[f + 2];
                    if (i0 >= nverts || i1 >= nverts || i2 >= nverts) continue;
                } else {
                    i0 = f; i1 = f + 1; i2 = f + 2;
                    if (i2 >= nverts) break;
                }
                gX_F32 *v0 = &mesh->vertices[i0 * 3];
                gX_F32 *v1 = &mesh->vertices[i1 * 3];
                gX_F32 *v2 = &mesh->vertices[i2 * 3];
                gX_F64 e1[3] = {v1[0]-v0[0], v1[1]-v0[1], v1[2]-v0[2]};
                gX_F64 e2[3] = {v2[0]-v0[0], v2[1]-v0[1], v2[2]-v0[2]};
                gX_F64 n[3] = {e1[1]*e2[2]-e1[2]*e2[1],
                    e1[2]*e2[0]-e1[0]*e2[2],
                    e1[0]*e2[1]-e1[1]*e2[0]};
                gX_F64 nlen = sqrt(n[0]*n[0]+n[1]*n[1]+n[2]*n[2]);
                if (!isfinite(nlen) || nlen <= 1.0e-12) continue;
                n[0] /= nlen; n[1] /= nlen; n[2] /= nlen;
                gX_F32 *n0 = &mesh->normals[weldRep[i0] * 3];
                gX_F32 *n1 = &mesh->normals[weldRep[i1] * 3];
                gX_F32 *n2 = &mesh->normals[weldRep[i2] * 3];
                n0[0] += (gX_F32)n[0]; n0[1] += (gX_F32)n[1];
                n0[2] += (gX_F32)n[2];
                n1[0] += (gX_F32)n[0]; n1[1] += (gX_F32)n[1];
                n1[2] += (gX_F32)n[2];
                n2[0] += (gX_F32)n[0]; n2[1] += (gX_F32)n[1];
                n2[2] += (gX_F32)n[2];
            }
            for (gX_U32 v = 0; v < nverts; v++) {
                gX_F32 *nv = &mesh->normals[weldRep[v] * 3];
                gX_F32 len = sqrtf(nv[0]*nv[0]+nv[1]*nv[1]+nv[2]*nv[2]);
                if (isfinite(len) && len > 0.0001f) {
                    nv[0]/=len; nv[1]/=len; nv[2]/=len;
                } else {
                    nv[0] = 0.0f; nv[1] = 1.0f; nv[2] = 0.0f;
                }
            }
            for (gX_U32 v = 0; v < nverts; v++) {
                if (weldRep[v] != v) {
                    mesh->normals[v * 3] = mesh->normals[weldRep[v] * 3];
                    mesh->normals[v * 3 + 1] = mesh->normals[weldRep[v] * 3 + 1];
                    mesh->normals[v * 3 + 2] = mesh->normals[weldRep[v] * 3 + 2];
                }
            }
            free(weldHead);
            free(weldNext);
            free(weldRep);
        } else {
            free(weldHead);
            free(weldNext);
            free(weldRep);
        }
    }
    // Normalize accumulated normals
    for (int v = 0; v < mesh->vertexCount; v++) {
        gX_F32 *nv = &mesh->normals[v*3];
        gX_F32 len = sqrtf(nv[0]*nv[0]+nv[1]*nv[1]+nv[2]*nv[2]);
        if (isfinite(len) && len > 0.0001f) {
                    nv[0]/=len; nv[1]/=len; nv[2]/=len;
                } else {
                    nv[0] = 0.0f; nv[1] = 1.0f; nv[2] = 0.0f;
                }
    }
}

//ai: GX-I175 — generated attributes must reach the GPU even when the loader
//    uploaded only positions.
gX_I0 gX_Model_RefreshAttribute(gX_Mesh *mesh, gX_I32 slot,
    gX_I32 components, const gX_F32 *data)
{
    if (!mesh || !mesh->vboId || !data) return;
    if (mesh->vaoId > 0 && mesh->vboId[slot] == 0)
    {
        gX_RHI_VAO_Bind(mesh->vaoId);
        mesh->vboId[slot] = gX_RHI_Buffer_Create("mesh_attribute");
        gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, mesh->vboId[slot]);
        gX_RHI_Buffer_Data(gX_RHI_ARRAY_BUFFER,
            (gX_U32)(mesh->vertexCount * components * sizeof(gX_F32)),
            data, gX_RHI_STATIC_DRAW);
        gX_RHI_Attrib_Pointer(slot, components, gX_RHI_FLOAT, 0, 0, NULL);
        gX_RHI_Attrib_Enable(slot);
        gX_RHI_VAO_Bind(0);
        gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, 0);
        return;
    }
    if (mesh->vboId[slot] == 0) return;
    gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, mesh->vboId[slot]);
    gX_RHI_Buffer_Data(gX_RHI_ARRAY_BUFFER,
        (gX_U32)(mesh->vertexCount * components * sizeof(gX_F32)),
        data, gX_RHI_STATIC_DRAW);
    gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, 0);
}

//ai: GX-I175 — public loaders finalize finite attributes before returning;
//    the GFX preparation path reuses the generated counts for its trace.
gX_I32 gX_Model_PrepareAttributes(gX_Model *model, const gX_I8 *path)
{
    gX_I32 generated = 0;
    if (!model || !model->meshes || model->meshCount <= 0)
        return model ? model->generatedNormalMeshes : 0;
    gX_Model_GenerateMissingUVs(model, path);
    for (gX_I32 mi = 0; mi < model->meshCount; mi++) {
        gX_Mesh *mesh = &model->meshes[mi];
        gX_U32 vc = (gX_U32)mesh->vertexCount;
        gX_F32 *authored;
        gX_F32 *generatedNormals;
        gX_I1 anyMissing;
        gX_I1 allMissing;
        if (mesh->vertices == NULL || vc < 3) continue;
        anyMissing = (mesh->normals == NULL);
        allMissing = (mesh->normals == NULL);
        if (mesh->normals != NULL) {
            anyMissing = 0;
            allMissing = 1;
            for (gX_U32 v = 0; v < vc; v++) {
                gX_I1 missing = !isfinite(mesh->normals[v * 3])
                    || !isfinite(mesh->normals[v * 3 + 1])
                    || !isfinite(mesh->normals[v * 3 + 2]);
                if (missing) anyMissing = 1;
                else allMissing = 0;
            }
        }
        if (!anyMissing) {
            gX_Model_RefreshAttribute(mesh, 2, 3, mesh->normals);
            continue;
        }
        {
            gX_F32 *oldNormals = mesh->normals;
            authored = allMissing ? NULL : oldNormals;
            generatedNormals = (gX_F32*)calloc((size_t)vc * 3,
                sizeof(gX_F32));
            if (generatedNormals == NULL) {
                gX_TraceLog(gX_LOG_WARNING,
                    "MODEL: normal fallback allocation failed for mesh %d", mi);
                gX_Model_SanitizeMissingNormals(mesh);
                gX_Model_RefreshAttribute(mesh, 2, 3, mesh->normals);
                continue;
            }
            mesh->normals = generatedNormals;
            gX_Model_GenerateSmoothNormals(mesh);
            if (authored != NULL) {
                for (gX_U32 v = 0; v < vc; v++) {
                    if (isfinite(authored[v * 3])
                        && isfinite(authored[v * 3 + 1])
                        && isfinite(authored[v * 3 + 2]))
                        continue;
                    authored[v * 3] = generatedNormals[v * 3];
                    authored[v * 3 + 1] = generatedNormals[v * 3 + 1];
                    authored[v * 3 + 2] = generatedNormals[v * 3 + 2];
                }
                free(generatedNormals);
                mesh->normals = authored;
            } else if (oldNormals != NULL) {
                free(oldNormals);
            }
        }
        gX_Model_RefreshAttribute(mesh, 2, 3, mesh->normals);
        generated++;
    }
    if (generated > 0) model->generatedNormalMeshes += generated;
    return model->generatedNormalMeshes;
}

gX_Model gX_Model_Load(const gX_I8 *path) {
    gX_I8 resolved[1024];
    const gX_I8 *loadPath = path;
    //ai: external preset asset resolution; fail closed on root escapes.
    gX_I32 overrideResult = gX_Path_ResolveOverride("model", path, resolved,
        sizeof(resolved));
    if (overrideResult < 0) {
        gX_TraceLog(gX_LOG_ERROR, "MODEL: refused unsafe asset path '%s'",
            path ? (const char *)path : "?");
        return (gX_Model){0};
    }
    if (overrideResult > 0) {
        loadPath = resolved;
        gX_TraceLog(gX_LOG_TRACE, "MODEL: external resolve '%s' -> '%s'",
            path ? (const char *)path : "?", (const char *)loadPath);
    }
    //opencode: D12 — backend loader
    Model modell = gX_Model_ConvertToBackend(raylib_Model_Load(loadPath));
    //opencode: v0.3.8 - guest fallback: registered guest roots may carry the
    //   model when gX's own resources lack it (loaded from GX_ASSETS dirs)
    if (modell.meshCount == 0) {
        //ai: GX-I175 — a zero-mesh backend result may still own fallback maps.
        gX_Model_Unload(gX_Model_ConvertFromBackend(modell));
        modell = (Model){0};
        const gX_I8 *guest = gX_Path_GuestFallback("model", loadPath);
        if (guest) {
            gX_TraceLog(gX_LOG_INFO, "MODEL: guest fallback '%s' -> '%s'", loadPath ? loadPath : "?", guest);
            modell = gX_Model_ConvertToBackend(raylib_Model_Load(guest));
        }
    }
    if (modell.meshCount == 0) {
        gX_Model_Unload(gX_Model_ConvertFromBackend(modell));
        modell = (Model){0};
        gX_TraceLog(gX_LOG_WARNING, "MODEL: Failed to load '%s' — check file exists and format", path ? path : "null");
        return (gX_Model){0};
    }
    //GenMeshTangents(&modell.meshes[0]);
    gX_Model model = gX_Model_ConvertFromBackend(modell);
    gX_I1 isObj = gX_Model_PathIsObj(path);
    //opencode: mipmap + trilinear for material maps (forest speckle hunt):
    //   loaders upload the base level only, so minification aliases (2K
    //   bark on 2cm twigs sparkled black at distance). 11 = map slots in
    //   gX_MATERIALMAPINDEX (common/enum.h X-list); NPOT mips are core GL.
    for (gX_I32 mai = 0; mai < model.materialCount; mai++) {
        if (model.materials[mai].maps == NULL) continue;
        for (gX_I32 mpi = 0; mpi < 11; mpi++) {
            gX_U32 tid = model.materials[mai].maps[mpi].texture.id;
            if (tid == 0) continue;
            if (isObj && !gX_Model_TrackOwnedTexture(&model, tid)) {
                gX_Texture texture = {0};
                texture.id = tid;
                gX_Model_ClearTextureID(&model, tid);
                gX_Texture_Unload(texture);
                continue;
            }
            gX_RHI_Tex_GenMipmap(tid, gX_RHI_TEXTURE_2D);
            gX_RHI_Tex_Param(tid, gX_RHI_TEXTURE_2D,
                gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR_MIPMAP_LINEAR);
        }
    }
    gX_Model_PrepareAttributes(&model, path);
    if (isObj && getenv("GX_T_MODEL_TEXTURE_TRACE")) {
        const gX_I32 slots[4] = {gX_MATERIAL_MAP_ALBEDO,
            gX_MATERIAL_MAP_METALNESS, gX_MATERIAL_MAP_NORMAL,
            gX_MATERIAL_MAP_HEIGHT};
        const gX_I8 *names[4] = {"albedo", "metalness", "normal", "height"};
        for (gX_I32 material = 0; material < model.materialCount; material++) {
            if (!model.materials || !model.materials[material].maps) continue;
            for (gX_I32 i = 0; i < 4; i++)
                gX_TraceLog(gX_LOG_NOTICE,
                    "MODEL_TEXTURE_MAP: material=%d slot=%s id=%u",
                    material, names[i],
                    model.materials[material].maps[slots[i]].texture.id);
        }
        gX_TraceLog(gX_LOG_NOTICE, "MODEL_TEXTURE_OWN: path=%s count=%d",
            path ? (const char *)path : "?", model.ownedTextureCount);
    }
    return model;
}

gX_Model gX_Model_LoadMesh(gX_Mesh mesh) {
    //opencode: D12 — backend loader
    return raylib_Model_LoadFromMesh(mesh);
}

gX_I0 gX_Model_Unload(gX_Model model) {
    gX_Model_UnloadOwnedTextures(&model);
    //opencode: D12 — backend loader
    raylib_Model_Unload(model);
}

gX_I0 gX_Model_Draw(gX_Model model) {
    if (model.meshCount == 0) return;
    //opencode: D10 — delegate to DrawEx (RHI path via raylib_Mesh_Draw);
    //   replaces raylib DrawModel (rlgl batch path).
    gX_Model_DrawEx(model, (gX_F32v3){0.0f, 0.0f, 0.0f}, (gX_F32v3){0.0f, 1.0f, 0.0f},
        0.0f, (gX_F32v3){1.0f, 1.0f, 1.0f}, (gX_Color){255, 255, 255, 255});
}

//opencode: wireframe draw wrapper for wireframe renderer
gX_I0 gX_Model_Draw_Wires(gX_Model model) {
    //opencode: D10 — unified RHI wireframe draw for both backends (was:
    //   raylib DrawModelWires for raylib, direct-VAO path for GLFW). The
    //   rlgl DrawMesh path is bypassed entirely: set default program + MVP
    //   + white diffuse + texture0, bind the VAO, draw with LINE mode.
    //   The model data is valid (VAO created by UploadMesh); only the rlgl
    //   draw path was broken on GLFW Core Profile.
    {
        gX_U32 program = gX_RHI_Shader_GetDefault();
        if (program > 0 && model.meshCount > 0 && model.meshes != NULL) {
            for (gX_I32 mi = 0; mi < model.meshCount; mi++) {
                gX_U32 vaoId = model.meshes[mi].vaoId;
                gX_I32 triCount = model.meshes[mi].triangleCount;
                if (vaoId > 0 && triCount > 0) {
                    gX_I32 locMVP = gX_RHI_GetUniformLocation(program, "mvp");
                    gX_I32 locDiff = gX_RHI_GetUniformLocation(program, "colDiffuse");
                    gX_I32 locTex0 = gX_RHI_GetUniformLocation(program, "texture0");

                    gX_RHI_Shader_Use((gX_U32)program);

                    gX_Matrix view = gX_RHI_Matrix_GetModelview();
                    gX_Matrix proj = gX_RHI_Matrix_GetProjection();
                    gX_Matrix mvp = gX_Matrix_Multiply(proj, gX_Matrix_Multiply(view, model.transform));
                    if (locMVP >= 0) gX_RHI_UniformMatrix(locMVP, 1, 1, &mvp.m0);

                    float cd[4] = {1.0f, 1.0f, 1.0f, 1.0f};
                    if (locDiff >= 0) gX_RHI_UniformVec4(locDiff, 1, cd);

                    gX_RHI_Tex_BindOnUnit(gX_RHI_Tex_GetDefault(), 0);
                    if (locTex0 >= 0) gX_RHI_UniformInt(locTex0, 0);

                    gX_RHI_PolygonMode(gX_RHI_FRONT_AND_BACK, gX_RHI_LINE);
                    gX_RHI_VAO_Bind(vaoId);
                    //opencode: index type is ALWAYS short (U16 struct
                    //   contract - see gl_draw.c).
                    gX_U32 idxType = gX_RHI_UNSIGNED_SHORT;
                    if (model.meshes[mi].indices) {
                        gX_RHI_DrawElements(gX_RHI_TRIANGLES, (gX_U32)(triCount*3), idxType, NULL);
                    } else {
                        gX_RHI_DrawArrays(gX_RHI_TRIANGLES, 0, (gX_U32)model.meshes[mi].vertexCount);
                    }
                    gX_RHI_VAO_Bind(0);
                    gX_RHI_PolygonMode(gX_RHI_FRONT_AND_BACK, gX_RHI_FILL);
                }
            }
        }
    }
}

//opencode: GLFW bypass — raylib's DrawModel/DrawMesh has texture sampler
//   binding issues in the GLFW backend (texture0 sampler location may be -1,
//   material textures may not bind). We do a MINIMAL bypass: just bind the
//   VAO and call glDrawElements. We do NOT touch the shader, uniforms, or
//   textures — those were set up by the caller (e.g., gX_RendererGFX_Model_Draw
//   for the GFX scene, which sets 90+ PBR uniforms before calling us).
//   We also do NOT call rlEnableShader or change matrices, since the caller
//   has already set up the render state. This way the GFX PBR shader's
//   carefully-tuned uniforms (enableLighting, hasAlbedoMap, metalness, etc.)
//   remain in effect, and the bypass only does what raylib's DrawMesh does
//   but correctly: issue the glDrawElements call.
//
//opencode: v2 — found that the GFX PBR shader's vertex shader needs `mvp`,
//   `matModel`, `matNormal` uniforms which the GFX code does NOT set before
//   calling the bypass. With these at default (zero) values, `gl_Position`
//   becomes (0,0,0,0) and all triangles are degenerate → no fragments. We now
//   compute and upload these matrices in the bypass. Other uniforms
//   (viewPosition, lightPosition, etc. in the gX_Std UBO) are still set by
//   the GFX code via gX_Shader_SetValue_* — we don't touch those.
gX_I0 gX_Model_Draw_Parameters(gX_Model model, gX_Model_Parameters params) {
    //opencode: delegate to gX_Model_DrawEx which uses raylib_Mesh_Draw (works with
    //   custom shaders). DrawMesh (used previously) silently fails with custom
    //   shaders (water renderer) — the root cause was that params.scale defaults
    //   to 0 when not set by the caller, causing the model to render at zero scale
    //   (invisible). Default to 1.0 if scale is 0.
    gX_F32 s = (params.scale == 0.0f) ? 1.0f : params.scale;
    //opencode: honor params.color as tint — was hardcoded white, so element
    //   color had zero effect on model rendering. Zero color = not set = white.
    gX_Color tint = params.color;
    if (tint.r == 0 && tint.g == 0 && tint.b == 0 && tint.a == 0) {
        tint = (gX_Color){255, 255, 255, 255};
    }
    gX_Model_DrawEx(model,
        (gX_F32v3){params.position.x, params.position.y, params.position.z},
        (gX_F32v3){0, 1, 0}, 0,
        (gX_F32v3){s, s, s},
        tint);
}
//opencode: draw model with an externally-bound shader program (the caller has
//   already enabled it and uploaded element uniforms). Unlike raylib_Mesh_Draw
//   (which re-enables the material shader and restores the default at the end,
//   so an external BeginShader bracket can't survive), this path uses the
//   explicit program + locs for matrices and binds only the diffuse map to
//   unit 0 (sampler via locs[5], e.g. "texture0").
//   locs = {mvp, matModel, matNormal, matView, matProjection, texture0}
//   (-1 entries are skipped). The material diffuse COLOR is not applied —
//   the element shader's albedoColor uniform handles color.
gX_I0 gX_Model_Draw_Parameters_WithShader(gX_Model model, gX_Model_Parameters params,
    gX_U32 programId, const gX_I32 *locs) {
    if (!locs || programId == 0) return;
    gX_F32 s = (params.scale == 0.0f) ? 1.0f : params.scale;
    if (s == 0.0f) s = 1.0f;

    gX_Matrix matScale = gX_Matrix_Scale(s, s, s);
    gX_Matrix matTranslation = gX_Matrix_Translate(params.position.x, params.position.y, params.position.z);
    gX_Matrix matTransform = gX_Matrix_Multiply(matScale, matTranslation);
    gX_Matrix modelMat = gX_Matrix_Multiply(model.transform, matTransform);

    gX_Matrix view = gX_RHI_Matrix_GetModelview();
    gX_Matrix proj = gX_RHI_Matrix_GetProjection();
    gX_Matrix normalMat = gX_Matrix_Transpose(gX_Matrix_Invert(modelMat));
    gX_Matrix mvp = gX_Matrix_Multiply(proj, gX_Matrix_Multiply(view, modelMat));

    gX_RHI_Shader_Use(programId);
    if (locs[0] >= 0) gX_RHI_UniformMatrix(locs[0], 1, 1, &mvp.m0);
    if (locs[1] >= 0) gX_RHI_UniformMatrix(locs[1], 1, 1, &modelMat.m0);
    if (locs[2] >= 0) gX_RHI_UniformMatrix(locs[2], 1, 1, &normalMat.m0);
    if (locs[3] >= 0) gX_RHI_UniformMatrix(locs[3], 1, 1, &view.m0);
    if (locs[4] >= 0) gX_RHI_UniformMatrix(locs[4], 1, 1, &proj.m0);

    for (gX_I32 i = 0; i < model.meshCount; i++) {
        gX_I32 matIdx = (model.meshMaterial != NULL) ? model.meshMaterial[i] : 0;
        if (matIdx >= model.materialCount) matIdx = 0;
        gX_Material *mat = (model.materialCount > 0) ? &model.materials[matIdx] : NULL;

        gX_Mesh mesh = model.meshes[i];
        if (mat && mat->maps[MATERIAL_MAP_DIFFUSE].texture.id > 0) {
            gX_RHI_ActiveTexture(gX_RHI_TEXTURE0);
            gX_RHI_Tex_Bind(mat->maps[MATERIAL_MAP_DIFFUSE].texture.id, gX_RHI_TEXTURE_2D);
            if (locs[5] >= 0) gX_RHI_UniformInt(locs[5], 0);
        }
        if (mesh.vaoId == 0) continue;
        gX_RHI_VAO_Bind(mesh.vaoId);
        if (mesh.indices) {
            //opencode: index type is ALWAYS short (U16 struct contract).
            gX_U32 idxType = gX_RHI_UNSIGNED_SHORT;
            gX_RHI_DrawElements(gX_RHI_TRIANGLES, (gX_U32)(mesh.triangleCount * 3), idxType, NULL);
        } else {
            gX_RHI_DrawArrays(gX_RHI_TRIANGLES, 0, (gX_U32)mesh.vertexCount);
        }
        gX_RHI_VAO_Bind(0);
    }
}

//opencode: draw model with extended transform (uses raylib DrawModelEx)
gX_I0 gX_Model_DrawEx(gX_Model model, gX_F32v3 position,
                       gX_F32v3 rotationAxis, gX_F32 rotationAngle,
                       gX_F32v3 scale, gX_Color tint) {
    raylib_Model_DrawEx(model, position, rotationAxis, rotationAngle, scale, tint);
}

gX_RayCollision gX_RayCollision_Sphere(gX_Ray ray, gX_Sphere sphere) {
    Ray r = gX_Ray_ConvertToBackend(ray);
    RayCollision col = GetRayCollisionSphere(r,(Vector3){sphere.pos.x,sphere.pos.y,sphere.pos.z},sphere.radius);
    return gX_RayCollision_ConvertFromBackend(col);
}

gX_RayCollision gX_RayCollision_Mesh(gX_Ray ray, gX_Mesh mesh, gX_Matrix matrix) {
    Ray r = gX_Ray_ConvertToBackend(ray);
    Mesh m = gX_Mesh_ConvertToBackend(mesh);
    Matrix mat = gX_Matrix_ConvertToBackend(matrix);
    RayCollision col = GetRayCollisionMesh(r,m,mat);
    return gX_RayCollision_ConvertFromBackend(col);
}

//opencode: Model_Wrapper implementation (moved from common/utils.c)

gX_I0 gX_Model_Wrapper_Load(gX_Model_Wrapper *mw) {
    mw->model = gX_Model_Load(mw->path);
    mw->loadingState.loaded = true;
}

gX_I0 gX_Model_Wrapper_Unload(gX_Model_Wrapper *mw) {
    gX_Model_Unload(mw->model);
    mw->loadingState.loaded = false;
}

gX_I0 gX_Model_Wrapper_Update(gX_Model_Wrapper *mw) {
    gX_I1 loadasapstate = (maindata.backendLoaded && mw->loadingState.loadAsap);
    gX_I1 loadbeforestate = false;
    gX_I1 unloadafterstate = false;
    if ((mw->loadingState.load || loadasapstate || loadbeforestate) && !(mw->loadingState.loaded)) {
        gX_Model_Wrapper_Load(mw);
    }
    if ((mw->loadingState.unload || unloadafterstate) && mw->loadingState.loaded) {
        gX_Model_Wrapper_Unload(mw);
    }
    if (mw->loadingState.reload && mw->loadingState.loaded) {
        gX_Model_Wrapper_Unload(mw);
        gX_Model_Wrapper_Load(mw);
    }
}
