#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: GX-I200 — the water gate measures the mirrored object, not the SSR sky
#   route: a calm single-cube fixture with present/absent arms, a body/ROI
#   attenuation check, a cube-route trace and a behavior-level body-paste
#   negative.
#ai: GX-I364 — calm-water SSR miss/self-hit transparency HDR and map controls.

from pathlib import Path
import struct
import tempfile
import unittest

import numpy as np

import gfx_water_check


ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts/gfx_water_check.py"
SCENE = ROOT / "src/renderer/gfx/scene.c"
SHOWCASE = ROOT / "src/renderer/gfx/showcase.c"
SHADER = ROOT / "resources/shader/gfx_ssr.frag"
DRAW = ROOT / "src/renderer/gfx/draw.c"
MAKEFILE = ROOT / "Makefile"


class WaterReflectionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gate = GATE.read_text()
        cls.scene = SCENE.read_text()
        cls.showcase = SHOWCASE.read_text()
        cls.shader = SHADER.read_text()
        cls.draw = DRAW.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_gate_uses_object_presence_pair(self):
        for needle in ("GX_T_WATER_FIXTURE", '"2"',
                       "GX_T_MODEL_UNLOAD_FRAME", "object-reflection",
                       "OBJECT_ROI", "BODY_ROI", "evaluate_frames",
                       "WATER_SKY", "MODEL_UNLOAD", "WATER_FIXTURE",
                       "open-left", "open-right", "sky-top"):
            self.assertIn(needle, self.gate)
        self.assertNotIn('"GX_T_SSR": str(ssr)', self.gate)
        self.assertNotIn("def capture(ssr)", self.gate)

    def test_fixture_is_calm_single_cube(self):
        for needle in ("waterFixture == 2",
                       "gfx->water.calmWater = 1",
                       "gfx->water.waveCount = 0",
                       "gfx->water.proceduralNormalStrength = 0.0f",
                       "gfx->state.ENABLE_PROCEDURAL_SKY = 0",
                       "m->params.emissiveFactor = 2.0f",
                       "WATER_FIXTURE: models="):
            self.assertIn(needle, self.scene)
        self.assertIn("waterFixtureId == 2", self.showcase)
        self.assertIn("s_pitch = 0.0f", self.showcase)

    #ai: GX-I200 — a pasted body crop in the absent arm must fail the gate.
    def test_reflection_verdict_rejects_body_paste(self):
        height, width = 768, 1024
        absent = np.zeros((height, width, 3), dtype=np.float32)
        absent[..., 1] = 6.0
        absent[..., 2] = 11.0
        present = absent.copy()
        body = (slice(160, 340), slice(350, 660))
        roi = (slice(460, 640), slice(350, 660))
        present[body] = (220.0, 120.0, 60.0)
        present[roi] = (110.0, 50.0, 25.0)
        _, _, _, _, errors = gfx_water_check.evaluate_frames(present, absent)
        self.assertEqual(errors, [])
        bad = absent.copy()
        bad[roi] = present[body]
        _, _, _, _, errors = gfx_water_check.evaluate_frames(present, bad)
        self.assertTrue(any("bright reflection ROI" in item
                            for item in errors), errors)

    def test_last_route_uses_last_water_sky(self):
        log = ("WATER_SKY: frame=1 route=panorama\n"
               "WATER_SKY: frame=2 route=cube\n")
        self.assertEqual(gfx_water_check.last_route(log), "cube")
        self.assertIsNone(gfx_water_check.last_route("no trace"))

    def test_ssr_miss_gate_wiring(self):
        for needle in ("capture_ssr", "evaluate_ssr_miss", "read_ssr_map",
                       "read_hdr", "SSR_FRAME", "SSR_ALPHA_EPS",
                       "GX_T_SSR\": \"1\"", "GX_T_SSR_MAP_STATS",
                       "GX_T_SSR_MAP_DUMP", "GX_T_HDRDUMP",
                       "GX_HDRDUMP_FRAME", "GX_HDRDUMP_RT",
                       "GX_T_MODEL_UNLOAD_FRAME", "roi_mask",
                       "SSR_HIT_ROI", "SSR_CONTROL_ROIS",
                       "env.pop(ambient, None)", "capture_ssr_prop",
                       "evaluate_prop_hits", "SSR_PANELS",
                       "SSR_PROP_HITS_MIN", "SSR_SHORE_HITS_MIN",
                       "SSR_LOW_PROP_ROI", "SSR_SHORE_ROI",
                       "SSR_PROP_CONTROL_ROIS", "wave_empty",
                       "capture_ssr_prop", "displaced", "water_recipe.scene"):
            self.assertIn(needle, self.gate)

    def test_shader_water_misses_emit_transparent_black(self):
        miss = ("    if (isWater && firstMr.hitType != 1) {\n"
                "        finalColor = vec4(0.0);\n"
                "        return;\n"
                "    }\n")
        self.assertIn(miss, self.shader)
        self.assertLess(
            self.shader.index(miss),
            self.shader.index(
                "    if (fallbackCommitted) gl_FragDepth = 0.25;"))
        self.assertIn("water SSR owns geometry hits only", self.shader)

    def test_shader_rejects_water_surface_self_hits(self):
        guard = (
            "        if (b == 0 && isWater && mr.hitType == 1)\n"
            "        {\n"
            "            float hitRaw = textureLod(depthMap, mr.hitUV, "
            "0.0).r;\n"
            "            vec3 hitPoint = mr.hitPos;\n"
            "            if (hitRaw < 0.999)\n"
            "                hitPoint = worldFromDepth(mr.hitUV, hitRaw);\n"
            "            if (waterSurfaceOwns(hitPoint))\n"
            "                mr.hitType = 0;\n"
            "        }\n"
        )
        self.assertIn(guard, self.shader)
        self.assertLess(
            self.shader.index(guard),
            self.shader.index("        if (!firstSet) { firstMr = mr;"))
        for needle in ("vec2 waterHorizontalOffset(vec2 baseXz)",
                       "float waterDisplacedHeight(vec2 baseXz)",
                       "bool waterSurfaceOwns(vec3 point)",
                       "int waveLimit = min(waterWaveCount, 3);",
                       "dot(residual, residual) > 0.0025",
                       "float tolerance = 0.05 + 0.004 * length(point - "
                       "cameraPos);",
                       "abs(point.y - surfaceY) > tolerance"):
            self.assertIn(needle, self.shader)
        upload = self.draw[
            self.draw.index("if (gfx->ssr.waterWaveCountLoc >= 0)"):
            self.draw.index("if (gfx->ssr.waterTimeLoc >= 0)")]
        self.assertIn("GX_WATER_MAX_WAVES", upload)
        self.assertNotIn("waveCount > 3", upload)

    def test_evaluate_empty_ssr_rejects_miss_alpha_and_hdr(self):
        pixels = np.zeros((4, 4, 4), dtype=np.float32)
        hdr = np.full((4, 4, 4), 0.25, dtype=np.float32)
        metrics, errors = gfx_water_check.evaluate_empty_ssr(
            pixels, hdr, hdr.copy())
        self.assertEqual(errors, [])
        self.assertEqual(metrics["alpha_max"], 0.0)
        pixels[1, 2] = (0.0, 0.0, 0.0, 0.3)
        darker = hdr.copy()
        darker[1, 2, :3] = 0.1
        _, errors = gfx_water_check.evaluate_empty_ssr(
            pixels, hdr, darker)
        self.assertTrue(any("retains alpha" in item for item in errors))
        self.assertTrue(any("changed resolved HDR" in item for item in errors))
        pixels[1, 2] = (-0.05, 0.0, 0.0, 0.0)
        _, errors = gfx_water_check.evaluate_empty_ssr(
            pixels, hdr, hdr.copy())
        self.assertTrue(any("retains radiance" in item for item in errors))
        pixels[1, 2] = (0.0, 0.0, 0.0, -0.2)
        _, errors = gfx_water_check.evaluate_empty_ssr(
            pixels, hdr, hdr.copy())
        self.assertTrue(any("retains alpha" in item for item in errors))
        with self.assertRaisesRegex(RuntimeError, "shape mismatch"):
            gfx_water_check.evaluate_empty_ssr(pixels, hdr, hdr[:2])
        with self.assertRaisesRegex(RuntimeError, "shape mismatch"):
            gfx_water_check.evaluate_empty_ssr(
                np.zeros((5, 4, 4), dtype=np.float32), hdr, hdr.copy())
        pixels[1, 2] = (np.nan, 0.0, 0.0, 0.0)
        with self.assertRaisesRegex(RuntimeError, "non-finite SSR map"):
            gfx_water_check.evaluate_empty_ssr(pixels, hdr, hdr.copy())

    def test_evaluate_hit_ssr_requires_positive_hit_and_clean_misses(self):
        size = 80
        pixels = np.zeros((size, size, 4), dtype=np.float32)
        pre = np.zeros((size, size, 4), dtype=np.float32)
        hit = np.zeros((size, size), dtype=bool)
        hit[4:76, 4:76] = True
        pixels[hit, 0] = 0.5
        pixels[hit, 3] = 0.5
        post = pre.copy()
        post[hit, :3] = 1.0
        roi = ((4, 76), (4, 76))
        controls = {"corner": ((0, 4), (0, 4))}
        metrics, errors = gfx_water_check.evaluate_hit_ssr(
            pixels, pre, post, roi, controls)
        self.assertEqual(errors, [])
        self.assertEqual(metrics["hit_pixels"], 5184)
        self.assertEqual(metrics["hit_rgb_max"], 0.5)
        self.assertEqual(metrics["hit_hdr_changed"], 5184)
        bad_alpha = pixels.copy()
        bad_alpha[0, 0, 3] = -0.2
        _, errors = gfx_water_check.evaluate_hit_ssr(
            bad_alpha, pre, post, roi, controls)
        self.assertTrue(any("non-hit pixels retain alpha" in item
                            for item in errors))
        bad_rgb = pixels.copy()
        bad_rgb[0, 0, :3] = 0.5
        _, errors = gfx_water_check.evaluate_hit_ssr(
            bad_rgb, pre, post, roi, controls)
        self.assertTrue(any("non-hit pixels retain radiance" in item
                            for item in errors))
        bad_hdr = post.copy()
        bad_hdr[0, 0, :3] = 0.5
        _, errors = gfx_water_check.evaluate_hit_ssr(
            pixels, pre, bad_hdr, roi, controls)
        self.assertTrue(any("SSR miss changed resolved HDR" in item
                            for item in errors))
        _, errors = gfx_water_check.evaluate_hit_ssr(
            np.zeros((size, size, 4), dtype=np.float32), pre, pre,
            roi, controls)
        self.assertTrue(any("witness too small" in item for item in errors))
        _, errors = gfx_water_check.evaluate_hit_ssr(
            pixels, pre, pre, roi, controls)
        self.assertTrue(any("too few hit changes" in item for item in errors))
        dim = pixels.copy()
        dim[hit, 0] = 0.01
        _, errors = gfx_water_check.evaluate_hit_ssr(
            dim, pre, post, roi, controls)
        self.assertTrue(any("radiance too small" in item for item in errors))
        tiny = pre.copy()
        tiny[hit, :3] = 0.0001
        _, errors = gfx_water_check.evaluate_hit_ssr(
            pixels, pre, tiny, roi, controls)
        self.assertTrue(any("hit delta too small" in item for item in errors))
        _, errors = gfx_water_check.evaluate_hit_ssr(
            pixels, pre, post, ((0, 20), (0, 20)), controls)
        self.assertTrue(any("outside object ROI" in item for item in errors))
        _, errors = gfx_water_check.evaluate_hit_ssr(
            pixels, pre, post, ((4, 36), (4, 76)), controls)
        self.assertTrue(any("outside object ROI" in item for item in errors))
        full = np.zeros((size, size, 4), dtype=np.float32)
        full[..., 0] = 0.5
        full[..., 3] = 0.5
        full_post = pre.copy()
        full_post[..., :3] = 1.0
        _, errors = gfx_water_check.evaluate_hit_ssr(
            full, pre, full_post, roi, controls)
        self.assertTrue(any("clean control corner" in item
                            for item in errors))
        big = np.zeros((160, 160, 4), dtype=np.float32)
        big[..., 0] = 0.5
        big[..., 3] = 0.5
        big_pre = np.zeros((160, 160, 4), dtype=np.float32)
        big_post = big_pre.copy()
        big_post[..., :3] = 1.0
        _, errors = gfx_water_check.evaluate_hit_ssr(
            big, big_pre, big_post, ((20, 100), (20, 100)))
        self.assertTrue(any("ROI fraction too small" in item
                            for item in errors))
        disjoint = np.zeros((160, 160, 4), dtype=np.float32)
        disjoint[:50, :100, 0] = 0.5
        disjoint[:50, :100, 3] = 0.5
        disjoint[100:150, :10, 0] = 0.5
        disjoint[100:150, :10, 3] = 0.5
        disjoint_post = big_pre.copy()
        disjoint_post[100:150, :10, :3] = 1.0
        _, errors = gfx_water_check.evaluate_hit_ssr(
            disjoint, big_pre, disjoint_post, ((0, 50), (0, 100)))
        self.assertTrue(any("HDR hit changes outside object ROI" in item
                            for item in errors))
        zero_map = np.zeros((4, 4, 4), dtype=np.float32)
        small = np.zeros((4, 4, 4), dtype=np.float32)
        _, errors = gfx_water_check.evaluate_ssr_miss(
            zero_map, small, small.copy(), zero_map, small, small.copy())
        self.assertTrue(any("witness too small" in item for item in errors))

    def test_evaluate_prop_hits_witnesses_low_and_shore_objects(self):
        size = 160
        empty = np.zeros((size, size, 4), dtype=np.float32)
        hit_value = (0.5, 0.5, 0.5, 0.5)
        low = empty.copy()
        low[10:22, 10:60] = hit_value
        shore = empty.copy()
        shore[0:65, 80:160] = hit_value
        low_roi = ((10, 30), (10, 60))
        shore_roi = ((0, 80), (80, 160))
        controls = {"void": ((150, 160), (0, 20))}
        metrics, errors = gfx_water_check.evaluate_prop_hits(
            empty, low, shore, low_roi, shore_roi, controls,
            wave_pixels=empty)
        self.assertEqual(errors, [])
        self.assertEqual(metrics["wave_empty"], 0)
        self.assertEqual(metrics["empty"], 0)
        self.assertEqual(metrics["low"], 600)
        self.assertEqual(metrics["shore"], 5200)
        bad_empty = low.copy()
        _, errors = gfx_water_check.evaluate_prop_hits(
            bad_empty, low, shore, low_roi, shore_roi, controls)
        self.assertTrue(any("false hits" in item for item in errors))
        _, errors = gfx_water_check.evaluate_prop_hits(
            empty, empty, shore, low_roi, shore_roi, controls)
        self.assertTrue(any("low-profile prop" in item for item in errors))
        _, errors = gfx_water_check.evaluate_prop_hits(
            empty, low, low, low_roi, shore_roi, controls)
        self.assertTrue(any("shoreline" in item for item in errors))
        full = empty.copy()
        full[..., :] = hit_value
        _, errors = gfx_water_check.evaluate_prop_hits(
            empty, full, full, low_roi, shore_roi, controls)
        self.assertTrue(any("clean control void" in item
                            for item in errors))
        _, errors = gfx_water_check.evaluate_prop_hits(
            empty, low, shore, low_roi, shore_roi, controls,
            wave_pixels=low)
        self.assertTrue(any("empty displaced water" in item
                            for item in errors))

    def test_ssr_and_hdr_readers_validate_and_flip_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            map_path = root / "map.bin"
            map_pixels = np.arange(2 * 3 * 4, dtype="<f4").reshape(2, 3, 4)
            map_path.write_bytes(
                b"SSRMAP01" + struct.pack("<II", 3, 2)
                + map_pixels.tobytes())
            loaded = gfx_water_check.read_ssr_map(map_path)
            self.assertTrue(np.array_equal(loaded, map_pixels[::-1]))
            map_path.write_bytes(b"BADMAGIC" + map_path.read_bytes()[8:])
            with self.assertRaisesRegex(RuntimeError, "header"):
                gfx_water_check.read_ssr_map(map_path)
            map_path.write_bytes(
                b"SSRMAP01" + struct.pack("<II", 3, 2)
                + np.full((2, 3, 4), np.nan, dtype="<f4").tobytes())
            with self.assertRaisesRegex(RuntimeError, "non-finite"):
                gfx_water_check.read_ssr_map(map_path)
            map_path.write_bytes(
                b"SSRMAP01" + struct.pack("<II", 3, 2) + b"\x00" * 8)
            with self.assertRaisesRegex(RuntimeError, "size"):
                gfx_water_check.read_ssr_map(map_path)
            hdr_path = root / "hdr.bin"
            hdr_pixels = np.arange(2 * 3 * 4, dtype="<f4").reshape(2, 3, 4)
            hdr_path.write_bytes(
                b"GXHDR1\x00\x00" + struct.pack("<III", 3, 2, 4)
                + hdr_pixels.tobytes())
            loaded = gfx_water_check.read_hdr(hdr_path)
            self.assertTrue(np.array_equal(loaded, hdr_pixels[::-1]))
            hdr_path.write_bytes(
                b"GXHDR1\x00\x00" + struct.pack("<III", 3, 2, 3)
                + hdr_pixels.tobytes())
            with self.assertRaisesRegex(RuntimeError, "extent"):
                gfx_water_check.read_hdr(hdr_path)
            hdr_path.write_bytes(
                b"BADHDR1\x00\x00" + struct.pack("<III", 3, 2, 4)
                + hdr_pixels.tobytes())
            with self.assertRaisesRegex(RuntimeError, "header"):
                gfx_water_check.read_hdr(hdr_path)
            hdr_path.write_bytes(
                b"GXHDR1\x00\x00" + struct.pack("<III", 3, 2, 4)
                + np.full((2, 3, 4), np.inf, dtype="<f4").tobytes())
            with self.assertRaisesRegex(RuntimeError, "non-finite"):
                gfx_water_check.read_hdr(hdr_path)
            hdr_path.write_bytes(
                b"GXHDR1\x00\x00" + struct.pack("<III", 3, 2, 4) + b"\x00")
            with self.assertRaisesRegex(RuntimeError, "size"):
                gfx_water_check.read_hdr(hdr_path)

    def test_gate_is_registered(self):
        self.assertIn("test_gfx_water_reflection_contract.py", self.makefile)
        self.assertIn("scripts/gfx_water_check.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
