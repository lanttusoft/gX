#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the transparent-shadow predicate, fixture and mask bounds.
import json
import os
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
from pathlib import Path

import numpy as np

import transparent_shadow_check as check


class TransparentShadowTests(unittest.TestCase):
    def test_native_routing_predicate(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-shadow-routing-", dir="/tmp/opencode") as temporary:
            check.native(Path(temporary))

    def test_source_wiring(self):
        check.source_checks()

    def test_point_fixture_has_refractive_glass_and_caster(self):
        document = check.fixture(True, True, True)
        self.assertEqual(len(document["models"]), 3)
        glass = document["models"][2]["params"]
        self.assertTrue(glass["enableRefraction"])
        self.assertTrue(glass["enableBlending"])
        self.assertEqual(glass["blendOpacity"], 1.0)
        self.assertTrue(document["lights"][0]["castShadows"])
        self.assertTrue(document["state"]["ENABLE_POINT_SHADOWS"])

    def test_layered_fixture_requests_layer_path(self):
        document = check.fixture(True, True, True, layered=True)
        self.assertTrue(document["state"]["ENABLE_LAYERED_SHADOWS"])
        self.assertTrue(document["state"]["ENABLE_POINT_SHADOWS"])
        self.assertTrue(document["models"][2]["params"]["enableRefraction"])

    def test_sun_fixture_enables_sun_shadows_only(self):
        document = check.fixture(False, True, False)
        self.assertEqual(document["lights"], [])
        self.assertTrue(document["sun"]["castShadows"])
        self.assertTrue(document["state"]["ENABLE_SHADOWS"])
        self.assertFalse(document["state"]["ENABLE_POINT_SHADOWS"])

    def test_shadow_metrics_accept_identical_masks(self):
        base_off = np.zeros((200, 200, 3), dtype=np.float32)
        base_off[80:120, 80:120] = 100.0
        base_on = np.zeros((200, 200, 3), dtype=np.float32)
        glass_off = base_off.copy()
        glass_off[0:50, 0:50] = 50.0
        glass_on = base_on.copy()
        metrics = check.shadow_metrics(
            base_off, base_on, glass_off, glass_on)
        self.assertEqual(metrics["base_count"], 1600)
        self.assertEqual(metrics["mask_diff"], 0)
        self.assertGreaterEqual(metrics["visible"], 1000)
        check.require_shadow_match("synthetic", metrics)

    def test_extra_glass_shadow_is_rejected(self):
        base_off = np.zeros((200, 200, 3), dtype=np.float32)
        base_off[80:120, 80:120] = 100.0
        base_on = np.zeros((200, 200, 3), dtype=np.float32)
        glass_off = base_off.copy()
        glass_off[0:50, 0:50] = 50.0
        glass_off[140:180, 140:180] = 100.0
        glass_on = base_on.copy()
        metrics = check.shadow_metrics(
            base_off, base_on, glass_off, glass_on)
        self.assertGreater(metrics["mask_diff"], metrics["allowed"])
        with self.assertRaisesRegex(RuntimeError, "glass changed the shadow mask"):
            check.require_shadow_match("synthetic", metrics)

    # [ai: idea=GX-I349] paired shadow temporal-capture control.
    def test_capture_pair_uses_temporal_frames_and_shadow_toggle(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-transparent-pair-") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()
            calls = []
            dock = "GFX_DOCK: probe viewport=(1,2,3,4)"

            def fake_run(scene, env, **kwargs):
                directory = Path(env["GX_TEMPORAL_CAPTURE"])
                frames = directory / "frames"
                frames.mkdir(exist_ok=True)
                entries = []
                for index, frame in enumerate((40, 79)):
                    relative = f"frames/{index:06d}.png"
                    (directory / relative).write_bytes(b"")
                    entries.append({
                        "index": index, "frame": frame, "path": relative})
                (directory / "capture.json").write_text(
                    json.dumps({"frames": entries}))
                sun = int("GX_T_SHADOWS_FROM" in env)
                point = int("GX_T_POINT_SHADOWS_FROM" in env)
                marker = (
                    f"SHADOW_TEST_ON: frame=40 sun={sun} point={point}\n"
                    "AUTOEXPOSURE_RESET: frame=40\n" + dock)
                calls.append((scene, env, kwargs))
                return SimpleNamespace(stdout=marker)

            def fake_load(path):
                value = 10.0 if Path(path).name == "000000.png" else 20.0
                return np.full((8, 8, 3), value, dtype=np.float32)

            with mock.patch.dict(os.environ, {
                    "GX_LAYERED_SHADOWS": "1",
                    "GX_GL43_CONTEXT": "1"}), \
                    mock.patch.object(
                        check.audit, "run_scene", side_effect=fake_run), \
                    mock.patch.object(
                        check.audit, "load_rgb", side_effect=fake_load):
                sun_off, sun_on = check.capture_pair(
                    run, "sun_pair", check.fixture(False, False, False),
                    Path("/unused"), False)
                point_off, point_on = check.capture_pair(
                    run, "point_pair", check.fixture(False, False, True),
                    Path("/unused"), True)
                lay_off, lay_on = check.capture_pair(
                    run, "layered_pair",
                    check.fixture(True, False, True, True),
                    Path("/unused"), True, True)

            self.assertEqual(sun_off.shape, (4, 3, 3))
            self.assertEqual(sun_on.shape, (4, 3, 3))
            self.assertTrue(np.all(sun_off == 10.0))
            self.assertTrue(np.all(sun_on == 20.0))
            self.assertEqual(point_off.shape, (4, 3, 3))
            self.assertEqual(point_on.shape, (4, 3, 3))
            self.assertTrue(np.all(point_off == 10.0))
            self.assertTrue(np.all(point_on == 20.0))
            self.assertEqual(lay_off.shape, (4, 3, 3))
            self.assertEqual(lay_on.shape, (4, 3, 3))
            sun_env = calls[0][1]
            self.assertEqual(sun_env["GX_T_SHADOWS_FROM"], "40")
            self.assertEqual(sun_env["GX_T_AUTOEXPOSURE_RESET_FROM"], "40")
            self.assertNotIn("GX_T_POINT_SHADOWS_FROM", sun_env)
            self.assertEqual(sun_env["GX_CAPTURE_START"], "40")
            self.assertEqual(sun_env["GX_CAPTURE_FRAMES"], "2")
            self.assertEqual(sun_env["GX_CAPTURE_EVERY"], "39")
            self.assertEqual(calls[0][2]["frames"], 80)
            self.assertEqual(calls[0][2]["shot_frame"], 40)
            self.assertTrue(calls[0][2]["screenshot_after"])
            self.assertEqual(calls[0][2]["profile_label"],
                             "transparent-shadow:sun_pair")
            self.assertNotIn("GX_LAYERED_SHADOWS", sun_env)
            self.assertNotIn("GX_GL43_CONTEXT", sun_env)
            point_env = calls[1][1]
            self.assertEqual(point_env["GX_T_POINT_SHADOWS_FROM"], "40")
            self.assertNotIn("GX_T_SHADOWS_FROM", point_env)
            self.assertNotIn("GX_LAYERED_SHADOWS", point_env)
            self.assertNotIn("GX_GL43_CONTEXT", point_env)
            lay_env = calls[2][1]
            self.assertEqual(lay_env["GX_T_POINT_SHADOWS_FROM"], "40")
            self.assertNotIn("GX_T_SHADOWS_FROM", lay_env)
            self.assertEqual(lay_env["GX_LAYERED_SHADOWS"], "1")
            self.assertEqual(lay_env["GX_GL43_CONTEXT"], "1")
            preset = json.loads(
                (run / "sun_pair" / "input.json").read_text())
            self.assertIs(preset["state"]["ENABLE_SHADOWS"], False)
            self.assertIs(preset["state"]["ENABLE_POINT_SHADOWS"], False)
            self.assertEqual(
                [entry["frame"] for entry in json.loads(
                    (run / "sun_pair" / "capture.json").read_text())["frames"]],
                [40, 79])

    def test_capture_pair_rejects_missing_witness_or_bad_manifest(self):
        with tempfile.TemporaryDirectory(
                prefix="gx-transparent-pair-") as temporary:
            run = Path(temporary) / "run"
            run.mkdir()

            def bad_run(log_marker=True, reset_marker=True,
                        bad_frames=False, bad_index=False, bad_paths=False,
                        missing_manifest=False, missing_image=False):
                def fake_run(scene, env, **kwargs):
                    directory = Path(env["GX_TEMPORAL_CAPTURE"])
                    (directory / "frames").mkdir(exist_ok=True)
                    entries = []
                    for index, frame in enumerate((40, 79)):
                        relative = f"frames/{index:06d}.png"
                        if not (bad_paths and index == 1):
                            (directory / relative).write_bytes(b"")
                        entries.append({
                            "index": (index + (1 if bad_index
                                               and index == 0 else 0)),
                            "frame": frame + (1 if bad_frames else 0),
                            "path": ("../escaped.png" if bad_paths
                                     and index == 1 else relative)})
                    if not missing_manifest:
                        (directory / "capture.json").write_text(
                            json.dumps({"frames": entries}))
                    lines = []
                    if log_marker:
                        lines.append("SHADOW_TEST_ON: frame=40 sun=1 point=0")
                    if reset_marker:
                        lines.append("AUTOEXPOSURE_RESET: frame=40")
                    if missing_image:
                        (directory / "frames" / "000001.png").unlink(
                            missing_ok=True)
                    lines.append("GFX_DOCK: probe viewport=(1,2,3,4)")
                    return SimpleNamespace(stdout="\n".join(lines))
                return fake_run

            cases = (
                ({"log_marker": False}, "shadow toggle witness missing"),
                ({"reset_marker": False},
                 "auto-exposure reset witness missing"),
                ({"bad_frames": True}, "capture frames did not match"),
                ({"bad_index": True}, "capture indices did not match"),
                ({"bad_paths": True}, "capture paths did not match"),
                ({"missing_manifest": True},
                 "temporal capture manifest missing"),
                ({"missing_image": True}, "capture frame missing"),
            )
            for index, (options, pattern) in enumerate(cases):
                with mock.patch.object(
                        check.audit, "run_scene",
                        side_effect=bad_run(**options)), \
                        mock.patch.object(
                            check.audit, "load_rgb",
                            side_effect=lambda path: np.zeros(
                                (4, 4, 3), dtype=np.float32)):
                    with self.assertRaisesRegex(RuntimeError, pattern):
                        check.capture_pair(
                            run, f"bad-{index}",
                            check.fixture(False, False, False),
                            Path("/unused"), False)


if __name__ == "__main__":
    unittest.main()
