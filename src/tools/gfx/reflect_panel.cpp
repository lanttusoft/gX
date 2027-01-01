/**********************************************************************************************
*
*   [gX: src/tools/gfx/reflect_panel.cpp]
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

//ai: GX-I194 — Reflect lab panel split out of gfx_editor.cpp. Normal-buffer
//    switching and the wrapped hint stay editor services.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "reflect_panel.h"
#include "gfx_editor_ui.h"
#include "../../renderer/gfx.h"
#include "../imgui/imgui.h"

static gX_I0 (*s_ssrNormalBufferSet)(gX_RendererGFX *, gX_I1);
static gX_I0 (*s_textDisabled)(const gX_I8 *);

//[ai: idea=GX-I364] reflect-panel bounce fields share the runtime clamp.
gX_I0 gfx_editor_reflect_panel(gX_RendererGFX *gfx,
    gX_I0 (*SSRNormalBufferSet)(gX_RendererGFX *, gX_I1),
    gX_I0 (*TextDisabled)(const gX_I8 *))
{
    s_ssrNormalBufferSet = SSRNormalBufferSet;
    s_textDisabled = TextDisabled;
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"reflect",
            GX_SETTINGS_UI_ADVANCED)) return;
    if (!ImGui::CollapsingHeader("Reflect")) return;
    gX_I1 se = gfx->state.ENABLE_SSR ? 1 : 0;
    if (ImGui::Checkbox("SSR", (bool *)&se)) gfx->state.ENABLE_SSR = se ? 1 : 0;
    gX_I1 ssrHdr = gfx->state.SSR_HDR ? 1 : 0;
    if (ImGui::Checkbox("HDR reflect resolve", (bool *)&ssrHdr))
        gfx->state.SSR_HDR = ssrHdr ? 1 : 0;
    s_textDisabled(
        "HDR resolves SSR in the linear scene before display; off keeps the "
        "legacy post-display composite.");
    ImGui::TextDisabled("SSR is global and independent of planar captures; Surface > receive SSR opts each model in or out.");
    gX_I1 re = gfx->state.ENABLE_REFLECTIONS ? 1 : 0;
    if (ImGui::Checkbox("environment reflections", (bool *)&re))
        gfx->state.ENABLE_REFLECTIONS = re ? 1 : 0;
    ImGui::TextDisabled("Environment cubemap/probe reflections are independent of both SSR and planar.");
    gX_I1 planar = gfx->state.ENABLE_PLANAR_REFLECTIONS ? 1 : 0;
    if (ImGui::Checkbox("planar captures", (bool *)&planar))
        gfx->state.ENABLE_PLANAR_REFLECTIONS = planar ? 1 : 0;
    gX_I1 av = gfx->state.ENABLE_SSR_AUXVIEW ? 1 : 0;
    if (ImGui::Checkbox("planar SSR fallback", (bool *)&av))
        gfx->state.ENABLE_SSR_AUXVIEW = av ? 1 : 0;
    ImGui::TextDisabled("Fallback is optional; SSR-only models do not create a planar capture.");
    gX_I1 normalBuffer = gfx->ssr.normalBufferEnabled ? 1 : 0;
    if (ImGui::Checkbox("raster normal buffer (experimental)", (bool *)&normalBuffer))
        s_ssrNormalBufferSet(gfx, normalBuffer);
    ImGui::TextDisabled("normal target: %s", gfx->ssr.normalMap.wrapper.loadingState.loaded ? "loaded" : "not loaded");
    //ai: SSR march scale — half/quarter trade reflection sharpness for GPU.
    const char *ssrResolutionLabels[] = {"Full", "Half", "Quarter"};
    int ssrResolution = gfx->ssr.resolutionDivisor == 4 ? 2
        : (gfx->ssr.resolutionDivisor == 2 ? 1 : 0);
    if (ImGui::Combo("march resolution", &ssrResolution,
            ssrResolutionLabels, 3)) {
        gfx->ssr.resolutionDivisor = ssrResolution == 2 ? 4
            : (ssrResolution == 1 ? 2 : 1);
    }
    ImGui::TextDisabled("Half/quarter soften reflections; the target resizes next frame.");
    int ms = gfx->ssr.maxSteps;
    if (ms < 4) ms = 4;
    if (ms > 256) ms = 256;
    if (ImGui::SliderInt("max steps", &ms, 4, 256)) gfx->ssr.maxSteps = ms;
    ImGui::DragFloat("step size", &gfx->ssr.stepSize, 0.005f, 0.005f, 0.5f, "%.3f");
    gX_F32 maxDistance = gX_RendererGFX_SSR_ClampMaxDistance(gfx->ssr.maxDistance);
    if (ImGui::DragFloat("max distance", &maxDistance, 0.5f,
            gX_GFX_SSR_MIN_DISTANCE, gX_GFX_SSR_MAX_DISTANCE_LIMIT))
        gfx->ssr.maxDistance = gX_RendererGFX_SSR_ClampMaxDistance(maxDistance);
    ImGui::DragFloat("depth bias", &gfx->ssr.depthBias, 0.0005f, 0.0f, 0.05f, "%.4f");
    ImGui::DragFloat("opacity", &gfx->ssr.opacity, 0.01f, 0.0f, 1.0f);
    ImGui::DragFloat("roughness", &gfx->ssr.roughness, 0.01f, 0.0f, 1.0f);
    ImGui::DragFloat("max lod", &gfx->ssr.maxLod, 0.05f, 0.0f, 8.0f);
    ImGui::DragFloat("edge fade", &gfx->ssr.edgeFade, 0.01f, 0.0f, 1.0f);
    int mb = gX_RendererGFX_SSR_ClampMaxBounces(gfx->ssr.maxBounces);
    if (ImGui::SliderInt("bounces", &mb, 0, gX_GFX_SSR_MAX_BOUNCE_LIMIT))
        gfx->ssr.maxBounces = gX_RendererGFX_SSR_ClampMaxBounces(mb);
    gX_F32 bounceAtten = gX_RendererGFX_SSR_ClampBounceAtten(
        gfx->ssr.bounceAtten);
    if (ImGui::DragFloat("bounce atten", &bounceAtten, 0.01f, 0.0f, 1.0f))
        gfx->ssr.bounceAtten = gX_RendererGFX_SSR_ClampBounceAtten(
            bounceAtten);
    if (ImGui::TreeNode("Hit accuracy")) {
        ImGui::DragFloat("maximum depth delta", &gfx->ssr.maxDepthDelta,
            0.0001f, 0.0001f, 0.05f, "%.5f");
        ImGui::DragFloat("world-space gap threshold", &gfx->ssr.worldGapThreshold,
            0.01f, 0.01f, 10.0f);
        ImGui::DragFloat("final depth threshold", &gfx->ssr.finalDepthThreshold,
            0.0001f, 0.0001f, 0.05f, "%.5f");
        ImGui::DragFloat("hit facing threshold", &gfx->ssr.hitFacingThreshold,
            0.01f, -1.0f, 1.0f);
        ImGui::TreePop();
    }
    //opencode: global reflection strength — scales BOTH the planar
    //   mix and the cubemap add (reflectionBias). Was mislabeled
    //   "planar bias" with a 0..0.05 range that snapped the 0.5 default
    //   down on first drag, silently killing env reflections.
    ImGui::DragFloat("reflection bias", &gfx->reflection.bias, 0.005f, 0.0f, 1.0f, "%.3f");
    ImGui::Text("planar: %s cube: %s",
        gfx->reflection.filledThisFrame ? "fresh" : "stale",
        gfx->reflection.cubeUpdatedThisFrame ? "fresh" : "stale");
}
#endif //gX_ENABLE_RENDERER
