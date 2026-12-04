#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the PBR light-culling witness: near-plane
#   coverage must be conservative, and the GPU gate must keep its fixture,
#   clustered/unclustered A/B and repeat controls wired.

from pathlib import Path
import unittest

import light_culling_specular_check as check


ROOT = Path(__file__).resolve().parents[1]


class LightCullContract(unittest.TestCase):
    def test_cpu_and_compute_keep_near_plane_lights(self):
        clusters = (ROOT / "src/renderer/gfx/clusters.c").read_text()
        kernel = (ROOT / "resources/shader/light_cull.comp").read_text()
        self.assertIn("Cluster_LightScreen", clusters)
        self.assertIn("cameraDistance <= radius + nearPlane", clusters)
        self.assertIn("return 2;", clusters)
        self.assertIn("coverage == 2", clusters)
        self.assertIn("pli.w > 0.5", kernel)

    def test_gate_fixture_is_a_behind_camera_specular_witness(self):
        document = check.fixture(True)
        self.assertEqual(len(document["models"]), 1)
        self.assertEqual(len(document["lights"]), 1)
        light = document["lights"][0]
        self.assertEqual(light["pos"], [0.0, 1.0, 8.0])
        self.assertEqual(document["models"][0]["params"]["pos"],
                         [0.0, 1.0, 0.0])
        self.assertTrue(document["models"][0]["params"]["usePBR"])
        self.assertFalse(document["state"]["ENABLE_REFLECTIONS"])
        self.assertFalse(document["state"]["ENABLE_SSR"])
        self.assertFalse(document["state"]["ENABLE_SHADOWS"])
        self.assertTrue(document["state"]["ENABLE_CLUSTERED"])
        self.assertTrue(document["state"]["ENABLE_RAW_OUTPUT"])

    def test_gate_and_wiring(self):
        script = (ROOT / "scripts/light_culling_specular_check.py").read_text()
        makefile = (ROOT / "Makefile").read_text()
        gates = (ROOT / "gates.toml").read_text()
        summary = (ROOT / "scripts/audit_summary.py").read_text()
        self.assertIn("GX_NO_CLUSTER", script)
        self.assertIn("clustered_vs_unclustered", script)
        self.assertIn("repeat", script)
        self.assertIn("light-culling-specular-check", makefile)
        self.assertIn("[gate.light-culling-specular]", gates)
        #ai: GX-I169 — gate names live in the manifest; the summary must load it
        #    instead of keeping a second hardcoded gate list.
        self.assertIn("gate_manifest.load", summary)


if __name__ == "__main__":
    unittest.main()
