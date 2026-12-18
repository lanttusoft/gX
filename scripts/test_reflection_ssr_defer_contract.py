#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 — single-plane SSR defer must use the validated current plane
#   even when the optional aux view is off. The gate also pins sphere SSR
#   preservation, rejected-capture SSR retention, warm recovery and HDR.
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

import reflection_ssr_defer_check as check


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
SSR = ROOT / "resources/shader/gfx_ssr.frag"
GATE = ROOT / "scripts/reflection_ssr_defer_check.py"
GATES = ROOT / "gates.toml"
MAKEFILE = ROOT / "Makefile"


class ReflectionSsrDeferContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.ssr = SSR.read_text()
        cls.gate = GATE.read_text()
        cls.gates = GATES.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_plane_tuple_is_uploaded_without_aux(self):
        for token in ("ownerPlaneD", "ownerPlaneN", "planarAuxValid",
                      "gfx->ssr.planeDistLoc", "gfx->ssr.planeNormalLoc",
                      "GX_T_SSR_AUX_PAIR_LEGACY"):
            self.assertIn(token, self.draw)
        self.assertIn("originOnPlane", self.ssr)
        self.assertIn("planarDeferPixel", self.ssr)

    def test_defer_requires_forward_planar_and_owner_gate(self):
        self.assertIn("gfx->reflection.planarOwnerGate", self.draw)
        self.assertIn("planarAuxValid && ssrPlanarDefer", self.draw)
        self.assertIn("GX_T_PLANAR_OWNER", self.gate)

    def test_fail_hook_supports_a_single_frame(self):
        self.assertIn("GX_T_PLANAR_CAPTURE_FAIL", self.draw)
        self.assertIn("strchr((const char *)hook, '@')", self.draw)
        self.assertIn("strtoull((const char *)at + 1", self.draw)

    def test_nonfinite_payloads_and_derived_metrics_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for magic, reader in ((b"GXRTF32\0", check.read_rt),
                                  (b"GXHDR1\0\0", check.read_hdr)):
                clean = np.zeros((check.HEIGHT, check.WIDTH, 4),
                                 dtype="<f4")
                path = root / "clean.bin"
                path.write_bytes(
                    struct.pack("<8sIII", magic, check.WIDTH,
                                check.HEIGHT, 4) + clean.tobytes())
                pixels = reader(path)
                self.assertEqual(pixels.shape,
                                 (check.HEIGHT, check.WIDTH, 4))
                self.assertTrue(np.isfinite(pixels).all())
                for index, value in enumerate((np.nan, np.inf, -np.inf)):
                    dirty = clean.copy()
                    dirty[check.HEIGHT - 1, check.WIDTH - 1, 3] = value
                    path = root / f"dirty_{index}.bin"
                    path.write_bytes(
                        struct.pack("<8sIII", magic, check.WIDTH,
                                    check.HEIGHT, 4) + dirty.tobytes())
                    with self.subTest(magic=magic, value=value):
                        with self.assertRaisesRegex(RuntimeError,
                                                    "non-finite"):
                            reader(path)
        for value in (np.nan, np.inf, -np.inf):
            image = np.ones((check.HEIGHT, check.WIDTH, 4), dtype="<f4")
            image[check.HEIGHT // 2, check.WIDTH // 2, 2] = value
            with self.assertRaisesRegex(RuntimeError, "non-finite"):
                check.roi_mean(image, check.SPHERE_ROI)

    def test_gate_pins_aux_off_on_reject_and_recovery(self):
        for token in ("aux_off", "aux_on", "aux_off_fail", "aux_off_warm",
                      "SSR_OWNER", "WALL_BANDS", "SPHERE_ROI",
                      "MIN_FAIL_ALPHA", "hdr_ssr_off", "owner=1/0"):
            self.assertIn(token, self.gate)
        self.assertIn("[gate.reflection-ssr-defer]", self.gates)
        self.assertIn("reflection_ssr_defer_check.py", self.gates)
        self.assertIn('tier = ["diagnostic"]', self.gates)
        self.assertIn("reflection-ssr-defer-check", self.makefile)


if __name__ == "__main__":
    unittest.main()
