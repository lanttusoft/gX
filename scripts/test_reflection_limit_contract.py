#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 — the gate pins the planar-capture inclusion limit, not a
#   pack-wide reflection-depth bound. SSR is a separate screen-space path and
#   is deliberately not exercised here. Keep the per-plane native dumps, the
#   frame-local depth bindings, the planar exclusion and the non-planar control
#   coupled.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/reflection_limit_check.py"
TEST = ROOT / "scripts/test_reflection_limit_contract.py"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
MODEL = ROOT / "src/renderer/gfx/model.c"
DRAW = ROOT / "src/renderer/gfx/draw.c"
PACK = ROOT / "docs/reflection_pack.md"
GATES = ROOT / "gates.toml"
MAKEFILE = ROOT / "Makefile"
AXIS = ROOT / "resources/tools/axis_mirrors.json"


class ReflectionLimitContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = SCRIPT.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.model = MODEL.read_text()
        cls.draw = DRAW.read_text()
        cls.pack = PACK.read_text()
        cls.gates = GATES.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_gate_has_per_plane_arms_and_native_dumps(self):
        for token in (
                'GX_RT_VIEW": f"planar{plane}"',
                '"GX_RT_DUMP_DIR"',
                '"GX_RT_DUMP_FRAME"',
                "PLANAR_BIND",
                "PLANAR_BIND_DEPTH",
                "planar limit: plane {plane} captured a planar wall",
                "planar limit: plane {plane} capture is empty",
                "non-planar control: wall missing",
                "planar limit: non-planar object missing",
                "left_planar",
                "MIN_RED_DELTA", "expected {WIDTH}x{HEIGHT}",
                "MIN_BLUE_EXTENT", "blue_extent",
                "plane 0 blue object outside the central ROI",
                "plane 1 blue object outside the left ROI"):
            self.assertIn(token, self.script)
        self.assertIn("axis_mirrors.json", self.script)
        self.assertIn("primitive/cube.glb", self.script)
        self.assertIn("color_counts", self.script)
        self.assertIn("blue_extent", self.script)

    def test_planar_inspector_is_current_frame_only(self):
        #ai: GX-I202 — b188f05 moved the freshness check from the pipeline
        #    orchestrator into the capture accessor; keep the contract on the
        #    file that owns it.
        for token in ("planarCaptureFrame[plane] != maindata.frameCount",
                      "planarFilled[plane]"):
            self.assertIn(token, self.draw)
        self.assertIn("GFX_PLANAR_MAX", self.draw)
        self.assertIn('"planar"', self.pipeline)

    def test_contract_names_the_planar_capture_limit(self):
        self.assertIn("### 1.11 Hard limits (as-built)", self.pack)
        self.assertIn("Planar capture depth", self.pack)
        self.assertIn(
            "One planar color capture per receiver plane", self.pack)
        self.assertIn("not a pack-wide reflection-depth bound", self.pack)
        self.assertIn("SSR can hit a planar receiver", self.pack)
        self.assertIn("Tagged facing pair", self.pack)
        self.assertIn("N-mirror recursion", self.pack)
        self.assertIn("mirrorPair", self.pack)
        self.assertIn("GX_PLANAR_BOUNCES=2", self.pack)

    def test_planar_fog_handoff_is_plane_zero_only(self):
        #ai: GX-I202 — the planar fog pass is plane-0-only by construction;
        #    the skip hook is the unfogged A/B reference.
        for token in ("GX_T_FOG_SKIP_PLANAR", "fog_plane0", "fog_plane1",
                      "MIN_FOG_PIXELS", "MIN_FOG_MEAN",
                      "ENABLE_VOLUME_FOG", "fogVolume"):
            self.assertIn(token, self.script)
        self.assertIn("if (planeIndex == 0 && !bouncePass)", self.draw)
        self.assertIn("gX_RendererGFX_FogVolume_PlanarFog", self.draw)

    def test_refractive_surfaces_are_forward_only(self):
        for token in ("forwardOnlySurface",
                      "gfx_glass_post_capture(",
                      "!forwardOnlySurface"):
            self.assertIn(token, self.model)
        start = self.draw.index(
            "static gX_I1 gfx_model_planar_plane_eligible(")
        end = self.draw.index("\n}\n", start) + 3
        self.assertIn("gfx_glass_post_capture(", self.draw[start:end])
        source = self.draw.index(
            "static gX_I1 gfx_model_planar_source(gX_RendererGFX *gfx,\n"
            "    gX_RendererGFX_Model *model)\n{")
        self.assertIn("gfx_model_planar_plane_eligible(gfx, model)",
                      self.draw[source:source + 300])
        self.assertIn("sphere.glb", self.script)
        self.assertIn("refractive planar receiver was active", self.script)

    def test_gate_is_registered_as_focused_evidence(self):
        self.assertIn("[gate.reflection-limit]", self.gates)
        self.assertIn("reflection_limit_check.py", self.gates)
        self.assertIn('tier = ["diagnostic"]', self.gates)
        self.assertIn(".PHONY: reflection-limit-check", self.makefile)
        self.assertIn("reflection-limit-check: all", self.makefile)
        self.assertIn("test_reflection_limit_contract.py", self.makefile)
        self.assertTrue(AXIS.exists())


if __name__ == "__main__":
    unittest.main()
