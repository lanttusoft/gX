#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: read-only GFX editor hierarchy analyzer. Parses the immediate-mode panel
#   source into panel/section/control trees with UI tiers, then reports UX
#   findings such as duplicate/ambiguous/long labels, empty sections, basic-mode
#   coverage and control density. No engine capture or source writes.
"""Analyze the GFX editor panel hierarchy and UX inventory.

The editor is immediate-mode ImGui, so the static source is the reliable
inventory for hidden/basic/advanced sections. Runtime geometry remains the
authority for clipping/overlap; layout-report.py covers that separately.
"""

import argparse
import json
import re
import sys
from pathlib import Path

import audit_common as audit


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "src" / "tools" / "gfx" / "gfx_editor.cpp"
#ai: GX-I194 — the raymarch authoring panel moved out of the editor TU; the
#    static inventory still covers it as part of the GFX editor surface.
PANEL_SOURCES = [
    DEFAULT_SOURCE,
    ROOT / "src" / "tools" / "gfx" / "raymarch_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "render_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "fx_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "lights_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "debug_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "animation_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "model_orbit_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "model_material_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "model_surface_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "model_overrides_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "scene_create_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "decals_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "scene_prefabs_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "pp_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "texture_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "model_text_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "scene_audit.cpp",
    ROOT / "src" / "tools" / "gfx" / "model_inspector_panel.cpp",
    ROOT / "src" / "tools" / "gfx" / "reflect_panel.cpp",
]


def default_source_text():
    return "\n".join(path.read_text(encoding="utf-8")
                      for path in PANEL_SOURCES)
DEFAULT_OUT = audit.SCRATCH / "gfx_layout_analyzer"
SECTION_RE = re.compile(
    r'(?:if\s*\(\s*)?ImGui::(CollapsingHeader|TreeNode|BeginTabItem)'
    r'\s*\(\s*"([^"]*)"')
CONTROL_RE = re.compile(
    r'(?:ImGui::(Checkbox|SliderFloat|SliderInt|DragFloat|DragFloat2|'
    r'DragFloat3|DragFloat4|DragInt|InputText|InputFloat|InputInt|Combo|'
    r'ColorEdit3|ColorEdit4|ColorButton|Button|SmallButton|RadioButton|'
    r'Selectable|MenuItem|PlotLines)'
    r'|gfx_color_edit|ColorEdit)\s*\(\s*"([^"]*)"')
TIER_RE = re.compile(
    r'gfx_ui_(?:domain_)?section\s*\(\s*'
    r'(?:GX_SETTINGS_UI_DOMAIN_(\w+)\s*,\s*)?'
    r'(?:\(const\s+gX_I8\s*\*\)\s*)?"([^"]*)"\s*,\s*'
    r'(GX_SETTINGS_UI_\w+)')
TIER_ASSIGN_RE = re.compile(
    r'gX_I1\s+(\w+)\s*=\s*gfx_ui_(?:domain_)?section\s*\(\s*'
    r'(?:GX_SETTINGS_UI_DOMAIN_(\w+)\s*,\s*)?'
    r'(?:\(const\s+gX_I8\s*\*\)\s*)?"[^"]*"\s*,\s*'
    r'GX_SETTINGS_UI_(\w+)')
TIER_BLOCK_RE = re.compile(r'if\s*\(\s*(\w+)\s*\)\s*\{')
FUNCTION_RE = re.compile(
    r'^[ \t]*(?:static\s+)?gX_I0\s+([A-Za-z_]\w*)\s*'
    r'\([^;{}]*\)\s*\{', re.MULTILINE)
MAX_LABEL = 32
#ai: cognitive-load budgets (GX-I075). Explicit Basic sections are hard
#   budgets; denser Advanced/Expert and untiered reports are advisory.
DENSE_SECTION_CONTROLS = 12
DENSE_BASIC_SECTION_CONTROLS = 7
DENSE_PANEL_CONTROLS = 40


def _line_number(source, offset):
    return source.count("\n", 0, offset) + 1


