#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the Basic-mode gate: lab/section visibility,
#   advanced leakage rejection, layout trace parsing and static tier inventory.
"""Unit tests for the GFX editor Basic-mode gate."""

import unittest

import gfx_basic_mode_check as check
import gfx_layout_analyzer as hierarchy


LOG = '''
GFX_UI_LAB: level=Basic name=Models min=Basic visible=1
GFX_UI_LAB: level=Basic name=Sky min=Basic visible=1
GFX_UI_LAB: level=Basic name=World min=Basic visible=1
GFX_UI_LAB: level=Basic name=FX min=Basic visible=1
GFX_UI_LAB: level=Basic name=Lights min=Basic visible=1
GFX_UI_LAB: level=Basic name=Render min=Basic visible=1
GFX_UI_LAB: level=Basic name=Water min=Advanced visible=0
GFX_UI_LAB: level=Basic name=Ray min=Expert visible=0
GFX_UI_SECTION: level=Basic name=bloom min=Basic visible=1
GFX_UI_SECTION: level=Basic name=look min=Basic visible=1
GFX_UI_SECTION: level=Basic name=ssao min=Basic visible=1
GFX_UI_SECTION: level=Basic name=quality min=Basic visible=1
GFX_UI_SECTION: level=Basic name=reflection_basic min=Basic visible=1
GFX_UI_SECTION: level=Basic name=reflection_advanced min=Advanced visible=0
GFX_UI_SECTION: level=Basic name=reflect min=Advanced visible=0
GFX_LAYOUT: window=1024x768 scene=287 inspector=360 stage=377 viewport=1024 pick=1 buttons=1 preset=1 presetW=239/280 labs=1 rows=1 footer=1 353x42
'''


class BasicSurfaceTests(unittest.TestCase):
    def test_basic_surface_passes(self):
        parsed = check.parse(LOG)
        surface = check.validate_surface(parsed)
        self.assertEqual(surface["visible_labs"],
                         sorted(check.ESSENTIAL_LABS))
        self.assertIn("bloom", surface["visible_sections"])
        check.validate_layout(parsed, "basic")

    def test_visible_advanced_lab_is_rejected(self):
        parsed = check.parse(
            LOG.replace("name=Water min=Advanced visible=0",
                        "name=Water min=Advanced visible=1"))
        with self.assertRaisesRegex(RuntimeError, "advanced/expert surface"):
            check.validate_surface(parsed)

    def test_visible_advanced_section_is_rejected(self):
        parsed = check.parse(
            LOG.replace("name=reflect min=Advanced visible=0",
                        "name=reflect min=Advanced visible=1"))
        with self.assertRaisesRegex(RuntimeError, "advanced/expert surface"):
            check.validate_surface(parsed)

    def test_missing_essential_lab_and_section_are_rejected(self):
        parsed = check.parse(
            LOG.replace("name=Lights min=Basic visible=1",
                        "name=Lights min=Basic visible=0"))
        with self.assertRaisesRegex(RuntimeError, "essential basic lab"):
            check.validate_surface(parsed)
        parsed = check.parse(
            LOG.replace("name=bloom min=Basic visible=1",
                        "name=bloom min=Basic visible=0"))
        with self.assertRaisesRegex(RuntimeError, "essential basic section"):
            check.validate_surface(parsed)

    def test_basic_reflection_selector_is_required(self):
        parsed = check.parse(LOG)
        with self.assertRaisesRegex(RuntimeError, "selector was not drawn"):
            check.validate_reflection(parsed, LOG)
        log = LOG + "GFX_REFLECT_BASIC_MODE: rect=(1,2,3,4)\n"
        check.validate_reflection(check.parse(log), log)

    def test_advanced_reflection_matrix_is_rejected(self):
        parsed = check.parse(LOG)
        log = LOG + "GFX_REFLECT_BASIC_MODE: rect=(1,2,3,4)\n" \
            + "GFX_REFLECT_MODE: rect=(1,2,3,4)\n"
        with self.assertRaisesRegex(RuntimeError, "matrix"):
            check.validate_reflection(check.parse(log), log)

    def test_layout_rejects_clipping_and_tiny_stage(self):
        parsed = check.parse(LOG)
        parsed["layout"]["presetTextW"] = parsed["layout"]["presetFieldW"] + 1
        with self.assertRaisesRegex(RuntimeError, "preset path"):
            check.validate_layout(parsed, "basic")
        parsed = check.parse(LOG)
        parsed["layout"]["stage"] = 100
        with self.assertRaisesRegex(RuntimeError, "stage"):
            check.validate_layout(parsed, "basic")
        parsed = check.parse(LOG)
        parsed["layout"]["labs"] = 0
        with self.assertRaisesRegex(RuntimeError, "lab strip"):
            check.validate_layout(parsed, "basic")

    def test_missing_trace_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "no lab visibility"):
            check.validate_surface({"labs": [], "sections": [], "layout": None})
        parsed = check.parse(LOG)
        parsed["layout"] = None
        with self.assertRaisesRegex(RuntimeError, "GFX_LAYOUT"):
            check.validate_layout(parsed, "basic")


class BasicStaticTests(unittest.TestCase):
    def test_real_source_has_basic_and_advanced_inventory(self):
        report = hierarchy.analyze_source(
            hierarchy.DEFAULT_SOURCE.read_text(encoding="utf-8"),
            hierarchy.DEFAULT_SOURCE)
        totals = hierarchy.check_report(report)
        self.assertGreaterEqual(totals["tiers"].get("BASIC", 0), 20)
        self.assertGreater(totals["tiers"].get("ADVANCED", 0), 0)
        self.assertGreater(totals["tiers"].get("EXPERT", 0), 0)


if __name__ == "__main__":
    unittest.main()
