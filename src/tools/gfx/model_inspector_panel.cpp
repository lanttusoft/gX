/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_inspector_panel.cpp]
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

//ai: GX-I194 — model selector/transform inspector split out of
//    gfx_editor.cpp. Selection and revert state stay caller-owned, along with
//    camera/reflection/transform services.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "model_inspector_panel.h"
#include "../../common/log.h"
#include "../../renderer/gfx.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <string.h>

static gX_I32 s_selectedModel = -1;
static gX_I32 s_selectedLight = -1;
static gX_I32 s_revertModel = -1;
static gX_I1 s_revertValid = 0;
static const gX_RendererGFX_Model_Parameters *s_revertParams;
static gX_I1 s_revertUseTextures = 1;
static gX_RendererGFX_Model *(*s_modelAt)(gX_RendererGFX *, gX_I32);
static const gX_I8 *(*s_basename)(const gX_I8 *);
static gX_I0 (*s_itemRect)(gX_F32 *);
static gX_F32 (*s_reflectionPlaneOffset)(gX_RendererGFX_Model *);
static gX_I1 (*s_generateReflectionPlane)(gX_RendererGFX_Model *);
static gX_I0 (*s_frameModel)(gX_RendererGFX_Model *);
static gX_I0 (*s_inspectionView)(gX_RendererGFX_Model *, gX_F32v3, gX_F32v3);
static gX_I0 (*s_resetDefaults)(gX_RendererGFX_Model *);
static gX_I0 (*s_translateControls)(gX_RendererGFX_Model *);
static gX_I0 (*s_orbitPanel)(gX_RendererGFX_Model *);

