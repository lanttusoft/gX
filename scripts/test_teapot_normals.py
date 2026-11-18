#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: asset regression for the Utah teapot seam repair. Duplicate positions must
#   share a normal except for at most one intentional hard edge; normals stay
#   unit length. This catches a future re-export reintroducing quadrant seams.
"""Check the smoothed teapot seam normals."""

from pathlib import Path
import unittest

import numpy as np

import gfx_scene_audit as scene_audit


ROOT = Path(__file__).resolve().parents[1]
TEAPOT = ROOT / "resources" / "model" / "teapot.glb"


def load_normals():
    document, buffers = scene_audit._load_document(TEAPOT)
    primitive = document["meshes"][0]["primitives"][0]
    positions = scene_audit._accessor_values(
        document, buffers, primitive["attributes"]["POSITION"])
    normals = scene_audit._accessor_values(
        document, buffers, primitive["attributes"]["NORMAL"])
    return positions, normals


class TeapotNormalTests(unittest.TestCase):
    def test_source_geometry_is_unchanged(self):
        positions, normals = load_normals()
        self.assertEqual(len(positions), 3644)
        self.assertEqual(len(normals), 3644)
        expected_min = np.asarray([-3.0, -2.0, -3.15])
        expected_max = np.asarray([3.434, 2.0, 0.0])
        np.testing.assert_allclose(positions.min(axis=0), expected_min,
                                   atol=1e-3)
        np.testing.assert_allclose(positions.max(axis=0), expected_max,
                                   atol=1e-3)
        lengths = np.linalg.norm(normals, axis=1)
        self.assertTrue(np.all(np.isfinite(lengths)))
        np.testing.assert_allclose(lengths, 1.0, atol=1e-4)

    def test_texcoords_exist_for_the_normal_map_path(self):
        document, buffers = scene_audit._load_document(TEAPOT)
        primitive = document["meshes"][0]["primitives"][0]
        self.assertIn("TEXCOORD_0", primitive["attributes"])
        uv = scene_audit._accessor_values(
            document, buffers, primitive["attributes"]["TEXCOORD_0"])
        self.assertIsNotNone(uv)
        self.assertEqual(uv.shape, (3644, 2))
        self.assertTrue(np.all(np.isfinite(uv)))
        self.assertGreaterEqual(float(uv.min()), 0.0)
        self.assertLessEqual(float(uv.max()), 1.0)
        #ai: the teapot node rotates local Z height into world Y; the UV pole
        #    axis must follow local Z so the normal map poles are vertical.
        positions = scene_audit._accessor_values(
            document, buffers, primitive["attributes"]["POSITION"])
        relative = positions - positions.mean(axis=0)
        correlation = float(np.corrcoef(relative[:, 2], uv[:, 1])[0, 1])
        self.assertGreater(abs(correlation), 0.85, correlation)
        #ai: the lid handle is at local (0,0); the spherical pole must sit
        #    there rather than at the spout-shifted bbox center.
        top = int(np.argmax(positions[:, 2]))
        np.testing.assert_allclose(positions[top, :2], [0.0, 0.0], atol=1e-5)
        self.assertAlmostEqual(float(uv[top, 0]), 0.5, places=4)
        self.assertAlmostEqual(float(uv[top, 1]), 0.0, places=4)

    def test_duplicate_positions_share_normals(self):
        positions, normals = load_normals()
        _unique, inverse, counts = np.unique(
            positions, axis=0, return_inverse=True, return_counts=True)
        hard_edges = 0
        for group_index in range(len(counts)):
            if counts[group_index] < 2:
                continue
            selection = np.where(inverse == group_index)[0]
            group = normals[selection]
            dot = np.clip(group @ group.T, -1.0, 1.0)
            spread = float(np.degrees(np.arccos(dot.min())))
            if spread > 1.0:
                # One genuine sharp junction remains at the spout/body region.
                hard_edges += 1
                self.assertGreater(spread, 45.0)
        self.assertLessEqual(hard_edges, 1)


if __name__ == "__main__":
    unittest.main()
