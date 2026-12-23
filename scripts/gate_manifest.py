#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: gate manifest loader and --changed planner. One gates.toml is the
#   source of truth for the audit gates; the planner maps a Git diff to the
#   gates whose declared inputs, group inputs or shared harness files changed.

import fnmatch
import os
import subprocess
import sys
from pathlib import Path

import gate_capabilities

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11 fallback
    tomllib = None


ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "gates.toml"
#ai: GX-I201 — diagnostic gates are focused hardening witnesses; they stay
#    out of admission/release until the contract promotes them.
TIERS = ("quick", "full", "compute", "tooling", "diagnostic", "all")
CACHE_POLICIES = ("content", "never", "ttl")
MODES = ("required", "capability", "opt-in", "release-only")
CONTEXTS = ("local", "check", "check-fast", "tooling", "release")


def load(path=None):
    path = Path(path) if path else MANIFEST_PATH
    if not path.is_file():
        return None
    if tomllib is None:
        raise RuntimeError("Python 3.11+ tomllib is required for gates.toml")
    data = tomllib.loads(path.read_text())
    defaults = data.get("defaults", {})
    groups = data.get("groups", {})
    shared = data.get("shared", {}).get("files", [])
    gates = []
    for name, entry in data.get("gate", {}).items():
        if "script" not in entry:
            raise ValueError(f"gate {name}: missing script")
        tiers = entry.get("tier", entry.get("tiers", ["quick"]))
        if isinstance(tiers, str):
            tiers = [tiers]
        group = entry.get("group", "render")
        if group not in groups:
            raise ValueError(f"gate {name}: unknown group {group}")
        cache = entry.get("cache", defaults.get("cache", "content"))
        if cache not in CACHE_POLICIES:
            raise ValueError(f"gate {name}: unknown cache policy {cache}")
        mode = entry.get("mode", "required")
        if mode not in MODES:
            raise ValueError(f"gate {name}: unknown mode {mode}")
        requires = entry.get("requires", [])
        if not isinstance(requires, list) or not all(
                isinstance(item, str) for item in requires):
            raise ValueError(f"gate {name}: requires must be a string list")
        for capability in requires:
            if capability not in gate_capabilities.PROBES:
                raise ValueError(
                    f"gate {name}: unknown capability {capability}")
        required_for = entry.get("required_for", [])
        if not isinstance(required_for, list) or not all(
                isinstance(item, str) for item in required_for):
            raise ValueError(f"gate {name}: required_for must be a string list")
        for context in required_for:
            if context not in CONTEXTS:
                raise ValueError(
                    f"gate {name}: unknown context {context}")
        gates.append({
            "name": name,
            "script": entry["script"],
            "args": list(entry.get("args", [])),
            "tiers": tuple(tiers),
            "group": group,
            "cache": cache,
            "timeout": entry.get("timeout", defaults.get("timeout", 1200)),
            "retries": entry.get("retries", defaults.get("retries", 1)),
            "solo": bool(entry.get("solo", False)),
            "description": entry.get("description", ""),
            "superseded_by": entry.get("superseded_by", ""),
            "inputs": list(entry.get("inputs", [])),
            "mode": mode,
            "requires": list(requires),
            "required_for": list(required_for),
        })
    return {
        "path": path,
        "gates": gates,
        "groups": groups,
        "shared": list(shared),
        "defaults": defaults,
    }


def as_tuples(manifest):
    return [
        (gate["name"], gate["script"], gate["args"], gate["tiers"],
         gate["cache"])
        for gate in manifest["gates"]
    ]


def select_tier(manifest, tier):
    if tier == "all":
        return list(manifest["gates"])
    if tier == "full":
        gates = [gate for gate in manifest["gates"]
                 if "quick" in gate["tiers"] or "full" in gate["tiers"]]
        #opencode: a quick gate whose full-tier sibling runs the same script
        #   with a superset is not repeated in a full run. The quick gate
        #   remains available to the quick tier and to --only.
        names = {gate["name"] for gate in gates}
        superseded = {gate["name"] for gate in gates
                      if gate.get("superseded_by") in names}
        return [gate for gate in gates if gate["name"] not in superseded]
    return [gate for gate in manifest["gates"] if tier in gate["tiers"]]


def path_matches(path, pattern):
    if pattern.endswith("/"):
        return path == pattern[:-1] or path.startswith(pattern)
    if any(char in pattern for char in "*?["):
        return fnmatch.fnmatch(path, pattern)
    return path == pattern


def gate_inputs(manifest, gate):
    inputs = list(gate["inputs"])
    group = manifest["groups"].get(gate["group"], {})
    inputs.extend(group.get("inputs", []))
    inputs.append(f"scripts/{gate['script']}")
    return inputs


