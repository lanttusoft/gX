#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: display-free source contract for GX-I127. The view effect owns a separate
#   render camera/view; gameplay, shadow and screen-space UI paths keep their
#   existing camera owner.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
GFX = ROOT / "src" / "renderer" / "gfx"
VIEW_EFFECT = GFX / "view_effect.c"
UPDATE = GFX / "update.c"
PIPELINE = GFX / "gfx_pipeline.c"


class ViewEffectContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.view_effect = VIEW_EFFECT.read_text()
        cls.update = UPDATE.read_text()
        cls.pipeline = PIPELINE.read_text()

    def test_render_camera_is_separate_from_gameplay(self):
        self.assertIn("camera.render3D", self.view_effect)
        self.assertIn("camera.renderView", self.view_effect)
        self.assertIn("&camera.camera3D", self.view_effect)
        self.assertNotIn("camera.camera3D =", self.view_effect)
        self.assertNotIn("camera.camera3D.", self.view_effect)

    def test_render_consumers_use_the_render_view(self):
        expected = {
            "shader.c": ("camera.renderView", "camera.render3D"),
            "taa.c": ("camera.renderView", "camera.render3D"),
            "velocity.c": ("camera.renderView", "camera.render3D"),
            "motionblur.c": ("camera.renderView", "camera.render3D"),
            "fog_volume.c": ("camera.renderView", "camera.render3D"),
            "clusters.c": ("camera.renderView", "camera.render3D"),
            "terrain.c": ("camera.renderView", "camera.render3D"),
            "sun_uv.c": ("camera.renderView", "camera.render3D"),
            "mirror.c": ("camera.renderView", "camera.render3D"),
            "contact.c": ("camera.renderView", "camera.render3D"),
            "particle.c": ("camera.renderView", "camera.render3D"),
            "splat.c": ("camera.renderView", "camera.render3D"),
            "weather.c": ("camera.renderView", "camera.render3D"),
            "oracle_gpu.c": ("camera.render3D",),
            "gfx_render.c": ("camera.renderView", "camera.render3D"),
            "draw.c": ("camera.renderView", "camera.render3D"),
        }
        for name, needles in expected.items():
            text = (GFX / name).read_text()
            clean = text.replace("sun.camera.camera3D", "")
            for needle in needles:
                self.assertIn(needle, text, f"{name} missing {needle}")
            self.assertNotIn("camera.camera3D", clean,
                             f"{name} still reads the gameplay camera")

    def test_non_render_owners_keep_the_gameplay_camera(self):
        self.assertIn("camera.camera3D", (GFX / "update.c").read_text())
        scene = (GFX / "scene.c").read_text()
        self.assertIn("camera.camera3D", scene)
        self.assertIn("gX_Mouse_GetRay(screenPos, camera.render3D)", scene)
        self.assertIn("camera.camera3D", (GFX / "showcase.c").read_text())
        self.assertIn("camera.camera3D",
                      (GFX / "viewport_grid.c").read_text())
        self.assertIn("sun.camera.camera3D",
                      (GFX / "gfx_render.c").read_text())
        self.assertIn("cubeCenter = camera.camera3D.position",
                      (GFX / "model.c").read_text())

    def test_update_precedes_history_and_draw_refreshes(self):
        self.assertLess(self.update.index("gX_RendererGFX_ViewEffect_Update"),
                        self.update.index("gX_RendererGFX_TAA_CheckHistory"))
        self.assertIn("gX_RendererGFX_ViewEffect_Refresh", self.pipeline)
        end = self.pipeline[self.pipeline.index("gX_RendererGFX_Profile_End"):
                             self.pipeline.index("gfx->taaPrevVP =")]
        self.assertIn("camera.renderView", end)

    def test_screen_space_ui_does_not_read_the_render_camera(self):
        for path in list((ROOT / "src" / "gui").rglob("*")):
            if path.is_file() and path.suffix in (".c", ".h", ".cpp"):
                text = path.read_text(errors="ignore")
                self.assertNotIn("camera.render3D", text, str(path))
                self.assertNotIn("camera.renderView", text, str(path))
        editor = ROOT / "src" / "tools" / "gfx" / "gfx_editor.cpp"
        text = editor.read_text(errors="ignore")
        self.assertNotIn("camera.render3D", text)
        self.assertNotIn("camera.renderView", text)


if __name__ == "__main__":
    unittest.main()
