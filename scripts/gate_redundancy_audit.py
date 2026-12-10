#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: tooling-only gate redundancy/implication audit. It validates the explicit
#   superseded_by DAG, rejects duplicate commands and unsafe full-tier
#   removals, and reports overlap clusters as advisory information. It never
#   selects or skips a gate; gate_manifest.select_tier remains the only
#   selection path and the explicit edges stay its only skip evidence.
#ai: edge validation follows the GX-I055 implication-DAG rule: reject
#   self-edges and directed cycles with a reported path, but keep this audit
#   separate from claim-level evidence and never upgrade gate evidence.

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import gate_manifest


ROOT = gate_manifest.ROOT
MAKEFILE = ROOT / "Makefile"
GATE_TIERS = ("quick", "full", "compute", "tooling", "diagnostic")
QUICK_FLAG = "--quick"
OPERATIONAL_TARGETS = ("check", "check-cpu", "check-fast")
SCRIPT_RE = re.compile(r"scripts/([A-Za-z0-9_./-]+\.py)")
NESTED_TARGET_RE = re.compile(r"\$\(MAKE\)\s+-s\s+([A-Za-z0-9_.-]+)")


def duplicate_commands(manifest):
    groups = defaultdict(list)
    for gate in manifest["gates"]:
        groups[(gate["script"], tuple(gate["args"]))].append(gate["name"])
    duplicates = []
    for (script, args), names in sorted(groups.items()):
        if len(names) > 1:
            duplicates.append({
                "script": script,
                "args": list(args),
                "gates": sorted(names),
            })
    return duplicates


def supersede_graph(manifest):
    graph = defaultdict(list)
    for gate in manifest["gates"]:
        target = gate["superseded_by"]
        if isinstance(target, str) and target:
            graph[gate["name"]].append(target)
    return graph


def find_cycles(graph):
    #ai: three-colour DFS; the active stack preserves the cycle path so a
    #   failure names the circular edge instead of only reporting its nodes.
    colour = {}
    stack = []
    cycles = []
    seen = set()

    def visit(node):
        colour[node] = 1
        stack.append(node)
        for target in graph.get(node, []):
            state = colour.get(target, 0)
            if state == 0:
                visit(target)
            elif state == 1:
                start = stack.index(target)
                cycle = tuple(stack[start:] + [target])
                if cycle not in seen:
                    seen.add(cycle)
                    cycles.append(list(cycle))
        stack.pop()
        colour[node] = 2

    for node in graph:
        if colour.get(node, 0) == 0:
            visit(node)
    return cycles


def selection_diff(manifest, tier):
    expected = {gate["name"] for gate in manifest["gates"]
                if tier in gate["tiers"]}
    actual = {gate["name"] for gate in gate_manifest.select_tier(
        manifest, tier)}
    return expected, actual


def check_selection(manifest, errors):
    #ai: a malformed non-string edge is reported by audit_manifest; select_tier
    #   cannot hash it, so do not turn that finding into an audit crash.
    if any(gate["superseded_by"]
           and not isinstance(gate["superseded_by"], str)
           for gate in manifest["gates"]):
        return
    for tier in ("quick", "compute", "tooling"):
        expected, actual = selection_diff(manifest, tier)
        if expected != actual:
            errors.append(
                f"tier {tier}: selection differs from declared tiers: "
                f"missing={sorted(expected - actual)} "
                f"extra={sorted(actual - expected)}")
    all_names = {gate["name"] for gate in manifest["gates"]}
    actual_all = {gate["name"] for gate in gate_manifest.select_tier(
        manifest, "all")}
    if all_names != actual_all:
        errors.append(
            "tier all: selection differs from the manifest: "
            f"missing={sorted(all_names - actual_all)} "
            f"extra={sorted(actual_all - all_names)}")

    candidates = {gate["name"] for gate in manifest["gates"]
                  if "quick" in gate["tiers"] or "full" in gate["tiers"]}
    expected_full = candidates - {
        gate["name"] for gate in manifest["gates"]
        if isinstance(gate["superseded_by"], str)
        and gate["superseded_by"] in candidates}
    actual_full = {gate["name"] for gate in gate_manifest.select_tier(
        manifest, "full")}
    if expected_full != actual_full:
        errors.append(
            "tier full: skip set is not exactly the explicit "
            f"superseded_by edges: missing={sorted(expected_full - actual_full)} "
            f"extra={sorted(actual_full - expected_full)}")
    for gate in manifest["gates"]:
        if not isinstance(gate["superseded_by"], str) or not gate["superseded_by"]:
            continue
        if gate["name"] in actual_full:
            errors.append(
                f"{gate['name']}: superseded gate still runs in the full tier")
        if gate["superseded_by"] not in actual_full:
            errors.append(
                f"{gate['name']}: superseding gate "
                f"{gate['superseded_by']} is not selected in the full tier")


