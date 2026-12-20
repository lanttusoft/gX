#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I257 — controls for explicit GUI-editor state-probe frame budgets.
#ai: GX-I259 — controls for deterministic action budgets and action witnesses.
from unittest import mock
import unittest

import gui_editor_check as check


UNDO_ACTIONS = (
    "1.0 move 73 143 200;1.5 click 73 143;"
    "2.5 move 172 10 200;2.9 click 172 10;"
    "3.4 move 190 32 200;3.8 click 190 32;"
    "4.5 move 150 143 200;4.9 click 150 143")
SHORTCUT_ACTIONS = (
    "1.0 move 73 143 200;1.5 click 73 143;"
    "2.5 key 90 0 1;3.5 move 150 143 200;4.0 click 150 143")
NUDGE_ACTIONS = (
    "1.0 move 500 450 200;2.0 key 262;"
    "3.0 move 150 143 200;3.4 click 150 143")


class GuiEditorFrameBudgetTests(unittest.TestCase):
    def test_state_probe_constants(self):
        self.assertEqual(check.STATE_FRAMES, 40)
        self.assertEqual(check.TOOLS_STATE_FRAMES, 60)
        self.assertEqual(check.TOUR_FRAMES, 90)
        self.assertEqual(check.ACTION_TAIL_FRAMES, 5)

    def test_action_frame_budgets(self):
        self.assertEqual(check.action_frame_budget(UNDO_ACTIONS), (354, 359))
        self.assertEqual(
            check.action_frame_budget(SHORTCUT_ACTIONS), (300, 305))
        self.assertEqual(check.action_frame_budget(NUDGE_ACTIONS), (264, 269))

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

    def test_actions_use_derived_shot_and_frame_budget(self):
        fake = mock.Mock(returncode=0, stdout="")
        with mock.patch.object(
                check.gate_profile, "run", return_value=fake) as scene:
            check.run_tools_actions(
                "tools.json", "/tmp/opencode/shots", UNDO_ACTIONS)
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "359")
        self.assertEqual(kwargs["env"]["GX_SHOT_FRAME"], "354")
        self.assertEqual(kwargs["env"]["GX_AI_INPUT"], UNDO_ACTIONS)
        self.assertEqual(kwargs["label"], "gui-editor-tools-actions")
        with mock.patch.object(
                check.gate_profile, "run", return_value=fake) as scene:
            check.run_tools_actions(
                "tools.json", "/tmp/opencode/shots", NUDGE_ACTIONS)
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "269")
        self.assertEqual(kwargs["env"]["GX_SHOT_FRAME"], "264")

    def test_action_witnesses_accept_expected_log(self):
        target = "/tmp/opencode/undo.json"
        log = (
            "Tools: duplicated element 1 -> 4\n"
            f"Tools: markup saved '{target}'\n")
        check.require_action_witnesses(log, target, "undo", duplicate=True)
        check.require_action_witnesses(
            f"Tools: markup saved '{target}'\n", target, "nudge")

    def test_action_witnesses_reject_missing_log(self):
        target = "/tmp/opencode/undo.json"
        with self.assertRaisesRegex(RuntimeError, "duplicate action witness"):
            check.require_action_witnesses(
                f"Tools: markup saved '{target}'\n", target, "undo",
                duplicate=True)
        with self.assertRaisesRegex(RuntimeError, "save action witness"):
            check.require_action_witnesses(
                "Tools: duplicated element 1 -> 4\n", target, "undo",
                duplicate=True)


if __name__ == "__main__":
    unittest.main()
