#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I175 — sync raylib LoadOBJ must accept 6/47-corner faces and split
#   the six-gon and 47-gon objects into separate emitted meshes.
"""Check the synchronous OBJ path with a 6-gon and a 47-gon object."""

import argparse
import re
from pathlib import Path
import sys
import tempfile

import audit_common as audit


OUT = audit.SCRATCH / "obj_ngon_check"
SPAWN_RE = re.compile(
    r"GUEST: spawned \d+ x '.*' \(verts (\d+), meshes (\d+),")
MESH_RE = re.compile(r"GUEST_MESH: index=(\d+) verts=(\d+) tris=(\d+)")


def fixture(path):
    lines = ["o six"]
    for i in range(6):
        lines.append(f"v {i} 0 0")
    lines.append("f 1 2 3 4 5 6")
    lines.append("o big")
    for i in range(47):
        lines.append(f"v {i + 6} 1 0")
    lines.append("f " + " ".join(str(i + 7) for i in range(47)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=OUT))
    try:
        root = run / "guest"
        obj = root / "model" / "ngon_two.obj"
        fixture(obj)
        shots = run / "shots"
        shots.mkdir()
        environment = audit.scene_env({
            "GX_FIXED_DT": "0.0166666667",
            "GX_T_BLOOM": "0",
            "GX_T_TAA": "0",
            "GX_T_FOG": "0",
            "GX_T_SSAO": "0",
            "GX_T_GUEST_MESH_TRACE": "1",
            "GX_ASSETS": str(root),
        }, clean=True)
        result = audit.run_scene(
            "--gfx", environment, width=640, height=480, frames=31,
            shot_frame=30, screenshot_dir=shots, timeout=180, check=True,
            extra_args=("--assets", str(root), "--guest-model",
                "resources/model/ngon_two.obj", "--disableAudio"),
            clean=True)
        log = audit.strip_ansi(result.stdout or "")
        (run / "renderer.log").write_text(log)
        if "Assertion" in log or "Failed to load" in log:
            raise RuntimeError("sync OBJ load failed or aborted")
        spawn = SPAWN_RE.findall(log)
        if not spawn:
            raise RuntimeError("GUEST: spawned trace missing")
        verts, meshes = (int(value) for value in spawn[-1])
        if verts != 147 or meshes != 2:
            raise RuntimeError(
                f"guest counts wrong: verts={verts} meshes={meshes}")
        mesh_rows = {int(index): (int(v), int(t))
                     for index, v, t in MESH_RE.findall(log)}
        if mesh_rows.get(0) != (12, 4) or mesh_rows.get(1) != (135, 45):
            raise RuntimeError(f"emitted mesh split wrong: {mesh_rows}")
        print("OBJ_NGON_CHECK: PASS "
              f"verts={verts} meshes={meshes} "
              f"mesh0={mesh_rows[0]} mesh1={mesh_rows[1]}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"OBJ_NGON_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
