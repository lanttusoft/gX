#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: UV-less meshes get a deterministic spherical TEXCOORD_0 before tangent
#   generation, so normal/albedo maps do not silently sample one texel.

from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODEL = (ROOT / "src/renderer/gfx/model.c").read_text()
WRAPPER = (ROOT / "src/wrappers/model.c").read_text()


class UvGenerationContract(unittest.TestCase):
    def test_missing_uvs_are_generated_before_tangents(self):
        self.assertIn("gX_Model_PrepareAttributes(&model->model", MODEL)
        self.assertIn("gX_Mesh_GenTangents(mesh)", MODEL)
        start = WRAPPER.index("static gX_I0 gX_Model_GenerateMissingUVs")
        end = WRAPPER.index("\n}\n", start) + 3
        function = WRAPPER[start:end]
        self.assertIn("if (mesh->texcoords != NULL", function)
        self.assertIn("gX_I1 generatedAll = (uv == NULL);", function)
        self.assertIn("atan2(dz, dx)", function)
        self.assertIn("asin(y)", function)
        self.assertIn("generated spherical TEXCOORD_0", function)
        self.assertIn('gX_RHI_Buffer_Create("mesh_texcoord")', function)
        self.assertIn("gX_Model_RefreshAttribute", WRAPPER)

    #ai: GX-I243 — indexed quads are eligible for tangent generation.
    def test_tangent_eligibility_distinguishes_indexed_from_soup(self):
        self.assertIn("gfx_model_mesh_needs_tangents(mesh)", MODEL)
        start = MODEL.index("static gX_I1 gfx_model_mesh_needs_tangents")
        end = MODEL.index("\n}\n", start) + 3
        harness = r"""
#include <assert.h>
#include <stddef.h>
typedef signed char gX_I1;
typedef struct gX_Mesh {
    float *vertices;
    float *normals;
    float *texcoords;
    unsigned short *indices;
    float *tangents;
    int vertexCount;
    int triangleCount;
} gX_Mesh;
""" + MODEL[start:end] + r"""
int main(void) {
    gX_Mesh mesh = {0};
    float data[32] = {0};
    unsigned short indices[6] = {0, 1, 2, 0, 2, 3};
    mesh.vertices = data;
    mesh.normals = data;
    mesh.texcoords = data;
    mesh.indices = indices;
    mesh.vertexCount = 4;
    mesh.triangleCount = 2;
    assert(gfx_model_mesh_needs_tangents(&mesh));
    mesh.triangleCount = 0;
    assert(!gfx_model_mesh_needs_tangents(&mesh));
    mesh.triangleCount = 1;
    mesh.vertexCount = 2;
    assert(!gfx_model_mesh_needs_tangents(&mesh));
    mesh.vertexCount = 4;
    mesh.indices = NULL;
    assert(!gfx_model_mesh_needs_tangents(&mesh));
    mesh.vertexCount = 6;
    assert(gfx_model_mesh_needs_tangents(&mesh));
    mesh.vertexCount = 3;
    assert(gfx_model_mesh_needs_tangents(&mesh));
    mesh.tangents = data;
    assert(!gfx_model_mesh_needs_tangents(&mesh));
    mesh.tangents = NULL;
    mesh.texcoords = NULL;
    assert(!gfx_model_mesh_needs_tangents(&mesh));
    assert(!gfx_model_mesh_needs_tangents(NULL));
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="mesh_tangent_",
                                         dir="/tmp/opencode") as folder:
            binary = Path(folder) / "mesh_tangent"
            result = subprocess.run(
                ["cc", "-std=c99", "-O2", "-x", "c", "-", "-o", str(binary)],
                input=harness, text=True, capture_output=True, check=False)
            if result.returncode != 0:
                self.fail(result.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True,
                                 check=False)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
