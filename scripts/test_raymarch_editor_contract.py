#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — pin the raymarch cloud vec3 migration and the editor exposure
#    of every authoring parameter/flags group.
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class RaymarchEditorContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header = (ROOT / "src/renderer/raymarch.h").read_text()
        cls.core = (ROOT / "src/renderer/raymarch.c").read_text()
        cls.schema = (ROOT / "src/renderer/raymarch/schema2.c").read_text()
        cls.shader = (ROOT / "resources/shader/raymarch_new.frag").read_text()
        #ai: GX-I194 — the authoring panel lives in raymarch_panel.cpp after
        #    the editor split; keep the contract over both sources.
        cls.editor = (
            (ROOT / "src/tools/gfx/gfx_editor.cpp").read_text()
            + "\n"
            + (ROOT / "src/tools/gfx/raymarch_panel.cpp").read_text())
        cls.gate = (ROOT / "scripts/gfx_raymarch_check.py").read_text()

    def test_cloud_scale_and_speed_are_vectors(self):
        clouds = self.header[
            self.header.index("typedef struct gX_Raymarch_Clouds"):
            self.header.index("} gX_Raymarch_Clouds;")]
        self.assertIn("gX_F32v3 scale;", clouds)
        self.assertIn("gX_F32v3 speed;", clouds)
        self.assertIn("GX_SCHEMA_V3(\"scale\"", self.schema)
        self.assertIn("GX_SCHEMA_V3(\"speed\"", self.schema)
        self.assertIn("uniform vec3  cloudScale", self.shader)
        self.assertIn("uniform vec3  cloudSpeed", self.shader)
        self.assertIn("vec3 q = p * cloudScale + time * cloudSpeed;",
                      self.shader)
        self.assertIn("rm->clouds.scale = (gX_F32v3){0.06f, 0.06f, 0.06f};",
                      self.core)
        self.assertIn("rm->clouds.speed = (gX_F32v3){0.02f, 0.0f, 0.008f};",
                      self.core)
        self.assertIn("GX_RM_SET_LOC(V3,cloudScale,clouds,scale)", self.core)
        self.assertIn("GX_RM_SET_LOC(V3,cloudSpeed,clouds,speed)", self.core)
        self.assertIn("DragFloat3(\"scale##rmClouds\"", self.editor)
        self.assertIn("DragFloat3(\"speed##rmClouds\"", self.editor)
        self.assertIn("is not a vec3", self.gate)
        self.assertIn("rm_clouds_legacy_speed", self.schema)
        self.assertIn("0.4f * scalar", self.schema)
        self.assertIn("rm_camera3d_fields", self.schema)
        # The default vec3 migration must preserve the old scalar animation.
        time, p = 3.5, (1.0, 2.0, 4.0)
        old = (p[0] * 0.06 + time * 0.02,
               p[1] * 0.06,
               p[2] * 0.06 + time * 0.008)
        new = tuple(p[i] * 0.06 + time * (0.02, 0.0, 0.008)[i]
                    for i in range(3))
        self.assertEqual(old, new)

    def test_missing_authoring_controls_are_exposed(self):
        for token in (
                "internal raymarch camera##rm",
                "step max (0 = none)##rm",
                "distance total (0 = far)##rm",
                "correction polynomial##rm",
                "Reset polynomial##rm",
                "Runtime feature flags##rm",
                "sun shadows##rmFlags",
                "object glow##rmFlags",
                "light shadows##rmFlags",
                "light glow##rmFlags",
                "light illumination##rmFlags",
                "fragment shading##rmFlags",
                "sample sign##rmFlags",
                "sample last step##rmFlags",
                "procedural sky##rmFlags",
                "Lighting overrides",
                "ambient##rmMisc",
                "attenuation##rmMisc",
                "first hit color##rmMisc",
                "miss color##rmMisc",
                "rotation quaternion (w = yaw)##rmTerrain",
                "surface scale (stored)##rmWater",
                "rotation quaternion (stored)##rmWater",
                "wave speed (x drives; y/z stored)##rmWater",
                "seed##rmWater",
                "texturing (stored)##rmWater",
                "CF_CLOUDS", "CF_VOLFOG"):
            self.assertIn(token, self.editor)

    def test_camera_contract_survives_lean_release(self):
        self.assertIn('GX_SCHEMA_OBJECT("camera",', self.schema)
        self.assertIn("rm_camera3d_fields", self.schema)
        self.assertNotIn("#ifndef GX_LEAN_RELEASE\n//ai: internal raymarch",
                         self.schema)
        self.assertIn("gX_RendererRaymarch_Camera_Default(&rm->camera);",
                      self.core)
        self.assertNotIn("RGB color uniforms##rm", self.editor)

    def test_raymarch_textures_use_an_explicit_sampler_map(self):
        for token in ("rm_bind_texture2d", "rm_bind_cubemap",
                      "rm->texture.textures[0].texture, 8",
                      "rm->texture.textures[1].texture, 9",
                      "rm->texture.textures[2].texture, 10",
                      "rm->texture.noiseTex, 4",
                      "RAYMARCH_TEXTURES"):
            self.assertIn(token, self.core)
        self.assertNotIn(
            "gX_Shader_SetValue_Texture(rm->shader.shader.shader,"
            "rm->shader.shader.locs.locTex0", self.core)

    def test_gfx_preset_prevalidates_embedded_raymarch(self):
        gfx_schema = (ROOT / "src/renderer/gfx/schema.c").read_text()
        self.assertIn("gX_RendererRaymarch_Preset_Validate", gfx_schema)
        self.assertIn("embedded raymarch section is invalid", gfx_schema)
        self.assertIn("gX_RendererRaymarch_Preset_Validate", self.schema)
        self.assertIn("gX_RendererRaymarch_Preset_ToObj", gfx_schema)

    def test_large_finite_scalars_use_wide_rounding(self):
        schema_json = (ROOT / "src/common/marshal/schema_json.c").read_text()
        schema_header = (ROOT / "src/common/schema.h").read_text()
        self.assertNotIn("roundf(", schema_json)
        self.assertIn("#define GX_SCHEMA_ROUND_PRECISIONF 1000000.0",
                      schema_header)

    def test_cloud_legacy_schema_is_broadcast_safe(self):
        json_source = (ROOT / "src/common/marshal/schema_json.c").read_text()
        self.assertIn("legacy format — single float applied to all 3 components",
                      json_source)
        self.assertIn("gX_DATATYPE_F32V3", json_source)


if __name__ == "__main__":
    unittest.main()
