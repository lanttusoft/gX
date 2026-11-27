#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I177 — display-free contract for the recursive asset scanner guard.
"""Pin symlink-directory skipping in both recursive directory walks."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
RCORE = (ROOT / "external/raylib/src/rcore.c").read_text()
WRAPPER = (ROOT / "src/wrappers/file.c").read_text()
TESTS = (ROOT / "src/main_tests.c").read_text()
GUEST_DOC = (ROOT / "docs/guest_assets.md").read_text()


class AssetSymlinkLoopContract(unittest.TestCase):
    def test_both_recursive_walks_skip_symlink_dirs(self):
        self.assertIn("IsPathSymlink", RCORE)
        self.assertIn("S_ISLNK", RCORE)
        self.assertEqual(RCORE.count(
            "if (scanSubdirs && !IsPathSymlink(path))"), 2)

    def test_regression_is_wired(self):
        self.assertIn("gX_File_Directory_CountRecursive", WRAPPER)
        self.assertIn("gX_Tests_DirectoryLoopGuard", TESTS)
        self.assertIn("gX_File_Directory_CountRecursive", TESTS)
        self.assertIn("directory symlink loop guard", TESTS)
        self.assertIn("symlinked", GUEST_DOC.lower())


if __name__ == "__main__":
    unittest.main()
