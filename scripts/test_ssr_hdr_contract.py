#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I112 C2b — HDR SSR resolves in the linear scene before display and is
#   independent of bloom; the post-display composite remains the legacy mode.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]
STATE_H = ROOT / "src/renderer/gfx.h"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
LOAD = ROOT / "src/renderer/gfx/load.c"
FEATURES_C = ROOT / "src/renderer/gfx/features.c"
FEATURES_H = ROOT / "src/renderer/gfx/features.h"
BLOOM = ROOT / "src/renderer/gfx/bloom.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
FOG = ROOT / "src/renderer/gfx/fog_volume.c"
EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
GATE = ROOT / "scripts/ssr_prebloom_check.py"
MAKEFILE = ROOT / "Makefile"
CONTRACT = ROOT / "docs/gfx_pipeline_contract.md"


class SsrHdrContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state_h = STATE_H.read_text()
        cls.schema = SCHEMA.read_text()
        cls.load = LOAD.read_text()
        cls.features_c = FEATURES_C.read_text()
        cls.features_h = FEATURES_H.read_text()
        cls.bloom = BLOOM.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.update = UPDATE.read_text()
        cls.fog = FOG.read_text()
        cls.editor = editor_source_text()
        cls.gate = GATE.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.contract = CONTRACT.read_text()

    def test_state_default_and_legacy_override(self):
        self.assertIn("SSR_HDR", self.state_h)
        self.assertIn('GX_SCHEMA_BOOL("SSR_HDR"', self.schema)
        self.assertIn("gfx->state.SSR_HDR = true;", self.load)
        self.assertIn('getenv("GX_SSR_HDR")', self.load)
        self.assertIn('getenv("GX_SSR_PREBLOOM")', self.load)
        self.assertIn("\"HDR reflect resolve\"", self.editor)

    def test_hdr_predicate_is_bloom_independent(self):
        start = self.features_c.index("gX_RendererGFX_Feature_SsrHdrEligible")
        end = self.features_c.index("gX_RendererGFX_Feature_PaletteActive", start)
        predicate = self.features_c[start:end]
        self.assertIn("gfx->state.SSR_HDR", predicate)
        self.assertIn("gX_RendererGFX_Feature_SceneCopyCurrent", predicate)
        self.assertNotIn("ENABLE_BLOOM", predicate)
        self.assertNotIn("bloom.scene", predicate)
        self.assertIn("gX_RendererGFX_Feature_SsrHdrEnabled", self.features_h)
        self.assertIn("gX_RendererGFX_Feature_SsrHdrEnabled", self.bloom)
        self.assertIn("gX_RendererGFX_Feature_SsrHdrEnabled", self.fog)
        self.assertNotIn("SsrPrebloom", self.features_c)
        self.assertNotIn("SsrPrebloom", self.pipeline)

    def test_scene_copy_and_ssr_scene_are_not_bloom_owned(self):
        self.assertIn("hdrSsrEligible", (ROOT / "src/renderer/gfx/display_router.h").read_text())
        start = self.update.index("//ai: HDR SSR owns a linear scene copy")
        end = self.update.index("gX_RendererGFX_RenderTexture_Update(&gfx->bloom.ssrScene);", start)
        condition = self.update[start:end]
        self.assertIn("gfx->state.SSR_HDR", condition)
        self.assertIn("gfx->state.ENABLE_SSR", condition)
        self.assertNotIn("ENABLE_BLOOM", condition)
        self.assertIn("GX_DISPLAY_SCENE_COPY_SSR_SCENE", self.pipeline)
        self.assertIn("Pass_On_SsrHdr", self.pipeline)
        self.assertNotIn("Pass_On_SsrPrebloom", self.pipeline)

    def test_ssr_env_sampler_is_always_complete(self):
        draw = (ROOT / "src/renderer/gfx/draw.c").read_text()
        for token in ("gfx->ibl.dummyCubemap", "SSR_ENV_BIND: frame=",
                      "hasEnv=%d dummy=%d", "gX_GFX_TEXUNIT_SSR_ENV"):
            self.assertIn(token, draw)
        gate = (ROOT / "scripts/ssr_hiz_route_check.py").read_text()
        self.assertIn('"GX_T_SSRENV": "0"', gate)
        self.assertIn("hasEnv=0 dummy=1", gate)

    def test_gate_covers_hdr_without_bloom_and_legacy(self):
        for needle in ("GX_SSR_HDR", "hdr_nobloom", "GX_T_BLOOM",
                       "nossr_hdr", "delta"):
            self.assertIn(needle, self.gate)
        self.assertIn("test_ssr_hdr_contract.py", self.makefile)
        self.assertIn("HDR", self.contract)
        self.assertIn("legacy", self.contract)


if __name__ == "__main__":
    unittest.main()
