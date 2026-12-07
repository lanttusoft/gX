#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: read-only correspondence map from the renderer feature table to the GFX
#   editor surface. Joins feature ids/labels/state predicates/dependencies to
#   panel/control labels and Basic/Advanced/Expert tiers. Static analysis only;
#   runtime visibility remains with the editor gates.

"""Map renderer features to their GFX editor controls and UI tiers."""

import argparse
import json
import re
import sys
from pathlib import Path

import gfx_layout_analyzer as hierarchy


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FEATURES = ROOT / "src" / "renderer" / "gfx" / "features.c"
DEFAULT_SCHEMA = ROOT / "src" / "renderer" / "gfx" / "schema.c"
DEFAULT_EDITOR = ROOT / "src" / "tools" / "gfx" / "gfx_editor.cpp"
#ai: GX-I194 — extracted panel modules are part of the editor surface.
PANEL_EDITORS = [
    DEFAULT_EDITOR,
    ROOT / "src" / "tools" / "gfx" / "render_panel.cpp",
]


def default_editor_text():
    return "\n".join(path.read_text(encoding="utf-8")
                      for path in PANEL_EDITORS)

ENUM_RE = re.compile(
    r"typedef\s+enum\s+gX_RendererGFX_FeatureId\s*\{(?P<body>.*?)\}"
    r"\s*gX_RendererGFX_FeatureId;", re.S)
ENUM_ITEM_RE = re.compile(
    r"(GX_GFX_FEATURE_\w+)\s*(?:=\s*(\d+))?\s*,?")
TABLE_RE = re.compile(
    r"gX_FeatureSpecs\s*\[[^\]]*\]\s*=\s*\{(?P<body>.*?)\n\};", re.S)
ENTRY_RE = re.compile(
    r'\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*(feature_\w+)\s*,\s*'
    r'([^,]+)\s*,\s*([01])\s*,\s*([01])\s*,\s*(-?\d+)\s*,\s*'
    r'"([^"]*)"\s*,\s*"([^"]*)"\s*\}', re.S)
PRED_RE = re.compile(
    r"static\s+gX_I1\s+(feature_\w+)\s*\([^)]*\)\s*\{(?P<body>.*?)\}",
    re.S)
STATE_RE = re.compile(r"gfx->state\.(ENABLE_\w+)")
SCHEMA_RE = re.compile(
    r'GX_SCHEMA_(BOOL|I32|F32|COLOR|STRING)(?:_DEF)?\s*\(\s*'
    r'"([^"]+)"\s*,\s*gX_RendererGFX_State\s*,\s*(\w+)')
DEPENDS_RE = re.compile(r"GX_GFX_FEATURE_(\w+)")
FEATURE_BIT_RE = re.compile(r"GX_FEATURE_BIT\s*\(\s*GX_GFX_FEATURE_(\w+)\s*\)")
CONTROL_DISTANCE = 14


def _line_number(source, offset):
    return source.count("\n", 0, offset) + 1


def parse_feature_enum(source):
    masked = hierarchy._mask_comments(source)
    match = ENUM_RE.search(masked)
    if not match:
        raise ValueError("feature enum not found")
    names = []
    for item in ENUM_ITEM_RE.finditer(match.group("body")):
        name = item.group(1)
        if name == "GX_GFX_FEATURE_COUNT":
            continue
        names.append(name)
    if not names:
        raise ValueError("feature enum is empty")
    return {name: index for index, name in enumerate(names)}


def parse_predicates(source):
    masked = hierarchy._mask_comments(source)
    predicates = {}
    for match in PRED_RE.finditer(masked):
        name = match.group(1)
        body = match.group("body")
        state_match = STATE_RE.search(body)
        state = state_match.group(1) if state_match else None
        derived = False
        if state is None and "HasSsgi" in body:
            state = "ENABLE_SSAO"
            derived = True
        predicates[name] = {
            "state": state,
            "context": state is None,
            "derived": derived,
        }
    return predicates


