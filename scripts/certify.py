#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I071 certificate classes. A class is an additive evidence template;
#   an issued certificate is one immutable instance at a commit/environment.
#   Named tiers are reserved classes, not separate code paths. No gate logic
#   is duplicated here: gate coverage resolves from gates.toml.
"""Resolve gX certificate classes and issue CERTIFIED / NOT CERTIFIED artifacts."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None

import gate_manifest
import gate_plan
import gate_receipt


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "certificates.toml"
DEFAULT_GATES = ROOT / "gates.toml"
DEFAULT_PLANS = ROOT / "plans.toml"
DEFAULT_BINARY = ROOT / "build" / "gX_build"
DEFAULT_OUTPUT = ROOT / "certificates"
SCHEMA_VERSION = 1
RESERVED = ("bronze", "silver", "gold", "platinum", "diamond")
ISSUE_MODES = ("auto", "owner-only")
STATUS_VALUES = ("PASS", "FAIL", "SKIP", "BLOCKED", "NOT-APPLICABLE", "MISSING")


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError(f"invalid UTC stamp: {value!r}")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=False)


def git_value(root, *args):
    result = _git(root, *args)
    if result.returncode != 0:
        return ""
    return result.stdout.decode("utf-8", "replace").strip()


def git_dirty(root):
    result = _git(root, "status", "--porcelain")
    return bool(result.stdout.strip()) if result.returncode == 0 else True


def load_classes(path=DEFAULT_MANIFEST):
    if tomllib is None:
        raise RuntimeError("Python 3.11+ tomllib is required for certificates.toml")
    path = Path(path)
    if not path.is_file():
        raise RuntimeError(f"certificate manifest missing: {path}")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"{path}: schema_version must be {SCHEMA_VERSION}")
    raw = data.get("class", {})
    if not isinstance(raw, dict) or "base" not in raw:
        raise ValueError(f"{path}: [class.base] is required")
    classes = {}
    for name, entry in raw.items():
        if not isinstance(entry, dict):
            raise ValueError(f"class {name}: entry must be a table")
        item = {
            "name": name,
            "description": entry.get("description", ""),
            "extends": entry.get("extends", ""),
            "provenance": list(entry.get("provenance", [])),
            "evidence": list(entry.get("evidence", [])),
            "gates": list(entry.get("gates", [])),
            "gate_groups": list(entry.get("gate_groups", [])),
            "gate_tier": entry.get("gate_tier", ""),
            "receipt_plan": entry.get("receipt_plan", ""),
            "bound_evidence": list(entry.get("bound_evidence", [])),
            "issue": entry.get("issue", "auto"),
        }
        if item["issue"] not in ISSUE_MODES:
            raise ValueError(f"class {name}: unknown issue mode {item['issue']}")
        if item["extends"] and item["extends"] not in raw:
            raise ValueError(f"class {name}: unknown parent {item['extends']}")
        if item["extends"] == name:
            raise ValueError(f"class {name}: self-parent")
        if not all(isinstance(value, str)
                   for value in item["provenance"] + item["evidence"]
                   + item["gates"] + item["gate_groups"]
                   + item["bound_evidence"]):
            raise ValueError(f"class {name}: requirement lists must be strings")
        if not isinstance(item["receipt_plan"], str):
            raise ValueError(f"class {name}: receipt_plan must be a string")
        classes[name] = item
    for name in RESERVED:
        if name not in classes:
            raise ValueError(f"reserved certificate class missing: {name}")
    validate_chain(classes, "bronze", "base")
    validate_chain(classes, "silver", "bronze")
    validate_chain(classes, "gold", "silver")
    validate_chain(classes, "platinum", "gold")
    validate_chain(classes, "diamond", "platinum")
    for name in classes:
        chain = class_chain(classes, name)
        if len(set(chain)) != len(chain):
            raise ValueError(f"class {name}: extends cycle: {' -> '.join(chain)}")
    return classes


def load_evidence_commands(path=DEFAULT_MANIFEST):
    if tomllib is None:
        raise RuntimeError("Python 3.11+ tomllib is required for certificates.toml")
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    raw = data.get("evidence_commands", {})
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: [evidence_commands] must be a table")
    commands = {}
    for name, command in raw.items():
        if (not isinstance(command, list) or not command
                or not all(isinstance(item, str) and item for item in command)):
            raise ValueError(
                f"{path}: evidence_commands.{name} must be a command list")
        commands[name] = list(command)
    return commands


def validate_chain(classes, child, parent):
    if classes[child]["extends"] != parent:
        raise ValueError(f"class {child}: must extend {parent}")


def class_chain(classes, name):
    chain = []
    seen = set()
    current = name
    while current:
        if current in seen:
            chain.append(current)
            break
        seen.add(current)
        chain.append(current)
        current = classes[current]["extends"]
    return list(reversed(chain))


def merge_requirement(target, source, field, class_name):
    if field in ("gate_tier", "receipt_plan"):
        if source[field]:
            if target[field] and target[field] != source[field]:
                raise ValueError(
                    f"class {class_name}: cannot replace inherited {field} "
                    f"{target[field]!r} with {source[field]!r}")
            target[field] = source[field]
        return
    for value in source[field]:
        if value not in target[field]:
            target[field].append(value)


def resolve_class(classes, name):
    if name not in classes:
        raise ValueError(f"unknown certificate class: {name}")
    chain = class_chain(classes, name)
    resolved = {
        "class": name,
        "class_chain": chain,
        "description": classes[name]["description"],
        "provenance": [],
        "evidence": [],
        "gates": [],
        "gate_groups": [],
        "gate_tier": "",
        "receipt_plan": "",
        "bound_evidence": [],
        "issue": "auto",
    }
    for current in chain:
        item = classes[current]
        for field in ("provenance", "evidence", "gates", "gate_groups",
                      "bound_evidence"):
            merge_requirement(resolved, item, field, name)
        for field in ("gate_tier", "receipt_plan"):
            if item[field]:
                merge_requirement(resolved, item, field, name)
        if item["issue"] == "owner-only":
            resolved["issue"] = "owner-only"
    for field in ("provenance", "evidence", "gates", "gate_groups",
                  "bound_evidence"):
        resolved[field] = sorted(set(resolved[field]))
    return resolved


def expand_gates(resolved, gates_path=DEFAULT_GATES):
    manifest = gate_manifest.load(gates_path)
    if manifest is None:
        raise RuntimeError(f"gate manifest missing: {gates_path}")
    selected = []
    if resolved["gate_tier"]:
        selected = gate_manifest.select_tier(manifest, resolved["gate_tier"])
        if resolved["gate_groups"]:
            allowed = set(resolved["gate_groups"])
            selected = [gate for gate in selected
                        if gate["group"] in allowed]
    by_name = {gate["name"]: gate for gate in manifest["gates"]}
    for name in resolved["gates"]:
        if name not in by_name:
            raise ValueError(f"class {resolved['class']}: unknown gate {name}")
        if name not in {gate["name"] for gate in selected}:
            selected.append(by_name[name])
    return sorted(selected, key=lambda gate: gate["name"])


def _status(value):
    text = str(value).strip().upper()
    if text in ("PASS", "PASSED", "OK", "CERTIFIED"):
        return "PASS"
    if text in ("FAIL", "FAILED", "ERROR"):
        return "FAIL"
    if text in ("SKIP", "SKIPPED"):
        return "SKIP"
    if text in ("BLOCKED", "MISSING", "NOT-RUN"):
        return "BLOCKED"
    if text in ("NOT-APPLICABLE", "N/A", "NA"):
        return "NOT-APPLICABLE"
    return text or "MISSING"


def load_audit(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    results = {}
    gates = data.get("gates")
    if isinstance(gates, list):
        for item in gates:
            if not isinstance(item, dict):
                continue
            name = item.get("gate") or item.get("name")
            if not name:
                continue
            if "status" in item:
                status = _status(item["status"])
            elif "ok" in item:
                status = "PASS" if item["ok"] else "FAIL"
            else:
                status = _status(item.get("verdict", "MISSING"))
            results[name] = status
    elif isinstance(gates, dict):
        for name, value in gates.items():
            results[name] = _status(value)
    return results


def load_receipts(paths, manifest_sha256, provenance):
    """Load completed receipts bound to this manifest, binary and commit."""
    statuses = {}
    metadata = []
    raw = []
    for path in paths:
        data = gate_receipt.load(path)
        gate_receipt.verify(data)
        if data["manifest"]["sha256"] != manifest_sha256:
            raise ValueError(f"receipt manifest mismatch: {path}")
        expected_binary = provenance.get("binary_hash")
        if expected_binary and data["binary"]["sha256"] != expected_binary:
            raise ValueError(f"receipt binary mismatch: {path}")
        commit = provenance.get("commit")
        if commit and data["git"].get("head") != commit:
            raise ValueError(f"receipt commit mismatch: {path}")
        if provenance.get("clean_tree") and data["git"].get("tracked_dirty") is not False:
            raise ValueError(f"receipt came from a dirty or unrecorded tree: {path}")
        for gate in data["gates"]:
            name = gate["gate"]
            status = _status(gate["status"])
            if name in statuses and statuses[name] != status:
                raise ValueError(f"conflicting receipt status for {name}")
            statuses[name] = status
        metadata.append({
            "path": str(Path(path)),
            "sha256": sha256_file(path),
            "run_id": data["run_id"],
            "plan_name": data.get("plan_name"),
            "plan_digest": data["plan"]["digest"],
            "outcome": data["outcome"],
            "counts": data["counts"],
            "manifest_sha256": data["manifest"]["sha256"],
            "binary_sha256": data["binary"]["sha256"],
            "git_head": data["git"].get("head"),
            "tracked_dirty": data["git"].get("tracked_dirty"),
        })
        raw.append(data)
    metadata.sort(key=lambda item: (item["path"], item["run_id"]))
    return statuses, metadata, raw


def merge_receipt_statuses(summary, receipts):
    for name, status in receipts.items():
        if name in summary and summary[name] != status:
            raise ValueError(
                f"summary/receipt status conflict for {name}: "
                f"{summary[name]} != {status}")
        summary[name] = status
    return summary


def canonical_plan(plan_name, plans_path=DEFAULT_PLANS,
                   gates_path=DEFAULT_GATES):
    plans = gate_plan.load(plans_path)["plans"]
    plan = plans.get(plan_name)
    if plan is None:
        raise ValueError(f"unknown receipt plan: {plan_name}")
    manifest = gate_manifest.load(gates_path)
    if manifest is None:
        raise RuntimeError(f"gate manifest missing: {gates_path}")
    return gate_plan.expand(plan, manifest), plan


def apply_receipt_requirement(record, receipts, plan_name, canonical=None,
                              policy=None):
    #ai: GX-I199 — a receipt must be the canonical, strict, uncached plan
    #    expansion for this context. Labels and pooled partial coverage are not
    #    enough; a covering FAIL receipt cannot be offset by an empty PASS one.
    names = {gate["name"] for gate in record["gate_results"]}
    if canonical is None or policy is None:
        try:
            expected, plan = canonical_plan(plan_name)
        except (OSError, ValueError, RuntimeError):
            expected, plan = None, None
        if canonical is None:
            canonical = expected
        if policy is None:
            policy = plan
    covering = []
    failed = []
    invalid = []
    if canonical is None or policy is None:
        record["missing"].append(f"receipt-plan:{plan_name}")
    else:
        for receipt in receipts:
            request = receipt.get("request") or {}
            receipt_context = receipt.get("context")
            request_context = request.get("context")
            if request.get("plan") != plan_name:
                continue
            if list(receipt.get("plan", {}).get("gate_ids", [])) != list(canonical):
                continue
            if (request.get("mode") != "plan"
                    or request.get("strict") is not True
                    or request.get("cache") is not False
                    or receipt_context != policy.get("context")
                    or (request_context is not None
                        and request_context != receipt_context)
                    or request.get("only") or request.get("exclude")):
                continue
            if receipt.get("outcome") != "PASS":
                failed.append(receipt)
                continue
            try:
                gate_receipt.verify_strict(receipt)
            except ValueError:
                invalid.append(receipt)
                continue
            covering.append(receipt)
        if not covering:
            if invalid:
                record["failures"].append(f"receipt-result:{plan_name}")
            elif failed:
                record["failures"].append(f"receipt-plan:{plan_name}")
            else:
                record["missing"].append(f"receipt-plan:{plan_name}")
    if covering:
        covered = set()
        for receipt in covering:
            covered.update(receipt["plan"]["gate_ids"])
        for name in sorted(names - covered):
            record["missing"].append(f"receipt:{name}")
    record["missing"] = sorted(set(record["missing"]))
    record["failures"] = sorted(set(record["failures"]))
    record["verdict"] = ("CERTIFIED"
                         if not record["missing"] and not record["failures"]
                         else "NOT CERTIFIED")
    return record


def load_evidence_file(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = {}
    bindings = {}
    if isinstance(data, dict) and isinstance(data.get("evidence"), list):
        source = data["evidence"]
    elif isinstance(data, dict) and "name" in data and "status" in data:
        source = [data]
    elif isinstance(data, dict):
        source = []
        for name, value in data.items():
            if isinstance(value, dict):
                items[name] = _status(value.get("status", value.get("result")))
            else:
                items[name] = _status(value)
            #ai: GX-I199 — a status-only entry clears any earlier binding for
            #    the same name; the winning status and binding stay together.
            bindings[name] = None
    else:
        source = []
    for item in source:
        if isinstance(item, dict) and item.get("name"):
            name = item["name"]
            items[name] = _status(item.get("status", item.get("result")))
            binding = item.get("binding")
            bindings[name] = binding if isinstance(binding, dict) else None
    return items, sha256_file(path), bindings


def load_evidence_files(paths):
    items = {}
    bindings = {}
    files = []
    for path in paths:
        found, digest, found_bindings = load_evidence_file(path)
        items.update(found)
        bindings.update(found_bindings)
        files.append({"path": str(Path(path)), "sha256": digest})
    return items, files, bindings


def parse_evidence_values(values):
    items = {}
    for value in values:
        if "=" not in value:
            raise ValueError(f"evidence must be NAME=STATUS: {value!r}")
        name, status = value.split("=", 1)
        if not name.strip():
            raise ValueError(f"empty evidence name: {value!r}")
        items[name.strip()] = _status(status)
    return items


def merge_inline_evidence(statuses, bindings, values):
    #ai: GX-I199 — an inline status replaces the captured status; it must not
    #    inherit the captured binding, or FAIL + inline PASS could certify.
    inline = parse_evidence_values(values)
    statuses.update(inline)
    for name in inline:
        bindings.pop(name, None)
    return inline


def environment_info():
    uname = os.uname() if hasattr(os, "uname") else None
    return {
        "platform": platform.platform(),
        "machine": uname.machine if uname else platform.machine(),
        "python": platform.python_version(),
        "display": os.environ.get("DISPLAY", ""),
    }


def provenance_info(commit="", tree_hash="", binary="", root=ROOT):
    head = git_value(root, "rev-parse", "HEAD")
    revision = commit or head
    #ai: GX-I199 — explicit provenance cannot relabel a current checkout; the
    #    claimed commit and tree must belong to the checked-out revision.
    if commit and commit != head:
        raise ValueError("--commit must match the checked-out HEAD")
    tree = git_value(root, "rev-parse", f"{revision}^{{tree}}")
    if not tree:
        raise ValueError(f"unknown commit: {revision}")
    if tree_hash and tree_hash != tree:
        raise ValueError("--tree-hash does not belong to the commit")
    dirty = git_dirty(root)
    binary_path = Path(binary) if binary else DEFAULT_BINARY
    binary_hash = sha256_file(binary_path) if binary_path.is_file() else ""
    return {
        "commit": revision,
        "tree_hash": tree,
        "binary": str(binary_path),
        "binary_hash": binary_hash,
        "clean_tree": not dirty,
        "environment": environment_info(),
    }


def evaluate(resolved, gates, audit_statuses, evidence_statuses, provenance,
             evidence_bindings=None, evidence_commands=None):
    gate_results = []
    missing = []
    failures = []
    for gate in gates:
        status = audit_statuses.get(gate["name"], "MISSING")
        gate_results.append({"name": gate["name"], "status": status})
        if status == "PASS":
            continue
        if status == "FAIL":
            failures.append(gate["name"])
        else:
            missing.append(gate["name"])
    evidence_results = []
    for name in resolved["evidence"]:
        status = evidence_statuses.get(name, "MISSING")
        evidence_results.append({"name": name, "status": status})
        if status == "PASS":
            continue
        if status == "FAIL":
            failures.append(name)
        else:
            missing.append(name)
    for name in resolved["provenance"]:
        if name == "clean_tree":
            if provenance.get("clean_tree") is not True:
                missing.append("clean_tree")
        elif name == "environment":
            if not provenance.get("environment"):
                missing.append("environment")
        elif not provenance.get(name):
            missing.append(name)
    #ai: GX-I199 — a bound evidence name must carry the same commit, tree,
    #    clean state and binary as the certificate, not just a PASS status.
    bindings = evidence_bindings or {}
    commands = evidence_commands or {}
    for name in resolved.get("bound_evidence", []):
        if evidence_statuses.get(name) != "PASS":
            continue
        binding = bindings.get(name)
        required = ("commit", "tree_hash", "tracked_dirty", "binary_sha256",
                    "command", "exit_code", "timed_out", "log_path",
                    "log_sha256")
        if (not isinstance(binding, dict)
                or any(key not in binding for key in required)):
            missing.append(f"evidence-binding:{name}")
            continue
        if (not isinstance(binding["tracked_dirty"], bool)
                or not binding["commit"] or not binding["tree_hash"]
                or not isinstance(binding["binary_sha256"], str)
                or len(binding["binary_sha256"]) != 64
                or not isinstance(binding["command"], list)
                or not binding["command"]
                or binding["exit_code"] != 0
                or binding["timed_out"] is not False
                or not binding["log_path"]
                or not isinstance(binding["log_sha256"], str)
                or len(binding["log_sha256"]) != 64):
            missing.append(f"evidence-binding:{name}")
            continue
        expected = commands.get(name)
        if expected is None:
            missing.append(f"evidence-command:{name}")
            continue
        if list(binding["command"]) != list(expected):
            failures.append(f"evidence-command:{name}")
            continue
        log = Path(binding["log_path"])
        if not log.is_file() or sha256_file(log) != binding["log_sha256"]:
            missing.append(f"evidence-log:{name}")
            continue
        if binding["commit"] != provenance.get("commit"):
            failures.append(f"evidence-commit:{name}")
        if binding["tree_hash"] != provenance.get("tree_hash"):
            failures.append(f"evidence-tree:{name}")
        if binding["tracked_dirty"] and provenance.get("clean_tree") is True:
            failures.append(f"evidence-dirty:{name}")
        if binding["binary_sha256"] != provenance.get("binary_hash"):
            failures.append(f"evidence-binary:{name}")
    if resolved["issue"] == "owner-only" and "owner-signoff" not in resolved["evidence"]:
        missing.append("owner-signoff")
    missing = sorted(set(missing))
    failures = sorted(set(failures))
    return gate_results, evidence_results, missing, failures


def certificate(resolved, gates, provenance, audit_statuses, evidence_statuses,
                evidence_files=None, utc="", receipts=None,
                evidence_bindings=None, evidence_commands=None):
    gate_results, evidence_results, missing, failures = evaluate(
        resolved, gates, audit_statuses, evidence_statuses, provenance,
        evidence_bindings, evidence_commands)
    verdict = "CERTIFIED" if not missing and not failures else "NOT CERTIFIED"
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "gx-certificate",
        "class": resolved["class"],
        "class_chain": resolved["class_chain"],
        "utc": utc or utc_now(),
        "commit": provenance["commit"],
        "tree_hash": provenance["tree_hash"],
        "binary": provenance["binary"],
        "binary_hash": provenance["binary_hash"],
        "clean_tree": provenance["clean_tree"] is True,
        "environment": provenance["environment"],
        "requirements": {
            "provenance": resolved["provenance"],
            "gate_tier": resolved["gate_tier"],
            "receipt_plan": resolved.get("receipt_plan", ""),
            "gate_groups": resolved["gate_groups"],
            "gates": [gate["name"] for gate in gates],
            "evidence": resolved["evidence"],
            "bound_evidence": resolved.get("bound_evidence", []),
            "issue": resolved["issue"],
        },
        "gate_results": gate_results,
        "evidence_results": evidence_results,
        "evidence_files": sorted(evidence_files or [],
                                 key=lambda item: item["path"]),
        "receipts": sorted(receipts or [],
                           key=lambda item: item["path"]),
        "missing": missing,
        "failures": failures,
        "verdict": verdict,
    }


def output_path(record, directory=DEFAULT_OUTPUT):
    stamp = record["utc"].replace("-", "").replace(":", "")
    revision = (record["commit"] or "unknown")[:12]
    return Path(directory) / f"{stamp}-{revision}-{record['class']}.json"


def write_record(record, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
    return path


def check_manifest(path=DEFAULT_MANIFEST, gates_path=DEFAULT_GATES):
    classes = load_classes(path)
    commands = load_evidence_commands(path)
    for name in classes:
        resolved = resolve_class(classes, name)
        expand_gates(resolved, gates_path)
        for evidence in resolved["bound_evidence"]:
            if evidence not in resolved["evidence"]:
                raise ValueError(
                    f"class {name}: bound evidence {evidence} is not required")
            if evidence not in commands:
                raise ValueError(
                    f"class {name}: no command for bound evidence {evidence}")
    return classes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--gates", type=Path, default=DEFAULT_GATES)
    parser.add_argument("--class", dest="cert_class")
    parser.add_argument("--check", action="store_true",
                        help="validate the class manifest and exit")
    parser.add_argument("--list", action="store_true",
                        help="list classes and exit")
    parser.add_argument("--audit-json", type=Path, action="append", default=[],
                        help="audit_summary.py --json evidence")
    parser.add_argument("--evidence-json", type=Path, action="append", default=[],
                        help="JSON evidence bundle (repeatable)")
    parser.add_argument("--evidence", action="append", default=[],
                        metavar="NAME=STATUS",
                        help="inline evidence assertion (repeatable)")
    parser.add_argument("--receipt", action="append", default=[],
                        type=Path, help="completed gate receipt (repeatable)")
    parser.add_argument("--require-receipt-plan", default="",
                        help="require this named plan to cover every class gate")
    parser.add_argument("--commit", default="")
    parser.add_argument("--tree-hash", default="")
    parser.add_argument("--binary", default="")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--utc", default="")
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        classes = load_classes(args.manifest)
        if args.check:
            check_manifest(args.manifest, args.gates)
            print(f"CERTIFY: PASS — {len(classes)} classes, reserved ladder intact")
            return 0
        if args.list:
            for name in sorted(classes):
                resolved = resolve_class(classes, name)
                gates = expand_gates(resolved, args.gates)
                print(f"{name:16s} tier={resolved['gate_tier'] or '-':8s} "
                      f"gates={len(gates):3d} evidence={len(resolved['evidence']):2d} "
                      f"issue={resolved['issue']}")
            return 0
        if not args.cert_class:
            parser.error("--class is required unless --check or --list is used")
        resolved = resolve_class(classes, args.cert_class)
        gates = expand_gates(resolved, args.gates)
        audit_statuses = {}
        for path in args.audit_json:
            audit_statuses.update(load_audit(path))
        evidence_statuses, evidence_files, evidence_bindings = \
            load_evidence_files(args.evidence_json)
        merge_inline_evidence(evidence_statuses, evidence_bindings,
                              args.evidence)
        evidence_commands = load_evidence_commands(args.manifest)
        provenance = provenance_info(args.commit, args.tree_hash, args.binary)
        receipt_statuses, receipt_metadata, raw_receipts = load_receipts(
            args.receipt, sha256_file(args.gates), provenance)
        audit_statuses = merge_receipt_statuses(
            audit_statuses, receipt_statuses)
        record = certificate(resolved, gates, provenance, audit_statuses,
                             evidence_statuses, evidence_files, args.utc,
                             receipt_metadata, evidence_bindings,
                             evidence_commands)
        if (resolved["receipt_plan"] and args.require_receipt_plan
                and args.require_receipt_plan != resolved["receipt_plan"]):
            parser.error(
                "--require-receipt-plan cannot replace the class plan")
        required_plan = (resolved["receipt_plan"]
                         or args.require_receipt_plan)
        if required_plan:
            apply_receipt_requirement(record, raw_receipts, required_plan)
            record["receipt_requirement"] = required_plan
        if args.json:
            print(json.dumps(record, indent=2, sort_keys=True))
        if not args.no_write:
            path = args.out or output_path(record)
            write_record(record, path)
            if not args.json:
                print(f"CERTIFY: {record['verdict']} — {path}")
        if record["verdict"] != "CERTIFIED":
            for item in record["missing"]:
                print(f"  missing: {item}", file=sys.stderr)
            for item in record["failures"]:
                print(f"  failed: {item}", file=sys.stderr)
            return 1
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f"CERTIFY: FAIL — {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
