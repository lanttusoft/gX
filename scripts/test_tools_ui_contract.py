#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I189 — pin the shared inline preset list and status helper.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "src/tools/tools_ui.h"
SOURCE = ROOT / "src/tools/tools_ui.cpp"
CMAKE = ROOT / "CMakeLists.txt"
EDITORS = [
    ROOT / "src/tools/background/background_editor.cpp",
    ROOT / "src/tools/sky/sky_editor.cpp",
    ROOT / "src/tools/physics/physics_editor.cpp",
    ROOT / "src/tools/textwriter/textwriter_editor.cpp",
    ROOT / "src/tools/synth/wavetable_editor.cpp",
    ROOT / "src/tools/tour/rail_editor.cpp",
]


class ToolsUIContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header = HEADER.read_text()
        cls.source = SOURCE.read_text()
        cls.cmake = CMAKE.read_text()
        cls.editors = {path: path.read_text() for path in EDITORS}

    def test_helpers_are_shared(self):
        self.assertIn("gX_Tools_UI_PresetList", self.header)
        self.assertIn("gX_Tools_UI_Status", self.header)
        self.assertIn("gX_Tools_UI_PresetList", self.source)
        self.assertIn("gX_Tools_UI_Status", self.source)
        self.assertIn("ImGui::BeginChild(childId", self.source)
        self.assertIn("ImGui::Selectable((const char *)names[i])", self.source)
        self.assertIn("vsnprintf(buffer", self.source)
        self.assertIn("src/tools/tools_ui.cpp", self.cmake)

    def test_editors_use_the_helpers(self):
        for path, source in self.editors.items():
            self.assertIn('#include "../tools_ui.h"', source, path)
            self.assertIn("gX_Tools_UI_PresetList(", source, path)
            self.assertIn("gX_Tools_UI_Status(", source, path)
            self.assertNotIn("_Status(const char *fmt, ...)", source, path)
            self.assertNotIn("va_start(args, fmt);", source, path)
            self.assertNotIn("va_end(args);", source, path)


if __name__ == "__main__":
    unittest.main()
