#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: synthetic controls for the transparency center-sample and color checks.
import tempfile
import unittest
from pathlib import Path

import numpy as np

import transparency_check as check


class TransparencyTests(unittest.TestCase):
    def test_capture_directory_ignores_previous_run_shots(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            stale = root / "transparency" / "front"
            stale.mkdir(parents=True)
            (stale / "gXss_stale.png").write_bytes(b"previous-run")
            run = root / "transparency" / "run_current"
            directory = check.capture_directory(run, "front")
            self.assertEqual(directory, run / "front")
            self.assertEqual(list(directory.iterdir()), [])

    def test_direct_invocation_uses_run_private_scratch(self):
        source = (Path(__file__).resolve().parent /
                  "transparency_check.py").read_text()
        self.assertIn('with audit.scratch_run("transparency", root=OUT) as run',
                      source)
        self.assertIn("capture(run, \"front\"", source)
        self.assertIn('directory = Path(run) / name', source)
        self.assertNotIn("directory = OUT / name", source)
        self.assertNotIn("gx-transparency-", source)

    def test_center_sample_averages_eight_by_eight(self):
        image = np.zeros((100, 100, 3), dtype=np.float32)
        image[46:54, 46:54] = 10.0
        value = check.center_rgb(image)
        self.assertAlmostEqual(float(value[0]), 10.0)

    def test_check_color_accepts_valid(self):
        check.check_color("ok", (80.0, 20.0, 0.0),
                          lambda r, g, b: r > 40 and g < 30 and b < 5)

    def test_check_color_rejects_invalid(self):
        with self.assertRaises(RuntimeError):
            check.check_color("bad", (80.0, 40.0, 0.0),
                              lambda r, g, b: r > 40 and g < 30 and b < 5)

    def test_sort_fixture_covers_mirror_and_rotation(self):
        red = check.sort_pane([0, 0, 1.0], [1.5, 1.5, 0.05], [255, 20, 20, 255])
        green = check.sort_pane([0, 0, 0.4], [-1.5, 1.5, 0.05],
                                [20, 255, 20, 255], [0.0, 45.0, 0.0])
        preset = check.sort_preset([1.8, 0.0, -6.0], [0.2, 0.0, 0.7], [red, green])
        self.assertEqual(len(preset["models"]), 2)
        self.assertTrue(all(model["params"]["doubleSided"] for model in preset["models"]))
        self.assertTrue(all(model["params"]["enableBlending"] for model in preset["models"]))
        self.assertLess(green["params"]["scale"][0], 0.0)
        self.assertNotEqual(green["params"]["rotation"], [0, 0, 0])

    def test_capacity_center_rejects_dropped_129th(self):
        alone = np.zeros((32, 32, 3), dtype=np.float32)
        alone[12:20, 12:20] = [0.1, 0.4, 1.0]
        expected, actual = check.check_capacity_images(
            "ok", alone, alone.copy())
        self.assertGreater(float(actual.max()), 0.5)
        self.assertEqual(expected.tolist(), actual.tolist())
        with self.assertRaises(RuntimeError):
            check.check_capacity_images(
                "dropped", alone, np.zeros_like(alone))

    #ai: GX-I251 — transparent sort workspace covers model heap capacity and
    #    the gate invokes the 129-model visible-color witness.
    def test_transparent_capacity_covers_model_heap(self):
        root = Path(__file__).resolve().parent.parent
        constants = (root / "src/renderer/gfx/constants.h").read_text()
        draw = (root / "src/renderer/gfx/draw.c").read_text()
        source = (root / "scripts/transparency_check.py").read_text()
        self.assertIn(
            "#define gX_GFX_MAX_TRANSPARENT        gX_GFX_MODELS_HEAP_MAX",
            constants)
        self.assertIn("transparentIndices[gX_GFX_MAX_TRANSPARENT]", draw)
        self.assertIn("transparentCount < gX_GFX_MAX_TRANSPARENT", draw)
        self.assertIn("for index in range(128)", source)
        self.assertIn('check_capacity_images(\n        "transparent 129th"',
                      source)
        self.assertIn("check_model_capacity(run)", source)

    def test_transparent_sort_uses_world_aabb_helper(self):
        draw = (Path(__file__).resolve().parent.parent /
                "src/renderer/gfx/draw.c").read_text()
        self.assertIn("gfx_transparent_nearest_distance2(&modelPtrs[mi], camPos)", draw)
        helper = draw[draw.index("gfx_transparent_nearest_distance2("):
                      draw.index("gX_RendererGFX_Draw_Transparent")]
        self.assertIn("gX_RendererGFX_Model_WorldMatrix(model)", helper)
        self.assertIn("corner < 8", helper)
        self.assertIn("mn[0] = fminf", helper)


if __name__ == "__main__":
    unittest.main()
