#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — pin the two-tick editor camera render transaction: invalid
#    selection fails without mutation, accepted selection restores view and
#    markers on the next tick, and a failed capture still restores.
from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text

from test_color_units_contract import c_body, compact


ROOT = Path(__file__).resolve().parents[1]


def tick(state, renderer=True, selected=True, capture_ok=True):
    state = dict(state)
    if not renderer:
        return state
    if state["phase"] == "applied":
        state["capture_attempted"] = True
        state["phase"] = "succeeded" if capture_ok else "failed"
        state["live_view"] = state["saved_view"]
        state["markers"] = state["saved_markers"]
        return state
    if state["phase"] != "pending":
        return state
    if not selected:
        state["phase"] = "failed"
        return state
    state["saved_view"] = state["live_view"]
    state["saved_markers"] = state["markers"]
    state["live_view"] = state["render_view"]
    state["markers"] = False
    state["phase"] = "applied"
    return state


def pending(live=True, markers=True, render=False):
    return {
        "phase": "pending",
        "live_view": live,
        "markers": markers,
        "saved_view": False,
        "saved_markers": False,
        "render_view": render,
        "capture_attempted": False,
    }


class GfxCameraRenderContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = editor_source_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_two_tick_source_transaction(self):
        body = compact(c_body(self.source, "gfx_camera_render_tick"))
        for token in (
                "if (!gfx) return;",
                "if (s_renderApplied) {",
                "gfx_camera_capture(s_renderOutput);",
                "camera.camera3D = s_renderSavedView;",
                "gfx->state.SHOW_LIGHT_MARKERS = s_renderSavedMarkers;",
                "s_renderApplied = 0;",
                "if (!s_renderPending) return;",
                "if (s_selectedCamera < 0 || s_selectedCamera >= s_cameraCount)",
                "s_renderSavedView = camera.camera3D;",
                "s_renderSavedMarkers = gfx->state.SHOW_LIGHT_MARKERS;",
                "camera.camera3D = s_cameras[s_selectedCamera].view;",
                "gfx->state.SHOW_LIGHT_MARKERS = 0;",
                "s_renderApplied = 1;"):
            self.assertIn(compact(token), body)

    def test_invalid_and_no_renderer_do_not_mutate(self):
        before = pending()
        self.assertEqual(tick(before, selected=False)["phase"], "failed")
        self.assertEqual(tick(before, selected=False)["live_view"],
                         before["live_view"])
        self.assertEqual(tick(before, renderer=False), before)

    def test_valid_tick_saves_and_applied_tick_restores(self):
        applied = tick(pending(live=True, markers=True, render=False))
        self.assertEqual(applied["phase"], "applied")
        self.assertFalse(applied["live_view"])
        self.assertFalse(applied["markers"])
        self.assertTrue(applied["saved_view"])
        self.assertTrue(applied["saved_markers"])
        failed = tick(applied, capture_ok=False)
        self.assertEqual(failed["phase"], "failed")
        self.assertTrue(failed["live_view"])
        self.assertTrue(failed["markers"])
        self.assertTrue(failed["capture_attempted"])
        succeeded = tick(applied, capture_ok=True)
        self.assertEqual(succeeded["phase"], "succeeded")
        self.assertTrue(succeeded["live_view"])

    def test_capture_crop_source(self):
        body = compact(c_body(self.source, "gfx_camera_capture"))
        for token in ("gX_GUI_ViewportBox_Get();",
                      "gX_Image_LoadFromScreen();",
                      "gX_Image_FromImage(", "gX_Image_Resize(",
                      "gX_Image_Export("):
            self.assertIn(compact(token), body)

    def test_reference_stage_hides_authoring_overlays(self):
        source = (ROOT / "scripts" / "gfx_camera_render_check.py").read_text()
        self.assertIn('"GX_EDITOR_FOCUS_VIEWPORT": "1"', source)
        self.assertIn('"GX_GFX_PANEL_FOOTER": "0"', source)

    def test_guard_is_wired(self):
        self.assertIn("test_gfx_camera_render_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
