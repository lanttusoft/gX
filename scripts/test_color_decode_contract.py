#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I112 C1 — glTF color/data interpretation, opt-in schema and exact IEC
#   sRGB known answers. CPU-only; the GPU color-decode gate is separate.

from pathlib import Path
import subprocess
import tempfile
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
COLOR_H = ROOT / "src/renderer/gfx/color_decode.h"
TEXTURE_C = ROOT / "src/renderer/gfx/texture.c"
MAIN_LOAD = ROOT / "src/main_load.c"
COLOR_GATE = ROOT / "scripts/gfx_color_decode_check.py"
MODEL_C = ROOT / "src/renderer/gfx/model.c"
GLB_LOADER_C = ROOT / "src/renderer/gfx/glb_loader.c"
GLB_LOADER_H = ROOT / "src/renderer/gfx/glb_loader.h"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
RHI_ENUMS = ROOT / "src/rhi/rhi_enums.h"
RHI_TEX = ROOT / "src/rhi/rhi_tex.c"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"
CONTRACT = ROOT / "docs/gfx_pipeline_contract.md"
API = ROOT / "docs/api_reference.md"


class ColorDecodeContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.color_h = COLOR_H.read_text()
        cls.texture = TEXTURE_C.read_text()
        cls.main_load = MAIN_LOAD.read_text()
        cls.color_gate = COLOR_GATE.read_text()
        cls.model = MODEL_C.read_text()
        cls.glb_loader = GLB_LOADER_C.read_text()
        cls.glb_loader_h = GLB_LOADER_H.read_text()
        cls.schema = SCHEMA.read_text()
        cls.editor = editor_source_text()
        cls.rhi_enums = RHI_ENUMS.read_text()
        cls.rhi_tex = RHI_TEX.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()
        cls.contract = CONTRACT.read_text()
        cls.api = API.read_text()

    def test_cpu_known_answers_and_role_matrix(self):
        source = r'''
#include <assert.h>
#include <math.h>
#include "src/renderer/gfx/color_decode.h"
#include "src/rhi/rhi_enums.h"
#include "src/gxmath/convert.h"
int main(void) {
    assert(gX_RendererGFX_Texture_MapUsesColorDecode(gX_MATERIAL_MAP_ALBEDO));
    assert(gX_RendererGFX_Texture_MapUsesColorDecode(gX_MATERIAL_MAP_EMISSION));
    const int dataMaps[] = {
        gX_MATERIAL_MAP_METALNESS, gX_MATERIAL_MAP_NORMAL,
        gX_MATERIAL_MAP_ROUGHNESS, gX_MATERIAL_MAP_OCCLUSION,
        gX_MATERIAL_MAP_HEIGHT, gX_MATERIAL_MAP_CUBEMAP,
        gX_MATERIAL_MAP_IRRADIANCE, gX_MATERIAL_MAP_PREFILTER,
        gX_MATERIAL_MAP_BRDF};
    for (unsigned i = 0; i < sizeof(dataMaps) / sizeof(dataMaps[0]); i++)
        assert(!gX_RendererGFX_Texture_MapUsesColorDecode(dataMaps[i]));
    assert(gX_RHI_SRGB8_ALPHA8 == 0x8C43);
    assert(fabsf(gX_F32_Convert_SRGB2Linear(0.0f)) < 1e-7f);
    assert(fabsf(gX_F32_Convert_SRGB2Linear(1.0f) - 1.0f) < 1e-6f);
    assert(fabsf(gX_F32_Convert_SRGB2Linear(128.0f / 255.0f)
        - 0.215860531f) < 2e-6f);
    assert(fabsf(gX_F32_Convert_Linear2SRGB(0.215860531f)
        - 128.0f / 255.0f) < 2e-6f);
    assert(fabsf(gX_F32_Convert_Linear2SRGB(1.0f) - 1.0f) < 1e-6f);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="color_decode_",
                                         dir="/tmp/opencode") as folder:
            binary = Path(folder) / "color_decode"
            result = subprocess.run(
                ["cc", "-std=c99", "-O2", "-I", str(ROOT), "-x", "c", "-",
                 str(ROOT / "src/gxmath/convert.c"), "-lm", "-o", str(binary)],
                input=source, text=True, capture_output=True, check=False)
            if result.returncode != 0:
                self.fail(result.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True,
                                 check=False)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_decoder_uses_srgb_storage_and_preserves_state(self):
        for needle in ("gX_RHI_SRGB8_ALPHA8", "gX_Image_LoadFromTexture",
                       "gX_RHI_Tex_GetParam", "gX_RHI_Tex_GenMipmap",
                       "gX_RHI_Tex_UnitInit"):
            self.assertIn(needle, self.texture)
        self.assertGreaterEqual(self.texture.count("gX_RHI_Tex_GetParam"), 4)
        self.assertIn("gX_RHI_SRGB8_ALPHA8", self.rhi_tex)
        self.assertIn("gX_RHI_SRGB8_ALPHA8", self.rhi_enums)

    def test_srgb_clone_allocates_real_levels(self):
        self.assertIn("gX_RHI_Tex_Create2D_ImmutableLevels", self.texture)
        self.assertIn("GX_T_SRGB_MIP_FAIL", self.texture)
        self.assertIn("TEXTURE_SRGB_PROBE", self.main_load)
        for token in ("srgb_mip_probe", "GX_TEXTURE_PROBE_SRGB",
                      "declared=(\\d+)", "rejected_min",
                      "GLTF_SRGB_MIPS"):
            self.assertIn(token, self.color_gate)

    def test_gltf_image_uri_predicate_rejects_escapes(self):
        model = (ROOT / "external/raylib/src/rmodels.c").read_text()
        self.assertIn("glTF image URI escapes model directory", model)
        self.assertIn("IsSafeGLTFImageURI(cgltfImage->uri)", model)
        start = model.index("static bool IsSafeGLTFImageURI")
        end = model.index("\n}\n", start) + 3
        harness = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
""" + model[start:end] + r"""
int main(void) {
    assert(IsSafeGLTFImageURI("secret.png"));
    assert(IsSafeGLTFImageURI("sub/secret.png"));
    assert(IsSafeGLTFImageURI("a\\b.png"));
    assert(IsSafeGLTFImageURI("..hidden.png"));
    assert(!IsSafeGLTFImageURI("../secret.png"));
    assert(!IsSafeGLTFImageURI("a/../../secret.png"));
    assert(!IsSafeGLTFImageURI("..\\secret.png"));
    assert(!IsSafeGLTFImageURI("/abs.png"));
    assert(!IsSafeGLTFImageURI("\\abs.png"));
    assert(!IsSafeGLTFImageURI("C:/secret.png"));
    assert(!IsSafeGLTFImageURI("http://host/secret.png"));
    assert(!IsSafeGLTFImageURI(""));
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="gltf_uri_",
                                         dir="/tmp/opencode") as folder:
            binary = Path(folder) / "gltf_uri"
            result = subprocess.run(
                ["cc", "-std=c99", "-O2", "-x", "c", "-", "-o", str(binary)],
                input=harness, text=True, capture_output=True, check=False)
            if result.returncode != 0:
                self.fail(result.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True,
                                 check=False)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_gltf_image_uris_are_canonically_confined(self):
        model = (ROOT / "src/renderer/gfx/model.c").read_text()
        loader = (ROOT / "src/renderer/gfx/glb_loader.c").read_text()
        for token in ("gX_RendererGFX_GLB_ValidateImageConfinement",
                      "GLTF_CONFINEMENT", "gX_Platform_RealPath",
                      "glb_path_within_root", "data->buffers_count",
                      "cannot parse"):
            self.assertIn(token, loader)
        for token in ("gfx_model_resolve_load_path",
                      "gX_Path_GuestFallback",
                      "external asset escapes model directory",
                      "guest asset escapes model directory"):
            self.assertIn(token, model)
        gate = self.color_gate
        for token in ("confinement_case", "confinement_symlink",
                      "symlink glTF image escape", "confinement_lexical"):
            self.assertIn(token, gate)

    #ai: GX-I243 — confinement rejects truncation and canonicalization errors.
    def test_gltf_confinement_fails_closed(self):
        loader = self.glb_loader
        self.assertIn("#include <errno.h>", loader)
        for token in (
                "rootLength < 0 || (size_t)rootLength >= sizeof(root)",
                "GLTF_CONFINEMENT: model path too long",
                "GLTF_CONFINEMENT: cannot resolve model directory",
                "joinedLength < 0 || (size_t)joinedLength >= sizeof(joined)",
                "GLTF_CONFINEMENT: %s uri='%s' path too long",
                "errno = 0;",
                "errno == ENOENT || errno == ENOTDIR",
                "GLTF_CONFINEMENT: cannot resolve %s uri='%s'",
                "— failing closed"):
            self.assertIn(token, loader)
        root_fail = loader.index(
            "gX_Platform_RealPath(root, rootReal, sizeof(rootReal))")
        root_block = loader[root_fail:loader.index("gX_I1 safe = 1", root_fail)]
        self.assertIn("return 0;", root_block)
        self.assertNotIn("return 1;", root_block)
        sidecar_fail = loader.index(
            "gX_Platform_RealPath(joined, real, sizeof(real))")
        sidecar_block = loader[
            sidecar_fail:loader.index("glb_path_within_root(real", sidecar_fail)]
        self.assertIn("if (errno == ENOENT || errno == ENOTDIR)", sidecar_block)
        self.assertIn("continue;", sidecar_block)
        self.assertIn("safe = 0;", sidecar_block)

    #ai: GX-I243 — helper boundary handles root and trailing-separator cases.
    def test_gltf_path_root_boundary_helper(self):
        source = self.glb_loader
        start = source.index("static gX_I1 glb_path_within_root")
        end = source.index("\n}\n", start) + 3
        harness = r"""
#include <assert.h>
#include <string.h>
typedef char gX_I8;
typedef signed char gX_I1;
""" + source[start:end] + r"""
int main(void) {
    assert(glb_path_within_root("/tmp/a/model.png", "/tmp/a"));
    assert(glb_path_within_root("/tmp/a", "/tmp/a"));
    assert(!glb_path_within_root("/tmp/ab/model.png", "/tmp/a"));
    assert(glb_path_within_root("/etc/file", "/"));
    assert(glb_path_within_root("C:\\work\\file.png", "C:\\work"));
    assert(glb_path_within_root("C:\\work\\file.png", "C:\\"));
    assert(!glb_path_within_root("C:\\workshop\\file.png", "C:\\work"));
    assert(!glb_path_within_root(NULL, "/tmp"));
    assert(!glb_path_within_root("/tmp/a", ""));
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="gltf_root_",
                                         dir="/tmp/opencode") as folder:
            binary = Path(folder) / "gltf_root"
            result = subprocess.run(
                ["cc", "-std=c99", "-O2", "-x", "c", "-", "-o", str(binary)],
                input=harness, text=True, capture_output=True, check=False)
            if result.returncode != 0:
                self.fail(result.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True,
                                 check=False)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_glb_map_scale_metadata_is_dynamic(self):
        for token in ("gX_RendererGFX_GLB_Material *materials;",
                      "gX_RendererGFX_GLB_Node *nodes;",
                      "gX_I32 *lightIndices;"):
            self.assertIn(token, self.glb_loader_h)
        for token in ("GX_GLB_MAX_MATERIALS", "GX_GLB_MAX_NODES",
                      "lightIndices[8]"):
            self.assertNotIn(token, self.glb_loader_h)
        for token in ("glb->materialCount = glb->sourceMaterialCount;",
                      "glb->nodeCount = (gX_I32)data->nodes_count;",
                      "glb->lightIndices = calloc((size_t)LightCap",
                      "GX_GFX_MAX_SHADE_LIGHTS",
                      "free(data->materials);",
                      "free(data->nodes);",
                      "free(data->lightIndices);",
                      "GLB: light budget eligible=%d vacancies=%d "
                      "shaderLimit=%d created=%d source=%zu",
                      "cgltf_validate(data)",
                      "l->ownerUid = model->uid;",
                      "skipped %d directional lights",
                      "skipped %d point/spot lights over the %d-slot upload budget",
                      "glb_apply_environment_sun(data, gfx, model, glb)",
                      "environment sun ambiguous across %d directional lights",
                      "environment sun applied from %d equivalent directionals",
                      "gX_RendererGFX_GLB_UpdateModelLights(gfx, model)",
                      "lightBasePos", "lightBaseDir",
                      "GLB_TRS: model=%s lights=%d"):
            self.assertIn(token, self.glb_loader)
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        self.assertIn("gX_RendererGFX_GLB_UpdateModelLights(gfx, attachedModel)",
                      update)
        self.assertIn("glbEnvironmentSun", self.schema)
        self.assertIn("model->params.glbEnvironmentSun = false;", self.model)
        self.assertIn("glbEnvironmentSun", self.editor)
        self.assertIn("ownerUid != model->uid", self.model)
        self.assertIn("model->loadedPath[0]", self.model)
        self.assertIn("gX_I32 Removed = 0;", self.model)
        self.assertIn("savedSunDir", self.model)
        self.assertIn("restored scene sun", self.model)
        self.assertIn("gfx_authored_lights_to_obj", self.schema)
        self.assertIn("Light->ownerUid != 0", self.schema)
        self.assertIn("GX_GFX_PRESET_SAVE_FRAME", self.editor)
        self.assertIn(
            "for (gX_I32 li = 0; li < model->glbData->lightCount; li++)",
            self.model)
        self.assertNotIn(
            "li < model->glbData->lightCount && li < 8", self.model)
        for token in ("map_metadata_case", "map_cycle_case",
                      "environment_sun_ambiguous_case",
                      "map_padding_nodes", "map_light_count",
                      "map_directional_count", "map_directional_mixed",
                      "map_cycle_nodes", "owned_unused_175",
                      "GLB: light 39 'map_light_39'",
                      "GLB: environment sun applied",
                      "environment sun ambiguous",
                      "model_trs_case", "GX_GLB_TRS_TRACE",
                      "GLB_TRS: model=",
                      "emissive_roundtrip_case", "panel_emissive",
                      "file-derived emission leaked into saved model params",
                      "differs from fresh",
                      "GLB: restored scene sun for",
                      "GFX_GLB_OWNER_TEST: PASS"):
            self.assertIn(token, self.color_gate)
        for token in (
                "gfx_models_reset_derived_emission",
                'json_object_object_add(Params, "emissiveFactor"',
                'json_object_object_add(Params, "emissiveColor"'):
            self.assertIn(token, self.schema)
        for token in (
                "model->params.emissiveColor.r == FileColor.r",
                "model->params.emissiveFromFile = 1;",
                "derived file emission must not persist as authored"):
            self.assertIn(token, self.glb_loader)

    def test_model_gate_is_opt_in_and_role_scoped(self):
        self.assertIn(
            "model->params.gltfColorDecode && gfx_model_path_is_gltf(model->path)",
            self.model)
        self.assertIn("gX_RendererGFX_Texture_MapUsesColorDecode(mapIndex)",
                      self.model)
        self.assertIn("gfx_model_texture_referenced(model, sourceIDs[si])",
                      self.model)
        self.assertIn("model->decodedTextureIDs", self.model)
        self.assertIn("model->decodedTextureCount", self.model)
        self.assertIn("gX_Texture_Unload(decoded);", self.model)
        self.assertIn("GX_SCHEMA_BOOL_DEF(\"gltfColorDecode\"",
                      self.schema)
        self.assertIn("gltfColorDecode, 0)", self.schema)
        self.assertIn("model->params.gltfColorDecode = false;", self.model)
        self.assertIn("\"glTF color decode\"", self.editor)
        self.assertIn("s_modelReload(gfx, model);", self.editor)

    def test_source_map_dynamic_preview_label_and_recipe(self):
        for token in ("GLB: lighting=dynamic-preview lightmapUV2=%s "
                      "staticLightmap=%s",
                      "cgltf_attribute_type_texcoord",
                      "attr->index == 1",
                      "glb->hasLightmapUV2 = HasLightmapUV2;"):
            self.assertIn(token, self.glb_loader)
        self.assertIn("gX_I1  hasLightmapUV2;", self.glb_loader_h)
        surface = (ROOT / "src/tools/gfx/model_surface_panel.cpp").read_text()
        for token in ("Lighting: dynamic preview",
                      "Lighting: dynamic preview + static lightmap configured",
                      "model->glbData->hasLightmapUV2"):
            self.assertIn(token, surface)
        doc = (ROOT / "docs/source_map_viewing.md").read_text()
        api = (ROOT / "docs/api_reference.md").read_text()
        for token in ("dynamic preview", "TEXCOORD_1", "glbEnvironmentSun",
                      "intensity / 100", "slots `0..31`", "slots `0..63`",
                      "ENABLE_VOLUME_FOG", "AABB contains the light"):
            self.assertIn(token, doc)
        for token in ("source_map_viewing.md",
                      "lighting=dynamic-preview lightmapUV2=yes|no",
                      "staticLightmap=yes|no",
                      "addressable shader slots"):
            self.assertIn(token, api)
        for token in ("preview_label_case", "map_lightmap_uv2",
                      "GLB: lighting=dynamic-preview lightmapUV2=no "
                      "staticLightmap=no",
                      "GLB: lighting=dynamic-preview lightmapUV2=yes "
                      "staticLightmap=no"):
            self.assertIn(token, self.color_gate)

    def test_imported_light_promotion_persists_authored_edits(self):
        light_h = (ROOT / "src/renderer/gfx/light.h").read_text()
        light_c = (ROOT / "src/renderer/gfx/light.c").read_text()
        self.assertIn("gX_RendererGFX_Light_Promote", light_h)
        self.assertIn("gX_RendererGFX_Light_RestoreOwner", light_h)
        self.assertIn("light->ownerUid = 0;", light_c)
        self.assertIn("gfx_light_set_source_mask", light_c)
        self.assertIn("glbSuppressedLights", light_c)
        panel = (ROOT / "src/tools/gfx/lights_panel.cpp").read_text()
        for token in ("Promote to authored light",
                      "Imported light: follows model TRS",
                      "Editing or promoting it replaces that source on reload.",
                      "gX_RendererGFX_Light_Promote(gfx, l);"):
            self.assertIn(token, panel)
        self.assertNotIn("lightBefore", panel)
        editor = (ROOT / "src/tools/gfx/gfx_editor.cpp").read_text()
        for token in ("lightWatchBefore", "lightWatchActive",
                      "lightWatchSlot", "lightWatchOwner",
                      "gX_RendererGFX_Light_Promote(gfx, watchNow);",
                      "gfx_asset_browser_window(gfx);",
                      "if (s_dragMoved) gfx_editor_handle_apply(gfx, hit);",
                      "if (s_dragMoved && gfx_ray_axis_parameter(ray,",
                      "state->ownerUid = light->ownerUid;",
                      "gX_RendererGFX_Light_RestoreOwner(ownerGfx, light, "
                      "state->ownerUid);",
                      "GX_GFX_GLB_PROMOTE_TEST",
                      "GFX_GLB_PROMOTE_TEST: SELECT_OK %s",
                      "GFX_GLB_PROMOTE_TEST: STAY %s",
                      "GFX_GLB_PROMOTE_TEST: %s"):
            self.assertIn(token, editor)
        self.assertNotIn("gfx_editor_light_edited", editor)
        self.assertLess(
            editor.index("gfx_asset_browser_window(gfx);"),
            editor.index("gX_RendererGFX_Light_Promote(gfx, watchNow);"))
        model_h = (ROOT / "src/renderer/gfx/model.h").read_text()
        model_c = (ROOT / "src/renderer/gfx/model.c").read_text()
        self.assertIn("glbSuppressedLights[gX_GFX_MODEL_SUPPRESSED_LIGHTS]",
                      model_h)
        self.assertIn("memset(model->glbSuppressedLights, 0xFF,",
                      model_c)
        self.assertIn("glbSuppressedLights", self.schema)
        self.assertIn("GX_SCHEMA_ARRAY_DEF(\"glbSuppressedLights\", gX_RendererGFX_Model,",
                      self.schema)
        glb_loader = (ROOT / "src/renderer/gfx/glb_loader.c").read_text()
        for token in ("glb_light_suppressed", "l->sourceLightIndex = Best;",
                      "l->sourceOwnerUid = model->uid;"):
            self.assertIn(token, glb_loader)
        self.assertIn("#ifndef GX_LEAN_RELEASE\n        "
                      "if (glb_light_suppressed", glb_loader)
        self.assertIn("#ifdef GX_LEAN_RELEASE", self.schema)
        self.assertIn("source-light overrides unsupported", self.schema)
        for token in ("gfx_models_migrate_legacy_suppression",
                      "gfx_models_validate_legacy_suppression",
                      "gfx_model_compact_suppression",
                      "gfx_saved_model_entry",
                      "legacyParams",
                      "json_object_object_get_ex(legacyParams,"):
            self.assertIn(token, self.schema)
        self.assertNotIn("if (value < 0) break;", glb_loader)
        for token in ("gfx_light_model_attached", "gfx_light_set_source_mask",
                      "gX_GFX_MODEL_SUPPRESSED_LIGHTS"):
            self.assertIn(token, light_c)
        for token in ("state->cookieEnabled = light->cookieEnabled;",
                      "memcpy(state->cookiePath, light->cookiePath",
                      "s_lightHistoryApplied", "light->ownerUid != 0",
                      "gfx_light_edit_capture(&lightWatchBefore, watch);",
                      "gfx_light_edit_capture(&watchCurrent, watchNow);",
                      "gfx_light_edit_restore_authored",
                      "gfx_light_edit_restore_authored(watchNow,",
                      "gfx_light_edit_restore_authored(light,",
                      "s_dragCurrentPosition",
                      "s_dragStartLightEdit->pos",
                      "!s_draggingLight",
                      "gX_RendererGFX_Light_Remove(gfx, "
                      "(gX_U32)s_selLight);\n"
                      "        s_selLight = -1;\n"
                      "        gfx_preset_document_touch();",
                      "if (promoted) gfx_preset_document_touch();",
                      "gfx_light_history_observe(s_selLight, "
                      "gfx_light_at(gfx, s_selLight));\n"
                      "        gfx_preset_headless_hooks(gfx);"):
            self.assertIn(token, editor)
        light_h = (ROOT / "src/renderer/gfx/light.h").read_text()
        light_c = (ROOT / "src/renderer/gfx/light.c").read_text()
        self.assertIn("orbitAutoPaused", light_h)
        self.assertIn("orbitAutoPaused", light_c)
        self.assertIn("orbitAutoPaused = 1;", light_c)
        self.assertIn("orbitAutoPaused = 0;", panel)
        self.assertIn("#ifndef GX_LEAN_RELEASE\nstatic gX_I1 "
                      "gfx_light_model_attached", light_c)
        self.assertNotIn("gfx_model_params_copy_keep_mask", editor)
        self.assertNotIn("gX_RendererGFX_Model_ParamsCopyKeepSourceOverrides",
                         editor)
        for token in ("projected cookie",
                      "gX_RendererGFX_Light_Promote(gfx, l);",
                      "gX_RendererGFX_Light_SetCookie(gfx, l, s_textureScratch);",
                      "sizeof(l->cookiePath)",
                      "if (l->ownerUid == 0) gX_Tools_Gfx_MarkEdited();",
                      "if (promoted) gX_Tools_Gfx_MarkEdited();",
                      "gX_Tools_Gfx_MarkEdited();"):
            self.assertIn(token, panel)
        self.assertGreaterEqual(panel.count("gX_Tools_Gfx_MarkEdited();"), 4)
        for token in ("light_promotion_case", "light_promotion_wide_case",
                      "light_suppression_sparse_case",
                      "GX_GFX_GLB_PROMOTE_TEST",
                      "GFX_GLB_PROMOTE_TEST: SELECT_OK PASS",
                      "wide source index 256 not recorded in mask",
                      "legacy_migrated", "legacy.json",
                      "legacy nested suppression did not skip source 1",
                      "legacy nested suppression was not removed on save",
                      "legacy_overflow_rejected",
                      "legacy light overrides exceed 16-entry capacity; ",
                      "preset rejected",
                      "mixed_capacity_migrated",
                      "mixed_capacity.json",
                      "sparse suppression mask did not skip source 1",
                      "glbSuppressedLights", "created=1 source=2",
                      "eligible=1",
                      "eligible=256 vacancies=31 shaderLimit=32 "
                      "created=31 source=257",
                      "GLB: unloaded 1 lights",
                      "(kept 1 foreign)", "promoted.json",
                      "source suppression changed across reload"):
            self.assertIn(token, self.color_gate)
        api = (ROOT / "docs/api_reference.md").read_text()
        self.assertIn("gX_RendererGFX_Light_Promote", api)
        self.assertIn("glbSuppressedLights", api)
        self.assertIn("Sparse list entries are accepted", api)
        self.assertIn("Legacy presets", api)
        self.assertIn("larger masks are rejected", api)
        self.assertIn("gX_RendererGFX_Light_RestoreOwner", api)
        recipe = (ROOT / "docs/source_map_viewing.md").read_text()
        self.assertIn("Promote to authored light", recipe)
        self.assertIn("glbSuppressedLights", recipe)
        self.assertIn("legacy nested", recipe)
        self.assertIn("larger masks are rejected", recipe)
        self.assertIn("Sparse list entries are accepted", recipe)
        self.assertIn("eligible=42 vacancies=32 shaderLimit=32 "
                      "created=32 source=49", recipe)
        self.assertIn("source coverage", recipe)
        self.assertIn("single active owner", recipe)

    def test_preset_compaction_defaults(self):
        schema_h = (ROOT / "src/common/schema.h").read_text()
        schema_json = (ROOT / "src/common/marshal/schema_json.c").read_text()
        raymarch = (ROOT / "src/renderer/raymarch/schema2.c").read_text()
        for token in ("GX_SCHEMA_COLOR_DEF", "GX_SCHEMA_STRING_EMPTY",
                      "GX_SCHEMA_ARRAY_DEF", "GX_SCHEMA_MISSING_IGNORE"):
            self.assertIn(token, schema_h)
        for token in ("packed == (gX_U32)f->defaultValue",
                      "matchesDefault = allDefault;"):
            self.assertIn(token, schema_json)
        for token in ('GX_SCHEMA_ARRAY_DEF("pathWaypoints"',
                      'GX_SCHEMA_ARRAY_DEF("pathTangents"',
                      'GX_SCHEMA_ARRAY_DEF("poseOverrides"',
                      'GX_SCHEMA_COLOR_DEF("albedoTint"',
                      'GX_SCHEMA_STRING_EMPTY("emissiveMaterial"',
                      'GX_SCHEMA_ARRAY_DEF("textureID"'):
            self.assertIn(token, self.schema)
        for token in ('GX_SCHEMA_ARRAY_DEF("nodes"',
                      'GX_SCHEMA_ARRAY_DEF("domains"'):
            self.assertIn(token, raymarch)
        for token in ("preset_compaction_case", "compact save retained default",
                      "compact preset reload was not a fixed point"):
            self.assertIn(token, self.color_gate)

    def test_gate_and_contract_are_wired(self):
        self.assertIn("test_color_decode_contract.py", self.makefile)
        self.assertIn("[gate.gfx-color-decode]", self.gates)
        self.assertIn("gltfColorDecode", self.contract)
        self.assertIn("Texture_DecodeSRGB", self.api)
        self.assertIn("gltfColorDecode", self.api)
        self.assertIn("Normal, height, ORM", self.contract)


if __name__ == "__main__":
    unittest.main()
