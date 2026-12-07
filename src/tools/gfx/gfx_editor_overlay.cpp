/**********************************************************************************************
*
*   [gX: src/tools/gfx/gfx_editor_overlay.cpp]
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

//ai: GX-I194 — the F1 guide and the viewport shortcut footer. The module owns
//    only the guide open/trace state; editor selection/drag state arrives in
//    GfxOverlayContext so the panels stay the single owner of live state.

#include "gfx_editor_overlay.h"

#if gX_ENABLE_RENDERER == 1

#include "../imgui/imgui.h"
#include "../../common/log.h"
#include "../../gui/gui.h"
#include "../../main.h"

#include <float.h>
#include <stdlib.h>

//ai: F1/Help onboarding guide; GX_GFX_GUIDE=force opens it for the gate.
static gX_I1 s_guideOpen = 0;
static gX_I1 s_guideTraced = 0;

gX_I1 gfx_editor_guide_open(void)
{
    return s_guideOpen;
}

gX_I0 gfx_editor_guide_set(gX_I1 open)
{
    if (s_guideOpen == open) return;
    s_guideOpen = open;
    if (open) s_guideTraced = 0;
    gX_TraceLog(gX_LOG_INFO, "GFX_EDITOR: guide %s",
        open ? "opened" : "closed");
}

gX_I0 gfx_editor_guide_toggle(void)
{
    gfx_editor_guide_set(s_guideOpen ? 0 : 1);
}

gX_I0 gfx_editor_guide_draw(const GfxOverlayContext *context)
{
    if (!s_guideOpen) return;
    gX_Rectangle stage = gX_GUI_ViewportBox_Get();
    if (!gui.viewportDocked) {
        stage.x = (context && context->scenePanelOpen)
            ? context->footerSceneW : 0.0f;
        stage.width = (gX_F32)maindata.windowWidth - stage.x
            - ((context && context->inspectorPanelOpen)
                ? context->footerInspectorW : 0.0f);
        stage.y = 0.0f;
        stage.height = (gX_F32)maindata.windowHeight;
    }
    gX_F32 uiScale = ImGui::GetStyle().FontScaleMain;
    if (uiScale < 1.0f) uiScale = 1.0f;
    gX_F32 maxW = stage.width - 24.0f;
    gX_F32 maxH = stage.height - 24.0f;
    if (maxW < 320.0f) maxW = 320.0f;
    if (maxH < 300.0f) maxH = 300.0f;
    gX_F32 width = 560.0f * uiScale;
    gX_F32 height = 430.0f * uiScale;
    if (width > maxW) width = maxW;
    if (height > maxH) height = maxH;
    if (width < 280.0f) width = 280.0f;
    if (height < 280.0f) height = 280.0f;
    gX_F32 centerX = stage.x + stage.width * 0.5f;
    gX_F32 centerY = stage.y + stage.height * 0.5f;
    ImGui::SetNextWindowPos(ImVec2(centerX, centerY), ImGuiCond_Always,
        ImVec2(0.5f, 0.5f));
    ImGui::SetNextWindowSize(ImVec2(width, height), ImGuiCond_Always);
    if (!s_guideTraced) {
        s_guideTraced = 1;
        gX_TraceLog(gX_LOG_INFO,
            "GFX_EDITOR: guide bounds=%.0fx%.0f at %.0f,%.0f "
            "stage=%.0fx%.0f at %.0f,%.0f",
            width, height, centerX - width * 0.5f, centerY - height * 0.5f,
            stage.width, stage.height, stage.x, stage.y);
    }
    bool open = true;
    if (ImGui::Begin("GFX editor guide", &open)) {
        ImGui::TextWrapped("1. Stage: middle-drag orbits, Shift+middle-drag pans, wheel zooms. F frames the selection; F6 hides both side panels.");
        ImGui::TextWrapped("2. Select and transform: click a model or light marker, then drag. X/Y/Z constrain the move axis, R rotates, S scales, Ctrl snaps. Alt+G/R/S resets position/rotation/scale; Delete removes.");
        ImGui::TextWrapped("3. Panels: Scene is on the left, Inspector on the right. View > Renderer panels opens the authored labs; the preset, asset and material browsers are searchable.");
        ImGui::TextWrapped("4. Save and load: File > Save preset (Ctrl+S) or Load preset (Ctrl+O). The preset path is shown in the inspector; shipped paths are refused under the harness guard.");
        ImGui::TextWrapped("5. Views: View > Camera markers shows authored cameras. World > Camera enters free camera; Esc returns. Help > Report bug opens the offline report.");
        ImGui::SeparatorText("quick keys");
        ImGui::Text("F  frame    F6 viewport    Del remove    Ctrl+S save    Ctrl+Z undo");
        ImGui::Text("MMB orbit   Shift+MMB pan   wheel zoom   F1 guide");
        ImGui::SeparatorText("current status");
        ImGui::TextDisabled("Pick models and lights with mouse; authored preset and asset paths stay local.");
    }
    ImGui::End();
    if (!open) gfx_editor_guide_set(0);
}

//ai: compact narrow-layout trace (GX_GFX_LAYOUT_TRACE) for the layout gate.
//   GX-I116 K1 — s_layoutMetrics exists only in the renderer build.
gX_I0 gfx_editor_layout_trace(gX_F32 scrW, gX_F32 scrH,
    gX_F32 sceneW, gX_F32 inspectorW, const GfxLayoutMetrics *layout,
    gX_I1 scenePanelOpen, gX_I1 inspectorPanelOpen)
{
    if (!layout) return;
    const gX_I8 *trace = getenv("GX_GFX_LAYOUT_TRACE");
    if (!trace || !trace[0] || trace[0] == '0') return;
    if ((ImGui::GetFrameCount() % 30u) != 0u) return;
    gX_Rectangle viewport = gX_GUI_ViewportBox_Get();
    gX_F32 stageW = scrW - (scenePanelOpen ? sceneW : 0.0f)
        - (inspectorPanelOpen ? inspectorW : 0.0f);
    gX_TraceLog(gX_LOG_INFO,
        "GFX_LAYOUT: window=%.0fx%.0f scene=%.0f inspector=%.0f "
        "stage=%.0f viewport=%.0f pick=%d buttons=%d preset=%d "
        "presetW=%.0f/%.0f labs=%d rows=%d footer=%d %.0fx%.0f",
        scrW, scrH, sceneW, inspectorW, stageW, viewport.width,
        layout->scenePickFits, layout->sceneButtonsFits,
        layout->presetFits, layout->presetTextW,
        layout->presetFieldW, layout->labsFit,
        layout->labRows, layout->footerMode,
        layout->footerW, layout->footerH);
}

//opencode: show click-through, context-sensitive keycaps at the viewport edge.
static gX_I0 gfx_editor_shortcut_hint(const char *KeyText,
    const char *ActionText, gX_I1 First)
{
    if (!First) ImGui::SameLine(0.0f, 9.0f);
    ImGui::PushStyleColor(ImGuiCol_Button, ImVec4(0.16f, 0.21f, 0.29f, 1.0f));
    ImGui::PushStyleColor(ImGuiCol_ButtonHovered, ImVec4(0.16f, 0.21f, 0.29f, 1.0f));
    ImGui::PushStyleColor(ImGuiCol_ButtonActive, ImVec4(0.16f, 0.21f, 0.29f, 1.0f));
    ImGui::Button(KeyText);
    ImGui::PopStyleColor(3);
    ImGui::SameLine(0.0f, 4.0f);
    ImGui::TextDisabled("%s", ActionText);
}

gX_I0 gfx_editor_footer_draw(const GfxOverlayContext *context,
    GfxLayoutMetrics *layout, gX_I1 freeCamera)
{
    if (!context || !layout) return;
    layout->footerMode = 0;
    layout->footerW = 0.0f;
    layout->footerH = 0.0f;
    //opencode: the render capture grabs the frame the camera was applied to,
    //   so keep authoring overlays out of it.
    if (context->renderApplied) return;
    gX_Rectangle Viewport = gX_GUI_ViewportBox_Get();
    gX_F32 leftBound = (!freeCamera && context->scenePanelOpen)
        ? context->footerSceneW : Viewport.x;
    gX_F32 rightBound = (!freeCamera && context->inspectorPanelOpen)
        ? (gX_F32)maindata.windowWidth - context->footerInspectorW
        : Viewport.x + Viewport.width;
    //ai: no safe stage area at high zoom/narrow widths; Help keeps the shortcuts.
    if (rightBound <= leftBound + 260.0f) return;
    gX_F32 MaxWidth = rightBound - leftBound - 24.0f;
    if (MaxWidth < 320.0f) return;
    if (MaxWidth > 460.0f) MaxWidth = 460.0f;
    ImGui::SetNextWindowPos(
        ImVec2((leftBound + rightBound) * 0.5f,
            Viewport.y + Viewport.height - 10.0f),
        ImGuiCond_Always, ImVec2(0.5f, 1.0f));
    ImGui::SetNextWindowSizeConstraints(ImVec2(MaxWidth, 0.0f),
        ImVec2(MaxWidth, FLT_MAX));
    ImGui::SetNextWindowBgAlpha(0.9f);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(9.0f, 6.0f));
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(5.0f, 2.0f));
    ImGui::PushStyleColor(ImGuiCol_WindowBg, ImVec4(0.035f, 0.045f, 0.065f, 0.96f));
    ImGuiWindowFlags Flags = ImGuiWindowFlags_NoDecoration
        | ImGuiWindowFlags_AlwaysAutoResize
        | ImGuiWindowFlags_NoInputs
        | ImGuiWindowFlags_NoNav
        | ImGuiWindowFlags_NoFocusOnAppearing
        | ImGuiWindowFlags_NoSavedSettings;
    if (ImGui::Begin("GFX Shortcut Footer", 0, Flags)) {
        gX_I1 Model = context->modelSelected;
        gX_I1 Light = context->lightSelected;
        gX_F32 stageW = rightBound - leftBound;
        gX_I1 Compact = stageW < 640.0f
            || ImGui::GetStyle().FontScaleMain > 1.2f;
        //ai: the 1024 stage is too small for the full footer card; keep the
        //   state line and one short hint instead of covering the scene.
        gX_I1 Minimal = stageW < 420.0f;
        layout->footerMode = Minimal ? 1 : (Compact ? 2 : 3);
        const char *Status = freeCamera ? "FREE CAMERA"
            : (context->draggingModel
                ? (context->dragMode == gX_GFX_EDITOR_DRAG_ROTATE ? "ROTATE MODEL"
                    : (context->dragMode == gX_GFX_EDITOR_DRAG_SCALE ? "SCALE MODEL"
                        : "MOVE MODEL"))
                : (context->draggingLight ? "MOVE LIGHT"
                    : (Model ? "MODEL SELECTED"
                        : (Light ? "LIGHT SELECTED" : "EDIT SHORTCUTS"))));
        ImGui::TextColored(ImVec4(0.52f, 0.78f, 1.0f, 1.0f), "%s", Status);
        if (Minimal) {
            const char *Hint = freeCamera
                ? "WASD move · Esc exit · F1 help"
                : (context->draggingModel
                    ? "R rotate · S scale · X/Y/Z · F1 help"
                    : (context->draggingLight
                        ? "X/Y/Z axis · Ctrl snap · F1 help"
                        : (Model
                            ? "F frame · MMB orbit · F1 help"
                            : (Light
                                ? "Arrows nudge · MMB orbit · F1 help"
                                : "LMB select · MMB orbit · F1 help"))));
            ImGui::TextWrapped("%s", Hint);
        } else if (Compact) {
            if (freeCamera) {
                ImGui::TextWrapped("WASD move · E/Q rise/fall · mouse look · Shift faster · Ctrl slower · wheel speed · Esc exit");
            } else if (context->draggingModel) {
                ImGui::TextWrapped("R rotate · S scale · X/Y/Z constrain · V view plane · Ctrl snap · release LMB to finish");
            } else if (context->draggingLight) {
                ImGui::TextWrapped("X/Y/Z constrain · V view plane · Ctrl snap · release LMB to finish");
            } else if (Model) {
                ImGui::TextWrapped("LMB move · X/Y/Z axis · V view plane · R rotate · S scale · Ctrl snap · Ctrl+Z undo · F frame · MMB orbit · RMB pan · wheel zoom");
            } else if (Light) {
                ImGui::TextWrapped("LMB move · X/Y/Z axis · V view plane · Ctrl snap · Ctrl+Z undo · arrows nudge · F frame · MMB orbit · RMB pan · wheel zoom");
            } else {
                ImGui::TextWrapped("LMB select · MMB orbit · RMB pan · wheel zoom · Ctrl+S save · Ctrl+O load");
            }
        } else if (freeCamera) {
            gfx_editor_shortcut_hint("WASD", "move", 1);
            gfx_editor_shortcut_hint("E/Q", "rise / fall", 0);
            gfx_editor_shortcut_hint("Mouse", "look", 0);
            gfx_editor_shortcut_hint("Shift", "faster", 0);
            gfx_editor_shortcut_hint("Ctrl", "slower", 0);
            ImGui::NewLine();
            gfx_editor_shortcut_hint("Wheel", "speed", 1);
            gfx_editor_shortcut_hint("Esc", "return to editor", 0);
        } else if (context->draggingModel || context->draggingLight) {
            gfx_editor_shortcut_hint("X/Y/Z", "constrain move", 1);
            if (context->draggingModel) {
                gfx_editor_shortcut_hint("R", "rotate", 0);
                gfx_editor_shortcut_hint("S", "scale", 0);
            }
            gfx_editor_shortcut_hint("V", "view plane", 0);
            gfx_editor_shortcut_hint("Ctrl", "snap", 0);
            gfx_editor_shortcut_hint("Release LMB", "finish drag", 0);
        } else if (Model) {
            gfx_editor_shortcut_hint("LMB", "select / drag move", 1);
            gfx_editor_shortcut_hint("X/Y/Z", "axis", 0);
            gfx_editor_shortcut_hint("V", "view plane", 0);
            gfx_editor_shortcut_hint("R", "rotate", 0);
            gfx_editor_shortcut_hint("S", "scale", 0);
            gfx_editor_shortcut_hint("Ctrl", "snap", 0);
            gfx_editor_shortcut_hint("Ctrl+Z", "undo", 0);
            gfx_editor_shortcut_hint("Del", "remove", 0);
            ImGui::NewLine();
            gfx_editor_shortcut_hint("MMB", "orbit", 1);
            gfx_editor_shortcut_hint("RMB", "pan", 0);
            gfx_editor_shortcut_hint("Wheel", "zoom", 0);
            gfx_editor_shortcut_hint("F", "frame", 0);
            gfx_editor_shortcut_hint("Ctrl+S", "save", 0);
            gfx_editor_shortcut_hint("Ctrl+O", "load", 0);
        } else if (Light) {
            gfx_editor_shortcut_hint("LMB", "select / drag move", 1);
            gfx_editor_shortcut_hint("X/Y/Z", "axis", 0);
            gfx_editor_shortcut_hint("V", "view plane", 0);
            gfx_editor_shortcut_hint("Ctrl", "snap", 0);
            gfx_editor_shortcut_hint("Ctrl+Z", "undo", 0);
            gfx_editor_shortcut_hint("Arrows", "nudge", 0);
            gfx_editor_shortcut_hint("Shift", "10x step", 0);
            gfx_editor_shortcut_hint("Del", "remove", 0);
            ImGui::NewLine();
            gfx_editor_shortcut_hint("MMB", "orbit", 1);
            gfx_editor_shortcut_hint("RMB", "pan", 0);
            gfx_editor_shortcut_hint("Wheel", "zoom", 0);
            gfx_editor_shortcut_hint("F", "frame", 0);
            gfx_editor_shortcut_hint("Ctrl+S", "save", 0);
            gfx_editor_shortcut_hint("Ctrl+O", "load", 0);
        } else {
            gfx_editor_shortcut_hint("LMB", "select", 1);
            gfx_editor_shortcut_hint("Ctrl+S", "save", 0);
            gfx_editor_shortcut_hint("Ctrl+O", "load", 0);
            ImGui::NewLine();
            gfx_editor_shortcut_hint("MMB", "orbit", 1);
            gfx_editor_shortcut_hint("RMB", "pan", 0);
            gfx_editor_shortcut_hint("Wheel", "zoom", 0);
        }
        layout->footerW = ImGui::GetWindowSize().x;
        layout->footerH = ImGui::GetWindowSize().y;
    }
    ImGui::End();
    ImGui::PopStyleColor();
    ImGui::PopStyleVar(2);
}

#endif //gX_ENABLE_RENDERER
