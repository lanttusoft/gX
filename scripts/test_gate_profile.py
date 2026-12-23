#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I254 — controls for the opt-in gate-internal process profiler,
#   run_scene labeling, gate_scratch parent detachment and disabled fallback.
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import audit_common
import gate_profile


SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent


def fixture_env(profile_path=None):
    environment = dict(os.environ)
    environment.pop(gate_profile.ENV_PATH, None)
    existing = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        str(SCRIPTS) if not existing else str(SCRIPTS) + os.pathsep + existing)
    if profile_path is not None:
        environment[gate_profile.ENV_PATH] = str(profile_path)
    return environment


class GateProfileTests(unittest.TestCase):
    def test_disabled_run_passes_through_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "disabled_fixture.py"
            script.write_text(
                "import subprocess\n"
                "import sys\n"
                "import gate_profile\n"
                "result = gate_profile.run(\n"
                "    [sys.executable, '-c', 'print(\"ok\")'],\n"
                "    capture_output=True, text=True)\n"
                "print(f'rc={result.returncode} "
                "out={result.stdout.strip()}')\n")
            result = subprocess.run(
                [sys.executable, str(script)], env=fixture_env(),
                capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("rc=0 out=ok", result.stdout)
            self.assertEqual(
                list(Path(directory).glob("*.json")), [])

    def test_enabled_fixture_records_events_and_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "profile_fixture.py"
            script.write_text(
                "import subprocess\n"
                "import sys\n"
                "import gate_profile\n"
                "ok = gate_profile.run(\n"
                "    [sys.executable, '-c', 'print(\"ok\")'],\n"
                "    capture_output=True, text=True, label='ok-run')\n"
                "bad = gate_profile.run(\n"
                "    [sys.executable, '-c', 'raise SystemExit(3)'],\n"
                "    capture_output=True, text=True, label='bad-run')\n"
                "timed_out = False\n"
                "try:\n"
                "    gate_profile.run(\n"
                "        [sys.executable, '-c', "
                "'import time; time.sleep(1)'],\n"
                "        capture_output=True, text=True, timeout=0.05,\n"
                "        label='timeout-run')\n"
                "except subprocess.TimeoutExpired:\n"
                "    timed_out = True\n"
                "print(f'ok={ok.returncode} "
                "out={ok.stdout.strip()}')\n"
                "print(f'bad={bad.returncode} "
                "timeout={int(timed_out)}')\n")
            profile = Path(directory) / "profile.json"
            result = subprocess.run(
                [sys.executable, str(script)],
                env=fixture_env(profile), capture_output=True, text=True,
                timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("ok=0 out=ok", result.stdout)
            self.assertIn("bad=3 timeout=1", result.stdout)
            self.assertTrue(profile.is_file())
            payload = json.loads(profile.read_text())
            self.assertEqual(payload["schema"], "gx-gate-profile")
            self.assertEqual(payload["version"], 1)
            self.assertEqual(payload["script"], script.name)
            self.assertTrue(payload["started"].endswith("Z"))
            self.assertTrue(payload["finished"].endswith("Z"))
            self.assertEqual(payload["process_count"], 3)
            events = payload["events"]
            self.assertEqual(
                [event["label"] for event in events],
                ["ok-run", "bad-run", "timeout-run"])
            self.assertEqual(
                [event["returncode"] for event in events], [0, 3, None])
            self.assertEqual(
                [event["error"] for event in events],
                [None, None, "TimeoutExpired"])
            for event in events:
                self.assertEqual(event["kind"], "process")
                self.assertGreaterEqual(event["seconds"], 0.0)
                self.assertTrue(event["program"])
            self.assertGreaterEqual(
                events[1]["offset"], events[0]["offset"])
            self.assertGreaterEqual(
                events[2]["offset"], events[1]["offset"])
            total = round(sum(event["seconds"] for event in events), 4)
            self.assertAlmostEqual(
                payload["process_seconds"], total, delta=0.001)
            self.assertAlmostEqual(
                payload["wall_seconds"],
                payload["process_seconds"] + payload["residual_seconds"],
                delta=0.001)
            by_label = payload["by_label"]
            self.assertEqual(set(by_label), {
                "ok-run", "bad-run", "timeout-run"})
            self.assertEqual(by_label["ok-run"]["count"], 1)
            self.assertEqual(by_label["ok-run"]["returncodes"], [0])
            self.assertEqual(by_label["bad-run"]["returncodes"], [3])
            self.assertEqual(by_label["timeout-run"]["returncodes"], [])

    def test_run_scene_passes_profile_label(self):
        fake = subprocess.CompletedProcess(
            ["gX_build"], 0, stdout="", stderr="")
        environment = {}
        with mock.patch.dict(os.environ, environment, clear=False):
            os.environ.pop(gate_profile.ENV_PATH, None)
            with mock.patch.object(
                    gate_profile, "run", return_value=fake) as profiled:
                result = audit_common.run_scene(
                    "--title", {"GX_FRAMES": "12",
                                "GX_TOOLS_OPEN": "editor"},
                    frames=12, width=64, height=64, fps=None, timeout=5)
            self.assertEqual(result.returncode, 0)
            _, kwargs = profiled.call_args
            self.assertEqual(
                kwargs["label"],
                "engine:--title:frames=12:tools=editor")
            self.assertEqual(kwargs["timeout"], 5)
            self.assertEqual(kwargs["cwd"], audit_common.ROOT)
            with mock.patch.object(
                    gate_profile, "run", return_value=fake) as profiled:
                audit_common.run_scene(
                    "--gfx", {"GX_FRAMES": "1"},
                    profile_label="custom:label", timeout=1)
            _, kwargs = profiled.call_args
            self.assertEqual(kwargs["label"], "custom:label")

    def test_gate_scratch_child_profile_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "child_fixture.py"
            script.write_text(
                "import sys\n"
                "import gate_profile\n"
                "result = gate_profile.run(\n"
                "    [sys.executable, '-c', 'print(\"child-ok\")'],\n"
                "    capture_output=True, text=True, label='child-run')\n"
                "print(result.stdout.strip())\n")
            profile = root / "child-profile.json"
            scratch = root / "scratch"
            scratch.mkdir()
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "gate_scratch.py"),
                 "--name", "profile_fixture", "--root", str(scratch), "--",
                 sys.executable, str(script)],
                cwd=str(ROOT), env=fixture_env(profile),
                capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("child-ok", result.stdout)
            self.assertTrue(profile.is_file())
            payload = json.loads(profile.read_text())
            self.assertEqual(payload["script"], script.name)
            self.assertEqual(payload["process_count"], 1)
            self.assertEqual(
                [event["label"] for event in payload["events"]],
                ["child-run"])

    def test_capture_stats_and_audit_concurrency_in_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "capture_profile_fixture.py"
            script.write_text(
                "import gate_profile\n"
                "summary = {'gate': 'fixture-gate', 'inner_jobs': 3, "
                "'outer_jobs': 2, 'total_attempts': 5, "
                "'first_failure_causes': {'timeout': 1}}\n"
                "gate_profile.record_capture_stats(summary)\n"
                "gate_profile.record_capture_stats('not-a-dict')\n"
                "print('CAPTURE_PROFILE: PASS')\n")
            profile = root / "capture-profile.json"
            environment = fixture_env(profile)
            environment["GX_AUDIT_GATE"] = "fixture-gate"
            environment["GX_AUDIT_OUTER_JOBS"] = "2"
            result = subprocess.run(
                [sys.executable, str(script)], env=environment,
                capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(profile.read_text())
            self.assertEqual(payload["concurrency"], {
                "gate": "fixture-gate", "outer_jobs": 2})
            self.assertEqual(payload["capture_pools"], [{
                "gate": "fixture-gate", "inner_jobs": 3,
                "outer_jobs": 2, "total_attempts": 5,
                "first_failure_causes": {"timeout": 1}}])
            environment["GX_AUDIT_OUTER_JOBS"] = "invalid"
            invalid_profile = root / "invalid-concurrency.json"
            environment[gate_profile.ENV_PATH] = str(invalid_profile)
            result = subprocess.run(
                [sys.executable, str(script)], env=environment,
                capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            invalid_payload = json.loads(invalid_profile.read_text())
            self.assertEqual(invalid_payload["concurrency"]["outer_jobs"],
                             None)
            environment.pop(gate_profile.ENV_PATH, None)
            result = subprocess.run(
                [sys.executable, str(script)], env=environment,
                capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
