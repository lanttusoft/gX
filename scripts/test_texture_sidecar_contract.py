#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I108 — texture sidecars must be regular files and stay under the same
#    external asset root as the primary texture.
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TextureSidecarContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "src/wrappers/texture.c").read_text()

    def test_dds_candidate_is_a_regular_nonblocking_file(self):
        for token in ("O_NONBLOCK", "fstat(fd, &info)",
                      "!S_ISREG(info.st_mode)", "fdopen(fd, \"rb\")",
                      "int fd = open((const char *)path"):
            self.assertIn(token, self.source)
        sidecar = self.source[
            self.source.index("static gX_I1 gX_Texture_DDSSidecar"):
            self.source.index("gX_Texture gX_Texture_Load(")]
        self.assertIn("S_ISREG(info.st_mode)", sidecar)

    def test_override_sidecar_reuses_root_containment(self):
        block = self.source[
            self.source.index("} else if (overrideResult > 0) {"):
            self.source.index("if (ddsPath[0]) textu = gX_Texture_Load_DDS")]
        self.assertIn("gX_Path_ResolveOverride(\"texture\"", block)
        self.assertIn("refused unsafe DDS sidecar", block)


if __name__ == "__main__":
    unittest.main()
