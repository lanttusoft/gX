#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: primitive cylinder normal contract — smooth radial sides, flat axial caps,
#   circumferential side tangents and a hard split at the cap rim.

import tempfile
import unittest
from pathlib import Path

import numpy as np

import smooth_cylinder_normals as cylinder


ASSET = cylinder.DEFAULT_ASSET


def read_asset(path=ASSET):
    data, document, bin_offset, _ = cylinder.read_glb(path)
    primitive = document["meshes"][0]["primitives"][0]
    attributes = primitive["attributes"]
    positions, _, _ = cylinder.accessor(data, document, bin_offset,
                                       attributes["POSITION"])
    normals, _, _ = cylinder.accessor(data, document, bin_offset,
                                      attributes["NORMAL"])
    tangents, _, _ = cylinder.accessor(data, document, bin_offset,
                                       attributes["TANGENT"])
    indices, _, _ = cylinder.accessor(data, document, bin_offset,
                                      primitive["indices"])
    return data, document, bin_offset, positions, normals, tangents, indices


def flat_copy(source, destination):
    data, document, bin_offset, positions, normals, tangents, indices = read_asset(source)
    primitive = document["meshes"][0]["primitives"][0]
    face_indices = indices.reshape(-1, 3)
    for triangle in face_indices:
        a, b, c = positions[triangle].astype(np.float64)
        face = np.cross(b - a, c - a)
        length = np.linalg.norm(face)
        if length < 1.0e-9:
            continue
        face /= length
        if abs(face[1]) < 0.1:
            for index in triangle:
                normals[index] = face.astype(normals.dtype)
    Path(destination).write_bytes(bytes(data))
    return destination


class CylinderNormalTests(unittest.TestCase):
    def test_sides_are_smooth_and_caps_are_flat(self):
        _, _, _, positions, normals, tangents, indices = read_asset()
        side = np.abs(normals[:, 1]) <= 0.9
        cap = ~side
        self.assertGreater(int(side.sum()), 0)
        self.assertGreater(int(cap.sum()), 0)
        radial = np.stack((positions[side, 0], np.zeros(int(side.sum())),
                           positions[side, 2]), axis=1)
        radial /= np.linalg.norm(radial, axis=1, keepdims=True)
        self.assertLess(float(np.max(np.abs(normals[side] - radial))), 1.0e-4)
        self.assertLess(float(np.max(np.abs(normals[cap, 0:3:2]))), 1.0e-5)
        self.assertGreater(float(np.min(np.abs(normals[cap, 1]))), 0.9999)
        circular = np.stack((-radial[:, 2], np.zeros(int(side.sum())),
                             radial[:, 0]), axis=1)
        alignment = np.sum(tangents[side, 0:3] * circular, axis=1)
        self.assertGreater(float(np.min(alignment)), 0.9999)
        self.assertLess(float(np.max(np.abs(
            np.sum(tangents[side, 0:3] * normals[side], axis=1)))), 1.0e-4)
        # At least one side triangle interpolates different vertex normals.
        spans = []
        for triangle in indices.reshape(-1, 3):
            face = np.cross(positions[triangle[1]] - positions[triangle[0]],
                            positions[triangle[2]] - positions[triangle[0]])
            if abs(face[1]) / (np.linalg.norm(face) + 1.0e-9) < 0.1:
                spans.append(float(np.ptp(normals[triangle], axis=0).max()))
        self.assertGreater(max(spans), 0.1)
        # Cap and side vertices at the same rim position remain split.
        rim = {}
        for position, normal in zip(positions, normals):
            key = tuple(round(float(value), 4) for value in position)
            rim.setdefault(key, set()).add("cap" if abs(normal[1]) > 0.9
                                           else "side")
        self.assertTrue(any(values == {"cap", "side"} for values in rim.values()))

    def test_checked_in_asset_is_current(self):
        self.assertEqual(cylinder.main(["--asset", str(ASSET), "--quiet"]), 0)

    def test_flat_source_is_rejected_then_repaired(self):
        with tempfile.TemporaryDirectory() as temporary:
            flat = flat_copy(ASSET, Path(temporary) / "flat.glb")
            self.assertEqual(
                cylinder.main(["--asset", str(flat), "--quiet"]), 1)
            self.assertEqual(
                cylinder.main(["--asset", str(flat), "--write", "--quiet"]), 0)
            self.assertEqual(flat.read_bytes(), ASSET.read_bytes())


if __name__ == "__main__":
    unittest.main()
