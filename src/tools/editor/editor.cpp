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
#include "editor_input.h"

extern "C" gX_I0 gX_Tools_ImGui_AccessibilityMenu(gX_I0);
extern "C" gX_I0 gX_EditorHost_CloseDecision(const gX_I8 *label);
extern "C" gX_I1 gX_EditorHost_IsOpen(gX_I0);
extern "C" gX_I1 gX_Tools_ImGui_PointerOwnedAt(gX_F32 screenX, gX_F32 screenY);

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
//ai: v0.45.0 — locked-by-default preview. The canvas view is editor-local and
//   restored on close; locked mode only pans/zooms, never moves elements.
static gX_I1 s_canvasUnlocked = 0;
static gX_F32 s_viewZoom = 1.0f;
static gX_F32v2 s_viewPan = {0.0f, 0.0f};
static gX_F32v2 s_savedCanvasOffset = {0.0f, 0.0f};
static gX_F32v2 s_savedCanvasScale = {1.0f, 1.0f};
static gX_I1 s_viewSaved = 0;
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

static gX_I0 tools_mark_dirty(gX_I0) {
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
//opencode: edit lock — the target canvas's elements stay inert while the
//   editor is open (no hover/press/drag/click visuals, sounds, actions).
//   Lock lives on the canvas (survives heap realloc); cleared on retarget
//   (old canvas), editor close, and runtime close.
static gX_I0 tools_edit_lock_set(gX_I32 idx) {
    for (gX_I32 ci = 0; ci < 8; ci++) {
        gX_GUI_Canvas *c = gX_GUI_Canvas_FromIndex(ci);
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
        gX_GUI_Canvas *c = gX_GUI_Canvas_FromIndex(ci);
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
    tools_solo_restore(gX_GUI_Canvas_FromIndex(s_targetCanvas));
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (s_viewSaved && canvas) {
        canvas->canvasOffset = s_savedCanvasOffset;
        canvas->canvasScale = s_savedCanvasScale;
    }
    s_viewSaved = 0;
    s_viewZoom = 1.0f;
    s_viewPan = (gX_F32v2){0.0f, 0.0f};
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
    tools_solo_restore(gX_GUI_Canvas_FromIndex(s_targetCanvas));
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
static gX_I0 tools_solo_restore(gX_GUI_Canvas *canvas) {
    if (s_soloStash) {
        gX_GUI_Canvas *owner = gX_GUI_Canvas_FromIndex(s_soloCanvas);
        if (owner) canvas = owner;
        else canvas = NULL;
    }
    if (!s_soloStash || !canvas) {
        if (s_soloStash) {
            free(s_soloStash);
            s_soloStash = 0;
        }
        s_soloAmount = 0;
        s_soloSel = -2;
        s_soloCanvas = -1;
        return;
    }
    if (canvas->elements.meta) {
        for (gX_U32 ei = 0; ei < canvas->elements.amount && ei < s_soloAmount; ei++)
            canvas->elements.meta[ei].DRAW = s_soloStash[ei] ? true : false;
    }
    free(s_soloStash);
    s_soloStash = 0;
    s_soloAmount = 0;
    s_soloSel = -2;
    s_soloCanvas = -1;
}
static gX_I0 tools_solo_apply(gX_GUI_Canvas *canvas) {
    gX_I32 selectionIndex = tools_selection_index(canvas);
    if (!s_soloOn || !canvas || selectionIndex < 0) {
        tools_solo_restore(canvas);
        return;
    }
    if (s_soloStash
        && ((s_soloSel != selectionIndex) || (s_soloCanvas != s_targetCanvas)
            || (s_soloAmount != canvas->elements.amount))) {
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
    if (!gui.canvases.meta || !gui.canvases.meta[canvasIndex].USED) return 0;
    gX_GUI_Canvas *next = gX_GUI_Canvas_FromIndex(canvasIndex);
    if (!next) return 0;
    gX_GUI_Canvas *old = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (old) {
        tools_solo_restore(old);
        if (s_editorOpened && s_viewSaved) {
            old->canvasOffset = s_savedCanvasOffset;
            old->canvasScale = s_savedCanvasScale;
        }
    }
    if (canvasIndex != s_targetCanvas) {
        //[ai: idea=GX-I299, reason="a retargeted canvas is not the opened markup document; require explicit export"]
        s_markupPath[0] = '\0';
        s_savePath[0] = '\0';
        s_pendingSave[0] = '\0';
        s_confirmOverwrite = 0;
        s_saveError[0] = '\0';
        s_saveErrorOpen = 0;
        gX_TraceLog(gX_LOG_INFO,
            "Tools: retarget cleared save destination for canvas=%d",
            canvasIndex);
    }
    s_targetCanvas = canvasIndex;
    s_savedCanvasOffset = next->canvasOffset;
    s_savedCanvasScale = next->canvasScale;
    s_viewSaved = 1;
    s_viewZoom = 1.0f;
    s_viewPan = (gX_F32v2){0.0f, 0.0f};
    s_panMoved = 0;
    tools_history_clear();
    tools_selection_clear();
    s_pendingSelect = -1;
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
static gX_I1 s_confirmRemove = 0;
static gX_I32 s_pendingAdd = -1;
static gX_I32 s_pendingRemove = -1;
static gX_I32 s_pendingUndo = 0;
static gX_I32 s_pendingRedo = 0;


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

static gX_I0 tools_element_deep_copy(gX_GUI_Element *dst, const gX_GUI_Element *src) {
    gX_U32 generation = dst->generation;
    *dst = *src;
    dst->generation = generation;
    for (gX_I32 k = 0; k < GX_TOOLS_EDITOR_SUBHEAPS; k++) {
        gX_Heap *dh = tools_element_sub(dst, k);
        const gX_Heap *sh = tools_element_sub((gX_GUI_Element *)src, k);
        dh->data = 0;
        dh->meta = 0;
        dh->amount = 0;
        dh->blockSize = sh->blockSize;
        dh->max = sh->amount;
        if (sh->amount > 0 && sh->data && sh->blockSize > 0) {
            dh->data = (gX_U8 *)malloc((size_t)sh->amount * sh->blockSize);
            if (dh->data) {
                memcpy(dh->data, sh->data, (size_t)sh->amount * sh->blockSize);
                dh->amount = sh->amount;
            }
        }
        if (sh->amount > 0 && sh->meta) {
            dh->meta = (gX_Heap_Meta *)malloc((size_t)sh->amount * sizeof(gX_Heap_Meta));
            if (dh->meta) memcpy(dh->meta, sh->meta, (size_t)sh->amount * sizeof(gX_Heap_Meta));
        }
    }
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
    if (!tools_snap_capture(&snap, canvas)) {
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

static gX_I0 tools_undo_pop(gX_GUI_Canvas *canvas) {
    if (!tools_history_ensure(canvas) || s_undoCount == 0) return;
    gX_I32 top = (s_undoHead - 1 + GX_TOOLS_UNDO_MAX) % GX_TOOLS_UNDO_MAX;
    if (!tools_snap_identity_ok(&s_undo[top], canvas)) {
        tools_history_clear();
        return;
    }
    gX_Tools_EditorSnap redoSnap;
    if (!tools_snap_capture(&redoSnap, canvas)) {
        tools_snap_free(&redoSnap);
        gX_TraceLog(gX_LOG_WARNING, "Tools: redo snapshot allocation failed — undo cancelled");
        return;
    }
    if (!tools_snap_restore(&s_undo[top], canvas)) {
        tools_snap_free(&redoSnap);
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
    gX_Tools_EditorSnap undoSnap;
    if (!tools_snap_capture(&undoSnap, canvas)) {
        tools_snap_free(&undoSnap);
        gX_TraceLog(gX_LOG_WARNING, "Tools: undo snapshot allocation failed — redo cancelled");
        return;
    }
    if (!tools_snap_restore(&s_redo[top], canvas)) {
        tools_snap_free(&undoSnap);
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
    gX_TraceLog(gX_LOG_INFO, "Tools: redo canvas=%d generation=%u",
        s_targetCanvas, canvas->buildGeneration);
}

//=============================================================================
// on-canvas drag + resize — move/resize elements directly with the mouse
//   when the ImGui window is not hovered (WantCaptureMouse false).
//=============================================================================

static gX_I32 tools_hit_test(gX_GUI_Canvas *canvas, gX_F32 x, gX_F32 y) {
    const gX_GUI_Element *elems = (const gX_GUI_Element *)canvas->elements.data;
    for (gX_I32 i = (gX_I32)canvas->elements.amount - 1; i >= 0; i--) {
        const gX_GUI_Element *el = &elems[i];
        if (!el->visible) continue;
        if (x >= el->rect.x && x <= el->rect.x + el->rect.width &&
            y >= el->rect.y && y <= el->rect.y + el->rect.height)
            return i;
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

static gX_I0 tools_apply_view_transform(gX_GUI_Canvas *canvas) {
    if (!canvas || !canvas->buffer.loadingState.loaded) return;
    gX_F32 baseX = 1.0f, baseY = 1.0f;
    tools_view_base_scale(canvas, &baseX, &baseY);
    if (!tools_scale_valid(baseX, baseY)) {
        canvas->canvasOffset = s_savedCanvasOffset;
        canvas->canvasScale = (gX_F32v2){baseX, baseY};
        return;
    }
    gX_F32 scaledX = baseX * s_viewZoom;
    gX_F32 scaledY = baseY * s_viewZoom;
    if (!tools_scale_valid(scaledX, scaledY)) return;
    canvas->canvasOffset = s_viewPan;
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
    gX_F32 l = el->rect.x, t = el->rect.y;
    gX_F32 r = l + el->rect.width, b = t + el->rect.height;
    gX_F32 mx = (l + r) * 0.5f, my = (t + b) * 0.5f;
    gX_F32 bx[8] = { l, r, l, r, l, r, mx, mx };
    gX_F32 by[8] = { t, t, b, b, my, my, t, b };
    for (gX_I32 i = 0; i < 8; i++) {
        gX_F32 hx, hy;
        if (!tools_buffer_to_screen(canvas, bx[i], by[i], &hx, &hy))
            continue;
        if (fabsf(screenX - hx) <= half && fabsf(screenY - hy) <= half)
            return i + 2;
    }
    return 0;
}

static gX_I1 tools_view_pan_for_scale(gX_GUI_Canvas *canvas,
    gX_F32 mx, gX_F32 my, gX_F32 bx, gX_F32 by,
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
    *panX = mx - canvas->canvasBox.x - dstW * 0.5f - qx;
    *panY = my - canvas->canvasBox.y - dstH * 0.5f - qy;
    return 1;
}

static gX_I0 tools_canvas_view(gX_GUI_Canvas *canvas) {
    //ai: view gestures belong to the canvas only. A panel scroll (Properties,
    //   tree, report/host chrome) used to zoom or pan the scene underneath.
    if (!canvas || !canvas->buffer.loadingState.loaded) return;
    if (!ImGui::GetCurrentContext()) return;
    if (!tools_canvas_transform_ok(canvas)) return;
    gX_F32 mx = input.mouse.coord.x, my = input.mouse.coord.y;
    gX_Rectangle box = canvas->canvasBox;
    if (mx < box.x || my < box.y
        || mx > box.x + box.width || my > box.y + box.height) {
        const char *trace = getenv("GX_TOOLS_LAYOUT_TRACE");
        if (trace && trace[0])
            gX_TraceLog(gX_LOG_INFO, "EDITOR_SYSTEM: view blocked=box");
        return;
    }
    gX_Rectangle pointer = gX_GUI_GameToScreen(
        (gX_Rectangle){mx, my, 0.0f, 0.0f});
    if (gX_Tools_ImGui_PointerOwnedAt(pointer.x, pointer.y)) {
        const char *trace = getenv("GX_TOOLS_LAYOUT_TRACE");
        if (trace && trace[0])
            gX_TraceLog(gX_LOG_INFO, "EDITOR_SYSTEM: view blocked=imgui");
        return;
    }
    gX_F32 scroll = input.mouse.scroll;
    if (scroll != 0.0f) {
        gX_F32 oldZoom = s_viewZoom;
        gX_F32 newZoom = oldZoom * (1.0f + scroll * 0.1f);
        if (newZoom < 0.5f) newZoom = 0.5f;
        if (newZoom > 4.0f) newZoom = 4.0f;
        if (newZoom != oldZoom) {
            gX_F32 bx, by;
            if (tools_canvas_local(canvas, mx, my, &bx, &by)) {
                gX_F32 baseX, baseY;
                tools_view_base_scale(canvas, &baseX, &baseY);
                gX_F32 panX = 0.0f, panY = 0.0f;
                if (tools_scale_valid(baseX, baseY)
                    && tools_view_pan_for_scale(canvas, mx, my, bx, by,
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
    if (input.mouse.middleButton.DOWN) {
        //ai: coordPrev is frame-stable for both physical and scripted input;
        //   coordDelta is the raw OS delta and stays zero under GX_AI_INPUT.
        s_viewPan.x += input.mouse.coord.x - input.mouse.coordPrev.x;
        s_viewPan.y += input.mouse.coord.y - input.mouse.coordPrev.y;
        s_panMoved = 1;
    }
    if (input.mouse.middleButton.RELEASED && s_panMoved) {
        s_panMoved = 0;
        gX_TraceLog(gX_LOG_INFO,
            "EDITOR_SYSTEM: view pan=%.0f,%.0f", s_viewPan.x, s_viewPan.y);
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
        r.width = tools_grid(start.width + dx);
        if (r.width < 8.0f) r.width = 8.0f;
    }
    if (top) {
        r.y = tools_grid(start.y + dy);
        if (bottomEdge - r.y < 8.0f) r.y = bottomEdge - 8.0f;
        r.height = bottomEdge - r.y;
    }
    if (bottom) {
        r.height = tools_grid(start.height + dy);
        if (r.height < 8.0f) r.height = 8.0f;
    }
    return r;
}

static gX_I0 tools_canvas_drag(gX_GUI_Canvas *canvas) {
    //opencode: engine mouse already owns game coords (Update_Mouse maps).
    if (!canvas) return;
    gX_F32 mx = input.mouse.coord.x, my = input.mouse.coord.y;
    gX_I1 pressed = input.mouse.leftButton.PRESSED != 0;
    gX_I1 down = input.mouse.leftButton.DOWN != 0;
    if (!ImGui::GetCurrentContext()) return;
    if (gX_EditorInput_PopupOwned()) {
        s_dragMode = 0;
        s_dragSel = -1;
        s_pressCaptured = 0;
        s_dragUndoPushed = 0;
        s_dragMoved = 0;
        return;
    }
    if (!s_canvasUnlocked) {
        s_dragMode = 0;
        s_dragSel = -1;
        s_pressCaptured = 0;
        s_dragUndoPushed = 0;
        s_dragMoved = 0;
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
                s_dragMode = 0;
                s_dragSel = -1;
                s_dragMoved = 0;
                return;
            }
            gX_F32 lx, ly;
            if (!tools_canvas_local(canvas, mx, my, &lx, &ly)) {
                s_dragMode = 0;
                s_dragSel = -1;
                s_dragMoved = 0;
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
                s_dragMode = 0;
                s_dragSel = -1;
                s_dragMoved = 0;
            }
        }
    }

    if (!down) {
        s_dragMode = 0;
        s_pressCaptured = 0;
        s_dragUndoPushed = 0;
        s_dragMoved = 0;
        return;
    }
    //opencode: gesture owned by canvas survives panel crossing (no mid-drag
    //   kill); gestures born on ImGui never reach the canvas.
    if (s_pressCaptured) return;

    if (s_dragMode && s_dragSel >= 0
        && tools_selection_index(canvas) == s_dragSel) {
        gX_GUI_Element *el = tools_selection_resolve(canvas);
        if (!el) {
            s_dragMode = 0;
            s_dragUndoPushed = 0;
            s_dragMoved = 0;
            return;
        }
        gX_F32 lx, ly;
        if (!tools_canvas_local(canvas, mx, my, &lx, &ly)) {
            s_dragMode = 0;
            s_dragUndoPushed = 0;
            s_dragMoved = 0;
            return;
        }
        gX_F32 dx = lx - s_dragStartMouse.x, dy = ly - s_dragStartMouse.y;
        if (dx != 0.0f || dy != 0.0f) s_dragMoved = 1;
        if (!s_dragMoved) return;
        gX_Rectangle r = s_dragStartRect;
        if (s_dragMode == 1) {
            r.x = tools_grid(s_dragStartRect.x + dx);
            r.y = tools_grid(s_dragStartRect.y + dy);
        } else if (s_dragMode >= 2 && s_dragMode <= 9) {
            r = tools_resize_rect(s_dragStartRect, s_dragMode, dx, dy);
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

//[ai: idea=GX-I299, reason="apply and update the editor view before native canvas compositing"]
extern "C" gX_I0 gX_Tools_Editor_PreDraw(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag() || !s_editorOpened) return;
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (!canvas || !canvas->buffer.loadingState.loaded) return;
    tools_apply_view_transform(canvas);
    if (!gX_EditorInput_PopupOwned()) {
        tools_canvas_view(canvas);
        tools_apply_view_transform(canvas);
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
    gX_F32v2 savedSavedScale = s_savedCanvasScale;
    gX_F32v2 savedSavedOffset = s_savedCanvasOffset;
    gX_F32 savedZoom = s_viewZoom;
    gX_F32v2 savedPan = s_viewPan;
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
    s_savedCanvasScale = savedSavedScale;
    s_savedCanvasOffset = savedSavedOffset;
    s_viewZoom = savedZoom;
    s_viewPan = savedPan;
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

static gX_I0 tools_snapshot_element(const gX_GUI_Element *el, gX_MarkupElement *me,
                                    gX_F32 gxDiv, gX_F32 gyDiv) {
    memset(me, 0, sizeof(*me));
    const gX_I8 *ts = gX_GUI_Element_Type_String((gX_I32)el->type);
    tools_type_lower(me->type, sizeof(me->type), ts ? ts : "rect");
    strncpy(me->name, el->name, sizeof(me->name) - 1);
    strncpy(me->cssClass, el->cssClass, sizeof(me->cssClass) - 1);
    strncpy(me->cssStyle, el->cssStyle, sizeof(me->cssStyle) - 1);
    me->gx = el->rect.x / gxDiv;
    me->gy = el->rect.y / gyDiv;
    me->gw = el->rect.width / gxDiv;
    me->gh = el->rect.height / gyDiv;
    me->color = el->color;
    me->layer = el->layer;
    me->visible = el->visible ? 1 : 0;
    if (el->texts.amount > 0 && el->texts.data) {
        const gX_GUI_Element_Text *t = (const gX_GUI_Element_Text *)el->texts.data;
        tools_string_copy(me->text, sizeof(me->text), t->text);
        me->fontSize = t->fontSize;
        me->centerX = el->stateRendering.TEXT_CENTER_X ? 1 : 0;
        me->centerY = el->stateRendering.TEXT_CENTER_Y ? 1 : 0;
    }
}

//[ai: idea=GX-I294, reason="initialize extra-text children and fail on any unchecked append"]
static gX_I1 tools_snapshot_children(const gX_GUI_Element *el, gX_MarkupElement *me,
                                     gX_F32 gxDiv, gX_F32 gyDiv) {
    (void)gxDiv;
    (void)gyDiv;
    for (gX_U32 i = 1; i < el->texts.amount; i++) {
        gX_GUI_Element_Text *t = gX_GUI_Element_Text_Get((gX_GUI_Element *)el, i);
        if (!t || !t->text[0]) continue;
        if (!me->children.state.INITIALIZED) {
            gX_Heap_Zero(&me->children);
            gX_Heap_SetBlockSize(&me->children, (gX_U32)sizeof(gX_MarkupElement));
            gX_Heap_SetMax(&me->children, gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS);
            gX_Heap_SetAmount(&me->children, 0);
            if (gX_Heap_Init(&me->children) != 0) return 0;
        }
        gX_MarkupElement kid;
        memset(&kid, 0, sizeof(kid));
        strncpy(kid.type, "text", sizeof(kid.type) - 1);
        tools_string_copy(kid.text, sizeof(kid.text), t->text);
        kid.gx = me->gx;
        kid.gy = me->gy;
        kid.gw = me->gw;
        kid.gh = me->gh;
        kid.color = t->color;
        kid.fontSize = t->fontSize;
        kid.visible = el->visible ? 1 : 0;
        kid.centerX = el->stateRendering.TEXT_CENTER_X ? 1 : 0;
        kid.centerY = el->stateRendering.TEXT_CENTER_Y ? 1 : 0;
        gX_MarkupElement *kp = (gX_MarkupElement *)gX_Heap_Add(&me->children);
        if (!kp) return 0;
        *kp = kid;
    }
    return 1;
}

//[ai: idea=GX-I294, reason="capture all live elements within the 128-element canvas limit or fail"]
static gX_I1 tools_snapshot_canvas(gX_GUI_Canvas *canvas, gX_Markup *markup) {
    if (!canvas || !markup) return 0;
    memset(markup, 0, sizeof(*markup));
    tools_string_copy(markup->name, sizeof(markup->name), canvas->name);
    tools_string_copy(markup->description, sizeof(markup->description), canvas->description);
    markup->templateID = canvas->templateID;
    gX_Heap_SetBlockSize(&markup->elements, (gX_U32)sizeof(gX_MarkupElement));
    gX_Heap_SetMax(&markup->elements, gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS);
    gX_Heap_SetAmount(&markup->elements, 0);
    if (gX_Heap_Init(&markup->elements) != 0) return 0;
    if (canvas->elements.amount > 0
        && (!canvas->elements.data || !canvas->elements.meta)) return 0;
    gX_F32 gxDiv = canvas->canvasBox.width > 0 ? canvas->canvasBox.width / 8.0f : 1.0f;
    gX_F32 gyDiv = canvas->canvasBox.height > 0 ? canvas->canvasBox.height / 8.0f : 1.0f;
    const gX_GUI_Element *elems = (const gX_GUI_Element *)canvas->elements.data;
    gX_U32 live = 0;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (!canvas->elements.meta[i].USED) continue;
        live++;
        if (live > gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS) return 0;
        const gX_GUI_Element *el = &elems[i];
        gX_MarkupElement me;
        tools_snapshot_element(el, &me, gxDiv, gyDiv);
        if (!tools_snapshot_children(el, &me, gxDiv, gyDiv)) return 0;
        gX_MarkupElement *mp = (gX_MarkupElement *)gX_Heap_Add(&markup->elements);
        if (!mp) return 0;
        *mp = me;
    }
    return markup->elements.amount == live;
}

static gX_I1 tools_markup_element_unsupported(const gX_MarkupElement *element) {
    if (!element) return 0;
    if (element->texture[0] || element->shader[0] || element->onclick[0]) return 1;
    if (element->display[0] && strcmp(element->display, "block") != 0) return 1;
    if (element->children.amount > 0) return 1;
    return 0;
}

static gX_I1 tools_markup_unsupported(const gX_Markup *markup) {
    if (!markup) return 0;
    if (markup->css[0] || markup->script[0]) return 1;
    const gX_MarkupElement *elements = (const gX_MarkupElement *)markup->elements.data;
    for (gX_U32 i = 0; i < markup->elements.amount; i++) {
        if (markup->elements.meta && !markup->elements.meta[i].USED) continue;
        if (tools_markup_element_unsupported(&elements[i])) return 1;
    }
    return 0;
}

static gX_I1 tools_canvas_unsupported(const gX_GUI_Canvas *canvas) {
    if (!canvas) return 0;
    if (canvas->cssSheetCount > 0) return 1;
    const gX_GUI_Element *elements = (const gX_GUI_Element *)canvas->elements.data;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
        if (canvas->elements.meta && !canvas->elements.meta[i].USED) continue;
        const gX_GUI_Element *el = &elements[i];
        if (el->type == gX_GUI_ELEMENT_TYPE_CONTAINER) return 1;
        if (el->animations.amount || el->attributes.amount || el->colors.amount
            || el->datas.amount || el->layouts.amount || el->models.amount
            || el->shaders.amount || el->shapes.amount || el->sounds.amount
            || el->textures.amount || el->timers.amount || el->textinputs.amount)
            return 1;
        if (el->texts.amount > 1) return 1;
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
    if (!s_savePath[0]) {
        tools_save_error((const gX_I8 *)"Tools: no save path set");
        return 1;
    }
    //ai: the GUI-editor save path also honors the harness guard. Without this
    //   a gate-launched editor could rewrite the shipped markup it verifies.
    if (getenv("GX_NO_SETTINGS_SAVE")
        && strncmp((const char *)s_savePath, "resources/", 10) == 0) {
        gX_I8 guardError[384];
        snprintf((char *)guardError, sizeof(guardError),
            "Tools: refusing to overwrite shipped GUI markup under the harness guard: %s",
            (const char *)s_savePath);
        tools_save_error(guardError);
        return 1;
    }
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (!canvas) {
        tools_save_error((const gX_I8 *)"Tools: no target canvas");
        return 1;
    }
    gX_Markup markup;
    if (!tools_snapshot_canvas(canvas, &markup)) {
        gX_GUI_Markup_Clear(&markup);
        tools_save_error((const gX_I8 *)"Tools: snapshot failed (128-element limit or allocation error) — file unchanged");
        return 1;
    }
    gX_I1 inPlace = (s_markupPath[0] && strcmp((const char *)s_savePath, (const char *)s_markupPath) == 0) ? 1 : 0;
    if (inPlace) {
        if (tools_canvas_unsupported(canvas)) {
            gX_GUI_Markup_Clear(&markup);
            tools_save_error((const gX_I8 *)"Tools: in-place save refused (authored canvas behavior would be lost) — choose a different path to export a flat visual snapshot");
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
            gX_I1 unsupported = tools_markup_unsupported(&original);
            gX_GUI_Markup_Clear(&original);
            if (unsupported) {
                gX_GUI_Markup_Clear(&markup);
                tools_save_error((const gX_I8 *)"Tools: in-place save refused (authored CSS/script/tree/callbacks would be lost) — choose a different path to export a flat visual snapshot");
                return 1;
            }
        }
    }
    gX_I32 err = gX_GUI_Markup_Save(&markup, s_savePath);
    gX_GUI_Markup_Clear(&markup);
    if (err != 0) {
        tools_save_error((const gX_I8 *)"Tools: markup save failed");
        return 1;
    }
    if (s_guiDirty) gX_TraceLog(gX_LOG_INFO, "Tools: GUI editor saved clean");
    s_guiDirty = 0;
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
    const struct Fixture fixture[4] = {
        {"snap-panel", gX_GUI_ELEMENT_TYPE_PANEL, {100, 100, 400, 300}, "", 1, {10, 20, 30, 255}, 3},
        {"snap-title", gX_GUI_ELEMENT_TYPE_LABEL, {120, 120, 360, 40}, "Snapshot title", 1, {200, 210, 220, 255}, 2},
        {"snap-button", gX_GUI_ELEMENT_TYPE_BUTTON, {120, 180, 200, 60}, "Press", 1, {40, 80, 160, 255}, 1},
        {"snap-hidden", gX_GUI_ELEMENT_TYPE_RECT, {520, 100, 100, 100}, "", 0, {90, 0, 0, 255}, 0},
    };

    if (gX_GUI_Canvas_Load(&source) != 0) {
        gX_TraceLog(gX_LOG_INFO, "GUI SNAPSHOT roundtrip FAIL: source canvas");
        return 1;
    }
    sourceLoaded = true;
    source.canvasBox = (gX_Rectangle){0, 0, 1024, 768};
    for (gX_U32 i = 0; i < 4; i++) {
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
            if (fabsf(found->rect.x - wanted->rect.x) > 1.0f
                || fabsf(found->rect.y - wanted->rect.y) > 1.0f
                || fabsf(found->rect.width - wanted->rect.width) > 1.0f
                || fabsf(found->rect.height - wanted->rect.height) > 1.0f) {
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
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (!canvas) return;
    tools_undo_push(canvas);
    gX_I32 idx = gX_GUI_Canvas_Add_Element(canvas);
    if (idx < 0) return;
    gX_GUI_Element *el = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(&canvas->elements, (gX_U32)idx);
    if (!el) return;
    el->rect = (gX_Rectangle){ 200, 200, 300, 60 };
    el->visible = 1;
    switch (kind) {
        case 1: el->type = gX_GUI_ELEMENT_TYPE_LABEL;  break;
        case 2: el->type = gX_GUI_ELEMENT_TYPE_BUTTON; gX_GUI_Element_MakeClickable(el); break;
        case 3: el->type = gX_GUI_ELEMENT_TYPE_PANEL;  break;
        case 4: el->type = gX_GUI_ELEMENT_TYPE_TEXTURE; break;
        default: el->type = gX_GUI_ELEMENT_TYPE_RECT;  break;
    }
    tools_selection_set(canvas, idx);
    tools_mark_dirty();
    gX_TraceLog(gX_LOG_INFO, "Tools: added element %i (kind %i)", idx, kind);
}

static gX_I0 tools_remove_element(gX_I32 idx) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (!canvas) return;
    if (idx < 0 || (gX_U32)idx >= canvas->elements.amount) return;
    tools_undo_push(canvas);
    gX_GUI_Canvas_Remove_Element(canvas, (gX_U32)idx);
    if (tools_selection_index(canvas) == idx) tools_selection_clear();
    tools_mark_dirty();
    gX_TraceLog(gX_LOG_INFO, "Tools: removed element %i", idx);
}

static gX_I0 tools_duplicate_element(gX_I32 idx) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (!canvas) return;
    if (idx < 0 || (gX_U32)idx >= canvas->elements.amount) return;
    gX_GUI_Element *src = &((gX_GUI_Element *)canvas->elements.data)[idx];
    tools_undo_push(canvas);
    gX_I32 nidx = gX_GUI_Canvas_Add_Element(canvas);
    if (nidx < 0) return;
    gX_GUI_Element *dst = (gX_GUI_Element *)gX_Heap_SeekPtr_Index(&canvas->elements, (gX_U32)nidx);
    if (!dst) return;
    //opencode: v0.6.7 — clone struct + deep-copy ALL sub-heaps (+16px).
    //   The old texts-only copy aliased shapes/shaders (editing the copy
    //   edited the original); generic copy also makes undo teardown safe.
    tools_element_deep_copy(dst, src);
    dst->rect.x += 16.0f;
    dst->rect.y += 16.0f;
    tools_selection_set(canvas, nidx);
    tools_mark_dirty();
    gX_TraceLog(gX_LOG_INFO, "Tools: duplicated element %i -> %i", idx, nidx);
}

//=============================================================================
// editor panels
//=============================================================================

static gX_I0 tools_panel_tree(gX_GUI_Canvas *canvas) {
    gX_I32 selectionIndex = tools_selection_index(canvas);
    if (!ImGui::CollapsingHeader("Elements", ImGuiTreeNodeFlags_DefaultOpen)) return;
    const gX_GUI_Element *elems = (const gX_GUI_Element *)canvas->elements.data;
    for (gX_U32 i = 0; i < canvas->elements.amount; i++) {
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
                snprintf((char *)fallbackName, sizeof(fallbackName), "\"%s\"",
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
        gX_I8 nameBuf[gX_GUI_ELEMENT_NAMEBFR_SIZE];
        snprintf((char *)nameBuf, sizeof(nameBuf), "%s",
            (const char *)el->name);
        ImGuiID nameKey = ImGui::GetID("##name");
        if (ImGui::InputTextWithHint("##name", "name", (char *)nameBuf,
                sizeof(nameBuf))) {
            tools_property_begin_edit(canvas, nameKey);
            strncpy((char *)el->name, (const char *)nameBuf,
                sizeof(el->name) - 1);
            el->name[sizeof(el->name) - 1] = '\0';
        }
    }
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
    tools_color_edit4(canvas, "color", &el->color,
        ImGuiColorEditFlags_AlphaBar | ImGuiColorEditFlags_NoInputs);
    ImGui::SetItemTooltip("Fill color + opacity. Transparent (A=0) hides the box but keeps children.");
    if (tools_property_drag_float(canvas, "Scl", &el->params.scale.x,
            0.01f, 0.1f, 10.0f, "%.2f"))
        el->params.scale.y = el->params.scale.x;
    ImGui::SetItemTooltip("Size multiplier around center (1 = off). Used by hover pulse.");
    tools_property_drag_float(canvas, "Ang", &el->params.angle,
        0.5f, -360.0f, 360.0f, "%.1f");
    ImGui::SetItemTooltip("Rotation, degrees.");
    {
        bool visible = el->visible != 0;
        if (tools_property_checkbox(canvas, "visible", &visible))
            el->visible = visible ? 1 : 0;
    }
    ImGui::SetItemTooltip("Uncheck to hide (stays in list, skipped by hit-test).");

    gX_I32 layer = (gX_I32)el->layer;
    if (tools_property_drag_int(canvas, "Lyr", &layer, 1, 0, 255))
        el->layer = (gX_U8)layer;

    //opencode: v0.6.8 — flag groups collapsed by default (declutter).
    if (ImGui::CollapsingHeader("state")) {
        gX_GUI_Element_State_Bitmask sb;
        sb.state = el->state;
        bool v;
        v = sb.state.HOVERABLE;
        if (tools_property_checkbox(canvas, "HOVERABLE", &v)) { sb.state.HOVERABLE = v; el->state = sb.state; }
        ImGui::SetItemTooltip("Mouse-over highlights the element. Needed for tooltips.");
        v = sb.state.FOCUSABLE;
        if (tools_property_checkbox(canvas, "FOCUSABLE", &v)) { sb.state.FOCUSABLE = v; el->state = sb.state; }
        ImGui::SetItemTooltip("Keyboard/gamepad can focus it (Tab / focus ring).");
        v = sb.state.CLICKABLE_LEFT;
        if (tools_property_checkbox(canvas, "CLICKABLE_LEFT", &v)) { sb.state.CLICKABLE_LEFT = v; el->state = sb.state; }
        ImGui::SetItemTooltip("Left-click runs its action. Without this, clicks pass through.");
        v = sb.state.PRESSABLE_LEFT;
        if (tools_property_checkbox(canvas, "PRESSABLE_LEFT", &v)) { sb.state.PRESSABLE_LEFT = v; el->state = sb.state; }
        ImGui::SetItemTooltip("Hold-left shows the pressed (darkened) state.");
        v = sb.state.DISABLED;
        if (tools_property_checkbox(canvas, "DISABLED", &v)) { sb.state.DISABLED = v; el->state = sb.state; }
        ImGui::SetItemTooltip("Greyed out at 40%% alpha; ignores input.");
    }

    if (ImGui::CollapsingHeader("Render")) {
        gX_GUI_Element_Rendering_Bitmask rb;
        rb.rendering = el->stateRendering;
        bool v;
        v = rb.rendering.TEXT_CENTER_X;
        if (tools_property_checkbox(canvas, "TEXT_CENTER_X", &v)) { rb.rendering.TEXT_CENTER_X = v; el->stateRendering = rb.rendering; }
        ImGui::SetItemTooltip("Center text horizontally in the box.");
        v = rb.rendering.TEXT_CENTER_Y;
        if (tools_property_checkbox(canvas, "TEXT_CENTER_Y", &v)) { rb.rendering.TEXT_CENTER_Y = v; el->stateRendering = rb.rendering; }
        ImGui::SetItemTooltip("Center text vertically in the box.");
        v = rb.rendering.TEXT_SHADOW;
        if (tools_property_checkbox(canvas, "TEXT_SHADOW", &v)) { rb.rendering.TEXT_SHADOW = v; el->stateRendering = rb.rendering; }
        ImGui::SetItemTooltip("Soft dark copy behind text for readability.");
        v = rb.rendering.RECT_DRAW_WIRE;
        if (tools_property_checkbox(canvas, "RECT_DRAW_WIRE", &v)) { rb.rendering.RECT_DRAW_WIRE = v; el->stateRendering = rb.rendering; }
        ImGui::SetItemTooltip("Outline only, no fill. Good for guides and frames.");
        v = rb.rendering.RECT_NO_DRAW;
        if (tools_property_checkbox(canvas, "RECT_NO_DRAW", &v)) { rb.rendering.RECT_NO_DRAW = v; el->stateRendering = rb.rendering; }
        ImGui::SetItemTooltip("Skip the box; draw children only (text/shapes still show).");
    }

    if (ImGui::CollapsingHeader("text")) {
    if (el->texts.amount > 0 && el->texts.data) {
        gX_GUI_Element_Text *t = (gX_GUI_Element_Text *)el->texts.data;
        gX_I8 textBuf[gX_GUI_ELEMENT_TEXT_MAX];
        snprintf((char *)textBuf, sizeof(textBuf), "%s",
            (const char *)t->text);
        ImGuiID textKey = ImGui::GetID("text");
        if (ImGui::InputText("text", (char *)textBuf, sizeof(textBuf))) {
            tools_property_begin_edit(canvas, textKey);
            strncpy((char *)t->text, (const char *)textBuf,
                sizeof(t->text) - 1);
            t->text[sizeof(t->text) - 1] = '\0';
        }
        tools_property_drag_float(canvas, "fontSize", &t->fontSize,
            1.0f, 1.0f, 256.0f, "%.0f");
        ImGui::SetItemTooltip("Text height in pixels.");
        tools_color_edit4(canvas, "text color", &t->color,
            ImGuiColorEditFlags_NoInputs);
        ImGui::SetItemTooltip("Text fill color + opacity.");
    } else {
        ImGui::TextDisabled("no text module (type RECT)");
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
        ImGui::SetTooltip("Save flat visual markup snapshot (authored CSS/script/tree requires a different path)");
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
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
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
    ImGui::TextDisabled("Flat visual export: choose another path for authored CSS/script/tree/callbacks.");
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
static gX_I1 tools_rect_corners_screen(gX_GUI_Canvas *canvas, gX_Rectangle r,
    ImVec2 out[4]) {
    gX_F32 l = r.x, t = r.y, rr = r.x + r.width, bb = r.y + r.height;
    gX_F32 bx[4] = { l, rr, rr, l };
    gX_F32 by[4] = { t, t, bb, bb };
    for (gX_I32 i = 0; i < 4; i++) {
        gX_F32 sx, sy;
        if (!tools_buffer_to_screen(canvas, bx[i], by[i], &sx, &sy))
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
    gX_GUI_Element *el = tools_selection_resolve(canvas);
    if (!el) return;
    gX_F32 bw, bh;
    tools_canvas_buffer_size(canvas, &bw, &bh);
    gX_F32 l = el->rect.x, t = el->rect.y;
    gX_F32 r = l + el->rect.width, b = t + el->rect.height;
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
    gX_GUI_Element *el = tools_selection_resolve(canvas);
    tools_draw_grid(canvas);
    tools_draw_drag_guides(canvas);
    if (!s_overlayOn || !el) return;
    ImVec2 corner[4];
    if (!tools_rect_corners_screen(canvas, el->rect, corner)) return;
    //opencode: invisible elements (NO_DRAW render flag or zero alpha) get a
    //   yellow marker + tag instead of white — the rect is real and editable,
    //   but nothing draws there, so a white box reads as misaligned.
    gX_I1 hidden = (el->stateRendering.RECT_NO_DRAW || (el->color.a == 0)) ? 1 : 0;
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
    gX_F32 l = el->rect.x, t = el->rect.y;
    gX_F32 r = l + el->rect.width, b = t + el->rect.height;
    gX_F32 mx = (l + r) * 0.5f, my = (t + b) * 0.5f;
    gX_F32 bx[8] = { l, r, l, r, l, r, mx, mx };
    gX_F32 by[8] = { t, t, b, b, my, my, t, b };
    for (gX_I32 i = 0; i < 8; i++) {
        gX_F32 hx, hy;
        if (!tools_buffer_to_screen(canvas, bx[i], by[i], &hx, &hy))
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
    if (!s_savePath[0]) {
        tools_save_error((const gX_I8 *)"Tools: no save path set");
        s_saveErrorOpen = 1;
        return;
    }
    gX_I1 sameAsOpen = (s_markupPath[0] && strcmp((const char *)s_savePath, (const char *)s_markupPath) == 0) ? 1 : 0;
    if (!sameAsOpen) {
        FILE *f = fopen((const char *)s_savePath, "rb");
        if (f) { fclose(f); s_confirmOverwrite = 1; return; }
    }
    tools_save_now();
}

//[ai: idea=GX-I299, reason="host Save/Undo/Redo adapters dispatch the active GUI document"]
extern "C" gX_I1 gX_Tools_Editor_CanSave(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag() || !s_editorOpened) return 0;
    if (!s_savePath[0]) return 0;
    return gX_GUI_Canvas_FromIndex(s_targetCanvas) ? 1 : 0;
}

extern "C" gX_I0 gX_Tools_Editor_SaveRequest(gX_I0) {
    if (!gX_Tools_Editor_CanSave()) return;
    tools_save_request();
}

extern "C" gX_I1 gX_Tools_Editor_CanUndo(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag()) return 0;
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (!canvas || !tools_history_ensure(canvas)) return 0;
    return s_undoCount > 0 ? 1 : 0;
}

extern "C" gX_I1 gX_Tools_Editor_CanRedo(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag()) return 0;
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (!canvas || !tools_history_ensure(canvas)) return 0;
    return s_redoCount > 0 ? 1 : 0;
}

extern "C" gX_I0 gX_Tools_Editor_Undo(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag()) return;
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (canvas) tools_undo_pop(canvas);
}

extern "C" gX_I0 gX_Tools_Editor_Redo(gX_I0) {
    if (!*gX_Tools_RuntimeEditorFlag()) return;
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (canvas) tools_redo_pop(canvas);
}

static gX_I0 tools_draw_modals(gX_I0) {
    if (s_confirmRemove) {
        ImGui::OpenPopup("Confirm remove");
        s_confirmRemove = 0;
    }
    if (ImGui::BeginPopupModal("Confirm remove", 0, ImGuiWindowFlags_AlwaysAutoResize)) {
        ImGui::Text("Delete the selected element? (cannot be undone)");
        if (ImGui::Button("Delete")) {
            gX_I32 selectionIndex = tools_selection_index(gX_GUI_Canvas_FromIndex(s_targetCanvas));
            if (selectionIndex >= 0) {
                gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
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
        ImGui::OpenPopup("Confirm overwrite");
        s_confirmOverwrite = 0;
    }
    if (ImGui::BeginPopupModal("Confirm overwrite", 0, ImGuiWindowFlags_AlwaysAutoResize)) {
        ImGui::Text("Overwrite existing file?");
        ImGui::TextDisabled("%s", (const char *)s_savePath);
        if (ImGui::Button("Overwrite")) {
            tools_save_now();
            ImGui::CloseCurrentPopup();
        }
        ImGui::SameLine();
        if (ImGui::Button("Cancel")) ImGui::CloseCurrentPopup();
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
    gX_I1 savedArmed = s_canvasArmed;
    gX_I1 savedPress = s_pressCaptured;
    gX_I1 savedDirty = s_guiDirty;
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
    s_canvasArmed = savedArmed;
    s_pressCaptured = savedPress;
    s_guiDirty = savedDirty;
    if (errors == 0) gX_TraceLog(gX_LOG_INFO, "EDITOR HISTORY ISOLATION tests: all passed");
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
        "{\"name\":\"authored\",\"description\":\"nested\",\"css\":\"theme.css\",\"script\":\"demo.as\",\"templateID\":0,\"elements\":[{\"type\":\"panel\",\"name\":\"root\",\"onclick\":\"clicked\",\"children\":[{\"type\":\"text\",\"name\":\"label\",\"text\":\"hi\"}]}]}";
    const gX_I8 *unchangedText = (const gX_I8 *)"KEEP-ORIGINAL-BYTES";
    if (!tools_test_write_text(authoredPath, authoredText)
        || !tools_test_write_text(targetPath, unchangedText)
        || !tools_test_write_text(keepPath, unchangedText)) {
        gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: fixture write");
        return 1;
    }
    gX_U8 beforeAuthored[512];
    size_t beforeAuthoredLen = 0;
    tools_test_file_bytes(authoredPath, beforeAuthored, sizeof(beforeAuthored), &beforeAuthoredLen);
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
            if (!tools_test_add_named(mock, (const gX_I8 *)"flat", 16.0f)) errors++;
            gX_GUI_Element *flatEl = tools_test_find_named(mock, (const gX_I8 *)"flat");
            if (flatEl && gX_GUI_Element_Add_Text(flatEl) == 0) {
                gX_GUI_Element_Text *t = gX_GUI_Element_Text_Get(flatEl, 0);
                tools_string_copy(t->text, sizeof(t->text), (const gX_I8 *)"flat export");
            }
            s_targetCanvas = 0;
            tools_string_copy(s_markupPath, sizeof(s_markupPath), authoredPath);
            tools_string_copy(s_savePath, sizeof(s_savePath), authoredPath);
            s_saveErrorOpen = 0;
            if (gX_Tools_Editor_SaveSnapshot() == 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: scripted in-place save succeeded");
                errors++;
            }
            gX_U8 afterAuthored[512];
            size_t afterAuthoredLen = 0;
            tools_test_file_bytes(authoredPath, afterAuthored, sizeof(afterAuthored), &afterAuthoredLen);
            if (afterAuthoredLen != beforeAuthoredLen
                || memcmp(afterAuthored, beforeAuthored, beforeAuthoredLen) != 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: scripted original bytes changed");
                errors++;
            }
            if (!strstr((const char *)s_saveError, "in-place save refused")
                && !strstr((const char *)s_saveError, "visual snapshot")) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: refusal error message missing");
                errors++;
            }
            s_saveErrorOpen = 0;
            tools_save_request();
            if (s_saveErrorOpen != 1) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: interactive refusal did not open error UI");
                errors++;
            }
            s_saveErrorOpen = 0;
            tools_string_copy(s_savePath, sizeof(s_savePath), exportPath);
            if (gX_Tools_Editor_SaveSnapshot() != 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: visual export to separate path failed");
                errors++;
            } else {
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
            tools_save_request();
            if (s_confirmOverwrite != 0 || s_saveErrorOpen != 0) {
                gX_TraceLog(gX_LOG_INFO, "SAVE ISOLATION FAIL: opened-file save prompted unexpectedly");
                errors++;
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
    gX_F32 savedZoom = s_viewZoom;
    gX_F32v2 savedPan = s_viewPan;
    gX_I1 savedPanMoved = s_panMoved;
    gX_I1 savedOpened = s_editorOpened;
    gX_I1 savedSoloOn = s_soloOn;
    gX_I1 *savedSoloStash = s_soloStash;
    gX_U32 savedSoloAmount = s_soloAmount;
    gX_I32 savedSoloSel = s_soloSel;
    gX_I32 savedSoloCanvas = s_soloCanvas;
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
        gX_GUI_Canvas *cA = gX_GUI_Canvas_FromIndex(0);
        gX_GUI_Canvas *cB = gX_GUI_Canvas_FromIndex(1);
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
    s_viewZoom = savedZoom;
    s_viewPan = savedPan;
    s_panMoved = savedPanMoved;
    s_editorOpened = savedOpened;
    s_soloOn = savedSoloOn;
    s_soloStash = savedSoloStash;
    s_soloAmount = savedSoloAmount;
    s_soloSel = savedSoloSel;
    s_soloCanvas = savedSoloCanvas;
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
    gX_F32v2 savedSavedScale = s_savedCanvasScale;
    gX_F32v2 savedSavedOffset = s_savedCanvasOffset;
    gX_F32 savedZoom = s_viewZoom;
    gX_F32v2 savedPan = s_viewPan;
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
        s_savedCanvasOffset = (gX_F32v2){12.0f, -7.0f};
        s_savedCanvasScale = (gX_F32v2){1.5f, 0.75f};
        s_viewZoom = 2.0f;
        s_viewPan = (gX_F32v2){5.0f, 6.0f};
        tools_apply_view_transform(&canvas);
        tools_apply_view_transform(&canvas);
        if (fabsf(canvas.canvasScale.x - 3.0f) > 0.02f
            || fabsf(canvas.canvasScale.y - 1.5f) > 0.02f
            || fabsf(canvas.canvasOffset.x - 5.0f) > 0.02f
            || fabsf(canvas.canvasOffset.y - 6.0f) > 0.02f) {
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
                anchorX, anchorY, 2.0f, 2.0f, &panX, &panY)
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
    s_savedCanvasScale = savedSavedScale;
    s_savedCanvasOffset = savedSavedOffset;
    s_viewZoom = savedZoom;
    s_viewPan = savedPan;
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
#endif

//=============================================================================
// entry
//=============================================================================

extern "C" gX_I0 gX_Tools_Editor_Open(gX_I32 canvasIndex, const gX_I8 *markupPath);
extern "C" gX_I0 gX_Tools_Editor_Open(gX_I32 canvasIndex, const gX_I8 *markupPath) {
    if (!tools_retarget_canvas(canvasIndex)) {
        gX_TraceLog(gX_LOG_WARNING,
            "EDITOR: open rejected invalid canvas target %d", canvasIndex);
        return;
    }
    s_treeTraced = 0;
    s_editorOpened = 1;
    s_guiDirty = 0;
    s_propertyEditGesture = 0;
    s_canvasArmed = 0;
    s_dragMode = 0;
    s_dragSel = -1;
    s_dragMoved = 0;
    s_dragUndoPushed = 0;
    s_canvasUnlocked = 0;
    s_viewZoom = 1.0f;
    s_viewPan = (gX_F32v2){0.0f, 0.0f};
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
        gX_GUI_Canvas *c0 = gX_GUI_Canvas_FromIndex(s_targetCanvas);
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
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
    if (s_editorOpened && canvas) {
        tools_history_ensure(canvas);
    }
    if (s_editorOpened && canvas && canvas->elements.amount > 0 && !s_treeTraced) {
        gX_U32 named = 0;
        gX_U32 labeled = 0;
        gX_GUI_Element *elements = (gX_GUI_Element *)canvas->elements.data;
        for (gX_U32 ei = 0; ei < canvas->elements.amount; ei++) {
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
        const gX_I8 *first = elements[0].name[0]
            ? elements[0].name : (const gX_I8 *)"(none)";
        gX_TraceLog(gX_LOG_INFO,
            "GUI_EDITOR_TREE: canvas=%d elements=%u named=%u labeled=%u first=%s",
            s_targetCanvas, canvas->elements.amount, named, labeled,
            (const char *)first);
        s_treeTraced = 1;
    }

    //opencode: deferred headless snapshot — fire once the markup canvas is
    //   built (elements > 0), then clear the request
    if (s_pendingSelect >= 0 && canvas && canvas->elements.amount > 0) {
        tools_selection_set(canvas, s_pendingSelect);
        s_pendingSelect = -1;
    }
    if (s_pendingSave[0] && canvas && canvas->elements.amount > 0) {
        tools_string_copy(s_savePath, sizeof(s_savePath), s_pendingSave);
        if (gX_Tools_Editor_SaveSnapshot() == 0) {
            gX_TraceLog(gX_LOG_INFO, "Tools: headless snapshot saved to '%s'", s_savePath);
        }
        s_pendingSave[0] = '\0';
    }
    //opencode: v0.6.7 — deferred structural hooks (ADD→REMOVE→UNDO→REDO).
    if (canvas && canvas->elements.amount > 0
        && (s_pendingAdd >= 0 || s_pendingRemove >= 0 || s_pendingUndo > 0 || s_pendingRedo > 0)) {
        gX_U32 before = 0, after = 0;
        for (gX_U32 bi = 0; bi < canvas->elements.amount; bi++)
            if (canvas->elements.meta[bi].USED) before++;
        if (s_pendingAdd >= 0) tools_add_element(s_pendingAdd);
        if (s_pendingRemove >= 0 && s_pendingRemove < (gX_I32)canvas->elements.amount) {
            tools_remove_element(s_pendingRemove);
            tools_selection_clear();
        }
        for (gX_I32 ui = 0; ui < s_pendingUndo && ui < 32; ui++) tools_undo_pop(canvas);
        for (gX_I32 ui = 0; ui < s_pendingRedo && ui < 32; ui++) tools_redo_pop(canvas);
        for (gX_U32 bi = 0; bi < canvas->elements.amount; bi++)
            if (canvas->elements.meta[bi].USED) after++;
        gX_TraceLog(gX_LOG_INFO, "Tools: deferred hooks applied (add=%i rm=%i undo=%i redo=%i) used %u -> %u (amount %u)",
            s_pendingAdd, s_pendingRemove, s_pendingUndo, s_pendingRedo, before, after, canvas->elements.amount);
        s_pendingAdd = -1;
        s_pendingRemove = -1;
        s_pendingUndo = 0;
        s_pendingRedo = 0;
    }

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
                    tools_undo_push(canvas);
                    if (left) el->rect.x -= step;
                    if (right) el->rect.x += step;
                    if (up) el->rect.y -= step;
                    if (down) el->rect.y += step;
                    if (s_snapOn) {
                        el->rect.x = tools_grid(el->rect.x);
                        el->rect.y = tools_grid(el->rect.y);
                    }
                    tools_mark_dirty();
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
                    tools_history_clear();
                    tools_selection_clear();
                    canvas->refresh = true;
                    gui.refresh = true;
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
                if (!s_soloOn) tools_solo_restore(gX_GUI_Canvas_FromIndex(s_targetCanvas));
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
            canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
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
                    gX_GUI_Canvas *cc = gX_GUI_Canvas_FromIndex(ci);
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
                        canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
                    }
                }
                ImGui::EndCombo();
            }
        } else {
                gX_I1 firstTab = 1;
        for (gX_I32 ci = 0; ci < 8; ci++) {
            gX_GUI_Canvas *cc = gX_GUI_Canvas_FromIndex(ci);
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
                canvas = gX_GUI_Canvas_FromIndex(s_targetCanvas);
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
        ImGui::BeginDisabled(modalOwned);
        if (canvas) tools_panel_properties(canvas);
        else ImGui::TextDisabled("no canvas");
        ImGui::EndDisabled();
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
            ImGui::TextWrapped("5. Save writes a flat visual snapshot (overwrite asks unless it is the opened file; authored CSS/script/tree refuses in-place — use another path).");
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
