#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C04 — pin hybrid SDF camera/source ownership and the analytic
#   ray mapping that makes a rounded low-res target match the host raster.
import math
from pathlib import Path
import re
import unittest

import numpy as np


ROOT = Path(__file__).resolve().parent.parent


def ray(fov, size, pos):
    half = math.radians(fov) * 0.5
    z = 0.5 * size[1] / math.tan(half)
    value = np.array([pos[0] - 0.5 * size[0],
                      pos[1] - 0.5 * size[1], -z])
    return value / np.linalg.norm(value)


def source_ray(fov, source, target, coord, jitter=(0.0, 0.0)):
    source_coord = (coord[0] * source[0] / target[0],
                    coord[1] * source[1] / target[1])
    jittered = (source_coord[0] - jitter[0] * source[0] * 0.5,
                source_coord[1] - jitter[1] * source[1] * 0.5)
    return ray(fov, source, jittered), ray(fov, source, jittered)


def target_ray(fov, target, coord, jitter=(0.0, 0.0)):
    return ray(fov, target,
               (coord[0] - jitter[0] * target[0] * 0.5,
                coord[1] - jitter[1] * target[1] * 0.5))


class HybridCameraContractTest(unittest.TestCase):
    def test_shader_uses_host_source_extent(self):
        shader = (ROOT / "resources/shader/raymarch_new.frag").read_text()
        self.assertIn("uniform vec2 hybridSourceRes = vec2(0.0);", shader)
        self.assertIn(
            "vec2 sourceRes = (hybridSourceRes.x > 0.0 && hybridSourceRes.y > 0.0)",
            shader)
        self.assertIn("? hybridSourceRes : res;", shader)
        self.assertIn("vec2 sourceCoord = screenCoord * sourceRes / res;", shader)
        self.assertIn(
            "vec2 rayCoord = sourceCoord - hybridJitter * sourceRes * 0.5;",
            shader)
        self.assertIn(
            "rayDir(pi*camFov/180.0,sourceRes,rayCoord)", shader)

    def test_hybrid_camera_selection_and_control(self):
        source = re.sub(
            r"\s+", " ", (ROOT / "src/renderer/raymarch.c").read_text())
        self.assertIn('"GX_T_RAYMARCH_HYBRID_LEGACY"', source)
        self.assertIn(
            "gX_Camera3D cam = !hybridMode ? (rm->state.useInternalCamera "
            "? rm->camera.camera.camera3D : camera.camera3D) : "
            "(legacyHybridCam ? camera.camera3D : camera.render3D);", source)
        self.assertIn(
            "if (hybridMode > 0 && temporalOn "
            "&& (!legacyHybridCam || hybridMode >= 2))", source)
        self.assertIn(
            "gX_F32v2 sourceRes = (hybridMode > 0 && !legacyHybridCam) "
            "? (gX_F32v2){(gX_F32)maindata.renderWidth, "
            "(gX_F32)maindata.renderHeight} : (gX_F32v2){0, 0};", source)

    def test_standalone_and_cubemap_reset_shared_extent(self):
        source = (ROOT / "src/renderer/raymarch.c").read_text()
        self.assertIn(
            'gX_RHI_GetUniformLocation(rm->shader.shader.shader.id,'
            '"hybridSourceRes"),(gX_F32v2){0}', source)
        self.assertIn(
            "rm_draw(rm,outputRT,(gX_Texture){0},0);", source)
        self.assertGreaterEqual(
            source.count("camera.render3D.projection != 0"), 3)
        self.assertNotIn("camera.camera3D.projection != 0", source)

    def test_ray_mapping_matches_host_footprint_center(self):
        source = (800, 450)
        target = (320, 240)
        coord = (317.5, 237.5)
        host, current = source_ray(50, source, target, coord)
        control = target_ray(50, target, coord)
        self.assertTrue(np.allclose(current, host, atol=1e-12))
        self.assertGreater(float(np.linalg.norm(control - host)), 1e-3)

    def test_equal_aspect_mapping_is_identity(self):
        #ai: a same-aspect low-res target scales both axes equally, so the
        #   source mapping must leave the normalized ray unchanged.
        source = (640, 480)
        target = (224, 168)
        coord = (159.5, 119.5)
        host, current = source_ray(50, source, target, coord)
        control = target_ray(50, target, coord)
        self.assertTrue(np.allclose(current, host, atol=1e-12))
        self.assertTrue(np.allclose(current, control, atol=1e-12))

    def test_jitter_uses_source_extent(self):
        source = (800, 450)
        target = (320, 240)
        coord = (100.5, 200.5)
        jitter = (0.0005, -0.0007)
        host, current = source_ray(50, source, target, coord, jitter)
        control = target_ray(50, target, coord, jitter)
        self.assertTrue(np.allclose(current, host, atol=1e-12))
        self.assertGreater(float(np.linalg.norm(control - host)), 1e-3)


if __name__ == "__main__":
    unittest.main()
