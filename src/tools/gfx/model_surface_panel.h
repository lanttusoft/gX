/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_surface_panel.h]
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

//ai: GX-I194 — private model surface panel; editor reflection services are callbacks.
#ifndef GX_TOOLS_GFX_MODEL_SURFACE_PANEL_H
#define GX_TOOLS_GFX_MODEL_SURFACE_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxModelSurfacePanelContext {
    gX_I32 *PlanarFitModel;
    gX_F32 *PlanarFitRatio;
    gX_I32 *SelectedModel;
    gX_RendererGFX_Model *(*ModelAt)(gX_RendererGFX *, gX_I32);
    const gX_I8 *(*Basename)(const gX_I8 *);
    gX_I1 (*GenerateReflectionPlane)(gX_RendererGFX_Model *);
    gX_I0 (*MakePlanarMirror)(gX_RendererGFX *, gX_RendererGFX_Model *);
    gX_I32 (*ReflectionMode)(const gX_RendererGFX_Model *);
    gX_I0 (*ReflectionModeSet)(gX_RendererGFX *, gX_RendererGFX_Model *, gX_I32);
    gX_I0 (*ReflectionNormalFlip)(gX_RendererGFX_Model *);
    gX_I0 (*ReflectionPlaneFollowSet)(gX_RendererGFX_Model *, gX_I1);
    gX_I0 (*ReflectionWarnings)(gX_RendererGFX *, gX_RendererGFX_Model *, gX_I32);
    gX_I0 (*ModelReload)(gX_RendererGFX *, gX_RendererGFX_Model *);
    gX_I0 (*SelectionSync)(gX_RendererGFX *);
    gX_I0 (*TextDisabled)(const gX_I8 *);
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *);
} GfxModelSurfacePanelContext;

gX_I0 gfx_editor_model_surface_panel(gX_RendererGFX *gfx,
    const GfxModelSurfacePanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_MODEL_SURFACE_PANEL_H
