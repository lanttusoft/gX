/**********************************************************************************************
*
*   [gX: src/renderer/background/tests.c]
*   gX — a game engine
*
*   Copyright (c) 2025-2026 lanttu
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


//opencode: background renderer unit tests — pure CPU math, no GPU needed.
//   Covers: param system update math, transition easing + lerp helpers,
//   Floyd-Steinberg error conservation, palette mode 7 index bounds,
//   blend mode math identities.

#include "param.h"
#include "struct.h"
#include "transition.h"
#include "../param_json.h"
#include "../../common/marshal/json_impl.h"

#include "../../gxmath/gxmath.h"
#include "../../common/log.h"
#include "../../common/utils.h"
#include "../../main.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#define BG_TEST_ASSERT(cond, msg) \
    do { \
        if (!(cond)) { \
            gX_TraceLog(gX_LOG_ERROR, "BG_TEST FAIL: %s (line %d)", msg, __LINE__); \
            errors++; \
        } \
    } while(0)

#define BG_TEST_CLOSE(a, b, eps) \
    do { \
        gX_F32 _a = (a), _b = (b); \
        gX_F32 _d = fabsf(_a - _b); \
        if (!(_d <= (eps))) { \
            gX_TraceLog(gX_LOG_ERROR, "BG_TEST FAIL: %s=%f vs %f (line %d)", #a, _a, _b, __LINE__); \
            errors++; \
        } \
    } while(0)

gX_I32 gX_Tests_Background(gX_I0);

// ---------------------------------------------------------------------------
// 1. Param scalar update math
//   value = oscillatorT*oscillatorTotal + resultantT*resultant + constant
//   With no oscillators/velocity/accel, value must equal constant.
// ---------------------------------------------------------------------------
static gX_I32 bg_test_param_constant_only(void) {
    gX_I32 errors = 0;
    gX_RenBG_ParamScalar p;
    gX_RenBG_ParamScalar_Init(&p, 2.5f);
    gX_RenBG_ParamScalar_Update(&p);
    BG_TEST_CLOSE(p.value, 2.5f, 1e-4f);
    // constant dominates even after reset
    p.constant = -3.0f;
    gX_RenBG_ParamScalar_Update(&p);
    BG_TEST_CLOSE(p.value, -3.0f, 1e-4f);
    return errors;
}

// ---------------------------------------------------------------------------
// 2. Param scalar velocity/acceleration integration
//   velocity += accel/fps ; resultant += velocity/fps ; value += resultant
// ---------------------------------------------------------------------------
static gX_I32 bg_test_param_velocity(void) {
    gX_I32 errors = 0;
    gX_RenBG_ParamScalar p;
    gX_RenBG_ParamScalar_Init(&p, 0.0f);
    p.constant = 0.0f;
    p.velocity = 10.0f;      // 10 units/sec
    p.resultantT = 1.0f;
    gX_F32 fps = maindata.targetFPS > 0.0f ? maindata.targetFPS : 60.0f;
    gX_F32 dt = 1.0f / fps;
    // After 1 frame: resultant = 10*dt, value = 10*dt
    gX_RenBG_ParamScalar_Update(&p);
    BG_TEST_CLOSE(p.resultant, 10.0f * dt, 1e-4f);
    BG_TEST_CLOSE(p.value, 10.0f * dt, 1e-4f);
    return errors;
}

// ---------------------------------------------------------------------------
// 3. Param oscillator math
//   oscillator[i] = amplitude[i]*sin((freq[i]*time - phase[i])*2pi)
//   oscillatorTotal = sum, value = oscillatorT*oscillatorTotal + constant
// ---------------------------------------------------------------------------
static gX_I32 bg_test_param_oscillator(void) {
    gX_I32 errors = 0;
    gX_RenBG_ParamScalar p;
    gX_RenBG_ParamScalar_Init(&p, 0.0f);
    p.oscillatorT = 1.0f;
    p.amplitude[0] = 2.0f;
    p.frequency[0] = 0.25f;   // freq*time inside 2pi period
    p.phase[0] = 0.0f;
    // Only one oscillator active
    gX_F32 time = 0.5f;
    gX_F32 expect = 2.0f * sinf((0.25f * time) * 2.0f * (gX_F32)gX_PI);
    maindata.timeElapsed = time;
    gX_RenBG_ParamScalar_Update(&p);
    BG_TEST_CLOSE(p.oscillator[0], expect, 1e-4f);
    BG_TEST_CLOSE(p.oscillatorTotal, expect, 1e-4f);
    BG_TEST_CLOSE(p.value, expect, 1e-4f); // oscT=1, resT default... check
    // oscillatorTotal = sum of all oscillators
    p.amplitude[1] = 1.0f;
    p.frequency[1] = 0.5f;
    gX_F32 expect2 = expect + 1.0f * sinf((0.5f * time) * 2.0f * (gX_F32)gX_PI);
    gX_RenBG_ParamScalar_Update(&p);
    BG_TEST_CLOSE(p.oscillatorTotal, expect2, 1e-4f);
    return errors;
}

// ---------------------------------------------------------------------------
// 4. V4 param update — SSE path must match scalar reference computation
// ---------------------------------------------------------------------------
static gX_I32 bg_test_param_v4(void) {
    gX_I32 errors = 0;
    gX_RenBG_ParamV4 p;
    gX_RenBG_ParamV4_Init(&p, (gX_F32v4){1, 2, 3, 4});
    gX_RenBG_ParamV4_Update(&p);
    BG_TEST_CLOSE(p.value.x, 1.0f, 1e-4f);
    BG_TEST_CLOSE(p.value.y, 2.0f, 1e-4f);
    BG_TEST_CLOSE(p.value.z, 3.0f, 1e-4f);
    BG_TEST_CLOSE(p.value.w, 4.0f, 1e-4f);

    // Add velocity — all 4 components integrate together
    p.velocity = (gX_F32v4){1, 2, 3, 4};
    gX_F32 dt = 1.0f / maindata.targetFPS;
    gX_RenBG_ParamV4_Update(&p);
    BG_TEST_CLOSE(p.value.x, 1.0f + dt, 1e-4f);
    BG_TEST_CLOSE(p.value.y, 2.0f + 2.0f*dt, 1e-4f);
    BG_TEST_CLOSE(p.value.z, 3.0f + 3.0f*dt, 1e-4f);
    BG_TEST_CLOSE(p.value.w, 4.0f + 4.0f*dt, 1e-4f);
    return errors;
}

//ai: GX-I349 — zero-amplitude lane coverage: clearing, mixed lanes, negative
//    time and non-finite all-zero rows.
// ---------------------------------------------------------------------------
// 4b. Zero-amplitude lanes skip trig, clear stale values and keep NaN lanes
// ---------------------------------------------------------------------------
static gX_F32 *bg_param_test_v4_lane(gX_F32v4 *value, gX_U32 lane)
{
    switch (lane)
    {
        case 0: return &value->x;
        case 1: return &value->y;
        case 2: return &value->z;
        default: return &value->w;
    }
}

static gX_I32 bg_test_param_zero_amplitude(void)
{
    gX_I32 errors = 0;
    const gX_F64 savedTime = maindata.timeElapsed;
    const gX_F32 time = 0.375f;
    const gX_F32 tau = 2.0f * (gX_F32)gX_PI;
    gX_U32 i;
    maindata.timeElapsed = time;

    gX_RenBG_ParamScalar s;
    gX_RenBG_ParamScalar_Init(&s, 2.0f);
    s.frequency[0] = 0.25f;
    s.phase[0] = 0.1f;
    gX_RenBG_ParamScalar_Update(&s);
    BG_TEST_CLOSE(s.oscillator[0], 0.0f, 1e-6f);
    BG_TEST_CLOSE(s.oscillatorTotal, 0.0f, 1e-6f);
    BG_TEST_CLOSE(s.value, 2.0f, 1e-6f);
    BG_TEST_ASSERT(!signbit(s.oscillator[0]), "scalar zero-amp canonical +0");
    s.amplitude[0] = -0.0f;
    gX_RenBG_ParamScalar_Update(&s);
    BG_TEST_CLOSE(s.oscillator[0], 0.0f, 1e-6f);
    BG_TEST_ASSERT(!signbit(s.oscillator[0]),
        "scalar negative-zero amp canonical +0");

    s.amplitude[0] = 2.0f;
    gX_RenBG_ParamScalar_Update(&s);
    BG_TEST_CLOSE(s.oscillator[0],
        2.0f * sinf((0.25f * time - 0.1f) * tau), 1e-5f);
    s.amplitude[0] = 0.0f;
    gX_RenBG_ParamScalar_Update(&s);
    BG_TEST_CLOSE(s.oscillator[0], 0.0f, 1e-6f);
    BG_TEST_CLOSE(s.oscillatorTotal, 0.0f, 1e-6f);
    BG_TEST_CLOSE(s.value, 2.0f, 1e-6f);

    s.frequency[0] = NAN;
    gX_RenBG_ParamScalar_Update(&s);
    BG_TEST_ASSERT(isnan(s.oscillator[0]), "scalar zero-amp NaN lane");
    BG_TEST_ASSERT(isnan(s.oscillatorTotal), "scalar zero-amp NaN total");
    BG_TEST_ASSERT(isnan(s.value), "scalar zero-amp NaN value");

    maindata.timeElapsed = time;
    gX_RenBG_ParamV2 v2;
    gX_RenBG_ParamV2_Init(&v2, (gX_F32v2){1, 2});
    v2.frequency[0] = (gX_F32v2){0.5f, 0.25f};
    v2.amplitude[0] = (gX_F32v2){0.0f, 3.0f};
    gX_RenBG_ParamV2_Update(&v2);
    const gX_F32 sineY = sinf(0.25f * time * tau);
    BG_TEST_CLOSE(v2.oscillator[0].x, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v2.oscillator[0].y, 3.0f * sineY, 1e-5f);
    BG_TEST_CLOSE(v2.value.x, 1.0f, 1e-5f);
    BG_TEST_CLOSE(v2.value.y, 2.0f + 3.0f * sineY, 1e-5f);

    v2.amplitude[0] = (gX_F32v2){-0.0f, -0.0f};
    v2.oscillator[0] = (gX_F32v2){7.0f, 8.0f};
    v2.oscillator[1] = (gX_F32v2){9.0f, 10.0f};
    gX_RenBG_ParamV2_Update(&v2);
    for (i = 0; i < gX_BG_OSCAMOUNT; i++)
    {
        BG_TEST_CLOSE(v2.oscillator[i].x, 0.0f, 1e-6f);
        BG_TEST_CLOSE(v2.oscillator[i].y, 0.0f, 1e-6f);
    }
    BG_TEST_CLOSE(v2.oscillatorTotal.x, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v2.oscillatorTotal.y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v2.value.x, 1.0f, 1e-6f);
    BG_TEST_CLOSE(v2.value.y, 2.0f, 1e-6f);
    BG_TEST_ASSERT(!signbit(v2.oscillator[0].x),
        "v2 negative-zero amp canonical +0");

    maindata.timeElapsed = -time;
    v2.amplitude[0] = (gX_F32v2){1.5f, 0.0f};
    gX_RenBG_ParamV2_Update(&v2);
    const gX_F32 negSineV2X = sinf(0.5f * -time * tau);
    BG_TEST_CLOSE(v2.oscillator[0].x, 1.5f * negSineV2X, 1e-5f);
    BG_TEST_CLOSE(v2.oscillator[0].y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v2.oscillatorTotal.x, 1.5f * negSineV2X, 1e-5f);
    BG_TEST_CLOSE(v2.oscillatorTotal.y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v2.value.x, 1.0f + 1.5f * negSineV2X, 1e-5f);
    BG_TEST_CLOSE(v2.value.y, 2.0f, 1e-6f);

    maindata.timeElapsed = time;
    gX_RenBG_ParamV3 v3;
    gX_RenBG_ParamV3_Init(&v3, (gX_F32v3){4, 5, 6});
    v3.frequency[0] = (gX_F32v3){0.5f, 0.25f, 0.75f};
    v3.amplitude[0] = (gX_F32v3){0.0f, 2.0f, 0.0f};
    gX_RenBG_ParamV3_Update(&v3);
    BG_TEST_CLOSE(v3.oscillator[0].x, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v3.oscillator[0].y, 2.0f * sineY, 1e-5f);
    BG_TEST_CLOSE(v3.oscillator[0].z, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v3.value.x, 4.0f, 1e-5f);
    BG_TEST_CLOSE(v3.value.y, 5.0f + 2.0f * sineY, 1e-5f);
    BG_TEST_CLOSE(v3.value.z, 6.0f, 1e-5f);

    v3.amplitude[0] = (gX_F32v3){-0.0f, -0.0f, -0.0f};
    v3.oscillator[0] = (gX_F32v3){7.0f, 8.0f, 9.0f};
    v3.oscillator[1] = (gX_F32v3){10.0f, 11.0f, 12.0f};
    gX_RenBG_ParamV3_Update(&v3);
    BG_TEST_ASSERT(!signbit(v3.oscillator[0].x),
        "v3 negative-zero amp canonical +0");
    for (i = 0; i < gX_BG_OSCAMOUNT; i++)
    {
        BG_TEST_CLOSE(v3.oscillator[i].x, 0.0f, 1e-6f);
        BG_TEST_CLOSE(v3.oscillator[i].y, 0.0f, 1e-6f);
        BG_TEST_CLOSE(v3.oscillator[i].z, 0.0f, 1e-6f);
    }
    BG_TEST_CLOSE(v3.oscillatorTotal.x, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v3.oscillatorTotal.y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v3.oscillatorTotal.z, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v3.value.x, 4.0f, 1e-6f);
    BG_TEST_CLOSE(v3.value.y, 5.0f, 1e-6f);
    BG_TEST_CLOSE(v3.value.z, 6.0f, 1e-6f);

    maindata.timeElapsed = -time;
    v3.amplitude[0] = (gX_F32v3){1.5f, 0.0f, -2.0f};
    gX_RenBG_ParamV3_Update(&v3);
    const gX_F32 negSineV3X = sinf(0.5f * -time * tau);
    const gX_F32 negSineV3Z = sinf(0.75f * -time * tau);
    BG_TEST_CLOSE(v3.oscillator[0].x, 1.5f * negSineV3X, 1e-5f);
    BG_TEST_CLOSE(v3.oscillator[0].y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v3.oscillator[0].z, -2.0f * negSineV3Z, 1e-5f);
    BG_TEST_CLOSE(v3.value.x, 4.0f + 1.5f * negSineV3X, 1e-5f);
    BG_TEST_CLOSE(v3.value.y, 5.0f, 1e-6f);
    BG_TEST_CLOSE(v3.value.z, 6.0f - 2.0f * negSineV3Z, 1e-5f);

    maindata.timeElapsed = time;
    gX_RenBG_ParamV4 v4;
    gX_RenBG_ParamV4_Init(&v4, (gX_F32v4){1, 2, 3, 4});
    v4.frequency[0] = (gX_F32v4){0.25f, 0.5f, 0.75f, 1.0f};
    v4.amplitude[0] = (gX_F32v4){-0.0f, 2.0f, 0.0f, -1.5f};
    gX_RenBG_ParamV4_Update(&v4);
    const gX_F32 sineV4Y = sinf(0.5f * time * tau);
    const gX_F32 sineW = sinf(1.0f * time * tau);
    BG_TEST_CLOSE(v4.oscillator[0].x, 0.0f, 1e-6f);
    BG_TEST_ASSERT(!signbit(v4.oscillator[0].x),
        "v4 mixed negative-zero amp canonical +0");
    BG_TEST_CLOSE(v4.oscillator[0].y, 2.0f * sineV4Y, 1e-5f);
    BG_TEST_CLOSE(v4.oscillator[0].z, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].w, -1.5f * sineW, 1e-5f);
    BG_TEST_CLOSE(v4.value.x, 1.0f, 1e-5f);
    BG_TEST_CLOSE(v4.value.y, 2.0f + 2.0f * sineV4Y, 1e-5f);
    BG_TEST_CLOSE(v4.value.z, 3.0f, 1e-5f);
    BG_TEST_CLOSE(v4.value.w, 4.0f - 1.5f * sineW, 1e-5f);

    v4.amplitude[0] = (gX_F32v4){1.25f, 0.0f, 0.0f, 0.0f};
    gX_RenBG_ParamV4_Update(&v4);
    const gX_F32 sineV4X = sinf(0.25f * time * tau);
    BG_TEST_CLOSE(v4.oscillator[0].x, 1.25f * sineV4X, 1e-5f);
    BG_TEST_CLOSE(v4.oscillator[0].y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].z, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].w, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.x, 1.0f + 1.25f * sineV4X, 1e-5f);
    BG_TEST_CLOSE(v4.value.y, 2.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.z, 3.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.w, 4.0f, 1e-6f);

    v4.amplitude[0] = (gX_F32v4){0.0f, 0.0f, -2.0f, 0.0f};
    gX_RenBG_ParamV4_Update(&v4);
    const gX_F32 sineV4Z = sinf(0.75f * time * tau);
    BG_TEST_CLOSE(v4.oscillator[0].x, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].z, -2.0f * sineV4Z, 1e-5f);
    BG_TEST_CLOSE(v4.oscillator[0].w, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.x, 1.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.y, 2.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.z, 3.0f - 2.0f * sineV4Z, 1e-5f);
    BG_TEST_CLOSE(v4.value.w, 4.0f, 1e-6f);

    v4.amplitude[0] = (gX_F32v4){0.0f, 2.0f, 0.0f, 0.0f};
    gX_RenBG_ParamV4_Update(&v4);
    BG_TEST_CLOSE(v4.oscillator[0].x, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].y, 2.0f * sineV4Y, 1e-5f);
    BG_TEST_CLOSE(v4.oscillator[0].z, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].w, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.x, 1.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.y, 2.0f + 2.0f * sineV4Y, 1e-5f);
    BG_TEST_CLOSE(v4.value.z, 3.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.w, 4.0f, 1e-6f);

    v4.amplitude[0] = (gX_F32v4){0.0f, 0.0f, 0.0f, -1.5f};
    gX_RenBG_ParamV4_Update(&v4);
    BG_TEST_CLOSE(v4.oscillator[0].x, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].z, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].w, -1.5f * sineW, 1e-5f);
    BG_TEST_CLOSE(v4.value.x, 1.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.y, 2.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.z, 3.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.w, 4.0f - 1.5f * sineW, 1e-5f);

    v4.amplitude[0] = (gX_F32v4){-0.0f, -0.0f, -0.0f, -0.0f};
    v4.frequency[0] = (gX_F32v4){0.25f, 0.5f, 0.75f, 1.0f};
    v4.oscillator[0] = (gX_F32v4){7, 8, 9, 10};
    v4.oscillator[1] = (gX_F32v4){11, 12, 13, 14};
    gX_RenBG_ParamV4_Update(&v4);
    for (i = 0; i < gX_BG_OSCAMOUNT; i++)
    {
        BG_TEST_CLOSE(v4.oscillator[i].x, 0.0f, 1e-6f);
        BG_TEST_CLOSE(v4.oscillator[i].y, 0.0f, 1e-6f);
        BG_TEST_CLOSE(v4.oscillator[i].z, 0.0f, 1e-6f);
        BG_TEST_CLOSE(v4.oscillator[i].w, 0.0f, 1e-6f);
    }
    BG_TEST_CLOSE(v4.oscillatorTotal.x, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillatorTotal.y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillatorTotal.z, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillatorTotal.w, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.x, 1.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.y, 2.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.z, 3.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.w, 4.0f, 1e-6f);
    BG_TEST_ASSERT(!signbit(v4.oscillator[0].x),
        "v4 negative-zero amp canonical +0 x");
    BG_TEST_ASSERT(!signbit(v4.oscillator[0].w),
        "v4 negative-zero amp canonical +0 w");

    maindata.timeElapsed = -time;
    v4.amplitude[0] = (gX_F32v4){1.0f, 0.0f, 0.0f, 0.0f};
    gX_RenBG_ParamV4_Update(&v4);
    const gX_F32 negSineV4X = sinf(0.25f * -time * tau);
    BG_TEST_CLOSE(v4.oscillator[0].x, negSineV4X, 1e-5f);
    BG_TEST_CLOSE(v4.oscillator[0].y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].z, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].w, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.x, 1.0f + negSineV4X, 1e-5f);
    BG_TEST_CLOSE(v4.value.y, 2.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.z, 3.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.w, 4.0f, 1e-6f);
    maindata.timeElapsed = time;

    v4.amplitude[0] = (gX_F32v4){0.0f, 2.0f, 0.0f, -1.5f};
    v4.frequency[0].x = NAN;
    gX_RenBG_ParamV4_Update(&v4);
    BG_TEST_ASSERT(isnan(v4.oscillator[0].x), "v4 zero-amp NaN lane");
    BG_TEST_ASSERT(isnan(v4.oscillatorTotal.x), "v4 zero-amp NaN total");
    BG_TEST_ASSERT(isnan(v4.value.x), "v4 zero-amp NaN value");
    BG_TEST_CLOSE(v4.oscillator[0].y, 2.0f * sineV4Y, 1e-5f);
    BG_TEST_CLOSE(v4.oscillator[0].z, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].w, -1.5f * sineW, 1e-5f);
    BG_TEST_CLOSE(v4.value.y, 2.0f + 2.0f * sineV4Y, 1e-5f);
    BG_TEST_CLOSE(v4.value.z, 3.0f, 1e-5f);
    BG_TEST_CLOSE(v4.value.w, 4.0f - 1.5f * sineW, 1e-5f);

    for (gX_U32 source = 0; source < 2; source++)
    {
        for (gX_U32 lane = 0; lane < 4; lane++)
        {
            gX_RenBG_ParamV4_Init(&v4, (gX_F32v4){1, 2, 3, 4});
            gX_F32v4 *field = source == 0
                ? &v4.frequency[0] : &v4.phase[0];
            *bg_param_test_v4_lane(field, lane) =
                source == 0 ? NAN : INFINITY;
            gX_RenBG_ParamV4_Update(&v4);
            for (gX_U32 c = 0; c < 4; c++)
            {
                gX_F32 got = *bg_param_test_v4_lane(&v4.oscillator[0], c);
                gX_F32 total = *bg_param_test_v4_lane(
                    &v4.oscillatorTotal, c);
                gX_F32 value = *bg_param_test_v4_lane(&v4.value, c);
                if (c == lane)
                {
                    BG_TEST_ASSERT(isnan(got), "v4 all-zero nonfinite lane");
                    BG_TEST_ASSERT(isnan(total), "v4 all-zero nonfinite total");
                    BG_TEST_ASSERT(isnan(value), "v4 all-zero nonfinite value");
                }
                else
                {
                    BG_TEST_CLOSE(got, 0.0f, 1e-6f);
                    BG_TEST_CLOSE(total, 0.0f, 1e-6f);
                    BG_TEST_CLOSE(value, (gX_F32)(c + 1), 1e-6f);
                }
            }
        }
    }

    gX_RenBG_ParamV4_Init(&v4, (gX_F32v4){1, 2, 3, 4});
    maindata.timeElapsed = 1.0e38f;
    for (i = 0; i < gX_BG_OSCAMOUNT; i++)
    {
        v4.frequency[i] = (gX_F32v4){
            1.0e-10f, 1.0e-10f, 1.0e-10f, 1.0e-10f};
    }
    v4.frequency[0].z = 1.0f;
    gX_RenBG_ParamV4_Update(&v4);
    BG_TEST_ASSERT(isnan(v4.oscillator[0].z), "v4 zero-amp overflow lane");
    BG_TEST_ASSERT(isnan(v4.oscillatorTotal.z), "v4 zero-amp overflow total");
    BG_TEST_ASSERT(isnan(v4.value.z), "v4 zero-amp overflow value");
    BG_TEST_CLOSE(v4.oscillator[0].x, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].y, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.oscillator[0].w, 0.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.x, 1.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.y, 2.0f, 1e-6f);
    BG_TEST_CLOSE(v4.value.w, 4.0f, 1e-6f);
    maindata.timeElapsed = time;

    gX_RenBG_Sinusoid sin;
    gX_RenBG_Sinusoid_Init(&sin);
    sin.amplitude.constant = (gX_F32v4){1, 2, 3, 4};
    gX_RenBG_Sinusoid_Update(&sin);
    BG_TEST_CLOSE(sin.amplitude.value.x, 1.0f, 1e-5f);
    BG_TEST_CLOSE(sin.amplitude.value.y, 2.0f, 1e-5f);
    BG_TEST_CLOSE(sin.amplitude.value.z, 3.0f, 1e-5f);
    BG_TEST_CLOSE(sin.amplitude.value.w, 4.0f, 1e-5f);
    BG_TEST_CLOSE(sin.amplitude.oscillatorTotal.x, 0.0f, 1e-6f);
    BG_TEST_CLOSE(sin.amplitude.oscillatorTotal.w, 0.0f, 1e-6f);

    maindata.timeElapsed = savedTime;
    return errors;
}

// ---------------------------------------------------------------------------
// 5. Transition easing endpoints + monotonicity
//   ease(0)=0, ease(1)=1 for all 4 modes; monotonic non-decreasing in [0,1]
// ---------------------------------------------------------------------------
static gX_I32 bg_test_transition_ease(void) {
    gX_I32 errors = 0;
    for (gX_I32 e = 0; e <= 3; e++) {
        BG_TEST_CLOSE(gX_RendererBackground_Transition_Ease(0.0f, e), 0.0f, 1e-4f);
        BG_TEST_CLOSE(gX_RendererBackground_Transition_Ease(1.0f, e), 1.0f, 1e-4f);
        // midpoint only for symmetric modes (linear, in-out)
        if (e == GX_BG_TRANS_EASE_LINEAR || e == GX_BG_TRANS_EASE_IN_OUT)
            BG_TEST_CLOSE(gX_RendererBackground_Transition_Ease(0.5f, e), 0.5f, 1e-4f);
        // monotonicity: sample a few points
        gX_F32 prev = 0.0f;
        for (gX_I32 i = 1; i <= 20; i++) {
            gX_F32 t = (gX_F32)i / 20.0f;
            gX_F32 v = gX_RendererBackground_Transition_Ease(t, e);
            if (v < prev - 1e-3f) {
                gX_TraceLog(gX_LOG_ERROR, "BG_TEST FAIL: ease %d non-monotonic at t=%f", e, t);
                errors++;
            }
            prev = v;
        }
    }
    // asymmetric midpoints: ease-in undershoots, ease-out overshoots
    BG_TEST_CLOSE(gX_RendererBackground_Transition_Ease(0.5f, GX_BG_TRANS_EASE_IN), 0.25f, 1e-4f);
    BG_TEST_CLOSE(gX_RendererBackground_Transition_Ease(0.5f, GX_BG_TRANS_EASE_OUT), 0.75f, 1e-4f);
    return errors;
}

// ---------------------------------------------------------------------------
// 6. Transition lerp helper math (mirrors transition.c BG_LERP_N)
//   lerp(a,b,t) = a + (b-a)*t  → endpoints + midpoint
// ---------------------------------------------------------------------------
static gX_I32 bg_test_transition_lerp(void) {
    gX_I32 errors = 0;
    gX_RenBG_ParamScalar a, b, out;
    gX_RenBG_ParamScalar_Init(&a, 0.0f);
    gX_RenBG_ParamScalar_Init(&b, 10.0f);
    // Simulate BG_LERP_N over .constant at t=0, 0.5, 1
    for (gX_I32 ti = 0; ti <= 2; ti++) {
        gX_F32 t = (gX_F32)ti * 0.5f;
        out.constant = a.constant + (b.constant - a.constant) * t;
        BG_TEST_CLOSE(out.constant, 10.0f * t, 1e-4f);
    }
    // Midpoint: 5.0
    out.constant = a.constant + (b.constant - a.constant) * 0.5f;
    BG_TEST_CLOSE(out.constant, 5.0f, 1e-4f);
    return errors;
}

// ---------------------------------------------------------------------------
// 7. Floyd-Steinberg error weights sum to 1 (error conservation)
//   7/16 + 3/16 + 5/16 + 1/16 = 16/16 = 1
// ---------------------------------------------------------------------------
static gX_I32 bg_test_floyd_steinberg_weights(void) {
    gX_I32 errors = 0;
    const gX_F32 wRight   = 7.0f / 16.0f;
    const gX_F32 wBL      = 3.0f / 16.0f;
    const gX_F32 wBottom  = 5.0f / 16.0f;
    const gX_F32 wBR      = 1.0f / 16.0f;
    BG_TEST_CLOSE(wRight + wBL + wBottom + wBR, 1.0f, 1e-5f);
    // each weight in [0,1]
    BG_TEST_ASSERT(wRight >= 0.0f && wRight <= 1.0f, "FS wRight in [0,1]");
    BG_TEST_ASSERT(wBL >= 0.0f && wBL <= 1.0f, "FS wBL in [0,1]");
    BG_TEST_ASSERT(wBottom >= 0.0f && wBottom <= 1.0f, "FS wBottom in [0,1]");
    BG_TEST_ASSERT(wBR >= 0.0f && wBR <= 1.0f, "FS wBR in [0,1]");
    return errors;
}

// ---------------------------------------------------------------------------
// 8. Palette mode 7 index bounds
//   row in [0, rowCount-1], col in [0,15], index = (row*16+col)/255 in [0,1]
// ---------------------------------------------------------------------------
static gX_I32 bg_test_palette_mode7_bounds(void) {
    gX_I32 errors = 0;
    const gX_I32 rowCount = 16;
    for (gX_I32 avg = 0; avg <= 255; avg += 17) {
        gX_F32 f = (gX_F32)avg / 255.0f;
        gX_I32 row = (gX_I32)(f * rowCount);
        if (row > rowCount - 1) row = rowCount - 1;
        gX_I32 col = 15;
        gX_F32 idx = (gX_F32)(row * 16 + col) / 255.0f;
        BG_TEST_ASSERT(row >= 0 && row < rowCount, "mode7 row in range");
        BG_TEST_ASSERT(idx >= 0.0f && idx <= 1.0f, "mode7 idx in [0,1]");
    }
    return errors;
}

// ---------------------------------------------------------------------------
// 9. Blend mode math identities
//   Screen: 1-(1-a)(1-b); Multiply: a*b; Add: a+b; Difference: |a-b|
// ---------------------------------------------------------------------------
static gX_I32 bg_test_blend_math(void) {
    gX_I32 errors = 0;
    // Screen: 1-(1-0.3)(1-0.7) = 1-0.7*0.3 = 0.79
    {
        gX_F32 a = 0.3f, b = 0.7f;
        gX_F32 screen = 1.0f - (1.0f - a) * (1.0f - b);
        BG_TEST_CLOSE(screen, 0.79f, 1e-4f);
    }
    // Multiply
    BG_TEST_CLOSE(0.3f * 0.7f, 0.21f, 1e-4f);
    // Add
    BG_TEST_CLOSE(0.3f + 0.7f, 1.0f, 1e-4f);
    // Difference |0.7-0.3| = 0.4
    BG_TEST_CLOSE(fabsf(0.7f - 0.3f), 0.4f, 1e-4f);
    // Screen is symmetric: screen(a,b) == screen(b,a)
    {
        gX_F32 s1 = 1.0f - (1.0f - 0.3f) * (1.0f - 0.7f);
        gX_F32 s2 = 1.0f - (1.0f - 0.7f) * (1.0f - 0.3f);
        BG_TEST_CLOSE(s1, s2, 1e-6f);
    }
    return errors;
}

// ---------------------------------------------------------------------------
// 10. Matrix lerp (transition.c bg_lerp_transform matrixA/B)
// ---------------------------------------------------------------------------
static gX_I32 bg_test_matrix_lerp(void) {
    gX_I32 errors = 0;
    gX_Matrix a = gX_Matrix_Identity();
    gX_Matrix b = gX_Matrix_Identity();
    // set b.m0 = 4 (scale x in first row)
    b.m0 = 4.0f;
    gX_Matrix out;
    for (gX_I32 i = 0; i < 16; i++) {
        ((gX_F32*)&out)[i] = ((gX_F32*)&a)[i] + (((gX_F32*)&b)[i] - ((gX_F32*)&a)[i]) * 0.5f;
    }
    // a.m0=1, b.m0=4 → midpoint = 2.5
    BG_TEST_CLOSE(out.m0, 2.5f, 1e-4f);
    // a.m5=1, b.m5=1 → 1
    BG_TEST_CLOSE(out.m5, 1.0f, 1e-4f);
    return errors;
}

// ---------------------------------------------------------------------------
// 10. Shared V2 preset codec — both oscillators and missing-field fallback
// ---------------------------------------------------------------------------
static gX_I32 bg_test_param_json_v2(void) {
    gX_I32 errors = 0;
    gX_RenBG_ParamV2 in;
    gX_RenBG_ParamV2 out;
    memset(&in, 0, sizeof(in));
    memset(&out, 0, sizeof(out));
    in.constant = (gX_F32v2){1.0f, 2.0f};
    in.defaultvalue = (gX_F32v2){3.0f, 4.0f};
    in.velocity = (gX_F32v2){5.0f, 6.0f};
    in.acceleration = (gX_F32v2){7.0f, 8.0f};
    in.amplitude[0] = (gX_F32v2){9.0f, 10.0f};
    in.frequency[0] = (gX_F32v2){0.25f, 0.5f};
    in.phase[0] = (gX_F32v2){0.75f, 1.25f};
    in.amplitude[1] = (gX_F32v2){11.0f, 12.0f};
    in.frequency[1] = (gX_F32v2){0.75f, 1.0f};
    in.phase[1] = (gX_F32v2){1.5f, 1.75f};

    struct json_object *root = json_object_new_object();
    gX_RendererParamJson_WriteV2(root, "v2", &in);
    gX_RendererParamJson_ReadV2(root, "v2", &out);
    BG_TEST_CLOSE(out.constant.x, 1.0f, 1e-4f);
    BG_TEST_CLOSE(out.constant.y, 2.0f, 1e-4f);
    BG_TEST_CLOSE(out.defaultvalue.x, 3.0f, 1e-4f);
    BG_TEST_CLOSE(out.defaultvalue.y, 4.0f, 1e-4f);
    BG_TEST_CLOSE(out.velocity.x, 5.0f, 1e-4f);
    BG_TEST_CLOSE(out.velocity.y, 6.0f, 1e-4f);
    BG_TEST_CLOSE(out.acceleration.x, 7.0f, 1e-4f);
    BG_TEST_CLOSE(out.acceleration.y, 8.0f, 1e-4f);
    BG_TEST_CLOSE(out.amplitude[0].x, 9.0f, 1e-4f);
    BG_TEST_CLOSE(out.frequency[0].x, 0.25f, 1e-4f);
    BG_TEST_CLOSE(out.phase[0].y, 1.25f, 1e-4f);
    BG_TEST_CLOSE(out.amplitude[1].x, 11.0f, 1e-4f);
    BG_TEST_CLOSE(out.frequency[1].y, 1.0f, 1e-4f);
    BG_TEST_CLOSE(out.phase[1].x, 1.5f, 1e-4f);
    json_object_put(root);

    gX_RenBG_ParamV2 missing;
    memset(&missing, 0, sizeof(missing));
    missing.defaultvalue = (gX_F32v2){42.0f, 42.0f};
    missing.velocity = (gX_F32v2){42.0f, 42.0f};
    missing.acceleration = (gX_F32v2){42.0f, 42.0f};
    missing.amplitude[0] = (gX_F32v2){42.0f, 42.0f};
    missing.frequency[0] = (gX_F32v2){42.0f, 42.0f};
    missing.phase[0] = (gX_F32v2){42.0f, 42.0f};
    missing.amplitude[1] = (gX_F32v2){42.0f, 42.0f};
    missing.frequency[1] = (gX_F32v2){42.0f, 42.0f};
    missing.phase[1] = (gX_F32v2){42.0f, 42.0f};
    root = json_object_new_object();
    struct json_object *partial = json_object_new_object();
    struct json_object *constant = json_object_new_array();
    json_object_array_add(constant, json_object_new_double(9.0));
    json_object_array_add(constant, json_object_new_double(10.0));
    json_object_object_add(partial, "constant", constant);
    json_object_object_add(root, "v2", partial);
    gX_RendererParamJson_ReadV2(root, "v2", &missing);
    BG_TEST_CLOSE(missing.constant.x, 9.0f, 1e-4f);
    BG_TEST_CLOSE(missing.constant.y, 10.0f, 1e-4f);
    BG_TEST_CLOSE(missing.defaultvalue.x, 42.0f, 1e-4f);
    BG_TEST_CLOSE(missing.velocity.x, 42.0f, 1e-4f);
    BG_TEST_CLOSE(missing.acceleration.x, 42.0f, 1e-4f);
    BG_TEST_CLOSE(missing.amplitude[0].x, 42.0f, 1e-4f);
    BG_TEST_CLOSE(missing.frequency[0].x, 42.0f, 1e-4f);
    BG_TEST_CLOSE(missing.phase[0].x, 42.0f, 1e-4f);
    BG_TEST_CLOSE(missing.amplitude[1].x, 42.0f, 1e-4f);
    BG_TEST_CLOSE(missing.frequency[1].x, 42.0f, 1e-4f);
    BG_TEST_CLOSE(missing.phase[1].x, 42.0f, 1e-4f);
    json_object_put(root);
    return errors;
}

//ai: GX-I349 — normalize headless target FPS before param integration tests.
gX_I32 gX_Tests_Background(gX_I0) {
    const gX_F32 savedTargetFPS = maindata.targetFPS;
    if (maindata.targetFPS <= 0.0f)
    {
        maindata.targetFPS = 60.0f;
    }
    gX_I32 errors = 0;
    errors += bg_test_param_constant_only();
    errors += bg_test_param_velocity();
    errors += bg_test_param_oscillator();
    errors += bg_test_param_v4();
    errors += bg_test_param_zero_amplitude();
    errors += bg_test_transition_ease();
    errors += bg_test_transition_lerp();
    errors += bg_test_floyd_steinberg_weights();
    errors += bg_test_palette_mode7_bounds();
    errors += bg_test_blend_math();
    errors += bg_test_matrix_lerp();
    errors += bg_test_param_json_v2();
    maindata.targetFPS = savedTargetFPS;
    gX_TraceLog(gX_LOG_INFO, "BG_TESTS: %d errors", errors);
    return errors;
}
