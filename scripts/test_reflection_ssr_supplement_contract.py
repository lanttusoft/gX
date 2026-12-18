#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 — the SSR-supplement witness must stay a native SSR-map test.
#   The green object is behind the camera so SSR cannot hit it directly; only
#   the wall's planar reflection can put green into the SSR map. Planar-off and
#   object-off are the controls.

import struct
import tempfile
from pathlib import Path
import unittest

import numpy as np

import reflection_ssr_supplement_check as check


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/reflection_ssr_supplement_check.py"
LIMIT = ROOT / "scripts/reflection_limit_check.py"
PACK = ROOT / "docs/reflection_pack.md"
GATES = ROOT / "gates.toml"
MAKEFILE = ROOT / "Makefile"
FIXTURE = ROOT / "resources/tools/axis_mirrors_ssr.json"


class ReflectionSsrSupplementContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = SCRIPT.read_text()
        cls.limit = LIMIT.read_text()
        cls.pack = PACK.read_text()
        cls.gates = GATES.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_gate_reads_the_native_ssr_map(self):
        for token in (
                'GX_RT_VIEW": "ssr"',
                '"GX_RT_DUMP_DIR"',
                '"GX_RT_DUMP_FRAME"',
                '"GX_T_SSRENV": "0"',
                '"GX_T_SSR_RES": "1"',
                "read_rgba",
                "REFLECTION_SSR_SUPPLEMENT",
                "planar_off_object_on",
                "planar_on_object_off",
                "MIN_DELTA",
                "SPHERE_ROI",
                "WALL_UV",
                "MIN_ALPHA_GREEN",
                "MIN_PRE_GREEN",
                "GX_T_SSRDEBUG",
                "GX_T_HDRDUMP",
                "GX_T_SSR_MARCH_FAIL_FRAME",
                "GX_SSR_BOUNCES"):
            self.assertIn(token, self.script)
        self.assertIn("def read_gxrt", self.limit)

    def test_green_object_is_behind_the_camera(self):
        self.assertIn('"pos": [5.0, 2.0, -12.0]', self.script)
        self.assertIn('"position": [0.0, 2.0, -8.0]', self.script)
        self.assertIn('"target": [0.0, 2.0, 5.0]', self.script)
        self.assertIn("axis_mirrors_ssr.json", self.script)

    def test_gate_pins_origin_alpha_and_pre_ssr_color(self):
        for token in ("alpha > 0.01", "accepted geometry hit",
                      "outside the wall ROI", "pre-SSR wall color",
                      "rejected SSR march was still inspectable"):
            self.assertIn(token, self.script)

    def test_contract_names_the_supplement_route(self):
        self.assertIn("SSR supplements it", self.pack)
        self.assertIn("SSR supplement", self.pack)
        self.assertIn("reflection-ssr-supplement-check", self.pack)
        self.assertIn("206", self.pack)

    def test_readers_and_green_mask_reject_nonfinite_inactive_pixels(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            clean = np.zeros((check.HEIGHT, check.WIDTH, 4), dtype="<f4")
            header = struct.pack("<8sIII", b"GXRTF32\0", check.WIDTH,
                                 check.HEIGHT, 4)
            path = root / "ssr.gxrt"
            path.write_bytes(header + clean.tobytes())
            self.assertTrue(np.isfinite(check.read_rgba(path)).all())
            hdr_header = struct.pack("<8sIII", b"GXHDR1\0\0", check.WIDTH,
                                     check.HEIGHT, 4)
            hdr_path = root / "hdr.bin"
            hdr_path.write_bytes(hdr_header + clean.tobytes())
            self.assertTrue(np.isfinite(check.read_hdr(hdr_path)).all())
            for value in (np.nan, np.inf, -np.inf):
                dirty = clean.copy()
                dirty[check.HEIGHT - 1, check.WIDTH - 1, 3] = value
                path.write_bytes(header + dirty.tobytes())
                hdr_path.write_bytes(hdr_header + dirty.tobytes())
                with self.subTest(value=value):
                    with self.assertRaisesRegex(RuntimeError,
                                                "non-finite"):
                        check.read_rgba(path)
                    with self.assertRaisesRegex(RuntimeError,
                                                "non-finite"):
                        check.read_hdr(hdr_path)
                    pixels = np.zeros((4, 4, 4), dtype="<f4")
                    pixels[0, 0, 3] = value
                    with self.assertRaisesRegex(RuntimeError,
                                                "non-finite"):
                        check.green_mask(pixels)

    def test_gate_is_registered_as_focused_evidence(self):
        self.assertIn("[gate.reflection-ssr-supplement]", self.gates)
        self.assertIn("reflection_ssr_supplement_check.py", self.gates)
        self.assertIn('tier = ["diagnostic"]', self.gates)
        self.assertIn(".PHONY: reflection-ssr-supplement-check", self.makefile)
        self.assertIn("reflection-ssr-supplement-check: all", self.makefile)
        self.assertIn(
            "test_reflection_ssr_supplement_contract.py", self.makefile)
        self.assertTrue(FIXTURE.exists())


if __name__ == "__main__":
    unittest.main()
