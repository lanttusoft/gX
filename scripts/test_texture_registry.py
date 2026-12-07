#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I108 first slice — canonical texture identity, runtime dedup and
#   explicit retain/release, while heap indices stay the preset/model handle.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
TEXTURE_H = ROOT / "src/renderer/gfx/texture.h"
TEXTURE_C = ROOT / "src/renderer/gfx/texture.c"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
TESTS = ROOT / "src/main_tests.c"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
API = ROOT / "docs/api_reference.md"


class TextureRegistryContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header = TEXTURE_H.read_text()
        cls.source = TEXTURE_C.read_text()
        cls.editor = editor_source_text()
        cls.tests = TESTS.read_text()
        cls.schema = SCHEMA.read_text()
        cls.api = API.read_text()

    def test_identity_and_lifetime_fields(self):
        for field in ("refCount", "assetGeneration"):
            self.assertIn(field, self.header)
        for function in ("Texture_CanonicalPath", "Texture_Find",
                         "Texture_Retain", "Texture_Release"):
            self.assertIn(f"gX_RendererGFX_{function}", self.header)

    def test_add_dedups_and_releases_only_at_zero(self):
        self.assertIn("gX_RendererGFX_Texture_Find(gfx, canonical)", self.source)
        self.assertIn("found->refCount++", self.source)
        self.assertIn("gX_RendererGFX_Texture_CanonicalPath(path, canonical",
                      self.source)
        self.assertIn("if (tex->refCount > 1)", self.source)
        self.assertIn("gX_Heap_Remove_Index_NoPtr(&gfx->textures", self.source)
        self.assertIn("texture->refCount = 1;", self.source)
        self.assertIn("sizeof(((gX_RendererGFX_Texture *)0)->wrapper.path)",
                      self.source)
        self.assertIn("longPath", self.tests)

    def test_preset_indices_remain_the_compatibility_handle(self):
        self.assertIn("gfx_texture_add", self.schema)
        self.assertNotIn("gX_RendererGFX_Texture_Add", self.schema)
        self.assertIn("return gX_RendererGFX_Texture_Add(gfx, path);",
                      self.editor)
        self.assertNotIn("for (gX_U32 ti = 0; ti < gfx->textures.amount; ti++)",
                         self.editor[self.editor.index(
                             "static gX_I32 gfx_texture_find_or_add"):
                             self.editor.index(
                                 "static gX_I0 gfx_texture_combo")])

    def test_canonical_cases_are_in_the_c_test(self):
        for case in ("res\\\\texture\\\\a.png",
                     "res/texture/sub/../a.png",
                     "/res//texture/../a.png",
                     "res/../../a.png"):
            self.assertIn(case, self.tests)
        self.assertIn("gX_Tests_TexturePath()", self.tests)

    def test_api_reference_is_updated(self):
        self.assertIn("Texture_CanonicalPath", self.api)
        self.assertIn("Texture_Retain", self.api)
        self.assertIn("Texture_Release", self.api)


if __name__ == "__main__":
    unittest.main()