def audit_manifest(manifest):
    errors = []
    warnings = []
    gates = manifest["gates"]
    lookup = {gate["name"]: gate for gate in gates}
    edges = []

    duplicates = duplicate_commands(manifest)
    for item in duplicates:
        errors.append(
            f"duplicate command: {item['script']} {' '.join(item['args'])} "
            f"used by {', '.join(item['gates'])}")

    for gate in gates:
        if not gate["tiers"]:
            errors.append(f"{gate['name']}: no tier")
        for tier in gate["tiers"]:
            if tier not in GATE_TIERS:
                errors.append(f"{gate['name']}: unknown tier {tier!r}")
        if gate["group"] not in manifest["groups"]:
            errors.append(f"{gate['name']}: unknown group {gate['group']!r}")
        if gate["cache"] not in gate_manifest.CACHE_POLICIES:
            errors.append(
                f"{gate['name']}: unknown cache policy {gate['cache']!r}")

    for source in gates:
        target_name = source["superseded_by"]
        if not target_name:
            continue
        source_name = source["name"]
        if not isinstance(target_name, str):
            errors.append(
                f"{source_name}: superseded_by must be a gate name")
            continue
        target = lookup.get(target_name)
        edge = {
            "source": source_name,
            "target": target_name,
            "script": source["script"],
            "source_args": list(source["args"]),
            "target_args": list(target["args"]) if target else [],
        }
        edges.append(edge)
        if target_name == source_name:
            errors.append(f"{source_name}: superseded_by self-edge")
        if target is None:
            errors.append(
                f"{source_name}: superseded_by unknown gate {target_name}")
            continue
        if "full" in source["tiers"]:
            errors.append(
                f"{source_name}: full-tier gate cannot be superseded by "
                f"{target_name}")
        if "quick" not in source["tiers"]:
            errors.append(
                f"{source_name}: superseded gate must be quick-tier")
        if "full" not in target["tiers"]:
            errors.append(
                f"{target_name}: superseding gate must be full-tier")
        if "quick" in target["tiers"]:
            errors.append(
                f"{target_name}: superseding gate must not be quick-tier")
        if target["superseded_by"]:
            errors.append(
                f"{source_name}: superseding target {target_name} is itself "
                "superseded")
        if source["group"] != target["group"]:
            errors.append(
                f"{source_name} -> {target_name}: group changed "
                f"{source['group']} -> {target['group']}")
        if source["cache"] != target["cache"]:
            errors.append(
                f"{source_name} -> {target_name}: cache changed "
                f"{source['cache']} -> {target['cache']}")
        if source["script"] != target["script"]:
            errors.append(
                f"{source_name} -> {target_name}: script changed "
                f"{source['script']} -> {target['script']}")
        if QUICK_FLAG not in source["args"]:
            errors.append(
                f"{source_name}: superseded quick gate lacks {QUICK_FLAG}")
        expected_args = [argument for argument in source["args"]
                         if argument != QUICK_FLAG]
        if target["args"] != expected_args:
            errors.append(
                f"{source_name} -> {target_name}: target args "
                f"{target['args']} != source args without {QUICK_FLAG} "
                f"{expected_args}")
        if QUICK_FLAG in target["args"]:
            errors.append(
                f"{target_name}: superseding gate must not carry {QUICK_FLAG}")

    for cycle in find_cycles(supersede_graph(manifest)):
        errors.append("superseded_by cycle: " + " -> ".join(cycle))

    check_selection(manifest, errors)

    quick_names = {gate["name"] for gate in gates
                   if "quick" in gate["tiers"]}
    full_names = {gate["name"] for gate in gates
                  if "full" in gate["tiers"]}
    if any(gate["superseded_by"]
           and not isinstance(gate["superseded_by"], str)
           for gate in gates):
        full_matrix = {gate["name"] for gate in gates
                       if "quick" in gate["tiers"]
                       or "full" in gate["tiers"]}
    else:
        full_matrix = {gate["name"] for gate in gate_manifest.select_tier(
            manifest, "full")}
    report = {
        "schema": 1,
        "counts": {
            "gates": len(gates),
            "quick": len(quick_names),
            "full": len(full_names),
            "full_matrix": len(full_matrix),
            "tooling": sum(1 for gate in gates
                           if "tooling" in gate["tiers"]),
            "compute": sum(1 for gate in gates
                           if "compute" in gate["tiers"]),
            "supersede_edges": len(edges),
            "duplicate_commands": len(duplicates),
        },
        "edges": edges,
        "duplicates": duplicates,
        "errors": errors,
        "warnings": warnings,
    }
    return report


def advisory_clusters(manifest):
    groups = defaultdict(list)
    scripts = defaultdict(list)
    inputs = defaultdict(list)
    for gate in manifest["gates"]:
        groups[gate["group"]].append(gate["name"])
        scripts[gate["script"]].append(gate["name"])
        for path in gate["inputs"]:
            inputs[path].append(gate["name"])

    def cluster_list(values, key):
        items = []
        for value, names in values.items():
            if len(names) < 2:
                continue
            items.append({
                key: value,
                "count": len(names),
                "gates": sorted(names),
            })
        return sorted(items, key=lambda item: (-item["count"], item[key]))

    return {
        "group_clusters": cluster_list(groups, "group"),
        "script_clusters": cluster_list(scripts, "script"),
        "explicit_input_clusters": cluster_list(inputs, "path"),
    }


