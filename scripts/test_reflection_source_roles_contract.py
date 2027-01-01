#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I201 — display-free controls for the reflection source/receiver split
#   and the tagged-pair forward SSR ownership.
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

import reflection_source_roles_check as check


ROOT = Path(__file__).resolve().parents[1]
DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
MODEL = (ROOT / "src/renderer/gfx/model.c").read_text()
GATE = (ROOT / "scripts/reflection_source_roles_check.py").read_text()
PAIR_GATE = (ROOT / "scripts/ssr_aux_pair_check.py").read_text()
MANIFEST = (ROOT / "gates.toml").read_text()
MAKEFILE = (ROOT / "Makefile").read_text()


class ReflectionSourceRolesContract(unittest.TestCase):
    def test_fill_only_and_dual_role_helpers_are_distinct(self):
        self.assertIn("gfx_model_planar_plane_eligible", DRAW)
        self.assertIn("gfx_model_reflection_source", DRAW)
        self.assertIn("model->params.reflectionSource", DRAW)
        self.assertIn("gfx_model_reflection_source(gfx, amodel)", DRAW)
        self.assertNotIn("if (pmodel->params.reflectionSource) continue;", DRAW)
        self.assertIn("--ledrow", GATE)
        self.assertIn("--showcase-y2k", GATE)

    def test_defer_requires_a_forward_planar_receiver(self):
        self.assertIn("if (gfx->state.ENABLE_PLANAR_REFLECTIONS)", DRAW)
        for token in ("exactOwnerMode", "ownerMapReady",
                      "hasPlanarOwner = ssrPlanarDefer",
                      "exactOwnerMode ? ownerMapReady : planarAuxValid"):
            self.assertIn(token, DRAW)
        for token in ("defer_off_default", "defer_off_forced", "GX_T_DEFER",
                      "GX_T_PLANAR_OWNER_GATE", "defer_off="):
            self.assertIn(token, GATE)

    def test_glb_blend_primitives_are_forward_only(self):
        for token in ("primitiveBlend", "receiverOverride",
                      "planarOwnerPass", "gX_RHI_ZERO, gX_RHI_ONE",
                      "HDR alpha carries"):
            self.assertIn(token, MODEL)
        #ai: GX-I284 — mixed GLB BLEND primitives stay out of normal/material
        #    prepasses, not only the forward receiver/owner paths.
        self.assertIn("ssr.normalPass", MODEL)
        self.assertIn("ssr.materialPass", MODEL)
        self.assertIn("REFLECTION_PREPASS_EXCLUDE:", MODEL)
        self.assertIn("GX_T_REFLECTION_PREPASS_TRACE", MODEL)
        for token in ("GLB_BLEND_RE", "tubetech_vt.glb", "blend_prims",
                      "REFLECTION_PREPASS_EXCLUDE:", "pass={pass_name}",
                      "GX_SSR_NORMALS", "GX_T_REFLECTION_F0"):
            self.assertIn(token, GATE)

    def test_tagged_pair_owns_both_forward_receivers(self):
        self.assertIn("pairCurrent", MODEL)
        self.assertIn("gX_RendererGFX_Mirror_Current(gfx)", MODEL)
        self.assertIn("receiverPlanarValid = 1", MODEL)
        self.assertNotIn(
            "&& gX_RendererGFX_Mirror_Active(gfx))\\n                receiverPlanarValid = 1;",
            MODEL)
        self.assertIn("SSR_RECEIVER", PAIR_GATE)
        self.assertIn("GX_T_SSR_RECEIVER_TRACE", PAIR_GATE)

    def test_source_role_reader_rejects_nonfinite_inactive_pixels(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ssr.gxrt"
            clean = np.zeros((4, 4, 4), dtype="<f4")
            header = struct.pack("<8sIII", b"GXRTF32\0", 4, 4, 4)
            path.write_bytes(header + clean.tobytes())
            pixels = check.read_ssr_dump(path)
            self.assertTrue(np.isfinite(pixels).all())
            for value in (np.nan, np.inf, -np.inf):
                dirty = clean.copy()
                dirty[3, 3, 3] = value
                path.write_bytes(header + dirty.tobytes())
                with self.subTest(value=value):
                    with self.assertRaisesRegex(RuntimeError,
                                                "non-finite"):
                        check.read_ssr_dump(path)

    def test_gate_is_registered(self):
        self.assertIn("[gate.reflection-source-roles]", MANIFEST)
        self.assertIn("reflection-source-roles-check", MAKEFILE)
        self.assertIn("REFLECTION_SOURCE_ROLES_CHECK: PASS", GATE)


if __name__ == "__main__":
    unittest.main()
