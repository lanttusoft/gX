/**********************************************************************************************
*
*   [gX: src/tools/editor/editor_notify.h]
*
*   Copyright (c) 2025-2026 lanttu
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*
**********************************************************************************************/
//ai: GX-I043 — bounded editor notification queue. The host draws the entries;
//   tools post status text without owning a second window or input layer.
#ifndef GX_TOOLS_EDITOR_NOTIFY_H
#define GX_TOOLS_EDITOR_NOTIFY_H

#include "../../common/types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GX_EDITOR_NOTIFY_MAX 4
#define GX_EDITOR_NOTIFY_TEXT 128

gX_I0 gX_EditorNotify_Post(const gX_I8 *text, gX_I1 ok, gX_I32 frames);
gX_I0 gX_EditorNotify_Tick(gX_I0);
gX_I0 gX_EditorNotify_Clear(gX_I0);
gX_I32 gX_EditorNotify_Count(gX_I0);
const gX_I8 *gX_EditorNotify_Text(gX_I32 index, gX_I1 *ok,
    gX_I32 *remaining);

#ifdef __cplusplus
}
#endif

#endif
