#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I186 — controlled host-freeze isolation matrix. It prints the serial
#   steps by default; --run executes exactly one step under the gate telemetry
#   wrapper and refuses display/GPU work without explicit flags.
"""Plan or run one host-freeze isolation step under telemetry."""

import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from dataclasses import dataclass

import check_plan


ROOT = check_plan.ROOT
DEFAULT_OUT_DIR = Path("/tmp/opencode/gx-isolation")
DEFAULT_GATE = "reflection-regions"
FORBIDDEN_OUTPUT_ROOTS = (
    Path("/mnt/Data1"),
    Path("/mnt/Data3"),
    Path("/mnt/share"),
)


@dataclass(frozen=True)
class Step:
    number: int
    key: str
    title: str
    command: tuple
    display: bool
    external: bool
    note: str


def parse_command(text):
    if text is None:
        return None
    command = tuple(shlex.split(text))
    if not command:
        raise ValueError("empty command")
    return command


def build_steps(args):
    cpu = parse_command(args.cpu_command)
    proof = parse_command(args.proof_command)
    combined = parse_command(args.combined_command)
    gate_command = (
        sys.executable,
        "scripts/audit_summary.py",
        "--only",
        args.gate,
        "--context",
        "check",
        "--no-cache",
        "--jobs",
        "1",
    )
    return (
        Step(
            1,
            "proof",
            "proof/annealer alone",
            proof,
            False,
            True,
            "external workload; pass --proof-command",
        ),
        Step(
            2,
            "cpu",
            "gX CPU-only alone",
            cpu,
            False,
            False,
            "default check-cpu includes gX Lean/proof gates; "
            "use --cpu-command for a narrower lane",
        ),
        Step(
            3,
            "gate",
            f"one serial display gate ({args.gate})",
            gate_command,
            True,
            False,
            "use a dedicated/headless display, not the live KWin desktop",
        ),
        Step(
            4,
            "check-gpu-serial",
            "check-gpu serial (jobs=1)",
            ("make", "check-gpu", "AUDIT_JOBS=1"),
            True,
            False,
            "26-gate lane; only after step 3 is stable",
        ),
        Step(
            5,
            "check-gpu-jobs2",
            "check-gpu jobs=2",
            ("make", "check-gpu", "AUDIT_JOBS=2"),
            True,
            False,
            "only after serial check-gpu is stable",
        ),
        Step(
            6,
            "combined",
            "gX + proof together",
            combined,
            True,
            True,
            "pass --combined-command; requires --allow-combined",
        ),
    )


def validate_out_dir(path):
    resolved = Path(path).expanduser().resolve()
    for forbidden in FORBIDDEN_OUTPUT_ROOTS:
        forbidden = forbidden.resolve()
        if resolved == forbidden or resolved.is_relative_to(forbidden):
            raise ValueError(f"refusing output under {forbidden}: {resolved}")
    return resolved


def step_paths(out_dir, step):
    directory = out_dir / f"step-{step.number}-{step.key}"
    return directory / "telemetry.jsonl", directory / "summary.json"


def telemetry_command(step, args, out, summary):
    if step.command is None:
        raise ValueError(f"step {step.number} has no command")
    command = [
        sys.executable,
        str(ROOT / "scripts" / "gate_telemetry.py"),
        "--out",
        str(out),
        "--summary",
        str(summary),
        "--interval",
        str(args.interval),
        "--timeout",
        str(args.timeout),
        "--memory-pressure",
        str(args.memory_pressure),
        "--io-pressure",
        str(args.io_pressure),
        "--min-available-mb",
        str(args.min_available_mb),
        "--max-gpu-temp",
        str(args.max_gpu_temp),
    ]
    if args.devices:
        command.extend(("--devices", args.devices))
    if not step.display:
        command.append("--no-gpu")
    command.append("--")
    command.extend(step.command)
    return command


def step_environment(step, args):
    environment = os.environ.copy()
    if step.display:
        environment["DISPLAY"] = args.display
        environment["GX_NO_SETTINGS_SAVE"] = "1"
    return environment


def required_flags(step):
    flags = []
    if step.command is None:
        flags.append("--proof-command" if step.number == 1
                     else "--combined-command")
    if step.display:
        flags.append("--allow-display")
    if step.number == 6:
        flags.append("--allow-combined")
    return flags


def plan_entry(step, args, out_dir):
    out, summary = step_paths(out_dir, step)
    command = list(step.command) if step.command else None
    telemetry = (telemetry_command(step, args, out, summary)
                 if command else None)
    return {
        "step": step.number,
        "key": step.key,
        "title": step.title,
        "command": command,
        "display": step.display,
        "external": step.external,
        "requires": required_flags(step),
        "note": step.note,
        "out": str(out),
        "summary": str(summary),
        "telemetry_command": telemetry,
    }