def _mask_comments(source):
    """Blank comments while preserving strings, newlines and offsets."""
    out = list(source)
    index = 0
    state = "code"
    while index < len(source):
        char = source[index]
        nxt = source[index + 1] if index + 1 < len(source) else ""
        if state == "code":
            if char == "/" and nxt == "/":
                out[index] = out[index + 1] = " "
                state = "line"
                index += 2
                continue
            if char == "/" and nxt == "*":
                out[index] = out[index + 1] = " "
                state = "block"
                index += 2
                continue
            if char == '"':
                state = "string"
            elif char == "'":
                state = "char"
        elif state == "line":
            if char == "\n":
                state = "code"
            else:
                out[index] = " "
        elif state == "block":
            if char == "*" and nxt == "/":
                out[index] = out[index + 1] = " "
                state = "code"
                index += 2
                continue
            if char != "\n":
                out[index] = " "
        elif state == "string":
            if char == "\\":
                index += 1
            elif char == '"':
                state = "code"
        elif state == "char":
            if char == "\\":
                index += 1
            elif char == "'":
                state = "code"
        index += 1
    return "".join(out)


def _matching_brace(source, start):
    depth = 0
    index = start
    state = "code"
    while index < len(source):
        char = source[index]
        nxt = source[index + 1] if index + 1 < len(source) else ""
        if state == "code":
            if char == "/" and nxt == "/":
                state = "line"
                index += 2
                continue
            if char == "/" and nxt == "*":
                state = "block"
                index += 2
                continue
            if char == '"':
                state = "string"
            elif char == "'":
                state = "char"
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return index
        elif state == "line":
            if char == "\n":
                state = "code"
        elif state == "block":
            if char == "*" and nxt == "/":
                state = "code"
                index += 2
                continue
        elif state == "string":
            if char == "\\":
                index += 1
            elif char == '"':
                state = "code"
        elif state == "char":
            if char == "\\":
                index += 1
            elif char == "'":
                state = "code"
        index += 1
    return -1


def _next_brace(source, start):
    index = start
    while index < len(source):
        char = source[index]
        if char == "{":
            return index
        if char == ";":
            return -1
        index += 1
    return -1


def _first_group(regex, text):
    match = regex.search(text)
    return match.groups() if match else (None, None)


def _section_scan(body, base_offset, full_source, tier=None, tier_vars=None,
                  domain=None, domain_vars=None, depth=0):
    body = _mask_comments(body)
    sections = []
    controls = []
    markers = []
    cursor = 0
    current_tier = tier
    current_domain = domain
    while cursor < len(body):
        section_match = SECTION_RE.search(body, cursor)
        control_match = CONTROL_RE.search(body, cursor)
        tier_match = TIER_RE.search(body, cursor)
        block_match = TIER_BLOCK_RE.search(body, cursor)
        if block_match and block_match.group(1) not in tier_vars:
            block_match = None
        candidates = [match for match in
                      (section_match, control_match, tier_match)
                      if match] + ([block_match] if block_match else [])
        if not candidates:
            break
        match = min(candidates, key=lambda item: item.start())
        if match is block_match:
            open_brace = block_match.end() - 1
            close_brace = _matching_brace(body, open_brace)
            if close_brace < 0:
                raise ValueError(
                    f"unbalanced tier block '{block_match.group(1)}'")
            block = block_match.group(1)
            child = _section_scan(
                body[open_brace + 1:close_brace],
                base_offset + open_brace + 1, full_source,
                tier_vars[block], tier_vars,
                (domain_vars or {}).get(block), domain_vars, depth + 1)
            sections.extend(child[0])
            controls.extend(child[1])
            markers.extend(child[2])
            cursor = close_brace + 1
            continue
        if match is tier_match:
            markers.append({
                "name": match.group(2),
                "tier": match.group(3).replace("GX_SETTINGS_UI_", ""),
                "domain": match.group(1),
                "line": _line_number(full_source, base_offset + match.start()),
            })
            cursor = match.end()
            continue
        if match is control_match:
            controls.append({
                "kind": match.group(1) or "ColorEdit",
                "label": match.group(2),
                "tier": current_tier or "UNSPECIFIED",
                "domain": current_domain,
                "line": _line_number(full_source, base_offset + match.start()),
            })
            cursor = match.end()
            continue
        #ai: `if (!ImGui::CollapsingHeader("Panel")) return;` is a panel guard,
        #   not a section body; the rest of the function remains panel scope.
        statement_start = max(
            body.rfind(";", 0, match.start()),
            body.rfind("{", 0, match.start()),
            body.rfind("}", 0, match.start())) + 1
        prefix = body[statement_start:match.start()]
        if "if" in prefix and "!" in prefix:
            cursor = match.end()
            terminator = body.find(";", cursor)
            if terminator >= 0:
                cursor = terminator + 1
            continue
        is_if = ("if" in prefix
                 or match.group(0).lstrip().startswith("if"))
        open_brace = _next_brace(body, match.end()) if is_if else -1
        if open_brace < 0:
            sections.append({
                "kind": match.group(1),
                "label": match.group(2),
                "tier": current_tier or "UNSPECIFIED",
                "domain": current_domain,
                "line": _line_number(full_source, base_offset + match.start()),
                "sections": [],
                "controls": [],
                "delegates": [],
            })
            cursor = match.end()
            continue
        close_brace = _matching_brace(body, open_brace)
        if close_brace < 0:
            raise ValueError(
                f"unbalanced section '{match.group(2)}' at line "
                f"{_line_number(full_source, base_offset + match.start())}")
        child_body = body[open_brace + 1:close_brace]
        child = _section_scan(child_body, base_offset + open_brace + 1,
                              full_source, current_tier, tier_vars,
                              current_domain, domain_vars, depth + 1)
        delegates = sorted(set(re.findall(
            r"\b(gfx_\w+_panel)\s*\(", child_body)))
        sections.append({
            "kind": match.group(1),
            "label": match.group(2),
            "tier": current_tier or "UNSPECIFIED",
            "domain": current_domain,
            "line": _line_number(full_source, base_offset + match.start()),
            "sections": child[0],
            "controls": child[1],
            "delegates": delegates,
        })
        markers.extend(child[2])
        cursor = close_brace + 1
    return sections, controls, markers


