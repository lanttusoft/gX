/**********************************************************************************************
*
*   [gX: src/tools/gfx/decals_panel.cpp]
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

//ai: GX-I194 — decal authoring and bake panel split out of gfx_editor.cpp.
//    Selection, bake state and services stay caller-owned.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "decals_panel.h"
#include "gfx_editor_ui.h"
#include "../../renderer/gfx.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <string.h>

static gX_F32 s_decalSize = 1.0f;
static gX_I32 s_selectedDecal = -1;
static gX_I32 s_selectedModel = -1;
static gX_I32 s_bakeSize = 512;
static gX_F32 s_bakeRough = 0.9f;
static gX_F32 s_bakeMetal = 0.0f;
static gX_Color s_bakeColor = {220, 90, 60, 255};
static gX_I1 s_bakeStatusOK = 1;
static gX_I8 *s_bakeName;
static gX_I32 s_bakeNameCapacity;
static gX_I8 *s_bakeStatus;
static gX_I32 s_bakeStatusCapacity;
static gX_I32 s_decalTarget;
static gX_RendererGFX_Model *(*s_modelAt)(gX_RendererGFX *, gX_I32);
static gX_RendererGFX_Decal *(*s_decalAt)(gX_RendererGFX *, gX_I32);
static gX_I0 (*s_textureCombo)(const gX_I8 *, gX_RendererGFX *, gX_I32 *,
    gX_I32, gX_I32, gX_I32, gX_I32);
static gX_I1 (*s_colorEdit)(const gX_I8 *, gX_Color *);
static gX_I1 (*s_decalBake)(gX_RendererGFX *, gX_I32, gX_F32, gX_F32,
    gX_Color, const gX_I8 *, const gX_I8 *, gX_I8 *, gX_I32);

static gX_I0 gfx_decals_panel(gX_RendererGFX *gfx) {
    if (!gfx_ui_section((const gX_I8 *)"decals",
            GX_SETTINGS_UI_ADVANCED)) return;
    if (!ImGui::CollapsingHeader("Decals")) return;
    gX_I1 enabled = gfx->state.ENABLE_DECALS ? 1 : 0;
    if (ImGui::Checkbox("enable decals", (bool *)&enabled)) gfx->state.ENABLE_DECALS = enabled;
    ImGui::DragFloat("new decal size", &s_decalSize, 0.05f, 0.01f, 100.0f);
    if (ImGui::Button("Place on selected model")) {
        gX_RendererGFX_Model *model = s_modelAt(gfx, s_selectedModel);
        gX_F32v3 position = model ? model->params.pos : camera.camera3D.target;
        position.y += 0.02f;
        s_selectedDecal = gX_RendererGFX_Decal_Add(gfx, position,
            (gX_F32v3){0.0f, 1.0f, 0.0f}, s_decalSize, -1, -1.0);
    }
    ImGui::SameLine();
    if (ImGui::Button("Remove all decals")) {
        gX_RendererGFX_Decal_RemoveAll(gfx);
        s_selectedDecal = -1;
    }
    for (gX_U32 di = 0; di < gfx->decals.amount; di++) {
        gX_RendererGFX_Decal *decal = s_decalAt(gfx, (gX_I32)di);
        if (!decal) continue;
        gX_I8 label[64];
        snprintf(label, sizeof(label), "%u: size %.2f", di, (double)decal->size);
        if (ImGui::Selectable(label, s_selectedDecal == (gX_I32)di)) s_selectedDecal = (gX_I32)di;
    }
    gX_RendererGFX_Decal *decal = s_decalAt(gfx, s_selectedDecal);
    if (!decal) return;
    ImGui::DragFloat3("decal position", (float *)&decal->pos, 0.05f);
    ImGui::DragFloat3("decal normal", (float *)&decal->normal, 0.01f, -1.0f, 1.0f);
    ImGui::DragFloat("decal size", &decal->size, 0.05f, 0.01f, 100.0f);
    ImGui::SliderAngle("decal rotation", &decal->rotation, -180.0f, 180.0f);
    ImGui::DragFloat("decal opacity", &decal->alpha, 0.01f, 0.0f, 1.0f);
    s_textureCombo("decal texture", gfx, &decal->textureIndex,
        s_decalTarget, s_selectedDecal, -1, -1);
    gX_I1 snow = decal->snowLayer ? 1 : 0;
    if (ImGui::Checkbox("snow material layer", (bool *)&snow)) decal->snowLayer = snow;
    if (ImGui::Button("Remove selected decal")) {
        gfx->decals.meta[s_selectedDecal].USED = 0;
        s_selectedDecal = -1;
    }
    ImGui::SeparatorText("Bake (tooling)");
    ImGui::DragInt("bake size##decal", &s_bakeSize, 4.0f, 64, 2048);
    ImGui::DragFloat("bake roughness##decal", &s_bakeRough, 0.01f,
        0.0f, 1.0f);
    ImGui::DragFloat("bake metalness##decal", &s_bakeMetal, 0.01f,
        0.0f, 1.0f);
    s_colorEdit("bake color##decal", &s_bakeColor);
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::InputTextWithHint("##decalBakeName", "bake name", s_bakeName,
        (size_t)s_bakeNameCapacity);
    if (ImGui::Button("Bake decals##decal")) {
        gX_I8 outgoing[640];
        if (s_decalBake(gfx, s_bakeSize, s_bakeRough,
                s_bakeMetal, s_bakeColor, NULL, s_bakeName,
                outgoing, sizeof(outgoing))) {
            //ai: status buffers are small and paths long — bound the %s so
            //   the truncation is explicit (prefix + precision + NUL fits).
            snprintf((char *)s_bakeStatus, (size_t)s_bakeStatusCapacity,
                "wrote %.*s", (gX_I32)(size_t)s_bakeStatusCapacity - 16,
                (const char *)outgoing);
            s_bakeStatusOK = 1;
        } else {
            snprintf((char *)s_bakeStatus, (size_t)s_bakeStatusCapacity,
                "bake failed (place a decal first)");
            s_bakeStatusOK = 0;
        }
    }
    ImGui::TextDisabled("albedo + ORM, top-down XZ projection");
    if (s_bakeStatus[0]) {
        if (s_bakeStatusOK)
            ImGui::TextColored(ImVec4(0.5f, 0.9f, 0.5f, 1.0f), "%s",
                (const char *)s_bakeStatus);
        else
            ImGui::TextColored(ImVec4(1.0f, 0.6f, 0.3f, 1.0f), "%s",
                (const char *)s_bakeStatus);
    }
}
gX_I0 gfx_editor_decals_panel(gX_RendererGFX *gfx,
    const GfxDecalsPanelContext *Context)
{
    if (!Context || !Context->BakeName || !Context->BakeStatus) return;
    s_decalSize = Context->DecalSize ? *Context->DecalSize : 1.0f;
    s_selectedDecal = Context->SelectedDecal ? *Context->SelectedDecal : -1;
    s_selectedModel = Context->SelectedModel ? *Context->SelectedModel : -1;
    s_bakeSize = Context->BakeSize ? *Context->BakeSize : 512;
    s_bakeRough = Context->BakeRough ? *Context->BakeRough : 0.9f;
    s_bakeMetal = Context->BakeMetal ? *Context->BakeMetal : 0.0f;
    s_bakeColor = Context->BakeColor ? *Context->BakeColor
        : (gX_Color){220, 90, 60, 255};
    s_bakeStatusOK = Context->BakeStatusOK ? *Context->BakeStatusOK : 1;
    s_bakeName = Context->BakeName;
    s_bakeNameCapacity = Context->BakeNameCapacity;
    s_bakeStatus = Context->BakeStatus;
    s_bakeStatusCapacity = Context->BakeStatusCapacity;
    s_decalTarget = Context->DecalTarget;
    s_modelAt = Context->ModelAt;
    s_decalAt = Context->DecalAt;
    s_textureCombo = Context->TextureCombo;
    s_colorEdit = Context->ColorEdit;
    s_decalBake = Context->DecalBake;
    gfx_decals_panel(gfx);
    if (Context->DecalSize) *Context->DecalSize = s_decalSize;
    if (Context->SelectedDecal) *Context->SelectedDecal = s_selectedDecal;
    if (Context->SelectedModel) *Context->SelectedModel = s_selectedModel;
    if (Context->BakeSize) *Context->BakeSize = s_bakeSize;
    if (Context->BakeRough) *Context->BakeRough = s_bakeRough;
    if (Context->BakeMetal) *Context->BakeMetal = s_bakeMetal;
    if (Context->BakeColor) *Context->BakeColor = s_bakeColor;
    if (Context->BakeStatusOK) *Context->BakeStatusOK = s_bakeStatusOK;
}

#endif //gX_ENABLE_RENDERER
