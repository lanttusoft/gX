/**********************************************************************************************
*
*   [gX: src/settings.h]
*   gX — a game engine
*
*   Copyright (c) 2025-2026 lanttu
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


#ifndef SETTINGS_H
#define SETTINGS_H

#ifdef __cplusplus
extern "C" {
#endif
    
//modes:
//basic - basic controls, for "consoles"
//advanced - for "pcs"
//expert - fine tuning with whatever values, exposes everything
#include "common/types.h"
#include "common/config.h"
#include "common/marshal/json.h"
#include "input.h"
    
#include "main.h"

typedef enum gX_Settings_UILevel {
    GX_SETTINGS_UI_BASIC = 0,
    GX_SETTINGS_UI_ADVANCED,
    GX_SETTINGS_UI_EXPERT,
    GX_SETTINGS_UI_LEVEL_COUNT
} gX_Settings_UILevel;

//ai: per-domain detail overrides; -1 inherits the global uiLevel.
typedef enum gX_Settings_UIDomain {
    GX_SETTINGS_UI_DOMAIN_MATERIALS = 0,
    GX_SETTINGS_UI_DOMAIN_LIGHTS,
    GX_SETTINGS_UI_DOMAIN_RENDER,
    GX_SETTINGS_UI_DOMAIN_COUNT
} gX_Settings_UIDomain;

typedef enum gX_Settings_FieldType {
    GX_SETTINGS_FIELD_BOOL = 0,
    GX_SETTINGS_FIELD_I32,
    GX_SETTINGS_FIELD_U32,
    GX_SETTINGS_FIELD_F32
} gX_Settings_FieldType;

//ai: metadata for the Basic/Advanced/Expert surfaces. The expert list reads
//   values through the offset and shows the type/range/recommended value.
typedef struct gX_Settings_FieldInfo {
    const gX_I8 *key;
    const gX_I8 *label;
    gX_Settings_FieldType type;
    gX_U32 offset;
    gX_Settings_UILevel level;
    gX_F32 minimum;
    gX_F32 maximum;
    gX_F32 recommended;
    const gX_I8 *unit;
} gX_Settings_FieldInfo;


//opencode: stable persisted IDs shared by native and ImGui theme selectors.
#define GX_SETTINGS_UI_THEME_DEFAULT 0
#define GX_SETTINGS_UI_THEME_HIGH_CONTRAST 1
#define GX_SETTINGS_UI_THEME_COLOR_VISION 2
//opencode: Frutiger Aero styling for the ImGui tool suite (glossy glass).
#define GX_SETTINGS_UI_THEME_AERO 3
#define GX_SETTINGS_UI_THEME_COUNT 4
    
typedef struct gX_Settings {
    gX_I8 name[DEFAULT_NAMEBFR_SIZE];
    gX_I8 description[DEFAULT_DESCBFR_SIZE];
    
    gX_I1  fullScreen;
    
    gX_F32 masterVolume;
    //ai: mixer bus user volumes (0..1) — persisted; gX_Settings_Update
    //   pushes field changes to the audio buses the same frame, so the
    //   pause/Settings sliders are live without an Apply press. Master is
    //   the device master volume (0..2, the existing slider range).
    gX_F32 musicVolume;
    gX_F32 sfxVolume;
    gX_F32 synthVolume;
    //ai: master filter (the TPT core on the mixed output) — off by default;
    //   the pause mixer's filter controls write these and the same live sync
    //   applies them.
    gX_I1  masterFilterEnabled;
    gX_I32 masterFilterMode;      //ai: GX_AUDIO_FILTER_LP/HP/BP
    gX_F32 masterFilterCutoff;    //ai: 0..1 (Nyquist-normalized)
    gX_F32 masterFilterResonance; //ai: 0..1
    
    gX_U32 screenWidth;
    gX_U32 screenHeight;
    gX_U32 windowWidth;
    gX_U32 windowHeight;
    gX_F32 renderScale;
    //ai: virtual-screen upscale filter — 0 = sharp/nearest, 1 = soft/linear.
    gX_I32 presentFilter;
    //ai: opt-in 320x240 profile renders at 640x480 then resolves to 320x240.
    gX_I1  consoleSSAA2x;
    //ai: opt-in PRISM-1 RGB565 dither + scanline/triad output treatment.
    gX_I1  consolePRISM1;
    //ai: optional animated monochrome film grain on the 240p output.
    gX_I1  consoleGrain;
    //opencode: user scale for ImGui tool text, spacing, and hit targets.
    gX_F32 toolUiScale;
    //opencode: full Tab/arrow/Enter navigation in ImGui tools.
    gX_I1  toolKeyboardNav;
    //opencode: requested GL feature level (0 = auto/detected); applied at
    //   load because shader variants compile per level.
    gX_I32 toolGlLevel;
    //ai: Basic/Advanced/Expert presentation level (persisted).
    gX_I32 uiLevel;
    //ai: per-domain overrides; -1 inherits uiLevel. Start with materials/lights.
    gX_I32 uiLevelMaterials;
    gX_I32 uiLevelLights;
    gX_I32 uiLevelRender;
    //opencode: browse-only asset roots for the GFX asset browser (colon
    //   separated). Paths are used in place — nothing is copied into the repo.
    gX_I8 toolAssetRoots[1024];
    //opencode: persisted theme preset shared by the native UI and ImGui tools.
    gX_I32 uiThemePreset;
    gX_F32 targetFPS;
    
    gX_F32 cameraSens;
    gX_F32 cameraFov;
    gX_I1  invertY;
    gX_I1  reduceMotion;
    gX_I1  edTourSeen;
    gX_I32  resetFlag;
    gX_I32  applyFlag;
    gX_I32  saveFlag;
    gX_I1   dirtyFlag;

    //opencode: two persisted keyboard slots per standard input action.
    gX_I32  bindKeys[gX_BIND_COMMON_AMOUNT][2];
    //[ai: idea=GX-I335, reason="remember the saved persisted-field hash so direct native edits mark Settings dirty"]
    gX_U32  cleanHash;
    //opencode: settings-only sub-view state; not persisted.
    gX_I1   bindView;
    
    gX_JSON_Schema schema;
    
} gX_Settings;
    
extern gX_Settings settings;

gX_I32 gX_Settings_Init(gX_I0);
gX_I32 gX_Settings_Reset(gX_I0);
//[ai: idea=GX-I308, reason="binding-page Defaults resets keyboard slots without touching other settings"]
gX_I32 gX_Settings_ResetBindings(gX_I0);
gX_I32 gX_Settings_Load(gX_I0);
//ai: H2 — test/audit override for the persisted settings path. Unset or empty
//   uses the default resources/settings.json path.
const gX_I8 *gX_Settings_Path(gX_I0);
//ai: settings manifest for the tiered UI and the expert value list.
gX_U32 gX_Settings_FieldCount(gX_I0);
const gX_Settings_FieldInfo *gX_Settings_FieldAt(gX_U32 index);
const gX_I8 *gX_Settings_UILevelName(gX_I32 level);
//ai: per-domain effective level and name; unknown domains inherit uiLevel.
gX_I32 gX_Settings_UILevelForDomain(gX_Settings_UIDomain domain);
gX_I1 gX_Settings_UILevelAllowsDomain(gX_Settings_UIDomain domain,
    gX_Settings_UILevel level);
const gX_I8 *gX_Settings_UIDomainName(gX_I32 domain);
//ai: effective presentation level — GX_UI_LEVEL (basic|advanced|expert|0..2)
//   overrides the persisted setting for headless surfaces without rewriting it.
gX_I32 gX_Settings_UILevelParse(const gX_I8 *text);
gX_Settings_UILevel gX_Settings_UILevelEffective(gX_I0);
gX_I1 gX_Settings_UILevelOverrideActive(gX_I0);
gX_I1 gX_Settings_UILevelAllows(gX_Settings_UILevel level);
gX_I32 gX_Settings_Save(gX_I0);
gX_I32 gX_Settings_Apply(gX_I0);
//ai: re-evaluate the PRISM-1 output toggle without reloading scene targets.
gX_I0 gX_Settings_Apply_ConsolePRISM(gX_I0);
gX_I0 gX_Settings_Apply_ConsoleGrain(gX_I0);
//ai: apply the persisted virtual screen / present filter without touching
//   window, audio or camera state (unit-tested; Apply calls it).
gX_I0 gX_Settings_Apply_VirtualScreen(gX_I0);
//ai: audio-only apply — push the volume fields to the mixer buses
//   (gX_Settings_Update calls it every frame so slider edits are live; the
//   mixer tests pin it without touching theme/window state).
gX_I0 gX_Settings_Audio_Apply(gX_I0);

gX_I0 gX_Settings_Update(gX_I0);

#ifdef __cplusplus
}
#endif

#endif //SETTINGS_H