def analyze_source(source, source_name="<synthetic>"):
    masked = _mask_comments(source)
    panels = []
    parse_errors = []
    for match in FUNCTION_RE.finditer(masked):
        name = match.group(1)
        open_brace = match.end() - 1
        close_brace = _matching_brace(source, open_brace)
        if close_brace < 0:
            parse_errors.append(f"{name}: unmatched function brace")
            continue
        body = source[open_brace + 1:close_brace]
        if not any(token in body for token in (
                "ImGui::CollapsingHeader", "ImGui::TreeNode",
                "ImGui::BeginTabItem", "gfx_ui_section",
                "gfx_ui_domain_section")) \
                and not CONTROL_RE.search(body):
            continue
        tier_vars = {
            tier_match.group(1): tier_match.group(3)
            for tier_match in TIER_ASSIGN_RE.finditer(body)
        }
        domain_vars = {
            tier_match.group(1): tier_match.group(2)
            for tier_match in TIER_ASSIGN_RE.finditer(body)
            if tier_match.group(2)
        }
        guard = re.search(
            r'if\s*\([^;{]*!\s*(\w+)[^;{]*CollapsingHeader', body)
        header = re.search(r'ImGui::CollapsingHeader\s*\(\s*"([^"]*)"',
                           body)
        first_marker = TIER_RE.search(body)
        panel_domain = None
        if guard and guard.group(1) in tier_vars:
            panel_tier = tier_vars[guard.group(1)]
            panel_domain = domain_vars.get(guard.group(1))
        elif tier_vars:
            first_var = next(iter(tier_vars))
            panel_tier = tier_vars[first_var]
            panel_domain = domain_vars.get(first_var)
        else:
            panel_tier = (first_marker.group(3).replace("GX_SETTINGS_UI_", "")
                          if first_marker else "UNSPECIFIED")
            panel_domain = first_marker.group(1) if first_marker else None
        try:
            sections, controls, markers = _section_scan(
                body, open_brace + 1, source, panel_tier, tier_vars,
                panel_domain, domain_vars)
        except ValueError as error:
            parse_errors.append(f"{name}: {error}")
            continue
        tier = panel_tier
        label = header.group(1) if header else name
        panels.append({
            "function": name,
            "label": label,
            "tier": tier,
            "domain": panel_domain,
            "line": _line_number(source, match.start()),
            "tier_markers": markers,
            "sections": sections,
            "controls": controls,
        })
    findings = _findings(panels)
    return {
        "schema": 1,
        "source": str(source_name),
        "panels": panels,
        "findings": findings,
        "parse_errors": parse_errors,
        "totals": _totals(panels, findings),
    }


def _walk_controls(sections, controls, path=()):
    for control in controls:
        yield path, control
    for section in sections:
        yield from _walk_controls(section["sections"], section["controls"],
                                  path + (section["label"],))


