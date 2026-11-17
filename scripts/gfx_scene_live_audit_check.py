#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: live GFX editor scene-audit gate. Drives the editor with a preset load
#   and GX_GFX_SCENE_AUDIT=1, then pins the native panel/trace summary for the
#   real editor scene, a synthetic model overlap and a transparent
#   intersection. This proves inspection without saving a preset first.
"""Check the live GFX editor Scene Audit panel and headless trace."""

import argparse
import json
from pathlib import Path
import re
import shutil
import sys

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = Path("/tmp/opencode/gfx_scene_live_audit")
EDITOR_PRESET = ROOT / "resources" / "tools" / "gfx_editor.json"
CUBE = "resources/model/primitive/cube.glb"
SUMMARY_RE = re.compile(
    r"GFX_SCENE_AUDIT_LIVE: status=(?P<status>\w+) "
    r"models=(?P<models>\d+) lights=(?P<lights>\d+) "
    r"cameras=(?P<cameras>\d+) decals=(?P<decals>\d+) "
    r"emitters=(?P<emitters>\d+) findings=(?P<findings>\d+) "
    r"high=(?P<high>\d+) medium=(?P<medium>\d+) low=(?P<low>\d+) "
    r"overlaps=(?P<overlaps>\d+) contained=(?P<contained>\d+) "
    r"duplicates=(?P<duplicates>\d+) coplanar=(?P<coplanar>\d+) "
    r"transparent=(?P<transparent>\d+) shadow=(?P<shadow>\d+) "
    r"post=(?P<post>\d+) planar=(?P<planar>\d+) ssr=(?P<ssr>\d+) "
    r"environment=(?P<environment>\d+) unbounded=(?P<unbounded>\d+) "
    r"truncated=(?P<truncated>\d+)")
FINDING_RE = re.compile(
    r"GFX_SCENE_AUDIT_LIVE_FINDING: severity=(?P<severity>\w+) "
    r"kind=(?P<kind>\S+) objects=(?P<objects>.*?) "
    r"detail=(?P<detail>.*)$", re.MULTILINE)


def model(pos, **overrides):
    params = {
        "pos": list(pos),
        "scale": [1.0, 1.0, 1.0],
        "rotation": [0.0, 0.0, 0.0],
        "enableAlphaTest": False,
        "alphaCutoff": 0.5,
        "enableBlending": False,
        "blendOpacity": 1.0,
        "enableRefraction": False,
        "usePBR": False,
        "emissiveFactor": 0.0,
        "instanceCount": 0,
        "enableReflections": False,
        "receiveSSR": False,
        "planarReflection": False,
        "mirrorPair": 0,
        "reflectionPlaneHeight": 0.0,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneFollowsModel": False,
    }
    params.update(overrides)
    return {"path": CUBE, "params": params}


def write_scene(path, models):
    document = {
        "name": path.stem,
        "description": "live scene audit fixture",
        "state": {"shaderQuality": 1},
        "models": models,
        "lights": [],
    }
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def parse(log):
    summary_match = None
    for match in SUMMARY_RE.finditer(log):
        summary_match = match
    if summary_match is None:
        raise RuntimeError("GFX_SCENE_AUDIT_LIVE summary missing")
    summary = {key: value for key, value in summary_match.groupdict().items()}
    for key in summary:
        if key != "status":
            summary[key] = int(summary[key])
    findings = [{
        "severity": match.group("severity"),
        "kind": match.group("kind"),
        "objects": match.group("objects"),
        "detail": match.group("detail"),
    } for match in FINDING_RE.finditer(log)]
    if len(findings) != summary["findings"]:
        raise RuntimeError(
            f"finding count {len(findings)} != summary {summary['findings']}")
    return summary, findings


