#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I205/GX-I206 — display-free controls for the TAA video pair and its
#   optician handoff. The pure compare_frames test uses synthetic images.
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import taa_video_check as check


ROOT = Path(__file__).resolve().parents[1]


class TaaVideoContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gate = (ROOT / "scripts/taa_video_check.py").read_text()
        cls.capture = (ROOT / "scripts/temporal_capture.py").read_text()
        cls.optician = (ROOT / "scripts/optician.py").read_text()
        cls.gates = (ROOT / "gates.toml").read_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_taa_capture_request(self):
        for token in ("GX_T_TAA", "--taa", '"request"',
                      '"taa": bool(args.taa)'):
            self.assertIn(token, self.capture)
        for token in ("compare_frames", "optician.create_pair",
                      "optician.create_trials", "optician.agent_prompt",
                      "MIN_CHANGED", "MIN_MEAN", "MIN_MAX",
                      'request"]["taa"]'):
            self.assertIn(token, self.gate)

    def test_optician_store_and_stats(self):
        for token in ("CREATE TABLE IF NOT EXISTS trials", "order_ab",
                      "no_difference", "wilson", "correlate",
                      "export_jsonl", "agent_prompt", "position1_rate",
                      "swapped_order"):
            self.assertIn(token, self.optician)

    def test_gate_registration(self):
        self.assertIn("[gate.optician]", self.gates)
        self.assertIn("[gate.taa-video]", self.gates)
        self.assertIn("optician-check", self.makefile)
        self.assertIn("taa-video-check", self.makefile)

    def test_compare_frames(self):
        with tempfile.TemporaryDirectory(
                prefix="taa_contract_", dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            on = root / "on"
            off = root / "off"
            on.mkdir()
            off.mkdir()
            camera = {"position": [0, 0, 0], "target": [0, 0, 0],
                      "up": [0, 1, 0], "fovy": 45.0, "projection": 0}
            manifest = {"frame_count": 2, "frames": [
                {"path": "frames/000000.png", "camera": camera},
                {"path": "frames/000001.png", "camera": camera},
            ]}
            for directory in (on, off):
                (directory / "frames").mkdir()
                for index in range(2):
                    Image.new("RGB", (4, 4), (10, 20, 30)).save(
                        directory / f"frames/{index:06d}.png")
            mean, changed, maximum = check.compare_frames(
                on, manifest, off, manifest)
            self.assertEqual(mean, 0.0)
            self.assertEqual(changed, 0)
            self.assertEqual(maximum, 0.0)
            Image.new("RGB", (4, 4), (255, 0, 0)).save(
                off / "frames/000000.png")
            mean, changed, maximum = check.compare_frames(
                on, manifest, off, manifest)
            self.assertGreater(mean, 0.0)
            self.assertGreater(changed, 0)
            self.assertEqual(maximum, 245.0)


if __name__ == "__main__":
    unittest.main()