static gX_I0 gfx_editor_model_inspector_panel_body(gX_RendererGFX *gfx)
{
    gX_RendererGFX_Model *model = s_modelAt(gfx, s_selectedModel);
    if (!model) {
        ImGui::TextDisabled("Select a model to edit it.");
        return;
    }
    ImGui::SeparatorText("Model inspector");
    const gX_I8 *selectedLabel = s_basename(model->path);
    if (ImGui::BeginCombo("selected model", selectedLabel)) {
        for (gX_U32 mi = 0; mi < gfx->models.amount; mi++) {
            gX_RendererGFX_Model *candidate = s_modelAt(gfx, (gX_I32)mi);
            if (!candidate) continue;
            gX_I8 label[192];
            snprintf(label, sizeof(label), "%u: %s", mi, s_basename(candidate->path));
            if (ImGui::Selectable(label, (gX_I32)mi == s_selectedModel)) {
                s_selectedModel = (gX_I32)mi;
                s_selectedLight = -1;
            }
        }
        ImGui::EndCombo();
    }
    ImGui::Text("asset: %s", s_basename(model->path));
    ImGui::TextWrapped("path: %s", model->path);
    ImGui::TextDisabled("%s | meshes=%d", model->loaded ? "loaded" : "loading",
        model->loaded ? model->model.meshCount : 0);
    //opencode: surface transforms do not silently move an authored reflection
    //   plane; expose a measured offset and an explicit best-fit realignment.
    if (model->params.planarReflection && model->loaded) {
        gX_F32 planeOffset = s_reflectionPlaneOffset(model);
        if (planeOffset > 0.25f) {
            gX_F32 warnRect[4] = {0.0f, 0.0f, 0.0f, 0.0f};
            ImGui::PushTextWrapPos(0.0f);
            ImGui::TextColored(ImVec4(1.0f, 0.55f, 0.25f, 1.0f),
                "Planar reflection plane misses the model center by %.2f units.",
                planeOffset);
            ImGui::PopTextWrapPos();
            s_itemRect(warnRect);
            ImGui::TextDisabled("Custom offsets are allowed; align if unintended.");
            if (ImGui::Button("Align plane to model")) {
                gX_F32 previousOffset = planeOffset;
                s_generateReflectionPlane(model);
                gX_TraceLog(gX_LOG_INFO,
                    "GfxEd: planar plane aligned model=%d offset=%.3f->%.3f",
                    s_selectedModel, previousOffset,
                    s_reflectionPlaneOffset(model));
            }
            gX_F32 alignRect[4] = {0.0f, 0.0f, 0.0f, 0.0f};
            s_itemRect(alignRect);
            const gX_I8 *alignTrace = getenv("GX_MIRROR_ALIGN_TRACE");
            if (alignTrace && alignTrace[0] && alignTrace[0] != '0') {
                gX_TraceLog(gX_LOG_NOTICE,
                    "GFX_MIRROR_ALIGN: warn=(%.0f,%.0f,%.0f,%.0f) "
                    "button=(%.0f,%.0f,%.0f,%.0f)",
                    warnRect[0], warnRect[1], warnRect[2], warnRect[3],
                    alignRect[0], alignRect[1], alignRect[2], alignRect[3]);
            }
        }
    }
    if (ImGui::Button("Frame camera")) s_frameModel(model);
    ImGui::SeparatorText("Camera presets");
    if (ImGui::Button("Top"))
        s_inspectionView(model, (gX_F32v3){0.0f, 1.0f, 0.0f},
            (gX_F32v3){0.0f, 0.0f, -1.0f});
    ImGui::SameLine();
    if (ImGui::Button("Front"))
        s_inspectionView(model, (gX_F32v3){0.0f, 0.0f, 1.0f},
            (gX_F32v3){0.0f, 1.0f, 0.0f});
    ImGui::SameLine();
    if (ImGui::Button("Side"))
        s_inspectionView(model, (gX_F32v3){1.0f, 0.0f, 0.0f},
            (gX_F32v3){0.0f, 1.0f, 0.0f});
    ImGui::SameLine();
    if (ImGui::Button("Grazing"))
        s_inspectionView(model, (gX_F32v3){1.0f, 0.22f, 1.0f},
            (gX_F32v3){0.0f, 1.0f, 0.0f});
    ImGui::TextDisabled("Views focus the selected model and remain live-only.");
    if (ImGui::Button("Reset defaults")) s_resetDefaults(model);
    ImGui::SameLine();
    if (ImGui::Button("Revert selection") && s_revertValid
        && s_revertModel == s_selectedModel) {
        model->params = *s_revertParams;
        model->useTextures = s_revertUseTextures;
    }
    ImGui::TextDisabled("Revert restores the state captured on selection.");
    if (ImGui::CollapsingHeader("Transform", ImGuiTreeNodeFlags_DefaultOpen)) {
        s_translateControls(model);
        //opencode: the motion path owns the position while it is enabled.
        ImGui::BeginDisabled(model->params.orbitEnabled != 0);
        ImGui::DragFloat3("position", (float *)&model->params.pos, 0.05f);
        ImGui::EndDisabled();
        ImGui::DragFloat3("scale", (float *)&model->params.scale, 0.01f, 0.001f, 100.0f);
        ImGui::DragFloat3("rotation", (float *)&model->params.rotation, 1.0f);
        if (ImGui::Button("Reset rotation"))
            model->params.rotation = (gX_F32v3){0.0f, 0.0f, 0.0f};
        ImGui::SameLine();
        if (ImGui::Button("Reset scale"))
            model->params.scale = (gX_F32v3){1.0f, 1.0f, 1.0f};
        ImGui::SameLine();
        if (ImGui::Button("Revert transform") && s_revertValid
            && s_revertModel == s_selectedModel) {
            model->params.pos = s_revertParams->pos;
            model->params.rotation = s_revertParams->rotation;
            model->params.scale = s_revertParams->scale;
        }
        ImGui::TextDisabled("Revert restores the transform captured when this selection began.");
        s_orbitPanel(model);
        int instances = (int)model->params.instanceCount;
        if (instances < 1) instances = 1;
        if (instances > 1024) instances = 1024;
        if (ImGui::SliderInt("instances", &instances, 1, 1024))
            model->params.instanceCount = (gX_U32)instances;
    }
}


gX_I0 gfx_editor_model_inspector_panel(gX_RendererGFX *gfx,
    const GfxModelInspectorPanelContext *Context)
{
    if (!Context) return;
    s_selectedModel = Context->SelectedModel ? *Context->SelectedModel : -1;
    s_selectedLight = Context->SelectedLight ? *Context->SelectedLight : -1;
    s_revertModel = Context->RevertModel;
    s_revertValid = Context->RevertValid;
    s_revertParams = Context->RevertParams;
    s_revertUseTextures = Context->RevertUseTextures;
    s_modelAt = Context->ModelAt;
    s_basename = Context->Basename;
    s_itemRect = Context->ItemRect;
    s_reflectionPlaneOffset = Context->ReflectionPlaneOffset;
    s_generateReflectionPlane = Context->GenerateReflectionPlane;
    s_frameModel = Context->FrameModel;
    s_inspectionView = Context->InspectionView;
    s_resetDefaults = Context->ResetDefaults;
    s_translateControls = Context->TranslateControls;
    s_orbitPanel = Context->OrbitPanel;
    gfx_editor_model_inspector_panel_body(gfx);
    if (Context->SelectedModel) *Context->SelectedModel = s_selectedModel;
    if (Context->SelectedLight) *Context->SelectedLight = s_selectedLight;
}

#endif //gX_ENABLE_RENDERER
