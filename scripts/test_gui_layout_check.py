#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: trace validity, template identity and 175%-tool-scale exclusion coverage
#   for the GUI layout gate.
import unittest

import gui_layout_check as layout


def line(canvas, text, truncated=0, overflow=1, element=1, name="unnamed"):
    return (
        f'GUITRACE: element canvas={canvas} element={element} name="{name}" '
        f'text="{text}" rect=16,14,260,20 visible=1 disabled=0 clickable=0 '
        f'focusable=0 textfit=242,21 wraps=0 truncated={truncated} '
        f'overflow={overflow} shrink=1.00 desc=""')


def header(template="SETTINGS", forced_name=None, forced_id=None,
           build_id=None, build_name="Template", elements=1):
    expected = layout.template_ids()[template]
    forced_name = template if forced_name is None else forced_name
    forced_id = expected if forced_id is None else forced_id
    build_id = expected if build_id is None else build_id
    return (
        f"GUI audit: forcing template '{forced_name}' (id {forced_id}) onto canvas 2\n"
        f'GUITRACE: canvas-build index=2 template={build_id} name="{build_name}" '
        f"elements={elements}\n")


def trace(template="SETTINGS", rows=None, **kwargs):
    if rows is None:
        rows = [line(2, template, truncated=0, overflow=0)]
    return header(template, **kwargs) + "\n".join(rows) + ("\n" if rows else "")


class LayoutFindingsTests(unittest.TestCase):
    def test_debug_canvas_overflow_is_ignored(self):
        log = trace(rows=[
            line(2, "SETTINGS", truncated=0, overflow=0),
            line(6, "debug display"),
        ])
        problems, allowed, _shrunk = layout.findings(log, "SETTINGS")
        self.assertEqual(problems, [])
        self.assertEqual(allowed, [])

    def test_template_overflow_is_reported(self):
        log = trace(rows=[line(2, "SETTINGS")])
        problems, _allowed, _shrunk = layout.findings(log, "SETTINGS")
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0]["overflow"])
        self.assertNotIn("error", problems[0])

    def test_template_truncation_is_reported(self):
        log = trace("ESCAPEMENU", rows=[
            line(2, "OPEN GFX", truncated=1, overflow=0)])
        problems, _allowed, _shrunk = layout.findings(log, "ESCAPEMENU")
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0]["truncated"])

    def test_valid_trace_passes(self):
        problems, allowed, _shrunk = layout.findings(trace(), "SETTINGS")
        self.assertEqual(problems, [])
        self.assertEqual(allowed, [])

    def test_empty_trace_fails(self):
        problems, _allowed, _shrunk = layout.findings("", "SETTINGS")
        self.assertTrue(any("missing force record" in p.get("error", "")
                            for p in problems))

    def test_malformed_element_record_fails(self):
        log = trace(rows=[
            line(2, "SETTINGS", truncated=0, overflow=0),
            'GUITRACE: element canvas=2 element=1 name="broken"',
        ])
        problems, _allowed, _shrunk = layout.findings(log, "SETTINGS")
        self.assertTrue(any("malformed element record" in p.get("error", "")
                            for p in problems))

    def test_malformed_build_record_fails(self):
        log = (header() + "GUITRACE: canvas-build index=2 broken\n" +
               line(2, "SETTINGS", truncated=0, overflow=0) + "\n")
        problems, _allowed, _shrunk = layout.findings(log, "SETTINGS")
        self.assertTrue(any("malformed canvas-build record" in p.get("error", "")
                            for p in problems))

    def test_wrong_template_trace_fails(self):
        log = trace("SETTINGS", rows=[
            line(2, "SETTINGS", truncated=0, overflow=0)],
            forced_name="ESCAPEMENU")
        problems, _allowed, _shrunk = layout.findings(log, "SETTINGS")
        self.assertTrue(any("wrong forced template" in p.get("error", "")
                            for p in problems))
        log = trace("SETTINGS", rows=[
            line(2, "SETTINGS", truncated=0, overflow=0)], build_id=7)
        problems, _allowed, _shrunk = layout.findings(log, "SETTINGS")
        self.assertTrue(any("canvas-build template" in p.get("error", "")
                            for p in problems))

    def test_missing_force_or_build_record_fails(self):
        row = line(2, "SETTINGS", truncated=0, overflow=0) + "\n"
        for log in (
                row,
                f"GUI audit: forcing template 'SETTINGS' (id 9) onto canvas 2\n{row}",
                f'GUITRACE: canvas-build index=2 template=9 name="Settings" elements=1\n{row}'):
            with self.subTest(log=log):
                problems, _allowed, _shrunk = layout.findings(log, "SETTINGS")
                self.assertTrue(problems)

    def test_minimum_template_rows_are_required(self):
        log = trace(rows=[line(0, "title")])
        problems, _allowed, _shrunk = layout.findings(log, "SETTINGS")
        self.assertTrue(any("canvas 2 has 0" in p.get("error", "")
                            for p in problems))

    def test_blank_fixture_is_explicitly_exempt(self):
        log = trace("SCENE", rows=[
            line(0, "title", truncated=0, overflow=0)], elements=0)
        problems, _allowed, _shrunk = layout.findings(log, "SCENE")
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
