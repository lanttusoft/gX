/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_material_panel.cpp]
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

//ai: GX-I194 — model material preset/browser and map tuning split out of
//    gfx_editor.cpp. Search text, selection and editor helpers stay
//    caller-owned through GfxModelMaterialPanelContext.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "model_material_panel.h"
#include "gfx_editor_ui.h"
#include "../../renderer/gfx.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <string.h>

static gX_I8 *s_materialSearch;
static gX_I32 s_materialSearchCapacity;
static gX_I32 s_selectedModel = -1;
static gX_I0 (*s_makePlanarMirror)(gX_RendererGFX *, gX_RendererGFX_Model *);
static gX_I1 (*s_colorEdit)(const gX_I8 *, gX_Color *);
static gX_I1 (*s_textSearchMatches)(const gX_I8 *, const gX_I8 *);
static gX_I0 (*s_textureCombo)(const gX_I8 *, gX_RendererGFX *, gX_I32 *,
    gX_I32, gX_I32, gX_I32, gX_I32);
static gX_I8 *s_normalScratch;
static gX_I32 s_normalScratchCapacity;
static gX_I0 (*s_modelReload)(gX_RendererGFX *, gX_RendererGFX_Model *);
static gX_I0 (*s_textureSlots)(gX_RendererGFX *, gX_RendererGFX_Model *);
static gX_I0 (*s_injectNormal)(gX_RendererGFX *, gX_RendererGFX_Model *);
static gX_I32 s_glossTarget;
static gX_I32 s_lightmapTarget;

static gX_I0 gfx_model_material_preset(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, gX_I32 preset) {
    if (!gfx || !model) return;
    model->params.usePBR = 1;
    model->params.lightingModel = gX_LIGHTING_MODEL_PBR;
    model->params.enableReflections = preset == 1 ? 0 : 1;
    model->params.planarReflection = 0;
    model->params.nonPlanarReflection = 0;
    //ai: a material preset changes the surface response, not the authored
    //    normal-map assignment; clearing it here hid normal detail on Gold.
    model->params.albedo = 1.0f;
    model->params.specularColor = (gX_F32v3){1.0f, 1.0f, 1.0f};
    model->params.shininess = 32.0f;
    model->params.enableBlending = 0;
    model->params.blendOpacity = 1.0f;
    model->params.enableRefraction = 0;
    model->params.refractiveIndex = 1.5f;
    model->params.colorTransmission = 0;
    model->params.transmissionTintStrength = 1.0f;
    model->params.emissiveFactor = 0.0f;
    model->params.emissiveColor = (gX_Color){0, 0, 0, 255};
    if (preset == 0) {
        model->params.metalness = 1.0f;
        model->params.roughness = 0.02f;
    } else if (preset == 1) {
        model->params.metalness = 0.0f;
        model->params.roughness = 0.75f;
        model->params.albedoTint = (gX_Color){190, 205, 225, 255};
    } else if (preset == 3) {
        //opencode: Y2K glass — matches the validated showcase-y2k glass
        //   sphere (blend + refraction); clears neon emission branch-locally.
        model->params.metalness = 0.10f;
        model->params.roughness = 0.12f;
        model->params.albedoTint = (gX_Color){180, 240, 255, 255};
        model->params.emissiveFactor = 0.0f;
        model->params.emissiveColor = (gX_Color){0, 0, 0, 255};
        model->params.enableBlending = 1;
        model->params.blendOpacity = 0.34f;
        model->params.enableRefraction = 1;
        model->params.refractiveIndex = 1.5f;
        //ai: glass must carry its color into the refracted background; the
        //    default transmission-off flag was why the tint looked ignored.
        model->params.colorTransmission = 1;
        model->params.transmissionTintStrength = 0.6f;
    } else if (preset == 4) {
        //opencode: brushed steel — metal tint, medium roughness.
        model->params.metalness = 0.90f;
        model->params.roughness = 0.35f;
        model->params.albedoTint = (gX_Color){175, 182, 188, 255};
        model->params.enableReflections = 0;
    } else if (preset == 5) {
        //ai: gold is a pure metal: F0/base tint is the measured linear gold
        //    (~1.0/0.766/0.336); it needs environment IBL to read gold.
        model->params.metalness = 1.0f;
        model->params.roughness = 0.26f;
        model->params.albedoTint = (gX_Color){255, 196, 88, 255};
        model->params.enableReflections = 0;
    } else if (preset == 6) {
        //opencode: copper — warm metal.
        model->params.metalness = 1.0f;
        model->params.roughness = 0.30f;
        model->params.albedoTint = (gX_Color){220, 120, 80, 255};
        model->params.enableReflections = 0;
    } else if (preset == 7) {
        //opencode: painted plastic — dielectric with a broad highlight.
        model->params.metalness = 0.0f;
        model->params.roughness = 0.35f;
        model->params.albedoTint = (gX_Color){110, 165, 215, 255};
        model->params.enableReflections = 0;
    } else if (preset == 8) {
        //opencode: concrete — rough dielectric.
        model->params.metalness = 0.0f;
        model->params.roughness = 0.95f;
        model->params.albedoTint = (gX_Color){150, 145, 135, 255};
        model->params.enableReflections = 0;
    } else {
        model->params.metalness = 0.25f;
        model->params.roughness = 0.18f;
        model->params.emissiveFactor = 2.5f;
        model->params.emissiveColor = (gX_Color){255, 40, 180, 255};
        model->params.albedoTint = (gX_Color){255, 80, 220, 255};
    }
    if (model->params.enableReflections) gfx->state.ENABLE_REFLECTIONS = 1;
}

