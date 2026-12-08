/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_inspector_panel.h]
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

//ai: GX-I194 — private model inspector; editor selection/revert state is caller-owned.
#ifndef GX_TOOLS_GFX_MODEL_INSPECTOR_PANEL_H
#define GX_TOOLS_GFX_MODEL_INSPECTOR_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxModelInspectorPanelContext {
    gX_I32 *SelectedModel;
    gX_I32 *SelectedLight;
    gX_I32 RevertModel;
    gX_I1 RevertValid;
    const gX_RendererGFX_Model_Parameters *RevertParams;
    gX_I1 RevertUseTextures;
    gX_RendererGFX_Model *(*ModelAt)(gX_RendererGFX *, gX_I32);
    const gX_I8 *(*Basename)(const gX_I8 *);
    gX_I0 (*ItemRect)(gX_F32 *);
    gX_F32 (*ReflectionPlaneOffset)(gX_RendererGFX_Model *);
    gX_I1 (*GenerateReflectionPlane)(gX_RendererGFX_Model *);
    gX_I0 (*FrameModel)(gX_RendererGFX_Model *);
    gX_I0 (*InspectionView)(gX_RendererGFX_Model *, gX_F32v3, gX_F32v3);
    gX_I0 (*ResetDefaults)(gX_RendererGFX_Model *);
    gX_I0 (*TranslateControls)(gX_RendererGFX_Model *);
    gX_I0 (*OrbitPanel)(gX_RendererGFX_Model *);
} GfxModelInspectorPanelContext;

gX_I0 gfx_editor_model_inspector_panel(gX_RendererGFX *gfx,
    const GfxModelInspectorPanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_MODEL_INSPECTOR_PANEL_H
