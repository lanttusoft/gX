#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: sky editor gate — the panel opens through both entry paths
#   (GX_TOOLS_OPEN + the CLI flag), the opener routes to the sky scene, the
#   panel traces its draw, and the unknown-value hint stays honest. The
#   preset round trip + the shipped sample load in --test-only (sky tests).
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import audit_common as audit


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build" / "gX_build"
DISPLAY = os.environ.get("DISPLAY", ":1")
TIMEOUT = 240


def clean_env(**extra):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GX_")}
    environment["DISPLAY"] = DISPLAY
    environment["GX_NO_SETTINGS_SAVE"] = "1"
    #ai: audit windows stay unmapped and skip the unit suite; the editor
    #   surface is what this gate measures.
    environment["GX_AUDIT_WINDOW"] = "hidden"
    environment["GX_SKIP_TESTS"] = "1"
    environment["GX_FRAMES"] = "48"
    environment.update(extra)
    return environment


def run(args, env):
    return subprocess.run([str(BIN), *args], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=TIMEOUT)

TRACE_FORM = re.compile(
    r"UI_FORM: id=(\S+) label=([-\d.]+) control=([-\d.]+) "
    r"window=([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+)")
TRACE_SECTION = re.compile(
    r'UI_SECTION: id=(\S+) label="([^"]*)" tier=(\d+) open=(\d+)')
TRACE_ROW = re.compile(
    r'UI_ROW: section=(\S+) id=(\S+) kind=(\S+) label="([^"]*)" '
    r'value="([^"]*)" changed=(\d+) reset=(\d+) hovered=(\d+) '
    r'active=(\d+) range=([^ ]+) default=([^ ]+) scale=(\S+) flags=(\d+) '
    r'rect=([-0-9.]+),([-0-9.]+),([-0-9.]+),([-0-9.]+)')
TRACE_BUTTON_ROW = re.compile(
    r'UI_BUTTON_ROW: section=(\S+) id=(\S+) actions=(\S+)')
TRACE_ACTION_ROW = re.compile(
    r'UI_ACTION_ROW: section=(\S+) id=(\S+) count=(\d+) actions=(\S+)')
TRACE_TREE = re.compile(
    r'UI_TREE: forms=(\d+) sections=(\d+) rows=(\d+) actions=(\d+)')

EXPECTED_ROWS = {
    "sky.look": ("density", "hue", "horizon_glow", "contrast", "altitude",
                 "turbidity", "sun_disk_size", "sun_intensity"),
    "sky.stars": ("star_density", "star_brightness", "twinkle_speed",
                  "moon_size", "moon_brightness", "show_helpers"),
}


def parse_trace(log):
    form = None
    sections = {}
    rows = {}
    button_rows = {}
    action_rows = {}
    tree = None
    for line in log.splitlines():
        match = TRACE_FORM.search(line)
        if match:
            form = tuple(float(match.group(i)) for i in range(4, 8))
            continue
        match = TRACE_SECTION.search(line)
        if match:
            sections[match.group(1)] = match
            continue
        match = TRACE_ROW.search(line)
        if match:
            rows[(match.group(1), match.group(2))] = match
            continue
        match = TRACE_BUTTON_ROW.search(line)
        if match:
            button_rows[(match.group(1), match.group(2))] = match
            continue
        match = TRACE_ACTION_ROW.search(line)
        if match:
            action_rows[match.group(2)] = match
            continue
        match = TRACE_TREE.search(line)
        if match:
            tree = tuple(int(match.group(i)) for i in range(1, 5))
    return form, sections, rows, button_rows, action_rows, tree


