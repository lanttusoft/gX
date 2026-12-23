#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 phase 3 — source contract for the opt-in terminal
#   planar-to-planar screen-space fallback.
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

import planar_ssr_fallback_check as check


ROOT = Path(__file__).resolve().parents[1]
LOAD = ROOT / "src/renderer/gfx/load.c"
DRAW = ROOT / "src/renderer/gfx/draw.c"
SSR = ROOT / "src/renderer/gfx/ssr.h"
REFLECTION = ROOT / "src/renderer/gfx/reflection.h"
SHADER = ROOT / "resources/shader/gfx_ssr.frag"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
GATE = ROOT / "scripts/planar_ssr_fallback_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class PlanarSsrFallbackContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.load = LOAD.read_text()
        cls.draw = DRAW.read_text()
        cls.ssr = SSR.read_text()
        cls.reflection = REFLECTION.read_text()
        cls.shader = SHADER.read_text()
        cls.pipeline = PIPELINE.read_text()

    def test_opt_in_and_owner_enable(self):
        self.assertIn("GX_T_PLANAR_SSR_FALLBACK", self.load)
        self.assertIn("planarSsrFallback", self.reflection)
        self.assertIn("planarSsrFallback > 0) divisor = 1",
            (ROOT / "src/renderer/gfx/update.c").read_text())
        self.assertIn("GX_T_PLANAR_FALLBACK_NOMAP", self.draw)
        self.assertIn("GX_T_PLANAR_FALLBACK_MASK", self.draw)
        self.assertIn("GX_T_PLANAR_FALLBACK_COVERAGE_PLANE", self.draw)
        self.assertIn("fallbackEffective", self.draw)
        self.assertIn("materialF0Enabled", self.draw)
        self.assertIn("planarCaptureMask", self.ssr)
        self.assertIn("planarSsrFallbackLoc", self.ssr)
        self.assertIn("planarCaptureVPLoc", self.ssr)
        self.assertIn("planarCoverageLoc[6]", self.ssr)
        self.assertIn("GX_T_PLANAR_FALLBACK_NOCOVERAGE", self.load)
        self.assertIn("planarCoverageFrame", self.reflection)
        self.assertIn("PLANAR_COVERAGE_BASE 14",
            (ROOT / "src/renderer/gfx/constants.h").read_text())
        self.assertIn("planarCoverageFrame[plane]",
                      (ROOT / "src/renderer/gfx/draw.c").read_text())

    def test_shader_route(self):
        self.assertIn("uniform int   planarSsrFallback = 0;", self.shader)
        self.assertIn("uniform int   planarCaptureMask = 0;", self.shader)
        self.assertIn("gX_PlanarOwnerIdConfAt", self.shader)
        #ai: GX-I202 — owner ids are exact texel samples; a bilinear adjacent
        #    id cannot enter the fallback compare.
        self.assertIn("gX_PlanarOwnerSample", self.shader)
        self.assertIn("texelFetch(planarOwnerMap", self.shader)
        self.assertNotIn("textureLod(planarOwnerMap", self.shader)
        self.assertIn("uniform mat4  planarCaptureVP[6];", self.shader)
        self.assertIn("gX_PlanarCoverageDepthAt", self.shader)
        self.assertIn("coverageProof", self.shader)
        self.assertIn("abs(covD - hitD) <= 0.0005", self.shader)
        self.assertIn("fallbackFrontFacing", self.shader)
        self.assertIn("hitNormalAt(firstMr.hitUV)", self.shader)
        self.assertIn("hitId != originId || planarSsrFallback == 2",
            self.shader)
        self.assertIn("(planarCaptureMask & (1 << originBit)) != 0",
            self.shader)
        self.assertIn("(planarCaptureMask & (1 << hitBit)) != 0",
            self.shader)
        self.assertIn("fallbackCommitted", self.shader)
        self.assertIn("coverage = fallbackCommitted ? fallbackWeight : opacity",
            self.shader)
        self.assertIn("planarFallbackPixel", self.shader)
        self.assertIn("ssrPlanarDefer == 1 && hasPlanarOwner == 1",
            self.shader)
        self.assertIn("packedRoughness > 1.5 && packedRoughness < 2.5",
            self.shader)

    def test_same_plane_predicate(self):
        #ai: GX-I202 — the exact-owner fixture has no same-plane terminal hit,
        #    so the mode-2 image mutation is a no-op there. Pin the predicate
        #    itself and the gate's exact-owner expectation.
        def allowed(mode, origin, hit):
            return hit != origin or mode == 2
        self.assertFalse(allowed(1, 1, 1))
        self.assertTrue(allowed(1, 1, 2))
        self.assertTrue(allowed(2, 1, 1))
        self.assertTrue(allowed(2, 1, 2))
        self.assertIn(
            "hitId != originId || planarSsrFallback == 2", self.shader)
        gate = GATE.read_text()
        self.assertIn("same_delta[\"pixels\"] != 0", gate)
        self.assertIn("same-plane mutation changed an exact-owner scene", gate)
        self.assertIn("same_plane=", gate)

    def test_composite_and_controls(self):
        self.assertIn("GX_HDRDUMP_RT", self.pipeline)
        self.assertIn('"ssr"', self.pipeline)
        gate = GATE.read_text()
        for control in ("GX_T_PLANAR_FALLBACK_MASK",
                        "GX_T_PLANAR_FALLBACK_NOMAP",
                        "GX_T_PLANAR_FALLBACK_NOCOVERAGE",
                        "GX_T_PLANAR_FALLBACK_COVERAGE_PLANE",
                        "GX_T_SSRDEBUG", "GX_T_SSR_MAP_DUMP"):
            self.assertIn(control, gate)
        self.assertIn("PLANAR_SSR_FALLBACK_CHECK: PASS", gate)
        self.assertIn("albedoTint", gate)
        self.assertIn("landmark", gate)
        self.assertIn("GX_T_MODEL_ZERO_VAO_COVERAGE_FRAME", gate)
        self.assertIn("coverage_failed", gate)
        self.assertIn("accepted=0", gate)
        self.assertIn("cov_fail=identity", gate)

    def test_route_and_diff_reject_nonfinite_payloads(self):
        width, height = 128, 128
        route = np.zeros((height, width, 4), dtype="<f4")
        route[..., 0] = 1.0 / 255.0
        route[..., 1] = 2.0 / 255.0
        route[..., 2] = 1.0
        route[..., 3] = 1.0
        route[height - 1, width - 1, :3] = 0.0
        header = b"SSRMAP01" + struct.pack("<II", width, height)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "route.bin"
            path.write_bytes(header + route[::-1].tobytes())
            flags = check.read_route(path)
            self.assertEqual(int(flags.sum()), width * height - 1)
            for value in (np.nan, np.inf, -np.inf):
                dirty = route.copy()
                dirty[0, 0, 0] = value
                path.write_bytes(header + dirty[::-1].tobytes())
                with self.subTest(value=value):
                    with self.assertRaisesRegex(RuntimeError,
                                                "non-finite"):
                        check.read_route(path)
        left = np.ones((4, 4, 4), dtype="<f4")
        right = np.ones((4, 4, 4), dtype="<f4")
        self.assertEqual(check.diff(left, right)["max"], 0.0)
        for value in (np.nan, np.inf, -np.inf):
            dirty = left.copy()
            dirty[0, 0, 3] = value
            with self.subTest(diff_value=value):
                with self.assertRaisesRegex(RuntimeError, "non-finite"):
                    check.diff(dirty, right)

    def test_gate_registered(self):
        self.assertIn("planar-ssr-fallback-check", MAKEFILE.read_text())
        self.assertIn("[gate.planar-ssr-fallback]", GATES.read_text())


if __name__ == "__main__":
    unittest.main()
