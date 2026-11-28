#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I123 scratch-run controls — success cleanup, failure retention,
#   explicit/env keep and pre-existing-root safety.

import contextlib
import io
import os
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


if __name__ == "__main__":
    unittest.main()
