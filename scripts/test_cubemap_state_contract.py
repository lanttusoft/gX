#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C07 — display-free contract for cubemap/IBL capture isolation.
"""Pin seamless, caller-FBO, RHI matrix and split draw/read restoration."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
GL_STATE_H = (ROOT / "src/rhi/gl_state.h").read_text()
GL_STATE_C = (ROOT / "src/rhi/gl_state.c").read_text()
CUBEMAP = (ROOT / "src/renderer/cubemap.c").read_text()
UPDATE = (ROOT / "src/renderer/gfx/update.c").read_text()
GATE = (ROOT / "scripts/cubemap_state_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()


class CubemapStateContract(unittest.TestCase):
    def test_state_saves_seamless_and_split_bindings(self):
        self.assertIn("seamlessEnabled", GL_STATE_H)
        self.assertIn("drawBuffer", GL_STATE_H)
        self.assertIn("readBuffer", GL_STATE_H)
        self.assertIn("gX_RHI_DRAW_BUFFER0", GL_STATE_C)
        self.assertIn("gX_RHI_READ_BUFFER", GL_STATE_C)
        self.assertIn("gX_RHI_TEXTURE_CUBE_MAP_SEAMLESS", GL_STATE_C)
        self.assertIn("DIFF_FIELD(seamlessEnabled", GL_STATE_C)
        self.assertIn("DIFF_FIELD(drawBuffer", GL_STATE_C)
        self.assertIn("DIFF_FIELD(readBuffer", GL_STATE_C)

    def test_cubemap_restores_rhi_and_state(self):
        self.assertIn("prevRhiModelview", CUBEMAP)
        self.assertIn("prevRhiProjection", CUBEMAP)
        self.assertIn("gX_RHI_Matrix_SetModelview(prevRhiModelview)", CUBEMAP)
        self.assertIn("gX_RHI_Matrix_SetProjection(prevRhiProjection)", CUBEMAP)
        self.assertIn("CUBEMAP_STATE:", CUBEMAP)
        self.assertIn('"cubemap_capture"', CUBEMAP)
        self.assertIn('"cubemap_render_capture"', CUBEMAP)
        self.assertIn("rhi_ok=", CUBEMAP)

    def test_ibl_restores_caller_fbo_and_split_bindings(self):
        self.assertIn("savedDrawBuffer", UPDATE)
        self.assertIn("savedReadBuffer", UPDATE)
        self.assertIn("gX_RHI_DRAW_BUFFER0", UPDATE)
        self.assertIn("gX_RHI_READ_BUFFER", UPDATE)
        self.assertIn("gX_GL_State_Push();", UPDATE)
        self.assertIn("gX_GL_State_Pop();", UPDATE)
        self.assertIn('"ibl_capture"', UPDATE)
        self.assertIn("IBL_STATE:", UPDATE)

    def test_gate_is_registered(self):
        self.assertIn("[gate.cubemap-state]", MANIFEST)
        self.assertIn("cubemap-state-check", MAKEFILE)
        self.assertIn("CUBEMAP_STATE_CHECK", GATE)
        self.assertIn("GL_STATE_DIFF", GATE)
        self.assertIn("IBL_STATE", GATE)


if __name__ == "__main__":
    unittest.main()