static gX_I0 gfx_model_material_browser(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model) {
    if (ImGui::Button("Browse materials...")) {
        s_materialSearch[0] = 0;
        ImGui::OpenPopup("GFX Material Browser");
    }
    if (!ImGui::BeginPopupModal("GFX Material Browser", NULL,
            ImGuiWindowFlags_AlwaysAutoResize)) return;
    ImGui::TextWrapped("Apply a material to model %d only. Reflection presets enable the global renderer gate but do not mark other models reflective.",
        s_selectedModel);
    ImGui::InputTextWithHint("##gfxMaterialSearch", "Search material presets...",
        s_materialSearch, (size_t)s_materialSearchCapacity);
    static const gX_I8 *names[] = {"Mirror", "Matte", "Neon", "Glass",
        "Brushed steel", "Gold", "Copper", "Painted plastic", "Concrete"};
    static const gX_I8 *descriptions[] = {
        "Polished metal with the current albedo tint and environment reflection.",
        "Soft, non-reflective PBR surface.",
        "Pink emissive PBR surface with environment reflection.",
        "Cyan tinted blend with refraction and environment reflection.",
        "Cool metal with a medium roughness highlight.",
        "Measured gold metal; enable environment light to read gold.",
        "Warm red metal with a broader highlight.",
        "Dielectric paint with a broad, soft highlight.",
        "Rough dielectric surface for floors and walls."};
    static const ImVec4 swatches[] = {
        ImVec4(0.78f, 0.82f, 0.88f, 1.0f),
        ImVec4(0.55f, 0.62f, 0.72f, 1.0f),
        ImVec4(1.0f, 0.12f, 0.65f, 1.0f),
        ImVec4(0.45f, 0.88f, 1.0f, 0.55f),
        ImVec4(0.69f, 0.72f, 0.74f, 1.0f),
        ImVec4(1.0f, 0.75f, 0.31f, 1.0f),
        ImVec4(0.86f, 0.47f, 0.31f, 1.0f),
        ImVec4(0.43f, 0.65f, 0.84f, 1.0f),
        ImVec4(0.59f, 0.57f, 0.53f, 1.0f)};
    if (ImGui::BeginTable("GfxMaterialCards", 2,
            ImGuiTableFlags_BordersInnerV | ImGuiTableFlags_BordersInnerH
                | ImGuiTableFlags_SizingStretchSame)) {
        gX_U32 matching = 0;
        for (gX_I32 preset = 0; preset < 9; preset++) {
            if (!s_textSearchMatches(names[preset], s_materialSearch)
                && !s_textSearchMatches(descriptions[preset], s_materialSearch)) continue;
            matching++;
            ImGui::TableNextColumn();
            ImGui::PushID(preset);
            ImGui::ColorButton("##materialSwatch", swatches[preset],
                ImGuiColorEditFlags_NoTooltip, ImVec2(34.0f, 34.0f));
            ImGui::SameLine();
            ImGui::BeginGroup();
            ImGui::Text("%s", names[preset]);
            ImGui::TextWrapped("%s", descriptions[preset]);
            if (ImGui::Button("Apply material")) {
                gfx_model_material_preset(gfx, model, preset);
                ImGui::CloseCurrentPopup();
            }
            ImGui::EndGroup();
            ImGui::PopID();
        }
        ImGui::EndTable();
        if (matching == 0) ImGui::TextDisabled("No material presets match this search.");
    }
    ImGui::Separator();
    ImGui::TextWrapped("Planar mirror fits a best-fit plane through the selected model's transformed mesh and uses a polished reflective material.");
    ImGui::BeginDisabled(!model->loaded);
    if (ImGui::Button("Make planar mirror")) {
        s_makePlanarMirror(gfx, model);
        ImGui::CloseCurrentPopup();
    }
    ImGui::EndDisabled();
    if (!model->loaded) ImGui::TextDisabled("Wait for the model mesh to finish loading.");
    ImGui::SameLine();
    if (ImGui::Button("Close")) ImGui::CloseCurrentPopup();
    ImGui::EndPopup();
}

