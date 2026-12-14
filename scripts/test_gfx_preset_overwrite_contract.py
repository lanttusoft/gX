#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — pin the explicit GFX preset overwrite transaction: empty and
#    new paths, existing-path confirmation, cancel and one commit attempt.
from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text

from test_color_units_contract import c_body, compact


ROOT = Path(__file__).resolve().parents[1]


def save_request(state, has_path, target_exists):
    state = dict(state)
    if not has_path:
        return state
    if target_exists:
        state["phase"] = "confirmationPending"
        return state
    state["phase"] = "commitAttempted"
    state["commitAttempts"] += 1
    return state


def show_dialog(state):
    state = dict(state)
    if state["phase"] == "confirmationPending":
        state["phase"] = "dialogOpen"
    return state


def confirm(state):
    state = dict(state)
    if state["phase"] == "dialogOpen":
        state["phase"] = "commitAttempted"
        state["commitAttempts"] += 1
    return state


def cancel(state):
    state = dict(state)
    if state["phase"] == "dialogOpen":
        state["phase"] = "cancelled"
    return state


class GfxPresetOverwriteContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = editor_source_text()
        cls.makefile = (ROOT / "Makefile").read_text()

    def test_save_request_source(self):
        body = compact(c_body(self.source, "gfx_preset_save"))
        for token in (
                "if (!s_presetPath[0]) {",
                "gfx_preset_set_status(\"Save failed: enter a preset path\", 0);",
                "if (gfx_preset_file_exists(s_presetPath)) {",
                "s_presetOverwritePending = 1;",
                "gfx_preset_set_status(\"Confirm overwrite before saving this preset\", 0);",
                "return 0;",
                "return gfx_preset_save_commit(gfx);"):
            self.assertIn(compact(token), body)
        commit = compact(c_body(self.source, "gfx_preset_save_commit"))
        for token in ("gX_RendererGFX_Preset_Save_New(gfx, s_presetPath)",
                      "if (!gfx_cameras_preset_write(s_presetPath)) {",
                      "return 0;",
                      "gX_EditorDocument_ClearDirty(document)",
                      "gfx_preset_set_status(\"Preset saved\", 1)"):
            self.assertIn(compact(token), commit)

    def test_modal_source(self):
        for token in (
                'ImGui::BeginPopupModal("Confirm GFX preset overwrite"',
                'ImGui::Button("Overwrite preset")',
                "gfx_preset_save_commit(gfx);",
                "ImGui::CloseCurrentPopup();",
                'ImGui::Button("Cancel")'):
            self.assertIn(token, self.source)

    def test_existing_path_needs_explicit_confirmation(self):
        initial = {"phase": "idle", "commitAttempts": 0}
        self.assertEqual(save_request(initial, False, True), initial)
        pending = save_request(initial, True, True)
        self.assertEqual(pending["phase"], "confirmationPending")
        self.assertEqual(pending["commitAttempts"], 0)
        opened = show_dialog(pending)
        self.assertEqual(opened["phase"], "dialogOpen")
        self.assertEqual(cancel(opened)["commitAttempts"], 0)
        confirmed = confirm(opened)
        self.assertEqual(confirmed["phase"], "commitAttempted")
        self.assertEqual(confirmed["commitAttempts"], 1)
        self.assertEqual(confirm(confirmed)["commitAttempts"], 1)

    def test_new_path_commits_directly(self):
        state = save_request({"phase": "idle", "commitAttempts": 0},
                             True, False)
        self.assertEqual(state, {"phase": "commitAttempted",
                                 "commitAttempts": 1})

    def test_guard_is_wired(self):
        self.assertIn("test_gfx_preset_overwrite_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
