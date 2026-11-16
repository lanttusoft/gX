#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: public reflection-independence gate. The shipped reflection lab is
#   rendered with SSR-only, planar-only, both and neither; SSR-only must change
#   the image without creating a planar capture, and the two effects must add
#   independently. No private art preset is required.
"""Check that SSR and planar reflections are independently selectable."""

import argparse
import copy
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


ROOT = audit.ROOT
BIN = audit.BIN
OUT = Path("/tmp/opencode/reflection_independence")
PRESET = ROOT / "resources" / "tools" / "gfx_reflection_lab.json"
WIDTH = 1024
HEIGHT = 768
FRAME = 30
GL_ERROR = re.compile(
    r"GL_DEBUG \[HIGH\].*GL_INVALID_OPERATION|"
    r"\bGL_INVALID_OPERATION\b|"
    r"\b0x502\b")


def variant(source, ssr, planar):
    document = copy.deepcopy(source)
    document["state"].update({
        "ENABLE_SSR": bool(ssr),
        "ENABLE_PLANAR_REFLECTIONS": bool(planar),
        "ENABLE_SSR_AUXVIEW": False,
        "ENABLE_REFLECTIONS": False,
        "ENABLE_TAA": False,
    })
    for model in document["models"]:
        params = model["params"]
        if "planarReflection" in params:
            params["planarReflection"] = (bool(planar)
                and bool(params.get("planarReflection", False)))
        params["receiveSSR"] = (bool(ssr)
            and float(params.get("metalness", 0.0)) > 0.5)
        params["enableReflections"] = False
    return document


def has_planar_capture(log):
    return "ORACLEDUMP f=" in log


def capture(run, tag, document, binary):
    directory = run / tag
    directory.mkdir()
    preset = run / f"{tag}.json"
    preset.write_text(json.dumps(document))
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_GFX_PRESET_LOAD": str(preset),
        "GX_DOCK_TRACE": "1",
        "GX_AI_INPUT": "0.2 key 295 1",
        "GX_NO_SETTINGS_SAVE": "1",
    }, clean=True)
    result = audit.run_scene(
        "--gfx", environment, binary=binary, width=WIDTH, height=HEIGHT,
        frames=FRAME + 1, shot_frame=FRAME, screenshot_dir=directory,
        timeout=180, check=True, extra_args=("--gfx-editor",))
    log = audit.strip_ansi(result.stdout or "")
    (directory / "renderer.log").write_text(log)
    errors = GL_ERROR.findall(log)
    if errors:
        raise RuntimeError(
            f"{tag}: {len(errors)} GL error line(s): {errors[0]}")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError(f"{tag}: no screenshot")
    image = audit.load_rgb(shot)
    x, y, width, height = audit.dock_viewport(
        log, image.shape[1], image.shape[0])
    return image[y:y + height, x:x + width], has_planar_capture(log)


def compare(first, second):
    if first.shape != second.shape:
        raise RuntimeError(
            f"reflection capture size mismatch: {first.shape} vs {second.shape}")
    delta = np.abs(first - second)
    return {
        "max": float(delta.max()),
        "mean": float(delta.mean()),
        "changed_2": int((delta.max(axis=2) > 2.0).sum()),
        "fraction": float((delta.max(axis=2) > 2.0).mean()),
    }


def require_change(label, metrics, mean, fraction):
    if metrics["mean"] < mean or metrics["fraction"] < fraction:
        raise RuntimeError(f"{label}: reflection effect too small: {metrics}")


def require_exact(label, metrics):
    if metrics["max"] != 0.0 or metrics["changed_2"] != 0:
        raise RuntimeError(f"{label}: repeat is not exact: {metrics}")


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    source = json.loads(PRESET.read_text())
    captures = {}
    for tag, ssr, planar in (
            ("neither", False, False),
            ("ssr", True, False),
            ("planar", False, True),
            ("both", True, True),
            ("ssr_repeat", True, False)):
        captures[tag] = capture(
            run, tag, variant(source, ssr, planar), binary)
    images = {tag: value[0] for tag, value in captures.items()}
    planar_flags = {tag: value[1] for tag, value in captures.items()}
    metrics = {
        "planar_vs_neither": compare(images["planar"], images["neither"]),
        "ssr_vs_neither": compare(images["ssr"], images["neither"]),
        "both_vs_planar": compare(images["both"], images["planar"]),
        "both_vs_ssr": compare(images["both"], images["ssr"]),
        "repeat": compare(images["ssr_repeat"], images["ssr"]),
    }
    failures = []
    try:
        if planar_flags["ssr"] or planar_flags["neither"]:
            raise RuntimeError("SSR-only/neither unexpectedly created a planar capture")
        if not planar_flags["planar"] or not planar_flags["both"]:
            raise RuntimeError("planar-only/both did not create a planar capture")
        require_change("planar_vs_neither", metrics["planar_vs_neither"],
                       2.0, 0.05)
        require_change("ssr_vs_neither", metrics["ssr_vs_neither"],
                       0.2, 0.01)
        require_change("both_vs_planar", metrics["both_vs_planar"],
                       0.2, 0.01)
        require_change("both_vs_ssr", metrics["both_vs_ssr"],
                       2.0, 0.05)
        require_exact("repeat", metrics["repeat"])
    except RuntimeError as error:
        failures.append(str(error))
    (run / "report.json").write_text(json.dumps(metrics, indent=2) + "\n")
    if failures:
        raise RuntimeError("; ".join(failures) + f"; evidence retained at {run}")
    print("REFLECTION_INDEPENDENCE_CHECK: PASS "
          f"planar={metrics['planar_vs_neither']['mean']:.2f} "
          f"ssr={metrics['ssr_vs_neither']['mean']:.2f} "
          f"ssr-add={metrics['both_vs_planar']['mean']:.2f} "
          f"planar-add={metrics['both_vs_ssr']['mean']:.2f} repeat exact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"REFLECTION_INDEPENDENCE_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        with audit.settings_preserved():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError) as error:
        print(f"REFLECTION_INDEPENDENCE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
