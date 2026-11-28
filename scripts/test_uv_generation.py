#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: UV-less meshes get a deterministic spherical TEXCOORD_0 before tangent
#   generation, so normal/albedo maps do not silently sample one texel.

from pathlib import Path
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
        self.assertIn("atan2f(dz, dx)", function)
        self.assertIn("asinf(y)", function)
        self.assertIn("generated spherical TEXCOORD_0", function)
        self.assertIn('gX_RHI_Buffer_Create("mesh_texcoord")', function)
        self.assertIn("gX_Model_RefreshAttribute", WRAPPER)


if __name__ == "__main__":
    unittest.main()
