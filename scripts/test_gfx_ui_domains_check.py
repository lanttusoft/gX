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


class DomainSourceTests(unittest.TestCase):
    def test_domain_selectors_and_sections_are_wired(self):
        source = check.ROOT.joinpath(
            "src", "tools", "gfx", "gfx_editor.cpp").read_text(
                encoding="utf-8")
        self.assertIn(
            "gfx_ui_domain_selector(GX_SETTINGS_UI_DOMAIN_MATERIALS", source)
        self.assertIn(
            "gfx_ui_domain_selector(GX_SETTINGS_UI_DOMAIN_LIGHTS", source)
        for name in ("texture_slots", "map_tuning", "material_overrides"):
            self.assertIn(f'(const gX_I8 *)"{name}"', source)
        self.assertIn('(const gX_I8 *)"light_advanced"', source)
        self.assertIn('(const gX_I8 *)"light_motion_path"', source)
        self.assertIn("basicReflectionValues[] = {0, 1, 3, 6}", source)
        import re as _re
        self.assertRegex(
            source,
            r"gfx_ui_domain_section\(\s*GX_SETTINGS_UI_DOMAIN_MATERIALS,"
            r"\s*\(const gX_I8 \*\)\"reflection_advanced\"")
        self.assertIn("gX_RendererGFX_TAA_Reset(gfx)", source)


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
        def fake_run(tag, level, domain_env, settings_path=None, save=False):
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
                    ("materials", "reflection_advanced"): {
                        "level": "Basic", "min": "Advanced", "visible": True},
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
                    ("materials", "reflection_advanced"): {
                        "level": "Basic", "min": "Advanced", "visible": False},
                }
            if tag == "render-expert":
                return {
                    ("render", "quality_aux"): {
                        "level": "Basic", "min": "Expert", "visible": True},
                    ("render", "features"): {
                        "level": "Basic", "min": "Advanced", "visible": True},
                    ("render", "shader_tuning"): {
                        "level": "Basic", "min": "Expert", "visible": True},
                    ("materials", "map_tuning"): {
                        "level": "Basic", "min": "Expert", "visible": False},
                    ("lights", "light_advanced"): {
                        "level": "Basic", "min": "Advanced", "visible": False},
                }
            if tag == "loaded-overrides":
                return {
                    ("materials", "map_tuning"): {
                        "level": "Basic", "min": "Expert", "visible": True},
                    ("materials", "texture_slots"): {
                        "level": "Basic", "min": "Advanced", "visible": True},
                    ("lights", "light_advanced"): {
                        "level": "Basic", "min": "Advanced", "visible": True},
                    ("render", "quality_aux"): {
                        "level": "Basic", "min": "Expert", "visible": True},
                    ("materials", "reflection_advanced"): {
                        "level": "Basic", "min": "Advanced", "visible": True},
                }
            if tag == "save-roundtrip":
                return {}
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
                    ("render", "features"): {
                        "level": "Advanced", "min": "Advanced", "visible": True},
                    ("render", "quality_aux"): {
                        "level": "Advanced", "min": "Expert", "visible": False},
                    ("materials", "reflection_advanced"): {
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
