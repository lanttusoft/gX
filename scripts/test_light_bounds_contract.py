#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: L02/L03 lighting bounds contract. The fixed tile grid must reject
#   oversized views before writes, and shadow slots outside the shared
#   six-layer range must be skipped rather than clamped.

from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLUSTERS_H = ROOT / "src/renderer/gfx/clusters.h"
CLUSTERS_C = ROOT / "src/renderer/gfx/clusters.c"
SHADER_C = ROOT / "src/renderer/gfx/shader.c"
LIGHT_H = ROOT / "src/renderer/gfx/light.h"
DRAW_C = ROOT / "src/renderer/gfx/draw.c"
TESTS = ROOT / "src/main_tests.c"
CHECK = ROOT / "scripts/light_bounds_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class LightBoundsContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clusters_h = CLUSTERS_H.read_text()
        cls.clusters_c = CLUSTERS_C.read_text()
        cls.shader_c = SHADER_C.read_text()
        cls.light_h = LIGHT_H.read_text()
        cls.draw_c = DRAW_C.read_text()
        cls.tests = TESTS.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_tile_grid_has_dimension_admission(self):
        for token in ("gX_RendererGFX_LightClusters_Admit",
                      "gX_RendererGFX_LightClusters_TileCount",
                      "1 + (extent - 1) / GX_CLUSTER_TILE",
                      "GX_CLUSTER_TILE", "GX_CLUSTER_GRID_SIDE"):
            self.assertIn(token, self.clusters_h)
        self.assertNotIn("(width + GX_CLUSTER_TILE - 1)", self.clusters_h)
        self.assertIn("gX_RendererGFX_LightClusters_TileCount(rw)", self.clusters_c)
        self.assertNotIn("(rw + GX_CLUSTER_TILE - 1)", self.clusters_c)
        self.assertIn("!gX_RendererGFX_LightClusters_Admit(rw, rh)",
                      self.clusters_c)
        self.assertIn("gfx->clusters.gridValid = 0;", self.clusters_c)
        self.assertIn("gfx->clusters.gridValid = 1;", self.clusters_c)
        self.assertIn("gfx->clusters.gridValid", self.shader_c)

    #ai: GX-I349 — clear exactly the compact active tile span, not the fixed tail.
    def test_clear_covers_only_active_grid_span(self):
        self.assertEqual(
            self.clusters_c.count(
                "Cluster_ClearActiveGrid(grid, tilesX, tilesY);"), 1)
        self.assertNotIn(
            "memset(grid, 0, sizeof(gX_U32) * GX_CLUSTER_GRID_MAX * 2);",
            self.clusters_c)
        build_start = self.clusters_c.index(
            "gX_I0 gX_RendererGFX_LightClusters_Build(")
        build_end = self.clusters_c.index(
            "\ngX_I0 gX_RendererGFX_LightClusters_Init(", build_start)
        build = self.clusters_c[build_start:build_end]
        self.assertNotIn("memset(gfx->clusters.grid", build)
        self.assertNotIn("sizeof(gfx->clusters.grid)", build)
        self.assertNotIn("GX_CLUSTER_GRID_MAX", build)
        start = self.clusters_c.index(
            "static gX_I0 Cluster_ClearActiveGrid(")
        end = self.clusters_c.index("\n}\n", start) + 3
        helper = self.clusters_c[start:end]
        self.assertIn(
            "sizeof(gX_U32) * 2u * (size_t)tilesX * (size_t)tilesY",
            helper)
        probe = r'''
#include <assert.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
typedef void gX_I0;
typedef int gX_I32;
typedef unsigned int gX_U32;
#define GX_CLUSTER_GRID_SIDE 256
''' + helper + r'''
static gX_U32 grid[GX_CLUSTER_GRID_SIDE * GX_CLUSTER_GRID_SIDE * 2];
static void fill(gX_U32 value)
{
    size_t i;
    for (i = 0; i < sizeof(grid) / sizeof(grid[0]); i++)
        grid[i] = value;
}
int main(void)
{
    const size_t full = sizeof(grid) / sizeof(grid[0]);
    size_t i;
    fill(0xA5A5A5A5u);
    Cluster_ClearActiveGrid(grid, 1, 1);
    Cluster_ClearActiveGrid(grid, 64, 48);
    for (i = 0; i < 64u * 48u * 2u; i++) assert(grid[i] == 0u);
    for (; i < full; i++) assert(grid[i] == 0xA5A5A5A5u);

    fill(0x5A5A5A5Au);
    Cluster_ClearActiveGrid(grid, 1, 1);
    assert(grid[0] == 0u && grid[1] == 0u);
    for (i = 2; i < full; i++) assert(grid[i] == 0x5A5A5A5Au);

    fill(0x13579BDFu);
    Cluster_ClearActiveGrid(NULL, 64, 48);
    Cluster_ClearActiveGrid(grid, 0, 48);
    Cluster_ClearActiveGrid(grid, 64, 0);
    Cluster_ClearActiveGrid(grid, -1, 48);
    Cluster_ClearActiveGrid(grid, 64, -1);
    Cluster_ClearActiveGrid(grid, GX_CLUSTER_GRID_SIDE + 1, 1);
    Cluster_ClearActiveGrid(grid, 1, GX_CLUSTER_GRID_SIDE + 1);
    for (i = 0; i < full; i++) assert(grid[i] == 0x13579BDFu);

    fill(0xA5A5A5A5u);
    Cluster_ClearActiveGrid(grid, GX_CLUSTER_GRID_SIDE, GX_CLUSTER_GRID_SIDE);
    for (i = 0; i < full; i++) assert(grid[i] == 0u);
    puts("CLUSTER_CLEAR_ACTIVE: PASS");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(
                prefix="gx_cluster_clear_", dir="/tmp/opencode") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", str(path / "probe.c"),
                            "-o", str(path / "probe")], check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            self.assertIn("CLUSTER_CLEAR_ACTIVE: PASS", result.stdout)

    #ai: GX-I349 — each light writes only its own bank inside the requested tile rectangle.
    def test_tile_rect_writes_only_matching_bank(self):
        self.assertIn("Cluster_OrTileRect(grid, tilesX, 0, tilesX - 1,",
                      self.clusters_c)
        self.assertIn(
            "Cluster_OrTileRect(grid, tilesX, x0, x1, y0, y1, slot);",
            self.clusters_c)
        self.assertNotIn("grid[2 * (ty * tilesX + tx)] |= lo;",
                         self.clusters_c)
        start = self.clusters_c.index("static gX_I0 Cluster_OrTileRect(")
        end = self.clusters_c.index("\n}\n", start) + 3
        helper = self.clusters_c[start:end]
        probe = r'''
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
typedef void gX_I0;
typedef int gX_I32;
typedef unsigned int gX_U32;
''' + helper + r'''
static gX_U32 grid[4u * 3u * 2u];
static void reset(void)
{
    size_t i;
    for (i = 0; i < sizeof(grid) / sizeof(grid[0]); i++)
        grid[i] = (i % 2u == 0u) ? 0x11111110u : 0x22222222u;
}
static gX_U32 at(gX_I32 x, gX_I32 y, gX_I32 word)
{
    return grid[2u * ((size_t)y * 4u + (size_t)x) + (size_t)word];
}
static void check_all(gX_U32 low, gX_U32 high)
{
    size_t i;
    for (i = 0; i < 12u; i++)
    {
        assert(grid[2u * i] == low);
        assert(grid[2u * i + 1u] == high);
    }
}
int main(void)
{
    size_t i;
    reset();
    Cluster_OrTileRect(grid, 4, 1, 2, 1, 1, 2u);
    assert(at(1, 1, 0) == 0x11111114u && at(2, 1, 0) == 0x11111114u);
    assert(at(1, 1, 1) == 0x22222222u && at(2, 1, 1) == 0x22222222u);
    assert(at(0, 1, 0) == 0x11111110u && at(3, 1, 0) == 0x11111110u);
    assert(at(1, 0, 0) == 0x11111110u && at(1, 2, 0) == 0x11111110u);

    reset();
    Cluster_OrTileRect(grid, 4, 0, 3, 0, 2, 0u);
    check_all(0x11111111u, 0x22222222u);
    reset();
    Cluster_OrTileRect(grid, 4, 0, 3, 0, 2, 31u);
    check_all(0x91111110u, 0x22222222u);
    reset();
    Cluster_OrTileRect(grid, 4, 0, 3, 0, 2, 32u);
    check_all(0x11111110u, 0x22222223u);
    reset();
    Cluster_OrTileRect(grid, 4, 0, 3, 0, 2, 63u);
    check_all(0x11111110u, 0xA2222222u);
    reset();
    Cluster_OrTileRect(grid, 4, 0, 3, 0, 2, 0u);
    Cluster_OrTileRect(grid, 4, 0, 3, 0, 2, 31u);
    Cluster_OrTileRect(grid, 4, 0, 3, 0, 2, 32u);
    Cluster_OrTileRect(grid, 4, 0, 3, 0, 2, 63u);
    check_all(0x91111111u, 0xA2222223u);

    reset();
    Cluster_OrTileRect(NULL, 4, 0, 3, 0, 2, 0u);
    Cluster_OrTileRect(grid, 4, 2, 1, 0, 2, 0u);
    Cluster_OrTileRect(grid, 4, 0, 3, 2, 1, 0u);
    Cluster_OrTileRect(grid, 4, 0, 3, 0, 2, 64u);
    Cluster_OrTileRect(grid, 4, -1, 2, 0, 2, 0u);
    Cluster_OrTileRect(grid, 4, 0, 3, -1, 1, 0u);
    Cluster_OrTileRect(grid, 0, 0, 0, 0, 0, 0u);
    for (i = 0; i < 12u; i++)
    {
        assert(grid[2u * i] == 0x11111110u);
        assert(grid[2u * i + 1u] == 0x22222222u);
    }
    puts("CLUSTER_TILE_RECT: PASS");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(
                prefix="gx_cluster_rect_", dir="/tmp/opencode") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", str(path / "probe.c"),
                            "-o", str(path / "probe")], check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            self.assertIn("CLUSTER_TILE_RECT: PASS", result.stdout)

    def test_point_shadow_slot_is_rejected_not_clamped(self):
        self.assertIn("gX_RendererGFX_PointShadow_SlotAdmit", self.light_h)
        self.assertIn("gX_RendererGFX_PointShadow_AdmitLights", self.light_h)
        self.assertIn("gX_RendererGFX_PointShadow_SlotAdmit(lightIdx)",
                      self.draw_c)
        self.assertIn("POINT_SHADOW: skip authored slot", self.draw_c)
        self.assertNotIn("lightIdx >= gX_GFX_MAX_POINT_SHADOW_LIGHTS",
                         self.draw_c)
        self.assertNotIn("lightIdx = gX_GFX_MAX_POINT_SHADOW_LIGHTS - 1",
                         self.draw_c)

    def test_native_cases_and_gate(self):
        for token in ("LIGHT_BOUNDS: PASS", "4097", "5120",
                      "layers 5/6/256",
                      "gX_RendererGFX_PointShadow_SlotAdmit(64)",
                      "gX_RendererGFX_PointShadow_AdmitLights(256) != 42"):
            self.assertIn(token, self.tests)
        for token in ("LIGHT_BOUNDS: PASS", "CAPABILITY_ADMISSION: PASS",
                      "LIMITS_FAILURE_SAFETY: PASS",
                      "unit_result.validate", "require_suite=True"):
            self.assertIn(token, self.check)
        self.assertIn("light-bounds-check", self.makefile)
        self.assertIn('script = "light_bounds_check.py"', self.gates)

    def test_reduced_palette_disables_skinning_above_effective_cap(self):
        model_c = (ROOT / "src/renderer/gfx/model.c").read_text()
        self.assertGreaterEqual(
            model_c.count("if (model->model.skeleton.boneCount > gfx_model_bone_upload_cap())"),
            2)
        self.assertNotIn("> gX_GFX_SKIN_MAX_BONES)", model_c)

        def extract(marker):
            start = model_c.index(marker)
            end = model_c.index("\n}\n", start) + 3
            return model_c[start:end]

        probe = r'''
#include <assert.h>
#include <stddef.h>
typedef void gX_I0;
typedef int gX_I1;
typedef int gX_I32;
typedef struct { void *boneIndices; void *boneWeights; } gX_Mesh;
typedef struct {
    gX_Mesh *meshes;
    gX_I32 meshCount;
    struct { gX_I32 boneCount; } skeleton;
} gX_RendererGFX_ModelInner;
typedef struct { gX_RendererGFX_ModelInner model; } gX_RendererGFX_Model;
typedef struct { gX_I32 maxBonePalette; } gX_RHI_Caps;
#define gX_GFX_SKIN_MAX_BONES 128
static gX_RHI_Caps TestCaps;
static gX_I32 LastSkin = -1;
static const gX_RHI_Caps *gX_RHI_GetCaps(gX_I0) { return &TestCaps; }
static gX_I0 gX_RHI_UniformInt(gX_I32 location, gX_I32 value)
{
    assert(location == 7);
    LastSkin = value;
}
''' + extract("static gX_I32 gfx_model_bone_upload_cap(gX_I0)\n{") + "\n" + extract(
    "static gX_I0 gX_RendererGFX_Model_MeshSkinning(") + r'''
int main(void)
{
    gX_Mesh mesh = {(void *)1, (void *)1};
    gX_RendererGFX_Model model = {0};
    model.model.meshes = &mesh;
    model.model.meshCount = 1;
    TestCaps.maxBonePalette = 64;
    model.model.skeleton.boneCount = 64;
    gX_RendererGFX_Model_MeshSkinning(&model, 7, 0);
    assert(LastSkin == 1);
    model.model.skeleton.boneCount = 65;
    gX_RendererGFX_Model_MeshSkinning(&model, 7, 0);
    assert(LastSkin == 0);
    TestCaps.maxBonePalette = 32;
    model.model.skeleton.boneCount = 32;
    gX_RendererGFX_Model_MeshSkinning(&model, 7, 0);
    assert(LastSkin == 1);
    model.model.skeleton.boneCount = 33;
    gX_RendererGFX_Model_MeshSkinning(&model, 7, 0);
    assert(LastSkin == 0);
    TestCaps.maxBonePalette = 0;
    model.model.skeleton.boneCount = 128;
    gX_RendererGFX_Model_MeshSkinning(&model, 7, 0);
    assert(LastSkin == 1);
    model.model.skeleton.boneCount = 129;
    gX_RendererGFX_Model_MeshSkinning(&model, 7, 0);
    assert(LastSkin == 0);
    mesh.boneWeights = NULL;
    TestCaps.maxBonePalette = 64;
    model.model.skeleton.boneCount = 64;
    gX_RendererGFX_Model_MeshSkinning(&model, 7, 0);
    assert(LastSkin == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="gx_skin_palette_",
                                         dir="/tmp/opencode") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", str(path / "probe.c"),
                            "-o", str(path / "probe")], check=True)
            subprocess.run([str(path / "probe")], check=True)

    def test_capability_admission_profiles_and_bindings(self):
        caps_h = (ROOT / "src/rhi/rhi_caps.h").read_text()
        caps_c = (ROOT / "src/rhi/rhi_caps.c").read_text()
        caps_enums = (ROOT / "src/rhi/rhi_enums.h").read_text()
        utils_h = (ROOT / "src/common/utils/shader.h").read_text()
        utils_c = (ROOT / "src/common/utils/shader.c").read_text()
        gfx_shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        wrapper_shader = (ROOT / "src/wrappers/shader.c").read_text()
        for token in ("maxFragmentTextureUnits", "maxVertexTextureUnits",
                      "maxBonePalette", "maxInstancePalette"):
            self.assertIn(token, caps_h)
        for token in ("maxFragmentTextureUnits", "maxVertexTextureUnits",
                      "maxBonePalette", "maxInstancePalette"):
            self.assertIn(token, caps_c)
        self.assertIn("gX_RHI_MAX_VERTEX_TEXTURE_IMAGE_UNITS", caps_enums)
        for token in ("gX_Shader_PaletteLimits",
                      "gX_RHI_CapsPaletteLimits",
                      "gX_Shader_MaxLevelForCaps",
                      "gX_Shader_AdmitSamplerInterface",
                      "gX_Shader_AdmitSamplerSlot"):
            self.assertIn(token, utils_h)
        self.assertIn("GX_SHADER_VERTEX_RESERVED_COMPONENTS 256u", caps_h)
        for token in ("effective >= 23u", "effective >= 19u",
                      "effective >= 12u", "highestUnit >= combined",
                      "288u", "3328u", "level > 5u"):
            self.assertNotIn(token, utils_h)
        for token in ("effective >= 23u", "effective >= 19u",
                      "effective >= 12u", "highestUnit >= combined"):
            self.assertIn(token, utils_c)
        self.assertIn("GX_SHADER_VERTEX_RESERVED_COMPONENTS 256u", caps_h)
        self.assertIn("gX_RHI_CapsPaletteLimits", caps_c)
        for token in ("288u", "3328u", "level > 5u"):
            self.assertIn(token, caps_c)
        self.assertIn("gX_Shader_MaxLevelForCaps(caps)", utils_c)
        self.assertIn("GX_SHADER_TYPE_COUNT", utils_c)
        for token in ("GX_BONE_PALETTE_SIZE %u",
                      "GX_INSTANCE_PALETTE_SIZE %u",
                      "GFX_SHADER_SAMPLER/BUDGET: rejected",
                      "gfx_shader_active_sampler_count"):
            self.assertIn(token, gfx_shader)
        self.assertIn("gX_Shader_AdmitSamplerSlot", utils_c)
        self.assertIn("gX_Shader_AdmitSamplerSlot", wrapper_shader)
        for path in ("resources/shader/standard.vert",
                     "resources/shader/gfx_depth.vert",
                     "resources/shader/gfx_pointdepth.vert"):
            text = (ROOT / path).read_text()
            self.assertIn("GX_BONE_PALETTE_SIZE", text)
            self.assertIn("uniform mat4 boneMatrices[GX_BONE_PALETTE_SIZE];",
                          text)
        self.assertIn("GX_INSTANCE_PALETTE_SIZE",
                      (ROOT / "resources/shader/standard.vert").read_text())
        model_c = (ROOT / "src/renderer/gfx/model.c").read_text()
        self.assertIn("maxBonePalette", model_c)
        self.assertIn("maxInstancePalette", model_c)
        for token in ("CAPABILITY_ADMISSION: PASS",
                      "gX_Shader_MaxLevelForCaps(&caps) != 3",
                      "gX_Shader_AdmitSamplerInterface(&caps, 1, 0, 31)",
                      "bones != 32 || instances != 16",
                      "bones != 64 || instances != 32",
                      "bones != 128 || instances != 64"):
            self.assertIn(token, self.tests)

    # [ai: idea=GX-I301, reason="opt-in limited-unit standard shader preview contract"]
    def test_low_sampler_preview_contract(self):
        gfx_shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        frag = (ROOT / "resources/shader/standard.frag").read_text()
        for token in ("GX_LOW_SAMPLER_FRAG",
                      'getenv("GX_LOW_SAMPLER_FRAG")',
                      'strstr((const char *)shader->fragPath, "standard.frag")',
                      "if (lowSampler) q = 0;",
                      "#define GX_LOW_SAMPLER_FRAG 1",
                      "LOW_SAMPLER: reduced standard shader interface",
                      "fragment_units=%d active<=15",
                      "gfx_shader_tex_unit"):
            self.assertIn(token, gfx_shader)
        self.assertIn("#ifndef GX_LEAN_RELEASE", gfx_shader)
        self.assertNotIn("fragUnits < 32", gfx_shader)
        for token in ("gX_GFX_TEXUNIT_LOW_SAMPLER_POINT_SHADOW",
                      "gX_GFX_TEXUNIT_LOW_SAMPLER_LIGHT_GRID",
                      "gX_GFX_TEXUNIT_LOW_SAMPLER_DETAIL_NORMAL",
                      "gX_GFX_TEXUNIT_LOW_SAMPLER_DETAIL_HEIGHT"):
            self.assertIn(token, (ROOT / "src/renderer/gfx/constants.h").read_text())
        self.assertIn("gfx_shader_tex_unit(gX_GFX_TEXUNIT_DETAIL_NORMAL)",
                      (ROOT / "src/renderer/gfx/draw.c").read_text())
        self.assertIn("gfx_shader_tex_unit(gX_GFX_TEXUNIT_DETAIL_HEIGHT)",
                      (ROOT / "src/renderer/gfx/model.c").read_text())
        for token in ("#ifndef GX_LOW_SAMPLER_FRAG",
                      "#if GX_LOW_SAMPLER_FRAG",
                      "#if !GX_LOW_SAMPLER_FRAG",
                      "#define GX_LOW_SAMPLER_FRAG 0",
                      "GX_SAMPLE_SSAO", "GX_COOKIE_SAMPLE",
                      "uniform sampler2D planarOwnerMap",
                      "uniform sampler2D terrainAlbedoMap, terrainDetailMap",
                      "uniform sampler2D lightmapMap",
                      "uniform sampler2D gXProbeProxySky",
                      "uniform samplerCube cubeMapB",
                      "uniform sampler2D reflTex",
                      "uniform sampler2D planarDepthMap",
                      "uniform sampler2D ssaoMap",
                      "uniform sampler2D contactMap",
                      "uniform sampler2D lightsCookieAtlas",
                      "gX_MaterialAlbedo", "gX_LightmapContribution",
                      "gX_Proxy_Sky"):
            self.assertIn(token, frag)
        self.assertGreaterEqual(frag.count("#if !GX_LOW_SAMPLER_FRAG"), 10)
        gate = (ROOT / "scripts/hw_report_check.py").read_text()
        for token in ("run_low_sampler_probe", "GX_LOW_SAMPLER_FRAG",
                      "GX_T_SAMPLER_AUDIT", "LOW_SAMPLER_FIXED_UNITS",
                      "LOW_SAMPLER: reduced standard shader interface",
                      "PROGRAM_SAMPLER: label=resources/shader/standard"):
            self.assertIn(token, gate)

    # [ai: idea=GX-I301, reason="opt-in reversible low-GPU preview contract"]
    def test_low_gpu_preview_contract(self):
        load = (ROOT / "src/renderer/gfx/load.c").read_text()
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        gate = (ROOT / "scripts/hw_report_check.py").read_text()
        docs = (ROOT / "docs/hardware.md").read_text()
        for token in ('getenv("GX_LOW_GPU_PREVIEW")',
                      "gX_RendererGFX_LowGpuPreview_Enabled",
                      "gX_RendererGFX_LowGpuPreview_Apply",
                      "LOW_GPU_PREVIEW: active",
                      "preset=0 quality=0 msaa=0 rt_diet=1",
                      "auto_exposure=0 pbr_auto_raise=0"):
            self.assertIn(token, load)
        for token in ("gfx_low_gpu_preview_step",
                      "gX_RendererGFX_LowGpuPreview_Enabled",
                      "gX_RendererGFX_LowGpuPreview_Apply",
                      "gX_RendererGFX_Textures_ApplyFilter"):
            self.assertIn(token, update)
        self.assertIn("gX_RendererGFX_LowGpuPreview_Enabled",
                      (ROOT / "src/renderer/gfx/load.h").read_text())
        self.assertIn("PRESET_SAVE: rejected while GX_LOW_GPU_PREVIEW",
                      (ROOT / "src/renderer/gfx/schema.c").read_text())
        editor = (ROOT / "src/tools/gfx/gfx_editor.cpp").read_text()
        for token in ("#ifndef GX_LEAN_RELEASE",
                      "gfx_preset_preview_save_blocked",
                      "gfx_preset_preview_save_refuse",
                      "Save disabled while GX_LOW_GPU_PREVIEW is active",
                      "PRESET_SAVE: rejected while GX_LOW_GPU_PREVIEW"):
            self.assertIn(token, editor)
        self.assertIn("if (light->castShadows && !light->sun)",
                      (ROOT / "src/renderer/gfx/light.c").read_text())
        self.assertIn("GX_T_POINT_SHADOW_PLACEHOLDER_FIRST",
                      (ROOT / "src/renderer/gfx/light.c").read_text())
        self.assertIn("gX_RendererGFX_RT_VirtualAdmit",
                      (ROOT / "src/renderer/gfx/texture.c").read_text())
        self.assertIn("gX_RendererGFX_RT_BytesFor",
                      (ROOT / "src/renderer/gfx/texture.c").read_text())
        caps = (ROOT / "src/rhi/rhi_caps.c").read_text()
        bindless = (ROOT / "src/rhi/rhi_bindless.c").read_text()
        self.assertIn("glMakeTextureHandleNonResidentARB", caps)
        self.assertIn("glMakeTextureHandleNonResidentARB", bindless)
        self.assertNotIn("glReleaseTextureHandleResidentARB", caps)
        self.assertNotIn("glReleaseTextureHandleResidentARB", bindless)
        self.assertIn("gX_RendererGFX_Feature_HasSsgi",
                      (ROOT / "src/renderer/gfx/velocity.c").read_text())
        self.assertIn("gX_RendererGFX_RT_VramReserve",
                      (ROOT / "src/renderer/gfx/light.c").read_text())
        self.assertIn("gX_RendererGFX_RT_VramRelease",
                      (ROOT / "src/renderer/gfx/load.c").read_text())
        self.assertIn("locked by GX_LOW_GPU_PREVIEW",
                      (ROOT / "src/tools/gfx/render_panel.cpp").read_text())
        for token in ('getenv("GX_LOW_GPU_PREVIEW")',
                      "GX_LOW_SAMPLER_FRAG"):
            self.assertIn(token, shader)
        for token in ("run_low_gpu_probe", "validate_low_gpu_log",
                      "validate_low_sampler_log", "validate_presented_shot",
                      "validate_low_gpu_reload_probe",
                      "run_software_gl_probe", "SOFTWARE_GL_ENV",
                      "renderer_class",
                      "run_point_shadow_deny_probe",
                      "derive_profile_expectations",
                      "WEAK_BASELINE",
                      "GX_LOW_GPU_PREVIEW",
                      "PBR model requires MEDIUM quality"):
            self.assertIn(token, gate)
        self.assertIn("GX_LOW_GPU_PREVIEW", docs)

    def test_limits_failure_safety_contract(self):
        particle_h = (ROOT / "src/renderer/gfx/particle.h").read_text()
        particle_c = (ROOT / "src/renderer/gfx/particle.c").read_text()
        weather_h = (ROOT / "src/renderer/gfx/weather.h").read_text()
        weather_c = (ROOT / "src/renderer/gfx/weather.c").read_text()
        splat_h = (ROOT / "src/renderer/gfx/splat.h").read_text()
        splat_c = (ROOT / "src/renderer/gfx/splat.c").read_text()
        self.assertIn("gX_RendererGFX_Particle_Capable", particle_h)
        self.assertIn("!caps->isGLES && caps->hasCompute && caps->hasSSBO",
                      particle_h)
        self.assertIn("gX_RendererGFX_Particle_Capable(caps, gX_GL.hasCompute, gX_GL.hasSSBO)",
                      particle_c)
        self.assertLess(
            particle_c.index("gX_RendererGFX_Particle_Capable(caps"),
            particle_c.index('gX_RHI_Buffer_Create("particle_ssbo")'))
        for token in ("GX_T_PARTICLE_ALLOC_FAIL",
                      "Particles: buffer allocation failed — disabled",
                      "Particle_ReleaseGPU(p)",
                      "gX_F32 *zero = Particle_AllocateZero(sz);"):
            self.assertIn(token, particle_c)
        for token in ("buffersReady", "GX_T_WEATHER_ALLOC_FAIL_AT",
                      "buffersReady = 1;", "Weather_FreeCPU(weather);"):
            self.assertIn(token, weather_h + weather_c)
        self.assertIn("if (!weather->buffersReady)", weather_c)
        self.assertLess(weather_c.index("if (!weather->buffersReady)"),
                        weather_c.index("if (gX_RHI_GetCaps()->isGLES)"))
        for token in ("buffersReady", "initFailed", "GX_T_SPLAT_ALLOC_FAIL_AT",
                      "GX_T_SPLAT_SHADER_FAIL",
                      "Splat: render shader failed — disabled",
                      "candidateVao", "candidateVbo", "candidateProg"):
            self.assertIn(token, splat_h + splat_c)
        self.assertIn("if (!splat->buffersReady)", splat_c)
        self.assertIn("!splat->initFailed", splat_c)
        for token in ("LIMITS_FAILURE_SAFETY: PASS", "particle_profiles=7",
                      "weather_faults=%u splat_faults=%u"):
            self.assertIn(token, self.tests)


    def test_cookie_ssbo_cluster_failure_safety(self):
        shader_c = (ROOT / "src/renderer/gfx/shader.c").read_text()
        common_h = (ROOT / "src/renderer/gfx/common.h").read_text()
        self.assertIn("cookieAtlasReady", common_h)
        for token in ("GX_T_COOKIE_STAGING_FAIL",
                      "COOKIE_ATLAS: bounded tile fallback cleared atlas",
                      "COOKIE_ATLAS: staging allocation failed; publication aborted",
                      "cookiesReady", "cookieFallback.id"):
            self.assertIn(token, shader_c)
        self.assertLess(
            shader_c.index('gX_RHI_Tex_Upload(gfx->common.cookieAtlasTex, gX_RHI_TEXTURE_2D, 0, 0, 0,'),
            shader_c.index('gfx->common.cookieAtlasReady = 1;'))
        self.assertIn("GX_T_LIGHT_SSBO_FAIL_FRAME", shader_c)
        for token in ("gfx_light_ssbo_storage_ok", "rlGetShaderBufferSize",
                      "gX_RHI_Buffer_Create(", "gX_RHI_Buffer_Delete(",
                      "actual >= capacity"):
            self.assertIn(token, shader_c)
        self.assertIn("LIGHT_SSBO: allocation rejected", shader_c)
        self.assertIn("LIGHT_SSBO: storage update rejected", shader_c)
        self.assertIn("LIGHT_SSBO: storage recovered", shader_c)
        self.assertLess(
            shader_c.index("gfx->clusters.lightSsbo = rlLoadShaderBuffer("),
            shader_c.index("gX_Shader_SetValue_Int(shader->shader,shader->locations.lightsAmountLoc, (gX_I32)usedLightCount);", shader_c.index("#ifdef GX_COMPUTE")))
        self.assertLess(
            shader_c.index("gfx_light_ssbo_storage_ok(gfx->clusters.lightSsbo,"),
            shader_c.index("gX_Shader_SetValue_Int(shader->shader,shader->locations.lightsAmountLoc, (gX_I32)usedLightCount);", shader_c.index("#ifdef GX_COMPUTE")))
        self.assertIn("lightStorageReady && gfx->clusters.lightSsbo > 0", shader_c)
        for token in ("INT32_MAX", "gX_RendererGFX_LightClusters_TileCount"):
            self.assertIn(token, self.tests)

    #[ai: idea=GX-I248, reason="pin env-conditional weather overrides and final count clamps"]
    def test_weather_editor_override_persistence_contract(self):
        weather_c = (ROOT / "src/renderer/gfx/weather.c").read_text()
        apply_block = weather_c[
            weather_c.index("static gX_I0 Weather_ApplyRainEnv("):
            weather_c.index("static gX_F32 *Weather_AllocateF32")]
        for token in (
            "if (seedHook && seedHook[0])",
            "if (rateHook && rateHook[0])",
            "if (windHook && windHook[0])",
            "if (speedHook && speedHook[0])",
            "if (weather->targetCount < 0) weather->targetCount = 0;",
            "if (weather->targetCount > gX_WEATHER_SNOW_MAX)",
            "if (weather->rainTarget < 0) weather->rainTarget = 0;",
            "if (weather->rainTarget > (gX_I32)gX_WEATHER_RAIN_MAX)",
            "if (weather->fogTarget < 0) weather->fogTarget = 0;",
            "if (weather->fogTarget > (gX_I32)gX_WEATHER_FOGSPRITE_MAX)",
            "weather->fogWindZ = weather->fogWindX * 0.60f;",
        ):
            self.assertIn(token, apply_block)
        for token in ("weather->targetCount = 448;",
                      "weather->rainTarget = 384;",
                      "weather->fogTarget = 28;"):
            self.assertNotIn(token, apply_block)
        self.assertIn("test_weather_editor_persistence.py", self.makefile)
        manifest = (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text()
        self.assertIn("test_weather_editor_persistence.py", manifest)

if __name__ == "__main__":
    unittest.main()
