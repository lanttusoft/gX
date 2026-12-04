#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I189 — pin the shared bounded suffix-filtered editor file scan.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
FILE_H = ROOT / "src/wrappers/file.h"
FILE_C = ROOT / "src/wrappers/file.c"
EDITORS = {
    "src/tools/background/background_editor.cpp": ".json",
    "src/tools/sky/sky_editor.cpp": ".json",
    "src/tools/physics/physics_editor.cpp": ".json",
    "src/tools/textwriter/textwriter_editor.cpp": ".txt",
    "src/tools/synth/wavetable_editor.cpp": ".f32",
    "src/tools/tour/rail_editor.cpp": ".json",
}
READ_TEXT_CALLERS = [
    "src/renderer/gfx/weather.c",
    "src/renderer/gfx/particle.c",
    "src/renderer/gfx/splat.c",
]


class FileDirectoryContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header = FILE_H.read_text()
        cls.source = FILE_C.read_text()
        cls.editors = {path: (ROOT / path).read_text()
                       for path in EDITORS}

    def test_helper_is_shared_and_bounded(self):
        self.assertIn("GX_FILE_TOOL_NAME_MAX 128", self.header)
        self.assertIn("gX_File_Directory_ListSuffix", self.header)
        self.assertIn("gX_File_Directory_ListSuffix", self.source)
        self.assertIn("strncpy((char *)names[count]", self.source)
        self.assertIn("names[count][GX_FILE_TOOL_NAME_MAX - 1] = '\\0';",
                      self.source)
        self.assertIn("strcmp((const char *)name + len - suffixLen",
                      self.source)

    def test_editors_use_the_shared_scan(self):
        for path, suffix in EDITORS.items():
            source = self.editors[path]
            self.assertIn("gX_File_Directory_ListSuffix(", source, path)
            self.assertIn(suffix, source, path)
            self.assertNotIn("strrchr((const char *)name, '.')", source,
                             f"{path} still has a copied suffix loop")
            self.assertNotIn("gX_File_Directory listing;", source,
                             f"{path} still lists directly")

    def test_shared_text_read_replaces_shader_copies(self):
        self.assertIn("gX_File_ReadText", self.header)
        self.assertIn("gX_File_ReadText", self.source)
        self.assertIn("src[nread] = '\\0';", self.source)
        self.assertIn("if (outLen) *outLen = len;", self.source)
        for path in READ_TEXT_CALLERS:
            source = (ROOT / path).read_text()
            self.assertIn("gX_File_ReadText(", source, path)
            self.assertNotIn("_ReadFile(", source, path)


if __name__ == "__main__":
    unittest.main()
