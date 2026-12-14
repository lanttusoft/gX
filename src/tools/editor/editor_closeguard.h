/**********************************************************************************************
*
*   [gX: src/tools/editor/editor_closeguard.h]
*
*   Copyright (c) 2025-2026 lanttu
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*
**********************************************************************************************/
//ai: GX-I043 — one close-guard registry. Tools register veto callbacks; the
//   host asks once before any user-facing teardown. A modal always vetoes
//   close so its own accept/cancel path owns the decision.
#ifndef GX_TOOLS_EDITOR_CLOSEGUARD_H
#define GX_TOOLS_EDITOR_CLOSEGUARD_H

#include "../../common/types.h"

#ifdef __cplusplus
extern "C" {
#endif

//ai: X2-01 — one bounded slot per authoring owner. The original four slots
//   silently dropped later registrations once Theme/Background/Physics joined.
#define GX_EDITOR_CLOSE_GUARD_MAX 12
#define GX_EDITOR_CLOSE_GUARD_ID 48

typedef gX_I1 (*gX_EditorCloseGuardFunc)(gX_I0 *user);

gX_I0 gX_EditorCloseGuard_Clear(gX_I0);
gX_I32 gX_EditorCloseGuard_Register(const gX_I8 *id,
    gX_EditorCloseGuardFunc guard, gX_I0 *user);
gX_I0 gX_EditorCloseGuard_Unregister(const gX_I8 *id);
gX_I1 gX_EditorCloseGuard_CanClose(gX_I0);
gX_I32 gX_EditorCloseGuard_Count(gX_I0);

#ifdef __cplusplus
}
#endif

#endif
