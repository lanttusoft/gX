#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I178 — pin RAM-backed tooling paths and no-op save behavior.
"""Contract tests for the gX tooling write-wear pass."""

import os
import unittest
from pathlib import Path
from unittest import mock

import gx_paths


ROOT = Path(__file__).resolve().parent.parent
AUDIT = (ROOT / "scripts/audit_common.py").read_text()
CACHE = (ROOT / "scripts/audit_cache.py").read_text()
DISK = (ROOT / "scripts/disk_report.py").read_text()
SHADER_CACHE_CHECK = (ROOT / "scripts/shader_cache_check.py").read_text()
JSON_IMPL = (ROOT / "src/common/marshal/json_impl.c").read_text()
EDITOR_HOST = (ROOT / "src/tools/editor_host.cpp").read_text()
SHADER = (ROOT / "src/wrappers/shader.c").read_text()
LOG = (ROOT / "src/common/log.c").read_text()
BUILD = (ROOT / "build.sh").read_text()


class PathSelectionTests(unittest.TestCase):
    def test_environment_overrides_win(self):
        with mock.patch.dict(os.environ, {"GX_SCRATCH": "/tmp/scratch-test"}):
            self.assertEqual(gx_paths.scratch_root(),
                             Path("/tmp/scratch-test"))
        with mock.patch.dict(os.environ, {"GX_CACHE_ROOT": "/tmp/cache-test"}):
            self.assertEqual(gx_paths.cache_root(), Path("/tmp/cache-test"))
        with mock.patch.dict(os.environ,
                             {"GX_SHADER_CACHE_DIR": "/tmp/shader-test"}):
            self.assertEqual(gx_paths.shader_cache(),
                             Path("/tmp/shader-test"))

    def test_defaults_are_nonempty(self):
        self.assertTrue(gx_paths.scratch_root())
        self.assertTrue(gx_paths.cache_root())
        self.assertTrue(gx_paths.shader_cache())


class SourceContractTests(unittest.TestCase):
    def test_audit_helpers_use_shared_paths(self):
        self.assertIn("import gx_paths", AUDIT)
        self.assertIn("SCRATCH = gx_paths.scratch_root()", AUDIT)
        self.assertIn("SHADER_CACHE = gx_paths.shader_cache()", AUDIT)
        self.assertIn('result.setdefault("GX_SHADER_CACHE_DIR"', AUDIT)
        self.assertIn("SHADER_CACHE.mkdir(parents=True, exist_ok=True)", AUDIT)
        self.assertIn("import gx_paths", DISK)
        self.assertIn("DEFAULT_CACHE = gx_paths.shader_cache()", DISK)

    def test_saves_are_noop_when_unchanged(self):
        self.assertIn("json_file_equals", JSON_IMPL)
        self.assertIn("if (json_file_equals(filename, str, len)) return 0;",
                      JSON_IMPL)
        self.assertIn("if path.read_text() == text:", CACHE)
        self.assertIn('open(lock_path, "a")', CACHE)

    def test_disposable_state_uses_runtime_paths(self):
        self.assertIn("GX_SHADER_CACHE_DIR", SHADER)
        self.assertIn("GX_SHADER_CACHE_DIR", SHADER_CACHE_CHECK)
        self.assertIn("CACHE_DIR = OUT / \"cache\"", SHADER_CACHE_CHECK)

    def test_noop_build_skips_cmake_reconfigure(self):
        self.assertIn("GX_CONFIG_STAMP", BUILD)
        self.assertIn("GX_CONFIG_HASH", BUILD)
        self.assertIn("Build configure cache hit", BUILD)
        self.assertIn("cmake --build", BUILD)

    def test_log_buffering_is_opt_in_and_flushed(self):
        self.assertIn("GX_LOG_FILE_BUFFERED", LOG)
        self.assertIn("gX_LogFileBuffered", LOG)
        self.assertIn("atexit(gX_Log_CloseFile)", LOG)
        self.assertIn("GX_LOG_FILE_BUFFERED", (ROOT / "scripts/debug_check.py").read_text())
        self.assertIn("gX_LogFileBuffered\n        && logTypePrint >= gX_LOG_WARNING",
                      LOG)

    def test_editor_layout_is_compare_before_write(self):
        self.assertIn("SaveIniSettingsToMemory", EDITOR_HOST)
        self.assertIn("host_layout_matches", EDITOR_HOST)
        self.assertIn("if (host_layout_matches((const char *)path, hash)) return;",
                      EDITOR_HOST)


if __name__ == "__main__":
    unittest.main()
