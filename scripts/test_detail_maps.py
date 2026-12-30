#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: logo/detail-map contract — the base normal/height maps stay independent,
#   the detail layer mixes in tangent space, the generated maps are
#   reproducible from the project-owned logo, and the shipped art preset
#   exercises both paths on the cube atlas.

import json
import os
import subprocess
import sys
import tempfile
import unittest

from gfx_editor_sources import editor_source_text
from pathlib import Path

import numpy as np
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SHADER = ROOT / "resources/shader/standard.frag"
MODEL_H = ROOT / "src/renderer/gfx/model.h"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
CONSTANTS = ROOT / "src/renderer/gfx/constants.h"
SHADER_H = ROOT / "src/renderer/gfx/shader.h"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
PRESET = ROOT / "resources/tools/gx_logo_brushed_plate.json"
GEN = ROOT / "scripts/gen_gx_logo_maps.py"
HEIGHT = ROOT / "resources/texture/gx_logo_height.png"
NORMAL = ROOT / "resources/texture/gx_logo_normal.png"


class DetailMapContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shader = SHADER.read_text()
        cls.model_h = MODEL_H.read_text()
        cls.schema = SCHEMA.read_text()
        cls.constants = CONSTANTS.read_text()
        cls.shader_h = SHADER_H.read_text()
        cls.editor = editor_source_text()
        cls.preset = json.loads(PRESET.read_text())

    def test_shader_owns_independent_detail_layers(self):
        self.assertIn("uniform sampler2D detailNormalMap, detailHeightMap;",
                      self.shader)
        for name in ("hasDetailNormalMap", "detailNormalMapFactor",
                     "detailNormalMix", "detailNormalMapScale",
                     "detailNormalMapOffset", "hasDetailHeightMap",
                     "detailHeightMapFactor", "detailHeightMapScale",
                     "detailHeightMapOffset"):
            self.assertIn(name, self.shader)
        self.assertGreaterEqual(self.shader.count("hasDetailNormalMap == 1"), 2)
        self.assertIn("detail.xy * detailNormalMapFactor", self.shader)
        self.assertIn("mapNormal.z * detail.z", self.shader)
        self.assertEqual(self.shader.count("clamp(detailNormalMix, 0.0, 1.0)"), 2)
        self.assertIn("detail * detailHeightMapFactor", self.shader)
        #ai: each detail layer is usable on its own; the base layer is optional.
        self.assertIn("hasHeightMap == 0 && hasDetailHeightMap == 0",
                      self.shader)
        self.assertIn("(hasNormalMap == 1) || (hasDetailNormalMap == 1)",
                      self.shader)

    def test_model_params_schema_and_units(self):
        for field in ("injectedDetailNormalMapID", "injectedDetailHeightMapID",
                      "detailNormalMapFactor", "detailNormalMix",
                      "detailNormalMapScale", "detailNormalMapOffset",
                      "detailHeightMapFactor", "detailHeightMapScale",
                      "detailHeightMapOffset"):
            self.assertIn(field, self.model_h)
            self.assertIn(f'"{field}"', self.schema)
        self.assertIn("gX_GFX_TEXUNIT_DETAIL_NORMAL", self.constants)
        self.assertIn("gX_GFX_TEXUNIT_DETAIL_HEIGHT", self.constants)
        for field in ("hasDetailNormalMapLoc", "detailNormalMapLoc",
                      "detailHeightMapLoc", "hasDetailHeightMapLoc"):
            self.assertIn(field, self.shader_h)

    def test_editor_exposes_authoring_controls(self):
        self.assertIn("Detail maps (logo overlay)", self.editor)
        self.assertIn("Inject detail normal", self.editor)
        self.assertIn("Inject detail height", self.editor)
        self.assertIn("detail normal mix", self.editor)
        self.assertIn("Clear detail normal", self.editor)
        self.assertIn("Clear detail height", self.editor)

    def test_injected_flags_respect_authoring_toggle(self):
        model_c = (ROOT / "src/renderer/gfx/model.c").read_text()
        self.assertNotIn(
            "if (model->params.injectedNormalMapID >= 0)\n"
            "            model->params.hasNormalMap = 1;", model_c)
        self.assertNotIn(
            "if (model->params.injectedDetailNormalMapID >= 0)\n"
            "            model->params.hasDetailNormalMap = 1;", model_c)
        self.assertNotIn(
            "if (!model->params.hasNormalMap) "
            "model->params.hasNormalMap = true;", model_c)
        inject = self.editor.index("static gX_I0 gfx_model_inject_normal")
        body = self.editor[inject:self.editor.index(
            "static gX_I32 gfx_model_inject_detail_texture", inject)]
        self.assertIn("model->params.hasNormalMap = 1;", body)

    def test_logo_maps_match_the_generator(self):
        for path in (HEIGHT, NORMAL, GEN):
            self.assertTrue(path.is_file(), path)
        height = np.asarray(Image.open(HEIGHT).convert("L"))
        normal = np.asarray(Image.open(NORMAL).convert("RGB")).astype(np.float32)
        self.assertEqual(height.shape, (512, 512))
        self.assertEqual(normal.shape, (512, 512, 3))
        self.assertEqual(int(height.min()), 0)
        self.assertEqual(int(height.max()), 255)
        self.assertGreater(int((height > 16).sum()), 10000)
        #ai: the generator bakes OpenGL-style tangent normals; the flat body
        #    dominates, with real x/y variation only at the logo bevel.
        means = normal.mean(axis=(0, 1))
        self.assertLess(abs(means[0] - 127.5), 2.0)
        self.assertLess(abs(means[1] - 127.5), 2.0)
        self.assertGreater(means[2], 240.0)
        self.assertGreater(np.abs(normal[..., :2] - 127.5).max(), 90.0)
        with tempfile.TemporaryDirectory() as tmp:
            environment = dict(os.environ)
            environment["GX_LOGO_MAP_OUT"] = tmp
            subprocess.run([sys.executable, str(GEN)], cwd=ROOT,
                           env=environment, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual((Path(tmp) / HEIGHT.name).read_bytes(),
                             HEIGHT.read_bytes())
            self.assertEqual((Path(tmp) / NORMAL.name).read_bytes(),
                             NORMAL.read_bytes())

    def test_art_preset_uses_base_and_logo_layers(self):
        textures = self.preset["textures"]
        paths = [entry["path"] for entry in textures]
        self.assertIn("resources/texture/test/brushed_normal.png", paths)
        self.assertIn("resources/texture/test/brushed_height.png", paths)
        self.assertIn("resources/texture/gx_logo_normal.png", paths)
        self.assertIn("resources/texture/gx_logo_height.png", paths)
        for path in paths:
            self.assertTrue((ROOT / path).is_file(), path)
        model = self.preset["models"][0]
        self.assertEqual(model["path"], "resources/model/primitive/cube.glb")
        self.assertEqual(model["textureID"][0], paths.index(
            "resources/texture/test/brushed_height.png"))
        self.assertEqual(model["texturePurpose"][0], 6)
        params = model["params"]
        self.assertTrue(params["usePBR"])
        self.assertTrue(params["hasNormalMap"])
        self.assertTrue(params["hasHeightMap"])
        self.assertTrue(params["hasDetailNormalMap"])
        self.assertTrue(params["hasDetailHeightMap"])
        self.assertEqual(params["injectedNormalMapID"],
                         paths.index("resources/texture/test/brushed_normal.png"))
        self.assertEqual(params["injectedDetailNormalMapID"],
                         paths.index("resources/texture/gx_logo_normal.png"))
        self.assertEqual(params["injectedDetailHeightMapID"],
                         paths.index("resources/texture/gx_logo_height.png"))
        #ai: the cube's top-face atlas sub-rect is 0.625..0.875 x 0.5..0.75;
        #    scale 4 and offset (2.5, 2.0) map the whole logo onto that face.
        for prefix in ("detailNormalMap", "detailHeightMap"):
            self.assertEqual(params[prefix + "Scale"], [4.0, 4.0])
            self.assertEqual(params[prefix + "Offset"], [2.5, 2.0])


#ai: authored has*Map defaults and downward-only detection stay in sync with draw gating.
class ModelMaterialMapContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model_c = (ROOT / "src/renderer/gfx/model.c").read_text()
        cls.draw_c = (ROOT / "src/renderer/gfx/draw.c").read_text()

    def test_refresh_map_flags_compiles_and_honors_sources_and_toggles(self):
        start = self.model_c.index(
            "static gX_I0 gfx_model_emissive_slot_defaults")
        end = self.model_c.index(
            "//opencode: resolve per-mesh material values", start)
        source = self.model_c[start:end]
        prelude = r"""
#include <assert.h>
#include <string.h>
typedef unsigned char gX_U8;
typedef unsigned char gX_I8;
typedef unsigned char gX_I1;
typedef int gX_I32;
typedef unsigned int gX_U32;
typedef float gX_F32;
typedef void gX_I0;
typedef struct { gX_U8 r, g, b, a; } gX_Color;
typedef struct { gX_U32 id; } gX_Texture;
typedef struct { gX_Texture texture; gX_Color color; } gX_MaterialMap;
typedef struct { gX_MaterialMap *maps; } gX_Material;
typedef struct { gX_I8 material[64]; gX_I32 albedoMapID, emissiveMapID; } gX_RendererGFX_MaterialOverride;
typedef struct {
    gX_I1 hasAlbedoMap;
    gX_I1 hasMetalnessMap;
    gX_I1 hasNormalMap;
    gX_I1 hasHeightMap;
    gX_I1 hasEmissiveMap;
    gX_I1 hasRoughnessMap;
    gX_I1 hasAoMap;
    gX_Color emissiveColor;
    gX_F32 emissiveFactor;
    gX_I32 injectedNormalMapID;
    gX_I32 materialOverrideCount;
    gX_RendererGFX_MaterialOverride materialOverrides[4];
} Params;
typedef struct { gX_U32 materialCount; gX_Material *materials; } gX_Model;
typedef struct {
    gX_Model model;
    Params params;
    gX_I32 textureID[8];
    gX_I32 texturePurpose[8];
} gX_RendererGFX_Model;
enum {
    gX_MATERIAL_MAP_ALBEDO = 0,
    gX_MATERIAL_MAP_METALNESS = 1,
    gX_MATERIAL_MAP_NORMAL = 2,
    gX_MATERIAL_MAP_ROUGHNESS = 3,
    gX_MATERIAL_MAP_OCCLUSION = 4,
    gX_MATERIAL_MAP_EMISSION = 5,
    gX_MATERIAL_MAP_HEIGHT = 6,
};
#define GX_MODEL_SIZE_TIER
#define gX_GFX_MODEL_TEXTURE_SLOTS 8
#define gX_GFX_MATERIAL_OVERRIDES 4
static gX_U32 gX_RHI_Tex_GetDefault(void) { return 99; }
"""
        tests = r"""
static void defaults(gX_RendererGFX_Model *model)
{
    memset(model, 0, sizeof(*model));
    model->params.hasAlbedoMap = 1;
    model->params.hasMetalnessMap = 1;
    model->params.hasNormalMap = 1;
    model->params.hasHeightMap = 1;
    model->params.hasEmissiveMap = 1;
    model->params.hasRoughnessMap = 1;
    model->params.hasAoMap = 1;
    model->params.injectedNormalMapID = -1;
    for (int i = 0; i < 8; i++)
    {
        model->textureID[i] = -1;
        model->texturePurpose[i] = -1;
    }
}
int main(void)
{
    gX_RendererGFX_Model model;
    gX_MaterialMap maps[7];
    gX_Material material = { maps };
    gX_MaterialMap emptyMaps[7];
    gX_Material emptyMaterial = { emptyMaps };

    defaults(&model);
    memset(emptyMaps, 0, sizeof(emptyMaps));
    model.model.materialCount = 1;
    model.model.materials = &emptyMaterial;
    gfx_model_refresh_map_flags(&model);
    assert(!model.params.hasAlbedoMap && !model.params.hasMetalnessMap
        && !model.params.hasNormalMap && !model.params.hasHeightMap
        && !model.params.hasEmissiveMap && !model.params.hasRoughnessMap
        && !model.params.hasAoMap);

    defaults(&model);
    memset(maps, 0, sizeof(maps));
    maps[gX_MATERIAL_MAP_ALBEDO].texture.id = 99;
    maps[gX_MATERIAL_MAP_NORMAL].texture.id = 5;
    model.model.materialCount = 1;
    model.model.materials = &material;
    gfx_model_refresh_map_flags(&model);
    assert(!model.params.hasAlbedoMap);
    assert(model.params.hasNormalMap);
    assert(!model.params.hasMetalnessMap);

    defaults(&model);
    memset(maps, 0, sizeof(maps));
    model.model.materialCount = 1;
    model.model.materials = &material;
    model.params.hasAlbedoMap = 0;
    model.params.hasNormalMap = 0;
    maps[gX_MATERIAL_MAP_ALBEDO].texture.id = 7;
    maps[gX_MATERIAL_MAP_NORMAL].texture.id = 8;
    gfx_model_refresh_map_flags(&model);
    assert(!model.params.hasAlbedoMap);
    assert(!model.params.hasNormalMap);

    defaults(&model);
    model.params.injectedNormalMapID = 3;
    gfx_model_refresh_map_flags(&model);
    assert(model.params.hasNormalMap);

    defaults(&model);
    memset(maps, 0, sizeof(maps));
    model.model.materialCount = 1;
    model.model.materials = &material;
    model.textureID[0] = 2;
    model.texturePurpose[0] = gX_MATERIAL_MAP_EMISSION;
    model.params.hasEmissiveMap = 0;
    gfx_model_refresh_map_flags(&model);
    assert(!model.params.hasEmissiveMap);
    assert(model.params.emissiveColor.r == 0
        && model.params.emissiveColor.g == 0
        && model.params.emissiveColor.b == 0);
    assert(model.params.emissiveFactor == 0.0f);
    model.params.hasEmissiveMap = 1;
    gfx_model_refresh_map_flags(&model);
    assert(model.params.hasEmissiveMap);
    assert(model.params.emissiveColor.r == 255
        && model.params.emissiveColor.g == 255
        && model.params.emissiveColor.b == 255);
    assert(model.params.emissiveFactor == 1.0f);

    defaults(&model);
    model.params.materialOverrideCount = 1;
    model.params.materialOverrides[0].albedoMapID = 4;
    model.params.materialOverrides[0].emissiveMapID = 6;
    gfx_model_refresh_map_flags(&model);
    assert(model.params.hasAlbedoMap);
    assert(model.params.hasEmissiveMap);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(prelude + source + tests)
            subprocess.run(["cc", "-std=c99", str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)

    def test_load_and_async_refresh_after_sidecar_resolution(self):
        init = self.model_c[self.model_c.index(
            "gX_I32 gX_RendererGFX_Model_Init"):self.model_c.index(
            "gX_I32 gX_RendererGFX_Model_Load")]
        for flag in ("hasAlbedoMap", "hasMetalnessMap", "hasNormalMap",
                     "hasHeightMap", "hasEmissiveMap", "hasRoughnessMap",
                     "hasAoMap"):
            self.assertIn(f"model->params.{flag} = true;", init)
        load = self.model_c[self.model_c.index(
            "gX_I32 gX_RendererGFX_Model_Load"):self.model_c.index(
            "gX_I32 gX_RendererGFX_Model_Unload")]
        resolve = load.index("gX_RendererGFX_Model_MaterialOverridesResolve")
        refresh = load.index("gfx_model_refresh_map_flags(model);", resolve)
        scan = load.index("gX_RendererGFX_Model_MeshEmissiveScan(model);", refresh)
        self.assertLess(resolve, refresh)
        self.assertLess(refresh, scan)
        prep = load.index("gfx_model_emissive_slot_defaults(model);")
        extract = load.index("gX_RendererGFX_GLB_Extract")
        self.assertLess(prep, extract)
        self.assertLess(extract, resolve)
        refresh_body = self.model_c[self.model_c.index(
            "static gX_I0 gfx_model_refresh_map_flags"):self.model_c.index(
            "//opencode: resolve per-mesh material values")]
        self.assertIn("id > 0 && id != defaultTexture", refresh_body)
        self.assertIn("model->params.injectedNormalMapID >= 0", refresh_body)
        self.assertIn("ov->albedoMapID > 0", refresh_body)
        self.assertIn("ov->emissiveMapID > 0", refresh_body)
        self.assertIn("gfx_model_emissive_slot_defaults(model);", refresh_body)
        for assignment in (" = true", " = 1;"):
            self.assertNotIn("model->params.hasAlbedoMap" + assignment,
                             refresh_body)
            self.assertNotIn("model->params.hasNormalMap" + assignment,
                             refresh_body)
        self.assertIn("gfx_model_refresh_map_flags(model);",
                      self.model_c[self.model_c.index(
                          "gX_I0 gX_RendererGFX_Model_Update"):])

    def test_mesh_bind_masks_authored_flags_and_excludes_default_texture(self):
        bind = self.model_c[self.model_c.index(
            "gX_I0 gX_RendererGFX_Model_MeshBindMaps"):self.model_c.index(
            "gX_I32 gX_RendererGFX_Model_Init")]
        self.assertIn("defaultTexture = gX_RHI_Tex_GetDefault()", bind)
        self.assertIn("texture.id > 0 && texture.id != defaultTexture", bind)
        self.assertIn("mapFlags &= enabledFlags;", bind)
        for flag in ("hasAlbedoMap", "hasMetalnessMap", "hasNormalMap",
                     "hasRoughnessMap", "hasAoMap", "hasEmissiveMap",
                     "hasHeightMap"):
            self.assertIn(f"model->params.{flag} ?", bind)

    def test_instancing_witness_proves_submission_cardinality_and_full_rgb_finiteness(self):
        model_c = (ROOT / "src/renderer/gfx/model.c").read_text()
        instanced = model_c[model_c.index(
            "static gX_I1 gfx_model_draw_instanced"):model_c.index(
            "gX_I0 gX_RendererGFX_Model_DrawInstanced")]
        self.assertIn('getenv("GX_T_INSTANCED_TRACE")', model_c)
        self.assertIn("env->instancedTrace = hook != NULL;", model_c)
        for token in ("gfx_model_env_get()->instancedTrace", "instancedMeshes++",
                      "INSTANCED_DRAW: frame=%llu model=%s instances=%u "
                      "meshes=%u"):
            self.assertIn(token, instanced)
        gate = (ROOT / "scripts/glb_material_maps_check.py").read_text()
        for token in ("def read_hdr_rgb", "np.isfinite(decoded).all()",
                      "instanced_clear", "instanced_off",
                      "INSTANCED_DRAW: frame=",
                      "instanced injection did not cover two visible regions",
                      "instanced injection clear did not restore native baseline",
                      "non-instanced control emitted an instanced draw trace",
                      "'GX_T_INSTANCED_TRACE': '1'"):
            self.assertIn(token, gate)
        self.assertNotIn("np.frombuffer(data, '<f4', offset=20).reshape(600, 800, 4)[..., :3]", gate)

    def test_read_hdr_rgb_rejects_nonfinite_alpha_before_rgb_slice(self):
        import struct
        import glb_material_maps_check as material_check
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hdr.bin"
            header = b"GXHDR1\0\0" + struct.pack("<III", 800, 600, 4)
            clean = np.ones((600, 800, 4), dtype="<f4")
            path.write_bytes(header + clean.tobytes())
            rgb = material_check.read_hdr_rgb(path)
            self.assertEqual(rgb.shape, (600, 800, 3))
            for value in (np.nan, np.inf, -np.inf):
                dirty = clean.copy()
                dirty[599, 799, 3] = value
                path.write_bytes(header + dirty.tobytes())
                with self.subTest(value=value):
                    with self.assertRaisesRegex(RuntimeError,
                                                "non-finite HDR"):
                        material_check.read_hdr_rgb(path)

    def test_glb_u32_index_bounds_and_writer_overflow_contract(self):
        loader = (ROOT / "external/raylib/src/rmodels.c").read_text()
        for token in ("static bool GLTF_IndicesFitU16",
                      "cgltf_accessor_read_index(accessor, i)",
                      "return maxIndex <= 0xFFFFu;",
                      "u32 index %u exceeds u16 range; primitive skipped"):
            self.assertIn(token, loader)
        self.assertEqual(loader.count("GLTF_IndicesFitU16("), 4)
        writer = (ROOT / "src/renderer/gfx/glb_writer.c").read_text()
        for token in ("#define GX_GLBW_MAX_LENGTH 0x7FFFFFFFu",
                      "static gX_I1 glbw_align4_size",
                      "static gX_I1 glbw_add_size",
                      "static gX_I1 glbw_append_size",
                      "GLB: export size overflow at %s",
                      "if (!glbw_append_size(&binOffset,",
                      "if (!glbw_align4_size(binOffset, &binSize))"):
            self.assertIn(token, writer)
        self.assertNotIn("glbw_align4(", writer)
        tests = (ROOT / "src/main_tests.c").read_text()
        for token in ("gX_Tests_GLBWriterOverflow",
                      "gX_Tests_TempPath((const gX_I8 *)"
                      "\"gx_glb_overflow_test.glb\"",
                      "GLB OVERFLOW FAIL: wrapped vertex layout accepted",
                      "GLB OVERFLOW FAIL: wrapped index layout accepted",
                      "GLB WRITER OVERFLOW: PASS"):
            self.assertIn(token, tests)
        self.assertNotIn('"/tmp/opencode/gx_glb_overflow_test.glb"', tests)
        gate = (ROOT / "scripts/glb_material_maps_check.py").read_text()
        for token in ("def glb_index_fixture",
                      "def glb_index_bounds_check",
                      "GLB_INDEX_BOUNDS_CHECK: PASS",
                      "max_65536.glb (meshes=0 vcount=0)",
                      "max_65535.glb (meshes=1 vcount=65536)",
                      "long_small_set.glb (meshes=1 vcount=3)",
                      "[0, 1, 2] * 23334",
                      "max_65535.glb", "max_65536.glb"):
            self.assertIn(token, gate)

    #[ai: idea=GX-I246, reason="pin Release-only -Os size tier for GLB export"]
    def test_glb_writer_release_size_tier(self):
        cmake = (ROOT / "CMakeLists.txt").read_text()
        start = cmake.index("src/scene/battle_runtime.c src/gui/style.c")
        os_end = cmake.index(
            'COMPILE_OPTIONS "${GX_RELEASE_OS_OPTION}")', start)
        os_block = cmake[start:os_end]
        self.assertEqual(
            os_block.count("src/renderer/gfx/glb_writer.c"), 1)
        self.assertEqual(cmake.count("src/renderer/gfx/glb_writer.c"), 2)
        oz_start = cmake.index(
            "src/scene/physics.c src/physics/ragdoll.c", os_end)
        oz_block = cmake[oz_start:cmake.index(
            'COMPILE_OPTIONS "${GX_RELEASE_TINY_OPTION}")', oz_start)]
        self.assertNotIn("src/renderer/gfx/glb_writer.c", oz_block)

    def test_draw_injection_is_local_and_surface_reaches_multi_material_obj(self):
        draw = self.model_c[self.model_c.index(
            "gX_I1 gX_RendererGFX_Model_Draw"):]
        self.assertNotRegex(draw, r"meshmaterial->maps\[[^\]]+\]\.texture\s*=")
        self.assertNotIn("savedModelCubemap", draw)
        self.assertNotIn("restoreModelCubemap", draw)
        self.assertIn("gfx_model_bind_injected_maps(model, gfx, injectedMapIDs", draw)
        self.assertIn("modelCubemap = gfx->reflection.dynamicCubemap;", draw)
        self.assertIn("modelCubemap = bestTex;", draw)
        self.assertIn("injectedMapIDs[mi] > 0", draw)
        self.assertIn("injectedMapIDs[gX_MATERIAL_MAP_ALBEDO]",
                      draw[draw.index("if (depthMode && gfx->depth.locations.cutoutMapLoc"):
                           draw.index("gX_RendererGFX_Model_MeshBindMaps(model, mapProgram")])
        self.assertIn("AlphaTest && model->params.hasAlbedoMap", draw)
        self.assertIn("gfx->state.ENABLE_MAP_ALBEDO", draw)
        self.assertIn("gfx_model_draw_instanced(gfx, model, n, xforms,", draw)
        self.assertIn("injectedMapIDs, modelCubemap)", draw)
        bind = self.model_c[self.model_c.index(
            "gfx_model_bind_injected_maps"):self.model_c.index(
            "gfx_model_injected_albedo_texture")]
        self.assertIn("injectedMapIDs[purpose] = tex->wrapper.texture.id;", bind)
        self.assertIn("*modelCubemap = tex->wrapper.texture;", bind)
        self.assertIn("injectedMapIDs[gX_MATERIAL_MAP_NORMAL]", bind)
        self.assertIn("gX_GFX_MAX_MATERIAL_MAPS", bind)
        self.assertIn("materialCount <= 1", self.model_c)
        cutout = self.model_c[self.model_c.index(
            "gfx_model_injected_albedo_texture"):self.model_c.index(
            "gX_RendererGFX_Model_PointShadow_DisableCutout")]
        self.assertIn("slot = gX_GFX_MODEL_TEXTURE_SLOTS - 1; slot >= 0", cutout)
        self.assertIn("gfx_model_injected_albedo_texture(model, gfx)", cutout)
        self.assertIn("model->params.hasAlbedoMap", cutout)
        self.assertIn("gfx->state.ENABLE_MAP_ALBEDO", cutout)
        instanced = self.model_c[self.model_c.index(
            "static gX_I1 gfx_model_draw_instanced"):self.model_c.index(
            "gX_I0 gX_RendererGFX_Model_DrawInstanced")]
        self.assertIn("mapi == gX_MATERIAL_MAP_CUBEMAP", instanced)
        self.assertIn("injectedMaps[mapi] > 0", instanced)
        self.assertIn("matIdx < 0 || matIdx >= m.materialCount", instanced)
        wrapper = self.model_c[self.model_c.index(
            "gX_I0 gX_RendererGFX_Model_DrawInstanced"):self.model_c.index(
            "gX_I32 gX_RendererGFX_Model_Add")]
        self.assertIn("gfx_model_bind_injected_maps(model, gfx,", wrapper)
        self.assertIn("gfx_model_draw_instanced(gfx, model,", wrapper)
        scan = self.model_c[self.model_c.index(
            "gX_I0 gX_RendererGFX_Model_MeshEmissiveScan"):self.model_c.index(
            "//opencode: load `<path>.materials.json`")]
        self.assertIn("mi < meshModel->meshCount", scan)
        self.assertIn("if (mi < gX_GFX_MODEL_MESH_MASK)", scan)
        self.assertIn("!perMesh && !model->glbData", self.model_c)
        self.assertIn("matIdx < 0 || matIdx >= m.materialCount", draw)
        planar = self.draw_c[self.draw_c.index(
            "gfx_planar_capture_mesh_maps"):self.draw_c.index(
            "gX_RendererGFX_Draw_PointShadows")]
        self.assertIn("defaultTexture", planar)
        self.assertIn("!= defaultTexture", planar)
        self.assertIn("model->texturePurpose[textureSlot]", planar)
        self.assertIn("injectedNormalMapID", planar)

    def test_zero_id_injected_maps_preserve_native_fallback(self):
        texture_h = (ROOT / "src/renderer/gfx/texture.h").read_text()
        self.assertIn("gfx_injected_texture_ready", texture_h)
        self.assertIn("texture->wrapper.texture.id > 0", texture_h)
        planar = self.draw_c[self.draw_c.index(
            "gfx_planar_capture_mesh_maps"):self.draw_c.index(
            "gX_RendererGFX_Draw_PointShadows")]
        self.assertIn("if (gfx_injected_texture_ready(texture))", planar)
        self.assertNotIn("if (texture) maps[purpose]", planar)
        self.assertNotIn("if (texture) maps[gX_MATERIAL_MAP_NORMAL]", planar)
        bind = self.model_c[self.model_c.index(
            "gfx_model_bind_injected_maps"):self.model_c.index(
            "gfx_model_injected_albedo_texture")]
        self.assertIn("gfx_injected_texture_ready(tex)", bind)
        self.assertIn("gfx_injected_texture_ready(injTex)", bind)
        gate = (ROOT / "scripts/gfx_planar_material_check.py").read_text()
        for token in ("make_injected_fixture", "GX_T_TEXTURE_ZERO_ID_PATH",
                      "TEXTURE_ZERO_ID: path=",
                      "zero-ID injected texture hook did not activate",
                      "zero-ID injected map changed planar fallback",
                      "np.array_equal(injected_zero, injected_resident)"):
            self.assertIn(token, gate)


if __name__ == "__main__":
    unittest.main()
