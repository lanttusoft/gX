#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I168 phase 2 — source contract for validated per-plane planar
#   capture tuples and the no-plane-0 fallback rule.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
MODEL = ROOT / "src/renderer/gfx/model.c"
REFLECTION_H = ROOT / "src/renderer/gfx/reflection.h"
LOAD = ROOT / "src/renderer/gfx/load.c"
MAKEFILE = ROOT / "Makefile"
GATE = ROOT / "scripts/planar_capture_check.py"
MANIFEST = ROOT / "gates.toml"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"


class PlanarCaptureContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.model = MODEL.read_text()
        cls.reflection_h = REFLECTION_H.read_text()
        cls.load = LOAD.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gate = GATE.read_text()
        cls.manifest = MANIFEST.read_text()

    def test_capture_record_and_accessor(self):
        self.assertIn("gX_RendererGFX_PlanarCapture", self.reflection_h)
        self.assertIn("depthTex", self.reflection_h)
        self.assertIn("generation", self.reflection_h)
        self.assertIn("gX_RendererGFX_Planar_GetCapture", self.reflection_h)
        self.assertIn("gX_RendererGFX_Planar_GetCapture", self.draw)
        self.assertIn("planarCaptureFrame[plane]", self.draw)
        self.assertIn("planarCaptureGeneration[plane]", self.draw)

    def test_per_plane_extent_and_generation(self):
        self.assertIn("planarDepthWidth[GFX_PLANAR_MAX]", self.reflection_h)
        self.assertIn("planarDepthHeight[GFX_PLANAR_MAX]", self.reflection_h)
        self.assertIn("planarCoverageWidth[GFX_PLANAR_MAX]", self.reflection_h)
        self.assertIn("planarGeneration", self.reflection_h)
        self.assertIn("planarGeneration++", self.draw)
        self.assertIn("planarDepthWidth[planeIndex]", self.draw)
        self.assertIn("planarCoverageWidth[planeIndex]", self.draw)

    def test_no_plane_zero_substitution(self):
        index = self.draw.index(
            "gX_I32 gX_RendererGFX_Planar_IndexForModel(")
        end = self.draw.index(
            "gX_I1 gX_RendererGFX_Planar_GetCapture(", index)
        self.assertIn("return -1;", self.draw[index:end])
        self.assertIn("planarCaptureValid", self.model)
        self.assertIn("gX_RendererGFX_Planar_GetCapture(gfx, 0",
                      self.draw)

    def test_diagnostic_fail_and_trace(self):
        self.assertIn("GX_T_PLANAR_CAPTURE_FAIL", self.draw)
        self.assertIn("GX_T_PLANAR_RAW_REJECT", self.draw)
        self.assertIn("GX_T_PLANAR_ZERO_VAO", self.draw)
        self.assertIn("gfx_planar_zero_vao_forced", self.draw)
        self.assertIn("planarDrawOk = 0;", self.draw)
        self.assertIn("planarDrawOk", self.draw)
        self.assertIn("raw draw rejected", self.draw)
        rhi = (ROOT / "src/rhi/rhi.h").read_text()
        self.assertIn("gX_I1 gX_Raw_Mesh_Draw", rhi)
        self.assertIn("GX_T_PLANAR_RAW_REJECT", self.gate)
        self.assertIn("raw_fail1", self.gate)
        self.assertIn("GX_T_PLANAR_ZERO_VAO", self.gate)
        self.assertIn("zero_fail1", self.gate)
        self.assertIn("zero_fail1_planes=", self.gate)
        self.assertIn("GX_T_PLANAR_CAPTURE_TRACE", self.model)
        self.assertIn("PLANAR_BIND", self.model)
        self.assertIn("GX_T_PLANAR_CAPTURE_FAIL", self.gate)
        self.assertIn("GX_RESIZE_STRESS", self.gate)
        self.assertIn("resize={resize_w}x{resize_h}", self.gate)
        self.assertIn("GX_RESIZE_TEST", self.gate)
        self.assertIn("same_size=identity", self.gate)
        self.assertIn("GX_GFX_PRESET_RELOAD", self.gate)
        self.assertIn("GX_GFX_PRESET_RELOAD", editor_source_text())

    def test_rejected_plane_keeps_ssr(self):
        #ai: GX-I201 — a rejected receiver must not lose both planar and SSR.
        #    Suppression uses the receiver's own tuple; the shader owner flag
        #    uses the validated plane-0/pair tuple, and the floor witness reads
        #    the resolved SSR target.
        self.assertIn("receiverPlanarValid", self.model)
        self.assertIn("only this receiver's own validated", self.model)
        self.assertIn("SSR_RECEIVER", self.model)
        self.assertIn("planarAuxValid ? 1 : 0", self.draw)
        self.assertIn("SSR_OWNER", self.draw)
        for token in ("floor_fixture", "floor_red", "GX_HDRDUMP_RT",
                      "GX_T_PLANAR_CAPTURE_FAIL", "floor_fail_on",
                      "FLOOR_MIN_DELTA", "inspector_capture",
                      "inspector_valid", "inspector_fail0", "GX_RT_VIEW",
                      'for view in ("planar", "planar0")',
                      "generic planar inspector payload differs",
                      "GX_RT_DUMP_FRAME",
                      "failed planar capture was still inspectable",
                      "showcase_view_capture", "check_showcase_planar_view",
                      "showcase-planar-view",
                      "showcase view 8 did not draw validated plane 0",
                      "showcase view 8 drew a failed or stale planar capture",
                      "showcase_view8="):
            self.assertIn(token, self.gate)

    def test_runtime_target(self):
        self.assertIn("planar-capture-check", self.makefile)
        self.assertIn("planar_capture_check.py", self.makefile)
        self.assertIn("planar_owner_check", self.gate)
        self.assertIn("[gate.planar-capture]", self.manifest)
        self.assertIn("planar_capture_check.py", self.manifest)
        self.assertIn('tier = ["diagnostic"]', self.manifest)


if __name__ == "__main__":
    unittest.main()
