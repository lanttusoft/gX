#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I270] advisory change-impact index (slice E pilot): look up
#   producer/generated-output links, focused tests, gates, gate capabilities,
#   build profiles and known paired updates for changed paths. Report-only
#   lookup; --write regenerates only docs/change_impact_index.md. Gates,
#   plans, receipts, reviewed baselines and caps are never changed here.
"""Validate the advisory change-impact index and look up touched paths."""

import argparse
import fnmatch
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from types import SimpleNamespace

import gate_manifest
import gates
import tool_index

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "change_impact.toml"
DEFAULT_DOC = ROOT / "docs" / "change_impact_index.md"
DEFAULT_PROFILES = ROOT / "profiles.toml"
SCHEMA_VERSION = 1
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _string(value, label, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{label}: must be a string")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{label}: must not be empty")
    return value


def _string_list(value, label, required=False):
    if value is None:
        value = []
    if not isinstance(value, list) or not all(
            isinstance(item, str) and item.strip() for item in value):
        raise ValueError(f"{label}: must be a string list")
    items = [item.strip() for item in value]
    if required and not items:
        raise ValueError(f"{label}: must not be empty")
    return items


def _parse_paired(value, name):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(
            f"impact {name}: paired must be an array of tables")
    paired = []
    for index, item in enumerate(value, 1):
        if not isinstance(item, dict):
            raise ValueError(
                f"impact {name}: paired[{index}] must be a table")
        label = f"impact {name}: paired[{index}]"
        parsed = {
            "paths": _string_list(item.get("paths"),
                                  label + ".paths", required=True),
            "requires": _string_list(item.get("requires"),
                                     label + ".requires"),
            "commands": _string_list(item.get("commands"),
                                     label + ".commands"),
            "note": _string(item.get("note"), label + ".note"),
        }
        if not (parsed["requires"] or parsed["commands"]
                or parsed["note"]):
            raise ValueError(
                f"{label}: requires, commands or note is required")
        paired.append(parsed)
    return paired


def load_manifest(path=DEFAULT_MANIFEST):
    path = Path(path)
    if not path.is_file():
        raise RuntimeError(f"manifest missing: {path}")
    if tomllib is None:
        raise RuntimeError("Python 3.11+ tomllib is required for "
                           "change_impact.toml")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(
            f"{path}: schema_version must be {SCHEMA_VERSION}")
    raw = data.get("impact", {})
    if not isinstance(raw, dict) or not raw:
        raise ValueError(f"{path}: [impact.*] entries are required")
    entries = []
    for name in sorted(raw):
        table = raw[name]
        if not isinstance(table, dict):
            raise ValueError(f"impact {name}: entry must be a table")
        entries.append({
            "id": name,
            "purpose": _string(table.get("purpose"),
                               f"impact {name}: purpose", required=True),
            "paths": _string_list(table.get("paths"),
                                  f"impact {name}: paths", required=True),
            "tool": _string(table.get("tool"), f"impact {name}: tool"),
            "producer": _string(table.get("producer"),
                                f"impact {name}: producer"),
            "regen": _string(table.get("regen"), f"impact {name}: regen"),
            "outputs": _string_list(table.get("outputs"),
                                    f"impact {name}: outputs"),
            "checks": _string_list(table.get("checks"),
                                   f"impact {name}: checks"),
            "tests": _string_list(table.get("tests"),
                                  f"impact {name}: tests"),
            "gates": _string_list(table.get("gates"),
                                  f"impact {name}: gates"),
            "paired": _parse_paired(table.get("paired"), name),
        })
    return {
        "schema_version": SCHEMA_VERSION,
        "path": path,
        "entries": entries,
    }


def load_profiles(path=DEFAULT_PROFILES):
    path = Path(path)
    if not path.is_file():
        raise RuntimeError(f"profiles manifest missing: {path}")
    if tomllib is None:
        raise RuntimeError("Python 3.11+ tomllib is required for "
                           "profiles.toml")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    profiles = data.get("profile", {})
    if not isinstance(profiles, dict) or not profiles:
        raise ValueError(f"{path}: [profile.*] entries are required")
    capabilities = {}
    for name, table in sorted(data.get("capability", {}).items()):
        if not isinstance(table, dict):
            raise ValueError(f"{path}: capability {name} must be a table")
        names = _string_list(
            table.get("profiles"),
            f"{path}: capability {name}.profiles", required=True)
        for profile in names:
            if profile not in profiles:
                raise ValueError(
                    f"{path}: capability {name}: unknown profile {profile}")
        capability_paths = (
            _string_list(table.get("sources"),
                         f"{path}: capability {name}.sources")
            + _string_list(table.get("resource_paths"),
                           f"{path}: capability {name}.resource_paths"))
        capabilities[name] = {
            "profiles": names,
            "paths": capability_paths,
        }
    return {
        "profile_names": sorted(profiles),
        "capabilities": capabilities,
    }


