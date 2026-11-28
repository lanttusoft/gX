#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I175 — large guest OBJs must take the async path even when the
#   logical path only resolves through a guest root; the worker is
#   geometry-only and a terminal parse failure must not requeue.
"""Check the asynchronous OBJ path: global threshold, no MTL, no requeue."""

import argparse
from pathlib import Path
import re
import shutil
import sys
import tempfile

import audit_common as audit


OUT = audit.SCRATCH / "obj_async_check"
PAD = "# " + "x" * 1020 + "\n"
TARGET = 5_300_000
SPAWN_RE = re.compile(
    r"GUEST: spawned \d+ x '.*' \(verts (\d+), meshes (\d+),")
SPLIT_RE = re.compile(
    r"MODEL_ASYNC_SPLIT: mesh=(\d+) verts=(\d+) tris=(\d+) material=(\d+)")
SCALE_RE = re.compile(r"MODEL_ASYNC_SCALE: .* scale=([0-9.]+)")
TEXTURE_ID_RE = re.compile(r"MODEL_TEXTURE_ID: id=(\d+) default=(\d+)")
MESH_MAT_RE = re.compile(
    r"GUEST_MESH: index=(\d+) verts=(\d+) tris=(\d+) material=(-?\d+)")
ASYNC_MAP_RE = re.compile(
    r"MODEL_ASYNC_MAP_LOAD: slot=(\w+) id=(\d+) source=(.*)")
SYNC_MAP_RE = re.compile(
    r"MODEL_TEXTURE_MAP: material=(\d+) slot=(\w+) id=(\d+)")


def fixture(path, invalid=False):
    texture = audit.ROOT / "resources/texture/misc/testcard.png"
    path.with_name("red.mtl").write_text(
        f"newmtl red\nKd 1 0 0\nmap_Kd {texture}\n")
    with path.open("w") as stream:
        stream.write("mtllib red.mtl\nusemtl red\no async\n")
        stream.write("v 0 0 0\nv 1 0 0\nv 0 1 0\n")
        stream.write("f 1 2 99\n" if invalid else "f 1 2 3\n")
        written = stream.tell()
        while written < TARGET:
            stream.write(PAD)
            written += len(PAD)


def prefix_fixture(path):
    path.with_name("prefix.mtl").write_text(
        "newmtl red\nKd 1 0 0\nnewmtl blue\nKd 0 0 1\n")
    with path.open("w") as stream:
        stream.write("mtllib prefix.mtl\n")
        stream.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        stream.write("usemtl blue\n")
        stream.write("v 2 0 0\nv 3 0 0\nv 2 1 0\nf 4 5 6\n")
        written = stream.tell()
        while written < TARGET:
            stream.write(PAD)
            written += len(PAD)


PARITY_TEXTURES = {
    "albedo": audit.ROOT / "resources/texture/misc/testcard.png",
    "metalness": audit.ROOT / "resources/texture/gx.png",
    "normal": audit.ROOT / "resources/texture/gx_logo_normal.png",
    "height": audit.ROOT / "resources/texture/gx_logo_height.png",
}


def parity_fixture(path):
    path.with_name("parity.mtl").write_text(
        "newmtl parity\nKd 1 1 1\nKs 0 1 0\nKe 0 0 1\nNs 32\n"
        f"map_Kd {PARITY_TEXTURES['albedo']}\n"
        f"map_Ks {PARITY_TEXTURES['metalness']}\n"
        f"map_bump {PARITY_TEXTURES['normal']}\n"
        f"disp {PARITY_TEXTURES['height']}\n")
    with path.open("w") as stream:
        stream.write("mtllib parity.mtl\nusemtl parity\no parity\n")
        stream.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        written = stream.tell()
        while written < TARGET:
            stream.write(PAD)
            written += len(PAD)


def uniform_normal_fixture(path):
    with path.open("w") as stream:
        stream.write("o uniform\n")
        stream.write("v 0 0 0\nv 1 0 0\nv 0 1 0\n")
        stream.write("vn 0 0 1\nf 1//1 2//1 3//1\n")
        written = stream.tell()
        while written < TARGET:
            stream.write(PAD)
            written += len(PAD)


