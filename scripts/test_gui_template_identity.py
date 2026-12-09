#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I198 — the GUI matrix must prove the forced template reached the
#   canvas, not merely that a different rendered image changed enough pixels.

import unittest

import gui_audit


class TemplateIdentityTests(unittest.TestCase):
    NAME = "SETTINGS"

    def identity(self, log):
        return gui_audit.template_identity(log, self.NAME)

    def test_matching_force_and_make_pass(self):
        log = ("GUI audit: forcing template 'SETTINGS' (id 7) onto canvas 2\n"
               "GUI_CANVAS_MAKE: canvas=2 template=7 name=SETTINGS\n")
        ok, reason, identity = self.identity(log)
        self.assertTrue(ok, reason)
        self.assertEqual(identity, 7)

    def test_missing_force_record_fails(self):
        ok, reason, _ = self.identity(
            "GUI_CANVAS_MAKE: canvas=2 template=7 name=SETTINGS\n")
        self.assertFalse(ok)
        self.assertIn("force", reason)

    def test_missing_make_record_fails(self):
        ok, reason, _ = self.identity(
            "GUI audit: forcing template 'SETTINGS' (id 7) onto canvas 2\n")
        self.assertFalse(ok)
        self.assertIn("make", reason)

    def test_wrong_template_id_fails(self):
        ok, reason, _ = self.identity(
            "GUI audit: forcing template 'SETTINGS' (id 7) onto canvas 2\n"
            "GUI_CANVAS_MAKE: canvas=2 template=8 name=SETTINGS\n")
        self.assertFalse(ok)
        self.assertIn("ids", reason)

    def test_repeated_same_make_passes(self):
        log = ("GUI audit: forcing template 'SETTINGS' (id 7) onto canvas 2\n"
               "GUI_CANVAS_MAKE: canvas=2 template=7 name=SETTINGS\n"
               "GUI_CANVAS_MAKE: canvas=2 template=7 name=SETTINGS\n")
        ok, reason, _ = self.identity(log)
        self.assertTrue(ok, reason)

    def test_other_make_ids_fail(self):
        log = ("GUI audit: forcing template 'SETTINGS' (id 7) onto canvas 2\n"
               "GUI_CANVAS_MAKE: canvas=2 template=7 name=SETTINGS\n"
               "GUI_CANVAS_MAKE: canvas=2 template=8 name=SETTINGS\n")
        ok, reason, _ = self.identity(log)
        self.assertFalse(ok)
        self.assertIn("ids", reason)


if __name__ == "__main__":
    unittest.main()
