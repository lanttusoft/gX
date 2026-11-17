#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: external preset gate — v1/v2 dual-read, header/body comments, external
#   asset-root resolution, picker accept delivery and unsafe-path rejection.
#   Builds an isolated preset tree around the existing cube primitive; no
#   private paths or network access.
"""Check external GFX preset loading and the v2 header/body reader."""

import argparse
import json
from pathlib import Path
import re
import shutil
import sys

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
DEFAULT_OUT = Path("/tmp/opencode/gfx_preset_external_check")
CUBE = ROOT / "resources" / "model" / "primitive" / "cube.glb"
SUMMARY_RE = re.compile(
    r"GFX_SCENE_AUDIT_LIVE: status=(\w+) models=(\d+) lights=(\d+) "
    r"cameras=(\d+) decals=(\d+) emitters=(\d+) findings=(\d+) .*?"
    r"unbounded=(\d+)")
SCHEMA_RE = re.compile(
    r"GFX_PRESET: schema=(v[12]) assetRoot=(\S+) comments=(\d+)")
DELIVER_RE = re.compile(r"EDITOR_PICKER: deliver id=(\S+) path=(.*)$",
                        re.MULTILINE)


def model_params():
    return {
        "pos": [0.0, 0.0, 0.0],
        "scale": [1.0, 1.0, 1.0],
        "rotation": [0.0, 0.0, 0.0],
        "enableAlphaTest": False,
        "alphaCutoff": 0.5,
        "enableBlending": False,
        "blendOpacity": 0.5,
        "enableRefraction": False,
        "usePBR": False,
        "emissiveFactor": 0.0,
        "instanceCount": 0,
        "enableReflections": False,
        "receiveSSR": True,
        "planarReflection": False,
        "mirrorPair": 0,
        "reflectionPlaneHeight": -1.0,
        "reflectionNormal": [0.0, 1.0, 0.0],
        "reflectionPlaneFollowsModel": False,
    }


def body():
    return {
        "state": {"shaderQuality": 1},
        "models": [{
            "path": "resources/model/cube.glb",
            "params": model_params(),
        }],
        "lights": [{
            "type": 1, "pos": [2.0, 3.0, 2.0], "brightness": 1.0,
            "castShadows": False,
        }],
        "camera": {
            "position": [0.0, 1.0, 5.0],
            "target": [0.0, 0.0, 0.0],
            "up": [0.0, 1.0, 0.0],
            "fovy": 45.0,
            "projection": 0,
        },
    }


def write_presets(repo):
    tools = repo / "resources" / "tools"
    assets = repo / "resources" / "model"
    tools.mkdir(parents=True)
    assets.mkdir(parents=True)
    shutil.copy2(CUBE, assets / "cube.glb")
    flat = {
        "name": "external v1",
        "description": "flat external preset",
        "state": body()["state"],
        "models": body()["models"],
        "lights": body()["lights"],
        "camera": body()["camera"],
    }
    (tools / "v1.json").write_text(
        json.dumps(flat, indent=2) + "\n", encoding="utf-8")
    v2 = {
        "format": "gx.preset",
        "version": 2,
        "header": {
            "name": "external v2",
            "description": "header/body external preset",
            "created_date": "2026-11-17",
            "created_time": "14:00:00",
            "tool": "gfx-editor",
        },
        "comments": [
            {"author": "", "date": "2026-11-17",
             "text": "first comment"},
            "second comment",
        ],
        "body": body(),
    }
    (tools / "v2.json").write_text(
        json.dumps(v2, indent=2) + "\n", encoding="utf-8")
    bad_root = json.loads(json.dumps(v2))
    bad_root["header"]["assetRoot"] = "/proc"
    (tools / "v2_bad_root.json").write_text(
        json.dumps(bad_root, indent=2) + "\n", encoding="utf-8")
    return tools / "v1.json", tools / "v2.json", tools / "v2_bad_root.json"


def run(preset, frames=18, extra=None):
    env = {
        "GX_FRAMES": str(frames),
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_GFX_SCENE_AUDIT": "1",
        "GX_GFX_SCENE_AUDIT_FRAME": "12",
    }
    if extra:
        env.update(extra)
    environment = audit.scene_env(env, clean=True)
    result = audit.run_scene(
        "--gfx", environment, binary=BIN, width=1024, height=768, fps=None,
        timeout=120, check=False, extra_args=("--gfx-editor",))
    return audit.strip_ansi(result.stdout or ""), result.returncode


def parse_summary(log, tag):
    matches = SUMMARY_RE.findall(log)
    if not matches:
        raise RuntimeError(f"{tag}: live audit summary missing")
    values = matches[-1]
    return {
        "status": values[0],
        "models": int(values[1]),
        "lights": int(values[2]),
        "unbounded": int(values[7]),
    }


def check_v1(path, out_dir):
    log, code = run(path)
    (out_dir / "v1.log").write_text(log, encoding="utf-8")
    if code != 0:
        raise RuntimeError(f"v1: editor exited {code}")
    schema = SCHEMA_RE.findall(log)
    if not schema or schema[-1][0] != "v1":
        raise RuntimeError(f"v1: schema trace missing: {schema}")
    if int(schema[-1][2]) != 0:
        raise RuntimeError(f"v1: unexpected comments: {schema[-1]}")
    summary = parse_summary(log, "v1")
    if summary["models"] != 1 or summary["lights"] != 1:
        raise RuntimeError(f"v1: object counts: {summary}")
    if summary["unbounded"] != 0:
        raise RuntimeError(f"v1: external asset was not resolved: {summary}")
    return summary


