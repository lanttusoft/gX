#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I108 — pin the linked-program sampler witness and its gate wiring.

from pathlib import Path
import unittest

import program_sampler_check as check


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts/program_sampler_check.py"
VALIDATE_H = ROOT / "src/rhi/rhi_validate.h"
CONSTANTS_H = ROOT / "src/renderer/gfx/constants.h"
SHADER_C = ROOT / "src/renderer/gfx/shader.c"
WATER_CFG = ROOT / "src/renderer/water.c"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class ProgramSamplerContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.check = CHECK.read_text()
        cls.validate_h = VALIDATE_H.read_text()
        cls.constants_h = CONSTANTS_H.read_text()
        cls.shader_c = SHADER_C.read_text()
        cls.water_cfg = WATER_CFG.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_gate_queries_linked_programs(self):
        for token in ("PROGRAM_SAMPLER:", "GX_T_SAMPLER_AUDIT",
                      "standard.frag", "water.frag", "gfx_ssr.frag",
                      "sampler units out of range"):
            self.assertIn(token, self.check)

    def test_dedicated_units_are_pinned(self):
        for token in ('"csmShadowMapArray": 10', '"pointShadowMaps": 20',
                      '"cubeMap": 9', '"normalMap": 1',
                      '"skyBox": 7', '"skyTex2D": 9',
                      '"depthMap": 3', '"colorMap": 4',
                      '"hizMap": 22', '"envMap": 24'):
            self.assertIn(token, self.check)

    def test_terrain_detail_avoids_the_light_grid_unit(self):
        self.assertIn("#define gX_GFX_TEXUNIT_TERRAIN_DETAIL 25",
                      self.constants_h)
        for token in ("terrain_capture", "GX_T_SAMPLER_AUDIT_FRAME",
                      "owned_fixture", '"terrainDetailMap": 25',
                      '"terrainAlbedoMap": 28', '"lightGridTex": 29',
                      "terrain detail shares the Forward+ grid unit",
                      "GX_NO_CLUSTER", "PROGRAM_SAMPLER_CLUSTER_OFF"):
            self.assertIn(token, self.check)

    def test_dump_is_deferred_and_lean_safe(self):
        self.assertIn("samplerAuditPending", self.shader_c)
        self.assertIn("gX_RHI_DumpProgramSamplers", self.validate_h)
        self.assertIn(
            "#define gX_RHI_DumpProgramSamplers(label, program) ((void)0)",
            self.validate_h)
        self.assertIn("water->samplerAuditedId", self.water_cfg)

    def test_parse_keeps_distinct_programs_and_latest_event(self):
        log = "\n".join((
            "PROGRAM_SAMPLER: label=/shaders/standard.frag program=7 "
            "name=albedoMap unit=4 type=0x8b5e",
            "PROGRAM_SAMPLER: label=/shaders/standard.frag program=7 "
            "name=shadowMap unit=8 type=0x8b5e",
            "PROGRAM_SAMPLER: label=/shaders/standard.frag program=9 "
            "name=albedoMap unit=5 type=0x8b5e",
            "PROGRAM_SAMPLER: label=/shaders/standard.frag program=7 "
            "name=albedoMap unit=6 type=0x8b5e",
        ))
        snapshots = check.parse(log)
        self.assertEqual(set(snapshots), {("standard.frag", 7),
                                          ("standard.frag", 9)})
        self.assertEqual(snapshots[("standard.frag", 7)],
                         {"albedoMap": (6, 0x8B5E)})
        self.assertEqual(snapshots[("standard.frag", 9)],
                         {"albedoMap": (5, 0x8B5E)})

    def test_reflected_type_and_mixed_unit_checks_reject_bad_traces(self):
        def valid():
            return {
                "albedoMap": (4, 0x8B5E),
                "shadowMap": (8, 0x8B5E),
                "lightmapMap": (5, 0x8B5E),
                "csmShadowMapArray": (10, 0x8DC1),
                "pointShadowMaps": (20, 0x8DC1),
                "cubeMap": (9, 0x8B60),
                "lightGridTex": (29, 0x8DD2),
            }
        good = {("standard.frag", 3): valid()}
        check.validate_label(good, "standard.frag",
                             check.REQUIRED["standard.frag"],
                             check.EXPECTED_UNITS["standard.frag"],
                             check.EXPECTED_TYPES["standard.frag"])
        wrong_type = valid()
        wrong_type["albedoMap"] = (4, 0x8B60)
        with self.assertRaisesRegex(RuntimeError, "type"):
            check.validate_label(
                {("standard.frag", 3): wrong_type}, "standard.frag",
                check.REQUIRED["standard.frag"],
                check.EXPECTED_UNITS["standard.frag"],
                check.EXPECTED_TYPES["standard.frag"])
        missing = valid()
        del missing["lightmapMap"]
        with self.assertRaisesRegex(RuntimeError, "missing samplers"):
            check.validate_label(
                {("standard.frag", 3): missing}, "standard.frag",
                check.REQUIRED["standard.frag"])
        mixed = valid()
        mixed["cubeMap"] = (4, 0x8B60)
        with self.assertRaisesRegex(RuntimeError, "mixed sampler types"):
            check.validate_label(
                {("standard.frag", 3): mixed}, "standard.frag")
        with self.assertRaisesRegex(RuntimeError, "no linked-program"):
            check.validate_label({}, "standard.frag")

    def test_contract_is_registered_in_cpu_manifest(self):
        manifest = (ROOT / "scripts/fixtures/check_cpu_tests.txt").read_text()
        self.assertIn(
            "python3 -m unittest discover -s scripts -p "
            "test_program_sampler_contract.py", manifest)

    def test_gate_is_registered(self):
        self.assertIn("program-sampler-check", self.makefile)
        self.assertIn("[gate.program-sampler]", self.gates)
        self.assertIn('script = "program_sampler_check.py"', self.gates)


if __name__ == "__main__":
    unittest.main()
