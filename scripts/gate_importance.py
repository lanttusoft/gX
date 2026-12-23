#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I281] report-only gate importance and relevance inventory.
#   Joins authoritative manifests/plans/certificates with advisory importance
#   metadata and optional receipt timings. It never selects, skips, rewrites
#   or certifies a gate and never changes gates/plans/receipts/certificates.
"""Report advisory gate importance, relevance and evidence inventory."""

import argparse
import json
from pathlib import Path
import sys

import certify
import gate_manifest
import gate_plan
import gate_receipt
import gates

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_IMPORTANCE = ROOT / "gate_importance.toml"
DEFAULT_PLANS = ROOT / "plans.toml"
DEFAULT_CERTIFICATES = ROOT / "certificates.toml"
DEFAULT_RECEIPT = ROOT / "build" / "receipts" / "check-all.json"
SCHEMA_VERSION = 1
IMPORTANCE_LEVELS = ("I0", "I1", "I2", "I3")
REVIEW_STATUSES = ("proposed", "reviewed")
CADENCES = ("affected", "integration", "periodic", "release", "on-demand")
ALLOWED_METADATA = frozenset((
    "importance", "review_status", "owner", "subjects", "failure_classes",
    "cadence", "evidence_kind", "independence",
))


def _string(value, label, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{label}: must be a string")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{label}: must not be empty")
    return value


def _string_list(value, label, allowed=None):
    if value is None:
        return []
    if not isinstance(value, list) or not all(
            isinstance(item, str) and item.strip() for item in value):
        raise ValueError(f"{label}: must be a string list")
    items = []
    for item in value:
        item = item.strip()
        if item not in items:
            items.append(item)
    if allowed is not None:
        unknown = sorted(set(items) - set(allowed))
        if unknown:
            raise ValueError(
                f"{label}: unknown value(s): {', '.join(unknown)}")
    return items


def load_importance(path=DEFAULT_IMPORTANCE):
    path = Path(path)
    if not path.is_file():
        raise RuntimeError(f"importance metadata missing: {path}")
    if tomllib is None:
        raise RuntimeError(
            "Python 3.11+ tomllib is required for gate_importance.toml")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(
            f"{path}: schema_version must be {SCHEMA_VERSION}")
    raw = data.get("gate", {})
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: [gate.*] entries must be tables")
    entries = {}
    for name, table in sorted(raw.items()):
        if not isinstance(table, dict):
            raise ValueError(f"gate {name}: metadata must be a table")
        unknown = sorted(set(table) - ALLOWED_METADATA)
        if unknown:
            raise ValueError(
                f"gate {name}: unknown field(s): {', '.join(unknown)}")
        label = f"gate {name}"
        importance = _string(table.get("importance"),
                             label + ".importance", required=True)
        if importance not in IMPORTANCE_LEVELS:
            raise ValueError(
                f"{label}.importance: unknown level {importance!r}")
        status = _string(table.get("review_status"),
                         label + ".review_status", required=True)
        if status not in REVIEW_STATUSES:
            raise ValueError(
                f"{label}.review_status: unknown status {status!r}")
        entries[name] = {
            "importance": importance,
            "review_status": status,
            "owner": _string(table.get("owner"), label + ".owner",
                             required=True),
            "subjects": _string_list(table.get("subjects"),
                                     label + ".subjects"),
            "failure_classes": _string_list(
                table.get("failure_classes"),
                label + ".failure_classes"),
            "cadence": _string_list(table.get("cadence"),
                                    label + ".cadence", CADENCES),
            "evidence_kind": _string(table.get("evidence_kind"),
                                     label + ".evidence_kind"),
            "independence": _string(table.get("independence"),
                                    label + ".independence"),
        }
    return {"path": path, "gates": entries}


def _display_path(path):
    path = Path(path)
    try:
        return str(path.resolve().relative_to(ROOT.resolve()))
    except (OSError, ValueError):
        return str(path)


def plan_membership(manifest, plans_path=DEFAULT_PLANS):
    plans_data = gate_plan.load(plans_path)
    gate_plan.verify(plans_data, manifest)
    membership = {gate["name"]: [] for gate in manifest["gates"]}
    counts = {}
    for name, plan in sorted(plans_data["plans"].items()):
        expanded = gate_plan.expand(plan, manifest)
        counts[name] = len(expanded)
        for gate_name in expanded:
            membership.setdefault(gate_name, []).append(name)
    return membership, counts, plans_data


