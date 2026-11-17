#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the per-domain detail gate: trace parsing,
#   global-level pinning and local visibility requirements.
"""Unit tests for the Materials/Lights domain-detail gate."""

import unittest
from unittest import mock

import gfx_ui_domains_check as check


LOG = '''
GFX_UI_SECTION: level=Basic name=texture_slots min=Advanced visible=1 domain=materials
GFX_UI_SECTION: level=Basic name=map_tuning min=Expert visible=1 domain=materials
GFX_UI_SECTION: level=Basic name=light_advanced min=Advanced visible=0 domain=lights
'''


class DomainTraceTests(unittest.TestCase):
    def test_parser_reads_domain_rows(self):
        rows = check.parse_rows(LOG)
        self.assertTrue(rows[("materials", "map_tuning")]["visible"])
        self.assertFalse(rows[("lights", "light_advanced")]["visible"])
        self.assertEqual(rows[("materials", "texture_slots")]["min"],
                         "Advanced")

    def test_require_rejects_missing_wrong_level_and_visibility(self):
        rows = check.parse_rows(LOG)
        with self.assertRaisesRegex(RuntimeError, "trace missing"):
            check.require(rows, "lights", "light_motion_path", False)
        with self.assertRaisesRegex(RuntimeError, "global level"):
            check.require(rows, "materials", "map_tuning", True, "Advanced")
        with self.assertRaisesRegex(RuntimeError, "visible="):
            check.require(rows, "lights", "light_advanced", True)

    def test_checks_validate_local_overrides_without_engine(self):
        def fake_run(tag, level, domain_env, settings_path=None):
            if tag == "materials-expert":
                return {
                    ("materials", "texture_slots"): {
                        "level": "Basic", "min": "Advanced", "visible": True},
                    ("materials", "material_overrides"): {
                        "level": "Basic", "min": "Advanced", "visible": True},
                    ("materials", "map_tuning"): {
                        "level": "Basic", "min": "Expert", "visible": True},
                    ("lights", "light_advanced"): {
                        "level": "Basic", "min": "Advanced", "visible": False},
                }
            if tag == "lights-expert":
                return {
                    ("materials", "texture_slots"): {
                        "level": "Basic", "min": "Advanced", "visible": False},
                    ("materials", "material_overrides"): {
                        "level": "Basic", "min": "Advanced", "visible": False},
                    ("materials", "map_tuning"): {
                        "level": "Basic", "min": "Expert", "visible": False},
                    ("lights", "light_advanced"): {
                        "level": "Basic", "min": "Advanced", "visible": True},
                }
            if tag == "loaded-overrides":
                return {
                    ("materials", "map_tuning"): {
                        "level": "Basic", "min": "Expert", "visible": True},
                    ("materials", "texture_slots"): {
                        "level": "Basic", "min": "Advanced", "visible": True},
                    ("lights", "light_advanced"): {
                        "level": "Basic", "min": "Advanced", "visible": True},
                }
            if tag == "inherit":
                return {
                    ("materials", "texture_slots"): {
                        "level": "Advanced", "min": "Advanced", "visible": True},
                    ("materials", "material_overrides"): {
                        "level": "Advanced", "min": "Advanced", "visible": True},
                    ("materials", "map_tuning"): {
                        "level": "Advanced", "min": "Expert", "visible": False},
                    ("lights", "light_advanced"): {
                        "level": "Advanced", "min": "Advanced", "visible": True},
                }
            raise AssertionError(tag)

        with mock.patch.object(check, "run", side_effect=fake_run):
            report = check.checks(check.BIN)
        self.assertTrue(report["materials-expert"]["map_tuning"])
        self.assertTrue(report["lights-expert"]["light_advanced"])
        self.assertEqual(report["inherit"]["materials"], "advanced")


if __name__ == "__main__":
    unittest.main()
