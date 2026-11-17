#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I070 tool registry. tools.toml is the curated purpose/owner/docs
#   index; gates.toml remains the execution source of truth. The generated
#   docs/tools.md is checked for drift; --strict reports unregistered gate
#   scripts but is not yet an admission requirement.
"""Validate tools.toml and generate the searchable gX tool index."""

import argparse
import json
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None

import gate_manifest


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TOOLS = ROOT / "tools.toml"
DEFAULT_DOC = ROOT / "docs" / "tools.md"
SCHEMA_VERSION = 1
KINDS = ("analysis", "gate", "generator", "runner", "release", "evidence",
         "engine-tool")
STATUSES = ("stable", "experimental", "ad-hoc", "deprecated")
REQUIRED = ("path", "purpose", "kind", "status", "owner", "docs")


def load_tools(path=DEFAULT_TOOLS):
    if tomllib is None:
        raise RuntimeError("Python 3.11+ tomllib is required for tools.toml")
    path = Path(path)
    if not path.is_file():
        raise RuntimeError(f"tool manifest missing: {path}")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"{path}: schema_version must be {SCHEMA_VERSION}")
    raw = data.get("tool", {})
    if not isinstance(raw, dict) or not raw:
        raise ValueError(f"{path}: [tool.*] entries are required")
    tools = {}
    for name, entry in raw.items():
        if not isinstance(entry, dict):
            raise ValueError(f"tool {name}: entry must be a table")
        for field in REQUIRED:
            if field not in entry:
                raise ValueError(f"tool {name}: missing {field}")
        if entry["kind"] not in KINDS:
            raise ValueError(f"tool {name}: unknown kind {entry['kind']}")
        if entry["status"] not in STATUSES:
            raise ValueError(f"tool {name}: unknown status {entry['status']}")
        docs = entry["docs"]
        if not isinstance(docs, list) or not all(
                isinstance(item, str) for item in docs):
            raise ValueError(f"tool {name}: docs must be a string list")
        ideas = entry.get("ideas", [])
        if not isinstance(ideas, list) or not all(
                isinstance(item, str) for item in ideas):
            raise ValueError(f"tool {name}: ideas must be a string list")
        gate = entry.get("gate", "")
        if not isinstance(gate, str):
            raise ValueError(f"tool {name}: gate must be a string")
        tools[name] = {
            "name": name,
            "path": entry["path"],
            "purpose": entry["purpose"],
            "kind": entry["kind"],
            "gate": gate,
            "docs": list(docs),
            "status": entry["status"],
            "owner": entry["owner"],
            "ideas": list(ideas),
        }
    return tools


def validate(tools, manifest=None, strict=False):
    errors = []
    paths = set()
    manifest = manifest or gate_manifest.load()
    gate_names = {gate["name"] for gate in manifest["gates"]} if manifest else set()
    for name, item in sorted(tools.items()):
        path = ROOT / item["path"]
        if not path.is_file():
            errors.append(f"{name}: path missing: {item['path']}")
        if item["path"] in paths:
            errors.append(f"{name}: duplicate path: {item['path']}")
        paths.add(item["path"])
        if not item["purpose"].strip():
            errors.append(f"{name}: purpose is empty")
        if len(item["purpose"]) > 180:
            errors.append(f"{name}: purpose is too long")
        if not item["owner"].strip():
            errors.append(f"{name}: owner is empty")
        for doc in item["docs"]:
            if not (ROOT / doc).is_file():
                errors.append(f"{name}: docs missing: {doc}")
        if item["gate"] and item["gate"] not in gate_names:
            errors.append(f"{name}: unknown gate: {item['gate']}")
    if strict and manifest:
        registered = {item["path"] for item in tools.values()}
        for gate in manifest["gates"]:
            path = f"scripts/{gate['script']}"
            if path not in registered:
                errors.append(f"{gate['name']}: gate script unregistered: {path}")
    return errors


def _doc_link(doc):
    path = Path(doc)
    if path.parts and path.parts[0] == "docs":
        return str(Path(*path.parts[1:]))
    return doc


def render_markdown(tools):
    lines = [
        "# gX tools",
        "",
        "<!-- //ai: generated from tools.toml by scripts/tool_index.py; do not edit by hand. -->",
        "",
        "Curated purpose, ownership and documentation index. Gate commands, tiers",
        "and inputs stay in `gates.toml`.",
        "",
        "| Tool | Kind | Purpose | Entry point | Gate | Status | Owner | Docs | Ideas |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name in sorted(tools):
        item = tools[name]
        docs = ", ".join("[%s](%s)" % (Path(doc).name, _doc_link(doc))
                         for doc in item["docs"]) or "-"
        ideas = ", ".join(item["ideas"]) or "-"
        gate = item["gate"] or "-"
        lines.append("| `%s` | %s | %s | `%s` | %s | %s | %s | %s | %s |" % (
            name, item["kind"], item["purpose"].replace("|", "\\|"),
            item["path"], gate, item["status"], item["owner"], docs, ideas))
    lines.append("")
    lines.append(f"Total: {len(tools)} tools.")
    return "\n".join(lines) + "\n"


def search_tools(tools, query="", kind=""):
    query = query.lower()
    result = {}
    for name, item in tools.items():
        if kind and item["kind"] != kind:
            continue
        haystack = " ".join([
            name, item["purpose"], item["kind"], item["owner"],
            item["gate"], " ".join(item["docs"]), " ".join(item["ideas"]),
        ]).lower()
        if not query or query in haystack:
            result[name] = item
    return result


def print_table(tools):
    for name in sorted(tools):
        item = tools[name]
        print(f"{name:22s} {item['kind']:10s} {item['status']:12s} "
              f"{item['owner']:8s} {item['gate'] or '-':24s} {item['purpose']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, default=DEFAULT_TOOLS)
    parser.add_argument("--doc", type=Path, default=DEFAULT_DOC)
    parser.add_argument("--check", action="store_true",
                        help="validate entries and generated docs")
    parser.add_argument("--write", action="store_true",
                        help="regenerate the Markdown index")
    parser.add_argument("--strict", action="store_true",
                        help="also report unregistered gate scripts")
    parser.add_argument("--search", default="")
    parser.add_argument("--kind", default="", choices=("",) + KINDS)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        tools = load_tools(args.tools)
        manifest = gate_manifest.load()
        errors = validate(tools, manifest, strict=args.strict)
        if errors:
            for error in errors:
                print(f"TOOL_INDEX: {error}", file=sys.stderr)
            return 1
        rendered = render_markdown(tools)
        if args.write:
            args.doc.parent.mkdir(parents=True, exist_ok=True)
            args.doc.write_text(rendered, encoding="utf-8")
            print(f"TOOL_INDEX: wrote {args.doc} ({len(tools)} tools)")
            return 0
        if args.check:
            if not args.doc.is_file():
                print(f"TOOL_INDEX: missing {args.doc}; run --write",
                      file=sys.stderr)
                return 1
            if args.doc.read_text(encoding="utf-8") != rendered:
                print(f"TOOL_INDEX: {args.doc} is stale; run --write",
                      file=sys.stderr)
                return 1
            print(f"TOOL_INDEX: PASS — {len(tools)} tools, index current")
            return 0
        selected = search_tools(tools, args.search, args.kind)
        if args.json:
            print(json.dumps({"schema_version": SCHEMA_VERSION,
                              "tools": selected}, indent=2, sort_keys=True))
        else:
            print_table(selected)
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f"TOOL_INDEX: FAIL — {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
