#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I194 — pin the first gfx_editor module split and its compact cache.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
UI_HEADER = ROOT / "src/tools/gfx/gfx_editor_ui.h"
UI_SOURCE = ROOT / "src/tools/gfx/gfx_editor_ui.cpp"
OVERLAY_HEADER = ROOT / "src/tools/gfx/gfx_editor_overlay.h"
OVERLAY_SOURCE = ROOT / "src/tools/gfx/gfx_editor_overlay.cpp"
RAYMARCH_HEADER = ROOT / "src/tools/gfx/raymarch_panel.h"
RAYMARCH_SOURCE = ROOT / "src/tools/gfx/raymarch_panel.cpp"
RENDER_HEADER = ROOT / "src/tools/gfx/render_panel.h"
RENDER_SOURCE = ROOT / "src/tools/gfx/render_panel.cpp"
FX_HEADER = ROOT / "src/tools/gfx/fx_panel.h"
FX_SOURCE = ROOT / "src/tools/gfx/fx_panel.cpp"
LIGHTS_HEADER = ROOT / "src/tools/gfx/lights_panel.h"
LIGHTS_SOURCE = ROOT / "src/tools/gfx/lights_panel.cpp"
DEBUG_HEADER = ROOT / "src/tools/gfx/debug_panel.h"
DEBUG_SOURCE = ROOT / "src/tools/gfx/debug_panel.cpp"
ANIM_HEADER = ROOT / "src/tools/gfx/animation_panel.h"
ANIM_SOURCE = ROOT / "src/tools/gfx/animation_panel.cpp"
ORBIT_HEADER = ROOT / "src/tools/gfx/model_orbit_panel.h"
ORBIT_SOURCE = ROOT / "src/tools/gfx/model_orbit_panel.cpp"
MATERIAL_HEADER = ROOT / "src/tools/gfx/model_material_panel.h"
MATERIAL_SOURCE = ROOT / "src/tools/gfx/model_material_panel.cpp"
SURFACE_HEADER = ROOT / "src/tools/gfx/model_surface_panel.h"
SURFACE_SOURCE = ROOT / "src/tools/gfx/model_surface_panel.cpp"
OVERRIDES_HEADER = ROOT / "src/tools/gfx/model_overrides_panel.h"
OVERRIDES_SOURCE = ROOT / "src/tools/gfx/model_overrides_panel.cpp"
CREATE_HEADER = ROOT / "src/tools/gfx/scene_create_panel.h"
CREATE_SOURCE = ROOT / "src/tools/gfx/scene_create_panel.cpp"
DECALS_HEADER = ROOT / "src/tools/gfx/decals_panel.h"
DECALS_SOURCE = ROOT / "src/tools/gfx/decals_panel.cpp"
PREFABS_HEADER = ROOT / "src/tools/gfx/scene_prefabs_panel.h"
PREFABS_SOURCE = ROOT / "src/tools/gfx/scene_prefabs_panel.cpp"
PP_HEADER = ROOT / "src/tools/gfx/pp_panel.h"
PP_SOURCE = ROOT / "src/tools/gfx/pp_panel.cpp"
TEXTURE_HEADER = ROOT / "src/tools/gfx/texture_panel.h"
TEXTURE_SOURCE = ROOT / "src/tools/gfx/texture_panel.cpp"
MODEL_TEXT_HEADER = ROOT / "src/tools/gfx/model_text_panel.h"
MODEL_TEXT_SOURCE = ROOT / "src/tools/gfx/model_text_panel.cpp"
AUDIT_HEADER = ROOT / "src/tools/gfx/scene_audit.h"
AUDIT_SOURCE = ROOT / "src/tools/gfx/scene_audit.cpp"
INSPECTOR_HEADER = ROOT / "src/tools/gfx/model_inspector_panel.h"
INSPECTOR_SOURCE = ROOT / "src/tools/gfx/model_inspector_panel.cpp"
REFLECT_HEADER = ROOT / "src/tools/gfx/reflect_panel.h"
REFLECT_SOURCE = ROOT / "src/tools/gfx/reflect_panel.cpp"
CMAKE = ROOT / "CMakeLists.txt"


