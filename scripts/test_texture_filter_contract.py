#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: texture-filter contract — anisotropic modes keep linear min/mag, and the
#   global filter reaches GLB material maps, including embedded normal maps.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
TEXTURE = ROOT / "src/wrappers/texture.c"
MODEL_H = ROOT / "src/renderer/gfx/model.h"
MODEL_C = ROOT / "src/renderer/gfx/model.c"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"


class TextureFilterContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.texture = TEXTURE.read_text()
        cls.model_h = MODEL_H.read_text()
        cls.model_c = MODEL_C.read_text()
        cls.editor = EDITOR.read_text()

    def test_anisotropic_modes_keep_linear_min_mag(self):
        start = self.texture.index("case gX_TEXTURE_FILTER_ANISOTROPIC_4X")
        end = self.texture.index("default: return;", start)
        body = self.texture[start:end]
        self.assertIn("gX_RHI_LINEAR_MIPMAP_LINEAR", body)
        self.assertIn("gX_RHI_LINEAR", body)
        self.assertIn("anisotropy =", body)

    def test_global_filter_reaches_glb_material_maps(self):
        self.assertIn("materialFilter", self.model_h)
        self.assertIn("gfx_model_apply_material_filter", self.model_c)
        self.assertIn("gX_MATERIAL_MAP_CUBEMAP", self.model_c)
        self.assertIn("model->materialFilter != gfx->state.textureFilter",
                      self.model_c)

    def test_editor_exposes_all_filter_modes(self):
        for label in ("Point", "Bilinear", "Trilinear", "Anisotropic 4x",
                      "Anisotropic 8x", "Anisotropic 16x"):
            self.assertIn(label, self.editor)


if __name__ == "__main__":
    unittest.main()
