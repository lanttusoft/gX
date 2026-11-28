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
