#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 — single-plane SSR defer must use the validated current plane
#   even when the optional aux view is off. The gate also pins sphere SSR
#   preservation, rejected-capture SSR retention, warm recovery and HDR.
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

import reflection_ssr_defer_check as check


ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "src/renderer/gfx/draw.c"
SSR = ROOT / "resources/shader/gfx_ssr.frag"
GATE = ROOT / "scripts/reflection_ssr_defer_check.py"
GATES = ROOT / "gates.toml"
MAKEFILE = ROOT / "Makefile"


class ReflectionSsrDeferContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draw = DRAW.read_text()
        cls.ssr = SSR.read_text()
        cls.gate = GATE.read_text()
        cls.gates = GATES.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_plane_tuple_is_uploaded_without_aux(self):
        for token in ("ownerPlaneD", "ownerPlaneN", "planarAuxValid",
                      "gfx->ssr.planeDistLoc", "gfx->ssr.planeNormalLoc",
                      "GX_T_SSR_AUX_PAIR_LEGACY"):
            self.assertIn(token, self.draw)
        self.assertIn("originOnPlane", self.ssr)
        self.assertIn("planarDeferPixel", self.ssr)

    def test_defer_requires_exact_owner_map_and_capture(self):
        self.assertIn("gfx->reflection.planarOwnerGate", self.draw)
        for token in ("exactOwnerMode", "ownerMapReady",
                      "hasPlanarOwner = ssrPlanarDefer",
                      "exactOwnerMode ? ownerMapReady : planarAuxValid",
                      "GX_T_PLANAR_FALLBACK_NOMAP"):
            self.assertIn(token, self.draw)
        for token in ("gX_PlanarOwnerCaptured", "planarCaptureMask",
                      "planarOwnerAtUvFull", "planarFlatOwnedAtUv",
                      "planarCurvedFallbackOwned",
                      "&& gX_PlanarOwnerCaptured(planarOwnerAtUv.x);",
                      "&& planarOwnerAtUvFull.z >= 0.75;",
                      "&& (planarFlatOwnedAtUv || planarCurvedFallbackOwned)",
                      "? (planarFlatOwnedAtUv || planarFallbackPixel) : originOnPlane);",
                      "bool fallbackOriginOwned = planarFlatOwnedAtUv",
                      "GX_SSR_ALPHA_PLANAR", "GX_SSR_ALPHA_OPT_OUT"):
            self.assertIn(token, self.ssr)
        self.assertIn("GX_T_PLANAR_OWNER", self.gate)

    def test_fail_hook_supports_a_single_frame(self):
        self.assertIn("GX_T_PLANAR_CAPTURE_FAIL", self.draw)
        self.assertIn("strchr((const char *)hook, '@')", self.draw)
        self.assertIn("strtoull((const char *)at + 1", self.draw)

    def test_nonfinite_payloads_and_derived_metrics_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for magic, reader in ((b"GXRTF32\0", check.read_rt),
                                  (b"GXHDR1\0\0", check.read_hdr)):
                clean = np.zeros((check.HEIGHT, check.WIDTH, 4),
                                 dtype="<f4")
                path = root / "clean.bin"
                path.write_bytes(
                    struct.pack("<8sIII", magic, check.WIDTH,
                                check.HEIGHT, 4) + clean.tobytes())
                pixels = reader(path)
                self.assertEqual(pixels.shape,
                                 (check.HEIGHT, check.WIDTH, 4))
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
            image = np.ones((check.HEIGHT, check.WIDTH, 4), dtype="<f4")
            image[check.HEIGHT // 2, check.WIDTH // 2, 2] = value
            with self.assertRaisesRegex(RuntimeError, "non-finite"):
                check.roi_mean(image, check.SPHERE_ROI)
        clean = np.zeros((check.HEIGHT, check.WIDTH, 4), dtype="<f4")
        dirty = clean.copy()
        dirty[0, 0, 0] = np.nan
        with self.assertRaisesRegex(RuntimeError, "payload changed"):
            check.require_exact_payload("float", clean, dirty)
        with self.assertRaisesRegex(RuntimeError, "shape"):
            check.require_exact_payload(
                "shape", clean, np.zeros((2, 2, 4), dtype="<f4"))
        with self.assertRaisesRegex(RuntimeError, "payload changed"):
            check.require_exact_payload("changed", clean, np.ones_like(clean))

    def test_gate_pins_aux_off_on_reject_and_recovery(self):
        for token in ("aux_off", "aux_on", "aux_off_fail", "aux_off_warm",
                      "SSR_OWNER", "WALL_BANDS", "SPHERE_ROI",
                      "MIN_FAIL_ALPHA", "hdr_ssr_off", "owner=1/1",
                      "proximity_fixture", "prox_on", "prox_off",
                      "prox_zero", "MIN_PROXIMITY_PIXELS",
                      "MIN_PROXIMITY_ALPHA", "GX_T_DEFER", "prox=",
                      "require_exact_payload", "FALLBACK_RE",
                      "fallback_trace", "prox_owner_paths",
                      "GX_T_PLANAR_OWNER_DUMP",
                      "curved_owner_fixture", "curved_on", "curved_off",
                      "curved_optout_on", "curved_optout_off",
                      "curved_owner_mask", "curved_optout=",
                      "curved_fallback_route", "curved_fallback_ssr",
                      "curved_fallback=", "curved_authored_fallback_route",
                      "curved_auth_commits", "curved_auth_trace",
                      "MIN_CURVED_COMMIT_PIXELS",
                      "MIN_CURVED_OWNER_PIXELS", "MIN_CURVED_SSR_PIXELS",
                      "curved=", "GX_T_PLANAR_SSR_FALLBACK_TRACE"):
            self.assertIn(token, self.gate)
        self.assertIn("[gate.reflection-ssr-defer]", self.gates)
        self.assertIn("reflection_ssr_defer_check.py", self.gates)
        self.assertIn('tier = ["diagnostic"]', self.gates)
        self.assertIn("reflection-ssr-defer-check", self.makefile)

    def test_readers_share_row_orientation_and_validate_extent(self):
        owner = np.zeros((check.HEIGHT, check.WIDTH, 4), dtype=np.uint8)
        owner[0, 0] = [2, 255, 255, 127]
        rt = np.zeros((check.HEIGHT, check.WIDTH, 4), dtype="<f4")
        rt[0, 0] = [0.25, 0.5, 0.75, 1.0]
        hdr = rt.copy()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            owner_path = root / "owner.bin"
            owner_path.write_bytes(
                b"PLANOW01"
                + struct.pack("<II", check.WIDTH, check.HEIGHT)
                + owner.tobytes())
            rt_path = root / "rt.bin"
            rt_path.write_bytes(
                struct.pack("<8sIII", b"GXRTF32\0", check.WIDTH,
                            check.HEIGHT, 4) + rt.tobytes())
            hdr_path = root / "hdr.bin"
            hdr_path.write_bytes(
                struct.pack("<8sIII", b"GXHDR1\0\0", check.WIDTH,
                            check.HEIGHT, 4) + hdr.tobytes())
            owner_px = check.read_owner(owner_path)
            rt_px = check.read_rt(rt_path)
            hdr_px = check.read_hdr(hdr_path)
            self.assertEqual(int(owner_px[0, 0, 0]), 2)
            self.assertEqual(float(rt_px[0, 0, 0]), 0.25)
            self.assertEqual(float(hdr_px[0, 0, 0]), 0.25)
            self.assertEqual(int((owner_px[..., 0] == 2).sum()), 1)
            self.assertEqual(int(owner_px[-1, -1, 0]), 0)
            self.assertEqual(float(rt_px[-1, -1, 0]), 0.0)
            self.assertEqual(float(hdr_px[-1, -1, 0]), 0.0)
            owner_path.write_bytes(owner_path.read_bytes()[:-1])
            with self.assertRaisesRegex(RuntimeError, "extent"):
                check.read_owner(owner_path)
        rgba = np.zeros((4, 4, 4), dtype=np.uint8)
        rgba[0, 0] = [2, 255, 255, 127]
        rgba[0, 1] = [2, 255, 255, 255]
        rgba[0, 2] = [2, 0, 255, 127]
        rgba[0, 3] = [1, 255, 255, 127]
        mask = check.curved_owner_mask(rgba)
        self.assertTrue(bool(mask[0, 0]))
        self.assertFalse(bool(mask[0, 1]))
        self.assertFalse(bool(mask[0, 2]))
        self.assertFalse(bool(mask[0, 3]))

    def test_proximity_fixture_and_trace_parser(self):
        document = check.proximity_fixture()
        slab = document["models"][-1]
        self.assertTrue(slab["path"].endswith("primitive/cube.glb"))
        self.assertFalse(slab["params"]["planarReflection"])
        self.assertTrue(slab["params"]["receiveSSR"])
        self.assertEqual(slab["params"]["pos"], [0.0, 1.5, 4.95])
        self.assertEqual(slab["params"]["scale"], [20.0, 20.0, 0.02])
        curved = check.curved_owner_fixture()
        sphere = curved["models"][1]["params"]
        self.assertTrue(sphere["planarReflection"])
        self.assertTrue(sphere["nonPlanarReflection"])
        self.assertTrue(sphere["receiveSSR"])
        self.assertEqual(sphere["pos"], [0.0, 0.5, 0.0])
        self.assertEqual(sphere["scale"], [3.0, 0.75, 3.0])
        self.assertEqual(sphere["reflectionNormal"], [0.0, 1.0, 0.0])
        self.assertEqual(sphere["reflectionPlaneHeight"], 0.92)
        optout = check.curved_owner_fixture(False)
        self.assertFalse(optout["models"][1]["params"]["receiveSSR"])
        line = (
            "SSR_OWNER: frame=30 planes=1 capture0=1 auxValid=1 owner=1 "
            "defer=1 state=1 gate=0 ownerMap=1 exactOwner=1\n")
        trace = check.owner_trace(line, "unit")
        self.assertEqual(trace["capture0"], 1)
        self.assertEqual(trace["owner"], 1)
        self.assertEqual(trace["defer"], 1)
        self.assertEqual(trace["ownerMap"], 1)
        self.assertEqual(trace["exactOwner"], 1)
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.owner_trace("no trace\n", "unit")
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            check.owner_trace(line + line, "unit")
        fb_line = (
            "PLANAR_SSR_FALLBACK: frame=30 enabled=1 map=1 f0=1 coverage=1 "
            "capture_mask=0x1 defer=1 planar=1 owner=1\n")
        fb = check.fallback_trace(fb_line, "unit")
        self.assertEqual(fb["mask"], 0x1)
        self.assertEqual(fb["enabled"], 1)
        self.assertEqual(fb["map"], 1)
        self.assertEqual(fb["f0"], 1)
        self.assertEqual(fb["coverage"], 1)
        self.assertEqual(fb["defer"], 1)
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            check.fallback_trace(fb_line + fb_line, "unit")
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.fallback_trace("", "unit")


if __name__ == "__main__":
    unittest.main()
