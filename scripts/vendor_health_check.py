#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I276] vendor health audit (Astra hardening A5): checks the
#   vendored dependency manifest, version headers, licenses, SBOM/NOTICE sync,
#   scope coverage, raylib patch hashes/applied state and lock integrity.
"""Check vendored dependency health, provenance and patch integrity."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = "vendor.toml"
LOCK = "vendor.lock.json"
SBOM = "sbom/gX.spdx.json"
NOTICE = "license/NOTICE.md"
TREE_DIGEST_PREFIX = b"gx-vendor-tree-v1\0"


def read_contract(path):
    with Path(path).open("rb") as handle:
        return tomllib.load(handle)


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def expand_paths(root, entries):
    root = Path(root)
    files = set()
    for entry in entries:
        path = root / entry
        if path.is_file():
            files.add(Path(entry).as_posix())
        elif path.is_dir():
            for current, dirs, names in os.walk(path, followlinks=False):
                dirs[:] = sorted(name for name in dirs if name != ".git")
                for name in sorted(names):
                    candidate = Path(current) / name
                    if candidate.is_file():
                        files.add(candidate.relative_to(root).as_posix())
        else:
            raise ValueError(f"vendor path missing: {entry}")
    return sorted(files)


def tree_digest(root, relative_files):
    root = Path(root)
    digest = hashlib.sha256()
    digest.update(TREE_DIGEST_PREFIX)
    total = 0
    for relative in sorted(relative_files):
        data = (root / relative).read_bytes()
        total += len(data)
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\0")
        digest.update(data)
    return {
        "files": len(relative_files),
        "bytes": total,
        "sha256": digest.hexdigest(),
    }


def scope_files(root, dirs):
    root = Path(root)
    files = set()
    for entry in dirs:
        path = root / entry
        if not path.is_dir():
            raise ValueError(f"vendor scope directory missing: {entry}")
        for current, subdirs, names in os.walk(path, followlinks=False):
            subdirs[:] = sorted(name for name in subdirs if name != ".git")
            for name in sorted(names):
                candidate = Path(current) / name
                if candidate.is_file():
                    files.add(candidate.relative_to(root).as_posix())
    return sorted(files)


def coverage_findings(all_files, covered_files):
    findings = []
    all_set = set(all_files)
    covered = set(covered_files)
    for path in sorted(all_set - covered):
        findings.append(f"vendor scope file not declared: {path}")
    for path in sorted(covered - all_set):
        findings.append(f"declared file outside scope: {path}")
    return findings


def patch_findings(root, contract, verify_patches=True, patch_runner=None):
    findings = []
    root = Path(root)
    patches = contract.get("patches", {})
    entries = list(patches.get("paths", []))
    target = patches.get("target", "")
    state = patches.get("state", "")
    if state != "applied":
        findings.append(f"unsupported patch state: {state!r}")
    target_dir = root / target if target else None
    if not target_dir or not target_dir.is_dir():
        findings.append(f"patch target directory missing: {target}")
    actual = sorted(
        path.relative_to(root).as_posix()
        for path in (root / "patches").rglob("*.patch")
    ) if (root / "patches").is_dir() else []
    for path in sorted(set(actual) - set(entries)):
        findings.append(f"patch file not declared: {path}")
    for path in sorted(set(entries) - set(actual)):
        findings.append(f"declared patch file missing: {path}")
    if verify_patches and entries and target_dir and target_dir.is_dir():
        runner = patch_runner or subprocess.run
        for path in entries:
            if not (root / path).is_file():
                continue
            command = [
                "git", "-C", str(root), "apply",
                f"--directory={target}", "--reverse", "--check", path,
            ]
            try:
                result = runner(
                    command, cwd=root, text=True,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            except (OSError, subprocess.SubprocessError) as error:
                findings.append(f"patch check unavailable for {path}: {error}")
                continue
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "").strip()
                if len(detail) > 300:
                    detail = detail[:300] + "..."
                findings.append(
                    f"patch not applied cleanly: {path}"
                    + (f" ({detail})" if detail else ""))
    return findings


def component_findings(root, contract, component_id, component, sbom, notice):
    root = Path(root)
    findings = []
    label = f"{component_id}:"
    for field in ("name", "kind", "version", "paths", "license",
                  "license_file", "upstream", "sbom_package",
                  "notice_token"):
        if not component.get(field):
            findings.append(f"{label} missing field {field}")
    license_file = component.get("license_file")
    if license_file and not (root / license_file).is_file():
        findings.append(f"{label} license file missing: {license_file}")
    source = component.get("version_source")
    pattern = component.get("version_pattern")
    if source:
        source_path = root / source
        if not source_path.is_file():
            findings.append(f"{label} version source missing: {source}")
        elif not pattern:
            findings.append(f"{label} version_pattern missing")
        else:
            match = re.search(pattern, source_path.read_text(
                encoding="utf-8", errors="replace"))
            if not match:
                findings.append(f"{label} version pattern not found in {source}")
            elif match.group(1) != component.get("version"):
                findings.append(
                    f"{label} version mismatch: manifest "
                    f"{component.get('version')!r} vs source "
                    f"{match.group(1)!r}")
    token = component.get("notice_token")
    if token and token not in notice:
        findings.append(f"{label} NOTICE token missing: {token}")
    package_name = component.get("sbom_package")
    package = sbom.get(package_name) if package_name else None
    if package_name and package is None:
        findings.append(f"{label} SBOM package missing: {package_name}")
    elif package is not None:
        expected_version = component.get("sbom_version",
                                         component.get("version"))
        if package.get("versionInfo") != expected_version:
            findings.append(
                f"{label} SBOM version mismatch: {package.get('versionInfo')!r}"
                f" vs {expected_version!r}")
        expected_license = component.get("license")
        if package.get("licenseDeclared") != expected_license:
            findings.append(
                f"{label} SBOM license mismatch: "
                f"{package.get('licenseDeclared')!r} vs {expected_license!r}")
    return findings


def compute_lock(root, contract):
    root = Path(root)
    components = {}
    for component_id, component in sorted(
            contract.get("components", {}).items()):
        files = expand_paths(root, component.get("paths", []))
        if not files:
            raise ValueError(f"component has no files: {component_id}")
        components[component_id] = tree_digest(root, files)
    patches = {}
    for patch in sorted(contract.get("patches", {}).get("paths", [])):
        path = root / patch
        if not path.is_file():
            raise ValueError(f"patch file missing: {patch}")
        patches[patch] = {
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
    return {
        "schema_version": 1,
        "contract": CONTRACT,
        "components": components,
        "patches": patches,
    }


def render_lock(lock):
    return json.dumps(lock, indent=2, sort_keys=True) + "\n"


def verify(root=ROOT, contract_path=None, lock_path=None,
           verify_patches=True, patch_runner=None):
    root = Path(root)
    contract_path = Path(contract_path) if contract_path else root / CONTRACT
    lock_path = Path(lock_path) if lock_path else root / LOCK
    findings = []
    try:
        contract = read_contract(contract_path)
    except (OSError, tomllib.TOMLDecodeError, ValueError) as error:
        return [f"cannot read vendor contract: {error}"], {}
    if contract.get("schema_version") != 1:
        findings.append("vendor.toml schema_version must be 1")
    if not contract.get("components"):
        findings.append("vendor.toml has no components")
    if not contract.get("scope", {}).get("dirs"):
        findings.append("vendor.toml has no scope dirs")

    try:
        all_files = scope_files(root, contract.get("scope", {}).get("dirs", []))
    except (OSError, ValueError) as error:
        findings.append(str(error))
        all_files = []
    covered = []
    component_files = {}
    for component_id, component in sorted(
            contract.get("components", {}).items()):
        try:
            files = expand_paths(root, component.get("paths", []))
        except (OSError, ValueError) as error:
            findings.append(f"{component_id}: {error}")
            continue
        component_files[component_id] = files
        covered.extend(files)
    duplicate = sorted({
        path for path in covered if covered.count(path) > 1
    })
    for path in duplicate:
        findings.append(f"file declared by multiple components: {path}")
    project_files = contract.get("scope", {}).get("project_files", [])
    for path in project_files:
        if not (root / path).is_file():
            findings.append(f"project-owned scope file missing: {path}")
    covered.extend(project_files)
    findings.extend(coverage_findings(all_files, covered))

    try:
        sbom_doc = json.loads((root / SBOM).read_text(encoding="utf-8"))
        sbom = {item.get("name"): item for item in sbom_doc.get("packages", [])}
    except (OSError, ValueError) as error:
        findings.append(f"cannot read SBOM: {error}")
        sbom = {}
    notice_path = root / NOTICE
    notice = (notice_path.read_text(encoding="utf-8", errors="replace")
              if notice_path.is_file() else "")
    if not notice:
        findings.append("license/NOTICE.md missing")
    for component_id, component in sorted(
            contract.get("components", {}).items()):
        findings.extend(component_findings(
            root, contract, component_id, component, sbom, notice))

    try:
        lock = compute_lock(root, contract)
    except (OSError, ValueError) as error:
        findings.append(f"cannot compute vendor lock: {error}")
        lock = {}
    current_text = render_lock(lock) if lock else ""
    if not lock_path.is_file():
        findings.append("vendor.lock.json missing; run vendor_health_check.py --write")
    elif lock_path.read_text(encoding="utf-8") != current_text:
        findings.append(
            "vendor.lock.json is stale; run python3 scripts/vendor_health_check.py --write")
    findings.extend(patch_findings(
        root, contract, verify_patches=verify_patches,
        patch_runner=patch_runner))

    component_file_count = sum(len(files) for files in component_files.values())
    report = {
        "contract": str(contract_path),
        "lock": str(lock_path),
        "component_count": len(contract.get("components", {})),
        "component_file_count": component_file_count,
        "file_count": len(all_files),
        "patch_count": len(contract.get("patches", {}).get("paths", [])),
        "lock_digest": (hashlib.sha256(current_text.encode("utf-8")).hexdigest()
                        if current_text else ""),
        "components": component_files,
        "lock_data": lock,
    }
    return findings, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="verify manifest, metadata, lock and patches")
    mode.add_argument("--write", action="store_true",
                      help="write vendor.lock.json digests from vendor.toml")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-patch-check", action="store_true",
                        help="skip git apply reverse-check for patch state")
    args = parser.parse_args(argv)
    if args.write:
        try:
            contract = read_contract(ROOT / CONTRACT)
            lock = compute_lock(ROOT, contract)
        except (OSError, ValueError, tomllib.TOMLDecodeError) as error:
            print(f"VENDOR_HEALTH: FAIL — {error}", file=sys.stderr)
            return 1
        output = render_lock(lock)
        (ROOT / LOCK).write_text(output, encoding="utf-8")
        message = (f"VENDOR_HEALTH: wrote {LOCK} — "
                   f"{len(lock['components'])} components, "
                   f"{sum(item['files'] for item in lock['components'].values())} files, "
                   f"{len(lock['patches'])} patches")
        if args.json:
            print(json.dumps({
                "passed": True, "wrote": LOCK,
                "components": len(lock["components"]),
                "patches": len(lock["patches"]),
            }, indent=2, sort_keys=True))
        else:
            print(message)
        return 0
    findings, report = verify(
        verify_patches=not args.no_patch_check)
    passed = not findings
    if args.json:
        print(json.dumps({
            "passed": passed,
            "component_count": report.get("component_count", 0),
            "vendor_file_count": report.get("component_file_count", 0),
            "scope_file_count": report.get("file_count", 0),
            "patch_count": report.get("patch_count", 0),
            "lock_digest": report.get("lock_digest", ""),
            "findings": findings,
        }, indent=2, sort_keys=True))
    elif passed:
        print("VENDOR_HEALTH: PASS — %d components (%d vendor files), %d patches; "
              "versions, licenses, SBOM/NOTICE sync, scope coverage, patch "
              "state and lock current"
              % (report["component_count"],
                 report["component_file_count"],
                 report["patch_count"]))
    else:
        print(f"VENDOR_HEALTH: FAIL — {len(findings)} issue(s)")
        for finding in findings:
            print(f"  - {finding}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
