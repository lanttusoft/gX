#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: IBL convolution faces must use the same cubemap V axis and -Z camera
#   convention as the sky capture. A missing V flip or +Z look direction
#   mirrors each face and produces the visible six-face seams on glossy metal.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SHADERS = (
    ROOT / "resources/shader/gfx_ibl_irradiance.frag",
    ROOT / "resources/shader/gfx_ibl_prefilter.frag",
)


class IblFaceMappingContract(unittest.TestCase):
    def test_convolution_face_mapping_is_consistent(self):
        for path in SHADERS:
            source = path.read_text()
            self.assertIn(
                "vec2 localFace = vec2(fragTexCoord.x, "
                "1.0 - fragTexCoord.y) * 2.0 - 1.0;", source, path.name
            )
            self.assertIn(
                "normalize(vec3(localFace, -1.0))", source, path.name
            )
            self.assertIn("transpose(mat3(captureView))", source, path.name)


if __name__ == "__main__":
    unittest.main()
