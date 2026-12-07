#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: top-face tint is injected at model load. An explicit override must replace
#   file vertex colors, and the editor must reload when the toggle/color changes
#   or the PBR surface silently keeps the old/white vertex colors.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]


class TopTintContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = (ROOT / "src/renderer/gfx/model.c").read_text()
        cls.editor = editor_source_text()

    def test_injection_reuses_or_replaces_existing_colors(self):
        start = self.model.index("static gX_I0 Model_InjectTopTint")
        end = self.model.index("\n}\n", start) + 3
        function = self.model[start:end]
        self.assertIn("cols = mesh->colors;", function)
        self.assertIn("mesh->colors = cols;", function)
        self.assertNotIn("if (mesh->colors != NULL) continue;", function)
        self.assertIn("mesh->vboId[3] == 0", function)

    def test_editor_reloads_on_toggle_and_color_edit(self):
        marker = 'ImGui::Checkbox("top-face tint"'
        start = self.editor.index(marker)
        block = self.editor[start:start + 700]
        self.assertIn("gfx_model_reload(gfx, model);", block)
        self.assertIn("IsItemDeactivatedAfterEdit()", block)


if __name__ == "__main__":
    unittest.main()
