#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: exhaustive finite-state model for docs/gfx_state_machines.md.
import unittest
from dataclasses import dataclass, replace
from enum import Enum
from itertools import product
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PIPELINE = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
DRAW = (ROOT / "src/renderer/gfx/draw.c").read_text()
SHADER = (ROOT / "src/wrappers/shader.c").read_text()
COMPILER = (ROOT / "src/common/shader_compiler.c").read_text()
GFX_SHADER = (ROOT / "src/renderer/gfx/shader.c").read_text()
RAYMARCH = (ROOT / "src/renderer/raymarch.c").read_text()
TAA = (ROOT / "src/renderer/gfx/taa.c").read_text()
BLOOM = (ROOT / "src/renderer/gfx/bloom.c").read_text()
SPEC = (ROOT / "docs/gfx_state_machines.md").read_text()


class Color(Enum):
    STALE = 0
    FRESH = 1


class Depth(Enum):
    STALE = 0
    RESOLVED = 1
    CLEARED = 2


@dataclass(frozen=True)
class FrameState:
    color: Color
    depth: Depth


def depth_fresh(state):
    return state.depth in (Depth.RESOLVED, Depth.CLEARED)


def color_consumer(state):
    return state.color is Color.FRESH


def depth_consumer(state):
    return state.color is Color.FRESH and depth_fresh(state)


FRAME_STATES = [FrameState(c, d) for c, d in product(Color, Depth)]
FRAME_TRANSITIONS = {
    "no-msaa": FrameState(Color.FRESH, Depth.RESOLVED),
    "resolved": FrameState(Color.FRESH, Depth.RESOLVED),
    "depth-fail-clear-ok": FrameState(Color.FRESH, Depth.CLEARED),
    "color-fail-clear-ok": FrameState(Color.STALE, Depth.CLEARED),
    "clear-fail": FrameState(Color.FRESH, Depth.STALE),
    "missing-target": FrameState(Color.STALE, Depth.STALE),
}


@dataclass(frozen=True)
class ReloadState:
    admitted: int | None
    candidate: int | None
    phase: str
    borrowed: bool = False
    rejected_key: str | None = None


def begin(state, candidate):
    if state.phase != "idle" or candidate <= 0:
        return state
    return replace(state, candidate=candidate, phase="building")


def reject(state, key):
    if state.phase != "building":
        return state
    return replace(state, candidate=None, phase="rejected", rejected_key=key)


def swap(state):
    if state.phase != "building" or state.candidate is None:
        return state
    return replace(state, admitted=state.candidate, candidate=None,
                   phase="swapped", borrowed=False, rejected_key=None)


def retire(state):
    if state.admitted is None or state.borrowed:
        return state
    return replace(state, admitted=None, phase="idle")


def request(state, key, candidate):
    if state.rejected_key == key:
        return state
    if state.phase == "rejected":
        state = replace(state, phase="idle", rejected_key=None)
    return begin(state, candidate)


def manual_reload(state):
    return replace(state, phase="idle", rejected_key=None)


RELOAD_STATES = [
    ReloadState(admitted, candidate, phase, borrowed, key)
    for admitted, candidate, phase, borrowed, key in product(
        (None, 7), (None, 8), ("idle", "building", "rejected", "swapped"),
        (False, True), (None, "quality"))
]


@dataclass(frozen=True)
class DisplayState:
    source_fresh: bool
    display_fresh: bool
    presented: bool


def accept_display(state):
    if not state.source_fresh:
        return replace(state, display_fresh=False, presented=False)
    return replace(state, display_fresh=True)


def present_ok(state):
    if not state.display_fresh:
        return replace(state, presented=False)
    return replace(state, presented=True)


def present_fail(state):
    return replace(state, display_fresh=False, presented=False)


def new_frame(state):
    return replace(state, display_fresh=False, presented=False)


DISPLAY_STATES = [DisplayState(*values) for values in product((False, True),
                                                              repeat=3)]


