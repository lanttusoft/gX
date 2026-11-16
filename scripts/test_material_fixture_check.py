#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: synthetic controls for the generated material-fixture gate.
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

import cellular_glass
import gen_material_fixtures as fixtures
import material_fixture_check as check


class MaterialFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(
            prefix="gx-material-test-", dir="/tmp/opencode")
        cls.root = Path(cls.temporary.name) / "fixtures"
        fixtures.generate(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def copy_fixtures(self, temporary):
        target = Path(temporary) / "fixtures"
        shutil.copytree(self.root, target)
        return target

    def test_generated_fixtures_validate(self):
        self.assertEqual(check.validate(self.root), 24)

    def test_generated_fixtures_are_byte_stable(self):
        check.check_regeneration(self.root)

    def test_missing_map_is_rejected(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-material-test-", dir="/tmp/opencode") as temporary:
            target = self.copy_fixtures(temporary)
            (target / "ramp_normal.png").unlink()
            with self.assertRaisesRegex(RuntimeError, "missing fixtures"):
                check.validate(target)

    def test_non_gray_height_is_rejected(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-material-test-", dir="/tmp/opencode") as temporary:
            target = self.copy_fixtures(temporary)
            path = target / "flat_height.png"
            data = np.asarray(Image.open(path)).copy()
            data[0, 0, 0] = 127
            Image.fromarray(data, "RGBA").save(path)
            with self.assertRaisesRegex(RuntimeError, "not grayscale"):
                check.validate(target)

    def test_flat_normal_drift_is_rejected(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-material-test-", dir="/tmp/opencode") as temporary:
            target = self.copy_fixtures(temporary)
            path = target / "flat_normal.png"
            data = np.asarray(Image.open(path)).copy()
            data[0, 0, 0] = 127
            Image.fromarray(data, "RGBA").save(path)
            with self.assertRaisesRegex(RuntimeError, "canonical"):
                check.validate(target)

    def test_repeated_normal_pixel_is_rejected(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-material-test-", dir="/tmp/opencode") as temporary:
            target = self.copy_fixtures(temporary)
            path = target / "water_wave_normal.png"
            data = np.asarray(Image.open(path)).copy()
            data[0, 0, 0] = int(data[0, 0, 0]) + 4
            Image.fromarray(data, "RGBA").save(path)
            with self.assertRaisesRegex(RuntimeError, "stored normal"):
                check.validate(target)

    def test_regeneration_detects_drift(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-material-test-", dir="/tmp/opencode") as temporary:
            target = self.copy_fixtures(temporary)
            path = target / "water_wave_normal.png"
            data = np.asarray(Image.open(path)).copy()
            data[0, 0, 0] = int(data[0, 0, 0]) + 1
            Image.fromarray(data, "RGBA").save(path)
            with self.assertRaisesRegex(RuntimeError, "fresh generator"):
                check.check_regeneration(target)

    def test_flat_histogram_is_rejected(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-material-test-", dir="/tmp/opencode") as temporary:
            target = self.copy_fixtures(temporary)
            path = target / "ramp_height.png"
            data = np.full((fixtures.SIZE, fixtures.SIZE, 4), 128,
                           dtype=np.uint8)
            data[..., 3] = 255
            Image.fromarray(data, "RGBA").save(path)
            with self.assertRaisesRegex(RuntimeError, "histogram is flat"):
                check.validate(target)

    def test_ramp_normal_points_positive_x(self):
        data = check.load_rgba(self.root / "ramp_normal.png")
        decoded = data[..., :3].astype(np.float64) / 127.5 - 1.0
        self.assertLess(float(np.median(decoded[1:-1, 1:-1, 0])), 0.0)

    def test_water_and_glass_are_bounded(self):
        for name in ("water_ripple", "water_wave",
                     "glass_smudge", "glass_imperfection"):
            height = check.load_rgba(self.root / f"{name}_height.png")[..., 0]
            normal = check.load_rgba(self.root / f"{name}_normal.png")
            check.check_family_bounds(name, height, normal)

    def test_foliage_cutout_has_holes(self):
        data = check.load_rgba(self.root / fixtures.CUTOUT)
        alpha = data[..., 3]
        self.assertTrue((alpha == 0).any())
        self.assertTrue((alpha == 255).any())
        self.assertGreater(float((alpha == 0).mean()), 0.05)
        check.check_foliage_cutout(self.root)

    def test_decorative_glass_pair_and_palette(self):
        check.check_pair(self.root, "decorative_glass",
                         cellular_glass.NORMAL_STRENGTH, cellular_glass.SIZE)
        check.check_decorative_glass_color(self.root)
        data = check.load_rgba(self.root / cellular_glass.COLOR,
                               cellular_glass.SIZE)
        self.assertFalse(
            np.array_equal(data[..., 0], data[..., 1])
            and np.array_equal(data[..., 0], data[..., 2]))

    def test_flat_decorative_glass_color_is_rejected(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-material-test-", dir="/tmp/opencode") as temporary:
            target = self.copy_fixtures(temporary)
            path = target / cellular_glass.COLOR
            data = np.asarray(Image.open(path)).copy()
            data[..., :3] = cellular_glass.PALETTE[0]
            Image.fromarray(data, "RGBA").save(path)
            with self.assertRaisesRegex(RuntimeError, "unique colours"):
                check.validate(target)

    def test_gray_decorative_glass_color_is_rejected(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-material-test-", dir="/tmp/opencode") as temporary:
            target = self.copy_fixtures(temporary)
            path = target / cellular_glass.COLOR
            data = np.asarray(Image.open(path)).copy()
            gray = data[..., 1].copy()
            data[..., 0] = gray
            data[..., 1] = gray
            data[..., 2] = gray
            Image.fromarray(data, "RGBA").save(path)
            with self.assertRaisesRegex(
                    RuntimeError, "unique colours|palette colours covered"):
                check.validate(target)

    def test_opaque_foliage_cutout_is_rejected(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-material-test-", dir="/tmp/opencode") as temporary:
            target = self.copy_fixtures(temporary)
            path = target / fixtures.CUTOUT
            data = np.asarray(Image.open(path)).copy()
            data[..., 3] = 255
            Image.fromarray(data, "RGBA").save(path)
            with self.assertRaisesRegex(RuntimeError, "holes"):
                check.validate(target)

    def test_gray_foliage_cutout_is_rejected(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-material-test-", dir="/tmp/opencode") as temporary:
            target = self.copy_fixtures(temporary)
            path = target / fixtures.CUTOUT
            data = np.asarray(Image.open(path)).copy()
            gray = data[..., 0].copy()
            data[..., 0] = gray
            data[..., 1] = gray
            data[..., 2] = gray
            Image.fromarray(data, "RGBA").save(path)
            with self.assertRaisesRegex(RuntimeError, "foliage green"):
                check.validate(target)


if __name__ == "__main__":
    unittest.main()
