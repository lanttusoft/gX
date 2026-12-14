/**********************************************************************************************
*
*   [gX: src/tools/editor/editor_closeguard.c]
*
*   Copyright (c) 2025-2026 lanttu
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*
**********************************************************************************************/
//ai: GX-I043 — bounded close-guard registry. Registration order is the veto
//   order; the first guard that returns false wins and may open its prompt.
#include "editor_closeguard.h"
#include "editor_modal.h"
#include "../../common/log.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct gX_EditorCloseGuardEntry
{
    gX_I1 used;
    gX_I8 id[GX_EDITOR_CLOSE_GUARD_ID];
    gX_EditorCloseGuardFunc guard;
    gX_I0 *user;
} gX_EditorCloseGuardEntry;

static gX_EditorCloseGuardEntry s_guards[GX_EDITOR_CLOSE_GUARD_MAX];

static gX_I32 editor_closeguard_find(const gX_I8 *id)
{
    if (!id || !id[0]) return -1;
    for (gX_I32 i = 0; i < GX_EDITOR_CLOSE_GUARD_MAX; i++)
    {
        if (s_guards[i].used
            && strcmp((const char *)s_guards[i].id, (const char *)id) == 0)
            return i;
    }
    return -1;
}

#ifndef GX_LEAN_RELEASE
static gX_I0 editor_closeguard_trace(const gX_I8 *action, const gX_I8 *id)
{
    const gX_I8 *trace = getenv("GX_EDITOR_CLOSE_TRACE");
    if (!trace || !trace[0] || trace[0] == '0') return;
    gX_TraceLog(gX_LOG_INFO, "EDITOR_CLOSE_GUARD: %s id=%s",
        (const char *)action, id ? (const char *)id : "");
}
#define EDITOR_CLOSEGUARD_TRACE(action, id) \
    editor_closeguard_trace((action), (id))
#else
#define EDITOR_CLOSEGUARD_TRACE(action, id) ((gX_I0)0)
#endif

gX_I0 gX_EditorCloseGuard_Clear(gX_I0)
{
    memset(s_guards, 0, sizeof(s_guards));
}

gX_I32 gX_EditorCloseGuard_Register(const gX_I8 *id,
    gX_EditorCloseGuardFunc guard, gX_I0 *user)
{
    if (!id || !id[0] || !guard) return 0;
    if (strlen((const char *)id) >= GX_EDITOR_CLOSE_GUARD_ID) return 0;
    gX_I32 slot = editor_closeguard_find(id);
    if (slot < 0)
    {
        for (gX_I32 i = 0; i < GX_EDITOR_CLOSE_GUARD_MAX; i++)
        {
            if (!s_guards[i].used)
            {
                slot = i;
                break;
            }
        }
    }
    if (slot < 0) return 0;
    memset(&s_guards[slot], 0, sizeof(s_guards[slot]));
    s_guards[slot].used = 1;
    snprintf((char *)s_guards[slot].id, sizeof(s_guards[slot].id), "%s",
        (const char *)id);
    s_guards[slot].guard = guard;
    s_guards[slot].user = user;
    return 1;
}

gX_I0 gX_EditorCloseGuard_Unregister(const gX_I8 *id)
{
    gX_I32 slot = editor_closeguard_find(id);
    if (slot < 0) return;
    memset(&s_guards[slot], 0, sizeof(s_guards[slot]));
}

gX_I1 gX_EditorCloseGuard_CanClose(gX_I0)
{
    if (gX_EditorModal_Active())
    {
        EDITOR_CLOSEGUARD_TRACE((const gX_I8 *)"veto",
            gX_EditorModal_Top());
        return 0;
    }
    for (gX_I32 i = 0; i < GX_EDITOR_CLOSE_GUARD_MAX; i++)
    {
        if (!s_guards[i].used || !s_guards[i].guard) continue;
        if (!s_guards[i].guard(s_guards[i].user))
        {
            EDITOR_CLOSEGUARD_TRACE((const gX_I8 *)"veto", s_guards[i].id);
            return 0;
        }
    }
    return 1;
}

gX_I32 gX_EditorCloseGuard_Count(gX_I0)
{
    gX_I32 count = 0;
    for (gX_I32 i = 0; i < GX_EDITOR_CLOSE_GUARD_MAX; i++)
        if (s_guards[i].used) count++;
    return count;
}