def tracked_paths():
    result = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    return [name for name in result.stdout.decode(
        "utf-8", "surrogateescape").split("\0") if name]


def _pattern_error(pattern):
    if not pattern:
        return "empty pattern"
    if "\\" in pattern:
        return "backslash in pattern"
    path = PurePosixPath(pattern)
    if pattern.startswith("/") or path.is_absolute():
        return "absolute pattern"
    if ".." in path.parts:
        return "parent traversal in pattern"
    return ""


def _matches(pattern, path):
    return fnmatch.fnmatchcase(path, pattern)


def _pattern_prefix(pattern):
    for index, char in enumerate(pattern):
        if char in "*?[":
            return pattern[:index]
    return pattern


def _overlaps_profile(pattern, profile_path):
    profile = profile_path.rstrip("/")
    if not profile:
        return True
    prefix = _pattern_prefix(pattern).rstrip("/")
    if not prefix:
        return True
    return (prefix == profile or prefix.startswith(profile + "/")
            or profile.startswith(prefix + "/"))


def entry_profiles(entry, profiles_data):
    profiles = set()
    capabilities = set()
    for name, table in profiles_data["capabilities"].items():
        for pattern in entry["paths"]:
            if any(_overlaps_profile(pattern, profile_path)
                   for profile_path in table["paths"]):
                profiles.update(table["profiles"])
                capabilities.add(name)
                break
    return sorted(profiles), sorted(capabilities)


def resolve_entry(entry, gate_data, profiles_data):
    by_gate = {gate["name"]: gate for gate in gate_data["gates"]}
    details = []
    capabilities = set()
    for name in entry["gates"]:
        gate = by_gate[name]
        details.append({
            "name": name,
            "tiers": list(gate["tiers"]),
            "mode": gate["mode"],
            "group": gate["group"],
            "requires": list(gate["requires"]),
        })
        capabilities.update(gate["requires"])
    profiles, profile_capabilities = entry_profiles(entry, profiles_data)
    return {
        "gate_details": details,
        "gate_capabilities": sorted(capabilities),
        "profiles": profiles,
        "profile_capabilities": profile_capabilities,
    }


def _path_error(path):
    if not path:
        return "empty path"
    if "\\" in path:
        return "backslash in path"
    pure = PurePosixPath(path)
    if path.startswith("/") or pure.is_absolute():
        return "absolute path"
    if ".." in pure.parts:
        return "parent traversal in path"
    return ""


def _check_existing(path, label, errors, allow_dir=False):
    error = _path_error(path)
    if error:
        errors.append(f"{label}: unsafe path {path} ({error})")
        return
    candidate = ROOT / path
    if allow_dir:
        if not candidate.exists():
            errors.append(f"{label}: path missing: {path}")
        return
    if not candidate.is_file():
        errors.append(f"{label}: file missing: {path}")


