#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: editor-input gate — ImGui owns the pointer/keys over its windows, while
#   canvas wheel zoom and middle-drag pan only run inside the free viewport.
#ai: GX-I255 — derive per-script frame budgets from deterministic input times.
#ai: GX-I349 — run independent editor-input engine scenarios through a bounded
#   worker pool while evaluating and printing them in the original order.
import contextlib
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit


FRAME_DT = 0.0166666667
DEFAULT_FRAMES = 200
MIN_FRAMES = 40
SETTLE_SECONDS = 1.0
#ai: GX-I257 — state-only palette open has no scripted input; hook fires at frame 2.
PALETTE_FRAMES = 60
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_PHYSICS_", "GX_SKY_", "GX_SYNTH_", "GX_TEXTWRITER_",
    "GX_THEME_", "GX_WAVETABLE_",
)


def strip_scenario_hooks(environment):
    for key in list(environment):
        if key.startswith(SCENARIO_HOOK_PREFIXES):
            environment.pop(key, None)


@contextlib.contextmanager
def private_settings():
    scratch = audit.SCRATCH
    scratch.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="gx_settings_", dir=scratch))
    try:
        yield directory / "settings.json"
    finally:
        shutil.rmtree(directory, ignore_errors=True)


class ScenarioPool:
    def __init__(self, jobs=PARALLEL_JOBS):
        self.jobs = max(1, int(jobs))
        self._executor = ThreadPoolExecutor(max_workers=self.jobs)
        self._futures = {}

    def _submit(self, key, function, *args, **kwargs):
        if key in self._futures:
            raise ValueError(f"duplicate scenario key: {key}")
        self._futures[key] = self._executor.submit(
            function, *args, **kwargs)

    def run(self, key, *args, **kwargs):
        self._submit(key, run, *args, **kwargs)

    def markup(self, key, *args, **kwargs):
        self._submit(key, run_markup, *args, **kwargs)

    def result(self, key):
        if key not in self._futures:
            raise KeyError(f"unknown scenario key: {key}")
        return self._futures[key].result()

    def close(self, cancel=False):
        if self._executor is None:
            return
        self._executor.shutdown(wait=True, cancel_futures=cancel)
        self._executor = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


def script_last_seconds(script):
    if not script:
        return 0.0
    latest = 0.0
    for part in script.split(";"):
        fields = part.strip().split()
        if not fields:
            continue
        try:
            timestamp = float(fields[0])
        except ValueError:
            continue
        if timestamp > latest:
            latest = timestamp
    return latest


def frames_for_script(script):
    if not script:
        return DEFAULT_FRAMES
    seconds = script_last_seconds(script) + SETTLE_SECONDS
    frames = int(round(seconds / FRAME_DT))
    return max(MIN_FRAMES, min(DEFAULT_FRAMES, frames))


def run(environment, frames=None, shot_frame=180, screenshot=None,
        scene="--title"):
    if frames is None:
        frames = frames_for_script(environment.get("GX_AI_INPUT"))
    base = {
        "GX_SKIP_TESTS": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_AUDIT_WINDOW": "hidden",
        "GX_TOOLS_LAYOUT_TRACE": "1",
        "GX_UI_SCALE": "1.00",
    }
    base.update(environment)
    with private_settings() as settings_path:
        scene_environment = audit.scene_env({}, clean=True)
        strip_scenario_hooks(scene_environment)
        scene_environment.update({
            key: str(value) for key, value in base.items()
            if value is not None})
        scene_environment["GX_SETTINGS_PATH"] = str(settings_path)
        result = audit.run_scene(
            scene, scene_environment, width=1024, height=768, fps=None,
            frames=frames, shot_frame=shot_frame,
            screenshot_dir=screenshot, timeout=180, clean=True)
    return audit.strip_ansi(result.stdout or "")


