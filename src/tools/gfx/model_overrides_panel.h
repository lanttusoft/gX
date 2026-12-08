/**********************************************************************************************
*
*   [gX: src/tools/gfx/model_overrides_panel.h]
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

//ai: GX-I194 — private model overrides panel; editor asset services are callbacks.
#ifndef GX_TOOLS_GFX_MODEL_OVERRIDES_PANEL_H
#define GX_TOOLS_GFX_MODEL_OVERRIDES_PANEL_H

#include "../../renderer/gfx.h"

#if gX_ENABLE_RENDERER == 1
typedef struct GfxModelOverridesPanelContext {
    gX_I32 *SelectedModel;
    gX_I32 *SelectedMaterialOverride;
    gX_I8 *AssetName;
    gX_I32 AssetNameCapacity;
    gX_I8 *AssetDescription;
    gX_I32 AssetDescriptionCapacity;
    gX_I8 *AssetPath;
    gX_I32 AssetPathCapacity;
    gX_I8 *AssetStatus;
    gX_I32 AssetStatusCapacity;
    gX_I1 *AssetStatusOK;
    gX_I1 (*ColorEdit)(const gX_I8 *, gX_Color *);
    gX_I0 (*ItemRect)(gX_F32 *);
    gX_I0 (*OpenMaterialMap)(gX_RendererGFX *, gX_I32, gX_I32, gX_I32);
    gX_I1 (*LoadApply)(const gX_I8 *, gX_RendererGFX_MaterialOverride *);
    gX_I0 (*SaveOverride)(const gX_RendererGFX_MaterialOverride *);
    gX_I0 (*SetStatus)(const gX_I8 *, gX_I1);
    gX_I0 (*AssetPopup)(gX_RendererGFX_MaterialOverride *);
    gX_I0 (*ModelReload)(gX_RendererGFX *, gX_RendererGFX_Model *);
} GfxModelOverridesPanelContext;

gX_I0 gfx_editor_model_overrides_panel(gX_RendererGFX *gfx,
    gX_RendererGFX_Model *model, const GfxModelOverridesPanelContext *Context);
#endif

#endif //GX_TOOLS_GFX_MODEL_OVERRIDES_PANEL_H
