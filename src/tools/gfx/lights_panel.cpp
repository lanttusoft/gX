/**********************************************************************************************
*
*   [gX: src/tools/gfx/lights_panel.cpp]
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

//ai: GX-I194 — Lights lab split out of gfx_editor.cpp: heap lights, shadow
//    and CSM controls, motion-path authoring. Selection, cookie scratch and
//    light access stay caller-owned through GfxLightsPanelContext.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "lights_panel.h"
#include "gfx_editor_ui.h"
#include "../../common/log.h"
#include "../../renderer/gfx.h"
#include "../../gxmath/constants.h"
#include "../../settings.h"
#include "../imgui/imgui.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

static gX_I8 *s_textureScratch;
static gX_I32 s_textureScratchCapacity;
static gX_I32 s_selectedLight = -1;
static gX_I32 s_selectedModel = -1;
static gX_RendererGFX_Light *(*s_lightAt)(gX_RendererGFX *, gX_I32);
static gX_I1 (*s_colorEdit)(const gX_I8 *, gX_Color *);
static const gX_I8 *(*s_lightTypeName)(gX_I32);
static gX_I0 (*s_browseCookie)(gX_I32);
static gX_I1 (*s_fileExists)(const gX_I8 *);
static gX_I0 (*s_seedTangents)(gX_F32 *, gX_I32, gX_F32 *, gX_F32 *, gX_I32);
static gX_I0 (*s_mirrorIn)(const gX_F32 *, gX_F32 *, gX_I32);
static gX_I0 gfx_light_orbit_panel(gX_RendererGFX_Light *light);

extern "C" gX_I0 gX_Tools_Gfx_MarkEdited(gX_I0);

static gX_I0 gfx_lights_panel(gX_RendererGFX *gfx) {
    if (!ImGui::CollapsingHeader("Lights", ImGuiTreeNodeFlags_DefaultOpen)) return;
    gfx_ui_domain_selector(GX_SETTINGS_UI_DOMAIN_LIGHTS,
        "detail##lights", &settings.uiLevelLights);
    gX_I1 lightAdvanced = gfx_ui_domain_section(
        GX_SETTINGS_UI_DOMAIN_LIGHTS, (const gX_I8 *)"light_advanced",
        GX_SETTINGS_UI_ADVANCED);
    if (ImGui::DragFloat("sun brightness", &gfx->sun.brightness,
            0.02f, 0.0f, 8.0f))
        gX_Tools_Gfx_MarkEdited();
    {
        gX_Color before = gfx->sun.color;
        s_colorEdit("sun color", &gfx->sun.color);
        if (memcmp(&before, &gfx->sun.color, sizeof(before)) != 0)
            gX_Tools_Gfx_MarkEdited();
    }
    gX_I1 sunShadows = gfx->sun.castShadows ? 1 : 0;
    if (ImGui::Checkbox("sun casts shadows", (bool *)&sunShadows)) {
        gfx->sun.castShadows = sunShadows;
        gX_Tools_Gfx_MarkEdited();
    }
    if (lightAdvanced) {
        if (ImGui::DragFloat3("sun dir", (float *)&gfx->sun.dir,
                0.02f, -1.0f, 1.0f))
            gX_Tools_Gfx_MarkEdited();
        {
            gX_Color before = gfx->sun.diffuseTint;
            s_colorEdit("sun diffuse tint", &gfx->sun.diffuseTint);
            if (memcmp(&before, &gfx->sun.diffuseTint, sizeof(before)) != 0)
                gX_Tools_Gfx_MarkEdited();
        }
        {
            gX_Color before = gfx->sun.specularTint;
            s_colorEdit("sun specular tint", &gfx->sun.specularTint);
            if (memcmp(&before, &gfx->sun.specularTint, sizeof(before)) != 0)
                gX_Tools_Gfx_MarkEdited();
        }
        if (ImGui::DragFloat("sun diffuse factor", &gfx->sun.diffuseFactor,
                0.01f, 0.0f, 4.0f))
            gX_Tools_Gfx_MarkEdited();
        if (ImGui::DragFloat("sun specular factor", &gfx->sun.specularFactor,
                0.01f, 0.0f, 4.0f))
            gX_Tools_Gfx_MarkEdited();
    }

    //opencode: heap select list — index validated per frame (remove/add
    //   recycle slots; a stale selection resets instead of dangling).
    gX_U32 nLights = 0;
    for (gX_U32 li = 0; li < gfx->lights.amount; li++)
        if (s_lightAt(gfx, (gX_I32)li)) nLights++;
    ImGui::Text("heap lights: %u", nLights);
    if (ImGui::Button("Add light")) {
        gX_I32 idx = gX_RendererGFX_Light_Add(gfx);
        if (idx >= 0) {
            s_selectedLight = idx;
            s_selectedModel = -1;
            gX_Tools_Gfx_MarkEdited();
            gX_TraceLog(gX_LOG_INFO, "GfxEd: light added at %d", idx);
        }
    }
    ImGui::SameLine();
    if (ImGui::Button("Remove selected") && s_selectedLight >= 0) {
        gX_RendererGFX_Light_Remove(gfx, (gX_U32)s_selectedLight);
        gX_TraceLog(gX_LOG_INFO, "GfxEd: light %d removed", s_selectedLight);
        s_selectedLight = -1;
        gX_Tools_Gfx_MarkEdited();
    }
    //opencode: Sky Lab light studio — classic key/fill/rim triple. Additive
    //   (remove by hand); directional dirs are light-travel directions.
    if (ImGui::Button("3-point studio")) {
        gX_I32 key = gX_RendererGFX_Light_Add(gfx);
        if (key >= 0) {
            gX_RendererGFX_Light *l = &((gX_RendererGFX_Light *)gfx->lights.data)[key];
            l->type = 0; l->dir = (gX_F32v3){-0.5f, -0.75f, -0.45f};
            l->brightness = 2.2f; l->color = (gX_Color){255, 238, 220, 255};
        }
        gX_I32 fill = gX_RendererGFX_Light_Add(gfx);
        if (fill >= 0) {
            gX_RendererGFX_Light *l = &((gX_RendererGFX_Light *)gfx->lights.data)[fill];
            l->type = 0; l->dir = (gX_F32v3){0.65f, -0.25f, 0.35f};
            l->brightness = 0.7f; l->color = (gX_Color){200, 220, 255, 255};
        }
        gX_I32 rim = gX_RendererGFX_Light_Add(gfx);
        if (rim >= 0) {
            gX_RendererGFX_Light *l = &((gX_RendererGFX_Light *)gfx->lights.data)[rim];
            l->type = 0; l->dir = (gX_F32v3){-0.15f, -0.55f, 0.8f};
            l->brightness = 1.4f; l->color = (gX_Color){255, 255, 240, 255};
        }
        if (key >= 0 || fill >= 0 || rim >= 0) gX_Tools_Gfx_MarkEdited();
        gX_TraceLog(gX_LOG_INFO, "GfxEd: 3-point studio added (key=%d fill=%d rim=%d)", key, fill, rim);
    }
    if (s_selectedLight >= 0 && !s_lightAt(gfx, s_selectedLight)) s_selectedLight = -1;
    for (gX_U32 li = 0; li < gfx->lights.amount; li++) {
        gX_RendererGFX_Light *l = s_lightAt(gfx, (gX_I32)li);
        if (!l) continue;
        gX_I8 cap[64];
        snprintf(cap, sizeof(cap), "%u: %s b=%.2f", li,
            s_lightTypeName(l->type), (double)l->brightness);
        if (ImGui::Selectable(cap, (gX_I32)li == s_selectedLight)) {
            s_selectedLight = (gX_I32)li;
            s_selectedModel = -1;
        }
    }
    if (s_selectedLight >= 0) {
        gX_RendererGFX_Light *l = s_lightAt(gfx, s_selectedLight);
        if (!l) return;
        ImGui::Separator();
        ImGui::Text("light %d (%s)", s_selectedLight, s_lightTypeName(l->type));
#ifndef GX_LEAN_RELEASE
        if (l->ownerUid != 0) {
            ImGui::TextDisabled("Imported light: follows model TRS. Editing or promoting it replaces that source on reload.");
            if (ImGui::Button("Promote to authored light")) {
                gX_I1 promoted = gX_RendererGFX_Light_Promote(gfx, l);
                if (promoted) gX_Tools_Gfx_MarkEdited();
                else {
                    gX_TraceLog(gX_LOG_WARNING,
                        "GfxEd: light promotion failed light=%d",
                        s_selectedLight);
                }
            }
        }
#endif
        const gX_I8 *types[3] = { "directional", "point", "spot" };
        int ti = (l->type < 0 || l->type > 2) ? 1 : l->type;
        if (ImGui::Combo("type", &ti, types, 3)) l->type = ti;
        ImGui::BeginDisabled(l->orbitEnabled && l->type == 1);
        ImGui::DragFloat3("pos", (float *)&l->pos, 0.1f);
        ImGui::EndDisabled();
        ImGui::DragFloat("brightness", &l->brightness, 0.02f, 0.0f, 8.0f);
        s_colorEdit("color##light", &l->color);
        gX_I1 sh = l->castShadows ? 1 : 0;
        if (ImGui::Checkbox("cast shadows", (bool *)&sh)) l->castShadows = sh ? 1 : 0;
        if (lightAdvanced) {
            gfx_light_orbit_panel(l);
            ImGui::DragFloat3("dir", (float *)&l->dir, 0.02f, -1.0f, 1.0f);
            s_colorEdit("diffuse tint", &l->diffuseTint);
            s_colorEdit("specular tint", &l->specularTint);
            ImGui::DragFloat("diffuse", &l->diffuseFactor, 0.01f, 0.0f, 2.0f);
            ImGui::DragFloat("specular", &l->specularFactor, 0.01f, 0.0f, 2.0f);
            ImGui::DragFloat("atten const", &l->attenConst, 0.01f, 0.0f, 4.0f);
            ImGui::DragFloat("atten linear", &l->attenLinear, 0.005f, 0.0f, 2.0f);
            ImGui::DragFloat("atten quad", &l->attenQuad, 0.005f, 0.0f, 2.0f);
            ImGui::DragFloat("spot cone FOV", &l->fov, 0.5f, 1.0f, 179.0f);
            ImGui::DragFloat("shadow far", &l->shadowFar, 1.0f, 1.0f, 2000.0f);
            ImGui::DragFloat("shadow range (0 = unlimited)", &l->shadowRange, 0.1f, 0.0f, 500.0f);
            int shadowSize = (int)l->shadowSize;
            if (shadowSize < 128) shadowSize = 128;
            if (shadowSize > 4096) shadowSize = 4096;
            if (ImGui::SliderInt("shadow resolution", &shadowSize, 128, 4096))
                l->shadowSize = (gX_U32)shadowSize;
            gX_I1 cookie = l->cookieEnabled ? 1 : 0;
#ifndef GX_LEAN_RELEASE
            gX_I1 cookieWas = cookie;
#endif
            if (ImGui::Checkbox("projected cookie", (bool *)&cookie)) {
                l->cookieEnabled = cookie;
#ifndef GX_LEAN_RELEASE
                if (cookie != cookieWas) {
#endif
                gfx->common.cookieAtlasDirty = 1;
#ifndef GX_LEAN_RELEASE
                if (l->ownerUid == 0) gX_Tools_Gfx_MarkEdited();
                }
#else
                gX_Tools_Gfx_MarkEdited();
#endif
            }
            ImGui::InputText("cookie texture", s_textureScratch, (size_t)s_textureScratchCapacity);
            ImGui::SameLine();
            if (ImGui::SmallButton("Browse##cookie"))
                s_browseCookie(s_selectedLight);
            gX_I1 cookieFits = 1;
#ifndef GX_LEAN_RELEASE
            cookieFits = strlen((const char *)s_textureScratch)
                < sizeof(l->cookiePath);
#endif
            if (ImGui::Button("Set cookie from path")
                && s_fileExists(s_textureScratch) && cookieFits) {
#ifndef GX_LEAN_RELEASE
                gX_I1 changed = !l->cookieEnabled
                    || strcmp((const char *)l->cookiePath,
                        (const char *)s_textureScratch) != 0;
                if (changed) {
#endif
                gX_RendererGFX_Light_SetCookie(gfx, l, s_textureScratch);
#ifndef GX_LEAN_RELEASE
                if (l->ownerUid == 0) gX_Tools_Gfx_MarkEdited();
                }
#else
                gX_Tools_Gfx_MarkEdited();
#endif
            }
            ImGui::SameLine();
            if (ImGui::Button("Clear cookie")) {
#ifndef GX_LEAN_RELEASE
                if (l->cookieEnabled || l->cookiePath[0]) {
#endif
                l->cookieEnabled = 0;
                l->cookiePath[0] = 0;
                gfx->common.cookieAtlasDirty = 1;
#ifndef GX_LEAN_RELEASE
                if (l->ownerUid == 0) gX_Tools_Gfx_MarkEdited();
                }
#else
                gX_Tools_Gfx_MarkEdited();
#endif
            }
            if (!cookieFits) ImGui::TextDisabled("cookie path exceeds 127 characters");
            if (l->cookiePath[0]) ImGui::TextDisabled("cookie: %s", l->cookiePath);
        }
    }
}

static gX_I0 gfx_shadow_panel(gX_RendererGFX *gfx) {
    if (!ImGui::CollapsingHeader("Shadow")) return;
    gX_RendererGFX_State before = gfx->state;
    gX_I1 shadows = gfx->state.ENABLE_SHADOWS ? 1 : 0;
    if (ImGui::Checkbox("directional / CSM shadows", (bool *)&shadows))
        gfx->state.ENABLE_SHADOWS = shadows;
    gX_I1 ps = gfx->state.ENABLE_POINT_SHADOWS ? 1 : 0;
    if (ImGui::Checkbox("point shadows", (bool *)&ps))
        gfx->state.ENABLE_POINT_SHADOWS = ps ? 1 : 0;
    ImGui::DragFloat("bias min", &gfx->state.shadowBiasMin, 0.0001f, 0.0f, 0.05f, "%.5f");
    ImGui::DragFloat("bias max", &gfx->state.shadowBiasMax, 0.0001f, 0.0f, 0.05f, "%.5f");
    ImGui::DragFloat("point bias", &gfx->state.pointShadowBias, 0.0005f, 0.0f, 0.1f, "%.4f");
    ImGui::DragFloat("point min bias", &gfx->state.pointShadowMinBias, 0.0005f, 0.0f, 0.1f, "%.4f");
    ImGui::DragFloat("point extra", &gfx->state.pointShadowExtra, 0.01f, 0.0f, 2.0f);
    if (memcmp(&before, &gfx->state, sizeof(before)) != 0)
        gX_Tools_Gfx_MarkEdited();
}

static gX_I0 gfx_csm_panel(gX_RendererGFX *gfx) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER, (const gX_I8 *)"csm",
            GX_SETTINGS_UI_ADVANCED)) return;
    if (!ImGui::CollapsingHeader("Shadows (CSM)")) return;
    int cc = gfx->csm.cascadeCount;
    if (cc < 1) cc = 1;
    if (cc > 4) cc = 4;
    gX_I1 csmChanged = 0;
    if (ImGui::SliderInt("cascades", &cc, 1, 4)) {
        gfx->csm.cascadeCount = cc;
        csmChanged = 1;
    }
    csmChanged |= ImGui::DragFloat("distance 0", &gfx->csm.cascadeDistances[0], 0.5f, 1.0f, 200.0f);
    csmChanged |= ImGui::DragFloat("distance 1", &gfx->csm.cascadeDistances[1], 0.5f, 1.0f, 400.0f);
    csmChanged |= ImGui::DragFloat("distance 2", &gfx->csm.cascadeDistances[2], 1.0f, 1.0f, 800.0f);
    csmChanged |= ImGui::DragFloat("distance 3", &gfx->csm.cascadeDistances[3], 1.0f, 1.0f, 1500.0f);
    csmChanged |= ImGui::DragFloat("cascade blend scale", &gfx->csm.blendScale, 0.01f, 0.0f, 2.0f);
    if (csmChanged) gX_Tools_Gfx_MarkEdited();
}

static gX_I0 gfx_light_orbit_capture_center(gX_RendererGFX_Light *light) {
    gX_F32 radius = fmaxf(0.0f, light->orbitRadius);
    gX_F32 phase = isfinite(light->orbitPhase) ? light->orbitPhase : 0.0f;
    gX_F32 radians = phase * gX_DEG2RAD;
    gX_F32 x = cosf(radians) * radius;
    gX_F32 y = sinf(radians) * radius;
    light->orbitElapsed = 0.0;
    switch (light->orbitPlane) {
        case 0:
            light->orbitCenter = (gX_F32v3){light->pos.x - x,
                light->pos.y - y, light->pos.z};
            break;
        case 2:
            light->orbitCenter = (gX_F32v3){light->pos.x,
                light->pos.y - x, light->pos.z - y};
            break;
        default:
            light->orbitCenter = (gX_F32v3){light->pos.x - x,
                light->pos.y, light->pos.z - y};
            break;
    }
}

static gX_I0 gfx_light_orbit_panel(gX_RendererGFX_Light *light) {
    if (!gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_LIGHTS,
            (const gX_I8 *)"light_motion_path", GX_SETTINGS_UI_ADVANCED)) return;
    if (!ImGui::CollapsingHeader("Motion path")) return;
    bool enabled = light->orbitEnabled != 0;
    if (ImGui::Checkbox("Enable motion path", &enabled)) {
        light->orbitEnabled = enabled ? 1 : 0;
        if (enabled && light->type == 1 && light->pathMode == 0)
            gfx_light_orbit_capture_center(light);
    }
    if (light->type != 1) {
        ImGui::TextDisabled("Motion paths currently animate point lights only.");
        return;
    }
    const gX_I8 *modes[] = {"Circle", "Waypoints"};
    int mode = light->pathMode == 1 ? 1 : 0;
    if (ImGui::Combo("mode", &mode, modes, 2)) {
        light->pathMode = mode;
        light->orbitElapsed = 0.0;
        light->orbitPaused = 0;
#ifndef GX_LEAN_RELEASE
        light->orbitAutoPaused = 0;
#endif
        if (mode == 0) {
            gfx_light_orbit_capture_center(light);
        } else if (light->pathWaypointCount < 2) {
            gX_I32 count = light->pathWaypointCount;
            if (count < 1) {
                light->pathWaypoints[0] = light->pos.x;
                light->pathWaypoints[1] = light->pos.y;
                light->pathWaypoints[2] = light->pos.z;
                count = 1;
            }
            gX_I32 last = (count - 1) * 3;
            light->pathWaypoints[count * 3] = light->pathWaypoints[last] + 2.0f;
            light->pathWaypoints[count * 3 + 1] = light->pathWaypoints[last + 1];
            light->pathWaypoints[count * 3 + 2] = light->pathWaypoints[last + 2];
            light->pathWaypointCount = count + 1;
        }
    }
    bool paused = light->orbitPaused != 0;
    ImGui::BeginDisabled(!enabled);
    if (ImGui::Button(paused ? "Play##light_motion" : "Pause##light_motion")) {
        light->orbitPaused = paused ? 0 : 1;
#ifndef GX_LEAN_RELEASE
        light->orbitAutoPaused = 0;
#endif
    }
    ImGui::SameLine();
    bool loop = light->orbitLoop != 0;
    if (ImGui::Checkbox("Loop##light_motion", &loop))
        light->orbitLoop = loop ? 1 : 0;
    if (mode == 0) {
        const gX_I8 *planes[] = {"XY", "XZ", "YZ"};
        int plane = light->orbitPlane;
        if (plane < 0 || plane > 2) plane = 1;
        if (ImGui::Combo("plane", &plane, planes, 3)) light->orbitPlane = plane;
        ImGui::DragFloat3("center", (float *)&light->orbitCenter,
            0.05f, -1000.0f, 1000.0f);
        ImGui::DragFloat("radius", &light->orbitRadius, 0.05f, 0.0f, 1000.0f);
        ImGui::DragFloat("speed (degrees/sec)", &light->orbitSpeed,
            1.0f, -720.0f, 720.0f);
        ImGui::SliderFloat("start phase (degrees)", &light->orbitPhase, -360.0f, 360.0f);
        if (ImGui::Button("Keep current position on path"))
            gfx_light_orbit_capture_center(light);
    } else {
        ImGui::DragFloat("speed (units/sec)", &light->orbitSpeed,
            0.1f, 0.0f, 100.0f);
        bool pingPong = light->pathPingPong != 0;
        if (ImGui::Checkbox("Ping-pong", &pingPong))
            light->pathPingPong = pingPong ? 1 : 0;
        bool smooth = light->pathSmooth != 0;
        if (ImGui::Checkbox("Smooth (Catmull-Rom)", &smooth))
            light->pathSmooth = smooth ? 1 : 0;
        bool bezier = light->pathBezier != 0;
        if (ImGui::Checkbox("Bezier handles", &bezier)) {
            light->pathBezier = bezier ? 1 : 0;
            if (bezier)
                s_seedTangents(light->pathWaypoints,
                    light->pathWaypointCount, light->pathTangents,
                    light->pathTangentsIn, gX_GFX_LIGHT_WAYPOINTS);
        }
        gX_I1 independent = light->pathHandlesIndependent != 0;
        if (bezier && ImGui::Checkbox("Independent in/out", (bool *)&independent)) {
            light->pathHandlesIndependent = independent ? 1 : 0;
            if (independent)
                s_mirrorIn(light->pathTangents, light->pathTangentsIn,
                    light->pathWaypointCount);
        }
        gX_I32 count = light->pathWaypointCount;
        if (count < 0) count = 0;
        if (count > gX_GFX_LIGHT_WAYPOINTS) count = gX_GFX_LIGHT_WAYPOINTS;
        light->pathWaypointCount = count;
        for (gX_I32 i = 0; i < count; i++) {
            ImGui::PushID(i);
            ImGui::DragFloat3("waypoint", &light->pathWaypoints[i * 3],
                0.05f, -1000.0f, 1000.0f);
            ImGui::SameLine();
            if (ImGui::SmallButton("X") && count > 2) {
                memmove(&light->pathWaypoints[i * 3],
                    &light->pathWaypoints[(i + 1) * 3],
                    (gX_U32)(count - i - 1) * 3 * sizeof(gX_F32));
                memmove(&light->pathTangents[i * 3],
                    &light->pathTangents[(i + 1) * 3],
                    (gX_U32)(count - i - 1) * 3 * sizeof(gX_F32));
                memmove(&light->pathTangentsIn[i * 3],
                    &light->pathTangentsIn[(i + 1) * 3],
                    (gX_U32)(count - i - 1) * 3 * sizeof(gX_F32));
                count--;
                light->pathWaypointCount = count;
            }
            if (bezier) {
                ImGui::Indent();
                ImGui::DragFloat3("handle out", &light->pathTangents[i * 3],
                    0.05f, -1000.0f, 1000.0f);
                if (independent)
                    ImGui::DragFloat3("handle in",
                        &light->pathTangentsIn[i * 3], 0.05f, -1000.0f, 1000.0f);
                ImGui::Unindent();
            }
            ImGui::PopID();
        }
        if (count < gX_GFX_LIGHT_WAYPOINTS && ImGui::Button("Add waypoint")) {
            gX_I32 last = (count > 0 ? count - 1 : 0) * 3;
            gX_F32v3 anchor = count > 0
                ? (gX_F32v3){light->pathWaypoints[last],
                    light->pathWaypoints[last + 1],
                    light->pathWaypoints[last + 2]}
                : light->pos;
            light->pathWaypoints[count * 3] = anchor.x + 2.0f;
            light->pathWaypoints[count * 3 + 1] = anchor.y;
            light->pathWaypoints[count * 3 + 2] = anchor.z;
            light->pathTangents[count * 3] = 0.0f;
            light->pathTangents[count * 3 + 1] = 0.0f;
            light->pathTangents[count * 3 + 2] = 0.0f;
            light->pathTangentsIn[count * 3] = 0.0f;
            light->pathTangentsIn[count * 3 + 1] = 0.0f;
            light->pathTangentsIn[count * 3 + 2] = 0.0f;
            light->pathWaypointCount = count + 1;
        }
        ImGui::SameLine();
        if (count < gX_GFX_LIGHT_WAYPOINTS
            && ImGui::Button("Add at current position")) {
            light->pathWaypoints[count * 3] = light->pos.x;
            light->pathWaypoints[count * 3 + 1] = light->pos.y;
            light->pathWaypoints[count * 3 + 2] = light->pos.z;
            light->pathTangents[count * 3] = 0.0f;
            light->pathTangents[count * 3 + 1] = 0.0f;
            light->pathTangents[count * 3 + 2] = 0.0f;
            light->pathTangentsIn[count * 3] = 0.0f;
            light->pathTangentsIn[count * 3 + 1] = 0.0f;
            light->pathTangentsIn[count * 3 + 2] = 0.0f;
            light->pathWaypointCount = count + 1;
        }
        ImGui::TextDisabled("Waypoints %d/%d; one-shot pauses on the final point.",
            count, gX_GFX_LIGHT_WAYPOINTS);
    }
    ImGui::TextDisabled("Path preview is visible in the viewport; one-shot motion pauses at the end of the path.");
    ImGui::EndDisabled();
}
gX_I0 gfx_editor_lights_lab(gX_RendererGFX *gfx,
    const GfxLightsPanelContext *Context)
{
    if (!Context) return;
    s_textureScratch = Context->TextureScratch;
    s_textureScratchCapacity = Context->TextureScratchCapacity;
    s_selectedLight = Context->SelectedLight ? *Context->SelectedLight : -1;
    s_selectedModel = Context->SelectedModel ? *Context->SelectedModel : -1;
    s_lightAt = Context->LightAt;
    s_colorEdit = Context->ColorEdit;
    s_lightTypeName = Context->LightTypeName;
    s_browseCookie = Context->BrowseCookie;
    s_fileExists = Context->FileExists;
    s_seedTangents = Context->SeedTangents;
    s_mirrorIn = Context->MirrorIn;
    gfx_lights_panel(gfx);
    gfx_shadow_panel(gfx);
    gfx_csm_panel(gfx);
    if (Context->SelectedLight) *Context->SelectedLight = s_selectedLight;
    if (Context->SelectedModel) *Context->SelectedModel = s_selectedModel;
}

#endif //gX_ENABLE_RENDERER
