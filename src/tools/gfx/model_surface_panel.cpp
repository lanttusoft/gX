/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_surface_panel.cpp]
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

//ai: GX-I194 — model surface/reflection panel split out of gfx_editor.cpp.
//    Selection, planar-fit state and reflection services stay caller-owned
//    through GfxModelSurfacePanelContext.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "model_surface_panel.h"
#include "surface_panels.h"
#include "gfx_editor_ui.h"
#include "../../renderer/gfx.h"
#ifndef GX_LEAN_RELEASE
#include "../../renderer/gfx/glb_loader.h"
#endif
#include "../../main.h"
#include "../../input.h"
#include "../imgui/imgui.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

static gX_I32 s_planarFitModel = -1;
static gX_F32 s_planarFitRatio = -1.0f;
static gX_I32 s_selectedModel = -1;
static gX_RendererGFX_Model *(*s_modelAt)(gX_RendererGFX *, gX_I32);
static const gX_I8 *(*s_basename)(const gX_I8 *);
static gX_I1 (*s_generateReflectionPlane)(gX_RendererGFX_Model *);
static gX_I0 (*s_makePlanarMirror)(gX_RendererGFX *, gX_RendererGFX_Model *);
static gX_I32 (*s_reflectionMode)(const gX_RendererGFX_Model *);
static gX_I0 (*s_reflectionModeSet)(gX_RendererGFX *, gX_RendererGFX_Model *, gX_I32);
static gX_I0 (*s_reflectionNormalFlip)(gX_RendererGFX_Model *);
static gX_I0 (*s_reflectionPlaneFollowSet)(gX_RendererGFX_Model *, gX_I1);
static gX_I0 (*s_reflectionWarnings)(gX_RendererGFX *, gX_RendererGFX_Model *, gX_I32);
static gX_I0 (*s_modelReload)(gX_RendererGFX *, gX_RendererGFX_Model *);
static gX_I0 (*s_selectionSync)(gX_RendererGFX *);
static gX_I0 (*s_textDisabled)(const gX_I8 *);
static gX_I1 (*s_colorEdit)(const gX_I8 *, gX_Color *);

