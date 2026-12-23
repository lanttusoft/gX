#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: focused regressions for the source-input audit cache (AUD-06).
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import audit_cache
import audit_common


class BuildInputDigestTests(unittest.TestCase):
    def make_root(self, directory):
        root = Path(directory)
        (root / "src").mkdir()
        (root / "src" / "main.c").write_text("int main(void) { return 0; }\n")
        (root / "resources").mkdir()
        (root / "resources" / "texture.bin").write_text("texture-v1\n")
        (root / "scripts").mkdir()
        (root / "scripts" / "audit_common.py").write_text("# helper v1\n")
        (root / "cmake").mkdir()
        (root / "cmake" / "toolchain.cmake").write_text("# toolchain v1\n")
        (root / "CMakeLists.txt").write_text("project(gx)\n")
        (root / "build.sh").write_text("#!/bin/sh\n")
        (root / "Makefile").write_text("all:\n")
        (root / ".gitmodules").write_text("[submodule \"external/raylib\"]\n")
        (root / "patches").mkdir()
        (root / "patches" / "raylib-test.patch").write_text("patch v1\n")
        (root / "modules").mkdir()
        (root / "modules" / "lab.c").write_text("module v1\n")
        (root / "external" / "raylib" / "src").mkdir(parents=True)
        (root / "external" / "raylib" / "src" / "rmodels.c").write_text(
            "raylib model v1\n")
        (root / "build").mkdir()
        (root / "build" / "CMakeCache.txt").write_text(
            "CMAKE_BUILD_TYPE:STRING=Debug\n"
            "CMAKE_C_FLAGS:STRING=-O0 -g\n"
            "CMAKE_C_COMPILER:FILEPATH=/usr/bin/cc\n")
        return root

    def digest(self, root, binary=None):
        return audit_cache.build_input_digest(root, binary=binary, use_cache=False)

    def test_unchanged_inputs_reuse_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            self.assertEqual(self.digest(root), self.digest(root))

    def test_source_change_invalidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            before = self.digest(root)
            (root / "src" / "main.c").write_text("int main(void) { return 1; }\n")
            self.assertNotEqual(before, self.digest(root))

    def test_resource_change_invalidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            before = self.digest(root)
            (root / "resources" / "texture.bin").write_text("texture-v2\n")
            self.assertNotEqual(before, self.digest(root))

    def test_build_profile_change_invalidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            before = self.digest(root)
            (root / "build" / "CMakeCache.txt").write_text(
                "CMAKE_BUILD_TYPE:STRING=Release\n"
                "CMAKE_C_FLAGS:STRING=-O3\n"
                "CMAKE_C_COMPILER:FILEPATH=/usr/bin/cc\n")
            self.assertNotEqual(before, self.digest(root))

    def test_helper_change_invalidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            before = self.digest(root)
            (root / "scripts" / "audit_common.py").write_text("# helper v2\n")
            self.assertNotEqual(before, self.digest(root))

    def test_build_wrapper_change_invalidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            before = self.digest(root)
            (root / "build.sh").write_text("#!/bin/sh\nset -e\n")
            self.assertNotEqual(before, self.digest(root))

    def test_patch_change_invalidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            before = self.digest(root)
            (root / "patches" / "raylib-test.patch").write_text("patch v2\n")
            self.assertNotEqual(before, self.digest(root))

    def test_module_change_invalidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            before = self.digest(root)
            (root / "modules" / "lab.c").write_text("module v2\n")
            self.assertNotEqual(before, self.digest(root))

    def test_raylib_source_change_invalidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            before = self.digest(root)
            (root / "external" / "raylib" / "src" / "rmodels.c").write_text(
                "raylib model v2\n")
            self.assertNotEqual(before, self.digest(root))

    def test_manifest_build_inputs_drive_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            (root / "custom").mkdir()
            (root / "custom" / "input.bin").write_text("custom v1\n")
            (root / "gates.toml").write_text(
                '[defaults]\nbuild_inputs = ["custom/"]\n', encoding="utf-8")
            before = self.digest(root)
            (root / "custom" / "input.bin").write_text("custom v2\n")
            self.assertNotEqual(before, self.digest(root))
            before = self.digest(root)
            (root / "src" / "main.c").write_text("int main(void) { return 2; }\n")
            self.assertEqual(before, self.digest(root))

    def test_custom_binary_profile_invalidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            build = root / "build" / "gl-level33"
            build.mkdir()
            binary = build / "gX_build"
            binary.write_text("binary\n")
            (build / "CMakeCache.txt").write_text(
                "CMAKE_BUILD_TYPE:STRING=Release\n"
                "CMAKE_C_FLAGS:STRING=-O3\n")
            before = self.digest(root, binary=binary)
            (build / "CMakeCache.txt").write_text(
                "CMAKE_BUILD_TYPE:STRING=Debug\n"
                "CMAKE_C_FLAGS:STRING=-O0\n")
            self.assertNotEqual(before, self.digest(root, binary=binary))