def _totals(panels, findings):
    section_count = 0
    control_count = 0
    tier_counts = {"BASIC": 0, "ADVANCED": 0, "EXPERT": 0,
                   "UNSPECIFIED": 0}
    max_depth = 0
    for panel in panels:
        def count_sections(sections, depth):
            nonlocal section_count, max_depth
            for section in sections:
                section_count += 1
                max_depth = max(max_depth, depth + 2)
                count_sections(section["sections"], depth + 1)
        count_sections(panel["sections"], 1)
        for section_path, control in _walk_controls(
                panel["sections"], panel["controls"]):
            control_count += 1
            tier = control.get("tier", "UNSPECIFIED")
            tier_counts[tier] = tier_counts.get(tier, 0) + 1
            max_depth = max(max_depth, 3 + len(section_path))
    return {
        "panels": len(panels),
        "sections": section_count,
        "controls": control_count,
        "max_depth": max_depth,
        "tiers": tier_counts,
        "duplicate_labels": len(findings["duplicate_labels"]),
        "ambiguous_labels": len(findings["ambiguous_labels"]),
        "ambiguous_controls": len(findings["ambiguous_controls"]),
        "long_labels": len(findings["long_labels"]),
        "empty_sections": len(findings["empty_sections"]),
        "dense_sections": len(findings["dense_sections"]),
        "basic_budget_violations": len(
            findings["basic_section_budget_violations"]),
        "dense_panels": len(findings["dense_panels"]),
        "untiered_dense_sections": len(findings["untiered_dense_sections"]),
        "parse_errors": len(findings["parse_errors"]),
    }


def _section_control_count(section):
    return len(section["controls"]) + sum(
        _section_control_count(child) for child in section["sections"])


def _density_findings(panels):
    dense_sections = []
    basic_violations = []
    dense_panels = []
    untiered_dense = []
    for panel in panels:
        total = len(panel["controls"]) + sum(
            _section_control_count(section) for section in panel["sections"])
        if total > DENSE_PANEL_CONTROLS:
            dense_panels.append({
                "panel": panel["label"],
                "function": panel["function"],
                "tier": panel["tier"],
                "controls": total,
                "line": panel["line"],
            })
        def scan(sections, path):
            for section in sections:
                count = _section_control_count(section)
                row = {
                    "panel": panel["label"],
                    "section": " > ".join(path + (section["label"],)),
                    "tier": section["tier"],
                    "controls": count,
                    "line": section["line"],
                }
                if count > DENSE_SECTION_CONTROLS:
                    dense_sections.append(row)
                if (section["tier"] == "BASIC"
                        and count > DENSE_BASIC_SECTION_CONTROLS):
                    basic_violations.append(row)
                if (section["tier"] == "UNSPECIFIED"
                        and count > DENSE_SECTION_CONTROLS):
                    untiered_dense.append(row)
                scan(section["sections"],
                     path + (section["label"],))
        scan(panel["sections"], ())
    return {
        "dense_sections": sorted(
            dense_sections, key=lambda item: (-item["controls"], item["line"])),
        "basic_section_budget_violations": sorted(
            basic_violations,
            key=lambda item: (-item["controls"], item["line"])),
        "dense_panels": sorted(
            dense_panels, key=lambda item: (-item["controls"], item["line"])),
        "untiered_dense_sections": sorted(
            untiered_dense,
            key=lambda item: (-item["controls"], item["line"])),
    }


def _findings(panels):
    duplicates = []
    long_labels = []
    empty_sections = []
    panel_labels = {}
    control_panels = {}
    basic_controls = 0
    advanced_controls = 0
    expert_controls = 0
    for panel in panels:
        panel_labels.setdefault(panel["label"], []).append(panel["function"])
        seen = {}
        for section_path, control in _walk_controls(
                panel["sections"], panel["controls"]):
            label = control["label"]
            control_panels.setdefault(label, set()).add(panel["label"])
            key = (section_path, label.lower())
            if key in seen:
                duplicates.append({
                    "panel": panel["label"],
                    "section": " > ".join(section_path) or "<panel>",
                    "label": label,
                    "first_line": seen[key],
                    "second_line": control["line"],
                })
            else:
                seen[key] = control["line"]
            if len(label) > MAX_LABEL:
                long_labels.append({
                    "panel": panel["label"],
                    "section": " > ".join(section_path) or "<panel>",
                    "label": label,
                    "length": len(label),
                    "line": control["line"],
                })
            tier = control.get("tier", "UNSPECIFIED")
            if tier == "BASIC":
                basic_controls += 1
            elif tier == "ADVANCED":
                advanced_controls += 1
            elif tier == "EXPERT":
                expert_controls += 1
        def scan_empty(sections, path):
            for section in sections:
                child_path = path + (section["label"],)
                if (not section["sections"] and not section["controls"]
                        and not section.get("delegates")):
                    empty_sections.append({
                        "panel": panel["label"],
                        "section": " > ".join(child_path),
                        "kind": section["kind"],
                        "line": section["line"],
                    })
                scan_empty(section["sections"], child_path)
        scan_empty(panel["sections"], ())
    ambiguous = [
        {"label": label, "functions": functions}
        for label, functions in sorted(panel_labels.items())
        if len(functions) > 1
    ]
    ambiguous_controls = [
        {"label": label, "panels": sorted(panels)}
        for label, panels in sorted(control_panels.items())
        if len(panels) > 1
    ]
    findings = {
        "duplicate_labels": duplicates,
        "ambiguous_labels": ambiguous,
        "ambiguous_controls": ambiguous_controls,
        "long_labels": long_labels,
        "empty_sections": empty_sections,
        "basic_controls": basic_controls,
        "advanced_controls": advanced_controls,
        "expert_controls": expert_controls,
        "parse_errors": [],
    }
    findings.update(_density_findings(panels))
    return findings


