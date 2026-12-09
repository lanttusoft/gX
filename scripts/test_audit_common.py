#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I123 scratch-run controls — success cleanup, failure retention,
#   explicit/env keep and pre-existing-root safety.

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import audit_common


class ScratchRunTests(unittest.TestCase):
    def setUp(self):
        audit_common.SCRATCH.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(
            prefix="gx_scratch_test_", dir=audit_common.SCRATCH)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def run_scratch(self, name="gate", *, keep=None, fail=False, root=None):
        quiet = contextlib.redirect_stderr(io.StringIO())
        with quiet:
            with audit_common.scratch_run(
                    name, root=root or self.root, keep=keep) as run:
                (run / "marker.txt").write_text("kept\n", encoding="utf-8")
                if fail:
                    raise RuntimeError("intentional failure")
        return run

    def test_success_removes_run(self):
        run = self.run_scratch()
        self.assertFalse(run.exists())

    def test_failure_keeps_run(self):
        with self.assertRaises(RuntimeError):
            self.run_scratch(fail=True)
        runs = list(self.root.glob("run_*"))
        self.assertEqual(len(runs), 1)
        self.assertTrue((runs[0] / "marker.txt").is_file())

    def test_explicit_keep_keeps_success(self):
        run = self.run_scratch(keep=True)
        self.assertTrue((run / "marker.txt").is_file())

    def test_env_keep_keeps_success(self):
        with mock.patch.dict(os.environ, {"GX_KEEP_EVIDENCE": "1"}):
            run = self.run_scratch()
        self.assertTrue((run / "marker.txt").is_file())

    def test_existing_base_and_sentinel_are_never_removed(self):
        base = self.root / "gate"
        base.mkdir()
        sentinel = base / "sentinel.txt"
        sentinel.write_text("user data\n", encoding="utf-8")
        run = self.run_scratch(root=base)
        self.assertFalse(run.exists())
        self.assertTrue(sentinel.is_file())


#ai: GX-I195 — the child settings record proves the effective fixture.
class EffectiveSettingsTests(unittest.TestCase):
    RECORD = ("SETTINGS_EFFECTIVE: source=/tmp/opencode/gx_settings_a/settings.json "
              "screen=320x240 window=1024x768 uiScale=1.250 uiLevel=1 theme=0 "
              "prism=0 grain=0 ssaa=0 filter=1")

    def test_matching_record_is_accepted(self):
        ok, reason = audit_common.verify_effective_settings(
            self.RECORD, source_contains="gx_settings_", screen=(320, 240),
            window=(1024, 768), ui_scale=1.25, prism=0, grain=0, ssaa=0,
            present_filter=1)
        self.assertTrue(ok, reason)

    def test_missing_record_or_mismatched_value_fails(self):
        ok, _ = audit_common.verify_effective_settings("")
        self.assertFalse(ok)
        for kwargs in ({"screen": (1024, 768)}, {"prism": 1},
                       {"source_contains": "user-settings"}):
            with self.subTest(kwargs=kwargs):
                ok, _ = audit_common.verify_effective_settings(
                    self.RECORD, **kwargs)
                self.assertFalse(ok)


#ai: GX-I195 — export provenance must name the requested/rendered frame,
#   extent and current file; a bare filename is not enough.
class ExportRecordTests(unittest.TestCase):
    RECORD = ("SCREENSHOT_EXPORT: requested=20 rendered=20 stage=final "
              "path=/tmp/opencode/shot/gXss_1.png size=640x480 accepted=1 "
              "ready=1 slow=0")

    def test_matching_record_is_accepted(self):
        ok, reason = audit_common.verify_export_record(
            self.RECORD, requested=20, width=640, height=480,
            path="/tmp/other/gXss_1.png")
        self.assertTrue(ok, reason)

    def test_missing_or_rejected_record_fails(self):
        ok, _ = audit_common.verify_export_record("", requested=20)
        self.assertFalse(ok)
        ok, _ = audit_common.verify_export_record(
            self.RECORD.replace("accepted=1", "accepted=0"), requested=20)
        self.assertFalse(ok)

    def test_frame_extent_and_path_must_match(self):
        base = {"requested": 20, "width": 640, "height": 480,
                "path": "/tmp/other/gXss_1.png"}
        for override in (
                {"requested": 19},
                {"width": 1024},
                {"height": 768},
                {"path": "/tmp/other/other.png"}):
            kwargs = dict(base)
            kwargs.update(override)
            with self.subTest(override=override):
                ok, _ = audit_common.verify_export_record(
                    self.RECORD, **kwargs)
                self.assertFalse(ok)

    def test_deferred_frame_is_rejected(self):
        ok, reason = audit_common.verify_export_record(
            self.RECORD.replace("rendered=20", "rendered=21"), requested=20)
        self.assertFalse(ok)
        self.assertIn("rendered", reason)


