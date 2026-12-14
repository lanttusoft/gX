/**********************************************************************************************
*
*   [gX: src/tools/gfx/scene_create_panel.cpp]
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

//ai: GX-I194 — scene create panel split out of gfx_editor.cpp. Selection,
//    model path and primitive state stay caller-owned, and camera creation is
//    a callback because the camera store is editor-private.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "scene_create_panel.h"
#include "../../common/log.h"
#include "../../renderer/gfx.h"
#include "../../renderer/textwriter.h"
#include "../imgui/imgui.h"
#include "../imgui/imgui_gx_widgets.h"
#include <stdio.h>
#include <string.h>

static gX_I8 *s_modelPath;
static gX_I32 s_modelPathCapacity;
static gX_I32 s_primitiveType;
static gX_F32 s_primitiveSize;
static gX_I32 s_primitiveDetail;
static gX_I32 s_selectedLight = -1;
static gX_I32 s_selectedModel = -1;
static gX_I0 (*s_assetBrowser)(gX_RendererGFX *);
static gX_I1 (*s_assetIsDae)(const gX_I8 *);
static gX_I0 (*s_modelImportCommand)(const gX_I8 *, gX_I8 *, gX_U32);
static gX_I1 (*s_fileExists)(const gX_I8 *);
static gX_I32 (*s_primitiveAdd)(gX_RendererGFX *, gX_I32, gX_F32, gX_I32);
static gX_RendererGFX_Model *(*s_modelAt)(gX_RendererGFX *, gX_I32);
static gX_I0 (*s_textDisabled)(const gX_I8 *);
static gX_I0 (*s_addCamera)(void);

extern "C" gX_I0 gX_Tools_Gfx_MarkEdited(gX_I0);

static gX_I0 gfx_scene_create_panel(gX_RendererGFX *gfx) {
    //ai: stack the create actions when the scaled panel cannot fit one row.
    gX_I1 narrowCreate = ImGui::GetContentRegionAvail().x < 430.0f;
    s_assetBrowser(gfx);
    if (!narrowCreate) ImGui::SameLine();
    if (gX_Tools_ImGui_GradientButton("Add light", ImVec2(0.0f, 0.0f),
            IM_COL32(64, 44, 92, 255), IM_COL32(34, 26, 54, 255),
            IM_COL32(238, 232, 255, 255))) {
        gX_I32 index = gX_RendererGFX_Light_Add(gfx);
        if (index >= 0) {
            s_selectedLight = index;
            s_selectedModel = -1;
            gX_Tools_Gfx_MarkEdited();
        }
    }
    ImGui::SameLine();
    if (gX_Tools_ImGui_GradientButton("Add camera", ImVec2(0.0f, 0.0f),
            IM_COL32(64, 44, 92, 255), IM_COL32(34, 26, 54, 255),
            IM_COL32(238, 232, 255, 255))
        ) {
        s_addCamera();
    }
    if (ImGui::CollapsingHeader("Add model by path")) {
        ImGui::InputTextWithHint("model path", "type a model file path",
            s_modelPath, (size_t)s_modelPathCapacity);
        if (s_assetIsDae(s_modelPath)) {
            ImGui::TextColored(ImVec4(1.0f, 0.72f, 0.35f, 1.0f),
                "COLLADA source: convert to GLB first.");
            gX_I8 command[320];
            s_modelImportCommand(s_modelPath, command, sizeof(command));
            if (ImGui::Button("Copy convert command##typed")) {
                ImGui::SetClipboardText((const char *)command);
                gX_TraceLog(gX_LOG_INFO,
                    "GfxEd: copied DAE convert command for %s", s_modelPath);
            }
            ImGui::TextDisabled("Run it in the repository, then add the .glb.");
        } else if (ImGui::Button("Add typed model path")) {
            if (strlen(s_modelPath) >= sizeof(gX_TextLine)) {
                gX_TraceLog(gX_LOG_WARNING, "GfxEd: model path exceeds 127 characters");
            } else if (s_fileExists(s_modelPath)) {
                gX_I32 index = gX_RendererGFX_Model_Add(gfx, s_modelPath);
                if (index >= 0) {
                    s_selectedModel = index;
                    s_selectedLight = -1;
                    gX_Tools_Gfx_MarkEdited();
                } else {
                    gX_TraceLog(gX_LOG_WARNING, "GfxEd: model heap is full");
                }
            } else {
                gX_TraceLog(gX_LOG_WARNING, "GfxEd: model not found '%s'", s_modelPath);
            }
        }
    }
    if (gX_Tools_ImGui_GradientButton("Add 3D text", ImVec2(0.0f, 0.0f),
            IM_COL32(64, 44, 92, 255), IM_COL32(34, 26, 54, 255),
            IM_COL32(238, 232, 255, 255)) && s_selectedModel >= 0) {
        gX_RendererGFX_Model *selected = s_modelAt(gfx, s_selectedModel);
        if (selected) {
            if (selected->params.textString[0] == '\0') {
                snprintf(selected->params.textString,
                    sizeof(selected->params.textString), "Label");
                selected->params.textAnchorTop = 1;
                selected->params.textFit = 1;
                selected->params.textShadowColor = (gX_Color){0,0,0,220};
                selected->params.textShadowPixels = 2.0f;
            }
            selected->params.textVisible = 1;
            selected->params.textBillboard = 1;
            gX_Tools_Gfx_MarkEdited();
            gX_TraceLog(gX_LOG_INFO, "GfxEd: 3D text enabled on model %d",
                s_selectedModel);
        }
    }
    s_textDisabled("New labels start above the selected model.");
    static const gX_I8 *primitiveNames[] = {
        "cube", "plane", "sphere", "cylinder", "cone", "torus" };
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::Combo("##primitive", &s_primitiveType, primitiveNames, 6);
    ImGui::DragFloat("size##primitive", &s_primitiveSize, 0.05f, 0.05f, 50.0f);
    ImGui::DragInt("detail##primitive", &s_primitiveDetail, 0.1f, 0, 12);
    if (gX_Tools_ImGui_GradientButton("Add primitive",
            ImVec2(0.0f, 0.0f), IM_COL32(178, 120, 54, 255),
            IM_COL32(96, 58, 88, 255), IM_COL32(255, 244, 224, 255))) {
        if (s_primitiveAdd(gfx, s_primitiveType, s_primitiveSize,
                s_primitiveDetail) < 0)
            gX_TraceLog(gX_LOG_ERROR, "GfxEd: primitive generation failed");
        else
            gX_Tools_Gfx_MarkEdited();
    }
    s_textDisabled("Procedural mesh; no asset file.");
}
gX_I0 gfx_editor_scene_create_panel(gX_RendererGFX *gfx,
    const GfxSceneCreatePanelContext *Context)
{
    if (!Context || !Context->ModelPath) return;
    s_modelPath = Context->ModelPath;
    s_modelPathCapacity = Context->ModelPathCapacity;
    s_primitiveType = Context->PrimitiveType ? *Context->PrimitiveType : 0;
    s_primitiveSize = Context->PrimitiveSize ? *Context->PrimitiveSize : 1.0f;
    s_primitiveDetail = Context->PrimitiveDetail ? *Context->PrimitiveDetail : 0;
    s_selectedLight = Context->SelectedLight ? *Context->SelectedLight : -1;
    s_selectedModel = Context->SelectedModel ? *Context->SelectedModel : -1;
    s_assetBrowser = Context->AssetBrowser;
    s_assetIsDae = Context->AssetIsDae;
    s_modelImportCommand = Context->ModelImportCommand;
    s_fileExists = Context->FileExists;
    s_primitiveAdd = Context->PrimitiveAdd;
    s_modelAt = Context->ModelAt;
    s_textDisabled = Context->TextDisabled;
    s_addCamera = Context->AddCamera;
    gfx_scene_create_panel(gfx);
    if (Context->PrimitiveType) *Context->PrimitiveType = s_primitiveType;
    if (Context->PrimitiveSize) *Context->PrimitiveSize = s_primitiveSize;
    if (Context->PrimitiveDetail) *Context->PrimitiveDetail = s_primitiveDetail;
    if (Context->SelectedLight) *Context->SelectedLight = s_selectedLight;
    if (Context->SelectedModel) *Context->SelectedModel = s_selectedModel;
}

#endif //gX_ENABLE_RENDERER
