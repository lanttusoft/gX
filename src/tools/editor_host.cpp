/**********************************************************************************************
*
*   [gX: src/tools/editor_host.cpp]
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
*
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/

//opencode: global editor host — menu-bar root, editor registry and the first
//   workspace/suite slice. The toolbar is always summonable (F9) from any
//   scene, editor or non-editor. Each suite owns a visible-editor selection
//   and an ImGui layout file (per-suite geometry). A bounded panel registry
//   owns summon/hide, saved masks and reset.
//   See docs/editors.md and docs/gfx_editor_rework.md.

extern "C" {
#include "../main.h"
#include "../gui/gui.h"
#include "../wrappers/file.h"
#include "../input.h"
#include "../common/log.h"
}

#include "imgui/imgui.h"
#include "tools_ui_scale.h"

extern "C" gX_I1 gX_Tools_Gfx_CloseGuard(gX_I0);
extern "C" gX_I1 gX_Tools_Editor_CloseGuard(gX_I0);
extern "C" gX_I1 gX_Tools_Editor_CanSave(gX_I0);
extern "C" gX_I0 gX_Tools_Editor_SaveRequest(gX_I0);
extern "C" gX_I1 gX_Tools_Editor_CanUndo(gX_I0);
extern "C" gX_I1 gX_Tools_Editor_CanRedo(gX_I0);
extern "C" gX_I0 gX_Tools_Editor_Undo(gX_I0);
extern "C" gX_I0 gX_Tools_Editor_Redo(gX_I0);
extern "C" gX_I0 gX_Tools_BugReport_OpenGlobal(gX_I0);
extern "C" gX_I1 gX_Module_ToolsAvailable(gX_I0);
extern "C" gX_I1 gX_EditorInput_ModalOwned(gX_I0);
#include "tools.h"
#include "editor/editor_closeguard.h"
#include "editor/editor_commands.h"
#include "editor/editor_notify.h"
#include "editor/editor_panels.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern "C" gX_I0 gX_EditorHost_SetOpen(gX_I1 open);
extern "C" gX_I0 gX_EditorHost_Toggle(gX_I0);

static gX_I1 s_hostOpen = 0;
static gX_I32 s_closeHostPending = 0;
static gX_I1 s_closeDecisionPending = 0;
//ai: guard labels are static literals owned by the editor; keep the pointer
//   instead of copying into a fixed buffer just to display it once.
static const gX_I8 *s_closeDecisionLabel = (const gX_I8 *)"Editor";

extern "C" gX_I0 gX_EditorHost_CloseDecision(const gX_I8 *label) {
    s_closeDecisionLabel = label ? label : (const gX_I8 *)"Editor";
    s_closeDecisionPending = 1;
#ifndef GX_LEAN_RELEASE
    gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: close decision label=%s",
        (const char *)s_closeDecisionLabel);
#endif
    //ai: a guard can veto while the host bar is hidden (F9). Reveal the
    //   decision instead of leaving an invisible veto.
    gX_EditorHost_SetOpen(1);
}
static gX_I1 s_inited = 0;
static gX_I1 s_guarded = 0;
static gX_I1 s_aboutOpen = 0;
static gX_I1 s_shortcutsOpen = 0;
static gX_I32 s_suite = 0;
static gX_I32 s_pendingSuite = -2; // -2 = none, >=0 = apply
static gX_I1 s_pendingSuiteExplicit = 0;
static gX_I32 s_pendingDelete = -1;
static gX_I1 s_saveOpen = 0;
static gX_I8 s_saveName[64] = {0};
static gX_I8 s_saveError[128] = {0};
static gX_I1 s_panelsRegistered = 0;
static gX_I1 s_layoutResetPending = 0;
static gX_I32 s_labPanelUser[GX_EDITOR_PANEL_MAX];

typedef struct HostEditor {
    const gX_I8 *label;
    const gX_I8 *tier;
    gX_I1 *(*flag)(gX_I0);
    gX_I0 (*open)(gX_I0);
    gX_I1 enabled;
} HostEditor;

static const HostEditor kEditors[] = {
    { "GUI",        "alpha/WIP", gX_Tools_RuntimeEditorFlag,     gX_Tools_OpenEditor_Runtime,     1 },
    { "Theme",      "alpha/WIP", gX_Tools_RuntimeThemeFlag,      gX_Tools_OpenTheme_Runtime,      1 },
    { "Sky",        "alpha/WIP", gX_Tools_RuntimeSkyFlag,        gX_Tools_OpenSky_Runtime,        1 },
    { "Background", "alpha/WIP", gX_Tools_RuntimeBackgroundFlag, gX_Tools_OpenBackground_Runtime, 1 },
    { "Physics",    "alpha/WIP", gX_Tools_RuntimePhysicsFlag,    gX_Tools_OpenPhysics_Runtime,    1 },
    { "Wavetable",  "alpha/WIP", gX_Tools_RuntimeWavetableFlag,  gX_Tools_OpenWavetable_Runtime,  1 },
    { "Synth",      "alpha/WIP", gX_Tools_RuntimeSynthFlag,      gX_Tools_OpenSynth_Runtime,      1 },
    { "Textwriter", "alpha/WIP", gX_Tools_RuntimeTextwriterFlag, gX_Tools_OpenTextwriter_Runtime, 1 },
    { "Rail",       "alpha/WIP", gX_Tools_RuntimeRailFlag,       gX_Tools_OpenRail_Runtime,       1 },
    { "GFX",        "beta",      gX_Tools_RuntimeGfxFlag,        gX_Tools_OpenGfx_Runtime,        1 },
    { "Script",     "alpha/WIP", gX_Tools_RuntimeScriptFlag,     gX_Tools_OpenScript_Runtime,     1 },
};

static const gX_I32 kEditorCount = (gX_I32)(sizeof(kEditors) / sizeof(kEditors[0]));
static const HostEditor *host_active_editor(void);
static const HostEditor *s_lastActive = NULL;
static gX_I1 s_activeTraced = 0;

#define HOST_SUITE_MAX 16

typedef struct HostSuite {
    gX_I8 name[64];
    gX_I32 editor; // registry index, -1 = no editor
    gX_I1 user;
    gX_U32 panelMask; // gX_EditorPanels_Mask() at save time
} HostSuite;

static HostSuite s_suites[HOST_SUITE_MAX];
static gX_I32 s_suiteCount = 0;

static const struct {
    const gX_I8 *name;
    gX_I32 editor;
    gX_I1 scenePanel;
    gX_I1 inspectorPanel;
    gX_U32 labMask;
} kBuiltinSuites[] = {
    { "Default",    -1, 1, 1, 0 },
    { "Sky",         2, 1, 1, 0 },
    { "Background",  3, 1, 1, 0 },
    { "Physics",     4, 1, 1, 0 },
    { "Audio",       5, 1, 1, 0 },
    { "Synth",       6, 1, 1, 0 },
    { "Writing",     7, 1, 1, 0 },
    { "GUI",         0, 1, 1, 0 },
    { "Theme",       1, 1, 1, 0 },
    //ai: the GFX workspace opens the Models lab; Focus keeps the stage clean.
    { "GFX",         9, 1, 1, 1 },
    { "GFX Focus",   9, 0, 1, 0 },
};
static const gX_I32 kBuiltinSuiteCount =
    (gX_I32)(sizeof(kBuiltinSuites) / sizeof(kBuiltinSuites[0]));

static const gX_I8 *host_suite_name(gX_I32 index) {
    if (index < 0 || index >= s_suiteCount) return "Default";
    return s_suites[index].name;
}

static gX_I32 host_suite_editor(gX_I32 index) {
    if (index < 0 || index >= s_suiteCount) return -1;
    return s_suites[index].editor;
}

static gX_I1 host_suite_user(gX_I32 index) {
    if (index < 0 || index >= s_suiteCount) return 0;
    return s_suites[index].user;
}

static gX_I1 host_suite_name_valid(const gX_I8 *name) {
    if (!name || !name[0]) return 0;
    gX_U32 len = (gX_U32)strlen((const char *)name);
    if (len < 1 || len >= 64) return 0;
    for (gX_U32 i = 0; i < len; i++) {
        gX_I8 c = name[i];
        gX_I1 ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
            || (c >= '0' && c <= '9') || c == '_' || c == '-';
        if (!ok) return 0;
    }
    return 1;
}

static gX_I0 host_trace(gX_I1 open) {
    gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: open=%d", (gX_I32)open);
}

static gX_I0 host_trace_active(gX_I0) {
    gX_I32 index = -1;
    for (gX_I32 i = 0; i < kEditorCount; i++) {
        if (kEditors[i].flag && *kEditors[i].flag()) { index = i; break; }
    }
    const HostEditor *active = index >= 0 ? &kEditors[index] : NULL;
    if (active == s_lastActive && s_activeTraced) return;
    s_lastActive = active;
    s_activeTraced = 1;
    gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: active=%s",
        active ? (const char *)active->label : "none");
}

static gX_I0 host_state_dir(gX_I8 *out, gX_U32 size) {
    const gX_I8 *dir = getenv("GX_EDITOR_STATE_DIR");
    if (!dir || !dir[0]) dir = gX_Directory_Working_Get();
    snprintf((char *)out, size, "%s", (const char *)dir);
}

static gX_I0 host_suite_path(gX_I32 index, gX_I8 *out, gX_U32 size) {
    gX_I8 work[1024];
    const gX_I8 *name = (index >= 0 && index < s_suiteCount)
        ? host_suite_name(index) : "Default";
    host_state_dir(work, sizeof(work));
    snprintf((char *)out, size, "%s/gx_editor_%s.ini",
        (const char *)work, (const char *)name);
}

static gX_I0 host_selection_path(gX_I8 *out, gX_U32 size) {
    gX_I8 work[1024];
    host_state_dir(work, sizeof(work));
    snprintf((char *)out, size, "%s/gx_editor_workspace.txt",
        (const char *)work);
}

static gX_I1 host_file_exists(const gX_I8 *path) {
    FILE *file = fopen((const char *)path, "rb");
    if (!file) return 0;
    fclose(file);
    return 1;
}

static gX_I1 host_bool_panel_get(gX_I0 *user) {
    if (!user) return 0;
    return *(gX_I1 *)user ? 1 : 0;
}

static gX_I0 host_bool_panel_set(gX_I0 *user, gX_I1 visible) {
    if (!user) return;
    *(gX_I1 *)user = visible ? 1 : 0;
}

static gX_I1 host_lab_panel_get(gX_I0 *user) {
    if (!user) return 0;
    gX_I32 index = *(gX_I32 *)user;
    gX_U32 *labs = gX_Tools_Gfx_LabPanelMask();
    if (!labs || index < 0 || index >= 32) return 0;
    return (*labs & (1u << index)) ? 1 : 0;
}

static gX_I0 host_lab_panel_set(gX_I0 *user, gX_I1 visible) {
    if (!user) return;
    gX_I32 index = *(gX_I32 *)user;
    gX_U32 *labs = gX_Tools_Gfx_LabPanelMask();
    if (!labs || index < 0 || index >= 32) return;
    if (visible) *labs |= 1u << index;
    else *labs &= ~(1u << index);
}

static gX_U32 host_panel_mask_valid(gX_I0) {
    gX_I32 count = gX_EditorPanels_Count();
    if (count <= 0) return 0;
    if (count >= 32) return 0xFFFFFFFFu;
    return (1u << count) - 1u;
}

static gX_U32 host_panel_mask_defaults(gX_I0) {
    gX_U32 mask = 0;
    for (gX_I32 i = 0; i < GX_EDITOR_PANEL_MAX; i++) {
        const gX_EditorPanel *panel = gX_EditorPanels_At(i);
        if (panel && panel->defaultVisible) mask |= 1u << i;
    }
    return mask;
}

static gX_U32 host_panel_mask_set(gX_U32 mask, const gX_I8 *id, gX_I1 visible) {
    gX_I32 index = gX_EditorPanels_Find(id);
    if (index < 0) return mask;
    if (visible) return mask | (1u << index);
    return mask & ~(1u << index);
}

static gX_U32 host_panel_mask_from_legacy(gX_I1 scene, gX_I1 inspector,
    gX_U32 labs) {
    gX_U32 mask = host_panel_mask_defaults();
    mask = host_panel_mask_set(mask, (const gX_I8 *)"gfx.scene", scene);
    mask = host_panel_mask_set(mask, (const gX_I8 *)"gfx.inspector", inspector);
    gX_I32 labCount = gX_Tools_Gfx_LabPanelCount();
    for (gX_I32 i = 0; i < labCount && i < 32; i++) {
        if (!(labs & (1u << i))) continue;
        gX_I8 id[32];
        snprintf((char *)id, sizeof(id), "gfx.lab.%d", (int)i);
        mask = host_panel_mask_set(mask, id, 1);
    }
    return mask;
}

static gX_I1 host_gui_close_guard(gX_I0 *user) {
    (void)user;
    return gX_Tools_Editor_CloseGuard();
}

static gX_I1 host_gfx_close_guard(gX_I0 *user) {
    (void)user;
    return gX_Tools_Gfx_CloseGuard();
}

extern "C" gX_I1 gX_Tools_Theme_CloseGuard(gX_I0);
static gX_I1 host_theme_close_guard(gX_I0 *user) {
    (void)user;
    return gX_Tools_Theme_CloseGuard();
}

extern "C" gX_I1 gX_Tools_Background_CloseGuard(gX_I0);
static gX_I1 host_background_close_guard(gX_I0 *user) {
    (void)user;
    return gX_Tools_Background_CloseGuard();
}

extern "C" gX_I1 gX_Tools_Physics_CloseGuard(gX_I0);
static gX_I1 host_physics_close_guard(gX_I0 *user) {
    (void)user;
    return gX_Tools_Physics_CloseGuard();
}

extern "C" gX_I1 gX_Tools_Textwriter_CloseGuard(gX_I0);
static gX_I1 host_textwriter_close_guard(gX_I0 *user) {
    (void)user;
    return gX_Tools_Textwriter_CloseGuard();
}

extern "C" gX_I1 gX_Tools_Sky_CloseGuard(gX_I0);
static gX_I1 host_sky_close_guard(gX_I0 *user) {
    (void)user;
    return gX_Tools_Sky_CloseGuard();
}

extern "C" gX_I1 gX_Tools_Wavetable_CloseGuard(gX_I0);
static gX_I1 host_wavetable_close_guard(gX_I0 *user) {
    (void)user;
    return gX_Tools_Wavetable_CloseGuard();
}

extern "C" gX_I1 gX_Tools_Synth_CloseGuard(gX_I0);
static gX_I1 host_synth_close_guard(gX_I0 *user) {
    (void)user;
    return gX_Tools_Synth_CloseGuard();
}

static gX_I0 host_register_panels(gX_I0) {
    if (s_panelsRegistered) return;
    s_panelsRegistered = 1;
    gX_EditorPanels_Clear();
    gX_EditorPanel core[] = {
        { "gfx.scene", "Scene panel", "panel", 1,
          host_bool_panel_get, host_bool_panel_set,
          gX_Tools_Gfx_ScenePanelFlag() },
        { "gfx.inspector", "Inspector panel", "panel", 1,
          host_bool_panel_get, host_bool_panel_set,
          gX_Tools_Gfx_InspectorPanelFlag() },
        { "gfx.asset", "Asset browser", "panel", 0,
          host_bool_panel_get, host_bool_panel_set,
          gX_Tools_Gfx_AssetPanelFlag() },
        { "gfx.footer", "Shortcut footer", "panel", 1,
          host_bool_panel_get, host_bool_panel_set,
          gX_Tools_Gfx_FooterPanelFlag() },
    };
    for (gX_U32 i = 0; i < sizeof(core) / sizeof(core[0]); i++)
        gX_EditorPanels_Register(&core[i]);
    gX_I32 labCount = gX_Tools_Gfx_LabPanelCount();
    if (labCount > GX_EDITOR_PANEL_MAX - 4) labCount = GX_EDITOR_PANEL_MAX - 4;
    for (gX_I32 i = 0; i < labCount; i++) {
        gX_I8 id[32];
        snprintf((char *)id, sizeof(id), "gfx.lab.%d", (int)i);
        s_labPanelUser[i] = i;
        gX_EditorPanel panel = {
            id, gX_Tools_Gfx_LabPanelLabel(i), "renderer", 0,
            host_lab_panel_get, host_lab_panel_set, &s_labPanelUser[i]
        };
        gX_EditorPanels_Register(&panel);
    }
    gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: panels count=%d mask=0x%08x",
        gX_EditorPanels_Count(), gX_EditorPanels_Mask());
}

static gX_I0 host_suites_file_path(gX_I8 *out, gX_U32 size) {
    gX_I8 work[1024];
    host_state_dir(work, sizeof(work));
    snprintf((char *)out, size, "%s/gx_editor_suites.txt", (const char *)work);
}

static gX_I0 host_suites_persist(gX_I0) {
    if (s_guarded) return;
    gX_I8 path[512];
    host_suites_file_path(path, sizeof(path));
    FILE *file = fopen((const char *)path, "wb");
    if (!file) return;
    for (gX_I32 i = 0; i < s_suiteCount; i++) {
        if (!s_suites[i].user) continue;
        fprintf(file, "#v2|%s|%d|%u\n", (const char *)s_suites[i].name,
            s_suites[i].editor, (unsigned)s_suites[i].panelMask);
    }
    fclose(file);
}

static gX_U32 host_lab_mask_all(gX_I0) {
    gX_I32 count = gX_Tools_Gfx_LabPanelCount();
    if (count <= 0) return 0;
    if (count >= 32) return 0xFFFFFFFFu;
    return (1u << count) - 1u;
}

static gX_I1 host_suite_name_used(const gX_I8 *name) {
    for (gX_I32 i = 0; i < s_suiteCount; i++) {
        if (strcmp((const char *)name, (const char *)s_suites[i].name) == 0)
            return 1;
    }
    return 0;
}

static gX_I0 host_suites_init(gX_I0) {
    s_suiteCount = 0;
    for (gX_I32 i = 0; i < kBuiltinSuiteCount; i++) {
        snprintf((char *)s_suites[s_suiteCount].name,
            sizeof(s_suites[s_suiteCount].name), "%s",
            (const char *)kBuiltinSuites[i].name);
        s_suites[s_suiteCount].editor = kBuiltinSuites[i].editor;
        s_suites[s_suiteCount].user = 0;
        s_suites[s_suiteCount].panelMask = host_panel_mask_from_legacy(
            kBuiltinSuites[i].scenePanel, kBuiltinSuites[i].inspectorPanel,
            kBuiltinSuites[i].labMask);
        s_suiteCount++;
    }
    if (s_guarded) return;
    gX_I8 path[512];
    host_suites_file_path(path, sizeof(path));
    FILE *file = fopen((const char *)path, "rb");
    if (!file) return;
    gX_I8 line[160];
    while (fgets((char *)line, sizeof(line), file) && s_suiteCount < HOST_SUITE_MAX) {
        for (gX_U32 i = 0; i < sizeof(line); i++) {
            if (line[i] == '\n' || line[i] == '\r') { line[i] = '\0'; break; }
        }
        gX_I1 v2 = strncmp((char *)line, "#v2|", 4) == 0;
        char *name = v2 ? (char *)line + 4 : (char *)line;
        char *bar = strchr(name, '|');
        if (!bar) continue;
        *bar = '\0';
        char *cursor = bar + 1;
        char *bar2 = strchr(cursor, '|');
        if (bar2) *bar2 = '\0';
        gX_I32 editor = atoi(cursor);
        gX_U32 mask = 0;
        if (v2) {
            if (!bar2) continue;
            mask = (gX_U32)strtoul(bar2 + 1, NULL, 10)
                & host_panel_mask_valid();
        } else {
            gX_I32 scene = 1, inspector = 1;
            gX_U32 labs = 0;
            if (bar2) {
                char *bar3 = strchr(bar2 + 1, '|');
                if (bar3) *bar3 = '\0';
                scene = atoi(bar2 + 1);
                if (bar3) {
                    char *bar4 = strchr(bar3 + 1, '|');
                    if (bar4) *bar4 = '\0';
                    inspector = atoi(bar3 + 1);
                    if (bar4) labs = (gX_U32)strtoul(bar4 + 1, NULL, 10);
                }
                scene = scene ? 1 : 0;
                inspector = inspector ? 1 : 0;
            }
            mask = host_panel_mask_from_legacy((gX_I1)scene,
                (gX_I1)inspector, labs & host_lab_mask_all());
        }
        if (editor < -1 || editor >= kEditorCount) continue;
        if (!host_suite_name_valid(name)) continue;
        if (host_suite_name_used(name)) continue;
        snprintf((char *)s_suites[s_suiteCount].name,
            sizeof(s_suites[s_suiteCount].name), "%.63s", name);
        s_suites[s_suiteCount].editor = editor;
        s_suites[s_suiteCount].user = 1;
        s_suites[s_suiteCount].panelMask = mask;
        s_suiteCount++;
    }
    fclose(file);
}

//ai: GX-I178 — skip unchanged layout writes; the 60-frame save cadence is
//    only a safety net, not a reason to rewrite the same ini forever.
static gX_U64 host_hash_bytes(const char *data, size_t size) {
    gX_U64 hash = 1469598103934665603ULL;
    for (size_t i = 0; i < size; i++) {
        hash ^= (gX_U8)data[i];
        hash *= 1099511628211ULL;
    }
    return hash;
}

static gX_I1 host_layout_matches(const char *path, gX_U64 expected) {
    FILE *file = fopen(path, "rb");
    char buffer[4096];
    size_t count;
    gX_U64 hash = 1469598103934665603ULL;
    gX_I1 equal;
    if (!file) return 0;
    while ((count = fread(buffer, 1, sizeof(buffer), file)) > 0) {
        for (size_t i = 0; i < count; i++) {
            hash ^= (gX_U8)buffer[i];
            hash *= 1099511628211ULL;
        }
    }
    equal = !ferror(file) && hash == expected;
    fclose(file);
    return equal;
}

static gX_I0 host_save_layout(gX_I0) {
    if (s_guarded || s_suite < 0 || s_suite >= s_suiteCount) return;
    if (!ImGui::GetCurrentContext()) return;
    gX_I8 path[512];
    host_suite_path(s_suite, path, sizeof(path));
    size_t size = 0;
    const char *data = ImGui::SaveIniSettingsToMemory(&size);
    if (!data || size == 0) return;
    gX_U64 hash = host_hash_bytes(data, size);
    if (host_layout_matches((const char *)path, hash)) return;
    ImGui::SaveIniSettingsToDisk((const char *)path);
}

static gX_I0 host_load_layout(gX_I32 index) {
    if (s_guarded || index < 0 || index >= s_suiteCount) return;
    if (!ImGui::GetCurrentContext()) return;
    gX_I8 path[512];
    host_suite_path(index, path, sizeof(path));
    if (host_file_exists(path))
        ImGui::LoadIniSettingsFromDisk((const char *)path);
}

static gX_I0 host_save_selection(gX_I0) {
    if (s_guarded || s_suite < 0 || s_suite >= s_suiteCount) return;
    gX_I8 path[512];
    host_selection_path(path, sizeof(path));
    FILE *file = fopen((const char *)path, "wb");
    if (!file) return;
    fprintf(file, "%s\n", (const char *)host_suite_name(s_suite));
    fclose(file);
}

static gX_I32 host_read_selection(gX_I0) {
    if (s_guarded) return -1;
    gX_I8 path[512];
    host_selection_path(path, sizeof(path));
    FILE *file = fopen((const char *)path, "rb");
    if (!file) return -1;
    gX_I8 line[64] = {0};
    if (!fgets((char *)line, sizeof(line), file)) {
        fclose(file);
        return -1;
    }
    fclose(file);
    for (gX_U32 i = 0; i < sizeof(line); i++) {
        if (line[i] == '\n' || line[i] == '\r') { line[i] = '\0'; break; }
    }
    for (gX_I32 i = 0; i < s_suiteCount; i++) {
        if (strcmp((const char *)line, (const char *)host_suite_name(i)) == 0)
            return i;
    }
    return -1;
}

static gX_I1 host_editor_available(const HostEditor *editor) {
    if (!editor || !editor->enabled) return 0;
    if ((strcmp((const char *)editor->label, "Rail") == 0)
        || (strcmp((const char *)editor->label, "Script") == 0))
        return gX_Module_ToolsAvailable();
    return 1;
}

static gX_I0 host_open_editor(gX_I32 index) {
    if (index < 0 || index >= kEditorCount) return;
    const HostEditor *editor = &kEditors[index];
    if (!host_editor_available(editor) || !editor->open) return;
    editor->open();
    gX_EditorHost_SetOpen(1);
    host_trace_active();
}

static gX_I1 host_close_editor(void) {
    //ai: a workspace switch closes the active tool, not the host toolbar;
    //   restore the host when this close came from the host itself. A dirty
    //   GFX preset vetoes every user-facing switch, not just the menu close.
    if (!gX_EditorCloseGuard_CanClose()) return 0;
    gX_I1 hostWasOpen = s_hostOpen;
    gX_Tools_Close_Runtime();
    if (hostWasOpen) gX_EditorHost_SetOpen(1);
    host_trace_active();
    return 1;
}

//[ai: idea=GX-I297, reason="a switch to an empty workspace ends the captured editor session"]
static gX_I1 host_close_editor_terminal(void) {
    if (!gX_EditorCloseGuard_CanClose()) return 0;
    gX_I1 hostWasOpen = s_hostOpen;
    if (gX_Tools_RuntimeActive()) gX_Tools_Close_Editor();
    if (hostWasOpen) gX_EditorHost_SetOpen(1);
    host_trace_active();
    return 1;
}

static gX_I0 host_close_editor_and_bar(void) {
    //ai: keep the host alive until the invoking menu finishes its click and
    //   closes; hiding it immediately orphaned the popup and captured every
    //   native GUI click. A dirty GFX preset vetoes the close and opens its
    //   Save/Discard/Cancel prompt instead.
    if (!gX_EditorCloseGuard_CanClose()) return;
    gX_Tools_Close_Editor();
    gX_EditorHost_SetOpen(1);
    s_closeHostPending = 20;
    host_trace_active();
}

static gX_I0 host_save_user_suite(const gX_I8 *name) {
    if (s_guarded) {
        snprintf((char *)s_saveError, sizeof(s_saveError),
            "read-only run (GX_NO_SETTINGS_SAVE)");
        return;
    }
    if (!host_suite_name_valid(name)) {
        snprintf((char *)s_saveError, sizeof(s_saveError),
            "use letters, digits, _ or -");
        return;
    }
    gX_I32 found = -1;
    for (gX_I32 i = 0; i < s_suiteCount; i++) {
        if (strcmp((const char *)name, (const char *)s_suites[i].name) != 0)
            continue;
        if (!s_suites[i].user) {
            snprintf((char *)s_saveError, sizeof(s_saveError),
                "a built-in workspace already uses that name");
            return;
        }
        found = i;
        break;
    }
    gX_I32 editor = -1;
    for (gX_I32 i = 0; i < kEditorCount; i++) {
        if (kEditors[i].flag && *kEditors[i].flag()) { editor = i; break; }
    }
    if (editor < 0) {
        snprintf((char *)s_saveError, sizeof(s_saveError),
            "open an editor first");
        return;
    }
    if (!host_editor_available(&kEditors[editor])) {
        snprintf((char *)s_saveError, sizeof(s_saveError),
            "that editor is unavailable in this build");
        return;
    }
    if (found < 0) {
        if (s_suiteCount >= HOST_SUITE_MAX) {
            snprintf((char *)s_saveError, sizeof(s_saveError),
                "workspace limit reached");
            return;
        }
        found = s_suiteCount++;
        snprintf((char *)s_suites[found].name,
            sizeof(s_suites[found].name), "%s", (const char *)name);
        s_suites[found].user = 1;
    }
    s_suites[found].editor = editor;
    s_suites[found].panelMask = 0;
    if (strcmp((const char *)kEditors[editor].label, "GFX") == 0)
        s_suites[found].panelMask = gX_EditorPanels_Mask()
            & host_panel_mask_valid();
    gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: panels saved=%s mask=0x%08x",
        (const char *)name, s_suites[found].panelMask);
    host_suites_persist();
    s_suite = found;
    host_save_selection();
    s_saveOpen = 0;
    s_saveError[0] = '\0';
    gX_EditorNotify_Post((const gX_I8 *)"Workspace saved", 1, 90);
    gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: suite saved=%s", (const char *)name);
}

static gX_I0 host_delete_suite(gX_I32 index) {
    if (!host_suite_user(index)) return;
    gX_I8 name[64];
    snprintf((char *)name, sizeof(name), "%s", (const char *)host_suite_name(index));
    if (s_suite == index) {
        if (!host_close_editor_terminal()) {
            gX_TraceLog(gX_LOG_WARNING,
                "EDITOR_HOST: suite delete blocked=dirty");
            gX_EditorNotify_Post(
                (const gX_I8 *)"Workspace blocked: save or discard first",
                0, 150);
            s_pendingDelete = -1;
            return;
        }
        s_suite = 0;
    } else if (s_suite > index) {
        s_suite--;
    }
    if (!s_guarded) {
        gX_I8 path[512];
        host_suite_path(index, path, sizeof(path));
        remove((const char *)path);
    }
    for (gX_I32 i = index; i < s_suiteCount - 1; i++)
        s_suites[i] = s_suites[i + 1];
    s_suiteCount--;
    s_pendingDelete = -1;
    host_suites_persist();
    host_save_selection();
    gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: suite deleted=%s", (const char *)name);
}

static gX_I0 host_apply_suite(gX_I32 index) {
    if (index < 0 || index >= s_suiteCount) return;
    gX_I32 editorIndex = host_suite_editor(index);
    if (editorIndex >= 0 && !host_editor_available(&kEditors[editorIndex])) {
        gX_EditorNotify_Post(
            (const gX_I8 *)"Workspace needs the gx_shell module", 0, 150);
        gX_TraceLog(gX_LOG_WARNING,
            "EDITOR_HOST: workspace unavailable editor=%s",
            (const char *)kEditors[editorIndex].label);
        return;
    }
    host_save_layout();
    gX_I1 closeOK = editorIndex >= 0 ? host_close_editor()
        : host_close_editor_terminal();
    if (!closeOK) {
        gX_TraceLog(gX_LOG_WARNING, "EDITOR_HOST: workspace blocked=dirty");
        gX_EditorNotify_Post(
            (const gX_I8 *)"Workspace blocked: save or discard first",
            0, 150);
        return;
    }
    s_suite = index;
    gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: workspace=%s",
        (const char *)host_suite_name(index));
    if (editorIndex >= 0) host_open_editor(editorIndex);
    if (editorIndex >= 0
        && strcmp((const char *)kEditors[editorIndex].label, "GFX") == 0) {
        gX_EditorPanels_ApplyMask(s_suites[index].panelMask
            & host_panel_mask_valid());
    }
    gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: panels workspace=%s mask=0x%08x",
        (const char *)host_suite_name(index), gX_EditorPanels_Mask());
    host_load_layout(index);
    host_save_selection();
}

static gX_I0 host_reset_layout(gX_I0) {
    if (s_suite < 0 || s_suite >= s_suiteCount) return;
    gX_I8 path[512];
    host_suite_path(s_suite, path, sizeof(path));
    if (!s_guarded) {
        if (remove((const char *)path) == 0) {
            gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: layout cleared=%s",
                (const char *)host_suite_name(s_suite));
        }
    }
    gX_I32 editorIndex = host_suite_editor(s_suite);
    if (editorIndex >= 0
        && strcmp((const char *)kEditors[editorIndex].label, "GFX") == 0) {
        gX_EditorPanels_ApplyMask(s_suites[s_suite].panelMask
            & host_panel_mask_valid());
    }
    s_layoutResetPending = 1;
    gX_EditorNotify_Post((const gX_I8 *)"Layout reset", 1, 90);
    gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: layout reset=%s mask=0x%08x",
        (const char *)host_suite_name(s_suite), gX_EditorPanels_Mask());
}

static gX_I1 host_cmd_reset_enabled(gX_I0 *user) {
    (void)user;
    return host_active_editor() ? 1 : 0;
}

static gX_I0 host_cmd_reset(gX_I0 *user) {
    (void)user;
    host_reset_layout();
}

static gX_I0 host_toggle_panel_list(const gX_I8 *list) {
    if (!list || !list[0]) return;
    const gX_I8 *cursor = list;
    while (*cursor) {
        const gX_I8 *comma = strchr((const char *)cursor, ',');
        gX_U32 len = comma ? (gX_U32)(comma - cursor)
            : (gX_U32)strlen((const char *)cursor);
        if (len >= GX_EDITOR_PANEL_ID) len = GX_EDITOR_PANEL_ID - 1;
        gX_I8 id[GX_EDITOR_PANEL_ID];
        memcpy(id, cursor, len);
        id[len] = '\0';
        gX_I32 index = gX_EditorPanels_Find(id);
        if (index < 0) {
            gX_TraceLog(gX_LOG_WARNING, "EDITOR_HOST: unknown panel '%s'", id);
        } else {
            gX_EditorPanels_Toggle(index);
            const gX_EditorPanel *panel = gX_EditorPanels_At(index);
            gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: panel id=%s visible=%d",
                panel ? (const char *)panel->id : (const char *)id,
                (gX_I32)gX_EditorPanels_Visible(index));
        }
        if (!comma) break;
        cursor = comma + 1;
    }
}

static gX_I0 host_cmd_toggle(gX_I0 *user) {
    (void)user;
    gX_EditorHost_Toggle();
}

static gX_I0 host_cmd_report(gX_I0 *user) {
    (void)user;
    gX_Tools_BugReport_OpenGlobal();
}

static gX_I1 host_gui_can_save(gX_I0 *user) {
    (void)user;
    return gX_Tools_Editor_CanSave();
}

static gX_I1 host_gui_can_undo(gX_I0 *user) {
    (void)user;
    return gX_Tools_Editor_CanUndo();
}

static gX_I1 host_gui_can_redo(gX_I0 *user) {
    (void)user;
    return gX_Tools_Editor_CanRedo();
}

static gX_I0 host_cmd_save(gX_I0 *user) {
    (void)user;
    gX_Tools_Editor_SaveRequest();
}

static gX_I0 host_cmd_undo(gX_I0 *user) {
    (void)user;
    gX_Tools_Editor_Undo();
}

static gX_I0 host_cmd_redo(gX_I0 *user) {
    (void)user;
    gX_Tools_Editor_Redo();
}

static gX_I1 host_sequence_command_safe(const gX_I8 *id) {
    if (!id) return 0;
    return strcmp((const char *)id, "editor.save") == 0
        || strcmp((const char *)id, "editor.undo") == 0
        || strcmp((const char *)id, "editor.redo") == 0
        || strcmp((const char *)id, "editor.layout.reset") == 0;
}

static gX_I0 host_cmd_open_gui(gX_I0 *user) {
    (void)user;
    host_open_editor(0);
}

static gX_I0 host_cmd_open_gfx(gX_I0 *user) {
    (void)user;
    host_open_editor(9);
}

static gX_I0 host_cmd_open_theme(gX_I0 *user) {
    (void)user;
    host_open_editor(1);
}

static gX_I0 host_cmd_open_themlab(gX_I0 *user) {
    (void)user;
    gX_Tools_OpenThemLab_Runtime();
}

static gX_I0 host_register_commands(gX_I0) {
    static gX_I1 registered = 0;
    if (registered) return;
    registered = 1;
    gX_EditorCommand commands[] = {
        { "editor.host.toggle", "Toggle editor toolbar", "F9",
          NULL, host_cmd_toggle, NULL },
        { "editor.report", "Report bug (offline)", "Shift+F10",
          NULL, host_cmd_report, NULL },
        { "editor.open.gui", "Open GUI editor", NULL,
          NULL, host_cmd_open_gui, NULL },
        { "editor.open.gfx", "Open GFX editor", NULL,
          NULL, host_cmd_open_gfx, NULL },
        { "editor.open.theme", "Open theme editor", NULL,
          NULL, host_cmd_open_theme, NULL },
        { "editor.open.themlab", "Open Theme Lab", NULL,
          NULL, host_cmd_open_themlab, NULL },
        { "editor.save", "Save active document", "Ctrl+S",
          host_gui_can_save, host_cmd_save, NULL },
        { "editor.undo", "Undo", "Ctrl+Z",
          host_gui_can_undo, host_cmd_undo, NULL },
        { "editor.redo", "Redo", "Ctrl+Y",
          host_gui_can_redo, host_cmd_redo, NULL },
        { "editor.layout.reset", "Reset panel layout", NULL,
          host_cmd_reset_enabled, host_cmd_reset, NULL },
    };
    for (gX_U32 i = 0; i < sizeof(commands) / sizeof(commands[0]); i++)
        gX_EditorCommands_Register(&commands[i]);
}

static gX_I0 host_init_env(gX_I0) {
    if (s_inited) return;
    s_inited = 1;
    host_register_panels();
    gX_EditorCloseGuard_Register((const gX_I8 *)"gui.document",
        host_gui_close_guard, NULL);
    gX_EditorCloseGuard_Register((const gX_I8 *)"gfx.preset",
        host_gfx_close_guard, NULL);
    gX_EditorCloseGuard_Register((const gX_I8 *)"theme.preset",
        host_theme_close_guard, NULL);
    gX_EditorCloseGuard_Register((const gX_I8 *)"bg.preset",
        host_background_close_guard, NULL);
    gX_EditorCloseGuard_Register((const gX_I8 *)"physics.tuning",
        host_physics_close_guard, NULL);
    gX_EditorCloseGuard_Register((const gX_I8 *)"textwriter.doc",
        host_textwriter_close_guard, NULL);
    gX_EditorCloseGuard_Register((const gX_I8 *)"sky.preset",
        host_sky_close_guard, NULL);
    gX_EditorCloseGuard_Register((const gX_I8 *)"wavetable.slot",
        host_wavetable_close_guard, NULL);
    gX_EditorCloseGuard_Register((const gX_I8 *)"synth.patch",
        host_synth_close_guard, NULL);
    host_register_commands();
    const gX_I8 *guard = getenv("GX_NO_SETTINGS_SAVE");
    s_guarded = (guard && guard[0] && guard[0] != '0') ? 1 : 0;
    host_suites_init();

    gX_I32 selected = host_read_selection();
    gX_I1 suiteExplicit = 0;
    const gX_I8 *suiteEnv = getenv("GX_EDITOR_WORKSPACE");
    if (suiteEnv && suiteEnv[0]) {
        suiteExplicit = 1;
        selected = -1;
        for (gX_I32 i = 0; i < s_suiteCount; i++) {
            if (strcmp((const char *)suiteEnv, (const char *)host_suite_name(i)) == 0) {
                selected = i;
                break;
            }
        }
        if (selected < 0) {
            gX_TraceLog(gX_LOG_WARNING,
                "EDITOR_HOST: unknown workspace '%s'", (const char *)suiteEnv);
        }
    }
    const gX_I8 *openEnv = getenv("GX_EDITOR_HOST");
    gX_I1 hostOpenEnv = (openEnv && openEnv[0] && openEnv[0] != '0') ? 1 : 0;
    s_suite = 0;
    //[ai: idea=GX-I297, reason="F9 on the title summons the toolbar without reopening a remembered editor"]
    s_pendingSuite = (selected >= 0 && (suiteExplicit || hostOpenEnv))
        ? selected : -2;
    s_pendingSuiteExplicit = (suiteExplicit && selected >= 0) ? 1 : 0;
    if (selected >= 0 && s_pendingSuite == -2) {
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_HOST: remembered workspace=%s idle",
            (const char *)host_suite_name(selected));
    }
    if (hostOpenEnv) {
        s_hostOpen = 1;
        host_trace(1);
    }
    if (s_hostOpen && s_suite == 0 && selected < 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: workspace=Default");
}

//[ai: idea=GX-I297, reason="explicit editor requests consume remembered startup state"]
extern "C" gX_I0 gX_EditorHost_NoteEditorRequest(gX_I0) {
    host_init_env();
    if (s_pendingSuite != -2 && !s_pendingSuiteExplicit) {
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_HOST: remembered workspace cancelled by editor request");
        s_pendingSuite = -2;
    }
}

extern "C" gX_I0 gX_EditorHost_SetOpen(gX_I1 open) {
    host_init_env();
    open = open ? 1 : 0;
    if (s_hostOpen == open) return;
    if (!open) {
        host_save_layout();
        host_save_selection();
        gX_Cursor_Pop("editor-host");
    }
    s_hostOpen = open;
    host_trace(open);
}

extern "C" gX_I0 gX_EditorHost_Toggle(gX_I0) {
    host_init_env();
    if (!s_hostOpen) {
        gX_EditorHost_SetOpen(1);
        return;
    }
    //[ai: idea=GX-I297, reason="F9 leaving closes the active editor through its guard instead of hiding chrome"]
    if (!gX_EditorCloseGuard_CanClose()) {
        gX_EditorHost_SetOpen(1);
        return;
    }
    if (gX_Tools_RuntimeActive()) gX_Tools_Close_Editor();
    gX_EditorHost_SetOpen(0);
}

extern "C" gX_I1 gX_EditorHost_IsOpen(gX_I0) {
    host_init_env();
    return s_hostOpen;
}

extern "C" gX_I1 gX_EditorHost_Active(gX_I0) {
    host_init_env();
    return host_active_editor() ? 1 : 0;
}

//[ai: idea=GX-I339] read-only probes must not initialize the editor host.
extern "C" gX_I1 gX_EditorHost_IsOpenState(gX_I0) {
    return s_hostOpen;
}

extern "C" gX_I1 gX_EditorHost_ActiveState(gX_I0) {
    return host_active_editor() ? 1 : 0;
}

extern "C" gX_I0 gX_EditorHost_EnsureCommands(gX_I0) {
    host_init_env();
}

extern "C" gX_I0 gX_EditorHost_Update(gX_I0) {
    host_init_env();
    gX_EditorNotify_Tick();
    if (s_layoutResetPending && ImGui::GetCurrentContext()) {
        s_layoutResetPending = 0;
        ImGui::LoadIniSettingsFromMemory("");
        gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: layout geometry reset");
    }
    if (!s_hostOpen) return;
    gX_Cursor_Push(GX_CURSOR_STATE_UI, "editor-host", 30);
    if (!ImGui::GetCurrentContext()) gX_GUI_Load_ImGui();
    if (s_pendingDelete >= 0) host_delete_suite(s_pendingDelete);
    if (s_pendingSuite != -2) {
        gX_I32 pending = s_pendingSuite;
        s_pendingSuite = -2;
        s_pendingSuiteExplicit = 0;
        if (pending >= 0) host_apply_suite(pending);
    }
#ifndef GX_LEAN_RELEASE
    //ai: headless editor-host hooks are display-test drivers, not release
    //   behavior; keeping them out of Lean preserves the payload budget.
    {
        static gX_I1 notifyEnvDone = 0;
        if (!notifyEnvDone && maindata.frameCount >= 5) {
            const gX_I8 *notify = getenv("GX_EDITOR_NOTIFY");
            notifyEnvDone = 1;
            if (notify && notify[0] && notify[0] != '0')
                gX_EditorNotify_Post(
                    (const gX_I8 *)"Notification test", 1, 120);
        }
    }
    {
        static gX_I1 closeEnvDone = 0;
        if (!closeEnvDone && maindata.frameCount >= 50) {
            const gX_I8 *closeEnv = getenv("GX_EDITOR_CLOSE");
            closeEnvDone = 1;
            if (closeEnv && closeEnv[0] && closeEnv[0] != '0')
                host_close_editor_and_bar();
        }
    }
    {
        //ai: headless workspace switch, used to prove the dirty close guard
        //   covers suite changes as well as menu closes.
        static gX_I1 switchEnvDone = 0;
        if (!switchEnvDone && host_active_editor()
            && maindata.frameCount >= 5) {
            const gX_I8 *target = getenv("GX_EDITOR_SUITE_SWITCH");
            switchEnvDone = 1;
            if (target && target[0]) {
                gX_I1 found = 0;
                for (gX_I32 i = 0; i < s_suiteCount; i++) {
                    if (strcmp((const char *)target,
                            (const char *)host_suite_name(i)) == 0) {
                        s_pendingSuite = i;
                        found = 1;
                        break;
                    }
                }
                if (!found)
                    gX_TraceLog(gX_LOG_WARNING,
                        "EDITOR_HOST: unknown workspace '%s'", (const char *)target);
            }
        }
    }
    {
        //[ai: idea=GX-I297, reason="headless route hooks exercise guarded editor switches and command dispatch"]
        static gX_I1 switchEditorEnvDone = 0;
        static gX_I1 switchCommandEnvDone = 0;
        if (!switchEditorEnvDone && host_active_editor()
            && maindata.frameCount >= 5) {
            const gX_I8 *target = getenv("GX_EDITOR_SWITCH_EDITOR");
            if (target && target[0]) {
                switchEditorEnvDone = 1;
                gX_I1 found = 0;
                for (gX_I32 i = 0; i < kEditorCount; i++) {
                    if (strcmp((const char *)target,
                            (const char *)kEditors[i].label) == 0) {
                        host_open_editor(i);
                        found = 1;
                        break;
                    }
                }
                if (!found)
                    gX_TraceLog(gX_LOG_WARNING,
                        "EDITOR_HOST: unknown switch editor '%s'", (const char *)target);
            }
        }
        if (!switchCommandEnvDone && host_active_editor()
            && maindata.frameCount >= 5) {
            const gX_I8 *target = getenv("GX_EDITOR_SWITCH_COMMAND");
            if (target && target[0]) {
                switchCommandEnvDone = 1;
                if (!gX_EditorCommands_Run(target))
                    gX_TraceLog(gX_LOG_WARNING,
                        "EDITOR_HOST: switch command failed '%s'", (const char *)target);
            }
        }
        //[ai: idea=GX-I299, reason="headless frame-scheduled command dispatch for editor adapter tests"]
        {
            const gX_I8 *sequence = getenv("GX_EDITOR_COMMAND_SEQUENCE");
            if (sequence && sequence[0]) {
                gX_I8 buffer[512];
                snprintf((char *)buffer, sizeof(buffer), "%s",
                    (const char *)sequence);
                char *save = NULL;
                for (char *token = strtok_r((char *)buffer, ";", &save);
                     token; token = strtok_r(NULL, ";", &save)) {
                    char *colon = strchr(token, ':');
                    if (!colon) continue;
                    *colon = '\0';
                    gX_U64 targetFrame = (gX_U64)strtoull(token, NULL, 10);
                    if (targetFrame != maindata.frameCount) continue;
                    const gX_I8 *command = (const gX_I8 *)(colon + 1);
                    if (!host_sequence_command_safe(command)) {
                        gX_TraceLog(gX_LOG_WARNING,
                            "EDITOR_HOST: command skipped frame=%llu id=%s",
                            (unsigned long long)targetFrame, command);
                        continue;
                    }
                    gX_I1 ran = gX_EditorCommands_Run(command);
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR_HOST: command frame=%llu id=%s ok=%d",
                        (unsigned long long)targetFrame, command, (gX_I32)ran);
                }
            }
        }
    }
    {
        //ai: headless panel controls run after the pending workspace applies,
        //   so a capture can save or reset the exact visibility it tests.
        static gX_I1 panelEnvDone = 0;
        if (!panelEnvDone && host_active_editor()) {
            panelEnvDone = 1;
            const gX_I8 *toggle = getenv("GX_EDITOR_PANEL_TOGGLE");
            if (toggle && toggle[0]) host_toggle_panel_list(toggle);
            const gX_I8 *reset = getenv("GX_EDITOR_LAYOUT_RESET");
            if (reset && reset[0] && reset[0] != '0') host_reset_layout();
        }
    }
    {
        //opencode: capture/test hook — save the active editor as a user suite.
        static gX_I1 saveEnvDone = 0;
        if (!saveEnvDone) {
            const gX_I8 *saveEnv = getenv("GX_EDITOR_SUITE_SAVE");
            if (!saveEnv || !saveEnv[0]) saveEnvDone = 1;
            else if (!s_guarded && host_active_editor()) {
                saveEnvDone = 1;
                host_save_user_suite(saveEnv);
            }
        }
    }
#endif
    if (!s_guarded && s_suite >= 0 && ImGui::GetCurrentContext()) {
        ImGuiIO &io = ImGui::GetIO();
        static gX_U64 lastSaveFrame = 0;
        gX_U64 frame = maindata.frameCount;
        if (io.WantSaveIniSettings || frame - lastSaveFrame >= 60) {
            host_save_layout();
            io.WantSaveIniSettings = false;
            lastSaveFrame = frame;
        }
    }
}

static gX_I0 host_panel_menu_item(gX_I32 index) {
    const gX_EditorPanel *panel = gX_EditorPanels_At(index);
    if (!panel) return;
    gX_I1 visible = gX_EditorPanels_Visible(index);
    if (ImGui::MenuItem((const char *)panel->label, NULL, &visible)) {
        gX_EditorPanels_SetVisible(index, visible ? 1 : 0);
        gX_TraceLog(gX_LOG_INFO, "EDITOR_HOST: panel id=%s visible=%d",
            (const char *)panel->id, (gX_I32)visible);
    }
}

static gX_I0 host_editor_menu(const HostEditor *editor, gX_I1 enabled) {
    if (!ImGui::BeginMenu(editor->label, enabled)) return;
    if (ImGui::MenuItem("Close")) {
        host_close_editor_and_bar();
    }
    if (strcmp((const char *)editor->label, "GFX") == 0) {
        ImGui::Separator();
        gX_I32 count = gX_EditorPanels_Count();
        for (gX_I32 i = 0; i < count; i++) {
            const gX_EditorPanel *panel = gX_EditorPanels_At(i);
            if (panel && strcmp((const char *)panel->group, "panel") == 0)
                host_panel_menu_item(i);
        }
        ImGui::Separator();
        if (ImGui::BeginMenu("Renderer panels")) {
            for (gX_I32 i = 0; i < count; i++) {
                const gX_EditorPanel *panel = gX_EditorPanels_At(i);
                if (panel && strcmp((const char *)panel->group, "renderer") == 0)
                    host_panel_menu_item(i);
            }
            ImGui::EndMenu();
        }
    }
    ImGui::EndMenu();
}

static const HostEditor *host_active_editor(void);

static const HostEditor *host_active_editor(void) {
    for (gX_I32 i = 0; i < kEditorCount; i++) {
        if (kEditors[i].flag && *kEditors[i].flag()) return &kEditors[i];
    }
    return NULL;
}

static gX_I0 host_draw_suite_tabs(void) {
    ImGuiIO &io = ImGui::GetIO();
    gX_F32 barH = ImGui::GetFrameHeight();
    ImGui::SetNextWindowPos(ImVec2(0.0f, barH));
    ImGui::SetNextWindowSize(ImVec2(io.DisplaySize.x, barH));
    ImGuiWindowFlags flags = ImGuiWindowFlags_NoTitleBar
        | ImGuiWindowFlags_NoResize | ImGuiWindowFlags_NoMove
        | ImGuiWindowFlags_NoScrollbar | ImGuiWindowFlags_NoSavedSettings
        | ImGuiWindowFlags_NoCollapse | ImGuiWindowFlags_HorizontalScrollbar;
    if (ImGui::Begin("##gx_workspace_tabs", NULL, flags)) {
        ImGui::TextDisabled("Workspaces");
        ImGui::SameLine();
        ImGui::TextDisabled("|");
        ImGui::SameLine();
        for (gX_I32 i = 0; i < s_suiteCount; i++) {
            ImGui::PushID(i);
            gX_I1 selected = (s_suite == i);
            if (selected)
                ImGui::PushStyleColor(ImGuiCol_Text, ImVec4(1.0f, 0.78f, 0.35f, 1.0f));
            ImVec2 tabText = ImGui::CalcTextSize(host_suite_name(i));
            if (ImGui::Selectable(host_suite_name(i), selected, 0,
                    ImVec2(tabText.x + 10.0f, 0.0f)))
                s_pendingSuite = i;
            if (selected)
                ImGui::PopStyleColor();
#ifndef GX_LEAN_RELEASE
            {
                const gX_I8 *tabTrace = getenv("GX_EDITOR_HOST_TAB_TRACE");
                static gX_I1 traced = 0;
                if (tabTrace && tabTrace[0] && !traced
                    && ImGui::GetFrameCount() > 20) {
                    ImVec2 mn = ImGui::GetItemRectMin();
                    ImVec2 mx = ImGui::GetItemRectMax();
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR_HOST: tab=%s x=%.0f y=%.0f w=%.0f h=%.0f",
                        (const char *)host_suite_name(i), mn.x, mn.y,
                        mx.x - mn.x, mx.y - mn.y);
                    if (i == s_suiteCount - 1) traced = 1;
                }
            }
#endif
            if (ImGui::IsItemHovered())
                ImGui::SetTooltip("Switch to the %s workspace",
                    (const char *)host_suite_name(i));
            if (host_suite_user(i)) {
                ImGui::SameLine(0.0f, 2.0f);
                if (ImGui::SmallButton("x")) s_pendingDelete = i;
                if (ImGui::IsItemHovered())
                    ImGui::SetTooltip("Delete this user workspace");
            }
            ImGui::PopID();
            ImGui::SameLine();
        }
        if (ImGui::SmallButton("+")) {
            s_saveName[0] = '\0';
            s_saveError[0] = '\0';
            s_saveOpen = 1;
        }
        if (ImGui::IsItemHovered())
            ImGui::SetTooltip("Save the active editor as a user workspace");
    }
    ImGui::End();
}

static gX_I0 host_draw_menu_bar(void) {
    if (!ImGui::BeginMainMenuBar()) return;
    gX_I1 modalOwned = gX_EditorInput_ModalOwned();

    if (ImGui::BeginMenu("gX", !modalOwned)) {
        if (ImGui::BeginMenu("Change Editor")) {
            for (gX_I32 i = 0; i < kEditorCount; i++) {
                const HostEditor *editor = &kEditors[i];
                gX_I1 available = host_editor_available(editor);
                const char *reason = !editor->enabled ? " - migration pending"
                    : !available ? " - needs gx_shell" : "";
                gX_I8 label[96];
                snprintf(label, sizeof(label), "%s  (%s)%s",
                    (const char *)editor->label, (const char *)editor->tier,
                    reason);
                if (ImGui::MenuItem(label, NULL, false, available))
                    host_open_editor(i);
            }
            ImGui::Separator();
            if (ImGui::MenuItem("Close Editor")) host_close_editor_and_bar();
            ImGui::EndMenu();
        }
        if (!gX_Module_ToolsAvailable()) {
            ImGui::MenuItem("Console (needs gx_shell)", "F10", false, false);
        } else if (ImGui::MenuItem("Console", "F10")) {
            host_open_editor(10);
        }
        ImGui::Separator();
        if (ImGui::MenuItem("About gX")) s_aboutOpen = 1;
        ImGui::MenuItem("Preferences", NULL, false, false);
        ImGui::Separator();
        if (ImGui::MenuItem("Quit", "F4 twice")) maindata.close = 1;
        ImGui::EndMenu();
    }
    if (ImGui::BeginMenu("File", !modalOwned)) {
        if (ImGui::MenuItem("Save", "Ctrl+S", false,
                host_gui_can_save(NULL)))
            host_cmd_save(NULL);
        ImGui::MenuItem("Save As", NULL, false, false);
        ImGui::Separator();
        if (ImGui::MenuItem("Close Editor")) host_close_editor_and_bar();
        if (ImGui::MenuItem("Quit", "F4 twice")) maindata.close = 1;
        ImGui::EndMenu();
    }
    if (ImGui::BeginMenu("Edit", !modalOwned)) {
        if (ImGui::MenuItem("Undo", "Ctrl+Z", false,
                host_gui_can_undo(NULL)))
            host_cmd_undo(NULL);
        if (ImGui::MenuItem("Redo", "Ctrl+Y", false,
                host_gui_can_redo(NULL)))
            host_cmd_redo(NULL);
        ImGui::Separator();
        ImGui::MenuItem("Preferences", NULL, false, false);
        ImGui::EndMenu();
    }
    if (ImGui::BeginMenu("View", !modalOwned)) {
        ImGui::MenuItem("Editor Bar", "F9", false, false);
        if (ImGui::MenuItem("Reset Layout", NULL, false,
                host_active_editor() != NULL))
            host_reset_layout();
        ImGui::Separator();
        if (ImGui::BeginMenu("Workspaces")) {
            for (gX_I32 i = 0; i < s_suiteCount; i++) {
                if (ImGui::MenuItem(host_suite_name(i), NULL, s_suite == i))
                    s_pendingSuite = i;
            }
            ImGui::EndMenu();
        }
        ImGui::Separator();
        for (gX_I32 i = 0; i < kEditorCount; i++) {
            const HostEditor *editor = &kEditors[i];
            if (!host_editor_available(editor)) continue;
            gX_I1 open = *editor->flag() ? 1 : 0;
            if (ImGui::MenuItem(editor->label, NULL, &open)) {
                if (open) host_open_editor(i);
                else {
                    host_close_editor_and_bar();
                }
            }
        }
        ImGui::EndMenu();
    }
    {
        const HostEditor *active = host_active_editor();
        if (active) host_editor_menu(active, !modalOwned);
    }
    if (ImGui::BeginMenu("Window", !modalOwned)) {
        for (gX_I32 i = 0; i < kEditorCount; i++) {
            const HostEditor *editor = &kEditors[i];
            if (!host_editor_available(editor)) continue;
            gX_I1 open = *editor->flag() ? 1 : 0;
            if (ImGui::MenuItem(editor->label, NULL, &open)) {
                if (open) host_open_editor(i);
                else {
                    host_close_editor_and_bar();
                }
            }
        }
        ImGui::Separator();
        if (ImGui::MenuItem("Close All")) host_close_editor_and_bar();
        ImGui::EndMenu();
    }
    if (ImGui::BeginMenu("Help", !modalOwned)) {
        if (ImGui::MenuItem("Shortcuts")) s_shortcutsOpen = 1;
        if (ImGui::MenuItem("About gX")) s_aboutOpen = 1;
        ImGui::EndMenu();
    }

    {
        const HostEditor *active = host_active_editor();
        ImGui::SameLine(ImGui::GetWindowWidth() - 420.0f);
        ImGui::Text("%s | %s  %s", (const char *)host_suite_name(s_suite),
            active ? (const char *)active->label : "No editor",
            active ? (const char *)active->tier : "");
    }
    ImGui::SameLine(ImGui::GetWindowWidth() - 140.0f);
    ImGui::Text("%.0f fps", ImGui::GetIO().Framerate);
    ImGui::EndMainMenuBar();
}

static gX_I0 host_draw_windows(void) {
    if (s_aboutOpen) {
        ImGui::SetNextWindowSize(ImVec2(420, 0), ImGuiCond_Appearing);
        if (ImGui::Begin("About gX", &s_aboutOpen,
                ImGuiWindowFlags_AlwaysAutoResize)) {
            ImGui::TextUnformatted("gX - a game engine (public beta)");
            ImGui::Separator();
            ImGui::TextUnformatted("Editor tiers: GFX beta; all other editors alpha/WIP.");
            ImGui::TextUnformatted("Toolbar: F9 summons this host from any scene.");
            ImGui::TextUnformatted("Workspaces: View > Workspaces (per-suite layout).");
            ImGui::TextUnformatted("Quit: F4 twice (or gX > Quit).");
        }
        ImGui::End();
    }
    if (s_saveOpen) {
        ImGui::SetNextWindowSize(ImVec2(380, 0), ImGuiCond_Appearing);
        if (ImGui::Begin("Save Workspace", &s_saveOpen,
                ImGuiWindowFlags_AlwaysAutoResize)) {
            ImGui::TextUnformatted("Capture the active editor as a workspace.");
            ImGui::InputText("Name", (char *)s_saveName, sizeof(s_saveName));
            if (s_saveError[0])
                ImGui::TextColored(ImVec4(1.0f, 0.45f, 0.45f, 1.0f), "%s",
                    (const char *)s_saveError);
            if (ImGui::Button("Save")) host_save_user_suite(s_saveName);
            ImGui::SameLine();
            if (ImGui::Button("Cancel")) s_saveOpen = 0;
        }
        ImGui::End();
    }
    if (s_shortcutsOpen) {
        ImGui::SetNextWindowSize(ImVec2(380, 0), ImGuiCond_Appearing);
        if (ImGui::Begin("Shortcuts", &s_shortcutsOpen,
                ImGuiWindowFlags_AlwaysAutoResize)) {
            //[ai: idea=GX-I299, reason="shortcut reference reflects currently available commands"]
            gX_I1 listed = 0;
            gX_I32 count = gX_EditorCommands_Count();
            for (gX_I32 i = 0; i < count; i++) {
                const gX_EditorCommand *command = gX_EditorCommands_At(i);
                if (!command || !command->shortcut || !command->shortcut[0]
                    || !gX_EditorCommands_Enabled(command->id))
                    continue;
                ImGui::Text("%-10s %s", (const char *)command->shortcut,
                    command->label ? (const char *)command->label : command->id);
                listed = 1;
            }
            if (listed) ImGui::Separator();
            ImGui::TextUnformatted("Ctrl+P    command palette");
            ImGui::TextUnformatted("F10       console");
            ImGui::TextUnformatted("F4        exit confirmation (twice quits)");
            ImGui::TextUnformatted("F12       screenshot");
        }
        ImGui::End();
    }
    if (s_closeDecisionPending) {
        s_closeDecisionPending = 0;
        ImGui::OpenPopup("Editor has unsaved changes");
    }
    if (ImGui::BeginPopupModal("Editor has unsaved changes", NULL,
            ImGuiWindowFlags_AlwaysAutoResize)) {
        ImGui::TextWrapped("%s has unsaved changes.", s_closeDecisionLabel);
        ImGui::TextWrapped("Save in the editor, then close again. Nothing was "
            "discarded.");
        if (ImGui::Button("Return to editing")) ImGui::CloseCurrentPopup();
        ImGui::EndPopup();
    }
}

static gX_I0 host_draw_notifications(gX_I0) {
    gX_I32 count = gX_EditorNotify_Count();
    if (count <= 0) return;
    ImGuiIO &io = ImGui::GetIO();
    gX_F32 width = gX_Tools_UI_ScaleWidth(380.0f);
    gX_F32 maxWidth = io.DisplaySize.x - 32.0f;
    if (width > maxWidth) width = maxWidth;
    if (width < 220.0f) width = 220.0f;
    gX_F32 top = ImGui::GetFrameHeight() * 2.0f + 8.0f;
    ImGui::SetNextWindowPos(ImVec2(io.DisplaySize.x - width - 16.0f, top));
    ImGui::SetNextWindowSize(ImVec2(width, 0.0f));
    ImGuiWindowFlags flags = ImGuiWindowFlags_NoTitleBar
        | ImGuiWindowFlags_NoResize | ImGuiWindowFlags_NoMove
        | ImGuiWindowFlags_NoSavedSettings | ImGuiWindowFlags_AlwaysAutoResize
        | ImGuiWindowFlags_NoFocusOnAppearing | ImGuiWindowFlags_NoNav
        | ImGuiWindowFlags_NoInputs;
    if (ImGui::Begin("##gx_editor_notify", NULL, flags)) {
        for (gX_I32 i = 0; i < count; i++) {
            gX_I1 ok = 1;
            const gX_I8 *text = gX_EditorNotify_Text(i, &ok, NULL);
            if (!text) continue;
            ImGui::TextColored(ok ? ImVec4(0.55f, 0.95f, 0.65f, 1.0f)
                : ImVec4(1.0f, 0.75f, 0.40f, 1.0f), "%s",
                (const char *)text);
        }
#ifndef GX_LEAN_RELEASE
        static gX_I1 traced = 0;
        const gX_I8 *trace = getenv("GX_TOOLS_LAYOUT_TRACE");
        if (!traced && trace && trace[0]) {
            traced = 1;
            ImVec2 mn = ImGui::GetWindowPos();
            ImVec2 mx = ImVec2(mn.x + ImGui::GetWindowSize().x,
                mn.y + ImGui::GetWindowSize().y);
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR_NOTIFY: window=%.0f,%.0f,%.0f,%.0f count=%d",
                mn.x, mn.y, mx.x, mx.y, count);
        }
#endif
    }
    ImGui::End();
}

extern "C" gX_I0 gX_EditorHost_Draw(gX_I0) {
    host_init_env();
    if (s_closeHostPending > 0) {
        s_closeHostPending--;
        if (s_closeHostPending == 0) {
            gX_EditorHost_SetOpen(0);
            return;
        }
    }
    if (!s_hostOpen) return;
    host_trace_active();
    host_draw_menu_bar();
    host_draw_suite_tabs();
    host_draw_windows();
    host_draw_notifications();
}
