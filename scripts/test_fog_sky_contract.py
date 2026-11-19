#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I086 — flat-sky fog endpoint contract. When matchVoidColor links fog
#   to the flat sky/clear color, the surface gain must be applied before the
#   fog blend so a fully fogged fragment reaches B, not exposure*B.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
FRAG = ROOT / "resources/shader/standard.frag"
FOG = ROOT / "resources/shader/common/fog.glsl"
SHADER = ROOT / "src/renderer/gfx/shader.c"
SHADER_H = ROOT / "src/renderer/gfx/shader.h"
UPDATE = ROOT / "src/renderer/gfx/update.c"
MAKEFILE = ROOT / "Makefile"


def legacy_color(exposure, lit, sky, fog):
    return tuple(exposure * ((1.0 - fog) * l + fog * b)
                 for l, b in zip(lit, sky))


def fixed_color(exposure, lit, sky, fog):
    return tuple((1.0 - fog) * exposure * l + fog * b
                 for l, b in zip(lit, sky))


class FogSkyContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frag = FRAG.read_text()
        cls.fog = FOG.read_text()
        cls.shader = SHADER.read_text()
        cls.shader_h = SHADER_H.read_text()
        cls.update = UPDATE.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_flat_sky_arm_applies_exposure_before_fog(self):
        self.assertIn("uniform int fogExposureBeforeBlend = 0;", self.frag)
        self.assertIn("float fogExposureApplied = 0.0;", self.frag)
        self.assertIn("if (fogExposureBeforeBlend == 1 && !diagnosticOutput)",
                      self.frag)
        self.assertIn("fogExposureApplied = 1.0;", self.frag)
        self.assertIn("if (fogExposureApplied == 0.0) color.rgb *= exposure;",
                      self.frag)
        pre = self.frag.index("if (fogExposureBeforeBlend == 1")
        fog_call = self.frag.index("fog(color);", pre)
        self.assertLess(pre, fog_call)
        self.assertIn("diagnosticOutput", self.frag)

    def test_flat_sky_predicate_and_link(self):
        self.assertIn("Shader_FlatSkyActive", self.shader)
        self.assertIn("gfx->fog.matchVoidColor && Shader_FlatSkyActive(gfx)",
                      self.shader)
        self.assertIn("ENABLE_PROCEDURAL_SKY", self.shader)
        self.assertIn("visibleImageSky", self.shader)
        self.assertIn("ENABLE_SKYBOX", self.shader)
        self.assertIn("if (gfx->fog.matchVoidColor) gfx->fog.color = gfx->sky.color;",
                      self.update)
        self.assertIn("fogExposureBeforeBlendLoc", self.shader_h)

    def test_fog_mix_is_smooth(self):
        self.assertIn("mix(color, fogColor, clamp(fogvalue, 0.0, 1.0))",
                      self.fog)

    def test_nonunit_exposure_endpoint(self):
        sky = (96.0, 144.0, 192.0)
        lit = (240.0, 180.0, 120.0)
        exposure = 0.8
        old_far = legacy_color(exposure, lit, sky, 1.0)
        new_far = fixed_color(exposure, lit, sky, 1.0)
        self.assertEqual(new_far, sky)
        self.assertNotEqual(old_far, sky)
        self.assertGreater(max(abs(a - b) for a, b in zip(old_far, sky)), 10.0)
        # At zero fog both formulas preserve the exposed surface.
        self.assertEqual(legacy_color(exposure, lit, sky, 0.0),
                         fixed_color(exposure, lit, sky, 0.0))
        # The fixed residual shrinks monotonically toward the sky.
        residuals = []
        for fog in (0.0, 0.25, 0.5, 0.75, 1.0):
            color = fixed_color(exposure, lit, sky, fog)
            residuals.append(max(abs(a - b) for a, b in zip(color, sky)))
        self.assertEqual(residuals[-1], 0.0)
        for earlier, later in zip(residuals, residuals[1:]):
            self.assertGreaterEqual(earlier, later)

    def test_gate_is_wired(self):
        self.assertIn("test_fog_sky_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
