#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the PBR light-culling witness: near-plane
#   coverage must be conservative, and the GPU gate must keep its fixture,
#   clustered/unclustered A/B and repeat controls wired.

from pathlib import Path
import subprocess
import tempfile
import unittest

import light_culling_specular_check as check


ROOT = Path(__file__).resolve().parents[1]


class LightCullContract(unittest.TestCase):
    def test_cpu_and_compute_keep_near_plane_lights(self):
        clusters = (ROOT / "src/renderer/gfx/clusters.c").read_text()
        kernel = (ROOT / "resources/shader/light_cull.comp").read_text()
        self.assertIn("Cluster_LightScreen", clusters)
        self.assertIn("cameraDistance <= radius + nearPlane", clusters)
        self.assertIn("return 2;", clusters)
        self.assertIn("coverage == 2", clusters)
        self.assertIn("pli.w > 0.5", kernel)

    def test_gate_fixture_is_a_behind_camera_specular_witness(self):
        document = check.fixture(True)
        self.assertEqual(len(document["models"]), 1)
        self.assertEqual(len(document["lights"]), 1)
        light = document["lights"][0]
        self.assertEqual(light["pos"], [0.0, 1.0, 8.0])
        self.assertEqual(document["models"][0]["params"]["pos"],
                         [0.0, 1.0, 0.0])
        self.assertTrue(document["models"][0]["params"]["usePBR"])
        self.assertFalse(document["state"]["ENABLE_REFLECTIONS"])
        self.assertFalse(document["state"]["ENABLE_SSR"])
        self.assertFalse(document["state"]["ENABLE_SHADOWS"])
        self.assertTrue(document["state"]["ENABLE_CLUSTERED"])
        self.assertTrue(document["state"]["ENABLE_RAW_OUTPUT"])

    def test_gate_and_wiring(self):
        script = (ROOT / "scripts/light_culling_specular_check.py").read_text()
        makefile = (ROOT / "Makefile").read_text()
        gates = (ROOT / "gates.toml").read_text()
        summary = (ROOT / "scripts/audit_summary.py").read_text()
        self.assertIn("GX_NO_CLUSTER", script)
        self.assertIn("clustered_vs_unclustered", script)
        self.assertIn("repeat", script)
        self.assertIn("light-culling-specular-check", makefile)
        self.assertIn("[gate.light-culling-specular]", gates)
        #ai: GX-I169 — gate names live in the manifest; the summary must load it
        #    instead of keeping a second hardcoded gate list.
        self.assertIn("gate_manifest.load", summary)

    def test_pbr_cluster_and_both_paths_cone_culling(self):
        frag = (ROOT / "resources/shader/standard.frag").read_text()
        for token in (
            "#define GX_LIGHT_PRECOMPUTE 0",
            "uniform vec2 lightsSpotCos[32]",
            "vec3 gX_LightDirNormalize(vec3 value)",
            "if (any(isnan(value)) || any(isinf(value))) return vec3(0.0);",
            "#define L_DIR_NORM(i)    lightsDir[i]",
            "#define L_DIR_NORM(i)    gX_LightDirNormalize(lightsDir[i])",
            "#define L_SPOT_COS_OUTER",
            "#define L_SPOT_COS_INNER",
            "int slotIdx[64];",
            "if (clusteredEnabled == 1) {",
            "if (i < 0 || i >= lightsAmount) continue;",
            "fragDot * fragDot <= cosOuter * cosOuter * distSq",
            "fragDotP * fragDotP <= cosOuterP * cosOuterP * distSqP",
            "if (L_COOKIE(i))",
            "gX_PhongDiffusePrepared",
            "gX_PhongSpecularPrepared",
            "if (NdotR <= 0.0 && shininess > 0.0) return vec3(0.0);",
        ):
            self.assertIn(token, frag)
        phong_start = frag.index("vec3 gxPhongSpecularBase")
        phong_end = frag.index("pointDiffuse +=", phong_start)
        phong = frag[phong_start:phong_end]
        self.assertIn("for (int i = 0; i < lightsAmount; i++)", phong)
        self.assertNotIn("slotIdx", phong)
        self.assertNotIn("lightGridTex", phong)
        shader_h = (ROOT / "src/renderer/gfx/shader.h").read_text()
        shader_c = (ROOT / "src/renderer/gfx/shader.c").read_text()
        self.assertIn("lightsSpotCosLoc", shader_h)
        self.assertIn("lightsSpotCos", shader_c)
        self.assertIn("static gX_F32v3 gfx_light_dir_normalize(gX_F32v3 value)",
                      shader_c)
        self.assertIn("fabsf(value.x)", shader_c)
        self.assertNotIn("len > 1e-6f", shader_c)
        self.assertIn("#ifndef GX_LEAN_RELEASE\n    //ai: precomputed spot cone cosines; absent in Lean fallback.\n    gX_I32  lightsSpotCosLoc;",
                      shader_h)
        self.assertIn("#if !defined(GX_LEAN_RELEASE) && !defined(GX_COMPUTE)",
                      shader_c)
        self.assertIn("#define GX_LIGHT_PRECOMPUTE 1", shader_c)
        self.assertIn("gX_LightDirNormalize(L_DIR(i))", frag)
        self.assertIn("gX_LightDirNormalize(lightsDir[i])", frag)
        self.assertIn("cosf(halfAngle)", shader_c)
        self.assertIn("cosf(halfAngle * 0.9f)", shader_c)
        self.assertIn("cos(L_FOV(i) * 0.5 * 0.0174533)", frag)
        self.assertIn("cos(L_FOV(i) * 0.5 * 0.0174533 * 0.9)", frag)

    def test_light_direction_policy_handles_magnitude_zero_and_nonfinite(self):
        shader_c = (ROOT / "src/renderer/gfx/shader.c").read_text()
        start = shader_c.index("static gX_F32v3 gfx_light_dir_normalize")
        brace = shader_c.index("{", start)
        depth = 0
        end = brace
        for index in range(brace, len(shader_c)):
            if shader_c[index] == "{":
                depth += 1
            elif shader_c[index] == "}":
                depth -= 1
                if depth == 0:
                    end = index + 1
                    break
        function = shader_c[start:end]
        source = r'''
#include <assert.h>
#include <math.h>
#include <stdio.h>
typedef float gX_F32;
typedef struct { gX_F32 x, y, z; } gX_F32v3;
''' + function + r'''
static int close(gX_F32 a, gX_F32 b) { return fabsf(a - b) < 1e-6f; }
int main(void)
{
    gX_F32v3 tiny = gfx_light_dir_normalize((gX_F32v3){0.0f, -1e-7f, 0.0f});
    gX_F32v3 huge = gfx_light_dir_normalize((gX_F32v3){0.0f, -1e20f, 0.0f});
    gX_F32v3 base = gfx_light_dir_normalize((gX_F32v3){3e20f, 4e20f, 0.0f});
    gX_F32v3 small = gfx_light_dir_normalize((gX_F32v3){3e-20f, 4e-20f, 0.0f});
    gX_F32v3 zero = gfx_light_dir_normalize((gX_F32v3){0.0f, 0.0f, 0.0f});
    gX_F32v3 inf = gfx_light_dir_normalize((gX_F32v3){INFINITY, 1.0f, 0.0f});
    gX_F32v3 nan = gfx_light_dir_normalize((gX_F32v3){NAN, 1.0f, 0.0f});
    assert(close(tiny.x, 0.0f) && close(tiny.y, -1.0f) && close(tiny.z, 0.0f));
    assert(close(huge.x, 0.0f) && close(huge.y, -1.0f) && close(huge.z, 0.0f));
    assert(close(base.x, 0.6f) && close(base.y, 0.8f));
    assert(close(small.x, 0.6f) && close(small.y, 0.8f));
    assert(zero.x == 0.0f && zero.y == 0.0f && zero.z == 0.0f);
    assert(inf.x == 0.0f && inf.y == 0.0f && inf.z == 0.0f);
    assert(nan.x == 0.0f && nan.y == 0.0f && nan.z == 0.0f);
    puts("ok");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="light_dir_", dir=check.audit.SCRATCH) as directory:
            path = Path(directory) / "probe.c"
            exe = Path(directory) / "probe"
            path.write_text(source)
            build = subprocess.run(
                ["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                 str(path), "-lm", "-o", str(exe)],
                capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