def target_block(text, target):
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if re.match(rf"^{re.escape(target)}\s*:", line):
            start = index
            break
    if start is None:
        return []
    block = []
    for line in lines[start + 1:]:
        if re.match(r"^[A-Za-z0-9_.-]+\s*:", line):
            break
        block.append(line)
    return block


def target_commands(text, target):
    commands = []
    for line in target_block(text, target):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        commands.append(stripped.rstrip("\\").strip())
    return " ".join(commands)


def target_scripts(text, target):
    return sorted(set(SCRIPT_RE.findall(target_commands(text, target))))


def target_nested_targets(text, target):
    return sorted(set(NESTED_TARGET_RE.findall(
        target_commands(text, target))))


def operational_overlap(manifest):
    if not MAKEFILE.is_file():
        return {}
    text = MAKEFILE.read_text()
    gate_scripts = {gate["script"] for gate in manifest["gates"]}
    result = {}
    for target in OPERATIONAL_TARGETS:
        scripts = target_scripts(text, target)
        gate_scripts_for_target = sorted(set(scripts) & gate_scripts)
        result[target] = {
            "target": target,
            "python_scripts": len(scripts),
            "gate_scripts": gate_scripts_for_target,
            "gate_script_count": len(gate_scripts_for_target),
            "nested_targets": target_nested_targets(text, target),
        }
    return result


def build_report(manifest):
    report = audit_manifest(manifest)
    report["advisory"] = advisory_clusters(manifest)
    report["advisory"]["operational"] = operational_overlap(manifest)
    return report


def print_human(report, verbose):
    counts = report["counts"]
    status = "FAIL" if report["errors"] else "PASS"
    print(f"GATE_REDUNDANCY: {status} — {counts['gates']} gates, "
          f"{counts['full_matrix']} full-matrix, "
          f"{counts['supersede_edges']} explicit supersede edge(s), "
          f"{counts['duplicate_commands']} duplicate command(s)")
    for edge in report["edges"]:
        print(f"  edge: {edge['source']} -> {edge['target']} "
              f"({edge['script']} {' '.join(edge['source_args'])} -> "
              f"{' '.join(edge['target_args'])})")
    for error in report["errors"]:
        print(f"  ERROR: {error}")
    for warning in report["warnings"]:
        print(f"  WARN: {warning}")

    advisory = report["advisory"]
    groups = advisory["group_clusters"]
    shared_scripts = advisory["script_clusters"]
    shared_inputs = advisory["explicit_input_clusters"]
    print(f"  advisory: {len(groups)} group cluster(s), "
          f"{len(shared_scripts)} shared-script cluster(s), "
          f"{len(shared_inputs)} shared explicit-input path(s)")
    if verbose:
        for item in groups:
            print(f"    group {item['group']}: {item['count']} gates")
        for item in shared_scripts:
            print(f"    script {item['script']}: {', '.join(item['gates'])}")
        for item in shared_inputs[:20]:
            print(f"    input {item['path']}: {', '.join(item['gates'])}")
        if len(shared_inputs) > 20:
            print(f"    ... {len(shared_inputs) - 20} more input clusters")

    for target, item in advisory["operational"].items():
        print(f"  operational: {target} runs {item['python_scripts']} script(s), "
              f"{item['gate_script_count']} also gate scripts "
              "(admission layering, not gate redundancy)")
        if verbose:
            if item["gate_scripts"]:
                print("    " + ", ".join(item["gate_scripts"]))
            if item["nested_targets"]:
                print("    nested make target(s): "
                      + ", ".join(item["nested_targets"]))


def main():
    parser = argparse.ArgumentParser(
        description="Validate gate-manifest redundancy and explicit edges.")
    parser.add_argument("--manifest", type=Path,
                        default=gate_manifest.MANIFEST_PATH,
                        help="gate manifest path (default: gates.toml)")
    parser.add_argument("--check", action="store_true",
                        help="print a compact verdict and any errors")
    parser.add_argument("--json", action="store_true",
                        help="print the report as JSON")
    parser.add_argument("--verbose", action="store_true",
                        help="print advisory clusters and operational overlap")
    arguments = parser.parse_args()
    try:
        manifest = gate_manifest.load(arguments.manifest)
        if manifest is None:
            raise RuntimeError(f"manifest missing: {arguments.manifest}")
        report = build_report(manifest)
        report["manifest"] = str(arguments.manifest)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"GATE_REDUNDANCY: FAIL — {error}", file=sys.stderr)
        return 1
    if arguments.json:
        print(json.dumps(report, indent=2))
    elif arguments.check and not report["errors"] and not arguments.verbose:
        counts = report["counts"]
        print(f"GATE_REDUNDANCY: PASS — {counts['gates']} gates, "
              f"{counts['full_matrix']} full-matrix, "
              f"{counts['supersede_edges']} explicit supersede edge(s), "
              f"{counts['duplicate_commands']} duplicate command(s)")
    else:
        print_human(report, arguments.verbose)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
