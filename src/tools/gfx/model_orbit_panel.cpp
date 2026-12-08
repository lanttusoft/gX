/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_orbit_panel.cpp]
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

//ai: GX-I194 — model motion-path panel split out of gfx_editor.cpp. The panel
//    owns no editor state; the shared path-tangent helpers stay caller-owned.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "model_orbit_panel.h"
#include "gfx_editor_ui.h"
#include "../../renderer/gfx.h"
#include "../../gxmath/constants.h"
#include "../imgui/imgui.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

static gX_I0 (*s_seedTangents)(gX_F32 *, gX_I32, gX_F32 *, gX_F32 *, gX_I32);
static gX_I0 (*s_mirrorIn)(const gX_F32 *, gX_F32 *, gX_I32);

static gX_I0 gfx_model_orbit_capture_center(gX_RendererGFX_Model *model) {
    gX_F32 radius = fmaxf(0.0f, model->params.orbitRadius);
    gX_F32 phase = isfinite(model->params.orbitPhase) ? model->params.orbitPhase : 0.0f;
    gX_F32 radians = phase * gX_DEG2RAD;
    gX_F32 x = cosf(radians) * radius;
    gX_F32 y = sinf(radians) * radius;
    model->params.orbitElapsed = 0.0;
    switch (model->params.orbitPlane) {
        case 0:
            model->params.orbitCenter = (gX_F32v3){model->params.pos.x - x,
                model->params.pos.y - y, model->params.pos.z};
            break;
        case 2:
            model->params.orbitCenter = (gX_F32v3){model->params.pos.x,
                model->params.pos.y - x, model->params.pos.z - y};
            break;
        default:
            model->params.orbitCenter = (gX_F32v3){model->params.pos.x - x,
                model->params.pos.y, model->params.pos.z - y};
            break;
    }
}

