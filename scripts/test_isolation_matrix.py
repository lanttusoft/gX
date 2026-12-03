#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I186 — controls for the isolation-matrix planner and safety gates.
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import isolation_matrix


ROOT = Path(__file__).resolve().parents[1]


def parse(*arguments):
    return isolation_matrix.build_parser().parse_args(list(arguments))


class IsolationMatrixTests(unittest.TestCase):
    def test_plan_has_six_steps_and_safe_defaults(self):
        args = parse()
        steps = isolation_matrix.build_steps(args)
        self.assertEqual([step.number for step in steps], [1, 2, 3, 4, 5, 6])
        self.assertIsNone(steps[0].command)
        self.assertEqual(steps[1].command, ("make", "check-cpu"))
        self.assertFalse(steps[1].display)
        self.assertTrue(steps[2].display)
        self.assertIn("AUDIT_JOBS=1", steps[3].command)
        self.assertIn("AUDIT_JOBS=2", steps[4].command)
        self.assertIsNone(steps[5].command)

    def test_cpu_telemetry_disables_gpu_sampling(self):
        args = parse()
        step = isolation_matrix.build_steps(args)[1]
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "telemetry.jsonl"
            command = isolation_matrix.telemetry_command(
                step, args, out, out.with_suffix(".json"))
        self.assertIn("--no-gpu", command)
        self.assertEqual(command[-3:], ["--", "make", "check-cpu"])

    def test_display_telemetry_keeps_gpu_sampling(self):
        args = parse()
        step = isolation_matrix.build_steps(args)[2]
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "telemetry.jsonl"
            command = isolation_matrix.telemetry_command(
                step, args, out, out.with_suffix(".json"))
        self.assertNotIn("--no-gpu", command)
        self.assertIn("scripts/audit_summary.py", command)
        self.assertIn("--jobs", command)

    def test_forbidden_output_root_is_rejected(self):
        with self.assertRaises(ValueError):
            isolation_matrix.validate_out_dir(Path("/mnt/Data1/scratch"))
        with self.assertRaises(ValueError):
            isolation_matrix.validate_out_dir(Path("/mnt/Data3/scratch"))
        with self.assertRaises(ValueError):
            isolation_matrix.validate_out_dir(Path("/mnt/share/scratch"))

    def test_dry_run_json_lists_all_steps(self):
        result = subprocess.run(
            [sys.executable, "scripts/isolation_matrix.py", "--json"],
            cwd=ROOT, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = json.loads(result.stdout)
        self.assertEqual([entry["step"] for entry in entries], [1, 2, 3, 4, 5, 6])
        self.assertIn("--no-gpu", entries[1]["telemetry_command"])
        self.assertNotIn("--no-gpu", entries[2]["telemetry_command"])

    def test_run_requires_explicit_step(self):
        result = subprocess.run(
            [sys.executable, "scripts/isolation_matrix.py", "--run"],
            cwd=ROOT, text=True, capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--run requires --step", result.stderr)

    def test_display_step_requires_allow_display(self):
        result = subprocess.run(
            [sys.executable, "scripts/isolation_matrix.py",
             "--run", "--step", "3"],
            cwd=ROOT, text=True, capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--allow-display", result.stderr)

    def test_combined_step_requires_allow_combined(self):
        result = subprocess.run(
            [sys.executable, "scripts/isolation_matrix.py",
             "--run", "--step", "6", "--allow-display",
             "--combined-command", "true"],
            cwd=ROOT, text=True, capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--allow-combined", result.stderr)

    def test_proof_step_requires_command(self):
        result = subprocess.run(
            [sys.executable, "scripts/isolation_matrix.py",
             "--run", "--step", "1"],
            cwd=ROOT, text=True, capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("has no command", result.stderr)

    def test_forbidden_output_root_refuses_run(self):
        result = subprocess.run(
            [sys.executable, "scripts/isolation_matrix.py",
             "--run", "--step", "2", "--cpu-command", "true",
             "--out-dir", "/mnt/Data1/gx-isolation"],
            cwd=ROOT, text=True, capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing output", result.stderr)

    def test_cpu_step_executes_under_telemetry(self):
        with tempfile.TemporaryDirectory() as temporary:
            command = (f'{sys.executable} -c '
                       f'"import time; time.sleep(0.2)"')
            result = subprocess.run(
                [sys.executable, "scripts/isolation_matrix.py",
                 "--run", "--step", "2", "--interval", "0.05",
                 "--timeout", "10", "--cpu-command", command,
                 "--out-dir", temporary],
                cwd=ROOT, text=True, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            summary = Path(temporary) / "step-2-cpu" / "summary.json"
            telemetry = Path(temporary) / "step-2-cpu" / "telemetry.jsonl"
            self.assertTrue(telemetry.is_file())
            data = json.loads(summary.read_text())
            self.assertEqual(data["returncode"], 0)


if __name__ == "__main__":
    unittest.main()
