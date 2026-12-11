#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I204 — report-only profile/capability inventory and Default artifact
#   identity. The checker validates the manifest against the tree and the
#   Release build metadata; it never edits caps, baselines or defaults.
"""Validate the build-profile capability inventory and artifact identity."""

import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TIERS = {"core", "optional-authoring", "optional-diagnostics",
         "optional-demo", "test"}
BUILD_TYPES = {"Debug", "Release", "RelWithDebInfo", "MinSizeRel"}
PROFILE_ORDER = ("default", "core", "development")
REVISION_RE = re.compile(r"^[0-9a-f]{7,40}(-dirty)?$")


class ProfileError(RuntimeError):
    pass


def load_manifest(path):
    with Path(path).open("rb") as handle:
        return tomllib.load(handle)


def parse_cache(text):
    values = {}
    for line in text.splitlines():
        if not line or line.startswith("//") or "=" not in line:
            continue
        key_type, value = line.split("=", 1)
        key = key_type.split(":", 1)[0]
        values[key] = value
    return values


def parse_gates(text):
    return set(re.findall(r"^\[gate\.([A-Za-z0-9_.-]+)\]", text, re.M))


def parse_make_targets(text):
    targets = set(re.findall(r"^([A-Za-z0-9_.-]+):", text, re.M))
    return {target for target in targets if not target.startswith(".")}


def parse_cmake_targets(text):
    project = re.search(r"^project\(([A-Za-z0-9_]+)", text, re.M)
    project_name = project.group(1) if project else ""
    targets = set(re.findall(
        r"add_(?:executable|library|custom_target)\(\s*([A-Za-z0-9_.${}-]+)",
        text))
    if "${PROJECT_NAME}" in targets and project_name:
        targets.discard("${PROJECT_NAME}")
        targets.add(project_name)
    return targets


def parse_entry_points(text):
    return {"--" + name
            for name in re.findall(r'\{"([a-z0-9-]+)"', text)}


def _profile_names(manifest):
    return set(manifest.get("profile", {}))


def _capabilities(manifest):
    return manifest.get("capability", {})


def _check_paths(root, capability, key, errors):
    values = capability.get(key, [])
    if not isinstance(values, list):
        errors.append(f"{capability['id']}: {key} must be a list")
        return 0
    for value in values:
        if not isinstance(value, str) or not value:
            errors.append(f"{capability['id']}: empty {key} entry")
            continue
        path = root / value
        if not path.exists():
            errors.append(f"{capability['id']}: missing {key} path {value}")
    return len(values)


