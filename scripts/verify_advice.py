#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I271] report-only verification advice, modeled on
#   lean-bump-advice: classify changed surfaces, inspect the changed-gate plan
#   and local capability probes, and advise the next verification ladder step.
#   It never builds, runs gates, edits files, caps, baselines or receipts.
"""Advise which gX verification lanes to run for the current change/stage."""

import argparse
import json
from pathlib import Path
import shlex
import sys
from types import SimpleNamespace

import env_preview
import gate_capabilities
import gate_manifest
import gates


ROOT = Path(__file__).resolve().parents[1]
STAGES = ("edit", "commit", "push", "published", "release")
ADMISSION_PREREQS = ("compiler", "display", "proofs-checkout", "lake")
GATE_CONTEXT = {
    "edit": "local",
    "commit": "local",
    "push": "check",
    "published": "release",
    "release": "release",
}
VERIFICATION_INFRA = {
    "gates.toml", "plans.toml", "certificates.toml", "tools.toml", "Makefile",
    "scripts/gates.py", "scripts/gate_manifest.py", "scripts/gate_plan.py",
    "scripts/gate_capabilities.py", "scripts/gate_receipt.py",
    "scripts/audit_summary.py", "scripts/audit_cache.py",
    "scripts/evidence_capture.py", "scripts/evidence_stamp.py",
    "scripts/gate_redundancy_audit.py", "scripts/check_plan.py",
    "scripts/certify.py", "scripts/env_preview.py", "scripts/unit_result.py",
    "scripts/smoke_run.py", "scripts/verify_advice.py", "scripts/tool_index.py",
}
BUILD_COMPILER_PREFIXES = ("cmake/", "src/common/types/")
BUILD_COMPILER_FILES = {
    "CMakeLists.txt", "build.sh", "scripts/apply_raylib_patches.sh",
    "scripts/compiler_feature_check.py", "scripts/hardening_check.py",
    "scripts/reproducible_build_check.py", "scripts/release_archive.py",
    "scripts/release.py", "src/common/macros.h",
}
PLATFORM_PREFIXES = ("cmake/toolchains/", "modules/")
PLATFORM_FILES = {
    "build-mingw.sh", "scripts/module_exports.py", "scripts/mingw_module_check.py",
    "scripts/mingw_runtime_check.py", "scripts/mingw_scripting_check.py",
    "scripts/windows_portable.py", "scripts/windows_portable_check.py",
}
RENDERER_PREFIXES = ("src/renderer/", "src/rhi/", "src/backend/")
TOOLS_PREFIXES = ("src/tools/", "src/gui/")
ENGINE_PREFIXES = (
    "src/common/", "src/gxmath/", "src/physics/", "src/audio/",
    "src/scene/", "src/wrappers/", "src/module/", "src/game/",
    "src/console/", "src/scripting/",
)
ENGINE_FILES = {
    "src/main.c", "src/main.h", "src/main_loop.c", "src/main_load.c",
    "src/main_unload.c", "src/main_update.c", "src/main_parse.c",
    "src/main_tests.c", "src/settings.c", "src/settings.h",
    "src/input.c", "src/input.h", "src/camera.c", "src/camera.h",
    "src/audio.c", "src/audio.h",
}
RELEASE_PREFIXES = ("license/", "sbom/")
RELEASE_FILES = {
    "proofs.lock.json", ".lean_baseline", ".lean_budget.json",
    "profiles.toml", "version.txt", "VERSION",
}


def is_test_path(path):
    name = Path(path).name
    if path.startswith("scripts/test_") and path.endswith(".py"):
        return True
    if path.startswith("src/") and (
            name == "main_tests.c" or "_tests." in name
            or name.startswith("test_") or "/tests/" in "/" + path):
        return True
    return False


