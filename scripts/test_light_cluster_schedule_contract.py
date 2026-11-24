#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: L01 Forward+ schedule contract. The tile grid must be built before the
#   opaque consumer, and a mask bit beyond the current light span must not
#   select a retained tail record.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
SHADER = ROOT / "resources/shader/standard.frag"
CLUSTERS = ROOT / "src/renderer/gfx/clusters.c"
CHECK = ROOT / "scripts/cluster_schedule_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class LightClusterScheduleContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pipeline = PIPELINE.read_text()
        cls.shader = SHADER.read_text()
        cls.clusters = CLUSTERS.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_cluster_pass_precedes_opaque(self):
        enum = self.pipeline.index("PASS_CLUSTERS")
        opaque = self.pipeline.index("PASS_OPAQUE")
        self.assertLess(enum, opaque)
        table = self.pipeline.index('{"clusters",')
        table_opaque = self.pipeline.index('{"opaque",')
        self.assertLess(table, table_opaque)
        self.assertIn("Pass_RunRange(gfx, outputRT, PASS_REFLECTIONS, PASS_CLUSTERS);",
                      self.pipeline)
        self.assertIn("Pass_RunRange(gfx, outputRT, PASS_CLUSTERS, PASS_OPAQUE);",
                      self.pipeline)
        self.assertIn("Pass_RunRange(gfx, outputRT, PASS_OPAQUE, PASS_LABELS);",
                      self.pipeline)
        self.assertNotIn("Pass_RunRange(gfx, outputRT, PASS_SSR_VIS, PASS_CLUSTERS);",
                         self.pipeline)
        self.assertNotIn("Pass_RunRange(gfx, outputRT, PASS_CLUSTERS, PASS_SCENE_COPY);",
                         self.pipeline)

    def test_shader_rejects_out_of_span_mask_bits(self):
        self.assertIn("if (i < 0 || i >= lightsAmount) continue;",
                      self.shader)
        self.assertIn("clusteredEnabled == 1", self.shader)

    def test_trace_and_gate(self):
        for token in ("GX_T_CLUSTER_TRACE", "CLUSTERS: build frame=",
                      "tiles=%dx%d span=%u"):
            self.assertIn(token, self.clusters)
        for token in ("passes[\"clusters\"] < passes[\"opaque\"]",
                      "cluster build trace missing",
                      "current tile grid feeds the opaque draw"):
            self.assertIn(token, self.check)
        self.assertIn("cluster-schedule-check", self.makefile)
        self.assertIn('script = "cluster_schedule_check.py"', self.gates)


if __name__ == "__main__":
    unittest.main()