static gX_I0 gfx_model_map_tuning_panel(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_MATERIALS,
            (const gX_I8 *)"map_tuning", GX_SETTINGS_UI_EXPERT)) return;
    if (!ImGui::CollapsingHeader("Map tuning")) return;
    gX_I1 albedo = model->params.hasAlbedoMap ? 1 : 0;
    if (ImGui::Checkbox("albedo map", (bool *)&albedo)) model->params.hasAlbedoMap = albedo;
    ImGui::DragFloat("albedo factor", &model->params.albedoMapFactor, 0.01f, 0.0f, 4.0f);
    ImGui::DragFloat2("albedo UV scale", (float *)&model->params.albedoMapScale, 0.05f, 0.01f, 100.0f);
    ImGui::DragFloat2("albedo UV offset", (float *)&model->params.albedoMapOffset, 0.01f, -10.0f, 10.0f);

    gX_I1 metalness = model->params.hasMetalnessMap ? 1 : 0;
    if (ImGui::Checkbox("metalness map", (bool *)&metalness)) model->params.hasMetalnessMap = metalness;
    ImGui::DragFloat("metalness factor", &model->params.metalnessMapFactor, 0.01f, 0.0f, 2.0f);
    ImGui::DragFloat2("metalness UV scale", (float *)&model->params.metalnessMapScale, 0.05f, 0.01f, 100.0f);
    ImGui::DragFloat2("metalness UV offset", (float *)&model->params.metalnessMapOffset, 0.01f, -10.0f, 10.0f);

    gX_I1 roughness = model->params.hasRoughnessMap ? 1 : 0;
    if (ImGui::Checkbox("roughness map", (bool *)&roughness)) model->params.hasRoughnessMap = roughness;
    ImGui::DragFloat("roughness factor", &model->params.roughnessMapFactor, 0.01f, 0.0f, 2.0f);
    ImGui::DragFloat2("roughness UV scale", (float *)&model->params.roughnessMapScale, 0.05f, 0.01f, 100.0f);
    ImGui::DragFloat2("roughness UV offset", (float *)&model->params.roughnessMapOffset, 0.01f, -10.0f, 10.0f);

    gX_I1 ao = model->params.hasAoMap ? 1 : 0;
    if (ImGui::Checkbox("occlusion map", (bool *)&ao)) model->params.hasAoMap = ao;
    ImGui::DragFloat("occlusion map factor", &model->params.aoMapFactor, 0.01f, 0.0f, 2.0f);
    ImGui::DragFloat2("occlusion UV scale", (float *)&model->params.aoMapScale, 0.05f, 0.01f, 100.0f);
    ImGui::DragFloat2("occlusion UV offset", (float *)&model->params.aoMapOffset, 0.01f, -10.0f, 10.0f);

    gX_I1 height = model->params.hasHeightMap ? 1 : 0;
    if (ImGui::Checkbox("height map", (bool *)&height)) model->params.hasHeightMap = height;
    ImGui::DragFloat("height factor", &model->params.heightMapFactor, 0.01f, 0.0f, 2.0f);
    ImGui::DragFloat2("height UV scale", (float *)&model->params.heightMapScale, 0.05f, 0.01f, 100.0f);
    ImGui::DragFloat2("height UV offset", (float *)&model->params.heightMapOffset, 0.01f, -10.0f, 10.0f);
    const gX_I8 *parallaxModes[] = { "Simple", "Steep + POM", "POM + self-shadow" };
    int parallaxMode = model->params.parallaxMode;
    if (parallaxMode < 0 || parallaxMode > 2) parallaxMode = 2;
    if (ImGui::Combo("parallax mode", &parallaxMode, parallaxModes, 3))
        model->params.parallaxMode = parallaxMode;

    gX_I1 emission = model->params.hasEmissiveMap ? 1 : 0;
    if (ImGui::Checkbox("emission map", (bool *)&emission)) model->params.hasEmissiveMap = emission;
    ImGui::DragFloat("emission map factor", &model->params.emissiveMapFactor, 0.02f, 0.0f, 8.0f);
    ImGui::DragFloat2("emission UV scale", (float *)&model->params.emissiveMapScale, 0.05f, 0.01f, 100.0f);
    ImGui::DragFloat2("emission UV offset", (float *)&model->params.emissiveMapOffset, 0.01f, -10.0f, 10.0f);

    gX_I1 gloss = model->params.hasGlossMap ? 1 : 0;
    if (ImGui::Checkbox("gloss map", (bool *)&gloss)) model->params.hasGlossMap = gloss;
    ImGui::DragFloat("gloss factor", &model->params.glossMapFactor, 0.01f, 0.0f, 2.0f);
    s_textureCombo("gloss texture", gfx, &model->params.glossMapID,
        s_glossTarget, s_selectedModel, -1, -1);

    gX_I1 lightmap = model->params.hasLightmap ? 1 : 0;
    if (ImGui::Checkbox("static lightmap", (bool *)&lightmap)) model->params.hasLightmap = lightmap;
    ImGui::DragFloat("lightmap strength", &model->params.lightmapStrength, 0.01f, 0.0f, 8.0f);
    ImGui::DragFloat2("lightmap UV scale", (float *)&model->params.lightmapScale, 0.05f, 0.01f, 100.0f);
    ImGui::DragFloat2("lightmap UV offset", (float *)&model->params.lightmapOffset, 0.01f, -10.0f, 10.0f);
    s_textureCombo("lightmap texture", gfx, &model->params.lightmapID,
        s_lightmapTarget, s_selectedModel, -1, -1);
}

