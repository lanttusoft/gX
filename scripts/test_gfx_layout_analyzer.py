#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the GFX editor hierarchy analyzer: section
#   parsing, tier blocks, guard headers, duplicate/ambiguous/long findings,
#   deterministic rendering and the real-source structural gate.
"""Unit tests for the GFX editor hierarchy analyzer."""

from pathlib import Path
import unittest

import gfx_layout_analyzer as analyzer


SYNTHETIC = r'''
static gX_I0 gfx_demo_panel(gX_RendererGFX *gfx) {
    gX_I1 basicVisible = gfx_ui_section((const gX_I8 *)"demo",
        GX_SETTINGS_UI_BASIC);
    gX_I1 detailVisible = gfx_ui_section((const gX_I8 *)"demo_detail",
        GX_SETTINGS_UI_ADVANCED);
    if (!basicVisible || !ImGui::CollapsingHeader("Demo")) return;
    ImGui::Checkbox("enabled", &a);
    ImGui::Checkbox("enabled", &b);
    ImGui::DragFloat("value", &value);
    // A comment with a brace { and a fake control ImGui::Checkbox("fake")
    const gX_I8 *text = "a string with } and { braces";
    if (detailVisible) {
        ImGui::SliderFloat("detail", &detail);
    }
    if (ImGui::CollapsingHeader("Advanced")) {
        ImGui::Button("this label is deliberately much longer than thirty two chars");
    }
}
static gX_I0 gfx_other_panel(gX_RendererGFX *gfx) {
    if (!ImGui::CollapsingHeader("Other")) return;
    ImGui::Checkbox("enabled", &c);
}
'''


DENSE = r'''
static gX_I0 gfx_dense_panel(gX_RendererGFX *gfx) {
    gX_I1 basicVisible = gfx_ui_section((const gX_I8 *)"dense",
        GX_SETTINGS_UI_BASIC);
    gX_I1 detailVisible = gfx_ui_section((const gX_I8 *)"dense_detail",
        GX_SETTINGS_UI_ADVANCED);
    if (!basicVisible) return;
    if (ImGui::CollapsingHeader("Dense basic")) {
        ImGui::Checkbox("a1", &a);
        ImGui::Checkbox("a2", &a);
        ImGui::Checkbox("a3", &a);
        ImGui::Checkbox("a4", &a);
        ImGui::Checkbox("a5", &a);
        ImGui::Checkbox("a6", &a);
        ImGui::Checkbox("a7", &a);
        ImGui::Checkbox("a8", &a);
    }
    if (detailVisible) {
        if (ImGui::CollapsingHeader("Dense advanced")) {
            ImGui::Checkbox("b1", &b);
            ImGui::Checkbox("b2", &b);
            ImGui::Checkbox("b3", &b);
            ImGui::Checkbox("b4", &b);
            ImGui::Checkbox("b5", &b);
            ImGui::Checkbox("b6", &b);
            ImGui::Checkbox("b7", &b);
            ImGui::Checkbox("b8", &b);
            ImGui::Checkbox("b9", &b);
        }
    }
}
'''


DOMAIN = r'''
static gX_I0 gfx_domain_panel(gX_RendererGFX *gfx) {
    gX_I1 detail = gfx_ui_domain_section(GX_SETTINGS_UI_DOMAIN_RENDER,
        (const gX_I8 *)"render_detail", GX_SETTINGS_UI_ADVANCED);
    if (!detail) return;
    if (ImGui::CollapsingHeader("Render detail")) {
        ImGui::Checkbox("enabled", &enabled);
    }
}
'''