def render_json(report):
    return json.dumps(report, indent=2, sort_keys=True) + "\n"


def render_markdown(report):
    totals = report["totals"]
    lines = [
        "# GFX editor hierarchy analysis",
        "",
        f"Source: `{report['source']}`",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Panels | {totals['panels']} |",
        f"| Sections | {totals['sections']} |",
        f"| Controls | {totals['controls']} |",
        f"| Max depth | {totals['max_depth']} |",
        f"| Basic controls | {totals['tiers'].get('BASIC', 0)} |",
        f"| Advanced controls | {totals['tiers'].get('ADVANCED', 0)} |",
        f"| Expert controls | {totals['tiers'].get('EXPERT', 0)} |",
        f"| Duplicate labels | {totals['duplicate_labels']} |",
        f"| Ambiguous panel labels | {totals['ambiguous_labels']} |",
        f"| Ambiguous control labels | {totals['ambiguous_controls']} |",
        f"| Long labels | {totals['long_labels']} |",
        f"| Empty sections | {totals['empty_sections']} |",
        "",
        "## Panels",
        "",
        "| Panel | Function | Tier | Sections | Controls | Line |",
        "|---|---|---|---:|---:|---:|",
    ]
    for panel in sorted(report["panels"], key=lambda item: item["label"].lower()):
        section_count = 0
        control_count = 0
        def count(sections, controls):
            nonlocal section_count, control_count
            section_count += len(sections)
            control_count += len(controls)
            for section in sections:
                count(section["sections"], section["controls"])
        count(panel["sections"], panel["controls"])
        lines.append(
            f"| {panel['label']} | `{panel['function']}` | {panel['tier']} "
            f"| {section_count} | {control_count} | {panel['line']} |")
    findings = report["findings"]
    lines.extend(["", "## Density (GX-I075)", "",
                  f"- Basic section budget violations: "
                  f"{len(findings['basic_section_budget_violations'])}",
                  f"- Dense sections (> {DENSE_SECTION_CONTROLS} controls): "
                  f"{len(findings['dense_sections'])}",
                  f"- Dense panels (> {DENSE_PANEL_CONTROLS} controls): "
                  f"{len(findings['dense_panels'])}",
                  f"- Untiered dense sections: "
                  f"{len(findings['untiered_dense_sections'])}"])
    for item in findings["basic_section_budget_violations"]:
        lines.append(
            f"- BASIC BUDGET: {item['panel']} / {item['section']} "
            f"has {item['controls']} controls (line {item['line']})")
    for title, key in (
            ("Duplicate labels", "duplicate_labels"),
            ("Ambiguous panel labels", "ambiguous_labels"),
            ("Ambiguous control labels", "ambiguous_controls"),
            ("Long labels", "long_labels"),
            ("Empty sections", "empty_sections")):
        lines.extend(["", f"## {title} ({len(findings[key])})", ""])
        if not findings[key]:
            lines.append("None.")
            continue
        for item in findings[key]:
            if key == "ambiguous_labels":
                lines.append(f"- `{item['label']}`: {', '.join(item['functions'])}")
            elif key == "ambiguous_controls":
                lines.append(f"- `{item['label']}`: {', '.join(item['panels'])}")
            elif key == "long_labels":
                lines.append(f"- `{item['label']}` ({item['length']} chars, "
                             f"{item['panel']} / {item['section']}, "
                             f"line {item['line']})")
            else:
                lines.append(f"- {item.get('panel', '')} / "
                             f"{item.get('section', '')}: `{item.get('label', '')}` "
                             f"(line {item.get('line', item.get('second_line', ''))})")
    if report["parse_errors"]:
        lines.extend(["", "## Parse errors", ""])
        lines.extend(f"- {error}" for error in report["parse_errors"])
    lines.extend(["", "## Notes", "",
                  "- Static immediate-mode inventory; runtime geometry/clipping "
                  "remains the authority and is covered by layout-report.",
                  "- Findings are diagnostic UX evidence, not automatic failures."])
    return "\n".join(lines).rstrip() + "\n"


