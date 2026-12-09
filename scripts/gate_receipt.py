#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I199 — versioned run receipt: bind the manifest, ordered plan, binary,
#   request scope and per-gate results into one completed record.

import datetime
import hashlib
import json
import os
import subprocess
from pathlib import Path


SCHEMA_VERSION = 1
KIND = "gx-gate-receipt"
STATUSES = ("PASS", "FAIL", "SKIP", "BLOCKED", "NOT-APPLICABLE")


def canonical_digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def file_identity(path):
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return {"sha256": digest.hexdigest(), "bytes": size}


def _display_path(root, path):
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except (OSError, ValueError):
        return str(Path(path).resolve())


def git_identity(root):
    def run(arguments):
        result = subprocess.run(
            ["git", "-C", str(root), *arguments],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode != 0:
            raise RuntimeError((result.stderr or "").strip() or "git failed")
        return result.stdout.strip()

    try:
        head = run(["rev-parse", "HEAD"])
        branch = run(["rev-parse", "--abbrev-ref", "HEAD"])
        dirty = bool(run(["status", "--porcelain", "--untracked-files=no"]))
    except (OSError, RuntimeError):
        return {"head": None, "branch": None, "tracked_dirty": None}
    return {"head": head, "branch": branch, "tracked_dirty": dirty}


def plan_digest(manifest_sha256, gate_ids):
    return canonical_digest({
        "manifest": manifest_sha256,
        "gates": list(gate_ids),
    })


def run_identifier():
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ")
    return f"{stamp}-{os.getpid()}-{os.urandom(3).hex()}"


def _timestamp(value):
    if value is None:
        value = datetime.datetime.now(datetime.timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def _counts(gates):
    return {
        "total": len(gates),
        "passed": sum(1 for gate in gates if gate.get("status") == "PASS"),
        "failed": sum(1 for gate in gates if gate.get("status") == "FAIL"),
        "skipped": sum(1 for gate in gates
                       if gate.get("status") in ("SKIP", "NOT-APPLICABLE")),
        "blocked": sum(1 for gate in gates if gate.get("status") == "BLOCKED"),
        "cached": sum(1 for gate in gates if gate.get("cached")),
    }


def build(*, root, manifest_path, gate_ids, gates, request, context,
          started, finished, wall_seconds, gate_seconds, binary_path,
          settings_seed, hardware, published_env, plan_name=None,
          run_id=None):
    manifest_path = Path(manifest_path)
    manifest = file_identity(manifest_path)
    manifest["path"] = _display_path(root, manifest_path)
    binary = file_identity(binary_path)
    binary["path"] = _display_path(root, binary_path)
    gate_ids = list(gate_ids)
    counts = _counts(gates)
    outcome = ("PASS" if counts["failed"] == 0 and counts["blocked"] == 0
               else "FAIL")
    return {
        "kind": KIND,
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id or run_identifier(),
        "plan_name": plan_name,
        "started": _timestamp(started),
        "finished": _timestamp(finished),
        "completed": True,
        "outcome": outcome,
        "context": context,
        "request": dict(request),
        "manifest": manifest,
        "plan": {
            "gate_ids": gate_ids,
            "digest": plan_digest(manifest["sha256"], gate_ids),
        },
        "binary": binary,
        "git": git_identity(root),
        "environment": {
            "settings_seed": settings_seed,
            "hardware": hardware,
            "published": dict(published_env),
        },
        "gates": [dict(gate) for gate in gates],
        "counts": counts,
        "gate_seconds": round(gate_seconds, 2),
        "wall_seconds": round(wall_seconds, 2),
    }


def verify(receipt):
    if not isinstance(receipt, dict):
        raise ValueError("receipt is not an object")
    if receipt.get("kind") != KIND:
        raise ValueError("receipt kind mismatch")
    if receipt.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("receipt schema mismatch")
    if receipt.get("completed") is not True:
        raise ValueError("receipt is incomplete")
    manifest = receipt.get("manifest") or {}
    manifest_sha = manifest.get("sha256")
    if not isinstance(manifest_sha, str) or len(manifest_sha) != 64:
        raise ValueError("receipt manifest digest missing")
    binary = receipt.get("binary") or {}
    binary_sha = binary.get("sha256")
    if not isinstance(binary_sha, str) or len(binary_sha) != 64:
        raise ValueError("receipt binary digest missing")
    plan = receipt.get("plan") or {}
    gate_ids = plan.get("gate_ids")
    if (not isinstance(gate_ids, list)
            or not all(isinstance(item, str) and item for item in gate_ids)):
        raise ValueError("receipt plan ids missing")
    if plan.get("digest") != plan_digest(manifest_sha, gate_ids):
        raise ValueError("receipt plan digest mismatch")
    gates = receipt.get("gates")
    if not isinstance(gates, list):
        raise ValueError("receipt gates missing")
    for gate in gates:
        status = gate.get("status")
        if status not in STATUSES:
            raise ValueError(f"receipt gate status {status!r}")
        ok = bool(gate.get("ok"))
        if status == "PASS" and not ok:
            raise ValueError(f"receipt gate ok/status mismatch: {gate.get('gate')}")
        if status in ("FAIL", "BLOCKED") and ok:
            raise ValueError(f"receipt gate ok/status mismatch: {gate.get('gate')}")
        if float(gate.get("seconds", -1)) < 0:
            raise ValueError(f"receipt gate duration invalid: {gate.get('gate')}")
    if [gate.get("gate") for gate in gates] != gate_ids:
        raise ValueError("receipt plan/gate order mismatch")
    counts = _counts(gates)
    if receipt.get("counts") != counts:
        raise ValueError("receipt counts mismatch")
    expected_outcome = ("PASS" if counts["failed"] == 0
                        and counts["blocked"] == 0 else "FAIL")
    if receipt.get("outcome") != expected_outcome:
        raise ValueError("receipt outcome mismatch")
    return True


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        description="Verify a gX gate receipt.")
    parser.add_argument("path")
    args = parser.parse_args()
    try:
        verify(load(args.path))
    except (OSError, ValueError) as error:
        print(f"GATE_RECEIPT: FAIL: {error}", file=sys.stderr)
        sys.exit(1)
    print("GATE_RECEIPT: PASS")