static gX_I0 gfx_model_orbit_panel(gX_RendererGFX_Model *model) {
    if (!gfx_ui_section((const gX_I8 *)"model_motion_path",
            GX_SETTINGS_UI_ADVANCED)) return;
    //opencode: harness hook — expand the section and scroll it into view so
    //   virtual-input gates can reach the path controls without scrolling.
    const gX_I8 *pathFocusHook = getenv("GX_GFX_PATH_FOCUS");
    gX_I1 focusPath = (pathFocusHook && pathFocusHook[0]
        && pathFocusHook[0] != '0') ? 1 : 0;
    if (focusPath) ImGui::SetNextItemOpen(1, ImGuiCond_Always);
    if (!ImGui::CollapsingHeader("Motion path")) return;
    if (focusPath) ImGui::SetScrollHereY(0.0f);
    bool enabled = model->params.orbitEnabled != 0;
    if (ImGui::Checkbox("Enable motion path", &enabled)) {
        model->params.orbitEnabled = enabled ? 1 : 0;
        if (enabled && model->params.pathMode == 0)
            gfx_model_orbit_capture_center(model);
    }
    const gX_I8 *modes[] = {"Circle", "Waypoints"};
    int mode = model->params.pathMode == 1 ? 1 : 0;
    if (ImGui::Combo("mode", &mode, modes, 2)) {
        model->params.pathMode = mode;
        model->params.orbitElapsed = 0.0;
        model->params.orbitPaused = 0;
        if (mode == 0) {
            gfx_model_orbit_capture_center(model);
        } else if (model->params.pathWaypointCount < 2) {
            gX_I32 count = model->params.pathWaypointCount;
            if (count < 1) {
                model->params.pathWaypoints[0] = model->params.pos.x;
                model->params.pathWaypoints[1] = model->params.pos.y;
                model->params.pathWaypoints[2] = model->params.pos.z;
                count = 1;
            }
            gX_I32 last = (count - 1) * 3;
            model->params.pathWaypoints[count * 3] =
                model->params.pathWaypoints[last] + 2.0f;
            model->params.pathWaypoints[count * 3 + 1] =
                model->params.pathWaypoints[last + 1];
            model->params.pathWaypoints[count * 3 + 2] =
                model->params.pathWaypoints[last + 2];
            model->params.pathWaypointCount = count + 1;
        }
    }
    bool paused = model->params.orbitPaused != 0;
    ImGui::BeginDisabled(!enabled);
    if (ImGui::Button(paused ? "Play##model_motion" : "Pause##model_motion")) {
        model->params.orbitPaused = paused ? 0 : 1;
    }
    ImGui::SameLine();
    bool loop = model->params.orbitLoop != 0;
    if (ImGui::Checkbox("Loop##model_motion", &loop))
        model->params.orbitLoop = loop ? 1 : 0;
    if (mode == 0) {
        const gX_I8 *planes[] = {"XY", "XZ", "YZ"};
        int plane = model->params.orbitPlane;
        if (plane < 0 || plane > 2) plane = 1;
        if (ImGui::Combo("plane", &plane, planes, 3)) model->params.orbitPlane = plane;
        ImGui::DragFloat3("center", (float *)&model->params.orbitCenter,
            0.05f, -1000.0f, 1000.0f);
        ImGui::DragFloat("radius", &model->params.orbitRadius, 0.05f, 0.0f, 1000.0f);
        ImGui::DragFloat("speed (degrees/sec)", &model->params.orbitSpeed,
            1.0f, -720.0f, 720.0f);
        ImGui::SliderFloat("start phase (degrees)", &model->params.orbitPhase, -360.0f, 360.0f);
        if (ImGui::Button("Keep current position on path"))
            gfx_model_orbit_capture_center(model);
    } else {
        ImGui::DragFloat("speed (units/sec)", &model->params.orbitSpeed,
            0.1f, 0.0f, 100.0f);
        bool pingPong = model->params.pathPingPong != 0;
        if (ImGui::Checkbox("Ping-pong", &pingPong))
            model->params.pathPingPong = pingPong ? 1 : 0;
        bool smooth = model->params.pathSmooth != 0;
        if (ImGui::Checkbox("Smooth (Catmull-Rom)", &smooth))
            model->params.pathSmooth = smooth ? 1 : 0;
        bool bezier = model->params.pathBezier != 0;
        if (ImGui::Checkbox("Bezier handles", &bezier)) {
            model->params.pathBezier = bezier ? 1 : 0;
            if (bezier)
                s_seedTangents(model->params.pathWaypoints,
                    model->params.pathWaypointCount,
                    model->params.pathTangents, model->params.pathTangentsIn,
                    gX_GFX_MODEL_WAYPOINTS);
        }
        gX_I1 independent = model->params.pathHandlesIndependent != 0;
        if (bezier && ImGui::Checkbox("Independent in/out", (bool *)&independent)) {
            model->params.pathHandlesIndependent = independent ? 1 : 0;
            if (independent)
                s_mirrorIn(model->params.pathTangents,
                    model->params.pathTangentsIn,
                    model->params.pathWaypointCount);
        }
        gX_I32 count = model->params.pathWaypointCount;
        if (count < 0) count = 0;
        if (count > gX_GFX_MODEL_WAYPOINTS) count = gX_GFX_MODEL_WAYPOINTS;
        model->params.pathWaypointCount = count;
        for (gX_I32 i = 0; i < count; i++) {
            ImGui::PushID(i);
            ImGui::DragFloat3("waypoint", &model->params.pathWaypoints[i * 3],
                0.05f, -1000.0f, 1000.0f);
            ImGui::SameLine();
            if (ImGui::SmallButton("X") && count > 2) {
                memmove(&model->params.pathWaypoints[i * 3],
                    &model->params.pathWaypoints[(i + 1) * 3],
                    (gX_U32)(count - i - 1) * 3 * sizeof(gX_F32));
                memmove(&model->params.pathTangents[i * 3],
                    &model->params.pathTangents[(i + 1) * 3],
                    (gX_U32)(count - i - 1) * 3 * sizeof(gX_F32));
                memmove(&model->params.pathTangentsIn[i * 3],
                    &model->params.pathTangentsIn[(i + 1) * 3],
                    (gX_U32)(count - i - 1) * 3 * sizeof(gX_F32));
                count--;
                model->params.pathWaypointCount = count;
            }
            if (bezier) {
                ImGui::Indent();
                ImGui::DragFloat3("handle out",
                    &model->params.pathTangents[i * 3], 0.05f, -1000.0f, 1000.0f);
                if (independent)
                    ImGui::DragFloat3("handle in",
                        &model->params.pathTangentsIn[i * 3], 0.05f, -1000.0f,
                        1000.0f);
                ImGui::Unindent();
            }
            ImGui::PopID();
        }
        if (count < gX_GFX_MODEL_WAYPOINTS && ImGui::Button("Add waypoint")) {
            gX_I32 last = (count > 0 ? count - 1 : 0) * 3;
            gX_F32v3 anchor = count > 0
                ? (gX_F32v3){model->params.pathWaypoints[last],
                    model->params.pathWaypoints[last + 1],
                    model->params.pathWaypoints[last + 2]}
                : model->params.pos;
            model->params.pathWaypoints[count * 3] = anchor.x + 2.0f;
            model->params.pathWaypoints[count * 3 + 1] = anchor.y;
            model->params.pathWaypoints[count * 3 + 2] = anchor.z;
            model->params.pathTangents[count * 3] = 0.0f;
            model->params.pathTangents[count * 3 + 1] = 0.0f;
            model->params.pathTangents[count * 3 + 2] = 0.0f;
            model->params.pathTangentsIn[count * 3] = 0.0f;
            model->params.pathTangentsIn[count * 3 + 1] = 0.0f;
            model->params.pathTangentsIn[count * 3 + 2] = 0.0f;
            model->params.pathWaypointCount = count + 1;
        }
        ImGui::SameLine();
        if (count < gX_GFX_MODEL_WAYPOINTS
            && ImGui::Button("Add at current position")) {
            model->params.pathWaypoints[count * 3] = model->params.pos.x;
            model->params.pathWaypoints[count * 3 + 1] = model->params.pos.y;
            model->params.pathWaypoints[count * 3 + 2] = model->params.pos.z;
            model->params.pathTangents[count * 3] = 0.0f;
            model->params.pathTangents[count * 3 + 1] = 0.0f;
            model->params.pathTangents[count * 3 + 2] = 0.0f;
            model->params.pathTangentsIn[count * 3] = 0.0f;
            model->params.pathTangentsIn[count * 3 + 1] = 0.0f;
            model->params.pathTangentsIn[count * 3 + 2] = 0.0f;
            model->params.pathWaypointCount = count + 1;
        }
        ImGui::TextDisabled("Waypoints %d/%d; one-shot pauses on the final point.",
            count, gX_GFX_MODEL_WAYPOINTS);
    }
    ImGui::TextDisabled("Path preview is visible in the viewport; one-shot motion pauses at the end of the path.");
    ImGui::EndDisabled();
}
gX_I0 gfx_editor_model_orbit_panel(gX_RendererGFX_Model *model,
    const GfxModelOrbitPanelContext *Context)
{
    if (!Context) return;
    s_seedTangents = Context->SeedTangents;
    s_mirrorIn = Context->MirrorIn;
    gfx_model_orbit_panel(model);
}

#endif //gX_ENABLE_RENDERER