def relative_fixture(path):
    texture = path.parent / "testcard.png"
    shutil.copyfile(audit.ROOT / "resources/texture/misc/testcard.png",
                    texture)
    subdir = path.parent / "sub"
    subdir.mkdir(parents=True, exist_ok=True)
    (subdir / "rel.mtl").write_text(
        "newmtl rel\nKd 0.5 0.5 0.5\nmap_Kd testcard.png\n")
    with path.open("w") as stream:
        stream.write("mtllib missing.mtl\nmtllib sub/rel.mtl\n")
        stream.write("usemtl rel\no rel\n")
        stream.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        written = stream.tell()
        while written < TARGET:
            stream.write(PAD)
            written += len(PAD)


def boundary_nomtl_fixture(path, pad=False):
    with path.open("w") as stream:
        stream.write("o first\n")
        stream.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        stream.write("o second\n")
        stream.write("v 2 0 0\nv 3 0 0\nv 2 1 0\nf 4 5 6\n")
        if pad:
            written = stream.tell()
            while written < TARGET:
                stream.write(PAD)
                written += len(PAD)


def boundary_fixture(path, pad=False):
    path.with_name("boundary.mtl").write_text(
        "newmtl red\nKd 1 0 0\nnewmtl blue\nKd 0 0 1\n")
    with path.open("w") as stream:
        stream.write("mtllib boundary.mtl\n")
        stream.write("o first\nusemtl red\n")
        stream.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        stream.write("o second\n")
        stream.write("v 2 0 0\nv 3 0 0\nv 2 1 0\nf 4 5 6\n")
        stream.write("usemtl blue\n")
        stream.write("v 4 0 0\nv 5 0 0\nv 4 1 0\nf 7 8 9\n")
        if pad:
            written = stream.tell()
            while written < TARGET:
                stream.write(PAD)
                written += len(PAD)


def multi_fixture(path):
    texture = audit.ROOT / "resources/texture/misc/testcard.png"
    path.with_name("two.mtl").write_text(
        f"newmtl red\nKd 1 0 0\nmap_Kd {texture}\n"
        "newmtl blue\nKd 0 0 1\n")
    with path.open("w") as stream:
        stream.write("mtllib two.mtl\n"
                     "usemtl red\n"
                     "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
                     "usemtl blue\n"
                     "v 2 0 0\nv 3 0 0\nv 2 1 0\nf 4 5 6\n")
        written = stream.tell()
        while written < TARGET:
            stream.write(PAD)
            written += len(PAD)