def certificate_membership(manifest, certificates_path=DEFAULT_CERTIFICATES):
    classes = certify.load_classes(certificates_path)
    by_gate = {gate["name"]: [] for gate in manifest["gates"]}
    counts = {}
    for name in sorted(classes):
        resolved = certify.resolve_class(classes, name)
        covered = certify.expand_gates(resolved, manifest["path"])
        counts[name] = len(covered)
        for gate in covered:
            by_gate.setdefault(gate["name"], []).append(name)
    return by_gate, counts


def group_membership(manifest):
    membership = {name: [] for name in manifest["groups"]}
    for gate in manifest["gates"]:
        membership.setdefault(gate["group"], []).append(gate["name"])
    counts = {name: len(names) for name, names in membership.items()}
    return ({name: sorted(names) for name, names in membership.items()},
            counts)


def capability_membership(manifest):
    required_by = {}
    required_for = {}
    mode_capability = []
    for gate in manifest["gates"]:
        if gate["mode"] == "capability":
            mode_capability.append(gate["name"])
        for token in gate["requires"]:
            required_by.setdefault(token, []).append(gate["name"])
        for token in gate["required_for"]:
            required_for.setdefault(token, []).append(gate["name"])
    return {
        "required_by": {name: sorted(names)
                        for name, names in required_by.items()},
        "required_counts": {name: len(names)
                            for name, names in required_by.items()},
        "mode_capability": sorted(mode_capability),
        "required_for": {name: sorted(names)
                         for name, names in required_for.items()},
    }


def load_receipt(path=DEFAULT_RECEIPT, manifest_path=None):
    path = Path(path)
    report = {
        "path": _display_path(path),
        "status": "missing",
        "error": "",
        "outcome": "",
        "plan_name": "",
        "counts": {},
        "wall_seconds": None,
        "gate_seconds": None,
        "gates": {},
        "unmatched": [],
    }
    if not path.is_file():
        return report
    try:
        data = gate_receipt.load(path)
        gate_receipt.verify(data)
    except (OSError, ValueError) as error:
        report["status"] = "invalid"
        report["error"] = str(error)
        return report
    manifest_sha = None
    if manifest_path is not None:
        try:
            manifest_sha = gate_receipt.file_identity(
                manifest_path)["sha256"]
        except OSError:
            manifest_sha = None
    report["status"] = (
        "ok" if manifest_sha is None
        or data.get("manifest", {}).get("sha256") == manifest_sha
        else "manifest-mismatch")
    report.update({
        "outcome": str(data.get("outcome", "")),
        "plan_name": str(data.get("plan_name") or ""),
        "counts": dict(data.get("counts") or {}),
        "wall_seconds": data.get("wall_seconds"),
        "gate_seconds": data.get("gate_seconds"),
    })
    for row in data.get("gates", []):
        name = row.get("gate")
        if not isinstance(name, str):
            continue
        report["gates"][name] = {
            "status": str(row.get("status", "")),
            "seconds": row.get("seconds"),
            "retried": bool(row.get("retried")),
            "cached": bool(row.get("cached")),
        }
    return report


def _full_only_references(manifest, selected_names, changed, tier,
                          metadata_by_name):
    if changed is None or tier in ("full", "all"):
        return []
    references = []
    for gate in manifest["gates"]:
        if gate["name"] in selected_names or "full" not in gate["tiers"]:
            continue
        inputs = gate_manifest.gate_inputs(manifest, gate)
        matches = [path for path in changed
                   if any(gate_manifest.path_matches(path, pattern)
                          for pattern in inputs)]
        if matches:
            metadata = metadata_by_name.get(gate["name"])
            references.append({
                "gate": gate["name"],
                "matched_path": matches[0],
                "tier": list(gate["tiers"]),
                "importance": (metadata["importance"] if metadata
                               else "unclassified"),
            })
    return references


