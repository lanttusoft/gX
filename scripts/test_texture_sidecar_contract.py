#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I108 — texture sidecars must be regular files and stay under the same
#    external asset root as the primary texture.
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TextureSidecarContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "src/wrappers/texture.c").read_text()

    def test_dds_candidate_is_a_regular_nonblocking_file(self):
        for token in ("O_NONBLOCK", "fstat(fd, &info)",
                      "!S_ISREG(info.st_mode)", "fdopen(fd, \"rb\")",
                      "int fd = open((const char *)path"):
            self.assertIn(token, self.source)
        sidecar = self.source[
            self.source.index("static gX_I1 gX_Texture_DDSSidecar"):
            self.source.index("gX_Texture gX_Texture_Load(")]
        self.assertIn("S_ISREG(info.st_mode)", sidecar)

    def test_rm_watcher_uses_resolved_source_and_sidecar(self):
        source = (ROOT / "src/resource/resource.c").read_text()
        for token in ("gX_Resource_SourceStamp", "gX_Path_ResolveOverride",
                      "gX_Resource_OverrideType", "\".dds\"",
                      "slot->loadMtimes[hi] = fileStamp"):
            self.assertIn(token, source)

    #ai: GX-I192 — the watcher arms a lazy reload; only a validated candidate
    #    may replace the heap value, and both shader sources are watched.
    def test_rm_reload_is_lazy_and_validated(self):
        source = (ROOT / "src/resource/resource.c").read_text()
        heap = (ROOT / "src/resource/rmheap.c").read_text()
        for token in ("slot->stale[hi] = 1", "gX_Resource_ReloadIfStale",
                      "gX_RMHeap_ReloadResolved", "gX_RMHeap_IndexOfPtr",
                      "gX_Resource_SourceStamp2", "h->fileName2[hi]"):
            self.assertIn(token, source)
        self.assertNotIn("gX_RMHeap_Reload(h, hi, fn, fn2)", source)
        for token in ("gX_RMHeap_LoadedValueValid", "gX_Texture_LastLoadFallback",
                      "gX_RHI_Shader_GetDefault", "gX_RMHeap_DiscardCandidate",
                      "gX_RMHeap_IndexOfPtr", "Rejected resource reload candidate"):
            self.assertIn(token, heap)
        reload_block = heap[heap.index("gX_RMHeap_ReloadResolved("):
                            heap.index("gX_RMHeap_Reload(gX_Heap")]
        self.assertLess(reload_block.index("gX_RMHeap_LoadedValueValid"),
                        reload_block.index("gX_RMHeap_Unload_Slot"))
        self.assertIn("memcpy(slot, candidate, blockSize)", reload_block)

    def test_fallback_is_distinct_from_a_real_texture(self):
        header = (ROOT / "src/wrappers/texture.h").read_text()
        self.assertIn("gX_Texture_LastLoadFallback", header)
        self.assertIn("fallback", header)
        gate = (ROOT / "scripts/texture_assets_check.py").read_text()
        for token in ("fallback_probe", "texture fallback identity failed",
                      "fallback_real.log"):
            self.assertIn(token, gate)

    def test_dds_bc_formats_match_transfer(self):
        texture = (ROOT / "src/wrappers/texture.c").read_text()
        for token in ("0x83F1", "0x83F3", "0x8C4D", "0x8C4F",
                      "DDS_FORMAT:"):
            self.assertIn(token, texture)
        gate = (ROOT / "scripts/texture_assets_check.py").read_text()
        self.assertIn("dds_format_probe", gate)
        self.assertIn("bc3-srgb.dds", gate)

    def test_dds_generated_mips_are_bounded(self):
        for token in ("GX_T_DDS_MIP_FAIL", "DDS_MIPS: id=",
                      "gX_RHI_TEXTURE_MAX_LEVEL",
                      "gX_Texture_FormatHint(internalFormat)", "mipGenerated"):
            self.assertIn(token, self.source)
        gate = (ROOT / "scripts/texture_assets_check.py").read_text()
        for token in ("dds_mip_probe", "GX_T_DDS_MIP_FAIL",
                      "DDS generated mip arm failed", "rejected_generated"):
            self.assertIn(token, gate)

    def test_override_sidecar_reuses_root_containment(self):
        block = self.source[
            self.source.index("} else if (overrideResult > 0) {"):
            self.source.index("if (ddsPath[0]) textu = gX_Texture_Load_DDS")]
        self.assertIn("gX_Path_ResolveOverride(\"texture\"", block)
        self.assertIn("refused unsafe DDS sidecar", block)


if __name__ == "__main__":
    unittest.main()
