#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: P2 — display-free contact freshness parser and source contract.
from pathlib import Path
import unittest

import contact_freshness_check as check


ROOT = Path(__file__).resolve().parents[1]
GOOD = "\n".join((
    "CONTACT_APPLY: frame=2 apply=0 mapFrame=0 loaded=0",
    "CONTACT_FINAL: frame=2 accepted=1 size=320x240 mapFrame=2 tex=69",
    "CONTACT_APPLY: frame=3 apply=1 mapFrame=2 loaded=1",
    "CONTACT_FINAL: frame=3 accepted=1 size=320x240 mapFrame=3 tex=69",
    "CONTACT_FINAL: frame=10 accepted=0 size=320x240 mapFrame=0 tex=69",
    "CONTACT_APPLY: frame=11 apply=0 mapFrame=0 loaded=1",
    "CONTACT_FINAL: frame=11 accepted=1 size=320x240 mapFrame=11 tex=69",
    "CONTACT_APPLY: frame=12 apply=1 mapFrame=11 loaded=1",
    "CONTACT_FINAL: frame=43 accepted=1 size=320x240 mapFrame=43 tex=69",
    "CONTACT_RESIZE: frame=44 size=160x120 mapFrame=0",
    "CONTACT_APPLY: frame=44 apply=0 mapFrame=0 loaded=0",
    "CONTACT_FINAL: frame=44 accepted=1 size=160x120 mapFrame=44 tex=67",
    "CONTACT_APPLY: frame=45 apply=1 mapFrame=44 loaded=1",
    "CONTACT_FINAL: frame=45 accepted=1 size=160x120 mapFrame=45 tex=67",
))


class ContactFreshnessContract(unittest.TestCase):
    def test_parser_and_valid_trace(self):
        traces = check.parse(GOOD)
        self.assertEqual(traces["applies"][3]["apply"], 1)
        self.assertEqual(traces["finals"][10]["accepted"], 0)
        self.assertEqual(traces["resizes"][44]["size"], (160, 120))
        report = check.validate(traces)
        self.assertEqual(report["first_apply"], 3)
        self.assertTrue(report["frames"])

    def test_rejected_map_cannot_keep_a_stamp(self):
        traces = check.parse(GOOD.replace(
            "frame=10 accepted=0 size=320x240 mapFrame=0",
            "frame=10 accepted=0 size=320x240 mapFrame=10"))
        with self.assertRaisesRegex(RuntimeError, "stamped the map"):
            check.validate(traces)

    def test_loaded_rejected_map_cannot_apply(self):
        traces = check.parse(GOOD.replace(
            "frame=11 apply=0 mapFrame=0 loaded=1",
            "frame=11 apply=1 mapFrame=0 loaded=1"))
        with self.assertRaisesRegex(RuntimeError, "loaded rejected map"):
            check.validate(traces)

    def test_resize_must_drop_the_stamp_and_extent(self):
        traces = check.parse(GOOD.replace(
            "CONTACT_RESIZE: frame=44 size=160x120 mapFrame=0",
            "CONTACT_RESIZE: frame=44 size=320x240 mapFrame=43"))
        with self.assertRaisesRegex(RuntimeError, "resize did not invalidate"):
            check.validate(traces)

    def test_source_contract(self):
        contact_h = (ROOT / "src/renderer/gfx/contact.h").read_text()
        contact_c = (ROOT / "src/renderer/gfx/contact.c").read_text()
        shader = (ROOT / "src/renderer/gfx/shader.c").read_text()
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        makefile = (ROOT / "Makefile").read_text()
        for token in ("mapFrame", "mapEpoch",
                      "gX_RendererGFX_Contact_Current",
                      "gX_RendererGFX_Contact_Trace"):
            self.assertIn(token, contact_h)
        for token in ("GX_T_CONTACT_DRAW_REJECT", "CONTACT_FINAL",
                      "contactAccepted", "mapFrame = maindata.frameCount",
                      "mapFrame = 0"):
            self.assertIn(token, contact_c)
        self.assertIn("gX_RendererGFX_Contact_Current(gfx)", shader)
        self.assertIn("gX_RendererGFX_Contact_Trace(gfx, applyOn)", shader)
        for token in ("CONTACT_RESIZE", "contact.mapFrame = 0",
                      "contact.mapEpoch", "contact.map.wrapper.width"):
            self.assertIn(token, update)
        self.assertIn("contact-freshness-check", makefile)
        self.assertIn("contact_freshness_check.py", makefile)


if __name__ == "__main__":
    unittest.main()