static gX_I0 gfx_model_surface_panel(gX_RendererGFX *gfx) {
    s_selectionSync(gfx);
    //ai: trace allowed sections even before a model is selected, so the Basic
    //   gate can pin the reflection surface without requiring scene input.
    gX_I1 basicReflection = gfx_ui_domain_section(
        GX_SETTINGS_UI_DOMAIN_MATERIALS, (const gX_I8 *)"reflection_basic",
        GX_SETTINGS_UI_BASIC);
    gX_I1 advancedReflection = gfx_ui_domain_section(
        GX_SETTINGS_UI_DOMAIN_MATERIALS, (const gX_I8 *)"reflection_advanced",
        GX_SETTINGS_UI_ADVANCED);
    gX_I1 surfaceAdvanced = gfx_ui_domain_section(
        GX_SETTINGS_UI_DOMAIN_MATERIALS, (const gX_I8 *)"surface_advanced",
        GX_SETTINGS_UI_ADVANCED);
    gX_RendererGFX_Model *model = s_modelAt(gfx, s_selectedModel);
    if (!model) {
        ImGui::TextDisabled("Select a model in the Scene panel to edit its surface.");
        return;
    }
    ImGui::TextDisabled("Surface controls for %d: %s", s_selectedModel,
        s_basename(model->path));
#ifndef GX_LEAN_RELEASE
    if (model->loaded && model->glbData) {
        gX_I1 staticLightmap = model->params.hasLightmap
            && model->params.lightmapID >= 0;
        if (staticLightmap && model->glbData->hasLightmapUV2)
            ImGui::TextDisabled("Lighting: dynamic preview + static lightmap configured (source UV2)");
        else if (staticLightmap)
            ImGui::TextDisabled("Lighting: dynamic preview (lightmap configured; source has no UV2)");
        else if (model->glbData->hasLightmapUV2)
            ImGui::TextDisabled("Lighting: dynamic preview (source UV2 available; no lightmap configured)");
        else
            ImGui::TextDisabled("Lighting: dynamic preview (no source UV2; live lights only)");
    }
#endif
    const gX_I8 *reflectTrace = getenv("GX_GFX_REFLECT_TRACE");
    const gX_I8 *reflectFocus = getenv("GX_GFX_REFLECT_FOCUS");
    static const gX_I8 *reflectionModes[] = {
        "Off (plain object)", "Environment", "Planar + SSR", "Planar only",
        "Curved + SSR", "Curved only", "SSR only", "Environment + SSR"};
    //ai: Basic exposes one owner plus its fallback; the eight-way matrix stays Advanced.
    static const gX_I8 *basicReflectionModes[] = {
        "None", "Environment", "Planar mirror", "Screen-space"};
    //ai: Screen-space maps to SSR-only; direct environment is not additive.
    static const gX_I32 basicReflectionValues[] = {0, 1, 3, 6};
    int reflectionMode = s_reflectionMode(model);
    gX_I32 basicReflectionIndex = -1;
    for (gX_I32 bi = 0; bi < 4; bi++)
        if (basicReflectionValues[bi] == reflectionMode)
            basicReflectionIndex = bi;
    if (reflectFocus && reflectFocus[0] && reflectFocus[0] != '0'
        && maindata.frameCount <= 30)
        ImGui::SetScrollHereY(0.0f);
    if (basicReflection && !advancedReflection) {
        ImGui::BeginDisabled(!model->loaded);
        if (ImGui::BeginCombo("reflection", basicReflectionIndex >= 0
                ? basicReflectionModes[basicReflectionIndex]
                : "Advanced mode active")) {
            for (gX_I32 bi = 0; bi < 4; bi++) {
                if (ImGui::Selectable(basicReflectionModes[bi],
                        bi == basicReflectionIndex))
                    s_reflectionModeSet(gfx, model,
                        basicReflectionValues[bi]);
            }
            ImGui::EndCombo();
        }
        ImGui::EndDisabled();
        //ai: the Basic gate pins this selector's presence and its rect.
        if (reflectTrace && reflectTrace[0] && reflectTrace[0] != '0'
            && (ImGui::GetFrameCount() % 30u) == 0u) {
            ImVec2 tmin = ImGui::GetItemRectMin();
            ImVec2 tmax = ImGui::GetItemRectMax();
            gX_TraceLog(gX_LOG_INFO,
                "GFX_REFLECT_BASIC_MODE: rect=(%.0f,%.0f,%.0f,%.0f)",
                tmin.x, tmin.y, tmax.x, tmax.y);
        }
        if (basicReflectionIndex < 0)
            s_textDisabled(
                "An Advanced reflection mode is active. Choose a Basic mode to simplify this surface.");
        s_textDisabled(
            "Planar uses an exact mirror; Screen-space falls back to Environment on a miss.");
        if (!model->loaded)
            ImGui::TextDisabled("Reflection modes require a loaded model mesh.");
        s_reflectionWarnings(gfx, model, reflectionMode);
        ImGui::BeginDisabled(!model->loaded);
        if (ImGui::Button("Make planar mirror", ImVec2(-FLT_MIN, 0.0f)))
            s_makePlanarMirror(gfx, model);
        ImGui::EndDisabled();
    }
    if (advancedReflection) {
        gX_I1 excludeFromPlanarCapture = model->params.excludeFromPlanarCapture ? 1 : 0;
        if (ImGui::Checkbox("exclude from planar capture", (bool *)&excludeFromPlanarCapture)) {
            model->params.excludeFromPlanarCapture = excludeFromPlanarCapture;
            gX_RendererGFX_TAA_Reset(gfx);
        }
        s_textDisabled(
            "Use on backing geometry that occludes the mirror view.");
        ImGui::BeginDisabled(!model->loaded);
        if (ImGui::BeginCombo("reflection mode", reflectionModes[reflectionMode])) {
            for (gX_I32 mi = 0; mi < 8; mi++) {
                if (ImGui::Selectable(reflectionModes[mi], mi == reflectionMode))
                    s_reflectionModeSet(gfx, model, mi);
                if (reflectTrace && reflectTrace[0] && reflectTrace[0] != '0'
                    && (ImGui::GetFrameCount() % 30u) == 0u) {
                    ImVec2 tmin = ImGui::GetItemRectMin();
                    ImVec2 tmax = ImGui::GetItemRectMax();
                    gX_TraceLog(gX_LOG_INFO,
                        "GFX_REFLECT_OPT: name=%s rect=(%.0f,%.0f,%.0f,%.0f)",
                        reflectionModes[mi], tmin.x, tmin.y, tmax.x, tmax.y);
                }
            }
            ImGui::EndCombo();
        }
        ImGui::EndDisabled();
        //ai: trace the combo before any following widget changes the last-item rect.
        if (reflectTrace && reflectTrace[0] && reflectTrace[0] != '0'
            && (ImGui::GetFrameCount() % 30u) == 0u) {
            ImVec2 tmin = ImGui::GetItemRectMin();
            ImVec2 tmax = ImGui::GetItemRectMax();
            gX_TraceLog(gX_LOG_INFO,
                "GFX_REFLECT_MODE: rect=(%.0f,%.0f,%.0f,%.0f)",
                tmin.x, tmin.y, tmax.x, tmax.y);
        }
        if (model->params.planarReflection) {
            ImGui::SliderFloat("planar strength",
                &model->params.planarReflectionStrength, 0.0f, 1.0f, "%.2f");
            if (ImGui::IsItemDeactivatedAfterEdit())
                gX_RendererGFX_TAA_Reset(gfx);
            s_textDisabled(
                "0 = the surface's own material, 1 = full planar mirror.");
        }
        if (!model->loaded)
            ImGui::TextDisabled("Reflection modes require a loaded model mesh.");
        s_textDisabled(
            "Off (plain object) disables this model's mirror/SSR reflections; its material settings and other mirrors stay active.");
        s_reflectionWarnings(gfx, model, reflectionMode);
        gX_I1 receiveSSR = model->params.receiveSSR ? 1 : 0;
        if (ImGui::Checkbox("receive SSR (this model)", (bool *)&receiveSSR)) {
            model->params.receiveSSR = receiveSSR ? 1 : 0;
            if (receiveSSR) gfx->state.ENABLE_SSR = 1;
            gX_RendererGFX_TAA_Reset(gfx);
        }
        s_textDisabled(
            "SSR is a separate global effect; this switch controls reception "
            "for this model.");
        if (ImGui::Button("SSR only on this model")) {
            s_reflectionModeSet(gfx, model, 6);
            for (gX_U32 mi = 0; mi < gfx->models.amount; mi++) {
                if (mi == (gX_U32)s_selectedModel) continue;
                gX_RendererGFX_Model *candidate = s_modelAt(gfx, (gX_I32)mi);
                if (candidate) candidate->params.receiveSSR = 0;
            }
            gfx->state.ENABLE_SSR = 1;
        }
        ImGui::BeginDisabled(!model->loaded);
        if (ImGui::Button("Make planar mirror", ImVec2(-FLT_MIN, 0.0f)))
            s_makePlanarMirror(gfx, model);
        if (ImGui::Button("Generate best-fit plane", ImVec2(-FLT_MIN, 0.0f))) {
            s_generateReflectionPlane(model);
            gX_RendererGFX_TAA_Reset(gfx);
        }
        if (ImGui::Button("Flip plane normal", ImVec2(-FLT_MIN, 0.0f))) {
            s_reflectionNormalFlip(model);
            gX_RendererGFX_TAA_Reset(gfx);
        }
        ImGui::EndDisabled();
        s_textDisabled(
            "Best-fit uses transformed mesh vertices. Flipping the normal "
            "preserves the plane.");
        if (s_planarFitModel == s_selectedModel && s_planarFitRatio >= 0.0f) {
            ImGui::TextDisabled("Plane fit thickness ratio: %.4f (0 = flat)", s_planarFitRatio);
            if (s_planarFitRatio > 0.12f)
                ImGui::TextColored(ImVec4(1.0f, 0.65f, 0.25f, 1.0f),
                    "This model is volumetric; planar reflection is an approximation.");
        } else {
            s_textDisabled(
                "Generate a plane to check whether this mesh is flat enough.");
        }
        gX_I1 followsModel = model->params.reflectionPlaneFollowsModel ? 1 : 0;
        if (ImGui::Checkbox("plane follows model rotation", (bool *)&followsModel)) {
            s_reflectionPlaneFollowSet(model, followsModel);
            gX_RendererGFX_TAA_Reset(gfx);
        }
        const gX_I8 *followFocus = getenv("GX_GFX_REFLECT_FOLLOW_FOCUS");
        if (followFocus && followFocus[0] && followFocus[0] != '0'
            && maindata.frameCount >= 150)
            ImGui::SetScrollHereY(0.0f);
        if (reflectTrace && reflectTrace[0] && reflectTrace[0] != '0'
            && (ImGui::GetFrameCount() % 30u) == 0u) {
            ImVec2 tmin = ImGui::GetItemRectMin();
            ImVec2 tmax = ImGui::GetItemRectMax();
            gX_TraceLog(gX_LOG_INFO,
                "GFX_REFLECT_FOLLOW: rect=(%.0f,%.0f,%.0f,%.0f)",
                tmin.x, tmin.y, tmax.x, tmax.y);
        }
        s_textDisabled(
            "When enabled, the plane normal is model-local and its origin follows the model position.");
        ImGui::DragFloat(model->params.reflectionPlaneFollowsModel
                ? "model-local plane offset" : "world plane distance",
            &model->params.reflectionPlaneHeight, 0.05f, -100.0f, 100.0f);
        ImGui::DragFloat3("reflection normal", (float *)&model->params.reflectionNormal, 0.02f, -1.0f, 1.0f);
        ImGui::DragFloat("wave amplitude", &model->params.waveAmplitude, 0.01f, 0.0f, 2.0f);
        if (model->params.planarReflection) {
            static const gX_I8 *pairModes[] = {"Off", "Plane A", "Plane B"};
            gX_I32 pair = model->params.mirrorPair;
            if (pair < 0 || pair > 2) pair = 0;
            if (ImGui::Combo("two-mirror pair", &pair, pairModes, 3))
                model->params.mirrorPair = pair;
            s_textDisabled(
                "Tag two facing planar mirrors A/B for simultaneous captures; "
                "each samples the other's history bounce.");
        }
    }
    if (surfaceAdvanced) {
        gX_I1 doubleSided = model->params.doubleSided ? 1 : 0;
        if (ImGui::Checkbox("double-sided", (bool *)&doubleSided))
            model->params.doubleSided = doubleSided ? 1 : 0;
        gX_I1 flipNormals = model->params.flipNormals ? 1 : 0;
        if (ImGui::Checkbox("flip normals", (bool *)&flipNormals))
            model->params.flipNormals = flipNormals ? 1 : 0;
        gX_I1 gltfColorDecode = model->params.gltfColorDecode ? 1 : 0;
        if (ImGui::Checkbox("glTF color decode", (bool *)&gltfColorDecode)) {
            model->params.gltfColorDecode = gltfColorDecode ? 1 : 0;
            s_modelReload(gfx, model);
        }
        s_textDisabled(
            "Decode glTF base-color and emissive maps from sRGB after reload; "
            "normal, height, ORM and AO maps stay raw data.");
#ifndef GX_LEAN_RELEASE
        gX_I1 glbEnvironmentSun = model->params.glbEnvironmentSun ? 1 : 0;
        if (ImGui::Checkbox("glTF environment sun", (bool *)&glbEnvironmentSun)) {
            model->params.glbEnvironmentSun = glbEnvironmentSun ? 1 : 0;
            s_modelReload(gfx, model);
        }
        s_textDisabled(
            "Use one unique/equivalent GLB directional light as scene sun on "
            "reload; ambiguous directionals keep the authored sun.");
#endif
        gX_I1 alphaTest = model->params.enableAlphaTest ? 1 : 0;
        if (ImGui::Checkbox("alpha test", (bool *)&alphaTest)) model->params.enableAlphaTest = alphaTest ? 1 : 0;
        ImGui::DragFloat("alpha cutoff", &model->params.alphaCutoff, 0.01f, 0.0f, 1.0f);
        gfx_editor_glass_panel(model, gfx->state.shaderQuality, s_colorEdit);
        gX_I1 water = model->params.hasWater ? 1 : 0;
        if (ImGui::Checkbox("water material", (bool *)&water)) model->params.hasWater = water;
        ImGui::DragFloat("water scroll U", &model->params.waterScrollU, 0.01f, -4.0f, 4.0f);
        ImGui::DragFloat("water scroll V", &model->params.waterScrollV, 0.01f, -4.0f, 4.0f);
    }
}
gX_I0 gfx_editor_model_surface_panel(gX_RendererGFX *gfx,
    const GfxModelSurfacePanelContext *Context)
{
    if (!Context) return;
    s_planarFitModel = Context->PlanarFitModel ? *Context->PlanarFitModel : -1;
    s_planarFitRatio = Context->PlanarFitRatio ? *Context->PlanarFitRatio : -1.0f;
    s_selectedModel = Context->SelectedModel ? *Context->SelectedModel : -1;
    s_modelAt = Context->ModelAt;
    s_basename = Context->Basename;
    s_generateReflectionPlane = Context->GenerateReflectionPlane;
    s_makePlanarMirror = Context->MakePlanarMirror;
    s_reflectionMode = Context->ReflectionMode;
    s_reflectionModeSet = Context->ReflectionModeSet;
    s_reflectionNormalFlip = Context->ReflectionNormalFlip;
    s_reflectionPlaneFollowSet = Context->ReflectionPlaneFollowSet;
    s_reflectionWarnings = Context->ReflectionWarnings;
    s_modelReload = Context->ModelReload;
    s_selectionSync = Context->SelectionSync;
    s_textDisabled = Context->TextDisabled;
    s_colorEdit = Context->ColorEdit;
    gfx_model_surface_panel(gfx);
    if (Context->PlanarFitModel) *Context->PlanarFitModel = s_planarFitModel;
    if (Context->PlanarFitRatio) *Context->PlanarFitRatio = s_planarFitRatio;
    if (Context->SelectedModel) *Context->SelectedModel = s_selectedModel;
}

#endif //gX_ENABLE_RENDERER
