/**********************************************************************************************
*
*   [gX: src/tools/tools.h]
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


#ifndef GX_TOOLS_H
#define GX_TOOLS_H

#include "../common/types.h"

#ifdef __cplusplus
extern "C" {
#endif

//opencode: v0.6.5 — runtime tool open/close (EXTRAS menu). CLI flags init at
//   load; these work from in-app buttons at any time.
//opencode: tool maturity metadata — the tier ships with the tool, not in a
//   separate maturity document: alpha/WIP = usable preview whose workflow may
//   be incomplete (gates may still exist), beta = workflow-complete for the
//   stated use plus gate + docs. The EXTRAS cards carry the description as
//   their tooltip.
typedef enum {
    GX_TOOL_TIER_ALPHA = 0,
    GX_TOOL_TIER_BETA  = 1
} gX_ToolTier;

typedef struct gX_ToolStatus {
    gX_I8  name[128];
    gX_I8  description[256];
    const gX_I8 *id;
    gX_ToolTier  tier;
} gX_ToolStatus;

gX_I32 gX_Tools_Status_Count(gX_I0);
const gX_ToolStatus *gX_Tools_Status_At(gX_I32 index);
const gX_I8 *gX_Tools_Status_TierLabel(gX_ToolTier tier);
//ai: X2-04 — module-dependent editor entries are visibly unavailable instead
//   of looking live and doing nothing. Index matches gX_ToolStatusTable.
gX_I1 gX_Tools_ToolAvailable(gX_I32 index);
gX_I1 gX_Tools_RuntimeActive(gX_I0);
gX_I0 gX_Tools_OpenEditor_Runtime(gX_I0);
gX_I0 gX_Tools_OpenTheme_Runtime(gX_I0);
//ai: v0.44.1 — close the theme editor and its paired Theme Lab preview.
gX_I0 tools_close_theme_runtime(gX_I0);
//ai: v0.44.1 — deterministic open/close/reopen hook for editor-system-check.
gX_I0 tools_editor_system_tick(gX_U64 frame);
gX_I0 gX_Tools_OpenThemLab_Runtime(gX_I0);
gX_I0 gX_Tools_OpenMaterials_Runtime(gX_I0);
//opencode: shader experiment gallery runtime opener.
gX_I0 gX_Tools_OpenShaderLab_Runtime(gX_I0);
gX_I0 gX_Tools_OpenGfx_Runtime(gX_I0);
//opencode: wavetable editor — synth wavetable authoring + .f32 fixtures.
gX_I0 gX_Tools_OpenWavetable_Runtime(gX_I0);
//ai: synth lab — playable demo synth with LMMS keys, tuning and patches.
gX_I0 gX_Tools_OpenSynth_Runtime(gX_I0);
//opencode: textwriter editor — line/tag/choice authoring with scene preview.
gX_I0 gX_Tools_OpenTextwriter_Runtime(gX_I0);
//ai: physics editor — sandbox/applier tuning with JSON presets.
gX_I0 gX_Tools_OpenPhysics_Runtime(gX_I0);
//opencode: camera rail editor — module-drawn (gx_shell) rail panel.
gX_I0 gX_Tools_OpenRail_Runtime(gX_I0);
//opencode: background editor — focused background authoring + presets.
gX_I0 gX_Tools_OpenBackground_Runtime(gX_I0);
//opencode: sky editor — look parameters + the ephemeris clock.
gX_I0 gX_Tools_OpenSky_Runtime(gX_I0);
//ai: scripting debugger panel opener (opt-in scripting builds).
gX_I0 gX_Tools_OpenScript_Runtime(gX_I0);
gX_I0 gX_Tools_Close_Runtime(gX_I0);
//ai: X2-01 — one editor session origin, one guarded close request and one
//    terminal completion. Replacement/workspace switches keep Close_Runtime.
gX_I0 gX_Tools_Session_Capture(gX_I0);
gX_I0 gX_Tools_Session_SceneSwitch(gX_I32 target);
gX_I0 gX_Tools_Session_End(gX_I32 editorId);
gX_I0 gX_Tools_Session_Update(gX_I0);
gX_I32 gX_Tools_ActiveEditorId(gX_I0);
gX_I1 gX_Tools_Session_Valid(gX_I0);
gX_I1 gX_Tools_EscapeAvailable(gX_I0);
gX_I1 gX_Tools_RequestClose(gX_I0);
gX_I0 gX_Tools_Close_Editor(gX_I0);
//opencode: edit lock — editor target canvas inert while edited.
gX_I0 gX_Tools_Editor_ClearEditLock(gX_I0);
gX_I0 gX_Tools_Editor_SoloRestore(gX_I0);
//opencode: window-X close writes back through these (ImGui Begin p_open).
gX_I1 *gX_Tools_RuntimeEditorFlag(gX_I0);
gX_I1 *gX_Tools_RuntimeThemeFlag(gX_I0);
gX_I1 *gX_Tools_RuntimeGfxFlag(gX_I0);
//opencode: summonable GFX side panels (host menu + capture hooks).
gX_I1 *gX_Tools_Gfx_ScenePanelFlag(gX_I0);
gX_I1 *gX_Tools_Gfx_InspectorPanelFlag(gX_I0);
gX_I1 *gX_Tools_Gfx_AssetPanelFlag(gX_I0);
gX_I1 *gX_Tools_Gfx_FooterPanelFlag(gX_I0);
//ai: renderer lab panels — Models/Sky/World/FX/Lights/Render/Water own
//   windows, a suite-persisted mask (bit index = lab panel index).
gX_U32 *gX_Tools_Gfx_LabPanelMask(gX_I0);
gX_I32 gX_Tools_Gfx_LabPanelCount(gX_I0);
const gX_I8 *gX_Tools_Gfx_LabPanelLabel(gX_I32 index);
gX_I1 *gX_Tools_RuntimeScriptFlag(gX_I0);
gX_I1 *gX_Tools_RuntimeWavetableFlag(gX_I0);
gX_I1 *gX_Tools_RuntimeSynthFlag(gX_I0);
gX_I1 *gX_Tools_RuntimeTextwriterFlag(gX_I0);
gX_I1 *gX_Tools_RuntimePhysicsFlag(gX_I0);
gX_I1 *gX_Tools_RuntimeRailFlag(gX_I0);
gX_I1 *gX_Tools_RuntimeBackgroundFlag(gX_I0);
gX_I1 *gX_Tools_RuntimeSkyFlag(gX_I0);

#ifdef __cplusplus
}
#endif

#endif
