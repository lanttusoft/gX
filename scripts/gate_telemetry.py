#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I186 — bounded telemetry/watchdog for controlled gate runs. This
#   does not run a gate by itself; it wraps an explicit command and records
#   pressure, memory, disk and optional GPU state so a host freeze leaves a
#   JSONL trail and an automatic abort on configured thresholds.
"""Run a command under CPU/IO/memory/GPU telemetry and a watchdog."""

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import check_plan


ROOT = check_plan.ROOT
DEFAULT_OUT = ROOT / "build" / "gate-telemetry.jsonl"


def parse_pressure(text):
    result = {}
    for line in text.splitlines():
        fields = line.split()
        if not fields or fields[0] not in ("some", "full"):
            continue
        values = {}
        for field in fields[1:]:
            key, _, value = field.partition("=")
            try:
                values[key] = float(value)
            except ValueError:
                continue
        result[fields[0]] = values
    return result


def parse_meminfo(text):
    wanted = {
        "MemTotal": "total_kb",
        "MemFree": "free_kb",
        "MemAvailable": "available_kb",
        "Buffers": "buffers_kb",
        "Cached": "cached_kb",
        "SwapTotal": "swap_total_kb",
        "SwapFree": "swap_free_kb",
        "Dirty": "dirty_kb",
        "Writeback": "writeback_kb",
    }
    result = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if key not in wanted:
            continue
        fields = rest.split()
        if not fields:
            continue
        try:
            result[wanted[key]] = int(fields[0])
        except ValueError:
            continue
    return result


def parse_diskstats(text, devices=None):
    result = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 14:
            continue
        name = fields[2]
        if devices and name not in devices:
            continue
        try:
            result[name] = {
                "reads": int(fields[3]),
                "read_sectors": int(fields[5]),
                "writes": int(fields[7]),
                "write_sectors": int(fields[9]),
            }
        except ValueError:
            continue
    return result


def disk_delta(previous, current, elapsed):
    result = {}
    for name, now in current.items():
        before = previous.get(name)
        if not before:
            continue
        read_sectors = max(0, now["read_sectors"] - before["read_sectors"])
        write_sectors = max(0, now["write_sectors"] - before["write_sectors"])
        seconds = max(elapsed, 1e-9)
        result[name] = {
            "read_ios": max(0, now["reads"] - before["reads"]),
            "write_ios": max(0, now["writes"] - before["writes"]),
            "read_mib_s": round(read_sectors * 512 / seconds / (1024 * 1024), 3),
            "write_mib_s": round(write_sectors * 512 / seconds / (1024 * 1024), 3),
        }
    return result


def read_text(path):
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def gpu_sample():
    if not shutil.which("nvidia-smi"):
        return None
    try:
        result = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            text=True, capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"error": f"nvidia-smi failed: {error}"[:200]}
    if result.returncode != 0:
        return {"error": (result.stderr or result.stdout).strip()[:200]}
    fields = [field.strip() for field in result.stdout.splitlines()[0].split(",")]
    try:
        return {
            "temperature_c": float(fields[0]),
            "utilization_pct": float(fields[1]),
            "memory_used_mib": float(fields[2]),
            "memory_total_mib": float(fields[3]),
        }
    except (IndexError, ValueError):
        return {"error": "unparseable nvidia-smi output"}


def thresholds_hit(record, args):
    hits = []
    pressure = record["pressure"]
    memory_full = pressure.get("memory", {}).get("full", {}).get("avg10", 0.0)
    io_full = pressure.get("io", {}).get("full", {}).get("avg10", 0.0)
    available = record["memory"].get("available_kb", 0) // 1024
    if args.memory_pressure is not None and memory_full >= args.memory_pressure:
        hits.append(f"memory_pressure_full={memory_full:.2f}")
    if args.io_pressure is not None and io_full >= args.io_pressure:
        hits.append(f"io_pressure_full={io_full:.2f}")
    if args.min_available_mb is not None and available < args.min_available_mb:
        hits.append(f"available_mb={available}")
    gpu = record.get("gpu")
    if (args.max_gpu_temp is not None and gpu
            and gpu.get("temperature_c", 0) >= args.max_gpu_temp):
        hits.append(f"gpu_temp_c={gpu['temperature_c']:.1f}")
    return hits