def validate(manifest, gate_data=None, tools=None, profiles_data=None,
             tracked=None):
    errors = []
    if gate_data is None:
        gate_data = gate_manifest.load()
    if not gate_data:
        errors.append("gates.toml missing")
        gate_data = {"gates": []}
    by_gate = {gate["name"]: gate for gate in gate_data["gates"]}
    if tools is None:
        tools = tool_index.load_tools()
    if profiles_data is None:
        profiles_data = load_profiles()
    tracked = tracked_paths() if tracked is None else list(tracked)
    for entry in manifest["entries"]:
        eid = entry["id"]
        if not ID_RE.match(eid):
            errors.append(f"impact {eid}: id must be lowercase/hyphenated")
        if len(entry["purpose"]) > 180:
            errors.append(f"impact {eid}: purpose is longer than 180 chars")
        for pattern in entry["paths"]:
            error = _pattern_error(pattern)
            if error:
                errors.append(
                    f"impact {eid}: invalid path pattern {pattern}: {error}")
            elif not any(_matches(pattern, path) for path in tracked):
                errors.append(
                    f"impact {eid}: path pattern matches no tracked file: "
                    f"{pattern}")
        if entry["producer"]:
            _check_existing(entry["producer"],
                            f"impact {eid}: producer", errors)
        for output in entry["outputs"]:
            _check_existing(output, f"impact {eid}: output", errors)
        if entry["outputs"] and (not entry["producer"]
                                 or not entry["regen"]):
            errors.append(
                f"impact {eid}: outputs require producer and regen")
        if not entry["checks"] and not entry["tests"]:
            errors.append(f"impact {eid}: checks or tests are required")
        for test in entry["tests"]:
            if not (test.startswith("scripts/test_")
                    and test.endswith(".py")):
                errors.append(
                    f"impact {eid}: test path must be scripts/test_*.py: "
                    f"{test}")
            _check_existing(test, f"impact {eid}: test", errors)
        if len(entry["gates"]) != len(set(entry["gates"])):
            errors.append(f"impact {eid}: duplicate gate names")
        for name in entry["gates"]:
            if name not in by_gate:
                errors.append(f"impact {eid}: unknown gate: {name}")
        if entry["tool"]:
            tool = tools.get(entry["tool"])
            if not tool:
                errors.append(
                    f"impact {eid}: unknown tool: {entry['tool']}")
            else:
                if entry["producer"] and (
                        entry["producer"] != tool["path"]):
                    errors.append(
                        f"impact {eid}: producer does not match tool path "
                        f"{tool['path']}")
                if tool.get("gate") and tool["gate"] not in entry["gates"]:
                    errors.append(
                        f"impact {eid}: tool gate {tool['gate']} is not "
                        "listed in gates")
        for index, pair in enumerate(entry["paired"], 1):
            label = f"impact {eid}: paired[{index}]"
            for pattern in pair["paths"]:
                error = _pattern_error(pattern)
                if error:
                    errors.append(
                        f"{label}: invalid path pattern {pattern}: {error}")
                elif not any(_matches(pattern, path) for path in tracked):
                    errors.append(
                        f"{label}: path pattern matches no tracked file: "
                        f"{pattern}")
            for required_path in pair["requires"]:
                _check_existing(required_path, label + ": requires", errors,
                                allow_dir=True)
    return errors


def _fmt_list(items):
    return ", ".join(f"`{item}`" for item in items) or "none"


def _fmt_gates(details):
    if not details:
        return "none"
    parts = []
    for item in details:
        tiers = "/".join(item["tiers"])
        requires = ",".join(item["requires"]) or "none"
        parts.append(
            f"`{item['name']}` ({tiers}, {item['mode']}, "
            f"requires {requires})")
    return ", ".join(parts)


def render_markdown(manifest, gate_data=None, profiles_data=None):
    if gate_data is None:
        gate_data = gate_manifest.load()
    if profiles_data is None:
        profiles_data = load_profiles()
    lines = [
        "# gX change-impact index",
        "",
        "<!-- [ai: idea=GX-I270] generated from change_impact.toml by "
        "scripts/change_impact.py; do not edit by hand. -->",
        "",
        "Advisory pilot index for paired updates, producer/generated-output",
        "links, focused tests, gates, gate capabilities, build profiles and",
        "known paired-update obligations. `gates.toml`, `plans.toml` and the",
        "conservative changed-gate planner remain authoritative; this index",
        "never runs commands or rewrites generated files or reviewed",
        "baselines.",
        "",
    ]
    for entry in sorted(manifest["entries"], key=lambda item: item["id"]):
        resolved = resolve_entry(entry, gate_data, profiles_data)
        lines.append(f"## `{entry['id']}`")
        lines.append("")
        lines.append(entry["purpose"])
        lines.append("")
        lines.append(f"- **Matches:** {_fmt_list(entry['paths'])}")
        if entry["tool"]:
            lines.append(f"- **Tool:** `{entry['tool']}`")
        if entry["producer"]:
            lines.append(f"- **Producer:** `{entry['producer']}`")
        if entry["regen"]:
            lines.append(f"- **Regeneration:** `{entry['regen']}`")
        if entry["outputs"]:
            lines.append(
                f"- **Generated outputs:** {_fmt_list(entry['outputs'])}")
        lines.append(
            f"- **Checks:** {_fmt_list(entry['checks'])}")
        if entry["tests"]:
            lines.append(
                f"- **Focused tests:** {_fmt_list(entry['tests'])}")
        lines.append(
            f"- **Gates:** {_fmt_gates(resolved['gate_details'])}")
        lines.append(
            "- **Gate capabilities:** "
            f"{_fmt_list(resolved['gate_capabilities'])}")
        lines.append(
            f"- **Profiles:** {_fmt_list(resolved['profiles'])}")
        lines.append(
            "- **Profile capabilities:** "
            f"{_fmt_list(resolved['profile_capabilities'])}")
        if entry["paired"]:
            lines.append("- **Paired updates:**")
            for pair in entry["paired"]:
                parts = [f"when {_fmt_list(pair['paths'])}"]
                if pair["requires"]:
                    parts.append("requires " + _fmt_list(pair["requires"]))
                if pair["commands"]:
                    parts.append("run " + _fmt_list(pair["commands"]))
                if pair["note"]:
                    parts.append(pair["note"])
                lines.append("  - " + "; ".join(parts))
        else:
            lines.append("- **Paired updates:** none")
        lines.append("")
    lines.append(f"Total: {len(manifest['entries'])} impact entries.")
    return "\n".join(lines) + "\n"


