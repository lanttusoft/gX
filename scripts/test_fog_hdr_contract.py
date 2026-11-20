#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I112 C2a — volume fog must generate against the resolved linear scene
#   before bloom and composite into hdrComposite before the display transform.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
FOG_C = ROOT / "src/renderer/gfx/fog_volume.c"
FOG_H = ROOT / "src/renderer/gfx/fog_volume.h"
BLOOM_C = ROOT / "src/renderer/gfx/bloom.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
CHECK = ROOT / "scripts/fog_volume_check.py"
MAKEFILE = ROOT / "Makefile"
CONTRACT = ROOT / "docs/gfx_pipeline_contract.md"


class FogHdrContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fog = FOG_C.read_text()
        cls.header = FOG_H.read_text()
        cls.bloom = BLOOM_C.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.update = UPDATE.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.contract = CONTRACT.read_text()

    def test_generation_uses_linear_scene_and_no_ldr_cap(self):
        self.assertIn("gX_Texture linearScene", self.fog)
        self.assertIn("gX_RHI_Tex_BindOnUnit(linearScene.id", self.fog)
        self.assertIn("gX_RHI_UniformInt(gfx->fogVolume.genClampLdrLoc, 0)",
                      self.fog)
        self.assertIn("fogVolume.genFrame", self.fog)
        self.assertIn("gX_U32 genFrame", self.header)
        start = self.fog.index("gX_I0 gX_RendererGFX_FogVolume_Draw")
        end = self.fog.index("gX_I1 gX_RendererGFX_FogVolume_LutFresh", start)
        draw = self.fog[start:end]
        self.assertNotIn("gfx->bloom.scene.wrapper.rt.texture.id", draw)
        self.assertIn("FOG: gen linear", draw)

    def test_composite_is_in_linear_scene_before_display(self):
        self.assertIn("fogTarget", self.fog)
        self.assertIn("FOG: composite hdr", self.fog)
        self.assertIn("alpha=preserve", self.fog)
        self.assertIn("gX_RHI_Blend_Func_Separate(gX_RHI_ONE, gX_RHI_ONE,",
                      self.fog)
        self.assertIn("gX_RHI_ZERO, gX_RHI_ONE", self.fog)
        self.assertNotIn("Bloom_AddVolumeFog", self.bloom)

    def test_fog_pass_precedes_bloom(self):
        fog = self.pipeline.index('{"fog",')
        bloom = self.pipeline.index('{"bloom",')
        self.assertLess(fog, bloom)
        self.assertNotIn(
            '{"fog",         Pass_On_OptionalPost, Pass_Run_Fog,       "bloom.scene',
            self.pipeline)

    def test_gate_and_docs_pin_the_path(self):
        for needle in ("FOG: gen linear", "clamp=0", "FOG: composite hdr"):
            self.assertIn(needle, self.check)
        self.assertIn("test_fog_hdr_contract.py", self.makefile)
        self.assertIn("linear HDR", self.contract)
        self.assertIn("before display", self.contract)


if __name__ == "__main__":
    unittest.main()