def parse_feature_table(source):
    masked = hierarchy._mask_comments(source)
    table = TABLE_RE.search(masked)
    if not table:
        raise ValueError("feature table not found")
    ids = parse_feature_enum(source)
    predicates = parse_predicates(source)
    features = []
    for match in ENTRY_RE.finditer(table.group("body")):
        feature_id, label, predicate, depends_expr, needs_hdr, has_effects, \
            cost, passes, targets = match.groups()
        if predicate not in predicates:
            raise ValueError(f"{feature_id}: predicate {predicate} not found")
        dependency_names = FEATURE_BIT_RE.findall(depends_expr)
        depends = [f"GX_GFX_FEATURE_{name}" for name in dependency_names]
        features.append({
            "id": feature_id,
            "label": label,
            "predicate": predicate,
            "state": predicates[predicate]["state"],
            "context": predicates[predicate]["context"],
            "derivedState": predicates[predicate]["derived"],
            "dependsOn": depends,
            "needsHdr": needs_hdr == "1",
            "hasEffects": has_effects == "1",
            "cost": int(cost),
            "passes": passes,
            "targets": targets,
            "enumIndex": len(features),
        })
    if not features:
        raise ValueError("feature table is empty")
    if len(features) != len(ids):
        raise ValueError(
            f"feature table has {len(features)} entries, enum has {len(ids)}")
    return features


def parse_schema(source):
    masked = hierarchy._mask_comments(source)
    fields = {}
    for match in SCHEMA_RE.finditer(masked):
        kind, key, state = match.groups()
        fields[state] = {"key": key, "type": kind}
    return fields


def _function_ranges(source):
    masked = hierarchy._mask_comments(source)
    ranges = []
    for match in hierarchy.FUNCTION_RE.finditer(masked):
        open_brace = match.end() - 1
        close_brace = hierarchy._matching_brace(source, open_brace)
        if close_brace < 0:
            continue
        ranges.append({
            "function": match.group(1),
            "start": _line_number(source, match.start()),
            "end": _line_number(source, close_brace),
        })
    return ranges


def _panel_controls(panel):
    for path, control in hierarchy._walk_controls(
            panel["sections"], panel["controls"]):
        yield path, control


def _nearest_control(panel, line):
    if not panel:
        return None, ()
    #ai: state reads usually sit just above their checkbox; prefer the next
    #   control, then fall back to the closest preceding one. This avoids
    #   attaching a state field to an unrelated slider on the previous line.
    controls = list(_panel_controls(panel))
    after = [
        (path, control) for path, control in controls
        if line <= control["line"] <= line + CONTROL_DISTANCE]
    if after:
        path, control = min(after, key=lambda item: item[1]["line"])
        return control, path
    before = [
        (path, control) for path, control in controls
        if line - CONTROL_DISTANCE <= control["line"] < line]
    if before:
        path, control = max(before, key=lambda item: item[1]["line"])
        return control, path
    return None, ()


def parse_editor(source, source_name="<editor>"):
    report = hierarchy.analyze_source(source, source_name)
    panels = {panel["function"]: panel for panel in report["panels"]}
    return report, panels, _function_ranges(source)


