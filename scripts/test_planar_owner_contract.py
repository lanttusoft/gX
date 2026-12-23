#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I168 — display-free controls for the visible planar ownership prepass.
import unittest

import planar_owner_check as check


ROOT = check.ROOT


class PlanarOwnerTests(unittest.TestCase):
    def test_owner_fields_and_locations(self):
        reflection = (ROOT / "src/renderer/gfx/reflection.h").read_text()
        for token in ("planarOwnerEnabled", "planarOwnerPass",
                      "planarOwnerFrame", "planarOwner",
                      "planarDepthTex", "planarDepthWidth",
                      "planarDepthHeight", "planarCoverageEnabled",
                      "planarCoverageDepthTex", "planarCoverageWidth",
                      "planarCoverageHeight", "planarCoverageFrame",
                      "planarCoveragePass"):
            self.assertIn(token, reflection)
        shader = (ROOT / "src/renderer/gfx/shader.h").read_text()
        for token in ("planarOwnerPassLoc", "planarOwnerIdLoc"):
            self.assertIn(token, shader)
        source = (ROOT / "src/renderer/gfx/shader.c").read_text()
        for token in ("GFX_SHADER_GETLOC(planarOwnerPass)",
                      "GFX_SHADER_GETLOC(planarOwnerId)"):
            self.assertIn(token, source)

    def test_owner_upload_and_shader_branch(self):
        model = (ROOT / "src/renderer/gfx/model.c").read_text()
        for token in ("gfx->reflection.planarOwnerPass",
                      "gX_RendererGFX_Planar_IndexForModel",
                      "rshader->locations.planarOwnerPassLoc",
                      "rshader->locations.planarOwnerIdLoc",
                      "model->params.mirrorPair == 0"):
            self.assertIn(token, model)
        shader = (ROOT / "resources/shader/standard.frag").read_text()
        for token in ("uniform int planarOwnerPass = 0;",
                      "uniform int planarOwnerId = 0;",
                      "if (planarOwnerPass == 1)",
                      "float onPlane = 1.0 - smoothstep(0.01, 0.03,",
                      "float(planarOwnerId) / 255.0"):
            self.assertIn(token, shader)

    def test_owner_target_and_pass(self):
        load = (ROOT / "src/renderer/gfx/load.c").read_text()
        for token in ("GX_T_PLANAR_OWNER", "reflection.planarOwnerEnabled",
                      "GX_GFX_RT_INIT_LDR(gfx, reflection.planarOwner)"):
            self.assertIn(token, load)
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        self.assertIn("GX_GFX_RT_RELOAD(gfx, reflection.planarOwner)", update)
        self.assertIn("gX_RendererGFX_RenderTexture_Update(&gfx->reflection.planarOwner)",
            update)
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("Pass_On_PlanarOwner", pipeline)
        self.assertIn("Pass_Run_PlanarOwner", pipeline)
        self.assertIn('"planar_owner"', pipeline)
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        for token in ("PLANAR_OWNER_STATS:", "PLANAR_OWNER:",
                      "gX_RendererGFX_Planar_DrawOwner",
                      "PLANAR_DEPTH_STATS:", "GX_T_PLANAR_DEPTH_STATS",
                      "GX_T_PLANAR_COVERAGE",
                      "PLANAR_COVERAGE_DEPTH:", "PLANAR_COVERAGE_DRAW:",
                      "coverage_geometry", "gfx_planar_depth_stats",
                      "gX_RendererGFX_Planar_DepthCleanup"):
            self.assertIn(token, draw)
        self.assertIn("gX_RendererGFX_Planar_DepthCleanup(gfx)",
            (ROOT / "src/renderer/gfx/load.c").read_text())
        self.assertIn("gfx->reflection.planarCoverageEnabled",
            (ROOT / "src/renderer/gfx/update.c").read_text())

    def test_fixture_and_thresholds(self):
        document = check.fixture()
        self.assertFalse(document["state"]["ENABLE_SSR"])
        self.assertFalse(document["state"]["ENABLE_REFLECTIONS"])
        self.assertTrue(document["models"][0]["params"]["planarReflection"])
        off = check.fixture(planar_off=True)
        self.assertFalse(off["models"][0]["params"]["planarReflection"])
        self.assertGreater(check.MIN_OWNER_PIXELS, 0)
        self.assertGreater(check.MIN_TOTAL_OWNER, check.MIN_FLAG_DROP)
        self.assertGreater(check.MIN_ONPLANE, 0)
        self.assertGreater(check.MIN_DEPTH_GEOMETRY, 0)
        self.assertGreater(check.MIN_COVERAGE_HOLES, 0)
        self.assertFalse(check.fixture(single_plane=True)
                         ["models"][0]["params"]["planarReflection"])
        self.assertTrue(check.fixture(single_plane=True)
                        ["models"][1]["params"]["planarReflection"])
        self.assertTrue(check.DEPTH_RE.search(
            "PLANAR_DEPTH_STATS: frame=30 plane=0 tex=1 size=1024x768 "
            "min=0.500000 max=1.000000 geometry=10 finite=786432 "
            "coverage_geometry=20 holes=5 "
            "color=0.500000,0.500000,0.500000"))

    def test_opt_in_target(self):
        makefile = (ROOT / "Makefile").read_text()
        self.assertIn("planar-owner-check", makefile)
        self.assertIn("planar_owner_check.py", makefile)


if __name__ == "__main__":
    unittest.main()
