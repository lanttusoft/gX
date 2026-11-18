#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: asset regression for the watertight teapot repair. The original export
#   was 19 disjoint Bezier patches; this pins one closed genus-1 surface with
#   the lid, handle and spout attached. Hard normals are allowed only at the
#   authored junctions (lid rim, handle/spout roots, spout lip, lid knob).
"""Check the repaired teapot topology, normals and UVs."""

from pathlib import Path
import unittest

import numpy as np

import gfx_scene_audit as scene_audit


ROOT = Path(__file__).resolve().parents[1]
TEAPOT = ROOT / "resources" / "model" / "teapot.glb"


def load_mesh():
    document, buffers = scene_audit._load_document(TEAPOT)
    primitive = document["meshes"][0]["primitives"][0]
    positions = scene_audit._accessor_values(
        document, buffers, primitive["attributes"]["POSITION"])
    normals = scene_audit._accessor_values(
        document, buffers, primitive["attributes"]["NORMAL"])
    uv = scene_audit._accessor_values(
        document, buffers, primitive["attributes"]["TEXCOORD_0"])
    indices = scene_audit._accessor_values(
        document, buffers, primitive["indices"])
    return (positions, normals, uv,
            np.asarray(indices, dtype=np.int64).reshape(-1, 3))


def welded_topology(positions, indices):
    """Weld split render vertices by position, then return surface invariants."""
    unique, inverse = np.unique(positions, axis=0, return_inverse=True)
    faces = inverse[indices]
    edges = np.concatenate((faces[:, (0, 1)], faces[:, (1, 2)],
                            faces[:, (2, 0)]), axis=0)
    edges.sort(axis=1)
    unique_edges, counts = np.unique(edges, axis=0, return_counts=True)
    parent = np.arange(len(unique))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for first, second in unique_edges:
        root_a, root_b = find(int(first)), find(int(second))
        if root_a != root_b:
            parent[root_b] = root_a
    components = len({int(find(index)) for index in range(len(unique))})
    euler = len(unique) - len(unique_edges) + len(faces)
    boundary = int((counts == 1).sum())
    nonmanifold = int((counts > 2).sum())
    return euler, boundary, nonmanifold, components


def in_junction(point):
    x, y, z = point
    radius = float(np.hypot(x, z))
    return (
        (y > 3.0 and radius < 0.55)                       # lid knob
        or (2.35 <= y <= 2.45 and 1.15 <= radius <= 1.5)  # lid rim
        or (x > 2.7 and y > 2.3)                          # spout lip
        or (1.55 <= x <= 2.15 and 0.5 <= y <= 1.6
            and abs(z) <= 0.6)                            # spout root
        or (x < -1.4)                                     # handle roots
    )


class TeapotNormalTests(unittest.TestCase):
    def test_surface_is_closed_genus_one(self):
        positions, _normals, _uv, indices = load_mesh()
        euler, boundary, nonmanifold, components = welded_topology(
            positions, indices)
        self.assertEqual(boundary, 0)
        self.assertEqual(nonmanifold, 0)
        self.assertEqual(components, 1)
        # A closed orientable genus-1 surface has euler 2 - 2g = 0.
        self.assertEqual(euler, 0)
        np.testing.assert_allclose(
            positions.min(axis=0), [-2.95, 0.0, -2.0], atol=1e-3)
        np.testing.assert_allclose(
            positions.max(axis=0), [3.434, 3.13, 2.0], atol=1e-3)

    def test_texcoords_cover_the_normal_map_path(self):
        positions, _normals, uv, _indices = load_mesh()
        self.assertIsNotNone(uv)
        self.assertEqual(uv.shape[0], len(positions))
        self.assertTrue(np.all(np.isfinite(uv)))
        self.assertGreaterEqual(float(uv.min()), 0.0)
        self.assertLessEqual(float(uv.max()), 1.0)
        relative = positions - positions.mean(axis=0)
        correlation = float(np.corrcoef(relative[:, 1], uv[:, 1])[0, 1])
        self.assertLess(correlation, -0.85, correlation)
        # The baked glTF-local frame is Y-up; the lid handle is the pole at
        # local x=z=0, so the top vertex maps to u=0.5, v=0.
        top = int(np.argmax(positions[:, 1]))
        np.testing.assert_allclose(positions[top, (0, 2)], [0.0, 0.0],
                                   atol=1e-5)
        self.assertAlmostEqual(float(uv[top, 0]), 0.5, places=4)
        self.assertAlmostEqual(float(uv[top, 1]), 0.0, places=4)

    def test_normals_are_unit_length(self):
        _positions, normals, _uv, _indices = load_mesh()
        lengths = np.linalg.norm(normals, axis=1)
        self.assertTrue(np.all(np.isfinite(lengths)))
        np.testing.assert_allclose(lengths, 1.0, atol=1e-4)

    def test_hard_normals_stay_at_authored_junctions(self):
        positions, normals, _uv, _indices = load_mesh()
        _unique, inverse, counts = np.unique(
            positions, axis=0, return_inverse=True, return_counts=True)
        for group_index in range(len(counts)):
            if counts[group_index] < 2:
                continue
            selection = np.where(inverse == group_index)[0]
            group = normals[selection]
            dot = np.clip(group @ group.T, -1.0, 1.0)
            spread = float(np.degrees(np.arccos(dot.min())))
            if spread > 45.0:
                self.assertLessEqual(spread, 150.0)
                self.assertTrue(in_junction(positions[selection[0]]))


if __name__ == "__main__":
    unittest.main()
