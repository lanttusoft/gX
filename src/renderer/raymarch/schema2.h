/**********************************************************************************************
*
*   [gX: src/renderer/raymarch/schema2.h]
*   [renderer/raymarch/schema2.h] — Raymarch offset-based schema declarations
*   Ported from gameX — GX backend: struct definitions only
*
*   Copyright (c) 2025 lanttu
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

#ifndef RENDERER_RAYMARCH_SCHEMA2_H
#define RENDERER_RAYMARCH_SCHEMA2_H

#ifdef __cplusplus
extern "C" {
#endif

#include "../../common/types.h"

typedef struct gX_RendererRaymarch gX_RendererRaymarch;
struct gX_Raymarch_Camera;
struct json_object;

//ai: one authored camera default shared by fresh init and preset load.
gX_I0 gX_RendererRaymarch_Camera_Default(struct gX_Raymarch_Camera *camera);

//ai: shared codec for standalone raymarch presets and the GFX preset's
//   embedded "raymarch" section. ToObj returns a new object; FromObj does not
//   take ownership of the caller's object.
struct json_object *gX_RendererRaymarch_Preset_ToObj(gX_RendererRaymarch *rm);
gX_I32 gX_RendererRaymarch_Preset_FromObj(gX_RendererRaymarch *rm,
    struct json_object *root);
//ai: validate the embedded graph/object domain in a scratch state before a
//   host preset is allowed to replace its live scene.
gX_I1 gX_RendererRaymarch_Preset_Validate(struct json_object *root);

gX_I32 gX_RendererRaymarch_Preset_Save_New(gX_RendererRaymarch *rm, const gX_I8 *path);
gX_I32 gX_RendererRaymarch_Preset_Load_New(gX_RendererRaymarch *rm, const gX_I8 *path);

#ifdef __cplusplus
}
#endif

#endif //RENDERER_RAYMARCH_SCHEMA2_H