def run_case(tag, preset, out_dir, binary):
    env = audit.scene_env({
        "GX_FRAMES": "12",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_GFX_SCENE_AUDIT": "1",
        "GX_GFX_SCENE_AUDIT_FRAME": "8",
    }, clean=True)
    result = audit.run_scene(
        "--gfx", env, binary=binary, width=1024, height=768, fps=None,
        timeout=120, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (out_dir / f"{tag}.log").write_text(log, encoding="utf-8")
    summary, findings = parse(log)
    return summary, findings


def check_editor(out_dir, binary):
    summary, findings = run_case("editor", EDITOR_PRESET, out_dir, binary)
    if summary["status"] != "clean":
        raise RuntimeError(f"editor preset is not clean: {summary}")
    if summary["models"] != 9 or summary["lights"] != 4:
        raise RuntimeError(f"editor object counts changed: {summary}")
    if summary["findings"] != 0 or findings:
        raise RuntimeError(f"editor preset findings: {findings}")
    if summary["overlaps"] != 0 or summary["unbounded"] != 0:
        raise RuntimeError(f"editor preset spatial state: {summary}")
    return summary


def check_overlap(out_dir, binary):
    scene = out_dir / "overlap.json"
    write_scene(scene, [model((0.0, 0.0, 0.0)),
                        model((1.0, 0.0, 0.0))])
    summary, findings = run_case("overlap", scene, out_dir, binary)
    if summary["status"] != "issues" or summary["models"] != 2:
        raise RuntimeError(f"overlap summary: {summary}")
    if summary["findings"] != 1 or summary["medium"] != 1:
        raise RuntimeError(f"overlap severity counts: {summary}")
    if len(findings) != 1 or findings[0]["kind"] != "model-overlap":
        raise RuntimeError(f"overlap finding: {findings}")
    if findings[0]["severity"] != "medium":
        raise RuntimeError(f"overlap severity: {findings[0]}")
    if "volume 4.0000" not in findings[0]["detail"]:
        raise RuntimeError(f"overlap volume: {findings[0]}")
    return summary, findings


def check_transparent(out_dir, binary):
    scene = out_dir / "transparent.json"
    write_scene(scene, [
        model((0.0, 0.0, 0.0), enableBlending=True, blendOpacity=0.5),
        model((1.0, 0.0, 0.0), enableBlending=True, blendOpacity=0.5),
    ])
    summary, findings = run_case("transparent", scene, out_dir, binary)
    if summary["findings"] != 1 or summary["high"] != 1:
        raise RuntimeError(f"transparent severity counts: {summary}")
    if summary["post"] != 2 or summary["shadow"] != 0:
        raise RuntimeError(f"transparent caster counts: {summary}")
    if len(findings) != 1 \
            or findings[0]["kind"] != "transparent-intersection":
        raise RuntimeError(f"transparent finding: {findings}")
    return summary, findings


def check_deterministic(out_dir, binary):
    first, first_findings = run_case("repeat-a", EDITOR_PRESET, out_dir, binary)
    second, second_findings = run_case("repeat-b", EDITOR_PRESET, out_dir, binary)
    if first != second or first_findings != second_findings:
        raise RuntimeError("live audit trace is not deterministic")


def checks(out_dir, binary):
    out_dir.mkdir(parents=True, exist_ok=True)
    editor = check_editor(out_dir, binary)
    overlap, overlap_findings = check_overlap(out_dir, binary)
    transparent, transparent_findings = check_transparent(out_dir, binary)
    check_deterministic(out_dir, binary)
    report = {
        "editor": editor,
        "overlap": {"summary": overlap, "findings": overlap_findings},
        "transparent": {"summary": transparent,
                        "findings": transparent_findings},
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print("GFX_SCENE_LIVE_AUDIT_CHECK: PASS "
          f"editor={editor['models']} models/{editor['lights']} lights clean; "
          f"overlap={overlap_findings[0]['severity']}; "
          f"transparent={transparent['high']} high; trace deterministic")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=OUT)
    parser.add_argument("--binary", type=Path, default=BIN)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"GFX_SCENE_LIVE_AUDIT_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    target = args.out_dir.resolve()
    if target.exists():
        shutil.rmtree(target)
    try:
        with audit.settings_preserved():
            checks(target, args.binary.resolve())
    except (OSError, RuntimeError, ValueError,
            audit.subprocess.SubprocessError) as error:
        print(f"GFX_SCENE_LIVE_AUDIT_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
