/**********************************************************************************************
*
*   [gX: src/renderer/gfx/view_effect.c]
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

#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "../gfx.h"
#include "view_effect.h"

#include "../../camera.h"
#include "../../main.h"
#include "../../settings.h"

#include "../../common/log.h"
#include "../../gxmath/constants.h"
#include "../../gxmath/matrix.h"

#define GX_VIEW_EFFECT_MAX_TRANSLATION 1.0f
#define GX_VIEW_EFFECT_MAX_ANGLE       10.0f
#define GX_VIEW_EFFECT_MAX_FREQUENCY   20.0f
#define GX_VIEW_EFFECT_MAX_DURATION    3600.0f
#define GX_VIEW_EFFECT_MAX_TIME        3600.0
#define GX_VIEW_EFFECT_MAX_DT          (1.0 / 4.0)

//ai: these constants define the first deterministic shake recipe. The three
//    frequencies are intentionally incommensurate; the weights sum to one so
//    a single axis stays inside the authored amplitude.
#define GX_VIEW_EFFECT_FREQ2 1.618034f
#define GX_VIEW_EFFECT_FREQ3 2.414214f

//ai: GX-I349 — cache launch-time view-effect env values once.
typedef struct ViewEffectEnv
{
    gX_I1 ready;
    gX_I1 timeSet;
    gX_F64 time;
    gX_I1 shakeSet;
    gX_I1 enabled;
    gX_I1 ampSet;
    gX_F32 amplitude;
    gX_I1 angleSet;
    gX_F32 angle;
    gX_I1 freqSet;
    gX_F32 frequency;
    gX_I1 phaseSet;
    gX_F32 phase;
    gX_I1 seedSet;
    gX_U32 seed;
    gX_I1 decaySet;
    gX_F32 decay;
    gX_I1 durationSet;
    gX_F32 duration;
    gX_I1 trace;
} ViewEffectEnv;

static ViewEffectEnv viewEffectEnv;

static const ViewEffectEnv *ViewEffect_Env(void)
{
    ViewEffectEnv *env = &viewEffectEnv;
    if (env->ready) return env;
    const gX_I8 *value = getenv("GX_T_VIEW_SHAKE_TIME");
    if (value && value[0])
    {
        gX_F64 parsed = (gX_F64)atof((const char *)value);
        if (isfinite(parsed) && parsed >= 0.0)
        {
            env->timeSet = 1;
            env->time = parsed;
        }
    }
    value = getenv("GX_T_VIEW_SHAKE");
    if (value && value[0])
    {
        env->shakeSet = 1;
        env->enabled = value[0] != '0';
    }
    value = getenv("GX_T_VIEW_SHAKE_AMP");
    if (value && value[0])
    {
        env->ampSet = 1;
        env->amplitude = (gX_F32)atof((const char *)value);
    }
    value = getenv("GX_T_VIEW_SHAKE_ANGLE");
    if (value && value[0])
    {
        env->angleSet = 1;
        env->angle = (gX_F32)atof((const char *)value);
    }
    value = getenv("GX_T_VIEW_SHAKE_FREQ");
    if (value && value[0])
    {
        env->freqSet = 1;
        env->frequency = (gX_F32)atof((const char *)value);
    }
    value = getenv("GX_T_VIEW_SHAKE_PHASE");
    if (value && value[0])
    {
        env->phaseSet = 1;
        env->phase = (gX_F32)atof((const char *)value);
    }
    value = getenv("GX_T_VIEW_SHAKE_SEED");
    if (value && value[0])
    {
        env->seedSet = 1;
        env->seed = (gX_U32)strtoul((const char *)value, NULL, 10);
    }
    value = getenv("GX_T_VIEW_SHAKE_DECAY");
    if (value && value[0])
    {
        env->decaySet = 1;
        env->decay = (gX_F32)atof((const char *)value);
    }
    value = getenv("GX_T_VIEW_SHAKE_DURATION");
    if (value && value[0])
    {
        env->durationSet = 1;
        env->duration = (gX_F32)atof((const char *)value);
    }
    value = getenv("GX_VIEW_EFFECT_TRACE");
    env->trace = value && value[0] == '1';
    env->ready = 1;
    return env;
}

static gX_F32 ViewEffect_Finite(gX_F32 value, gX_F32 fallback)
{
    return isfinite(value) ? value : fallback;
}

static gX_F32 ViewEffect_Clamp(gX_F32 value, gX_F32 low, gX_F32 high)
{
    if (value < low) return low;
    if (value > high) return high;
    return value;
}

static gX_U32 ViewEffect_HashU32(gX_U32 value)
{
    value ^= value >> 16;
    value *= 0x7feb352du;
    value ^= value >> 15;
    value *= 0x846ca68bu;
    value ^= value >> 16;
    return value;
}

static gX_F32 ViewEffect_Rand01(gX_U32 seed, gX_U32 lane)
{
    gX_U32 value = ViewEffect_HashU32(seed + lane * 0x9e3779b9u);
    return (gX_F32)(value >> 8) * (1.0f / 16777216.0f);
}

static gX_F32 ViewEffect_Wave(gX_F32 time, gX_F32 frequency, gX_F32 phase)
{
    const gX_F32 tau = 2.0f * gX_PI;
    gX_F32 primary = sinf(tau * frequency * time + phase);
    gX_F32 secondary = sinf(tau * frequency * GX_VIEW_EFFECT_FREQ2 * time
        + phase * 1.37f + 1.1f);
    gX_F32 tertiary = sinf(tau * frequency * GX_VIEW_EFFECT_FREQ3 * time
        + phase * 0.71f + 2.3f);
    return 0.5f * primary + 0.3f * secondary + 0.2f * tertiary;
}

static gX_F32 ViewEffect_Gain(const gX_RendererGFX_ViewEffect *effect, gX_F64 time)
{
    gX_F32 duration = ViewEffect_Clamp(
        ViewEffect_Finite(effect->duration, 0.0f), 0.0f,
        GX_VIEW_EFFECT_MAX_DURATION);
    gX_F32 decay = ViewEffect_Clamp(
        ViewEffect_Finite(effect->decay, 0.0f), 0.0f, 1000.0f);
    if (duration > 0.0f && time >= (gX_F64)duration) return 0.0f;
    if (decay > 0.0f) return expf(-decay * (gX_F32)time);
    return 1.0f;
}

static gX_F64 ViewEffect_EnvTime(gX_F64 fallback)
{
    const ViewEffectEnv *env = ViewEffect_Env();
    if (!env->timeSet) return fallback;
    return env->time;
}

static gX_I0 ViewEffect_ApplyEnv(gX_RendererGFX_ViewEffect *effect)
{
    const ViewEffectEnv *env = ViewEffect_Env();
    if (env->shakeSet) effect->enabled = env->enabled;
    if (env->ampSet) effect->amplitude = env->amplitude;
    if (env->angleSet) effect->angle = env->angle;
    if (env->freqSet) effect->frequency = env->frequency;
    if (env->phaseSet) effect->phase = env->phase;
    if (env->seedSet) effect->seed = env->seed;
    if (env->decaySet) effect->decay = env->decay;
    if (env->durationSet) effect->duration = env->duration;
}

static gX_I0 ViewEffect_Resolve(const gX_RendererGFX_ViewEffect *effect,
    gX_RendererGFX_ViewEffect *resolved)
{
    *resolved = *effect;
    ViewEffect_ApplyEnv(resolved);
    resolved->reducedMotion = settings.reduceMotion != 0;
    resolved->active = 0;
}

gX_I0 gX_RendererGFX_ViewEffect_Reset(gX_RendererGFX_ViewEffect *effect)
{
    if (!effect) return;
    memset(effect, 0, sizeof(*effect));
    effect->amplitude = 0.04f;
    effect->angle = 0.50f;
    effect->frequency = 2.20f;
    effect->phase = 0.0f;
    effect->seed = 1u;
    effect->matrixFrame = ~(gX_U64)0;
    effect->matrix = gX_Matrix_Identity();
}

gX_I0 gX_RendererGFX_ViewEffect_Trigger(gX_RendererGFX_ViewEffect *effect)
{
    if (!effect) return;
    effect->time = 0.0;
    effect->matrixFrame = ~(gX_U64)0;
    effect->active = effect->enabled && !effect->reducedMotion;
}

gX_I0 gX_RendererGFX_ViewEffect_Evaluate(const gX_RendererGFX_ViewEffect *effect,
    gX_F64 time, gX_Matrix *outMatrix)
{
    if (!outMatrix) return;
    *outMatrix = gX_Matrix_Identity();
    if (!effect || !effect->enabled || effect->reducedMotion) return;

    gX_F32 amplitude = ViewEffect_Clamp(
        ViewEffect_Finite(effect->amplitude, 0.0f), 0.0f,
        GX_VIEW_EFFECT_MAX_TRANSLATION);
    gX_F32 angle = ViewEffect_Clamp(
        ViewEffect_Finite(effect->angle, 0.0f), 0.0f,
        GX_VIEW_EFFECT_MAX_ANGLE);
    gX_F32 frequency = ViewEffect_Clamp(
        ViewEffect_Finite(effect->frequency, 0.0f), 0.0f,
        GX_VIEW_EFFECT_MAX_FREQUENCY);
    gX_F32 phase = ViewEffect_Finite(effect->phase, 0.0f) * gX_DEG2RAD;
    gX_F32 timeF = (gX_F32)time;
    if (!isfinite(timeF) || timeF < 0.0f) timeF = 0.0f;
    timeF = ViewEffect_Clamp(timeF, 0.0f, (gX_F32)GX_VIEW_EFFECT_MAX_TIME);
    gX_F32 gain = ViewEffect_Gain(effect, (gX_F64)timeF);
    if (amplitude <= 0.0f && angle <= 0.0f) return;
    if (!(gain > 0.0f) || !isfinite(gain)) return;

    gX_F32 phaseX = phase + ViewEffect_Rand01(effect->seed, 1u) * 2.0f * gX_PI;
    gX_F32 phaseY = phase + ViewEffect_Rand01(effect->seed, 2u) * 2.0f * gX_PI;
    gX_F32 phaseZ = phase + ViewEffect_Rand01(effect->seed, 3u) * 2.0f * gX_PI;
    gX_F32 phasePitch = phase + ViewEffect_Rand01(effect->seed, 4u) * 2.0f * gX_PI;
    gX_F32 phaseYaw = phase + ViewEffect_Rand01(effect->seed, 5u) * 2.0f * gX_PI;
    gX_F32 phaseRoll = phase + ViewEffect_Rand01(effect->seed, 6u) * 2.0f * gX_PI;

    gX_F32 offsetX = amplitude * 1.00f * ViewEffect_Wave(timeF, frequency, phaseX) * gain;
    gX_F32 offsetY = amplitude * 0.70f * ViewEffect_Wave(timeF, frequency, phaseY) * gain;
    gX_F32 offsetZ = amplitude * 0.35f * ViewEffect_Wave(timeF, frequency, phaseZ) * gain;
    gX_F32 anglePitch = angle * 0.75f * ViewEffect_Wave(timeF, frequency, phasePitch) * gain;
    gX_F32 angleYaw = angle * 1.00f * ViewEffect_Wave(timeF, frequency, phaseYaw) * gain;
    gX_F32 angleRoll = angle * 0.50f * ViewEffect_Wave(timeF, frequency, phaseRoll) * gain;

    gX_Matrix rotation = gX_Matrix_RotateZ(angleRoll * gX_DEG2RAD);
    rotation = gX_Matrix_Multiply(rotation,
        gX_Matrix_RotateY(angleYaw * gX_DEG2RAD));
    rotation = gX_Matrix_Multiply(rotation,
        gX_Matrix_RotateX(anglePitch * gX_DEG2RAD));
    gX_Matrix translation = gX_Matrix_Translate(offsetX, offsetY, offsetZ);
    *outMatrix = gX_Matrix_Multiply(translation, rotation);
}

gX_I0 gX_RendererGFX_ViewEffect_ApplyMatrix(const gX_Matrix *matrix,
    const gX_Camera3D *base, gX_Camera3D *outCamera, gX_Matrix *outView)
{
    if (!base || !outCamera || !outView) return;

    gX_Matrix baseView = gX_Matrix_LookAt(base->position, base->target, base->up);
    if (!matrix
        || ((*matrix).m0 == 1.0f && (*matrix).m1 == 0.0f
        && (*matrix).m2 == 0.0f && (*matrix).m3 == 0.0f
        && (*matrix).m4 == 0.0f && (*matrix).m5 == 1.0f
        && (*matrix).m6 == 0.0f && (*matrix).m7 == 0.0f
        && (*matrix).m8 == 0.0f && (*matrix).m9 == 0.0f
        && (*matrix).m10 == 1.0f && (*matrix).m11 == 0.0f
        && (*matrix).m12 == 0.0f && (*matrix).m13 == 0.0f
        && (*matrix).m14 == 0.0f && (*matrix).m15 == 1.0f))
    {
        *outCamera = *base;
        *outView = baseView;
        return;
    }

    gX_Matrix view = gX_Matrix_Multiply(*matrix, baseView);
    gX_F32v3 right = {view.m0, view.m1, view.m2};
    gX_F32v3 up = {view.m4, view.m5, view.m6};
    gX_F32v3 back = {view.m8, view.m9, view.m10};
    gX_F32v3 position = {
        -(right.x * view.m12 + right.y * view.m13 + right.z * view.m14),
        -(up.x * view.m12 + up.y * view.m13 + up.z * view.m14),
        -(back.x * view.m12 + back.y * view.m13 + back.z * view.m14)
    };

    *outCamera = *base;
    outCamera->position = position;
    outCamera->target = (gX_F32v3){
        position.x - back.x, position.y - back.y, position.z - back.z};
    outCamera->up = up;
    *outView = view;
}

static gX_U32 ViewEffect_HashMatrix(gX_U32 hash, const gX_Matrix *matrix)
{
    for (gX_I32 index = 0; index < 16; index++)
    {
        gX_U32 bits = 0;
        memcpy(&bits, &matrix->m0 + index, sizeof(bits));
        hash = (hash ^ bits) * 16777619u;
    }
    return hash;
}

static gX_U32 ViewEffect_HashCamera(gX_U32 hash, const gX_Camera3D *camera3D)
{
    const gX_F32 *values[] = {
        &camera3D->position.x, &camera3D->position.y, &camera3D->position.z,
        &camera3D->target.x, &camera3D->target.y, &camera3D->target.z,
        &camera3D->up.x, &camera3D->up.y, &camera3D->up.z,
        &camera3D->fovy
    };
    for (gX_I32 index = 0; index < 10; index++)
    {
        gX_U32 bits = 0;
        memcpy(&bits, values[index], sizeof(bits));
        hash = (hash ^ bits) * 16777619u;
    }
    hash = (hash ^ (gX_U32)camera3D->projection) * 16777619u;
    return hash;
}

static gX_I0 ViewEffect_Trace(const gX_RendererGFX *gfx,
    const gX_RendererGFX_ViewEffect *effect,
    const gX_Camera3D *gameplay, const gX_Camera3D *render)
{
    const ViewEffectEnv *env = ViewEffect_Env();
    static gX_U64 lastFrame = ~(gX_U64)0;
    if (!env->trace || !gfx || !effect || !gameplay || !render) return;
    if (maindata.frameCount == lastFrame) return;
    lastFrame = maindata.frameCount;
    gX_U32 sunHash = ViewEffect_HashMatrix(2166136261u,
        &gfx->sun.camera.viewProjection);
    gX_U32 csmHash = 2166136261u;
    for (gX_I32 index = 0; index < gfx->csm.cascadeCount && index < 4; index++)
        csmHash = ViewEffect_HashMatrix(csmHash, &gfx->csm.vps[index]);
    gX_U32 gameplayHash = ViewEffect_HashCamera(2166136261u, gameplay);
    gX_U32 renderHash = ViewEffect_HashCamera(2166136261u, render);
    gX_TraceLog_GFX(gX_LOG_NOTICE,
        "VIEW_EFFECT frame=%llu active=%d amp=%.6f angle=%.6f freq=%.6f "
        "seed=%u time=%.6f matrix=[%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,"
        "%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f,%.9f] "
        "gameplay=(%.6f,%.6f,%.6f/%.6f,%.6f,%.6f) "
        "render=(%.6f,%.6f,%.6f/%.6f,%.6f,%.6f) "
        "sun=%08x csm=%08x gameplayHash=%08x renderHash=%08x",
        (unsigned long long)maindata.frameCount, (gX_I32)effect->active,
        (double)effect->amplitude, (double)effect->angle,
        (double)effect->frequency, (unsigned)effect->seed,
        (double)effect->time,
        (double)effect->matrix.m0, (double)effect->matrix.m1,
        (double)effect->matrix.m2, (double)effect->matrix.m3,
        (double)effect->matrix.m4, (double)effect->matrix.m5,
        (double)effect->matrix.m6, (double)effect->matrix.m7,
        (double)effect->matrix.m8, (double)effect->matrix.m9,
        (double)effect->matrix.m10, (double)effect->matrix.m11,
        (double)effect->matrix.m12, (double)effect->matrix.m13,
        (double)effect->matrix.m14, (double)effect->matrix.m15,
        (double)gameplay->position.x, (double)gameplay->position.y,
        (double)gameplay->position.z, (double)gameplay->target.x,
        (double)gameplay->target.y, (double)gameplay->target.z,
        (double)render->position.x, (double)render->position.y,
        (double)render->position.z, (double)render->target.x,
        (double)render->target.y, (double)render->target.z,
        (unsigned)sunHash, (unsigned)csmHash,
        (unsigned)gameplayHash, (unsigned)renderHash);
}

gX_I0 gX_RendererGFX_ViewEffect_Refresh(gX_RendererGFX *gfx)
{
    if (!gfx) return;

    gX_RendererGFX_ViewEffect *effect = &gfx->viewEffect;
    gX_RendererGFX_ViewEffect resolved;
    ViewEffect_Resolve(effect, &resolved);
    gX_F64 time = ViewEffect_EnvTime(effect->time);
    gX_Matrix matrix = effect->matrix;
    if (effect->matrixFrame != maindata.frameCount)
    {
        gX_RendererGFX_ViewEffect_Evaluate(&resolved, time, &matrix);
        effect->matrix = matrix;
        effect->matrixFrame = maindata.frameCount;
    }
    effect->reducedMotion = resolved.reducedMotion;
    effect->matrix = matrix;
    effect->active = resolved.enabled && !resolved.reducedMotion
        && (resolved.amplitude > 0.0f || resolved.angle > 0.0f)
        && ViewEffect_Gain(&resolved, time) > 0.0f;
    resolved.matrix = matrix;
    resolved.active = effect->active;
    gX_RendererGFX_ViewEffect_ApplyMatrix(&effect->matrix, &camera.camera3D,
        &camera.render3D, &camera.renderView);
    ViewEffect_Trace(gfx, &resolved, &camera.camera3D, &camera.render3D);
}

gX_I0 gX_RendererGFX_ViewEffect_Update(gX_RendererGFX *gfx, gX_F64 deltaTime)
{
    if (!gfx) return;

    gX_RendererGFX_ViewEffect *effect = &gfx->viewEffect;
    gX_RendererGFX_ViewEffect resolved;
    ViewEffect_Resolve(effect, &resolved);
    if (!resolved.enabled)
    {
        effect->time = 0.0;
    }
    else
    {
        gX_F64 dt = deltaTime;
        if (!isfinite(dt) || dt < 0.0) dt = 0.0;
        if (dt > GX_VIEW_EFFECT_MAX_DT) dt = GX_VIEW_EFFECT_MAX_DT;
        effect->time += dt;
        if (effect->time > GX_VIEW_EFFECT_MAX_TIME)
            effect->time = GX_VIEW_EFFECT_MAX_TIME;
    }
    gX_RendererGFX_ViewEffect_Refresh(gfx);
}
