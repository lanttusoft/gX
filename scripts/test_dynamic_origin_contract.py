#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C03 — display-free contract for dynamic-cube origin ownership.
"""Pin producer-recorded origin, current face-set gate and legacy control."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
MODEL = (ROOT / "src/renderer/gfx/model.c").read_text()
GATE = (ROOT / "scripts/dynamic_origin_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()


class DynamicOriginContract(unittest.TestCase):
    def test_producer_records_only_completed_capture(self):
        self.assertIn("if (cubeOk)", DRAW)
        self.assertIn("dynamicCapturePosition = cubePos", DRAW)
        self.assertIn("DYNAMIC_CAPTURE", DRAW)

    def test_consumer_uses_current_recorded_origin(self):
        self.assertIn("dynamicCurrent", MODEL)
        self.assertIn("cubeUpdatedThisFrame", MODEL)
        self.assertIn("GX_T_DYNAMIC_LEGACY_ORIGIN", MODEL)
        self.assertIn("dynamicCapturePosition", MODEL)
        self.assertIn("DYNAMIC_ORIGIN", MODEL)

    def test_material_cube_is_draw_local(self):
        #ai: GX-I201/GX-I108 — dynamic/probe/injected cubes are draw-local
        #    overrides; the authored material table is never mutated, and the
        #    warm-skip trace must never see matCube == dynamic.
        for token in ("modelCubemap", "injectedMapIDs", "DYNAMIC_MATERIAL",
                      "modelCubemap.id"):
            self.assertIn(token, MODEL)
        self.assertNotIn("savedModelCubemap", MODEL)
        self.assertNotIn("restoreModelCubemap", MODEL)
        self.assertIn("matCube", GATE)
        self.assertIn("material retained the dynamic cube", GATE)
        self.assertIn("GX_T_DYNAMIC_BIND_TRACE", GATE)

    def test_unused_dynamic_cube_requires_consumer(self):
        for token in ("iblFallback", "ENABLE_ENV_AMBIENT",
                      "iblFallback = gfx->state.ENABLE_ENV_AMBIENT && !gfx->ibl.ready",
                      "cubemapNeeded = anyReflective || ssrPassWillRun || iblFallback"):
            self.assertIn(token, DRAW)
        for token in ("capture_preset_gate", "no_consumer", "consumer_control",
                      "unused dynamic cube captured without a consumer",
                      "consumer control did not capture a complete cube",
                      "ENABLE_PLANAR_REFLECTIONS", "ENABLE_ENV_AMBIENT"):
            self.assertIn(token, GATE)

    def test_cube_view_requires_current_capture(self):
        pipeline = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("gfx->reflection.cubeUpdatedThisFrame", pipeline)
        self.assertIn("cube_view_baseline", GATE)
        self.assertIn("cube_view_skip_baseline", GATE)
        self.assertIn("warm-skipped cube inspector drew retained content",
                      GATE)
        self.assertIn("capture_cube_view", GATE)

    def test_gate_is_registered(self):
        self.assertIn("DYNAMIC_CAPTURE", GATE)
        self.assertIn("GX_T_DYNAMIC_LEGACY_ORIGIN", GATE)
        self.assertIn("GX_T_CUBEMAP_SKIP_FROM", GATE)
        self.assertIn("unused=0", GATE)
        self.assertIn("[gate.dynamic-origin]", MANIFEST)


if __name__ == "__main__":
    unittest.main()
