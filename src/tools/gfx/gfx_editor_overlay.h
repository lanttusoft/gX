/**********************************************************************************************
*
*   [gX: src/tools/gfx/gfx_editor_overlay.h]
*   gX — a game engine
*
*   Copyright (c) 2026 lanttu, opencode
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

//ai: GX-I194 — guide and shortcut-footer overlays split out of gfx_editor.cpp.
//    The caller owns the editor state; the overlays receive a snapshot.

#ifndef GX_GFX_EDITOR_OVERLAY_H
#define GX_GFX_EDITOR_OVERLAY_H

#include "../../common/types.h"

typedef struct GfxLayoutMetrics {
    gX_I1 scenePickFits;
    gX_I1 sceneButtonsFits;
    gX_I1 presetFits;
    gX_I1 labsFit;
    gX_I32 labRows;
    gX_F32 presetFieldW;
    gX_F32 presetTextW;
    gX_F32 footerW;
    gX_F32 footerH;
    gX_I32 footerMode; // 0 hidden, 1 minimal, 2 compact, 3 full
} GfxLayoutMetrics;

//ai: viewport transform mode; shared by the editor and the footer overlay.
enum {
    gX_GFX_EDITOR_DRAG_PLANE,
    gX_GFX_EDITOR_DRAG_AXIS,
    gX_GFX_EDITOR_DRAG_ROTATE,
    gX_GFX_EDITOR_DRAG_SCALE
};

typedef struct GfxOverlayContext {
    gX_I1 renderApplied;
    gX_I1 scenePanelOpen;
    gX_F32 footerSceneW;
    gX_I1 inspectorPanelOpen;
    gX_F32 footerInspectorW;
    gX_I1 modelSelected;
    gX_I1 lightSelected;
    gX_I1 draggingModel;
    gX_I1 draggingLight;
    gX_I32 dragMode;
} GfxOverlayContext;

gX_I1 gfx_editor_guide_open(void);
gX_I0 gfx_editor_guide_set(gX_I1 open);
gX_I0 gfx_editor_guide_toggle(void);
gX_I0 gfx_editor_guide_draw(const GfxOverlayContext *context);
gX_I0 gfx_editor_footer_draw(const GfxOverlayContext *context,
    GfxLayoutMetrics *layout, gX_I1 freeCamera);
gX_I0 gfx_editor_layout_trace(gX_F32 scrW, gX_F32 scrH, gX_F32 sceneW,
    gX_F32 inspectorW, const GfxLayoutMetrics *layout,
    gX_I1 scenePanelOpen, gX_I1 inspectorPanelOpen);

#endif //GX_GFX_EDITOR_OVERLAY_H