gX_I0 gfx_editor_model_material_section(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, const GfxModelMaterialPanelContext *Context)
{
    if (!Context) return;
    s_materialSearch = Context->MaterialSearch;
    s_materialSearchCapacity = Context->MaterialSearchCapacity;
    s_selectedModel = Context->SelectedModel ? *Context->SelectedModel : -1;
    s_makePlanarMirror = Context->MakePlanarMirror;
    s_colorEdit = Context->ColorEdit;
    s_textSearchMatches = Context->TextSearchMatches;
    s_textureCombo = Context->TextureCombo;
    s_glossTarget = Context->GlossTarget;
    s_lightmapTarget = Context->LightmapTarget;
    s_normalScratch = Context->NormalTextureScratch;
    s_normalScratchCapacity = Context->NormalTextureScratchCapacity;
    s_modelReload = Context->ModelReload;
    s_textureSlots = Context->TextureSlotsPanel;
    s_injectNormal = Context->InjectNormal;
    if (ImGui::CollapsingHeader("Material")) {
        gfx_ui_domain_selector(GX_SETTINGS_UI_DOMAIN_MATERIALS,
            "detail##materials", &settings.uiLevelMaterials);
        //ai: GX-I126 — one canonical per-model selector; absent is legacy.
        int authoredModel = model->params.lightingModel;
        int lightingChoice = authoredModel < 0 ? 0 : authoredModel + 1;
        const char *lightingModels[] = {
            "Legacy (scene)", "Unlit", "Flat", "Gouraud", "Phong", "PBR"
        };
        if (ImGui::Combo("lighting model", &lightingChoice,
                lightingModels, 6))
            model->params.lightingModel = lightingChoice - 1;
        if (model->params.lightingModel == gX_LIGHTING_MODEL_PBR
            && gfx->state.shaderQuality < 1)
            ImGui::TextDisabled("PBR renders as Phong at Low quality.");
        if (model->params.lightingModel < 0)
            ImGui::TextDisabled("Legacy alias: usePBR=%d",
                model->params.usePBR ? 1 : 0);
        ImGui::DragFloat("albedo", &model->params.albedo, 0.01f, 0.0f, 2.0f);
        s_colorEdit("albedo tint", &model->params.albedoTint);
        gX_I1 topTint = model->params.useTopTint ? 1 : 0;
        if (ImGui::Checkbox("top-face tint", (bool *)&topTint)) {
            model->params.useTopTint = topTint ? 1 : 0;
            //ai: vertex-color injection happens at load; reload so enabling
            //    or clearing the override is visible immediately.
            s_modelReload(gfx, model);
        }
        if (model->params.useTopTint) {
            s_colorEdit("top tint", &model->params.albedoTintTop);
            if (ImGui::IsItemDeactivatedAfterEdit())
                s_modelReload(gfx, model);
        }
        gX_I1 pbrUi = (model->params.lightingModel == gX_LIGHTING_MODEL_PBR)
            || (model->params.lightingModel < 0 && model->params.usePBR);
        if (pbrUi) {
            ImGui::DragFloat("metalness", &model->params.metalness, 0.01f, 0.0f, 1.0f);
            ImGui::DragFloat("roughness", &model->params.roughness, 0.01f, 0.0f, 1.0f);
            ImGui::DragFloat("ambient occlusion", &model->params.ao, 0.01f, 0.0f, 1.0f);
        } else {
            ImGui::DragFloat("shininess", &model->params.shininess, 1.0f, 0.0f, 512.0f);
        }
        ImGui::DragFloat3("specular color", (float *)&model->params.specularColor, 0.01f, 0.0f, 1.0f);
        gX_I1 em = model->params.hasEmissiveMap ? 1 : 0;
        if (ImGui::Checkbox("emissive map", (bool *)&em)) model->params.hasEmissiveMap = em ? 1 : 0;
        ImGui::DragFloat("emissive factor", &model->params.emissiveFactor, 0.02f, 0.0f, 8.0f);
        s_colorEdit("emissive color", &model->params.emissiveColor);
        gX_I1 colorTransmission = model->params.colorTransmission ? 1 : 0;
        if (ImGui::Checkbox("colored transmission", (bool *)&colorTransmission)) {
            model->params.colorTransmission = colorTransmission ? 1 : 0;
        }
        if (model->params.colorTransmission) {
            ImGui::DragFloat("transmission tint", &model->params.transmissionTintStrength,
                0.01f, 0.0f, 1.0f);
        }
        ImGui::TextDisabled("Tints the refracted background; requires refraction.");
        ImGui::InputText("emissive material filter", model->params.emissiveMaterial,
            sizeof(model->params.emissiveMaterial));
        ImGui::TextDisabled("Optional material-name substring; empty applies the model-level emissive values.");
        gfx_model_material_browser(gfx, model);
    }
    s_textureSlots(gfx, model);
    gfx_model_map_tuning_panel(gfx, model);
    if (ImGui::CollapsingHeader("Normal map")) {
        gX_I1 normal = model->params.hasNormalMap ? 1 : 0;
        if (ImGui::Checkbox("use normal map", (bool *)&normal)) model->params.hasNormalMap = normal ? 1 : 0;
        ImGui::DragFloat("normal strength", &model->params.normalMapFactor, 0.02f, 0.0f, 2.0f);
        ImGui::DragFloat2("UV scale", (float *)&model->params.normalMapScale, 0.05f, 0.01f, 100.0f);
        ImGui::DragFloat2("UV offset", (float *)&model->params.normalMapOffset, 0.01f, -10.0f, 10.0f);
        ImGui::PushItemWidth(-FLT_MIN);
        ImGui::InputText("texture path", s_normalScratch, (size_t)s_normalScratchCapacity);
        ImGui::PopItemWidth();
        if (ImGui::Button("Inject normal texture")) s_injectNormal(gfx, model);
        ImGui::SameLine();
        if (ImGui::Button("Clear injected texture")) {
            model->params.injectedNormalMapID = -1;
            model->params.hasNormalMap = 0;
        }
        ImGui::TextDisabled("injected texture id: %d", model->params.injectedNormalMapID);
    }
    if (Context->SelectedModel) *Context->SelectedModel = s_selectedModel;
}

