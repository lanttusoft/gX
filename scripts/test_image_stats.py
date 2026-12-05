#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: known-answer controls for the shared display-free image statistics.
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

import image_stats as stats


class ImageStatsTests(unittest.TestCase):
    def test_constant_distribution_spatial_and_fft(self):
        image = np.full((16, 16), 7.0)
        spec = stats.ImageSpec.display8()
        summary = stats.summarize(image, spec=spec)
        self.assertTrue(summary["available"])
        channel = summary["channel_stats"]["Y"]
        self.assertEqual(channel["mean"], 7.0)
        self.assertEqual(channel["std"], 0.0)
        self.assertEqual(channel["rms"], 7.0)
        self.assertEqual(channel["p50"], 7.0)
        self.assertEqual(channel["entropy_bits"], 0.0)
        self.assertEqual(channel["histogram"]["counts"][7], 256)
        detail = stats.spatial(
            image, spec=spec,
            fft_bands=[("low", 0.0, 0.1), ("high", 0.4, 0.5)])
        channel = detail["channel_stats"]["Y"]
        self.assertEqual(channel["gradient_energy_x"], 0.0)
        self.assertEqual(channel["gradient_energy_y"], 0.0)
        self.assertEqual(channel["laplacian_variance"], 0.0)
        self.assertEqual(channel["local_contrast"]["mean_std"], 0.0)
        self.assertEqual(channel["row_banding"], 0.0)
        self.assertEqual(channel["column_banding"], 0.0)
        self.assertEqual(channel["fft"]["total_non_dc_power"], 0.0)
        self.assertIsNone(channel["fft"]["bands"][0]["fraction"])

    def test_gradient_and_impulse(self):
        gradient = np.tile(np.arange(16, dtype=np.float64), (16, 1))
        detail = stats.spatial(gradient, spec=stats.ImageSpec.linear())
        channel = detail["channel_stats"]["Y"]
        self.assertAlmostEqual(channel["gradient_energy_x"], 1.0)
        self.assertEqual(channel["gradient_energy_y"], 0.0)
        self.assertEqual(channel["gradient_energy"], 0.5)
        self.assertEqual(channel["laplacian_variance"], 0.0)
        self.assertEqual(channel["row_banding"], 0.0)
        self.assertEqual(channel["column_banding"], 0.0)
        impulse = np.zeros((9, 9), dtype=np.float64)
        impulse[4, 4] = 1.0
        detail = stats.spatial(impulse, spec=stats.ImageSpec.linear())
        channel = detail["channel_stats"]["Y"]
        self.assertGreater(channel["gradient_energy"], 0.0)
        self.assertGreater(channel["laplacian_variance"], 0.0)

    def test_known_entropy_and_histogram_emd(self):
        half = np.zeros((8, 8), dtype=np.float64)
        half[:, 4:] = 255.0
        summary = stats.summarize(half, spec=stats.ImageSpec.display8())
        self.assertAlmostEqual(
            summary["channel_stats"]["Y"]["entropy_bits"], 1.0)
        actual = np.full((8, 8), 32.0)
        reference = np.full((8, 8), 96.0)
        report = stats.compare(
            actual, reference, spec=stats.ImageSpec.display8())
        channel = report["channel_stats"]["Y"]
        self.assertEqual(channel["mae"], 64.0)
        self.assertEqual(channel["rmse"], 64.0)
        self.assertEqual(channel["signed_mean"], -64.0)
        self.assertEqual(channel["histogram_emd"], 64.0)

    def test_shifted_impulse_difference_and_perceptual(self):
        actual = np.zeros((9, 9), dtype=np.float64)
        reference = np.zeros((9, 9), dtype=np.float64)
        actual[4, 5] = 255.0
        reference[4, 4] = 255.0
        report = stats.compare(
            actual, reference, spec=stats.ImageSpec.display8(),
            thresholds=(32.0,), perceptual=True)
        channel = report["channel_stats"]["Y"]
        self.assertEqual(channel["signed_mean"], 0.0)
        self.assertGreater(channel["rmse"], 0.0)
        self.assertGreater(channel["p99"], 0.0)
        self.assertEqual(channel["histogram_emd"], 0.0)
        self.assertEqual(report["threshold_pixels"]["32"]["count"], 2)
        perceptual = report["perceptual"]["channels"]["Y"]
        self.assertFalse(perceptual["psnr"]["exact"])
        self.assertGreater(perceptual["psnr"]["db"], 0.0)
        self.assertTrue(perceptual["ssim"]["available"])
        self.assertLess(perceptual["ssim"]["mean"], 1.0)

    def test_mask_nonfinite_and_empty(self):
        image = np.zeros((4, 4), dtype=np.float64)
        image[0, 0] = 255.0
        mask = np.ones((4, 4), dtype=bool)
        mask[0, 0] = False
        summary = stats.summarize(
            image, spec=stats.ImageSpec.display8(), mask=mask)
        self.assertEqual(summary["pixels"], 15)
        self.assertEqual(summary["channel_stats"]["Y"]["max"], 0.0)
        empty = stats.summarize(
            image, spec=stats.ImageSpec.display8(),
            mask=np.zeros((4, 4), dtype=bool))
        self.assertFalse(empty["available"])
        self.assertEqual(empty["reason"], "empty mask")
        broken = image.copy()
        broken[1, 1] = np.nan
        with self.assertRaisesRegex(ValueError, "non-finite"):
            stats.summarize(broken, spec=stats.ImageSpec.display8())

    def test_coverage_counts_and_rates(self):
        actual = np.array([[True, True], [False, False]])
        reference = np.array([[True, False], [True, False]])
        report = stats.coverage_stats(actual, reference)
        self.assertEqual(report["union"], 3)
        self.assertEqual(report["intersection"], 1)
        self.assertEqual(report["actual_only"], 1)
        self.assertEqual(report["reference_only"], 1)
        self.assertEqual(report["xor"], 2)
        self.assertAlmostEqual(report["xor_over_union"], 2.0 / 3.0)
        self.assertAlmostEqual(report["iou"], 1.0 / 3.0)
        empty = stats.coverage_stats(
            np.zeros((2, 2), dtype=bool),
            np.zeros((2, 2), dtype=bool))
        self.assertEqual(empty["union"], 0)
        self.assertIsNone(empty["xor_over_union"])
        self.assertIsNone(empty["iou"])

    def test_exact_repeat_and_undefined_temporal_correlation(self):
        image = np.tile(np.arange(16, dtype=np.float64), (16, 1))
        report = stats.compare(
            image, image, spec=stats.ImageSpec.display8(), perceptual=True)
        self.assertEqual(report["channel_stats"]["Y"]["mae"], 0.0)
        self.assertEqual(report["channel_stats"]["Y"]["histogram_emd"], 0.0)
        self.assertTrue(report["perceptual"]["channels"]["Y"]["psnr"]["exact"])
        self.assertEqual(
            report["perceptual"]["channels"]["Y"]["ssim"]["mean"], 1.0)
        constant = np.full((16, 16), 7.0)
        frames = np.stack([constant, constant], axis=0)
        temporal, maps = stats.temporal(
            frames, spec=stats.ImageSpec.display8(), flicker_cut=0.1,
            max_lag=1)
        channel = temporal["channel_stats"]["Y"]
        self.assertEqual(channel["pixel_variance_mean"], 0.0)
        self.assertEqual(channel["flicker_fraction"], 0.0)
        self.assertEqual(channel["autocorrelation"][0]["correlation"], None)
        self.assertEqual(maps["std"][0, 0, 0], 0.0)

    def test_temporal_alternating_and_outliers(self):
        frames = np.array([
            [[0.0, 1.0], [1.0, 0.0]],
            [[1.0, 0.0], [0.0, 1.0]],
        ])
        report, maps = stats.temporal(
            frames, spec=stats.ImageSpec.display8(), flicker_cut=0.4,
            outlier_cut=0.4, max_lag=1)
        channel = report["channel_stats"]["Y"]
        self.assertAlmostEqual(channel["pixel_variance_mean"], 0.25)
        self.assertAlmostEqual(channel["pixel_std_mean"], 0.5)
        self.assertEqual(channel["delta_abs_mean"], [1.0])
        self.assertEqual(channel["flicker_fraction"], 1.0)
        self.assertEqual(channel["outlier_sample_fraction"], 1.0)
        self.assertEqual(channel["outlier_pixel_fraction"], 1.0)
        self.assertAlmostEqual(
            channel["autocorrelation"][0]["correlation"], -1.0)
        self.assertTrue(np.allclose(maps["std"][:, :, 0], 0.5))

    def test_known_psnr(self):
        actual = np.zeros((8, 8), dtype=np.float64)
        reference = np.full((8, 8), 0.1)
        spec = stats.ImageSpec(
            domain="linear-rgb", histogram_bounds=(0.0, 1.0),
            data_range=1.0)
        report = stats.compare(
            actual, reference, spec=spec, perceptual=True)
        psnr = report["perceptual"]["channels"]["Y"]["psnr"]
        self.assertAlmostEqual(psnr["db"], 20.0)

    def test_fft_band_energy(self):
        gradient = np.tile(np.arange(16, dtype=np.float64), (16, 1))
        detail = stats.spatial(
            gradient, spec=stats.ImageSpec.linear(),
            fft_bands=[("low", 0.0, 0.1), ("high", 0.4, 0.5)])
        fft = detail["channel_stats"]["Y"]["fft"]
        self.assertGreater(fft["total_non_dc_power"], 0.0)
        self.assertGreater(fft["bands"][0]["fraction"], 0.0)
        self.assertLess(fft["bands"][1]["fraction"], 1.0e-4)

    def test_artifacts_are_strict_and_black_on_repeat(self):
        image = np.tile(np.arange(8, dtype=np.float64), (8, 1))
        spec = stats.ImageSpec.display8()
        report = stats.compare(image, image, spec=spec)
        masks = {"roi": np.ones((8, 8), dtype=bool)}
        maps = {"difference": np.zeros((8, 8), dtype=np.float64)}
        with tempfile.TemporaryDirectory(prefix="gx_image_stats_") as root:
            target = Path(root)
            stats.write_artifacts(
                target, report=report, actual=image, reference=image,
                spec=spec, masks=masks, maps=maps)
            parsed = json.loads(
                (target / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(parsed["schema"], stats.SCHEMA)
            with np.load(target / "arrays.npz") as arrays:
                self.assertEqual(arrays["actual"].shape, (8, 8))
                self.assertEqual(arrays["mask_roi"].shape, (8, 8))
                self.assertEqual(arrays["map_difference"].shape, (8, 8))
            for name in ("amp.png", "signed.png", "heatmap.png"):
                pixels = np.asarray(
                    Image.open(target / name).convert("L"))
                self.assertEqual(int(pixels.max()), 0, name)
            self.assertTrue((target / "actual.png").is_file())
            self.assertTrue((target / "reference.png").is_file())
            self.assertTrue((target / "mask_roi.png").is_file())


if __name__ == "__main__":
    unittest.main()