def check_trace(log, scale, width, height, extra_rows=(),
                extra_sections=(), tuning_rows=(), action_row=False):
    form, sections, rows, button_rows, action_rows, tree = parse_trace(log)
    if form is None:
        raise RuntimeError(f"scale {scale}: UI_FORM missing")
    x0, y0, x1, y1 = form
    if not (x1 > x0 and y1 > y0):
        raise RuntimeError(f"scale {scale}: invalid form window {form}")
    if x0 < 0 or y0 < 0 or x1 > width or y1 > height:
        raise RuntimeError(
            f"scale {scale}: form window {form} outside {width}x{height}")
    expected_sections = set(EXPECTED_ROWS) | set(extra_sections)
    if set(sections) != expected_sections:
        raise RuntimeError(
            f"scale {scale}: sections {sorted(sections)} != "
            f"{sorted(expected_sections)}")
    for section in expected_sections:
        if sections[section].group(4) != "1":
            raise RuntimeError(f"scale {scale}: section {section} closed")
    expected_keys = {(section, row) for section, ids in EXPECTED_ROWS.items()
                     for row in ids}
    expected_keys |= set(extra_rows)
    if set(rows) != expected_keys:
        raise RuntimeError(
            f"scale {scale}: rows {sorted(rows)} != {sorted(expected_keys)}")
    for (section, row), match in rows.items():
        kind = match.group(3)
        label = match.group(4)
        value_text = match.group(5)
        changed = int(match.group(6))
        reset = int(match.group(7))
        rx0, ry0, rx1, ry1 = (float(match.group(i))
                              for i in range(14, 18))
        want_kind = ("direction" if row == "direction_demo"
                     else "bool" if row == "show_helpers"
                     else "int" if row == "int_demo"
                     else "enum" if row == "enum_demo" else "float")
        if kind != want_kind:
            raise RuntimeError(
                f"scale {scale}: {section}/{row} kind {kind} != {want_kind}")
        if not label:
            raise RuntimeError(f"scale {scale}: {section}/{row} empty label")
        if want_kind == "direction":
            if "h=" not in value_text or "x=" not in value_text:
                raise RuntimeError(
                    f"scale {scale}: {section}/{row} direction value "
                    f"missing representations")
        elif want_kind == "enum":
            if not value_text or value_text == "?":
                raise RuntimeError(
                    f"scale {scale}: {section}/{row} enum value missing")
        elif want_kind == "int":
            try:
                int(value_text)
            except ValueError as error:
                raise RuntimeError(
                    f"scale {scale}: {section}/{row} int value parse") from error
        else:
            try:
                value = float(value_text)
            except ValueError as error:
                raise RuntimeError(
                    f"scale {scale}: {section}/{row} value parse") from error
            if not math.isfinite(value):
                raise RuntimeError(
                    f"scale {scale}: {section}/{row} non-finite")
        if changed or reset:
            raise RuntimeError(
                f"scale {scale}: {section}/{row} changed={changed} "
                f"reset={reset} in a static run")
        if not (rx1 > rx0 and ry1 > ry0):
            raise RuntimeError(
                f"scale {scale}: {section}/{row} invalid rect")
        #ai: the panel is scrollable; require the row width and top edge to
        #    fit the window, while allowing the content to extend below it.
        if rx0 < x0 - 1.0 or rx1 > x1 + 1.0 or ry0 < y0 - 1.0:
            raise RuntimeError(
                f"scale {scale}: {section}/{row} rect outside form "
                f"window {form}")
    for section, row in tuning_rows:
        match = button_rows.get((section, row))
        if match is None:
            raise RuntimeError(f"scale {scale}: tuning row {section}/{row} missing")
        actions = match.group(3)
        for action in ("C", "inv", "x10"):
            if action not in actions.split(","):
                raise RuntimeError(
                    f"scale {scale}: tuning row {section}/{row} "
                    f"missing action {action}")
    if not tuning_rows and button_rows:
        raise RuntimeError(
            f"scale {scale}: unexpected tuning rows {sorted(button_rows)}")
    want_tree = (1, 2 + len(extra_sections),
                 len(rows), 1 if action_row else 0)
    if tree != want_tree:
        raise RuntimeError(
            f"scale {scale}: tree {tree} != {want_tree}")
    if action_row:
        match = action_rows.get("sky.actions")
        if match is None:
            raise RuntimeError(f"scale {scale}: action row sky.actions missing")
        if match.group(3) != "2":
            raise RuntimeError(
                f"scale {scale}: action row count {match.group(3)} != 2")
        for action in ("reset_density", "spherical"):
            if action not in match.group(4).split(","):
                raise RuntimeError(
                    f"scale {scale}: action row missing {action}")
    elif action_rows:
        raise RuntimeError(
            f"scale {scale}: unexpected action rows {sorted(action_rows)}")
    return len(rows)


