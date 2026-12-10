#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: refraction/glass contract: opaque-depth SSR must not own refractive or
#   alpha-blended pixels, and the Glass material preset carries its tint into
#   the refracted background instead of leaving transmission off.

from pathlib import Path
import unittest

from gfx_editor_sources import editor_source_text


ROOT = Path(__file__).resolve().parents[1]


class RefractionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = (ROOT / "src/renderer/gfx/model.c").read_text()
        cls.editor = editor_source_text()

    def test_ssr_is_disabled_for_refractive_or_blended_surfaces(self):
        self.assertIn(
            "gX_I1 forwardOnlySurface = gfx_glass_post_capture(\n"
            "            model->params.enableRefraction, "
            "model->params.enableBlending,\n"
            "            model->params.blendOpacity, gfx->state.shaderQuality);",
            self.model)
        self.assertIn(
            "if (forwardOnlySurface)\n"
            "            receiveSSR = 0;", self.model)

    def test_glass_preset_enables_transmission_tint(self):
        start = self.editor.index("} else if (preset == 3) {")
        end = self.editor.index("} else if (preset == 4) {", start)
        branch = self.editor[start:end]
        self.assertIn("model->params.enableRefraction = 1;", branch)
        self.assertIn("model->params.colorTransmission = 1;", branch)
        self.assertIn("model->params.transmissionTintStrength = 0.6f;", branch)


if __name__ == "__main__":
    unittest.main()