#ai: GX-I195 — summary provenance records settings bytes and allowlisted env.
class ProvenanceTests(unittest.TestCase):
    def test_settings_seed_digest_tracks_content_and_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text('{"consolePRISM1": 0}\n', encoding="utf-8")
            first = audit_cache.settings_seed_digest(
                {"GX_SETTINGS_PATH": str(path)})
            path.write_text('{"consolePRISM1": 1}\n', encoding="utf-8")
            second = audit_cache.settings_seed_digest(
                {"GX_SETTINGS_PATH": str(path)})
            self.assertNotEqual(first, second)
            self.assertEqual(audit_cache.settings_seed_digest({}), "unset")
            self.assertEqual(audit_cache.settings_seed_digest(
                {"GX_SETTINGS_PATH": str(path) + ".missing"}), "missing")

    def test_published_environment_is_a_literal_allowlist(self):
        resolved = audit_cache.published_environment({
            "GX_SHOT_FRAME": "120", "DISPLAY": ":1",
            "AUDIT_JOBS": "4", "HOME": "/home/user",
            "GX_SECRET_TOKEN": "private",
        })
        self.assertEqual(resolved, {"GX_SHOT_FRAME": "120", "DISPLAY": ":1"})
        self.assertNotIn("GX_SECRET_TOKEN", resolved)


class CapturePoolFingerprintTests(unittest.TestCase):
    def test_source_digest_drives_the_capture_fingerprint(self):
        with mock.patch.object(audit_cache, "build_input_digest",
                               return_value="inputs-a"):
            first = audit_common._fingerprint(
                "--gfx", {}, 1024, 768, 60, 10)
        with mock.patch.object(audit_cache, "build_input_digest",
                               return_value="inputs-b"):
            second = audit_common._fingerprint(
                "--gfx", {}, 1024, 768, 60, 10)
        self.assertNotEqual(first, second)


