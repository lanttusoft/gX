#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G09 — velocity resize must unload the old tuple, and the repeated-resize
#   gate must prove one live allocation rather than a per-resize leak.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
UPDATE = ROOT / "src/renderer/gfx/update.c"
RT_HELPERS = ROOT / "src/renderer/gfx/rt_helpers.c"
TEXTURE = ROOT / "src/renderer/gfx/texture.c"
BOILERPLATE = ROOT / "src/renderer/gfx/boilerplate.h"
MAIN_UPDATE = ROOT / "src/main_update.c"
CHECK = ROOT / "scripts/velocity_resize_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


class VelocityResizeContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.update = UPDATE.read_text()
        cls.rt_helpers = RT_HELPERS.read_text()
        cls.texture = TEXTURE.read_text()
        cls.boilerplate = BOILERPLATE.read_text()
        cls.main_update = MAIN_UPDATE.read_text()
        cls.check = CHECK.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gates = GATES.read_text()

    def test_velocity_resize_uses_the_sized_reload_helper(self):
        start = self.update.index("//opencode: v0.1.38 — velocity buffer")
        end = self.update.index("gfx->velocity.hasPrevVP = false;", start)
        block = self.update[start:end]
        self.assertIn("gX_RendererGFX_RT_ReloadSized(&gfx->velocity.map", block)
        self.assertNotIn("velocity.map.wrapper.loadingState.loaded = false",
                         block)
        self.assertNotIn("velocity.map.wrapper.loadingState.loadAsap = true",
                         block)

    def test_unload_is_idempotent_and_clears_handles(self):
        self.assertIn("map->wrapper.loadingState.loaded || map->wrapper.rt.id != 0",
                      self.texture)
        self.assertIn("gX_RenderTexture_Unload(map->wrapper.rt);", self.texture)
        self.assertIn("map->wrapper.rt = (gX_RenderTexture){0};", self.texture)
        self.assertIn("gX_RendererGFX_RenderTexture_Unload(map);",
                      self.rt_helpers)
        self.assertNotIn("if (map->wrapper.loadingState.loaded)\n"
                         "        gX_RendererGFX_RenderTexture_Unload(map);",
                         self.rt_helpers)
        self.assertIn("gX_RendererGFX_RenderTexture_Unload(&(gfx)->field)",
                      self.boilerplate)

    def test_repeated_resize_hook_and_gate(self):
        for token in ("GX_RESIZE_STRESS", "GX_RESIZE_STRESS_FRAME",
                      "GX_RESIZE_STRESS_EVERY", "MAIN: resize stress",
                      "step >= 20"):
            self.assertIn(token, self.main_update)
        for token in ("VELOCITY_STATE", "GX_T_VELOCITY_RESIZE_TRACE",
                      "gX_RendererGFX_RT_VramBytes"):
            self.assertIn(token, self.update)
        for token in ("len(stress) == 20", "velocity vram mismatch",
                      "spread <= 1_000_000", "one live velocity tuple"):
            self.assertIn(token, self.check)
        self.assertIn("velocity-resize-check", self.makefile)
        self.assertIn('script = "velocity_resize_check.py"', self.gates)


if __name__ == "__main__":
    unittest.main()
