#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I112 C1 — glTF color/data interpretation, opt-in schema and exact IEC
#   sRGB known answers. CPU-only; the GPU color-decode gate is separate.

from concurrent.futures import ThreadPoolExecutor
import ast
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import threading
from unittest import mock
import unittest

import numpy as np

import gfx_color_decode_check as check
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
ADMISSION = ROOT / "src/common/admission.c"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
RHI_ENUMS = ROOT / "src/rhi/rhi_enums.h"
RHI_TEX = ROOT / "src/rhi/rhi_tex.c"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"
CONTRACT = ROOT / "docs/gfx_pipeline_contract.md"
API = ROOT / "docs/api_reference.md"
EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_TOOLS_OPEN", "GX_TOOLS_SELECT",
    "GX_EDITOR_HOST", "GX_AI_INPUT", "GX_THEME_SAVE", "GX_SKY_TEST_SAVE",
    "GX_LOG_FILE", "GX_LOG_CONSOLE", "GX_LOG_CONSOLE_LEVEL",
    "GX_LOG_MODULE_LEVELS", "GX_LOG_JSON", "GX_LOG_ERROR_REPORT",
    "GX_LOG_TEST_EVENT", "GX_HDRDUMP_FRAME", "GX_HDRDUMP_PATH",
    "GX_HDRDUMP_RT", "GX_DEBUG_CRASH_TEST", "GX_DEBUG_WATCH_TEST",
)
EXPECTED_SUBMIT_ORDER = (
    "light_promotion", "confinement", "emissive_roundtrip",
    "light_promotion_wide", "preset_compaction", "preview_label",
    "srgb_mips", "color_on_repeat", "factor", "data_on",
    "data_on_repeat", "data_off", "color_off", "color_on",
    "map_metadata", "map_cycle", "light_suppression_sparse",
    "environment_sun_ambiguous", "model_trs",
)
EXPECTED_RESULT_ORDER = (
    "color_off", "color_on", "color_on_repeat", "data_off", "data_on",
    "data_on_repeat", "factor", "srgb_mips", "confinement",
    "map_metadata", "environment_sun_ambiguous", "model_trs",
    "map_cycle", "preset_compaction", "preview_label",
    "light_promotion", "light_promotion_wide",
    "light_suppression_sparse", "emissive_roundtrip",
)
EXPECTED_GATE_SOURCE_DIGEST = (
    "21654db8faa4eeee6e8f09ad770cddffef91dc20785fe1ff55d40f00395dec66")


def normalize_node(node):
    if isinstance(node, ast.AST):
        fields = []
        for name, value in ast.iter_fields(node):
            if value is None:
                continue
            if isinstance(value, list) and not value:
                continue
            fields.append((name, normalize_node(value)))
        return (type(node).__name__, tuple(fields))
    if isinstance(node, list):
        return tuple(normalize_node(item) for item in node)
    if isinstance(node, (str, int, float, bool)) or node is None:
        return node
    return str(node)