def query(manifest, paths, context=None, gate_data=None, profiles_data=None):
    if gate_data is None:
        gate_data = gate_manifest.load()
    if profiles_data is None:
        profiles_data = load_profiles()
    paths = list(dict.fromkeys(paths or []))
    matches = []
    for entry in sorted(manifest["entries"], key=lambda item: item["id"]):
        matched = [path for path in paths
                   if any(_matches(pattern, path)
                          for pattern in entry["paths"])]
        if not matched:
            continue
        resolved = resolve_entry(entry, gate_data, profiles_data)
        paired = []
        for pair in entry["paired"]:
            if any(_matches(pattern, path) for path in paths
                   for pattern in pair["paths"]):
                paired.append({
                    "paths": list(pair["paths"]),
                    "requires": list(pair["requires"]),
                    "commands": list(pair["commands"]),
                    "note": pair["note"],
                })
        matches.append({
            "id": entry["id"],
            "purpose": entry["purpose"],
            "matched_paths": matched,
            "tool": entry["tool"],
            "producer": entry["producer"],
            "regen": entry["regen"],
            "outputs": list(entry["outputs"]),
            "checks": list(entry["checks"]),
            "tests": list(entry["tests"]),
            "gates": list(entry["gates"]),
            "gate_details": resolved["gate_details"],
            "gate_capabilities": resolved["gate_capabilities"],
            "profiles": resolved["profiles"],
            "profile_capabilities": resolved["profile_capabilities"],
            "paired": paired,
        })
    cautions = [
        "advisory mapping only: gates.py plan/gates.toml/plans.toml remain "
        "authoritative; the index never edits files, runs commands or "
        "rewrites reviewed baselines",
    ]
    if any(item["outputs"] for item in matches):
        cautions.append(
            "generated outputs are drift-checked: run the listed "
            "regeneration command deliberately and review the diff; never "
            "auto-rewrite reviewed baselines or caps")
    if any(item["paired"] for item in matches):
        cautions.append(
            "paired updates are obligations to review, not PASS evidence or "
            "a replacement for gates.py plan")
    if not matches:
        cautions.append(
            "no indexed impact entry matched; this pilot index is partial, "
            "so use gates.py plan/verify-advice and "
            "docs/feature_owner_index.md for broader coverage")
    if context:
        if context.get("note"):
            cautions.append(context["note"])
        if context.get("mode") == "changed":
            if context.get("untracked_policy") == "excluded":
                cautions.append(
                    "untracked paths are excluded; use "
                    "CHECK_CHANGED_UNTRACKED=1 or --files for new files")
            elif context.get("untracked_policy") == "included":
                cautions.append(
                    "untracked paths are included; unrelated local files "
                    "may appear as matched changes")
    return {
        "schema": SCHEMA_VERSION,
        "report_only": True,
        "context": context or {
            "mode": "files",
            "path_count": len(paths),
            "untracked_policy": "not-applicable",
        },
        "paths": paths,
        "entry_count": len(manifest["entries"]),
        "matched_count": len(matches),
        "matched": matches,
        "cautions": cautions,
    }


