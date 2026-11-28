#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I175 — display-free contract for sync OBJ builder allocation cleanup.
"""Pin the injected allocator, staged cleanup and gate registration."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
RMODELS = (ROOT / "external/raylib/src/rmodels.c").read_text()
TINYOBJ = (ROOT / "external/raylib/src/external/tinyobj_loader_c.h").read_text()
PROBE = (ROOT / "scripts/tinyobj_alloc_probe.c").read_text()
BACKEND_MODEL = (ROOT / "src/backend/raylib/raylib_wrappers_model.c").read_text()
RHI_MESH = (ROOT / "src/rhi/rhi_mesh.c").read_text()
GFX_MODEL = (ROOT / "src/renderer/gfx/model.c").read_text()
WRAPPER = (ROOT / "src/wrappers/model.c").read_text()
GATE = (ROOT / "scripts/obj_alloc_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()


class ObjAllocContract(unittest.TestCase):
    def test_builder_allocations_are_checked(self):
        self.assertIn("GX_T_OBJ_ALLOC_FAIL_AT", RMODELS)
        self.assertIn("GX_T_OBJ_ALLOC_TRACE", RMODELS)
        self.assertIn("OBJ_ALLOC: path=%s calls=%u meshes=%d", RMODELS)
        self.assertIn("injected allocation failure %u", RMODELS)
        self.assertIn("OBJLoadAlloc(", RMODELS)
        self.assertIn("model.meshes = (Mesh *)OBJLoadAlloc(", RMODELS)
        self.assertIn("model.materials = (Material *)OBJLoadAlloc(", RMODELS)
        self.assertIn("model.meshMaterial = (int *)OBJLoadAlloc(", RMODELS)
        self.assertIn("localMeshVertexCounts = (unsigned int *)OBJLoadAlloc(", RMODELS)
        self.assertIn("goto obj_fail", RMODELS)
        self.assertIn("OBJLoadDiscardModel(&model)", RMODELS)
        self.assertIn("OBJ build allocation failed", RMODELS)
        self.assertIn("GX_T_OBJ_MATERIAL_FAIL_AT", RMODELS)
        self.assertIn("injected material allocation failure %u", RMODELS)
        self.assertIn("materials[m].maps == NULL", RMODELS)
        self.assertIn("MATERIAL: map allocation failed", RMODELS)
        self.assertIn("all map arrays exist before any texture is loaded",
                      RMODELS)

    def test_tinyobj_parser_unwinds_every_allocation(self):
        self.assertIn("obj_oom:", TINYOBJ)
        self.assertIn("goto obj_oom", TINYOBJ)
        self.assertIn("TINYOBJ_ERROR_OUT_OF_MEMORY", TINYOBJ)
        self.assertIn("tinyobj_attrib_init(attrib);", TINYOBJ)
        self.assertIn("TINYOBJ_MALLOC ProbeMalloc", PROBE)
        self.assertIn("TINYOBJ_CALLOC ProbeCalloc", PROBE)
        self.assertIn("TINYOBJ_REALLOC ProbeRealloc", PROBE)
        self.assertIn("TINYOBJ_FREE(*buf)", TINYOBJ)
        self.assertIn("malloc=%zu calloc=%zu realloc=%zu", PROBE)
        self.assertIn("TINYOBJ_ALLOC_PROBE: PASS", PROBE)
        self.assertIn("EOF after a partial line", TINYOBJ)
        self.assertIn("preamble fields before the first newmtl", TINYOBJ)
        self.assertIn("no newmtl: release preamble map names", TINYOBJ)
        self.assertIn("final MTL line was not parsed", PROBE)
        self.assertIn("preamble.png", PROBE)
        self.assertIn("sizeof(LineInfo)", TINYOBJ)
        self.assertIn("sizeof(Command)", TINYOBJ)
        self.assertIn("tinyobj_alloc_probe.c", GATE)
        self.assertIn("tinyobj_calls=", GATE)
        self.assertIn("scripts/tinyobj_alloc_probe.c", MANIFEST)

    def test_post_build_oom_boundaries_are_guarded(self):
        self.assertIn("if (model.materials == NULL)", RMODELS)
        self.assertIn("if (model.materials[0].maps == NULL)", RMODELS)
        self.assertIn("if (model.meshMaterial == NULL)", RMODELS)
        self.assertIn("if (mesh->vboId == NULL) return;", RMODELS)
        self.assertIn("if (material.maps == NULL) return material;",
                      BACKEND_MODEL)
        self.assertIn("if (mesh->vboId == NULL) return;", RHI_MESH)
        self.assertIn("if (mesh->vaoId == 0)", RHI_MESH)
        self.assertIn("if (generatedNormals == NULL)", WRAPPER)
        self.assertIn("gX_Model_SanitizeMissingNormals", WRAPPER)
        self.assertIn("free(oldNormals)", WRAPPER)
        self.assertIn("free(weldHead);", WRAPPER)
        self.assertIn("a second unload/reload must not free the same model",
                      GFX_MODEL)

    def test_partial_meshes_and_arrays_are_freed(self):
        self.assertIn("MemFree(model->meshes[i].vertices)", RMODELS)
        self.assertIn("MemFree(model->meshes[i].normals)", RMODELS)
        self.assertIn("MemFree(model->meshes[i].texcoords)", RMODELS)
        self.assertIn("MemFree(model->meshes[i].colors)", RMODELS)
        self.assertIn("MemFree(model->materials[i].maps)", RMODELS)
        self.assertIn("MemFree(model->meshMaterial)", RMODELS)
        self.assertIn("MemFree(localMeshVertexCounts)", RMODELS)
        self.assertIn("UINT_MAX/(3*sizeof(float))", RMODELS)

    def test_gate_injects_every_builder_allocation(self):
        self.assertIn("OBJ_ALLOC_CHECK", GATE)
        self.assertIn("GX_T_OBJ_ALLOC_FAIL_AT", GATE)
        self.assertIn("range(1, calls + 1)", GATE)
        self.assertIn("GX_T_OBJ_MATERIAL_FAIL_AT", GATE)
        self.assertIn("material_faults=2", GATE)
        self.assertIn("published a build", GATE)
        self.assertIn("[gate.obj-alloc]", MANIFEST)
        self.assertIn("obj-alloc-check", MAKEFILE)


if __name__ == "__main__":
    unittest.main()
