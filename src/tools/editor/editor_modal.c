/**********************************************************************************************
*
*   [gX: src/tools/editor/editor_modal.c]
*
*   Copyright (c) 2025-2026 lanttu
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*
**********************************************************************************************/
//ai: GX-I043 — one bounded modal stack. Entries are copied; the top entry is
//   the active modal and the reason reported to the input owner.
#include "editor_modal.h"
#include "../../common/log.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct gX_EditorModalEntry
{
    gX_I8 id[GX_EDITOR_MODAL_ID];
    gX_I8 label[GX_EDITOR_MODAL_LABEL];
} gX_EditorModalEntry;

static gX_EditorModalEntry s_modals[GX_EDITOR_MODAL_MAX];
static gX_I32 s_count = 0;

static gX_I32 editor_modal_find(const gX_I8 *id)
{
    if (!id || !id[0]) return -1;
    for (gX_I32 i = 0; i < s_count; i++)
    {
        if (strcmp((const char *)s_modals[i].id, (const char *)id) == 0)
            return i;
    }
    return -1;
}

static gX_I0 editor_modal_trace(const gX_I8 *action, const gX_I8 *id)
{
    const gX_I8 *trace = getenv("GX_EDITOR_MODAL_TRACE");
    if (!trace || !trace[0] || trace[0] == '0') return;
    gX_TraceLog(gX_LOG_INFO, "EDITOR_MODAL: %s id=%s depth=%d",
        (const char *)action, id ? (const char *)id : "",
        (gX_I32)s_count);
}

gX_I0 gX_EditorModal_Clear(gX_I0)
{
    memset(s_modals, 0, sizeof(s_modals));
    s_count = 0;
}

gX_I1 gX_EditorModal_Open(const gX_I8 *id, const gX_I8 *label)
{
    if (!id || !id[0] || !label || !label[0]) return 0;
    if (strlen((const char *)id) >= GX_EDITOR_MODAL_ID
        || strlen((const char *)label) >= GX_EDITOR_MODAL_LABEL)
        return 0;
    if (editor_modal_find(id) >= 0) return 1;
    if (s_count >= GX_EDITOR_MODAL_MAX) return 0;
    snprintf((char *)s_modals[s_count].id,
        sizeof(s_modals[s_count].id), "%s", (const char *)id);
    snprintf((char *)s_modals[s_count].label,
        sizeof(s_modals[s_count].label), "%s", (const char *)label);
    s_count++;
    editor_modal_trace((const gX_I8 *)"open", id);
    return 1;
}

gX_I0 gX_EditorModal_Close(const gX_I8 *id)
{
    gX_I32 index = editor_modal_find(id);
    if (index < 0) return;
    for (gX_I32 i = index; i < s_count - 1; i++)
        s_modals[i] = s_modals[i + 1];
    s_count--;
    memset(&s_modals[s_count], 0, sizeof(s_modals[s_count]));
    editor_modal_trace((const gX_I8 *)"close", id);
}

gX_I1 gX_EditorModal_Active(gX_I0)
{
    return s_count > 0 ? 1 : 0;
}

const gX_I8 *gX_EditorModal_Top(gX_I0)
{
    if (s_count <= 0) return (const gX_I8 *)"";
    return s_modals[s_count - 1].id;
}

gX_I32 gX_EditorModal_Count(gX_I0)
{
    return s_count;
}

gX_I1 gX_EditorModal_IsOpen(const gX_I8 *id)
{
    return editor_modal_find(id) >= 0 ? 1 : 0;
}
