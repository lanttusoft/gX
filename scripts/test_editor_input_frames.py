#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I255 — controls for deterministic editor-input frame budgets and the
#   run() default wiring.
import contextlib
from unittest import mock
import unittest

import editor_input_check as check


class EditorInputFrameBudgetTests(unittest.TestCase):
    def test_script_budget_uses_latest_timestamp(self):
        cases = (
            (None, 200),
            ("", 200),
            ("0.3 move 850 400 100; 0.5 wheel 1.0", 90),
            ("1.0 key 256", 120),
            ("1.0 key 256; 2.0 key 256", 180),
            ("1.2 move 290 30 100; 1.5 click 290 30", 150),
            ("0.5 key 299 1; 4.9 move 150 143 200", 200),
            ("1.0 key 256; 3.0 click 350 415", 200),
        )
        for script, expected in cases:
            with self.subTest(script=script):
                self.assertEqual(check.frames_for_script(script), expected)

    def test_last_seconds_ignores_malformed_segments(self):
        self.assertEqual(
            check.script_last_seconds("bad; 1.5 key 256; ; later"),
            1.5)
        self.assertEqual(check.script_last_seconds(None), 0.0)

    def test_run_uses_script_budget_when_frames_omitted(self):
        result = mock.Mock(stdout="")
        fake_env = contextlib.nullcontext()
        with mock.patch.object(
                check.audit, "engine_default_settings",
                return_value=fake_env):
            with mock.patch.object(
                    check.audit, "run_scene", return_value=result) as scene:
                check.editor("1.0 key 256")
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["frames"], 120)
        self.assertEqual(kwargs["shot_frame"], 180)

    def test_palette_budget_is_explicit(self):
        self.assertEqual(check.PALETTE_FRAMES, 60)
        self.assertEqual(check.frames_for_script(None), 200)

    def test_explicit_frames_override_script_budget(self):
        result = mock.Mock(stdout="")
        fake_env = contextlib.nullcontext()
        with mock.patch.object(
                check.audit, "engine_default_settings",
                return_value=fake_env):
            with mock.patch.object(
                    check.audit, "run_scene", return_value=result) as scene:
                check.run({"GX_AI_INPUT": "1.0 key 256"}, frames=40)
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["frames"], 40)


if __name__ == "__main__":
    unittest.main()
