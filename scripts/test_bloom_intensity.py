#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: native audit-policy regression; licensed source, matching controls and unchanged strict cuts.
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import bloom_audit as bloom


ROOT = Path(__file__).resolve().parents[1]
SCENE = ROOT / "src/renderer/gfx/scene.c"


class BloomIntensityTests(unittest.TestCase):
    def images(self):
        control = np.full((100, 100, 3), 80.0, dtype=np.float32)
        images = {"control": control, "intensity_control": control}
        for key, count in [("intensity_0.75", 100), ("intensity_1.5", 200),
                           ("intensity_3", 400), ("intensity_glow", 800),
                           ("showcase_intensity_0.75", 100), ("showcase_intensity_1.5", 200),
                           ("showcase_intensity_3", 400), ("glow", 800)]:
            image = control.copy()
            image.reshape(-1, 3)[:count] += 12
            images[key] = image
        return images

    def evaluate(self, images):
        result = bloom.Audit()
        with patch.object(bloom.audit, "load_rgb", side_effect=lambda key: images[key]):
            bloom.check_intensity({key: key for key in images}, result)
        return result

    def test_source_and_controls(self):
        requests = bloom.requests_for({"intensity"})
        self.assertIn("control", requests)
        self.assertIn("glow", requests)
        for key in ["intensity_control", "intensity_0.75", "intensity_1.5", "intensity_3", "intensity_glow"]:
            scene, env = requests[key]
            self.assertEqual(scene, bloom.EMISSIVE)
            self.assertEqual(env["GX_DIAG_CUBE"], "1")
            self.assertEqual(env["GX_DIAG_COLOR"], "G")
            self.assertEqual(env["GX_T_EMISSIVEMAP"], "1")
            self.assertEqual(env["GX_T_BLOOMTHRESH"], "0.85")
        first = requests["intensity_control"][1]
        for key in ["intensity_0.75", "intensity_1.5", "intensity_3", "intensity_glow"]:
            self.assertEqual({k: v for k, v in first.items() if k != "GX_T_BLOOMINT"},
                             {k: v for k, v in requests[key][1].items() if k != "GX_T_BLOOMINT"})

    def test_emissive_source_avoids_the_magenta_sentinel(self):
        requests = bloom.requests_for({"emissive"})
        for key in ("emissive_control", "emissive_glow"):
            self.assertEqual(requests[key][1]["GX_DIAG_COLOR"], "G")
        scene = SCENE.read_text()
        start = scene.index('if (getenv("GX_T_EMISSIVEMAP"))')
        end = scene.index('if (getenv("GX_CUBEMAP_TEST"))', start)
        block = scene[start:end]
        self.assertIn('getenv("GX_DIAG_COLOR")', block)
        self.assertIn('(gX_Color){0, 255, 0, 255}', block)
        self.assertIn('emissiveFactor = 2.4f', block)
        self.assertIn('(gX_Color){255, 0, 255, 255}', block)

    def test_tonemap_requests_select_both_operators(self):
        requests = bloom.requests_for({"tonemap"})
        self.assertEqual(requests["tonemap_aces"][1]["GX_TONEMAP_OP"], "aces")
        self.assertEqual(requests["tonemap_agx"][1]["GX_TONEMAP_OP"], "agx")
        self.assertNotIn("GX_NO_AGX", requests["tonemap_aces"][1])
        source = (ROOT / "src/renderer/gfx/bloom.c").read_text()
        self.assertIn('getenv("GX_TONEMAP_OP")', source)
        self.assertIn('strcmp((const char *)hook, "aces")', source)
        self.assertIn('strcmp((const char *)hook, "agx")', source)
        self.assertNotIn("GX_NO_AGX", source)

    def test_valid_ramp(self):
        self.assertEqual(self.evaluate(self.images()).failures, [])

    def test_flat_ramp_rejected(self):
        images = self.images()
        for key in ["intensity_1.5", "intensity_3", "intensity_glow"]:
            images[key] = images["intensity_0.75"]
        self.assertIn("intensity.ramp-monotonic", self.evaluate(images).failures)

    def test_reversed_ramp_rejected(self):
        images = self.images()
        images["intensity_0.75"], images["intensity_3"] = images["intensity_3"], images["intensity_0.75"]
        self.assertIn("intensity.ramp-monotonic", self.evaluate(images).failures)

    def test_washout_rejected(self):
        images = self.images()
        images["intensity_glow"] = images["intensity_control"].copy()
        images["intensity_glow"].reshape(-1, 3)[:2600] = 200
        self.assertIn("intensity.ramp-bounded", self.evaluate(images).failures)

    def test_original_showcase_still_checked(self):
        images = self.images()
        images["showcase_intensity_1.5"] = images["showcase_intensity_0.75"]
        self.assertIn("intensity.showcase-brightens", self.evaluate(images).failures)

    def test_missing_source_rejected(self):
        images = self.images()
        del images["intensity_glow"]
        self.assertIn("intensity.ramp", self.evaluate(images).failures)

    def test_subcut_changes_still_rejected_by_spatial_ramp(self):
        images = self.images()
        for key, count in [("intensity_0.75", 100), ("intensity_1.5", 200), ("intensity_3", 400)]:
            images[key] = images["intensity_control"].copy()
            images[key].reshape(-1, 3)[:count] += 9
        self.assertIn("intensity.ramp-monotonic", self.evaluate(images).failures)


if __name__ == "__main__":
    unittest.main()
