#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I175 — display-free contract for bounded OBJ n-gon parsing and
#   emitted face-record shape offsets.
"""Pin the n-gon parser, shape units and sync split witness."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
TINYOBJ = (ROOT / "external/raylib/src/external/tinyobj_loader_c.h").read_text()
RMODELS = (ROOT / "external/raylib/src/rmodels.c").read_text()
WRAPPER = (ROOT / "src/wrappers/model.c").read_text()
SCENE = (ROOT / "src/renderer/gfx/scene.c").read_text()
GATE = (ROOT / "scripts/obj_ngon_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()


class ObjNgonContract(unittest.TestCase):
    def test_face_storage_is_bounded_and_freed(self):
        self.assertIn("f_alloc", TINYOBJ)
        self.assertIn("f_num_verts_alloc", TINYOBJ)
        self.assertIn("p_len >= sizeof(linebuf)", TINYOBJ)
        self.assertIn("COMMAND_ERROR", TINYOBJ)
        self.assertIn("TINYOBJ_ERROR_OUT_OF_MEMORY", TINYOBJ)
        self.assertIn("parse_error", TINYOBJ)
        self.assertIn("per-face heap storage is owned by the command array",
                      TINYOBJ)

    def test_overlong_declarations_are_fatal(self):
        self.assertIn("reject overlong non-comment records", TINYOBJ)
        self.assertIn("COMMAND_ERROR", TINYOBJ)
        self.assertIn("TINYOBJ_ERROR_INVALID_PARAMETER", TINYOBJ)
        self.assertIn("invalid face index", RMODELS)
        self.assertIn("no emitted faces", RMODELS)

    def test_shapes_publish_emitted_ranges(self):
        self.assertIn("emitted_face_offset", TINYOBJ)
        self.assertIn("emitted_face_length", TINYOBJ)
        self.assertIn("objShapes[nextShape].emitted_face_offset", RMODELS)
        self.assertIn("objAttributes.num_faces", RMODELS)
        self.assertNotIn("nextShapeEnd = objAttributes.num_face_num_verts",
                         RMODELS)

    def test_raw_shape_and_nondegenerate_tuples(self):
        self.assertIn("gX_Model_ObjRawProbe", WRAPPER)
        self.assertIn("gX_Model_ObjRawProbe", (ROOT / "src/wrappers/model.h").read_text())
        self.assertIn("gX_Model_ObjRawProbe", (ROOT / "src/main_tests.c").read_text())
        self.assertIn("faces != 1 || corners != 6 || shapeLength != 1",
                      (ROOT / "src/main_tests.c").read_text())
        self.assertIn("a[0] == b[0]", (ROOT / "src/main_tests.c").read_text())

    def test_concave_faces_use_ear_clipping(self):
        self.assertIn("num_f_raw", TINYOBJ)
        self.assertIn("tinyobj_earclip_face", TINYOBJ)
        self.assertIn("tinyobj_fan_face(raw, rawCount", TINYOBJ)
        self.assertIn("never sample positions for an unresolved face index",
                      TINYOBJ)
        self.assertIn("ring[i].v_idx < 0 || (unsigned int)ring[i].v_idx >= vertexCount",
                      TINYOBJ)
        self.assertIn("MODEL OBJ concave winding failed",
                      (ROOT / "src/main_tests.c").read_text())
        self.assertIn("MODEL OBJ quad zero index was accepted",
                      (ROOT / "src/main_tests.c").read_text())
        self.assertIn("MODEL OBJ quad far index was accepted",
                      (ROOT / "src/main_tests.c").read_text())
        self.assertIn("ownedTextureIDs", (ROOT / "src/common/types/3d.h").read_text())
        self.assertIn("gX_Model_TrackOwnedTexture", WRAPPER)
        self.assertIn("gX_Model_UnloadOwnedTextures", WRAPPER)
        self.assertIn("MODEL_TEXTURE_OWN", WRAPPER)
        self.assertIn("MODEL_TEXTURE_UNLOAD", WRAPPER)
        self.assertIn("texture_fixture", GATE)
        self.assertIn("texture_owner=4", GATE)
        self.assertIn("MESH_MAT_RE", GATE)
        self.assertIn("MODEL_TEXTURE_ID", GATE)
        self.assertIn("multi_mtl_fixture", GATE)
        self.assertIn("mesh_materials=0,1", GATE)
        self.assertIn("zero-mesh backend result may still own fallback maps",
                      WRAPPER)
        self.assertIn("gX_Model_Unload(gX_Model_ConvertFromBackend(modell))",
                      WRAPPER)

    def test_empty_declarations_and_probe_cycles_are_bounded(self):
        self.assertIn("if (n == 0) return 0;", TINYOBJ)
        self.assertIn("linear probing visits every slot", TINYOBJ)
        self.assertIn("empty o/g/usemtl/mtllib payload",
                      (ROOT / "src/main_tests.c").read_text())

    def test_mtl_names_and_allocations_are_bounded(self):
        self.assertIn("tinyobj_mtl_dup_field", TINYOBJ)
        self.assertIn("skip_space(&token)", TINYOBJ)
        self.assertIn("goto mtl_oom", TINYOBJ)
        self.assertIn("tinyobj_material_free_fields", TINYOBJ)
        self.assertIn("if (!d) return NULL;", TINYOBJ)
        self.assertIn("if (!dst) return NULL;", TINYOBJ)
        self.assertNotIn("char namebuf[4096]", TINYOBJ)
        self.assertNotIn('sscanf(token, "%s", namebuf)', TINYOBJ)

    def test_sync_gate_requires_the_split(self):
        self.assertIn("GX_T_GUEST_MESH_TRACE", SCENE)
        self.assertIn("GUEST_MESH: index=%d verts=%d tris=%d", SCENE)
        self.assertIn("verts != 147 or meshes != 2", GATE)
        self.assertIn("(12, 4)", GATE)
        self.assertIn("(135, 45)", GATE)
        self.assertIn("invalid_index_fixture", GATE)
        self.assertIn("overlong_declaration_fixture", GATE)
        self.assertIn("zero_index_fixture", GATE)
        self.assertIn("zero_index=0/0", GATE)
        self.assertIn("if (idx == INT_MIN || idx == 0)", TINYOBJ)
        self.assertIn("return (int)TINYOBJ_BAD_INDEX;", TINYOBJ)
        self.assertIn("return (int)TINYOBJ_INVALID_INDEX;", TINYOBJ)
        self.assertIn("meshIds", WRAPPER)
        self.assertIn("MODEL_TEXTURE_MAP", WRAPPER)
        self.assertIn("gX_Model_PathIsObj", WRAPPER)
        self.assertIn("generatedNormalMeshes", (ROOT / "src/common/types/3d.h").read_text())
        self.assertIn("gX_Model_PrepareAttributes", WRAPPER)
        self.assertIn("long_mtl_fixture", GATE)
        self.assertIn("many_mtl_fixture", GATE)
        self.assertIn("mtl_long=1", GATE)
        self.assertIn("mtl_grow=1", GATE)
        self.assertIn("GX_T_MTL_HASH_CAPACITY", TINYOBJ)
        self.assertIn("GX_T_MTL_HASH_CAPACITY", GATE)
        self.assertIn("hash_table_maybe_grow", TINYOBJ)
        self.assertIn("return TINYOBJ_ERROR_OUT_OF_MEMORY", TINYOBJ)
        self.assertIn("never orphan the old arrays", TINYOBJ)
        self.assertIn("[gate.obj-ngon]", MANIFEST)


if __name__ == "__main__":
    unittest.main()
