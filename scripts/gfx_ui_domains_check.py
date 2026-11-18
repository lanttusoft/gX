#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: per-domain UI detail gate. Verifies Materials/Lights overrides are local,
#   inherit the global level by default, and survive a settings load.

"""Check Materials/Lights per-domain detail overrides in the GFX editor."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = Path("/tmp/opencode/gfx_ui_domains")
WIDTH = 1024
HEIGHT = 768
FRAME = 60
SECTION_RE = re.compile(
    r"GFX_UI_SECTION: level=(\w+) name=(\S+) min=(\w+) visible=([01]) "
    r"domain=(\w+)")


def run(tag, level, domain_env, settings_path=None, save=False):
    environment = audit.scene_env({
        "GX_UI_LEVEL": level,
        "GX_UI_TRACE": "1",
        "GX_GFX_PANEL_LABS": "0x3f",
        "GX_FRAMES": str(FRAME),
    }, clean=True)
    for key in ("GX_UI_LEVEL_MATERIALS", "GX_UI_LEVEL_LIGHTS",
                "GX_UI_LEVEL_RENDER"):
        environment.pop(key, None)
    environment.update(domain_env)
    if settings_path is not None:
        environment["GX_SETTINGS_PATH"] = str(settings_path)
        environment.pop("GX_UI_LEVEL", None)
    if save:
        environment.pop("GX_NO_SETTINGS_SAVE", None)
        environment["GX_SETTINGS_SAVE_TEST"] = "1"
    result = subprocess.run(
        [str(BIN), "--gfx", "--gfx-editor", "--screenWidth", str(WIDTH),
         "--screenHeight", str(HEIGHT)],
        cwd=str(ROOT), env=environment, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=120)
    log = audit.strip_ansi(result.stdout or "")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{tag}.log").write_text(log)
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: editor exited {result.returncode}")
    if "GL_INVALID_OPERATION" in log or "0x502" in log:
        raise RuntimeError(f"{tag}: GL error")
    return parse_rows(log)


def parse_rows(log):
    rows = {}
    for match in SECTION_RE.finditer(log):
        level_name, name, minimum, visible, domain = match.groups()
        rows[(domain, name)] = {
            "level": level_name,
            "min": minimum,
            "visible": visible == "1",
        }
    return rows


def require(rows, domain, name, visible, global_level="Basic"):
    row = rows.get((domain, name))
    if row is None:
        raise RuntimeError(f"{domain}/{name}: trace missing")
    if row["level"] != global_level:
        raise RuntimeError(
            f"{domain}/{name}: global level {row['level']} != {global_level}")
    if row["visible"] != visible:
        raise RuntimeError(
            f"{domain}/{name}: visible={row['visible']}, expected {visible}")
    return row


def checks(binary):
    global BIN
    BIN = binary
    report = {}
    rows = run("materials-expert", "basic", {
        "GX_UI_LEVEL_MATERIALS": "expert",
        "GX_UI_LEVEL_LIGHTS": "basic",
    })
    for name in ("texture_slots", "material_overrides", "map_tuning"):
        require(rows, "materials", name, True)
    require(rows, "lights", "light_advanced", False)
    require(rows, "materials", "reflection_advanced", True)
    report["materials-expert"] = {
        name: rows[("materials", name)]["visible"]
        for name in ("texture_slots", "material_overrides", "map_tuning")}

    rows = run("lights-expert", "basic", {
        "GX_UI_LEVEL_MATERIALS": "basic",
        "GX_UI_LEVEL_LIGHTS": "expert",
    })
    for name in ("texture_slots", "material_overrides"):
        require(rows, "materials", name, False)
    require(rows, "materials", "map_tuning", False)
    require(rows, "lights", "light_advanced", True)
    require(rows, "materials", "reflection_advanced", False)
    report["lights-expert"] = {
        "light_advanced": rows[("lights", "light_advanced")]["visible"]}

    rows = run("render-expert", "basic", {
        "GX_UI_LEVEL_MATERIALS": "basic",
        "GX_UI_LEVEL_LIGHTS": "basic",
        "GX_UI_LEVEL_RENDER": "expert",
    })
    for name in ("quality_aux", "features", "shader_tuning"):
        require(rows, "render", name, True)
    require(rows, "materials", "map_tuning", False)
    require(rows, "lights", "light_advanced", False)
    report["render-expert"] = {
        name: rows[("render", name)]["visible"]
        for name in ("quality_aux", "features", "shader_tuning")}

    manifest = {
        "uiLevel": 0,
        "uiLevelMaterials": 2,
        "uiLevelLights": 1,
        "uiLevelRender": 2,
    }
    with tempfile.TemporaryDirectory(prefix="gfx_ui_domains_",
                                     dir="/tmp/opencode") as temporary:
        settings_path = Path(temporary) / "settings.json"
        settings_path.write_text(json.dumps(manifest), encoding="utf-8")
        rows = run("loaded-overrides", "advanced", {}, settings_path)
    require(rows, "materials", "map_tuning", True, "Basic")
    require(rows, "materials", "texture_slots", True, "Basic")
    require(rows, "lights", "light_advanced", True, "Basic")
    require(rows, "render", "quality_aux", True, "Basic")
    require(rows, "materials", "reflection_advanced", True, "Basic")
    report["loaded-overrides"] = {
        "materials": "expert",
        "lights": "advanced",
        "render": "expert",
        "global": "basic",
    }

    with tempfile.TemporaryDirectory(prefix="gfx_ui_domains_save_",
                                     dir="/tmp/opencode") as temporary:
        settings_path = Path(temporary) / "settings.json"
        settings_path.write_text(json.dumps(manifest), encoding="utf-8")
        run("save-roundtrip", "basic", {}, settings_path, save=True)
        saved = json.loads(settings_path.read_text(encoding="utf-8"))
    for key, expected in (("uiLevel", 0), ("uiLevelMaterials", 2),
                          ("uiLevelLights", 1), ("uiLevelRender", 2)):
        if saved.get(key) != expected:
            raise RuntimeError(
                f"save-roundtrip: {key}={saved.get(key)!r}, expected {expected}")
    report["save-roundtrip"] = {"uiLevel": saved["uiLevel"],
                                "materials": saved["uiLevelMaterials"],
                                "lights": saved["uiLevelLights"],
                                "render": saved["uiLevelRender"]}

    rows = run("inherit", "advanced", {})
    for name in ("texture_slots", "material_overrides"):
        require(rows, "materials", name, True, "Advanced")
    require(rows, "materials", "map_tuning", False, "Advanced")
    require(rows, "lights", "light_advanced", True, "Advanced")
    require(rows, "render", "features", True, "Advanced")
    require(rows, "render", "quality_aux", False, "Advanced")
    require(rows, "materials", "reflection_advanced", True, "Advanced")
    report["inherit"] = {"materials": "advanced", "lights": "advanced",
                         "render": "advanced"}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"GFX_UI_DOMAINS_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        #ai: domain cases isolate the global/domain levels from user settings.
        with audit.engine_default_settings():
            checks(args.binary)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"GFX_UI_DOMAINS_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print("GFX_UI_DOMAINS_CHECK: PASS materials/lights/render local overrides, "
          "inherit, settings load and save round-trip")
    return 0


if __name__ == "__main__":
    sys.exit(main())
