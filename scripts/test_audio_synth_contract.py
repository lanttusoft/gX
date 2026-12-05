#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I188 — pin the live synth scope overwrite ring and TPT/ZDF filter.
#    The external BoundedQueue and Audio.SynthFilter models are stale; this
#    contract records the shipped behavior without editing the proof repo.
from math import pi, tan
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCOPE_SIZE = 2048


def clamp(value, low, high):
    return low if value < low else high if value > high else value


class OverwriteRing:
    """The live scope: write at the head, keep the latest capacity values."""

    def __init__(self, capacity):
        self.capacity = capacity
        self.buffer = [None] * capacity
        self.write = 0
        self.count = 0

    def push(self, value):
        self.buffer[self.write] = value
        self.write = (self.write + 1) % self.capacity
        if self.count < self.capacity:
            self.count += 1

    def values(self):
        return [self.buffer[(self.write + self.capacity - self.count + i)
                            % self.capacity]
                for i in range(self.count)]


class DropNewQueue:
    """The external BoundedQueue model: a full queue ignores new entries."""

    def __init__(self, capacity):
        self.capacity = capacity
        self.items = []

    def push(self, value):
        if len(self.items) < self.capacity:
            self.items.append(value)

    def values(self):
        return list(self.items)


def tpt_coefficients(cutoff, resonance):
    cutoff = clamp(cutoff, 0.001, 0.99)
    resonance = clamp(resonance, 0.0, 1.0)
    g = tan(pi * 0.5 * cutoff)
    k = max(1.0 - resonance, 0.02)
    a1 = 1.0 / (1.0 + g * (g + k))
    return {
        "cutoff": cutoff,
        "resonance": resonance,
        "g": g,
        "k": k,
        "a1": a1,
        "a2": g * a1,
        "a3": g * g * a1,
    }


class AudioSynthContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.synth = (ROOT / "src/audio/synth.c").read_text()
        cls.header = (ROOT / "src/audio/synth.h").read_text()
        cls.lab = (ROOT / "src/tools/synth/synth_lab.cpp").read_text()
        cls.readers = "\n".join((ROOT / path).read_text() for path in (
            "src/renderer/oscillo.c", "src/renderer/spectrum.c",
            "src/renderer/lissajous.c", "src/scene/synthvis.c",
            "src/scripting/tour/tour_synth.cpp"))
        cls.filter = (ROOT / "src/audio/filter.c").read_text()
        cls.filter_tests = (ROOT / "src/audio/filter_tests.c").read_text()
        cls.audit = (
            ROOT / "docs/c_lean_correspondence_audit_2026-12.md").read_text()

    def test_scope_is_an_overwrite_ring(self):
        for source, token in (
                (self.synth,
                 "g_synthScope[g_synthScopeWrite] = mixL * master + mixR * master;"),
                (self.synth,
                 "g_synthScopeWrite = (g_synthScopeWrite + 1) % GX_SYNTH_SCOPE_SIZE;"),
                (self.synth,
                 "if (g_synthScopeCount < GX_SYNTH_SCOPE_SIZE) g_synthScopeCount++;"),
                (self.lab,
                 "gX_U32 index = (scope.write + GX_SYNTH_SCOPE_SIZE")):
            self.assertIn(token, source)

    def test_scope_is_published_by_snapshot_not_raw_globals(self):
        for token in (
                "typedef struct gX_Synth_ScopeSnapshot",
                "gX_Synth_Scope_Snapshot(gX_Synth_ScopeSnapshot *out)",
                "gX_Synth_Scope_Count(gX_I0)"):
            self.assertIn(token, self.header)
        self.assertNotIn("extern gX_F32  g_synthScope", self.header)
        for token in (
                "gX_Synth_Scope_Snapshot(&scope)",
                "gX_Synth_Scope_Count()"):
            self.assertIn(token, self.lab + self.readers)
        self.assertNotIn("g_synthScope", self.lab + self.readers)

    def test_overwrite_and_drop_new_are_distinct(self):
        ring = OverwriteRing(4)
        queue = DropNewQueue(4)
        for value in range(6):
            ring.push(value)
            queue.push(value)
        self.assertEqual(ring.values(), [2, 3, 4, 5])
        self.assertEqual(queue.values(), [0, 1, 2, 3])
        self.assertEqual(ring.count, 4)
        self.assertEqual(ring.write, 2)
        full = OverwriteRing(4)
        for value in range(2048):
            full.push(value)
        self.assertEqual(full.count, 4)
        self.assertEqual(full.values()[-1], 2047)

    def test_scope_is_capped_to_the_display_window(self):
        self.assertIn("if (count > 512) count = 512;", self.lab)
        match = re.search(r"#define GX_SYNTH_SCOPE_SIZE (\d+)", self.header)
        self.assertIsNotNone(match)
        self.assertEqual(int(match.group(1)), SCOPE_SIZE)

    def test_live_filter_is_tpt_not_chamberlin(self):
        for token in (
                "cutoff = gX_Audio_Filter_Clamp(cutoff, 0.001f, 0.99f);",
                "gX_F32 g = tanf(gX_PI * 0.5f * filter->cutoff);",
                "gX_F32 k = 1.0f - filter->resonance;",
                "if (k < 0.02f) k = 0.02f;",
                "gX_F32 a1 = 1.0f / (1.0f + g * (g + k));"):
            self.assertIn(token, self.filter)
        coefficients = tpt_coefficients(0.5, 0.5)
        self.assertTrue(0.0 < coefficients["a1"] < 1.0)
        self.assertEqual(coefficients["k"], 0.5)
        self.assertEqual(tpt_coefficients(0.5, 1.0)["k"], 0.02)
        self.assertEqual(tpt_coefficients(2.0, -1.0)["cutoff"], 0.99)
        self.assertEqual(tpt_coefficients(-1.0, 2.0)["cutoff"], 0.001)

    def test_live_filter_suite_exercises_the_full_range(self):
        for token in ("filt_test_full_range_lp", "filt_test_highpass",
                      "filt_test_bandpass", "filt_test_resonance_peak",
                      "filt_test_extremes_bounded",
                      "filt_test_setters_and_determinism"):
            self.assertIn(token, self.filter_tests)

    def test_external_model_gap_is_recorded(self):
        self.assertIn("Audio ring and filter drift", self.audit)
        self.assertIn("live TPT", self.audit)


if __name__ == "__main__":
    unittest.main()
