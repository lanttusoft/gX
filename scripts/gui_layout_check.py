#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I295 — validate template identity/rows/malformed trace records and
#   keep tool-scale and native-resolution requests explicit.
#opencode: GUI layout pass — every template's native text must fit its box.
#   The GX_GUI_TRACE element map carries the draw-truth verdict (wraps,
#   truncated, overflow, shrink scale) computed by the engine's prepared text
#   path, so this gate fails on labels that clip, ellipsize, or spill unless
#   the finding is explicitly allowlisted as an intentional oversized demo.
#   Trace validity is part of the verdict: a missing/mismatched force record,
#   damaged element/canvas-build record, wrong template, or missing required
#   rows cannot turn into a green row. Explicit blank template fixtures are
#   exempted from the minimum-row rule.
#
# Usage:
#   DISPLAY=:1 python3 scripts/gui_layout_check.py
#   DISPLAY=:1 python3 scripts/gui_layout_check.py --quick
#   DISPLAY=:1 python3 scripts/gui_layout_check.py --only SETTINGS GUITESTER
#   DISPLAY=:1 python3 scripts/gui_layout_check.py --quick --native-scale 1.25

import argparse
import os
import re
import sys

import audit_common as audit


ENUM = audit.ROOT / "src" / "gui" / "enum.h"
DEFAULT_OUT = "/tmp/opencode/gui_layout"
QUICK_TEMPLATES = {"ESCAPEMENU", "GUITESTER", "SETTINGS"}
BASE_WIDTH = 1024
BASE_HEIGHT = 768
#ai: SCENE intentionally builds an empty canvas 2 fixture; other templates
#   must expose at least one parsed row on the forced canvas.
EXPECTED_BLANK = {"SCENE"}
MIN_TEMPLATE_ROWS = 1
ELEMENT_RE = re.compile(
    r'GUITRACE: element canvas=(\d+) element=(-?\d+) name="([^"]*)" text="([^"]*)" '
    r'rect=(-?[\d.]+),(-?[\d.]+),(-?[\d.]+),(-?[\d.]+) visible=(\d+) disabled=(\d+) '
    r'clickable=(\d+) focusable=(\d+) textfit=(-?[\d.]+),(-?[\d.]+) wraps=(\d+) '
    r'truncated=(\d+) overflow=(\d+) shrink=([\d.]+)')
STRICT_ELEMENT_RE = re.compile(
    ELEMENT_RE.pattern + r' desc="[^"]*"$')
FORCE_RE = re.compile(
    r"GUI audit: forcing template '([^']+)' \(id (\d+)\) onto canvas 2\b")
ANY_BUILD_RE = re.compile(
    r'GUITRACE: canvas-build index=(\d+) template=(\d+) name="([^"]*)" '
    r'elements=(\d+)\b')
BUILD_RE = re.compile(
    r'GUITRACE: canvas-build index=2 template=(\d+) name="([^"]*)" '
    r'elements=(\d+)\b')
#opencode: intentional deviations — a finding here is a documented design
#   choice, not a defect. Keep the rationale on every entry.
INTENTIONAL = {
    ("GUITESTER", "Bitmap 96px"):
        "3x font-scale demo: the label intentionally exceeds its demo panel",
    ("GUITESTER", "SDF 96px"):
        "3x font-scale demo: the label intentionally exceeds its demo panel",
}
#ai: canvas 6 is the debug HUD overlay, not a template; its 1px debug rows are
#   not front-end text-fit findings.
IGNORED_CANVASES = {6}


def template_names():
    source = ENUM.read_text(encoding="utf-8")
    match = re.search(r"#define gX_GUI_TEMPLATE \\\n(.*?)\n\n", source, re.S)
    if not match:
        raise RuntimeError("could not find gX_GUI_TEMPLATE registry")
    return re.findall(r"X\(([A-Z0-9_]+)\)", match.group(1))


def template_ids():
    return {name: index + 1 for index, name in enumerate(template_names())}


def parse_names(value, known, parser, option):
    names = {item.strip().upper() for item in value.split(",") if item.strip()}
    unknown = sorted(names - known)
    if unknown:
        parser.error(f"{option}: unknown template(s): {', '.join(unknown)}")
    return names


def run_template(name, timeout, scale=1.0, native_scale=1.0):
    width = max(1, int(round(BASE_WIDTH * native_scale)))
    height = max(1, int(round(BASE_HEIGHT * native_scale)))
    environment = audit.scene_env({
        "GX_SKIP_TESTS": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_GUI_TRACE": "1",
        "GX_GUI_TEMPLATE_FORCE": name,
        "GX_UI_SCALE": f"{scale:.2f}",
    }, clean=True)
    result = audit.run_scene("--title", environment, width=width, height=height,
                             fps=None, frames=60, timeout=timeout, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"{name} run exited {result.returncode}")
    return audit.strip_ansi(result.stdout or "")


