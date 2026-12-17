#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I210 — the preset and sidecar loaders share one material-override
#   child table; their parent policies and loader behavior stay independent.
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_H = (ROOT / "src/renderer/gfx/schema.h").read_text()
SCHEMA_C = (ROOT / "src/renderer/gfx/schema.c").read_text()
MODEL = (ROOT / "src/renderer/gfx/model.c").read_text()


class MaterialSchemaContract(unittest.TestCase):
    def test_one_child_table_is_shared(self):
        self.assertIn("#define GX_MATERIAL_OVERRIDE_FIELD_COUNT 12", SCHEMA_H)
        self.assertIn(
            "extern gX_SchemaField gX_materialOverrideFields"
            "[GX_MATERIAL_OVERRIDE_FIELD_COUNT];", SCHEMA_H)
        self.assertEqual(SCHEMA_C.count(
            "gX_SchemaField gX_materialOverrideFields"
            "[GX_MATERIAL_OVERRIDE_FIELD_COUNT] = {"), 1)
        self.assertIn(
            "_Static_assert(sizeof(gX_materialOverrideFields)", SCHEMA_C)
        self.assertNotIn(
            "gX_SchemaField gX_materialOverrideFields[", MODEL)
        self.assertIn(
            "gX_materialOverrideFields, GX_MATERIAL_OVERRIDE_FIELD_COUNT",
            MODEL)

    #ai: assigning an override map must re-enable the matching authored has*Map gate.
    def test_override_map_assignment_reenables_the_authored_gate(self):
        editor = (ROOT / "src/tools/gfx/gfx_editor.cpp").read_text()
        start = editor.index("static gX_I1 gfx_material_override_map_assign")
        end = editor.index("static gX_I0 gfx_asset_browser_open_material_map", start)
        body = editor[start:end]
        resolve = body.index("gX_RendererGFX_Model_MaterialOverridesResolve(model)")
        mark = body.index("gfx_model_map_mark_present(model", resolve)
        self.assertGreater(mark, resolve)
        self.assertIn("entry->emissiveMapID : entry->albedoMapID", body)
        self.assertIn("gX_MATERIAL_MAP_EMISSION : gX_MATERIAL_MAP_ALBEDO", body)

    def test_material_asset_apply_preserves_map_enablement(self):
        panel = (ROOT / "src/tools/gfx/model_overrides_panel.cpp").read_text()
        start = panel.index('if (ImGui::Button("Load and apply asset"))')
        end = panel.index('s_assetPopup(assetTarget);', start)
        body = panel[start:end]
        for token in ("assetTarget->albedoMap[0]", "hasAlbedoMap = 1",
                      "assetTarget->emissiveMap[0]", "hasEmissiveMap = 1"):
            self.assertIn(token, body)

    def test_both_loaders_keep_their_own_parent_policy(self):
        self.assertIn(
            'GX_SCHEMA_ARRAY_OBJECT("materials"', MODEL)
        self.assertIn(
            'GX_SCHEMA_HEAP("materialOverrides"', SCHEMA_C)
        for key in ('"material"', '"terrainBlend"',
                    '"terrainDetailScale"'):
            self.assertIn(key, SCHEMA_C)


if __name__ == "__main__":
    unittest.main()