def build_report(manifest, importance, plans_path=DEFAULT_PLANS,
                 certificates_path=DEFAULT_CERTIFICATES,
                 receipt_path=DEFAULT_RECEIPT, tier="quick", changed=None,
                 input_context=None, arguments=None):
    if manifest is None:
        raise RuntimeError("gates.toml missing")
    known = {gate["name"] for gate in manifest["gates"]}
    unknown = sorted(set(importance["gates"]) - known)
    if unknown:
        raise ValueError(
            "gate_importance.toml: unknown gate(s): " + ", ".join(unknown))

    plan_names, plan_counts, _ = plan_membership(manifest, plans_path)
    cert_names, cert_counts = certificate_membership(
        manifest, certificates_path)
    group_names, group_counts = group_membership(manifest)
    capability = capability_membership(manifest)
    receipt = load_receipt(receipt_path, manifest["path"])

    if arguments is not None:
        tier = arguments.tier
        selected = gate_manifest.plan(manifest, tier, changed)
        context = gates.plan_context(
            manifest, arguments, changed, selected, input_context)
    else:
        args = argparse.Namespace(
            tier=tier, changed=None, files=None, no_untracked=False)
        selected = gate_manifest.plan(manifest, tier, changed)
        context = gates.plan_context(
            manifest, args, changed, selected,
            input_context or {
                "mode": "files" if changed is not None else "tier",
                "path_count": len(changed or []),
                "untracked_policy": "not-applicable",
            })
    selected_by_name = {item["gate"]: item["reason"] for item in selected}
    full_only = _full_only_references(
        manifest, set(selected_by_name), changed, tier, importance["gates"])
    full_only_by_name = {item["gate"]: item for item in full_only}

    rows = []
    by_importance = {level: 0 for level in IMPORTANCE_LEVELS}
    by_importance["unclassified"] = 0
    by_review_status = {"proposed": 0, "reviewed": 0, "unclassified": 0}
    selected_importance = {level: 0 for level in IMPORTANCE_LEVELS}
    selected_importance["unclassified"] = 0
    for gate in manifest["gates"]:
        name = gate["name"]
        metadata = importance["gates"].get(name)
        level = metadata["importance"] if metadata else "unclassified"
        by_importance[level] += 1
        by_review_status[metadata["review_status"] if metadata
                         else "unclassified"] += 1
        is_selected = name in selected_by_name
        if is_selected:
            selected_importance[level] += 1
        timing = receipt["gates"].get(name)
        rows.append({
            "name": name,
            "description": gate["description"],
            "script": gate["script"],
            "group": gate["group"],
            "tiers": list(gate["tiers"]),
            "cache": gate["cache"],
            "mode": gate["mode"],
            "inputs": list(gate_manifest.gate_inputs(manifest, gate)),
            "requires": list(gate["requires"]),
            "required_for": list(gate["required_for"]),
            "superseded_by": gate["superseded_by"],
            "plans": plan_names.get(name, []),
            "certificate_classes": cert_names.get(name, []),
            "importance": level,
            "metadata": metadata,
            "selected": is_selected,
            "selection_reason": selected_by_name.get(name, ""),
            "full_only_reference": full_only_by_name.get(name),
            "timing": timing,
        })

    receipt_names = set(receipt["gates"])
    receipt["unmatched"] = sorted(receipt_names - known)
    receipt["matched"] = len(receipt_names & known)
    unmatched_selected = sorted(set(selected_by_name) - receipt_names)
    flags = {
        "shared_harness": sorted(
            name for name, reason in selected_by_name.items()
            if reason.startswith("shared harness:")),
        "unmapped_build_input": sorted(
            name for name, reason in selected_by_name.items()
            if reason.startswith("unmapped build input:")),
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "report_only": True,
        "advisory": True,
        "changes_selection": False,
        "manifest": _display_path(manifest["path"]),
        "plans": {
            "counts": plan_counts,
            "membership": plan_names,
        },
        "certificates": {
            "counts": cert_counts,
            "membership": cert_names,
        },
        "groups": {
            "counts": group_counts,
            "membership": group_names,
        },
        "capabilities": capability,
        "importance_metadata": {
            "path": _display_path(importance["path"]),
            "classified": len(importance["gates"]),
            "unclassified": len(known) - len(importance["gates"]),
            "by_importance": by_importance,
            "by_review_status": by_review_status,
        },
        "selection": {
            "tier": tier,
            "changed": list(changed) if changed is not None else None,
            "context": context,
            "selected_count": len(selected),
            "selected_by_importance": selected_importance,
            "selected_unclassified": sorted(
                name for name in selected_by_name
                if importance["gates"].get(name) is None),
            "gates": selected,
            "flags": flags,
            "full_only_references": full_only,
        },
        "receipt": receipt,
        "receipt_unmatched_selected": unmatched_selected,
        "gates": rows,
    }


