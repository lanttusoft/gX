/**********************************************************************************************
*
*   [gX: src/tools/sky/sky_editor.cpp]
*   Sky editor — look parameters + the ephemeris clock over the sky scene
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


//opencode: the sky renderer's sun/moon/planet directions are computed from
//   gamedata.ephemeris, so this editor drives two things: the look parameters
//   (density/hue/glow/contrast/altitude/turbidity/disks/stars/moon/helpers)
//   and the ephemeris clock (scrub + play at a speed). Presets go through
//   gX_RendererSky_Preset_Save/Load (JSON, shipped paths refused under the
//   harness guard). Opened by --sky-editor (routes to the sky scene),
//   GX_TOOLS_OPEN=sky, or the title EXTRAS card.
//opencode: raylib headers FIRST with C++ linkage — wrapper headers reached
//   through renderer.h would give raymath's operator overloads C linkage
//   (see src/tools/gfx/gfx_editor.cpp).
#include "raylib.h"
#include "raymath.h"

#include "../imgui/imgui.h"
#include "../imgui/imgui_property.h"
#include "../tools_ui.h"
#include "../tools_ui_scale.h"

#include "../../common/log.h"
#include "../../game/game.h"
#include "../../renderer/renderer.h"
#include "../../renderer/sky.h"
#include "../../wrappers/file.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern "C" gX_I1 *gX_Tools_RuntimeSkyFlag(gX_I0);
extern "C" gX_F64 gX_FrameTime_Get(gX_I0);
extern "C" gX_I0 gX_Tools_RequestClose(gX_I0);

//opencode: kernel profile — the sky scene lives in the renderer cluster, so
//   the whole implementation is guarded and the entry point becomes a no-op
//   there (previously the editor's renderer references broke
//   `make check-kernel`; same shape as the physics editor).
#if gX_ENABLE_RENDERER == 1

#define GX_SKYE_PATH_MAX 256
#define GX_SKYE_FILE_MAX 16
#define GX_SKYE_DIR "resources/tools/sky"
#define GX_SKYE_YEAR_SEC 36000.0  // ephemeris reference period (Earth orbit)

static gX_I8  s_skyePath[GX_SKYE_PATH_MAX] = GX_SKYE_DIR "/editor.json";
static gX_I8  s_skyeStatus[192] = "ready";
static gX_I8  s_skyeFiles[GX_SKYE_FILE_MAX][128];
static gX_I32 s_skyeFileCount = 0;
static gX_I1  s_skyeTraced = 0;
static gX_I1  s_skyeFilesInit = 0;
static gX_I1  s_skyePlaying = 0;
//ai: GX-I193 — witness-only bodies stay in Debug/probe builds; the typed
//    row layer and the real panel rows remain in Release.
#ifndef GX_LEAN_RELEASE
//ai: GX-I193 — direction-leaf witness; only drawn under the audit hook.
static gX_F32v3 s_uiDirectionDemo = {0.6f, 0.5f, 0.6f};
static gX_I32 s_uiDirectionMode = GX_TOOLS_UI_DIRECTION_SPHERICAL;
static gX_I32 s_uiIntDemo = 1;
static gX_I32 s_uiEnumDemo = 0;
static const char *s_uiEnumItems[] = {"linear", "log", "automatic"};

typedef struct gX_SkyeUiTreeCounts {
    gX_I32 forms;
    gX_I32 sections;
    gX_I32 rows;
    gX_I32 actions;
} gX_SkyeUiTreeCounts;

static gX_I0 Skye_UiTreeCount(const gX_Tools_UI_Node *node,
    gX_I32 index, gX_I0 *user)
{
    (gX_I0)index;
    gX_SkyeUiTreeCounts *counts = (gX_SkyeUiTreeCounts *)user;
    if (!counts) return;
    if (node->kind == GX_TOOLS_UI_NODE_FORM) counts->forms++;
    else if (node->kind == GX_TOOLS_UI_NODE_SECTION) counts->sections++;
    else if (node->kind == GX_TOOLS_UI_NODE_ROW) counts->rows++;
    else if (node->kind == GX_TOOLS_UI_NODE_ACTION_ROW) counts->actions++;
}

static gX_I0 Skye_UiResetDensity(gX_I0 *user)
{
    gX_F32 *value = (gX_F32 *)user;
    if (value) *value = 1.0f;
}

static gX_I0 Skye_UiResetMode(gX_I0 *user)
{
    gX_I32 *mode = (gX_I32 *)user;
    if (mode) *mode = GX_TOOLS_UI_DIRECTION_SPHERICAL;
}
#endif //GX_LEAN_RELEASE
static gX_F32 s_skyeSpeed = 600.0f;   // ephemeris seconds per real second
static gX_F64 s_skyeTimeSec = 0.0;

//ai: X2-01 — the sky preset's authored look fields. A baseline lets the
//   guard see every row edit without threading changed flags through the
//   shared UI layer; clock playback stays preview-only.
typedef struct gX_SkyeLook {
    gX_F32 skyDensity;
    gX_F32 skyHue;
    gX_F32 horizonGlow;
    gX_F32 skyContrast;
    gX_F32 altitude;
    gX_F32 turbidity;
    gX_F32 sunDiskSize;
    gX_F32 sunDiskIntensity;
    gX_F32 starDensity;
    gX_F32 starBrightness;
    gX_F32 starTwinkleSpeed;
    gX_F32 moonSize;
    gX_F32 moonBrightness;
    gX_I1  showHelpers;
} gX_SkyeLook;

static gX_SkyeLook s_skyeBaseline;
static gX_I1 s_skyeBaselineValid = 0;
static gX_I1 s_skyeTimeEdited = 0;
static gX_I1 s_skyeSeenOpen = 0;

static gX_I0 Skye_Look(gX_RendererSky *sky, gX_SkyeLook *look) {
    memset(look, 0, sizeof(*look));
    look->skyDensity = sky->skyDensity;
    look->skyHue = sky->skyHue;
    look->horizonGlow = sky->horizonGlow;
    look->skyContrast = sky->skyContrast;
    look->altitude = sky->altitude;
    look->turbidity = sky->turbidity;
    look->sunDiskSize = sky->sunDiskSize;
    look->sunDiskIntensity = sky->sunDiskIntensity;
    look->starDensity = sky->starDensity;
    look->starBrightness = sky->starBrightness;
    look->starTwinkleSpeed = sky->starTwinkleSpeed;
    look->moonSize = sky->moonSize;
    look->moonBrightness = sky->moonBrightness;
    look->showHelpers = sky->showHelpers;
}

static gX_I0 Skye_CaptureBaseline(gX_RendererSky *sky) {
    if (!sky) {
        s_skyeBaselineValid = 0;
        return;
    }
    Skye_Look(sky, &s_skyeBaseline);
    s_skyeBaselineValid = 1;
    s_skyeTimeEdited = 0;
}

static gX_I1 Skye_LookDirty(gX_RendererSky *sky) {
    if (!sky || !s_skyeBaselineValid) return 0;
    gX_SkyeLook look;
    Skye_Look(sky, &look);
    return memcmp(&look, &s_skyeBaseline, sizeof(look)) != 0;
}

extern "C" gX_I0 gX_EditorHost_CloseDecision(const gX_I8 *label);
static gX_RendererSky *Skye_Active(void);

extern "C" gX_I1 gX_Tools_Sky_CloseGuard(gX_I0);
extern "C" gX_I1 gX_Tools_Sky_CloseGuard(gX_I0) {
    if (!*gX_Tools_RuntimeSkyFlag()) return 1;
    gX_RendererSky *sky = Skye_Active();
    if (!s_skyeTimeEdited && !Skye_LookDirty(sky)) return 1;
    gX_EditorHost_CloseDecision((const gX_I8 *)"Sky editor");
    return 0;
}

static gX_RendererSky *Skye_Active(void) {
    if (!renderer.sky.data || renderer.sky.amount == 0) return NULL;
    return (gX_RendererSky *)renderer.sky.data;
}

#define Skye_Status(...) gX_Tools_UI_Status((char *)s_skyeStatus, \
    (gX_I32)sizeof(s_skyeStatus), __VA_ARGS__)

static gX_I0 Skye_RefreshFiles(void) {
    s_skyeFileCount = gX_File_Directory_ListSuffix(GX_SKYE_DIR, ".json",
        s_skyeFiles, GX_SKYE_FILE_MAX);
}

//opencode: apply the editor clock to the ephemeris and refresh body directions.
static gX_I0 Skye_ApplyTime(gX_F64 t) {
    s_skyeTimeSec = t;
    gamedata.ephemeris.timeSec = t;
    gX_Ephemeris_Update(&gamedata.ephemeris, t);
}

static gX_F32 Skye_SunElevation(void) {
    gX_Ephemeris_Body *sun = gX_Ephemeris_GetBody(&gamedata.ephemeris, "Sun");
    return sun ? sun->direction.y : 0.0f;
}

static gX_I0 Skye_Load(gX_RendererSky *sky, const gX_I8 *path) {
    if (gX_RendererSky_Preset_Load(sky, path) == 0) {
        s_skyeTimeSec = gamedata.ephemeris.timeSec;
        Skye_CaptureBaseline(sky);
        Skye_Status("loaded %s (t=%.0fs)", path, s_skyeTimeSec);
    } else {
        Skye_Status("LOAD FAILED <- %s", path);
    }
}

//ai: GX-I194 — adapt the shared asset-path row to the sky preset callbacks.
static gX_I0 Skye_PathLoad(const char *path, gX_I0 *user) {
    Skye_Load((gX_RendererSky *)user, (const gX_I8 *)path);
}

static gX_I0 Skye_PathSave(const char *path, gX_I0 *user) {
    gX_RendererSky *sky = (gX_RendererSky *)user;
    if (gX_RendererSky_Preset_Save(sky, (const gX_I8 *)path) == 0) {
        Skye_CaptureBaseline(sky);
        Skye_Status("saved -> %s", path);
        Skye_RefreshFiles();
    } else {
        Skye_Status("SAVE FAILED -> %s", path);
    }
}

extern "C" gX_I0 gX_Tools_Sky_Draw(gX_I0);
extern "C" gX_I0 gX_Tools_Sky_Draw(gX_I0) {
    gX_I1 open = *gX_Tools_RuntimeSkyFlag();
    if (!open) {
        s_skyeSeenOpen = 0;
        return;
    }
#ifndef GX_LEAN_RELEASE
    {
        //ai: mutate an authored row only after the open baseline exists, so
        //   the display test proves baseline comparison rather than the hook.
        static gX_I1 testEditDone = 0;
        const gX_I8 *testEdit = getenv("GX_SKY_TEST_EDIT");
        if (!testEditDone && s_skyeBaselineValid && s_skyeSeenOpen
            && testEdit && testEdit[0] && testEdit[0] != '0') {
            gX_RendererSky *testSky = Skye_Active();
            if (testSky) {
                testSky->skyHue += 0.05f;
                testEditDone = 1;
                gX_TraceLog(gX_LOG_INFO, "SKY_EDITOR: test dirty");
            }
        }
    }
    {
        static gX_I1 testClockDone = 0;
        const gX_I8 *testClock = getenv("GX_SKY_TEST_CLOCK");
        if (!testClockDone && s_skyeBaselineValid && s_skyeSeenOpen
            && testClock && testClock[0] && testClock[0] != '0') {
            testClockDone = 1;
            s_skyeTimeEdited = 1;
            gX_TraceLog(gX_LOG_INFO, "SKY_EDITOR: test clock");
        }
    }
    {
        //ai: exercise the real checked save adapter after the test edit; a
        //   success must clear the guard, a failure must keep it dirty.
        static gX_I1 testSaveDone = 0;
        const gX_I8 *testSave = getenv("GX_SKY_TEST_SAVE");
        gX_RendererSky *saveSky = Skye_Active();
        if (!testSaveDone && s_skyeBaselineValid && s_skyeSeenOpen
            && testSave && testSave[0] && Skye_LookDirty(saveSky)) {
            testSaveDone = 1;
            Skye_PathSave((const char *)testSave, (gX_I0 *)saveSky);
        }
    }
#endif

    //ai: availability trace (not expansion) — the check gate asserts it.
    if (!s_skyeTraced) {
        gX_TraceLog(gX_LOG_INFO, "SKY_EDITOR_UI: panel=1");
        s_skyeTraced = 1;
    }
    //opencode: lazy init/fixture scan on first draw (the exe opener cannot
    //   call into the panel).
    if (!s_skyeFilesInit) {
        s_skyeFilesInit = 1;
        Skye_RefreshFiles();
        s_skyeTimeSec = gamedata.ephemeris.timeSec;
    }

    ImGui::SetNextWindowSize(ImVec2(gX_Tools_UI_ScaleWidth(560.0f), 660), ImGuiCond_FirstUseEver);
    ImGui::SetNextWindowPos(ImVec2(60, 60), ImGuiCond_FirstUseEver);
    if (ImGui::Begin("gX Tools - Sky Editor", &open)) {
        gX_RendererSky *sky = Skye_Active();
        if (sky && (!s_skyeSeenOpen || !s_skyeBaselineValid))
            Skye_CaptureBaseline(sky);
        s_skyeSeenOpen = 1;
        if (!sky) {
            ImGui::TextUnformatted("sky module unavailable — run the --sky scene");
        } else {
#ifndef GX_LEAN_RELEASE
            gX_Tools_UI_Node uiNodes[64];
            gX_Tools_UI_Tree_Attach(uiNodes, 64);
#endif
            // ---- ephemeris clock ----
            ImGui::SeparatorText("time (ephemeris clock)");
            if (s_skyePlaying) {
                Skye_ApplyTime(s_skyeTimeSec + gX_FrameTime_Get() * (gX_F64)s_skyeSpeed);
            }
            gX_F32 tSec = (gX_F32)s_skyeTimeSec;
            ImGui::SetNextItemWidth(-(170.0f * gX_Tools_UI_Scale()));
            if (ImGui::SliderFloat("sec", &tSec, 0.0f, (gX_F32)GX_SKYE_YEAR_SEC * 2.0f, "%.0f")) {
                Skye_ApplyTime((gX_F64)tSec);
                s_skyeTimeEdited = 1;
            }
            ImGui::SameLine();
            ImGui::Text("%.1f yr", s_skyeTimeSec / GX_SKYE_YEAR_SEC);
            ImGui::SetNextItemWidth(120.0f);
            ImGui::DragFloat("speed (s/s)", &s_skyeSpeed, 10.0f, 0.0f, 7200.0f, "%.0f");
            ImGui::SameLine();
            if (ImGui::Button(s_skyePlaying ? "Pause" : "Play")) {
                s_skyePlaying = s_skyePlaying ? 0 : 1;
                Skye_Status(s_skyePlaying ? "clock running" : "clock paused");
            }
            ImGui::SameLine();
            ImGui::Text("sun elev %.2f", Skye_SunElevation());

            // ---- look parameters ----
            //ai: GX-I193 — one typed form/section layer for the look rows.
            gX_Tools_UI_SetTier(GX_TOOLS_UI_TIER_EXPERT);
            gX_F32 labelWidth = 150.0f * gX_Tools_UI_Scale();
            gX_F32 controlWidth = ImGui::GetContentRegionAvail().x
                - labelWidth - 8.0f * gX_Tools_UI_Scale();
            if (controlWidth < 80.0f) controlWidth = 80.0f;
            gX_Tools_UI_Form_Begin("sky.form", labelWidth, controlWidth);
            if (gX_Tools_UI_Section_Begin("sky.look", "sky look",
                    GX_TOOLS_UI_TIER_EXPERT, 1)) {
                gX_Tools_UI_Range densityRange = {
                    0.0f, 3.0f, 1.0f, GX_TOOLS_UI_SCALE_LINEAR,
                    GX_TOOLS_UI_RANGE_CLAMP | GX_TOOLS_UI_RANGE_TUNING
                };
                gX_Tools_UI_RowFloatRange("density", "density",
                    &sky->skyDensity, &densityRange, "%.3f",
                    "Atmospheric density");
                gX_Tools_UI_RowFloat("hue", "hue",
                    &sky->skyHue, -1.0f, 1.0f, "%.3f", 0.0f,
                    "Sky color hue shift");
                gX_Tools_UI_RowFloat("horizon_glow", "horizon glow",
                    &sky->horizonGlow, 0.0f, 3.0f, "%.3f", 1.0f,
                    "Horizon glow strength");
                gX_Tools_UI_RowFloat("contrast", "contrast",
                    &sky->skyContrast, 0.5f, 2.5f, "%.3f", 1.8f,
                    "Gradient contrast");
                gX_Tools_UI_RowFloat("altitude", "altitude (km)",
                    &sky->altitude, 0.0f, 5.0f, "%.3f", 0.0f,
                    "Observer altitude in kilometres");
                gX_Tools_UI_RowFloat("turbidity", "turbidity",
                    &sky->turbidity, 1.0f, 10.0f, "%.3f", 3.0f,
                    "Atmospheric turbidity");
                gX_Tools_UI_RowFloat("sun_disk_size", "sun disk size",
                    &sky->sunDiskSize, 100.0f, 2000.0f, "%.0f", 800.0f,
                    "Sun disk angular size");
                gX_Tools_UI_RowFloat("sun_intensity", "sun intensity",
                    &sky->sunDiskIntensity, 0.0f, 10.0f, "%.3f", 3.0f,
                    "Sun disk intensity");
                gX_Tools_UI_Section_End();
            }
            if (gX_Tools_UI_Section_Begin("sky.stars", "stars + moon",
                    GX_TOOLS_UI_TIER_EXPERT, 1)) {
                gX_Tools_UI_RowFloat("star_density", "star density",
                    &sky->starDensity, 0.0f, 3.0f, "%.3f", 1.0f,
                    "Starfield density");
                gX_Tools_UI_RowFloat("star_brightness", "star brightness",
                    &sky->starBrightness, 0.0f, 3.0f, "%.3f", 1.0f,
                    "Star brightness");
                gX_Tools_UI_RowFloat("twinkle_speed", "twinkle speed",
                    &sky->starTwinkleSpeed, 0.0f, 5.0f, "%.3f", 1.0f,
                    "Star twinkle animation speed");
                gX_Tools_UI_RowFloat("moon_size", "moon size",
                    &sky->moonSize, 100.0f, 2000.0f, "%.0f", 700.0f,
                    "Moon disk angular size");
                gX_Tools_UI_RowFloat("moon_brightness", "moon brightness",
                    &sky->moonBrightness, 0.0f, 2.0f, "%.3f", 0.5f,
                    "Moon brightness");
                gX_Tools_UI_RowBool("show_helpers",
                    "show helpers (horizon/grid/orbits)", &sky->showHelpers,
                    0, "Draw the horizon, grid and orbit helpers");
                gX_Tools_UI_Section_End();
            }
#ifndef GX_LEAN_RELEASE
            if (getenv("GX_T_UI_DIRECTION_DEMO")
                && gX_Tools_UI_Section_Begin("sky.direction",
                    "direction witness", GX_TOOLS_UI_TIER_EXPERT, 1)) {
                gX_Tools_UI_RowDirection("direction_demo", "light direction",
                    &s_uiDirectionDemo, &s_uiDirectionMode, 1,
                    (gX_F32v3){0.6f, 0.5f, 0.6f},
                    "Spherical/Cartesian direction witness");
                gX_Tools_UI_Section_End();
            }
#endif
#ifndef GX_LEAN_RELEASE
            if (getenv("GX_T_UI_LEAVES_DEMO")
                && gX_Tools_UI_Section_Begin("sky.leaves", "leaves",
                    GX_TOOLS_UI_TIER_EXPERT, 1)) {
                gX_Tools_UI_RowInt("int_demo", "quality",
                    &s_uiIntDemo, 0, 3, "%d", 1, "Integer witness");
                gX_Tools_UI_RowEnum("enum_demo", "mode",
                    &s_uiEnumDemo, s_uiEnumItems, 3, 0,
                    "Enum witness");
                gX_Tools_UI_Section_End();
            }
#endif
#ifndef GX_LEAN_RELEASE
            if (getenv("GX_T_UI_ACTION_ROW")) {
                gX_Tools_UI_Action actions[] = {
                    {"reset_density", "reset density", NULL, NULL,
                        Skye_UiResetDensity, &sky->skyDensity},
                    {"spherical", "spherical view", NULL, NULL,
                        Skye_UiResetMode, &s_uiDirectionMode}
                };
                gX_Tools_UI_ButtonRow("sky.actions", "actions", actions, 2);
            }
#endif
            gX_Tools_UI_Form_End();
#ifndef GX_LEAN_RELEASE
            if (getenv("GX_T_UI_TRACE")) {
                gX_SkyeUiTreeCounts counts = {0};
                gX_Tools_UI_Tree_Walk(Skye_UiTreeCount, &counts);
                gX_TraceLog(gX_LOG_NOTICE,
                    "UI_TREE: forms=%d sections=%d rows=%d actions=%d",
                    counts.forms, counts.sections, counts.rows,
                    counts.actions);
            }
#endif
#ifndef GX_LEAN_RELEASE
            gX_Tools_UI_Tree_Detach();
#endif

            // ---- preset files ----
            ImGui::SeparatorText("presets (" GX_SKYE_DIR ")");
            //ai: GX-I194 — shared path field/Load/Save row; Refresh stays
            //    beside the fixture list.
            (void)gX_Tools_UI_AssetPathRow("sky.preset.path", (char *)s_skyePath,
                (gX_I32)sizeof(s_skyePath), Skye_PathLoad, Skye_PathSave, NULL,
                (gX_I0 *)sky);
            gX_I32 picked = gX_Tools_UI_PresetList("SkyeFiles", 66.0f,
                "(no sky presets found)", s_skyeFiles, s_skyeFileCount);
            if (picked >= 0) {
                snprintf((char *)s_skyePath, sizeof(s_skyePath), GX_SKYE_DIR "/%s",
                    (const char *)s_skyeFiles[picked]);
                Skye_Load(sky, s_skyePath);
            }
            ImGui::SameLine();
            if (ImGui::Button("Refresh")) Skye_RefreshFiles();
        }
        ImGui::TextUnformatted((const char *)s_skyeStatus);
    }
    ImGui::End();
    if (!open) gX_Tools_RequestClose();
}

#else //!gX_ENABLE_RENDERER — no sky scene to edit (kernel profile)

extern "C" gX_I0 gX_Tools_Sky_Draw(gX_I0) { }
extern "C" gX_I1 gX_Tools_Sky_CloseGuard(gX_I0) { return 1; }

#endif
