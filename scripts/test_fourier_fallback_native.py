#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I115 M1 — execute the production FFT twice: the normal CMPLXF path and
#   the explicit fallback used by older MinGW headers. A shifted complex impulse
#   pins both twiddle components; a signed sine bin pins the imaginary sign.
#   The old two-element scalar brace initializer is the negative control.

import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "scripts/fourier_probe.c"
FOURIER = ROOT / "src/gxmath/fourier.c"


class FourierFallbackNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = ROOT / "build"
        build.mkdir(exist_ok=True)
        cls.scratch = tempfile.TemporaryDirectory(prefix="fourier-probe-",
                                                  dir=build)
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.root = Path(cls.scratch.name)
        compiler = shlex.split(os.environ.get("CC", "cc"))

        def build(name, source, extra):
            binary = cls.root / name
            command = compiler + [
                "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Isrc",
                "-Isrc/gxmath", *extra, str(PROBE), str(source), "-lm",
                "-o", str(binary),
            ]
            result = subprocess.run(command, cwd=ROOT, capture_output=True,
                                    text=True, timeout=90)
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
            return binary

        cls.normal = build("normal", FOURIER, ["-Werror"])
        cls.fallback = build("fallback", FOURIER,
                             ["-Werror", "-DGX_FOURIER_FORCE_FALLBACK"])

        bad = cls.root / "fourier_bad.c"
        source = FOURIER.read_text()
        old = ("#define GX_FOURIER_TWIDDLE(real, imag) \\\n"
               "    ((gX_F32_complex)((gX_F32)(real) + "
               "(gX_F32)(imag) * _Complex_I))")
        new = ("#define GX_FOURIER_TWIDDLE(real, imag) \\\n"
               "    ((gX_F32_complex){ (real), (imag) })")
        if old not in source:
            raise RuntimeError("Fourier fallback contract drifted")
        bad.write_text(source.replace(old, new))
        cls.negative = build("negative", bad,
                             ["-DGX_FOURIER_FORCE_FALLBACK"])

        nan_bad = cls.root / "fourier_nan.c"
        nan_twiddle = ("#define GX_FOURIER_TWIDDLE(real, imag) \\\n"
                       "    ((gX_F32_complex)(NAN + NAN * _Complex_I))")
        nan_bad.write_text(source.replace(old, nan_twiddle))
        cls.nan_twiddle = build("nan_twiddle", nan_bad,
                                ["-DGX_FOURIER_FORCE_FALLBACK"])

        #ai: P1-10 — a workspace that lies about its length must fail even
        #    though every returned transform would be a finite singleton.
        wrong_bad = cls.root / "fourier_wrong_length.c"
        length_old = "    ws->n = 1u << log2_n;"
        length_new = "    ws->n = 1;"
        if length_old not in source:
            raise RuntimeError("Fourier length contract drifted")
        wrong_bad.write_text(source.replace(length_old, length_new))
        cls.wrong_length = build("wrong_length", wrong_bad,
                                 ["-DGX_FOURIER_FORCE_FALLBACK"])

    def run_probe(self, binary):
        return subprocess.run([str(binary)], capture_output=True, text=True,
                              timeout=20)

    def test_normal_and_forced_fallback_match_the_dft(self):
        for name, binary in (("normal", self.normal),
                             ("fallback", self.fallback)):
            with self.subTest(name=name):
                result = self.run_probe(binary)
                self.assertEqual(result.returncode, 0,
                                 result.stdout + result.stderr)
                self.assertEqual(result.stdout.strip(), "FOURIER_PROBE PASS")

    def test_old_scalar_brace_initializer_fails(self):
        result = self.run_probe(self.negative)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FOURIER_PROBE FAIL", result.stdout + result.stderr)

    def test_nonfinite_twiddle_fails(self):
        result = self.run_probe(self.nan_twiddle)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("non-finite", result.stdout + result.stderr)

    def test_wrong_workspace_length_fails(self):
        result = self.run_probe(self.wrong_length)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FOURIER_PROBE FAIL length", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
