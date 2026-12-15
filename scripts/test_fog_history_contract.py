#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I086/TAA — live fog/sky edits invalidate temporal history before the
#   frame's Halton jitter is selected, not after geometry has used it.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
TAA = ROOT / "src/renderer/gfx/taa.c"
TAA_H = ROOT / "src/renderer/gfx/taa.h"
UPDATE = ROOT / "src/renderer/gfx/update.c"
MAKEFILE = ROOT / "Makefile"


class FogHistoryContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.taa = TAA.read_text()
        cls.taa_h = TAA_H.read_text()
        cls.update = UPDATE.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_signature_covers_atmosphere_and_sky_edits(self):
        for field in (
            "gfx->state.ENABLE_FOG",
            "gfx->state.ENABLE_PROCEDURAL_SKY",
            "gfx->state.ENABLE_SKYBOX",
            "gfx->sky.visibleImageSky",
            "gfx->fog.matchVoidColor",
            "gfx->fog.near",
            "gfx->fog.far",
            "gfx->fog.heightDensity",
            "gfx->fog.heightBase",
            "gfx->fog.color.r",
            "gfx->sky.color.r",
            "gfx->fogVolume.density",
            "gfx->fogVolume.scattering",
            "gfx->fogVolume.heightFalloff",
            "gfx->fogVolume.hgAsymmetry",
            "gfx->fogVolume.color.r",
            "gfx->fogVolume.matchSceneFog",
            "gfx->fogVolume.enablePointLights",
            "gfx->godray.density",
        ):
            self.assertIn(field, self.taa)

    def test_signature_check_runs_before_jitter(self):
        self.assertIn("gX_RendererGFX_TAA_CheckHistory", self.taa_h)
        self.assertIn("gX_I0 gX_RendererGFX_TAA_CheckHistory", self.taa)
        check = self.update.index("gX_RendererGFX_TAA_CheckHistory(gfx);")
        jitter = self.update.index("compute Halton jitter for TAA", check)
        self.assertLess(check, jitter)
        self.assertIn("gX_RendererGFX_TAA_CheckHistory(gfx);", self.taa)

    def test_gate_is_wired(self):
        self.assertIn("test_fog_history_contract.py", self.makefile)


if __name__ == "__main__":
    unittest.main()
