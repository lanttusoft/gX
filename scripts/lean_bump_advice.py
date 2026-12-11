#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I203 — report-only lean bump advice. It reads the existing lean gate,
#   baseline and budget, classifies the change tier and recommends
#   fit/reclaim/profile/bump-candidate. It never edits caps or the baseline.
"""Advise whether a lean payload change should reclaim, move to an optional
profile, or become a reviewed cap-bump candidate."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / ".lean_baseline"
BUDGET = ROOT / ".lean_budget.json"
PLAN_RESERVE = 32768
TIERS = ("core", "optional-authoring", "optional-diagnostics", "test",
         "unknown")


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise RuntimeError(f"{path}: {error}")


def baseline_image(baseline):
    if "image_bytes" in baseline:
        return int(baseline["image_bytes"])
    if all(key in baseline for key in ("text_bytes", "rodata_bytes",
                                       "data_bytes")):
        return (int(baseline["text_bytes"]) + int(baseline["rodata_bytes"])
                + int(baseline["data_bytes"]))
    raise RuntimeError("baseline has no payload fields")


def run_json(command):
    result = subprocess.run(command, capture_output=True, text=True,
                            check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"{' '.join(map(str, command))}: {detail}")
    try:
        return json.loads(result.stdout)
    except ValueError as error:
        raise RuntimeError(
            f"{' '.join(map(str, command))}: invalid JSON ({error})")


def lean_metrics(binary):
    return run_json([str(ROOT / "scripts/lean_gate.sh"), str(binary),
                     "--json"])


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def payload_audit(binary, semantic):
    command = [sys.executable, str(ROOT / "scripts/payload_audit.py"),
               "--binary", str(binary), "--json"]
    if semantic:
        command.append("--semantic")
    return run_json(command)


def advise(current, baseline, cap, current_bss, baseline_bss, bss_cap,
           tier, reserve=PLAN_RESERVE):
    if tier not in TIERS:
        raise ValueError(f"unknown tier: {tier}")
    headroom = cap - current
    bss_headroom = bss_cap - current_bss
    delta = current - baseline
    bss_delta = current_bss - baseline_bss
    if headroom < 0 or bss_headroom < 0:
        decision = "over-cap"
        reason = "payload or BSS exceeds a hard cap"
    elif delta <= 0 and headroom >= reserve:
        decision = "fit"
        reason = "change fits and the planning reserve is intact"
    elif delta <= 0:
        decision = "reclaim"
        reason = "payload shrank but the planning reserve is still low"
    elif tier in ("optional-authoring", "optional-diagnostics"):
        decision = "profile"
        reason = "optional capability belongs in the optional profile"
    elif tier == "test":
        decision = "profile"
        reason = "test code belongs in the development profile"
    elif headroom < reserve:
        decision = "reclaim"
        reason = "planning reserve is below 32 KiB"
    elif tier == "core" and delta > 0:
        decision = "bump-candidate"
        reason = "permanent core capability with no automatic reclaim"
    elif delta > 0:
        decision = "classify"
        reason = "positive delta has no core/optional classification"
    else:
        decision = "reclaim"
        reason = "payload shrank but the planning reserve is still low"
    return {
        "decision": decision,
        "reason": reason,
        "tier": tier,
        "payload": current,
        "baseline": baseline,
        "delta": delta,
        "cap": cap,
        "headroom": headroom,
        "bss": current_bss,
        "bss_baseline": baseline_bss,
        "bss_delta": bss_delta,
        "bss_cap": bss_cap,
        "bss_headroom": bss_headroom,
        "reserve": reserve,
    }


def rationale_draft(result, change, commit, binary_sha, alternatives):
    return (
        f"2026-12-11 reviewed bump: +{max(result['delta'], 0)} B payload / "
        f"+{max(result['bss_delta'], 0)} B BSS for {change}. Measured Release "
        f"{result['payload']} payload / {result['bss']} BSS "
        f"(base {result['baseline']}); cap {result['cap']} leaves "
        f"{result['headroom']} B headroom. Reclaim/profile alternatives "
        f"checked: {alternatives}. Binary {binary_sha}; commit {commit}. "
        "The stored baseline is unchanged."
    )


def semantic_summary(audit):
    semantic = audit.get("semantic", {})
    symbols = semantic.get("named_symbols", {})
    strings = semantic.get("strings", {})
    classes = strings.get("classes", {})
    top = audit.get("top_objects_by_named_symbol_bytes", [])[:5]
    return {
        "code": symbols.get("code", 0),
        "code_unnamed": symbols.get("code_unnamed", 0),
        "rodata": symbols.get("rodata", 0),
        "rodata_unnamed": symbols.get("rodata_unnamed", 0),
        "strings": strings.get("bytes", 0),
        "string_classes": {key: value.get("bytes", 0)
                           for key, value in classes.items()},
        "top_objects": top,
    }


def report(binary, tier, change, commit, semantic):
    baseline = read_json(BASELINE)
    budget = read_json(BUDGET)
    metrics = lean_metrics(binary)
    audit = payload_audit(binary, semantic)
    current = int(metrics["image_bytes"])
    current_bss = int(metrics["bss_bytes"])
    base = baseline_image(baseline)
    base_bss = int(baseline["bss_bytes"])
    result = advise(current, base, int(budget["image_max_bytes"]),
                    current_bss, base_bss, int(budget["bss_max_bytes"]),
                    tier)
    result.update({
        "binary": str(binary),
        "binary_sha256": sha256(binary),
        "commit": commit,
        "change": change,
        "semantic": semantic_summary(audit) if semantic else None,
        "rationale": None,
    })
    if result["decision"] == "bump-candidate":
        result["rationale"] = rationale_draft(
            result, change, commit, result["binary_sha256"],
            "reclaim candidates and the optional-profile split")
    return result


def print_report(result):
    print("LEAN_BUMP_ADVICE: report only; no caps or baseline were changed")
    print(f"  decision   {result['decision']} ({result['reason']})")
    print(f"  tier       {result['tier']}")
    print(f"  payload    {result['payload']:,} / {result['cap']:,} "
          f"(headroom {result['headroom']:,}; reserve {result['reserve']:,})")
    print(f"  baseline   {result['baseline']:,} (delta {result['delta']:+,})")
    print(f"  bss        {result['bss']:,} / {result['bss_cap']:,} "
          f"(headroom {result['bss_headroom']:,}; delta {result['bss_delta']:+,})")
    semantic = result.get("semantic")
    if semantic:
        print(f"  semantic   code {semantic['code']:,} + unnamed "
              f"{semantic['code_unnamed']:,}; rodata "
              f"{semantic['rodata']:,} + unnamed "
              f"{semantic['rodata_unnamed']:,}; strings "
              f"{semantic['strings']:,}")
        for item in semantic["top_objects"]:
            print(f"    {item.get('named_symbol_bytes', 0):>8,}  "
                  f"{item.get('object', '?')}")
    if result.get("rationale"):
        print("  bump draft (review required, not written):")
        print(f"    {result['rationale']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path,
                        default=ROOT / "build/release/gX_build")
    parser.add_argument("--tier", choices=TIERS, default="unknown")
    parser.add_argument("--change", default="the current change")
    parser.add_argument("--commit", default="working tree")
    parser.add_argument("--semantic", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    binary = args.binary.resolve()
    if not binary.is_file():
        print(f"LEAN_BUMP_ADVICE: missing Release binary {binary}; "
              "run `make release` first", file=sys.stderr)
        return 2
    try:
        result = report(binary, args.tier, args.change, args.commit,
                        args.semantic)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"LEAN_BUMP_ADVICE: FAIL — {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_report(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
