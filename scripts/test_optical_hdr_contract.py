#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I349 slice 6 — compose add hook is cached in Bloom_Env.
#ai: GX-I112 C2c — diffraction and god rays composite into the private linear
#   HDR image before the one display transform; lens flare is an explicit
#   display-domain overlay. The pass table and effect targets must agree.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
COMMON = ROOT / "src/renderer/gfx/common.h"
FEATURES_C = ROOT / "src/renderer/gfx/features.c"
FEATURES_H = ROOT / "src/renderer/gfx/features.h"
BLOOM = ROOT / "src/renderer/gfx/bloom.c"
DIFFRACTION = ROOT / "src/renderer/gfx/diffraction.c"
GODRAY = ROOT / "src/renderer/gfx/godray.c"
LENSFLARE = ROOT / "src/renderer/gfx/lensflare.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
FOG = ROOT / "src/renderer/gfx/fog_volume.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
LOAD = ROOT / "src/renderer/gfx/load.c"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
CHECK = ROOT / "scripts/optical_hdr_check.py"
MAKEFILE = ROOT / "Makefile"
CONTRACT = ROOT / "docs/gfx_pipeline_contract.md"


class OpticalHdrContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.common = COMMON.read_text()
        cls.features_c = FEATURES_C.read_text()
        cls.features_h = FEATURES_H.read_text()
        cls.bloom = BLOOM.read_text()
        cls.diffraction = DIFFRACTION.read_text()
        cls.godray = GODRAY.read_text()
        cls.lensflare = LENSFLARE.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.fog = FOG.read_text()
        cls.update = UPDATE.read_text()
        cls.load = LOAD.read_text()
        cls.editor = editor_source_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.contract = CONTRACT.read_text()

    def test_bloom_stages_private_linear_copy(self):
        self.assertIn("hdrComposeTarget", self.common)
        self.assertIn("hdrEffectsStaged", self.common)
        self.assertIn("Bloom_HdrEffectsActive", self.bloom)
        #ai: publication is fail-closed — a rejected compose must not expose
        #    the retained hdrComposite scratch as the linear HDR image.
        self.assertIn("composePublished = needComposite && composeAccepted",
                      self.bloom)
        self.assertIn("gfx->common.hdrComposeTarget = composePublished",
                      self.bloom)
        self.assertIn("&gfx->bloom.hdrScene.wrapper.rt", self.bloom)
        self.assertIn("HDR_COMPOSE: target=%u staged=1", self.bloom)
        self.assertIn("ENABLE_DIFFRACTION || gfx->state.ENABLE_GODRAYS",
                      self.bloom)
        self.assertNotIn("ENABLE_LENS_FLARE", self.bloom)

    def test_resolved_linear_scene_has_one_selector(self):
        self.assertIn("gX_RendererGFX_Feature_LinearSceneTarget",
                      self.features_h)
        self.assertIn("gX_RendererGFX_Feature_LinearSceneTarget",
                      self.features_c)
        start = self.features_c.index(
            "gX_RendererGFX_Feature_LinearSceneTarget")
        end = self.features_c.index(
            "gX_RendererGFX_Feature_Count", start)
        selector = self.features_c[start:end]
        self.assertIn("gX_RendererGFX_Feature_SsrHdrEnabled", selector)
        self.assertIn("bloom.ssrScene", selector)
        self.assertIn("bloom.hdrScene", selector)

    def test_pass_order_puts_hdr_effects_before_display(self):
        bloom = self.pipeline.index('{"bloom",')
        diffraction = self.pipeline.index('{"diffraction",')
        godray = self.pipeline.index('{"godray",')
        display = self.pipeline.index('{"display",')
        lensflare = self.pipeline.index('{"lensflare",')
        ssr_comp = self.pipeline.index('{"ssr_comp",')
        present = self.pipeline.index('{"present",')
        self.assertLess(bloom, diffraction)
        self.assertLess(diffraction, godray)
        self.assertLess(godray, display)
        self.assertLess(display, lensflare)
        self.assertLess(lensflare, ssr_comp)
        self.assertLess(ssr_comp, present)

    def test_display_pass_is_the_single_transform(self):
        start = self.pipeline.index("static gX_I0 Pass_Run_Display")
        end = self.pipeline.index("static gX_I0 Pass_Run_Lensflare", start)
        display = self.pipeline[start:end]
        self.assertIn("gX_RendererGFX_Display_Draw", display)
        self.assertIn("DISPLAY_PASS: source=%u target=%u domain=display",
                      display)
        self.assertIn('{"display",', self.pipeline)
        self.assertIn('"hdrComposite/hdrScene", "bloom.scene"', self.pipeline)

    def test_hdr_effects_write_the_compose_target(self):
        for name, source in (("diffraction", self.diffraction),
                             ("godray", self.godray)):
            self.assertIn("common.hdrEffectsStaged", source, name)
            self.assertIn("common.hdrComposeTarget", source, name)
            self.assertIn("gX_RendererGFX_Feature_LinearSceneTarget", source,
                          name)
            self.assertIn("domain=hdr", source, name)
            self.assertNotIn("common.compositeTarget", source, name)
            self.assertNotIn("bloom.scene", source, name)

    def test_hdr_generation_rejection_is_fail_closed(self):
        for name, source in (("diffraction", self.diffraction),
                             ("godray", self.godray)):
            self.assertIn(f"GX_T_{name.upper()}_DRAW_REJECT_FRAME", source)
            self.assertIn(f"GX_T_{name.upper()}_DRAW_GL_FAIL_FRAME", source)
            self.assertIn(f"{name.upper()}_ACCEPT", source)
            self.assertIn("genOk", source)
        for token in ("_reject", "_glfail",
                      "rejected {effect} published its scratch",
                      "GL-error {effect} published its scratch",
                      "was not observed"):
            self.assertIn(token, self.check)

    def test_lensflare_is_declared_display_domain(self):
        self.assertIn("common.displayTarget", self.lensflare)
        self.assertIn("domain=display", self.lensflare)
        self.assertNotIn("common.hdrComposeTarget", self.lensflare)
        self.assertIn('"displayTarget,sceneColorLDR,hdrScene.depth", "displayTarget"',
                      self.pipeline)

    def test_hdr_optical_effects_do_not_require_bloom(self):
        line = next(line for line in self.features_c.splitlines()
                    if '"diffraction"' in line)
        self.assertNotIn("GX_FEATURE_BIT(GX_GFX_FEATURE_BLOOM)", line)
        self.assertIn("gX_I1 hdrOptical", self.update)
        self.assertIn("|| hdrOptical", self.update)
        self.assertIn("ENABLE_DIFFRACTION", self.update)
        self.assertIn("ENABLE_GODRAYS", self.update)
        self.assertNotIn(
            "if (gfx->state.ENABLE_DIFFRACTION) gfx->state.ENABLE_BLOOM = 1;",
            self.load)
        self.assertNotIn(
            "if (enabled) gfx->state.ENABLE_BLOOM = 1;", self.editor)
        self.assertIn("GX_T_SSAO", self.check)
        self.assertIn("cold optical run forced bloom", self.check)

    def test_hdr_compose_forces_replace_and_additive_equation(self):
        start = self.bloom.index("if (needComposite)")
        end = self.bloom.index("gfx->common.hdrComposeTarget", start)
        compose = self.bloom[start:end]
        self.assertIn("Bloom_Env()->composeAdd", compose)
        self.assertIn("GX_T_BLOOM_COMPOSE_ADD", self.bloom)
        self.assertIn("gX_RHI_BlendState composePrev", compose)
        self.assertIn("gX_RHI_Blend_Save(&composePrev)", compose)
        self.assertIn("gX_RHI_Blend_Restore(&composePrev)", compose)
        self.assertIn("gX_RHI_Disable(gX_RHI_BLEND);", compose)
        for name, source in (("diffraction", self.diffraction),
                             ("godray", self.godray),
                             ("fog", self.fog)):
            self.assertIn("gX_RHI_Blend_Equation(gX_RHI_FUNC_ADD);",
                          source, name)
        self.assertIn("GX_T_BLOOM_COMPOSE_ADD", self.check)
        self.assertIn("compose-add A/B", self.check)

    def test_gate_and_docs_pin_the_contract(self):
        for needle in ("HDR_COMPOSE", "DISPLAY_PASS", "domain=hdr",
                       "domain=display", "GX_T_BLOOM"):
            self.assertIn(needle, self.check)
        self.assertIn("test_optical_hdr_contract.py", self.makefile)
        self.assertIn("optical-hdr-check", self.makefile)
        self.assertIn("display-domain", self.contract)
        self.assertIn("diffraction", self.contract)
        self.assertIn("god rays", self.contract)


if __name__ == "__main__":
    unittest.main()
