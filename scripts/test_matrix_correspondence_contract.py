#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 pin matrix multiply/transpose/translate order and the raw upload flag.
import os
import re
import subprocess
import tempfile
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

    def test_translate_initializer_physical_order(self):
        body = function_body(
            MATRIX.read_text(), "gX_Matrix gX_Matrix_Translate(gX_F32 x, gX_F32 y, gX_F32 z) {")
        initializer = re.search(r"gX_Matrix result = \{([^}]*)\};", body)
        self.assertIsNotNone(initializer)
        values = [value.strip().lower() for value in initializer.group(1).split(",")]
        #ai: The initializer is physical column-major; x/y/z land in the
        #    logical m12/m13/m14 fields (raw offsets 3/7/11), not m3/m7/m11.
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


def compile_native(source, name, extra_sources=()):
    compiler = os.environ.get("CC", "cc")
    with tempfile.TemporaryDirectory(prefix="gx-matrix-contract-",
                                     dir="/tmp/opencode") as temporary:
        root = Path(temporary)
        harness = root / (name + ".c")
        harness.write_text(source)
        binary = root / name
        command = [
            *compiler.split(), "-std=gnu11", "-O0", "-Wall", "-Wextra",
            "-Isrc", "-Isrc/gxmath", str(harness),
            *[str(ROOT / path) for path in extra_sources],
            "-lm", "-o", str(binary),
        ]
        result = subprocess.run(command, cwd=ROOT, capture_output=True,
                                text=True, timeout=90)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        run = subprocess.run([str(binary)], capture_output=True, text=True,
                             timeout=30)
        if run.returncode:
            raise RuntimeError(run.stdout + run.stderr)
        return run.stdout


class MatrixNativeTests(unittest.TestCase):
    def test_noncommuting_translation_scale_and_transpose(self):
        source = r'''
#include "gxmath/matrix.h"
#include "gxmath/vector3.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

/* matrix.c exposes rotation helpers that need this scalar predicate. */
gX_I32 gX_F32_Equals(gX_F32 x, gX_F32 y) { return fabsf(x - y) < 1e-6f; }

int main(void) {
    gX_Matrix scale = gX_Matrix_Scale(2.0f, 4.0f, 8.0f);
    gX_Matrix translate = gX_Matrix_Translate(1.0f, 2.0f, 3.0f);

    /* Physical column-major initializer; logical translation is m12..m14. */
    gX_F32 raw[16];
    memcpy(raw, &translate, sizeof(raw));
    assert(raw[3] == 1.0f && raw[7] == 2.0f && raw[11] == 3.0f);
    assert(translate.m12 == 1.0f && translate.m13 == 2.0f
        && translate.m14 == 3.0f);

    /* Noncommuting pair: T*S scales the translation, S*T does not. */
    gX_Matrix forward = gX_Matrix_Multiply(translate, scale);
    gX_Matrix reverse = gX_Matrix_Multiply(scale, translate);
    assert(forward.m12 == 2.0f && forward.m13 == 8.0f
        && forward.m14 == 24.0f);
    assert(reverse.m12 == 1.0f && reverse.m13 == 2.0f
        && reverse.m14 == 3.0f);
    gX_F32v3 origin = {0};
    gX_F32v3 forwardPoint = gX_F32v3_Transform(origin, forward);
    gX_F32v3 reversePoint = gX_F32v3_Transform(origin, reverse);
    assert(forwardPoint.x == 2.0f);
    assert(reversePoint.x == 1.0f);

    /* Labeled 16-slot struct: logical m0..m15, physical column-major. */
    gX_Matrix source = {.m0=0,.m1=1,.m2=2,.m3=3,.m4=4,.m5=5,.m6=6,.m7=7,
        .m8=8,.m9=9,.m10=10,.m11=11,.m12=12,.m13=13,.m14=14,.m15=15};
    const gX_F32 expectedRaw[16] = {0,4,8,12,1,5,9,13,2,6,10,14,3,7,11,15};
    memcpy(raw, &source, sizeof(raw));
    for (int index = 0; index < 16; index++)
        assert(raw[index] == expectedRaw[index]);
    gX_F32a16 logical = gX_Matrix_To_F32a16(source);
    for (int index = 0; index < 16; index++)
        assert(logical.v[index] == (gX_F32)index);
    gX_Matrix transposed = gX_Matrix_Transpose(source);
    assert(transposed.m0 == 0 && transposed.m1 == 4 && transposed.m2 == 8 && transposed.m3 == 12);
    assert(transposed.m4 == 1 && transposed.m5 == 5 && transposed.m6 == 9 && transposed.m7 == 13);
    assert(transposed.m8 == 2 && transposed.m9 == 6 && transposed.m10 == 10 && transposed.m11 == 14);
    assert(transposed.m12 == 3 && transposed.m13 == 7 && transposed.m14 == 11 && transposed.m15 == 15);
    printf("MATRIX_NATIVE: PASS\n");
    return 0;
}
'''
        output = compile_native(source, "matrix_native",
                                ("src/gxmath/matrix.c", "src/gxmath/vector3.c"))
        self.assertIn("MATRIX_NATIVE: PASS", output)

    def test_raw_upload_executes_actual_arguments(self):
        body = function_body(
            SHADER.read_text(),
            "gX_I0 gX_Shader_SetValue_Matrix(gX_Shader shader, gX_I32 location, gX_Matrix matrix) {")
        source = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef void gX_I0;
