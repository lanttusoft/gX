/**********************************************************************************************
*
*   [gX: src/renderer/param_json.c]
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

#include "param_json.h"
#include "../../common/marshal/json_impl.h"

gX_I0 gX_RendererParamJson_AddF32(struct json_object *obj, const gX_I8 *key,
    gX_F32 val)
{
    json_object_object_add(obj, key, json_object_new_double(val));
}

gX_I0 gX_RendererParamJson_AddV2(struct json_object *obj, const gX_I8 *key,
    gX_F32v2 val)
{
    struct json_object *arr = json_object_new_array();
    json_object_array_add(arr, json_object_new_double(val.x));
    json_object_array_add(arr, json_object_new_double(val.y));
    json_object_object_add(obj, key, arr);
}

gX_I0 gX_RendererParamJson_AddV3(struct json_object *obj, const gX_I8 *key,
    gX_F32v3 val)
{
    struct json_object *arr = json_object_new_array();
    json_object_array_add(arr, json_object_new_double(val.x));
    json_object_array_add(arr, json_object_new_double(val.y));
    json_object_array_add(arr, json_object_new_double(val.z));
    json_object_object_add(obj, key, arr);
}

gX_I0 gX_RendererParamJson_AddV4(struct json_object *obj, const gX_I8 *key,
    gX_F32v4 val)
{
    struct json_object *arr = json_object_new_array();
    json_object_array_add(arr, json_object_new_double(val.x));
    json_object_array_add(arr, json_object_new_double(val.y));
    json_object_array_add(arr, json_object_new_double(val.z));
    json_object_array_add(arr, json_object_new_double(val.w));
    json_object_object_add(obj, key, arr);
}

gX_I0 gX_RendererParamJson_AddColor(struct json_object *obj, const gX_I8 *key,
    gX_Color val)
{
    struct json_object *arr = json_object_new_array();
    json_object_array_add(arr, json_object_new_int(val.r));
    json_object_array_add(arr, json_object_new_int(val.g));
    json_object_array_add(arr, json_object_new_int(val.b));
    json_object_array_add(arr, json_object_new_int(val.a));
    json_object_object_add(obj, key, arr);
}

gX_I32 gX_RendererParamJson_GetF32(struct json_object *parent,
    const gX_I8 *key, gX_F32 *out)
{
    struct json_object *jVal = NULL;
    if (!json_object_object_get_ex(parent, key, &jVal)) return 1;
    *out = (gX_F32)json_object_get_double(jVal);
    return 0;
}

gX_I32 gX_RendererParamJson_GetV2(struct json_object *parent,
    const gX_I8 *key, gX_F32v2 *out)
{
    struct json_object *jVal = NULL;
    if (!json_object_object_get_ex(parent, key, &jVal)) return 1;
    if (json_object_array_length(jVal) < 2) return 1;
    out->x = (gX_F32)json_object_get_double(json_object_array_get_idx(jVal, 0));
    out->y = (gX_F32)json_object_get_double(json_object_array_get_idx(jVal, 1));
    return 0;
}

gX_I32 gX_RendererParamJson_GetV3(struct json_object *parent,
    const gX_I8 *key, gX_F32v3 *out)
{
    struct json_object *jVal = NULL;
    if (!json_object_object_get_ex(parent, key, &jVal)) return 1;
    if (json_object_array_length(jVal) < 3) return 1;
    out->x = (gX_F32)json_object_get_double(json_object_array_get_idx(jVal, 0));
    out->y = (gX_F32)json_object_get_double(json_object_array_get_idx(jVal, 1));
    out->z = (gX_F32)json_object_get_double(json_object_array_get_idx(jVal, 2));
    return 0;
}

gX_I32 gX_RendererParamJson_GetV4(struct json_object *parent,
    const gX_I8 *key, gX_F32v4 *out)
{
    struct json_object *jVal = NULL;
    if (!json_object_object_get_ex(parent, key, &jVal)) return 1;
    if (json_object_array_length(jVal) < 4) return 1;
    out->x = (gX_F32)json_object_get_double(json_object_array_get_idx(jVal, 0));
    out->y = (gX_F32)json_object_get_double(json_object_array_get_idx(jVal, 1));
    out->z = (gX_F32)json_object_get_double(json_object_array_get_idx(jVal, 2));
    out->w = (gX_F32)json_object_get_double(json_object_array_get_idx(jVal, 3));
    return 0;
}

gX_I32 gX_RendererParamJson_GetColor(struct json_object *parent,
    const gX_I8 *key, gX_Color *out)
{
    struct json_object *jVal = NULL;
    if (!json_object_object_get_ex(parent, key, &jVal)) return 1;
    if (json_object_array_length(jVal) < 4) return 1;
    out->r = (gX_U8)json_object_get_int(json_object_array_get_idx(jVal, 0));
    out->g = (gX_U8)json_object_get_int(json_object_array_get_idx(jVal, 1));
    out->b = (gX_U8)json_object_get_int(json_object_array_get_idx(jVal, 2));
    out->a = (gX_U8)json_object_get_int(json_object_array_get_idx(jVal, 3));
    return 0;
}

gX_I0 gX_RendererParamJson_WriteScalar(struct json_object *parent,
    const gX_I8 *key, const gX_RenBG_ParamScalar *p)
{
    struct json_object *obj = json_object_new_object();
    gX_RendererParamJson_AddF32(obj, "constant", p->constant);
    gX_RendererParamJson_AddF32(obj, "defaultvalue", p->defaultvalue);
    gX_RendererParamJson_AddF32(obj, "velocity", p->velocity);
    gX_RendererParamJson_AddF32(obj, "acceleration", p->acceleration);
    {
        struct json_object *oscs = json_object_new_object();
        {
            struct json_object *osc = json_object_new_object();
            gX_RendererParamJson_AddF32(osc, "amplitude", p->amplitude[0]);
            gX_RendererParamJson_AddF32(osc, "frequency", p->frequency[0]);
            gX_RendererParamJson_AddF32(osc, "phase", p->phase[0]);
            json_object_object_add(oscs, "osc[0]", osc);
        }
        {
            struct json_object *osc = json_object_new_object();
            gX_RendererParamJson_AddF32(osc, "amplitude", p->amplitude[1]);
            gX_RendererParamJson_AddF32(osc, "frequency", p->frequency[1]);
            gX_RendererParamJson_AddF32(osc, "phase", p->phase[1]);
            json_object_object_add(oscs, "osc[1]", osc);
        }
        json_object_object_add(obj, "oscillators", oscs);
    }
    json_object_object_add(parent, key, obj);
}

gX_I0 gX_RendererParamJson_WriteV2(struct json_object *parent,
    const gX_I8 *key, const gX_RenBG_ParamV2 *p)
{
    struct json_object *obj = json_object_new_object();
    gX_RendererParamJson_AddV2(obj, "constant", p->constant);
    gX_RendererParamJson_AddV2(obj, "defaultvalue", p->defaultvalue);
    gX_RendererParamJson_AddV2(obj, "velocity", p->velocity);
    gX_RendererParamJson_AddV2(obj, "acceleration", p->acceleration);
    {
        struct json_object *oscs = json_object_new_object();
        {
            struct json_object *osc = json_object_new_object();
            gX_RendererParamJson_AddV2(osc, "amplitude", p->amplitude[0]);
            gX_RendererParamJson_AddV2(osc, "frequency", p->frequency[0]);
            gX_RendererParamJson_AddV2(osc, "phase", p->phase[0]);
            json_object_object_add(oscs, "osc[0]", osc);
        }
        {
            struct json_object *osc = json_object_new_object();
            gX_RendererParamJson_AddV2(osc, "amplitude", p->amplitude[1]);
            gX_RendererParamJson_AddV2(osc, "frequency", p->frequency[1]);
            gX_RendererParamJson_AddV2(osc, "phase", p->phase[1]);
            json_object_object_add(oscs, "osc[1]", osc);
        }
        json_object_object_add(obj, "oscillators", oscs);
    }
    json_object_object_add(parent, key, obj);
}

gX_I0 gX_RendererParamJson_WriteV3(struct json_object *parent,
    const gX_I8 *key, const gX_RenBG_ParamV3 *p)
{
    struct json_object *obj = json_object_new_object();
    gX_RendererParamJson_AddV3(obj, "constant", p->constant);
    gX_RendererParamJson_AddV3(obj, "defaultvalue", p->defaultvalue);
    gX_RendererParamJson_AddV3(obj, "velocity", p->velocity);
    gX_RendererParamJson_AddV3(obj, "acceleration", p->acceleration);
    {
        struct json_object *oscs = json_object_new_object();
        {
            struct json_object *osc = json_object_new_object();
            gX_RendererParamJson_AddV3(osc, "amplitude", p->amplitude[0]);
            gX_RendererParamJson_AddV3(osc, "frequency", p->frequency[0]);
            gX_RendererParamJson_AddV3(osc, "phase", p->phase[0]);
            json_object_object_add(oscs, "osc[0]", osc);
        }
        {
            struct json_object *osc = json_object_new_object();
            gX_RendererParamJson_AddV3(osc, "amplitude", p->amplitude[1]);
            gX_RendererParamJson_AddV3(osc, "frequency", p->frequency[1]);
            gX_RendererParamJson_AddV3(osc, "phase", p->phase[1]);
            json_object_object_add(oscs, "osc[1]", osc);
        }
        json_object_object_add(obj, "oscillators", oscs);
    }
    json_object_object_add(parent, key, obj);
}

gX_I0 gX_RendererParamJson_WriteV4(struct json_object *parent,
    const gX_I8 *key, const gX_RenBG_ParamV4 *p)
{
    struct json_object *obj = json_object_new_object();
    gX_RendererParamJson_AddV4(obj, "constant", p->constant);
    gX_RendererParamJson_AddV4(obj, "defaultvalue", p->defaultvalue);
    gX_RendererParamJson_AddV4(obj, "velocity", p->velocity);
    gX_RendererParamJson_AddV4(obj, "acceleration", p->acceleration);
    {
        struct json_object *oscs = json_object_new_object();
        {
            struct json_object *osc = json_object_new_object();
            gX_RendererParamJson_AddV4(osc, "amplitude", p->amplitude[0]);
            gX_RendererParamJson_AddV4(osc, "frequency", p->frequency[0]);
            gX_RendererParamJson_AddV4(osc, "phase", p->phase[0]);
            json_object_object_add(oscs, "osc[0]", osc);
        }
        {
            struct json_object *osc = json_object_new_object();
            gX_RendererParamJson_AddV4(osc, "amplitude", p->amplitude[1]);
            gX_RendererParamJson_AddV4(osc, "frequency", p->frequency[1]);
            gX_RendererParamJson_AddV4(osc, "phase", p->phase[1]);
            json_object_object_add(oscs, "osc[1]", osc);
        }
        json_object_object_add(obj, "oscillators", oscs);
    }
    json_object_object_add(parent, key, obj);
}

gX_I0 gX_RendererParamJson_ReadScalar(struct json_object *parent,
    const gX_I8 *key, gX_RenBG_ParamScalar *p)
{
    struct json_object *obj = NULL;
    if (!json_object_object_get_ex(parent, key, &obj)) return;
    gX_RendererParamJson_GetF32(obj, "constant", &p->constant);
    gX_RendererParamJson_GetF32(obj, "defaultvalue", &p->defaultvalue);
    gX_RendererParamJson_GetF32(obj, "velocity", &p->velocity);
    gX_RendererParamJson_GetF32(obj, "acceleration", &p->acceleration);
    {
        struct json_object *oscs = NULL;
        if (json_object_object_get_ex(obj, "oscillators", &oscs))
        {
            {
                struct json_object *osc = NULL;
                if (json_object_object_get_ex(oscs, "osc[0]", &osc))
                {
                    gX_RendererParamJson_GetF32(osc, "amplitude", &p->amplitude[0]);
                    gX_RendererParamJson_GetF32(osc, "frequency", &p->frequency[0]);
                    gX_RendererParamJson_GetF32(osc, "phase", &p->phase[0]);
                }
            }
            {
                struct json_object *osc = NULL;
                if (json_object_object_get_ex(oscs, "osc[1]", &osc))
                {
                    gX_RendererParamJson_GetF32(osc, "amplitude", &p->amplitude[1]);
                    gX_RendererParamJson_GetF32(osc, "frequency", &p->frequency[1]);
                    gX_RendererParamJson_GetF32(osc, "phase", &p->phase[1]);
                }
            }
        }
    }
}

gX_I0 gX_RendererParamJson_ReadV2(struct json_object *parent,
    const gX_I8 *key, gX_RenBG_ParamV2 *p)
{
    struct json_object *obj = NULL;
    if (!json_object_object_get_ex(parent, key, &obj)) return;
    gX_RendererParamJson_GetV2(obj, "constant", &p->constant);
    gX_RendererParamJson_GetV2(obj, "defaultvalue", &p->defaultvalue);
    gX_RendererParamJson_GetV2(obj, "velocity", &p->velocity);
    gX_RendererParamJson_GetV2(obj, "acceleration", &p->acceleration);
    {
        struct json_object *oscs = NULL;
        if (json_object_object_get_ex(obj, "oscillators", &oscs))
        {
            {
                struct json_object *osc = NULL;
                if (json_object_object_get_ex(oscs, "osc[0]", &osc))
                {
                    gX_RendererParamJson_GetV2(osc, "amplitude", &p->amplitude[0]);
                    gX_RendererParamJson_GetV2(osc, "frequency", &p->frequency[0]);
                    gX_RendererParamJson_GetV2(osc, "phase", &p->phase[0]);
                }
            }
            {
                struct json_object *osc = NULL;
                if (json_object_object_get_ex(oscs, "osc[1]", &osc))
                {
                    gX_RendererParamJson_GetV2(osc, "amplitude", &p->amplitude[1]);
                    gX_RendererParamJson_GetV2(osc, "frequency", &p->frequency[1]);
                    gX_RendererParamJson_GetV2(osc, "phase", &p->phase[1]);
                }
            }
        }
    }
}

gX_I0 gX_RendererParamJson_ReadV3(struct json_object *parent,
    const gX_I8 *key, gX_RenBG_ParamV3 *p)
{
    struct json_object *obj = NULL;
    if (!json_object_object_get_ex(parent, key, &obj)) return;
    gX_RendererParamJson_GetV3(obj, "constant", &p->constant);
    gX_RendererParamJson_GetV3(obj, "defaultvalue", &p->defaultvalue);
    gX_RendererParamJson_GetV3(obj, "velocity", &p->velocity);
    gX_RendererParamJson_GetV3(obj, "acceleration", &p->acceleration);
    {
        struct json_object *oscs = NULL;
        if (json_object_object_get_ex(obj, "oscillators", &oscs))
        {
            {
                struct json_object *osc = NULL;
                if (json_object_object_get_ex(oscs, "osc[0]", &osc))
                {
                    gX_RendererParamJson_GetV3(osc, "amplitude", &p->amplitude[0]);
                    gX_RendererParamJson_GetV3(osc, "frequency", &p->frequency[0]);
                    gX_RendererParamJson_GetV3(osc, "phase", &p->phase[0]);
                }
            }
            {
                struct json_object *osc = NULL;
                if (json_object_object_get_ex(oscs, "osc[1]", &osc))
                {
                    gX_RendererParamJson_GetV3(osc, "amplitude", &p->amplitude[1]);
                    gX_RendererParamJson_GetV3(osc, "frequency", &p->frequency[1]);
                    gX_RendererParamJson_GetV3(osc, "phase", &p->phase[1]);
                }
            }
        }
    }
}

gX_I0 gX_RendererParamJson_ReadV4(struct json_object *parent,
    const gX_I8 *key, gX_RenBG_ParamV4 *p)
{
    struct json_object *obj = NULL;
    if (!json_object_object_get_ex(parent, key, &obj)) return;
    gX_RendererParamJson_GetV4(obj, "constant", &p->constant);
    gX_RendererParamJson_GetV4(obj, "defaultvalue", &p->defaultvalue);
    gX_RendererParamJson_GetV4(obj, "velocity", &p->velocity);
    gX_RendererParamJson_GetV4(obj, "acceleration", &p->acceleration);
    {
        struct json_object *oscs = NULL;
        if (json_object_object_get_ex(obj, "oscillators", &oscs))
        {
            {
                struct json_object *osc = NULL;
                if (json_object_object_get_ex(oscs, "osc[0]", &osc))
                {
                    gX_RendererParamJson_GetV4(osc, "amplitude", &p->amplitude[0]);
                    gX_RendererParamJson_GetV4(osc, "frequency", &p->frequency[0]);
                    gX_RendererParamJson_GetV4(osc, "phase", &p->phase[0]);
                }
            }
            {
                struct json_object *osc = NULL;
                if (json_object_object_get_ex(oscs, "osc[1]", &osc))
                {
                    gX_RendererParamJson_GetV4(osc, "amplitude", &p->amplitude[1]);
                    gX_RendererParamJson_GetV4(osc, "frequency", &p->frequency[1]);
                    gX_RendererParamJson_GetV4(osc, "phase", &p->phase[1]);
                }
            }
        }
    }
}

