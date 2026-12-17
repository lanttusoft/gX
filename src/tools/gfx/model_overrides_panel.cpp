/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_overrides_panel.cpp]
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

//ai: GX-I194 — model material-overrides panel split out of gfx_editor.cpp.
//    Selection and material-asset state stay caller-owned through
//    GfxModelOverridesPanelContext.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "model_overrides_panel.h"
#include "gfx_editor_ui.h"
#include "../../renderer/gfx.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <string.h>

static gX_I32 s_selectedModel = -1;
static gX_I32 s_selectedMaterialOverride = 0;
static gX_I8 *s_assetName;
static gX_I32 s_assetNameCapacity;
static gX_I8 *s_assetDescription;
static gX_I32 s_assetDescriptionCapacity;
static gX_I8 *s_assetPath;
static gX_I32 s_assetPathCapacity;
static gX_I8 *s_assetStatus;
static gX_I32 s_assetStatusCapacity;
static gX_I1 *s_assetStatusOK;
static gX_I1 (*s_colorEdit)(const gX_I8 *, gX_Color *);
static gX_I0 (*s_itemRect)(gX_F32 *);
static gX_I0 (*s_openMaterialMap)(gX_RendererGFX *, gX_I32, gX_I32, gX_I32);
static gX_I1 (*s_loadApply)(const gX_I8 *, gX_RendererGFX_MaterialOverride *);
static gX_I0 (*s_saveOverride)(const gX_RendererGFX_MaterialOverride *);
static gX_I0 (*s_setStatus)(const gX_I8 *, gX_I1);
static gX_I0 (*s_assetPopup)(gX_RendererGFX_MaterialOverride *);
static gX_I0 (*s_modelReload)(gX_RendererGFX *, gX_RendererGFX_Model *);