def check_report(report, min_panels=20, min_sections=30, min_controls=250):
    if report["parse_errors"]:
        raise RuntimeError("parse errors: " + "; ".join(report["parse_errors"]))
    totals = report["totals"]
    if totals["panels"] < min_panels:
        raise RuntimeError(f"only {totals['panels']} panels parsed")
    if totals["sections"] < min_sections:
        raise RuntimeError(f"only {totals['sections']} sections parsed")
    if totals["controls"] < min_controls:
        raise RuntimeError(f"only {totals['controls']} controls parsed")
    labels = {panel["label"].lower() for panel in report["panels"]}
    for needed in ("reflect", "material", "bloom", "quality", "transform"):
        if needed not in labels:
            # Labels may live in sections rather than panel headers.
            section_labels = set()
            for panel in report["panels"]:
                def collect(sections):
                    for section in sections:
                        section_labels.add(section["label"].lower())
                        collect(section["sections"])
                collect(panel["sections"])
            if needed not in section_labels:
                raise RuntimeError(f"essential panel/section '{needed}' missing")
    if totals["tiers"].get("BASIC", 0) <= 0:
        raise RuntimeError("no BASIC-tier controls found")
    if totals["tiers"].get("ADVANCED", 0) <= 0:
        raise RuntimeError("no ADVANCED-tier controls found")
    return totals


def check_budget(report):
    violations = report["findings"]["basic_section_budget_violations"]
    if violations:
        detail = ", ".join(
            f"{item['panel']} / {item['section']} "
            f"({item['controls']}>{DENSE_BASIC_SECTION_CONTROLS})"
            for item in violations)
        raise RuntimeError("Basic section budget exceeded: " + detail)
    return report["totals"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--format", choices=("markdown", "json", "both"),
                        default="both")
    parser.add_argument("--check", action="store_true",
                        help="enforce structural thresholds and exit nonzero")
    parser.add_argument("--budget", action="store_true",
                        help="enforce the explicit Basic section widget budget")
    parser.add_argument("--min-panels", type=int, default=20)
    parser.add_argument("--min-sections", type=int, default=30)
    parser.add_argument("--min-controls", type=int, default=250)
    args = parser.parse_args()
    try:
        if args.source is None:
            source = default_source_text()
            source_path = DEFAULT_SOURCE
        else:
            source = args.source.read_text(encoding="utf-8")
            source_path = args.source
        report = analyze_source(source, source_path)
        totals = report["totals"]
        if args.check:
            totals = check_report(report, args.min_panels,
                                  args.min_sections, args.min_controls)
        if args.budget:
            totals = check_budget(report)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        json_path = args.out_dir / "hierarchy.json"
        md_path = args.out_dir / "hierarchy.md"
        if args.format in ("json", "both"):
            json_path.write_text(render_json(report), encoding="utf-8")
        if args.format in ("markdown", "both"):
            md_path.write_text(render_markdown(report), encoding="utf-8")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"GFX_LAYOUT_ANALYZER: FAIL — {error}", file=sys.stderr)
        return 1
    print(f"GFX_LAYOUT_ANALYZER: {totals['panels']} panels, "
          f"{totals['sections']} sections, {totals['controls']} controls, "
          f"depth {totals['max_depth']}, "
          f"basic/advanced/expert {totals['tiers'].get('BASIC', 0)}/"
          f"{totals['tiers'].get('ADVANCED', 0)}/"
          f"{totals['tiers'].get('EXPERT', 0)}, "
          f"duplicates {totals['duplicate_labels']}, "
          f"ambiguous panels {totals['ambiguous_labels']}, "
          f"ambiguous controls {totals['ambiguous_controls']}, "
          f"long {totals['long_labels']}, empty {totals['empty_sections']}, "
          f"dense sections {totals['dense_sections']}, "
          f"basic budget {totals['basic_budget_violations']}, "
          f"dense panels {totals['dense_panels']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
