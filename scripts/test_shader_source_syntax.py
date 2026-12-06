#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I111 P2 syntax/link controls for the opt-in shader catalog.
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INTERLACE = ROOT / "resources/shader/gfx_interlace.frag"
LENSFLARE = ROOT / "resources/shader/postprocess/lensflare.frag"
SKY = ROOT / "resources/shader/sky.frag"
NORMAL_VERT = ROOT / "resources/shader/debug_normals.vert"
NORMAL_GEOM = ROOT / "resources/shader/debug_normals.geom"
NORMAL_FRAG = ROOT / "resources/shader/debug_normals.frag"
SHADER_WRAPPER = ROOT / "src/wrappers/shader.c"
STANDARD_VERT = ROOT / "resources/shader/standard.vert"
RLGL = ROOT / "external/raylib/src/rlgl.h"
PP_SHADER = ROOT / "src/renderer/postprocess/shader.c"
GLSLANG = shutil.which("glslangValidator")


class ShaderSourceSyntax(unittest.TestCase):
    def test_raylib_deletes_partial_stage_compiles(self):
        source = RLGL.read_text()
        self.assertIn(
            "Detach and delete every successfully compiled non-default stage",
            source)
        start = source.index(
            "unsigned int rlLoadShaderProgram(const char *vsCode, "
            "const char *fsCode)\n{")
        end = source.index(
            "// Load shader program from already loaded shader ids", start)
        body = source[start:end]
        self.assertIn("glDeleteShader(vertexShaderId);", body)
        self.assertIn("glDeleteShader(fragmentShaderId);", body)

    def test_standard_legacy_normal_inverse(self):
        source = STANDARD_VERT.read_text()
        self.assertIn("mat3 gx_inverse_mat3(mat3 m)", source)
        self.assertIn("#if GX_GLSL_LEGACY || GX_GLSL_ES", source)
        self.assertIn("transpose(gx_inverse_mat3(mat3(modelMat)))", source)
        self.assertIn("transpose(inverse(mat3(modelMat)))", source)

    def test_postprocess_reload_is_candidate_first(self):
        source = PP_SHADER.read_text()
        for token in ("gX_Shader candidate = gX_Shader_Load(0, reloadPath);",
                      "candidate.id == gX_RHI_Shader_GetDefault()",
                      "PP_RELOAD: rejected",
                      "entry->shader = candidate;",
                      "if (previous.id > 0) gX_Shader_Unload(previous);"):
            self.assertIn(token, source)
        start = source.index("gX_RendererPostProcess_Shader_Reload")
        reload = source[start:]
        self.assertLess(reload.index("gX_Shader candidate"),
                        reload.index("if (previous.id > 0) gX_Shader_Unload(previous);"))

    def test_legacy_sky_registry_uses_the_production_fragment(self):
        wrapper = SHADER_WRAPPER.read_text()
        self.assertIn(
            '{GX_SHADER_TYPE_SKY, "sky", NULL, '
            '"resources" SHADER_PATH "sky_new.frag", 3, 1}',
            wrapper)
        self.assertNotIn('SHADER_PATH "sky.vert"', wrapper)

    def test_reserved_identifiers_and_typos_are_gone(self):
        interlace = INTERLACE.read_text()
        lensflare = LENSFLARE.read_text()
        sky = SKY.read_text()
        geometry = NORMAL_GEOM.read_text()
        self.assertNotIn("float active", interlace)
        self.assertIn("interlaceActive", interlace)
        self.assertNotIn("fl color", lensflare)
        self.assertIn("uniform sampler2D inputTex;", lensflare)
        self.assertNotIn("vec3 output", sky)
        self.assertIn("vec2 fragTexCoord;", geometry)

    @unittest.skipUnless(GLSLANG, "glslangValidator not installed")
    def test_fragments_parse(self):
        for shader in (INTERLACE, LENSFLARE, SKY):
            result = subprocess.run(
                [GLSLANG, "-S", "frag", str(shader)],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 0,
                f"{shader.name}: {result.stdout}{result.stderr}")

    @unittest.skipUnless(GLSLANG, "glslangValidator not installed")
    def test_debug_normal_stages_link(self):
        result = subprocess.run(
            [GLSLANG, "-l", str(NORMAL_VERT), str(NORMAL_GEOM),
             str(NORMAL_FRAG)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
            result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
