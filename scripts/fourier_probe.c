/* SPDX-License-Identifier: GPL-3.0-or-later
 * Copyright (c) 2025-2026 lanttu, opencode
 * This file is part of gX. See LICENSE.
 */

/* //ai: GX-I115 M1 — native FFT twiddle probe. It is compiled twice by
 * test_fourier_fallback_native.py: the normal CMPLXF path and the forced
 * fallback used by older MinGW complex headers. A real-only or zero-imaginary
 * root table fails the shifted complex impulse and the signed sine bin. */

#include "gxmath/fourier.h"

#include <complex.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

static const double kPi = 3.14159265358979323846;

static int check_length(gX_U32 log2n) {
    if (log2n >= 32) return 1;
    gX_Fourier_Workspace *ws = gX_Fourier_Workspace_Create(log2n);
    if (!ws) return 1;
    gX_U32 requested = 1u << log2n;
    gX_U32 n = ws->n;
    if (n != requested) {
        fprintf(stderr, "FOURIER_PROBE FAIL length requested=%u got=%u\n",
            requested, n);
        gX_Fourier_Workspace_Destroy(ws);
        return 1;
    }
    gX_F32_complex *data = calloc(n, sizeof(*data));
    if (!data) {
        gX_Fourier_Workspace_Destroy(ws);
        return 1;
    }

    double complex source = n > 1 ? (0.75 - 0.5 * I) : (0.25 + 0.125 * I);
    for (gX_U32 i = 0; i < n; i++) data[i] = 0.0f;
    data[n > 1 ? 1 : 0] = (gX_F32_complex)source;
    gX_Fourier_FFT(ws, data);

    int failed = 0;
    for (gX_U32 k = 0; k < n; k++) {
        double phase = -2.0 * kPi * (double)k / (double)n;
        double complex expected = source * (cos(phase) + I * sin(phase));
        double complex actual = data[k];
        double error = cabs(actual - expected);
        if (!isfinite(creal(actual)) || !isfinite(cimag(actual))) {
            fprintf(stderr,
                "FOURIER_PROBE FAIL non-finite impulse n=%u k=%u\n", n, k);
            failed = 1;
        } else if (error > 1e-4 * (1.0 + cabs(expected))) {
            fprintf(stderr,
                "FOURIER_PROBE FAIL impulse n=%u k=%u error=%.8g\n",
                n, k, error);
            failed = 1;
        }
    }

    if (n >= 4) {
        for (gX_U32 i = 0; i < n; i++)
            data[i] = (gX_F32_complex)sin(2.0 * kPi * (double)i / (double)n);
        gX_Fourier_FFT(ws, data);
        double binOne = cimag(data[1]);
        double binLast = cimag(data[n - 1]);
        if (!isfinite(creal(data[1])) || !isfinite(cimag(data[1]))
            || !isfinite(creal(data[n - 1]))
            || !isfinite(cimag(data[n - 1]))) {
            fprintf(stderr, "FOURIER_PROBE FAIL non-finite sine n=%u\n", n);
            failed = 1;
        } else if (fabs(creal(data[1])) > 1e-4
            || fabs(creal(data[n - 1])) > 1e-4
            || binOne > -0.49 * (double)n
            || binLast < 0.49 * (double)n) {
            fprintf(stderr,
                "FOURIER_PROBE FAIL sine n=%u bin1=(%.8g,%.8g) "
                "binLast=(%.8g,%.8g)\n", n, creal(data[1]),
                cimag(data[1]), creal(data[n - 1]), cimag(data[n - 1]));
            failed = 1;
        }
    }

    free(data);
    gX_Fourier_Workspace_Destroy(ws);
    return failed;
}

int main(void) {
    int failed = 0;
    for (gX_U32 log2n = 0; log2n <= 5; log2n++)
        failed |= check_length(log2n);
    if (failed) {
        printf("FOURIER_PROBE FAIL\n");
        return 1;
    }
    printf("FOURIER_PROBE PASS\n");
    return 0;
}
