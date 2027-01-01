#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I168 phase 1 — source contract for the opt-in visible-planar-owner
#   gate: flat admission, pass placement before opaque, forward/SSR reader
#   wiring and the runtime gate target.

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
LOAD = ROOT / "src/renderer/gfx/load.c"
DRAW = ROOT / "src/renderer/gfx/draw.c"
MODEL = ROOT / "src/renderer/gfx/model.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
REFLECTION_H = ROOT / "src/renderer/gfx/reflection.h"
STANDARD = ROOT / "resources/shader/standard.frag"
SSR = ROOT / "resources/shader/gfx_ssr.frag"
MAKEFILE = ROOT / "Makefile"
GATE = ROOT / "scripts/planar_owner_gate_check.py"


class PlanarOwnerGateContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.load = LOAD.read_text()
        cls.draw = DRAW.read_text()
        cls.model = MODEL.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.reflection_h = REFLECTION_H.read_text()
        cls.standard = STANDARD.read_text()
        cls.ssr = SSR.read_text()
        cls.makefile = MAKEFILE.read_text()
        cls.gate = GATE.read_text()

    def test_gate_enables_owner_and_flat_admission(self):
        self.assertIn("GX_T_PLANAR_OWNER_GATE", self.load)
        self.assertIn("planarOwnerGate", self.load)
        self.assertIn("gX_RendererGFX_Planar_ModelAdmitted",
                      self.reflection_h)
        self.assertIn("gX_RendererGFX_Planar_ModelAdmitted", self.draw)
        self.assertIn("minExtent / maxExtent", self.draw)
        # Flat meshes have a zero-thickness AABB and must stay valid.
        self.assertIn("bmax[0] >= bmin[0]", self.model)

    def test_receiver_and_capture_use_admission(self):
        self.assertIn("planarAdmitted", self.model)
        self.assertIn("gfx_model_planar_source", self.draw)
        self.assertIn("gfx_model_planar_source(gfx, cmodel)", self.draw)
        self.assertIn("gfx->reflection.planarCount > 0", self.draw)
        self.assertIn("gfx->reflection.planarOwnerGate", self.draw)
        self.assertIn("gfx->reflection.planarSsrFallback > 0", self.draw)
        self.assertIn("planarOwnerGate", self.model)
        self.assertIn("gX_GFX_TEXUNIT_PLANAR_OWNER_MAIN", self.model)
        self.assertIn("gX_GFX_TEXUNIT_PLANAR_OWNER_SSR", self.draw)

    def test_owner_mask_precedes_opaque(self):
        enum = self.pipeline[self.pipeline.index("typedef enum gX_GFX_PassId"):
                             self.pipeline.index("} gX_GFX_PassId")]
        self.assertLess(enum.index("PASS_SCENE_SETUP"),
                        enum.index("PASS_PLANAR_OWNER"))
        self.assertLess(enum.index("PASS_PLANAR_OWNER"),
                        enum.index("PASS_CLUSTERS"))
        self.assertLess(enum.index("PASS_PLANAR_OWNER"),
                        enum.index("PASS_OPAQUE"))
        table = self.pipeline[self.pipeline.index("s_gfxPasses"):
                              self.pipeline.index("static gX_I0 Pass_RunRange")]
        self.assertLess(table.index('"planar_owner"'),
                        table.index('"opaque"'))

    def test_shader_gate_reads_id_position_and_normal(self):
        self.assertIn("uniform sampler2D planarOwnerMap", self.standard)
        self.assertIn("uniform int planarOwnerGate", self.standard)
        self.assertIn("ownerMask", self.standard)
        self.assertIn("owner.g * owner.b", self.standard)
        self.assertIn("step(0.5,", self.standard)
        self.assertNotIn("step(1.5,", self.standard)
        #ai: GX-I202 — owner ids are labels; linear filtering could blend an
        #    adjacent id into the compare.
        self.assertIn("texelFetch(planarOwnerMap", self.standard)
        self.assertNotIn("texture(planarOwnerMap", self.standard)
        self.assertIn("gX_PlanarOwnerSample", self.ssr)
        self.assertIn("texelFetch(planarOwnerMap", self.ssr)
        self.assertNotIn("textureLod(planarOwnerMap", self.ssr)
        self.assertIn("GX_T_PLANAR_OWNER_ID_OFFSET", self.model)
        self.assertIn("GX_T_PLANAR_OWNER_ID_OFFSET", self.gate)
        self.assertIn("flat_offset", self.gate)
        self.assertIn("owner_offset=", self.gate)
        self.assertIn("normalFit", self.standard)
        self.assertIn("uniform sampler2D planarOwnerMap", self.ssr)
        self.assertIn("gX_PlanarOwnerAt", self.ssr)
        self.assertIn("planarAuxOwned", self.ssr)
        self.assertIn("gOnPlane = gOnPlane", self.ssr)
        self.assertIn("originOnPlane = originOnPlane", self.ssr)
        self.assertIn("gX_PlanarOwnerCaptured", self.ssr)
        self.assertIn("planarCaptureMask & (1 << bit)", self.ssr)
        self.assertIn("GX_SSR_ALPHA_PLANAR", self.standard)

    def test_runtime_gate_target(self):
        self.assertIn("planar-owner-gate-check", self.makefile)
        self.assertIn("planar_owner_gate_check.py", self.makefile)
        self.assertIn("GX_T_PLANAR_OWNER_GATE", self.gate)
        self.assertIn("nonPlanarReflection", self.gate)
        self.assertIn("GX_T_MODEL_ZERO_VAO_OWNER_FRAME", self.gate)
        self.assertIn("flat_owner_failed", self.gate)
        self.assertIn("accepted=0", self.gate)
        self.assertIn("ownerAccepted", self.draw)
        self.assertIn("planarOwnerFrame = ownerAccepted", self.draw)
        self.assertIn("PLANAR_OWNER: frame=%llu size=%ux%u accepted=%d",
                      self.draw)

    def test_curved_weight_witness_is_diagnostic(self):
        #ai: GX-I173 — the weight hook records native planar confidence but
        #    does not change the default path or certify arbitration.
        self.assertIn("uniform int planarWeightDebug", self.standard)
        self.assertIn("planarDebugR", self.standard)
        self.assertIn("planarWeightDebugLoc", self.model)
        self.assertIn("GX_T_PLANAR_WEIGHT_DEBUG", self.model)
        self.assertIn("GX_T_PLANAR_WEIGHT_DEBUG", self.gate)
        self.assertIn("GX_T_CURVED_NORMAL_WEIGHT", self.gate)
        self.assertIn("curvedNormalWeight", self.standard)
        self.assertIn("curvedNormalWeightLoc", self.model)
        self.assertIn("weight=", self.gate)
        self.assertIn("default_weight=", self.gate)
        self.assertIn("hit_count", self.gate)
        self.assertIn("GX_T_CURVED_DIR_DEBUG", self.gate)
        self.assertIn("seam_metric", self.gate)
        self.assertIn("seam=", self.gate)
        self.assertIn("planarOwnerCurved", self.standard)
        self.assertIn("planarOwnerCurvedLoc", self.model)
        self.assertIn("PLANAR_OWNER_CURVED", self.draw)
        self.assertIn("owner_curved=", self.gate)
        self.assertIn("curvedOwnerFallback", self.ssr)
        self.assertIn("GX_T_CURVED_OWNER_FALLBACK", self.gate)
        self.assertIn("owner_fallback=", self.gate)


if __name__ == "__main__":
    unittest.main()
