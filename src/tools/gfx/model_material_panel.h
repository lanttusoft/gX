/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_material_panel.h]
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

//ai: GX-I194 — private model material/map panel; editor services are callbacks.
#ifndef GX_TOOLS_GFX_MODEL_MATERIAL_PANEL_H
#define GX_TOOLS_GFX_MODEL_MATERIAL_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxModelMaterialPanelContext {
    gX_I8 *MaterialSearch;
    gX_I32 MaterialSearchCapacity;
    gX_I32 *SelectedModel;
    gX_I0 (*MakePlanarMirror)(gX_RendererGFX *, gX_RendererGFX_Model *);
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *);
    gX_I1 (*TextSearchMatches)(const gX_I8 *, const gX_I8 *);
    gX_I0 (*TextureCombo)(const gX_I8 *, gX_RendererGFX *, gX_I32 *,
        gX_I32, gX_I32, gX_I32, gX_I32);
    gX_I32 GlossTarget;
    gX_I32 LightmapTarget;
    gX_I8 *NormalTextureScratch;
    gX_I32 NormalTextureScratchCapacity;
    gX_I0 (*ModelReload)(gX_RendererGFX *, gX_RendererGFX_Model *);
    gX_I0 (*TextureSlotsPanel)(gX_RendererGFX *, gX_RendererGFX_Model *);
    gX_I0 (*InjectNormal)(gX_RendererGFX *, gX_RendererGFX_Model *);
} GfxModelMaterialPanelContext;

gX_I0 gfx_editor_model_material_section(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, const GfxModelMaterialPanelContext *Context);
gX_I0 gfx_editor_model_material_preset(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, gX_I32 preset);
gX_I0 gfx_editor_model_material_browser(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, const GfxModelMaterialPanelContext *Context);
gX_I0 gfx_editor_model_map_tuning(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, const GfxModelMaterialPanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_MODEL_MATERIAL_PANEL_H
