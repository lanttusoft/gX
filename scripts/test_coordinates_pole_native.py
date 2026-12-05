#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — execute coordinate pole/signed-zero canonicalization and the
#    acos/asinf clamp against the production convert.c.
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROGRAM = r"""
#include "gxmath/convert.h"

#include <math.h>
#include <stdio.h>

static int near(gX_F32 a, gX_F32 b) {
    return fabsf(a - b) <= 1e-6f;
}

static int finite3(gX_F32v3 v) {
    return isfinite(v.x) && isfinite(v.y) && isfinite(v.z);
}

static int finite2(gX_F32v2 v) {
    return isfinite(v.x) && isfinite(v.y);
}

int main(void) {
    gX_F32v3 c = gX_F32_Convert_cartesian2cylinder(
        (gX_F32v3){-0.0f, -0.0f, 5.0f});
    if (!near(c.x, 0.0f) || !near(c.y, 0.0f) || !near(c.z, 5.0f)) {
        printf("COORDINATE_POLE FAIL cylinder signed zero\n");
        return 1;
    }
    gX_F32v3 s = gX_F32_Convert_cartesian2spherical(
        (gX_F32v3){0.0f, 0.0f, 0.0f});
    if (!finite3(s) || !near(s.x, 0.0f) || !near(s.y, 0.0f)
        || !near(s.z, 0.0f)) {
        printf("COORDINATE_POLE FAIL spherical origin\n");
        return 1;
    }
    s = gX_F32_Convert_cartesian2spherical((gX_F32v3){0.0f, 0.0f, 1.0f});
    if (!finite3(s) || !near(s.z, 0.0f)) {
        printf("COORDINATE_POLE FAIL north pole\n");
        return 1;
    }
    s = gX_F32_Convert_cartesian2spherical(
        (gX_F32v3){-0.0f, -0.0f, 1.0f});
    if (!finite3(s) || !near(s.y, 0.0f) || signbit(s.y)) {
        printf("COORDINATE_POLE FAIL spherical signed-zero pole\n");
        return 1;
    }
    s = gX_F32_Convert_cartesian2spherical(
        (gX_F32v3){0x1p-80f, 0x1p-80f, 0.0f});
    if (!finite3(s) || !near(s.y, 0.7853981633974483f)) {
        printf("COORDINATE_POLE FAIL spherical tiny direction\n");
        return 1;
    }
    s = gX_F32_Convert_cartesian2spherical(
        (gX_F32v3){0.0f, 0.0f, 0x1p100f});
    if (!finite3(s) || !near(s.x, 0x1p100f) || !near(s.z, 0.0f)) {
        printf("COORDINATE_POLE FAIL spherical large radius\n");
        return 1;
    }
    s = gX_F32_Convert_cartesian2spherical((gX_F32v3){0.0f, 0.0f, -1.0f});
    if (!finite3(s) || !near(s.z, 3.14159265358979323846f)) {
        printf("COORDINATE_POLE FAIL south pole\n");
        return 1;
    }
    s = gX_F32_Convert_cylinder2spherical((gX_F32v3){0.0f, 2.0f, 0.0f});
    if (!finite3(s) || !near(s.x, 0.0f) || !near(s.y, 0.0f)
        || !near(s.z, 0.0f)) {
        printf("COORDINATE_POLE FAIL cylinder pole\n");
        return 1;
    }
    gX_F32v2 h = gX_F32v2_Convert_Vector2Horizontal(
        (gX_F32v3){0.0f, 0.0f, 1.0f});
    if (!finite2(h) || !near(h.x, 0.0f)
        || !near(h.y, 3.14159265358979323846f * 0.5f)) {
        printf("COORDINATE_POLE FAIL horizontal pole\n");
        return 1;
    }
    h = gX_F32v2_Convert_Vector2Horizontal((gX_F32v3){0.0f, 0.0f, 0.0f});
    if (!finite2(h) || !near(h.x, 0.0f) || !near(h.y, 0.0f)) {
        printf("COORDINATE_POLE FAIL horizontal origin\n");
        return 1;
    }
    h = gX_F32v2_Convert_Vector2Horizontal(
        (gX_F32v3){0x1p-80f, 0x1p-80f, 0.0f});
    if (!finite2(h) || !near(h.x, 0.7853981633974483f)) {
        printf("COORDINATE_POLE FAIL horizontal tiny bearing\n");
        return 1;
    }
    h = gX_F32v2_Convert_Vector2Horizontal(
        (gX_F32v3){0.0f, 0.0f, 1.0000001f});
    if (!finite2(h)
        || !near(h.y, 3.14159265358979323846f * 0.5f)) {
        printf("COORDINATE_POLE FAIL horizontal clamp\n");
        return 1;
    }
    gX_F32v2 e = gX_F32v2_Convert_Vector2Equatorial(
        (gX_F32v3){-0.0f, -0.0f, -1.0f});
    if (!finite2(e) || !near(e.x, 0.0f)
        || !near(e.y, -3.14159265358979323846f * 0.5f)) {
        printf("COORDINATE_POLE FAIL equatorial signed zero\n");
        return 1;
    }
    e = gX_F32v2_Convert_Vector2Equatorial(
        (gX_F32v3){0x1p-80f, 0x1p-80f, 0.0f});
    if (!finite2(e) || !near(e.x, 0.7853981633974483f)) {
        printf("COORDINATE_POLE FAIL equatorial tiny bearing\n");
        return 1;
    }
    printf("COORDINATE_POLE PASS\n");
    return 0;
}
"""


class CoordinatePoleNativeTests(unittest.TestCase):
    def test_pole_and_signed_zero_canonicalization(self):
        build = ROOT / "build"
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(
                prefix="coordinate-pole-", dir=build) as temporary:
            root = Path(temporary)
            source = root / "probe.c"
            source.write_text(PROGRAM)
            binary = root / "probe"
            command = shlex.split(os.environ.get("CC", "cc")) + [
                "-std=gnu11", "-O0", "-Isrc", "-Isrc/gxmath", str(source),
                str(ROOT / "src/gxmath/convert.c"), "-lm", "-o", str(binary),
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
            self.assertIn("COORDINATE_POLE PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
