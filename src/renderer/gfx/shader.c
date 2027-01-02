/**********************************************************************************************
*
*   [gX: src/renderer/gfx/shader.c]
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


#include <stdlib.h> //opencode: spike-2 APPLY hook (getenv)
#include <string.h>
#include <math.h>

#include "../gfx.h"
#include "features.h"
#include "shader.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_tex.h"
#include "../../rhi/rhi_state.h"
//opencode: hunt - implicit-decl sweep
#include "../../rhi/rhi_buf.h"
#include "../renderer.h"
#include "gl_level.h"
#include "boilerplate.h"
#include "../../wrappers/wrappers.h"

#include "../../wrappers/wrappers.h"

#include "../../main.h"
#include "../../camera.h"

#include "../../common/log.h"
#include "../../common/macros.h"
#include "../../common/utils.h"
#include "../../common/utils/shader.h"
#include "../../common/alloc.h"
#include "../../common/shader_compiler.h"

//opencode: UBO functions from GLAD

#include "../../gxmath/matrix.h"
#include "gl_level.h"



//ai: GX-I349 — cache launch-time shader diagnostic env hooks once.
typedef struct ShaderEnv
{
    gX_I1 ready;
#ifndef GX_LEAN_RELEASE
    gX_I1 lowSamplerRequested;
    gX_I1 shadowUniformTrace;
    gX_I1 ssgiShaderFail;
#endif
    gX_I1 reflectionDebug;
    gX_I1 reflectionF0;
    gX_I1 ssaoBindTrace;
    gX_I1 contactApply;
    gX_I1 fogExposureAfter;
    gX_I1 samplerAudit;
    gX_I1 samplerAuditHasFrame;
    gX_I1 captureScreenSpaceTrace;
#if defined(GX_COMPUTE) && !defined(GX_LEAN_RELEASE)
    gX_I1 lightSsboFailSet;
#endif
    gX_U64 samplerAuditFrame;
#if defined(GX_COMPUTE) && !defined(GX_LEAN_RELEASE)
    gX_U64 lightSsboFailFrame;
#endif
} ShaderEnv;

static ShaderEnv shaderEnv;

static const ShaderEnv *Shader_Env(void)
{
    ShaderEnv *env = &shaderEnv;
    if (env->ready) return env;
#ifndef GX_LEAN_RELEASE
    const gX_I8 *lowHook = getenv("GX_LOW_SAMPLER_FRAG");
    const gX_I8 *lowGpuHook = getenv("GX_LOW_GPU_PREVIEW");
    env->lowSamplerRequested = ((lowHook && lowHook[0] && lowHook[0] != '0')
        || (lowGpuHook && lowGpuHook[0] && lowGpuHook[0] != '0')) ? 1 : 0;
    env->shadowUniformTrace = getenv("GX_T_SHADOW_UNIFORM_TRACE") != NULL;
    env->ssgiShaderFail = getenv("GX_T_SSGI_SHADER_FAIL") != NULL;
#endif
    const gX_I8 *hook = getenv("GX_REFLECTION_DEBUG");
    env->reflectionDebug = (hook && hook[0] && hook[0] != '0') ? 1 : 0;
    const gX_I8 *f0Hook = getenv("GX_T_REFLECTION_F0");
    env->reflectionF0 = f0Hook && f0Hook[0] == '1' ? 1 : 0;
    env->ssaoBindTrace = getenv("GX_T_SSAO_BIND_TRACE") != NULL;
    hook = getenv("GX_T_CONTACTAPPLY");
    env->contactApply = (hook && hook[0] != '\0' && hook[0] != '0') ? 1 : 0;
    hook = getenv("GX_T_FOG_EXPOSURE_AFTER");
    env->fogExposureAfter = (hook && hook[0] == '1') ? 1 : 0;
    env->samplerAudit = getenv("GX_T_SAMPLER_AUDIT") != NULL;
    if (env->samplerAudit)
    {
        hook = getenv("GX_T_SAMPLER_AUDIT_FRAME");
        if (hook && hook[0])
        {
            env->samplerAuditHasFrame = 1;
            env->samplerAuditFrame = (gX_U64)atol((const char *)hook);
        }
    }
    env->captureScreenSpaceTrace =
        getenv("GX_T_CAPTURE_SCREEN_SPACE_TRACE") != NULL;
#if defined(GX_COMPUTE) && !defined(GX_LEAN_RELEASE)
    hook = getenv("GX_T_LIGHT_SSBO_FAIL_FRAME");
    if (hook && hook[0])
    {
        env->lightSsboFailSet = 1;
        env->lightSsboFailFrame = (gX_U64)atoi((const char *)hook);
    }
#endif
    env->ready = 1;
    return env;
}

//ai: GX-I111 — owner admission for automatic file-watch candidates.
static gX_I1 gX_RendererGFX_Shader_ValidateCandidate(gX_Shader candidate,
    gX_I0 *userData);
//ai: GX-I232 P2-5 — the same reflected-interface validator gates cold loads
//    and replacement candidates before any owner state is published.
static gX_I1 gX_RendererGFX_Shader_InterfaceOk(
    const gX_RendererGFX_Shader *shader, gX_Shader candidate, gX_I1 allowHooks);

//load

gX_I32 gX_RendererGFX_Shader_Init(gX_RendererGFX_Shader *shader, const gX_I8 *vertPath, const gX_I8 *fragPath) {
    shader->loadAsap = true;
    shader->reloadCheckedFrame = (gX_U64)-1;
    shader->samplerAuditedId = 0;
    shader->samplerAuditPending = 0;
    shader->locsStale = false;
    if (vertPath) strcpy(shader->vertPath,vertPath);
    if (fragPath) strcpy(shader->fragPath,fragPath);
    shader->version = 330;
    shader->shaderType = -1; // legacy path by default
    return 0;
}

gX_I0 gX_RendererGFX_Shader_SetType(gX_RendererGFX_Shader *shader, gX_I32 shaderType) {
    shader->shaderType = shaderType;
}

#define GFX_SHADER_GETLOC(name) \
    shader->locations.name##Loc = gX_Shader_GetLocation(shader->shader,#name);

//ai: GX-I237 — active sampler uniforms are counted after link so the
//    fragment-stage consumption is admitted against the per-stage cap while
//    individual sampler unit indices are checked against the combined limit.
static gX_I1 gfx_shader_is_sampler_type(gX_U32 type)
{
    return (type >= 0x8B5Du && type <= 0x8B64u)
        || (type >= 0x8DC0u && type <= 0x8DD8u)
        || (type >= 0x900Cu && type <= 0x900Fu)
        || (type >= 0x9108u && type <= 0x910Du);
}

GX_NOINLINE_OPTIMIZE_OS
static gX_U32 gfx_shader_active_sampler_count(gX_Shader shader)
{
    static gX_I8 found[96];
    gX_I32 active = 0;
    gX_U32 count = 0;
    gX_RHI_GetProgramiv(shader.id, gX_RHI_ACTIVE_UNIFORMS, &active);
    for (gX_I32 i = 0; i < active; i++)
    {
        gX_I32 size = 0;
        gX_U32 foundType = 0;
        gX_RHI_GetActiveUniform(shader.id, (gX_U32)i, found,
            sizeof(found), &size, &foundType);
        if (gfx_shader_is_sampler_type(foundType))
            count += (gX_U32)(size > 0 ? size : 1);
    }
    return count;
}

//[ai: idea=GX-I301, reason="remap fixed standard sampler units into 0..15 for low-sampler preview"]
gX_U32 gfx_shader_tex_unit(gX_U32 unit)
{
#ifndef GX_LEAN_RELEASE
    if (Shader_Env()->lowSamplerRequested)
    {
        if (unit == gX_GFX_TEXUNIT_POINT_SHADOW)
            return gX_GFX_TEXUNIT_LOW_SAMPLER_POINT_SHADOW;
        if (unit == 29u)
            return gX_GFX_TEXUNIT_LOW_SAMPLER_LIGHT_GRID;
        if (unit == gX_GFX_TEXUNIT_DETAIL_NORMAL)
            return gX_GFX_TEXUNIT_LOW_SAMPLER_DETAIL_NORMAL;
        if (unit == gX_GFX_TEXUNIT_DETAIL_HEIGHT)
            return gX_GFX_TEXUNIT_LOW_SAMPLER_DETAIL_HEIGHT;
    }
#endif
    return unit;
}

//ai: load the standard and diagnostic shader uniform locations.
static gX_I32 gX_RendererGFX_Shader_Load_Locations(gX_RendererGFX_Shader *shader) {
    
    gX_Shader_GetDefaultLocations(&shader->shader);
    
    shader->locations.lightSpaceLoc = gX_Shader_GetLocation(shader->shader,"matLightSpace");
    shader->locations.lightPosLoc   = gX_Shader_GetLocation(shader->shader,"lightPosition");
    shader->locations.viewPosLoc    = gX_Shader_GetLocation(shader->shader,"viewPosition");
    
    //opencode: nearPlane/farPlane/depthMap — use gX_RHI_GetUniformLocation for depth visualizer
    //   (raylib's GetShaderLocation returns -1 for custom uniforms not in RL_SHADER_LOC_*).
    shader->locations.nearPlaneLoc = gX_RHI_GetUniformLocation(shader->shader.id, "nearPlane");
    shader->locations.farPlaneLoc = gX_RHI_GetUniformLocation(shader->shader.id, "farPlane");
    shader->locations.depthMapLoc = gX_RHI_GetUniformLocation(shader->shader.id, "depthMap");
    //ai: custom cutout uniforms exist only in the sun depth program.
    GFX_SHADER_GETLOC(cutoutMap)
    GFX_SHADER_GETLOC(cutoutEnabled)
    GFX_SHADER_GETLOC(cutoutThreshold)
    GFX_SHADER_GETLOC(cutoutUvScale)
    GFX_SHADER_GETLOC(cutoutUvOffset)
    
    GFX_SHADER_GETLOC(resolution)
    GFX_SHADER_GETLOC(boneMatrices)
    GFX_SHADER_GETLOC(gX_UseSkinning)
    GFX_SHADER_GETLOC(cameraPosition)
    GFX_SHADER_GETLOC(cameraTarget)
    GFX_SHADER_GETLOC(cameraUp)
    GFX_SHADER_GETLOC(cameraFov)
    
    
    //flags
    GFX_SHADER_GETLOC(enableLightingAmbient)
    GFX_SHADER_GETLOC(enableLightingDiffuse)
    GFX_SHADER_GETLOC(enableLightingSpecular)
    
    GFX_SHADER_GETLOC(enableMapAlbedo)
    GFX_SHADER_GETLOC(enableMapMetalness)
    GFX_SHADER_GETLOC(enableMapNormal)
    GFX_SHADER_GETLOC(enableMapParallax)
    GFX_SHADER_GETLOC(parallaxMode)
    
    GFX_SHADER_GETLOC(enableGouraud)
    GFX_SHADER_GETLOC(enablePhong)

    //opencode: PBR toggle uniform — per-model selection between Blinn-Phong
    //   (legacy) and Cook-Torrance + IBL paths.
    GFX_SHADER_GETLOC(usePBR)
    GFX_SHADER_GETLOC(lightingModel)
    GFX_SHADER_GETLOC(oracleDiffuseOnly)
    GFX_SHADER_GETLOC(oracleGgx)
    GFX_SHADER_GETLOC(oracleBounce)

    GFX_SHADER_GETLOC(enableFog)
    GFX_SHADER_GETLOC(enableShadows)
    GFX_SHADER_GETLOC(enableReflections)
    GFX_SHADER_GETLOC(balancedReflection)
    //opencode: cache the independent per-model SSR receiver flag.
    GFX_SHADER_GETLOC(receiveSSR)
    GFX_SHADER_GETLOC(enableSSAO)
    GFX_SHADER_GETLOC(specularOcclusion)
    GFX_SHADER_GETLOC(specularOcclusionForceAO)
    
    GFX_SHADER_GETLOC(showPosition)
    GFX_SHADER_GETLOC(showTexCoord)
    GFX_SHADER_GETLOC(showTexCoord2)
    GFX_SHADER_GETLOC(showNormal)
    GFX_SHADER_GETLOC(showColor)
    GFX_SHADER_GETLOC(showTangent)
    GFX_SHADER_GETLOC(diagUniformMode)
    GFX_SHADER_GETLOC(debugBaseColorMap)
    //ai: optional terrain uniforms remain -1 on unrelated shaders.
    GFX_SHADER_GETLOC(terrainBlend)
    GFX_SHADER_GETLOC(terrainAlbedoMap)
    GFX_SHADER_GETLOC(terrainDetailMap)
    GFX_SHADER_GETLOC(terrainHasDetail)
    GFX_SHADER_GETLOC(terrainDetailScale)
    
    //maps
    GFX_SHADER_GETLOC(hasAlbedoMap)
    GFX_SHADER_GETLOC(hasMetalnessMap)
    GFX_SHADER_GETLOC(hasNormalMap)
    GFX_SHADER_GETLOC(hasHeightMap)
    GFX_SHADER_GETLOC(cubeMap)
    GFX_SHADER_GETLOC(shadowMap)
    GFX_SHADER_GETLOC(ssaoMap)
    GFX_SHADER_GETLOC(contactMap)   //opencode: contact shadows (spike 2)
    GFX_SHADER_GETLOC(enableContact) //opencode: contact shadows (spike 2)
    
    GFX_SHADER_GETLOC(albedoMapScale)
    GFX_SHADER_GETLOC(albedoMapOffset)
    GFX_SHADER_GETLOC(albedoMapFactor)
    
    GFX_SHADER_GETLOC(metalnessMapScale)
    GFX_SHADER_GETLOC(metalnessMapOffset)
    GFX_SHADER_GETLOC(metalnessMapFactor)
    
    GFX_SHADER_GETLOC(normalMapScale)
    GFX_SHADER_GETLOC(normalMapOffset)
    GFX_SHADER_GETLOC(normalMapFactor)
    
    GFX_SHADER_GETLOC(heightMapScale)
    GFX_SHADER_GETLOC(heightMapOffset)
    GFX_SHADER_GETLOC(heightMapFactor)

    //ai: logo/detail overlay samplers and controls.
    GFX_SHADER_GETLOC(hasDetailNormalMap)
    GFX_SHADER_GETLOC(detailNormalMap)
    GFX_SHADER_GETLOC(detailNormalMapScale)
    GFX_SHADER_GETLOC(detailNormalMapOffset)
    GFX_SHADER_GETLOC(detailNormalMapFactor)
    GFX_SHADER_GETLOC(detailNormalMix)
    GFX_SHADER_GETLOC(hasDetailHeightMap)
    GFX_SHADER_GETLOC(detailHeightMap)
    GFX_SHADER_GETLOC(detailHeightMapScale)
    GFX_SHADER_GETLOC(detailHeightMapOffset)
    GFX_SHADER_GETLOC(detailHeightMapFactor)

    //opencode: static lightmap controls and sampler.
    GFX_SHADER_GETLOC(hasLightmap)
    GFX_SHADER_GETLOC(lightmapStrength)
    GFX_SHADER_GETLOC(lightmapScale)
    GFX_SHADER_GETLOC(lightmapOffset)
    GFX_SHADER_GETLOC(lightmapMap)

    //fog
    GFX_SHADER_GETLOC(fogNear)
    GFX_SHADER_GETLOC(fogFar)
    GFX_SHADER_GETLOC(fogColor)
    GFX_SHADER_GETLOC(heightFogDensity)
    GFX_SHADER_GETLOC(heightFogBase)
    GFX_SHADER_GETLOC(fogExposureBeforeBlend)

    //opencode: detail texture
    GFX_SHADER_GETLOC(detailMap)
    GFX_SHADER_GETLOC(detailUVScale)
    GFX_SHADER_GETLOC(detailStrength)
    GFX_SHADER_GETLOC(detailDistFade)

    //ambient
    GFX_SHADER_GETLOC(ambientColor)
    GFX_SHADER_GETLOC(ambientFactor)
    
    //sun
    GFX_SHADER_GETLOC(sunColor)
    GFX_SHADER_GETLOC(sunBrightness)
    GFX_SHADER_GETLOC(exposure)
    GFX_SHADER_GETLOC(sunDiffuseTint)
    GFX_SHADER_GETLOC(sunSpecularTint)
    GFX_SHADER_GETLOC(sunDiffuseFactor)
    GFX_SHADER_GETLOC(sunSpecularFactor)
    
    //opencode: rim lighting
    GFX_SHADER_GETLOC(rimColor)
    GFX_SHADER_GETLOC(rimIntensity)
    GFX_SHADER_GETLOC(rimPower)

    GFX_SHADER_GETLOC(envAmbientFactor)

    //lights
    GFX_SHADER_GETLOC(lightsAmount)
    GFX_SHADER_GETLOC(lightsType)
    GFX_SHADER_GETLOC(lightsFov)
#ifndef GX_LEAN_RELEASE
    //ai: precomputed normalized directions and spot cone cosines (non-Lean).
    GFX_SHADER_GETLOC(lightsSpotCos)
#endif
    GFX_SHADER_GETLOC(lightsBrightness)
    GFX_SHADER_GETLOC(lightsPos)
    GFX_SHADER_GETLOC(lightsDir)
    GFX_SHADER_GETLOC(lightsColor)
    GFX_SHADER_GETLOC(lightsAttenConst)
    GFX_SHADER_GETLOC(lightsAttenLinear)
    GFX_SHADER_GETLOC(lightsAttenQuad)
    GFX_SHADER_GETLOC(lightsDiffuseFactor)
    GFX_SHADER_GETLOC(lightsSpecularFactor)

    //opencode: light cookies — use gX_RHI_GetUniformLocation directly (raylib's
    //   GetShaderLocation returns -1 for custom uniforms not in RL_SHADER_LOC_*).
    shader->locations.lightsCookieAtlasLoc = gX_RHI_GetUniformLocation(shader->shader.id, "lightsCookieAtlas");
    shader->locations.lightsCookieRectsLoc = gX_RHI_GetUniformLocation(shader->shader.id, "lightsCookieRects");
    shader->locations.lightsCookieEnabledLoc = gX_RHI_GetUniformLocation(shader->shader.id, "lightsCookieEnabled");
    
    //lights
    GFX_SHADER_GETLOC(shadowMode)
    GFX_SHADER_GETLOC(shadowDiffuseBias)
    GFX_SHADER_GETLOC(shadowSpecularBias)
    GFX_SHADER_GETLOC(pbrShadowAmbient)
    
    //opencode: point light shadows (looked up directly since they use sampler arrays)
    shader->locations.pointShadowMapsLoc = gX_Shader_GetLocation(shader->shader, "pointShadowMaps");
    shader->locations.pointShadowFarPlanesLoc = gX_Shader_GetLocation(shader->shader, "pointShadowFarPlanes");
    shader->locations.pointShadowRangesLoc = gX_Shader_GetLocation(shader->shader, "pointShadowRanges");
    
    //model
    GFX_SHADER_GETLOC(albedoFactor)
    GFX_SHADER_GETLOC(metalnessFactor)
    GFX_SHADER_GETLOC(modelShininess)
    GFX_SHADER_GETLOC(albedoColor)
    GFX_SHADER_GETLOC(metalnessColor)
    
    //opencode: specular color tint
    GFX_SHADER_GETLOC(specularColor)

    //model matrices
    GFX_SHADER_GETLOC(matModel)
    GFX_SHADER_GETLOC(gX_ModelMatrix)
    GFX_SHADER_GETLOC(matNormal)
    GFX_SHADER_GETLOC(ssrNormalPass)
    GFX_SHADER_GETLOC(ssrMaterialPass)
    GFX_SHADER_GETLOC(planarOwnerPass)
    GFX_SHADER_GETLOC(planarOwnerId)
    GFX_SHADER_GETLOC(planarOwnerMap)
    GFX_SHADER_GETLOC(hasPlanarOwnerMap)
    GFX_SHADER_GETLOC(planarOwnerGate)

    //opencode: PBR roughness/AO
    GFX_SHADER_GETLOC(hasRoughnessMap)
    GFX_SHADER_GETLOC(hasAoMap)
    GFX_SHADER_GETLOC(roughness)
    GFX_SHADER_GETLOC(ao)
    GFX_SHADER_GETLOC(roughnessMapScale)
    GFX_SHADER_GETLOC(roughnessMapOffset)
    GFX_SHADER_GETLOC(roughnessMapFactor)
    GFX_SHADER_GETLOC(aoMapScale)
    GFX_SHADER_GETLOC(aoMapOffset)
    GFX_SHADER_GETLOC(aoMapFactor)
    //opencode: emissive
    GFX_SHADER_GETLOC(hasEmissiveMap)
    GFX_SHADER_GETLOC(emissiveFactor)
    GFX_SHADER_GETLOC(emissiveColor)
    GFX_SHADER_GETLOC(lightMarkerMode)
    //opencode: emission map scale/offset
    GFX_SHADER_GETLOC(emissiveMapScale)
    GFX_SHADER_GETLOC(emissiveMapOffset)
    GFX_SHADER_GETLOC(emissiveMapFactor)
    
    //opencode: alpha test
    GFX_SHADER_GETLOC(enableAlphaTest)
    GFX_SHADER_GETLOC(alphaCutoff)
    
    //opencode: alpha blending
    GFX_SHADER_GETLOC(blendOpacity)
    
    //opencode: planar reflection
    GFX_SHADER_GETLOC(reflTex)
    GFX_SHADER_GETLOC(reflMVP)
    GFX_SHADER_GETLOC(planarReflection)
    GFX_SHADER_GETLOC(planarDepthMap)
    GFX_SHADER_GETLOC(hasPlanarDepth)
    GFX_SHADER_GETLOC(planarReflectionStrength)
    GFX_SHADER_GETLOC(mirrorFill)
    shader->locations.planarWeightDebugLoc = gX_Shader_GetLocation(shader->shader,
        "planarWeightDebug");
    shader->locations.curvedNormalWeightLoc = gX_Shader_GetLocation(shader->shader,
        "curvedNormalWeight");
    shader->locations.curvedDirDebugLoc = gX_Shader_GetLocation(shader->shader,
        "curvedDirDebug");
    shader->locations.planarOwnerCurvedLoc = gX_Shader_GetLocation(shader->shader,
        "planarOwnerCurved");
    //opencode: non-planar reflection (GTA4/5 style) + wave displacement
    GFX_SHADER_GETLOC(nonPlanarReflection)
    shader->locations.curvedExactBoxLoc = gX_Shader_GetLocation(shader->shader,
        "gXCurvedExactBox");
    GFX_SHADER_GETLOC(reflectionPlaneNormal)
    GFX_SHADER_GETLOC(reflectionPlaneHeight)
    GFX_SHADER_GETLOC(waveAmplitude)
    GFX_SHADER_GETLOC(gxTime)
    //opencode: parallax-corrected cubemap
    GFX_SHADER_GETLOC(cubePos)
    GFX_SHADER_GETLOC(cubeSize)
    //opencode: probe-grid blend — second-nearest probe (unit 31)
    GFX_SHADER_GETLOC(cubeMapB)
    GFX_SHADER_GETLOC(cubePosB)
    GFX_SHADER_GETLOC(probeBlendB)
    GFX_SHADER_GETLOC(reflectionSource)
    GFX_SHADER_GETLOC(reflectionDebug)
    GFX_SHADER_GETLOC(reflectionF0)
    //opencode: refractive materials
    GFX_SHADER_GETLOC(refractiveIndex)
    GFX_SHADER_GETLOC(enableRefraction)
    GFX_SHADER_GETLOC(glassDebug)
    GFX_SHADER_GETLOC(colorTransmission)
    GFX_SHADER_GETLOC(transmissionTintStrength)
    GFX_SHADER_GETLOC(bgTex)
    GFX_SHADER_GETLOC(ssaoMap)

    //opencode: TAA jitter
    GFX_SHADER_GETLOC(taaJitter)

    //opencode: oracle (Paper 1) - per-frame PCF seed
    GFX_SHADER_GETLOC(oracleSeed)
    GFX_SHADER_GETLOC(oracleSeedActive)
    //opencode: oracle estimator - single-light Monte Carlo pick
    GFX_SHADER_GETLOC(oracleEstimateActive)
    //opencode: oracle multi-ray (Paper 1) - rays per pixel per frame
    GFX_SHADER_GETLOC(oracleRayCount)
    //opencode: Paper 1 M1 - cosine-hemisphere environment transport oracle
    GFX_SHADER_GETLOC(oraclePathActive)
    //opencode: M1 - transparent roughness-alpha repair pass flag
    GFX_SHADER_GETLOC(roughnessAlpha)

    //opencode: view/projection matrices
    GFX_SHADER_GETLOC(matView)
    GFX_SHADER_GETLOC(matProjection)

    //opencode: IBL
    GFX_SHADER_GETLOC(irradianceMap)
    GFX_SHADER_GETLOC(prefilterMap)
    //opencode: v0.3.8 - fog delta LUT
    shader->locations.fogLutMapLoc = gX_Shader_GetLocation(shader->shader, "fogLutMap");
    shader->locations.hasFogLutLoc = gX_Shader_GetLocation(shader->shader, "hasFogLut");
    //opencode: brdf LUT — shader name is "bdrfMap", store to brdfLutLoc
    shader->locations.brdfLutLoc = gX_Shader_GetLocation(shader->shader, "bdrfMap");
    //opencode: IBL cubemaps were never cached — the struct default 0 routed
    //   the cube binds to uniform 0 instead of the irradiance/prefilter
    //   samplers, leaving PBR ambient black (or sampling the albedo unit).
    shader->locations.irradianceMapLoc = gX_Shader_GetLocation(shader->shader, "irradianceMap");
    shader->locations.prefilterMapLoc = gX_Shader_GetLocation(shader->shader, "prefilterMap");

    //opencode: reflection bias, gloss map, flat shading
    GFX_SHADER_GETLOC(reflectionBias)
    GFX_SHADER_GETLOC(hasGlossMap)
    GFX_SHADER_GETLOC(glossMap)
    GFX_SHADER_GETLOC(enableFlat)
    GFX_SHADER_GETLOC(flipNormals)

    //opencode: configurable shader tuning constants
    GFX_SHADER_GETLOC(shadowBiasMax)
    GFX_SHADER_GETLOC(shadowBiasMin)
    GFX_SHADER_GETLOC(parallaxMinLayers)
    GFX_SHADER_GETLOC(parallaxMaxLayers)
    GFX_SHADER_GETLOC(parallaxOffset)
    GFX_SHADER_GETLOC(parallaxShadowOffset)
    GFX_SHADER_GETLOC(parallaxShadowSteps)
    GFX_SHADER_GETLOC(pointShadowBias)
    GFX_SHADER_GETLOC(pointShadowExtra)
    GFX_SHADER_GETLOC(pointShadowMinBias)
    GFX_SHADER_GETLOC(tangentLengthThreshold)
    GFX_SHADER_GETLOC(normalYThreshold)

    //opencode: CSM — single sampler2DArray (name must match standard.frag
    //   declaration csmShadowMapArray — the old "csmShadowMap" query was a
    //   silent -1, leaving the array never bound)
    GFX_SHADER_GETLOC(csmShadowMapArray)
    GFX_SHADER_GETLOC(csmSplits)
    GFX_SHADER_GETLOC(csmValidFar)
    GFX_SHADER_GETLOC(csmBlendScale)
    GFX_SHADER_GETLOC(cascadeCount)
    //opencode: csmVP is a mat4[4] array — needs special lookup
    shader->locations.csmVPLoc = gX_Shader_GetLocation(shader->shader, "csmVP");
    //opencode: hardware instancing uniforms
    GFX_SHADER_GETLOC(instanceCount)
    GFX_SHADER_GETLOC(instanceMatrices)
    
    return 0;
}

gX_I0 gX_RendererGFX_Shader_BindTextureUniforms(gX_RendererGFX_Shader *shader) {
    // Populate raylib locs array for material texture sampler binding
    // This ensures raylib's mesh drawing binds textures to correct sampler uniforms
    // raylib locs indices: ALBEDO=15, METALNESS=16, NORMAL=17, ROUGHNESS=18,
    // OCCLUSION=19, EMISSION=20, HEIGHT=21, CUBEMAP=22, IRRADIANCE=23, PREFILTER=24, BRDF=25
    if (shader->shader.id > 0 && shader->shader.locs != NULL) {
        shader->shader.locs[15] = gX_Shader_GetLocation(shader->shader, "albedoMap");
        shader->shader.locs[16] = gX_Shader_GetLocation(shader->shader, "metalnessMap");
        shader->shader.locs[17] = gX_Shader_GetLocation(shader->shader, "normalMap");
        shader->shader.locs[18] = gX_Shader_GetLocation(shader->shader, "roughnessMap");
        shader->shader.locs[19] = gX_Shader_GetLocation(shader->shader, "occlusionMap");
        shader->shader.locs[20] = gX_Shader_GetLocation(shader->shader, "emissionMap");
        shader->shader.locs[21] = gX_Shader_GetLocation(shader->shader, "heightMap");
        shader->shader.locs[22] = gX_Shader_GetLocation(shader->shader, "cubeMap");
        shader->shader.locs[23] = gX_Shader_GetLocation(shader->shader, "irradianceMap");
        shader->shader.locs[24] = gX_Shader_GetLocation(shader->shader, "prefilterMap");
        shader->shader.locs[25] = gX_Shader_GetLocation(shader->shader, "bdrfMap");
        //opencode: glossMap at loc 26 (extra slot, not in standard raylib material maps)
        shader->shader.locs[26] = gX_Shader_GetLocation(shader->shader, "glossMap");
    }
}

//opencode: hot-reload callback — re-query locations, rebind texture uniforms, recreate UBOs
static gX_I0 gX_RendererGFX_Shader_OnReload(gX_Shader *unused, gX_I0 *userData) {
    (void)unused;
    gX_RendererGFX_Shader *shader = (gX_RendererGFX_Shader *)userData;
    //opencode: mark locations stale so effect shaders (bloom/dof/taa/mb/godray/
    //   lensflare/fog/ssr/ssao) re-cache their per-effect uniform locations —
    //   they cache once and would otherwise keep uploading to the OLD program.
    shader->locsStale = true;
    gX_RendererGFX_Shader_Load_Locations(shader);
    gX_RendererGFX_Shader_BindTextureUniforms(shader);

    if (shader->uboStandard > 0) {
        gX_RHI_Buffer_Delete(shader->uboStandard);
        shader->uboStandard = 0;
    }
    shader->uboStandardIndex = -1;
    shader->uboStandardIndex = gX_RHI_GetUniformBlockIndex(shader->shader.id, "gX_Std");
    if (shader->uboStandardIndex != (gX_I32)gX_RHI_INVALID_INDEX && shader->uboStandardIndex >= 0) {
        gX_RHI_UniformBlockBinding(shader->shader.id, (gX_U32)shader->uboStandardIndex, 0);
        shader->uboStandard = gX_RHI_Buffer_Create("ubo_standard");
        gX_RHI_Buffer_Bind(gX_RHI_UNIFORM_BUFFER, shader->uboStandard);
        gX_RHI_Buffer_Data(gX_RHI_UNIFORM_BUFFER, (gX_U32)sizeof(gX_UBO_Standard), NULL, gX_RHI_DYNAMIC_DRAW);
        gX_RHI_Buffer_Bind(gX_RHI_UNIFORM_BUFFER, 0);
    }
}

static gX_I0 gX_RendererGFX_Shader_Watch(gX_RendererGFX_Shader *shader) {
    if (shader->shader.id <= 0
        || shader->shader.id == gX_RHI_Shader_GetDefault()) return;
    gX_I8 vert[gX_GFX_PATH_BUFFER] = {0}, frag[gX_GFX_PATH_BUFFER] = {0};
    if (shader->vertPath[0])
        snprintf(vert, sizeof(vert), "%s", shader->vertPath);
    if (shader->fragPath[0])
        snprintf(frag, sizeof(frag), "%s", shader->fragPath);
    gX_Shader_Compiler_Watch_Ex(shader->shader,
        vert[0] ? vert : NULL, frag[0] ? frag : NULL, NULL,
        gX_RendererGFX_Shader_OnReload, (gX_I0 *)shader);
    //ai: GX-I111 — automatic file-watch reloads run the same interface
    //    admission as the explicit reload transaction.
    gX_Shader_Compiler_SetValidator(shader->shader,
        gX_RendererGFX_Shader_ValidateCandidate, (gX_I0 *)shader);
    if (shader->defines[0])
        gX_Shader_Compiler_SetDefines(shader->shader, shader->defines);
}

static gX_I32 gX_RendererGFX_Shader_LoadInternal(
    gX_RendererGFX_Shader *shader, gX_I1 watch) {
    //opencode: every new program requires consumers to refresh their cached locations
    shader->locsStale = true;
    //opencode: use local buffers for vert/frag paths — gX_Text_Format may use a
    //   single static buffer (GLFW), causing the SECOND call to overwrite the
    //   first, making both vert and frag point to the same string.
    gX_I8 vert[gX_GFX_PATH_BUFFER] = {0}, frag[gX_GFX_PATH_BUFFER] = {0};
    //ai: paths are data, never format strings; a '%' in a resource name must
    //   not turn into a format-string read (format-security).
    if (shader->vertPath[0] != '\0')
        snprintf(vert, sizeof(vert), "%s", shader->vertPath);
    if (shader->fragPath[0] != '\0')
        snprintf(frag, sizeof(frag), "%s", shader->fragPath);
    //opencode: use Compile_Level when shaderType is set (feature level system)
    gX_I8 *definesPtr = shader->defines[0] ? shader->defines : NULL;
    gX_Shader compiled = {0};
    if (shader->shaderType >= 0 && shader->shaderType < GX_SHADER_TYPE_COUNT) {
        //opencode: request the max feature level — gX_Shader_Compile_Level
        //   clamps by template cap AND caps-driven backend maxLevel (D7).
        compiled = gX_Shader_Compile_Level(
            (gX_ShaderType)shader->shaderType,
            (gX_F32)GX_SHADER_LEVEL_MAX, 0, definesPtr);
    } else {
        // Legacy path (fallback)
        compiled = gX_Shader_Load_Ex(
            vert[0] ? vert : NULL,
            frag[0] ? frag : NULL,
            definesPtr);
    }
    //ai: GX-I171 — reject a borrowed/zero program before touching the shared
    //    default location table or any owner state.
    if (compiled.id == 0
        || compiled.id == gX_RHI_Shader_GetDefault()) {
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "GFX_SHADER: rejected borrowed/zero program [%s:%s] id=%u",
            shader->vertPath, shader->fragPath, compiled.id);
        gX_Shader_Unload(compiled);
        shader->shader = (gX_Shader){0};
        shader->loaded = false;
        shader->loadAsap = false;
        return 0;
    }
    {
        const gX_RHI_Caps *caps = gX_RHI_GetCaps();
        gX_U32 activeSamplers =
            gfx_shader_active_sampler_count(compiled);
        gX_I32 fragCap = caps ? (caps->maxFragmentTextureUnits > 0
            ? caps->maxFragmentTextureUnits : caps->maxTextureUnits) : 0;
        if (!caps || caps->maxBonePalette <= 0
            || caps->maxInstancePalette <= 0
            || (fragCap > 0 ? activeSamplers > (gX_U32)fragCap
                : activeSamplers != 0)) {
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "GFX_SHADER_SAMPLER/BUDGET: rejected %s active=%u limit=%d",
                shader->fragPath, activeSamplers, fragCap);
            gX_Shader_Unload(compiled);
            shader->shader = (gX_Shader){0};
            shader->loaded = false;
            shader->loadAsap = false;
            return 0;
        }
    }
    //ai: GX-I232 P2-5 — a cold load must pass the same reflected owner
    //    interface check as a replacement before locations, bindings, UBO,
    //    watch registration or loaded state are published. Test hooks stay
    //    scoped to replacement candidates so cold baselines remain untouched.
    if (!gX_RendererGFX_Shader_InterfaceOk(shader, compiled, 0)) {
        if (watch)
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "GFX_SHADER_COLD_INTERFACE: rejected %s — interface incomplete",
                shader->fragPath);
        gX_Shader_Unload(compiled);
        shader->shader = (gX_Shader){0};
        shader->loaded = false;
        shader->loadAsap = false;
        return 0;
    }
    shader->shader = compiled;
    gX_RendererGFX_Shader_Load_Locations(shader);
    gX_RendererGFX_Shader_BindTextureUniforms(shader);
    shader->loaded = true;
    gX_GL_RawRegister(shader->shader.id);
    gX_TraceLog_GFX(gX_LOG_NOTICE,"loaded shader [%s:%s] id=%u",shader->vertPath,shader->fragPath,shader->shader.id);

    //opencode: initialize std140 UBO for the standard block (binding 0)
    shader->uboStandard = 0;
    shader->uboStandardIndex = -1;
    if (shader->shader.id > 0) {
        memset(&shader->uboData, 0, sizeof(shader->uboData));
        shader->uboStandardIndex = gX_RHI_GetUniformBlockIndex(shader->shader.id, "gX_Std");
        if (shader->uboStandardIndex != (gX_I32)gX_RHI_INVALID_INDEX && shader->uboStandardIndex >= 0) {
            gX_RHI_UniformBlockBinding(shader->shader.id, (gX_U32)shader->uboStandardIndex, 0);
            shader->uboStandard = gX_RHI_Buffer_Create("ubo_standard");
            gX_RHI_Buffer_Bind(gX_RHI_UNIFORM_BUFFER, shader->uboStandard);
            gX_RHI_Buffer_Data(gX_RHI_UNIFORM_BUFFER, (gX_U32)sizeof(gX_UBO_Standard), NULL, gX_RHI_DYNAMIC_DRAW);
            gX_RHI_Buffer_Bind(gX_RHI_UNIFORM_BUFFER, 0);
            gX_TraceLog_GFX(gX_LOG_TRACE, "gX_Std UBO created: id=%u, blockIndex=%d, size=%zu",
                shader->uboStandard, shader->uboStandardIndex, sizeof(gX_UBO_Standard));
        } else {
            //opencode: UBO not found — query active uniform blocks for diagnostics
            gX_I32 activeBlocks = 0;
            gX_RHI_GetProgramiv(shader->shader.id, gX_RHI_ACTIVE_UNIFORM_BLOCKS, &activeBlocks);
            gX_TraceLog_GFX(gX_LOG_DEBUG, "gX_Std UBO: no block found (shader has %d active uniform blocks) — "
                "falling back to individual uniforms. This is expected on raylib/NVIDIA GL config "
                "where UBO blocks are stripped by the shader loader.", activeBlocks);
        }
    }

    //opencode: watch for hot-reload with callback, store defines for recompile
    if (watch && shader->shader.id > 0)
        gX_RendererGFX_Shader_Watch(shader);
    return 0;
}

gX_I32 gX_RendererGFX_Shader_Load(gX_RendererGFX_Shader *shader) {
    return gX_RendererGFX_Shader_LoadInternal(shader, 1);
}

//ai: GX-I111 — required active interface per fixed-pass owner, including
//    exact reflected types. Only uniforms the pass always consumes are listed.
typedef struct {
    const gX_I8 *name;
    gX_U32 type;
} gX_RendererGFX_ShaderRequirement;

static gX_I1 gX_RendererGFX_Shader_HasUniform(gX_Shader shader,
    const gX_I8 *name, gX_U32 type) {
    if (shader.id == 0) return 0;
    gX_I32 active = 0;
    gX_RHI_GetProgramiv(shader.id, gX_RHI_ACTIVE_UNIFORMS, &active);
    for (gX_I32 i = 0; i < active; i++) {
        gX_I8 found[96] = {0};
        gX_I32 size = 0;
        gX_U32 foundType = 0;
        gX_RHI_GetActiveUniform(shader.id, (gX_U32)i, found,
            sizeof(found), &size, &foundType);
        if (strcmp((const char *)found, (const char *)name) == 0)
            return foundType == type;
    }
    return 0;
}

static gX_I1 gX_RendererGFX_Shader_InterfaceOk(
    const gX_RendererGFX_Shader *shader, gX_Shader candidate,
    gX_I1 allowHooks) {
    (void)allowHooks;
    static const gX_RendererGFX_ShaderRequirement standardReq[] = {
        {"gX_ModelMatrix", gX_RHI_FLOAT_MAT4},
        {"matView", gX_RHI_FLOAT_MAT4},
        {"matProjection", gX_RHI_FLOAT_MAT4},
        {"csmShadowMapArray", gX_RHI_SAMPLER_2D_ARRAY},
        {"pointShadowMaps", gX_RHI_SAMPLER_2D_ARRAY},
        {"cubeMap", gX_RHI_SAMPLER_CUBE},
        {"lightGridTex", gX_RHI_UNSIGNED_INT_SAMPLER_2D},
    };
    static const gX_RendererGFX_ShaderRequirement depthVisReq[] = {
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"nearPlane", gX_RHI_FLOAT},
        {"farPlane", gX_RHI_FLOAT},
    };
    static const gX_RendererGFX_ShaderRequirement skyReq[] = {
        {"cpos", gX_RHI_FLOAT_VEC3},
        {"ctarget", gX_RHI_FLOAT_VEC3},
        {"cup", gX_RHI_FLOAT_VEC3},
        {"cfov", gX_RHI_FLOAT},
        {"res", gX_RHI_FLOAT_VEC2},
        {"sunDir", gX_RHI_FLOAT_VEC3},
    };
    static const gX_RendererGFX_ShaderRequirement tonemapReq[] = {
        {"sceneTex", gX_RHI_SAMPLER_2D},
        {"exposure", gX_RHI_FLOAT},
    };
    static const gX_RendererGFX_ShaderRequirement bloomReq[] = {
        {"sceneTex", gX_RHI_SAMPLER_2D},
        {"threshold", gX_RHI_FLOAT},
    };
    static const gX_RendererGFX_ShaderRequirement ssrReq[] = {
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"colorMap", gX_RHI_SAMPLER_2D},
        {"hizMap", gX_RHI_SAMPLER_2D},
    };
    static const gX_RendererGFX_ShaderRequirement luminanceReq[] = {
        {"sceneTex", gX_RHI_SAMPLER_2D},
    };
    static const gX_RendererGFX_ShaderRequirement fxaaReq[] = {
        {"sceneTex", gX_RHI_SAMPLER_2D},
        {"resolution", gX_RHI_FLOAT_VEC2},
    };
    static const gX_RendererGFX_ShaderRequirement bloomCompositeReq[] = {
        {"sceneTex", gX_RHI_SAMPLER_2D},
        {"bloomTex", gX_RHI_SAMPLER_2D},
        {"intensity", gX_RHI_FLOAT},
    };
    static const gX_RendererGFX_ShaderRequirement motionBlurReq[] = {
        {"colorMap", gX_RHI_SAMPLER_2D},
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"velocityMap", gX_RHI_SAMPLER_2D},
    };
    static const gX_RendererGFX_ShaderRequirement taaReq[] = {
        {"colorMap", gX_RHI_SAMPLER_2D},
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"historyMap", gX_RHI_SAMPLER_2D},
        {"velocityMap", gX_RHI_SAMPLER_2D},
        {"prevVP", gX_RHI_FLOAT_MAT4},
        {"invVP", gX_RHI_FLOAT_MAT4},
        {"resolution", gX_RHI_FLOAT_VEC2},
    };
    static const gX_RendererGFX_ShaderRequirement ssaoBlurReq[] = {
        {"ssaoMap", gX_RHI_SAMPLER_2D},
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"resolution", gX_RHI_FLOAT_VEC2},
    };
    static const gX_RendererGFX_ShaderRequirement gtaoReq[] = {
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"invProjection", gX_RHI_FLOAT_MAT4},
        {"projection", gX_RHI_FLOAT_MAT4},
        {"resolution", gX_RHI_FLOAT_VEC2},
    };
    static const gX_RendererGFX_ShaderRequirement gtaoAccumReq[] = {
        {"currentMap", gX_RHI_SAMPLER_2D},
        {"historyMap", gX_RHI_SAMPLER_2D},
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"velocityMap", gX_RHI_SAMPLER_2D},
        {"resolution", gX_RHI_FLOAT_VEC2},
    };
    static const gX_RendererGFX_ShaderRequirement ssgiReq[] = {
        {"sceneColor", gX_RHI_SAMPLER_2D},
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"invProjection", gX_RHI_FLOAT_MAT4},
        {"projection", gX_RHI_FLOAT_MAT4},
        {"resolution", gX_RHI_FLOAT_VEC2},
    };
    static const gX_RendererGFX_ShaderRequirement ssgiBlurReq[] = {
        {"ssgiMap", gX_RHI_SAMPLER_2D},
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"resolution", gX_RHI_FLOAT_VEC2},
    };
    static const gX_RendererGFX_ShaderRequirement ssgiAccumReq[] = {
        {"currentMap", gX_RHI_SAMPLER_2D},
        {"historyMap", gX_RHI_SAMPLER_2D},
        {"velocityMap", gX_RHI_SAMPLER_2D},
        {"resolution", gX_RHI_FLOAT_VEC2},
    };
    static const gX_RendererGFX_ShaderRequirement hizReq[] = {
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"hizMap", gX_RHI_SAMPLER_2D},
        {"mode", gX_RHI_INT},
        {"srcLevel", gX_RHI_INT},
    };
    static const gX_RendererGFX_ShaderRequirement dofCocReq[] = {
        {"depthMap", gX_RHI_SAMPLER_2D},
        {"focalDistance", gX_RHI_FLOAT},
        {"focalRange", gX_RHI_FLOAT},
    };
    static const gX_RendererGFX_ShaderRequirement dofBlurReq[] = {
        {"colorMap", gX_RHI_SAMPLER_2D},
        {"cocMap", gX_RHI_SAMPLER_2D},
        {"direction", gX_RHI_FLOAT_VEC2},
        {"resolution", gX_RHI_FLOAT_VEC2},
    };
    static const gX_RendererGFX_ShaderRequirement dofCompositeReq[] = {
        {"colorMap", gX_RHI_SAMPLER_2D},
        {"blurMap", gX_RHI_SAMPLER_2D},
        {"cocMap", gX_RHI_SAMPLER_2D},
        {"depthMap", gX_RHI_SAMPLER_2D},
    };
    static const gX_RendererGFX_ShaderRequirement iblReq[] = {
        {"sourceMap", gX_RHI_SAMPLER_CUBE},
        {"captureView", gX_RHI_FLOAT_MAT4},
    };
    static const gX_RendererGFX_ShaderRequirement fogGenReq[] = {
        {"sceneColor", gX_RHI_SAMPLER_2D},
        {"sceneDepth", gX_RHI_SAMPLER_2D},
        {"sunDir", gX_RHI_FLOAT_VEC3},
        //ai: GX-I133 F03 — the generation transform and mode are essential;
        //    a candidate missing one of these must not replace the live program.
        {"lutMode", gX_RHI_INT},
        {"invProjection", gX_RHI_FLOAT_MAT4},
        {"invView", gX_RHI_FLOAT_MAT4},
        {"cameraPos", gX_RHI_FLOAT_VEC3},
        {"density", gX_RHI_FLOAT},
        {"heightFalloff", gX_RHI_FLOAT},
        {"scattering", gX_RHI_FLOAT},
        {"fogSunColor", gX_RHI_FLOAT_VEC3},
        {"fogSunBrightness", gX_RHI_FLOAT},
        {"fogVolumeColor", gX_RHI_FLOAT_VEC3},
        {"hgAsymmetry", gX_RHI_FLOAT},
    };
    static const gX_RendererGFX_ShaderRequirement fogBlendReq[] = {
        {"fogMap", gX_RHI_SAMPLER_2D},
    };
    static const gX_RendererGFX_ShaderRequirement bloomBlurReq[] = {
        {"inputTex", gX_RHI_SAMPLER_2D},
        {"resolution", gX_RHI_FLOAT_VEC2},
        {"amount", gX_RHI_FLOAT},
    };
    static const gX_RendererGFX_ShaderRequirement paletteReq[] = {
        {"sceneTex", gX_RHI_SAMPLER_2D},
        {"paletteMode", gX_RHI_INT},
        {"ditherMode", gX_RHI_INT},
        {"ditherSeed", gX_RHI_FLOAT},
        {"ditherStrength", gX_RHI_FLOAT},
    };
    static const gX_RendererGFX_ShaderRequirement interlaceReq[] = {
        {"sceneTex", gX_RHI_SAMPLER_2D},
        {"interlaceMode", gX_RHI_INT},
        {"interlaceStrength", gX_RHI_FLOAT},
        {"interlacePhase", gX_RHI_FLOAT},
    };
    static const gX_RendererGFX_ShaderRequirement alphaMaskReq[] = {
        {"maskDepth", gX_RHI_SAMPLER_2D},
    };
    static const gX_RendererGFX_ShaderRequirement pointDepthReq[] = {
        {"lightPos", gX_RHI_FLOAT_VEC3},
        {"farPlane", gX_RHI_FLOAT},
    };
    const gX_RendererGFX_ShaderRequirement *required = NULL;
    gX_U32 count = 0;
    const char *frag = (const char *)shader->fragPath;
    if (strstr(frag, "standard.frag")) {
        required = standardReq;
        count = sizeof(standardReq) / sizeof(standardReq[0]);
    } else if (strstr(frag, "gfx_depth_visualizer.frag")) {
        required = depthVisReq;
        count = sizeof(depthVisReq) / sizeof(depthVisReq[0]);
    } else if (strstr(frag, "sky_new.frag")) {
        required = skyReq;
        count = sizeof(skyReq) / sizeof(skyReq[0]);
    } else if (strstr(frag, "gfx_tonemap.frag")) {
        required = tonemapReq;
        count = sizeof(tonemapReq) / sizeof(tonemapReq[0]);
    } else if (strstr(frag, "gfx_bloom_extract.frag")) {
        required = bloomReq;
        count = sizeof(bloomReq) / sizeof(bloomReq[0]);
    } else if (strstr(frag, "gfx_ssr.frag")) {
        required = ssrReq;
        count = sizeof(ssrReq) / sizeof(ssrReq[0]);
    } else if (strstr(frag, "gfx_luminance.frag")) {
        required = luminanceReq;
        count = sizeof(luminanceReq) / sizeof(luminanceReq[0]);
    } else if (strstr(frag, "gfx_fxaa.frag")) {
        required = fxaaReq;
        count = sizeof(fxaaReq) / sizeof(fxaaReq[0]);
    } else if (strstr(frag, "gfx_bloom_composite.frag")) {
        required = bloomCompositeReq;
        count = sizeof(bloomCompositeReq) / sizeof(bloomCompositeReq[0]);
    } else if (strstr(frag, "gfx_motionblur.frag")) {
        required = motionBlurReq;
        count = sizeof(motionBlurReq) / sizeof(motionBlurReq[0]);
    } else if (strstr(frag, "gfx_taa_resolve.frag")) {
        required = taaReq;
        count = sizeof(taaReq) / sizeof(taaReq[0]);
    } else if (strstr(frag, "gfx_ssao_blur.frag")) {
        required = ssaoBlurReq;
        count = sizeof(ssaoBlurReq) / sizeof(ssaoBlurReq[0]);
    } else if (strstr(frag, "gfx_gtao.frag")) {
        required = gtaoReq;
        count = sizeof(gtaoReq) / sizeof(gtaoReq[0]);
    } else if (strstr(frag, "gfx_gtao_accum.frag")) {
        required = gtaoAccumReq;
        count = sizeof(gtaoAccumReq) / sizeof(gtaoAccumReq[0]);
    } else if (strstr(frag, "gfx_ssgi.frag")) {
        required = ssgiReq;
        count = sizeof(ssgiReq) / sizeof(ssgiReq[0]);
    } else if (strstr(frag, "gfx_ssgi_blur.frag")) {
        required = ssgiBlurReq;
        count = sizeof(ssgiBlurReq) / sizeof(ssgiBlurReq[0]);
    } else if (strstr(frag, "gfx_ssgi_accum.frag")) {
        required = ssgiAccumReq;
        count = sizeof(ssgiAccumReq) / sizeof(ssgiAccumReq[0]);
    } else if (strstr(frag, "gfx_hiz.frag")) {
        required = hizReq;
        count = sizeof(hizReq) / sizeof(hizReq[0]);
    } else if (strstr(frag, "gfx_dof_coc.frag")) {
        required = dofCocReq;
        count = sizeof(dofCocReq) / sizeof(dofCocReq[0]);
    } else if (strstr(frag, "gfx_dof_blur.frag")) {
        required = dofBlurReq;
        count = sizeof(dofBlurReq) / sizeof(dofBlurReq[0]);
    } else if (strstr(frag, "gfx_dof_composite.frag")) {
        required = dofCompositeReq;
        count = sizeof(dofCompositeReq) / sizeof(dofCompositeReq[0]);
    } else if (strstr(frag, "gfx_ibl_irradiance.frag")
        || strstr(frag, "gfx_ibl_prefilter.frag")) {
        required = iblReq;
        count = sizeof(iblReq) / sizeof(iblReq[0]);
    } else if (strstr(frag, "gfx_fog_vol_gen.frag")) {
        required = fogGenReq;
        count = sizeof(fogGenReq) / sizeof(fogGenReq[0]);
    } else if (strstr(frag, "gfx_fog_vol_blend.frag")) {
        required = fogBlendReq;
        count = sizeof(fogBlendReq) / sizeof(fogBlendReq[0]);
    } else if (strstr(frag, "gfx_bloom_blur_h.frag")
        || strstr(frag, "gfx_bloom_blur_v.frag")) {
        required = bloomBlurReq;
        count = sizeof(bloomBlurReq) / sizeof(bloomBlurReq[0]);
    } else if (strstr(frag, "gfx_palette.frag")) {
        required = paletteReq;
        count = sizeof(paletteReq) / sizeof(paletteReq[0]);
    } else if (strstr(frag, "gfx_interlace.frag")) {
        required = interlaceReq;
        count = sizeof(interlaceReq) / sizeof(interlaceReq[0]);
    } else if (strstr(frag, "gfx_alpha_mask.frag")) {
        required = alphaMaskReq;
        count = sizeof(alphaMaskReq) / sizeof(alphaMaskReq[0]);
    } else if (strstr(frag, "gfx_pointdepth.frag")) {
        required = pointDepthReq;
        count = sizeof(pointDepthReq) / sizeof(pointDepthReq[0]);
    }
#ifndef GX_LEAN_RELEASE
    if (allowHooks && count > 0 && (getenv("GX_T_GFX_SHADER_INTERFACE_FAIL")
        || (getenv("GX_T_SSGI_SHADER_FAIL")
            && strstr(frag, "gfx_ssgi.frag"))))
        return 0;
#endif
#ifndef GX_LEAN_RELEASE
    const gX_I8 *omitHook = allowHooks
        ? getenv("GX_T_SHADER_INTERFACE_OMIT") : NULL;
#endif
    for (gX_U32 i = 0; i < count; i++)
    {
#ifndef GX_LEAN_RELEASE
        //ai: GX-I133 F03 — simulate a candidate that renamed or dropped one
        //    required uniform; the live program must be retained.
        if (omitHook && omitHook[0]
            && strcmp(required[i].name, (const char *)omitHook) == 0)
            return 0;
#endif
        if (!gX_RendererGFX_Shader_HasUniform(candidate,
                required[i].name, required[i].type)) return 0;
    }
    {
        const gX_RHI_Caps *caps = gX_RHI_GetCaps();
        gX_I32 fragCap = caps ? (caps->maxFragmentTextureUnits > 0
            ? caps->maxFragmentTextureUnits : caps->maxTextureUnits) : 0;
        gX_U32 activeSamplers = gfx_shader_active_sampler_count(candidate);
        if (activeSamplers > (fragCap > 0 ? (gX_U32)fragCap : 0)) return 0;
    }
    return 1;
}

static gX_I1 gX_RendererGFX_Shader_ValidateCandidate(gX_Shader candidate,
    gX_I0 *userData) {
    gX_RendererGFX_Shader *shader = (gX_RendererGFX_Shader *)userData;
    return shader && gX_RendererGFX_Shader_InterfaceOk(shader, candidate, 1);
}

//ai: GX-I111 — build a candidate, validate ownership, then swap. A failed
//    candidate keeps the admitted program and its UBO/watch registration.
static gX_I1 gX_RendererGFX_Shader_Reload(gX_RendererGFX_Shader *shader) {
    gX_RendererGFX_Shader candidate = *shader;
    candidate.shader = (gX_Shader){0};
    candidate.uboStandard = 0;
    candidate.uboStandardIndex = -1;
    candidate.loaded = false;
    candidate.reload = false;
    candidate.reloadDeferred = false;
    candidate.samplerAuditedId = 0;
    candidate.samplerAuditPending = 0;
    gX_RendererGFX_Shader_LoadInternal(&candidate, 0);
    gX_I1 valid = candidate.shader.id > 0
        && candidate.shader.id != gX_RHI_Shader_GetDefault();
    if (valid && !gX_RendererGFX_Shader_InterfaceOk(shader, candidate.shader, 1))
        valid = 0;
    if (!valid) {
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "GFX_SHADER_INTERFACE: rejected %s — keeping id=%u",
            shader->fragPath, shader->shader.id);
        gX_RendererGFX_Shader_Unload(&candidate);
        return 0;
    }
    if (getenv("GX_T_GFX_SHADER_RELOAD_FAIL")) {
        gX_TraceLog_GFX(gX_LOG_WARNING,
            "GFX_SHADER_RELOAD: rejected %s — keeping id=%u",
            shader->fragPath, shader->shader.id);
        gX_RendererGFX_Shader_Unload(&candidate);
        return 0;
    }
    gX_U32 oldId = shader->shader.id;
    gX_RendererGFX_Shader_Unload(shader);
    *shader = candidate;
    shader->loaded = true;
    shader->reloadDeferred = false;
    gX_RendererGFX_Shader_Watch(shader);
    if (shader->shader.id != gX_RHI_Shader_GetDefault())
        gX_GL_RawRegister(shader->shader.id);
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "GFX_SHADER_RELOAD: swapped %s id=%u -> %u",
        shader->fragPath, oldId, shader->shader.id);
    return 1;
}

//unload

gX_I32 gX_RendererGFX_Shader_Unload(gX_RendererGFX_Shader *shader) {
    //opencode: unwatch before unload
    if (shader->shader.id > 0
        && shader->shader.id != gX_RHI_Shader_GetDefault()) {
        gX_GL_RawUnregister(shader->shader.id);
        gX_Shader_Compiler_Unwatch(shader->shader);
    }
    //opencode: delete UBO buffers
    if (shader->uboStandard > 0) {
        gX_RHI_Buffer_Delete(shader->uboStandard);
        shader->uboStandard = 0;
    }
    gX_Shader_Unload(shader->shader);
    shader->loaded = false;
    return 0;
}

//update

//ai: exposure-before-fog is valid only for a true flat background; procedural
//    and visible-image skies have direction-dependent radiance.
static gX_I1 Shader_FlatSkyActive(const gX_RendererGFX *gfx)
{
    gX_I1 procedural = gfx->state.ENABLE_PROCEDURAL_SKY
        && gfx->proceduralSky.shader.id > 0;
    gX_I1 image = gfx->sky.visibleImageSky
        && gfx->state.ENABLE_SKYBOX
        && gfx->sky.skybox.wrapper.loadingState.loaded
        && gfx->sky.skybox.wrapper.texture.id > 0
        && gfx->proceduralSky.shader.id > 0;
    return (procedural || image) ? 0 : 1;
}

#ifndef GX_LEAN_RELEASE
//ai: GX-I212 P1 — effective flat-sky state consumed by fog exposure and cubemap reuse.
gX_I1 gX_RendererGFX_Shader_FlatSkyActive(const gX_RendererGFX *gfx)
{
    return Shader_FlatSkyActive(gfx);
}

//ai: GX-I212 P2 — CPU light direction policy shared with gX_LightDirNormalize().
static gX_F32v3 gfx_light_dir_normalize(gX_F32v3 value)
{
    gX_F32 maxAbs = fmaxf(fmaxf(fabsf(value.x), fabsf(value.y)),
        fabsf(value.z));
    if (!(maxAbs > 0.0f) || !isfinite(maxAbs)) return (gX_F32v3){0.0f,0.0f,0.0f};
    gX_F32 nx = value.x / maxAbs;
    gX_F32 ny = value.y / maxAbs;
    gX_F32 nz = value.z / maxAbs;
    gX_F32 length = sqrtf(nx * nx + ny * ny + nz * nz);
    if (!(length > 0.0f) || !isfinite(length)) return (gX_F32v3){0.0f,0.0f,0.0f};
    return (gX_F32v3){nx / length, ny / length, nz / length};
}
#endif

//[ai: idea=GX-I366] one publication rule for uniform and SSBO shadow and cookie data.
typedef struct gfx_shadow_publish_slot
{
    gX_F32 farPlane;
    gX_F32 range;
    gX_I1 cookie;
    gX_Rectangle cookieRect;
} gfx_shadow_publish_slot;

static gX_I0 gfx_shadow_publish_eval(const gX_RendererGFX *gfx, gX_U32 slot,
    gX_U64 shadowFrame, gfx_shadow_publish_slot *out)
{
    if (!out) return;
    memset(out, 0, sizeof(*out));
    if (!gfx || !gfx->lights.data || !gfx->lights.meta) return;
    if (slot >= gfx->lights.amount || !gfx->lights.meta[slot].USED) return;
    const gX_RendererGFX_Light *light =
        &((const gX_RendererGFX_Light *)gfx->lights.data)[slot];
    if (gfx->state.ENABLE_COOKIES && gfx->common.cookieAtlasReady
        && gfx->common.cookieAtlasTex > 0 && light->cookieEnabled
        && slot < sizeof(gfx->common.cookieRects)
            / sizeof(gfx->common.cookieRects[0]))
    {
        out->cookie = 1;
        out->cookieRect = gfx->common.cookieRects[slot];
    }
    if (gfx->state.ENABLE_POINT_SHADOWS
        && gX_RendererGFX_PointShadow_SlotAdmit(slot)
        && slot < gfx->common.pointShadowMaxLights
        && gX_RendererGFX_Shadow_FrameCurrent(
            gfx->shadowState.pointFrame[slot], shadowFrame)
        && light->castShadows && light->shadowDepth.id > 0)
    {
        out->farPlane = light->shadowFar;
        out->range = light->shadowRange;
    }
}

//[ai: idea=GX-I366] publish cookie atlas state before the shadow trace and SSBO upload.
static gX_I0 gfx_upload_cookie_lights(gX_RendererGFX_Shader *shader,
    gX_RendererGFX *gfx, gX_U64 shadowFrame)
{
    if (!shader || !gfx) return;
    if (!gfx->state.ENABLE_COOKIES || shader->locations.lightsCookieAtlasLoc < 0)
    {
        if (shader->locations.lightsCookieEnabledLoc >= 0)
        {
            gX_I32 disabledCookieFlags[gX_GFX_MAX_LIGHTS] = {0};
            gX_RHI_Uniform_IntArray(shader->locations.lightsCookieEnabledLoc,
                gX_GFX_MAX_LIGHTS, disabledCookieFlags);
        }
        if (shader->locations.lightsCookieRectsLoc >= 0)
        {
            gX_F32 disabledCookieRects[gX_GFX_MAX_LIGHTS * 4] = {0};
            gX_RHI_UniformVec4(shader->locations.lightsCookieRectsLoc,
                gX_GFX_MAX_LIGHTS, disabledCookieRects);
        }
        return;
    }
    gX_I32 cookieEnabledFlags[gX_GFX_MAX_LIGHTS] = {0};
    gX_F32 cookieEnabledRects[gX_GFX_MAX_LIGHTS * 4] = {0};
    gX_U32 boundCookieUnit = gX_GFX_TEXUNIT_COOKIE;
    if (gfx->common.cookieAtlasDirty)
        gX_RendererGFX_CookieAtlas_Rebuild(gfx);
    gX_I1 cookiesReady = gfx->common.cookieAtlasReady
        && gfx->common.cookieAtlasTex > 0;
    for (gX_U32 ci = 0; ci < gfx->lights.amount
        && ci < gX_GFX_MAX_LIGHTS; ci++)
    {
        gfx_shadow_publish_slot publish;
        gfx_shadow_publish_eval(gfx, ci, shadowFrame, &publish);
        if (publish.cookie)
        {
            cookieEnabledFlags[ci] = 1;
            cookieEnabledRects[ci * 4 + 0] = publish.cookieRect.x;
            cookieEnabledRects[ci * 4 + 1] = publish.cookieRect.y;
            cookieEnabledRects[ci * 4 + 2] = publish.cookieRect.width;
            cookieEnabledRects[ci * 4 + 3] = publish.cookieRect.height;
        }
    }
    gX_U32 cookieBind = cookiesReady ? gfx->common.cookieAtlasTex
        : gfx->common.cookieFallback.id;
    gX_RHI_Tex_BindOnUnit(cookieBind, boundCookieUnit);
    gX_RHI_UniformInt(shader->locations.lightsCookieAtlasLoc,
        (gX_I32)boundCookieUnit);
    if (shader->locations.lightsCookieRectsLoc >= 0)
    {
        gX_RHI_UniformVec4(shader->locations.lightsCookieRectsLoc,
            gX_GFX_MAX_LIGHTS, cookieEnabledRects);
    }
    if (shader->locations.lightsCookieEnabledLoc >= 0)
    {
        gX_RHI_Uniform_IntArray(shader->locations.lightsCookieEnabledLoc,
            gX_GFX_MAX_LIGHTS, cookieEnabledFlags);
    }
}

#ifdef GX_COMPUTE
//ai: GX-I241 — a nonzero SSBO name is not storage; require the queried size.
static gX_I1 gfx_light_ssbo_storage_ok(gX_U32 id, gX_U32 capacity)
{
    if (!id || capacity == 0) return 0;
    while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}
    gX_U32 actual = rlGetShaderBufferSize(id);
    gX_I1 ok = actual >= capacity
        && gX_RHI_GetError() == gX_RHI_NO_ERROR;
    gX_RHI_Buffer_Bind(gX_RHI_SHADER_STORAGE_BUFFER, 0);
    return ok;
}

//[ai: idea=GX-I366] shared publication tuple and readback trace for SSBO lights.
static gX_I0 gfx_upload_compute_light_ssbo(gX_RendererGFX *gfx,
    gX_U64 shadowFrame, const gX_I8 *stage)
{
    if (!gfx || !gfx->clusters.lightSsbo) return;
#ifndef GX_LEAN_RELEASE
    {
        const ShaderEnv *env = Shader_Env();
        if (env->lightSsboFailSet
            && env->lightSsboFailFrame == maindata.frameCount)
            return;
    }
#endif
    gX_RendererGFX_ShadeLights *shadeLights = &gfx->shadeLights;
    //opencode: v0.5.0 — SSBO light data (GX_COMPUTE build). 7x vec4 per
    //   light, std430 (no padding): pos+type, dir+fov, color, atten+
    //   brightness, diff+spec. Heap order == uniform-array order, so the
    //   per-tile mask slot maps to the same light both paths. The SSBO
    //   7-vec4 record carries the far plane and cookie rect through slot 63;
    //   the non-SSBO uniform arrays remain fixed at 32 entries.
    //opencode: NOTE — heap-indexed SSBO writes (not dense-packed): the
    //   per-tile cluster mask addresses lights by HEAP slot, and
    //   farPlanes/layers/cookies are heap-ordered, so a dense pack
    //   misaligns every light after the first heap hole (editor/GLB
    //   removal, RemoveAll + re-add) — the same hole bug fixed above
    //   for the uniform path. Holes stay zero-filled (type 0 inert).
    gX_F32 lightData[gX_GFX_MAX_LIGHTS_SSBO * 28] = {0};
    gX_U32 ssboCount = shadeLights->span;
    if (ssboCount > gX_GFX_MAX_LIGHTS_SSBO)
        ssboCount = gX_GFX_MAX_LIGHTS_SSBO;
    for (gX_U32 slot = 0; slot < ssboCount; slot++) {
        if (!shadeLights->used[slot]) continue;
        gX_RendererGFX_ShadeLight *light = &shadeLights->lights[slot];
        gX_F32 *d = &lightData[slot * 28];
        d[0] = light->pos.x;  d[1] = light->pos.y;  d[2] = light->pos.z;
        d[3] = (gX_F32)light->type;
        d[4] = light->dir.x;  d[5] = light->dir.y;  d[6] = light->dir.z;
        d[7] = light->fov;
        d[8]  = (gX_F32)light->color.r / 255.0f;
        d[9]  = (gX_F32)light->color.g / 255.0f;
        d[10] = (gX_F32)light->color.b / 255.0f;
        d[11] = (gX_F32)light->color.a / 255.0f;
        d[12] = light->attenConst;  d[13] = light->attenLinear;
        d[14] = light->attenQuad;   d[15] = light->brightness;
        d[16] = light->diffuseFactor; d[17] = light->specularFactor;
        gfx_shadow_publish_slot publish;
        gfx_shadow_publish_eval(gfx, slot, shadowFrame, &publish);
        d[18] = (gX_F32)((light->sun ? 1 : 0) + (light->castShadows ? 2 : 0) +
            (publish.cookie ? 4 : 0));
        d[19] = publish.range;
        d[20] = publish.farPlane;
        d[21] = 0.0f; d[22] = 0.0f; d[23] = 0.0f;
        if (publish.cookie)
        {
            d[24] = publish.cookieRect.x; d[25] = publish.cookieRect.y;
            d[26] = publish.cookieRect.width; d[27] = publish.cookieRect.height;
        }
    }
    rlUpdateShaderBuffer(gfx->clusters.lightSsbo, lightData,
        ssboCount * 28 * 4, 0);
#ifndef GX_LEAN_RELEASE
    if (Shader_Env()->shadowUniformTrace && ssboCount > 0)
    {
        gX_F32 readback[28] = {0};
        rlReadShaderBuffer(gfx->clusters.lightSsbo, readback,
            28 * 4, 0);
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SHADOW_SSBO: frame=%llu stage=%s flags=%.9g range=%.3f "
            "far=%.3f rect=%.4f,%.4f,%.4f,%.4f",
            (unsigned long long)shadowFrame,
            stage ? stage : (const gX_I8 *)"?",
            (gX_F64)readback[18], (gX_F64)readback[19],
            (gX_F64)readback[20], (gX_F64)readback[24],
            (gX_F64)readback[25], (gX_F64)readback[26],
            (gX_F64)readback[27]);
    }
#endif
    rlBindShaderBuffer(gfx->clusters.lightSsbo, 0);
}
#endif

//ai: GX-I215 — publish every world-shadow uniform from current producer
//    stamps. Called after shadow production so reflection/cubemap captures
//    see the same admitted sun/CSM/point-shadow state as the main opaque pass.
//[ai: idea=GX-I366] publish uniform range/far/cookie from the shared slot rule.
//[ai: idea=GX-I366] partial-prefix split clamp, VP zero-fill and upload trace.
static gX_I0 gfx_upload_world_shadows(gX_RendererGFX_Shader *shader,
    gX_RendererGFX *gfx, const gX_I8 *stage)
{
    if (!shader || !gfx || shader->shader.id == 0) return;
    const gX_U64 shadowFrame = maindata.frameCount;
    const gX_I1 sunShadowCurrent = gX_RendererGFX_Shadow_FrameCurrent(
        gfx->shadowState.sunFrame, shadowFrame);
    const gX_I32 sunShadowCascades = sunShadowCurrent
        ? gfx->shadowState.sunCascades : 0;
    const gX_I32 sunShadowRequested = sunShadowCurrent
        ? gfx->shadowState.sunRequested : 0;
    const gX_F32 sunShadowValidFar = gfx_csm_valid_far(
        sunShadowCascades, sunShadowRequested, gfx->csm.splits);
    gX_RendererGFX_ShaderLocs *l = &shader->locations;

    gX_RHI_Shader_Use(shader->shader.id);
    //opencode: Step-3-bis — never bind an array through the 2D-forcing
    //   raylib path: during the CSM cascade loop sun.camera.map is aliased
    //   to the array wrapper (draw.c), so depth.id is the 2D-array texture
    //   and this bind raised GL_INVALID_OPERATION "target mismatch" once
    //   per frame on every driver (the array is sampled via
    //   csmShadowMapArray; the 2D shadowMap sampler keeps its cascade-0
    //   binding, which depth draws never sample anyway).
    if (gfx->sun.camera.map && gfx->sun.camera.map->depth.id > 0
        && gX_RHI_Tex_GetTarget(gfx->sun.camera.map->depth.id)
            != gX_RHI_TEXTURE_2D_ARRAY) {
        gX_Shader_SetValue_TextureSlot(shader->shader, l->shadowMapLoc,
            gfx->sun.camera.map->depth, gX_GFX_TEXUNIT_SHADOW);
    }
    //opencode: CSM — single sampler2DArray at dedicated unit. Bound via the
    //   target-aware RHI path; the unit upload is unconditional so the
    //   sampler is valid before deferred CSM init (arrayTexId==0).
    if (l->csmShadowMapArrayLoc >= 0) {
        if (gfx->csm.arrayTexId > 0) {
            gX_RHI_Tex_BindOnUnit(gfx->csm.arrayTexId,
                gX_GFX_TEXUNIT_CSM_ARRAY);
        }
        gX_RHI_Shader_Use(shader->shader.id);
        gX_RHI_UniformInt(l->csmShadowMapArrayLoc, gX_GFX_TEXUNIT_CSM_ARRAY);
    }
    if (l->csmVPLoc >= 0)
    {
        gX_Matrix zero = {0};
        for (gX_I32 ci = 0; ci < 4; ci++)
        {
            gX_Matrix vp = ci < sunShadowCascades
                ? gfx->shadowState.sunVP[ci] : zero;
            gX_Shader_SetValue_Matrix(shader->shader, l->csmVPLoc + ci, vp);
        }
    }
    if (l->csmSplitsLoc >= 0) {
        gX_F32 splitData[3] = {0.0f, 0.0f, 0.0f};
        gfx_csm_upload_splits(sunShadowCascades, sunShadowRequested,
            gfx->csm.splits, splitData);
        gX_F32v3 splits = {splitData[0], splitData[1], splitData[2]};
        gX_Shader_SetValue_V3(shader->shader, l->csmSplitsLoc, splits);
    }
    if (l->csmValidFarLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, l->csmValidFarLoc,
            sunShadowValidFar);
    if (l->csmBlendScaleLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, l->csmBlendScaleLoc,
            gfx->csm.blendScale);
    gX_Shader_SetValue_Int(shader->shader, l->cascadeCountLoc,
        sunShadowCascades);
    //opencode: matLightSpace drives fs_in.lightspaceFragPosition, which the
    //   shader uses for cascade 0 (shadowMap). In CSM mode that must be
    //   cascade 0's VP, not the full-scene VP.
    if (l->lightSpaceLoc >= 0)
        gX_Shader_SetValue_Matrix(shader->shader, l->lightSpaceLoc,
            sunShadowCurrent ? gfx->shadowState.sunVP[0]
                             : gfx->sun.camera.viewProjection);
    gX_Shader_SetValue_Int(shader->shader, l->enableShadowsLoc,
        (gfx->state.ENABLE_SHADOWS && sunShadowCurrent) ? 1 : 0);
    if (l->shadowBiasMaxLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, l->shadowBiasMaxLoc,
            gfx->state.shadowBiasMax);
    if (l->shadowBiasMinLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, l->shadowBiasMinLoc,
            gfx->state.shadowBiasMin);
    if (l->shadowDiffuseBiasLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, l->shadowDiffuseBiasLoc,
            gfx->state.shadowDiffuseBias);
    if (l->shadowSpecularBiasLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, l->shadowSpecularBiasLoc,
            gfx->state.shadowSpecularBias);
    if (l->pbrShadowAmbientLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, l->pbrShadowAmbientLoc,
            gfx->state.pbrShadowAmbient);
    if (l->pointShadowBiasLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, l->pointShadowBiasLoc,
            gfx->state.pointShadowBias);
    if (l->pointShadowExtraLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, l->pointShadowExtraLoc,
            gfx->state.pointShadowExtra);
    if (l->pointShadowMinBiasLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, l->pointShadowMinBiasLoc,
            gfx->state.pointShadowMinBias);

    {
        gX_RendererGFX_Light *lightPtrs = gfx->lights.data;
        if (l->pointShadowMapsLoc >= 0) {
            gX_U32 arrayId = gfx->common.pointShadowArray;
            if (arrayId == 0) {
                //opencode: Phase 1b — lazy point-shadow storage: the full
                //   array is created only for a real admitted shadow-casting
                //   point light (same predicate as Light_Update); otherwise a
                //   tiny placeholder keeps the sampler valid.
                gX_I1 needArray = 0;
                GX_HEAP_FOREACH(gfx->lights, gX_RendererGFX_Light, pl) {
                    //opencode: no break — GX_HEAP_FOREACH break only skips
                    //   to the next entry; the flag guards instead.
                    if (!needArray && gfx->state.ENABLE_POINT_SHADOWS
                        && pl->castShadows && !pl->sun) {
                        gX_U32 slot = (gX_U32)(pl - lightPtrs);
                        if (gX_RendererGFX_PointShadow_SlotAdmit(slot)
                            && slot < gfx->common.pointShadowMaxLights)
                            needArray = 1;
                    }
                }
                if (needArray) gX_RendererGFX_PointShadow_InitArray(gfx);
                else gX_RendererGFX_PointShadow_InitPlaceholder(gfx);
                arrayId = gfx->common.pointShadowArray;
            }
            //opencode: target-aware RHI bind for the 2D array.
            gX_U32 pointShadowUnit = gfx_shader_tex_unit(
                gX_GFX_TEXUNIT_POINT_SHADOW);
            if (arrayId > 0) {
                gX_RHI_Tex_BindOnUnit(arrayId, pointShadowUnit);
                gX_RHI_Shader_Use(shader->shader.id);
                gX_RHI_UniformInt(l->pointShadowMapsLoc, pointShadowUnit);
            }
        }
        for (gX_U32 li = 0; li < gX_GFX_MAX_LIGHTS; li++) {
            gfx_shadow_publish_slot publish;
            gfx_shadow_publish_eval(gfx, li, shadowFrame, &publish);
            if (l->pointShadowFarPlanesLoc >= 0) {
                gX_Shader_SetValue_Float(shader->shader,
                    l->pointShadowFarPlanesLoc + (gX_I32)li, publish.farPlane);
            }
            if (l->pointShadowRangesLoc >= 0) {
                gX_Shader_SetValue_Float(shader->shader,
                    l->pointShadowRangesLoc + (gX_I32)li, publish.range);
            }
        }
    }

#ifndef GX_LEAN_RELEASE
    if (Shader_Env()->shadowUniformTrace
        && shader->shader.id == gfx->shader.shader.id) {
        gX_I32 enableRead = -1;
        gX_I32 cascadesRead = -1;
        gX_F32 nearRead = 0.0f;
        gX_F32 farRead = 0.0f;
        gX_F32 splitsRead[3] = {0.0f, 0.0f, 0.0f};
        gX_F32 validFarRead = -1.0f;
        gX_F32 far0Read = 0.0f;
        gX_F32 range0Read = 0.0f;
        gX_I32 cookie0Read = 0;
        gX_F32 cookieRect0Read[4] = {0};
        gX_F32 vp0Read[16] = {0};
        gX_F32 vp1Read[16] = {0};
        gX_F32 vp2Read[16] = {0};
        gX_F32 vp3Read[16] = {0};
        if (l->enableShadowsLoc >= 0)
            gX_RHI_GetUniformiv(shader->shader.id, l->enableShadowsLoc, 1,
                &enableRead);
        if (l->cascadeCountLoc >= 0)
            gX_RHI_GetUniformiv(shader->shader.id, l->cascadeCountLoc, 1,
                &cascadesRead);
        if (l->nearPlaneLoc >= 0)
            gX_RHI_GetUniformfv(shader->shader.id, l->nearPlaneLoc, 1,
                &nearRead);
        if (l->farPlaneLoc >= 0)
            gX_RHI_GetUniformfv(shader->shader.id, l->farPlaneLoc, 1,
                &farRead);
        if (l->csmSplitsLoc >= 0)
            gX_RHI_GetUniformfv(shader->shader.id, l->csmSplitsLoc, 3,
                splitsRead);
        if (l->csmValidFarLoc >= 0)
            gX_RHI_GetUniformfv(shader->shader.id, l->csmValidFarLoc, 1,
                &validFarRead);
        if (l->pointShadowFarPlanesLoc >= 0)
            gX_RHI_GetUniformfv(shader->shader.id, l->pointShadowFarPlanesLoc,
                1, &far0Read);
        if (l->pointShadowRangesLoc >= 0)
            gX_RHI_GetUniformfv(shader->shader.id, l->pointShadowRangesLoc,
                1, &range0Read);
        if (l->lightsCookieEnabledLoc >= 0)
            gX_RHI_GetUniformiv(shader->shader.id, l->lightsCookieEnabledLoc,
                1, &cookie0Read);
        if (l->lightsCookieRectsLoc >= 0)
            gX_RHI_GetUniformfv(shader->shader.id, l->lightsCookieRectsLoc,
                4, cookieRect0Read);
        if (l->csmVPLoc >= 0) {
            gX_RHI_GetUniformfv(shader->shader.id, l->csmVPLoc, 16, vp0Read);
            gX_RHI_GetUniformfv(shader->shader.id, l->csmVPLoc + 1, 16,
                vp1Read);
            gX_RHI_GetUniformfv(shader->shader.id, l->csmVPLoc + 2, 16,
                vp2Read);
            gX_RHI_GetUniformfv(shader->shader.id, l->csmVPLoc + 3, 16,
                vp3Read);
        }
        gX_U32 pointCurrent = 0;
        for (gX_U32 pi = 0; pi < gX_GFX_MAX_LIGHTS; pi++)
            if (gX_RendererGFX_Shadow_FrameCurrent(
                    gfx->shadowState.pointFrame[pi], shadowFrame))
                pointCurrent++;
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "SHADOW_UNIFORMS: frame=%llu stage=%s program=%u stamps_sun=%d "
            "stamps_cascades=%d stamps_point=%u enable=%d cascades=%d "
            "near=%.3f far=%.3f split0=%.3f split1=%.3f split2=%.3f "
            "pointFar0=%.3f pointRange0=%.3f cookie0=%d "
            "cookieRect0=%.4f,%.4f,%.4f,%.4f vp0m0=%.5f vp1m0=%.5f",
            (unsigned long long)shadowFrame, stage ? stage : (const gX_I8 *)"?",
            shader->shader.id, sunShadowCurrent ? 1 : 0, sunShadowCascades,
            pointCurrent, enableRead, cascadesRead, nearRead, farRead,
            splitsRead[0], splitsRead[1], splitsRead[2], far0Read, range0Read,
            cookie0Read, (gX_F64)cookieRect0Read[0],
            (gX_F64)cookieRect0Read[1], (gX_F64)cookieRect0Read[2],
            (gX_F64)cookieRect0Read[3], vp0Read[0], vp1Read[0]);
        gX_U32 vpHash[4] = {0};
        const gX_F32 *vpRows[4] = {vp0Read, vp1Read, vp2Read, vp3Read};
        for (gX_I32 vi = 0; vi < 4; vi++)
        {
            gX_U32 hash = 2166136261u;
            for (gX_I32 ei = 0; ei < 16; ei++)
            {
                gX_U32 bits = 0;
                memcpy(&bits, &vpRows[vi][ei], sizeof(bits));
                hash ^= bits;
                hash *= 16777619u;
            }
            vpHash[vi] = hash;
        }
        gX_TraceLog_GFX(gX_LOG_NOTICE,
            "CSM_UPLOAD: frame=%llu stage=%s requested=%d admitted=%d "
            "partial=%d valid_far=%.6g split0=%.6f split1=%.6f "
            "split2=%.6f vp0m0=%.6f vp0h=%08x vp1m0=%.6f vp1h=%08x "
            "vp2m0=%.6f vp2h=%08x vp3m0=%.6f vp3h=%08x",
            (unsigned long long)shadowFrame,
            stage ? stage : (const gX_I8 *)"?",
            sunShadowRequested, sunShadowCascades,
            sunShadowRequested > sunShadowCascades ? 1 : 0,
            (gX_F64)validFarRead,
            (gX_F64)splitsRead[0], (gX_F64)splitsRead[1],
            (gX_F64)splitsRead[2], (gX_F64)vp0Read[0], vpHash[0],
            (gX_F64)vp1Read[0], vpHash[1], (gX_F64)vp2Read[0], vpHash[2],
            (gX_F64)vp3Read[0], vpHash[3]);
    }
#endif
#ifdef GX_COMPUTE
    if (stage && strcmp((const char *)stage, "setvalues") != 0
        && shader->shader.id == gfx->shader.shader.id
        && l->lightsAmountLoc >= 0)
        gfx_upload_compute_light_ssbo(gfx, shadowFrame, stage);
#endif
}

gX_I0 gX_RendererGFX_Shader_UploadWorldShadows(
    gX_RendererGFX_Shader *shader, gX_RendererGFX *gfx)
{
    gfx_upload_world_shadows(shader, gfx, (const gX_I8 *)"post-shadow");
}

static gX_I0 gX_RendererGFX_Shader_SetValues(gX_RendererGFX_Shader *shader, gX_RendererGFX *gfx) {

    //ai: L05 — forward shadow sampling is admitted only from this frame's
    //    producer stamps, never from requested or allocated shadow state.
    const gX_U64 shadowFrame = maindata.frameCount;

    //opencode: UBO upload was abandoned — the shader uses individual uniforms instead
    //   (preprocessor injects STANDARD_UNIFORM_TEXT, not a std140 UBO block).
    //   The uboStandard stays 0 because glGetUniformBlockIndex returns INVALID_INDEX.
    //   The individual uniforms are uploaded below via gX_Shader_SetValue_*.

    //opencode: activate shader program first so all uniforms target the correct
    //   program — was setting matLightSpace etc on the wrong program (main shader
    //   instead of depth). Explicitly binding here also covers the case where the
    //   shadow map is unloaded (shadow bind below is skipped) — otherwise the raw
    //   RHI uniform calls in the lights block target the previously-active effect
    //   program and spam "uniform not found" per frame.
    gX_RHI_Shader_Use(shader->shader.id);
    if (shader->locations.lightsAmountLoc >= 0)
        gfx_upload_cookie_lights(shader, gfx, shadowFrame);
    gfx_upload_world_shadows(shader, gfx, (const gX_I8 *)"setvalues");

    //opencode: cubeMap — sky environment cubemap for legacy env/reflection
    //   sampling in standard.frag. Was never bound: the sampler uniform stayed
    //   at default unit 0 (2D albedo map), making the cube sampler incomplete →
    //   GL_INVALID_OPERATION "program texture usage" on every model draw
    //   (surfaced by the GLFW 4.3 debug callback). Falls back to the dummy
    //   white cubemap until the skybox is loaded.
    if (shader->locations.cubeMapLoc >= 0) {
        gX_Texture envCube = gfx->sky.skybox.wrapper.texture;
        if (envCube.id == 0) envCube = gfx->ibl.dummyCubemap;
        if (envCube.id > 0) {
            gX_Shader_SetValue_CubemapSlot(shader->shader, shader->locations.cubeMapLoc, envCube, gX_GFX_TEXUNIT_SKYBOX);
            //opencode: inactive probe-B sampler shares the valid cubemap
            //   binding instead of defaulting to material unit 0 (2D albedo).
            if (shader->locations.cubeMapBLoc >= 0)
                gX_Shader_SetValue_CubemapSlot(shader->shader, shader->locations.cubeMapBLoc, envCube, gX_GFX_TEXUNIT_SKYBOX);
        }
    }
    
    //opencode: cascade selection linearizes MAIN-view depth, so these must
    //   be the main camera planes (0.1/1000) — the old sun-camera values
    //   (0.1/sceneSize*4) mis-scaled every view distance (D=60 read as 36),
    //   sliding fragments into nearer cascades than they belong to.
    gX_Shader_SetValue_Float(shader->shader,shader->locations.nearPlaneLoc, camera.frustum.near);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.farPlaneLoc, camera.frustum.far);
    
    //opencode: IBL — bind irradiance + prefilter cubemaps + BRDF LUT
    //   Units 25-27 chosen to avoid raylib's material map range (0-11) and detail map (24).
    if (gfx->ibl.ready) {
        if (shader->locations.irradianceMapLoc >= 0 && gfx->ibl.irradianceMap.id > 0)
            gX_Shader_SetValue_CubemapSlot(shader->shader, shader->locations.irradianceMapLoc, gfx->ibl.irradianceMap, gX_GFX_TEXUNIT_IBL_IRRADIANCE);
        if (shader->locations.prefilterMapLoc >= 0 && gfx->ibl.prefilterMap.id > 0)
            gX_Shader_SetValue_CubemapSlot(shader->shader, shader->locations.prefilterMapLoc, gfx->ibl.prefilterMap, gX_GFX_TEXUNIT_IBL_PREFILTER);
        if (shader->locations.brdfLutLoc >= 0 && gfx->ibl.brdfLut.id > 0)
            gX_Shader_SetValue_TextureSlot(shader->shader, shader->locations.brdfLutLoc, gfx->ibl.brdfLut, gX_GFX_TEXUNIT_IBL_BRDF);
        //opencode: v0.3.8 - fog delta LUT for the IBL reflection (mirror-
        //  horizon seam); gate on fog so an unrendered LUT adds nothing
    } else {
        //opencode: fallback — dynamic cubemap for both irradiance and
        //   prefilter, but ONLY if this frame rendered it (audit: sticky
        //   cubeReady sampled stale faces — celestial features vanished).
        //   Last resort stays the dummy white cubemap (anti-NaN).
        gX_I1 dynFresh = (gfx->reflection.dynamicCubemap.id > 0 && gfx->reflection.cubeUpdatedThisFrame);
        if (dynFresh) {
            if (shader->locations.irradianceMapLoc >= 0)
                gX_Shader_SetValue_CubemapSlot(shader->shader, shader->locations.irradianceMapLoc, gfx->reflection.dynamicCubemap, gX_GFX_TEXUNIT_IBL_IRRADIANCE);
            if (shader->locations.prefilterMapLoc >= 0)
                gX_Shader_SetValue_CubemapSlot(shader->shader, shader->locations.prefilterMapLoc, gfx->reflection.dynamicCubemap, gX_GFX_TEXUNIT_IBL_PREFILTER);
        }
        //opencode: last resort — dummy white cubemap prevents NaN on NVIDIA
        //   when QUALITY >= 1 enables the IBL shader path. Without a bound
        //   cubemap, unbound sampler reads on NVIDIA return NaN which
        //   propagates through PBR math to produce garbage output.
        //   (audit: was bound unconditionally AFTER the dynamic map,
        //   overwriting it — now true last resort only.)
        if (!dynFresh && gfx->ibl.dummyCubemap.id > 0) {
            if (shader->locations.irradianceMapLoc >= 0)
                gX_Shader_SetValue_CubemapSlot(shader->shader, shader->locations.irradianceMapLoc, gfx->ibl.dummyCubemap, gX_GFX_TEXUNIT_IBL_IRRADIANCE);
            if (shader->locations.prefilterMapLoc >= 0)
                gX_Shader_SetValue_CubemapSlot(shader->shader, shader->locations.prefilterMapLoc, gfx->ibl.dummyCubemap, gX_GFX_TEXUNIT_IBL_PREFILTER);
        }
    }
    //opencode: v0.3.8 - fog delta LUT for the IBL/cubemap reflection
    //   (mirror-horizon seam). Works for both ibl.ready and the fallback:
    //   either way the reflection samples an UNFOGGED environment.
    if (shader->locations.fogLutMapLoc >= 0 && gfx->ssr.fogLut.wrapper.loadingState.loaded
        && gX_RendererGFX_Feature_VolumeFogEnabled(gfx)
        && gX_RendererGFX_FogVolume_LutFresh(gfx)) {
        gX_Shader_SetValue_TextureSlot(shader->shader, shader->locations.fogLutMapLoc,
            gfx->ssr.fogLut.wrapper.rt.texture, gX_GFX_TEXUNIT_FOG_LUT);
        if (shader->locations.hasFogLutLoc >= 0)
            gX_RHI_UniformInt(shader->locations.hasFogLutLoc, 1);
    } else if (shader->locations.hasFogLutLoc >= 0) {
        gX_RHI_UniformInt(shader->locations.hasFogLutLoc, 0);
    }

    //opencode: sun.dir is direction light TRAVELS; shader expects direction TO light
    {
        static gX_I1 loggedLightPos = false;
        if (!loggedLightPos) {
            loggedLightPos = true;
            gX_TraceLog_GFX(gX_LOG_DEBUG, "LIGHTING DIAG: lightPosLoc=%d viewPosLoc=%d ambientColorLoc=%d ambientFactorLoc=%d sunColorLoc=%d sunBrightnessLoc=%d matViewLoc=%d matProjLoc=%d matModelLoc=%d",
                shader->locations.lightPosLoc, shader->locations.viewPosLoc,
                shader->locations.ambientColorLoc, shader->locations.ambientFactorLoc,
                shader->locations.sunColorLoc, shader->locations.sunBrightnessLoc,
                shader->locations.matViewLoc, shader->locations.matProjectionLoc,
                shader->locations.matModelLoc);
        }
    }
    //opencode: lightPosition = direction FROM surface TO light (= -sun.dir)
    gX_F32v3 lightDir = gX_F32v3_Scale(gfx->sun.dir, -1.0f);
    gX_Shader_SetValue_V3(shader->shader,shader->locations.lightPosLoc, lightDir);
    gX_Shader_SetValue_V3(shader->shader,shader->locations.viewPosLoc,  camera.render3D.position);
    
    gX_F32v2 res = (gX_F32v2){maindata.renderWidth,maindata.renderHeight};
    gX_Shader_SetValue_V2(shader->shader,shader->locations.resolutionLoc, res);
    gX_Shader_SetValue_V3(shader->shader,shader->locations.cameraPositionLoc,   camera.render3D.position);
    gX_Shader_SetValue_V3(shader->shader,shader->locations.cameraTargetLoc,     camera.render3D.target);
    gX_Shader_SetValue_V3(shader->shader,shader->locations.cameraUpLoc,         camera.render3D.up);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.cameraFovLoc,     camera.render3D.fovy);
    //opencode: global time — drives the wave displacement (waveAmplitude > 0)
    if (shader->locations.gxTimeLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, shader->locations.gxTimeLoc, (gX_F32)gX_FrameTime_Get());
    //opencode: upload view/projection matrices (raylib doesn't update these for custom shaders)
    {
        gX_Matrix viewMat = camera.renderView;
        gX_F32 aspect = (gX_F32)maindata.renderWidth / (gX_F32)maindata.renderHeight;
        gX_Matrix projMat = gX_Matrix_Perspective(camera.render3D.fovy * gX_DEG2RAD, aspect,
            camera.frustum.near, camera.frustum.far);
        gX_Shader_SetValue_Matrix(shader->shader, shader->locations.matViewLoc, viewMat);
        gX_Shader_SetValue_Matrix(shader->shader, shader->locations.matProjectionLoc, projMat);
    }
    //opencode: TAA jitter (upload even when disabled — defaults to 0,0 in shader)
    gX_Shader_SetValue_V2(shader->shader, shader->locations.taaJitterLoc, gfx->taa.jitter);
    
    //flags
    gX_Shader_SetValue_Int(shader->shader,shader->locations.enableLightingAmbientLoc, gfx->state.ENABLE_LIGHTING_AMBIENT);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.enableLightingDiffuseLoc, gfx->state.ENABLE_LIGHTING_DIFFUSE);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.enableLightingSpecularLoc, gfx->state.ENABLE_LIGHTING_SPECULAR);
    
    gX_Shader_SetValue_Int(shader->shader,shader->locations.enableMapAlbedoLoc, gfx->state.ENABLE_MAP_ALBEDO);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.enableMapMetalnessLoc, gfx->state.ENABLE_MAP_METALNESS);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.enableMapNormalLoc, gfx->state.ENABLE_MAP_NORMAL);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.enableMapParallaxLoc, gfx->state.ENABLE_MAP_PARALLAX);
    
    gX_Shader_SetValue_Int(shader->shader,shader->locations.enableGouraudLoc, gfx->state.ENABLE_GOURAUD);
    //ai: Flat is a normal mode, not a lighting model — keep the Phong term
    //    active so Flat does not silently collapse into Unlit.
    gX_Shader_SetValue_Int(shader->shader,shader->locations.enablePhongLoc,
        gfx->state.ENABLE_PHONG
            || (gfx->state.ENABLE_FLAT && !gfx->state.ENABLE_GOURAUD));
    //ai: GX-I126 — non-model draws keep the legacy scene resolver; model draws
    //    override this one uniform with their authored/effective model.
    if (shader->locations.lightingModelLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.lightingModelLoc,
            gX_RendererGFX_LightingModel_SceneModel(&gfx->state));
    if (shader->locations.enableFlatLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,shader->locations.enableFlatLoc, gfx->state.ENABLE_FLAT);

    gX_Shader_SetValue_Int(shader->shader,shader->locations.enableFogLoc,
        gX_RendererGFX_Feature_FogEnabled(gfx));
    gX_Shader_SetValue_Int(shader->shader,shader->locations.enableReflectionsLoc,   gfx->state.ENABLE_REFLECTIONS);
    if (shader->locations.reflectionSourceLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.reflectionSourceLoc, 0);
    if (shader->locations.reflectionDebugLoc >= 0) {
        gX_I1 debugOn = Shader_Env()->reflectionDebug;
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.reflectionDebugLoc, (gX_I32)debugOn);
    }
    if (shader->locations.reflectionF0Loc >= 0) {
        gX_I1 f0On = Shader_Env()->reflectionF0;
        gX_Shader_SetValue_Int(shader->shader,
            shader->locations.reflectionF0Loc, (gX_I32)f0On);
    }
    //opencode: SSAO gate — when ENABLE_SSAO is on and the ssaoBlurMap is loaded,
    //   multiply phong_ambient() by the SSAO factor (single texture sample).
    if (shader->locations.enableSSAOLoc >= 0)
        gX_Shader_SetValue_Int(shader->shader, shader->locations.enableSSAOLoc,
            gfx->state.ENABLE_SSAO && gfx->ssao.blurMap.wrapper.loadingState.loaded ? 1 : 0);
    //ai: specular occlusion strength — 0 keeps the historical full-AO IBL,
    //    1 uses the view/roughness-aware term. Opt-in via GX_T_SPECOCCL until
    //    the console resize parity/visual gates admit a default-on change.
    if (shader->locations.specularOcclusionLoc >= 0) {
        static gX_I1 resolved = 0;
        static gX_F32 strength = 0.0f;
        if (!resolved) {
            resolved = 1;
            const gX_I8 *hook = getenv("GX_T_SPECOCCL_FORWARD");
            if (!hook || !hook[0]) hook = getenv("GX_T_SPECOCCL");
            if (hook && hook[0]) strength = (gX_F32)atof((const char *)hook);
            if (strength < 0.0f) strength = 0.0f;
            if (strength > 1.0f) strength = 1.0f;
            if (hook && hook[0])
                gX_TraceLog(gX_LOG_NOTICE,
                    "SPECOCCL strength=%.2f loc=%d", strength,
                    shader->locations.specularOcclusionLoc);
        }
        gX_Shader_SetValue_Float(shader->shader,
            shader->locations.specularOcclusionLoc, strength);
    }
    //ai: audit-only forced AO for the specular-occlusion fixture. Default -1
    //    keeps the real GTAO sample; a 0..1 value isolates the formula.
    if (shader->locations.specularOcclusionForceAOLoc >= 0) {
        static gX_I1 forceResolved = 0;
        static gX_F32 forceAO = -1.0f;
        if (!forceResolved) {
            forceResolved = 1;
            const gX_I8 *hook = getenv("GX_T_SPECOCCL_FORCE_AO");
            if (hook && hook[0]) forceAO = (gX_F32)atof((const char *)hook);
            if (forceAO < 0.0f) forceAO = -1.0f;
            if (forceAO > 1.0f) forceAO = 1.0f;
            if (hook && hook[0])
                gX_TraceLog(gX_LOG_NOTICE,
                    "SPECOCCL forceAO=%.2f loc=%d", forceAO,
                    shader->locations.specularOcclusionForceAOLoc);
        }
        gX_Shader_SetValue_Float(shader->shader,
            shader->locations.specularOcclusionForceAOLoc, forceAO);
    }
    //opencode: bind the temporally accumulated GTAO when available
    //   (converged oracle rotation); otherwise the spatial blur map.
    //   Raylib's SetShaderValueTextureSlot only supports units 0-11
    //   (rlSetTexture), so the unit-12 bind silently failed and the sampler
    //   read texture 0 (white) → SSAO was a no-op. Raw GL bind + sampler
    //   set instead.
    if (gfx->ssao.blurMap.wrapper.loadingState.loaded && shader->locations.ssaoMapLoc >= 0) {
        //ai: G05 — the cached alias is valid only while it names the current
        //    blur or accumulation target; a reloaded/stale handle falls back.
        gX_Texture blurTex = gfx->ssao.blurMap.wrapper.rt.texture;
        gX_Texture aoTex = gfx->ssao.gtaoFinalTex;
        gX_I1 aoValid = aoTex.id != 0
            && gfx->ssao.gtaoFinalEpoch == gX_RendererGFX_RT_DietEpoch()
            && (aoTex.id == blurTex.id
                || aoTex.id == gfx->ssao.gtaoAccumA.wrapper.rt.texture.id
                || aoTex.id == gfx->ssao.gtaoAccumB.wrapper.rt.texture.id);
        if (!aoValid) aoTex = blurTex;
        gX_RHI_Tex_BindOnUnit(aoTex.id, gX_GFX_TEXUNIT_SSAO);
        gX_RHI_UniformInt(shader->locations.ssaoMapLoc, gX_GFX_TEXUNIT_SSAO);
        if (Shader_Env()->ssaoBindTrace)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "SSAO_BIND frame=%llu tex=%u source=%s final=%u blur=%u "
                "accumA=%u accumB=%u",
                (unsigned long long)maindata.frameCount, aoTex.id,
                aoTex.id == blurTex.id ? "blur" : "gtao",
                gfx->ssao.gtaoFinalTex.id, blurTex.id,
                gfx->ssao.gtaoAccumA.wrapper.rt.texture.id,
                gfx->ssao.gtaoAccumB.wrapper.rt.texture.id);
    }
    //opencode: contact shadows (spike 2) - separate APPLY hook so gen and
    //   use A/B independently (GX_T_CONTACT runs the march; APPLY consumes
    //   it in the PBR sun term). Default off = bit-identical forward.
    {
        gX_I1 applyOn = (Shader_Env()->contactApply
            && gX_RendererGFX_Contact_Current(gfx)) ? 1 : 0;
        if (shader->locations.enableContactLoc >= 0)
            gX_Shader_SetValue_Int(shader->shader, shader->locations.enableContactLoc, applyOn);
        if (applyOn && shader->locations.contactMapLoc >= 0) {
            gX_RHI_Tex_BindOnUnit(gfx->contact.map.wrapper.rt.texture.id, gX_GFX_TEXUNIT_CONTACT);
            gX_RHI_UniformInt(shader->locations.contactMapLoc, gX_GFX_TEXUNIT_CONTACT);
        }
        if (shader->shader.id == gfx->shader.shader.id)
            gX_RendererGFX_Contact_Trace(gfx, applyOn);
    }

    //opencode: configurable shader tuning constant uploads
    {
        gX_RendererGFX_ShaderLocs *l = &shader->locations;
        if (l->parallaxMinLayersLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader, l->parallaxMinLayersLoc, gfx->state.parallaxMinLayers);
        if (l->parallaxMaxLayersLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader, l->parallaxMaxLayersLoc, gfx->state.parallaxMaxLayers);
        if (l->parallaxOffsetLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader, l->parallaxOffsetLoc, gfx->state.parallaxOffset);
        if (l->parallaxShadowOffsetLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader, l->parallaxShadowOffsetLoc, gfx->state.parallaxShadowOffset);
        if (l->parallaxShadowStepsLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader, l->parallaxShadowStepsLoc, gfx->state.parallaxShadowSteps);
        if (l->tangentLengthThresholdLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader, l->tangentLengthThresholdLoc, gfx->state.tangentLengthThreshold);
        if (l->normalYThresholdLoc >= 0)
            gX_Shader_SetValue_Float(shader->shader, l->normalYThresholdLoc, gfx->state.normalYThreshold);
    }
    
    gX_Shader_SetValue_Int(shader->shader,shader->locations.showPositionLoc,   gfx->state.SHOW_POSITION);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.showTexCoordLoc,   gfx->state.SHOW_TEXCOORD);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.showTexCoord2Loc,   gfx->state.SHOW_TEXCOORD2);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.showNormalLoc,   gfx->state.SHOW_NORMAL);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.showColorLoc,   gfx->state.SHOW_COLOR);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.showTangentLoc,   gfx->state.SHOW_TANGENT);
    gX_Shader_SetValue_Int(shader->shader,shader->locations.diagUniformModeLoc, gfx->state.DIAG_UNIFORM_MODE);
    
    //fog
    gX_Shader_SetValue_Float(shader->shader,shader->locations.fogNearLoc,   gfx->fog.near);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.fogFarLoc,    gfx->fog.far);
    //opencode: upload the fog's own color (configurable via schema) — was uploading
    //   the sky color, making gfx->fog.color dead config.
    gX_Shader_SetValue_Color(shader->shader,shader->locations.fogColorLoc,  gfx->fog.color);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.heightFogDensityLoc, gfx->fog.heightDensity);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.heightFogBaseLoc,    gfx->fog.heightBase);
    //ai: flat-sky matchVoidColor only: expose before the fog blend so the
    //    saturated endpoint is the clear/sky color B, not exposure*B. The
    //    negative-control hook forces the legacy after-fog gain for gates.
    gX_I1 flatSky = gfx->fog.matchVoidColor && Shader_FlatSkyActive(gfx);
    if (Shader_Env()->fogExposureAfter) flatSky = 0;
    gX_Shader_SetValue_Int(shader->shader,
        shader->locations.fogExposureBeforeBlendLoc, flatSky ? 1 : 0);

    //opencode: detail texture — force 0 when disabled (shader gates on detailStrength>0)
    gX_Shader_SetValue_Float(shader->shader,shader->locations.detailUVScaleLoc,   gfx->detail.uvScale);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.detailStrengthLoc,
        gfx->state.ENABLE_DETAIL ? gfx->detail.strength : 0.0f);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.detailDistFadeLoc,  gfx->detail.distFade);
    if (gfx->state.ENABLE_DETAIL && gfx->detail.map.id > 0) {
        gX_Shader_SetValue_TextureSlot(shader->shader, shader->locations.detailMapLoc, gfx->detail.map, gX_GFX_TEXUNIT_DETAIL);
    }
    
    //ambient
    { //opencode: debug ambient location
        static gX_I1 logged = false;
        if (!logged) {
            logged = true;
            gX_TraceLog(gX_LOG_INFO, "RHI_DBG: ambientColorLoc=%d ambientFactorLoc=%d albedoFactorLoc=%d sky.strength=%.3f sky.color=(%d,%d,%d)",
                shader->locations.ambientColorLoc, shader->locations.ambientFactorLoc,
                shader->locations.albedoFactorLoc,
                (double)gfx->sky.strength,
                gfx->sky.color.r, gfx->sky.color.g, gfx->sky.color.b);
        }
    }
    gX_Shader_SetValue_Color(shader->shader,shader->locations.ambientColorLoc,  gfx->sky.color);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.ambientFactorLoc, gfx->sky.strength);

    //opencode: reflection bias
    if (shader->locations.reflectionBiasLoc >= 0)
        gX_Shader_SetValue_Float(shader->shader, shader->locations.reflectionBiasLoc, gfx->reflection.bias);

    //sun
    gX_Shader_SetValue_Color(shader->shader,shader->locations.sunColorLoc,          gfx->sun.color);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.sunBrightnessLoc,     gfx->sun.brightness);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.exposureLoc,          gfx->state.exposure);
    gX_Shader_SetValue_Color(shader->shader,shader->locations.sunDiffuseTintLoc,    gfx->sun.diffuseTint);
    gX_Shader_SetValue_Color(shader->shader,shader->locations.sunSpecularTintLoc,   gfx->sun.specularTint);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.sunDiffuseFactorLoc,  gfx->sun.diffuseFactor);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.sunSpecularFactorLoc, gfx->sun.specularFactor);

    //opencode: rim lighting — force 0 when disabled (shader gates on rimIntensity>0.001)
    gX_Shader_SetValue_Color(shader->shader,shader->locations.rimColorLoc,      gfx->state.rimColor);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.rimIntensityLoc,
        gfx->state.ENABLE_RIM ? gfx->state.rimIntensity : 0.0f);
    gX_Shader_SetValue_Float(shader->shader,shader->locations.rimPowerLoc,      gfx->state.rimPower);
    //opencode: environment ambient — force 0 when disabled (shader gates on envAmbientFactor>0)
    gX_Shader_SetValue_Float(shader->shader,shader->locations.envAmbientFactorLoc,
        gfx->state.ENABLE_ENV_AMBIENT ? gfx->state.envAmbientFactor : 0.0f);
    
    //lights
    //opencode: light slot span = highest USED heap index + 1 (not the used
    //   count). Heap removals (editor, GLB unload, RemoveAll + re-add) leave
    //   holes; every other light-indexed upload (farPlanes, ranges, shadow
    //   layers, cookie rects/flags) already uses heap order, and the shader
    //   samples shadow layer i*6 — so the property arrays must be heap
    //   indexed too or packed/uniform indices diverge after any hole.
    if (gfx->shadeLights.span == 0 && gfx->lights.amount > 0)
        gX_RendererGFX_LightShading_Build(gfx);
    gX_RendererGFX_ShadeLights *shadeLights = &gfx->shadeLights;
    gX_U32 usedLightCount = shadeLights->span;
    //opencode: v0.5.0 — clamp the uniform-path count to the fixed [32] arrays
    //   (the SSBO path below carries up to gX_GFX_MAX_LIGHTS_SSBO instead);
    //   without the clamp, >32 lights made the GLSL loop read OOB-uniforms.
#ifndef GX_COMPUTE
    if (usedLightCount > gX_GFX_MAX_LIGHTS) usedLightCount = gX_GFX_MAX_LIGHTS;
#else
    //opencode: SSBO carries 64 — clamp the span so the frag loop (raised
    //   to 64 below) never reads past the buffer when the heap overflows it.
    if (usedLightCount > gX_GFX_MAX_LIGHTS_SSBO) usedLightCount = gX_GFX_MAX_LIGHTS_SSBO;
#endif
#ifdef GX_COMPUTE
    gX_I1 lightStorageReady = 1;
    {
        gX_I1 forceStorageFail = 0;
#ifndef GX_LEAN_RELEASE
        const ShaderEnv *env = Shader_Env();
        if (env->lightSsboFailSet
            && env->lightSsboFailFrame == maindata.frameCount)
            forceStorageFail = 1;
#endif
        if (!gfx->clusters.lightSsbo) {
            gfx->clusters.lightSsboCapacity = gX_GFX_MAX_LIGHTS_SSBO * 28 * 4;
#ifndef GX_LEAN_RELEASE
            if (forceStorageFail)
                gfx->clusters.lightSsbo = gX_RHI_Buffer_Create(
                    (const gX_I8 *)"light_ssbo");
            else
#endif
                gfx->clusters.lightSsbo = rlLoadShaderBuffer(
                    gfx->clusters.lightSsboCapacity, NULL, RL_DYNAMIC_COPY);
            if (!gfx_light_ssbo_storage_ok(gfx->clusters.lightSsbo,
                    gfx->clusters.lightSsboCapacity)) {
                if (gfx->clusters.lightSsbo)
                    gX_RHI_Buffer_Delete(gfx->clusters.lightSsbo);
                gfx->clusters.lightSsbo = 0;
                gfx->clusters.lightSsboCapacity = 0;
                lightStorageReady = 0;
                gX_TraceLog_GFX(gX_LOG_WARNING,
                    "LIGHT_SSBO: allocation rejected frame=%llu; lights disabled",
                    (unsigned long long)maindata.frameCount);
            }
        } else if (forceStorageFail) {
            lightStorageReady = 0;
            gX_TraceLog_GFX(gX_LOG_WARNING,
                "LIGHT_SSBO: storage update rejected frame=%llu; lights disabled",
                (unsigned long long)maindata.frameCount);
        }
        if (!lightStorageReady) usedLightCount = 0;
#ifndef GX_LEAN_RELEASE
        static gX_I1 lastLightStorageReady = 1;
        if (lightStorageReady && !lastLightStorageReady)
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "LIGHT_SSBO: storage recovered frame=%llu",
                (unsigned long long)maindata.frameCount);
        lastLightStorageReady = lightStorageReady;
#endif
    }
#else
    gX_I1 lightStorageReady = 1;
#endif
    gX_Shader_SetValue_Int(shader->shader,shader->locations.lightsAmountLoc, (gX_I32)usedLightCount);

    //opencode: v0.3.2 — Forward+ tile grid bind + enable flag
    const gX_U32 lightGridUnit = gfx_shader_tex_unit(29u);
    if (gfx->state.ENABLE_CLUSTERED && gfx->clusters.inited
        && gfx->clusters.gridValid && lightStorageReady) {
        gX_Texture gridTex = {0}; gridTex.id = gfx->clusters.gridTex;
        gX_Shader_SetValue_TextureSlot(shader->shader,
            gX_Shader_GetLocation(shader->shader, "lightGridTex"), gridTex, lightGridUnit);
        gX_Shader_SetValue_Int(shader->shader,
            gX_Shader_GetLocation(shader->shader, "clusteredEnabled"),
            gfx->state.ENABLE_CLUSTERED ? 1 : 0);
    } else {
        gX_Texture fallback = {0};
        fallback.id = gX_RendererGFX_LightClusters_Fallback(gfx);
        if (fallback.id > 0) {
            gX_Shader_SetValue_TextureSlot(shader->shader,
                gX_Shader_GetLocation(shader->shader, "lightGridTex"),
                fallback, lightGridUnit);
        } else {
            gX_RHI_UniformInt(gX_Shader_GetLocation(shader->shader,
                "lightGridTex"), (gX_I32)lightGridUnit);
        }
        gX_Shader_SetValue_Int(shader->shader,
            gX_Shader_GetLocation(shader->shader, "clusteredEnabled"), 0);
    }
    
    //opencode: upload per-light uniforms — skip if shader has no lights array
    if (shader->locations.lightsAmountLoc >= 0) {
#ifdef GX_COMPUTE
        if (lightStorageReady && gfx->clusters.lightSsbo > 0)
            gfx_upload_compute_light_ssbo(gfx, shadowFrame,
                (const gX_I8 *)"setvalues");
#else
        gX_I32 types[gX_GFX_MAX_LIGHTS] = {0};
        gX_F32 fovs[gX_GFX_MAX_LIGHTS] = {0};
        gX_F32 brights[gX_GFX_MAX_LIGHTS] = {0};
        gX_F32 attenConsts[gX_GFX_MAX_LIGHTS] = {0};
        gX_F32 attenLinears[gX_GFX_MAX_LIGHTS] = {0};
        gX_F32 attenQuads[gX_GFX_MAX_LIGHTS] = {0};
        gX_F32 diffFactors[gX_GFX_MAX_LIGHTS] = {0};
        gX_F32 specFactors[gX_GFX_MAX_LIGHTS] = {0};
        gX_F32v3 poss[gX_GFX_MAX_LIGHTS] = {{0}};
        gX_F32v3 dirs[gX_GFX_MAX_LIGHTS] = {{0}};
        gX_F32v4 cols[gX_GFX_MAX_LIGHTS] = {{0}};
#ifndef GX_LEAN_RELEASE
        //ai: per-frame precompute: normalized light dirs + spot cos outer/inner;
        //    shader uses L_DIR_NORM/L_SPOT_COS_* under GX_LIGHT_PRECOMPUTE.
        gX_F32v2 spotCos[gX_GFX_MAX_LIGHTS] = {{0}};
#endif
        //opencode: heap-indexed writes (not packed): shader index i must
        //   equal the heap index so farPlanes/ranges (heap loop above),
        //   shadow layers (heap lightIdx*6) and cookie rects/flags (heap)
        //   all address the same light. Holes stay zero-filled (arrays init
        //   to 0 above); the fragment shader skips zero attenuation before
        //   dividing, so a hole cannot poison a valid later slot with inf*0.
        {
            for (gX_U32 li = 0; li < shadeLights->span
                && li < gX_GFX_MAX_LIGHTS; li++) {
                if (!shadeLights->used[li]) continue;
                gX_RendererGFX_ShadeLight *light = &shadeLights->lights[li];
                types[li] = light->type;
                fovs[li] = light->fov;
                brights[li] = light->brightness;
                attenConsts[li] = light->attenConst;
                attenLinears[li] = light->attenLinear;
                attenQuads[li] = light->attenQuad;
                diffFactors[li] = light->diffuseFactor;
                specFactors[li] = light->specularFactor;
                poss[li] = light->pos;
#ifndef GX_LEAN_RELEASE
                {
                    //ai: GX-I212 P2 — precompute uses the shared maxAbs/shader policy.
                    dirs[li] = gfx_light_dir_normalize(light->dir);
                    gX_F32 halfAngle = light->fov * 0.5f * 0.0174533f;
                    spotCos[li].x = cosf(halfAngle);
                    spotCos[li].y = cosf(halfAngle * 0.9f);
                }
#else
                dirs[li] = light->dir;
#endif
                cols[li].x = (gX_F32)light->color.r / 255.0f;
                cols[li].y = (gX_F32)light->color.g / 255.0f;
                cols[li].z = (gX_F32)light->color.b / 255.0f;
                cols[li].w = (gX_F32)light->color.a / 255.0f;
            }
        }
        gX_Shader_SetValue_IntArray(shader->shader, shader->locations.lightsTypeLoc, types, gX_GFX_MAX_LIGHTS);
        gX_Shader_SetValue_FloatArray(shader->shader, shader->locations.lightsFovLoc, fovs, gX_GFX_MAX_LIGHTS);
#ifndef GX_LEAN_RELEASE
        if (shader->locations.lightsSpotCosLoc >= 0)
            gX_Shader_SetValue_V2Array(shader->shader,
                shader->locations.lightsSpotCosLoc, spotCos, gX_GFX_MAX_LIGHTS);
#endif
        gX_Shader_SetValue_FloatArray(shader->shader, shader->locations.lightsBrightnessLoc, brights, gX_GFX_MAX_LIGHTS);
        gX_Shader_SetValue_FloatArray(shader->shader, shader->locations.lightsAttenConstLoc, attenConsts, gX_GFX_MAX_LIGHTS);
        gX_Shader_SetValue_FloatArray(shader->shader, shader->locations.lightsAttenLinearLoc, attenLinears, gX_GFX_MAX_LIGHTS);
        gX_Shader_SetValue_FloatArray(shader->shader, shader->locations.lightsAttenQuadLoc, attenQuads, gX_GFX_MAX_LIGHTS);
        gX_Shader_SetValue_FloatArray(shader->shader, shader->locations.lightsDiffuseFactorLoc, diffFactors, gX_GFX_MAX_LIGHTS);
        gX_Shader_SetValue_FloatArray(shader->shader, shader->locations.lightsSpecularFactorLoc, specFactors, gX_GFX_MAX_LIGHTS);
        gX_Shader_SetValue_V3Array(shader->shader, shader->locations.lightsPosLoc, poss, gX_GFX_MAX_LIGHTS);
        gX_Shader_SetValue_V3Array(shader->shader, shader->locations.lightsDirLoc, dirs, gX_GFX_MAX_LIGHTS);
        gX_Shader_SetValue_V4Array(shader->shader, shader->locations.lightsColorLoc, cols, gX_GFX_MAX_LIGHTS);
#endif //GX_COMPUTE

    } // end if (lightsAmountLoc >= 0)
}

//opencode: build the #define string for the given shader quality level.
//   Injected into vertex+fragment shaders at compile time. Shaders can use
//   #if QUALITY >= N to gate expensive features (PBR, IBL, parallax, etc.).
//opencode: rebuild the cookie atlas — packs every enabled light's cookie into
//   an 8x8 grid (256px cells). The wrapper keeps no CPU copy of loaded textures,
//   so each light stores its cookiePath and the atlas reloads the image on
//   rebuild (lazy, only when cookieAtlasDirty is set). Empty slots stay white.
#define GX_COOKIE_ATLAS_CELLS 8
#define GX_COOKIE_ATLAS_CELL  256

//ai: cookie uploads require validated cell bounds and owned RGBA8 data; invalid images leave the initialized white cell, never resized or reinterpreted.
gX_I0 gX_RendererGFX_CookieAtlas_Rebuild(gX_RendererGFX *gfx) {
    const gX_U32 atlasSize = GX_COOKIE_ATLAS_CELLS * GX_COOKIE_ATLAS_CELL;
    if (gfx->common.cookieAtlasTex == 0) {
        gfx->common.cookieAtlasTex = gX_RHI_Tex_Create2D(atlasSize, atlasSize,
            gX_RHI_RGBA, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, NULL, "cookie_atlas");
        if (gfx->common.cookieAtlasTex == 0) {
            gfx->common.cookieAtlasReady = 0;
            gX_TraceLog_GFX(gX_LOG_WARNING, "COOKIE_ATLAS: texture creation failed; publication aborted");
            return;
        }
        gX_RHI_Tex_Param(gfx->common.cookieAtlasTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR);
        gX_RHI_Tex_Param(gfx->common.cookieAtlasTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_LINEAR);
        gX_RHI_Tex_Param(gfx->common.cookieAtlasTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
        gX_RHI_Tex_Param(gfx->common.cookieAtlasTex, gX_RHI_TEXTURE_2D, gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
    }
    const gX_U32 atlasBytes = atlasSize * atlasSize * 4;
    gX_I0 *whiteUnits = gX_Calloc(atlasBytes);
    gX_U8 *whiteCell = (gX_U8*)whiteUnits;
#ifndef GX_LEAN_RELEASE
    const gX_I8 *stagingHook = getenv("GX_T_COOKIE_STAGING_FAIL");
    if (whiteCell && stagingHook
        && (stagingHook[0] == '1' || stagingHook[0] == '2')) {
        gX_Free(whiteUnits);
        whiteUnits = NULL;
        whiteCell = NULL;
        gX_TraceLog_GFX(gX_LOG_WARNING, "COOKIE_ATLAS: injected staging allocation failure");
    }
#endif
    if (whiteCell) {
        for (gX_U32 i = 0; i < atlasBytes; i += 4)
            whiteCell[i] = whiteCell[i+1] = whiteCell[i+2] = whiteCell[i+3] = 255;
        gX_RHI_Tex_Upload(gfx->common.cookieAtlasTex, gX_RHI_TEXTURE_2D, 0, 0, 0,
            atlasSize, atlasSize, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, whiteCell);
        gX_Free(whiteUnits);
    } else {
        const gX_U32 cellBytes = GX_COOKIE_ATLAS_CELL * GX_COOKIE_ATLAS_CELL * 4;
        gX_U8 *whiteTile = (gX_U8*)gX_Calloc(cellBytes);
#ifndef GX_LEAN_RELEASE
        if (whiteTile && stagingHook && stagingHook[0] == '2') {
            gX_Free(whiteTile);
            whiteTile = NULL;
            gX_TraceLog_GFX(gX_LOG_WARNING, "COOKIE_ATLAS: injected bounded-tile allocation failure");
        }
#endif
        if (!whiteTile) {
            gfx->common.cookieAtlasReady = 0;
            gX_TraceLog_GFX(gX_LOG_WARNING, "COOKIE_ATLAS: staging allocation failed; publication aborted");
            return;
        }
        for (gX_U32 i = 0; i < cellBytes; i += 4)
            whiteTile[i] = whiteTile[i+1] = whiteTile[i+2] = whiteTile[i+3] = 255;
        for (gX_U32 cy = 0; cy < GX_COOKIE_ATLAS_CELLS; cy++)
            for (gX_U32 cx = 0; cx < GX_COOKIE_ATLAS_CELLS; cx++)
                gX_RHI_Tex_Upload(gfx->common.cookieAtlasTex, gX_RHI_TEXTURE_2D, 0,
                    (gX_I32)(cx * GX_COOKIE_ATLAS_CELL),
                    (gX_I32)(cy * GX_COOKIE_ATLAS_CELL),
                    GX_COOKIE_ATLAS_CELL, GX_COOKIE_ATLAS_CELL,
                    gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, whiteTile);
        gX_Free(whiteTile);
        gX_TraceLog_GFX(gX_LOG_WARNING, "COOKIE_ATLAS: bounded tile fallback cleared atlas");
    }
    gX_F32 inv = 1.0f / (gX_F32)atlasSize;
#ifdef GX_COMPUTE
    const gX_U32 cookieMax = gX_GFX_MAX_LIGHTS_SSBO;
#else
    const gX_U32 cookieMax = gX_GFX_MAX_LIGHTS;
#endif
    for (gX_U32 ci = 0; ci < gfx->lights.amount && ci < cookieMax
        && ci < GX_COOKIE_ATLAS_CELLS * GX_COOKIE_ATLAS_CELLS; ci++) {
        gX_RendererGFX_Light *l = &((gX_RendererGFX_Light*)gfx->lights.data)[ci];
        gX_U32 col = ci % GX_COOKIE_ATLAS_CELLS;
        gX_U32 row = ci / GX_COOKIE_ATLAS_CELLS;
        gfx->common.cookieRects[ci] = (gX_Rectangle){
            (gX_F32)col * GX_COOKIE_ATLAS_CELL * inv,
            (gX_F32)row * GX_COOKIE_ATLAS_CELL * inv,
            (gX_F32)GX_COOKIE_ATLAS_CELL * inv,
            (gX_F32)GX_COOKIE_ATLAS_CELL * inv};
        if (gfx->lights.meta[ci].USED && l->cookieEnabled && l->cookiePath[0]) {
            gX_Image img = gX_Image_Load(l->cookiePath);
            if (!img.data || img.width <= 0 || img.height <= 0
                || img.width > GX_COOKIE_ATLAS_CELL || img.height > GX_COOKIE_ATLAS_CELL
                || img.format < gX_PIXELFORMAT_UNCOMPRESSED_GRAYSCALE
                || img.format >= gX_PIXELFORMAT_COMPRESSED_DXT1_RGB)
            {
                gX_TraceLog_GFX(gX_LOG_WARNING, "COOKIE_ATLAS: invalid image %s (%dx%d format=%d); keeping white cell",
                    l->cookiePath, img.width, img.height, img.format);
            }
            else
            {
                if (img.format != gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8)
                    gX_Image_Format(&img, gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8);
                if (img.data && img.format == gX_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8
                    && img.width > 0 && img.height > 0
                    && img.width <= GX_COOKIE_ATLAS_CELL && img.height <= GX_COOKIE_ATLAS_CELL)
                {
                    gX_RHI_Tex_Upload(gfx->common.cookieAtlasTex, gX_RHI_TEXTURE_2D, 0,
                        (gX_I32)(col * GX_COOKIE_ATLAS_CELL), (gX_I32)(row * GX_COOKIE_ATLAS_CELL),
                        (gX_U32)img.width, (gX_U32)img.height, gX_RHI_RGBA, gX_RHI_UNSIGNED_BYTE, img.data);
                }
                else
                {
                    gX_TraceLog_GFX(gX_LOG_WARNING, "COOKIE_ATLAS: RGBA8 conversion failed for %s; keeping white cell",
                        l->cookiePath);
                }
            }
            gX_Image_Unload(img);
        }
    }
//ai: GX-I212 P1 — same-ID atlas rebuild changes content generation.
#ifndef GX_LEAN_RELEASE
    gfx->common.cookieAtlasGeneration++;
    if (gfx->common.cookieAtlasGeneration == 0)
        gfx->common.cookieAtlasGeneration = 1;
#endif
    gfx->common.cookieAtlasReady = 1;
    gfx->common.cookieAtlasDirty = 0;
}

//opencode: delete the cookie atlas texture (unload path)
gX_I0 gX_RendererGFX_CookieAtlas_Delete(gX_RendererGFX *gfx) {
    if (gfx->common.cookieAtlasTex > 0) {
        gX_RHI_Tex_Delete(gfx->common.cookieAtlasTex);
        gfx->common.cookieAtlasTex = 0;
    }
    gfx->common.cookieAtlasReady = 0;
//ai: GX-I212 P1 — atlas deletion also invalidates cached captures.
#ifndef GX_LEAN_RELEASE
    gfx->common.cookieAtlasGeneration++;
    if (gfx->common.cookieAtlasGeneration == 0)
        gfx->common.cookieAtlasGeneration = 1;
#endif
    gfx->common.cookieAtlasDirty = 1;
}

//[ai: idea=GX-I301, reason="opt-in low-sampler standard shader preview"]
static gX_I1 gX_BuildShaderDefines(gX_RendererGFX_Shader *shader, gX_RendererGFX *gfx)
{
    gX_I8 previous[sizeof(shader->defines)];
    memcpy(previous, shader->defines, sizeof(previous));
    previous[sizeof(previous) - 1] = '\0';
    shader->defines[0] = '\0';
    gX_I32 q = gfx->state.shaderQuality;
    if (q < 0) q = 0;
    if (q > 2) q = 2;
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    gX_I1 lowSampler = 0;
#ifndef GX_LEAN_RELEASE
    if (Shader_Env()->lowSamplerRequested
        && strstr((const char *)shader->fragPath, "standard.frag"))
        lowSampler = 1;
    if (lowSampler) {
        static gX_I1 lowLogged = 0;
        if (!lowLogged) {
            lowLogged = 1;
            gX_I32 fragUnits = caps && caps->maxFragmentTextureUnits > 0
                ? caps->maxFragmentTextureUnits
                : (caps ? caps->maxTextureUnits : 0);
            gX_TraceLog_GFX(gX_LOG_NOTICE,
                "LOW_SAMPLER: reduced standard shader interface "
                "(fragment_units=%d active<=15)",
                fragUnits);
        }
    }
#endif
    if (lowSampler) q = 0;
    //opencode: GX_GLFW_FRAG=1 forces a simplified Phong-only path (avoids unbound
    //   sampler NaN issues on NVIDIA compat profile). On GL 4.0+ the full shader
    //   with sampler arrays (cookies, point shadows) compiles and works correctly.
    //   On GLFW with GL 4.3 Core Profile, GX_GLFW_FRAG=0 to enable cookies + PBR.
    gX_I1 useGXFrag = 0;
    gX_U32 boneLimit = caps && caps->maxBonePalette > 0
        ? (gX_U32)caps->maxBonePalette : 1u;
    gX_U32 instanceLimit = caps && caps->maxInstancePalette > 0
        ? (gX_U32)caps->maxInstancePalette : 1u;
    gX_I8 lowDefine[48] = {0};
#ifndef GX_LEAN_RELEASE
    if (lowSampler)
        snprintf(lowDefine, sizeof(lowDefine),
            "#define GX_LOW_SAMPLER_FRAG 1\n");
#else
    (void)lowSampler;
#endif
    snprintf(shader->defines, sizeof(shader->defines),
        "#define QUALITY %d\n#define GX_GLFW_FRAG %d\n%s"
        "#define GX_BONE_PALETTE_SIZE %u\n"
        "#define GX_INSTANCE_PALETTE_SIZE %u\n%s%s", q, useGXFrag,
        lowDefine, boneLimit, instanceLimit,
#ifdef GX_COMPUTE
        "#define GX_COMPUTE_SSBO 1\n",
#else
        "",
#endif
        gX_GL_ShaderDefines());
#if !defined(GX_LEAN_RELEASE) && !defined(GX_COMPUTE)
    {
        size_t used = strlen((const char *)shader->defines);
        snprintf(shader->defines + used, sizeof(shader->defines) - used,
            "#define GX_LIGHT_PRECOMPUTE 1\n");
    }
#endif
    return strcmp((const char *)previous, (const char *)shader->defines) != 0;
}

gX_I0 gX_RendererGFX_Shader_Update(gX_RendererGFX_Shader *shader, gX_RendererGFX *gfx) {
#ifndef GX_LEAN_RELEASE
    //ai: GX-I197 — the AO subset witness must hold SSGI out at cold load, not
    //    only at the reload validator.
    if (shader && Shader_Env()->ssgiShaderFail
        && shader->fragPath[0]
        && strstr((const char *)shader->fragPath, "gfx_ssgi.frag")) {
        if (shader->loaded) gX_RendererGFX_Shader_Unload(shader);
        static gX_I1 logged = 0;
        if (!logged) {
            logged = 1;
            gX_TraceLog_GFX(gX_LOG_NOTICE, "SSGI_HELD: loaded=0");
        }
        return;
    }
#endif
    //opencode: sync quality defines before loading
    gX_I1 definesChanged = gX_BuildShaderDefines(shader, gfx);
    //ai: GX-I111 — a quality/flag change must also update the watch entry,
    //    otherwise an automatic reload compiles the previous recipe.
    if (definesChanged && shader->shader.id > 0)
        gX_Shader_Compiler_SetDefines(shader->shader, shader->defines);
    if (shader->loadAsap && maindata.backendLoaded && !(shader->loaded)) {
        gX_RendererGFX_Shader_Load(shader);
        //opencode: register as raw program so SetValue dispatches through GL directly
        //   instead of raylib's SetShaderValue (which treats locations as RL_SHADER_LOC_*
        //   indices and misroutes custom uniforms like "focalDistance", "depthMap", etc.)
        if (shader->shader.id > 0
            && shader->shader.id != gX_RHI_Shader_GetDefault())
            gX_GL_RawRegister(shader->shader.id);
    }
    //opencode: check each shader once per frame. Later same-frame callers must
    //   not re-check: a mid-frame program swap strands earlier uniform uploads
    //   on the dead program while draws run on the new one.
    gX_I1 doReloadCheck = (maindata.frameCount != shader->reloadCheckedFrame);
    if (doReloadCheck && maindata.backendLoaded && shader->loaded && shader->shader.id > 0) {
        shader->reloadCheckedFrame = maindata.frameCount;
        gX_U32 prevId = shader->shader.id;
        gX_Shader_Compiler_CheckReload(&shader->shader);
        //opencode: if hot-reload created a new program, re-register it for raw GL dispatch
        //   CheckReload swaps shader->id internally but does NOT call RawRegister.
        if (shader->shader.id != prevId && shader->shader.id > 0) {
            if (prevId != gX_RHI_Shader_GetDefault())
                gX_GL_RawUnregister(prevId);
            if (shader->shader.id != gX_RHI_Shader_GetDefault())
                gX_GL_RawRegister(shader->shader.id);
        }
    }
    //opencode: defer reload to next frame boundary to avoid use-after-free during draw
    if (shader->reload && !shader->reloadDeferred) {
        shader->reloadDeferred = true;
        shader->reload = false;
    }
    if (shader->reloadDeferred) {
        gX_RendererGFX_Shader_Reload(shader);
        shader->reloadDeferred = false;
    }
    
    gX_RendererGFX_Shader_SetValues(shader,gfx);
    {
        const ShaderEnv *env = Shader_Env();
        if (env->samplerAudit && shader->shader.id > 0)
        {
            gX_I1 force = env->samplerAuditHasFrame
                && maindata.frameCount == env->samplerAuditFrame;
            if (force)
            {
                gX_RHI_DumpProgramSamplers(
                    (const gX_I8 *)shader->fragPath, shader->shader.id);
                shader->samplerAuditedId = shader->shader.id;
                shader->samplerAuditPending = 0;
            }
            else if (shader->samplerAuditPending
                && shader->samplerAuditedId == shader->shader.id)
            {
                //ai: audit after a full frame of draws so per-model/per-pass
                //    sampler bindings are visible in the linked program.
                gX_RHI_DumpProgramSamplers(
                    (const gX_I8 *)shader->fragPath, shader->shader.id);
                shader->samplerAuditPending = 0;
            }
            else if (!shader->samplerAuditPending
                && shader->samplerAuditedId != shader->shader.id)
            {
                shader->samplerAuditedId = shader->shader.id;
                shader->samplerAuditPending = 1;
            }
        }
    }
}

//ai: GX-I176 C01 — mirror/probe geometry must not read the main view's
//    Forward+ light grid, SSAO or contact-shadow map. Restoring with
//    mainView=1 re-arms the same screen-space inputs for the opaque pass.
gX_I0 gX_RendererGFX_Shader_SetCaptureScreenSpace(gX_RendererGFX *gfx,
    gX_I1 mainView)
{
    if (!gfx || gfx->shader.shader.id == 0) return;
    gX_Shader sh = gfx->shader.shader;
    gX_I1 ssaoOn = (mainView && gfx->state.ENABLE_SSAO
        && gfx->ssao.blurMap.wrapper.loadingState.loaded) ? 1 : 0;
    gX_I1 contactOn = (mainView && Shader_Env()->contactApply
        && gX_RendererGFX_Contact_Current(gfx)) ? 1 : 0;
    gX_I1 clusterOn = (mainView && gfx->state.ENABLE_CLUSTERED
        && gfx->clusters.inited && gfx->clusters.gridValid) ? 1 : 0;
    if (gfx->shader.locations.enableSSAOLoc >= 0)
        gX_Shader_SetValue_Int(sh, gfx->shader.locations.enableSSAOLoc,
            ssaoOn);
    if (gfx->shader.locations.enableContactLoc >= 0)
        gX_Shader_SetValue_Int(sh, gfx->shader.locations.enableContactLoc,
            contactOn);
    {
        gX_I32 clusterLoc = gX_Shader_GetLocation(sh, "clusteredEnabled");
        if (clusterLoc >= 0)
            gX_Shader_SetValue_Int(sh, clusterLoc, clusterOn);
    }
    if (Shader_Env()->captureScreenSpaceTrace)
        gX_TraceLog_GFX(gX_LOG_INFO,
            "CAPTURE_SCREEN_SPACE: main=%d ssao=%d contact=%d cluster=%d",
            mainView ? 1 : 0, ssaoOn ? 1 : 0, contactOn ? 1 : 0,
            clusterOn ? 1 : 0);
}
