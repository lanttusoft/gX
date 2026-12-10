#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for GX-I162 reflection source trace/debug wiring.
import unittest

import reflection_source_debug_check as check


ROOT = check.ROOT


class ReflectionSourceDebugTests(unittest.TestCase):
    def test_source_enum_and_names(self):
        header = (ROOT / "src/renderer/gfx/reflection.h").read_text()
        for token in ("gX_REFLECTION_SOURCE_PLANAR",
                      "gX_REFLECTION_SOURCE_SSR",
                      "gX_REFLECTION_SOURCE_PROBE_A",
                      "gX_REFLECTION_SOURCE_PROBE_B",
                      "gX_REFLECTION_SOURCE_DYNAMIC",
                      "gX_REFLECTION_SOURCE_SKY_LUT",
                      "gX_REFLECTION_SOURCE_REJECTED"):
            self.assertIn(token, header)
        self.assertIn("gX_RendererGFX_ReflectionSource_Name", header)

    def test_forward_source_selection_and_trace(self):
        model = (ROOT / "src/renderer/gfx/model.c").read_text()
        self.assertIn("reflectionSource = gX_REFLECTION_SOURCE_PLANAR;", model)
        self.assertIn("gX_REFLECTION_SOURCE_PROBE_B", model)
        self.assertIn("gX_REFLECTION_SOURCE_DYNAMIC", model)
        self.assertIn("gX_REFLECTION_SOURCE_SKY_LUT", model)
        self.assertIn('getenv("GX_T_REFLECTION_TRACE")', model)
        self.assertIn("REFLECTION_SOURCE: frame=", model)
        shader = (ROOT / "resources/shader/standard.frag").read_text()
        self.assertIn("uniform int reflectionSource = 0;", shader)
        self.assertIn("uniform int reflectionDebug = 0;", shader)
        self.assertIn("gX_ReflectionSourceColor", shader)
        self.assertIn("if (reflectionDebug == 1)", shader)
        self.assertIn("uniform int reflectionSource", shader)

    def test_ssr_source_palette(self):
        ssr = (ROOT / "resources/shader/gfx_ssr.frag").read_text()
        self.assertIn("if (debugMode == 19)", ssr)
        self.assertIn("? vec4(1.00, 0.05, 0.05, 1.0)", ssr)
        self.assertIn("firstMr.hitType == 1 ? vec4(0.10, 0.90, 0.25, 1.0)",
                      ssr)
        self.assertIn("firstMr.hitType == 3 ? vec4(0.10, 0.80, 1.00, 1.0)",
                      ssr)
        standard = (ROOT / "resources/shader/standard.frag").read_text()
        self.assertIn("if (source == 8) return vec3(1.00, 0.05, 0.05);",
                      standard)
        self.assertIn("paletteConfidence > 0.01", ssr)

    def test_gate_trace_parser(self):
        log = ("REFLECTION_SOURCE: frame=60 model=x source=probeA blend=0.500\n"
               "REFLECTION_SOURCE: frame=60 model=y source=none blend=0.000")
        self.assertEqual(check.source_set(log), {"probeA", "none"})


if __name__ == "__main__":
    unittest.main()
