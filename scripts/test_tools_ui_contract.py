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
PROPERTY_HEADER = ROOT / "src/tools/imgui/imgui_property.h"
PROPERTY_SOURCE = ROOT / "src/tools/imgui/imgui_property.cpp"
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
        cls.property_header = PROPERTY_HEADER.read_text()
        cls.property_source = PROPERTY_SOURCE.read_text()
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

    def test_typed_property_layer_is_shared(self):
        for token in ("gX_Tools_UI_Form_Begin", "gX_Tools_UI_Section_Begin",
                      "gX_Tools_UI_RowFloat", "gX_Tools_UI_RowFloatDrag",
                      "gX_Tools_UI_RowBool", "GX_T_UI_TRACE"):
            self.assertIn(token, self.property_header)
            self.assertIn(token, self.property_source)
        for token in ("UI_FORM:", "UI_SECTION:", "UI_ROW:",
                      "UI_BUTTON_ROW:", "UI_ACTION_ROW:", "UI_ACTION:",
                      "BeginPopupContextItem", "CollapsingHeader",
                      "gX_Tools_UI_Row(", "gX_Tools_UI_RowOps",
                      "gX_Tools_UI_RowFloatRange", "gX_Tools_UI_RowInt",
                      "gX_Tools_UI_RowEnum", "gX_Tools_UI_RowDirection",
                      "gX_Tools_UI_ButtonRow", "gX_Tools_UI_Tree_Attach",
                      "gX_Tools_UI_Tree_Walk", "GX_TOOLS_UI_SCALE_LOG",
                      "GX_TOOLS_UI_RANGE_UNBOUNDED",
                      "GX_TOOLS_UI_RANGE_TUNING"):
            self.assertIn(token, self.property_source)
        for token in ("gX_Tools_UI_Range", "gX_Tools_UI_RowOps",
                      "gX_Tools_UI_RowDirection", "gX_Tools_UI_RowInt",
                      "gX_Tools_UI_RowEnum", "gX_Tools_UI_ButtonRow",
                      "gX_Tools_UI_Node", "gX_Tools_UI_Tree_Walk",
                      "GX_T_UI_TUNING"):
            self.assertIn(token, self.property_header)
        self.assertGreaterEqual(
            self.cmake.count("src/tools/imgui/imgui_property.cpp"), 2)

    def test_typed_identity_and_edit_contracts(self):
        source = self.property_source
        for token in ("s_formActive", "s_sectionDepth >= 4",
                      'ImGui::Combo("##value", value, state->items',
                      'ImGui::Checkbox("##value"', "modeChanged",
                      "ImGui::PushID(actionId)", "edited || clamped"):
            self.assertIn(token, source)
        form_begin = source[source.index("gX_Tools_UI_Form_Begin"):
                            source.index("gX_Tools_UI_Form_End")]
        self.assertIn("ImGui::PushID", form_begin)
        form_end = source[source.index("gX_Tools_UI_Form_End"):
                          source.index("gX_Tools_UI_Section_Begin")]
        self.assertIn("ImGui::PopID", form_end)
        self.assertNotIn("char list[256]", source)

    def test_asset_path_row_is_shared(self):
        for token in ("gX_Tools_UI_AssetPathRow",
                      "gX_Tools_UI_PathAction",
                      "GX_TOOLS_UI_PATH_LOADED",
                      "GX_TOOLS_UI_PATH_SAVED",
                      "GX_TOOLS_UI_PATH_REFRESHED"):
            self.assertIn(token, self.header)
            self.assertIn(token, self.source)
        self.assertIn('ImGui::InputText("##path"', self.source)
        for name in ("background/background_editor.cpp",
                     "sky/sky_editor.cpp", "tour/rail_editor.cpp"):
            source = self.editors[ROOT / "src/tools" / name]
            self.assertIn("gX_Tools_UI_AssetPathRow(", source, name)
            self.assertNotIn('InputText("##', source, name)
            self.assertNotIn('ImGui::Button("Save .json")', source, name)

    def test_sky_editor_uses_typed_rows(self):
        source = self.editors[ROOT / "src/tools/sky/sky_editor.cpp"]
        self.assertIn('#include "../imgui/imgui_property.h"', source)
        for token in ("gX_Tools_UI_Form_Begin", "gX_Tools_UI_Section_Begin",
                      "gX_Tools_UI_RowFloat", "gX_Tools_UI_RowFloatRange",
                      "gX_Tools_UI_RowBool", "GX_T_UI_DIRECTION_DEMO",
                      "gX_Tools_UI_RowInt", "gX_Tools_UI_RowEnum",
                      "GX_T_UI_LEAVES_DEMO", "gX_Tools_UI_ButtonRow",
                      "gX_Tools_UI_Tree_Attach",
                      "gX_Tools_UI_Tree_Walk"):
            self.assertIn(token, source)
        for token in ('SliderFloat("density"', 'SliderFloat("hue"',
                      'Checkbox("show helpers'):
            self.assertNotIn(token, source)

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