def classify_paths(paths):
    surfaces = set()
    for path in paths:
        name = Path(path).name
        if is_test_path(path):
            surfaces.add("tests")
            continue
        if path.startswith(RELEASE_PREFIXES) or path in RELEASE_FILES:
            surfaces.add("release-metadata")
            continue
        if path.startswith("docs/") or path.endswith(".md") or path in {
                "readme.txt", "CHANGELOG.md", "LICENSE", "LEGAL.md",
                "SUPPORT.md", "SECURITY.md", "CODE_OF_CONDUCT.md"}:
            surfaces.add("docs")
            continue
        if path in VERIFICATION_INFRA:
            surfaces.add("verification-infrastructure")
            continue
        if path in BUILD_COMPILER_FILES or path.startswith(
                BUILD_COMPILER_PREFIXES):
            surfaces.add("build-compiler")
            continue
        if path in PLATFORM_FILES or path.startswith(PLATFORM_PREFIXES):
            surfaces.add("platform-packaging")
            continue
        if path.startswith("resources/tools/") and path.endswith(".json"):
            surfaces.add("presets-schema")
            surfaces.add("resources")
            continue
        if name in ("schema.c", "schema.h") or path.startswith(
                "src/common/marshal/schema"):
            surfaces.add("presets-schema")
        if path.startswith("resources/shader/"):
            surfaces.add("shaders")
            surfaces.add("resources")
            continue
        if path.startswith("resources/"):
            surfaces.add("resources")
            continue
        if path.startswith(RENDERER_PREFIXES):
            surfaces.add("renderer-rhi")
            continue
        if path.startswith(TOOLS_PREFIXES):
            surfaces.add("tools-editor")
            continue
        if path.startswith(ENGINE_PREFIXES) or path in ENGINE_FILES:
            surfaces.add("engine-core")
            continue
        if path.startswith(RELEASE_PREFIXES) or path in RELEASE_FILES:
            surfaces.add("release-metadata")
            continue
        if path.startswith("scripts/") and (
                "schema" in name or "preset" in name):
            surfaces.add("presets-schema")
            surfaces.add("scripts")
            continue
        if path.startswith("scripts/"):
            surfaces.add("scripts")
            continue
        if name == "schema.c" or name == "schema.h":
            surfaces.add("presets-schema")
            continue
        surfaces.add("other")
    return sorted(surfaces)


def probe_results(names, capabilities=None):
    if capabilities is not None:
        return {name: dict(capabilities.get(name, {
            "name": name, "available": False,
            "detail": "not provided to adviser"})) for name in names}
    results = gate_capabilities.probe_all(list(names))
    return {item["name"]: item for item in results}


def gate_run_command(changed, context, tier):
    if context.get("mode") == "files":
        files = ",".join(context.get("files", []))
        return ("python3 scripts/gates.py run --tier %s --files %s "
                "--no-cache --jobs 1" % (tier, shlex.quote(files)))
    command = "python3 scripts/gates.py run --tier %s" % tier
    if context.get("reference"):
        command += " --changed " + shlex.quote(context["reference"])
    if context.get("untracked_policy") == "excluded":
        command += " --no-untracked"
    return command + " --no-cache --jobs 1"


def add_unique(values, items):
    for item in items:
        if item not in values:
            values.append(item)


def focused_test_commands(paths):
    tests = []
    for path in paths:
        if path.startswith("scripts/test_") and path.endswith(".py"):
            name = Path(path).name
            if name not in tests:
                tests.append(name)
    return ["python3 -m unittest discover -s scripts -p %s" % name
            for name in sorted(tests)]


