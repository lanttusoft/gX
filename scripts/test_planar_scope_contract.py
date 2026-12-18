#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C06 — display-free contract for the planar capture's balanced
#   wrapper scope and dedicated-FBO buffer selection.
"""Pin the planar initial scope close and buffer order."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
DRAWING = (ROOT / "src/wrappers/drawing.c").read_text()
RHI_FBO = (ROOT / "src/rhi/rhi_fbo.c").read_text()
RHI_FBO_H = (ROOT / "src/rhi/rhi_fbo.h").read_text()
GATE = (ROOT / "scripts/planar_scope_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()


class PlanarScopeContract(unittest.TestCase):
    def test_initial_scope_is_closed(self):
        self.assertIn("close the initial clear scope", DRAW)
        self.assertIn("GX_GFX_BUFFER_AUDIT", GATE)
        self.assertIn("frame_scope_leak", GATE)
        self.assertIn("target_end", GATE)

    def test_dedicated_scope_names_the_actual_fbo(self):
        self.assertIn("gX_RenderTexture captureTarget = *planeRT;", DRAW)
        self.assertIn("captureTarget.id = captureFbo;", DRAW)
        self.assertIn("captureTarget.depth.id = captureColorDepth;", DRAW)
        self.assertIn("gX_Drawing_BeginTexture(captureTarget);", DRAW)
        self.assertEqual(
            DRAW.count("gX_Drawing_BeginTexture(captureTarget);"), 1)

    def test_nested_targets_restore_state(self):
        self.assertIn("GX_DRAW_TARGET_SCOPE_MAX", DRAWING)
        self.assertIn("s_drawTargetDepth", DRAWING)
        self.assertIn("gX_RHI_Matrix_Push();", DRAWING)
        self.assertIn("gX_RHI_Matrix_Pop();", DRAWING)
        self.assertNotIn("gX_RHI_BindFBO(scope.fbo);", DRAWING)
        self.assertIn("gX_RHI_BindDrawFBO(scope.fbo);", DRAWING)
        self.assertIn("gX_RHI_BindReadFBO(scope.readFbo);", DRAWING)
        self.assertIn("scope->readFbo = (gX_U32)previousReadFbo;", DRAWING)
        self.assertIn("gX_RHI_Viewport(scope.vpX, scope.vpY", DRAWING)
        self.assertIn("DRAW_TARGET: begin", DRAWING)
        self.assertIn("DRAW_TARGET: end", DRAWING)
        self.assertIn("nested target restore", GATE)
        self.assertIn("top-level target keeps the historical unbind", DRAWING)
        self.assertIn("captureRestoreFbo", DRAW)
        self.assertIn("gX_Drawing_BeginTexture(captureTarget);", DRAW)

    def test_nested_restore_proves_actual_split_state(self):
        for token in ("gX_RHI_GetDrawFBOActual", "gX_RHI_GetReadFBOActual",
                      "gX_RHI_GetIntegerv(gX_RHI_VIEWPORT, actualVp)",
                      "gX_RHI_Matrix_GetProjection()",
                      "gX_RHI_Matrix_GetModelview()",
                      "memcmp(&actualProjection, &scope.savedProjection",
                      "memcmp(&actualModelview, &scope.savedModelview",
                      "bindMatch", "vpMatch", "matrixMatch",
                      "GX_T_DRAW_TARGET_SPLIT_FRAME",
                      "origin=%d,%d"):
            self.assertIn(token, DRAWING)
        self.assertIn("gX_RHI_GetReadFBOActual", RHI_FBO)
        self.assertIn("GL_READ_FRAMEBUFFER_BINDING", RHI_FBO)
        self.assertIn("gX_RHI_GetReadFBOActual", RHI_FBO_H)
        for token in ("bind_mismatch", "SPLIT_FRAME", "split_witness",
                      "prevRead", "bindMatch", "vpMatch", "matrixMatch",
                      "ODD_WIDTH = 961", "ODD_HEIGHT = 601",
                      "odd_target={ODD_WIDTH}x{ODD_HEIGHT}",
                      "bind_mismatch=0"):
            self.assertIn(token, GATE)

    def test_buffers_follow_the_dedicated_bind(self):
        anchor = DRAW.find("gX_RHI_BindFBO(s_planarFbo);")
        self.assertGreaterEqual(anchor, 0)
        self.assertGreater(
            DRAW.find("gX_RHI_DrawBuffer(gX_RHI_COLOR_ATTACHMENT0);", anchor),
            anchor)
        self.assertGreater(
            DRAW.find("gX_RHI_ReadBuffer(gX_RHI_COLOR_ATTACHMENT0);", anchor),
            anchor)

    def test_gate_is_registered(self):
        self.assertIn("[gate.planar-scope]", MANIFEST)


if __name__ == "__main__":
    unittest.main()
