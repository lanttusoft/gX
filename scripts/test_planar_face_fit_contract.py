#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I168 — source contract for visible-support-face planar fitting on
#   solid flattened meshes.
from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
GATE = ROOT / "scripts/planar_face_fit_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class PlanarFaceFitContract(unittest.TestCase):
    def test_editor_uses_support_face(self):
        editor = editor_source_text()
        self.assertIn("gX_F32 faceDistance = -1.0e30f;", editor)
        self.assertIn("if (projection > faceDistance) faceDistance = projection;",
                      editor)
        self.assertIn("gfx_reflection_plane_store_world(model, normal, faceDistance);",
                      editor)
        self.assertIn("GX_GFX_REFLECT_FIT", editor)
        self.assertIn("GFX_REFLECT_FIT: path=", editor)

    def test_gate_and_target(self):
        gate = GATE.read_text()
        self.assertIn("GX_GFX_REFLECT_FIT", gate)
        self.assertIn("base_onplane", gate)
        self.assertIn("face_onplane", gate)
        self.assertIn("MIN_FACE_PIXELS", gate)
        self.assertIn("planar-face-fit-check", MAKEFILE.read_text())
        self.assertIn("[gate.planar-face-fit]", GATES.read_text())


if __name__ == "__main__":
    unittest.main()
