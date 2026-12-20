#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I256 — parser-level controls for the combined Default workspace and
#   tab-rectangle editor-host trace run.
import unittest

import editor_host_check as host


VALID = (
    "EDITOR_HOST: workspace=Default\n"
    "EDITOR_HOST: active=none\n"
    "EDITOR_HOST: tab=Sky x=10 y=0 w=100 h=30\n"
    "EDITOR_HOST: tab=World x=115 y=0 w=100 h=30\n"
    "EDITOR_HOST: tab=Models x=220 y=0 w=100 h=30\n")


class EditorHostTraceTests(unittest.TestCase):
    def test_valid_trace_passes_both_checks(self):
        host.validate_default_workspace(VALID)
        tabs = host.validate_tab_rects(VALID)
        self.assertEqual([tab[0] for tab in tabs], ["Sky", "World", "Models"])

    def test_missing_workspace_is_rejected(self):
        log = VALID.replace("EDITOR_HOST: workspace=Default\n", "")
        with self.assertRaisesRegex(RuntimeError, "was not applied"):
            host.validate_default_workspace(log)

    def test_unexpected_active_editor_is_rejected(self):
        log = VALID.replace("active=none", "active=Sky")
        with self.assertRaisesRegex(RuntimeError, "unexpectedly opened"):
            host.validate_default_workspace(log)

    def test_missing_tab_trace_is_rejected(self):
        log = VALID.replace("tab=Sky", "tab=Other")
        with self.assertRaisesRegex(RuntimeError, "trace missing"):
            host.validate_tab_rects(log)

    def test_too_few_tab_rects_are_rejected(self):
        log = (
            "EDITOR_HOST: tab=Sky x=10 y=0 w=100 h=30\n"
            "EDITOR_HOST: tab=World x=115 y=0 w=100 h=30\n")
        with self.assertRaisesRegex(RuntimeError, "rects missing"):
            host.validate_tab_rects(log)

    def test_wide_tab_is_rejected(self):
        log = VALID.replace("w=100", "w=201", 1)
        with self.assertRaisesRegex(RuntimeError, "too wide"):
            host.validate_tab_rects(log)

    def test_overlapping_tabs_are_rejected(self):
        log = VALID.replace("x=115", "x=105", 1)
        with self.assertRaisesRegex(RuntimeError, "overlaps"):
            host.validate_tab_rects(log)


if __name__ == "__main__":
    unittest.main()
