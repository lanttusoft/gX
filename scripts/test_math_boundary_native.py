#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — execute the degenerate-stride and FFT size guards, not just
#    their source text. Zero strides must not invoke user callbacks.
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "scripts/math_boundary_probe.c"
SOURCES = (
    ROOT / "src/gxmath/scalar.c",
    ROOT / "src/gxmath/calculus.c",
    ROOT / "src/gxmath/fourier.c",
)


class MathBoundaryNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = ROOT / "build"
        build.mkdir(exist_ok=True)
        cls.scratch = tempfile.TemporaryDirectory(
            prefix="math-boundary-", dir=build)
        cls.addClassCleanup(cls.scratch.cleanup)
        binary = Path(cls.scratch.name) / "math_boundary_probe"
        compiler = shlex.split(os.environ.get("CC", "cc"))
        command = compiler + [
            "-std=gnu11", "-O2", "-Wall", "-Wextra",
            "-Isrc", "-Isrc/gxmath", str(PROBE),
            *[str(source) for source in SOURCES], "-lm", "-o", str(binary),
        ]
        result = subprocess.run(
            command, cwd=ROOT, capture_output=True, text=True, timeout=90)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        cls.binary = binary

    def test_zero_stride_and_fft_cap(self):
        result = subprocess.run(
            [str(self.binary)], cwd=ROOT, capture_output=True, text=True,
            timeout=20)
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr)
        self.assertIn("MATH_BOUNDARY_PROBE PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
