/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_text_panel.cpp]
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

//ai: GX-I194 — model detail-map and 3D-text sections split out of
//    gfx_editor.cpp. Their paths/font cache move with the panel; injection,
//    basename and color edit stay editor services.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "model_text_panel.h"
#include "../../renderer/gfx.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <string.h>

//ai: detail overlay defaults target the generated project logo maps.
static gX_I8 s_detailNormalTexturePath[256] = "resources/texture/gx_logo_normal.png";
static gX_I8 s_detailHeightTexturePath[256] = "resources/texture/gx_logo_height.png";

//opencode: cached shipped font list for the label font picker (loaded once).
static FilePathList s_fontFiles = { 0 };
static gX_I1 s_fontFilesLoaded = 0;

static gX_I32 (*s_injectDetailTexture)(gX_RendererGFX *, const gX_I8 *);
static const gX_I8 *(*s_basename)(const gX_I8 *);
static gX_I1 (*s_colorEdit)(const gX_I8 *, gX_Color *);

gX_I0 gfx_editor_model_text_panel(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model,
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *),
    const gX_I8 *(*Basename)(const gX_I8 *),
    gX_I32 (*InjectDetailTexture)(gX_RendererGFX *, const gX_I8 *))
{
    s_colorEdit = ColorEdit;
    s_basename = Basename;
    s_injectDetailTexture = InjectDetailTexture;
    if (ImGui::CollapsingHeader("Detail maps (logo overlay)")) {
        ImGui::TextDisabled("Adds a molded mark over the base normal/height maps; "
            "the logo map sits in the base UV space.");
        ImGui::PushID("detail_normal");
        gX_I1 detailNormal = model->params.hasDetailNormalMap ? 1 : 0;
        if (ImGui::Checkbox("use detail normal", (bool *)&detailNormal))
            model->params.hasDetailNormalMap = detailNormal ? 1 : 0;
        ImGui::DragFloat("detail normal strength",
            &model->params.detailNormalMapFactor, 0.02f, 0.0f, 4.0f);
        ImGui::DragFloat("detail normal mix",
            &model->params.detailNormalMix, 0.01f, 0.0f, 1.0f);
        ImGui::DragFloat2("detail normal scale",
            (float *)&model->params.detailNormalMapScale, 0.05f, 0.01f, 100.0f);
        ImGui::DragFloat2("detail normal offset",
            (float *)&model->params.detailNormalMapOffset, 0.01f, -10.0f, 10.0f);
        ImGui::PushItemWidth(-FLT_MIN);
        ImGui::InputText("detail normal path", s_detailNormalTexturePath,
            sizeof(s_detailNormalTexturePath));
        ImGui::PopItemWidth();
        if (ImGui::Button("Inject detail normal")) {
            gX_I32 textureID = s_injectDetailTexture(gfx,
                s_detailNormalTexturePath);
            if (textureID >= 0) {
                model->params.injectedDetailNormalMapID = textureID;
                model->params.hasDetailNormalMap = 1;
            }
        }
        ImGui::SameLine();
        if (ImGui::Button("Clear detail normal")) {
            model->params.injectedDetailNormalMapID = -1;
            model->params.hasDetailNormalMap = 0;
        }
        ImGui::TextDisabled("injected detail normal id: %d",
            model->params.injectedDetailNormalMapID);
        ImGui::PopID();
        ImGui::Separator();
        ImGui::PushID("detail_height");
        gX_I1 detailHeight = model->params.hasDetailHeightMap ? 1 : 0;
        if (ImGui::Checkbox("use detail height", (bool *)&detailHeight))
            model->params.hasDetailHeightMap = detailHeight ? 1 : 0;
        ImGui::DragFloat("detail height strength",
            &model->params.detailHeightMapFactor, 0.02f, 0.0f, 4.0f);
        ImGui::DragFloat2("detail height scale",
            (float *)&model->params.detailHeightMapScale, 0.05f, 0.01f, 100.0f);
        ImGui::DragFloat2("detail height offset",
            (float *)&model->params.detailHeightMapOffset, 0.01f, -10.0f, 10.0f);
        ImGui::PushItemWidth(-FLT_MIN);
        ImGui::InputText("detail height path", s_detailHeightTexturePath,
            sizeof(s_detailHeightTexturePath));
        ImGui::PopItemWidth();
        if (ImGui::Button("Inject detail height")) {
            gX_I32 textureID = s_injectDetailTexture(gfx,
                s_detailHeightTexturePath);
            if (textureID >= 0) {
                model->params.injectedDetailHeightMapID = textureID;
                model->params.hasDetailHeightMap = 1;
            }
        }
        ImGui::SameLine();
        if (ImGui::Button("Clear detail height")) {
            model->params.injectedDetailHeightMapID = -1;
            model->params.hasDetailHeightMap = 0;
        }
        ImGui::TextDisabled("injected detail height id: %d",
            model->params.injectedDetailHeightMapID);
        ImGui::PopID();
        ImGui::TextDisabled("Detail height adds to the parallax field; "
            "enable parallax to displace. The base height map is optional.");
    }
    //opencode: UX pass — a collapsed "Label" header hid the only way to
    //   author 3D text; renamed and opened by default.
    if (ImGui::CollapsingHeader("3D text label",
        ImGuiTreeNodeFlags_DefaultOpen)) {
        ImGui::TextDisabled("Billboard or flat sign anchored to the model; "
            "the Scene panel's Add 3D text button enables it quickly.");
        ImGui::DragFloat3("label offset", (float *)&model->params.textOffset, 0.05f);
        if (ImGui::Button("Reset label offset"))
            model->params.textOffset = (gX_F32v3){0.0f, 0.0f, 0.0f};
        ImGui::TextDisabled("World-axis offset from model position; follows the model anchor.");
        gX_I1 AtTop = model->params.textAnchorTop ? 1 : 0;
        if (ImGui::Checkbox("above model bounds", (bool *)&AtTop)) model->params.textAnchorTop = AtTop;
        if (AtTop) ImGui::DragFloat("label gap", &model->params.textGap, 0.01f, 0.0f, 100.0f);
        ImGui::DragFloat2("world size##label", (float *)&model->params.textWorldSize, 0.01f, 0.01f, 100.0f);
        gX_I1 Fit = model->params.textFit ? 1 : 0;
        if (ImGui::Checkbox("preserve text aspect", (bool *)&Fit)) model->params.textFit = Fit;
        s_colorEdit("text color / opacity", &model->params.textColor);
        {
            gX_U8 previousShadowAlpha = model->params.textShadowColor.a;
            s_colorEdit("shadow color / opacity", &model->params.textShadowColor);
            //ai: enabling a shadow by opacity must not silently leave the
            //    pixel offset at zero. Explicit zero still disables it.
            if (previousShadowAlpha == 0
                && model->params.textShadowColor.a > 0
                && model->params.textShadowPixels <= 0.0f)
                model->params.textShadowPixels = 1.0f;
        }
        if (ImGui::Button("Enable text shadow")) {
            model->params.textShadowColor = (gX_Color){0,0,0,220};
            if (model->params.textShadowPixels <= 0.0f)
                model->params.textShadowPixels = 2.0f;
        }
        ImGui::SameLine();
        ImGui::DragFloat("shadow pixels", &model->params.textShadowPixels, 0.1f, 0.0f, 4.0f);
        gX_I1 visible = model->params.textVisible ? 1 : 0;
        if (ImGui::Checkbox("show label", (bool *)&visible)) model->params.textVisible = visible ? 1 : 0;
        ImGui::PushItemWidth(-FLT_MIN);
        ImGui::InputText("text", model->params.textString, sizeof(model->params.textString));
        ImGui::PopItemWidth();
        gX_I1 billboard = model->params.textBillboard ? 1 : 0;
        if (ImGui::Checkbox("billboard", (bool *)&billboard)) model->params.textBillboard = billboard ? 1 : 0;
        ImGui::DragFloat("font size", &model->params.textFontSize, 0.5f, 1.0f, 256.0f);
        ImGui::DragFloat("character spacing", &model->params.textSpacing,
            0.01f, 0.25f, 4.0f);
        ImGui::TextDisabled("Raster size fits automatically; world size controls scene size.");
        if (!s_fontFilesLoaded) {
            s_fontFiles = LoadDirectoryFilesEx("resources/font", "FILES*", false);
            s_fontFilesLoaded = 1;
        }
        gX_I8 currentFont[128];
        strncpy(currentFont, model->params.textFontPath, sizeof(currentFont) - 1);
        currentFont[sizeof(currentFont) - 1] = 0;
        if (ImGui::BeginCombo("font", currentFont[0]
                ? s_basename(currentFont) : "engine default")) {
            if (ImGui::Selectable("engine default", currentFont[0] == 0))
                model->params.textFontPath[0] = 0;
            for (gX_U32 fi = 0; fi < s_fontFiles.count; fi++) {
                const gX_I8 *path = s_fontFiles.paths[fi];
                if (ImGui::Selectable(s_basename(path),
                        strcmp(path, currentFont) == 0))
                    snprintf(model->params.textFontPath,
                        sizeof(model->params.textFontPath), "%s", path);
            }
            ImGui::EndCombo();
        }
        ImGui::PushItemWidth(-FLT_MIN);
        ImGui::InputText("font path", model->params.textFontPath,
            sizeof(model->params.textFontPath));
        ImGui::PopItemWidth();
        ImGui::TextDisabled("Empty = engine default; loads on the next label draw.");
    }
}

#endif //gX_ENABLE_RENDERER
