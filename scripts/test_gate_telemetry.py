#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I186 — controls for the gate telemetry parser and watchdog thresholds.
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest

import gate_telemetry


class GateTelemetryTests(unittest.TestCase):
    def test_pressure_and_memory_parsing(self):
        pressure = gate_telemetry.parse_pressure("""
some avg10=1.25 avg60=2.50 avg300=3.75 total=100
full avg10=0.50 avg60=1.00 avg300=2.00 total=50
""")
        self.assertEqual(pressure["some"]["avg10"], 1.25)
        self.assertEqual(pressure["full"]["total"], 50.0)
        memory = gate_telemetry.parse_meminfo("""
MemTotal: 1000 kB
MemAvailable: 400 kB
SwapFree: 0 kB
Bogus: 7
""")
        self.assertEqual(memory["total_kb"], 1000)
        self.assertEqual(memory["available_kb"], 400)
        self.assertEqual(memory["swap_free_kb"], 0)
        self.assertNotIn("bogus", memory)

    def test_disk_parsing_and_delta(self):
        stats = gate_telemetry.parse_diskstats("""
8 0 sda 100 0 2000 0 50 0 1000 0 0 0 0
8 16 sdb 10 0 20 0 5 0 10 0 0 0 0
""", {"sda"})
        self.assertIn("sda", stats)
        self.assertNotIn("sdb", stats)
        current = gate_telemetry.parse_diskstats("""
8 0 sda 110 0 3000 0 60 0 2000 0 0 0 0
""")
        delta = gate_telemetry.disk_delta(stats, current, 1.0)
        self.assertEqual(delta["sda"]["read_ios"], 10)
        self.assertEqual(delta["sda"]["read_mib_s"], 0.488)
        self.assertEqual(delta["sda"]["write_mib_s"], 0.488)

    def test_thresholds(self):
        args = types.SimpleNamespace(
            memory_pressure=20.0, io_pressure=20.0, min_available_mb=512,
            max_gpu_temp=85.0)
        record = {
            "pressure": {
                "memory": {"full": {"avg10": 25.0}},
                "io": {"full": {"avg10": 21.0}},
            },
            "memory": {"available_kb": 100 * 1024},
            "gpu": {"temperature_c": 90.0},
        }
        hits = gate_telemetry.thresholds_hit(record, args)
        self.assertEqual(len(hits), 4)
        args.memory_pressure = 30.0
        args.io_pressure = 30.0
        args.min_available_mb = 50
        args.max_gpu_temp = 95.0
        self.assertEqual(gate_telemetry.thresholds_hit(record, args), [])

    def test_monitor_only_cli(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "telemetry.jsonl"
            result = subprocess.run(
                [sys.executable, "scripts/gate_telemetry.py",
                 "--out", str(out), "--seconds", "0.1",
                 "--interval", "0.05", "--no-gpu"],
                cwd=Path(__file__).resolve().parents[1],
                text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(out.is_file())
            records = [json.loads(line) for line in out.read_text().splitlines()]
            self.assertGreaterEqual(len(records), 1)
            summary = json.loads(out.with_suffix(".summary.json").read_text())
            self.assertEqual(summary["returncode"], 0)

    def test_watchdog_aborts_and_terminates_child(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "telemetry.jsonl"
            result = subprocess.run(
                [sys.executable, "scripts/gate_telemetry.py",
                 "--out", str(out), "--interval", "0.05",
                 "--timeout", "10", "--min-available-mb", "999999999",
                 "--no-gpu", "--", sys.executable, "-c",
                 "import time; time.sleep(30)"],
                cwd=Path(__file__).resolve().parents[1],
                text=True, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 3, result.stderr)
            records = [json.loads(line) for line in out.read_text().splitlines()]
            self.assertTrue(records)
            self.assertTrue(records[-1]["thresholds"])
            summary = json.loads(out.with_suffix(".summary.json").read_text())
            self.assertEqual(summary["returncode"], 3)
            self.assertTrue(summary["aborted"])


if __name__ == "__main__":
    unittest.main()
