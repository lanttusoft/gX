#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I121 compute-admission controls — version/workgroup/binding parsing,
#   the exact asset table and the C dispatch/fallback contract.

import tempfile
import unittest
from pathlib import Path

import compute_shader_check as compute


class ComputeShaderTests(unittest.TestCase):
    def test_expected_assets_parse(self):
        for name, expected in compute.EXPECTED.items():
            facts = compute.shader_facts(compute.SHADERS / name)
            self.assertEqual(facts["version"], expected["version"], name)
            self.assertEqual(facts["local"], expected["local"], name)
            self.assertEqual(facts["buffers"], expected["buffers"], name)
            self.assertEqual(facts["images"], expected["images"], name)

    def test_synthetic_bindings(self):
        text = """#version 430
layout(local_size_x = 4, local_size_y = 2, local_size_z = 1) in;
layout(std430, binding = 2) readonly buffer Data { vec4 values[]; } data;
layout(rgba16f, binding = 3) uniform image2D target;
layout(r32f, binding = 4) uniform writeonly image2D mask;
"""
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.comp"
            path.write_text(text, encoding="utf-8")
            facts = compute.shader_facts(path)
            self.assertEqual(facts["version"], 430)
            self.assertEqual(facts["local"], (4, 2, 1))
            self.assertEqual(facts["buffers"], {2})
            self.assertEqual(facts["images"], {3, 4})

    def test_c_contract_is_present(self):
        issues = compute.check_static()
        self.assertEqual(issues, [])

    def test_contract_needles_are_specific(self):
        self.assertEqual(set(compute.EXPECTED),
                         {"light_cull.comp", "oracle_gpu.comp",
                          "gfx_particle_update.glsl", "row_fft_lab.comp"})
        self.assertIn("gX_RHI_DispatchCompute((gX_U32)tilesX",
                      compute.SOURCE_CONTRACTS["src/renderer/gfx/clusters.c"][-1])
        self.assertIn("Particles: GPU path unavailable — disabled",
                      compute.SOURCE_CONTRACTS["src/renderer/gfx/particle.c"])
        self.assertIn("gX_RendererGFX_Particle_Capable(caps, gX_GL.hasCompute, gX_GL.hasSSBO)",
                      compute.SOURCE_CONTRACTS["src/renderer/gfx/particle.c"])
        self.assertIn("Particles: buffer allocation failed — disabled",
                      compute.SOURCE_CONTRACTS["src/renderer/gfx/particle.c"])
        self.assertIn("gX_RHI_DispatchCompute(fft->height, 1, 1)",
                      compute.SOURCE_CONTRACTS[
                          "src/renderer/analog/row_fft.c"][-1])
        self.assertIn("CPU fallback",
                      compute.SOURCE_CONTRACTS["src/renderer/analog.c"])


if __name__ == "__main__":
    unittest.main()
