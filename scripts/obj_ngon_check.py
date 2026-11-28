#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I175 — sync raylib LoadOBJ must accept 6/47-corner faces, split the
#   two objects into emitted meshes, and reject invalid indices/overlong
#   declarations instead of publishing shifted or partial geometry.
"""Check the synchronous OBJ path, positive and negative arms."""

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
MESH_MAT_RE = re.compile(
    r"GUEST_MESH: index=(\d+) verts=(\d+) tris=(\d+) material=(-?\d+)")


def positive_fixture(path):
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


def invalid_index_fixture(path):
    path.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 99\n")


def zero_index_fixture(path):
    path.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 0 1 2\n")


def overlong_declaration_fixture(path):
    lines = ["v 0 0 0", "v 1 0 0", "v 0 1 0", "f 1 2 3", "v" + " 1" * 2200]
    path.write_text("\n".join(lines) + "\n")


def long_mtl_fixture(obj_path, mtl_path):
    mtl_path.write_text("newmtl " + "m" * 5000 + "\nKd 1 0 1\n")
    obj_path.write_text(
        f"mtllib {mtl_path.resolve()}\n"
        "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")


def many_mtl_fixture(obj_path, mtl_path):
    with mtl_path.open("w") as stream:
        for index in range(10):
            stream.write(f"newmtl m{index}\nKd 0.5 0.5 0.5\n")
    obj_path.write_text(
        f"mtllib {mtl_path.resolve()}\n"
        "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")


def multi_mtl_fixture(obj_path, mtl_path):
    mtl_path.write_text(
        "newmtl red\nKd 1 0 0\nnewmtl blue\nKd 0 0 1\n")
    obj_path.write_text(
        f"mtllib {mtl_path.resolve()}\nusemtl red\n"
        "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
        "usemtl blue\n"
        "v 2 0 0\nv 3 0 0\nv 2 1 0\nf 4 5 6\n")


def texture_fixture(obj_path, mtl_path):
    textures = {
        "albedo": audit.ROOT / "resources/texture/misc/testcard.png",
        "metalness": audit.ROOT / "resources/texture/gx.png",
        "normal": audit.ROOT / "resources/texture/gx_logo_normal.png",
        "height": audit.ROOT / "resources/texture/gx_logo_height.png",
    }
    mtl_path.write_text(
        f"newmtl tex\nKd 1 1 1\nKs 0 1 0\nKe 0 0 1\nNs 32\n"
        f"map_Kd {textures['albedo'].resolve()}\n"
        f"map_Ks {textures['metalness'].resolve()}\n"
        f"map_bump {textures['normal'].resolve()}\n"
        f"disp {textures['height'].resolve()}\n")
    obj_path.write_text(
        f"mtllib {mtl_path.resolve()}\nusemtl tex\n"
        "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")


def uniform_fixture(path):
    path.write_text(
        "o uniform\nv 0 0 0\nv 1 0 0\nv 0 1 0\n"
        "vn 0 0 1\nf 1//1 2//1 3//1\n")


