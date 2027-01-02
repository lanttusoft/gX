#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: L02/L03 lighting bounds contract. The fixed tile grid must reject
#   oversized views before writes, and shadow slots outside the shared
#   six-layer range must be skipped rather than clamped.

from pathlib import Path
import re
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


# [ai: idea=GX-I366] extract a C function through its closing brace.
def function_block(source, signature):
    start = source.index(signature)
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise AssertionError(f"unterminated function {signature}")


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
        self.assertNotIn("Cluster_OrTileRect(grid, tilesX, 0, tilesX - 1,",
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

    # [ai: idea=GX-I349] full-coverage lights batch both banks over active tiles.
    def test_full_coverage_masks_batch_active_grid(self):
        grid_start = self.clusters_c.index(
            "static gX_U32 Cluster_BuildCpuGrid")
        grid_end = self.clusters_c.index(
            "static gX_I0 Cluster_CheckParity", grid_start)
        build = self.clusters_c[grid_start:grid_end]
        for token in (
                "gX_U32 fullLow = 0;", "gX_U32 fullHigh = 0;",
                "gX_I1 cleared = 0;",
                "        if (coverage == 2)\n        {\n            if (slot < 32u)\n                fullLow |= 1u << slot;\n            else if (slot < 64u)\n                fullHigh |= 1u << (slot - 32u);\n            continue;\n        }\n        if (!cleared)\n        {\n            Cluster_ClearActiveGrid(grid, tilesX, tilesY);\n            cleared = 1;\n        }",
                "if (fullLow || fullHigh || !cleared)\n    {\n        Cluster_ApplyAllTiles(grid, tilesX, tilesY, fullLow, fullHigh,\n            (gX_I1)!cleared);\n    }"):
            self.assertIn(token, build)
        self.assertNotIn("Cluster_OrTileRect(grid, tilesX, 0,", build)

        def extract(start_marker):
            start = self.clusters_c.index(start_marker)
            end = self.clusters_c.index("\n}\n", start) + 3
            return self.clusters_c[start:end]

        probe = r'''
#include <assert.h>
#include <math.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
typedef void gX_I0;
typedef _Bool gX_I1;
typedef int gX_I32;
typedef unsigned int gX_U32;
typedef unsigned long long gX_U64;
typedef float gX_F32;
typedef double gX_F64;
typedef struct { gX_F32 x, y, z; } gX_F32v3;
typedef struct { gX_F32 m[16]; } gX_Matrix;
#define GX_CLUSTER_GRID_SIDE 256
#define GX_CLUSTER_TILE 16
#define gX_GFX_MAX_LIGHTS_SSBO 64u
#define gX_DEG2RAD 0.0174532925f
#define gX_LOG_NOTICE 0
typedef struct {
    gX_I32 type;
    gX_F32v3 pos;
    gX_F32 brightness;
    gX_F32 attenConst;
    gX_F32 attenLinear;
    gX_F32 attenQuad;
} gX_RendererGFX_ShadeLight;
typedef struct {
    gX_RendererGFX_ShadeLight lights[65];
    gX_I1 used[65];
    gX_U32 span;
} gX_RendererGFX_ShadeLights;
typedef struct { gX_RendererGFX_ShadeLights shadeLights; } gX_RendererGFX;
typedef struct {
    gX_I1 radiusTrace;
#ifndef GX_LEAN_RELEASE
    gX_I1 nonfiniteSet;
    gX_U32 nonfiniteSlot;
#endif
} ClusterEnv;
static ClusterEnv probeEnv;
static const ClusterEnv *Cluster_Env(void) { return &probeEnv; }
typedef struct {
    gX_I32 renderWidth;
    gX_I32 renderHeight;
    gX_U64 frameCount;
} ProbeMainData;
static ProbeMainData maindata = { 128, 96, 0 };
typedef struct {
    gX_Matrix renderView;
    struct { gX_F32 fovy; gX_F32v3 position; } render3D;
    struct { gX_F32 near; gX_F32 far; } frustum;
} ProbeCamera;
static ProbeCamera camera;
typedef struct {
    gX_I32 kind;
    gX_F64 distance;
} gX_RendererGFX_ClusterRadiusResult;
static gX_RendererGFX_ClusterRadiusResult
gX_RendererGFX_ClusterRadius_Policy(gX_F32 brightness,
    gX_F32 attenConst, gX_F32 attenLinear, gX_F32 attenQuad)
{
    gX_RendererGFX_ClusterRadiusResult result = {0, 0.0};
    (void)brightness;
    (void)attenConst;
    (void)attenLinear;
    (void)attenQuad;
    return result;
}
static gX_Matrix gX_Matrix_Perspective(gX_F32 fovy, gX_F32 aspect,
    gX_F32 nearPlane, gX_F32 farPlane)
{
    gX_Matrix matrix = {{0}};
    (void)fovy;
    (void)aspect;
    (void)nearPlane;
    (void)farPlane;
    return matrix;
}
static void probe_trace(gX_I32 level, const char *format, ...)
{
    (void)level;
    (void)format;
}
#define gX_TraceLog_GFX(...) probe_trace(__VA_ARGS__)
static gX_I32 Cluster_LightScreen(const gX_RendererGFX_ShadeLight *light,
    gX_F32v3 cameraPos, gX_F32 nearPlane,
    const gX_Matrix *view, const gX_Matrix *proj,
    gX_F32 projScaleY, gX_I32 width, gX_I32 height,
    gX_F32 *screenX, gX_F32 *screenY, gX_F32 *screenRadius)
{
    (void)cameraPos;
    (void)nearPlane;
    (void)view;
    (void)proj;
    (void)projScaleY;
    (void)width;
    (void)height;
    *screenX = light->pos.x;
    *screenY = light->pos.y;
    *screenRadius = light->pos.z;
    return light->type;
}
''' + extract("static gX_I0 Cluster_ClearActiveGrid(") + "\n" + extract(
    "static gX_I0 Cluster_OrTileRect(") + "\n" + extract(
    "static gX_I0 Cluster_ApplyAllTiles(") + "\n" + extract(
    "static gX_U32 Cluster_BuildCpuGrid(") + r'''
static gX_U32 refBuild(gX_RendererGFX *gfx, gX_U32 *grid,
    gX_I32 tilesX, gX_I32 tilesY)
{
    gX_U32 usedCount = 0;
    Cluster_ClearActiveGrid(grid, tilesX, tilesY);
    gX_RendererGFX_ShadeLights *shade = &gfx->shadeLights;
    gX_U32 slotLimit = shade->span;
#ifdef GX_COMPUTE
    if (slotLimit > gX_GFX_MAX_LIGHTS_SSBO)
        slotLimit = gX_GFX_MAX_LIGHTS_SSBO;
#else
    if (slotLimit > 32u) slotLimit = 32u;
#endif
    for (gX_U32 slot = 0; slot < slotLimit; slot++)
    {
        if (!shade->used[slot]) continue;
        gX_RendererGFX_ShadeLight light = shade->lights[slot];
        gX_F32 cx = 0.0f, cy = 0.0f, sr = 0.0f;
        gX_I32 coverage = Cluster_LightScreen(&light, camera.render3D.position,
            camera.frustum.near, &camera.renderView, &camera.renderView,
            1.0f, maindata.renderWidth, maindata.renderHeight, &cx, &cy, &sr);
        usedCount++;
        if (coverage == 0) continue;
        if (coverage == 2)
        {
            Cluster_OrTileRect(grid, tilesX, 0, tilesX - 1,
                0, tilesY - 1, slot);
            continue;
        }
        gX_I32 x0 = (gX_I32)floorf((cx - sr) / GX_CLUSTER_TILE);
        gX_I32 x1 = (gX_I32)floorf((cx + sr) / GX_CLUSTER_TILE);
        gX_I32 y0 = (gX_I32)floorf((cy - sr) / GX_CLUSTER_TILE);
        gX_I32 y1 = (gX_I32)floorf((cy + sr) / GX_CLUSTER_TILE);
        x0 = x0 < 0 ? 0 : x0;
        y0 = y0 < 0 ? 0 : y0;
        x1 = x1 >= tilesX ? tilesX - 1 : x1;
        y1 = y1 >= tilesY ? tilesY - 1 : y1;
        Cluster_OrTileRect(grid, tilesX, x0, x1, y0, y1, slot);
    }
    return usedCount;
}
static gX_U32 actual[8u * 6u * 2u + 4u];
static gX_U32 expected[8u * 6u * 2u + 4u];
static void resetGrids(gX_U32 value)
{
    size_t i;
    for (i = 0; i < sizeof(actual) / sizeof(actual[0]); i++)
    {
        actual[i] = value;
        expected[i] = value;
    }
}
static void compareBuild(gX_RendererGFX *gfx)
{
    size_t i;
    gX_U32 actualCount = Cluster_BuildCpuGrid(gfx, actual, 8, 6);
    gX_U32 expectedCount = refBuild(gfx, expected, 8, 6);
    assert(actualCount == expectedCount);
    for (i = 0; i < sizeof(actual) / sizeof(actual[0]); i++)
        assert(actual[i] == expected[i]);
}
static void clearLights(gX_RendererGFX *gfx)
{
    memset(gfx, 0, sizeof(*gfx));
}
static void setLight(gX_RendererGFX *gfx, gX_U32 slot, gX_I32 kind,
    gX_F32 cx, gX_F32 cy, gX_F32 radius)
{
    gfx->shadeLights.used[slot] = 1;
    gfx->shadeLights.lights[slot].type = kind;
    gfx->shadeLights.lights[slot].pos.x = cx;
    gfx->shadeLights.lights[slot].pos.y = cy;
    gfx->shadeLights.lights[slot].pos.z = radius;
}
int main(void)
{
    gX_RendererGFX gfx;
    size_t i;
    camera.render3D.fovy = 60.0f;
    camera.frustum.near = 0.1f;
    camera.frustum.far = 1000.0f;
    clearLights(&gfx);
    resetGrids(0xFEEDBEEFu);
    compareBuild(&gfx);
    assert(actual[0] == 0u && actual[1] == 0u);
    assert(actual[8u * 6u * 2u] == 0xFEEDBEEFu);
    assert(actual[8u * 6u * 2u + 3u] == 0xFEEDBEEFu);

    clearLights(&gfx);
    gfx.shadeLights.span = 2;
    setLight(&gfx, 0, 1, 20.0f, 20.0f, 5.0f);
    resetGrids(0x12345670u);
    compareBuild(&gfx);
    for (i = 0; i < 48u; i++)
    {
        gX_U32 low = (i == 0u || i == 1u || i == 8u || i == 9u) ? 1u : 0u;
        assert(actual[2u * i] == low);
        assert(actual[2u * i + 1u] == 0u);
    }
    assert(actual[96] == 0x12345670u);

    clearLights(&gfx);
    gfx.shadeLights.span = 1;
    setLight(&gfx, 0, 2, 0.0f, 0.0f, 0.0f);
    resetGrids(0xFFFFFFFFu);
    compareBuild(&gfx);
    for (i = 0; i < 48u; i++)
    {
        assert(actual[2u * i] == 1u);
        assert(actual[2u * i + 1u] == 0u);
    }
    assert(actual[96] == 0xFFFFFFFFu);

    clearLights(&gfx);
    gfx.shadeLights.span = 32;
    setLight(&gfx, 0, 2, 0.0f, 0.0f, 0.0f);
    setLight(&gfx, 31, 2, 0.0f, 0.0f, 0.0f);
    resetGrids(0xA5A5A5A5u);
    compareBuild(&gfx);
    for (i = 0; i < 48u; i++)
    {
        assert(actual[2u * i] == 0x80000001u);
        assert(actual[2u * i + 1u] == 0u);
    }

    clearLights(&gfx);
    gfx.shadeLights.span = 4;
    setLight(&gfx, 0, 2, 0.0f, 0.0f, 0.0f);
    setLight(&gfx, 1, 1, 20.0f, 20.0f, 5.0f);
    setLight(&gfx, 2, 2, 0.0f, 0.0f, 0.0f);
    setLight(&gfx, 3, 1, 100.0f, 80.0f, 1.0f);
    resetGrids(0x0F0F0F0Fu);
    compareBuild(&gfx);
    assert(actual[2u * 0] == 0x07u);
    assert(actual[2u * 0 + 1u] == 0x00u);
    assert(actual[96] == 0x0F0F0F0Fu);

    clearLights(&gfx);
    gfx.shadeLights.span = 2;
    setLight(&gfx, 0, 1, 20.0f, 20.0f, 5.0f);
    setLight(&gfx, 1, 2, 0.0f, 0.0f, 0.0f);
    resetGrids(0xFFFFFF00u);
    compareBuild(&gfx);

    clearLights(&gfx);
    gfx.shadeLights.span = 2;
    setLight(&gfx, 0, 0, 0.0f, 0.0f, 0.0f);
    setLight(&gfx, 1, 2, 0.0f, 0.0f, 0.0f);
    resetGrids(0x01010101u);
    compareBuild(&gfx);

    clearLights(&gfx);
    gfx.shadeLights.span = 2;
    setLight(&gfx, 0, 2, 0.0f, 0.0f, 0.0f);
    resetGrids(0xFFFFFFFFu);
    compareBuild(&gfx);
    clearLights(&gfx);
    gfx.shadeLights.span = 1;
    setLight(&gfx, 0, 1, 20.0f, 20.0f, 5.0f);
    compareBuild(&gfx);
    clearLights(&gfx);
    gfx.shadeLights.span = 0;
    compareBuild(&gfx);
    assert(actual[96] == 0xFFFFFFFFu);
#ifdef GX_COMPUTE
    clearLights(&gfx);
    gfx.shadeLights.span = 35;
    setLight(&gfx, 5, 2, 0.0f, 0.0f, 0.0f);
    setLight(&gfx, 32, 2, 0.0f, 0.0f, 0.0f);
    setLight(&gfx, 33, 1, 20.0f, 20.0f, 5.0f);
    resetGrids(0x33333333u);
    compareBuild(&gfx);
    for (i = 0; i < 48u; i++)
    {
        gX_U32 high = (i == 0u || i == 1u || i == 8u || i == 9u)
            ? 0x03u : 0x01u;
        assert(actual[2u * i] == 0x20u);
        assert(actual[2u * i + 1u] == high);
    }
    assert(actual[96] == 0x33333333u);
    clearLights(&gfx);
    gfx.shadeLights.span = 35;
    setLight(&gfx, 5, 2, 0.0f, 0.0f, 0.0f);
    setLight(&gfx, 32, 2, 0.0f, 0.0f, 0.0f);
    resetGrids(0x55555555u);
    compareBuild(&gfx);
    for (i = 0; i < 48u; i++)
    {
        assert(actual[2u * i] == 0x20u);
        assert(actual[2u * i + 1u] == 0x01u);
    }
    assert(actual[96] == 0x55555555u);
#endif
    puts("CLUSTER_CPU_BUILD: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_COMPUTE",),
                        ("-DGX_COMPUTE", "-DGX_LEAN_RELEASE")):
            with tempfile.TemporaryDirectory(
                    prefix="gx_cluster_build_",
                    dir="/tmp/opencode") as directory:
                path = Path(directory)
                (path / "probe.c").write_text(probe)
                subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                                "-Wextra", "-Werror", *defines,
                                str(path / "probe.c"),
                                "-o", str(path / "probe"), "-lm"], check=True)
                result = subprocess.run([str(path / "probe")], check=True,
                                        capture_output=True, text=True)
                self.assertIn("CLUSTER_CPU_BUILD: PASS", result.stdout)

        helper = extract("static gX_I0 Cluster_ApplyAllTiles(")
        probe = r'''
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
typedef void gX_I0;
typedef _Bool gX_I1;
typedef int gX_I32;
typedef unsigned int gX_U32;
#define GX_CLUSTER_GRID_SIDE 256
''' + helper + r'''
static gX_U32 grid[5u * 3u * 2u];
static void fill_grid(gX_U32 value)
{
    size_t i;
    for (i = 0; i < sizeof(grid) / sizeof(grid[0]); i++)
        grid[i] = value;
}
static void check_tiles(gX_U32 low, gX_U32 high)
{
    size_t i;
    for (i = 0; i < 12u; i++)
    {
        assert(grid[2u * i] == low);
        assert(grid[2u * i + 1u] == high);
    }
    for (i = 24u; i < 30u; i++)
        assert(grid[i] == 0x12345670u);
}
int main(void)
{
    static gX_U32 edge[257u * 2u];
    size_t i;
    fill_grid(0x12345670u);
    Cluster_ApplyAllTiles(grid, 4, 3, 0x1u, 0x2u, 1);
    check_tiles(0x1u, 0x2u);
    fill_grid(0x12345670u);
    Cluster_ApplyAllTiles(grid, 4, 3, 0x1u, 0u, 1);
    check_tiles(0x1u, 0u);
    fill_grid(0x12345670u);
    Cluster_ApplyAllTiles(grid, 4, 3, 0u, 0x2u, 1);
    check_tiles(0u, 0x2u);
    fill_grid(0x12345670u);
    Cluster_ApplyAllTiles(grid, 4, 3, 0x1u, 0u, 0);
    check_tiles(0x12345671u, 0x12345670u);
    fill_grid(0x12345670u);
    Cluster_ApplyAllTiles(grid, 4, 3, 0u, 0x2u, 0);
    check_tiles(0x12345670u, 0x12345672u);
    fill_grid(0x12345670u);
    Cluster_ApplyAllTiles(grid, 4, 3, 0x1u, 0x2u, 0);
    check_tiles(0x12345671u, 0x12345672u);
    fill_grid(0x12345670u);
    Cluster_ApplyAllTiles(grid, 4, 3, 0u, 0u, 0);
    check_tiles(0x12345670u, 0x12345670u);
    fill_grid(0x12345670u);
    Cluster_ApplyAllTiles(grid, 4, 3, 0u, 0u, 1);
    check_tiles(0u, 0u);
    fill_grid(0x12345670u);
    Cluster_ApplyAllTiles(grid, 1, 1, 0x11u, 0x22u, 1);
    assert(grid[0] == 0x11u && grid[1] == 0x22u);
    for (i = 2u; i < sizeof(grid) / sizeof(grid[0]); i++)
        assert(grid[i] == 0x12345670u);
    for (i = 0; i < sizeof(edge) / sizeof(edge[0]); i++)
        edge[i] = 0x11111111u;
    Cluster_ApplyAllTiles(edge, GX_CLUSTER_GRID_SIDE, 1, 0xAAu, 0x55u, 1);
    for (i = 0; i < GX_CLUSTER_GRID_SIDE; i++)
    {
        assert(edge[2u * i] == 0xAAu);
        assert(edge[2u * i + 1u] == 0x55u);
    }
    assert(edge[GX_CLUSTER_GRID_SIDE * 2u] == 0x11111111u);
    assert(edge[GX_CLUSTER_GRID_SIDE * 2u + 1u] == 0x11111111u);
    fill_grid(0x12345670u);
    Cluster_ApplyAllTiles(NULL, 4, 3, 1u, 2u, 1);
    Cluster_ApplyAllTiles(grid, 0, 3, 1u, 2u, 1);
    Cluster_ApplyAllTiles(grid, 4, 0, 1u, 2u, 1);
    Cluster_ApplyAllTiles(grid, -1, 3, 1u, 2u, 1);
    Cluster_ApplyAllTiles(grid, 4, -1, 1u, 2u, 1);
    Cluster_ApplyAllTiles(grid, GX_CLUSTER_GRID_SIDE + 1, 3, 1u, 2u, 1);
    Cluster_ApplyAllTiles(grid, 4, GX_CLUSTER_GRID_SIDE + 1, 1u, 2u, 1);
    for (i = 0; i < sizeof(grid) / sizeof(grid[0]); i++)
        assert(grid[i] == 0x12345670u);
    puts("CLUSTER_FULL_MASKS: PASS");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(
                prefix="gx_cluster_masks_", dir="/tmp/opencode") as directory:
            path = Path(directory)
            (path / "probe.c").write_text(probe)
            subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                            "-Wextra", "-Werror", str(path / "probe.c"),
                            "-o", str(path / "probe")], check=True)
            result = subprocess.run([str(path / "probe")], check=True,
                                    capture_output=True, text=True)
            self.assertIn("CLUSTER_FULL_MASKS: PASS", result.stdout)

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

    #ai: GX-I366 slice 1 — palette presence is required before enabling skinning.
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
    void *boneMatrices;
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
    model.model.boneMatrices = (void *)1;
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
    mesh.boneWeights = (void *)1;
    model.model.boneMatrices = NULL;
    gX_RendererGFX_Model_MeshSkinning(&model, 7, 0);
    assert(LastSkin == 0);
    model.model.boneMatrices = (void *)1;
    model.model.skeleton.boneCount = 0;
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

    #ai: GX-I366 slice 1 — per-mesh point-shadow caster selection and GLB alpha fallback.
    def test_point_shadow_skinned_and_mixed_blend_casters(self):
        model_c = (ROOT / "src/renderer/gfx/model.c").read_text()
        model_h = (ROOT / "src/renderer/gfx/model.h").read_text()
        material_h = (ROOT / "src/renderer/gfx/material_contract.h").read_text()
        draw_c = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("gX_RendererGFX_Model_PointShadow_NeedsPerMesh",
                      model_h)
        self.assertIn("gX_RendererGFX_Model_PointShadow_NeedsPerMesh(mp)",
                      draw_c)
        self.assertNotIn("gX_RendererGFX_Model_PointShadow_NeedsCutout(mp)",
                         draw_c)
        self.assertIn("static gX_I1 gfx_model_mesh_primitive_blend(",
                      model_c)
        self.assertIn("static gX_I1 gfx_model_mesh_glb_alpha(", model_c)
        self.assertIn("gX_RHI_UniformInt(gfx->pointDepth.useSkinningLoc, 0);",
                      draw_c)
        self.assertIn("!model->model.boneMatrices || "
                      "model->model.skeleton.boneCount <= 0", model_c)
        self.assertIn("material->alphaMode", model_c)
        self.assertEqual(model_c.count(
            "if (gfx_model_mesh_primitive_blend(model, mi, NULL)) continue;"),
            2)
        self.assertIn('"GX_SKIN_TRACE: pass=point model=%s bones=%d '
                      'uploaded=%d cap=%d"', model_c)
        draw_start = model_c.index("gX_RendererGFX_Model_Draw(")
        draw_end = model_c.index(
            "\ngX_I1 gX_RendererGFX_Model_Draw_Occluded(", draw_start)
        main_draw = model_c[draw_start:draw_end]
        self.assertIn("gfx_model_mesh_primitive_blend(\n                model, mi, &bFac)",
                      main_draw)
        self.assertIn("gX_I1 needBlend = !depthMode && primitiveBlend;",
                      main_draw)
        helper_start = model_c.index(
            "gX_I1 gX_RendererGFX_Model_PointShadow_DrawMeshes(")
        helper_end = model_c.index("\n}\n", helper_start) + 3
        draw_meshes = model_c[helper_start:helper_end]
        for token in ("gfx->pointDepth.boneMatricesLoc",
                      "gX_RHI_UniformMatrix(gfx->pointDepth.boneMatricesLoc",
                      "gX_RendererGFX_Model_MeshSkinning(model,",
                      "gX_Raw_Mesh_Draw(model->model.meshes[mi])",
                      "gfx_model_mesh_primitive_blend(model, mi, NULL)"):
            self.assertIn(token, draw_meshes)
        inst_start = model_c.index(
            "gX_I1 gX_RendererGFX_Model_PointShadow_DrawInstancedMeshes(")
        inst_end = model_c.index("\n}\n", inst_start) + 3
        self.assertIn("gfx_model_mesh_primitive_blend(model, mi, NULL)",
                      model_c[inst_start:inst_end])

        def extract(source, marker_text):
            start = source.index(marker_text)
            end = source.index("\n}\n", start) + 3
            return source[start:end]

        probe = r'''
#include <assert.h>
#include <stddef.h>
typedef void gX_I0;
typedef int gX_I1;
typedef int gX_I32;
typedef float gX_F32;
typedef struct { void *boneIndices; void *boneWeights; } gX_Mesh;
typedef struct {
    gX_I32 meshCount;
    gX_I32 materialCount;
    gX_Mesh *meshes;
    gX_I32 *meshMaterial;
} gX_ModelInner;
typedef struct {
    gX_I32 alphaMode;
    gX_F32 alphaCutoff;
    gX_F32 blendOpacity;
} gX_RendererGFX_GLB_Material;
typedef struct {
    gX_I32 materialCount;
    gX_I32 sourceMaterialCount;
    gX_I32 *alphaModes;
    gX_F32 *alphaCutoffs;
    gX_F32 *blendOpacities;
    gX_RendererGFX_GLB_Material *materials;
    gX_I1 hasBlendedMaterials;
} gX_RendererGFX_GLB_Data;
typedef struct {
    gX_I1 enableAlphaTest;
    gX_F32 alphaCutoff;
} gX_ModelParams;
typedef struct {
    gX_ModelInner model;
    gX_ModelParams params;
    gX_RendererGFX_GLB_Data *glbData;
} gX_RendererGFX_Model;
static gX_I1 TestCutout;
static gX_I1 gX_RendererGFX_Model_PointShadow_NeedsCutout(
    const gX_RendererGFX_Model *model)
{
    (void)model;
    return TestCutout;
}
''' + extract(material_h, "static inline gX_I32 gfx_glb_material_index(") + "\n" + extract(
            model_c, "static gX_I1 gfx_model_mesh_glb_alpha(") + "\n" + extract(
            model_c, "static gX_I1 gfx_model_mesh_alpha_cutout(") + "\n" + extract(
            model_c, "static gX_I1 gfx_model_mesh_primitive_blend(") + "\n" + extract(
            model_c, "gX_I1 gX_RendererGFX_Model_PointShadow_NeedsPerMesh(") + r'''
int main(void)
{
    gX_Mesh meshes[3] = {{0}};
    gX_I32 meshMaterial[3] = {0, 1, 0};
    gX_RendererGFX_Model model = {0};
    model.model.meshCount = 1;
    model.model.materialCount = 2;
    model.model.meshes = meshes;
    model.model.meshMaterial = meshMaterial;
    assert(gfx_model_mesh_primitive_blend(&model, 0, NULL) == 0);
    assert(gX_RendererGFX_Model_PointShadow_NeedsPerMesh(&model) == 0);
    meshes[0].boneIndices = (void *)1;
    assert(gX_RendererGFX_Model_PointShadow_NeedsPerMesh(&model) == 1);
    meshes[0].boneIndices = NULL;
    meshes[0].boneWeights = (void *)1;
    assert(gX_RendererGFX_Model_PointShadow_NeedsPerMesh(&model) == 1);
    meshes[0].boneWeights = NULL;
    TestCutout = 1;
    assert(gX_RendererGFX_Model_PointShadow_NeedsPerMesh(&model) == 1);
    TestCutout = 0;

    gX_I32 alphaModes[2] = {0, 2};
    gX_F32 alphaCutoffs[2] = {0.5f, 0.25f};
    gX_F32 opacities[2] = {1.0f, 0.65f};
    gX_RendererGFX_GLB_Material materials[2] = {
        {0, 0.5f, 1.0f}, {2, 0.25f, 0.65f}};
    gX_RendererGFX_GLB_Data glb = {0};
    glb.materialCount = 2;
    glb.sourceMaterialCount = 2;
    glb.alphaModes = alphaModes;
    glb.alphaCutoffs = alphaCutoffs;
    glb.blendOpacities = opacities;
    glb.materials = materials;
    glb.hasBlendedMaterials = 1;
    model.glbData = &glb;
    model.model.meshCount = 3;
    model.model.meshMaterial = meshMaterial;
    gX_F32 opacity = -1.0f;
    assert(gfx_model_mesh_primitive_blend(&model, 0, &opacity) == 0);
    assert(opacity == 1.0f);
    assert(gfx_model_mesh_primitive_blend(&model, 1, &opacity) == 1);
    assert(opacity == 0.65f);
    meshMaterial[0] = 1;
    assert(gfx_model_mesh_primitive_blend(&model, 0, NULL) == 1);
    assert(gX_RendererGFX_Model_PointShadow_NeedsPerMesh(&model) == 1);
    meshMaterial[0] = 0;
    assert(gfx_model_mesh_primitive_blend(&model, 0, NULL) == 0);
    meshMaterial[1] = 0;
    assert(gX_RendererGFX_Model_PointShadow_NeedsPerMesh(&model) == 0);
    meshMaterial[1] = 1;
    assert(gX_RendererGFX_Model_PointShadow_NeedsPerMesh(&model) == 1);

    gX_I32 maskMode[2] = {1, 0};
    gX_F32 maskOpacity[2] = {1.0f, 0.5f};
    glb.alphaModes = maskMode;
    glb.blendOpacities = maskOpacity;
    meshMaterial[0] = 0;
    meshMaterial[1] = 1;
    assert(gfx_model_mesh_primitive_blend(&model, 0, NULL) == 0);
    assert(gfx_model_mesh_primitive_blend(&model, 1, NULL) == 1);
    assert(gfx_model_mesh_primitive_blend(&model, 2, NULL) == 0);

    gX_I32 blendOpacityOne[2] = {0, 2};
    gX_F32 blendOneValues[2] = {1.0f, 1.0f};
    glb.alphaModes = blendOpacityOne;
    glb.blendOpacities = blendOneValues;
    meshMaterial[0] = 0;
    meshMaterial[1] = 1;
    assert(gfx_model_mesh_primitive_blend(&model, 1, &opacity) == 1);
    assert(opacity == 1.0f);

    gX_I32 cutoffMode[2] = {0, 1};
    gX_F32 cutoffValues[2] = {0.5f, 0.23f};
    gX_F32 cutoffOpacity[2] = {1.0f, 1.0f};
    glb.alphaModes = cutoffMode;
    glb.alphaCutoffs = cutoffValues;
    glb.blendOpacities = cutoffOpacity;
    meshMaterial[0] = 0;
    meshMaterial[1] = 1;
    gX_F32 resolvedCutoff = -1.0f;
    model.params.enableAlphaTest = 0;
    model.params.alphaCutoff = 0.91f;
    assert(gfx_model_mesh_alpha_cutout(&model, 1, &resolvedCutoff) == 1);
    assert(resolvedCutoff == 0.23f);
    model.params.enableAlphaTest = 1;
    assert(gfx_model_mesh_alpha_cutout(&model, 1, &resolvedCutoff) == 1);
    assert(resolvedCutoff == 0.91f);
    model.params.enableAlphaTest = 0;

    glb.alphaModes = NULL;
    glb.alphaCutoffs = NULL;
    glb.blendOpacities = NULL;
    materials[0].alphaMode = 0;
    materials[0].blendOpacity = 1.0f;
    materials[1].alphaMode = 2;
    materials[1].blendOpacity = 1.0f;
    meshMaterial[0] = 0;
    meshMaterial[1] = 1;
    assert(gfx_model_mesh_primitive_blend(&model, 0, NULL) == 0);
    assert(gfx_model_mesh_primitive_blend(&model, 1, NULL) == 1);
    materials[1].alphaMode = 0;
    materials[1].blendOpacity = 0.4f;
    assert(gfx_model_mesh_primitive_blend(&model, 1, NULL) == 1);
    materials[1].blendOpacity = 1.0f;
    assert(gfx_model_mesh_primitive_blend(&model, 1, NULL) == 0);

    materials[1].alphaMode = 1;
    materials[1].alphaCutoff = 0.37f;
    gX_F32 cutoff = -1.0f;
    model.params.enableAlphaTest = 0;
    model.params.alphaCutoff = 0.9f;
    assert(gfx_model_mesh_alpha_cutout(&model, 1, &cutoff) == 1);
    assert(cutoff == 0.37f);
    model.params.enableAlphaTest = 1;
    assert(gfx_model_mesh_alpha_cutout(&model, 1, &cutoff) == 1);
    assert(cutoff == 0.9f);
    model.params.enableAlphaTest = 0;

    gX_I32 alphaModesOffset[2] = {0, 2};
    gX_F32 offsetOpacity[2] = {1.0f, 0.5f};
    glb.alphaModes = alphaModesOffset;
    glb.alphaCutoffs = alphaCutoffs;
    glb.blendOpacities = offsetOpacity;
    glb.sourceMaterialCount = 2;
    glb.materialCount = 3;
    model.model.materialCount = 3;
    gX_I32 offsetMaterial[1] = {2};
    model.model.meshMaterial = offsetMaterial;
    model.model.meshCount = 1;
    assert(gfx_model_mesh_primitive_blend(&model, 0, NULL) == 1);
    offsetMaterial[0] = 0;
    assert(gfx_model_mesh_primitive_blend(&model, 0, NULL) == 0);

    opacity = -1.0f;
    assert(gfx_model_mesh_primitive_blend(NULL, 0, &opacity) == 0);
    assert(opacity == 1.0f);
    assert(gfx_model_mesh_primitive_blend(&model, 99, NULL) == 0);
    assert(gfx_model_mesh_primitive_blend(&model, -1, NULL) == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="gx_point_caster_",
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

    #ai: GX-I366 slice 2 — shadow/far range semantics and uniform/SSBO tuple contract.
    def test_point_shadow_pcf_far_is_lit_and_range_is_shadow_only(self):
        shadow = (ROOT / "resources/shader/common/shadow.glsl").read_text()
        frag = (ROOT / "resources/shader/standard.frag").read_text()
        clusters = re.sub(r"//[^\n]*", "", (ROOT / "src/renderer/gfx/clusters.c").read_text())
        guard = "if (!(farPlane > 0.0) || currentDepth > farPlane) return 0.0;"
        pcf = shadow[shadow.index("float gX_PointShadow_PCF("):]
        self.assertIn(guard, pcf)
        self.assertLess(pcf.index(guard), pcf.index("texture(sm,"))
        self.assertNotIn("shadowRange", clusters)
        uses = [line for line in frag.splitlines()
                if "L_SHADOWRANGE" in line
                and not line.strip().startswith("#define")]
        self.assertEqual(len(uses), 3)
        for line in uses:
            self.assertNotIn("continue", line)
        for token in (
                "worldDist > L_SHADOWRANGE(i)) continue",
                "worldDistP > L_SHADOWRANGE(i)) continue",
                "dist > L_SHADOWRANGE(i))",
                "if (L_SHADOWRANGE(i) > 0.0) {"):
            self.assertNotIn(token, frag)

    def test_shadow_publish_tuple_matches_uniform_and_ssbo_rules(self):
        helper_start = self.shader_c.index(
            "typedef struct gfx_shadow_publish_slot")
        cookie = function_block(
            self.shader_c, "static gX_I0 gfx_upload_cookie_lights(")
        cookie_start = self.shader_c.index(
            "static gX_I0 gfx_upload_cookie_lights(", helper_start)
        helper = self.shader_c[helper_start:cookie_start]
        ssbo_start = self.shader_c.index(
            "static gX_I0 gfx_upload_compute_light_ssbo")
        ssbo_end = self.shader_c.index(
            "static gX_I0 gfx_upload_world_shadows", ssbo_start)
        ssbo = self.shader_c[ssbo_start:ssbo_end]
        uniform_start = self.shader_c.index(
            "static gX_I0 gfx_upload_world_shadows")
        uniform_end = self.shader_c.index(
            "gX_I0 gX_RendererGFX_Shader_UploadWorldShadows", uniform_start)
        uniform = self.shader_c[uniform_start:uniform_end]

        def norm(text):
            return re.sub(r"\s+", " ", text).strip()

        for token in ("gfx_shadow_publish_eval", "out->cookie",
                      "out->cookie = 1;", "out->cookieRect = "
                      "gfx->common.cookieRects[slot];",
                      "out->range = light->shadowRange;",
                      "out->farPlane = light->shadowFar;",
                      "gX_RendererGFX_Shadow_FrameCurrent(",
                      "light->castShadows && light->shadowDepth.id > 0"):
            self.assertIn(token, norm(helper))
        for token in (
                "gfx_shadow_publish_eval(gfx, ci, shadowFrame, &publish);",
                "disabledCookieFlags", "disabledCookieRects",
                "gX_RendererGFX_CookieAtlas_Rebuild(gfx);",
                "gX_RHI_UniformVec4(shader->locations.lightsCookieRectsLoc,",
                "gX_RHI_Uniform_IntArray(shader->locations.lightsCookieEnabledLoc,"):
            self.assertIn(token, norm(cookie))
        self.assertIn("gfx_shadow_publish_eval(gfx, slot, shadowFrame, &publish);",
                      norm(ssbo))
        for token in (
                "d[18] = (gX_F32)((light->sun ? 1 : 0) + "
                "(light->castShadows ? 2 : 0) + (publish.cookie ? 4 : 0));",
                "d[19] = publish.range;",
                "d[20] = publish.farPlane;",
                "if (publish.cookie) {",
                "rlReadShaderBuffer(gfx->clusters.lightSsbo, readback,",
                "SHADOW_SSBO: frame=%llu stage=%s flags=%.9g"):
            self.assertIn(token, norm(ssbo))
        self.assertIn("gfx_shadow_publish_eval(gfx, li, shadowFrame, &publish);",
                      norm(uniform))
        self.assertIn("publish.farPlane", uniform)
        self.assertIn("publish.range", uniform)
        self.assertIn("cookieRect0=", uniform)
        slot_start = self.light_h.index(
            "static inline gX_I1 gX_RendererGFX_PointShadow_SlotAdmit")
        slot_end = self.light_h.index("\n}\n", slot_start) + 3
        frame_start = self.light_h.index(
            "static inline gX_I1 gX_RendererGFX_Shadow_FrameCurrent")
        frame_end = self.light_h.index("\n}\n", frame_start) + 3
        admission = (self.light_h[slot_start:slot_end] + "\n"
                     + self.light_h[frame_start:frame_end])

        probe = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
typedef void gX_I0;
typedef int gX_I1;
typedef int gX_I32;
typedef unsigned int gX_U32;
typedef unsigned long long gX_U64;
typedef float gX_F32;
typedef struct { gX_F32 x, y, width, height; } gX_Rectangle;
typedef struct { gX_U32 id; } gX_Texture;
typedef struct {
    gX_I1 cookieEnabled;
    gX_I1 castShadows;
    gX_F32 shadowFar;
    gX_F32 shadowRange;
    gX_Texture shadowDepth;
} gX_RendererGFX_Light;
typedef struct { gX_I1 USED; } gX_HeapMeta;
typedef struct {
    gX_RendererGFX_Light *data;
    gX_HeapMeta *meta;
    gX_U32 amount;
} gX_Heap;
#define gX_GFX_MAX_POINT_SHADOW_LIGHTS 64
typedef struct {
    gX_I1 ENABLE_COOKIES;
    gX_I1 ENABLE_POINT_SHADOWS;
} gX_RendererGFX_State;
typedef struct { gX_U64 pointFrame[128]; } gX_RendererGFX_ShadowState;
#ifdef GX_COMPUTE
#define GX_COOKIE_MAX 64u
#else
#define GX_COOKIE_MAX 32u
#endif
typedef struct {
    gX_I1 cookieAtlasReady;
    gX_U32 cookieAtlasTex;
    gX_U32 pointShadowMaxLights;
    gX_Rectangle cookieRects[GX_COOKIE_MAX];
} gX_RendererGFX_Common;
typedef struct {
    gX_RendererGFX_State state;
    gX_RendererGFX_ShadowState shadowState;
    gX_RendererGFX_Common common;
    gX_Heap lights;
} gX_RendererGFX;
''' + admission + r'''
''' + helper + r'''
static void seed(gX_RendererGFX_Light *light, gX_HeapMeta *meta,
    gX_RendererGFX *gfx, gX_U32 slot, gX_F32 far, gX_F32 range)
{
    meta[slot].USED = 1;
    light[slot].cookieEnabled = 1;
    light[slot].castShadows = 1;
    light[slot].shadowFar = far;
    light[slot].shadowRange = range;
    light[slot].shadowDepth.id = 9;
    gfx->shadowState.pointFrame[slot] = 17;
}
int main(void)
{
    gX_RendererGFX_Light lights[65];
    gX_HeapMeta meta[65];
    gX_RendererGFX gfx;
    gfx_shadow_publish_slot out;
    gX_U32 i;
    memset(lights, 0, sizeof(lights));
    memset(meta, 0, sizeof(meta));
    memset(&gfx, 0, sizeof(gfx));
    gfx.lights.data = lights;
    gfx.lights.meta = meta;
    gfx.lights.amount = 65;
    gfx.state.ENABLE_COOKIES = 1;
    gfx.state.ENABLE_POINT_SHADOWS = 1;
    gfx.common.cookieAtlasReady = 1;
    gfx.common.cookieAtlasTex = 7;
    gfx.common.pointShadowMaxLights = 64;
    for (i = 0; i < GX_COOKIE_MAX; i++)
    {
        gfx.common.cookieRects[i].x = (gX_F32)i + 1.0f;
        gfx.common.cookieRects[i].y = (gX_F32)i + 2.0f;
        gfx.common.cookieRects[i].width = 0.5f;
        gfx.common.cookieRects[i].height = 0.25f;
    }
    seed(lights, meta, &gfx, 0, 13.5f, 5.25f);

    gfx_shadow_publish_eval(&gfx, 0, 17, &out);
    assert(out.farPlane == 13.5f && out.range == 5.25f);
    assert(out.cookie == 1 && out.cookieRect.x == 1.0f
        && out.cookieRect.y == 2.0f && out.cookieRect.width == 0.5f
        && out.cookieRect.height == 0.25f);

    gfx_shadow_publish_eval(&gfx, 0, 18, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f);
    assert(out.cookie == 1 && out.cookieRect.x == 1.0f);

    gfx.state.ENABLE_COOKIES = 0;
    gfx_shadow_publish_eval(&gfx, 0, 17, &out);
    assert(out.farPlane == 13.5f && out.range == 5.25f);
    assert(out.cookie == 0 && out.cookieRect.x == 0.0f
        && out.cookieRect.y == 0.0f && out.cookieRect.width == 0.0f
        && out.cookieRect.height == 0.0f);
    gfx.state.ENABLE_COOKIES = 1;

    gfx.common.cookieAtlasReady = 0;
    gfx_shadow_publish_eval(&gfx, 0, 17, &out);
    assert(out.cookie == 0 && out.cookieRect.width == 0.0f);
    gfx.common.cookieAtlasReady = 1;
    gfx.common.cookieAtlasTex = 0;
    gfx_shadow_publish_eval(&gfx, 0, 17, &out);
    assert(out.cookie == 0 && out.cookieRect.width == 0.0f);
    gfx.common.cookieAtlasTex = 7;

    lights[0].castShadows = 0;
    gfx_shadow_publish_eval(&gfx, 0, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f);
    assert(out.cookie == 1 && out.cookieRect.x == 1.0f);
    lights[0].castShadows = 1;

    lights[0].shadowDepth.id = 0;
    gfx_shadow_publish_eval(&gfx, 0, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f);
    lights[0].shadowDepth.id = 9;

    gfx.state.ENABLE_POINT_SHADOWS = 0;
    gfx_shadow_publish_eval(&gfx, 0, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f);
    gfx.state.ENABLE_POINT_SHADOWS = 1;

    gfx.common.pointShadowMaxLights = 0;
    gfx_shadow_publish_eval(&gfx, 0, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f && out.cookie == 1);
    gfx.common.pointShadowMaxLights = 64;

    seed(lights, meta, &gfx, 1, 11.0f, 3.0f);
    meta[1].USED = 0;
    gfx_shadow_publish_eval(&gfx, 1, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f && out.cookie == 0);

    seed(lights, meta, &gfx, 32, 7.0f, 2.0f);
    gfx_shadow_publish_eval(&gfx, 32, 17, &out);
    assert(out.farPlane == 7.0f && out.range == 2.0f);
#ifdef GX_COMPUTE
    assert(out.cookie == 1 && out.cookieRect.x == 33.0f);
#else
    assert(out.cookie == 0 && out.cookieRect.x == 0.0f);
#endif

    seed(lights, meta, &gfx, 63, 10.0f, 4.0f);
    gfx_shadow_publish_eval(&gfx, 63, 17, &out);
    assert(out.farPlane == 10.0f && out.range == 4.0f);
#ifdef GX_COMPUTE
    assert(out.cookie == 1 && out.cookieRect.x == 64.0f);
#else
    assert(out.cookie == 0 && out.cookieRect.x == 0.0f);
#endif

    gfx.lights.amount = 63;
    gfx_shadow_publish_eval(&gfx, 63, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f && out.cookie == 0);
    gfx.lights.amount = 65;

    gfx.common.pointShadowMaxLights = 63;
    gfx_shadow_publish_eval(&gfx, 63, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f);
#ifdef GX_COMPUTE
    assert(out.cookie == 1 && out.cookieRect.x == 64.0f);
#else
    assert(out.cookie == 0 && out.cookieRect.x == 0.0f);
#endif
    gfx.common.pointShadowMaxLights = 64;

    seed(lights, meta, &gfx, 64, 9.0f, 1.0f);
    gfx_shadow_publish_eval(&gfx, 64, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f && out.cookie == 0);

    gfx_shadow_publish_eval(NULL, 0, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f && out.cookie == 0);
    gfx_shadow_publish_eval(&gfx, 0, 17, NULL);
    gfx.lights.meta = NULL;
    gfx_shadow_publish_eval(&gfx, 0, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f && out.cookie == 0);
    gfx.lights.meta = meta;
    gfx.lights.data = NULL;
    gfx_shadow_publish_eval(&gfx, 0, 17, &out);
    assert(out.farPlane == 0.0f && out.range == 0.0f && out.cookie == 0);
    puts("SHADOW_PUBLISH_EVAL: PASS");
    return 0;
}
'''
        for defines in ((), ("-DGX_COMPUTE",)):
            with tempfile.TemporaryDirectory(
                    prefix="gx_shadow_publish_",
                    dir="/tmp/opencode") as directory:
                path = Path(directory)
                (path / "probe.c").write_text(probe)
                subprocess.run(["cc", "-std=gnu11", "-O0", "-g", "-Wall",
                                "-Wextra", "-Werror", *defines,
                                str(path / "probe.c"), "-o",
                                str(path / "probe")], check=True)
                result = subprocess.run([str(path / "probe")], check=True,
                                        capture_output=True, text=True)
                self.assertIn("SHADOW_PUBLISH_EVAL: PASS", result.stdout)

if __name__ == "__main__":
    unittest.main()
