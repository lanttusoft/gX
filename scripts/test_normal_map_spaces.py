#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: source contract for normal-map shading spaces. With a map active the
#   fragment normal and Positions are tangent-space; direct Phong lighting and
#   PBR IBL must consume that space, while cubemap lookups need world-space.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class NormalMapSpaceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shader = (ROOT / "resources/shader/standard.frag").read_text()
        marker = "//opencode: full PBR/Phong path - used on raylib backend"
        main = cls.shader.index("void main()", cls.shader.index(marker))
        cls.phong = cls.shader[
            cls.shader.index("} else if (enablePhong == 1) {", main):
            cls.shader.index("float shadowAttn", main)]
        cls.pbr = cls.shader[
            cls.shader.index("} else if (usePBR == 1", main):
            cls.shader.index("} else if (enablePhong == 1) {", main)]

    def test_calc_positions_selects_tangent_space_with_a_map(self):
        start = self.shader.index("void calc_positions(inout Positions pos)")
        end = self.shader.index("\n}", start) + 2
        helper = self.shader[start:end]
        self.assertIn(
            "if ((enableMapNormal == 1) && (hasNormalMap == 1)) {", helper
        )
        self.assertIn("pos.lightpos = fs_in.tangentLightPosition;", helper)
        self.assertIn("pos.viewpos = fs_in.tangentViewPosition;", helper)
        self.assertIn("pos.fragpos = fs_in.tangentFragPosition;", helper)

    def test_live_phong_sun_uses_tangent_light_with_a_map(self):
        self.assertIn("vec3 worldLdir = normalize(lightPosition);", self.phong)
        self.assertIn(
            "vec3 ldir = ((enableMapNormal == 1) && (hasNormalMap == 1))\n"
            "            ? normalize(pos.lightpos) : worldLdir;", self.phong
        )
        self.assertIn(
            "shadowNormal = normalize(transpose(fs_in.matTNB) * normal);",
            self.phong
        )
        self.assertIn(
            "gX_Shadow_PCF(fs_in.lightspaceFragPosition, shadowNormal,\n"
            "                worldLdir, shadowMap);", self.phong
        )

    def test_pbr_ibl_rotates_tangent_normal_and_view_to_world(self):
        self.assertIn(
            "mat3 tangentToWorld = transpose(fs_in.matTNB);", self.pbr
        )
        self.assertIn("Nw = normalize(tangentToWorld * N);", self.pbr)
        self.assertIn("Vw = normalize(tangentToWorld * V);", self.pbr)
        self.assertIn("vec3 R = reflect(-Vw, Nw);", self.pbr)
        self.assertIn(
            "vec3 irradiance = texture(irradianceMap, Nw).rgb;", self.pbr
        )
        self.assertIn(
            "textureLod(prefilterMap, R, lod).rgb", self.pbr
        )


if __name__ == "__main__":
    unittest.main()