def check_manifest(root, manifest):
    errors = []
    stats = {"profiles": 0, "capabilities": 0, "core": 0,
             "optional": 0, "test": 0, "sources": 0,
             "resources": 0}
    if manifest.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    profiles = manifest.get("profile", {})
    capabilities = manifest.get("capability", {})
    if not isinstance(profiles, dict) or not profiles:
        errors.append("at least one [profile.*] is required")
    if not isinstance(capabilities, dict) or not capabilities:
        errors.append("at least one [capability.*] is required")
    for name in ("default", "core"):
        if name not in profiles:
            errors.append(f"missing required profile {name}")
    stats["profiles"] = len(profiles)

    for name, profile in profiles.items():
        if not isinstance(profile, dict):
            errors.append(f"profile {name}: must be a table")
            continue
        if profile.get("gx_profile") != name:
            errors.append(
                f"profile {name}: gx_profile must be {name}")
        if profile.get("build_type") not in BUILD_TYPES:
            errors.append(
                f"profile {name}: invalid build_type "
                f"{profile.get('build_type')}")
        if not isinstance(profile.get("lean_release"), bool):
            errors.append(f"profile {name}: lean_release must be boolean")
        build_dir = profile.get("build_dir")
        if not isinstance(build_dir, str) or not build_dir:
            errors.append(f"profile {name}: build_dir is required")
        for key in ("payload_cap", "bss_cap"):
            value = profile.get(key)
            if value is not None and (not isinstance(value, int) or value <= 0):
                errors.append(f"profile {name}: {key} must be positive")

    gate_ids = parse_gates((root / "gates.toml").read_text())
    make_targets = parse_make_targets((root / "Makefile").read_text())
    cmake_targets = parse_cmake_targets((root / "CMakeLists.txt").read_text())
    entry_points = parse_entry_points(
        (root / "src/main_parse.c").read_text())
    known_witnesses = gate_ids | make_targets

    for name, capability in capabilities.items():
        if not isinstance(capability, dict):
            errors.append(f"capability {name}: must be a table")
            continue
        capability = dict(capability)
        capability["id"] = name
        tier = capability.get("tier")
        if tier not in TIERS:
            errors.append(f"{name}: invalid tier {tier}")
        selected = capability.get("profiles", [])
        if not isinstance(selected, list) or not selected:
            errors.append(f"{name}: profiles must be a non-empty list")
            selected = []
        unknown = set(selected) - set(profiles)
        if unknown:
            errors.append(f"{name}: unknown profiles {sorted(unknown)}")
        if tier == "core":
            if "core" not in selected:
                errors.append(f"{name}: core tier must include core")
        else:
            if "core" in selected:
                errors.append(f"{name}: optional tier must not include core")
            if tier == "test" and "default" in selected:
                errors.append(f"{name}: test tier must not include default")
        for profile_name in ("default", "core"):
            if profile_name in profiles and tier == "core" \
                    and profile_name not in selected:
                errors.append(
                    f"{name}: core tier missing from {profile_name}")
        requires = capability.get("requires", [])
        if not isinstance(requires, list):
            errors.append(f"{name}: requires must be a list")
            requires = []
        for dependency in requires:
            if dependency == name:
                errors.append(f"{name}: requires itself")
            elif dependency not in capabilities:
                errors.append(f"{name}: unknown requirement {dependency}")
        stats["sources"] += _check_paths(root, capability, "sources", errors)
        stats["resources"] += _check_paths(
            root, capability, "resource_paths", errors)
        for target in capability.get("cmake_targets", []):
            if target not in cmake_targets:
                errors.append(f"{name}: unknown cmake target {target}")
        for entry in capability.get("entry_points", []):
            if entry not in entry_points:
                errors.append(f"{name}: unknown entry point {entry}")
        for witness in capability.get("witnesses", []):
            if witness not in known_witnesses:
                errors.append(f"{name}: unknown witness {witness}")
        stats["capabilities"] += 1
        if tier == "core":
            stats["core"] += 1
        elif tier == "test":
            stats["test"] += 1
        else:
            stats["optional"] += 1

    # Dependency cycles are a manifest bug, not a build order hint.
    visiting = set()
    visited = set()

    def visit(name):
        if name in visited:
            return
        if name in visiting:
            errors.append(f"capability dependency cycle at {name}")
            return
        visiting.add(name)
        for dependency in capabilities.get(name, {}).get("requires", []):
            if dependency in capabilities:
                visit(dependency)
        visiting.discard(name)
        visited.add(name)

    for name in capabilities:
        visit(name)
    return errors, stats


def validate_artifact_metadata(profile, cache, header_profile,
                               header_revision, flags, binary_text, head):
    errors = []
    expected = profile.get("gx_profile", "")
    if cache.get("GX_PROFILE") != expected:
        errors.append(
            f"CMake cache GX_PROFILE={cache.get('GX_PROFILE')} "
            f"does not match {expected}")
    if cache.get("CMAKE_BUILD_TYPE") != profile.get("build_type"):
        errors.append(
            f"CMake cache CMAKE_BUILD_TYPE={cache.get('CMAKE_BUILD_TYPE')} "
            f"does not match {profile.get('build_type')}")
    if header_profile != expected:
        errors.append(
            f"build header profile {header_profile} does not match {expected}")
    if profile.get("lean_release"):
        if "-DGX_LEAN_RELEASE=1" not in flags:
            errors.append("Lean release flag missing from build flags")
        if not re.search(r"-DGX_PROFILE=(?:\\?[\"'])?%s(?:\\?[\"'])?"
                         % re.escape(expected), flags):
            errors.append(
                f"build flags do not define GX_PROFILE={expected}")
    if not REVISION_RE.match(header_revision or ""):
        errors.append(f"invalid build revision {header_revision}")
    elif head and header_revision not in (head, head + "-dirty"):
        errors.append(
            f"artifact revision {header_revision} does not match HEAD {head}; "
            "rebuild the Release artifact")
    if header_revision and header_revision not in (binary_text or ""):
        errors.append("binary does not contain the build-header revision")
    return errors


