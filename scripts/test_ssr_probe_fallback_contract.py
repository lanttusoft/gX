#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for GX-I155 SSR local-probe fallback.
import unittest

import ssr_probe_fallback_check as check


ROOT = check.ROOT


class SsrProbeFallbackTests(unittest.TestCase):
    def test_probe_units_and_target_fields(self):
        constants = (ROOT / "src/renderer/gfx/constants.h").read_text()
        for token in ("gX_GFX_TEXUNIT_SSR_PROBE0",
                      "gX_GFX_TEXUNIT_SSR_PROBE1",
                      "gX_GFX_TEXUNIT_SSR_PROBE2",
                      "gX_GFX_TEXUNIT_SSR_PROBE3"):
            self.assertIn(token, constants)
        ssr = (ROOT / "src/renderer/gfx/ssr.h").read_text()
        for token in ("probeFallbackEnabled", "probeMapLoc[4]",
                      "probePosLoc[4]", "probeCountLoc", "probeBoxLoc"):
            self.assertIn(token, ssr)

    def test_env_and_locations(self):
        load = (ROOT / "src/renderer/gfx/load.c").read_text()
        self.assertIn("GX_T_SSR_PROBE_FALLBACK", load)
        self.assertIn("probeFallbackEnabled", load)
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        for token in ("probeMap0", "probeMap3", "probePos0", "probePos3",
                      "probeCount", "probeBox"):
            self.assertIn(token, update)

    def test_binding_and_trace(self):
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("GX_T_SSR_PROBE_TRACE", draw)
        self.assertIn("probeFallbackEnabled", draw)
        self.assertIn("gX_GFX_TEXUNIT_SSR_PROBE0", draw)
        self.assertIn("gX_RHI_Uniform_Vec3(gfx->ssr.probeBoxLoc", draw)
        self.assertIn("SSR_PROBE: frame=%llu enabled=%d ready=%d count=%u legacy=%d", draw)
        self.assertIn("hasPlanarOwnerLoc", draw)

    def test_shader_selection_and_box_projection(self):
        shader = (ROOT / "resources/shader/gfx_ssr.frag").read_text()
        for token in ("uniform samplerCube probeMap0;",
                      "uniform samplerCube probeMap3;",
                      "uniform int probeCount = 0;",
                      "uniform vec3 probeBox = vec3(50.0, 12.0, 50.0);",
                      "uniform int   hasPlanarOwner = 0;",
                      "bool probeFallbackAt(vec3 origin, vec3 direction",
                      "vec3 probeLookupDirection(vec3 origin, vec3 direction",
                      "float blendB = 0.5 * (1.0 - t);",
                      "vec3 lookupOrigin = worldPos;",
                      "lookupOrigin = mr.hitPos;",
                      "envColorAt(lookupOrigin, curDir, pxRough)",
                      "if (probeFallbackAt(origin, dir, rough, probeColor))"):
            self.assertIn(token, shader)
        self.assertIn("textureLod(probeMap0, dir, lod).rgb", shader)
        self.assertIn("color = mix(color,", shader)

    def test_gate_fixture_and_thresholds(self):
        document = check.fixture(True)
        self.assertTrue(document["state"]["ENABLE_SSR"])
        self.assertFalse(document["state"]["ENABLE_REFLECTIONS"])
        self.assertTrue(document["models"][0]["params"]["enableReflections"])
        self.assertTrue(all(model["params"]["receiveSSR"]
                            for model in document["models"]))
        self.assertLess(check.MAX_CONTROL_MEAN, check.MIN_IMAGE_MEAN)
        self.assertGreater(check.MIN_CHANGED, 0)
        self.assertGreater(check.MIN_PROBE_DELTA, 0)
        self.assertGreater(check.MIN_LEGACY_DELTA, 0)


if __name__ == "__main__":
    unittest.main()
