#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I199 — versioned run receipt: bind the manifest, ordered plan, binary,
#   request scope and per-gate results into one completed record.

import datetime
import hashlib
import json
import math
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


def _finite_nonnegative(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value)) and value >= 0
    except (OverflowError, ValueError):
        return False


def verify(receipt):
    if not isinstance(receipt, dict):
        raise ValueError("receipt is not an object")
    if receipt.get("kind") != KIND:
        raise ValueError("receipt kind mismatch")
    if receipt.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("receipt schema mismatch")
    if receipt.get("completed") is not True:
        raise ValueError("receipt is incomplete")
    manifest = receipt.get("manifest")
    if not isinstance(manifest, dict):
        raise ValueError("receipt manifest invalid")
    manifest_sha = manifest.get("sha256")
    if not isinstance(manifest_sha, str) or len(manifest_sha) != 64:
        raise ValueError("receipt manifest digest missing")
    binary = receipt.get("binary")
    if not isinstance(binary, dict):
        raise ValueError("receipt binary invalid")
    binary_sha = binary.get("sha256")
    if not isinstance(binary_sha, str) or len(binary_sha) != 64:
        raise ValueError("receipt binary digest missing")
    plan = receipt.get("plan")
    if not isinstance(plan, dict):
        raise ValueError("receipt plan missing")
    gate_ids = plan.get("gate_ids")
    if (not isinstance(gate_ids, list) or not gate_ids
            or not all(isinstance(item, str) and item for item in gate_ids)):
        raise ValueError("receipt plan ids missing")
    if len(set(gate_ids)) != len(gate_ids):
        raise ValueError("receipt plan ids duplicate")
    if plan.get("digest") != plan_digest(manifest_sha, gate_ids):
        raise ValueError("receipt plan digest mismatch")
    gates = receipt.get("gates")
    if not isinstance(gates, list):
        raise ValueError("receipt gates missing")
    gate_names = []
    for gate in gates:
        if not isinstance(gate, dict):
            raise ValueError("receipt gate row invalid")
        name = gate.get("gate")
        if not isinstance(name, str) or not name:
            raise ValueError("receipt gate id missing")
        gate_names.append(name)
        status = gate.get("status")
        if status not in STATUSES:
            raise ValueError(f"receipt gate status {status!r}")
        ok = gate.get("ok")
        if not isinstance(ok, bool):
            raise ValueError(f"receipt gate ok not boolean: {name}")
        if status == "PASS" and not ok:
            raise ValueError(f"receipt gate ok/status mismatch: {name}")
        if status in ("FAIL", "BLOCKED") and ok:
            raise ValueError(f"receipt gate ok/status mismatch: {name}")
        seconds = gate.get("seconds")
        if not _finite_nonnegative(seconds):
            raise ValueError(f"receipt gate duration invalid: {name}")
        for flag in ("cached", "retried", "timed_out"):
            if flag in gate and not isinstance(gate[flag], bool):
                raise ValueError(
                    f"receipt gate {flag} flag invalid: {name}")
        if "retry_budget" in gate and (
                isinstance(gate["retry_budget"], bool)
                or not isinstance(gate["retry_budget"], int)
                or gate["retry_budget"] < 0):
            raise ValueError(f"receipt gate retry budget invalid: {name}")
    if gate_names != gate_ids:
        raise ValueError("receipt plan/gate order mismatch")
    if len(set(gate_names)) != len(gate_names):
        raise ValueError("receipt gate ids duplicate")
    for field in ("wall_seconds", "gate_seconds"):
        if not _finite_nonnegative(receipt.get(field)):
            raise ValueError(f"receipt {field} invalid")
    counts = _counts(gates)
    if receipt.get("counts") != counts:
        raise ValueError("receipt counts mismatch")
    expected_outcome = ("PASS" if counts["failed"] == 0
                        and counts["blocked"] == 0 else "FAIL")
    if receipt.get("outcome") != expected_outcome:
        raise ValueError("receipt outcome mismatch")
    return True


def verify_strict(receipt):
    verify(receipt)
    if receipt.get("outcome") != "PASS":
        raise ValueError("strict receipt outcome is not PASS")
    if receipt["counts"].get("cached") != 0:
        raise ValueError("strict receipt contains cached results")
    for gate in receipt["gates"]:
        name = gate["gate"]
        if gate.get("status") != "PASS":
            raise ValueError(f"strict receipt gate is not PASS: {name}")
        if gate.get("cached") is True:
            raise ValueError(f"strict receipt gate is cached: {name}")
        if gate.get("provenance_source") != "dispatcher":
            raise ValueError(
                f"strict receipt gate has non-dispatcher provenance: {name}")
        if gate.get("cache_key") is not None:
            raise ValueError(f"strict receipt gate has cache key: {name}")
        returncode = gate.get("returncode")
        if (isinstance(returncode, bool)
                or not isinstance(returncode, int) or returncode != 0):
            raise ValueError(
                f"strict receipt gate returncode invalid: {name}")
        if gate.get("timed_out") is not False:
            raise ValueError(f"strict receipt gate timed out: {name}")
        if gate.get("retried") is True:
            budget = gate.get("retry_budget")
            if (isinstance(budget, bool)
                    or not isinstance(budget, int) or budget <= 0):
                raise ValueError(
                    f"strict receipt retry budget invalid: {name}")
            first = gate.get("first_verdict")
            if not isinstance(first, str) or not first.strip():
                raise ValueError(
                    f"strict receipt retry first verdict missing: {name}")
            first_seconds = gate.get("first_seconds")
            if (not _finite_nonnegative(first_seconds)
                    or first_seconds > gate["seconds"] + 1e-9):
                raise ValueError(
                    f"strict receipt retry first duration invalid: {name}")
            if gate.get("retry_kind") not in (
                    "solo-failure", "parallel-failure"):
                raise ValueError(
                    f"strict receipt retry kind invalid: {name}")
            if "parallel_verdict" in gate and (
                    not isinstance(gate["parallel_verdict"], str)
                    or not gate["parallel_verdict"].strip()):
                raise ValueError(
                    f"strict receipt retry parallel verdict invalid: {name}")
        elif gate.get("retry_skipped"):
            raise ValueError(
                f"strict receipt PASS gate has skipped retry: {name}")
    return True


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        description="Verify a gX gate receipt.")
    parser.add_argument("path")
    parser.add_argument("--strict", action="store_true",
                        help="require strict uncached dispatcher PASS results")
    args = parser.parse_args()
    try:
        data = load(args.path)
        if args.strict:
            verify_strict(data)
        else:
            verify(data)
    except (OSError, ValueError) as error:
        print(f"GATE_RECEIPT: FAIL: {error}", file=sys.stderr)
        sys.exit(1)
    print("GATE_RECEIPT: PASS")
