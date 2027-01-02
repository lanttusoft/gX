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
        #ai: GX-I366 slice 4 — live Phong cascade sampler and weighted shadow tail.
        cls.phong = cls.shader[
            cls.shader.index("} else if (lightingModel == 3) {", main):
            cls.shader.index("float shadowDiffuseAttn", main)]
        cls.pbr = cls.shader[
            cls.shader.index("} else if (lightingModel == 4)", main):
            cls.shader.index("} else if (lightingModel == 3) {", main)]

    def test_calc_positions_selects_tangent_space_with_a_map(self):
        start = self.shader.index("void calc_positions(out Positions pos)")
        end = self.shader.index("\n}", start) + 2
        helper = self.shader[start:end]
        self.assertIn("if (GX_TANGENT_NORMAL) {", helper)
        self.assertIn("hasDetailNormalMap", self.shader)
        self.assertIn("pos.lightpos = fs_in.tangentLightPosition;", helper)
        self.assertIn("pos.viewpos = fs_in.tangentViewPosition;", helper)
        self.assertIn("pos.fragpos = fs_in.tangentFragPosition;", helper)

    def test_live_phong_sun_uses_tangent_light_with_a_map(self):
        self.assertIn("vec3 worldLdir = normalize(lightPosition);", self.phong)
        self.assertIn(
            "vec3 ldir = (GX_TANGENT_NORMAL)\n"
            "            ? normalize(pos.lightpos) : worldLdir;", self.phong
        )
        self.assertIn("shadowNormal = gX_SafeNormalize(", self.phong)
        self.assertIn(
            "transpose(fs_in.matTNB) * normal, vec3(0.0, 1.0, 0.0));",
            self.phong
        )
        self.assertIn(
            "gX_SunShadowSample(fs_in.fragPosition,\n"
            "                fs_in.lightspaceFragPosition, vDist, "
            "shadowNormal, worldLdir);", self.phong
        )

    def test_point_shadow_bias_uses_world_space(self):
        self.assertIn("vec3 worldN = GX_TANGENT_NORMAL", self.pbr)
        self.assertIn("dot(worldN, -normalize(ltf))", self.pbr)
        self.assertIn("dot(shadowNormal, -normalize(ltf))", self.phong)
        start = self.shader.index("void phong(")
        end = self.shader.index("\n}\n\n#if QUALITY", start) + 2
        helper = self.shader[start:end]
        self.assertIn("vec3 worldNormal = GX_TANGENT_NORMAL", helper)
        self.assertIn("dot(worldNormal, -normalize(ltf))", helper)

    def test_safe_normalize_rejects_non_finite_length(self):
        start = self.shader.index("vec3 gX_SafeNormalize(vec3 value")
        end = self.shader.index("\n}", start) + 2
        helper = self.shader[start:end]
        self.assertIn("!isnan(lengthValue)", helper)
        self.assertIn("!isinf(lengthValue)", helper)

    def test_ssr_normal_final_return_is_safe(self):
        start = self.shader.index("vec3 calc_ssr_normal(vec2 texCoords)")
        end = self.shader.index("\n}", start) + 2
        helper = self.shader[start:end]
        self.assertIn(
            "return gX_SafeNormalize(normal, vec3(0.0, 1.0, 0.0));",
            helper
        )
        self.assertNotIn("return normalize(normal);", helper)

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
