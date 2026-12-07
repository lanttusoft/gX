#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: texture-filter contract — anisotropic modes keep linear min/mag, and the
#   global filter reaches GLB material maps, including embedded normal maps.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
TEXTURE = ROOT / "src/wrappers/texture.c"
GFX_TEXTURE = ROOT / "src/renderer/gfx/texture.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
MODEL_H = ROOT / "src/renderer/gfx/model.h"
MODEL_C = ROOT / "src/renderer/gfx/model.c"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"


class TextureFilterContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.texture = TEXTURE.read_text()
        cls.gfx_texture = GFX_TEXTURE.read_text()
        cls.update = UPDATE.read_text()
        cls.model_h = MODEL_H.read_text()
        cls.model_c = MODEL_C.read_text()
        cls.editor = editor_source_text()

    def test_anisotropic_modes_keep_linear_min_mag(self):
        start = self.texture.index("case gX_TEXTURE_FILTER_ANISOTROPIC_4X")
        end = self.texture.index("default: return;", start)
        body = self.texture[start:end]
        self.assertIn("gX_RHI_LINEAR_MIPMAP_LINEAR", body)
        self.assertIn("gX_RHI_LINEAR", body)
        self.assertIn("anisotropy =", body)

    def test_anisotropic_2d_uses_rhi_min_mag(self):
        start = self.texture.index(
            "if ((target == 0 || target == gX_RHI_TEXTURE_2D)")
        end = self.texture.index("if (target == 0)", start)
        body = self.texture[start:end]
        self.assertIn("filter < gX_TEXTURE_FILTER_ANISOTROPIC_4X", body)
        self.assertIn("raylib_Texture_SetFilter", body)
        self.assertIn("target = gX_RHI_TEXTURE_2D", self.texture[start:end + 80])

    def test_anisotropy_resets_on_downgrade(self):
        start = self.texture.index(
            "if ((target == 0 || target == gX_RHI_TEXTURE_2D)")
        end = self.texture.index("if (target == 0)", start)
        body = self.texture[start:end]
        self.assertIn("gX_RHI_TEXTURE_MAX_ANISOTROPY, 1.0f", body)
        self.assertIn("gX_I32 anisotropy = 1;", self.texture)

    def test_asset_filter_trace_and_gate(self):
        self.assertIn("GX_T_TEXTURE_FILTER_TRACE", self.update)
        self.assertIn("GX_T_TEXTURE_FILTER_STEPS", self.update)
        self.assertIn("GX_T_TEXTURE_FILTER_BIAS_STEPS", self.update)
        makefile = (ROOT / "Makefile").read_text()
        self.assertIn("texture-filter-asset-check", makefile)
        self.assertIn("texture_filter_asset_check.py", makefile)

    def test_cube_wrap_sets_all_axes(self):
        start = self.texture.index("gX_Texture_SetWrap")
        end = self.texture.index("//opencode: gX_Texture_Draw", start)
        body = self.texture[start:end]
        self.assertIn("target == gX_RHI_TEXTURE_CUBE_MAP", body)
        self.assertIn("gX_RHI_TEXTURE_WRAP_R", body)

    def test_bias_only_replay_reaches_loaded_targets(self):
        self.assertIn("filterLodBias", self.gfx_texture)
        self.assertIn("biasDirty_", self.gfx_texture)
        self.assertIn("gX_RHI_TEXTURE_LOD_BIAS, map->filterLodBias",
                      self.gfx_texture)
        self.assertIn("gX_RHI_TEXTURE_LOD_BIAS,\n                        gfx->state.mipmapBias",
                      self.update)
        gate = (ROOT / "scripts/texture_filter_asset_check.py").read_text()
        self.assertIn("bias-replay=0.5,-0.5", gate)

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
