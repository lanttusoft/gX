/**********************************************************************************************
*
*   [gX: src/tools/editor/editor_modal.h]
*
*   Copyright (c) 2025-2026 lanttu
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*
**********************************************************************************************/
//ai: GX-I043 — bounded modal stack. The picker, report and tool close prompts
//   register here so input ownership and close/accept paths share one ledger.
#ifndef GX_TOOLS_EDITOR_MODAL_H
#define GX_TOOLS_EDITOR_MODAL_H

#include "../../common/types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GX_EDITOR_MODAL_MAX 8
#define GX_EDITOR_MODAL_ID 64
#define GX_EDITOR_MODAL_LABEL 128

gX_I0 gX_EditorModal_Clear(gX_I0);
gX_I1 gX_EditorModal_Open(const gX_I8 *id, const gX_I8 *label);
gX_I0 gX_EditorModal_Close(const gX_I8 *id);
gX_I1 gX_EditorModal_Active(gX_I0);
const gX_I8 *gX_EditorModal_Top(gX_I0);
gX_I32 gX_EditorModal_Count(gX_I0);
gX_I1 gX_EditorModal_IsOpen(const gX_I8 *id);

#ifdef __cplusplus
}
#endif

#endif