def main():
    failures = []

    #opencode: GX_TOOLS_OPEN path — the same runtime opener the EXTRAS card
    #   calls (the opener routes to the sky scene itself).
    result = run(["--screenWidth", "1024", "--screenHeight", "768"],
                 clean_env(GX_TOOLS_OPEN="sky"))
    log = audit.strip_ansi(result.stdout + result.stderr)
    if result.returncode != 0 or "Tools: sky editor opened at runtime" not in log:
        failures.append(f"GX_TOOLS_OPEN path failed (exit {result.returncode})")
    if "RENDERER_SKY" not in log:
        failures.append("GX_TOOLS_OPEN path did not route to the sky scene")
    if "SKY_EDITOR_UI: panel=1" not in log:
        failures.append("GX_TOOLS_OPEN path did not draw the panel")

    #opencode: CLI flag path (--sky-editor), same routing.
    result = run(["--sky-editor", "--screenWidth", "1024", "--screenHeight", "768"],
                 clean_env())
    log = audit.strip_ansi(result.stdout + result.stderr)
    if result.returncode != 0 or "Tools: sky editor opened at runtime" not in log:
        failures.append(f"--sky-editor path failed (exit {result.returncode})")

    #opencode: the unknown-value hint names the accepted set.
    result = run([], clean_env(GX_TOOLS_OPEN="sky_typo"))
    log = audit.strip_ansi(result.stdout + result.stderr)
    if "expects editor|theme|themlab|materials|shaderlab|gfx|script|wavetable|textwriter|physics|rail|background|sky" not in log:
        failures.append("unknown GX_TOOLS_OPEN value missing the hint")

    trace_rows = 0
    for scale, width, height in ((1.0, 1024, 768), (1.75, 1600, 900)):
        result = run(["--screenWidth", str(width), "--screenHeight", str(height)],
                     clean_env(GX_TOOLS_OPEN="sky", GX_T_UI_TRACE="1",
                               GX_UI_SCALE=f"{scale:.2f}"))
        log = audit.strip_ansi(result.stdout + result.stderr)
        if result.returncode != 0:
            failures.append(f"UI trace scale {scale}: exit {result.returncode}")
            continue
        try:
            trace_rows = check_trace(log, scale, width, height)
        except (RuntimeError, ValueError) as error:
            failures.append(str(error))

    result = run(["--screenWidth", "1024", "--screenHeight", "768"],
                 clean_env(GX_TOOLS_OPEN="sky", GX_T_UI_TRACE="1",
                           GX_UI_SCALE="1.00", GX_T_UI_TUNING="1",
                           GX_T_UI_DIRECTION_DEMO="1",
                           GX_T_UI_LEAVES_DEMO="1",
                           GX_T_UI_ACTION_ROW="1"))
    log = audit.strip_ansi(result.stdout + result.stderr)
    if result.returncode != 0:
        failures.append(f"UI demo: exit {result.returncode}")
    else:
        try:
            trace_rows = check_trace(log, 1.0, 1024, 768,
                extra_rows=(("sky.direction", "direction_demo"),
                            ("sky.leaves", "int_demo"),
                            ("sky.leaves", "enum_demo")),
                extra_sections=("sky.direction", "sky.leaves"),
                tuning_rows=(("sky.look", "density"),),
                action_row=True)
        except (RuntimeError, ValueError) as error:
            failures.append(str(error))

    if failures:
        for failure in failures:
            print(f"SKY_EDITOR_CHECK: FAIL — {failure}")
        return 1
    print("SKY_EDITOR_CHECK: PASS (runtime + CLI open with routing, panel "
          f"trace, hint, ui_rows={trace_rows} at 100/175%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