def advise(manifest, changed, input_context, stage="commit", tier="quick",
           capabilities=None):
    if stage not in STAGES:
        raise ValueError("unknown stage: %s" % stage)
    if tier not in gate_manifest.TIERS:
        raise ValueError("unknown tier: %s" % tier)
    arguments = SimpleNamespace(tier=tier)
    selected = gate_manifest.plan(manifest, tier, changed)
    context = gates.plan_context(manifest, arguments, changed, selected,
                                 input_context)
    paths = list(changed) if changed is not None else []
    surfaces = classify_paths(paths)
    by_gate = {gate["name"]: gate for gate in manifest["gates"]}
    selected_requires = sorted({
        capability
        for item in selected
        for capability in by_gate.get(item["gate"], {}).get("requires", [])
    })
    needed = set(selected_requires)
    if stage in ("push", "published", "release"):
        needed.update(ADMISSION_PREREQS)
    capabilities = probe_results(sorted(needed), capabilities)
    blocked_gates = []
    skipped_gates = []
    for item in selected:
        meta = by_gate[item["gate"]]
        status, reason = env_preview.gate_capability_status(
            meta, capabilities, context=GATE_CONTEXT[stage])
        if status == "BLOCKED":
            blocked_gates.append("%s (%s)" % (item["gate"], reason))
        elif status == "SKIP":
            skipped_gates.append("%s (%s)" % (item["gate"], reason))
    missing_prereqs = []
    if stage in ("push", "published", "release"):
        for name in ADMISSION_PREREQS:
            item = capabilities.get(name, {})
            if not item.get("available", False):
                missing_prereqs.append("%s (%s)" % (
                    name, item.get("detail", "unavailable")))
    non_doc = [surface for surface in surfaces if surface != "docs"]
    if not paths:
        decision = "no-op"
        reason = "no changed paths selected; nothing to verify"
    elif not non_doc:
        decision = "docs-review"
        reason = "docs-only change; review links, facts and generated docs"
    elif stage == "release":
        decision = "full-matrix"
        reason = "release-stage evidence requires clean full-matrix evidence"
    elif stage == "published":
        decision = "full-matrix"
        reason = "post-publish mainline baseline; run check-all on clean HEAD"
    elif stage == "push":
        decision = "admission"
        reason = "final candidate before push/admission"
    elif set(non_doc) <= {"tests", "scripts"}:
        decision = "focused"
        reason = "scripts/tests-only change; run focused checks"
    else:
        decision = "integration"
        reason = "code/asset/build change; build, focused checks and check-fast"
    commands = []
    escalation = []
    cautions = []
    if decision == "docs-review":
        add_unique(commands, [
            "python3 scripts/comment_audit_check.py",
            "python3 scripts/common_sense_check.py",
        ])
        if "docs/tools.md" in paths or "tools.toml" in paths:
            add_unique(commands, ["make tools-check"])
        cautions.append(
            "docs-only changes do not waive repository contribution/admission "
            "requirements; no behavioral gates were selected")
    else:
        if set(non_doc) - {"tests", "scripts"}:
            add_unique(commands, ["./build.sh", "./build/gX_build --test-only"])
        add_unique(commands, focused_test_commands(paths))
        if "verification-infrastructure" in surfaces:
            add_unique(commands, ["make gates-check", "make check-plan-check"])
            if "plans.toml" in paths:
                add_unique(commands, ["make gate-plan-check"])
            if any(path in paths for path in (
                    "certificates.toml", "scripts/certify.py",
                    "scripts/gate_receipt.py", "scripts/evidence_capture.py")
                    or path.startswith("scripts/test_certify")
                    or path.startswith("scripts/test_gate_receipt")):
                add_unique(commands, ["make certify-check"])
            if "tools.toml" in paths or "scripts/tool_index.py" in paths:
                add_unique(commands, ["make tools-check"])
        if "build-compiler" in surfaces:
            add_unique(commands, ["make compiler-check", "make clang-check"])
            if any(path.startswith(("cmake/",)) or path == "CMakeLists.txt"
                   for path in paths):
                add_unique(commands, ["make check-kernel-cpu"])
        if "platform-packaging" in surfaces:
            add_unique(commands, ["make mingw-check",
                                  "make windows-portable-check"])
        if "shaders" in surfaces:
            add_unique(commands, ["make shader-inventory-check"])
        if "resources" in surfaces:
            add_unique(commands, ["make provenance-check"])
        if "presets-schema" in surfaces:
            add_unique(commands, ["make gfx-preset-external-check",
                                  "make gfx-preset-overwrite-check"])
        if selected and decision != "full-matrix":
            add_unique(commands, [gate_run_command(changed, context, tier)])
        if decision == "focused":
            if stage == "commit":
                add_unique(commands, ["make check-fast"])
            add_unique(escalation, ["make check-fast", "make check"])
        elif decision == "integration":
            if stage == "commit":
                add_unique(commands, ["make check-fast"])
            add_unique(escalation, ["make check-fast", "make check"])
        elif decision == "admission":
            add_unique(commands, ["make check"])
            add_unique(escalation, [
                "make check-all (only when full-matrix evidence is required)"])
            add_unique(cautions, [
                "make check covers the admission plan; run any affected gates "
                "outside that plan explicitly (see the planned gate run above)"])
        elif decision == "full-matrix":
            add_unique(commands, [
                "make check-all",
                "make receipt-check RECEIPT=build/receipts/check-all.json",
            ])
        if "docs" in surfaces:
            add_unique(commands, ["python3 scripts/comment_audit_check.py"])
    if decision not in ("no-op", "docs-review") and not selected:
        cautions.append(
            "no affected gates were selected (no-op); exit 0 is not "
            "verification evidence")
    if context.get("note"):
        add_unique(cautions, [context["note"]])
    if context.get("mode") == "changed":
        if context.get("untracked_policy") == "excluded":
            add_unique(cautions, [
                "untracked paths are excluded; use CHECK_CHANGED_UNTRACKED=1 "
                "or --files for new files"])
        elif context.get("untracked_policy") == "included":
            add_unique(cautions, [
                "untracked paths are included; unrelated local files may "
                "expand the selection"])
    if context.get("expansion") in ("shared harness", "unmapped build input"):
        add_unique(cautions, [
            "selection expanded conservatively by %s; the selected gate list "
            "may span the whole tier" % context["expansion"]])
    if blocked_gates:
        add_unique(cautions, [
            "predicted BLOCKED gate(s): " + "; ".join(blocked_gates[:6])])
    if skipped_gates:
        add_unique(cautions, [
            "predicted SKIP gate(s) (not PASS): " + "; ".join(
                skipped_gates[:6])])
    if missing_prereqs and decision in ("admission", "full-matrix"):
        add_unique(cautions, [
            "admission/full-matrix prerequisites missing: "
            + "; ".join(missing_prereqs)
            + "; do not claim make check/check-all — run check-fast/focused "
            "and report blocked"])
    if "verification-infrastructure" in surfaces:
        add_unique(cautions, [
            "verification infrastructure changed: advice/preview is not "
            "evidence; execute affected contracts and the affected real lane; "
            "validate receipts"])
    if "resources" in surfaces:
        add_unique(cautions, [
            "resource/shader change: ensure license/provenance entries and "
            "the generated shader inventory are current"])
    if "build-compiler" in surfaces:
        add_unique(cautions, [
            "compiler/CMake change: consider hardening-check, check-kernel-cpu, "
            "reproducible-check or mingw-check for the affected configurations"])
    if stage in ("published", "release") and decision == "full-matrix":
        add_unique(cautions, [
            "run check-all on a clean intended revision; the receipt binds the "
            "revision/binary/manifest and check-all is matrix evidence, not "
            "certification"])
    if stage in ("published", "release"):
        add_unique(cautions, [
            "certification class evidence (e.g. proofs-full/math-check for "
            "silver; packaging/platform/owner evidence per class) remains "
            "separate from check-all"])
    if stage in ("edit", "commit") and decision not in ("no-op", "docs-review"):
        add_unique(cautions, [
            "make check-changed is not a cheap preview: it runs all of "
            "check-cpu before planning; use plan-changed/verify-advice first"])
    return {
        "schema": 1,
        "report_only": True,
        "stage": stage,
        "decision": decision,
        "reason": reason,
        "tier": tier,
        "context": context,
        "surfaces": surfaces,
        "selected": selected,
        "selected_count": len(selected),
        "requires": selected_requires,
        "capability_status": {
            "blocked": blocked_gates,
            "skipped": skipped_gates,
            "missing_prerequisites": missing_prereqs,
        },
        "capabilities": [capabilities[name] for name in sorted(needed)],
        "commands": commands,
        "escalation": escalation,
        "cautions": cautions,
    }


