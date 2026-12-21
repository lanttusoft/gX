#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I266] display-free source/contract controls for GFX editor
# bounded ImGui index widgets and single-owner bug report drawing.

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


class GfxEditorImguiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui_h = (ROOT / "src/tools/gfx/gfx_editor_ui.h").read_text()
        cls.ui_c = (ROOT / "src/tools/gfx/gfx_editor_ui.cpp").read_text()
        cls.editor = (ROOT / "src/tools/gfx/gfx_editor.cpp").read_text()
        cls.water = (ROOT / "src/tools/gfx/water_panel.cpp").read_text()
        cls.imgui = (ROOT / "src/tools/imgui/imgui_gx.cpp").read_text()
        cls.manifest = (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text()

    def test_bounded_index_helper_uses_always_clamp(self):
        self.assertIn("gfx_ui_index_slider", self.ui_h)
        for token in (
                "gfx_ui_index_slider", "ImGuiSliderFlags_AlwaysClamp",
                "if (current < minimum) current = minimum;",
                "if (current > maximum) current = maximum;",
                "if (edited < minimum) edited = minimum;",
                "if (edited > maximum) edited = maximum;",
                "*value = edited;"):
            self.assertIn(token, self.ui_c)

    def test_texture_and_snapshot_selectors_are_bounded(self):
        self.assertIn(
            'gfx_ui_index_slider("slot", &s_selectedMapSlot, 0,',
            self.editor)
        self.assertNotIn('ImGui::SliderInt("slot"', self.editor)
        self.assertIn(
            'gfx_ui_index_slider("snapshot slot", &s_modelSnapshotSlot, 0,',
            self.editor)
        self.assertNotIn('ImGui::SliderInt("snapshot slot"', self.editor)
        panel = self.editor[self.editor.index(
            "static gX_I0 gfx_model_history_panel"):]
        panel = panel[:panel.index("\n}\n", panel.index(
            "gfx_model_history_panel"))]
        slider_at = panel.index('gfx_ui_index_slider("snapshot slot"')
        snapshot_at = panel.index("gX_GFX_Model_Snapshot *snapshot =")
        self.assertLess(slider_at, snapshot_at)
        self.assertGreaterEqual(
            self.editor.count("s_modelSnapshotSlot = GX_GFX_SNAPSHOT_CAP - 1"),
            2)
        self.assertIn("s_modelSnapshots[s_modelSnapshotSlot]", panel)

    def test_water_wave_selectors_are_bounded(self):
        self.assertIn(
            'gfx_ui_index_slider("wave count", &wc, 0, GX_WATER_MAX_WAVES)',
            self.water)
        self.assertIn(
            'gfx_ui_index_slider("selected wave", &selected, 0, wc - 1)',
            self.water)
        self.assertNotIn('ImGui::SliderInt("wave count"', self.water)
        self.assertNotIn('ImGui::SliderInt("selected wave"', self.water)
        self.assertIn("waveDirections[selected]", self.water)
        self.assertIn("waveAmplitudes[selected]", self.water)
        self.assertNotIn("waveDirections[*SelectedWave]", self.water)
        self.assertNotIn("waveAmplitudes[*SelectedWave]", self.water)

    def test_bug_report_has_one_draw_path_and_shift_f10_label(self):
        self.assertEqual(len(re.findall(
            r"gX_Tools_Gfx_BugReport_Draw\(\);", self.editor)), 1)
        self.assertIn(
            'if (ImGui::MenuItem("Report bug...", "Shift+F10"))',
            self.editor)
        self.assertNotIn(
            'if (ImGui::MenuItem("Report bug...", "F10"))', self.editor)
        self.assertEqual(self.imgui.count("gX_Tools_BugReport_DrawGlobal();"),
                         1)
        self.assertIn("gX_Tools_Gfx_BugReport_Draw();",
                      self.editor[self.editor.index(
                          "gX_Tools_BugReport_DrawGlobal(gX_I0) {"):])

    def test_manifest_wires_contract(self):
        self.assertIn("test_gfx_editor_imgui_contract.py", self.manifest)


if __name__ == "__main__":
    unittest.main()
