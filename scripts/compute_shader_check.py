#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I121 compute admission — exact version/workgroup/binding facts for
#   the compute assets, their C binding/dispatch/fallback contract and an
#   offline glslang compile. No GPU execution; the GPU feature gate stays
#   compute-feature-check.

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SHADERS = ROOT / "resources" / "shader"
VERSION_RE = re.compile(r"^\s*#version[ \t]+(\d+)", re.M)
LOCAL_RE = re.compile(
    r"local_size_x\s*=\s*(\d+).*?local_size_y\s*=\s*(\d+).*?"
    r"local_size_z\s*=\s*(\d+)", re.S)
BUFFER_RE = re.compile(
    r"layout\s*\(\s*std430\s*,\s*binding\s*=\s*(\d+)\s*\)\s*"
    r"(?:readonly\s+)?buffer\s+(\w+)")
IMAGE_RE = re.compile(
    r"layout\s*\(\s*(r32f|rgba?16f|rgba?32f|rgba?8|rgba?16|rgba?32|rg32ui|"
    r"r32ui)\s*,\s*binding\s*=\s*(\d+)\s*\)\s*uniform\s+"
    r"(?:(?:readonly|writeonly|coherent|volatile|restrict)\s+)*"
    r"[iu]?image2D")

EXPECTED = {
    "light_cull.comp": {
        "version": 430, "local": (1, 1, 1),
        "buffers": {1}, "images": {1},
    },
    "oracle_gpu.comp": {
        "version": 430, "local": (8, 8, 1),
        "buffers": {2, 3, 4}, "images": {0, 1},
    },
    "gfx_particle_update.glsl": {
        "version": 430, "local": (64, 1, 1),
        "buffers": {0}, "images": set(),
    },
    "row_fft_lab.comp": {
        "version": 430, "local": (256, 1, 1),
        "buffers": set(), "images": {0, 1},
    },
}

SOURCE_CONTRACTS = {
    "src/renderer/gfx/clusters.c": (
        "#ifdef GX_COMPUTE",
        'gX_RHI_Shader_Compile_Compute(src, "light_cull"',
        "gX_RHI_SSBO_Bind(gfx->clusters.projSsbo, 1)",
        "glBindImageTexture(1, gfx->clusters.gridTex",
        "gX_RHI_DispatchCompute((gX_U32)tilesX, (gX_U32)tilesY, 1)",
    ),
    "src/renderer/gfx/particle.c": (
        "gX_RendererGFX_Particle_Capable(caps, gX_GL.hasCompute, gX_GL.hasSSBO)",
        "Particles: buffer allocation failed — disabled",
        "Particle_ReleaseGPU(p)",
        "GX_T_PARTICLE_ALLOC_FAIL",
        "gX_RHI_SSBO_Bind(p->ssbo, 0)",
        "((gX_U32)(offset + count) + 63) / 64",
        "Particles: GPU path unavailable — disabled",
    ),
    "src/renderer/gfx/oracle_gpu.c": (
        "gX_GL.hasCompute && gX_GL.hasSSBO",
        "gX_RHI_Image_Bind(targetTexture, 0",
        "gX_RHI_Image_Bind(previewActive ? gpu->previewAccumTexture : 0, 1",
        "gX_RHI_SSBO_Bind(gpu->triangleSsbo, 2)",
        "gX_RHI_SSBO_Bind(gpu->bvhSsbo, 3)",
        "gX_RHI_SSBO_Bind(gpu->bvhIndexSsbo, 4)",
        "(width + 7u) / 8u",
        "(height + 7u) / 8u",
    ),
    "src/renderer/analog/row_fft.c": (
        "gX_GL.hasCompute",
        "row_fft_lab",
        "gX_RHI_Image_Bind(fft->gpuSrc, 0, gX_RHI_READ_ONLY, gX_RHI_RGBA32F)",
        "gX_RHI_Image_Bind(fft->gpuDst, 1, gX_RHI_WRITE_ONLY, gX_RHI_R32F)",
        "gX_RHI_DispatchCompute(fft->height, 1, 1)",
    ),
    "src/renderer/analog.c": (
        "gX_Analog_RowFFT_Process(&analog->rowFft",
        "CPU fallback",
        "gX_Analog_RowFFT_Draw(&analog->rowFft)",
    ),
}


def shader_facts(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    version = VERSION_RE.search(text)
    local = LOCAL_RE.search(text)
    return {
        "version": int(version.group(1)) if version else None,
        "local": tuple(int(value) for value in local.groups()) if local else None,
        "buffers": {int(match.group(1)) for match in BUFFER_RE.finditer(text)},
        "images": {int(match.group(2)) for match in IMAGE_RE.finditer(text)},
    }


def check_static():
    issues = []
    for name, expected in EXPECTED.items():
        path = SHADERS / name
        if not path.is_file():
            issues.append(f"{name}: missing")
            continue
        facts = shader_facts(path)
        if facts["version"] != expected["version"]:
            issues.append(f"{name}: version {facts['version']} "
                          f"!= {expected['version']}")
        if facts["local"] != expected["local"]:
            issues.append(f"{name}: local size {facts['local']} "
                          f"!= {expected['local']}")
        if facts["buffers"] != expected["buffers"]:
            issues.append(f"{name}: buffers {sorted(facts['buffers'])} "
                          f"!= {sorted(expected['buffers'])}")
        if facts["images"] != expected["images"]:
            issues.append(f"{name}: images {sorted(facts['images'])} "
                          f"!= {sorted(expected['images'])}")
    for relative, needles in SOURCE_CONTRACTS.items():
        text = (ROOT / relative).read_text(encoding="utf-8",
                                           errors="replace")
        for needle in needles:
            if needle not in text:
                issues.append(f"{relative}: missing contract: {needle}")
    return issues


def check_glslang():
    tool = shutil.which("glslangValidator")
    if not tool:
        return ["glslangValidator not found"]
    issues = []
    with tempfile.TemporaryDirectory(
            prefix="gx_compute_check_", dir="/tmp/opencode") as temporary:
        for name in EXPECTED:
            path = SHADERS / name
            result = subprocess.run(
                [tool, "-S", "comp", str(path)], cwd=temporary,
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=60)
            if result.returncode != 0:
                issues.append(f"{name}: glslang failed\n{result.stdout[-1200:]}")
    return issues


def check_unit_tests():
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "scripts",
         "-p", "test_compute_shader_check.py"],
        cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=120)
    if result.returncode != 0:
        return ["unit controls failed\n" + result.stdout[-1600:]]
    return []


def main():
    try:
        issues = check_unit_tests()
        issues += check_static()
        issues += check_glslang()
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        issues = [str(error)]
    if issues:
        for issue in issues:
            print(f"COMPUTE_SHADER_CHECK: FAIL — {issue}", file=sys.stderr)
        return 1
    print("COMPUTE_SHADER_CHECK: PASS (4 compute assets, version/workgroup/"
          "bindings, C dispatch/fallback contract, glslang compile)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
