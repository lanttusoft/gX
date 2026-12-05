/* SPDX-License-Identifier: GPL-3.0-or-later
 * Copyright (c) 2026 lanttu, opencode
 * This file is part of gX. See LICENSE.
 */

/* //ai: GX-I188 — native boundary probe for degenerate calculus strides and
 * the FFT exponent cap. The guard must return before invoking user callbacks. */

#include "gxmath/calculus.h"
#include "gxmath/fourier.h"
#include "gxmath/scalar.h"

#include <float.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>

static int calls = 0;

static gX_F32 scalar(gX_F32 x) {
    calls++;
    return x * x;
}

static gX_F32 two(gX_F32 x, gX_F32 y) {
    calls++;
    return x + y;
}

static gX_F32 three(gX_F32 x, gX_F32 y, gX_F32 z) {
    calls++;
    return x + y + z;
}

static gX_F32 four(gX_F32 x, gX_F32 y, gX_F32 z, gX_F32 w) {
    calls++;
    return x + y + z + w;
}

static gX_F32v3 field(gX_F32 x, gX_F32 y, gX_F32 z) {
    calls++;
    return (gX_F32v3){x, y, z};
}

static int fail(const char *what) {
    fprintf(stderr, "MATH_BOUNDARY_PROBE FAIL %s\n", what);
    return 1;
}

int main(void) {
    int failed = 0;
    gX_F32 zero = gX_F32_Calculus_Differentiate(scalar, 2.0f, 0.0f);
    gX_F32v2 n2 = gX_F32v2_Calculus_Nabla(two, (gX_F32v2){2.0f, 3.0f}, 0.0f);
    gX_F32v3 n3 = gX_F32v3_Calculus_Nabla(
        three, (gX_F32v3){2.0f, 3.0f, 4.0f}, 0.0f);
    gX_F32v4 n4 = gX_F32v4_Calculus_Nabla(
        four, (gX_F32v4){2.0f, 3.0f, 4.0f, 5.0f}, 0.0f);
    gX_F32 div = gX_F32_Calculus_Diverge(
        field, (gX_F32v3){2.0f, 3.0f, 4.0f}, 0.0f);
    gX_F32v3 curl = gX_F32v3_Calculus_Curl(
        field, (gX_F32v3){2.0f, 3.0f, 4.0f}, 0.0f);

    if (zero != 0.0f) failed |= fail("Differentiate");
    if (n2.x != 0.0f || n2.y != 0.0f) failed |= fail("Nabla2");
    if (n3.x != 0.0f || n3.y != 0.0f || n3.z != 0.0f)
        failed |= fail("Nabla3");
    if (n4.x != 0.0f || n4.y != 0.0f || n4.z != 0.0f || n4.w != 0.0f)
        failed |= fail("Nabla4");
    if (div != 0.0f) failed |= fail("Diverge");
    if (curl.x != 0.0f || curl.y != 0.0f || curl.z != 0.0f)
        failed |= fail("Curl");
    if (calls != 0) failed |= fail("callback invoked for zero stride");

    if (gX_Fourier_Workspace_Create(31) != NULL)
        failed |= fail("FFT exponent 31 was accepted");
    gX_Fourier_Workspace *unit = gX_Fourier_Workspace_Create(0);
    if (!unit || unit->n != 1)
        failed |= fail("FFT unit workspace");
    gX_Fourier_Workspace_Destroy(unit);

    if (gX_I32_Factorial(-1) != 0 || gX_I32_Factorial(13) != 0)
        failed |= fail("I32 factorial range");
    if (gX_I32_Factorial(12) != 479001600)
        failed |= fail("I32 factorial 12");
    if (gX_I64_Factorial(-1) != 0 || gX_I64_Factorial(21) != 0)
        failed |= fail("I64 factorial range");
    if (gX_I64_Factorial(20) != 2432902008176640000LL)
        failed |= fail("I64 factorial 20");
    if (gX_I32_GCD(48, 36) != 12 || gX_I32_GCD(-48, 36) != 12)
        failed |= fail("signed GCD");
    if (gX_I32_GCD(0, 36) != 36 || gX_I32_GCD(0, 0) != 0)
        failed |= fail("zero GCD");
    if (gX_I32_GCD(INT32_MIN, 0) != 0)
        failed |= fail("INT32_MIN GCD");
    if (gX_I32_LCM(4, 6) != 12 || gX_I32_LCM(-4, 6) != 12)
        failed |= fail("signed LCM");
    if (gX_I32_LCM(0, 6) != 0 || gX_I32_LCM(INT32_MAX, 2) != 0)
        failed |= fail("LCM range");
    if (gX_I32_Abs(INT32_MIN) != 0 || gX_I32_Abs(-5) != 5)
        failed |= fail("abs range");
    if (gX_I32_nCr(10, 3) != 120 || gX_I32_nCr(31, 15) != 300540195)
        failed |= fail("nCr representable");
    if (gX_I32_nCr(34, 17) != 0 || gX_I32_nCr(10, 11) != 0
        || gX_I32_nCr(-1, 0) != 0)
        failed |= fail("nCr range");
    if (gX_I32_nPr(10, 3) != 720
        || gX_I32_nPr(12, 12) != 479001600)
        failed |= fail("nPr representable");
    if (gX_I32_nPr(13, 13) != 0 || gX_I32_nPr(10, 11) != 0)
        failed |= fail("nPr range");
    if (gX_F32_Wrap(5.0f, 0.0f, 3.0f) != 2.0f)
        failed |= fail("wrap normal");
    if (gX_F32_Wrap(5.0f, 3.0f, 3.0f) != 3.0f)
        failed |= fail("wrap degenerate");
    if (gX_F32_Wrap(NAN, 0.0f, 3.0f) != 0.0f)
        failed |= fail("wrap non-finite");
    if (gX_F32_Wrap(0.0f, -FLT_MAX, FLT_MAX) != 0.0f)
        failed |= fail("wrap full finite width");
    if (gX_F32_Wrap(-0x1p24f, 1.0f, 2.0f) != 1.0f)
        failed |= fail("wrap rounded endpoint");
    if (gX_F32_Wrap(3.0f, 0.0f, 3.0f) != 0.0f)
        failed |= fail("wrap upper endpoint");
    if (gX_F32_Wrap(0x1p100f, 0.0f, 3.0f) != 1.0f)
        failed |= fail("wrap large phase");
    if (gX_F32_Wrap(0x1p100f, 1.0f, 4.0f) != 1.0f)
        failed |= fail("wrap large phase offset");
    if (gX_F32_Wrap(-1.0f, -0x1p100f, 0.0f) != -1.0f)
        failed |= fail("wrap in-range large bounds");

    if (failed) {
        printf("MATH_BOUNDARY_PROBE FAIL\n");
        return 1;
    }
    printf("MATH_BOUNDARY_PROBE PASS\n");
    return 0;
}