class AnalyzerTests(unittest.TestCase):
    def test_panels_sections_controls_and_tiers(self):
        report = analyzer.analyze_source(SYNTHETIC, "synthetic")
        self.assertEqual(report["parse_errors"], [])
        self.assertGreaterEqual(report["totals"]["panels"], 2)
        demo = next(panel for panel in report["panels"]
                    if panel["label"] == "Demo")
        self.assertEqual(demo["tier"], "BASIC")
        labels = {control["label"] for control in demo["controls"]}
        self.assertIn("enabled", labels)
        self.assertIn("value", labels)
        self.assertGreaterEqual(report["totals"]["tiers"]["BASIC"], 2)
        self.assertEqual(report["totals"]["tiers"]["ADVANCED"], 1)
        self.assertTrue(any(section["label"] == "Advanced"
                            for section in demo["sections"]))

    def test_duplicate_ambiguous_and_long_labels(self):
        report = analyzer.analyze_source(SYNTHETIC, "synthetic")
        findings = report["findings"]
        self.assertEqual(len(findings["duplicate_labels"]), 1)
        self.assertEqual(findings["duplicate_labels"][0]["label"], "enabled")
        self.assertEqual(findings["ambiguous_labels"], [])
        self.assertEqual(len(findings["ambiguous_controls"]), 1)
        self.assertEqual(findings["ambiguous_controls"][0]["label"], "enabled")
        self.assertEqual(len(findings["long_labels"]), 1)
        self.assertGreater(findings["long_labels"][0]["length"], 32)

    def test_guard_headers_are_not_sections(self):
        report = analyzer.analyze_source(SYNTHETIC, "synthetic")
        labels = {section["label"] for panel in report["panels"]
                  for section in panel["sections"]}
        self.assertNotIn("Demo", labels)
        self.assertNotIn("Other", labels)

    def test_comments_and_strings_do_not_fake_controls(self):
        report = analyzer.analyze_source(SYNTHETIC, "synthetic")
        labels = [control["label"] for panel in report["panels"]
                  for control in panel["controls"]]
        self.assertNotIn("fake", labels)

    def test_json_and_markdown_are_deterministic(self):
        first = analyzer.analyze_source(SYNTHETIC, "synthetic")
        second = analyzer.analyze_source(SYNTHETIC, "synthetic")
        self.assertEqual(analyzer.render_json(first),
                         analyzer.render_json(second))
        text = analyzer.render_markdown(first)
        self.assertIn("GFX editor hierarchy analysis", text)
        self.assertIn("Demo", text)
        self.assertIn("Duplicate labels", text)

    def test_basic_section_widget_budget(self):
        report = analyzer.analyze_source(DENSE, "dense")
        violations = report["findings"]["basic_section_budget_violations"]
        self.assertEqual(len(violations), 1)
        self.assertEqual(violations[0]["section"], "Dense basic")
        self.assertEqual(violations[0]["controls"], 8)
        with self.assertRaisesRegex(RuntimeError, "Basic section budget"):
            analyzer.check_budget(report)
        advanced = [
            section for panel in report["panels"]
            for section in panel["sections"]
            if section["label"] == "Dense advanced"]
        self.assertEqual(len(advanced), 1)
        self.assertEqual(advanced[0]["tier"], "ADVANCED")

    def test_real_source_has_no_basic_budget_violations(self):
        report = analyzer.analyze_source(
            analyzer.DEFAULT_SOURCE.read_text(encoding="utf-8"),
            analyzer.DEFAULT_SOURCE)
        totals = analyzer.check_budget(report)
        self.assertEqual(totals["basic_budget_violations"], 0)
        text = analyzer.render_markdown(report)
        self.assertIn("Density (GX-I075)", text)

    def test_domain_sections_keep_tier_and_domain(self):
        report = analyzer.analyze_source(DOMAIN, "domain")
        panel = report["panels"][0]
        self.assertEqual(panel["domain"], "RENDER")
        section = panel["sections"][0]
        self.assertEqual(section["label"], "Render detail")
        self.assertEqual(section["tier"], "ADVANCED")
        self.assertEqual(section["domain"], "RENDER")
        self.assertEqual(section["controls"][0]["domain"], "RENDER")

    def test_unmatched_brace_is_reported(self):
        report = analyzer.analyze_source(
            'static gX_I0 gfx_broken_panel(gX_RendererGFX *gfx) {\n'
            '    if (ImGui::CollapsingHeader("Broken")) {\n', "broken")
        self.assertTrue(report["parse_errors"])
        with self.assertRaisesRegex(RuntimeError, "parse errors"):
            analyzer.check_report(report, 1, 1, 1)

    def test_real_source_passes_structural_gate(self):
        report = analyzer.analyze_source(
            analyzer.DEFAULT_SOURCE.read_text(encoding="utf-8"),
            analyzer.DEFAULT_SOURCE)
        totals = analyzer.check_report(report)
        self.assertGreaterEqual(totals["panels"], 20)
        self.assertGreaterEqual(totals["sections"], 30)
        self.assertGreaterEqual(totals["controls"], 250)
        self.assertGreater(totals["tiers"]["BASIC"], 0)
        self.assertGreater(totals["tiers"]["ADVANCED"], 0)


if __name__ == "__main__":
    unittest.main()