def terminate(child):
    if child is None or child.poll() is not None:
        return
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except OSError:
        child.terminate()
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--timeout", type=float, default=3600.0)
    parser.add_argument("--seconds", type=float,
                        help="monitor-only duration; no child command")
    parser.add_argument("--memory-pressure", type=float, default=20.0,
                        help="abort above PSI memory full avg10 percentage")
    parser.add_argument("--io-pressure", type=float, default=20.0,
                        help="abort above PSI io full avg10 percentage")
    parser.add_argument("--min-available-mb", type=int, default=768)
    parser.add_argument("--max-gpu-temp", type=float, default=85.0)
    parser.add_argument("--devices", default="",
                        help="comma-separated disk names; default all")
    parser.add_argument("--no-gpu", action="store_true")
    parser.add_argument("--no-abort", action="store_true",
                        help="record thresholds but leave the child running")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command and args.seconds is None:
        parser.error("provide a command after -- or use --seconds")
    if args.interval <= 0 or args.timeout <= 0:
        parser.error("interval and timeout must be positive")
    devices = {item.strip() for item in args.devices.split(",") if item.strip()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    summary_path = args.summary or args.out.with_suffix(".summary.json")
    child = None
    started = time.monotonic()
    previous_sample_at = started
    previous_disks = parse_diskstats(read_text("/proc/diskstats"), devices)
    records = []
    aborted = []
    interrupted = False
    try:
        if command:
            print(f"GATE_TELEMETRY: running {' '.join(command)}", flush=True)
            child = subprocess.Popen(command, cwd=ROOT, start_new_session=True)
        with args.out.open("w") as handle:
            while True:
                if child is not None and child.poll() is not None:
                    break
                sample_at = time.monotonic()
                elapsed = sample_at - started
                if args.seconds is not None and elapsed >= args.seconds:
                    break
                if elapsed >= args.timeout:
                    aborted.append("timeout")
                    terminate(child)
                    break
                current_disks = parse_diskstats(
                    read_text("/proc/diskstats"), devices)
                record = {
                    "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "elapsed": round(elapsed, 3),
                    "load": list(os.getloadavg()),
                    "pressure": {
                        name: parse_pressure(read_text(
                            f"/proc/pressure/{name}"))
                        for name in ("cpu", "memory", "io")
                    },
                    "memory": parse_meminfo(read_text("/proc/meminfo")),
                    "disk": disk_delta(previous_disks, current_disks,
                                       sample_at - previous_sample_at),
                    "gpu": None if args.no_gpu else gpu_sample(),
                }
                previous_disks = current_disks
                previous_sample_at = sample_at
                hits = thresholds_hit(record, args)
                if hits:
                    record["thresholds"] = hits
                handle.write(json.dumps(record) + "\n")
                handle.flush()
                records.append(record)
                if hits and not args.no_abort:
                    aborted.extend(hits)
                    terminate(child)
                    break
                time.sleep(args.interval)
    except KeyboardInterrupt:
        interrupted = True
        terminate(child)
    finally:
        terminate(child)
    returncode = 130 if interrupted else (child.returncode
                                          if child is not None else 0)
    if aborted:
        returncode = 124 if "timeout" in aborted else 3
    summary = {
        "out": str(args.out),
        "record_count": len(records),
        "returncode": returncode,
        "aborted": aborted,
        "thresholds": [hit for record in records
                       for hit in record.get("thresholds", [])],
        "max": {
            "memory_pressure_full_avg10": max(
                (record["pressure"].get("memory", {}).get("full", {}).get(
                    "avg10", 0.0) for record in records), default=0.0),
            "io_pressure_full_avg10": max(
                (record["pressure"].get("io", {}).get("full", {}).get(
                    "avg10", 0.0) for record in records), default=0.0),
            "load1": max((record["load"][0] for record in records),
                         default=0.0),
        },
    }
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"GATE_TELEMETRY: records={len(records)} rc={returncode} "
          f"out={args.out} summary={summary_path}", flush=True)
    if aborted:
        print("GATE_TELEMETRY: ABORTED — " + ", ".join(aborted),
              file=sys.stderr)
    return returncode


if __name__ == "__main__":
    sys.exit(main())
