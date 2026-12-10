#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I071 evidence capture. Runs one command without a shell, records its
#   exit status and a hashed log, and merges the entry into an evidence bundle
#   consumed by certify.py. A failed command still writes a FAIL entry.
"""Capture command evidence for gX certificate classes."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = 1
DEFAULT_OUT = ROOT / "certificates" / "evidence.json"
DEFAULT_LOG_DIR = ROOT / "certificates" / "evidence"


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_name(text):
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", text).strip("-") or "evidence"


def git_value(cwd, *arguments):
    try:
        result = subprocess.run(["git", "-C", str(cwd), *arguments],
                                text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=30,
                                check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def binding(cwd):
    #ai: GX-I199 — evidence must name the commit/tree it was captured against;
    #    `tracked_dirty` keeps a clean certificate from consuming dirty logs.
    binary = Path(cwd) / "build" / "gX_build"
    return {
        "commit": git_value(cwd, "rev-parse", "HEAD"),
        "tree_hash": git_value(cwd, "rev-parse", "HEAD^{tree}"),
        "tracked_dirty": bool(git_value(
            cwd, "status", "--porcelain", "--untracked-files=no")),
        "binary_sha256": sha256_file(binary) if binary.is_file() else "",
    }


def load_bundle(path):
    path = Path(path)
    if not path.is_file():
        return {"schema_version": SCHEMA_VERSION, "evidence": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"{path}: schema_version must be {SCHEMA_VERSION}")
    if not isinstance(data.get("evidence"), list):
        raise ValueError(f"{path}: evidence must be a list")
    return data


def write_bundle(path, bundle):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")


def capture(name, command, output, log_dir, cwd, timeout, note=""):
    if not name.strip():
        raise ValueError("evidence name must not be empty")
    if not command:
        raise ValueError("a command is required after --")
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now()
    log_path = log_dir / f"{stamp.replace(':', '')}-{safe_name(name)}.log"
    started = datetime.now(timezone.utc)
    try:
        result = subprocess.run(command, cwd=str(cwd), text=True,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=timeout,
                                check=False)
        output_text = result.stdout or ""
        exit_code = result.returncode
        timed_out = False
    except subprocess.TimeoutExpired as error:
        output_text = (error.stdout or "") if isinstance(error.stdout, str) else ""
        exit_code = 124
        timed_out = True
    log_path.write_text(output_text, encoding="utf-8")
    seconds = round((datetime.now(timezone.utc) - started).total_seconds(), 2)
    status = "PASS" if exit_code == 0 else "FAIL"
    entry = {
        "name": name,
        "status": status,
        "command": list(command),
        "exit_code": exit_code,
        "timed_out": timed_out,
        "seconds": seconds,
        "binding": binding(cwd),
        "utc": stamp,
        "cwd": str(Path(cwd).resolve()),
        "path": str(log_path.resolve()),
        "sha256": sha256_file(log_path),
        "tail": output_text.splitlines()[-20:],
    }
    #ai: GX-I199 — the binding also pins the declared command, exit state and
    #    log digest so a replayed or unrelated successful command cannot pass.
    entry["binding"].update({
        "command": list(command),
        "exit_code": exit_code,
        "timed_out": timed_out,
        "log_path": str(log_path.resolve()),
        "log_sha256": entry["sha256"],
    })
    if note:
        entry["note"] = note
    bundle = load_bundle(output)
    bundle["evidence"] = [item for item in bundle["evidence"]
                          if item.get("name") != name]
    bundle["evidence"].append(entry)
    bundle["evidence"].sort(key=lambda item: item["name"])
    write_bundle(output, bundle)
    return entry, log_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True,
                        help="evidence name consumed by certify.py")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help="evidence bundle path")
    parser.add_argument("--log-dir", type=Path, default=DEFAULT_LOG_DIR)
    parser.add_argument("--cwd", type=Path, default=ROOT)
    parser.add_argument("--timeout", type=float, default=7200.0)
    parser.add_argument("--note", default="")
    parser.add_argument("--capture-only", action="store_true",
                        help="write the entry and exit 0 even when the command fails")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    try:
        entry, log_path = capture(args.name, command, args.out, args.log_dir,
                                  args.cwd, args.timeout, args.note)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"EVIDENCE_CAPTURE: FAIL — {error}", file=sys.stderr)
        return 2
    print(f"EVIDENCE_CAPTURE: {entry['status']} {entry['name']} "
          f"exit={entry['exit_code']} log={log_path}")
    if entry["status"] != "PASS" and not args.capture_only:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
