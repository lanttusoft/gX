#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I175 — every sync OBJ builder allocation must fail closed without
#   publishing partial geometry; the guest probe and the spawned model both
#   unwind cleanly and the process keeps running.
"""Inject each sync OBJ builder allocation failure and require a clean miss."""

import argparse
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

import audit_common as audit


OUT = audit.SCRATCH / "obj_alloc_check"
SPAWN_RE = re.compile(
    r"GUEST: spawned \d+ x '.*' \(verts (\d+), meshes (\d+),")
ALLOC_RE = re.compile(r"OBJ_ALLOC: path=.* calls=(\d+) meshes=(\d+)")


def fixture(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")


def material_fixture(path):
    path.with_name("material.mtl").write_text(
        "newmtl red\nKd 1 0 0\nnewmtl blue\nKd 0 0 1\n")
    path.write_text(
        "mtllib material.mtl\nusemtl red\n"
        "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
        "usemtl blue\nv 2 0 0\nv 3 0 0\nv 2 1 0\nf 4 5 6\n")


def run_case(root, tag, model="alloc.obj", extra_env=None):
    values = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_GUEST_MESH_TRACE": "1",
        "GX_T_OBJ_ALLOC_TRACE": "1",
        "GX_ASSETS": str(root),
    }
    if extra_env:
        values.update(extra_env)
    environment = audit.scene_env(values, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=320, height=240, frames=6,
        timeout=120, check=True,
        extra_args=("--assets", str(root),
                    "--guest-model", f"resources/model/{model}",
                    "--disableAudio", "--logLevel", "trace3"),
        clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (OUT / f"{tag}.log").write_text(log)
    return log


def spawn_counts(log):
    spawn = SPAWN_RE.findall(log)
    if not spawn:
        raise RuntimeError("GUEST: spawned trace missing")
    return int(spawn[-1][0]), int(spawn[-1][1])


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
        fixture(root / "model/alloc.obj")
        material_fixture(root / "model/material.obj")

        control = run_case(root, "control")
        if "Assertion" in control or "OBJ build allocation failed" in control:
            raise RuntimeError("control sync OBJ build failed")
        if spawn_counts(control) != (3, 1):
            raise RuntimeError(f"control geometry wrong: {spawn_counts(control)}")
        alloc = ALLOC_RE.search(control)
        if not alloc:
            raise RuntimeError("control OBJ_ALLOC trace missing")
        calls, meshes = (int(value) for value in alloc.groups())
        if meshes != 1 or calls < 6:
            raise RuntimeError(f"control allocation shape wrong: {calls}/{meshes}")

        for fault in range(1, calls + 1):
            log = run_case(root, f"fail_{fault}", "alloc.obj",
                           {"GX_T_OBJ_ALLOC_FAIL_AT": str(fault)})
            if "Assertion" in log:
                raise RuntimeError(f"allocation fault {fault} aborted")
            if f"injected allocation failure {fault}" not in log:
                raise RuntimeError(f"allocation fault {fault} was not injected")
            if "OBJ build allocation failed" not in log:
                raise RuntimeError(f"allocation fault {fault} did not unwind")
            if "OBJ_ALLOC:" in log:
                raise RuntimeError(f"allocation fault {fault} published a build")
            if spawn_counts(log) != (0, 0):
                raise RuntimeError(
                    f"allocation fault {fault} published geometry: "
                    f"{spawn_counts(log)}")

        overrun = run_case(root, "overrun", "alloc.obj",
                           {"GX_T_OBJ_ALLOC_FAIL_AT": str(calls + 1)})
        if "injected allocation failure" in overrun:
            raise RuntimeError("allocation overrun still injected a failure")
        if spawn_counts(overrun) != (3, 1):
            raise RuntimeError(
                f"allocation overrun geometry wrong: {spawn_counts(overrun)}")

        material_control = run_case(root, "material_control", "material.obj")
        if spawn_counts(material_control) != (6, 2):
            raise RuntimeError(
                f"material control geometry wrong: "
                f"{spawn_counts(material_control)}")

        for fault in (1, 2):
            log = run_case(root, f"material_fail_{fault}", "material.obj",
                           {"GX_T_OBJ_MATERIAL_FAIL_AT": str(fault)})
            if "Assertion" in log:
                raise RuntimeError(f"material fault {fault} aborted")
            if f"injected material allocation failure {fault}" not in log:
                raise RuntimeError(
                    f"material fault {fault} was not injected")
            if "OBJ build allocation failed" not in log:
                raise RuntimeError(f"material fault {fault} did not unwind")
            if spawn_counts(log) != (0, 0):
                raise RuntimeError(
                    f"material fault {fault} published geometry: "
                    f"{spawn_counts(log)}")

        probe = run / "tinyobj_alloc_probe"
        compile_result = subprocess.run(
            [os.environ.get("CC", "cc"), "-std=gnu11", "-O1",
             "-Wno-unused-function", "-Wno-unused-parameter",
             str(audit.ROOT / "scripts/tinyobj_alloc_probe.c"),
             "-o", str(probe)],
            cwd=audit.ROOT, text=True, capture_output=True)
        if compile_result.returncode != 0:
            raise RuntimeError(
                f"tinyobj probe build failed: {compile_result.stderr[-800:]}")
        probe_dir = run / "tinyobj"
        probe_dir.mkdir()
        probe_result = subprocess.run(
            [str(probe), str(probe_dir)], cwd=audit.ROOT,
            text=True, capture_output=True)
        probe_line = re.search(
            r"TINYOBJ_ALLOC_PROBE: PASS calls=(\d+) faults=(\d+) "
            r"optional=(\d+)", probe_result.stdout)
        if probe_result.returncode != 0 or not probe_line:
            raise RuntimeError(
                f"tinyobj probe failed: {probe_result.stderr[-800:]}")
        tinyobj_calls = int(probe_line.group(1))
        if tinyobj_calls == 0:
            raise RuntimeError("tinyobj probe reported no allocations")

        print("OBJ_ALLOC_CHECK: PASS "
              f"calls={calls} faults={calls} overrun=1 material_faults=2 "
              f"tinyobj_calls={tinyobj_calls}")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"OBJ_ALLOC_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