#ai: GX-I195 — a clean scene environment stays authoritative through run_scene.
#ai: GX-I195 — matrix/temporal runs get distinct directories under the base.
class FreshOutputRootTests(unittest.TestCase):
    def test_each_run_is_private(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(audit_common.fresh_output_root(directory))
            second = Path(audit_common.fresh_output_root(directory))
            self.assertNotEqual(first, second)
            self.assertEqual(first.parent, Path(directory))
            self.assertEqual(second.parent, Path(directory))
            self.assertTrue(first.is_dir())
            self.assertTrue(second.is_dir())


class SceneEnvironmentTests(unittest.TestCase):
    def run_prebuilt(self, environment):
        calls = []

        def fake_run(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0, "")

        with mock.patch("audit_common.subprocess.run", side_effect=fake_run):
            audit_common.run_scene(
                "--showcase", env=environment, width=640, height=480,
                fps=60, frames=5, shot_frame=3,
                screenshot_dir="/tmp/opencode/test-shot", check=False)
        self.assertEqual(len(calls), 1)
        return calls[0]

    def test_scene_env_is_marked_complete(self):
        with mock.patch.dict(os.environ, {"GX_CONSOLE_PRISM": "1"},
                             clear=True):
            environment = audit_common.scene_env(
                {"GX_T_HUD": "0"}, clean=True)
        self.assertIsInstance(environment, audit_common.SceneEnvironment)
        self.assertEqual(environment["GX_T_HUD"], "0")
        self.assertNotIn("GX_CONSOLE_PRISM", environment)

    def test_strip_hooks_covers_cartridge_capture_and_preset_hooks(self):
        environment = {
            "GX_CARTRIDGE_DIFFRACTION": "1",
            "GX_RT_DUMP_FRAME": "20",
            "GX_GFX_PRESET_LOAD": "preset.json",
            "GX_BENCHMARK_UNCAPPED": "1",
            "KEEP": "1",
        }
        self.assertEqual(audit_common.strip_hooks(environment), {"KEEP": "1"})

    def test_scene_env_pins_time_and_locale(self):
        with mock.patch.dict(os.environ, {
                "TZ": "Europe/Helsinki",
                "LC_ALL": "fi_FI.UTF-8",
                "LANG": "fi_FI.UTF-8",
        }, clear=True):
            environment = audit_common.scene_env(clean=True)
        self.assertEqual(environment["TZ"], "UTC")
        self.assertEqual(environment["LC_ALL"], "C")
        self.assertEqual(environment["LANG"], "C")

    def test_prebuilt_environment_does_not_readd_ambient_hooks(self):
        with mock.patch.dict(os.environ, {
                "GX_CONSOLE_PRISM": "1",
                "GX_RT_DUMP_FRAME": "7",
                "GX_SHOT_FRAME": "99",
                "GX_T_HUD": "1",
        }, clear=True):
            environment = audit_common.scene_env(
                {"GX_T_HUD": "0"}, clean=True)
        _, kwargs = self.run_prebuilt(environment)
        child = kwargs["env"]
        self.assertNotIn("GX_CONSOLE_PRISM", child)
        self.assertNotIn("GX_RT_DUMP_FRAME", child)
        self.assertEqual(child["GX_T_HUD"], "0")
        self.assertEqual(child["GX_FRAMES"], "5")
        self.assertEqual(child["GX_SHOT_FRAME"], "3")
        self.assertEqual(child["GX_SCREENSHOT_DIR"], "/tmp/opencode/test-shot")

    def test_plain_clean_environment_strips_ambient_hooks(self):
        with mock.patch.dict(os.environ, {"GX_CONSOLE_PRISM": "1"},
                             clear=True):
            calls = []

            def fake_run(command, **kwargs):
                calls.append(kwargs["env"])
                return subprocess.CompletedProcess(command, 0, "")

            with mock.patch("audit_common.subprocess.run",
                            side_effect=fake_run):
                audit_common.run_scene(
                    "--showcase", {"GX_T_HUD": "0"}, width=640,
                    height=480, fps=60, frames=5, shot_frame=None,
                    screenshot_dir=None, check=False, clean=True)
        self.assertNotIn("GX_CONSOLE_PRISM", calls[0])
        self.assertEqual(calls[0]["GX_T_HUD"], "0")


if __name__ == "__main__":
    unittest.main()