#ai: GX-I288 — every manifest input that can affect a gate verdict, including
#   shared harness files, group/gate patterns and the gate script, enters the
#   developer cache key.
def gate_cache_inputs(manifest, gate):
    inputs = []
    for pattern in [*manifest.get("shared", []), *gate_inputs(manifest, gate)]:
        if pattern not in inputs:
            inputs.append(pattern)
    return inputs


def _git_bytes(root, arguments):
    result = subprocess.run(["git", "-C", str(root), *arguments],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(message or "git command failed")
    return result.stdout


def _z_paths(data):
    return {os.fsdecode(item) for item in data.split(b"\0") if item}


def changed_context(ref="HEAD", include_untracked=True, root=None):
    """Changed paths plus the resolved base/head and untracked policy.

    The base is an explicit merge base when REF is not HEAD. Index and worktree
    diffs are collected separately so a staged change canceled on disk cannot
    disappear. Git errors are fatal; NUL parsing preserves unusual filenames.
    REF=HEAD compares staged/worktree changes only (scope_only=True), matching
    the historical behaviour of changed_paths().
    """
    repo = Path(root or ROOT)
    head = _git_bytes(repo, ["rev-parse", "--verify", "HEAD^{commit}"])
    if not head.strip():
        raise RuntimeError("HEAD could not be resolved")
    head = head.strip().decode()
    scope_only = not ref or ref == "HEAD"
    if not scope_only:
        target = _git_bytes(repo, ["rev-parse", "--verify",
                                   f"{ref}^{{commit}}"]).strip().decode()
        base = _git_bytes(repo, ["merge-base", target, head]).strip()
        if not base:
            raise RuntimeError(f"merge-base {ref}..HEAD is unavailable")
        base = base.decode()
    else:
        base = head
    paths = set()
    if base != head:
        paths.update(_z_paths(_git_bytes(repo, [
            "diff", "--name-only", "--no-renames", "-z", base, head])))
    paths.update(_z_paths(_git_bytes(repo, [
        "diff", "--cached", "--name-only", "--no-renames", "-z", base])))
    paths.update(_z_paths(_git_bytes(repo, [
        "diff", "--name-only", "--no-renames", "-z"])))
    if include_untracked:
        paths.update(_z_paths(_git_bytes(repo, [
            "ls-files", "--others", "--exclude-standard", "-z"])))
    return {
        "reference": ref or "HEAD",
        "head": head,
        "base": base,
        "scope_only": scope_only,
        "include_untracked": bool(include_untracked),
        "paths": sorted(path for path in paths if path),
    }


def changed_paths(ref="HEAD", include_untracked=True, root=None):
    """Compatibility wrapper returning only the changed path list."""
    return changed_context(ref, include_untracked=include_untracked,
                           root=root)["paths"]


def changed_files(ref):
    """Compatibility wrapper; new callers use changed_paths()."""
    return changed_paths(ref, include_untracked=True)


def plan(manifest, tier, changed=None):
    gates = select_tier(manifest, tier)
    if changed is None:
        return [{"gate": gate["name"], "reason": "tier selection"}
                for gate in gates]
    if not changed:
        return []
    shared_hits = [path for path in changed
                   if any(path_matches(path, pattern)
                          for pattern in manifest["shared"])]
    if shared_hits:
        return [{"gate": gate["name"],
                 "reason": f"shared harness: {shared_hits[0]}"}
                for gate in gates]
    selected = {}
    all_inputs = {}
    for gate in gates:
        inputs = gate_inputs(manifest, gate)
        all_inputs[gate["name"]] = inputs
        hits = [path for path in changed
                if any(path_matches(path, pattern) for pattern in inputs)]
        if hits:
            selected[gate["name"]] = f"input: {hits[0]}"
    build_inputs = manifest["defaults"].get("build_inputs", [])
    unmapped = [
        path for path in changed
        if any(path_matches(path, pattern) for pattern in build_inputs)
        and not any(any(path_matches(path, pattern) for pattern in inputs)
                    for inputs in all_inputs.values())
    ]
    if unmapped:
        for gate in gates:
            selected.setdefault(gate["name"],
                                f"unmapped build input: {unmapped[0]}")
    return [{"gate": name, "reason": reason}
            for name, reason in sorted(selected.items())]


def explain(manifest, name):
    for gate in manifest["gates"]:
        if gate["name"] == name:
            return {
                **gate,
                "inputs": gate_inputs(manifest, gate),
                "command": ["python3", f"scripts/{gate['script']}"]
                + gate["args"],
            }
    return None


def main():
    print("gate_manifest is a library; use scripts/gates.py", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
