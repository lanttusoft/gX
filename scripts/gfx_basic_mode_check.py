#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GFX editor Basic-mode gate. Pins the visible basic labs/sections, rejects
#   advanced/expert leakage, checks the basic layout at 100/175% and combines
#   the static hierarchy inventory. No default UI level change.
"""Check the GFX editor Basic surface and layout at 100/175% scale."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import audit_common as audit
import gfx_layout_analyzer as hierarchy


ROOT = audit.ROOT
BIN = audit.BIN
OUT = Path("/tmp/opencode/gfx_basic_mode")
WIDTH = 1024
HEIGHT = 768
FRAME = 80
LAB_RE = re.compile(
    r"GFX_UI_LAB: level=(\w+) name=(\S+) min=(\w+) visible=(\d)")
SECTION_RE = re.compile(
    r"GFX_UI_SECTION: level=(\w+) name=(\S+) min=(\w+) visible=(\d)")
LAYOUT_RE = re.compile(
    r"GFX_LAYOUT: window=(\d+)x(\d+) scene=(\d+) inspector=(\d+) "
    r"stage=(\d+) viewport=(\d+) pick=(\d+) buttons=(\d+) preset=(\d+) "
    r"presetW=(\d+)/(\d+) labs=(\d+) rows=(\d+) footer=(\d+) (\d+)x(\d+)")
ESSENTIAL_LABS = ("Models", "Sky", "World", "FX", "Lights", "Render")
HIDDEN_LABS = ("Water", "Particles", "Refl", "Ray", "Debug")
ESSENTIAL_SECTIONS = ("bloom", "look", "ssao", "quality", "reflection_basic")


def run(tag, scale, binary, extra=None, force_level="basic"):
    environment = dict(os.environ)
    environment.update({
        "DISPLAY": os.environ.get("DISPLAY", ":1"),
        "GX_AUDIT_WINDOW": "hidden",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_SKIP_TESTS": "1",
        "GX_DOCK_DISABLE": "1",
        "GX_FRAMES": str(FRAME),
        "GX_UI_SCALE": scale,
        "GX_GFX_PANEL_LABS": "0x3f",
        "GX_UI_TRACE": "1",
        "GX_GFX_LAYOUT_TRACE": "1",
    })
    if force_level:
        environment["GX_UI_LEVEL"] = force_level
    else:
        environment.pop("GX_UI_LEVEL", None)
    if extra:
        environment.update(extra)
    result = subprocess.run(
        [str(binary), "--gfx", "--gfx-editor",
         "--screenWidth", str(WIDTH), "--screenHeight", str(HEIGHT)],
        cwd=str(ROOT), env=environment, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    log = audit.strip_ansi(result.stdout or "")
    (OUT / f"{tag}.log").parent.mkdir(parents=True, exist_ok=True)
    (OUT / f"{tag}.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: editor exited {result.returncode}: "
                           f"{log[-500:]}")
    if "GL_INVALID_OPERATION" in log or "0x502" in log:
        raise RuntimeError(f"{tag}: GL error in the basic editor surface")
    return log


def parse(log):
    labs = [{
        "level": match.group(1),
        "name": match.group(2),
        "min": match.group(3),
        "visible": match.group(4) == "1",
    } for match in LAB_RE.finditer(log)]
    sections = [{
        "level": match.group(1),
        "name": match.group(2),
        "min": match.group(3),
        "visible": match.group(4) == "1",
    } for match in SECTION_RE.finditer(log)]
    layout_rows = LAYOUT_RE.findall(log)
    layout = None
    if layout_rows:
        values = [int(value) for value in layout_rows[-1]]
        keys = ("windowW", "windowH", "scene", "inspector", "stage",
                "viewport", "pick", "buttons", "preset", "presetTextW",
                "presetFieldW", "labs", "rows", "footer", "footerW",
                "footerH")
        layout = dict(zip(keys, values))
    return {"labs": labs, "sections": sections, "layout": layout}


def validate_surface(parsed):
    if not parsed["labs"]:
        raise RuntimeError("no lab visibility traces")
    if not parsed["sections"]:
        raise RuntimeError("no section visibility traces")
    visible_advanced = [
        item for item in parsed["labs"] + parsed["sections"]
        if item["visible"] and item["min"] != "Basic"
    ]
    if visible_advanced:
        names = ", ".join(f"{item['name']}({item['min']})"
                          for item in visible_advanced)
        raise RuntimeError(f"advanced/expert surface visible in Basic: {names}")
    visible_labs = {item["name"] for item in parsed["labs"] if item["visible"]}
    hidden_labs = {item["name"] for item in parsed["labs"] if not item["visible"]}
    for name in ESSENTIAL_LABS:
        if name not in visible_labs:
            raise RuntimeError(f"essential basic lab missing: {name}")
    for name in HIDDEN_LABS:
        if name in visible_labs:
            raise RuntimeError(f"advanced lab visible in Basic: {name}")
    visible_sections = {item["name"] for item in parsed["sections"]
                        if item["visible"]}
    for name in ESSENTIAL_SECTIONS:
        if name not in visible_sections:
            raise RuntimeError(f"essential basic section missing: {name}")
    return {
        "visible_labs": sorted(visible_labs),
        "hidden_labs": sorted(hidden_labs),
        "visible_sections": sorted(visible_sections),
    }


def validate_reflection(parsed, log):
    #ai: Basic keeps the four-mode selector and hides the eight-mode matrix.
    basic = [item for item in parsed["sections"]
             if item["name"] == "reflection_basic"]
    advanced = [item for item in parsed["sections"]
                if item["name"] == "reflection_advanced"]
    if not basic or not basic[-1]["visible"]:
        raise RuntimeError("Basic reflection section is not visible")
    if advanced and advanced[-1]["visible"]:
        raise RuntimeError("Advanced reflection section is visible in Basic")
    if "GFX_REFLECT_BASIC_MODE:" not in log:
        raise RuntimeError("Basic reflection selector was not drawn")
    if "GFX_REFLECT_MODE:" in log:
        raise RuntimeError("Advanced reflection matrix was drawn in Basic")


def validate_layout(parsed, label):
    layout = parsed["layout"]
    if not layout:
        raise RuntimeError(f"{label}: GFX_LAYOUT trace missing")
    if layout["windowW"] != WIDTH or layout["windowH"] != HEIGHT:
        raise RuntimeError(f"{label}: window size mismatch")
    if layout["labs"] != 1 or layout["rows"] < 1:
        raise RuntimeError(f"{label}: basic lab strip does not fit")
    if layout["pick"] != 1 or layout["buttons"] != 1 or layout["preset"] != 1:
        raise RuntimeError(f"{label}: basic scene/preset row clips")
    if layout["stage"] < 150:
        raise RuntimeError(f"{label}: stage only {layout['stage']}px")
    if layout["presetTextW"] > layout["presetFieldW"]:
        raise RuntimeError(f"{label}: preset path exceeds its field")
    return layout


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    report = {}
    for tag, scale in (("basic-100", "1.00"), ("basic-175", "1.75")):
        parsed = parse(run(tag, scale, binary))
        surface = validate_surface(parsed)
        layout = validate_layout(parsed, tag)
        report[tag] = {"surface": surface, "layout": layout}
    reflection_log = run("basic-reflection", "1.00", binary, {
        "GX_GFX_REFLECT_FOCUS": "1",
        "GX_GFX_REFLECT_TRACE": "1",
    })
    parsed = parse(reflection_log)
    validate_surface(parsed)
    validate_reflection(parsed, reflection_log)
    report["basic-reflection"] = {"selector": "basic"}
    #ai: out-of-box — no GX_UI_LEVEL override and no persisted settings file
    #   must resolve to Basic, not the headless Advanced audit default.
    with audit.engine_default_settings():
        default_log = run("basic-default", "1.00", binary, force_level=None)
    parsed = parse(default_log)
    validate_surface(parsed)
    levels = {item["level"] for item in parsed["labs"] + parsed["sections"]}
    if levels != {"Basic"}:
        raise RuntimeError(
            f"out-of-box UI level is {sorted(levels)}, expected Basic")
    report["basic-default"] = {"level": "Basic"}
    source = hierarchy.DEFAULT_SOURCE.read_text(encoding="utf-8")
    static = hierarchy.analyze_source(source, hierarchy.DEFAULT_SOURCE)
    totals = hierarchy.check_report(static)
    if totals["tiers"].get("BASIC", 0) < 20:
        raise RuntimeError(f"only {totals['tiers'].get('BASIC', 0)} "
                           "explicit basic controls")
    if totals["tiers"].get("ADVANCED", 0) <= 0:
        raise RuntimeError("no advanced controls in the inventory")
    report["static"] = totals
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("GFX_BASIC_MODE_CHECK: PASS "
          f"labs={','.join(report['basic-100']['surface']['visible_labs'])}; "
          f"basic-controls={totals['tiers'].get('BASIC', 0)}; "
          f"reflection=basic; default=Basic; "
          f"layout 100% stage={report['basic-100']['layout']['stage']} "
          f"175% stage={report['basic-175']['layout']['stage']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"GFX_BASIC_MODE_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        #ai: the Basic surface is the out-of-box contract; never inherit the
        #   user's persisted uiLevel/domain overrides into this gate.
        with audit.engine_default_settings():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"GFX_BASIC_MODE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