typedef int gX_I1;
typedef int gX_I32;
typedef unsigned int gX_U32;
typedef float gX_F32;
typedef struct { gX_U32 id; } gX_Shader;
typedef struct { gX_F32 m0,m1,m2,m3,m4,m5,m6,m7,m8,m9,m10,m11,m12,m13,m14,m15; } gX_Matrix;
typedef struct { int unused; } Shader;
typedef struct { int unused; } Matrix;

static gX_I32 rawCalls = 0;
static gX_I32 backendCalls = 0;
static gX_I32 recordLocation = -1;
static gX_U32 recordCount = 0;
static gX_I1 recordTranspose = -1;
static gX_F32 recordValues[16];
static gX_U32 recordProgram = 0;

static gX_I1 gX_GL_IsRawProgram(gX_U32 id) { return id == 77u; }
static gX_I0 gX_RHI_Shader_Use(gX_U32 id) { recordProgram = id; }
static gX_I0 gX_RHI_UniformMatrix(gX_I32 location, gX_U32 count,
    gX_I1 transpose, const gX_F32 *value) {
    rawCalls++;
    recordLocation = location;
    recordCount = count;
    recordTranspose = transpose;
    memcpy(recordValues, value, sizeof(recordValues));
}
static Shader gX_Shader_ConvertToBackend(gX_Shader shader) {
    (void)shader;
    backendCalls++;
    return (Shader){0};
}
static Matrix gX_Matrix_ConvertToBackend(gX_Matrix matrix) {
    (void)matrix;
    backendCalls++;
    return (Matrix){0};
}
static gX_I0 SetShaderValueMatrix(Shader shader, gX_I32 location,
    Matrix matrix) {
    (void)shader; (void)location; (void)matrix;
    backendCalls++;
}
gX_I0 gX_Shader_SetValue_Matrix(gX_Shader shader, gX_I32 location,
    gX_Matrix matrix) {''' + body + r'''}
int main(void) {
    gX_Matrix matrix = {
        0, 1, 2, 3, 4, 5, 6, 7,
        8, 9, 10, 11, 12, 13, 14, 15
    };
    gX_Shader_SetValue_Matrix((gX_Shader){77u}, 12, matrix);
    assert(rawCalls == 1 && backendCalls == 0);
    assert(recordLocation == 12 && recordCount == 1);
    assert(recordTranspose == 1);
    assert(recordProgram == 77u);
    for (int index = 0; index < 16; index++)
        assert(recordValues[index] == (gX_F32)index);
    printf("MATRIX_RAW_UPLOAD: PASS\n");
    return 0;
}
'''
        output = compile_native(source, "matrix_raw_upload")
        self.assertIn("MATRIX_RAW_UPLOAD: PASS", output)


if __name__ == "__main__":
    unittest.main()
