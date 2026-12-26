#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I314 — deterministic scene image sampler for aesthetic review.
"""Capture a compact /samples image set plus manifest, index and contact sheet.

The sampler is a read-only visual evidence tool: it never changes defaults,
presets, quality policy, gates, plans, receipts or Lean budgets. Output is a
private run directory under --output (default /tmp/opencode/samples) with:

  samples/<id>.png   deterministic 1024x768 captures (or --width/--height)
  manifest.json      capture metadata, per-image paths, sha256 and dimensions
  index.md           human/AI-readable sample table
  contact_sheet.png  labelled overview grid

The default view matrix covers the title, pause overlay, GFX showcase, GFX
editor, docked GUI editor, background, raymarch, battle and all registered
native GUI templates. The structured manifest and contact sheet are intended
for follow-up aesthetic review (for example by GPT-6.3 Astra).
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageStat

import audit_common as audit

ROOT = Path(__file__).resolve().parents[1]
ENUM = ROOT / "src" / "gui" / "enum.h"
DEFAULT_OUT = audit.SCRATCH / "samples"
DEFAULT_WIDTH = 1024
DEFAULT_HEIGHT = 768
DEFAULT_FPS = 60
DEFAULT_FRAME = 120
FIXED_DT = "0.0166666667"
SCHEMA_VERSION = 1
KIND = "gx-scene-image-samples"
CARD_WIDTH = 300
CARD_GAP = 8
HEADER_HEIGHT = 26
CARD_COLUMNS = 4
THUMB_WIDTH = CARD_WIDTH - 16
THUMB_HEIGHT = 210
CARD_HEIGHT = 250
GROUP_ORDER = ("scenes", "overlays", "editors", "templates", "diagnostics")
GROUP_TITLES = {
    "scenes": "SCENES",
    "overlays": "OVERLAYS",
    "editors": "EDITORS",
    "templates": "NATIVE GUI TEMPLATES",
    "diagnostics": "DIAGNOSTIC / FIXTURE TEMPLATES",
}


def template_names():
    source = ENUM.read_text(encoding="utf-8")
    match = re.search(r"#define gX_GUI_TEMPLATE \\\n(.*?)\n\n", source, re.S)
    if not match:
        raise RuntimeError("could not find gX_GUI_TEMPLATE registry")
    return re.findall(r"X\(([A-Z0-9_]+)\)", match.group(1))


def build_views():
    views = [
        {
            "id": "title",
            "label": "Title menu",
            "category": "scene",
            "group": "scenes",
            "expected_state": "presentation",
            "scene": "--title",
            "env": {},
            "description": "TitleGX main menu over the animated title scene.",
        },
        {
            "id": "title-escape-menu",
            "label": "Pause EscapeMenu",
            "category": "scene",
            "group": "overlays",
            "expected_state": "overlay",
            "scene": "--gfx",
            "env": {"GX_GUI_SHOW_MENU": "1"},
            "description": "EscapeMenu pause overlay with the GFX showcase behind it.",
        },
        {
            "id": "gfx-showcase",
            "label": "GFX showcase",
            "category": "scene",
            "group": "scenes",
            "expected_state": "presentation",
            "scene": "--gfx",
            "env": {},
            "description": "GFX renderer showcase with default lighting, materials and post effects.",
        },
        {
            "id": "gfx-editor",
            "label": "GFX editor",
            "category": "scene",
            "group": "editors",
            "expected_state": "editor",
            "scene": "--gfx",
            "env": {"GX_TOOLS_OPEN": "gfx", "GX_TOUR": "0",
                    "GX_DOCK_DISABLE": "1"},
            "description": "GFX editor panels opened over the live GFX showcase.",
        },
        {
            "id": "gui-editor",
            "label": "GUI editor",
            "category": "scene",
            "group": "editors",
            "expected_state": "editor",
            "scene": "--title",
            "env": {"GX_TOOLS_OPEN": "editor", "GX_TOUR": "0",
                    "GX_DOCK_DISABLE": "1"},
            "description": "Native GUI editor host opened over the title scene.",
        },
        {
            "id": "background",
            "label": "Background renderer",
            "category": "scene",
            "group": "scenes",
            "expected_state": "presentation",
            "scene": "--background",
            "env": {},
            "description": "Procedural background renderer with the default preset.",
        },
        {
            "id": "raymarch",
            "label": "Raymarch scene",
            "category": "scene",
            "group": "scenes",
            "expected_state": "presentation",
            "scene": "--raymarch",
            "env": {},
            "description": "Raymarch terrain/cloud scene with the default look.",
        },
        {
            "id": "battle",
            "label": "Battle scene",
            "category": "scene",
            "group": "scenes",
            "expected_state": "presentation",
            "scene": "--battle",
            "env": {},
            "description": "Battle scene with the default arena and lighting.",
        },
    ]
    template_groups = {
        "MESSAGE": ("overlays", "overlay"),
        "DIALOG": ("overlays", "overlay"),
        "ESCAPEMENU": ("overlays", "overlay"),
        "DEBUGDISPLAY": ("overlays", "overlay"),
        "GUIEDITOR": ("editors", "editor"),
        "THEMLAB": ("templates", "template-preview"),
        "MATERIALSLAB": ("templates", "template-preview"),
        "SHADERLAB": ("templates", "template-preview"),
        "SETTINGS": ("templates", "template-preview"),
        "TITLEGX": ("templates", "template-preview"),
        "EXAMPLE": ("diagnostics", "diagnostic-fixture"),
        "DEMO": ("diagnostics", "diagnostic-fixture"),
        "DEMO2": ("diagnostics", "diagnostic-fixture"),
        "SCENE": ("diagnostics", "expected-blank"),
        "SDFT": ("diagnostics", "diagnostic-fixture"),
        "GUITESTER": ("diagnostics", "diagnostic-stress"),
        "VIEWPORTGRID": ("diagnostics", "fallback-preview"),
        "SYNTHVIS_KEYBOARD": ("diagnostics", "diagnostic-fixture"),
    }
    for name in template_names():
        ident = "gui-template-" + name.lower().replace("_", "-")
        group, expected_state = template_groups.get(
            name, ("templates", "template-preview"))
        description = (
            "Forced native GUI template `%s` rendered on canvas 2 over "
            "--title." % name
        )
        if name == "SCENE":
            description += " This host template is expected to be a blank scene canvas."
        elif name == "GUITESTER":
            description += " Stress/diagnostic fixture with intentionally dense controls."
        elif name == "VIEWPORTGRID":
            description += " Forced capture shows the unavailable-preview fallback."
        views.append(
            {
                "id": ident,
                "label": "GUI template: " + name,
                "category": "gui-template",
                "group": group,
                "expected_state": expected_state,
                "scene": "--title",
                "env": {"GX_GUI_TEMPLATE_FORCE": name},
                "description": description,
            }
        )
    return views


def select_views(views, only=None, skip=None):
    known_ids = {view["id"] for view in views}
    categories = {view["category"] for view in views}

    def parse(value, option):
        tokens = [token.strip().lower() for token in (value or "").split(",")
                  if token.strip()]
        unknown = [token for token in tokens
                   if token not in known_ids and token not in categories]
        if unknown:
            raise ValueError(
                "%s: unknown sample id/category: %s"
                % (option, ", ".join(sorted(unknown))))
        return set(tokens)

    only_set = parse(only, "--only")
    skip_set = parse(skip, "--skip")
    selected = [
        view for view in views
        if (not only_set or view["id"] in only_set
            or view["category"] in only_set)
        and view["id"] not in skip_set
        and view["category"] not in skip_set
    ]
    if not selected:
        raise ValueError("sample selection is empty")
    return selected


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def git_value(*arguments):
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), *arguments], text=True,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def image_stats(path):
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        width, height = rgb.size
        luma = ImageStat.Stat(rgb.convert("L")).mean[0] / 255.0
        extrema = rgb.getextrema()
        black = all(high == 0 for _low, high in extrema)
    return width, height, round(float(luma), 4), bool(black)


def font(size):
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default()


def group_entries(entries):
    grouped = []
    for group in GROUP_ORDER:
        items = [entry for entry in entries if entry.get("group") == group]
        if items:
            grouped.append((group, items))
    leftover = [entry for entry in entries
                if entry.get("group") not in GROUP_ORDER]
    if leftover:
        grouped.append(("other", leftover))
    return grouped


def render_contact_sheet(entries, run_dir):
    if not entries:
        raise ValueError("contact sheet requires at least one sample")
    grouped = group_entries(entries)
    width = CARD_COLUMNS * (CARD_WIDTH + CARD_GAP) + CARD_GAP
    height = CARD_GAP
    for _group, items in grouped:
        height += HEADER_HEIGHT
        rows = (len(items) + CARD_COLUMNS - 1) // CARD_COLUMNS
        height += rows * (CARD_HEIGHT + CARD_GAP)
    sheet = Image.new("RGB", (width, height), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    label_font = font(12)
    meta_font = font(10)
    header_font = font(14)
    y = CARD_GAP
    for group, items in grouped:
        draw.rectangle((0, y - 2, width, y + HEADER_HEIGHT - 6),
                       fill=(42, 46, 60))
        draw.text((CARD_GAP, y + 2),
                  GROUP_TITLES.get(group, group.upper()),
                  fill=(228, 232, 244), font=header_font)
        y += HEADER_HEIGHT
        for index, entry in enumerate(items):
            col = index % CARD_COLUMNS
            row = index // CARD_COLUMNS
            x = CARD_GAP + col * (CARD_WIDTH + CARD_GAP)
            card_y = y + row * (CARD_HEIGHT + CARD_GAP)
            draw.rectangle((x, card_y, x + CARD_WIDTH,
                            card_y + CARD_HEIGHT),
                           fill=(31, 34, 41), outline=(78, 84, 98))
            draw.text((x + 8, card_y + 6), entry["id"],
                      fill=(240, 242, 248), font=label_font)
            meta = "%s / %s" % (entry["group"], entry["expected_state"])
            draw.text((x + 8, card_y + 21), meta,
                      fill=(154, 164, 182), font=meta_font)
            image_path = run_dir / entry["image"]
            with Image.open(image_path) as source:
                preview = source.convert("RGB")
                preview.thumbnail((THUMB_WIDTH, THUMB_HEIGHT),
                                  Image.Resampling.LANCZOS)
            area_top = card_y + 38
            draw.rectangle((x + 8, area_top, x + CARD_WIDTH - 8,
                            area_top + THUMB_HEIGHT), fill=(8, 9, 12))
            px = x + 8 + (THUMB_WIDTH - preview.width) // 2
            py = area_top + (THUMB_HEIGHT - preview.height) // 2
            sheet.paste(preview, (px, py))
        y += ((len(items) + CARD_COLUMNS - 1) // CARD_COLUMNS
              * (CARD_HEIGHT + CARD_GAP))
    output = run_dir / "contact_sheet.png"
    sheet.save(output)
    return output


def write_index(path, manifest):
    capture = manifest["capture"]
    lines = [
        "# gX scene image samples",
        "",
        "- Run: `%s`" % manifest["run"],
        "- Created: %s" % manifest["created_utc"],
        "- Kind: `%s` schema %d" % (manifest["kind"], manifest["schema"]),
        "- Source: commit `%s`, tree `%s`, tracked_dirty=%s"
        % (manifest["source"]["commit"] or "unknown",
           manifest["source"]["tree"] or "unknown",
           manifest["source"]["tracked_dirty"]),
        "- Binary: `%s` sha256 `%s`"
        % (manifest["binary"]["path"], manifest["binary"]["sha256"]),
        "- Capture: %dx%d, %d fps, frame %d, fixed_dt=%s, window=%s"
        % (capture["width"], capture["height"], capture["fps"],
           capture["shot_frame"], capture["fixed_dt"], capture["window"]),
        "- Fixture: settings=%s, theme=%s, ui_level=%s, ui_scale=%s"
        % (capture["settings"], capture["theme"], capture["ui_level"],
           capture["ui_scale"]),
        "- Samples: `samples/*.png` (%d images)" % len(manifest["samples"]),
        "- Contact sheet: [contact_sheet.png](contact_sheet.png)",
        "",
        "Deterministic visual evidence for aesthetic review (for example by "
        "GPT-6.3 Astra). Advisory only: this sample set is not a gate, "
        "certificate, default change or promotional asset claim.",
        "",
        "Expected states distinguish presentation scenes (`presentation`), "
        "overlays (`overlay`), editor hosts (`editor`), template previews "
        "(`template-preview`), diagnostic fixtures (`diagnostic-fixture`, "
        "`diagnostic-stress`, `fallback-preview`) and intentionally blank "
        "hosts (`expected-blank`).",
        "",
        "## Samples",
        "",
        "| File | Group | Expected state | Label | Description | Mean luma | sha256 |",
        "|---|---|---|---|---|---:|---|",
    ]
    for entry in manifest["samples"]:
        lines.append(
            "| [%s](%s) | %s | %s | %s | %s | %.4f | `%s` |"
            % (entry["image"], entry["image"], entry["group"],
               entry["expected_state"], entry["label"],
               entry["description"].replace("|", "\\|"),
               entry["mean_luma"], entry["sha256"])
        )
    lines.extend([
        "",
        "## Review notes",
        "",
        "- Inspect the individual `samples/*.png` files at native size; use "
        "`contact_sheet.png` only as an overview.",
        "- Suggested review lenses: composition and hierarchy, typography and "
        "readability, color/contrast, layout balance, scene and renderer "
        "coverage, and consistency across overlays, editors and templates.",
        "- `gui-template-scene` is an intentionally blank host template; do not "
        "treat its blank capture as a renderer failure.",
        "",
    ])
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def write_manifest(path, manifest):
    Path(path).write_text(
        json.dumps(manifest, indent=2, sort_keys=False) + "\n",
        encoding="utf-8")


def entry_from_image(view, image_path, run_dir):
    width, height, mean_luma, all_black = image_stats(image_path)
    return {
        "id": view["id"],
        "label": view["label"],
        "category": view["category"],
        "group": view["group"],
        "expected_state": view["expected_state"],
        "description": view["description"],
        "scene": view["scene"],
        "env": dict(view.get("env") or {}),
        "image": str(Path(image_path).relative_to(run_dir)),
        "sha256": sha256_file(image_path),
        "bytes": Path(image_path).stat().st_size,
        "width": width,
        "height": height,
        "mean_luma": mean_luma,
        "all_black": all_black,
    }


def capture_views(args, selected, run_dir):
    samples_dir = run_dir / "samples"
    samples_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = Path(tempfile.mkdtemp(prefix="scene_samples_raw_",
                                    dir=str(audit.SCRATCH)))
    base_env = {
        "GX_FIXED_DT": FIXED_DT,
        "GX_TOUR": "0",
        "GX_SKIP_TESTS": "1",
        "GX_UI_LEVEL": args.ui_level,
        "GX_AI_INPUT": "0.0 move 2 2 60000",
    }
    if args.theme:
        base_env["GX_GUI_THEME"] = str(Path(args.theme).resolve())
    if args.ui_scale is not None:
        base_env["GX_UI_SCALE"] = ("%.4f" % args.ui_scale).rstrip("0").rstrip(".")
    try:
        with audit.engine_default_settings():
            requests = {}
            for view in selected:
                overrides = dict(base_env)
                overrides.update(view.get("env") or {})
                requests[view["id"]] = (
                    view["scene"], audit.scene_env(overrides, clean=True))
            pool = audit.CapturePool(
                jobs=args.jobs, raw_dir=raw_dir, timeout=args.timeout,
                strict_export=True)
            captures = pool.capture_all(
                requests, width=args.width, height=args.height,
                fps=args.fps, shot_frame=args.frame)
        missing = [view["id"] for view in selected if view["id"] not in captures]
        if missing:
            lines = ["missing captures: " + ", ".join(missing)]
            for key in missing:
                log = audit.strip_ansi(pool.logs.get(key, ""))
                if log:
                    lines.append("--- %s ---" % key)
                    lines.append(log[-2000:])
            raise RuntimeError("\n".join(lines))
        entries = []
        for view in selected:
            source = Path(captures[view["id"]])
            destination = samples_dir / (view["id"] + ".png")
            shutil.copyfile(source, destination)
            entry = entry_from_image(view, destination, run_dir)
            if (entry["width"], entry["height"]) != (args.width, args.height):
                raise RuntimeError(
                    "%s capture size %dx%d != requested %dx%d"
                    % (view["id"], entry["width"], entry["height"],
                       args.width, args.height))
            entries.append(entry)
        return entries
    finally:
        shutil.rmtree(raw_dir, ignore_errors=True)


def build_manifest(args, run_dir, entries):
    binary = Path(audit.BIN)
    return {
        "schema": SCHEMA_VERSION,
        "kind": KIND,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run": str(run_dir.resolve()),
        "samples_dir": str((run_dir / "samples").resolve()),
        "contact_sheet": "contact_sheet.png",
        "index": "index.md",
        "source": {
            "commit": git_value("rev-parse", "HEAD"),
            "tree": git_value("rev-parse", "HEAD^{tree}"),
            "tracked_dirty": bool(git_value(
                "status", "--porcelain", "--untracked-files=no")),
        },
        "binary": {
            "path": str(binary.relative_to(ROOT)),
            "sha256": sha256_file(binary),
            "bytes": binary.stat().st_size,
        },
        "capture": {
            "width": args.width,
            "height": args.height,
            "fps": args.fps,
            "shot_frame": args.frame,
            "fixed_dt": FIXED_DT,
            "window": "hidden" if os.environ.get("GX_AUDIT_ONSCREEN") != "1"
            else "onscreen",
            "settings": "engine-defaults (private missing path)",
            "theme": str(Path(args.theme).resolve()) if args.theme else "default",
            "ui_level": args.ui_level,
            "ui_scale": args.ui_scale,
            "timezone": "UTC",
            "locale": "C",
            "tour": "off",
        },
        "samples": entries,
    }


def self_test():
    with tempfile.TemporaryDirectory(prefix="gx_scene_sampler_test_") as temp:
        run_dir = Path(temp) / "run"
        samples = run_dir / "samples"
        samples.mkdir(parents=True)
        views = [
            {
                "id": "alpha", "label": "Alpha", "category": "scene",
                "group": "scenes", "expected_state": "presentation",
                "description": "first", "scene": "--title", "env": {},
            },
            {
                "id": "beta", "label": "Beta", "category": "gui-template",
                "group": "templates", "expected_state": "template-preview",
                "description": "second", "scene": "--title",
                "env": {"GX_GUI_TEMPLATE_FORCE": "DEMO"},
            },
            {
                "id": "gamma", "label": "Gamma", "category": "scene",
                "group": "diagnostics", "expected_state": "diagnostic-fixture",
                "description": "third", "scene": "--gfx", "env": {},
            },
        ]
        for index, view in enumerate(views):
            color = (30 + index * 70, 80 + index * 40, 140 - index * 30)
            Image.new("RGB", (64, 48), color).save(
                samples / (view["id"] + ".png"))
        entries = [
            entry_from_image(view, samples / (view["id"] + ".png"), run_dir)
            for view in views
        ]
        if entries[0]["sha256"] != sha256_file(samples / "alpha.png"):
            raise AssertionError("sample sha256 mismatch")
        if entries[1]["env"].get("GX_GUI_TEMPLATE_FORCE") != "DEMO":
            raise AssertionError("sample env not preserved")
        if entries[2]["expected_state"] != "diagnostic-fixture":
            raise AssertionError("expected state missing")
        if select_views(views, only="scene") != [views[0], views[2]]:
            raise AssertionError("category filter mismatch")
        if select_views(views, skip="gui-template") != [views[0], views[2]]:
            raise AssertionError("skip filter mismatch")
        try:
            select_views(views, only="missing-id")
        except ValueError:
            pass
        else:
            raise AssertionError("unknown filter token accepted")
        manifest = {
            "schema": SCHEMA_VERSION,
            "kind": KIND,
            "created_utc": "2026-01-01T00:00:00Z",
            "run": str(run_dir.resolve()),
            "samples_dir": str(samples.resolve()),
            "contact_sheet": "contact_sheet.png",
            "index": "index.md",
            "source": {"commit": "abc", "tree": "def", "tracked_dirty": False},
            "binary": {"path": "build/gX_build", "sha256": "0" * 64,
                       "bytes": 0},
            "capture": {
                "width": 64, "height": 48, "fps": 60, "shot_frame": 120,
                "fixed_dt": FIXED_DT, "window": "hidden",
                "settings": "engine-defaults (private missing path)",
                "theme": "default", "ui_level": "advanced", "ui_scale": None,
                "timezone": "UTC", "locale": "C", "tour": "off",
            },
            "samples": entries,
        }
        write_manifest(run_dir / "manifest.json", manifest)
        write_index(run_dir / "index.md", manifest)
        sheet = render_contact_sheet(entries, run_dir)
        loaded = json.loads((run_dir / "manifest.json").read_text(
            encoding="utf-8"))
        if len(loaded["samples"]) != 3 or loaded["kind"] != KIND:
            raise AssertionError("manifest round trip mismatch")
        index_text = (run_dir / "index.md").read_text(encoding="utf-8")
        if ("alpha" not in index_text
                or "](samples/alpha.png)" not in index_text
                or "presentation" not in index_text):
            raise AssertionError("index missing sample id/link/state")
        with Image.open(sheet) as image:
            if image.width <= 0 or image.height <= 0:
                raise AssertionError("contact sheet empty")
            if image.height < len(entries) * 80:
                raise AssertionError("grouped contact sheet unexpectedly short")
    print("SCENE_SAMPLER: self-test PASS")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Capture deterministic scene image samples for aesthetic "
                    "review.")
    parser.add_argument("--output", "--out", dest="output",
                        default=str(DEFAULT_OUT),
                        help=f"sample run root (default: {DEFAULT_OUT})")
    parser.add_argument("--only", default=None,
                        help="comma-separated sample ids or categories")
    parser.add_argument("--skip", default=None,
                        help="comma-separated sample ids or categories")
    parser.add_argument("--width", type=int, default=DEFAULT_WIDTH)
    parser.add_argument("--height", type=int, default=DEFAULT_HEIGHT)
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS)
    parser.add_argument("--frame", type=int, default=DEFAULT_FRAME)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--theme", default=None,
                        help="optional theme JSON path (GX_GUI_THEME)")
    parser.add_argument("--ui-level", default="advanced",
                        choices=("basic", "advanced", "expert"))
    parser.add_argument("--ui-scale", type=float, default=None,
                        help="optional native UI scale (1.0..1.75)")
    parser.add_argument("--self-test", action="store_true",
                        help="run pure artifact/filter checks without display")
    args = parser.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    if not audit.BIN.is_file():
        print(f"SCENE_SAMPLER: FAIL — missing binary: {audit.BIN}",
              file=sys.stderr)
        return 1
    if args.width < 64 or args.height < 64:
        parser.error("--width/--height must be at least 64")
    if args.fps < 1 or args.frame < 1:
        parser.error("--fps and --frame must be positive")
    if args.jobs < 1 or args.timeout < 1:
        parser.error("--jobs and --timeout must be positive")
    if args.ui_scale is not None and not (1.0 <= args.ui_scale <= 1.75):
        parser.error("--ui-scale must be between 1.0 and 1.75")
    if args.theme and not Path(args.theme).is_file():
        parser.error(f"--theme not found: {args.theme}")
    try:
        selected = select_views(build_views(), args.only, args.skip)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"SCENE_SAMPLER: FAIL — {exc}", file=sys.stderr)
        return 1
    output_root = Path(args.output).expanduser()
    output_root.mkdir(parents=True, exist_ok=True)
    run_dir = Path(audit.fresh_output_root(output_root))
    print(f"SCENE_SAMPLER: run {run_dir}")
    try:
        entries = capture_views(args, selected, run_dir)
        manifest = build_manifest(args, run_dir, entries)
        write_manifest(run_dir / "manifest.json", manifest)
        write_index(run_dir / "index.md", manifest)
        sheet = render_contact_sheet(entries, run_dir)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"SCENE_SAMPLER: FAIL — {exc}", file=sys.stderr)
        return 1
    mode = "full" if not args.only and not args.skip else "custom"
    audit.publish_run_pointer(
        output_root, run_dir, run_dir / "index.md", mode, len(entries), 0)
    print(f"SCENE_SAMPLER: samples {run_dir / 'samples'} ({len(entries)} images)")
    print(f"SCENE_SAMPLER: manifest {run_dir / 'manifest.json'}")
    print(f"SCENE_SAMPLER: contact_sheet {sheet}")
    print(f"SCENE_SAMPLER: index {run_dir / 'index.md'}")
    with Image.open(sheet) as sheet_image:
        sheet_width, sheet_height = sheet_image.size
    print(
        "SCENE_SAMPLER: PASS — %dx%d, %d fps, frame %d, %d samples, "
        "contact sheet %dx%d"
        % (args.width, args.height, args.fps, args.frame, len(entries),
           sheet_width, sheet_height))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"SCENE_SAMPLER: FAIL — {exc}", file=sys.stderr)
        sys.exit(1)
