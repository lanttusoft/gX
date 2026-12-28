/**********************************************************************************************
*
*   [gX: src/tools/editor/editor.cpp]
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

//opencode: v0.4.0 — gX Tools suite, first tool: GUI editor. Immediate-mode
//   ImGui panels over a live gX canvas (built from a markup template).
//   The chrome runs on ImGui so the editor does not depend on the gX GUI
//   system being finished — the canvas being edited IS the real gX canvas.
//   Write-through edits mutate the live element structs directly (the same
//   pattern guieditor.c proved: no target-canvas refresh while editing, so
//   bound pointers stay valid). SAVE snapshots the live canvas into the
//   markup schema and writes the file; the markup hot-reload picks it up.
extern "C" {
#include "../../gui/gui.h"
#include "../../gui/canvas.h"
#include "../../gui/enum.h"
#include "../../gui/markup.h"
#include "../../gui/element/element.h"
#include "../../gui/element/struct.h"
#include "../../main.h"
#include "../../input.h"
#include "../../common/log.h"
#include "../../settings.h"
#include "../../common/utils.h"
#include "../../gxmath/constants.h"
}

#include "../imgui/imgui.h"
#include "../tools.h"
#include "../tools_ui_id.h"
#include "editor_input.h"

extern "C" gX_I0 gX_Tools_ImGui_AccessibilityMenu(gX_I0);
extern "C" gX_I0 gX_EditorHost_CloseDecision(const gX_I8 *label);
extern "C" gX_I1 gX_EditorHost_IsOpen(gX_I0);
extern "C" gX_I0 gX_EditorHost_SetOpen(gX_I1 open);
extern "C" gX_I1 gX_Tools_ImGui_PointerOwnedAt(gX_F32 screenX, gX_F32 screenY);
extern "C" gX_I0 gX_Tools_ImGui_ResetDocumentInput(gX_I0);
extern "C" gX_I0 gX_Tools_NotifyMarkupBuild(gX_I32 canvasIndex, gX_I32 templateID,
    gX_U32 currentGeneration, gX_I1 success);
extern "C" gX_I0 gX_Tools_NotifyCanvasClear(gX_I32 canvasIndex);
extern "C" gX_I32 gX_GUI_Template_Dispatch(gX_I32 id, gX_I32 canvasIndex);

#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <unistd.h>

static gX_I32 s_targetCanvas = 0;
//opencode: generation-checked editor identity. Slot indices alone are unsafe
//   because canvas heaps reuse removed slots during rebuilds.
typedef struct gX_Tools_Editor_Handle {
    gX_I32 canvasIndex;
    gX_U32 elementIndex;
    gX_U32 generation;
} gX_Tools_Editor_Handle;
static gX_Tools_Editor_Handle s_selection = { -1, 0, 0 };
static gX_I32 s_pendingSelect = -1;
//[ai: idea=GX-I300, reason="outline uses the compact geometry the canvas painted this frame, not post-panel mutations"]
typedef struct gX_Tools_EditorVisual {
    gX_Rectangle rect;
    gX_F32 scaleX, scaleY, angle;
    gX_I1 textured;
    gX_I1 hidden;
} gX_Tools_EditorVisual;
static gX_Tools_EditorVisual s_paintedVisual;
static gX_Tools_Editor_Handle s_paintedHandle = { -1, 0, 0 };
static gX_I1 s_paintedValid = 0;
static gX_GUI_Element *tools_selection_resolve(gX_GUI_Canvas *canvas);
static gX_I0 tools_visual_from_element(const gX_GUI_Element *el,
    gX_Tools_EditorVisual *visual) {
    if (!visual) return;
    memset(visual, 0, sizeof(*visual));
    if (!el) return;
    visual->rect = el->rect;
    gX_F32 sx = 1.0f, sy = 1.0f;
    if (isfinite(el->params.scale.x) && fabsf(el->params.scale.x) > 0.0001f)
        sx = el->params.scale.x;
    if (isfinite(el->params.scale.y) && fabsf(el->params.scale.y) > 0.0001f)
        sy = el->params.scale.y;
    visual->scaleX = sx;
    visual->scaleY = sy;
    visual->angle = (el->textures.amount > 0 && isfinite(el->params.angle))
        ? el->params.angle : 0.0f;
    visual->textured = el->textures.amount > 0 ? 1 : 0;
    visual->hidden = (el->stateRendering.RECT_NO_DRAW
        || el->color.a == 0) ? 1 : 0;
}
static gX_I0 tools_capture_painted_selection(gX_GUI_Canvas *canvas) {
    s_paintedValid = 0;
    gX_GUI_Element *el = tools_selection_resolve(canvas);
    if (!el) return;
    tools_visual_from_element(el, &s_paintedVisual);
    s_paintedHandle = s_selection;
    s_paintedValid = 1;
}
static gX_I1 tools_painted_visual(gX_GUI_Canvas *canvas,
    gX_Tools_EditorVisual *visual) {
    gX_GUI_Element *live = tools_selection_resolve(canvas);
    if (!live) return 0;
    if (s_paintedValid
        && s_selection.canvasIndex == s_paintedHandle.canvasIndex
        && s_selection.elementIndex == s_paintedHandle.elementIndex
        && s_selection.generation == s_paintedHandle.generation) {
        *visual = s_paintedVisual;
        return 1;
    }
    tools_visual_from_element(live, visual);
    return 1;
}
//ai: v0.45.0 — locked-by-default preview. The canvas view is editor-local and
//   restored on close; locked mode only pans/zooms, never moves elements.
static gX_I1 s_canvasUnlocked = 0;
static gX_F32 s_viewZoom = 1.0f;
static gX_F32v2 s_viewPan = {0.0f, 0.0f};
static gX_F32v2 s_savedCanvasOffset = {0.0f, 0.0f};
static gX_F32v2 s_savedCanvasScale = {1.0f, 1.0f};
static gX_I1 s_viewSaved = 0;
static gX_U32 s_viewCanvasGeneration = 0;
static gX_I1 s_panOwned = 0;
static gX_I1 s_panMoved = 0;
//ai: v0.44.1 — ignore the mouse press that opened the editor; arm canvas
//   gestures only after a release, then require a fresh press.
static gX_I1 s_canvasArmed = 0;
static gX_I1 s_pressCaptured = 0; //opencode: press-routing — gesture started on ImGui
static gX_I1 s_editorOpened = 0;
//[ai: idea=GX-I297, reason="track unsaved GUI document mutations for the shared close-guard registry"]
static gX_I1 s_guiDirty = 0;
static gX_I32 s_dragMode = 0;
static gX_I32 s_dragSel = -1;
static gX_I1 s_dragUndoPushed = 0;
static gX_I1 s_dragMoved = 0;
static gX_F32v2 s_dragStartMouse;
static gX_Rectangle s_dragStartRect;
//[ai: idea=GX-I299, reason="one undo snapshot per property-widget edit gesture, committed only on change"]
static ImGuiID s_propertyEditGesture = 0;
static gX_I1 s_confirmOverwrite = 0;
//[ai: idea=GX-I294, reason="surface refused saves and keep the modal state explicit"]
static gX_I8 s_saveError[256] = { 0 };
static gX_I1 s_saveErrorOpen = 0;
static gX_I8 s_markupPath[256] = { 0 };
static gX_I8 s_savePath[256] = { 0 };
static gX_I8 s_pendingSave[256] = { 0 };
static gX_I8 s_overwriteDestination[256] = { 0 };
static gX_U32 s_overwriteEpoch = 0;
static gX_U32 s_documentEpoch = 0;
static gX_I32 s_reloadPendingCanvas = -1;
static gX_U32 s_reloadBaseGeneration = 0;
static gX_I1 s_reloadConfirmed = 0;
static gX_U32 s_reloadConfirmedGeneration = 0;
static gX_I1 s_documentAuthored = 0;
static gX_I1 s_reloadRequireSource = 0;
static gX_I8 s_reloadSourcePath[256] = { 0 };
static gX_I1 s_reloadSourceChecked = 0;
static gX_I1 s_reloadSourceMatched = 0;
static gX_U32 s_reloadSourceGeneration = 0;
static gX_I1 s_openDocumentPending = 0;
static gX_I32 s_openDocumentExpectedTemplate = -2;
static gX_U32 s_initialBuildGeneration = 0;
static gX_I32 s_initialBuildCanvas = -1;
static gX_I32 s_pendingAdd = -1;
static gX_I32 s_pendingRemove = -1;
static gX_I32 s_pendingUndo = 0;
static gX_I32 s_pendingRedo = 0;
static gX_I1 s_confirmRemove = 0;

//[ai: idea=GX-I348, reason="editor target resolution requires a live USED canvas slot"]
static gX_GUI_Canvas *tools_live_canvas(gX_I32 index) {
    if (index < 0 || (gX_U32)index >= gui.canvases.amount
        || !gui.canvases.data || !gui.canvases.meta
        || !gui.canvases.meta[index].USED) return NULL;
    return (gX_GUI_Canvas *)gui.canvases.data + index;
}

static gX_I0 tools_clear_reload_pending(gX_I0) {
    s_reloadPendingCanvas = -1;
    s_reloadBaseGeneration = 0;
    s_reloadConfirmed = 0;
    s_reloadConfirmedGeneration = 0;
    s_reloadRequireSource = 0;
    s_reloadSourcePath[0] = '\0';
    s_reloadSourceChecked = 0;
    s_reloadSourceMatched = 0;
    s_reloadSourceGeneration = 0;
}

static gX_I0 tools_clear_initial_build(gX_I0) {
    s_openDocumentPending = 0;
    s_openDocumentExpectedTemplate = -2;
    s_initialBuildGeneration = 0;
    s_initialBuildCanvas = -1;
}
static gX_I0 tools_invalidate_document_authority(gX_I0);

static gX_I0 tools_clear_pending_ops(gX_I0) {
    s_pendingAdd = -1;
    s_pendingRemove = -1;
    s_pendingUndo = 0;
    s_pendingRedo = 0;
    s_pendingSave[0] = '\0';
    s_pendingSelect = -1;
}

static gX_I0 tools_clear_overwrite_modal(gX_I0) {
    s_confirmOverwrite = 0;
    s_overwriteDestination[0] = '\0';
    s_overwriteEpoch = 0;
}

static gX_I0 tools_advance_document_epoch(gX_I0) {
    s_documentEpoch++;
    s_confirmRemove = 0;
    tools_clear_overwrite_modal();
    gX_Tools_ImGui_ResetDocumentInput();
}

static gX_I0 tools_mark_dirty(gX_I0) {
    if (s_reloadPendingCanvas == s_targetCanvas) {
        tools_clear_reload_pending();
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: deferred reload cancelled by document edit canvas=%d",
            s_targetCanvas);
    }
    if (s_openDocumentPending) {
        tools_clear_initial_build();
        tools_invalidate_document_authority();
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: initial markup attachment abandoned by edit canvas=%d",
            s_targetCanvas);
    } else if (s_initialBuildGeneration || s_initialBuildCanvas >= 0) {
        tools_clear_initial_build();
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: initial markup build authority cancelled canvas=%d",
            s_targetCanvas);
    }
    if (s_guiDirty) return;
    s_guiDirty = 1;
    gX_TraceLog(gX_LOG_INFO, "Tools: GUI editor modified");
}

static gX_I0 tools_selection_clear(gX_I0) {
    s_selection.canvasIndex = -1;
    s_selection.elementIndex = 0;
    s_selection.generation = 0;
}

static gX_GUI_Element *tools_selection_resolve(gX_GUI_Canvas *canvas) {
    gX_GUI_Element *element = NULL;
    if (!canvas || s_selection.canvasIndex != s_targetCanvas
        || s_selection.elementIndex >= canvas->elements.amount
        || !canvas->elements.data || !canvas->elements.meta
        || !canvas->elements.meta[s_selection.elementIndex].USED) {
        if (s_selection.canvasIndex >= 0) tools_selection_clear();
        return NULL;
    }
    element = &((gX_GUI_Element *)canvas->elements.data)[s_selection.elementIndex];
    if (element->id != s_selection.elementIndex
        || element->generation != s_selection.generation) {
        tools_selection_clear();
        return NULL;
    }
    return element;
}

static gX_I32 tools_selection_index(gX_GUI_Canvas *canvas) {
    return tools_selection_resolve(canvas)
        ? (gX_I32)s_selection.elementIndex : -1;
}

static gX_I0 tools_selection_set(gX_GUI_Canvas *canvas, gX_I32 index) {
    gX_GUI_Element *element = NULL;
    tools_selection_clear();
    if (!canvas || index < 0 || (gX_U32)index >= canvas->elements.amount
        || !canvas->elements.data || !canvas->elements.meta
        || !canvas->elements.meta[index].USED) return;
    element = &((gX_GUI_Element *)canvas->elements.data)[index];
    if (element->id != (gX_U32)index || element->generation == 0) return;
    s_selection.canvasIndex = s_targetCanvas;
    s_selection.elementIndex = (gX_U32)index;
    s_selection.generation = element->generation;
}

//opencode: toolbar add-type — file scope so the toolbar row and the Actions
//   section share one selection (was a function-static inside Actions).
static gX_I32 s_addTypeIdx = 0;
static gX_I0 tools_solo_restore(gX_GUI_Canvas *canvas);
//[ai: idea=GX-I294] history is bound to a canvas + build generation.
static gX_I0 tools_history_clear(gX_I0);
static gX_I0 tools_invalidate_document_authority(gX_I0);
//opencode: edit lock — the target canvas's elements stay inert while the
//   editor is open (no hover/press/drag/click visuals, sounds, actions).
//   Lock lives on the canvas (survives heap realloc); cleared on retarget
//   (old canvas), editor close, and runtime close.
static gX_I0 tools_edit_lock_set(gX_I32 idx) {
    for (gX_I32 ci = 0; ci < 8; ci++) {
        gX_GUI_Canvas *c = tools_live_canvas(ci);
        if (!c) continue;
        if (ci == idx) {
            c->editLock = 1;
            for (gX_U32 ei = 0; ei < c->elements.amount; ei++)
                (&((gX_GUI_Element *)c->elements.data)[ei])->state.FOCUSED = false;
        } else if (c->editLock) {
            c->editLock = 0;
        }
    }
}
static gX_I0 tools_edit_lock_clear(gX_I0) {
    for (gX_I32 ci = 0; ci < 8; ci++) {
        gX_GUI_Canvas *c = tools_live_canvas(ci);
        if (c) c->editLock = 0;
    }
}
extern "C" gX_I1 gX_Tools_Editor_CloseGuard(gX_I0);
extern "C" gX_I1 gX_Tools_Editor_CloseGuard(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag()) return 1;
    if (!s_guiDirty) return 1;
    gX_EditorHost_CloseDecision((const gX_I8 *)"GUI editor");
    return 0;
}

extern "C" gX_I0 gX_Tools_Editor_ClearEditLock(gX_I0) {
    tools_edit_lock_clear();
    tools_history_clear();
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    tools_solo_restore(canvas);
    if (s_viewSaved && canvas
        && s_viewCanvasGeneration == canvas->buildGeneration) {
        canvas->canvasOffset = s_savedCanvasOffset;
        canvas->canvasScale = s_savedCanvasScale;
    }
    s_viewSaved = 0;
    s_viewCanvasGeneration = 0;
    tools_clear_reload_pending();
    tools_invalidate_document_authority();
    tools_clear_initial_build();
    tools_advance_document_epoch();
    s_viewZoom = 1.0f;
    s_viewPan = (gX_F32v2){0.0f, 0.0f};
    s_panOwned = 0;
    s_panMoved = 0;
    s_canvasUnlocked = 0;
    s_editorOpened = 0;
    s_guiDirty = 0;
    s_propertyEditGesture = 0;
    s_dragMode = 0;
    s_dragUndoPushed = 0;
    s_dragMoved = 0;
    s_dragSel = -1;
    s_canvasArmed = 0;
    s_pressCaptured = 0;
    tools_selection_clear();
}
extern "C" gX_I0 gX_Tools_Editor_SoloRestore(gX_I0) {
    tools_solo_restore(tools_live_canvas(s_targetCanvas));
}
//opencode: v0.6.3 — studio toggles (View menu). Snap gates tools_grid;
//   overlay gates the selection+handles foreground pass.
//opencode: grid draws the 8px snap lattice (+drag guides); independent of
//   snap so the lattice can stay as a ruler with snapping off.
static gX_I1 s_snapOn = 1;
static gX_I1 s_gridOn = 1;
static gX_I1 s_overlayOn = 1;
//opencode: isolate selection — solo shows only the selected element (answer
//   "what does it draw by itself" under overlapping siblings). Stash holds
//   the siblings' DRAW flags; restored on toggle-off, selection/canvas
//   change (re-stashed), and editor close.
static gX_I1 s_soloOn = 0;
//ai: deferred-open trace pin — the markup route must expose named elements
//   to the tree, not placeholder UNKNOWN rows.
static gX_I1 s_treeTraced = 0;
static gX_I1 *s_soloStash = 0;
static gX_U32 s_soloAmount = 0;
static gX_I32 s_soloSel = -2;
static gX_I32 s_soloCanvas = -1;
static gX_U32 s_soloCanvasGeneration = 0;
//[ai: idea=GX-I348, reason="a solo stash is valid only for the canvas revision it captured"]
static gX_I0 tools_solo_drop(gX_I0) {
    if (s_soloStash) {
        free(s_soloStash);
        s_soloStash = 0;
    }
    s_soloAmount = 0;
    s_soloSel = -2;
    s_soloCanvas = -1;
    s_soloCanvasGeneration = 0;
}
static gX_I0 tools_solo_restore(gX_GUI_Canvas *canvas) {
    if (s_soloStash) {
        if (s_targetCanvas != s_soloCanvas) {
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR_SYSTEM: solo stash dropped target=%d owner=%d",
                s_targetCanvas, s_soloCanvas);
            tools_solo_drop();
            return;
        }
        gX_GUI_Canvas *owner = tools_live_canvas(s_soloCanvas);
        if (!owner) {
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR_SYSTEM: solo stash dropped owner-missing canvas=%d",
                s_soloCanvas);
            tools_solo_drop();
            return;
        }
        canvas = owner;
        if (!canvas || canvas->buildGeneration != s_soloCanvasGeneration) {
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR_SYSTEM: solo stash dropped canvas=%d generation=%u ownerGeneration=%u",
                s_soloCanvas, canvas ? canvas->buildGeneration : 0u,
                s_soloCanvasGeneration);
            tools_solo_drop();
            return;
        }
    }
    if (!s_soloStash || !canvas) {
        tools_solo_drop();
        return;
    }
    if (canvas->elements.meta) {
        for (gX_U32 ei = 0; ei < canvas->elements.amount && ei < s_soloAmount; ei++)
            canvas->elements.meta[ei].DRAW = s_soloStash[ei] ? true : false;
    }
    tools_solo_drop();
}
static gX_I0 tools_solo_apply(gX_GUI_Canvas *canvas) {
    gX_I32 selectionIndex = tools_selection_index(canvas);
    if (!s_soloOn || !canvas || selectionIndex < 0) {
        tools_solo_restore(canvas);
        return;
    }
    if (s_soloStash
        && ((s_soloSel != selectionIndex) || (s_soloCanvas != s_targetCanvas)
            || (s_soloAmount != canvas->elements.amount)
            || (s_soloCanvasGeneration != canvas->buildGeneration))) {
        tools_solo_restore(canvas);
    }
    if (!s_soloStash) {
        s_soloStash = (gX_I1 *)malloc(sizeof(gX_I1) * canvas->elements.amount);
        if (!s_soloStash) return;
        for (gX_U32 ei = 0; ei < canvas->elements.amount; ei++)
            s_soloStash[ei] = canvas->elements.meta[ei].DRAW ? 1 : 0;
        s_soloAmount = canvas->elements.amount;
        s_soloSel = selectionIndex;
        s_soloCanvas = s_targetCanvas;
        s_soloCanvasGeneration = canvas->buildGeneration;
    }
    for (gX_U32 ei = 0; ei < canvas->elements.amount; ei++)
        canvas->elements.meta[ei].DRAW = ((gX_I32)ei == selectionIndex) ? true : false;
}

//[ai: idea=GX-I295, reason="one validated retarget owns old preview restore, lock transfer and new view capture"]
static gX_I1 tools_retarget_canvas(gX_I32 canvasIndex) {
    if (s_editorOpened && s_guiDirty && canvasIndex != s_targetCanvas) {
        gX_TraceLog(gX_LOG_WARNING,
            "Tools: canvas retarget blocked=dirty target=%d", canvasIndex);
        return 0;
    }
    if (canvasIndex < 0 || canvasIndex >= 8) return 0;
    gX_GUI_Canvas *next = tools_live_canvas(canvasIndex);
    if (!next) return 0;
    gX_GUI_Canvas *old = tools_live_canvas(s_targetCanvas);
    tools_solo_restore(old);
    if (old && s_editorOpened && s_viewSaved
        && s_viewCanvasGeneration == old->buildGeneration) {
        old->canvasOffset = s_savedCanvasOffset;
        old->canvasScale = s_savedCanvasScale;
    }
    if (canvasIndex != s_targetCanvas) {
        //[ai: idea=GX-I299, reason="a retargeted canvas is not the opened markup document; require explicit export"]
        tools_invalidate_document_authority();
        s_documentAuthored = 0;
        gX_TraceLog(gX_LOG_INFO,
            "Tools: retarget cleared save destination for canvas=%d",
            canvasIndex);
    } else {
        tools_clear_overwrite_modal();
    }
    tools_clear_reload_pending();
    tools_clear_initial_build();
    tools_clear_pending_ops();
    tools_advance_document_epoch();
    s_targetCanvas = canvasIndex;
    s_savedCanvasOffset = next->canvasOffset;
    s_savedCanvasScale = next->canvasScale;
    s_viewSaved = 1;
    s_viewCanvasGeneration = next->buildGeneration;
    s_viewZoom = 1.0f;
    s_viewPan = (gX_F32v2){0.0f, 0.0f};
    s_panOwned = 0;
    s_panMoved = 0;
    tools_history_clear();
    tools_selection_clear();
    s_dragMode = 0;
    s_dragSel = -1;
    s_dragMoved = 0;
    s_dragUndoPushed = 0;
    s_canvasArmed = 0;
    s_pressCaptured = 0;
    tools_edit_lock_set(canvasIndex);
    return 1;
}
//opencode: v0.6.6 — usability: tree filter, help window (first-open),
//   remove-confirm + save-overwrite confirm state.
static gX_I8 s_treeFilter[64] = { 0 };
static gX_I1 s_helpOpen = 0;
//opencode: v0.6.6 — first-run tour (0..4 steps, -1 off). Auto-opens when
//   settings.edTourSeen is false; Skip/Finish/X persists seen+dirty.
static gX_I32 s_tourStep = -1;


static gX_I0 tools_save_request(gX_I0);
//[ai: idea=GX-I294] history is bound to a canvas + build generation.
static gX_I0 tools_history_clear(gX_I0);

//=============================================================================
// undo/redo — value-mutation snapshots (move/resize/property edits).
//   Structural ops (add/remove/duplicate) are NOT undoable: the element
//   heap is slot-based (meta[] USED flags), so slot count changes cannot be
//   restored by a data memcpy without meta surgery.
//=============================================================================

//opencode: v0.6.7 — DEEP snapshots (structural undo). Captures heap meta
//   + element bytes + every sub-module heap (13 per element) generically.
//   Restores teardown current sub-heaps (seen-list guards pre-existing
//   duplicate aliasing) then deep-restores. Unifies value + structural undo.
typedef struct gX_Tools_EditorSubSnap {
    gX_U32 amount, blockSize, max;
    gX_U8  *data;
    gX_U8  *meta;
} gX_Tools_EditorSubSnap;

#define GX_TOOLS_EDITOR_SUBHEAPS 13

static gX_Heap *tools_element_sub(gX_GUI_Element *el, gX_I32 k) {
    switch (k) {
        case 0: return &el->animations;
        case 1: return &el->attributes;
        case 2: return &el->colors;
        case 3: return &el->datas;
        case 4: return &el->layouts;
        case 5: return &el->models;
        case 6: return &el->shaders;
        case 7: return &el->shapes;
        case 8: return &el->sounds;
        case 9: return &el->texts;
        case 10: return &el->textures;
        case 11: return &el->timers;
        default: return &el->textinputs;
    }
}

typedef struct gX_Tools_EditorSnap {
    //[ai: idea=GX-I294, reason="history entries are valid only for their canvas revision"]
    gX_I32   canvasIndex;
    gX_U32   buildGeneration;
    gX_U8   *data;         // elements bytes (amount*blockSize)
    gX_U8   *meta;         // heap meta bytes (amount*sizeof(Meta))
    gX_U32   amount;
    gX_U32   blockSize;
    gX_Tools_EditorSubSnap *subs;  // amount*13 (null data/meta when empty)
} gX_Tools_EditorSnap;

static gX_I0 tools_element_sub_free(gX_GUI_Element *element) {
    if (!element) return;
    for (gX_I32 k = 0; k < GX_TOOLS_EDITOR_SUBHEAPS; k++) {
        gX_Heap *h = tools_element_sub(element, k);
        if (h->data) free(h->data);
        if (h->meta) free(h->meta);
        *h = (gX_Heap){0};
    }
}

static gX_I1 tools_element_deep_copy(gX_GUI_Element *dst,
    const gX_GUI_Element *src) {
    if (!dst || !src) return 0;
    gX_U32 id = dst->id;
    gX_U32 generation = dst->generation;
    *dst = *src;
    dst->id = id;
    dst->generation = generation;
    for (gX_I32 k = 0; k < GX_TOOLS_EDITOR_SUBHEAPS; k++) {
        gX_Heap *dh = tools_element_sub(dst, k);
        const gX_Heap *sh = tools_element_sub((gX_GUI_Element *)src, k);
        dh->data = 0;
        dh->meta = 0;
        dh->amount = 0;
        dh->blockSize = sh->blockSize;
        dh->max = sh->amount;
        if (sh->amount == 0) continue;
        if (!sh->data || !sh->meta || sh->blockSize == 0) {
            tools_element_sub_free(dst);
            return 0;
        }
        size_t dataBytes = (size_t)sh->amount * sh->blockSize;
        size_t metaBytes = (size_t)sh->amount * sizeof(gX_Heap_Meta);
        dh->data = (gX_U8 *)malloc(dataBytes);
        dh->meta = (gX_Heap_Meta *)malloc(metaBytes);
        if (!dh->data || !dh->meta) {
            tools_element_sub_free(dst);
            return 0;
        }
        memcpy(dh->data, sh->data, dataBytes);
        memcpy(dh->meta, sh->meta, metaBytes);
        dh->amount = sh->amount;
    }
    return 1;
}

static gX_I0 tools_snap_free(gX_Tools_EditorSnap *s) {
    if (s->subs) {
        for (gX_U32 i = 0; i < s->amount * GX_TOOLS_EDITOR_SUBHEAPS; i++) {
            if (s->subs[i].data) free(s->subs[i].data);
            if (s->subs[i].meta) free(s->subs[i].meta);
        }
        free(s->subs);
    }
    free(s->data);
    free(s->meta);
    memset(s, 0, sizeof(*s));
}

//[ai: idea=GX-I294, reason="validated snapshot capture and transactional restore"]
static gX_I1 tools_snap_capture(gX_Tools_EditorSnap *s, gX_GUI_Canvas *canvas) {
    if (!s || !canvas) return 0;
    memset(s, 0, sizeof(*s));
    s->canvasIndex = s_targetCanvas;
    s->buildGeneration = canvas->buildGeneration;
    s->amount = canvas->elements.amount;
    s->blockSize = canvas->elements.blockSize;
    if (s->blockSize == 0 || s->amount > canvas->elements.max) return 0;
    if (s->amount > 0 && (!canvas->elements.data || !canvas->elements.meta)) return 0;
    if (s->amount > 0) {
        s->data = (gX_U8 *)malloc((size_t)s->amount * s->blockSize);
        s->meta = (gX_U8 *)malloc((size_t)s->amount * sizeof(gX_Heap_Meta));
        s->subs = (gX_Tools_EditorSubSnap *)calloc((size_t)s->amount * GX_TOOLS_EDITOR_SUBHEAPS, sizeof(gX_Tools_EditorSubSnap));
        if (!s->data || !s->meta || !s->subs) {
            tools_snap_free(s);
            return 0;
        }
        memcpy(s->data, canvas->elements.data, (size_t)s->amount * s->blockSize);
        memcpy(s->meta, canvas->elements.meta, (size_t)s->amount * sizeof(gX_Heap_Meta));
    }
    const gX_GUI_Element *elems = (const gX_GUI_Element *)canvas->elements.data;
    for (gX_U32 i = 0; i < s->amount; i++) {
        for (gX_I32 k = 0; k < GX_TOOLS_EDITOR_SUBHEAPS; k++) {
            const gX_Heap *sh = tools_element_sub((gX_GUI_Element *)&elems[i], k);
            gX_Tools_EditorSubSnap *d = &s->subs[i * GX_TOOLS_EDITOR_SUBHEAPS + k];
            if (sh->amount > sh->max
                || (sh->amount > 0 && (!sh->data || !sh->meta || sh->blockSize == 0))) {
                tools_snap_free(s);
                return 0;
            }
            d->amount = sh->amount;
            d->blockSize = sh->blockSize;
            d->max = sh->max;
            if (sh->amount > 0) {
                d->data = (gX_U8 *)malloc((size_t)sh->amount * sh->blockSize);
                d->meta = (gX_U8 *)malloc((size_t)sh->amount * sizeof(gX_Heap_Meta));
                if (!d->data || !d->meta) {
                    tools_snap_free(s);
                    return 0;
                }
                memcpy(d->data, sh->data, (size_t)sh->amount * sh->blockSize);
                memcpy(d->meta, sh->meta, (size_t)sh->amount * sizeof(gX_Heap_Meta));
            }
        }
    }
    return 1;
}

//[ai: idea=GX-I300, reason="solo visibility is transient view state and must not enter undo snapshots"]
static gX_I1 tools_snap_capture_document(gX_Tools_EditorSnap *s,
    gX_GUI_Canvas *canvas) {
    gX_I1 soloActive = (s_soloOn && s_soloStash
        && s_soloCanvas == s_targetCanvas) ? 1 : 0;
    if (soloActive) tools_solo_restore(canvas);
    gX_I1 ok = tools_snap_capture(s, canvas);
    if (soloActive) tools_solo_apply(canvas);
    return ok;
}

static gX_I0 tools_prepared_free(gX_Tools_EditorSubSnap *subs, gX_U32 amount) {
    if (!subs) return;
    for (gX_U32 i = 0; i < amount * GX_TOOLS_EDITOR_SUBHEAPS; i++) {
        free(subs[i].data);
        free(subs[i].meta);
    }
    free(subs);
}

static gX_I1 tools_snap_restore(const gX_Tools_EditorSnap *s, gX_GUI_Canvas *canvas) {
    if (!s || !canvas) return 0;
    if (s->canvasIndex != s_targetCanvas || s->buildGeneration != canvas->buildGeneration) return 0;
    if (s->blockSize == 0 || canvas->elements.blockSize != s->blockSize) return 0;
    if (s->amount > canvas->elements.max) return 0;
    if (s->amount > 0 && (!s->data || !s->meta || !s->subs)) return 0;
    gX_Tools_EditorSubSnap *prepared = NULL;
    if (s->amount > 0) {
        prepared = (gX_Tools_EditorSubSnap *)calloc(
            (size_t)s->amount * GX_TOOLS_EDITOR_SUBHEAPS,
            sizeof(gX_Tools_EditorSubSnap));
        if (!prepared) return 0;
        for (gX_U32 i = 0; i < s->amount; i++) {
            for (gX_I32 k = 0; k < GX_TOOLS_EDITOR_SUBHEAPS; k++) {
                const gX_Tools_EditorSubSnap *src = &s->subs[i * GX_TOOLS_EDITOR_SUBHEAPS + k];
                gX_Tools_EditorSubSnap *dst = &prepared[i * GX_TOOLS_EDITOR_SUBHEAPS + k];
                if (src->amount > src->max
                    || (src->amount > 0 && (!src->data || !src->meta || src->blockSize == 0))) {
                    tools_prepared_free(prepared, s->amount);
                    return 0;
                }
                dst->amount = src->amount;
                dst->blockSize = src->blockSize;
                dst->max = src->max;
                if (src->amount > 0) {
                    dst->data = (gX_U8 *)malloc((size_t)src->amount * src->blockSize);
                    dst->meta = (gX_U8 *)malloc((size_t)src->amount * sizeof(gX_Heap_Meta));
                    if (!dst->data || !dst->meta) {
                        tools_prepared_free(prepared, s->amount);
                        return 0;
                    }
                    memcpy(dst->data, src->data, (size_t)src->amount * src->blockSize);
                    memcpy(dst->meta, src->meta, (size_t)src->amount * sizeof(gX_Heap_Meta));
                }
            }
        }
    }
    gX_Heap replacement;
    gX_Heap_Zero(&replacement);
    replacement.blockSize = s->blockSize;
    replacement.max = canvas->elements.max;
    replacement.amount = s->amount;
    replacement.state.UPDATE_ALL = canvas->elements.state.UPDATE_ALL;
    replacement.state.DRAW_ALL = canvas->elements.state.DRAW_ALL;
    if (gX_Heap_Init(&replacement) != 0) {
        tools_prepared_free(prepared, s->amount);
        return 0;
    }
    if (s->amount > 0) {
        if (!replacement.data || !replacement.meta) {
            gX_Heap_DeInit(&replacement);
            tools_prepared_free(prepared, s->amount);
            return 0;
        }
        memcpy(replacement.data, s->data, (size_t)s->amount * s->blockSize);
        memcpy(replacement.meta, s->meta, (size_t)s->amount * sizeof(gX_Heap_Meta));
    }
    if (canvas->elements.amount > 0 && canvas->elements.data) {
        gX_U8 *seen[2048];
        gX_I32 seenN = 0;
        gX_GUI_Element *elems = (gX_GUI_Element *)canvas->elements.data;
        for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
            for (gX_I32 k = 0; k < GX_TOOLS_EDITOR_SUBHEAPS; k++) {
                gX_Heap *h = tools_element_sub(&elems[i], k);
                for (gX_I32 q = 0; q < 2; q++) {
                    gX_U8 *p = (q == 0) ? (gX_U8 *)h->data : (gX_U8 *)h->meta;
                    if (!p) continue;
                    gX_I1 dup = 0;
                    for (gX_I32 si = 0; si < seenN; si++) {
                        if (seen[si] == p) {
                            dup = 1;
                            break;
                        }
                    }
                    if (!dup) {
                        if (seenN < 2048) seen[seenN++] = p;
                        free(p);
                    }
                }
                h->data = 0;
                h->meta = 0;
                h->amount = 0;
            }
        }
    }
    gX_Heap_DeInit(&canvas->elements);
    canvas->elements = replacement;
    gX_GUI_Element *elems = (gX_GUI_Element *)canvas->elements.data;
    if (s->amount > 0 && elems) {
        for (gX_U32 i = 0; i < s->amount; i++) {
            for (gX_I32 k = 0; k < GX_TOOLS_EDITOR_SUBHEAPS; k++) {
                gX_Heap *h = tools_element_sub(&elems[i], k);
                const gX_Tools_EditorSubSnap *src = &prepared[i * GX_TOOLS_EDITOR_SUBHEAPS + k];
                h->amount = src->amount;
                h->blockSize = src->blockSize;
                h->max = src->max;
                h->data = src->data;
                h->meta = (gX_Heap_Meta *)src->meta;
            }
        }
    }
    free(prepared);
    if (!tools_selection_resolve(canvas)) tools_selection_clear();
    return 1;
}

#define GX_TOOLS_UNDO_MAX 32

static gX_Tools_EditorSnap s_undo[GX_TOOLS_UNDO_MAX];
static gX_I32 s_undoHead = 0;
static gX_I32 s_undoCount = 0;
static gX_Tools_EditorSnap s_redo[GX_TOOLS_UNDO_MAX];
static gX_I32 s_redoHead = 0;
static gX_I32 s_redoCount = 0;

//[ai: idea=GX-I294, reason="drop undo/redo when the target canvas or build revision changes"]
static gX_I0 tools_history_clear(gX_I0) {
    for (gX_I32 i = 0; i < GX_TOOLS_UNDO_MAX; i++) {
        tools_snap_free(&s_undo[i]);
        tools_snap_free(&s_redo[i]);
    }
    s_undoHead = 0;
    s_undoCount = 0;
    s_redoHead = 0;
    s_redoCount = 0;
    s_propertyEditGesture = 0;
}

static gX_I1 tools_snap_identity_ok(const gX_Tools_EditorSnap *s, gX_GUI_Canvas *canvas) {
    return s && canvas && s->canvasIndex == s_targetCanvas
        && s->buildGeneration == canvas->buildGeneration;
}

static gX_I1 tools_history_ensure(gX_GUI_Canvas *canvas) {
    if (!canvas) {
        tools_history_clear();
        return 0;
    }
    gX_I1 mismatch = 0;
    if (s_undoCount > 0) {
        gX_I32 top = (s_undoHead - 1 + GX_TOOLS_UNDO_MAX) % GX_TOOLS_UNDO_MAX;
        if (!tools_snap_identity_ok(&s_undo[top], canvas)) mismatch = 1;
    }
    if (s_redoCount > 0) {
        gX_I32 top = (s_redoHead - 1 + GX_TOOLS_UNDO_MAX) % GX_TOOLS_UNDO_MAX;
        if (!tools_snap_identity_ok(&s_redo[top], canvas)) mismatch = 1;
    }
    if (mismatch) {
        tools_history_clear();
        gX_TraceLog(gX_LOG_INFO, "Tools: undo history cleared (canvas or build changed)");
    }
    return 1;
}

static gX_I0 tools_undo_push_raw(gX_GUI_Canvas *canvas) {
    if (!tools_history_ensure(canvas)) return;
    gX_Tools_EditorSnap snap;
    if (!tools_snap_capture_document(&snap, canvas)) {
        tools_snap_free(&snap);
        gX_TraceLog(gX_LOG_WARNING, "Tools: undo snapshot allocation failed — history unchanged");
        return;
    }
    if (s_undoCount >= GX_TOOLS_UNDO_MAX) {
        tools_snap_free(&s_undo[s_undoHead]);
        s_undoCount--;
    }
    s_undo[s_undoHead] = snap;
    s_undoHead = (s_undoHead + 1) % GX_TOOLS_UNDO_MAX;
    s_undoCount++;
}

static gX_I0 tools_undo_push(gX_GUI_Canvas *canvas) {
    tools_undo_push_raw(canvas);
    for (gX_I32 i = 0; i < GX_TOOLS_UNDO_MAX; i++) tools_snap_free(&s_redo[i]);
    s_redoHead = 0;
    s_redoCount = 0;
}

static gX_I0 tools_cancel_active_gestures(gX_I0) {
    s_dragMode = 0;
    s_dragSel = -1;
    s_pressCaptured = 0;
    s_dragUndoPushed = 0;
    s_dragMoved = 0;
    s_propertyEditGesture = 0;
}

//[ai: idea=GX-I348, reason="target canvas rebuild resets view, selection, history, save authority and pointer ownership"]
static gX_I0 tools_invalidate_document_authority(gX_I0) {
    s_markupPath[0] = '\0';
    s_savePath[0] = '\0';
    s_documentAuthored = 0;
    s_saveError[0] = '\0';
    s_saveErrorOpen = 0;
    tools_clear_pending_ops();
    tools_clear_overwrite_modal();
}

static gX_I0 tools_report_displaced_dirty(gX_I1 hadSave) {
    gX_TraceLog(gX_LOG_WARNING,
        "EDITOR_SYSTEM: dirty canvas displaced canvas=%d save=%d",
        s_targetCanvas, (gX_I32)hadSave);
    gX_GUI_ShowToast((const gX_I8 *)"GUI editor: canvas replaced; unsaved document was discarded");
}

static gX_I0 tools_reset_saved_view(gX_GUI_Canvas *canvas) {
    s_savedCanvasOffset = canvas->canvasOffset;
    s_savedCanvasScale = canvas->canvasScale;
    s_viewSaved = 1;
    s_viewCanvasGeneration = canvas->buildGeneration;
    s_viewZoom = 1.0f;
    s_viewPan = (gX_F32v2){0.0f, 0.0f};
    gX_TraceLog(gX_LOG_INFO,
        "EDITOR_SYSTEM: view reset pan=0,0 zoom=1.00 canvas=%d",
        s_targetCanvas);
}

#ifndef GX_LEAN_RELEASE
static gX_I0 tools_test_apply_replace_hide(gX_I32 canvasIndex,
    gX_GUI_Canvas *canvas) {
    if (!canvas || canvasIndex != s_targetCanvas) return;
    const gX_I8 *hideSpec = getenv("GX_TOOLS_TEST_REPLACE_HIDE");
    if (!hideSpec || !hideSpec[0]) return;
    gX_I32 slot = atoi((const char *)hideSpec);
    if (slot < 0 || (gX_U32)slot >= canvas->elements.amount
        || !canvas->elements.meta
        || !canvas->elements.meta[slot].USED) return;
    canvas->elements.meta[slot].DRAW = false;
    gX_TraceLog(gX_LOG_INFO,
        "EDITOR_SYSTEM: replacement authored mask hides slot=%d", slot);
}
#else
#define tools_test_apply_replace_hide(index, canvas) ((void)0)
#endif

static gX_I1 tools_sync_target_canvas(gX_GUI_Canvas *canvas) {
    if (!s_editorOpened) return 0;
    if (!canvas) {
        if (s_viewSaved || s_panOwned || s_panMoved || s_dragMode
            || s_pressCaptured || s_soloStash) {
            gX_I1 established = s_viewSaved;
            gX_I1 displacedDirty = established && s_guiDirty;
            gX_I1 hadSave = s_savePath[0] ? 1 : 0;
            tools_cancel_active_gestures();
            s_panOwned = 0;
            s_panMoved = 0;
            s_canvasArmed = 0;
            s_viewSaved = 0;
            s_viewCanvasGeneration = 0;
            s_paintedValid = 0;
            tools_solo_drop();
            tools_history_clear();
            tools_selection_clear();
            if (established) {
                tools_invalidate_document_authority();
                tools_clear_reload_pending();
                tools_clear_initial_build();
                tools_advance_document_epoch();
                tools_edit_lock_clear();
                if (displacedDirty) {
                    tools_report_displaced_dirty(hadSave);
                    s_guiDirty = 0;
                }
            }
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR_SYSTEM: target missing canvas=%d gestures=cancelled displaced=%d",
                s_targetCanvas, (gX_I32)displacedDirty);
            return 1;
        }
        return 0;
    }
    if (!s_viewSaved) {
        tools_clear_initial_build();
        tools_reset_saved_view(canvas);
        tools_edit_lock_set(s_targetCanvas);
        return 1;
    }
    if (s_viewCanvasGeneration == canvas->buildGeneration) {
        return 0;
    }
    gX_I1 sameDocumentReload = (s_reloadPendingCanvas == s_targetCanvas
        && s_reloadConfirmed
        && s_reloadConfirmedGeneration == canvas->buildGeneration) ? 1 : 0;
    gX_I1 firstDocumentBuild = (s_initialBuildCanvas == s_targetCanvas
        && s_initialBuildGeneration != 0
        && s_initialBuildGeneration == canvas->buildGeneration) ? 1 : 0;
    tools_clear_initial_build();
    gX_I1 preserveAuthority = (sameDocumentReload || firstDocumentBuild) ? 1 : 0;
    gX_I32 hadPan = (s_panOwned || s_panMoved) ? 1 : 0;
    gX_I32 hadDrag = (s_dragMode || s_dragSel >= 0 || s_pressCaptured) ? 1 : 0;
    gX_I32 hadSolo = s_soloStash ? 1 : 0;
    gX_I32 hadUndo = s_undoCount;
    gX_I1 displacedDirty = (!preserveAuthority && s_guiDirty) ? 1 : 0;
    gX_I1 hadSave = s_savePath[0] ? 1 : 0;
    tools_clear_reload_pending();
    tools_cancel_active_gestures();
    s_panOwned = 0;
    s_panMoved = 0;
    s_canvasArmed = 0;
    if (!firstDocumentBuild) tools_test_apply_replace_hide(s_targetCanvas, canvas);
    tools_solo_restore(canvas);
    tools_history_clear();
    tools_selection_clear();
    s_paintedValid = 0;
    if (!preserveAuthority) {
        tools_invalidate_document_authority();
        if (displacedDirty) tools_report_displaced_dirty(hadSave);
    } else if (sameDocumentReload) {
        tools_clear_pending_ops();
    }
    tools_advance_document_epoch();
    tools_reset_saved_view(canvas);
    s_guiDirty = 0;
    tools_edit_lock_set(s_targetCanvas);
    gX_TraceLog(gX_LOG_INFO,
        "EDITOR_SYSTEM: canvas replaced canvas=%d generation=%u "
        "gestures=cancelled pan=%d drag=%d solo=%d undo=%d reload=%d first=%d displaced=%d save=%d",
        s_targetCanvas, canvas->buildGeneration, hadPan, hadDrag, hadSolo,
        hadUndo, (gX_I32)sameDocumentReload, (gX_I32)firstDocumentBuild,
        displacedDirty, s_savePath[0] ? 1 : 0);
    return 1;
}

static gX_I0 tools_reload_target_canvas(gX_GUI_Canvas *canvas) {
    if (!canvas) return;
    tools_cancel_active_gestures();
    s_panOwned = 0;
    s_panMoved = 0;
    s_canvasArmed = 0;
    s_paintedValid = 0;
    s_reloadPendingCanvas = s_targetCanvas;
    s_reloadBaseGeneration = canvas->buildGeneration;
    s_reloadConfirmed = 0;
    s_reloadConfirmedGeneration = 0;
    s_reloadRequireSource = (s_documentAuthored && s_markupPath[0]) ? 1 : 0;
    s_reloadSourcePath[0] = '\0';
    if (s_reloadRequireSource)
        snprintf((char *)s_reloadSourcePath, sizeof(s_reloadSourcePath), "%s",
            (const char *)s_markupPath);
    s_reloadSourceChecked = 0;
    s_reloadSourceMatched = 0;
    s_reloadSourceGeneration = 0;
    gui.refresh = true;
    gX_TraceLog(gX_LOG_INFO,
        "Tools: canvas reload requested canvas=%d generation=%u",
        s_targetCanvas, canvas->buildGeneration);
}

extern "C" gX_I1 gX_Tools_Editor_RefreshRequested(gX_I32 canvasIndex) {
    if (!s_editorOpened || s_reloadPendingCanvas != canvasIndex
        || s_reloadConfirmed) return 0;
    gX_GUI_Canvas *canvas = tools_live_canvas(canvasIndex);
    if (!canvas) return 0;
    return canvas->buildGeneration == s_reloadBaseGeneration ? 1 : 0;
}

extern "C" gX_I0 gX_Tools_Editor_NotifyMarkupSourceBuilt(gX_I32 canvasIndex,
    const gX_I8 *sourcePath, gX_U32 generation) {
    if (!s_editorOpened || s_reloadPendingCanvas != canvasIndex
        || s_reloadConfirmed || !s_reloadRequireSource) return;
    s_reloadSourceChecked = 1;
    s_reloadSourceGeneration = generation;
    s_reloadSourceMatched = (sourcePath && sourcePath[0]
        && s_reloadSourcePath[0]
        && strcmp((const char *)sourcePath,
            (const char *)s_reloadSourcePath) == 0) ? 1 : 0;
    if (!s_reloadSourceMatched) {
        gX_TraceLog(gX_LOG_WARNING,
            "EDITOR_SYSTEM: reload source mismatch canvas=%d expected=%s actual=%s",
            canvasIndex, (const char *)s_reloadSourcePath,
            sourcePath ? (const char *)sourcePath : "(null)");
    }
}

static gX_I0 tools_notify_initial_build(gX_I32 canvasIndex,
    gX_I32 templateID, gX_U32 previousGeneration,
    gX_U32 currentGeneration, gX_I1 success) {
    if (canvasIndex != s_targetCanvas || !s_openDocumentPending) return;
    gX_I1 templateMatches = (s_openDocumentExpectedTemplate < 0
        || templateID == s_openDocumentExpectedTemplate) ? 1 : 0;
    if (success && templateMatches
        && currentGeneration != previousGeneration) {
        s_openDocumentPending = 0;
        s_openDocumentExpectedTemplate = -2;
        s_initialBuildGeneration = currentGeneration;
        s_initialBuildCanvas = canvasIndex;
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: initial document build applied canvas=%d generation=%u template=%d",
            canvasIndex, currentGeneration, templateID);
        return;
    }
    if (!success || !templateMatches
        || currentGeneration == previousGeneration) {
        tools_clear_initial_build();
        tools_invalidate_document_authority();
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: initial document build cancelled canvas=%d template=%d success=%d save=revoked",
            canvasIndex, templateID, (gX_I32)success);
    }
}

extern "C" gX_I0 gX_Tools_Editor_NotifyCanvasRefresh(gX_I32 canvasIndex,
    gX_I32 templateID, gX_U32 previousGeneration,
    gX_U32 currentGeneration, gX_I1 success) {
    gX_Tools_NotifyMarkupBuild(canvasIndex, templateID, currentGeneration, success);
    if (!s_editorOpened) return;
    if (s_reloadPendingCanvas == canvasIndex) {
        gX_I1 sourceOk = 1;
        if (s_reloadRequireSource) {
            sourceOk = (templateID == GX_GUI_TEMPLATE_MARKUP
                && s_reloadSourceChecked && s_reloadSourceMatched
                && s_reloadSourceGeneration == currentGeneration) ? 1 : 0;
        }
        if (!success || previousGeneration != s_reloadBaseGeneration
            || currentGeneration == previousGeneration || !sourceOk) {
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR_SYSTEM: reload build rejected canvas=%d generation=%u success=%d source=%d",
                canvasIndex, currentGeneration, (gX_I32)success,
                (gX_I32)sourceOk);
            gX_I1 builtDifferentSource = (success
                && previousGeneration == s_reloadBaseGeneration
                && currentGeneration != previousGeneration
                && !sourceOk && s_reloadRequireSource) ? 1 : 0;
            tools_clear_reload_pending();
            if (builtDifferentSource)
                tools_invalidate_document_authority();
        } else {
            s_reloadConfirmed = 1;
            s_reloadConfirmedGeneration = currentGeneration;
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR_SYSTEM: reload build applied canvas=%d generation=%u",
                canvasIndex, currentGeneration);
        }
    }
    tools_notify_initial_build(canvasIndex, templateID, previousGeneration,
        currentGeneration, success);
}

extern "C" gX_I0 gX_Tools_Editor_NotifyCanvasMake(gX_I32 canvasIndex,
    gX_I32 templateID, gX_U32 previousGeneration,
    gX_U32 currentGeneration, gX_I1 success) {
    gX_Tools_NotifyMarkupBuild(canvasIndex, templateID, currentGeneration, success);
    if (!s_editorOpened) return;
    if (s_reloadPendingCanvas == canvasIndex) {
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: reload cancelled by scene make canvas=%d template=%d",
            canvasIndex, templateID);
        tools_clear_reload_pending();
    }
    tools_notify_initial_build(canvasIndex, templateID, previousGeneration,
        currentGeneration, success);
}

extern "C" gX_I0 gX_Tools_Editor_NotifyCanvasClear(gX_I32 canvasIndex) {
    gX_Tools_NotifyCanvasClear(canvasIndex);
    if (!s_editorOpened) return;
    if (s_reloadPendingCanvas == canvasIndex) {
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: reload cancelled by scene clear canvas=%d",
            canvasIndex);
        tools_clear_reload_pending();
    }
}

#ifndef GX_LEAN_RELEASE
static gX_I1 s_testReplaceDone = 0;
static gX_I0 tools_test_replace_tick(gX_GUI_Canvas *canvas) {
    if (s_testReplaceDone || !canvas) return;
    const gX_I8 *frameEnv = getenv("GX_TOOLS_TEST_REPLACE_FRAME");
    if (!frameEnv || !frameEnv[0]) return;
    gX_U64 target = (gX_U64)strtoull((const char *)frameEnv, NULL, 10);
    if (maindata.frameCount < target) return;
    s_testReplaceDone = 1;
    canvas->refresh = true;
    gui.refresh = true;
    gX_TraceLog(gX_LOG_INFO,
        "EDITOR_SYSTEM: canvas replacement forced canvas=%d frame=%llu",
        s_targetCanvas, (unsigned long long)maindata.frameCount);
}
static gX_I0 tools_test_replace_reset(gX_I0) {
    s_testReplaceDone = 0;
}
#else
#define tools_test_replace_reset() ((void)0)
#endif

static gX_I0 tools_undo_pop(gX_GUI_Canvas *canvas) {
    if (!tools_history_ensure(canvas) || s_undoCount == 0) return;
    gX_I32 top = (s_undoHead - 1 + GX_TOOLS_UNDO_MAX) % GX_TOOLS_UNDO_MAX;
    if (!tools_snap_identity_ok(&s_undo[top], canvas)) {
        tools_history_clear();
        return;
    }
    //[ai: idea=GX-I300, reason="cancel active gestures and exclude transient solo flags from undo data"]
    tools_cancel_active_gestures();
    tools_solo_restore(canvas);
    gX_Tools_EditorSnap redoSnap;
    if (!tools_snap_capture_document(&redoSnap, canvas)) {
        tools_snap_free(&redoSnap);
        tools_solo_apply(canvas);
        gX_TraceLog(gX_LOG_WARNING, "Tools: redo snapshot allocation failed — undo cancelled");
        return;
    }
    if (!tools_snap_restore(&s_undo[top], canvas)) {
        tools_snap_free(&redoSnap);
        tools_solo_apply(canvas);
        gX_TraceLog(gX_LOG_WARNING, "Tools: undo restore rejected — canvas unchanged");
        return;
    }
    if (s_redoCount >= GX_TOOLS_UNDO_MAX) {
        tools_snap_free(&s_redo[s_redoHead]);
        s_redoCount--;
    }
    s_redo[s_redoHead] = redoSnap;
    s_redoHead = (s_redoHead + 1) % GX_TOOLS_UNDO_MAX;
    s_redoCount++;
    tools_snap_free(&s_undo[top]);
    s_undoHead = top;
    s_undoCount--;
    tools_mark_dirty();
    tools_solo_apply(canvas);
    gX_TraceLog(gX_LOG_INFO, "Tools: undo canvas=%d generation=%u",
        s_targetCanvas, canvas->buildGeneration);
}

static gX_I0 tools_redo_pop(gX_GUI_Canvas *canvas) {
    if (!tools_history_ensure(canvas) || s_redoCount == 0) return;
    gX_I32 top = (s_redoHead - 1 + GX_TOOLS_UNDO_MAX) % GX_TOOLS_UNDO_MAX;
    if (!tools_snap_identity_ok(&s_redo[top], canvas)) {
        tools_history_clear();
        return;
    }
    tools_cancel_active_gestures();
    tools_solo_restore(canvas);
    gX_Tools_EditorSnap undoSnap;
    if (!tools_snap_capture_document(&undoSnap, canvas)) {
        tools_snap_free(&undoSnap);
        tools_solo_apply(canvas);
        gX_TraceLog(gX_LOG_WARNING, "Tools: undo snapshot allocation failed — redo cancelled");
        return;
    }
    if (!tools_snap_restore(&s_redo[top], canvas)) {
        tools_snap_free(&undoSnap);
        tools_solo_apply(canvas);
        gX_TraceLog(gX_LOG_WARNING, "Tools: redo restore rejected — canvas unchanged");
        return;
    }
    if (s_undoCount >= GX_TOOLS_UNDO_MAX) {
        tools_snap_free(&s_undo[s_undoHead]);
        s_undoCount--;
    }
    s_undo[s_undoHead] = undoSnap;
    s_undoHead = (s_undoHead + 1) % GX_TOOLS_UNDO_MAX;
    s_undoCount++;
    tools_snap_free(&s_redo[top]);
    s_redoHead = top;
    s_redoCount--;
    tools_mark_dirty();
    tools_solo_apply(canvas);
    gX_TraceLog(gX_LOG_INFO, "Tools: redo canvas=%d generation=%u",
        s_targetCanvas, canvas->buildGeneration);
}

//=============================================================================
// on-canvas drag + resize — move/resize elements directly with the mouse
//   when the ImGui window is not hovered (WantCaptureMouse false).
//=============================================================================

//[ai: idea=GX-I300, reason="editor pick, handles and overlay share the element-local scale/rotation mapping"]
static gX_I0 tools_visual_local_to_buffer(const gX_Tools_EditorVisual *v,
    gX_F32 lx, gX_F32 ly, gX_F32 *ox, gX_F32 *oy) {
    if (!v || !ox || !oy) return;
    gX_F32 cx = v->rect.x + v->rect.width * 0.5f;
    gX_F32 cy = v->rect.y + v->rect.height * 0.5f;
    gX_F32 dx = (lx - cx) * v->scaleX;
    gX_F32 dy = (ly - cy) * v->scaleY;
    gX_F32 angle = v->angle * (gX_PI / 180.0f);
    gX_F32 c = cosf(angle), s = sinf(angle);
    *ox = cx + dx * c - dy * s;
    *oy = cy + dx * s + dy * c;
}

static gX_I0 tools_visual_buffer_to_local(const gX_Tools_EditorVisual *v,
    gX_F32 bx, gX_F32 by, gX_F32 *lx, gX_F32 *ly) {
    if (!v || !lx || !ly) return;
    gX_F32 cx = v->rect.x + v->rect.width * 0.5f;
    gX_F32 cy = v->rect.y + v->rect.height * 0.5f;
    gX_F32 dx = bx - cx;
    gX_F32 dy = by - cy;
    gX_F32 angle = v->angle * (gX_PI / 180.0f);
    gX_F32 c = cosf(angle), s = sinf(angle);
    gX_F32 ux = dx * c + dy * s;
    gX_F32 uy = -dx * s + dy * c;
    *lx = cx + ux / v->scaleX;
    *ly = cy + uy / v->scaleY;
}

static gX_I0 tools_visual_delta_to_local(const gX_Tools_EditorVisual *v,
    gX_F32 dx, gX_F32 dy, gX_F32 *ldx, gX_F32 *ldy) {
    if (!v || !ldx || !ldy) return;
    gX_F32 angle = v->angle * (gX_PI / 180.0f);
    gX_F32 c = cosf(angle), s = sinf(angle);
    gX_F32 ux = dx * c + dy * s;
    gX_F32 uy = -dx * s + dy * c;
    *ldx = ux / v->scaleX;
    *ldy = uy / v->scaleY;
}

static gX_I0 tools_element_local_to_buffer(const gX_GUI_Element *el,
    gX_F32 lx, gX_F32 ly, gX_F32 *ox, gX_F32 *oy) {
    gX_Tools_EditorVisual v;
    tools_visual_from_element(el, &v);
    tools_visual_local_to_buffer(&v, lx, ly, ox, oy);
}

static gX_I0 tools_element_delta_to_local(const gX_GUI_Element *el,
    gX_F32 dx, gX_F32 dy, gX_F32 *ldx, gX_F32 *ldy) {
    gX_Tools_EditorVisual v;
    tools_visual_from_element(el, &v);
    tools_visual_delta_to_local(&v, dx, dy, ldx, ldy);
}

static gX_I32 tools_hit_test(gX_GUI_Canvas *canvas, gX_F32 x, gX_F32 y) {
    if (!canvas || !canvas->elements.data) return -1;
    gX_U32 order[gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS];
    gX_U32 count = 0;
    gX_GUI_Canvas_BuildDrawOrder(canvas, order,
        gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS, &count);
    const gX_GUI_Element *elems = (const gX_GUI_Element *)canvas->elements.data;
    for (gX_U32 k = count; k > 0; k--) {
        gX_U32 i = order[k - 1];
        const gX_GUI_Element *el = &elems[i];
        if (!el->visible || el->state.IGNORE_OCCLUSION) continue;
        gX_Tools_EditorVisual v;
        tools_visual_from_element(el, &v);
        gX_F32 lx = 0.0f, ly = 0.0f;
        tools_visual_buffer_to_local(&v, x, y, &lx, &ly);
        if (lx >= el->rect.x && lx <= el->rect.x + el->rect.width &&
            ly >= el->rect.y && ly <= el->rect.y + el->rect.height)
            return (gX_I32)i;
    }
    return -1;
}

static gX_F32 tools_grid(gX_F32 v) {
    if (!s_snapOn) return v;
    return roundf(v / 8.0f) * 8.0f;
}

//[ai: idea=GX-I299, reason="editor picking, handles, grid and drag share the composite center-pivot transform"]
static gX_I0 tools_canvas_buffer_size(const gX_GUI_Canvas *canvas,
    gX_F32 *bw, gX_F32 *bh) {
    *bw = canvas->buffer.width > 0 ? (gX_F32)canvas->buffer.width
        : (canvas->canvasBox.width > 0.0f ? canvas->canvasBox.width : 1.0f);
    *bh = canvas->buffer.height > 0 ? (gX_F32)canvas->buffer.height
        : (canvas->canvasBox.height > 0.0f ? canvas->canvasBox.height : 1.0f);
}

static gX_I1 tools_buffer_to_screen(gX_GUI_Canvas *canvas,
    gX_F32 bx, gX_F32 by, gX_F32 *sx, gX_F32 *sy) {
    if (!canvas) return 0;
    if (canvas->buffer.loadingState.loaded) {
        gX_F32v2 p;
        if (!gX_GUI_Canvas_ToScreenPoint(canvas, (gX_F32v2){bx, by}, &p))
            return 0;
        gX_Rectangle sc = gX_GUI_GameToScreen(
            (gX_Rectangle){p.x, p.y, 0.0f, 0.0f});
        *sx = sc.x;
        *sy = sc.y;
        return 1;
    }
    gX_Rectangle sc = gX_GUI_GameToScreen((gX_Rectangle){bx, by, 0.0f, 0.0f});
    *sx = sc.x;
    *sy = sc.y;
    return 1;
}

static gX_I1 tools_canvas_local(gX_GUI_Canvas *canvas, gX_F32 mx, gX_F32 my,
    gX_F32 *lx, gX_F32 *ly) {
    if (!canvas) return 0;
    if (canvas->buffer.loadingState.loaded) {
        gX_F32v2 p;
        if (!gX_GUI_Canvas_ToBufferPoint(canvas, (gX_F32v2){mx, my}, &p))
            return 0;
        *lx = p.x;
        *ly = p.y;
        return 1;
    }
    *lx = mx;
    *ly = my;
    return 1;
}

static gX_I1 tools_scale_valid(gX_F32 scaleX, gX_F32 scaleY) {
    return (isfinite(scaleX) && isfinite(scaleY)
        && scaleX != 0.0f && scaleY != 0.0f) ? 1 : 0;
}

static gX_I0 tools_view_base_scale(const gX_GUI_Canvas *canvas,
    gX_F32 *scaleX, gX_F32 *scaleY) {
    if (s_viewSaved) {
        *scaleX = s_savedCanvasScale.x;
        *scaleY = s_savedCanvasScale.y;
        return;
    }
    if (canvas) {
        *scaleX = canvas->canvasScale.x;
        *scaleY = canvas->canvasScale.y;
        return;
    }
    *scaleX = 1.0f;
    *scaleY = 1.0f;
}

static gX_I0 tools_view_base_offset(const gX_GUI_Canvas *canvas,
    gX_F32 *offsetX, gX_F32 *offsetY) {
    (void)canvas;
    if (s_viewSaved) {
        *offsetX = s_savedCanvasOffset.x;
        *offsetY = s_savedCanvasOffset.y;
        return;
    }
    *offsetX = 0.0f;
    *offsetY = 0.0f;
}

static gX_I0 tools_apply_view_transform(gX_GUI_Canvas *canvas) {
    if (!canvas || !canvas->buffer.loadingState.loaded) return;
    gX_F32 baseX = 1.0f, baseY = 1.0f;
    gX_F32 baseOffX = 0.0f, baseOffY = 0.0f;
    tools_view_base_scale(canvas, &baseX, &baseY);
    tools_view_base_offset(canvas, &baseOffX, &baseOffY);
    if (!tools_scale_valid(baseX, baseY)) {
        canvas->canvasOffset = (gX_F32v2){baseOffX, baseOffY};
        canvas->canvasScale = (gX_F32v2){baseX, baseY};
        return;
    }
    gX_F32 scaledX = baseX * s_viewZoom;
    gX_F32 scaledY = baseY * s_viewZoom;
    if (!tools_scale_valid(scaledX, scaledY)) return;
    canvas->canvasOffset = (gX_F32v2){baseOffX + s_viewPan.x,
        baseOffY + s_viewPan.y};
    canvas->canvasScale = (gX_F32v2){scaledX, scaledY};
}

static gX_I1 tools_canvas_transform_ok(const gX_GUI_Canvas *canvas) {
    if (!canvas || !canvas->buffer.loadingState.loaded) return 0;
    if (canvas->buffer.width <= 0 || canvas->buffer.height <= 0) return 0;
    if (canvas->canvasBox.width <= 0.0f || canvas->canvasBox.height <= 0.0f)
        return 0;
    if (!tools_scale_valid(canvas->canvasScale.x, canvas->canvasScale.y))
        return 0;
    if (!isfinite(canvas->canvasAngle)
        || !isfinite(canvas->canvasOffset.x)
        || !isfinite(canvas->canvasOffset.y)) return 0;
    return 1;
}

static gX_I32 tools_resize_handle(gX_GUI_Canvas *canvas,
    const gX_GUI_Element *el, gX_F32 screenX, gX_F32 screenY) {
    if (!canvas || !el) return 0;
    const gX_F32 half = 5.0f;
    gX_Tools_EditorVisual visual;
    tools_visual_from_element(el, &visual);
    gX_F32 l = visual.rect.x, t = visual.rect.y;
    gX_F32 r = l + visual.rect.width, b = t + visual.rect.height;
    gX_F32 mx = (l + r) * 0.5f, my = (t + b) * 0.5f;
    gX_F32 bx[8] = { l, r, l, r, l, r, mx, mx };
    gX_F32 by[8] = { t, t, b, b, my, my, t, b };
    for (gX_I32 i = 0; i < 8; i++) {
        gX_F32 vbx = 0.0f, vby = 0.0f;
        tools_visual_local_to_buffer(&visual, bx[i], by[i], &vbx, &vby);
        gX_F32 hx, hy;
        if (!tools_buffer_to_screen(canvas, vbx, vby, &hx, &hy))
            continue;
        if (fabsf(screenX - hx) <= half && fabsf(screenY - hy) <= half)
            return i + 2;
    }
    return 0;
}

static gX_I1 tools_view_pan_for_scale(gX_GUI_Canvas *canvas,
    gX_F32 mx, gX_F32 my, gX_F32 bx, gX_F32 by,
    gX_F32 baseOffsetX, gX_F32 baseOffsetY,
    gX_F32 scaleX, gX_F32 scaleY, gX_F32 *panX, gX_F32 *panY) {
    if (!canvas || !canvas->buffer.loadingState.loaded
        || !tools_scale_valid(scaleX, scaleY)) return 0;
    gX_F32 bw = canvas->buffer.width > 0 ? (gX_F32)canvas->buffer.width : 0.0f;
    gX_F32 bh = canvas->buffer.height > 0 ? (gX_F32)canvas->buffer.height : 0.0f;
    gX_F32 dstW = canvas->canvasBox.width;
    gX_F32 dstH = canvas->canvasBox.height;
    if (bw <= 0.0f || bh <= 0.0f || dstW <= 0.0f || dstH <= 0.0f) return 0;
    gX_F32 a = canvas->canvasAngle * (gX_F32)gX_DEG2RAD;
    gX_F32 cosA = cosf(a), sinA = sinf(a);
    gX_F32 rx = bx * (dstW / bw) - dstW * 0.5f;
    gX_F32 ry = by * (dstH / bh) - dstH * 0.5f;
    gX_F32 ux = rx * scaleX;
    gX_F32 uy = ry * scaleY;
    gX_F32 qx = ux * cosA - uy * sinA;
    gX_F32 qy = ux * sinA + uy * cosA;
    *panX = mx - canvas->canvasBox.x - baseOffsetX - dstW * 0.5f - qx;
    *panY = my - canvas->canvasBox.y - baseOffsetY - dstH * 0.5f - qy;
    return 1;
}

static gX_I0 tools_canvas_view(gX_GUI_Canvas *canvas) {
    //ai: view gestures belong to the canvas only. A panel scroll (Properties,
    //   tree, report/host chrome) used to zoom or pan the scene underneath.
    if (!canvas) return;
    tools_sync_target_canvas(canvas);
    if (!canvas->buffer.loadingState.loaded) return;
    if (!ImGui::GetCurrentContext()) return;
    if (!tools_canvas_transform_ok(canvas)) {
        s_panOwned = 0;
        s_panMoved = 0;
        return;
    }
    gX_F32 mx = input.mouse.coord.x, my = input.mouse.coord.y;
    gX_Rectangle box = canvas->canvasBox;
    gX_I1 insideBox = (mx >= box.x && my >= box.y
        && mx <= box.x + box.width && my <= box.y + box.height) ? 1 : 0;
    gX_Rectangle pointer = gX_GUI_GameToScreen(
        (gX_Rectangle){mx, my, 0.0f, 0.0f});
    gX_I1 overUi = gX_Tools_ImGui_PointerOwnedAt(pointer.x, pointer.y);
    gX_I1 blocked = (!insideBox || overUi) ? 1 : 0;
    if (blocked) {
        const char *trace = getenv("GX_TOOLS_LAYOUT_TRACE");
        if (trace && trace[0])
            gX_TraceLog(gX_LOG_INFO, "EDITOR_SYSTEM: view blocked=%s",
                insideBox ? "imgui" : "box");
    }
    if (input.mouse.middleButton.PRESSED && !blocked) {
        s_panOwned = 1;
        s_panMoved = 0;
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: view pan acquired canvas=%d",
            s_targetCanvas);
    }
    if (s_panOwned) {
        if (!input.mouse.middleButton.DOWN) {
            if (s_panMoved) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR_SYSTEM: view pan=%.0f,%.0f",
                    s_viewPan.x, s_viewPan.y);
            }
            s_panOwned = 0;
            s_panMoved = 0;
        } else {
            //ai: coordPrev is frame-stable for both physical and scripted input;
            //   coordDelta is the raw OS delta and stays zero under GX_AI_INPUT.
            s_viewPan.x += input.mouse.coord.x - input.mouse.coordPrev.x;
            s_viewPan.y += input.mouse.coord.y - input.mouse.coordPrev.y;
            s_panMoved = 1;
        }
    }
    if (blocked) return;
    gX_F32 scroll = input.mouse.scroll;
    if (scroll != 0.0f) {
        gX_F32 oldZoom = s_viewZoom;
        gX_F32 newZoom = oldZoom * (1.0f + scroll * 0.1f);
        if (newZoom < 0.5f) newZoom = 0.5f;
        if (newZoom > 4.0f) newZoom = 4.0f;
        if (newZoom != oldZoom) {
            gX_F32 bx, by;
            if (tools_canvas_local(canvas, mx, my, &bx, &by)) {
                gX_F32 baseX, baseY, baseOffX, baseOffY;
                tools_view_base_scale(canvas, &baseX, &baseY);
                tools_view_base_offset(canvas, &baseOffX, &baseOffY);
                gX_F32 panX = 0.0f, panY = 0.0f;
                if (tools_scale_valid(baseX, baseY)
                    && tools_view_pan_for_scale(canvas, mx, my, bx, by,
                        baseOffX, baseOffY,
                        baseX * newZoom, baseY * newZoom, &panX, &panY)) {
                    s_viewPan.x = panX;
                    s_viewPan.y = panY;
                    s_viewZoom = newZoom;
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR_SYSTEM: view zoom=%.2f pan=%.0f,%.0f",
                        s_viewZoom, s_viewPan.x, s_viewPan.y);
                }
            }
        }
    }
}

static gX_Rectangle tools_resize_rect(gX_Rectangle start, gX_I32 mode,
    gX_F32 dx, gX_F32 dy) {
    gX_Rectangle r = start;
    gX_I1 left = (mode == 2 || mode == 4 || mode == 6) ? 1 : 0;
    gX_I1 right = (mode == 3 || mode == 5 || mode == 7) ? 1 : 0;
    gX_I1 top = (mode == 2 || mode == 3 || mode == 8) ? 1 : 0;
    gX_I1 bottom = (mode == 4 || mode == 5 || mode == 9) ? 1 : 0;
    gX_F32 rightEdge = start.x + start.width;
    gX_F32 bottomEdge = start.y + start.height;
    if (left) {
        r.x = tools_grid(start.x + dx);
        if (rightEdge - r.x < 8.0f) r.x = rightEdge - 8.0f;
        r.width = rightEdge - r.x;
    }
    if (right) {
        gX_F32 edge = tools_grid(rightEdge + dx);
        r.width = edge - start.x;
        if (r.width < 8.0f) r.width = 8.0f;
    }
    if (top) {
        r.y = tools_grid(start.y + dy);
        if (bottomEdge - r.y < 8.0f) r.y = bottomEdge - 8.0f;
        r.height = bottomEdge - r.y;
    }
    if (bottom) {
        gX_F32 edge = tools_grid(bottomEdge + dy);
        r.height = edge - start.y;
        if (r.height < 8.0f) r.height = 8.0f;
    }
    return r;
}

static gX_I0 tools_canvas_end_drag(gX_I0) {
    s_dragMode = 0;
    s_pressCaptured = 0;
    s_dragUndoPushed = 0;
    s_dragMoved = 0;
}

static gX_I0 tools_canvas_drag(gX_GUI_Canvas *canvas) {
    //opencode: engine mouse already owns game coords (Update_Mouse maps).
    if (!canvas) return;
    tools_sync_target_canvas(canvas);
    gX_F32 mx = input.mouse.coord.x, my = input.mouse.coord.y;
    gX_I1 pressed = input.mouse.leftButton.PRESSED != 0;
    gX_I1 down = input.mouse.leftButton.DOWN != 0;
    if (!ImGui::GetCurrentContext()) return;
    if (gX_EditorInput_PopupOwned()) {
        s_dragSel = -1;
        tools_canvas_end_drag();
        return;
    }
    if (!s_canvasUnlocked) {
        s_dragSel = -1;
        tools_canvas_end_drag();
        return;
    }
    if (!s_canvasArmed) {
        if (down) {
            s_pressCaptured = 1;
            return;
        }
        s_canvasArmed = 1;
    }
    if (pressed) {
        //opencode: press routing — a press that starts on ImGui can never
        //   start a canvas gesture (no panel-click select/deselect), and a
        //   press outside the viewport (pillarbox void) is ignored outright.
        gX_Rectangle sc = gX_GUI_GameToScreen((gX_Rectangle){mx, my, 0.0f, 0.0f});
        gX_I1 captured = gX_Tools_ImGui_PointerOwnedAt(sc.x, sc.y);
        s_pressCaptured = captured;
        if (!captured) {
            gX_Rectangle vp = gX_GUI_ViewportBox_Get();
            if ((sc.x < vp.x) || (sc.y < vp.y)
                || (sc.x > vp.x + vp.width) || (sc.y > vp.y + vp.height)) {
                s_dragSel = -1;
                tools_canvas_end_drag();
                return;
            }
            gX_F32 lx, ly;
            if (!tools_canvas_local(canvas, mx, my, &lx, &ly)) {
                s_dragSel = -1;
                tools_canvas_end_drag();
                return;
            }
            gX_I32 sel = -1;
            gX_I32 h = 0;
            gX_I32 selected = tools_selection_index(canvas);
            if (selected >= 0) {
                gX_GUI_Element *selectedEl = tools_selection_resolve(canvas);
                if (selectedEl) {
                    h = tools_resize_handle(canvas, selectedEl, sc.x, sc.y);
                    if (h) sel = selected;
                }
            }
            if (sel < 0) {
                sel = tools_hit_test(canvas, lx, ly);
                if (sel >= 0) {
                    gX_GUI_Element *el = &((gX_GUI_Element *)canvas->elements.data)[sel];
                    h = tools_resize_handle(canvas, el, sc.x, sc.y);
                }
            }
            if (sel >= 0) {
                gX_GUI_Element *el = &((gX_GUI_Element *)canvas->elements.data)[sel];
                tools_selection_set(canvas, sel);
                s_dragMode = h ? h : 1;
                s_dragSel = sel;
                s_dragStartMouse = (gX_F32v2){ lx, ly };
                s_dragStartRect = el->rect;
                s_dragUndoPushed = 0;
                s_dragMoved = 0;
            } else {
                tools_selection_clear();
                s_dragSel = -1;
                tools_canvas_end_drag();
            }
        }
    }
    if (s_pressCaptured) {
        if (!down) tools_canvas_end_drag();
        return;
    }
    if (s_dragMode && s_dragSel >= 0
        && tools_selection_index(canvas) == s_dragSel) {
        gX_GUI_Element *el = tools_selection_resolve(canvas);
        if (!el) {
            tools_canvas_end_drag();
            return;
        }
        gX_F32 lx, ly;
        if (!tools_canvas_local(canvas, mx, my, &lx, &ly)) {
            tools_canvas_end_drag();
            return;
        }
        gX_F32 dx = lx - s_dragStartMouse.x, dy = ly - s_dragStartMouse.y;
        if (dx != 0.0f || dy != 0.0f) s_dragMoved = 1;
        if (s_dragMoved) {
            gX_Rectangle r = s_dragStartRect;
            if (s_dragMode == 1) {
                r.x = tools_grid(s_dragStartRect.x + dx);
                r.y = tools_grid(s_dragStartRect.y + dy);
            } else if (s_dragMode >= 2 && s_dragMode <= 9) {
                gX_F32 localDx = dx, localDy = dy;
                tools_element_delta_to_local(el, dx, dy,
                    &localDx, &localDy);
                r = tools_resize_rect(s_dragStartRect, s_dragMode,
                    localDx, localDy);
            }
            if (r.x != el->rect.x || r.y != el->rect.y
                || r.width != el->rect.width || r.height != el->rect.height) {
                if (!s_dragUndoPushed) {
                    tools_undo_push(canvas);
                    s_dragUndoPushed = 1;
                }
                el->rect = r;
            }
            if (el->rect.x != s_dragStartRect.x
                || el->rect.y != s_dragStartRect.y
                || el->rect.width != s_dragStartRect.width
                || el->rect.height != s_dragStartRect.height) {
                tools_mark_dirty();
            }
        }
    }
    if (!down) tools_canvas_end_drag();
}

//[ai: idea=GX-I299, reason="apply and update the editor view before native canvas compositing"]
extern "C" gX_I0 gX_Tools_Editor_PreDraw(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag() || !s_editorOpened) return;
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    tools_sync_target_canvas(canvas);
#ifndef GX_LEAN_RELEASE
    if (canvas) tools_test_replace_tick(canvas);
#endif
    if (!canvas || !canvas->buffer.loadingState.loaded) return;
    tools_apply_view_transform(canvas);
    if (!gX_EditorInput_PopupOwned()) {
        tools_canvas_view(canvas);
        tools_apply_view_transform(canvas);
    } else {
        s_panOwned = 0;
        s_panMoved = 0;
    }
}

//[ai: idea=GX-I299, reason="headless ImGui frame helper for current-frame pointer ownership tests"]
static gX_I0 tools_test_imgui_frame(const gX_I8 *coverName,
    gX_F32 x0, gX_F32 y0, gX_F32 x1, gX_F32 y1) {
    ImGuiIO &io = ImGui::GetIO();
    io.DisplaySize = ImVec2(1024.0f, 768.0f);
    io.DeltaTime = 1.0f / 60.0f;
    if (!io.Fonts->IsBuilt()) {
        unsigned char *pixels = NULL;
        int width = 0, height = 0;
        io.Fonts->GetTexDataAsRGBA32(&pixels, &width, &height);
    }
    ImGui::NewFrame();
    if (coverName && coverName[0]) {
        ImGui::SetNextWindowPos(ImVec2(x0, y0), ImGuiCond_Always);
        ImGui::SetNextWindowSize(ImVec2(x1 - x0, y1 - y0), ImGuiCond_Always);
        ImGui::Begin((const char *)coverName, NULL,
            ImGuiWindowFlags_NoTitleBar | ImGuiWindowFlags_NoResize
            | ImGuiWindowFlags_NoMove | ImGuiWindowFlags_NoSavedSettings);
        ImGui::End();
    }
    ImGui::Render();
}

//opencode: headless regression hook verifies that an ImGui-owned press cannot
//   start a canvas drag, including when the pointer crosses into the viewport.
extern "C" gX_I32 gX_Tools_Editor_TestInputCapture(gX_I0) {
    ImGuiContext *previousContext = ImGui::GetCurrentContext();
    ImGuiContext *testContext = ImGui::CreateContext();
    if (!testContext) return 1;
    ImGui::SetCurrentContext(testContext);
    ImGui::GetIO().IniFilename = NULL;
    ImGui::GetIO().LogFilename = NULL;

    gX_I32 errors = 0;
    gX_I32 savedTargetCanvas = s_targetCanvas;
    gX_Tools_Editor_Handle savedSelection = s_selection;
    gX_I32 savedPendingSelect = s_pendingSelect;
    gX_I32 savedDragMode = s_dragMode;
    gX_I32 savedDragSelection = s_dragSel;
    gX_F32v2 savedDragStartMouse = s_dragStartMouse;
    gX_Rectangle savedDragStartRect = s_dragStartRect;
    gX_I1 savedPressCaptured = s_pressCaptured;
    gX_I1 savedCanvasArmed = s_canvasArmed;
    gX_I1 savedCanvasUnlocked = s_canvasUnlocked;
    gX_F32v2 savedMouse = input.mouse.coord;
    gX_I1 savedDirty = s_guiDirty;
    gX_I1 savedUndoPushed = s_dragUndoPushed;
    gX_I1 savedDragMoved = s_dragMoved;
    gX_I1 savedPressed = input.mouse.leftButton.PRESSED;
    gX_I1 savedDown = input.mouse.leftButton.DOWN;
    gX_I1 savedReleased = input.mouse.leftButton.RELEASED;
    gX_I1 savedUp = input.mouse.leftButton.UP;
    gX_I32 savedScreenW = maindata.screenWidth;
    gX_I32 savedScreenH = maindata.screenHeight;
    gX_Rectangle savedViewport = gui.viewportBox;
    gX_I1 savedViewSaved = s_viewSaved;
    gX_U32 savedViewGeneration = s_viewCanvasGeneration;
    gX_F32v2 savedSavedScale = s_savedCanvasScale;
    gX_F32v2 savedSavedOffset = s_savedCanvasOffset;
    gX_F32 savedZoom = s_viewZoom;
    gX_F32v2 savedPan = s_viewPan;
    gX_I1 savedPanOwned = s_panOwned;
    gX_I1 savedPanMoved = s_panMoved;
    ImGuiID savedPropertyGesture = s_propertyEditGesture;
    gX_GUI_Canvas canvas = {0};
    gX_Rectangle initialRect = {120.0f, 80.0f, 96.0f, 64.0f};
    tools_history_clear();
    s_guiDirty = 0;
    s_dragUndoPushed = 0;
    s_dragMoved = 0;
    maindata.screenWidth = 400;
    maindata.screenHeight = 300;
    gui.viewportBox = (gX_Rectangle){0.0f, 0.0f, 400.0f, 300.0f};

    s_targetCanvas = 0;
    s_pendingSelect = -1;
    s_dragMode = 0;
    s_dragSel = -1;
    s_pressCaptured = 0;
    s_canvasArmed = 0;
    s_canvasUnlocked = 1;
    if (gX_GUI_Canvas_Load(&canvas) != 0
        || gX_GUI_Canvas_Add_Element(&canvas) != 0) {
        errors++;
    } else {
        gX_GUI_Element *element = &((gX_GUI_Element *)canvas.elements.data)[0];
        element->rect = initialRect;
        element->visible = true;
        tools_selection_set(&canvas, 0);

        tools_test_imgui_frame((const gX_I8 *)"Test panel",
            0.0f, 0.0f, 300.0f, 200.0f);
        tools_test_imgui_frame((const gX_I8 *)"Test panel",
            0.0f, 0.0f, 300.0f, 200.0f);
        input.mouse.coord = (gX_F32v2){150.0f, 100.0f};
        input.mouse.leftButton.PRESSED = true;
        input.mouse.leftButton.DOWN = true;
        input.mouse.leftButton.RELEASED = false;
        input.mouse.leftButton.UP = false;
        tools_canvas_drag(&canvas);

        input.mouse.coord = (gX_F32v2){220.0f, 180.0f};
        input.mouse.leftButton.PRESSED = false;
        tools_canvas_drag(&canvas);

        if (tools_selection_index(&canvas) != 0
            || memcmp(&element->rect, &initialRect, sizeof(initialRect)) != 0
            || s_dragMode != 0 || !s_pressCaptured) {
            gX_TraceLog(gX_LOG_INFO,
                "IMGUI input fail A sel=%d mode=%d press=%d rect=%.0f",
                tools_selection_index(&canvas), s_dragMode, s_pressCaptured,
                element->rect.x);
            errors++;
        }

        input.mouse.leftButton.DOWN = false;
        input.mouse.leftButton.UP = true;
        input.mouse.leftButton.RELEASED = true;
        tools_canvas_drag(&canvas);
        if (s_pressCaptured || s_dragMode != 0) errors++;

        //ai: v0.44.1 — the release arms gestures; a fresh press must drag.
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        input.mouse.coord = (gX_F32v2){150.0f, 100.0f};
        input.mouse.leftButton.PRESSED = true;
        input.mouse.leftButton.DOWN = true;
        input.mouse.leftButton.RELEASED = false;
        input.mouse.leftButton.UP = false;
        tools_canvas_drag(&canvas);
        if (s_dragMode != 1 || s_dragSel != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "IMGUI input fail B mode=%d sel=%d armed=%d unlock=%d",
                s_dragMode, s_dragSel, s_canvasArmed, s_canvasUnlocked);
            errors++;
        }
        input.mouse.coord = (gX_F32v2){170.0f, 120.0f};
        input.mouse.leftButton.PRESSED = false;
        tools_canvas_drag(&canvas);
        if (element->rect.x == initialRect.x
            && element->rect.y == initialRect.y) {
            gX_TraceLog(gX_LOG_INFO,
                "IMGUI input fail C rect=%.0f,%.0f start=%.0f,%.0f",
                element->rect.x, element->rect.y,
                s_dragStartMouse.x, s_dragStartMouse.y);
            errors++;
        }
        input.mouse.leftButton.DOWN = false;
        input.mouse.leftButton.UP = true;
        input.mouse.leftButton.RELEASED = true;
        tools_canvas_drag(&canvas);
        if (s_dragMode != 0 || s_pressCaptured) errors++;

        // current pointer over a panel blocks view input in the same frame
        canvas.buffer.loadingState.loaded = true;
        canvas.buffer.width = 200;
        canvas.buffer.height = 100;
        canvas.canvasBox = (gX_Rectangle){0.0f, 0.0f, 400.0f, 300.0f};
        canvas.canvasOffset = (gX_F32v2){0.0f, 0.0f};
        canvas.canvasScale = (gX_F32v2){1.0f, 1.0f};
        canvas.canvasAngle = 0.0f;
        s_targetCanvas = 0;
        s_viewSaved = 1;
        s_viewCanvasGeneration = canvas.buildGeneration;
        s_savedCanvasOffset = (gX_F32v2){0.0f, 0.0f};
        s_savedCanvasScale = (gX_F32v2){1.0f, 1.0f};
        s_viewZoom = 1.0f;
        s_viewPan = (gX_F32v2){0.0f, 0.0f};
        tools_test_imgui_frame((const gX_I8 *)"View panel",
            100.0f, 60.0f, 300.0f, 200.0f);
        tools_test_imgui_frame((const gX_I8 *)"View panel",
            100.0f, 60.0f, 300.0f, 200.0f);
        input.mouse.coord = (gX_F32v2){150.0f, 100.0f};
        input.mouse.scroll = 1.0f;
        tools_canvas_view(&canvas);
        gX_I1 blockedView = (s_viewZoom == 1.0f) ? 1 : 0;
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        input.mouse.coord = (gX_F32v2){250.0f, 200.0f};
        input.mouse.scroll = 1.0f;
        tools_canvas_view(&canvas);
        if (!blockedView || fabsf(s_viewZoom - 1.1f) > 0.01f) {
            gX_TraceLog(gX_LOG_INFO,
                "IMGUI input fail D blocked=%d zoom=%.2f",
                blockedView, s_viewZoom);
            errors++;
        }
        input.mouse.scroll = 0.0f;
        //[ai: idea=GX-I300, reason="MMB pan owns its gesture even when the pointer crosses an ImGui panel"]
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_test_imgui_frame((const gX_I8 *)"View panel",
            100.0f, 60.0f, 300.0f, 200.0f);
        s_viewZoom = 1.0f;
        s_viewPan = (gX_F32v2){0.0f, 0.0f};
        s_panOwned = 0;
        s_panMoved = 0;
        input.mouse.coord = (gX_F32v2){250.0f, 250.0f};
        input.mouse.coordPrev = input.mouse.coord;
        input.mouse.middleButton.PRESSED = 1;
        input.mouse.middleButton.DOWN = 1;
        tools_canvas_view(&canvas);
        if (!s_panOwned) {
            gX_TraceLog(gX_LOG_INFO,
                "IMGUI input fail E: canvas pan did not capture MMB press");
            errors++;
        }
        input.mouse.middleButton.PRESSED = 0;
        input.mouse.coordPrev = input.mouse.coord;
        input.mouse.coord = (gX_F32v2){150.0f, 100.0f};
        tools_canvas_view(&canvas);
        if (fabsf(s_viewPan.x - (-100.0f)) > 0.02f
            || fabsf(s_viewPan.y - (-150.0f)) > 0.02f || !s_panMoved) {
            gX_TraceLog(gX_LOG_INFO,
                "IMGUI input fail F: pan lost across panel crossing %.1f,%.1f",
                s_viewPan.x, s_viewPan.y);
            errors++;
        }
        input.mouse.middleButton.DOWN = 0;
        input.mouse.middleButton.RELEASED = 1;
        tools_canvas_view(&canvas);
        if (s_panOwned || s_panMoved) {
            gX_TraceLog(gX_LOG_INFO,
                "IMGUI input fail G: pan stayed owned after release");
            errors++;
        }
        input.mouse.middleButton.RELEASED = 0;
        input.mouse.middleButton.UP = 1;
        input.mouse.coordPrev = input.mouse.coord;
        input.mouse.coord = (gX_F32v2){250.0f, 250.0f};
        tools_canvas_view(&canvas);
        if (fabsf(s_viewPan.x - (-100.0f)) > 0.02f
            || fabsf(s_viewPan.y - (-150.0f)) > 0.02f) {
            gX_TraceLog(gX_LOG_INFO,
                "IMGUI input fail H: released pan still moved %.1f,%.1f",
                s_viewPan.x, s_viewPan.y);
            errors++;
        }
        s_viewZoom = 1.0f;
        s_viewPan = (gX_F32v2){0.0f, 0.0f};
        s_panOwned = 0;
        s_panMoved = 0;
        canvas.buffer.loadingState.loaded = false;
        gX_GUI_Canvas_Unload(&canvas);
    }

    s_targetCanvas = savedTargetCanvas;
    s_selection = savedSelection;
    s_pendingSelect = savedPendingSelect;
    s_dragMode = savedDragMode;
    s_dragSel = savedDragSelection;
    s_dragStartMouse = savedDragStartMouse;
    s_dragStartRect = savedDragStartRect;
    s_pressCaptured = savedPressCaptured;
    s_canvasArmed = savedCanvasArmed;
    s_canvasUnlocked = savedCanvasUnlocked;
    s_guiDirty = savedDirty;
    s_dragUndoPushed = savedUndoPushed;
    s_dragMoved = savedDragMoved;
    s_viewSaved = savedViewSaved;
    s_viewCanvasGeneration = savedViewGeneration;
    s_savedCanvasScale = savedSavedScale;
    s_savedCanvasOffset = savedSavedOffset;
    s_viewZoom = savedZoom;
    s_viewPan = savedPan;
    s_panOwned = savedPanOwned;
    s_panMoved = savedPanMoved;
    maindata.screenWidth = savedScreenW;
    maindata.screenHeight = savedScreenH;
    gui.viewportBox = savedViewport;
    input.mouse.coord = savedMouse;
    input.mouse.leftButton.PRESSED = savedPressed;
    input.mouse.leftButton.DOWN = savedDown;
    input.mouse.leftButton.RELEASED = savedReleased;
    input.mouse.leftButton.UP = savedUp;
    tools_history_clear();
    s_propertyEditGesture = savedPropertyGesture;
    ImGui::DestroyContext(testContext);
    ImGui::SetCurrentContext(previousContext);
    return errors;
}

//=============================================================================
// snapshot: live canvas -> markup tree (grid units via canvasBox/8)
//=============================================================================

extern "C" gX_I32 gX_Tools_Editor_SaveSnapshot(gX_I0);

//opencode: bounded copy for snapshot strings without strncpy truncation diagnostics.
static gX_I0 tools_string_copy(gX_I8 *destination, gX_U32 capacity,
    const gX_I8 *source) {
    if (!destination || !source || capacity == 0) return;
    gX_U32 i = 0;
    while (i + 1 < capacity && source[i]) {
        destination[i] = source[i];
        i++;
    }
    destination[i] = '\0';
}

//[ai: idea=GX-I300, reason="canonical path comparison prevents authored-save and overwrite guard bypasses"]
static gX_I1 tools_path_real(char *resolved, gX_U32 capacity,
    const char *path) {
#if defined(_WIN32)
    return _fullpath(resolved, path, (size_t)capacity) != NULL ? 1 : 0;
#else
    (void)capacity;
    return realpath(path, resolved) != NULL ? 1 : 0;
#endif
}

static gX_I0 tools_path_slashes(gX_I8 *path) {
#if defined(_WIN32)
    if (!path) return;
    for (gX_U32 i = 0; path[i]; i++)
        if (path[i] == '\\') path[i] = '/';
#else
    (void)path;
#endif
}

static gX_I0 tools_path_normalize(const gX_I8 *path, gX_I8 *out,
    gX_U32 capacity) {
    if (!out || capacity == 0) return;
    out[0] = '\0';
    if (!path || !path[0]) return;
    char resolved[4096];
    if (tools_path_real(resolved, (gX_U32)sizeof(resolved), (const char *)path)) {
        tools_string_copy(out, capacity, (const gX_I8 *)resolved);
        tools_path_slashes(out);
        return;
    }
    const char *raw = (const char *)path;
    const char *slash = strrchr(raw, '/');
    char parent[4096];
    const char *base = raw;
    if (slash) {
        size_t dirLen = (size_t)(slash - raw);
        if (dirLen == 0) {
            strcpy(parent, "/");
        } else if (dirLen < sizeof(parent)) {
            memcpy(parent, raw, dirLen);
            parent[dirLen] = '\0';
        } else {
            parent[0] = '\0';
        }
        base = slash + 1;
    } else {
        strcpy(parent, ".");
    }
    char parentReal[4096];
    if (parent[0] && base[0]
        && tools_path_real(parentReal, (gX_U32)sizeof(parentReal), parent)) {
        if (strcmp(parentReal, "/") == 0)
            snprintf((char *)out, capacity, "/%s", base);
        else
            snprintf((char *)out, capacity, "%s/%s", parentReal, base);
        tools_path_slashes(out);
        return;
    }
    tools_string_copy(out, capacity, path);
    tools_path_slashes(out);
}

static gX_I1 tools_path_same(const gX_I8 *a, const gX_I8 *b) {
    if (!a || !b || !a[0] || !b[0]) return 0;
    gX_I8 na[4096], nb[4096];
    tools_path_normalize(a, na, sizeof(na));
    tools_path_normalize(b, nb, sizeof(nb));
    return (na[0] && nb[0] && strcmp((const char *)na, (const char *)nb) == 0)
        ? 1 : 0;
}

static gX_I1 tools_path_under_resources(const gX_I8 *path) {
    if (!path || !path[0]) return 0;
    if (strncmp((const char *)path, "resources/", 10) == 0) return 1;
    gX_I8 norm[4096], cwd[4096], prefix[4300];
    tools_path_normalize(path, norm, sizeof(norm));
    tools_path_normalize((const gX_I8 *)".", cwd, sizeof(cwd));
    if (!norm[0] || !cwd[0]) return 0;
    snprintf((char *)prefix, sizeof(prefix), "%s/resources/", cwd);
    size_t n = strlen((const char *)prefix);
    return strncmp((const char *)norm, (const char *)prefix, n) == 0 ? 1 : 0;
}

static gX_I0 tools_text_sync_length(gX_GUI_Element_Text *text) {
    if (!text) return;
    text->text[sizeof(text->text) - 1] = '\0';
    text->length = (gX_U32)strlen((const char *)text->text);
}

//opencode: canonical lowercase markup type — the enum String() returns
//   uppercase (BUTTON); the markup schema is lowercase, and a case mismatch
//   rebuilt typed elements as plain rects.
static gX_I0 tools_type_lower(gX_I8 *destination, gX_U32 capacity,
    const gX_I8 *source) {
    tools_string_copy(destination, capacity, source);
    for (gX_U32 i = 0; destination[i]; i++) {
        if (destination[i] >= 'A' && destination[i] <= 'Z')
            destination[i] = (gX_I8)(destination[i] + ('a' - 'A'));
    }
}

static gX_U32 tools_live_text_count(const gX_GUI_Element *el) {
    if (!el || !el->texts.data || el->texts.amount == 0) return 0;
    gX_U32 count = 0;
    for (gX_U32 i = 0; i < el->texts.amount; i++) {
        if (el->texts.meta && !el->texts.meta[i].USED) continue;
        count++;
    }
    return count;
}

static const gX_GUI_Element_Text *tools_first_live_text(
    const gX_GUI_Element *el) {
    if (!el || !el->texts.data || el->texts.amount == 0) return NULL;
    const gX_GUI_Element_Text *texts =
        (const gX_GUI_Element_Text *)el->texts.data;
    for (gX_U32 i = 0; i < el->texts.amount; i++) {
        if (el->texts.meta && !el->texts.meta[i].USED) continue;
        return &texts[i];
    }
    return NULL;
}

//[ai: idea=GX-I302, reason="snapshot context builds parent/child tree from layout modules"]
typedef struct gX_Tools_EditorSnapshotCtx {
    const gX_GUI_Element *live[gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS];
    gX_I32 parent[gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS];
    gX_U8 visited[gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS];
    gX_U32 liveCount;
    gX_F32 gxDiv;
    gX_F32 gyDiv;
    gX_I8 script[128];
    gX_I1 scriptConflict;
} gX_Tools_EditorSnapshotCtx;

static gX_I0 tools_snapshot_layout(const gX_GUI_Element *el,
    gX_MarkupElement *me) {
    if (!el || !me || el->layouts.amount == 0 || !el->layouts.data) return;
    const gX_GUI_Element_Layout *layout =
        (const gX_GUI_Element_Layout *)el->layouts.data;
    if (layout->display == gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_ROW)
        tools_string_copy(me->display, sizeof(me->display), (const gX_I8 *)"flex-row");
    else if (layout->display == gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_COL)
        tools_string_copy(me->display, sizeof(me->display), (const gX_I8 *)"flex-col");
    else
        tools_string_copy(me->display, sizeof(me->display), (const gX_I8 *)"block");
    if (layout->justify == gX_GUI_ELEMENT_LAYOUT_JUSTIFY_CENTER)
        tools_string_copy(me->justify, sizeof(me->justify), (const gX_I8 *)"center");
    else if (layout->justify == gX_GUI_ELEMENT_LAYOUT_JUSTIFY_END)
        tools_string_copy(me->justify, sizeof(me->justify), (const gX_I8 *)"end");
    else if (layout->justify == gX_GUI_ELEMENT_LAYOUT_JUSTIFY_SPACE_BETWEEN)
        tools_string_copy(me->justify, sizeof(me->justify), (const gX_I8 *)"space-between");
    if (layout->align == gX_GUI_ELEMENT_LAYOUT_ALIGN_START)
        tools_string_copy(me->align, sizeof(me->align), (const gX_I8 *)"start");
    else if (layout->align == gX_GUI_ELEMENT_LAYOUT_ALIGN_CENTER)
        tools_string_copy(me->align, sizeof(me->align), (const gX_I8 *)"center");
    else if (layout->align == gX_GUI_ELEMENT_LAYOUT_ALIGN_END)
        tools_string_copy(me->align, sizeof(me->align), (const gX_I8 *)"end");
    me->gap = layout->gap;
    for (gX_U32 i = 0; i < 4; i++) me->padding[i] = layout->padding[i];
    me->wrap = layout->wrap ? 1 : 0;
}

static gX_I0 tools_snapshot_element(const gX_GUI_Element *el, gX_MarkupElement *me,
                                    gX_F32 gxDiv, gX_F32 gyDiv) {
    memset(me, 0, sizeof(*me));
    const gX_I8 *ts = gX_GUI_Element_Type_String((gX_I32)el->type);
    tools_type_lower(me->type, sizeof(me->type), ts ? ts : "rect");
    strncpy(me->name, el->name, sizeof(me->name) - 1);
    strncpy(me->description, el->description, sizeof(me->description) - 1);
    strncpy(me->cssClass, el->cssClass, sizeof(me->cssClass) - 1);
    strncpy(me->cssStyle, el->cssStyle, sizeof(me->cssStyle) - 1);
    for (gX_U32 mi = 0; mi < 4; mi++) me->margin[mi] = el->margin[mi];
    me->flexGrow = el->flexGrow;
    me->flexMin[0] = el->flexMin[0];
    me->flexMin[1] = el->flexMin[1];
    me->flexMax[0] = el->flexMax[0];
    me->flexMax[1] = el->flexMax[1];
    me->tag = el->tag;
    me->cornerRadius = el->cornerRadius;
    me->extrasPresent = 1;
    me->gx = el->rect.x / gxDiv;
    me->gy = el->rect.y / gyDiv;
    me->gw = el->rect.width / gxDiv;
    me->gh = el->rect.height / gyDiv;
    me->color = el->color;
    me->colorPresent = 1;
    if (el->textures.amount > 0 && el->textures.data) {
        const gX_GUI_Element_Texture *tx = (const gX_GUI_Element_Texture *)el->textures.data;
        if (tx->texturePath[0]) tools_string_copy(me->texture, sizeof(me->texture), tx->texturePath);
    }
    if (el->shaders.amount > 0 && el->shaders.data) {
        const gX_GUI_Element_Shader *sh = (const gX_GUI_Element_Shader *)el->shaders.data;
        if (sh->fragPath[0]) tools_string_copy(me->shader, sizeof(me->shader), sh->fragPath);
    }
    tools_snapshot_layout(el, me);
    me->layer = el->layer;
    me->visible = el->visible ? 1 : 0;
    me->scaleX = el->params.scale.x;
    me->scaleY = el->params.scale.y;
    me->angle = el->params.angle;
    me->transformPresent = 1;
    {
        gX_GUI_Element_State_Bitmask sb;
        sb.state = el->state;
        me->stateBits = sb.bits;
        me->statePresent = 1;
        gX_GUI_Element_Rendering_Bitmask rb;
        rb.rendering = el->stateRendering;
        me->renderBits = rb.bits;
        me->renderPresent = 1;
    }
    {
        const gX_GUI_Element_Text *t = tools_first_live_text(el);
        if (t) {
        tools_string_copy(me->text, sizeof(me->text), t->text);
        me->fontSize = t->fontSize;
        me->textColor = t->color;
        me->textOffsetX = t->offset.x;
        me->textOffsetY = t->offset.y;
        me->textSpacing = t->spacing;
        me->textLineSpacing = t->lineSpacing;
        me->textWrap = t->wrap ? 1 : 0;
        me->textSdf = t->sdf ? 1 : 0;
        me->textAutoShrink = t->autoShrink ? 1 : 0;
        me->textDraw = t->draw ? 1 : 0;
        me->textPresent = 1;
        me->centerX = el->stateRendering.TEXT_CENTER_X ? 1 : 0;
        me->centerY = el->stateRendering.TEXT_CENTER_Y ? 1 : 0;
        }
    }
}

static gX_MarkupElement *tools_markup_add_child(gX_MarkupElement *me) {
    if (!me) return NULL;
    if (!me->children.state.INITIALIZED) {
        gX_Heap_Zero(&me->children);
        gX_Heap_SetBlockSize(&me->children, (gX_U32)sizeof(gX_MarkupElement));
        gX_Heap_SetMax(&me->children, gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS);
        gX_Heap_SetAmount(&me->children, 0);
        if (gX_Heap_Init(&me->children) != 0) return NULL;
    }
    gX_MarkupElement *kid = (gX_MarkupElement *)gX_Heap_Add(&me->children);
    if (!kid) return NULL;
    memset(kid, 0, sizeof(*kid));
    kid->visible = 1;
    return kid;
}

//[ai: idea=GX-I294, reason="initialize extra-text children and fail on any unchecked append"]
static gX_I1 tools_snapshot_children(const gX_GUI_Element *el, gX_MarkupElement *me,
                                     gX_F32 gxDiv, gX_F32 gyDiv) {
    (void)gxDiv;
    (void)gyDiv;
    gX_I1 skippedFirst = 0;
    for (gX_U32 i = 0; i < el->texts.amount; i++) {
        if (el->texts.meta && !el->texts.meta[i].USED) continue;
        gX_GUI_Element_Text *t = gX_GUI_Element_Text_Get((gX_GUI_Element *)el, i);
        if (!t) continue;
        if (!skippedFirst) { skippedFirst = 1; continue; }
        if (!t->text[0]) continue;
        gX_MarkupElement *kp = tools_markup_add_child(me);
        if (!kp) return 0;
        strncpy(kp->type, "text", sizeof(kp->type) - 1);
        tools_string_copy(kp->text, sizeof(kp->text), t->text);
        kp->gx = me->gx;
        kp->gy = me->gy;
        kp->gw = me->gw;
        kp->gh = me->gh;
        kp->color = t->color;
        kp->fontSize = t->fontSize;
        kp->visible = el->visible ? 1 : 0;
        kp->centerX = el->stateRendering.TEXT_CENTER_X ? 1 : 0;
        kp->centerY = el->stateRendering.TEXT_CENTER_Y ? 1 : 0;
    }
    return 1;
}

//[ai: idea=GX-I302, reason="recover authored onclick and consistent script path from the live callback"]
static gX_I0 tools_snapshot_onclick(gX_Tools_EditorSnapshotCtx *ctx,
    const gX_GUI_Element *el, gX_MarkupElement *me) {
    if (!ctx || !el || !me) return;
    gX_I8 handler[gX_GUI_ELEMENT_CALLBACK_CTX_MAX] = {0};
    gX_I8 script[gX_GUI_ELEMENT_FORMAT_MAX] = {0};
    if (!gX_GUI_Markup_OnClickInfo(el, handler, sizeof(handler),
        script, sizeof(script))) return;
    if (handler[0])
        tools_string_copy(me->onclick, sizeof(me->onclick), handler);
    if (script[0]) {
        if (!ctx->script[0])
            tools_string_copy(ctx->script, sizeof(ctx->script), script);
        else if (strcmp((const char *)ctx->script, (const char *)script) != 0)
            ctx->scriptConflict = 1;
    }
}

static gX_I32 tools_snapshot_find_live(const gX_Tools_EditorSnapshotCtx *ctx,
    gX_U32 id) {
    if (!ctx) return -1;
    for (gX_U32 i = 0; i < ctx->liveCount; i++) {
        if (ctx->live[i] && ctx->live[i]->id == id) return (gX_I32)i;
    }
    return -1;
}

static gX_I1 tools_snapshot_prepare(gX_GUI_Canvas *canvas,
    gX_Tools_EditorSnapshotCtx *ctx) {
    if (!canvas || !ctx) return 0;
    memset(ctx, 0, sizeof(*ctx));
    ctx->gxDiv = canvas->canvasBox.width > 0
        ? canvas->canvasBox.width / 8.0f : 1.0f;
    ctx->gyDiv = canvas->canvasBox.height > 0
        ? canvas->canvasBox.height / 8.0f : 1.0f;
    if (canvas->markupScript[0])
        tools_string_copy(ctx->script, sizeof(ctx->script), canvas->markupScript);
    if (canvas->elements.amount > 0
        && (!canvas->elements.data || !canvas->elements.meta)) return 0;
    const gX_GUI_Element *elems = (const gX_GUI_Element *)canvas->elements.data;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (!canvas->elements.meta[i].USED) continue;
        if (ctx->liveCount >= gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS) return 0;
        ctx->live[ctx->liveCount] = &elems[i];
        ctx->parent[ctx->liveCount] = -1;
        ctx->liveCount++;
    }
    for (gX_U32 i = 0; i < ctx->liveCount; i++) {
        const gX_GUI_Element *el = ctx->live[i];
        if (!el || el->layouts.amount == 0 || !el->layouts.data) continue;
        const gX_GUI_Element_Layout *layout =
            (const gX_GUI_Element_Layout *)el->layouts.data;
        if (layout->childCount > gX_GUI_ELEMENT_DEFAULT_MAX_LAYOUT_CHILDREN) return 0;
        for (gX_U32 c = 0; c < layout->childCount; c++) {
            gX_I32 child = tools_snapshot_find_live(ctx,
                (gX_U32)layout->children[c]);
            if (child < 0 || child == (gX_I32)i) continue;
            if (ctx->parent[child] >= 0) continue;
            ctx->parent[child] = (gX_I32)i;
        }
    }
    return 1;
}

static gX_I1 tools_snapshot_fill(gX_Tools_EditorSnapshotCtx *ctx,
    gX_I32 liveIndex, gX_MarkupElement *me) {
    if (!ctx || !me || liveIndex < 0
        || (gX_U32)liveIndex >= ctx->liveCount) return 0;
    if (ctx->visited[liveIndex]) return 0;
    ctx->visited[liveIndex] = 1;
    const gX_GUI_Element *el = ctx->live[liveIndex];
    if (!el) return 0;
    tools_snapshot_element(el, me, ctx->gxDiv, ctx->gyDiv);
    tools_snapshot_onclick(ctx, el, me);
    if (el->layouts.amount > 0 && el->layouts.data) {
        const gX_GUI_Element_Layout *layout =
            (const gX_GUI_Element_Layout *)el->layouts.data;
        if (layout->childCount > gX_GUI_ELEMENT_DEFAULT_MAX_LAYOUT_CHILDREN)
            return 0;
        for (gX_U32 c = 0; c < layout->childCount; c++) {
            gX_I32 child = tools_snapshot_find_live(ctx,
                (gX_U32)layout->children[c]);
            if (child < 0 || child == liveIndex) continue;
            if (ctx->parent[child] != liveIndex) continue;
            if (ctx->visited[child]) continue;
            gX_MarkupElement *kid = tools_markup_add_child(me);
            if (!kid) return 0;
            if (!tools_snapshot_fill(ctx, child, kid)) return 0;
        }
    }
    if (!tools_snapshot_children(el, me, ctx->gxDiv, ctx->gyDiv)) return 0;
    return 1;
}

//[ai: idea=GX-I294, reason="capture all live elements within the 128-element canvas limit or fail"]
//[ai: idea=GX-I302, reason="snapshot authored css/script/onclick/display and nested layout tree losslessly"]
static gX_I1 tools_snapshot_canvas(gX_GUI_Canvas *canvas, gX_Markup *markup) {
    if (!canvas || !markup) return 0;
    memset(markup, 0, sizeof(*markup));
    tools_string_copy(markup->name, sizeof(markup->name), canvas->name);
    tools_string_copy(markup->description, sizeof(markup->description), canvas->description);
    markup->templateID = canvas->templateID;
    if (canvas->markupCss[0]) {
        tools_string_copy(markup->css, sizeof(markup->css), canvas->markupCss);
    } else if (canvas->cssSheetCount > 0) {
        const gX_I8 *sheetPath = gX_GUI_CSS_GetSheetPath(canvas->cssSheets[0]);
        if (sheetPath)
            tools_string_copy(markup->css, sizeof(markup->css), sheetPath);
    }
    gX_Heap_SetBlockSize(&markup->elements, (gX_U32)sizeof(gX_MarkupElement));
    gX_Heap_SetMax(&markup->elements, gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS);
    gX_Heap_SetAmount(&markup->elements, 0);
    if (gX_Heap_Init(&markup->elements) != 0) return 0;
    gX_Tools_EditorSnapshotCtx ctx;
    if (!tools_snapshot_prepare(canvas, &ctx)) return 0;
    for (gX_U32 i = 0; i < ctx.liveCount; i++) {
        if (ctx.parent[i] != -1) continue;
        gX_MarkupElement *root =
            (gX_MarkupElement *)gX_Heap_Add(&markup->elements);
        if (!root) return 0;
        memset(root, 0, sizeof(*root));
        root->visible = 1;
        if (!tools_snapshot_fill(&ctx, (gX_I32)i, root)) return 0;
    }
    for (gX_U32 i = 0; i < ctx.liveCount; i++) {
        if (!ctx.visited[i]) return 0;
    }
    if (ctx.scriptConflict) return 0;
    if (ctx.script[0])
        tools_string_copy(markup->script, sizeof(markup->script), ctx.script);
    return 1;
}

//[ai: idea=GX-I302, reason="allow representable markup callbacks/layout/texture/shader modules in-place"]
static gX_I1 tools_data_markup_only(const gX_GUI_Element *el) {
    if (!el || el->datas.amount == 0) return 1;
    gX_I8 handler[gX_GUI_ELEMENT_CALLBACK_CTX_MAX] = {0};
    if (!gX_GUI_Markup_OnClickInfo(el, handler, sizeof(handler), NULL, 0)
        || !handler[0]) return 0;
    gX_U32 used = 0;
    for (gX_U32 i = 0; i < el->datas.amount; i++) {
        if (el->datas.meta && !el->datas.meta[i].USED) continue;
        used++;
    }
    return used == 1 ? 1 : 0;
}

static gX_I1 tools_type_markup_only(gX_GUI_Element_Type type) {
    switch (type) {
        case gX_GUI_ELEMENT_TYPE_UNKNOWN:
        case gX_GUI_ELEMENT_TYPE_RECT:
        case gX_GUI_ELEMENT_TYPE_LABEL:
        case gX_GUI_ELEMENT_TYPE_BUTTON:
        case gX_GUI_ELEMENT_TYPE_TEXTURE:
        case gX_GUI_ELEMENT_TYPE_SHADER:
        case gX_GUI_ELEMENT_TYPE_PANEL:
        case gX_GUI_ELEMENT_TYPE_CONTAINER:
            return 1;
        default:
            return 0;
    }
}

static gX_I1 tools_canvas_unsupported(const gX_GUI_Canvas *canvas) {
    if (!canvas) return 0;
    if (canvas->cssSheetCount > 1) return 1;
    const gX_GUI_Element *elements = (const gX_GUI_Element *)canvas->elements.data;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (canvas->elements.meta && !canvas->elements.meta[i].USED) continue;
        const gX_GUI_Element *el = &elements[i];
        if (!tools_type_markup_only(el->type)) return 1;
        if (el->animations.amount || el->attributes.amount || el->colors.amount
            || el->models.amount || el->shapes.amount || el->sounds.amount
            || el->timers.amount || el->textinputs.amount) return 1;
        if (el->layouts.amount > 1) return 1;
        if (el->textures.amount > 1 || el->shaders.amount > 1) return 1;
        if (el->textures.amount > 0) {
            if (!el->textures.data) return 1;
            const gX_GUI_Element_Texture *tx =
                (const gX_GUI_Element_Texture *)el->textures.data;
            if (!tx->texturePath[0]) return 1;
        }
        if (el->shaders.amount > 0) {
            if (!el->shaders.data) return 1;
            const gX_GUI_Element_Shader *sh =
                (const gX_GUI_Element_Shader *)el->shaders.data;
            if (!sh->fragPath[0]) return 1;
        }
        if (!tools_data_markup_only(el)) return 1;
        if (tools_live_text_count(el) > 1) return 1;
    }
    return 0;
}

static gX_I0 tools_save_error(const gX_I8 *message) {
    if (message && message[0]) {
        strncpy(s_saveError, message, sizeof(s_saveError) - 1);
        s_saveError[sizeof(s_saveError) - 1] = '\0';
        gX_TraceLog(gX_LOG_ERROR, "%s", s_saveError);
    } else {
        s_saveError[0] = '\0';
    }
}

//[ai: idea=GX-I294, reason="refuse lossy in-place snapshots and keep original bytes on capture failure"]
extern "C" gX_I32 gX_Tools_Editor_SaveSnapshot(gX_I0) {
    s_saveError[0] = '\0';
    if (s_openDocumentPending) {
        tools_save_error((const gX_I8 *)"Tools: initial markup build pending — save destination locked");
        return 1;
    }
    if (!s_savePath[0]) {
        tools_save_error((const gX_I8 *)"Tools: no save path set");
        return 1;
    }
    //ai: the GUI-editor save path also honors the harness guard. Without this
    //   a gate-launched editor could rewrite the shipped markup it verifies.
    if (getenv("GX_NO_SETTINGS_SAVE")
        && tools_path_under_resources(s_savePath)) {
        gX_I8 guardError[384];
        snprintf((char *)guardError, sizeof(guardError),
            "Tools: refusing to overwrite shipped GUI markup under the harness guard: %s",
            (const char *)s_savePath);
        tools_save_error(guardError);
        return 1;
    }
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    if (!canvas) {
        tools_save_error((const gX_I8 *)"Tools: no target canvas");
        return 1;
    }
    if (s_editorOpened
        && (!s_viewSaved || s_viewCanvasGeneration != canvas->buildGeneration)) {
        tools_save_error((const gX_I8 *)"Tools: target canvas changed; save destination cleared");
        return 1;
    }
    gX_I1 sameDocument = (s_markupPath[0] && tools_path_same(s_savePath, s_markupPath)) ? 1 : 0;
    gX_I1 inPlace = sameDocument;
    //[ai: idea=GX-I300, reason="refuse flat-save inputs the markup builder cannot reconstruct losslessly"]
    //[ai: idea=GX-I302, reason="nested layout trees and authored callbacks now round-trip"]
    {
        const gX_GUI_Element *live = (const gX_GUI_Element *)canvas->elements.data;
        for (gX_U32 i = 0; live && i < canvas->elements.amount; i++) {
            if (canvas->elements.meta && !canvas->elements.meta[i].USED) continue;
            const gX_GUI_Element *el = &live[i];
            if (tools_live_text_count(el) > 1) {
                tools_save_error((const gX_I8 *)"Tools: save refused — multiple text modules are not representable in flat markup");
                return 1;
            }
            if (!isfinite(el->rect.x) || !isfinite(el->rect.y)
                || !isfinite(el->rect.width) || !isfinite(el->rect.height)
                || el->rect.x < 0.0f || el->rect.y < 0.0f
                || el->rect.width <= 0.0f || el->rect.height <= 0.0f) {
                tools_save_error((const gX_I8 *)"Tools: save refused — off-grid negative or zero-size geometry cannot round-trip through grid markup");
                return 1;
            }
        }
    }
    gX_Markup markup;
    if (!tools_snapshot_canvas(canvas, &markup)) {
        gX_GUI_Markup_Clear(&markup);
        tools_save_error((const gX_I8 *)"Tools: snapshot failed (128-element limit or allocation error) — file unchanged");
        return 1;
    }
    {
        gX_U32 total = 0;
        if (!gX_GUI_Markup_Validate(&markup, &total)) {
            gX_GUI_Markup_Clear(&markup);
            tools_save_error((const gX_I8 *)"Tools: snapshot failed (invalid nested markup total/depth) — file unchanged");
            return 1;
        }
    }
    if (inPlace) {
        if (tools_canvas_unsupported(canvas)) {
            gX_GUI_Markup_Clear(&markup);
            tools_save_error((const gX_I8 *)"Tools: in-place save refused (live runtime modules or multiple stylesheets are not representable in markup) — choose a different path to export a flat visual snapshot");
            return 1;
        }
        FILE *existing = fopen((const char *)s_savePath, "rb");
        if (existing) {
            fclose(existing);
            gX_Markup original;
            if (gX_GUI_Markup_Load(&original, s_savePath) != 0) {
                gX_GUI_Markup_Clear(&markup);
                tools_save_error((const gX_I8 *)"Tools: in-place save refused (cannot verify authored markup) — choose a different path to export a flat visual snapshot");
                return 1;
            }
            //[ai: idea=GX-I302, reason="root css/script are not editable in the GUI editor, so preserve them when the live canvas has no metadata"]
            if (!markup.css[0] && original.css[0])
                tools_string_copy(markup.css, sizeof(markup.css), original.css);
            if (!markup.script[0] && original.script[0])
                tools_string_copy(markup.script, sizeof(markup.script), original.script);
            gX_GUI_Markup_Clear(&original);
        }
    }
    gX_I32 err = gX_GUI_Markup_Save(&markup, s_savePath);
    gX_GUI_Markup_Clear(&markup);
    if (err != 0) {
        tools_save_error((const gX_I8 *)"Tools: markup save failed");
        return 1;
    }
    if (!sameDocument && !s_markupPath[0]) {
        tools_string_copy(s_markupPath, sizeof(s_markupPath), s_savePath);
        s_documentAuthored = 1;
        sameDocument = 1;
        if (s_reloadPendingCanvas == s_targetCanvas) {
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR_SYSTEM: pending reload cancelled by first document save canvas=%d",
                s_targetCanvas);
            tools_clear_reload_pending();
        }
    }
    if (sameDocument) {
        if (s_guiDirty) gX_TraceLog(gX_LOG_INFO, "Tools: GUI editor saved clean");
        s_guiDirty = 0;
    } else {
        gX_TraceLog(gX_LOG_INFO,
            "Tools: GUI editor exported markup snapshot; opened document remains %s",
            s_guiDirty ? "dirty" : "clean");
    }
    return 0;
}

//opencode: headless round-trip pin for the editor snapshot path (canvas ->
//   markup file -> load -> rebuild). Types, names, rects, colors, layers,
//   visibility, and the first text must survive; the fixture elements are
//   named so the snapshot includes them (unnamed elements are editor-skipped).
extern "C" gX_I32 gX_Tools_Editor_TestSnapshotRoundTrip(gX_I0) {
    //opencode: per-process path — parallel suite instances (concurrent audit
    //   captures) must not clobber each other's snapshot file.
    gX_I8 pathBuf[160];
    snprintf((char *)pathBuf, sizeof(pathBuf),
        "/tmp/gx_test_%ld_gui_snapshot.json", (long)getpid());
    const gX_I8 *path = pathBuf;
    gX_I32 errors = 0;
    gX_I32 named = 0;
    gX_GUI_Canvas source = {0};
    gX_GUI_Canvas rebuilt = {0};
    gX_Markup markup = {0};
    gX_Markup loaded = {0};
    gX_I1 sourceLoaded = false;
    gX_I1 rebuiltLoaded = false;
    struct Fixture {
        const gX_I8 *name;
        gX_GUI_Element_Type type;
        gX_Rectangle rect;
        const gX_I8 *text;
        gX_I1 visible;
        gX_Color color;
        gX_U32 layer;
    };
    const struct Fixture fixture[5] = {
        {"snap-panel", gX_GUI_ELEMENT_TYPE_PANEL, {100, 100, 400, 300}, "", 1, {10, 20, 30, 255}, 3},
        {"snap-title", gX_GUI_ELEMENT_TYPE_LABEL, {120, 120, 360, 40}, "Snapshot title", 1, {200, 210, 220, 255}, 2},
        {"snap-button", gX_GUI_ELEMENT_TYPE_BUTTON, {120, 180, 200, 60}, "Press", 1, {40, 80, 160, 255}, 1},
        {"snap-hidden", gX_GUI_ELEMENT_TYPE_RECT, {520, 100, 100, 100}, "", 0, {90, 0, 0, 255}, 0},
        {"snap-rich", gX_GUI_ELEMENT_TYPE_RECT, {123.5f, 234.25f, 111.1f, 77.7f}, "", 1, {0, 0, 0, 0}, 5},
    };

    if (gX_GUI_Canvas_Load(&source) != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: source canvas");
        return 1;
    }
    sourceLoaded = true;
    source.canvasBox = (gX_Rectangle){0, 0, 1001, 701};
    for (gX_U32 i = 0; i < 5; i++) {
        gX_I32 slot = gX_GUI_Canvas_Add_Element(&source);
        if (slot < 0) { errors++; continue; }
        gX_GUI_Element *element = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(&source.elements, (gX_U32)slot);
        if (!element) { errors++; continue; }
        tools_string_copy(element->name, sizeof(element->name), fixture[i].name);
        element->type = fixture[i].type;
        element->rect = fixture[i].rect;
        element->visible = fixture[i].visible;
        element->color = fixture[i].color;
        element->layer = fixture[i].layer;
        if (fixture[i].text[0]) {
            if (gX_GUI_Element_Add_Text(element) == 0) {
                gX_GUI_Element_Text *text = gX_GUI_Element_Text_Get(element, 0);
                if (text) tools_string_copy(text->text, sizeof(text->text), fixture[i].text);
            } else {
                errors++;
            }
        }
        if (strcmp(fixture[i].name, "snap-rich") == 0) {
            tools_string_copy(element->description, sizeof(element->description),
                (const gX_I8 *)"rich authoring note");
            element->margin[0] = 0.25f;
            element->margin[1] = 0.5f;
            element->margin[2] = 0.75f;
            element->margin[3] = 1.0f;
            element->flexGrow = 2.0f;
            element->flexMin[0] = 0.5f;
            element->flexMin[1] = 0.25f;
            element->flexMax[0] = 6.0f;
            element->flexMax[1] = 4.0f;
            element->tag = 42;
            element->cornerRadius = 7.5f;
            element->params.scale = (gX_F32v2){1.5f, 0.75f};
            element->params.angle = 27.5f;
            element->state.HOVERABLE = 1;
            element->state.FOCUSABLE = 1;
            element->state.IGNORE_OCCLUSION = 1;
            element->stateRendering.RECT_NO_DRAW = 0;
            element->stateRendering.RECT_DRAW_WIRE = 1;
            element->stateRendering.TEXT_SHADOW = 1;
            element->stateRendering.TEXT_CENTER_X = 1;
            element->stateRendering.GRADIENT_ENABLE = 1;
            element->stateRendering.GRADIENT_STATE = 2;
            element->stateRendering.SURFACE_DEPTH = 3;
            element->stateRendering.TOOLTIP_CURSOR_ONLY = 1;
            if (gX_GUI_Element_Add_Text(element) == 0) {
                gX_GUI_Element_Text *text = gX_GUI_Element_Text_Get(element, 0);
                if (text) {
                    text->text[0] = '\0';
                    text->fontSize = 19.5f;
                    text->color = (gX_Color){12, 34, 56, 78};
                    text->colorOriginal = text->color;
                    text->offset = (gX_F32v2){-7.25f, 11.5f};
                    text->spacing = 3;
                    text->lineSpacing = 1.25f;
                    text->wrap = 1;
                    text->sdf = 1;
                    text->autoShrink = 1;
                    text->draw = 0;
                    tools_text_sync_length(text);
                }
            } else {
                errors++;
            }
        }
    }

    if (!tools_snapshot_canvas(&source, &markup)) {
        gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: snapshot capture");
        errors++;
    }
    if (errors == 0 && gX_GUI_Markup_Save(&markup, path) != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: save '%s'", path);
        errors++;
    }
    gX_GUI_Markup_Clear(&markup);
    if (errors == 0 && gX_GUI_Markup_Load(&loaded, path) != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: load '%s'", path);
        errors++;
    }
    if (gX_GUI_Canvas_Load(&rebuilt) == 0) {
        rebuiltLoaded = true;
        rebuilt.canvasBox = source.canvasBox;
        gX_GUI_Markup_Build(&loaded, &rebuilt);
    } else {
        errors++;
    }

    if (errors == 0) {
        const gX_GUI_Element *sourceElements = (const gX_GUI_Element *)source.elements.data;
        const gX_GUI_Element *rebuiltElements = (const gX_GUI_Element *)rebuilt.elements.data;
        for (gX_U32 i = 0; i < source.elements.amount; i++) {
            const gX_GUI_Element *wanted = &sourceElements[i];
            if (!wanted->name[0] || strcmp(wanted->name, "unnamed") == 0) continue;
            named++;
            const gX_GUI_Element *found = NULL;
            for (gX_U32 k = 0; k < rebuilt.elements.amount; k++) {
                if (rebuiltElements[k].name[0]
                    && strcmp(rebuiltElements[k].name, wanted->name) == 0) {
                    found = &rebuiltElements[k];
                    break;
                }
            }
            if (!found) {
                gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: '%s' missing after rebuild", wanted->name);
                errors++;
                continue;
            }
            if (found->type != wanted->type) {
                gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: '%s' type %d != %d",
                    wanted->name, (gX_I32)found->type, (gX_I32)wanted->type);
                errors++;
            }
            if (fabsf(found->rect.x - wanted->rect.x) > 0.25f
                || fabsf(found->rect.y - wanted->rect.y) > 0.25f
                || fabsf(found->rect.width - wanted->rect.width) > 0.25f
                || fabsf(found->rect.height - wanted->rect.height) > 0.25f) {
                gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: '%s' rect (%.0f,%.0f,%.0f,%.0f) != (%.0f,%.0f,%.0f,%.0f)",
                    wanted->name, found->rect.x, found->rect.y, found->rect.width, found->rect.height,
                    wanted->rect.x, wanted->rect.y, wanted->rect.width, wanted->rect.height);
                errors++;
            }
            if ((found->visible != 0) != (wanted->visible != 0)) {
                gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: '%s' visibility", wanted->name);
                errors++;
            }
            if (found->color.r != wanted->color.r || found->color.g != wanted->color.g
                || found->color.b != wanted->color.b || found->color.a != wanted->color.a) {
                gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: '%s' color", wanted->name);
                errors++;
            }
            if (found->layer != wanted->layer) {
                gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: '%s' layer %u != %u",
                    wanted->name, found->layer, wanted->layer);
                errors++;
            }
            if (wanted->texts.amount > 0 && wanted->texts.data) {
                const gX_GUI_Element_Text *wantedText = (const gX_GUI_Element_Text *)wanted->texts.data;
                gX_I1 present = false;
                if (found->texts.amount > 0 && found->texts.data) {
                    const gX_GUI_Element_Text *foundText = (const gX_GUI_Element_Text *)found->texts.data;
                    present = strcmp(foundText->text, wantedText->text) == 0;
                }
                for (gX_U32 k = 0; !present && k < rebuilt.elements.amount; k++) {
                    if (rebuiltElements[k].texts.amount > 0 && rebuiltElements[k].texts.data) {
                        const gX_GUI_Element_Text *text = (const gX_GUI_Element_Text *)rebuiltElements[k].texts.data;
                        present = strcmp(text->text, wantedText->text) == 0;
                    }
                }
                if (!present) {
                    gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: '%s' text lost", wanted->name);
                    errors++;
                }
            }
            if (strcmp(wanted->name, "snap-rich") == 0) {
                gX_I1 richOk = 1;
                if (fabsf(found->params.scale.x - wanted->params.scale.x) > 0.001f
                    || fabsf(found->params.scale.y - wanted->params.scale.y) > 0.001f
                    || fabsf(found->params.angle - wanted->params.angle) > 0.001f
                    || strcmp((const char *)found->description,
                        (const char *)wanted->description) != 0
                    || fabsf(found->margin[0] - wanted->margin[0]) > 0.001f
                    || fabsf(found->margin[1] - wanted->margin[1]) > 0.001f
                    || fabsf(found->margin[2] - wanted->margin[2]) > 0.001f
                    || fabsf(found->margin[3] - wanted->margin[3]) > 0.001f
                    || fabsf(found->flexGrow - wanted->flexGrow) > 0.001f
                    || fabsf(found->flexMin[0] - wanted->flexMin[0]) > 0.001f
                    || fabsf(found->flexMin[1] - wanted->flexMin[1]) > 0.001f
                    || fabsf(found->flexMax[0] - wanted->flexMax[0]) > 0.001f
                    || fabsf(found->flexMax[1] - wanted->flexMax[1]) > 0.001f
                    || found->tag != wanted->tag
                    || fabsf(found->cornerRadius - wanted->cornerRadius) > 0.001f)
                    richOk = 0;
                if (found->state.HOVERABLE != wanted->state.HOVERABLE
                    || found->state.FOCUSABLE != wanted->state.FOCUSABLE
                    || found->state.IGNORE_OCCLUSION != wanted->state.IGNORE_OCCLUSION
                    || found->state.DISABLED != wanted->state.DISABLED)
                    richOk = 0;
                gX_GUI_Element_Rendering_Bitmask fb, wb;
                fb.rendering = found->stateRendering;
                wb.rendering = wanted->stateRendering;
                if (fb.bits != wb.bits) richOk = 0;
                if (found->texts.amount != 1 || !found->texts.data)
                    richOk = 0;
                else if (wanted->texts.amount == 1 && wanted->texts.data) {
                    const gX_GUI_Element_Text *ft = (const gX_GUI_Element_Text *)found->texts.data;
                    const gX_GUI_Element_Text *wt = (const gX_GUI_Element_Text *)wanted->texts.data;
                    if (strcmp((const char *)ft->text, (const char *)wt->text) != 0
                        || ft->length != wt->length
                        || fabsf(ft->fontSize - wt->fontSize) > 0.001f
                        || fabsf(ft->offset.x - wt->offset.x) > 0.001f
                        || fabsf(ft->offset.y - wt->offset.y) > 0.001f
                        || ft->spacing != wt->spacing
                        || fabsf(ft->lineSpacing - wt->lineSpacing) > 0.001f
                        || (ft->wrap != 0) != (wt->wrap != 0)
                        || (ft->sdf != 0) != (wt->sdf != 0)
                        || (ft->autoShrink != 0) != (wt->autoShrink != 0)
                        || (ft->draw != 0) != (wt->draw != 0)
                        || ft->color.r != wt->color.r || ft->color.g != wt->color.g
                        || ft->color.b != wt->color.b || ft->color.a != wt->color.a
                        || ft->colorOriginal.r != wt->colorOriginal.r
                        || ft->colorOriginal.a != wt->colorOriginal.a)
                        richOk = 0;
                }
                if (!richOk) {
                    gX_TraceLog(gX_LOG_INFO,
                        "GUI SNAPSHOT roundtrip FAIL: rich properties lost (render %u/%u)",
                        (unsigned)fb.bits, (unsigned)wb.bits);
                    errors++;
                }
            }
        }
    }

    gX_GUI_Markup_Clear(&loaded);
    if (rebuiltLoaded) gX_GUI_Canvas_Unload(&rebuilt);
    if (sourceLoaded) gX_GUI_Canvas_Unload(&source);
    remove((char *)path);
    if (errors == 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip tests: all passed (named=%d)", named);
    }
    return errors;
}

//=============================================================================
// actions
//=============================================================================

static gX_I0 tools_add_element(gX_I32 kind) {
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    if (!canvas) return;
    tools_undo_push(canvas);
    gX_I32 idx = gX_GUI_Canvas_Add_Element(canvas);
    if (idx < 0) return;
    gX_GUI_Element *el = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(&canvas->elements, (gX_U32)idx);
    if (!el) return;
    el->rect = (gX_Rectangle){ 200, 200, 300, 60 };
    el->visible = 1;
    const gX_I8 *defaultName = (const gX_I8 *)"rect";
    const gX_I8 *defaultText = NULL;
    switch (kind) {
        case 1:
            el->type = gX_GUI_ELEMENT_TYPE_LABEL;
            defaultName = (const gX_I8 *)"label";
            defaultText = (const gX_I8 *)"Label";
            break;
        case 2:
            el->type = gX_GUI_ELEMENT_TYPE_BUTTON;
            gX_GUI_Element_MakeClickable(el);
            defaultName = (const gX_I8 *)"button";
            defaultText = (const gX_I8 *)"Button";
            el->stateRendering.TEXT_CENTER_X = true;
            el->stateRendering.TEXT_CENTER_Y = true;
            break;
        case 3:
            el->type = gX_GUI_ELEMENT_TYPE_PANEL;
            defaultName = (const gX_I8 *)"panel";
            break;
        case 4:
            el->type = gX_GUI_ELEMENT_TYPE_TEXTURE;
            defaultName = (const gX_I8 *)"texture";
            break;
        case 5:
            el->type = gX_GUI_ELEMENT_TYPE_CONTAINER;
            defaultName = (const gX_I8 *)"container";
            el->rect.width = 320.0f;
            el->rect.height = 200.0f;
            if (gX_GUI_Element_Add_Layout(el) != 0) {
                gX_GUI_Canvas_Remove_Element(canvas, (gX_U32)idx);
                return;
            }
            break;
        default:
            el->type = gX_GUI_ELEMENT_TYPE_RECT;
            break;
    }
    tools_string_copy(el->name, sizeof(el->name), defaultName);
    if (defaultText) {
        if (gX_GUI_Element_Add_Text(el) != 0) {
            gX_GUI_Canvas_Remove_Element(canvas, (gX_U32)idx);
            return;
        }
        gX_GUI_Element_Text *text = gX_GUI_Element_Text_Get(el, 0);
        if (text) {
            tools_string_copy(text->text, sizeof(text->text), defaultText);
            tools_text_sync_length(text);
        }
    }
    tools_selection_set(canvas, idx);
    tools_mark_dirty();
    gX_TraceLog(gX_LOG_INFO, "Tools: added element %i (kind %i)", idx, kind);
}

static gX_I0 tools_remove_element(gX_I32 idx) {
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    if (!canvas) return;
    if (idx < 0 || (gX_U32)idx >= canvas->elements.amount) return;
    tools_undo_push(canvas);
    gX_GUI_Canvas_Remove_Element(canvas, (gX_U32)idx);
    if (tools_selection_index(canvas) == idx) tools_selection_clear();
    tools_mark_dirty();
    gX_TraceLog(gX_LOG_INFO, "Tools: removed element %i", idx);
}

static gX_I0 tools_duplicate_element(gX_I32 idx) {
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    if (!canvas) return;
    if (idx < 0 || (gX_U32)idx >= canvas->elements.amount) return;
    gX_GUI_Element *src = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
        &canvas->elements, (gX_U32)idx);
    if (!src || !canvas->elements.meta || !canvas->elements.meta[idx].USED)
        return;
    tools_undo_push(canvas);
    gX_I32 nidx = gX_GUI_Canvas_Add_Element(canvas);
    if (nidx < 0) return;
    //[ai: idea=GX-I300, reason="heap growth on Add invalidates the source pointer; reacquire both slots"]
    src = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
        &canvas->elements, (gX_U32)idx);
    gX_GUI_Element *dst = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
        &canvas->elements, (gX_U32)nidx);
    if (!src || !dst || !tools_element_deep_copy(dst, src)) {
        gX_TraceLog(gX_LOG_WARNING,
            "Tools: duplicate failed (allocation) element %i", idx);
        if (dst) tools_element_sub_free(dst);
        gX_GUI_Canvas_Remove_Element(canvas, (gX_U32)nidx);
        return;
    }
    dst->rect.x += 16.0f;
    dst->rect.y += 16.0f;
    tools_selection_set(canvas, nidx);
    tools_mark_dirty();
    gX_TraceLog(gX_LOG_INFO, "Tools: duplicated element %i -> %i", idx, nidx);
}

static gX_U32 tools_live_element_count(gX_GUI_Canvas *canvas) {
    if (!canvas) return 0;
    if (!canvas->elements.meta) return canvas->elements.amount;
    gX_U32 count = 0;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++)
        if (canvas->elements.meta[i].USED) count++;
    return count;
}

static gX_I1 tools_document_established(gX_GUI_Canvas *canvas) {
    return (canvas && s_editorOpened && s_viewSaved
        && s_viewCanvasGeneration == canvas->buildGeneration
        && !s_openDocumentPending) ? 1 : 0;
}

//[ai: idea=GX-I348, reason="deferred automation waits for established document readiness and live element slots"]
static gX_I0 tools_apply_deferred_hooks(gX_GUI_Canvas *canvas) {
    if (!canvas || !tools_document_established(canvas)) return;
    gX_U32 live = tools_live_element_count(canvas);
    if (s_pendingSelect >= 0 && live > 0) {
        tools_selection_set(canvas, s_pendingSelect);
        s_pendingSelect = -1;
    }
    if (s_pendingSave[0]
        && (live > 0 || canvas->templateID == GX_GUI_TEMPLATE_MARKUP)) {
        tools_string_copy(s_savePath, sizeof(s_savePath), s_pendingSave);
        if (gX_Tools_Editor_SaveSnapshot() == 0) {
            gX_TraceLog(gX_LOG_INFO, "Tools: headless snapshot saved to '%s'", s_savePath);
        }
        s_pendingSave[0] = '\0';
    }
    if ((live > 0 || s_pendingAdd >= 0)
        && (s_pendingAdd >= 0 || s_pendingRemove >= 0
            || s_pendingUndo > 0 || s_pendingRedo > 0)) {
        gX_U32 before = live;
        if (s_pendingAdd >= 0) tools_add_element(s_pendingAdd);
        if (s_pendingRemove >= 0
            && s_pendingRemove < (gX_I32)canvas->elements.amount) {
            tools_remove_element(s_pendingRemove);
            tools_selection_clear();
        }
        for (gX_I32 ui = 0; ui < s_pendingUndo && ui < 32; ui++)
            tools_undo_pop(canvas);
        for (gX_I32 ui = 0; ui < s_pendingRedo && ui < 32; ui++)
            tools_redo_pop(canvas);
        gX_U32 after = tools_live_element_count(canvas);
        gX_TraceLog(gX_LOG_INFO,
            "Tools: deferred hooks applied (add=%i rm=%i undo=%i redo=%i) used %u -> %u (amount %u)",
            s_pendingAdd, s_pendingRemove, s_pendingUndo, s_pendingRedo,
            before, after, canvas->elements.amount);
        s_pendingAdd = -1;
        s_pendingRemove = -1;
        s_pendingUndo = 0;
        s_pendingRedo = 0;
    }
}

//=============================================================================
// editor panels
//=============================================================================

static gX_I0 tools_panel_tree(gX_GUI_Canvas *canvas) {
    gX_I32 selectionIndex = tools_selection_index(canvas);
    if (!ImGui::CollapsingHeader("Elements", ImGuiTreeNodeFlags_DefaultOpen)) return;
    const gX_GUI_Element *elems = (const gX_GUI_Element *)canvas->elements.data;
    //[ai: idea=GX-I300, reason="tree lists live slots in topmost draw order, never dead heap holes"]
    gX_U32 order[gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS];
    gX_U32 count = 0;
    gX_GUI_Canvas_BuildDrawOrder(canvas, order,
        gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS, &count);
    for (gX_U32 oi = count; oi > 0; oi--) {
        gX_U32 i = order[oi - 1];
        const gX_GUI_Element *el = &elems[i];
        //opencode: v0.6.6 — substring filter (empty matches all)
        if (s_treeFilter[0]) {
            gX_I8 nmLower[128], fLower[64];
            gX_I32 ni = 0;
            for (; el->name[ni] && ni < 127; ni++)
                nmLower[ni] = (el->name[ni] >= 'A' && el->name[ni] <= 'Z') ? (gX_I8)(el->name[ni] + 32) : el->name[ni];
            nmLower[ni] = '\0';
            gX_I32 fi2 = 0;
            for (; s_treeFilter[fi2] && fi2 < 63; fi2++)
                fLower[fi2] = (s_treeFilter[fi2] >= 'A' && s_treeFilter[fi2] <= 'Z') ? (gX_I8)(s_treeFilter[fi2] + 32) : s_treeFilter[fi2];
            fLower[fi2] = '\0';
            if (!strstr(nmLower, fLower)) continue;
        }
        const gX_I8 *ts = gX_GUI_Element_Type_String((gX_I32)el->type);
        gX_I8 label[160];
        gX_I8 fallbackName[120] = {0};
        //ai: native template rows often have no authored name. Use the first
        //   text line so the tree is scannable, and never print bare UNKNOWN.
        const gX_I8 *displayName = el->name[0] ? el->name : NULL;
        if (!displayName && el->texts.amount > 0 && el->texts.data) {
            const gX_GUI_Element_Text *text =
                (const gX_GUI_Element_Text *)el->texts.data;
            if (text->text[0]) {
                snprintf((char *)fallbackName, sizeof(fallbackName), "\"%.110s\"",
                    (const char *)text->text);
                displayName = fallbackName;
            }
        }
        if (!displayName) displayName = "(unnamed)";
        const gX_I8 *typeLabel = (ts && strcmp((const char *)ts, "UNKNOWN") != 0)
            ? ts : (const gX_I8 *)"element";
        gX_U32 rowId = el->id ? el->id : (gX_U32)i;
        //opencode: dock hardening — elide the name to the row width (slim
        //   dock clipped mid-word); id/type stay, full label on tooltip.
        {
            gX_I8 nmShow[120];
            strncpy(nmShow, displayName, sizeof(nmShow) - 1);
            nmShow[sizeof(nmShow) - 1] = '\0';
            gX_F32 avail = ImGui::GetContentRegionAvail().x - 8.0f;
            gX_I32 nmLen = (gX_I32)strlen(nmShow);
            gX_I1 cut = 0;
            //opencode: hidden marker — invisible elements (NO_DRAW/alpha 0)
            //   show why their marker floats over empty canvas.
            const gX_I8 *hid = (el->stateRendering.RECT_NO_DRAW || (el->color.a == 0))
                ? (const gX_I8 *)" (hidden)" : (const gX_I8 *)"";
            snprintf(label, sizeof(label), "[%u] %s %s%s##el%u", rowId,
                nmShow, typeLabel, hid, i);
            while ((nmLen > 4) && (avail > 40.0f) && (ImGui::CalcTextSize(label).x > avail)) {
                nmLen--;
                nmShow[nmLen] = '\0';
                cut = 1;
                snprintf(label, sizeof(label), "[%u] %s %s%s##el%u", rowId,
                    nmShow, typeLabel, hid, i);
            }
            if (cut && (nmLen > 3)) {
                nmShow[nmLen - 3] = '.';
                nmShow[nmLen - 2] = '.';
                nmShow[nmLen - 1] = '.';
                nmShow[nmLen] = '\0';
                snprintf(label, sizeof(label), "[%u] %s %s%s##el%u", rowId,
                    nmShow, typeLabel, hid, i);
            }
            //ai: unnamed template rows elide to a bare "u..." in a slim dock;
            //   fall back to the type alone so the row still says something.
            if (cut && (strcmp(displayName, "(unnamed)") == 0
                    || strcmp(displayName, "unnamed") == 0)) {
                snprintf(label, sizeof(label), "[%u] %s##el%u", rowId,
                    typeLabel, i);
            }
        }
        //opencode: visibility eye-toggle — same row, undoable, so hiding
        //   needs no trip to Properties. Mutable lookup: elems[] is const.
        {
            gX_GUI_Element *mut = &((gX_GUI_Element *)canvas->elements.data)[i];
            ImGui::PushID((gX_I32)i);
            if (ImGui::SmallButton(mut->visible ? "o" : "x")) {
                tools_undo_push(canvas);
                mut->visible = mut->visible ? 0 : 1;
                tools_mark_dirty();
            }
            ImGui::PopID();
            if (ImGui::IsItemHovered())
                ImGui::SetTooltip(mut->visible ? "hide element" : "show element");
            ImGui::SameLine();
        }
        //opencode: family tint — rows scan by type at a glance (green =
        //   interactive, lavender = media, cool gray = structural, white =
        //   label/meta). Selected rows keep the tint; ImGui's selected bg
        //   stays readable under all four.
        {
            ImVec4 tc(0.94f, 0.94f, 0.94f, 1.0f);
            switch (el->type) {
                case gX_GUI_ELEMENT_TYPE_BUTTON:
                case gX_GUI_ELEMENT_TYPE_SLIDER:
                case gX_GUI_ELEMENT_TYPE_CHECKBOX:
                case gX_GUI_ELEMENT_TYPE_DROPDOWN:
                case gX_GUI_ELEMENT_TYPE_RADIO:
                case gX_GUI_ELEMENT_TYPE_TOGGLE:
                case gX_GUI_ELEMENT_TYPE_PROGRESS:
                case gX_GUI_ELEMENT_TYPE_TEXTINPUT:
                case gX_GUI_ELEMENT_TYPE_STEPPER:
                case gX_GUI_ELEMENT_TYPE_SCROLLLIST:
                case gX_GUI_ELEMENT_TYPE_TABPANEL:
                case gX_GUI_ELEMENT_TYPE_SPINNER:
                    tc = ImVec4(0.55f, 0.86f, 0.55f, 1.0f);
                    break;
                case gX_GUI_ELEMENT_TYPE_TEXTURE:
                case gX_GUI_ELEMENT_TYPE_SHADER:
                case gX_GUI_ELEMENT_TYPE_MODEL:
                    tc = ImVec4(0.86f, 0.66f, 0.94f, 1.0f);
                    break;
                case gX_GUI_ELEMENT_TYPE_RECT:
                case gX_GUI_ELEMENT_TYPE_PANEL:
                case gX_GUI_ELEMENT_TYPE_CONTAINER:
                case gX_GUI_ELEMENT_TYPE_SHAPE:
                    tc = ImVec4(0.59f, 0.67f, 0.82f, 1.0f);
                    break;
                default:
                    break;
            }
            ImGui::PushStyleColor(ImGuiCol_Text, tc);
        }
        if (ImGui::Selectable(label, (gX_I32)i == selectionIndex)) {
            tools_selection_set(canvas, (gX_I32)i);
            selectionIndex = (gX_I32)i;
        }
        ImGui::PopStyleColor();
        //opencode: v0.6.9 — full label on hover (slim dock clips rows).
        if (ImGui::IsItemHovered())
            ImGui::SetTooltip("[%u] %s %s", rowId, displayName, typeLabel);
    }
}

//ai: GUI-H2 — ImGui ColorEdit4 reads float[4]; gX_Color is four bytes. Convert
//   explicitly instead of casting the byte storage to float pointers.
static gX_U8 tools_color_byte(gX_F32 value) {
    if (value <= 0.0f) return 0;
    if (value >= 1.0f) return 255;
    return (gX_U8)(value * 255.0f + 0.5f);
}

//[ai: idea=GX-I299, reason="per-widget history commits only after a real change and coalesces one active gesture"]
static gX_I0 tools_property_begin_edit(gX_GUI_Canvas *canvas, ImGuiID key) {
    if (!canvas) return;
    if (s_propertyEditGesture != key) {
        tools_undo_push(canvas);
        s_propertyEditGesture = key;
    }
    tools_mark_dirty();
}

static gX_I0 tools_property_gesture_end_frame(gX_I0) {
    if (!s_propertyEditGesture) return;
    if (ImGui::IsAnyItemActive()) return;
    if (ImGui::IsPopupOpen((const char *)0, (ImGuiPopupFlags)(
            ImGuiPopupFlags_AnyPopupId | ImGuiPopupFlags_AnyPopupLevel)))
        return;
    s_propertyEditGesture = 0;
}

static gX_I1 tools_property_drag_float(gX_GUI_Canvas *canvas,
    const gX_I8 *label, gX_F32 *target, gX_F32 speed, gX_F32 min,
    gX_F32 max, const char *format) {
    if (!target) return 0;
    float value = *target;
    ImGuiID key = ImGui::GetID(label);
    if (!ImGui::DragFloat(label, &value, speed, min, max, format)) return 0;
    tools_property_begin_edit(canvas, key);
    *target = (gX_F32)value;
    return 1;
}

static gX_I1 tools_property_drag_int(gX_GUI_Canvas *canvas,
    const gX_I8 *label, gX_I32 *target, gX_I32 speed, gX_I32 min,
    gX_I32 max) {
    if (!target) return 0;
    gX_I32 value = *target;
    ImGuiID key = ImGui::GetID(label);
    if (!ImGui::DragInt(label, &value, speed, min, max)) return 0;
    tools_property_begin_edit(canvas, key);
    *target = value;
    return 1;
}

static gX_I1 tools_property_checkbox(gX_GUI_Canvas *canvas,
    const gX_I8 *label, bool *value) {
    ImGuiID key = ImGui::GetID(label);
    if (!ImGui::Checkbox(label, value)) return 0;
    tools_property_begin_edit(canvas, key);
    return 1;
}

static gX_I1 tools_color_edit4(gX_GUI_Canvas *canvas, const gX_I8 *label,
    gX_Color *color, ImGuiColorEditFlags flags) {
    if (!color) return 0;
    float channels[4] = {
        color->r / 255.0f,
        color->g / 255.0f,
        color->b / 255.0f,
        color->a / 255.0f,
    };
    ImGuiID key = ImGui::GetID(label);
    gX_I1 changed = ImGui::ColorEdit4(label, channels, flags);
    if (changed) {
        tools_property_begin_edit(canvas, key);
        color->r = tools_color_byte(channels[0]);
        color->g = tools_color_byte(channels[1]);
        color->b = tools_color_byte(channels[2]);
        color->a = tools_color_byte(channels[3]);
    }
    return changed;
}

static gX_I1 tools_property_text_field(gX_GUI_Canvas *canvas,
    const gX_I8 *label, const gX_I8 *hint, gX_I8 *target, gX_U32 capacity) {
    if (!target || capacity == 0) return 0;
    gX_I8 buffer[256];
    gX_U32 cap = capacity;
    if (cap > sizeof(buffer)) cap = (gX_U32)sizeof(buffer);
    tools_string_copy(buffer, cap, target);
    ImGuiID key = ImGui::GetID(label);
    gX_I1 changed = hint
        ? ImGui::InputTextWithHint(label, hint, (char *)buffer, cap)
        : ImGui::InputText(label, (char *)buffer, cap);
    if (!changed) return 0;
    tools_property_begin_edit(canvas, key);
    tools_string_copy(target, capacity, buffer);
    return 1;
}

static const gX_GUI_Element *tools_layout_parent(const gX_GUI_Canvas *canvas,
    const gX_GUI_Element *el) {
    if (!canvas || !el || !canvas->elements.data) return NULL;
    const gX_GUI_Element *elements = (const gX_GUI_Element *)canvas->elements.data;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (canvas->elements.meta && !canvas->elements.meta[i].USED) continue;
        const gX_GUI_Element *parent = &elements[i];
        if (parent == el || parent->layouts.amount == 0 || !parent->layouts.data)
            continue;
        const gX_GUI_Element_Layout *layout =
            (const gX_GUI_Element_Layout *)parent->layouts.data;
        for (gX_U32 c = 0; c < layout->childCount
            && c < gX_GUI_ELEMENT_DEFAULT_MAX_LAYOUT_CHILDREN; c++) {
            if ((gX_U32)layout->children[c] == el->id) return parent;
        }
    }
    return NULL;
}

static gX_I0 tools_panel_properties(gX_GUI_Canvas *canvas) {
    gX_GUI_Element *el = tools_selection_resolve(canvas);
    //ai: the slim 175% dock clips "Properties"; keep a readable header.
    const gX_I8 *propsLabel =
        (ImGui::CalcTextSize("Properties").x + 24.0f
            <= ImGui::GetContentRegionAvail().x) ? "Properties" : "Props";
    if (!ImGui::CollapsingHeader(propsLabel, ImGuiTreeNodeFlags_DefaultOpen)) return;
    if (!el) {
        //opencode: empty-state guidance — the bare "no selection" left the
        //   whole column reading as dead (editor audit).
        ImGui::TextDisabled("no selection");
        ImGui::TextWrapped("Select a row or click an element.");
        ImGui::TextWrapped("o/x toggles row visibility.");
        ImGui::Text("elements: %u", canvas->elements.amount);
        return;
    }
    {
        ToolsUIIdScope core("props.core");
        const gX_I8 *typeName = gX_GUI_Element_Type_String((gX_I32)el->type);
        ImGui::TextDisabled("type: %s  id: %u",
            typeName ? (const char *)typeName : "UNKNOWN", el->id);
        if (canvas->cssSheetCount > 0 || el->cssClass[0] || el->cssStyle[0]) {
            ImGui::TextDisabled("CSS active: live values may be overridden");
            ImGui::SetItemTooltip("%u sheet(s)%s%s. CSS resolves every frame; inline style beats class rules.",
                canvas->cssSheetCount,
                el->cssClass[0] ? ", class matched" : "",
                el->cssStyle[0] ? ", inline style present" : "");
        }
        if (el->type == gX_GUI_ELEMENT_TYPE_CONTAINER || el->layouts.amount > 0) {
            ImGui::TextDisabled("Layout container: children resolve positions");
            ImGui::SetItemTooltip("Nested container tree and layout settings persist in saved markup.");
        }
        tools_property_text_field(canvas, "##name", "name",
            el->name, sizeof(el->name));
        tools_property_text_field(canvas, "##desc", "description",
            el->description, sizeof(el->description));
        tools_property_text_field(canvas, "##class", "class",
            el->cssClass, sizeof(el->cssClass));
        tools_property_text_field(canvas, "##style", "style",
            el->cssStyle, sizeof(el->cssStyle));
        tools_property_drag_float(canvas, "x", &el->rect.x,
            1.0f, -2048.0f, 2048.0f, "%.0f");
        ImGui::SetItemTooltip("Left edge, canvas pixels. Arrows nudge; drag on canvas to move.");
        tools_property_drag_float(canvas, "y", &el->rect.y,
            1.0f, -2048.0f, 2048.0f, "%.0f");
        ImGui::SetItemTooltip("Top edge, canvas pixels.");
        tools_property_drag_float(canvas, "w", &el->rect.width,
            1.0f, 0.0f, 2048.0f, "%.0f");
        ImGui::SetItemTooltip("Width, canvas pixels. White squares on canvas resize.");
        tools_property_drag_float(canvas, "h", &el->rect.height,
            1.0f, 0.0f, 2048.0f, "%.0f");
        ImGui::SetItemTooltip("Height, canvas pixels.");
        const gX_GUI_Element *layoutParent = tools_layout_parent(canvas, el);
        if (layoutParent) {
            ImGui::TextDisabled("layout child of %s: x/y/w/h resolve in container",
                layoutParent->name[0] ? (const char *)layoutParent->name : "(container)");
            ImGui::SetItemTooltip("Container layout rewrites this child's rect each frame; edit the container or margins in Layout.");
        }
        gX_F32 gxDiv = canvas->canvasBox.width > 0.0f
            ? canvas->canvasBox.width / 8.0f : 1.0f;
        gX_F32 gyDiv = canvas->canvasBox.height > 0.0f
            ? canvas->canvasBox.height / 8.0f : 1.0f;
        ImGui::TextDisabled("grid: %.2f, %.2f  %.2f x %.2f",
            el->rect.x / gxDiv, el->rect.y / gyDiv,
            el->rect.width / gxDiv, el->rect.height / gyDiv);
        ImGui::SetItemTooltip("Markup gx, gy, gw, gh (8x8 grid units).");
        tools_color_edit4(canvas, "color", &el->color,
            ImGuiColorEditFlags_AlphaBar | ImGuiColorEditFlags_NoInputs);
        ImGui::SetItemTooltip("Fill color + opacity. Transparent (A=0) hides the box but keeps children.");
        tools_property_drag_float(canvas, "Scl X", &el->params.scale.x,
            0.01f, 0.1f, 10.0f, "%.2f");
        ImGui::SetItemTooltip("Horizontal size multiplier around center (1 = off). Rects, SDF surfaces and textures scale; text layout does not.");
        tools_property_drag_float(canvas, "Scl Y", &el->params.scale.y,
            0.01f, 0.1f, 10.0f, "%.2f");
        ImGui::SetItemTooltip("Vertical size multiplier around center (1 = off).");
        tools_property_drag_float(canvas, "Ang", &el->params.angle,
            0.5f, -360.0f, 360.0f, "%.1f");
        ImGui::SetItemTooltip("Rotation in degrees. Texture elements rotate; scripts can read params.angle.");
        {
            bool visible = el->visible != 0;
            if (tools_property_checkbox(canvas, "visible", &visible))
                el->visible = visible ? 1 : 0;
        }
        ImGui::SetItemTooltip("Uncheck to hide (stays in list, skipped by hit-test).");
        gX_I32 layer = (gX_I32)el->layer;
        if (tools_property_drag_int(canvas, "Lyr", &layer, 1, 0, 255))
            el->layer = (gX_U8)layer;
        tools_property_drag_float(canvas, "cornerRadius", &el->cornerRadius,
            0.25f, -1.0f, 64.0f, "%.1f");
        ImGui::SetItemTooltip("-1 inherits theme corner radius; >= 0 overrides SDF corners.");
        tools_property_drag_int(canvas, "tag", &el->tag, 1, 0, 65535);
        ImGui::SetItemTooltip("User-defined group tag (0 = unset).");
    }

    {
        ToolsUIIdScope section("props.layout");
        if (ImGui::CollapsingHeader("layout")) {
            ImGui::TextDisabled("Box-model values in grid units (8x8 grid).");
            tools_property_drag_float(canvas, "margin top", &el->margin[0],
                0.05f, -8.0f, 8.0f, "%.2f");
            tools_property_drag_float(canvas, "margin right", &el->margin[1],
                0.05f, -8.0f, 8.0f, "%.2f");
            tools_property_drag_float(canvas, "margin bottom", &el->margin[2],
                0.05f, -8.0f, 8.0f, "%.2f");
            tools_property_drag_float(canvas, "margin left", &el->margin[3],
                0.05f, -8.0f, 8.0f, "%.2f");
            tools_property_drag_float(canvas, "flex grow", &el->flexGrow,
                0.05f, 0.0f, 32.0f, "%.2f");
            tools_property_drag_float(canvas, "flex min w", &el->flexMin[0],
                0.05f, 0.0f, 64.0f, "%.2f");
            tools_property_drag_float(canvas, "flex min h", &el->flexMin[1],
                0.05f, 0.0f, 64.0f, "%.2f");
            tools_property_drag_float(canvas, "flex max w", &el->flexMax[0],
                0.05f, 0.0f, 64.0f, "%.2f");
            tools_property_drag_float(canvas, "flex max h", &el->flexMax[1],
                0.05f, 0.0f, 64.0f, "%.2f");
            ImGui::SetItemTooltip("Flex values apply only inside layout containers.");
            gX_GUI_Element_Layout *layout = NULL;
            if (el->layouts.amount > 0 && el->layouts.data)
                layout = gX_GUI_Element_Layout_Get(el, 0);
            if (layout) {
                ImGui::Separator();
                ImGui::TextDisabled("Container layout");
                const char *displayNames[] = { "Block", "Flex row", "Flex column" };
                gX_I32 displayIdx = layout->display == gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_ROW
                    ? 1 : (layout->display == gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_COL ? 2 : 0);
                if (ImGui::Combo("display", &displayIdx, displayNames, 3)) {
                    tools_property_begin_edit(canvas, ImGui::GetID("display"));
                    layout->display = displayIdx == 1 ? gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_ROW
                        : (displayIdx == 2 ? gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_COL
                        : gX_GUI_ELEMENT_LAYOUT_DISPLAY_BLOCK);
                }
                const char *justifyNames[] = { "Start", "Center", "End", "Space between" };
                gX_I32 justifyIdx = layout->justify == gX_GUI_ELEMENT_LAYOUT_JUSTIFY_CENTER ? 1
                    : (layout->justify == gX_GUI_ELEMENT_LAYOUT_JUSTIFY_END ? 2
                    : (layout->justify == gX_GUI_ELEMENT_LAYOUT_JUSTIFY_SPACE_BETWEEN ? 3 : 0));
                if (ImGui::Combo("justify", &justifyIdx, justifyNames, 4)) {
                    tools_property_begin_edit(canvas, ImGui::GetID("justify"));
                    layout->justify = justifyIdx == 1 ? gX_GUI_ELEMENT_LAYOUT_JUSTIFY_CENTER
                        : (justifyIdx == 2 ? gX_GUI_ELEMENT_LAYOUT_JUSTIFY_END
                        : (justifyIdx == 3 ? gX_GUI_ELEMENT_LAYOUT_JUSTIFY_SPACE_BETWEEN
                        : gX_GUI_ELEMENT_LAYOUT_JUSTIFY_START));
                }
                const char *alignNames[] = { "Start", "Center", "End", "Stretch" };
                gX_I32 alignIdx = layout->align == gX_GUI_ELEMENT_LAYOUT_ALIGN_CENTER ? 1
                    : (layout->align == gX_GUI_ELEMENT_LAYOUT_ALIGN_END ? 2
                    : (layout->align == gX_GUI_ELEMENT_LAYOUT_ALIGN_STRETCH ? 3 : 0));
                if (ImGui::Combo("align", &alignIdx, alignNames, 4)) {
                    tools_property_begin_edit(canvas, ImGui::GetID("align"));
                    layout->align = alignIdx == 1 ? gX_GUI_ELEMENT_LAYOUT_ALIGN_CENTER
                        : (alignIdx == 2 ? gX_GUI_ELEMENT_LAYOUT_ALIGN_END
                        : (alignIdx == 3 ? gX_GUI_ELEMENT_LAYOUT_ALIGN_STRETCH
                        : gX_GUI_ELEMENT_LAYOUT_ALIGN_START));
                }
                tools_property_drag_float(canvas, "gap", &layout->gap,
                    0.05f, 0.0f, 32.0f, "%.2f");
                tools_property_drag_float(canvas, "padding top", &layout->padding[0],
                    0.05f, 0.0f, 32.0f, "%.2f");
                tools_property_drag_float(canvas, "padding right", &layout->padding[1],
                    0.05f, 0.0f, 32.0f, "%.2f");
                tools_property_drag_float(canvas, "padding bottom", &layout->padding[2],
                    0.05f, 0.0f, 32.0f, "%.2f");
                tools_property_drag_float(canvas, "padding left", &layout->padding[3],
                    0.05f, 0.0f, 32.0f, "%.2f");
                bool wrap = layout->wrap != 0;
                if (tools_property_checkbox(canvas, "wrap", &wrap))
                    layout->wrap = wrap ? 1 : 0;
            }
        }
    }

    //opencode: v0.6.8 — flag groups collapsed by default (declutter).
    {
        ToolsUIIdScope section("props.state");
        if (ImGui::CollapsingHeader("state")) {
            gX_GUI_Element_State_Bitmask sb;
            sb.state = el->state;
            bool v;
            v = sb.state.HOVERABLE;
            if (tools_property_checkbox(canvas, "HOVERABLE", &v)) { sb.state.HOVERABLE = v; el->state = sb.state; }
            ImGui::SetItemTooltip("Mouse-over highlights the element. Needed for tooltips.");
            v = sb.state.TOGGLEABLE;
            if (tools_property_checkbox(canvas, "TOGGLEABLE", &v)) { sb.state.TOGGLEABLE = v; el->state = sb.state; }
            ImGui::SetItemTooltip("Click toggles the element's toggled state.");
            v = sb.state.FOCUSABLE;
            if (tools_property_checkbox(canvas, "FOCUSABLE", &v)) { sb.state.FOCUSABLE = v; el->state = sb.state; }
            ImGui::SetItemTooltip("Keyboard/gamepad can focus it (Tab / focus ring).");
            v = sb.state.CLICKABLE_LEFT;
            if (tools_property_checkbox(canvas, "CLICKABLE_LEFT", &v)) { sb.state.CLICKABLE_LEFT = v; el->state = sb.state; }
            ImGui::SetItemTooltip("Left-click runs its action. Without this, clicks pass through.");
            v = sb.state.PRESSABLE_LEFT;
            if (tools_property_checkbox(canvas, "PRESSABLE_LEFT", &v)) { sb.state.PRESSABLE_LEFT = v; el->state = sb.state; }
            ImGui::SetItemTooltip("Hold-left shows the pressed (darkened) state.");
            v = sb.state.DRAGGABLE_LEFT;
            if (tools_property_checkbox(canvas, "DRAGGABLE_LEFT", &v)) { sb.state.DRAGGABLE_LEFT = v; el->state = sb.state; }
            ImGui::SetItemTooltip("Left-drag can move the element.");
            v = sb.state.IGNORE_OCCLUSION;
            if (tools_property_checkbox(canvas, "IGNORE_OCCLUSION", &v)) { sb.state.IGNORE_OCCLUSION = v; el->state = sb.state; }
            ImGui::SetItemTooltip("Pointer picking skips this element's rect.");
            v = sb.state.DISABLED;
            if (tools_property_checkbox(canvas, "DISABLED", &v)) { sb.state.DISABLED = v; el->state = sb.state; }
            ImGui::SetItemTooltip("Greyed out at 40%% alpha; ignores input.");
        }
    }

    {
        ToolsUIIdScope section("props.render");
        if (ImGui::CollapsingHeader("Render")) {
            gX_GUI_Element_Rendering_Bitmask rb;
            rb.rendering = el->stateRendering;
            bool v;
            v = rb.rendering.RECT_NO_DRAW;
            if (tools_property_checkbox(canvas, "RECT_NO_DRAW", &v)) { rb.rendering.RECT_NO_DRAW = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Skip the box; draw children only (text/shapes still show).");
            v = rb.rendering.RECT_DRAW_WIRE;
            if (tools_property_checkbox(canvas, "RECT_DRAW_WIRE", &v)) { rb.rendering.RECT_DRAW_WIRE = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Outline only, no fill. Good for guides and frames.");
            v = rb.rendering.RECT_SDF_SURFACE;
            if (tools_property_checkbox(canvas, "RECT_SDF_SURFACE", &v)) { rb.rendering.RECT_SDF_SURFACE = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Render the rect through the SDF widget shader.");
            v = rb.rendering.RECT_AUTO_WIDTH;
            if (tools_property_checkbox(canvas, "RECT_AUTO_WIDTH", &v)) { rb.rendering.RECT_AUTO_WIDTH = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Auto-size element width to text content.");
            v = rb.rendering.RECT_AUTO_HEIGHT;
            if (tools_property_checkbox(canvas, "RECT_AUTO_HEIGHT", &v)) { rb.rendering.RECT_AUTO_HEIGHT = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Auto-size element height to text content.");
            v = rb.rendering.TEXT_CENTER_X;
            if (tools_property_checkbox(canvas, "TEXT_CENTER_X", &v)) { rb.rendering.TEXT_CENTER_X = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Center text horizontally in the box.");
            v = rb.rendering.TEXT_CENTER_Y;
            if (tools_property_checkbox(canvas, "TEXT_CENTER_Y", &v)) { rb.rendering.TEXT_CENTER_Y = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Center text vertically in the box.");
            v = rb.rendering.TEXT_SHADOW;
            if (tools_property_checkbox(canvas, "TEXT_SHADOW", &v)) { rb.rendering.TEXT_SHADOW = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Soft dark copy behind text for readability.");
            v = rb.rendering.TEXT_SIZE_RELATIVE;
            if (tools_property_checkbox(canvas, "TEXT_SIZE_RELATIVE", &v)) { rb.rendering.TEXT_SIZE_RELATIVE = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Scale text with element size.");
            v = rb.rendering.GRADIENT_ENABLE;
            if (tools_property_checkbox(canvas, "GRADIENT_ENABLE", &v)) { rb.rendering.GRADIENT_ENABLE = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Enable the element gradient fill.");
            const char *gradNames[] = { "Vertical", "Horizontal", "Four point" };
            gX_I32 gradState = (gX_I32)rb.rendering.GRADIENT_STATE;
            if (gradState < 0 || gradState > 2) gradState = 0;
            if (ImGui::Combo("Gradient", &gradState, gradNames, 3)) {
                tools_property_begin_edit(canvas, ImGui::GetID("Gradient"));
                rb.rendering.GRADIENT_STATE = (gX_U32)gradState;
                el->stateRendering = rb.rendering;
            }
            const char *depthNames[] = {
                "Inherit theme", "None", "Horizon", "Metallic"
            };
            gX_I32 depthMode = (gX_I32)rb.rendering.SURFACE_DEPTH;
            if (depthMode < 0 || depthMode > 3) depthMode = 0;
            if (ImGui::Combo("Surface depth", &depthMode, depthNames, 4)) {
                tools_property_begin_edit(canvas, ImGui::GetID("Surface depth"));
                rb.rendering.SURFACE_DEPTH = (gX_U32)depthMode;
                el->stateRendering = rb.rendering;
            }
            ImGui::SetItemTooltip("Per-element surface depth profile override.");
            v = rb.rendering.TEXTURE_3D;
            if (tools_property_checkbox(canvas, "TEXTURE_3D", &v)) { rb.rendering.TEXTURE_3D = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Texture module uses the 3D transform path.");
            v = rb.rendering.TEXTURE_CUSTOM_PARAMS;
            if (tools_property_checkbox(canvas, "TEXTURE_CUSTOM_PARAMS", &v)) { rb.rendering.TEXTURE_CUSTOM_PARAMS = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Texture module uses per-texture draw parameters.");
            v = rb.rendering.SHAPE_PARENTCOLOR;
            if (tools_property_checkbox(canvas, "SHAPE_PARENTCOLOR", &v)) { rb.rendering.SHAPE_PARENTCOLOR = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Shape tint follows the parent element color.");
            v = rb.rendering.TOOLTIP_CURSOR_ONLY;
            if (tools_property_checkbox(canvas, "TOOLTIP_CURSOR_ONLY", &v)) { rb.rendering.TOOLTIP_CURSOR_ONLY = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Tooltip shows for pointer hover only, not keyboard focus.");
            v = rb.rendering.USE_MATRIX;
            if (tools_property_checkbox(canvas, "USE_MATRIX", &v)) { rb.rendering.USE_MATRIX = v; el->stateRendering = rb.rendering; }
            ImGui::SetItemTooltip("Use the element matrix for 3D texture draws.");
        }
    }

    {
        ToolsUIIdScope section("props.text");
        if (ImGui::CollapsingHeader("text")) {
            ToolsUIIdScope body("body");
            if (el->texts.amount == 0 || !el->texts.data) {
                ImGui::TextDisabled("no text module (type RECT)");
            } else {
                gX_U32 liveTexts = tools_live_text_count(el);
                for (gX_U32 ti = 0; ti < el->texts.amount; ti++) {
                    gX_GUI_Element_Text *t = gX_GUI_Element_Text_Get(el, ti);
                    if (!t) continue;
                    ToolsUIIdScope module((gX_I32)ti);
                    if (liveTexts > 1)
                        ImGui::TextDisabled("text module %u", ti + 1);
                    //[ai: idea=GX-I300, reason="keep derived text length and original color in sync with property edits"]
                    if (tools_property_text_field(canvas, "text", NULL,
                            t->text, sizeof(t->text)))
                        tools_text_sync_length(t);
                    tools_property_drag_float(canvas, "fontSize", &t->fontSize,
                        1.0f, 1.0f, 256.0f, "%.0f");
                    ImGui::SetItemTooltip("Text height in pixels.");
                    if (tools_color_edit4(canvas, "text color", &t->color,
                            ImGuiColorEditFlags_NoInputs))
                        t->colorOriginal = t->color;
                    ImGui::SetItemTooltip("Text fill color + opacity.");
                    tools_property_drag_float(canvas, "offset x", &t->offset.x,
                        0.5f, -512.0f, 512.0f, "%.1f");
                    tools_property_drag_float(canvas, "offset y", &t->offset.y,
                        0.5f, -512.0f, 512.0f, "%.1f");
                    ImGui::SetItemTooltip("Text offset from the element rect origin.");
                    gX_I32 spacing = t->spacing;
                    if (tools_property_drag_int(canvas, "spacing", &spacing,
                            1, -64, 64))
                        t->spacing = spacing;
                    tools_property_drag_float(canvas, "lineSpacing", &t->lineSpacing,
                        0.01f, 0.0f, 4.0f, "%.2f");
                    ImGui::SetItemTooltip("Extra line height multiplier (0 = default).");
                    bool draw = t->draw != 0;
                    if (tools_property_checkbox(canvas, "draw", &draw))
                        t->draw = draw ? 1 : 0;
                    ImGui::SetItemTooltip("Draw this text module.");
                    bool wrap = t->wrap != 0;
                    if (tools_property_checkbox(canvas, "wrap", &wrap))
                        t->wrap = wrap ? 1 : 0;
                    ImGui::SetItemTooltip("Word-wrap text to the element width.");
                    bool sdf = t->sdf != 0;
                    if (tools_property_checkbox(canvas, "sdf", &sdf))
                        t->sdf = sdf ? 1 : 0;
                    ImGui::SetItemTooltip("Render with the SDF font twin.");
                    bool autoShrink = t->autoShrink != 0;
                    if (tools_property_checkbox(canvas, "autoShrink", &autoShrink))
                        t->autoShrink = autoShrink ? 1 : 0;
                    ImGui::SetItemTooltip("Shrink-to-fit before wrap or truncation.");
                    if (liveTexts > 1
                        && ImGui::SmallButton("Remove module")) {
                        tools_undo_push(canvas);
                        gX_GUI_Element_Remove_Text(el, ti);
                        tools_mark_dirty();
                        break;
                    }
                    if (ti + 1 < el->texts.amount) ImGui::Separator();
                }
            }
            if (ImGui::SmallButton("Add text module")) {
                tools_undo_push(canvas);
                if (gX_GUI_Element_Add_Text(el) == 0) {
                    for (gX_U32 ti = el->texts.amount; ti > 0; ti--) {
                        gX_GUI_Element_Text *t = gX_GUI_Element_Text_Get(el, ti - 1);
                        if (t) {
                            tools_text_sync_length(t);
                            break;
                        }
                    }
                    tools_mark_dirty();
                } else {
                    gX_TraceLog(gX_LOG_WARNING,
                        "Tools: could not add text module to element %u", el->id);
                }
            }
        }
    }
}

//opencode: toolbar — Add/Dup/Del/Save always visible above the tree so the
//   only action surface is no longer the collapsed Actions section.
static const gX_I8 *tools_add_type_name(gX_I32 idx) {
    static const gX_I8 *names[] = { "RECT", "LABEL", "BUTTON", "PANEL", "TEXTURE", "CONTAINER" };
    if (idx < 0 || idx > 5) idx = 0;
    return names[idx];
}
static gX_I0 tools_toolbar_same_line(const gX_I8 *nextLabel) {
    gX_F32 width = ImGui::CalcTextSize(nextLabel).x
        + ImGui::GetStyle().FramePadding.x * 2.0f;
    gX_F32 lastRight = ImGui::GetItemRectMax().x;
    gX_F32 panelRight = ImGui::GetWindowPos().x
        + ImGui::GetWindowContentRegionMax().x;
    if (lastRight + width + ImGui::GetStyle().ItemSpacing.x <= panelRight)
        ImGui::SameLine();
}

static gX_I0 tools_panel_toolbar(gX_GUI_Canvas *canvas) {
    gX_I32 selectionIndex = tools_selection_index(canvas);
    (void)canvas;
    const gX_I1 traceLayout = getenv("GX_TOOLS_LAYOUT_TRACE") != NULL;
    ImVec2 unlockMin = ImVec2(0, 0), unlockMax = ImVec2(0, 0);
    ImVec2 fitMin = ImVec2(0, 0), fitMax = ImVec2(0, 0);
    if (ImGui::SmallButton("+ Add")) {
        tools_add_element(s_addTypeIdx);
    }
    if (ImGui::IsItemHovered())
        ImGui::SetTooltip("Add %s element (type picker lives in Actions below)",
            tools_add_type_name(s_addTypeIdx));
    tools_toolbar_same_line("Dup");
    if (ImGui::SmallButton("Dup") && selectionIndex >= 0) {
        tools_duplicate_element(selectionIndex);
    }
    if (ImGui::IsItemHovered())
        ImGui::SetTooltip("Duplicate selected element (+16px offset)");
    tools_toolbar_same_line("Del");
    if (ImGui::SmallButton("Del") && selectionIndex >= 0) {
        s_confirmRemove = 1;
    }
    if (ImGui::IsItemHovered())
        ImGui::SetTooltip("Delete selected element (asks first)");
    tools_toolbar_same_line("Save");
    if (ImGui::SmallButton("Save")) {
        tools_save_request();
    }
    if (ImGui::IsItemHovered())
        ImGui::SetTooltip("Save markup (preserves authored CSS/script/tree/callbacks when representable)");
    tools_toolbar_same_line(s_canvasUnlocked ? "Lock" : "Unlock");
    if (ImGui::SmallButton(s_canvasUnlocked ? "Lock" : "Unlock")) {
        s_canvasUnlocked = !s_canvasUnlocked;
        gX_TraceLog(gX_LOG_INFO, "EDITOR_SYSTEM: canvas unlocked=%d",
            s_canvasUnlocked);
    }
    gX_I1 unlockHovered = ImGui::IsItemHovered();
    unlockMin = ImGui::GetItemRectMin();
    unlockMax = ImGui::GetItemRectMax();
    if (unlockHovered)
        ImGui::SetTooltip("Locked: wheel zooms and middle-drag pans; Unlock enables element drag/resize.");
    tools_toolbar_same_line("Fit");
    if (ImGui::SmallButton("Fit")) {
        s_viewZoom = 1.0f;
        s_viewPan = (gX_F32v2){0.0f, 0.0f};
    }
    fitMin = ImGui::GetItemRectMin();
    fitMax = ImGui::GetItemRectMax();
    if (ImGui::IsItemHovered())
        ImGui::SetTooltip("Reset the editor canvas view (not the element layout)");
    if (traceLayout) {
        ImVec2 panelMin = ImGui::GetWindowPos();
        ImVec2 panelMax = ImVec2(panelMin.x + ImGui::GetWindowSize().x,
            panelMin.y + ImGui::GetWindowSize().y);
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: toolbar unlock=%.0f,%.0f,%.0f,%.0f fit=%.0f,%.0f,%.0f,%.0f panel=%.0f,%.0f,%.0f,%.0f hover=%d mouse=%.0f,%.0f",
            unlockMin.x, unlockMin.y, unlockMax.x, unlockMax.y,
            fitMin.x, fitMin.y, fitMax.x, fitMax.y,
            panelMin.x, panelMin.y, panelMax.x, panelMax.y,
            unlockHovered, ImGui::GetIO().MousePos.x, ImGui::GetIO().MousePos.y);
    }
}

static gX_I0 tools_panel_actions(void) {
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    gX_I32 selectionIndex = tools_selection_index(canvas);
    //opencode: v0.6.8 — Actions collapsed by default (declutter).
    if (!ImGui::CollapsingHeader("Actions")) return;

    const gX_I8 *typeNames[] = { "RECT", "LABEL", "BUTTON", "PANEL", "TEXTURE", "CONTAINER" };
    ImGui::Combo("type", &s_addTypeIdx, typeNames, 6);
    if (ImGui::Button("Add element")) {
        tools_add_element(s_addTypeIdx);
    }
    ImGui::SameLine();
    if (ImGui::Button("Remove selected") && selectionIndex >= 0) {
        s_confirmRemove = 1;
    }
    ImGui::SameLine();
    if (ImGui::Button("Duplicate") && selectionIndex >= 0) {
        tools_duplicate_element(selectionIndex);
    }

    ImGui::TextDisabled("undo/redo: Ctrl+Z / Ctrl+Y (moves, edits, add/remove)");

    ImGui::Separator();
    ImGui::TextDisabled("Save writes markup; unrepresentable runtime modules refuse with an error.");
    ImGui::InputText("save path", s_savePath, sizeof(s_savePath));
    if (ImGui::Button("Save markup")) {
        tools_save_request();
    }
}

//=============================================================================
// selection overlay — foreground draw list (screen space, above all panels).
//   Transforms canvas-buffer corners through the same center-pivot composite
//   mapping as WidgetSDF (offset/scale/angle), then game->screen separately.
//   The outline, grid and eight resize handles rotate with the canvas.
//=============================================================================
static gX_I1 tools_visual_corners_screen(gX_GUI_Canvas *canvas,
    const gX_Tools_EditorVisual *v, ImVec2 out[4]) {
    if (!v) return 0;
    gX_F32 l = v->rect.x, t = v->rect.y;
    gX_F32 rr = l + v->rect.width, bb = t + v->rect.height;
    gX_F32 bx[4] = { l, rr, rr, l };
    gX_F32 by[4] = { t, t, bb, bb };
    for (gX_I32 i = 0; i < 4; i++) {
        gX_F32 vbx = 0.0f, vby = 0.0f;
        tools_visual_local_to_buffer(v, bx[i], by[i], &vbx, &vby);
        gX_F32 sx, sy;
        if (!tools_buffer_to_screen(canvas, vbx, vby, &sx, &sy))
            return 0;
        out[i] = ImVec2(sx, sy);
    }
    return 1;
}

static gX_I0 tools_draw_grid(gX_GUI_Canvas *canvas) {
    if (!s_gridOn) return;
    if (canvas->canvasBox.width <= 0.0f || canvas->canvasBox.height <= 0.0f) return;
    gX_F32 bw, bh;
    tools_canvas_buffer_size(canvas, &bw, &bh);
    ImDrawList *dl = ImGui::GetForegroundDrawList();
    for (gX_F32 gx = 0.0f; gx <= bw + 0.5f; gx += 8.0f) {
        gX_I1 major = ((gX_I32)(gx + 0.5f) % 64) == 0;
        gX_F32 x0, y0, x1, y1;
        if (!tools_buffer_to_screen(canvas, gx, 0.0f, &x0, &y0)
            || !tools_buffer_to_screen(canvas, gx, bh, &x1, &y1))
            continue;
        dl->AddLine(ImVec2(x0, y0), ImVec2(x1, y1),
            major ? IM_COL32(120, 180, 240, 60) : IM_COL32(120, 180, 240, 22),
            major ? 1.5f : 1.0f);
    }
    for (gX_F32 gy = 0.0f; gy <= bh + 0.5f; gy += 8.0f) {
        gX_I1 major = ((gX_I32)(gy + 0.5f) % 64) == 0;
        gX_F32 x0, y0, x1, y1;
        if (!tools_buffer_to_screen(canvas, 0.0f, gy, &x0, &y0)
            || !tools_buffer_to_screen(canvas, bw, gy, &x1, &y1))
            continue;
        dl->AddLine(ImVec2(x0, y0), ImVec2(x1, y1),
            major ? IM_COL32(120, 180, 240, 60) : IM_COL32(120, 180, 240, 22),
            major ? 1.5f : 1.0f);
    }
}

static gX_I0 tools_draw_drag_guides(gX_GUI_Canvas *canvas) {
    if (!s_gridOn || !s_dragMode || s_dragSel < 0
        || (gX_U32)s_dragSel >= canvas->elements.amount) return;
    if (tools_selection_index(canvas) != s_dragSel) return;
    gX_Tools_EditorVisual v;
    if (!tools_painted_visual(canvas, &v)) return;
    gX_F32 bw, bh;
    tools_canvas_buffer_size(canvas, &bw, &bh);
    gX_F32 l = v.rect.x, t = v.rect.y;
    gX_F32 r = l + v.rect.width, b = t + v.rect.height;
    gX_F32 mx = (l + r) * 0.5f, my = (t + b) * 0.5f;
    ImDrawList *dl = ImGui::GetForegroundDrawList();
    gX_U32 col = IM_COL32(120, 180, 240, 140);
    gX_U32 midCol = IM_COL32(120, 180, 240, 70);
    gX_F32 x0, y0, x1, y1;
    if (tools_buffer_to_screen(canvas, l, 0.0f, &x0, &y0)
        && tools_buffer_to_screen(canvas, l, bh, &x1, &y1))
        dl->AddLine(ImVec2(x0, y0), ImVec2(x1, y1), col, 1.0f);
    if (tools_buffer_to_screen(canvas, r, 0.0f, &x0, &y0)
        && tools_buffer_to_screen(canvas, r, bh, &x1, &y1))
        dl->AddLine(ImVec2(x0, y0), ImVec2(x1, y1), col, 1.0f);
    if (tools_buffer_to_screen(canvas, 0.0f, t, &x0, &y0)
        && tools_buffer_to_screen(canvas, bw, t, &x1, &y1))
        dl->AddLine(ImVec2(x0, y0), ImVec2(x1, y1), col, 1.0f);
    if (tools_buffer_to_screen(canvas, 0.0f, b, &x0, &y0)
        && tools_buffer_to_screen(canvas, bw, b, &x1, &y1))
        dl->AddLine(ImVec2(x0, y0), ImVec2(x1, y1), col, 1.0f);
    if (tools_buffer_to_screen(canvas, mx, 0.0f, &x0, &y0)
        && tools_buffer_to_screen(canvas, mx, bh, &x1, &y1))
        dl->AddLine(ImVec2(x0, y0), ImVec2(x1, y1), midCol, 1.0f);
    if (tools_buffer_to_screen(canvas, 0.0f, my, &x0, &y0)
        && tools_buffer_to_screen(canvas, bw, my, &x1, &y1))
        dl->AddLine(ImVec2(x0, y0), ImVec2(x1, y1), midCol, 1.0f);
}

static gX_I0 tools_draw_overlay(gX_GUI_Canvas *canvas) {
    gX_Tools_EditorVisual v;
    gX_I1 hasVisual = tools_painted_visual(canvas, &v);
    tools_draw_grid(canvas);
    tools_draw_drag_guides(canvas);
    if (!s_overlayOn || !hasVisual) return;
    ImVec2 corner[4];
    if (!tools_visual_corners_screen(canvas, &v, corner)) return;
    //opencode: invisible elements (NO_DRAW render flag or zero alpha) get a
    //   yellow marker + tag instead of white — the rect is real and editable,
    //   but nothing draws there, so a white box reads as misaligned.
    gX_I1 hidden = v.hidden;
    gX_U32 lineCol = hidden ? IM_COL32(255, 210, 90, 255) : IM_COL32(255, 255, 255, 255);
    ImDrawList *dl = ImGui::GetForegroundDrawList();
    dl->AddPolyline(corner, 4, IM_COL32(10, 10, 12, 255), ImDrawFlags_Closed, 5.0f);
    dl->AddPolyline(corner, 4, lineCol, ImDrawFlags_Closed, 2.0f);
    dl->AddConvexPolyFilled(corner, 4,
        hidden ? IM_COL32(255, 210, 90, 40) : IM_COL32(255, 255, 255, 32));
    if (hidden) {
        dl->AddRectFilled(ImVec2(corner[0].x, corner[0].y - 20.0f),
            ImVec2(corner[0].x + 64.0f, corner[0].y),
            IM_COL32(255, 210, 90, 255));
        dl->AddText(ImVec2(corner[0].x + 4.0f, corner[0].y - 19.0f),
            IM_COL32(20, 20, 20, 255), "hidden");
    }
    gX_F32 l = v.rect.x, t = v.rect.y;
    gX_F32 r = l + v.rect.width, b = t + v.rect.height;
    gX_F32 mx = (l + r) * 0.5f, my = (t + b) * 0.5f;
    gX_F32 bx[8] = { l, r, l, r, l, r, mx, mx };
    gX_F32 by[8] = { t, t, b, b, my, my, t, b };
    for (gX_I32 i = 0; i < 8; i++) {
        gX_F32 vbx = 0.0f, vby = 0.0f;
        tools_visual_local_to_buffer(&v, bx[i], by[i], &vbx, &vby);
        gX_F32 hx, hy;
        if (!tools_buffer_to_screen(canvas, vbx, vby, &hx, &hy))
            continue;
        gX_U32 fill = (s_dragMode == i + 2)
            ? IM_COL32(120, 180, 240, 255) : IM_COL32(40, 45, 60, 255);
        dl->AddRectFilled(ImVec2(hx - 5.0f, hy - 5.0f),
            ImVec2(hx + 5.0f, hy + 5.0f), fill);
        dl->AddRect(ImVec2(hx - 5.0f, hy - 5.0f),
            ImVec2(hx + 5.0f, hy + 5.0f), IM_COL32(255, 255, 255, 255));
    }
}

//=============================================================================
// save with overwrite confirm (v0.6.6) — saving back to the opened markup
//   path is expected (no prompt); writing a NEW/existing-other file prompts.
//   Called by the Save button + Ctrl+S.
//=============================================================================
//[ai: idea=GX-I294, reason="one interactive save path with visible errors"]
static gX_I0 tools_save_now(gX_I0) {
    if (gX_Tools_Editor_SaveSnapshot() == 0) {
        gX_TraceLog(gX_LOG_INFO, "Tools: markup saved '%s'", s_savePath);
        return;
    }
    if (!s_saveError[0])
        tools_save_error((const gX_I8 *)"Tools: markup save failed");
    s_saveErrorOpen = 1;
}

static gX_I0 tools_save_request(gX_I0) {
    if (s_openDocumentPending) {
        tools_save_error((const gX_I8 *)"Tools: initial markup build pending — save unavailable");
        s_saveErrorOpen = 1;
        return;
    }
    if (!s_savePath[0]) {
        tools_save_error((const gX_I8 *)"Tools: no save path set");
        s_saveErrorOpen = 1;
        return;
    }
    gX_I1 sameAsOpen = (s_markupPath[0] && tools_path_same(s_savePath, s_markupPath)) ? 1 : 0;
    if (!sameAsOpen) {
        FILE *f = fopen((const char *)s_savePath, "rb");
        if (f) {
            fclose(f);
            tools_string_copy(s_overwriteDestination,
                sizeof(s_overwriteDestination), s_savePath);
            s_overwriteEpoch = s_documentEpoch;
            s_confirmOverwrite = 1;
            return;
        }
    }
    tools_save_now();
}

//[ai: idea=GX-I299, reason="host Save/Undo/Redo adapters dispatch the active GUI document"]
extern "C" gX_I1 gX_Tools_Editor_CanSave(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag() || !s_editorOpened) return 0;
    if (s_openDocumentPending) return 0;
    if (!s_savePath[0]) return 0;
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    if (!canvas || !s_viewSaved
        || s_viewCanvasGeneration != canvas->buildGeneration) return 0;
    return 1;
}

extern "C" gX_I0 gX_Tools_Editor_SaveRequest(gX_I0) {
    if (!gX_Tools_Editor_CanSave()) return;
    tools_save_request();
}

extern "C" gX_I1 gX_Tools_Editor_CanUndo(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag()) return 0;
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    if (!canvas || !s_viewSaved
        || s_viewCanvasGeneration != canvas->buildGeneration
        || !tools_history_ensure(canvas)) return 0;
    return s_undoCount > 0 ? 1 : 0;
}

extern "C" gX_I1 gX_Tools_Editor_CanRedo(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag()) return 0;
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    if (!canvas || !s_viewSaved
        || s_viewCanvasGeneration != canvas->buildGeneration
        || !tools_history_ensure(canvas)) return 0;
    return s_redoCount > 0 ? 1 : 0;
}

extern "C" gX_I0 gX_Tools_Editor_Undo(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag()) return;
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    if (canvas && s_viewSaved
        && s_viewCanvasGeneration == canvas->buildGeneration)
        tools_undo_pop(canvas);
}

extern "C" gX_I0 gX_Tools_Editor_Redo(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag()) return;
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    if (canvas && s_viewSaved
        && s_viewCanvasGeneration == canvas->buildGeneration)
        tools_redo_pop(canvas);
}

static gX_I0 tools_draw_modals(gX_I0) {
    if (s_confirmRemove) {
        ImGui::OpenPopup("Confirm remove");
        s_confirmRemove = 0;
    }
    if (ImGui::BeginPopupModal("Confirm remove", 0, ImGuiWindowFlags_AlwaysAutoResize)) {
        ImGui::Text("Delete the selected element? Undo restores it.");
        if (ImGui::Button("Delete")) {
            gX_I32 selectionIndex = tools_selection_index(tools_live_canvas(s_targetCanvas));
            if (selectionIndex >= 0) {
                gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
                if (canvas) tools_remove_element(selectionIndex);
                tools_selection_clear();
            }
            ImGui::CloseCurrentPopup();
        }
        ImGui::SameLine();
        if (ImGui::Button("Cancel")) ImGui::CloseCurrentPopup();
        ImGui::EndPopup();
    }
    if (s_confirmOverwrite) {
        if (s_overwriteDestination[0]
            && s_overwriteEpoch == s_documentEpoch
            && tools_path_same(s_overwriteDestination, s_savePath)) {
            ImGui::OpenPopup("Confirm overwrite");
        } else {
            tools_clear_overwrite_modal();
        }
        s_confirmOverwrite = 0;
    }
    if (ImGui::BeginPopupModal("Confirm overwrite", 0, ImGuiWindowFlags_AlwaysAutoResize)) {
        if (!s_overwriteDestination[0]
            || s_overwriteEpoch != s_documentEpoch
            || !tools_path_same(s_overwriteDestination, s_savePath)) {
            ImGui::CloseCurrentPopup();
        } else {
            ImGui::Text("Overwrite existing file?");
            ImGui::TextDisabled("%s", (const char *)s_overwriteDestination);
            if (ImGui::Button("Overwrite")) {
                if (s_overwriteEpoch == s_documentEpoch
                    && tools_path_same(s_overwriteDestination, s_savePath))
                    tools_save_now();
                tools_clear_overwrite_modal();
                ImGui::CloseCurrentPopup();
            }
            ImGui::SameLine();
            if (ImGui::Button("Cancel")) {
                tools_clear_overwrite_modal();
                ImGui::CloseCurrentPopup();
            }
        }
        ImGui::EndPopup();
    }
    if (s_saveErrorOpen) {
        ImGui::OpenPopup("Save failed");
        s_saveErrorOpen = 0;
    }
    if (ImGui::BeginPopupModal("Save failed", 0, ImGuiWindowFlags_AlwaysAutoResize)) {
        ImGui::TextWrapped("%s", s_saveError[0]
            ? (const char *)s_saveError : "Save failed");
        if (ImGui::Button("OK")) ImGui::CloseCurrentPopup();
        ImGui::EndPopup();
    }
}

//[ai: idea=GX-I294] headless regression hooks for history identity and save isolation.
#ifndef GX_LEAN_RELEASE
static gX_I1 tools_test_add_named(gX_GUI_Canvas *canvas, const gX_I8 *name, gX_F32 x) {
    if (!canvas || !name) return 0;
    gX_I32 idx = gX_GUI_Canvas_Add_Element(canvas);
    if (idx < 0) return 0;
    gX_GUI_Element *el = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(&canvas->elements, (gX_U32)idx);
    if (!el) return 0;
    tools_string_copy(el->name, sizeof(el->name), name);
    el->type = gX_GUI_ELEMENT_TYPE_RECT;
    el->rect = (gX_Rectangle){x, 20.0f, 40.0f, 20.0f};
    el->visible = 1;
    el->color = (gX_Color){40, 50, 60, 255};
    return 1;
}

static gX_GUI_Element *tools_test_find_named(gX_GUI_Canvas *canvas, const gX_I8 *name) {
    if (!canvas || !name || !canvas->elements.data) return NULL;
    gX_GUI_Element *elems = (gX_GUI_Element *)canvas->elements.data;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (canvas->elements.meta && !canvas->elements.meta[i].USED) continue;
        if (strcmp((const char *)elems[i].name, (const char *)name) == 0) return &elems[i];
    }
    return NULL;
}

static gX_I1 tools_test_file_bytes(const gX_I8 *path, gX_U8 *buffer, size_t capacity, size_t *outLength) {
    FILE *f = fopen((const char *)path, "rb");
    if (!f) return 0;
    size_t got = fread(buffer, 1, capacity, f);
    fclose(f);
    if (outLength) *outLength = got;
    return 1;
}

static gX_I1 tools_test_write_text(const gX_I8 *path, const gX_I8 *text) {
    FILE *f = fopen((const char *)path, "wb");
    if (!f) return 0;
    gX_I1 ok = fputs((const char *)text, f) >= 0;
    if (fclose(f) != 0) ok = 0;
    return ok;
}

static gX_I32 tools_test_capture_controls(gX_U32 count, gX_I32 hole, gX_Markup *markup,
    gX_I1 rebuild) {
    gX_GUI_Canvas canvas = {0};
    gX_GUI_Canvas rebuilt = {0};
    gX_Markup loaded = {0};
    gX_I32 errors = 0;
    gX_I1 loadedMarkup = 0;
    gX_I1 loadedRebuilt = 0;
    if (gX_GUI_Canvas_Load(&canvas) != 0) return 1;
    if (gX_Heap_SetMax(&canvas.elements, gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS) != 0) errors++;
    for (gX_U32 i = 0; i < count; i++) {
        gX_I8 name[32];
        snprintf((char *)name, sizeof(name), "ctl%03u", (unsigned)i);
        if (!tools_test_add_named(&canvas, name, (gX_F32)(i * 4))) errors++;
    }
    gX_U32 expected = count;
    if (hole >= 0 && (gX_U32)hole < count) {
        if (gX_GUI_Canvas_Remove_Element(&canvas, (gX_U32)hole) != 0) errors++;
        expected--;
    }
    if (errors == 0) {
        if (!tools_snapshot_canvas(&canvas, markup)) {
            gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: %u-control snapshot rejected", (unsigned)count);
            errors++;
        } else if (markup->elements.amount != expected) {
            gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: %u controls captured %u != %u",
                (unsigned)count, (unsigned)markup->elements.amount, (unsigned)expected);
            errors++;
        }
    }
    if (errors == 0 && rebuild) {
        gX_I8 path[160];
        snprintf((char *)path, sizeof(path), "/tmp/gx_test_%ld_editor_controls_%u.json",
            (long)getpid(), (unsigned)count);
        remove((char *)path);
        if (gX_GUI_Markup_Save(markup, path) != 0) {
            gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: %u-control markupsave", (unsigned)count);
            errors++;
        } else if (gX_GUI_Markup_Load(&loaded, path) != 0) {
            gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: %u-control markupload", (unsigned)count);
            errors++;
        } else {
            loadedMarkup = 1;
            if (loaded.elements.amount != expected) errors++;
            if (gX_GUI_Canvas_Load(&rebuilt) == 0) {
                loadedRebuilt = 1;
                rebuilt.canvasBox = (gX_Rectangle){0, 0, 1024, 768};
                gX_GUI_Markup_Build(&loaded, &rebuilt);
                if (rebuilt.elements.amount != expected) {
                    gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: %u-control rebuilt %u != %u",
                        (unsigned)count, (unsigned)rebuilt.elements.amount, (unsigned)expected);
                    errors++;
                }
            } else {
                errors++;
            }
        }
        remove((char *)path);
    }
    if (loadedMarkup) gX_GUI_Markup_Clear(&loaded);
    if (loadedRebuilt) gX_GUI_Canvas_Unload(&rebuilt);
    gX_GUI_Canvas_Unload(&canvas);
    return errors;
}

extern "C" gX_I32 gX_Tools_Editor_TestHistoryIsolation(gX_I0) {
    gX_I32 errors = 0;
    gX_I32 savedTarget = s_targetCanvas;
    gX_Tools_Editor_Handle savedSelection = s_selection;
    gX_I32 savedDragMode = s_dragMode;
    gX_I32 savedDragSel = s_dragSel;
    gX_I1 savedDragUndoPushed = s_dragUndoPushed;
    gX_I1 savedDragMoved = s_dragMoved;
    gX_I1 savedArmed = s_canvasArmed;
    gX_I1 savedPress = s_pressCaptured;
    gX_I1 savedDirty = s_guiDirty;
    gX_I1 savedSoloOn = s_soloOn;
    gX_I1 *savedSoloStash = s_soloStash;
    gX_U32 savedSoloAmount = s_soloAmount;
    gX_I32 savedSoloSel = s_soloSel;
    gX_I32 savedSoloCanvas = s_soloCanvas;
    gX_U32 savedSoloCanvasGeneration = s_soloCanvasGeneration;
    s_soloStash = NULL;
    s_soloAmount = 0;
    s_soloSel = -2;
    s_soloCanvas = -1;
    s_soloCanvasGeneration = 0;
    s_guiDirty = 0;
    gX_GUI_Canvas canvasA = {0};
    gX_GUI_Canvas canvasB = {0};
    gX_GUI_Canvas canvasC = {0};
    gX_GUI_Canvas canvasD = {0};
    gX_I1 loadedA = 0, loadedB = 0, loadedC = 0, loadedD = 0;
    tools_history_clear();
    if (gX_GUI_Canvas_Load(&canvasA) == 0) loadedA = 1; else errors++;
    if (gX_GUI_Canvas_Load(&canvasB) == 0) loadedB = 1; else errors++;
    if (gX_GUI_Canvas_Load(&canvasC) == 0) loadedC = 1; else errors++;
    if (gX_GUI_Canvas_Load(&canvasD) == 0) loadedD = 1; else errors++;
    if (loadedA && !tools_test_add_named(&canvasA, (const gX_I8 *)"a0", 10.0f)) errors++;
    if (loadedB && !tools_test_add_named(&canvasB, (const gX_I8 *)"b0", 60.0f)) errors++;
    if (errors == 0) {
        s_targetCanvas = 0;
        gX_GUI_Element *elA = tools_test_find_named(&canvasA, (const gX_I8 *)"a0");
        tools_undo_push(&canvasA);
        if (elA) elA->rect.x = 200.0f;
        tools_undo_pop(&canvasA);
        elA = tools_test_find_named(&canvasA, (const gX_I8 *)"a0");
        if (!elA || elA->rect.x != 10.0f) {
            gX_TraceLog(gX_LOG_INFO, "HISTORY ISOLATION FAIL: undo did not restore A");
            errors++;
        }
        tools_redo_pop(&canvasA);
        elA = tools_test_find_named(&canvasA, (const gX_I8 *)"a0");
        if (!elA || elA->rect.x != 200.0f) {
            gX_TraceLog(gX_LOG_INFO, "HISTORY ISOLATION FAIL: redo did not restore A");
            errors++;
        }
        tools_undo_pop(&canvasA);
        tools_undo_push(&canvasA);
        elA = tools_test_find_named(&canvasA, (const gX_I8 *)"a0");
        if (elA) elA->rect.x = 300.0f;
        s_targetCanvas = 1;
        tools_undo_pop(&canvasB);
        gX_GUI_Element *elB = tools_test_find_named(&canvasB, (const gX_I8 *)"b0");
        elA = tools_test_find_named(&canvasA, (const gX_I8 *)"a0");
        if (!elA || elA->rect.x != 300.0f || !elB || elB->rect.x != 60.0f) {
            gX_TraceLog(gX_LOG_INFO, "HISTORY ISOLATION FAIL: equal-size canvas B changed by A undo");
            errors++;
        }
        s_targetCanvas = 0;
        tools_undo_push(&canvasA);
        elA = tools_test_find_named(&canvasA, (const gX_I8 *)"a0");
        if (elA) elA->rect.x = 400.0f;
        s_targetCanvas = 2;
        tools_undo_pop(&canvasC);
        gX_U32 liveC = 0;
        for (gX_U32 i = 0; i < canvasC.elements.amount; i++)
            if (canvasC.elements.meta && canvasC.elements.meta[i].USED) liveC++;
        elA = tools_test_find_named(&canvasA, (const gX_I8 *)"a0");
        if (liveC != 0 || !elA || elA->rect.x != 400.0f) {
            gX_TraceLog(gX_LOG_INFO, "HISTORY ISOLATION FAIL: empty canvas C changed by A undo");
            errors++;
        }
        s_targetCanvas = 0;
        tools_history_clear();
        tools_undo_push(&canvasA);
        elA = tools_test_find_named(&canvasA, (const gX_I8 *)"a0");
        if (elA) elA->rect.x = 500.0f;
        gX_GUI_Canvas_Clear(&canvasA);
        if (!tools_test_add_named(&canvasA, (const gX_I8 *)"rebuilt", 777.0f)) errors++;
        tools_undo_pop(&canvasA);
        gX_GUI_Element *rebuilt = tools_test_find_named(&canvasA, (const gX_I8 *)"rebuilt");
        if (!rebuilt || rebuilt->rect.x != 777.0f || tools_test_find_named(&canvasA, (const gX_I8 *)"a0")) {
            gX_TraceLog(gX_LOG_INFO, "HISTORY ISOLATION FAIL: rebuilt canvas A accepted old undo");
            errors++;
        }
        //[ai: idea=GX-I300, reason="undo cancels an in-flight drag gesture"]
        tools_history_clear();
        if (!tools_test_add_named(&canvasA, (const gX_I8 *)"drag-a", 20.0f)) errors++;
        tools_undo_push(&canvasA);
        gX_GUI_Element *dragEl = tools_test_find_named(&canvasA, (const gX_I8 *)"drag-a");
        if (dragEl) dragEl->rect.x = 200.0f;
        s_dragMode = 1;
        s_dragSel = 0;
        s_pressCaptured = 1;
        s_dragUndoPushed = 1;
        s_dragMoved = 1;
        tools_undo_pop(&canvasA);
        dragEl = tools_test_find_named(&canvasA, (const gX_I8 *)"drag-a");
        if (!dragEl || dragEl->rect.x != 20.0f || s_dragMode != 0
            || s_dragSel != -1 || s_pressCaptured != 0
            || s_dragUndoPushed != 0 || s_dragMoved != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "HISTORY ISOLATION FAIL: undo did not cancel active drag");
            errors++;
        }
        //[ai: idea=GX-I300, reason="solo DRAW mask stays transient across undo/redo snapshots"]
        {
            gX_Heap soloSavedCanvases = gui.canvases;
            gX_Heap_Zero(&gui.canvases);
            gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
            gX_Heap_SetMax(&gui.canvases, 2);
            gX_Heap_SetAmount(&gui.canvases, 0);
            if (gX_Heap_Init(&gui.canvases) != 0
                || gX_GUI_Add_Canvas() != 0) {
                errors++;
            } else {
                gX_GUI_Canvas *soloCanvas = tools_live_canvas(0);
                if (!soloCanvas
                    || !tools_test_add_named(soloCanvas, (const gX_I8 *)"drag-a", 20.0f)
                    || !tools_test_add_named(soloCanvas, (const gX_I8 *)"solo-b", 30.0f)) {
                    errors++;
                } else {
                    gX_U32 soloCount = soloCanvas->elements.amount;
                    for (gX_U32 si = 0; si < soloCount; si++)
                        if (soloCanvas->elements.meta[si].USED)
                            soloCanvas->elements.meta[si].DRAW = true;
                    gX_GUI_Element *soloA = tools_test_find_named(soloCanvas, (const gX_I8 *)"drag-a");
                    gX_GUI_Element *soloB = tools_test_find_named(soloCanvas, (const gX_I8 *)"solo-b");
                    gX_I32 soloSlotA = soloA ? (gX_I32)(soloA - (gX_GUI_Element *)soloCanvas->elements.data) : -1;
                    gX_I32 soloSlotB = soloB ? (gX_I32)(soloB - (gX_GUI_Element *)soloCanvas->elements.data) : -1;
                    s_targetCanvas = 0;
                    s_soloOn = 1;
                    tools_selection_set(soloCanvas, soloSlotA);
                    tools_solo_apply(soloCanvas);
                    tools_history_clear();
                    tools_undo_push(soloCanvas);
                    soloA = &((gX_GUI_Element *)soloCanvas->elements.data)[soloSlotA];
                    soloA->rect.x = 999.0f;
                    tools_undo_pop(soloCanvas);
                    soloA = &((gX_GUI_Element *)soloCanvas->elements.data)[soloSlotA];
                    gX_I1 masked = (soloCanvas->elements.meta[soloSlotA].DRAW
                        && !soloCanvas->elements.meta[soloSlotB].DRAW) ? 1 : 0;
                    tools_solo_restore(soloCanvas);
                    gX_I1 restored = (soloCanvas->elements.meta[soloSlotA].DRAW
                        && soloCanvas->elements.meta[soloSlotB].DRAW) ? 1 : 0;
                    if (soloSlotA < 0 || soloSlotB < 0 || soloA->rect.x != 20.0f
                        || !masked || !restored) {
                        gX_TraceLog(gX_LOG_INFO,
                            "HISTORY ISOLATION FAIL: solo/undo rect=%.0f masked=%d restored=%d",
                            soloA ? soloA->rect.x : -1.0f, masked, restored);
                        errors++;
                    }
                    s_soloOn = 0;
                }
                gX_GUI_Canvas *soloHeap = (gX_GUI_Canvas *)gui.canvases.data;
                if (soloHeap) gX_GUI_Canvas_Unload(soloHeap);
                gX_Heap_DeInit(&gui.canvases);
            }
            gX_Heap_Zero(&gui.canvases);
            gui.canvases = soloSavedCanvases;
            s_soloOn = 0;
        }
        s_targetCanvas = 3;
        gX_Tools_EditorSnap snap;
        memset(&snap, 0, sizeof(snap));
        tools_test_add_named(&canvasD, (const gX_I8 *)"seed", 5.0f);
        if (!tools_snap_capture(&snap, &canvasD)) {
            gX_TraceLog(gX_LOG_INFO, "HISTORY ISOLATION FAIL: capture D");
            errors++;
        } else {
            gX_GUI_Canvas empty = {0};
            gX_I1 emptyLoaded = gX_GUI_Canvas_Load(&empty) == 0;
            if (!emptyLoaded) errors++;
            if (emptyLoaded) {
                s_targetCanvas = 4;
                if (tools_snap_restore(&snap, &empty)
                    || empty.elements.amount != 0) {
                    gX_TraceLog(gX_LOG_INFO, "HISTORY ISOLATION FAIL: cross-canvas restore accepted");
                    errors++;
                }
                snap.canvasIndex = 4;
                snap.buildGeneration = empty.buildGeneration;
                if (tools_snap_restore(&snap, &empty)) {
                    if (empty.elements.amount != 1
                        || !tools_test_find_named(&empty, (const gX_I8 *)"seed")) {
                        gX_TraceLog(gX_LOG_INFO, "HISTORY ISOLATION FAIL: restore growth content");
                        errors++;
                    }
                } else {
                    gX_TraceLog(gX_LOG_INFO, "HISTORY ISOLATION FAIL: restore rejected empty destination reserved growth");
                    errors++;
                }
                gX_GUI_Canvas_Unload(&empty);
            }
            tools_snap_free(&snap);
        }
        memset(&snap, 0, sizeof(snap));
        s_targetCanvas = 3;
        if (tools_snap_capture(&snap, &canvasD)) {
            gX_GUI_Canvas small = {0};
            gX_I1 smallLoaded = gX_GUI_Canvas_Load(&small) == 0;
            if (smallLoaded) {
                small.elements.max = 0;
                s_targetCanvas = 5;
                if (tools_snap_restore(&snap, &small) || small.elements.amount != 0) {
                    gX_TraceLog(gX_LOG_INFO, "HISTORY ISOLATION FAIL: max=0 destination accepted restore");
                    errors++;
                }
                gX_GUI_Canvas_Unload(&small);
            } else {
                errors++;
            }
            tools_snap_free(&snap);
        }
    }
    if (loadedD) gX_GUI_Canvas_Unload(&canvasD);
    if (loadedC) gX_GUI_Canvas_Unload(&canvasC);
    if (loadedB) gX_GUI_Canvas_Unload(&canvasB);
    if (loadedA) gX_GUI_Canvas_Unload(&canvasA);
    tools_history_clear();
    s_targetCanvas = savedTarget;
    s_selection = savedSelection;
    s_dragMode = savedDragMode;
    s_dragSel = savedDragSel;
    s_dragUndoPushed = savedDragUndoPushed;
    s_dragMoved = savedDragMoved;
    s_canvasArmed = savedArmed;
    s_pressCaptured = savedPress;
    s_guiDirty = savedDirty;
    if (s_soloStash && s_soloStash != savedSoloStash) free(s_soloStash);
    s_soloOn = savedSoloOn;
    s_soloStash = savedSoloStash;
    s_soloAmount = savedSoloAmount;
    s_soloSel = savedSoloSel;
    s_soloCanvas = savedSoloCanvas;
    s_soloCanvasGeneration = savedSoloCanvasGeneration;
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "EDITOR HISTORY ISOLATION tests: all passed");
    return errors;
}

//[ai: idea=GX-I300, reason="headless regressions for duplicate heap growth, layer picking and Properties ID scopes"]
extern "C" gX_I32 gX_Tools_Editor_TestElementLifecycle(gX_I0) {
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedTarget = s_targetCanvas;
    gX_Tools_Editor_Handle savedSelection = s_selection;
    gX_I1 savedDirty = s_guiDirty;
    gX_I32 savedDragMode = s_dragMode;
    gX_I32 savedDragSel = s_dragSel;
    gX_I1 savedDragUndoPushed = s_dragUndoPushed;
    gX_I1 savedDragMoved = s_dragMoved;
    gX_I1 savedArmed = s_canvasArmed;
    gX_I1 savedPress = s_pressCaptured;
    tools_history_clear();
    s_guiDirty = 0;
    s_dragMode = 0;
    s_dragSel = -1;
    s_canvasArmed = 0;
    s_pressCaptured = 0;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 4);
    gX_Heap_SetAmount(&gui.canvases, 1);
    if (gX_Heap_Init(&gui.canvases) != 0) {
        errors++;
    } else {
        gX_GUI_Canvas *mock = (gX_GUI_Canvas *)gui.canvases.data;
        if (!mock || gX_GUI_Canvas_Load(mock) != 0) {
            errors++;
        } else {
            if (gui.canvases.meta) gui.canvases.meta[0].USED = true;
            s_targetCanvas = 0;
            mock->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
            gX_I32 srcIdx = gX_GUI_Canvas_Add_Element(mock);
            if (srcIdx != 0) {
                errors++;
            } else {
                gX_GUI_Element *src = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                    &mock->elements, 0);
                if (!src) {
                    errors++;
                } else {
                    tools_string_copy(src->name, sizeof(src->name), (const gX_I8 *)"src");
                    src->type = gX_GUI_ELEMENT_TYPE_LABEL;
                    src->rect = (gX_Rectangle){100.0f, 100.0f, 80.0f, 40.0f};
                    src->color = (gX_Color){17, 34, 51, 204};
                    src->layer = 2;
                    src->params.scale = (gX_F32v2){1.25f, 0.75f};
                    src->params.angle = 12.5f;
                    if (gX_GUI_Element_Add_Text(src) == 0) {
                        gX_GUI_Element_Text *text = gX_GUI_Element_Text_Get(src, 0);
                        if (text) {
                            tools_string_copy(text->text, sizeof(text->text),
                                (const gX_I8 *)"dup payload");
                            text->fontSize = 17.0f;
                            text->color = (gX_Color){1, 2, 3, 4};
                            tools_text_sync_length(text);
                        }
                    }
                }
            }
            gX_U32 srcGeneration = 0;
            gX_U8 *srcTextData = NULL;
            gX_GUI_Element *src = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                &mock->elements, 0);
            if (src) {
                srcGeneration = src->generation;
                srcTextData = (gX_U8 *)src->texts.data;
            }
            tools_duplicate_element(0);
            src = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(&mock->elements, 0);
            gX_GUI_Element *dst = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                &mock->elements, 1);
            if (!src || !dst || mock->elements.amount != 2) {
                gX_TraceLog(gX_LOG_INFO,
                    "LIFECYCLE FAIL: duplicate growth allocation");
                errors++;
            } else {
                const gX_GUI_Element_Text *dstText = NULL;
                if (dst->texts.amount == 1 && dst->texts.data)
                    dstText = gX_GUI_Element_Text_Get(dst, 0);
                if (strcmp((const char *)src->name, "src") != 0
                    || fabsf(src->rect.x - 100.0f) > 0.001f
                    || src->generation != srcGeneration
                    || src->texts.data != srcTextData
                    || dst->id != 1
                    || dst->generation == 0
                    || dst->generation == src->generation
                    || fabsf(dst->rect.x - 116.0f) > 0.001f
                    || fabsf(dst->rect.y - 116.0f) > 0.001f
                    || fabsf(dst->params.scale.x - 1.25f) > 0.001f
                    || fabsf(dst->params.scale.y - 0.75f) > 0.001f
                    || fabsf(dst->params.angle - 12.5f) > 0.001f
                    || dst->color.r != src->color.r
                    || dst->layer != src->layer
                    || !dstText
                    || strcmp((const char *)dstText->text, "dup payload") != 0
                    || dstText->length != 11
                    || dst->texts.data == src->texts.data) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LIFECYCLE FAIL: duplicate content/id lost srcId=%u dstId=%u",
                        src->id, dst->id);
                    errors++;
                }
            }
            tools_undo_pop(mock);
            if (mock->elements.amount != 1
                || tools_test_find_named(mock, (const gX_I8 *)"src") == NULL) {
                gX_TraceLog(gX_LOG_INFO,
                    "LIFECYCLE FAIL: duplicate undo did not restore dense source");
                errors++;
            }
            tools_history_clear();
            //[ai: idea=GX-I300, reason="duplicate into a reused hole must keep the hole slot id"]
            if (gX_GUI_Canvas_Add_Element(mock) != 1) errors++;
            gX_GUI_Element *filler = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                &mock->elements, 1);
            if (filler) {
                tools_string_copy(filler->name, sizeof(filler->name),
                    (const gX_I8 *)"filler");
                filler->rect = (gX_Rectangle){100.0f, 100.0f, 80.0f, 40.0f};
                filler->layer = 10;
            }
            gX_GUI_Element *base = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                &mock->elements, 0);
            if (base) {
                base->rect = (gX_Rectangle){100.0f, 100.0f, 80.0f, 40.0f};
                base->layer = 1;
            }
            if (gX_GUI_Canvas_Remove_Element(mock, 0) != 0) errors++;
            tools_duplicate_element(1);
            dst = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(&mock->elements, 0);
            src = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(&mock->elements, 1);
            if (!dst || !src || !mock->elements.meta[0].USED
                || !mock->elements.meta[1].USED
                || dst->id != 0
                || dst->generation == src->generation
                || fabsf(dst->rect.x - 116.0f) > 0.001f
                || fabsf(src->rect.x - 100.0f) > 0.001f
                || tools_selection_index(mock) != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "LIFECYCLE FAIL: hole-reuse duplicate dstId=%u",
                    dst ? dst->id : 999u);
                errors++;
            }
            // layer-order hit testing across live slots
            if (gX_GUI_Canvas_Add_Element(mock) != 2) errors++;
            //[ai: idea=GX-I307, reason="heap growth above invalidates element pointers; refresh src after Add_Element"]
            gX_GUI_Element *top = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                &mock->elements, 2);
            src = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                &mock->elements, 1);
            if (top && src) {
                tools_string_copy(top->name, sizeof(top->name), (const gX_I8 *)"top");
                top->rect = src->rect;
                top->visible = 1;
                top->layer = 5;
                src->visible = 1;
                src->layer = 10;
                if (tools_hit_test(mock, 110.0f, 110.0f) != 1) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LIFECYCLE FAIL: layer-order hit did not pick layer 10");
                    errors++;
                }
                top->layer = 20;
                if (tools_hit_test(mock, 110.0f, 110.0f) != 2) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LIFECYCLE FAIL: layer-order hit did not pick slot 2");
                    errors++;
                }
                top->state.IGNORE_OCCLUSION = 1;
                if (tools_hit_test(mock, 110.0f, 110.0f) != 1) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LIFECYCLE FAIL: ignored-occlusion element was picked");
                    errors++;
                }
            }
            //[ai: idea=GX-I300, reason="overlay reads painted geometry, not same-frame panel mutations"]
            tools_selection_set(mock, 1);
            tools_capture_painted_selection(mock);
            {
                gX_GUI_Element *liveSel = tools_selection_resolve(mock);
                gX_Tools_EditorVisual painted;
                gX_I1 hasPainted = tools_painted_visual(mock, &painted);
                gX_F32 paintedX = painted.rect.x;
                if (!liveSel || !hasPainted) {
                    errors++;
                } else {
                    liveSel->rect.x = paintedX + 50.0f;
                    hasPainted = tools_painted_visual(mock, &painted);
                    if (!hasPainted || fabsf(painted.rect.x - paintedX) > 0.001f) {
                        gX_TraceLog(gX_LOG_INFO,
                            "LIFECYCLE FAIL: outline read mutated rect in same frame");
                        errors++;
                    }
                    liveSel->rect.x = paintedX;
                }
            }
            // Properties panel uses balanced scoped IDs (header vs field "text").
            tools_selection_set(mock, 1);
            ImGuiContext *previousContext = ImGui::GetCurrentContext();
            ImGuiContext *testContext = ImGui::CreateContext();
            if (!testContext) {
                errors++;
            } else {
                ImGui::SetCurrentContext(testContext);
                ImGuiIO &io = ImGui::GetIO();
                io.IniFilename = NULL;
                io.LogFilename = NULL;
                io.DisplaySize = ImVec2(1024.0f, 768.0f);
                io.DeltaTime = 1.0f / 60.0f;
                unsigned char *pixels = NULL;
                int width = 0, height = 0;
                io.Fonts->GetTexDataAsRGBA32(&pixels, &width, &height);
                ImGui::NewFrame();
                ImGui::Begin("props-id-test");
                ImGuiID probeBefore = ImGui::GetID("probe");
                ImGui::PushID("props.text");
                ImGuiID headerId = ImGui::GetID("text");
                ImGui::PushID("body");
                ImGuiID fieldId = ImGui::GetID("text");
                ImGui::PopID();
                ImGui::PopID();
                if (headerId == fieldId) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LIFECYCLE FAIL: properties section/field ID collision");
                    errors++;
                }
                tools_panel_properties(mock);
                ImGuiID probeAfter = ImGui::GetID("probe");
                if (probeBefore != probeAfter) {
                    gX_TraceLog(gX_LOG_INFO,
                        "LIFECYCLE FAIL: Properties panel leaked an ImGui ID scope");
                    errors++;
                }
                ImGui::End();
                ImGui::Render();
                ImGui::DestroyContext(testContext);
                ImGui::SetCurrentContext(previousContext);
            }
            //[ai: idea=GX-I300, reason="creation presets author typed text/container defaults"]
            tools_selection_clear();
            gX_I32 labelIdx = gX_GUI_Canvas_Add_Element(mock);
            if (labelIdx >= 0) gX_GUI_Canvas_Remove_Element(mock, (gX_U32)labelIdx);
            tools_add_element(1);
            gX_I32 buttonIdx = gX_GUI_Canvas_Add_Element(mock);
            if (buttonIdx >= 0) gX_GUI_Canvas_Remove_Element(mock, (gX_U32)buttonIdx);
            tools_add_element(2);
            gX_I32 containerIdx = gX_GUI_Canvas_Add_Element(mock);
            if (containerIdx >= 0) gX_GUI_Canvas_Remove_Element(mock, (gX_U32)containerIdx);
            tools_add_element(5);
            //[ai: idea=GX-I307, reason="resolve element pointers after the last heap growth in the fixture"]
            gX_GUI_Element *label = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                &mock->elements, (gX_U32)labelIdx);
            gX_GUI_Element *button = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                &mock->elements, (gX_U32)buttonIdx);
            gX_GUI_Element *container = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                &mock->elements, (gX_U32)containerIdx);
            gX_GUI_Element_Text *labelText = label ? gX_GUI_Element_Text_Get(label, 0) : NULL;
            gX_GUI_Element_Text *buttonText = button ? gX_GUI_Element_Text_Get(button, 0) : NULL;
            if (!label || label->type != gX_GUI_ELEMENT_TYPE_LABEL
                || !labelText || strcmp((const char *)labelText->text, "Label") != 0
                || labelText->length != 5
                || !button || button->type != gX_GUI_ELEMENT_TYPE_BUTTON
                || !button->state.CLICKABLE_LEFT
                || !buttonText || strcmp((const char *)buttonText->text, "Button") != 0
                || !button->stateRendering.TEXT_CENTER_X
                || !button->stateRendering.TEXT_CENTER_Y
                || !container || container->type != gX_GUI_ELEMENT_TYPE_CONTAINER
                || container->layouts.amount != 1) {
                gX_TraceLog(gX_LOG_INFO,
                    "LIFECYCLE FAIL: creation presets missing typed modules");
                errors++;
            }
        }
        if (gui.canvases.data) {
            gX_GUI_Canvas *cs = (gX_GUI_Canvas *)gui.canvases.data;
            if (gui.canvases.amount > 0) gX_GUI_Canvas_Unload(&cs[0]);
        }
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    s_targetCanvas = savedTarget;
    s_selection = savedSelection;
    s_guiDirty = savedDirty;
    s_dragMode = savedDragMode;
    s_dragSel = savedDragSel;
    s_dragUndoPushed = savedDragUndoPushed;
    s_dragMoved = savedDragMoved;
    s_canvasArmed = savedArmed;
    s_pressCaptured = savedPress;
    tools_history_clear();
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR LIFECYCLE tests: all passed");
    return errors;
}

//[ai: idea=GX-I302, reason="verify authored markup root, layout tree, display and onclick survive save/rebuild"]
static gX_I32 tools_test_verify_authored(const gX_I8 *path) {
    gX_I32 errors = 0;
    gX_Markup saved = {0};
    if (gX_GUI_Markup_Load(&saved, path) != 0) {
        gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: load saved authored '%s'", path);
        return 1;
    }
    if (strcmp((const char *)saved.name, "authored") != 0
        || strcmp((const char *)saved.description, "nested") != 0
        || strcmp((const char *)saved.css, "theme.css") != 0
        || strcmp((const char *)saved.script, "demo.as") != 0) {
        gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: authored root metadata lost");
        errors++;
    }
    const gX_MarkupElement *els = (const gX_MarkupElement *)saved.elements.data;
    if (saved.elements.amount != 1 || !els) {
        gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: authored root count %u",
            (unsigned)saved.elements.amount);
        errors++;
    } else {
        const gX_MarkupElement *root = &els[0];
        if (strcmp((const char *)root->type, "container") != 0
            || strcmp((const char *)root->name, "root") != 0
            || strcmp((const char *)root->cssClass, "root-class") != 0
            || strcmp((const char *)root->cssStyle, "color: red") != 0
            || strcmp((const char *)root->texture, "missing.png") != 0
            || strcmp((const char *)root->shader, "missing.frag") != 0
            || strcmp((const char *)root->display, "flex-col") != 0
            || strcmp((const char *)root->justify, "center") != 0
            || strcmp((const char *)root->align, "end") != 0
            || fabsf(root->gap - 0.5f) > 0.001f
            || fabsf(root->padding[0] - 0.25f) > 0.001f
            || fabsf(root->padding[1] - 0.5f) > 0.001f
            || fabsf(root->padding[2] - 0.75f) > 0.001f
            || fabsf(root->padding[3] - 1.0f) > 0.001f
            || !root->wrap
            || strcmp((const char *)root->onclick, "clicked") != 0
            || root->children.amount != 1) {
            gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: authored container fields lost");
            errors++;
        } else {
            const gX_MarkupElement *kid =
                (const gX_MarkupElement *)root->children.data;
            if (!kid
                || strcmp((const char *)kid->name, "label") != 0
                || strcmp((const char *)kid->text, "hi") != 0
                || strcmp((const char *)kid->onclick, "childClicked") != 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: authored child lost");
                errors++;
            }
        }
    }
    gX_GUI_Canvas rebuilt = {0};
    if (gX_GUI_Canvas_Load(&rebuilt) != 0) {
        errors++;
    } else {
        rebuilt.canvasBox = (gX_Rectangle){0, 0, 1024, 768};
        if (!gX_GUI_Markup_Build(&saved, &rebuilt)
            || rebuilt.elements.amount != 2) {
            gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: authored rebuild failed");
            errors++;
        } else {
            const gX_GUI_Element *built =
                (const gX_GUI_Element *)rebuilt.elements.data;
            if (strcmp((const char *)rebuilt.markupCss, "theme.css") != 0
                || strcmp((const char *)rebuilt.markupScript, "demo.as") != 0
                || built[0].type != gX_GUI_ELEMENT_TYPE_CONTAINER
                || built[0].textures.amount != 1 || !built[0].textures.data
                || built[0].shaders.amount != 1 || !built[0].shaders.data) {
                gX_TraceLog(gX_LOG_INFO,
                    "SAVE ISOLATION FAIL: rebuilt authored metadata/layout/media lost");
                errors++;
            } else {
                const gX_GUI_Element_Texture *tx =
                    (const gX_GUI_Element_Texture *)built[0].textures.data;
                const gX_GUI_Element_Shader *sh =
                    (const gX_GUI_Element_Shader *)built[0].shaders.data;
                if (strcmp((const char *)tx->texturePath, "missing.png") != 0
                    || strcmp((const char *)sh->fragPath, "missing.frag") != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: rebuilt authored texture/shader paths lost");
                    errors++;
                }
            }
            if (built[0].layouts.amount != 1 || !built[0].layouts.data) {
                gX_TraceLog(gX_LOG_INFO,
                    "SAVE ISOLATION FAIL: rebuilt container layout missing");
                errors++;
            } else {
                const gX_GUI_Element_Layout *layout =
                    (const gX_GUI_Element_Layout *)built[0].layouts.data;
                if (layout->display != gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_COL
                    || layout->justify != gX_GUI_ELEMENT_LAYOUT_JUSTIFY_CENTER
                    || layout->align != gX_GUI_ELEMENT_LAYOUT_ALIGN_END
                    || fabsf(layout->gap - 0.5f) > 0.001f
                    || fabsf(layout->padding[0] - 0.25f) > 0.001f
                    || fabsf(layout->padding[1] - 0.5f) > 0.001f
                    || fabsf(layout->padding[2] - 0.75f) > 0.001f
                    || fabsf(layout->padding[3] - 1.0f) > 0.001f
                    || !layout->wrap) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: rebuilt container layout lost");
                    errors++;
                }
            }
            gX_I8 handler[gX_GUI_ELEMENT_CALLBACK_CTX_MAX] = {0};
            gX_I8 script[gX_GUI_ELEMENT_FORMAT_MAX] = {0};
            if (!gX_GUI_Markup_OnClickInfo(&built[0], handler, sizeof(handler),
                    script, sizeof(script))
                || strcmp((const char *)handler, "clicked") != 0
                || strcmp((const char *)script, "demo.as") != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "SAVE ISOLATION FAIL: rebuilt container onclick lost");
                errors++;
            }
            memset(handler, 0, sizeof(handler));
            memset(script, 0, sizeof(script));
            if (!gX_GUI_Markup_OnClickInfo(&built[1], handler, sizeof(handler),
                    script, sizeof(script))
                || strcmp((const char *)handler, "childClicked") != 0
                || strcmp((const char *)script, "demo.as") != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "SAVE ISOLATION FAIL: rebuilt child onclick lost");
                errors++;
            }
        }
        gX_GUI_Canvas_Unload(&rebuilt);
    }
    gX_GUI_Markup_Clear(&saved);
    return errors;
}

extern "C" gX_I32 gX_Tools_Editor_TestSaveIsolation(gX_I0) {
    gX_I32 errors = 0;
    gX_I8 authoredBuf[192], exportBuf[192], openedBuf[192], targetBuf[192], keepBuf[192];
    snprintf((char *)authoredBuf, sizeof(authoredBuf), "/tmp/gx_test_%ld_editor_authored.json", (long)getpid());
    snprintf((char *)exportBuf, sizeof(exportBuf), "/tmp/gx_test_%ld_editor_export.json", (long)getpid());
    snprintf((char *)openedBuf, sizeof(openedBuf), "/tmp/gx_test_%ld_editor_opened.json", (long)getpid());
    snprintf((char *)targetBuf, sizeof(targetBuf), "/tmp/gx_test_%ld_editor_target.json", (long)getpid());
    snprintf((char *)keepBuf, sizeof(keepBuf), "/tmp/gx_test_%ld_editor_keep.json", (long)getpid());
    const gX_I8 *authoredPath = authoredBuf;
    const gX_I8 *exportPath = exportBuf;
    const gX_I8 *openedPath = openedBuf;
    const gX_I8 *targetPath = targetBuf;
    const gX_I8 *keepPath = keepBuf;
    remove((char *)authoredPath);
    remove((char *)exportPath);
    remove((char *)openedPath);
    remove((char *)targetPath);
    remove((char *)keepPath);
    const gX_I8 *authoredText = (const gX_I8 *)
        "{\"name\":\"authored\",\"description\":\"nested\",\"css\":\"theme.css\",\"script\":\"demo.as\",\"templateID\":0,\"elements\":[{\"type\":\"panel\",\"name\":\"root\",\"class\":\"root-class\",\"style\":\"color: red\",\"gx\":1,\"gy\":1,\"gw\":4,\"gh\":4,\"texture\":\"missing.png\",\"shader\":\"missing.frag\",\"display\":\"flex-col\",\"justify\":\"center\",\"align\":\"end\",\"gap\":0.5,\"paddingTop\":0.25,\"paddingRight\":0.5,\"paddingBottom\":0.75,\"paddingLeft\":1,\"wrap\":true,\"onclick\":\"clicked()\",\"children\":[{\"type\":\"text\",\"name\":\"label\",\"text\":\"hi\",\"onclick\":\"childClicked\"}]}]}";
    const gX_I8 *unchangedText = (const gX_I8 *)"KEEP-ORIGINAL-BYTES";
    if (!tools_test_write_text(authoredPath, authoredText)
        || !tools_test_write_text(targetPath, unchangedText)
        || !tools_test_write_text(keepPath, unchangedText)) {
        gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: fixture write");
        return 1;
    }
    gX_U8 beforeTarget[128];
    size_t beforeTargetLen = 0;
    tools_test_file_bytes(targetPath, beforeTarget, sizeof(beforeTarget), &beforeTargetLen);
    for (gX_I32 pass = 0; pass < 3; pass++) {
        gX_U32 count = pass == 0 ? 64u : (pass == 1 ? 65u : 128u);
        gX_Markup markup;
        memset(&markup, 0, sizeof(markup));
        errors += tools_test_capture_controls(count, pass == 0 ? 10 : -1, &markup, pass == 2 ? 1 : 0);
        if (markup.elements.state.INITIALIZED) gX_GUI_Markup_Clear(&markup);
    }
    gX_GUI_Canvas twoText = {0};
    if (gX_GUI_Canvas_Load(&twoText) == 0) {
        if (tools_test_add_named(&twoText, (const gX_I8 *)"two-text", 12.0f)
            && gX_GUI_Element_Add_Text(&((gX_GUI_Element *)twoText.elements.data)[0]) == 0
            && gX_GUI_Element_Add_Text(&((gX_GUI_Element *)twoText.elements.data)[0]) == 0) {
            gX_GUI_Element *el = &((gX_GUI_Element *)twoText.elements.data)[0];
            gX_GUI_Element_Text *t0 = gX_GUI_Element_Text_Get(el, 0);
            gX_GUI_Element_Text *t1 = gX_GUI_Element_Text_Get(el, 1);
            tools_string_copy(t0->text, sizeof(t0->text), (const gX_I8 *)"first text");
            tools_string_copy(t1->text, sizeof(t1->text), (const gX_I8 *)"second text");
            gX_Markup markup;
            if (!tools_snapshot_canvas(&twoText, &markup)) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: two-text snapshot rejected");
                errors++;
            } else {
                const gX_MarkupElement *root = (const gX_MarkupElement *)markup.elements.data;
                if (markup.elements.amount != 1 || !root
                    || strcmp((const char *)root->name, "two-text") != 0
                    || strcmp((const char *)root->text, "first text") != 0
                    || root->children.amount != 1) {
                    gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: two-text capture lost extra text");
                    errors++;
                } else {
                    const gX_MarkupElement *kid = (const gX_MarkupElement *)root->children.data;
                    if (!kid || strcmp((const char *)kid->text, "second text") != 0) errors++;
                }
                gX_GUI_Markup_Clear(&markup);
            }
        } else {
            errors++;
        }
        gX_GUI_Canvas_Unload(&twoText);
    } else {
        errors++;
    }
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedTarget = s_targetCanvas;
    gX_Tools_Editor_Handle savedSelection = s_selection;
    gX_I8 savedMarkupPath[sizeof(s_markupPath)];
    gX_I8 savedSavePath[sizeof(s_savePath)];
    memcpy(savedMarkupPath, s_markupPath, sizeof(savedMarkupPath));
    memcpy(savedSavePath, s_savePath, sizeof(savedSavePath));
    gX_I1 savedConfirm = s_confirmOverwrite;
    gX_I8 savedError[sizeof(s_saveError)];
    memcpy(savedError, s_saveError, sizeof(savedError));
    gX_I1 savedErrorOpen = s_saveErrorOpen;
    gX_I1 savedDirty = s_guiDirty;
    s_guiDirty = 0;
    tools_history_clear();
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 4);
    gX_Heap_SetAmount(&gui.canvases, 1);
    if (gX_Heap_Init(&gui.canvases) != 0) {
        errors++;
    } else {
        gX_GUI_Canvas *mock = (gX_GUI_Canvas *)gui.canvases.data;
        if (!mock || gX_GUI_Canvas_Load(mock) != 0) {
            errors++;
        } else {
            if (gui.canvases.meta) gui.canvases.meta[0].USED = true;
            if (!tools_test_add_named(mock, (const gX_I8 *)"flat", 16.0f)) errors++;
            gX_GUI_Element *flatEl = tools_test_find_named(mock, (const gX_I8 *)"flat");
            if (flatEl && gX_GUI_Element_Add_Text(flatEl) == 0) {
                gX_GUI_Element_Text *t = gX_GUI_Element_Text_Get(flatEl, 0);
                tools_string_copy(t->text, sizeof(t->text), (const gX_I8 *)"flat export");
            }
            s_targetCanvas = 0;
            gX_I8 altAuthoredBuf[256];
            snprintf((char *)altAuthoredBuf, sizeof(altAuthoredBuf),
                "/tmp/../tmp/gx_test_%ld_editor_authored.json", (long)getpid());
            tools_string_copy(s_markupPath, sizeof(s_markupPath), authoredPath);
            tools_string_copy(s_savePath, sizeof(s_savePath), exportPath);
            s_guiDirty = 1;
            s_saveErrorOpen = 0;
            if (gX_Tools_Editor_SaveSnapshot() != 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: visual export to separate path failed");
                errors++;
            } else {
                if (s_guiDirty != 1
                    || strcmp((const char *)s_markupPath, (const char *)authoredPath) != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: export cleared dirty or replaced opened document");
                    errors++;
                }
                gX_U8 exported[2048];
                size_t exportedLen = 0;
                if (!tools_test_file_bytes(exportPath, exported, sizeof(exported) - 1, &exportedLen)) {
                    errors++;
                } else {
                    exported[exportedLen] = '\0';
                    if (!strstr((const char *)exported, "flat")
                        || !strstr((const char *)exported, "flat export")) {
                        gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: exported snapshot missing content");
                        errors++;
                    }
                }
            }
            tools_string_copy(s_markupPath, sizeof(s_markupPath), exportPath);
            tools_string_copy(s_savePath, sizeof(s_savePath), targetPath);
            s_confirmOverwrite = 0;
            tools_save_request();
            gX_U8 afterTarget[128];
            size_t afterTargetLen = 0;
            tools_test_file_bytes(targetPath, afterTarget, sizeof(afterTarget), &afterTargetLen);
            if (s_confirmOverwrite != 1 || afterTargetLen != beforeTargetLen
                || memcmp(afterTarget, beforeTarget, beforeTargetLen) != 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: overwrite request bypassed confirmation");
                errors++;
            }
            s_confirmOverwrite = 0;
            tools_save_now();
            tools_test_file_bytes(targetPath, afterTarget, sizeof(afterTarget), &afterTargetLen);
            if (afterTargetLen == beforeTargetLen
                && memcmp(afterTarget, beforeTarget, beforeTargetLen) == 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: confirmed overwrite did not write");
                errors++;
            }
            s_saveErrorOpen = 0;
            tools_string_copy(s_markupPath, sizeof(s_markupPath), exportPath);
            tools_string_copy(s_savePath, sizeof(s_savePath), exportPath);
            s_confirmOverwrite = 0;
            s_guiDirty = 1;
            tools_save_request();
            if (s_confirmOverwrite != 0 || s_saveErrorOpen != 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: opened-file save prompted unexpectedly");
                errors++;
            }
            if (s_guiDirty != 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: same-document save did not clear dirty");
                errors++;
            }
            tools_string_copy(s_markupPath, sizeof(s_markupPath), (const gX_I8 *)"");
            tools_string_copy(s_savePath, sizeof(s_savePath), openedPath);
            s_guiDirty = 1;
            if (gX_Tools_Editor_SaveSnapshot() != 0 || s_guiDirty != 0
                || strcmp((const char *)s_markupPath, (const char *)openedPath) != 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: new document path was not adopted");
                errors++;
            }
            //[ai: idea=GX-I300, reason="unsaveable multi-text and negative geometry refuse without touching the file"]
            if (flatEl && gX_GUI_Element_Add_Text(flatEl) == 0) {
                gX_GUI_Element_Text *extra = gX_GUI_Element_Text_Get(flatEl, 1);
                if (extra) {
                    tools_string_copy(extra->text, sizeof(extra->text),
                        (const gX_I8 *)"second text");
                    tools_text_sync_length(extra);
                }
                tools_string_copy(s_markupPath, sizeof(s_markupPath), openedPath);
                tools_string_copy(s_savePath, sizeof(s_savePath), keepPath);
                s_guiDirty = 1;
                s_saveError[0] = '\0';
                if (gX_Tools_Editor_SaveSnapshot() == 0
                    || !strstr((const char *)s_saveError, "multiple text")) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: multi-text export was not refused");
                    errors++;
                }
                gX_U8 afterKeep[128];
                size_t afterKeepLen = 0;
                tools_test_file_bytes(keepPath, afterKeep, sizeof(afterKeep), &afterKeepLen);
                if (afterKeepLen != beforeTargetLen
                    || memcmp(afterKeep, beforeTarget, beforeTargetLen) != 0
                    || s_guiDirty != 1) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: refused multi-text export touched file or dirty");
                    errors++;
                }
            } else {
                errors++;
            }
            if (flatEl) {
                gX_GUI_Element_Remove_Text(flatEl, 1);
                flatEl->rect.x = -4.0f;
                s_saveError[0] = '\0';
                if (gX_Tools_Editor_SaveSnapshot() == 0
                    || !strstr((const char *)s_saveError, "negative or zero-size")) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: negative geometry export not refused");
                    errors++;
                }
                flatEl->rect.x = 16.0f;
            }
            tools_string_copy(s_markupPath, sizeof(s_markupPath), (const gX_I8 *)"");
            tools_string_copy(s_savePath, sizeof(s_savePath), keepPath);
            if (gX_GUI_Canvas_Clear(mock) != 0) errors++;
            if (gX_Heap_SetMax(&mock->elements, 256) != 0) errors++;
            for (gX_U32 i = 0; i < 129; i++) {
                gX_I8 name[32];
                snprintf((char *)name, sizeof(name), "over%03u", (unsigned)i);
                if (!tools_test_add_named(mock, name, (gX_F32)i)) {
                    errors++;
                    break;
                }
            }
            s_saveErrorOpen = 0;
            tools_save_now();
            gX_U8 afterKeep[128];
            size_t afterKeepLen = 0;
            tools_test_file_bytes(keepPath, afterKeep, sizeof(afterKeep), &afterKeepLen);
            if (s_saveErrorOpen != 1 || afterKeepLen != beforeTargetLen
                || memcmp(afterKeep, beforeTarget, beforeTargetLen) != 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: 129-element capture overwrote file or hid error");
                errors++;
            }
            s_saveErrorOpen = 0;
            //[ai: idea=GX-I302, reason="authored in-place and separate-path saves preserve css/script/tree/callbacks/display"]
            if (gX_GUI_Canvas_Clear(mock) != 0) errors++;
            if (gX_Heap_SetMax(&mock->elements,
                    gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS) != 0) errors++;
            mock->canvasBox = (gX_Rectangle){0, 0, 1024, 768};
            {
                gX_Markup authored = {0};
                if (gX_GUI_Markup_Load(&authored, authoredPath) != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: authored fixture did not load");
                    errors++;
                } else if (!gX_GUI_Markup_Build(&authored, mock)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: authored fixture did not build");
                    errors++;
                }
                gX_GUI_Markup_Clear(&authored);
            }
            tools_string_copy(s_markupPath, sizeof(s_markupPath), authoredPath);
            tools_string_copy(s_savePath, sizeof(s_savePath), exportPath);
            s_guiDirty = 1;
            s_saveError[0] = '\0';
            if (gX_Tools_Editor_SaveSnapshot() != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "SAVE ISOLATION FAIL: authored export to separate path failed");
                errors++;
            } else {
                if (s_guiDirty != 1
                    || strcmp((const char *)s_markupPath,
                        (const char *)authoredPath) != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: authored export cleared dirty or replaced document");
                    errors++;
                }
                errors += tools_test_verify_authored(exportPath);
            }
            tools_string_copy(s_savePath, sizeof(s_savePath), altAuthoredBuf);
            s_guiDirty = 1;
            s_saveError[0] = '\0';
            if (gX_Tools_Editor_SaveSnapshot() != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "SAVE ISOLATION FAIL: authored in-place save failed: %s",
                    (const char *)s_saveError);
                errors++;
            } else {
                if (s_guiDirty != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: authored in-place save did not clear dirty");
                    errors++;
                }
                errors += tools_test_verify_authored(authoredPath);
            }
            s_saveError[0] = '\0';
            if (tools_test_write_text(authoredPath,
                    (const gX_I8 *)"{\"elements\":[")) {
                tools_string_copy(s_savePath, sizeof(s_savePath), authoredPath);
                if (gX_Tools_Editor_SaveSnapshot() == 0
                    || !strstr((const char *)s_saveError,
                        "cannot verify authored markup")) {
                    gX_TraceLog(gX_LOG_INFO,
                        "SAVE ISOLATION FAIL: malformed authored target was not refused");
                    errors++;
                }
            } else {
                errors++;
            }
            s_saveErrorOpen = 0;
            gX_GUI_Canvas_Unload(mock);
        }
        gX_Heap_DeInit(&gui.canvases);
    }
    gui.canvases = savedCanvases;
    s_targetCanvas = savedTarget;
    s_selection = savedSelection;
    memcpy(s_markupPath, savedMarkupPath, sizeof(s_markupPath));
    memcpy(s_savePath, savedSavePath, sizeof(s_savePath));
    s_confirmOverwrite = savedConfirm;
    memcpy(s_saveError, savedError, sizeof(s_saveError));
    s_saveErrorOpen = savedErrorOpen;
    s_guiDirty = savedDirty;
    tools_history_clear();
    remove((char *)authoredPath);
    remove((char *)exportPath);
    remove((char *)openedPath);
    remove((char *)targetPath);
    remove((char *)keepPath);
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "EDITOR SAVE ISOLATION tests: all passed");
    return errors;
}

//[ai: idea=GX-I295, reason="cross-canvas retarget restores solo/view and transfers lock"]
extern "C" gX_I32 gX_Tools_Editor_TestRetargetIsolation(gX_I0) {
    gX_I32 errors = 0;
    gX_Heap savedCanvases = gui.canvases;
    gX_I32 savedTarget = s_targetCanvas;
    gX_F32v2 savedOffset = s_savedCanvasOffset;
    gX_F32v2 savedScale = s_savedCanvasScale;
    gX_I1 savedViewSaved = s_viewSaved;
    gX_U32 savedViewGeneration = s_viewCanvasGeneration;
    gX_F32 savedZoom = s_viewZoom;
    gX_F32v2 savedPan = s_viewPan;
    gX_I1 savedPanOwned = s_panOwned;
    gX_I1 savedPanMoved = s_panMoved;
    gX_I1 savedOpened = s_editorOpened;
    gX_I1 savedSoloOn = s_soloOn;
    gX_I1 *savedSoloStash = s_soloStash;
    gX_U32 savedSoloAmount = s_soloAmount;
    gX_I32 savedSoloSel = s_soloSel;
    gX_I32 savedSoloCanvas = s_soloCanvas;
    gX_U32 savedSoloCanvasGeneration = s_soloCanvasGeneration;
    gX_I32 savedPending = s_pendingSelect;
    gX_I32 savedDragMode = s_dragMode;
    gX_I32 savedDragSel = s_dragSel;
    gX_I1 savedArmed = s_canvasArmed;
    gX_I1 savedPress = s_pressCaptured;
    gX_I1 savedDirty = s_guiDirty;
    s_guiDirty = 0;
    gX_I8 savedMarkupPath[sizeof(s_markupPath)];
    gX_I8 savedSavePath[sizeof(s_savePath)];
    gX_I8 savedPendingSave[sizeof(s_pendingSave)];
    gX_I8 savedSaveError[sizeof(s_saveError)];
    memcpy(savedMarkupPath, s_markupPath, sizeof(savedMarkupPath));
    memcpy(savedSavePath, s_savePath, sizeof(savedSavePath));
    memcpy(savedPendingSave, s_pendingSave, sizeof(savedPendingSave));
    memcpy(savedSaveError, s_saveError, sizeof(savedSaveError));
    gX_I1 savedConfirm = s_confirmOverwrite;
    gX_I1 savedErrorOpen = s_saveErrorOpen;

    s_soloStash = NULL;
    s_soloAmount = 0;
    s_soloSel = -2;
    s_soloCanvas = -1;
    s_soloCanvasGeneration = 0;
    s_pendingSelect = -1;
    s_dragMode = 0;
    s_dragSel = -1;
    s_canvasArmed = 0;
    s_pressCaptured = 0;
    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 2);
    gX_Heap_SetAmount(&gui.canvases, 0);
    if (gX_Heap_Init(&gui.canvases) != 0
        || gX_GUI_Add_Canvas() != 0 || gX_GUI_Add_Canvas() != 0) {
        gX_TraceLog(gX_LOG_INFO, "RETARGET ISOLATION FAIL: canvas setup");
        errors++;
    } else {
        gX_GUI_Canvas *cA = tools_live_canvas(0);
        gX_GUI_Canvas *cB = tools_live_canvas(1);
        if (!cA || !cB
            || gX_GUI_Canvas_Add_Element(cA) != 0
            || gX_GUI_Canvas_Add_Element(cA) != 1
            || gX_GUI_Canvas_Add_Element(cB) != 0
            || gX_GUI_Canvas_Add_Element(cB) != 1) {
            gX_TraceLog(gX_LOG_INFO, "RETARGET ISOLATION FAIL: element setup");
            errors++;
        } else {
            cA->canvasOffset = (gX_F32v2){10.0f, 20.0f};
            cA->canvasScale = (gX_F32v2){1.5f, 1.5f};
            cB->canvasOffset = (gX_F32v2){30.0f, 40.0f};
            cB->canvasScale = (gX_F32v2){0.5f, 0.5f};
            cA->elements.meta[0].DRAW = true;
            cA->elements.meta[1].DRAW = true;
            cB->elements.meta[0].DRAW = true;
            cB->elements.meta[1].DRAW = false;
            s_targetCanvas = 0;
            s_savedCanvasOffset = cA->canvasOffset;
            s_savedCanvasScale = cA->canvasScale;
            s_viewSaved = 1;
            s_viewCanvasGeneration = cA->buildGeneration;
            s_editorOpened = 1;
            s_viewZoom = 2.0f;
            s_viewPan = (gX_F32v2){99.0f, 88.0f};
            s_panMoved = 1;
            s_soloOn = 1;
            tools_selection_set(cA, 1);
            tools_solo_apply(cA);
            tools_edit_lock_set(0);
            if (cA->elements.meta[0].DRAW || !cA->elements.meta[1].DRAW) {
                gX_TraceLog(gX_LOG_INFO, "RETARGET ISOLATION FAIL: solo fixture");
                errors++;
            }
            cA->canvasOffset = (gX_F32v2){99.0f, 88.0f};
            cA->canvasScale = (gX_F32v2){2.0f, 2.0f};
            strcpy((char *)s_markupPath, "doc.json");
            strcpy((char *)s_savePath, "doc.json");
            if (!tools_retarget_canvas(1)) {
                gX_TraceLog(gX_LOG_INFO, "RETARGET ISOLATION FAIL: retarget A->B rejected");
                errors++;
            } else {
                if (cA->canvasOffset.x != 10.0f || cA->canvasOffset.y != 20.0f
                    || cA->canvasScale.x != 1.5f || cA->canvasScale.y != 1.5f
                    || !cA->elements.meta[0].DRAW || !cA->elements.meta[1].DRAW
                    || cA->editLock || s_markupPath[0] || s_savePath[0]) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RETARGET ISOLATION FAIL: old A preview not restored");
                    errors++;
                }
                if (s_targetCanvas != 1 || !cB->editLock
                    || cB->elements.meta[0].DRAW != true
                    || cB->elements.meta[1].DRAW != false
                    || s_savedCanvasOffset.x != 30.0f
                    || s_savedCanvasOffset.y != 40.0f
                    || s_savedCanvasScale.x != 0.5f
                    || s_savedCanvasScale.y != 0.5f
                    || s_viewSaved != 1 || s_viewZoom != 1.0f
                    || s_viewPan.x != 0.0f || s_viewPan.y != 0.0f
                    || s_panMoved != 0 || tools_selection_index(cB) >= 0
                    || s_pendingSelect != -1 || s_dragMode != 0
                    || s_dragSel != -1 || s_canvasArmed != 0
                    || s_pressCaptured != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RETARGET ISOLATION FAIL: new B state/lock/capture wrong");
                    errors++;
                }
                s_soloOn = 1;
                tools_selection_set(cB, 1);
                tools_solo_apply(cB);
                if (cB->elements.meta[0].DRAW || !cB->elements.meta[1].DRAW) {
                    gX_TraceLog(gX_LOG_INFO, "RETARGET ISOLATION FAIL: B solo fixture");
                    errors++;
                }
                cB->canvasOffset = (gX_F32v2){77.0f, 66.0f};
                cB->canvasScale = (gX_F32v2){3.0f, 3.0f};
                if (!tools_retarget_canvas(0)) {
                    gX_TraceLog(gX_LOG_INFO, "RETARGET ISOLATION FAIL: retarget B->A rejected");
                    errors++;
                } else if (cB->canvasOffset.x != 30.0f || cB->canvasOffset.y != 40.0f
                    || cB->canvasScale.x != 0.5f || cB->canvasScale.y != 0.5f
                    || cB->elements.meta[0].DRAW != true
                    || cB->elements.meta[1].DRAW != false
                    || cB->editLock || !cA->editLock
                    || s_targetCanvas != 0 || s_savedCanvasOffset.x != 10.0f
                    || s_savedCanvasOffset.y != 20.0f
                    || s_savedCanvasScale.x != 1.5f || s_savedCanvasScale.y != 1.5f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RETARGET ISOLATION FAIL: B restore or A recapture wrong");
                    errors++;
                }
                if (tools_retarget_canvas(9) || tools_retarget_canvas(-1)) {
                    gX_TraceLog(gX_LOG_INFO, "RETARGET ISOLATION FAIL: invalid target accepted");
                    errors++;
                }
                gui.canvases.meta[1].USED = false;
                if (tools_retarget_canvas(1)) {
                    gX_TraceLog(gX_LOG_INFO, "RETARGET ISOLATION FAIL: unused target accepted");
                    errors++;
                }
                gui.canvases.meta[1].USED = true;
            }
        }
        if (gui.canvases.data) {
            gX_GUI_Canvas *cs = (gX_GUI_Canvas *)gui.canvases.data;
            if (gui.canvases.amount > 0) gX_GUI_Canvas_Unload(&cs[0]);
            if (gui.canvases.amount > 1) gX_GUI_Canvas_Unload(&cs[1]);
        }
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    s_targetCanvas = savedTarget;
    s_savedCanvasOffset = savedOffset;
    s_savedCanvasScale = savedScale;
    s_viewSaved = savedViewSaved;
    s_viewCanvasGeneration = savedViewGeneration;
    s_viewZoom = savedZoom;
    s_viewPan = savedPan;
    s_panOwned = savedPanOwned;
    s_panMoved = savedPanMoved;
    s_editorOpened = savedOpened;
    s_soloOn = savedSoloOn;
    s_soloStash = savedSoloStash;
    s_soloAmount = savedSoloAmount;
    s_soloSel = savedSoloSel;
    s_soloCanvas = savedSoloCanvas;
    s_soloCanvasGeneration = savedSoloCanvasGeneration;
    s_pendingSelect = savedPending;
    s_dragMode = savedDragMode;
    s_dragSel = savedDragSel;
    s_canvasArmed = savedArmed;
    s_pressCaptured = savedPress;
    s_guiDirty = savedDirty;
    memcpy(s_markupPath, savedMarkupPath, sizeof(s_markupPath));
    memcpy(s_savePath, savedSavePath, sizeof(s_savePath));
    memcpy(s_pendingSave, savedPendingSave, sizeof(s_pendingSave));
    memcpy(s_saveError, savedSaveError, sizeof(s_saveError));
    s_confirmOverwrite = savedConfirm;
    s_saveErrorOpen = savedErrorOpen;
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR RETARGET ISOLATION tests: all passed");
    return errors;
}

//[ai: idea=GX-I299, reason="verify center-pivot transform alignment for pick, handles, zoom anchor and drag"]
extern "C" gX_I32 gX_Tools_Editor_TestTransformAlignment(gX_I0) {
    gX_I32 errors = 0;
    ImGuiContext *previousContext = ImGui::GetCurrentContext();
    ImGuiContext *testContext = ImGui::CreateContext();
    if (!testContext) return 1;
    ImGui::SetCurrentContext(testContext);
    ImGui::GetIO().WantCaptureMouse = false;

    gX_I32 savedTarget = s_targetCanvas;
    gX_Tools_Editor_Handle savedSelection = s_selection;
    gX_I32 savedDragMode = s_dragMode;
    gX_I32 savedDragSel = s_dragSel;
    gX_F32v2 savedDragStartMouse = s_dragStartMouse;
    gX_Rectangle savedDragStartRect = s_dragStartRect;
    gX_I1 savedArmed = s_canvasArmed;
    gX_I1 savedPress = s_pressCaptured;
    gX_I1 savedUnlocked = s_canvasUnlocked;
    gX_I1 savedSnap = s_snapOn;
    gX_I1 savedDirty = s_guiDirty;
    gX_I1 savedUndoPushed = s_dragUndoPushed;
    gX_F32v2 savedMouse = input.mouse.coord;
    gX_I1 savedDown = input.mouse.leftButton.DOWN;
    gX_I1 savedPressed = input.mouse.leftButton.PRESSED;
    gX_I1 savedReleased = input.mouse.leftButton.RELEASED;
    gX_I1 savedUp = input.mouse.leftButton.UP;
    gX_I1 savedDragMoved = s_dragMoved;
    gX_I1 savedGridOn = s_gridOn;
    gX_I1 savedOverlayOn = s_overlayOn;
    gX_I1 savedViewSaved = s_viewSaved;
    gX_U32 savedViewGeneration = s_viewCanvasGeneration;
    gX_F32v2 savedSavedScale = s_savedCanvasScale;
    gX_F32v2 savedSavedOffset = s_savedCanvasOffset;
    gX_F32 savedZoom = s_viewZoom;
    gX_F32v2 savedPan = s_viewPan;
    gX_I1 savedPanOwned = s_panOwned;
    gX_I1 savedPanMoved = s_panMoved;
    ImGuiID savedPropertyGesture = s_propertyEditGesture;
    gX_Tools_EditorSnap savedUndo[GX_TOOLS_UNDO_MAX];
    gX_Tools_EditorSnap savedRedo[GX_TOOLS_UNDO_MAX];
    memcpy(savedUndo, s_undo, sizeof(s_undo));
    memcpy(savedRedo, s_redo, sizeof(s_redo));
    gX_I32 savedUndoHead = s_undoHead, savedUndoCount = s_undoCount;
    gX_I32 savedRedoHead = s_redoHead, savedRedoCount = s_redoCount;
    memset(s_undo, 0, sizeof(s_undo));
    memset(s_redo, 0, sizeof(s_redo));
    s_undoHead = 0;
    s_undoCount = 0;
    s_redoHead = 0;
    s_redoCount = 0;
    s_propertyEditGesture = 0;

    gX_I32 savedScreenW = maindata.screenWidth;
    gX_I32 savedScreenH = maindata.screenHeight;
    gX_Rectangle savedViewport = gui.viewportBox;

    maindata.screenWidth = 400;
    maindata.screenHeight = 300;
    gui.viewportBox = (gX_Rectangle){0.0f, 0.0f, 400.0f, 300.0f};

    gX_GUI_Canvas canvas = {0};
    gX_I1 loaded = gX_GUI_Canvas_Load(&canvas) == 0;
    if (!loaded) {
        errors++;
    } else {
        canvas.canvasBox = (gX_Rectangle){100.0f, 100.0f, 200.0f, 100.0f};
        canvas.buffer.width = 200;
        canvas.buffer.height = 100;
        canvas.buffer.loadingState.loaded = true;
        gX_Rectangle rect = {60.0f, 30.0f, 80.0f, 40.0f};
        gX_F32 zooms[3] = {0.5f, 1.0f, 2.0f};
        gX_F32 angles[2] = {0.0f, 25.0f};
        gX_F32v2 points[5] = {
            {60.0f, 30.0f}, {140.0f, 30.0f}, {140.0f, 70.0f},
            {60.0f, 70.0f}, {100.0f, 50.0f}
        };
        gX_F32 handleX[8] = {60.0f, 140.0f, 60.0f, 140.0f,
            60.0f, 140.0f, 100.0f, 100.0f};
        gX_F32 handleY[8] = {30.0f, 30.0f, 70.0f, 70.0f,
            50.0f, 50.0f, 30.0f, 70.0f};
        gX_GUI_Element element;
        memset(&element, 0, sizeof(element));
        element.rect = rect;
        for (gX_I32 zi = 0; zi < 3; zi++) {
            for (gX_I32 ai = 0; ai < 2; ai++) {
                canvas.canvasOffset = (gX_F32v2){12.0f, -7.0f};
                canvas.canvasScale = (gX_F32v2){zooms[zi], zooms[zi]};
                canvas.canvasAngle = angles[ai];
                for (gX_I32 pi = 0; pi < 5; pi++) {
                    gX_F32v2 game;
                    if (!gX_GUI_Canvas_ToScreenPoint(&canvas, points[pi], &game)) {
                        errors++;
                        continue;
                    }
                    gX_Rectangle expected = gX_GUI_GameToScreen(
                        (gX_Rectangle){game.x, game.y, 0.0f, 0.0f});
                    gX_F32 sx = 0.0f, sy = 0.0f;
                    if (!tools_buffer_to_screen(&canvas, points[pi].x,
                            points[pi].y, &sx, &sy)
                        || !isfinite(sx) || !isfinite(sy)
                        || fabsf(sx - expected.x) > 0.02f
                        || fabsf(sy - expected.y) > 0.02f) {
                        gX_TraceLog(gX_LOG_INFO,
                            "EDITOR TRANSFORM FAIL: screen zoom=%.1f angle=%.0f pt=%d got=%.2f,%.2f exp=%.2f,%.2f",
                            zooms[zi], angles[ai], pi, sx, sy, expected.x, expected.y);
                        errors++;
                    }
                    gX_F32 lx = 0.0f, ly = 0.0f;
                    if (!tools_canvas_local(&canvas, game.x, game.y, &lx, &ly)
                        || !isfinite(lx) || !isfinite(ly)
                        || fabsf(lx - points[pi].x) > 0.02f
                        || fabsf(ly - points[pi].y) > 0.02f) {
                        gX_TraceLog(gX_LOG_INFO,
                            "EDITOR TRANSFORM FAIL: inverse zoom=%.1f angle=%.0f pt=%d got=%.2f,%.2f",
                            zooms[zi], angles[ai], pi, lx, ly);
                        errors++;
                    }
                }
                for (gX_I32 hi = 0; hi < 8; hi++) {
                    gX_F32 hx = 0.0f, hy = 0.0f;
                    if (!tools_buffer_to_screen(&canvas, handleX[hi],
                            handleY[hi], &hx, &hy)
                        || !isfinite(hx) || !isfinite(hy)) {
                        errors++;
                        continue;
                    }
                    gX_I32 hit = tools_resize_handle(&canvas, &element, hx, hy);
                    if (hit != hi + 2) {
                        gX_TraceLog(gX_LOG_INFO,
                            "EDITOR TRANSFORM FAIL: handle zoom=%.1f angle=%.0f idx=%d got=%d",
                            zooms[zi], angles[ai], hi, hit);
                        errors++;
                    }
                    gX_I32 edgeHit = tools_resize_handle(&canvas, &element,
                        hx + 4.0f, hy + 4.0f);
                    if (edgeHit != hi + 2) {
                        gX_TraceLog(gX_LOG_INFO,
                            "EDITOR TRANSFORM FAIL: handle square zoom=%.1f angle=%.0f idx=%d got=%d",
                            zooms[zi], angles[ai], hi, edgeHit);
                        errors++;
                    }
                }
                if (angles[ai] == 0.0f) {
                    gX_F32 sx = 0.0f, sy = 0.0f;
                    tools_buffer_to_screen(&canvas, 100.0f, 50.0f, &sx, &sy);
                    gX_F32 expectedX = canvas.canvasBox.x + canvas.canvasOffset.x
                        + canvas.canvasBox.width * 0.5f;
                    gX_F32 expectedY = canvas.canvasBox.y + canvas.canvasOffset.y
                        + canvas.canvasBox.height * 0.5f;
                    if (!isfinite(sx) || !isfinite(sy)
                        || fabsf(sx - expectedX) > 0.02f
                        || fabsf(sy - expectedY) > 0.02f) {
                        gX_TraceLog(gX_LOG_INFO,
                            "EDITOR TRANSFORM FAIL: center pivot zoom=%.1f got=%.2f,%.2f exp=%.2f,%.2f",
                            zooms[zi], sx, sy, expectedX, expectedY);
                        errors++;
                    }
                }
            }
        }

        // 4x handle priority must not steal clicks along an entire edge strip
        canvas.canvasOffset = (gX_F32v2){12.0f, -7.0f};
        canvas.canvasScale = (gX_F32v2){4.0f, 4.0f};
        canvas.canvasAngle = 0.0f;
        gX_F32 stripX = 0.0f, stripY = 0.0f;
        if (!tools_buffer_to_screen(&canvas, 60.0f, 50.0f, &stripX, &stripY)
            || tools_resize_handle(&canvas, &element,
                stripX + 15.0f, stripY) != 0) {
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR TRANSFORM FAIL: 4x edge strip stole handle priority");
            errors++;
        }

        // saved base scale stays immutable and degenerate scales reject views
        canvas.canvasOffset = (gX_F32v2){12.0f, -7.0f};
        canvas.canvasScale = (gX_F32v2){7.0f, 7.0f};
        canvas.canvasAngle = 0.0f;
        s_viewSaved = 1;
        s_viewCanvasGeneration = canvas.buildGeneration;
        s_savedCanvasOffset = (gX_F32v2){12.0f, -7.0f};
        s_savedCanvasScale = (gX_F32v2){1.5f, 0.75f};
        s_viewZoom = 2.0f;
        s_viewPan = (gX_F32v2){5.0f, 6.0f};
        tools_apply_view_transform(&canvas);
        tools_apply_view_transform(&canvas);
        if (fabsf(canvas.canvasScale.x - 3.0f) > 0.02f
            || fabsf(canvas.canvasScale.y - 1.5f) > 0.02f
            || fabsf(canvas.canvasOffset.x - 17.0f) > 0.02f
            || fabsf(canvas.canvasOffset.y - (-1.0f)) > 0.02f) {
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR TRANSFORM FAIL: base scale compounded %.2f,%.2f",
                canvas.canvasScale.x, canvas.canvasScale.y);
            errors++;
        }
        s_savedCanvasScale = (gX_F32v2){0.0f, 0.0f};
        canvas.canvasOffset = (gX_F32v2){12.0f, -7.0f};
        canvas.canvasScale = (gX_F32v2){7.0f, 7.0f};
        tools_apply_view_transform(&canvas);
        gX_F32 zx = 0.0f, zy = 0.0f;
        if (canvas.canvasScale.x != 0.0f || canvas.canvasScale.y != 0.0f
            || tools_canvas_local(&canvas, 77.0f, 44.0f, &zx, &zy)
            || tools_buffer_to_screen(&canvas, 60.0f, 30.0f, &zx, &zy)) {
            gX_TraceLog(gX_LOG_INFO,
                "EDITOR TRANSFORM FAIL: zero base scale became hittable");
            errors++;
        }
        s_viewSaved = 0;
        s_viewCanvasGeneration = 0;
        s_savedCanvasScale = (gX_F32v2){1.0f, 1.0f};
        s_savedCanvasOffset = (gX_F32v2){0.0f, 0.0f};
        s_viewZoom = 1.0f;
        s_viewPan = (gX_F32v2){0.0f, 0.0f};

        // zoom keeps the buffer point under the cursor fixed with rotation
        canvas.canvasOffset = (gX_F32v2){17.0f, -9.0f};
        canvas.canvasScale = (gX_F32v2){1.0f, 1.0f};
        canvas.canvasAngle = 25.0f;
        gX_F32v2 cursor = {91.0f, 47.0f};
        gX_F32 anchorX = 0.0f, anchorY = 0.0f;
        if (!tools_canvas_local(&canvas, cursor.x, cursor.y, &anchorX, &anchorY)) {
            errors++;
        }
        gX_F32 panX = 0.0f, panY = 0.0f;
        if (!tools_view_pan_for_scale(&canvas, cursor.x, cursor.y,
                anchorX, anchorY, 0.0f, 0.0f, 2.0f, 2.0f, &panX, &panY)
            || !isfinite(panX) || !isfinite(panY)) {
            errors++;
        } else {
            canvas.canvasOffset = (gX_F32v2){panX, panY};
            canvas.canvasScale = (gX_F32v2){2.0f, 2.0f};
            gX_F32 checkX = 0.0f, checkY = 0.0f;
            if (!tools_canvas_local(&canvas, cursor.x, cursor.y, &checkX, &checkY)
                || !isfinite(checkX) || !isfinite(checkY)
                || fabsf(checkX - anchorX) > 0.05f
                || fabsf(checkY - anchorY) > 0.05f) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR TRANSFORM FAIL: zoom anchor moved %.3f,%.3f -> %.3f,%.3f",
                    anchorX, anchorY, checkX, checkY);
                errors++;
            }
        }
        // zoom anchor with a non-zero base canvas offset preserves the point
        canvas.canvasOffset = (gX_F32v2){17.0f, -9.0f};
        canvas.canvasScale = (gX_F32v2){1.0f, 1.0f};
        canvas.canvasAngle = 25.0f;
        gX_F32 baseAnchorX = 0.0f, baseAnchorY = 0.0f;
        if (!tools_canvas_local(&canvas, cursor.x, cursor.y,
                &baseAnchorX, &baseAnchorY)) {
            errors++;
        }
        gX_F32 basePanX = 0.0f, basePanY = 0.0f;
        if (!tools_view_pan_for_scale(&canvas, cursor.x, cursor.y,
                baseAnchorX, baseAnchorY, 17.0f, -9.0f,
                2.0f, 2.0f, &basePanX, &basePanY)
            || !isfinite(basePanX) || !isfinite(basePanY)) {
            errors++;
        } else {
            canvas.canvasOffset = (gX_F32v2){17.0f + basePanX,
                -9.0f + basePanY};
            canvas.canvasScale = (gX_F32v2){2.0f, 2.0f};
            gX_F32 checkX = 0.0f, checkY = 0.0f;
            if (!tools_canvas_local(&canvas, cursor.x, cursor.y, &checkX, &checkY)
                || !isfinite(checkX) || !isfinite(checkY)
                || fabsf(checkX - baseAnchorX) > 0.05f
                || fabsf(checkY - baseAnchorY) > 0.05f) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR TRANSFORM FAIL: base-offset zoom anchor moved %.3f,%.3f -> %.3f,%.3f",
                    baseAnchorX, baseAnchorY, checkX, checkY);
                errors++;
            }
        }

        // element-local scale/rotation mapping drives pick, handles and deltas
        canvas.canvasOffset = (gX_F32v2){0.0f, 0.0f};
        canvas.canvasScale = (gX_F32v2){1.0f, 1.0f};
        canvas.canvasAngle = 0.0f;
        gX_I32 localSlot = gX_GUI_Canvas_Add_Element(&canvas);
        if (localSlot != 0) {
            errors++;
        } else {
            gX_GUI_Element *cel = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                &canvas.elements, 0);
            if (!cel) {
                errors++;
            } else {
                cel->rect = (gX_Rectangle){100.0f, 100.0f, 80.0f, 40.0f};
                cel->visible = 1;
                cel->params.scale = (gX_F32v2){2.0f, 0.5f};
                cel->params.angle = 0.0f;
                if (tools_hit_test(&canvas, 70.0f, 120.0f) != 0
                    || tools_hit_test(&canvas, 130.0f, 100.0f) != -1
                    || tools_hit_test(&canvas, 20.0f, 20.0f) != -1) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: scaled element hit mapping");
                    errors++;
                }
                gX_F32 hx2 = 0.0f, hy2 = 0.0f;
                if (!tools_buffer_to_screen(&canvas, 60.0f, 110.0f, &hx2, &hy2)
                    || tools_resize_handle(&canvas, cel, hx2, hy2) != 2) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: scaled element handle mapping");
                    errors++;
                }
                gX_F32 localDx = 0.0f, localDy = 0.0f;
                tools_element_delta_to_local(cel, 20.0f, 10.0f,
                    &localDx, &localDy);
                if (fabsf(localDx - 10.0f) > 0.01f
                    || fabsf(localDy - 20.0f) > 0.01f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: scaled resize delta %.2f,%.2f",
                        localDx, localDy);
                    errors++;
                }
                if (gX_GUI_Element_Add_Texture(cel) == 0) {
                    cel->params.scale = (gX_F32v2){1.0f, 1.0f};
                    cel->params.angle = 90.0f;
                    if (tools_hit_test(&canvas, 150.0f, 100.0f) != 0
                        || tools_hit_test(&canvas, 105.0f, 120.0f) != -1) {
                        gX_TraceLog(gX_LOG_INFO,
                            "EDITOR TRANSFORM FAIL: rotated element hit mapping");
                        errors++;
                    }
                    if (!tools_buffer_to_screen(&canvas, 160.0f, 80.0f,
                            &hx2, &hy2)
                        || tools_resize_handle(&canvas, cel, hx2, hy2) != 2) {
                        gX_TraceLog(gX_LOG_INFO,
                            "EDITOR TRANSFORM FAIL: rotated element handle mapping");
                        errors++;
                    }
                } else {
                    errors++;
                }
            }
            gX_GUI_Canvas_Remove_Element(&canvas, 0);
        }

        // unbuffered canvases use identity mapping; degenerate buffers reject
        canvas.buffer.loadingState.loaded = false;
        canvas.canvasOffset = (gX_F32v2){12.0f, -7.0f};
        canvas.canvasScale = (gX_F32v2){1.5f, 0.75f};
        canvas.canvasAngle = 25.0f;
        gX_F32 ux = 0.0f, uy = 0.0f;
        gX_Rectangle expectedId = gX_GUI_GameToScreen(
            (gX_Rectangle){60.0f, 30.0f, 0.0f, 0.0f});
        if (!tools_buffer_to_screen(&canvas, 60.0f, 30.0f, &ux, &uy)
            || fabsf(ux - expectedId.x) > 0.02f
            || fabsf(uy - expectedId.y) > 0.02f) {
            gX_TraceLog(gX_LOG_INFO, "EDITOR TRANSFORM FAIL: unbuffered screen");
            errors++;
        }
        gX_F32 ulx = 0.0f, uly = 0.0f;
        if (!tools_canvas_local(&canvas, 77.0f, 44.0f, &ulx, &uly)
            || fabsf(ulx - 77.0f) > 0.02f || fabsf(uly - 44.0f) > 0.02f) {
            gX_TraceLog(gX_LOG_INFO, "EDITOR TRANSFORM FAIL: unbuffered inverse");
            errors++;
        }
        canvas.buffer.loadingState.loaded = true;
        canvas.buffer.width = 0;
        canvas.buffer.height = 0;
        canvas.canvasOffset = (gX_F32v2){0.0f, 0.0f};
        canvas.canvasScale = (gX_F32v2){1.0f, 1.0f};
        canvas.canvasAngle = 0.0f;
        if (tools_canvas_local(&canvas, 10.0f, 20.0f, &ulx, &uly)
            || tools_buffer_to_screen(&canvas, 10.0f, 20.0f, &ux, &uy)) {
            gX_TraceLog(gX_LOG_INFO, "EDITOR TRANSFORM FAIL: degenerate buffer accepted");
            errors++;
        }
        canvas.buffer.width = 200;
        canvas.buffer.height = 100;

        //[ai: idea=GX-I300, reason="resize snapping anchors the dragged edge, not the start size"]
        s_snapOn = 1;
        {
            gX_Rectangle rightSnapped = tools_resize_rect(rect, 7, 5.0f, 0.0f);
            gX_Rectangle cornerSnapped = tools_resize_rect(rect, 3, 5.0f, 3.0f);
            if (fabsf(rightSnapped.width - 84.0f) > 0.02f
                || fabsf(rightSnapped.x - 60.0f) > 0.02f
                || fabsf(cornerSnapped.width - 84.0f) > 0.02f
                || fabsf(cornerSnapped.y - 32.0f) > 0.02f
                || fabsf(cornerSnapped.height - 38.0f) > 0.02f) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR TRANSFORM FAIL: edge snap right=%.1f corner=%.1f,%.1f,%.1f",
                    rightSnapped.width, cornerSnapped.y,
                    cornerSnapped.width, cornerSnapped.height);
                errors++;
            }
        }
        // all eight resize handles obey their edge masks
        s_snapOn = 0;
        gX_Rectangle expectedRects[8] = {
            {70.0f, 42.0f, 70.0f, 28.0f},
            {60.0f, 42.0f, 90.0f, 28.0f},
            {70.0f, 30.0f, 70.0f, 52.0f},
            {60.0f, 30.0f, 90.0f, 52.0f},
            {70.0f, 30.0f, 70.0f, 40.0f},
            {60.0f, 30.0f, 90.0f, 40.0f},
            {60.0f, 42.0f, 80.0f, 28.0f},
            {60.0f, 30.0f, 80.0f, 52.0f}
        };
        for (gX_I32 hi = 0; hi < 8; hi++) {
            gX_Rectangle got = tools_resize_rect(rect, hi + 2, 10.0f, 12.0f);
            gX_Rectangle want = expectedRects[hi];
            if (fabsf(got.x - want.x) > 0.02f || fabsf(got.y - want.y) > 0.02f
                || fabsf(got.width - want.width) > 0.02f
                || fabsf(got.height - want.height) > 0.02f) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR TRANSFORM FAIL: resize mask %d got=%.0f,%.0f,%.0f,%.0f",
                    hi + 2, got.x, got.y, got.width, got.height);
                errors++;
            }
        }
        // left/top clamps keep the opposite edge anchored and untouched dims stable
        {
            gX_Rectangle got = tools_resize_rect(rect, 6, 200.0f, 5.0f);
            if (fabsf(got.x - 132.0f) > 0.02f || fabsf(got.width - 8.0f) > 0.02f
                || fabsf(got.y - 30.0f) > 0.02f || fabsf(got.height - 40.0f) > 0.02f) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR TRANSFORM FAIL: left resize clamp %.0f,%.0f,%.0f,%.0f",
                    got.x, got.y, got.width, got.height);
                errors++;
            }
            got = tools_resize_rect(rect, 8, 7.0f, 200.0f);
            if (fabsf(got.y - 62.0f) > 0.02f || fabsf(got.height - 8.0f) > 0.02f
                || fabsf(got.x - 60.0f) > 0.02f || fabsf(got.width - 80.0f) > 0.02f) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR TRANSFORM FAIL: top resize clamp %.0f,%.0f,%.0f,%.0f",
                    got.x, got.y, got.width, got.height);
                errors++;
            }
            got = tools_resize_rect(rect, 2, 200.0f, 200.0f);
            if (fabsf(got.x - 132.0f) > 0.02f || fabsf(got.y - 62.0f) > 0.02f
                || fabsf(got.width - 8.0f) > 0.02f || fabsf(got.height - 8.0f) > 0.02f) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR TRANSFORM FAIL: corner resize clamp %.0f,%.0f,%.0f,%.0f",
                    got.x, got.y, got.width, got.height);
                errors++;
            }
            got = tools_resize_rect(rect, 7, -200.0f, 0.0f);
            if (fabsf(got.x - 60.0f) > 0.02f || fabsf(got.width - 8.0f) > 0.02f) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR TRANSFORM FAIL: right resize clamp %.0f,%.0f,%.0f,%.0f",
                    got.x, got.y, got.width, got.height);
                errors++;
            }
            got = tools_resize_rect(rect, 9, 0.0f, -200.0f);
            if (fabsf(got.y - 30.0f) > 0.02f || fabsf(got.height - 8.0f) > 0.02f) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR TRANSFORM FAIL: bottom resize clamp %.0f,%.0f,%.0f,%.0f",
                    got.x, got.y, got.width, got.height);
                errors++;
            }
        }

        // displayed center picks and all eight handles resize through the transform
        s_targetCanvas = 0;
        s_dragMode = 0;
        s_dragSel = -1;
        s_pressCaptured = 0;
        s_dragUndoPushed = 0;
        s_canvasUnlocked = 1;
        s_canvasArmed = 1;
        s_guiDirty = 0;
        canvas.canvasOffset = (gX_F32v2){12.0f, -7.0f};
        canvas.canvasScale = (gX_F32v2){1.5f, 1.5f};
        canvas.canvasAngle = 30.0f;
        gX_I32 slot = gX_GUI_Canvas_Add_Element(&canvas);
        if (slot != 0) {
            errors++;
        } else {
            gX_GUI_Element *el = &((gX_GUI_Element *)canvas.elements.data)[0];
            el->rect = rect;
            el->visible = 1;
            el->generation = 1;
            tools_selection_set(&canvas, 0);
            for (gX_I32 hi = 0; hi < 8; hi++) {
                gX_F32 pressX = handleX[hi], pressY = handleY[hi];
                el->rect = rect;
                tools_selection_set(&canvas, 0);
                tools_history_clear();
                s_dragMode = 0;
                s_dragSel = -1;
                s_pressCaptured = 0;
                s_canvasArmed = 1;
                s_dragUndoPushed = 0;
                s_guiDirty = 0;
                gX_F32v2 game;
                gX_GUI_Canvas_ToScreenPoint(&canvas,
                    (gX_F32v2){pressX, pressY}, &game);
                input.mouse.coord = game;
                input.mouse.leftButton.PRESSED = 1;
                input.mouse.leftButton.DOWN = 1;
                input.mouse.leftButton.RELEASED = 0;
                input.mouse.leftButton.UP = 0;
                tools_canvas_drag(&canvas);
                if (s_dragMode != hi + 2 || s_dragSel != 0 || s_pressCaptured) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: handle press %d mode=%d sel=%d",
                        hi + 2, s_dragMode, s_dragSel);
                    errors++;
                }
                gX_F32v2 movedGame;
                gX_GUI_Canvas_ToScreenPoint(&canvas,
                    (gX_F32v2){pressX + 10.0f, pressY + 12.0f}, &movedGame);
                input.mouse.coord = movedGame;
                input.mouse.leftButton.PRESSED = 0;
                input.mouse.leftButton.DOWN = 1;
                tools_canvas_drag(&canvas);
                gX_Rectangle want = expectedRects[hi];
                if (fabsf(el->rect.x - want.x) > 0.05f
                    || fabsf(el->rect.y - want.y) > 0.05f
                    || fabsf(el->rect.width - want.width) > 0.05f
                    || fabsf(el->rect.height - want.height) > 0.05f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: handle drag %d got=%.2f,%.2f,%.2f,%.2f",
                        hi + 2, el->rect.x, el->rect.y,
                        el->rect.width, el->rect.height);
                    errors++;
                }
                input.mouse.leftButton.DOWN = 0;
                input.mouse.leftButton.UP = 1;
                input.mouse.leftButton.RELEASED = 1;
                tools_canvas_drag(&canvas);
                if (s_dragMode != 0 || s_pressCaptured) errors++;
            }
            // rotated displayed-center drag regression
            el->rect = rect;
            tools_selection_set(&canvas, 0);
            tools_history_clear();
            s_dragMode = 0;
            s_dragSel = -1;
            s_pressCaptured = 0;
            s_canvasArmed = 1;
            s_dragUndoPushed = 0;
            s_dragMoved = 0;
            s_guiDirty = 0;
            {
                gX_F32v2 centerGame, movedGame;
                gX_GUI_Canvas_ToScreenPoint(&canvas,
                    (gX_F32v2){100.0f, 50.0f}, &centerGame);
                input.mouse.coord = centerGame;
                input.mouse.leftButton.PRESSED = 1;
                input.mouse.leftButton.DOWN = 1;
                input.mouse.leftButton.RELEASED = 0;
                input.mouse.leftButton.UP = 0;
                tools_canvas_drag(&canvas);
                if (s_dragMode != 1 || s_dragSel != 0 || s_pressCaptured) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: center press mode=%d sel=%d",
                        s_dragMode, s_dragSel);
                    errors++;
                }
                gX_GUI_Canvas_ToScreenPoint(&canvas,
                    (gX_F32v2){110.0f, 62.0f}, &movedGame);
                input.mouse.coord = movedGame;
                input.mouse.leftButton.PRESSED = 0;
                input.mouse.leftButton.DOWN = 1;
                tools_canvas_drag(&canvas);
                if (fabsf(el->rect.x - 70.0f) > 0.05f
                    || fabsf(el->rect.y - 42.0f) > 0.05f
                    || fabsf(el->rect.width - 80.0f) > 0.05f
                    || fabsf(el->rect.height - 40.0f) > 0.05f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: center drag got=%.2f,%.2f,%.2f,%.2f",
                        el->rect.x, el->rect.y, el->rect.width, el->rect.height);
                    errors++;
                }
                input.mouse.leftButton.DOWN = 0;
                input.mouse.leftButton.UP = 1;
                input.mouse.leftButton.RELEASED = 1;
                tools_canvas_drag(&canvas);
            }
            // 0.5x displayed handle square remains hittable on its outer pixel
            el->rect = rect;
            tools_selection_set(&canvas, 0);
            tools_history_clear();
            canvas.canvasOffset = (gX_F32v2){12.0f, -7.0f};
            canvas.canvasScale = (gX_F32v2){0.5f, 0.5f};
            canvas.canvasAngle = 0.0f;
            {
                gX_F32 hx = 0.0f, hy = 0.0f;
                tools_buffer_to_screen(&canvas, 60.0f, 50.0f, &hx, &hy);
                input.mouse.coord = (gX_F32v2){hx + 4.0f, hy};
                input.mouse.leftButton.PRESSED = 1;
                input.mouse.leftButton.DOWN = 1;
                input.mouse.leftButton.RELEASED = 0;
                input.mouse.leftButton.UP = 0;
                s_dragMode = 0;
                s_dragSel = -1;
                s_pressCaptured = 0;
                s_canvasArmed = 1;
                s_dragUndoPushed = 0;
                s_dragMoved = 0;
                tools_canvas_drag(&canvas);
                if (s_dragMode != 6 || s_dragSel != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: 0.5x outer handle pixel mode=%d",
                        s_dragMode);
                    errors++;
                }
                input.mouse.leftButton.DOWN = 0;
                input.mouse.leftButton.UP = 1;
                input.mouse.leftButton.RELEASED = 1;
                tools_canvas_drag(&canvas);
            }
            // a click on an off-grid element must not snap or clear redo
            tools_history_clear();
            canvas.canvasOffset = (gX_F32v2){12.0f, -7.0f};
            canvas.canvasScale = (gX_F32v2){1.5f, 1.5f};
            canvas.canvasAngle = 30.0f;
            el->rect = (gX_Rectangle){61.0f, 30.0f, 80.0f, 40.0f};
            el->visible = 1;
            tools_selection_set(&canvas, 0);
            tools_undo_push(&canvas);
            el->rect.x = 100.0f;
            tools_undo_pop(&canvas);
            el = &((gX_GUI_Element *)canvas.elements.data)[0];
            tools_selection_set(&canvas, 0);
            s_snapOn = 1;
            s_dragMode = 0;
            s_dragSel = -1;
            s_pressCaptured = 0;
            s_canvasArmed = 1;
            s_dragUndoPushed = 0;
            s_dragMoved = 0;
            s_guiDirty = 0;
            if (s_redoCount != 1 || fabsf(el->rect.x - 61.0f) > 0.02f) {
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR TRANSFORM FAIL: redo fixture count=%d x=%.2f",
                    s_redoCount, el->rect.x);
                errors++;
            }
            {
                gX_F32v2 pressGame;
                gX_GUI_Canvas_ToScreenPoint(&canvas,
                    (gX_F32v2){101.0f, 50.0f}, &pressGame);
                input.mouse.coord = pressGame;
                input.mouse.leftButton.PRESSED = 1;
                input.mouse.leftButton.DOWN = 1;
                input.mouse.leftButton.RELEASED = 0;
                input.mouse.leftButton.UP = 0;
                tools_canvas_drag(&canvas);
                input.mouse.leftButton.PRESSED = 0;
                tools_canvas_drag(&canvas);
                if (fabsf(el->rect.x - 61.0f) > 0.02f
                    || s_redoCount != 1 || s_dragUndoPushed) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: click snapped x=%.2f redo=%d pushed=%d",
                        el->rect.x, s_redoCount, s_dragUndoPushed);
                    errors++;
                }
                gX_F32v2 movedGame;
                gX_GUI_Canvas_ToScreenPoint(&canvas,
                    (gX_F32v2){111.0f, 50.0f}, &movedGame);
                input.mouse.coord = movedGame;
                tools_canvas_drag(&canvas);
                if (s_redoCount != 0 || !s_dragUndoPushed
                    || fabsf(el->rect.x - 72.0f) > 0.02f) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: snapped drag x=%.2f redo=%d pushed=%d",
                        el->rect.x, s_redoCount, s_dragUndoPushed);
                    errors++;
                }
                input.mouse.leftButton.DOWN = 0;
                input.mouse.leftButton.UP = 1;
                input.mouse.leftButton.RELEASED = 1;
                tools_canvas_drag(&canvas);
            }
            //[ai: idea=GX-I300, reason="the release frame still applies its final pointer delta"]
            s_snapOn = 0;
            canvas.canvasOffset = (gX_F32v2){0.0f, 0.0f};
            canvas.canvasScale = (gX_F32v2){1.0f, 1.0f};
            canvas.canvasAngle = 0.0f;
            gX_GUI_Element *relEl = &((gX_GUI_Element *)canvas.elements.data)[0];
            relEl->rect = (gX_Rectangle){40.0f, 20.0f, 80.0f, 40.0f};
            relEl->params.scale = (gX_F32v2){1.0f, 1.0f};
            relEl->params.angle = 0.0f;
            relEl->visible = 1;
            tools_selection_set(&canvas, 0);
            s_canvasUnlocked = 1;
            s_canvasArmed = 1;
            s_dragMode = 0;
            s_dragSel = -1;
            s_pressCaptured = 0;
            s_dragUndoPushed = 0;
            s_dragMoved = 0;
            s_guiDirty = 0;
            {
                gX_F32v2 game;
                gX_GUI_Canvas_ToScreenPoint(&canvas,
                    (gX_F32v2){50.0f, 25.0f}, &game);
                input.mouse.coord = game;
                input.mouse.leftButton.PRESSED = 1;
                input.mouse.leftButton.DOWN = 1;
                input.mouse.leftButton.RELEASED = 0;
                input.mouse.leftButton.UP = 0;
                tools_canvas_drag(&canvas);
                input.mouse.leftButton.PRESSED = 0;
                gX_GUI_Canvas_ToScreenPoint(&canvas,
                    (gX_F32v2){60.0f, 35.0f}, &game);
                input.mouse.coord = game;
                tools_canvas_drag(&canvas);
                input.mouse.leftButton.DOWN = 0;
                input.mouse.leftButton.UP = 1;
                input.mouse.leftButton.RELEASED = 1;
                gX_GUI_Canvas_ToScreenPoint(&canvas,
                    (gX_F32v2){70.0f, 45.0f}, &game);
                input.mouse.coord = game;
                tools_canvas_drag(&canvas);
                if (fabsf(relEl->rect.x - 60.0f) > 0.02f
                    || fabsf(relEl->rect.y - 40.0f) > 0.02f
                    || s_dragMode != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "EDITOR TRANSFORM FAIL: release endpoint x=%.1f y=%.1f mode=%d",
                        relEl->rect.x, relEl->rect.y, s_dragMode);
                    errors++;
                }
            }
            tools_history_clear();
        }
        tools_history_clear();
    }

    maindata.screenWidth = savedScreenW;
    maindata.screenHeight = savedScreenH;
    gui.viewportBox = savedViewport;
    s_targetCanvas = savedTarget;
    s_selection = savedSelection;
    s_dragMode = savedDragMode;
    s_dragSel = savedDragSel;
    s_dragStartMouse = savedDragStartMouse;
    s_dragStartRect = savedDragStartRect;
    s_dragMoved = savedDragMoved;
    s_canvasArmed = savedArmed;
    s_pressCaptured = savedPress;
    s_canvasUnlocked = savedUnlocked;
    s_snapOn = savedSnap;
    s_gridOn = savedGridOn;
    s_overlayOn = savedOverlayOn;
    s_guiDirty = savedDirty;
    s_dragUndoPushed = savedUndoPushed;
    s_viewSaved = savedViewSaved;
    s_viewCanvasGeneration = savedViewGeneration;
    s_savedCanvasScale = savedSavedScale;
    s_savedCanvasOffset = savedSavedOffset;
    s_viewZoom = savedZoom;
    s_viewPan = savedPan;
    s_panOwned = savedPanOwned;
    s_panMoved = savedPanMoved;
    input.mouse.coord = savedMouse;
    input.mouse.leftButton.DOWN = savedDown;
    input.mouse.leftButton.PRESSED = savedPressed;
    input.mouse.leftButton.RELEASED = savedReleased;
    input.mouse.leftButton.UP = savedUp;
    if (loaded) {
        canvas.buffer.loadingState.loaded = false;
        gX_GUI_Canvas_Unload(&canvas);
    }
    tools_history_clear();
    memcpy(s_undo, savedUndo, sizeof(s_undo));
    memcpy(s_redo, savedRedo, sizeof(s_redo));
    s_undoHead = savedUndoHead;
    s_undoCount = savedUndoCount;
    s_redoHead = savedRedoHead;
    s_redoCount = savedRedoCount;
    s_propertyEditGesture = savedPropertyGesture;
    ImGui::DestroyContext(testContext);
    ImGui::SetCurrentContext(previousContext);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR TRANSFORM ALIGNMENT tests: all passed");
    return errors;
}

//[ai: idea=GX-I348, reason="headless witness for editor gesture, solo, view and save authority across canvas replacement"]
static gX_I0 tools_test_seed_canvas(gX_GUI_Canvas *canvas, const gX_I8 *prefix,
    gX_I32 count, gX_F32 ox, gX_F32 oy, gX_F32 sx, gX_F32 sy) {
    if (!canvas) return;
    gX_GUI_Canvas_Clear(canvas);
    for (gX_I32 i = 0; i < count; i++) {
        gX_I8 name[64];
        snprintf((char *)name, sizeof(name), "%s%i",
            (const char *)prefix, i);
        tools_test_add_named(canvas, name, 10.0f + (gX_F32)i * 40.0f);
        if (canvas->elements.meta && (gX_U32)i < canvas->elements.amount)
            canvas->elements.meta[i].DRAW = true;
    }
    canvas->canvasOffset = (gX_F32v2){ox, oy};
    canvas->canvasScale = (gX_F32v2){sx, sy};
    canvas->canvasAngle = 0.0f;
}

static gX_I0 tools_test_prepare_document(gX_GUI_Canvas *canvas,
    const gX_I8 *path, gX_F32 ox, gX_F32 oy, gX_F32 sx, gX_F32 sy) {
    if (!canvas) return;
    tools_test_seed_canvas(canvas, (const gX_I8 *)"doc", 2, ox, oy, sx, sy);
    s_viewSaved = 1;
    s_viewCanvasGeneration = canvas->buildGeneration;
    s_savedCanvasOffset = canvas->canvasOffset;
    s_savedCanvasScale = canvas->canvasScale;
    s_viewZoom = 1.0f;
    s_viewPan = (gX_F32v2){0.0f, 0.0f};
    s_guiDirty = 0;
    s_markupPath[0] = '\0';
    s_savePath[0] = '\0';
    tools_string_copy(s_markupPath, sizeof(s_markupPath), path);
    tools_string_copy(s_savePath, sizeof(s_savePath), path);
    tools_selection_set(canvas, 0);
    tools_history_clear();
    s_soloOn = 1;
    tools_solo_apply(canvas);
    tools_undo_push(canvas);
}

static gX_I1 tools_test_file_is(const gX_I8 *path, const gX_I8 *expected) {
    FILE *f = fopen((const char *)path, "rb");
    if (!f) return 0;
    gX_I8 buffer[1024];
    size_t n = fread(buffer, 1, sizeof(buffer) - 1, f);
    fclose(f);
    buffer[n] = '\0';
    return strcmp((const char *)buffer, (const char *)expected) == 0 ? 1 : 0;
}

extern "C" gX_I0 gX_GUI_Test_RefreshPass(gX_I0);
extern "C" gX_I1 gX_Tools_Editor_Open(gX_I32 canvasIndex, const gX_I8 *markupPath, gX_I1 authoredAttachment);
extern "C" gX_I0 gX_GUI_Markup_TestSaveTemplateState(gX_I8 *path, gX_U32 capacity,
    gX_I64 *mtime, gX_U32 *counter, gX_U32 *registryPresent);
extern "C" gX_I0 gX_GUI_Markup_TestRestoreTemplateState(const gX_I8 *path,
    gX_I64 mtime, gX_U32 counter, gX_U32 registryPresent);
extern "C" gX_I0 gX_Tools_NotifyMarkupBuild(gX_I32 canvasIndex, gX_I32 templateID,
    gX_U32 currentGeneration, gX_I1 success);
extern "C" gX_I0 gX_Tools_Test_ScheduleDeferredEditorOpen(const gX_I8 *path);
extern "C" gX_I1 gX_Tools_Test_DeferredEditorOpenPending(gX_I0);
extern "C" gX_I0 gX_Tools_Editor_DeferredOpen(gX_I0);
extern "C" gX_I0 gX_Tools_Editor_Draw(gX_I0);
extern "C" gX_I1 gX_Tools_ImGui_TestWindowSubmitted(const gX_I8 *needle);

extern "C" gX_I32 gX_Tools_Editor_TestReloadCapture(gX_I0) {
    ImGuiContext *previousContext = ImGui::GetCurrentContext();
    ImGuiContext *testContext = ImGui::CreateContext();
    if (!testContext) return 1;
    ImGui::SetCurrentContext(testContext);
    ImGui::GetIO().IniFilename = NULL;
    ImGui::GetIO().LogFilename = NULL;

    gX_I32 errors = 0;
    gX_I32 savedTarget = s_targetCanvas;
    gX_Tools_Editor_Handle savedSelection = s_selection;
    gX_I32 savedPendingSelect = s_pendingSelect;
    gX_I32 savedDragMode = s_dragMode;
    gX_I32 savedDragSel = s_dragSel;
    gX_F32v2 savedDragStartMouse = s_dragStartMouse;
    gX_Rectangle savedDragStartRect = s_dragStartRect;
    gX_I1 savedDragMoved = s_dragMoved;
    gX_I1 savedDragUndoPushed = s_dragUndoPushed;
    gX_I1 savedArmed = s_canvasArmed;
    gX_I1 savedPress = s_pressCaptured;
    gX_I1 savedUnlocked = s_canvasUnlocked;
    gX_I1 savedDirty = s_guiDirty;
    gX_I1 savedOpened = s_editorOpened;
    gX_I1 savedViewSaved = s_viewSaved;
    gX_U32 savedViewGeneration = s_viewCanvasGeneration;
    gX_F32v2 savedSavedOffset = s_savedCanvasOffset;
    gX_F32v2 savedSavedScale = s_savedCanvasScale;
    gX_F32 savedZoom = s_viewZoom;
    gX_F32v2 savedPan = s_viewPan;
    gX_I1 savedPanOwned = s_panOwned;
    gX_I1 savedPanMoved = s_panMoved;
    gX_I1 savedSoloOn = s_soloOn;
    gX_I1 *savedSoloStash = s_soloStash;
    gX_U32 savedSoloAmount = s_soloAmount;
    gX_I32 savedSoloSel = s_soloSel;
    gX_I32 savedSoloCanvas = s_soloCanvas;
    gX_U32 savedSoloCanvasGeneration = s_soloCanvasGeneration;
    gX_I32 savedReloadCanvas = s_reloadPendingCanvas;
    gX_U32 savedReloadGeneration = s_reloadBaseGeneration;
    gX_I1 savedReloadConfirmed = s_reloadConfirmed;
    gX_U32 savedReloadConfirmedGeneration = s_reloadConfirmedGeneration;
    gX_I1 savedDocumentAuthored = s_documentAuthored;
    gX_I1 savedReloadRequireSource = s_reloadRequireSource;
    gX_I8 savedReloadSourcePath[sizeof(s_reloadSourcePath)];
    memcpy(savedReloadSourcePath, s_reloadSourcePath, sizeof(savedReloadSourcePath));
    gX_I1 savedReloadSourceChecked = s_reloadSourceChecked;
    gX_I1 savedReloadSourceMatched = s_reloadSourceMatched;
    gX_U32 savedReloadSourceGeneration = s_reloadSourceGeneration;
    gX_I1 savedOpenDocumentPending = s_openDocumentPending;
    gX_I32 savedOpenDocumentExpectedTemplate = s_openDocumentExpectedTemplate;
    gX_U32 savedInitialBuildGeneration = s_initialBuildGeneration;
    gX_I32 savedInitialBuildCanvas = s_initialBuildCanvas;
    gX_I32 savedPendingAdd = s_pendingAdd;
    gX_I32 savedPendingRemove = s_pendingRemove;
    gX_I32 savedPendingUndo = s_pendingUndo;
    gX_I32 savedPendingRedo = s_pendingRedo;
    gX_I1 savedConfirmRemove = s_confirmRemove;
    ImGuiID savedPropertyGesture = s_propertyEditGesture;
    gX_I1 savedPaintedValid = s_paintedValid;
    gX_Tools_Editor_Handle savedPaintedHandle = s_paintedHandle;
    gX_Tools_EditorVisual savedPaintedVisual = s_paintedVisual;
    gX_I8 savedMarkupPath[sizeof(s_markupPath)];
    gX_I8 savedSavePath[sizeof(s_savePath)];
    gX_I8 savedPendingSave[sizeof(s_pendingSave)];
    gX_I8 savedSaveError[sizeof(s_saveError)];
    gX_I8 savedOverwriteDestination[sizeof(s_overwriteDestination)];
    memcpy(savedMarkupPath, s_markupPath, sizeof(savedMarkupPath));
    memcpy(savedSavePath, s_savePath, sizeof(savedSavePath));
    memcpy(savedPendingSave, s_pendingSave, sizeof(savedPendingSave));
    memcpy(savedSaveError, s_saveError, sizeof(savedSaveError));
    memcpy(savedOverwriteDestination, s_overwriteDestination,
        sizeof(savedOverwriteDestination));
    gX_U32 savedOverwriteEpoch = s_overwriteEpoch;
    gX_U32 savedDocumentEpoch = s_documentEpoch;
    gX_I1 savedConfirmOverwrite = s_confirmOverwrite;
    gX_I1 savedSaveErrorOpen = s_saveErrorOpen;
    gX_I1 savedGuiRefresh = gui.refresh;
    gX_U64 savedFrameCount = maindata.frameCount;
    gX_I32 savedMasterIndex = maindata.masterIndex;
    gX_I32 savedScreenW = maindata.screenWidth;
    gX_I32 savedScreenH = maindata.screenHeight;
    gX_Rectangle savedViewportBox = gui.viewportBox;
    gX_F32 savedRightInset = gui.viewportRightInset;
    gX_F32 savedLeftInset = gui.viewportLeftInset;
    gX_F32 savedTopInset = gui.viewportTopInset;
    gX_GUI_Canvas_Transition savedTransition = gui.transition;
    gX_I1 savedEdTourSeen = settings.edTourSeen;
    gX_I1 savedSnapOn = s_snapOn;
    gX_I1 savedGridOn = s_gridOn;
    gX_I1 savedOverlayOn = s_overlayOn;
    gX_I1 savedTreeTraced = s_treeTraced;
    gX_I1 savedHelpOpen = s_helpOpen;
    gX_I32 savedTourStep = s_tourStep;
    gX_I32 savedAddTypeIdx = s_addTypeIdx;
    gX_I1 savedHostOpen = gX_EditorHost_IsOpen();
    gX_I8 savedTreeFilter[sizeof(s_treeFilter)];
    memcpy(savedTreeFilter, s_treeFilter, sizeof(savedTreeFilter));
    gX_I8 savedTemplatePath[256] = {0};
    gX_I64 savedTemplateMtime = 0;
    gX_U32 savedTemplateCounter = 0;
    gX_U32 savedTemplatePresent = 0;
    gX_GUI_Markup_TestSaveTemplateState(savedTemplatePath,
        (gX_U32)sizeof(savedTemplatePath), &savedTemplateMtime,
        &savedTemplateCounter, &savedTemplatePresent);
    gX_Heap savedCanvases = gui.canvases;
    gX_I1 savedToastShow = gui.state.SHOW_MSG;
    gX_I8 savedToastMessage[sizeof(gui.state.toastMessage)];
    memcpy(savedToastMessage, gui.state.toastMessage, sizeof(savedToastMessage));
    gX_I1 savedRuntime = *gX_Tools_RuntimeEditorFlag();
    gX_F32v2 savedMouse = input.mouse.coord;
    gX_F32v2 savedMousePrev = input.mouse.coordPrev;
    gX_I1 savedLeftDown = input.mouse.leftButton.DOWN;
    gX_I1 savedLeftPressed = input.mouse.leftButton.PRESSED;
    gX_I1 savedLeftReleased = input.mouse.leftButton.RELEASED;
    gX_I1 savedLeftUp = input.mouse.leftButton.UP;
    gX_I1 savedMidDown = input.mouse.middleButton.DOWN;
    gX_I1 savedMidPressed = input.mouse.middleButton.PRESSED;
    gX_I1 savedMidReleased = input.mouse.middleButton.RELEASED;
    gX_I1 savedMidUp = input.mouse.middleButton.UP;
    gX_Tools_EditorSnap savedUndo[GX_TOOLS_UNDO_MAX];
    gX_Tools_EditorSnap savedRedo[GX_TOOLS_UNDO_MAX];
    memcpy(savedUndo, s_undo, sizeof(s_undo));
    memcpy(savedRedo, s_redo, sizeof(s_redo));
    gX_I32 savedUndoHead = s_undoHead, savedUndoCount = s_undoCount;
    gX_I32 savedRedoHead = s_redoHead, savedRedoCount = s_redoCount;
    s_soloStash = NULL;
    s_soloAmount = 0;
    s_soloSel = -2;
    s_soloCanvas = -1;
    s_soloCanvasGeneration = 0;
    s_guiDirty = 0;
    s_viewCanvasGeneration = 0;
    s_reloadPendingCanvas = -1;
    s_reloadBaseGeneration = 0;
    s_reloadConfirmed = 0;
    s_reloadConfirmedGeneration = 0;
    s_documentAuthored = 0;
    s_reloadRequireSource = 0;
    s_reloadSourcePath[0] = '\0';
    s_reloadSourceChecked = 0;
    s_reloadSourceMatched = 0;
    s_reloadSourceGeneration = 0;
    s_openDocumentPending = 0;
    s_openDocumentExpectedTemplate = -2;
    s_initialBuildGeneration = 0;
    s_initialBuildCanvas = -1;
    s_pendingAdd = -1;
    s_pendingRemove = -1;
    s_pendingUndo = 0;
    s_pendingRedo = 0;
    s_confirmRemove = 0;
    memset(s_undo, 0, sizeof(s_undo));
    memset(s_redo, 0, sizeof(s_redo));
    s_undoHead = 0;
    s_undoCount = 0;
    s_redoHead = 0;
    s_redoCount = 0;
    s_propertyEditGesture = 0;

    gX_I8 tempDoc[160];
    gX_I8 emptyDoc[160];
    snprintf((char *)tempDoc, sizeof(tempDoc),
        "/tmp/gx_test_%ld_editor_reload.json", (long)getpid());
    snprintf((char *)emptyDoc, sizeof(emptyDoc),
        "/tmp/gx_test_%ld_editor_reload_empty.json", (long)getpid());
    const gX_I8 *validDocText = (const gX_I8 *)
        "{\"name\":\"gx348-original\",\"description\":\"original\",\"css\":\"\",\"script\":\"\",\"templateID\":0,\"elements\":[{\"type\":\"rect\",\"name\":\"orig-seed\",\"class\":\"\",\"style\":\"\",\"gx\":1,\"gy\":1,\"gw\":1,\"gh\":1,\"color\":[40,50,60,255],\"visible\":true}]}";
    const gX_I8 *emptyDocText = (const gX_I8 *)
        "{\"name\":\"gx348-empty\",\"description\":\"empty\",\"css\":\"\",\"script\":\"\",\"templateID\":0,\"elements\":[]}";
    gX_I1 tempWritten = tools_test_write_text(tempDoc, validDocText)
        && tools_test_write_text(emptyDoc, emptyDocText);
    if (!tempWritten) errors++;

    maindata.screenWidth = 400;
    maindata.screenHeight = 300;
    maindata.frameCount = 100;
    gui.viewportBox = (gX_Rectangle){0.0f, 0.0f, 400.0f, 300.0f};
    *gX_Tools_RuntimeEditorFlag() = 1;
    gui.state.SHOW_MSG = 0;
    gui.state.toastMessage[0] = '\0';
    s_targetCanvas = 0;
    s_pendingSelect = -1;
    s_dragMode = 0;
    s_dragSel = -1;
    s_dragStartMouse = (gX_F32v2){0.0f, 0.0f};
    s_dragStartRect = (gX_Rectangle){0.0f, 0.0f, 0.0f, 0.0f};
    s_dragMoved = 0;
    s_dragUndoPushed = 0;
    s_pressCaptured = 0;
    s_canvasArmed = 0;
    s_canvasUnlocked = 1;
    s_editorOpened = 1;
    s_viewSaved = 0;
    s_viewZoom = 1.0f;
    s_viewPan = (gX_F32v2){0.0f, 0.0f};
    s_panOwned = 0;
    s_panMoved = 0;
    s_soloOn = 1;
    s_markupPath[0] = '\0';
    s_savePath[0] = '\0';
    s_pendingSave[0] = '\0';
    s_overwriteDestination[0] = '\0';
    s_overwriteEpoch = 0;
    s_documentEpoch = 0;
    s_saveError[0] = '\0';
    s_saveErrorOpen = 0;
    s_confirmOverwrite = 0;
    s_paintedValid = 0;

    gX_Heap_Zero(&gui.canvases);
    gX_Heap_SetBlockSize(&gui.canvases, (gX_U32)sizeof(gX_GUI_Canvas));
    gX_Heap_SetMax(&gui.canvases, 4);
    gX_Heap_SetAmount(&gui.canvases, 0);
    gX_I1 heapReady = gX_Heap_Init(&gui.canvases) == 0;
    gX_I1 setup = heapReady && gX_GUI_Add_Canvas() == 0 && tools_live_canvas(0);
    if (!setup) {
        gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: canvas fixture setup");
        errors++;
    }
    if (heapReady && gui.canvases.data) {
        gX_I1 heapReadyFlag = heapReady;
        (void)heapReadyFlag;
    }

    gX_GUI_Canvas *canvas = tools_live_canvas(0);
    if (setup && canvas) {
        canvas->buffer.width = 200;
        canvas->buffer.height = 100;
        canvas->buffer.loadingState.loaded = true;
        canvas->canvasBox = (gX_Rectangle){0.0f, 0.0f, 400.0f, 300.0f};
        canvas->canvasOffset = (gX_F32v2){12.0f, -7.0f};
        canvas->canvasScale = (gX_F32v2){1.5f, 0.75f};
        canvas->canvasAngle = 0.0f;
        if (!tools_test_add_named(canvas, (const gX_I8 *)"old0", 10.0f)
            || !tools_test_add_named(canvas, (const gX_I8 *)"old1", 50.0f)
            || !tools_test_add_named(canvas, (const gX_I8 *)"old2", 90.0f)) {
            errors++;
        }
        for (gX_U32 i = 0; i < canvas->elements.amount; i++)
            canvas->elements.meta[i].DRAW = (i == 0 || i == 2);
        tools_selection_set(canvas, 0);
        tools_solo_apply(canvas);
        if (!s_soloStash || s_soloCanvasGeneration != canvas->buildGeneration
            || canvas->elements.meta[0].DRAW != true
            || canvas->elements.meta[1].DRAW != false
            || canvas->elements.meta[2].DRAW != false) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: initial solo fixture");
            errors++;
        }
        s_viewSaved = 1;
        s_viewCanvasGeneration = canvas->buildGeneration;
        s_savedCanvasOffset = canvas->canvasOffset;
        s_savedCanvasScale = canvas->canvasScale;
        s_viewZoom = 1.0f;
        s_viewPan = (gX_F32v2){0.0f, 0.0f};
        tools_apply_view_transform(canvas);
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        input.mouse.coord = (gX_F32v2){100.0f, 100.0f};
        input.mouse.coordPrev = input.mouse.coord;
        input.mouse.middleButton.PRESSED = 1;
        input.mouse.middleButton.DOWN = 1;
        input.mouse.middleButton.RELEASED = 0;
        input.mouse.middleButton.UP = 0;
        tools_canvas_view(canvas);
        if (!s_panOwned) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: pan not acquired");
            errors++;
        }
        input.mouse.middleButton.PRESSED = 0;
        input.mouse.coordPrev = input.mouse.coord;
        input.mouse.coord = (gX_F32v2){110.0f, 115.0f};
        tools_canvas_view(canvas);
        if (fabsf(s_viewPan.x - 10.0f) > 0.02f
            || fabsf(s_viewPan.y - 15.0f) > 0.02f || !s_panMoved) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: initial pan missed");
            errors++;
        }
        tools_history_clear();
        tools_undo_push(canvas);
        strcpy((char *)s_markupPath, (const char *)tempDoc);
        strcpy((char *)s_savePath, (const char *)tempDoc);
        gui.state.SHOW_MSG = 0;
        gui.state.toastMessage[0] = '\0';

        tools_test_seed_canvas(canvas, (const gX_I8 *)"new", 3, 30.0f, 40.0f,
            0.5f, 2.0f);
        canvas->elements.meta[0].DRAW = false;
        canvas->elements.meta[1].DRAW = true;
        canvas->elements.meta[2].DRAW = true;
        gX_U32 oldGeneration = canvas->buildGeneration;
        (void)oldGeneration;
        gX_I1 replaced = tools_sync_target_canvas(canvas);
        if (!replaced || s_viewCanvasGeneration != canvas->buildGeneration
            || s_savedCanvasOffset.x != 30.0f || s_savedCanvasOffset.y != 40.0f
            || s_savedCanvasScale.x != 0.5f || s_savedCanvasScale.y != 2.0f
            || s_viewZoom != 1.0f || s_viewPan.x != 0.0f || s_viewPan.y != 0.0f
            || s_panOwned || s_panMoved || s_dragMode != 0 || s_dragSel != -1
            || s_pressCaptured || s_dragUndoPushed || s_dragMoved
            || s_canvasArmed || s_propertyEditGesture != 0 || s_paintedValid
            || s_pendingSelect != -1 || s_selection.canvasIndex != -1
            || s_undoCount != 0 || s_redoCount != 0 || s_soloStash
            || s_markupPath[0] || s_savePath[0]
            || !canvas->editLock
            || canvas->elements.meta[0].DRAW
            || !canvas->elements.meta[1].DRAW
            || !canvas->elements.meta[2].DRAW
            || gui.state.SHOW_MSG) {
            gX_TraceLog(gX_LOG_INFO,
                "RELOAD CAPTURE FAIL: replacement state wrong gen=%u pan=%d drag=%d save=%d edit=%d toast=%d",
                canvas->buildGeneration, (gX_I32)s_panOwned, s_dragMode,
                s_savePath[0] ? 1 : 0, (gX_I32)canvas->editLock,
                (gX_I32)gui.state.SHOW_MSG);
            errors++;
        }
        tools_apply_view_transform(canvas);
        if (canvas->canvasOffset.x != 30.0f || canvas->canvasOffset.y != 40.0f
            || canvas->canvasScale.x != 0.5f || canvas->canvasScale.y != 2.0f) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: replacement base overwritten");
            errors++;
        }
        input.mouse.coordPrev = input.mouse.coord;
        input.mouse.coord = (gX_F32v2){130.0f, 140.0f};
        tools_canvas_view(canvas);
        if (s_panOwned || s_viewPan.x != 0.0f || s_viewPan.y != 0.0f) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: held pan survived replacement");
            errors++;
        }
        input.mouse.middleButton.DOWN = 0;
        input.mouse.middleButton.RELEASED = 1;
        input.mouse.middleButton.UP = 1;
        tools_canvas_view(canvas);
        if (s_panOwned || s_viewPan.x != 0.0f || s_viewPan.y != 0.0f) {
            errors++;
        }
        input.mouse.middleButton.RELEASED = 0;
        input.mouse.middleButton.UP = 0;
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        input.mouse.coord = (gX_F32v2){100.0f, 100.0f};
        input.mouse.coordPrev = input.mouse.coord;
        input.mouse.middleButton.PRESSED = 1;
        input.mouse.middleButton.DOWN = 1;
        tools_canvas_view(canvas);
        if (!s_panOwned) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: fresh pan not acquired");
            errors++;
        }
        input.mouse.middleButton.PRESSED = 0;
        input.mouse.coordPrev = input.mouse.coord;
        input.mouse.coord = (gX_F32v2){106.0f, 112.0f};
        tools_canvas_view(canvas);
        if (fabsf(s_viewPan.x - 6.0f) > 0.02f
            || fabsf(s_viewPan.y - 12.0f) > 0.02f) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: fresh pan missed");
            errors++;
        }
        input.mouse.middleButton.DOWN = 0;
        input.mouse.middleButton.RELEASED = 1;
        input.mouse.middleButton.UP = 1;
        tools_canvas_view(canvas);
        input.mouse.middleButton.RELEASED = 0;
        input.mouse.middleButton.UP = 0;

        // shorter replacement slot count with active solo mask
        s_soloOn = 1;
        tools_selection_set(canvas, 1);
        tools_solo_apply(canvas);
        if (!s_soloStash) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: solo fixture missing");
            errors++;
        }
        gX_GUI_Canvas_Clear(canvas);
        if (!tools_test_add_named(canvas, (const gX_I8 *)"short0", 20.0f))
            errors++;
        canvas->elements.meta[0].DRAW = true;
        if (!tools_sync_target_canvas(canvas) || s_soloStash
            || !canvas->elements.meta[0].DRAW) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: short solo replacement leaked mask");
            errors++;
        }

        // property gesture key does not coalesce the replacement's first edit
        tools_test_seed_canvas(canvas, (const gX_I8 *)"prop", 2, 0.0f, 0.0f, 1.0f, 1.0f);
        tools_sync_target_canvas(canvas);
        s_propertyEditGesture = 777;
        tools_test_seed_canvas(canvas, (const gX_I8 *)"prop2", 2, 0.0f, 0.0f, 1.0f, 1.0f);
        tools_sync_target_canvas(canvas);
        if (s_propertyEditGesture != 0 || s_undoCount != 0) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: property gesture survived");
            errors++;
        }
        tools_property_begin_edit(canvas, 777);
        if (s_propertyEditGesture != 777 || s_undoCount != 1 || !s_guiDirty) {
            gX_TraceLog(gX_LOG_INFO,
                "RELOAD CAPTURE FAIL: replacement fresh property snapshot undo=%d dirty=%d",
                s_undoCount, (gX_I32)s_guiDirty);
            errors++;
        }
        tools_property_begin_edit(canvas, 777);
        if (s_undoCount != 1) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: same property gesture double snapshot");
            errors++;
        }
        s_guiDirty = 0;
        s_propertyEditGesture = 0;

        // valid authored fixture positive control + pre-sync generation guard
        tools_test_prepare_document(canvas, tempDoc, 2.0f, 3.0f, 1.0f, 1.0f);
        if (gX_Tools_Editor_SaveSnapshot() != 0
            || tools_test_file_is(tempDoc, validDocText)) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: valid same-document save control failed");
            errors++;
        }
        if (!tools_test_write_text(tempDoc, validDocText)) errors++;
        tools_test_prepare_document(canvas, tempDoc, 4.0f, 5.0f, 1.0f, 1.0f);
        s_confirmOverwrite = 0;
        tools_test_seed_canvas(canvas, (const gX_I8 *)"presync", 2,
            9.0f, 10.0f, 1.0f, 1.0f);
        gX_Tools_Editor_SaveRequest();
        if (gX_Tools_Editor_CanSave()
            || gX_Tools_Editor_SaveSnapshot() == 0
            || s_confirmOverwrite
            || !tools_test_file_is(tempDoc, validDocText)) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: pre-sync save authority leaked");
            errors++;
        }
        if (!tools_sync_target_canvas(canvas)
            || s_savePath[0] || s_markupPath[0]
            || gX_Tools_Editor_CanSave()
            || gX_Tools_Editor_SaveSnapshot() == 0
            || !tools_test_file_is(tempDoc, validDocText)) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: post-sync save authority leaked");
            errors++;
        }

        // actual move drag creates history/dirty; replacement resets both and reports displacement
        tools_test_prepare_document(canvas, tempDoc, 0.0f, 0.0f, 1.0f, 1.0f);
        canvas->buffer.width = 400;
        canvas->buffer.height = 300;
        canvas->canvasBox = (gX_Rectangle){0.0f, 0.0f, 400.0f, 300.0f};
        canvas->canvasOffset = (gX_F32v2){0.0f, 0.0f};
        canvas->canvasScale = (gX_F32v2){1.0f, 1.0f};
        canvas->canvasAngle = 0.0f;
        s_savedCanvasOffset = canvas->canvasOffset;
        s_savedCanvasScale = canvas->canvasScale;
        s_canvasUnlocked = 1;
        s_canvasArmed = 0;
        s_pressCaptured = 0;
        input.mouse.leftButton.PRESSED = 0;
        input.mouse.leftButton.DOWN = 0;
        input.mouse.leftButton.RELEASED = 0;
        input.mouse.leftButton.UP = 0;
        tools_history_clear();
        s_guiDirty = 0;
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_canvas_drag(canvas);
        gX_F32v2 dragPoint;
        gX_GUI_Canvas_ToScreenPoint(canvas, (gX_F32v2){30.0f, 30.0f}, &dragPoint);
        input.mouse.coord = dragPoint;
        input.mouse.coordPrev = dragPoint;
        input.mouse.leftButton.PRESSED = 1;
        input.mouse.leftButton.DOWN = 1;
        tools_canvas_drag(canvas);
        if (s_dragMode != 1 || s_dragSel != 0) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: fresh drag not acquired mode=%d", s_dragMode);
            errors++;
        }
        input.mouse.leftButton.PRESSED = 0;
        gX_F32v2 dragEndPoint;
        gX_GUI_Canvas_ToScreenPoint(canvas, (gX_F32v2){46.0f, 30.0f}, &dragEndPoint);
        input.mouse.coord = dragEndPoint;
        tools_canvas_drag(canvas);
        gX_GUI_Element *dragEl = tools_test_find_named(canvas, (const gX_I8 *)"doc0");
        if (!dragEl || dragEl->rect.x == 10.0f || !s_guiDirty
            || s_undoCount != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "RELOAD CAPTURE FAIL: fresh drag edit x=%.1f dirty=%d undo=%d",
                dragEl ? dragEl->rect.x : -1.0f, (gX_I32)s_guiDirty, s_undoCount);
            errors++;
        }
        input.mouse.leftButton.DOWN = 0;
        input.mouse.leftButton.UP = 1;
        input.mouse.leftButton.RELEASED = 1;
        tools_canvas_drag(canvas);
        input.mouse.leftButton.UP = 0;
        input.mouse.leftButton.RELEASED = 0;
        // real resize handle acquisition (top-left) before moving
        tools_selection_set(canvas, 0);
        gX_F32 hsx = 0.0f, hsy = 0.0f;
        gX_GUI_Element *handleEl = tools_test_find_named(canvas, (const gX_I8 *)"doc0");
        if (handleEl && tools_buffer_to_screen(canvas,
                handleEl->rect.x, handleEl->rect.y, &hsx, &hsy)) {
            gX_F32v2 resizeGame = gX_GUI_ScreenToGame(hsx, hsy);
            input.mouse.coord = resizeGame;
            input.mouse.coordPrev = resizeGame;
            input.mouse.leftButton.PRESSED = 1;
            input.mouse.leftButton.DOWN = 1;
            tools_canvas_drag(canvas);
            if (s_dragMode != 2 || s_dragSel != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: resize handle not acquired mode=%d",
                    s_dragMode);
                errors++;
            }
            input.mouse.leftButton.PRESSED = 0;
            input.mouse.leftButton.DOWN = 0;
            input.mouse.leftButton.UP = 1;
            input.mouse.leftButton.RELEASED = 1;
            tools_canvas_drag(canvas);
            input.mouse.leftButton.UP = 0;
            input.mouse.leftButton.RELEASED = 0;
        } else {
            errors++;
        }
        // dirty document displaced by replacement
        s_markupPath[0] = '\0';
        s_savePath[0] = '\0';
        tools_string_copy(s_markupPath, sizeof(s_markupPath), tempDoc);
        tools_string_copy(s_savePath, sizeof(s_savePath), tempDoc);
        s_pendingSave[0] = '\0';
        tools_string_copy(s_pendingSave, sizeof(s_pendingSave), (const gX_I8 *)"pending.json");
        s_pendingAdd = 1;
        s_pendingRemove = 0;
        s_pendingUndo = 1;
        s_pendingRedo = 1;
        s_confirmOverwrite = 1;
        tools_string_copy(s_overwriteDestination, sizeof(s_overwriteDestination), tempDoc);
        s_overwriteEpoch = s_documentEpoch;
        gui.state.SHOW_MSG = 0;
        gui.state.toastMessage[0] = '\0';
        if (!gX_Tools_Editor_CanSave()) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: CanSave rejected live doc");
            errors++;
        }
        tools_test_seed_canvas(canvas, (const gX_I8 *)"replace", 2, 7.0f, 8.0f, 1.0f, 1.0f);
        replaced = tools_sync_target_canvas(canvas);
        if (!replaced || s_guiDirty || s_undoCount != 0
            || s_markupPath[0] || s_savePath[0]
            || s_pendingSave[0] || s_pendingAdd != -1 || s_pendingRemove != -1
            || s_pendingUndo != 0 || s_pendingRedo != 0
            || s_confirmOverwrite || s_overwriteDestination[0]
            || s_overwriteEpoch != 0
            || !gui.state.SHOW_MSG
            || !strstr((const char *)gui.state.toastMessage, "discarded")) {
            gX_TraceLog(gX_LOG_INFO,
                "RELOAD CAPTURE FAIL: dirty displacement policy dirty=%d undo=%d save=%d toast=%d",
                (gX_I32)s_guiDirty, s_undoCount, s_savePath[0] ? 1 : 0,
                (gX_I32)gui.state.SHOW_MSG);
            errors++;
        }
        if (gX_Tools_Editor_SaveSnapshot() == 0
            || !tools_test_file_is(tempDoc, validDocText)) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: stale save mutated original file");
            errors++;
        }
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        input.mouse.leftButton.PRESSED = 0;
        input.mouse.leftButton.DOWN = 0;
        input.mouse.leftButton.RELEASED = 0;
        input.mouse.leftButton.UP = 0;
        tools_canvas_drag(canvas);
        input.mouse.coord = dragEndPoint;
        input.mouse.coordPrev = dragEndPoint;
        input.mouse.leftButton.PRESSED = 1;
        input.mouse.leftButton.DOWN = 1;
        tools_canvas_drag(canvas);
        if (s_dragMode != 1 || s_dragSel != 0) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: fresh drag after replacement missing");
            errors++;
        }
        gX_GUI_Element *replacement = tools_test_find_named(canvas, (const gX_I8 *)"replace0");
        gX_F32 startX = replacement ? replacement->rect.x : 0.0f;
        gX_F32v2 movePoint;
        gX_GUI_Canvas_ToScreenPoint(canvas, (gX_F32v2){startX + 30.0f, 30.0f}, &movePoint);
        input.mouse.leftButton.PRESSED = 0;
        input.mouse.coord = movePoint;
        tools_canvas_drag(canvas);
        replacement = tools_test_find_named(canvas, (const gX_I8 *)"replace0");
        if (!replacement || replacement->rect.x == startX || !s_guiDirty
            || s_undoCount != 1) {
            gX_TraceLog(gX_LOG_INFO,
                "RELOAD CAPTURE FAIL: fresh drag edit after replacement x=%.1f undo=%d",
                replacement ? replacement->rect.x : -1.0f, s_undoCount);
            errors++;
        }
        input.mouse.leftButton.DOWN = 0;
        input.mouse.leftButton.UP = 1;
        input.mouse.leftButton.RELEASED = 1;
        tools_canvas_drag(canvas);
        input.mouse.leftButton.UP = 0;
        input.mouse.leftButton.RELEASED = 0;
        tools_undo_pop(canvas);
        replacement = tools_test_find_named(canvas, (const gX_I8 *)"replace0");
        if (!replacement || replacement->rect.x != startX || s_dragMode != 0) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: fresh drag undo failed");
            errors++;
        }
        // drag acquired then canvas replaced while button held
        tools_test_prepare_document(canvas, tempDoc, 0.0f, 0.0f, 1.0f, 1.0f);
        s_canvasArmed = 0;
        s_pressCaptured = 0;
        s_dragMode = 0;
        s_dragSel = -1;
        input.mouse.leftButton.PRESSED = 0;
        input.mouse.leftButton.DOWN = 0;
        input.mouse.leftButton.RELEASED = 0;
        input.mouse.leftButton.UP = 0;
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_test_imgui_frame(NULL, 0.0f, 0.0f, 0.0f, 0.0f);
        tools_canvas_drag(canvas);
        gX_GUI_Canvas_ToScreenPoint(canvas, (gX_F32v2){30.0f, 30.0f}, &dragPoint);
        input.mouse.coord = dragPoint;
        input.mouse.coordPrev = dragPoint;
        input.mouse.leftButton.PRESSED = 1;
        input.mouse.leftButton.DOWN = 1;
        tools_canvas_drag(canvas);
        if (s_dragMode != 1) errors++;
        tools_test_seed_canvas(canvas, (const gX_I8 *)"dragrep", 2, 7.0f, 8.0f, 1.0f, 1.0f);
        if (!tools_sync_target_canvas(canvas)
            || s_dragMode != 0 || s_dragSel != -1 || s_pressCaptured
            || s_dragUndoPushed || s_dragMoved || s_canvasArmed
            || tools_selection_index(canvas) >= 0) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: stale drag survived replacement");
            errors++;
        }
        gX_GUI_Canvas_ToScreenPoint(canvas, (gX_F32v2){30.0f, 30.0f}, &dragPoint);
        input.mouse.coord = dragPoint;
        input.mouse.coordPrev = dragPoint;
        input.mouse.leftButton.PRESSED = 0;
        tools_canvas_drag(canvas);
        if (!s_pressCaptured || s_dragMode != 0) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: held drag state after replacement");
            errors++;
        }
        gX_GUI_Element *dragRep0 = tools_test_find_named(canvas, (const gX_I8 *)"dragrep0");
        if (!dragRep0 || dragRep0->rect.x != 10.0f) errors++;
        input.mouse.leftButton.DOWN = 0;
        input.mouse.leftButton.UP = 1;
        input.mouse.leftButton.RELEASED = 1;
        tools_canvas_drag(canvas);
        input.mouse.leftButton.UP = 0;
        input.mouse.leftButton.RELEASED = 0;
        if (s_pressCaptured || s_dragMode != 0 || !s_canvasArmed) errors++;

        // A -> NULL -> B and A -> NULL -> A same-generation authority isolation
        tools_test_prepare_document(canvas, tempDoc, 12.0f, 13.0f, 1.0f, 1.0f);
        tools_string_copy(s_pendingSave, sizeof(s_pendingSave), (const gX_I8 *)"pending2.json");
        s_pendingAdd = 0;
        s_pendingRemove = 1;
        s_pendingUndo = 1;
        s_pendingRedo = 1;
        s_confirmOverwrite = 1;
        tools_string_copy(s_overwriteDestination, sizeof(s_overwriteDestination), tempDoc);
        s_overwriteEpoch = s_documentEpoch;
        s_openDocumentPending = 1;
        tools_mark_dirty();
        if (gX_GUI_Remove_Canvas(0) != 0 || tools_live_canvas(0)) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: canvas remove failed");
            errors++;
        }
        if (!tools_sync_target_canvas(tools_live_canvas(0)) || s_viewSaved
            || s_markupPath[0] || s_savePath[0] || s_pendingSave[0]
            || s_pendingAdd != -1 || s_pendingRemove != -1
            || s_pendingUndo != 0 || s_pendingRedo != 0
            || s_confirmOverwrite || s_overwriteDestination[0]
            || s_overwriteEpoch != 0 || s_openDocumentPending
            || s_guiDirty || s_undoCount != 0 || s_soloStash
            || tools_retarget_canvas(0)
            || gX_Tools_Editor_CanSave()
            || gX_Tools_Editor_SaveSnapshot() == 0
            || !tools_test_file_is(tempDoc, validDocText)) {
            gX_TraceLog(gX_LOG_INFO,
                "RELOAD CAPTURE FAIL: missing canvas authority/state leak save=%d dirty=%d",
                s_savePath[0] ? 1 : 0, (gX_I32)s_guiDirty);
            errors++;
        }
        // deferred startup request cancels on explicit replacement/runtime reject
        gX_Tools_Test_ScheduleDeferredEditorOpen(tempDoc);
        if (!gX_Tools_Test_DeferredEditorOpenPending()) errors++;
        {
            gX_I1 savedRuntimeFlag = *gX_Tools_RuntimeEditorFlag();
            gX_I1 sessionBefore = gX_Tools_Session_Valid();
            *gX_Tools_RuntimeEditorFlag() = 0;
            gX_Tools_OpenEditor_Runtime();
            if (gX_Tools_Test_DeferredEditorOpenPending()
                || *gX_Tools_RuntimeEditorFlag()
                || (!sessionBefore && gX_Tools_Session_Valid())
                || strcmp((const char *)s_markupPath, (const char *)tempDoc) == 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: runtime reject kept deferred open/session pending=%d runtime=%d session=%d",
                    (gX_I32)gX_Tools_Test_DeferredEditorOpenPending(),
                    (gX_I32)*gX_Tools_RuntimeEditorFlag(),
                    (gX_I32)gX_Tools_Session_Valid());
                errors++;
            }
            *gX_Tools_RuntimeEditorFlag() = savedRuntimeFlag;
        }
        if (gX_GUI_Add_Canvas() != 0) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: recycled canvas add failed");
            errors++;
        }
        canvas = tools_live_canvas(0);
        if (!canvas) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: recycled canvas missing");
            errors++;
        } else {
            if (canvas->editLock) errors++;
            if (!tools_sync_target_canvas(canvas)
                || !canvas->editLock || !s_viewSaved
                || s_viewCanvasGeneration != canvas->buildGeneration
                || s_savePath[0] || s_markupPath[0]
                || gX_Tools_Editor_CanSave()
                || gX_Tools_Editor_SaveSnapshot() == 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: recycled canvas lock/authority wrong lock=%d save=%d",
                    (gX_I32)canvas->editLock, s_savePath[0] ? 1 : 0);
                errors++;
            }
            tools_test_prepare_document(canvas, tempDoc, 5.0f, 6.0f, 1.0f, 1.0f);
            gX_U32 sameGen = canvas->buildGeneration;
            if (!tools_sync_target_canvas(NULL) || s_viewSaved
                || s_savePath[0] || s_markupPath[0]
                || gX_Tools_Editor_CanSave()
                || gX_Tools_Editor_SaveSnapshot() == 0) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: same-gen missing target leaked authority");
                errors++;
            }
            if (!tools_sync_target_canvas(canvas)
                || canvas->buildGeneration != sameGen
                || !canvas->editLock || !s_viewSaved
                || s_savePath[0] || s_markupPath[0]
                || gX_Tools_Editor_CanSave()
                || gX_Tools_Editor_SaveSnapshot() == 0
                || !tools_test_file_is(tempDoc, validDocText)) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: missing reattach leaked authority");
                errors++;
            }
        }

        if (canvas) {
            // rejected reload must not bless a later replacement (1/2/5 frames)
            gX_I32 delays[3] = { 1, 2, 5 };
            for (gX_I32 di = 0; di < 3; di++) {
                tools_test_prepare_document(canvas, tempDoc, 20.0f, 21.0f, 1.0f, 1.0f);
                gX_U32 base = canvas->buildGeneration;
                tools_reload_target_canvas(canvas);
                if (s_reloadPendingCanvas != s_targetCanvas
                    || s_reloadBaseGeneration != base
                    || s_undoCount != 1 || !s_soloStash
                    || tools_selection_index(canvas) < 0
                    || canvas->refresh
                    || !gX_Tools_Editor_RefreshRequested(0) || !gui.refresh) {
                    gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: reload request state wrong");
                    errors++;
                }
                gX_Tools_Editor_NotifyCanvasRefresh(0, GX_GUI_TEMPLATE_MARKUP,
                    base, base, 0);
                gui.refresh = false;
                if (s_reloadPendingCanvas != -1 || s_reloadConfirmed
                    || s_undoCount != 1 || !s_soloStash
                    || tools_selection_index(canvas) < 0
                    || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0) {
                    gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: rejected reload lost document state");
                    errors++;
                }
                maindata.frameCount += (gX_U64)delays[di];
                tools_test_seed_canvas(canvas, (const gX_I8 *)"postrej", 2,
                    25.0f, 26.0f, 1.0f, 1.0f);
                if (!tools_sync_target_canvas(canvas) || s_savePath[0]
                    || s_markupPath[0] || s_undoCount != 0 || s_soloStash
                    || tools_selection_index(canvas) >= 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: rejected reload authorized replacement delay=%d",
                        delays[di]);
                    errors++;
                }
            }

            // deferred successful refresh beyond four frames keeps attribution
            tools_test_prepare_document(canvas, tempDoc, 20.0f, 21.0f, 1.0f, 1.0f);
            gX_U32 deferredBase = canvas->buildGeneration;
            tools_reload_target_canvas(canvas);
            maindata.frameCount += 9;
            if (tools_sync_target_canvas(canvas)
                || s_reloadPendingCanvas != s_targetCanvas
                || s_reloadConfirmed || s_undoCount != 1 || !s_soloStash
                || tools_selection_index(canvas) < 0
                || !gX_Tools_Editor_RefreshRequested(0)
                || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: deferred reload request not retained");
                errors++;
            }
            gui.refresh = false;
            tools_test_seed_canvas(canvas, (const gX_I8 *)"deferred", 2,
                7.0f, 8.0f, 1.0f, 1.0f);
            gX_U32 deferredNew = canvas->buildGeneration;
            gX_Tools_Editor_NotifyCanvasRefresh(0, GX_GUI_TEMPLATE_MARKUP,
                deferredBase, deferredNew, 1);
            if (s_reloadPendingCanvas != s_targetCanvas
                || !s_reloadConfirmed
                || s_reloadConfirmedGeneration != deferredNew) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: deferred reload not confirmed");
                errors++;
            }
            if (!tools_sync_target_canvas(canvas)
                || s_viewCanvasGeneration != deferredNew
                || s_savedCanvasOffset.x != 7.0f || s_savedCanvasOffset.y != 8.0f
                || s_viewZoom != 1.0f || s_viewPan.x != 0.0f || s_viewPan.y != 0.0f
                || s_undoCount != 0 || tools_selection_index(canvas) >= 0
                || s_soloStash
                || strcmp((const char *)s_markupPath, (const char *)tempDoc) != 0
                || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0
                || !canvas->elements.meta[0].DRAW || !canvas->elements.meta[1].DRAW) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: confirmed reload wrong");
                errors++;
            }

            // deferred reload cannot silently discard edits; production transition deferral
            tools_test_prepare_document(canvas, tempDoc, 20.0f, 21.0f, 1.0f, 1.0f);
            gX_U32 deferredEditBase = canvas->buildGeneration;
            gui.transition.overrideRefresh = true;
            gui.transition.refreshNow = false;
            tools_reload_target_canvas(canvas);
            if (!gX_Tools_Editor_RefreshRequested(0) || canvas->refresh) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: reload ownership flags wrong");
                errors++;
            }
            gX_GUI_Test_RefreshPass();
            if (canvas->buildGeneration != deferredEditBase
                || s_reloadPendingCanvas != s_targetCanvas
                || s_reloadConfirmed || s_undoCount != 1 || !s_soloStash) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: deferred refresh pass did not defer");
                errors++;
            }
            gX_GUI_Element *deferredEditEl = tools_test_find_named(canvas, (const gX_I8 *)"doc0");
            gX_F32 deferredEditX = deferredEditEl ? deferredEditEl->rect.x : 0.0f;
            tools_property_begin_edit(canvas, 4242);
            if (deferredEditEl) deferredEditEl->rect.x = deferredEditX + 8.0f;
            if (s_reloadPendingCanvas != -1 || s_reloadConfirmed
                || canvas->refresh || gX_Tools_Editor_RefreshRequested(0)
                || !s_guiDirty || s_undoCount < 2
                || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: deferred reload survived edit pending=%d dirty=%d refresh=%d",
                    s_reloadPendingCanvas, (gX_I32)s_guiDirty,
                    (gX_I32)canvas->refresh);
                errors++;
            }
            gui.transition.overrideRefresh = false;
            gX_GUI_Test_RefreshPass();
            deferredEditEl = tools_test_find_named(canvas, (const gX_I8 *)"doc0");
            if (canvas->buildGeneration != deferredEditBase
                || !deferredEditEl
                || fabsf(deferredEditEl->rect.x - (deferredEditX + 8.0f)) > 0.01f
                || !s_guiDirty || s_undoCount < 2
                || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: released deferred refresh changed edited doc gen=%u x=%.1f dirty=%d",
                    canvas->buildGeneration,
                    deferredEditEl ? deferredEditEl->rect.x : -1.0f,
                    (gX_I32)s_guiDirty);
                errors++;
            }

            // refresh request ownership: engine refresh flags survive editor cancel/close
            tools_test_prepare_document(canvas, tempDoc, 20.0f, 21.0f, 1.0f, 1.0f);
            canvas->refresh = true;
            tools_reload_target_canvas(canvas);
            tools_property_begin_edit(canvas, 5151);
            if (s_reloadPendingCanvas != -1 || s_reloadConfirmed
                || gX_Tools_Editor_RefreshRequested(0) || !canvas->refresh) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: engine refresh before reload was cleared");
                errors++;
            }
            canvas->refresh = false;
            tools_test_prepare_document(canvas, tempDoc, 20.0f, 21.0f, 1.0f, 1.0f);
            gui.transition.overrideRefresh = true;
            gui.transition.refreshNow = false;
            tools_reload_target_canvas(canvas);
            canvas->refresh = true;
            tools_property_begin_edit(canvas, 5152);
            if (s_reloadPendingCanvas != -1 || s_reloadConfirmed
                || gX_Tools_Editor_RefreshRequested(0) || !canvas->refresh) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: independent refresh during deferral was cleared");
                errors++;
            }
            gui.transition.overrideRefresh = false;
            canvas->refresh = false;
            tools_test_prepare_document(canvas, tempDoc, 20.0f, 21.0f, 1.0f, 1.0f);
            tools_reload_target_canvas(canvas);
            gX_Tools_Editor_ClearEditLock();
            if (s_reloadPendingCanvas != -1 || s_reloadConfirmed
                || gX_Tools_Editor_RefreshRequested(0) || canvas->refresh) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: close left reload request or refresh behind");
                errors++;
            }
            s_editorOpened = 1;
            s_canvasUnlocked = 1;

            // stale reload intent cannot mutate a direct replacement before sync
            tools_test_prepare_document(canvas, tempDoc, 20.0f, 21.0f, 1.0f, 1.0f);
            tools_reload_target_canvas(canvas);
            tools_test_seed_canvas(canvas, (const gX_I8 *)"directB", 2,
                44.0f, 55.0f, 2.0f, 2.0f);
            canvas->elements.meta[0].DRAW = false;
            canvas->elements.meta[1].DRAW = true;
            gX_U32 directBGen = canvas->buildGeneration;
            gui.transition.overrideRefresh = false;
            gui.transition.refreshNow = false;
            if (gX_Tools_Editor_RefreshRequested(0)) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: stale reload intent executable");
                errors++;
            }
            gX_GUI_Test_RefreshPass();
            gX_GUI_Element *directB0 = tools_test_find_named(canvas, (const gX_I8 *)"directB0");
            if (canvas->buildGeneration != directBGen
                || !directB0 || directB0->rect.x != 10.0f
                || canvas->elements.meta[0].DRAW
                || !canvas->elements.meta[1].DRAW
                || canvas->canvasOffset.x != 44.0f
                || canvas->canvasOffset.y != 55.0f
                || canvas->canvasScale.x != 2.0f
                || canvas->canvasScale.y != 2.0f) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: stale reload mutated direct replacement gen=%u x=%.1f",
                    canvas->buildGeneration, directB0 ? directB0->rect.x : -1.0f);
                errors++;
            }
            if (!tools_sync_target_canvas(canvas) || s_savePath[0] || s_markupPath[0]) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: direct replacement kept reload authority");
                errors++;
            }
            // remove/recycle direct replacement before sync also stays untouched
            tools_test_prepare_document(canvas, tempDoc, 20.0f, 21.0f, 1.0f, 1.0f);
            tools_reload_target_canvas(canvas);
            if (gX_GUI_Remove_Canvas(0) != 0 || gX_GUI_Add_Canvas() != 0) errors++;
            canvas = tools_live_canvas(0);
            if (!canvas) {
                errors++;
            } else {
                tools_test_seed_canvas(canvas, (const gX_I8 *)"recycleB", 2,
                    66.0f, 77.0f, 1.5f, 1.5f);
                canvas->elements.meta[0].DRAW = false;
                canvas->elements.meta[1].DRAW = true;
                gX_U32 recycleBGen = canvas->buildGeneration;
                gui.transition.overrideRefresh = false;
                gui.transition.refreshNow = false;
                if (gX_Tools_Editor_RefreshRequested(0)) {
                    gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: recycled target satisfied stale reload");
                    errors++;
                }
                gX_GUI_Test_RefreshPass();
                gX_GUI_Element *recycleB0 = tools_test_find_named(canvas, (const gX_I8 *)"recycleB0");
                if (canvas->buildGeneration != recycleBGen
                    || !recycleB0 || recycleB0->rect.x != 10.0f
                    || canvas->elements.meta[0].DRAW
                    || !canvas->elements.meta[1].DRAW
                    || canvas->canvasOffset.x != 66.0f
                    || canvas->canvasOffset.y != 77.0f) {
                    gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: recycled reload replacement mutated");
                    errors++;
                }
                if (!tools_sync_target_canvas(canvas) || s_savePath[0] || s_markupPath[0]) {
                    gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: recycled replacement kept authority");
                    errors++;
                }
            }
            // independent engine refresh positive control still executes
            if (canvas) {
                tools_test_prepare_document(canvas, tempDoc, 20.0f, 21.0f, 1.0f, 1.0f);
                canvas->templateID = 0;
                canvas->refresh = true;
                gX_U32 engineGen = canvas->buildGeneration;
                gui.transition.overrideRefresh = false;
                gui.transition.refreshNow = false;
                gX_GUI_Test_RefreshPass();
                if (canvas->buildGeneration == engineGen || canvas->refresh) {
                    gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: independent engine refresh blocked");
                    errors++;
                }
            }

            // actual refresh-pass invokes the production refresh attribution hook
            tools_test_prepare_document(canvas, tempDoc, 31.0f, 32.0f, 1.0f, 1.0f);
            canvas->templateID = 0;
            tools_reload_target_canvas(canvas);
            gui.transition.overrideRefresh = false;
            gui.transition.refreshNow = false;
            gX_GUI_Test_RefreshPass();
            if (s_reloadPendingCanvas != s_targetCanvas
                || !s_reloadConfirmed
                || s_reloadConfirmedGeneration != canvas->buildGeneration
                || canvas->refresh) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: actual refresh pass did not confirm reload pending=%d confirmed=%d",
                    s_reloadPendingCanvas, (gX_I32)s_reloadConfirmed);
                errors++;
            }
            if (!tools_sync_target_canvas(canvas)
                || strcmp((const char *)s_markupPath, (const char *)tempDoc) != 0
                || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0
                || s_undoCount != 0 || s_soloStash
                || tools_selection_index(canvas) >= 0) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: actual refresh reload lost authority");
                errors++;
            }

            // scene clearAll/make before refresh cancels the pending identity
            tools_test_prepare_document(canvas, tempDoc, 20.0f, 21.0f, 1.0f, 1.0f);
            tools_reload_target_canvas(canvas);
            gX_GUI_Canvas_Clear(canvas);
            gX_Tools_Editor_NotifyCanvasClear(0);
            if (s_reloadPendingCanvas != -1 || s_reloadConfirmed) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: clearAll did not cancel reload");
                errors++;
            }
            gX_U32 refreshBase = canvas->buildGeneration;
            tools_test_seed_canvas(canvas, (const gX_I8 *)"sceneRefresh", 2,
                17.0f, 18.0f, 1.0f, 1.0f);
            gX_Tools_Editor_NotifyCanvasRefresh(0, GX_GUI_TEMPLATE_MARKUP,
                refreshBase, canvas->buildGeneration, 1);
            if (s_reloadConfirmed || s_reloadPendingCanvas != -1) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: cleared reload re-confirmed");
                errors++;
            }
            if (!tools_sync_target_canvas(canvas)
                || s_savePath[0] || s_markupPath[0]
                || s_undoCount != 0 || s_soloStash) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: scene replacement inherited reload authority");
                errors++;
            }

            // delayed initial markup build retains authority; empty documents do not
            gX_Tools_Editor_ClearEditLock();
            canvas = tools_live_canvas(0);
            if (!canvas) {
                errors++;
            } else {
                gX_GUI_Canvas_Clear(canvas);
                if (!gX_Tools_Editor_Open(0, tempDoc, 1)
                    || !s_openDocumentPending
                    || s_initialBuildGeneration != 0
                    || s_initialBuildCanvas != -1
                    || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: nonempty initial open pending=%d gen=%u",
                        (gX_I32)s_openDocumentPending,
                        s_initialBuildGeneration);
                    errors++;
                }
                s_confirmOverwrite = 0;
                tools_save_request();
                if (gX_Tools_Editor_CanSave()
                    || gX_Tools_Editor_SaveSnapshot() == 0
                    || s_confirmOverwrite
                    || !tools_test_file_is(tempDoc, validDocText)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: pending initial markup allowed save");
                    errors++;
                }
                s_saveErrorOpen = 0;
                s_saveError[0] = '\0';
                // rejected initial build revokes the unestablished destination
                gX_U32 rejectGen = canvas->buildGeneration;
                gX_Tools_Editor_NotifyCanvasMake(0, GX_GUI_TEMPLATE_MARKUP,
                    rejectGen, rejectGen, 0);
                if (s_openDocumentPending || s_initialBuildGeneration != 0
                    || s_initialBuildCanvas != -1
                    || s_markupPath[0] || s_savePath[0]
                    || gX_Tools_Editor_CanSave()
                    || gX_Tools_Editor_SaveSnapshot() == 0
                    || !tools_test_file_is(tempDoc, validDocText)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: rejected initial build kept authority save=%d",
                        s_savePath[0] ? 1 : 0);
                    errors++;
                }
                // intervening Add operation abandons unestablished attachment
                gX_Tools_Editor_ClearEditLock();
                canvas = tools_live_canvas(0);
                if (!canvas) {
                    errors++;
                } else {
                    gX_GUI_Canvas_Clear(canvas);
                    if (!gX_Tools_Editor_Open(0, tempDoc, 1)) errors++;
                    tools_add_element(0);
                    if (s_openDocumentPending || s_initialBuildGeneration != 0
                        || s_initialBuildCanvas != -1 || !s_guiDirty
                        || s_markupPath[0] || s_savePath[0]
                        || gX_Tools_Editor_CanSave()
                        || gX_Tools_Editor_SaveSnapshot() == 0
                        || !tools_test_file_is(tempDoc, validDocText)) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: edit authorized pending initial markup dirty=%d save=%d",
                            (gX_I32)s_guiDirty, s_savePath[0] ? 1 : 0);
                        errors++;
                    }
                }
                // successful initial markup attachment enables saving
                gX_Tools_Editor_ClearEditLock();
                canvas = tools_live_canvas(0);
                if (!canvas) {
                    errors++;
                } else {
                    gX_GUI_Canvas_Clear(canvas);
                    if (!gX_Tools_Editor_Open(0, tempDoc, 1)
                        || !s_openDocumentPending) {
                        errors++;
                    }
                    s_pendingAdd = 0;
                    s_pendingSelect = 0;
                    s_soloOn = 1;
                    gX_GUI_Canvas_Clear(canvas);
                    gX_Tools_Editor_NotifyCanvasClear(0);
                    if (!s_openDocumentPending) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: clearAll cancelled pending initial markup build");
                        errors++;
                    }
                    gX_U32 makeBefore = canvas->buildGeneration;
                    tools_test_seed_canvas(canvas, (const gX_I8 *)"initial", 2,
                        5.0f, 6.0f, 1.0f, 1.0f);
                    gX_U32 makeAfter = canvas->buildGeneration;
                    gX_Tools_Editor_NotifyCanvasMake(0, GX_GUI_TEMPLATE_MARKUP,
                        makeBefore, makeAfter, 1);
                    if (s_openDocumentPending
                        || s_initialBuildGeneration != makeAfter
                        || s_initialBuildCanvas != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: initial markup build not confirmed gen=%u",
                            makeAfter);
                        errors++;
                    }
                    if (!tools_sync_target_canvas(canvas)
                        || s_viewCanvasGeneration != makeAfter
                        || strcmp((const char *)s_markupPath, (const char *)tempDoc) != 0
                        || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0
                        || s_pendingAdd != 0 || s_pendingSelect != 0
                        || s_soloStash || !canvas->editLock
                        || !gX_Tools_Editor_CanSave()) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: initial markup build authority lost");
                        errors++;
                    }
                    if (gX_Tools_Editor_SaveSnapshot() != 0
                        || tools_test_file_is(tempDoc, validDocText)
                        || !tools_test_write_text(tempDoc, validDocText)) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: confirmed initial markup could not save");
                        errors++;
                    }
                }
                // intentionally empty markup file gains no pending-build authority
                gX_Tools_Editor_ClearEditLock();
                canvas = tools_live_canvas(0);
                if (!canvas) {
                    errors++;
                } else {
                    gX_GUI_Canvas_Clear(canvas);
                    canvas->templateID = GX_GUI_TEMPLATE_MARKUP;
                    if (!gX_Tools_Editor_Open(0, emptyDoc, 1)
                        || s_openDocumentPending
                        || s_initialBuildGeneration != 0
                        || strcmp((const char *)s_savePath, (const char *)emptyDoc) != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: empty markup open created pending authority");
                        errors++;
                    }
                    if (!gX_Tools_Editor_CanSave()
                        || gX_Tools_Editor_SaveSnapshot() != 0
                        || tools_test_file_is(emptyDoc, emptyDocText)
                        || !tools_test_write_text(emptyDoc, emptyDocText)) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: intentional empty markup save control failed");
                        errors++;
                    }
                    s_pendingAdd = 0;
                    s_pendingSelect = 0;
                    gX_GUI_Canvas_Clear(canvas);
                    gX_Tools_Editor_NotifyCanvasClear(0);
                    gX_U32 emptyMakeBefore = canvas->buildGeneration;
                    tools_test_seed_canvas(canvas, (const gX_I8 *)"emptyscene", 2,
                        9.0f, 10.0f, 1.0f, 1.0f);
                    gX_Tools_Editor_NotifyCanvasMake(0, gX_GUI_TEMPLATE_SCENE,
                        emptyMakeBefore, canvas->buildGeneration, 1);
                    if (!tools_sync_target_canvas(canvas)
                        || s_savePath[0] || s_markupPath[0]
                        || s_pendingAdd != -1 || s_pendingSelect != -1
                        || s_undoCount != 0 || s_soloStash
                        || tools_selection_index(canvas) >= 0
                        || gX_Tools_Editor_CanSave()
                        || gX_Tools_Editor_SaveSnapshot() == 0
                        || !tools_test_file_is(emptyDoc, emptyDocText)) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: empty document scene replacement leaked authority");
                        errors++;
                    }
                    // adding an element retires pending state and produces dirty displacement
                    gX_Tools_Editor_ClearEditLock();
                    canvas = tools_live_canvas(0);
                    if (!canvas) {
                        errors++;
                    } else {
                        gX_GUI_Canvas_Clear(canvas);
                        if (!gX_Tools_Editor_Open(0, emptyDoc, 1)) errors++;
                        tools_add_element(0);
                        if (!s_guiDirty || s_openDocumentPending
                            || s_initialBuildGeneration != 0) {
                            gX_TraceLog(gX_LOG_INFO,
                                "RELOAD CAPTURE FAIL: empty document edit did not retire initial state");
                            errors++;
                        }
                        gX_GUI_Canvas_Clear(canvas);
                        gX_Tools_Editor_NotifyCanvasClear(0);
                        gX_U32 dirtyMakeBefore = canvas->buildGeneration;
                        tools_test_seed_canvas(canvas, (const gX_I8 *)"dirtyscene", 2,
                            4.0f, 5.0f, 1.0f, 1.0f);
                        gX_Tools_Editor_NotifyCanvasMake(0, gX_GUI_TEMPLATE_SCENE,
                            dirtyMakeBefore, canvas->buildGeneration, 1);
                        gui.state.SHOW_MSG = 0;
                        gui.state.toastMessage[0] = '\0';
                        if (!tools_sync_target_canvas(canvas)
                            || s_guiDirty || s_savePath[0] || s_markupPath[0]
                            || !gui.state.SHOW_MSG
                            || !strstr((const char *)gui.state.toastMessage, "discarded")) {
                            gX_TraceLog(gX_LOG_INFO,
                                "RELOAD CAPTURE FAIL: empty document dirty displacement missing dirty=%d toast=%d",
                                (gX_I32)s_guiDirty, (gX_I32)gui.state.SHOW_MSG);
                            errors++;
                        }
                    }
                }
            }

            // actual markup refresh success and preflight rejection integration
            {
                gX_GUI_Template_RegisterMarkup(tempDoc);
                tools_test_prepare_document(canvas, tempDoc, 4.0f, 5.0f, 1.0f, 1.0f);
                s_documentAuthored = 1;
                canvas->templateID = GX_GUI_TEMPLATE_MARKUP;
                gX_U32 markupBase = canvas->buildGeneration;
                tools_reload_target_canvas(canvas);
                gui.transition.overrideRefresh = false;
                gui.transition.refreshNow = false;
                gX_GUI_Test_RefreshPass();
                gX_GUI_Element *markupSeed = tools_test_find_named(canvas,
                    (const gX_I8 *)"orig-seed");
                if (s_reloadPendingCanvas != s_targetCanvas
                    || !s_reloadConfirmed
                    || s_reloadConfirmedGeneration != canvas->buildGeneration
                    || canvas->buildGeneration == markupBase
                    || !markupSeed) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: actual markup refresh failed gen=%u confirmed=%d seed=%d",
                        canvas->buildGeneration, (gX_I32)s_reloadConfirmed,
                        markupSeed ? 1 : 0);
                    errors++;
                }
                if (!tools_sync_target_canvas(canvas)
                    || strcmp((const char *)s_markupPath, (const char *)tempDoc) != 0
                    || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0
                    || s_undoCount != 0 || s_soloStash
                    || tools_selection_index(canvas) >= 0
                    || !canvas->editLock) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: actual markup refresh lost authority");
                    errors++;
                }
                // explicit authored reload with mismatched registered source revokes authority
                tools_test_prepare_document(canvas, tempDoc, 4.0f, 5.0f, 1.0f, 1.0f);
                s_documentAuthored = 1;
                canvas->templateID = GX_GUI_TEMPLATE_MARKUP;
                gX_GUI_Template_RegisterMarkup(emptyDoc);
                gX_U32 mismatchBase = canvas->buildGeneration;
                tools_reload_target_canvas(canvas);
                gui.transition.overrideRefresh = false;
                gui.transition.refreshNow = false;
                gX_GUI_Test_RefreshPass();
                if (s_reloadPendingCanvas != -1 || s_reloadConfirmed
                    || s_savePath[0] || s_markupPath[0] || s_documentAuthored
                    || canvas->buildGeneration == mismatchBase
                    || !tools_test_file_is(tempDoc, validDocText)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: source-mismatched reload kept A authority pending=%d confirmed=%d save=%d",
                        s_reloadPendingCanvas, (gX_I32)s_reloadConfirmed,
                        s_savePath[0] ? 1 : 0);
                    errors++;
                }
                if (!tools_sync_target_canvas(canvas) || s_savePath[0]
                    || s_markupPath[0] || gX_Tools_Editor_CanSave()
                    || gX_Tools_Editor_SaveSnapshot() == 0
                    || !tools_test_file_is(tempDoc, validDocText)) {
                    gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: mismatched reload sync leaked A authority");
                    errors++;
                }
                gX_GUI_Template_RegisterMarkup(tempDoc);
                tools_test_prepare_document(canvas, tempDoc, 4.0f, 5.0f, 1.0f, 1.0f);
                s_documentAuthored = 1;
                canvas->templateID = GX_GUI_TEMPLATE_MARKUP;
                if (!tools_test_write_text(tempDoc, (const gX_I8 *)"{ broken markup")) errors++;
                gX_U32 badGen = canvas->buildGeneration;
                tools_reload_target_canvas(canvas);
                gui.transition.overrideRefresh = false;
                gui.transition.refreshNow = false;
                gX_GUI_Test_RefreshPass();
                if (s_reloadPendingCanvas != -1 || s_reloadConfirmed
                    || canvas->buildGeneration != badGen
                    || !tools_test_find_named(canvas, (const gX_I8 *)"doc0")
                    || s_undoCount != 1 || !s_soloStash
                    || tools_selection_index(canvas) < 0
                    || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: actual markup preflight rejection state wrong pending=%d gen=%u",
                        s_reloadPendingCanvas, canvas->buildGeneration);
                    errors++;
                }
                if (tools_sync_target_canvas(canvas)
                    || s_savePath[0] == '\0' || s_undoCount != 1) {
                    gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: rejected markup reload changed state");
                    errors++;
                }
                if (!tools_test_write_text(tempDoc, validDocText)) errors++;
                canvas->templateID = 0;
                gX_GUI_Markup_TestRestoreTemplateState(savedTemplatePath,
                    savedTemplateMtime, savedTemplateCounter, savedTemplatePresent);
            }

            // first save establishes authored identity then non-markup reload cannot inherit it
            {
                gX_I8 firstSaveDoc[180];
                snprintf((char *)firstSaveDoc, sizeof(firstSaveDoc),
                    "/tmp/gx_test_%ld_editor_reload_first_save.json", (long)getpid());
                remove((const char *)firstSaveDoc);
                gX_Tools_Editor_ClearEditLock();
                canvas = tools_live_canvas(0);
                if (!canvas) {
                    errors++;
                } else {
                    gX_GUI_Canvas_Clear(canvas);
                    canvas->templateID = 0;
                    if (!tools_test_add_named(canvas, (const gX_I8 *)"firstSaved", 12.0f))
                        errors++;
                    s_markupPath[0] = '\0';
                    tools_string_copy(s_savePath, sizeof(s_savePath), firstSaveDoc);
                    s_documentAuthored = 0;
                    s_editorOpened = 1;
                    s_viewSaved = 1;
                    s_viewCanvasGeneration = canvas->buildGeneration;
                    s_savedCanvasOffset = canvas->canvasOffset;
                    s_savedCanvasScale = canvas->canvasScale;
                    if (gX_Tools_Editor_SaveSnapshot() != 0
                        || strcmp((const char *)s_markupPath,
                            (const char *)firstSaveDoc) != 0
                        || !s_documentAuthored) {
                        gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: first save did not establish authored id");
                        errors++;
                    }
                    gX_U8 populated[1024];
                    size_t populatedLen = 0;
                    tools_test_file_bytes(firstSaveDoc, populated,
                        sizeof(populated) - 1, &populatedLen);
                    if (populatedLen == 0) errors++;
                    tools_reload_target_canvas(canvas);
                    gui.transition.overrideRefresh = false;
                    gui.transition.refreshNow = false;
                    gX_GUI_Test_RefreshPass();
                    if (s_reloadPendingCanvas != -1 || s_reloadConfirmed
                        || s_markupPath[0] || s_savePath[0] || s_documentAuthored) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: non-markup reload preserved authored authority pending=%d save=%d",
                            s_reloadPendingCanvas, s_savePath[0] ? 1 : 0);
                        errors++;
                    }
                    gX_U8 afterReload[1024];
                    size_t afterReloadLen = 0;
                    tools_test_file_bytes(firstSaveDoc, afterReload,
                        sizeof(afterReload), &afterReloadLen);
                    if (afterReloadLen != populatedLen
                        || memcmp(afterReload, populated, populatedLen) != 0) {
                        gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: non-markup reload mutated saved file");
                        errors++;
                    }
                    if (!tools_sync_target_canvas(canvas)
                        || gX_Tools_Editor_CanSave()
                        || gX_Tools_Editor_SaveSnapshot() == 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: non-markup reload allowed post-sync save");
                        errors++;
                    }
                    tools_test_file_bytes(firstSaveDoc, afterReload,
                        sizeof(afterReload), &afterReloadLen);
                    if (afterReloadLen != populatedLen
                        || memcmp(afterReload, populated, populatedLen) != 0) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: non-markup reload post-sync attempt mutated file");
                        errors++;
                    }
                    remove((const char *)firstSaveDoc);
                }
            }

            // first save during a deferred source-unrestricted reload cancels stale reload intent
            {
                gX_I8 deferredSaveDoc[180];
                snprintf((char *)deferredSaveDoc, sizeof(deferredSaveDoc),
                    "/tmp/gx_test_%ld_editor_reload_deferred_save.json", (long)getpid());
                remove((const char *)deferredSaveDoc);
                gX_Tools_Editor_ClearEditLock();
                canvas = tools_live_canvas(0);
                if (!canvas) {
                    errors++;
                } else {
                    gX_GUI_Canvas_Clear(canvas);
                    canvas->templateID = 0;
                    if (!tools_test_add_named(canvas, (const gX_I8 *)"deferredSaved", 14.0f))
                        errors++;
                    s_editorOpened = 1;
                    s_viewSaved = 1;
                    s_viewCanvasGeneration = canvas->buildGeneration;
                    s_savedCanvasOffset = canvas->canvasOffset;
                    s_savedCanvasScale = canvas->canvasScale;
                    s_markupPath[0] = '\0';
                    s_savePath[0] = '\0';
                    s_documentAuthored = 0;
                    gui.transition.overrideRefresh = true;
                    gui.transition.refreshNow = false;
                    tools_reload_target_canvas(canvas);
                    if (s_reloadPendingCanvas != s_targetCanvas
                        || s_reloadRequireSource) {
                        gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: unrestricted deferred reload setup wrong");
                        errors++;
                    }
                    tools_string_copy(s_savePath, sizeof(s_savePath), deferredSaveDoc);
                    if (gX_Tools_Editor_SaveSnapshot() != 0
                        || strcmp((const char *)s_markupPath,
                            (const char *)deferredSaveDoc) != 0
                        || !s_documentAuthored
                        || s_reloadPendingCanvas != -1 || s_reloadConfirmed) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: first save during deferred reload kept pending=%d",
                            s_reloadPendingCanvas);
                        errors++;
                    }
                    gX_U32 deferredSaveGen = canvas->buildGeneration;
                    gui.transition.overrideRefresh = false;
                    gX_GUI_Test_RefreshPass();
                    if (canvas->buildGeneration != deferredSaveGen
                        || strcmp((const char *)s_markupPath,
                            (const char *)deferredSaveDoc) != 0
                        || !s_documentAuthored || s_reloadPendingCanvas != -1) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: released reload mutated newly saved document gen=%u",
                            canvas->buildGeneration);
                        errors++;
                    }
                    remove((const char *)deferredSaveDoc);
                }
            }

            // deferred authored startup ignores unrelated readable content until markup build
            gX_Tools_Editor_ClearEditLock();
            canvas = tools_live_canvas(0);
            if (!canvas) {
                errors++;
            } else {
                gX_GUI_Canvas_Clear(canvas);
                canvas->templateID = 0;
                gX_Tools_Test_ScheduleDeferredEditorOpen(tempDoc);
                tools_test_seed_canvas(canvas, (const gX_I8 *)"unrelatedReadable", 2,
                    15.0f, 16.0f, 1.0f, 1.0f);
                for (gX_I32 wait = 0; wait < 130; wait++)
                    gX_Tools_Editor_DeferredOpen();
                if (s_editorOpened || s_markupPath[0] || s_savePath[0]
                    || gX_Tools_Editor_CanSave()
                    || gX_Tools_Editor_SaveSnapshot() == 0
                    || !tools_test_file_is(tempDoc, validDocText)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: deferred open adopted unrelated readable canvas open=%d path=%d save=%d",
                        (gX_I32)s_editorOpened, s_markupPath[0] ? 1 : 0,
                        s_savePath[0] ? 1 : 0);
                    errors++;
                }
                gX_GUI_Template_RegisterMarkup(tempDoc);
                gX_U32 markupBefore = canvas->buildGeneration;
                if (gX_GUI_Template_Dispatch(GX_GUI_TEMPLATE_MARKUP, 0) != 0) errors++;
                gX_U32 markupAfter = canvas->buildGeneration;
                gX_Tools_Editor_NotifyCanvasMake(0, GX_GUI_TEMPLATE_MARKUP,
                    markupBefore, markupAfter, 1);
                // post-notification direct replacement invalidates readiness
                tools_test_seed_canvas(canvas, (const gX_I8 *)"postNotifyB", 2,
                    21.0f, 22.0f, 1.0f, 1.0f);
                gX_Tools_Editor_DeferredOpen();
                if (s_editorOpened || s_markupPath[0] || s_savePath[0]
                    || gX_Tools_Editor_CanSave()
                    || gX_Tools_Editor_SaveSnapshot() == 0
                    || !tools_test_file_is(tempDoc, validDocText)) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: post-notification direct replacement adopted deferred path");
                    errors++;
                }
                // post-notification remove/recycle invalidates readiness
                gX_U32 beforeRecycle = canvas->buildGeneration;
                if (gX_GUI_Template_Dispatch(GX_GUI_TEMPLATE_MARKUP, 0) != 0) errors++;
                gX_U32 afterRecycle = canvas->buildGeneration;
                gX_Tools_Editor_NotifyCanvasMake(0, GX_GUI_TEMPLATE_MARKUP,
                    beforeRecycle, afterRecycle, 1);
                if (gX_GUI_Remove_Canvas(0) != 0 || gX_GUI_Add_Canvas() != 0) errors++;
                canvas = tools_live_canvas(0);
                if (!canvas) {
                    errors++;
                } else {
                    tools_test_seed_canvas(canvas, (const gX_I8 *)"recycleNotifyB", 2,
                        23.0f, 24.0f, 1.0f, 1.0f);
                    gX_Tools_Editor_DeferredOpen();
                    if (s_editorOpened || s_markupPath[0] || s_savePath[0]
                        || gX_Tools_Editor_CanSave()
                        || !tools_test_file_is(tempDoc, validDocText)) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: recycled target adopted stale deferred readiness");
                        errors++;
                    }
                    // competing source cannot authorize pending authored path
                    gX_GUI_Template_RegisterMarkup(emptyDoc);
                    gX_U32 wrongBefore = canvas->buildGeneration;
                    if (gX_GUI_Template_Dispatch(GX_GUI_TEMPLATE_MARKUP, 0) != 0) errors++;
                    gX_U32 wrongAfter = canvas->buildGeneration;
                    gX_Tools_Editor_NotifyCanvasMake(0, GX_GUI_TEMPLATE_MARKUP,
                        wrongBefore, wrongAfter, 1);
                    gX_Tools_Editor_DeferredOpen();
                    if (s_editorOpened || s_markupPath[0] || s_savePath[0]
                        || !tools_test_file_is(tempDoc, validDocText)) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: mismatched markup source authorized deferred open");
                        errors++;
                    }
                    // actual A build authorizes attachment
                    gX_GUI_Template_RegisterMarkup(tempDoc);
                    gX_U32 realBefore = canvas->buildGeneration;
                    if (gX_GUI_Template_Dispatch(GX_GUI_TEMPLATE_MARKUP, 0) != 0) errors++;
                    gX_U32 realAfter = canvas->buildGeneration;
                    gX_Tools_Editor_NotifyCanvasMake(0, GX_GUI_TEMPLATE_MARKUP,
                        realBefore, realAfter, 1);
                    gX_Tools_Editor_DeferredOpen();
                    if (!s_editorOpened || !s_viewSaved
                        || strcmp((const char *)s_markupPath, (const char *)tempDoc) != 0
                        || strcmp((const char *)s_savePath, (const char *)tempDoc) != 0
                        || !tools_test_find_named(canvas, (const gX_I8 *)"orig-seed")
                        || !gX_Tools_Editor_CanSave()
                        || !tools_test_file_is(tempDoc, validDocText)) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: deferred authored open failed after markup build open=%d",
                            (gX_I32)s_editorOpened);
                        errors++;
                    }
                    gX_GUI_Markup_TestRestoreTemplateState(savedTemplatePath,
                        savedTemplateMtime, savedTemplateCounter, savedTemplatePresent);
                    canvas->templateID = 0;
                }
            }

            // transactional fallback recovers playground placeholders only
            {
                gX_I8 fallbackDoc[180];
                snprintf((char *)fallbackDoc, sizeof(fallbackDoc),
                    "/tmp/gx_test_%ld_editor_reload_fallback.json", (long)getpid());
                const gX_I8 *twoDocText = (const gX_I8 *)
                    "{\"name\":\"gx348-two\",\"description\":\"fallback\",\"css\":\"\",\"script\":\"\",\"templateID\":0,\"elements\":[{\"type\":\"rect\",\"name\":\"fb0\",\"gx\":1,\"gy\":1,\"gw\":1,\"gh\":1,\"color\":[40,50,60,255],\"visible\":true},{\"type\":\"rect\",\"name\":\"fb1\",\"gx\":2,\"gy\":2,\"gw\":1,\"gh\":1,\"color\":[70,80,90,255],\"visible\":true}]}";
                if (!tools_test_write_text(fallbackDoc, twoDocText)) errors++;
                maindata.masterIndex = gX_SCENE_GUIPLAYGROUND;
                gX_GUI_Template_RegisterMarkup(fallbackDoc);
                gX_Tools_Editor_ClearEditLock();
                canvas = tools_live_canvas(0);
                if (!canvas) {
                    errors++;
                } else {
                    gX_GUI_Canvas_Clear(canvas);
                    canvas->templateID = 0;
                    for (gX_I32 i = 0; i < 4; i++) {
                        gX_I32 idx = gX_GUI_Canvas_Add_Element(canvas);
                        if (idx < 0) { errors++; break; }
                        gX_GUI_Element *el = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                            &canvas->elements, (gX_U32)idx);
                        if (el) {
                            memset(el->name, 0, sizeof(el->name));
                            el->type = gX_GUI_ELEMENT_TYPE_RECT;
                            el->rect = (gX_Rectangle){10.0f + i * 20.0f, 20.0f, 16.0f, 16.0f};
                            el->visible = 1;
                        }
                    }
                    gX_Tools_Test_ScheduleDeferredEditorOpen(fallbackDoc);
                    gX_Tools_Editor_DeferredOpen();
                    gX_Tools_Editor_DeferredOpen();
                    if (!s_editorOpened
                        || strcmp((const char *)s_savePath, (const char *)fallbackDoc) != 0
                        || tools_live_element_count(canvas) != 2
                        || !tools_test_find_named(canvas, (const gX_I8 *)"fb0")
                        || !tools_test_find_named(canvas, (const gX_I8 *)"fb1")
                        || !tools_test_file_is(fallbackDoc, twoDocText)) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: fallback recovery left placeholders live=%u",
                            tools_live_element_count(canvas));
                        errors++;
                    } else if (gX_Tools_Editor_SaveSnapshot() != 0) {
                        gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: fallback two-element save failed");
                        errors++;
                    } else {
                        gX_Markup savedTwo = {0};
                        if (gX_GUI_Markup_Load(&savedTwo, fallbackDoc) != 0) {
                            errors++;
                        } else {
                            gX_U32 liveSaved = 0;
                            gX_U32 fb0 = 0, fb1 = 0;
                            gX_MarkupElement *rows = (gX_MarkupElement *)savedTwo.elements.data;
                            for (gX_U32 i = 0; i < savedTwo.elements.amount; i++) {
                                if (savedTwo.elements.meta
                                    && !savedTwo.elements.meta[i].USED) continue;
                                liveSaved++;
                                if (strcmp((const char *)rows[i].name, "fb0") == 0) fb0++;
                                if (strcmp((const char *)rows[i].name, "fb1") == 0) fb1++;
                            }
                            if (liveSaved != 2 || fb0 != 1 || fb1 != 1) {
                                gX_TraceLog(gX_LOG_INFO,
                                    "RELOAD CAPTURE FAIL: fallback saved roundtrip live=%u fb0=%u fb1=%u",
                                    liveSaved, fb0, fb1);
                                errors++;
                            }
                        }
                        gX_GUI_Markup_Clear(&savedTwo);
                    }
                    // empty authored fallback clears placeholders cleanly
                    gX_Tools_Editor_ClearEditLock();
                    canvas = tools_live_canvas(0);
                    if (!canvas) {
                        errors++;
                    } else {
                        gX_GUI_Canvas_Clear(canvas);
                        canvas->templateID = 0;
                        for (gX_I32 i = 0; i < 3; i++) {
                            gX_I32 idx = gX_GUI_Canvas_Add_Element(canvas);
                            if (idx < 0) { errors++; break; }
                            gX_GUI_Element *el = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(
                                &canvas->elements, (gX_U32)idx);
                            if (el) memset(el->name, 0, sizeof(el->name));
                        }
                        gX_GUI_Template_RegisterMarkup(emptyDoc);
                        gX_Tools_Test_ScheduleDeferredEditorOpen(emptyDoc);
                        gX_Tools_Editor_DeferredOpen();
                        gX_Tools_Editor_DeferredOpen();
                        gX_I1 emptyFallbackOk = (s_editorOpened && s_viewSaved
                            && strcmp((const char *)s_savePath, (const char *)emptyDoc) == 0
                            && tools_live_element_count(canvas) == 0
                            && gX_Tools_Editor_SaveSnapshot() == 0) ? 1 : 0;
                        if (!emptyFallbackOk) {
                            gX_TraceLog(gX_LOG_INFO,
                                "RELOAD CAPTURE FAIL: empty fallback save/live failed live=%u",
                                tools_live_element_count(canvas));
                            errors++;
                        } else {
                            gX_Markup roundtrip = {0};
                            if (gX_GUI_Markup_Load(&roundtrip, emptyDoc) != 0) {
                                errors++;
                            } else {
                                gX_U32 liveRound = 0;
                                if (roundtrip.elements.meta) {
                                    for (gX_U32 i = 0; i < roundtrip.elements.amount; i++)
                                        if (roundtrip.elements.meta[i].USED) liveRound++;
                                } else liveRound = roundtrip.elements.amount;
                                if (liveRound != 0) {
                                    gX_TraceLog(gX_LOG_INFO,
                                        "RELOAD CAPTURE FAIL: empty fallback saved roundtrip live=%u",
                                        liveRound);
                                    errors++;
                                }
                            }
                            gX_GUI_Markup_Clear(&roundtrip);
                        }
                        if (!tools_test_write_text(emptyDoc, emptyDocText)) errors++;
                    }
                }
                gX_GUI_Markup_TestRestoreTemplateState(savedTemplatePath,
                    savedTemplateMtime, savedTemplateCounter, savedTemplatePresent);
                maindata.masterIndex = savedMasterIndex;
                remove((const char *)fallbackDoc);
            }

            // waiting authored editor gates interactive controls and shortcuts
            {
                gX_Tools_Editor_ClearEditLock();
                canvas = tools_live_canvas(0);
                if (!canvas) {
                    errors++;
                } else {
                    gX_GUI_Canvas_Clear(canvas);
                    canvas->templateID = 0;
                    tools_test_seed_canvas(canvas, (const gX_I8 *)"waitingDoc", 2,
                        5.0f, 6.0f, 1.0f, 1.0f);
                    gX_U32 waitingGen = canvas->buildGeneration;
                    gX_F32 waitingX = canvas->canvasOffset.x;
                    gX_GUI_Element *waitEl = tools_test_find_named(canvas,
                        (const gX_I8 *)"waitingDoc0");
                    gX_F32 waitElX = waitEl ? waitEl->rect.x : 0.0f;
                    tools_selection_set(canvas, 0);
                    gX_Tools_Test_ScheduleDeferredEditorOpen(tempDoc);
                    s_pendingSelect = 0;
                    s_pendingAdd = 0;
                    ImGuiIO &wio = ImGui::GetIO();
                    wio.DisplaySize = ImVec2(1024.0f, 768.0f);
                    wio.DeltaTime = 1.0f / 60.0f;
                    if (!wio.Fonts->IsBuilt()) {
                        unsigned char *pixels = NULL;
                        int width = 0, height = 0;
                        wio.Fonts->GetTexDataAsRGBA32(&pixels, &width, &height);
                    }
                    wio.AddKeyEvent(ImGuiKey_RightArrow, true);
                    ImGui::NewFrame();
                    gX_Tools_Editor_Draw();
                    ImGui::Render();
                    wio.AddKeyEvent(ImGuiKey_RightArrow, false);
                    gX_I1 waitingPanel = gX_Tools_ImGui_TestWindowSubmitted(
                        (const gX_I8 *)"###editor_waiting");
                    gX_I1 elementsPanel = gX_Tools_ImGui_TestWindowSubmitted(
                        (const gX_I8 *)"###editor_elements");
                    gX_I1 propsPanel = gX_Tools_ImGui_TestWindowSubmitted(
                        (const gX_I8 *)"###editor_properties");
                    waitEl = tools_test_find_named(canvas,
                        (const gX_I8 *)"waitingDoc0");
                    if (s_editorOpened || s_guiDirty || s_undoCount != 0
                        || s_pendingSelect != 0 || s_pendingAdd != 0
                        || tools_selection_index(canvas) != 0
                        || !waitingPanel || elementsPanel || propsPanel
                        || !waitEl || waitEl->rect.x != waitElX
                        || canvas->buildGeneration != waitingGen
                        || canvas->canvasOffset.x != waitingX
                        || tools_live_element_count(canvas) != 2
                        || s_markupPath[0] || s_savePath[0]
                        || gX_Tools_Editor_CanSave()
                        || !tools_test_file_is(tempDoc, validDocText)) {
                        gX_TraceLog(gX_LOG_INFO,
                            "RELOAD CAPTURE FAIL: waiting editor allowed mutation dirty=%d live=%u save=%d panels=%d/%d/%d x=%.1f/%.1f",
                            (gX_I32)s_guiDirty, tools_live_element_count(canvas),
                            s_savePath[0] ? 1 : 0, (gX_I32)waitingPanel,
                            (gX_I32)elementsPanel, (gX_I32)propsPanel,
                            waitEl ? waitEl->rect.x : -1.0f, waitElX);
                        errors++;
                    }
                    gX_Tools_Test_ScheduleDeferredEditorOpen((const gX_I8 *)"");
                    s_pendingSelect = -1;
                    s_pendingAdd = -1;
                }
            }

            // ReplaceRegistered rejects removed slots and accepts live recycled slots
            gX_GUI_Template_RegisterMarkup(tempDoc);
            if (gX_GUI_Remove_Canvas(0) != 0) errors++;
            {
                gX_GUI_Canvas *inactive = (gX_GUI_Canvas *)gui.canvases.data;
                gX_U32 inactiveGen = inactive ? inactive->buildGeneration : 0;
                if (!inactive || gui.canvases.meta[0].USED
                    || gX_GUI_Markup_ReplaceRegistered(0, tempDoc)
                    || inactive->buildGeneration != inactiveGen
                    || inactive->elements.data || inactive->elements.meta
                    || inactive->elements.amount != 0) {
                    gX_TraceLog(gX_LOG_INFO,
                        "RELOAD CAPTURE FAIL: ReplaceRegistered accepted removed slot used=%d gen=%u",
                        gui.canvases.meta ? (gX_I32)gui.canvases.meta[0].USED : -1,
                        inactive ? inactive->buildGeneration : 0u);
                    errors++;
                }
            }
            if (gX_GUI_Add_Canvas() != 0) errors++;
            canvas = tools_live_canvas(0);
            if (!canvas || !gX_GUI_Markup_ReplaceRegistered(0, tempDoc)
                || !tools_test_find_named(canvas, (const gX_I8 *)"orig-seed")) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: ReplaceRegistered live positive failed");
                errors++;
            }
            gX_GUI_Markup_TestRestoreTemplateState(savedTemplatePath,
                savedTemplateMtime, savedTemplateCounter, savedTemplatePresent);
            canvas->templateID = 0;

            // direct replacement -> close/retarget before a sync sees the new generation
            tools_test_prepare_document(canvas, tempDoc, 11.0f, 12.0f, 1.0f, 1.0f);
            tools_test_seed_canvas(canvas, (const gX_I8 *)"preclose", 2,
                55.0f, 66.0f, 2.0f, 2.0f);
            canvas->elements.meta[0].DRAW = false;
            gX_Tools_Editor_ClearEditLock();
            if (canvas->canvasOffset.x != 55.0f || canvas->canvasOffset.y != 66.0f
                || canvas->canvasScale.x != 2.0f || canvas->canvasScale.y != 2.0f
                || canvas->elements.meta[0].DRAW || canvas->editLock
                || s_soloStash || s_viewSaved) {
                gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: close restored stale preview");
                errors++;
            }
            s_editorOpened = 1;
            s_canvasUnlocked = 1;
            tools_test_prepare_document(canvas, tempDoc, 11.0f, 12.0f, 1.0f, 1.0f);
            tools_test_seed_canvas(canvas, (const gX_I8 *)"preretarget", 2,
                77.0f, 88.0f, 1.0f, 1.0f);
            canvas->elements.meta[0].DRAW = false;
            gX_I1 addedTwo = gX_GUI_Add_Canvas() == 0 && tools_live_canvas(1);
            canvas = tools_live_canvas(0);
            if (!addedTwo || !canvas) {
                errors++;
            } else {
                tools_reload_target_canvas(canvas);
                if (!gX_Tools_Editor_RefreshRequested(0) || canvas->refresh) errors++;
                if (!tools_retarget_canvas(1)) {
                    gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: retarget after direct replacement");
                    errors++;
                } else if (canvas->canvasOffset.x != 77.0f
                    || canvas->canvasOffset.y != 88.0f
                    || canvas->canvasScale.x != 1.0f || canvas->canvasScale.y != 1.0f
                    || canvas->elements.meta[0].DRAW
                    || canvas->editLock || s_savePath[0] || s_markupPath[0]
                    || s_reloadPendingCanvas != -1 || s_reloadConfirmed
                    || gX_Tools_Editor_RefreshRequested(0) || canvas->refresh
                    || !tools_live_canvas(1)->editLock) {
                    gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: retarget restored stale preview/authority");
                    errors++;
                }
            }
            canvas = tools_live_canvas(0);
        }

        // active save-path InputText, foreign input and genuine overwrite modal epoch isolation
        {
            ImGuiIO &io = ImGui::GetIO();
            io.DisplaySize = ImVec2(1024.0f, 768.0f);
            io.DeltaTime = 1.0f / 60.0f;
            if (!io.Fonts->IsBuilt()) {
                unsigned char *pixels = NULL;
                int width = 0, height = 0;
                io.Fonts->GetTexDataAsRGBA32(&pixels, &width, &height);
            }
            s_documentEpoch = 100;
            tools_string_copy(s_savePath, sizeof(s_savePath), tempDoc);
            ImGuiID oldWidgetId = 0;
            ImGuiID newWidgetId = 0;
            gX_I1 activeBefore = 0;
            for (gX_I32 frame = 0; frame < 3; frame++) {
                ImGui::NewFrame();
                ImGui::Begin("Editor - Elements###editor_elements");
                if (frame == 1) ImGui::SetKeyboardFocusHere();
                ImGui::PushID((int)s_documentEpoch);
                ImGui::InputText("save path", s_savePath, sizeof(s_savePath));
                if (frame == 0) oldWidgetId = ImGui::GetItemID();
                if (frame == 2)
                    activeBefore = ImGui::IsItemActive() || ImGui::IsAnyItemActive();
                ImGui::PopID();
                ImGui::End();
                ImGui::Render();
            }
            tools_advance_document_epoch();
            s_savePath[0] = '\0';
            ImGui::NewFrame();
            ImGui::Begin("Editor - Elements###editor_elements");
            ImGui::PushID((int)s_documentEpoch);
            ImGui::InputText("save path", s_savePath, sizeof(s_savePath));
            newWidgetId = ImGui::GetItemID();
            gX_I1 activeAfter = ImGui::IsItemActive() || ImGui::IsAnyItemActive();
            ImGui::PopID();
            ImGui::End();
            ImGui::Render();
            if (!activeBefore || activeAfter || s_savePath[0]
                || oldWidgetId == 0 || oldWidgetId == newWidgetId) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: doc widget epoch active=%d/%d path=%d ids=%u/%u",
                    (gX_I32)activeBefore, (gX_I32)activeAfter,
                    s_savePath[0] ? 1 : 0, (unsigned)oldWidgetId,
                    (unsigned)newWidgetId);
                errors++;
            }

            gX_I8 foreignText[64];
            tools_string_copy(foreignText, sizeof(foreignText),
                (const gX_I8 *)"keep-foreign");
            gX_I1 foreignActiveBefore = 0;
            for (gX_I32 frame = 0; frame < 3; frame++) {
                ImGui::NewFrame();
                ImGui::Begin("Foreign tool###foreign_doc");
                if (frame == 1) ImGui::SetKeyboardFocusHere();
                ImGui::InputText("path", foreignText, sizeof(foreignText));
                if (frame == 2)
                    foreignActiveBefore = ImGui::IsItemActive()
                        || ImGui::IsAnyItemActive();
                ImGui::End();
                ImGui::Render();
            }
            tools_advance_document_epoch();
            ImGui::NewFrame();
            ImGui::Begin("Foreign tool###foreign_doc");
            ImGui::InputText("path", foreignText, sizeof(foreignText));
            gX_I1 foreignActiveAfter = ImGui::IsItemActive()
                || ImGui::IsAnyItemActive();
            ImGui::End();
            ImGui::Render();
            if (!foreignActiveBefore || !foreignActiveAfter
                || strcmp((const char *)foreignText, "keep-foreign") != 0) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: foreign active input disturbed active=%d/%d text=%s",
                    (gX_I32)foreignActiveBefore, (gX_I32)foreignActiveAfter,
                    (const char *)foreignText);
                errors++;
            }

            ImGui::NewFrame();
            ImGui::Begin("Editor - Elements###editor_elements");
            ImGui::OpenPopup("Confirm overwrite");
            if (ImGui::BeginPopupModal("Confirm overwrite", NULL,
                    ImGuiWindowFlags_AlwaysAutoResize)) {
                ImGui::Text("Overwrite existing file?");
                ImGui::EndPopup();
            }
            ImGui::End();
            ImGui::Render();
            ImGui::NewFrame();
            ImGui::Begin("Editor - Elements###editor_elements");
            gX_I1 modalOpenBefore = ImGui::BeginPopupModal("Confirm overwrite", NULL,
                ImGuiWindowFlags_AlwaysAutoResize);
            if (modalOpenBefore) ImGui::EndPopup();
            ImGui::End();
            ImGui::Render();
            tools_advance_document_epoch();
            ImGui::NewFrame();
            ImGui::Begin("Editor - Elements###editor_elements");
            gX_I1 modalOpenAfter = ImGui::BeginPopupModal("Confirm overwrite", NULL,
                ImGuiWindowFlags_AlwaysAutoResize);
            if (modalOpenAfter) ImGui::EndPopup();
            ImGui::End();
            ImGui::Render();
            if (!modalOpenBefore || modalOpenAfter) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: editor modal epoch open=%d/%d",
                    (gX_I32)modalOpenBefore, (gX_I32)modalOpenAfter);
                errors++;
            }

            tools_string_copy(s_markupPath, sizeof(s_markupPath), emptyDoc);
            tools_string_copy(s_savePath, sizeof(s_savePath), tempDoc);
            s_confirmOverwrite = 0;
            tools_clear_overwrite_modal();
            tools_save_request();
            if (!s_confirmOverwrite || !s_overwriteDestination[0]
                || strcmp((const char *)s_overwriteDestination,
                    (const char *)tempDoc) != 0
                || s_overwriteEpoch != s_documentEpoch) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: genuine overwrite request capture missing confirm=%d dest=%s",
                    (gX_I32)s_confirmOverwrite,
                    (const char *)s_overwriteDestination);
                errors++;
            }
            ImGui::NewFrame();
            ImGui::Begin("##modalhost");
            tools_draw_modals();
            ImGui::End();
            ImGui::Render();
            ImGui::NewFrame();
            ImGui::Begin("##modalhost");
            gX_I1 saveModalBefore = ImGui::BeginPopupModal("Confirm overwrite", NULL,
                ImGuiWindowFlags_AlwaysAutoResize);
            if (saveModalBefore) ImGui::EndPopup();
            ImGui::End();
            ImGui::Render();
            tools_advance_document_epoch();
            ImGui::NewFrame();
            ImGui::Begin("##modalhost");
            gX_I1 saveModalAfter = ImGui::BeginPopupModal("Confirm overwrite", NULL,
                ImGuiWindowFlags_AlwaysAutoResize);
            if (saveModalAfter) ImGui::EndPopup();
            ImGui::End();
            ImGui::Render();
            if (!saveModalBefore || saveModalAfter
                || s_confirmOverwrite || s_overwriteDestination[0]) {
                gX_TraceLog(gX_LOG_INFO,
                    "RELOAD CAPTURE FAIL: genuine overwrite modal epoch open=%d/%d dest=%d",
                    (gX_I32)saveModalBefore, (gX_I32)saveModalAfter,
                    s_overwriteDestination[0] ? 1 : 0);
                errors++;
            }
            s_markupPath[0] = '\0';
            s_savePath[0] = '\0';
        }

        // terminal close cancels pending deferred startup and does not resurrect old path
        gX_Tools_Test_ScheduleDeferredEditorOpen(tempDoc);
        if (!gX_Tools_Test_DeferredEditorOpenPending()) errors++;
        gX_Tools_Close_Runtime();
        if (gX_Tools_Test_DeferredEditorOpenPending()) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: terminal close kept deferred open");
            errors++;
        }
        gX_Tools_Editor_DeferredOpen();
        if (gX_Tools_Test_DeferredEditorOpenPending()
            || strcmp((const char *)s_markupPath, (const char *)tempDoc) == 0) {
            gX_TraceLog(gX_LOG_INFO, "RELOAD CAPTURE FAIL: stale deferred open revived after close");
            errors++;
        }
    }

    if (gui.canvases.data) {
        gX_GUI_Canvas *cs = (gX_GUI_Canvas *)gui.canvases.data;
        for (gX_U32 i = 0; i < gui.canvases.amount; i++) {
            if (gui.canvases.meta && gui.canvases.meta[i].USED) {
                cs[i].buffer.loadingState.loaded = false;
                gX_GUI_Canvas_Unload(&cs[i]);
            }
        }
        gX_Heap_DeInit(&gui.canvases);
    }
    gX_Heap_Zero(&gui.canvases);
    gui.canvases = savedCanvases;
    tools_history_clear();
    memcpy(s_undo, savedUndo, sizeof(s_undo));
    memcpy(s_redo, savedRedo, sizeof(s_redo));
    s_undoHead = savedUndoHead;
    s_undoCount = savedUndoCount;
    s_redoHead = savedRedoHead;
    s_redoCount = savedRedoCount;
    s_targetCanvas = savedTarget;
    s_selection = savedSelection;
    s_pendingSelect = savedPendingSelect;
    s_dragMode = savedDragMode;
    s_dragSel = savedDragSel;
    s_dragStartMouse = savedDragStartMouse;
    s_dragStartRect = savedDragStartRect;
    s_dragMoved = savedDragMoved;
    s_dragUndoPushed = savedDragUndoPushed;
    s_canvasArmed = savedArmed;
    s_pressCaptured = savedPress;
    s_canvasUnlocked = savedUnlocked;
    s_guiDirty = savedDirty;
    s_editorOpened = savedOpened;
    s_viewSaved = savedViewSaved;
    s_viewCanvasGeneration = savedViewGeneration;
    s_savedCanvasOffset = savedSavedOffset;
    s_savedCanvasScale = savedSavedScale;
    s_viewZoom = savedZoom;
    s_viewPan = savedPan;
    s_panOwned = savedPanOwned;
    s_panMoved = savedPanMoved;
    if (s_soloStash && s_soloStash != savedSoloStash) free(s_soloStash);
    s_soloOn = savedSoloOn;
    s_soloStash = savedSoloStash;
    s_soloAmount = savedSoloAmount;
    s_soloSel = savedSoloSel;
    s_soloCanvas = savedSoloCanvas;
    s_soloCanvasGeneration = savedSoloCanvasGeneration;
    s_reloadPendingCanvas = savedReloadCanvas;
    s_reloadBaseGeneration = savedReloadGeneration;
    s_reloadConfirmed = savedReloadConfirmed;
    s_reloadConfirmedGeneration = savedReloadConfirmedGeneration;
    s_documentAuthored = savedDocumentAuthored;
    s_reloadRequireSource = savedReloadRequireSource;
    memcpy(s_reloadSourcePath, savedReloadSourcePath, sizeof(s_reloadSourcePath));
    s_reloadSourceChecked = savedReloadSourceChecked;
    s_reloadSourceMatched = savedReloadSourceMatched;
    s_reloadSourceGeneration = savedReloadSourceGeneration;
    s_openDocumentPending = savedOpenDocumentPending;
    s_openDocumentExpectedTemplate = savedOpenDocumentExpectedTemplate;
    s_initialBuildGeneration = savedInitialBuildGeneration;
    s_initialBuildCanvas = savedInitialBuildCanvas;
    s_pendingAdd = savedPendingAdd;
    s_pendingRemove = savedPendingRemove;
    s_pendingUndo = savedPendingUndo;
    s_pendingRedo = savedPendingRedo;
    s_confirmRemove = savedConfirmRemove;
    s_propertyEditGesture = savedPropertyGesture;
    s_paintedValid = savedPaintedValid;
    s_paintedHandle = savedPaintedHandle;
    s_paintedVisual = savedPaintedVisual;
    memcpy(s_markupPath, savedMarkupPath, sizeof(s_markupPath));
    memcpy(s_savePath, savedSavePath, sizeof(s_savePath));
    memcpy(s_pendingSave, savedPendingSave, sizeof(s_pendingSave));
    memcpy(s_saveError, savedSaveError, sizeof(s_saveError));
    memcpy(s_overwriteDestination, savedOverwriteDestination,
        sizeof(s_overwriteDestination));
    s_overwriteEpoch = savedOverwriteEpoch;
    s_documentEpoch = savedDocumentEpoch;
    s_confirmOverwrite = savedConfirmOverwrite;
    s_saveErrorOpen = savedSaveErrorOpen;
    gui.refresh = savedGuiRefresh;
    gui.state.SHOW_MSG = savedToastShow;
    memcpy(gui.state.toastMessage, savedToastMessage, sizeof(savedToastMessage));
    *gX_Tools_RuntimeEditorFlag() = savedRuntime;
    maindata.frameCount = savedFrameCount;
    maindata.masterIndex = savedMasterIndex;
    maindata.screenWidth = savedScreenW;
    maindata.screenHeight = savedScreenH;
    gui.viewportBox = savedViewportBox;
    gui.viewportRightInset = savedRightInset;
    gui.viewportLeftInset = savedLeftInset;
    gui.viewportTopInset = savedTopInset;
    gui.transition = savedTransition;
    settings.edTourSeen = savedEdTourSeen;
    s_snapOn = savedSnapOn;
    s_gridOn = savedGridOn;
    s_overlayOn = savedOverlayOn;
    s_treeTraced = savedTreeTraced;
    s_helpOpen = savedHelpOpen;
    s_tourStep = savedTourStep;
    s_addTypeIdx = savedAddTypeIdx;
    memcpy(s_treeFilter, savedTreeFilter, sizeof(s_treeFilter));
    gX_GUI_Markup_TestRestoreTemplateState(savedTemplatePath,
        savedTemplateMtime, savedTemplateCounter, savedTemplatePresent);
    gX_EditorHost_SetOpen(savedHostOpen);
    input.mouse.coord = savedMouse;
    input.mouse.coordPrev = savedMousePrev;
    input.mouse.leftButton.DOWN = savedLeftDown;
    input.mouse.leftButton.PRESSED = savedLeftPressed;
    input.mouse.leftButton.RELEASED = savedLeftReleased;
    input.mouse.leftButton.UP = savedLeftUp;
    input.mouse.middleButton.DOWN = savedMidDown;
    input.mouse.middleButton.PRESSED = savedMidPressed;
    input.mouse.middleButton.RELEASED = savedMidReleased;
    input.mouse.middleButton.UP = savedMidUp;
    if (tempWritten) {
        remove((const char *)tempDoc);
        remove((const char *)emptyDoc);
    }
    ImGui::DestroyContext(testContext);
    ImGui::SetCurrentContext(previousContext);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "EDITOR RELOAD CAPTURE tests: all passed");
    return errors;
}

#endif

//=============================================================================
// entry
//=============================================================================

extern "C" gX_I1 gX_Tools_Editor_Open(gX_I32 canvasIndex, const gX_I8 *markupPath, gX_I1 authoredAttachment);
extern "C" gX_I1 gX_Tools_Editor_Open(gX_I32 canvasIndex, const gX_I8 *markupPath, gX_I1 authoredAttachment) {
    if (!tools_retarget_canvas(canvasIndex)) {
        gX_TraceLog(gX_LOG_WARNING,
            "EDITOR: open rejected invalid canvas target %d", canvasIndex);
        return 0;
    }
    s_treeTraced = 0;
    s_editorOpened = 1;
    s_documentAuthored = authoredAttachment ? 1 : 0;
    tools_clear_initial_build();
    {
        gX_GUI_Canvas *target = tools_live_canvas(canvasIndex);
        gX_U32 liveElements = 0;
        if (target) {
            if (target->elements.meta) {
                for (gX_U32 i = 0; i < target->elements.amount; i++)
                    if (target->elements.meta[i].USED) liveElements++;
            } else {
                liveElements = target->elements.amount;
            }
        }
        if (target && liveElements == 0 && markupPath && markupPath[0]) {
            if (!authoredAttachment) {
                s_openDocumentPending = 1;
                s_openDocumentExpectedTemplate = -1;
            } else {
                gX_I1 establishedEmpty = 0;
                gX_Markup initial = {0};
                gX_I1 loaded = gX_GUI_Markup_Load(&initial, markupPath) == 0 ? 1 : 0;
                if (loaded) {
                    gX_U32 used = 0;
                    if (initial.elements.meta) {
                        for (gX_U32 i = 0; i < initial.elements.amount; i++)
                            if (initial.elements.meta[i].USED) used++;
                    }
                    establishedEmpty = (used == 0
                        && target->templateID == GX_GUI_TEMPLATE_MARKUP) ? 1 : 0;
                }
                gX_GUI_Markup_Clear(&initial);
                if (!establishedEmpty) {
                    s_openDocumentPending = 1;
                    s_openDocumentExpectedTemplate = GX_GUI_TEMPLATE_MARKUP;
                }
            }
        }
    }
    s_reloadPendingCanvas = -1;
    tools_test_replace_reset();
    s_guiDirty = 0;
    gX_GUI_Viewport_SetRightInset(340.0f);
    s_propertyEditGesture = 0;
    s_canvasArmed = 0;
    s_dragMode = 0;
    s_dragSel = -1;
    s_dragMoved = 0;
    s_dragUndoPushed = 0;
    s_canvasUnlocked = 0;
    s_viewZoom = 1.0f;
    s_viewPan = (gX_F32v2){0.0f, 0.0f};
    s_panOwned = 0;
    s_panMoved = 0;
    {
        const char *unlockEnv = getenv("GX_TOOLS_CANVAS_UNLOCK");
        if (unlockEnv && unlockEnv[0] == '1') s_canvasUnlocked = 1;
        const char *gridEnv = getenv("GX_TOOLS_GRID");
        if (gridEnv && gridEnv[0] == '0') s_gridOn = 0;
        const char *zoomEnv = getenv("GX_TOOLS_VIEW_ZOOM");
        if (zoomEnv && zoomEnv[0]) {
            gX_F32 zoom = (gX_F32)atof(zoomEnv);
            if (zoom >= 0.5f && zoom <= 4.0f) s_viewZoom = zoom;
        }
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: canvas locked=%d zoom=%.2f",
            !s_canvasUnlocked, s_viewZoom);
    }
    if (markupPath && markupPath[0]) {
        strncpy(s_markupPath, markupPath, sizeof(s_markupPath) - 1);
        strncpy(s_savePath, markupPath, sizeof(s_savePath) - 1);
    }
    //opencode: headless hooks — GX_TOOLS_SELECT=<idx> pre-selects an element
    //   (capture verification of the property panel), GX_TOOLS_SAVE=1 writes
    //   the snapshot once at open (round-trip verification)
    {
        const char *selEnv = getenv("GX_TOOLS_SELECT");
        if (selEnv && selEnv[0]) s_pendingSelect = atoi(selEnv);
        //opencode: v0.6.6 — GX_TOOLS_FILTER=<text> presets the tree search
        //   (automation/screenshots; same pattern as SELECT/SAVE).
        //opencode: GX_TOOLS_SOLO=1 starts with isolate-selection on
        //   (headless verification of solo rendering).
        const char *soloEnv = getenv("GX_TOOLS_SOLO");
        if (soloEnv && soloEnv[0] == '1') s_soloOn = 1;
        const char *fltEnv = getenv("GX_TOOLS_FILTER");
        if (fltEnv) {
            strncpy(s_treeFilter, fltEnv, sizeof(s_treeFilter) - 1);
            s_treeFilter[sizeof(s_treeFilter) - 1] = '\0';
        }
        //opencode: v0.6.7 — structural automation DEFERRED (canvas is
        //   empty at Open; scene builds it later). Stored here, applied on
        //   the first Draw frame with elements (with SAVE, below).
        const char *addEnv = getenv("GX_TOOLS_ADD");
        if (addEnv && addEnv[0]) s_pendingAdd = atoi(addEnv);
        else s_pendingAdd = -1;
        const char *rmEnv = getenv("GX_TOOLS_REMOVE");
        if (rmEnv && rmEnv[0]) s_pendingRemove = atoi(rmEnv);
        else s_pendingRemove = -1;
        const char *unEnv = getenv("GX_TOOLS_UNDO");
        s_pendingUndo = (unEnv && unEnv[0]) ? atoi(unEnv) : 0;
        const char *reEnv = getenv("GX_TOOLS_REDO");
        s_pendingRedo = (reEnv && reEnv[0]) ? atoi(reEnv) : 0;
        const char *saveEnv = getenv("GX_TOOLS_SAVE");
        if (saveEnv && saveEnv[0]) {
            //opencode: deferred — the markup canvas is still empty at Open
            //   (scene respond builds it later); save on the first Draw frame
            //   that has elements
            strncpy(s_pendingSave, saveEnv, sizeof(s_pendingSave) - 1);
        }
    }
    gX_TraceLog(gX_LOG_INFO, "Tools: GUI editor open — canvas %i, markup '%s'",
        canvasIndex, markupPath ? markupPath : "(none)");
    {
        gX_GUI_Canvas *c0 = tools_live_canvas(s_targetCanvas);
        if (c0) gX_TraceLog(gX_LOG_INFO, "Tools: canvas %i holds %u elements after open hooks", s_targetCanvas, c0->elements.amount);
    }
    //opencode: GX_TOUR=0 suppresses auto-tour (clean headless captures).
    //ai: GX_TOUR=force makes onboarding coverage independent of saved state.
    {
        const char *tEnv = getenv("GX_TOUR");
        if (tEnv && strcmp(tEnv, "force") == 0) s_tourStep = 0;
        else if ((!tEnv || tEnv[0] != '0') && !settings.edTourSeen) s_tourStep = 0;
        if (s_tourStep >= 0) {
            gX_TraceLog(gX_LOG_INFO, "Tools: editor tour opened step=%i", s_tourStep);
        }
    }
    return 1;
}

//ai: v0.44.1 — the tour card is centered, so its copy is centered line by
//   line instead of leaving left-aligned text in a centered card.
static gX_I0 tools_tour_center_text(const gX_I8 *text) {
    const gX_I8 *line = text;
    while (line && *line) {
        const gX_I8 *end = strchr((const char *)line, '\n');
        gX_I32 length = end ? (gX_I32)(end - line) : (gX_I32)strlen((const char *)line);
        if (length >= 256) length = 255;
        gX_I8 buffer[256];
        memcpy(buffer, line, (size_t)length);
        buffer[length] = '\0';
        gX_F32 width = ImGui::CalcTextSize((const char *)buffer).x;
        gX_F32 available = ImGui::GetContentRegionAvail().x;
        if (width < available) {
            ImGui::SetCursorPosX(ImGui::GetCursorPosX()
                + (available - width) * 0.5f);
        }
        ImGui::TextUnformatted((const char *)buffer);
        line = end ? end + 1 : NULL;
    }
}

extern "C" gX_I0 gX_Tools_Editor_DeferredOpen(gX_I0);
extern "C" gX_I0 gX_Tools_Editor_Draw(gX_I0);
extern "C" gX_I0 gX_Tools_Editor_Draw(gX_I0) {
    //[ai: idea=GX-I297, reason="closed GUI editor chrome stops drawing even on the playground scene"]
    if (!*gX_Tools_RuntimeEditorFlag()) {
        s_propertyEditGesture = 0;
        return;
    }
    gX_Tools_Editor_DeferredOpen();
    if (!s_editorOpened) {
        ImGui::SetNextWindowPos(ImVec2(40.0f, 80.0f), ImGuiCond_FirstUseEver);
        if (ImGui::Begin("Editor - Waiting###editor_waiting", NULL,
                ImGuiWindowFlags_AlwaysAutoResize | ImGuiWindowFlags_NoSavedSettings)) {
            ImGui::TextWrapped("Waiting for the authored markup document build before enabling editing.");
            if (ImGui::Button("Close editor")) gX_Tools_RequestClose();
        }
        ImGui::End();
        return;
    }
    gX_GUI_Canvas *canvas = tools_live_canvas(s_targetCanvas);
    tools_sync_target_canvas(canvas);
    if (canvas) tools_capture_painted_selection(canvas);
    else s_paintedValid = 0;
    if (s_editorOpened && canvas) {
        tools_history_ensure(canvas);
    }
    if (s_editorOpened && canvas && tools_live_element_count(canvas) > 0
        && !s_treeTraced) {
        gX_U32 named = 0;
        gX_U32 labeled = 0;
        gX_U32 used = 0;
        const gX_I8 *first = (const gX_I8 *)"(none)";
        gX_GUI_Element *elements = (gX_GUI_Element *)canvas->elements.data;
        for (gX_U32 ei = 0; ei < canvas->elements.amount; ei++) {
            if (canvas->elements.meta && !canvas->elements.meta[ei].USED) continue;
            used++;
            if (!first[0] || strcmp((const char *)first, "(none)") == 0)
                first = elements[ei].name[0] ? elements[ei].name : first;
            if (elements[ei].name[0]
                && strcmp(elements[ei].name, "unnamed") != 0) {
                named++;
                labeled++;
            } else if (elements[ei].texts.amount > 0
                && elements[ei].texts.data) {
                const gX_GUI_Element_Text *text =
                    (const gX_GUI_Element_Text *)elements[ei].texts.data;
                if (text->text[0]) labeled++;
            }
        }
        gX_TraceLog(gX_LOG_INFO,
            "GUI_EDITOR_TREE: canvas=%d elements=%u named=%u labeled=%u first=%s",
            s_targetCanvas, used, named, labeled,
            (const char *)first);
        s_treeTraced = 1;
    }

    tools_apply_deferred_hooks(canvas);

    //opencode: undo/redo hotkeys (property edits capture per-widget history)
    gX_I1 modalOwned = gX_EditorInput_ModalOwned();
    gX_I1 popupOwned = gX_EditorInput_PopupOwned();
    {
        ImGuiIO &io = ImGui::GetIO();
        //[ai: idea=GX-I299, reason="editor shortcuts yield to foreign modals and ordinary ImGui popups"]
        if (!io.WantTextInput && !popupOwned) {
            if (io.KeyCtrl && ImGui::IsKeyPressed(ImGuiKey_Z)) {
                if (io.KeyShift) tools_redo_pop(canvas);
                else tools_undo_pop(canvas);
            }
            if (io.KeyCtrl && ImGui::IsKeyPressed(ImGuiKey_Y)) tools_redo_pop(canvas);
        }
        //opencode: v0.6.6 — shortcuts (skipped only while actually typing in a
        //   text field; ImGui keyboard navigation otherwise swallows every
        //   editor shortcut even when no text entry is active).
        if (canvas && !io.WantTextInput && !popupOwned) {
            gX_I32 selectionIndex = tools_selection_index(canvas);
            gX_I1 hasSel = selectionIndex >= 0;
            if (ImGui::IsKeyPressed(ImGuiKey_Delete) && hasSel) s_confirmRemove = 1;
            if (io.KeyCtrl && ImGui::IsKeyPressed(ImGuiKey_D) && hasSel) {
                tools_duplicate_element(selectionIndex);
            }
            if (io.KeyCtrl && ImGui::IsKeyPressed(ImGuiKey_S)) {
                tools_save_request();
            }
            if (hasSel && !ImGui::IsAnyItemActive()) {
                gX_F32 step = io.KeyShift ? 8.0f : 1.0f;
                gX_I1 left = ImGui::IsKeyPressed(ImGuiKey_LeftArrow);
                gX_I1 right = ImGui::IsKeyPressed(ImGuiKey_RightArrow);
                gX_I1 up = ImGui::IsKeyPressed(ImGuiKey_UpArrow);
                gX_I1 down = ImGui::IsKeyPressed(ImGuiKey_DownArrow);
                gX_GUI_Element *el = tools_selection_resolve(canvas);
                if (el && (left || right || up || down)) {
                    gX_Rectangle next = el->rect;
                    if (left) next.x -= step;
                    if (right) next.x += step;
                    if (up) next.y -= step;
                    if (down) next.y += step;
                    if (next.x != el->rect.x || next.y != el->rect.y
                        || next.width != el->rect.width
                        || next.height != el->rect.height) {
                        tools_undo_push(canvas);
                        el->rect = next;
                        tools_mark_dirty();
                    }
                    //ai: GUI-M1 — moving a live element does not require a
                    //   template rebuild; requesting one cleared the
                    //   canvas before the next Save.
                }
            }
            if (ImGui::IsKeyPressed(ImGuiKey_F1)) {
                s_helpOpen = !s_helpOpen;
                gX_TraceLog(gX_LOG_INFO, "Tools: editor guide %s",
                    s_helpOpen ? "opened" : "closed");
            }
        }
    }
    //opencode: v0.6.3 — studio layout. Fixed side panels leave the canvas
    //   viewport (fullscreen behind) clear in the center. FirstUseEver so a
    //   user arrangement persists via imgui.ini; headless has none.
    //opencode: v0.6.9 — docked geometry uses synchronous maindata window
    //   dims (backend DisplaySize flaps across resize events, jumping panels).
    //   Overlay keeps live DisplaySize (window static there).
    gX_F32 scrW, scrH;
    if (gui.viewportDocked) {
        scrW = (gX_F32)maindata.windowWidth;
        scrH = (gX_F32)maindata.windowHeight;
    } else {
        scrW = ImGui::GetIO().DisplaySize.x;
        scrH = ImGui::GetIO().DisplaySize.y;
    }
    if (scrW <= 0) scrW = (gX_F32)maindata.screenWidth;
    if (scrH <= 0) scrH = (gX_F32)maindata.screenHeight;
    //opencode: v0.6.9 Phase B — dock geometry (slim panels in margins when
    //   docked; overlay sizes otherwise). Margins from live viewport.
    gX_F32 dockL = 0, dockR = 0;
    gX_I1 docked = gui.viewportDocked;
    if (docked) {
        dockL = gui.viewportBox.x;
        dockR = scrW - (gui.viewportBox.x + gui.viewportBox.width);
        if (dockL < 160) dockL = 160;
        if (dockR < 160) dockR = 160;
    }
    gX_F32 leftW = docked ? dockL : 300.0f;
    gX_F32 rightW = docked ? dockR : 340.0f;
    gX_F32 rightTarget = 340.0f;
    //[ai: idea=GX-I300, reason="reserve the right inspector width so docked Properties never covers the scene"]
    gX_GUI_Viewport_SetRightInset(rightTarget);
    if (docked) {
        dockL = gui.viewportBox.x;
        dockR = scrW - (gui.viewportBox.x + gui.viewportBox.width);
        if (dockL < 160) dockL = 160;
        if (dockR < 160) dockR = 160;
        leftW = dockL;
        rightW = dockR;
    }
    //opencode: docked panels pin every frame (a mid-run widen races
    //   FirstUseEver, misplacing them); overlay stays user-movable.
    ImGuiCond dockCond = docked ? ImGuiCond_Always : ImGuiCond_FirstUseEver;
    //opencode: dock hardening — on the docked->overlay falling edge (user
    //   shrank under margins) snap panels into view once; without this
    //   they keep stale pinned coords off-window (FirstUseEver won't move
    //   an existing window). Clears after two frames (then user-movable).
    static gX_I1 s_prevDocked = 0;
    static gX_I32 s_snapFrames = 0;
    if (s_prevDocked && !docked) s_snapFrames = 2;
    s_prevDocked = docked ? 1 : 0;
    if (s_snapFrames > 0) {
        dockCond = ImGuiCond_Always;
        s_snapFrames--;
    }

    //opencode: menu bar — File (save/reload), Edit (undo/redo), View
    //   (snap/overlay), Canvas (retarget). Deterministic, always on top.
    if (ImGui::BeginMainMenuBar()) {
        //opencode: keep accessibility preferences available in the markup editor.
        if (!modalOwned) gX_Tools_ImGui_AccessibilityMenu();
        if (ImGui::BeginMenu("File", !modalOwned)) {
            if (ImGui::MenuItem("Save markup") && canvas)
                tools_save_request();
            if (ImGui::MenuItem("Reload canvas") && canvas) {
                if (s_guiDirty) {
                    gX_TraceLog(gX_LOG_WARNING, "Tools: reload blocked=dirty");
                    gX_EditorHost_CloseDecision((const gX_I8 *)"GUI editor");
                } else {
                    tools_reload_target_canvas(canvas);
                }
            }
            if (ImGui::MenuItem("Close editor")) {
                gX_Tools_RequestClose();
            }
            ImGui::EndMenu();
        }
        //[ai: idea=GX-I299, reason="the visible host menu owns Undo/Redo while open"]
        if (!gX_EditorHost_IsOpen() && ImGui::BeginMenu("Edit", !modalOwned)) {
            if (ImGui::MenuItem("Undo", "Ctrl+Z")) tools_undo_pop(canvas);
            if (ImGui::MenuItem("Redo", "Ctrl+Y")) tools_redo_pop(canvas);
            ImGui::EndMenu();
        }
        if (ImGui::BeginMenu("View", !modalOwned)) {
            bool sn = s_snapOn != 0;
            if (ImGui::Checkbox("Snap 8px", &sn)) s_snapOn = sn ? 1 : 0;
            bool gr = s_gridOn != 0;
            if (ImGui::Checkbox("Grid 8px", &gr)) s_gridOn = gr ? 1 : 0;
            bool ov = s_overlayOn != 0;
            if (ImGui::Checkbox("Selection overlay", &ov)) s_overlayOn = ov ? 1 : 0;
            bool so = s_soloOn != 0;
            if (ImGui::Checkbox("Isolate selection", &so)) {
                s_soloOn = so ? 1 : 0;
                if (!s_soloOn) tools_solo_restore(tools_live_canvas(s_targetCanvas));
            }
            ImGui::EndMenu();
        }
        if (ImGui::BeginMenu("Canvas", !modalOwned)) {
            gX_I32 targetEdit = s_targetCanvas;
            if (ImGui::InputInt("target", &targetEdit)
                && targetEdit != s_targetCanvas) {
                if (!tools_retarget_canvas(targetEdit)) {
                    gX_TraceLog(gX_LOG_WARNING,
                        "EDITOR: rejected canvas retarget %d (keeping %d)",
                        targetEdit, s_targetCanvas);
                }
            }
            canvas = tools_live_canvas(s_targetCanvas);
            if (canvas) ImGui::TextDisabled("%u elements", canvas->elements.amount);
            else ImGui::TextDisabled("(missing)");
            ImGui::EndMenu();
        }
        if (ImGui::BeginMenu("Help", !modalOwned)) {
            bool hlp = s_helpOpen != 0;
            if (ImGui::Checkbox("Editor guide (F1)", &hlp)) s_helpOpen = hlp ? 1 : 0;
            if (ImGui::MenuItem("Restart tour")) s_tourStep = 0;
            ImGui::EndMenu();
        }
        ImGui::EndMainMenuBar();
    }
    if (!*gX_Tools_RuntimeEditorFlag()) return;
    gX_F32 menuH = ImGui::GetFrameHeight();
    //ai: GUI-M4 — the status strip must grow with the scaled font; a fixed
    //   28px row clipped the 175% text.
    gX_F32 statusH = ImGui::GetTextLineHeightWithSpacing()
        + ImGui::GetStyle().WindowPadding.y * 2.0f + 2.0f;

    //opencode: LEFT — element tree + add/remove/duplicate + save path
    //ai: docked titles shorten when the live font/width cannot fit them, so
    //   175% scale does not clip the panel name. ### keeps the window ID stable.
    const char *leftTitle = "Editor - Elements###editor_elements";
    if (docked && ImGui::CalcTextSize("Editor - Elements").x + 48.0f > leftW)
        leftTitle = "Elements###editor_elements";
    ImGui::SetNextWindowPos(ImVec2(0, menuH), dockCond);
    ImGui::SetNextWindowSize(ImVec2(leftW, scrH - menuH - statusH), dockCond);
    ImGui::PushItemWidth(-FLT_MIN);
    bool edOpen = (*gX_Tools_RuntimeEditorFlag()) != 0;
    if (ImGui::Begin(leftTitle, &edOpen)) {
        ImGui::PushID((int)s_documentEpoch);
        ImGui::BeginDisabled(modalOwned);
        //opencode: hint-inside (slim dock clipped the "search" label).
        ImGui::InputTextWithHint("##elfilter", "search elements", s_treeFilter, sizeof(s_treeFilter));
        //opencode: v0.6.7 — canvas tabs (switch target without the menu).
        //opencode: existing canvases only (missing slots hidden; keeps
        //   the row inside the 300px panel).
        if (docked) {
            //opencode: compact canvas switch (fits slim dock).
            gX_I8 ccLbl[64];
            snprintf(ccLbl, sizeof(ccLbl), "canvas %i", s_targetCanvas);
            if (ImGui::BeginCombo("canvas", ccLbl)) {
                for (gX_I32 ci = 0; ci < 8; ci++) {
                    gX_GUI_Canvas *cc = tools_live_canvas(ci);
                    if (!cc) continue;
                    gX_U32 used = 0;
                    for (gX_U32 bi = 0; bi < cc->elements.amount; bi++)
                        if (cc->elements.meta[bi].USED) used++;
                    snprintf(ccLbl, sizeof(ccLbl), "%i (%u els)", ci, used);
                    if (ImGui::Selectable(ccLbl, ci == s_targetCanvas)) {
                        if (ci != s_targetCanvas) {
                            if (!tools_retarget_canvas(ci)) continue;
                        } else {
                            tools_selection_clear();
                            tools_edit_lock_set(s_targetCanvas);
                        }
                        canvas = tools_live_canvas(s_targetCanvas);
                    }
                }
                ImGui::EndCombo();
            }
        } else {
                gX_I1 firstTab = 1;
        for (gX_I32 ci = 0; ci < 8; ci++) {
            gX_GUI_Canvas *cc = tools_live_canvas(ci);
            if (!cc) continue;
            gX_U32 used = 0;
            for (gX_U32 bi = 0; bi < cc->elements.amount; bi++)
                if (cc->elements.meta[bi].USED) used++;
            gX_I8 tabLbl[32];
            snprintf(tabLbl, sizeof(tabLbl), "%i (%u)", ci, used);
            if (!firstTab) ImGui::SameLine();
            firstTab = 0;
            if (ImGui::SmallButton(tabLbl)) {
                if (ci != s_targetCanvas) {
                    if (!tools_retarget_canvas(ci)) continue;
                } else {
                    tools_selection_clear();
                    tools_edit_lock_set(s_targetCanvas);
                }
                canvas = tools_live_canvas(s_targetCanvas);
            }
            if (ImGui::IsItemHovered())
                ImGui::SetTooltip("Target canvas %i%s", ci, cc ? "" : " (missing)");
        }
            //opencode: tabs carry no selected highlight — keep the one place
            //   that names the target (docked mode shows it in the combo).
            ImGui::Text("Target canvas: %i", s_targetCanvas);
        } // !docked (tabs row)
        //opencode: the canvas combo above already shows the target — the
        //   duplicate line only restated it (editor audit).
        const gX_I8 *markupName = s_markupPath[0] ? s_markupPath : "(none)";
        if (s_markupPath[0]) {
            const gX_I8 *slash = (const gX_I8 *)strrchr((const char *)s_markupPath, '/');
            if (slash) markupName = slash + 1;
        }
        ImGui::Text("Markup: %s%s", markupName, s_guiDirty ? " (edited)" : "");
        if (s_markupPath[0]) ImGui::SetItemTooltip("%s", s_markupPath);
        if (canvas) {
            ImGui::Text("Elements: %u", canvas->elements.amount);
            tools_panel_toolbar(canvas);
            tools_panel_tree(canvas);
            tools_panel_actions();
        }
        ImGui::EndDisabled();
        ImGui::PopID();
    }
    ImGui::End();
    ImGui::PopItemWidth();

    //opencode: RIGHT — selection properties
    //ai: prefer the full inspector name when it fits; fall back to Props at
    //   high scale instead of clipping "Properti..." in a slim dock.
    const char *rightTitle = "Editor - Properties###editor_properties";
    if (docked) {
        rightTitle = (ImGui::CalcTextSize("Properties").x + 48.0f <= rightW)
            ? "Properties###editor_properties" : "Props###editor_properties";
    }
    static const gX_I8 *s_loggedLeftTitle = NULL;
    static const gX_I8 *s_loggedRightTitle = NULL;
    if (s_loggedLeftTitle != leftTitle || s_loggedRightTitle != rightTitle) {
        gX_TraceLog(gX_LOG_INFO, "GUI_EDITOR_TITLE: left=%s right=%s",
            leftTitle, rightTitle);
        s_loggedLeftTitle = leftTitle;
        s_loggedRightTitle = rightTitle;
    }
    ImGui::SetNextWindowPos(ImVec2(scrW - rightW, menuH), dockCond);
    ImGui::SetNextWindowSize(ImVec2(rightW, scrH - menuH - statusH), dockCond);
    ImGui::PushItemWidth(-FLT_MIN);
    if (ImGui::Begin(rightTitle, &edOpen)) {
        ImGui::PushID((int)s_documentEpoch);
        ImGui::BeginDisabled(modalOwned);
        if (canvas) tools_panel_properties(canvas);
        else ImGui::TextDisabled("no canvas");
        ImGui::EndDisabled();
        ImGui::PopID();
    }
    ImGui::End();
    ImGui::PopItemWidth();

    if (!edOpen) {
        //ai: a panel X must route through the same guarded terminal close as Esc and host close.
        s_propertyEditGesture = 0;
        gX_Tools_RequestClose();
        return;
    }
    //opencode: BOTTOM — status bar (pinned thin chrome)
    ImGui::SetNextWindowPos(ImVec2(0, scrH - statusH), ImGuiCond_Always);
    ImGui::SetNextWindowSize(ImVec2(scrW, statusH), ImGuiCond_Always);
    if (ImGui::Begin("##editor_status", 0,
        ImGuiWindowFlags_NoTitleBar | ImGuiWindowFlags_NoResize | ImGuiWindowFlags_NoMove |
        ImGuiWindowFlags_NoScrollbar | ImGuiWindowFlags_NoSavedSettings)) {
        const gX_I8 *selName = "";
        gX_F32 sx = 0, sy = 0, sw = 0, sh = 0;
        gX_I32 selectionIndex = tools_selection_index(canvas);
        gX_GUI_Element *el = tools_selection_resolve(canvas);
        if (el) {
            selName = el->name[0] ? el->name : "(unnamed)";
            sx = el->rect.x; sy = el->rect.y; sw = el->rect.width; sh = el->rect.height;
        }
        //opencode: state left, hint right-dim — the single mixed pipe-string
        //   read as one cryptic blob (editor audit).
        //ai: GUI-M4 — at 175% the full status line cannot fit a docked 1024
        //   window; use the compact form and only draw the hint when it fits.
        if (ImGui::GetFontSize() > 18.0f) {
            ImGui::Text("c%i | %u el | sel #%i %.20s | snap %s",
                s_targetCanvas, canvas ? canvas->elements.amount : 0,
                selectionIndex, selName, s_snapOn ? "on" : "off");
        } else {
            ImGui::Text("canvas %i | %u el | sel #%i %s @ (%.0f,%.0f) %.0fx%.0f | snap %s grid %s",
                s_targetCanvas, canvas ? canvas->elements.amount : 0, selectionIndex, selName, sx, sy, sw, sh,
                s_snapOn ? "on" : "off", s_gridOn ? "on" : "off");
        }
        {
            const gX_I8 *traceLayout = getenv("GX_TOOLS_LAYOUT_TRACE");
            if (traceLayout && traceLayout[0]) {
                ImVec2 tmin = ImGui::GetItemRectMin();
                ImVec2 tmax = ImGui::GetItemRectMax();
                ImVec2 wmin = ImGui::GetWindowPos();
                ImVec2 wmax = ImVec2(wmin.x + ImGui::GetWindowSize().x,
                    wmin.y + ImGui::GetWindowSize().y);
                gX_TraceLog(gX_LOG_INFO,
                    "EDITOR_SYSTEM: status text=%.0f,%.0f,%.0f,%.0f window=%.0f,%.0f,%.0f,%.0f",
                    tmin.x, tmin.y, tmax.x, tmax.y, wmin.x, wmin.y, wmax.x, wmax.y);
            }
        }
        if (ImGui::GetFontSize() <= 18.0f) {
            const gX_I8 *hint = "click select - drag move - handles resize - Ctrl+Z undo";
            gX_F32 hw = ImGui::CalcTextSize(hint).x + ImGui::GetStyle().ItemSpacing.x;
            gX_F32 avail = ImGui::GetContentRegionAvail().x;
            if (hw < avail) {
                ImGui::SameLine();
                ImGui::SetCursorPosX(ImGui::GetCursorPosX() + avail - hw);
                ImGui::TextDisabled("%s", hint);
            }
        }
    }
    ImGui::End();

    //opencode: direct manipulation + selection overlay (viewport interaction)
    //opencode: v0.6.6 — first-run guide (F1 toggles; open by default).
    if (s_helpOpen) {
        ImGui::SetNextWindowPos(ImVec2(scrW * 0.5f - 230, scrH * 0.5f - 180), ImGuiCond_FirstUseEver);
        ImGui::SetNextWindowSize(ImVec2(460, 360), ImGuiCond_FirstUseEver);
        bool hlp = true;
        if (ImGui::Begin("Editor guide", &hlp)) {
            ImGui::TextWrapped("1. Pick an element in the left list (or click it on canvas).");
            ImGui::TextWrapped("2. Drag to move (8px snap, View menu toggles). Grab the white squares to resize.");
            ImGui::TextWrapped("3. Recolor + tweak on the right. Sliders type numbers; colors open the picker.");
            ImGui::TextWrapped("4. Add / Duplicate / Remove below the list. Remove asks first; undo restores.");
            ImGui::TextWrapped("5. Save writes markup (nested tree/CSS/script/callbacks, overlay asks unless it is the opened file).");
            ImGui::SeparatorText("keys");
            ImGui::Text("arrows nudge (Shift = x8) - Del remove - Ctrl+D duplicate");
            ImGui::Text("Ctrl+Z / Ctrl+Y undo value edits - Ctrl+S save - Esc deselect - F1 guide");
            ImGui::SeparatorText("limits");
            ImGui::TextWrapped("Undo covers moves, edits, add/remove. Canvas edits mark it dirty; Save persists.");
        }
        ImGui::End();
        if (!hlp) s_helpOpen = 0;
    }
    //opencode: v0.6.6 — guided tour (first run). Non-modal centered
    //   card + accent highlight on the relevant panel/viewport.
    if (s_tourStep >= 0 && s_tourStep <= 4) {
        const gX_I8 *titles[5] = { "1/5 Pick", "2/5 Move", "3/5 Tweak", "4/5 Keep", "5/5 Go" };
        const gX_I8 *bodies[5] = {
            "Pick an element in the LEFT list\n(or click it on canvas). Search filters long lists.",
            "Drag it to move (8px snap, View toggles).\nWhite squares resize. Arrows nudge, Del removes.",
            "Recolor + tweak on the RIGHT.\nHover any label for plain help. Sliders type numbers.",
            "Add / Duplicate / Remove live under the list.\nCtrl+S saves the markup. Ctrl+Z undoes edits.",
            "F1 reopens the full guide anytime.\nHave fun - Esc deselects, X closes a tool.",
        };
        //opencode: highlight target per step (default studio rects; tour
        //   runs pre-drag so FirstUseEver positions hold).
        {
            ImDrawList *tdl = ImGui::GetForegroundDrawList();
            gX_F32 mH = ImGui::GetFrameHeight();
            ImVec4 hl = ImVec4(0, 0, 0, 0);
            if (s_tourStep == 0) hl = ImVec4(0, mH, 300, scrH - 28);
            else if (s_tourStep == 1) hl = ImVec4(300, mH, scrW - 340, scrH - 28);
            else if (s_tourStep == 2) hl = ImVec4(scrW - 340, mH, scrW, scrH - 28);
            else if (s_tourStep == 3) hl = ImVec4(0, scrH - 340, 300, scrH - 28);
            if (hl.z > hl.x)
                tdl->AddRect(ImVec2(hl.x, hl.y), ImVec2(hl.z, hl.w), IM_COL32(120, 180, 240, 255), 0.0f, 0, 3.0f);
        }
        //ai: the tour card scales with the tool UI; the old fixed 420x180 card
        //    clipped its text and Next/Skip row at 150-175% scale.
        gX_F32 tourScale = ImGui::GetStyle().FontScaleMain;
        if (tourScale < 1.0f) tourScale = 1.0f;
        ImVec2 tourSize(420.0f * tourScale, 180.0f * tourScale);
        gX_F32 tourY = scrH - tourSize.y - 48.0f;
        if (tourY < ImGui::GetFrameHeight() + 8.0f)
            tourY = ImGui::GetFrameHeight() + 8.0f;
        ImGui::SetNextWindowPos(ImVec2(scrW * 0.5f - tourSize.x * 0.5f,
            tourY), ImGuiCond_FirstUseEver);
        ImGui::SetNextWindowSize(tourSize, ImGuiCond_Always);
        bool tourOpen = true;
        if (ImGui::Begin("Editor tour", &tourOpen)) {
            tools_tour_center_text(titles[s_tourStep]);
            tools_tour_center_text(bodies[s_tourStep]);
            gX_F32 nextRight = 0.0f;
            gX_F32 skipRight = 0.0f;
            if (s_tourStep > 0) {
                if (ImGui::Button("Back")) s_tourStep--;
                ImGui::SameLine();
            }
            if (s_tourStep < 4) {
                if (ImGui::Button("Next")) s_tourStep++;
                nextRight = ImGui::GetItemRectMax().x;
                ImGui::SameLine();
            }
            if (ImGui::Button(s_tourStep == 4 ? "Finish" : "Skip")) {
                s_tourStep = -1;
                settings.edTourSeen = 1;
                settings.dirtyFlag = 1;
            }
            skipRight = ImGui::GetItemRectMax().x;
            if (getenv("GX_TOUR") && strcmp(getenv("GX_TOUR"), "0") != 0) {
                static gX_I32 lastTourTrace = -2;
                if (lastTourTrace != s_tourStep) {
                    ImVec2 windowPos = ImGui::GetWindowPos();
                    ImVec2 windowSize = ImGui::GetWindowSize();
                    gX_TraceLog(gX_LOG_INFO,
                        "TOOLS: editor tour step=%d window=%.0fx%.0f "
                        "next_right=%.0f skip_right=%.0f window_right=%.0f",
                        s_tourStep, windowSize.x, windowSize.y,
                        nextRight, skipRight, windowPos.x + windowSize.x);
                    lastTourTrace = s_tourStep;
                }
            }
        }
        ImGui::End();
        if (!tourOpen) {
            s_tourStep = -1;
            settings.edTourSeen = 1;
            settings.dirtyFlag = 1;
        }
    }
    tools_draw_modals();
    if (canvas) {
        tools_canvas_drag(canvas);
        tools_solo_apply(canvas);
        tools_draw_overlay(canvas);
    }
    tools_property_gesture_end_frame();
}
