/**********************************************************************************************
*
*   [gX: src/gui/markup.c]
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


#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <sys/stat.h>

#include "markup.h"
#include "builder.h"
#include "canvas.h"
#include "binding.h"
#include "element/element.h"
#include "templates/template_registry.h"

#include "gui.h" // gui canvases + refresh (CheckReload)
#include "../common/marshal/marshal.h"

#include "../common/log.h"
#include "../common/marshal/marshal.h"
#include "../main.h"
#include "../module/module.h"

extern gX_I0 gX_Tools_NotifyMarkupBuiltByPath(gX_I32 canvasIndex,
    const gX_I8 *sourcePath, gX_U32 generation);
extern gX_I0 gX_Tools_Editor_NotifyMarkupSourceBuilt(gX_I32 canvasIndex,
    const gX_I8 *sourcePath, gX_U32 generation);

//opencode: markup loader — schema-driven element tree → builder calls.

#define GX_MARKUP_ELEMENT_MAX 128

//=============================================================================
// schema — element fields (shared by root + nested children heaps)
//=============================================================================

//[ai: idea=GX-I302, reason="extend the markup element schema with container layout and onclick recovery"]
#define GX_MARKUP_ELEMENT_FIELD_COUNT 60

static gX_U32 gX_MarkupElement_Children_Count(gX_I0 *base) {
    gX_MarkupElement *e = (gX_MarkupElement*)base;
    return e->children.amount;
}
static gX_I0 *gX_MarkupElement_Children_At(gX_I0 *base, gX_U32 index) {
    gX_MarkupElement *e = (gX_MarkupElement*)base;
    if (index >= e->children.amount) return NULL;
    if (!e->children.meta[index].USED) return NULL;
    return gX_Heap_SeekPtr_Index(&e->children, index);
}
static gX_I32 gX_MarkupElement_Children_Add(gX_I0 *base) {
    gX_MarkupElement *e = (gX_MarkupElement*)base;
    if (!e->children.state.INITIALIZED) {
        gX_Heap_Zero(&e->children);
        gX_Heap_SetBlockSize(&e->children, sizeof(gX_MarkupElement));
        gX_Heap_SetMax(&e->children, GX_MARKUP_ELEMENT_MAX);
        gX_Heap_SetAmount(&e->children, 0);
        gX_Heap_Init(&e->children);
    }
    gX_MarkupElement *c = gX_Heap_Add_FirstEmpty_NoPtr(&e->children);
    if (!c) return -1;
    memset(c, 0, sizeof(*c));
    c->visible = true;
    gX_U32 idx = (gX_U32)(c - (gX_MarkupElement*)e->children.data);
    return (gX_I32)idx;
}

static gX_U32 gX_Markup_Elements_Count(gX_I0 *base) {
    gX_Markup *m = (gX_Markup*)base;
    return m->elements.amount;
}
static gX_I0 *gX_Markup_Elements_At(gX_I0 *base, gX_U32 index) {
    gX_Markup *m = (gX_Markup*)base;
    if (index >= m->elements.amount) return NULL;
    if (!m->elements.meta[index].USED) return NULL;
    return gX_Heap_SeekPtr_Index(&m->elements, index);
}
static gX_I32 gX_Markup_Elements_Add(gX_I0 *base) {
    gX_Markup *m = (gX_Markup*)base;
    if (!m->elements.state.INITIALIZED) {
        gX_Heap_Zero(&m->elements);
        gX_Heap_SetBlockSize(&m->elements, sizeof(gX_MarkupElement));
        gX_Heap_SetMax(&m->elements, GX_MARKUP_ELEMENT_MAX);
        gX_Heap_SetAmount(&m->elements, 0);
        gX_Heap_Init(&m->elements);
    }
    gX_MarkupElement *e = gX_Heap_Add_FirstEmpty_NoPtr(&m->elements);
    if (!e) return -1;
    memset(e, 0, sizeof(*e));
    e->visible = true;
    gX_U32 idx = (gX_U32)(e - (gX_MarkupElement*)m->elements.data);
    return (gX_I32)idx;
}

//opencode: markup element type is required to select its renderer/widget path.
static gX_SchemaField gX_markupElementFields[GX_MARKUP_ELEMENT_FIELD_COUNT] = {
    GX_SCHEMA_REQUIRED_STRING("type", gX_MarkupElement, type),
    GX_SCHEMA_STRING("name",    gX_MarkupElement, name),
    GX_SCHEMA_STRING_EMPTY("description", gX_MarkupElement, description),
    GX_SCHEMA_STRING("class",   gX_MarkupElement, cssClass),
    GX_SCHEMA_STRING("style",   gX_MarkupElement, cssStyle),
    GX_SCHEMA_F32("gx",        gX_MarkupElement, gx),
    GX_SCHEMA_F32("gy",        gX_MarkupElement, gy),
    GX_SCHEMA_F32("gw",        gX_MarkupElement, gw),
    GX_SCHEMA_F32("gh",        gX_MarkupElement, gh),
    GX_SCHEMA_COLOR("color",   gX_MarkupElement, color),
    GX_SCHEMA_STRING("text",   gX_MarkupElement, text),
    GX_SCHEMA_F32("fontSize",  gX_MarkupElement, fontSize),
    //[ai: idea=GX-I300, reason="optional property fields preserve old markup and explicit false/zero values via present flags"]
    GX_SCHEMA_COLOR_DEF("textColor", gX_MarkupElement, textColor, 0, 0, 0, 0),
    GX_SCHEMA_F32_DEF("textOffsetX", gX_MarkupElement, textOffsetX, 0.0),
    GX_SCHEMA_F32_DEF("textOffsetY", gX_MarkupElement, textOffsetY, 0.0),
    GX_SCHEMA_I32_DEF("textSpacing", gX_MarkupElement, textSpacing, 0),
    GX_SCHEMA_F32_DEF("textLineSpacing", gX_MarkupElement, textLineSpacing, 0.0),
    GX_SCHEMA_BOOL_DEF("textWrap", gX_MarkupElement, textWrap, 0),
    GX_SCHEMA_BOOL_DEF("textSdf", gX_MarkupElement, textSdf, 0),
    GX_SCHEMA_BOOL_DEF("textAutoShrink", gX_MarkupElement, textAutoShrink, 0),
    GX_SCHEMA_BOOL_DEF("textDraw", gX_MarkupElement, textDraw, 0),
    GX_SCHEMA_BOOL_DEF("textPresent", gX_MarkupElement, textPresent, 0),
    GX_SCHEMA_F32_DEF("marginTop", gX_MarkupElement, margin[0], 0.0),
    GX_SCHEMA_F32_DEF("marginRight", gX_MarkupElement, margin[1], 0.0),
    GX_SCHEMA_F32_DEF("marginBottom", gX_MarkupElement, margin[2], 0.0),
    GX_SCHEMA_F32_DEF("marginLeft", gX_MarkupElement, margin[3], 0.0),
    GX_SCHEMA_F32_DEF("flexGrow", gX_MarkupElement, flexGrow, 0.0),
    GX_SCHEMA_F32_DEF("flexMinW", gX_MarkupElement, flexMin[0], 0.0),
    GX_SCHEMA_F32_DEF("flexMinH", gX_MarkupElement, flexMin[1], 0.0),
    GX_SCHEMA_F32_DEF("flexMaxW", gX_MarkupElement, flexMax[0], 0.0),
    GX_SCHEMA_F32_DEF("flexMaxH", gX_MarkupElement, flexMax[1], 0.0),
    GX_SCHEMA_I32_DEF("tag", gX_MarkupElement, tag, 0),
    GX_SCHEMA_F32_DEF("cornerRadius", gX_MarkupElement, cornerRadius, 0.0),
    GX_SCHEMA_BOOL_DEF("extrasPresent", gX_MarkupElement, extrasPresent, 0),
    GX_SCHEMA_F32_DEF("scaleX", gX_MarkupElement, scaleX, 0.0),
    GX_SCHEMA_F32_DEF("scaleY", gX_MarkupElement, scaleY, 0.0),
    GX_SCHEMA_F32_DEF("angle", gX_MarkupElement, angle, 0.0),
    GX_SCHEMA_BOOL_DEF("transformPresent", gX_MarkupElement, transformPresent, 0),
    { .key = "stateBits", .fieldType = GX_SCHEMA_SCALAR, .datatype = gX_DATATYPE_U32,
      .offset = offsetof(gX_MarkupElement, stateBits),
      .missingSeverity = GX_SCHEMA_MISSING_IGNORE },
    { .key = "renderBits", .fieldType = GX_SCHEMA_SCALAR, .datatype = gX_DATATYPE_U32,
      .offset = offsetof(gX_MarkupElement, renderBits),
      .missingSeverity = GX_SCHEMA_MISSING_IGNORE },
    GX_SCHEMA_BOOL_DEF("statePresent", gX_MarkupElement, statePresent, 0),
    GX_SCHEMA_BOOL_DEF("renderPresent", gX_MarkupElement, renderPresent, 0),
    GX_SCHEMA_BOOL_DEF("colorPresent", gX_MarkupElement, colorPresent, 0),
    GX_SCHEMA_STRING("texture",gX_MarkupElement, texture),
    GX_SCHEMA_STRING("shader", gX_MarkupElement, shader),
    GX_SCHEMA_STRING("display",gX_MarkupElement, display),
    //[ai: idea=GX-I302, reason="persist container layout properties edited in the GUI editor"]
    GX_SCHEMA_STRING_EMPTY("justify", gX_MarkupElement, justify),
    GX_SCHEMA_STRING_EMPTY("align", gX_MarkupElement, align),
    GX_SCHEMA_F32_DEF("gap", gX_MarkupElement, gap, 0.0),
    GX_SCHEMA_F32_DEF("paddingTop", gX_MarkupElement, padding[0], 0.0),
    GX_SCHEMA_F32_DEF("paddingRight", gX_MarkupElement, padding[1], 0.0),
    GX_SCHEMA_F32_DEF("paddingBottom", gX_MarkupElement, padding[2], 0.0),
    GX_SCHEMA_F32_DEF("paddingLeft", gX_MarkupElement, padding[3], 0.0),
    GX_SCHEMA_BOOL_DEF("wrap", gX_MarkupElement, wrap, 0),
    GX_SCHEMA_U32("layer",     gX_MarkupElement, layer),
    GX_SCHEMA_BOOL("visible",  gX_MarkupElement, visible),
    GX_SCHEMA_BOOL("centerX",  gX_MarkupElement, centerX),
    GX_SCHEMA_BOOL("centerY",  gX_MarkupElement, centerY),
    GX_SCHEMA_STRING("onclick",gX_MarkupElement, onclick),
    GX_SCHEMA_HEAP("children", gX_MarkupElement, children,
                   gX_MarkupElement_Children_Count, gX_MarkupElement_Children_At,
                   gX_MarkupElement_Children_Add,
                   gX_markupElementFields,
                   GX_MARKUP_ELEMENT_FIELD_COUNT),
};

static gX_SchemaField gX_markupFields[] = {
    GX_SCHEMA_STRING("name",     gX_Markup, name),
    GX_SCHEMA_STRING("description", gX_Markup, description),
    GX_SCHEMA_STRING("css",      gX_Markup, css),
    GX_SCHEMA_STRING("script",   gX_Markup, script),
    GX_SCHEMA_I32("templateID", gX_Markup, templateID),
    GX_SCHEMA_HEAP("elements",   gX_Markup, elements,
                   gX_Markup_Elements_Count, gX_Markup_Elements_At,
                   gX_Markup_Elements_Add,
                   gX_markupElementFields,
                   GX_MARKUP_ELEMENT_FIELD_COUNT),
};

//=============================================================================
// lifecycle
//=============================================================================

//[ai: idea=GX-I295, reason="reject excess total/depth/children before a canvas is cleared or mutated"]
static gX_I1 gX_Markup_ValidateHeap(const gX_Heap *heap, gX_U32 maxItems,
    gX_I32 depth, gX_U32 *total) {
    if (heap->amount == 0) return 1;
    if (!heap->data || !heap->meta) return 0;
    const gX_MarkupElement *elements = (const gX_MarkupElement *)heap->data;
    gX_U32 live = 0;
    for (gX_U32 i = 0; i < heap->amount; i++) {
        if (!heap->meta[i].USED) continue;
        live++;
        if (live > maxItems || *total >= GX_MARKUP_ELEMENT_MAX) return 0;
        (*total)++;
        const gX_MarkupElement *element = &elements[i];
        if (element->children.amount > 0) {
            if (depth >= 8) return 0;
            if (!gX_Markup_ValidateHeap(&element->children,
                    (gX_U32)gX_GUI_ELEMENT_DEFAULT_MAX_LAYOUT_CHILDREN,
                    depth + 1, total)) return 0;
        }
    }
    return 1;
}

gX_I1 gX_GUI_Markup_Validate(const gX_Markup *markup, gX_U32 *outTotal) {
    if (!markup) return 0;
    gX_U32 total = 0;
    gX_I1 valid = gX_Markup_ValidateHeap(&markup->elements,
        (gX_U32)GX_MARKUP_ELEMENT_MAX, 0, &total);
    if (outTotal) *outTotal = total;
    return valid;
}

gX_I32 gX_GUI_Markup_Load(gX_Markup *markup, const gX_I8 *path) {
    if (!markup || !path) return 1;
    memset(markup, 0, sizeof(*markup));
    gX_I32 err = gX_Marshal_Load(gX_markupFields,
        (gX_U32)(sizeof(gX_markupFields) / sizeof(gX_markupFields[0])),
        markup, path);
    if (err != 0) {
        gX_TraceLog(gX_LOG_ERROR, "MARKUP: failed to load '%s'", path);
        gX_GUI_Markup_Clear(markup);
        return err;
    }
    gX_U32 total = 0;
    if (!gX_GUI_Markup_Validate(markup, &total)) {
        gX_TraceLog(gX_LOG_ERROR,
            "MARKUP: rejected '%s' (total/depth/children limits)", path);
        gX_GUI_Markup_Clear(markup);
        return 2;
    }
    gX_TraceLog(gX_LOG_INFO, "MARKUP: loaded '%s' (%d root elements)", path,
        (gX_I32)markup->elements.amount);
    return 0;
}

static gX_I0 gX_MarkupElement_ClearChildren(gX_MarkupElement *element) {
    if (!element || !element->children.state.INITIALIZED) return;
    gX_MarkupElement *children = element->children.data;
    if (children) {
        for (gX_U32 i = 0; i < element->children.amount; i++)
            gX_MarkupElement_ClearChildren(&children[i]);
    }
    gX_Heap_DeInit(&element->children);
}

gX_I0 gX_GUI_Markup_Clear(gX_Markup *markup) {
    if (!markup) return;
    if (markup->elements.state.INITIALIZED) {
        gX_MarkupElement *elements = markup->elements.data;
        if (elements) {
            for (gX_U32 i = 0; i < markup->elements.amount; i++)
                gX_MarkupElement_ClearChildren(&elements[i]);
        }
        gX_Heap_DeInit(&markup->elements);
    }
    memset(markup, 0, sizeof(*markup));
}

//opencode: v0.4.0 — markup save: schema-driven write (same field tables as
//   Load, via gX_Marshal_Save's format-by-extension dispatch). The GUI editor
//   round-trips a live canvas through this: snapshot canvas → markup tree →
//   save, then hot-reload picks it up.
gX_I32 gX_GUI_Markup_Save(gX_Markup *markup, const gX_I8 *path) {
    if (!markup || !path) return 1;
    gX_I32 err = gX_Marshal_Save(gX_markupFields,
        (gX_U32)(sizeof(gX_markupFields) / sizeof(gX_markupFields[0])),
        markup, path);
    if (err != 0) {
        gX_TraceLog(gX_LOG_ERROR, "MARKUP: failed to save '%s'", path);
        return err;
    }
    gX_TraceLog(gX_LOG_INFO, "MARKUP: saved '%s' (%d root elements)", path,
        (gX_I32)markup->elements.amount);
    return 0;
}

//=============================================================================
// onclick → script binding context stored with the owning element
//=============================================================================

//opencode: invoked by gX_GUI_OnClick when a markup element with an onclick
//   attribute is clicked — runs the named handler in the markup's script.
static gX_I0 gX_Markup_OnClick_Script(gX_I0 *userData) {
    gX_GUI_Element_Data *data = (gX_GUI_Element_Data*)userData;
    gX_I8 *funcName = data
        ? (gX_I8*)data->callbackCtx.bytes : NULL;
    if (!data || !data->format[0] || !funcName || !funcName[0]) return;
    //opencode: module-provided handler (gx_shell runs the script function);
    //   the host logs the module hint when none is loaded.
    gX_Module_MarkupClick(data->format, funcName);
}

static gX_I0 gX_Markup_BindOnClick(gX_GUI_Element *element, const gX_I8 *scriptPath, const gX_I8 *funcName) {
    if (!element || !scriptPath || !funcName) return;
    gX_I8 handler[64] = {0};
    //opencode: accept both "handler" and "handler()" forms
    snprintf(handler, sizeof(handler), "%s", funcName);
    gX_I8 *paren = strchr(handler, '(');
    if (paren) *paren = '\0';
    gX_GUI_Element_MakeClickable(element);
    if (!gX_GUI_OnClick_Context(element, gX_Markup_OnClick_Script,
        handler, sizeof(handler))) {
        gX_TraceLog_GUI(gX_LOG_WARNING,
            "MARKUP: onclick '%s' could not store owner context", funcName);
        return;
    }
    for (gX_U32 i = 0; i < element->datas.amount; i++) {
        gX_GUI_Element_Data *data = gX_GUI_Element_Data_Get(element, i);
        if (!data || data->funcPtr != gX_Markup_OnClick_Script) continue;
        snprintf(data->format, sizeof(data->format), "%s", scriptPath);
        data->callbackReceivesOwnerData = true;
        return;
    }
    gX_TraceLog_GUI(gX_LOG_WARNING,
        "MARKUP: onclick '%s' could not resolve owner data", funcName);
}

//[ai: idea=GX-I302, reason="recover the authored onclick handler and script from a live markup callback"]
gX_I1 gX_GUI_Markup_OnClickInfo(const gX_GUI_Element *element,
    gX_I8 *handler, gX_U32 handlerCapacity,
    gX_I8 *script, gX_U32 scriptCapacity) {
    if (handler && handlerCapacity) handler[0] = '\0';
    if (script && scriptCapacity) script[0] = '\0';
    if (!element || element->datas.amount == 0 || !element->datas.data) return 0;
    const gX_GUI_Element_Data *datas =
        (const gX_GUI_Element_Data *)element->datas.data;
    for (gX_U32 i = 0; i < element->datas.amount; i++) {
        if (element->datas.meta && !element->datas.meta[i].USED) continue;
        const gX_GUI_Element_Data *data = &datas[i];
        if (!data->isFunctionPtr || !data->funcPtr
            || data->funcPtr != gX_Markup_OnClick_Script) continue;
        const gX_I8 *rawHandler = (const gX_I8 *)data->callbackCtx.bytes;
        if (handler && handlerCapacity) {
            gX_U32 len = 0;
            while (len + 1 < handlerCapacity
                && len < sizeof(data->callbackCtx.bytes) && rawHandler[len]) {
                handler[len] = rawHandler[len];
                len++;
            }
            handler[len] = '\0';
        }
        if (script && scriptCapacity) {
            gX_U32 len = 0;
            while (len + 1 < scriptCapacity && data->format[len]) {
                script[len] = data->format[len];
                len++;
            }
            script[len] = '\0';
        }
        return 1;
    }
    return 0;
}

//=============================================================================
// build — markup tree → element builder
//=============================================================================

//opencode: case-insensitive type match — editor snapshots write the enum
//   strings (BUTTON/PANEL/LABEL), hand-authored markup uses lowercase; both
//   must select the same widget path.
static gX_I1 gX_Markup_StringIs(const gX_I8 *value, const gX_I8 *t) {
    if (!value || !t) return 0;
    for (gX_U32 i = 0; t[i]; i++) {
        gX_I8 c = value[i];
        if (c >= 'A' && c <= 'Z') c = (gX_I8)(c + ('a' - 'A'));
        if (c != t[i]) return 0;
    }
    return value[strlen(t)] == '\0';
}

static gX_I1 gX_Markup_TypeIs(const gX_MarkupElement *e, const gX_I8 *t) {
    if (!e) return false;
    if (e->type[0] == '\0') return true;
    return gX_Markup_StringIs(e->type, t);
}

static gX_I8 gX_markupBuildScriptPath[128] = {0};

static gX_U32 gX_Markup_StateCapMask(gX_I0) {
    gX_GUI_Element_State_Bitmask mask;
    memset(&mask, 0, sizeof(mask));
    mask.state.HOVERABLE = 1;
    mask.state.TOGGLEABLE = 1;
    mask.state.CLICKABLE_LEFT = 1;
    mask.state.PRESSABLE_LEFT = 1;
    mask.state.DRAGGABLE_LEFT = 1;
    mask.state.IGNORE_OCCLUSION = 1;
    mask.state.FOCUSABLE = 1;
    mask.state.DISABLED = 1;
    return mask.bits;
}

static gX_I0 gX_Markup_ApplyExtras(gX_MarkupElement *e,
    gX_GUI_Element *element) {
    if (!e || !element) return;
    if (e->description[0]) {
        strncpy((char *)element->description, (const char *)e->description,
            sizeof(element->description) - 1);
        element->description[sizeof(element->description) - 1] = '\0';
    } else {
        element->description[0] = '\0';
    }
    for (gX_U32 i = 0; i < 4; i++) element->margin[i] = e->margin[i];
    element->flexGrow = e->flexGrow;
    element->flexMin[0] = e->flexMin[0];
    element->flexMin[1] = e->flexMin[1];
    element->flexMax[0] = e->flexMax[0];
    element->flexMax[1] = e->flexMax[1];
    element->tag = e->tag;
    if (e->extrasPresent || e->cornerRadius != 0.0f)
        element->cornerRadius = e->cornerRadius;
}

static gX_I0 gX_Markup_ApplyVisual(gX_MarkupElement *e,
    gX_GUI_Element *element) {
    if (!e || !element) return;
    gX_Markup_ApplyExtras(e, element);
    if (e->transformPresent) {
        element->params.scale = (gX_F32v2){e->scaleX, e->scaleY};
        element->params.angle = e->angle;
    }
    if (e->statePresent) {
        gX_U32 capMask = gX_Markup_StateCapMask();
        gX_GUI_Element_State_Bitmask sb;
        sb.state = element->state;
        sb.bits = (sb.bits & ~capMask) | (e->stateBits & capMask);
        element->state = sb.state;
    }
    if (e->renderPresent) {
        gX_GUI_Element_Rendering_Bitmask rb;
        rb.bits = e->renderBits;
        element->stateRendering = rb.rendering;
    }
}

//[ai: idea=GX-I302, reason="apply authored container layout properties during markup build"]
static gX_I0 gX_Markup_ApplyLayout(gX_MarkupElement *e, gX_GUI_Builder *b) {
    if (!e || !b || !b->curLayout) return;
    if (e->display[0]) {
        if (gX_Markup_StringIs(e->display, "row")
            || gX_Markup_StringIs(e->display, "flex-row"))
            gX_GUI_Builder_Layout_Display(b, gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_ROW);
        else if (gX_Markup_StringIs(e->display, "flex-col")
            || gX_Markup_StringIs(e->display, "flex-column"))
            gX_GUI_Builder_Layout_Display(b, gX_GUI_ELEMENT_LAYOUT_DISPLAY_FLEX_COL);
        else
            gX_GUI_Builder_Layout_Display(b, gX_GUI_ELEMENT_LAYOUT_DISPLAY_BLOCK);
    }
    if (e->justify[0]) {
        gX_I32 justify = gX_GUI_ELEMENT_LAYOUT_JUSTIFY_START;
        if (gX_Markup_StringIs(e->justify, "center"))
            justify = gX_GUI_ELEMENT_LAYOUT_JUSTIFY_CENTER;
        else if (gX_Markup_StringIs(e->justify, "end"))
            justify = gX_GUI_ELEMENT_LAYOUT_JUSTIFY_END;
        else if (gX_Markup_StringIs(e->justify, "space-between")
            || gX_Markup_StringIs(e->justify, "space_between"))
            justify = gX_GUI_ELEMENT_LAYOUT_JUSTIFY_SPACE_BETWEEN;
        gX_GUI_Builder_Layout_Justify(b, justify);
    }
    if (e->align[0]) {
        gX_I32 align = gX_GUI_ELEMENT_LAYOUT_ALIGN_STRETCH;
        if (gX_Markup_StringIs(e->align, "start"))
            align = gX_GUI_ELEMENT_LAYOUT_ALIGN_START;
        else if (gX_Markup_StringIs(e->align, "center"))
            align = gX_GUI_ELEMENT_LAYOUT_ALIGN_CENTER;
        else if (gX_Markup_StringIs(e->align, "end"))
            align = gX_GUI_ELEMENT_LAYOUT_ALIGN_END;
        gX_GUI_Builder_Layout_Align(b, align);
    }
    gX_GUI_Builder_Layout_Gap(b, e->gap);
    gX_GUI_Builder_Layout_Padding(b, e->padding[0], e->padding[1],
        e->padding[2], e->padding[3]);
    gX_GUI_Builder_Layout_Wrap(b, e->wrap ? 1 : 0);
}

//[ai: idea=GX-I302, reason="share shader/text/texture/onclick/visual build between leaves and containers"]
static gX_I0 gX_Markup_BuildContent(gX_MarkupElement *e, gX_GUI_Builder *b) {
    if (!e || !b || !b->currentElement) return;
    if (e->shader[0]) {
        gX_GUI_Builder_Shader_Begin(b);
            gX_GUI_Builder_Shader_Frag(b, e->shader);
            gX_GUI_Builder_Shader_Draw(b, false);
        gX_GUI_Builder_Shader_End(b);
    }
    if (e->textPresent || e->text[0]) {
        gX_GUI_Builder_Text_Begin(b);
            gX_GUI_Builder_Text_Set(b, e->text);
            if (e->fontSize > 0.0f) gX_GUI_Builder_Text_FontSize(b, e->fontSize);
            if (e->textPresent) {
                gX_GUI_Builder_Text_Color(b, e->textColor);
                gX_GUI_Builder_Text_Offset(b, e->textOffsetX, e->textOffsetY);
                gX_GUI_Builder_Text_Spacing(b, e->textSpacing);
                gX_GUI_Builder_Text_LineSpacing(b, e->textLineSpacing);
                gX_GUI_Builder_Text_Wrap(b, e->textWrap);
                gX_GUI_Builder_Text_Sdf(b, e->textSdf);
                gX_GUI_Builder_Text_AutoShrink(b, e->textAutoShrink);
                gX_GUI_Builder_Text_Draw(b, e->textDraw);
            }
            if (e->centerX) b->currentElement->stateRendering.TEXT_CENTER_X = true;
            if (e->centerY) b->currentElement->stateRendering.TEXT_CENTER_Y = true;
        gX_GUI_Builder_Text_End(b);
    }
    if (e->texture[0]) {
        gX_GUI_Builder_Texture_Begin(b);
            gX_GUI_Builder_Texture_File(b, e->texture);
            if (e->shader[0]) gX_GUI_Builder_Texture_Shader(b, 0);
        gX_GUI_Builder_Texture_End(b);
    }
    if (e->onclick[0]) {
        gX_Markup_BindOnClick(b->currentElement, gX_markupBuildScriptPath, e->onclick);
    }
    gX_Markup_ApplyVisual(e, b->currentElement);
}

static gX_I1 gX_GUI_Markup_BuildElement(gX_MarkupElement *e,
    gX_GUI_Builder *b, gX_I1 parentVisible) {
    if (!e) return 0;
    gX_I1 visible = parentVisible && e->visible;
    gX_I1 isContainer = (e->children.amount > 0)
        || gX_Markup_TypeIs(e, "container");
    
    if (isContainer) {
        //opencode: containers are layout elements — Layout_Begin creates the
        //   element WITH the layout module (no separate element first)
        if (!gX_GUI_Builder_Layout_Begin(b, e->gx, e->gy, e->gw, e->gh))
            return 0;
        gX_GUI_Element *ce = b->currentElement;
        if (!ce) {
            gX_GUI_Builder_Layout_End(b);
            return 0;
        }
        ce->type = gX_GUI_ELEMENT_TYPE_CONTAINER;
        ce->visible = visible;
        if (e->name[0])     gX_GUI_Builder_Name(b, e->name);
        if (e->cssClass[0]) gX_GUI_Builder_Class(b, e->cssClass);
        if (e->cssStyle[0]) gX_GUI_Builder_Style(b, e->cssStyle);
        if (e->layer != 0)  ce->layer = (gX_U8)e->layer;
        if (e->colorPresent
            || e->color.r != 0 || e->color.g != 0 || e->color.b != 0 || e->color.a != 0) {
            ce->color = e->color;
        }
        gX_Markup_ApplyLayout(e, b);
        gX_Markup_BuildContent(e, b);
        gX_MarkupElement *kids = e->children.data;
        gX_I1 ok = 1;
        for (gX_U32 k = 0; k < e->children.amount; k++) {
            if (!e->children.meta[k].USED) continue;
            if (!gX_GUI_Markup_BuildElement(&kids[k], b, visible)) {
                ok = 0;
                break;
            }
        }
        gX_GUI_Builder_Layout_End(b);
        return ok;
    }
    
    gX_GUI_Builder_Element_Begin(b);
    if (!b->currentElement) return 0;
    
    gX_GUI_Builder_RectGrid(b, e->gx, e->gy, e->gw, e->gh);
    if (e->name[0])        gX_GUI_Builder_Name(b, e->name);
    if (e->cssClass[0])    gX_GUI_Builder_Class(b, e->cssClass);
    if (e->cssStyle[0])    gX_GUI_Builder_Style(b, e->cssStyle);
    if (e->layer != 0)     b->currentElement->layer = (gX_U8)e->layer;
    b->currentElement->visible = visible;
    //opencode: default background — only when the markup explicitly set one
    if (e->colorPresent
        || e->color.r != 0 || e->color.g != 0 || e->color.b != 0 || e->color.a != 0) {
        b->currentElement->color = e->color;
    }
    
    if (gX_Markup_TypeIs(e, "button")) {
        b->currentElement->type = gX_GUI_ELEMENT_TYPE_BUTTON;
        gX_GUI_Element_MakeClickable(b->currentElement);
    } else if (gX_Markup_TypeIs(e, "panel")) {
        b->currentElement->type = gX_GUI_ELEMENT_TYPE_PANEL;
    } else if (gX_Markup_TypeIs(e, "label") || gX_Markup_TypeIs(e, "text")) {
        b->currentElement->type = gX_GUI_ELEMENT_TYPE_LABEL;
    } else if (gX_Markup_TypeIs(e, "texture")) {
        b->currentElement->type = gX_GUI_ELEMENT_TYPE_TEXTURE;
    } else if (gX_Markup_TypeIs(e, "shader")) {
        b->currentElement->type = gX_GUI_ELEMENT_TYPE_SHADER;
    } else {
        //opencode: v0.4.0 — explicit RECT (was UNKNOWN): the tools editor
        //   relies on a truthful type for the element tree + snapshot round-trip
        b->currentElement->type = gX_GUI_ELEMENT_TYPE_RECT;
    }
    
    gX_Markup_BuildContent(e, b);
    
    gX_GUI_Builder_Element_End(b);
    return 1;
}

gX_I1 gX_GUI_Markup_Build(gX_Markup *markup, gX_GUI_Canvas *canvas) {
    if (!markup || !canvas) return 0;
    gX_U32 total = 0;
    if (!gX_GUI_Markup_Validate(markup, &total)) {
        gX_TraceLog(gX_LOG_ERROR,
            "MARKUP: build rejected (total/depth/children limits)");
        return 0;
    }
    gX_U32 used = 0;
    if (canvas->elements.meta && canvas->elements.data) {
        for (gX_U32 i = 0; i < canvas->elements.amount; i++)
            if (canvas->elements.meta[i].USED) used++;
    }
    if (used > canvas->elements.max
        || total > canvas->elements.max - used) {
        gX_TraceLog(gX_LOG_ERROR,
            "MARKUP: build rejected (canvas capacity %u/%u, need %u)",
            used, canvas->elements.max, total);
        return 0;
    }
    canvas->buildGeneration++;
    gX_I32 templateID = markup->templateID;
    if (canvas->templateID == GX_GUI_TEMPLATE_MARKUP)
        templateID = GX_GUI_TEMPLATE_MARKUP;
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas,
        markup->name[0] ? markup->name : "Markup",
        markup->description, templateID);
    
    //[ai: idea=GX-I302, reason="retain authored root css/script paths even if the stylesheet load fails"]
    canvas->markupCss[0] = '\0';
    canvas->markupScript[0] = '\0';
    if (markup->css[0])
        snprintf((char *)canvas->markupCss, sizeof(canvas->markupCss),
            "%s", (const char *)markup->css);
    if (markup->script[0])
        snprintf((char *)canvas->markupScript, sizeof(canvas->markupScript),
            "%s", (const char *)markup->script);

    //opencode: reset script path before the tree walks build; callback payloads
    //   are copied into each owning element's data module.
    memset(gX_markupBuildScriptPath, 0, sizeof(gX_markupBuildScriptPath));
    if (markup->script[0]) {
        snprintf(gX_markupBuildScriptPath, sizeof(gX_markupBuildScriptPath), "%s", markup->script);
        //opencode: lazy-load the companion script (markup dispatch runs after
        //   modules load — the module dedupes against its script list).
        gX_Module_MarkupEnsure(markup->script);
    }
    
    //opencode: attach the markup's stylesheet (registry caches + hot-reloads)
    if (markup->css[0]) {
        gX_GUI_Builder_CSS(&b, markup->css);
    }
    
    gX_MarkupElement *els = markup->elements.data;
    gX_I1 ok = 1;
    for (gX_U32 i = 0; i < markup->elements.amount; i++) {
        if (!markup->elements.meta[i].USED) continue;
        if (!gX_GUI_Markup_BuildElement(&els[i], &b, true)) {
            ok = 0;
            break;
        }
    }
    if (!ok) gX_TraceLog(gX_LOG_ERROR, "MARKUP: build stopped on builder failure");
    gX_GUI_Builder_Free(&b);
    return ok;
}

//=============================================================================
// template registration — a markup file as a scene template
//=============================================================================

static gX_I8 gX_markupTemplatePath[256] = {0};
static gX_I64 gX_markupTemplateMtime = 0;
static gX_U32 gX_markupReloadCounter = 0;

//[ai: idea=GX-I295, reason="validate registered markup reload before any canvas clear"]
gX_I1 gX_GUI_Markup_Preflight(gX_I0) {
    if (!gX_markupTemplatePath[0]) return 0;
    gX_Markup markup;
    if (gX_GUI_Markup_Load(&markup, gX_markupTemplatePath) != 0) {
        gX_TraceLog(gX_LOG_ERROR,
            "MARKUP: reload rejected '%s' — keeping previous canvas",
            gX_markupTemplatePath);
        return 0;
    }
    gX_U32 total = 0;
    gX_I1 valid = gX_GUI_Markup_Validate(&markup, &total);
    gX_GUI_Markup_Clear(&markup);
    if (!valid) {
        gX_TraceLog(gX_LOG_ERROR,
            "MARKUP: reload rejected '%s' (limits) — keeping previous canvas",
            gX_markupTemplatePath);
        return 0;
    }
    return 1;
}

//opencode: rate-limited mtime watch (shader/css pattern). On change, flags the
//   markup canvases for refresh so the template rebuilds with the new file.
gX_I0 gX_GUI_Markup_CheckReload(gX_I0) {
    if (!gX_markupTemplatePath[0]) return;
    gX_markupReloadCounter++;
    if (gX_markupReloadCounter % 30 != 0) return;
    struct stat st;
    if (stat(gX_markupTemplatePath, &st) != 0) return;
    if (gX_markupTemplateMtime == 0) { gX_markupTemplateMtime = (gX_I64)st.st_mtime; return; }
    if ((gX_I64)st.st_mtime == gX_markupTemplateMtime) return;
    gX_markupTemplateMtime = (gX_I64)st.st_mtime;
    gX_TraceLog(gX_LOG_INFO, "MARKUP: file changed — refreshing markup canvases");
    extern gX_GUI gui;
    if (gui.canvases.data) {
        gX_GUI_Canvas *canvases = gui.canvases.data;
        for (gX_U32 i = 0; i < gui.canvases.amount; i++) {
            //[ai: idea=GX-I297, reason="external markup reload cannot rebuild the canvas the GUI editor is editing"]
            if (canvases[i].templateID == GX_GUI_TEMPLATE_MARKUP
                && !canvases[i].editLock) {
                canvases[i].refresh = true;
            }
        }
        gui.refresh = true;
    }
}

//[ai: idea=GX-I295, reason="stage markup replacement so rejected reloads preserve the live canvas"]
static gX_I1 gX_Markup_DispatchRegistered(gX_I32 canvasIndex) {
    if (canvasIndex < 0 || (gX_U32)canvasIndex >= gui.canvases.amount
        || !gui.canvases.data || !gui.canvases.meta
        || !gui.canvases.meta[canvasIndex].USED) return 0;
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasIndex);
    if (!canvas || !gX_markupTemplatePath[0]) return 0;
    gX_Markup markup;
    if (gX_GUI_Markup_Load(&markup, gX_markupTemplatePath) != 0) return 0;
    gX_GUI_Canvas staged = {0};
    if (gX_GUI_Canvas_Load(&staged) != 0) {
        gX_GUI_Markup_Clear(&markup);
        return 0;
    }
    staged.canvasBox = canvas->canvasBox;
    staged.canvasID = canvas->canvasID;
    staged.templateID = GX_GUI_TEMPLATE_MARKUP;
    gX_I1 built = gX_GUI_Markup_Build(&markup, &staged);
    gX_GUI_Markup_Clear(&markup);
    if (!built) {
        gX_GUI_Canvas_Unload(&staged);
        gX_TraceLog(gX_LOG_ERROR,
            "MARKUP: build canvas=%d rejected — keeping previous controls",
            canvasIndex);
        return 0;
    }
    gX_Heap newElements = staged.elements;
    staged.elements = (gX_Heap){0};
    gX_I32 clearErrors = gX_GUI_Canvas_Clear(canvas);
    if (clearErrors != 0) {
        gX_TraceLog(gX_LOG_WARNING,
            "MARKUP: clearing canvas=%d reported %d errors before swap",
            canvasIndex, clearErrors);
    }
    gX_Heap_DeInit(&canvas->elements);
    canvas->elements = newElements;
    memcpy(canvas->name, staged.name, sizeof(canvas->name));
    memcpy(canvas->description, staged.description, sizeof(canvas->description));
    canvas->templateID = staged.templateID;
    memcpy(canvas->cssSheets, staged.cssSheets, sizeof(canvas->cssSheets));
    canvas->cssSheetCount = staged.cssSheetCount;
    //[ai: idea=GX-I302, reason="staged markup reloads keep authored root css/script metadata"]
    memcpy(canvas->markupCss, staged.markupCss, sizeof(canvas->markupCss));
    memcpy(canvas->markupScript, staged.markupScript, sizeof(canvas->markupScript));
    gX_GUI_Element *rows = (gX_GUI_Element *)canvas->elements.data;
    gX_TraceLog(gX_LOG_INFO,
        "MARKUP: build canvas=%d elements=%u first=%s",
        canvasIndex, canvas->elements.amount,
        (canvas->elements.amount > 0 && rows[0].name[0])
            ? (const char *)rows[0].name : "(none)");
    gX_Tools_NotifyMarkupBuiltByPath(canvasIndex, gX_markupTemplatePath,
        canvas->buildGeneration);
    gX_Tools_Editor_NotifyMarkupSourceBuilt(canvasIndex, gX_markupTemplatePath,
        canvas->buildGeneration);
    return 1;
}

//[ai: idea=GX-I295, reason="stage markup replacement so rejected reloads preserve the live canvas"]
static gX_I0 gX_GUI_Template_MarkupDispatch(gX_I32 canvasIndex) {
    gX_Markup_DispatchRegistered(canvasIndex);
}

//[ai: idea=GX-I348, reason="fallback recovery performs a transactional markup swap from the expected source only"]
gX_I1 gX_GUI_Markup_ReplaceRegistered(gX_I32 canvasIndex, const gX_I8 *expectedPath) {
    if (!expectedPath || !expectedPath[0]) return 0;
    if (strcmp((const char *)gX_markupTemplatePath,
            (const char *)expectedPath) != 0) return 0;
    return gX_Markup_DispatchRegistered(canvasIndex);
}

gX_I0 gX_GUI_Template_RegisterMarkup(const gX_I8 *path) {
    if (!path || !path[0]) return;
    strncpy(gX_markupTemplatePath, path, sizeof(gX_markupTemplatePath) - 1);
    gX_GUI_Template_Register(GX_GUI_TEMPLATE_MARKUP, "MARKUP", gX_GUI_Template_MarkupDispatch);
    gX_TraceLog(gX_LOG_INFO, "MARKUP: registered markup template from '%s'", path);
}
#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I348, reason="headless markup refresh tests preserve the registered template state"]
gX_I0 gX_GUI_Markup_TestSaveTemplateState(gX_I8 *path, gX_U32 capacity,
    gX_I64 *mtime, gX_U32 *counter, gX_U32 *registryPresent) {
    if (path && capacity > 0) {
        gX_U32 i = 0;
        for (; i + 1 < capacity && gX_markupTemplatePath[i]; i++)
            path[i] = gX_markupTemplatePath[i];
        path[i] = '\0';
    }
    if (mtime) *mtime = gX_markupTemplateMtime;
    if (counter) *counter = gX_markupReloadCounter;
    if (registryPresent) {
        gX_U32 present = 0;
        for (gX_U32 i = 0; i < gX_guiTemplateCount; i++) {
            if (gX_guiTemplateRegistry[i].id == GX_GUI_TEMPLATE_MARKUP) {
                present = 1;
                break;
            }
        }
        *registryPresent = present;
    }
}

gX_I0 gX_GUI_Markup_TestRestoreTemplateState(const gX_I8 *path,
    gX_I64 mtime, gX_U32 counter, gX_U32 registryPresent) {
    if (path) {
        gX_U32 i = 0;
        for (; i + 1 < sizeof(gX_markupTemplatePath) && path[i]; i++)
            gX_markupTemplatePath[i] = path[i];
        gX_markupTemplatePath[i] = '\0';
    }
    gX_markupTemplateMtime = mtime;
    gX_markupReloadCounter = counter;
    if (!registryPresent) {
        for (gX_U32 i = 0; i < gX_guiTemplateCount; i++) {
            if (gX_guiTemplateRegistry[i].id != GX_GUI_TEMPLATE_MARKUP) continue;
            for (gX_U32 j = i + 1; j < gX_guiTemplateCount; j++)
                gX_guiTemplateRegistry[j - 1] = gX_guiTemplateRegistry[j];
            gX_guiTemplateCount--;
            if (gX_guiTemplateCount < GX_GUI_TEMPLATE_REGISTRY_MAX)
                gX_guiTemplateRegistry[gX_guiTemplateCount] =
                    (gX_GUI_TemplateEntry){0};
            break;
        }
    }
}
#endif
