#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I117 I4 — rays and picks consume logical game pixels, not raw window
#   points or scene render-target pixels. This is a source contract; the
#   behavioural witness is the off-centre camera KAT and the 0.5x motion-path
#   handle drag.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
PHYSICS_C = ROOT / "src/scene/physics.c"
PHYSICS_EDITOR = ROOT / "src/tools/physics/physics_editor.cpp"
GFX_EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
MOTION_CHECK = ROOT / "scripts/gfx_motion_path_check.py"
MAKEFILE = ROOT / "Makefile"


class PointerUnitsContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.physics_c = PHYSICS_C.read_text()
        cls.physics_editor = PHYSICS_EDITOR.read_text()
        cls.gfx_editor = editor_source_text()
        cls.motion_check = MOTION_CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_physics_scene_uses_routed_game_point(self):
        self.assertIn("gX_F32v2 pointer = input.mouse.coord;",
                      self.physics_c)
        self.assertIn("gX_Mouse_GetRay(pointer, camera.camera3D);",
                      self.physics_c)
        self.assertIn("gX_RendererGFX_Model_Pick(gfx, pointer, NULL);",
                      self.physics_c)
        self.assertNotIn("gX_Mouse_GetRay(gX_Mouse_GetPos()",
                         self.physics_c)

    def test_toolgun_crosshair_uses_viewport(self):
        self.assertIn("static gX_F32v2 PeEditor_Crosshair(gX_I0)",
                      self.physics_editor)
        self.assertIn("gX_GUI_ViewportBox_Get()", self.physics_editor)
        self.assertIn("gX_GUI_ScreenToGame(", self.physics_editor)
        self.assertIn("gX_Mouse_GetRay(PeEditor_Crosshair(), "
                      "camera.camera3D);", self.physics_editor)
        self.assertNotIn("(gX_F32)GetScreenWidth() * 0.5f",
                         self.physics_editor)

    def test_motion_path_uses_rt_to_game(self):
        self.assertIn("static gX_F32v2 gfx_editor_rt_to_game(gX_F32v2 rt)",
                      self.gfx_editor)
        self.assertIn("static gX_F32v2 gfx_editor_game_to_window("
                      "gX_F32v2 game)", self.gfx_editor)
        self.assertGreaterEqual(
            self.gfx_editor.count("gfx_editor_rt_to_game("), 4)
        self.assertGreaterEqual(
            self.gfx_editor.count("gfx_editor_game_to_window("), 3)
        self.assertNotIn("screen.x - gameMouse.x", self.gfx_editor)

    def test_runtime_gate_covers_render_scale(self):
        self.assertIn('"--renderScale", "0.5"', self.motion_check)

    def test_gate_is_wired(self):
        self.assertIn("test_pointer_units_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
