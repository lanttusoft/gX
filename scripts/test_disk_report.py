#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I123 disk-report controls — nested measurement, symlink exclusion,
#   top ordering, budgets and report-only/strict exit behavior.

import argparse
import json
import os
import tempfile
import unittest
from pathlib import Path

import disk_report
import gx_paths


class DiskReportTests(unittest.TestCase):
    def setUp(self):
        gx_paths.scratch_root().mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(
            prefix="gx_disk_report_test_", dir=gx_paths.scratch_root())
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_human_size(self):
        self.assertEqual(disk_report.human_size(0), "0 B")
        self.assertEqual(disk_report.human_size(1024), "1.0 KiB")
        self.assertEqual(disk_report.human_size(1024 * 1024), "1.0 MiB")

    def test_nested_bytes_and_symlink_exclusion(self):
        directory = self.root / "tree"
        directory.mkdir()
        (directory / "nested").mkdir()
        data = directory / "nested" / "data.bin"
        data.write_bytes(b"x" * 65536)
        link = directory / "link.bin"
        os.symlink(data, link)
        self.assertEqual(disk_report.path_bytes(directory),
                         disk_report.path_bytes(data))
        self.assertEqual(disk_report.path_bytes(link), 0)

    def test_top_entries_sorted(self):
        directory = self.root / "top"
        directory.mkdir()
        (directory / "small").write_bytes(b"x")
        (directory / "large").write_bytes(b"x" * 65536)
        entries = disk_report.top_entries(directory, 2)
        self.assertEqual([item["name"] for item in entries],
                         ["large", "small"])
        os.symlink(directory / "large", directory / "link")
        names = [item["name"] for item in disk_report.top_entries(directory, 5)]
        self.assertNotIn("link", names)

    def make_args(self, **overrides):
        values = {
            "scratch": self.root / "scratch",
            "build": self.root / "build",
            "cache": self.root / "cache",
            "rescue": self.root / "rescue",
            "scratch_budget_mb": 64,
            "build_budget_mb": 64,
            "cache_budget_mb": 64,
            "rescue_budget_mb": 64,
            "top": 5,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def test_collect_and_budget(self):
        for name in ("scratch", "build", "cache", "rescue"):
            (self.root / name).mkdir()
            (self.root / name / "file.bin").write_bytes(b"x" * 128)
        report = disk_report.collect(self.make_args())
        self.assertGreater(report["total_bytes"], 0)
        self.assertEqual(report["over_budget"], [])
        self.assertFalse(report["scratch"]["over"])

    def test_main_json_and_strict_budget(self):
        (self.root / "scratch").mkdir()
        (self.root / "scratch" / "file.bin").write_bytes(b"x" * 4096)
        output = self.root / "report.json"
        code = disk_report.main([
            "--scratch", str(self.root / "scratch"),
            "--build", str(self.root / "build"),
            "--cache", str(self.root / "cache"),
            "--rescue", str(self.root / "rescue"),
            "--scratch-budget-mb", "64",
            "--build-budget-mb", "64",
            "--cache-budget-mb", "64",
            "--rescue-budget-mb", "64",
            "--json", str(output),
        ])
        self.assertEqual(code, 0)
        data = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], 1)
        self.assertGreater(data["scratch"]["bytes"], 0)
        self.assertIn("top", data["scratch"])
        code = disk_report.main([
            "--scratch", str(self.root / "scratch"),
            "--build", str(self.root / "build"),
            "--cache", str(self.root / "cache"),
            "--rescue", str(self.root / "rescue"),
            "--scratch-budget-mb", "0",
            "--build-budget-mb", "64",
            "--cache-budget-mb", "64",
            "--rescue-budget-mb", "64",
            "--strict",
        ])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