class GfxEditorUiSplit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.editor = EDITOR.read_text()
        cls.header = UI_HEADER.read_text()
        cls.source = UI_SOURCE.read_text()
        cls.overlay_header = OVERLAY_HEADER.read_text()
        cls.overlay_source = OVERLAY_SOURCE.read_text()
        cls.raymarch_header = RAYMARCH_HEADER.read_text()
        cls.raymarch_source = RAYMARCH_SOURCE.read_text()
        cls.render_header = RENDER_HEADER.read_text()
        cls.render_source = RENDER_SOURCE.read_text()
        cls.fx_header = FX_HEADER.read_text()
        cls.fx_source = FX_SOURCE.read_text()
        cls.lights_header = LIGHTS_HEADER.read_text()
        cls.lights_source = LIGHTS_SOURCE.read_text()
        cls.debug_header = DEBUG_HEADER.read_text()
        cls.debug_source = DEBUG_SOURCE.read_text()
        cls.anim_header = ANIM_HEADER.read_text()
        cls.anim_source = ANIM_SOURCE.read_text()
        cls.orbit_header = ORBIT_HEADER.read_text()
        cls.orbit_source = ORBIT_SOURCE.read_text()
        cls.material_header = MATERIAL_HEADER.read_text()
        cls.material_source = MATERIAL_SOURCE.read_text()
        cls.surface_header = SURFACE_HEADER.read_text()
        cls.surface_source = SURFACE_SOURCE.read_text()
        cls.overrides_header = OVERRIDES_HEADER.read_text()
        cls.overrides_source = OVERRIDES_SOURCE.read_text()
        cls.create_header = CREATE_HEADER.read_text()
        cls.create_source = CREATE_SOURCE.read_text()
        cls.decals_header = DECALS_HEADER.read_text()
        cls.decals_source = DECALS_SOURCE.read_text()
        cls.prefabs_header = PREFABS_HEADER.read_text()
        cls.prefabs_source = PREFABS_SOURCE.read_text()
        cls.pp_header = PP_HEADER.read_text()
        cls.pp_source = PP_SOURCE.read_text()
        cls.texture_header = TEXTURE_HEADER.read_text()
        cls.texture_source = TEXTURE_SOURCE.read_text()
        cls.model_text_header = MODEL_TEXT_HEADER.read_text()
        cls.model_text_source = MODEL_TEXT_SOURCE.read_text()
        cls.audit_header = AUDIT_HEADER.read_text()
        cls.audit_source = AUDIT_SOURCE.read_text()
        cls.inspector_header = INSPECTOR_HEADER.read_text()
        cls.inspector_source = INSPECTOR_SOURCE.read_text()
        cls.reflect_header = REFLECT_HEADER.read_text()
        cls.reflect_source = REFLECT_SOURCE.read_text()
        cls.cmake = CMAKE.read_text()
        cls.analyzer = (ROOT / "scripts/gfx_layout_analyzer.py").read_text()

    def test_gate_lives_in_its_own_unit(self):
        self.assertIn('#include "gfx_editor_ui.h"', self.editor)
        self.assertNotIn("gfx_ui_trace_ex(", self.editor)
        self.assertNotIn("GfxUiTraceRow", self.editor)
        for token in ("gfx_ui_section", "gfx_ui_domain_section",
                      "gfx_ui_domain_selector", "gfx_ui_lab",
                      "gfx_ui_level_selector"):
            self.assertIn(token, self.header)
            self.assertIn(token, self.source)
        self.assertIn("src/tools/gfx/gfx_editor_ui.cpp", self.cmake)

    def test_overlays_live_in_their_own_unit(self):
        self.assertIn('#include "gfx_editor_overlay.h"', self.editor)
        self.assertNotIn("static gX_I0 gfx_editor_shortcut_footer", self.editor)
        self.assertNotIn("static gX_I0 gfx_editor_guide(void)", self.editor)
        for token in ("GfxOverlayContext", "GfxLayoutMetrics",
                      "gfx_editor_guide_draw", "gfx_editor_guide_toggle",
                      "gfx_editor_footer_draw"):
            self.assertIn(token, self.overlay_header)
            self.assertIn(token, self.overlay_source)
        self.assertIn("src/tools/gfx/gfx_editor_overlay.cpp", self.cmake)
        self.assertIn("gfx_editor_layout_trace", self.overlay_header)
        self.assertIn("gfx_editor_layout_trace", self.overlay_source)
        self.assertNotIn("static gX_I0 gfx_editor_layout_trace", self.editor)
        self.assertIn("gfx_editor_palette_push", self.header)
        self.assertIn("gfx_editor_palette_push", self.source)
        self.assertNotIn("static gX_I32 gfx_editor_palette_push", self.editor)

    def test_raymarch_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "raymarch_panel.h"', self.editor)
        self.assertNotIn("gfx_raymarch_preset_list_release", self.editor)
        self.assertNotIn("s_rmPresetPath", self.editor)
        for token in ("gfx_editor_raymarch_panel", "GFX_RAYMARCH_BROWSE_TEX",
                      "GFX_RAYMARCH_BROWSE_SKYBOX"):
            self.assertIn(token, self.raymarch_header)
            self.assertIn(token, self.raymarch_source)
        self.assertIn("src/tools/gfx/raymarch_panel.cpp", self.cmake)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("raymarch_panel.cpp", sources)

    def test_render_lab_lives_in_its_own_unit(self):
        self.assertIn('#include "render_panel.h"', self.editor)
        self.assertNotIn("static gX_I0 gfx_look_panel", self.editor)
        self.assertNotIn("static gX_I0 gfx_quality_panel", self.editor)
        for token in ("gfx_editor_render_lab", "TextureScratch",
                      "BrowseDetail"):
            self.assertIn(token, self.render_header)
            self.assertIn(token, self.render_source)
        self.assertIn("src/tools/gfx/render_panel.cpp", self.cmake)
        self.assertIn("render_panel.cpp", self.analyzer)

    def test_fx_lab_lives_in_its_own_unit(self):
        self.assertIn('#include "fx_panel.h"', self.editor)
        self.assertNotIn("static gX_I0 gfx_bloom_panel", self.editor)
        self.assertNotIn("static gX_I0 gfx_fog_panel", self.editor)
        for token in ("gfx_editor_fx_lab", "ColorEdit", "TextDisabled"):
            self.assertIn(token, self.fx_header)
            self.assertIn(token, self.fx_source)
        self.assertIn("src/tools/gfx/fx_panel.cpp", self.cmake)
        self.assertIn("fx_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("fx_panel.cpp", sources)

    def test_lights_lab_lives_in_its_own_unit(self):
        self.assertIn('#include "lights_panel.h"', self.editor)
        self.assertNotIn("static gX_I0 gfx_lights_panel", self.editor)
        self.assertNotIn("static gX_I0 gfx_light_orbit_panel", self.editor)
        for token in ("gfx_editor_lights_lab", "GfxLightsPanelContext",
                      "SelectedLight", "BrowseCookie"):
            self.assertIn(token, self.lights_header)
            self.assertIn(token, self.lights_source)
        self.assertIn("src/tools/gfx/lights_panel.cpp", self.cmake)
        self.assertIn("lights_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("lights_panel.cpp", sources)

    def test_debug_lab_lives_in_its_own_unit(self):
        self.assertIn('#include "debug_panel.h"', self.editor)
        self.assertNotIn("static gX_I0 gfx_rhi_panel", self.editor)
        self.assertNotIn("static gX_I0 gfx_debug_panel", self.editor)
        for token in ("gfx_editor_debug_lab", "GfxDebugPanelContext",
                      "ModelAt", "EmitterAt"):
            self.assertIn(token, self.debug_header)
            self.assertIn(token, self.debug_source)
        self.assertIn("#ifndef GX_LEAN_RELEASE", self.debug_source)
        self.assertIn("src/tools/gfx/debug_panel.cpp", self.cmake)
        self.assertIn("debug_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("debug_panel.cpp", sources)

    def test_animation_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "animation_panel.h"', self.editor)
        self.assertNotIn("gfx_model_animation_timeline", self.editor)
        self.assertNotIn("gfx_model_animation_neighbor_key", self.editor)
        for token in ("gfx_editor_animation_panel",
                      "GfxAnimationPanelContext", "RigBone", "ItemRect"):
            self.assertIn(token, self.anim_header)
            self.assertIn(token, self.anim_source)
        self.assertIn("src/tools/gfx/animation_panel.cpp", self.cmake)
        self.assertIn("animation_panel.cpp", self.analyzer)
        self.assertIn("gfx_editor_rig_panel", self.anim_header)
        self.assertIn("gfx_editor_rig_panel", self.anim_source)
        self.assertNotIn("s_rigTracePath", self.editor)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("animation_panel.cpp", sources)

    def test_model_orbit_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "model_orbit_panel.h"', self.editor)
        self.assertNotIn("gfx_model_orbit_capture_center", self.editor)
        for token in ("gfx_editor_model_orbit_panel",
                      "GfxModelOrbitPanelContext", "SeedTangents", "MirrorIn"):
            self.assertIn(token, self.orbit_header)
            self.assertIn(token, self.orbit_source)
        self.assertIn("src/tools/gfx/model_orbit_panel.cpp", self.cmake)
        self.assertIn("model_orbit_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("model_orbit_panel.cpp", sources)

    def test_model_material_panels_live_in_their_own_unit(self):
        self.assertIn('#include "model_material_panel.h"', self.editor)
        self.assertNotIn("s_materialSearch[0] = 0", self.editor)
        for token in ("gfx_editor_model_material_browser",
                      "gfx_editor_model_map_tuning",
                      "gfx_editor_model_material_section",
                      "GfxModelMaterialPanelContext", "TextureCombo"):
            self.assertIn(token, self.material_header)
            self.assertIn(token, self.material_source)
        self.assertIn("src/tools/gfx/model_material_panel.cpp", self.cmake)
        self.assertIn("model_material_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("model_material_panel.cpp", sources)

    def test_model_surface_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "model_surface_panel.h"', self.editor)
        for token in ("gfx_editor_model_surface_panel",
                      "GfxModelSurfacePanelContext",
                      "ReflectionModeSet", "GenerateReflectionPlane"):
            self.assertIn(token, self.surface_header)
            self.assertIn(token, self.surface_source)
        self.assertIn("src/tools/gfx/model_surface_panel.cpp", self.cmake)
        self.assertIn("model_surface_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("model_surface_panel.cpp", sources)

    def test_model_overrides_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "model_overrides_panel.h"', self.editor)
        for token in ("gfx_editor_model_overrides_panel",
                      "GfxModelOverridesPanelContext",
                      "SelectedMaterialOverride", "AssetPopup"):
            self.assertIn(token, self.overrides_header)
            self.assertIn(token, self.overrides_source)
        self.assertIn("src/tools/gfx/model_overrides_panel.cpp", self.cmake)
        self.assertIn("model_overrides_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("model_overrides_panel.cpp", sources)

    def test_scene_create_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "scene_create_panel.h"', self.editor)
        self.assertNotIn("Add typed model path", self.editor)
        for token in ("gfx_editor_scene_create_panel",
                      "GfxSceneCreatePanelContext", "AddCamera",
                      "PrimitiveAdd"):
            self.assertIn(token, self.create_header)
            self.assertIn(token, self.create_source)
        self.assertIn("src/tools/gfx/scene_create_panel.cpp", self.cmake)
        self.assertIn("scene_create_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("scene_create_panel.cpp", sources)

    def test_scene_stats_live_in_the_debug_unit(self):
        self.assertIn("gfx_editor_scene_stats", self.debug_header)
        self.assertIn("gfx_editor_scene_stats", self.debug_source)
        self.assertNotIn("gX_Profiler_HistoryCopy", self.editor)

    def test_decals_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "decals_panel.h"', self.editor)
        self.assertNotIn("Bake decals##decal", self.editor)
        for token in ("gfx_editor_decals_panel", "GfxDecalsPanelContext",
                      "BakeName", "DecalBake"):
            self.assertIn(token, self.decals_header)
            self.assertIn(token, self.decals_source)
        self.assertIn("src/tools/gfx/decals_panel.cpp", self.cmake)
        self.assertIn("decals_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("decals_panel.cpp", sources)

    def test_prefab_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "scene_prefabs_panel.h"', self.editor)
        self.assertNotIn("Save selected as prefab", self.editor)
        for token in ("gfx_editor_scene_prefabs_panel",
                      "GfxScenePrefabsPanelContext",
                      "PrefabCapture", "TaggedModels"):
            self.assertIn(token, self.prefabs_header)
            self.assertIn(token, self.prefabs_source)
        self.assertIn("src/tools/gfx/scene_prefabs_panel.cpp", self.cmake)
        self.assertIn("scene_prefabs_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("scene_prefabs_panel.cpp", sources)

    def test_postprocess_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "pp_panel.h"', self.editor)
        self.assertNotIn("s_ppPresetPath", self.editor)
        for token in ("gfx_editor_pp_panel", "ColorEdit", "Basename"):
            self.assertIn(token, self.pp_header)
            self.assertIn(token, self.pp_source)
        self.assertIn("src/tools/gfx/pp_panel.cpp", self.cmake)
        self.assertIn("pp_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("pp_panel.cpp", sources)

    def test_texture_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "texture_panel.h"', self.editor)
        self.assertNotIn("s_texKind", self.editor)
        for token in ("gfx_editor_texture_panel", "GfxTexturePanelContext",
                      "MaterialBrushed", "Preview"):
            self.assertIn(token, self.texture_header)
            self.assertIn(token, self.texture_source)
        self.assertIn("src/tools/gfx/texture_panel.cpp", self.cmake)
        self.assertIn("texture_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("texture_panel.cpp", sources)

    def test_model_text_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "model_text_panel.h"', self.editor)
        self.assertNotIn("s_fontFiles", self.editor)
        self.assertNotIn("Detail maps (logo overlay)", self.editor)
        for token in ("gfx_editor_model_text_panel", "InjectDetailTexture",
                      "ColorEdit", "Basename"):
            self.assertIn(token, self.model_text_header)
            self.assertIn(token, self.model_text_source)
        self.assertIn("src/tools/gfx/model_text_panel.cpp", self.cmake)
        self.assertIn("model_text_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("model_text_panel.cpp", sources)

    def test_scene_audit_lives_in_its_own_unit(self):
        self.assertIn('#include "scene_audit.h"', self.editor)
        self.assertNotIn("GX_GFX_LIVE_AUDIT_MAX_FINDINGS", self.editor)
        for token in ("GfxSceneAuditContext", "gX_GFX_LiveAudit",
                      "gfx_editor_live_audit_run"):
            self.assertIn(token, self.audit_header)
            self.assertIn(token, self.audit_source)
        self.assertIn("src/tools/gfx/scene_audit.cpp", self.cmake)
        self.assertIn("scene_audit.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("scene_audit.cpp", sources)

    def test_model_inspector_lives_in_its_own_unit(self):
        self.assertIn('#include "model_inspector_panel.h"', self.editor)
        self.assertNotIn("Model inspector", self.editor)
        for token in ("gfx_editor_model_inspector_panel",
                      "GfxModelInspectorPanelContext",
                      "TranslateControls", "OrbitPanel"):
            self.assertIn(token, self.inspector_header)
            self.assertIn(token, self.inspector_source)
        self.assertIn("src/tools/gfx/model_inspector_panel.cpp", self.cmake)
        self.assertIn("model_inspector_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("model_inspector_panel.cpp", sources)

    def test_reflect_panel_lives_in_its_own_unit(self):
        self.assertIn('#include "reflect_panel.h"', self.editor)
        self.assertNotIn('CollapsingHeader("Reflect")', self.editor)
        for token in ("gfx_editor_reflect_panel", "SSRNormalBufferSet",
                      "TextDisabled"):
            self.assertIn(token, self.reflect_header)
            self.assertIn(token, self.reflect_source)
        self.assertIn("src/tools/gfx/reflect_panel.cpp", self.cmake)
        self.assertIn("reflect_panel.cpp", self.analyzer)
        sources = (ROOT / "scripts/gfx_editor_sources.py").read_text()
        self.assertIn("reflect_panel.cpp", sources)

    def test_trace_cache_is_compact(self):
        self.assertIn("gX_I16 level;", self.source)
        self.assertIn("gX_I16 domain;", self.source)
        self.assertIn("rows[96]", self.source)
        self.assertNotIn("gX_I32 level;\n    gX_I32 domain;", self.source)
        self.assertIn("GX_SETTINGS_UI_DOMAIN_COUNT", self.source)
