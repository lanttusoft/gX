/**********************************************************************************************
*
*   [gX: src/tools/gfx/scene_audit.cpp]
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

//ai: GX-I194 — live scene audit split out of gfx_editor.cpp. The classifier
//    keeps its bounded stack tables; scene accessors and camera positions are
//    caller-owned through the audit context.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "scene_audit.h"
#include "../../common/log.h"
#include "../../renderer/gfx.h"
#include "../../renderer/gfx/layout.h"
#include "../../renderer/gfx/glass_contract.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

static gX_RendererGFX_Model *(*s_modelAt)(gX_RendererGFX *, gX_I32);
static gX_RendererGFX_Light *(*s_lightAt)(gX_RendererGFX *, gX_I32);
static gX_RendererGFX_Decal *(*s_decalAt)(gX_RendererGFX *, gX_I32);
static gX_RendererGFX_Emitter *(*s_emitterAt)(gX_RendererGFX *, gX_I32);
static const gX_I8 *(*s_basename)(const gX_I8 *);
static gX_I32 s_cameraCount = 0;
static gX_I0 (*s_cameraPosition)(gX_I32, gX_F32v3 *);

//ai: GX-I064 live scene audit — the panel and the headless trace share one
//   classifier/overlap pass over the editor's live heaps. Bound arrays stay on
//   the stack so the lean BSS budget is unaffected.


static const gX_I8 *gfx_live_audit_severity_name(gX_I32 severity) {
    if (severity >= 2) return (const gX_I8 *)"high";
    if (severity == 1) return (const gX_I8 *)"medium";
    return (const gX_I8 *)"low";
}

static gX_I0 gfx_live_audit_add(gX_GFX_LiveAudit *audit, gX_I32 severity,
    const gX_I8 *kind, const gX_I8 *objects, const gX_I8 *detail)
{
    if (!audit || !kind) return;
    if (audit->findings >= GX_GFX_LIVE_AUDIT_MAX_FINDINGS) {
        audit->truncated = 1;
        return;
    }
    gX_GFX_LiveAuditFinding *finding = &audit->finding[audit->findings++];
    finding->severity = severity;
    snprintf((char *)finding->kind, sizeof(finding->kind), "%s",
        (const char *)kind);
    snprintf((char *)finding->objects, sizeof(finding->objects), "%s",
        objects ? (const char *)objects : "");
    snprintf((char *)finding->detail, sizeof(finding->detail), "%s",
        detail ? (const char *)detail : "");
    if (severity >= 2) audit->high++;
    else if (severity == 1) audit->medium++;
    else audit->low++;
}

static gX_I0 gfx_live_audit_append_label(gX_I8 *out, size_t capacity,
    const gX_I8 *label)
{
    if (!out || !label || capacity == 0) return;
    size_t length = strlen((const char *)out);
    if (length >= capacity - 1) return;
    snprintf((char *)out + length, capacity - length, "%s%s",
        length ? ", " : "", (const char *)label);
}

static gX_I1 gfx_live_audit_same_transform(gX_RendererGFX_Model *first,
    gX_RendererGFX_Model *second)
{
    if (!first || !second) return 0;
    const gX_F32 epsilon = 1.0e-5f;
    return fabsf(first->params.pos.x - second->params.pos.x) <= epsilon
        && fabsf(first->params.pos.y - second->params.pos.y) <= epsilon
        && fabsf(first->params.pos.z - second->params.pos.z) <= epsilon
        && fabsf(first->params.scale.x - second->params.scale.x) <= epsilon
        && fabsf(first->params.scale.y - second->params.scale.y) <= epsilon
        && fabsf(first->params.scale.z - second->params.scale.z) <= epsilon
        && fabsf(first->params.rotation.x - second->params.rotation.x)
            <= epsilon
        && fabsf(first->params.rotation.y - second->params.rotation.y)
            <= epsilon
        && fabsf(first->params.rotation.z - second->params.rotation.z)
            <= epsilon;
}

static gX_I1 gfx_live_audit_inside(const gX_F32 point[3],
    const gX_GFX_LiveAuditModel *model)
{
    return point[0] >= model->min[0] - GX_GFX_LIVE_AUDIT_EPS
        && point[0] <= model->max[0] + GX_GFX_LIVE_AUDIT_EPS
        && point[1] >= model->min[1] - GX_GFX_LIVE_AUDIT_EPS
        && point[1] <= model->max[1] + GX_GFX_LIVE_AUDIT_EPS
        && point[2] >= model->min[2] - GX_GFX_LIVE_AUDIT_EPS
        && point[2] <= model->max[2] + GX_GFX_LIVE_AUDIT_EPS;
}

static gX_I0 gfx_live_audit_run(gX_RendererGFX *gfx,
    gX_GFX_LiveAudit *audit);
static gX_I0 gfx_live_audit_trace_report(const gX_GFX_LiveAudit *audit);
static const gX_I8 *gfx_live_audit_severity_name(gX_I32 severity);

const gX_I8 *gfx_editor_live_audit_severity_name(gX_I32 severity)
{
    return gfx_live_audit_severity_name(severity);
}

gX_I0 gfx_editor_live_audit_run(gX_RendererGFX *gfx,
    const GfxSceneAuditContext *Context, gX_GFX_LiveAudit *audit)
{
    if (!Context) return;
    s_modelAt = Context->ModelAt;
    s_lightAt = Context->LightAt;
    s_decalAt = Context->DecalAt;
    s_emitterAt = Context->EmitterAt;
    s_basename = Context->Basename;
    s_cameraCount = Context->CameraCount;
    s_cameraPosition = Context->CameraPosition;
    gfx_live_audit_run(gfx, audit);
}

gX_I0 gfx_editor_live_audit_report(const gX_GFX_LiveAudit *audit)
{
    gfx_live_audit_trace_report(audit);
}

gX_I0 gfx_editor_live_audit_trace(gX_RendererGFX *gfx,
    const GfxSceneAuditContext *Context)
{
    if (!Context) return;
    gX_GFX_LiveAudit audit;
    memset(&audit, 0, sizeof(audit));
    gfx_editor_live_audit_run(gfx, Context, &audit);
    gfx_live_audit_trace_report(&audit);
}

static gX_I0 gfx_live_audit_run(gX_RendererGFX *gfx,
    gX_GFX_LiveAudit *audit);
static gX_I0 gfx_live_audit_trace_report(const gX_GFX_LiveAudit *audit);
static const gX_I8 *gfx_live_audit_severity_name(gX_I32 severity);

static gX_I0 gfx_live_audit_run(gX_RendererGFX *gfx,
    gX_GFX_LiveAudit *audit)
{
    if (!gfx || !audit) return;
    memset(audit, 0, sizeof(*audit));
    gX_GFX_LiveAuditModel models[GX_GFX_LIVE_AUDIT_MAX_MODELS];
    memset(models, 0, sizeof(models));
    gX_I32 modelCount = 0;
    gX_I32 mirrorCount = 0;
    gX_I32 mirrorTagCount[3] = {0, 0, 0};
    gX_I1 capFound = 0;
    gX_F32 planeHeight[GX_GFX_LIVE_AUDIT_MAX_PLANES];
    gX_F32 planeNormal[GX_GFX_LIVE_AUDIT_MAX_PLANES][3];
    gX_I32 planeCount = 0;
    gX_I8 planarLabels[512] = {0};

    for (gX_U32 slot = 0; slot < gfx->models.amount; slot++) {
        gX_RendererGFX_Model *model = s_modelAt(gfx, (gX_I32)slot);
        if (!model) continue;
        audit->models++;
        gX_I1 postCapture = gfx_glass_post_capture(
            model->params.enableRefraction, model->params.enableBlending,
            model->params.blendOpacity, gfx->state.shaderQuality);
        gX_I1 shadowCaster = gfx_shadow_caster(
            model->params.enableRefraction, model->params.enableBlending,
            model->params.blendOpacity, gfx->state.shaderQuality);
        if (postCapture) audit->postCapture++;
        if (shadowCaster) audit->shadowCasters++;
        if (model->params.planarReflection) audit->planar++;
        if (model->params.receiveSSR) audit->ssr++;
        if (model->params.enableReflections) audit->environment++;
        if (model->params.mirrorPair > 0) {
            mirrorCount++;
            if (model->params.mirrorPair <= 2)
                mirrorTagCount[model->params.mirrorPair]++;
        }

        gX_I8 label[96];
        snprintf((char *)label, sizeof(label), "model[%u]:%s",
            (unsigned)slot,
            s_basename(model->path));
        if (model->params.planarReflection) {
            gX_F32 height = model->params.reflectionPlaneHeight;
            gX_F32 nx = model->params.reflectionNormal.x;
            gX_F32 ny = model->params.reflectionNormal.y;
            gX_F32 nz = model->params.reflectionNormal.z;
            gX_I1 found = 0;
            for (gX_I32 pi = 0; pi < planeCount; pi++) {
                if (fabsf(height - planeHeight[pi]) <= 1.0e-3f
                    && fabsf(nx - planeNormal[pi][0]) <= 1.0e-3f
                    && fabsf(ny - planeNormal[pi][1]) <= 1.0e-3f
                    && fabsf(nz - planeNormal[pi][2]) <= 1.0e-3f) {
                    found = 1;
                    break;
                }
            }
            if (!found && planeCount < GX_GFX_LIVE_AUDIT_MAX_PLANES) {
                planeHeight[planeCount] = height;
                planeNormal[planeCount][0] = nx;
                planeNormal[planeCount][1] = ny;
                planeNormal[planeCount][2] = nz;
                planeCount++;
            }
            gfx_live_audit_append_label(planarLabels, sizeof(planarLabels),
                label);
            if (model->params.receiveSSR)
                gfx_live_audit_add(audit, 0,
                    (const gX_I8 *)"planar-receiver-ssr", label,
                    (const gX_I8 *)"planar receiver also opts into SSR; "
                    "SSR does not require a planar capture");
        }
        if (fabsf(model->params.scale.x) <= GX_GFX_LIVE_AUDIT_EPS
            || fabsf(model->params.scale.y) <= GX_GFX_LIVE_AUDIT_EPS
            || fabsf(model->params.scale.z) <= GX_GFX_LIVE_AUDIT_EPS) {
            gfx_live_audit_add(audit, 1, (const gX_I8 *)"zero-scale", label,
                (const gX_I8 *)"a model scale axis is zero");
        }
        if (!model->aabbValid) {
            audit->unbounded++;
            gfx_live_audit_add(audit, 1,
                (const gX_I8 *)"unknown-model-bounds", label,
                (const gX_I8 *)"model has no ready AABB; overlap checks skip it");
            continue;
        }
        if (modelCount >= GX_GFX_LIVE_AUDIT_MAX_MODELS) {
            if (!capFound) {
                gfx_live_audit_add(audit, 1,
                    (const gX_I8 *)"model-cap", label,
                    (const gX_I8 *)"more than 128 models; spatial audit capped");
                capFound = 1;
            }
            continue;
        }
        gX_F32 minimum[3] = {0.0f, 0.0f, 0.0f};
        gX_F32 maximum[3] = {0.0f, 0.0f, 0.0f};
        if (gX_RendererGFX_Layout_WorldAABB(gfx, slot, minimum, maximum) != 0) {
            audit->unbounded++;
            gfx_live_audit_add(audit, 1,
                (const gX_I8 *)"unknown-model-bounds", label,
                (const gX_I8 *)"world AABB is unavailable");
            continue;
        }
        if (getenv("GX_GFX_SCENE_AUDIT_BOUNDS"))
            gX_TraceLog(gX_LOG_INFO,
                "GFX_SCENE_AUDIT_BOUNDS: model[%u] path=%s local=%.4f/%.4f/%.4f.."
                "%.4f/%.4f/%.4f world=%.4f/%.4f/%.4f..%.4f/%.4f/%.4f",
                (unsigned)slot, (const char *)s_basename(model->path),
                (double)model->aabbMin[0], (double)model->aabbMin[1],
                (double)model->aabbMin[2], (double)model->aabbMax[0],
                (double)model->aabbMax[1], (double)model->aabbMax[2],
                (double)minimum[0], (double)minimum[1],
                (double)minimum[2], (double)maximum[0],
                (double)maximum[1], (double)maximum[2]);
        gX_GFX_LiveAuditModel *entry = &models[modelCount++];
        entry->slot = (gX_I32)slot;
        memcpy(entry->min, minimum, sizeof(entry->min));
        memcpy(entry->max, maximum, sizeof(entry->max));
        entry->shadowCaster = shadowCaster;
        entry->postCapture = postCapture;
        snprintf((char *)entry->label, sizeof(entry->label), "%s",
            (const char *)label);
    }

    for (gX_I32 first = 0; first < modelCount; first++) {
        for (gX_I32 second = first + 1; second < modelCount; second++) {
            gX_GFX_LiveAuditModel *a = &models[first];
            gX_GFX_LiveAuditModel *b = &models[second];
            gX_F32 low[3];
            gX_F32 high[3];
            gX_F32 extent[3];
            for (gX_I32 axis = 0; axis < 3; axis++) {
                low[axis] = a->min[axis] > b->min[axis]
                    ? a->min[axis] : b->min[axis];
                high[axis] = a->max[axis] < b->max[axis]
                    ? a->max[axis] : b->max[axis];
                extent[axis] = high[axis] - low[axis];
                if (extent[axis] < 0.0f) extent[axis] = 0.0f;
            }
            gX_F32 volume = extent[0] * extent[1] * extent[2];
            if (volume <= GX_GFX_LIVE_AUDIT_EPS) continue;
            audit->overlaps++;
            gX_I1 contained = (a->min[0] <= b->min[0] + GX_GFX_LIVE_AUDIT_EPS
                && a->min[1] <= b->min[1] + GX_GFX_LIVE_AUDIT_EPS
                && a->min[2] <= b->min[2] + GX_GFX_LIVE_AUDIT_EPS
                && a->max[0] >= b->max[0] - GX_GFX_LIVE_AUDIT_EPS
                && a->max[1] >= b->max[1] - GX_GFX_LIVE_AUDIT_EPS
                && a->max[2] >= b->max[2] - GX_GFX_LIVE_AUDIT_EPS)
                || (b->min[0] <= a->min[0] + GX_GFX_LIVE_AUDIT_EPS
                && b->min[1] <= a->min[1] + GX_GFX_LIVE_AUDIT_EPS
                && b->min[2] <= a->min[2] + GX_GFX_LIVE_AUDIT_EPS
                && b->max[0] >= a->max[0] - GX_GFX_LIVE_AUDIT_EPS
                && b->max[1] >= a->max[1] - GX_GFX_LIVE_AUDIT_EPS
                && b->max[2] >= a->max[2] - GX_GFX_LIVE_AUDIT_EPS);
            gX_I1 coplanar = 0;
            for (gX_I32 axis = 0; axis < 3; axis++) {
                gX_I32 otherA = (axis + 1) % 3;
                gX_I32 otherB = (axis + 2) % 3;
                gX_F32 gapA = fabsf(a->max[axis] - b->min[axis]);
                gX_F32 gapB = fabsf(b->max[axis] - a->min[axis]);
                gX_F32 gap = gapA < gapB ? gapA : gapB;
                gX_F32 overlapA = (a->max[otherA] < b->max[otherA]
                    ? a->max[otherA] : b->max[otherA])
                    - (a->min[otherA] > b->min[otherA]
                    ? a->min[otherA] : b->min[otherA]);
                gX_F32 overlapB = (a->max[otherB] < b->max[otherB]
                    ? a->max[otherB] : b->max[otherB])
                    - (a->min[otherB] > b->min[otherB]
                    ? a->min[otherB] : b->min[otherB]);
                if (gap <= 0.01f && overlapA > GX_GFX_LIVE_AUDIT_EPS
                    && overlapB > GX_GFX_LIVE_AUDIT_EPS) {
                    coplanar = 1;
                    break;
                }
            }
            gX_RendererGFX_Model *modelA = s_modelAt(gfx, a->slot);
            gX_RendererGFX_Model *modelB = s_modelAt(gfx, b->slot);
            const gX_I8 *kind = (const gX_I8 *)"model-overlap";
            gX_I32 severity = 1;
            if (a->postCapture && b->postCapture) {
                kind = (const gX_I8 *)"transparent-intersection";
                severity = 2;
                audit->transparent++;
            } else if (contained) {
                kind = (const gX_I8 *)"contained-model";
                severity = 0;
                audit->contained++;
            } else if (coplanar) {
                kind = (const gX_I8 *)"coplanar-surfaces";
                audit->coplanar++;
            }
            if (gfx_live_audit_same_transform(modelA, modelB)) {
                kind = (const gX_I8 *)"duplicate-placement";
                severity = 0;
                audit->duplicates++;
            }
            gX_I8 objects[160];
            snprintf((char *)objects, sizeof(objects), "%s, %s",
                (const char *)a->label, (const char *)b->label);
            gX_I8 detail[160];
            snprintf((char *)detail, sizeof(detail),
                "volume %.4f depth %.3f/%.3f/%.3f containment=%d coplanar=%d",
                (double)volume, (double)extent[0], (double)extent[1],
                (double)extent[2], (gX_I32)contained, (gX_I32)coplanar);
            gfx_live_audit_add(audit, severity, kind, objects, detail);
        }
    }

    for (gX_U32 slot = 0; slot < gfx->lights.amount; slot++) {
        gX_RendererGFX_Light *light = s_lightAt(gfx, (gX_I32)slot);
        if (!light) continue;
        audit->lights++;
        if ((light->type != 1 && light->type != 2) || !light->castShadows)
            continue;
        gX_F32 point[3] = {light->pos.x, light->pos.y, light->pos.z};
        for (gX_I32 mi = 0; mi < modelCount; mi++) {
            if (!models[mi].shadowCaster) continue;
            if (!gfx_live_audit_inside(point, &models[mi])) continue;
            gX_I8 objects[160];
            snprintf((char *)objects, sizeof(objects), "light[%u], %s",
                (unsigned)slot, (const char *)models[mi].label);
            gfx_live_audit_add(audit, 0,
                (const gX_I8 *)"light-enclosed-by-caster", objects,
                (const gX_I8 *)"point/spot light is inside a caster AABB; "
                "the engine skips that caster for the shadow pass");
        }
    }
    audit->cameras = s_cameraCount;
    for (gX_I32 ci = 0; ci < s_cameraCount; ci++) {
        gX_F32v3 cameraPosition = {0.0f, 0.0f, 0.0f};
        if (s_cameraPosition) s_cameraPosition(ci, &cameraPosition);
        gX_F32 point[3] = {cameraPosition.x, cameraPosition.y,
            cameraPosition.z};
        for (gX_I32 mi = 0; mi < modelCount; mi++) {
            if (!gfx_live_audit_inside(point, &models[mi])) continue;
            gX_I8 objects[160];
            snprintf((char *)objects, sizeof(objects), "camera[%d], %s",
                ci, (const char *)models[mi].label);
            gfx_live_audit_add(audit, 0,
                (const gX_I8 *)"camera-inside-model", objects,
                (const gX_I8 *)"camera position is inside the model AABB");
        }
    }
    //ai: multi-plane receivers are captured per unique plane up to the
    //    renderer budget; only the overflow is an authoring finding now.
    if (planeCount > GFX_PLANAR_MAX)
        gfx_live_audit_add(audit, 1,
            (const gX_I8 *)"multi-plane-planar", planarLabels,
            (const gX_I8 *)"distinct planar planes exceed the six-plane "
            "capture budget; extra receivers are not captured "
            "(no plane-0 fallback)");
    if (mirrorCount > 0
        && (mirrorTagCount[1] != 1 || mirrorTagCount[2] != 1))
        gfx_live_audit_add(audit, 1,
            (const gX_I8 *)"mirror-pair-count",
            (const gX_I8 *)"mirror receivers",
            (const gX_I8 *)"two-mirror pair requires exactly one A and one B "
            "receiver");
    for (gX_U32 slot = 0; slot < gfx->decals.amount; slot++) {
        gX_RendererGFX_Decal *decal = s_decalAt(gfx, (gX_I32)slot);
        if (!decal) continue;
        audit->decals++;
        if (decal->size <= GX_GFX_LIVE_AUDIT_EPS)
            gfx_live_audit_add(audit, 1, (const gX_I8 *)"decal-size",
                (const gX_I8 *)"decal", (const gX_I8 *)"decal size must be "
                "positive");
        if (decal->normal.x * decal->normal.x
                + decal->normal.y * decal->normal.y
                + decal->normal.z * decal->normal.z
            <= GX_GFX_LIVE_AUDIT_EPS)
            gfx_live_audit_add(audit, 1, (const gX_I8 *)"decal-normal-zero",
                (const gX_I8 *)"decal", (const gX_I8 *)"decal normal is "
                "zero-length");
    }
    for (gX_U32 slot = 0; slot < gfx->particle.emitters.amount; slot++) {
        gX_RendererGFX_Emitter *emitter = s_emitterAt(gfx, (gX_I32)slot);
        if (!emitter) continue;
        audit->emitters++;
        if (emitter->active && emitter->emitRate <= 0.0f)
            gfx_live_audit_add(audit, 0, (const gX_I8 *)"emitter-zero-rate",
                (const gX_I8 *)"emitter", (const gX_I8 *)"active emitter has "
                "a zero emit rate");
    }
    if (audit->truncated)
        gfx_live_audit_add(audit, 1, (const gX_I8 *)"findings-truncated",
            (const gX_I8 *)"audit", (const gX_I8 *)"finding buffer reached "
            "its 48-entry cap");
}

static gX_I0 gfx_live_audit_trace_report(const gX_GFX_LiveAudit *audit)
{
    if (!audit) return;
    gX_TraceLog(gX_LOG_INFO,
        "GFX_SCENE_AUDIT_LIVE: status=%s models=%d lights=%d cameras=%d "
        "decals=%d emitters=%d findings=%d high=%d medium=%d low=%d "
        "overlaps=%d contained=%d duplicates=%d coplanar=%d transparent=%d "
        "shadow=%d post=%d planar=%d ssr=%d environment=%d unbounded=%d "
        "truncated=%d",
        (audit->findings == 0 && !audit->truncated) ? "clean" : "issues",
        (gX_I32)audit->models, (gX_I32)audit->lights,
        (gX_I32)audit->cameras, (gX_I32)audit->decals,
        (gX_I32)audit->emitters, (gX_I32)audit->findings,
        (gX_I32)audit->high, (gX_I32)audit->medium, (gX_I32)audit->low,
        (gX_I32)audit->overlaps, (gX_I32)audit->contained,
        (gX_I32)audit->duplicates, (gX_I32)audit->coplanar,
        (gX_I32)audit->transparent, (gX_I32)audit->shadowCasters,
        (gX_I32)audit->postCapture, (gX_I32)audit->planar,
        (gX_I32)audit->ssr, (gX_I32)audit->environment,
        (gX_I32)audit->unbounded, (gX_I32)audit->truncated);
    for (gX_I32 fi = 0; fi < audit->findings; fi++) {
        const gX_GFX_LiveAuditFinding *finding = &audit->finding[fi];
        gX_TraceLog(gX_LOG_INFO,
            "GFX_SCENE_AUDIT_LIVE_FINDING: severity=%s kind=%s objects=%s "
            "detail=%s",
            (const char *)gfx_live_audit_severity_name(finding->severity),
            (const char *)finding->kind, (const char *)finding->objects,
            (const char *)finding->detail);
    }
}

static gX_I0 gfx_live_audit_trace(gX_RendererGFX *gfx)
{
    gX_GFX_LiveAudit audit;
    gfx_live_audit_run(gfx, &audit);
    gfx_live_audit_trace_report(&audit);
}


#endif //gX_ENABLE_RENDERER
