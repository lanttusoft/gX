#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-12 — narrow NormalMatrix credit to extraction and pin the actual
#   inverse-transpose renderer path independently.
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
VERT = (ROOT / "resources/shader/standard.vert").read_text()
MODEL = (ROOT / "src/renderer/gfx/model.c").read_text()
SHADER = (ROOT / "src/wrappers/shader.c").read_text()
CHECK = (ROOT / "scripts/normal_matrix_check.py").read_text()
DOC = (ROOT / "docs/lean_proofs.md").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()
GATES = (ROOT / "gates.toml").read_text()


class NormalMatrixContract(unittest.TestCase):
    def test_shader_and_upload_path_are_pinned(self):
        self.assertIn("transpose(inverse(mat3(modelMat)))", VERT)
        self.assertIn("gX_Matrix_Transpose(gX_Matrix_Invert(m.transform))",
                      MODEL)
        self.assertIn("normalMat", MODEL)
        self.assertIn("gX_RHI_UniformMatrix(location, 1, 1, &matrix.m0);",
                      SHADER)
        for token in ("NORMAL_MATRIX:", "compile_and_run", "check_sources",
                      "inverse-transpose"):
            self.assertIn(token, CHECK)

    def test_claim_is_narrowed(self):
        self.assertIn("extraction", DOC)
        self.assertIn("inverse-transpose", DOC)
        self.assertIn("normal-matrix-check", MAKEFILE)
        self.assertIn("[gate.normal-matrix]", GATES)
        self.assertIn('script = "normal_matrix_check.py"', GATES)

    def test_native_inverse_transpose_witness(self):
        import normal_matrix_check
        output = normal_matrix_check.compile_and_run()
        self.assertIn("NORMAL_MATRIX: PASS", output)


if __name__ == "__main__":
    unittest.main()
