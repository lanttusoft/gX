#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I269] searchable code lookup inventory (slice C): joins existing
#   gates/plans/tools/Makefile aliases, literal diagnostic-hook references,
#   checked-in fixture purposes and path-qualified duplicate source basenames.
#   Report-only queries; --write regenerates only docs/code_lookup_index.md and
#   docs/hook_inventory.md. Gates, plans, receipts and reviewed baselines stay
#   authoritative and are never changed here.
"""Look up gates, script aliases, hooks, fixtures and source paths."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys

import check_plan
import gate_manifest
import gate_plan
import tool_index


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DOC = ROOT / "docs" / "code_lookup_index.md"
DEFAULT_HOOKS_DOC = ROOT / "docs" / "hook_inventory.md"
MAKEFILE = ROOT / "Makefile"
SELF_EXCLUDES = frozenset({
    "scripts/code_lookup.py",
    "scripts/test_code_lookup.py",
    "docs/code_lookup_index.md",
    "docs/hook_inventory.md",
})
SCHEMA_VERSION = 1
LANE_TARGETS = frozenset({
    "check", "check-cpu", "check-fast", "check-all", "check-changed",
    "audit-summary", "audit-summary-full",
})
HELPER_SCRIPTS = frozenset({"scripts/gate_scratch.py"})
SCRIPT_RE = re.compile(r"scripts/([A-Za-z0-9_./-]+\.py)\b")
UNITTEST_RE = re.compile(
    r"-m\s+unittest\s+discover\s+-s\s+scripts\s+-p\s+(\S+\.py)")
GATE_SCRATCH_RE = re.compile(r"gate_scratch\.py\s+--name\s+([A-Za-z0-9_.-]+)")
HOOK_RE = re.compile(r'(?:std::)?getenv\s*\(\s*"(GX_[A-Z0-9_]+)"\s*\)')
HOOK_TOKEN_RE = re.compile(r"\bGX_[A-Z0-9_]+\b")
SOURCE_SUFFIXES = (".c", ".h", ".cpp", ".hpp")
SCRIPT_SUFFIXES = (".py", ".sh", ".c", ".h", ".json", ".txt")
FAILURE_TOKENS = ("FAIL", "FAULT", "INJECT", "CRASH", "CORRUPT")
DIAGNOSTIC_TOKENS = ("TRACE", "DEBUG", "DUMP", "STATS", "AUDIT", "PROFILE")
FIXTURE_PURPOSES = {
    "scripts/fixtures/check_cpu_tests.txt":
        "Checked CPU unittest manifest run in parallel by check-cpu/check-all.",
    "scripts/fixtures/check_fast_tests.txt":
        "Audited 70-test fast subset of the CPU unittest manifest run in "
        "parallel by check-fast.",
    "scripts/fixtures/generated_model_lifecycle_probe.c":
        "Native model lifecycle/allocation-failure probe compiled by "
        "sanitize-check.",
    "scripts/fixtures/model_import/README.md":
        "Offline model-import fixture notes; these files are test inputs, "
        "not shipped resources.",
    "scripts/fixtures/model_import/quad.dae":
        "One textured COLLADA quad converted offline by model-import-check.",
    "scripts/fixtures/model_import/quad.png":
        "16x16 four-colour checker texture used by the model-import quad "
        "fixture.",
    "scripts/fixtures/reflection/nonplanar_y45.json":
        "Metadata and capture environment for the nonplanar yaw-only "
        "reflection fixture.",
    "scripts/fixtures/reflection/nonplanar_y45.png":
        "Reference capture for scripts/probe_nonplanar_verify.py.",
    "scripts/fixtures/rhi_compute/main.c":
        "Headless GL 4.3 compute ownership/dispatch validation fixture.",
    "scripts/fixtures/rhi_fake_gl/fake_gl.c":
        "CPU fake-GL object/name model for RHI ownership and failure checks.",
    "scripts/fixtures/rhi_fake_gl/glad.h":
        "Minimal glad header for the CPU fake-GL RHI fixture.",
    "scripts/fixtures/rhi_fake_gl/harness.c":
        "CPU fake-GL harness for RHI texture and FBO lifecycle checks.",
    "scripts/fixtures/rhi_gl33/main.c":
        "Strict GL 3.3 sampler/state round-trip fixture.",
    "scripts/fixtures/rhi_gles/main.c":
        "Headless ES 3.2 loader/context fixture using EGL surfaceless.",
    "scripts/fixtures/symbol_census_baseline.json":
        "Checked lexical symbol-census baseline (GX-I069); update "
        "deliberately.",
    "scripts/fixtures/type_audit_baseline.json":
        "Checked raw-type/libclang audit baseline; update deliberately.",
}


def tracked_files(root=ROOT):
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    return sorted(name for name in result.stdout.decode(
        "utf-8", "surrogateescape").split("\0") if name)


def _read(root, relative):
    try:
        return (Path(root) / relative).read_text(
            encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def classify_hook(name, scripts, docs):
    upper = name.upper()
    if any(token in upper for token in FAILURE_TOKENS):
        return "failure-injection"
    if name.startswith("GX_T_") or any(
            token in upper for token in DIAGNOSTIC_TOKENS):
        return "diagnostic"
    if scripts and not docs:
        return "gate-only"
    if docs:
        return "documented"
    if scripts:
        return "script-referenced"
    return "internal-unreferenced"


def collect_hooks(root, tracked):
    hook_lines = defaultdict(lambda: defaultdict(list))
    for path in tracked:
        if not (path.startswith("src/") and path.endswith(SOURCE_SUFFIXES)):
            continue
        for number, line in enumerate(
                _read(root, path).splitlines(), 1):
            for match in HOOK_RE.finditer(line):
                hook_lines[match.group(1)][path].append(number)
    names = set(hook_lines)
    scripts = defaultdict(set)
    docs = defaultdict(set)
    for path in tracked:
        if path in SELF_EXCLUDES:
            continue
        if path.startswith("scripts/") and path.endswith(SCRIPT_SUFFIXES):
            target = scripts
        elif path.startswith("docs/") and path.endswith(".md"):
            target = docs
        else:
            continue
        for token in HOOK_TOKEN_RE.findall(_read(root, path)):
            if token in names:
                target[token].add(path)
    hooks = []
    for name in sorted(names):
        hook_scripts = sorted(scripts.get(name, ()))
        hook_docs = sorted(docs.get(name, ()))
        hooks.append({
            "name": name,
            "classification": classify_hook(
                name, hook_scripts, hook_docs),
            "sources": [
                {"path": path, "lines": sorted(lines)}
                for path, lines in sorted(hook_lines[name].items())
            ],
            "scripts": hook_scripts,
            "docs": hook_docs,
        })
    return hooks


def _command_refs(command):
    refs = {"scripts/" + name for name in SCRIPT_RE.findall(command)}
    for name in UNITTEST_RE.findall(command):
        if name.startswith("test_") and name.endswith(".py"):
            refs.add("scripts/" + name)
    return refs


def collect_make_targets(makefile_path=MAKEFILE, existing=None):
    recipes = check_plan.parse_recipes(
        Path(makefile_path).read_text(encoding="utf-8"))
    target_scripts = {}
    target_gates = {}
    for target, commands in recipes.items():
        refs = set()
        gates = set()
        for command in commands:
            refs.update(_command_refs(command))
            gates.update(GATE_SCRATCH_RE.findall(command))
        if existing is not None:
            refs = {ref for ref in refs if ref in existing}
        target_scripts[target] = sorted(refs - HELPER_SCRIPTS)
        target_gates[target] = sorted(gates)
    return recipes, target_scripts, target_gates


def fixture_entries(root, tracked, purposes=None):
    purposes = FIXTURE_PURPOSES if purposes is None else purposes
    actual = sorted(
        path for path in tracked if path.startswith("scripts/fixtures/"))
    missing = sorted(set(actual) - set(purposes))
    stale = sorted(set(purposes) - set(actual))
    if missing or stale:
        details = []
        if missing:
            details.append("missing purpose: " + ", ".join(missing))
        if stale:
            details.append("stale purpose: " + ", ".join(stale))
        raise ValueError("; ".join(details))
    return [
        {"path": path, "purpose": purposes[path].strip()}
        for path in actual
    ]


def duplicate_sources(tracked):
    by_basename = defaultdict(list)
    for path in tracked:
        if path.startswith("src/") and path.endswith(SOURCE_SUFFIXES):
            by_basename[Path(path).name].append(path)
    return [
        {"basename": basename, "paths": sorted(paths)}
        for basename, paths in sorted(by_basename.items())
        if len(paths) > 1
    ]


def build_index(root=ROOT, makefile_path=MAKEFILE, tracked=None):
    root = Path(root)
    tracked = tracked_files(root) if tracked is None else sorted(tracked)
    gate_data = gate_manifest.load()
    if gate_data is None:
        raise RuntimeError("gates.toml missing")
    plans = gate_plan.load()
    plan_by_gate = defaultdict(list)
    for plan_name in sorted(plans["plans"]):
        for gate_name in gate_plan.expand(
                plans["plans"][plan_name], gate_data):
            plan_by_gate[gate_name].append(plan_name)
    tools = tool_index.load_tools()
    recipes, target_scripts, target_gates = collect_make_targets(
        makefile_path, set(tracked))
    script_targets = defaultdict(set)
    for target, refs in target_scripts.items():
        for ref in refs:
            script_targets[ref].add(target)
    gates = []
    for gate in sorted(gate_data["gates"], key=lambda item: item["name"]):
        name = gate["name"]
        script = "scripts/" + gate["script"]
        aliases = set(script_targets.get(script, ()))
        for target in (name, name + "-check"):
            if target in recipes:
                aliases.add(target)
        for target, names in target_gates.items():
            if name in names:
                aliases.add(target)
        aliases -= LANE_TARGETS
        gate_tools = sorted(
            tool_name for tool_name, tool in tools.items()
            if tool["gate"] == name or tool["path"] == script)
        gates.append({
            "name": name,
            "script": script,
            "make_targets": sorted(aliases),
            "tools": gate_tools,
            "plans": plan_by_gate.get(name, []),
            "tiers": list(gate["tiers"]),
            "mode": gate["mode"],
            "group": gate["group"],
            "args": list(gate["args"]),
            "requires": list(gate["requires"]),
            "description": gate["description"],
        })
    aggregate_targets = []
    for target in sorted(target_scripts):
        refs = target_scripts[target]
        if target in LANE_TARGETS or len(refs) < 2:
            continue
        aggregate_targets.append({"target": target, "scripts": refs})
    hooks = collect_hooks(root, tracked)
    hook_counts = dict(sorted(Counter(
        hook["classification"] for hook in hooks).items()))
    fixtures = fixture_entries(root, tracked)
    duplicates = duplicate_sources(tracked)
    return {
        "schema": SCHEMA_VERSION,
        "root": str(root),
        "tracked": tracked,
        "gates": gates,
        "targets": target_scripts,
        "aggregate_targets": aggregate_targets,
        "hooks": hooks,
        "hook_counts": hook_counts,
        "fixtures": fixtures,
        "duplicates": duplicates,
        "counts": {
            "gates": len(gates),
            "plans": len(plans["plans"]),
            "make_targets": len(recipes),
            "aggregate_targets": len(aggregate_targets),
            "hooks": len(hooks),
            "fixtures": len(fixtures),
            "duplicate_basenames": len(duplicates),
        },
    }


def _fmt_codes(items, limit=None):
    if not items:
        return "-"
    shown = items if limit is None or len(items) <= limit \
        else items[:limit]
    text = ", ".join(f"`{item}`" for item in shown)
    if len(shown) < len(items):
        text += f" (+{len(items) - len(shown)})"
    return text


def _fmt_sources(sources, limit=2):
    if not sources:
        return "-"
    parts = []
    for item in sources[:limit]:
        lines = ",".join(str(line) for line in item["lines"][:3])
        parts.append(f"`{item['path']}:{lines}`")
    if len(sources) > limit:
        parts.append(f"(+{len(sources) - limit} files)")
    return ", ".join(parts)


def _render_common_header(title, description):
    return [
        f"# {title}",
        "",
        "<!-- [ai: idea=GX-I269] generated by scripts/code_lookup.py; "
        "do not edit by hand. -->",
        "",
        *description,
        "",
    ]


def render_document(index):
    counts = index["counts"]
    lines = _render_common_header(
        "gX code lookup index",
        [
            "Searchable advisory map joining `gates.toml`, `plans.toml`,",
            "`tools.toml`, `Makefile` targets, `scripts/fixtures/` and",
            "path-qualified source basenames. Gate selection, evidence and",
            "provenance remain governed by their authoritative manifests;",
            "this index never runs gates or edits source.",
            "",
            "```bash",
            "python3 scripts/code_lookup.py --gate bloom",
            "python3 scripts/code_lookup.py --search console",
            "python3 scripts/code_lookup.py --hook GX_T_SSR_MARCH_TRACE",
            "python3 scripts/code_lookup.py --path schema.c",
            "make code-lookup LOOKUP_QUERY=bloom",
            "make code-lookup LOOKUP_HOOK=GX_T_SSR_MARCH_TRACE LOOKUP_JSON=1",
            "make code-lookup-check",
            "```",
            "",
            "Full literal diagnostic-hook references and classes live in",
            "[`hook_inventory.md`](hook_inventory.md).",
        ])
    lines.extend([
        "## Summary",
        "",
        f"- Gates: {counts['gates']} across {counts['plans']} plans",
        f"- Make targets: {counts['make_targets']} "
        f"({counts['aggregate_targets']} non-lane aggregate targets)",
        f"- Literal `getenv(\"GX_...\")` hooks: {counts['hooks']}",
        f"- Checked-in fixtures: {counts['fixtures']}",
        f"- Source basenames with multiple qualified paths: "
        f"{counts['duplicate_basenames']}",
        "",
        "## Location classes",
        "",
        "- `resources/` — shipped runtime assets; every file needs a matching",
        "  `license/provenance.json` entry and `make provenance-check`.",
        "- `scripts/fixtures/` — checked-in developer test inputs and reviewed",
        "  baselines; they are not shipped assets and stay outside",
        "  `license/provenance.json`.",
        "- Local generated captures/evidence — disposable scratch files and",
        "  receipts outside the tracked tree; per-run helpers clean success",
        "  output and retain failure evidence (see `docs/disk_budget.md`).",
        "- Baseline JSON files under `scripts/fixtures/` — update deliberately",
        "  with their documented tools; never rewrite automatically.",
        "",
        "## Gate, script, target, tool and plan aliases",
        "",
        "| Gate | Tiers | Mode | Script | Make alias(es) | Tool(s) | "
        "Plans |",
        "|---|---|---|---|---|---|---|",
    ])
    for gate in index["gates"]:
        lines.append(
            f"| `{gate['name']}` | {'/'.join(gate['tiers'])} | "
            f"{gate['mode']} | `{gate['script']}` | "
            f"{_fmt_codes(gate['make_targets'], 3)} | "
            f"{_fmt_codes(gate['tools'])} | "
            f"{_fmt_codes(gate['plans'])} |")
    lines.extend([
        "",
        "## Aggregate Make targets (non-lane)",
        "",
        "Targets that directly invoke more than one script/test module; lane",
        "targets (`check`, `check-cpu`, `check-fast`, `check-all`,",
        "`check-changed`, `audit-summary`, `audit-summary-full`) are",
        "summarized by `check-plan` and the gate table instead.",
        "",
        "| Make target | Invoked script/test modules |",
        "|---|---|",
    ])
    for item in index["aggregate_targets"]:
        lines.append(
            f"| `{item['target']}` | {_fmt_codes(item['scripts'], 5)} |")
    lines.extend([
        "",
        "## Diagnostic and gate hook lookup",
        "",
        "Literal `getenv(\"GX_...\")` names are inventoried with defining",
        "source, script references, docs references and an advisory class in",
        "[`hook_inventory.md`](hook_inventory.md). Classes are heuristic",
        "labels, not a promise that a hook is supported or public; documented",
        "user settings remain the authority.",
        "",
        "| Class | Count |",
        "|---|---:|",
    ])
    for classification, count in index["hook_counts"].items():
        lines.append(f"| `{classification}` | {count} |")
    lines.extend([
        "",
        "## Checked-in fixture index",
        "",
        "| Fixture | Purpose |",
        "|---|---|",
    ])
    for fixture in index["fixtures"]:
        lines.append(
            f"| `{fixture['path']}` | {fixture['purpose']} |")
    lines.extend([
        "",
        "## Duplicate source basenames",
        "",
        "| Basename | Qualified paths |",
        "|---|---|",
    ])
    for item in index["duplicates"]:
        lines.append(
            f"| `{item['basename']}` | {_fmt_codes(item['paths'])} |")
    lines.extend(["", f"Total: {counts['gates']} gate rows, "
                  f"{counts['hooks']} hooks, {counts['fixtures']} fixtures, "
                  f"{counts['duplicate_basenames']} duplicate source basenames."])
    return "\n".join(lines) + "\n"


def render_hook_document(index):
    lines = _render_common_header(
        "gX diagnostic hook inventory",
        [
            "Literal `getenv(\"GX_...\")` names found under `src/`, with",
            "defining source locations and references in tracked `scripts/`",
            "and `docs/` files. Classification is advisory and heuristic:",
            "`failure-injection` matches FAIL/FAULT/INJECT/CRASH/CORRUPT",
            "tokens; `diagnostic` covers `GX_T_*` and",
            "TRACE/DEBUG/DUMP/STATS/AUDIT/PROFILE names; `gate-only` is",
            "script-referenced without documentation; `documented` appears",
            "in docs; `script-referenced` and `internal-unreferenced` are",
            "the fallbacks. This inventory does not make any hook a",
            "supported user-facing setting.",
            "",
            "Use `python3 scripts/code_lookup.py --hook <name>` (or",
            "`--search`) for full, untruncated source/script/doc lists and",
            "JSON output. Gate selection and evidence remain in `gates.toml`",
            "and `plans.toml`; the generator's own documentation, tool and",
            "tests are excluded from references to avoid self-references.",
        ])
    lines.extend([
        "## Classification counts",
        "",
        "| Class | Count |",
        "|---|---:|",
    ])
    for classification, count in index["hook_counts"].items():
        lines.append(f"| `{classification}` | {count} |")
    lines.extend([
        "",
        "## Hooks",
        "",
        "| Hook | Class | Defining source(s) | Script references | "
        "Documentation references |",
        "|---|---|---|---|---|",
    ])
    for hook in index["hooks"]:
        lines.append(
            f"| `{hook['name']}` | `{hook['classification']}` | "
            f"{_fmt_sources(hook['sources'])} | "
            f"{_fmt_codes(hook['scripts'], 2)} | "
            f"{_fmt_codes(hook['docs'], 2)} |")
    lines.extend(["", f"Total: {len(index['hooks'])} literal hooks."])
    return "\n".join(lines) + "\n"


def find_gate(index, name):
    for gate in index["gates"]:
        if gate["name"] == name:
            return gate
    return None


def find_hook(index, name):
    for hook in index["hooks"]:
        if hook["name"] == name:
            return hook
    return None


def search_index(index, query):
    needle = query.strip().lower()
    if not needle:
        raise ValueError("search query is empty")
    gates = []
    for gate in index["gates"]:
        haystack = " ".join([
            gate["name"], gate["script"], gate["mode"], gate["group"],
            " ".join(gate["tiers"]), " ".join(gate["args"]),
            " ".join(gate["make_targets"]), " ".join(gate["tools"]),
            " ".join(gate["plans"]), gate["description"],
        ]).lower()
        if needle in haystack:
            gates.append(gate["name"])
    hooks = [hook["name"] for hook in index["hooks"]
             if needle in hook["name"].lower()]
    fixtures = [item for item in index["fixtures"]
                if needle in item["path"].lower()
                or needle in item["purpose"].lower()]
    targets = [
        target for target, refs in sorted(index["targets"].items())
        if needle in target.lower()
        or any(needle in ref.lower() for ref in refs)
    ]
    return {
        "query": query,
        "gates": gates,
        "hooks": hooks,
        "fixtures": fixtures,
        "targets": targets,
        "counts": {
            "gates": len(gates),
            "hooks": len(hooks),
            "fixtures": len(fixtures),
            "targets": len(targets),
        },
    }


def path_matches(index, text):
    needle = text.strip().lower()
    if not needle:
        raise ValueError("path query is empty")
    exact_name = "/" not in needle and "." in needle
    duplicate_names = {item["basename"] for item in index["duplicates"]}
    matches = []
    for path in index["tracked"]:
        name = Path(path).name.lower()
        hit = name == needle if exact_name else needle in path.lower()
        if hit:
            matches.append({
                "path": path,
                "basename": Path(path).name,
                "duplicate_basename": Path(path).name in duplicate_names,
            })
    return {"query": text, "matches": matches, "count": len(matches)}


def summary(index):
    return {
        "schema": SCHEMA_VERSION,
        "report_only": True,
        "counts": index["counts"],
        "hook_counts": index["hook_counts"],
        "classification_note": (
            "hook classes are advisory heuristics, not supported-setting "
            "contracts"),
    }


def print_summary(index):
    counts = index["counts"]
    print("CODE_LOOKUP: report only; no gates, files or receipts were changed")
    print(f"  gates    {counts['gates']} across {counts['plans']} plans")
    print(f"  targets  {counts['make_targets']} "
          f"({counts['aggregate_targets']} non-lane aggregate)")
    print(f"  hooks    {counts['hooks']} "
          f"({', '.join(f'{k}={v}' for k, v in index['hook_counts'].items())})")
    print(f"  fixtures {counts['fixtures']}; duplicate source basenames "
          f"{counts['duplicate_basenames']}")
    print("  query    --gate bloom | --hook GX_T_SSR_MARCH_TRACE | "
          "--path schema.c | --search console")


def print_gate(gate):
    print(f"GATE {gate['name']} group={gate['group']} "
          f"tiers={'/'.join(gate['tiers'])} mode={gate['mode']}")
    print(f"  script   {gate['script']} {' '.join(gate['args'])}".rstrip())
    print(f"  make     {', '.join(gate['make_targets']) or 'none'}")
    print(f"  tools    {', '.join(gate['tools']) or 'none'}")
    print(f"  plans    {', '.join(gate['plans']) or 'none'}")
    print(f"  requires {', '.join(gate['requires']) or 'none'}")
    if gate["description"]:
        print("  purpose  " + gate["description"])


def print_hook(hook):
    print(f"HOOK {hook['name']} classification={hook['classification']}")
    for item in hook["sources"]:
        print(f"  source   {item['path']}:" +
              ",".join(str(line) for line in item["lines"]))
    print(f"  scripts  {', '.join(hook['scripts']) or 'none'}")
    print(f"  docs     {', '.join(hook['docs']) or 'none'}")
    print("  caution  classification is heuristic, not a supported-setting "
          "contract")


def print_search(result):
    counts = result["counts"]
    print(f"SEARCH {result['query']}: gates={counts['gates']} "
          f"hooks={counts['hooks']} fixtures={counts['fixtures']} "
          f"targets={counts['targets']}")
    for heading, values in (
            ("gate", result["gates"]),
            ("hook", result["hooks"]),
            ("target", result["targets"]),
            ("fixture", [item["path"] for item in result["fixtures"]])):
        for value in values[:20]:
            print(f"  {heading} {value}")
        if len(values) > 20:
            print(f"  {heading} ... (+{len(values) - 20})")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doc", type=Path, default=DEFAULT_DOC)
    parser.add_argument("--hooks-doc", type=Path, default=DEFAULT_HOOKS_DOC)
    parser.add_argument("--json", action="store_true")
    queries = parser.add_mutually_exclusive_group()
    queries.add_argument("--gate", metavar="NAME")
    queries.add_argument("--hook", metavar="NAME")
    queries.add_argument("--path", metavar="TEXT")
    queries.add_argument("--search", metavar="TEXT")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", action="store_true")
    actions.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    try:
        index = build_index()
        rendered = render_document(index)
        rendered_hooks = render_hook_document(index)
        if args.write:
            for path, text in ((args.doc, rendered),
                               (args.hooks_doc, rendered_hooks)):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            print(f"CODE_LOOKUP: wrote {args.doc} and {args.hooks_doc} "
                  f"({index['counts']['gates']} gates, "
                  f"{index['counts']['hooks']} hooks)")
            return 0
        if args.check:
            for path, text in ((args.doc, rendered),
                               (args.hooks_doc, rendered_hooks)):
                if not path.is_file():
                    print(f"CODE_LOOKUP: missing {path}; run --write",
                          file=sys.stderr)
                    return 1
                if path.read_text(encoding="utf-8") != text:
                    print(f"CODE_LOOKUP: {path} is stale; run --write",
                          file=sys.stderr)
                    return 1
            print(f"CODE_LOOKUP: PASS — {index['counts']['gates']} gates, "
                  f"{index['counts']['hooks']} hooks, "
                  f"{index['counts']['fixtures']} fixtures, index current")
            return 0
        if args.gate:
            gate = find_gate(index, args.gate)
            if gate is None:
                print(f"CODE_LOOKUP: FAIL — unknown gate: {args.gate}",
                      file=sys.stderr)
                return 1
            if args.json:
                print(json.dumps(gate, indent=2, sort_keys=True))
            else:
                print_gate(gate)
            return 0
        if args.hook:
            hook = find_hook(index, args.hook)
            if hook is None:
                print(f"CODE_LOOKUP: FAIL — unknown hook: {args.hook}",
                      file=sys.stderr)
                return 1
            if args.json:
                print(json.dumps(hook, indent=2, sort_keys=True))
            else:
                print_hook(hook)
            return 0
        if args.path:
            result = path_matches(index, args.path)
            if args.json:
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                print(f"PATH {args.path}: {result['count']} match(es)")
                for item in result["matches"]:
                    suffix = " (duplicate basename)" \
                        if item["duplicate_basename"] else ""
                    print(f"  {item['path']}{suffix}")
            return 0
        if args.search:
            result = search_index(index, args.search)
            if args.json:
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                print_search(result)
            return 0
        payload = summary(index)
        if args.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print_summary(index)
        return 0
    except (OSError, RuntimeError, ValueError,
            subprocess.SubprocessError) as error:
        print(f"CODE_LOOKUP: FAIL — {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