class GateKeyTests(unittest.TestCase):
    def make_script(self, directory):
        path = Path(directory) / "gate.py"
        path.write_text("# gate v1\n")
        return path

    def test_gate_args_change_key(self):
        with tempfile.TemporaryDirectory() as directory:
            script = self.make_script(directory)
            quick = audit_cache.gate_key("base", script, ["--quick"], {})
            full = audit_cache.gate_key("base", script, ["--full"], {})
            self.assertNotEqual(quick, full)

    def test_gate_environment_changes_key(self):
        with tempfile.TemporaryDirectory() as directory:
            script = self.make_script(directory)
            base = audit_cache.gate_key(
                "base", script, (), {"GX_AUDIT_FULLSIZE": "0", "DISPLAY": ":1"})
            size = audit_cache.gate_key(
                "base", script, (), {"GX_AUDIT_FULLSIZE": "1", "DISPLAY": ":1"})
            display = audit_cache.gate_key(
                "base", script, (), {"GX_AUDIT_FULLSIZE": "0", "DISPLAY": ":2"})
            self.assertNotEqual(base, size)
            self.assertNotEqual(base, display)

    #ai: GX-I195 — an effective capture setting or backend override changes
    #   the gate key; per-run screenshot paths still do not.
    def test_capture_frame_and_backend_change_key(self):
        with tempfile.TemporaryDirectory() as directory:
            script = self.make_script(directory)
            frame = audit_cache.gate_key(
                "base", script, (), {"GX_SHOT_FRAME": "120"})
            other_frame = audit_cache.gate_key(
                "base", script, (), {"GX_SHOT_FRAME": "100"})
            backend = audit_cache.gate_key(
                "base", script, (), {"GALLIUM_DRIVER": "llvmpipe"})
            other_backend = audit_cache.gate_key(
                "base", script, (), {"GALLIUM_DRIVER": "radeonsi"})
            self.assertNotEqual(frame, other_frame)
            self.assertNotEqual(backend, other_backend)

    def test_settings_content_changes_key(self):
        with tempfile.TemporaryDirectory() as directory:
            script = self.make_script(directory)
            settings = Path(directory) / "settings.json"
            settings.write_text('{"consolePRISM1": 0}\n', encoding="utf-8")
            before = audit_cache.gate_key(
                "base", script, (), {"GX_SETTINGS_PATH": str(settings)})
            settings.write_text('{"consolePRISM1": 1}\n', encoding="utf-8")
            after = audit_cache.gate_key(
                "base", script, (), {"GX_SETTINGS_PATH": str(settings)})
            self.assertNotEqual(before, after)

    def test_screenshot_directory_stays_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            script = self.make_script(directory)
            first = audit_cache.gate_key(
                "base", script, (), {"GX_SCREENSHOT_DIR": "/a"})
            second = audit_cache.gate_key(
                "base", script, (), {"GX_SCREENSHOT_DIR": "/b"})
            self.assertEqual(first, second)

    def test_scheduler_and_unrelated_environment_do_not_change_key(self):
        with tempfile.TemporaryDirectory() as directory:
            script = self.make_script(directory)
            first = audit_cache.gate_key(
                "base", script, (), {"AUDIT_JOBS": "1", "HOME": "/a",
                                     "AUDIT_CACHE": "1"})
            second = audit_cache.gate_key(
                "base", script, (), {"AUDIT_JOBS": "8", "HOME": "/b",
                                     "AUDIT_CACHE": "0"})
            self.assertEqual(first, second)

    def test_store_and_lookup_are_per_key(self):
        cache = {"version": audit_cache.CACHE_VERSION, "gates": {}}
        audit_cache.store(cache, "gate", "key-a", 1.0, "PASS",
                          "gate.py")
        self.assertIsNotNone(audit_cache.lookup(cache, "gate", "key-a"))
        self.assertIsNone(audit_cache.lookup(cache, "gate", "key-b"))

    def test_cache_path_honors_shared_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ,
                                 {"AUDIT_CACHE_DIR": directory}):
                expected = Path(directory).resolve() / ".audit_cache.json"
                self.assertEqual(audit_cache.cache_path(), expected)

    def test_shared_save_merges_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ,
                                 {"AUDIT_CACHE_DIR": directory}):
                first = {"version": audit_cache.CACHE_VERSION, "gates": {
                    "gate": {"key-a": {"key": "key-a", "ok": True,
                                       "seconds": 1.0, "verdict": "PASS",
                                       "script": "gate.py"}}}}
                second = {"version": audit_cache.CACHE_VERSION, "gates": {
                    "gate": {"key-b": {"key": "key-b", "ok": True,
                                       "seconds": 2.0, "verdict": "PASS",
                                       "script": "gate.py"}}}}
                audit_cache.save(first)
                audit_cache.save(second)
                cache = audit_cache.load()
                self.assertEqual(
                    set(cache["gates"]["gate"]), {"key-a", "key-b"})

    def test_unchanged_save_does_not_rewrite(self):
        if os.name == "nt":
            self.skipTest("inode identity is not portable on Windows")
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ,
                                 {"AUDIT_CACHE_DIR": directory}):
                data = {"version": audit_cache.CACHE_VERSION, "gates": {
                    "gate": {"key-a": {"key": "key-a", "ok": True,
                                       "seconds": 1.0, "verdict": "PASS",
                                       "script": "gate.py"}}}}
                audit_cache.save(data)
                path = Path(directory) / ".audit_cache.json"
                before = path.stat()
                audit_cache.save(data)
                after = path.stat()
                self.assertEqual(before.st_ino, after.st_ino)
                self.assertEqual(before.st_mtime_ns, after.st_mtime_ns)

    def test_explain_reports_changed_part(self):
        with tempfile.TemporaryDirectory() as directory:
            script = self.make_script(directory)
            parts = audit_cache.gate_parts(
                "base", script, ["--quick"], {"DISPLAY": ":1"})
            key = audit_cache.key_from_parts(parts)
            cache = {"version": audit_cache.CACHE_VERSION, "gates": {}}
            audit_cache.store(cache, "gate", key, 1.0, "PASS",
                              "gate.py", parts)
            self.assertEqual(audit_cache.explain(cache, "gate", parts), "fresh")
            changed = dict(parts)
            changed["args"] = "different"
            self.assertEqual(
                audit_cache.explain(cache, "gate", changed), "args changed")
            self.assertEqual(
                audit_cache.explain({}, "gate", parts), "no cached pass")


