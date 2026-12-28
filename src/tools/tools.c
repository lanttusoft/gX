/**********************************************************************************************
*
*   [gX: src/tools/tools.c]
*   gX — a game engine
*
*   Copyright (c) 2025-2026 lanttu, opencode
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

//opencode: v0.4.0 — gX Tools suite bootstrap. --tools <markup>:
//   - registers the markup template (live mtime hot-reload),
//   - builds the markup onto canvas 0,
//   - loads the ImGui runtime,
//   - opens the GUI editor targeting that canvas.
//   The editor chrome runs on ImGui so it never depends on the gX GUI
//   system being complete (breaks the gui-creates-gui loop).
#include <string.h>
#include <stdio.h>
#include <stdlib.h>

#include "tools.h"
#include "editor/editor_closeguard.h"
#include "editor/editor_modal.h"
#include "editor_host.h"
#include "../main.h"
#include "../input.h"
#include "../module/module.h"
#include "../gui/gui.h"
#include "../gui/markup.h"
#include "../gui/canvas.h"
#include "../gui/element/element.h"
#include "../gui/element/struct.h"
#include "../gui/style.h"
#include "../gui/templates/lab_common.h"
#include "../common/enum.h"
#include "../common/log.h"

extern gX_I0 gX_GUI_Load_ImGui(gX_I0);
extern gX_I1 gX_Tools_Editor_Open(gX_I32 canvasIndex, const gX_I8 *markupPath, gX_I1 authoredAttachment);

//opencode: tool maturity table — index order is the EXTRAS card order
//   (titlegx.c `tools[]` which 0..11), then the CLI-only script debugger.
//   Keep the ids aligned with GX_TOOLS_OPEN. Alpha = usable preview without a
//   shipped gate; beta = open path + data path covered by a gate and docs.
static const gX_ToolStatus gX_ToolStatusTable[] = {
    { "GUI Editor",
      "Markup template editor on the GUIPLAYGROUND canvas (alpha, WIP)",
      "editor", GX_TOOL_TIER_ALPHA },
    { "Theme Editor",
      "Live GUI theme token editor (alpha, WIP)",
      "theme", GX_TOOL_TIER_ALPHA },
    { "Theme Lab",
      "Theme design preview gallery, no data path (alpha, WIP)",
      "themlab", GX_TOOL_TIER_ALPHA },
    { "GFX Editor",
      "Renderer scene, material, light and blockout editor (beta)",
      "gfx", GX_TOOL_TIER_BETA },
    { "Material Lab",
      "Material response gallery preview, no data path (alpha, WIP)",
      "materials", GX_TOOL_TIER_ALPHA },
    { "Shader Lab",
      "Shader experiment gallery preview, no data path (alpha, WIP)",
      "shaderlab", GX_TOOL_TIER_ALPHA },
    { "Wavetable Editor",
      "Synth wavetable authoring with .f32 fixtures (alpha, WIP)",
      "wavetable", GX_TOOL_TIER_ALPHA },
    { "Textwriter Editor",
      "Textwriter line/tag/choice authoring with live preview (alpha, WIP)",
      "textwriter", GX_TOOL_TIER_ALPHA },
    { "Physics Editor",
      "Physics sandbox and applier tuning with JSON presets (alpha, WIP)",
      "physics", GX_TOOL_TIER_ALPHA },
    { "Rail Editor",
      "Tour camera keyframe editor, module-drawn (alpha, WIP)",
      "rail", GX_TOOL_TIER_ALPHA },
    { "Background Editor",
      "Background palette/decomposer authoring with presets (alpha, WIP)",
      "background", GX_TOOL_TIER_ALPHA },
    { "Sky Editor",
      "Sky look parameters and ephemeris clock with presets (alpha, WIP)",
      "sky", GX_TOOL_TIER_ALPHA },
    { "Script Debugger",
      "Scripting debugger and console, opt-in module builds (alpha, WIP)",
      "script", GX_TOOL_TIER_ALPHA },
    { "Synth Lab",
      "Playable synth with LMMS keys, tuning and patch I/O (alpha, WIP)",
      "synth", GX_TOOL_TIER_ALPHA },
};

gX_I32 gX_Tools_Status_Count(gX_I0)
{
    return (gX_I32)(sizeof(gX_ToolStatusTable) / sizeof(gX_ToolStatusTable[0]));
}

const gX_ToolStatus *gX_Tools_Status_At(gX_I32 index)
{
    if (index < 0 || index >= gX_Tools_Status_Count()) return NULL;
    return &gX_ToolStatusTable[index];
}

const gX_I8 *gX_Tools_Status_TierLabel(gX_ToolTier tier)
{
    return tier == GX_TOOL_TIER_BETA ? "beta" : "alpha";
}

gX_I1 gX_Tools_ToolAvailable(gX_I32 index)
{
    //ai: Rail (9) and the script debugger (12) are drawn by gx_shell. Keep
    //   the entries visible but disabled when the module provider is absent.
    if (index == 9 || index == 12) return gX_Module_ToolsAvailable();
    return 1;
}


//opencode: v0.6.5 — runtime open flags (CLI inits + EXTRAS buttons set these;
//   ImGui window-X writes back; draw gate reads).
static gX_I1 s_runtimeEditor = 0;
//ai: --tools opens before the markup canvas is built; defer the editor's
//   first open until the scene has loaded the template's elements.
static gX_I1 s_editorOpenPending = 0;
static gX_I1 s_editorMarkupApplied = 0;
static gX_I32 s_editorOpenWait = 0;
static gX_I8 s_editorPendingPath[256] = {0};
static gX_I1 s_editorMarkupBuildReady = 0;
static gX_U32 s_editorMarkupBuildGeneration = 0;

//[ai: idea=GX-I348, reason="terminal close or explicit open replacement cancels stale deferred startup requests"]
static gX_I0 tools_cancel_deferred_editor_open(gX_I0) {
    s_editorOpenPending = 0;
    s_editorMarkupApplied = 0;
    s_editorOpenWait = 0;
    s_editorPendingPath[0] = '\0';
    s_editorMarkupBuildReady = 0;
    s_editorMarkupBuildGeneration = 0;
}

//[ai: idea=GX-I348, reason="deferred authored startup readiness is bound to the registered markup source path and generation"]
gX_I0 gX_Tools_NotifyMarkupBuiltByPath(gX_I32 canvasIndex,
    const gX_I8 *sourcePath, gX_U32 generation) {
    if (!s_editorOpenPending || canvasIndex != 0) return;
    if (!sourcePath || !s_editorPendingPath[0]
        || strcmp((const char *)sourcePath,
            (const char *)s_editorPendingPath) != 0) {
        s_editorMarkupBuildReady = 0;
        s_editorMarkupBuildGeneration = 0;
        gX_TraceLog(gX_LOG_WARNING,
            "MARKUP: deferred authored build ignored mismatched source canvas=0 path=%s",
            sourcePath ? (const char *)sourcePath : "(null)");
        return;
    }
    if (generation == 0) return;
    s_editorMarkupBuildReady = 1;
    s_editorMarkupBuildGeneration = generation;
    gX_TraceLog(gX_LOG_INFO,
        "MARKUP: deferred authored document ready canvas=0 generation=%u path=%s",
        generation, s_editorPendingPath);
}

//[ai: idea=GX-I348, reason="competing or failed builds invalidate deferred authored readiness"]
gX_I0 gX_Tools_NotifyMarkupBuild(gX_I32 canvasIndex, gX_I32 templateID,
    gX_U32 currentGeneration, gX_I1 success) {
    if (!s_editorOpenPending || canvasIndex != 0) return;
    if (!success || templateID != GX_GUI_TEMPLATE_MARKUP
        || currentGeneration == 0) {
        s_editorMarkupBuildReady = 0;
        s_editorMarkupBuildGeneration = 0;
    }
}

gX_I0 gX_Tools_NotifyCanvasClear(gX_I32 canvasIndex) {
    if (!s_editorOpenPending || canvasIndex != 0) return;
    s_editorMarkupBuildReady = 0;
    s_editorMarkupBuildGeneration = 0;
}

static gX_I1 tools_editor_canvas_live(gX_I32 index) {
    if (index < 0 || (gX_U32)index >= gui.canvases.amount
        || !gui.canvases.data || !gui.canvases.meta
        || !gui.canvases.meta[index].USED) return 0;
    return 1;
}
static gX_I1 s_runtimeTheme = 0;
static gX_I1 s_runtimeGfx = 0;
static gX_I1 s_runtimeWavetable = 0;
static gX_I1 s_runtimeSynth = 0;
static gX_I1 s_runtimeTextwriter = 0;
static gX_I1 s_runtimeRail = 0;
static gX_I1 s_runtimeBackground = 0;
static gX_I1 s_runtimeSky = 0;
//ai: physics editor — sandbox/applier tuning with presets (routes to the
//   physics scene).
static gX_I1 s_runtimePhysics = 0;
//ai: scripting debugger panel — opt-in builds only (opener logs a hint when
//   GX_USE_ANGELSCRIPT is off).
static gX_I1 s_runtimeScript = 0;
static gX_I1 s_themeLabPaired = 0;

//ai: v0.44.1 — one preview-lifecycle path for the GUI labs. The old Back
//   callbacks hid canvas 2 but the open paths did not restore UPDATE/DRAW.
static gX_I0 tools_lab_show(gX_I32 templateID) {
    gui.auditTemplateID = templateID;
    if (gui.canvases.meta) {
        gui.canvases.meta[2].UPDATE = true;
        gui.canvases.meta[2].DRAW = true;
    }
    gX_GUI_AddMake(templateID, 2);
}

static gX_I0 tools_lab_hide(gX_I32 templateID) {
    //[ai: idea=GX-I331, reason="tools closure routes through the validated lab owner and its focus-restoring teardown"]
    if (gX_GUI_Template_Lab_RequestClose(templateID))
        gX_GUI_Template_Lab_FlushPending();
}

static gX_I0 tools_host_open(gX_I0) {
    gX_EditorHost_SetOpen(1);
}

//ai: v0.44.1 — deterministic lifecycle hook for editor-system-check.
static gX_I0 tools_open_runtime_by_name(const gX_I8 *name) {
    if (!name || !name[0]) return;
    if (!strcmp((const char *)name, "editor")) gX_Tools_OpenEditor_Runtime();
    else if (!strcmp((const char *)name, "theme")) gX_Tools_OpenTheme_Runtime();
    else if (!strcmp((const char *)name, "themlab")) gX_Tools_OpenThemLab_Runtime();
    else if (!strcmp((const char *)name, "materials")) gX_Tools_OpenMaterials_Runtime();
    else if (!strcmp((const char *)name, "shaderlab")) gX_Tools_OpenShaderLab_Runtime();
    else if (!strcmp((const char *)name, "gfx")) gX_Tools_OpenGfx_Runtime();
    else if (!strcmp((const char *)name, "script")) gX_Tools_OpenScript_Runtime();
    else if (!strcmp((const char *)name, "wavetable")) gX_Tools_OpenWavetable_Runtime();
    else if (!strcmp((const char *)name, "synth")) gX_Tools_OpenSynth_Runtime();
    else if (!strcmp((const char *)name, "textwriter")) gX_Tools_OpenTextwriter_Runtime();
    else if (!strcmp((const char *)name, "physics")) gX_Tools_OpenPhysics_Runtime();
    else if (!strcmp((const char *)name, "rail")) gX_Tools_OpenRail_Runtime();
    else if (!strcmp((const char *)name, "background")) gX_Tools_OpenBackground_Runtime();
    else if (!strcmp((const char *)name, "sky")) gX_Tools_OpenSky_Runtime();
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I350, reason="dev-only frame hook drives the real scene response for the live editor replacement witness"]
static gX_I0 tools_test_scene_response_tick(gX_U64 frame)
{
    static gX_I1 done = 0;
    if (done || !s_runtimeEditor || s_editorOpenPending)
    {
        return;
    }
    const gX_I8 *at = getenv("GX_TOOLS_TEST_SCENE_RESPONSE_FRAME");
    if (!at || !at[0] || at[0] < '0' || at[0] > '9')
    {
        return;
    }
    char *end = NULL;
    gX_U64 target = (gX_U64)strtoull((const char *)at, &end, 10);
    if (!end || end == (char *)at || *end != '\0')
    {
        return;
    }
    if (frame < target)
    {
        return;
    }
    done = 1;
    gX_TraceLog(gX_LOG_INFO,
        "EDITOR_SYSTEM: scene response requested frame=%llu target=%s",
        (unsigned long long)frame, gX_Scenes_String(gX_SCENE_TITLE));
    gX_MainData_Switch(gX_SCENE_TITLE);
}
#else
#define tools_test_scene_response_tick(frame) ((void)0)
#endif

gX_I0 tools_editor_system_tick(gX_U64 frame) {
    static gX_U64 lastClosed = (gX_U64)-1;
    static gX_U64 lastReopened = (gX_U64)-1;
    tools_test_scene_response_tick(frame);
    const gX_I8 *closeAt = getenv("GX_TOOLS_CLOSE_AT");
    const gX_I8 *reopenAt = getenv("GX_TOOLS_REOPEN_AT");
    const gX_I8 *openId = getenv("GX_TOOLS_OPEN");
    if (closeAt && closeAt[0]) {
        gX_U64 target = (gX_U64)strtoull((const char *)closeAt, NULL, 10);
        if (frame == target && lastClosed != frame) {
            lastClosed = frame;
            gX_Tools_Close_Runtime();
            gX_TraceLog(gX_LOG_INFO, "EDITOR_SYSTEM: closed frame=%llu",
                (unsigned long long)frame);
        }
    }
    if (reopenAt && reopenAt[0]) {
        gX_U64 target = (gX_U64)strtoull((const char *)reopenAt, NULL, 10);
        if (frame == target && lastReopened != frame) {
            lastReopened = frame;
            tools_open_runtime_by_name(openId);
            gX_TraceLog(gX_LOG_INFO, "EDITOR_SYSTEM: reopened frame=%llu",
                (unsigned long long)frame);
        }
    }
}
//opencode: preserve the scene's camera-cursor mode across the GFX editor.

gX_I0 gX_Tools_Init(gX_I0) {
    const gX_I8 *path = arguments.toolsMarkupPath;
    if (!path[0]) {
        gX_TraceLog(gX_LOG_WARNING, "Tools: --tools needs a markup path");
        return;
    }

    //opencode: register markup template (canvas 0) — enables the live
    //   mtime hot-reload that the editor's SAVE + rebuild cycle uses
    gX_GUI_Template_RegisterMarkup(path);
    gX_TraceLog(gX_LOG_INFO, "Tools: markup template registered '%s'", path);

    //opencode: ImGui runtime (editor chrome)
    gX_GUI_Load_ImGui();

    //opencode: editor targets canvas 0 (the markup canvas). The scene loads
    //   the registered template after this init, so defer the open until the
    //   canvas owns the markup elements; otherwise the tree shows placeholders
    //   and the canvas renders empty.
    tools_cancel_deferred_editor_open();
    snprintf((char *)s_editorPendingPath, sizeof(s_editorPendingPath), "%s",
        (const char *)path);
    s_editorOpenPending = 1;
    s_editorMarkupApplied = 0;
    s_editorOpenWait = 0;
    s_runtimeEditor = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: GUI editor open deferred (GUIPLAYGROUND)");
}

//ai: called by the editor draw chain; opens only after the requested authored
//   markup build succeeds (or an established intentionally empty build).
gX_I0 gX_Tools_Editor_DeferredOpen(gX_I0) {
    if (!s_editorOpenPending) return;
    gX_GUI_Canvas *canvas = tools_editor_canvas_live(0)
        ? &((gX_GUI_Canvas *)gui.canvases.data)[0] : NULL;
    if (!canvas) {
        s_editorMarkupBuildReady = 0;
        s_editorMarkupBuildGeneration = 0;
        if (++s_editorOpenWait == 120) {
            gX_TraceLog(gX_LOG_WARNING,
                "Tools: GUI editor deferred open waiting — canvas 0 unavailable");
        }
        return;
    }
    if (s_editorMarkupBuildReady
        && (s_editorMarkupBuildGeneration == 0
            || canvas->buildGeneration != s_editorMarkupBuildGeneration)) {
        gX_TraceLog(gX_LOG_INFO,
            "MARKUP: deferred authored readiness discarded canvas=0 generation=%u expected=%u",
            canvas->buildGeneration, s_editorMarkupBuildGeneration);
        s_editorMarkupBuildReady = 0;
        s_editorMarkupBuildGeneration = 0;
        return;
    }
    if (!s_editorMarkupBuildReady) {
        gX_U32 elements = canvas->elements.amount;
        gX_U32 live = 0;
        gX_U32 readable = 0;
        gX_GUI_Element *rows = (gX_GUI_Element *)canvas->elements.data;
        for (gX_U32 ei = 0; ei < elements; ei++) {
            if (canvas->elements.meta && !canvas->elements.meta[ei].USED)
                continue;
            live++;
            if (rows[ei].name[0]) {
                readable++;
            } else if (rows[ei].texts.amount > 0 && rows[ei].texts.data) {
                const gX_GUI_Element_Text *text =
                    (const gX_GUI_Element_Text *)rows[ei].texts.data;
                if (text->text[0]) readable++;
            }
        }
        //ai: on a clean first run the playground scene can build its default
        //   canvas after the markup template; replace transactionally from the
        //   expected registered source once instead of appending placeholders.
        if (maindata.masterIndex == gX_SCENE_GUIPLAYGROUND
            && live > 0 && readable == 0 && !s_editorMarkupApplied) {
            s_editorMarkupApplied = 1;
            s_editorOpenWait = 0;
            if (!gX_GUI_Markup_ReplaceRegistered(0, s_editorPendingPath)) {
                gX_TraceLog(gX_LOG_WARNING,
                    "MARKUP: transactional reapply failed '%s' for GUI editor canvas=0",
                    (const char *)s_editorPendingPath);
            }
            return;
        }
        if (++s_editorOpenWait == 120) {
            gX_TraceLog(gX_LOG_WARNING,
                "Tools: GUI editor deferred open waiting — authored markup build not ready");
        }
        return;
    }
    //[ai: idea=GX-I348, reason="deferred open retries an unavailable target and runtime rejection leaves the editor inactive"]
    if (!gX_Tools_Editor_Open(0, s_editorPendingPath, 1)) {
        if (s_editorOpenWait == 120) {
            gX_TraceLog(gX_LOG_WARNING,
                "Tools: GUI editor deferred open waiting — canvas 0 unavailable");
        }
        s_editorOpenWait++;
        return;
    }
    gX_U32 appliedElements = 0;
    if (canvas->elements.meta) {
        for (gX_U32 i = 0; i < canvas->elements.amount; i++)
            if (canvas->elements.meta[i].USED) appliedElements++;
    } else {
        appliedElements = canvas->elements.amount;
    }
    s_editorOpenPending = 0;
    s_editorMarkupBuildReady = 0;
    s_editorMarkupBuildGeneration = 0;
    s_editorOpenWait = 0;
    gX_TraceLog(gX_LOG_INFO,
        "Tools: GUI editor deferred open applied (canvas 0, %u elements)",
        (unsigned)appliedElements);
}

//opencode: v0.4.0 — theme editor entry. The theme path is already active//   (set via gX_GUI_Style_SetThemePath before gX_GUI_Load), so the title
//   (or the flagged scene) renders with the target theme from frame one;
//   the tool then edits the live token structs and writes them back.
extern gX_I0 gX_Tools_Theme_Open(const gX_I8 *themePath);
extern gX_I0 gX_Tools_SetImGuiThemeMode(gX_I1 on);

gX_I0 gX_Tools_Theme_Init(gX_I0) {
    const gX_I8 *path = arguments.themeEditorPath;
    if (!path[0]) {
        gX_TraceLog(gX_LOG_WARNING, "Tools: --theme-editor needs a theme path");
        return;
    }
    //ai: the CLI route opens before the ImGui context; load it first so the
    //   theme panel is drawn (the runtime opener already does this).
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(1);
    gX_Tools_Theme_Open(path);
    s_runtimeTheme = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: theme editor open (theme '%s')", path);
}

//opencode: v0.6.2 — --themlab — live design preview. Builds the THEMLAB
//   canvas template onto canvas 2 (the same one-shot slot the audit
//   GX_GUI_TEMPLATE_FORCE hook uses; gui.auditTemplateID makes respond
//   re-queue it after every clearAll). No ImGui chrome — pair with
//   --theme-editor to edit tokens live against the gallery.
gX_I0 gX_Tools_ThemLab_Init(gX_I0) {
    //opencode: THEMLAB is built by the gui.c FORCE audit hook during
    //   GUI_Load (see --themlab parse). Nothing late to do — the hook's
    //   auditTemplateID already re-queues it across clearAll.
    gX_TraceLog(gX_LOG_INFO, "Tools: themlab preview via FORCE audit hook");
}
//opencode: v0.6.5 — runtime tool open (EXTRAS menu). CLI flags init tools at
//   load; these open/close them from in-app buttons. Each tool has a runtime
//   flag gating the ImGui draw (gui.c) independently of the CLI flags, and
//   window-X close buttons write back to the same flags.
gX_I1 gX_Tools_RuntimeActive(gX_I0) {
    return (s_runtimeEditor || s_runtimeTheme || s_runtimeGfx || s_runtimeScript
            || s_runtimeWavetable || s_runtimeSynth || s_runtimeTextwriter
            || s_runtimePhysics || s_runtimeRail
            || s_runtimeBackground || s_runtimeSky) ? 1 : 0;
}

//ai: X2-01 — one origin for the editor session. Capture before the first
//   editor-induced scene switch; replace only the working scene afterward.
//   A terminal close restores the origin once the tool is fully down.
#if defined(__GNUC__)
#define GX_TOOLS_NOINLINE __attribute__((noinline))
#else
#define GX_TOOLS_NOINLINE
#endif

static gX_I1 s_sessionActive = 0;
static gX_I32 s_sessionOrigin = 0;
static gX_I1 s_sessionOwnsScene = 0;
static gX_I32 s_sessionOriginView = -1;
static gX_I1 s_sessionRestorePending = 0;
static gX_I32 s_sessionRestoreTarget = 0;
static gX_I32 s_sessionRestoreView = -1;

//ai: X2-01 — every editor with a registered close guard restores its origin.
//   Rail stays deferred until its own guard/document path lands.
static gX_I1 tools_editor_restores_origin(gX_I32 editorId) {
    switch (editorId) {
        case 0:  // GUI
        case 1:  // Theme
        case 2:  // GFX
        case 4:  // Wavetable
        case 5:  // Synth
        case 6:  // Textwriter
        case 7:  // Physics
        case 9:  // Background
        case 10: // Sky
            return 1;
        default:
            return 0;
    }
}
static gX_U32 s_sessionGeneration = 0;

gX_I1 gX_Tools_Session_Valid(gX_I0) {
    return s_sessionActive;
}

GX_TOOLS_NOINLINE gX_I0 gX_Tools_Session_Capture(gX_I0) {
    if (s_sessionActive) return;
    s_sessionActive = 1;
    s_sessionOrigin = maindata.masterIndex;
    s_sessionOwnsScene = 0;
    s_sessionOriginView = -1;
    s_sessionRestorePending = 0;
    if (s_sessionOrigin == gX_SCENE_TITLE) {
        extern gX_I32 gX_GUI_Template_TitleGX_GetView(gX_I0);
        s_sessionOriginView = gX_GUI_Template_TitleGX_GetView();
    }
    s_sessionGeneration++;
#ifndef GX_LEAN_RELEASE
    gX_TraceLog(gX_LOG_INFO, "TOOLS_SESSION: capture origin=%s view=%d gen=%u",
        gX_Scenes_String(s_sessionOrigin), s_sessionOriginView,
        (unsigned)s_sessionGeneration);
#endif
}

GX_TOOLS_NOINLINE gX_I0 gX_Tools_Session_SceneSwitch(gX_I32 target) {
    if (!s_sessionActive) gX_Tools_Session_Capture();
    if (!s_sessionActive) return;
    if (target != s_sessionOrigin) s_sessionOwnsScene = 1;
#ifndef GX_LEAN_RELEASE
    gX_TraceLog(gX_LOG_INFO, "TOOLS_SESSION: working scene=%s owns=%d",
        gX_Scenes_String(target), (gX_I32)s_sessionOwnsScene);
#endif
}

GX_TOOLS_NOINLINE gX_I32 gX_Tools_ActiveEditorId(gX_I0) {
    if (s_runtimeEditor) return 0;
    if (s_runtimeTheme) return 1;
    if (s_runtimeGfx) return 2;
    if (s_runtimeScript) return 3;
    if (s_runtimeWavetable) return 4;
    if (s_runtimeSynth) return 5;
    if (s_runtimeTextwriter) return 6;
    if (s_runtimePhysics) return 7;
    if (s_runtimeRail) return 8;
    if (s_runtimeBackground) return 9;
    if (s_runtimeSky) return 10;
    return -1;
}

GX_TOOLS_NOINLINE gX_I0 gX_Tools_Session_End(gX_I32 editorId) {
    if (!s_sessionActive) return;
    s_sessionActive = 0;
    //ai: guarded editors restore once their close is approved; unguarded GUI
    //   and Rail keep the working scene so the origin cannot overwrite live
    //   values before they have a document guard.
    if (tools_editor_restores_origin(editorId) && s_sessionOwnsScene
        && s_sessionOrigin != maindata.masterIndex) {
        s_sessionRestorePending = 1;
        s_sessionRestoreTarget = s_sessionOrigin;
        s_sessionRestoreView = s_sessionOriginView;
    } else if (s_sessionOwnsScene
               && s_sessionOrigin != maindata.masterIndex) {
#ifndef GX_LEAN_RELEASE
        gX_TraceLog(gX_LOG_WARNING,
            "TOOLS_SESSION: restore deferred editor=%d origin=%s live=%s",
            editorId, gX_Scenes_String(s_sessionOrigin),
            gX_Scenes_String(maindata.masterIndex));
#endif
    }
    s_sessionOwnsScene = 0;
    s_sessionOriginView = -1;
    s_sessionGeneration++;
#ifndef GX_LEAN_RELEASE
    gX_TraceLog(gX_LOG_INFO, "TOOLS_SESSION: end restore=%d target=%s gen=%u",
        (gX_I32)s_sessionRestorePending,
        gX_Scenes_String(s_sessionRestoreTarget),
        (unsigned)s_sessionGeneration);
#endif
}

GX_TOOLS_NOINLINE gX_I0 gX_Tools_Session_Update(gX_I0) {
    if (!s_sessionRestorePending) return;
    if (gX_Tools_RuntimeActive()) return;
    if (maindata.masterIndexSwitch || maindata.masterIndexSwitched) return;
    if (gui.directdraw.fadeActive) return;
    s_sessionRestorePending = 0;
    if (s_sessionRestoreTarget == gX_SCENE_TITLE && s_sessionRestoreView >= 0) {
        extern gX_I0 gX_GUI_Template_TitleGX_SetView(gX_I32);
        gX_GUI_Template_TitleGX_SetView(s_sessionRestoreView);
    }
    if (s_sessionRestoreTarget != maindata.masterIndex) {
#ifndef GX_LEAN_RELEASE
        gX_TraceLog(gX_LOG_INFO, "TOOLS_SESSION: restoring scene=%s",
            gX_Scenes_String(s_sessionRestoreTarget));
#endif
        gX_MainData_Switch(s_sessionRestoreTarget);
    }
    s_sessionRestoreView = -1;
}

GX_TOOLS_NOINLINE gX_I1 gX_Tools_EscapeAvailable(gX_I0) {
    extern gX_I1 gX_Tools_ImGui_WantsTextInput(gX_I0);
    extern gX_I1 gX_Tools_ImGui_PopupOpen(gX_I0);
    extern gX_I1 gX_Tools_Gfx_FreeCameraActive(gX_I0);
    extern gX_I1 gX_Tools_Physics_FreeCameraActive(gX_I0);
    if (gX_EditorModal_Active()) return 0;
    if (gX_Tools_ImGui_WantsTextInput()) return 0;
    if (gX_Tools_ImGui_PopupOpen()) return 0;
    if (gX_Tools_Gfx_FreeCameraActive()) return 0;
    if (gX_Tools_Physics_FreeCameraActive()) return 0;
    return 1;
}



//[ai: idea=GX-I297, reason="one guarded exclusive switch path for host menus, palette, EXTRAS and workspace routes"]
typedef enum {
    GX_TOOLS_TARGET_GUI = 0,
    GX_TOOLS_TARGET_THEME = 1,
    GX_TOOLS_TARGET_GFX = 2,
    GX_TOOLS_TARGET_SCRIPT = 3,
    GX_TOOLS_TARGET_WAVETABLE = 4,
    GX_TOOLS_TARGET_SYNTH = 5,
    GX_TOOLS_TARGET_TEXTWRITER = 6,
    GX_TOOLS_TARGET_PHYSICS = 7,
    GX_TOOLS_TARGET_RAIL = 8,
    GX_TOOLS_TARGET_BACKGROUND = 9,
    GX_TOOLS_TARGET_SKY = 10
} gX_ToolsSwitchTarget;

static gX_I0 gX_Tools_ClearRuntimeFlags(gX_I0) {
    extern gX_I0 gX_Tools_Synth_Shutdown(gX_I0);
    if (s_runtimeSynth) gX_Tools_Synth_Shutdown();
    s_runtimeEditor = 0;
    s_runtimeTheme = 0;
    s_runtimeGfx = 0;
    s_runtimeScript = 0;
    s_runtimeWavetable = 0;
    s_runtimeSynth = 0;
    s_runtimeTextwriter = 0;
    s_runtimePhysics = 0;
    s_runtimeRail = 0;
    s_runtimeBackground = 0;
    s_runtimeSky = 0;
}

static gX_I1 tools_switch_prepare(gX_I32 target, gX_I1 *hostWasOpen) {
    if (hostWasOpen) *hostWasOpen = gX_EditorHost_IsOpen();
    gX_I32 active = gX_Tools_ActiveEditorId();
    if (active == target) {
        gX_TraceLog(gX_LOG_INFO, "TOOLS_EDITOR: active=%d switch=noop", target);
        return 0;
    }
    extern gX_I0 gX_EditorHost_NoteEditorRequest(gX_I0);
    gX_EditorHost_NoteEditorRequest();
    if (active >= 0) {
        if (!gX_EditorCloseGuard_CanClose()) {
            gX_TraceLog(gX_LOG_INFO,
                "TOOLS_EDITOR: switch blocked active=%d target=%d",
                active, target);
            return 0;
        }
        gX_Tools_Close_Runtime();
        gX_TraceLog(gX_LOG_INFO, "TOOLS_EDITOR: switch from=%d to=%d",
            active, target);
    }
    return 1;
}

static gX_I0 tools_open_guarded(gX_I32 target, gX_I0 (*openRaw)(gX_I0)) {
    gX_I1 hostWasOpen = 0;
    if (!tools_switch_prepare(target, &hostWasOpen)) return;
    openRaw();
    if (hostWasOpen) tools_host_open();
}

static gX_I0 tools_open_editor_raw(gX_I0) {
    tools_cancel_deferred_editor_open();
    if (!tools_editor_canvas_live(0)) {
        gX_TraceLog(gX_LOG_WARNING,
            "Tools: GUI editor runtime open rejected (canvas 0 unavailable)");
        return;
    }
    gX_I1 hadSession = gX_Tools_Session_Valid();
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(maindata.masterIndex);
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(0);
    //opencode: out-of-box target = canvas 0 (whatever scene is up; title by
    //   default). Save path prefills a scratch file so Save never clobbers
    //   shipped markups by accident.
    //[ai: idea=GX-I348, reason="runtime open rejection must not activate editor flags or stale document identity"]
    if (!gX_Tools_Editor_Open(0, "resources/tools/scratch.json", 0)) {
        extern gX_I0 gX_Tools_Editor_ClearEditLock(gX_I0);
        gX_Tools_Editor_ClearEditLock();
        if (!hadSession) gX_Tools_Session_End(0);
        gX_TraceLog(gX_LOG_WARNING,
            "Tools: GUI editor runtime open rejected (canvas 0 unavailable)");
        return;
    }
    gX_Tools_ClearRuntimeFlags();
    s_runtimeEditor = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: GUI editor opened at runtime (canvas 0)");
}

gX_I0 gX_Tools_OpenEditor_Runtime(gX_I0) {
    tools_open_guarded(GX_TOOLS_TARGET_GUI, tools_open_editor_raw);
}

static gX_I0 tools_open_theme_raw(gX_I0) {
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(maindata.masterIndex);
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(1);
    //[ai: idea=GX-I297, reason="reopen the active style document, not the default theme path"]
    const gX_I8 *activeTheme = gX_GUI_Style_GetThemePath();
    if (!activeTheme || !activeTheme[0])
        activeTheme = (const gX_I8 *)GX_GUI_STYLE_DEFAULT_PATH;
    gX_Tools_Theme_Open(activeTheme);
    gX_Tools_ClearRuntimeFlags();
    s_themeLabPaired = 0;
    s_runtimeTheme = 1;
    tools_host_open();
    gX_TraceLog(gX_LOG_INFO, "Tools: theme editor opened at runtime");
}

gX_I0 gX_Tools_OpenTheme_Runtime(gX_I0) {
    tools_open_guarded(GX_TOOLS_TARGET_THEME, tools_open_theme_raw);
}

//ai: closing the theme editor also closes its paired Theme Lab preview; a
//   standalone theme editor leaves an unrelated audit canvas alone.
gX_I0 tools_close_theme_runtime(gX_I0) {
    if (!s_runtimeTheme && !s_themeLabPaired) return;
    gX_TraceLog(gX_LOG_INFO, "EDITOR_SYSTEM: theme close paired=%d",
        s_themeLabPaired);
    if (s_themeLabPaired) {
        tools_lab_hide(gX_GUI_TEMPLATE_THEMLAB);
        s_themeLabPaired = 0;
    }
    s_runtimeTheme = 0;
    //ai: hide the workspace tab strip when its last editor closes.
    {
        extern gX_I0 gX_EditorHost_SetOpen(gX_I1);
        gX_EditorHost_SetOpen(0);
    }
}

static gX_I0 tools_open_themlab_raw(gX_I0) {
    //opencode: preview onto canvas 2 (audit re-queue keeps it across
    //   clearAll) + theme editor over it (the documented pair).
    tools_lab_show(gX_GUI_TEMPLATE_THEMLAB);
    tools_open_theme_raw();
    s_themeLabPaired = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: themlab opened at runtime");
}

gX_I0 gX_Tools_OpenThemLab_Runtime(gX_I0) {
    if (gX_Tools_ActiveEditorId() == GX_TOOLS_TARGET_THEME) {
        tools_lab_show(gX_GUI_TEMPLATE_THEMLAB);
        s_themeLabPaired = 1;
        gX_TraceLog(gX_LOG_INFO, "Tools: themlab opened at runtime");
        return;
    }
    tools_open_guarded(GX_TOOLS_TARGET_THEME, tools_open_themlab_raw);
}

//opencode: material response gallery uses the same persistent canvas-2 audit
//   path as ThemeLab but does not open an ImGui window over the preview.
gX_I0 gX_Tools_OpenMaterials_Runtime(gX_I0) {
    tools_lab_show(gX_GUI_TEMPLATE_MATERIALSLAB);
    gX_TraceLog(gX_LOG_INFO, "Tools: materials lab opened at runtime");
}

//opencode: shader experiment gallery — same canvas-2 audit path as Materials.
gX_I0 gX_Tools_OpenShaderLab_Runtime(gX_I0) {
    tools_lab_show(gX_GUI_TEMPLATE_SHADERLAB);
    gX_TraceLog(gX_LOG_INFO, "Tools: shader lab opened at runtime");
}

//opencode: wavetable editor — synth wavetable authoring (draw/generate,
//   preview, raw .f32 fixtures). Exclusive like the other runtime editors.
static gX_I0 tools_open_wavetable_raw(gX_I0) {
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(maindata.masterIndex);
    extern gX_I0 gX_Tools_Wavetable_Reset(gX_I0);
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(0);
    gX_Tools_Wavetable_Reset();
    gX_Tools_ClearRuntimeFlags();
    s_runtimeWavetable = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: wavetable editor opened at runtime");
}

gX_I0 gX_Tools_OpenWavetable_Runtime(gX_I0) {
    tools_open_guarded(GX_TOOLS_TARGET_WAVETABLE, tools_open_wavetable_raw);
}

//ai: synth lab — playable demo synth with LMMS key rows, tuning and patches.
static gX_I0 tools_open_synth_raw(gX_I0) {
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(maindata.masterIndex);
    extern gX_I0 gX_Tools_Synth_Reset(gX_I0);
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(0);
    gX_Tools_ClearRuntimeFlags();
    gX_Tools_Synth_Reset();
    s_runtimeSynth = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: synth lab opened at runtime");
}

gX_I0 gX_Tools_OpenSynth_Runtime(gX_I0) {
    tools_open_guarded(GX_TOOLS_TARGET_SYNTH, tools_open_synth_raw);
}

//opencode: textwriter editor — line/tag/choice authoring over the live
//   writer with scene preview. Exclusive like the other runtime editors.
static gX_I0 tools_open_textwriter_raw(gX_I0) {
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(maindata.masterIndex);
    extern gX_I0 gX_Tools_Textwriter_Reset(gX_I0);
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(0);
    gX_Tools_Textwriter_Reset();
    gX_Tools_ClearRuntimeFlags();
    s_runtimeTextwriter = 1;
    tools_host_open();
    gX_TraceLog(gX_LOG_INFO, "Tools: textwriter editor opened at runtime");
}

gX_I0 gX_Tools_OpenTextwriter_Runtime(gX_I0) {
    tools_open_guarded(GX_TOOLS_TARGET_TEXTWRITER, tools_open_textwriter_raw);
}

//ai: physics editor — sandbox/applier tuning with JSON presets; routes to
//   the physics scene (the tuning target) like the textwriter editor.
static gX_I0 tools_open_physics_raw(gX_I0) {
    gX_Tools_Session_Capture();
    extern gX_I0 gX_Tools_Physics_Reset(gX_I0);
#if gX_ENABLE_RENDERER == 1
    if (maindata.masterIndex != gX_SCENE_PHYSICS) {
        gX_GUI_Focus_Clear();
        gX_MainData_Switch(gX_SCENE_PHYSICS);
        gX_Tools_Session_SceneSwitch(gX_SCENE_PHYSICS);
    }
#endif
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(0);
    gX_Tools_Physics_Reset();
    gX_Tools_ClearRuntimeFlags();
    s_runtimePhysics = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: physics editor opened at runtime");
}

gX_I0 gX_Tools_OpenPhysics_Runtime(gX_I0) {
    tools_open_guarded(GX_TOOLS_TARGET_PHYSICS, tools_open_physics_raw);
}

//opencode: camera rail editor — the rail lives in the gx_shell module
//   (docs/editors.md placement decision), so the exe opener only checks the
//   module and flips the flag the module's tools-draw hook reads.
static gX_I0 tools_open_rail_raw(gX_I0) {
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(maindata.masterIndex);
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(0);
    gX_Tools_ClearRuntimeFlags();
    s_runtimeRail = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: rail editor opened at runtime");
}

gX_I0 gX_Tools_OpenRail_Runtime(gX_I0) {
    if (!gX_Module_ToolsAvailable()) {
        gX_TraceLog(gX_LOG_WARNING,
            "Tools: camera rail editor needs the gx_shell module (docs/dynamic_modules.md)");
        return;
    }
    tools_open_guarded(GX_TOOLS_TARGET_RAIL, tools_open_rail_raw);
}

//opencode: background editor — focused background authoring; routes to the
//   --background scene (the preview surface), mirroring the physics editor.
static gX_I0 tools_open_background_raw(gX_I0) {
    gX_Tools_Session_Capture();
#if gX_ENABLE_RENDERER == 1
    if (maindata.masterIndex != gX_SCENE_RENDERER_BACKGROUND) {
        gX_GUI_Focus_Clear();
        gX_MainData_Switch(gX_SCENE_RENDERER_BACKGROUND);
        gX_Tools_Session_SceneSwitch(gX_SCENE_RENDERER_BACKGROUND);
    }
#endif
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(0);
    gX_Tools_ClearRuntimeFlags();
    s_runtimeBackground = 1;
    tools_host_open();
    gX_TraceLog(gX_LOG_INFO, "Tools: background editor opened at runtime");
}

gX_I0 gX_Tools_OpenBackground_Runtime(gX_I0) {
    tools_open_guarded(GX_TOOLS_TARGET_BACKGROUND, tools_open_background_raw);
}

//opencode: sky editor — look parameters + the ephemeris clock; routes to the
//   sky scene (the preview surface).
static gX_I0 tools_open_sky_raw(gX_I0) {
    gX_Tools_Session_Capture();
#if gX_ENABLE_RENDERER == 1
    if (maindata.masterIndex != gX_SCENE_RENDERER_SKY) {
        gX_GUI_Focus_Clear();
        gX_MainData_Switch(gX_SCENE_RENDERER_SKY);
        gX_Tools_Session_SceneSwitch(gX_SCENE_RENDERER_SKY);
    }
#endif
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(0);
    gX_Tools_ClearRuntimeFlags();
    s_runtimeSky = 1;
    tools_host_open();
    gX_TraceLog(gX_LOG_INFO, "Tools: sky editor opened at runtime");
}

gX_I0 gX_Tools_OpenSky_Runtime(gX_I0) {
    tools_open_guarded(GX_TOOLS_TARGET_SKY, tools_open_sky_raw);
}

gX_I0 gX_Tools_Close_Runtime(gX_I0) {
    extern gX_I0 gX_Tools_Editor_ClearEditLock(gX_I0);
    extern gX_I0 gX_Tools_Editor_SoloRestore(gX_I0);
    extern gX_I0 gX_Tools_Wavetable_Shutdown(gX_I0);
    extern gX_I0 gX_Tools_Synth_Shutdown(gX_I0);
    extern gX_I0 gX_Tools_Physics_Shutdown(gX_I0);
    //ai: v0.44.1 — close the paired Theme Lab and any active GUI lab before
    //   flags reset, otherwise the preview canvas stays visible.
    tools_close_theme_runtime();
    if (gui.auditTemplateID >= gX_GUI_TEMPLATE_THEMLAB
        && gui.auditTemplateID <= gX_GUI_TEMPLATE_SHADERLAB)
        tools_lab_hide(gui.auditTemplateID);
    tools_cancel_deferred_editor_open();
    gX_EditorModal_Close((const gX_I8 *)"gfx.close");
    gX_Tools_Editor_ClearEditLock();
    gX_Tools_Editor_SoloRestore();
    gX_Tools_Wavetable_Shutdown();
    gX_Tools_Synth_Shutdown();
    gX_Tools_Physics_Shutdown();
    //opencode: do not leave runtime camera binds or captured cursor owners
    //   behind after closing tools.
    input.toolCameraInputEnabled = 0;
    gX_Cursor_Pop("gfx-freecam");
    gX_Cursor_Pop("physics-freecam");
    s_runtimeEditor = 0;
    s_runtimeTheme = 0;
    s_runtimeGfx = 0;
    s_runtimeScript = 0;
    s_runtimeWavetable = 0;
    s_runtimeSynth = 0;
    s_runtimeTextwriter = 0;
    s_runtimePhysics = 0;
    s_runtimeRail = 0;
    s_runtimeBackground = 0;
    s_runtimeSky = 0;
    //ai: the workspace tab strip is editor chrome; hide it when the last
    //   runtime editor closes instead of leaving a "No editor" toolbar.
    {
        extern gX_I0 gX_EditorHost_SetOpen(gX_I1);
        gX_EditorHost_SetOpen(0);
    }
    //opencode: drop host panel insets so the next dock starts from the defaults.
    gX_GUI_Viewport_SetLeftInset(0.0f);
    gX_GUI_Viewport_SetRightInset(0.0f);
    gX_GUI_Viewport_SetTopInset(0.0f);
    gX_TraceLog(gX_LOG_INFO, "Tools: runtime tools closed");
}

GX_TOOLS_NOINLINE gX_I0 gX_Tools_Close_Editor(gX_I0) {
    gX_I32 editorId = gX_Tools_ActiveEditorId();
    gX_Tools_Close_Runtime();
    gX_Tools_Session_End(editorId);
}

GX_TOOLS_NOINLINE gX_I1 gX_Tools_RequestClose(gX_I0) {
    if (!gX_Tools_RuntimeActive()) return 0;
    extern gX_I0 gX_EditorHost_EnsureCommands(gX_I0);
    gX_EditorHost_EnsureCommands();
    if (!gX_EditorCloseGuard_CanClose()) return 1;
    gX_Tools_Close_Editor();
    return 1;
}

#ifndef GX_LEAN_RELEASE
gX_I0 gX_Tools_Test_ScheduleDeferredEditorOpen(const gX_I8 *path) {
    tools_cancel_deferred_editor_open();
    if (!path || !path[0]) return;
    snprintf((char *)s_editorPendingPath, sizeof(s_editorPendingPath), "%s",
        (const char *)path);
    s_editorOpenPending = 1;
}
gX_I1 gX_Tools_Test_DeferredEditorOpenPending(gX_I0) {
    return s_editorOpenPending;
}
#endif
gX_I1 *gX_Tools_RuntimeEditorFlag(gX_I0) { return &s_runtimeEditor; }
gX_I1 *gX_Tools_RuntimeThemeFlag(gX_I0) { return &s_runtimeTheme; }
gX_I1 *gX_Tools_RuntimeGfxFlag(gX_I0) { return &s_runtimeGfx; }
gX_I1 *gX_Tools_RuntimeScriptFlag(gX_I0) { return &s_runtimeScript; }
gX_I1 *gX_Tools_RuntimeWavetableFlag(gX_I0) { return &s_runtimeWavetable; }
gX_I1 *gX_Tools_RuntimeSynthFlag(gX_I0) { return &s_runtimeSynth; }
gX_I1 *gX_Tools_RuntimeTextwriterFlag(gX_I0) { return &s_runtimeTextwriter; }
gX_I1 *gX_Tools_RuntimePhysicsFlag(gX_I0) { return &s_runtimePhysics; }
gX_I1 *gX_Tools_RuntimeRailFlag(gX_I0) { return &s_runtimeRail; }
gX_I1 *gX_Tools_RuntimeBackgroundFlag(gX_I0) { return &s_runtimeBackground; }
gX_I1 *gX_Tools_RuntimeSkyFlag(gX_I0) { return &s_runtimeSky; }

//ai: scripting debugger — opens the ImGui panel (drawn by the gx_shell
//   module; the default build gets a hint instead).
static gX_I0 tools_open_script_raw(gX_I0) {
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(maindata.masterIndex);
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(0);
    gX_Tools_ClearRuntimeFlags();
    s_runtimeScript = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: scripting debugger opened at runtime");
}

gX_I0 gX_Tools_OpenScript_Runtime(gX_I0) {
    if (!gX_Module_ToolsAvailable()) {
        gX_TraceLog(gX_LOG_WARNING,
            "Tools: scripting debugger needs the gx_shell module (docs/dynamic_modules.md)");
        return;
    }
    tools_open_guarded(GX_TOOLS_TARGET_SCRIPT, tools_open_script_raw);
}

//opencode: gfx editor — third tool. Exclusive like the theme editor
//   (one dock panel at a time); edits live GFX state, needs no path.
static gX_I0 tools_open_gfx_raw(gX_I0) {
    gX_Tools_Session_Capture();
    gX_Tools_Session_SceneSwitch(maindata.masterIndex);
    extern gX_I0 gX_Tools_Gfx_Open(gX_I0);
    gX_GUI_Load_ImGui();
    gX_Tools_SetImGuiThemeMode(0);
    gX_Tools_Gfx_Open();
    gX_Tools_ClearRuntimeFlags();
    s_runtimeGfx = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: GFX editor opened at runtime");
}

gX_I0 gX_Tools_OpenGfx_Runtime(gX_I0) {
    tools_open_guarded(GX_TOOLS_TARGET_GFX, tools_open_gfx_raw);
}
