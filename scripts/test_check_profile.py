#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I253 — controls for lane profiling categories, grouped totals,
#   metadata, JSONL parsing and shell-proxy timestamps.

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone

import check_profile as profile


def record(command, seconds, returncode=0, started_at=None,
           finished_at=None):
    data = {"command": command, "seconds": seconds,
            "returncode": returncode}
    if started_at is not None:
        data["started_at"] = started_at
    if finished_at is not None:
        data["finished_at"] = finished_at
    return data


class CheckProfileTests(unittest.TestCase):
    def test_command_categories(self):
        cases = (
            ("make -s check-fast-gpu", "nested_make"),
            ("make", "nested_make"),
            ("$(MAKE) -s check-plan-check", "nested_make"),
            ("/usr/bin/make -s check-fast-gpu", "nested_make"),
            ("/usr/bin/make -s -f CMakeFiles/Makefile2 all",
             "build_internal"),
            ("/usr/bin/cmake -E cmake_progress_start /x 0",
             "build_internal"),
            ("cd /x/build && /usr/bin/cmake -E cmake_depends",
             "build_internal"),
            ("bash build.sh Debug", "build"),
            ("bash ./build.sh Debug", "build"),
            ("./build.sh Release", "build"),
            ("cmake -B build/x", "build"),
            ("status=0; ./build/gX_build --test-only > log 2>&1",
             "native_test"),
            ("build/kernel/gX_build --test-only", "native_test"),
            ("python3 -m unittest discover -s scripts -p test_a.py",
             "python_suite"),
            ("python3 scripts/test_a.py", "python_suite"),
            ("python3 scripts/check_cpu_runner.py --jobs 4",
             "python_suite"),
            ("DISPLAY=${DISPLAY:-:1} python3 scripts/transparency_check.py",
             "direct_display"),
            ("DISPLAY=:1 python3 scripts/gate_scratch.py --name x -- true",
             "direct_display"),
            ("DISPLAY=:1 python3 scripts/audit_summary.py --plan check-fast",
             "dispatcher"),
            ("python3 scripts/gates.py run --jobs 2", "dispatcher"),
            ("python3 scripts/shader_inventory_check.py", "python_script"),
            ("echo header", "other"),
        )
        for command, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(profile.classify_command(command), expected)
        self.assertTrue(profile.is_nested("make -s x"))
        self.assertFalse(profile.is_nested("python3 x.py"))

    def test_group_totals_and_metadata(self):
        records = [
            record("make -s check-fast-gpu", 2.0),
            record("/usr/bin/make -s -f CMakeFiles/Makefile2 all", 0.4),
            record("bash build.sh Debug", 0.5),
            record("status=0; ./build/gX_build --test-only", 1.0),
            record("python3 -m unittest discover -s scripts -p test_a.py",
                   3.0),
            record("python3 scripts/test_b.py", 0.5),
            record("python3 scripts/check_cpu_runner.py --jobs 4", 2.5),
            record("DISPLAY=:1 python3 scripts/transparency_check.py", 4.0),
            record("DISPLAY=:1 python3 scripts/audit_summary.py", 0.7),
            record("python3 scripts/shader_inventory_check.py", 0.3),
            record("echo header", 0.1),
        ]
        started = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
        finished = datetime(2026, 12, 20, 12, 0, 12,
                            tzinfo=timezone.utc)
        summary = profile.summarize(
            records, "check-fast", 0, 12.5, 3,
            git={"head": "a" * 40, "branch": "main",
                 "tracked_dirty": False},
            binary={"path": "build/gX_build", "sha256": "b" * 64,
                    "bytes": 123, "exists": True},
            jobs=4, cpu_jobs=4, started=started, finished=finished)
        self.assertEqual(summary["target"], "check-fast")
        self.assertEqual(summary["returncode"], 0)
        self.assertEqual(summary["started"], "2026-12-20T12:00:00Z")
        self.assertEqual(summary["finished"], "2026-12-20T12:00:12Z")
        self.assertEqual(summary["wall_seconds"], 12.5)
        self.assertEqual(summary["commands"], 11)
        self.assertEqual(summary["leaf_commands"], 9)
        self.assertAlmostEqual(summary["leaf_seconds"], 12.6)
        self.assertEqual(summary["jobs"], 4)
        self.assertEqual(summary["cpu_jobs"], 4)
        self.assertEqual(summary["git"]["head"], "a" * 40)
        self.assertEqual(summary["binary"]["sha256"], "b" * 64)
        groups = summary["groups"]
        self.assertEqual(groups["nested_make"]["commands"], 1)
        self.assertAlmostEqual(groups["nested_make"]["seconds"], 2.0)
        self.assertEqual(groups["nested_make"]["leaf_commands"], 0)
        self.assertAlmostEqual(groups["nested_make"]["leaf_seconds"], 0.0)
        self.assertEqual(groups["build"]["commands"], 1)
        self.assertAlmostEqual(groups["build"]["seconds"], 0.5)
        self.assertEqual(groups["build_internal"]["commands"], 1)
        self.assertAlmostEqual(groups["build_internal"]["seconds"], 0.4)
        self.assertEqual(groups["build_internal"]["leaf_commands"], 0)
        self.assertAlmostEqual(
            groups["build_internal"]["leaf_seconds"], 0.0)
        self.assertEqual(groups["native_test"]["commands"], 1)
        self.assertEqual(groups["python_suite"]["commands"], 3)
        self.assertAlmostEqual(groups["python_suite"]["seconds"], 6.0)
        self.assertEqual(groups["direct_display"]["commands"], 1)
        self.assertAlmostEqual(groups["direct_display"]["seconds"], 4.0)
        self.assertEqual(groups["dispatcher"]["commands"], 1)
        self.assertEqual(groups["python_script"]["commands"], 1)
        self.assertEqual(groups["other"]["commands"], 1)
        self.assertEqual(
            sum(item["leaf_commands"] for item in groups.values()),
            summary["leaf_commands"])
        self.assertAlmostEqual(
            sum(item["leaf_seconds"] for item in groups.values()),
            summary["leaf_seconds"])
        self.assertEqual([item["seconds"] for item in summary["top"]],
                         [4.0, 3.0, 2.5])

    def test_build_wrapper_containment_marks_internal_commands(self):
        records = [
            record("bash build.sh Debug", 2.0,
                   started_at=100.0, finished_at=102.0),
            record("echo child", 0.5,
                   started_at=100.1, finished_at=100.6),
            record("/usr/bin/make -s check-fast-gpu", 3.0,
                   started_at=102.1, finished_at=105.1),
            record("echo nested leaf", 0.2,
                   started_at=102.2, finished_at=102.4),
        ]
        summary = profile.summarize(records, "check-fast", 0, 5.2, 4)
        self.assertEqual(summary["commands"], 4)
        self.assertEqual(summary["leaf_commands"], 2)
        self.assertAlmostEqual(summary["leaf_seconds"], 2.2)
        groups = summary["groups"]
        self.assertEqual(groups["build"]["commands"], 1)
        self.assertEqual(groups["build_internal"]["commands"], 1)
        self.assertEqual(groups["build_internal"]["leaf_commands"], 0)
        self.assertEqual(groups["nested_make"]["commands"], 1)
        self.assertEqual(groups["nested_make"]["leaf_commands"], 0)
        self.assertEqual(groups["other"]["commands"], 1)
        self.assertEqual(groups["other"]["leaf_commands"], 1)
        self.assertAlmostEqual(groups["other"]["leaf_seconds"], 0.2)

    def test_load_records_skips_malformed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.jsonl"
            valid = record("python3 scripts/test_a.py", 0.25, 1)
            path.write_text("\n".join([
                json.dumps(valid),
                "not-json",
                json.dumps({"seconds": "1", "command": "x"}),
                json.dumps({"seconds": 0.5}),
                json.dumps({"seconds": 0.5, "command": 7}),
            ]) + "\n")
            self.assertEqual(profile.load_records(path), [valid])
            self.assertEqual(
                profile.load_records(Path(directory) / "missing"), [])

    def test_binary_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gX_build"
            payload = b"test-binary-payload"
            path.write_bytes(payload)
            identity = profile.binary_identity(path)
            self.assertTrue(identity["exists"])
            self.assertEqual(identity["path"], profile.display_path(path))
            self.assertEqual(identity["bytes"], len(payload))
            self.assertEqual(identity["sha256"],
                             hashlib.sha256(payload).hexdigest())
            missing = profile.binary_identity(
                Path(directory) / "missing")
            self.assertFalse(missing["exists"])
            self.assertIsNone(missing["sha256"])
            self.assertIsNone(missing["bytes"])

    def test_shell_proxy_records_wall_clock_timestamps(self):
        if os.name == "nt":
            self.skipTest("POSIX shell proxy fixture")
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "shell.jsonl"
            environment = dict(os.environ)
            environment["GX_CHECK_PROFILE_LOG"] = str(log)
            result = subprocess.run(
                [str(profile.SHELL_PROXY), "-c", "printf proxy-ok"],
                capture_output=True, text=True, env=environment)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "proxy-ok")
            record_data = json.loads(log.read_text().splitlines()[-1])
            self.assertEqual(record_data["command"], "printf proxy-ok")
            self.assertEqual(record_data["returncode"], 0)
            self.assertGreaterEqual(record_data["seconds"], 0.0)
            self.assertLessEqual(record_data["started_at"],
                                 record_data["finished_at"])
            self.assertGreater(record_data["pid"], 0)

    def test_shell_proxy_without_log_executes_plain_shell(self):
        if os.name == "nt":
            self.skipTest("POSIX shell proxy fixture")
        environment = dict(os.environ)
        environment.pop("GX_CHECK_PROFILE_LOG", None)
        result = subprocess.run(
            [str(profile.SHELL_PROXY), "-c", "printf plain-ok"],
            capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "plain-ok")


if __name__ == "__main__":
    unittest.main()
