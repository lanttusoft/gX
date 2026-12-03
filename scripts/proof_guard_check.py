#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 validate proof guard/source/gate pointers; known gaps stay explicit.
"""Check proof importance metadata against the current gX tree."""

import argparse
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT.parent / "proofs" / "IMPORTANCE.json"

#ai: these are the stale pointers recorded by the December 2026 correspondence
#   audit. They remain warnings until the proofs repository supplies guards.
KNOWN_MISSING_GUARDS = {
    "scripts/test_window_resize_contract.py": "GX-I188 window resize/dock contracts",
    "scripts/test_gfx_camera_render_contract.py": "GX-I188 camera render contract",
    "scripts/test_gfx_preset_overwrite_contract.py": "GX-I188 preset overwrite contract",
    "scripts/test_gfx_light_shadow_slots_contract.py": "GX-I188 shadow slot contract",
    "scripts/test_gfx_light_attenuation_contract.py": "GX-I188 light attenuation contract",
    "scripts/test_water_height_contract.py": "GX-I188 water height contract",
}

#ai: title-flow is a gates.toml gate, not a Makefile target at this pin.
KNOWN_GATE_ISSUES = {
    ("GxProofs.ToolsRegistry", "title-flow"):
        "gates.toml title-flow gate; no Makefile target",
}


def load_manifest(path):
    try:
        data = json.loads(Path(path).read_text())
    except OSError as error:
        raise ValueError(f"cannot read importance manifest: {error}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid importance manifest: {error}") from error
    if not isinstance(data.get("modules"), dict):
        raise ValueError("importance manifest must contain a modules map")
    return data


def check_manifest(manifest, root=ROOT):
    issues = []
    warnings = []
    makefile = Path(root) / "Makefile"
    make_text = makefile.read_text() if makefile.exists() else ""
    for name, entry in sorted(manifest.get("modules", {}).items()):
        if not isinstance(entry, dict):
            issues.append(f"{name}: entry is not an object")
            continue
        for source in entry.get("source", []):
            if not (Path(root) / source).exists():
                issues.append(f"{name}: missing source {source}")
        guard = entry.get("guard")
        if guard and not (Path(root) / guard).exists():
            if guard in KNOWN_MISSING_GUARDS:
                warnings.append(
                    f"{name}: known missing guard {guard} "
                    f"({KNOWN_MISSING_GUARDS[guard]})")
            else:
                issues.append(f"{name}: missing guard {guard}")
        gate = entry.get("gate")
        if gate:
            match = re.fullmatch(r"make\s+([A-Za-z0-9_.-]+)", gate.strip())
            if not match:
                issues.append(f"{name}: unsupported gate form {gate!r}")
            elif not re.search(
                    rf"^{re.escape(match.group(1))}:", make_text, re.MULTILINE):
                key = (name, match.group(1))
                if key in KNOWN_GATE_ISSUES:
                    warnings.append(
                        f"{name}: known gate issue {gate} "
                        f"({KNOWN_GATE_ISSUES[key]})")
                else:
                    issues.append(
                        f"{name}: missing make target {match.group(1)}")
    return issues, warnings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--check", action="store_true",
                        help="exit nonzero on non-allowlisted metadata issues")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
        issues, warnings = check_manifest(manifest)
    except ValueError as error:
        print(f"PROOF_GUARD_CHECK: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({
            "manifest": str(args.manifest),
            "issues": issues,
            "warnings": warnings,
        }, indent=2))
    else:
        print(f"PROOF_GUARD_CHECK: {len(issues)} issue(s), "
              f"{len(warnings)} known warning(s)")
        for item in issues:
            print(f"  ISSUE: {item}")
        for item in warnings:
            print(f"  KNOWN: {item}")
    if args.check and issues:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