def format_context(context):
    parts = [
        "mode=%s" % context.get("mode", "?"),
        "paths=%s" % context.get("path_count", 0),
        "untracked=%s" % context.get("untracked_policy", "?"),
        "tier=%s" % context.get("tier", "?"),
        "selected=%s" % context.get("selected_count", 0),
    ]
    if context.get("reference"):
        parts.append("ref=%s" % context["reference"])
    if context.get("base"):
        parts.append("base=%s" % context["base"][:12])
    if context.get("head"):
        parts.append("head=%s" % context["head"][:12])
    if context.get("requires"):
        parts.append("requires=%s" % ",".join(context["requires"]))
    if context.get("expansion"):
        parts.append("expansion=%s" % context["expansion"])
    if context.get("empty_reason"):
        parts.append("reason=%s" % context["empty_reason"])
    return " ".join(parts)


def print_report(result):
    print("VERIFY_ADVICE: report only; no build, gates, files or receipts were changed")
    print("  decision   %s (%s)" % (result["decision"], result["reason"]))
    print("  stage      %s  tier=%s" % (result["stage"], result["tier"]))
    print("  context    " + format_context(result["context"]))
    print("  surfaces   " + (", ".join(result["surfaces"]) or "none"))
    gates_text = ", ".join(item["gate"] for item in result["selected"][:10])
    if result["selected_count"] > 10:
        gates_text += ", ... (+%d)" % (result["selected_count"] - 10)
    print("  gates      %d selected%s" % (
        result["selected_count"], (": " + gates_text) if gates_text else ""))
    caps = result.get("capabilities", [])
    if caps:
        print("  capabilities " + "; ".join(
            "%s=%s" % (item["name"],
                       "yes" if item.get("available") else "no")
            for item in caps))
    if result["commands"]:
        print("  recommended:")
        for command in result["commands"]:
            print("    " + command)
    if result["escalation"]:
        print("  escalation:")
        for command in result["escalation"]:
            print("    " + command)
    for caution in result["cautions"]:
        print("  caution: " + caution)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=STAGES, default="commit")
    parser.add_argument("--tier", choices=gate_manifest.TIERS, default="quick")
    parser.add_argument("--base", default="HEAD")
    parser.add_argument("--files", metavar="PATHS",
                        help="comma-separated changed paths (skips git diff)")
    parser.add_argument("--no-untracked", action="store_true")
    parser.add_argument("--manifest", help="manifest path (default: gates.toml)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = gate_manifest.load(args.manifest)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"VERIFY_ADVICE: manifest error: {error}", file=sys.stderr)
        return 2
    if manifest is None:
        print("VERIFY_ADVICE: manifest missing: %s"
              % (args.manifest or gate_manifest.MANIFEST_PATH),
              file=sys.stderr)
        return 2
    try:
        changed, input_context = gates.plan_input(SimpleNamespace(
            files=args.files,
            changed=None if args.files is not None else args.base,
            no_untracked=args.no_untracked))
        result = advise(manifest, changed, input_context, stage=args.stage,
                        tier=args.tier)
    except (RuntimeError, ValueError) as error:
        print(f"VERIFY_ADVICE: FAIL — {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_report(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
