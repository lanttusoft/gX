/**********************************************************************************************
*
*   [gX: src/renderer/gfx/view_effect.h]
*   gX — a game engine
*
*   Copyright (c) 2026 lanttu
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

#ifndef RENDERER_GFX_VIEW_EFFECT_H
#define RENDERER_GFX_VIEW_EFFECT_H

#include "../../common/types.h"
#include "../../camera.h"

typedef struct gX_RendererGFX_ViewEffect {
    gX_I1    enabled;
    gX_F32   amplitude;
    gX_F32   angle;
    gX_F32   frequency;
    gX_F32   phase;
    gX_U32   seed;
    gX_F32   decay;
    gX_F32   duration;
    gX_I1    reducedMotion;
    gX_F64   time;
    gX_U64   matrixFrame;
    gX_Matrix matrix;
    gX_I1    active;
} gX_RendererGFX_ViewEffect;

struct gX_RendererGFX;

gX_I0 gX_RendererGFX_ViewEffect_Reset(gX_RendererGFX_ViewEffect *effect);
gX_I0 gX_RendererGFX_ViewEffect_Trigger(gX_RendererGFX_ViewEffect *effect);
gX_I0 gX_RendererGFX_ViewEffect_Evaluate(const gX_RendererGFX_ViewEffect *effect,
    gX_F64 time, gX_Matrix *outMatrix);
gX_I0 gX_RendererGFX_ViewEffect_ApplyMatrix(const gX_Matrix *matrix,
    const gX_Camera3D *base, gX_Camera3D *outCamera, gX_Matrix *outView);
gX_I0 gX_RendererGFX_ViewEffect_Update(struct gX_RendererGFX *gfx,
    gX_F64 deltaTime);
gX_I0 gX_RendererGFX_ViewEffect_Refresh(struct gX_RendererGFX *gfx);

#endif //RENDERER_GFX_VIEW_EFFECT_H