def print_plan(entries):
    print("ISOLATION_MATRIX: dry-run - no command executed")
    print("Full-matrix preconditions: sdb SMART test complete, /mnt/Data1 idle,")
    print("no other gX/proof/GPU lane, and a dedicated display for steps 3-6.")
    print("Step 2 is CPU-only and may run while sdb tests if Data1 stays idle.")
    for entry in entries:
        kind = "display" if entry["display"] else "cpu"
        print(f"step {entry['step']}: {entry['title']} [{kind}]")
        if entry["command"]:
            print("  command: " + shlex.join(entry["command"]))
        else:
            print("  command: <" + ", ".join(entry["requires"]) + ">")
        print("  out: " + entry["out"])
        if entry["note"]:
            print("  note: " + entry["note"])


def execute_step(step, args, out_dir):
    if step.command is None:
        raise ValueError(f"step {step.number} has no command")
    if step.display and not args.allow_display:
        raise ValueError("display/GPU steps require --allow-display")
    if step.number == 6 and not args.allow_combined:
        raise ValueError("step 6 requires --allow-combined")
    out, summary = step_paths(out_dir, step)
    out.parent.mkdir(parents=True, exist_ok=True)
    command = telemetry_command(step, args, out, summary)
    print(f"ISOLATION_MATRIX: step {step.number} - {step.title}", flush=True)
    print("  " + shlex.join(command), flush=True)
    try:
        result = subprocess.run(
            command, cwd=ROOT, env=step_environment(step, args))
    except OSError as error:
        print(f"ISOLATION_MATRIX: cannot start step: {error}", file=sys.stderr)
        return 2
    print(f"ISOLATION_MATRIX: step {step.number} rc={result.returncode} "
          f"out={out} summary={summary}", flush=True)
    if result.returncode != 0:
        print("ISOLATION_MATRIX: step failed or aborted; preserve evidence "
              "and do not continue the matrix.", file=sys.stderr)
    return result.returncode


def build_parser():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--step", type=int, choices=tuple(range(1, 7)),
                        help="select one matrix step")
    parser.add_argument("--run", action="store_true",
                        help="execute the selected step (default: dry-run)")
    parser.add_argument("--json", action="store_true",
                        help="print the plan as JSON")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR,
                        help=f"telemetry evidence root (default: {DEFAULT_OUT_DIR})")
    parser.add_argument("--timeout", type=float, default=3600.0)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--memory-pressure", type=float, default=20.0)
    parser.add_argument("--io-pressure", type=float, default=20.0)
    parser.add_argument("--min-available-mb", type=int, default=768)
    parser.add_argument("--max-gpu-temp", type=float, default=85.0)
    parser.add_argument("--devices", default="",
                        help="comma-separated disk names for telemetry")
    parser.add_argument("--display", default=":1",
                        help="dedicated display for steps 3-6 (default: :1)")
    parser.add_argument("--gate", default=DEFAULT_GATE,
                        help=f"step 3 gate (default: {DEFAULT_GATE})")
    parser.add_argument("--cpu-command", default="make check-cpu",
                        help="step 2 command (default: make check-cpu)")
    parser.add_argument("--proof-command",
                        help="step 1 external proof/annealer command")
    parser.add_argument("--combined-command",
                        help="step 6 command that runs proof and gX together")
    parser.add_argument("--allow-display", action="store_true",
                        help="required for steps 3-6; confirm the display is "
                             "dedicated/headless, not the live desktop")
    parser.add_argument("--allow-combined", action="store_true",
                        help="required for step 6")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.interval <= 0 or args.timeout <= 0:
        parser.error("interval and timeout must be positive")
    if (args.memory_pressure < 0 or args.io_pressure < 0
            or args.min_available_mb < 0 or args.max_gpu_temp < 0):
        parser.error("telemetry thresholds must be non-negative")
    if args.run and args.json:
        parser.error("--run and --json are mutually exclusive")
    if args.run and args.step is None:
        parser.error("--run requires --step; the matrix is never run all at once")
    try:
        out_dir = validate_out_dir(args.out_dir)
        steps = build_steps(args)
    except ValueError as error:
        parser.error(str(error))
    entries = [plan_entry(step, args, out_dir) for step in steps]
    if args.step is not None:
        entries = [entry for entry in entries if entry["step"] == args.step]
    if args.run:
        step = steps[args.step - 1]
        try:
            return execute_step(step, args, out_dir)
        except ValueError as error:
            parser.error(str(error))
    if args.json:
        print(json.dumps(entries, indent=2))
    else:
        print_plan(entries)
    return 0


if __name__ == "__main__":
    sys.exit(main())
