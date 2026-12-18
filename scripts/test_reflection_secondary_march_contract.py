#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 controls for the secondary SSR march: bounce cap, pre-SSR color
#   provenance and the off-screen marker negative control.
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

import reflection_secondary_march_check as check


ROOT = check.audit.ROOT


class ReflectionSecondaryMarchTests(unittest.TestCase):
    def test_shader_secondary_record_and_provenance(self):
        shader = (ROOT / "resources/shader/gfx_ssr.frag").read_text()
        for token in ("uniform int maxBounces", "secondMr", "secondSet",
                      "secondCol", "debugMode == 37", "debugMode == 38",
                      "textureLod(colorMap, mr.hitUV",
                      "reflect(curDir, hn)", "secondaryLegacy"):
            self.assertIn(token, shader)
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn("GX_T_SSR_SECONDARY_LEGACY", draw)
        self.assertNotIn("uniform sampler2D ssrMap", shader)

    def test_draw_binds_pre_ssr_color_and_bounce_cap(self):
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        self.assertIn(
            "gX_Shader_SetValue_TextureSlot(sha, gfx->ssr.colorMapLoc, "
            "gfx->bloom.hdrScene.wrapper.rt.texture", draw)
        self.assertIn("gfx->ssr.maxBouncesLoc", draw)
        self.assertIn('getenv("GX_SSR_BOUNCES")', draw)

    def test_gate_controls_and_thresholds(self):
        gate = (ROOT / "scripts/reflection_secondary_march_check.py").read_text()
        for token in ("GX_SSR_BOUNCES", "GX_T_SSRDEBUG", "GX_T_HDRDUMP",
                      "GX_HDRDUMP_RT", "bounce0", "bounce1",
                      "secondary_uv", "secondary_color", "pre_ssr",
                      "resolved_ssr", "marker_off", "MAX_PRE_MEDIAN",
                      "MIN_PRE_CLOSER", "legacy_hits",
                      "GX_T_SSR_SECONDARY_LEGACY"):
            self.assertIn(token, gate)
        self.assertIn("off-screen marker was reconstructed", gate)
        self.assertIn("secondary sample is not the pre-SSR color", gate)

    def test_nonfinite_readers_masks_and_metrics_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for magic, reader in ((b"GXRTF32\0", check.read_rt),
                                  (b"GXHDR1\0\0", check.read_hdr)):
                clean = np.zeros((check.HEIGHT, check.WIDTH, 4),
                                 dtype="<f4")
                clean[1, 1, :3] = 0.5
                path = root / "clean.bin"
                path.write_bytes(
                    struct.pack("<8sIII", magic, check.WIDTH,
                                check.HEIGHT, 4) + clean.tobytes())
                pixels = reader(path)
                self.assertTrue(np.isfinite(pixels).all())
                for index, value in enumerate((np.nan, np.inf, -np.inf)):
                    dirty = clean.copy()
                    dirty[check.HEIGHT - 1, check.WIDTH - 1, 3] = value
                    path = root / f"dirty_{index}.bin"
                    path.write_bytes(
                        struct.pack("<8sIII", magic, check.WIDTH,
                                    check.HEIGHT, 4) + dirty.tobytes())
                    with self.subTest(magic=magic, value=value):
                        with self.assertRaisesRegex(RuntimeError,
                                                    "non-finite"):
                            reader(path)
        for value in (np.nan, np.inf, -np.inf):
            pixels = np.zeros((check.HEIGHT, check.WIDTH, 4), dtype="<f4")
            pixels[0, 0, 0] = value
            with self.assertRaisesRegex(RuntimeError, "non-finite"):
                check.red_mask(pixels)
            with self.assertRaisesRegex(RuntimeError, "non-finite"):
                check.secondary_mask(pixels)
            with self.assertRaisesRegex(RuntimeError, "non-finite"):
                check.require_finite_metric(float(value), "metric")

    def test_fixture_marker_positions(self):
        visible = check.fixture(True)
        hidden = check.fixture(False)
        self.assertEqual(visible["models"][-1]["params"]["pos"][0], 1.2)
        self.assertEqual(hidden["models"][-1]["params"]["pos"][0], 20.0)
        self.assertTrue(visible["state"]["ENABLE_SSR"])
        self.assertFalse(visible["state"]["ENABLE_PLANAR_REFLECTIONS"])


if __name__ == "__main__":
    unittest.main()
