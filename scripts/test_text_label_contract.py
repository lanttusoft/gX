#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: 3D text label contract — spacing is a persisted model parameter and flows
#   through measurement and both label paths; shadow opacity alone cannot
#   leave the pixel offset at zero.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
MODEL_H = ROOT / "src/renderer/gfx/model.h"
MODEL_C = ROOT / "src/renderer/gfx/model.c"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
DRAW = ROOT / "src/renderer/gfx/draw.c"
BILLBOARD_H = ROOT / "src/common/utils/billboard.h"
BILLBOARD_C = ROOT / "src/common/utils/billboard.c"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"


class TextLabelContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model_h = MODEL_H.read_text()
        cls.model_c = MODEL_C.read_text()
        cls.schema = SCHEMA.read_text()
        cls.draw = DRAW.read_text()
        cls.billboard_h = BILLBOARD_H.read_text()
        cls.billboard_c = BILLBOARD_C.read_text()
        cls.editor = editor_source_text()

    def test_spacing_is_persisted_and_defaulted(self):
        self.assertIn("textSpacing", self.model_h)
        self.assertIn("textSpacing = 1.0f", self.model_c)
        self.assertIn('"textSpacing"', self.schema)
        self.assertIn("character spacing", self.editor)

    def test_spacing_flows_through_measurement_and_draw(self):
        self.assertIn("gX_F32 Spacing", self.billboard_c)
        self.assertIn("gX_RawString_Measure(Text, Font, FontSize, Spacing)",
                      self.billboard_c)
        self.assertIn("fontSize, spacing, color", self.billboard_c)
        self.assertIn("shadowPixels, gX_F32 spacing", self.billboard_h)
        self.assertIn("params.textSpacing", self.draw)

    def test_shadow_opacity_enables_a_visible_offset(self):
        self.assertIn("textShadowPixels = 1.0f", self.model_c)
        self.assertIn("previousShadowAlpha", self.editor)
        self.assertIn("Enable text shadow", self.editor)
        self.assertIn("textShadowPixels <= 0.0f", self.editor)


if __name__ == "__main__":
    unittest.main()
