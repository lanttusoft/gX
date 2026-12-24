#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GUI text-metric gate — runs the layout-dump v2 path across native
#   screen resolutions and fails when a draw-truth textRect is missing, empty
#   or escapes the selection/highlight rect, or when native text metrics do
#   not measurably change across the claimed native sweep. Display-backed
#   scene runs; no AI probe. Tool UI (ImGui) scale is not a native text input.
"""Check native text geometry against element highlights at several resolutions.

The engine's layout dump carries `textRect` (the draw-truth glyph box after
offset/centering/wrap) and `selectionRect` (the rect an editor overlay
highlights). The gate treats a textRect outside its selectionRect as a
text/highlight alignment failure. `textMetrics` remains in canvas-buffer
units; the rects are screen-space. Native text scales with screen width and
`gX_scale_mult`, so the sweep varies actual native resolution (not
GX_UI_SCALE, which only scales the ImGui tool UI) and requires measured
metrics to change across the sweep.
"""

import argparse
import math
import re
import sys
import tempfile

import layout_report


DEFAULT_SIZES = ("640x480", "768x576", "896x672", "1024x768")
DEFAULT_SCENES = ("themlab",)
DEFAULT_FRAME = 8
DEFAULT_TOOL_SCALE = 1.0
SIZE_RE = re.compile(r"^(\d+)[xX](\d+)$")


def parse_sizes(value):
    sizes = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        match = SIZE_RE.match(part)
        if not match:
            raise ValueError(f"invalid native size '{part}' (use WxH)")
        width, height = int(match.group(1)), int(match.group(2))
        if width < 1 or height < 1:
            raise ValueError(f"invalid native size '{part}'")
        if (width, height) not in sizes:
            sizes.append((width, height))
    if not sizes:
        raise ValueError("--sizes selected no native sizes")
    return sizes


def _positive_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)) and float(value) > 0.0)


def metric_signature(scene):
    """Measured native text metrics keyed by canvas/element identity."""
    rows = []
    for element in scene.get("text_elements", []):
        metrics = element.get("text_metrics")
        if not isinstance(metrics, dict):
            return None
        measure_w = metrics.get("measureW")
        measure_h = metrics.get("measureH")
        if not (_positive_number(measure_w)
                and _positive_number(measure_h)):
            return None
        rows.append((
            str(element.get("canvas")),
            str(element.get("element")),
            int(element.get("index", -1)),
            round(float(measure_w), 4),
            round(float(measure_h), 4),
        ))
    rows.sort()
    return tuple(rows) if rows else None


def scene_findings(scene):
    issues = []
    if scene.get("schema") != 2:
        issues.append("dump schema is not 2")
    if scene.get("text_count", 0) < 1:
        issues.append("no text elements were dumped")
    for element in scene.get("text_elements", []):
        label = f"{scene['scene']}:{element['element']}"
        text_rect = element.get("text_rect")
        selection_rect = element.get("selection_rect")
        if text_rect is None:
            issues.append(f"{label}: missing textRect")
        elif text_rect[2] <= 0.0 or text_rect[3] <= 0.0:
            issues.append(f"{label}: empty textRect {text_rect}")
        if selection_rect is None:
            issues.append(f"{label}: missing selectionRect")
        metrics = element.get("text_metrics")
        if not isinstance(metrics, dict):
            issues.append(f"{label}: missing textMetrics")
        elif not (_positive_number(metrics.get("measureW"))
                  and _positive_number(metrics.get("measureH"))):
            issues.append(f"{label}: invalid textMetrics {metrics}")
    for mismatch in scene.get("text_mismatches", []):
        issues.append(
            f"{scene['scene']}:{mismatch['element']}: textRect "
            f"{mismatch['text_rect']} escapes selectionRect "
            f"{mismatch['selection_rect']}")
    return issues


