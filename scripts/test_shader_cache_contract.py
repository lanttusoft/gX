#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I171 — source contract for the shader binary cache and location table.
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SHADER = (ROOT / "src/wrappers/shader.c").read_text()
RHI_ENUMS = (ROOT / "src/rhi/rhi_enums.h").read_text()
CHECK = (ROOT / "scripts/shader_cache_check.py").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()


class ShaderCacheContract(unittest.TestCase):
    def test_key_covers_processed_pair_driver_mode_and_version(self):
        key = SHADER[SHADER.index("static gX_U64 gX_Shader_CacheKey"):
            SHADER.index("static gX_I1 gX_Shader_CacheEnabled")]
        for token in ("vertSrc", "fragSrc", "gX_Shader_DriverHash()", "mode",
                      "version", "gX_Shader_HashString(hash, vertSrc)",
                      "gX_Shader_HashString(hash, fragSrc)"):
            self.assertIn(token, key)
        self.assertIn("gX_Shader_TryLoadBinary(effectiveVert, processedFrag)",
                      SHADER)
        self.assertIn(
            "gX_Shader_SaveBinary(raylibShader.id, effectiveVert, processedFrag)",
            SHADER)

    def test_binary_header_and_link_are_rejected(self):
        load = SHADER[SHADER.index("static gX_U32 gX_Shader_TryLoadBinary"):
            SHADER.index("//opencode: raw GLSL 1.30")]
        for token in ("GX_SHADER_CACHE_MAGIC", "GX_SHADER_CACHE_VERSION",
                      "driver != gX_Shader_DriverHash()", "fileKey != key",
                      "length > GX_SHADER_CACHE_MAX", "gX_RHI_LINK_STATUS",
                      "remove((const char *)path)"):
            self.assertIn(token, load)
        self.assertIn("gX_RHI_ProgramBinary", load)
        self.assertIn("gX_RHI_Shader_Delete", load)

    def test_cache_hit_repopulates_standard_locations(self):
        self.assertIn("gX_Shader_PopulateDefaultLocs(&cachedShader)", SHADER)
        populate = SHADER[SHADER.index(
            "static gX_I0 gX_Shader_PopulateDefaultLocs"):
            SHADER.index("//opencode: internal compile")]
        for token in ("gX_RHI_GetAttribLocation", "gX_RHI_GetUniformLocation",
                      "vertexBoneIndices", "vertexBoneWeights",
                      "instanceTransform", "boneMatrices"):
            self.assertIn(token, populate)
        for token in ("gX_RHI_SHADER_LOC_VERTEX_BONEIDS  ",
                      "gX_RHI_SHADER_LOC_VERTEX_BONEWEIGHTS",
                      "gX_RHI_SHADER_LOC_MATRIX_BONETRANSFORMS",
                      "gX_RHI_SHADER_LOC_VERTEX_INSTANCETRANSFORM"):
            self.assertIn(token, RHI_ENUMS)

    def test_gate_has_invalid_binary_arms(self):
        for token in ("invalid-header", "invalid-payload", "recovered",
                      "corrupt_headers", "corrupt_payloads", "CACHE_MAGIC",
                      "cache_valid_count", "compiled_rows", "timing advisory"):
            self.assertIn(token, CHECK)
        self.assertNotIn("warm shader load is not faster", CHECK)

    def test_gate_uses_a_private_run_directory(self):
        self.assertIn("fresh_output_root", CHECK)

    def test_gate_explicitly_enables_the_app_cache(self):
        self.assertIn('"GX_NO_SHADER_CACHE": "0"', CHECK)

    def test_gate_and_contract_are_wired(self):
        self.assertIn("shader-cache-check", MAKEFILE)
        self.assertIn(
            "test_shader_cache_contract.py",
            MAKEFILE
            + (ROOT / "scripts" / "fixtures" / "check_fast_tests.txt").read_text())


if __name__ == "__main__":
    unittest.main()