class GfxStateMachineModel(unittest.TestCase):
    def test_frame_invariants_exhaustive(self):
        for state in FRAME_STATES:
            if depth_consumer(state):
                self.assertIsNot(state.depth, Depth.STALE, state)
                self.assertIs(state.color, Color.FRESH, state)
            if color_consumer(state):
                self.assertIs(state.color, Color.FRESH, state)
        for name, state in FRAME_TRANSITIONS.items():
            if name in ("clear-fail", "missing-target"):
                self.assertFalse(depth_consumer(state), name)
            if name == "color-fail-clear-ok":
                self.assertFalse(color_consumer(state), name)
                self.assertFalse(depth_consumer(state), name)
            if name in ("resolved", "depth-fail-clear-ok"):
                self.assertTrue(depth_consumer(state), name)

    def test_reload_rejection_preserves_admission_exhaustive(self):
        for state in RELOAD_STATES:
            rejected = reject(state, "quality")
            if state.phase == "building":
                self.assertEqual(rejected.admitted, state.admitted)
                self.assertIsNone(rejected.candidate)
                self.assertEqual(rejected.phase, "rejected")
            else:
                self.assertEqual(rejected, state)
            swapped = swap(state)
            if state.phase == "building" and state.candidate is not None:
                self.assertEqual(swapped.admitted, state.candidate)
                self.assertIsNone(swapped.candidate)
            else:
                self.assertEqual(swapped, state)
            retired = retire(state)
            if state.borrowed:
                self.assertEqual(retired, state)
            elif state.admitted is not None:
                self.assertIsNone(retired.admitted)

    def test_reload_latch_and_manual_retry(self):
        state = ReloadState(None, None, "idle")
        state = request(state, "quality", 8)
        self.assertEqual(state.phase, "building")
        state = reject(state, "quality")
        self.assertEqual(state.rejected_key, "quality")
        self.assertEqual(request(state, "quality", 8), state)
        self.assertEqual(request(state, "graph", 9).phase, "building")
        self.assertIsNone(manual_reload(state).rejected_key)

    def test_display_invariants_exhaustive(self):
        for state in DISPLAY_STATES:
            accepted = accept_display(state)
            if state.source_fresh:
                self.assertTrue(accepted.display_fresh)
            else:
                self.assertFalse(accepted.display_fresh)
            if state.display_fresh:
                self.assertTrue(present_ok(state).presented)
            else:
                self.assertFalse(present_ok(state).presented)
            failed = present_fail(state)
            self.assertFalse(failed.display_fresh)
            self.assertFalse(failed.presented)
            fresh = new_frame(state)
            self.assertFalse(fresh.display_fresh)
            self.assertFalse(fresh.presented)

    def test_depth_consumers_carry_freshness_guard(self):
        names = ("Pass_On_SsrBase", "Pass_On_SsrVis", "Pass_On_DepthVis",
                 "Pass_On_MotionBlur", "Pass_On_Dof", "Pass_On_Taa",
                 "Pass_On_Ssao", "Pass_On_Contact", "Pass_On_Ssgi",
                 "Pass_On_RaymarchDepth")
        for name in names:
            start = PIPELINE.index("static gX_I1 " + name + "(")
            end = PIPELINE.index("\n}", start)
            body = PIPELINE[start:end]
            self.assertTrue(
                "sceneDepthFresh" in body
                or "gfx_common_depth_admitted(&gfx->common)" in body,
                name)

    def test_present_outcome_gates_taa(self):
        for token in ("presentOutcome", "GX_GFX_PRESENT_BEAUTY",
                      "GX_GFX_PRESENT_CLEARED", "GX_GFX_PRESENT_FAILED",
                      "GX_T_PRESENT_CLEAR_FAIL"):
            self.assertIn(token, PIPELINE)
        self.assertIn("presentOutcome = GX_GFX_PRESENT_NONE", PIPELINE)
        for token in ("presentOutcome != GX_GFX_PRESENT_BEAUTY",
                      "TemporalHistory_RejectPass", "present-clear",
                      "present-fail"):
            self.assertIn(token, TAA)
        taa_start = TAA.index("gX_RendererGFX_TAA_Resolve")
        outcome_at = TAA.index("presentOutcome != GX_GFX_PRESENT_BEAUTY",
                               taa_start)
        clear_at = TAA.index("NeedsClear", taa_start)
        self.assertLess(outcome_at, clear_at)
        for token in ("presentOutcome", "GX_GFX_PRESENT_BEAUTY"):
            self.assertIn(token, SPEC)

    def test_present_failure_invalidates_display_fresh(self):
        start = PIPELINE.index("static gX_I0 Pass_Run_Present")
        end = PIPELINE.index("static gX_I0 Pass_Run_Particles", start)
        block = PIPELINE[start:end]
        failed_at = block.index("gfx->common.presentOutcome = GX_GFX_PRESENT_FAILED;")
        fresh_at = block.index("gfx->common.displayFresh = 0;", failed_at)
        self.assertLess(failed_at, fresh_at)
        self.assertIn("PRESENT_STATE: frame=", block)
        self.assertIn("failed clear invalidates displayFresh",
                      (ROOT / "scripts/taa_resolve_acceptance_check.py").read_text())
        self.assertIn("displayFresh = 0", SPEC)

    def test_display_draw_admission(self):
        for token in ("GX_T_DISPLAY_GL_FAIL", "gX_RHI_GetDrawFBOActual",
                      "gX_RHI_DRAW_BUFFER0", "DISPLAY_DRAW:", "targetOk",
                      "selectorOk", "stillBound"):
            self.assertIn(token, BLOOM)
        start = BLOOM.index("gX_RendererGFX_Display_Draw(")
        draw_at = BLOOM.index("gX_Drawing_DrawScreenQuad", start)
        verify_at = BLOOM.index("glError = gX_RHI_GetError()", start)
        self.assertLess(draw_at, verify_at)
        self.assertIn("accepted = accepted && targetOk && selectorOk", BLOOM)
        for token in ("DISPLAY_DRAW:", "displayFresh", "color selector"):
            self.assertIn(token, SPEC)

    def test_producer_and_reload_contracts(self):
        for token in ("sceneDepthFresh = depthResolved || depthCleared",
                      "depthResolved", "depthCleared",
                      "resolved=%d cleared=%d"):
            self.assertIn(token, DRAW)
        resolve = PIPELINE[PIPELINE.index("static gX_I0 Pass_Run_Resolve"):
                           PIPELINE.index("Pass_Run_RaymarchDepth")]
        self.assertIn("sceneDepthFresh = 0", resolve)
        for token in ("SHADER_RELOAD: candidate rejected",
                      "SHADER_INTERFACE: rejected",
                      "SHADER_RELOAD: swapped id="):
            self.assertIn(token, SHADER)
        for token in ("gX_Shader_Compiler_SetValidator",
                      "gX_Shader_ValidateCallback", "validateCallback",
                      "hot-reload interface rejected"):
            self.assertIn(token, COMPILER)
        check_start = COMPILER.index("gX_I1 gX_Shader_Compiler_CheckReload(")
        validate_at = COMPILER.index("e->validateCallback(candidate",
                                     check_start)
        defer_at = COMPILER.index("if (gX_Shader_Compiler_deferSwaps)",
                                  check_start)
        self.assertLess(validate_at, defer_at)
        for token in ("gX_RendererGFX_Shader_ValidateCandidate",
                      "gX_Shader_Compiler_SetValidator",
                      "gX_Shader_Compiler_SetDefines(shader->shader"):
            self.assertIn(token, GFX_SHADER)
        self.assertIn("rm_shader_interface_ok", RAYMARCH)
        self.assertIn("gX_Shader_Compiler_SetValidator", RAYMARCH)
        self.assertIn("GX_T_SHADER_WATCH_VERT", COMPILER)
        self.assertIn("GX_T_SHADER_WATCH_FRAG", COMPILER)
        self.assertIn("GX_T_SHADER_STANDARD_VERT", SHADER)
        self.assertIn("GX_T_SHADER_STANDARD_FRAG", SHADER)
        for token in ("GFX_SHADER: rejected borrowed/zero program",
                      "GFX_SHADER_COLD_INTERFACE: rejected",
                      "gX_RendererGFX_Shader_InterfaceOk(shader, compiled, 0)",
                      "gX_RendererGFX_Shader_Load_Locations"):
            self.assertIn(token, GFX_SHADER)
        load_start = GFX_SHADER.index(
            "static gX_I32 gX_RendererGFX_Shader_LoadInternal(")
        self.assertLess(
            GFX_SHADER.index("GFX_SHADER: rejected borrowed/zero program",
                             load_start),
            GFX_SHADER.index("gX_RendererGFX_Shader_Load_Locations(shader);",
                             load_start))
        self.assertLess(
            GFX_SHADER.index(
                "gX_RendererGFX_Shader_InterfaceOk(shader, compiled, 0)",
                load_start),
            GFX_SHADER.index("gX_RendererGFX_Shader_Load_Locations(shader);",
                             load_start))
        for token in ("rejectedDefine", "gX_Renderer_RaymarchDepth_Set(0)"):
            self.assertIn(token, RAYMARCH)
        for token in ("sceneDepthFresh", "rejectedDefine",
                      "displayFresh", "borrowed default",
                      "gX_Shader_Compiler_SetValidator",
                      "automatic file-watch"):
            self.assertIn(token, SPEC)


if __name__ == "__main__":
    unittest.main()
