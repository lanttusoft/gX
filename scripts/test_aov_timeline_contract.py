#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I207 — display-free registration controls for the AOV timeline gate.
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts/aov_timeline_check.py"
GATES = ROOT / "gates.toml"
MAKEFILE = ROOT / "Makefile"
TEMPORAL_DOC = ROOT / "docs/temporal_capture.md"
PASS_DOC = ROOT / "docs/pass_bundles.md"


class AovTimelineContract(unittest.TestCase):
    def test_gate_is_registered(self):
        self.assertIn("[gate.aov-timeline]", GATES.read_text())
        self.assertIn("aov-timeline-check", MAKEFILE.read_text())
        self.assertIn("aov_timeline_check.py", GATES.read_text())

    def test_gate_validates_the_real_pass_grid(self):
        source = GATE.read_text()
        for token in ("linear_color", "normal", "depth", "velocity",
                      "pass_bundle.sequence", "validate_passes",
                      "validate_timeline", "validate_grid_image",
                      "validate_gif", "probe_video", "validate_video",
                      "delays_cs", "GXRT"):
            self.assertIn(token, source)

    def test_docs_record_the_aov_timeline(self):
        temporal = TEMPORAL_DOC.read_text()
        passes = PASS_DOC.read_text()
        self.assertIn("--aov", temporal)
        self.assertIn("GX_T_AOV_DUMP", temporal)
        self.assertIn("aov-timeline-check", temporal)
        self.assertIn("aov-timeline-check", passes)
        self.assertIn("multi-frame", passes)


if __name__ == "__main__":
    unittest.main()
