#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I197 — preset chain load must stage programs and keep the live chain
#   when a candidate entry is rejected; the GPU gate must require execution.

import unittest
from pathlib import Path

import gfx_pp_check


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src/renderer/postprocess/schema.c"


class PresetTransactionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SCHEMA.read_text()
        start = cls.source.index(
            "static gX_I32 pp_read_shaders(gX_RendererPostProcess *pp")
        end = cls.source.index("// Bridge: texture section", start)
        cls.reader = cls.source[start:end]

    def test_reader_stages_and_loads_programs(self):
        self.assertIn("gX_RendererPostProcess_Shader_LoadInto", self.reader)
        loop = self.reader.index("for (gX_U32 i = 0; i < count; i++)")
        commit = self.reader.index("pp_commit_shaders(pp, staged")
        self.assertLess(loop, commit)
        self.assertIn("goto fail", self.reader)
        self.assertIn("gX_Shader_Unload(staged[i].shader)", self.reader)

    def test_metadata_only_chain_is_rejected(self):
        self.assertIn("postprocess preset chain has no entries", self.reader)
        self.assertIn("entries != %u declared", self.reader)

    def test_load_propagates_chain_failure(self):
        start = self.source.index(
            "gX_I32 gX_RendererPostProcess_Preset_Load_New(")
        block = self.source[start:]
        self.assertIn("if (pp_sections_from_json(pp, root) != 0)", block)
        self.assertIn("retaining live chain", block)
        self.assertIn("return 1;", block)

    #ai: GX-I197 — a canvas refresh resizes PP targets; it must not unload the
    #    executable shader chain.
    def test_canvas_refresh_keeps_the_executable_chain(self):
        renderer = (ROOT / "src/renderer/renderer.c").read_text()
        post = (ROOT / "src/renderer/postprocess.c").read_text()
        gate = (ROOT / "scripts/gfx_pp_check.py").read_text()
        self.assertIn("renderer.pp.texture.renderScaleChanged = true", renderer)
        self.assertNotIn("renderer.pp.state.reload = true", renderer)
        self.assertIn("PP_RESIZE: targets=", post)
        self.assertIn("def check_resize(", gate)
        self.assertIn("PP_RESIZE: targets=", gate)

    def test_gate_verdict_requires_executable_chain(self):
        marker = ("GFX_PP_CHECK: PASS save=0 load=0 restored=1 programs=1 "
                  "reject=1 kept=1 chain=1")
        match = gfx_pp_check.PP_CHECK_RE.search(marker)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "PASS")
        self.assertEqual(match.group(5), "1")
        self.assertEqual(match.group(6), "1")
        self.assertEqual(match.group(7), "1")
        self.assertEqual(match.group(8), "1")


if __name__ == "__main__":
    unittest.main()
