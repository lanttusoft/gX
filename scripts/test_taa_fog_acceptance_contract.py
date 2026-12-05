#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-6 — pin TAA and fog publication to accepted fullscreen production.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
TAA = ROOT / "src/renderer/gfx/taa.c"
TAA_H = ROOT / "src/renderer/gfx/taa.h"
TEMPORAL = ROOT / "src/renderer/gfx/temporal_history.c"
TEMPORAL_H = ROOT / "src/renderer/gfx/temporal_history.h"
FOG = ROOT / "src/renderer/gfx/fog_volume.c"
FOG_GATE = ROOT / "scripts/sky_fog_freshness_check.py"
TAA_GATE = ROOT / "scripts/taa_resolve_acceptance_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class TemporalFogAcceptanceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.taa = TAA.read_text()
        cls.taa_h = TAA_H.read_text()
        cls.temporal = TEMPORAL.read_text()
        cls.temporal_h = TEMPORAL_H.read_text()
        cls.fog = FOG.read_text()
        cls.fog_gate = FOG_GATE.read_text()
        cls.taa_gate = TAA_GATE.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_reject_pass_preserves_index_and_parity(self):
        self.assertIn("gX_RendererGFX_TemporalHistory_RejectPass",
                      self.temporal_h)
        self.assertIn("gX_RendererGFX_TemporalHistory_RejectPass",
                      self.temporal)
        start = self.temporal.index(
            "gX_RendererGFX_TemporalHistory_RejectPass")
        body = self.temporal[start:start + 260]
        self.assertIn("historyValid = false", body)
        self.assertIn("clearPending = true", body)
        self.assertIn("passActive = false", body)
        self.assertNotIn("frameIndex", body)
        self.assertNotIn("parity", body)

    def test_taa_checks_resolve_acceptance_before_publication(self):
        for token in ("GX_T_TAA_DRAW_REJECT", "GX_T_TAA_SECOND_VIEW_REJECT",
                      "TAA_RESOLVE:", "taaAccepted",
                      "gX_RendererGFX_TemporalHistory_RejectPass",
                      "second_view", "GX_T_TAA_RESOLVE_TRACE"):
            self.assertIn(token, self.taa)
        draw = self.taa.index("taaAccepted = gX_Drawing_DrawScreenQuad")
        reject = self.taa.index("if (!taaAccepted)", draw)
        copy = self.taa.index("Copy TAA resolve result", reject)
        commit = self.taa.index(
            "gX_RendererGFX_TemporalHistory_CommitPass(&gfx->taa.temporal)",
            copy)
        stamp = self.taa.index("gfx->taa.lastResolveFrame = "
                               "maindata.frameCount", commit)
        self.assertGreater(reject, draw)
        self.assertGreater(copy, reject)
        self.assertGreater(commit, copy)
        self.assertGreater(stamp, commit)

    def test_taa_readbacks_use_scoped_helper(self):
        self.assertNotIn("glReadPixels", self.taa)
        for token in ("gX_RHI_ReadPixelsChecked(taaSrc->id",
                      "gfx->taa.historyMap.wrapper.rt.id, 1, 0, 0,",
                      "gX_RHI_ReadPixelsChecked(taaResolve->wrapper.rt.id",
                      "memset(s_snapHist, 0"):
            self.assertIn(token, self.taa)

    def test_fog_publishes_only_accepted_lut(self):
        for token in ("GX_T_FOG_LUT_DRAW_REJECT",
                      "GX_T_FOG_LUT_SECOND_VIEW_REJECT",
                      "lutAccepted", "FOG_LUT: produced frame=",
                      "accepted=%d", "gfx->ssr.fogLutFrame = 0",
                      "s_fogLutSecondViewReject"):
            self.assertIn(token, self.fog)
        draw = self.fog.index("lutAccepted = gX_Drawing_DrawScreenQuad")
        publish = self.fog.index("gfx->ssr.fogLutFrame = "
                                 "maindata.frameCount", draw)
        reject = self.fog.index("gfx->ssr.fogLutFrame = 0", publish)
        self.assertGreater(publish, draw)
        self.assertGreater(reject, publish)

    def test_gates_cover_reject_and_two_views(self):
        for token in ("GX_T_TAA_DRAW_REJECT",
                      "GX_T_TAA_SECOND_VIEW_REJECT", "check_single_reject",
                      "check_second_view_reject", "rejected[\"history\"]",
                      "rejected[\"clear\"]"):
            self.assertIn(token, self.taa_gate)
        for token in ("GX_T_FOG_LUT_DRAW_REJECT",
                      "GX_T_FOG_LUT_SECOND_VIEW_REJECT",
                      "fog_two_accepts", "fog_reject_fresh"):
            self.assertIn(token, self.fog_gate)
        self.assertIn("taa-resolve-acceptance-check", self.makefile)
        self.assertIn("[gate.taa-resolve-acceptance]", self.gates)
        self.assertIn('script = "taa_resolve_acceptance_check.py"',
                      self.gates)


if __name__ == "__main__":
    unittest.main()
