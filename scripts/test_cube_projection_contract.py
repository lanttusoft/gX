#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C10 — display-free contract for canonical point-shadow FOV and
#   face-sized raymarch cubemap captures.
"""Pin cube capture projection and owned-FBO coverage."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
LIGHT = (ROOT / "src/renderer/gfx/light.c").read_text()
CUBEMAP = (ROOT / "src/renderer/cubemap.c").read_text()
RAYMARCH = (ROOT / "src/renderer/raymarch.c").read_text()
GATE = (ROOT / "scripts/cube_projection_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()


class CubeProjectionContract(unittest.TestCase):
    def test_point_shadow_uses_canonical_face_fov(self):
        self.assertIn("usedFov = 90.0f;", LIGHT)
        self.assertIn("GX_T_POINT_SHADOW_FOV_LEGACY", LIGHT)
        self.assertIn("POINT_SHADOW_FOV: authored=%.3f used=%.3f", LIGHT)
        self.assertIn("gX_Matrix_Perspective(usedFov * gX_DEG2RAD", LIGHT)

    def test_owned_cubemap_fbo_has_a_color_attachment(self):
        self.assertIn("gx_cubemap_owned_color", CUBEMAP)
        self.assertEqual(CUBEMAP.count("gx_cubemap_owned_color("), 3)
        self.assertIn("gX_RHI_FBO_Create(dummy, 0, \"cubemap_render\")",
                      CUBEMAP)
        self.assertIn("gX_RHI_FBO_Create(ownDummy, 0, \"cubemap_faces\")",
                      CUBEMAP)
        self.assertIn("gX_RHI_Tex_Delete(ownDummy)", CUBEMAP)
        self.assertIn("gX_RHI_Tex_Delete(dummy)", CUBEMAP)

    def test_raymarch_face_uses_face_sized_ortho(self):
        self.assertIn("GX_T_RAYMARCH_CUBE_LEGACY", RAYMARCH)
        self.assertIn("gX_RHI_Matrix_Ortho(0.0, (gX_F64)size", RAYMARCH)
        self.assertIn("rm->shader.shader.locs.locRes, (gX_F32v2){size, size}",
                      RAYMARCH)
        self.assertIn("gX_Drawing_DrawScreenQuad(0, 0, size, size)", RAYMARCH)
        self.assertIn("RAYMARCH_CUBE_FACE", RAYMARCH)
        self.assertIn("RAYMARCH_CUBE_PROBE", RAYMARCH)

    def test_gate_is_registered(self):
        self.assertIn("[gate.cube-projection]", MANIFEST)
        self.assertIn("cube-projection-check", MAKEFILE)
        self.assertIn("CUBE_PROJECTION_CHECK", GATE)
        self.assertIn("GX_T_POINT_SHADOW_FOV_LEGACY", GATE)
        self.assertIn("GX_T_RAYMARCH_CUBE_LEGACY", GATE)


if __name__ == "__main__":
    unittest.main()
