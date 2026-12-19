#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I111 raymarch shader dependency contract. The preprocessor now
#   resolves #elif and comparisons; terrain noise keeps explicit nesting as
#   the reviewed permutation, and vegetation must include the basic SDFs when
#   objects/lights are disabled.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SHADER = ROOT / "resources/shader/raymarch_new.frag"
PREPROCESSOR = ROOT / "src/common/shader_compiler.c"
FEATURE_GATE = ROOT / "scripts/gfx_raymarch_features.py"
SHADER_WRAPPER = ROOT / "src/wrappers/shader.c"
RAYMARCH = ROOT / "src/renderer/raymarch.c"


class RaymarchShaderDependencyContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SHADER.read_text()
        start = cls.source.index("float rmSdTerrain(")
        end = cls.source.index("struct rmData", start)
        cls.terrain = cls.source[start:end]

    def test_vegetation_includes_basic_sdf(self):
        self.assertIn(
            "#if CF_OBJECTS || CF_LIGHTS || CF_VEGETATION", self.source)
        self.assertIn('include "common/sdf_basic.glsl"', self.source)

    def test_terrain_noise_uses_nested_conditions(self):
        self.assertIn("#if CF_NOISE_TEX", self.terrain)
        self.assertNotIn("#elif CF_FBMNOISE3D", self.terrain)
        self.assertIn("#if CF_FBMNOISE3D", self.terrain)
        self.assertIn("rmPNoise(uv, int(terrainParameters.z))", self.terrain)
        self.assertGreaterEqual(self.terrain.count("#endif"), 2)

    def test_reload_keeps_last_good_on_candidate_failure(self):
        wrapper = SHADER_WRAPPER.read_text()
        raymarch = RAYMARCH.read_text()
        for token in ("gX_Shader_Wrapper_Reload",
                      "gX_Shader_Wrapper_Reload_Validated",
                      "SHADER_RELOAD: forced rejection",
                      "SHADER_RELOAD: candidate rejected",
                      "SHADER_INTERFACE: rejected",
                      "SHADER_RELOAD: swapped id="):
            self.assertIn(token, wrapper)
        for token in ("GX_T_SHADER_INTERFACE_FAIL", '"camFov"',
                      "needsTime", '"CF_WATER"', '"CF_CLOUDS"',
                      "gX_Renderer_RaymarchDepth_Set(0)"):
            self.assertIn(token, raymarch)
        self.assertIn("if (!gX_RendererRaymarch_Shader_Reload(rm))", raymarch)
        self.assertIn("*at = previous;", raymarch)
        self.assertIn("GX_T_RAYMARCH_DEFINES_FLIP", raymarch)

    def test_vegetation_only_permutation_is_compiled(self):
        gate = FEATURE_GATE.read_text()
        self.assertIn('"vegetation-only"', gate)
        self.assertIn('replace("CF_OBJECTS 1", "CF_OBJECTS 0")', gate)
        self.assertIn('replace("CF_LIGHTS 1", "CF_LIGHTS 0")', gate)

    def test_preprocessor_supports_elif_and_comparisons(self):
        source = PREPROCESSOR.read_text()
        for token in ('strncmp(cursor, "#elif", 5)',
                      "gX_Shader_Compiler_EvalIfValue",
                      "strstr(expr, \"==\")",
                      "strstr(expr, \">=\")"):
            self.assertIn(token, source)

    #ai: GX-I244 — local include resolution precedes the name-only cache and
    #    conditional stack exhaustion fails the whole preprocessing pass.
    def test_preprocessor_include_cache_and_nesting_bounds(self):
        source = PREPROCESSOR.read_text()
        start = source.index("static gX_I8 *resolveIncludePath")
        end = source.index("\n}\n", start) + 3
        resolve = source[start:end]
        self.assertLess(resolve.index("if (baseDir && baseDir[0])"),
                        resolve.index("gX_Shader_Compiler_LookupPathCache"))
        local_cache_end = resolve.index("gX_Shader_Compiler_LookupPathCache")
        self.assertNotIn("StorePathCache",
                         resolve[resolve.index("if (baseDir && baseDir[0])"):
                                 local_cache_end])
        self.assertEqual(
            source.count("if (ifDepth >= GX_IF_STACK_MAX - 1) { free(src); return 0; }"),
            3)
        self.assertNotIn("if (ifDepth < GX_IF_STACK_MAX - 1) ifDepth++;",
                         source)
        process = source[source.index("static gX_I32 processInclude"):
                         source.index("\n}\n", source.index(
                             "static gX_I32 processInclude")) + 3]
        self.assertIn("return result ? 1 : -1;", process)
        include_at = source.index("gX_I32 includeResult = processInclude")
        include_block = source[include_at:source.index("//opencode: restore #line",
                                                       include_at)]
        self.assertIn("if (includeResult < 0)", include_block)
        self.assertIn("free(src);", include_block)
        self.assertIn("return 0;", include_block)

    #ai: GX-I249 — watch coverage follows the resolved preprocessor include
    #    closure across all supplied stages and is rebuilt on reload.
    def test_hot_reload_watch_collects_resolved_include_closure(self):
        source = PREPROCESSOR.read_text()
        header = (ROOT / "src/common/shader_compiler.h").read_text()
        self.assertNotIn("GX_SHADER_COMPILER_MAX_INCLUDES", source)
        self.assertNotIn("scanPaths", source)
        for token in (
                "gX_Shader_Compiler_DepList",
                "gX_Shader_Compiler_DepsAdd",
                "gX_Shader_Compiler_WatchRebuildDeps",
                "const gX_I8 *stages[3] = { e->vertPath, e->fragPath, e->geoPath };",
                "Preprocess_Collect",
                "gX_Shader_Compiler_DepsReplace(&e->deps, &newDeps);",
                "gX_Shader_Compiler_WatchRebuildDeps(&gX_Shader_Compiler_watched[i]);",
                "gX_Shader_Compiler_DepsClear(&e->deps);",
                "refusing overlong watch path"):
            self.assertIn(token, source)
        self.assertEqual(
            source.count("gX_Shader_Compiler_DepsReplace(&e->deps, &newDeps);"),
            2)
        self.assertIn(
            "gX_I32 gX_Shader_Compiler_GetDependencyCount(gX_Shader shader);",
            header)
        process = source[source.index("static gX_I32 processInclude"):
                         source.index("\n}\n", source.index(
                             "static gX_I32 processInclude")) + 3]
        self.assertIn("gX_Shader_Compiler_DepsAdd(deps, resolved)", process)
        self.assertIn("preprocessFile(resolved, defines, depth + 1, deps, out)",
                      process)
        watch = source[source.index("gX_I0 gX_Shader_Compiler_Watch_Ex("):
                       source.index("gX_I0 gX_Shader_Compiler_Watch(",
                                    source.index(
                                        "gX_I0 gX_Shader_Compiler_Watch_Ex("))]
        self.assertIn("gX_Shader_Compiler_WatchRebuildDeps(e);", watch)
        self.assertIn("gX_Shader_Compiler_DepsClear(&e->deps);", watch)
        reload = source[source.index("gX_I1 gX_Shader_Compiler_CheckReload("):
                         source.index("const gX_I8 *gX_Shader_Compiler_GetLastError",
                                      source.index(
                                          "gX_I1 gX_Shader_Compiler_CheckReload("))]
        self.assertGreaterEqual(
            reload.count("gX_Shader_Compiler_DepsClear(&newDeps);"), 3)
        self.assertLess(
            reload.index("e->validateCallback(candidate"),
            reload.index("gX_Shader_Compiler_DepsReplace(&e->deps, &newDeps);"))

    def test_fallback_and_baked_paths_remain_distinct(self):
        self.assertIn("textureLod(texNoise", self.terrain)
        self.assertIn("rmPNoise(uv", self.terrain)
        self.assertIn("gX_Noise_Simplex", self.terrain)


if __name__ == "__main__":
    unittest.main()
