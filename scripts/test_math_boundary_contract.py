#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 math P2 — pin degenerate calculus strides, vector epsilon,
#    quaternion zero/threshold branches and the FFT size/shift boundary.
from pathlib import Path
import unittest

from test_color_units_contract import c_body, compact


ROOT = Path(__file__).resolve().parents[1]
EPSILON = 1.0e-6


def f32_equals(first, second):
    return abs(first - second) <= EPSILON * max(
        1.0, abs(first), abs(second))


class MathBoundaryContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calculus = (ROOT / "src/gxmath/calculus.c").read_text()
        cls.fourier = (ROOT / "src/gxmath/fourier.c").read_text()
        cls.quaternion = (ROOT / "src/gxmath/quaternion.c").read_text()
        cls.vector3 = (ROOT / "src/gxmath/vector3.c").read_text()
        cls.scalar = (ROOT / "src/gxmath/scalar.c").read_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_calculus_degenerate_stride_is_a_guard(self):
        expected = {
            "gX_F32v2_Calculus_Nabla":
                "if (!func || gX_F32_Equals(d, 0.0f)) return result;",
            "gX_F32v3_Calculus_Nabla":
                "if (!func || gX_F32_Equals(d, 0.0f)) return result;",
            "gX_F32v4_Calculus_Nabla":
                "if (!func || gX_F32_Equals(d, 0.0f)) return result;",
            "gX_F32_Calculus_Diverge":
                "if (!vfield || gX_F32_Equals(d, 0.0f)) return result;",
            "gX_F32v3_Calculus_Curl":
                "if (!vfield || gX_F32_Equals(d, 0.0f)) return result;",
        }
        for name, guard in expected.items():
            body = compact(c_body(self.calculus, name))
            self.assertIn(compact(guard), body, name)
            broken = body.replace(compact(guard), "", 1)
            self.assertNotIn(compact(guard), broken, name)

    def test_fft_size_and_shift_guard(self):
        self.assertIn("if (log2_n > 30) return NULL;", self.fourier)
        self.assertIn("ws->n = 1u << log2_n;", self.fourier)
        self.assertNotIn("ws->n = 1 << log2_n;", self.fourier)
        self.assertEqual((1 << 30) << 1, 1 << 31)
        self.assertEqual(((1 << 31) << 1) & 0xFFFFFFFF, 0)

    def test_vector_zero_length_uses_scalar_epsilon(self):
        body = compact(c_body(self.vector3, "gX_F32v3_Normalize"))
        self.assertIn(compact(
            "if (!gX_F32_Equals(length,0.0f))"), body)
        self.assertTrue(f32_equals(0.0, -0.0))
        self.assertTrue(f32_equals(1.0e-7, 0.0))
        self.assertFalse(f32_equals(2.0e-6, 0.0))

    def test_integer_range_and_wrap_guards(self):
        for token in (
                "if (number < 0 || number > 12) return 0;",
                "if (number < 0 || number > 20) return 0;",
                "return a > (gX_U64)INT32_MAX ? 0 : (gX_I32)a;",
                "if (product < 0 || product > INT32_MAX) return 0;",
                "if (number == INT32_MIN) return 0;",
                "if (number1 < 0 || number2 < 0 || number2 > number1) return 0;",
                "if (!isfinite(value) || !isfinite(min) || !isfinite(max)) return 0.0f;",
                "if (!(max > min)) return min;"):
            self.assertIn(token, self.scalar)
        self.assertEqual(12 * 11 * 10, 1320)
        self.assertGreater(31 * 30 // 2, 300)

    def test_quaternion_zero_and_threshold_branches(self):
        for token in (
                "if (len == 0.0f) len = 1.0f;",
                "if (lenSq != 0.0f) {",
                "if (fabsf(cosHalfTheta) >= 1.0f) r = q1;",
                "else if (cosHalfTheta > 0.95f)",
                "if (fabsf(sinHalfTheta) < gX_F32_EPSILON)",
                "if (fromLength <= 1.0e-8f || toLength <= 1.0e-8f)",
                "if (cosine < -0.999999f)"):
            self.assertIn(token, self.quaternion)
        self.assertGreater(0.95, 0.949999)
        self.assertLess(0.95, 0.950001)

    def test_math_check_invokes_the_contract(self):
        self.assertIn("test_math_boundary_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
