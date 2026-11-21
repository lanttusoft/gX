#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: GX-I121 shader inventory — classify every resources/shader source
#   by stage/version/role/includes/references, flag orphans and unresolved
#   includes, and generate docs/gfx_shader_inventory.md. Read-only; no shader
#   file moves or runtime path changes.

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SHADER_DIR = ROOT / "resources" / "shader"
OUT = ROOT / "docs" / "gfx_shader_inventory.md"
SCHEMA = "gx.shader_inventory/1"
SOURCE_SUFFIXES = {".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".py",
                   ".sh", ".json", ".toml", ".ini", ".as"}
STAGE_SUFFIXES = {
    ".vert": "vertex",
    ".frag": "fragment",
    ".geom": "geometry",
    ".comp": "compute",
    ".glsl": "include",
}
COMPUTE_MARKERS = ("local_size_x", "local_size_y", "local_size_z")

VERSION_RE = re.compile(r"^\s*#version[ \t]+(\d+)(?:[ \t]+(\w+))?",
                        re.M)
INCLUDE_RE = re.compile(r'^\s*#include\s+"([^"]+)"', re.M)
LOCAL_X_RE = re.compile(r"local_size_x\s*=\s*(\d+)")
LOCAL_Y_RE = re.compile(r"local_size_y\s*=\s*(\d+)")
LOCAL_Z_RE = re.compile(r"local_size_z\s*=\s*(\d+)")
LICENSE_REF_RE = re.compile(r"license/[A-Za-z0-9_./-]+")
EXTERNAL_CLAIM_RE = re.compile(
    r"\b(?:copyright|MIT|BSD|CC0|natron|gist\.github|https?://)\b",
    re.IGNORECASE)


def family_for(relative):
    if relative.startswith("common/"):
        return "common"
    if relative.startswith("postprocess/"):
        return "postprocess"
    name = Path(relative).name
    if name.startswith(("analog", "vhs")):
        return "analog"
    if name.startswith("gui"):
        return "gui"
    if name.startswith(("debug_", "planar_debug")):
        return "debug"
    if name.startswith("raymarch") or name in ("sky.frag", "fractal.frag",
                                               "fractal_math.glsl"):
        return "legacy/raymarch"
    if name.startswith("gfx_") or name in (
            "standard.frag", "standard.vert", "water.frag", "water.vert",
            "sky_new.frag", "billboard.frag", "model.vert", "map.frag",
            "map.vert", "glass.frag", "generate.frag"):
        return "gfx"
    return "core"


def shader_files():
    return sorted(path for path in SHADER_DIR.rglob("*")
                  if path.is_file() and path.suffix.lower() in STAGE_SUFFIXES)


def first_role(text):
    for line in text.splitlines()[:80]:
        value = line.strip()
        if not value:
            continue
        if value.startswith("#"):
            continue
        if not value.startswith(("//", "/*", "*")):
            break
        value = value.lstrip("/*").lstrip("*").strip()
        value = value.lstrip("//").strip()
        if not value:
            continue
        if value.startswith("opencode:"):
            value = value[len("opencode:"):].strip()
        if value.startswith("ai:"):
            value = value[len("ai:"):].strip()
        return value[:100].replace("|", "\\|")
    return "—"


def stage_for(path, text):
    stage = STAGE_SUFFIXES.get(path.suffix.lower(), "unknown")
    if stage == "include" and LOCAL_X_RE.search(text):
        return "compute (glsl)"
    if (stage in ("vertex", "fragment", "geometry")
            and not VERSION_RE.search(text)
            and not re.search(r"\bvoid\s+main\s*\(", text)):
        return f"{stage} (include)"
    return stage