# [ai: idea=GX-I280] corrupt cache validation, quarantine and recovery controls.
class CorruptionRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="gx_audit_cache_")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.environment = mock.patch.dict(
            os.environ, {"AUDIT_CACHE_DIR": str(self.root)})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.path = self.root / ".audit_cache.json"
        self.backup = self.root / ".audit_cache.json.corrupt"

    def entry(self, **overrides):
        entry = {
            "key": "key-a",
            "ok": True,
            "seconds": 1.25,
            "verdict": "PASS",
            "script": "gate.py",
            "when": "2026-12-23 00:00:00",
        }
        entry.update(overrides)
        return entry

    def full_entry(self):
        parts = {
            "base": "base-digest",
            "script": "script-digest",
            "args": "args-digest",
            "env": "env-digest",
            "hardware": "hardware-digest",
        }
        key = audit_cache.key_from_parts(parts)
        return key, self.entry(key=key, parts=parts)

    def payload(self, entry=None, bucket_key=None):
        if entry is None:
            entry = self.entry()
        key = bucket_key
        if key is None:
            key = entry.get("key") if isinstance(entry.get("key"), str) else ""
            key = key or "key-a"
        return json.dumps({
            "version": audit_cache.CACHE_VERSION,
            "gates": {"gate": {key: entry}},
        })

    def write_cache(self, content):
        for path in (self.path, self.backup):
            if path.exists():
                path.unlink()
        if isinstance(content, bytes):
            self.path.write_bytes(content)
        else:
            self.path.write_text(content, encoding="utf-8")

    def assert_quarantined(self, content, notice):
        self.assertIn("quarantined corrupt audit cache", notice)
        self.assertFalse(self.path.exists())
        self.assertTrue(self.backup.exists())
        if isinstance(content, bytes):
            self.assertEqual(self.backup.read_bytes(), content)
        else:
            self.assertEqual(self.backup.read_text(encoding="utf-8"),
                             content)

    def test_missing_cache_returns_empty_without_creating_files(self):
        self.assertEqual(audit_cache.load(),
                         {"version": audit_cache.CACHE_VERSION, "gates": {}})
        self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_json_load_recovers_and_quarantines_latest(self):
        empty = {"version": audit_cache.CACHE_VERSION, "gates": {}}
        self.write_cache('{"version": 6, "gates": {')
        self.assertEqual(audit_cache.load(), empty)
        self.assertEqual(self.backup.read_text(encoding="utf-8"),
                         '{"version": 6, "gates": {')
        self.path.write_text("still not json\n", encoding="utf-8")
        cache, notice = audit_cache.load_with_status()
        self.assertEqual(cache, empty)
        self.assertIn("invalid JSON", notice)
        self.assertEqual(self.backup.read_text(encoding="utf-8"),
                         "still not json\n")
        self.assertEqual(
            list(self.root.glob(".audit_cache.json.corrupt*")),
            [self.backup])

    def test_malformed_root_and_schema_are_quarantined(self):
        payloads = (
            "[]",
            "null",
            '"cache"',
            "42",
            json.dumps({"gates": {}}),
            json.dumps({"version": True, "gates": {}}),
            json.dumps({"version": "6", "gates": {}}),
            json.dumps({"version": audit_cache.CACHE_VERSION, "gates": []}),
            json.dumps({"version": audit_cache.CACHE_VERSION,
                        "gates": {"": {}}}),
            json.dumps({"version": audit_cache.CACHE_VERSION,
                        "gates": {"gate": "bad"}}),
            json.dumps({"version": audit_cache.CACHE_VERSION,
                        "gates": {"gate": {"key-a": "bad"}}}),
            b"\xff\xfe",
        )
        empty = {"version": audit_cache.CACHE_VERSION, "gates": {}}
        for payload in payloads:
            with self.subTest(payload=repr(payload)):
                self.write_cache(payload)
                cache, notice = audit_cache.load_with_status()
                self.assertEqual(cache, empty)
                self.assert_quarantined(payload, notice)

    def test_malformed_entry_fields_are_rejected(self):
        base = self.entry()
        parts = {
            "base": "base-digest",
            "script": "script-digest",
            "args": "args-digest",
            "env": "env-digest",
            "hardware": "hardware-digest",
        }
        key = audit_cache.key_from_parts(parts)
        cases = (
            ("ok string", dict(base, ok="true")),
            ("ok int", dict(base, ok=1)),
            ("ok false", dict(base, ok=False)),
            ("key mismatch", dict(base, key="other")),
            ("missing key", {k: v for k, v in base.items() if k != "key"}),
            ("missing verdict",
             {k: v for k, v in base.items() if k != "verdict"}),
            ("empty verdict", dict(base, verdict="")),
            ("bad verdict", dict(base, verdict=5)),
            ("bad script", dict(base, script=5)),
            ("empty script", dict(base, script="")),
            ("bool seconds", dict(base, seconds=True)),
            ("negative seconds", dict(base, seconds=-1)),
            ("nan seconds", dict(base, seconds=float("nan"))),
            ("bad when", dict(base, when=12)),
            ("partial parts", dict(base, parts={"base": "x"})),
            ("bad parts type", dict(base, parts=[])),
            ("parts int", dict(base, key=key,
                               parts=dict(parts, env=5))),
            ("mismatched parts", dict(base, key=key,
                                      parts=dict(parts, env="other"))),
        )
        empty = {"version": audit_cache.CACHE_VERSION, "gates": {}}
        for label, entry in cases:
            with self.subTest(label=label):
                if "key" not in entry:
                    payload = json.dumps({
                        "version": audit_cache.CACHE_VERSION,
                        "gates": {"gate": {"key-a": entry}}})
                elif label == "key mismatch":
                    payload = self.payload(entry, bucket_key="key-a")
                else:
                    payload = self.payload(entry)
                self.write_cache(payload)
                cache, notice = audit_cache.load_with_status()
                self.assertEqual(cache, empty)
                self.assert_quarantined(payload, notice)

    def test_valid_entry_with_parts_loads_cleanly(self):
        key, entry = self.full_entry()
        payload = json.dumps({
            "version": audit_cache.CACHE_VERSION,
            "gates": {"gate": {key: entry}},
        })
        self.write_cache(payload)
        cache, notice = audit_cache.load_with_status()
        self.assertEqual(notice, "")
        self.assertEqual(cache["gates"]["gate"][key], entry)
        self.assertEqual(audit_cache.lookup(cache, "gate", key), entry)

    def test_stale_version_is_ignored_then_replaced_without_quarantine(self):
        self.write_cache(json.dumps({
            "version": audit_cache.CACHE_VERSION - 1, "gates": {}}))
        cache, notice = audit_cache.load_with_status()
        self.assertEqual(cache, {"version": audit_cache.CACHE_VERSION,
                                 "gates": {}})
        self.assertEqual(notice, "ignored stale audit cache (version 5)")
        self.assertTrue(self.path.exists())
        self.assertFalse(self.backup.exists())
        data = {"version": audit_cache.CACHE_VERSION, "gates": {}}
        audit_cache.store(data, "gate", "key-a", 1.0, "PASS", "gate.py")
        notice = audit_cache.save(data)
        self.assertIn("ignored stale audit cache", notice)
        self.assertFalse(self.backup.exists())
        self.assertEqual(audit_cache.load(), data)

    def test_save_quarantines_corrupt_cache_and_writes_valid(self):
        corrupt = '{"version": 6, "gates": "broken"}'
        self.write_cache(corrupt)
        data = {"version": audit_cache.CACHE_VERSION, "gates": {}}
        audit_cache.store(data, "gate", "key-a", 1.0, "PASS", "gate.py")
        notice = audit_cache.save(data)
        self.assertIn("quarantined corrupt audit cache", notice)
        self.assertEqual(self.backup.read_text(encoding="utf-8"), corrupt)
        self.assertEqual(audit_cache.load(), data)

    def test_save_ignores_malformed_source_entries(self):
        data = {"version": audit_cache.CACHE_VERSION, "gates": {}}
        audit_cache.store(data, "gate", "key-a", 1.0, "PASS", "gate.py")
        data["gates"]["bad"] = {"key": "bad", "ok": True}
        data["gates"]["gate"]["bad-key"] = {"ok": 1}
        data["gates"]["gate"]["partial"] = {
            "key": "partial", "ok": True, "verdict": "PASS",
            "script": "gate.py", "seconds": 1.0,
            "parts": {"base": "only"},
        }
        audit_cache.save(data)
        loaded = audit_cache.load()
        self.assertEqual(set(loaded["gates"]), {"gate"})
        self.assertEqual(set(loaded["gates"]["gate"]), {"key-a"})

    def test_malformed_entries_never_lookup_or_explain(self):
        cache = {
            "version": audit_cache.CACHE_VERSION,
            "gates": {"gate": {
                "key-a": {"key": "key-a", "ok": 1, "verdict": "PASS",
                          "script": "gate.py", "seconds": 1.0},
                "key-b": {"key": "wrong", "ok": True, "verdict": "PASS",
                          "script": "gate.py", "seconds": 1.0},
                "key-c": {"key": "key-c", "ok": True, "verdict": "PASS",
                          "script": "gate.py", "seconds": 1.0,
                          "parts": {"base": "only"}},
                "key-d": "not-an-entry",
            }},
        }
        for key in ("key-a", "key-b", "key-c", "key-d"):
            self.assertIsNone(audit_cache.lookup(cache, "gate", key))
        script = self.root / "gate.py"
        script.write_text("# gate\n", encoding="utf-8")
        parts = audit_cache.gate_parts("base", script, (), {})
        self.assertEqual(audit_cache.explain(cache, "gate", parts),
                         "no cached pass")
        self.assertIsNone(audit_cache.lookup([], "gate", "key-a"))
        self.assertEqual(audit_cache.explain({"gates": []}, "gate", parts),
                         "no cached pass")

    def test_show_quarantines_corrupt_cache_and_warns(self):
        corrupt = "not json\n"
        self.write_cache(corrupt)
        output = io.StringIO()
        error = io.StringIO()
        with mock.patch.object(audit_cache, "base_digest",
                               return_value="base"), \
                mock.patch.object(audit_cache, "hardware_digest",
                                  return_value="hardware"), \
                mock.patch.object(sys, "argv",
                                  ["audit_cache.py", "--show"]), \
                redirect_stdout(output), redirect_stderr(error):
            self.assertEqual(audit_cache.main(), 0)
        self.assertIn("AUDIT_CACHE: quarantined corrupt audit cache",
                      error.getvalue())
        self.assertIn("audit cache: 0/0 fresh", output.getvalue())
        self.assert_quarantined(corrupt, error.getvalue())

    def test_unreadable_path_and_write_failure_warn_without_raising(self):
        self.path.mkdir()
        cache, notice = audit_cache.load_with_status()
        self.assertEqual(cache, {"version": audit_cache.CACHE_VERSION,
                                 "gates": {}})
        self.assertIn("ignored unreadable audit cache", notice)
        self.assertFalse(self.backup.exists())
        data = {"version": audit_cache.CACHE_VERSION, "gates": {}}
        audit_cache.store(data, "gate", "key-a", 1.0, "PASS", "gate.py")
        warning = audit_cache.save(data)
        self.assertIn("ignored unreadable audit cache", warning)
        self.assertIn("write failed", warning)
        self.assertEqual(
            list(self.root.glob(".audit_cache.json.tmp.*")), [])
        self.assertTrue(self.path.is_dir())

    def test_clear_removes_cache_quarantine_lock_and_temp(self):
        for name in (".audit_cache.json", ".audit_cache.json.corrupt",
                     ".audit_cache.json.lock",
                     ".audit_cache.json.tmp.123"):
            (self.root / name).write_text("x", encoding="utf-8")
        audit_cache.clear()
        for name in (".audit_cache.json", ".audit_cache.json.corrupt",
                     ".audit_cache.json.lock",
                     ".audit_cache.json.tmp.123"):
            self.assertFalse((self.root / name).exists())


if __name__ == "__main__":
    unittest.main()
