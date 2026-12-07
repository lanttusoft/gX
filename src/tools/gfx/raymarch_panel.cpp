/**********************************************************************************************
*
*   [gX: src/tools/gfx/raymarch_panel.cpp]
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

//ai: GX-I194 — raymarch authoring panel split out of gfx_editor.cpp. Editor
//    services (color edit, wrapped hint, texture browser, basename) arrive as
//    callbacks; the panel owns only its preset/status state and the renderer
//    module it edits.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "raymarch_panel.h"
#include "gfx_editor_ui.h"
#include "../../common/error.h"
#include "../../common/log.h"
#include "../../main.h"
#include "../../renderer/renderer.h"
#include "../../renderer/gfx.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

//opencode: raymarch editor panel (revival authoring surface): preset path,
//   status and the one-shot UI trace for the gate.
static gX_I8 s_rmPresetPath[512] = {0};
static gX_I8 s_rmStatus[320] = {0};
static gX_I1 s_rmStatusOK = 0;
static gX_I1 s_rmUiTraced = 0;
static gX_I1 s_ppUiTraced = 0;
static gX_I1 s_raymarchComposite = 0;
//opencode: raymarch preset gallery (folder list + built-in picker).
static FilePathList s_rmPresetFiles = {0};
static gX_I1 s_rmPresetListLoaded = 0;
static gX_I8 s_rmPresetSelected[512] = {0};
static gX_I32 s_rmBuiltinIndex = 0;

static gX_I0 gfx_raymarch_preset_list_release(gX_I0) {
    if (s_rmPresetFiles.paths) UnloadDirectoryFiles(s_rmPresetFiles);
    memset(&s_rmPresetFiles, 0, sizeof(s_rmPresetFiles));
}

static gX_I0 gfx_raymarch_preset_list_refresh(gX_I0) {
    gfx_raymarch_preset_list_release();
    s_rmPresetFiles = LoadDirectoryFilesEx("resources/tools/raymarch",
        "FILES*", false);
    s_rmPresetListLoaded = 1;
}

//ai: 8x8 node workspace; validation permits forward references but rejects cycles and unsafe repeat domains.
static gX_I0 gfx_raymarch_item_evidence(const char *name);
static gX_I0 gfx_raymarch_graph_panel(gX_RendererRaymarch *rm)
{
    const char *fixture = getenv("GX_RAYMARCH_EDITOR_INSPECT");
    if (fixture && fixture[0] == '2') ImGui::SetNextItemOpen(true,ImGuiCond_Always);
    if (!ImGui::CollapsingHeader("SDF node matrix")) return;
    static gX_I32 selected = 0;
    static const char *operations[] = {"empty","object","union","A minus B","intersection",
        "smooth union","smooth A minus B","smooth intersection","infinite repeat","finite repeat"};
    ImGui::PushItemWidth(140);
    ImGui::DragInt("output (-1: bypass)", &rm->graph.root, 0.1f, -1, 63);
    gfx_raymarch_item_evidence("graph_output");
    float width = fmaxf(16.0f,(ImGui::GetContentRegionAvail().x-7*ImGui::GetStyle().ItemSpacing.x)/8);
    for (gX_I32 i = 0; i < GX_RM_GRAPH_SLOTS; i++)
    {
        ImGui::PushID(i);
        gX_I8 label[16];
        snprintf(label,sizeof(label),"%02d%s",i,i == rm->graph.root ? "*" : "");
        if (ImGui::Selectable(label,selected == i,0,ImVec2(width,20))) selected = i;
        if (i == 63) gfx_raymarch_item_evidence("graph_slot63");
        if (i%8 != 7) ImGui::SameLine();
        ImGui::PopID();
    }
    gX_F32v4 *node = &rm->graph.nodes[selected];
    gX_I32 operation = isfinite(node->x) && node->x >= 0 && node->x < 10 ? (gX_I32)node->x : 0;
    if (ImGui::Combo("operation",&operation,operations,10))
    {
        *node = (gX_F32v4){(gX_F32)operation,0,0,0.25f};
        rm->graph.domains[selected] = (gX_F32v4){4,0,0,1};
    }
    gfx_raymarch_item_evidence("graph_operation");
    if (operation)
    {
        gX_I32 a = isfinite(node->y) && fabsf(node->y) < 100000 ? (gX_I32)node->y : -1;
        if (ImGui::DragInt(operation == 1 ? "object slot" : "input A",&a,0.1f,-1,63)) node->y = (gX_F32)a;
        if (operation >= 2 && operation <= 7)
        {
            gX_I32 b = isfinite(node->z) && fabsf(node->z) < 100000 ? (gX_I32)node->z : -1;
            if (ImGui::DragInt("input B",&b,0.1f,-1,63)) node->z = (gX_F32)b;
            if (operation >= 5) ImGui::DragFloat("smoothness",&node->w,0.02f,0,100);
        }
        if (operation >= 8)
        {
            gX_F32v4 *domain = &rm->graph.domains[selected];
            ImGui::DragFloat3("local period (0: off)",(float *)domain,0.05f,0,1000);
            if (operation == 9)
            {
                gX_I32 packed = isfinite(domain->w) && domain->w >= 0 && domain->w <= 16777215 ? (gX_I32)domain->w : 0;
                gX_I32 limits[3] = {packed&255,(packed>>8)&255,(packed>>16)&255};
                if (ImGui::DragInt3("copies each side",limits,0.1f,0,255)
                    && limits[0] >= 0 && limits[0] <= 255 && limits[1] >= 0 && limits[1] <= 255
                    && limits[2] >= 0 && limits[2] <= 255)
                    domain->w = (gX_F32)(limits[0]+256*limits[1]+65536*limits[2]);
            }
            ImGui::TextWrapped("Phase 1 repeats an object node containing a sphere or box. Enabled periods must fit its full local extent.");
        }
        if (ImGui::SmallButton("Use selected as output")) rm->graph.root = selected;
    }
    gX_RendererRaymarch_Graph_Compile(rm);
    if (rm->graph.error[0]) ImGui::TextWrapped("%s; rendering independent objects.",rm->graph.error);
    else ImGui::TextDisabled("%d/32 reachable nodes; * marks output",rm->graph.count);
    ImGui::PopItemWidth();
}

//ai: opt-in audit evidence refers to the rendered item, not merely a panel call.
static gX_I0 gfx_raymarch_item_evidence(const char *name)
{
    if (!getenv("GX_RAYMARCH_EDITOR_INSPECT")) return;
    ImVec2 low = ImGui::GetItemRectMin(), high = ImGui::GetItemRectMax();
    ImVec2 window = ImGui::GetWindowPos(), size = ImGui::GetWindowSize();
    gX_I32 visible = ImGui::IsItemVisible() && low.x >= window.x
        && low.y >= window.y && high.x <= window.x + size.x
        && high.y <= window.y + size.y;
    gX_TraceLog(gX_LOG_NOTICE, "GFX_RAYMARCH_ITEM: frame=%d name=%s visible=%d rect=%.1f,%.1f,%.1f,%.1f",
        ImGui::GetFrameCount(), name, visible, low.x, low.y, high.x, high.y);
}

//ai: dimensions use primitive semantics rather than an unlabeled vec4.
static gX_I0 gfx_raymarch_dimensions(gX_I32 type, gX_F32v4 *values)
{
    static const char *labels[14][4] = {
        {"radius"}, {"half width","half height","half depth"},
        {"ring radius","tube radius"}, {"half width","half height","half depth","edge thickness"},
        {"radius","half height"}, {0}, {0}, {0}, {0},
        {"half width","half height","half depth"}, {"half length","radius"},
        {"size"}, {"half width","half height","half depth","corner radius"},
        {"radius","half height"}};
    if (type < 0 || type >= 14) return;
    if (type == 6 || type == 8) {
        ImGui::TextDisabled("This procedural type has fixed dimensions; use axis scale.");
        return;
    }
    if (type == 5) {
        gX_F32 angle = atan2f(values->x, values->y) * 57.29577951f;
        if (ImGui::DragFloat("half-angle (degrees)", &angle, 0.2f, 1.0f, 89.0f)) {
            values->x = sinf(angle * 0.01745329252f);
            values->y = cosf(angle * 0.01745329252f);
        }
        ImGui::DragFloat("height", &values->z, 0.02f, 0.01f, 100.0f);
        return;
    }
    if (type == 7) {
        ImGui::DragFloat("derivative seed", &values->x, 0.05f, 1.0f, 64.0f);
        ImGui::DragFloat("power", &values->y, 0.05f, 2.0f, 16.0f);
        gX_I32 iterations = (gX_I32)values->z;
        if (ImGui::DragInt("iterations", &iterations, 0.1f, 1, 32)) values->z = (gX_F32)iterations;
        ImGui::DragFloat("bailout radius", &values->w, 0.05f, 2.0f, 64.0f);
        return;
    }
    gX_F32 *components[4] = {&values->x,&values->y,&values->z,&values->w};
    for (gX_I32 j = 0; j < 4; j++) {
        gX_F32 upper = j == 3 && (type == 3 || type == 12)
            ? fmaxf(0.01f, fminf(values->x, fminf(values->y, values->z))) : 100.0f;
        if (labels[type][j]) ImGui::DragFloat(labels[type][j], components[j],
            0.02f, j == 0 && type == 10 ? 0.0f : 0.01f, upper);
    }
}

//ai: neutral world orientation compensates the shader's implicit per-slot yaw.
static gX_I0 gfx_raymarch_transform_reset(gX_RendererRaymarch *rm, gX_I32 index)
{
    gX_F32 angle = (gX_F32)index * 1.256f;
    gX_F32 c = cosf(angle), s = sinf(angle);
    rm->objects.matX[index] = (gX_F32v3){c,0,-s};
    rm->objects.matY[index] = (gX_F32v3){0,1,0};
    rm->objects.matZ[index] = (gX_F32v3){s,0,c};
}

//opencode: raymarch authoring panel (revival): live parameter editing plus
//   the restored preset schema's save/load and a shader hot-reload button.
gX_I0 gfx_editor_raymarch_panel(gX_RendererRaymarch *rm, gX_I1 HasGFX,
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *),
    gX_I0 (*TextDisabled)(const gX_I8 *),
    gX_I0 (*BrowseTexture)(gX_I32 Kind, gX_I32 Slot),
    const gX_I8 *(*Basename)(const gX_I8 *))
{
    if (!gfx_ui_section((const gX_I8 *)"raymarch",
            GX_SETTINGS_UI_EXPERT)) return;
    ImGui::SeparatorText("Raymarch");
    bool raymarchScene = (maindata.masterIndex == gX_SCENE_RENDERER_RAYMARCH);
    if (!raymarchScene) {
        //ai: hybrid owns the shared camera and full resolution; legacy modes cannot fight its routing.
        bool hybridDepth = renderer.state.raymarchDepth == 1;
        if (ImGui::Checkbox("hybrid depth (opaque)##rm", &hybridDepth))
            gX_Renderer_RaymarchDepth_Set(hybridDepth);
        gfx_raymarch_item_evidence("hybrid_depth");
        TextDisabled("Experimental: shared camera; color honors render scale (0.35 default, raise for quality), after GFX effects.");
        bool sharedDepth = renderer.state.raymarchDepth == 2;
        if (ImGui::Checkbox("shared scene depth (experimental)##rm", &sharedDepth))
            gX_Renderer_RaymarchDepth_Set(sharedDepth ? 2 : 0);
        gfx_raymarch_item_evidence("shared_depth");
        TextDisabled("Before effects; normals opt-in, no SDF motion vectors yet.");
        ImGui::BeginDisabled(renderer.state.raymarchDepth != 0);
        bool raymarchView = renderer.raymarch.state.DRAW_ALL != 0;
        if (ImGui::Checkbox("view raymarch module##rm", &raymarchView)) {
            renderer.raymarch.state.DRAW_ALL = raymarchView ? 1 : 0;
            renderer.raymarch.state.UPDATE_ALL = raymarchView ? 1 : 0;
        }
        ImGui::SameLine();
        ImGui::TextDisabled("draws over the current scene");
        bool composite = s_raymarchComposite != 0;
        if (ImGui::Checkbox("composite raymarch backdrop##rm", &composite)) {
            s_raymarchComposite = composite ? 1 : 0;
            gX_Renderer_RaymarchComposite_Set(s_raymarchComposite);
            if (s_raymarchComposite) raymarchView = 1;
        }
        if (s_raymarchComposite) {
            ImGui::SameLine();
            ImGui::TextDisabled("gfx blended over raymarch");
        }
        ImGui::EndDisabled();
        if (!raymarchView && !s_raymarchComposite && !renderer.state.raymarchDepth) return;
    }
    ImGui::TextDisabled("%s", (const char *)rm->name);
    bool inspectFixture = getenv("GX_RAYMARCH_EDITOR_INSPECT") != NULL;
    //ai: expose the preset clock with play/pause, scrubbing, and an explicit reset.
    if (inspectFixture) ImGui::SetNextItemOpen(false, ImGuiCond_Always);
    if (ImGui::CollapsingHeader("Time")) {
        bool animate = rm->state.useInternalTime != 0;
        if (ImGui::Checkbox("animate##rmTime", &animate))
            rm->state.useInternalTime = animate;
        ImGui::DragFloat("seconds##rmTime", &rm->state.time, 0.05f, 0.0f,
            100000.0f);
        if (ImGui::SmallButton("Reset##rmTime")) rm->state.time = 0.0f;
        ImGui::TextDisabled("Pause preserves time; water/cloud speeds drive motion.");
    }
#ifndef GX_LEAN_RELEASE
    if (ImGui::CollapsingHeader("Camera")) {
        bool internalCamera = rm->state.useInternalCamera != 0;
        if (ImGui::Checkbox("internal raymarch camera##rm", &internalCamera))
            rm->state.useInternalCamera = internalCamera ? 1 : 0;
        if (internalCamera) {
            gX_Camera3D *view = &rm->camera.camera.camera3D;
            ImGui::DragFloat3("position##rmCam", (float *)&view->position, 0.05f);
            ImGui::DragFloat3("target##rmCam", (float *)&view->target, 0.05f);
            ImGui::DragFloat3("up##rmCam", (float *)&view->up, 0.01f);
            ImGui::DragFloat("fov##rmCam", &view->fovy, 0.5f, 10.0f, 120.0f);
        } else {
            ImGui::TextDisabled("using the scene camera; enable for a separate RM view");
        }
    }
#endif
    if (inspectFixture) ImGui::SetNextItemOpen(false, ImGuiCond_Always);
    if (ImGui::CollapsingHeader("Render")) {
        static const char *qualities[] = {"Draft (25%)", "Balanced (35%)",
            "High (50%)", "Full (100%)"};
        gX_I32 quality = gX_RendererRaymarch_Quality_Get(rm);
        if (ImGui::BeginCombo("quality##rm", quality < 0 ? "Custom" : qualities[quality])) {
            for (gX_I32 q = 0; q < 4; q++) {
                if (ImGui::Selectable(qualities[q], q == quality))
                    gX_RendererRaymarch_Quality_Set(rm, q);
            }
            ImGui::EndCombo();
        }
        TextDisabled("Quality adjusts resolution, steps and bounces; features stay unchanged.");
        //ai: colorIsRGB is legacy preset state; the bundled shader is vec4, so
        //    it is not an authoring switch.
        //ai: proxy wireframe mode — stop the SDF march, draw line proxies.
        bool proxy = rm->flags.enableProxy != 0;
        if (ImGui::Checkbox("proxy wireframe##rm", &proxy))
            rm->flags.enableProxy = proxy ? 1 : 0;
        if (rm->flags.enableProxy)
            ImGui::TextDisabled("SDF march off — object/terrain wireframes only");
        if (gfx_ui_section((const gX_I8 *)"raymarch_tracing",
                GX_SETTINGS_UI_EXPERT)
            && ImGui::TreeNode("Advanced tracing##rm")) {
            ImGui::DragInt("steps##rm", &rm->parameters.steps, 1.0f, 1, 512);
            ImGui::DragInt("bounces##rm", &rm->parameters.bounces, 0.1f, 1, 8);
            ImGui::DragInt("steps per bounce (0 = shared)##rm", &rm->parameters.stepsPerBounce, 1.0f, 0, 512);
            ImGui::DragFloat("render scale##rm", &rm->parameters.renderScale, 0.01f, 0.1f, 1.0f);
            ImGui::DragFloat("near##rm", &rm->parameters.near, 0.001f, 0.0001f, 1.0f);
            ImGui::DragFloat("far##rm", &rm->parameters.far, 1.0f, 1.0f, 2000.0f);
            ImGui::DragFloat("epsilon##rm", &rm->parameters.epsilon, 0.0001f, 0.00001f, 0.1f);
#ifndef GX_LEAN_RELEASE
            ImGui::DragFloat("step max (0 = none)##rm", &rm->parameters.stepMax, 0.1f, 0.0f, 100.0f);
            ImGui::DragFloat("distance total (0 = far)##rm", &rm->parameters.distTotal, 1.0f, 0.0f, 5000.0f);
            if (ImGui::TreeNode("correction polynomial##rm")) {
                for (gX_I32 i = 0; i < GX_RM_POLYNOMIAL_SIZE; i++) {
                    ImGui::PushID(i);
                    ImGui::DragFloat("coefficient##rmPoly",
                        &rm->parameters.correctionPolynomial[i], 0.001f,
                        -10.0f, 10.0f, "%.3f",
                        ImGuiSliderFlags_AlwaysClamp);
                    ImGui::PopID();
                }
                if (ImGui::SmallButton("Reset polynomial##rm")) {
                    static const gX_F32 defaults[GX_RM_POLYNOMIAL_SIZE] = {
                        1.0f, 0.0f, 0.0f, 0.0f, 0.01f, 0.0f, 0.0f, 0.2f };
                    memcpy(rm->parameters.correctionPolynomial, defaults,
                        sizeof(defaults));
                }
                ImGui::TreePop();
            }
#endif
            ImGui::TreePop();
        }
        bool terrain = rm->flags.enableTerrain != 0;
        bool grid = rm->flags.enableTerrainGrid != 0;
        bool water = rm->flags.enableWater != 0;
        bool fog = rm->flags.enableFog != 0;
        bool sky = rm->flags.enableSky != 0;
        bool ao = rm->flags.enableAO != 0;
        bool objects = rm->flags.enableObjects != 0;
        bool lights = rm->flags.enableLights != 0;
        if (ImGui::Checkbox("terrain##rm", &terrain))
            rm->flags.enableTerrain = terrain ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("grid##rm", &grid))
            rm->flags.enableTerrainGrid = grid ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("water##rm", &water))
            rm->flags.enableWater = water ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("fog##rm", &fog))
            rm->flags.enableFog = fog ? 1 : 0;
        if (ImGui::Checkbox("sky##rm", &sky))
            rm->flags.enableSky = sky ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("AO##rm", &ao))
            rm->flags.enableAO = ao ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("objects##rm", &objects))
            rm->flags.enableObjects = objects ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("lights##rm", &lights))
            rm->flags.enableLights = lights ? 1 : 0;
#ifndef GX_LEAN_RELEASE
        if (ImGui::TreeNode("Runtime feature flags##rm")) {
            bool sunShadows = rm->flags.enableSunShadows != 0;
            bool objectGlow = rm->flags.enableObjectGlow != 0;
            bool lightShadows = rm->flags.enableLightShadows != 0;
            bool lightGlow = rm->flags.enableLightGlow != 0;
            bool lightIllumination = rm->flags.enableLightIllumination != 0;
            bool frag = rm->flags.enableFrag != 0;
            bool sampleSign = rm->flags.enableSampleSign != 0;
            bool sampleLastStep = rm->flags.enableSampleLastStep != 0;
            bool proceduralSky = rm->flags.enableProceduralSky != 0;
            if (ImGui::Checkbox("sun shadows##rmFlags", &sunShadows))
                rm->flags.enableSunShadows = sunShadows ? 1 : 0;
            ImGui::SameLine();
            if (ImGui::Checkbox("object glow##rmFlags", &objectGlow))
                rm->flags.enableObjectGlow = objectGlow ? 1 : 0;
            if (ImGui::Checkbox("light shadows##rmFlags", &lightShadows))
                rm->flags.enableLightShadows = lightShadows ? 1 : 0;
            ImGui::SameLine();
            if (ImGui::Checkbox("light glow##rmFlags", &lightGlow))
                rm->flags.enableLightGlow = lightGlow ? 1 : 0;
            if (ImGui::Checkbox("light illumination##rmFlags", &lightIllumination))
                rm->flags.enableLightIllumination = lightIllumination ? 1 : 0;
            ImGui::SameLine();
            if (ImGui::Checkbox("fragment shading##rmFlags", &frag))
                rm->flags.enableFrag = frag ? 1 : 0;
            if (ImGui::Checkbox("sample sign##rmFlags", &sampleSign))
                rm->flags.enableSampleSign = sampleSign ? 1 : 0;
            ImGui::SameLine();
            if (ImGui::Checkbox("sample last step##rmFlags", &sampleLastStep))
                rm->flags.enableSampleLastStep = sampleLastStep ? 1 : 0;
            if (ImGui::Checkbox("procedural sky##rmFlags", &proceduralSky))
                rm->flags.enableProceduralSky = proceduralSky ? 1 : 0;
            ImGui::TreePop();
        }
#endif
    }
    //ai: texturing header — skybox + tex0..2 paths, filters, reload, previews,
    //   and asset-browser pickers (mirrors the gfx texture targets).
    if (ImGui::CollapsingHeader("Textures")) {
        static const gX_I8 *rmFilters[] = {
            "point", "bilinear", "trilinear", "aniso 4x", "aniso 8x",
            "aniso 16x" };
        static const gX_I8 *rmSkyboxLayouts[] = {
            "auto", "line vertical", "line horizontal", "cross 3x4",
            "cross 4x3", "panorama" };
        ImGui::TextDisabled("skybox");
        ImGui::SetNextItemWidth(-140.0f);
        ImGui::InputText("##rmTexSky", (char *)rm->texture.skybox.path,
            sizeof(rm->texture.skybox.path));
        if (ImGui::IsItemDeactivatedAfterEdit())
            gX_RendererRaymarch_Texture_SetPath(rm, -1,
                rm->texture.skybox.path);
        ImGui::SameLine();
        ImGui::BeginDisabled(!HasGFX);
        if (ImGui::SmallButton("Browse##rmTexSky") && HasGFX)
            BrowseTexture(GFX_RAYMARCH_BROWSE_SKYBOX, -1);
        ImGui::EndDisabled();
        ImGui::SameLine();
        if (ImGui::SmallButton("Reload##rmTexSky"))
            gX_RendererRaymarch_Texture_Reload(rm, -1);
        {
            gX_I32 filter = rm->texture.skybox.filter;
            ImGui::SetNextItemWidth(120.0f);
            if (ImGui::Combo("filter##rmTexSky", &filter, rmFilters, 6)) {
                rm->texture.skybox.filter = filter;
                rm->texture.skybox.filterChanged = true;
                gX_RendererRaymarch_Texture_Reload(rm, -1);
            }
            ImGui::SameLine();
            gX_I32 layout = rm->texture.skybox.skyboxLayout;
            ImGui::SetNextItemWidth(140.0f);
            if (ImGui::Combo("layout##rmTexSky", &layout, rmSkyboxLayouts, 6)) {
                rm->texture.skybox.skyboxLayout = layout;
                gX_RendererRaymarch_Texture_Reload(rm, -1);
            }
        }
        for (gX_I32 slot = 0; slot < 3; slot++) {
            ImGui::PushID(200 + slot);
            gX_Texture_Wrapper *wrapper = &rm->texture.textures[slot];
            ImGui::TextDisabled("tex%d", slot);
            if (wrapper->loadingState.loaded && wrapper->texture.id > 0) {
                ImGui::Image((ImTextureID)(intptr_t)wrapper->texture.id,
                    ImVec2(48.0f, 48.0f));
                ImGui::SameLine();
            }
            ImGui::BeginGroup();
            ImGui::SetNextItemWidth(-140.0f);
            ImGui::InputText("##rmTexPath", (char *)wrapper->path,
                sizeof(wrapper->path));
            if (ImGui::IsItemDeactivatedAfterEdit())
                gX_RendererRaymarch_Texture_SetPath(rm, slot, wrapper->path);
            ImGui::BeginDisabled(!HasGFX);
            if (ImGui::SmallButton("Browse##rmTex") && HasGFX)
                BrowseTexture(GFX_RAYMARCH_BROWSE_TEX, slot);
            ImGui::EndDisabled();
            ImGui::SameLine();
            if (ImGui::SmallButton("Reload##rmTex"))
                gX_RendererRaymarch_Texture_Reload(rm, slot);
            {
                gX_I32 filter = wrapper->filter;
                ImGui::SetNextItemWidth(120.0f);
                if (ImGui::Combo("filter##rmTex", &filter, rmFilters, 6)) {
                    wrapper->filter = filter;
                    wrapper->filterChanged = true;
                }
            }
            ImGui::EndGroup();
            ImGui::PopID();
        }
    }
    if (ImGui::CollapsingHeader("Sun and fog")) {
        ImGui::DragFloat("brightness##rmSun", &rm->sun.brightness, 0.05f,
            0.0f, 10.0f);
        ImGui::DragFloat("size##rmSun", &rm->sun.size, 0.01f, 0.0f, 1.0f);
        ImGui::DragFloat3("direction##rmSun", (float *)&rm->sun.dir, 0.02f);
        ColorEdit("sun color##rmSun", &rm->sun.color);
        ImGui::DragFloat("fog near##rmFog", &rm->fog.near, 0.5f, 0.0f,
            500.0f);
        ImGui::DragFloat("fog far##rmFog", &rm->fog.far, 0.5f, 0.0f, 2000.0f);
        ColorEdit("fog color##rmFog", &rm->fog.color);
    }
#ifndef GX_LEAN_RELEASE
    if (ImGui::CollapsingHeader("Lighting overrides")) {
        ColorEdit("ambient##rmMisc", &rm->misc.lightAmbient);
        ImGui::DragFloat3("attenuation##rmMisc",
            (float *)&rm->misc.attenuation, 0.01f, 0.0f, 10.0f);
        ColorEdit("first hit color##rmMisc", &rm->misc.firstColor);
        ColorEdit("miss color##rmMisc", &rm->misc.nullColor);
        ImGui::TextDisabled("attenuation is constant, linear, quadratic");
    }
#endif
    //ai: volumetric cloud layer (opt-in; off in the default preset).
    if (ImGui::CollapsingHeader("Clouds")) {
        bool cloudsOn = rm->flags.enableClouds;
        if (ImGui::Checkbox("enable##rmClouds", &cloudsOn))
            rm->flags.enableClouds = cloudsOn;
        ImGui::DragFloat("bottom##rmClouds", &rm->clouds.bottom, 0.5f,
            -200.0f, 1000.0f);
        ImGui::DragFloat("top##rmClouds", &rm->clouds.top, 0.5f,
            -200.0f, 2000.0f);
        ImGui::SliderFloat("coverage##rmClouds", &rm->clouds.coverage,
            0.0f, 1.0f);
        ImGui::DragFloat("density##rmClouds", &rm->clouds.density, 0.02f,
            0.0f, 8.0f);
        ImGui::DragFloat3("scale##rmClouds", (float *)&rm->clouds.scale,
            0.001f, 0.001f, 0.5f);
        ImGui::DragFloat3("speed##rmClouds", (float *)&rm->clouds.speed,
            0.005f, -2.0f, 2.0f);
        ImGui::DragFloat("absorb##rmClouds", &rm->clouds.absorb, 0.02f,
            0.0f, 8.0f);
        ImGui::DragFloat("powder##rmClouds", &rm->clouds.powder, 0.02f,
            0.0f, 1.0f);
        ColorEdit("color##rmClouds", &rm->clouds.color);
        ImGui::TextDisabled("speed animates with state.useInternalTime");
    }
    //ai: volumetric height fog + sun shafts (opt-in).
    if (ImGui::CollapsingHeader("Volumetric fog")) {
        bool volFogOn = rm->flags.enableVolumetricFog != 0;
        if (ImGui::Checkbox("enable##rmVolFog", &volFogOn))
            rm->flags.enableVolumetricFog = volFogOn ? 1 : 0;
        ImGui::DragFloat("density##rmVolFog", &rm->volFog.density,
            0.002f, 0.0f, 1.0f);
        ImGui::DragFloat("height falloff##rmVolFog",
            &rm->volFog.heightFalloff, 0.05f, 0.0f, 20.0f);
        ImGui::DragFloat("scattering##rmVolFog", &rm->volFog.scattering,
            0.02f, 0.0f, 4.0f);
        ImGui::SliderFloat("hg asymmetry##rmVolFog",
            &rm->volFog.hgAsymmetry, -0.9f, 0.9f);
        ColorEdit("color##rmVolFog", &rm->volFog.color);
        ImGui::TextDisabled("sun shafts via the scene SDF (3-tap)");
    }
    if (ImGui::CollapsingHeader("Terrain")) {
        ImGui::DragInt("seed##rmTerrain", &rm->terrain.seed, 1.0f, 0, 100000);
        ImGui::DragFloat3("offset##rmTerrain", (float *)&rm->terrain.offset,
            0.1f);
        ImGui::DragFloat3("scale##rmTerrain", (float *)&rm->terrain.scale,
            0.05f, 0.01f, 100.0f);
        ImGui::TextDisabled("X/Z: noise frequency; Y: terrain height");
        ImGui::DragFloat4("parameters##rmTerrain",
            (float *)&rm->terrain.parameters, 0.01f);
        ImGui::TextDisabled("parameters: x/y/z shaping, w = tex2 surface detail");
#ifndef GX_LEAN_RELEASE
        ImGui::DragFloat4("rotation quaternion (w = yaw)##rmTerrain",
            (float *)&rm->terrain.rotate, 0.01f, -1.0f, 1.0f);
        if (ImGui::SmallButton("Normalize rotation##rmTerrain"))
            rm->terrain.rotate = gX_F32Qua_Normalize(rm->terrain.rotate);
#endif
        //ai: detail uses the already authorable tex2 slot, independent of terrain geometry.
        ImGui::SliderFloat("tex2 surface detail##rmTerrain", &rm->terrain.parameters.w, 0.0f, 1.0f);
        ColorEdit("color##rmTerrain", &rm->terrain.color);
        ColorEdit("steep##rmTerrain", &rm->terrain.colorSteep);
        ColorEdit("beach##rmTerrain", &rm->terrain.colorBeach);
    }
    if (ImGui::CollapsingHeader("Water")) {
        //ai: surface height, scale, orientation and full wave velocity are exposed.
        ImGui::DragFloat3("surface offset##rmWater", (float *)&rm->water.offset, 0.05f);
#ifndef GX_LEAN_RELEASE
        ImGui::DragFloat3("surface scale (stored)##rmWater",
            (float *)&rm->water.scale, 0.01f);
        ImGui::DragFloat4("rotation quaternion (stored)##rmWater",
            (float *)&rm->water.rotate, 0.01f, -1.0f, 1.0f);
        if (ImGui::SmallButton("Normalize rotation##rmWater"))
            rm->water.rotate = gX_F32Qua_Normalize(rm->water.rotate);
#endif
        ColorEdit("color##rmWater", &rm->water.color);
        ImGui::DragFloat4("ripple##rmWater", (float *)&rm->water.ripple,
            0.05f);
        ImGui::DragFloat4("whirlpool##rmWater",
            (float *)&rm->water.whirlpool, 0.05f);
#ifndef GX_LEAN_RELEASE
        ImGui::DragFloat3("wave speed (x drives; y/z stored)##rmWater",
            (float *)&rm->water.speed, 0.01f);
        ImGui::DragInt("seed##rmWater", &rm->water.seed, 1.0f, 0, 100000);
        ImGui::DragFloat4("texturing (stored)##rmWater",
            (float *)&rm->water.texturing, 0.01f);
        ImGui::TextDisabled("Current draw uses offset, color, ripple, whirlpool, speed.x, seed, grad clamp.");
#else
        ImGui::DragFloat("wave speed##rmWater", &rm->water.speed.x, 0.01f);
#endif
        ImGui::TextDisabled("Play Time for motion; 2+ bounces for reflections.");
        ImGui::DragFloat("grad clamp##rmWater", &rm->water.gradClamp, 0.01f,
            0.0f, 1.0f);
    }
    if (inspectFixture) ImGui::SetNextItemOpen(getenv("GX_RAYMARCH_EDITOR_INSPECT")[0] != '2', ImGuiCond_Always);
    if (ImGui::CollapsingHeader("Objects")) {
        ImGui::PushItemWidth(140.0f);
        static const gX_I8 *objectTypes[] = {
            "sphere", "cube", "torus", "box frame", "cylinder", "cone",
            "tree", "mandelbulb", "conifer", "menger", "capsule",
            "octahedron", "rounded box", "hex prism" };
        static gX_I32 selectedObject = 0;
        static gX_F32v3 rotationDelta = {0};
        if (selectedObject >= rm->objects.amount) selectedObject = rm->objects.amount - 1;
        if (selectedObject < 0 && rm->objects.amount > 0) selectedObject = 0;
        gX_I8 selectedLabel[64];
        gX_I32 selectedType = selectedObject >= 0 && selectedObject < rm->objects.amount
            ? rm->objects.type[selectedObject] : -1;
        snprintf(selectedLabel, sizeof(selectedLabel), "%d: %s", selectedObject,
            selectedType >= 0 && selectedType < 14 ? objectTypes[selectedType] : "unknown");
        if (ImGui::BeginCombo("selected##rmObj", rm->objects.amount ? selectedLabel : "No objects")) {
            for (gX_I32 i = 0; i < rm->objects.amount; i++) {
                gX_I32 type = rm->objects.type[i];
                gX_I8 label[64];
                snprintf(label, sizeof(label), "%d: %s", i,
                    type >= 0 && type < 14 ? objectTypes[type] : "unknown");
                if (ImGui::Selectable(label, selectedObject == i)) {
                    selectedObject = i;
                    rotationDelta = (gX_F32v3){0};
                }
            }
            ImGui::EndCombo();
        }
        gfx_raymarch_item_evidence("selected");
        if (selectedObject >= 0 && selectedObject < rm->objects.amount) {
            gX_I32 i = selectedObject;
            ImGui::PushID(i);
            if (inspectFixture) {
                static bool reported = false;
                if (!reported) {
                    gX_TraceLog(gX_LOG_NOTICE, "GFX_RAYMARCH_INSPECTOR: selected=%d type=%d", i, rm->objects.type[i]);
                    reported = true;
                }
            }
            {
                gX_I32 type = rm->objects.type[i];
                if (ImGui::Combo("type##rmObj", &type, objectTypes, 14))
                    gX_RendererRaymarch_Object_Type_Set(rm, i, type);
                gfx_raymarch_item_evidence("type");
                ImGui::DragFloat3("position##rmObj",
                    (float *)&rm->objects.pos[i], 0.05f);
                gfx_raymarch_item_evidence("position");
                gX_F32v3 scale = gX_RendererRaymarch_Object_Scale_Get(rm, i);
                if (scale.x <= 0 || scale.y <= 0 || scale.z <= 0
                    || !isfinite(scale.x) || !isfinite(scale.y) || !isfinite(scale.z))
                    ImGui::TextDisabled("Invalid basis: use Reset scale/orientation to repair it.");
                if (ImGui::DragFloat3("axis scale##rmObj", (float *)&scale, 0.02f, 0.01f, 100.0f))
                    gX_RendererRaymarch_Object_Scale_Set(rm, i, scale);
                gfx_raymarch_item_evidence("scale");
                ImGui::DragFloat3("rotate by (degrees)##rmObj", (float *)&rotationDelta, 0.5f, -180.0f, 180.0f);
                if (ImGui::SmallButton("Apply rotation##rmObj")) {
                    gX_RendererRaymarch_Object_Rotate(rm, i, rotationDelta);
                    rotationDelta = (gX_F32v3){0};
                }
                ImGui::SameLine();
                if (ImGui::SmallButton("Reset scale/orientation##rmObj")) {
                    gfx_raymarch_transform_reset(rm, i);
                    rotationDelta = (gX_F32v3){0};
                }
                if (ImGui::TreeNode("Advanced matrix##rmObj")) {
                    ImGui::DragFloat3("SDF column X", (float *)&rm->objects.matX[i], 0.01f);
                    ImGui::DragFloat3("SDF column Y", (float *)&rm->objects.matY[i], 0.01f);
                    ImGui::DragFloat3("SDF column Z", (float *)&rm->objects.matZ[i], 0.01f);
                    ImGui::TextDisabled("Inverse SDF basis; imported shear/mirroring is preserved.");
                    ImGui::TreePop();
                }
                gfx_raymarch_dimensions(rm->objects.type[i], &rm->objects.parameters[i]);
                ImGui::ColorEdit4("color##rmObj", (float *)&rm->objects.color[i], ImGuiColorEditFlags_HDR | ImGuiColorEditFlags_Float);
                ImGui::SliderFloat("reflection/refraction##rmObj", &rm->objects.material[i].x, 0.0f, 1.0f);
                //ai: authored roughness affects shared HDR/SSR only, not legacy reflection strength.
                ImGui::SliderFloat("shared roughness##rmObj", &rm->objects.roughness[i], 0.0f, 1.0f);
                gX_I32 materialMode = rm->objects.material[i].y > 0.5f ? 1 : 0;
                const char *materialModes[] = {"reflection", "refraction"};
                if (ImGui::Combo("mode##rmObj", &materialMode, materialModes, 2))
                    rm->objects.material[i].y = (gX_F32)materialMode;
                if (materialMode) ImGui::DragFloat("IOR##rmObj", &rm->objects.material[i].z, 0.01f, 0.1f, 3.0f);
                ImGui::DragFloat("emission##rmObj", &rm->objects.material[i].w, 0.02f, 0.0f, 8.0f);
                if (ImGui::TreeNode("Lighting##rmObj")) {
                    ImGui::DragFloat("ambient", &rm->objects.lighting[i].x, 0.01f, 0.0f, 2.0f);
                    ImGui::DragFloat("diffuse", &rm->objects.lighting[i].y, 0.01f, 0.0f, 2.0f);
                    ImGui::DragFloat("specular", &rm->objects.lighting[i].z, 0.01f, 0.0f, 2.0f);
                    ImGui::DragFloat("shininess", &rm->objects.lighting[i].w, 0.5f, 1.0f, 256.0f);
                    ImGui::TreePop();
                }
                //ai: texturing control — texture slot, mapping mode, scale
                //   (previously a raw DragFloat4).
                {
                    static const gX_I8 *rmTexSlots[] = {
                        "tex0", "tex1", "tex2" };
                    static const gX_I8 *rmTexModes[] = {
                        "off", "triplanar", "planar XZ", "planar XY",
                        "planar YZ" };
                    gX_I32 slot = (gX_I32)rm->objects.texturing[i].x;
                    if (slot < 0 || slot > 2) slot = 0;
                    gX_I32 mode = (gX_I32)rm->objects.texturing[i].y;
                    if (mode < 0 || mode > 4) mode = 0;
                    ImGui::SetNextItemWidth(120.0f);
                    if (ImGui::Combo("texture##rmObj", &slot, rmTexSlots, 3))
                        rm->objects.texturing[i].x = (gX_F32)slot;
                    ImGui::SetNextItemWidth(140.0f);
                    if (ImGui::Combo("mapping##rmObj", &mode, rmTexModes, 5))
                        rm->objects.texturing[i].y = (gX_F32)mode;
                    if (ImGui::DragFloat("scale##rmObj",
                            &rm->objects.texturing[i].z, 0.02f, 0.0f, 8.0f))
                        if (rm->objects.texturing[i].z <= 0.0f)
                            rm->objects.texturing[i].z = 1.0f;
                    ImGui::SliderFloat("base-color blend##rmObj", &rm->objects.texturing[i].w, 0.0f, 1.0f);
                    ImGui::TextDisabled("0: texture / 1: base color");
                    gX_Texture_Wrapper *slotWrapper =
                        &rm->texture.textures[slot];
                    if (slotWrapper->loadingState.loaded
                        && slotWrapper->texture.id > 0) {
                        ImGui::Image((ImTextureID)(intptr_t)slotWrapper->texture.id,
                            ImVec2(32.0f, 32.0f));
                    }
                }
                if (ImGui::SmallButton("Focus selected##rmObj")) {
                    gX_Camera3D *view = rm->state.useInternalCamera
                        ? &rm->camera.camera.camera3D : &camera.camera3D;
                    gX_F32 distance = fmaxf(scale.x, fmaxf(scale.y, scale.z));
                    if (!isfinite(distance) || distance < 1.0f) distance = 1.0f;
                    view->target = rm->objects.pos[i];
                    view->position = gX_F32v3_Add(view->target, (gX_F32v3){0,distance,-6*distance});
                    view->up = (gX_F32v3){0,1,0};
                }
                ImGui::SameLine();
                if (ImGui::SmallButton("remove##rmObj")) {
                    gX_RendererRaymarch_Object_Remove(rm, i);
                    rotationDelta = (gX_F32v3){0};
                }
            }
            ImGui::PopID();
        }
        if (rm->objects.amount < GX_RM_MAX_OBJECTS
            && ImGui::SmallButton("Add object##rm")) {
            gX_RendererRaymarch_Object_Init(rm, (gX_U32)rm->objects.amount);
            selectedObject = rm->objects.amount++;
            gX_RendererRaymarch_Object_Type_Set(rm, selectedObject, 0);
            gfx_raymarch_transform_reset(rm, selectedObject);
            gX_Camera3D view = rm->state.useInternalCamera ? rm->camera.camera.camera3D : camera.camera3D;
            gX_F32v3 forward = gX_F32v3_Normalize(gX_F32v3_Sub(view.target, view.position));
            rm->objects.pos[selectedObject] = gX_F32v3_Add(view.position, gX_F32v3_Scale(forward, 6.0f));
            rm->objects.color[selectedObject] = (gX_F32v4){1,1,1,1};
            rm->objects.material[selectedObject].w = 0;
            rotationDelta = (gX_F32v3){0};
        }
        ImGui::PopItemWidth();
    }
    gfx_raymarch_graph_panel(rm);
    if (ImGui::CollapsingHeader("Lights")) {
        for (gX_I32 i = 0; i < rm->lights.amount; i++) {
            ImGui::PushID(100 + i);
            gX_I8 label[32];
            snprintf((char *)label, sizeof(label), "light %d", i);
            if (ImGui::TreeNode(label)) {
                ImGui::DragFloat("brightness##rmLight",
                    &rm->lights.brightness[i], 0.05f, 0.0f, 20.0f);
                ImGui::DragFloat3("position##rmLight",
                    (float *)&rm->lights.pos[i], 0.05f);
                ImGui::DragFloat4("color##rmLight",
                    (float *)&rm->lights.color[i], 0.01f);
                if (ImGui::SmallButton("remove##rmLight")) {
                    gX_I32 last = rm->lights.amount - 1;
                    rm->lights.brightness[i] = rm->lights.brightness[last];
                    rm->lights.pos[i] = rm->lights.pos[last];
                    rm->lights.color[i] = rm->lights.color[last];
                    rm->lights.amount--;
                }
                ImGui::TreePop();
            }
            ImGui::PopID();
        }
        if (rm->lights.amount < GX_RM_MAX_LIGHTS
            && ImGui::SmallButton("Add light##rm")) {
            gX_RendererRaymarch_Light_Init(rm, (gX_U32)rm->lights.amount);
            rm->lights.amount++;
        }
    }
    if (ImGui::CollapsingHeader("Debug")) {
        bool showPos = rm->debug.showPos != 0;
        bool showDir = rm->debug.showDir != 0;
        bool showRay = rm->debug.showRay != 0;
        bool showGradient = rm->debug.showGradient != 0;
        bool showNormal = rm->debug.showNormal != 0;
        bool showBounceCount = rm->debug.showBounceCount != 0;
        bool showPathSteps = rm->debug.showPathSteps != 0;
        bool showPathLength = rm->debug.showPathLength != 0;
        bool showDist = rm->debug.showDist != 0;
        if (ImGui::Checkbox("position##rmDbg", &showPos))
            rm->debug.showPos = showPos ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("direction##rmDbg", &showDir))
            rm->debug.showDir = showDir ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("ray##rmDbg", &showRay))
            rm->debug.showRay = showRay ? 1 : 0;
        if (ImGui::Checkbox("gradient##rmDbg", &showGradient))
            rm->debug.showGradient = showGradient ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("normal##rmDbg", &showNormal))
            rm->debug.showNormal = showNormal ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("bounces##rmDbg", &showBounceCount))
            rm->debug.showBounceCount = showBounceCount ? 1 : 0;
        if (ImGui::Checkbox("steps##rmDbg", &showPathSteps))
            rm->debug.showPathSteps = showPathSteps ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("path length##rmDbg", &showPathLength))
            rm->debug.showPathLength = showPathLength ? 1 : 0;
        ImGui::SameLine();
        if (ImGui::Checkbox("distance##rmDbg", &showDist))
            rm->debug.showDist = showDist ? 1 : 0;
    }
    if (ImGui::CollapsingHeader("Shader features")) {
        static const gX_I8 *featureNames[] = {
            "CF_FBMNOISE", "CF_WATER", "CF_OBJECTS", "CF_LIGHTS", "CF_FOG",
            "CF_GLOW", "CF_AO", "CF_SKYBOX", "CF_GRID", "CF_DEBUGVIS",
            "CF_SDF_REPEAT", "CF_SDF_SMOOTH", "CF_HSV", "CF_VEGETATION",
            "CF_FBMNOISE3D", "CF_NOISE_TEX", "CF_SKY_PROCEDURAL",
            "CF_CLOUDS", "CF_VOLFOG" };
        ImGui::TextDisabled("compile-time flags (recompiles; independent of runtime flags)");
        for (gX_I32 fi = 0; fi < 19; fi++) {
            bool on = gX_RendererRaymarch_Defines_Get(rm,
                featureNames[fi]) != 0;
            if (ImGui::Checkbox((const char *)featureNames[fi], &on))
                gX_RendererRaymarch_Defines_Set(rm, featureNames[fi],
                    on ? 1 : 0);
        }
    }
    ImGui::SeparatorText("Preset");
    if (!s_rmPresetListLoaded) gfx_raymarch_preset_list_refresh();
    if (ImGui::Button("Refresh##rmPresets"))
        gfx_raymarch_preset_list_refresh();
    ImGui::SameLine();
    if (ImGui::Button("Randomize##rm")) {
        gX_RendererRaymarch_LoadRandom(rm);
        snprintf((char *)s_rmStatus, sizeof(s_rmStatus), "randomized");
        s_rmStatusOK = 1;
    }
    gX_I32 rmShown = 0;
    for (gX_U32 fi = 0; fi < s_rmPresetFiles.count; fi++) {
        const gX_I8 *path = s_rmPresetFiles.paths[fi];
        size_t length = strlen((const char *)path);
        if (length < 5
            || strcmp((const char *)path + length - 5, ".json") != 0)
            continue;
        const gX_I8 *base = Basename(path);
        if (ImGui::Selectable((const char *)base,
                strcmp((const char *)path,
                    (const char *)s_rmPresetSelected) == 0))
            snprintf((char *)s_rmPresetSelected, sizeof(s_rmPresetSelected),
                "%s", (const char *)path);
        rmShown++;
    }
    if (rmShown == 0) ImGui::TextDisabled("no saved presets yet");
    if (s_rmPresetSelected[0] && ImGui::Button("Load selected##rm")) {
        if (gX_RendererRaymarch_Preset_Load_New(rm, s_rmPresetSelected) == 0) {
            snprintf((char *)s_rmStatus, sizeof(s_rmStatus), "loaded %.*s",
                (gX_I32)sizeof(s_rmStatus) - 16,
                (const char *)s_rmPresetSelected);
            s_rmStatusOK = 1;
        } else {
            snprintf((char *)s_rmStatus, sizeof(s_rmStatus),
                "load failed (need a readable preset)");
            s_rmStatusOK = 0;
            GX_ERROR_SET(GX_ERR_PARSE, "raymarch preset load failed: %s",
                s_rmPresetSelected);
        }
    }
    static const gX_I8 *builtinNames[] = {
        "default", "island", "water", "flatlands", "desert", "alien",
        "canyon", "primitives", "cloudscape" };
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::Combo("##rmBuiltin", &s_rmBuiltinIndex, builtinNames, 9);
    if (ImGui::Button("Load built-in##rm")) {
        gX_RendererRaymarch_Preset_BuiltIn(rm, s_rmBuiltinIndex);
        snprintf((char *)s_rmStatus, sizeof(s_rmStatus), "built-in %s",
            builtinNames[s_rmBuiltinIndex]);
        s_rmStatusOK = 1;
    }
    if (!s_rmPresetPath[0])
        snprintf((char *)s_rmPresetPath, sizeof(s_rmPresetPath), "%s/%s.json",
            "resources/tools/raymarch", "scene");
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::InputTextWithHint("##rmPresetPath", "preset path", s_rmPresetPath,
        sizeof(s_rmPresetPath));
    if (ImGui::Button("Save##rmPreset")) {
        if (s_rmPresetPath[0]
            && gX_RendererRaymarch_Preset_Save_New(rm, s_rmPresetPath) == 0) {
            snprintf((char *)s_rmStatus, sizeof(s_rmStatus), "saved %.*s",
                (gX_I32)sizeof(s_rmStatus) - 16,
                (const char *)s_rmPresetPath);
            s_rmStatusOK = 1;
        } else {
            snprintf((char *)s_rmStatus, sizeof(s_rmStatus),
                "save failed (need a writable path)");
            s_rmStatusOK = 0;
            GX_ERROR_SET(GX_ERR_IO, "raymarch preset save failed: %s",
                s_rmPresetPath);
        }
    }
    ImGui::SameLine();
    if (ImGui::Button("Load##rmPreset")) {
        if (s_rmPresetPath[0]
            && gX_RendererRaymarch_Preset_Load_New(rm, s_rmPresetPath) == 0) {
            snprintf((char *)s_rmStatus, sizeof(s_rmStatus), "loaded %.*s",
                (gX_I32)sizeof(s_rmStatus) - 16,
                (const char *)s_rmPresetPath);
            s_rmStatusOK = 1;
        } else {
            snprintf((char *)s_rmStatus, sizeof(s_rmStatus),
                "load failed (need a readable preset)");
            s_rmStatusOK = 0;
            GX_ERROR_SET(GX_ERR_PARSE, "raymarch preset load failed: %s",
                s_rmPresetPath);
        }
    }
    ImGui::SameLine();
    if (ImGui::Button("Reload shader##rm"))
        gX_RendererRaymarch_Shader_Reload(rm);
    if (s_rmStatus[0]) {
        if (s_rmStatusOK)
            ImGui::TextColored(ImVec4(0.5f, 0.9f, 0.5f, 1.0f), "%s",
                (const char *)s_rmStatus);
        else
            ImGui::TextColored(ImVec4(1.0f, 0.6f, 0.3f, 1.0f), "%s",
                (const char *)s_rmStatus);
    }
    if (!s_rmUiTraced) {
        gX_TraceLog(gX_LOG_INFO, "GFX_RAYMARCH_UI: panel=1");
        s_rmUiTraced = 1;
    }
}
#endif //gX_ENABLE_RENDERER
