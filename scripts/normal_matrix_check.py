#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-12 — the shader normal path is inverse-transpose, not the direct mat3
#   block. Prove it natively with nonuniform scale, rotation, translation and a
#   non-axis-aligned normal/tangent pair; also pin the shader and upload source.
"""Check the renderer normal-matrix path and guard credit."""

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path
import sys

import audit_common as audit


ROOT = audit.ROOT
VERT = ROOT / "resources/shader/standard.vert"
MODEL = ROOT / "src/renderer/gfx/model.c"
SHADER = ROOT / "src/wrappers/shader.c"

PROGRAM = r'''
#include "gxmath/matrix.h"
#include "gxmath/vector3.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>

gX_I32 gX_F32_Equals(gX_F32 x, gX_F32 y) { return fabsf(x - y) < 1e-6f; }

static gX_F32v3 linear(const gX_Matrix *m, gX_F32v3 v) {
    return (gX_F32v3){
        m->m0 * v.x + m->m1 * v.y + m->m2 * v.z,
        m->m4 * v.x + m->m5 * v.y + m->m6 * v.z,
        m->m8 * v.x + m->m9 * v.y + m->m10 * v.z,
    };
}

static gX_F32 dot3(gX_F32v3 a, gX_F32v3 b) {
    return a.x * b.x + a.y * b.y + a.z * b.z;
}

int main(void) {
    gX_Matrix scale = gX_Matrix_Scale(2.0f, 1.0f, 1.0f);
    gX_Matrix rotate = gX_Matrix_RotateZ(0.55f);
    gX_Matrix translate = gX_Matrix_Translate(5.0f, -3.0f, 2.0f);
    gX_Matrix model = gX_Matrix_Multiply(
        gX_Matrix_Multiply(translate, rotate), scale);
    gX_Matrix noTranslation = gX_Matrix_Multiply(rotate, scale);
    gX_Matrix inverse = gX_Matrix_Invert(model);
    gX_Matrix inverseNoTranslation = gX_Matrix_Invert(noTranslation);
    gX_Matrix normal = gX_Matrix_Transpose(inverse);
    gX_Matrix normalNoTranslation = gX_Matrix_Transpose(inverseNoTranslation);

    gX_F32v3 localTangent = gX_F32v3_Normalize((gX_F32v3){1.0f, -1.0f, 0.0f});
    gX_F32v3 localNormal = gX_F32v3_Normalize((gX_F32v3){1.0f, 1.0f, 0.0f});
    gX_F32v3 worldTangent = linear(&model, localTangent);
    gX_F32v3 inverseNormal = linear(&normal, localNormal);
    gX_F32v3 directNormal = linear(&model, localNormal);

    assert(fabsf(dot3(inverseNormal, worldTangent)) < 1e-4f);
    assert(fabsf(dot3(directNormal, worldTangent)) > 0.5f);
    assert(fabsf(inverseNormal.x - directNormal.x) > 0.1f);
    assert(normal.m0 == normalNoTranslation.m0);
    assert(normal.m1 == normalNoTranslation.m1);
    assert(normal.m2 == normalNoTranslation.m2);
    assert(normal.m4 == normalNoTranslation.m4);
    assert(normal.m5 == normalNoTranslation.m5);
    assert(normal.m6 == normalNoTranslation.m6);
    assert(normal.m8 == normalNoTranslation.m8);
    assert(normal.m9 == normalNoTranslation.m9);
    assert(normal.m10 == normalNoTranslation.m10);

    printf("NORMAL_MATRIX: PASS inverse=(%.4f,%.4f,%.4f) "
           "direct=(%.4f,%.4f,%.4f) tangent=(%.4f,%.4f,%.4f)\n",
        (double)inverseNormal.x, (double)inverseNormal.y,
        (double)inverseNormal.z, (double)directNormal.x,
        (double)directNormal.y, (double)directNormal.z,
        (double)worldTangent.x, (double)worldTangent.y,
        (double)worldTangent.z);
    return 0;
}
'''


def compile_and_run():
    compiler = os.environ.get("CC", "cc")
    with tempfile.TemporaryDirectory(prefix="gx-normal-matrix-",
                                     dir="/tmp/opencode") as temporary:
        root = Path(temporary)
        harness = root / "normal_matrix.c"
        harness.write_text(PROGRAM)
        binary = root / "normal_matrix"
        command = [
            *compiler.split(), "-std=gnu11", "-O0", "-Wall", "-Wextra",
            "-Isrc", "-Isrc/gxmath", str(harness),
            str(ROOT / "src/gxmath/matrix.c"),
            str(ROOT / "src/gxmath/vector3.c"), "-lm", "-o", str(binary),
        ]
        result = subprocess.run(command, cwd=ROOT, capture_output=True,
                                text=True, timeout=120)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        run = subprocess.run([str(binary)], capture_output=True, text=True,
                             timeout=30)
        if run.returncode:
            raise RuntimeError(run.stdout + run.stderr)
        return run.stdout


def check_sources():
    vert = VERT.read_text()
    model = MODEL.read_text()
    shader = SHADER.read_text()
    if "transpose(inverse(mat3(modelMat)))" not in vert:
        raise RuntimeError("standard.vert normal path drifted")
    if "gX_Matrix_Transpose(gX_Matrix_Invert(m.transform))" not in model:
        raise RuntimeError("model.c normal upload drifted")
    if not re.search(
            r"gX_Shader_SetValue_Matrix\([^;]*normalMat\);\n",
            model):
        raise RuntimeError("model.c normal upload call drifted")
    if "gX_RHI_UniformMatrix(location, 1, 1, &matrix.m0);" not in shader:
        raise RuntimeError("raw matrix upload transpose drifted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    try:
        check_sources()
        output = compile_and_run()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"NORMAL_MATRIX_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    if "NORMAL_MATRIX: PASS" not in output:
        print("NORMAL_MATRIX_CHECK: FAIL — native witness missing",
              file=sys.stderr)
        return 1
    print(output.strip())
    print("NORMAL_MATRIX_CHECK: PASS inverse-transpose is orthogonal to the "
          "transformed tangent; direct mat3 is not")
    return 0


if __name__ == "__main__":
    sys.exit(main())