def _state_refs(source, state, panels, ranges):
    masked = hierarchy._mask_comments(source)
    refs = []
    for match in re.finditer(rf"\b{re.escape(state)}\b", masked):
        line = _line_number(source, match.start())
        owner = None
        for function_range in ranges:
            if function_range["start"] <= line <= function_range["end"]:
                owner = function_range
                break
        panel = panels.get(owner["function"]) if owner else None
        control, path = _nearest_control(panel, line)
        refs.append({
            "line": line,
            "function": owner["function"] if owner else "<file>",
            "panel": panel["label"] if panel else (
                owner["function"] if owner else ""),
            "section": " > ".join(path),
            "control": control["label"] if control else "",
            "kind": control["kind"] if control else "",
            "tier": control["tier"] if control else (
                panel["tier"] if panel else "UNSPECIFIED"),
            "domain": (control.get("domain") if control else
                (panel.get("domain") if panel else None)),
        })
    unique = []
    seen = set()
    for ref in refs:
        key = (ref["line"], ref["function"], ref["control"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(ref)
    return unique


def _generic_panel(panels):
    for panel in panels.values():
        if panel["function"] == "gfx_features_panel":
            return {
                "panel": panel["label"],
                "function": panel["function"],
                "tier": panel["tier"],
                "domain": panel.get("domain"),
                "line": panel["line"],
            }
    for panel in panels.values():
        if panel["label"].lower() == "features":
            return {
                "panel": panel["label"],
                "function": panel["function"],
                "tier": panel["tier"],
                "domain": panel.get("domain"),
                "line": panel["line"],
            }
    return None


def build_map(feature_source, schema_source, editor_source,
              editor_name="<editor>"):
    features = parse_feature_table(feature_source)
    schema = parse_schema(schema_source)
    editor_report, panels, ranges = parse_editor(editor_source, editor_name)
    generic = _generic_panel(panels)
    mapped_states = set()
    mapped = []
    for feature in features:
        state = feature["state"]
        refs = _state_refs(editor_source, state, panels, ranges) if state else []
        if state:
            mapped_states.add(state)
        tiers = sorted({ref["tier"] for ref in refs})
        domains = sorted({ref["domain"] for ref in refs if ref["domain"]})
        if generic:
            tiers.append(generic["tier"])
            tiers = sorted(set(tiers))
            if generic.get("domain") and generic["domain"] not in domains:
                domains.append(generic["domain"])
                domains.sort()
        mapped.append({
            **feature,
            "presetKey": schema.get(state, {}).get("key") if state else None,
            "presetType": schema.get(state, {}).get("type") if state else None,
            "genericPanel": generic,
            "editorRefs": refs,
            "domains": domains,
            "tiers": tiers,
            #ai: the levels are cumulative; Advanced sees Basic and Expert sees
            #   both lower tiers. Exposure here is availability, not placement.
            "basicExposed": "BASIC" in tiers,
            "advancedExposed": bool(set(tiers) & {"BASIC", "ADVANCED"}),
            "expertExposed": bool(tiers),
            "expertExtra": "EXPERT" in tiers,
            "dedicated": bool(refs),
        })
    unmapped_states = sorted(set(schema) - mapped_states)
    state_counts = {}
    for feature in mapped:
        if feature["state"]:
            state_counts.setdefault(feature["state"], []).append(feature["id"])
    duplicate_states = {
        state: ids for state, ids in sorted(state_counts.items())
        if len(ids) > 1
    }
    duplicate_ids = sorted({
        feature["id"] for feature in mapped
        if sum(1 for other in mapped if other["id"] == feature["id"]) > 1
    })
    context_features = [feature["id"] for feature in mapped if feature["context"]]
    generic_only = [feature["id"] for feature in mapped if not feature["dedicated"]]
    missing_schema = [
        feature["id"] for feature in mapped
        if feature["state"] and feature["state"] not in schema
    ]
    untiered = [
        feature["id"] for feature in mapped
        if any(ref["control"] and ref["tier"] == "UNSPECIFIED"
               for ref in feature["editorRefs"])
    ]
    findings = {
        "context_features": context_features,
        "generic_only": generic_only,
        "missing_schema": missing_schema,
        "duplicate_ids": duplicate_ids,
        "duplicate_states": duplicate_states,
        "unmapped_schema_states": unmapped_states,
        "untiered_features": untiered,
        "parse_errors": editor_report["parse_errors"],
    }
    totals = {
        "features": len(mapped),
        "basic": sum(1 for feature in mapped if feature["basicExposed"]),
        "advanced": sum(1 for feature in mapped if feature["advancedExposed"]),
        "expert": sum(1 for feature in mapped if feature["expertExposed"]),
        "expertExtra": sum(1 for feature in mapped if feature["expertExtra"]),
        "dedicated": sum(1 for feature in mapped if feature["dedicated"]),
        "context": len(context_features),
        "generic_only": len(generic_only),
        "untiered": len(untiered),
        "unmapped_schema_states": len(unmapped_states),
        "parse_errors": len(editor_report["parse_errors"]),
    }
    return {
        "schema": 1,
        "sources": {
            "features": str(DEFAULT_FEATURES),
            "schema": str(DEFAULT_SCHEMA),
            "editor": str(editor_name),
        },
        "genericPanel": generic,
        "features": mapped,
        "findings": findings,
        "totals": totals,
    }


def validate(report):
    errors = []
    findings = report["findings"]
    if not report["features"]:
        errors.append("feature table is empty")
    if findings["duplicate_ids"]:
        errors.append("duplicate feature ids: " + ", ".join(findings["duplicate_ids"]))
    if findings["missing_schema"]:
        errors.append("feature state missing from schema: "
                      + ", ".join(findings["missing_schema"]))
    if not report["genericPanel"]:
        errors.append("generic Features panel not found")
    if findings["parse_errors"]:
        errors.append("editor hierarchy parse errors: "
                      + "; ".join(findings["parse_errors"]))
    return errors


def render_markdown(report):
    totals = report["totals"]
    lines = [
        "# Feature → GFX editor correspondence",
        "",
        f"Features: {totals['features']} · dedicated controls: "
        f"{totals['dedicated']} · generic-only: {totals['generic_only']} · "
        f"context-only: {totals['context']}",
        "",
        "| Feature | Domain | State | Basic | Advanced | Expert | Editor surface |",
        "|---|---|---|---|---|---|---|",
    ]
    for feature in report["features"]:
        surfaces = []
        for ref in feature["editorRefs"]:
            label = ref["control"] or ref["panel"] or ref["function"]
            surfaces.append(f"{label} ({ref['tier']})")
        if not surfaces and report["genericPanel"]:
            surfaces.append(
                f"{report['genericPanel']['panel']} "
                f"({report['genericPanel']['tier']})")
        lines.append(
            f"| `{feature['id']}` | "
            f"{', '.join(feature['domains']) or '—'} "
            f"| `{feature['state'] or 'context'}` "
            f"| {'yes' if feature['basicExposed'] else '—'} "
            f"| {'yes' if feature['advancedExposed'] else '—'} "
            f"| {'yes' if feature['expertExposed'] else '—'} "
            f"| {'; '.join(surfaces)} |")
    findings = report["findings"]
    lines.extend(["", "## Findings", ""])
    lines.append(f"- Generic-only features: {len(findings['generic_only'])}")
    lines.append(f"- Features with untiered controls: "
                 f"{len(findings['untiered_features'])}")
    lines.append(f"- Context-only features: {len(findings['context_features'])}")
    lines.append(f"- Schema states not in the feature table: "
                 f"{len(findings['unmapped_schema_states'])}")
    if findings["duplicate_states"]:
        lines.append("- Shared state fields: " + ", ".join(
            f"`{state}` → {', '.join(ids)}"
            for state, ids in findings["duplicate_states"].items()))
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--features", type=Path, default=DEFAULT_FEATURES)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--editor", type=Path, default=None)
    parser.add_argument("--json", type=Path, help="write the JSON map")
    parser.add_argument("--markdown", type=Path, help="write the Markdown map")
    parser.add_argument("--check", action="store_true",
                        help="fail on missing/duplicate mappings")
    parser.add_argument("--search", help="filter feature ids/labels/states")
    args = parser.parse_args()
    try:
        report = build_map(
            args.features.read_text(encoding="utf-8"),
            args.schema.read_text(encoding="utf-8"),
            args.editor.read_text(encoding="utf-8")
            if args.editor else default_editor_text(),
            str(args.editor or DEFAULT_EDITOR))
    except (OSError, ValueError) as error:
        print(f"GFX_FEATURE_EDITOR_MAP: FAIL — {error}", file=sys.stderr)
        return 1
    if args.search:
        needle = args.search.lower()
        report["features"] = [
            feature for feature in report["features"]
            if needle in feature["id"].lower()
            or needle in feature["label"].lower()
            or needle in (feature["state"] or "").lower()]
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(render_markdown(report))
    if args.check:
        errors = validate(report)
        if errors:
            for error in errors:
                print(f"GFX_FEATURE_EDITOR_MAP: FAIL — {error}", file=sys.stderr)
            return 1
        totals = report["totals"]
        print("GFX_FEATURE_EDITOR_MAP: PASS "
              f"features={totals['features']} "
              f"basic={totals['basic']} advanced={totals['advanced']} "
              f"expert={totals['expert']} dedicated={totals['dedicated']} "
              f"generic-only={totals['generic_only']} "
              f"untiered={totals['untiered']}")
        return 0
    if not args.json and not args.markdown:
        print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
