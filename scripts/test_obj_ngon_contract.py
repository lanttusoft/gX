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

    def test_sync_gate_requires_the_split(self):
        self.assertIn("GX_T_GUEST_MESH_TRACE", SCENE)
        self.assertIn("GUEST_MESH: index=%d verts=%d tris=%d", SCENE)
        self.assertIn("verts != 147 or meshes != 2", GATE)
        self.assertIn("(12, 4)", GATE)
        self.assertIn("(135, 45)", GATE)
        self.assertIn("invalid_index_fixture", GATE)
        self.assertIn("overlong_declaration_fixture", GATE)
        self.assertIn("[gate.obj-ngon]", MANIFEST)


if __name__ == "__main__":
    unittest.main()
