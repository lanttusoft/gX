/**********************************************************************************************
*
*   [gX: src/renderer/gfx/model.c]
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


#include <string.h>
#include <strings.h>
#include <math.h>
#include <stdlib.h>
#include <sys/stat.h>

#include "../gfx.h"
#include "model.h"
#include "schema.h"
#include "../../common/error.h"
#include "animation.h"
#include "motion_path.h"
#include "reflection_plane.h"
#include "glass_contract.h"
#include "boilerplate.h"
#include "../renderer.h"
#include "glb_loader.h"
#include "material_contract.h"
#include "mesh_visibility.h"
#include "color_decode.h"

#include "../../wrappers/wrappers.h"
#include "../../wrappers/misc.h"
#include "../../resource/resource.h"

#include "../../main.h"
#include "../../camera.h"

#include "../../common/log.h"
#include "../../common/macros.h"
#include "../../common/utils.h"
#include "../../common/utils/shader.h"
#include "../../common/schema.h"
#include "../../common/path.h"
#include "../../common/marshal/schema_json.h"
#include "../../gxmath/matrix.h"
#include "../../common/utils/billboard.h" //opencode: 3D text billboard

#include "../../gxmath/matrix.h"
#include "../../gxmath/constants.h"
#include "../../camera.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_state.h"
//opencode: hunt - implicit-decl sweep
#include "gl_level.h"
#include "../../rhi/rhi_buf.h"
#include "../../rhi/gl_state.h"
//ai: terrain-owned external textures use the same mip/filter contract as native material maps.
#include "../../rhi/rhi_tex.h"

//opencode: per-material emissive glow strength for the scene-level params
//   filter (sidecar overrides carry their own `emissive` scalar).
#define GX_EMISSIVE_MATCH_GLOW 2.5f

//ai: load-only material scans avoid O3 loop unrolling so the Release payload stays inside the fixed cap.
#define GX_MODEL_SIZE_TIER GX_OPTIMIZE_OS

static gX_I32 gfx_model_bone_upload_cap(gX_I0);

//ai: GX-I349 — hot model draw paths cache launch-time diagnostic env hooks
//    once per process. These hooks are set before engine start (including gate
//    child processes), not mutated at runtime; parsing matches the old reads.
#ifndef GX_LEAN_RELEASE
typedef struct gfx_model_frame_hook
{
    gX_U64 start;
    gX_U64 end;
    gX_I1 active;
    gX_I1 range;
} gfx_model_frame_hook;

static gfx_model_frame_hook gfx_model_frame_parse(const gX_I8 *hook)
{
    gfx_model_frame_hook parsed = {0};
    if (!hook || !hook[0]) return parsed;
    parsed.active = 1;
    parsed.start = strtoull((const char *)hook, NULL, 10);
    const gX_I8 *sep = strchr((const char *)hook, ':');
    if (sep)
    {
        parsed.range = 1;
        parsed.end = strtoull((const char *)sep + 1, NULL, 10);
    }
    return parsed;
}
#endif

typedef struct gfx_model_env_cache
{
    gX_I1 ready;
    gX_I1 oracleMatteOn;
    gX_I1 planarAdmitTrace;
    gX_I1 oracleGgxOn;
    gX_I1 oracleBounceOn;
    gX_I1 oracleSeedOn;
    gX_I1 oraclePathOn;
    gX_I1 oracleEstOn;
    gX_I32 oracleRays;
    gX_I1 planarBounceLegacy;
    gX_I1 planarCaptureTrace;
    gX_I1 planarWeightDebug;
    gX_I1 curvedNormalWeight;
    gX_I1 curvedDirDebug;
    gX_I1 curvedLegacyBox;
    gX_I1 probeBlendOn;
    gX_I1 dynamicLegacyOrigin;
    gX_I1 dynamicOriginTrace;
    gX_I1 reflectionTraceActive;
    gX_U64 reflectionTraceFrame;
    gX_I1 planarBindTrace;
    gX_I1 skinTrace;
    gX_I1 materialDebugEnabled;
    gX_I32 probeTraceMode;
    gX_I1 probeTraceBoxCorrect;
    gX_I1 probeDebugActive;
    gX_U64 probeDebugStart;
#ifndef GX_LEAN_RELEASE
    gX_I1 dynamicBindTrace;
    gX_I1 ssrReceiverTrace;
    gX_I32 planarOwnerOffset;
    gX_I1 reflectionPrepassTrace;
    gX_I1 materialUniformTrace;
    gX_I1 transparentDepthTrace;
    gX_I1 instancedTrace;
    gfx_model_frame_hook zeroVaoMaterialFrame;
    gfx_model_frame_hook zeroVaoGlassFrame;
    gfx_model_frame_hook zeroVaoOwnerFrame;
    gfx_model_frame_hook zeroVaoCoverageFrame;
    gfx_model_frame_hook zeroVaoAnyFrame;
    gfx_model_frame_hook zeroVaoFrame;
#endif
} gfx_model_env_cache;

static gfx_model_env_cache gfx_model_env;

static gX_I0 gfx_model_env_init(void)
{
    gfx_model_env_cache *env = &gfx_model_env;
    const gX_I8 *hook = NULL;

    memset(env, 0, sizeof(*env));
    hook = getenv("GX_T_ORACLE_MATTE");
    env->oracleMatteOn = hook && hook[0] != '0';
    hook = getenv("GX_T_PLANAR_ADMIT_TRACE");
    env->planarAdmitTrace = hook != NULL;
    hook = getenv("GX_T_ORACLE_GGX");
    env->oracleGgxOn = hook && hook[0] != '0';
    hook = getenv("GX_T_ORACLE_BOUNCE");
    env->oracleBounceOn = hook && hook[0] != '0';
    hook = getenv("GX_T_ORACLESEED");
    env->oracleSeedOn = hook && hook[0] != '0';
    hook = getenv("GX_T_ORACLEPATH");
    env->oraclePathOn = hook && hook[0] != '0';
    hook = getenv("GX_T_ORACLEEST");
    env->oracleEstOn = hook && hook[0] != '0';
    hook = getenv("GX_T_ORACLERAYS");
    env->oracleRays = 1;
    if (hook)
    {
        gX_I64 rays = (gX_I64)strtol((const char *)hook, NULL, 10);
        if (rays < 1) rays = 1;
        if (rays > 4) rays = 4;
        env->oracleRays = (gX_I32)rays;
    }
    hook = getenv("GX_T_PLANAR_BOUNCE_LEGACY");
    env->planarBounceLegacy = hook && hook[0] == '1';
    hook = getenv("GX_T_PLANAR_CAPTURE_TRACE");
    env->planarCaptureTrace = hook != NULL;
    hook = getenv("GX_T_PLANAR_WEIGHT_DEBUG");
    env->planarWeightDebug = hook && hook[0]
        && strcmp((const char *)hook, "0") != 0;
    hook = getenv("GX_T_CURVED_NORMAL_WEIGHT");
    env->curvedNormalWeight = hook && hook[0]
        && strcmp((const char *)hook, "0") != 0;
    hook = getenv("GX_T_CURVED_DIR_DEBUG");
    env->curvedDirDebug = hook && hook[0]
        && strcmp((const char *)hook, "0") != 0;
    hook = getenv("GX_T_CURVED_LEGACY_BOX");
    env->curvedLegacyBox = hook && hook[0]
        && strcmp((const char *)hook, "0") != 0;
    hook = getenv("GX_PROBE_BLEND");
    env->probeBlendOn = !(hook && hook[0] == '0');
    hook = getenv("GX_PROBE_BOX_CORRECT");
    env->probeTraceBoxCorrect = hook && strcmp((const char *)hook, "1") == 0;
    hook = getenv("GX_T_DYNAMIC_LEGACY_ORIGIN");
    env->dynamicLegacyOrigin = hook && hook[0] == '1';
    hook = getenv("GX_DYNAMIC_ORIGIN_TRACE");
    env->dynamicOriginTrace = hook != NULL;
    hook = getenv("GX_T_REFLECTION_TRACE");
    env->reflectionTraceActive = hook && hook[0];
    if (env->reflectionTraceActive)
    {
        env->reflectionTraceFrame =
            (gX_U64)strtoull((const char *)hook, NULL, 10);
    }
    hook = getenv("GX_T_PLANAR_BIND_TRACE");
    env->planarBindTrace = hook != NULL;
    hook = getenv("GX_SKIN_TRACE");
    env->skinTrace = hook && hook[0] && hook[0] != '0';
    hook = getenv("GX_MATERIAL_DEBUG_MODE");
    if (hook && strcmp((const char *)hook, "baseColorMap") == 0)
        env->materialDebugEnabled = 1;
    hook = getenv("GX_PROBE_TRACE_MODE");
    if (hook && hook[0] >= '1' && hook[0] <= '9' && hook[1] == '\0')
        env->probeTraceMode = (gX_I32)(hook[0] - '0');
    else if (hook && hook[0] == '1' && hook[1] >= '0'
        && hook[1] <= '5' && hook[2] == '\0')
        env->probeTraceMode = 10 + (gX_I32)(hook[1] - '0');
    hook = getenv("GX_PROBE_DEBUG_INDEX");
    if (hook && hook[0] >= '0' && hook[0] <= '3' && hook[1] == '\0')
    {
        env->probeDebugActive = 1;
        env->probeDebugStart = (gX_U64)(hook[0] - '0');
    }
#ifndef GX_LEAN_RELEASE
    hook = getenv("GX_T_DYNAMIC_BIND_TRACE");
    env->dynamicBindTrace = hook != NULL;
    hook = getenv("GX_T_SSR_RECEIVER_TRACE");
    env->ssrReceiverTrace = hook != NULL;
    hook = getenv("GX_T_PLANAR_OWNER_ID_OFFSET");
    if (hook && hook[0])
    {
        gX_I64 offset = (gX_I64)strtol((const char *)hook, NULL, 10);
        if (offset < -16) offset = -16;
        if (offset > 16) offset = 16;
        env->planarOwnerOffset = (gX_I32)offset;
    }
    hook = getenv("GX_T_REFLECTION_PREPASS_TRACE");
    env->reflectionPrepassTrace = hook != NULL;
    hook = getenv("GX_MATERIAL_UNIFORM_TRACE");
    env->materialUniformTrace = hook != NULL;
    hook = getenv("GX_T_TRANSPARENT_DEPTH_TRACE");
    env->transparentDepthTrace = hook != NULL;
    hook = getenv("GX_T_INSTANCED_TRACE");
    env->instancedTrace = hook != NULL;
    env->zeroVaoMaterialFrame =
        gfx_model_frame_parse(getenv("GX_T_MODEL_ZERO_VAO_MATERIAL_FRAME"));
    env->zeroVaoGlassFrame =
        gfx_model_frame_parse(getenv("GX_T_MODEL_ZERO_VAO_GLASS_FRAME"));
    env->zeroVaoOwnerFrame =
        gfx_model_frame_parse(getenv("GX_T_MODEL_ZERO_VAO_OWNER_FRAME"));
    env->zeroVaoCoverageFrame =
        gfx_model_frame_parse(getenv("GX_T_MODEL_ZERO_VAO_COVERAGE_FRAME"));
    env->zeroVaoAnyFrame =
        gfx_model_frame_parse(getenv("GX_T_MODEL_ZERO_VAO_ANY_FRAME"));
    env->zeroVaoFrame =
        gfx_model_frame_parse(getenv("GX_T_MODEL_ZERO_VAO_FRAME"));
#endif
    env->ready = 1;
}

static const gfx_model_env_cache *gfx_model_env_get(void)
{
    if (!gfx_model_env.ready)
    {
        gfx_model_env_init();
    }
    return &gfx_model_env;
}

//opencode: material override sidecar loader. The sidecar sits next to the
//   model file, keyed by stem ("fixture.glb" -> "fixture.materials.json").
//   Format: { "materials": [ { material, emissiveColor, emissive,
//   albedo, roughness, metalness }, ... ] }.
//   GX_MATERIALS_OFF=1 skips loading entirely (A/B captures, debugging).
//ai: GX-I210 — the child field table is shared with the preset schema in
//    schema.c; both loaders keep their own parent policy.
static gX_SchemaField gX_materialSidecarFields[] = {
    GX_SCHEMA_ARRAY_OBJECT("materials", gX_RendererGFX_Model_Parameters, materialOverrides,
        gX_materialOverrideFields, GX_MATERIAL_OVERRIDE_FIELD_COUNT,
        gX_GFX_MATERIAL_OVERRIDES),
};

//opencode: matching sidecar override for a mesh's GLB material (substring
//   match, first entry wins). Shared by the material scan and the scene
//   export's MTL sidecar so both name the same material.
const gX_RendererGFX_MaterialOverride *gX_RendererGFX_Model_MeshOverride(
    const gX_RendererGFX_Model *model, gX_I32 meshIndex)
{
    if (!model || !model->glbData || !model->model.meshMaterial) return NULL;
    if (meshIndex < 0) return NULL;
    //ai: raylib's native prefix is derived from the full source table, not the metadata cache.
    gX_I32 glbIdx = gfx_glb_material_index(
        model->model.meshMaterial[meshIndex], model->model.materialCount,
        model->glbData->sourceMaterialCount);
    if (glbIdx < 0 || glbIdx >= model->glbData->materialCount) return NULL;
    const gX_I8 *matName = model->glbData->materials[glbIdx].name;
    for (gX_I32 oi = 0; oi < model->params.materialOverrideCount; oi++) {
        const gX_RendererGFX_MaterialOverride *cand =
            &model->params.materialOverrides[oi];
        if (cand->material[0] == '\0') continue;
        if (strstr((const char *)matName, (const char *)cand->material) != NULL)
            return cand;
    }
    return NULL;
}

//opencode: fill the exporter material values for one mesh (MTL/GLB writers).
gX_I0 gX_RendererGFX_Model_MeshMaterialValues(
    const gX_RendererGFX_Model *model, gX_I32 meshIndex,
    gX_RendererGFX_MeshMaterialValues *out)
{
    if (!out) return;
    memset(out, 0, sizeof(*out));
    gX_I32 mask = (meshIndex >= 0 && meshIndex < gX_GFX_MODEL_MESH_MASK)
        ? model->params.materialMeshMask[meshIndex] : 0;
    const gX_Model *md = &model->model;
    gX_Color base = {200, 200, 200, 255};
    if (meshIndex >= 0 && md->materialCount > 0 && md->meshMaterial
        && md->materials) {
        gX_U32 mi = (gX_U32)md->meshMaterial[meshIndex];
        if (mi < (gX_U32)md->materialCount && md->materials[mi].maps)
            base = md->materials[mi].maps[gX_MATERIAL_MAP_ALBEDO].color;
    }
    gX_I32 safeIndex = meshIndex >= 0 ? meshIndex : 0;
    gX_Color tint = (mask & gX_GFX_MMASK_ALBEDO)
        ? model->params.effectiveAlbedo[safeIndex]
        : (model->params.useTopTint ? (gX_Color){255, 255, 255, 255}
                                    : model->params.albedoTint);
    out->albedo = gX_RendererGFX_AlbedoTint_Apply(base,
        model->params.albedo, tint);
    out->emissive = (mask & gX_GFX_MMASK_EMISSIVE)
        ? model->params.effectiveEmissiveColor[safeIndex]
        : model->params.emissiveColor;
    out->emissiveGlow = (mask & gX_GFX_MMASK_EMISSIVE)
        ? model->params.effectiveEmissiveGlow[safeIndex]
        : model->params.emissiveFactor;
    out->roughness = (mask & gX_GFX_MMASK_ROUGHNESS)
        ? model->params.effectiveRoughness[safeIndex] : model->params.roughness;
    out->metalness = (mask & gX_GFX_MMASK_METALNESS)
        ? model->params.effectiveMetalness[safeIndex] : model->params.metalness;
    const gX_RendererGFX_MaterialOverride *ov =
        gX_RendererGFX_Model_MeshOverride(model, meshIndex);
    if (ov) {
        snprintf(out->albedoMap, sizeof(out->albedoMap), "%s", ov->albedoMap);
        snprintf(out->emissiveMap, sizeof(out->emissiveMap), "%s",
            ov->emissiveMap);
    }
}

//[ai: reason="texture-slot emission injection keeps the white/1 default only when emission is enabled"]
GX_MODEL_SIZE_TIER
static gX_I0 gfx_model_emissive_slot_defaults(gX_RendererGFX_Model *model)
{
    if (!model || !model->params.hasEmissiveMap) return;
    if (model->params.emissiveColor.r != 0
        || model->params.emissiveColor.g != 0
        || model->params.emissiveColor.b != 0) return;
    for (gX_I32 si = 0; si < gX_GFX_MODEL_TEXTURE_SLOTS; si++) {
        if (model->textureID[si] < 0
            || model->texturePurpose[si] != gX_MATERIAL_MAP_EMISSION) continue;
        model->params.emissiveColor = (gX_Color){255, 255, 255, 255};
        if (model->params.emissiveFactor <= 0.0f)
            model->params.emissiveFactor = 1.0f;
        return;
    }
}

//ai: map flags default true; load-time detection only clears a flag without a file, slot, injected or sidecar source.
GX_MODEL_SIZE_TIER
static gX_I0 gfx_model_refresh_map_flags(gX_RendererGFX_Model *model)
{
    if (!model) return;
    gfx_model_emissive_slot_defaults(model);
    gX_U32 defaultTexture = gX_RHI_Tex_GetDefault();
    gX_I32 found = 0;
    for (gX_I32 mi = 0; mi < model->model.materialCount
            && model->model.materials; mi++) {
        const gX_Material *mat = &model->model.materials[mi];
        if (!mat->maps) continue;
        for (gX_I32 mapIndex = 0; mapIndex <= gX_MATERIAL_MAP_HEIGHT; mapIndex++) {
            gX_U32 id = mat->maps[mapIndex].texture.id;
            if (id > 0 && id != defaultTexture) found |= 1 << mapIndex;
        }
    }
    for (gX_I32 si = 0; si < gX_GFX_MODEL_TEXTURE_SLOTS; si++) {
        gX_I32 purpose = model->texturePurpose[si];
        if (model->textureID[si] < 0 || purpose < 0
            || purpose > gX_MATERIAL_MAP_HEIGHT) continue;
        found |= 1 << purpose;
    }
    if (model->params.injectedNormalMapID >= 0)
        found |= 1 << gX_MATERIAL_MAP_NORMAL;
    for (gX_I32 oi = 0; oi < model->params.materialOverrideCount
            && oi < gX_GFX_MATERIAL_OVERRIDES; oi++) {
        const gX_RendererGFX_MaterialOverride *ov =
            &model->params.materialOverrides[oi];
        if (ov->albedoMapID > 0) found |= 1 << gX_MATERIAL_MAP_ALBEDO;
        if (ov->emissiveMapID > 0) found |= 1 << gX_MATERIAL_MAP_EMISSION;
    }
    if (!(found & (1 << gX_MATERIAL_MAP_ALBEDO))) model->params.hasAlbedoMap = 0;
    if (!(found & (1 << gX_MATERIAL_MAP_METALNESS))) model->params.hasMetalnessMap = 0;
    if (!(found & (1 << gX_MATERIAL_MAP_NORMAL))) model->params.hasNormalMap = 0;
    if (!(found & (1 << gX_MATERIAL_MAP_ROUGHNESS))) model->params.hasRoughnessMap = 0;
    if (!(found & (1 << gX_MATERIAL_MAP_OCCLUSION))) model->params.hasAoMap = 0;
    if (!(found & (1 << gX_MATERIAL_MAP_EMISSION))) model->params.hasEmissiveMap = 0;
    if (!(found & (1 << gX_MATERIAL_MAP_HEIGHT))) model->params.hasHeightMap = 0;
}

//[ai: reason="native OBJ MTL emission resolves per mesh without GLB metadata"]
//opencode: resolve per-mesh material values once (mask + effective values).
//   Per field: sidecar override (by material name) > scene params filter >
//   file material (emissive only). Meshes without a bit fall back to the
//   params values at upload time, so mixed models restore correctly and
//   models with nothing overridden skip the per-mesh path entirely.
gX_I0 gX_RendererGFX_Model_MeshEmissiveScan(gX_RendererGFX_Model *model)
{
    gX_Model *meshModel = &model->model;
    gX_I32 count = meshModel->meshCount;
    if (count > gX_GFX_MODEL_MESH_MASK) count = gX_GFX_MODEL_MESH_MASK;
    for (gX_I32 mi = 0; mi < count; mi++) {
        model->params.materialMeshMask[mi] = 0;
        model->params.effectiveEmissiveGlow[mi] = 0.0f;
        model->params.effectiveEmissiveColor[mi] = (gX_Color){255, 255, 255, 255};
        model->params.effectiveAlbedo[mi] = (gX_Color){255, 255, 255, 255};
        model->params.effectiveRoughness[mi] = -1.0f;
        model->params.effectiveMetalness[mi] = -1.0f;
        model->params.effectiveAlbedoMap[mi] = -1;
        model->params.effectiveEmissiveMap[mi] = -1;
    }
    model->params.emissiveMeshActive = 0;
    model->params.materialSurfaceActive = 0;
    model->params.materialAlbedoMapActive = 0;
    model->params.materialEmissiveMapActive = 0;
    if (!meshModel->meshMaterial) return;
    if (!model->glbData) {
        if (model->params.emissiveColor.r != 0
            || model->params.emissiveColor.g != 0
            || model->params.emissiveColor.b != 0
            || model->params.emissiveFactor > 0.0f) return;
        for (gX_I32 mi = 0; mi < meshModel->meshCount
                && meshModel->materials; mi++) {
            gX_I32 matIndex = meshModel->meshMaterial[mi];
            if (matIndex < 0 || matIndex >= meshModel->materialCount) continue;
            const gX_Material *mat = &meshModel->materials[matIndex];
            if (!mat->maps) continue;
            gX_Color emission = mat->maps[gX_MATERIAL_MAP_EMISSION].color;
            if (emission.r == 0 && emission.g == 0 && emission.b == 0) continue;
            if (mi < gX_GFX_MODEL_MESH_MASK) {
                model->params.materialMeshMask[mi] |= gX_GFX_MMASK_EMISSIVE;
                model->params.effectiveEmissiveColor[mi] = emission;
                model->params.effectiveEmissiveGlow[mi] = 1.0f;
            }
            model->params.emissiveMeshActive = 1;
        }
        return;
    }
    //ai: map native assignments against the source count before checking cached metadata.
    for (gX_I32 mi = 0; mi < count; mi++) {
        gX_I32 glbIdx = gfx_glb_material_index(meshModel->meshMaterial[mi],
            meshModel->materialCount, model->glbData->sourceMaterialCount);
        if (glbIdx < 0 || glbIdx >= model->glbData->materialCount) continue;
        const gX_I8 *matName = model->glbData->materials[glbIdx].name;
        //opencode: first matching sidecar entry wins. Entries are scoped per
        //   field: an entry without `emissive` leaves emission to the
        //   lower-precedence sources.
        const gX_RendererGFX_MaterialOverride *ov =
            gX_RendererGFX_Model_MeshOverride(model, mi);
        gX_I8 *mask = &model->params.materialMeshMask[mi];
        //opencode: emissive — sidecar > scene filter > file material.
        if (ov && ov->emissive > 0.0f) {
            *mask |= gX_GFX_MMASK_EMISSIVE;
            model->params.effectiveEmissiveGlow[mi] = ov->emissive;
            model->params.effectiveEmissiveColor[mi] = ov->emissiveColor;
        } else if (model->params.emissiveMaterial[0] != '\0'
            && strstr((const char *)matName,
                (const char *)model->params.emissiveMaterial) != NULL) {
            *mask |= gX_GFX_MMASK_EMISSIVE;
            model->params.effectiveEmissiveGlow[mi] = GX_EMISSIVE_MATCH_GLOW;
            model->params.effectiveEmissiveColor[mi] = model->params.emissiveColor;
        } else if (model->params.emissiveFromFile) {
            //opencode: per-mesh file emissive — multi-material models stop
            //   sharing the first emissive material (glTF emissive_factor).
            //   Zero-factor materials are marked too so they stay dark
            //   instead of inheriting the forwarded material's glow.
            const gX_RendererGFX_GLB_Material *fm = &model->glbData->materials[glbIdx];
            *mask |= gX_GFX_MMASK_EMISSIVE;
            gX_F32 er = fm->emissiveColorFactor.x * 255.0f;
            gX_F32 eg = fm->emissiveColorFactor.y * 255.0f;
            gX_F32 eb = fm->emissiveColorFactor.z * 255.0f;
            model->params.effectiveEmissiveColor[mi] = (gX_Color){
                (gX_U8)(er > 255.0f ? 255.0f : er),
                (gX_U8)(eg > 255.0f ? 255.0f : eg),
                (gX_U8)(eb > 255.0f ? 255.0f : eb), 255};
            model->params.effectiveEmissiveGlow[mi] =
                (fm->emissiveColorFactor.x > 0.0f || fm->emissiveColorFactor.y > 0.0f
                    || fm->emissiveColorFactor.z > 0.0f)
                ? ((fm->hasEmissiveStrength && fm->emissiveStrength > 0.0f)
                    ? fm->emissiveStrength : 1.0f)
                : 0.0f;
        }
        //opencode: albedo tint and scalars — sidecar only (params fallback
        //   happens at upload time).
        if (ov) {
            *mask |= gX_GFX_MMASK_ALBEDO;
            model->params.effectiveAlbedo[mi] = ov->albedo;
        }
        if (ov && ov->roughness >= 0.0f) {
            *mask |= gX_GFX_MMASK_ROUGHNESS;
            model->params.effectiveRoughness[mi] = ov->roughness;
        }
        if (ov && ov->metalness >= 0.0f) {
            *mask |= gX_GFX_MMASK_METALNESS;
            model->params.effectiveMetalness[mi] = ov->metalness;
        }
        //opencode: map overrides — texture replacement (resolved at load).
        if (ov && ov->albedoMapID > 0) {
            *mask |= gX_GFX_MMASK_ALBEDO_MAP;
            model->params.effectiveAlbedoMap[mi] = ov->albedoMapID;
        }
        if (ov && ov->emissiveMapID > 0) {
            *mask |= gX_GFX_MMASK_EMISSIVE_MAP;
            model->params.effectiveEmissiveMap[mi] = ov->emissiveMapID;
        }
        if (*mask & gX_GFX_MMASK_EMISSIVE) model->params.emissiveMeshActive = 1;
        if (*mask & (gX_GFX_MMASK_ALBEDO | gX_GFX_MMASK_ROUGHNESS | gX_GFX_MMASK_METALNESS))
            model->params.materialSurfaceActive = 1;
        if (*mask & gX_GFX_MMASK_ALBEDO_MAP) {
            model->params.materialAlbedoMapActive = 1;
        }
        if (*mask & gX_GFX_MMASK_EMISSIVE_MAP) {
            model->params.materialEmissiveMapActive = 1;
        }
    }
    return;
}

//opencode: load `<path>.materials.json` if present. Failures are silent:
//   the override system is authoring data, not a runtime dependency.
//   Preset-loaded entries are left intact when no sidecar exists (the sidecar
//   replaces them when it does).
gX_I0 gX_RendererGFX_Model_MaterialOverridesLoad(gX_RendererGFX_Model *model)
{
    const gX_I8 *off = getenv("GX_MATERIALS_OFF");
    if (off && off[0] == '1') return;
    gX_I8 path[gX_GFX_PATH_BUFFER + 64];
    //opencode: sidecar sits next to the model file, keyed by stem
    //   ("...fixture.glb" -> "...fixture.materials.json"). Callers pass either
    //   a full resource path or a bare name; the extension is stripped in
    //   both cases.
    gX_I8 stem[gX_GFX_PATH_BUFFER];
    snprintf(stem, sizeof(stem), "%s", model->path);
    gX_I8 *dot = strrchr((char *)stem, '.');
    gX_I8 *slash = strrchr((char *)stem, '/');
    if (dot && (!slash || dot > slash)) *dot = '\0';
    if (slash) {
        snprintf(path, sizeof(path), "%s.materials.json", stem);
    } else {
        snprintf(path, sizeof(path), GX_PATH("model", "") "%s.materials.json", stem);
    }
    FILE *probe = fopen(path, "rb");
    if (!probe) return;
    fclose(probe);
    //opencode: a sidecar replaces preset-loaded entries. Parse into a
    //   defaults-prefilled array; an invalid sidecar leaves an empty
    //   override set. Missing fields keep these defaults: albedo white
    //   (identity tint), scalars -1 (no override), emissive 0 (no glow),
    //   map IDs -1 (unresolved).
    model->params.materialOverrideCount = 0;
    memset(model->params.materialOverrides, 0, sizeof(model->params.materialOverrides));
    for (gX_I32 oi = 0; oi < gX_GFX_MATERIAL_OVERRIDES; oi++) {
        model->params.materialOverrides[oi].albedo = (gX_Color){255, 255, 255, 255};
        model->params.materialOverrides[oi].roughness = -1.0f;
        model->params.materialOverrides[oi].metalness = -1.0f;
        model->params.materialOverrides[oi].albedoMapID = -1;
        model->params.materialOverrides[oi].emissiveMapID = -1;
        model->params.materialOverrides[oi].terrainDetailScale = 0.1f;
    }
    gX_I32 loaded = gX_Schema_JSON_Load(gX_materialSidecarFields,
        (gX_U32)(sizeof(gX_materialSidecarFields) / sizeof(gX_materialSidecarFields[0])),
        (gX_I0 *)&model->params, path);
    if (loaded != 0) return;
    //opencode: fill loader defaults where the sidecar left them out.
    for (gX_I32 oi = 0; oi < gX_GFX_MATERIAL_OVERRIDES; oi++) {
        gX_RendererGFX_MaterialOverride *ov = &model->params.materialOverrides[oi];
        if (ov->material[0] == '\0') continue;
        if (ov->emissiveColor.a == 0) ov->emissiveColor = (gX_Color){255, 255, 255, 255};
        if (ov->albedo.a == 0) ov->albedo = (gX_Color){255, 255, 255, 255};
        model->params.materialOverrideCount++;
    }
    if (model->params.materialOverrideCount > 0)
        gX_TraceLog_GFX(gX_LOG_NOTICE, "MATERIALS: %d override(s) loaded from %s",
            model->params.materialOverrideCount, path);
    return;
}

//opencode: resolve override map paths to GL texture ids (resource subpaths
//   under resources/texture/, e.g. "orb.png", "misc/testcard.png"). Runs
//   after the sidecar load and after preset load, so entries from either
//   source bind; resolved ids survive until the next load. Failures leave
//   the id unset (the scan then ignores that map field).
gX_I0 gX_RendererGFX_Model_MaterialOverridesResolve(gX_RendererGFX_Model *model)
{
    for (gX_I32 oi = 0; oi < model->params.materialOverrideCount; oi++) {
        gX_RendererGFX_MaterialOverride *ov = &model->params.materialOverrides[oi];
        if (ov->terrainBlend) {
            const gX_I8 *paths[2] = {ov->terrainAlbedoMap, ov->terrainDetailMap};
            gX_I32 *ids[2] = {&ov->terrainAlbedoMapID, &ov->terrainDetailMapID};
            gX_Texture *textures[2] = {&ov->terrainAlbedoTexture, &ov->terrainDetailTexture};
            for (gX_I32 ti = 0; ti < 2; ti++) {
                if (!paths[ti][0] || *ids[ti] > 0) continue;
                gX_I8 resolved[gX_GFX_PATH_BUFFER];
                snprintf(resolved, sizeof(resolved), "%s%s",
                    paths[ti][0] == '/' ? "" : GX_PATH("texture", ""), paths[ti]);
                FILE *file = fopen(resolved, "rb");
                if (file) {
                    fclose(file);
                    gX_Image image = gX_Image_Load(resolved);
                    if (image.data && image.width > 0 && image.height > 0) {
                        gX_Image_Format(&image, gX_RHI_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8);
                        *textures[ti] = gX_Texture_LoadFromData((gX_U32)image.width,
                            (gX_U32)image.height, image.data);
                    }
                    gX_Image_Unload(image);
                }
                if (textures[ti]->id > 0) {
                    gX_RHI_Tex_GenMipmap(textures[ti]->id, gX_RHI_TEXTURE_2D);
                    gX_RHI_Tex_Param(textures[ti]->id, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR_MIPMAP_LINEAR);
                    gX_RHI_Tex_Param(textures[ti]->id, gX_RHI_TEXTURE_2D,
                        gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_LINEAR);
                    gX_Texture_SetWrap(*textures[ti], gX_TEXTURE_WRAP_REPEAT);
                    *ids[ti] = (gX_I32)textures[ti]->id;
                }
                else gX_TraceLog_GFX(gX_LOG_WARNING,
                    "TERRAIN_BLEND: texture '%s' unresolved for '%s'", paths[ti], model->path);
            }
        }
        if (ov->albedoMap[0] != '\0' && ov->albedoMapID <= 0) {
            gX_Texture *tex = gX_Resource_LoadTexture(ov->albedoMap);
            if (tex && tex->id > 0) {
                ov->albedoMapID = (gX_I32)tex->id;
            } else {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "MATERIALS: albedoMap '%s' unresolved for '%s'",
                    ov->albedoMap, model->path);
            }
        }
        if (ov->emissiveMap[0] != '\0' && ov->emissiveMapID <= 0) {
            gX_Texture *tex = gX_Resource_LoadTexture(ov->emissiveMap);
            if (tex && tex->id > 0) {
                ov->emissiveMapID = (gX_I32)tex->id;
            } else {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "MATERIALS: emissiveMap '%s' unresolved for '%s'",
                    ov->emissiveMap, model->path);
            }
        }
    }
    return;
}

//ai: resolve large-GLB file emission beyond the bounded sidecar cache without growing that cache.
gX_I0 gX_RendererGFX_Model_MeshEmissive(gX_RendererGFX_Model *model, gX_Shader shaderProg,
    gX_I32 factorLoc, gX_I32 colorLoc, gX_I32 meshIndex)
{
    //[ai: reason="native OBJ emission resolves every material including meshes past the cached mask"]
//opencode: skip redundant uploads — the raw program bind inside
    //   SetValue desyncs rlgl and perturbs speculars (verified on the fixture
    //   shoe highlights). Readback is exact for float uniforms. Meshes
    //   without the bit fall back to the params values, so a model that
    //   mixes overridden and plain meshes restores correctly.
    if ((!model->params.emissiveMeshActive && !model->params.emissiveFromFile) || factorLoc < 0) return;
    if (meshIndex < 0 || meshIndex >= model->model.meshCount) return;
    gX_I1 perMesh = meshIndex < gX_GFX_MODEL_MESH_MASK && (model->params.materialMeshMask[meshIndex]
        & gX_GFX_MMASK_EMISSIVE) ? 1 : 0;
    gX_F32 want = perMesh ? model->params.effectiveEmissiveGlow[meshIndex]
                          : model->params.emissiveFactor;
    gX_Color wantColor = perMesh ? model->params.effectiveEmissiveColor[meshIndex]
                                  : model->params.emissiveColor;
    if (!perMesh && !model->glbData && model->model.meshMaterial
        && model->model.materials && meshIndex < model->model.meshCount) {
        gX_I32 matIndex = model->model.meshMaterial[meshIndex];
        if (matIndex >= 0 && matIndex < model->model.materialCount
            && model->model.materials[matIndex].maps) {
            wantColor = model->model.materials[matIndex]
                .maps[gX_MATERIAL_MAP_EMISSION].color;
            want = (wantColor.r || wantColor.g || wantColor.b) ? 1.0f : 0.0f;
        }
    }
    //ai: fallback follows unresolved material metadata, not just the mesh-mask capacity.
    if (!perMesh && model->params.emissiveFromFile
        && model->glbData && model->model.meshMaterial)
    {
        want = 0.0f;
        wantColor = (gX_Color){0, 0, 0, 255};
        //ai: source indexing remains correct when the metadata table is truncated.
        gX_I32 Index = gfx_glb_material_index(
            model->model.meshMaterial[meshIndex], model->model.materialCount,
            model->glbData->sourceMaterialCount);
        if (Index >= 0 && Index < model->glbData->materialCount)
        {
            const gX_RendererGFX_GLB_Material *Material = &model->glbData->materials[Index];
            gX_F32 Red = Material->emissiveColorFactor.x * 255.0f;
            gX_F32 Green = Material->emissiveColorFactor.y * 255.0f;
            gX_F32 Blue = Material->emissiveColorFactor.z * 255.0f;
            wantColor = (gX_Color){(gX_U8)(Red > 255.0f ? 255.0f : Red),
                (gX_U8)(Green > 255.0f ? 255.0f : Green),
                (gX_U8)(Blue > 255.0f ? 255.0f : Blue), 255};
            want = (Red > 0.0f || Green > 0.0f || Blue > 0.0f)
                ? ((Material->hasEmissiveStrength && Material->emissiveStrength > 0.0f)
                    ? Material->emissiveStrength : 1.0f) : 0.0f;
        }
        //ai: raylib keeps base glTF emissive RGB per native material outside the metadata cache.
        else if (Index >= 0 && model->model.materials)
        {
            gX_I32 NativeIndex = model->model.meshMaterial[meshIndex];
            if (NativeIndex >= 0 && NativeIndex < model->model.materialCount
                && model->model.materials[NativeIndex].maps)
            {
                wantColor = model->model.materials[NativeIndex].maps[gX_MATERIAL_MAP_EMISSION].color;
                want = (wantColor.r || wantColor.g || wantColor.b) ? 1.0f : 0.0f;
            }
        }
    }
    gX_F32 current = 0.0f;
    gX_RHI_GetUniformfv(shaderProg.id, factorLoc, 1, &current);
    gX_I1 factorDiff = (current != want);
    gX_I1 colorDiff = 0;
    //opencode: a zero glow is paired with black, so the factor readback
    //   alone decides that state (slice-1 behavior). A positive glow can
    //   differ in hue while sharing the factor, so color is checked too.
    if (!factorDiff && want > 0.0f && colorLoc >= 0) {
        gX_F32 cur[4] = {0};
        gX_RHI_GetUniformfv(shaderProg.id, colorLoc, 4, cur);
        colorDiff = (cur[0] != (gX_F32)wantColor.r / 255.0f
            || cur[1] != (gX_F32)wantColor.g / 255.0f
            || cur[2] != (gX_F32)wantColor.b / 255.0f
            || cur[3] != (gX_F32)wantColor.a / 255.0f) ? 1 : 0;
    }
    if (!factorDiff && !colorDiff) return;
    if (factorDiff) gX_Shader_SetValue_Float(shaderProg, factorLoc, want);
    if (colorLoc >= 0)
        gX_Shader_SetValue_Color(shaderProg, colorLoc,
            want > 0.0f ? wantColor : (gX_Color){0, 0, 0, 255});
    return;
}

//ai: resolve the file material assigned by raylib's native mesh-material table.
static const gX_RendererGFX_GLB_Material *gfx_model_glb_material_for_mesh(
    const gX_RendererGFX_Model *model, gX_I32 meshIndex)
{
    if (!model || !model->glbData || !model->model.meshMaterial
        || meshIndex < 0 || meshIndex >= model->model.meshCount) return NULL;
    gX_I32 fileIndex = gfx_glb_material_index(
        model->model.meshMaterial[meshIndex], model->model.materialCount,
        model->glbData->sourceMaterialCount);
    if (fileIndex < 0 || fileIndex >= model->glbData->materialCount) return NULL;
    return &model->glbData->materials[fileIndex];
}

//ai: exact resource/material selection prevents diagnostic output leaking to neighbouring assets.
static gX_I32 gfx_model_material_debug_mode(
    const gX_RendererGFX_Model *model, gX_I32 meshIndex)
{
    const gfx_model_env_cache *env = gfx_model_env_get();
    if (!env->materialDebugEnabled) return -1;
    const gX_I8 *resource = getenv("GX_MATERIAL_DEBUG_RESOURCE");
    const gX_I8 *material = getenv("GX_MATERIAL_DEBUG_MATERIAL");
    const gX_I8 *materialIndex = getenv("GX_MATERIAL_DEBUG_MATERIAL_INDEX");
    gX_I1 nameSelected = material && material[0];
    gX_I1 indexSelected = materialIndex && materialIndex[0];
    if (!resource || !resource[0] || nameSelected == indexSelected) return -1;
    if (!model || strcmp((const char *)resource, (const char *)model->path) != 0)
        return 0;
    if (!model->glbData || !model->model.meshMaterial
        || meshIndex < 0 || meshIndex >= model->model.meshCount) return 0;
    gX_I32 fileIndex = gfx_glb_material_index(
        (gX_I32)model->model.meshMaterial[meshIndex],
        model->model.materialCount, model->glbData->sourceMaterialCount);
    if (fileIndex < 0) return 0;
    if (indexSelected) {
        char *end = NULL;
        long requestedIndex = strtol((const char *)materialIndex, &end, 10);
        if (!end || end == (char *)materialIndex || *end != '\0'
            || requestedIndex < 0
            || requestedIndex >= model->glbData->sourceMaterialCount) return -1;
        if (fileIndex != (gX_I32)requestedIndex) return 0;
    } else {
        if (fileIndex >= model->glbData->materialCount) return 0;
        const gX_RendererGFX_GLB_Material *fileMaterial =
            &model->glbData->materials[fileIndex];
        if (strcmp((const char *)material,
            (const char *)fileMaterial->name) != 0) return 0;
    }
    return 1;
}

//ai: report the effective texture binding and available file/shader UV transforms once per diagnostic run.
static gX_I0 gfx_model_material_debug_log(
    const gX_RendererGFX_Model *model,
    const gX_RendererGFX_GLB_Material *fileMaterial, gX_I32 fileIndex,
    gX_I32 nativeIndex, gX_U32 textureID, gX_I32 mapFlags)
{
    static gX_I1 reported = 0;
    if (reported || !model) return;
    const gX_I8 *materialName = fileMaterial
        ? fileMaterial->name : (const gX_I8 *)"<metadata-uncached>";
    gX_I32 uvSet = fileMaterial
        ? fileMaterial->texCoord[gX_MATERIAL_MAP_ALBEDO] : -1;
    gX_I1 uvOverride = fileMaterial
        ? fileMaterial->hasTexCoordOverride[gX_MATERIAL_MAP_ALBEDO] : 0;
    gX_I1 hasTransform = fileMaterial
        ? fileMaterial->texTransform[gX_MATERIAL_MAP_ALBEDO].hasTransform : 0;
    gX_F32 rotation = fileMaterial
        ? fileMaterial->texTransform[gX_MATERIAL_MAP_ALBEDO].rotation : 0.0f;
    gX_F32v2 glbScale = fileMaterial
        ? fileMaterial->texTransform[gX_MATERIAL_MAP_ALBEDO].scale
        : (gX_F32v2){0.0f, 0.0f};
    gX_F32v2 glbOffset = fileMaterial
        ? fileMaterial->texTransform[gX_MATERIAL_MAP_ALBEDO].offset
        : (gX_F32v2){0.0f, 0.0f};
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "MATERIAL_DEBUG: mode=baseColorMap resource=%s material=%s materialIndex=%d nativeMaterialIndex=%d metadataCached=%d texture=%u hasMap=%d uvSet=%d uvOverride=%d texTransform=%d rotation=%.4f glbScale=(%.4f,%.4f) glbOffset=(%.4f,%.4f) shaderScale=(%.4f,%.4f) shaderOffset=(%.4f,%.4f)",
        (const char *)model->path, (const char *)materialName, fileIndex,
        nativeIndex, fileMaterial ? 1 : 0, textureID,
        (mapFlags & (1 << gX_MATERIAL_MAP_ALBEDO)) != 0,
        uvSet, uvOverride, hasTransform, rotation,
        glbScale.x, glbScale.y, glbOffset.x, glbOffset.y,
        model->params.albedoMapScale.x, model->params.albedoMapScale.y,
        model->params.albedoMapOffset.x, model->params.albedoMapOffset.y);
    reported = 1;
}

//ai: resolve file and sidecar surface values per primitive without synchronous uniform readbacks.
//[ai: reason="multi-material native models need per-mesh diffuse uploads"]
gX_I0 gX_RendererGFX_Model_MeshSurface(gX_RendererGFX_Model *model, gX_Shader shaderProg,
    gX_Color baseColor, gX_I32 albedoLoc, gX_I32 roughnessLoc, gX_I32 metalnessLoc,
    gX_I32 meshIndex, gX_Color *boundAlbedo, gX_F32 *boundRoughness,
    gX_F32 *boundMetalness)
{
    const gX_RendererGFX_GLB_Material *fileMaterial =
        gfx_model_glb_material_for_mesh(model, meshIndex);
    //ai: native raylib materials retain base-color factors even when GLB metadata is uncached.
    if (!model->params.materialSurfaceActive && !fileMaterial && !model->glbData
        && model->model.materialCount <= 1) return;
    gX_I32 mask = meshIndex >= 0 && meshIndex < gX_GFX_MODEL_MESH_MASK
        ? model->params.materialMeshMask[meshIndex] : 0;
    if (albedoLoc >= 0) {
        gX_Color tint = (mask & gX_GFX_MMASK_ALBEDO)
            ? model->params.effectiveAlbedo[meshIndex]
            : (model->params.useTopTint ? (gX_Color){255, 255, 255, 255}
                                        : model->params.albedoTint);
        gX_Color want = gX_RendererGFX_AlbedoTint_Apply(baseColor,
            model->params.albedo, tint);
        if (!boundAlbedo || boundAlbedo->r != want.r || boundAlbedo->g != want.g
            || boundAlbedo->b != want.b || boundAlbedo->a != want.a)
        {
            gX_Shader_SetValue_Color(shaderProg, albedoLoc, want);
            if (boundAlbedo) *boundAlbedo = want;
        }
    }
    if (roughnessLoc >= 0) {
        gX_F32 want = model->params.roughness;
        if (mask & gX_GFX_MMASK_ROUGHNESS)
            want = model->params.effectiveRoughness[meshIndex];
        else if (fileMaterial && fileMaterial->usePBR
            && model->params.roughness == gX_GFX_ROUGHNESS_DEFAULT)
            want = fileMaterial->roughness;
        if (!boundRoughness || *boundRoughness != want)
        {
            gX_Shader_SetValue_Float(shaderProg, roughnessLoc, want);
            if (boundRoughness) *boundRoughness = want;
        }
    }
    if (metalnessLoc >= 0) {
        gX_F32 want = model->params.metalness;
        if (mask & gX_GFX_MMASK_METALNESS)
            want = model->params.effectiveMetalness[meshIndex];
        else if (fileMaterial && fileMaterial->usePBR
            && model->params.metalness == gX_GFX_METALNESS_DEFAULT)
            want = fileMaterial->metalness;
        if (!boundMetalness || *boundMetalness != want)
        {
            gX_Shader_SetValue_Float(shaderProg, metalnessLoc, want);
            if (boundMetalness) *boundMetalness = want;
        }
    }
    return;
}

static gX_I1 gfx_model_force_no_albedo(void);

//ai: bind each primitive's GLB maps, apply overrides, and optionally select one diagnostic material.
//[ai: reason="authored has*Map toggles gate map presence; the default texture is absent"]
gX_I0 gX_RendererGFX_Model_MeshBindMaps(gX_RendererGFX_Model *model,
    gX_Shader shaderProg,
    gX_RendererGFX_ShaderLocs *locations, gX_Material *baseMat,
    gX_Material *meshMat, gX_I32 meshIndex,
    const gX_U32 *injectedMaps, gX_U32 *boundMaps, gX_I32 *boundFlags)
{
    if (!baseMat || !baseMat->shader.locs || !meshMat
        || !injectedMaps || !boundMaps || meshIndex < 0) return;
    gX_I32 mask = meshIndex < gX_GFX_MODEL_MESH_MASK
        ? model->params.materialMeshMask[meshIndex] : 0;
    gX_I32 enabledFlags =
        (model->params.hasAlbedoMap ? 1 << gX_MATERIAL_MAP_ALBEDO : 0)
        | (model->params.hasMetalnessMap ? 1 << gX_MATERIAL_MAP_METALNESS : 0)
        | (model->params.hasNormalMap ? 1 << gX_MATERIAL_MAP_NORMAL : 0)
        | (model->params.hasRoughnessMap ? 1 << gX_MATERIAL_MAP_ROUGHNESS : 0)
        | (model->params.hasAoMap ? 1 << gX_MATERIAL_MAP_OCCLUSION : 0)
        | (model->params.hasEmissiveMap ? 1 << gX_MATERIAL_MAP_EMISSION : 0)
        | (model->params.hasHeightMap ? 1 << gX_MATERIAL_MAP_HEIGHT : 0);
    gX_I32 mapFlags = 0;
    gX_U32 defaultTexture = gX_RHI_Tex_GetDefault();
    gX_I32 flagLocations[7] = {
        locations ? locations->hasAlbedoMapLoc : -1,
        locations ? locations->hasMetalnessMapLoc : -1,
        locations ? locations->hasNormalMapLoc : -1,
        locations ? locations->hasRoughnessMapLoc : -1,
        locations ? locations->hasAoMapLoc : -1,
        locations ? locations->hasEmissiveMapLoc : -1,
        locations ? locations->hasHeightMapLoc : -1,
    };
    gX_U32 albedoTextureID = 0;
    for (gX_I32 mapIndex = 0; mapIndex <= gX_MATERIAL_MAP_HEIGHT; mapIndex++)
    {
        gX_Texture texture = {0};
        if (meshMat->maps) texture = meshMat->maps[mapIndex].texture;
        if (injectedMaps[mapIndex] > 0) texture.id = injectedMaps[mapIndex];
        if (mapIndex == gX_MATERIAL_MAP_ALBEDO
            && (mask & gX_GFX_MMASK_ALBEDO_MAP)
            && model->params.effectiveAlbedoMap[meshIndex] > 0)
        {
            texture.id = (gX_U32)model->params.effectiveAlbedoMap[meshIndex];
        }
        if (mapIndex == gX_MATERIAL_MAP_EMISSION
            && (mask & gX_GFX_MMASK_EMISSIVE_MAP)
            && model->params.effectiveEmissiveMap[meshIndex] > 0)
        {
            texture.id = (gX_U32)model->params.effectiveEmissiveMap[meshIndex];
        }
        if (texture.id > 0 && texture.id != defaultTexture)
            mapFlags |= 1 << mapIndex;
        if (mapIndex == gX_MATERIAL_MAP_ALBEDO) albedoTextureID = texture.id;
        if (texture.id == 0) texture.id = defaultTexture;
        gX_U32 textureID = texture.id;
        if (textureID == boundMaps[mapIndex]) continue;
        gX_I32 samplerLoc = baseMat->shader.locs[15 + mapIndex];
        if (samplerLoc >= 0)
        {
            gX_Shader_SetValue_TextureSlot(shaderProg, samplerLoc, texture,
                mapIndex);
            boundMaps[mapIndex] = textureID;
        }
    }
    if (gfx_model_force_no_albedo())
        mapFlags &= ~(1 << gX_MATERIAL_MAP_ALBEDO);
    mapFlags &= enabledFlags;
    if (boundFlags && *boundFlags != mapFlags)
    {
        gX_RHI_Shader_Use(shaderProg.id);
        for (gX_I32 mapIndex = 0; mapIndex <= gX_MATERIAL_MAP_HEIGHT; mapIndex++)
        {
            if (flagLocations[mapIndex] >= 0)
                gX_Shader_SetValue_Int(shaderProg, flagLocations[mapIndex],
                    (mapFlags >> mapIndex) & 1);
        }
        *boundFlags = mapFlags;
    }
    gX_I32 debugMode = gfx_model_material_debug_mode(model, meshIndex);
    if (locations && locations->terrainBlendLoc >= 0) {
        const gX_RendererGFX_MaterialOverride *ov =
            gX_RendererGFX_Model_MeshOverride(model, meshIndex);
        gX_I1 active = ov && ov->terrainBlend && ov->terrainAlbedoMapID > 0
            && albedoTextureID > 0 && model->glbData
            && meshIndex < model->glbData->terrainMaskCount
            && model->glbData->terrainMaskBuffers[meshIndex] > 0;
        gX_RHI_Shader_Use(shaderProg.id);
        gX_RHI_UniformInt(locations->terrainBlendLoc, active);
        if (active) {
            gX_RHI_Tex_BindOnUnit((gX_U32)ov->terrainAlbedoMapID,
                gX_GFX_TEXUNIT_TERRAIN_ALBEDO);
            gX_RHI_UniformInt(locations->terrainAlbedoMapLoc, gX_GFX_TEXUNIT_TERRAIN_ALBEDO);
            gX_RHI_Tex_BindOnUnit(ov->terrainDetailMapID > 0
                ? (gX_U32)ov->terrainDetailMapID : gX_RHI_Tex_GetDefault(),
                gX_GFX_TEXUNIT_TERRAIN_DETAIL);
            gX_RHI_UniformInt(locations->terrainDetailMapLoc, gX_GFX_TEXUNIT_TERRAIN_DETAIL);
            gX_RHI_UniformInt(locations->terrainHasDetailLoc, ov->terrainDetailMapID > 0);
            gX_Shader_SetValue_Float(shaderProg, locations->terrainDetailScaleLoc, ov->terrainDetailScale);
        }
    }
    if (debugMode >= 0 && locations && locations->debugBaseColorMapLoc >= 0) {
        gX_RHI_Shader_Use(shaderProg.id);
        gX_Shader_SetValue_Int(shaderProg, locations->debugBaseColorMapLoc, debugMode);
        if (debugMode == 1) {
            gX_I32 fileIndex = gfx_glb_material_index(
                (gX_I32)model->model.meshMaterial[meshIndex],
                model->model.materialCount, model->glbData->sourceMaterialCount);
            const gX_RendererGFX_GLB_Material *fileMaterial = fileIndex >= 0
                && fileIndex < model->glbData->materialCount
                ? &model->glbData->materials[fileIndex] : NULL;
            gfx_model_material_debug_log(model,
                fileMaterial, fileIndex,
                (gX_I32)model->model.meshMaterial[meshIndex],
                albedoTextureID, mapFlags);
        }
    }
    return;
}

//ai: a flat plane has a valid zero-thickness AABB. The old strict
//    min<max test rejected every perfectly planar mesh, which also left
//    planar receivers without bounds for admission/culling.
static gX_I1 gfx_aabb_valid(const gX_F32 *bmin, const gX_F32 *bmax) {
    return bmax[0] >= bmin[0] && bmax[1] >= bmin[1] && bmax[2] >= bmin[2]
        && (bmax[0] > bmin[0] || bmax[1] > bmin[1] || bmax[2] > bmin[2]);
}

//opencode: reposition orbit camera to frame a model's bounding box
gX_I0 gX_RendererGFX_Model_FrameCamera(gX_RendererGFX *gfx, gX_RendererGFX_Model *model) {
    (void)gfx;
    if (!model || !model->aabbValid) return;
    gX_F32 extentX = (model->aabbMax[0] - model->aabbMin[0]) * model->params.scale.x;
    gX_F32 extentY = (model->aabbMax[1] - model->aabbMin[1]) * model->params.scale.y;
    gX_F32 extentZ = (model->aabbMax[2] - model->aabbMin[2]) * model->params.scale.z;
    gX_F32 maxExtent = fmaxf(fmaxf(extentX, extentY), extentZ);
    gX_F32 dist = maxExtent * 0.5f / tanf(camera.camera3D.fovy * 0.5f * gX_DEG2RAD) * 1.5f;
    if (dist < 3.0f) dist = 3.0f;
    if (dist > 5000.0f) dist = 5000.0f;
    //opencode: FrameCamera was overriding orbit params on every model load,
    //   causing the camera to jump between frames. Disabled for now — the
    //   scene init already sets a fixed camera position.
    //scene.gfxdebug.orbitTarget = center;
    //scene.gfxdebug.orbitDistance = dist;
    //gX_TraceLog(gX_LOG_INFO, "FRAME: target=(%.1f,%.1f,%.1f) distance=%.1f extent=%.1f",
    //    center.x, center.y, center.z, dist, maxExtent);
}

//ai: mesh-bound ownership is local to a model and never survives a reload.
static gX_I0 gfx_model_mesh_bounds_clear(gX_RendererGFX_Model *Model)
{
    free(Model->meshBounds);
    Model->meshBounds = NULL;
    Model->meshBoundsOwner = NULL;
    Model->meshBoundsCount = 0;
}

//ai: bounds are allocated only when culling is used; allocation failure leaves all meshes visible.
static gX_I0 gfx_model_mesh_bounds_ensure(gX_RendererGFX_Model *Model)
{
    if (Model->meshBounds && Model->meshBoundsOwner == Model->model.meshes
        && Model->meshBoundsCount == Model->model.meshCount) return;
    gfx_model_mesh_bounds_clear(Model);
    if (!Model->model.meshes || Model->model.meshCount <= 0) return;
    Model->meshBounds = calloc((size_t)Model->model.meshCount, 6 * sizeof(gX_F32));
    if (!Model->meshBounds)
    {
        gX_TraceLog(gX_LOG_WARNING, "Mesh bounds allocation failed; drawing all meshes");
        return;
    }
    Model->meshBoundsOwner = Model->model.meshes;
    Model->meshBoundsCount = Model->model.meshCount;
    for (gX_I32 Index = 0; Index < Model->meshBoundsCount; Index++)
        gfx_mesh_bounds_build(&Model->model.meshes[Index], Model->meshBounds + Index * 6);
}

//[ai: reason="model identity is stable across load/reload for derived light ownership"]
static gX_U32 s_nextModelUid = 0;

//ai: zero-default label offset preserves legacy model-anchored placement.
gX_I32 gX_RendererGFX_Model_Init(gX_RendererGFX_Model *model, const gX_I8 *path) {
    //ai: GX-I175 — owned texture lists must start empty for generated models.
    model->model = (gX_Model){0};
    s_nextModelUid++;
    if (s_nextModelUid == 0) s_nextModelUid = 1;
    model->uid = s_nextModelUid;
    model->loadedPath[0] = '\0';
    model->meshBounds = NULL;
    model->meshBoundsOwner = NULL;
    model->meshBoundsCount = 0;
    model->decodedTextureIDs = NULL;
    model->decodedTextureCount = 0;
    model->loaded = false;
    model->asyncLoading = false;
    model->asyncRequest = 0;
    model->loadAsap = true;
    model->autoScale = false;
    
    model->useTextures = true;
    model->materialFilter = -1;
    for (int i = 0; i < gX_GFX_MODEL_TEXTURE_SLOTS; i++) {
        model->textureID[i] = -1;
        model->texturePurpose[i] = -1;
    }

    //opencode: occlusion query state — lazy-created GL query on first check
    model->occlusionQueryId = 0;
    model->lastVisible = 1;
    model->frustumVisible = 1;
    model->occlusionVisible = 1;
    model->queryIssued = 0;
    model->queryActive = 0;
    
    strcpy(model->path,path);
    
    model->params.pos = (gX_F32v3){0.0f,0.0f,0.0f};
    model->params.scale = (gX_F32v3){1.0f, 1.0f, 1.0f};
    model->params.rotation = (gX_F32v3){0.0f,0.0f,0.0f};
    //opencode: motion path defaults match the light orbit contract (disabled).
    model->params.orbitEnabled = 0;
    model->params.orbitPaused = 0;
    model->params.orbitLoop = 1;
    model->params.orbitPlane = 1;
    model->params.orbitCenter = model->params.pos;
    model->params.orbitRadius = 2.0f;
    model->params.orbitSpeed = 45.0f;
    model->params.orbitPhase = 0.0f;
    model->params.orbitElapsed = 0.0;
    //opencode: waypoint paths start empty; circle mode is the default.
    model->params.pathMode = 0;
    model->params.pathWaypointCount = 0;
    model->params.pathPingPong = 0;
    model->params.pathSmooth = 0;
    memset(model->params.pathWaypoints, 0, sizeof(model->params.pathWaypoints));
    //ai: zero both tangent arrays for reused model slots; omitted default
    //    arrays rely on the same initialized state.
    memset(model->params.pathTangents, 0, sizeof(model->params.pathTangents));
    //opencode: in-handles mirror the out side until authored independently.
    model->params.pathHandlesIndependent = 0;
    memset(model->params.pathTangentsIn, 0,
        sizeof(model->params.pathTangentsIn));
    //opencode: clip playback starts disabled (-1 = no clip); playing a clip is
    //   an explicit authoring action.
    model->params.animClip = -1;
    model->params.animTime = 0.0;
    model->params.animPlaying = 0;
    model->params.animLoop = 1;
    model->params.animSpeed = 1.0f;
    //opencode: trim range starts as the full clip (end <= 0 = clip end).
    model->params.animStart = 0.0f;
    model->params.animEnd = -1.0f;
    //opencode: no secondary clip until authored (-1) and no blend weight.
    model->params.animClip2 = -1;
    model->params.animBlend = 0.0f;
    model->params.poseOverrideCount = 0;
    memset(model->params.poseOverrides, 0, sizeof(model->params.poseOverrides));
    //opencode: default to Phong (legacy) for backward compat with existing presets
    model->params.usePBR = false;
    //ai: GX-I126 — absent authored model keeps the legacy resolver.
    model->params.lightingModel = gX_LIGHTING_MODEL_UNSET;
    model->lightingModelWarned = false;
    //ai: GX-I112 C1 is opt-in; legacy imports keep their raw-code samples.
    model->params.gltfColorDecode = false;
    model->params.glbEnvironmentSun = false;
#ifndef GX_LEAN_RELEASE
    memset(model->glbSuppressedLights, 0xFF,
        sizeof(model->glbSuppressedLights));
#endif
    //ai: per-model surface controls stay off for legacy presets.
    model->params.doubleSided = false;
    model->params.flipNormals = false;
    //opencode: M6 - quality snapshot starts empty (nothing forced yet)
    model->qualitySaved = false;
    model->savedUsePBR = false;
    model->savedParallaxMode = 2;

    model->params.shininess = gX_GFX_SHININESS_DEFAULT;
    
    model->params.albedo = gX_GFX_ALBEDO_DEFAULT;
    model->params.albedoTint = (gX_Color){255, 255, 255, 255};
    model->params.albedoTintTop = (gX_Color){255, 255, 255, 255};
    model->params.useTopTint = 0;
    model->params.hasAlbedoMap = true;
    model->params.albedoMapFactor = 1.0f;
    model->params.albedoMapScale = (gX_F32v2){1.0f,1.0f};
    model->params.albedoMapOffset = (gX_F32v2){0.0f,0.0f};
    
    model->params.metalness = gX_GFX_METALNESS_DEFAULT;
    model->params.hasMetalnessMap = true;
    model->params.metalnessMapFactor = 1.0f;
    model->params.metalnessMapScale = (gX_F32v2){1.0f,1.0f};
    model->params.metalnessMapOffset = (gX_F32v2){0.0f,0.0f};
    
    model->params.hasNormalMap = true;
    model->params.normalMapFactor = 1.0f;
    model->params.normalMapScale = (gX_F32v2){gX_GFX_MAP_SCALE_DEFAULT, gX_GFX_MAP_SCALE_DEFAULT};
    model->params.normalMapOffset = (gX_F32v2){0.0f,0.0f};
    
    model->params.hasHeightMap = true;
    model->params.heightMapFactor = gX_GFX_HEIGHT_FACTOR_DEFAULT;
    model->params.heightMapScale = (gX_F32v2){gX_GFX_MAP_SCALE_DEFAULT, gX_GFX_MAP_SCALE_DEFAULT};
    model->params.heightMapOffset = (gX_F32v2){0.0f,0.0f};
    model->params.parallaxMode = gX_GFX_PARALLAX_MODE_DEF;

    model->params.hasDetailNormalMap = false;
    model->params.injectedDetailNormalMapID = -1;
    model->params.detailNormalMapFactor = 1.0f;
    model->params.detailNormalMix = 1.0f;
    model->params.detailNormalMapScale = (gX_F32v2){1.0f,1.0f};
    model->params.detailNormalMapOffset = (gX_F32v2){0.0f,0.0f};
    model->params.hasDetailHeightMap = false;
    model->params.injectedDetailHeightMapID = -1;
    model->params.detailHeightMapFactor = 1.0f;
    model->params.detailHeightMapScale = (gX_F32v2){1.0f,1.0f};
    model->params.detailHeightMapOffset = (gX_F32v2){0.0f,0.0f};

    model->params.enableReflections = false;
    model->params.balancedReflection = false;
    //ai: runtime mirror-view ownership is not serialized; a preset load must
    //    not inherit the previous scene's fill-only source flag.
    model->params.reflectionSource = false;
    //opencode: keep existing SSR coverage unless a model opts out explicitly.
    model->params.receiveSSR = true;
    model->params.planarReflection = false;
    model->params.planarReflectionStrength = 1.0f;
    model->params.excludeFromPlanarCapture = false;
    model->params.reflectionPlaneFollowsModel = false;
    model->params.nonPlanarReflection = false;
    model->params.mirrorPair = 0;
    model->params.waveAmplitude = 0.0f;
    model->params.reflectionPlaneHeight = gX_GFX_REFLECTION_PLANE_HEIGHT;
    model->params.reflectionNormal = (gX_F32v3){0.0f, 1.0f, 0.0f}; //opencode: default horizontal floor
    model->params.hasEmissiveMap = true;
    model->params.emissiveFactor = gX_GFX_EMISSIVE_FACTOR_DEF;
    model->params.emissiveColor = (gX_Color){0,0,0,255};
    model->params.emissiveMaterial[0] = '\0';
    model->params.emissiveFromFile = 0;
    model->params.emissiveMeshActive = 0;
    model->params.materialSurfaceActive = 0;
    model->params.materialAlbedoMapActive = 0;
    model->params.materialEmissiveMapActive = 0;
    model->params.materialOverrideCount = 0;
    model->params.emissiveMapScale = (gX_F32v2){1.0f, 1.0f};
    model->params.emissiveMapOffset = (gX_F32v2){0.0f, 0.0f};
    model->params.emissiveMapFactor = 1.0f;
    model->params.enableAlphaTest = false;
    model->params.alphaCutoff = gX_GFX_ALPHA_CUTOFF_DEFAULT;
    model->params.enableBlending = false;
    model->params.blendOpacity = gX_GFX_BLEND_OPACITY_DEFAULT;
    //opencode: specular color default (white — neutral)
    model->params.specularColor = (gX_F32v3){1.0f, 1.0f, 1.0f};

    //opencode: 3D text defaults
    model->params.textVisible = false;
    model->params.textBillboard = true;
    model->params.textString[0] = '\0';
    model->params.textFontSize = gX_GFX_TEXT_FONT_SIZE_DEF;
    model->params.textSpacing = 1.0f;
    model->params.textFontPath[0] = '\0';
    model->params.textOffset = (gX_F32v3){0.0f, 0.0f, 0.0f};
    model->params.textAnchorTop = false;
    model->params.textGap = 0.1f;
    model->params.textWorldSize = (gX_F32v2){2.0f, 0.5f};
    model->params.textFit = false;
    model->params.textColor = gX_WHITE;
    model->params.textShadowColor = (gX_Color){0,0,0,0};
    //ai: a color/opacity edit no longer needs a hidden pixel offset edit to
    //    make the shadow visible; explicit zero still disables it.
    model->params.textShadowPixels = 1.0f;
    model->textFont = (gX_Font){0};
    model->textFontLoaded = 0;
    model->textFontPathLoaded[0] = '\0';

    model->params.hasGlossMap = false;
    model->params.glossMapFactor = gX_GFX_GLOSS_FACTOR_DEF;
    model->params.glossMapID = -1; //opencode: disabled by default
    model->params.injectedNormalMapID = -1; //opencode: disabled by default
    model->params.refractiveIndex = gX_GFX_REFRACTIVE_INDEX_DEF;
    model->params.enableRefraction = false;
    model->params.colorTransmission = false;
    model->params.transmissionTintStrength = 1.0f;

    //opencode: PBR defaults
    model->params.roughness = gX_GFX_ROUGHNESS_DEFAULT;
    model->params.hasRoughnessMap = true;
    model->params.roughnessMapFactor = 1.0f;
    model->params.roughnessMapScale = (gX_F32v2){1.0f, 1.0f};
    model->params.roughnessMapOffset = (gX_F32v2){0.0f, 0.0f};
    model->params.ao = gX_GFX_AO_DEFAULT;
    model->params.hasAoMap = true;
    model->params.aoMapFactor = 1.0f;
    model->params.aoMapScale = (gX_F32v2){1.0f, 1.0f};
    model->params.aoMapOffset = (gX_F32v2){0.0f, 0.0f};

    //opencode: static lightmap defaults are inert until a preset opts in.
    model->params.hasLightmap = false;
    model->params.lightmapID = -1;
    model->params.lightmapStrength = 1.0f;
    model->params.lightmapScale = (gX_F32v2){1.0f, 1.0f};
    model->params.lightmapOffset = (gX_F32v2){0.0f, 0.0f};

    //opencode: GLB post-parse results — cleared until extracted
    model->params.hasWater = false;
    model->params.waterScrollU = 0.0f;
    model->params.waterScrollV = 0.0f;
    model->params.instanceCount = 0;
    model->lightStartIdx = -1;
    model->lightCount = 0;
    model->glbData = 0;
    
    return 0;
}

//opencode: simple file size check (stat) — warn on large files that may softlock raylib
static gX_I64 localFileSize(const gX_I8 *path) {
    struct stat st;
    if (stat(path, &st) != 0) return -1;
    return (gX_I64)st.st_size;
}

//ai: GX-I175 — the async threshold must use the file the loader will actually
//    open, including the external override and guest-root fallback.
gX_I64 gX_RendererGFX_Model_FileSize(const gX_I8 *path) {
    if (!path || !path[0]) return -1;
    gX_I8 resolved[1024];
    gX_I32 overrideResult = gX_Path_ResolveOverride("model", path, resolved,
        sizeof(resolved));
    if (overrideResult < 0) return -1;
    if (overrideResult > 0) return localFileSize(resolved);
    gX_I64 size = localFileSize(path);
    if (size >= 0) return size;
    const gX_I8 *guest = gX_Path_GuestFallback("model", path);
    if (guest) return localFileSize(guest);
    return -1;
}

//opencode: per-face grass-block split — injects vertex colors into
//   colorless meshes when params.useTopTint is set: +Y-normal verts take
//   albedoTintTop, the rest take albedoTint (absolute 0-255; the draw
//   path uploads a white base for these models so nothing double-tints).
//   Local normals make it rotation-proof (scene cubes are rotated).
//   GX_TINT=0 skips injection (kill hook collapses to uniform white).
//   Meshes with file vertex colors are never touched. The color VBO is
//   created when the mesh is already GPU-resident (raylib uploads at
//   G_Model_Load); not-yet-uploaded meshes ride the normal upload path.
//ai: GX-I108 — resolve the exact candidate the wrapper will open, including
//    the external override and guest fallback. Confinement must run on this
//    path, not the authored spelling.
static gX_I1 gfx_model_resolve_load_path(const gX_I8 *path, gX_I8 *out,
    gX_U32 size) {
    gX_I8 resolved[1024];
    gX_I32 overrideResult = gX_Path_ResolveOverride("model", path, resolved,
        sizeof(resolved));
    if (overrideResult < 0) return 0;
    const gX_I8 *chosen = path;
    if (overrideResult > 0) {
        chosen = resolved;
    } else if (localFileSize(path) < 0) {
        const gX_I8 *guest = gX_Path_GuestFallback("model", path);
        if (guest) chosen = guest;
    }
    snprintf((char *)out, size, "%s", (const char *)chosen);
    return 1;
}

static gX_I0 Model_InjectTopTint(gX_RendererGFX_Model *model)
{
    if (!model->params.useTopTint) return;
    {
        const gX_I8 *hook = getenv("GX_TINT");
        if (hook && hook[0] == '0') return;
    }
    for (gX_U32 mi = 0; mi < (gX_U32)model->model.meshCount; mi++)
    {
        gX_Mesh *mesh = &model->model.meshes[mi];
        gX_U32 vc;
        gX_U8 *cols;
        if (mesh->vertices == NULL || mesh->normals == NULL) continue;
        if (mesh->vertexCount < 1) continue;
        vc = (gX_U32)mesh->vertexCount;
        //ai: an explicit top-tint override replaces authored vertex colors;
        //    disabling it reloads the model and restores the file colors.
        cols = mesh->colors;
        if (cols == NULL) {
            cols = (gX_U8*)malloc((size_t)vc * 4);
            if (!cols) continue;
            mesh->colors = cols;
        }
        for (gX_U32 v = 0; v < vc; v++)
        {
            gX_Color c;
            if (mesh->normals[v * 3 + 1] > 0.5f) c = model->params.albedoTintTop;
            else c = model->params.albedoTint;
            cols[v * 4 + 0] = c.r;
            cols[v * 4 + 1] = c.g;
            cols[v * 4 + 2] = c.b;
            cols[v * 4 + 3] = 255;
        }
        if (mesh->vaoId > 0 && mesh->vboId != NULL)
        {
            if (mesh->vboId[3] == 0)
            {
                gX_RHI_VAO_Bind(mesh->vaoId);
                mesh->vboId[3] = gX_RHI_Buffer_Create("mesh_color");
                gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, mesh->vboId[3]);
                gX_RHI_Buffer_Data(gX_RHI_ARRAY_BUFFER, (gX_U32)(vc * 4 * sizeof(gX_U8)),
                    mesh->colors, gX_RHI_STATIC_DRAW);
                gX_RHI_Attrib_Pointer(3, 4, gX_RHI_UNSIGNED_BYTE, 1, 0, NULL);
                gX_RHI_Attrib_Enable(3);
                gX_RHI_VAO_Bind(0);
                gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, 0);
            }
            else
            {
                gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, mesh->vboId[3]);
                gX_RHI_Buffer_Data(gX_RHI_ARRAY_BUFFER, (gX_U32)(vc * 4 * sizeof(gX_U8)),
                    mesh->colors, gX_RHI_STATIC_DRAW);
                gX_RHI_Buffer_Bind(gX_RHI_ARRAY_BUFFER, 0);
            }
        }
    }
    return;
}

//ai: many imported meshes (and the original teapot export) carry no
//   TEXCOORD_0. A normal/albedo map then samples one texel and looks inert.
//   Generate a deterministic spherical fallback parameterization at load;
//   authored UVs always win, and topology/positions/normals are untouched.
static gX_I1 gfx_model_force_no_albedo(void)
{
    static gX_I1 checked = 0;
    static gX_I1 forced = 0;
    if (!checked) {
        const gX_I8 *hook = getenv("GX_T_NO_ALBEDO_MAP");
        forced = (hook && hook[0] && hook[0] != '0') ? 1 : 0;
        checked = 1;
    }
    return forced;
}

static gX_I1 gfx_model_path_is_gltf(const gX_I8 *path)
{
    if (!path) return 0;
    const gX_I8 *extension = strrchr(path, '.');
    if (!extension) return 0;
    return strcasecmp(extension, ".glb") == 0
        || strcasecmp(extension, ".gltf") == 0;
}

static gX_I1 gfx_model_texture_referenced(
    const gX_RendererGFX_Model *model, gX_U32 textureID)
{
    if (!model || !model->model.materials) return 0;
    for (gX_I32 mi = 0; mi < model->model.materialCount; mi++) {
        const gX_Material *material = &model->model.materials[mi];
        if (!material->maps) continue;
        for (gX_I32 mapIndex = 0;
             mapIndex <= gX_MATERIAL_MAP_BRDF; mapIndex++) {
            if (material->maps[mapIndex].texture.id == textureID)
                return 1;
        }
    }
    return 0;
}

static gX_I0 gfx_model_decode_gltf_color_maps(gX_RendererGFX_Model *model)
{
    if (!model || !model->model.materials
        || model->model.materialCount <= 0) return;
    gX_I32 capacity = model->model.materialCount * 2;
    if (capacity <= 0) return;
    gX_U32 *sourceIDs = (gX_U32*)calloc((size_t)capacity, sizeof(gX_U32));
    gX_Texture *decoded = (gX_Texture*)calloc((size_t)capacity,
        sizeof(gX_Texture));
    if (!sourceIDs || !decoded) {
        free(sourceIDs);
        free(decoded);
        return;
    }
    gX_U32 defaultTexture = gX_RHI_Tex_GetDefault();
    gX_U32 sourceCount = 0;
    gX_U32 decodedMaps = 0;
    gX_U32 skipped = 0;
    for (gX_I32 mi = 0; mi < model->model.materialCount; mi++) {
        gX_Material *material = &model->model.materials[mi];
        if (!material->maps) continue;
        for (gX_I32 mapIndex = 0;
             mapIndex <= gX_MATERIAL_MAP_BRDF; mapIndex++) {
            if (!gX_RendererGFX_Texture_MapUsesColorDecode(mapIndex))
                continue;
            gX_Texture source = material->maps[mapIndex].texture;
            if (source.id == 0 || source.id == defaultTexture) continue;
            gX_I32 cacheIndex = -1;
            for (gX_U32 si = 0; si < sourceCount; si++) {
                if (sourceIDs[si] == source.id) {
                    cacheIndex = (gX_I32)si;
                    break;
                }
            }
            if (cacheIndex < 0) {
                if (sourceCount >= (gX_U32)capacity) {
                    skipped++;
                    continue;
                }
                cacheIndex = (gX_I32)sourceCount;
                sourceIDs[sourceCount] = source.id;
                decoded[sourceCount] = gX_RendererGFX_Texture_DecodeSRGB(
                    source, "gltf_color");
                sourceCount++;
                if (decoded[cacheIndex].id == 0) {
                    skipped++;
                    continue;
                }
            }
            if (decoded[cacheIndex].id == 0) {
                skipped++;
                continue;
            }
            material->maps[mapIndex].texture = decoded[cacheIndex];
            decodedMaps++;
            gX_TraceLog_GFX(gX_LOG_INFO,
                "GLTF_COLOR_DECODE: map=%s src=%u dst=%u",
                gX_MaterialMapIndex_String(mapIndex), source.id,
                decoded[cacheIndex].id);
        }
    }
    for (gX_U32 si = 0; si < sourceCount; si++) {
        if (!gfx_model_texture_referenced(model, sourceIDs[si])) {
            gX_Texture original = {0};
            original.id = sourceIDs[si];
            gX_Texture_Unload(original);
        }
    }
    gX_U32 decodedUnique = 0;
    for (gX_U32 si = 0; si < sourceCount; si++)
        if (decoded[si].id > 0) decodedUnique++;
    if (decodedUnique > 0) {
        model->decodedTextureIDs = (gX_U32*)malloc(
            (size_t)decodedUnique * sizeof(gX_U32));
        if (model->decodedTextureIDs) {
            gX_U32 writeIndex = 0;
            for (gX_U32 si = 0; si < sourceCount; si++) {
                if (decoded[si].id > 0)
                    model->decodedTextureIDs[writeIndex++] = decoded[si].id;
            }
            model->decodedTextureCount = (gX_I32)decodedUnique;
        }
    }
    if (decodedMaps > 0 || skipped > 0) {
        gX_TraceLog_GFX(gX_LOG_INFO,
            "GLTF_COLOR_DECODE: maps=%u textures=%u skipped=%u path=%s",
            decodedMaps, sourceCount, skipped, model->path);
    }
    free(sourceIDs);
    free(decoded);
}

//ai: GX-I175 — normalize a deferred guest model after its AABB is known.
static gX_I0 gfx_model_apply_auto_scale(gX_RendererGFX_Model *model) {
    gX_F32 maxAbs = 0.0f;
    if (!model || !model->autoScale || model->model.meshCount <= 0)
        return;
    for (gX_I32 mi = 0; mi < model->model.meshCount; mi++) {
        gX_Mesh *mesh = &model->model.meshes[mi];
        for (gX_I32 vi = 0; vi < mesh->vertexCount; vi++) {
            gX_F32 x = fabsf(mesh->vertices[vi * 3 + 0]);
            gX_F32 y = fabsf(mesh->vertices[vi * 3 + 1]);
            gX_F32 z = fabsf(mesh->vertices[vi * 3 + 2]);
            if (x > maxAbs) maxAbs = x;
            if (y > maxAbs) maxAbs = y;
            if (z > maxAbs) maxAbs = z;
        }
    }
    if (maxAbs > 0.0001f) {
        gX_F32 scale = 1.2f / maxAbs;
        model->params.scale = (gX_F32v3){scale, scale, scale};
        if (getenv("GX_T_MODEL_ASYNC_SCALE_TRACE"))
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "MODEL_ASYNC_SCALE: path=%s max=%.4f scale=%.4f",
                model->path, maxAbs, scale);
    }
    model->autoScale = false;
}

//ai: GX-I243 — indexed meshes gate tangent generation on triangleCount, not
//    triangle-soup vertexCount divisibility.
static gX_I1 gfx_model_mesh_needs_tangents(const gX_Mesh *mesh)
{
    if (!mesh || mesh->tangents != NULL || mesh->texcoords == NULL
        || mesh->vertices == NULL || mesh->normals == NULL
        || mesh->vertexCount < 3) return 0;
    if (mesh->indices != NULL) return mesh->triangleCount > 0;
    return (mesh->vertexCount % 3) == 0;
}

//ai: GX-I175 — large meshes skip normal generation; never leave NaNs.
//ai: GX-I175 — one normal/tangent preparation path for sync and async OBJ.
static gX_I0 gfx_model_prepare_meshes(gX_RendererGFX_Model *model) {
    gX_I32 generatedNormals = gX_Model_PrepareAttributes(&model->model,
        model->path);
    gX_I32 generatedTangents = 0;
    for (gX_U32 mi = 0; mi < (gX_U32)model->model.meshCount; mi++) {
        gX_Mesh *mesh = &model->model.meshes[mi];
        gX_U32 vc = (gX_U32)mesh->vertexCount;
        gX_I1 skipTangents = 0;
        if (vc > gX_GFX_VERTEX_TANGENT_LIMIT) {
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "Mesh %u has %u vertices — skipping tangent gen (too large)",
                mi, vc);
            skipTangents = 1;
        }
        if (!skipTangents && gfx_model_mesh_needs_tangents(mesh)) {
            gX_Mesh_GenTangents(mesh);
            gX_Model_RefreshAttribute(mesh, 4, 4, mesh->tangents);
            generatedTangents++;
        }
    }
    if (getenv("GX_T_MODEL_PREP_TRACE"))
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "MODEL_PREP: normals=%d tangents=%d path=%s", generatedNormals,
            generatedTangents, model->path);
}

gX_I32 gX_RendererGFX_Model_Load(gX_RendererGFX_Model *model, gX_RendererGFX *gfx) {
    gfx_model_mesh_bounds_clear(model);
    if (model->asyncRequest != 0) {
        gX_Model_AsyncLoadCancel(model->asyncRequest);
        model->asyncRequest = 0;
        model->asyncLoading = false;
    }
    //opencode: warn on large model files (>5 MB) that may cause raylib to softlock
    gX_I64 fileSize = gX_RendererGFX_Model_FileSize(model->path);
    if (fileSize > gX_GFX_MODEL_SIZE_WARN) {
        gX_TraceLog_GFX(gX_LOG_WARNING, "Loading large model (%lld MB): %s — raylib may hang for several seconds",
            (long long)(fileSize / (1024 * 1024)), model->path);
    }

    //opencode: for large .obj files, use async threaded parser to avoid blocking the main thread
    gX_I1 isLargeObj = gX_Model_PathIsObj(model->path)
        && fileSize > gX_GFX_MODEL_SIZE_WARN;
    if (isLargeObj) {
        gX_U32 request = gX_Model_AsyncLoadStart(model->path);
        if (request != 0) {
            model->asyncRequest = request;
            model->asyncLoading = true;
            gX_TraceLog_GFX(gX_LOG_INFO, "Model async parse started: %s (%lld MB)", model->path, (long long)(fileSize / (1024 * 1024)));
            return 0; // model not loaded yet — Update will check async progress
        }
        model->asyncRequest = 0;
        model->asyncLoading = false;
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "Model async admission failed, falling back to sync: %s",
            model->path);
    }

    gX_I8 loadPath[1024];
    if (!gfx_model_resolve_load_path(model->path, loadPath, sizeof(loadPath))) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "Model rejected: unsafe asset path: %s", model->path);
        return -1;
    }
    if (gfx_model_path_is_gltf(loadPath)
        && !gX_RendererGFX_GLB_ValidateImageConfinement(loadPath)) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "Model rejected: external asset escapes model directory: %s",
            loadPath);
        return -1;
    }
    const gX_I8 *guestPath = gX_Path_GuestFallback("model", loadPath);
    if (guestPath && strcmp((const char *)guestPath, (const char *)loadPath) != 0
        && gfx_model_path_is_gltf(guestPath)
        && !gX_RendererGFX_GLB_ValidateImageConfinement(guestPath)) {
        gX_TraceLog_GFX(gX_LOG_ERROR,
            "Model rejected: guest asset escapes model directory: %s",
            guestPath);
        return -1;
    }
    gX_TraceLog_GFX(gX_LOG_INFO, "Model load: %s (meshes=%d, size=%lld bytes)",
                    model->path, model->model.meshCount, (long long)fileSize);
    gX_F64 loadStart = gX_Time_Get();
    model->model = gX_Model_Load(model->path);
    gX_F64 loadEnd = gX_Time_Get();
    gX_TraceLog_GFX(gX_LOG_INFO, "Model loaded in %.0f ms: %s (meshes=%d vcount=%d)",
                    (loadEnd - loadStart) * 1000.0, model->path,
                    model->model.meshCount,
                    model->model.meshCount > 0 ? model->model.meshes[0].vertexCount : 0);

    //ai: oversized rigs cannot fit one boneMatrices upload. The draw path
    //    falls back to the authored bind pose (see MeshSkinning); use the
    //    same hardware-fitted cap the upload/skinning paths enforce.
    if (model->model.skeleton.boneCount > gfx_model_bone_upload_cap()) {
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "Model rig '%s' has %d bones (cap %d) — rendering bind pose, animation disabled",
            model->path, model->model.skeleton.boneCount,
            gfx_model_bone_upload_cap());
    }

    //opencode: guard against failed load — 0 meshes means file was not found or corrupt
    if (model->model.meshCount == 0) {
        gX_TraceLog_GFX(gX_LOG_WARNING, "Model load FAILED: %s (0 meshes) — removing",
            model->path);
        GX_ERROR_SET(GX_ERR_NOT_FOUND, "model load failed: %s (0 meshes)",
            model->path);
        gX_Model_Unload(model->model);
        model->model = (gX_Model){0};
        return -1;
    }

    //[ai: reason="file-derived passes use the resolved file, not the authored key"]
    snprintf((char *)model->loadedPath, sizeof(model->loadedPath), "%s",
        (const char *)loadPath);

    //ai: GX-I112 C1 — opt-in glTF base/emissive sRGB decode. The data-map
    //    control is role-based: normal/height/ORM/AO slots never enter this path.
    if (model->params.gltfColorDecode && gfx_model_path_is_gltf(model->path))
        gfx_model_decode_gltf_color_maps(model);

    gfx_model_prepare_meshes(model);
    Model_InjectTopTint(model);
    gfx_model_apply_auto_scale(model);
    model->loaded = true;
    
    //opencode: re-upload generated attributes with CPU data.
    for (gX_U32 mi = 0; mi < (gX_U32)model->model.meshCount; mi++) {
        gX_Mesh *mesh = &model->model.meshes[mi];
        gX_Model_RefreshAttribute(mesh, 2, 3, mesh->normals);
        gX_Model_RefreshAttribute(mesh, 4, 4, mesh->tangents);
    }
    
    //opencode: compute AABB from mesh vertices for occlusion culling
    {
        model->aabbValid = false;
        gX_F32 bmin[3] = { 1e30f, 1e30f, 1e30f };
        gX_F32 bmax[3] = { -1e30f, -1e30f, -1e30f };
        for (gX_U32 mi = 0; mi < (gX_U32)model->model.meshCount; mi++)
        {
            gX_Mesh *mesh = &model->model.meshes[mi];
            if (mesh->vertices && mesh->vertexCount > 0)
            {
                for (gX_I32 vi = 0; vi < mesh->vertexCount; vi++)
                {
                    gX_F32 vx = mesh->vertices[vi * 3 + 0];
                    gX_F32 vy = mesh->vertices[vi * 3 + 1];
                    gX_F32 vz = mesh->vertices[vi * 3 + 2];
                    if (vx < bmin[0]) bmin[0] = vx;
                    if (vy < bmin[1]) bmin[1] = vy;
                    if (vz < bmin[2]) bmin[2] = vz;
                    if (vx > bmax[0]) bmax[0] = vx;
                    if (vy > bmax[1]) bmax[1] = vy;
                    if (vz > bmax[2]) bmax[2] = vz;
                }
            }
        }
        if (gfx_aabb_valid(bmin, bmax))
        {
            model->aabbMin[0] = bmin[0]; model->aabbMin[1] = bmin[1]; model->aabbMin[2] = bmin[2];
            model->aabbMax[0] = bmax[0]; model->aabbMax[1] = bmax[1]; model->aabbMax[2] = bmax[2];
            model->aabbValid = true;
        }
    }

    //opencode: M8 - emission-mapped bloom probe. Wires orb.png post-load,
    //   AFTER the auto-detect above (which wipes scene-set hasXxxMap when
    //   no texture is present yet; setup-time assignment would also deref
    //   an empty materials array since content loads deferred). Cube gate
    //   (0.5 scale, not the 8.0 floor slab sharing the path) + id>0
    //   re-entry guard make it one-shot.
    if (getenv("GX_T_EMISSIVEMAP")
        && strstr(model->path, "primitive/cube.glb") != NULL
        && model->params.scale.x < 2.0f
        && model->model.materials != NULL && model->model.materialCount > 0
        && model->model.materials[0].maps[gX_MATERIAL_MAP_EMISSION].texture.id == 0) {
        gX_Texture *orb = gX_Resource_LoadTexture("texture/orb.png");
        if (orb && orb->id > 0) {
            model->model.materials[0].maps[gX_MATERIAL_MAP_EMISSION].texture = *orb;
            model->params.hasEmissiveMap = 1;
        }
    }
    //opencode: force-disable texture map flags for raw GL draw path. The GFX
    //   shader uses explicit per-model texture overrides, not raylib's material map
    //   binding. hasXxxMap flags enable texture sampling in phong_diffuse — if the
    //   sampler is unbound or bound to a placeholder texture, it returns black.
    //   NOTE: only hasGlossMap needs the downward reset here — the material-map
    //   flags were already corrected by the auto-detect above (which re-enables
    //   them for GLB/OBJ embedded textures; previously this block wiped them,
    //   leaving every textured model sampling unbound samplers = flat albedo).
    model->params.hasGlossMap = 0;
    gfx_model_emissive_slot_defaults(model);
    //opencode: re-derive file emissive on (re)load; the loader sets it only
    //   when it forwards a file value (scene-set params keep priority).
    model->params.emissiveFromFile = 0;

    //opencode: post-parse GLB for KHR_lights_punctual lights + material names (water detection)
    gX_RendererGFX_GLB_Extract(model->loadedPath[0]
        ? model->loadedPath : model->path, gfx, model);

    //opencode: authored animation keys persist in a `<model>.anim.json`
    //   sidecar (same convention as the material override sidecar).
    gX_RendererGFX_Animation_SidecarLoad(model);

    //opencode: material override sidecar + effective-material precompute.
    gX_RendererGFX_Model_MaterialOverridesLoad(model);
    gX_RendererGFX_Model_MaterialOverridesResolve(model);
    gfx_model_refresh_map_flags(model);
    gX_RendererGFX_GLB_TerrainMasksLoad(model);
    gX_RendererGFX_Model_MeshEmissiveScan(model);
    
    //opencode: auto-frame camera to show the newly loaded model
    if (model->aabbValid)
        gX_RendererGFX_Model_FrameCamera(gfx, model);
    
    return 0;
}

//[ai: reason="all created GLB lights are removed, not only the first eight"]
gX_I32 gX_RendererGFX_Model_Unload(gX_RendererGFX *gfx, gX_RendererGFX_Model *model) {
    gfx_model_mesh_bounds_clear(model);
    if (model->asyncRequest != 0) {
        gX_Model_AsyncLoadCancel(model->asyncRequest);
        model->asyncRequest = 0;
        model->asyncLoading = false;
    }
    for (gX_I32 Index = 0; Index < model->params.materialOverrideCount; Index++) {
        gX_RendererGFX_MaterialOverride *Override = &model->params.materialOverrides[Index];
        if (Override->terrainAlbedoTexture.id) gX_Texture_Unload(Override->terrainAlbedoTexture);
        if (Override->terrainDetailTexture.id) gX_Texture_Unload(Override->terrainDetailTexture);
        Override->terrainAlbedoTexture = (gX_Texture){0};
        Override->terrainDetailTexture = (gX_Texture){0};
        Override->terrainAlbedoMapID = 0;
        Override->terrainDetailMapID = 0;
    }
    if (model->ownsMesh) {
        //opencode: generated-mesh model — unload the mesh + material memory
        //   directly (gX_Model_Unload on a hand-built model would leak; the
        //   GLB path owns separate memory).
        for (gX_I32 mi = 0; mi < model->model.meshCount; mi++) {
            gX_Mesh_Unload(model->model.meshes[mi]);
        }
        free(model->model.meshes);
        if (model->model.materials) {
            //ai: Material_LoadDefault allocates each map array separately;
            //    the generated-mesh owner branch must release them (M11F-02).
            for (gX_I32 mi = 0; mi < model->model.materialCount; mi++) {
                free(model->model.materials[mi].maps);
                model->model.materials[mi].maps = NULL;
            }
            free(model->model.materials);
        }
        free(model->model.meshMaterial);
        model->model = (gX_Model){0};
    } else {
        gX_Model_Unload(model->model);
        //ai: GX-I175 — a second unload/reload must not free the same model.
        model->model = (gX_Model){0};
    }
    //ai: GX-I112 C1 — raylib owns backend material maps but does not free their
    //    textures; release the decoded color textures this load created.
    for (gX_I32 ti = 0; ti < model->decodedTextureCount; ti++) {
        gX_Texture decoded = {0};
        decoded.id = model->decodedTextureIDs[ti];
        gX_Texture_Unload(decoded);
    }
    free(model->decodedTextureIDs);
    model->decodedTextureIDs = NULL;
    model->decodedTextureCount = 0;
    model->loaded = false;
    if (model->textFontLoaded) {
        gX_Font_Unload(model->textFont);
        model->textFont = (gX_Font){0};
        model->textFontLoaded = 0;
        model->textFontPathLoaded[0] = '\0';
    }
    if (model->occlusionQueryId > 0) {
        gX_RHI_Query_Delete(model->occlusionQueryId);
        model->occlusionQueryId = 0;
    }
    model->queryIssued = 0;
    model->queryActive = 0;
    model->lastVisible = 1;
    model->frustumVisible = 1;
    model->occlusionVisible = 1;
    //opencode: free GLB post-parse data + remove GLB-created lights (heap + shadow
    //   FBOs) — previously lights leaked on model removal/reload
    if (model->glbData) {
#ifndef GX_LEAN_RELEASE
        if (model->glbData->sunApplied
            && gfx->sun.ownerUid == model->uid) {
            gfx->sun.dir = model->glbData->savedSunDir;
            gfx->sun.color = model->glbData->savedSunColor;
            gfx->sun.diffuseTint = model->glbData->savedSunDiffuseTint;
            gfx->sun.specularTint = model->glbData->savedSunSpecularTint;
            gfx->sun.brightness = model->glbData->savedSunBrightness;
            gfx->sun.ownerUid = model->glbData->savedSunOwnerUid;
            gX_TraceLog(gX_LOG_INFO,
                "GLB: restored scene sun for %s",
                model->loadedPath[0] ? model->loadedPath : model->path);
        }
#endif
        gX_I32 Removed = 0;
        gX_I32 Kept = 0;
        for (gX_I32 li = 0; li < model->glbData->lightCount; li++) {
            gX_I32 idx = model->glbData->lightIndices[li];
            if (idx < 0 || (gX_U32)idx >= gfx->lights.amount
                || !gfx->lights.meta[idx].USED) continue;
            gX_RendererGFX_Light *light =
                gX_Heap_SeekPtr_Index(&gfx->lights, (gX_U32)idx);
            if (!light) continue;
            if (light->ownerUid != model->uid) {
                Kept++;
                continue;
            }
            if (gX_RendererGFX_Light_Remove(gfx, (gX_U32)idx) == 0)
                Removed++;
        }
        if (model->glbData->lightCount > 0)
            gX_TraceLog(gX_LOG_INFO,
                "GLB: unloaded %d lights for %s (kept %d foreign)",
                Removed, model->loadedPath[0] ? model->loadedPath : model->path,
                Kept);
        gX_RendererGFX_GLB_Free(model->glbData);
        model->glbData = 0;
    }
    model->lightStartIdx = -1;
    model->lightCount = 0;
    model->loadedPath[0] = '\0';
    return 0;
}

//opencode: waypoint helpers for the model polyline path.
static gX_I0 gfx_model_waypoint_path_update(
    gX_RendererGFX_Model_Parameters *params, gX_F64 deltaTime) {
    gX_MotionPath_Waypoint_Update(params->pathWaypoints, params->pathTangents,
        params->pathTangentsIn, params->pathHandlesIndependent,
        &params->pathWaypointCount, gX_GFX_MODEL_WAYPOINTS, params->orbitLoop,
        params->pathPingPong, params->pathSmooth, params->pathBezier,
        params->orbitSpeed, deltaTime, &params->orbitElapsed,
        &params->orbitPaused, &params->pos);
}

//opencode: evaluate a model's motion path in world space with a bounded frame
//   delta so window stalls do not teleport the model around it. Circle and
//   waypoint modes share the authored playback state; the path is
//   preset-persisted.
gX_I0 gX_RendererGFX_Model_Orbit_Update(gX_RendererGFX_Model *model,
    gX_F64 deltaTime) {
    if (!model || !model->params.orbitEnabled) return;
    gX_RendererGFX_Model_Parameters *params = &model->params;
    if (params->pathMode == 1 && params->pathWaypointCount >= 2) {
        gfx_model_waypoint_path_update(params, deltaTime);
    } else {
        if (!isfinite(params->orbitElapsed) || params->orbitElapsed < 0.0)
            params->orbitElapsed = 0.0;
        if (!params->orbitPaused && isfinite(deltaTime) && deltaTime > 0.0) {
            if (deltaTime > 0.25) deltaTime = 0.25;
            params->orbitElapsed += deltaTime;
        }
        gX_F64 speed = isfinite(params->orbitSpeed) ? params->orbitSpeed : 0.0;
        if (!params->orbitLoop && !params->orbitPaused && fabs(speed) > 0.000001) {
            gX_F64 duration = 360.0 / fabs(speed);
            if (params->orbitElapsed >= duration) {
                params->orbitElapsed = duration;
                params->orbitPaused = 1;
            }
        }
        gX_F64 phase = isfinite(params->orbitPhase) ? params->orbitPhase : 0.0;
        gX_F64 angle = fmod(phase + params->orbitElapsed * speed, 360.0);
        if (angle < 0.0) angle += 360.0;
        gX_F32 radians = (gX_F32)angle * gX_DEG2RAD;
        gX_F32 radius = isfinite(params->orbitRadius) && params->orbitRadius > 0.0f
            ? params->orbitRadius : 0.0f;
        gX_F32 x = cosf(radians) * radius;
        gX_F32 y = sinf(radians) * radius;
        switch (params->orbitPlane) {
            case 0:
                params->pos = (gX_F32v3){params->orbitCenter.x + x,
                    params->orbitCenter.y + y, params->orbitCenter.z};
                break;
            case 2:
                params->pos = (gX_F32v3){params->orbitCenter.x,
                    params->orbitCenter.y + x, params->orbitCenter.z + y};
                break;
            default:
                params->pos = (gX_F32v3){params->orbitCenter.x + x,
                    params->orbitCenter.y, params->orbitCenter.z + y};
                break;
        }
    }
    //opencode: cache the trace hook — this runs per orbiting model per frame.
    static gX_I1 s_motionTraceChecked = 0;
    static gX_I1 s_motionTrace = 0;
    if (!s_motionTraceChecked) {
        const gX_I8 *trace = getenv("GX_MOTION_TRACE");
        s_motionTrace = (trace && trace[0] && trace[0] != '0') ? 1 : 0;
        s_motionTraceChecked = 1;
    }
    if (s_motionTrace) {
        gX_TraceLog(gX_LOG_INFO,
            "GFX_MOTION: kind=model pos=(%.3f,%.3f,%.3f) elapsed=%.3f paused=%d",
            params->pos.x, params->pos.y, params->pos.z,
            params->orbitElapsed, params->orbitPaused);
    }
}

//ai: GLB material maps are backend-owned, not heap textures. Apply the same
//   global filter policy to their 2D maps so embedded normal/albedo maps do
//   not silently stay at the loader's point filter.
static gX_I0 gfx_model_apply_material_filter(gX_RendererGFX_Model *model,
    gX_I32 filter)
{
    if (!model || !model->loaded || !model->model.materials) return;
    for (gX_I32 mi = 0; mi < model->model.materialCount; mi++) {
        for (gX_I32 mapIndex = 0; mapIndex < gX_MATERIAL_MAP_CUBEMAP; mapIndex++) {
            gX_Texture texture = model->model.materials[mi].maps[mapIndex].texture;
            if (texture.id > 0)
                gX_Texture_SetFilter(texture, filter);
        }
    }
    model->materialFilter = filter;
}

gX_I0 gX_RendererGFX_Model_Update(gX_RendererGFX_Model *model, gX_RendererGFX *gfx) {
    if (model->loadAsap && maindata.backendLoaded && !(model->loaded)) {
        //opencode: check if async OBJ load has completed
        if (model->asyncLoading) {
            if (gX_Model_AsyncLoadIsDone(model->asyncRequest)) {
                model->model = gX_Model_AsyncLoadFinish(model->asyncRequest);
                model->asyncRequest = 0;
                model->asyncLoading = false;
                if (model->model.meshCount > 0) {
    model->loaded = true;
                    gX_TraceLog_GFX(gX_LOG_INFO, "Model async load completed: %s (%d meshes)", model->path, model->model.meshCount);
                    //opencode: async path skipped AABB + texture auto-detect —
                    //   without them the model gets no frustum/occlusion culling
                    //   and textured OBJs render flat albedo
                    {
                        model->aabbValid = false;
                        gX_F32 bmin[3] = { 1e30f, 1e30f, 1e30f };
                        gX_F32 bmax[3] = { -1e30f, -1e30f, -1e30f };
                        for (gX_U32 mi = 0; mi < (gX_U32)model->model.meshCount; mi++) {
                            gX_Mesh *mesh = &model->model.meshes[mi];
                            if (mesh->vertices && mesh->vertexCount > 0) {
                                for (gX_I32 vi = 0; vi < mesh->vertexCount; vi++) {
                                    gX_F32 vx = mesh->vertices[vi*3+0];
                                    gX_F32 vy = mesh->vertices[vi*3+1];
                                    gX_F32 vz = mesh->vertices[vi*3+2];
                                    if (vx < bmin[0]) bmin[0] = vx;
                                    if (vy < bmin[1]) bmin[1] = vy;
                                    if (vz < bmin[2]) bmin[2] = vz;
                                    if (vx > bmax[0]) bmax[0] = vx;
                                    if (vy > bmax[1]) bmax[1] = vy;
                                    if (vz > bmax[2]) bmax[2] = vz;
                                }
                            }
                        }
                        if (gfx_aabb_valid(bmin, bmax)) {
                            model->aabbMin[0] = bmin[0]; model->aabbMin[1] = bmin[1]; model->aabbMin[2] = bmin[2];
                            model->aabbMax[0] = bmax[0]; model->aabbMax[1] = bmax[1]; model->aabbMax[2] = bmax[2];
                            model->aabbValid = true;
                        }
                        gfx_model_apply_auto_scale(model);
                    }
                    //ai: GX-I175 — async meshes need the same normal/tangent
                    //    preparation as the synchronous loader.
                    gfx_model_prepare_meshes(model);
                    for (gX_I32 mi = 0; mi < model->model.meshCount; mi++) {
                        gX_Mesh *mesh = &model->model.meshes[mi];
                        gX_Model_RefreshAttribute(mesh, 2, 3,
                            mesh->normals);
                        gX_Model_RefreshAttribute(mesh, 4, 4,
                            mesh->tangents);
                    }
                    gfx_model_refresh_map_flags(model);
                    gX_RendererGFX_Model_MeshEmissiveScan(model);
                    model->params.hasGlossMap = false;
                } else {
                    //ai: GX-I175 — a terminal async failure must not leave
                    //    loadAsap set; otherwise the next frame requeues it.
                    model->loadAsap = false;
                    model->autoScale = false;
                    gX_TraceLog_GFX(gX_LOG_WARNING,
                        "Model async load FAILED: %s — freeing slot",
                        model->path);
                }
            }
            // Still loading — skip this frame
            return;
        }
        //opencode: try to load — if it fails, free the slot (mark as unused)
        if (gX_RendererGFX_Model_Load(model, gfx) != 0) {
            gX_TraceLog_GFX(gX_LOG_WARNING, "Model load FAILED: %s — freeing slot", model->path);
            model->loadAsap = false;
            //opencode: zero out model struct to avoid crashes in draw/update
            gX_Model zero = {0};
            model->model = zero;
            model->loaded = false;
        }
    }
    if (model->loaded && gfx
        && model->materialFilter != gfx->state.textureFilter)
        gfx_model_apply_material_filter(model, gfx->state.textureFilter);
}

//opencode: fill per-model material UBO from params, then upload once per model draw.
//   Replaces ~35 individual glUniform calls with a single glBufferSubData.
//   Samplers (texture slots), material colors, and conditional uniforms (cubePos,
//   reflMVP, bgTex) stay as individual calls because they can't live in a UBO.
//opencode: per-model albedo color — file baseColor × scalar × diffuse tint.
//   Single choke point for the main draw and the planar raw fill (which
//   otherwise inherits stale main-pass values). White tint = identity.
//   GX_TINT=0 forces white (kill hook for tint-source A/Bs); read once.
gX_Color gX_RendererGFX_AlbedoTint_Apply(gX_Color base, gX_F32 albedo, gX_Color tint) {
    static gX_I1 checked = 0;
    static gX_I1 enabled = 1;
    gX_F32 albedoScale;
    gX_F32 r;
    gX_F32 g;
    gX_F32 b;
    gX_Color out;
    if (!checked) {
        checked = 1;
        {
            const gX_I8 *hook = getenv("GX_TINT");
            if (hook && hook[0] == '0') enabled = 0;
        }
    }
    if (!enabled) tint = (gX_Color){255, 255, 255, 255};
    albedoScale = (albedo > 0.01f) ? albedo : 1.0f;
    r = (gX_F32)base.r * albedoScale * (gX_F32)tint.r / 255.0f;
    g = (gX_F32)base.g * albedoScale * (gX_F32)tint.g / 255.0f;
    b = (gX_F32)base.b * albedoScale * (gX_F32)tint.b / 255.0f;
    out.r = (gX_U8)((r > 255.0f) ? 255.0f : r);
    out.g = (gX_U8)((g > 255.0f) ? 255.0f : g);
    out.b = (gX_U8)((b > 255.0f) ? 255.0f : b);
    out.a = base.a;
    return out;
}
//ai: GX-I126 — one authored model selection, with a distinct legacy state.
const gX_I8 *gX_RendererGFX_LightingModel_String(gX_I32 model)
{
    switch (model)
    {
        case gX_LIGHTING_MODEL_UNLIT: return (const gX_I8 *)"Unlit";
        case gX_LIGHTING_MODEL_FLAT: return (const gX_I8 *)"Flat";
        case gX_LIGHTING_MODEL_GOURAUD: return (const gX_I8 *)"Gouraud";
        case gX_LIGHTING_MODEL_PHONG: return (const gX_I8 *)"Phong";
        case gX_LIGHTING_MODEL_PBR: return (const gX_I8 *)"PBR";
        case gX_LIGHTING_MODEL_UNSET: return (const gX_I8 *)"Legacy";
        default: return (const gX_I8 *)"undefined";
    }
}

gX_I32 gX_RendererGFX_LightingModel_SceneModel(const gX_RendererGFX_State *state)
{
    if (!state) return gX_LIGHTING_MODEL_UNSET;
    if (state->ENABLE_GOURAUD) return gX_LIGHTING_MODEL_GOURAUD;
    if (state->ENABLE_PHONG
        || (state->ENABLE_FLAT && !state->ENABLE_GOURAUD))
        return gX_LIGHTING_MODEL_PHONG;
    return gX_LIGHTING_MODEL_UNSET;
}

gX_I32 gX_RendererGFX_Model_LightingModel(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model)
{
    if (!gfx || !model) return gX_LIGHTING_MODEL_UNSET;

    gX_I32 authored = model->params.lightingModel;
    if (authored < gX_LIGHTING_MODEL_UNSET
        || authored > gX_LIGHTING_MODEL_PBR)
    {
        if (!model->lightingModelWarned)
        {
            model->lightingModelWarned = true;
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "LIGHTING_MODEL: %s authored=%d outside -1..4 — using legacy resolver",
                model->path, authored);
        }
        return gX_LIGHTING_MODEL_UNSET;
    }
    if (authored >= gX_LIGHTING_MODEL_UNLIT)
    {
        if (authored == gX_LIGHTING_MODEL_PBR
            && gfx->state.shaderQuality < 1)
            return gX_LIGHTING_MODEL_PHONG;
        return authored;
    }

    gX_I32 sceneModel = gX_RendererGFX_LightingModel_SceneModel(&gfx->state);
    if (sceneModel == gX_LIGHTING_MODEL_GOURAUD)
        return sceneModel;
    if (model->params.usePBR && gfx->state.shaderQuality >= 1)
        return gX_LIGHTING_MODEL_PBR;
    if (gfx->state.ENABLE_PHONG
        || (gfx->state.ENABLE_FLAT && !gfx->state.ENABLE_GOURAUD))
        return gX_LIGHTING_MODEL_PHONG;
    return gX_LIGHTING_MODEL_UNSET;
}

//opencode: world matrix from params (scale → rotate → translate), shared by
//   the draw path, frustum culling, and the skeleton debug overlay.
gX_Matrix gX_RendererGFX_Model_WorldMatrix(const gX_RendererGFX_Model *model) {
    gX_Matrix s_mat = gX_Matrix_Scale(model->params.scale.x,
        model->params.scale.y, model->params.scale.z);
    gX_Matrix r_mat = gX_Matrix_RotateXYZ((gX_F32v3){
        model->params.rotation.x * gX_DEG2RAD,
        model->params.rotation.y * gX_DEG2RAD,
        model->params.rotation.z * gX_DEG2RAD
    });
    gX_Matrix t_mat = gX_Matrix_Translate(model->params.pos.x,
        model->params.pos.y, model->params.pos.z);
    gX_Matrix trs = gX_Matrix_Multiply(s_mat, r_mat);
    return gX_Matrix_Multiply(trs, t_mat);
}

//opencode: per-mesh skinning switch — the raw draw path binds the bone
//   attributes for meshes that carry skin data, so the switch must be 0 for
//   unskinned meshes of an otherwise skinned model.
static gX_I0 gX_RendererGFX_Model_MeshSkinning(gX_RendererGFX_Model *model,
    gX_I32 useSkinningLoc, gX_I32 meshIndex) {
    if (useSkinningLoc < 0) return;
    gX_I1 skin = 0;
    if (model->model.meshes && meshIndex >= 0
        && meshIndex < model->model.meshCount) {
        gX_Mesh *mesh = &model->model.meshes[meshIndex];
        skin = (mesh->boneIndices != NULL && mesh->boneWeights != NULL) ? 1 : 0;
    }
    //ai: rigs above the shader's effective per-draw palette cannot be skinned
    //    correctly (raylib stores joint indices as u8 and the uniform array is
    //    boneMatrices[GX_BONE_PALETTE_SIZE]). glTF vertices are authored in
    //    bind pose, so disabling the shader path renders the model intact
    //    instead of collapsing vertices outside the uploaded prefix.
    if (!model->model.boneMatrices || model->model.skeleton.boneCount <= 0)
        skin = 0;
    if (model->model.skeleton.boneCount > gfx_model_bone_upload_cap()) skin = 0;
    gX_RHI_UniformInt(useSkinningLoc, skin);
}

//[ai: idea=GX-I366] resolve source GLB primitive alpha metadata from the full
//   source tables, falling back to cached material metadata when allocation
//   of the routing arrays failed.
static gX_I1 gfx_model_mesh_glb_alpha(
    const gX_RendererGFX_Model *model, gX_I32 meshIndex,
    gX_I32 *modeOut, gX_F32 *cutoffOut, gX_F32 *opacityOut)
{
    if (modeOut) *modeOut = 0;
    if (cutoffOut) *cutoffOut = 0.5f;
    if (opacityOut) *opacityOut = 1.0f;
    if (!model || !model->glbData || meshIndex < 0
        || meshIndex >= model->model.meshCount)
        return 0;
    gX_I32 matIdx = model->model.meshMaterial
        ? model->model.meshMaterial[meshIndex] : 0;
    if (matIdx < 0 || matIdx >= model->model.materialCount) matIdx = 0;
    gX_I32 index = gfx_glb_material_index(matIdx,
        model->model.materialCount, model->glbData->sourceMaterialCount);
    if (index < 0) return 0;
    if (model->glbData->alphaModes && model->glbData->blendOpacities)
    {
        if (modeOut) *modeOut = model->glbData->alphaModes[index];
        if (cutoffOut && model->glbData->alphaCutoffs)
            *cutoffOut = model->glbData->alphaCutoffs[index];
        if (opacityOut)
            *opacityOut = model->glbData->blendOpacities[index];
        return 1;
    }
    if (model->glbData->materials
        && index < model->glbData->materialCount)
    {
        const gX_RendererGFX_GLB_Material *material =
            &model->glbData->materials[index];
        if (modeOut) *modeOut = material->alphaMode;
        if (cutoffOut) *cutoffOut = material->alphaCutoff;
        if (opacityOut) *opacityOut = material->blendOpacity;
        return 1;
    }
    return 0;
}

//ai: resolve the point-depth cutout state for one mesh. glTF MASK materials
//   use their authored cutoff exactly like the main and sun paths.
static gX_I1 gfx_model_mesh_alpha_cutout(const gX_RendererGFX_Model *model,
    gX_I32 meshIndex, gX_F32 *cutoff)
{
    gX_I1 alphaTest = model->params.enableAlphaTest;
    gX_F32 value = model->params.alphaCutoff;
    gX_I32 glbMode = 0;
    gX_F32 glbCutoff = 0.5f;
    if (!alphaTest && gfx_model_mesh_glb_alpha(model, meshIndex,
            &glbMode, &glbCutoff, NULL) && glbMode == 1)
    {
        alphaTest = 1;
        value = glbCutoff;
    }
    if (cutoff) *cutoff = value;
    return alphaTest;
}

//[ai: idea=GX-I366] shared per-primitive GLB blend classification for draw/shadow paths.
static gX_I1 gfx_model_mesh_primitive_blend(
    const gX_RendererGFX_Model *model, gX_I32 meshIndex,
    gX_F32 *opacityOut)
{
    gX_I32 glbMode = 0;
    gX_F32 glbOpacity = 1.0f;
    gX_I1 known = gfx_model_mesh_glb_alpha(model, meshIndex,
        &glbMode, NULL, &glbOpacity);
    if (opacityOut) *opacityOut = known ? glbOpacity : 1.0f;
    return known && (glbMode == 2 || glbOpacity < 0.999f);
}

gX_I1 gX_RendererGFX_Model_PointShadow_NeedsCutout(
    const gX_RendererGFX_Model *model)
{
    if (!model) return 0;
    if (model->params.enableAlphaTest) return 1;
    if (!model->glbData) return 0;
    for (gX_I32 mi = 0; mi < model->model.meshCount; mi++)
        if (gfx_model_mesh_alpha_cutout(model, mi, NULL)) return 1;
    return 0;
}

gX_I1 gX_RendererGFX_Model_PointShadow_NeedsPerMesh(
    const gX_RendererGFX_Model *model)
{
    if (!model) return 0;
    if (gX_RendererGFX_Model_PointShadow_NeedsCutout(model)) return 1;
    for (gX_I32 mi = 0; mi < model->model.meshCount; mi++)
    {
        const gX_Mesh *mesh = &model->model.meshes[mi];
        if (mesh->boneIndices != NULL || mesh->boneWeights != NULL)
            return 1;
        if (gfx_model_mesh_primitive_blend(model, mi, NULL)) return 1;
    }
    return 0;
}

//[ai: reason="draw-local material injection is shared by main and instanced draws"]
GX_MODEL_SIZE_TIER
static gX_I0 gfx_model_bind_injected_maps(gX_RendererGFX_Model *model,
    gX_RendererGFX *gfx, gX_U32 *injectedMapIDs, gX_Texture *modelCubemap)
{
    if (!model || !gfx || !injectedMapIDs) return;
    for (gX_I32 i = 0; i < gX_GFX_MODEL_TEXTURE_SLOTS; i++) {
        if (model->texturePurpose[i] < 0 || model->textureID[i] < 0) continue;
        if (model->texturePurpose[i] >= gX_GFX_MAX_MATERIAL_MAPS) {
            static gX_I1 purposeWarned = 0;
            if (!purposeWarned) {
                purposeWarned = 1;
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "texturePurpose[%d]=%d out of bindable range 0-%d - injection skipped",
                    i, model->texturePurpose[i], gX_GFX_MAX_MATERIAL_MAPS - 1);
            }
            continue;
        }
        gX_RendererGFX_Texture *tex = gX_Heap_SeekPtr_Index(&gfx->textures,
            (gX_U32)model->textureID[i]);
        if (!gfx_injected_texture_ready(tex)
            || !gfx->textures.meta[model->textureID[i]].USED) continue;
        gX_I32 purpose = model->texturePurpose[i];
        if (purpose <= gX_MATERIAL_MAP_HEIGHT)
            injectedMapIDs[purpose] = tex->wrapper.texture.id;
        else if (purpose == gX_MATERIAL_MAP_CUBEMAP && modelCubemap)
            *modelCubemap = tex->wrapper.texture;
    }
    if (model->params.injectedNormalMapID >= 0) {
        gX_RendererGFX_Texture *injTex = gX_Heap_SeekPtr_Index(&gfx->textures,
            (gX_U32)model->params.injectedNormalMapID);
        if (gfx_injected_texture_ready(injTex)
            && gfx->textures.meta[model->params.injectedNormalMapID].USED)
            injectedMapIDs[gX_MATERIAL_MAP_NORMAL] = injTex->wrapper.texture.id;
    }
}

//ai: cutout uses the same draw-local albedo source order as the main pass.
GX_MODEL_SIZE_TIER
static gX_U32 gfx_model_injected_albedo_texture(gX_RendererGFX_Model *model,
    gX_RendererGFX *gfx)
{
    if (!model || !gfx) return 0;
    for (gX_I32 slot = gX_GFX_MODEL_TEXTURE_SLOTS - 1; slot >= 0; slot--) {
        if (model->texturePurpose[slot] != gX_MATERIAL_MAP_ALBEDO
            || model->textureID[slot] < 0) continue;
        gX_U32 index = (gX_U32)model->textureID[slot];
        if (index >= gfx->textures.amount || !gfx->textures.meta[index].USED)
            continue;
        gX_RendererGFX_Texture *texture = gX_Heap_SeekPtr_Index(&gfx->textures,
            index);
        if (gfx_injected_texture_ready(texture))
            return texture->wrapper.texture.id;
    }
    return 0;
}

//[ai: reason="point cutout honors the authored albedo gate and last injection slot"]
GX_MODEL_SIZE_TIER
static gX_I0 gfx_model_point_shadow_bind_cutout(
    gX_RendererGFX_Model *model, gX_RendererGFX *gfx, gX_I32 meshIndex)
{
    if (!model || !gfx || meshIndex < 0
        || meshIndex >= model->model.meshCount) return;
    gX_F32 cutoff = model->params.alphaCutoff;
    gX_I1 alphaTest = gfx_model_mesh_alpha_cutout(model, meshIndex, &cutoff);
    gX_U32 texture = 0;
    gX_Material *meshMat = NULL;
    if (model->model.meshMaterial && model->model.materialCount > 0) {
        gX_I32 matIdx = model->model.meshMaterial[meshIndex];
        if (matIdx >= 0 && matIdx < model->model.materialCount)
            meshMat = &model->model.materials[matIdx];
    }
    if (alphaTest && model->params.hasAlbedoMap
        && gfx->state.ENABLE_MAP_ALBEDO) {
        if (model->params.materialAlbedoMapActive
            && meshIndex < gX_GFX_MODEL_MESH_MASK
            && model->params.effectiveAlbedoMap[meshIndex] > 0)
            texture = (gX_U32)model->params.effectiveAlbedoMap[meshIndex];
        if (texture == 0)
            texture = gfx_model_injected_albedo_texture(model, gfx);
        if (texture == 0 && meshMat && meshMat->maps) {
            texture = meshMat->maps[gX_MATERIAL_MAP_ALBEDO].texture.id;
            if (texture == gX_RHI_Tex_GetDefault()) texture = 0;
        }
    }
    gX_RHI_Shader_Use(gfx->pointDepth.shader.shader.id);
    if (texture != 0)
        gX_RHI_Tex_BindOnUnit(texture, gX_GFX_TEXUNIT_CUTOUT);
    gX_RHI_UniformInt(gfx->pointDepth.cutoutMapLoc, gX_GFX_TEXUNIT_CUTOUT);
    gX_RHI_UniformInt(gfx->pointDepth.cutoutEnabledLoc,
        (alphaTest && texture != 0) ? 1 : 0);
    gX_RHI_Uniform_Float(gfx->pointDepth.cutoutThresholdLoc, cutoff);
    gX_RHI_Uniform_Vec2(gfx->pointDepth.cutoutUvScaleLoc,
        model->params.albedoMapScale.x, model->params.albedoMapScale.y);
    gX_RHI_Uniform_Vec2(gfx->pointDepth.cutoutUvOffsetLoc,
        model->params.albedoMapOffset.x, model->params.albedoMapOffset.y);
}

gX_I0 gX_RendererGFX_Model_PointShadow_DisableCutout(gX_RendererGFX *gfx)
{
    if (!gfx) return;
    gX_RHI_Shader_Use(gfx->pointDepth.shader.shader.id);
    gX_RHI_UniformInt(gfx->pointDepth.cutoutEnabledLoc, 0);
}

gX_I1 gX_RendererGFX_Model_PointShadow_DrawInstancedMeshes(
    gX_RendererGFX_Model *model, gX_RendererGFX *gfx)
{
    if (!model || !gfx) return 0;
    gX_I1 accepted = 1;
    for (gX_I32 mi = 0; mi < model->model.meshCount; mi++) {
        if (gfx_model_mesh_primitive_blend(model, mi, NULL)) continue;
        gfx_model_point_shadow_bind_cutout(model, gfx, mi);
        if (!gX_Raw_Mesh_DrawInstanced(model->model.meshes[mi], 6))
            accepted = 0;
    }
    return accepted;
}

//ai: GX-I237 — capability-fitted CPU upload limits shared by model draw paths.
GX_NOINLINE_OPTIMIZE_OS
static gX_I32 gfx_model_bone_upload_cap(gX_I0)
{
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    gX_I32 cap = gX_GFX_SKIN_MAX_BONES;
    if (caps && caps->maxBonePalette > 0
        && cap > caps->maxBonePalette) cap = caps->maxBonePalette;
    return cap;
}

GX_NOINLINE_OPTIMIZE_OS
static gX_U32 gfx_model_instance_limit(gX_I0)
{
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    gX_U32 limit = caps && caps->maxInstancePalette > 0
        ? (gX_U32)caps->maxInstancePalette : 0u;
    return limit > 64u ? 64u : limit;
}

gX_I1 gX_RendererGFX_Model_PointShadow_DrawMeshes(
    gX_RendererGFX_Model *model, gX_RendererGFX *gfx)
{
    if (!model || !gfx) return 0;
    if (gfx->pointDepth.boneMatricesLoc >= 0
        && model->model.skeleton.boneCount > 0
        && model->model.boneMatrices) {
        gX_I32 sourceBones = model->model.skeleton.boneCount;
        gX_I32 bones = sourceBones;
        gX_I32 boneLimit = gfx_model_bone_upload_cap();
        if (bones > boneLimit) bones = boneLimit;
#ifndef GX_LEAN_RELEASE
        if (maindata.frameCount >= 60 && maindata.frameCount <= 62
            && sourceBones > 0 && gfx_model_env_get()->skinTrace)
        {
            const char *name = strrchr((const char *)model->path, '/');
            gX_TraceLog(gX_LOG_INFO,
                "GX_SKIN_TRACE: pass=point model=%s bones=%d uploaded=%d cap=%d",
                name ? name + 1 : (const char *)model->path,
                sourceBones, bones, boneLimit);
        }
#endif
        if (bones > 0)
            gX_RHI_UniformMatrix(gfx->pointDepth.boneMatricesLoc,
                (gX_U32)bones, 1, &model->model.boneMatrices[0].m0);
    }
    gX_I1 accepted = 1;
    for (gX_I32 mi = 0; mi < model->model.meshCount; mi++) {
        if (gfx_model_mesh_primitive_blend(model, mi, NULL)) continue;
        gfx_model_point_shadow_bind_cutout(model, gfx, mi);
        gX_RendererGFX_Model_MeshSkinning(model,
            gfx->pointDepth.useSkinningLoc, mi);
        if (!gX_Raw_Mesh_Draw(model->model.meshes[mi]))
            accepted = 0;
    }
    return accepted;
}

//opencode: depth-program gX_UseSkinning location (the depth pass runs a
//   different program, so the standard shader's loc index must not be reused).
static gX_I32 g_depthSkinningSwitchLoc = -1;

//ai: opt-in trace uniforms target the probe regression's one known edge pixel.
#if defined(GX_PROBE_COVERAGE_EXPERIMENT)
static gX_I0 gfx_probe_proxy_upload(gX_Shader shader, gX_RendererGFX *gfx)
{
    const gX_I8 *fixture = getenv("GX_PROBE_PROXY_FIXTURE");
    const gX_I8 *hook = getenv("GX_PROBE_PROXY_DIAGNOSTIC");
    gX_I32 mode = 0;
    if (fixture && strcmp((const char *)fixture, "1") == 0
        && hook && hook[0] >= '1' && hook[0] <= '9' && hook[1] == '\0')
        mode = (gX_I32)(hook[0] - '0');
    else if (fixture && strcmp((const char *)fixture, "1") == 0
        && hook && hook[0] == '1' && hook[1] >= '0' && hook[1] <= '4' && hook[2] == '\0')
        mode = 10 + (gX_I32)(hook[1] - '0');
    const gX_I8 *split = getenv("GX_PROBE_PROXY_SPLIT");
    const gX_I8 *coverage = getenv("GX_PROBE_COVERAGE");
    gX_I1 skyReady = mode > 0 && split && strcmp((const char *)split, "1") == 0
        && coverage && strcmp((const char *)coverage, "2") == 0
        && !gfx->state.ENABLE_SSR && gfx->state.ENABLE_PROCEDURAL_SKY
        && gfx->proceduralSky.shader.id > 0 && gfx->ssr.skyLut.wrapper.loadingState.loaded
        && gfx->ssr.skyLut.wrapper.rt.id > 0 && gfx->ssr.skyLut.wrapper.rt.texture.id > 0;
    gX_RHI_Shader_Use(shader.id);
    gX_RHI_UniformInt(gX_RHI_GetUniformLocation(shader.id,
        (const gX_I8 *)"gXProbeProxyDiagnostic"), mode);
    gX_RHI_UniformInt(gX_RHI_GetUniformLocation(shader.id,
        (const gX_I8 *)"gXProbeProxySkyReady"), skyReady ? 1 : 0);
    if (skyReady)
    {
        gX_RHI_Tex_BindOnUnit(gfx->ssr.skyLut.wrapper.rt.texture.id,
            gX_GFX_TEXUNIT_PROXY_SKY);
        gX_RHI_UniformInt(gX_RHI_GetUniformLocation(shader.id,
            (const gX_I8 *)"gXProbeProxySky"), gX_GFX_TEXUNIT_PROXY_SKY);
    }
}
#endif

//ai: trace activation remains independent of the compile-isolated proxy fixture.
static gX_I0 gfx_probe_trace_upload(gX_Shader shader)
{
    const gfx_model_env_cache *env = gfx_model_env_get();
    gX_I1 correctOn = env->probeTraceBoxCorrect ? 1 : 0;
    gX_I32 mode = env->probeTraceMode;
    if (mode == 0 && !correctOn) return;
    if (maindata.renderWidth <= 609 || maindata.renderHeight <= 142) mode = 0;
    gX_I32 modeLoc = gX_RHI_GetUniformLocation(shader.id,
        (const gX_I8 *)"gXProbeTraceMode");
    gX_I32 pixelLoc = gX_RHI_GetUniformLocation(shader.id,
        (const gX_I8 *)"gXProbeTracePixel");
    gX_I32 correctLoc = gX_RHI_GetUniformLocation(shader.id,
        (const gX_I8 *)"gXProbeBoxCorrect");
    if (modeLoc < 0 || pixelLoc < 0) return;
    gX_F32 pixel[4] = {
        609.0f,
        mode > 0 ? (gX_F32)(maindata.renderHeight - 1u - 142u) : -1.0f,
        0.0f,
        0.0f
    };
    gX_RHI_Shader_Use(shader.id);
    gX_RHI_UniformInt(correctLoc, correctOn ? 1 : 0);
    gX_RHI_UniformInt(modeLoc, mode);
    gX_RHI_UniformVec4(pixelLoc, 1, pixel);
}

//ai: candidate sky classification follows texture ownership, not the receiver's plane.
static gX_I0 gfx_probe_sky_upload(gX_Shader shader, gX_RendererGFX *gfx,
    gX_U32 primaryTexture, gX_U32 secondaryTexture)
{
    //ai: GX-I173 — sky-only classification is uploaded for every reflective
    //    draw, not only when the global box-correction hook is enabled. The
    //    explicit curved exact path needs the dynamic capture's flag, and a
    //    retained 1 must never leak into the next model.
    gX_I1 primarySkyOnly = (primaryTexture != 0
        && primaryTexture == gfx->reflection.dynamicCubemap.id)
        ? gfx->reflection.dynamicSkyOnly : 0;
    gX_I1 secondarySkyOnly = 0;
    for (gX_U32 index = 0; index < gfx->reflection.probeCount; index++)
    {
        gX_RendererGFX_Probe *probe = &gfx->reflection.probes[index];
        if (!probe->baked || probe->cube.id == 0) continue;
        if (probe->cube.id == primaryTexture) primarySkyOnly = probe->skyOnly;
        if (probe->cube.id == secondaryTexture) secondarySkyOnly = probe->skyOnly;
    }
    gX_RHI_Shader_Use(shader.id);
    gX_I32 skyOnlyALoc = gX_RHI_GetUniformLocation(shader.id,
        (const gX_I8 *)"gXProbeSkyOnlyA");
    gX_I32 skyOnlyBLoc = gX_RHI_GetUniformLocation(shader.id,
        (const gX_I8 *)"gXProbeSkyOnlyB");
    if (skyOnlyALoc >= 0)
        gX_RHI_UniformInt(skyOnlyALoc, primarySkyOnly ? 1 : 0);
    if (skyOnlyBLoc >= 0)
        gX_RHI_UniformInt(skyOnlyBLoc, secondarySkyOnly ? 1 : 0);
}

//ai: opt-in capture hook pins reflection consumers to one baked probe without affecting default selection.
static gX_RendererGFX_Probe *gfx_probe_debug_select(gX_RendererGFX *gfx)
{
    const gfx_model_env_cache *env = gfx_model_env_get();
    if (!env->probeDebugActive) return 0;
    gX_U32 index = (gX_U32)env->probeDebugStart;
    if (!gfx->reflection.probesReady || index >= gfx->reflection.probeCount) return 0;
    gX_RendererGFX_Probe *probe = &gfx->reflection.probes[index];
    if (!probe->baked || probe->cube.id == 0) return 0;
    return probe;
}

//ai: normalize native material indices before reading per-mesh file opacity.
//ai: blended-loop upload scratch is draw-local; first opacity always uploads and repair flag stays phase-constant.
//ai: optional conservative file-mesh culling replaces unsafe model-corner rejection; non-main/unsupported geometry stays visible.
//[ai: reason="draw-local map state and native material index bounds"]
static gX_I1 gfx_model_draw_instanced(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, gX_U32 instanceCount, gX_Matrix *transforms,
    const gX_U32 *injectedMaps, gX_Texture modelCubemap);

#ifndef GX_LEAN_RELEASE
//ai: GX-I241 — fault witnesses for zero-VAO prepasses; GX-I283 adds
//   model-return witness scopes for cubemap/probe and producer passes.
static gX_I1 gfx_frame_hook_matches(const gfx_model_frame_hook *hook)
{
    if (!hook || !hook->active) return 0;
    if (hook->range)
        return maindata.frameCount >= hook->start
            && maindata.frameCount < hook->end;
    return maindata.frameCount == hook->start;
}

static gX_I1 gfx_model_zero_vao_forced(gX_RendererGFX *gfx, gX_I1 depthMode)
{
    const gfx_model_env_cache *env = gfx_model_env_get();
    if (gfx && gfx->ssr.materialPass
        && gfx_frame_hook_matches(&env->zeroVaoMaterialFrame)) return 1;
    if (gfx && gfx->state.glassRecordPass
        && gfx_frame_hook_matches(&env->zeroVaoGlassFrame)) return 1;
    if (gfx && gfx->reflection.planarOwnerPass
        && gfx_frame_hook_matches(&env->zeroVaoOwnerFrame)) return 1;
    if (gfx && gfx->reflection.planarCoveragePass
        && gfx_frame_hook_matches(&env->zeroVaoCoverageFrame)) return 1;
    if (gfx_frame_hook_matches(&env->zeroVaoAnyFrame))
        return 1;
    if (!depthMode && !(gfx && gfx->ssr.normalPass)) return 0;
    return gfx_frame_hook_matches(&env->zeroVaoFrame);
}
#endif

//[ai: idea=GX-I349] use the shared glass-debug admission cache.
//[ai: idea=GX-I366] shared per-primitive alpha/blend classification keeps
//   main receiver ownership, prepass exclusion and local-shadow casting in step.
gX_I1 gX_RendererGFX_Model_Draw(gX_RendererGFX_Model *model, gX_RendererGFX *gfx, gX_I1 depthMode) {
    gX_I1 accepted = 1;
    const gfx_model_env_cache *env = gfx_model_env_get();
    //opencode: per-draw detail sits at TRACE2 — `trace` keeps the coarse
    //   flow, TRACE2 adds the per-model granularity
    gX_TraceLog(gX_LOG_TRACE2, "DRAW: model '%s' meshes=%d depth=%d",
        (const char *)model->path, (gX_I32)model->model.meshCount,
        (gX_I32)depthMode);
    if (model->loaded) {
        gX_I1 lightmapEnabled = model->params.hasLightmap;
        gX_I1 lightmapSamplerBound = 0;
        if (lightmapEnabled) {
            for (gX_I32 lmi = 0; lmi < model->model.meshCount; lmi++) {
                if (model->model.meshes[lmi].texcoords2 == NULL) {
                    lightmapEnabled = 0;
                    break;
                }
            }
        }
        if (!depthMode && (gfx->shader.shader.id == 0 || !gfx->shader.loaded)) return 0;
        if (depthMode && (gfx->depth.shader.id == 0 || !gfx->depth.loaded)) return 0;
        //ai: authored double-sided models keep their backfaces in color/depth.
        gX_I1 cullWas = gX_RHI_IsEnabled(gX_RHI_CULL_FACE);
        gX_I32 cullMode = 0;
        gX_RHI_GetIntegerv(gX_RHI_CULL_FACE_MODE, &cullMode);
        if (model->params.doubleSided) gX_RHI_Disable(gX_RHI_CULL_FACE);
        gX_Model m = model->model;
        //opencode: guard against NULL meshMaterial (raylib may not populate it
        //   for all model types, e.g., certain GLB exports). The instanced
        //   path (line 905) already has this guard; the single-model path needs it too.
        gX_Material *meshmaterial = NULL;
        gX_Material defaultMat = {0};
        static gX_MaterialMap defaultMaps[12] = {0};
        defaultMat.maps = defaultMaps;
        defaultMat.maps[gX_MATERIAL_MAP_ALBEDO].color = (gX_Color){200, 200, 200, 255};
        if (m.meshMaterial != NULL && m.materialCount > 0) {
            gX_U32 matIdx = (gX_U32)m.meshMaterial[0];
            if (matIdx < (gX_U32)m.materialCount)
                meshmaterial = &m.materials[matIdx];
        }
        if (meshmaterial == NULL) {
            meshmaterial = &defaultMat;
            if (!depthMode) meshmaterial->shader = gfx->shader.shader;
            else meshmaterial->shader = gfx->depth.shader;
            gX_TraceLog_GFX(gX_LOG_INFO, "TRACE_MODEL: '%s' using defaultMat (materialCount=%d)",
                model->path, m.materialCount);
        }
        //ai: GX-I201 — dynamic/probe/injected cubemap selection is draw-local;
        //    the authored material table is never mutated by a draw.
        gX_Texture modelCubemap = {0};
        if (meshmaterial && meshmaterial->maps)
            modelCubemap = meshmaterial->maps[gX_MATERIAL_MAP_CUBEMAP].texture;
#ifndef GX_LEAN_RELEASE
        if (env->dynamicBindTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "DYNAMIC_MATERIAL: frame=%llu model=%s matCube=%u "
                "dynamic=%u current=%d",
                (unsigned long long)maindata.frameCount, model->path,
                modelCubemap.id, gfx->reflection.dynamicCubemap.id,
                (gfx->reflection.cubeUpdatedThisFrame
                    && gfx->reflection.dynamicCubemap.id > 0) ? 1 : 0);
#endif
        gX_U32 injectedMapIDs[gX_MATERIAL_MAP_HEIGHT + 1] = {0};
        gX_RendererGFX_Shader *rshader = &gfx->shader;
        gX_Shader shaderProg = rshader->shader;
        //ai: injected maps are enabled when they are injected; the per-model
        //    has* flags remain the authoring toggles after that. Forcing them
        //    here made the editor checkbox impossible to turn off.
        gX_I1 oracleGpuOn = gX_RendererGFX_OracleGPU_Enabled();
        gX_I1 oracleMatteOn = env->oracleMatteOn ? 1 : 0;

        //opencode: opt-in SSR normal pass reuses the production vertex path,
        //   so its interpolated model normals match the visible geometry.
        if (!depthMode && rshader->locations.ssrNormalPassLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.ssrNormalPassLoc,
                gfx->ssr.normalPass ? 1 : 0);
        if (!depthMode && rshader->locations.ssrMaterialPassLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.ssrMaterialPassLoc,
                gfx->ssr.materialPass ? 1 : 0);
        //ai: GX-I168 — ownership prepass: authored plane id + on-plane validity.
        //    Phase 1 also admits only flat receivers when the gate is enabled;
        //    the explicit nonPlanarReflection approximation stays out of the
        //    strict owner map. The id is uploaded on every draw so a previous
        //    planar model cannot leak it into a later non-planar draw.
        gX_I1 ownerAdmitted = !gfx->reflection.planarOwnerGate
            || gX_RendererGFX_Planar_ModelAdmitted(model);
        if (!depthMode && rshader->locations.planarOwnerPassLoc >= 0) {
            gX_I32 ownerId = 0;
            gX_I1 ownerCurved = 0;
            //ai: GX-I173 — the owner pass tags explicit curved receivers with
            //    their plane id and A=0.5. Beauty-only owner gating stays
            //    flat-only; the flag is for opt-in per-pixel arbitration.
            gX_I1 ownerEligible = model->params.planarReflection
                && model->params.mirrorPair == 0
                && ownerAdmitted
                && (gfx->reflection.planarOwnerPass
                    || !model->params.nonPlanarReflection);
            if ((gfx->reflection.planarOwnerPass
                    || gfx->reflection.planarOwnerGate)
                && ownerEligible) {
                gX_I32 plane = gX_RendererGFX_Planar_IndexForModel(gfx, model);
                if (plane >= 0 && plane < GFX_PLANAR_MAX) {
                    ownerId = plane + 1;
                    ownerCurved = model->params.nonPlanarReflection ? 1 : 0;
                }
            }
            gX_Shader_SetValue_Int(shaderProg,
                rshader->locations.planarOwnerPassLoc,
                gfx->reflection.planarOwnerPass ? 1 : 0);
            gX_Shader_SetValue_Int(shaderProg,
                rshader->locations.planarOwnerIdLoc, ownerId);
            if (rshader->locations.planarOwnerCurvedLoc >= 0)
                gX_Shader_SetValue_Int(shaderProg,
                    rshader->locations.planarOwnerCurvedLoc, ownerCurved);
            if (gfx->reflection.planarOwnerPass && env->planarAdmitTrace)
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "PLANAR_OWNER_ID: path=%s planar=%d gate=%d admit=%d id=%d",
                    model->path, model->params.planarReflection ? 1 : 0,
                    gfx->reflection.planarOwnerGate ? 1 : 0,
                    ownerAdmitted ? 1 : 0, ownerId);
        }

        //opencode: Paper 1 M2 matte fixture — upload the specular gate at the
        //   draw boundary as well as the frame-global update. Reflection and
        //   cubemap passes can change the current program between those two
        //   points; the opt-in fixture must remain Lambert-only on every draw.
        if (oracleMatteOn || oracleGpuOn)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.enableLightingSpecularLoc, 0);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.oracleDiffuseOnlyLoc,
            (oracleMatteOn || oracleGpuOn) ? 1 : 0);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.oracleGgxLoc,
            env->oracleGgxOn ? 1 : 0);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.oracleBounceLoc,
            (env->oracleBounceOn && !oracleGpuOn) ? 1 : 0);
        //ai: invert the shaded normal only; winding/culling stay authored.
        if (!depthMode && rshader->locations.flipNormalsLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg,
                rshader->locations.flipNormalsLoc,
                model->params.flipNormals ? 1 : 0);
        
        //opencode: per-model uniforms via individual glUniform* calls (the
        //   UBO branch was deleted: glGetUniformBlockIndex always returns
        //   INVALID_INDEX, so it never executed)
        gX_I1 blendingThisDraw = model->params.enableBlending
            && model->params.blendOpacity < 0.999f;
        //ai: GX-I215 — the repair pass owns blend policy even for
        //    opacity-one / blending-off transparent models.
        gX_I1 repairBlend = !depthMode && gfx
            && gfx->state.transparentRoughnessPass;
        gX_I1 modelBlend = blendingThisDraw || repairBlend;
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.hasNormalMapLoc, model->params.hasNormalMap);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.normalMapFactorLoc, model->params.normalMapFactor);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.normalMapScaleLoc, model->params.normalMapScale);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.normalMapOffsetLoc, model->params.normalMapOffset);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.hasHeightMapLoc, model->params.hasHeightMap);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.heightMapFactorLoc, model->params.heightMapFactor);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.heightMapScaleLoc, model->params.heightMapScale);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.heightMapOffsetLoc, model->params.heightMapOffset);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.detailNormalMapScaleLoc, model->params.detailNormalMapScale);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.detailNormalMapOffsetLoc, model->params.detailNormalMapOffset);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.detailNormalMapFactorLoc, model->params.detailNormalMapFactor);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.detailNormalMixLoc, model->params.detailNormalMix);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.detailHeightMapScaleLoc, model->params.detailHeightMapScale);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.detailHeightMapOffsetLoc, model->params.detailHeightMapOffset);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.detailHeightMapFactorLoc, model->params.detailHeightMapFactor);
        //ai: bind the logo overlay on main-model-only units and expose the
        //    effective enable flags; missing heap entries fall back to off.
        gX_I1 detailNormalBound = false;
        gX_I1 detailHeightBound = false;
        if (!depthMode && gfx && model->params.injectedDetailNormalMapID >= 0
            && rshader->locations.detailNormalMapLoc >= 0
            && (gX_U32)model->params.injectedDetailNormalMapID < gfx->textures.amount
            && gfx->textures.meta[model->params.injectedDetailNormalMapID].USED) {
            gX_RendererGFX_Texture *detailTex = gX_Heap_SeekPtr_Index(&gfx->textures,
                (gX_U32)model->params.injectedDetailNormalMapID);
            if (detailTex) {
                gX_Shader_SetValue_TextureSlot(shaderProg,
                    rshader->locations.detailNormalMapLoc,
                    detailTex->wrapper.texture,
                    gfx_shader_tex_unit(gX_GFX_TEXUNIT_DETAIL_NORMAL));
                detailNormalBound = true;
            }
        }
        if (!depthMode && gfx && model->params.injectedDetailHeightMapID >= 0
            && rshader->locations.detailHeightMapLoc >= 0
            && (gX_U32)model->params.injectedDetailHeightMapID < gfx->textures.amount
            && gfx->textures.meta[model->params.injectedDetailHeightMapID].USED) {
            gX_RendererGFX_Texture *detailTex = gX_Heap_SeekPtr_Index(&gfx->textures,
                (gX_U32)model->params.injectedDetailHeightMapID);
            if (detailTex) {
                gX_Shader_SetValue_TextureSlot(shaderProg,
                    rshader->locations.detailHeightMapLoc,
                    detailTex->wrapper.texture,
                    gfx_shader_tex_unit(gX_GFX_TEXUNIT_DETAIL_HEIGHT));
                detailHeightBound = true;
            }
        }
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.hasDetailNormalMapLoc,
            detailNormalBound && model->params.hasDetailNormalMap);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.hasDetailHeightMapLoc,
            detailHeightBound && model->params.hasDetailHeightMap);
        //ai: the parallax quality selector must be uploaded per model so the
        //    editor's detail-relief tuning works and mode 0 is a real fallback.
        if (rshader->locations.parallaxModeLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.parallaxModeLoc,
                model->params.parallaxMode);
        gX_Shader_SetValue_Int(shaderProg,
            rshader->locations.hasAlbedoMapLoc,
            gfx_model_force_no_albedo() ? 0 : model->params.hasAlbedoMap);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.hasMetalnessMapLoc, model->params.hasMetalnessMap);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.albedoFactorLoc, model->params.albedo);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.metalnessFactorLoc, model->params.metalness);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.modelShininessLoc, model->params.shininess);
        if (rshader->locations.usePBRLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.usePBRLoc, model->params.usePBR);
        if (rshader->locations.lightingModelLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.lightingModelLoc,
                gX_RendererGFX_Model_LightingModel(gfx, model));
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.albedoMapScaleLoc, model->params.albedoMapScale);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.albedoMapOffsetLoc, model->params.albedoMapOffset);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.albedoMapFactorLoc, model->params.albedoMapFactor);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.metalnessMapScaleLoc, model->params.metalnessMapScale);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.metalnessMapOffsetLoc, model->params.metalnessMapOffset);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.metalnessMapFactorLoc, model->params.metalnessMapFactor);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.hasEmissiveMapLoc, model->params.hasEmissiveMap);
        //opencode: oracle (Paper 1) - per-frame PCF seed. Deterministic
        //   frame counter (NOT wall time): hermetic repeats stay bit-exact.
        //   Hook-gated (GX_T_ORACLESEED or GX_T_ORACLEPATH); default off =
        //   unrotated taps.
        {
            gX_I1 bounceOn = (env->oracleBounceOn && !oracleGpuOn) ? 1 : 0;
            gX_I1 seedOn = (env->oracleSeedOn || env->oraclePathOn) ? 1 : 0;
            if (rshader->locations.oracleSeedLoc >= 0)
                gX_Shader_SetValue_Float(shaderProg, rshader->locations.oracleSeedLoc,
                    bounceOn ? 0.0f : (gX_F32)maindata.frameCount);
            if (rshader->locations.oracleSeedActiveLoc >= 0)
                gX_Shader_SetValue_Int(shaderProg, rshader->locations.oracleSeedActiveLoc, seedOn);
            //opencode: oracle estimator (Paper 1) - single-light MC pick in
            //   standard.frag (sun stays exact). Hook GX_T_ORACLEEST. The
            //   M1 path hook also enables this direct-light estimator so one
            //   oracle capture exercises both transport terms.
            {
                gX_I1 estOn = (env->oracleEstOn || env->oraclePathOn) ? 1 : 0;
                if (rshader->locations.oracleEstimateActiveLoc >= 0)
                    gX_Shader_SetValue_Int(shaderProg, rshader->locations.oracleEstimateActiveLoc, estOn);
            }
            //opencode: oracle multi-ray (Paper 1) - rays per pixel 1..4
            //   (GX_T_ORACLERAYS). Default 1 = original single-ray output.
            {
                if (rshader->locations.oracleRayCountLoc >= 0)
                    gX_Shader_SetValue_Int(shaderProg, rshader->locations.oracleRayCountLoc, env->oracleRays);
            }
            //opencode: Paper 1 M1 - cosine-hemisphere environment transport
            //   replaces only the diffuse IBL integral; default is unchanged.
            {
                gX_I1 pathOn = env->oraclePathOn ? 1 : 0;
                if (rshader->locations.oraclePathActiveLoc >= 0)
                    gX_Shader_SetValue_Int(shaderProg, rshader->locations.oraclePathActiveLoc, pathOn);
            }
        }
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.emissiveFactorLoc, model->params.emissiveFactor);
        if (rshader->locations.emissiveColorLoc >= 0)
            gX_Shader_SetValue_Color(shaderProg, rshader->locations.emissiveColorLoc, model->params.emissiveColor);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.emissiveMapScaleLoc, model->params.emissiveMapScale);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.emissiveMapOffsetLoc, model->params.emissiveMapOffset);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.emissiveMapFactorLoc, model->params.emissiveMapFactor);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.hasRoughnessMapLoc, model->params.hasRoughnessMap);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.roughnessLoc, model->params.roughness);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.roughnessMapScaleLoc, model->params.roughnessMapScale);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.roughnessMapOffsetLoc, model->params.roughnessMapOffset);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.roughnessMapFactorLoc, model->params.roughnessMapFactor);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.hasAoMapLoc, model->params.hasAoMap);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.aoLoc, model->params.ao);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.aoMapScaleLoc, model->params.aoMapScale);
        gX_Shader_SetValue_V2(shaderProg, rshader->locations.aoMapOffsetLoc, model->params.aoMapOffset);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.aoMapFactorLoc, model->params.aoMapFactor);
        //opencode: lightmap controls are per-model; the texture is bound after
        //   the draw shader is attached below through the raw RHI unit path.
        if (rshader->locations.hasLightmapLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.hasLightmapLoc,
                (!depthMode && lightmapEnabled) ? 1 : 0);
        if (rshader->locations.lightmapStrengthLoc >= 0)
            gX_Shader_SetValue_Float(shaderProg, rshader->locations.lightmapStrengthLoc,
                model->params.lightmapStrength);
        if (rshader->locations.lightmapScaleLoc >= 0)
            gX_Shader_SetValue_V2(shaderProg, rshader->locations.lightmapScaleLoc,
                model->params.lightmapScale);
        if (rshader->locations.lightmapOffsetLoc >= 0)
            gX_Shader_SetValue_V2(shaderProg, rshader->locations.lightmapOffsetLoc,
                model->params.lightmapOffset);
        //opencode: gloss map flag
        if (rshader->locations.hasGlossMapLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.hasGlossMapLoc, model->params.hasGlossMap);
        //opencode: per-model specular color (overrides global white default)
        if (rshader->locations.specularColorLoc >= 0)
            gX_Shader_SetValue_V3(shaderProg, rshader->locations.specularColorLoc, model->params.specularColor);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.enableReflectionsLoc,
            model->params.enableReflections && gfx->state.ENABLE_REFLECTIONS);
        //opencode: SSR reception is separate from direct environment shading.
        //ai: in a multi-plane scene the SSR composite has only the plane-0
        //    aux/depth view; applying it to other planar receivers produced
        //    stair-step artifacts. Exact planar wins there; non-planar
        //    receivers keep SSR, and single-plane scenes keep the additive
        //    SSR+planar contract pinned by reflection-independence.
        //ai: GX-I168 phase 1 — the multi-plane SSR suppression applies only
        //    to flat receivers admitted as planar. An explicit curved model
        //    keeps the SSR tier the author selected; the owner gate must not
        //    turn it into a mirror.
        gX_I1 planarAdmitted = !gfx->reflection.planarOwnerGate
            || gX_RendererGFX_Planar_ModelAdmitted(model);
        //ai: GX-I201 — the contract forward-owns refraction and sub-opacity
        //    blending. The same predicate gates SSR, planar reception and
        //    planar source admission so a glass surface cannot run both.
        gX_I1 forwardOnlySurface = gfx_glass_post_capture(
            model->params.enableRefraction, model->params.enableBlending,
            model->params.blendOpacity, gfx->state.shaderQuality);
        gX_I1 receiveSSR = model->params.receiveSSR;
        //ai: GX-I201 — only this receiver's own validated planar capture may
        //    suppress SSR. Plane 0 filling (or a rejected sibling) must not
        //    cost a receiver both planar and SSR.
        gX_I1 receiverPlanarValid = 0;
        if (model->params.planarReflection
            && planarAdmitted
            && !model->params.nonPlanarReflection) {
            //ai: GX-I201/GX-I202 — a current tagged pair forward-owns both
            //    tagged receivers. A disabled/mixed pair falls back to each
            //    receiver's own validated regular capture; tag presence alone
            //    never suppresses SSR.
            gX_I1 pairCurrent = model->params.mirrorPair > 0
                && gX_RendererGFX_Mirror_Current(gfx);
            if (pairCurrent) {
                receiverPlanarValid = 1;
            } else if (model->params.mirrorPair > 0
                || gfx->reflection.planarCount > 1) {
                gX_I32 receiverPlane = gX_RendererGFX_Planar_IndexForModel(
                    gfx, model);
                gX_RendererGFX_PlanarCapture receiverCapture = {0};
                receiverPlanarValid = gX_RendererGFX_Planar_GetCapture(gfx,
                    receiverPlane, &receiverCapture);
            }
        }
        if (receiverPlanarValid)
            receiveSSR = 0;
        //ai: SSR reconstructs from opaque depth and cannot own a refractive or
        //    alpha-blended surface. Let the forward refraction/blend path win;
        //    glass was otherwise painted with the opaque layer behind it.
        if (forwardOnlySurface)
            receiveSSR = 0;
        if (rshader->locations.receiveSSRLoc >= 0)
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.receiveSSRLoc,
                receiveSSR);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.enableAlphaTestLoc, model->params.enableAlphaTest);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.alphaCutoffLoc, model->params.alphaCutoff);
        //ai: upload on every model, including OFF, so the opt-in cannot leak across receivers.
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.balancedReflectionLoc,
            model->params.balancedReflection);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.enableRefractionLoc,
            model->params.enableRefraction && gfx->debugVis.refractionReady);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.glassDebugLoc,
            gX_RendererGFX_GlassRecordAdmitted()
                && gfx->state.glassRecordPass
                && model->params.enableRefraction
                && gfx->debugVis.refractionReady);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.refractiveIndexLoc, model->params.refractiveIndex);
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.colorTransmissionLoc,
            model->params.colorTransmission);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.transmissionTintStrengthLoc,
            model->params.transmissionTintStrength);
        //ai: GX-I168 phase 2 — bind only a validated current capture for this
        //    receiver's own plane. Pair history and the explicit second
        //    bounce keep their dedicated targets; an unmatched plane never
        //    falls back to plane 0.
        gX_I32 planarPlane = gX_RendererGFX_Planar_IndexForModel(gfx, model);
        gX_RendererGFX_PlanarCapture planarCapture = {0};
        gX_I1 planarCaptureValid = gX_RendererGFX_Planar_GetCapture(gfx,
            planarPlane, &planarCapture);
        gX_I1 planarPairActive = model->params.mirrorPair > 0
            && gX_RendererGFX_Mirror_Current(gfx);
        //ai: GX-I176 C02 — the second bounce binds its own current D24; the
        //    legacy control pairs the bounce color with the first-bounce
        //    depth for an A/B witness.
        gX_I1 bounceLegacyDepth = env->planarBounceLegacy ? 1 : 0;
        gX_I1 planarBounceActive = planarPlane >= 0
            && planarPlane == gfx->reflection.planarBounceIndex
            && gfx->reflection.planarBounceFilled
            && gfx->reflection.planarBounceFrame == maindata.frameCount
            && (bounceLegacyDepth
                || gfx->reflection.planarBounceDepthTex > 0);
        gX_I1 planarActive = gfx && model->params.planarReflection
            && planarAdmitted
            && !forwardOnlySurface
            && gfx->state.ENABLE_PLANAR_REFLECTIONS
            && (planarPairActive || planarBounceActive || planarCaptureValid);
#ifndef GX_LEAN_RELEASE
        if (env->ssrReceiverTrace
            && model->params.planarReflection)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "SSR_RECEIVER: frame=%llu path=%s receive=%d own=%d "
                "active=%d lighting=%d",
                (unsigned long long)maindata.frameCount, model->path,
                receiveSSR, receiverPlanarValid, planarActive,
                gX_RendererGFX_Model_LightingModel(gfx, model));
#endif
        if (env->planarCaptureTrace
            && model->params.planarReflection)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "PLANAR_BIND: path=%s plane=%d capture=%d pair=%d bounce=%d "
                "active=%d",
                model->path, planarPlane, planarCaptureValid ? 1 : 0,
                planarPairActive ? 1 : 0, planarBounceActive ? 1 : 0,
                planarActive ? 1 : 0);
        //ai: GX-I168 phase 1 — beauty gate reads the visible owner mask and
        //    the receiver's own plane id. Pair mirrors and the explicit
        //    curved approximation keep their existing contracts.
        if (!gfx->reflection.planarOwnerPass) {
            gX_I1 ownerGateActive = gfx->reflection.planarOwnerGate
                && planarActive
                && !model->params.nonPlanarReflection
                && model->params.mirrorPair == 0;
            gX_I32 ownerId = 0;
            if (ownerGateActive && planarPlane >= 0
                && planarPlane < GFX_PLANAR_MAX) ownerId = planarPlane + 1;
            gX_I1 ownerMapReady = ownerGateActive
                && gfx->reflection.planarOwner.wrapper.loadingState.loaded
                && gfx->reflection.planarOwnerFrame == maindata.frameCount;
            if (rshader->locations.planarOwnerGateLoc >= 0)
                gX_Shader_SetValue_Int(shaderProg,
                    rshader->locations.planarOwnerGateLoc,
                    ownerGateActive ? 1 : 0);
            if (rshader->locations.planarOwnerIdLoc >= 0) {
                gX_I32 ownerUpload = ownerId;
#ifndef GX_LEAN_RELEASE
                ownerUpload += env->planarOwnerOffset;
#endif
                gX_Shader_SetValue_Int(shaderProg,
                    rshader->locations.planarOwnerIdLoc, ownerUpload);
            }
            if (rshader->locations.hasPlanarOwnerMapLoc >= 0)
                gX_Shader_SetValue_Int(shaderProg,
                    rshader->locations.hasPlanarOwnerMapLoc,
                    ownerMapReady ? 1 : 0);
            if (ownerMapReady
                && rshader->locations.planarOwnerMapLoc >= 0) {
                gX_Shader_SetValue_TextureSlot(shaderProg,
                    rshader->locations.planarOwnerMapLoc,
                    gfx->reflection.planarOwner.wrapper.rt.texture,
                    gX_GFX_TEXUNIT_PLANAR_OWNER_MAIN);
            }
        }
        gX_F32v3 worldReflectionNormal = model->params.reflectionNormal;
        gX_F32 worldReflectionDistance = model->params.reflectionPlaneHeight;
        if (!gfx_reflection_plane_world(model,
                &worldReflectionNormal, &worldReflectionDistance)) {
            worldReflectionNormal = (gX_F32v3){0.0f, 1.0f, 0.0f};
            worldReflectionDistance = 0.0f;
        }
        gX_Shader_SetValue_Int(shaderProg, rshader->locations.planarReflectionLoc,
            planarActive ? 1 : 0);
        if (rshader->locations.planarReflectionStrengthLoc >= 0)
            gX_Shader_SetValue_Float(shaderProg,
                rshader->locations.planarReflectionStrengthLoc,
                model->params.planarReflectionStrength);
        if (rshader->locations.planarWeightDebugLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg,
                rshader->locations.planarWeightDebugLoc,
                env->planarWeightDebug ? 1 : 0);
        if (rshader->locations.curvedNormalWeightLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg,
                rshader->locations.curvedNormalWeightLoc,
                env->curvedNormalWeight ? 1 : 0);
        if (rshader->locations.curvedDirDebugLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg,
                rshader->locations.curvedDirDebugLoc,
                env->curvedDirDebug ? 1 : 0);
        //opencode: non-planar reflection — per-fragment local plane + the
        //   global mirror plane the RT was rendered from. Uploaded for
        //   every planar-reflection model (its own plane matches the
        //   scene's mirror plane in the demo).
        if (rshader->locations.nonPlanarReflectionLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.nonPlanarReflectionLoc,
                (planarActive && model->params.nonPlanarReflection) ? 1 : 0);
        //ai: GX-I173 — the explicit curved path always gets the exact env
        //    projection; the hook is the gate's legacy-control witness only.
        gX_I1 curvedLegacyBox = env->curvedLegacyBox ? 1 : 0;
        gX_I1 curvedExactActive = planarActive
            && model->params.nonPlanarReflection && !curvedLegacyBox;
        if (rshader->locations.curvedExactBoxLoc >= 0) {
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.curvedExactBoxLoc,
                curvedLegacyBox ? 0 : 1);
        }
        if (rshader->locations.reflectionPlaneNormalLoc >= 0)
            gX_Shader_SetValue_V3(shaderProg, rshader->locations.reflectionPlaneNormalLoc,
                worldReflectionNormal);
        if (rshader->locations.reflectionPlaneHeightLoc >= 0)
            gX_Shader_SetValue_Float(shaderProg, rshader->locations.reflectionPlaneHeightLoc,
                worldReflectionDistance);
        if (rshader->locations.waveAmplitudeLoc >= 0)
            gX_Shader_SetValue_Float(shaderProg, rshader->locations.waveAmplitudeLoc,
                model->params.waveAmplitude);
        gX_Shader_SetValue_Float(shaderProg, rshader->locations.blendOpacityLoc,
            blendingThisDraw ? model->params.blendOpacity : 1.0f);
        //opencode: M1 - transparent roughness-alpha repair pass: emit
        //   ssrRoughness (standard.frag) while keeping pass-1 coverage.
        if (rshader->locations.roughnessAlphaLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.roughnessAlphaLoc,
                gfx->state.transparentRoughnessPass ? 1 : 0);
        
        //opencode: material colors combined with per-model albedo factor.
        //   The mesh material's albedoColor is multiplied by params.albedo so that
        //   per-model brightness control (set via add_model's albedo parameter) works
        //   for PBR and Phong paths alike. The file's baseColorFactor is
        //   respected as-is (a prior force-bright override to (200,200,200)
        //   for textureless/dark materials is removed: it destroyed
        //   legitimate dark materials - e.g. fixture.glb is pure
        //   black by design and rendered light gray. Dark-file complaints
        //   should be fixed per-model via params, not by clobbering).
        {
            gX_Color tint = model->params.useTopTint
                ? (gX_Color){255, 255, 255, 255}
                : model->params.albedoTint;
            gX_Color ac = gX_RendererGFX_AlbedoTint_Apply(
                meshmaterial->maps[gX_MATERIAL_MAP_ALBEDO].color,
                model->params.albedo, tint);
            gX_Shader_SetValue_Color(shaderProg, rshader->locations.albedoColorLoc, ac);
        }
        gX_Shader_SetValue_Color(shaderProg,rshader->locations.metalnessColorLoc,   meshmaterial->maps[gX_MATERIAL_MAP_METALNESS].color);
        
        //opencode: alpha blending GL state — opaque models MUST draw with blend
        //   OFF: the fragment alpha carries the SSR roughness (standard.frag
        //   writes ssrRoughness into finalColor.a) and any leftover blend would
        //   darken the draw by (1-roughness)
        gX_I1 blendWasEnabled = 0, depthMaskWas = 1;
        if (modelBlend) {
            blendWasEnabled = gX_RHI_IsEnabled(gX_RHI_BLEND);
            gX_RHI_GetBooleanv(gX_RHI_DEPTH_WRITEMASK, &depthMaskWas);
            gX_RHI_Enable(gX_RHI_BLEND);
            //opencode: M1 - roughness-alpha repair pass keeps RGB and
            //   replaces alpha (the per-material default below would
            //   clobber the pass blend funcs set by Draw_Transparent).
            if (gfx && gfx->state.glassRecordPass)
                gX_RHI_Blend_Func_Separate(gX_RHI_ONE, gX_RHI_ZERO,
                    gX_RHI_ONE, gX_RHI_ZERO);
            else if (repairBlend)
                gX_RHI_Blend_Func_Separate(gX_RHI_ZERO, gX_RHI_ONE,
                    gX_RHI_ONE, gX_RHI_ZERO);
            else
                gX_RHI_Blend_Func_Separate(gX_RHI_SRC_ALPHA, gX_RHI_ONE_MINUS_SRC_ALPHA, gX_RHI_SRC_ALPHA, gX_RHI_ONE_MINUS_SRC_ALPHA);
            gX_RHI_Depth_Write(0);
        } else {
            blendWasEnabled = gX_RHI_IsEnabled(gX_RHI_BLEND);
            gX_RHI_Disable(gX_RHI_BLEND);
        }
        if (gfx && gfx->state.glassRecordPass)
            gX_RHI_Depth_Write(0);
        
        //opencode: per-model texture binding via textureID[]/texturePurpose[] arrays
        gfx_model_bind_injected_maps(model, gfx, injectedMapIDs, &modelCubemap);
        //opencode: dynamic cubemap — override material cubemap for models with enableReflections.
        //   Planar models need it too: the projective fallback samples the
        //   env cubemap where the mirror camera cannot see (grazing angles);
        //   without this the sampler holds stale/black content there.
        gX_I32 reflectionSource = gX_REFLECTION_SOURCE_NONE;
        gX_F32 reflectionBlendB = 0.0f;
        //ai: GX-I176 C03 — a stale face set is not a reflection source.
        gX_I1 dynamicCurrent = gfx
            && gfx->reflection.cubeUpdatedThisFrame
            && gfx->reflection.dynamicCubemap.id > 0;
        if (gfx && (model->params.enableReflections || model->params.planarReflection)
            && (gfx->reflection.cubeReady || dynamicCurrent)) {
            //opencode: probe grid MVP-1.5 — direct AND planar consumers bind
            //   the nearest baked probe instead of the mirror-camera capture;
            //   the shared cubemap slot needs no new texture units and the
            //   box projection consumes the probe position unmodified. The
            //   planar branch blends mirror-RT by confidence and falls back
            //   to this cubemap at grazing angles — exactly where the
            //   mirror-camera parallax error is worst, so probes help most.
            //opencode: MVP-2 blend — second-nearest probe on unit 31 with a
            //   distance-crossfade weight (GX_PROBE_BLEND=0 restores nearest-
            //   only). Kills the reflection seam between models bound to
            //   different probes and the pop on moving-consumer handoff.
            gX_I1 useProbe = false;
            gX_F32v3 probeCenter = {0.0f, 0.0f, 0.0f};
            gX_Texture probeCubeB = {0};
            gX_F32v3 probeCenterB = {0.0f, 0.0f, 0.0f};
            gX_F32 probeBlendB = 0.0f;
            gX_I1 debugProbeOverride = false;
            if (gfx->reflection.probesReady
                && gfx->reflection.probeCount > 0) {
                gX_F32 bestD = -1.0f;
                gX_F32 bestD2 = -1.0f;
                gX_Texture bestTex = {0};
                gX_F32v3 bestC = {0.0f, 0.0f, 0.0f};
                for (gX_U32 pi = 0; pi < gfx->reflection.probeCount; pi++) {
                    gX_RendererGFX_Probe *probe = &gfx->reflection.probes[pi];
                    if (!probe->baked || probe->cube.id == 0) continue;
                    gX_F32v3 delta = gX_F32v3_Sub(model->params.pos, probe->pos);
                    gX_F32 dist = gX_F32v3_Length(delta);
                    if (!useProbe || dist < bestD) {
                        //opencode: demote the old nearest — it is a
                        //   second-best candidate, not automatically second.
                        if (useProbe && (bestD2 < 0.0f || bestD < bestD2)) {
                            bestD2 = bestD;
                            probeCubeB = bestTex;
                            probeCenterB = bestC;
                        }
                        bestD = dist;
                        bestTex = probe->cube;
                        bestC = probe->pos;
                        useProbe = true;
                    } else if (bestD2 < 0.0f || dist < bestD2) {
                        bestD2 = dist;
                        probeCubeB = probe->cube;
                        probeCenterB = probe->pos;
                    }
                }
                gX_RendererGFX_Probe *debugProbe = gfx_probe_debug_select(gfx);
                if (debugProbe) {
                    bestTex = debugProbe->cube;
                    bestC = debugProbe->pos;
                    bestD2 = -1.0f;
                    probeCubeB = (gX_Texture){0};
                    probeCenterB = debugProbe->pos;
                    useProbe = true;
                    debugProbeOverride = true;
                }
                if (useProbe) {
                    probeCenter = bestC;
                    modelCubemap = bestTex;
                }
                //opencode: crossfade width in meters (probe spacing is 6m):
                //   0.5/0.5 at equidistance, pure nearest beyond the width.
                gX_I1 blendOn = env->probeBlendOn ? 1 : 0;
                if (blendOn && !debugProbeOverride && useProbe
                    && bestD2 >= 0.0f && probeCubeB.id > 0) {
                    gX_F32 t = (bestD2 - bestD) / 3.0f;
                    if (t < 0.0f) t = 0.0f;
                    if (t > 1.0f) t = 1.0f;
                    probeBlendB = 0.5f * (1.0f - t);
                }
            }
            if (useProbe) {
                gX_Shader_SetValue_V3(shaderProg, rshader->locations.cubePosLoc, probeCenter);
                if (rshader->locations.cubeMapBLoc >= 0 && probeBlendB > 0.0f)
                    gX_Shader_SetValue_CubemapSlot(shaderProg, rshader->locations.cubeMapBLoc,
                        probeCubeB, gX_GFX_TEXUNIT_PROBE_B);
                if (rshader->locations.cubePosBLoc >= 0)
                    gX_Shader_SetValue_V3(shaderProg, rshader->locations.cubePosBLoc, probeCenterB);
            } else if (dynamicCurrent) {
                modelCubemap = gfx->reflection.dynamicCubemap;
                //ai: GX-I173/GX-I176 C03 — the dynamic cube was captured from
                //    the producer's origin. Use that origin for every consumer;
                //    GX_T_DYNAMIC_LEGACY_ORIGIN=1 keeps the old per-receiver
                //    gameplay-camera reconstruction as the control.
                gX_I1 globalCorrect = env->probeTraceBoxCorrect ? 1 : 0;
                gX_I1 legacyOrigin = env->dynamicLegacyOrigin ? 1 : 0;
                gX_F32v3 cubeCenter;
                gX_I1 usedLegacy = 0;
                if (curvedExactActive || globalCorrect || !legacyOrigin) {
                    cubeCenter = gfx->reflection.dynamicCapturePosition;
                } else {
                    usedLegacy = 1;
                    cubeCenter = camera.camera3D.position;
                    gX_F32 d = gX_F32v3_Dot(cubeCenter, worldReflectionNormal)
                        - worldReflectionDistance;
                    cubeCenter = gX_F32v3_Sub(cubeCenter,
                        gX_F32v3_MulScalar(worldReflectionNormal, 2.0f * d));
                }
                gX_Shader_SetValue_V3(shaderProg, rshader->locations.cubePosLoc,
                    cubeCenter);
                if (env->dynamicOriginTrace)
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "DYNAMIC_ORIGIN: frame=%llu model=%s current=%d "
                        "legacy=%d recorded=(%.4f,%.4f,%.4f) "
                        "used=(%.4f,%.4f,%.4f)",
                        (unsigned long long)maindata.frameCount, model->path,
                        dynamicCurrent ? 1 : 0, usedLegacy,
                        gfx->reflection.dynamicCapturePosition.x,
                        gfx->reflection.dynamicCapturePosition.y,
                        gfx->reflection.dynamicCapturePosition.z,
                        cubeCenter.x, cubeCenter.y, cubeCenter.z);
            } else if (env->dynamicOriginTrace)
            {
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "DYNAMIC_ORIGIN: frame=%llu model=%s current=0 "
                    "legacy=0 recorded=(%.4f,%.4f,%.4f) used=(0,0,0)",
                    (unsigned long long)maindata.frameCount, model->path,
                    gfx->reflection.dynamicCapturePosition.x,
                    gfx->reflection.dynamicCapturePosition.y,
                    gfx->reflection.dynamicCapturePosition.z);
            }
            if (rshader->locations.probeBlendBLoc >= 0)
                gX_Shader_SetValue_Float(shaderProg, rshader->locations.probeBlendBLoc, probeBlendB);
            if (rshader->locations.cubeSizeLoc >= 0)
                gX_Shader_SetValue_V3(shaderProg, rshader->locations.cubeSizeLoc,
                    (gX_F32v3){50.0f, 12.0f, 50.0f});
            gfx_probe_sky_upload(shaderProg, gfx,
                modelCubemap.id,
                probeCubeB.id);
            //ai: GX-I162 — forward source tier for the trace/debug palette.
            if (model->params.planarReflection)
                reflectionSource = gX_REFLECTION_SOURCE_PLANAR;
            else if (useProbe)
                reflectionSource = probeBlendB > 0.5f
                    ? gX_REFLECTION_SOURCE_PROBE_B
                    : gX_REFLECTION_SOURCE_PROBE_A;
            else
                reflectionSource = gX_REFLECTION_SOURCE_DYNAMIC;
            reflectionBlendB = probeBlendB;
        }
        if (reflectionSource == gX_REFLECTION_SOURCE_NONE) {
            if (model->params.planarReflection)
                reflectionSource = gX_REFLECTION_SOURCE_PLANAR;
            else if (model->params.enableReflections)
                reflectionSource = gX_REFLECTION_SOURCE_SKY_LUT;
        }
        if (rshader->locations.reflectionSourceLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg,
                rshader->locations.reflectionSourceLoc, reflectionSource);
        {
            if (env->reflectionTraceActive
                && maindata.frameCount == env->reflectionTraceFrame)
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "REFLECTION_SOURCE: frame=%llu model=%s source=%s blend=%.3f",
                    (unsigned long long)maindata.frameCount,
                    (const char *)model->path,
                    (const char *)gX_RendererGFX_ReflectionSource_Name(
                        reflectionSource), reflectionBlendB);
        }
        //opencode: refractive material — bind bgTex sampler (dedicated unit 23
        //   to avoid conflict with SSAO blur which also uses TEXUNIT_AUX=20).
        if (model->params.enableRefraction && gfx->debugVis.refractionReady
            && gfx->debugVis.refractionBg.wrapper.loadingState.loaded) {
            gX_Shader_SetValue_TextureSlot(shaderProg, rshader->locations.bgTexLoc,
                gfx->debugVis.refractionBg.wrapper.rt.texture, gX_GFX_TEXUNIT_REFRACTION);
        }
        //opencode: planar reflection — bind reflection RT + mirrored MVP
        //   (two-mirror pair slabs sample their own fresh bounce; legacy
        //   single-plane scenes keep the shared planar RT exactly).
        if (planarActive) {
            gX_Texture planeTex = {0};
            gX_Matrix planeMvp = gX_Matrix_Identity();
            gX_I1 planeReady = 0;
            if (planarPairActive) {
                gX_I32 tag = model->params.mirrorPair - 1;
                if (tag < 0) tag = 0;
                if (tag > 1) tag = 1;
                planeTex = gX_RendererGFX_Mirror_FreshTex(gfx, tag);
                planeMvp = gX_RendererGFX_Mirror_FreshMvp(gfx, tag);
                planeReady = planeTex.id > 0;
            } else if (planarBounceActive) {
                planeTex = gfx->reflection.planarBounce.wrapper.rt.texture;
                planeMvp = gfx->reflection.planarBounceMvp;
                planeReady = planeTex.id > 0;
            } else if (planarCaptureValid) {
                planeTex = planarCapture.color;
                planeMvp = planarCapture.mvp;
                planeReady = planeTex.id > 0;
            }
            if (planeReady) {
                gX_Shader_SetValue_TextureSlot(shaderProg,
                    rshader->locations.reflTexLoc, planeTex,
                    gX_GFX_TEXUNIT_REFLECTION);
                gX_Shader_SetValue_Matrix(shaderProg,
                    rshader->locations.reflMVPLoc, planeMvp);
                gX_Texture planeDepth = {0};
                if (planarBounceActive && !bounceLegacyDepth) {
                    planeDepth.id = gfx->reflection.planarBounceDepthTex;
                    planeDepth.width =
                        (gX_I32)gfx->reflection.planarBounceDepthWidth;
                    planeDepth.height =
                        (gX_I32)gfx->reflection.planarBounceDepthHeight;
                } else {
                    planeDepth.id = planarCapture.depthTex;
                    planeDepth.width = (gX_I32)planarCapture.width;
                    planeDepth.height = (gX_I32)planarCapture.height;
                }
                if (env->planarBindTrace)
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "PLANAR_BIND_DEPTH: frame=%llu plane=%d pair=%d "
                        "bounce=%d color=%u depth=%u first=%u legacy=%d",
                        (unsigned long long)maindata.frameCount, planarPlane,
                        planarPairActive ? 1 : 0, planarBounceActive ? 1 : 0,
                        planeTex.id, planeDepth.id, planarCapture.depthTex,
                        (planarBounceActive && bounceLegacyDepth) ? 1 : 0);
                if (rshader->locations.planarDepthMapLoc >= 0
                    && planeDepth.id > 0)
                    gX_Shader_SetValue_TextureSlot(shaderProg,
                        rshader->locations.planarDepthMapLoc, planeDepth,
                        gX_GFX_TEXUNIT_PLANAR_DEPTH_MAIN);
                if (rshader->locations.hasPlanarDepthLoc >= 0)
                    gX_Shader_SetValue_Int(shaderProg,
                        rshader->locations.hasPlanarDepthLoc,
                        planeDepth.id > 0 ? 1 : 0);
            } else {
                //ai: fail closed rather than sampling a stale/default mirror.
                gX_Shader_SetValue_Int(shaderProg,
                    rshader->locations.planarReflectionLoc, 0);
            }
        }
        //opencode: SSAO map binding — RAW GL (raylib's SetShaderValueTextureSlot only
    //   supports units 0-11 via rlSetTexture; the SSAO unit is 12, so the raylib
    //   path silently failed and the sampler read texture 0 = white → SSAO was a
    //   no-op). Bind the texture on the unit directly and set the sampler to it.
        if (gfx && gfx->state.ENABLE_SSAO && gfx->ssao.blurMap.wrapper.loadingState.loaded) {
            gX_Texture ssaoTex = gfx->ssao.blurMap.wrapper.rt.texture;
            if (rshader->locations.ssaoMapLoc >= 0) {
                gX_RHI_Tex_BindOnUnit(ssaoTex.id, gX_GFX_TEXUNIT_SSAO);
                gX_RHI_Shader_Use(shaderProg.id);
                gX_RHI_UniformInt(rshader->locations.ssaoMapLoc, gX_GFX_TEXUNIT_SSAO);
            }
        }
        //opencode: gloss map texture binding — look up texture from heap by glossMapID
        if (model->params.hasGlossMap && model->params.glossMapID >= 0) {
            gX_RendererGFX_Texture *glossTex = gX_Heap_SeekPtr_Index(&gfx->textures,
                (gX_U32)model->params.glossMapID);
            if (glossTex && gfx->textures.meta[model->params.glossMapID].USED) {
                gX_Shader_SetValue_TextureSlot(shaderProg, rshader->locations.glossMapLoc,
                    glossTex->wrapper.texture, gX_GFX_TEXUNIT_GLOSS);
            }
        }
        
        //opencode: attach the draw shader BEFORE the maps loop — the loop
        //   reads sampler locs from meshmaterial->shader.locs[15+mi], which
        //   only holds the GFX sampler mapping (BindTextureUniforms) after
        //   attach. Pre-attach it holds the loader's raylib-default locs,
        //   so frame 1 wrote unit ints into foreign uniforms (apitrace:
        //   loc1=viewPosition <- 0, GL_INVALID_OPERATION 1x/run).
        if (depthMode) gX_Model_AttachShader(&m, gfx->depth.shader);
        else gX_Model_AttachShader(&m, gfx->shader.shader);
        if (!depthMode) gfx_probe_trace_upload(shaderProg);
#if defined(GX_PROBE_COVERAGE_EXPERIMENT)
        if (!depthMode) gfx_probe_proxy_upload(shaderProg, gfx);
#endif

        //opencode: static lightmap sampler — unit 26 is outside raylib's
        //   rlSetTexture 0-11 helper range, so bind it through the RHI after
        //   activating the final draw program. Invalid or unloaded IDs keep
        //   the shader gate off and cannot consume stale texture state.
        {
            gX_I1 lightmapBound = 0;
            if (!depthMode && lightmapEnabled
                && model->params.lightmapID >= 0
                && (gX_U32)model->params.lightmapID < gfx->textures.amount
                && gfx->textures.meta[model->params.lightmapID].USED) {
                gX_RendererGFX_Texture *lightmap = gX_Heap_SeekPtr_Index(&gfx->textures,
                    (gX_U32)model->params.lightmapID);
                if (lightmap && lightmap->wrapper.loadingState.loaded
                    && lightmap->wrapper.texture.id > 0
                    && rshader->locations.lightmapMapLoc >= 0) {
                    if (gfx->lightmapSampler) {
                        gX_RHI_Sampler_Bind(gX_GFX_TEXUNIT_LIGHTMAP,
                            gfx->lightmapSampler);
                        lightmapSamplerBound = 1;
                        gX_RHI_Tex_BindOnUnit(lightmap->wrapper.texture.id,
                            gX_GFX_TEXUNIT_LIGHTMAP);
                        gX_RHI_Shader_Use(shaderProg.id);
                        gX_RHI_UniformInt(rshader->locations.lightmapMapLoc,
                            gX_GFX_TEXUNIT_LIGHTMAP);
                        lightmapBound = 1;
                    }
                }
            }
            if (!lightmapBound && rshader->locations.hasLightmapLoc >= 0) {
                gX_RHI_Shader_Use(shaderProg.id);
                gX_RHI_UniformInt(rshader->locations.hasLightmapLoc, 0);
            }
        }

        //opencode: bind material map textures — bindless or unit-based
        {
            for (int mi = 0; mi < gX_GFX_MAX_MATERIAL_MAPS; mi++) {
                gX_Texture matTex = (mi == gX_MATERIAL_MAP_CUBEMAP)
                    ? modelCubemap : meshmaterial->maps[mi].texture;
                if (mi <= gX_MATERIAL_MAP_HEIGHT && injectedMapIDs[mi] > 0)
                    matTex.id = injectedMapIDs[mi];
                gX_U32 texId = matTex.id;
                if (texId == 0) continue;
                gX_I32 loc = meshmaterial->shader.locs[15 + mi];
                if (loc < 0) continue;
#if defined(GX_BINDLESS_SUPPORTED)
                //opencode: bindless material-map path — deliberately compiled
                //   out (GX_BINDLESS_SUPPORTED undefined everywhere): the
                //   bindless loop was skipped for model-loaded textures not in
                //   the GFX texture heap, leaving all samplers at unit 0 and
                //   dark models (session 2026-07-23). The unit-based loop below
                //   is the active path. Bindless machinery lives in RHI
                //   (rhi_bindless.c) for future re-enablement.
                if (gX_BindlessSupported) {
                    GX_HEAP_FOREACH(gfx->textures, gX_RendererGFX_Texture, t) {
                        if (t->wrapper.texture.id == texId &&
                            t->wrapper.bindlessHandle != 0) {
                            gX_Shader_SetValue_Handle64(shaderProg, loc,
                                t->wrapper.bindlessHandle);
                            break;
                        }
                    }
                } else
#endif
                {
                    //opencode: cube-target maps (env cubemap override) must
                    //   bind as GL_TEXTURE_CUBE_MAP — the 2D bind fails with
                    //   GL_INVALID_OPERATION (target mismatch), the sampler
                    //   reads black, and ENABLE_REFLECTIONS models show zero
                    //   response (slab A/B byte-identical, apitrace-proven).
                    if (mi == gX_MATERIAL_MAP_CUBEMAP
                        || mi == gX_MATERIAL_MAP_IRRADIANCE
                        || mi == gX_MATERIAL_MAP_PREFILTER)
                        gX_Shader_SetValue_CubemapSlot(shaderProg, loc, matTex, mi);
                    else
                        gX_Shader_SetValue_TextureSlot(shaderProg, loc, matTex, mi);
                }
            }
        }

        //opencode: build SRT matrix from params (scale → rotate → translate, origin at model center)
        //   gX_Matrix_Multiply computes left·right = right @ left in standard notation,
        //   so S·R·T in gxmath code = T * R * S in standard column vector convention (correct).
        gX_Matrix s_mat = gX_Matrix_Scale(model->params.scale.x, model->params.scale.y, model->params.scale.z);
        gX_Matrix r_mat = gX_Matrix_RotateXYZ((gX_F32v3){
            model->params.rotation.x * gX_DEG2RAD,   // deg2rad
            model->params.rotation.y * gX_DEG2RAD,
            model->params.rotation.z * gX_DEG2RAD
        });
        gX_Matrix t_mat = gX_Matrix_Translate(model->params.pos.x, model->params.pos.y, model->params.pos.z);
        gX_Matrix trs = gX_Matrix_Multiply(s_mat, r_mat);   // S·R = R @ S
        trs = gX_Matrix_Multiply(trs, t_mat);                 // (S·R)·T = T @ R @ S
        gX_Matrix savedTransform = m.transform;
        m.transform = trs;

        //opencode: upload per-model matrix uniforms via cached locations.
        //   CRITICAL: in depthMode, the model is drawn with gfx->depth.shader
        //   (attached below), not the main shader. We must upload matModel to
        //   the depth shader or it remains zero → all vertices clipped → empty
        //   shadow map → ENABLE_SHADOWS toggles have zero visual effect.
        if (depthMode) {
            gX_Shader depthShader = gfx->depth.shader;
            //opencode: enable depth shader and upload uniforms via RHI wrappers.
            //   Locations cached once per program id — glGetUniformLocation per
            //   model per draw was ~2 driver round-trips x N models x 2 passes.
            gX_RHI_Shader_Use((gX_U32)depthShader.id);
            static gX_U32 cachedDepthProg = 0;
            static gX_I32 cachedMatModelLoc = -1;
            static gX_I32 cachedLightSpaceLoc = -1;
            static gX_I32 cachedBoneMatricesLoc = -1;
            static gX_I32 cachedUseSkinningLoc = -1;
            if (cachedDepthProg != depthShader.id) {
                cachedDepthProg = depthShader.id;
                cachedMatModelLoc = gX_RHI_GetUniformLocation((gX_U32)depthShader.id, "matModelDepth");
                cachedLightSpaceLoc = gX_RHI_GetUniformLocation((gX_U32)depthShader.id, "matLightSpace");
                cachedBoneMatricesLoc = gX_RHI_GetUniformLocation((gX_U32)depthShader.id, "boneMatrices");
                cachedUseSkinningLoc = gX_RHI_GetUniformLocation((gX_U32)depthShader.id, "gX_UseSkinning");
                g_depthSkinningSwitchLoc = cachedUseSkinningLoc;
            }
            if (cachedMatModelLoc >= 0)
                gX_RHI_UniformMatrix(cachedMatModelLoc, 1, 1, &m.transform.m0);
            if (cachedLightSpaceLoc >= 0)
                gX_RHI_UniformMatrix(cachedLightSpaceLoc, 1, 1, &gfx->sun.camera.viewProjection.m0);
            //opencode: GPU skinning in the depth pass — animated models must
            //   cast posed shadows, not bind-pose ones. The backend's per-mesh
            //   switch refines the model-level flag.
            if (cachedBoneMatricesLoc >= 0) {
                gX_I32 sourceBones = model->model.skeleton.boneCount;
                gX_I32 boneCount = sourceBones;
                gX_I32 uploadCap = gfx_model_bone_upload_cap();
                if (boneCount > uploadCap)
                    boneCount = uploadCap;
                //opencode: per-model trace at a settled frame — a global cap
                //   let unskinned scene models consume the budget before the
                //   rigged model was drawn.
                if (maindata.frameCount >= 60 && maindata.frameCount <= 62
                    && sourceBones > 0 && env->skinTrace)
                {
                    const char *name = (const char *)gX_Path_Basename(model->path);
                    gX_TraceLog(gX_LOG_INFO,
                        "GX_SKIN_TRACE: pass=depth model=%s bones=%d uploaded=%d cap=%d",
                        name, sourceBones, boneCount, uploadCap);
                }
                if (boneCount > 0 && model->model.boneMatrices)
                    gX_RHI_UniformMatrix(cachedBoneMatricesLoc,
                        (gX_U32)boneCount, 1, &model->model.boneMatrices[0].m0);
                if (cachedUseSkinningLoc >= 0)
                    gX_RHI_UniformInt(cachedUseSkinningLoc,
                        (boneCount > 0 && model->model.boneMatrices) ? 1 : 0);
            }
        } else {
            if (rshader->locations.matModelLoc >= 0)
                gX_Shader_SetValue_Matrix(shaderProg, rshader->locations.matModelLoc, m.transform);
            if (rshader->locations.gX_ModelMatrixLoc >= 0)
                gX_Shader_SetValue_Matrix(shaderProg, rshader->locations.gX_ModelMatrixLoc, m.transform);
            if (rshader->locations.matNormalLoc >= 0) {
                gX_Matrix normalMat = gX_Matrix_Transpose(gX_Matrix_Invert(m.transform));
                gX_Shader_SetValue_Matrix(shaderProg, rshader->locations.matNormalLoc, normalMat);
            }
            //opencode: GPU skinning — the renderer draws meshes directly (not
            //   through raylib's model path), so the bone matrices are uploaded
            //   here; the backend sets the per-mesh switch at mesh draw time.
            if (rshader->locations.boneMatricesLoc >= 0) {
                gX_I32 sourceBones = model->model.skeleton.boneCount;
                gX_I32 boneCount = sourceBones;
                gX_I32 uploadCap = gfx_model_bone_upload_cap();
                if (boneCount > uploadCap)
                    boneCount = uploadCap;
                //opencode: per-model trace at a settled frame (see the depth
                //   path note); the gate keys on model=skinprobe80.glb.
                if (maindata.frameCount >= 60 && maindata.frameCount <= 62
                    && sourceBones > 0 && env->skinTrace)
                {
                    const char *name = strrchr((const char *)model->path, '/');
                    gX_TraceLog(gX_LOG_INFO,
                        "GX_SKIN_TRACE: pass=main model=%s bones=%d uploaded=%d cap=%d",
                        name ? name + 1 : (const char *)model->path,
                        sourceBones, boneCount, uploadCap);
                }
                if (boneCount > 0 && model->model.boneMatrices)
                    gX_RHI_UniformMatrix(rshader->locations.boneMatricesLoc,
                        (gX_U32)boneCount, 1, &model->model.boneMatrices[0].m0);
                if (rshader->locations.gX_UseSkinningLoc >= 0)
                    gX_RHI_UniformInt(rshader->locations.gX_UseSkinningLoc,
                        (boneCount > 0 && model->model.boneMatrices) ? 1 : 0);
            }
        }

        //opencode: wireframe mode — switch to line rendering when enabled.
        //   Only affects the opaque (non-depth) pass; shadow maps stay filled.
        gX_I1 wireframe = (!depthMode && gfx && gfx->state.ENABLE_WIREFRAME);
        if (wireframe) gX_RHI_PolygonMode(gX_RHI_FRONT_AND_BACK, gX_RHI_LINE);

        //opencode: hardware instancing — draw N copies with per-instance transforms
        if (!depthMode && gfx && gX_GL.hasInstancing
            && gfx->state.ENABLE_INSTANCING && model->params.instanceCount > 0
            && !gfx->state.glassRecordPass) {
            gX_U32 n = model->params.instanceCount;
            gX_U32 instanceLimit = gfx_model_instance_limit();
            if (n > instanceLimit) {
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "instanceCount %u clamped to %u (shader uniform array limit)",
                    (gX_U32)model->params.instanceCount, instanceLimit);
                n = instanceLimit;
            }
            gX_Matrix xforms[64];
            gX_I32 side = (gX_I32)ceilf(sqrtf((gX_F32)n));
            gX_F32 spacing = 1.5f;
            gX_F32v3 basePos = model->params.pos;
            for (gX_U32 ii = 0; ii < n; ii++) {
                gX_I32 ix = (gX_I32)ii % side;
                gX_I32 iz = (gX_I32)ii / side;
                gX_F32v3 instancePos = {basePos.x + (gX_F32)(ix - side/2) * spacing,
                                         basePos.y,
                                         basePos.z + (gX_F32)(iz - side/2) * spacing};
                gX_Matrix s = gX_Matrix_Scale(model->params.scale.x, model->params.scale.y, model->params.scale.z);
                gX_Matrix r = gX_Matrix_RotateXYZ((gX_F32v3){
                    model->params.rotation.x * gX_DEG2RAD,
                    model->params.rotation.y * gX_DEG2RAD,
                    model->params.rotation.z * gX_DEG2RAD});
                gX_Matrix t = gX_Matrix_Translate(instancePos.x, instancePos.y, instancePos.z);
                xforms[ii] = gX_Matrix_Multiply(s, r);
                xforms[ii] = gX_Matrix_Multiply(xforms[ii], t);
            }
            if (!gfx_model_draw_instanced(gfx, model, n, xforms,
                injectedMapIDs, modelCubemap))
                accepted = 0;
        } else {

        //ai: cache per-draw map and surface state so multi-material GLBs do
        //   not inherit mesh-zero samplers or issue redundant uniform uploads.
        gX_U32 boundMaps[gX_MATERIAL_MAP_HEIGHT + 1] = {0};
        gX_I32 boundMapFlags = -1;
        gX_Color boundAlbedo = gX_RendererGFX_AlbedoTint_Apply(
            meshmaterial->maps[gX_MATERIAL_MAP_ALBEDO].color,
            model->params.albedo, model->params.useTopTint
                ? (gX_Color){255, 255, 255, 255} : model->params.albedoTint);
        gX_F32 boundRoughness = model->params.roughness;
        gX_F32 boundMetalness = model->params.metalness;
        gX_RendererGFX_Shader *mapShader = depthMode ? &gfx->depth : &gfx->shader;
        gX_Shader mapProgram = mapShader->shader;
        gX_I1 MeshCulling = !depthMode && gfx->state.ENABLE_FRUSTUM_CULLING
            && !gfx->state.ENABLE_TAA && !gfx->state.ENABLE_REFLECTIONS
            && !model->ownsMesh && isfinite(model->params.waveAmplitude)
            && model->params.waveAmplitude == 0.0f
            && camera.render3D.projection == gX_CAMERA_PERSPECTIVE;
        gX_Matrix MeshMVP = {0};
        if (MeshCulling)
        {
            extern gX_Camera camera;
            gfx_model_mesh_bounds_ensure(model);
            gX_Matrix View = camera.renderView;
            gX_Matrix Projection = gX_Matrix_Perspective(camera.render3D.fovy * gX_DEG2RAD,
                (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight,
                camera.frustum.near, camera.frustum.far);
            MeshMVP = gX_Matrix_Multiply(m.transform, View);
            MeshMVP = gX_Matrix_Multiply(MeshMVP, Projection);
            MeshCulling = model->meshBounds != NULL;
            model->frustumVisible = 1;
            model->lastVisible = 1;
        }
        //ai: one shared primitive traversal keeps GLB material resolution and draw state in sync.
        gX_I1 BlendedMaterials = !depthMode && model->glbData
            && model->glbData->hasBlendedMaterials;
        gX_I1 pBlend = 0;
        gX_I1 pDepthMask = 1;
        if (BlendedMaterials) {
            pBlend = gX_RHI_IsEnabled(gX_RHI_BLEND);
            gX_RHI_GetBooleanv(gX_RHI_DEPTH_WRITEMASK, &pDepthMask);
        }
        gX_I1 blendOn = 0;
        gX_I1 receiverOverride = 0;
        gX_I1 HaveOpacity = 0;
        gX_F32 PreviousOpacity = 0.0f;
        if (BlendedMaterials && rshader->locations.roughnessAlphaLoc >= 0)
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.roughnessAlphaLoc,
                (gfx && gfx->state.transparentRoughnessPass) ? 1 : 0);
        for (gX_I32 mi = 0; mi < m.meshCount; mi++) {
            if (MeshCulling && gfx_mesh_bounds_outside(model->meshBounds + mi * 6, MeshMVP)) continue;
#ifndef GX_LEAN_RELEASE
            if (mi == 0 && gfx_model_zero_vao_forced(gfx, depthMode)) {
                accepted = 0;
                continue;
            }
#endif
            if (m.meshes[mi].vaoId == 0) {
                accepted = 0;
                continue;
            }
            if (!BlendedMaterials
                && (model->params.materialOverrideCount > 0
                    || model->params.emissiveMaterial[0] != '\0')
                && !model->params.emissiveMeshActive
                && !model->params.materialSurfaceActive
                && !model->params.materialAlbedoMapActive
                && !model->params.materialEmissiveMapActive)
                gX_RendererGFX_Model_MeshEmissiveScan(model);
            gX_I32 matIdx = m.meshMaterial ? m.meshMaterial[mi] : 0;
            if (matIdx < 0 || matIdx >= m.materialCount) matIdx = 0;
            gX_Material *meshMat = meshmaterial;
            if ((m.meshMaterial || BlendedMaterials) && matIdx < m.materialCount)
                meshMat = &m.materials[matIdx];
            gX_F32 bFac = 1.0f;
            //ai: alpha-test state resets per primitive, independent of blend scheduling.
            gX_I1 AlphaTest = model->params.enableAlphaTest;
            gX_F32 AlphaCutoff = model->params.alphaCutoff;
            gX_I32 glbMode = 0;
            gX_F32 glbCutoff = 0.5f;
            if (!AlphaTest && gfx_model_mesh_glb_alpha(model, mi,
                    &glbMode, &glbCutoff, NULL) && glbMode == 1)
            {
                AlphaTest = 1;
                AlphaCutoff = glbCutoff;
            }
            gX_Shader_SetValue_Int(shaderProg, rshader->locations.enableAlphaTestLoc, AlphaTest);
            gX_Shader_SetValue_Float(shaderProg, rshader->locations.alphaCutoffLoc, AlphaCutoff);
            gX_I1 primitiveBlend = gfx_model_mesh_primitive_blend(
                model, mi, &bFac);
            gX_I1 needBlend = !depthMode && primitiveBlend;
            gX_F32 Opacity = needBlend ? bFac : 1.0f;
            if (!depthMode && (primitiveBlend || receiverOverride)) {
                if (rshader->locations.receiveSSRLoc >= 0)
                    gX_Shader_SetValue_Int(shaderProg,
                        rshader->locations.receiveSSRLoc,
                        primitiveBlend ? 0 : receiveSSR);
                if (rshader->locations.planarReflectionLoc >= 0)
                    gX_Shader_SetValue_Int(shaderProg,
                        rshader->locations.planarReflectionLoc,
                        primitiveBlend ? 0 : (planarActive ? 1 : 0));
                if (rshader->locations.nonPlanarReflectionLoc >= 0)
                    gX_Shader_SetValue_Int(shaderProg,
                        rshader->locations.nonPlanarReflectionLoc,
                        primitiveBlend ? 0
                            : ((planarActive
                                && model->params.nonPlanarReflection) ? 1 : 0));
                receiverOverride = primitiveBlend;
            }
            gX_I1 prepassSkip = depthMode
                || (gfx && (gfx->ssr.normalPass || gfx->ssr.materialPass))
                || (gfx && gfx->reflection.planarOwnerPass);
            if (prepassSkip && primitiveBlend) {
#ifndef GX_LEAN_RELEASE
                if (gfx && (gfx->ssr.normalPass || gfx->ssr.materialPass)
                    && env->reflectionPrepassTrace)
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "REFLECTION_PREPASS_EXCLUDE: frame=%llu path=%s "
                        "mesh=%d pass=%s",
                        (unsigned long long)maindata.frameCount,
                        model->path, mi,
                        gfx->ssr.normalPass ? "normal" : "material");
#endif
                continue;
            }
            if (BlendedMaterials && (!HaveOpacity || PreviousOpacity != Opacity))
            {
                gX_Shader_SetValue_Float(shaderProg, rshader->locations.blendOpacityLoc, Opacity);
                PreviousOpacity = Opacity;
                HaveOpacity = 1;
            }
            gX_Color meshAlbedo = meshMat->maps
                ? meshMat->maps[gX_MATERIAL_MAP_ALBEDO].color
                : (gX_Color){200, 200, 200, 255};
            if (!depthMode) gX_RendererGFX_Model_MeshSurface(model, shaderProg,
                meshAlbedo,
                rshader->locations.albedoColorLoc, rshader->locations.roughnessLoc,
                rshader->locations.metalnessFactorLoc, mi, &boundAlbedo,
                &boundRoughness, &boundMetalness);
            gX_RendererGFX_Model_MeshEmissive(model, shaderProg,
                rshader->locations.emissiveFactorLoc, rshader->locations.emissiveColorLoc, mi);
#ifndef GX_LEAN_RELEASE
            //ai: read-only opt-in draw-state diagnostic; no uniform uploads or shader changes.
            if (!depthMode && maindata.frameCount == 60 && env->materialUniformTrace)
            {
                const gX_I8 *Names[] = {"emissiveFactor", "emissiveColor", "enablePhong",
                    "usePBR", "hasLightmap", "enableReflections", "enableRefraction",
                    "hasAlbedoMap", "albedoColor", "enableAlphaTest",
                    "alphaCutoff", "blendOpacity"};
                gX_I32 TraceMaterial = model->glbData
                    ? gfx_glb_material_index(matIdx, m.materialCount,
                        model->glbData->sourceMaterialCount) : -1;
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "MATERIAL_UNIFORM_TRACE: path=%s mesh=%d native=%u "
                    "source=%d needBlend=%d opacity=%g receiveSSR=%d "
                    "planar=%d albedoTexture=%u",
                    model->path, mi, (gX_U32)matIdx, TraceMaterial, needBlend, Opacity,
                    primitiveBlend ? 0 : receiveSSR,
                    primitiveBlend ? 0 : (planarActive ? 1 : 0),
                    meshMat->maps ? meshMat->maps[gX_MATERIAL_MAP_ALBEDO].texture.id : 0);
                for (gX_U32 TraceIndex = 0; TraceIndex < sizeof(Names) / sizeof(Names[0]); TraceIndex++)
                {
                    gX_I32 TraceLoc = gX_Shader_GetLocation(shaderProg, Names[TraceIndex]);
                    gX_F32 Values[4] = {0};
                    if (TraceLoc < 0) continue;
                    gX_RHI_GetUniformfv(shaderProg.id, TraceLoc,
                        TraceIndex == 1 ? 4 : 1, Values);
                    gX_TraceLog_GFX(gX_LOG_NOTICE,
                        "MATERIAL_UNIFORM_TRACE: path=%s mesh=%d uniform=%s value=%g,%g,%g,%g",
                        model->path, mi, Names[TraceIndex], Values[0], Values[1], Values[2], Values[3]);
                }
            }
#endif
            if (needBlend && !blendOn) {
                gX_RHI_Enable(gX_RHI_BLEND);
                if (gfx && gfx->state.glassRecordPass)
                    gX_RHI_Blend_Func_Separate(gX_RHI_ONE, gX_RHI_ZERO,
                        gX_RHI_ONE, gX_RHI_ZERO);
                else if (gfx && gfx->state.transparentRoughnessPass)
                    gX_RHI_Blend_Func_Separate(gX_RHI_ZERO, gX_RHI_ONE,
                        gX_RHI_ONE, gX_RHI_ZERO);
                else
                    //ai: GX-I209 P1-2 — HDR alpha carries the receiver's SSR
                    //    roughness. A transparent primitive blends RGB but
                    //    must preserve the opaque destination alpha.
                    gX_RHI_Blend_Func_Separate(gX_RHI_SRC_ALPHA,
                        gX_RHI_ONE_MINUS_SRC_ALPHA, gX_RHI_ZERO, gX_RHI_ONE);
                gX_RHI_Depth_Write(0);
                blendOn = 1;
            } else if (!needBlend && blendOn) {
                if (!pBlend && !(gfx && gfx->state.glassRecordPass)
                    && !repairBlend)
                    gX_RHI_Disable(gX_RHI_BLEND);
                if (pDepthMask && !(gfx && gfx->state.glassRecordPass)
                    && !repairBlend)
                    gX_RHI_Depth_Write(1);
                blendOn = 0;
            }
            //ai: driver-safe sun-depth alpha cutout. Resolve the material
            //   albedo in the depth pass, bind it on a depth-only unit and set
            //   the per-model cutoff. Disabled models never sample it; no
            //   sampler or uniform is routed through the main program.
            if (depthMode && gfx->depth.locations.cutoutMapLoc >= 0) {
                gX_U32 casterTexture = 0;
                if (AlphaTest && model->params.hasAlbedoMap
                    && gfx->state.ENABLE_MAP_ALBEDO) {
                    if (model->params.materialAlbedoMapActive
                        && mi >= 0 && mi < gX_GFX_MODEL_MESH_MASK
                        && model->params.effectiveAlbedoMap[mi] > 0)
                        casterTexture = (gX_U32)model->params.effectiveAlbedoMap[mi];
                    if (casterTexture == 0)
                        casterTexture = injectedMapIDs[gX_MATERIAL_MAP_ALBEDO];
                    if (casterTexture == 0 && meshMat && meshMat->maps) {
                        casterTexture = meshMat->maps[gX_MATERIAL_MAP_ALBEDO].texture.id;
                        if (casterTexture == gX_RHI_Tex_GetDefault())
                            casterTexture = 0;
                    }
                }
                gX_RHI_Shader_Use(gfx->depth.shader.id);
                if (casterTexture != 0)
                    gX_RHI_Tex_BindOnUnit(casterTexture, gX_GFX_TEXUNIT_CUTOUT);
                gX_RHI_UniformInt(gfx->depth.locations.cutoutMapLoc,
                    gX_GFX_TEXUNIT_CUTOUT);
                gX_RHI_UniformInt(gfx->depth.locations.cutoutEnabledLoc,
                    (AlphaTest && casterTexture != 0) ? 1 : 0);
                gX_RHI_Uniform_Float(gfx->depth.locations.cutoutThresholdLoc,
                    AlphaCutoff);
                gX_RHI_Uniform_Vec2(gfx->depth.locations.cutoutUvScaleLoc,
                    model->params.albedoMapScale.x,
                    model->params.albedoMapScale.y);
                gX_RHI_Uniform_Vec2(gfx->depth.locations.cutoutUvOffsetLoc,
                    model->params.albedoMapOffset.x,
                    model->params.albedoMapOffset.y);
            }
            gX_RendererGFX_Model_MeshBindMaps(model, mapProgram,
                &mapShader->locations, meshmaterial, meshMat, mi,
                injectedMapIDs, boundMaps, &boundMapFlags);
            gX_RendererGFX_Model_MeshSkinning(model,
                depthMode ? g_depthSkinningSwitchLoc
                          : rshader->locations.gX_UseSkinningLoc, mi);
            if (gfx && gfx->state.glassRecordPass)
                gX_RHI_Depth_Write(0);
#ifndef GX_LEAN_RELEASE
            if (repairBlend && env->transparentDepthTrace)
            {
                gX_I1 blendNow = gX_RHI_IsEnabled(gX_RHI_BLEND);
                gX_I1 depthNow = 1;
                gX_RHI_GetBooleanv(gX_RHI_DEPTH_WRITEMASK, &depthNow);
                gX_TraceLog_GFX(gX_LOG_NOTICE,
                    "TRANSPARENT_REPAIR_STATE: frame=%llu path=%s mesh=%d "
                    "blend=%d depthWrite=%d",
                    (unsigned long long)maindata.frameCount, model->path,
                    mi, (gX_I32)blendNow, (gX_I32)depthNow);
            }
#endif
            if (!gX_Mesh_Draw(m.meshes[mi], *meshMat, m.transform))
                accepted = 0;
        }
        if (blendOn) {
            if (!pBlend && !(gfx && gfx->state.glassRecordPass)
                && !repairBlend)
                gX_RHI_Disable(gX_RHI_BLEND);
            if (pDepthMask && !(gfx && gfx->state.glassRecordPass)
                && !repairBlend)
                gX_RHI_Depth_Write(1);
        }
        } //opencode: end of non-instancing else block
        //ai: restore the lightmap sampler after BOTH draw branches.
        if (lightmapSamplerBound) {
            gX_RHI_Sampler_Bind(gX_GFX_TEXUNIT_LIGHTMAP, 0);
            lightmapSamplerBound = 0;
        }
        //opencode: restore polygon mode in BOTH branches — the instancing branch
        //   previously leaked GL_LINE (wireframe) to subsequent draws
        if (wireframe) gX_RHI_PolygonMode(gX_RHI_FRONT_AND_BACK, gX_RHI_FILL);

        //opencode: 3D text label — DISABLED in model loop. Text labels are drawn
        //   in a separate pass after all models to avoid GL state corruption from
        //   raylib's text/font rendering (shader, depth, blend, cull state changes).
        //   See gX_RendererGFX_Draw_TextLabels in draw.c.

        m.transform = savedTransform;
        
        //opencode: restore GL state after blending
        if (modelBlend) {
            if (!blendWasEnabled) gX_RHI_Disable(gX_RHI_BLEND);
            if (gfx && gfx->state.glassRecordPass)
                gX_RHI_Depth_Write(0);
            else if (depthMaskWas)
                gX_RHI_Depth_Write(1);
        }
        if (model->params.doubleSided) {
            if (cullWas) {
                gX_RHI_Enable(gX_RHI_CULL_FACE);
                gX_RHI_Cull_Mode((gX_U32)cullMode);
            } else {
                gX_RHI_Disable(gX_RHI_CULL_FACE);
            }
        }
    }
    return accepted;
}

//opencode: occlusion query — create GL query object on first use
static gX_I0 gX_Model_EnsureQuery(gX_RendererGFX_Model *model)
{
    if (model->occlusionQueryId == 0) {
        model->occlusionQueryId = gX_RHI_Query_Create(gX_RHI_ANY_SAMPLES_PASSED);
        model->queryIssued = 0;
        model->lastVisible = 1;
        model->occlusionVisible = 1;
        model->frustumVisible = 1;
    }
}

//opencode: begin occlusion query — draws AABB with color writes disabled so only
//   the depth test determines if any fragments would be visible. Always call
//   before drawing the full model (even if occlusion-culled) to keep queries fresh.
gX_I0 gX_RendererGFX_Model_Occlusion_Begin(gX_RendererGFX *gfx, gX_RendererGFX_Model *model)
{
    if (!gfx->state.ENABLE_OCCLUSION_CULLING) return;
    gX_Model_EnsureQuery(model);
    //opencode: skip the query while the previous one is still pending —
    //   glBeginQuery on an in-use object is GL_INVALID_OPERATION, and the
    //   non-blocking poll may not have consumed it yet
    if (model->queryIssued) return;
    gX_RHI_Query_Begin(gX_RHI_ANY_SAMPLES_PASSED, model->occlusionQueryId);
    model->queryActive = 1;
}

//opencode: end occlusion query — restores normal drawing state
gX_I0 gX_RendererGFX_Model_Occlusion_End(gX_RendererGFX *gfx, gX_RendererGFX_Model *model)
{
    if (!gfx->state.ENABLE_OCCLUSION_CULLING) return;
    //opencode: 0x502 hunt — EndQuery without a matching BeginQuery (Begin
    //   skipped above on a still-pending query) is GL_INVALID_OPERATION.
    if (!model->queryActive) return;
    gX_RHI_Query_End(gX_RHI_ANY_SAMPLES_PASSED, model->occlusionQueryId);
    model->queryIssued = 1;
    model->queryActive = 0;
}

//opencode: check occlusion from last frame — returns 1 if visible (or no data yet)
//   The caller (Model_Draw_Occluded) checks lastVisible which combines frustum + occlusion.
gX_I1 gX_RendererGFX_Model_Occlusion_IsVisible(gX_RendererGFX *gfx, gX_RendererGFX_Model *model)
{
    if (!gfx->state.ENABLE_OCCLUSION_CULLING) return 1;
    if (!model->queryIssued) return 1; // first frame — always visible
    return model->lastVisible;
}

//opencode: read back occlusion query result from previous frame, update visibility flags
gX_I0 gX_RendererGFX_Model_Occlusion_Poll(gX_RendererGFX *gfx, gX_RendererGFX_Model *model)
{
    if (!gfx->state.ENABLE_OCCLUSION_CULLING) return;
    if (!model->queryIssued) return;
    if (model->occlusionQueryId == 0) return;

    gX_U64 samplesPassed = 0;
    //opencode: GetResult is non-blocking (GL_QUERY_RESULT_AVAILABLE) — returns 0
    //   when the result isn't ready yet. Only update visibility when available;
    //   otherwise keep the previous result (treating a pending query as
    //   "invisible" would falsely cull the model for a frame).
    if (gX_RHI_Query_GetResult(model->occlusionQueryId, &samplesPassed)) {
        model->occlusionVisible = (samplesPassed > 0) ? 1 : 0;
        model->queryIssued = 0;
    }
    // lastVisible = OR of all active culling methods (conservative: draw if any says visible)
    model->lastVisible = model->frustumVisible || model->occlusionVisible;
}

//opencode: draw the model's AABB as a filled cube for occlusion testing.
//   Color writes are disabled (depth-only) so only the depth test cost matters.
//   IMPORTANT: applies the full SRT transform (scale → rotate → translate) to
//   the local-space AABB corners so the occlusion cube matches the rotated model.
//   Previous version ignored rotation, producing a misaligned cube for rotated
//   models, which caused false occlusion culling.
gX_I0 gX_RendererGFX_Model_Occlusion_DrawBBox(gX_RendererGFX *gfx, gX_RendererGFX_Model *model)
{
    if (!model->aabbValid) return;

    // Build rotation matrix from euler angles
    gX_F32 rx = model->params.rotation.x * gX_DEG2RAD;
    gX_F32 ry = model->params.rotation.y * gX_DEG2RAD;
    gX_F32 rz = model->params.rotation.z * gX_DEG2RAD;
    gX_Matrix r_mat = gX_Matrix_RotateXYZ((gX_F32v3){rx, ry, rz});

    gX_F32v3 scale = model->params.scale;
    gX_F32v3 pos = model->params.pos;
    gX_F32 *m = (gX_F32*)&r_mat;

    // Transform all 8 AABB corners by SRT, compute world-space AABB
    gX_F32 wsMin[3] = { 1e30f, 1e30f, 1e30f };
    gX_F32 wsMax[3] = { -1e30f, -1e30f, -1e30f };

    for (gX_I32 i = 0; i < 8; i++) {
        // Local-space corner
        gX_F32 lx = (i & 1) ? model->aabbMax[0] : model->aabbMin[0];
        gX_F32 ly = (i & 2) ? model->aabbMax[1] : model->aabbMin[1];
        gX_F32 lz = (i & 4) ? model->aabbMax[2] : model->aabbMin[2];

        // Scale first
        gX_F32 sx = lx * scale.x;
        gX_F32 sy = ly * scale.y;
        gX_F32 sz = lz * scale.z;

        // Rotate: gX_Matrix stores fields as m0..m3 = row0, m4..m7 = row1, etc.
        // As flat array: m[0]=m0(row0), m[4]=m4(row1), m[8]=m8(row2)
        // So m[0]*sx + m[4]*sy + m[8]*sz computes the sum for cx correctly.
        gX_F32 rx2 = m[0]*sx + m[4]*sy + m[8]*sz;
        gX_F32 ry2 = m[1]*sx + m[5]*sy + m[9]*sz;
        gX_F32 rz2 = m[2]*sx + m[6]*sy + m[10]*sz;

        // Translate
        gX_F32 wx = rx2 + pos.x;
        gX_F32 wy = ry2 + pos.y;
        gX_F32 wz = rz2 + pos.z;

        // Track world-space AABB
        if (wx < wsMin[0]) wsMin[0] = wx;
        if (wx > wsMax[0]) wsMax[0] = wx;
        if (wy < wsMin[1]) wsMin[1] = wy;
        if (wy > wsMax[1]) wsMax[1] = wy;
        if (wz < wsMin[2]) wsMin[2] = wz;
        if (wz > wsMax[2]) wsMax[2] = wz;
    }

    // Compute center and size of world-space AABB
    gX_F32 cx = (wsMin[0] + wsMax[0]) * 0.5f;
    gX_F32 cy = (wsMin[1] + wsMax[1]) * 0.5f;
    gX_F32 cz = (wsMin[2] + wsMax[2]) * 0.5f;
    gX_F32 sx2 = wsMax[0] - wsMin[0];
    gX_F32 sy2 = wsMax[1] - wsMin[1];
    gX_F32 sz2 = wsMax[2] - wsMin[2];

    //opencode: draw a filled cube as an occlusion test (depth-only, no color).
    gX_Cube_Draw((gX_Cube){{cx, cy, cz}, {sx2, sy2, sz2}}, (gX_Color){0, 0, 0, 0});
}

//opencode: draw model with occlusion culling — checks last frame's visibility,
//   issues occlusion query for next frame, only draws full model if visible.
//   Called from the opaque pass in place of the standard Model_Draw call.
//   Returns 1 when culled or accepted; 0 only when a visible draw was rejected.
gX_I1 gX_RendererGFX_Model_Draw_Occluded(gX_RendererGFX_Model *model, gX_RendererGFX *gfx, gX_I1 depthMode)
{
    //opencode: poll last frame's query result, check visibility
    gX_RendererGFX_Model_Occlusion_Poll(gfx, model);
    gX_I1 visible = gX_RendererGFX_Model_Occlusion_IsVisible(gfx, model);
    gX_I1 accepted = 1;

    //opencode: only draw the full model if it was visible last frame
    //   NOTE: AABB query runs AFTER model draw so the depth buffer already has
    //   the scene's geometry (wall, floor, etc.) from previous models in this
    //   pass. The AABB is depth-tested against this scene depth, not its own.
    if (visible) {
        accepted = gX_RendererGFX_Model_Draw(model, gfx, depthMode);
    }

    //opencode: occlusion query bbox — draw after the model so the depth buffer
    //   contains wall/floor geometry from earlier models. The AABB is tested
    //   against this scene depth to determine if it would be visible.
    //   Depth writes are DISABLED: the box is invisible geometry and must not
    //   land in the depth buffer — SSR/SSAO/godrays reconstruct from it, and
    //   box surfaces with no color behind them produced box-shaped reflection
    //   artifacts (rays "hit" the box, sampled the background color).
    //   The query only needs the depth TEST, which is unaffected by the mask.
    if (gfx->state.ENABLE_OCCLUSION_CULLING && model->aabbValid) {
        gX_GL_State_Push();
        gX_RHI_Color_Mask(0, 0, 0, 0);
        gX_RHI_Depth_Write(0);
        gX_RendererGFX_Model_Occlusion_Begin(gfx, model);
        gX_RendererGFX_Model_Occlusion_DrawBBox(gfx, model);
        gX_RendererGFX_Model_Occlusion_End(gfx, model);
        gX_GL_State_Pop();
    }

    return accepted;
}

//opencode: hardware instancing — draw N instances of a model with per-instance
//   transforms uploaded as a uniform array. The vertex shader reads
//   instanceMatrices[gl_InstanceID] when instanceCount > 0.
//[ai: reason="instanced draw consumes draw-local injection and bounds native indices"]
GX_MODEL_SIZE_TIER
static gX_I1 gfx_model_draw_instanced(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, gX_U32 instanceCount, gX_Matrix *transforms,
    const gX_U32 *injectedMaps, gX_Texture modelCubemap)
{
    if (!gfx || !gX_GL.hasInstancing || !model || instanceCount == 0) return 0;
    gX_I1 accepted = 1;
    gX_U32 instanceLimit = gfx_model_instance_limit();
    if (instanceCount > instanceLimit) instanceCount = instanceLimit;
    //ai: the instanced path applies the same per-model surface controls.
    gX_I1 cullWas = gX_RHI_IsEnabled(gX_RHI_CULL_FACE);
    gX_I32 cullMode = 0;
    gX_RHI_GetIntegerv(gX_RHI_CULL_FACE_MODE, &cullMode);
    if (model->params.doubleSided) gX_RHI_Disable(gX_RHI_CULL_FACE);
    if (gfx->shader.locations.flipNormalsLoc >= 0)
        gX_Shader_SetValue_Int(gfx->shader.shader,
            gfx->shader.locations.flipNormalsLoc,
            model->params.flipNormals ? 1 : 0);
    if (gfx->shader.locations.usePBRLoc >= 0)
        gX_Shader_SetValue_Int(gfx->shader.shader,
            gfx->shader.locations.usePBRLoc, model->params.usePBR);
    if (gfx->shader.locations.lightingModelLoc >= 0)
        gX_Shader_SetValue_Int(gfx->shader.shader,
            gfx->shader.locations.lightingModelLoc,
            gX_RendererGFX_Model_LightingModel(gfx, model));

    //opencode: upload instanceCount + instanceMatrices uniforms.
    //   instanceMatrices is uploaded element-by-element, each with GL_TRUE transpose.
    gX_Shader_SetValue_Int(gfx->shader.shader, gfx->shader.locations.instanceCountLoc,
        (gX_I32)instanceCount);
    for (gX_U32 ii = 0; ii < instanceCount; ii++) {
        gX_Shader_SetValue_Matrix(gfx->shader.shader,
            gfx->shader.locations.instanceMatricesLoc + (gX_I32)ii,
            transforms[ii]);
    }

    //opencode: draw the model with instancing
    gX_Model m = model->model;
    gX_Model_AttachShader(&m, gfx->shader.shader);

    //opencode: shared SRT construction (used only for material binding; actual
    //   transforms come from the instanceMatrices uniform array — but we still
    //   need a valid transform for raylib's material drawing path)
    gX_Matrix trs = gX_RendererGFX_Model_WorldMatrix(model);
    gX_Matrix savedTransform = m.transform;
    m.transform = trs;

    //opencode: draw instanced
#ifndef GX_LEAN_RELEASE
    gX_U32 instancedMeshes = 0;
#endif
    for (gX_I32 mi = 0; mi < m.meshCount; mi++) {
        gX_Mesh *mesh = &m.meshes[mi];
        if (mesh->vaoId == 0) {
            accepted = 0;
            continue;
        }
        if (mesh->triangleCount == 0) continue;

        gX_I32 matIdx = (m.meshMaterial != NULL) ? m.meshMaterial[mi] : 0;
        if (m.materialCount == 0) {
            accepted = 0;
            continue;
        }
        if (matIdx < 0 || matIdx >= m.materialCount) matIdx = 0;

        //opencode: bind material + shader + VAO, draw instanced
        gX_Material *mat = &m.materials[matIdx];
        gX_RHI_VAO_Bind(mesh->vaoId);

        //opencode: bind the mesh's element buffer — glDrawElementsInstanced needs
        //   a valid GL_ELEMENT_ARRAY_BUFFER (same fix as gX_Raw_Mesh_Draw)
        if (mesh->indices != NULL && mesh->vboId != NULL && mesh->vboId[6] > 0) {
            gX_RHI_Buffer_Bind(gX_RHI_ELEMENT_ARRAY_BUFFER, mesh->vboId[6]);
        }

        //opencode: bind this mesh's material maps on units 0-7 — the instanced
        //   path bypasses raylib_Mesh_Draw, so per-mesh materials were never
        //   bound (mesh 1+ sampled material 0's textures)
        for (gX_I32 mapi = 0; mapi < 8; mapi++) {
            gX_Texture bind = {0};
            if (mapi == gX_MATERIAL_MAP_CUBEMAP) bind = modelCubemap;
            else if (mat->maps) bind = mat->maps[mapi].texture;
            if (mapi <= gX_MATERIAL_MAP_HEIGHT && injectedMaps
                && injectedMaps[mapi] > 0)
                bind.id = injectedMaps[mapi];
            if (bind.id > 0)
                gX_RHI_Tex_BindOnUnit(bind.id, (gX_U32)mapi);
        }

        //opencode: bind shader + VAO, draw instanced.
        //   Per-frame uniforms (view, projection, lights, etc.) are already
        //   uploaded by gX_RendererGFX_Shader_SetValues earlier in the frame.
        //   We just need to ensure the shader program is active for this mesh.
        //   The per-material model transform (matModel) is NOT uploaded here —
        //   the vertex shader reads instanceMatrices[gl_InstanceID] when
        //   instanceCount>0, and computes gl_Position from
        //   matProjection * matView * instanceModel.
        //opencode: GPU skinning is not wired into the instanced path (the bone
        //   attributes are bound by gX_Mesh_Draw / gX_Raw_Mesh_Draw only), so
        //   pin the switch off — a stale 1 would collapse the mesh instead of
        //   rendering the bind pose.
        gX_RHI_Shader_Use(mat->shader.id);
        if (gfx->shader.locations.gX_UseSkinningLoc >= 0)
            gX_RHI_UniformInt(gfx->shader.locations.gX_UseSkinningLoc, 0);
        gX_RHI_VAO_Bind(mesh->vaoId);

        if (mesh->indices != NULL) {
            //opencode: index type is ALWAYS short (U16 struct contract;
            //   count sizes the draw, never the type - see gl_draw.c).
            gX_U32 idxType = gX_RHI_UNSIGNED_SHORT;
            if (!gX_RHI_DrawElementsInstanced(gX_RHI_TRIANGLES,
                    (gX_U32)(mesh->triangleCount * 3),
                    idxType, (const void*)0,
                    (gX_U32)instanceCount))
                accepted = 0;
        } else {
            if (!gX_RHI_DrawArraysInstanced(gX_RHI_TRIANGLES, 0,
                    (gX_U32)mesh->vertexCount,
                    (gX_U32)instanceCount))
                accepted = 0;
        }
#ifndef GX_LEAN_RELEASE
        instancedMeshes++;
#endif
        gX_RHI_VAO_Bind(0);
    }
#ifndef GX_LEAN_RELEASE
    if (instancedMeshes > 0 && gfx_model_env_get()->instancedTrace)
    {
        const gX_I8 *base = strrchr((const gX_I8 *)model->path, '/');
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "INSTANCED_DRAW: frame=%llu model=%s instances=%u meshes=%u",
            (unsigned long long)maindata.frameCount,
            base ? base + 1 : model->path, instanceCount, instancedMeshes);
    }
#endif

    //opencode: reset instanceCount to 0 for non-instanced draws
    gX_Shader_SetValue_Int(gfx->shader.shader, gfx->shader.locations.instanceCountLoc, 0);

    m.transform = savedTransform;
    if (model->params.doubleSided) {
        if (cullWas) {
            gX_RHI_Enable(gX_RHI_CULL_FACE);
            gX_RHI_Cull_Mode((gX_U32)cullMode);
        } else {
            gX_RHI_Disable(gX_RHI_CULL_FACE);
        }
    }
    return accepted;
}

//[ai: reason="public instanced entry shares draw-local injection resolution"]
gX_I0 gX_RendererGFX_Model_DrawInstanced(gX_RendererGFX *gfx, gX_U32 modelIndex,
    gX_U32 instanceCount, gX_Matrix *transforms)
{
    if (!gfx || !gX_GL.hasInstancing || instanceCount == 0) return;
    gX_RendererGFX_Model *model = gX_Heap_SeekPtr_Index(&gfx->models, modelIndex);
    if (!model || !model->loaded) return;
    gX_U32 injectedMapIDs[gX_MATERIAL_MAP_HEIGHT + 1] = {0};
    gX_Texture modelCubemap = {0};
    if (model->model.materialCount > 0 && model->model.materials
        && model->model.materials[0].maps)
        modelCubemap =
            model->model.materials[0].maps[gX_MATERIAL_MAP_CUBEMAP].texture;
    gfx_model_bind_injected_maps(model, gfx, injectedMapIDs, &modelCubemap);
    gfx_model_draw_instanced(gfx, model, instanceCount, transforms,
        injectedMapIDs, modelCubemap);
}

//opencode: dynamic scene management via heap
gX_I32 gX_RendererGFX_Model_Add(gX_RendererGFX *gfx, const gX_I8 *path) {
    gX_RendererGFX_Model *model = gX_Heap_Add_FirstEmpty_NoPtr(&gfx->models);
    if (!model) return -1;
    gX_RendererGFX_Model_Init(model, path);
    return (gX_I32)((gX_U8*)model - (gX_U8*)gfx->models.data) / (gX_I32)sizeof(gX_RendererGFX_Model);
}

//opencode: add a runtime-generated mesh as a model (no GLB). The model owns
//   the mesh + one default material (meshMaterial[0]=0), loaded immediately.
//   Used by the non-planar reflection demo (wavy subdivided plane).
gX_I32 gX_RendererGFX_Model_AddGeneratedMesh(gX_RendererGFX *gfx, gX_Mesh mesh) {
    if (!gfx || mesh.vertexCount <= 0 || mesh.triangleCount <= 0
        || !mesh.vertices) return -1;
    gX_RendererGFX_Model *model = gX_Heap_Add_FirstEmpty_NoPtr(&gfx->models);
    if (!model) return -1;
    gX_I32 index = (gX_I32)((gX_U8*)model - (gX_U8*)gfx->models.data) / (gX_I32)sizeof(gX_RendererGFX_Model);
    gX_RendererGFX_Model_Init(model, "");
    gX_Mesh *meshes = (gX_Mesh*)malloc(sizeof(gX_Mesh));
    gX_Material *mats = NULL;
    gX_I32 *meshMat = NULL;
    if (!meshes) goto fail;
    *meshes = mesh;
    mats = (gX_Material*)malloc(sizeof(gX_Material));
    if (!mats) goto fail;
    *mats = gX_Material_LoadDefault();
    //ai: failed material-map allocation must not leave a half-built model.
    if (!mats[0].maps) goto fail;
    meshMat = (gX_I32*)malloc(sizeof(gX_I32));
    if (!meshMat) goto fail;
    *meshMat = 0;
    model->model.meshes = meshes;
    model->model.materials = mats;
    model->model.meshMaterial = meshMat;
    model->model.meshCount = 1;
    model->model.materialCount = 1;
    model->ownsMesh = true;
    model->loaded = true;
    //opencode: AABB from the mesh bounds
    {
        gX_F32 bmin[3] = { 1e30f, 1e30f, 1e30f };
        gX_F32 bmax[3] = { -1e30f, -1e30f, -1e30f };
        for (gX_I32 vi = 0; vi < mesh.vertexCount; vi++) {
            gX_F32 vx = mesh.vertices[vi*3+0];
            gX_F32 vy = mesh.vertices[vi*3+1];
            gX_F32 vz = mesh.vertices[vi*3+2];
            if (vx < bmin[0]) bmin[0] = vx;
            if (vy < bmin[1]) bmin[1] = vy;
            if (vz < bmin[2]) bmin[2] = vz;
            if (vx > bmax[0]) bmax[0] = vx;
            if (vy > bmax[1]) bmax[1] = vy;
            if (vz > bmax[2]) bmax[2] = vz;
        }
        if (gfx_aabb_valid(bmin, bmax)) {
            model->aabbMin[0] = bmin[0]; model->aabbMin[1] = bmin[1]; model->aabbMin[2] = bmin[2];
            model->aabbMax[0] = bmax[0]; model->aabbMax[1] = bmax[1]; model->aabbMax[2] = bmax[2];
            model->aabbValid = true;
        }
    }
    return index;

fail:
    if (meshMat) free(meshMat);
    if (mats) {
        free(mats[0].maps);
        free(mats);
    }
    if (meshes) free(meshes);
    gX_Heap_Remove_Index_NoPtr(&gfx->models, (gX_U32)index);
    return -1;
}

gX_I32 gX_RendererGFX_Model_Remove(gX_RendererGFX *gfx, gX_U32 index) {
    if (index >= gfx->models.amount) return -1;
    gX_RendererGFX_Model *model = gX_Heap_SeekPtr_Index(&gfx->models, index);
    if (model) {
        gX_Model_AsyncLoadCancel(model->asyncRequest);
        model->asyncRequest = 0;
        model->asyncLoading = false;
        if (model->loaded) gX_RendererGFX_Model_Unload(gfx, model);
    }
    gX_Heap_Remove_Index_NoPtr(&gfx->models, index);
    return 0;
}

gX_I32 gX_RendererGFX_Model_RemoveAll(gX_RendererGFX *gfx) {
    GX_HEAP_FOREACH(gfx->models, gX_RendererGFX_Model, model) {
        gX_Model_AsyncLoadCancel(model->asyncRequest);
        model->asyncRequest = 0;
        model->asyncLoading = false;
        if (model->loaded) gX_RendererGFX_Model_Unload(gfx, model);
    }
    GX_HEAP_REMOVE_ALL(gfx->models);
    return 0;
}