def format_context(context):
    parts = [
        "mode=%s" % context.get("mode", "?"),
        "paths=%s" % context.get("path_count", 0),
        "untracked=%s" % context.get("untracked_policy", "?"),
    ]
    if context.get("reference"):
        parts.append("ref=%s" % context["reference"])
    if context.get("base"):
        parts.append("base=%s" % context["base"][:12])
    if context.get("head"):
        parts.append("head=%s" % context["head"][:12])
    return " ".join(parts)


def print_report(result):
    print("CHANGE_IMPACT: advisory only; no files, gates, commands or receipts "
          "were changed")
    print("  context    " + format_context(result["context"]))
    print("  matched    %d of %d impact entries" % (
        result["matched_count"], result["entry_count"]))
    for item in result["matched"]:
        matched = ", ".join(item["matched_paths"][:5])
        if len(item["matched_paths"]) > 5:
            matched += ", ... (+%d)" % (len(item["matched_paths"]) - 5)
        print("  %s: matched %s" % (item["id"], matched))
        print("    purpose  " + item["purpose"])
        if item["tool"]:
            print("    tool     " + item["tool"])
        if item["producer"]:
            print("    producer " + item["producer"])
        if item["regen"]:
            print("    regenerate " + item["regen"])
        if item["outputs"]:
            print("    outputs  " + ", ".join(item["outputs"]))
        if item["checks"]:
            print("    checks   " + "; ".join(item["checks"]))
        if item["tests"]:
            print("    tests    " + ", ".join(item["tests"]))
        print("    gates    " + _fmt_gates(item["gate_details"]))
        caps = item["gate_capabilities"]
        profile_caps = item["profile_capabilities"]
        print("    caps     gate=%s profile=%s" % (
            ",".join(caps) if caps else "none",
            ",".join(profile_caps) if profile_caps else "none"))
        print("    profiles " + ", ".join(item["profiles"] or ["none"]))
        for pair in item["paired"]:
            parts = ["when " + ", ".join(pair["paths"])]
            if pair["requires"]:
                parts.append("requires " + ", ".join(pair["requires"]))
            if pair["commands"]:
                parts.append("run " + "; ".join(pair["commands"]))
            if pair["note"]:
                parts.append(pair["note"])
            print("    paired   " + "; ".join(parts))
    for caution in result["cautions"]:
        print("  caution: " + caution)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--doc", type=Path, default=DEFAULT_DOC)
    parser.add_argument("--files", metavar="PATHS",
                        help="comma-separated changed paths (skips git diff)")
    parser.add_argument("--base", default="HEAD",
                        help="changed base/ref when --files is not given")
    parser.add_argument("--no-untracked", action="store_true")
    parser.add_argument("--json", action="store_true")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", action="store_true",
                         help="validate entries and generated docs")
    actions.add_argument("--write", action="store_true",
                         help="regenerate the Markdown index")
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
        gate_data = gate_manifest.load()
        if gate_data is None:
            raise RuntimeError("gates.toml missing")
        tools = tool_index.load_tools()
        profiles_data = load_profiles()
        errors = validate(manifest, gate_data, tools, profiles_data)
        if errors:
            for error in errors:
                print(f"CHANGE_IMPACT: {error}", file=sys.stderr)
            return 1
        if args.write:
            rendered = render_markdown(manifest, gate_data, profiles_data)
            args.doc.parent.mkdir(parents=True, exist_ok=True)
            args.doc.write_text(rendered, encoding="utf-8")
            print(f"CHANGE_IMPACT: wrote {args.doc} "
                  f"({len(manifest['entries'])} impact entries)")
            return 0
        if args.check:
            rendered = render_markdown(manifest, gate_data, profiles_data)
            if not args.doc.is_file():
                print(f"CHANGE_IMPACT: missing {args.doc}; run --write",
                      file=sys.stderr)
                return 1
            if args.doc.read_text(encoding="utf-8") != rendered:
                print(f"CHANGE_IMPACT: {args.doc} is stale; run --write",
                      file=sys.stderr)
                return 1
            print(f"CHANGE_IMPACT: PASS — {len(manifest['entries'])} impact "
                  "entries, index current")
            return 0
        changed, context = gates.plan_input(SimpleNamespace(
            files=args.files,
            changed=None if args.files is not None else args.base,
            no_untracked=args.no_untracked))
        result = query(manifest, changed, context, gate_data, profiles_data)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print_report(result)
        return 0
    except (OSError, RuntimeError, ValueError,
            subprocess.SubprocessError) as error:
        print(f"CHANGE_IMPACT: FAIL — {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
