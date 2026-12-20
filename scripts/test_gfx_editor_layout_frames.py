#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I258 — controls for per-hook GFX editor layout frame budgets.
from unittest import mock
import unittest

import gfx_editor_layout_check as check


LAYOUT_LOG = (
    "GFX_LAYOUT: window=1024x768 scene=1 inspector=1 stage=300 viewport=1 "
    "pick=1 buttons=1 preset=1 presetW=10/20 labs=1 rows=1 footer=1 10x10\n")
GRID_LOG = (
    "GFX_ASSET_BROWSER: open\n"
    "GFX_ASSET_GRID path=item avail=10 item=5 line=10 height=10\n")
PICKER_LOG = (
    "EDITOR_COMMAND: register gfx.preset.load\n"
    "EDITOR_COMMAND: register gfx.preset.reload\n"
    "EDITOR_COMMAND: register gfx.preset.save\n"
    "EDITOR_PICKER: geometry id=preset window=0,0,100,100 items=1\n"
    "EDITOR_PICKER: item id=a path=x avail=10 item=5\n")
DOCUMENT_LOG = (
    "EDITOR_DOCUMENT: dirty id=gfx.preset\n"
    "EDITOR_DOCUMENT: clean id=gfx.preset\n"
    "GFX_PRESET: close guard=clean\n")
CLOSE_LOG = (
    "GFX_PRESET: close blocked dirty\n"
    "GFX_PRESET: close guard=dirty\n"
    "GFX_PRESET: close prompt\n"
    "EDITOR_MODAL: open id=gfx.close\n"
    "EDITOR_INPUT: owner=modal reason=gfx.close\n")
MUTATION_LOG = (
    "GFX_CAMERA_TEST: added count=1\n"
    "GFX_PRESET: close blocked dirty\n"
    "EDITOR_CLOSE_GUARD: veto id=gfx.preset\n"
    "GFX_PRESET: close prompt\n")
SWITCH_CLEAN_LOG = "EDITOR_HOST: workspace=Sky\n"
SWITCH_DIRTY_LOG = (
    "GFX_PRESET: close blocked dirty\n"
    "EDITOR_HOST: workspace blocked=dirty\n"
    "GFX_PRESET: close prompt\n"
    "EDITOR_MODAL: open id=gfx.close\n"
    "EDITOR_INPUT: owner=modal reason=gfx.close\n"
    "EDITOR_CLOSE_GUARD: veto id=gfx.preset\n")


def fake(stdout):
    return mock.Mock(returncode=0, stdout=stdout)


class GfxEditorLayoutFrameTests(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(check.LAYOUT_FRAMES, 65)
        self.assertEqual(check.DOCUMENT_FRAMES, 40)
        self.assertEqual(check.CLOSE_FRAMES, 40)
        self.assertEqual(check.MUTATION_FRAMES, 65)
        self.assertEqual(check.SWITCH_FRAMES, 40)

    def test_layout_window_frame_budget(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(LAYOUT_LOG)) as scene:
            check.run("1024-100", 1024, 768, "1.00", "advanced")
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "65")
        self.assertEqual(kwargs["label"], "layout:1024-100")

    def test_explicit_layout_frames_override(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(LAYOUT_LOG)) as scene:
            check.run("1024-100", 1024, 768, "1.00", "advanced", frames=40)
        _, kwargs = scene.call_args
        self.assertEqual(kwargs["env"]["GX_FRAMES"], "40")

    def test_grid_and_picker_budgets(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(GRID_LOG)) as scene:
            check.check_asset_grid("grid", 1024, 768, "1.00")
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "65")
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(PICKER_LOG)) as scene:
            check.check_preset_picker("picker", 1024, 768, "1.00")
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "65")

    def test_document_and_close_budgets(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(DOCUMENT_LOG)) as scene:
            check.check_preset_document("document")
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "40")
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(CLOSE_LOG)) as scene:
            check.check_preset_close("close")
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "40")

    def test_mutation_budget(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(MUTATION_LOG)) as scene:
            check.check_preset_mutation(
                "mutation", {"GX_GFX_CAMERA_TEST": "1"},
                "GFX_CAMERA_TEST: added count=")
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "65")

    def test_switch_budgets(self):
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(SWITCH_CLEAN_LOG)) as scene:
            check.check_preset_switch("switch-clean", False)
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "40")
        with mock.patch.object(
                check.gate_profile, "run",
                return_value=fake(SWITCH_DIRTY_LOG)) as scene:
            check.check_preset_switch("switch-dirty", True)
        self.assertEqual(scene.call_args.kwargs["env"]["GX_FRAMES"], "40")


if __name__ == "__main__":
    unittest.main()
