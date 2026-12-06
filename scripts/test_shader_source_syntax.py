#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I111 P2 syntax/link controls for the opt-in shader catalog.
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INTERLACE = ROOT / "resources/shader/gfx_interlace.frag"
LENSFLARE = ROOT / "resources/shader/postprocess/lensflare.frag"
SKY = ROOT / "resources/shader/sky.frag"
NORMAL_VERT = ROOT / "resources/shader/debug_normals.vert"
NORMAL_GEOM = ROOT / "resources/shader/debug_normals.geom"
NORMAL_FRAG = ROOT / "resources/shader/debug_normals.frag"
GLSLANG = shutil.which("glslangValidator")


class ShaderSourceSyntax(unittest.TestCase):
    def test_reserved_identifiers_and_typos_are_gone(self):
        interlace = INTERLACE.read_text()
        lensflare = LENSFLARE.read_text()
        sky = SKY.read_text()
        geometry = NORMAL_GEOM.read_text()
        self.assertNotIn("float active", interlace)
        self.assertIn("interlaceActive", interlace)
        self.assertNotIn("fl color", lensflare)
        self.assertIn("uniform sampler2D inputTex;", lensflare)
        self.assertNotIn("vec3 output", sky)
        self.assertIn("vec2 fragTexCoord;", geometry)

    @unittest.skipUnless(GLSLANG, "glslangValidator not installed")
    def test_fragments_parse(self):
        for shader in (INTERLACE, LENSFLARE, SKY):
            result = subprocess.run(
                [GLSLANG, "-S", "frag", str(shader)],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 0,
                f"{shader.name}: {result.stdout}{result.stderr}")

    @unittest.skipUnless(GLSLANG, "glslangValidator not installed")
    def test_debug_normal_stages_link(self):
        result = subprocess.run(
            [GLSLANG, "-l", str(NORMAL_VERT), str(NORMAL_GEOM),
             str(NORMAL_FRAG)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
            result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
