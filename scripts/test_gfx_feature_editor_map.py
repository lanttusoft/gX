#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the feature-to-editor correspondence map:
#   feature table parsing, schema/state joins, UI tier coverage and findings.
"""Unit tests for the feature → GFX editor map."""

import unittest

import gfx_feature_editor_map as feature_map


FEATURES = '''
typedef enum gX_RendererGFX_FeatureId {
    GX_GFX_FEATURE_SSR = 0,
    GX_GFX_FEATURE_TAA,
    GX_GFX_FEATURE_RAYMARCH,
    GX_GFX_FEATURE_COUNT
} gX_RendererGFX_FeatureId;

static gX_I1 feature_ssr(gX_RendererGFX *gfx) { return gfx->state.ENABLE_SSR ? 1 : 0; }
static gX_I1 feature_taa(gX_RendererGFX *gfx) { return gfx->state.ENABLE_TAA ? 1 : 0; }
static gX_I1 feature_raymarch(gX_RendererGFX *gfx) {
    (void)gfx;
    return getenv("GX_RAYMARCH") != NULL;
}

static const gX_RendererGFX_FeatureSpec gX_FeatureSpecs[GX_GFX_FEATURE_COUNT] = {
    {"ssr", "Screen-space reflections", feature_ssr, 0, 1, 1, 2, "ssr", "ssr.map"},
    {"taa", "Temporal AA", feature_taa, GX_FEATURE_BIT(GX_GFX_FEATURE_SSR), 1, 0, 1, "taa", "taa.history"},
    {"raymarch", "Raymarch renderer", feature_raymarch, 0, 1, 0, 2, "raymarch", "hdr.depth"},
};
'''

SCHEMA = '''
    GX_SCHEMA_BOOL("ENABLE_SSR", gX_RendererGFX_State, ENABLE_SSR),
    GX_SCHEMA_BOOL("ENABLE_TAA", gX_RendererGFX_State, ENABLE_TAA),
'''

EDITOR = '''
static gX_I0 gfx_ssr_panel(gX_RendererGFX *gfx) {
    gX_I1 basic = gfx_ui_section((const gX_I8 *)"ssr", GX_SETTINGS_UI_BASIC);
    if (!basic || !ImGui::CollapsingHeader("SSR")) return;
    gX_I1 on = gfx->state.ENABLE_SSR ? 1 : 0;
    if (ImGui::Checkbox("enable SSR", (bool *)&on)) gfx->state.ENABLE_SSR = on;
    ImGui::DragFloat("roughness cutoff", &gfx->ssr.cutoff, 0.01f, 0.0f, 1.0f);
}

static gX_I0 gfx_taa_panel(gX_RendererGFX *gfx) {
    gX_I1 advanced = gfx_ui_section((const gX_I8 *)"taa", GX_SETTINGS_UI_ADVANCED);
    if (!advanced || !ImGui::CollapsingHeader("TAA")) return;
    gX_I1 on = gfx->state.ENABLE_TAA ? 1 : 0;
    if (ImGui::Checkbox("TAA", (bool *)&on)) gfx->state.ENABLE_TAA = on;
}

static gX_I0 gfx_features_panel(gX_RendererGFX *gfx) {
    if (ImGui::CollapsingHeader("Features")) {
        for (gX_U32 i = 0; i < gX_RendererGFX_Feature_Count(); i++) {
            const gX_RendererGFX_FeatureInfo *info = gX_RendererGFX_Feature_InfoAt(i);
            bool enabled = gX_RendererGFX_Feature_IsEnabled(gfx, i) ? true : false;
            if (ImGui::Checkbox(info->label, &enabled))
                gX_RendererGFX_Feature_Set(gfx, i, enabled ? 1 : 0);
        }
    }
}
'''


class FeatureMapTests(unittest.TestCase):
    def build(self, features=FEATURES, schema=SCHEMA, editor=EDITOR):
        return feature_map.build_map(features, schema, editor, "<editor>")

    def test_feature_table_state_and_dependencies(self):
        report = self.build()
        features = {feature["id"]: feature for feature in report["features"]}
        self.assertEqual(features["ssr"]["state"], "ENABLE_SSR")
        self.assertEqual(features["ssr"]["presetKey"], "ENABLE_SSR")
        self.assertEqual(features["taa"]["dependsOn"],
                         ["GX_GFX_FEATURE_SSR"])
        self.assertTrue(features["raymarch"]["context"])

    def test_editor_refs_and_tiers(self):
        report = self.build()
        features = {feature["id"]: feature for feature in report["features"]}
        ssr_refs = features["ssr"]["editorRefs"]
        labels = {ref["control"] for ref in ssr_refs}
        self.assertIn("enable SSR", labels)
        self.assertTrue(features["ssr"]["basicExposed"])
        taa_refs = features["taa"]["editorRefs"]
        self.assertIn("TAA", {ref["control"] for ref in taa_refs})
        self.assertFalse(features["taa"]["basicExposed"])
        self.assertTrue(features["taa"]["advancedExposed"])
        self.assertTrue(features["raymarch"]["genericPanel"])
        self.assertFalse(features["raymarch"]["dedicated"])

    def test_missing_schema_state_is_rejected(self):
        report = self.build(schema="")
        errors = feature_map.validate(report)
        self.assertTrue(any("missing from schema" in error for error in errors))

    def test_duplicate_feature_id_is_rejected(self):
        duplicate = FEATURES.replace(
            '{"taa", "Temporal AA"',
            '{"ssr", "Temporal AA"')
        report = self.build(features=duplicate)
        self.assertIn("ssr", report["findings"]["duplicate_ids"])
        self.assertTrue(any("duplicate feature ids" in error
                            for error in feature_map.validate(report)))

    def test_shared_state_is_reported(self):
        shared = FEATURES.replace(
            'static gX_I1 feature_taa(gX_RendererGFX *gfx) { return gfx->state.ENABLE_TAA ? 1 : 0; }',
            'static gX_I1 feature_taa(gX_RendererGFX *gfx) { return gfx->state.ENABLE_SSR ? 1 : 0; }')
        report = self.build(features=shared)
        self.assertEqual(report["findings"]["duplicate_states"],
                         {"ENABLE_SSR": ["ssr", "taa"]})

    def test_markdown_is_deterministic_and_lists_tiers(self):
        report = self.build()
        first = feature_map.render_markdown(report)
        second = feature_map.render_markdown(report)
        self.assertEqual(first, second)
        self.assertIn("| Feature | Domain | State | Basic | Advanced | Expert |", first)
        self.assertIn("`ssr`", first)


class RealSourceTests(unittest.TestCase):
    def test_repository_map_has_no_parse_or_schema_gaps(self):
        report = feature_map.build_map(
            feature_map.DEFAULT_FEATURES.read_text(encoding="utf-8"),
            feature_map.DEFAULT_SCHEMA.read_text(encoding="utf-8"),
            feature_map.DEFAULT_EDITOR.read_text(encoding="utf-8"),
            str(feature_map.DEFAULT_EDITOR))
        errors = feature_map.validate(report)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(report["totals"]["features"], 22)
        self.assertGreaterEqual(report["totals"]["basic"], 1)
        self.assertGreaterEqual(report["totals"]["advanced"],
                                report["totals"]["features"])
        self.assertGreaterEqual(report["totals"]["expert"],
                                report["totals"]["features"])
        self.assertIsNotNone(report["genericPanel"])


if __name__ == "__main__":
    unittest.main()
