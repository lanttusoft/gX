#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P1-7 — pin IBL pair publication to one accepted two-sided commit.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
UPDATE = ROOT / "src/renderer/gfx/update.c"
GATE = ROOT / "scripts/ibl_pair_acceptance_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class IblPairAcceptanceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.update = UPDATE.read_text()
        cls.gate = GATE.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_pair_requires_both_sides(self):
        for token in ("irrOk", "preOk", "pairOk",
                      "iblReleased", "IBL_PAIR:",
                      "GX_T_IBL_FORCE_REFRESH",
                      "GX_T_IBL_SKIP_PREFILTER",
                      "GX_T_IBL_FAIL_MIP"):
            self.assertIn(token, self.update)
        pair = self.update.index("gX_I1 pairOk = irrOk && preOk")
        publish_irr = self.update.index(
            "gfx->ibl.irradianceMap = newIrr;", pair)
        publish_pre = self.update.index(
            "gfx->ibl.prefilterMap = newPre;", publish_irr)
        old_irr = self.update.index("gX_RHI_Tex_Delete(oldIrr.id);", publish_pre)
        old_pre = self.update.index("gX_RHI_Tex_Delete(oldPre.id);", old_irr)
        self.assertLess(pair, publish_irr)
        self.assertLess(publish_irr, publish_pre)
        self.assertLess(publish_pre, old_irr)
        self.assertLess(old_irr, old_pre)

    def test_rejected_late_mip_releases_candidates(self):
        rejected = self.update.index("IBL prefilter draw rejected")
        release_pre = self.update.index("gX_RHI_Tex_Delete(preTex);", rejected)
        release_irr = self.update.index(
            "gX_RHI_Tex_Delete(newIrr.id);", release_pre)
        self.assertLess(rejected, release_pre)
        self.assertLess(release_pre, release_irr)
        self.assertIn("iblReleased++;", self.update[release_pre:])

    def test_gate_covers_atomic_and_failure_arms(self):
        for token in ("check_success", "check_failure", "expected_released",
                      "candidate_pre_zero", "released", "commit"):
            self.assertIn(token, self.gate)
        self.assertIn("ibl-pair-acceptance-check", self.makefile)
        self.assertIn("[gate.ibl-pair-acceptance]", self.gates)
        self.assertIn('script = "ibl_pair_acceptance_check.py"', self.gates)


if __name__ == "__main__":
    unittest.main()