def parse_shader(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    relative = path.relative_to(SHADER_DIR).as_posix()
    version = VERSION_RE.search(text)
    includes = INCLUDE_RE.findall(text)
    local = None
    if LOCAL_X_RE.search(text):
        x = int(LOCAL_X_RE.search(text).group(1))
        y_match = LOCAL_Y_RE.search(text)
        z_match = LOCAL_Z_RE.search(text)
        local = [
            x,
            int(y_match.group(1)) if y_match else 1,
            int(z_match.group(1)) if z_match else 1,
        ]
    license_refs = sorted({value.rstrip(".,;:)")
                           for value in LICENSE_REF_RE.findall(text)})
    claim = bool(EXTERNAL_CLAIM_RE.search(text))
    return {
        "file": relative,
        "family": family_for(relative),
        "stage": stage_for(path, text),
        "version": (version.group(1) + (f" {version.group(2)}"
                    if version.group(2) else "")) if version else None,
        "role": first_role(text),
        "includes": includes,
        "local_size": local,
        "main": bool(re.search(r"\bvoid\s+main\s*\(", text)),
        "lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0),
        "bytes": len(text.encode("utf-8")),
        "license_refs": license_refs,
        "third_party_review": claim and not license_refs,
    }


def text_corpus():
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "-z",
             "--cached", "--others", "--exclude-standard"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
        names = [name for name in result.stdout.decode().split("\0") if name]
    except (OSError, subprocess.SubprocessError):
        names = [str(path.relative_to(ROOT)) for path in ROOT.rglob("*")
                 if path.is_file()]
    corpus = []
    for name in names:
        path = ROOT / name
        if path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        if name.startswith(("docs/", "build/", "reports/", "bugs/")):
            continue
        if name.startswith("resources/shader/"):
            continue
        if name in ("scripts/gen_shader_inventory.py",
                    "scripts/shader_inventory_check.py",
                    "scripts/test_shader_inventory.py",
                    "scripts/compute_shader_check.py",
                    "scripts/test_compute_shader_check.py"):
            continue
        try:
            corpus.append((name, path.read_text(encoding="utf-8",
                                                errors="replace")))
        except OSError:
            continue
    return corpus


def build_inventory():
    entries = [parse_shader(path) for path in shader_files()]
    by_name = {entry["file"]: entry for entry in entries}
    includes_by = {}
    unresolved = []
    for entry in entries:
        for include in entry["includes"]:
            target = (Path(entry["file"]).parent / include).as_posix()
            if target not in by_name:
                target = include
            if target in by_name:
                includes_by.setdefault(target, []).append(entry["file"])
            else:
                unresolved.append({"file": entry["file"],
                                   "include": include})
    corpus = text_corpus()
    for entry in entries:
        name = Path(entry["file"]).name
        refs = []
        for source, text in corpus:
            if name in text:
                refs.append(source)
        entry["references"] = sorted(set(refs))
        entry["included_by"] = sorted(set(includes_by.get(entry["file"], [])))
        entry["referenced"] = bool(entry["references"] or entry["included_by"])
    stages = {}
    families = {}
    missing_versions = []
    license_refs = []
    third_party_review = []
    for entry in entries:
        stages[entry["stage"]] = stages.get(entry["stage"], 0) + 1
        families[entry["family"]] = families.get(entry["family"], 0) + 1
        if entry["stage"] in ("vertex", "fragment", "geometry", "compute") \
                and not entry["version"]:
            missing_versions.append(entry["file"])
        for reference in entry["license_refs"]:
            license_refs.append({"file": entry["file"],
                                 "reference": reference})
        if entry["third_party_review"]:
            third_party_review.append(entry["file"])
    return {
        "schema": SCHEMA,
        "files": len(entries),
        "stages": stages,
        "families": families,
        "missing_versions": missing_versions,
        "unresolved_includes": unresolved,
        "orphans": sorted(entry["file"] for entry in entries
                          if not entry["referenced"]),
        "license_refs": license_refs,
        "third_party_review": sorted(third_party_review),
        "entries": entries,
    }


def render_inventory(report):
    lines = [
        "<!-- //ai: generated by scripts/gen_shader_inventory.py; do not edit by hand. -->",
        "# gX shader inventory",
        "",
        f"Total shader source files: {report['files']}.",
        "",
        "Generated from `resources/shader/`; run `python3 "
        "scripts/gen_shader_inventory.py --write` after adding or moving a "
        "shader. This is an inventory, not a compile/admission certificate. "
        "`Referenced by` is a textual name scan over source/config files, not "
        "a runtime dependency proof; comments count as mentions. "
        "`make shader-inventory-check` verifies this index and the stage/"
        "version/include facts.",
        "",
        "Texture unit budget: units ≤ 31 (`src/renderer/gfx/constants.h`).",
        "",
        "| File | Family | Stage | Version | Role | Includes | Referenced by (textual) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for entry in report["entries"]:
        includes = ", ".join(entry["includes"]) or "—"
        refs = entry["references"][:3]
        if entry["included_by"]:
            refs += [f"include:{name}" for name in entry["included_by"][:2]]
        used = ", ".join(refs) if refs else ("orphan" if not entry["referenced"]
                                             else "—")
        lines.append(
            f"| `{entry['file']}` | {entry['family']} | {entry['stage']} | "
            f"{entry['version'] or '—'} | {entry['role']} | {includes} | "
            f"{used} |")
    lines += ["", "## Counts", ""]
    for stage in sorted(report["stages"]):
        lines.append(f"- {stage}: {report['stages'][stage]}")
    lines += ["", "## Families", ""]
    for family in sorted(report["families"]):
        lines.append(f"- {family}: {report['families'][family]}")
    if report["third_party_review"]:
        lines += ["", "## Third-party/license review", ""]
        lines.append("Name/URL claims without a `license/` reference; "
                     "report-only:")
        for name in report["third_party_review"]:
            lines.append(f"- `{name}`")
    if report["license_refs"]:
        lines += ["", "## License references", ""]
        for item in report["license_refs"]:
            lines.append(f"- `{item['file']}` -> `{item['reference']}`")
    if report["missing_versions"]:
        lines += ["", "## Missing versions", ""]
        for name in report["missing_versions"]:
            lines.append(f"- `{name}`")
    if report["unresolved_includes"]:
        lines += ["", "## Unresolved includes", ""]
        for item in report["unresolved_includes"]:
            lines.append(f"- `{item['file']}` -> `{item['include']}`")
    if report["orphans"]:
        lines += ["", "## No static reference found", ""]
        lines.append("These are candidates for review, not automatic deletion:")
        for name in report["orphans"]:
            lines.append(f"- `{name}`")
    lines.append("")
    return "\n".join(lines)


def write_inventory(report):
    OUT.write_text(render_inventory(report), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true",
                        help="regenerate docs/gfx_shader_inventory.md")
    parser.add_argument("--check", action="store_true",
                        help="fail when the generated inventory is stale")
    parser.add_argument("--json", type=Path,
                        help="write the full JSON inventory")
    arguments = parser.parse_args()
    if not SHADER_DIR.is_dir():
        print("SHADER_INVENTORY: missing resources/shader", file=sys.stderr)
        return 1
    report = build_inventory()
    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(json.dumps(report, indent=2) + "\n",
                                  encoding="utf-8")
    if arguments.write:
        write_inventory(report)
        print(f"SHADER_INVENTORY: wrote {OUT.relative_to(ROOT)} "
              f"({report['files']} files)")
    if arguments.check:
        expected = render_inventory(report)
        if not OUT.is_file() or OUT.read_text(encoding="utf-8") != expected:
            print("SHADER_INVENTORY: STALE — run "
                  "python3 scripts/gen_shader_inventory.py --write",
                  file=sys.stderr)
            return 1
        print(f"SHADER_INVENTORY: PASS — {report['files']} files, "
              f"{len(report['orphans'])} review candidates, "
              f"{len(report['unresolved_includes'])} unresolved includes")
    if not arguments.write and not arguments.check and not arguments.json:
        print(f"SHADER_INVENTORY: {report['files']} files; "
              f"{report['stages']}; {len(report['orphans'])} review candidates")
    return 0


if __name__ == "__main__":
    sys.exit(main())
