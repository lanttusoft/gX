#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I071 evidence-capture controls: exit status, hashed logs, merge by
#   name, failure recording and timeout handling. No shell execution.
"""Unit tests for scripts/evidence_capture.py."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import evidence_capture


class EvidenceCaptureTests(unittest.TestCase):
    def test_pass_capture_hashes_log(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            entry, log = evidence_capture.capture(
                "demo", [sys.executable, "-c", "print('ok')"],
                root / "evidence.json", root / "logs", root, 30)
            self.assertEqual(entry["status"], "PASS")
            self.assertEqual(entry["exit_code"], 0)
            self.assertTrue(log.is_file())
            self.assertEqual(entry["sha256"], evidence_capture.sha256_file(log))
            self.assertEqual(entry["binding"]["command"],
                             [sys.executable, "-c", "print('ok')"])
            self.assertEqual(entry["binding"]["exit_code"], 0)
            self.assertFalse(entry["binding"]["timed_out"])
            self.assertEqual(entry["binding"]["log_sha256"], entry["sha256"])
            self.assertEqual(entry["binding"]["log_path"],
                             str(log.resolve()))
            bundle = json.loads((root / "evidence.json").read_text())
            self.assertEqual(bundle["evidence"][0]["name"], "demo")

    #ai: GX-I199 — captured evidence records the commit/tree it belongs to.
    def test_capture_records_git_binding(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"],
                           cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "gX test"],
                           cwd=root, check=True)
            subprocess.run(["git", "config", "commit.gpgsign", "false"],
                           cwd=root, check=True)
            subprocess.run(["git", "config", "tag.gpgsign", "false"],
                           cwd=root, check=True)
            (root / "a.txt").write_text("a\n", encoding="utf-8")
            subprocess.run(["git", "add", "a.txt"], cwd=root, check=True)
            subprocess.run(["git", "commit", "-qm", "base"], cwd=root,
                           check=True)
            entry, _ = evidence_capture.capture(
                "demo", [sys.executable, "-c", "print('ok')"],
                root / "evidence.json", root / "logs", root, 30)
            self.assertEqual(len(entry["binding"]["commit"]), 40)
            self.assertEqual(len(entry["binding"]["tree_hash"]), 40)
            self.assertFalse(entry["binding"]["tracked_dirty"])

    def test_failure_is_recorded(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            entry, _ = evidence_capture.capture(
                "demo", [sys.executable, "-c", "import sys; sys.exit(7)"],
                root / "evidence.json", root / "logs", root, 30)
            self.assertEqual(entry["status"], "FAIL")
            self.assertEqual(entry["exit_code"], 7)

    def test_merge_replaces_one_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            out = root / "evidence.json"
            evidence_capture.capture(
                "a", [sys.executable, "-c", "print('a1')"],
                out, root / "logs", root, 30)
            evidence_capture.capture(
                "b", [sys.executable, "-c", "print('b')"],
                out, root / "logs", root, 30)
            evidence_capture.capture(
                "a", [sys.executable, "-c", "print('a2')"],
                out, root / "logs", root, 30)
            bundle = json.loads(out.read_text())
            self.assertEqual([item["name"] for item in bundle["evidence"]],
                             ["a", "b"])
            item = next(item for item in bundle["evidence"]
                        if item["name"] == "a")
            self.assertIn("a2", item["tail"][-1])

    def test_timeout_is_recorded(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            entry, _ = evidence_capture.capture(
                "slow", [sys.executable, "-c", "import time; time.sleep(2)"],
                root / "evidence.json", root / "logs", root, 0.1)
            self.assertEqual(entry["status"], "FAIL")
            self.assertTrue(entry["timed_out"])
            self.assertEqual(entry["exit_code"], 124)

    def test_empty_command_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, "command is required"):
                evidence_capture.capture(
                    "demo", [], root / "evidence.json", root / "logs", root, 30)

    def test_bad_schema_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "evidence.json"
            path.write_text('{"schema_version": 2, "evidence": []}',
                            encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "schema_version"):
                evidence_capture.load_bundle(path)

    def test_cli_pass_and_failure_exit_codes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            out = root / "evidence.json"
            pass_result = subprocess.run(
                [sys.executable, str(evidence_capture.__file__),
                 "--name", "pass", "--out", str(out),
                 "--log-dir", str(root / "logs"), "--cwd", str(root),
                 "--", sys.executable, "-c", "print('ok')"],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(pass_result.returncode, 0, pass_result.stdout)
            fail_result = subprocess.run(
                [sys.executable, str(evidence_capture.__file__),
                 "--name", "fail", "--out", str(out),
                 "--log-dir", str(root / "logs"), "--cwd", str(root),
                 "--", sys.executable, "-c", "import sys; sys.exit(4)"],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(fail_result.returncode, 1, fail_result.stdout)
            bundle = json.loads(out.read_text())
            self.assertEqual([item["name"] for item in bundle["evidence"]],
                             ["fail", "pass"])


if __name__ == "__main__":
    unittest.main()
