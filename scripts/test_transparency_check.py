#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: synthetic controls for the transparency center-sample and color checks.
import tempfile
import unittest
from pathlib import Path

import numpy as np

import transparency_check as check


class TransparencyTests(unittest.TestCase):
    def test_capture_directory_ignores_previous_run_shots(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            stale = root / "transparency" / "front"
            stale.mkdir(parents=True)
            (stale / "gXss_stale.png").write_bytes(b"previous-run")
            run = root / "transparency" / "run_current"
            directory = check.capture_directory(run, "front")
            self.assertEqual(directory, run / "front")
            self.assertEqual(list(directory.iterdir()), [])

    def test_direct_invocation_uses_run_private_scratch(self):
        source = (Path(__file__).resolve().parent /
                  "transparency_check.py").read_text()
        self.assertIn('with audit.scratch_run("transparency", root=OUT) as run',
                      source)
        self.assertIn("capture(run, \"front\"", source)
        self.assertIn('directory = Path(run) / name', source)
        self.assertNotIn("directory = OUT / name", source)
    def test_center_sample_averages_eight_by_eight(self):
        image = np.zeros((100, 100, 3), dtype=np.float32)
        image[46:54, 46:54] = 10.0
        value = check.center_rgb(image)
        self.assertAlmostEqual(float(value[0]), 10.0)

    def test_check_color_accepts_valid(self):
        check.check_color("ok", (80.0, 20.0, 0.0),
                          lambda r, g, b: r > 40 and g < 30 and b < 5)

    def test_check_color_rejects_invalid(self):
        with self.assertRaises(RuntimeError):
            check.check_color("bad", (80.0, 40.0, 0.0),
                              lambda r, g, b: r > 40 and g < 30 and b < 5)


if __name__ == "__main__":
    unittest.main()
