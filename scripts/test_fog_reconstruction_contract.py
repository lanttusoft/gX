#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I135 world-from-depth reconstruction contract. The inverse view is
#   affine, so the reconstructed point must enter it with w=1; the main fog
#   generation must use the same TAA-jittered projection as the raster depth.

from pathlib import Path
import unittest

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
FOG_SHADER = ROOT / "resources/shader/gfx_fog_vol_gen.frag"
CONTACT_SHADER = ROOT / "resources/shader/gfx_contact.frag"
FOG_C = ROOT / "src/renderer/gfx/fog_volume.c"


def _normalize(vector):
    length = np.linalg.norm(vector)
    return vector / length


def _look_at(eye, target, up):
    forward = _normalize(target - eye)
    right = _normalize(np.cross(forward, up))
    true_up = np.cross(right, forward)
    matrix = np.eye(4)
    matrix[0, :3] = right
    matrix[0, 3] = -right @ eye
    matrix[1, :3] = true_up
    matrix[1, 3] = -true_up @ eye
    matrix[2, :3] = -forward
    matrix[2, 3] = forward @ eye
    return matrix


def _perspective(fovy, aspect, near, far):
    focal = 1.0 / np.tan(fovy * 0.5)
    matrix = np.zeros((4, 4))
    matrix[0, 0] = focal / aspect
    matrix[1, 1] = focal
    matrix[2, 2] = (far + near) / (near - far)
    matrix[2, 3] = (2.0 * far * near) / (near - far)
    matrix[3, 2] = -1.0
    return matrix


def _project(view, projection, point):
    clip = projection @ view @ np.append(point, 1.0)
    return clip[:3] / clip[3]


def _reconstruct(inv_view, inv_projection, ndc, keep_w):
    view_h = inv_projection @ np.append(ndc, 1.0)
    view = view_h.copy()
    view[:3] /= view_h[3]
    if keep_w:
        return (inv_view @ np.array([*view[:3], view_h[3]]))[:3]
    return (inv_view @ np.array([*view[:3], 1.0]))[:3]


class FogReconstructionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fog_shader = FOG_SHADER.read_text()
        cls.contact_shader = CONTACT_SHADER.read_text()
        cls.fog_c = FOG_C.read_text()

    def test_shaders_set_w_after_divide(self):
        for name, source in (("fog", self.fog_shader),
                             ("contact", self.contact_shader)):
            self.assertIn("viewPos.xyz /= viewPos.w;", source)
            self.assertIn("viewPos.w = 1.0;", source)
            divide = source.index("viewPos.xyz /= viewPos.w;")
            set_w = source.index("viewPos.w = 1.0;", divide)
            inverse = source.index("vec4 worldPos = invView * viewPos;", set_w)
            self.assertLess(divide, set_w, name)
            self.assertLess(set_w, inverse, name)

    def test_main_fog_uses_jittered_inverse_projection(self):
        start = self.fog_c.index("gX_I0 gX_RendererGFX_FogVolume_Draw")
        end = self.fog_c.index(
            "gX_I1 gX_RendererGFX_FogVolume_LutFresh", start)
        draw = self.fog_c[start:end]
        self.assertIn("gfx->taa.jitter", draw)
        self.assertIn("gX_Matrix projJ = gX_Matrix_Multiply(proj, jitterT);",
                      draw)
        self.assertIn("gX_Matrix invProj = gX_Matrix_Invert(projJ);", draw)

    def test_cpu_round_trip_proves_w_requirement(self):
        eye = np.array([6.4, 4.0, 8.2])
        target = np.array([0.0, 0.95, 0.0])
        up = np.array([0.0, 1.0, 0.0])
        projection = _perspective(45.0 * np.pi / 180.0, 1024.0 / 768.0,
                                  0.1, 100.0)
        points = (np.array([0.0, 0.5, 0.0]), np.array([2.0, 1.0, -3.0]))
        for shift in (np.zeros(3), np.array([10.0, 0.0, 0.0])):
            translated_eye = eye + shift
            view = _look_at(translated_eye, target + shift, up)
            inv_view = np.linalg.inv(view)
            inv_projection = np.linalg.inv(projection)
            for point in points:
                world = point + shift
                ndc = _project(view, projection, world)
                fixed = _reconstruct(inv_view, inv_projection, ndc, False)
                old = _reconstruct(inv_view, inv_projection, ndc, True)
                self.assertTrue(np.allclose(fixed, world, atol=1e-6),
                                (fixed, world))
                self.assertGreater(float(np.linalg.norm(old - world)), 0.05)


if __name__ == "__main__":
    unittest.main()