def coverage_findings(samples):
    """Fail a claimed native sweep when native metrics stay constant."""
    issues = []
    by_scene = {}
    for sample in samples:
        scene = sample.get("scene", "?")
        size = sample.get("size", "?")
        actual = sample.get("actual")
        requested = sample.get("requested")
        if requested is not None and actual is not None:
            if tuple(int(v) for v in actual) != tuple(int(v) for v in requested):
                issues.append(
                    f"{scene} @ {size}: native resolution clamped to "
                    f"{actual[0]}x{actual[1]} (requested {requested[0]}x{requested[1]})")
        signature = sample.get("signature")
        if not signature:
            issues.append(
                f"{scene} @ {size}: missing positive native text metrics")
        by_scene.setdefault(scene, []).append(sample)
    for scene, rows in by_scene.items():
        if len(rows) < 2:
            issues.append(
                f"{scene}: native metric coverage needs at least two resolutions")
            continue
        signatures = {row.get("signature") for row in rows
                      if row.get("signature")}
        if len(signatures) < 2:
            issues.append(
                f"{scene}: native text metrics stayed constant across "
                f"{len(rows)} claimed resolutions")
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", default=",".join(DEFAULT_SIZES),
                        help="comma-separated native WxH sizes "
                             f"(default {','.join(DEFAULT_SIZES)})")
    parser.add_argument("--only", metavar="SCENES",
                        help="comma-separated scenes (default themlab)")
    parser.add_argument("--frame", type=int, default=DEFAULT_FRAME)
    parser.add_argument("--tool-scale", type=float, default=DEFAULT_TOOL_SCALE,
                        help="ImGui tool-only scale passed as GX_UI_SCALE; "
                             "does not scale native text (default 1.0)")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    if args.frame < 1:
        parser.error("--frame must be positive")
    if not 0.75 <= args.tool_scale <= 2.0:
        parser.error("--tool-scale must be between 0.75 and 2.0")
    try:
        sizes = parse_sizes(args.sizes)
        scenes = layout_report.select_scenes(
            args.only.split(",") if args.only else list(DEFAULT_SCENES))
    except ValueError as error:
        parser.error(str(error))

    failures = 0
    rows = 0
    text_total = 0
    mismatch_total = 0
    samples = []
    try:
        for width, height in sizes:
            with tempfile.TemporaryDirectory(
                    prefix="gx-text-metric-") as directory:
                for name in scenes:
                    data = layout_report.capture_scene(
                        name, directory, args.frame, width, height,
                        timeout=args.timeout, scale=args.tool_scale)
                    scene = layout_report.analyze_dump(data, name)
                    issues = scene_findings(scene)
                    rows += 1
                    text_total += scene["text_count"]
                    mismatch_total += len(scene["text_mismatches"])
                    samples.append({
                        "scene": name,
                        "size": f"{width}x{height}",
                        "requested": (width, height),
                        "actual": (int(round(scene["screenW"])),
                                   int(round(scene["screenH"]))),
                        "signature": metric_signature(scene),
                    })
                    status = "PASS" if not issues else "FAIL"
                    if issues:
                        failures += 1
                    print(f"{width}x{height} {name:<12} {status}  "
                          f"text={scene['text_count']} "
                          f"mismatches={len(scene['text_mismatches'])}",
                          flush=True)
                    for issue in issues[:12]:
                        print(f"    {issue}", flush=True)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"GUI_TEXT_METRIC: FAIL — {error}", file=sys.stderr)
        return 1
    coverage = coverage_findings(samples)
    for issue in coverage:
        print(f"    coverage: {issue}", flush=True)
    if coverage:
        failures += 1
    if failures:
        print(f"GUI_TEXT_METRIC: FAIL — {rows} scene/resolution rows, "
              f"{text_total} text elements, {mismatch_total} mismatches, "
              f"{len(coverage)} coverage issue(s)", file=sys.stderr)
        return 1
    print(f"GUI_TEXT_METRIC: PASS — {rows} scene/resolution rows at "
          f"{len(sizes)} native resolutions, {text_total} text elements, "
          f"0 text/highlight mismatches, native metrics changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
