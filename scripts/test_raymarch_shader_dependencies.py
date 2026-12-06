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
                      "renderer.state.raymarchDepth = 0"):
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

    def test_fallback_and_baked_paths_remain_distinct(self):
        self.assertIn("textureLod(texNoise", self.terrain)
        self.assertIn("rmPNoise(uv", self.terrain)
        self.assertIn("gX_Noise_Simplex", self.terrain)


if __name__ == "__main__":
    unittest.main()
