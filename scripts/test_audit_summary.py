#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: M4 — the summary runner may retry a parallel failure once, never twice,
#   and must keep the first verdict and duration in the report.
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

import audit_cache
import audit_summary
import gate_manifest
import gate_receipt


GATE = '''\
import pathlib
import sys

counter = pathlib.Path(sys.argv[1])
fail_before = int(sys.argv[2])
attempt = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(attempt))
ok = attempt > fail_before
print(f"TEST_GATE: {'PASS' if ok else 'FAIL'} attempt={attempt}")
raise SystemExit(0 if ok else 1)
'''


#ai: GX-I199 — a later row PASS must not hide the final gate failure.
class VerdictLineTests(unittest.TestCase):
    def test_failure_line_wins_over_later_pass(self):
        output = ("  row one PASS\n"
                  "  row two FAIL\n"
                  "  snapshot PASS\n"
                  "GFX_BIJECTION_CHECK: FAIL — row two residue\n")
        self.assertIn("FAIL", audit_summary.verdict_line(output))
        self.assertIn("row two residue", audit_summary.verdict_line(output))

    def test_pass_line_is_used_without_failure(self):
        output = "row one PASS\nGFX_CHECK: PASS\n"
        self.assertEqual(audit_summary.verdict_line(output),
                         "GFX_CHECK: PASS")


class ManifestRequiredTests(unittest.TestCase):
    def test_missing_default_manifest_is_not_a_fallback(self):
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "gates.toml"
            with patch.object(gate_manifest, "MANIFEST_PATH", missing):
                with patch.object(sys, "argv", [
                        "audit_summary.py", "--only", "keep", "--no-cache"]):
                    self.assertEqual(audit_summary.main(), 1)

    def test_explicit_missing_manifest_still_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "gates.toml"
            with self.assertRaises(RuntimeError):
                audit_summary.load_gates(missing)


#ai: L1 — an explicitly empty --only selection must not be a green 0/0 run.
class EmptySelectionTests(unittest.TestCase):
    def test_empty_only_is_rejected(self):
        for selection in (",", " , "):
            with self.subTest(selection=selection):
                result = subprocess.run(
                    [sys.executable,
                     str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
                     "--only", selection, "--no-cache"],
                    cwd=gate_manifest.ROOT, text=True,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=30)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("at least one gate name", result.stdout)
                self.assertNotIn("AUDIT_SUMMARY: PASS", result.stdout)


