/**********************************************************************************************
*
*   [gX: src/tools/gfx/render_panel.cpp]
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

//ai: GX-I194 — Render lab split out of gfx_editor.cpp: look, SSAO/SSGI,
//    shader tuning, feature templates, quality and output toggles. Editor
//    services (color edit, detail browse, basename, file existence) arrive as
//    callbacks; the panels own no editor state beyond the scratch path.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "render_panel.h"
#include "gfx_editor_ui.h"
#include "../../common/log.h"
#include "../../renderer/renderer.h"
#include "../../renderer/gfx.h"
#include "../../renderer/gfx/features.h"
#include "../../renderer/gfx/load.h"
#include "../../renderer/gfx/gl_level.h"
#include "../../rhi/rhi_caps.h"
#include "../../settings.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static gX_I1 (*s_colorEdit)(const gX_I8 *, gX_Color *);
static gX_I0 (*s_browseDetail)(void);
static const gX_I8 *(*s_basename)(const gX_I8 *);
static gX_I1 (*s_fileExists)(const gX_I8 *);
static gX_I8 *s_textureScratch;
static gX_I32 s_textureScratchCapacity;

extern "C" gX_I0 gX_Tools_Gfx_MarkEdited(gX_I0);

static gX_I0 gfx_shader_tuning_panel(gX_RendererGFX *gfx) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"shader_tuning",
            GX_SETTINGS_UI_EXPERT)) return;
    if (!ImGui::CollapsingHeader("Advanced shader tuning")) return;
    ImGui::DragFloat("parallax min layers", &gfx->state.parallaxMinLayers, 1.0f, 1.0f, 128.0f);
    ImGui::DragFloat("parallax max layers", &gfx->state.parallaxMaxLayers, 1.0f, 1.0f, 128.0f);
    ImGui::DragFloat("parallax offset", &gfx->state.parallaxOffset, 0.001f, 0.0f, 0.1f, "%.4f");
    ImGui::DragFloat("parallax shadow offset", &gfx->state.parallaxShadowOffset, 0.001f, 0.0f, 0.1f, "%.4f");
    ImGui::DragFloat("parallax shadow steps", &gfx->state.parallaxShadowSteps, 1.0f, 1.0f, 64.0f);
    ImGui::DragFloat("tangent length threshold", &gfx->state.tangentLengthThreshold, 0.001f, 0.0f, 1.0f, "%.4f");
    ImGui::DragFloat("normal Y threshold", &gfx->state.normalYThreshold, 0.001f, 0.0f, 1.0f, "%.4f");
    ImGui::TextDisabled("Changes tune material/shadow calculations globally; defaults match the renderer preset.");
}

static gX_I0 gfx_look_panel(gX_RendererGFX *gfx) {
    gX_I1 basicVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"look",
        GX_SETTINGS_UI_BASIC);
    gX_I1 detailVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"look_detail",
        GX_SETTINGS_UI_ADVANCED);
    gX_I1 extrasVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"look_extras",
        GX_SETTINGS_UI_ADVANCED);
    gX_I1 gpuVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"look_gpu",
        GX_SETTINGS_UI_ADVANCED);
    if (!basicVisible || !ImGui::CollapsingHeader("Look")) return;
    ImGui::DragFloat("exposure", &gfx->state.exposure, 0.01f, 0.0f, 4.0f);
    int lightingModel = gfx->state.ENABLE_FLAT ? 2
        : (gfx->state.ENABLE_GOURAUD ? 1 : (gfx->state.ENABLE_PHONG ? 0 : 3));
    const gX_I8 *lightingModels[] = { "Phong", "Gouraud", "Flat", "Unlit" };
    if (ImGui::Combo("lighting model", &lightingModel, lightingModels, 4)) {
        //ai: Flat keeps Phong lighting and only switches the normal source;
        //    Unlit is the only state with every lighting model off.
        gfx->state.ENABLE_PHONG = (lightingModel == 0 || lightingModel == 2);
        gfx->state.ENABLE_GOURAUD = lightingModel == 1;
        gfx->state.ENABLE_FLAT = lightingModel == 2;
    }
    gX_I1 ambient = gfx->state.ENABLE_LIGHTING_AMBIENT ? 1 : 0;
    if (ImGui::Checkbox("ambient lighting", (bool *)&ambient)) gfx->state.ENABLE_LIGHTING_AMBIENT = ambient;
    gX_I1 diffuse = gfx->state.ENABLE_LIGHTING_DIFFUSE ? 1 : 0;
    if (ImGui::Checkbox("diffuse lighting", (bool *)&diffuse)) gfx->state.ENABLE_LIGHTING_DIFFUSE = diffuse;
    gX_I1 specular = gfx->state.ENABLE_LIGHTING_SPECULAR ? 1 : 0;
    if (ImGui::Checkbox("specular lighting", (bool *)&specular)) gfx->state.ENABLE_LIGHTING_SPECULAR = specular;
    gX_I1 albedoMap = gfx->state.ENABLE_MAP_ALBEDO ? 1 : 0;
    if (ImGui::Checkbox("albedo maps", (bool *)&albedoMap)) gfx->state.ENABLE_MAP_ALBEDO = albedoMap;
    gX_I1 metalnessMap = gfx->state.ENABLE_MAP_METALNESS ? 1 : 0;
    if (ImGui::Checkbox("metalness maps", (bool *)&metalnessMap)) gfx->state.ENABLE_MAP_METALNESS = metalnessMap;
    gX_I1 normalMap = gfx->state.ENABLE_MAP_NORMAL ? 1 : 0;
    if (ImGui::Checkbox("normal maps", (bool *)&normalMap)) gfx->state.ENABLE_MAP_NORMAL = normalMap;
    gX_I1 parallaxMap = gfx->state.ENABLE_MAP_PARALLAX ? 1 : 0;
    if (ImGui::Checkbox("parallax mapping", (bool *)&parallaxMap)) gfx->state.ENABLE_MAP_PARALLAX = parallaxMap;
    if (detailVisible) {
        gX_I1 detail = gfx->state.ENABLE_DETAIL ? 1 : 0;
        if (ImGui::Checkbox("detail texture", (bool *)&detail)) gfx->state.ENABLE_DETAIL = detail;
        ImGui::DragFloat("detail UV scale", &gfx->detail.uvScale, 0.05f, 0.01f, 100.0f);
        ImGui::DragFloat("detail strength", &gfx->detail.strength, 0.01f, 0.0f, 2.0f);
        ImGui::DragFloat("detail distance fade", &gfx->detail.distFade, 0.1f, 0.0f, 1000.0f);
        ImGui::InputText("detail texture path", s_textureScratch, (size_t)s_textureScratchCapacity);
        ImGui::SameLine();
        if (ImGui::SmallButton("Browse##detail"))
            s_browseDetail();
        if (ImGui::Button("Load detail texture")
            && s_fileExists(s_textureScratch)
            && strlen(s_textureScratch) < sizeof(gfx->detail.mapPath)) {
            if (gfx->detail.map.id > 0) gX_Texture_Unload(gfx->detail.map);
            gfx->detail.map = gX_Texture_Load(s_textureScratch);
            strncpy(gfx->detail.mapPath, s_textureScratch, sizeof(gfx->detail.mapPath) - 1);
            gfx->detail.mapPath[sizeof(gfx->detail.mapPath) - 1] = 0;
        }
        ImGui::SameLine();
        if (ImGui::Button("Clear detail texture")) {
            if (gfx->detail.map.id > 0) gX_Texture_Unload(gfx->detail.map);
            gfx->detail.map = (gX_Texture){0};
            gfx->detail.mapPath[0] = 0;
        }
        ImGui::TextDisabled("detail map: %s", gfx->detail.mapPath[0]
            ? s_basename(gfx->detail.mapPath) : "none");
    }
    gX_I1 frustum = gfx->state.ENABLE_FRUSTUM_CULLING ? 1 : 0;
    if (ImGui::Checkbox("frustum culling", (bool *)&frustum)) gfx->state.ENABLE_FRUSTUM_CULLING = frustum;
    if (extrasVisible) {
        gX_I1 occlusion = gfx->state.ENABLE_OCCLUSION_CULLING ? 1 : 0;
        if (ImGui::Checkbox("occlusion culling", (bool *)&occlusion)) gfx->state.ENABLE_OCCLUSION_CULLING = occlusion;
        gX_I1 ea = gfx->state.ENABLE_ENV_AMBIENT ? 1 : 0;
        if (ImGui::Checkbox("env ambient", (bool *)&ea))
            gfx->state.ENABLE_ENV_AMBIENT = ea ? 1 : 0;
        ImGui::DragFloat("env ambient mix", &gfx->state.envAmbientFactor, 0.01f, 0.0f, 1.0f);
        gX_I1 ck = gfx->state.ENABLE_COOKIES ? 1 : 0;
        if (ImGui::Checkbox("cookies", (bool *)&ck))
            gfx->state.ENABLE_COOKIES = ck ? 1 : 0;
        gX_I1 rim = gfx->state.ENABLE_RIM ? 1 : 0;
        if (ImGui::Checkbox("rim lighting", (bool *)&rim)) gfx->state.ENABLE_RIM = rim;
        ImGui::DragFloat("rim intensity", &gfx->state.rimIntensity, 0.01f, 0.0f, 4.0f);
        ImGui::DragFloat("rim power", &gfx->state.rimPower, 0.01f, 0.1f, 8.0f);
        s_colorEdit("rim color", &gfx->state.rimColor);
    }
    const gX_I8 *tonemappers[] = { "Neutral", "Reinhard", "ACES", "AgX" };
    int tonemapper = gfx->state.ENABLE_AGX_TONEMAP ? 3
        : (gfx->state.ENABLE_ACES_TONEMAP ? 2
            : (gfx->state.ENABLE_NEUTRAL_DISPLAY ? 0 : 1));
    if (ImGui::Combo("display transform", &tonemapper, tonemappers, 4)) {
        //ai: choosing a transform leaves the Raw diagnostic look. Neutral is a
        //    display operator only; bloom/post remain active.
        gfx->state.ENABLE_RAW_OUTPUT = 0;
        gfx->state.ENABLE_NEUTRAL_DISPLAY = tonemapper == 0;
        gfx->state.ENABLE_ACES_TONEMAP = tonemapper == 2;
        gfx->state.ENABLE_AGX_TONEMAP = tonemapper == 3;
    }
    gX_I1 gamma = gfx->state.ENABLE_GAMMA_CORRECTION ? 1 : 0;
    if (ImGui::Checkbox("gamma correction", (bool *)&gamma))
        gfx->state.ENABLE_GAMMA_CORRECTION = gamma;
    //ai: Raw is a reversible effective mask, not a feature-table mutation.
    //    Authored flags survive, so leaving Raw restores the authored look and
    //    in-processing SSR/SSGI/SSAO can be soloed while Raw is active.
    if (ImGui::Button(gfx->state.ENABLE_RAW_OUTPUT
            ? "Raw look: on (click for authored display)"
            : "Raw look (bypass optional post)"))
        gfx->state.ENABLE_RAW_OUTPUT = gfx->state.ENABLE_RAW_OUTPUT ? 0 : 1;
    ImGui::TextDisabled("Raw = exposure + transfer; no bloom, grade, TAA, DOF, blur, flare, fog or dither.");
    ImGui::TextDisabled("Authored flags stay intact; enable one in-processing effect to inspect it.");
    if (gpuVisible) {
        gX_I1 clustered = gfx->state.ENABLE_CLUSTERED ? 1 : 0;
        if (ImGui::Checkbox("CPU light clustering", (bool *)&clustered))
            gfx->state.ENABLE_CLUSTERED = clustered;
        gX_I1 ledCluster = gfx->state.ENABLE_LED_CLUSTER ? 1 : 0;
        if (ImGui::Checkbox("LED cluster light LOD", (bool *)&ledCluster))
            gfx->state.ENABLE_LED_CLUSTER = ledCluster;
        ImGui::TextDisabled("Close point lights share one shading light; shadows and cookies stay authored.");
        gX_I1 instancing = gfx->state.ENABLE_INSTANCING ? 1 : 0;
        if (ImGui::Checkbox("hardware instancing (experimental, GL 4.3)", (bool *)&instancing))
            gfx->state.ENABLE_INSTANCING = instancing;
        ImGui::TextDisabled("Instancing is available only when the selected GL level supports SSBOs.");
    }
}

static gX_I0 gfx_features_panel(gX_RendererGFX *gfx) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"features",
            GX_SETTINGS_UI_ADVANCED)) return;
    if (!ImGui::CollapsingHeader("Features")) return;
    const gX_I8 *costNames[] = { "cheap", "medium", "expensive" };
    ImGui::TextDisabled("Templates");
    if (ImGui::Button("Unlit##feat")) gX_RendererGFX_Feature_ApplyTemplate(gfx, "unlit");
    ImGui::SameLine();
    if (ImGui::Button("Lit##feat")) gX_RendererGFX_Feature_ApplyTemplate(gfx, "lit");
    ImGui::SameLine();
    if (ImGui::Button("Lit + shadows##feat")) gX_RendererGFX_Feature_ApplyTemplate(gfx, "lit-shadows");
    ImGui::SameLine();
    if (ImGui::Button("HDR + bloom##feat")) gX_RendererGFX_Feature_ApplyTemplate(gfx, "hdr-bloom");
    ImGui::SameLine();
    if (ImGui::Button("Full##feat")) gX_RendererGFX_Feature_ApplyTemplate(gfx, "full");
    if (ImGui::Button("Console Max##feat")) {
        settings.screenWidth = 320;
        settings.screenHeight = 240;
        settings.renderScale = 1.0f;
        settings.presentFilter = 1;
        settings.dirtyFlag = 1;
        gX_Settings_Apply();
        gX_RendererGFX_ConsoleMax_Apply(gfx);
        gX_TraceLog(gX_LOG_INFO, "GfxEd: Console Max preset applied");
    }
    ImGui::SameLine();
    ImGui::TextDisabled("quality tier; Full adds experimental effects");
    ImGui::TextDisabled("SSR/TAA/DOF need an authored scene; Full may ghost.");
    ImGui::Separator();
    gX_U32 count = gX_RendererGFX_Feature_Count();
    for (gX_U32 i = 0; i < count; i++) {
        const gX_RendererGFX_FeatureInfo *info =
            gX_RendererGFX_Feature_InfoAt(i);
        if (!info) continue;
        if (info->contextOnly) {
            ImGui::TextDisabled("%s (scene)", info->label);
            continue;
        }
        bool enabled = gX_RendererGFX_Feature_IsEnabled(gfx, i) ? true : false;
        if (ImGui::Checkbox(info->label, &enabled)) {
            gX_RendererGFX_Feature_Set(gfx, i, enabled ? 1 : 0);
        }
        ImGui::SameLine();
        ImGui::TextDisabled("%s%s", costNames[info->cost < 0 ? 0
            : (info->cost > 2 ? 2 : info->cost)],
            info->dependencies ? " + deps" : "");
        if (ImGui::IsItemHovered() && info->dependencies) {
            ImGui::BeginTooltip();
            ImGui::TextUnformatted("Enabling also enables its dependencies.");
            ImGui::EndTooltip();
        }
    }
}

static gX_I0 gfx_quality_panel(gX_RendererGFX *gfx) {
    gX_I1 basicVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"quality",
        GX_SETTINGS_UI_BASIC);
    gX_I1 shaderVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"quality_shader",
        GX_SETTINGS_UI_ADVANCED);
    gX_I1 auxVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"quality_aux",
        GX_SETTINGS_UI_EXPERT);
    if (!basicVisible || !ImGui::CollapsingHeader("Quality")) return;
    gX_I1 previewLocked = 0;
#ifndef GX_LEAN_RELEASE
    {
        const gX_I8 *preview = getenv("GX_LOW_GPU_PREVIEW");
        previewLocked = (preview && preview[0] && preview[0] != '0') ? 1 : 0;
    }
#endif
#ifndef GX_LEAN_RELEASE
    if (previewLocked)
        ImGui::TextDisabled("Quality controls are locked by GX_LOW_GPU_PREVIEW.");
#endif
    ImGui::BeginDisabled(previewLocked != 0);
    //opencode: ApplyQualityPreset is runtime-safe (showcase.c cycles it
    //   live); the slider stages, Apply commits.
    int qp = gfx->state.qualityPreset;
    if (qp < 0) qp = 0;
    if (qp > 3) qp = 3;
    if (ImGui::SliderInt("preset (0-3)", &qp, 0, 3)) gfx->state.qualityPreset = qp;
    if (ImGui::Button("Apply preset")) {
        gX_RendererGFX_ApplyQualityPreset(gfx);
        gX_TraceLog(gX_LOG_INFO, "GfxEd: quality preset %d applied", qp);
    }
    const gX_I8 *filters[] = { "Point", "Bilinear", "Trilinear", "Anisotropic 4x", "Anisotropic 8x", "Anisotropic 16x" };
    int filter = gfx->state.textureFilter;
    if (filter < 0 || filter > 5) filter = 2;
    if (ImGui::Combo("texture filter", &filter, filters, 6)) {
        gfx->state.textureFilter = filter;
        gX_RendererGFX_Textures_ApplyFilter(gfx);
    }
    if (shaderVisible) {
        const gX_I8 *shaderQualities[] = { "Low", "Medium", "High" };
        int shaderQuality = gfx->state.shaderQuality;
        if (shaderQuality < 0 || shaderQuality > 2) shaderQuality = 0;
        if (ImGui::Combo("shader quality", &shaderQuality, shaderQualities, 3))
            gfx->state.shaderQuality = shaderQuality;
        ImGui::DragFloat("mipmap bias", &gfx->state.mipmapBias, 0.01f, -4.0f, 4.0f);
    }
    const gX_I8 *msaaLevels[] = { "Off", "2x", "4x", "8x" };
    int msaaIndex = gfx->state.msaaLevel == 2 ? 1 : (gfx->state.msaaLevel == 4 ? 2 : (gfx->state.msaaLevel == 8 ? 3 : 0));
    if (ImGui::Combo("MSAA", &msaaIndex, msaaLevels, 4))
        gfx->state.msaaLevel = msaaIndex == 1 ? 2 : (msaaIndex == 2 ? 4 : (msaaIndex == 3 ? 8 : 0));
    ImGui::TextDisabled("MSAA rebuilds the render target when changed; unsupported GL levels keep single-sample rendering.");
    if (auxVisible) {
        //ai: optional aux-target diet — smaller formats and unused depth removal.
        gX_I1 rtDiet = gfx->state.ENABLE_RT_DIET ? 1 : 0;
        if (ImGui::Checkbox("compressed aux targets (VRAM)", (bool *)&rtDiet)) {
            gfx->state.ENABLE_RT_DIET = rtDiet ? 1 : 0;
            gX_RendererGFX_RT_DietSet(gfx->state.ENABLE_RT_DIET);
        }
        ImGui::TextDisabled("Aux targets reload next frame; reflections/AO lose a little precision.");
        //ai: opt-in 4.3 point-shadow layering; the 3.3 path ignores the request.
        gX_I1 layered = gfx->state.ENABLE_LAYERED_SHADOWS ? 1 : 0;
        gX_I1 layeredSupported = (gX_GL.hasLayeredShadows && gX_GL.hasInstancing) ? 1 : 0;
        ImGui::BeginDisabled(!layeredSupported);
        if (ImGui::Checkbox("layered point shadows (4.3)", (bool *)&layered)) {
            gfx->state.ENABLE_LAYERED_SHADOWS = layered ? 1 : 0;
            if (!layeredSupported) gfx->state.ENABLE_LAYERED_SHADOWS = 0;
        }
        ImGui::EndDisabled();
        ImGui::TextDisabled(layeredSupported
            ? "One instanced pass writes all six point-light faces; no image change."
            : "Requires a 4.3 context (GX_GL43_CONTEXT=1); the 3.3 path stays legacy.");
    }
    ImGui::EndDisabled();
}

static gX_I0 gfx_toggles_panel(gX_RendererGFX *gfx) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"render_toggles",
            GX_SETTINGS_UI_ADVANCED)) return;
    if (!ImGui::CollapsingHeader("Toggles")) return;
    gX_I1 pp = renderer.state.usePP ? 1 : 0;
    if (ImGui::Checkbox("postprocess", (bool *)&pp))
        renderer.state.usePP = pp ? 1 : 0;
    gX_I1 compositor = renderer.state.useCompositor ? 1 : 0;
    if (ImGui::Checkbox("compositor", (bool *)&compositor))
        renderer.state.useCompositor = compositor;
    gX_I1 taa = gfx->state.ENABLE_TAA ? 1 : 0;
    if (ImGui::Checkbox("TAA", (bool *)&taa)) gfx->state.ENABLE_TAA = taa;
    if (taa) ImGui::DragFloat("taa blend", &gfx->taa.blendFactor, 0.01f, 0.0f, 1.0f);
    gX_I1 fxaa = gfx->state.ENABLE_FXAA ? 1 : 0;
    if (ImGui::Checkbox("FXAA", (bool *)&fxaa)) gfx->state.ENABLE_FXAA = fxaa;
    gX_I1 motionBlur = gfx->state.ENABLE_MOTION_BLUR ? 1 : 0;
    if (ImGui::Checkbox("motion blur", (bool *)&motionBlur))
        gfx->state.ENABLE_MOTION_BLUR = motionBlur;
    if (motionBlur) {
        ImGui::DragFloat("motion blur strength", &gfx->motionBlur.strength, 0.01f, 0.0f, 4.0f);
        ImGui::SliderInt("motion blur samples", &gfx->motionBlur.maxSamples, 1, 64);
    }
    gX_I1 dof = gfx->state.ENABLE_DOF ? 1 : 0;
    if (ImGui::Checkbox("depth of field", (bool *)&dof)) gfx->state.ENABLE_DOF = dof;
    if (dof) {
        ImGui::DragFloat("focal distance", &gfx->dof.focalDistance, 0.05f, 0.1f, 500.0f);
        ImGui::DragFloat("focal range", &gfx->dof.focalRange, 0.05f, 0.01f, 100.0f);
        ImGui::DragFloat("maximum blur radius", &gfx->dof.maxRadius, 0.1f, 0.0f, 32.0f);
    }
    gX_I1 splat = gfx->state.ENABLE_SPLAT ? 1 : 0;
    if (ImGui::Checkbox("procedural splat fixture (experimental)", (bool *)&splat))
        gfx->state.ENABLE_SPLAT = splat;
}

static gX_I0 gfx_ssao_panel(gX_RendererGFX *gfx) {
    gX_I1 basicVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"ssao",
        GX_SETTINGS_UI_BASIC);
    gX_I1 kernelVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"ssao_kernel",
        GX_SETTINGS_UI_ADVANCED);
    gX_I1 ssgiVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"ssgi",
        GX_SETTINGS_UI_EXPERT);
    if (!basicVisible || !ImGui::CollapsingHeader("SSAO / GTAO")) return;
    gX_I1 ssao = gfx->state.ENABLE_SSAO ? 1 : 0;
    if (ImGui::Checkbox("enable ambient occlusion", (bool *)&ssao))
        gfx->state.ENABLE_SSAO = ssao;
    gX_I1 gtao = gfx->ssao.useGTAO ? 1 : 0;
    if (ImGui::Checkbox("horizon-scan GTAO", (bool *)&gtao)) gfx->ssao.useGTAO = gtao;
    ImGui::DragFloat("radius", &gfx->ssao.radius, 0.01f, 0.01f, 10.0f);
    ImGui::DragFloat("bias", &gfx->ssao.bias, 0.001f, 0.0f, 0.5f, "%.4f");
    ImGui::DragFloat("strength", &gfx->ssao.strength, 0.01f, 0.0f, 8.0f);
    ImGui::DragFloat("thickness", &gfx->ssao.thickness, 0.01f, 0.01f, 10.0f);
    if (kernelVisible) {
        int kernel = gfx->ssao.kernelSize;
        if (kernel < 1) kernel = 1;
        if (kernel > 64) kernel = 64;
        if (ImGui::SliderInt("kernel size", &kernel, 1, 64)) gfx->ssao.kernelSize = kernel;
    }
    if (ssgiVisible) {
        gX_I1 ssgi = gfx->ssao.useSSGI ? 1 : 0;
        if (ImGui::Checkbox("SSGI (experimental)", (bool *)&ssgi)) gfx->ssao.useSSGI = ssgi;
        ImGui::DragFloat("SSGI intensity", &gfx->ssao.ssgiIntensity, 0.02f, 0.0f, 8.0f);
        ImGui::DragFloat("SSGI bounce gain", &gfx->ssao.ssgiBounceGain, 0.01f, 0.0f, 2.0f);
    }
}
gX_I0 gfx_editor_render_lab(gX_RendererGFX *gfx, gX_I8 *TextureScratch,
    gX_I32 TextureScratchCapacity,
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *),
    gX_I0 (*BrowseDetail)(void),
    const gX_I8 *(*Basename)(const gX_I8 *),
    gX_I1 (*FileExists)(const gX_I8 *))
{
    s_colorEdit = ColorEdit;
    s_browseDetail = BrowseDetail;
    s_basename = Basename;
    s_fileExists = FileExists;
    s_textureScratch = TextureScratch;
    s_textureScratchCapacity = TextureScratchCapacity;
    //ai: X2-01 — the render state is pure authored data; one before/after
    //   snapshot catches every toggle, template and tuning edit in this lab.
    gX_RendererGFX_State authoredBefore = gfx->state;
#ifndef GX_LEAN_RELEASE
    {
        static gX_I1 featureTestDone = 0;
        const gX_I8 *featureTest = getenv("GX_GFX_FEATURE_TEST");
        if (!featureTestDone && featureTest && featureTest[0]
            && featureTest[0] != '0') {
            for (gX_U32 i = 0; i < gX_RendererGFX_Feature_Count(); i++) {
                const gX_RendererGFX_FeatureInfo *info =
                    gX_RendererGFX_Feature_InfoAt(i);
                if (!info || !info->id || strcmp((const char *)info->id,
                        "bloom") != 0) continue;
                gX_RendererGFX_Feature_Set(gfx, i,
                    gX_RendererGFX_Feature_IsEnabled(gfx, i) ? 0 : 1);
                featureTestDone = 1;
                gX_TraceLog(gX_LOG_INFO, "GFX_FEATURE_TEST: toggled bloom");
                break;
            }
        }
    }
#endif
    gfx_ui_domain_selector(GX_SETTINGS_UI_DOMAIN_RENDER,
        "detail##render", &settings.uiLevelRender);
    gfx_look_panel(gfx);
    gfx_ssao_panel(gfx);
    gfx_shader_tuning_panel(gfx);
    gfx_features_panel(gfx);
    gfx_quality_panel(gfx);
    gfx_toggles_panel(gfx);
    if (memcmp(&authoredBefore, &gfx->state, sizeof(authoredBefore)) != 0)
        gX_Tools_Gfx_MarkEdited();
}

#endif //gX_ENABLE_RENDERER
