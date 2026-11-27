#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I176 C05 — display-free mapping oracle for the split-sum BRDF LUT.
#   The screen quad's bottom row has fragTexCoord.y=1 and native V=0; the
#   producer must write roughness 0 there, matching the consumer lookup.
"""Pin the BRDF LUT roughness axis against the native storage convention."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
BRDF = (ROOT / "resources/shader/gfx_ibl_brdf.frag").read_text()
STANDARD = (ROOT / "resources/shader/standard.frag").read_text()


def producer_roughness(native_v):
    # Native V=0 is the bottom row; the quad's bottom vertex has UV y=1.
    frag_y = 1.0 - native_v
    return max(1.0 - frag_y, 0.001)


class IblBrdfRoughnessContract(unittest.TestCase):
    def test_native_v_maps_to_same_roughness(self):
        for native_v in (0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0):
            self.assertAlmostEqual(producer_roughness(native_v), native_v,
                delta=0.0011)

    def test_old_uv_axis_would_invert(self):
        native_v = 0.1
        old = max(1.0 - native_v, 0.001)  # quad UV y for V=0.1
        self.assertGreater(old, 0.8)

    def test_shader_and_consumer_agree(self):
        self.assertIn("1.0 - fragTexCoord.y", BRDF)
        self.assertIn("texture(bdrfMap, vec2(NdotV, rough))", STANDARD)


if __name__ == "__main__":
    unittest.main()
