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

    #ai: GX-I244 — signed declarations, raw arrays and malformed field types are bounded.
    def test_preset_chain_counts_are_bounded_before_staging(self):
        for token in (
                "if (json_object_get_type(section) != json_type_object)",
                "postprocess preset shaders section is not an object",
                "gX_I64 declaredSigned = 0;",
                "gX_I1 hasDeclared = 0;",
                "if (json_object_get_type(jVal) != json_type_int)",
                "postprocess preset shadersAmount is not an integer",
                "declaredSigned < 0 || declaredSigned > GX_PP_SHADERS_MAX",
                "postprocess preset chain declares %lld shaders (max %d)",
                "size_t rawCount = json_object_array_length(arr);",
                "if (json_object_get_type(arr) != json_type_array)",
                "postprocess preset shader chain is not an array",
                "rawCount > GX_PP_SHADERS_MAX",
                "postprocess preset chain has %llu entries (max %d)",
                "if (!hasDeclared) declared = count;"):
            self.assertIn(token, self.reader)
        self.assertNotIn(
            "if (declared > GX_PP_SHADERS_MAX) declared = GX_PP_SHADERS_MAX;",
            self.reader)
        self.assertNotIn(
            "if (count > GX_PP_SHADERS_MAX) count = GX_PP_SHADERS_MAX;",
            self.reader)
        self.assertNotIn("if (declared == 0) declared = count;", self.reader)
        declared_at = self.reader.index("declaredSigned > GX_PP_SHADERS_MAX")
        raw_at = self.reader.index("rawCount > GX_PP_SHADERS_MAX")
        stage_at = self.reader.index("gX_RendererPostProcess_Shader staged[")
        self.assertLess(declared_at, raw_at)
        self.assertLess(raw_at, stage_at)

    #ai: GX-I244 — rejected chain must not arm flat state flags first.
    def test_state_is_applied_after_chain_admission(self):
        start = self.source.index(
            "gX_I32 gX_RendererPostProcess_Preset_Load_New(")
        block = self.source[start:]
        self.assertLess(
            block.index("if (pp_sections_from_json(pp, root) != 0)"),
            block.index("gX_Schema_JSON_LoadFromObj(pp_root_fields"))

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

    def test_pp_routing_is_private_and_rejects_before_submit(self):
        post = (ROOT / "src/renderer/postprocess.c").read_text()
        probe = (ROOT / "src/renderer/postprocess/routing_probe.h").read_text()
        gate = (ROOT / "scripts/pp_routing_check.py").read_text()
        self.assertNotIn("if (s_ppDrawReject) accepted = 0;", post)
        start = post.index("gX_I0 gX_RendererPostProcess_DrawTo(")
        draw_at = post.index("gX_Drawing_DrawScreenQuad", start)
        reject_at = post.index("gX_Drawing_RejectNextScreenQuad", start)
        self.assertLess(reject_at, draw_at)
        for token in ("s_ppDrawReject > 0",
                      "iterations == (gX_U32)(s_ppDrawReject - 1)",
                      "PP_DRAW: iteration=%u rejected"):
            self.assertIn(token, post)
        self.assertIn("Case < 18", probe)
        self.assertIn("Case == 17 ? 641", probe)
        self.assertIn("s_ppDrawReject = Case == 16 ? 1 : Case == 17 ? 2 : 0;",
                      probe)
        for token in ("scratch_run", "CASES = 18", "EXPECTED_INPUT_SIZES",
                      "EXPECTED_OUTPUT_SIZES", "'GX_PP_ROUTING_CHECK': str(run)",
                      "PP_DRAW: iteration=0 rejected",
                      "PP_DRAW: iteration=1 rejected",
                      "PP routing case inventory drifted"):
            self.assertIn(token, gate)
        self.assertNotIn("/tmp/opencode/pp_routing_check", gate)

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