def trace_issues(log, template, ids=None):
    """Reject missing, malformed, or wrong-template trace evidence."""
    issues = []
    ids = ids if ids is not None else template_ids()
    expected_id = ids.get(template)
    if expected_id is None:
        return [f"unknown template '{template}' in registry"]
    forces = FORCE_RE.findall(log)
    if not forces:
        issues.append(f"missing force record for template '{template}' (id {expected_id})")
    else:
        for forced_name, forced_id in forces:
            if forced_name != template:
                issues.append(
                    f"wrong forced template '{forced_name}' != '{template}'")
            if int(forced_id) != expected_id:
                issues.append(
                    f"forced id {forced_id} != expected {expected_id} for '{template}'")
    builds = BUILD_RE.findall(log)
    if not builds:
        issues.append("missing canvas 2 canvas-build record")
    else:
        for build_id, build_name, _elements in builds:
            if int(build_id) != expected_id:
                issues.append(
                    f"canvas-build template {build_id} != expected {expected_id} "
                    f"('{build_name}')")
    for line in log.splitlines():
        if "GUITRACE: canvas-build " in line and not ANY_BUILD_RE.search(line):
            issues.append(f"malformed canvas-build record: {line.strip()[:96]}")
        if "GUI audit: forcing template " in line and not FORCE_RE.search(line):
            issues.append(f"malformed force record: {line.strip()[:96]}")
    element_rows = 0
    template_rows = 0
    for line in log.splitlines():
        if "GUITRACE: element " not in line:
            continue
        match = STRICT_ELEMENT_RE.search(line)
        if not match:
            issues.append(f"malformed element record: {line.strip()[:96]}")
            continue
        element_rows += 1
        if int(match.group(1)) == 2:
            template_rows += 1
    if element_rows == 0:
        issues.append("no GUITRACE element rows")
    if template not in EXPECTED_BLANK and template_rows < MIN_TEMPLATE_ROWS:
        issues.append(
            f"canvas 2 has {template_rows} '{template}' row(s); "
            f"minimum {MIN_TEMPLATE_ROWS}")
    return issues


def _issue_record(message):
    return {
        "canvas": -1,
        "element": -1,
        "text": message,
        "rect": (0.0, 0.0, 0.0, 0.0),
        "measure": (0.0, 0.0),
        "truncated": False,
        "overflow": False,
        "shrink": 1.0,
        "error": message,
    }


def findings(log, template):
    """text-fit problems and trace evidence issues, deduped by text row."""
    problems = [_issue_record(issue) for issue in trace_issues(log, template)]
    allowed = []
    shrunk = 0
    seen = set()
    for line in log.splitlines():
        if "GUITRACE: element " not in line:
            continue
        match = STRICT_ELEMENT_RE.search(line)
        if not match:
            continue
        if int(match.group(1)) in IGNORED_CANVASES:
            continue
        if not match.group(4):
            continue
        truncated = match.group(16) == "1"
        overflow = match.group(17) == "1"
        if float(match.group(18)) < 1.0:
            shrunk += 1
        if not (truncated or overflow):
            continue
        key = (match.group(1), match.group(2), match.group(4))
        if key in seen:
            continue
        seen.add(key)
        record = {
            "canvas": int(match.group(1)),
            "element": int(match.group(2)),
            "text": match.group(4),
            "rect": (float(match.group(5)), float(match.group(6)),
                     float(match.group(7)), float(match.group(8))),
            "measure": (float(match.group(13)), float(match.group(14))),
            "truncated": truncated,
            "overflow": overflow,
            "shrink": float(match.group(18)),
        }
        if (template, record["text"]) in INTENTIONAL:
            allowed.append(record)
        else:
            problems.append(record)
    return problems, allowed, shrunk


