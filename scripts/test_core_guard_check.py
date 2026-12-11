#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I204 — display-free controls for the first Core guard: the presenter
#   source is excluded, the CLI family is rejected before boot, and the shared
#   codec stays in the Core manifest.
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CMAKE = ROOT / "CMakeLists.txt"
MAIN = ROOT / "src/main.c"
PARSE = ROOT / "src/main_parse.c"
PROFILES = ROOT / "profiles.toml"
GUARD = ROOT / "scripts/core_guard_check.py"
MAKEFILE = ROOT / "Makefile"


class CoreGuardContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cmake = CMAKE.read_text()
        cls.main = MAIN.read_text()
        cls.parse = PARSE.read_text()
        cls.profiles = PROFILES.read_text()
        cls.guard = GUARD.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_presenter_source_is_conditional(self):
        self.assertIn("GX_COLOR_CODE_PRESENT_SRC", self.cmake)
        self.assertIn('if(GX_PROFILE STREQUAL "core")', self.cmake)
        self.assertIn("${GX_COLOR_CODE_PRESENT_SRC}", self.cmake)
        self.assertIn("src/tools/color_code_present.c", self.cmake)

    def test_presenter_call_is_compiled_out_of_core(self):
        self.assertIn("#ifndef GX_PROFILE_CORE", self.main)
        self.assertIn("gX_ColorCode_Present", self.main)
        self.assertIn("gX_ColorCode_PresentFile", self.main)

    def test_cli_family_is_rejected_before_boot(self):
        self.assertIn("strncmp(long_options[option_index].name,", self.parse)
        self.assertIn('"color-code", 10', self.parse)
        self.assertIn("not available in the Core profile", self.parse)

    def test_manifest_keeps_the_codec_in_core(self):
        self.assertIn("[capability.color-code-codec]", self.profiles)
        self.assertIn('profiles = ["default", "core", "development"]',
                      self.profiles)
        self.assertIn("[capability.color-code-present]", self.profiles)
        self.assertIn('profiles = ["default", "development"]', self.profiles)

    def test_guard_witnesses_the_boundary(self):
        for token in ("gX_ColorCode_Present", "color_code.c.o",
                      "codec_symbols", "codec_obj",
                      "not available in the Core profile", "--color-code",
                      "--gfx", "color_code_present.c.o",
                      "Core still compiles the presenter object"):
            self.assertIn(token, self.guard)
        self.assertIn("core:", self.makefile)
        self.assertIn("core-guard-check:", self.makefile)


if __name__ == "__main__":
    unittest.main()
