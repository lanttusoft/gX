/* SPDX-License-Identifier: GPL-3.0-or-later
 * Copyright (c) 2026 lanttu, opencode
 * This file is part of gX. See LICENSE.
 */

/* //ai: GX-I188 — native boundary probe for degenerate calculus strides and
 * the FFT exponent cap. The guard must return before invoking user callbacks. */

#include "gxmath/calculus.h"
#include "gxmath/fourier.h"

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

    if (failed) {
        printf("MATH_BOUNDARY_PROBE FAIL\n");
        return 1;
    }
    printf("MATH_BOUNDARY_PROBE PASS\n");
    return 0;
}