def main():
    parser = argparse.ArgumentParser(
        description="Fail when a template's native text does not fit its element box.")
    parser.add_argument("--output", default=DEFAULT_OUT,
                        help=f"report directory (default: {DEFAULT_OUT})")
    parser.add_argument("--quick", action="store_true",
                        help="run the EscapeMenu/GuiTester/Settings smoke set")
    parser.add_argument("--only", metavar="NAMES",
                        help="comma-separated template names")
    parser.add_argument("--skip", metavar="NAMES",
                        help="comma-separated template names to omit")
    parser.add_argument("--timeout", type=int, default=90,
                        help="seconds allowed for each run")
    parser.add_argument("--scale", type=float, default=1.0,
                        help="tool UI (ImGui) scale passed as GX_UI_SCALE; "
                             "native text is unaffected (default 1.0)")
    parser.add_argument("--native-scale", type=float, default=1.0,
                        help="native resolution multiplier over 1024x768 "
                             "(drives native text scale; default 1.0)")
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error("--timeout must be positive")
    if not 0.75 <= args.scale <= 2.0:
        parser.error("--scale must be between 0.75 and 2.0")
    if not 0.5 <= args.native_scale <= 2.0:
        parser.error("--native-scale must be between 0.5 and 2.0")
    if not audit.BIN.is_file():
        print(f"GUI-LAYOUT: FAIL — missing binary: {audit.BIN}", file=sys.stderr)
        return 1

    try:
        templates = template_names()
    except (OSError, RuntimeError) as exc:
        print(f"GUI-LAYOUT: FAIL — {exc}", file=sys.stderr)
        return 1
    known = set(templates)
    only = parse_names(args.only, known, parser, "--only") if args.only else known
    skip = parse_names(args.skip, known, parser, "--skip") if args.skip else set()
    selected = only & known
    if args.quick:
        selected &= QUICK_TEMPLATES
    selected -= skip
    if not selected:
        parser.error("template selection is empty")

    width = max(1, int(round(BASE_WIDTH * args.native_scale)))
    height = max(1, int(round(BASE_HEIGHT * args.native_scale)))
    out_dir = os.path.abspath(args.output)
    os.makedirs(out_dir, exist_ok=True)
    rows = []
    failures = 0
    total_problems = 0
    total_allowed = 0
    try:
        for name in templates:
            if name not in selected:
                continue
            log = run_template(name, args.timeout, args.scale,
                               args.native_scale)
            problems, allowed, shrunk = findings(log, name)
            total_problems += len(problems)
            total_allowed += len(allowed)
            status = "PASS" if not problems else "FAIL"
            if problems:
                failures += 1
            print(f"{name:<20} {status}  text-fit problems={len(problems)} "
                  f"intentional={len(allowed)} shrink-guarded={shrunk}",
                  flush=True)
            for record in problems:
                if record.get("error"):
                    print(f"    trace error: {record['error']}", flush=True)
                    continue
                print(f"    canvas={record['canvas']} text=\"{record['text'][:44]}\" "
                      f"rect=({record['rect'][0]:.0f},{record['rect'][1]:.0f},"
                      f"{record['rect'][2]:.0f},{record['rect'][3]:.0f}) "
                      f"measure=({record['measure'][0]:.0f},{record['measure'][1]:.0f}) "
                      f"truncated={int(record['truncated'])} "
                      f"overflow={int(record['overflow'])}",
                      flush=True)
            rows.append((name, status, problems, allowed, shrunk))
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"GUI-LAYOUT: FAIL — {exc}", file=sys.stderr)
        return 1

    report = os.path.join(out_dir, "gui_layout.md")
    with open(report, "w", encoding="utf-8") as handle:
        handle.write("# gX GUI Layout Pass\n\n")
        handle.write(f"Tool UI (ImGui) scale: {args.scale:.2f}x only\n\n")
        handle.write(f"Native resolution: {width}x{height} "
                     f"({args.native_scale:.2f}x of 1024x768)\n\n")
        handle.write("Text-fit verdict per template (engine draw-truth bounds).\n\n")
        handle.write("| Template | Result | Problems | Intentional | Shrink-guarded |\n")
        handle.write("|---|---|---:|---:|---:|\n")
        for name, status, problems, allowed, shrunk in rows:
            handle.write(f"| {name} | {status} | {len(problems)} | "
                         f"{len(allowed)} | {shrunk} |\n")
        handle.write("\n")
        for name, status, problems, allowed, shrunk in rows:
            for record in problems:
                if record.get("error"):
                    handle.write(f"- {name}: trace error: {record['error']}\n")
                    continue
                handle.write(f"- {name}: \"{record['text']}\" at "
                             f"({record['rect'][0]:.0f},{record['rect'][1]:.0f},"
                             f"{record['rect'][2]:.0f},{record['rect'][3]:.0f}) "
                             f"measures ({record['measure'][0]:.0f},"
                             f"{record['measure'][1]:.0f})\n")
        handle.write(f"\n{len(rows) - failures}/{len(rows)} rows passed.\n")
    print(f"\nGUI-LAYOUT: {'PASS' if not failures else 'FAIL'} "
          f"native {width}x{height} ({args.native_scale:.2f}x), "
          f"tool UI scale {args.scale:.2f}x ({len(rows) - failures}/{len(rows)} "
          f"rows; {total_problems} problems, {total_allowed} intentional; "
          f"report: {report})")
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"GUI-LAYOUT: FAIL — {exc}", file=sys.stderr)
        sys.exit(1)
