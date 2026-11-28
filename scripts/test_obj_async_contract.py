#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I175 — display-free contract for the async OBJ path.
"""Pin the global threshold, geometry-only worker and terminal failure."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
TINYOBJ = (ROOT / "external/raylib/src/external/tinyobj_loader_c.h").read_text()
RMODELS = (ROOT / "external/raylib/src/rmodels.c").read_text()
RCORE = (ROOT / "external/raylib/src/rcore.c").read_text()
WRAPPER = (ROOT / "src/wrappers/model.c").read_text()
GFX_MODEL = (ROOT / "src/renderer/gfx/model.c").read_text()
GATE = (ROOT / "scripts/obj_async_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()


class ObjAsyncContract(unittest.TestCase):
    def test_async_worker_is_geometry_only(self):
        self.assertIn("TINYOBJ_FLAG_NO_MTL", TINYOBJ)
        self.assertIn("TINYOBJ_FLAG_NO_MTL", WRAPPER)
        self.assertIn("!(flags & TINYOBJ_FLAG_NO_MTL)", TINYOBJ)
        self.assertIn("TINYOBJ_FLAG_TRIANGULATE", WRAPPER)
        self.assertIn("allowMtl ? 0u", WRAPPER)
        self.assertIn("TINYOBJ_FLAG_NO_MTL", WRAPPER)

    def test_async_sidecar_material_is_applied(self):
        self.assertIn("gX_Model_AsyncParseMaterial", WRAPPER)
        self.assertIn("gX_Model_ObjFindMtlLib", WRAPPER)
        self.assertIn("gX_Model_ObjResolve", WRAPPER)
        self.assertIn("MODEL_ASYNC_MATERIAL", WRAPPER)
        self.assertIn("GX_T_MODEL_ASYNC_MATERIAL_TRACE", WRAPPER)
        self.assertIn("material=1", GATE)
        self.assertIn("diffuse=(1.000,0.000,0.000)", GATE)
        self.assertIn("tex=1", GATE)

    def test_guest_probe_defers_to_async_scale(self):
        self.assertIn("autoScale", (ROOT / "src/renderer/gfx/model.h").read_text())
        self.assertIn("gX_RendererGFX_Model_FileSize", GFX_MODEL)
        self.assertIn("gfx_model_apply_auto_scale", GFX_MODEL)
        self.assertIn("MODEL_ASYNC_SCALE", GFX_MODEL)
        self.assertIn("auto=1", GATE)
        self.assertIn("auto_scale=1", GATE)
        self.assertIn("largeGuest", (ROOT / "src/renderer/gfx/scene.c").read_text())

    def test_multi_material_async_split(self):
        self.assertIn("gX_Model_AsyncBuildSplit", WRAPPER)
        self.assertIn("meshIds", WRAPPER)
        self.assertIn("meshMaterialIds", WRAPPER)
        self.assertIn("mesh runs", WRAPPER)
        self.assertIn("boundaries and material changes", WRAPPER)
        self.assertIn("MODEL_ASYNC_MATERIAL: path=%s count=%d meshes=%u",
                      WRAPPER)
        self.assertIn("multi=2", GATE)
        self.assertIn("(2 meshes)", GATE)
        self.assertIn("multi_fixture", GATE)

    def test_threshold_uses_the_resolved_guest_path(self):
        self.assertIn("gX_RendererGFX_Model_FileSize", GFX_MODEL)
        self.assertIn("gX_Path_GuestFallback(\"model\", path)", GFX_MODEL)
        self.assertIn("gX_Path_GuestFallback(\"model\", path)", WRAPPER)
        self.assertIn("slot->loadPath", WRAPPER)
        self.assertNotIn("gX_Path_GuestFallback(\"model\", slot->path)", WRAPPER)
        self.assertIn("gX_RendererGFX_Model_FileSize(model->path)", GFX_MODEL)
        self.assertNotIn("gX_I64 fileSize = localFileSize(model->path)",
                         GFX_MODEL)

    def test_upload_counts_and_queue_admission_are_guarded(self):
        self.assertIn("gX_Model_ObjCountsValid", WRAPPER)
        self.assertIn("gX_Model_ObjCountsValid", (ROOT / "src/wrappers/model.h").read_text())
        self.assertIn("0xFFFFFFFFu / (3 * sizeof(gX_F32))", WRAPPER)
        self.assertIn("INT_MAX/(3*sizeof(float))", RMODELS)
        self.assertIn("Resolved path too long", WRAPPER)
        self.assertIn("gX_Platform_RealPath(slot->loadPath", WRAPPER)
        self.assertIn("workingDirNow != NULL", RMODELS)
        self.assertIn("RL_REALLOC(text, count + 1)", RCORE)
        self.assertIn("shrunk != NULL", RCORE)
        self.assertIn("gX_Model_ObjCountsValid", (ROOT / "src/main_tests.c").read_text())
        self.assertIn("OBJCountsFitUpload", (ROOT / "external/raylib/src/rmodels.c").read_text())
        self.assertIn("gX_U32  gX_Model_AsyncLoadStart", (ROOT / "src/wrappers/model.h").read_text())
        self.assertIn("gX_I1   gX_Model_AsyncLoadIsDone(gX_U32 request)",
                      (ROOT / "src/wrappers/model.h").read_text())
        self.assertIn("gX_Model gX_Model_AsyncLoadFinish(gX_U32 request)",
                      (ROOT / "src/wrappers/model.h").read_text())
        self.assertIn("gX_I0   gX_Model_AsyncLoadCancel(gX_U32 request)",
                      (ROOT / "src/wrappers/model.h").read_text())
        self.assertIn("asyncRequest", (ROOT / "src/renderer/gfx/model.h").read_text())
        self.assertIn("gX_Model_AsyncLoadCancel(model->asyncRequest)", GFX_MODEL)
        self.assertIn("GX_T_MODEL_ASYNC_QUEUE_FAIL", WRAPPER)
        self.assertIn("gX_RendererGFX_Model_RemoveAll(gfx)", (ROOT / "src/renderer/gfx.c").read_text())
        self.assertIn("Model async admission failed, falling back to sync", GFX_MODEL)
        self.assertIn("queue_fallback=1", GATE)
        self.assertIn("async admission rejected", GATE)

    def test_terminal_async_failure_does_not_requeue(self):
        self.assertIn("Model async load FAILED", GFX_MODEL)
        self.assertIn("model->loadAsap = false", GFX_MODEL)
        self.assertIn("terminal async requeued", GATE)
        self.assertIn("starts != 1 or completed != 0", GATE)
        self.assertIn("geometry_only=1", GATE)
        self.assertIn("GX_T_MODEL_ASYNC_MTL_FAIL", WRAPPER)
        self.assertIn("GX_T_MODEL_ASYNC_SPLIT_FAIL", WRAPPER)
        self.assertIn("GX_T_MODEL_ASYNC_MATERIAL_FAIL_AT", WRAPPER)
        self.assertIn("if (failed) *failed = 1", WRAPPER)
        self.assertIn("Out of memory parsing MTL", WRAPPER)
        self.assertIn("async material split OOM", WRAPPER)
        self.assertIn("mtl_fail=1 split_fail=1", GATE)
        self.assertIn("GX_T_MODEL_TEXTURE_TRACE", WRAPPER)
        self.assertIn("gX_Model_AsyncSetTexture", WRAPPER)
        self.assertIn("gX_Model_AsyncApplyMaterial", WRAPPER)
        self.assertIn("MODEL_TEXTURE_OWN", WRAPPER)
        self.assertIn("MODEL_TEXTURE_UNLOAD", GATE)
        self.assertIn("GX_T_MODEL_UNLOAD_FRAME", GATE)
        self.assertIn("gfx_model_prepare_meshes", GFX_MODEL)
        self.assertIn("MODEL_PREP", GFX_MODEL)
        self.assertIn("NAN", WRAPPER)
        self.assertIn("NAN", RMODELS)
        self.assertIn("gX_Model_GenerateMissingUVs", WRAPPER)
        self.assertIn("gX_Model_SanitizeMissingNormals", WRAPPER)
        self.assertIn("gX_Model_RefreshAttribute", WRAPPER)
        self.assertIn("gX_Model_RefreshAttribute", (ROOT / "src/wrappers/model.h").read_text())
        self.assertIn("gX_Model_PrepareAttributes", WRAPPER)
        self.assertIn("gX_Model_PrepareAttributes(&model, path)", WRAPPER)
        self.assertIn("gX_Model_PrepareAttributes(&result, slot->path)", WRAPPER)
        self.assertIn("generatedNormalMeshes", (ROOT / "src/common/types/3d.h").read_text())
        self.assertIn("warningMsg", WRAPPER)
        self.assertIn("slot->meshCount > 1 && slot->meshIds", WRAPPER)
        self.assertNotIn("gX_U32 *idx = (gX_U32*)mesh->indices", WRAPPER)
        self.assertIn("nomtl_parity=1", GATE)
        self.assertIn("gX_Model_PrepareAttributes", (ROOT / "src/wrappers/model.h").read_text())
        self.assertIn("skipTangents", GFX_MODEL)
        self.assertIn("MODEL_PREP: normals=1 tangents=1", GATE)
        self.assertIn("prep=1", GATE)
        self.assertIn("gX_Model_AsyncApplyMaterial", WRAPPER)
        self.assertIn("specularTexPath", WRAPPER)
        self.assertIn("bumpTexPath", WRAPPER)
        self.assertIn("heightTexPath", WRAPPER)
        self.assertIn("material_parity=4", GATE)
        self.assertIn("parity_fixture", GATE)
        self.assertIn("prefix_fixture", GATE)
        self.assertIn("prefix_parity=1", GATE)
        self.assertIn("meshCount <= 1", WRAPPER)
        self.assertIn("taken = *slot", WRAPPER)
        self.assertIn("slot->abandoned\n        && gX_AtomicI32_Load", WRAPPER)
        self.assertIn("gX_Model_Unload(result)", WRAPPER)
        self.assertIn("MODEL_ASYNC_SPLIT", WRAPPER)
        self.assertIn("SPLIT_RE", GATE)
        self.assertIn("SCALE_RE", GATE)
        self.assertIn("TEXTURE_ID_RE", GATE)
        self.assertIn("MODEL_TEXTURE_ID", GATE)
        self.assertIn("MODEL_ASYNC_MAP_LOAD", WRAPPER)
        self.assertIn("ASYNC_MAP_RE", GATE)
        self.assertIn("boundary_parity=1", GATE)
        self.assertIn("relative_map=1", GATE)
        self.assertIn("material_fail=1", GATE)
        self.assertIn("uniform_normal=1", GATE)
        self.assertIn("uvgen=1", GATE)
        self.assertIn("gX_Model_GenerateMissingUVs", WRAPPER)
        self.assertIn("gX_Model_ObjMtlRange", WRAPPER)
        self.assertIn("lastStart", WRAPPER)
        self.assertIn("gX_Model_ObjResolve(objPath", WRAPPER)
        self.assertIn("gX_Model_ObjResolveTexture", WRAPPER)
        self.assertIn("map path too long or invalid", WRAPPER)
        self.assertIn("(gX_U32)written >= cap", WRAPPER)
        self.assertIn("gX_Model_PathIsObj", WRAPPER)
        self.assertIn("gX_Model_PathIsObj", GFX_MODEL)

    def test_gate_is_registered(self):
        self.assertIn("[gate.obj-async]", MANIFEST)
        self.assertIn("obj-async-check", MAKEFILE)
        self.assertIn("test_obj_async_contract.py", MAKEFILE)
        self.assertIn("OBJ_ASYNC_CHECK", GATE)


if __name__ == "__main__":
    unittest.main()
