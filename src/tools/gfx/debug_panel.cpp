/**********************************************************************************************
*
*   [gX: src/tools/gfx/debug_panel.cpp]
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

//ai: GX-I194 — Debug lab split out of gfx_editor.cpp: renderer debug view,
//    RHI capability panel and scene statistics. Scene accessors arrive as
//    callbacks; the lab owns the SSR debug-mode table.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "debug_panel.h"
#include "gfx_editor_ui.h"
#include "../../renderer/gfx.h"
#include "../../common/debug.h"
#include "../../common/log.h"
#include "../../common/msg.h"
#include "../../common/profiler.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_buf.h"
#include "../../rhi/rhi_debug.h"
#include "../../rhi/rhi_validate.h"
#include "../imgui/rlImGui.h"
#include "../../rhi/rhi_caps.h"
#include "../imgui/imgui.h"
#include <stdio.h>
#include <string.h>

static gX_RendererGFX_Model *(*s_modelAt)(gX_RendererGFX *, gX_I32);
static gX_RendererGFX_Light *(*s_lightAt)(gX_RendererGFX *, gX_I32);
static gX_RendererGFX_Decal *(*s_decalAt)(gX_RendererGFX *, gX_I32);
static gX_RendererGFX_Emitter *(*s_emitterAt)(gX_RendererGFX *, gX_I32);

static const gX_I32 s_ssrDebugModes[] = {
    0, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 23, 24, 25, 26, 27
};
static const gX_I8 *s_ssrDebugModeNames[] = {
    "normal", "quality", "state machine", "confidence", "reject probe",
    "reconstructed normal", "bounce", "reject census", "hit normal",
    "hit facing", "hit type", "march coverage", "aux gate", "environment",
    "accepted hit", "planar UV", "world position", "matrix", "depth", "joint depth"
};

static gX_I32 gfx_ssr_debug_index(gX_I32 mode) {
    for (gX_I32 i = 0; i < (gX_I32)(sizeof(s_ssrDebugModes) / sizeof(s_ssrDebugModes[0])); i++)
        if (s_ssrDebugModes[i] == mode) return i;
    return 0;
}


#ifndef GX_LEAN_RELEASE
static gX_I0 gfx_rhi_panel(gX_I0)
{
    if (!ImGui::CollapsingHeader("RHI state", ImGuiTreeNodeFlags_DefaultOpen))
        return;
    const gX_RHI_Caps *caps = gX_RHI_GetCaps();
    if (caps) {
        ImGui::Text("%s %d.%d  GLSL %d", caps->isGLES ? "GLES" : "GL",
            caps->glMajor, caps->glMinor, caps->shaderModel);
        ImGui::Text("units %d  tex %d  color %d", caps->maxTextureUnits,
            caps->maxTextureSize, caps->maxColorAttachments);
        ImGui::TextDisabled("aniso %.1f", caps->maxAnisotropy);
        ImGui::TextDisabled("compute %d  ssbo %d  bindless %d",
            (gX_I32)caps->hasCompute, (gX_I32)caps->hasSSBO,
            (gX_I32)caps->hasBindless);
        ImGui::TextDisabled("geom %d  ms %d  inst %d  immutable %d",
            (gX_I32)caps->hasGeometryShaders, (gX_I32)caps->hasMSTexture,
            (gX_I32)caps->hasInstancing, (gX_I32)caps->hasImmutableStorage);
    }
    gX_I1 owned = gX_RHI_Debug_ThreadOwned();
    if (owned)
        ImGui::TextDisabled("owner: current thread");
    else
        ImGui::TextColored(ImVec4(1.0f, 0.6f, 0.3f, 1.0f),
            "owner: foreign (GL calls are skipped)");
    gX_RHI_DebugSnapshot state;
    gX_RHI_Debug_CaptureState(&state);
    ImGui::Text("FBO %u/%u  cached %u/%u", state.drawFbo, state.readFbo,
        state.cachedDrawFbo, state.cachedReadFbo);
    if (state.drawCacheUnknown || state.readCacheUnknown)
        ImGui::TextDisabled("cache unknown draw=%d read=%d",
            (gX_I32)state.drawCacheUnknown, (gX_I32)state.readCacheUnknown);
    ImGui::Text("program %u  vao %u", state.program, state.vao);
    ImGui::Text("viewport %d,%d %d,%d", state.viewport[0],
        state.viewport[1], state.viewport[2], state.viewport[3]);
    ImGui::Text("unit 0x%x  sampler %u", state.activeTexture, state.sampler);
    ImGui::Text("2d %u  3d %u  cube %u", state.texture2D, state.texture3D,
        state.textureCube);
    ImGui::Text("array %u  ms %u", state.texture2DArray, state.texture2DMS);
    ImGui::Text("color %u type 0x%x lvl %u layer %u", state.colorName,
        state.colorType, state.colorLevel, state.colorLayer);
    ImGui::Text("depth %u type 0x%x lvl %u layer %u", state.depthName,
        state.depthType, state.depthLevel, state.depthLayer);
    ImGui::Text("group %s  msg %u  frame %llu",
        state.group[0] ? state.group : "-", gX_RHI_Debug_MessageCount(),
        (unsigned long long)state.frame);
    if (ImGui::Button("Dump caps")) gX_RHI_Debug_DumpCaps("editor");
    ImGui::SameLine();
    if (ImGui::Button("Dump state")) gX_RHI_Debug_DumpState("editor");
    ImGui::SameLine();
    if (ImGui::Button("Dump buffers")) gX_RHI_Buffer_DebugDump("editor");
    ImGui::TextDisabled("checks need validate; strict skips");
    bool validate = g_rhiValidateEnabled ? true : false;
    if (ImGui::Checkbox("validate", &validate))
        g_rhiValidateEnabled = validate ? 1 : 0;
    ImGui::SameLine();
    bool strict = g_rhiValidateStrict ? true : false;
    if (ImGui::Checkbox("strict", &strict))
        g_rhiValidateStrict = strict ? 1 : 0;
    ImGui::SameLine();
    bool samplers = g_rhiValidateSamplers ? true : false;
    if (ImGui::Checkbox("samplers", &samplers))
        g_rhiValidateSamplers = samplers ? 1 : 0;
    bool compute = g_rhiValidateCompute ? true : false;
    if (ImGui::Checkbox("compute", &compute))
        g_rhiValidateCompute = compute ? 1 : 0;
    ImGui::SameLine();
    bool trace = g_rhiCallTraceEnabled ? true : false;
    if (ImGui::Checkbox("call trace", &trace))
        g_rhiCallTraceEnabled = trace ? 1 : 0;
    static gX_I1 traced = 0;
    if (!traced) {
        traced = 1;
        gX_TraceLog(gX_LOG_NOTICE,
            "GFX_RHI_PANEL: caps=%s gles=%d units=%d compute=%d ssbo=%d "
            "owner=%d state=fbo=%u/%u program=%u vao=%u messages=%u",
            caps ? (caps->isGLES ? "GLES" : "GL") : "?",
            caps ? (gX_I32)caps->isGLES : -1,
            caps ? caps->maxTextureUnits : -1,
            caps ? (gX_I32)caps->hasCompute : -1,
            caps ? (gX_I32)caps->hasSSBO : -1, (gX_I32)owned, state.drawFbo,
            state.readFbo, state.program, state.vao,
            gX_RHI_Debug_MessageCount());
    }
}
#endif


static gX_I0 gfx_debug_panel(gX_RendererGFX *gfx) {
#if gX_ENABLE_RENDERER == 1 && !defined(GX_LEAN_RELEASE)
#ifndef GX_LEAN_RELEASE
    gfx_rhi_panel();
#endif
#endif
    if (ImGui::CollapsingHeader("Viewport", ImGuiTreeNodeFlags_DefaultOpen)) {
        gX_I1 grid = gfx->state.SHOW_GRID ? 1 : 0;
        if (ImGui::Checkbox("grid", (bool *)&grid)) gfx->state.SHOW_GRID = grid ? 1 : 0;
        gX_I1 gizmo = gfx->state.SHOW_GIZMO ? 1 : 0;
        if (ImGui::Checkbox("gizmo", (bool *)&gizmo)) gfx->state.SHOW_GIZMO = gizmo ? 1 : 0;
        gX_I1 boxes = gfx->state.SHOW_BOUNDING_BOX ? 1 : 0;
        if (ImGui::Checkbox("bounding boxes", (bool *)&boxes)) gfx->state.SHOW_BOUNDING_BOX = boxes ? 1 : 0;
        gX_I1 skeleton = gfx->state.SHOW_SKELETON ? 1 : 0;
        if (ImGui::Checkbox("skeleton", (bool *)&skeleton)) gfx->state.SHOW_SKELETON = skeleton ? 1 : 0;
        gX_I1 markers = gfx->state.SHOW_LIGHT_MARKERS ? 1 : 0;
        if (ImGui::Checkbox("light markers", (bool *)&markers)) gfx->state.SHOW_LIGHT_MARKERS = markers ? 1 : 0;
        gX_I1 cameraMarkers = gfx->state.SHOW_CAMERA_MARKERS ? 1 : 0;
        if (ImGui::Checkbox("camera markers", (bool *)&cameraMarkers)) gfx->state.SHOW_CAMERA_MARKERS = cameraMarkers ? 1 : 0;
        gX_I1 wire = gfx->state.ENABLE_WIREFRAME ? 1 : 0;
        if (ImGui::Checkbox("wireframe", (bool *)&wire)) gfx->state.ENABLE_WIREFRAME = wire ? 1 : 0;
    }
    if (ImGui::CollapsingHeader("Shadows")) {
        ImGui::SliderFloat("shadow diffuse", &gfx->state.shadowDiffuseBias, 0.0f, 1.0f);
        ImGui::SliderFloat("shadow specular", &gfx->state.shadowSpecularBias, 0.0f, 1.0f);
        ImGui::SliderFloat("PBR ambient shadow", &gfx->state.pbrShadowAmbient, 0.0f, 1.0f);
        ImGui::TextDisabled("PBR ambient shadow pulls diffuse IBL down in cast shadows.");
    }
    if (ImGui::CollapsingHeader("Vertex attribute inspection")) {
        gX_I1 position = gfx->state.SHOW_POSITION ? 1 : 0;
        if (ImGui::Checkbox("position", (bool *)&position)) gfx->state.SHOW_POSITION = position;
        gX_I1 uv0 = gfx->state.SHOW_TEXCOORD ? 1 : 0;
        if (ImGui::Checkbox("UV0", (bool *)&uv0)) gfx->state.SHOW_TEXCOORD = uv0;
        gX_I1 uv1 = gfx->state.SHOW_TEXCOORD2 ? 1 : 0;
        if (ImGui::Checkbox("UV1", (bool *)&uv1)) gfx->state.SHOW_TEXCOORD2 = uv1;
        gX_I1 normal = gfx->state.SHOW_NORMAL ? 1 : 0;
        if (ImGui::Checkbox("normal", (bool *)&normal)) gfx->state.SHOW_NORMAL = normal;
        gX_I1 color = gfx->state.SHOW_COLOR ? 1 : 0;
        if (ImGui::Checkbox("vertex color", (bool *)&color)) gfx->state.SHOW_COLOR = color;
        gX_I1 tangent = gfx->state.SHOW_TANGENT ? 1 : 0;
        if (ImGui::Checkbox("tangent", (bool *)&tangent)) gfx->state.SHOW_TANGENT = tangent;
        ImGui::TextDisabled("Attribute views replace normal shading and are intended for inspection.");
    }
    if (ImGui::CollapsingHeader("Buffer inspection")) {
        gX_I1 depth = gfx->state.SHOW_DEPTH_VISUALIZER ? 1 : 0;
        if (ImGui::Checkbox("depth visualizer", (bool *)&depth)) gfx->state.SHOW_DEPTH_VISUALIZER = depth ? 1 : 0;
        int source = gfx->state.depthVisSource;
        if (source < 0) source = 0;
        if (source > 2) source = 2;
        if (ImGui::SliderInt("depth source", &source, 0, 2)) gfx->state.depthVisSource = source;
        gX_I1 ssr = gfx->state.SHOW_SSR_VISUALIZER ? 1 : 0;
        if (ImGui::Checkbox("SSR visualizer", (bool *)&ssr)) gfx->state.SHOW_SSR_VISUALIZER = ssr ? 1 : 0;
        int ssrModeIndex = gfx_ssr_debug_index(gfx->state.ssrDebugMode);
        if (ImGui::Combo("SSR debug mode", &ssrModeIndex, s_ssrDebugModeNames,
                (int)(sizeof(s_ssrDebugModeNames) / sizeof(s_ssrDebugModeNames[0]))))
            gfx->state.ssrDebugMode = s_ssrDebugModes[ssrModeIndex];
        if (gfx->ssr.normalMap.wrapper.loadingState.loaded) {
            ImGui::Text("Normal buffer preview");
            Texture preview = {0};
            preview.id = gfx->ssr.normalMap.wrapper.rt.texture.id;
            preview.width = gfx->ssr.normalMap.wrapper.rt.texture.width;
            preview.height = gfx->ssr.normalMap.wrapper.rt.texture.height;
            rlImGuiImageRect(&preview, 240, 180,
                Rectangle{0.0f, 0.0f, (float)preview.width, -(float)preview.height});
        }
    }
}


//[ai: idea=GX-I263, reason="Scene profiler renders the hierarchical entry tree with inclusive/self and rolling stats"]
typedef struct GfxProfilerEntry {
    const gX_I8 *name;
    gX_I32 parent;
    gX_U32 lastCalls;
    gX_U64 lastNs;
    gX_U64 lastSelfNs;
    gX_U64 rollingP50Ns;
    gX_U64 rollingP95Ns;
    gX_U64 rollingMaxNs;
} GfxProfilerEntry;

static gX_I0 gfx_profiler_tree_row(const GfxProfilerEntry *entries,
    gX_U32 total, gX_U32 index)
{
    const GfxProfilerEntry *entry = &entries[index];
    gX_I1 hasChildren = false;
    ImGuiTreeNodeFlags flags;
    gX_I1 open;
    if (entry->lastCalls == 0) return;
    for (gX_U32 ci = 0; ci < total; ci++) {
        if (entries[ci].lastCalls > 0
            && entries[ci].parent == (gX_I32)index) {
            hasChildren = true;
            break;
        }
    }
    ImGui::TableNextRow();
    ImGui::TableNextColumn();
    flags = ImGuiTreeNodeFlags_SpanAllColumns
        | ImGuiTreeNodeFlags_DefaultOpen;
    if (!hasChildren)
        flags |= ImGuiTreeNodeFlags_Leaf
            | ImGuiTreeNodeFlags_NoTreePushOnOpen;
    open = ImGui::TreeNodeEx((const void *)(uintptr_t)(index + 1),
        flags, "%s", (const char *)entry->name);
    ImGui::TableNextColumn();
    ImGui::Text("%u", entry->lastCalls);
    ImGui::TableNextColumn();
    ImGui::Text("%.3f", (gX_F64)entry->lastNs / 1000000.0);
    ImGui::TableNextColumn();
    ImGui::Text("%.3f", (gX_F64)entry->lastSelfNs / 1000000.0);
    ImGui::TableNextColumn();
    ImGui::Text("%.3f", (gX_F64)entry->rollingP50Ns / 1000000.0);
    ImGui::TableNextColumn();
    ImGui::Text("%.3f", (gX_F64)entry->rollingP95Ns / 1000000.0);
    ImGui::TableNextColumn();
    ImGui::Text("%.3f", (gX_F64)entry->rollingMaxNs / 1000000.0);
    if (hasChildren && open) {
        for (gX_U32 ci = 0; ci < total; ci++) {
            if (entries[ci].lastCalls > 0
                && entries[ci].parent == (gX_I32)index)
                gfx_profiler_tree_row(entries, total, ci);
        }
        ImGui::TreePop();
    }
}

static gX_I0 gfx_scene_stats_panel(gX_RendererGFX *gfx) {
    gX_U32 models = 0, loaded = 0, lights = 0, decals = 0, emitters = 0;
    for (gX_U32 mi = 0; mi < gfx->models.amount; mi++) {
        gX_RendererGFX_Model *model = s_modelAt(gfx, (gX_I32)mi);
        if (!model) continue;
        models++;
        if (model->loaded) loaded++;
    }
    for (gX_U32 li = 0; li < gfx->lights.amount; li++)
        if (s_lightAt(gfx, (gX_I32)li)) lights++;
    for (gX_U32 di = 0; di < gfx->decals.amount; di++)
        if (s_decalAt(gfx, (gX_I32)di)) decals++;
    for (gX_U32 ei = 0; ei < gfx->particle.emitters.amount; ei++)
        if (s_emitterAt(gfx, (gX_I32)ei)) emitters++;
    ImGui::SeparatorText("Scene stats");
    ImGui::TextDisabled("models %u/%u loaded · lights %u", loaded, models, lights);
    ImGui::TextDisabled("decals %u · emitters %u", decals, emitters);
    if (gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"profiler",
            GX_SETTINGS_UI_ADVANCED)
        && ImGui::CollapsingHeader("Profiler")) {
        ImGui::TextDisabled("last frame %.2f ms · rolling 32 active frames",
            gX_Profiler_FrameMs());
        static gX_F32 history[120];
        gX_U32 samples = gX_Profiler_HistoryCopy(history, 120);
        if (samples > 1)
            ImGui::PlotLines("frame ms##profiler", history, (gX_I32)samples,
                0, NULL, 0.0f, 33.3f, ImVec2(-1.0f, 48.0f));
        if (ImGui::BeginTable("##profiler", 7,
                ImGuiTableFlags_RowBg | ImGuiTableFlags_BordersInnerV
                | ImGuiTableFlags_ScrollX)) {
            ImGui::TableSetupColumn("zone",
                ImGuiTableColumnFlags_WidthStretch);
            ImGui::TableSetupColumn("calls",
                ImGuiTableColumnFlags_WidthFixed, 44.0f);
            ImGui::TableSetupColumn("incl",
                ImGuiTableColumnFlags_WidthFixed, 58.0f);
            ImGui::TableSetupColumn("self",
                ImGuiTableColumnFlags_WidthFixed, 58.0f);
            ImGui::TableSetupColumn("p50",
                ImGuiTableColumnFlags_WidthFixed, 58.0f);
            ImGui::TableSetupColumn("p95",
                ImGuiTableColumnFlags_WidthFixed, 58.0f);
            ImGui::TableSetupColumn("max",
                ImGuiTableColumnFlags_WidthFixed, 58.0f);
            ImGui::TableHeadersRow();
            GfxProfilerEntry profilerEntries[256];
            gX_U32 total = 0;
            gX_U32 count = gX_Profiler_EntryCount();
            if (count > 256) count = 256;
            for (gX_U32 pi = 0; pi < count; pi++) {
                const gX_ProfilerEntry *entry = gX_Profiler_Entry(pi);
                if (!entry) continue;
                profilerEntries[total].name = entry->name;
                profilerEntries[total].parent = entry->parent;
                profilerEntries[total].lastCalls = entry->lastCalls;
                profilerEntries[total].lastNs = entry->lastNs;
                profilerEntries[total].lastSelfNs = entry->lastSelfNs;
                profilerEntries[total].rollingP50Ns = entry->rollingP50Ns;
                profilerEntries[total].rollingP95Ns = entry->rollingP95Ns;
                profilerEntries[total].rollingMaxNs = entry->rollingMaxNs;
                total++;
            }
            for (gX_U32 pi = 0; pi < total; pi++) {
                gX_I1 hasActiveParent = false;
                if (profilerEntries[pi].lastCalls == 0) continue;
                if (profilerEntries[pi].parent >= 0
                    && (gX_U32)profilerEntries[pi].parent < total) {
                    const GfxProfilerEntry *parent =
                        &profilerEntries[profilerEntries[pi].parent];
                    hasActiveParent = parent->lastCalls > 0;
                }
                if (!hasActiveParent)
                    gfx_profiler_tree_row(profilerEntries, total, pi);
            }
            ImGui::EndTable();
        }
    }
    if (gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"watches",
            GX_SETTINGS_UI_EXPERT)
        && ImGui::CollapsingHeader("Watches")) {
        if (ImGui::SmallButton("watch frame count##dbg"))
            gX_Debug_Watch_AddFrameCount();
        ImGui::SameLine();
        if (ImGui::SmallButton("clear##dbg"))
            gX_Debug_Watch_Clear();
        ImGui::SameLine();
        if (ImGui::SmallButton("print backtrace##dbg"))
            gX_Debug_Backtrace();
        for (gX_I32 wi = 0; wi < gX_Debug_Watch_Count(); wi++) {
            gX_I8 value[96];
            gX_Debug_Watch_Value(wi, value, sizeof(value));
            ImGui::Text("%s = %s", (const char *)gX_Debug_Watch_Name(wi),
                (const char *)value);
        }
        if (gX_Debug_Watch_Count() == 0)
            ImGui::TextDisabled("no watches (headless: GX_DEBUG_WATCH)");
//[ai: idea=GX-I264, reason="development-only bounded log filter over on-screen history"]
#ifndef GX_LEAN_RELEASE
        ImGui::SeparatorText("Log filter");
        static gX_I8 logFilter[64] = {0};
        static gX_I32 logMinLevel = 0;
        static const gX_I8 *const logLevelNames[] = {
            "all", "notice+", "warning+", "error+"
        };
        static const gX_I32 logLevelValues[] = {
            0, gX_LOG_NOTICE, gX_LOG_WARNING, gX_LOG_ERROR
        };
        ImGui::InputText("text##logfilter", (char *)logFilter,
            sizeof(logFilter));
        ImGui::Combo("level##logfilter", &logMinLevel, logLevelNames, 4);
        gX_I32 minLevel = logLevelValues[logMinLevel];
        gX_U32 shown = 0;
        gX_U32 start = msg.output.startpoint;
        for (gX_U32 li = 0; li < 128 && shown < 12; li++) {
            gX_U32 idx = (start + 127 + 128 - li) % 128;
            const gX_I8 *entry = (const gX_I8 *)msg.output.history[idx];
            if (!entry[0]) continue;
            if (minLevel > 0 && msg.output.type[idx] < minLevel) continue;
            if (logFilter[0]
                && !strstr((const char *)entry, (const char *)logFilter))
                continue;
            ImGui::TextWrapped("%s", (const char *)entry);
            shown++;
        }
        if (shown == 0)
            ImGui::TextDisabled("no matching log history");
#endif
    }
}

gX_I0 gfx_editor_debug_lab(gX_RendererGFX *gfx,
    const GfxDebugPanelContext *Context)
{
    if (!Context) return;
    s_modelAt = Context->ModelAt;
    s_lightAt = Context->LightAt;
    s_decalAt = Context->DecalAt;
    s_emitterAt = Context->EmitterAt;
    gfx_debug_panel(gfx);
    gfx_scene_stats_panel(gfx);
}

gX_I0 gfx_editor_scene_stats(gX_RendererGFX *gfx,
    const GfxDebugPanelContext *Context)
{
    if (!Context) return;
    s_modelAt = Context->ModelAt;
    s_lightAt = Context->LightAt;
    s_decalAt = Context->DecalAt;
    s_emitterAt = Context->EmitterAt;
    gfx_scene_stats_panel(gfx);
}

#endif //gX_ENABLE_RENDERER
