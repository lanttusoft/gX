/**********************************************************************************************
*
*   [gX: src/tools/editor/editor_notify.c]
*
*   Copyright (c) 2025-2026 lanttu
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*
**********************************************************************************************/
//ai: GX-I043 — bounded notification storage. Drawing stays in the host so the
//   editor kernel remains ImGui-agnostic C.
#include "editor_notify.h"
#include "../../common/log.h"

#include <stdio.h>
#include <string.h>

typedef struct gX_EditorNotifyEntry
{
    gX_I1 used;
    gX_I1 ok;
    gX_I32 remaining;
    gX_I8 text[GX_EDITOR_NOTIFY_TEXT];
} gX_EditorNotifyEntry;

static gX_EditorNotifyEntry s_notes[GX_EDITOR_NOTIFY_MAX];

gX_I0 gX_EditorNotify_Post(const gX_I8 *text, gX_I1 ok, gX_I32 frames)
{
    if (!text || !text[0]) return;
    if (frames <= 0) frames = 90;
    gX_I32 slot = -1;
    gX_I32 oldest = 0;
    for (gX_I32 i = 0; i < GX_EDITOR_NOTIFY_MAX; i++)
    {
        if (s_notes[i].used
            && strcmp((const char *)s_notes[i].text,
                (const char *)text) == 0)
        {
            slot = i;
            break;
        }
        if (!s_notes[i].used && slot < 0) slot = i;
        if (s_notes[i].remaining < s_notes[oldest].remaining) oldest = i;
    }
    if (slot < 0) slot = oldest;
    s_notes[slot].used = 1;
    s_notes[slot].ok = ok ? 1 : 0;
    s_notes[slot].remaining = frames;
    snprintf((char *)s_notes[slot].text, sizeof(s_notes[slot].text), "%s",
        (const char *)text);
    gX_TraceLog(gX_LOG_INFO, "EDITOR_NOTIFY: post ok=%d text=%s",
        (gX_I32)ok, (const char *)text);
}

gX_I0 gX_EditorNotify_Tick(gX_I0)
{
    for (gX_I32 i = 0; i < GX_EDITOR_NOTIFY_MAX; i++)
    {
        if (!s_notes[i].used) continue;
        s_notes[i].remaining--;
        if (s_notes[i].remaining <= 0) memset(&s_notes[i], 0, sizeof(s_notes[i]));
    }
}

gX_I0 gX_EditorNotify_Clear(gX_I0)
{
    memset(s_notes, 0, sizeof(s_notes));
}

gX_I32 gX_EditorNotify_Count(gX_I0)
{
    gX_I32 count = 0;
    for (gX_I32 i = 0; i < GX_EDITOR_NOTIFY_MAX; i++)
        if (s_notes[i].used) count++;
    return count;
}

const gX_I8 *gX_EditorNotify_Text(gX_I32 index, gX_I1 *ok, gX_I32 *remaining)
{
    if (index < 0) return NULL;
    for (gX_I32 i = 0; i < GX_EDITOR_NOTIFY_MAX; i++)
    {
        if (!s_notes[i].used) continue;
        if (index == 0)
        {
            if (ok) *ok = s_notes[i].ok;
            if (remaining) *remaining = s_notes[i].remaining;
            return s_notes[i].text;
        }
        index--;
    }
    return NULL;
}
