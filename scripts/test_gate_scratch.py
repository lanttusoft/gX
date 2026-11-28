#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I123 gate-scratch wrapper controls — exit propagation, success
#   cleanup, failure retention and explicit keep.

import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import audit_common as audit


FIXTURE = '''\
import os
import pathlib
import sys

root = pathlib.Path(os.environ["GX_SCRATCH"])
(root / "marker.txt").write_text("kept\\n", encoding="utf-8")
sys.exit(int(sys.argv[1]))
'''


class GateScratchTests(unittest.TestCase):
    def setUp(self):
        audit.SCRATCH.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(
            prefix="gx_gate_scratch_test_", dir=audit.SCRATCH)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.fixture = self.root / "fixture.py"
        self.fixture.write_text(FIXTURE, encoding="utf-8")

    def run_wrapper(self, *extra):
        command = [sys.executable, str(audit.ROOT / "scripts/gate_scratch.py"),
                   "--name", "test-gate", "--root", str(self.root)]
        command.extend(extra)
        return subprocess.run(command, cwd=str(audit.ROOT), text=True,
                              stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=60)

    def test_success_cleans_scratch(self):
        result = self.run_wrapper("--", sys.executable, str(self.fixture), "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.root.glob("run_*")), [])

    def test_failure_keeps_and_propagates_exit(self):
        result = self.run_wrapper("--", sys.executable, str(self.fixture), "7")
        self.assertEqual(result.returncode, 7)
        runs = list(self.root.glob("run_*"))
        self.assertEqual(len(runs), 1)
        self.assertTrue((runs[0] / "marker.txt").is_file())
        self.assertIn("EVIDENCE", result.stderr)

    def test_keep_evidence_keeps_success(self):
        result = self.run_wrapper("--keep-evidence", "--",
                                  sys.executable, str(self.fixture), "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(list(self.root.glob("run_*"))), 1)

    def test_missing_command_is_rejected(self):
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 2)
        self.assertIn("no command", result.stderr)


if __name__ == "__main__":
    unittest.main()