def print_human(report):
    meta = report["importance_metadata"]
    counts = meta["by_importance"]
    print(f"GATE_IMPORTANCE: report only — {len(report['gates'])} gates, "
          f"{meta['classified']} classified, {meta['unclassified']} "
          f"unclassified")
    print("  importance: " + " ".join(
        f"{key}={counts[key]}"
        for key in (*IMPORTANCE_LEVELS, "unclassified")))
    review = meta["by_review_status"]
    print("  review: " + " ".join(
        f"{key}={review[key]}"
        for key in ("reviewed", "proposed", "unclassified")))
    plans = report["plans"]["counts"]
    certs = report["certificates"]["counts"]
    print("  plans: " + " ".join(
        f"{name}={count}" for name, count in sorted(plans.items())))
    print("  certificates: " + " ".join(
        f"{name}={count}" for name, count in sorted(certs.items())))
    groups = report["groups"]["counts"]
    print("  groups: " + " ".join(
        f"{name}={count}" for name, count in sorted(groups.items())))
    capability = report["capabilities"]
    print("  capability_requires: " + " ".join(
        f"{name}={count}"
        for name, count in sorted(capability["required_counts"].items())))
    print("  capability_mode: " + ", ".join(
        capability["mode_capability"]))
    if capability["required_for"]:
        print("  required_for: " + " ".join(
            f"{name}={len(names)}"
            for name, names in sorted(capability["required_for"].items())))
    selection = report["selection"]
    print(gates.format_plan_context(selection["context"]))
    print(f"  selected_by_importance: " + " ".join(
        f"{key}={selection['selected_by_importance'][key]}"
        for key in (*IMPORTANCE_LEVELS, "unclassified")))
    flags = selection["flags"]
    print(f"  flags: shared_harness={len(flags['shared_harness'])} "
          f"unmapped_build_input={len(flags['unmapped_build_input'])}")
    if selection["selected_unclassified"]:
        print("  selected unclassified: " + ", ".join(
            selection["selected_unclassified"]))
    for item in selection["gates"]:
        row = next(gate for gate in report["gates"]
                   if gate["name"] == item["gate"])
        label = row["importance"]
        if row["metadata"] is None:
            label = "unclassified"
        timing = row["timing"]
        seconds = (f"{timing['seconds']:.1f}s"
                   if timing and isinstance(timing.get("seconds"),
                                            (int, float)) else "-")
        print(f"  {item['gate']:24s} [{label:12s}] {seconds:>7s} "
              f"{item['reason']}")
    refs = selection["full_only_references"]
    if refs:
        print("  full-only matches not selected (tier "
              f"{selection['tier']}):")
        for item in refs:
            print(f"    {item['gate']:22s} [{item['importance']}] "
                  f"({item['matched_path']})")
    receipt = report["receipt"]
    if receipt["status"] == "missing":
        print(f"  receipt: missing ({receipt['path']})")
    elif receipt["status"] == "invalid":
        print(f"  receipt: invalid ({receipt['error']})")
    else:
        print(f"  receipt: {receipt['status']} ({receipt['path']}) "
              f"plan={receipt['plan_name'] or '-'} "
              f"outcome={receipt['outcome'] or '-'} "
              f"matched={receipt['matched']} "
              f"unmatched={len(receipt['unmatched'])}")
        if report["receipt_unmatched_selected"] and receipt["status"] in (
                "ok", "manifest-mismatch"):
            print("  selected gates without receipt timing: "
                  + ", ".join(report["receipt_unmatched_selected"]))
    print("  policy: advisory only; no gate selection, cache, receipt or "
          "certificate rule changed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=None,
                        help="gate manifest path (default: gates.toml)")
    parser.add_argument("--plans", type=Path, default=DEFAULT_PLANS,
                        help="plan manifest path")
    parser.add_argument("--certificates", type=Path,
                        default=DEFAULT_CERTIFICATES,
                        help="certificate manifest path")
    parser.add_argument("--importance", type=Path, default=DEFAULT_IMPORTANCE,
                        help="advisory importance metadata path")
    parser.add_argument("--receipt", type=Path, default=DEFAULT_RECEIPT,
                        help="optional receipt to join timings from")
    parser.add_argument("--tier", default="quick",
                        choices=gate_manifest.TIERS)
    plan_diff = parser.add_mutually_exclusive_group()
    plan_diff.add_argument("--changed", metavar="REF",
                           help="Git ref to diff against; omit for full tier")
    plan_diff.add_argument("--files", metavar="PATHS",
                           help="comma-separated changed paths")
    parser.add_argument("--no-untracked", action="store_true")
    parser.add_argument("--json", action="store_true")
    arguments = parser.parse_args(argv)
    try:
        manifest = gate_manifest.load(arguments.manifest)
        if manifest is None:
            raise RuntimeError(
                f"gate manifest missing: "
                f"{arguments.manifest or gate_manifest.MANIFEST_PATH}")
        importance = load_importance(arguments.importance)
        changed, input_context = gates.plan_input(arguments)
        report = build_report(
            manifest, importance, arguments.plans, arguments.certificates,
            arguments.receipt, arguments.tier, changed, input_context,
            arguments)
        if arguments.json:
            print(json.dumps(report, indent=2))
        else:
            print_human(report)
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"GATE_IMPORTANCE: FAIL — {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
