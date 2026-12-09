#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I199 — immutable named gate plans. A plan fixes scope, context and
#   cache policy; audit_summary rejects developer filters for strict plans.

import argparse
import sys
from pathlib import Path

import gate_manifest

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11 fallback
    tomllib = None


ROOT = Path(__file__).resolve().parent.parent
PLANS_PATH = ROOT / "plans.toml"
SELECTIONS = ("quick", "full")


def load(path=None):
    path = Path(path) if path else PLANS_PATH
    if not path.is_file():
        raise RuntimeError(f"plan manifest missing: {path}")
    if tomllib is None:
        raise RuntimeError("Python 3.11+ tomllib is required for plans.toml")
    data = tomllib.loads(path.read_text())
    if data.get("schema_version") != 1:
        raise ValueError("plans.toml schema_version must be 1")
    raw = data.get("plan")
    if not isinstance(raw, dict) or not raw:
        raise ValueError("plans.toml has no [plan.*] entries")
    plans = {}
    for name, entry in raw.items():
        gates = entry.get("gates")
        selection = entry.get("selection")
        has_gates = isinstance(gates, list) and bool(gates)
        if has_gates == bool(selection):
            raise ValueError(
                f"plan {name}: specify exactly one of gates or selection")
        if has_gates:
            if not all(isinstance(item, str) and item for item in gates):
                raise ValueError(f"plan {name}: gates must be strings")
            if len(gates) != len(set(gates)):
                raise ValueError(f"plan {name}: duplicate gate")
        elif selection not in SELECTIONS:
            raise ValueError(f"plan {name}: unknown selection {selection}")
        context = entry.get("context", "local")
        if context not in gate_manifest.CONTEXTS:
            raise ValueError(f"plan {name}: unknown context {context}")
        strict = entry.get("strict", False)
        cache = entry.get("cache", True)
        if not isinstance(strict, bool) or not isinstance(cache, bool):
            raise ValueError(f"plan {name}: strict/cache must be booleans")
        if strict and cache:
            raise ValueError(f"plan {name}: strict plans must disable cache")
        plans[name] = {
            "name": name,
            "description": entry.get("description", ""),
            "context": context,
            "strict": strict,
            "cache": cache,
            "gates": list(gates) if has_gates else None,
            "selection": selection,
        }
    return {"path": path, "plans": plans}


def expand(plan, manifest):
    if plan["gates"] is not None:
        known = {gate["name"]: index
                 for index, gate in enumerate(manifest["gates"])}
        unknown = sorted(name for name in plan["gates"] if name not in known)
        if unknown:
            raise ValueError(
                f"plan {plan['name']}: unknown gate(s): {', '.join(unknown)}")
        return sorted(plan["gates"], key=lambda name: known[name])
    return [gate["name"]
            for gate in gate_manifest.select_tier(manifest, plan["selection"])]


def receipt_digest(plan, manifest):
    return {
        "name": plan["name"],
        "gates": expand(plan, manifest),
    }


def verify(plans, manifest):
    names = {gate["name"] for gate in manifest["gates"]}
    for plan in plans["plans"].values():
        if plan["gates"] is not None:
            missing = sorted(set(plan["gates"]) - names)
            if missing:
                raise ValueError(
                    f"plan {plan['name']}: unknown gate(s): "
                    + ", ".join(missing))
        expand(plan, manifest)
    return True


def main():
    parser = argparse.ArgumentParser(
        description="List, verify and expand immutable gate plans.")
    parser.add_argument("--plans", metavar="PATH",
                        help="plan manifest path (default: plans.toml)")
    parser.add_argument("command", nargs="?", default="list",
                        choices=("list", "check", "show"))
    parser.add_argument("name", nargs="?")
    args = parser.parse_args()
    try:
        plans = load(args.plans)
        manifest = gate_manifest.load()
        if manifest is None:
            raise RuntimeError("gates.toml missing")
        if args.command == "check":
            verify(plans, manifest)
            print(f"GATE_PLAN: PASS — {len(plans['plans'])} plan(s)")
            return 0
        if args.command == "show":
            if args.name not in plans["plans"]:
                raise ValueError(f"unknown plan: {args.name}")
            for name in expand(plans["plans"][args.name], manifest):
                print(name)
            return 0
        for name, plan in sorted(plans["plans"].items()):
            gates = expand(plan, manifest)
            print(f"{name:12s} strict={int(plan['strict'])} "
                  f"cache={int(plan['cache'])} gates={len(gates)} "
                  f"{plan['description']}")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"GATE_PLAN: FAIL: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