def run_case(root, model, shots, queue_fail=False, extra_env=None):
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_GUEST_MESH_TRACE": "1",
        "GX_T_MODEL_ASYNC_MATERIAL_TRACE": "1",
        "GX_T_MODEL_ASYNC_SCALE_TRACE": "1",
        "GX_T_MODEL_TEXTURE_TRACE": "1",
        "GX_T_MODEL_PREP_TRACE": "1",
        "GX_ASSETS": str(root),
    }
    if queue_fail:
        environment["GX_T_MODEL_ASYNC_QUEUE_FAIL"] = "1"
    if extra_env:
        environment.update(extra_env)
    environment = audit.scene_env(environment, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=640, height=480, frames=24,
        shot_frame=23, screenshot_dir=shots, timeout=240, check=True,
        extra_args=("--assets", str(root),
                    "--guest-model", f"resources/model/{model}",
                    "--disableAudio"),
        clean=True)
    log = audit.strip_ansi(result.stdout or "")
    (shots / "renderer.log").write_text(log)
    return log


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
        model = root / "model"
        model.mkdir(parents=True, exist_ok=True)
        fixture(model / "large_ok.obj")
        fixture(model / "large_bad.obj", invalid=True)

        shots = run / "positive"
        shots.mkdir()
        log = run_case(root, "large_ok.obj", shots,
                       extra_env={"GX_T_MODEL_UNLOAD_FRAME": "23"})
        if "Assertion" in log:
            raise RuntimeError("positive async OBJ aborted")
        spawn = SPAWN_RE.findall(log)
        if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (0, 0) \
                or "auto=1" not in log:
            raise RuntimeError(f"positive probe counts wrong: {spawn[-1:]}")
        if "MODEL_ASYNC_SCALE: path=" not in log:
            raise RuntimeError("positive async auto-scale missing")
        starts = log.count("Model async parse started")
        completed = log.count("Model async load completed")
        if starts != 1 or completed != 1:
            raise RuntimeError(
                f"positive async arms starts={starts} completed={completed}")
        marker = log.index("Model async parse started")
        after = log[marker:]
        if "TINYOBJ:" in after or "Failed to parse material file" in after:
            raise RuntimeError("async worker still parsed mtllib")
        if "Model async load FAILED" in log:
            raise RuntimeError("positive async load failed")
        if "MODEL_ASYNC_MATERIAL: path=" not in after \
                or "count=1" not in after \
                or "diffuse=(1.000,0.000,0.000)" not in after \
                or "tex=1" not in after:
            raise RuntimeError("async sidecar material was not applied")
        if "MODEL_TEXTURE_OWN: path=" not in after \
                or "count=1" not in after:
            raise RuntimeError("async texture ownership trace missing")
        if "MODEL_PREP: normals=1 tangents=1" not in after:
            raise RuntimeError("async normal/tangent preparation missing")
        if "UVGEN:" not in after:
            raise RuntimeError("async missing-UV fallback was not generated")
        if "MODEL_TEXTURE_UNLOAD: count=1" not in log:
            raise RuntimeError("async texture ownership unload missing")
        texture_ids = TEXTURE_ID_RE.findall(log)
        if not texture_ids or any(
                int(texture_id) == 0 or texture_id == default
                for texture_id, default in texture_ids):
            raise RuntimeError(f"async texture identity wrong: {texture_ids}")
        scales = [float(value) for value in SCALE_RE.findall(log)]
        if not any(abs(value - 1.2) < 1e-4 for value in scales):
            raise RuntimeError(f"async scale wrong: {scales}")

        shots = run / "multi"
        shots.mkdir()
        multi_fixture(model / "multi.obj")
        log = run_case(root, "multi.obj", shots)
        if "Assertion" in log or "Model async load FAILED" in log:
            raise RuntimeError("multi-material async load failed")
        if "MODEL_ASYNC_MATERIAL: path=" not in log \
                or "count=2" not in log or "meshes=2" not in log:
            raise RuntimeError("multi-material async split missing")
        if "MODEL_ASYNC_SCALE: path=" not in log:
            raise RuntimeError("multi-material auto-scale missing")
        if "Model async load completed" not in log \
                or "(2 meshes)" not in log:
            raise RuntimeError("multi-material async did not publish two meshes")
        split_rows = {int(mesh): (int(verts), int(tris), int(material))
                      for mesh, verts, tris, material
                      in SPLIT_RE.findall(log)}
        if split_rows.get(0) != (3, 1, 0) \
                or split_rows.get(1) != (3, 1, 1):
            raise RuntimeError(f"multi-material mesh rows wrong: {split_rows}")
        scales = [float(value) for value in SCALE_RE.findall(log)]
        if not any(abs(value - 0.4) < 1e-4 for value in scales):
            raise RuntimeError(f"multi-material scale wrong: {scales}")

        for tag, failure_env, failure_text in (
            ("mtl_fail", {"GX_T_MODEL_ASYNC_MTL_FAIL": "1"},
             "Out of memory parsing MTL"),
            ("split_fail", {"GX_T_MODEL_ASYNC_SPLIT_FAIL": "1"},
             "async material split OOM"),
            ("material_fail", {"GX_T_MODEL_ASYNC_MATERIAL_FAIL_AT": "2"},
             "async material split OOM"),
        ):
            shots = run / tag
            shots.mkdir()
            log = run_case(root, "multi.obj", shots, extra_env=failure_env)
            if "Assertion" in log:
                raise RuntimeError(f"{tag} aborted")
            if "Model async load FAILED" not in log or failure_text not in log:
                raise RuntimeError(f"{tag} did not fail terminally")
            if "Model async load completed" in log:
                raise RuntimeError(f"{tag} completed a failed model")
            spawn = SPAWN_RE.findall(log)
            if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (0, 0):
                raise RuntimeError(f"{tag} published geometry: {spawn[-1:]}")
            if log.count("Model async parse started") != 1:
                raise RuntimeError(f"{tag} requeued or skipped async")
            if tag in ("split_fail", "material_fail"):
                if "MODEL_TEXTURE_ID: id=" not in log:
                    raise RuntimeError(f"{tag} did not own a texture")
                if "MODEL_TEXTURE_UNLOAD: count=1" not in log:
                    raise RuntimeError(f"{tag} leaked its texture")

        shots = run / "prefix"
        shots.mkdir()
        prefix_fixture(model / "prefix.obj")
        log = run_case(root, "prefix.obj", shots,
                       extra_env={"GX_T_MODEL_UNLOAD_FRAME": "23"})
        if "Assertion" in log or "Model async load FAILED" in log:
            raise RuntimeError("async unassigned-prefix load failed")
        if "diffuse=(0.000,0.000,1.000)" not in log:
            raise RuntimeError("async unassigned prefix did not take blue")
        if "(1 meshes)" not in log:
            raise RuntimeError("async unassigned prefix split unexpectedly")

        shots = run / "parity"
        shots.mkdir()
        parity_fixture(model / "parity.obj")
        log = run_case(root, "parity.obj", shots,
                       extra_env={"GX_T_MODEL_UNLOAD_FRAME": "23"})
        if "Assertion" in log or "Model async load FAILED" in log:
            raise RuntimeError("async MTL parity load failed")
        if "MODEL_ASYNC_MATERIAL: path=" not in log \
                or "textures=4" not in log:
            raise RuntimeError("async MTL map parity missing")
        if "MODEL_TEXTURE_OWN: path=" not in log or "count=4" not in log:
            raise RuntimeError("async MTL parity texture ownership missing")
        if "MODEL_TEXTURE_UNLOAD: count=4" not in log:
            raise RuntimeError("async MTL parity unload missing")
        maps = {slot: (int(texture_id), source)
                for slot, texture_id, source in ASYNC_MAP_RE.findall(log)}
        if set(maps) != set(PARITY_TEXTURES):
            raise RuntimeError(f"async map slots missing: {sorted(maps)}")
        ids = [maps[slot][0] for slot in PARITY_TEXTURES]
        default_ids = {int(default) for _, default
                       in TEXTURE_ID_RE.findall(log)}
        if not default_ids \
                or any(texture_id == 0 or texture_id in default_ids
                       for texture_id in ids) \
                or len(set(ids)) != 4 \
                or ids != sorted(ids):
            raise RuntimeError(f"async map identities wrong: {maps}")
        for slot, texture in PARITY_TEXTURES.items():
            if maps[slot][1] != str(texture):
                raise RuntimeError(
                    f"async {slot} map source wrong: {maps[slot][1]}")

        shots = run / "uniform"
        shots.mkdir()
        uniform_normal_fixture(model / "uniform.obj")
        log = run_case(root, "uniform.obj", shots,
                       extra_env={"GX_T_MODEL_UNLOAD_FRAME": "23"})
        if "Assertion" in log or "Model async load FAILED" in log:
            raise RuntimeError("async uniform-normal load failed")
        uniform_prep = [line for line in log.replace("\r", "\n").splitlines()
                        if "MODEL_PREP: normals=" in line
                        and "uniform.obj" in line]
        if not uniform_prep or "normals=0" not in uniform_prep[-1]:
            raise RuntimeError(
                f"authored uniform normals were regenerated: {uniform_prep}")
        if "UVGEN:" not in log or "uniform.obj" not in log:
            raise RuntimeError("missing-UV fallback was not generated")

        shots = run / "relative"
        shots.mkdir()
        relative_fixture(model / "relative.obj")
        log = run_case(root, "relative.obj", shots)
        if "Assertion" in log or "Model async load FAILED" in log:
            raise RuntimeError("async relative MTL load failed")
        if "diffuse=(0.500,0.500,0.500)" not in log:
            raise RuntimeError("async selected the wrong mtllib line")
        maps = {slot: (int(texture_id), source)
                for slot, texture_id, source in ASYNC_MAP_RE.findall(log)}
        expected = str(model / "testcard.png")
        default_ids = {int(default) for _, default
                       in TEXTURE_ID_RE.findall(log)}
        albedo_id = maps.get("albedo", (0, ""))[0]
        if not default_ids or albedo_id == 0 or albedo_id in default_ids \
                or maps.get("albedo", (0, ""))[1] != expected:
            raise RuntimeError(
                f"async relative map path wrong: {maps.get('albedo')}")

        shots = run / "boundary_sync"
        shots.mkdir()
        boundary_fixture(model / "boundary_sync.obj")
        sync_log = run_case(root, "boundary_sync.obj", shots)
        if "Assertion" in sync_log or "Model load FAILED" in sync_log:
            raise RuntimeError("sync boundary load failed")
        sync_rows = {int(index): (int(verts), int(tris), int(material))
                     for index, verts, tris, material
                     in MESH_MAT_RE.findall(sync_log)}
        if sync_rows != {0: (3, 1, 0), 1: (3, 1, 0), 2: (3, 1, 1)}:
            raise RuntimeError(f"sync boundary rows wrong: {sync_rows}")

        shots = run / "boundary_async"
        shots.mkdir()
        boundary_fixture(model / "boundary.obj", pad=True)
        log = run_case(root, "boundary.obj", shots)
        if "Assertion" in log or "Model async load FAILED" in log:
            raise RuntimeError("async boundary load failed")
        split_rows = {int(mesh): (int(verts), int(tris), int(material))
                      for mesh, verts, tris, material
                      in SPLIT_RE.findall(log)}
        if split_rows != sync_rows:
            raise RuntimeError(
                f"async boundary rows differ: {split_rows} != {sync_rows}")

        shots = run / "boundary_nomtl_sync"
        shots.mkdir()
        boundary_nomtl_fixture(model / "boundary_nomtl_sync.obj")
        sync_log = run_case(root, "boundary_nomtl_sync.obj", shots)
        if "Assertion" in sync_log or "Model load FAILED" in sync_log:
            raise RuntimeError("sync zero-material boundary load failed")
        sync_rows = {int(index): (int(verts), int(tris), int(material))
                     for index, verts, tris, material
                     in MESH_MAT_RE.findall(sync_log)}
        if sync_rows != {0: (3, 1, 0), 1: (3, 1, 0)}:
            raise RuntimeError(f"sync zero-material rows wrong: {sync_rows}")

        shots = run / "boundary_nomtl_async"
        shots.mkdir()
        boundary_nomtl_fixture(model / "boundary_nomtl.obj", pad=True)
        log = run_case(root, "boundary_nomtl.obj", shots)
        if "Assertion" in log or "Model async load FAILED" in log:
            raise RuntimeError("async zero-material boundary load failed")
        split_rows = {int(mesh): (int(verts), int(tris), int(material))
                      for mesh, verts, tris, material
                      in SPLIT_RE.findall(log)}
        if split_rows != sync_rows:
            raise RuntimeError(
                f"async zero-material rows differ: {split_rows} != {sync_rows}")

        shots = run / "negative"
        shots.mkdir()
        log = run_case(root, "large_bad.obj", shots)
        if "Assertion" in log:
            raise RuntimeError("negative async OBJ aborted")
        spawn = SPAWN_RE.findall(log)
        if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (0, 0):
            raise RuntimeError(f"negative probe counts wrong: {spawn[-1:]}")
        starts = log.count("Model async parse started")
        completed = log.count("Model async load completed")
        if starts != 1 or completed != 0:
            raise RuntimeError(
                f"terminal async requeued: starts={starts} completed={completed}")
        if "MODEL: async load failed" not in log:
            raise RuntimeError("negative async failure was not reported")

        shots = run / "queue_fallback"
        shots.mkdir()
        log = run_case(root, "large_ok.obj", shots, queue_fail=True)
        if "Model async parse started" in log:
            raise RuntimeError("forced admission failure still started async")
        if "async admission rejected" not in log:
            raise RuntimeError("forced admission failure was not traced")
        if "Model loaded in" not in log or "Model load FAILED" in log:
            raise RuntimeError("async admission failure did not fall back to sync")
        if "MODEL_ASYNC_SCALE: path=" not in log:
            raise RuntimeError("sync fallback auto-scale missing")
        spawn = SPAWN_RE.findall(log)
        if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (0, 0):
            raise RuntimeError(f"queue-fallback probe counts wrong: {spawn[-1:]}")

        print("OBJ_ASYNC_CHECK: PASS verts=3 meshes=1 "
              "async=1/1 terminal_starts=1 geometry_only=1 "
              "material=1 multi=2 auto_scale=1 mtl_fail=1 split_fail=1 "
              "texture_owner=1 prep=1 material_parity=4 prefix_parity=1 "
              "boundary_parity=1 nomtl_parity=1 relative_map=1 "
              "uniform_normal=1 uvgen=1 material_fail=1 "
              "queue_fallback=1")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"OBJ_ASYNC_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
