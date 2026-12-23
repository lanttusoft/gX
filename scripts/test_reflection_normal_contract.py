#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: reflection/normal contract — exact planar projection uses the geometric
#   plane; non-planar and SSR use world-space shading normals; detail-only
#   materials take the same tangent transform as base-normal materials.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
STANDARD = ROOT / "resources/shader/standard.frag"
MODEL = ROOT / "src/renderer/gfx/model.c"
DOC = ROOT / "docs/reflection_normal_contract.md"
MAKEFILE = ROOT / "Makefile"


class ReflectionNormalContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.standard = STANDARD.read_text()
        cls.doc = DOC.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_tangent_predicate_covers_detail_normals(self):
        self.assertIn("#define GX_TANGENT_NORMAL", self.standard)
        self.assertIn("hasDetailNormalMap", self.standard)
        self.assertEqual(
            self.standard.count(
                "(enableMapNormal == 1) && (hasNormalMap == 1)"), 0)
        self.assertGreaterEqual(self.standard.count("GX_TANGENT_NORMAL"), 7)

    def test_non_planar_path_intersects_in_world_space(self):
        start = self.standard.index("if (nonPlanarReflection == 1)")
        end = self.standard.index("reflHit = fs_in.fragPosition +", start)
        block = self.standard[start:end]
        self.assertIn("tangentToWorld * normal", block)
        self.assertIn("tangentToWorld * (pos.viewpos - pos.fragpos)", block)
        self.assertIn("reflectionPlaneNormal", block)
        self.assertIn("reflectionPlaneHeight", block)
        self.assertNotIn("transpose(fs_in.matTNB) * rd", block)

    def test_curved_env_lookup_is_exact(self):
        #ai: GX-I173 — the explicit curved path must use one ray/AABB exit and
        #    the corrected outgoing ray; legacy component-wise box stays the
        #    default for flat receivers only.
        self.assertIn("gX_Probe_BoxDirectionMode", self.standard)
        self.assertIn("uniform int gXCurvedExactBox = 1;", self.standard)
        start = self.standard.index("int curvedExact =")
        end = self.standard.index("vec3 cref = texture(cubeMap", start)
        block = self.standard[start:end]
        self.assertIn("gXCurvedExactBox", block)
        self.assertIn("envRefDir = -refDir", block)
        self.assertIn("gX_Probe_BoxDirectionMode", block)
        self.assertIn("gXProbeSkyOnlyA, envExact", block)
        model = MODEL.read_text()
        self.assertIn("curvedExactBoxLoc", model)
        self.assertIn("GX_T_CURVED_LEGACY_BOX", model)

    def test_ssr_normal_path_is_world_space(self):
        start = self.standard.index("vec3 calc_ssr_normal")
        end = self.standard.index(
            "return gX_SafeNormalize(normal, vec3(0.0, 1.0, 0.0));", start)
        block = self.standard[start:end]
        self.assertIn("transpose(fs_in.matTNB) * mapNormal", block)
        self.assertIn("hasDetailNormalMap", block)

    def test_document_and_wiring_exist(self):
        lowered = self.doc.lower()
        for phrase in ("geometric plane", "world-space shading normal",
                       "detail-only", "ssr needs the world normal",
                       "transparent ownership", "height/parallax"):
            self.assertIn(phrase, lowered)
        self.assertIn(
            "test_reflection_normal_contract.py",
            self.makefile
            + (ROOT / "scripts" / "fixtures" / "check_fast_tests.txt").read_text())


if __name__ == "__main__":
    unittest.main()