class ExcludeSelectionTests(unittest.TestCase):
    GATE = '''\
import pathlib
import sys

pathlib.Path(sys.argv[1]).write_text("ran", encoding="utf-8")
print("EXCLUDE_GATE: PASS")
'''

    def test_exclude_skips_only_the_named_gate(self):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the runner fixture")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "exclude_gate.py"
        script.write_text(self.GATE, encoding="utf-8")
        keep = root / "keep.txt"
        drop = root / "drop.txt"
        relative = os.path.relpath(script, gate_manifest.ROOT / "scripts")
        manifest = root / "gates.toml"
        manifest.write_text(textwrap.dedent(f'''\
            [defaults]
            timeout = 30

            [groups.content]
            inputs = ["docs/"]

            [gate.keep]
            script = {json.dumps(relative)}
            args = [{json.dumps(str(keep))}]
            tier = "full"
            group = "content"

            [gate.drop]
            script = {json.dumps(relative)}
            args = [{json.dumps(str(drop))}]
            tier = "full"
            group = "content"
            '''), encoding="utf-8")
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(root / "scratch")
        result = subprocess.run(
            [sys.executable,
             str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
             "--manifest", str(manifest), "--only", "keep,drop",
             "--exclude", "drop", "--no-cache"],
            cwd=gate_manifest.ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(keep.is_file(), result.stdout)
        self.assertFalse(drop.is_file(), result.stdout)
        self.assertIn("1 gates", result.stdout)
        self.assertIn("1 excluded", result.stdout)


# [ai: idea=GX-I280] corrupt developer cache must recover, re-run and cache again.
class CacheRecoveryTests(unittest.TestCase):
    GATE = '''\
import pathlib
import sys

counter = pathlib.Path(sys.argv[1])
attempt = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(attempt))
print("CACHE_GATE: PASS")
'''

    def test_corrupt_shared_cache_is_quarantined_repaired_and_reused(self):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the cache fixture")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "cache_gate.py"
        script.write_text(self.GATE, encoding="utf-8")
        counter = root / "counter.txt"
        report = root / "report.json"
        cache = root / "cache"
        cache.mkdir()
        cache_path = cache / ".audit_cache.json"
        corrupt = '["not", "a", "cache"]'
        cache_path.write_text(corrupt, encoding="utf-8")
        backup = cache / ".audit_cache.json.corrupt"
        relative = os.path.relpath(script, gate_manifest.ROOT / "scripts")
        manifest = root / "gates.toml"
        manifest.write_text(textwrap.dedent(f'''\
            [defaults]
            timeout = 30
            cache = "content"

            [groups.content]
            inputs = ["docs/"]

            [gate.cachegate]
            script = {json.dumps(relative)}
            args = [{json.dumps(str(counter))}]
            tier = "full"
            group = "content"
            '''), encoding="utf-8")
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(root / "scratch")
        environment["AUDIT_CACHE"] = "1"
        environment["AUDIT_CACHE_DIR"] = str(cache)
        command = [sys.executable,
                   str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
                   "--manifest", str(manifest), "--only", "cachegate",
                   "--json", str(report)]
        first = subprocess.run(
            command, cwd=gate_manifest.ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual(first.returncode, 0, first.stdout)
        self.assertIn("AUDIT_CACHE: quarantined corrupt audit cache",
                      first.stdout)
        self.assertEqual(counter.read_text(encoding="utf-8"), "1")
        self.assertEqual(backup.read_text(encoding="utf-8"), corrupt)
        first_record = json.loads(report.read_text())["gates"][0]
        self.assertEqual(first_record["status"], "PASS")
        self.assertFalse(first_record.get("cached"))
        repaired = json.loads(cache_path.read_text(encoding="utf-8"))
        self.assertEqual(repaired["version"], audit_cache.CACHE_VERSION)
        self.assertEqual(len(repaired["gates"]["cachegate"]), 1)
        second = subprocess.run(
            command, cwd=gate_manifest.ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual(second.returncode, 0, second.stdout)
        self.assertEqual(counter.read_text(encoding="utf-8"), "1")
        second_record = json.loads(report.read_text())["gates"][0]
        self.assertTrue(second_record.get("cached"))
        self.assertEqual(second_record["status"], "PASS")
        self.assertIn("1 cached", second.stdout)
        self.assertEqual(backup.read_text(encoding="utf-8"), corrupt)
        self.assertEqual(
            list(cache.glob(".audit_cache.json.corrupt*")), [backup])


#ai: GX-I288 — cache keys must invalidate when a gate's declared manifest
#   input or shared harness file changes outside the shared build roots.
class ManifestInputCacheTests(unittest.TestCase):
    GATE = '''\
import pathlib
import sys

counter = pathlib.Path(sys.argv[1])
attempt = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(attempt))
print("INPUT_CACHE_GATE: PASS")
'''

    def run_fixture(self, *, shared=False):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the cache fixture")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "input_cache_gate.py"
        script.write_text(self.GATE, encoding="utf-8")
        counter = root / "counter.txt"
        report = root / "report.json"
        cache = root / "cache"
        watched = root / ("shared_harness.txt" if shared else "extra_input.txt")
        watched.write_text("v1\n", encoding="utf-8")
        relative_script = os.path.relpath(
            script, gate_manifest.ROOT / "scripts")
        relative_watched = os.path.relpath(watched, gate_manifest.ROOT)
        shared_block = ""
        if shared:
            shared_block = (
                "[shared]\n"
                f"files = [{json.dumps(relative_watched)}]\n\n")
            gate_inputs = "[]"
        else:
            gate_inputs = f"[{json.dumps(relative_watched)}]"
        manifest = root / "gates.toml"
        manifest.write_text(textwrap.dedent(f'''\
            [defaults]
            timeout = 30
            cache = "content"

            {shared_block}[groups.content]
            inputs = []

            [gate.cachegate]
            script = {json.dumps(relative_script)}
            args = [{json.dumps(str(counter))}]
            inputs = {gate_inputs}
            tier = "full"
            group = "content"
            '''), encoding="utf-8")
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(root / "scratch")
        environment["AUDIT_CACHE"] = "1"
        environment["AUDIT_CACHE_DIR"] = str(cache)
        command = [sys.executable,
                   str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
                   "--manifest", str(manifest), "--only", "cachegate",
                   "--json", str(report)]

        def run_once():
            result = subprocess.run(
                command, cwd=gate_manifest.ROOT, env=environment, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout)
            record = json.loads(report.read_text())["gates"][0]
            attempts = int(counter.read_text(encoding="utf-8"))
            return result, record, attempts

        return run_once, watched

    def test_declared_gate_input_change_invalidates_cached_pass(self):
        run_once, watched = self.run_fixture(shared=False)
        _result, first, attempts = run_once()
        self.assertEqual(attempts, 1)
        self.assertFalse(first.get("cached"))
        _result, second, attempts = run_once()
        self.assertEqual(attempts, 1)
        self.assertTrue(second.get("cached"))
        watched.write_text("v2\n", encoding="utf-8")
        _result, third, attempts = run_once()
        self.assertEqual(attempts, 2)
        self.assertFalse(third.get("cached"))
        self.assertNotEqual(first["cache_key"], third["cache_key"])
        _result, fourth, attempts = run_once()
        self.assertEqual(attempts, 2)
        self.assertTrue(fourth.get("cached"))

    def test_shared_harness_change_invalidates_cached_pass(self):
        run_once, watched = self.run_fixture(shared=True)
        _result, first, attempts = run_once()
        self.assertEqual(attempts, 1)
        self.assertFalse(first.get("cached"))
        _result, second, attempts = run_once()
        self.assertEqual(attempts, 1)
        self.assertTrue(second.get("cached"))
        watched.write_text("v2\n", encoding="utf-8")
        _result, third, attempts = run_once()
        self.assertEqual(attempts, 2)
        self.assertFalse(third.get("cached"))
        self.assertNotEqual(first["cache_key"], third["cache_key"])


#ai: GX-I198 — a zero-exit SKIP is unavailable work, not a cacheable pass.
class SkipPolicyTests(unittest.TestCase):
    GATE = """import sys
print("SKIP_GATE: SKIP — optional dependency unavailable")
raise SystemExit(0)
"""

    def test_skip_is_reported_and_not_cached(self):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the runner fixture")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "skip_gate.py"
        script.write_text(self.GATE, encoding="utf-8")
        report = root / "report.json"
        cache = root / "cache"
        relative = os.path.relpath(script, gate_manifest.ROOT / "scripts")
        manifest = root / "gates.toml"
        manifest.write_text(textwrap.dedent(f"""\
            [defaults]
            timeout = 30
            cache = "content"

            [groups.content]
            inputs = ["docs/"]

            [gate.skipgate]
            script = {json.dumps(relative)}
            tier = "full"
            group = "content"
            """), encoding="utf-8")
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(root / "scratch")
        environment["AUDIT_CACHE_DIR"] = str(cache)
        result = subprocess.run(
            [sys.executable,
             str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
             "--manifest", str(manifest), "--only", "skipgate",
             "--json", str(report)],
            cwd=gate_manifest.ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        data = json.loads(report.read_text()) if report.is_file() else {}
        record = data.get("gates", [{}])[0]
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(record.get("status"), "SKIP")
        self.assertFalse(record.get("ok"))
        self.assertFalse(record.get("cached"))
        cache_path = cache / ".audit_cache.json"
        cache_data = (json.loads(cache_path.read_text())
                      if cache_path.is_file() else {})
        self.assertEqual(cache_data.get("gates", {}).get("skipgate", {}), {})
        self.assertIn("skipped 1", result.stdout)


class RetryPolicyTests(unittest.TestCase):
    def run_summary(self, fail_before, retries=None, cache=False):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the runner fixture")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "flaky.py"
        script.write_text(GATE, encoding="utf-8")
        counter = root / "counter.txt"
        report = root / "report.json"
        relative = os.path.relpath(script, gate_manifest.ROOT / "scripts")
        manifest = root / "gates.toml"
        retry_line = (f"            retries = {retries}\n"
                      if retries is not None else "")
        manifest.write_text(textwrap.dedent(f'''\
            [defaults]
            timeout = 30

            [groups.content]
            inputs = ["docs/"]

            [gate.flaky]
            script = {json.dumps(relative)}
            args = [{json.dumps(str(counter))}, "{fail_before}"]
            tier = "full"
            group = "content"
            {retry_line}'''), encoding="utf-8")
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(root / "scratch")
        environment["AUDIT_CACHE_DIR"] = str(root / "cache")
        command = [sys.executable,
                   str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
                   "--manifest", str(manifest), "--only", "flaky",
                   "--jobs", "2", "--json", str(report),
                   "--receipt", str(root / "receipt.json")]
        if not cache:
            command.append("--no-cache")
        result = subprocess.run(
            command, cwd=gate_manifest.ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        attempts = int(counter.read_text())
        self.last_root = root
        data = json.loads(report.read_text()) if report.is_file() else {}
        path = root / "receipt.json"
        self.last_receipt = (json.loads(path.read_text())
                             if path.is_file() else {})
        self.assertEqual(
            list((root / "scratch").glob("gx_gate_*")), [],
            result.stdout)
        return result, attempts, data.get("gates", [{}])[0]

    def test_one_retry_succeeds_and_records_first_verdict(self):
        result, attempts, record = self.run_summary(1)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(attempts, 2)
        self.assertTrue(record["retried"])
        self.assertIn("FAIL", record["first_verdict"])
        self.assertIn("first_seconds", record)
        self.assertIn("sequential retry", record["verdict"])
        self.assertTrue(gate_receipt.verify_strict(self.last_receipt))

    def test_two_failures_do_not_get_a_third_attempt(self):
        result, attempts, record = self.run_summary(2)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(attempts, 2)
        self.assertTrue(record["retried"])
        self.assertFalse(record["ok"])
        self.assertIn("FAIL", record["first_verdict"])
        self.assertIn("AUDIT_SUMMARY: FAIL", result.stdout)

    def test_zero_retry_budget_skips_retry(self):
        result, attempts, record = self.run_summary(1, retries=0)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(attempts, 1)
        self.assertFalse(record.get("retried", False))
        self.assertEqual(record.get("retry_skipped"), "manifest retries=0")

    def test_retry_pass_is_not_cached(self):
        result, attempts, record = self.run_summary(1, cache=True)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(attempts, 2)
        self.assertTrue(record["retried"])
        assert self.last_root is not None
        cache_path = self.last_root / "cache" / ".audit_cache.json"
        data = (json.loads(cache_path.read_text())
                if cache_path.is_file() else {})
        self.assertEqual(data.get("gates", {}).get("flaky", {}), {})


#ai: GX-I199 — per-gate manifest timeouts apply and the whole process group is
#   killed; a timed-out gate leaves no engine child behind.
class TimeoutPolicyTests(unittest.TestCase):
    def run_timeout(self, gate_source):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the timeout fixture")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "slow_gate.py"
        script.write_text(gate_source, encoding="utf-8")
        report = root / "report.json"
        relative = os.path.relpath(script, gate_manifest.ROOT / "scripts")
        manifest = root / "gates.toml"
        manifest.write_text(textwrap.dedent(f'''\
            [defaults]
            timeout = 0.2

            [groups.content]
            inputs = ["docs/"]

            [gate.slow]
            script = {json.dumps(relative)}
            args = [{json.dumps(str(root / "pid.txt"))}]
            tier = "full"
            group = "content"
            '''), encoding="utf-8")
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(root / "scratch")
        started = time.perf_counter()
        result = subprocess.run(
            [sys.executable,
             str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
             "--manifest", str(manifest), "--only", "slow",
             "--no-cache", "--json", str(report)],
            cwd=gate_manifest.ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
        elapsed = time.perf_counter() - started
        data = json.loads(report.read_text()) if report.is_file() else {}
        return result, elapsed, data.get("gates", [{}])[0], root

    def test_manifest_timeout_is_used(self):
        result, elapsed, record, _ = self.run_timeout(
            "import time\ntime.sleep(10)\n")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertLess(elapsed, 5.0, result.stdout)
        self.assertEqual(record.get("status"), "FAIL")
        self.assertTrue(record.get("timed_out"))
        self.assertEqual(record.get("timeout"), 0.2)
        self.assertIn("timeout after 0.2s", record.get("verdict", ""))

    def test_process_group_kills_child(self):
        source = ('import pathlib\n'
                  'import subprocess\n'
                  'import sys\n'
                  'import time\n'
                  'child = subprocess.Popen([sys.executable, "-c", '
                  '"import time; time.sleep(30)"])\n'
                  'pathlib.Path(sys.argv[1]).write_text(str(child.pid))\n'
                  'time.sleep(30)\n')
        result, _, _, root = self.run_timeout(source)
        self.assertEqual(result.returncode, 1, result.stdout)
        child_pid = int((root / "pid.txt").read_text())
        deadline = time.time() + 2.0
        while time.time() < deadline:
            try:
                stat = Path(f"/proc/{child_pid}/stat").read_text()
            except FileNotFoundError:
                break
            if stat.split()[2] == "Z":
                break
            time.sleep(0.05)
        else:
            self.fail(f"gate child {child_pid} survived process-group kill")


#ai: GX-I071 capability gates skip locally, block in release context, and an
#   explicit --only selection is never reported as a green skip.
class CapabilityStatusTests(unittest.TestCase):
    GATE = '''\
import pathlib
import sys

print("CAPABILITY_GATE: PASS")
pathlib.Path(sys.argv[1]).write_text("ran", encoding="utf-8")
'''

    def prepare(self, directory):
        root = Path(directory)
        script = root / "capability_gate.py"
        script.write_text(self.GATE, encoding="utf-8")
        marker = root / "marker.txt"
        manifest = root / "gates.toml"
        manifest.write_text(textwrap.dedent(f'''\
            [defaults]
            timeout = 30

            [groups.content]
            inputs = ["docs/"]

            [gate.demo]
            script = {json.dumps(str(script))}
            args = [{json.dumps(str(marker))}]
            tier = "full"
            group = "content"
            mode = "capability"
            requires = ["display"]
            required_for = ["release"]
            '''), encoding="utf-8")
        return manifest, marker

    def run_summary(self, manifest, marker, *, display, context, only=False):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the runner fixture")
        environment = dict(os.environ)
        if display:
            environment["DISPLAY"] = ":1"
        else:
            environment.pop("DISPLAY", None)
        report = marker.parent / "report.json"
        command = [sys.executable,
                   str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
                   "--manifest", str(manifest), "--full", "--no-cache",
                   "--context", context, "--json", str(report)]
        if only:
            command += ["--only", "demo"]
        result = subprocess.run(command, cwd=gate_manifest.ROOT,
                                env=environment, text=True,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=60)
        data = json.loads(report.read_text()) if report.is_file() else {}
        record = data.get("gates", [{}])[0]
        return result, marker, record

    def test_local_missing_capability_skips(self):
        with tempfile.TemporaryDirectory() as temporary:
            manifest, marker = self.prepare(temporary)
            result, marker, record = self.run_summary(
                manifest, marker, display=False, context="local")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertFalse(marker.exists())
            self.assertEqual(record["status"], "SKIP")
            self.assertIn("AUDIT_SUMMARY: PASS", result.stdout)
            self.assertIn("1 skipped", result.stdout)

    def test_release_missing_capability_blocks(self):
        with tempfile.TemporaryDirectory() as temporary:
            manifest, marker = self.prepare(temporary)
            result, marker, record = self.run_summary(
                manifest, marker, display=False, context="release")
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertFalse(marker.exists())
            self.assertEqual(record["status"], "BLOCKED")
            self.assertIn("AUDIT_SUMMARY: FAIL", result.stdout)

    def test_explicit_selection_missing_capability_blocks(self):
        with tempfile.TemporaryDirectory() as temporary:
            manifest, marker = self.prepare(temporary)
            result, marker, record = self.run_summary(
                manifest, marker, display=False, context="local", only=True)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertFalse(marker.exists())
            self.assertEqual(record["status"], "BLOCKED")

    def test_available_capability_runs(self):
        with tempfile.TemporaryDirectory() as temporary:
            manifest, marker = self.prepare(temporary)
            result, marker, record = self.run_summary(
                manifest, marker, display=True, context="release")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertTrue(marker.exists())
            self.assertEqual(record["status"], "PASS")


#ai: GX-I123 — the summary runner gives every gate its own GX_SCRATCH and
#   removes it on success; failures and --keep-evidence retain it.
class ScratchRetentionTests(unittest.TestCase):
    GATE = '''\
import os
import pathlib
import sys

root = pathlib.Path(os.environ["GX_SCRATCH"])
(root / "marker.txt").write_text("kept\\n", encoding="utf-8")
pathlib.Path(sys.argv[1]).write_text(str(root), encoding="utf-8")
sys.exit(int(sys.argv[2]))
'''

    def run_summary(self, fail, keep=False):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the runner fixture")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "scratch_gate.py"
        script.write_text(self.GATE, encoding="utf-8")
        marker = root / "scratch.txt"
        report = root / "report.json"
        relative = os.path.relpath(script, gate_manifest.ROOT / "scripts")
        manifest = root / "gates.toml"
        manifest.write_text(textwrap.dedent(f'''\
            [defaults]
            timeout = 30
            retries = 0

            [groups.content]
            inputs = ["docs/"]

            [gate.scratch]
            script = {json.dumps(relative)}
            args = [{json.dumps(str(marker))}, "{fail}"]
            tier = "full"
            group = "content"
            '''), encoding="utf-8")
        command = [sys.executable,
                   str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
                   "--manifest", str(manifest), "--only", "scratch",
                   "--no-cache", "--json", str(report)]
        if keep:
            command.append("--keep-evidence")
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(root / "scratch")
        result = subprocess.run(command, cwd=gate_manifest.ROOT,
                                env=environment, text=True,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=60)
        data = json.loads(report.read_text()) if report.is_file() else {}
        recorded = Path(marker.read_text()) if marker.is_file() else None
        if recorded is not None:
            self.addCleanup(shutil.rmtree, recorded, ignore_errors=True)
        return result, recorded, data.get("gates", [{}])[0]

    def test_success_cleans_scratch(self):
        result, recorded, record = self.run_summary(0)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIsNotNone(recorded)
        self.assertFalse(recorded.exists())
        self.assertNotIn("scratch", record)

    def test_failure_keeps_scratch(self):
        result, recorded, record = self.run_summary(1)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertTrue(recorded.is_dir())
        self.assertTrue((recorded / "marker.txt").is_file())
        self.assertEqual(record.get("scratch"), str(recorded))
        self.assertIn("evidence", result.stdout)

    def test_keep_evidence_retains_success(self):
        result, recorded, record = self.run_summary(0, keep=True)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(recorded.is_dir())
        self.assertEqual(record.get("scratch"), str(recorded))


#ai: GX-I199 — a summary run must emit one completed receipt bound to the
#   manifest, ordered plan, binary and per-gate result.
class ReceiptTests(unittest.TestCase):
    def run_receipt(self):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the receipt fixture")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "receipt_gate.py"
        script.write_text('print("RECEIPT_GATE: PASS")\n', encoding="utf-8")
        report = root / "report.json"
        receipt_path = root / "receipt.json"
        relative = os.path.relpath(script, gate_manifest.ROOT / "scripts")
        manifest = root / "gates.toml"
        manifest.write_text(textwrap.dedent(f'''\
            [defaults]
            timeout = 30

            [groups.content]
            inputs = ["docs/"]

            [gate.receiptgate]
            script = {json.dumps(relative)}
            tier = "full"
            group = "content"
            '''), encoding="utf-8")
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(root / "scratch")
        result = subprocess.run(
            [sys.executable,
             str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
             "--manifest", str(manifest), "--only", "receiptgate",
             "--no-cache", "--json", str(report),
             "--receipt", str(receipt_path), "--plan-name", "unit"],
            cwd=gate_manifest.ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        data = json.loads(receipt_path.read_text()) if receipt_path.is_file() else {}
        summary = json.loads(report.read_text()) if report.is_file() else {}
        return result, data, summary

    def test_receipt_binds_manifest_plan_and_result(self):
        result, receipt, summary = self.run_receipt()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(gate_receipt.verify(receipt))
        self.assertEqual(receipt["plan_name"], "unit")
        self.assertEqual(receipt["plan"]["gate_ids"], ["receiptgate"])
        self.assertEqual(receipt["counts"]["passed"], 1)
        self.assertEqual(receipt["outcome"], "PASS")
        self.assertTrue(receipt["completed"])
        self.assertTrue(gate_receipt.verify_strict(receipt))
        self.assertEqual(len(receipt["manifest"]["sha256"]), 64)
        self.assertEqual(len(receipt["binary"]["sha256"]), 64)
        self.assertEqual(summary.get("receipt"), receipt)

#ai: GX-I282 — dispatcher exposes outer gate/job context without receipt change.
class DispatcherConcurrencyTests(unittest.TestCase):
    GATE = '''\
import os
import pathlib
import sys

pathlib.Path(sys.argv[1]).write_text(
    f"gate={os.environ.get('GX_AUDIT_GATE', '')}\\n"
    f"outer={os.environ.get('GX_AUDIT_OUTER_JOBS', '')}\\n"
    f"scratch={bool(os.environ.get('GX_SCRATCH'))}\\n",
    encoding="utf-8")
print("ENV_GATE: PASS")
'''

    def test_gate_receives_outer_metadata_and_strict_receipt_still_passes(self):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the env fixture")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "env_gate.py"
        script.write_text(self.GATE, encoding="utf-8")
        output = root / "env.txt"
        receipt_path = root / "receipt.json"
        relative = os.path.relpath(script, gate_manifest.ROOT / "scripts")
        manifest = root / "gates.toml"
        manifest.write_text(textwrap.dedent(f'''\
            [defaults]
            timeout = 30

            [groups.content]
            inputs = ["docs/"]

            [gate.envgate]
            script = {json.dumps(relative)}
            args = [{json.dumps(str(output))}]
            tier = "full"
            group = "content"
            '''), encoding="utf-8")
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(root / "scratch")
        result = subprocess.run(
            [sys.executable,
             str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
             "--manifest", str(manifest), "--only", "envgate",
             "--jobs", "2", "--no-cache", "--receipt", str(receipt_path)],
            cwd=gate_manifest.ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(output.read_text(encoding="utf-8"),
                         "gate=envgate\nouter=2\nscratch=True\n")
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertTrue(gate_receipt.verify_strict(receipt))
        self.assertEqual(receipt["request"]["jobs"], 2)


#ai: GX-I199 — a named plan fixes scope/context/cache and cannot be narrowed
#   by developer filters.
class PlanTests(unittest.TestCase):
    def run_plan(self, extra=()):
        binary = gate_manifest.ROOT / "build" / "gX_build"
        if not binary.is_file():
            self.skipTest("engine binary is required for the plan fixture")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        script = root / "plan_gate.py"
        script.write_text('print("PLAN_GATE: PASS")\n', encoding="utf-8")
        relative = os.path.relpath(script, gate_manifest.ROOT / "scripts")
        manifest = root / "gates.toml"
        manifest.write_text(textwrap.dedent(f'''\
            [defaults]
            timeout = 30

            [groups.content]
            inputs = ["docs/"]

            [gate.plangate]
            script = {json.dumps(relative)}
            tier = "full"
            group = "content"
            '''), encoding="utf-8")
        plans = root / "plans.toml"
        plans.write_text(textwrap.dedent("""\
            schema_version = 1

            [plan.unit]
            context = "check"
            strict = true
            cache = false
            jobs = 1
            gates = ["plangate"]
            """), encoding="utf-8")
        receipt_path = root / "receipt.json"
        environment = dict(os.environ)
        environment["GX_SCRATCH"] = str(root / "scratch")
        command = [sys.executable,
                   str(gate_manifest.ROOT / "scripts" / "audit_summary.py"),
                   "--manifest", str(manifest), "--plans", str(plans),
                   "--plan", "unit", "--no-cache",
                   "--receipt", str(receipt_path)]
        command.extend(extra)
        result = subprocess.run(
            command, cwd=gate_manifest.ROOT, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        receipt = (json.loads(receipt_path.read_text())
                   if receipt_path.is_file() else {})
        return result, receipt

    def test_plan_is_recorded_in_receipt(self):
        result, receipt = self.run_plan()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(gate_receipt.verify(receipt))
        self.assertEqual(receipt["plan_name"], "unit")
        self.assertEqual(receipt["context"], "check")
        self.assertEqual(receipt["plan"]["gate_ids"], ["plangate"])
        self.assertEqual(receipt["request"]["plan"], "unit")
        self.assertTrue(receipt["request"]["strict"])
        self.assertFalse(receipt["request"]["cache"])

    def test_plan_rejects_only_and_exclude(self):
        for extra in (("--only", "plangate"), ("--exclude", "plangate")):
            result, _ = self.run_plan(extra)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertTrue("not allowed with" in result.stdout
                            or "mutually exclusive" in result.stdout,
                            result.stdout)

if __name__ == "__main__":
    unittest.main()