def gate_source_digest(source):
    tree = ast.parse(source)
    parts = []
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.FunctionDef)):
            parts.append(normalize_node(node))
        elif isinstance(node, ast.ClassDef) and node.name == "ScenarioPool":
            parts.append(normalize_node(node))
    encoded = json.dumps(
        parts, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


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
        cls.admission = ADMISSION.read_text()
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
                      "gX_Admission_InRoot", "data->buffers_count",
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

    #ai: GX-I243/GX-I275 — confinement rejects truncation/canonicalization
    #    errors through the shared admission helper.
    def test_gltf_confinement_fails_closed(self):
        loader = self.glb_loader
        admission = self.admission
        for token in (
                "rootLength < 0 || (size_t)rootLength >= sizeof(root)",
                "GLTF_CONFINEMENT: model path too long",
                "GLTF_CONFINEMENT: cannot resolve model directory",
                "gX_Admission_InRoot",
                "admitted == GX_ADMISSION_ABSENT",
                "safe = 0;"):
            self.assertIn(token, loader)
        root_fail = loader.index(
            "gX_Platform_RealPath(root, rootReal, sizeof(rootReal))")
        root_block = loader[root_fail:loader.index("gX_I1 safe = 1", root_fail)]
        self.assertIn("return 0;", root_block)
        self.assertNotIn("return 1;", root_block)
        for token in (
                "errno = 0;",
                "errno == ENOENT || errno == ENOTDIR",
                "? GX_ADMISSION_ABSENT : GX_ADMISSION_REJECTED",
                "GX_ADMISSION_REJECTED",
                "gX_Platform_RealPath(joined, real, sizeof(real))"):
            self.assertIn(token, admission)

    #ai: GX-I243/GX-I275 — helper boundary handles separators and roots.
    def test_gltf_path_root_boundary_helper(self):
        source = self.admission
        start = source.index("gX_I1 gX_Admission_WithinRoot(")
        end = source.index("\n}\n", start) + 3
        harness = r"""
#include <assert.h>
#include <string.h>
typedef char gX_I8;
typedef signed char gX_I1;
""" + source[start:end] + r"""
int main(void) {
    assert(gX_Admission_WithinRoot("/tmp/a/model.png", "/tmp/a"));
    assert(gX_Admission_WithinRoot("/tmp/a", "/tmp/a"));
    assert(!gX_Admission_WithinRoot("/tmp/ab/model.png", "/tmp/a"));
    assert(gX_Admission_WithinRoot("/etc/file", "/"));
    assert(gX_Admission_WithinRoot("C:\\work\\file.png", "C:\\work"));
    assert(gX_Admission_WithinRoot("C:\\work\\file.png", "C:\\"));
    assert(!gX_Admission_WithinRoot("C:\\workshop\\file.png", "C:\\work"));
    assert(!gX_Admission_WithinRoot(NULL, "/tmp"));
    assert(!gX_Admission_WithinRoot("/tmp/a", ""));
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
        self.assertIn(
            "test_color_decode_contract.py",
            self.makefile
            + (ROOT / "scripts" / "fixtures" / "check_fast_tests.txt").read_text())
        self.assertIn("[gate.gfx-color-decode]", self.gates)
        self.assertIn("gltfColorDecode", self.contract)
        self.assertIn("Texture_DecodeSRGB", self.api)
        self.assertIn("gltfColorDecode", self.api)
        self.assertIn("Normal, height, ORM", self.contract)


def recording_temporary_directory(events, cleanup_error=None):
    real_directory = tempfile.TemporaryDirectory

    class RecordingTemporaryDirectory:
        def __init__(self, *args, **kwargs):
            self.holder = real_directory(*args, **kwargs)
            self.name = self.holder.name

        def cleanup(self):
            events.append("cleanup")
            self.holder.cleanup()
            if cleanup_error is not None:
                raise cleanup_error

    return RecordingTemporaryDirectory


class SuccessScenarioPool:
    def __init__(self, events, jobs=None, close_error=None, overrides=None):
        self.events = events
        self.jobs = jobs
        self.close_error = close_error
        self.overrides = overrides or {}
        self.order = []
        self.submitted = {}
        self.closed = []

    def submit(self, key, function, *args, **kwargs):
        if key in self.submitted:
            raise ValueError(f"duplicate scenario key: {key}")
        self.order.append(key)
        self.submitted[key] = (function, args, kwargs)
        self.events.append(("submit", key))

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.close_error is not None:
            raise self.close_error

    def result(self, key):
        if key not in self.submitted:
            raise KeyError(f"unknown scenario key: {key}")
        self.events.append(("result", key))
        if key in self.overrides:
            value = self.overrides[key]
            return value() if callable(value) else value
        return self.make_result(key)

    @staticmethod
    def make_result(key):
        height, width = 400, 800
        color_off = np.full((height, width, 4), 0.9, dtype=np.float32)
        color_on = np.full((height, width, 4), 0.8, dtype=np.float32)
        data = np.full((height, width, 4), 0.5, dtype=np.float32)
        factor = np.zeros((height, width, 4), dtype=np.float32)
        factor[:, 388:412, :3] = 0.2
        factor[:, 208:232, :3] = 0.5
        decoded = [("ALBEDO", 1), ("ALBEDO", 2), ("ALBEDO", 3)]
        results = {
            "color_off": (color_off, [], "color_off_log\n"),
            "color_on": (color_on, decoded, "color_on_log\n"),
            "color_on_repeat": (color_on.copy(), decoded,
                                "color_on_repeat_log\n"),
            "data_off": (data, [], "data_off_log\n"),
            "data_on": (data, [], "data_on_log\n"),
            "data_on_repeat": (data, [], "data_on_repeat_log\n"),
            "factor": (factor, [], "factor_log\n"),
            "srgb_mips": {
                "declared": 3,
                "max_level": 2,
                "min": 0x2700,
                "rejected_declared": 1,
                "rejected_max_level": 0,
                "rejected_min": 0x2600,
            },
            "confinement": (
                "safe log\n",
                "GLTF_CONFINEMENT: lexical\n",
                "GLTF_CONFINEMENT: symlink\n",
            ),
        }
        if key in ("map_metadata", "environment_sun_ambiguous", "model_trs",
                   "map_cycle", "preset_compaction", "preview_label",
                   "light_promotion", "light_promotion_wide",
                   "light_suppression_sparse", "emissive_roundtrip"):
            return {"case": key}
        return results[key]


class ColorDecodeParallelContract(unittest.TestCase):
    def test_scenario_pool_runs_independent_tasks_concurrently(self):
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        active = 0
        peak = 0
        calls = {}

        def fake(tag, **kwargs):
            nonlocal active, peak
            calls[tag] = kwargs
            with lock:
                active += 1
                peak = max(peak, active)
            barrier.wait(timeout=5)
            with lock:
                active -= 1
            return f"result:{tag}"

        with check.ScenarioPool(jobs=2) as pool:
            pool.submit("first", fake, "first")
            pool.submit("second", fake, "second", frames=12)
            self.assertEqual(pool.result("second"), "result:second")
            self.assertEqual(pool.result("first"), "result:first")
        self.assertEqual(peak, 2)
        self.assertEqual(calls, {
            "first": {},
            "second": {"frames": 12},
        })

    def test_scenario_pool_close_cancels_only_on_error(self):
        with mock.patch.object(check, "ThreadPoolExecutor") as executor_class:
            pool = check.ScenarioPool(jobs=1)
            executor = executor_class.return_value
            self.assertFalse(pool.__exit__(None, None, None))
            executor.shutdown.assert_called_once_with(
                wait=True, cancel_futures=False)
            pool.close()
            self.assertEqual(executor.shutdown.call_count, 1)
        with mock.patch.object(check, "ThreadPoolExecutor") as executor_class:
            pool = check.ScenarioPool(jobs=1)
            executor = executor_class.return_value
            self.assertFalse(
                pool.__exit__(RuntimeError, RuntimeError("boom"), None))
            executor.shutdown.assert_called_once_with(
                wait=True, cancel_futures=True)

    def test_scenario_pool_default_jobs_is_bounded(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        pool = check.ScenarioPool()
        try:
            self.assertEqual(pool.jobs, 4)
        finally:
            pool.close()

    def test_scenario_pool_rejects_duplicate_and_unknown_keys(self):
        with check.ScenarioPool(jobs=1) as pool:
            pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                    ValueError, "duplicate scenario key: same"):
                pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                    KeyError, "unknown scenario key"):
                pool.result("missing")
            self.assertEqual(pool.result("same"), "ok")

    def test_gate_constants(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.WIDTH, 800)
        self.assertEqual(check.HEIGHT, 600)
        self.assertEqual(check.FRAME, 29)
        self.assertEqual(
            check.DECODE_RE.pattern,
            r"GLTF_COLOR_DECODE: map=(\w+) src=(\d+) dst=(\d+)")

    def test_gate_source_manifest_matches_contract(self):
        source = COLOR_GATE.read_text()
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        mutations = (
            ("frames", "frames=18,", "frames=19,"),
            ("timeout", "timeout=120", "timeout=121"),
            ("save_frame", '"GX_GFX_PRESET_SAVE_FRAME": "10"',
             '"GX_GFX_PRESET_SAVE_FRAME": "11"'),
            ("fixed_dt", '"GX_FIXED_DT": "0.0166666667"',
             '"GX_FIXED_DT": "0.02"'),
            ("editor_arg", 'extra_args=("--gfx-editor",)',
             'extra_args=("--gfx-editor", "--changed")'),
        )
        base = gate_source_digest(source)
        for name, old, new in mutations:
            with self.subTest(name=name):
                self.assertIn(old, source)
                mutated = source.replace(old, new, 1)
                self.assertNotEqual(mutated, source)
                self.assertNotEqual(gate_source_digest(mutated), base)

    def test_scenario_environment_strips_ambient_hooks(self):
        self.assertEqual(
            check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        ambient = {"GX_SETTINGS_PATH": "/ambient/settings.json"}
        for index, key in enumerate(
                AMBIENT_PREFIX_HOOKS + check.SCENARIO_HOOK_KEYS):
            ambient[key] = (
                "0" if key == "GX_LOG_CONSOLE" else f"/ambient/hook-{index}")
        ambient.update({
            "GX_GFX_PRESET_LOAD": "/ambient/preset.json",
            "GX_T_HDRDUMP": "1",
            "GX_PASS_DUMP": "/ambient/pass.dump",
        })
        extra_prefixes = (
            "GX_LOG_", "GX_HDRDUMP_", "GX_DEBUG_", "GX_THEME_", "GX_SKY_",
            "GX_WAVETABLE_", "GX_SYNTH_", "GX_BG_", "GX_PHYSICS_",
            "GX_TEXTWRITER_",
        )
        raw = dict(ambient)
        check.strip_scenario_hooks(raw)
        for key in list(raw):
            if key in check.SCENARIO_HOOK_KEYS or key.startswith(extra_prefixes):
                self.fail(f"extra hook survived direct strip: {key}")
            if key.startswith("GX_") and key.endswith("_DUMP"):
                self.fail(f"dump suffix survived direct strip: {key}")
        self.assertEqual(raw["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertEqual(raw["GX_T_AMBIENT_HOOK"], ambient["GX_T_AMBIENT_HOOK"])
        self.assertEqual(raw["GX_AI_INPUT"], ambient["GX_AI_INPUT"])
        with mock.patch.dict(os.environ, ambient, clear=True):
            environment = check.scenario_env({
                "GX_GFX_PRESET_LOAD": "explicit.json",
                "GX_HDRDUMP_FRAME": "29",
                "GX_HDRDUMP_PATH": "explicit.bin",
                "GX_T_HDRDUMP": "1",
                "GX_T_SRGB_MIP_FAIL": "1",
            })
            self.assertEqual(
                os.environ["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertIsInstance(
            environment, check.audit.SceneEnvironment)
        for key in (*AMBIENT_PREFIX_HOOKS, *check.SCENARIO_HOOK_KEYS,
                    "GX_PASS_DUMP"):
            if key in ("GX_HDRDUMP_FRAME", "GX_HDRDUMP_PATH"):
                continue
            self.assertNotIn(key, environment, key)
        self.assertEqual(environment["GX_GFX_PRESET_LOAD"], "explicit.json")
        self.assertEqual(environment["GX_HDRDUMP_FRAME"], "29")
        self.assertEqual(environment["GX_HDRDUMP_PATH"], "explicit.bin")
        self.assertEqual(environment["GX_T_HDRDUMP"], "1")
        self.assertEqual(environment["GX_T_SRGB_MIP_FAIL"], "1")
        self.assertEqual(
            environment["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertEqual(environment["GX_UI_LEVEL"], "advanced")
        self.assertEqual(environment["GX_EDITOR_DEFAULT_SCENE"], "0")
        self.assertEqual(environment["GX_SKIP_TESTS"], "1")
        self.assertEqual(environment["GX_NO_SETTINGS_SAVE"], "1")
        self.assertEqual(environment["GX_AUDIT_WINDOW"], "hidden")

    def test_render_uses_distinct_tag_directories(self):
        wrote = []
        lock = threading.Lock()
        barrier = threading.Barrier(3)

        def fake_run_scene(*args, **kwargs):
            environment = dict(kwargs.get("env", args[1]))
            source = environment["GX_GFX_PRESET_LOAD"]
            dump = Path(environment["GX_HDRDUMP_PATH"])
            with lock:
                wrote.append((source, str(dump), environment, args, kwargs))
            data = struct.pack(
                "<8sIII", b"GXHDR1\0\0", check.WIDTH, check.HEIGHT, 4)
            data += np.zeros(
                (check.HEIGHT, check.WIDTH, 4), dtype="<f4").tobytes()
            dump.write_bytes(data)
            barrier.wait(timeout=5)
            return mock.Mock(returncode=0, stdout="")

        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            with mock.patch.object(check, "WIDTH", 4):
                with mock.patch.object(check, "HEIGHT", 3):
                    with mock.patch.object(
                            check.audit, "run_scene",
                            side_effect=fake_run_scene):
                        with ThreadPoolExecutor(max_workers=3) as executor:
                            first = executor.submit(
                                check.render, work / "model.glb", False,
                                "color", "one", work)
                            second = executor.submit(
                                check.render, work / "model.glb", True,
                                "data", "two", work)
                            third = executor.submit(
                                check.render, work / "model.glb", False,
                                "factor", "three", work)
                            first_value = first.result(timeout=10)
                            second_value = second.result(timeout=10)
                            third_value = third.result(timeout=10)
        self.assertEqual(len(wrote), 3)
        sources = [entry[0] for entry in wrote]
        dumps = [entry[1] for entry in wrote]
        self.assertEqual(len(set(sources)), 3)
        self.assertEqual(len(set(dumps)), 3)
        self.assertEqual(
            {Path(path).parent.name for path in sources},
            {"one", "two", "three"})
        self.assertEqual(
            {Path(path).parent.name for path in dumps},
            {"one", "two", "three"})
        by_tag = {Path(source).parent.name: (environment, args, kwargs)
                  for source, _, environment, args, kwargs in wrote}
        self.assertEqual(by_tag["one"][0]["GX_T_NO_ALBEDO_MAP"], "0")
        self.assertEqual(by_tag["two"][0]["GX_T_NO_ALBEDO_MAP"], "0")
        self.assertEqual(by_tag["three"][0]["GX_T_NO_ALBEDO_MAP"], "1")
        for tag, (environment, args, kwargs) in by_tag.items():
            self.assertEqual(
                environment["GX_HDRDUMP_FRAME"], str(check.FRAME))
            self.assertEqual(environment["GX_FIXED_DT"], "0.0166666667")
            self.assertEqual(environment["GX_T_HDRDUMP"], "1")
            self.assertEqual(environment["GX_NO_SHADER_CACHE"], "1")
            self.assertEqual(args[0], "--gfx")
            self.assertEqual(kwargs["width"], 4)
            self.assertEqual(kwargs["height"], 3)
            self.assertEqual(kwargs["frames"], check.FRAME + 1)
            self.assertIsNone(kwargs["fps"])
            self.assertEqual(kwargs["extra_args"], ("--gfx-editor",))
            self.assertIs(kwargs["check"], True)
            self.assertEqual(kwargs["profile_label"], f"color-decode:{tag}")
        self.assertEqual(first_value[0].shape, (3, 4, 4))
        self.assertEqual(second_value[0].shape, (3, 4, 4))
        self.assertEqual(third_value[0].shape, (3, 4, 4))
        self.assertEqual(first_value[1], [])
        self.assertEqual(second_value[1], [])
        self.assertEqual(third_value[1], [])

    def test_main_success_records_tasks_fixtures_and_cleanup(self):
        events = []
        pools = []
        fixture_records = []
        real_dumps = json.dumps

        def fake_fixture(path, **kwargs):
            fixture_records.append((str(path), kwargs))
            events.append(("fixture", str(path)))
            return None

        def recording_dumps(*args, **kwargs):
            events.append(("report", None))
            return real_dumps(*args, **kwargs)

        def factory(*args, **kwargs):
            pool = SuccessScenarioPool(events)
            pools.append(pool)
            return pool

        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(
                    check, "OUT", Path(directory) / "out"):
                with mock.patch.object(
                        check, "fixture", side_effect=fake_fixture):
                    with mock.patch.object(
                            check, "ScenarioPool", side_effect=factory):
                        with mock.patch.object(
                                check.tempfile, "TemporaryDirectory",
                                recording_temporary_directory(events)):
                            with mock.patch.object(
                                    check.json, "dumps",
                                    side_effect=recording_dumps):
                                with contextlib.redirect_stdout(stdout):
                                    code = check.main()
            report_path = Path(directory) / "out" / "report.json"
            self.assertTrue(report_path.is_file())
            report = json.loads(report_path.read_text())
        self.assertEqual(code, 0)
        self.assertEqual(len(pools), 1)
        pool = pools[0]
        self.assertEqual(pool.order, list(EXPECTED_SUBMIT_ORDER))
        self.assertEqual(pool.closed, [False])
        result_order = [event[1] for event in pool.events
                        if isinstance(event, tuple) and event[0] == "result"]
        self.assertEqual(result_order, list(EXPECTED_RESULT_ORDER))
        case_functions = {
            "light_promotion": check.light_promotion_case,
            "confinement": check.confinement_case,
            "emissive_roundtrip": check.emissive_roundtrip_case,
            "light_promotion_wide": check.light_promotion_wide_case,
            "preset_compaction": check.preset_compaction_case,
            "preview_label": check.preview_label_case,
            "srgb_mips": check.srgb_mip_probe,
            "map_metadata": check.map_metadata_case,
            "map_cycle": check.map_cycle_case,
            "light_suppression_sparse": check.light_suppression_sparse_case,
            "environment_sun_ambiguous":
                check.environment_sun_ambiguous_case,
            "model_trs": check.model_trs_case,
        }
        render_modes = {
            "color_off": (False, "color"),
            "color_on": (True, "color"),
            "color_on_repeat": (True, "color"),
            "data_off": (False, "data"),
            "data_on": (True, "data"),
            "data_on_repeat": (True, "data"),
            "factor": (False, "factor"),
        }
        work_paths = set()
        for key, function in case_functions.items():
            task_function, args, kwargs = pool.submitted[key]
            self.assertIs(task_function, function)
            self.assertEqual(len(args), 1)
            self.assertEqual(kwargs, {})
            work_paths.add(args[0])
        self.assertEqual(len(fixture_records), 3)
        fixture_names = [Path(path).name for path, _ in fixture_records]
        self.assertEqual(
            fixture_names, ["color.glb", "data.glb", "factor.glb"])
        self.assertEqual(fixture_records[0][1], {
            "albedo_gray": (128, 128, 128)})
        self.assertEqual(fixture_records[1][1], {
            "surface_case": "normal"})
        self.assertEqual(fixture_records[2][1], {
            "surface_case": "factor",
            "factor_panel_colors": (
                [0, 0, 0, 1], [0.5, 0.5, 0.5, 1], None),
        })
        work_root = Path(fixture_records[0][0]).parent
        self.assertEqual(
            {Path(path).parent for path, _ in fixture_records}, {work_root})
        expected_models = {
            "color_off": work_root / "color.glb",
            "color_on": work_root / "color.glb",
            "color_on_repeat": work_root / "color.glb",
            "data_off": work_root / "data.glb",
            "data_on": work_root / "data.glb",
            "data_on_repeat": work_root / "data.glb",
            "factor": work_root / "factor.glb",
        }
        for key, (decode, mode) in render_modes.items():
            task_function, args, kwargs = pool.submitted[key]
            self.assertIs(task_function, check.render)
            self.assertEqual(kwargs, {})
            self.assertEqual(args[0], expected_models[key])
            self.assertEqual(args[1], decode)
            self.assertEqual(args[2], mode)
            self.assertEqual(args[3], key)
            work_paths.add(args[4])
        self.assertEqual(work_paths, {work_root})
        first_submit = next(index for index, event in enumerate(events)
                            if isinstance(event, tuple)
                            and event[0] == "submit")
        last_submit = max(index for index, event in enumerate(events)
                          if isinstance(event, tuple)
                          and event[0] == "submit")
        first_result = min(index for index, event in enumerate(events)
                           if isinstance(event, tuple)
                           and event[0] == "result")
        self.assertLess(last_submit, first_result)
        for index, event in enumerate(events):
            if isinstance(event, tuple) and event[0] == "fixture":
                self.assertLess(index, first_submit)
        self.assertEqual(events[-3:], [
            ("close", False), "cleanup", ("report", None)])
        output_lines = stdout.getvalue().splitlines()
        self.assertEqual(len(output_lines), 6)
        self.assertEqual(
            output_lines[-1],
            "GFX_COLOR_DECODE_CHECK: PASS — glTF color decodes; "
            "data maps stay raw; black stays black")
        self.assertEqual(report["confinement_safe"], True)
        self.assertEqual(report["confinement_lexical"], True)
        self.assertEqual(report["confinement_symlink"], True)

    def test_main_failure_closes_pool_before_cleanup(self):
        events = []
        pools = []

        class FailingPool:
            def __init__(self, jobs=None):
                self.jobs = jobs
                self.submitted = []

            def submit(self, key, function, *args, **kwargs):
                self.submitted.append(key)

            def result(self, key):
                events.append(("result", key))
                raise RuntimeError("injected failure")

            def close(self, cancel=False):
                events.append(("close", cancel))

        def factory(*args, **kwargs):
            pool = FailingPool(*args, **kwargs)
            pools.append(pool)
            return pool

        real_directory = tempfile.TemporaryDirectory
        with real_directory() as directory:
            with mock.patch.object(
                    check, "OUT", Path(directory) / "out"):
                with mock.patch.object(
                        check, "fixture", return_value=None):
                    with mock.patch.object(
                            check, "ScenarioPool", side_effect=factory):
                        with mock.patch.object(
                                check.tempfile, "TemporaryDirectory",
                                recording_temporary_directory(events)):
                            with self.assertRaisesRegex(
                                    RuntimeError, "injected failure"):
                                check.main()
        self.assertEqual(pools[0].submitted,
                         list(EXPECTED_SUBMIT_ORDER))
        self.assertEqual(events, [
            ("result", "color_off"), ("close", True), "cleanup"])

    def test_main_cleanup_failures_do_not_print_pass(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        events = []
        with tempfile.TemporaryDirectory() as directory:
            out_dir = Path(directory) / "out"
            with mock.patch.object(check, "OUT", out_dir):
                with mock.patch.object(
                        check, "fixture", return_value=None):
                    with mock.patch.object(
                            check, "ScenarioPool",
                            side_effect=lambda *args, **kwargs:
                            SuccessScenarioPool(
                                events,
                                close_error=OSError("close failed"))):
                        with mock.patch.object(
                                check.tempfile, "TemporaryDirectory",
                                recording_temporary_directory(events)):
                            with contextlib.redirect_stdout(stdout):
                                with contextlib.redirect_stderr(stderr):
                                    with self.assertRaisesRegex(
                                            OSError, "close failed"):
                                        check.main()
            self.assertFalse((out_dir / "report.json").is_file())
        self.assertNotIn("GFX_COLOR_DECODE_CHECK: PASS",
                         stdout.getvalue())
        self.assertEqual(events[-2:], [("close", False), "cleanup"])

        stdout = io.StringIO()
        stderr = io.StringIO()
        events = []
        with tempfile.TemporaryDirectory() as directory:
            out_dir = Path(directory) / "out"
            with mock.patch.object(check, "OUT", out_dir):
                with mock.patch.object(
                        check, "fixture", return_value=None):
                    with mock.patch.object(
                            check, "ScenarioPool",
                            side_effect=lambda *args, **kwargs:
                            SuccessScenarioPool(events)):
                        with mock.patch.object(
                                check.tempfile, "TemporaryDirectory",
                                recording_temporary_directory(
                                    events, OSError("temp failed"))):
                            with contextlib.redirect_stdout(stdout):
                                with contextlib.redirect_stderr(stderr):
                                    with self.assertRaisesRegex(
                                            OSError, "temp failed"):
                                        check.main()
            self.assertFalse((out_dir / "report.json").is_file())
        self.assertNotIn("GFX_COLOR_DECODE_CHECK: PASS",
                         stdout.getvalue())
        self.assertEqual(events[-2:], [("close", False), "cleanup"])

    def test_main_cleanup_errors_preserve_primary_exception(self):
        events = []

        class FailingPool:
            def __init__(self, jobs=None):
                self.jobs = jobs

            def submit(self, key, function, *args, **kwargs):
                return None

            def result(self, key):
                raise RuntimeError("primary failure")

            def close(self, cancel=False):
                events.append(("close", cancel))
                raise OSError("close cleanup failed")

        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(
                    check, "OUT", Path(directory) / "out"):
                with mock.patch.object(
                        check, "fixture", return_value=None):
                    with mock.patch.object(
                            check, "ScenarioPool", FailingPool):
                        with mock.patch.object(
                                check.tempfile, "TemporaryDirectory",
                                recording_temporary_directory(
                                    events, OSError("temp cleanup failed"))):
                            with contextlib.redirect_stderr(stderr):
                                with self.assertRaisesRegex(
                                        RuntimeError, "primary failure"):
                                    check.main()
        self.assertEqual(events, [("close", True), "cleanup"])
        self.assertIn(
            "GFX_COLOR_DECODE_CHECK: FAIL — close cleanup failed",
            stderr.getvalue())
        self.assertIn(
            "GFX_COLOR_DECODE_CHECK: FAIL — temp cleanup failed",
            stderr.getvalue())

    def test_main_double_cleanup_failure_preserves_first_error(self):
        events = []
        stdout = io.StringIO()
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            out_dir = Path(directory) / "out"
            with mock.patch.object(check, "OUT", out_dir):
                with mock.patch.object(
                        check, "fixture", return_value=None):
                    with mock.patch.object(
                            check, "ScenarioPool",
                            side_effect=lambda *args, **kwargs:
                            SuccessScenarioPool(
                                events,
                                close_error=OSError("close failed"))):
                        with mock.patch.object(
                                check.tempfile, "TemporaryDirectory",
                                recording_temporary_directory(
                                    events, OSError("temp failed"))):
                            with contextlib.redirect_stdout(stdout):
                                with contextlib.redirect_stderr(stderr):
                                    with self.assertRaisesRegex(
                                            OSError, "close failed"):
                                        check.main()
            self.assertFalse((out_dir / "report.json").is_file())
        self.assertNotIn("GFX_COLOR_DECODE_CHECK: PASS",
                         stdout.getvalue())
        self.assertIn(
            "GFX_COLOR_DECODE_CHECK: FAIL — temp failed",
            stderr.getvalue())
        self.assertEqual(events[-2:], [("close", False), "cleanup"])

    def test_main_validation_rejects_changed_results(self):
        def result(key):
            return SuccessScenarioPool.make_result(key)

        cases = (
            ("repeat", lambda: {
                "color_on_repeat": (
                    result("color_on")[0] + 0.1,
                    result("color_on")[1],
                    "log\n"),
            }, "color decode repeat is not deterministic"),
            ("decoded", lambda: {
                "color_on": (
                    result("color_on")[0],
                    [("NORMAL", 1)],
                    "log\n"),
            }, "color arm decoded wrong maps"),
            ("factor", lambda: {
                "factor": (
                    np.zeros((400, 800, 4), dtype=np.float32),
                    [],
                    "log\n"),
            }, "gray factor did not separate from black"),
            ("srgb", lambda: {
                "srgb_mips": {
                    **result("srgb_mips"),
                    "declared": 2,
                },
            }, "sRGB clone did not allocate 3 levels"),
        )
        for name, overrides, message in cases:
            with self.subTest(name=name):
                events = []
                stdout = io.StringIO()
                with tempfile.TemporaryDirectory() as directory:
                    with mock.patch.object(
                            check, "OUT", Path(directory) / "out"):
                        with mock.patch.object(
                                check, "fixture", return_value=None):
                            with mock.patch.object(
                                    check, "ScenarioPool",
                                    side_effect=lambda *args, **kwargs:
                                    SuccessScenarioPool(
                                        events, overrides=overrides())):
                                with mock.patch.object(
                                        check.tempfile,
                                        "TemporaryDirectory",
                                        recording_temporary_directory(
                                            events)):
                                    with contextlib.redirect_stdout(stdout):
                                        code = check.main()
                self.assertEqual(code, 1)
                self.assertIn(message, stdout.getvalue())
                self.assertIn("  FAIL ", stdout.getvalue())
                self.assertNotIn("GFX_COLOR_DECODE_CHECK: PASS",
                                 stdout.getvalue())
                self.assertEqual(events[-2:], [
                    ("close", False), "cleanup"])


if __name__ == "__main__":
    unittest.main()
