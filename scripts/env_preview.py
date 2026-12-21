#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I270] build-free local capability preview using the existing
#   gate manifest and capability probes; report-only, never installs tools.
"""Preview local gate prerequisites and capability skips without building."""

import argparse
import json
import sys
from pathlib import Path

import gate_capabilities
import gate_manifest


ROOT = Path(__file__).resolve().parents[1]


def gate_capability_status(meta, capability_results, context="local",
                           explicit=False):
    """Mirror audit_summary capability semantics without loading gate runner."""
    mode = meta.get("mode", "required")
    if mode == "opt-in" and not explicit:
        return "SKIP", "opt-in gate not requested"
    if mode == "release-only" and context != "release" and not explicit:
        return "SKIP", "release-only gate outside release context"
    requires = meta.get("requires", [])
    missing = [
        name for name in requires
        if not capability_results.get(name, {}).get("available", False)
    ]
    if not missing:
        return "PASS", ""
    detail = "; ".join(
        "%s: %s" % (name, capability_results.get(name, {}).get(
            "detail", "unavailable"))
        for name in missing)
    required_for = set(meta.get("required_for", []))
    if explicit or mode == "required" or context in required_for:
        return "BLOCKED", detail
    return "SKIP", detail


def build_report(manifest, probes=None, context="local"):
    if context not in gate_manifest.CONTEXTS:
        raise ValueError("unknown gate context: %s" % context)
    results = gate_capabilities.probe_all(gate_capabilities.describe(), probes)
    by_name = {item["name"]: item for item in results}
    requirements = {}
    status_counts = {"PASS": 0, "SKIP": 0, "BLOCKED": 0}
    for gate in manifest["gates"]:
        status, reason = gate_capability_status(
            gate, by_name, context=context)
        status_counts[status] += 1
        for capability in gate["requires"]:
            entry = requirements.setdefault(capability, {
                "capability": capability,
                "available": by_name[capability]["available"],
                "detail": by_name[capability]["detail"],
                "gate_count": 0,
                "blocked_count": 0,
                "skip_count": 0,
                "gates": [],
            })
            entry["gate_count"] += 1
            entry["gates"].append(gate["name"])
            if status == "BLOCKED":
                entry["blocked_count"] += 1
            elif status == "SKIP":
                entry["skip_count"] += 1
    requirement_rows = []
    for capability in sorted(requirements):
        row = dict(requirements[capability])
        row["gates"] = sorted(row["gates"])
        requirement_rows.append(row)
    return {
        "schema": 1,
        "context": context,
        "manifest": Path(manifest.get("path", "gates.toml")).name,
        "gate_count": len(manifest["gates"]),
        "capabilities": results,
        "requirements": requirement_rows,
        "status_counts": status_counts,
        "skip_semantics": (
            "required or context-required missing capability => BLOCKED; "
            "optional capability => SKIP; opt-in/release-only outside request "
            "=> SKIP; available or not required => PASS"),
        "report_only": True,
    }


def format_report(report):
    lines = [
        "ENV_PREVIEW: context=%s manifest=%s gates=%d"
        % (report["context"], report["manifest"], report["gate_count"]),
        "capabilities:",
    ]
    for item in report["capabilities"]:
        lines.append("  %-18s %-3s %s" % (
            item["name"], "yes" if item["available"] else "no",
            item["detail"]))
    lines.append("requirements:")
    if not report["requirements"]:
        lines.append("  (none declared)")
    for row in report["requirements"]:
        lines.append(
            "  %-18s available=%-3s gates=%d blocked=%d skip=%d" % (
                row["capability"], "yes" if row["available"] else "no",
                row["gate_count"], row["blocked_count"], row["skip_count"]))
    counts = report["status_counts"]
    lines.append("local gate preview: PASS=%d SKIP=%d BLOCKED=%d" % (
        counts["PASS"], counts["SKIP"], counts["BLOCKED"]))
    lines.append("skip semantics: " + report["skip_semantics"])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", help="manifest path (default: gates.toml)")
    parser.add_argument("--context", choices=gate_manifest.CONTEXTS,
                        default="local")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = gate_manifest.load(args.manifest)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"ENV_PREVIEW: manifest error: {error}", file=sys.stderr)
        return 2
    if manifest is None:
        print("ENV_PREVIEW: manifest missing: %s"
              % (args.manifest or gate_manifest.MANIFEST_PATH),
              file=sys.stderr)
        return 2
    try:
        report = build_report(manifest, context=args.context)
    except ValueError as error:
        print(f"ENV_PREVIEW: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