static gX_I0 gfx_model_overrides_panel(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_MATERIALS,
            (const gX_I8 *)"material_overrides", GX_SETTINGS_UI_ADVANCED)) return;
    //opencode: harness hook — expand the section and scroll it into view so
    //   virtual-input gates can reach the map Browse buttons.
    const gX_I8 *focusHook = getenv("GX_GFX_MATMAP_FOCUS");
    gX_I1 focus = (focusHook && focusHook[0] && focusHook[0] != '0') ? 1 : 0;
    if (focus) ImGui::SetNextItemOpen(1, ImGuiCond_Always);
    if (!ImGui::CollapsingHeader("Per-material overrides")) return;
    if (focus) ImGui::SetScrollHereY(0.0f);
    //opencode: harness hook — open the same material-map browser path without
    //   a mouse click; headless audit windows cannot route the popup click.
    const gX_I8 *openHook = getenv("GX_GFX_MATMAP_OPEN");
    if (openHook && openHook[0] && openHook[0] != '0'
        && maindata.frameCount == 120
        && model->params.materialOverrideCount > 0)
        s_openMaterialMap(gfx, s_selectedModel, 0, 1);
    if (model->params.materialOverrideCount < 0) model->params.materialOverrideCount = 0;
    if (model->params.materialOverrideCount > gX_GFX_MATERIAL_OVERRIDES)
        model->params.materialOverrideCount = gX_GFX_MATERIAL_OVERRIDES;
    if (ImGui::Button("Add material override")
        && model->params.materialOverrideCount < gX_GFX_MATERIAL_OVERRIDES) {
        gX_RendererGFX_MaterialOverride *entry = &model->params.materialOverrides[
            model->params.materialOverrideCount++];
        s_selectedMaterialOverride = model->params.materialOverrideCount - 1;
        memset(entry, 0, sizeof(*entry));
        entry->albedo = (gX_Color){255, 255, 255, 255};
        entry->roughness = -1.0f;
        entry->metalness = -1.0f;
        entry->albedoMapID = -1;
        entry->emissiveMapID = -1;
    }
    gX_I32 removeIndex = -1;
    for (gX_I32 oi = 0; oi < model->params.materialOverrideCount
        && oi < gX_GFX_MATERIAL_OVERRIDES; oi++) {
        gX_RendererGFX_MaterialOverride *entry = &model->params.materialOverrides[oi];
        ImGui::PushID(oi);
        ImGui::Separator();
        bool assetSource = s_selectedMaterialOverride == oi;
        if (ImGui::RadioButton("Asset source", assetSource)) s_selectedMaterialOverride = oi;
        ImGui::SameLine();
        ImGui::TextDisabled("Override %d", oi + 1);
        ImGui::InputText("material name", entry->material, sizeof(entry->material));
        s_colorEdit("albedo", &entry->albedo);
        ImGui::DragFloat("roughness", &entry->roughness, 0.01f, -1.0f, 1.0f);
        ImGui::DragFloat("metalness", &entry->metalness, 0.01f, -1.0f, 1.0f);
        s_colorEdit("emissive", &entry->emissiveColor);
        ImGui::DragFloat("emissive strength", &entry->emissive, 0.02f, 0.0f, 16.0f);
        //opencode: per-material map browsing — pick the texture from the asset
        //   browser grid (paths persist; X clears the binding).
        gX_F32 browseAlbedoRect[4] = {0.0f, 0.0f, 0.0f, 0.0f};
        gX_F32 browseEmissiveRect[4] = {0.0f, 0.0f, 0.0f, 0.0f};
        //opencode: constrain the path fields so the Browse/clear buttons stay
        //   inside the panel.
        ImGui::SetNextItemWidth(140.0f);
        ImGui::InputText("albedo map path", entry->albedoMap, sizeof(entry->albedoMap));
        ImGui::SameLine();
        if (ImGui::SmallButton("Browse##matmap_albedo"))
            s_openMaterialMap(gfx, s_selectedModel, oi, 0);
        s_itemRect(browseAlbedoRect);
        ImGui::SameLine();
        if (ImGui::SmallButton("X##matmap_albedo_clear")) {
            entry->albedoMap[0] = 0;
            entry->albedoMapID = -1;
        }
        ImGui::SetNextItemWidth(140.0f);
        ImGui::InputText("emissive map path", entry->emissiveMap, sizeof(entry->emissiveMap));
        ImGui::SameLine();
        if (ImGui::SmallButton("Browse##matmap_emissive"))
            s_openMaterialMap(gfx, s_selectedModel, oi, 1);
        s_itemRect(browseEmissiveRect);
        ImGui::SameLine();
        if (ImGui::SmallButton("X##matmap_emissive_clear")) {
            entry->emissiveMap[0] = 0;
            entry->emissiveMapID = -1;
        }
        //opencode: harness hook — the material-map gate aims a virtual-input
        //   click at the Browse buttons from these rects.
        const gX_I8 *mapTrace = getenv("GX_MATMAP_UI_TRACE");
        if (mapTrace && mapTrace[0] && mapTrace[0] != '0'
            && (ImGui::GetFrameCount() % 30u) == 0u) {
            gX_TraceLog(gX_LOG_INFO,
                "GFX_MATMAP: override=%d albedo=(%.0f,%.0f,%.0f,%.0f) "
                "emissive=(%.0f,%.0f,%.0f,%.0f)",
                oi, browseAlbedoRect[0], browseAlbedoRect[1],
                browseAlbedoRect[2], browseAlbedoRect[3], browseEmissiveRect[0],
                browseEmissiveRect[1], browseEmissiveRect[2],
                browseEmissiveRect[3]);
        }
        if (ImGui::Button("Remove override")) removeIndex = oi;
        ImGui::PopID();
    }
    if (removeIndex >= 0) {
        for (gX_I32 oi = removeIndex; oi + 1 < model->params.materialOverrideCount; oi++)
            model->params.materialOverrides[oi] = model->params.materialOverrides[oi + 1];
        model->params.materialOverrideCount--;
        memset(&model->params.materialOverrides[model->params.materialOverrideCount], 0,
            sizeof(model->params.materialOverrides[0]));
        if (s_selectedMaterialOverride > removeIndex) s_selectedMaterialOverride--;
        if (s_selectedMaterialOverride >= model->params.materialOverrideCount)
            s_selectedMaterialOverride = model->params.materialOverrideCount - 1;
    }
    if (model->params.materialOverrideCount <= 0) s_selectedMaterialOverride = 0;
    if (s_selectedMaterialOverride < 0
        || s_selectedMaterialOverride >= model->params.materialOverrideCount)
        s_selectedMaterialOverride = model->params.materialOverrideCount > 0 ? 0 : -1;
    gX_RendererGFX_MaterialOverride *assetTarget = s_selectedMaterialOverride >= 0
        ? &model->params.materialOverrides[s_selectedMaterialOverride] : NULL;
    ImGui::SeparatorText("Reusable material asset");
    if (assetTarget) {
        ImGui::TextWrapped("Asset source: %s", assetTarget->material[0]
            ? assetTarget->material : "unnamed material override");
    } else {
        ImGui::TextDisabled("Add a material override to create or apply a material asset.");
    }
    ImGui::InputText("asset name", s_assetName, (size_t)s_assetNameCapacity);
    ImGui::InputText("asset description", s_assetDescription,
        (size_t)s_assetDescriptionCapacity);
    ImGui::InputText("asset path", s_assetPath, (size_t)s_assetPathCapacity);
    ImGui::BeginDisabled(!assetTarget);
    if (ImGui::Button("Save selected override as asset"))
        s_saveOverride(assetTarget);
    ImGui::SameLine();
    if (ImGui::Button("Load and apply asset")) {
        if (s_loadApply(s_assetPath, assetTarget)) {
            if (assetTarget->albedoMap[0])
                model->params.hasAlbedoMap = 1;
            if (assetTarget->emissiveMap[0])
                model->params.hasEmissiveMap = 1;
            s_setStatus("Material asset applied; reload the model to update its meshes", 1);
        } else
            s_setStatus("Material asset load failed or file is invalid", 0);
    }
    ImGui::EndDisabled();
    ImGui::SameLine();
    s_assetPopup(assetTarget);
    if (s_assetStatus[0]) {
        ImVec4 statusColor = s_assetStatusOK
            ? ImVec4(0.45f, 0.85f, 0.52f, 1.0f)
            : ImVec4(1.0f, 0.42f, 0.35f, 1.0f);
        ImGui::TextColored(statusColor, "%s", s_assetStatus);
    }
    ImGui::TextDisabled("Changes apply after reloading the model.");
    if (ImGui::Button("Reload model and apply overrides")) s_modelReload(gfx, model);
}
//[ai: reason="material asset apply re-enables authored albedo/emission map gates"]
gX_I0 gfx_editor_model_overrides_panel(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, const GfxModelOverridesPanelContext *Context)
{
    if (!Context) return;
    s_selectedModel = Context->SelectedModel ? *Context->SelectedModel : -1;
    s_selectedMaterialOverride = Context->SelectedMaterialOverride
        ? *Context->SelectedMaterialOverride : 0;
    s_assetName = Context->AssetName;
    s_assetNameCapacity = Context->AssetNameCapacity;
    s_assetDescription = Context->AssetDescription;
    s_assetDescriptionCapacity = Context->AssetDescriptionCapacity;
    s_assetPath = Context->AssetPath;
    s_assetPathCapacity = Context->AssetPathCapacity;
    s_assetStatus = Context->AssetStatus;
    s_assetStatusCapacity = Context->AssetStatusCapacity;
    s_assetStatusOK = Context->AssetStatusOK;
    s_colorEdit = Context->ColorEdit;
    s_itemRect = Context->ItemRect;
    s_openMaterialMap = Context->OpenMaterialMap;
    s_loadApply = Context->LoadApply;
    s_saveOverride = Context->SaveOverride;
    s_setStatus = Context->SetStatus;
    s_assetPopup = Context->AssetPopup;
    s_modelReload = Context->ModelReload;
    gfx_model_overrides_panel(gfx, model);
    if (Context->SelectedModel) *Context->SelectedModel = s_selectedModel;
    if (Context->SelectedMaterialOverride)
        *Context->SelectedMaterialOverride = s_selectedMaterialOverride;
}

#endif //gX_ENABLE_RENDERER
