#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 pin matrix multiply/transpose/translate order and the raw upload flag.
import re
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "src/gxmath/matrix.c"
SHADER = ROOT / "src/wrappers/shader.c"


def function_body(text, signature):
    start = text.index(signature)
    body = text[start + len(signature):]
    return body.split("\n}", 1)[0]


def compact(expression):
    return re.sub(r"\s+", "", expression)


class MatrixCorrespondenceTests(unittest.TestCase):
    def test_multiply_operand_and_index_order(self):
        body = function_body(
            MATRIX.read_text(), "gX_Matrix gX_Matrix_Multiply(gX_Matrix left, gX_Matrix right) {")
        outputs = dict(re.findall(r"result\.m(\d+)\s*=\s*([^;]+);", body))
        self.assertEqual(set(outputs), {str(index) for index in range(16)})
        for row in range(4):
            for column in range(4):
                expected = "+".join(
                    f"left.m{row * 4 + inner}*right.m{inner * 4 + column}"
                    for inner in range(4))
                self.assertEqual(
                    compact(outputs[str(row * 4 + column)]),
                    expected,
                    f"multiply row={row} column={column}")

    def test_transpose_field_order(self):
        body = function_body(
            MATRIX.read_text(), "gX_Matrix gX_Matrix_Transpose(gX_Matrix mat) {")
        outputs = dict(re.findall(r"result\.m(\d+)\s*=\s*mat\.m(\d+);", body))
        self.assertEqual(set(outputs), {str(index) for index in range(16)})
        for row in range(4):
            for column in range(4):
                source = column * 4 + row
                self.assertEqual(outputs[str(row * 4 + column)], str(source))

    def test_translate_uses_logical_translation_fields(self):
        body = function_body(
            MATRIX.read_text(), "gX_Matrix gX_Matrix_Translate(gX_F32 x, gX_F32 y, gX_F32 z) {")
        initializer = re.search(r"gX_Matrix result = \{([^}]*)\};", body)
        self.assertIsNotNone(initializer)
        values = [value.strip().lower() for value in initializer.group(1).split(",")]
        self.assertEqual(values, [
            "1.0f", "0.0f", "0.0f", "x",
            "0.0f", "1.0f", "0.0f", "y",
            "0.0f", "0.0f", "1.0f", "z",
            "0.0f", "0.0f", "0.0f", "1.0f",
        ])

    def test_raw_matrix_upload_keeps_transpose_flag(self):
        body = function_body(
            SHADER.read_text(),
            "gX_I0 gX_Shader_SetValue_Matrix(gX_Shader shader, gX_I32 location, gX_Matrix matrix) {")
        self.assertIn("gX_GL_IsRawProgram(shader.id)", body)
        self.assertRegex(
            body,
            r"gX_RHI_UniformMatrix\(location,\s*1,\s*1,\s*&matrix\.m0\);")
        self.assertIn("gX_Matrix_ConvertToBackend(matrix)", body)


if __name__ == "__main__":
    unittest.main()
