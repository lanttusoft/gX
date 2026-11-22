#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: CPU-only gate for the GFX scene audit CLI. Proves the editor preset is a
#   clean scene, synthetic overlaps classify exactly, a transparent
#   intersection is high severity (strict exit), object kinds are reported and
#   JSON/Markdown output is byte-stable across runs. No engine launch.
"""Check the GFX editor scene classifier/overlap detector."""

import argparse
import json
from pathlib import Path

import audit_common as audit
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "gfx_scene_audit.py"
EDITOR_PRESET = ROOT / "resources" / "tools" / "gfx_editor.json"
DEFAULT_OUT = audit.SCRATCH / "gfx_scene_audit_check"
CUBE = "resources/model/primitive/cube.glb"


def model(pos=(0.0, 0.0, 0.0), **params):
    values = {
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
        "nonPlanarReflection": False,
        "mirrorPair": 0,
        "excludeFromPlanarCapture": False,
        "reflectionPlaneHeight": 0.0,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneFollowsModel": False,
    }
    values.update(params)
    return {"path": CUBE, "params": {
        "pos": list(pos), "scale": [1.0, 1.0, 1.0],
        "rotation": [0.0, 0.0, 0.0], **values}}


def run(args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(ROOT), text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=120)


def write_scene(path, document):
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def read_report(out_dir):
    data = json.loads((out_dir / "scene_audit.json").read_text(
        encoding="utf-8"))
    for key in ("schema", "source", "summary", "objects", "findings",
                "warnings", "limits"):
        if key not in data:
            raise RuntimeError(f"report missing key: {key}")
    if data["schema"] != 1:
        raise RuntimeError(f"unexpected schema {data['schema']}")
    return data


def kinds(report):
    return [item["kind"] for item in report["findings"]]


def audit_scene(path, out_dir, strict=False):
    command = ["--preset", str(path), "--out-dir", str(out_dir),
               "--format", "both"]
    if strict:
        command.append("--strict")
    result = run(command)
    if result.returncode not in (0, 1 if strict else 0):
        raise RuntimeError(f"audit exited {result.returncode}: "
                           f"{result.stdout[-600:]}")
    if "GFX_SCENE_AUDIT: FAIL" in result.stdout:
        raise RuntimeError(f"audit failed: {result.stdout[-600:]}")
    return result, read_report(out_dir)


def check_editor_preset(out_dir):
    result, report = audit_scene(EDITOR_PRESET, out_dir)
    summary = report["summary"]
    if summary["models"] < 8:
        raise RuntimeError(f"editor preset only {summary['models']} models")
    if summary["high"] or summary["warnings"]:
        raise RuntimeError("editor preset has high findings or warnings")
    if summary["unbounded_models"]:
        raise RuntimeError("editor preset has unbounded models")
    if "GFX_SCENE_AUDIT:" not in result.stdout:
        raise RuntimeError("audit summary line missing")
    return summary


def check_overlap(out_dir):
    scene = out_dir / "overlap.json"
    write_scene(scene, {
        "name": "overlap",
        "state": {"shaderQuality": 1},
        "models": [model(), model((1.0, 0.0, 0.0))],
        "lights": [],
    })
    result, report = audit_scene(scene, out_dir / "overlap-out")
    if result.returncode != 0:
        raise RuntimeError("medium overlap must not fail strict=off")
    if kinds(report) != ["model-overlap"]:
        raise RuntimeError(f"overlap kinds: {kinds(report)}")
    if report["findings"][0]["severity"] != "medium":
        raise RuntimeError("overlap severity is not medium")
    if not (out_dir / "overlap-out" / "scene_audit.md").is_file():
        raise RuntimeError("markdown report missing")
    return report


