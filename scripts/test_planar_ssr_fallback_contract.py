#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I173 phase 3 — source contract for the opt-in terminal
#   planar-to-planar screen-space fallback.
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

import planar_ssr_fallback_check as check


ROOT = Path(__file__).resolve().parents[1]
LOAD = ROOT / "src/renderer/gfx/load.c"
DRAW = ROOT / "src/renderer/gfx/draw.c"
SSR = ROOT / "src/renderer/gfx/ssr.h"
REFLECTION = ROOT / "src/renderer/gfx/reflection.h"
SHADER = ROOT / "resources/shader/gfx_ssr.frag"
STANDARD = ROOT / "resources/shader/standard.frag"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
GATE = ROOT / "scripts/planar_ssr_fallback_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class PlanarSsrFallbackContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.load = LOAD.read_text()
        cls.draw = DRAW.read_text()
        cls.ssr = SSR.read_text()
        cls.reflection = REFLECTION.read_text()
        cls.shader = SHADER.read_text()
        cls.standard = STANDARD.read_text()
        cls.pipeline = PIPELINE.read_text()

    def test_opt_in_and_owner_enable(self):
        self.assertIn("GX_T_PLANAR_SSR_FALLBACK", self.load)
        self.assertIn("planarSsrFallback", self.reflection)
        self.assertIn("planarSsrFallback > 0) divisor = 1",
            (ROOT / "src/renderer/gfx/update.c").read_text())
        self.assertIn("GX_T_PLANAR_FALLBACK_NOMAP", self.draw)
        self.assertIn("GX_T_PLANAR_FALLBACK_MASK", self.draw)
        self.assertIn("GX_T_PLANAR_FALLBACK_COVERAGE_PLANE", self.draw)
        self.assertIn("fallbackEffective", self.draw)
        self.assertIn("materialF0Enabled", self.draw)
        self.assertIn("planarCaptureMask", self.ssr)
        self.assertIn("planarSsrFallbackLoc", self.ssr)
        self.assertIn("planarCaptureVPLoc", self.ssr)
        self.assertIn("planarCoverageLoc[6]", self.ssr)
        self.assertIn("GX_T_PLANAR_FALLBACK_NOCOVERAGE", self.load)
        self.assertIn("planarCoverageFrame", self.reflection)
        self.assertIn("PLANAR_COVERAGE_BASE 14",
            (ROOT / "src/renderer/gfx/constants.h").read_text())
        self.assertIn("planarCoverageFrame[plane]",
                      (ROOT / "src/renderer/gfx/draw.c").read_text())

    def test_shader_route(self):
        self.assertIn("uniform int   planarSsrFallback = 0;", self.shader)
        self.assertIn("uniform int   planarCaptureMask = 0;", self.shader)
        self.assertIn("gX_PlanarOwnerIdConfAt", self.shader)
        #ai: GX-I202 — owner ids are exact texel samples; a bilinear adjacent
        #    id cannot enter the fallback compare.
        self.assertIn("gX_PlanarOwnerSample", self.shader)
        self.assertIn("texelFetch(planarOwnerMap", self.shader)
        self.assertNotIn("textureLod(planarOwnerMap", self.shader)
        self.assertIn("uniform mat4  planarCaptureVP[6];", self.shader)
        self.assertIn("gX_PlanarCoverageDepthAt", self.shader)
        self.assertIn("coverageProof", self.shader)
        self.assertIn("abs(covD - hitD) <= 0.0005", self.shader)
        self.assertIn("fallbackFrontFacing", self.shader)
        self.assertIn("hitNormalAt(firstMr.hitUV)", self.shader)
        self.assertIn("hitId != originId || planarSsrFallback == 2",
            self.shader)
        self.assertIn("(planarCaptureMask & (1 << originBit)) != 0",
            self.shader)
        self.assertIn("(planarCaptureMask & (1 << hitBit)) != 0",
            self.shader)
        self.assertIn("fallbackCommitted", self.shader)
        self.assertIn("coverage = fallbackCommitted ? fallbackWeight : opacity",
            self.shader)
        self.assertIn("planarFallbackPixel", self.shader)
        self.assertIn("ssrPlanarDefer == 1 && hasPlanarOwner == 1",
            self.shader)
        self.assertIn("gX_PlanarOwnerCaptured", self.shader)
        self.assertIn("planarCaptureMask & (1 << bit)", self.shader)
        self.assertIn("GX_SSR_ALPHA_PLANAR - 0.5", self.shader)
        self.assertIn("GX_SSR_ALPHA_PLANAR + 0.5", self.shader)
        self.assertNotIn("packedRoughness > 1.5", self.shader)
        for token in ("&& gX_PlanarOwnerCaptured(planarOwnerAtUv.x);",
                      "planarOwnerAtUvFull",
                      "&& planarOwnerAtUvFull.z >= 0.75;",
                      "planarCurvedFallbackOwned",
                      "&& (planarFlatOwnedAtUv || planarCurvedFallbackOwned)",
                      "? (planarFlatOwnedAtUv || planarFallbackPixel) : originOnPlane);",
                      "bool fallbackOriginOwned = planarFlatOwnedAtUv"):
            self.assertIn(token, self.shader)
        self.assertIn("const float GX_SSR_ALPHA_OPT_OUT = 2.0;", self.shader)
        self.assertIn("const float GX_SSR_ALPHA_PLANAR = 3.0;", self.shader)
        self.assertIn("GX_SSR_ALPHA_OPT_OUT = 2.0", self.standard)
        self.assertIn("GX_SSR_ALPHA_PLANAR = 3.0", self.standard)
        self.assertGreaterEqual(
            self.standard.count("if (planarReflection == 1 && receiveSSR == 0)"), 2)
        self.assertGreaterEqual(
            self.standard.count("ssrOutputAlpha = GX_SSR_ALPHA_PLANAR;"), 2)
        self.assertIn(
            "float ssrOutputAlpha = (receiveSSR == 1) ? 0.5 : GX_SSR_ALPHA_OPT_OUT;",
            self.standard)
        self.assertIn("float ssrOutputAlpha = (lightingModel == 0)", self.standard)
        #ai: GX-I364 — owner/defer authority is decoupled from plane-0 aux.
        for token in ("exactOwnerMode", "ownerMapReady",
                      "hasPlanarOwner = ssrPlanarDefer",
                      "exactOwnerMode ? ownerMapReady : planarAuxValid"):
            self.assertIn(token, self.draw)

    def test_same_plane_predicate(self):
        #ai: GX-I202 — the exact-owner fixture has no same-plane terminal hit,
        #    so the mode-2 image mutation is a no-op there. Pin the predicate
        #    itself and the gate's exact-owner expectation.
        def allowed(mode, origin, hit):
            return hit != origin or mode == 2
        self.assertFalse(allowed(1, 1, 1))
        self.assertTrue(allowed(1, 1, 2))
        self.assertTrue(allowed(2, 1, 1))
        self.assertTrue(allowed(2, 1, 2))
        self.assertIn(
            "hitId != originId || planarSsrFallback == 2", self.shader)
        gate = GATE.read_text()
        self.assertIn("same_delta[\"pixels\"] != 0", gate)
        self.assertIn("same-plane mutation changed an exact-owner scene", gate)
        self.assertIn("same_plane=", gate)

    def test_composite_and_controls(self):
        self.assertIn("GX_HDRDUMP_RT", self.pipeline)
        self.assertIn('"ssr"', self.pipeline)
        gate = GATE.read_text()
        for control in ("GX_T_PLANAR_FALLBACK_MASK",
                        "GX_T_PLANAR_FALLBACK_NOMAP",
                        "GX_T_PLANAR_FALLBACK_NOCOVERAGE",
                        "GX_T_PLANAR_FALLBACK_COVERAGE_PLANE",
                        "GX_T_SSRDEBUG", "GX_T_SSR_MAP_DUMP",
                        "GX_T_PLANAR_CAPTURE_FAIL", "GX_T_DEFER",
                        "GX_T_REFLECTION_SOURCE_MAP", "GX_T_MOTIONBLUR",
                        "GX_T_VELOCITY_SKIP_FROM", "GX_RT_VIEW",
                        "GX_T_VELOCITY_ADMIT_TRACE", "GX_T_SSR_MAP_STATS"):
            self.assertIn(control, gate)
        for arm in ("plane0_reject", "plane1_reject_ssr", "glass",
                    "glass_mask", "glass_restore", "base_vo_id8",
                    "veloff", "glass_vo_route",
                    "velocity_trace(route_log, \"route\", 0)",
                    "velocity_trace(base_src_log, \"base_src\", 1)",
                    "velocity_trace(glass_route_log, \"glass_route\", 1)",
                    "velocity_trace(glass_src_log, \"glass_src\", 1)",
                    "velocity_trace(glass_vo_route_log, \"glass_vo_route\", 0)",
                    "velocity_trace(glass_vo_log, \"glass_vo\", 0)",
                    "velocity_trace(glass_vo_off_log, \"glass_vo_off\", 0)",
                    "velocity_trace(base_vo_log, \"base_vo\", 0)",
                    "TRACE_VELOCITY", "SSR_VELOCITY admitted=",
                    "committed route lacks coverage",
                    "source-map id encoding",
                    "rejected plane 1 lost ordinary SSR",
                    "plane-0 rejection changed the plane-1->2 route identity",
                    "plane-1 rejection still committed a route on plane 1",
                    "glass received a committed terminal fallback route",
                    "velocity-off glass received a committed route",
                    "glass changed routes outside its mask",
                    "glass velocity-on/off HDR",
                    "velocity-off fallback changed HDR inside glass",
                    "SSR alpha leaked over refractive glass",
                    "ID 8 published over refractive glass",
                    "fallback changed HDR inside glass",
                    "duplicate", "frame_dump", "source_ids",
                    "velocity_trace"):
            self.assertIn(arm, gate)
        self.assertNotIn('"SSR_VELOCITY: frame=30 admitted=', gate)
        self.assertNotIn("route & inside", gate)
        self.assertIn("PLANAR_SSR_FALLBACK_CHECK: PASS", gate)
        self.assertIn("albedoTint", gate)
        self.assertIn("landmark", gate)
        self.assertIn("GX_T_MODEL_ZERO_VAO_COVERAGE_FRAME", gate)
        self.assertIn("coverage_failed", gate)
        self.assertIn("accepted=0", gate)
        self.assertIn("cov_fail=identity", gate)

    def test_glass_fixture_and_trace_helpers(self):
        base = check.glass_fixture(False)
        self.assertTrue(base["state"]["ENABLE_MOTION_BLUR"])
        self.assertFalse(any(
            model["path"].endswith("cube.glb")
            for model in base["models"]))
        glass_doc = check.glass_fixture(True)
        slab = glass_doc["models"][-1]
        self.assertTrue(slab["path"].endswith("primitive/cube.glb"))
        params = slab["params"]
        self.assertTrue(params["enableRefraction"])
        self.assertTrue(params["enableBlending"])
        self.assertAlmostEqual(params["blendOpacity"], 0.3)
        self.assertTrue(params["excludeFromPlanarCapture"])
        self.assertFalse(params["planarReflection"])
        self.assertTrue(params["receiveSSR"])
        self.assertEqual(params["pos"], [-2.42, 0.0, -11.48])
        self.assertEqual(params["scale"], [0.55, 6.54, 0.5])
        env = check.glass_env({"GX_RT_VIEW": "velocity"})
        self.assertEqual(env["GX_T_PLANAR_SSR_FALLBACK"], "1")
        self.assertEqual(env["GX_T_MOTIONBLUR"], "1")
        self.assertEqual(env["GX_RT_VIEW"], "velocity")
        self.assertIn("GX_T_VELOCITY_ADMIT_TRACE", env)
        trace_log = (
            "SSR_OWNER: frame=30 planes=5 capture0=0 auxValid=0 owner=1 "
            "defer=1 state=1 gate=0 ownerMap=1 exactOwner=1\n"
            "PLANAR_SSR_FALLBACK: frame=30 enabled=1 map=1 f0=1 coverage=1 "
            "capture_mask=0x1e defer=1 planar=5 owner=1\n")
        owner = check.owner_trace(trace_log, "unit")
        self.assertEqual(owner["capture0"], 0)
        self.assertEqual(owner["owner"], 1)
        self.assertEqual(owner["ownerMap"], 1)
        fallback = check.fallback_trace(trace_log, "unit")
        self.assertEqual(fallback["mask"], 0x1e)
        self.assertEqual(fallback["defer"], 1)
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            check.owner_trace(trace_log + trace_log, "unit")
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            check.fallback_trace(trace_log + trace_log, "unit")
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.owner_trace("", "unit")
        with tempfile.TemporaryDirectory() as directory:
            dump_dir = Path(directory)
            (dump_dir / "velocity_000031.gxrt").write_bytes(b"GXRTF32\0")
            with self.assertRaisesRegex(RuntimeError, "expected one"):
                check.frame_dump(dump_dir, "velocity", "unit")
        vel_log = (
            "SSR_VELOCITY: frame=30 admitted=1 written=30 "
            "hasPrev=1 loaded=1\n")
        vel = check.velocity_trace(vel_log, "unit", 1)
        self.assertEqual(vel["admitted"], 1)
        self.assertEqual(vel["written"], 30)
        with self.assertRaisesRegex(RuntimeError, "missing"):
            check.velocity_trace("", "unit", 1)
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            check.velocity_trace(vel_log + vel_log, "unit", 1)
        with self.assertRaisesRegex(RuntimeError, "admitted"):
            check.velocity_trace(vel_log, "unit", 0)
        ok_src = np.zeros((1, 1, 4), dtype="<f4")
        ok_src[0, 0, 0] = 8.0 / 255.0
        self.assertEqual(int(check.source_ids(ok_src, "unit")[0, 0]), 8)
        frac_src = np.zeros((1, 1, 4), dtype="<f4")
        frac_src[0, 0, 0] = 8.25 / 255.0
        with self.assertRaisesRegex(RuntimeError, "source-map id encoding"):
            check.source_ids(frac_src, "unit")
        left = np.ones((4, 4, 4), dtype="<f4")
        right = left.copy()
        right[0, 0, 0] += 1.0
        with self.assertRaisesRegex(RuntimeError, "payload changed"):
            check.require_exact_payload("unit", left, right)
        with self.assertRaisesRegex(RuntimeError, "shape"):
            check.require_exact_payload(
                "unit", left, np.ones((2, 2, 4), dtype="<f4"))
        dirty_src = np.ones((check.HEIGHT, check.WIDTH, 4), dtype="<f4")
        dirty_src[0, 0, 0] = 2.0
        with self.assertRaisesRegex(RuntimeError, "out of range"):
            check.source_ids(dirty_src, "unit")

    def test_route_and_map_reject_malformed_payloads(self):
        route = np.zeros((check.HEIGHT, check.WIDTH, 4), dtype="<f4")
        route[..., 0] = 1.0 / 255.0
        route[..., 1] = 2.0 / 255.0
        route[..., 2] = 1.0
        route[..., 3] = 1.0
        route[check.HEIGHT - 1, check.WIDTH - 1, :3] = 0.0
        header = b"SSRMAP01" + struct.pack(
            "<II", check.WIDTH, check.HEIGHT)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "route.bin"
            path.write_bytes(header + route[::-1].tobytes())
            flags = check.read_route(path)
            self.assertEqual(
                int(flags.sum()), check.WIDTH * check.HEIGHT - 1)
            origin, hit, route_flags = check.read_route_ids(path)
            self.assertEqual(int(route_flags.sum()),
                             check.WIDTH * check.HEIGHT - 1)
            self.assertEqual(
                int(origin[check.HEIGHT - 1, check.WIDTH - 1]), 0)
            self.assertEqual(int(hit[0, 0]), 2)
            raw_map = check.read_map(path)
            self.assertEqual(raw_map.shape,
                             (check.HEIGHT, check.WIDTH, 4))
            for value in (np.nan, np.inf, -np.inf):
                dirty = route.copy()
                dirty[0, 0, 0] = value
                path.write_bytes(header + dirty[::-1].tobytes())
                with self.subTest(value=value):
                    with self.assertRaisesRegex(RuntimeError,
                                                "non-finite"):
                        check.read_route(path)
                    with self.assertRaisesRegex(RuntimeError,
                                                "non-finite"):
                        check.read_map(path)
            bad_flag = route.copy()
            bad_flag[0, 0, 2] = 0.75
            path.write_bytes(header + bad_flag[::-1].tobytes())
            with self.assertRaisesRegex(RuntimeError, "route flag"):
                check.read_route(path)
            bad_origin = route.copy()
            bad_origin[0, 0, 0] = 0.5
            path.write_bytes(header + bad_origin[::-1].tobytes())
            with self.assertRaisesRegex(RuntimeError, "plane-id encoding"):
                check.read_route(path)
            bad_alpha = route.copy()
            bad_alpha[0, 0, 3] = 0.5
            path.write_bytes(header + bad_alpha[::-1].tobytes())
            with self.assertRaisesRegex(RuntimeError, "route coverage"):
                check.read_route(path)
            no_coverage = route.copy()
            no_coverage[0, 0, 3] = 0.0
            path.write_bytes(header + no_coverage[::-1].tobytes())
            with self.assertRaisesRegex(RuntimeError,
                                        "committed route lacks coverage"):
                check.read_route(path)
            small = np.zeros((4, 4, 4), dtype="<f4")
            path.write_bytes(
                b"SSRMAP01" + struct.pack("<II", 4, 4) + small.tobytes())
            with self.assertRaisesRegex(RuntimeError, "dimensions"):
                check.read_route(path)
            rt_path = Path(directory) / "rt.bin"
            clean_rt = np.zeros(
                (check.HEIGHT, check.WIDTH, 4), dtype="<f4")
            rt_header = struct.pack("<8sIII", b"GXRTF32\0",
                check.WIDTH, check.HEIGHT, 4)
            rt_path.write_bytes(rt_header + clean_rt.tobytes())
            self.assertEqual(check.read_rt(rt_path).shape,
                (check.HEIGHT, check.WIDTH, 4))
            for value in (np.nan, np.inf, -np.inf):
                dirty_rt = clean_rt.copy()
                dirty_rt[0, 0, 3] = value
                rt_path.write_bytes(rt_header + dirty_rt.tobytes())
                with self.assertRaisesRegex(RuntimeError, "non-finite"):
                    check.read_rt(rt_path)
            bad_rt = struct.pack("<8sIII", b"GXRTF32\0",
                4, 4, 4) + np.zeros((4, 4, 4), dtype="<f4").tobytes()
            rt_path.write_bytes(bad_rt)
            with self.assertRaisesRegex(RuntimeError, "extent"):
                check.read_rt(rt_path)
        left = np.ones((4, 4, 4), dtype="<f4")
        right = np.ones((4, 4, 4), dtype="<f4")
        self.assertEqual(check.diff(left, right)["max"], 0.0)
        for value in (np.nan, np.inf, -np.inf):
            dirty = left.copy()
            dirty[0, 0, 3] = value
            with self.subTest(diff_value=value):
                with self.assertRaisesRegex(RuntimeError, "non-finite"):
                    check.diff(dirty, right)

    def test_gate_registered(self):
        self.assertIn("planar-ssr-fallback-check", MAKEFILE.read_text())
        self.assertIn("[gate.planar-ssr-fallback]", GATES.read_text())


if __name__ == "__main__":
    unittest.main()
