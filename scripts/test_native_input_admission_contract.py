#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I117 I2 — native keyboard/text and camera must consume one admission
#   snapshot; blocked binds and unclaimed character batches must not survive.
#   This is a source contract, not a substitute for the fake-device matrix.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
INPUT_C = ROOT / "src/input.c"
INPUT_H = ROOT / "src/input.h"
CAMERA_C = ROOT / "src/camera.c"
GUI_UPDATE = ROOT / "src/gui/update.c"
GUI_H = ROOT / "src/gui/gui.h"
ELEMENT_C = ROOT / "src/gui/element/element.c"
TEXTINPUT_C = ROOT / "src/gui/element/textinput.c"
MAKEFILE = ROOT / "Makefile"


class NativeInputAdmissionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.input_c = INPUT_C.read_text()
        cls.input_h = INPUT_H.read_text()
        cls.camera_c = CAMERA_C.read_text()
        cls.update_c = GUI_UPDATE.read_text()
        cls.gui_h = GUI_H.read_text()
        cls.element_c = ELEMENT_C.read_text()
        cls.textinput_c = TEXTINPUT_C.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_bind_and_camera_admission(self):
        self.assertIn("gameplayInputAllowed", self.input_h)
        self.assertIn("gX_Input_Neutralize_Binds", self.input_c)
        self.assertIn("else gX_Input_Neutralize_Binds();", self.input_c)
        self.assertIn("input.gameplayInputAllowed = updateBinds", self.input_c)
        self.assertIn("if (!input.gameplayInputAllowed) return;",
                      self.camera_c)

    def test_native_keyboard_and_text_share_snapshot(self):
        for field in ("nativeKeyboardAllowed", "nativeTextAllowed",
                      "nativeTextConsumed"):
            self.assertIn(field, self.gui_h)
            self.assertIn(field, self.update_c)
        self.assertIn("gui.nativeKeyboardAllowed =", self.update_c)
        self.assertIn("gui.nativeTextAllowed =", self.update_c)
        self.assertIn("if (!gui.nativeTextConsumed) "
                      "gX_Input_ClearCharQueue();", self.update_c)
        self.assertIn("&& gui.nativeKeyboardAllowed", self.element_c)
        self.assertIn("if (!gui.nativeTextAllowed", self.textinput_c)
        self.assertIn("gui.nativeTextConsumed = 1;", self.textinput_c)

    def test_printable_batch_precedes_commit(self):
        printable = self.textinput_c.index("while ((c = gX_GetCharPressed())")
        commit = self.textinput_c.index("ti->committed = true;", printable)
        self.assertLess(printable, commit)

    def test_shortcut_chords_do_not_queue_text(self):
        self.assertIn("shortcutDown", self.input_c)
        for key in ("LEFT_CONTROL", "RIGHT_CONTROL", "LEFT_ALT", "RIGHT_ALT",
                    "LEFT_SUPER", "RIGHT_SUPER"):
            self.assertIn(f"gX_KEY_{key}", self.input_c)
        self.assertIn("else\n            gX_Input_ClearCharQueue();",
                      self.input_c)

    def test_gate_is_wired(self):
        self.assertIn("test_native_input_admission_contract.py",
                      self.makefile)


if __name__ == "__main__":
    unittest.main()
