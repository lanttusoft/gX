#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — pin the shipped resize/dock/pillarbox branch behavior. The
#    live floor is 0.62 (intentional 1.25-scale fit from d1d6b780); the
#    external DockMargins/Viewport model still says 0.70 and needs an update.
from pathlib import Path
import unittest

from test_color_units_contract import c_body, compact


ROOT = Path(__file__).resolve().parents[1]
SCREEN = (1536.0, 1152.0)


def valid_live_size(width, height):
    return width > 320 and height > 240


def dock_scale(window_width, window_height, right_inset=0.0, top_inset=0.0):
    usable = max(1.0, window_width - 320.0 - right_inset)
    return min(usable / SCREEN[0],
               (window_height - top_inset) / SCREEN[1], 1.0)


def engages(window_width, window_height, right_inset=0.0, top_inset=0.0):
    return dock_scale(window_width, window_height, right_inset, top_inset) >= 0.62


def undocked_box(window_width, window_height):
    window_aspect = window_width / window_height
    game_aspect = SCREEN[0] / SCREEN[1]
    if window_aspect > game_aspect + 0.001:
        width = window_height * game_aspect
        return ((window_width - width) * 0.5, 0.0, width, window_height)
    if game_aspect > window_aspect + 0.001:
        height = window_width / game_aspect
        return (0.0, (window_height - height) * 0.5,
                window_width, height)
    return (0.0, 0.0, window_width, window_height)


class WindowResizeContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gui = (ROOT / "src/gui/gui.c").read_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_resize_threshold_and_sync_body(self):
        body = compact(c_body(self.gui, "gX_GUI_WindowResize_Sync"))
        for token in (
                "if (!((liveW > 320) && (liveH > 240))) return false;",
                "if (((gX_U32)liveW == maindata.windowWidth)",
                "&& ((gX_U32)liveH == maindata.windowHeight)) return false;",
                "maindata.windowWidth = (gX_U32)liveW;",
                "maindata.windowHeight = (gX_U32)liveH;",
                "gX_GUI_Viewport_Refresh();",
                "gX_GUI_Dock_RTs_WindowSize();",
                "return true;"):
            self.assertIn(compact(token), body)
        self.assertFalse(valid_live_size(320, 241))
        self.assertFalse(valid_live_size(321, 240))
        self.assertTrue(valid_live_size(321, 241))

    def test_live_dock_floor_and_cramp_body(self):
        self.assertIn("#define GX_DOCK_MARGIN_MIN 320.0f", self.gui)
        self.assertIn("#define GX_DOCK_SCALE_MIN 0.62f", self.gui)
        self.assertNotIn("#define GX_DOCK_SCALE_MIN 0.70f", self.gui)
        body = compact(c_body(self.gui, "gX_GUI_Dock_Cramped_Check"))
        for token in (
                "if (!gui.viewportDocked) return false;",
                "gX_F32 wh = (gX_F32)maindata.windowHeight;",
                "gX_F32 top = gui.viewportTopInset;",
                "gX_F32 minViewportW = (gX_F32)maindata.screenWidth * GX_DOCK_SCALE_MIN;",
                "gX_F32 minViewportH = (gX_F32)maindata.screenHeight * GX_DOCK_SCALE_MIN;",
                "&& (wh - top) >= minViewportH)",
                "gui.viewportDocked = 0;",
                "gX_GUI_Viewport_Refresh();",
                "return true;"):
            self.assertIn(compact(token), body)
        self.assertTrue(engages(1795, 1011, 380))
        #ai: the live 0.62 floor admits 1700px where the stale 0.70 model
        #    rejects; this is the recorded proof-model mismatch.
        self.assertTrue(engages(1700, 1011, 380))
        self.assertAlmostEqual(dock_scale(1795, 1011, 380), 1095.0 / 1536.0)
        self.assertFalse(engages(1600, 1011, 380))
        self.assertTrue(engages(1795, 800, 380, 80))
        self.assertFalse(engages(1795, 790, 380, 80))
        self.assertFalse(engages(1700, 500, 380, 80))
        update = compact(c_body(self.gui, "gX_GUI_Dock_Update"))
        for token in (
                "gX_F32 topInset = gui.viewportTopInset;",
                "gX_F32 availableH = th - topInset;",
                "gX_F32 heightScale = availableH / gh;"):
            self.assertIn(compact(token), update)
        refresh = compact(c_body(self.gui, "gX_GUI_Viewport_Refresh"))
        self.assertNotIn("if (s < GX_DOCK_SCALE_MIN) s = GX_DOCK_SCALE_MIN;",
                         refresh)

    def test_pillarbox_and_restore_tolerance(self):
        wide = undocked_box(1600.0, 900.0)
        tall = undocked_box(1000.0, 900.0)
        full = undocked_box(1536.0, 1152.0)
        self.assertAlmostEqual(wide[2], 900.0 * SCREEN[0] / SCREEN[1])
        self.assertAlmostEqual(tall[3], 1000.0 * SCREEN[1] / SCREEN[0])
        self.assertEqual(full, (0.0, 0.0, 1536.0, 1152.0))
        self.assertIn("wa > sa + 0.001f", self.gui)
        self.assertIn("sa > wa + 0.001f", self.gui)
        self.assertIn("(dw <= 8) && (dh <= 8)", self.gui)
        self.assertIn("GX_DOCK_MARGIN_MIN + gui.viewportLeftInset", self.gui)

    def test_guard_is_wired(self):
        self.assertIn("test_window_resize_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
