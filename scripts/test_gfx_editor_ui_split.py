#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I194 — pin the first gfx_editor module split and its compact cache.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
UI_HEADER = ROOT / "src/tools/gfx/gfx_editor_ui.h"
UI_SOURCE = ROOT / "src/tools/gfx/gfx_editor_ui.cpp"
CMAKE = ROOT / "CMakeLists.txt"


class GfxEditorUiSplit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.editor = EDITOR.read_text()
        cls.header = UI_HEADER.read_text()
        cls.source = UI_SOURCE.read_text()
        cls.cmake = CMAKE.read_text()

    def test_gate_lives_in_its_own_unit(self):
        self.assertIn('#include "gfx_editor_ui.h"', self.editor)
        self.assertNotIn("gfx_ui_trace_ex(", self.editor)
        self.assertNotIn("GfxUiTraceRow", self.editor)
        for token in ("gfx_ui_section", "gfx_ui_domain_section",
                      "gfx_ui_domain_selector", "gfx_ui_lab",
                      "gfx_ui_level_selector"):
            self.assertIn(token, self.header)
            self.assertIn(token, self.source)
        self.assertIn("src/tools/gfx/gfx_editor_ui.cpp", self.cmake)

    def test_trace_cache_is_compact(self):
        self.assertIn("gX_I16 level;", self.source)
        self.assertIn("gX_I16 domain;", self.source)
        self.assertIn("rows[96]", self.source)
        self.assertNotIn("gX_I32 level;\n    gX_I32 domain;", self.source)
        self.assertIn("GX_SETTINGS_UI_DOMAIN_COUNT", self.source)