def check_transparent_strict(out_dir):
    scene = out_dir / "transparent.json"
    write_scene(scene, {
        "name": "transparent",
        "state": {"shaderQuality": 1},
        "models": [
            model(enableBlending=True, blendOpacity=0.5),
            model((1.0, 0.0, 0.0), enableBlending=True, blendOpacity=0.5),
        ],
        "lights": [],
    })
    loose, report = audit_scene(scene, out_dir / "transparent-out")
    if loose.returncode != 0:
        raise RuntimeError("high finding must not fail strict=off")
    if kinds(report) != ["transparent-intersection"]:
        raise RuntimeError(f"transparent kinds: {kinds(report)}")
    if report["summary"]["high"] != 1:
        raise RuntimeError("transparent intersection is not high")
    strict, _ = audit_scene(scene, out_dir / "transparent-strict",
                            strict=True)
    if strict.returncode != 1:
        raise RuntimeError("--strict did not fail on a high finding")
    return report


def check_object_kinds(out_dir):
    scene = out_dir / "kinds.json"
    write_scene(scene, {
        "name": "kinds",
        "state": {"shaderQuality": 1},
        "models": [model((0.0, 0.0, 0.0))],
        "lights": [{"type": "point", "pos": [0.0, 3.0, 0.0],
                    "brightness": 1.0, "castShadows": True}],
        "camera": {"position": [0.0, 2.0, 8.0], "target": [0.0, 0.0, 0.0],
                   "up": [0.0, 1.0, 0.0], "fovy": 60.0},
        "decals": [{"pos": [1.0, 0.0, 0.0], "normal": [0.0, 1.0, 0.0],
                    "size": 1.5, "alpha": 0.8, "textureIndex": 2}],
        "particles": {"emitters": [{"pos": [0.0, 1.0, 0.0], "active": True,
                                    "emitRate": 12.0, "life": 2.0,
                                    "speed": 1.0}]},
        "water": {"poolHalfSize": 5.0, "poolCenter": [2.0, 3.0],
                  "planeHeight": 0.5, "sceneRefractionEnabled": True},
    })
    _, report = audit_scene(scene, out_dir / "kinds-out")
    summary = report["summary"]
    expected = {"models": 1, "lights": 1, "cameras": 1, "decals": 1,
                "emitters": 1, "water": 1, "objects": 6}
    for key, value in expected.items():
        if summary[key] != value:
            raise RuntimeError(f"{key}: expected {value}, got {summary[key]}")
    return summary


def check_deterministic(out_dir):
    first = out_dir / "first"
    second = out_dir / "second"
    scene = out_dir / "overlap.json"
    for target in (first, second):
        result = run(["--preset", str(scene), "--out-dir", str(target),
                      "--format", "both"])
        if result.returncode != 0:
            raise RuntimeError(f"determinism audit failed: {result.stdout}")
    for name in ("scene_audit.json", "scene_audit.md"):
        if (first / name).read_bytes() != (second / name).read_bytes():
            raise RuntimeError(f"{name} is not deterministic across runs")


def checks(out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    editor = check_editor_preset(out_dir / "editor")
    overlap = check_overlap(out_dir)
    transparent = check_transparent_strict(out_dir)
    kinds_summary = check_object_kinds(out_dir)
    check_deterministic(out_dir)
    counts = "/".join(str(kinds_summary[key]) for key in (
        "models", "lights", "cameras", "decals", "emitters", "water"))
    print("GFX_SCENE_AUDIT_CHECK: PASS "
          f"editor={editor['objects']} objects/{editor['models']} models; "
          f"overlap={overlap['findings'][0]['severity']}; "
          f"transparent={transparent['summary']['high']} high; "
          f"kinds={counts}; reports deterministic")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    if not SCRIPT.is_file():
        print(f"GFX_SCENE_AUDIT_CHECK: missing {SCRIPT}", file=sys.stderr)
        return 1
    target = args.out_dir.resolve()
    if target.exists():
        shutil.rmtree(target)
    try:
        checks(target)
    except (OSError, RuntimeError, ValueError,
            subprocess.SubprocessError) as error:
        print(f"GFX_SCENE_AUDIT_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