def run_markup(markup, actions, extra=None, frames=240, screenshot=None,
               shot_frame=None):
    command = [str(audit.BIN), "--tools", str(markup),
               "--screenWidth", "1024", "--screenHeight", "768"]
    if screenshot is not None:
        Path(screenshot).mkdir(parents=True, exist_ok=True)
        command.append("--ai-screenshot-final")
    with private_settings() as settings_path:
        environment = audit.scene_env({
            "GX_NO_SETTINGS_SAVE": "1",
            "GX_SKIP_TESTS": "1",
            "GX_AUDIT_WINDOW": "hidden",
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": str(frames),
            "GX_UI_SCALE": "1.00",
            "GX_TOOLS_SELECT": "1",
            "GX_TOOLS_CANVAS_UNLOCK": "1",
            "GX_TOUR": "0",
            "GX_DOCK_DISABLE": "1",
            "GX_AI_INPUT": actions,
        }, clean=True)
        strip_scenario_hooks(environment)
        environment["GX_SETTINGS_PATH"] = str(settings_path)
        if extra:
            environment.update({
                key: str(value) for key, value in extra.items()})
        if screenshot is not None:
            environment["GX_SCREENSHOT_DIR"] = str(screenshot)
            if shot_frame is not None:
                environment["GX_SHOT_FRAME"] = str(shot_frame)
        result = subprocess.run(
            command,
            cwd=str(audit.ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
    if result.returncode != 0:
        raise RuntimeError(
            f"markup probe exited {result.returncode}: "
            f"{(result.stdout or '')[-500:]}")
    return audit.strip_ansi(result.stdout or "")


def after(log, marker):
    return log.split(marker, 1)[1] if marker in log else ""


def editor_env(script):
    return {
        "GX_TOOLS_OPEN": "editor",
        "GX_TOUR": "0",
        "GX_DOCK_DISABLE": "1",
        "GX_AI_INPUT": script,
    }


def editor(script):
    return run(editor_env(script))


def main():
    if not audit.BIN.is_file():
        print(f"EDITOR_INPUT_CHECK: FAIL — missing binary: {audit.BIN}",
              file=sys.stderr)
        return 1
    failures = []
    try:
        with contextlib.ExitStack() as stack:
            root = Path(stack.enter_context(
                tempfile.TemporaryDirectory(prefix="editor_input_",
                                            dir="/tmp/opencode")))
            tools_demo = audit.ROOT / "resources/tools/tools_demo.json"
            sky_dir = root / "sky-save"
            wt_dir = root / "wt-save"
            synth_dir = root / "synth-save"
            theme_dir = root / "theme-open"
            for directory in (sky_dir, wt_dir, synth_dir, theme_dir):
                directory.mkdir(parents=True, exist_ok=True)
            sky_savepath = sky_dir / "preset.json"
            sky_failpath = sky_dir / "missing" / "preset.json"
            wt_savepath = wt_dir / "slot0.f32"
            wt_failpath = wt_dir / "missing" / "slot0.f32"
            wt_siblingpath = wt_dir / "slot0-sibling.f32"
            synth_savepath = synth_dir / "patch.json"
            synth_failpath = synth_dir / "missing" / "patch.json"

            def fresh_markup(name):
                destination = root / f"{name}.json"
                shutil.copyfile(tools_demo, destination)
                return destination

            # Read-only reload/solo/scene probes share one fixture path; none
            # saves, and matching the serial path keeps displayed UI pixels equal.
            reload_pan_markup = fresh_markup("reload-pan")
            reload_solo_markup = fresh_markup("reload-solo")
            scene_response_markup = fresh_markup("scene-response")
            m8_report_markup = fresh_markup("m8-report")
            m8_redo_markup = fresh_markup("m8-redo")
            m8_palette_reference = fresh_markup("m8-palette-ref")
            m8_palette_markup = fresh_markup("m8-palette")
            m8_report_original = json.loads(
                m8_report_markup.read_text(encoding="utf-8"))
            m8_report_orig_gx = next(
                item["gx"] for item in m8_report_original["elements"]
                if item.get("name") == "hello")
            m8_redo_original = json.loads(
                m8_redo_markup.read_text(encoding="utf-8"))
            m8_redo_orig_gx = next(
                item["gx"] for item in m8_redo_original["elements"]
                if item.get("name") == "hello")
            m8_palette_original = json.loads(
                m8_palette_markup.read_text(encoding="utf-8"))
            m8_palette_orig_gx = next(
                item["gx"] for item in m8_palette_original["elements"]
                if item.get("name") == "hello")
            source_theme = audit.ROOT / "resources/style/theme_blueprint.json"
            source_bytes = source_theme.read_bytes()
            theme_b = theme_dir / "theme_b.json"
            theme_b.write_bytes(source_bytes)
            default_theme = audit.ROOT / "resources/style/theme.json"
            default_before = hashlib.sha256(
                default_theme.read_bytes()).hexdigest()
            scene_common = {
                "GX_GUI_TRACE": "1",
                "GX_SHOT_READY_FRAMES": "160",
                "GX_TOOLS_TEST_SCENE_RESPONSE_FRAME": "50",
            }
            scenarios = stack.enter_context(ScenarioPool())
            scenarios.run("wheel_panel", editor_env("0.3 move 850 400 100; 0.5 wheel 1.0"))
            scenarios.run("wheel_canvas", editor_env("0.3 move 500 400 100; 0.5 wheel 1.0"))
            scenarios.run("pan_panel", editor_env("0.3 move 850 400 100; "
                           "0.5 drag 850 400 910 440 300 MMB"))
            scenarios.run("pan_canvas", editor_env("0.3 move 500 400 100; "
                            "0.5 drag 500 400 560 440 300 MMB"))
            scenarios.markup("reload_pan",
                reload_pan_markup,
                "0.6 drag 470 380 560 440 1200 MMB; "
                "2.4 drag 480 380 530 410 300 MMB",
                {"GX_TOOLS_LAYOUT_TRACE": "1",
                 "GX_TOOLS_TEST_REPLACE_FRAME": "75"},
                frames=225)
            scenarios.markup("reload_solo_pre_clean",
                reload_solo_markup, "",
                {}, frames=30, screenshot=root / "reload-solo-pre-clean",
                shot_frame=20)
            scenarios.markup("reload_solo_pre_solo",
                reload_solo_markup, "",
                {"GX_TOOLS_SOLO": "1"}, frames=30,
                screenshot=root / "reload-solo-pre-solo", shot_frame=20)
            scenarios.markup("reload_solo_clean_hidden",
                reload_solo_markup, "",
                {"GX_TOOLS_TEST_REPLACE_FRAME": "50",
                 "GX_TOOLS_TEST_REPLACE_HIDE": "0"},
                frames=120, screenshot=root / "reload-solo-clean-hidden",
                shot_frame=100)
            scenarios.markup("reload_solo_clean_shown",
                reload_solo_markup, "",
                {"GX_TOOLS_TEST_REPLACE_FRAME": "50"},
                frames=120, screenshot=root / "reload-solo-clean-shown",
                shot_frame=100)
            scenarios.markup("reload_solo_masked",
                reload_solo_markup, "",
                {"GX_TOOLS_TEST_REPLACE_FRAME": "50",
                 "GX_TOOLS_TEST_REPLACE_HIDE": "0", "GX_TOOLS_SOLO": "1"},
                frames=120, screenshot=root / "reload-solo-masked",
                shot_frame=100)
            scenarios.markup("scene_response_shown",
                scene_response_markup, "", scene_common,
                frames=160, screenshot=root / "scene-response-shown",
                shot_frame=130)
            scenarios.markup("scene_response_hidden",
                scene_response_markup, "",
                dict(scene_common, GX_TOOLS_TEST_REPLACE_HIDE="0"),
                frames=160, screenshot=root / "scene-response-hidden",
                shot_frame=130)
            scenarios.markup("scene_response_stale",
                scene_response_markup, "0.6 drag 470 380 560 440 1200 MMB",
                dict(scene_common, GX_TOOLS_TEST_REPLACE_HIDE="0",
                     GX_TOOLS_SOLO="1", GX_TOOLS_VIEW_ZOOM="1.50"),
                frames=160, screenshot=root / "scene-response-stale",
                shot_frame=130)
            scenarios.run("editor_x", {
                "GX_TOOLS_OPEN": "editor",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_GUI_TRACE": "1",
                "GX_AI_INPUT": "1.2 move 290 30 100; 1.5 click 290 30; "
                               "2.2 move 350 415 100; 2.5 click 350 415",
            })
            scenarios.run("host_close", {
                "GX_TOOLS_OPEN": "editor",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_GUI_TRACE": "1",
                "GX_AI_INPUT": "1.2 move 224 10 100; 1.5 click 224 10; "
                               "1.8 move 250 31 100; 2.1 click 250 31; "
                               "2.7 move 350 415 100; 3.0 click 350 415",
            })
            scenarios.run("esc_close", {
                "GX_TOOLS_OPEN": "editor",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_AI_INPUT": "1.0 key 256",
            })
            scenarios.run("esc_twice", {
                "GX_TOOLS_OPEN": "editor",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_AI_INPUT": "1.0 key 256; 2.0 key 256",
            })
            scenarios.run("bg_restore", {
                "GX_TOOLS_OPEN": "background",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_AI_INPUT": "1.0 key 256",
            })
            scenarios.run("theme_dirty", {
                "GX_TOOLS_OPEN": "theme",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_THEME_TEST_EDIT": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.0 key 256",
            })
            scenarios.run("bg_dirty", {
                "GX_TOOLS_OPEN": "background",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_BG_TEST_EDIT": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.0 key 256",
            })
            scenarios.run("physics_dirty", {
                "GX_TOOLS_OPEN": "physics",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_PHYSICS_TEST_EDIT": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.0 key 256",
            })
            scenarios.run("tw_dirty", {
                "GX_TOOLS_OPEN": "textwriter",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_TEXTWRITER_TEST_EDIT": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.0 key 256",
            })
            scenarios.run("sky_dirty", {
                "GX_TOOLS_OPEN": "sky",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_SKY_TEST_EDIT": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.0 key 256",
            })
            scenarios.run("sky_clock", {
                "GX_TOOLS_OPEN": "sky",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_SKY_TEST_CLOCK": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.0 key 256",
            })
            scenarios.run("sky_save", {
                "GX_TOOLS_OPEN": "sky",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_SKY_TEST_EDIT": "1",
                "GX_SKY_TEST_SAVE": str(sky_savepath),
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "2.0 key 256",
            })
            scenarios.run("sky_save_fail", {
                "GX_TOOLS_OPEN": "sky",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_SKY_TEST_EDIT": "1",
                "GX_SKY_TEST_SAVE": str(sky_failpath),
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.5 key 256",
            })
            scenarios.run("wt_dirty", {
                "GX_TOOLS_OPEN": "wavetable",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_WAVETABLE_TEST_EDIT": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.0 key 256",
            })
            scenarios.run("wt_save", {
                "GX_TOOLS_OPEN": "wavetable",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_WAVETABLE_TEST_EDIT": "1",
                "GX_WAVETABLE_TEST_SAVE": str(wt_savepath),
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "2.0 key 256",
            })
            scenarios.run("wt_save_fail", {
                "GX_TOOLS_OPEN": "wavetable",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_WAVETABLE_TEST_EDIT": "1",
                "GX_WAVETABLE_TEST_SAVE": str(wt_failpath),
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.5 key 256",
            })
            scenarios.run("wt_sibling", {
                "GX_TOOLS_OPEN": "wavetable",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_WAVETABLE_TEST_EDIT": "1",
                "GX_WAVETABLE_TEST_SAVE": str(wt_siblingpath),
                "GX_WAVETABLE_TEST_SIBLING": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "2.0 key 256",
            })
            scenarios.run("synth_dirty", {
                "GX_TOOLS_OPEN": "synth",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_SYNTH_MUTE": "1",
                "GX_SYNTH_TEST_EDIT": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.0 key 256",
            })
            scenarios.run("synth_save", {
                "GX_TOOLS_OPEN": "synth",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_SYNTH_MUTE": "1",
                "GX_SYNTH_TEST_EDIT": "1",
                "GX_SYNTH_TEST_SAVE": str(synth_savepath),
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "2.0 key 256",
            })
            scenarios.run("synth_save_fail", {
                "GX_TOOLS_OPEN": "synth",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_SYNTH_MUTE": "1",
                "GX_SYNTH_TEST_EDIT": "1",
                "GX_SYNTH_TEST_SAVE": str(synth_failpath),
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "1.5 key 256",
            })
            scenarios.run("gui_noop", {
                "GX_TOOLS_OPEN": "editor",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_TOOLS_ADD": "1",
                "GX_EDITOR_SWITCH_EDITOR": "GUI",
            }, frames=55)
            scenarios.run("gui_dirty", {
                "GX_TOOLS_OPEN": "editor",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_TOOLS_ADD": "1",
                "GX_EDITOR_SWITCH_EDITOR": "Theme",
                "GX_EDITOR_CLOSE_TRACE": "1",
            }, frames=55)
            scenarios.markup("m8_report", m8_report_markup,
                "1.0 move 500 450 200; 1.5 key 262; 2.0 key 299 1; "
                "2.8 key 90 0 1",
                {"GX_EDITOR_HOST": "1",
                 "GX_EDITOR_COMMAND_SEQUENCE": "220:editor.save"},
                frames=235)
            scenarios.markup("m8_redo", m8_redo_markup,
                "1.0 move 500 450 200; 1.5 key 262; 2.0 key 90 0 1; "
                "2.3 key 299 1; 2.8 key 90 0 1",
                {"GX_EDITOR_HOST": "1",
                 "GX_EDITOR_COMMAND_SEQUENCE":
                     "200:editor.redo; 210:editor.save"},
                frames=225)
            scenarios.markup("m8_palette_ref", m8_palette_reference,
                "1.0 move 500 450 200; 1.5 key 262 1; 1.8 key 262 1",
                {"GX_EDITOR_HOST": "1",
                 "GX_EDITOR_COMMAND_SEQUENCE": "160:editor.save"},
                frames=175)
            scenarios.markup("m8_palette", m8_palette_markup,
                "1.0 move 500 450 200; 1.5 key 262 1; 1.8 key 262 1; "
                "2.1 key 90 0 1; 2.8 key 90 0 1",
                {"GX_EDITOR_HOST": "1",
                 "GX_EDITOR_PALETTE": "150",
                 "GX_EDITOR_MODAL_TRACE": "1",
                 "GX_EDITOR_INPUT_TRACE": "1",
                 "GX_EDITOR_COMMAND_SEQUENCE":
                     "220:editor.redo; 230:editor.save"},
                frames=245)
            scenarios.run("tw_noop", {
                "GX_TOOLS_OPEN": "textwriter",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_TEXTWRITER_TEST_EDIT": "1",
                "GX_EDITOR_SWITCH_EDITOR": "Textwriter",
                "GX_EDITOR_CLOSE": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
            }, frames=80)
            scenarios.run("tw_command", {
                "GX_TOOLS_OPEN": "textwriter",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_TEXTWRITER_TEST_EDIT": "1",
                "GX_EDITOR_SWITCH_COMMAND": "editor.open.gui",
                "GX_EDITOR_CLOSE_TRACE": "1",
            }, frames=55)
            scenarios.run("gfx_switch", {
                "GX_TOOLS_OPEN": "gfx",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_GFX_PRESET_TOUCH": "1",
                "GX_EDITOR_SWITCH_EDITOR": "Theme",
                "GX_EDITOR_CLOSE_TRACE": "1",
            }, scene="--gfx", frames=60)
            scenarios.run("synth_switch", {
                "GX_TOOLS_OPEN": "synth",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_SYNTH_MUTE": "1",
                "GX_SYNTH_TEST_EDIT": "1",
                "GX_EDITOR_SWITCH_EDITOR": "GUI",
                "GX_EDITOR_CLOSE_TRACE": "1",
            }, frames=55)
            scenarios.run("gfx_modal", {
                "GX_TOOLS_OPEN": "gfx",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_GFX_PRESET_TOUCH": "1",
                "GX_EDITOR_CLOSE": "1",
                "GX_EDITOR_PALETTE": "70",
                "GX_EDITOR_MODAL_TRACE": "1",
                "GX_EDITOR_INPUT_TRACE": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
            }, scene="--gfx", frames=110)
            scenarios.run("theme_open", {
                "GX_TOOLS_OPEN": "theme",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_GUI_THEME": str(theme_b),
                "GX_THEME_EDIT": "core.buttonBase=210,120,80,255",
                "GX_THEME_TEST_SAVE_ACTIVE": "1",
                "GX_EDITOR_STATE_DIR": str(theme_dir),
            }, frames=70)
            scenarios.run("theme_undo", {
                "GX_TOOLS_OPEN": "theme",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_THEME_EDIT": "core.buttonBase=210,120,80,255",
                "GX_THEME_EDIT_FRAME": "20",
                "GX_THEME_PROBE": "core.buttonBase",
                "GX_AI_INPUT": "1.0 key 90 0 1",
            }, frames=120)
            scenarios.run("theme_modal", {
                "GX_TOOLS_OPEN": "theme",
                "GX_EDITOR_HOST": "1",
                "GX_TOUR": "0",
                "GX_DOCK_DISABLE": "1",
                "GX_THEME_EDIT": "core.buttonBase=210,120,80,255",
                "GX_THEME_EDIT_FRAME": "20",
                "GX_THEME_PROBE": "core.buttonBase",
                "GX_AI_INPUT": "1.0 key 299 1; 1.5 key 90 0 1",
            }, frames=150)
            scenarios.run("f9_dirty", {
                "GX_TOOLS_OPEN": "theme",
                "GX_EDITOR_HOST": "1",
                "GX_THEME_TEST_EDIT": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_AI_INPUT": "0.5 key 298 1",
            }, frames=90)
            scenarios.run("ws_default", {
                "GX_TOOLS_OPEN": "background",
                "GX_EDITOR_HOST": "1",
                "GX_EDITOR_SUITE_SWITCH": "Default",
                "GX_EDITOR_CLOSE_TRACE": "1",
            }, frames=140)
            scenarios.run("palette_open", {
                "GX_EDITOR_PALETTE": "1",
                "GX_EDITOR_PICKER_TRACE": "1",
                "GX_EDITOR_MODAL_TRACE": "1",
            }, frames=PALETTE_FRAMES)
            scenarios.run("palette_run", {
                "GX_EDITOR_PALETTE": "1",
                "GX_EDITOR_PICKER_TRACE": "1",
                "GX_EDITOR_MODAL_TRACE": "1",
                "GX_AI_INPUT": "1.2 move 400 277 100; 1.35 click 400 277; "
                               "1.55 click 400 277",
            })
            scenarios.run("modal_close", {
                "GX_EDITOR_HOST": "1",
                "GX_EDITOR_CLOSE": "1",
                "GX_EDITOR_CLOSE_TRACE": "1",
                "GX_EDITOR_MODAL_TRACE": "1",
                "GX_AI_INPUT": "0.5 key 299 1",
            }, frames=90)
            scenarios.run("report_mouse", {
                "GX_GUI_TRACE": "1",
                "GX_AI_INPUT": "0.5 key 299 1; 1.0 move 350 425 100; "
                               "1.5 click 350 425",
            })
            scenarios.run("report_keys", {
                "GX_GUI_TRACE": "1",
                "GX_AI_INPUT": "0.5 key 299 1; 1.0 move 300 128 100; "
                               "1.5 click 300 128; 2.0 key 264",
            })
            scenarios.run("owner_title", {"GX_EDITOR_INPUT_TRACE": "1"}, frames=40)
            scenarios.run("owner_gfx", {
                "GX_TOOLS_OPEN": "gfx",
                "GX_EDITOR_HOST": "1",
                "GX_EDITOR_INPUT_TRACE": "1",
            }, frames=40)
            scenarios.run("owner_report", {
                "GX_EDITOR_INPUT_TRACE": "1",
                "GX_EDITOR_MODAL_TRACE": "1",
                "GX_AI_INPUT": "0.5 key 299 1",
            }, frames=70)
            scenarios.run("owner_picker", {
                "GX_TOOLS_OPEN": "gfx",
                "GX_EDITOR_HOST": "1",
                "GX_GFX_PRESET_PICKER": "1",
                "GX_EDITOR_INPUT_TRACE": "1",
                "GX_EDITOR_MODAL_TRACE": "1",
            }, frames=50)

            panel = scenarios.result("wheel_panel")
            wheel_event = "INPUT: ai wheel=1.00" in panel
            panel_wheel_ok = wheel_event and "EDITOR_SYSTEM: view zoom=" not in panel
            print(f"{'wheel':<12} {'PASS' if panel_wheel_ok else 'FAIL'}  "
                  f"panel event={int(wheel_event)} no-zoom="
                  f"{int('EDITOR_SYSTEM: view zoom=' not in panel)}")
            if not panel_wheel_ok:
                failures.append("wheel: a properties-panel scroll zoomed the canvas")

            canvas = scenarios.result("wheel_canvas")
            canvas_wheel_ok = ("INPUT: ai wheel=1.00" in canvas
                               and "EDITOR_SYSTEM: view zoom=1.10" in canvas)
            print(f"{'wheel':<12} {'PASS' if canvas_wheel_ok else 'FAIL'}  "
                  f"canvas zoom={int(canvas_wheel_ok)}")
            if not canvas_wheel_ok:
                failures.append("wheel: the canvas wheel did not zoom 1.10x")

            panel = scenarios.result("pan_panel")
            panel_pan_ok = "EDITOR_SYSTEM: view pan=" not in panel
            print(f"{'pan':<12} {'PASS' if panel_pan_ok else 'FAIL'}  "
                  f"panel no-pan={int(panel_pan_ok)}")
            if not panel_pan_ok:
                failures.append("pan: a properties-panel middle-drag moved the canvas")

            canvas = scenarios.result("pan_canvas")
            pan = re.search(r"EDITOR_SYSTEM: view pan=(-?\d+),(-?\d+)", canvas)
            canvas_pan_ok = bool(pan) and (pan.group(1), pan.group(2)) != ("0", "0")
            print(f"{'pan':<12} {'PASS' if canvas_pan_ok else 'FAIL'}  "
                  f"canvas pan={pan.group(1) + ',' + pan.group(2) if pan else 'missing'}")
            if not canvas_pan_ok:
                failures.append("pan: the canvas middle-drag did not pan")

            #ai: idea=GX-I348 — replacement must cancel a held pan, reset the view
            #   and admit a fresh gesture only after release/press.
            reload_pan = scenarios.result("reload_pan")
            forced_at = reload_pan.find(
                "EDITOR_SYSTEM: canvas replacement forced canvas=0")
            reset_search = reload_pan[forced_at:] if forced_at >= 0 else ""
            reset_match = re.search(
                r"EDITOR_SYSTEM: view reset pan=0,0 zoom=1\.00 canvas=0",
                reset_search)
            replaced_pan = re.search(
                r"EDITOR_SYSTEM: canvas replaced canvas=0 generation=(\d+) "
                r"gestures=cancelled pan=1 drag=0 solo=(\d) undo=\d+ "
                r"reload=0 first=0 displaced=\d save=0", reload_pan)
            pan_acquires = [match for match in re.finditer(
                r"EDITOR_SYSTEM: view pan acquired canvas=0", reload_pan)]
            pan_commits = [match for match in re.finditer(
                r"EDITOR_SYSTEM: view pan=(-?\d+),(-?\d+)", reload_pan)]
            replaced_at = replaced_pan.start() if replaced_pan else -1
            reset_at = (forced_at + reset_match.start()) if reset_match else -1
            acquires_before = [m for m in pan_acquires if m.start() < forced_at]
            acquires_after = [m for m in pan_acquires if m.start() > replaced_at]
            commits_after = [m for m in pan_commits if m.start() > replaced_at]
            fresh_pan = (commits_after[0].groups()
                         if commits_after else ("missing", "missing"))
            frame_ordered = (
                forced_at >= 0 and reset_at > forced_at
                and replaced_at > reset_at
                and len(acquires_before) == 1
                and len(acquires_after) == 1
                and len(commits_after) == 1
                and replaced_at < acquires_after[0].start() < commits_after[0].start()
                and fresh_pan != ("0", "0"))
            reload_pan_ok = (
                replaced_pan is not None and frame_ordered
                and "reload=0 first=0" in replaced_pan.group(0))
            print(f"{'reload-pan':<12} {'PASS' if reload_pan_ok else 'FAIL'}  "
                  f"cancel={int(replaced_pan is not None)} "
                  f"fresh_pan={fresh_pan[0] + ',' + fresh_pan[1] if commits_after else 'missing'} "
                  f"acquires={len(acquires_after)} commits={len(commits_after)} "
                  f"ordered={int(frame_ordered)}")
            if not reload_pan_ok:
                failures.append(
                    "reload-pan: held pan survived replacement or fresh pan failed")

            #ai: idea=GX-I348 — solo DRAW mask must die with its old build
            #   generation, leaving replacement pixels equal to the clean
            #   replacement while a deliberately hidden replacement region
            #   proves the mask difference is observable.
            pre_clean = scenarios.result("reload_solo_pre_clean")
            pre_solo = scenarios.result("reload_solo_pre_solo")
            pre_clean_shot = audit.newest_shot(root / "reload-solo-pre-clean")
            pre_solo_shot = audit.newest_shot(root / "reload-solo-pre-solo")
            clean_hidden = scenarios.result("reload_solo_clean_hidden")
            clean_shown = scenarios.result("reload_solo_clean_shown")
            solo_reload = scenarios.result("reload_solo_masked")
            clean_hidden_shot = audit.newest_shot(root / "reload-solo-clean-hidden")
            clean_shown_shot = audit.newest_shot(root / "reload-solo-clean-shown")
            solo_shot = audit.newest_shot(root / "reload-solo-masked")
            if (pre_clean_shot is None or pre_solo_shot is None
                    or clean_hidden_shot is None or clean_shown_shot is None
                    or solo_shot is None):
                raise RuntimeError("reload-solo screenshot missing")
            pre_clean_img = audit.load_rgb(pre_clean_shot)
            pre_solo_img = audit.load_rgb(pre_solo_shot)
            hidden_img = audit.load_rgb(clean_hidden_shot)
            shown_img = audit.load_rgb(clean_shown_shot)
            solo_img = audit.load_rgb(solo_shot)
            if not (pre_clean_img.shape == pre_solo_img.shape
                    == hidden_img.shape == shown_img.shape == solo_img.shape):
                raise RuntimeError("reload-solo screenshot extent mismatch")
            pre_solo_diff = float(np.abs(pre_clean_img - pre_solo_img).mean())
            hidden_control_diff = float(np.abs(hidden_img - shown_img).mean())
            solo_diff = float(np.abs(hidden_img - solo_img).mean())
            base_replaced = re.search(
                r"EDITOR_SYSTEM: canvas replaced canvas=0 generation=\d+ "
                r"gestures=cancelled pan=0 drag=0 solo=0", clean_hidden)
            masked_replaced = re.search(
                r"EDITOR_SYSTEM: canvas replaced canvas=0 generation=\d+ "
                r"gestures=cancelled pan=0 drag=0 solo=1", solo_reload)
            hide_applied = re.search(
                r"EDITOR_SYSTEM: replacement authored mask hides slot=0",
                solo_reload)
            stash_dropped = (
                "EDITOR_SYSTEM: solo stash dropped canvas=0 generation="
                in solo_reload)
            reload_solo_ok = (
                "EDITOR_SYSTEM: canvas replacement forced canvas=0"
                in solo_reload
                and base_replaced is not None and masked_replaced is not None
                and hide_applied is not None and stash_dropped
                and pre_solo_diff > 1.0
                and hidden_control_diff > 5.0
                and solo_diff < 0.75)
            print(f"{'reload-solo':<12} {'PASS' if reload_solo_ok else 'FAIL'}  "
                  f"old_solo={int(masked_replaced is not None)} "
                  f"pre_delta={pre_solo_diff:.3f} "
                  f"hidden_control={hidden_control_diff:.3f} "
                  f"pixel_delta={solo_diff:.3f}")
            if not reload_solo_ok:
                failures.append(
                    "reload-solo: stale solo mask altered the replacement canvas")

            #ai: idea=GX-I350 — a real runtime scene response (GUIPLAYGROUND ->
            #   TITLE) must run the same replacement ownership and pixel reset
            #   as a partial refresh, dropping stale solo/view state.
            scene_shown = scenarios.result("scene_response_shown")
            scene_hidden = scenarios.result("scene_response_hidden")
            scene_stale = scenarios.result("scene_response_stale")
            scene_shown_shot = audit.newest_shot(root / "scene-response-shown")
            scene_hidden_shot = audit.newest_shot(root / "scene-response-hidden")
            scene_stale_shot = audit.newest_shot(root / "scene-response-stale")
            if (scene_shown_shot is None or scene_hidden_shot is None
                    or scene_stale_shot is None):
                raise RuntimeError("scene-response screenshot missing")
            scene_shown_img = audit.load_rgb(scene_shown_shot)
            scene_hidden_img = audit.load_rgb(scene_hidden_shot)
            scene_stale_img = audit.load_rgb(scene_stale_shot)
            if not (scene_shown_img.shape == scene_hidden_img.shape
                    == scene_stale_img.shape):
                raise RuntimeError("scene-response screenshot extent mismatch")
            scene_hidden_control = float(np.abs(
                scene_shown_img - scene_hidden_img).mean())
            scene_stale_delta = float(np.abs(
                scene_hidden_img - scene_stale_img).mean())
            response_marker = (
                "EDITOR_SYSTEM: scene response requested frame=50 target=TITLE")
            respond_re = re.compile(
                r'GUITRACE: respond canvas=1 element=-1 detail=""')
            title_build_re = re.compile(
                r'GUITRACE: canvas-build index=0 template=\d+ '
                r'name="TitleGX" elements=\d+')
            hide_re = re.compile(
                r"EDITOR_SYSTEM: replacement authored mask hides slot=0")
            shot_re = re.compile(
                r"AI_SCREENSHOT: capturing at frame 130 \(")

            def actual_title_response(log):
                at = log.find(response_marker)
                if at < 0:
                    return False
                tail = log[at:]
                respond = respond_re.search(tail)
                built = title_build_re.search(tail)
                shot = shot_re.search(tail)
                if not (respond and built and shot):
                    return False
                return respond.start() < built.start() < shot.start()

            shown_title = actual_title_response(scene_shown)
            hidden_title = actual_title_response(scene_hidden)
            stale_title = actual_title_response(scene_stale)
            hidden_at = scene_hidden.find(response_marker)
            hidden_tail = scene_hidden[hidden_at:] if hidden_at >= 0 else ""
            hidden_build = title_build_re.search(hidden_tail)
            hidden_hide = hide_re.search(hidden_tail)
            base_replaced = re.search(
                r"EDITOR_SYSTEM: canvas replaced canvas=0 generation=\d+ "
                r"gestures=cancelled pan=0 drag=0 solo=0 undo=0 reload=0 "
                r"first=0 displaced=0 save=0", hidden_tail)
            hidden_ordered = bool(
                hidden_build and hidden_hide and base_replaced
                and hidden_build.start() < hidden_hide.start()
                < base_replaced.start())
            stale_at = scene_stale.find(response_marker)
            stale_tail = scene_stale[stale_at:] if stale_at >= 0 else ""
            stale_pre = scene_stale[:stale_at] if stale_at >= 0 else ""
            stale_respond = respond_re.search(stale_tail)
            stale_build = title_build_re.search(stale_tail)
            stale_hide = hide_re.search(stale_tail)
            stale_stash = re.search(
                r"EDITOR_SYSTEM: solo stash dropped canvas=0 generation=(\d+) "
                r"ownerGeneration=(\d+)", stale_tail)
            stale_reset = re.search(
                r"EDITOR_SYSTEM: view reset pan=0,0 zoom=1\.00 canvas=0",
                stale_tail)
            stale_replaced = re.search(
                r"EDITOR_SYSTEM: canvas replaced canvas=0 generation=(\d+) "
                r"gestures=cancelled pan=1 drag=0 solo=1 undo=0 reload=0 "
                r"first=0 displaced=0 save=0", stale_tail)
            ordered = bool(
                stale_respond and stale_build and stale_hide and stale_stash
                and stale_reset and stale_replaced
                and stale_respond.start() < stale_build.start()
                < stale_hide.start() < stale_stash.start()
                < stale_reset.start() < stale_replaced.start())
            stash_generation = (
                int(stale_stash.group(1)) if stale_stash else -1)
            stash_owner = int(stale_stash.group(2)) if stale_stash else -1
            replaced_generation = (
                int(stale_replaced.group(1)) if stale_replaced else -2)
            generation_ok = (
                stale_stash is not None and stale_replaced is not None
                and stash_generation == replaced_generation
                and stash_owner != stash_generation)
            pre_zoom = (
                "EDITOR_SYSTEM: canvas locked=0 zoom=1.50" in stale_pre)
            pre_pan = (
                "EDITOR_SYSTEM: view pan acquired canvas=0" in stale_pre)
            post_pan = True
            if stale_respond:
                post_tail = stale_tail[stale_respond.end():]
                post_pan = (
                    "EDITOR_SYSTEM: view pan=" in post_tail
                    or "EDITOR_SYSTEM: view pan acquired canvas=0" in post_tail)
            scene_ok = (
                shown_title and hidden_title and stale_title
                and hidden_ordered and base_replaced is not None
                and stale_replaced is not None and ordered and generation_ok
                and stale_hide is not None and stale_reset is not None
                and pre_zoom and pre_pan and not post_pan
                and scene_hidden_control > 5.0
                and scene_stale_delta < 0.75)
            print(f"{'scene-response':<14} "
                  f"{'PASS' if scene_ok else 'FAIL'}  "
                  f"title={int(hidden_title and stale_title)} "
                  f"ordered={int(ordered)} "
                  f"hidden_control={scene_hidden_control:.3f} "
                  f"pixel_delta={scene_stale_delta:.3f} "
                  f"stale={int(stale_replaced is not None)}")
            if not scene_ok:
                failures.append(
                    "scene-response: runtime scene response kept stale editor state")

            #ai: closing the GUI editor must not leave the host bar or an
            #   orphaned ImGui popup capturing native GUI clicks.
            editor_x = scenarios.result("editor_x")
            x_ok = 'GUITRACE: click canvas=0 element=51 detail="OPEN GFX"' in editor_x
            print(f"{'editor-x':<12} {'PASS' if x_ok else 'FAIL'}  "
                  f"title click after X close")
            if not x_ok:
                failures.append("editor-x: title input stayed inert after X close")

            host_close = scenarios.result("host_close")
            host_ok = (
                "EDITOR_HOST: open=0" in host_close
                and 'GUITRACE: click canvas=0 element=51 detail="OPEN GFX"'
                in host_close)
            print(f"{'host-close':<12} {'PASS' if host_ok else 'FAIL'}  "
                  f"title click after host menu close")
            if not host_ok:
                failures.append("host-close: host bar/UI stayed inert after close")

            #ai: X2-01 — one Esc closes the active editor (and hides chrome);
            #   a second eligible press must not close it again.
            esc_close = scenarios.result("esc_close")
            esc_ok = (
                "TOOLS_SESSION: end" in esc_close
                and "EDITOR_HOST: open=0" in esc_close
                and "Tools: runtime tools closed" in esc_close)
            print(f"{'esc-close':<12} {'PASS' if esc_ok else 'FAIL'}  "
                  f"first Esc closes the active editor")
            if not esc_ok:
                failures.append("esc-close: Esc did not close the active editor")

            esc_twice = scenarios.result("esc_twice")
            esc_twice_ok = (
                esc_twice.count("Tools: runtime tools closed") == 1
                and esc_twice.count("TOOLS_SESSION: end") == 1)
            print(f"{'esc-twice':<12} {'PASS' if esc_twice_ok else 'FAIL'}  "
                  f"second Esc does not re-close")
            if not esc_twice_ok:
                failures.append("esc-twice: a second Esc repeated the close")

            #ai: X2-01 — a guarded editor's clean close returns to the scene
            #   it was opened from. Background -> Title is the first round trip.
            bg_close = scenarios.result("bg_restore")
            bg_ok = (
                "TOOLS_SESSION: end restore=1 target=TITLE" in bg_close
                and "TOOLS_SESSION: restoring scene=TITLE" in bg_close
                and "Tools: runtime tools closed" in bg_close)
            print(f"{'bg-restore':<12} {'PASS' if bg_ok else 'FAIL'}  "
                  f"guarded Background returns to Title")
            if not bg_ok:
                failures.append(
                    "bg-restore: guarded Background did not return to Title")

            #ai: X2-01 — a dirty Theme editor must veto the close and show a
            #   return-to-editing decision, not tear down or write a file.
            theme_dirty = scenarios.result("theme_dirty")
            theme_dirty_ok = (
                "THEME_EDITOR: test dirty" in theme_dirty
                and "EDITOR_CLOSE_GUARD: veto id=theme.preset" in theme_dirty
                and "EDITOR_HOST: close decision label=Theme editor"
                in theme_dirty
                and "Tools: runtime tools closed" not in theme_dirty)
            print(f"{'theme-dirty':<12} {'PASS' if theme_dirty_ok else 'FAIL'}  "
                  f"dirty Theme vetoes close")
            if not theme_dirty_ok:
                failures.append(
                    "theme-dirty: Theme closed over unsaved token edits")

            #ai: X2-01 — the concrete Background palette loss path: an edited
            #   Background must veto close instead of returning over the edit.
            bg_dirty = scenarios.result("bg_dirty")
            bg_dirty_ok = (
                "BG_EDITOR_UI: test dirty" in bg_dirty
                and "EDITOR_CLOSE_GUARD: veto id=bg.preset" in bg_dirty
                and "EDITOR_HOST: close decision label=Background editor"
                in bg_dirty
                and "Tools: runtime tools closed" not in bg_dirty)
            print(f"{'bg-dirty':<12} {'PASS' if bg_dirty_ok else 'FAIL'}  "
                  f"dirty Background vetoes close")
            if not bg_dirty_ok:
                failures.append(
                    "bg-dirty: Background closed over unsaved palette edits")

            #ai: X2-01 — Physics tuning is an authored draft; dirty close must
            #   veto and offer return to editing.
            physics_dirty = scenarios.result("physics_dirty")
            physics_dirty_ok = (
                "PHYSICS_EDITOR: test dirty" in physics_dirty
                and "EDITOR_CLOSE_GUARD: veto id=physics.tuning"
                in physics_dirty
                and "EDITOR_HOST: close decision label=Physics editor"
                in physics_dirty
                and "Tools: runtime tools closed" not in physics_dirty)
            print(f"{'physics-dirty':<12} "
                  f"{'PASS' if physics_dirty_ok else 'FAIL'}  "
                  f"dirty Physics vetoes close")
            if not physics_dirty_ok:
                failures.append(
                    "physics-dirty: Physics closed over an unsaved tuning draft")

            #ai: X2-01 — Textwriter line edits are a draft; dirty close must
            #   veto and offer return to editing.
            textwriter_dirty = scenarios.result("tw_dirty")
            textwriter_dirty_ok = (
                "TEXTWRITER_EDITOR: test dirty" in textwriter_dirty
                and "EDITOR_CLOSE_GUARD: veto id=textwriter.doc"
                in textwriter_dirty
                and "EDITOR_HOST: close decision label=Textwriter editor"
                in textwriter_dirty
                and "Tools: runtime tools closed" not in textwriter_dirty)
            print(f"{'tw-dirty':<12} "
                  f"{'PASS' if textwriter_dirty_ok else 'FAIL'}  "
                  f"dirty Textwriter vetoes close")
            if not textwriter_dirty_ok:
                failures.append(
                    "tw-dirty: Textwriter closed over unsaved line edits")

            #ai: X2-01 — Sky edits and a deliberate clock scrub are authored;
            #   close must veto and offer return to editing.
            sky_dirty = scenarios.result("sky_dirty")
            sky_dirty_ok = (
                "SKY_EDITOR: test dirty" in sky_dirty
                and "EDITOR_CLOSE_GUARD: veto id=sky.preset" in sky_dirty
                and "EDITOR_HOST: close decision label=Sky editor"
                in sky_dirty
                and "Tools: runtime tools closed" not in sky_dirty)
            print(f"{'sky-dirty':<12} "
                  f"{'PASS' if sky_dirty_ok else 'FAIL'}  "
                  f"dirty Sky vetoes close")
            if not sky_dirty_ok:
                failures.append(
                    "sky-dirty: Sky closed over unsaved look edits")

            sky_clock = scenarios.result("sky_clock")
            sky_clock_ok = (
                "SKY_EDITOR: test clock" in sky_clock
                and "EDITOR_CLOSE_GUARD: veto id=sky.preset" in sky_clock
                and "EDITOR_HOST: close decision label=Sky editor"
                in sky_clock
                and "Tools: runtime tools closed" not in sky_clock)
            print(f"{'sky-clock':<12} "
                  f"{'PASS' if sky_clock_ok else 'FAIL'}  "
                  f"authored Sky clock vetoes close")
            if not sky_clock_ok:
                failures.append(
                    "sky-clock: Sky closed over a deliberate clock edit")

            #ai: X2-01 — a checked Sky save is the way out: success clears the
            #   guard and permits close, while a failed write keeps it dirty.
            sky_saved = scenarios.result("sky_save")
            saved_text = sky_savepath.read_text() if sky_savepath.exists() else ""
            sky_saved_ok = (
                "SKY_EDITOR: test dirty" in sky_saved
                and "Sky: saved preset to" in sky_saved
                and '"sky_preset"' in saved_text
                and "Tools: runtime tools closed" in sky_saved
                and "EDITOR_CLOSE_GUARD: veto" not in sky_saved)
            print(f"{'sky-save':<12} "
                  f"{'PASS' if sky_saved_ok else 'FAIL'}  "
                  f"checked Sky save clears the guard")
            if not sky_saved_ok:
                failures.append(
                    "sky-save: a successful Sky save did not permit close")

            sky_save_failed = scenarios.result("sky_save_fail")
            sky_failed_ok = (
                "SKY_EDITOR: test dirty" in sky_save_failed
                and "Sky: failed to save preset" in sky_save_failed
                and "EDITOR_CLOSE_GUARD: veto id=sky.preset"
                in sky_save_failed
                and "Tools: runtime tools closed" not in sky_save_failed)
            print(f"{'sky-save-fail':<12} "
                  f"{'PASS' if sky_failed_ok else 'FAIL'}  "
                  f"failed Sky save keeps the editor dirty")
            if not sky_failed_ok:
                failures.append(
                    "sky-save-fail: a failed Sky save cleared the guard")

            #ai: X2-01 — Wavetable slots save independently. A dirty slot
            #   vetoes close; a checked slot save clears only that slot.
            wavetable_dirty = scenarios.result("wt_dirty")
            wt_dirty_ok = (
                "WAVETABLE_EDITOR: test dirty" in wavetable_dirty
                and "EDITOR_CLOSE_GUARD: veto id=wavetable.slot"
                in wavetable_dirty
                and "EDITOR_HOST: close decision label=Wavetable editor"
                in wavetable_dirty
                and "Tools: runtime tools closed" not in wavetable_dirty)
            print(f"{'wt-dirty':<12} "
                  f"{'PASS' if wt_dirty_ok else 'FAIL'}  "
                  f"dirty Wavetable vetoes close")
            if not wt_dirty_ok:
                failures.append(
                    "wt-dirty: Wavetable closed over an unsaved slot")

            wt_saved = scenarios.result("wt_save")
            wt_saved_ok = (
                "WAVETABLE_EDITOR: test dirty" in wt_saved
                and "SYNTH: saved wavetable 0 to" in wt_saved
                and wt_savepath.exists() and wt_savepath.stat().st_size > 0
                and "Tools: runtime tools closed" in wt_saved
                and "EDITOR_CLOSE_GUARD: veto" not in wt_saved)
            print(f"{'wt-save':<12} "
                  f"{'PASS' if wt_saved_ok else 'FAIL'}  "
                  f"checked Wavetable save clears the guard")
            if not wt_saved_ok:
                failures.append(
                    "wt-save: a successful Wavetable save did not permit close")

            wt_save_failed = scenarios.result("wt_save_fail")
            wt_failed_ok = (
                "WAVETABLE_EDITOR: test dirty" in wt_save_failed
                and "SYNTH: failed to open wavetable file for write"
                in wt_save_failed
                and "EDITOR_CLOSE_GUARD: veto id=wavetable.slot"
                in wt_save_failed
                and "Tools: runtime tools closed" not in wt_save_failed)
            print(f"{'wt-save-fail':<12} "
                  f"{'PASS' if wt_failed_ok else 'FAIL'}  "
                  f"failed Wavetable save keeps the slot dirty")
            if not wt_failed_ok:
                failures.append(
                    "wt-save-fail: a failed Wavetable save cleared the guard")

            wt_sibling = scenarios.result("wt_sibling")
            wt_sibling_ok = (
                "SYNTH: saved wavetable 0 to" in wt_sibling
                and "WAVETABLE_EDITOR: sibling dirty slot=1"
                in wt_sibling
                and "EDITOR_CLOSE_GUARD: veto id=wavetable.slot"
                in wt_sibling
                and "Tools: runtime tools closed" not in wt_sibling)
            print(f"{'wt-sibling':<12} "
                  f"{'PASS' if wt_sibling_ok else 'FAIL'}  "
                  f"slot save keeps a dirty sibling guarded")
            if not wt_sibling_ok:
                failures.append(
                    "wt-sibling: a single-slot save cleared sibling work")

            #ai: X2-01 — Synth Lab patch fields are the saved document. Dirty
            #   close vetoes; checked patch save clears; failed save does not.
            synth_dirty = scenarios.result("synth_dirty")
            synth_dirty_ok = (
                "SYNTH_LAB: test dirty" in synth_dirty
                and "EDITOR_CLOSE_GUARD: veto id=synth.patch" in synth_dirty
                and "EDITOR_HOST: close decision label=Synth Lab"
                in synth_dirty
                and "Tools: runtime tools closed" not in synth_dirty)
            print(f"{'synth-dirty':<12} "
                  f"{'PASS' if synth_dirty_ok else 'FAIL'}  "
                  f"dirty Synth Lab vetoes close")
            if not synth_dirty_ok:
                failures.append(
                    "synth-dirty: Synth Lab closed over an unsaved patch")

            synth_saved = scenarios.result("synth_save")
            synth_saved_ok = (
                "SYNTH_LAB: test dirty" in synth_saved
                and "SYNTH: patch 'synth edit' saved to" in synth_saved
                and synth_savepath.exists() and synth_savepath.stat().st_size > 0
                and "Tools: runtime tools closed" in synth_saved
                and "EDITOR_CLOSE_GUARD: veto" not in synth_saved)
            print(f"{'synth-save':<12} "
                  f"{'PASS' if synth_saved_ok else 'FAIL'}  "
                  f"checked Synth save clears the guard")
            if not synth_saved_ok:
                failures.append(
                    "synth-save: a successful Synth save did not permit close")

            synth_failed = scenarios.result("synth_save_fail")
            synth_failed_ok = (
                "SYNTH_LAB: test dirty" in synth_failed
                and "SYNTH_LAB: SAVE FAILED" in synth_failed
                and "EDITOR_CLOSE_GUARD: veto id=synth.patch"
                in synth_failed
                and "Tools: runtime tools closed" not in synth_failed)
            print(f"{'synth-save-fail':<12} "
                  f"{'PASS' if synth_failed_ok else 'FAIL'}  "
                  f"failed Synth save keeps the guard")
            if not synth_failed_ok:
                failures.append(
                    "synth-save-fail: a failed Synth save cleared the guard")

            #ai: GX-I297 H1/H2 — dirty GUI edits guard editor switches; selecting
            #   the same editor is a no-op, and switching to Theme cannot wipe it.
            gui_noop = scenarios.result("gui_noop")
            gui_noop_ok = (
                "Tools: GUI editor modified" in gui_noop
                and "TOOLS_EDITOR: active=0 switch=noop" in gui_noop
                and gui_noop.count("Tools: GUI editor opened at runtime") == 1)
            print(f"{'gui-noop':<12} {'PASS' if gui_noop_ok else 'FAIL'}  "
                  f"current editor switch is a no-op")
            if not gui_noop_ok:
                failures.append("gui-noop: selecting the active GUI editor reset it")

            gui_dirty = scenarios.result("gui_dirty")
            gui_dirty_ok = (
                "Tools: GUI editor modified" in gui_dirty
                and "EDITOR_CLOSE_GUARD: veto id=gui.document" in gui_dirty
                and "EDITOR_HOST: close decision label=GUI editor" in gui_dirty
                and "TOOLS_EDITOR: switch blocked active=0 target=1" in gui_dirty
                and "Tools: theme editor opened at runtime" not in gui_dirty)
            print(f"{'gui-dirty':<12} {'PASS' if gui_dirty_ok else 'FAIL'}  "
                  f"dirty GUI blocks Theme switch")
            if not gui_dirty_ok:
                failures.append("gui-dirty: dirty GUI edits were not protected")

            #ai: GX-I299 M8 — Ctrl+Z behind the global report modal must not
            #   undo the GUI edit; the scheduled host Save still writes the edit.
            report_log = scenarios.result("m8_report")
            saved = json.loads(m8_report_markup.read_text(encoding="utf-8"))
            saved_gx = next(item["gx"] for item in saved["elements"]
                            if item.get("name") == "hello")
            report_ok = (
                "BUG_REPORT: open global" in report_log
                and "EDITOR_HOST: command frame=220 id=editor.save ok=1"
                in report_log
                and "Tools: markup saved" in report_log
                and "Tools: undo canvas=" not in report_log
                and saved_gx != m8_report_orig_gx)
            print(f"{'m8-report':<12} {'PASS' if report_ok else 'FAIL'}  "
                  f"Ctrl+Z muted behind report modal")
            if not report_ok:
                failures.append(
                    "m8-report: a GUI shortcut fired behind the report modal")

            #ai: GX-I299 M8 — opening/report interaction must preserve an
            #   existing redo entry; only the pre-report undo runs.
            redo_log = scenarios.result("m8_redo")
            saved = json.loads(m8_redo_markup.read_text(encoding="utf-8"))
            saved_gx = next(item["gx"] for item in saved["elements"]
                            if item.get("name") == "hello")
            redo_ok = (
                "BUG_REPORT: open global" in redo_log
                and redo_log.count("Tools: undo canvas=") == 1
                and "EDITOR_HOST: command frame=200 id=editor.redo ok=1"
                in redo_log
                and "Tools: redo canvas=0" in redo_log
                and "EDITOR_HOST: command frame=210 id=editor.save ok=1"
                in redo_log
                and "Tools: markup saved" in redo_log
                and abs(saved_gx - m8_redo_orig_gx) > 1e-6)
            print(f"{'m8-redo':<12} {'PASS' if redo_ok else 'FAIL'}  "
                  f"redo survives report modal")
            if not redo_ok:
                failures.append(
                    "m8-redo: opening the report modal cleared GUI redo history")

            #ai: GX-I299 M8 — palette picker owns input, Ctrl+Z behind it is
            #   muted, and an existing redo entry survives to restore the exact
            #   two-nudge geometry saved by the host command.
            scenarios.result("m8_palette_ref")
            expected = json.loads(
                m8_palette_reference.read_text(encoding="utf-8"))
            expected_gx = next(item["gx"] for item in expected["elements"]
                               if item.get("name") == "hello")
            palette_log = scenarios.result("m8_palette")
            saved = json.loads(m8_palette_markup.read_text(encoding="utf-8"))
            saved_gx = next(item["gx"] for item in saved["elements"]
                            if item.get("name") == "hello")
            palette_ok = (
                "EDITOR_MODAL: open id=picker" in palette_log
                and "EDITOR_PALETTE: open" in palette_log
                and "EDITOR_INPUT: owner=modal reason=picker mouse=1 "
                    "keyboard=1 text=0" in palette_log
                and palette_log.count("Tools: undo canvas=") == 1
                and "EDITOR_HOST: command frame=220 id=editor.redo ok=1"
                in palette_log
                and "Tools: redo canvas=0" in palette_log
                and "EDITOR_HOST: command frame=230 id=editor.save ok=1"
                in palette_log
                and "Tools: markup saved" in palette_log
                and abs(saved_gx - expected_gx) < 1e-4
                and abs(saved_gx - m8_palette_orig_gx) > 1e-4)
            print(f"{'m8-palette':<12} {'PASS' if palette_ok else 'FAIL'}  "
                  f"Ctrl+Z muted and redo preserved behind palette modal")
            if not palette_ok:
                failures.append(
                    "m8-palette: palette modal leaked a shortcut or cleared redo")

            #ai: GX-I297 H1 — palette command dispatch and current-editor
            #   selection preserve dirty Textwriter state.
            tw_noop = scenarios.result("tw_noop")
            tw_noop_ok = (
                "TOOLS_EDITOR: active=6 switch=noop" in tw_noop
                and "EDITOR_CLOSE_GUARD: veto id=textwriter.doc" in tw_noop
                and "EDITOR_HOST: close decision label=Textwriter editor" in tw_noop
                and "Tools: runtime tools closed" not in tw_noop)
            print(f"{'tw-noop':<12} {'PASS' if tw_noop_ok else 'FAIL'}  "
                  f"current Textwriter switch keeps dirty guard")
            if not tw_noop_ok:
                failures.append("tw-noop: selecting Textwriter cleared its dirty state")

            tw_command = scenarios.result("tw_command")
            tw_command_ok = (
                "EDITOR_COMMAND: run editor.open.gui" in tw_command
                and "EDITOR_CLOSE_GUARD: veto id=textwriter.doc" in tw_command
                and "TOOLS_EDITOR: switch blocked active=6 target=0" in tw_command
                and "Tools: GUI editor opened at runtime" not in tw_command)
            print(f"{'tw-command':<12} {'PASS' if tw_command_ok else 'FAIL'}  "
                  f"palette command path honors dirty guard")
            if not tw_command_ok:
                failures.append("tw-command: palette command bypassed Textwriter guard")

            gfx_switch = scenarios.result("gfx_switch")
            gfx_switch_ok = (
                "GFX_PRESET: document touched" in gfx_switch
                and "EDITOR_CLOSE_GUARD: veto id=gfx.preset" in gfx_switch
                and "TOOLS_EDITOR: switch blocked active=2 target=1" in gfx_switch
                and "Tools: theme editor opened at runtime" not in gfx_switch)
            print(f"{'gfx-switch':<12} {'PASS' if gfx_switch_ok else 'FAIL'}  "
                  f"dirty GFX blocks Theme switch")
            if not gfx_switch_ok:
                failures.append("gfx-switch: dirty GFX preset was not protected")

            synth_switch = scenarios.result("synth_switch")
            synth_switch_ok = (
                "SYNTH_LAB: test dirty" in synth_switch
                and "EDITOR_CLOSE_GUARD: veto id=synth.patch" in synth_switch
                and "TOOLS_EDITOR: switch blocked active=5 target=0" in synth_switch
                and "Tools: GUI editor opened at runtime" not in synth_switch)
            print(f"{'synth-switch':<12} {'PASS' if synth_switch_ok else 'FAIL'}  "
                  f"dirty Synth patch blocks GUI switch")
            if not synth_switch_ok:
                failures.append("synth-switch: dirty Synth patch was not protected")

            #ai: GX-I297 H3 — a global palette request while the GFX dirty-close
            #   modal owns input must be rejected, not replace the popup.
            gfx_modal = scenarios.result("gfx_modal")
            gfx_modal_ok = (
                "EDITOR_MODAL: open id=gfx.close" in gfx_modal
                and "EDITOR_INPUT: owner=modal reason=gfx.close" in gfx_modal
                and "EDITOR_PALETTE: blocked modal=gfx.close" in gfx_modal
                and "EDITOR_PICKER: open id=editor.palette" not in gfx_modal
                and "EDITOR_MODAL: close id=gfx.close" not in gfx_modal
                and "Tools: runtime tools closed" not in gfx_modal)
            print(f"{'gfx-modal':<12} {'PASS' if gfx_modal_ok else 'FAIL'}  "
                  f"palette rejected during dirty modal")
            if not gfx_modal_ok:
                failures.append("gfx-modal: palette displaced the dirty GFX modal")

            #ai: GX-I297 H4 — reopening Theme binds to the active style path;
            #   saving the reopened document leaves the default theme untouched.
            theme_log = scenarios.result("theme_open")
            default_after = hashlib.sha256(default_theme.read_bytes()).hexdigest()
            theme_b_bytes = theme_b.read_bytes()
            theme_ok = (
                f"Tools: theme editor open — theme '{theme_b}'" in theme_log
                and f"THEME_EDITOR: open displayed={theme_b} active={theme_b} ready=1"
                in theme_log
                and f"Tools: theme saved '{theme_b}'" in theme_log
                and default_before == default_after
                and theme_b_bytes != source_bytes)
            print(f"{'theme-open':<12} {'PASS' if theme_ok else 'FAIL'}  "
                  f"reopened Theme saves active path only")
            if not theme_ok:
                failures.append("theme-open: Theme reopen targeted the default path")

            #ai: GX-I299 M8 — Theme Ctrl+Z restores the actual token and dirty
            #   state normally, but is muted behind the global report modal.
            theme_probe_re = re.compile(
                r"THEME_EDITOR: probe key=core\.buttonBase "
                r"value=(\d+),(\d+),(\d+),(\d+) dirty=(\d)")
            theme_ctrl = scenarios.result("theme_undo")
            theme_ctrl_probes = theme_probe_re.findall(theme_ctrl)
            edited_probe = ("210", "120", "80", "255", "1")
            theme_ctrl_ok = (
                "Tools: theme editor open" in theme_ctrl
                and "THEME_EDITOR: undo" in theme_ctrl
                and edited_probe in theme_ctrl_probes
                and theme_ctrl_probes.index(edited_probe) < len(theme_ctrl_probes) - 1
                and theme_ctrl_probes[-1][:4] != ("210", "120", "80", "255")
                and theme_ctrl_probes[-1][4] == "0")
            print(f"{'theme-undo':<12} {'PASS' if theme_ctrl_ok else 'FAIL'}  "
                  f"Theme Ctrl+Z restores token and dirty state")
            if not theme_ctrl_ok:
                failures.append(
                    "theme-undo: Theme Ctrl+Z did not restore token/dirty state")
            theme_modal = scenarios.result("theme_modal")
            theme_modal_probes = theme_probe_re.findall(theme_modal)
            theme_modal_ok = (
                "BUG_REPORT: open global" in theme_modal
                and "THEME_EDITOR: undo" not in theme_modal
                and bool(theme_modal_probes)
                and theme_modal_probes[-1] == edited_probe)
            print(f"{'theme-modal':<12} {'PASS' if theme_modal_ok else 'FAIL'}  "
                  f"Theme token/dirty unchanged behind report modal")
            if not theme_modal_ok:
                failures.append(
                    "theme-modal: Theme shortcut fired behind the report modal")

            #ai: GX-I297 F9 — leaving the open toolbar with a dirty editor
            #   consults the guard instead of hiding chrome under the editor.
            f9_dirty = scenarios.result("f9_dirty")
            f9_dirty_ok = (
                "EDITOR_CLOSE_GUARD: veto id=theme.preset" in f9_dirty
                and "EDITOR_HOST: close decision label=Theme editor" in f9_dirty
                and "EDITOR_HOST: open=0" not in f9_dirty
                and "Tools: runtime tools closed" not in f9_dirty)
            print(f"{'f9-dirty':<12} {'PASS' if f9_dirty_ok else 'FAIL'}  "
                  f"F9 leaving vetoed by dirty editor")
            if not f9_dirty_ok:
                failures.append("f9-dirty: F9 hid the toolbar over a dirty editor")

            #ai: GX-I297 M3 — switching a captured editor workspace to Default
            #   ends the session and restores the origin scene.
            default_switch = scenarios.result("ws_default")
            default_switch_ok = (
                "TOOLS_SESSION: end restore=1 target=TITLE" in default_switch
                and "TOOLS_SESSION: restoring scene=TITLE" in default_switch
                and "EDITOR_HOST: active=none" in default_switch
                and "EDITOR_HOST: workspace=Default" in default_switch)
            print(f"{'ws-default':<12} {'PASS' if default_switch_ok else 'FAIL'}  "
                  f"Default workspace restores origin")
            if not default_switch_ok:
                failures.append("ws-default: switching to Default stranded the session")

            palette = scenarios.result("palette_open")
            palette_ok = (
                "EDITOR_PALETTE: open commands=" in palette
                and "EDITOR_PICKER: open id=editor.palette" in palette
                and "EDITOR_MODAL: open id=picker" in palette
                and "EDITOR_COMMAND: register editor.host.toggle" in palette)
            print(f"{'palette':<12} {'PASS' if palette_ok else 'FAIL'}  "
                  f"Ctrl+P command list")
            if not palette_ok:
                failures.append("palette: Ctrl+P did not open the command list")

            palette_run = scenarios.result("palette_run")
            palette_run_ok = (
                "EDITOR_COMMAND: run editor.open.gui" in palette_run
                and "EDITOR_MODAL: close id=picker" in palette_run)
            print(f"{'palette':<12} {'PASS' if palette_run_ok else 'FAIL'}  "
                  f"double-click runs command")
            if not palette_run_ok:
                failures.append("palette: command did not run from the palette")

            modal_close = scenarios.result("modal_close")
            modal_close_ok = (
                "EDITOR_MODAL: open id=report" in modal_close
                and "EDITOR_CLOSE_GUARD: veto id=report" in modal_close
                and "EDITOR_HOST: open=0" not in modal_close)
            print(f"{'modal-close':<12} "
                  f"{'PASS' if modal_close_ok else 'FAIL'}  "
                  f"report vetoes host close")
            if not modal_close_ok:
                failures.append("modal-close: a modal did not veto host close")

            click = scenarios.result("report_mouse")
            tail = after(click, "BUG_REPORT: open global")
            mouse_ok = ("GUITRACE: input-captured mouse" in tail
                        and "GUITRACE: click" not in tail
                        and "GUITRACE: focus " not in tail)
            print(f"{'report-mouse':<12} {'PASS' if mouse_ok else 'FAIL'}  "
                  f"captured={int('GUITRACE: input-captured mouse' in tail)} "
                  f"no-title-click={int('GUITRACE: click' not in tail)}")
            if not mouse_ok:
                failures.append("report: a click passed through the ImGui form")

            keys = scenarios.result("report_keys")
            tail = after(keys, "BUG_REPORT: open global")
            keys_ok = ("GUITRACE: input-captured keyboard" in tail
                       and "GUITRACE: focus " not in tail)
            print(f"{'report-keys':<12} {'PASS' if keys_ok else 'FAIL'}  "
                  f"captured={int('GUITRACE: input-captured keyboard' in tail)} "
                  f"no-title-focus={int('GUITRACE: focus ' not in tail)}")
            if not keys_ok:
                failures.append("report: an arrow key moved title focus while typing")

            #ai: the per-frame owner makes the precedence observable: gameplay
            #   on the title, tool chrome over the GFX editor, and modals over
            #   both the report and the shared picker.
            owner_title = scenarios.result("owner_title")
            title_owner_ok = "EDITOR_INPUT: owner=game reason=game" in owner_title
            print(f"{'owner':<12} {'PASS' if title_owner_ok else 'FAIL'}  "
                  f"title=game")
            if not title_owner_ok:
                failures.append("owner: title did not start at game")

            owner_gfx = scenarios.result("owner_gfx")
            gfx_owner_ok = ("EDITOR_INPUT: owner=imgui reason=tools"
                            in owner_gfx)
            print(f"{'owner':<12} {'PASS' if gfx_owner_ok else 'FAIL'}  "
                  f"GFX=imgui/tools")
            if not gfx_owner_ok:
                failures.append("owner: GFX chrome did not own input")

            owner_report = scenarios.result("owner_report")
            report_owner_ok = (
                "EDITOR_INPUT: owner=modal reason=report" in owner_report
                and "EDITOR_MODAL: open id=report" in owner_report)
            print(f"{'owner':<12} {'PASS' if report_owner_ok else 'FAIL'}  "
                  f"report=modal")
            if not report_owner_ok:
                failures.append("owner: report did not raise the modal owner")

            owner_picker = scenarios.result("owner_picker")
            picker_owner_ok = (
                "EDITOR_INPUT: owner=modal reason=picker" in owner_picker
                and "EDITOR_MODAL: open id=picker" in owner_picker)
            print(f"{'owner':<12} {'PASS' if picker_owner_ok else 'FAIL'}  "
                  f"picker=modal")
            if not picker_owner_ok:
                failures.append("owner: picker did not raise the modal owner")
    except (OSError, RuntimeError, ValueError) as error:
        print(f"EDITOR_INPUT_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    if failures:
        for failure in failures:
            print(f"EDITOR_INPUT_CHECK: FAIL — {failure}", file=sys.stderr)
        return 1
    print("EDITOR_INPUT_CHECK: PASS — ImGui/native mouse, wheel, pan and arrow arbitration")
    return 0


if __name__ == "__main__":
    sys.exit(main())
