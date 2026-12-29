/**********************************************************************************************
*
*   [gX: src/gui/update.c]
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


#include <errno.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "gui.h"
#include "binding.h"
#include "css.h"
#include "layout.h"
#include "markup.h"
#include "style.h"
#include "templates/lab_common.h"
#include "element/element.h"
#include "element/struct.h"
#include "../tools/tools.h"
#include "../tools/editor/editor_input.h"

#include "../main.h"
#include "../input.h"
#include "../common/enum/keys.h"

#include "../common/log.h"
#include "../gxmath/constants.h"
#if gX_ENABLE_SCENE == 1
#include "../scene/scene.h"
#endif

//opencode: widget callback contexts are owner-scoped now (builder.h); only the
//   scroll-list geometry registry needs an explicit reset on a full rebuild.
#include "builder.h"
#include "../common/profiler.h"

#include "../wrappers/wrappers.h"

//[ai: idea=GX-I348, reason="reload and initial-build confirmation must bind to the build that actually executed"]
extern gX_I0 gX_Tools_Editor_NotifyCanvasRefresh(gX_I32 canvasIndex,
    gX_I32 templateID, gX_U32 previousGeneration,
    gX_U32 currentGeneration, gX_I1 success);
extern gX_I0 gX_Tools_Editor_NotifyCanvasMake(gX_I32 canvasIndex,
    gX_I32 templateID, gX_U32 previousGeneration,
    gX_U32 currentGeneration, gX_I1 success);
extern gX_I0 gX_Tools_Editor_NotifyCanvasClear(gX_I32 canvasIndex);
extern gX_I1 gX_Tools_Editor_RefreshRequested(gX_I32 canvasIndex);

//opencode: file-scope toast auto-dismiss timer so gX_GUI_ShowToast can reset it
//   when a new toast replaces an old one (was block-static — rapid toasts were
//   auto-dismissed almost instantly when the previous toast was near its 3s cap).
static gX_F32 g_toastTimer = 0.0f;

//[ai: idea=GX-I303, reason="replacing a visible toast message must rebuild the message canvas"]
static gX_I1 gX_GUI_ToastNeedsRefresh(gX_I1 wasVisible,
    const gX_I8 *previous, const gX_I8 *current) {
    if (!wasVisible) return true;
    if (!previous || !current) return true;
    return strcmp((const char *)previous, (const char *)current) != 0 ? true : false;
}

gX_I0 gX_GUI_Toast_ResetTimer(gX_I0) {
    g_toastTimer = 0.0f;
}

static gX_I32 gX_GUI_Update_ClearAll(gX_I0) {
    gX_I32 errors = 0;
    gX_GUI_Canvas *canvases = gui.canvases.data;
    gX_I1 allCanvasesCleared = true;
    for (gX_U32 i = 0; i < gui.canvases.amount; i++) {
        gX_GUI_Canvas *canvas = &(canvases[i]);
        if (gui.doNotClearMenu && (i == (gX_U32)gui.menuCanvasIndex)) {
            allCanvasesCleared = false;
            continue;
        }
        if (gui.doNotClearDebugDisplay && (i == (gX_U32)gui.debugDisplayCanvasIndex)) {
            allCanvasesCleared = false;
            continue;
        }
        if (gui.doNotClearMessages && (i == (gX_U32)gui.messagesCanvasIndex)) {
            allCanvasesCleared = false;
            continue;
        }
        if (gui.doNotClearDialog && (i == (gX_U32)gui.dialogCanvasIndex)) {
            allCanvasesCleared = false;
            continue;
        }
        //opencode: removed else — else only bound to last if, caused unintended clears
        gX_U32 previousGeneration = canvas->buildGeneration;
        errors = gX_GUI_Canvas_Clear(canvas);
        (void)previousGeneration;
        gX_Tools_Editor_NotifyCanvasClear((gX_I32)i);
    }
    //opencode: a scene switch must never leave a confirm dialog behind —
    //   close it silently (no callback) so stale onOk pointers can't fire.
    if (gui.dialogOpen) {
        gui.dialogOpen = false;
        gui.dialogOnOk = NULL;
        gui.dialogOnOkData = NULL;
        gui.dialogOnCancel = NULL;
        gui.dialogOnCancelData = NULL;
        gui.dialogHasCancel = false;
        if (gui.modalCanvasID == gui.dialogCanvasIndex) gX_GUI_Modal_Close();
        {
            gX_GUI_Canvas *dc = gX_GUI_Canvas_FromIndex(gui.dialogCanvasIndex);
            if (dc) {
                gX_GUI_Canvas_Clear(dc);
                gui.canvases.meta[gui.dialogCanvasIndex].UPDATE = false;
                gui.canvases.meta[gui.dialogCanvasIndex].DRAW = false;
            }
        }
    }
    //opencode: callback contexts are owner-scoped (stored per element data
    //   module), so a partial canvas refresh preserves them automatically. Only
    //   the scroll-list geometry registry is reset when every canvas clears.
    if (allCanvasesCleared) {
        gX_GUI_Builder_Widget_ScrollList_ResetRegistry();
        gX_GUI_Focus_Clear();
        gX_GUI_PointerCapture_Clear();
    }
    gui.clearAll = false;
    return errors;
}

static gX_I32 gX_GUI_Update_Make(gX_I0) {
    gX_I32 errors = 0;
    gX_GUI_Canvas *canvases = gui.canvases.data;
    gX_TraceLog_GUI(gX_LOG_TRACE2,"Making stuff");
    for (gX_U32 i = 0; i < gui.makeAmount; i++) {
        gX_TraceLog_GUI(gX_LOG_TRACE,"i = %i",i);
        gX_I32 canvastoken = gui.canvasToken[i];
        
        if (canvastoken < 0 || (gX_U32)canvastoken >= gui.canvases.amount) {
            gX_TraceLog_GUI(gX_LOG_ERROR, "Invalid canvas token %i (max %i)", canvastoken, gui.canvases.amount);
            continue;
        }
        gX_TraceLog_GUI(gX_LOG_TRACE,"canvastoken: %i",canvastoken);
        gX_GUI_Canvas *canvas = &(canvases[canvastoken]);
        //[ai: idea=GX-I295, reason="markup dispatch stages and swaps; keep old controls until valid build"]
        gX_U32 previousGeneration = canvas->buildGeneration;
        gX_I1 markupMake = (gui.makeToken[i] == GX_GUI_TEMPLATE_MARKUP) ? 1 : 0;
        if (markupMake && !gX_GUI_Markup_Preflight()) {
            gX_TraceLog(gX_LOG_ERROR,
                "MARKUP: canvas %i kept — make preflight rejected", canvastoken);
            gX_Tools_Editor_NotifyCanvasMake(canvastoken, gui.makeToken[i],
                previousGeneration, canvas->buildGeneration, 0);
            errors++;
            continue;
        }
        //[ai: idea=GX-I334, reason="canvas clear must not reset the menu fade alpha"]
        gX_Color savedHue = canvas->canvasHue;
        gX_GUI_Builder_Widget_ScrollList_InvalidateCanvas(canvas);
        if (!markupMake) {
            gX_TraceLog_GUI(gX_LOG_TRACE,"Clearing canvas");
            errors = gX_GUI_Canvas_Clear(canvas);
            if (canvastoken == gui.menuCanvasIndex)
                canvas->canvasHue = savedHue;
        }
        
        gX_TraceLog_GUI(gX_LOG_TRACE,"Making canvas");
        gX_I32 makeErrors = gX_GUI_Make(gui.makeToken[i],canvastoken);
        gX_Tools_Editor_NotifyCanvasMake(canvastoken, gui.makeToken[i],
            previousGeneration, canvas->buildGeneration,
            (makeErrors == 0 && canvas->buildGeneration != previousGeneration) ? 1 : 0);
        //opencode: rebuild invalidates element slots — clear focus if it pointed
        //   into this canvas so Enter/Space can't activate a different element
        //   that now occupies the stale slot.
        if (gui.focusCanvasID == canvastoken) {
            gX_GUI_Focus_Clear();
        }
        if (gui.modalCanvasID == canvastoken) gui.focusFirstPending = true;
        if (gui.pointerCaptureCanvasID == canvastoken) gX_GUI_PointerCapture_Clear();
    }
    gX_TraceLog_GUI(gX_LOG_TRACE2,"Making done");
    gui.makeAmount = 0;
    gui.make = false;
    return errors;
}

static gX_I32 gX_GUI_Update_Refresh(gX_I0) {
    gX_I32 errors = 0;
    gX_GUI_Canvas *canvases = gui.canvases.data;
    
    //opencode: deferred refresh gate — if a transition owns the refresh, bail
    //   so owning canvases are not rebuilt while their callbacks are attached.
    if (gui.transition.overrideRefresh) {
        if (!gui.transition.refreshNow) return errors;
    }
    
    //opencode: element-owned callback contexts survive partial refreshes; the
    //   rebuilt canvas drops its own scroll-list geometry entries below.
    gX_TraceLog_GUI(gX_LOG_DEBUG,"Refreshing stuff");
    for (gX_U32 i = 0; i < gui.canvases.amount; i++) {
        gX_TraceLog_GUI(gX_LOG_TRACE,"i = %i",i);
        gX_GUI_Canvas *canvas = &(canvases[i]);
        if (canvas->refresh || gX_Tools_Editor_RefreshRequested((gX_I32)i)) {
            gX_U32 previousGeneration = canvas->buildGeneration;
            gX_I1 markupReload = (canvas->templateID == GX_GUI_TEMPLATE_MARKUP) ? 1 : 0;
            if (markupReload && !gX_GUI_Markup_Preflight()) {
                gX_TraceLog(gX_LOG_ERROR,
                    "MARKUP: canvas %u kept — reload preflight rejected", i);
                canvas->refresh = false;
                gX_Tools_Editor_NotifyCanvasRefresh((gX_I32)i,
                    canvas->templateID, previousGeneration,
                    canvas->buildGeneration, 0);
                errors++;
                continue;
            }
            //[ai: idea=GX-I304, reason="partial refreshes invalidate only the rebuilt canvas scroll entries"]
            //[ai: idea=GX-I334, reason="canvas clear must not reset the menu fade alpha"]
            gX_Color savedHue = canvas->canvasHue;
            gX_GUI_Builder_Widget_ScrollList_InvalidateCanvas(canvas);
            if (!markupReload) {
                gX_TraceLog_GUI(gX_LOG_TRACE,"Clearing canvas");
                errors = gX_GUI_Canvas_Clear(canvas);
                if ((gX_I32)i == gui.menuCanvasIndex)
                    canvas->canvasHue = savedHue;
            }
            
            gX_TraceLog_GUI(gX_LOG_TRACE,"Making canvas");
            gX_I32 makeErrors = gX_GUI_Make(canvas->templateID,(gX_I32)i);
            if (makeErrors != 0) errors += makeErrors;
            gX_Tools_Editor_NotifyCanvasRefresh((gX_I32)i, canvas->templateID,
                previousGeneration, canvas->buildGeneration,
                (makeErrors == 0 && canvas->buildGeneration != previousGeneration) ? 1 : 0);
            
            canvas->refresh = false;
            //opencode: rebuild invalidates element slots — clear stale focus.
            //   Do not use Focus_Clear here: it would discard the deferred
            //   restore that the toggle callback scheduled for this refresh.
            if (gui.focusCanvasID == (gX_I32)i) {
                gui.focusCanvasID = -1;
                gui.focusElementID = -1;
            }
            if (gui.modalCanvasID == (gX_I32)i) gui.focusFirstPending = true;
            if (gui.pointerCaptureCanvasID == (gX_I32)i) gX_GUI_PointerCapture_Clear();
        }
    }
    gX_TraceLog_GUI(gX_LOG_DEBUG,"Refreshing done");
    gui.refresh = false;
    gui.transition.refreshNow = false; //opencode: reset so it doesn't leak into transitions
    return errors;
}
#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I348, reason="headless test entry exercises the real refresh attribution path"]
gX_I0 gX_GUI_Test_RefreshPass(gX_I0) {
    gX_GUI_Update_Refresh();
}
#endif

//opencode: inverse-transform a screen-space point into canvas buffer space
//   using the same transform the composite applies (offset, canvasScale,
//   canvasAngle — see gX_GUI_CompositeToScreen + gX_Texture_Draw: scale and
//   rotation pivot at the UNSCALED dst center). Pointer hit testing must run
//   in this space so SLIDE/ZOOM/SKEW visuals and their interaction targets
//   stay aligned. Returns false when the canvas has no buffer (elements draw
//   untransformed in screen space) or the transform is degenerate (zero scale
//   = collapsed canvas, nothing hittable). Exported for unit tests.
gX_I1 gX_GUI_Canvas_ToBufferPoint(const gX_GUI_Canvas *canvas, gX_F32v2 screen, gX_F32v2 *out) {
    if (!canvas || !canvas->buffer.loadingState.loaded) return false;
    gX_F32 dstW = canvas->canvasBox.width;
    gX_F32 dstH = canvas->canvasBox.height;
    gX_F32 bufW = (gX_F32)canvas->buffer.width;
    gX_F32 bufH = (gX_F32)canvas->buffer.height;
    if (dstW <= 0.0f || dstH <= 0.0f || bufW <= 0.0f || bufH <= 0.0f) return false;
    gX_F32 sx = canvas->canvasScale.x;
    gX_F32 sy = canvas->canvasScale.y;
    if (sx == 0.0f || sy == 0.0f) return false;
    gX_F32 dx0 = canvas->canvasBox.x + canvas->canvasOffset.x;
    gX_F32 dy0 = canvas->canvasBox.y + canvas->canvasOffset.y;
    gX_F32 cx = dx0 + dstW * 0.5f;
    gX_F32 cy = dy0 + dstH * 0.5f;
    //opencode: unrotate (standard R(θ) with θ in degrees, y-down screen space)
    gX_F32 a = -canvas->canvasAngle * (gX_F32)gX_DEG2RAD;
    gX_F32 cosA = cosf(a), sinA = sinf(a);
    gX_F32 rx = (screen.x - cx) * cosA - (screen.y - cy) * sinA;
    gX_F32 ry = (screen.x - cx) * sinA + (screen.y - cy) * cosA;
    rx /= sx;
    ry /= sy;
    out->x = (cx + rx - dx0) * (bufW / dstW);
    out->y = (cy + ry - dy0) * (bufH / dstH);
    return true;
}

//ai: exact inverse of ToBufferPoint — buffer point to screen. Same transform
//   pieces (canvasOffset, canvasScale, canvasAngle, unscaled dst-center
//   pivot); false when the canvas has no buffer or the scale is degenerate.
gX_I1 gX_GUI_Canvas_ToScreenPoint(const gX_GUI_Canvas *canvas, gX_F32v2 buffer, gX_F32v2 *out) {
    if (!canvas || !canvas->buffer.loadingState.loaded) return false;
    gX_F32 dstW = canvas->canvasBox.width;
    gX_F32 dstH = canvas->canvasBox.height;
    gX_F32 bufW = (gX_F32)canvas->buffer.width;
    gX_F32 bufH = (gX_F32)canvas->buffer.height;
    if (dstW <= 0.0f || dstH <= 0.0f || bufW <= 0.0f || bufH <= 0.0f) return false;
    gX_F32 sx = canvas->canvasScale.x;
    gX_F32 sy = canvas->canvasScale.y;
    if (sx == 0.0f || sy == 0.0f) return false;
    gX_F32 dx0 = canvas->canvasBox.x + canvas->canvasOffset.x;
    gX_F32 dy0 = canvas->canvasBox.y + canvas->canvasOffset.y;
    gX_F32 cx = dx0 + dstW * 0.5f;
    gX_F32 cy = dy0 + dstH * 0.5f;
    gX_F32 rx = (buffer.x * (dstW / bufW)) - cx + dx0;
    gX_F32 ry = (buffer.y * (dstH / bufH)) - cy + dy0;
    gX_F32 ux = rx * sx;
    gX_F32 uy = ry * sy;
    gX_F32 a = canvas->canvasAngle * (gX_F32)gX_DEG2RAD;
    gX_F32 cosA = cosf(a), sinA = sinf(a);
    out->x = cx + ux * cosA - uy * sinA;
    out->y = cy + ux * sinA + uy * cosA;
    return true;
}

//[ai: idea=GX-I295, reason="resolve CSS/layout once before picking and reuse in paint"]
static gX_I0 gX_GUI_Update_ResolveLayouts(gX_I0) {
    gX_GUI_Canvas *canvases = gui.canvases.data;
    gX_Heap_Meta *canvasesMeta = gui.canvases.meta;
    if (!canvases) return;
    for (gX_U32 ri = 0; ri < gui.canvases.amount; ri++) {
        if (!canvasesMeta || (!canvasesMeta[ri].UPDATE
                && !canvasesMeta[ri].DRAW)) continue;
        gX_GUI_CSS_ResolveCanvas(&canvases[ri]);
        gX_GUI_Canvas_Layout_Resolve(&canvases[ri]);
        canvases[ri].layoutResolved = 1;
    }
}

//opencode: Reverse + early exit on first hit for correct topmost Z-order picking
static gX_I0 gX_GUI_OcclusionCheck_Update(gX_GUI_OcclusionCheck *oc) {
    //opencode: engine mouse already owns game coords (Update_Mouse maps).
    gX_F32v2 mouseCoord = input.mouse.coord;
    gX_GUI_Canvas *canvases = gui.canvases.data;
    gX_Heap_Meta *canvasmeta = gui.canvases.meta;
    gX_I1 insideRect = false;
    gX_I1 found = false;
    
    gui.occlusion.rect = (gX_Rectangle){0.0f,0.0f,1.0f,1.0f};
    gui.occlusion.canvasID = -1;
    gui.occlusion.elementID = -1;
    gui.occlusion.elementPtr = NULL;
    gui.occlusion.canvasPtr = NULL;

    //opencode: pointer capture — a captured drag owns the pointer even when
    //   it leaves the element rect. Released buttons drop the capture.
    if (gui.pointerCaptureActive) {
        if (!input.mouse.leftButton.DOWN) {
            gX_GUI_PointerCapture_Clear();
        } else if (gui.pointerCaptureCanvasID >= 0
            && (gX_U32)gui.pointerCaptureCanvasID < gui.canvases.amount
            && gX_GUI_Canvas_InputAllowed(gui.pointerCaptureCanvasID)) {
            gX_GUI_Canvas *captureCanvas = &canvases[gui.pointerCaptureCanvasID];
            if (gX_GUI_Canvas_Element_Eligible(captureCanvas,
                (gX_U32)gui.pointerCaptureElementID)) {
                oc->canvasID = gui.pointerCaptureCanvasID;
                oc->elementID = gui.pointerCaptureElementID;
                oc->elementPtr = &((gX_GUI_Element*)captureCanvas->elements.data)[gui.pointerCaptureElementID];
                oc->canvasPtr = captureCanvas;
                oc->rect = oc->elementPtr->rect;
                return;
            }
            gX_GUI_PointerCapture_Clear();
        } else {
            gX_GUI_PointerCapture_Clear();
        }
    }

    //opencode: reverse iteration N→0, early-exit on first hit (topmost element wins)
    for (gX_U32 i = gui.canvases.amount; i > 0; i--) {
        gX_U32 idx = i - 1;
        gX_GUI_Canvas *canvas = &(canvases[idx]);
        gX_GUI_Element *elements = canvas->elements.data;

        if (!canvasmeta || !(canvasmeta[idx].UPDATE)) continue;
        if (!gX_GUI_Canvas_InputAllowed((gX_I32)idx)) continue;

        //opencode: canvas transform for hit testing — buffered canvases test
        //   the mouse in buffer space (offset/scale/angle applied); no-buffer
        //   canvases draw elements untransformed in screen space.
        gX_F32v2 testCoord = mouseCoord;
        gX_I1 hasBuffer = canvas->buffer.loadingState.loaded;
        if (hasBuffer) {
            if (!gX_GUI_Canvas_ToBufferPoint(canvas, mouseCoord, &testCoord)) continue;
            //[ai: idea=GX-I304, reason="clipped and off-buffer canvas regions are not pickable"]
            gX_Rectangle bufferBounds = {0.0f, 0.0f,
                (gX_F32)canvas->buffer.width, (gX_F32)canvas->buffer.height};
            if (!gX_Rectangle_Point_CheckCollision(bufferBounds, testCoord)) continue;
        }
        //[ai: idea=GX-I304, reason="same enabled clip bounds picking and flat/SDF painting"]
        //[ai: idea=GX-I362, reason="shared positive-area half-open clip predicate matches painted scissor"]
        if (!gX_GUI_Canvas_ClipContainsPoint(canvas, testCoord)) continue;

        //opencode: drawing uses stable layer order, not raw heap order. Pick
        //   in its reverse order so the visually topmost eligible element wins.
        gX_U32 drawOrder[gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS];
        gX_U32 drawCount = 0;
        gX_GUI_Canvas_BuildDrawOrder(canvas, drawOrder, gX_GUI_CANVAS_DEFAULT_MAX_ELEMENTS, &drawCount);
        for (gX_U32 k = drawCount; k > 0; k--) {
            gX_U32 kdx = drawOrder[k - 1];
            //opencode: audit — only live, visible, enabled elements
            //   participate in picking. Removed slots (USED=false) and
            //   hidden/disabled controls can neither occlude nor receive
            //   clicks; a trailing removed slot can no longer act as a
            //   topmost 1x1 occluder at the canvas origin.
            if (!gX_GUI_Canvas_Element_Eligible(canvas, kdx)) continue;
            gX_GUI_Element *element = &(elements[kdx]);
            gX_Rectangle rect = element->rect;
            
            if (element->state.IGNORE_OCCLUSION) continue;
            //[ai: idea=GX-I362, reason="touching clip edges with zero overlap are not visible and not pickable"]
            if (!gX_GUI_Canvas_ClipOverlapsRect(canvas, rect)) continue;
            //opencode: hit test in canvas buffer space — the inverse composite
            //   transform keeps SLIDE/ZOOM/SKEW visuals and their targets aligned
            insideRect = gX_Rectangle_Point_CheckCollision(rect,testCoord);
            if (insideRect) {
                gui.occlusion.rect = rect;
                gui.occlusion.canvasID = (gX_I32)idx;
                gui.occlusion.elementID = (gX_I32)kdx;
                gui.occlusion.elementPtr = element;
                gui.occlusion.canvasPtr = canvas;
                found = true;
                break;
            }
        }
        if (found) break;
    }
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I295, reason="headless regression hook for resolve-before-pick ordering"]
gX_I0 gX_GUI_Test_ResolveAndPick(gX_I0) {
    gX_GUI_Update_ResolveLayouts();
    gX_GUI_OcclusionCheck_Update(&gui.occlusion);
}
#endif

//[ai: idea=GX-I303, reason="outgoing transitions suppress keyboard/gamepad focus navigation and activation"]
static gX_I1 gX_GUI_KeyboardFocusInputAllowed(gX_I0) {
    if (!gui.focusEnabled || !gui.nativeKeyboardAllowed) return false;
    if (gui.transition.out.execute) return false;
    return true;
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I303, reason="headless controls for toast refresh and focus-input gating"]
gX_I1 gX_GUI_Test_ToastNeedsRefresh(gX_I1 wasVisible,
    const gX_I8 *previous, const gX_I8 *current) {
    return gX_GUI_ToastNeedsRefresh(wasVisible, previous, current);
}

gX_I1 gX_GUI_Test_KeyboardFocusInputAllowed(gX_I0) {
    return gX_GUI_KeyboardFocusInputAllowed();
}
#endif

extern gX_I0 gX_GUI_Respond(gX_I0);
extern gX_I0 gX_GUI_Canvas_Transition_Update(gX_GUI_Canvas_Transition *tra);

//opencode: horizontal arrows adjust focused native sliders; Page keys use a larger step.
static gX_I1 gX_GUI_Focus_AdjustSlider(gX_GUI_Element *element,
    gX_I32 direction, gX_I1 coarse)
{
    gX_GUI_Element_Data *data;
    gX_F32 *value;
    gX_F32 range;
    gX_F32 screenRange;
    gX_F32 step;
    gX_F32 next;
    if (!element || element->type != gX_GUI_ELEMENT_TYPE_SLIDER) return false;
    data = gX_GUI_Element_Data_Get(element, 0);
    if (!data || !data->usePotentio || data->dst.datatype != gX_DATATYPE_F32)
        return true;
    //[ai: idea=GX-I335, reason="keyboard slider adjustment reads the current element track bounds"]
    if (element->rect.width > 0.0f) {
        data->potentio.min.x = element->rect.x;
        data->potentio.max.x = element->rect.x + element->rect.width;
    }
    //[ai: idea=GX-I307, reason="keyboard slider adjustment must resolve the bound destination before touching it"]
    if (data->resolveDstPtr)
        data->dst.ptr = data->resolveDstPtr(data, element);
    if (!data->dst.ptr) return true;
    value = (gX_F32*)data->dst.ptr;
    range = data->potentio.max.y - data->potentio.min.y;
    if (!isfinite(range) || range <= 0.0f || !isfinite(*value)) return true;
    step = range * (coarse ? 0.2f : 0.05f);
    next = *value + (direction < 0 ? -step : step);
    if (next < data->potentio.min.y) next = data->potentio.min.y;
    if (next > data->potentio.max.y) next = data->potentio.max.y;
    *value = next;
    screenRange = data->potentio.max.x - data->potentio.min.x;
    if (screenRange > 0.0f) {
        data->potentio.reg.x = data->potentio.min.x
            + ((next - data->potentio.min.y) / range) * screenRange;
    }
    return true;
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I307, reason="headless control for resolver-checked keyboard slider adjustment"]
gX_I1 gX_GUI_Test_FocusAdjustSlider(gX_GUI_Element *element,
    gX_I32 direction, gX_I1 coarse) {
    return gX_GUI_Focus_AdjustSlider(element, direction, coarse);
}
#endif

//[ai: idea=GX-I304, reason="focus traversal counts and cycles only admitted candidates"]
static gX_U32 gX_GUI_Focus_Count(gX_I32 *focusIndex) {
    gX_U32 total = 0;
    gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
    gX_Heap_Meta *meta = gui.canvases.meta;
    if (focusIndex) *focusIndex = -1;
    if (!canvases || !meta) return 0;
    for (gX_U32 ci = 0; ci < gui.canvases.amount; ci++) {
        if (!meta[ci].UPDATE) continue;
        if (!gX_GUI_Canvas_InputAllowed((gX_I32)ci)) continue;
        gX_GUI_Element *elements = (gX_GUI_Element*)canvases[ci].elements.data;
        if (!elements) continue;
        for (gX_U32 ei = 0; ei < canvases[ci].elements.amount; ei++) {
            if (!gX_GUI_Focus_Admitted((gX_I32)ci, (gX_I32)ei)) continue;
            if ((gX_I32)ci == gui.focusCanvasID
                && (gX_I32)ei == gui.focusElementID && focusIndex)
                *focusIndex = (gX_I32)total;
            total++;
        }
    }
    return total;
}

static gX_I1 gX_GUI_Focus_Cycle(gX_I1 previous) {
    gX_I32 focusIndex = -1;
    gX_U32 total = gX_GUI_Focus_Count(&focusIndex);
    if (total == 0) {
        gX_GUI_Focus_Clear();
        return false;
    }
    gX_I32 nextFocus = previous
        ? ((focusIndex <= 0) ? (gX_I32)total - 1 : focusIndex - 1)
        : ((focusIndex < 0 || focusIndex >= (gX_I32)total - 1) ? 0 : focusIndex + 1);
    gX_I32 counter = -1;
    gX_GUI_Canvas *canvases = (gX_GUI_Canvas*)gui.canvases.data;
    gX_Heap_Meta *meta = gui.canvases.meta;
    if (!canvases || !meta) return false;
    for (gX_U32 ci = 0; ci < gui.canvases.amount; ci++) {
        if (!meta[ci].UPDATE) continue;
        if (!gX_GUI_Canvas_InputAllowed((gX_I32)ci)) continue;
        gX_GUI_Element *elements = (gX_GUI_Element*)canvases[ci].elements.data;
        if (!elements) continue;
        for (gX_U32 ei = 0; ei < canvases[ci].elements.amount; ei++) {
            if (!gX_GUI_Focus_Admitted((gX_I32)ci, (gX_I32)ei)) continue;
            counter++;
            if (counter == nextFocus)
                return gX_GUI_Focus_Set((gX_I32)ci, (gX_I32)ei);
        }
    }
    return false;
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I304, reason="headless control for admitted focus traversal"]
gX_I1 gX_GUI_Test_FocusCycle(gX_I1 previous) {
    return gX_GUI_Focus_Cycle(previous);
}

//[ai: idea=GX-I357, reason="development-only probe dialog OK callback trace for live deferred dispatch witness"]
static gX_I0 gX_GUI_TestDialogOnOk(gX_I0 *userData) {
    (void)userData;
    static gX_I32 count = 0;
    count++;
    gX_I8 detail[32];
    snprintf((char*)detail, sizeof(detail), "count=%d", (int)count);
    gX_GUI_Trace_Event("dialog-probe-ok", gui.dialogCanvasIndex, -1, detail);
}

//[ai: idea=GX-I304, reason="development-only live probes for clip picking and renderer-direct modal"]
static gX_I0 gX_GUI_TestApplyEnv(gX_I0) {
    const gX_I8 *clipSpec = getenv("GX_GUI_TEST_CLIP");
    if (clipSpec && clipSpec[0]) {
        gX_I32 canvasIndex = -1, x = 0, y = 0, w = 0, h = 0;
        if (sscanf((const char*)clipSpec, "%d,%d,%d,%d,%d",
                &canvasIndex, &x, &y, &w, &h) == 5) {
            gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasIndex);
            if (canvas) {
                canvas->clipRect = (gX_Rectangle){(gX_F32)x, (gX_F32)y,
                    (gX_F32)w, (gX_F32)h};
            }
        }
    }
    //[ai: idea=GX-I354, reason="development-only canvas transform probe for composite and picking witness"]
    const gX_I8 *transformSpec = getenv("GX_GUI_TEST_CANVAS_TRANSFORM");
    if (transformSpec && transformSpec[0]) {
        const char *cursor = (const char *)transformSpec;
        char *end = NULL;
        errno = 0;
        long indexValue = strtol(cursor, &end, 10);
        gX_I1 valid = (end != cursor && errno == 0 && indexValue >= 0
            && indexValue <= (long)INT_MAX);
        cursor = end;
        gX_F32 ox = 0.0f, oy = 0.0f, sx = 1.0f, sy = 1.0f, angle = 0.0f;
        gX_F32 *fields[5] = {&ox, &oy, &sx, &sy, &angle};
        for (gX_I32 i = 0; valid && i < 5; i++) {
            if (*cursor != ',') {
                valid = false;
                break;
            }
            cursor++;
            errno = 0;
            gX_F32 value = strtof(cursor, &end);
            if (end == cursor || errno != 0 || !isfinite(value)) {
                valid = false;
                break;
            }
            *fields[i] = value;
            cursor = end;
        }
        if (valid && *cursor == '\0' && sx != 0.0f && sy != 0.0f) {
            gX_GUI_Canvas *canvas =
                gX_GUI_Canvas_FromIndex((gX_I32)indexValue);
            if (canvas) {
                canvas->canvasOffset = (gX_F32v2){ox, oy};
                canvas->canvasScale = (gX_F32v2){sx, sy};
                canvas->canvasAngle = angle;
            }
        }
    }
    static gX_I1 dialogOpened = false;
    const gX_I8 *dialogSpec = getenv("GX_GUI_TEST_DIALOG");
    if (dialogSpec && dialogSpec[0] && !dialogOpened
        && maindata.masterIndexSuccessful
        && !gui.clearAll && !maindata.masterIndexSwitched) {
#if gX_ENABLE_SCENE == 1
        if (strcmp((const char*)dialogSpec, "gfx") == 0
            && maindata.masterIndex != gX_SCENE_RENDERER_GFX)
            return;
#endif
        dialogOpened = true;
        gX_GUI_Dialog_Open("Probe Dialog", "Renderer-direct modal probe",
            "OK", "Cancel", gX_GUI_TestDialogOnOk, NULL, NULL, NULL);
    }
}
#endif

//[ai: idea=GX-I316, reason="trace slider keyboard/pad adjustments for directional parity evidence"]
static gX_I0 gX_GUI_TraceSliderAdjust(gX_GUI_Element *element,
    gX_I32 direction, gX_I1 coarse) {
    gX_F32 value = 0.0f;
    gX_GUI_Element_Data *data = gX_GUI_Element_Data_Get(element, 0);
    gX_I8 detail[64];
    if (data && data->dst.ptr && data->dst.datatype == gX_DATATYPE_F32)
        value = *(gX_F32*)data->dst.ptr;
    snprintf((char*)detail, sizeof(detail), "dir=%d coarse=%d value=%.4f",
        (int)direction, coarse ? 1 : 0, (double)value);
    gX_GUI_Trace_Event("slider-adjust", gui.focusCanvasID,
        gui.focusElementID, detail);
}

//[ai: idea=GX-I316, reason="normalize keyboard and D-pad directional editing and preserve focused controls across rebuilds"]
static gX_I0 gX_GUI_Update_KeyboardFocus(gX_I0) {
    gX_GUI_Canvas *canvases = gui.canvases.data;
    gX_I1 tabPressed;
    gX_I1 shiftDown;
    gX_I1 confirmPressed;
    gX_I1 keyUp, keyDown, keyLeft, keyRight;
    gX_I1 keyPgUp, keyPgDn, keyHome, keyEnd;
    gX_I1 gpConnected;
    gX_I1 dpadUp, dpadDown, dpadLeft, dpadRight;
    gX_I1 gpActivate, gpCancel;
    gX_I1 listNav;
    gX_I1 focusedIsTextInput = false;
    gX_GUI_Element *focusedElement = NULL;
    if (!gX_GUI_KeyboardFocusInputAllowed() || !canvases) return;
    tabPressed = input.keyboard.keys[gX_KEY_TAB].state.PRESSED;
    shiftDown = input.keyboard.keys[gX_KEY_LEFT_SHIFT].state.DOWN
        || input.keyboard.keys[gX_KEY_RIGHT_SHIFT].state.DOWN;
    confirmPressed = gX_Input_Action_Pressed(gX_BIND_CONFIRM);
    keyUp = input.keyboard.keys[gX_KEY_UP].state.PRESSED;
    keyDown = input.keyboard.keys[gX_KEY_DOWN].state.PRESSED;
    keyLeft = input.keyboard.keys[gX_KEY_LEFT].state.PRESSED;
    keyRight = input.keyboard.keys[gX_KEY_RIGHT].state.PRESSED;
    keyPgUp = input.keyboard.keys[gX_KEY_PAGE_UP].state.PRESSED;
    keyPgDn = input.keyboard.keys[gX_KEY_PAGE_DOWN].state.PRESSED;
    keyHome = input.keyboard.keys[gX_KEY_HOME].state.PRESSED;
    keyEnd = input.keyboard.keys[gX_KEY_END].state.PRESSED;
    gpConnected = input.gamepad[0].available;
    dpadUp = gpConnected
        && input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_UP].PRESSED;
    dpadDown = gpConnected
        && input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_DOWN].PRESSED;
    dpadLeft = gpConnected
        && input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_LEFT].PRESSED;
    dpadRight = gpConnected
        && input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_LEFT_FACE_RIGHT].PRESSED;
    gpActivate = gpConnected
        && input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_RIGHT_FACE_DOWN].PRESSED;
    gpCancel = gpConnected
        && input.gamepad[0].buttons[gX_GAMEPAD_BUTTON_RIGHT_FACE_RIGHT].PRESSED;
    listNav = gX_GUI_ScrollList_HandleNavKeys(keyUp || dpadUp,
        keyDown || dpadDown, keyPgUp, keyPgDn, keyHome, keyEnd);
    if (listNav) {
        keyUp = false;
        keyDown = false;
        dpadUp = false;
        dpadDown = false;
        keyPgUp = false;
        keyPgDn = false;
        keyHome = false;
        keyEnd = false;
    }
    if (gpCancel) {
        gX_I1 consolePauseMenu = gui.state.SHOW_MENU
            && (arguments.cartridgeY2K || arguments.cartridgeRay1
                || arguments.cartridgeParticle);
        if (gX_GUI_Dialog_IsOpen()) {
            gX_GUI_Dialog_Close(false);
        } else if (maindata.exitRequested) {
            maindata.exitRequested = false;
            gui.state.toastMessage[0] = '\0';
        } else if (!gX_GUI_Handle_Back() && gui.state.SHOW_MENU) {
            gui.state.SHOW_MENU = false;
            gX_GUI_Focus_Clear();
            if (consolePauseMenu)
                gX_TraceLog(gX_LOG_NOTICE, "CONSOLE_INPUT: east menu=0");
        }
    }
    if (gui.focusCanvasID >= 0 && gui.focusElementID >= 0
        && gui.focusCanvasID < (gX_I32)gui.canvases.amount) {
        gX_GUI_Canvas *fc = &canvases[gui.focusCanvasID];
        if (fc && (gX_U32)gui.focusElementID < fc->elements.amount) {
            focusedElement =
                &((gX_GUI_Element*)fc->elements.data)[gui.focusElementID];
            focusedIsTextInput =
                (focusedElement->type == gX_GUI_ELEMENT_TYPE_TEXTINPUT);
        }
    }
    //[ai: idea=GX-I328, reason="keyboard and pad slider adjustment requires an active, admitted focus"]
    if (focusedElement && focusedElement->type == gX_GUI_ELEMENT_TYPE_SLIDER
        && gX_GUI_Focus_Admitted(gui.focusCanvasID, gui.focusElementID)
        && gui.canvases.meta[gui.focusCanvasID].UPDATE) {
        if (keyLeft || dpadLeft) {
            gX_I1 coarse = shiftDown;
            if (gX_GUI_Focus_AdjustSlider(focusedElement, -1, coarse))
                gX_GUI_TraceSliderAdjust(focusedElement, -1, coarse);
            keyLeft = false;
            dpadLeft = false;
        }
        if (keyRight || dpadRight) {
            gX_I1 coarse = shiftDown;
            if (gX_GUI_Focus_AdjustSlider(focusedElement, 1, coarse))
                gX_GUI_TraceSliderAdjust(focusedElement, 1, coarse);
            keyRight = false;
            dpadRight = false;
        }
        if (keyPgDn) {
            if (gX_GUI_Focus_AdjustSlider(focusedElement, -1, true))
                gX_GUI_TraceSliderAdjust(focusedElement, -1, true);
            keyPgDn = false;
        }
        if (keyPgUp) {
            if (gX_GUI_Focus_AdjustSlider(focusedElement, 1, true))
                gX_GUI_TraceSliderAdjust(focusedElement, 1, true);
            keyPgUp = false;
        }
    }
    if (tabPressed || confirmPressed
        || (!focusedIsTextInput && (keyUp || keyDown || keyLeft || keyRight))
        || dpadUp || dpadDown || dpadLeft || dpadRight || gpActivate) {
        gX_U32 totalFocusable = gX_GUI_Focus_Count(NULL);
        if (totalFocusable == 0) {
            gX_GUI_Focus_Clear();
        } else if (confirmPressed || gpActivate) {
            if (gui.focusCanvasID >= 0 && gui.focusElementID >= 0
                && (gX_U32)gui.focusCanvasID < gui.canvases.amount
                && gui.canvases.meta[gui.focusCanvasID].UPDATE
                && gX_GUI_Focus_Admitted(gui.focusCanvasID, gui.focusElementID)) {
                gX_GUI_Canvas *fc =
                    gX_GUI_Canvas_FromIndex(gui.focusCanvasID);
                gX_GUI_Element *fe =
                    &((gX_GUI_Element*)fc->elements.data)[gui.focusElementID];
                gX_GUI_Focus_Set(gui.focusCanvasID, gui.focusElementID);
                fe->state.CLICKED_LEFT = true;
            }
        } else if (tabPressed || keyUp || keyDown || keyLeft || keyRight
                || dpadDown || dpadRight || dpadUp || dpadLeft) {
            gX_I1 cyclePrev =
                shiftDown || dpadUp || dpadLeft || keyUp || keyLeft;
            gX_GUI_Focus_Cycle(cyclePrev);
        }
    }
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I316, reason="headless control for normalized directional focus input"]
gX_I0 gX_GUI_Test_KeyboardFocusUpdate(gX_I0) {
    gX_GUI_Update_KeyboardFocus();
}
#endif

//[ai: idea=GX-I316, reason="shared pending-focus restoration after refresh keeps focused controls alive"]
static gX_I0 gX_GUI_Update_ApplyPendingFocus(gX_I0) {
    if (gui.focusRestoreCanvasID >= 0 && gui.focusRestoreElementID >= 0) {
        gX_I32 restoreCanvas = gui.focusRestoreCanvasID;
        gX_I32 restoreElement = gui.focusRestoreElementID;
        gui.focusRestoreCanvasID = -1;
        gui.focusRestoreElementID = -1;
        if (gX_GUI_Focus_Set(restoreCanvas, restoreElement))
            gui.focusFirstPending = false;
    }
    if (gui.focusFirstPending) {
        gX_GUI_Focus_First();
        gui.focusFirstPending = false;
    }
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I316, reason="headless control for post-refresh pending focus restoration"]
gX_I0 gX_GUI_Test_ApplyPendingFocus(gX_I0) {
    gX_GUI_Update_ApplyPendingFocus();
}
#endif

//[ai: idea=GX-I362, reason="clear stale focus when the active canvas clip no longer shows the focused element"]
static gX_I0 gX_GUI_Update_PruneClippedFocus(gX_I0) {
    if (gui.focusCanvasID < 0 || gui.focusElementID < 0) return;
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(gui.focusCanvasID);
    if (!canvas || !canvas->elements.data
        || (gX_U32)gui.focusElementID >= canvas->elements.amount) return;
    gX_GUI_Element *element =
        &((gX_GUI_Element*)canvas->elements.data)[gui.focusElementID];
    if (!gX_GUI_Canvas_ClipOverlapsRect(canvas, element->rect))
        gX_GUI_Focus_Clear();
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I362, reason="headless control for stale clipped-focus pruning"]
gX_I0 gX_GUI_Test_PruneClippedFocus(gX_I0) {
    gX_GUI_Update_PruneClippedFocus();
}
#endif

//ai: the east face button closes the gX-240 pause overlay through the shared Back path.
//opencode: an active ImGui tool owns native GUI input to avoid key and click-through.
gX_I0 gX_GUI_Update(gX_I0) {

    //ai: a modal/menu surface needs the OS cursor even when the scene default
    //   is CAPTURED (free-look/3D). Push UI for the menu lifetime; popping
    //   restores the scene default. The tools push their own UI owner.
    if (gui.state.SHOW_MENU || gui.modalCanvasID >= 0)
        gX_Cursor_Push(GX_CURSOR_STATE_UI, "gui-modal", 30);
    else
        gX_Cursor_Pop("gui-modal");

    gX_GUI_Canvas *canvases = gui.canvases.data;
    if (!canvases && gui.canvases.amount > 0) return;
    gX_Heap_Meta *canvasesMeta = gui.canvases.meta;
    if (canvases) {
        for (gX_U32 ri = 0; ri < gui.canvases.amount; ri++)
            canvases[ri].layoutResolved = 0;
    }
    //ai: global editor chrome also owns native GUI input. ImGui's last-frame
    //   capture flags cover floating panels, menus and active text fields;
    //   the explicit host/report probes cover the first frame of an overlay.
    extern gX_I1 gX_Tools_BugReport_IsOpen(gX_I0);
    extern gX_I1 gX_EditorHost_Active(gX_I0);
    extern gX_I1 gX_EditorPicker_IsOpen(gX_I0);
    extern gX_I1 gX_Tools_ImGui_WantsMouse(gX_I0);
    extern gX_I1 gX_Tools_ImGui_WantsKeyboard(gX_I0);
    gX_I1 hostActive = gX_EditorHost_Active();
    gX_I1 imguiMouse = gX_Tools_ImGui_WantsMouse();
    gX_EditorInput_Update();
    gui.toolsInputCaptured = gX_EditorInput_CapturesMouse() ? 1 : 0;
    {
        //ai: GX-I117 I2 — native keyboard and text get one admission result
        //    from the editor owner snapshot. Pointer has its existing path.
        gX_I1 editorKeyboard = gX_EditorInput_CapturesKeyboard();
        gX_I1 editorText = gX_EditorInput_CapturesText();
        gui.nativeKeyboardAllowed = (!gui.toolsInputCaptured && !editorKeyboard) ? 1 : 0;
        gui.nativeTextAllowed = (!editorKeyboard && !editorText) ? 1 : 0;
        gui.nativeTextConsumed = 0;
        if (!gui.nativeTextAllowed) gX_Input_ClearCharQueue();
    }
    if (gX_GUI_Trace_Enabled() && input.mouse.leftButton.PRESSED)
        gX_TraceLog(gX_LOG_INFO,
            "GUITRACE: input owner runtime=%d hostActive=%d picker=%d report=%d imguiMouse=%d captured=%d owner=%d reason=%s",
            gX_Tools_RuntimeActive(), hostActive,
            gX_EditorPicker_IsOpen(), gX_Tools_BugReport_IsOpen(),
            imguiMouse, gui.toolsInputCaptured,
            (gX_I32)gX_EditorInput_Owner(), gX_EditorInput_Reason());
    
    //opencode: markup live-reload — rate-limited mtime watch on the registered
    //   markup file (refreshes markup canvases on change)
    gX_GUI_Markup_CheckReload();
    
    //opencode: design-token live-reload — theme.json mtime watch (rate-limited);
    //   rebuilds the CSS default sheet + canvases when the theme changes
    gX_GUI_Style_CheckReload();
    
    //opencode: check buffer pool before allocating new GPU RTs (recycles after resize)
    if (maindata.backendLoaded && gui.buffer.loadingState.load && !(gui.buffer.loadingState.loaded)) {
        gX_RenderTexture_Wrapper pooled = gX_GUI_BufferPool_Fetch(gui.buffer.width, gui.buffer.height, true);
        if (pooled.loadingState.loaded) {
            gui.buffer = pooled;
        } else {
            gui.buffer.rt = gX_RenderTexture_Load_HDR(gui.buffer.width,gui.buffer.height);
        }
        gui.buffer.loadingState.load = false;
        gui.buffer.loadingState.loaded = true;
    }
    if (maindata.backendLoaded && gui.ping.loadingState.load && !(gui.ping.loadingState.loaded)) {
        gX_RenderTexture_Wrapper pooled = gX_GUI_BufferPool_Fetch(gui.ping.width, gui.ping.height, true);
        if (pooled.loadingState.loaded) {
            gui.ping = pooled;
        } else {
            gui.ping.rt = gX_RenderTexture_Load_HDR(gui.ping.width,gui.ping.height);
        }
        gui.ping.loadingState.load = false;
        gui.ping.loadingState.loaded = true;
    }
    if (maindata.backendLoaded && gui.pong.loadingState.load && !(gui.pong.loadingState.loaded)) {
        gX_RenderTexture_Wrapper pooled = gX_GUI_BufferPool_Fetch(gui.pong.width, gui.pong.height, true);
        if (pooled.loadingState.loaded) {
            gui.pong = pooled;
        } else {
            gui.pong.rt = gX_RenderTexture_Load_HDR(gui.pong.width,gui.pong.height);
        }
        gui.pong.loadingState.load = false;
        gui.pong.loadingState.loaded = true;
    }
    if (maindata.backendLoaded && gui.composite.background.loadingState.load && !(gui.composite.background.loadingState.loaded)) {
        gX_RenderTexture_Wrapper pooled = gX_GUI_BufferPool_Fetch(gui.composite.background.width, gui.composite.background.height, true);
        if (pooled.loadingState.loaded) {
            gui.composite.background = pooled;
        } else {
            gui.composite.background.rt = gX_RenderTexture_Load_HDR(gui.composite.background.width,gui.composite.background.height);
        }
        gui.composite.background.loadingState.load = false;
        gui.composite.background.loadingState.loaded = true;
    }
    //opencode: on resize/refresh, recreate GUI buffers with new render dimensions
    if (maindata.refreshOngoing) {
        //opencode: stash old buffers in pool instead of GPU free → reuse on next alloc
        if (gui.ping.loadingState.loaded)
            gX_GUI_BufferPool_Stash(gui.ping, gui.ping.width, gui.ping.height, true);
        if (gui.pong.loadingState.loaded)
            gX_GUI_BufferPool_Stash(gui.pong, gui.pong.width, gui.pong.height, true);
        if (gui.buffer.loadingState.loaded)
            gX_GUI_BufferPool_Stash(gui.buffer, gui.buffer.width, gui.buffer.height, true);
        if (gui.composite.background.loadingState.loaded)
            gX_GUI_BufferPool_Stash(gui.composite.background, gui.composite.background.width, gui.composite.background.height, true);
        //opencode: ping/pong at screen resolution for 1:1 accumulation; buffer stays at render res for models
        gui.ping.width = maindata.screenWidth;
        gui.ping.height = maindata.screenHeight;
        gui.pong.width = maindata.screenWidth;
        gui.pong.height = maindata.screenHeight;
        gui.buffer.width = maindata.renderWidth;
        gui.buffer.height = maindata.renderHeight;
        gui.composite.background.width = maindata.screenWidth;
        gui.composite.background.height = maindata.screenHeight;
        gui.ping.loadingState = (gX_LoadingState){0};
        gui.pong.loadingState = (gX_LoadingState){0};
        gui.buffer.loadingState = (gX_LoadingState){0};
        gui.composite.background.loadingState = (gX_LoadingState){0};
        gui.ping.loadingState.load = true;
        gui.pong.loadingState.load = true;
        gui.buffer.loadingState.load = true;
        gui.composite.background.loadingState.load = true;
        gui.composite.backgroundValid = false;
        // Mark all canvas buffers for reload
        //opencode: reuse outer 'canvases' instead of redeclaring
        if (canvases) {
            for (gX_U32 i = 0; i < gui.canvases.amount; i++) {
                gX_GUI_Canvas *c = &canvases[i];
                //opencode: update canvasBox to match new screen dimensions so the canvas
                //   buffer is recreated at the correct size and composited full-screen.
                //   Without this, canvasBox stays at the initial load-time window size.
                c->canvasBox.width = (gX_F32)maindata.screenWidth;
                c->canvasBox.height = (gX_F32)maindata.screenHeight;
                if (c->buffer.loadingState.loaded) {
                    gX_GUI_BufferPool_Stash(c->buffer, c->buffer.width, c->buffer.height, false);
                    c->buffer.loadingState.loaded = false;
                    c->buffer.loadingState.load = true;
                }
            }
        }
    }
    
    //opencode: deferred sub-template fade — set by title2_tp_cb when a button click
    //   triggers a sub-template switch. Transition_Fade cannot be called synchronously
    //   from within the data module update (element iteration) without crashing, so
    //   the callback sets a flag and we configure the transition here, safely outside
    //   the element update loop and before the state machine runs.
    if (gui.state.SUBTEMPLATE_FADE) {
        gui.state.SUBTEMPLATE_FADE = false;
        gX_GUI_Transition_Fade(0.15f, 0.0f, 0.15f, 0, 0);
        gui.transition.doRefreshStartMiddle = true;
        gui.transition.overrideRefresh = true;
    }
    
    if (maindata.masterIndexSwitched) {
        gX_TraceLog_GUI(gX_LOG_DEBUG,"maindata.masterIndexSwitched");
        gX_GUI_Respond();
    }
    
    //opencode: toast auto-dismiss after 3 seconds, click-to-dismiss
    {
        if (gui.state.SHOW_MSG) {
            g_toastTimer += (gX_F32)gX_FrameTime_Get();
            //opencode: click anywhere to dismiss toast immediately
            if (input.mouse.leftButton.PRESSED) {
                gui.state.SHOW_MSG = false;
                g_toastTimer = 0.0f;
                gui.state.toastMessage[0] = '\0';
                //opencode: a dismiss click belongs to the toast overlay. Do
                //   not let the same press fall through to a control behind it.
                input.mouse.leftButton.PRESSED = false;
            } else if (g_toastTimer > 3.0f) {
                gui.state.SHOW_MSG = false;
                g_toastTimer = 0.0f;
                gui.state.toastMessage[0] = '\0';
            }
        } else {
            g_toastTimer = 0.0f;
        }
    }

    //opencode: pause menu fade animation
    static gX_I1 prevShowMenu = false;
    static gX_I1 prevShowMsg = false;
    static gX_I8 prevToastMessage[sizeof(gui.state.toastMessage)] = {0};
    static gX_F32 menuAnimTimer = 0.0f;
    gX_U32 menuCanvasIndex = (gX_U32)gui.menuCanvasIndex;
    if (menuCanvasIndex < gui.canvases.amount) {
        gX_GUI_Canvas *mc = &canvases[menuCanvasIndex];
        gX_F32 fadeStep = 0.0f;
        if (!gui.style.a11y.motionReduced) {
            gX_F32 fadeMs = gui.style.a11y.motionShort > 0.0f ? gui.style.a11y.motionShort : 150.0f;
            fadeStep = (gX_F32)gX_FrameTime_Get() * (255.0f / (fadeMs / 1000.0f));
        }
        if (gui.state.SHOW_MENU) {
            if (canvasesMeta) {
                canvasesMeta[menuCanvasIndex].UPDATE = true;
                canvasesMeta[menuCanvasIndex].DRAW = true;
            }
            if (!prevShowMenu) {
                gX_GUI_Modal_Open((gX_I32)menuCanvasIndex, false);
                //opencode: rebuild escape menu when it opens
                gX_GUI_AddMake(gX_GUI_TEMPLATE_ESCAPEMENU, (gX_I32)menuCanvasIndex);
                gui.focusFirstPending = true;
                menuAnimTimer = 0.0f;
            }
            //opencode: reduced motion — snap the pause overlay to full opacity
            //   instead of fading (a11y motionReduced token)
            if (gui.style.a11y.motionReduced) {
                menuAnimTimer = 255.0f;
            }
            //opencode: fade rate follows motionShort (default 150ms ≈ 1700/s).
            //   Timer clamped to [0,255] so the close path below can't wrap
            //   a gX_U8 alpha cast (menu reopened after long open time).
            //[ai: idea=GX-I334, reason="reapply fade alpha each frame after canvas rebuilds"]
            else if (menuAnimTimer < 255.0f) {
                menuAnimTimer += fadeStep;
                if (menuAnimTimer > 255.0f) menuAnimTimer = 255.0f;
            }
            mc->canvasHue.a = (gX_U8)((gX_I32)menuAnimTimer);
        }
        else {
            //[ai: idea=GX-I333, reason="pause-menu fade-out continues across updates until alpha reaches zero before hiding"]
            //[ai: idea=GX-I334, reason="closing menu releases UPDATE/modal while DRAW finishes at zero alpha"]
            if (fadeStep > 0.0f && menuAnimTimer > 0.0f) {
                menuAnimTimer -= fadeStep;
                if (menuAnimTimer < 0.0f) menuAnimTimer = 0.0f;
            }
            else {
                menuAnimTimer = 0.0f;
            }
            mc->canvasHue.a = (gX_U8)((gX_I32)menuAnimTimer);
            if (canvasesMeta) {
                canvasesMeta[menuCanvasIndex].UPDATE = false;
                canvasesMeta[menuCanvasIndex].DRAW =
                    mc->canvasHue.a > 0 ? true : false;
            }
            if (gui.modalCanvasID == (gX_I32)menuCanvasIndex)
                gX_GUI_Modal_Close();
        }
        prevShowMenu = gui.state.SHOW_MENU ? true : false;
    }
    
    gX_U32 debugDisplayCanvasIndex = (gX_U32)gui.debugDisplayCanvasIndex;
    if (debugDisplayCanvasIndex < gui.canvases.amount) {
        if (gui.state.SHOW_DEBUGDISPLAY) {
            if (canvasesMeta) canvasesMeta[debugDisplayCanvasIndex].UPDATE = true;
            if (canvasesMeta) canvasesMeta[debugDisplayCanvasIndex].DRAW = true;
            //opencode: v0.4.1 — rebuild every frame so the stats rows
            //   (fps/scene/screen/canvases) carry live values
            canvases[debugDisplayCanvasIndex].refresh = true;
        }
        else {
            if (canvasesMeta) canvasesMeta[debugDisplayCanvasIndex].UPDATE = false;
            if (canvasesMeta) canvasesMeta[debugDisplayCanvasIndex].DRAW = false;
        }
    }
    
    gX_U32 messagesCanvasIndex = (gX_U32)gui.messagesCanvasIndex;
    if (messagesCanvasIndex < gui.canvases.amount) {
        if (gui.state.SHOW_MSG) {
            if (canvasesMeta) canvasesMeta[messagesCanvasIndex].UPDATE = true;
            if (canvasesMeta) canvasesMeta[messagesCanvasIndex].DRAW = true;
            //opencode: rebuild on toast rising edge or visible text change so
            //   the baked text carries the current toastMessage
            //[ai: idea=GX-I303, reason="replacing a visible toast updates the canvas text"]
            if (gX_GUI_ToastNeedsRefresh(prevShowMsg, prevToastMessage,
                    gui.state.toastMessage)) {
                canvases[messagesCanvasIndex].refresh = true;
                snprintf((char *)prevToastMessage, sizeof(prevToastMessage),
                    "%s", (const char *)gui.state.toastMessage);
            }
            prevShowMsg = true;
        }
        else {
            if (canvasesMeta) canvasesMeta[messagesCanvasIndex].UPDATE = false;
            if (canvasesMeta) canvasesMeta[messagesCanvasIndex].DRAW = false;
            prevShowMsg = false;
            prevToastMessage[0] = '\0';
        }
    }
    
    //opencode: if both transition and refresh are requested, let transition
    //block the refresh until the out-phase completes (prevents canvas rebuild before fade-out)
    if (gui.transition.execute && gui.refresh) {
        gui.transition.enabled = true;
        gui.transition.overrideRefresh = true;
    }
    
    if (gui.clearAll)   { gX_GUI_Update_ClearAll(); }
    if (gui.make)       { GX_PROFILE_ZONE_BEGIN("gui:make"); gX_GUI_Update_Make(); GX_PROFILE_ZONE_END("gui:make"); }
    //opencode: v0.4.0 — run the refresh pass when ANY canvas requests it.
    //   The old gate `if (gui.refresh)` meant callbacks that set only
    //   canvas->refresh (TitleSaves/TitleBack sub-view swap, menu/settings
    //   rebuilds in binding.c) NEVER rebuilt — the LOAD GAME sub-view was
    //   dead. Widget pools set both flags so they worked; the bindings did
    //   not. (The transition's deferred-refresh gate inside Update_Refresh
    //   still governs when a transition owns the rebuild.)
    {
        gX_I1 anyCanvasRefresh = false;
        gX_GUI_Canvas *rcanvases = gui.canvases.data;
        if (rcanvases) {
            for (gX_U32 ri = 0; ri < gui.canvases.amount; ri++) {
                if (rcanvases[ri].refresh
                    || gX_Tools_Editor_RefreshRequested((gX_I32)ri)) {
                    anyCanvasRefresh = true;
                    break;
                }
            }
        }
        if (gui.refresh || anyCanvasRefresh) {
            GX_PROFILE_ZONE_BEGIN("gui:refresh");
            gX_GUI_Update_Refresh();
            GX_PROFILE_ZONE_END("gui:refresh");
        }
    }

    //opencode: unified transition — single state machine (old System A + callback-based fade)
    if (gui.transition.enabled && gui.transition.execute) {
        gX_GUI_Canvas_Transition_Update(&gui.transition);
    }

#ifndef GX_LEAN_RELEASE
    //[ai: idea=GX-I304, reason="apply opt-in live clip/dialog probe overrides after rebuild"]
    gX_GUI_TestApplyEnv();
#endif

    //[ai: idea=GX-I295, reason="resolve CSS/layout before picking so hit tests match paint"]
    gX_GUI_Update_ResolveLayouts();

    //[ai: idea=GX-I362, reason="pending-focus restore and clip pruning must use resolved layout geometry"]
    //ai: a label refresh restores its own row before the first-focus fallback.
    gX_GUI_Update_ApplyPendingFocus();
    gX_GUI_Update_PruneClippedFocus();

    GX_PROFILE_ZONE_BEGIN("gui:occlusion");
    gX_GUI_OcclusionCheck_Update(&gui.occlusion);
    GX_PROFILE_ZONE_END("gui:occlusion");

    //opencode: scroll lists — wheel over the list and thumb drag run on
    //   hover (no focus needed); both request a rebuild when moved.
    if (!gui.toolsInputCaptured) {
        gX_GUI_ScrollList_UpdateWheel();
        gX_GUI_ScrollList_UpdateDrag();
    }

    //ai: make the ImGui/native arbitration observable for editor-input-check.
    if (gX_GUI_Trace_Enabled()
        && input.mouse.leftButton.PRESSED && gX_Tools_ImGui_WantsMouse())
        gX_TraceLog(gX_LOG_INFO, "GUITRACE: input-captured mouse");
    if (gX_GUI_Trace_Enabled() && gX_Tools_ImGui_WantsKeyboard()
        && (input.keyboard.keys[gX_KEY_UP].state.PRESSED
            || input.keyboard.keys[gX_KEY_DOWN].state.PRESSED
            || input.keyboard.keys[gX_KEY_LEFT].state.PRESSED
            || input.keyboard.keys[gX_KEY_RIGHT].state.PRESSED))
        gX_TraceLog(gX_LOG_INFO, "GUITRACE: input-captured keyboard");

    //opencode: click-to-focus through the centralized helper so state bits
    //   and focus IDs cannot diverge. A modal scopes outside clicks: they
    //   either dismiss it or are swallowed, never reaching background.
    if (gui.focusEnabled && !gui.toolsInputCaptured
        && (input.mouse.leftButton.PRESSED || input.mouse.rightButton.PRESSED)) {
        gX_I1 clickedOnFocusable = false;
        if (gui.occlusion.canvasID >= 0 && gui.occlusion.elementID >= 0) {
            clickedOnFocusable = gX_GUI_Focus_Set(gui.occlusion.canvasID,
                gui.occlusion.elementID);
        }
        if (!clickedOnFocusable) {
            if (gui.modalCanvasID >= 0) {
                if (gui.modalDismissOnOutside) gX_GUI_Modal_Close();
            } else {
                gX_GUI_Focus_Clear();
            }
        }
    }

    if (!gui.toolsInputCaptured && input.mouse.leftButton.PRESSED && gui.occlusion.canvasID >= 0
        && gui.occlusion.elementID >= 0) {
        gX_GUI_Element *oe = gui.occlusion.elementPtr;
        if (oe && oe->state.DRAGGABLE_LEFT) {
            gX_GUI_PointerCapture_Begin(gui.occlusion.canvasID, gui.occlusion.elementID);
        }
    }

    //[ai: idea=GX-I303, reason="outgoing transition blocks keyboard/gamepad focus navigation and activation"]
    gX_GUI_Update_KeyboardFocus();

    //opencode: auto-focus first FOCUSABLE element on scene change
    //   Runs AFTER Make/Refresh so new canvases have their elements
    if (maindata.masterIndexSwitched) {
        gX_GUI_Focus_Clear();
    }

    if (canvases) {
        GX_PROFILE_ZONE_BEGIN("gui:canvas_updates");
        for (gX_U32 i = 0; i < gui.canvases.amount; i++) {
            gX_GUI_Canvas *canvas = &canvases[i];
            if (gui.canvases.meta[i].UPDATE) {
                gX_GUI_Canvas_Update(canvas);
            }
        }
        GX_PROFILE_ZONE_END("gui:canvas_updates");
    }

    //ai: GX-I117 I2 — bytes typed with no admitted text owner are dropped
    //    rather than surviving into a later focus. The dedicated gX queue is
    //    separate from the raylib/ImGui character queue.
    if (!gui.nativeTextConsumed) gX_Input_ClearCharQueue();

    if (maindata.masterIndexSwitched && !gX_GUI_Modal_IsOpen()) gX_GUI_Focus_First();

    //ai: GX-I114 G1 — drain a dialog close requested inside element dispatch
    //    only after every canvas update has returned. The dialog canvas and
    //    its callback data heap are no longer executing at this point.
    gX_GUI_Dialog_FlushPending();
    //[ai: idea=GX-I307, reason="drain deferred lab Back teardown after canvas dispatch completes"]
    gX_GUI_Template_Lab_FlushPending();
    if (!input.mouse.leftButton.DOWN) gX_GUI_PointerCapture_Clear();

}