def run_case(root, model, shots, tag, extra_env=None):
    values = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_T_BLOOM": "0",
        "GX_T_TAA": "0",
        "GX_T_FOG": "0",
        "GX_T_SSAO": "0",
        "GX_T_GUEST_MESH_TRACE": "1",
        "GX_T_MODEL_PREP_TRACE": "1",
        "GX_ASSETS": str(root),
    }
    if extra_env:
        values.update(extra_env)
    environment = audit.scene_env(values, clean=True)
    result = audit.run_scene(
        "--gfx", environment, width=640, height=480, frames=31,
        shot_frame=30, screenshot_dir=shots, timeout=180, check=True,
        extra_args=("--assets", str(root), "--guest-model",
            f"resources/model/{model}", "--disableAudio"),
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
        positive_fixture(model / "ngon_two.obj")

        shots = run / "positive"
        shots.mkdir()
        log = run_case(root, "ngon_two.obj", shots, "positive")
        if "Assertion" in log or "Failed to load" in log:
            raise RuntimeError("positive sync OBJ load failed or aborted")
        spawn = SPAWN_RE.findall(log)
        if not spawn:
            raise RuntimeError("positive GUEST: spawned trace missing")
        verts, meshes = (int(value) for value in spawn[-1])
        if verts != 147 or meshes != 2:
            raise RuntimeError(
                f"positive guest counts wrong: verts={verts} meshes={meshes}")
        mesh_rows = {int(index): (int(v), int(t))
                     for index, v, t in MESH_RE.findall(log)}
        if mesh_rows.get(0) != (12, 4) or mesh_rows.get(1) != (135, 45):
            raise RuntimeError(f"emitted mesh split wrong: {mesh_rows}")

        shots = run / "invalid_index"
        shots.mkdir()
        invalid_index_fixture(model / "bad_index.obj")
        log = run_case(root, "bad_index.obj", shots, "invalid_index")
        if "Assertion" in log:
            raise RuntimeError("invalid-index arm aborted")
        spawn = SPAWN_RE.findall(log)
        if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (0, 0):
            raise RuntimeError(
                f"invalid-index arm published geometry: {spawn[-1:]}")

        shots = run / "zero_index"
        shots.mkdir()
        zero_index_fixture(model / "zero_index.obj")
        log = run_case(root, "zero_index.obj", shots, "zero_index")
        if "Assertion" in log:
            raise RuntimeError("zero-index arm aborted")
        spawn = SPAWN_RE.findall(log)
        if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (0, 0):
            raise RuntimeError(
                f"zero-index arm published geometry: {spawn[-1:]}")

        shots = run / "overlong"
        shots.mkdir()
        overlong_declaration_fixture(model / "long_decl.obj")
        log = run_case(root, "long_decl.obj", shots, "overlong")
        if "Assertion" in log:
            raise RuntimeError("overlong-declaration arm aborted")
        spawn = SPAWN_RE.findall(log)
        if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (0, 0):
            raise RuntimeError(
                f"overlong arm published geometry: {spawn[-1:]}")

        shots = run / "long_mtl"
        shots.mkdir()
        long_mtl_fixture(model / "long_mtl.obj", model / "long_mtl.mtl")
        log = run_case(root, "long_mtl.obj", shots, "long_mtl")
        if "Assertion" in log:
            raise RuntimeError("long-MTL arm aborted")
        spawn = SPAWN_RE.findall(log)
        if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (3, 1):
            raise RuntimeError(
                f"long-MTL arm published wrong geometry: {spawn[-1:]}")

        shots = run / "many_mtl"
        shots.mkdir()
        many_mtl_fixture(model / "many_mtl.obj", model / "many_mtl.mtl")
        log = run_case(root, "many_mtl.obj", shots, "many_mtl",
                       {"GX_T_MTL_HASH_CAPACITY": "4"})
        if "Assertion" in log:
            raise RuntimeError("many-MTL arm aborted")
        spawn = SPAWN_RE.findall(log)
        if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (3, 1):
            raise RuntimeError(
                f"many-MTL arm published wrong geometry: {spawn[-1:]}")

        shots = run / "multi_mtl"
        shots.mkdir()
        multi_mtl_fixture(model / "multi_mtl.obj", model / "multi_mtl.mtl")
        log = run_case(root, "multi_mtl.obj", shots, "multi_mtl")
        if "Assertion" in log:
            raise RuntimeError("multi-MTL sync arm aborted")
        spawn = SPAWN_RE.findall(log)
        if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (6, 2):
            raise RuntimeError(
                f"multi-MTL arm published wrong geometry: {spawn[-1:]}")
        material_rows = {int(index): (int(verts), int(tris), int(material))
                         for index, verts, tris, material
                         in MESH_MAT_RE.findall(log)}
        if material_rows.get(0) != (3, 1, 0) \
                or material_rows.get(1) != (3, 1, 1):
            raise RuntimeError(f"multi-MTL mesh materials wrong: {material_rows}")

        shots = run / "textured"
        shots.mkdir()
        texture_fixture(model / "textured.obj", model / "textured.mtl")
        log = run_case(root, "textured.obj", shots, "textured",
                       {"GX_T_MODEL_TEXTURE_TRACE": "1"})
        if "Assertion" in log:
            raise RuntimeError("textured sync arm aborted")
        if "MODEL_TEXTURE_OWN: " not in log or "count=4" not in log:
            raise RuntimeError("sync texture ownership trace missing")
        if "MODEL_TEXTURE_UNLOAD: count=4" not in log:
            raise RuntimeError("sync texture ownership unload missing")
        if "UVGEN:" not in log or "textured.obj" not in log:
            raise RuntimeError("sync missing-UV fallback was not generated")
        texture_ids = re.findall(
            r"MODEL_TEXTURE_ID: id=(\d+) default=(\d+)", log)
        if len(texture_ids) < 4 or any(
                int(texture_id) == 0 or texture_id == default
                for texture_id, default in texture_ids):
            raise RuntimeError(f"sync texture identity wrong: {texture_ids}")
        map_ids = {}
        for material, slot, texture_id in re.findall(
                r"MODEL_TEXTURE_MAP: material=(\d+) slot=(\w+) id=(\d+)",
                log):
            if material == "0":
                map_ids[slot] = int(texture_id)
        default_ids = {int(default) for _, default in texture_ids}
        if set(map_ids) != {"albedo", "metalness", "normal", "height"} \
                or not default_ids \
                or any(value == 0 or value in default_ids
                       for value in map_ids.values()) \
                or len(set(map_ids.values())) != 4:
            raise RuntimeError(f"sync map identities wrong: {map_ids}")
        spawn = SPAWN_RE.findall(log)
        if not spawn or (int(spawn[-1][0]), int(spawn[-1][1])) != (3, 1):
            raise RuntimeError(
                f"textured arm published wrong geometry: {spawn[-1:]}")

        shots = run / "uniform"
        shots.mkdir()
        uniform_fixture(model / "uniform.obj")
        log = run_case(root, "uniform.obj", shots, "uniform")
        if "Assertion" in log or "Model load FAILED" in log:
            raise RuntimeError("uniform-normal sync load failed")
        uniform_prep = [line for line in log.replace("\r", "\n").splitlines()
                        if "MODEL_PREP: normals=" in line
                        and "uniform.obj" in line]
        if not uniform_prep or "normals=0" not in uniform_prep[-1]:
            raise RuntimeError(
                f"sync authored normals were regenerated: {uniform_prep}")

        print("OBJ_NGON_CHECK: PASS "
              f"verts={verts} meshes={meshes} "
              f"mesh0={mesh_rows[0]} mesh1={mesh_rows[1]} "
              "invalid_index=0/0 zero_index=0/0 overlong=0/0 "
              "mtl_long=1 mtl_grow=1 texture_owner=4 map_parity=4 "
              "uniform_normal=1 uvgen=1 mesh_materials=0,1")
        return 0
    except (OSError, RuntimeError) as error:
        print(f"OBJ_NGON_CHECK: FAIL — {error}", file=sys.stderr)
        print(f"EVIDENCE: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
