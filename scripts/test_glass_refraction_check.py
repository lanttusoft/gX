#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the glass routing predicate, source wiring and HDR deltas.
#ai: GX-I260 — paired-frame HDR hook and producer-record controls.
import json
import struct
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import unittest

import numpy as np

import glass_refraction_check as check


def write_hdr(path, width=800, height=600, value=0.0):
    pixels = np.full((height, width, 4), value, dtype=np.float32)
    path.write_bytes(b"GXHDR1\0\0"
        + struct.pack("<III", width, height, 4) + pixels.tobytes())


class GlassRefractionTests(unittest.TestCase):
    def test_native_routing_predicate(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-routing-", dir="/tmp/opencode") as temporary:
            check.routing(Path(temporary))

    def test_source_wiring(self):
        check.source_checks()

    def test_fixture_has_one_full_opacity_refractive_model(self):
        preset, index = check.fixture()
        refractive = [i for i, model in enumerate(preset['models'])
                      if model['params'].get('enableRefraction')]
        self.assertEqual(refractive, [index])
        params = preset['models'][index]['params']
        self.assertTrue(params['enableBlending'])
        self.assertEqual(params['blendOpacity'], 1.0)

    def test_decal_fixture_toggles_off_roi_transparent_predecessor(self):
        plain = check.decal_fixture(True, False)
        after = check.decal_fixture(True, True)
        self.assertEqual(len(plain['decals']), 1)
        self.assertEqual(len(plain['models']), 1)
        self.assertTrue(plain['state']['ENABLE_DECALS'])
        self.assertEqual(len(after['models']), 2)
        model = after['models'][1]['params']
        self.assertTrue(model['enableBlending'])
        self.assertLess(model['blendOpacity'], 0.999)

    def test_compare_reports_max_mean_and_changed_pixels(self):
        moved = np.zeros((2, 3, 3), dtype=np.float32)
        fresh = moved.copy()
        fresh[0, 1] = (0.5, 0.0, 0.0)
        metrics = check.compare(moved, fresh)
        self.assertAlmostEqual(metrics['max'], 0.5)
        self.assertAlmostEqual(metrics['mean'], 0.5 / 18.0)
        self.assertEqual(metrics['changed_1e-5'], 1)

    def test_hdr_pair_captures_both_frames_in_one_launch(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-hdr-", dir="/tmp/opencode") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            preset, _ = check.fixture()
            calls = []

            def fake_run(scene, env, **kwargs):
                frames = [int(item) for item in env["GX_HDRDUMP_FRAME"].split(",")]
                paths = env["GX_HDRDUMP_PATH"].split(",")
                self.assertEqual(frames, [13, 29])
                self.assertEqual(len(paths), 2)
                log = []
                for frame, path in zip(frames, paths):
                    write_hdr(Path(path))
                    log.append(
                        f"HDRDUMP path={path} size=800x600 frame={frame}")
                if env.get("GX_WATER_REFRACTION_TEST_TRANSITION") == "1":
                    log.append("WATER_REFRACTION_TEST_TRANSITION: frame=12")
                calls.append((scene, env, kwargs))
                return SimpleNamespace(stdout="\n".join(log))

            with mock.patch.object(
                    check.audit, "run_scene", side_effect=fake_run):
                moved = check.hdr_pair(
                    run, "moved", preset, Path("/unused"), True)
                fresh = check.hdr_pair(
                    run, "fresh", preset, Path("/unused"), False)

            self.assertEqual(set(moved), {13, 29})
            self.assertEqual(set(fresh), {13, 29})
            self.assertEqual(moved[13].shape, (600, 800, 3))
            self.assertEqual(calls[0][2]["frames"], 30)
            self.assertEqual(calls[0][2]["width"], 1024)
            self.assertEqual(calls[0][2]["height"], 768)
            self.assertEqual(
                calls[0][1]["GX_WATER_REFRACTION_TEST_TRANSITION"], "1")
            self.assertEqual(calls[1][2]["frames"], 30)
            self.assertEqual(calls[1][2]["width"], 800)
            self.assertEqual(calls[1][2]["height"], 600)
            self.assertNotIn(
                "GX_WATER_REFRACTION_TEST_TRANSITION", calls[1][1])
            fresh_input = json.loads(
                (run / "fresh" / "input.json").read_text())
            self.assertEqual(
                fresh_input["camera"]["position"][0], 0.75)

    def test_hdr_pair_requires_producer_records(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-hdr-", dir="/tmp/opencode") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            preset, _ = check.fixture()

            def fake_run(scene, env, **kwargs):
                for path in env["GX_HDRDUMP_PATH"].split(","):
                    write_hdr(Path(path))
                return SimpleNamespace(stdout="")

            with mock.patch.object(
                    check.audit, "run_scene", side_effect=fake_run):
                with self.assertRaisesRegex(
                        RuntimeError, "HDR dump producer record missing"):
                    check.hdr_pair(
                        run, "missing", preset, Path("/unused"), False)

    def test_load_hdr_rejects_bad_identity_and_nonfinite(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-glass-hdr-", dir="/tmp/opencode") as temporary:
            path = Path(temporary) / "hdr.bin"
            log = f"HDRDUMP path={path} size=800x600 frame=13"
            write_hdr(path, 160, 120)
            with self.assertRaisesRegex(
                    RuntimeError, "Wrong HDR capture identity/size"):
                check.load_hdr(path, log, 13)
            write_hdr(path, value=float("nan"))
            with self.assertRaisesRegex(
                    RuntimeError, "Non-finite glass HDR evidence"):
                check.load_hdr(path, log, 13)


if __name__ == '__main__':
    unittest.main()
