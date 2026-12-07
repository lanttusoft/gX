#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: the display transform and gamma controls are independent of bloom; Raw is
#   a display operator and the Raw look template must stay reachable.
from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]


class GfxTonemapControlsContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = editor_source_text()
        start = source.index("static gX_I0 gfx_look_panel(")
        end = source.index("static gX_I0 gfx_quality_panel(", start)
        cls.panel = source[start:end]

    def test_display_transform_is_independent_of_bloom(self):
        self.assertNotIn("BeginDisabled(!gfx->state.ENABLE_BLOOM);",
                         self.panel)
        self.assertNotIn(
            "Tone mapping and gamma require the HDR composite", self.panel)
        transform = self.panel.index('ImGui::Combo("display transform"')
        gamma = self.panel.index('ImGui::Checkbox("gamma correction"')
        self.assertLess(transform, gamma)
        for label in ("Neutral", "Reinhard", "ACES", "AgX"):
            self.assertIn(f'"{label}"', self.panel)
        self.assertIn("ENABLE_RAW_OUTPUT = 0;", self.panel)
        self.assertIn("ENABLE_NEUTRAL_DISPLAY = tonemapper == 0;", self.panel)

    def test_raw_look_is_reversible_and_explains_post_bypass(self):
        self.assertIn("Raw look (bypass optional post)", self.panel)
        self.assertIn(
            "ENABLE_RAW_OUTPUT = gfx->state.ENABLE_RAW_OUTPUT ? 0 : 1",
            self.panel)
        self.assertNotIn("ENABLE_BLOOM = 0", self.panel)
        self.assertNotIn("ENABLE_SSR = 0", self.panel)
        self.assertIn(
            "Raw = exposure + transfer; no bloom, grade, TAA, DOF, blur, "
            "flare, fog or dither.", self.panel)


if __name__ == "__main__":
    unittest.main()
