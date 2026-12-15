/**********************************************************************************************
*
*   [gX: src/tools/gfx/fx_panel.cpp]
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

//ai: GX-I194 — FX lab split out of gfx_editor.cpp: fog, fog volume, bloom,
//    godrays, lens flare and diffraction. No editor state; color edit and the
//    wrapped hint arrive as callbacks.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "fx_panel.h"
#include "gfx_editor_ui.h"
#include "../../renderer/gfx.h"
#include "../imgui/imgui.h"

static gX_I1 (*s_colorEdit)(const gX_I8 *, gX_Color *);
static gX_I0 (*s_textDisabled)(const gX_I8 *);

static gX_I0 gfx_bloom_panel(gX_RendererGFX *gfx) {
    gX_I1 basicVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"bloom",
        GX_SETTINGS_UI_BASIC);
    gX_I1 shapeVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"bloom_shape",
        GX_SETTINGS_UI_ADVANCED);
    gX_I1 autoVisible = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"bloom_auto_exposure",
        GX_SETTINGS_UI_EXPERT);
    if (!basicVisible || !ImGui::CollapsingHeader("Bloom")) return;
    gX_I1 bloom = gfx->state.ENABLE_BLOOM ? 1 : 0;
    if (ImGui::Checkbox("enable HDR composite + bloom", (bool *)&bloom))
        gfx->state.ENABLE_BLOOM = bloom;
    if (gfx->common.displayTarget == &gfx->sceneColorLDR.wrapper.rt)
        s_textDisabled(
            "Direct LDR: legacy unencoded UNORM; no exposure or transfer applied.");
    ImGui::DragFloat("threshold", &gfx->bloom.threshold, 0.01f, 0.0f, 4.0f);
    ImGui::DragFloat("knee", &gfx->bloom.knee, 0.01f, 0.0f, 1.0f);
    ImGui::DragFloat("intensity##bloom", &gfx->bloom.intensity, 0.01f, 0.0f, 4.0f);
    ImGui::DragFloat("manual exposure", &gfx->bloom.exposure, 0.01f, 0.0f, 4.0f);
    if (shapeVisible) {
        ImGui::DragFloat("blur amount", &gfx->bloom.blurAmount, 0.01f, 0.0f, 4.0f);
        ImGui::DragFloat("vignette", &gfx->bloom.vignette, 0.01f, 0.0f, 2.0f);
        ImGui::DragFloat("saturation", &gfx->bloom.saturation, 0.01f, 0.0f, 2.0f);
        ImGui::DragFloat("contrast", &gfx->bloom.contrast, 0.01f, 0.0f, 2.0f);
    }
    if (autoVisible) {
        gX_I1 autoExposure = gfx->bloom.autoExposure ? 1 : 0;
        if (ImGui::Checkbox("auto exposure", (bool *)&autoExposure))
            gfx->bloom.autoExposure = autoExposure;
        ImGui::DragFloat("exposure compensation", &gfx->bloom.exposureCompensation, 0.01f, -8.0f, 8.0f);
        ImGui::DragFloat("auto exposure min", &gfx->bloom.exposureMin, 0.01f, 0.01f, 8.0f);
        ImGui::DragFloat("auto exposure max", &gfx->bloom.exposureMax, 0.01f, 0.01f, 16.0f);
        ImGui::Text("effective exposure %.3f (%s)",
            gX_RendererGFX_Bloom_EffectiveExposure(gfx),
            gfx->bloom.autoExposure ? "adapted, manual in Raw" : "manual");
    }
}

static gX_I0 gfx_fog_panel(gX_RendererGFX *gfx) {
    if (!ImGui::CollapsingHeader("Fog")) return;
    gX_I1 fe = gfx->state.ENABLE_FOG ? 1 : 0;
    if (ImGui::Checkbox("enable fog", (bool *)&fe))
        gfx->state.ENABLE_FOG = fe ? 1 : 0;
    ImGui::DragFloat("near", &gfx->fog.near, 1.0f, 0.0f, 500.0f);
    ImGui::DragFloat("far", &gfx->fog.far, 5.0f, 1.0f, 2000.0f);
    bool matchVoid = gfx->fog.matchVoidColor != 0;
    if (ImGui::Checkbox("match void color", &matchVoid)) {
        gfx->fog.matchVoidColor = matchVoid ? 1 : 0;
        if (matchVoid) gfx->fog.color = gfx->sky.color;
    }
    ImGui::BeginDisabled(gfx->fog.matchVoidColor != 0);
    s_colorEdit("color##fog", &gfx->fog.color);
    ImGui::EndDisabled();
    if (gfx->fog.matchVoidColor)
        ImGui::TextDisabled("Linked to Sky > color; disable to keep a manual fog color.");
    ImGui::DragFloat("height density", &gfx->fog.heightDensity, 0.001f, 0.0f, 0.5f, "%.4f");
    ImGui::DragFloat("height base", &gfx->fog.heightBase, 0.1f, -50.0f, 100.0f);
}

//[ai: reason="visible defaults must also turn volume fog on"]
static gX_I0 gfx_fogvolume_panel(gX_RendererGFX *gfx) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"fog_volume",
            GX_SETTINGS_UI_ADVANCED)) return;
    if (!ImGui::CollapsingHeader("Fog Volume")) return;
    gX_I1 ve = gfx->state.ENABLE_VOLUME_FOG ? 1 : 0;
    if (ImGui::Checkbox("enable volume fog", (bool *)&ve))
        gfx->state.ENABLE_VOLUME_FOG = ve ? 1 : 0;
    ImGui::DragFloat("density##fog_volume", &gfx->fogVolume.density, 0.001f, 0.001f, 0.1f, "%.4f");
    ImGui::DragFloat("height falloff", &gfx->fogVolume.heightFalloff, 0.05f, 0.1f, 20.0f);
    ImGui::DragFloat("scattering", &gfx->fogVolume.scattering, 0.01f, 0.0f, 1.0f);
    ImGui::DragFloat("hg asymmetry", &gfx->fogVolume.hgAsymmetry, 0.01f, -0.9f, 0.9f);
    s_colorEdit("color##fog_volume", &gfx->fogVolume.color);
    gX_I1 matchFog = gfx->fogVolume.matchSceneFog ? 1 : 0;
    if (ImGui::Checkbox("match scene fog color", (bool *)&matchFog))
        gfx->fogVolume.matchSceneFog = matchFog ? 1 : 0;
    if (ImGui::Button("visible defaults")) {
        gfx->state.ENABLE_VOLUME_FOG = 1;
        gfx->fogVolume.density = 0.003f;
        gfx->fogVolume.heightFalloff = 1.2f;
        gfx->fogVolume.scattering = 1.0f;
        gfx->fogVolume.hgAsymmetry = 0.85f;
        gfx->fogVolume.color = (gX_Color){255, 255, 255, 255};
        gfx->fogVolume.matchSceneFog = 1;
    }
    ImGui::SameLine();
    ImGui::TextDisabled("0.003 density; enables volume fog; follows scene fog color");
}

static gX_I0 gfx_godray_panel(gX_RendererGFX *gfx) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"godrays",
            GX_SETTINGS_UI_ADVANCED)) return;
    if (!ImGui::CollapsingHeader("Godrays")) return;
    gX_I1 ge = gfx->state.ENABLE_GODRAYS ? 1 : 0;
    if (ImGui::Checkbox("enable godrays", (bool *)&ge))
        gfx->state.ENABLE_GODRAYS = ge ? 1 : 0;
    int dn = gfx->godray.density;
    if (ImGui::SliderInt("density##godray", &dn, 1, 128)) gfx->godray.density = dn;
    ImGui::DragFloat("decay", &gfx->godray.decay, 0.005f, 0.5f, 1.0f);
    ImGui::DragFloat("weight", &gfx->godray.weight, 0.05f, 0.0f, 10.0f);
    ImGui::DragFloat("exposure", &gfx->godray.exposure, 0.01f, 0.0f, 2.0f);
}

static gX_I0 gfx_lensflare_panel(gX_RendererGFX *gfx) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"lensflare",
            GX_SETTINGS_UI_ADVANCED)) return;
    if (!ImGui::CollapsingHeader("Lensflare")) return;
    gX_I1 le = gfx->state.ENABLE_LENS_FLARE ? 1 : 0;
    if (ImGui::Checkbox("enable lensflare", (bool *)&le))
        gfx->state.ENABLE_LENS_FLARE = le ? 1 : 0;
    ImGui::DragFloat("intensity##lensflare", &gfx->lensflare.intensity, 0.02f, 0.0f, 4.0f);
    ImGui::DragFloat("dispersal", &gfx->lensflare.dispersal, 0.02f, 0.0f, 4.0f);
}

static gX_I0 gfx_diffraction_panel(gX_RendererGFX *gfx) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"diffraction",
            GX_SETTINGS_UI_ADVANCED)) return;
    if (!ImGui::CollapsingHeader("Diffraction spikes")) return;
    gX_I1 enabled = gfx->state.ENABLE_DIFFRACTION ? 1 : 0;
    if (ImGui::Checkbox("enable diffraction##diffraction", (bool *)&enabled))
        gfx->state.ENABLE_DIFFRACTION = enabled ? 1 : 0;
    ImGui::TextDisabled("Bright HDR glints only; scene-authored.");
    ImGui::DragFloat("threshold##diffraction", &gfx->diffraction.threshold,
        0.05f, 0.0f, 20.0f);
    ImGui::DragFloat("knee##diffraction", &gfx->diffraction.knee,
        0.005f, 0.0f, 2.0f);
    ImGui::DragFloat("intensity##diffraction", &gfx->diffraction.intensity,
        0.01f, 0.0f, 8.0f);
    ImGui::DragFloat("length##diffraction", &gfx->diffraction.length,
        0.001f, 0.005f, 0.3f, "%.3f");
    static const gX_I32 bladeValues[] = { 4, 6, 8, 9 };
    static const gX_I8 *bladeNames[] = { "4", "6", "8", "9" };
    gX_I32 bladeIndex = 1;
    for (gX_I32 i = 0; i < 4; i++)
        if (gfx->diffraction.blades == bladeValues[i]) bladeIndex = i;
    if (ImGui::Combo("blades##diffraction", &bladeIndex, bladeNames, 4))
        gfx->diffraction.blades = bladeValues[bladeIndex];
    ImGui::DragFloat("rotation##diffraction", &gfx->diffraction.rotation,
        0.01f, 0.0f, 6.283185f, "%.2f rad");
    ImGui::DragFloat("chromatic##diffraction", &gfx->diffraction.chromatic,
        0.01f, 0.0f, 1.0f);
    ImGui::DragFloat("sparkle##diffraction", &gfx->diffraction.sparkle,
        0.01f, 0.0f, 1.0f);
    gX_I32 taps = gfx->diffraction.taps;
    if (ImGui::SliderInt("taps##diffraction", &taps, 4, 16))
        gfx->diffraction.taps = taps;
    ImGui::TextDisabled("Threshold is HDR luma; lower values catch more glints.");
}
gX_I0 gfx_editor_fx_lab(gX_RendererGFX *gfx,
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *),
    gX_I0 (*TextDisabled)(const gX_I8 *))
{
    s_colorEdit = ColorEdit;
    s_textDisabled = TextDisabled;
    gfx_fog_panel(gfx);
    gfx_fogvolume_panel(gfx);
    gfx_bloom_panel(gfx);
    gfx_godray_panel(gfx);
    gfx_lensflare_panel(gfx);
    gfx_diffraction_panel(gfx);
}

#endif //gX_ENABLE_RENDERER
