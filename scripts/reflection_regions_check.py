#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I065 CPU gate for the diagnostic reflection/refraction region ledger.
#   Pins the mirror+glass placement matrix (fully on, partially offset, fully
#   off), source chains, tile partition and deterministic JSON/Markdown. No
#   renderer launch or shader change.
"""Check the diagnostic reflection/refraction tile-region ledger."""

import argparse
import json
from pathlib import Path

import audit_common as audit
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "reflection_regions.py"
FIXTURE = ROOT / "resources" / "tools" / "gfx_reflection_regions.json"
DEFAULT_OUT = audit.SCRATCH / "reflection_regions_check"


def run(preset, out_dir):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--preset", str(preset),
         "--out-dir", str(out_dir), "--format", "both", "--strict"],
        cwd=str(ROOT), text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"ledger failed: {result.stdout[-800:]}")
    return json.loads((out_dir / "regions.json").read_text(encoding="utf-8"))


def keys(report):
    return sorted(tuple(layer["role"] for layer in region["layers"])
                  for region in report["regions"])


def check_region(report, expected_layers, expected_sources):
    for region in report["regions"]:
        if [layer["role"] for layer in region["layers"]] \
                == expected_layers:
            if region["sources"] != expected_sources:
                raise RuntimeError(
                    f"{expected_layers} sources {region['sources']} != "
                    f"{expected_sources}")
            return region
    raise RuntimeError(f"region {expected_layers} missing: {keys(report)}")


def check_partition(report):
    summary = report["summary"]
    if summary["coveredTiles"] + summary["backgroundTiles"] \
            + summary["uncoveredTiles"] != summary["tiles"]:
        raise RuntimeError(f"tile partition broken: {summary}")
    if summary["regions"] != len(report["regions"]):
        raise RuntimeError("region count does not match")
    if not report["invariants"]["ok"]:
        raise RuntimeError(f"invariants: {report['invariants']['errors']}")
    tiles = [tile for region in report["regions"]
             for tile in region["tiles"]]
    if len(tiles) != len(set(tiles)):
        raise RuntimeError("region tiles overlap")


def variant(name, glass_x, out_dir):
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))
    document["models"][1]["params"]["pos"][0] = glass_x
    path = out_dir / f"{name}.json"
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return path, run(path, out_dir / name)


def checks(out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    partial = run(FIXTURE, out_dir / "partial")
    check_partition(partial)
    if keys(partial) != [("glass",), ("glass", "mirror"), ("mirror",)]:
        raise RuntimeError(f"partial regions: {keys(partial)}")
    check_region(partial, ["mirror"], ["planar"])
    check_region(partial, ["glass", "mirror"], ["planar", "refraction"])
    check_region(partial, ["glass"], ["environment", "refraction"])

    _, centered = variant("centered", 0.0, out_dir)
    check_partition(centered)
    if keys(centered) != [("glass", "mirror"), ("mirror",)]:
        raise RuntimeError(f"centered regions: {keys(centered)}")
    if any(region["sources"] == ["environment", "refraction"]
           for region in centered["regions"]):
        raise RuntimeError("centered ball still has a glass-only region")

    _, offset = variant("offset", 6.0, out_dir)
    check_partition(offset)
    if keys(offset) != [("glass",), ("mirror",)]:
        raise RuntimeError(f"offset regions: {keys(offset)}")
    if any(region["layers"] == ["glass", "mirror"]
           for region in offset["regions"]):
        raise RuntimeError("offset ball still has a glass-over-mirror region")

    repeat = run(FIXTURE, out_dir / "repeat")
    if (out_dir / "partial" / "regions.json").read_bytes() != \
            (out_dir / "repeat" / "regions.json").read_bytes():
        raise RuntimeError("ledger JSON is not deterministic")
    if (out_dir / "partial" / "regions.md").read_bytes() != \
            (out_dir / "repeat" / "regions.md").read_bytes():
        raise RuntimeError("ledger Markdown is not deterministic")

    print("REFLECTION_REGIONS_CHECK: PASS "
          f"partial={len(partial['regions'])} regions; "
          f"centered={len(centered['regions'])}; "
          f"offset={len(offset['regions'])}; "
          f"tiles={partial['summary']['coveredTiles']} covered; "
          "sources/partition/repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    if not SCRIPT.is_file() or not FIXTURE.is_file():
        print("REFLECTION_REGIONS_CHECK: missing script or fixture",
              file=sys.stderr)
        return 1
    target = args.out_dir.resolve()
    if target.exists():
        shutil.rmtree(target)
    try:
        checks(target)
    except (OSError, RuntimeError, ValueError,
            subprocess.SubprocessError) as error:
        print(f"REFLECTION_REGIONS_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
