#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: L02/L03 lighting bounds contract. The fixed tile grid must reject
#   oversized views before writes, and shadow slots outside the shared
#   six-layer range must be skipped rather than clamped.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLUSTERS_H = ROOT / "src/renderer/gfx/clusters.h"
CLUSTERS_C = ROOT / "src/renderer/gfx/clusters.c"
SHADER_C = ROOT / "src/renderer/gfx/shader.c"
LIGHT_H = ROOT / "src/renderer/gfx/light.h"
DRAW_C = ROOT / "src/renderer/gfx/draw.c"
TESTS = ROOT / "src/main_tests.c"
CHECK = ROOT / "scripts/light_bounds_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class LightBoundsContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clusters_h = CLUSTERS_H.read_text()
        cls.clusters_c = CLUSTERS_C.read_text()
        cls.shader_c = SHADER_C.read_text()
        cls.light_h = LIGHT_H.read_text()
        cls.draw_c = DRAW_C.read_text()
        cls.tests = TESTS.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_tile_grid_has_dimension_admission(self):
        for token in ("gX_RendererGFX_LightClusters_Admit",
                      "GX_CLUSTER_TILE", "GX_CLUSTER_GRID_SIDE"):
            self.assertIn(token, self.clusters_h)
        self.assertIn("!gX_RendererGFX_LightClusters_Admit(rw, rh)",
                      self.clusters_c)
        self.assertIn("gfx->clusters.gridValid = 0;", self.clusters_c)
        self.assertIn("gfx->clusters.gridValid = 1;", self.clusters_c)
        self.assertIn("gfx->clusters.gridValid", self.shader_c)

    def test_point_shadow_slot_is_rejected_not_clamped(self):
        self.assertIn("gX_RendererGFX_PointShadow_SlotAdmit", self.light_h)
        self.assertIn("gX_RendererGFX_PointShadow_SlotAdmit(lightIdx)",
                      self.draw_c)
        self.assertIn("POINT_SHADOW: skip authored slot", self.draw_c)
        self.assertNotIn("lightIdx >= gX_GFX_MAX_POINT_SHADOW_LIGHTS",
                         self.draw_c)
        self.assertNotIn("lightIdx = gX_GFX_MAX_POINT_SHADOW_LIGHTS - 1",
                         self.draw_c)

    def test_native_cases_and_gate(self):
        for token in ("LIGHT_BOUNDS: PASS", "4097", "5120",
                      "gX_RendererGFX_PointShadow_SlotAdmit(64)"):
            self.assertIn(token, self.tests)
        for token in ("LIGHT_BOUNDS: PASS", "LIMITS_FAILURE_SAFETY: PASS",
                      "TEST_ONLY: 0 errors"):
            self.assertIn(token, self.check)
        self.assertIn("light-bounds-check", self.makefile)
        self.assertIn('script = "light_bounds_check.py"', self.gates)

    def test_limits_failure_safety_contract(self):
        particle_h = (ROOT / "src/renderer/gfx/particle.h").read_text()
        particle_c = (ROOT / "src/renderer/gfx/particle.c").read_text()
        weather_h = (ROOT / "src/renderer/gfx/weather.h").read_text()
        weather_c = (ROOT / "src/renderer/gfx/weather.c").read_text()
        splat_h = (ROOT / "src/renderer/gfx/splat.h").read_text()
        splat_c = (ROOT / "src/renderer/gfx/splat.c").read_text()
        self.assertIn("gX_RendererGFX_Particle_Capable", particle_h)
        self.assertIn("!caps->isGLES && caps->hasCompute && caps->hasSSBO",
                      particle_h)
        self.assertIn("gX_RendererGFX_Particle_Capable(caps, gX_GL.hasCompute, gX_GL.hasSSBO)",
                      particle_c)
        self.assertLess(
            particle_c.index("gX_RendererGFX_Particle_Capable(caps"),
            particle_c.index('gX_RHI_Buffer_Create("particle_ssbo")'))
        for token in ("GX_T_PARTICLE_ALLOC_FAIL",
                      "Particles: buffer allocation failed — disabled",
                      "Particle_ReleaseGPU(p)",
                      "gX_F32 *zero = Particle_AllocateZero(sz);"):
            self.assertIn(token, particle_c)
        for token in ("buffersReady", "GX_T_WEATHER_ALLOC_FAIL_AT",
                      "buffersReady = 1;", "Weather_FreeCPU(weather);"):
            self.assertIn(token, weather_h + weather_c)
        self.assertIn("if (!weather->buffersReady)", weather_c)
        self.assertLess(weather_c.index("if (!weather->buffersReady)"),
                        weather_c.index("if (gX_RHI_GetCaps()->isGLES)"))
        for token in ("buffersReady", "initFailed", "GX_T_SPLAT_ALLOC_FAIL_AT",
                      "GX_T_SPLAT_SHADER_FAIL",
                      "Splat: render shader failed — disabled",
                      "candidateVao", "candidateVbo", "candidateProg"):
            self.assertIn(token, splat_h + splat_c)
        self.assertIn("if (!splat->buffersReady)", splat_c)
        self.assertIn("!splat->initFailed", splat_c)
        for token in ("LIMITS_FAILURE_SAFETY: PASS", "particle_profiles=7",
                      "weather_faults=%u splat_faults=%u"):
            self.assertIn(token, self.tests)


if __name__ == "__main__":
    unittest.main()
