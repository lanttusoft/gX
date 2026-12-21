/**********************************************************************************************
*
*   [gX: src/renderer/gfx/glb_loader.c]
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


//ai: GX-I240 — GLB extraction is load-time metadata work; size-favor this unit.
//[ai: idea=GX-I268] Clang defines __GNUC__ but ignores GCC optimize pragmas.
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC optimize("Os")
#endif

//opencode: post-parse GLB files for all extensions + node hierarchy + animations
//   raylib's LoadModel() discards cgltf data after extracting meshes/materials/textures.
//   This file re-parses the GLB via cgltf (which ships inside raylib) to extract
//   all metadata raylib doesn't pass through: KHR_lights_punctual, KHR_materials_*,
//   KHR_texture_transform, node hierarchy, animations, and extras.
//   NOTE: CGLTF_IMPLEMENTATION is NOT defined here — raylib's rmodels.c defines it
//   and implementation symbols are linked from libraylib.a.
//   D15: header vendored into src/external/ (also works for the GLFW build).
#include <errno.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#include <stdlib.h>

#include "../../../external/raylib/src/external/cgltf.h"

#include "../../common/log.h"
#include "../../common/platform.h"
#ifndef GX_LEAN_RELEASE
#include "../../gxmath/constants.h"
#endif
#include "../gfx.h"
#include "model.h"
#include "light.h"
#include "glb_loader.h"
#include "boilerplate.h"
//ai: COLOR_1 lives in independent VAO attribute 9, outside raylib's 0..8 mesh contract.
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_buf.h"
#include "../../rhi/rhi_state.h"

//ai: GX-I108 — lexical and canonical containment for external glTF images.
static gX_I1 glb_image_uri_lexically_safe(const gX_I8 *uri)
{
    if (!uri || !uri[0]) return 0;
    if (uri[0] == '/' || uri[0] == '\\') return 0;
    if (strchr((const char *)uri, ':')) return 0;
    const gX_I8 *p = uri;
    while (*p) {
        while (*p == '/' || *p == '\\') p++;
        const gX_I8 *start = p;
        while (*p && *p != '/' && *p != '\\') p++;
        if ((size_t)(p - start) == 2 && start[0] == '.'
            && start[1] == '.') return 0;
    }
    return 1;
}

//ai: GX-I243 — sidecar confinement fails closed on truncation, root
//    canonicalization failure and indeterminate sidecar resolution.
static gX_I1 glb_path_within_root(const gX_I8 *candidate, const gX_I8 *root)
{
    if (!candidate || !root || !root[0]) return 0;
    size_t n = strlen((const char *)root);
    if (strncmp((const char *)candidate, (const char *)root, n) != 0)
        return 0;
    if (root[n - 1] == '/' || root[n - 1] == '\\') return 1;
    return candidate[n] == 0 || candidate[n] == '/' || candidate[n] == '\\';
}

gX_I1 gX_RendererGFX_GLB_ValidateImageConfinement(const gX_I8 *path)
{
#if defined(GX_GLES)
    (void)path;
    return 1;
#else
    if (!path || !path[0]) return 0;
    cgltf_options options = {0};
    cgltf_data *data = NULL;
    cgltf_result result = cgltf_parse_file(&options, (const char *)path, &data);
    if (result != cgltf_result_success) {
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "GLTF_CONFINEMENT: cannot parse '%s' — failing closed", path);
        return 0;
    }
    gX_I8 root[1024];
    gX_I32 rootLength = snprintf((char *)root, sizeof(root), "%s", (const char *)path);
    if (rootLength < 0 || (size_t)rootLength >= sizeof(root)) {
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "GLTF_CONFINEMENT: model path too long '%s' — failing closed", path);
        cgltf_free(data);
        return 0;
    }
    gX_I8 *slash = strrchr((char *)root, '/');
    gX_I8 *bslash = strrchr((char *)root, '\\');
    if (bslash && (!slash || bslash > slash)) slash = bslash;
    if (!slash) {
        snprintf((char *)root, sizeof(root), ".");
    } else if (slash == root) {
        slash[1] = 0;
    } else {
        *slash = 0;
    }
    gX_I8 rootReal[1024];
    if (gX_Platform_RealPath(root, rootReal, sizeof(rootReal)) != 0) {
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "GLTF_CONFINEMENT: cannot resolve model directory '%s' — failing closed",
            path);
        cgltf_free(data);
        return 0;
    }
    gX_I1 safe = 1;
    for (gX_I32 kind = 0; kind < 2 && safe; kind++) {
        cgltf_size count = kind == 0 ? data->images_count
            : data->buffers_count;
        const char *label = kind == 0 ? "image" : "buffer";
        for (cgltf_size i = 0; i < count; i++) {
            const char *uri = kind == 0 ? data->images[i].uri
                : data->buffers[i].uri;
            if (!uri || !uri[0] || strncmp(uri, "data:", 5) == 0) continue;
            if (!glb_image_uri_lexically_safe((const gX_I8 *)uri)) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "GLTF_CONFINEMENT: rejected lexical %s uri='%s' model='%s'",
                    label, uri, path);
                safe = 0;
                break;
            }
            gX_I8 joined[2048], real[2048];
            gX_I32 joinedLength = snprintf((char *)joined, sizeof(joined), "%s/%s",
                (const char *)rootReal, uri);
            if (joinedLength < 0 || (size_t)joinedLength >= sizeof(joined)) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "GLTF_CONFINEMENT: %s uri='%s' path too long model='%s' — failing closed",
                    label, uri, path);
                safe = 0;
                break;
            }
            errno = 0;
            if (gX_Platform_RealPath(joined, real, sizeof(real)) != 0) {
                if (errno == ENOENT || errno == ENOTDIR)
                    continue;
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "GLTF_CONFINEMENT: cannot resolve %s uri='%s' model='%s' — failing closed",
                    label, uri, path);
                safe = 0;
                break;
            }
            if (!glb_path_within_root(real, rootReal)) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "GLTF_CONFINEMENT: %s uri='%s' resolves outside model='%s'",
                    label, uri, path);
                safe = 0;
                break;
            }
        }
    }
    cgltf_free(data);
    return safe;
#endif
}

//ai: opt-in mask extraction mirrors raylib's all-node triangle traversal, including instanced nodes.
gX_I0 gX_RendererGFX_GLB_TerrainMasksLoad(gX_RendererGFX_Model *Model)
{
    if (!Model || !Model->glbData || Model->glbData->terrainMaskBuffers) return;
    gX_I1 Requested = 0;
    for (gX_I32 Index = 0; Index < Model->params.materialOverrideCount; Index++)
        Requested |= Model->params.materialOverrides[Index].terrainBlend;
    if (!Requested || Model->model.meshCount <= 0) return;
    const gX_I8 *Path = Model->loadedPath[0] ? Model->loadedPath : Model->path;
    cgltf_options Options = {0};
    cgltf_data *Data = NULL;
    cgltf_result Result = cgltf_parse_file(&Options, Path, &Data);
    if (Result == cgltf_result_success) Result = cgltf_load_buffers(&Options, Data, Path);
    if (Result == cgltf_result_success) Result = cgltf_validate(Data);
    if (Result != cgltf_result_success)
    {
        gX_TraceLog_GFX(gX_LOG_WARNING, "TERRAIN_BLEND: mask parse failed for '%s' (%d)", Path, (gX_I32)Result);
        cgltf_free(Data);
        return;
    }
    gX_U32 *Buffers = calloc((size_t)Model->model.meshCount, sizeof(*Buffers));
    if (!Buffers)
    {
        gX_TraceLog_GFX(gX_LOG_WARNING, "TERRAIN_BLEND: mask buffer allocation failed for '%s'", Path);
        cgltf_free(Data);
        return;
    }
    gX_I32 PreviousVAO = 0, PreviousBuffer = 0;
    gX_RHI_GetIntegerv(gX_RHI_VERTEX_ARRAY_BINDING, &PreviousVAO);
    gX_RHI_GetIntegerv(gX_RHI_ARRAY_BUFFER_BINDING, &PreviousBuffer);
    gX_I32 MeshIndex = 0;
    for (cgltf_size NodeIndex = 0; NodeIndex < Data->nodes_count; NodeIndex++)
    {
        cgltf_mesh *Mesh = Data->nodes[NodeIndex].mesh;
        if (!Mesh) continue;
        for (cgltf_size PrimitiveIndex = 0; PrimitiveIndex < Mesh->primitives_count; PrimitiveIndex++)
        {
            cgltf_primitive *Primitive = &Mesh->primitives[PrimitiveIndex];
            if (Primitive->type != cgltf_primitive_type_triangles) continue;
            if (MeshIndex >= Model->model.meshCount) break;
            gX_I32 NativeIndex = MeshIndex++;
            const gX_RendererGFX_MaterialOverride *Override =
                gX_RendererGFX_Model_MeshOverride(Model, NativeIndex);
            if (!Override || !Override->terrainBlend || Override->terrainAlbedoMapID <= 0) continue;
            cgltf_accessor *Mask = NULL;
            cgltf_accessor *Tint = NULL;
            gX_I32 FirstColor = -1;
            for (cgltf_size AttributeIndex = 0; AttributeIndex < Primitive->attributes_count; AttributeIndex++)
            {
                cgltf_attribute *Attribute = &Primitive->attributes[AttributeIndex];
                if (Attribute->type != cgltf_attribute_type_color) continue;
                if (FirstColor < 0) FirstColor = Attribute->index;
                if (Attribute->index == 1) Mask = Attribute->data;
                if (Attribute->index == 0) Tint = Attribute->data;
            }
            gX_Mesh *NativeMesh = &Model->model.meshes[NativeIndex];
            if (!Mask || (Mask->type != cgltf_type_vec3 && Mask->type != cgltf_type_vec4)
                || Mask->count != (cgltf_size)NativeMesh->vertexCount || NativeMesh->vaoId == 0)
            {
                gX_TraceLog_GFX(gX_LOG_WARNING, "TERRAIN_BLEND: mesh %d has no compatible COLOR_1 mask", NativeIndex);
                continue;
            }
            if (Mask->count > 0xFFFFFFFFu / sizeof(gX_F32)) continue;
            gX_F32 *Values = malloc((size_t)Mask->count * sizeof(*Values));
            if (!Values)
            {
                gX_TraceLog_GFX(gX_LOG_WARNING, "TERRAIN_BLEND: mesh %d mask allocation failed", NativeIndex);
                continue;
            }
            gX_I1 Valid = 1;
            for (cgltf_size Vertex = 0; Vertex < Mask->count; Vertex++)
            {
                cgltf_float Color[4] = {0};
                if (!cgltf_accessor_read_float(Mask, Vertex, Color, 4) || !isfinite(Color[0]))
                {
                    Valid = 0;
                    break;
                }
                Values[Vertex] = fmaxf(0.0f, fminf(1.0f, Color[0]));
            }
            if (Valid)
            {
                if (FirstColor != 0 && !Model->params.useTopTint && NativeMesh->colors)
                {
                    for (cgltf_size Vertex = 0; Vertex < Mask->count; Vertex++)
                    {
                        cgltf_float Color[4] = {1.0f, 1.0f, 1.0f, 1.0f};
                        if (Tint && Tint->count == Mask->count)
                            cgltf_accessor_read_float(Tint, Vertex, Color, 4);
                        for (gX_I32 Channel = 0; Channel < 4; Channel++)
                            NativeMesh->colors[Vertex * 4 + Channel] = (gX_U8)
                                (fmaxf(0.0f, fminf(1.0f, Color[Channel])) * 255.0f);
                    }
                    if (NativeMesh->vboId && NativeMesh->vboId[3])
                    {
                        gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, NativeMesh->vboId[3]);
                        gX_RHI_Buffer_SubData(gX_RHI_ARRAY_BUFFER, 0,
                            (gX_U32)(Mask->count * 4), NativeMesh->colors);
                    }
                }
                Buffers[NativeIndex] = gX_RHI_Buffer_Create("terrain COLOR_1 mask");
                if (Buffers[NativeIndex])
                {
                    gX_RHI_VAO_Bind(NativeMesh->vaoId);
                    gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, Buffers[NativeIndex]);
                    gX_RHI_Buffer_Data(gX_RHI_ARRAY_BUFFER, (gX_U32)(Mask->count * sizeof(*Values)), Values, gX_RHI_STATIC_DRAW);
                    gX_RHI_Attrib_Pointer(9, 1, gX_RHI_FLOAT, 0, 0, NULL);
                    gX_RHI_Attrib_Enable(9);
                }
            }
            else gX_TraceLog_GFX(gX_LOG_WARNING, "TERRAIN_BLEND: mesh %d COLOR_1 read failed", NativeIndex);
            free(Values);
        }
    }
    gX_RHI_VAO_Bind((gX_U32)PreviousVAO);
    gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, (gX_U32)PreviousBuffer);
    Model->glbData->terrainMaskBuffers = Buffers;
    Model->glbData->terrainMaskCount = Model->model.meshCount;
    cgltf_free(Data);
}

static gX_F32v3 cgltf_float3_to_gX(const cgltf_float *v) {
    return (gX_F32v3){v[0], v[1], v[2]};
}

static gX_I0 quat_to_euler(const cgltf_float *q, gX_F32 *outX, gX_F32 *outY, gX_F32 *outZ) {
    // quaternion to euler (degrees), ZYX order
    gX_F32 sinr_cosp = 2.0f * (q[3] * q[0] + q[1] * q[2]);
    gX_F32 cosr_cosp = 1.0f - 2.0f * (q[0] * q[0] + q[1] * q[1]);
    *outX = atan2f(sinr_cosp, cosr_cosp) * 180.0f / 3.14159265f;
    gX_F32 sinp = 2.0f * (q[3] * q[1] - q[2] * q[0]);
    *outY = (fabsf(sinp) >= 1.0f) ? copysignf(90.0f, sinp) : asinf(sinp) * 180.0f / 3.14159265f;
    gX_F32 siny_cosp = 2.0f * (q[3] * q[2] + q[0] * q[1]);
    gX_F32 cosy_cosp = 1.0f - 2.0f * (q[1] * q[1] + q[2] * q[2]);
    *outZ = atan2f(siny_cosp, cosy_cosp) * 180.0f / 3.14159265f;
}

static gX_I0 copy_extras(char *dst, cgltf_size dstLen, const cgltf_extras *extras) {
    if (extras && extras->data && extras->data[0]) {
        strncpy(dst, extras->data, dstLen - 1);
        dst[dstLen - 1] = '\0';
        // truncate if too long
        size_t len = strlen(dst);
        if (len >= dstLen - 4) {
            strcpy(dst + dstLen - 5, " ...");
        }
    } else {
        dst[0] = '\0';
    }
}

static gX_I0 fill_tex_transform(gX_RendererGFX_GLB_TexTransform *dst, const cgltf_texture_view *view) {
    dst->hasTransform = view->has_transform ? 1 : 0;
    if (dst->hasTransform) {
        dst->offset.x = view->transform.offset[0];
        dst->offset.y = view->transform.offset[1];
        dst->scale.x  = view->transform.scale[0];
        dst->scale.y  = view->transform.scale[1];
        dst->rotation = view->transform.rotation;
    }
}

//[ai: reason="dynamic map-scale metadata tables share the GLB data lifecycle"]
gX_I0 gX_RendererGFX_GLB_Free(gX_RendererGFX_GLB_Data *data) {
    if (!data) return;
    for (gX_I32 Index = 0; Index < data->terrainMaskCount; Index++)
        if (data->terrainMaskBuffers[Index]) gX_RHI_Buffer_Delete(data->terrainMaskBuffers[Index]);
    free(data->terrainMaskBuffers);
    //ai: full-source routing arrays share the GLB data lifecycle.
    free(data->alphaModes);
    free(data->alphaCutoffs);
    free(data->blendOpacities);
    free(data->materials);
    free(data->nodes);
    free(data->lightIndices);
#ifndef GX_LEAN_RELEASE
    free(data->lightBasePos);
    free(data->lightBaseDir);
#endif
    for (gX_I32 ai = 0; ai < data->animCount && ai < GX_GLB_MAX_ANIMS; ai++) {
        for (gX_I32 ci = 0; ci < data->animations[ai].channelCount
            && ci < GX_GLB_MAX_ANIM_CHANNELS; ci++) {
            gX_RendererGFX_GLB_AnimChannel *ch = &data->animations[ai].channels[ci];
            if (ch->times)  { free(ch->times);  ch->times = 0; }
            if (ch->values) { free(ch->values); ch->values = 0; }
        }
    }
    free(data);
}

//[ai: reason="unused source materials must not seed model-wide defaults"]
static gX_I1 glb_material_referenced(const cgltf_data *Data, gX_I32 Material)
{
    if (!Data || Material < 0) return 0;
    for (cgltf_size Mesh = 0; Mesh < Data->meshes_count; Mesh++) {
        for (cgltf_size Primitive = 0;
            Primitive < Data->meshes[Mesh].primitives_count; Primitive++) {
            if (Data->meshes[Mesh].primitives[Primitive].material
                == &Data->materials[Material]) return 1;
        }
    }
    return 0;
}

#ifndef GX_LEAN_RELEASE
static gX_F32v3 glb_rotate_model_direction(gX_F32v3 Direction,
    gX_F32v3 Rotation)
{
    gX_Matrix Rot = gX_Matrix_RotateXYZ((gX_F32v3){
        Rotation.x * gX_DEG2RAD,
        Rotation.y * gX_DEG2RAD,
        Rotation.z * gX_DEG2RAD});
    gX_F32v3 Out = gX_F32v3_Transform(Direction, Rot);
    gX_F32 Len = sqrtf(Out.x * Out.x + Out.y * Out.y + Out.z * Out.z);
    if (isfinite(Len) && Len > 1e-6f) {
        Out.x /= Len;
        Out.y /= Len;
        Out.z /= Len;
    }
    return Out;
}

//[ai: reason="an opt-in environment sun requires unique equivalent directionals"]
static gX_I0 glb_apply_environment_sun(const cgltf_data *data,
    gX_RendererGFX *gfx, gX_RendererGFX_Model *model,
    gX_RendererGFX_GLB_Data *glb)
{
    gX_I32 DirectionalCount = 0;
    gX_I32 ValidCount = 0;
    gX_I32 DistinctCount = 0;
    gX_F32v3 Direction = {0.0f, 0.0f, -1.0f};
    gX_F32v3 Color = {1.0f, 1.0f, 1.0f};
    gX_F32 Intensity = 0.0f;
    for (cgltf_size li = 0; li < data->lights_count; li++) {
        cgltf_light *cl = &data->lights[li];
        if (cl->type != cgltf_light_type_directional) continue;
        DirectionalCount++;
        cgltf_node *node = NULL;
        for (cgltf_size ni = 0; ni < data->nodes_count; ni++) {
            if (data->nodes[ni].light == cl) {
                node = &data->nodes[ni];
                break;
            }
        }
        if (!node) continue;
        cgltf_float world[16];
        cgltf_node_transform_world(node, world);
        gX_F32v3 Dir = {-world[8], -world[9], -world[10]};
        gX_F32 Len = sqrtf(Dir.x * Dir.x + Dir.y * Dir.y + Dir.z * Dir.z);
        if (!isfinite(Len) || Len < 1e-6f) continue;
        Dir.x /= Len;
        Dir.y /= Len;
        Dir.z /= Len;
        if (fabsf(Dir.x) < 1e-8f) Dir.x = 0.0f;
        if (fabsf(Dir.y) < 1e-8f) Dir.y = 0.0f;
        if (fabsf(Dir.z) < 1e-8f) Dir.z = 0.0f;
        if (!isfinite(cl->intensity) || cl->intensity < 0.0f
            || !isfinite(cl->color[0]) || !isfinite(cl->color[1])
            || !isfinite(cl->color[2])) continue;
        gX_F32 Red = cl->color[0] < 0.0f ? 0.0f
            : (cl->color[0] > 1.0f ? 1.0f : cl->color[0]);
        gX_F32 Green = cl->color[1] < 0.0f ? 0.0f
            : (cl->color[1] > 1.0f ? 1.0f : cl->color[1]);
        gX_F32 Blue = cl->color[2] < 0.0f ? 0.0f
            : (cl->color[2] > 1.0f ? 1.0f : cl->color[2]);
        if (ValidCount == 0) {
            Direction = Dir;
            Color = (gX_F32v3){Red, Green, Blue};
            Intensity = cl->intensity;
            ValidCount = 1;
            continue;
        }
        ValidCount++;
        gX_F32 Dot = Direction.x * Dir.x + Direction.y * Dir.y
            + Direction.z * Dir.z;
        gX_F32 ColorDelta = fabsf(Color.x - Red)
            + fabsf(Color.y - Green) + fabsf(Color.z - Blue);
        gX_F32 IntensityTolerance = 0.001f * fmaxf(1.0f, Intensity);
        if (Dot < 0.9995f || ColorDelta > 0.003f
            || fabsf(Intensity - cl->intensity) > IntensityTolerance)
            DistinctCount++;
    }
    if (ValidCount == 0) {
        gX_TraceLog(gX_LOG_WARNING,
            "GLB: environment sun requested but no usable directional light; scene sun kept");
        return;
    }
    if (DistinctCount > 0 || ValidCount != DirectionalCount) {
        gX_TraceLog(gX_LOG_WARNING,
            "GLB: environment sun ambiguous across %d directional lights; scene sun kept",
            DirectionalCount);
        return;
    }
    glb->savedSunDir = gfx->sun.dir;
    glb->savedSunColor = gfx->sun.color;
    glb->savedSunDiffuseTint = gfx->sun.diffuseTint;
    glb->savedSunSpecularTint = gfx->sun.specularTint;
    glb->savedSunBrightness = gfx->sun.brightness;
    glb->savedSunOwnerUid = gfx->sun.ownerUid;
    glb->sunBaseDir = Direction;
    glb->sunApplied = 1;
    gfx->sun.ownerUid = model->uid;
    gfx->sun.dir = glb_rotate_model_direction(Direction,
        model->params.rotation);
    gfx->sun.color = (gX_Color){
        (gX_U8)(Color.x * 255.0f + 0.5f),
        (gX_U8)(Color.y * 255.0f + 0.5f),
        (gX_U8)(Color.z * 255.0f + 0.5f), 255};
    gfx->sun.diffuseTint = gfx->sun.color;
    gfx->sun.specularTint = gfx->sun.color;
    gfx->sun.brightness = Intensity / 100.0f;
    gX_TraceLog(gX_LOG_INFO,
        "GLB: environment sun applied from %d equivalent directionals dir=(%.3f,%.3f,%.3f) color=(%u,%u,%u) brightness=%.2f",
        ValidCount, gfx->sun.dir.x, gfx->sun.dir.y, gfx->sun.dir.z,
        gfx->sun.color.r, gfx->sun.color.g, gfx->sun.color.b,
        gfx->sun.brightness);
}

//[ai: reason="imported lights and owned sun follow the model instance TRS"]
gX_I0 gX_RendererGFX_GLB_UpdateModelLights(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model)
{
    if (!gfx || !model || !model->glbData) return;
    gX_RendererGFX_GLB_Data *glb = model->glbData;
    gX_Matrix Trs = gX_RendererGFX_Model_WorldMatrix(model);
    for (gX_I32 i = 0; i < glb->lightCount; i++) {
        gX_I32 Index = glb->lightIndices[i];
        if (Index < 0 || (gX_U32)Index >= gfx->lights.amount
            || !gfx->lights.meta[Index].USED) continue;
        gX_RendererGFX_Light *Light = gX_Heap_SeekPtr_Index(&gfx->lights,
            (gX_U32)Index);
        if (!Light || Light->ownerUid != model->uid) continue;
        Light->pos = gX_F32v3_Transform(glb->lightBasePos[i], Trs);
        Light->dir = glb_rotate_model_direction(glb->lightBaseDir[i],
            model->params.rotation);
    }
    if (glb->sunApplied && gfx->sun.ownerUid == model->uid)
        gfx->sun.dir = glb_rotate_model_direction(glb->sunBaseDir,
            model->params.rotation);
    const gX_I8 *Trace = getenv("GX_GLB_TRS_TRACE");
    if (Trace && Trace[0] && Trace[0] != '0') {
        gX_RendererGFX_Light *First = NULL;
        if (glb->lightCount > 0 && glb->lightIndices[0] >= 0
            && (gX_U32)glb->lightIndices[0] < gfx->lights.amount)
            First = gX_Heap_SeekPtr_Index(&gfx->lights,
                (gX_U32)glb->lightIndices[0]);
        gX_TraceLog(gX_LOG_INFO,
            "GLB_TRS: model=%s lights=%d pos=(%.1f,%.1f,%.1f) sun=(%.3f,%.3f,%.3f) sunApplied=%d",
            model->path, glb->lightCount,
            First ? First->pos.x : 0.0f, First ? First->pos.y : 0.0f,
            First ? First->pos.z : 0.0f,
            gfx->sun.dir.x, gfx->sun.dir.y, gfx->sun.dir.z,
            glb->sunApplied);
    }
}
#endif

//[ai: reason="map-scale GLB metadata uses full-source tables and bounded light tracking"]
#ifndef GX_LEAN_RELEASE
static gX_I1 glb_light_suppressed(const gX_RendererGFX_Model *model,
    gX_I32 index)
{
    if (!model || index < 0) return 0;
    for (gX_U32 i = 0; i < gX_GFX_MODEL_SUPPRESSED_LIGHTS; i++) {
        gX_I32 value = model->glbSuppressedLights[i];
        if (value == index) return 1;
    }
    return 0;
}
#endif

//ai: GX-I240 — accessor-aware GLB animation channel decoding.
static gX_I1 glb_anim_output_ok(const cgltf_accessor *Output)
{
    if (Output->component_type == cgltf_component_type_r_32f) return 1;
    if (!Output->normalized) return 0;
    return Output->component_type == cgltf_component_type_r_8
        || Output->component_type == cgltf_component_type_r_8u
        || Output->component_type == cgltf_component_type_r_16
        || Output->component_type == cgltf_component_type_r_16u;
}

static gX_I1 glb_anim_decode_channel(const cgltf_animation_channel *Channel,
    gX_RendererGFX_GLB_AnimChannel *Dst)
{
    if (!Channel || !Channel->sampler || !Dst) return 0;
    const cgltf_animation_sampler *Sampler = Channel->sampler;
    const cgltf_accessor *Input = Sampler->input;
    const cgltf_accessor *Output = Sampler->output;
    if (!Input || !Output || Dst->targetNode < 0 || Dst->targetPath < 0
        || !glb_anim_output_ok(Output))
        return 0;
    if (Input->type != cgltf_type_scalar || Input->count == 0
        || Input->count > (cgltf_size)INT32_MAX)
        return 0;
    if (Input->component_type != cgltf_component_type_r_32f
        && (Input->component_type != cgltf_component_type_r_32u
            || Input->normalized))
        return 0;
    gX_I32 Interp = Sampler->interpolation == cgltf_interpolation_type_linear ? 0
        : Sampler->interpolation == cgltf_interpolation_type_step ? 1
        : Sampler->interpolation == cgltf_interpolation_type_cubic_spline ? 2
        : -1;
    if (Interp < 0) return 0;
    gX_I32 Factor = Interp == 2 ? 3 : 1;
    gX_I32 Stride = 0;
    if (Dst->targetPath == 0 || Dst->targetPath == 2)
    {
        if (Output->type != cgltf_type_vec3) return 0;
        Stride = 3;
    }
    else if (Dst->targetPath == 1)
    {
        if (Output->type != cgltf_type_vec4) return 0;
        Stride = 4;
    }
    else if (Dst->targetPath == 3)
    {
        if (Output->type != cgltf_type_scalar || !Channel->target_node
            || !Channel->target_node->mesh
            || !Channel->target_node->mesh->primitives_count)
            return 0;
        cgltf_size Targets = Channel->target_node->mesh
            ->primitives[0].targets_count;
        if (Targets == 0 || Targets > (cgltf_size)INT32_MAX) return 0;
        Stride = (gX_I32)Targets;
    }
    else return 0;
    cgltf_size Keys = Input->count;
    if (Keys > (cgltf_size)INT32_MAX / (cgltf_size)Factor / (cgltf_size)Stride)
        return 0;
    cgltf_size Expected = Keys * (cgltf_size)Factor
        * (Dst->targetPath == 3 ? (cgltf_size)Stride : 1);
    if (Output->count != Expected) return 0;
    size_t ValueCount = (size_t)Keys * (size_t)Factor * (size_t)Stride;
    Dst->times = (gX_F32 *)malloc((size_t)Keys * sizeof(gX_F32));
    Dst->values = (gX_F32 *)malloc(ValueCount * sizeof(gX_F32));
    if (!Dst->times || !Dst->values)
    {
        free(Dst->times);
        free(Dst->values);
        Dst->times = NULL;
        Dst->values = NULL;
        return 0;
    }
    gX_I1 Ok = 1;
    gX_F32 TimeScale = Input->component_type == cgltf_component_type_r_32u
        ? 0.001f : 1.0f;
    for (cgltf_size Key = 0; Key < Keys && Ok; Key++)
    {
        cgltf_float Time = 0.0f;
        Ok = cgltf_accessor_read_float(Input, Key, &Time, 1);
        Dst->times[Key] = (gX_F32)Time * TimeScale;
    }
    gX_I32 SlotWidth = Dst->targetPath == 3 ? 1 : Stride;
    cgltf_size ElementsPerSlot = Dst->targetPath == 3 ? (cgltf_size)Stride : 1;
    for (cgltf_size Key = 0; Key < Keys && Ok; Key++)
    {
        for (gX_I32 Slot = 0; Slot < Factor && Ok; Slot++)
        {
            for (cgltf_size Element = 0; Element < ElementsPerSlot && Ok; Element++)
            {
                cgltf_float Values[4] = {0};
                cgltf_size Index = ((Key * (cgltf_size)Factor
                    + (cgltf_size)Slot) * ElementsPerSlot) + Element;
                Ok = cgltf_accessor_read_float(Output, Index, Values,
                    (cgltf_size)SlotWidth);
                for (gX_I32 Component = 0; Component < SlotWidth && Ok; Component++)
                    Dst->values[((Key * (cgltf_size)Factor
                        + (cgltf_size)Slot) * (cgltf_size)Stride)
                        + Element * (cgltf_size)SlotWidth
                        + (cgltf_size)Component] = (gX_F32)Values[Component];
            }
        }
    }
    if (!Ok)
    {
        free(Dst->times);
        free(Dst->values);
        Dst->times = NULL;
        Dst->values = NULL;
        return 0;
    }
    Dst->keyframeCount = (gX_I32)Keys;
    Dst->valueStride = Stride;
    Dst->interpolation = Interp;
    return 1;
}
//ai: GX-I240 end

//ai: GX-I250 — bounded clip and channel extraction reports truncation counts.
static gX_I0 glb_extract_animations(const cgltf_data *data,
    gX_RendererGFX_GLB_Data *glb)
{
    cgltf_size sourceClips = data->animations_count;
    glb->animCount = (gX_I32)(sourceClips < GX_GLB_MAX_ANIMS
        ? sourceClips : GX_GLB_MAX_ANIMS);
    if (sourceClips > GX_GLB_MAX_ANIMS) {
        gX_TraceLog(gX_LOG_WARNING,
            "GLB: animations truncated: imported=%d source=%zu limit=%d",
            glb->animCount, (size_t)sourceClips, GX_GLB_MAX_ANIMS);
    }
    for (gX_I32 ai = 0; ai < glb->animCount; ai++) {
        cgltf_animation *ca = &data->animations[ai];
        gX_RendererGFX_GLB_Animation *ga = &glb->animations[ai];

        if (ca->name) {
            strncpy(ga->name, ca->name, sizeof(ga->name) - 1);
            ga->name[sizeof(ga->name) - 1] = '\0';
        }

        cgltf_size sourceChannels = ca->channels_count;
        ga->channelCount = (gX_I32)(sourceChannels < GX_GLB_MAX_ANIM_CHANNELS
            ? sourceChannels : GX_GLB_MAX_ANIM_CHANNELS);
        if (sourceChannels > GX_GLB_MAX_ANIM_CHANNELS) {
            gX_TraceLog(gX_LOG_WARNING,
                "GLB: anim '%s' channels truncated: imported=%d source=%zu limit=%d",
                ga->name, ga->channelCount, (size_t)sourceChannels,
                GX_GLB_MAX_ANIM_CHANNELS);
        }
        for (gX_I32 ci = 0; ci < ga->channelCount; ci++) {
            cgltf_animation_channel *cc = &ca->channels[ci];
            gX_RendererGFX_GLB_AnimChannel *gc = &ga->channels[ci];

            // Target node
            gc->targetNode = -1;
            if (cc->target_node) {
                for (gX_I32 ni = 0; ni < glb->nodeCount; ni++) {
                    if (&data->nodes[ni] == cc->target_node) {
                        gc->targetNode = ni;
                        break;
                    }
                }
            }

            // Target path
            if (cc->target_path == cgltf_animation_path_type_translation) gc->targetPath = 0;
            else if (cc->target_path == cgltf_animation_path_type_rotation) gc->targetPath = 1;
            else if (cc->target_path == cgltf_animation_path_type_scale) gc->targetPath = 2;
            else if (cc->target_path == cgltf_animation_path_type_weights) gc->targetPath = 3;
            else gc->targetPath = -1;

            // Keyframe data
            if (!glb_anim_decode_channel(cc, gc)) {
                gX_TraceLog(gX_LOG_WARNING,
                    "GLB: anim '%s' channel %d skipped (invalid accessor or interpolation)",
                    ga->name, ci);
            } else {
                gX_TraceLog(gX_LOG_TRACE,
                    "GLB: anim '%s' channel %d node=%d path=%d keys=%d stride=%d interp=%d",
                    ga->name, ci, gc->targetNode, gc->targetPath,
                    gc->keyframeCount, gc->valueStride, gc->interpolation);
            }
        }
    }
}
//ai: GX-I250 end

gX_I0 gX_RendererGFX_GLB_Extract(const gX_I8 *path, gX_RendererGFX *gfx, gX_RendererGFX_Model *model) {
    if (!path || !gfx || !model) return;
    if (model->glbData) return; // already extracted

    cgltf_options options = {0};
    cgltf_data *data = NULL;
    cgltf_result result = cgltf_parse_file(&options, path, &data);
    if (result != cgltf_result_success) {
        gX_TraceLog(gX_LOG_TRACE, "GLB: cgltf_parse_file failed for %s (result=%d)", path, (gX_I32)result);
        return;
    }
    result = cgltf_load_buffers(&options, data, path);
    if (result != cgltf_result_success) {
        gX_TraceLog(gX_LOG_WARNING, "GLB: cgltf_load_buffers failed for %s (result=%d)", path, (gX_I32)result);
        cgltf_free(data);
        return;
    }
    result = cgltf_validate(data);
    if (result != cgltf_result_success) {
        gX_TraceLog(gX_LOG_WARNING,
            "GLB: validate failed for %s (result=%d); metadata skipped",
            path, (gX_I32)result);
        cgltf_free(data);
        return;
    }

    if (data->materials_count > (cgltf_size)INT32_MAX
        || data->nodes_count > (cgltf_size)INT32_MAX
        || data->lights_count > (cgltf_size)INT32_MAX) {
        gX_TraceLog(gX_LOG_WARNING, "GLB: metadata table too large: %s", path);
        cgltf_free(data);
        return;
    }

//[ai: reason="JSON diagnostics distinguish source UV2 coverage from configured lightmap binding"]
#ifndef GX_LEAN_RELEASE
    gX_I1 HasLightmapUV2 = data->meshes_count > 0;
    for (cgltf_size mi = 0; mi < data->meshes_count && HasLightmapUV2; mi++) {
        cgltf_mesh *mesh = &data->meshes[mi];
        if (mesh->primitives_count == 0) {
            HasLightmapUV2 = 0;
            break;
        }
        for (cgltf_size pi = 0; pi < mesh->primitives_count && HasLightmapUV2; pi++) {
            cgltf_primitive *prim = &mesh->primitives[pi];
            cgltf_bool HasAttr = 0;
            for (cgltf_size ai = 0; ai < prim->attributes_count; ai++) {
                cgltf_attribute *attr = &prim->attributes[ai];
                if (attr->type == cgltf_attribute_type_texcoord
                    && attr->index == 1) {
                    HasAttr = 1;
                    break;
                }
            }
            if (!HasAttr) HasLightmapUV2 = 0;
        }
    }
#endif

    // Allocate GLB data struct
    gX_RendererGFX_GLB_Data *glb = (gX_RendererGFX_GLB_Data*)calloc(1, sizeof(gX_RendererGFX_GLB_Data));
    if (!glb) { cgltf_free(data); return; }

    gX_TraceLog(gX_LOG_INFO, "GLB: %s — %zu meshes, %zu materials, %zu nodes, %zu lights, %zu animations",
        path, data->meshes_count, data->materials_count, data->nodes_count,
        data->lights_count, data->animations_count);
#ifndef GX_LEAN_RELEASE
    glb->hasLightmapUV2 = HasLightmapUV2;
    gX_TraceLog(gX_LOG_INFO,
        "GLB: lighting=dynamic-preview lightmapUV2=%s staticLightmap=%s",
        HasLightmapUV2 ? "yes" : "no",
        (model->params.hasLightmap && model->params.lightmapID >= 0)
            ? "yes" : "no");
#endif

    glb->sourceMaterialCount = (gX_I32)data->materials_count;
    glb->materialCount = glb->sourceMaterialCount;
    if (glb->materialCount > 0)
        glb->materials = calloc((size_t)glb->materialCount, sizeof(*glb->materials));
    glb->nodeCount = (gX_I32)data->nodes_count;
    if (glb->nodeCount > 0)
        glb->nodes = calloc((size_t)glb->nodeCount, sizeof(*glb->nodes));
#ifdef GX_COMPUTE
    const gX_I32 ShaderLightLimit = gX_GFX_MAX_LIGHTS_SSBO;
#else
    const gX_I32 ShaderLightLimit = gX_GFX_MAX_LIGHTS;
#endif
    gX_I32 EligibleLights = 0;
    for (cgltf_size li = 0; li < data->lights_count; li++) {
        if (data->lights[li].type == cgltf_light_type_directional)
            continue;
#ifndef GX_LEAN_RELEASE
        if (glb_light_suppressed(model, (gX_I32)li)) continue;
#endif
        EligibleLights++;
    }
    gX_I32 FreeSlots = 0;
    for (gX_I32 slot = 0; slot < ShaderLightLimit; slot++) {
        if ((gX_U32)slot >= gfx->lights.amount) {
            FreeSlots += ShaderLightLimit - slot;
            break;
        }
        if (!gfx->lights.meta[slot].USED) FreeSlots++;
    }
    gX_I32 LightCap = EligibleLights;
    if (LightCap > GX_GFX_MAX_SHADE_LIGHTS)
        LightCap = GX_GFX_MAX_SHADE_LIGHTS;
    if (LightCap > FreeSlots) LightCap = FreeSlots;
    if (LightCap > 0)
        glb->lightIndices = calloc((size_t)LightCap, sizeof(*glb->lightIndices));
#ifndef GX_LEAN_RELEASE
    if (LightCap > 0) {
        glb->lightBasePos = calloc((size_t)LightCap,
            sizeof(*glb->lightBasePos));
        glb->lightBaseDir = calloc((size_t)LightCap,
            sizeof(*glb->lightBaseDir));
    }
#endif
    gX_I1 MetadataFailed = (glb->materialCount > 0 && !glb->materials)
        || (glb->nodeCount > 0 && !glb->nodes)
        || (LightCap > 0 && !glb->lightIndices);
#ifndef GX_LEAN_RELEASE
    MetadataFailed = MetadataFailed || (LightCap > 0
        && (!glb->lightBasePos || !glb->lightBaseDir));
#endif
    if (MetadataFailed) {
        gX_TraceLog(gX_LOG_WARNING, "GLB: metadata allocation failed: %s", path);
        gX_RendererGFX_GLB_Free(glb);
        cgltf_free(data);
        return;
    }

    // ==================================================================
    // Extract materials (with all KHR extensions)
    // ==================================================================
    for (gX_I32 mi = 0; mi < glb->materialCount; mi++) {
        cgltf_material *cm = &data->materials[mi];
        gX_RendererGFX_GLB_Material *gm = &glb->materials[mi];

        if (cm->name) {
            strncpy(gm->name, cm->name, sizeof(gm->name) - 1);
            gm->name[sizeof(gm->name) - 1] = '\0';
        }

        // Alpha mode
        gm->alphaMode = (gX_I32)cm->alpha_mode;
        gm->alphaCutoff = cm->alpha_cutoff;

        // KHR_materials_transmission
        gm->hasTransmission = cm->has_transmission ? 1 : 0;
        if (gm->hasTransmission) {
            gm->transmissionFactor = cm->transmission.transmission_factor;
        }

        // KHR_materials_volume
        gm->hasVolume = cm->has_volume ? 1 : 0;
        if (gm->hasVolume) {
            gm->volumeThicknessFactor = cm->volume.thickness_factor;
            gm->volumeAttenDist = cm->volume.attenuation_distance;
            gm->volumeAttenColor = cgltf_float3_to_gX(cm->volume.attenuation_color);
        }

        // KHR_materials_specular
        gm->hasSpecular = cm->has_specular ? 1 : 0;
        if (gm->hasSpecular) {
            gm->specularFactor = cm->specular.specular_factor;
            gm->specularColorFactor = cgltf_float3_to_gX(cm->specular.specular_color_factor);
        }

        // KHR_materials_ior
        gm->hasIor = cm->has_ior ? 1 : 0;
        if (gm->hasIor) gm->ior = cm->ior.ior;

        // KHR_materials_emissive_strength
        gm->hasEmissiveStrength = cm->has_emissive_strength ? 1 : 0;
        if (gm->hasEmissiveStrength) gm->emissiveStrength = cm->emissive_strength.emissive_strength;

        // KHR_materials_clearcoat
        gm->hasClearcoat = cm->has_clearcoat ? 1 : 0;
        if (gm->hasClearcoat) {
            gm->clearcoatFactor = cm->clearcoat.clearcoat_factor;
            gm->clearcoatRoughness = cm->clearcoat.clearcoat_roughness_factor;
        }

        // KHR_materials_sheen
        gm->hasSheen = cm->has_sheen ? 1 : 0;
        if (gm->hasSheen) {
            gm->sheenColorFactor = cgltf_float3_to_gX(cm->sheen.sheen_color_factor);
            gm->sheenRoughnessFactor = cm->sheen.sheen_roughness_factor;
        }

        // PBR metallic-roughness (core glTF material)
        gm->usePBR = cm->has_pbr_metallic_roughness ? 1 : 0;
        if (cm->has_pbr_metallic_roughness) {
            gm->albedo = cm->pbr_metallic_roughness.base_color_factor[0]; // base R as approximating brightness
            gm->metalness = cm->pbr_metallic_roughness.metallic_factor;
            gm->roughness = cm->pbr_metallic_roughness.roughness_factor;
            gm->hasAlbedoMap = (cm->pbr_metallic_roughness.base_color_texture.texture != NULL) ? 1 : 0;
            gm->hasMetalnessMap = (cm->pbr_metallic_roughness.metallic_roughness_texture.texture != NULL) ? 1 : 0;
        } else {
            gm->albedo = 0.9f;
            gm->metalness = 0.5f;
            gm->roughness = 0.5f;
        }
        gm->hasNormalMap = (cm->normal_texture.texture != NULL) ? 1 : 0;
        //opencode: no height texture exists in glTF (views[6] is hardcoded
        //   0 below) — the old has_volume approximation enabled parallax
        //   sampling with no heightmap bound.
        gm->hasHeightMap = 0;
        gm->hasEmissiveMap = (cm->emissive_texture.texture != NULL) ? 1 : 0;
        gm->hasRoughnessMap = gm->hasMetalnessMap; // shared with metallic_roughness texture
        gm->hasAoMap = (cm->occlusion_texture.texture != NULL) ? 1 : 0;
        //opencode: full emissive RGB + luminance (was R channel only: a
        //   green/blue emissive read as black).
        gm->emissiveColorFactor = cgltf_float3_to_gX(cm->emissive_factor);
        gm->emissiveFactor = 0.2126f * cm->emissive_factor[0]
                           + 0.7152f * cm->emissive_factor[1]
                           + 0.0722f * cm->emissive_factor[2];
        gm->specularColor = gm->hasSpecular ? gm->specularColorFactor : (gX_F32v3){1.0f, 1.0f, 1.0f};

        // texture_transform from each map slot
        // map index order: 0=albedo, 1=metalness, 2=normal, 3=roughness, 4=occlusion, 5=emission, 6=height
        const cgltf_texture_view *views[7] = {
            &cm->pbr_metallic_roughness.base_color_texture,
            &cm->pbr_metallic_roughness.metallic_roughness_texture,
            &cm->normal_texture,
            0, // roughness — same as metallic_roughness_texture
            &cm->occlusion_texture,
            &cm->emissive_texture,
            0  // height — typically not in glTF
        };
        for (gX_I32 ti = 0; ti < 7; ti++) {
            if (!views[ti]) continue;
            fill_tex_transform(&gm->texTransform[ti], views[ti]);
            if (views[ti]->has_transform) {
                gm->hasTexCoordOverride[ti] = 1;
                gm->texCoord[ti] = views[ti]->texcoord;
            }
        }
        // For roughness slot (3), reuse metallic_roughness texture transform
        fill_tex_transform(&gm->texTransform[3], &cm->pbr_metallic_roughness.metallic_roughness_texture);

        // extras
        copy_extras(gm->extras, sizeof(gm->extras), &cm->extras);
    }

    // ==================================================================
    // Extract nodes (hierarchy + transforms)
    // ==================================================================
    for (gX_I32 ni = 0; ni < glb->nodeCount; ni++) {
        cgltf_node *cn = &data->nodes[ni];
        gX_RendererGFX_GLB_Node *gn = &glb->nodes[ni];

        if (cn->name) {
            strncpy(gn->name, cn->name, sizeof(gn->name) - 1);
            gn->name[sizeof(gn->name) - 1] = '\0';
        }

        // Find parent
        gn->parentIdx = -1;
        if (cn->parent) {
            for (gX_I32 pni = 0; pni < glb->nodeCount; pni++) {
                if (&data->nodes[pni] == cn->parent) {
                    gn->parentIdx = pni;
                    break;
                }
            }
        }

        // World transform
        cgltf_float world[16];
        cgltf_node_transform_world(cn, world);
        gn->pos.x = world[12];
        gn->pos.y = world[13];
        gn->pos.z = world[14];

        // Local rotation (euler) from quaternion
        if (cn->has_rotation) {
            quat_to_euler(cn->rotation, &gn->rot.x, &gn->rot.y, &gn->rot.z);
        }
        if (cn->has_scale) {
            gn->scale.x = cn->scale[0];
            gn->scale.y = cn->scale[1];
            gn->scale.z = cn->scale[2];
        } else {
            gn->scale = (gX_F32v3){1.0f, 1.0f, 1.0f};
        }

        // Mesh reference
        gn->meshIdx = -1;
        if (cn->mesh) {
            for (gX_I32 mi = 0; mi < (gX_I32)data->meshes_count; mi++) {
                if (&data->meshes[mi] == cn->mesh) {
                    gn->meshIdx = mi;
                    break;
                }
            }
        }

        // Camera
        gn->cameraType = -1;
        if (cn->camera) {
            if (cn->camera->type == cgltf_camera_type_perspective) {
                gn->cameraType = 0;
                gn->cameraFov = cn->camera->data.perspective.yfov * 180.0f / 3.14159265f;
                gn->cameraNear = cn->camera->data.perspective.znear;
                gn->cameraFar = cn->camera->data.perspective.has_zfar ? cn->camera->data.perspective.zfar : 1000.0f;
            } else {
                gn->cameraType = 1; // orthographic
            }
        }

        // Light reference (will be linked after lights are created)
        gn->lightIdx = -1;
        if (cn->light) {
            for (gX_I32 li = 0; li < (gX_I32)data->lights_count; li++) {
                if (&data->lights[li] == cn->light) {
                    gn->lightIdx = (gX_I32)li;
                    break;
                }
            }
        }

        copy_extras(gn->extras, sizeof(gn->extras), &cn->extras);
    }

#ifndef GX_LEAN_RELEASE
    if (model->params.glbEnvironmentSun)
        glb_apply_environment_sun(data, gfx, model, glb);
#endif

    // ==================================================================
    // Extract lights (KHR_lights_punctual)
    // ==================================================================
    gX_I32 CreatedLights = 0;
    gX_I32 SkippedDirectionals = 0;
    gX_I32 SkippedCapacity = 0;
    for (cgltf_size li = 0; li < data->lights_count; li++)
        if (data->lights[li].type == cgltf_light_type_directional)
            SkippedDirectionals++;
    gX_I1 *Picked = NULL;
    if (LightCap > 0) {
        Picked = calloc((size_t)data->lights_count, sizeof(*Picked));
        if (!Picked) {
            gX_TraceLog(gX_LOG_WARNING,
                "GLB: light selection allocation failed for %s", path);
            free(glb->lightIndices);
            glb->lightIndices = NULL;
            SkippedCapacity = LightCap;
            LightCap = 0;
        }
    }
    for (gX_I32 Pick = 0; Pick < LightCap; Pick++) {
        gX_I32 Best = -1;
        gX_F32 BestIntensity = -1.0f;
        for (gX_I32 li = 0; li < (gX_I32)data->lights_count; li++) {
            cgltf_light *Candidate = &data->lights[li];
            if (Candidate->type == cgltf_light_type_directional
                || Picked[li]) continue;
#ifndef GX_LEAN_RELEASE
            if (glb_light_suppressed(model, li)) continue;
#endif
            gX_F32 Score = Candidate->intensity > 0.0f
                ? Candidate->intensity : 0.0f;
            if (Best < 0 || Score > BestIntensity) {
                Best = li;
                BestIntensity = Score;
            }
        }
        if (Best < 0) break;
        Picked[Best] = 1;
        cgltf_light *cl = &data->lights[Best];
        gX_I32 lightIdx = gX_RendererGFX_Light_Add(gfx);
        if (lightIdx < 0) {
            gX_TraceLog(gX_LOG_WARNING,
                "GLB: light heap full at light %d; remaining selected lights skipped",
                Best);
            SkippedCapacity += LightCap - CreatedLights;
            break;
        }
        gX_RendererGFX_Light *l = gX_Heap_SeekPtr_Index(&gfx->lights, (gX_U32)lightIdx);
        if (!l) {
            gX_RendererGFX_Light_Remove(gfx, (gX_U32)lightIdx);
            SkippedCapacity++;
            continue;
        }

        glb->lightIndices[CreatedLights++] = lightIdx;
        l->ownerUid = model->uid;
#ifndef GX_LEAN_RELEASE
        l->sourceLightIndex = Best;
        l->sourceOwnerUid = model->uid;
#endif

        // Type mapping
        if (cl->type == cgltf_light_type_point) l->type = 1;
        else if (cl->type == cgltf_light_type_spot) l->type = 2;
        else l->type = 1;

        l->color.r = (gX_U8)(cl->color[0] * 255.0f);
        l->color.g = (gX_U8)(cl->color[1] * 255.0f);
        l->color.b = (gX_U8)(cl->color[2] * 255.0f);
        //opencode: glTF intensity is candela (often 1-1000+); the engine's sun
        //   uses brightness ~3. Normalize with /100 so GLB lights sit in the
        //   same range as hand-placed lights (1.5-8.0).
        l->brightness = cl->intensity / 100.0f;

        if (cl->type == cgltf_light_type_spot) {
            l->fov = cl->spot_outer_cone_angle * 2.0f * 180.0f / 3.14159265f;
        }

        // Find parent node for world transform
        gX_I1 FoundNode = 0;
        for (gX_I32 ni = 0; ni < glb->nodeCount; ni++) {
            if (glb->nodes[ni].lightIdx == Best) {
                l->pos = glb->nodes[ni].pos;
                l->dir.x = -glb->nodes[ni].pos.x; // approximate: direction from origin toward node
                // Better: extract direction from world matrix column 2
                cgltf_node *cn = &data->nodes[ni];
                cgltf_float world[16];
                cgltf_node_transform_world(cn, world);
                l->dir.x = -world[8];
                l->dir.y = -world[9];
                l->dir.z = -world[10];
                FoundNode = 1;
                break;
            }
        }
        if (!FoundNode)
            gX_TraceLog(gX_LOG_WARNING,
                "GLB: light %d '%s' has no node transform; keeping defaults",
                Best, cl->name ? cl->name : "");
#ifndef GX_LEAN_RELEASE
        gX_I32 BaseSlot = CreatedLights - 1;
        glb->lightBasePos[BaseSlot] = l->pos;
        gX_F32v3 BaseDir = l->dir;
        gX_F32 BaseLen = sqrtf(BaseDir.x * BaseDir.x
            + BaseDir.y * BaseDir.y + BaseDir.z * BaseDir.z);
        if (isfinite(BaseLen) && BaseLen > 1e-6f) {
            BaseDir.x /= BaseLen;
            BaseDir.y /= BaseLen;
            BaseDir.z /= BaseLen;
        }
        glb->lightBaseDir[BaseSlot] = BaseDir;
#endif

        gX_TraceLog(gX_LOG_INFO, "GLB: light %d '%s' type=%d pos=(%.1f,%.1f,%.1f) color=(%u,%u,%u) intensity=%.1f",
            Best, cl->name ? cl->name : "", l->type, l->pos.x, l->pos.y, l->pos.z,
            l->color.r, l->color.g, l->color.b, l->brightness);
    }
    free(Picked);
    glb->lightCount = CreatedLights;
    gX_I32 SkippedBudget = EligibleLights - CreatedLights - SkippedCapacity;
    if (SkippedBudget < 0) SkippedBudget = 0;
    if (data->lights_count > 0) {
        gX_TraceLog(gX_LOG_INFO,
            "GLB: light budget eligible=%d vacancies=%d shaderLimit=%d created=%d source=%zu",
            EligibleLights, FreeSlots, ShaderLightLimit, CreatedLights,
            data->lights_count);
        if (SkippedDirectionals > 0)
            gX_TraceLog(gX_LOG_WARNING,
                model->params.glbEnvironmentSun
                    ? "GLB: skipped %d directional lights from local light slots"
                    : "GLB: skipped %d directional lights; scene sun owns directional shading",
                SkippedDirectionals);
        if (SkippedBudget > 0)
            gX_TraceLog(gX_LOG_WARNING,
                "GLB: skipped %d point/spot lights over the %d-slot upload budget",
                SkippedBudget, ShaderLightLimit);
        if (SkippedCapacity > 0)
            gX_TraceLog(gX_LOG_WARNING,
                "GLB: skipped %d lights over the %d-light creation cap",
                SkippedCapacity, GX_GFX_MAX_SHADE_LIGHTS);
    }

    model->lightStartIdx = glb->lightCount > 0 ? glb->lightIndices[0] : -1;
    model->lightCount = glb->lightCount;

    // ==================================================================
    // Extract animations
    // ==================================================================
    glb_extract_animations(data, glb);

    // ==================================================================
    // Apply material params (per-material flags, no model-level blending)
    // ==================================================================
    for (gX_I32 mi = 0; mi < glb->materialCount; mi++) {
        gX_RendererGFX_GLB_Material *gm = &glb->materials[mi];
        gX_I1 Used = glb_material_referenced(data, mi);

        // Alpha mode: blend or has transmission
        gX_I1 needsBlend = (gm->alphaMode == 2);
        if (gm->hasTransmission && gm->transmissionFactor > 0.01f) needsBlend = 1;
        if (needsBlend) {
            gm->blendOpacity = gm->hasTransmission ?
                (1.0f - gm->transmissionFactor) : 0.65f;
            if (gm->hasIor && gm->ior > 0.1f) {
                gm->enableRefraction = 1;
            }
            if (Used) glb->hasBlendedMaterials = 1;
        } else {
            gm->blendOpacity = 1.0f;
            gm->enableRefraction = 0;
        }

        // Alpha mode: mask
        //ai: MASK is resolved per primitive below the rich-material cache, not forwarded model-wide.

        //opencode: KHR_materials_emissive_strength is folded into the
        //   emissive forward below (factor = strength when color forwards).
        //   An early unconditional write here made the forward guard see a
        //   non-default factor and skip the color, leaving strength-bearing
        //   materials with a bright factor over a black color = dead
        //   emission (and no emissiveFromFile flag for per-mesh resolve).

        // Specular
        if (Used && gm->hasSpecular && gm->specularFactor > 0.0f) {
            model->params.specularColor = gm->specularColorFactor;
        }

        //ai: keep metallic/roughness factors per material; the mesh draw
        //   resolves them against scene params so different primitives do not
        //   collapse to one model-wide value. Base color remains on raylib's
        //   material map color and is likewise resolved per primitive.
        //opencode: KHR_materials_ior value -> refractiveIndex (the boolean
        //   forward above only switches refraction on; without this every
        //   transmissive GLB refracted at the 1.0 default = air = no bend).
        //   Same defaults-fill precedence: a scene-set index survives.
        if (Used && gm->hasIor && gm->ior > 0.1f
            && model->params.refractiveIndex == gX_GFX_REFRACTIVE_INDEX_DEF)
            model->params.refractiveIndex = gm->ior;
        //opencode: load-time material audit (one line per material — makes
        //   the PBR forward observable; mirrors the GUEST: spawned line).
        gX_TraceLog(gX_LOG_INFO, "GLB: mat='%s' metal=%.2f rough=%.2f emis=(%.2f,%.2f,%.2f)%s ior=%.2f",
            gm->name, gm->metalness, gm->roughness,
            gm->emissiveColorFactor.x, gm->emissiveColorFactor.y, gm->emissiveColorFactor.z,
            gm->texTransform[0].hasTransform ? " +texTransform" : "",
            gm->hasIor ? gm->ior : 0.0f);

        //opencode: emissive color + factor (was an R-channel scalar into
        //   the default black emissiveColor = permanently dead emission).
        //   glTF default emissive_factor is [0,0,0] = no emission, so this
        //   only lights models that actually emit. Same defaults-fill
        //   precedence as metalness above: a scene-set emissive survives.
        //[ai: reason="derived file emission must not persist as authored model-wide emission"]
        if (Used && (gm->emissiveColorFactor.x > 0.0f || gm->emissiveColorFactor.y > 0.0f
            || gm->emissiveColorFactor.z > 0.0f)) {
            gX_F32 er = gm->emissiveColorFactor.x * 255.0f;
            gX_F32 eg = gm->emissiveColorFactor.y * 255.0f;
            gX_F32 eb = gm->emissiveColorFactor.z * 255.0f;
            gX_Color FileColor = {
                (gX_U8)(er > 255.0f ? 255.0f : er),
                (gX_U8)(eg > 255.0f ? 255.0f : eg),
                (gX_U8)(eb > 255.0f ? 255.0f : eb), 255};
            gX_F32 FileFactor = (gm->hasEmissiveStrength
                && gm->emissiveStrength > 0.0f) ? gm->emissiveStrength : 1.0f;
            if (model->params.emissiveFactor == gX_GFX_EMISSIVE_FACTOR_DEF
                && model->params.emissiveColor.r == 0
                && model->params.emissiveColor.g == 0
                && model->params.emissiveColor.b == 0) {
                model->params.emissiveColor = FileColor;
                model->params.emissiveFactor = FileFactor;
                //opencode: this model's emission came from file data, so the
                //   per-mesh scan resolves each material's own emissive (the
                //   model-level params remain the mesh-0 fallback).
                model->params.emissiveFromFile = 1;
            }
#ifndef GX_LEAN_RELEASE
            else if (!model->params.emissiveFromFile
                && model->params.emissiveFactor == FileFactor
                && model->params.emissiveColor.r == FileColor.r
                && model->params.emissiveColor.g == FileColor.g
                && model->params.emissiveColor.b == FileColor.b) {
                //ai: older presets serialized file-derived values; re-derive
                //    per material instead of treating them as authored glow.
                model->params.emissiveFromFile = 1;
            }
#endif
        }

        //opencode: KHR_texture_transform scale + offset into the matching
        //   map slots (0=albedo, 1=metalness, 2=normal, 3=roughness,
        //   4=occlusion, 5=emission). Rotation and UV-set overrides have
        //   no params counterpart and stay dropped. Parsed-but-unrendered
        //   by design (no shader terms, no params sink - would need new
        //   shading models, not plumbing): KHR_materials_volume
        //   (thickness/attenuation), KHR_materials_clearcoat (second lobe),
        //   KHR_materials_sheen (fabric BRDF). The specularFactor scalar is
        //   parse-only too (only gates the color forward). Untouched when the GLB
        //   carries no transform (calloc-zeroed hasTransform), and never
        //   over a scene-set scale/offset (same precedence as above).
        if (Used && gm->texTransform[0].hasTransform
            && model->params.albedoMapScale.x == 1.0f && model->params.albedoMapScale.y == 1.0f
            && model->params.albedoMapOffset.x == 0.0f && model->params.albedoMapOffset.y == 0.0f) {
            model->params.albedoMapScale = gm->texTransform[0].scale;
            model->params.albedoMapOffset = gm->texTransform[0].offset;
        }
        if (Used && gm->texTransform[1].hasTransform
            && model->params.metalnessMapScale.x == 1.0f && model->params.metalnessMapScale.y == 1.0f
            && model->params.metalnessMapOffset.x == 0.0f && model->params.metalnessMapOffset.y == 0.0f) {
            model->params.metalnessMapScale = gm->texTransform[1].scale;
            model->params.metalnessMapOffset = gm->texTransform[1].offset;
        }
        if (Used && gm->texTransform[2].hasTransform
            && model->params.normalMapScale.x == gX_GFX_MAP_SCALE_DEFAULT
            && model->params.normalMapScale.y == gX_GFX_MAP_SCALE_DEFAULT
            && model->params.normalMapOffset.x == 0.0f && model->params.normalMapOffset.y == 0.0f) {
            model->params.normalMapScale = gm->texTransform[2].scale;
            model->params.normalMapOffset = gm->texTransform[2].offset;
        }
        if (Used && gm->texTransform[3].hasTransform
            && model->params.roughnessMapScale.x == 1.0f && model->params.roughnessMapScale.y == 1.0f
            && model->params.roughnessMapOffset.x == 0.0f && model->params.roughnessMapOffset.y == 0.0f) {
            model->params.roughnessMapScale = gm->texTransform[3].scale;
            model->params.roughnessMapOffset = gm->texTransform[3].offset;
        }
        if (Used && gm->texTransform[4].hasTransform
            && model->params.aoMapScale.x == 1.0f && model->params.aoMapScale.y == 1.0f
            && model->params.aoMapOffset.x == 0.0f && model->params.aoMapOffset.y == 0.0f) {
            model->params.aoMapScale = gm->texTransform[4].scale;
            model->params.aoMapOffset = gm->texTransform[4].offset;
        }
        if (Used && gm->texTransform[5].hasTransform
            && model->params.emissiveMapScale.x == 1.0f && model->params.emissiveMapScale.y == 1.0f
            && model->params.emissiveMapOffset.x == 0.0f && model->params.emissiveMapOffset.y == 0.0f) {
            model->params.emissiveMapScale = gm->texTransform[5].scale;
            model->params.emissiveMapOffset = gm->texTransform[5].offset;
        }

        // Water detection by name (case-insensitive) — per-material flag only
        gX_I8 lower[128];
        strncpy(lower, gm->name, sizeof(lower) - 1);
        lower[sizeof(lower) - 1] = '\0';
        for (gX_I32 ci = 0; lower[ci]; ci++) {
            if (lower[ci] >= 'A' && lower[ci] <= 'Z') lower[ci] += 'a' - 'A';
        }
        if (strstr(lower, "water") || strstr(lower, "pool") || strstr(lower, "lake")) {
            gm->isWater = 1;
            gm->blendOpacity = gm->hasTransmission ?
                (1.0f - gm->transmissionFactor) : 0.65f;
            if (gm->hasIor && gm->ior > 0.1f) {
                gm->enableRefraction = 1;
            }
            if (Used) glb->hasBlendedMaterials = 1;
            gX_TraceLog(gX_LOG_INFO, "GLB: material '%s' detected as water — blend=%.2f",
                gm->name, gm->blendOpacity);
        }
    }

    // ==================================================================
    // Store GLB data pointer on model
    // ==================================================================
    //ai: preserve cached water/transmission decisions while retaining uncached glTF alpha modes.
    if (glb->sourceMaterialCount > 0)
    {
        glb->alphaModes = calloc((size_t)glb->sourceMaterialCount, sizeof(*glb->alphaModes));
        glb->alphaCutoffs = calloc((size_t)glb->sourceMaterialCount, sizeof(*glb->alphaCutoffs));
        glb->blendOpacities = calloc((size_t)glb->sourceMaterialCount, sizeof(*glb->blendOpacities));
        if (!glb->alphaModes || !glb->alphaCutoffs || !glb->blendOpacities)
        {
            free(glb->alphaModes);
            free(glb->alphaCutoffs);
            free(glb->blendOpacities);
            glb->alphaModes = NULL;
            glb->alphaCutoffs = NULL;
            glb->blendOpacities = NULL;
            gX_TraceLog(gX_LOG_WARNING, "GLB: full-source alpha routing allocation failed: %s", path);
        }
        else
        {
            for (gX_I32 Index = 0; Index < glb->sourceMaterialCount; Index++)
            {
                const cgltf_material *Material = &data->materials[Index];
                glb->alphaModes[Index] = (gX_I32)Material->alpha_mode;
                glb->alphaCutoffs[Index] = Material->alpha_cutoff;
                gX_I1 Transmission = Material->has_transmission
                    && Material->transmission.transmission_factor > 0.01f;
                gX_I1 Used = glb_material_referenced(data, Index);
                glb->blendOpacities[Index] = Index < glb->materialCount
                    ? glb->materials[Index].blendOpacity
                    : (Transmission ? 1.0f - Material->transmission.transmission_factor
                        : (Material->alpha_mode == cgltf_alpha_mode_blend ? 0.65f : 1.0f));
                if (Used && (Material->alpha_mode == cgltf_alpha_mode_blend
                    || Transmission))
                    glb->hasBlendedMaterials = 1;
            }
        }
    }
    model->glbData = glb;
#ifndef GX_LEAN_RELEASE
    gX_RendererGFX_GLB_UpdateModelLights(gfx, model);
#endif

    cgltf_free(data);
}
