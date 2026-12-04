/**********************************************************************************************
*
*   [gX: src/renderer/param_json.h]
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
*
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/

//ai: GX-I189 — one shared JSON codec for the background/postprocess preset
//    param types. Background and Postprocess previously linked identical
//    writer/reader pairs; keep one copy here.

#ifndef RENDERER_PARAM_JSON_H
#define RENDERER_PARAM_JSON_H

#ifdef __cplusplus
extern "C" {
#endif

#include "../../common/types.h"
#include "background/param.h"

struct json_object;

gX_I0 gX_RendererParamJson_AddF32(struct json_object *obj, const gX_I8 *key,
    gX_F32 val);
gX_I0 gX_RendererParamJson_AddV2(struct json_object *obj, const gX_I8 *key,
    gX_F32v2 val);
gX_I0 gX_RendererParamJson_AddV3(struct json_object *obj, const gX_I8 *key,
    gX_F32v3 val);
gX_I0 gX_RendererParamJson_AddV4(struct json_object *obj, const gX_I8 *key,
    gX_F32v4 val);
gX_I0 gX_RendererParamJson_AddColor(struct json_object *obj, const gX_I8 *key,
    gX_Color val);

gX_I32 gX_RendererParamJson_GetF32(struct json_object *parent,
    const gX_I8 *key, gX_F32 *out);
gX_I32 gX_RendererParamJson_GetV2(struct json_object *parent,
    const gX_I8 *key, gX_F32v2 *out);
gX_I32 gX_RendererParamJson_GetV3(struct json_object *parent,
    const gX_I8 *key, gX_F32v3 *out);
gX_I32 gX_RendererParamJson_GetV4(struct json_object *parent,
    const gX_I8 *key, gX_F32v4 *out);
gX_I32 gX_RendererParamJson_GetColor(struct json_object *parent,
    const gX_I8 *key, gX_Color *out);

gX_I0 gX_RendererParamJson_WriteScalar(struct json_object *parent,
    const gX_I8 *key, const gX_RenBG_ParamScalar *p);
gX_I0 gX_RendererParamJson_WriteV2(struct json_object *parent,
    const gX_I8 *key, const gX_RenBG_ParamV2 *p);
gX_I0 gX_RendererParamJson_WriteV3(struct json_object *parent,
    const gX_I8 *key, const gX_RenBG_ParamV3 *p);
gX_I0 gX_RendererParamJson_WriteV4(struct json_object *parent,
    const gX_I8 *key, const gX_RenBG_ParamV4 *p);

gX_I0 gX_RendererParamJson_ReadScalar(struct json_object *parent,
    const gX_I8 *key, gX_RenBG_ParamScalar *p);
gX_I0 gX_RendererParamJson_ReadV2(struct json_object *parent,
    const gX_I8 *key, gX_RenBG_ParamV2 *p);
gX_I0 gX_RendererParamJson_ReadV3(struct json_object *parent,
    const gX_I8 *key, gX_RenBG_ParamV3 *p);
gX_I0 gX_RendererParamJson_ReadV4(struct json_object *parent,
    const gX_I8 *key, gX_RenBG_ParamV4 *p);

#ifdef __cplusplus
}
#endif

#endif //RENDERER_PARAM_JSON_H