gX_I0 gfx_editor_model_material_preset(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, gX_I32 preset)
{
    gfx_model_material_preset(gfx, model, preset);
}

gX_I0 gfx_editor_model_material_browser(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, const GfxModelMaterialPanelContext *Context)
{
    if (!Context) return;
    s_materialSearch = Context->MaterialSearch;
    s_materialSearchCapacity = Context->MaterialSearchCapacity;
    s_selectedModel = Context->SelectedModel ? *Context->SelectedModel : -1;
    s_makePlanarMirror = Context->MakePlanarMirror;
    s_colorEdit = Context->ColorEdit;
    s_textSearchMatches = Context->TextSearchMatches;
    s_textureCombo = Context->TextureCombo;
    s_glossTarget = Context->GlossTarget;
    s_lightmapTarget = Context->LightmapTarget;
    gfx_model_material_browser(gfx, model);
    if (Context->SelectedModel) *Context->SelectedModel = s_selectedModel;
}

gX_I0 gfx_editor_model_map_tuning(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, const GfxModelMaterialPanelContext *Context)
{
    if (!Context) return;
    s_materialSearch = Context->MaterialSearch;
    s_materialSearchCapacity = Context->MaterialSearchCapacity;
    s_selectedModel = Context->SelectedModel ? *Context->SelectedModel : -1;
    s_makePlanarMirror = Context->MakePlanarMirror;
    s_colorEdit = Context->ColorEdit;
    s_textSearchMatches = Context->TextSearchMatches;
    s_textureCombo = Context->TextureCombo;
    s_glossTarget = Context->GlossTarget;
    s_lightmapTarget = Context->LightmapTarget;
    gfx_model_map_tuning_panel(gfx, model);
    if (Context->SelectedModel) *Context->SelectedModel = s_selectedModel;
}

#endif //gX_ENABLE_RENDERER
