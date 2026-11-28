#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I123 — report-only generated-file budget. It measures scratch,
#   build, shader-cache and rescue trees; it never deletes anything.

import argparse
import json
import os
import stat
import sys
from pathlib import Path

import gx_paths


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCRATCH = gx_paths.scratch_root()
DEFAULT_CACHE = gx_paths.shader_cache()
DEFAULT_RESCUE = os.environ.get("GX_RESCUE_ROOT", "")


def human_size(value):
    value = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024.0 or unit == "TiB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TiB"


def path_bytes(path):
    total = 0
    stack = [Path(path)]
    while stack:
        current = stack.pop()
        try:
            info = current.lstat()
        except OSError:
            continue
        if stat.S_ISLNK(info.st_mode):
            continue
        if stat.S_ISDIR(info.st_mode):
            try:
                with os.scandir(current) as entries:
                    stack.extend(Path(entry.path) for entry in entries)
            except OSError:
                continue
        else:
            blocks = getattr(info, "st_blocks", 0)
            total += blocks * 512 if blocks else info.st_size
    return total


def top_entries(path, limit):
    entries = []
    try:
        with os.scandir(path) as iterator:
            for entry in iterator:
                if entry.is_symlink():
                    continue
                entries.append((entry.name, path_bytes(entry.path)))
    except OSError:
        return []
    entries.sort(key=lambda item: (-item[1], item[0]))
    return [{"name": name, "bytes": size, "human": human_size(size)}
            for name, size in entries[:limit]]


def gather(path, budget_mb, limit):
    budget = int(budget_mb * 1024 * 1024)
    if path is None:
        return {
            "path": "(not configured)",
            "exists": False,
            "bytes": 0,
            "human": human_size(0),
            "budget_bytes": budget,
            "budget_human": human_size(budget),
            "over": False,
            "top": [],
        }
    path = Path(path)
    if path.exists():
        size = path_bytes(path)
    else:
        size = 0
    return {
        "path": str(path),
        "exists": path.exists(),
        "bytes": size,
        "human": human_size(size),
        "budget_bytes": budget,
        "budget_human": human_size(budget),
        "over": size > budget,
        "top": top_entries(path, limit) if path.is_dir() else [],
    }


def collect(args):
    scratch = gather(args.scratch, args.scratch_budget_mb, args.top)
    build = gather(args.build, args.build_budget_mb, args.top)
    cache = gather(args.cache, args.cache_budget_mb, args.top)
    rescue = gather(args.rescue, args.rescue_budget_mb, args.top)
    sections = [scratch, build, cache, rescue]
    total = sum(section["bytes"] for section in sections)
    over = [name for name, section in zip(
        ("scratch", "build", "cache", "rescue"), sections)
        if section["over"]]
    return {
        "schema": 1,
        "scratch": scratch,
        "build": build,
        "cache": cache,
        "rescue": rescue,
        "total_bytes": total,
        "total_human": human_size(total),
        "over_budget": over,
    }


def print_section(label, section, top):
    state = "OVER" if section["over"] else "OK"
    print(f"GX_DISK: {label:8s} {section['human']:>10s} / "
          f"{section['budget_human']:>10s}  {state}  {section['path']}")
    for entry in section["top"][:top]:
        print(f"           {entry['human']:>10s}  {entry['name']}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Report generated-file usage; never delete anything.")
    parser.add_argument("--scratch", type=Path, default=DEFAULT_SCRATCH)
    parser.add_argument("--build", type=Path, default=ROOT / "build")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--rescue", type=Path,
                        default=Path(DEFAULT_RESCUE) if DEFAULT_RESCUE else None)
    parser.add_argument("--scratch-budget-mb", type=float, default=2048)
    parser.add_argument("--build-budget-mb", type=float, default=2048)
    parser.add_argument("--cache-budget-mb", type=float, default=128)
    parser.add_argument("--rescue-budget-mb", type=float, default=256)
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when any section is over budget")
    args = parser.parse_args(argv)

    report = collect(args)
    print_section("scratch", report["scratch"], args.top)
    print_section("build", report["build"], args.top)
    print_section("cache", report["cache"], args.top)
    print_section("rescue", report["rescue"], args.top)
    print(f"GX_DISK: total {report['total_human']}; "
          f"over={','.join(report['over_budget']) or 'none'}")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
        print(f"GX_DISK: json {args.json}")
    if args.strict and report["over_budget"]:
        print("GX_DISK: FAIL (over budget; report-only unless --strict)",
              file=sys.stderr)
        return 1
    print("GX_DISK: PASS (report-only)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
