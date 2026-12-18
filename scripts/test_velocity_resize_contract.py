#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: G09 — velocity resize must unload the old tuple, and the repeated-resize
#   gate must prove one live allocation rather than a per-resize leak.

from pathlib import Path
import copy
import unittest

import velocity_resize_check as check


ROOT = Path(__file__).resolve().parents[1]
UPDATE = ROOT / "src/renderer/gfx/update.c"
RT_HELPERS = ROOT / "src/renderer/gfx/rt_helpers.c"
TEXTURE = ROOT / "src/renderer/gfx/texture.c"
TEXTURE_H = ROOT / "src/renderer/gfx/texture.h"
BOILERPLATE = ROOT / "src/renderer/gfx/boilerplate.h"
MAIN_UPDATE = ROOT / "src/main_update.c"
CHECK = ROOT / "scripts/velocity_resize_check.py"
MAKEFILE = ROOT / "Makefile"
GATES = ROOT / "gates.toml"


def lifecycle_state(frame, width, height, fbo, color, depth, gen, retired,
                    previous=None):
    state = {
        "frame": frame, "width": width, "height": height,
        "fbo": fbo, "color": color, "depth": depth,
        "vram": width * height * 12, "total": 100000, "loaded": 1,
        "gen": gen, "retired": retired,
        "retired_gen": previous["gen"] if previous else 0,
        "retired_fbo": previous["fbo"] if previous else 0,
        "retired_color": previous["color"] if previous else 0,
        "retired_depth": previous["depth"] if previous else 0,
        "retired_vram": previous["vram"] if previous else 0,
        "name_reuse": 0,
    }
    if previous:
        state["name_reuse"] = check.expected_reuse_mask(previous, state)
    return state


def synthetic_lifecycle(reuse_names):
    states = []
    current = lifecycle_state(0, 640, 480, 10, 11, 12, 1, 0)
    states.append(current)
    step = 0
    for frame in range(1, 5):
        if frame not in (2, 4):
            unchanged = copy.deepcopy(current)
            unchanged["frame"] = frame
            states.append(unchanged)
            current = unchanged
            continue
        width = 641 if step == 0 else 643
        height = 479 if step == 0 else 481
        delta = 0 if reuse_names else 100
        current = lifecycle_state(
            frame, width, height, current["fbo"] + delta,
            current["color"] + delta, current["depth"] + delta,
            current["gen"] + 1, current["retired"] + 1, current)
        states.append(current)
        step += 1
    return states, [(641, 479, 2, 0), (643, 481, 4, 1)]


class VelocityResizeContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.update = UPDATE.read_text()
        cls.rt_helpers = RT_HELPERS.read_text()
        cls.texture = TEXTURE.read_text()
        cls.texture_h = TEXTURE_H.read_text()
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
                      "gX_RendererGFX_RT_VramBytes", "loadGeneration",
                      "retireCount", "retiredGeneration", "retiredVramBytes",
                      "nameReuseMask", "retired_fbo=", "retired_gen=",
                      "name_reuse="):
            self.assertIn(token, self.update)
        for token in ("gX_U64 loadGeneration;", "gX_U64 retireCount;",
                      "gX_U32 retiredFbo;", "gX_U32 retiredColor;",
                      "gX_U32 retiredDepth;", "gX_U32 nameReuseMask;"):
            self.assertIn(token, self.texture_h)
        for token in ("map->loadGeneration++;", "map->retireCount++;",
                      "map->retiredFbo = oldFbo;", "map->nameReuseMask |= 1u",
                      "map->nameReuseMask |= 2u", "map->nameReuseMask |= 4u"):
            self.assertIn(token, self.texture)
        for token in ("len(stress) == 20", "velocity vram mismatch",
                      "spread <= 1_000_000", "one live velocity tuple",
                      "check_lifecycle", "retired=", "name_reuse_steps="):
            self.assertIn(token, self.check)
        self.assertIn("velocity-resize-check", self.makefile)
        self.assertIn('script = "velocity_resize_check.py"', self.gates)

    def test_valid_lifecycle_accounts_new_and_reused_names(self):
        states, stress = synthetic_lifecycle(False)
        result = check.check_lifecycle(states, stress)
        self.assertEqual(result,
                         {"retired": 2, "loads": 2, "reuse_steps": 0,
                          "reuse_components": 0})
        states, stress = synthetic_lifecycle(True)
        result = check.check_lifecycle(states, stress)
        self.assertEqual(result,
                         {"retired": 2, "loads": 2, "reuse_steps": 2,
                          "reuse_components": 6})
        self.assertEqual(states[2]["name_reuse"], 7)
        self.assertEqual(states[4]["name_reuse"], 7)

    def test_lifecycle_rejects_missing_or_misattributed_retirement(self):
        states, stress = synthetic_lifecycle(True)
        missing_retire = copy.deepcopy(states)
        missing_retire[2]["retired"] -= 1
        with self.assertRaisesRegex(RuntimeError, "retire exactly one"):
            check.check_lifecycle(missing_retire, stress)

        wrong_tuple = copy.deepcopy(states)
        wrong_tuple[2]["retired_fbo"] += 1
        with self.assertRaisesRegex(RuntimeError, "wrong handle tuple"):
            check.check_lifecycle(wrong_tuple, stress)

        wrong_mask = copy.deepcopy(states)
        wrong_mask[2]["name_reuse"] = 0
        with self.assertRaisesRegex(RuntimeError, "name-reuse accounting"):
            check.check_lifecycle(wrong_mask, stress)

        extra_load = copy.deepcopy(states)
        extra = copy.deepcopy(extra_load[-1])
        extra["frame"] = 5
        extra["gen"] += 1
        extra_load.append(extra)
        with self.assertRaisesRegex(RuntimeError, "unexpected velocity"):
            check.check_lifecycle(extra_load, stress)

        missing_previous = copy.deepcopy(states)
        del missing_previous[1]
        with self.assertRaisesRegex(RuntimeError, "pre-resize state"):
            check.check_lifecycle(missing_previous, stress)


if __name__ == "__main__":
    unittest.main()
