#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I189 — pin the shared background/postprocess param JSON codec so the
#    duplicate writers/readers cannot return.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "src/renderer/param_json.h"
SHARED = ROOT / "src/renderer/param_json.c"
BACKGROUND = ROOT / "src/renderer/background/schema.c"
POSTPROCESS = ROOT / "src/renderer/postprocess/schema.c"
BACKGROUND_TESTS = ROOT / "src/renderer/background/tests.c"
CMAKE = ROOT / "CMakeLists.txt"


class ParamJsonContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header = HEADER.read_text()
        cls.shared = SHARED.read_text()
        cls.background = BACKGROUND.read_text()
        cls.postprocess = POSTPROCESS.read_text()
        cls.tests = BACKGROUND_TESTS.read_text()
        cls.cmake = CMAKE.read_text()

    def test_shared_header_exposes_the_codec(self):
        for token in ("gX_RendererParamJson_AddF32",
                      "gX_RendererParamJson_AddV2",
                      "gX_RendererParamJson_AddV3",
                      "gX_RendererParamJson_AddV4",
                      "gX_RendererParamJson_AddColor",
                      "gX_RendererParamJson_GetF32",
                      "gX_RendererParamJson_GetV2",
                      "gX_RendererParamJson_GetV3",
                      "gX_RendererParamJson_GetV4",
                      "gX_RendererParamJson_GetColor",
                      "gX_RendererParamJson_WriteScalar",
                      "gX_RendererParamJson_WriteV2",
                      "gX_RendererParamJson_WriteV3",
                      "gX_RendererParamJson_WriteV4",
                      "gX_RendererParamJson_ReadScalar",
                      "gX_RendererParamJson_ReadV2",
                      "gX_RendererParamJson_ReadV3",
                      "gX_RendererParamJson_ReadV4"):
            self.assertIn(token, self.header)

    def test_shared_implementation_keeps_field_contract(self):
        for token in ('"constant"', '"defaultvalue"', '"velocity"',
                      '"acceleration"', '"oscillators"', '"osc[0]"',
                      '"osc[1]"', '"amplitude"', '"frequency"', '"phase"'):
            self.assertIn(token, self.shared)
        for token in ("gX_RendererParamJson_WriteV2",
                      "gX_RendererParamJson_ReadV2",
                      "gX_RendererParamJson_WriteV4",
                      "gX_RendererParamJson_ReadV4"):
            self.assertIn(token, self.shared)

    def test_schema_files_use_shared_code(self):
        for source in (self.background, self.postprocess):
            self.assertIn('#include "../param_json.h"', source)
        self.assertIn("#define write_V2_param     gX_RendererParamJson_WriteV2",
                      self.background)
        self.assertIn("#define read_V2_param      gX_RendererParamJson_ReadV2",
                      self.background)
        self.assertIn("#define pp_write_V2_param     gX_RendererParamJson_WriteV2",
                      self.postprocess)
        self.assertIn("#define pp_read_V2_param      gX_RendererParamJson_ReadV2",
                      self.postprocess)
        self.assertNotIn("static void json_add_v2", self.background)
        self.assertNotIn("static gX_I32 json_get_v2", self.background)
        self.assertNotIn("DEFINE_PARAM_WRITE", self.background)
        self.assertNotIn("static void pp_write_V2_param", self.postprocess)
        self.assertNotIn("PP_PARAM_WRITE", self.postprocess)

    def test_native_roundtrip_and_build_wiring(self):
        self.assertIn("bg_test_param_json_v2", self.tests)
        self.assertIn("gX_RendererParamJson_WriteV2", self.tests)
        self.assertIn("gX_RendererParamJson_ReadV2", self.tests)
        self.assertIn("src/renderer/param_json.c", self.cmake)

    #ai: GX-I349 — pin zero-amplitude trig shortcut and its native coverage.
    def test_zero_amplitude_trig_shortcut_contract(self):
        param = (ROOT / "src/renderer/background/param.c").read_text()
        self.assertIn("#define BG_PARAM_OSC_VALUE(amp, arg)", param)
        self.assertIn(
            "((amp) != 0.0f || !isfinite(arg))", param)
        self.assertIn("? ((amp) * sinf(arg)) : 0.0f", param)
        self.assertEqual(param.count("sinf("), 1)
        self.assertGreaterEqual(param.count("BG_PARAM_OSC_VALUE("), 7)
        self.assertIn("_mm_cmpeq_ps(amp, zero)", param)
        self.assertIn("_mm_cmplt_ps(_mm_and_ps(in, absMask)", param)
        for token in ("bg_test_param_zero_amplitude",
                      "scalar zero-amp NaN lane",
                      "scalar zero-amp canonical +0",
                      "scalar negative-zero amp canonical +0",
                      "v2 negative-zero amp canonical +0",
                      "v3 negative-zero amp canonical +0",
                      "v4 mixed negative-zero amp canonical +0",
                      "v4 negative-zero amp canonical +0",
                      "v4 all-zero nonfinite lane",
                      "v4 zero-amp overflow lane"):
            self.assertIn(token, self.tests)


if __name__ == "__main__":
    unittest.main()
