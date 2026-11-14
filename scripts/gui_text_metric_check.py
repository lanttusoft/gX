#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GUI text-metric gate — runs the layout-dump v2 path at 100/125/150/175%
#   and fails when a draw-truth textRect is missing, empty or escapes the
#   selection/highlight rect. Display-backed scene runs; no AI probe.
"""Check text geometry against the element highlight at several UI scales.

The engine's layout dump carries `textRect` (the draw-truth glyph box after
offset/centering/wrap) and `selectionRect` (the rect an editor overlay
highlights). The gate treats a textRect outside its selectionRect as a
text/highlight alignment failure. `textMetrics` remains in canvas-buffer
units; the rects are screen-space.
"""

import argparse
import sys
import tempfile

import layout_report


DEFAULT_SCALES = (1.0, 1.25, 1.5, 1.75)
DEFAULT_SCENES = ("themlab",)
DEFAULT_WIDTH = 1024
DEFAULT_HEIGHT = 768
DEFAULT_FRAME = 8


def parse_scales(value):
    scales = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            scale = float(part)
        except ValueError:
            raise ValueError(f"invalid scale '{part}'") from None
        if not 0.75 <= scale <= 2.0:
            raise ValueError(f"scale {scale:g} is outside 0.75..2.0")
        if scale not in scales:
            scales.append(scale)
    if not scales:
        raise ValueError("--scales selected no scales")
    return scales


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
    for mismatch in scene.get("text_mismatches", []):
        issues.append(
            f"{scene['scene']}:{mismatch['element']}: textRect "
            f"{mismatch['text_rect']} escapes selectionRect "
            f"{mismatch['selection_rect']}")
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scales", default=",".join(str(value)
                                                      for value in DEFAULT_SCALES),
                        help="comma-separated UI scales (default 1,1.25,1.5,1.75)")
    parser.add_argument("--only", metavar="SCENES",
                        help="comma-separated scenes (default themlab)")
    parser.add_argument("--width", type=int, default=DEFAULT_WIDTH)
    parser.add_argument("--height", type=int, default=DEFAULT_HEIGHT)
    parser.add_argument("--frame", type=int, default=DEFAULT_FRAME)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    if args.width < 1 or args.height < 1 or args.frame < 1:
        parser.error("--width/--height/--frame must be positive")
    try:
        scales = parse_scales(args.scales)
        scenes = layout_report.select_scenes(
            args.only.split(",") if args.only else list(DEFAULT_SCENES))
    except ValueError as error:
        parser.error(str(error))

    failures = 0
    rows = 0
    text_total = 0
    mismatch_total = 0
    try:
        for scale in scales:
            with tempfile.TemporaryDirectory(
                    prefix="gx-text-metric-") as directory:
                for name in scenes:
                    data = layout_report.capture_scene(
                        name, directory, args.frame, args.width, args.height,
                        timeout=args.timeout, scale=scale)
                    scene = layout_report.analyze_dump(data, name)
                    issues = scene_findings(scene)
                    rows += 1
                    text_total += scene["text_count"]
                    mismatch_total += len(scene["text_mismatches"])
                    status = "PASS" if not issues else "FAIL"
                    if issues:
                        failures += 1
                    print(f"{scale:.2f}x {name:<12} {status}  "
                          f"text={scene['text_count']} "
                          f"mismatches={len(scene['text_mismatches'])}",
                          flush=True)
                    for issue in issues[:12]:
                        print(f"    {issue}", flush=True)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"GUI_TEXT_METRIC: FAIL — {error}", file=sys.stderr)
        return 1
    if failures:
        print(f"GUI_TEXT_METRIC: FAIL — {failures}/{rows} scene/scale rows, "
              f"{text_total} text elements, {mismatch_total} mismatches",
              file=sys.stderr)
        return 1
    print(f"GUI_TEXT_METRIC: PASS — {rows} scene/scale rows, "
          f"{text_total} text elements, 0 text/highlight mismatches")
    return 0


if __name__ == "__main__":
    sys.exit(main())