def check_v2(path, out_dir):
    log, code = run(path)
    (out_dir / "v2.log").write_text(log, encoding="utf-8")
    if code != 0:
        raise RuntimeError(f"v2: editor exited {code}")
    schema = SCHEMA_RE.findall(log)
    if not schema or schema[-1][0] != "v2":
        raise RuntimeError(f"v2: schema trace missing: {schema}")
    if int(schema[-1][2]) != 2:
        raise RuntimeError(f"v2: comments not read: {schema[-1]}")
    summary = parse_summary(log, "v2")
    if summary["models"] != 1 or summary["unbounded"] != 0:
        raise RuntimeError(f"v2: external asset was not resolved: {summary}")
    return summary


def check_bad_root(path, out_dir):
    log, code = run(path)
    (out_dir / "v2_bad_root.log").write_text(log, encoding="utf-8")
    if code != 0:
        raise RuntimeError(f"bad-root: editor exited {code}")
    if "rejected assetRoot '/proc'" not in log:
        raise RuntimeError("bad-root: unsafe assetRoot was not rejected")
    summary = parse_summary(log, "bad-root")
    if summary["models"] != 1 or summary["unbounded"] != 0:
        raise RuntimeError(f"bad-root: ancestor fallback failed: {summary}")


def check_picker(out_dir):
    env = {
        "GX_FRAMES": "12",
        "GX_GFX_PRESET_PICKER": "1",
        "GX_EDITOR_PICKER_ACCEPT": "@",
    }
    environment = audit.scene_env(env, clean=True)
    result = audit.run_scene(
        "--gfx", environment, binary=BIN, width=1024, height=768, fps=None,
        timeout=120, check=False, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (out_dir / "picker.log").write_text(log, encoding="utf-8")
    deliveries = [match for match in DELIVER_RE.findall(log)
                  if match[0] == "gfx.preset"]
    if not deliveries or not deliveries[-1][1]:
        raise RuntimeError(f"picker: Open/Enter did not deliver a path: {deliveries}")
    if "GFX_PRESET: accept " not in log:
        raise RuntimeError("picker: accepted path did not reach the preset flow")


def check_traversal(out_dir):
    outside = out_dir / "outside"
    outside.mkdir(exist_ok=True)
    shutil.copy2(CUBE, outside / "cube.glb")
    repo = out_dir / "repo"
    tools = repo / "resources" / "tools"
    traversal = json.loads((tools / "v2.json").read_text(encoding="utf-8"))
    traversal["body"]["models"][0]["path"] = "../outside/cube.glb"
    traversal_path = tools / "traversal.json"
    traversal_path.write_text(json.dumps(traversal, indent=2) + "\n",
                              encoding="utf-8")
    link = repo / "resources" / "model" / "outside_link.glb"
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(outside / "cube.glb")
    symlink = json.loads((tools / "v2.json").read_text(encoding="utf-8"))
    symlink["body"]["models"][0]["path"] = "resources/model/outside_link.glb"
    symlink_path = tools / "symlink.json"
    symlink_path.write_text(json.dumps(symlink, indent=2) + "\n",
                            encoding="utf-8")
    for tag, path, marker in (
            ("traversal", traversal_path, "refused traversal"),
            ("symlink", symlink_path, "refused asset escape")):
        log, code = run(path)
        (out_dir / f"{tag}.log").write_text(log, encoding="utf-8")
        if code != 0:
            raise RuntimeError(f"{tag}: editor exited {code}")
        if marker not in log:
            raise RuntimeError(f"{tag}: unsafe asset was not rejected")
    return "traversal/symlink rejected"

def check_unsafe(out_dir):
    for name, path in (("dev-null", "/dev/null"),
                       ("proc", "/proc/self/status")):
        log, code = run(Path(path), frames=8)
        (out_dir / f"unsafe_{name}.log").write_text(log, encoding="utf-8")
        if code != 0:
            raise RuntimeError(f"unsafe {name}: editor exited {code}")
        if "unsafe or unreadable preset path" not in log \
                and "Preset load failed" not in log \
                and "Load failed" not in log:
            raise RuntimeError(f"unsafe {name}: path was not rejected")


def checks(out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    repo = out_dir / "repo"
    v1, v2, bad_root = write_presets(repo)
    check_v1(v1, out_dir)
    check_v2(v2, out_dir)
    check_bad_root(bad_root, out_dir)
    check_picker(out_dir)
    check_traversal(out_dir)
    check_unsafe(out_dir)
    report = {"v1": str(v1), "v2": str(v2), "badRoot": str(bad_root)}
    (out_dir / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("GFX_PRESET_EXTERNAL_CHECK: PASS v1/v2 dual-read; "
          "comments=2; assetRoot ancestor fallback; picker accept delivered; "
          "traversal/symlink and unsafe paths rejected")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--binary", type=Path, default=BIN)
    args = parser.parse_args()
    if not args.binary.is_file() or not CUBE.is_file():
        print("GFX_PRESET_EXTERNAL_CHECK: missing binary or cube", file=sys.stderr)
        return 1
    target = args.out_dir.resolve()
    if target.exists():
        shutil.rmtree(target)
    try:
        with audit.settings_preserved():
            checks(target)
    except (OSError, RuntimeError, ValueError,
            audit.subprocess.SubprocessError) as error:
        print(f"GFX_PRESET_EXTERNAL_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
