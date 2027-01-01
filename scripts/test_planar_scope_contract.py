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
MATERIAL = (ROOT / "scripts/gfx_planar_material_check.py").read_text()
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

    def test_nested_raw_fills_upload_complete_state(self):
        for token in ("gfx_planar_raw_fill_poison",
                      "gfx_planar_raw_fill_common",
                      "gfx_planar_raw_fill_depth",
                      "gfx_planar_raw_fill_trace",
                      "GX_T_PLANAR_RAW_POISON", "GX_T_PLANAR_RAW_TRACE",
                      "GX_T_PLANAR_RAW_NO_DEPTH", "PLANAR_RAW_FILL",
                      "planarOwnerGateLoc, 0",
                      "hasPlanarOwnerMapLoc, 0",
                      "planarOwnerIdLoc, 0",
                      "planarOwnerPassLoc, 0",
                      "ssrMaterialPassLoc, 0",
                      "curvedNormalWeightLoc, 0",
                      "gX_UseSkinningLoc, 0",
                      "gX_UseSkinningLoc, 1",
                      "planarOwnerPassLoc, 1",
                      "planarOwnerCurvedLoc, 1",
                      "ssrMaterialPassLoc, 1",
                      "ssrNormalPassLoc, 1",
                      "PLANAR_RAW_DEPTH_TABLE",
                      "gfx_planar_raw_fill_depth_table",
                      "capture ? capture->plane : -1",
                      "missing=%u", "capture_plane_id=%d",
                      "cube_pos_b=", "skinning=%d",
                      "planarReflectionStrengthLoc",
                      "model->params.planarReflectionStrength",
                      "hasPlanarDepthLoc, 0",
                      "waveAmplitudeLoc, 0.0f",
                      "probeBlendBLoc, 0.0f",
                      "gXProbeSkyOnlyA", "gXProbeSkyOnlyB",
                      "cubeMapLoc", "cubeMapBLoc",
                      "gX_RHI_GetUniformfv", "gX_RHI_GetUniformiv",
                      "gX_RHI_TEXTURE_BINDING_2D",
                      "gX_RHI_TEXTURE_BINDING_CUBE_MAP",
                      "capture->depthTex",
                      "gX_GFX_TEXUNIT_PLANAR_DEPTH_MAIN"):
            self.assertIn(token, DRAW)
        self.assertEqual(DRAW.count("gfx_planar_raw_fill_poison(gfx);"), 2)
        self.assertEqual(DRAW.count("gfx_planar_raw_fill_common(gfx, rmodel);"), 2)
        self.assertEqual(
            DRAW.count("gfx_planar_raw_fill_depth(gfx, &sourceCapture);"), 1)
        self.assertEqual(
            DRAW.count("gfx_planar_raw_fill_trace(gfx, rmodel,"), 2)
        for token in ("make_nested_pair_fixture", "require_nested_match",
                      "require_nested_visible", "nested_region_delta",
                      "parse_nested_raw_trace", "parse_nested_depth_table",
                      "RAW_DEPTH_TABLE_RE",
                      "validate_nested_row", "validate_nested_pair_rows",
                      "validate_nested_axis_rows", "RAW_FILL_RE",
                      "fullmatch", "capture_plane_id", "missing",
                      "owner_pass", "owner_curved", "ssr_material",
                      "ssr_normal", "curved_weight", "skinning",
                      "cube_pos_b", "depth_table", "GX_T_PLANAR_RAW_POISON",
                      "strength0", "strength1", "owner", "depth",
                      "fallback", "GX_T_PLANAR_RAW_NO_DEPTH",
                      "GX_MIRROR_ENERGY", "axis_bounce",
                      "axis_multi", "depth_expected", "depth_unit",
                      "planar nested raw state"):
            self.assertIn(token, MATERIAL)

    def test_gate_is_registered(self):
        self.assertIn("[gate.planar-scope]", MANIFEST)


if __name__ == "__main__":
    unittest.main()
