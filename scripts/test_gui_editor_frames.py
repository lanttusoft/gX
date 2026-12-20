#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I257 — controls for explicit GUI-editor state-probe frame budgets.
from unittest import mock
import unittest

import gui_editor_check as check


class GuiEditorFrameBudgetTests(unittest.TestCase):
    def test_budget_constants_preserve_tours_and_actions(self):
        self.assertEqual(check.STATE_FRAMES, 40)
        self.assertEqual(check.TOOLS_STATE_FRAMES, 60)
        self.assertEqual(check.TOUR_FRAMES, 90)
        self.assertEqual(check.ACTION_FRAMES, 400)
        self.assertEqual(check.ACTION_SHOT_FRAME, 395)

    def test_run_propagates_explicit_frames(self):
        fake = mock.Mock(returncode=0, stdout="")
        with mock.patch.object(
                check.gate_profile, "run", return_value=fake) as scene:
            log = check.run(
                "open-save", {"GX_TOOLS_SELECT": "1"},
                frames=check.STATE_FRAMES)
        self.assertEqual(log, "")
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "40")
        self.assertEqual(kwargs["label"], "gui-editor:open-save")

    def test_run_tools_propagates_explicit_frames(self):
        fake = mock.Mock(returncode=0, stdout="")
        with mock.patch.object(
                check.gate_profile, "run", return_value=fake) as scene:
            check.run_tools("tools-markup", frames=check.TOOLS_STATE_FRAMES)
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "60")
        self.assertEqual(kwargs["label"], "gui-editor-tools:tools-markup")

    def test_actions_keep_full_frame_and_shot_budget(self):
        fake = mock.Mock(returncode=0, stdout="")
        with mock.patch.object(
                check.gate_profile, "run", return_value=fake) as scene:
            check.run_tools_actions(
                "tools.json", "/tmp/opencode/shots",
                "1.0 click 1 2")
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "400")
        self.assertEqual(kwargs["env"]["GX_SHOT_FRAME"], "395")
        self.assertEqual(kwargs["env"]["GX_AI_INPUT"], "1.0 click 1 2")
        self.assertEqual(kwargs["label"], "gui-editor-tools-actions")


if __name__ == "__main__":
    unittest.main()
