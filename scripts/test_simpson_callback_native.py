#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — execute Simpson's callback binding and sample order against the
#    production quadrature, not just its returned integral.
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROGRAM = r"""
#include "gxmath/calculus.h"

#include <math.h>
#include <stdio.h>

static gX_F32 calls[32];
static int callCount = 0;

static gX_F32 record(gX_F32 x) {
    calls[callCount++] = x;
    return x * x;
}

static int same(gX_F32 a, gX_F32 b) {
    return fabsf(a - b) <= 1e-6f;
}

static int check(gX_U32 steps, gX_F32 a, gX_F32 b) {
    callCount = 0;
    gX_F32 value = gX_F32_Calculus_Simpson(record, steps, a, b);
    if (steps == 0) return callCount == 0 && value == 0.0f;
    if (steps == 1) {
        return callCount == 2
            && ((same(calls[0], a) && same(calls[1], b))
                || (same(calls[0], b) && same(calls[1], a)))
            && fabsf(value - (b - a) * 0.5f * (a * a + b * b)) <= 1e-5f;
    }
    gX_F32 h = (b - a) / (gX_F32)steps;
    if (callCount != (int)steps + 1) return 0;
    if (!((same(calls[0], a) && same(calls[1], b))
        || (same(calls[0], b) && same(calls[1], a)))) return 0;
    for (gX_U32 i = 1; i < steps; i++) {
        if (!same(calls[i + 1], a + (gX_F32)i * h)) return 0;
    }
    return 1;
}

int main(void) {
    int ok = check(0, 0.0f, 1.0f)
        && check(1, -1.0f, 2.0f)
        && check(2, 0.0f, 2.0f)
        && check(3, -1.0f, 2.0f)
        && check(4, 0.0f, 4.0f);
    callCount = 0;
    if (gX_F32_Calculus_Simpson(NULL, 2, 0.0f, 1.0f) != 0.0f
        || callCount != 0) ok = 0;
    if (!ok) {
        printf("SIMPSON_CALLBACK FAIL\n");
        return 1;
    }
    printf("SIMPSON_CALLBACK PASS\n");
    return 0;
}
"""


class SimpsonCallbackNativeTests(unittest.TestCase):
    def test_callback_order_and_null(self):
        build = ROOT / "build"
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(
                prefix="simpson-callback-", dir=build) as temporary:
            root = Path(temporary)
            source = root / "probe.c"
            source.write_text(PROGRAM)
            binary = root / "probe"
            command = shlex.split(os.environ.get("CC", "cc")) + [
                "-std=gnu11", "-O0", "-Isrc", "-Isrc/gxmath", str(source),
                str(ROOT / "src/gxmath/calculus.c"),
                str(ROOT / "src/gxmath/scalar.c"), "-lm", "-o", str(binary),
            ]
            result = subprocess.run(
                command, cwd=ROOT, capture_output=True, text=True,
                timeout=90)
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
            result = subprocess.run(
                [str(binary)], cwd=ROOT, capture_output=True, text=True,
                timeout=20)
            self.assertEqual(result.returncode, 0,
                             result.stdout + result.stderr)
            self.assertIn("SIMPSON_CALLBACK PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