def check_artifact(root, profile, build_dir=None, binary=None):
    errors = []
    build_dir = Path(build_dir) if build_dir else root / profile["build_dir"]
    cache_path = build_dir / "CMakeCache.txt"
    flags_path = build_dir / "CMakeFiles/gX_build.dir/flags.make"
    header_path = build_dir / "generated/gx_build_info.h"
    binary_path = Path(binary) if binary else build_dir / "gX_build"
    for path in (cache_path, flags_path, header_path, binary_path):
        if not path.is_file():
            errors.append(f"missing artifact file {path}")
    if errors:
        return errors, {}
    cache = parse_cache(cache_path.read_text())
    flags = flags_path.read_text()
    header = header_path.read_text()
    profile_match = re.search(
        r'#define GX_BUILD_PROFILE "([^"]*)"', header)
    revision_match = re.search(
        r'#define GX_BUILD_REVISION "([^"]*)"', header)
    header_profile = profile_match.group(1) if profile_match else ""
    header_revision = revision_match.group(1) if revision_match else ""
    strings = subprocess.run(
        ["strings", "-a", str(binary_path)], capture_output=True, text=True,
        check=False)
    if strings.returncode != 0:
        errors.append(f"strings failed on {binary_path}")
        binary_text = ""
    else:
        binary_text = strings.stdout
    head = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--short=12", "HEAD"],
        capture_output=True, text=True, check=False)
    head_revision = head.stdout.strip() if head.returncode == 0 else ""
    errors.extend(validate_artifact_metadata(
        profile, cache, header_profile, header_revision, flags,
        binary_text, head_revision))
    info = {
        "build_dir": str(build_dir),
        "binary": str(binary_path),
        "profile": header_profile,
        "revision": header_revision,
        "head": head_revision,
        "cache_profile": cache.get("GX_PROFILE"),
    }
    return errors, info


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=ROOT / "profiles.toml")
    parser.add_argument("--profile", default="default")
    parser.add_argument("--build-dir", type=Path)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--no-artifact", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
        errors, stats = check_manifest(args.root, manifest)
        profile = manifest.get("profile", {}).get(args.profile)
        if profile is None:
            errors.append(f"unknown profile {args.profile}")
        artifact = {}
        if not args.no_artifact and profile is not None:
            artifact_errors, artifact = check_artifact(
                args.root, profile, args.build_dir, args.binary)
            errors.extend(artifact_errors)
        if args.json:
            print(json.dumps({
                "status": "fail" if errors else "pass",
                "profile": args.profile,
                "stats": stats,
                "artifact": artifact,
                "errors": errors,
            }, indent=2))
        elif errors:
            for error in errors:
                print(f"LEAN_PROFILE_CHECK: FAIL — {error}", file=sys.stderr)
        else:
            print(
                "LEAN_PROFILE_CHECK: PASS "
                f"profile={args.profile} "
                f"capabilities={stats['capabilities']} "
                f"core={stats['core']} optional={stats['optional']} "
                f"test={stats['test']} sources={stats['sources']} "
                f"resources={stats['resources']} "
                f"build={artifact.get('build_dir', 'manifest-only')} "
                f"revision={artifact.get('revision', 'n/a')}")
        return 1 if errors else 0
    except (OSError, ValueError, tomllib.TOMLDecodeError) as error:
        print(f"LEAN_PROFILE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
