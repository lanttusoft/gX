#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I191 follow-up — a GFX preset saved while the raymarch module is
#    active must carry the module state and load it back.
"""Headless GFX preset/raymarch embedded-state round-trip."""

import copy
import json
from pathlib import Path
import sys

import audit_common as audit


ROOT = audit.ROOT
BASE = ROOT / "resources/tools/gfx_showcase.json"
WIDTH = 800
HEIGHT = 600
FRAMES = 6
COVERAGE = 0.123


def main():
    try:
        with audit.settings_preserved():
            with audit.scratch_run("gfx_raymarch_embed_check") as run:
                source = run / "input.json"
                target = run / "output.json"
                preset = json.loads(BASE.read_text())
                preset["raymarch"] = {
                    "clouds": {"coverage": COVERAGE},
                    "state": {"useInternalCamera": 0},
                }
                source.write_text(json.dumps(preset))
                environment = audit.scene_env({
                    "GX_FIXED_DT": "0.0166666667",
                    "GX_GFX_RAYMARCH_VIEW": "1",
                    "GX_GFX_PRESET_LOAD": str(source),
                    "GX_GFX_PRESET_SAVE": str(target),
                }, clean=True)
                result = audit.run_scene(
                    "--gfx", environment, width=WIDTH, height=HEIGHT,
                    fps=None, frames=FRAMES, check=False,
                    extra_args=("--gfx-editor",))
                log = audit.strip_ansi(result.stdout or "")
                (run / "renderer.log").write_text(log, encoding="utf-8")
                if result.returncode != 0:
                    raise RuntimeError(
                        f"GFX/raymarch run exited {result.returncode}")
                if "GFX_PRESET: Preset loaded" not in log:
                    raise RuntimeError("GFX preset did not load")
                if "GFX_PRESET: Preset saved" not in log:
                    raise RuntimeError("GFX preset did not save")
                if not target.is_file():
                    raise RuntimeError("saved GFX preset is missing")
                saved = json.loads(target.read_text())
                section = saved.get("raymarch")
                if not isinstance(section, dict):
                    raise RuntimeError(
                        "saved GFX preset has no embedded raymarch section")
                coverage = section.get("clouds", {}).get("coverage")
                if coverage is None or abs(float(coverage) - COVERAGE) > 1.0e-6:
                    raise RuntimeError(
                        f"embedded raymarch coverage {coverage!r} "
                        f"!= {COVERAGE}")
                graph = section.get("graph", {})
                for key in ("nodes", "domains"):
                    if key in graph:
                        raise RuntimeError(
                            f"compact raymarch graph retained default {key}")
                print(
                    "GFX_RAYMARCH_EMBED_CHECK: PASS "
                    f"coverage={coverage:.6f} keys={len(section)}")
    except (OSError, RuntimeError, ValueError) as error:
        print(f"GFX_RAYMARCH_EMBED_CHECK: FAIL - {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
