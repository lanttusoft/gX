#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: GUI interaction gate — drives the real canvas GUI through
#   GX_AI_INPUT and asserts the GX_GUI_TRACE readout (clicks, title views,
#   modal/dialog scope, canvas rebuilds). Every row exercises a user-facing
#   path; pixel-only checks are never the sole assertion. GPU display
#   required (DISPLAY, default :1) and separate from headless `make check`.
#
# Usage:
#   DISPLAY=:1 python3 scripts/gui_interaction_check.py
#   DISPLAY=:1 python3 scripts/gui_interaction_check.py --only title-quit-cancel

import argparse
import json
import math
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

import audit_common as audit


TIMEOUT = 120
FRAME_DT = 1.0 / 60.0
TITLE_SCENE_CANVAS = 1  # maindata.masterIndex for the title scene in traces
MENU_CANVAS = 5         # escape-menu canvas index
DIALOG_CANVAS = 8       # modal dialog canvas index

ELEMENT_RE = re.compile(
    r'GUITRACE: element canvas=(\d+) element=(-?\d+) name="([^"]*)" '
    r'text="([^"]*)" rect=(-?[\d.]+),(-?[\d.]+),(-?[\d.]+),(-?[\d.]+) '
    r'visible=(\d+) disabled=(\d+) clickable=(\d+) focusable=(\d+) '
    r'textfit=(-?[\d.]+),(-?[\d.]+) wraps=(\d+) truncated=(\d+) '
    r'overflow=(\d+) shrink=(-?[\d.]+)')
BUILD_RE = re.compile(
    r'GUITRACE: canvas-build index=(\d+) template=(\d+) name="([^"]*)" '
    r'elements=(\d+)')
EVENT_RE = re.compile(
    r'GUITRACE: ([\w-]+) canvas=(-?\d+) element=(-?\d+) detail="([^"]*)"')


def trace_env(overrides):
    environment = {
        "GX_SKIP_TESTS": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_GUI_TRACE": "1",
    }
    environment.update({key: str(value) for key, value in overrides.items()})
    return audit.scene_env(environment, clean=True)


def trace_run(scene, overrides, frames):
    #ai: GX-I342 — visual gates use deterministic defaults, never user settings.
    with audit.engine_default_settings():
        environment = trace_env(overrides)
        result = audit.run_scene(scene, environment, width=None, height=None,
                                 fps=None, frames=frames, timeout=TIMEOUT,
                                 check=False)
    return result.returncode, audit.strip_ansi(result.stdout or "")


def parse_elements(log):
    elements = []
    for match in ELEMENT_RE.finditer(log):
        elements.append({
            "canvas": int(match.group(1)),
            "element": int(match.group(2)),
            "name": match.group(3),
            "text": match.group(4),
            "rect": tuple(float(match.group(i)) for i in range(5, 9)),
            "visible": int(match.group(9)),
            "disabled": int(match.group(10)),
            "clickable": int(match.group(11)),
            "focusable": int(match.group(12)),
            "textfit": (float(match.group(13)), float(match.group(14))),
            "wraps": int(match.group(15)),
            "truncated": int(match.group(16)),
            "overflow": int(match.group(17)),
            "shrink": float(match.group(18)),
        })
    return elements


def parse_events(log):
    return [{
        "type": match.group(1),
        "canvas": int(match.group(2)),
        "element": int(match.group(3)),
        "detail": match.group(4),
    } for match in EVENT_RE.finditer(log)]


def parse_builds(log):
    return [{
        "index": int(match.group(1)),
        "template": int(match.group(2)),
        "name": match.group(3),
        "elements": int(match.group(4)),
    } for match in BUILD_RE.finditer(log)]


def find_element(elements, text, canvas=None, clickable=True):
    wanted = text.strip().lower()
    for element in elements:
        if canvas is not None and element["canvas"] != canvas:
            continue
        if clickable and not element["clickable"]:
            continue
        if not element["visible"] or element["disabled"]:
            continue
        if element["text"].strip().lower() == wanted:
            return element
    for element in elements:
        if canvas is not None and element["canvas"] != canvas:
            continue
        if clickable and not element["clickable"]:
            continue
        if not element["visible"] or element["disabled"]:
            continue
        if wanted in element["text"].strip().lower():
            return element
    return None


def find_named(elements, name, canvas=None):
    for element in elements:
        if canvas is not None and element["canvas"] != canvas:
            continue
        if element["name"] == name:
            return element
    return None


def find_prefix(elements, prefix, canvas=None):
    for element in elements:
        if canvas is not None and element["canvas"] != canvas:
            continue
        if not element["clickable"] or not element["visible"] or element["disabled"]:
            continue
        if element["text"].strip().startswith(prefix):
            return element
    return None


def center(element):
    x, y, width, height = element["rect"]
    return int(round(x + width * 0.5)), int(round(y + height * 0.5))


def click_actions(*actions):
    parts = []
    for when, element in actions:
        x, y = center(element)
        parts.append(f"{when:.2f} move {x} {y} 200")
        parts.append(f"{when + 0.30:.2f} click {x} {y}")
    return ";".join(parts)


def click_point(when, x, y):
    parts = [
        f"{when:.2f} move {int(round(x))} {int(round(y))} 200",
        f"{when + 0.30:.2f} click {int(round(x))} {int(round(y))}",
    ]
    return ";".join(parts)


def frames_for(last_click):
    return int((last_click + 1.1) / FRAME_DT)


def trace_run_shot(scene, overrides, frames, shot_frame, directory):
    directory.mkdir(parents=True, exist_ok=True)
    #ai: GX-I342 — visual gates use deterministic defaults, never user settings.
    with audit.engine_default_settings():
        environment = trace_env(overrides)
        result = audit.run_scene(
            scene, environment, width=None, height=None, fps=None,
            frames=frames, shot_frame=shot_frame,
            screenshot_dir=directory, timeout=TIMEOUT)
    if result.returncode != 0:
        raise RuntimeError(
            f"capture exited {result.returncode}: "
            f"{audit.strip_ansi(result.stdout or '')[-500:]}")
    shot = audit.newest_shot(directory)
    if shot is None:
        raise RuntimeError("capture screenshot missing")
    return audit.load_rgb(shot), audit.strip_ansi(result.stdout or "")


def matches(event, spec):
    for key, expected in spec.items():
        if callable(expected):
            if not expected(event[key]):
                return False
        elif event[key] != expected:
            return False
    return True


def ordered(events, specs):
    index = 0
    for event in events:
        if index < len(specs) and matches(event, specs[index]):
            index += 1
    return index == len(specs)


class Rows:
    def __init__(self, only):
        self.only = only
        self.results = []
        self._menu = None
        self._views = {}

    def run(self, name, function):
        if self.only and name not in self.only:
            return
        try:
            ok, note = function(self)
        except (OSError, RuntimeError, ValueError) as error:
            ok, note = False, str(error)
        self.results.append((name, ok, note))
        print(f"{name:<22} {'PASS' if ok else 'FAIL'}  {note}", flush=True)

    def menu(self, scene="--title"):
        if self._menu is None:
            code, log = trace_run(scene, {}, 90)
            if code != 0:
                raise RuntimeError(f"{scene} discovery exited {code}")
            self._menu = parse_elements(log)
        return self._menu

    def view(self, view):
        if view not in self._views:
            code, log = trace_run("--title", {"GX_GUI_TITLE_VIEW": view}, 60)
            if code != 0:
                raise RuntimeError(f"title view {view} discovery exited {code}")
            self._views[view] = parse_elements(log)
        return self._views[view]


def row_title_saves_back(rows):
    load = find_element(rows.menu(), "SAVE SLOTS", canvas=0)
    back = find_element(rows.view(1), "BACK", canvas=0)
    if not load or not back:
        return False, "SAVE SLOTS/BACK target missing"
    script = click_actions((1.0, load), (2.2, back))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(2.5))
    events = parse_events(log)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": "SAVE SLOTS"},
        {"type": "title-view", "canvas": 1},
        {"type": "click", "detail": "BACK"},
        {"type": "title-view", "canvas": 0},
    ])
    return ok, "SAVE SLOTS opens the slot view, BACK returns to the menu"


def row_title_help_back(rows):
    help_link = find_element(rows.menu(), "HELP", canvas=0)
    back = find_element(rows.view(7), "BACK", canvas=0)
    if not help_link or not back:
        return False, "HELP/BACK target missing"
    script = click_actions((1.0, help_link), (2.2, back))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(2.5))
    events = parse_events(log)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": "HELP"},
        {"type": "title-view", "canvas": 7},
        {"type": "click", "detail": "BACK"},
        {"type": "title-view", "canvas": 0},
    ])
    return ok, "HELP opens the quick-start view, BACK returns to the menu"


def row_title_settings_back(rows):
    settings = find_element(rows.menu(), "SETTINGS", canvas=0)
    back = find_element(rows.view(4), "BACK", canvas=0)
    if not settings or not back:
        return False, "SETTINGS/BACK target missing"
    script = click_actions((1.0, settings), (2.2, back))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(2.5))
    events = parse_events(log)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": "SETTINGS"},
        {"type": "title-view", "canvas": 4},
        {"type": "click", "detail": "BACK"},
        {"type": "title-view", "canvas": 0},
    ])
    return ok, "SETTINGS opens the settings view, BACK returns to the menu"


#ai: Demos routes are user-clickable scene switches, not title mockups.
def row_title_demos_back(rows):
    demos = find_element(rows.menu(), "DEMOS", canvas=0)
    back = find_element(rows.view("5"), "BACK", canvas=0)
    if not demos or not back:
        return False, "DEMOS/BACK target missing"
    script = click_actions((1.0, demos), (2.0, back))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(2.4))
    events = parse_events(log)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": "DEMOS"},
        {"type": "title-view", "canvas": 5},
        {"type": "click", "detail": "BACK"},
        {"type": "title-view", "canvas": 0},
    ])
    return ok, "DEMOS opens its hub and BACK returns to the root menu"


def row_title_battle_launch(rows):
    demos = find_element(rows.menu(), "DEMOS", canvas=0)
    battle = find_element(rows.view("5"), "BATTLE ARENA", canvas=0)
    if not demos or not battle:
        return False, "DEMOS/BATTLE ARENA target missing"
    script = click_actions((1.0, demos), (2.0, battle))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(2.4))
    events = parse_events(log)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": "DEMOS"},
        {"type": "title-view", "canvas": 5},
        {"type": "click", "detail": "BATTLE ARENA"},
        {"type": "respond", "canvas": lambda value: value != TITLE_SCENE_CANVAS},
    ])
    return ok, "title Demos launches the Battle scene"


def row_title_gfx_launch(rows):
    demos = find_element(rows.menu(), "DEMOS", canvas=0)
    gfx = find_element(rows.view("5"), "GFX SHOWCASE", canvas=0)
    if not demos or not gfx:
        return False, "DEMOS/GFX SHOWCASE target missing"
    script = click_actions((1.0, demos), (2.0, gfx))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(2.4))
    events = parse_events(log)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": "DEMOS"},
        {"type": "title-view", "canvas": 5},
        {"type": "click", "detail": "GFX SHOWCASE"},
        {"type": "respond", "canvas": lambda value: value != TITLE_SCENE_CANVAS},
    ])
    return ok, "title Demos keeps the GFX showcase route available"


#ai: assert the Background entry reaches its configured renderer scene.
def row_title_background_launch(rows):
    demos = find_element(rows.menu(), "DEMOS", canvas=0)
    background = find_element(rows.view("5"), "BACKGROUND", canvas=0)
    if not demos or not background:
        return False, "DEMOS/BACKGROUND target missing"
    script = click_actions((1.0, demos), (2.0, background))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(2.4))
    events = parse_events(log)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": "DEMOS"},
        {"type": "title-view", "canvas": 5},
        {"type": "click", "detail": "BACKGROUND"},
        {"type": "respond", "canvas": lambda value: value != TITLE_SCENE_CANVAS},
    ])
    return ok, "title Demos launches the Background scene"


#ai: assert the Raymarch entry reaches its configured renderer scene.
def row_title_raymarch_launch(rows):
    demos = find_element(rows.menu(), "DEMOS", canvas=0)
    raymarch = find_element(rows.view("5"), "RAYMARCH", canvas=0)
    if not demos or not raymarch:
        return False, "DEMOS/RAYMARCH target missing"
    script = click_actions((1.0, demos), (2.0, raymarch))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(2.4))
    events = parse_events(log)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": "DEMOS"},
        {"type": "title-view", "canvas": 5},
        {"type": "click", "detail": "RAYMARCH"},
        {"type": "respond", "canvas": lambda value: value != TITLE_SCENE_CANVAS},
    ])
    return ok, "title Demos launches the Raymarch scene"


def row_title_quit_cancel(rows):
    quit_element = find_element(rows.menu(), "QUIT", canvas=0)
    background = find_element(rows.menu(), "SAVE SLOTS", canvas=0)
    if not quit_element or not background:
        return False, "QUIT/SAVE SLOTS target missing"
    #opencode: pass A opens the dialog so its buttons come from the real build
    #   (the layout stays template-owned instead of hardcoded).
    script = click_actions((1.0, quit_element))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(1.3))
    if code != 0:
        return False, f"dialog open pass exited {code}"
    cancel = find_element(parse_elements(log), "Cancel", canvas=DIALOG_CANVAS)
    if not cancel:
        return False, "dialog Cancel target missing"
    script = click_actions((1.0, quit_element), (2.0, background), (3.2, cancel))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(3.6))
    events = parse_events(log)
    background_clicks = [event for event in events
                         if event["type"] == "click" and event["detail"] == "SAVE SLOTS"]
    ok = code == 0 and not background_clicks and ordered(events, [
        {"type": "click", "detail": "QUIT"},
        {"type": "dialog-open"},
        {"type": "click", "detail": "Cancel"},
        {"type": "dialog-cancel"},
        {"type": "modal-close"},
    ])
    return ok, "QUIT opens the modal; background clicks stay blocked; Cancel closes"


def row_menu_continue(rows):
    continue_element = find_element(rows.menu(), "OPEN GFX", canvas=0)
    if not continue_element:
        return False, "OPEN GFX target missing"
    script = click_actions((1.0, continue_element))
    code, log = trace_run("--title", {"GX_AI_INPUT": script}, frames_for(1.4))
    events = parse_events(log)
    builds = parse_builds(log)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": "OPEN GFX"},
        {"type": "respond", "canvas": lambda value: value != TITLE_SCENE_CANVAS},
    ]) and any(build["index"] == 0 for build in builds)
    return ok, "OPEN GFX switches the scene and rebuilds the GUI canvas"


#ai: Resume must not inherit a standard button's implicit title-scene switch.
def row_escape_resume(rows):
    code, log = trace_run("--gfx", {"GX_GUI_SHOW_MENU": "1"}, 60)
    if code != 0:
        return False, f"escape menu discovery exited {code}"
    resume = find_element(parse_elements(log), "Resume", canvas=MENU_CANVAS)
    if not resume:
        return False, "escape-menu Resume target missing"
    script = click_actions((1.0, resume))
    code, log = trace_run("--gfx", {"GX_GUI_SHOW_MENU": "1", "GX_AI_INPUT": script},
                          frames_for(1.4))
    events = parse_events(log)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": "Resume"},
    ]) and not any(event["type"] == "respond" and event["canvas"] == TITLE_SCENE_CANVAS
                   for event in events)
    return ok, "escape-menu Resume dispatches and keeps the current scene"


#ai: GX-I304 — renderer-direct presentation draws the active modal over the menu.
def row_renderer_direct_dialog(rows):
    base = {"GX_GUI_SHOW_MENU": "1", "GX_GUI_TEST_DIALOG": "gfx"}
    code, log = trace_run("--gfx", base, 150)
    if code != 0:
        return False, f"renderer dialog discovery exited {code}"
    elements = parse_elements(log)
    cancel = find_element(elements, "Cancel", canvas=DIALOG_CANVAS)
    ok_button = find_element(elements, "OK", canvas=DIALOG_CANVAS)
    resume = find_element(elements, "Resume", canvas=MENU_CANVAS)
    if not cancel or not ok_button or not resume:
        return False, "renderer dialog/menu targets missing"
    if not any(event["type"] == "dialog-open"
               and event["canvas"] == DIALOG_CANVAS
               for event in parse_events(log)):
        return False, "renderer dialog did not open"
    script = click_actions((1.6, resume), (2.4, cancel))
    code, log = trace_run("--gfx", {**base, "GX_AI_INPUT": script},
                          frames_for(2.4))
    events = parse_events(log)
    if code != 0:
        return False, f"renderer dialog cancel run exited {code}"
    if any(event["type"] == "click" and event["detail"] == "Resume"
           for event in events):
        return False, "background Resume click passed through renderer dialog"
    ok = ordered(events, [
        {"type": "dialog-open", "canvas": DIALOG_CANVAS},
        {"type": "click", "canvas": DIALOG_CANVAS,
         "element": cancel["element"], "detail": "Cancel"},
        {"type": "dialog-cancel", "canvas": DIALOG_CANVAS},
        {"type": "modal-close", "canvas": MENU_CANVAS},
    ])
    if not ok:
        return False, "renderer-direct dialog open/block/cancel events missing"

    ok_script = click_actions((1.6, resume), (2.4, ok_button))
    code, log = trace_run("--gfx", {**base, "GX_AI_INPUT": ok_script},
                          frames_for(2.4))
    events = parse_events(log)
    if code != 0:
        return False, f"renderer dialog OK run exited {code}"
    if any(event["type"] == "click" and event["detail"] == "Resume"
           for event in events):
        return False, "background Resume click passed through OK dialog"
    ok_clicks = [
        event for event in events
        if event["type"] == "click"
        and event["canvas"] == DIALOG_CANVAS
        and event["element"] == ok_button["element"]
        and event["detail"] == "OK"]
    callbacks = [event for event in events
                 if event["type"] == "dialog-probe-ok"]
    if (len(ok_clicks) != 1 or len(callbacks) != 1
            or callbacks[0]["canvas"] != DIALOG_CANVAS
            or callbacks[0]["detail"] != "count=1"):
        return False, (f"renderer dialog OK dispatch wrong: clicks={ok_clicks} "
                       f"callbacks={callbacks}")
    if any(event["type"] == "dialog-cancel" for event in events):
        return False, "renderer dialog OK run emitted dialog-cancel"
    ok = ordered(events, [
        {"type": "dialog-open", "canvas": DIALOG_CANVAS},
        {"type": "click", "canvas": DIALOG_CANVAS,
         "element": ok_button["element"], "detail": "OK"},
        {"type": "dialog-ok", "canvas": DIALOG_CANVAS},
        {"type": "modal-close", "canvas": MENU_CANVAS},
        {"type": "dialog-probe-ok", "canvas": DIALOG_CANVAS,
         "detail": "count=1"},
    ])
    if not ok:
        return False, "renderer-direct dialog OK dispatch order missing"

    closed_script_ok = ok_script + ";2.95 move 8 8 200"
    closed_script_cancel = script + ";2.95 move 8 8 200"
    with tempfile.TemporaryDirectory(prefix="gx304_dialog_") as tmp:
        root = Path(tmp)
        menu_img, _ = trace_run_shot(
            "--gfx", {"GX_GUI_SHOW_MENU": "1"}, 120, 110, root / "menu")
        dialog_img, _ = trace_run_shot(
            "--gfx", base, 120, 110, root / "dialog")
        pinned = {**base, "GX_SHOT_READY_FRAMES": "240"}
        ok_closed_img, ok_closed_log = trace_run_shot(
            "--gfx", {**pinned, "GX_AI_INPUT": closed_script_ok},
            260, 240, root / "ok-closed")
        cancel_closed_img, cancel_closed_log = trace_run_shot(
            "--gfx", {**pinned, "GX_AI_INPUT": closed_script_cancel},
            260, 240, root / "cancel-closed")
        menu_closed_img, menu_closed_log = trace_run_shot(
            "--gfx", {"GX_GUI_SHOW_MENU": "1",
                      "GX_SHOT_READY_FRAMES": "240",
                      "GX_AI_INPUT": "2.95 move 8 8 200"},
            260, 240, root / "menu-closed")
    if ("AI_SCREENSHOT: capturing at frame 240 (" not in ok_closed_log
            or "AI_SCREENSHOT: capturing at frame 240 ("
            not in cancel_closed_log
            or "AI_SCREENSHOT: capturing at frame 240 ("
            not in menu_closed_log):
        return False, "renderer dialog closed capture not pinned to 240"
    if not ordered(parse_events(ok_closed_log), [
            {"type": "dialog-open", "canvas": DIALOG_CANVAS},
            {"type": "click", "canvas": DIALOG_CANVAS,
             "element": ok_button["element"], "detail": "OK"},
            {"type": "dialog-ok", "canvas": DIALOG_CANVAS},
            {"type": "modal-close", "canvas": MENU_CANVAS},
            {"type": "dialog-probe-ok", "canvas": DIALOG_CANVAS,
             "detail": "count=1"}]):
        return False, "renderer dialog OK closed capture missing close sequence"
    if not ordered(parse_events(cancel_closed_log), [
            {"type": "dialog-open", "canvas": DIALOG_CANVAS},
            {"type": "click", "canvas": DIALOG_CANVAS,
             "element": cancel["element"], "detail": "Cancel"},
            {"type": "dialog-cancel", "canvas": DIALOG_CANVAS},
            {"type": "modal-close", "canvas": MENU_CANVAS}]):
        return False, "renderer dialog cancel closed capture missing close sequence"
    height, width = dialog_img.shape[:2]
    if (ok_closed_img.shape != dialog_img.shape
            or cancel_closed_img.shape != dialog_img.shape
            or menu_closed_img.shape != dialog_img.shape):
        return False, "renderer dialog closed screenshot extent mismatch"
    diff = np.abs(dialog_img.astype(np.float32)
                  - menu_img.astype(np.float32))
    center_region = diff[int(height * 0.36):int(height * 0.64),
                         int(width * 0.25):int(width * 0.75)]
    center_delta = float(center_region.mean())
    whole_delta = float(diff.mean())
    if center_delta < 12.0 or whole_delta < 3.0:
        return False, (f"renderer-direct dialog pixels missing "
                       f"(center {center_delta:.1f}, whole {whole_delta:.1f})")
    closed_diff = np.abs(ok_closed_img.astype(np.float32)
                         - cancel_closed_img.astype(np.float32))
    closed_center = float(closed_diff[int(height * 0.36):int(height * 0.64),
                                      int(width * 0.25):int(width * 0.75)].mean())
    closed_whole = float(closed_diff.mean())
    if closed_whole > 0.5 or closed_center > 1.5:
        return False, (f"renderer dialog OK close differs from cancel close "
                       f"(mean {closed_whole:.3f}, center {closed_center:.3f})")
    baseline_whole = 0.0
    baseline_center = 0.0
    for label, image in (("OK", ok_closed_img),
                         ("Cancel", cancel_closed_img)):
        baseline_diff = np.abs(image.astype(np.float32)
                               - menu_closed_img.astype(np.float32))
        whole = float(baseline_diff.mean())
        center = float(baseline_diff[
            int(height * 0.36):int(height * 0.64),
            int(width * 0.25):int(width * 0.75)].mean())
        baseline_whole = max(baseline_whole, whole)
        baseline_center = max(baseline_center, center)
        if whole > 2.0 or center > 4.0:
            return False, (f"renderer dialog {label} close differs from "
                           f"menu baseline (mean {whole:.3f}, "
                           f"center {center:.3f})")
    return True, (f"renderer dialog draws over menu; background blocked; "
                  f"Cancel restores; OK callback once after close "
                  f"(pixel delta {center_delta:.0f}/{whole_delta:.0f}; "
                  f"closed {closed_whole:.3f}/{closed_center:.3f}; "
                  f"menu {baseline_whole:.3f}/{baseline_center:.3f})")


#ai: GX-I334 — direct-canvas glass must balance its ping target begin/end.
def row_direct_glass_scope(rows):
    base = {
        "GX_GUI_TEMPLATE_FORCE": "GUITESTER",
        "GX_GUI_TEST_DIRECT_CANVAS": "2",
        "GX_DRAW_TARGET_TRACE": "1",
    }
    code_off, log_off = trace_run(
        "--title", {**base, "GX_GUI_TEST_MODEL_GLASS": "0"},
        frames_for(0.8))
    code_on, log_on = trace_run(
        "--title", {**base, "GX_GUI_TEST_MODEL_GLASS": "1"},
        frames_for(0.8))
    if code_off != 0 or code_on != 0:
        return False, f"direct glass discovery exited off={code_off} on={code_on}"

    def target_counts(log):
        begins = sum(1 for line in log.splitlines()
                     if "DRAW_TARGET: begin" in line)
        ends = sum(1 for line in log.splitlines()
                   if "DRAW_TARGET: end" in line)
        return begins, ends

    off_begins, off_ends = target_counts(log_off)
    on_begins, on_ends = target_counts(log_on)
    ok = (off_begins == off_ends and on_begins == on_ends
          and on_begins > off_begins)
    return ok, (
        f"direct glass target stack balanced on={on_begins}/{on_ends} "
        f"off={off_begins}/{off_ends}")


#ai: idea=GX-I351 — model-glass pass zero must restore canvas clipping before pass one and later elements.
def row_glass_clip_restore(rows):
    base = {
        "GX_GUI_TEMPLATE_FORCE": "GUITESTER",
        "GX_DRAW_TARGET_TRACE": "1",
        "GX_SHOT_READY_FRAMES": "120",
    }
    frames = 90
    shot_frame = 70
    canvas = 2
    notes = []
    try:
        with tempfile.TemporaryDirectory(prefix="gx351_glass_clip_") as tmp:
            root = Path(tmp)
            code, log = trace_run(
                "--title", {**base, "GX_GUI_TEST_DIRECT_CANVAS": str(canvas)},
                40)
            if code != 0:
                return False, f"glass clip discovery exited {code}"
            swatch = find_named(parse_elements(log), "plain", canvas=canvas)
            if not swatch:
                return False, "glass clip swatch target missing"
            x, y, width, height = swatch["rect"]
            if width < 40.0 or height < 24.0:
                return False, f"glass clip swatch too small: {width}x{height}"
            clip_x = int(round(x))
            clip_y = int(round(y))
            clip_w = max(8, int(round(width * 0.5)))
            clip_h = max(8, int(round(height)))
            clip = f"{canvas},{clip_x},{clip_y},{clip_w},{clip_h}"
            inside = (clip_x + clip_w // 2, clip_y + clip_h // 2)
            outside = (
                clip_x + clip_w
                + max(8, (int(round(width)) - clip_w) // 2),
                clip_y + clip_h // 2)
            if (inside[0] - 4 < clip_x
                    or outside[0] - 4 < clip_x + clip_w
                    or outside[0] + 4 >= int(round(x + width))
                    or inside[1] - 4 < clip_y
                    or inside[1] + 4 >= int(round(y + height))):
                return False, "glass clip sample patches cross swatch/clip edges"
            variants = (
                ("direct-full-off",
                 {"GX_GUI_TEST_DIRECT_CANVAS": str(canvas),
                  "GX_GUI_TEST_MODEL_GLASS": "0"}),
                ("direct-full-on",
                 {"GX_GUI_TEST_DIRECT_CANVAS": str(canvas),
                  "GX_GUI_TEST_MODEL_GLASS": "1"}),
                ("direct-clip-off",
                 {"GX_GUI_TEST_DIRECT_CANVAS": str(canvas),
                  "GX_GUI_TEST_MODEL_GLASS": "0",
                  "GX_GUI_TEST_CLIP": clip}),
                ("direct-clip-on",
                 {"GX_GUI_TEST_DIRECT_CANVAS": str(canvas),
                  "GX_GUI_TEST_MODEL_GLASS": "1",
                  "GX_GUI_TEST_CLIP": clip}),
                ("buffered-clip-off",
                 {"GX_GUI_TEST_MODEL_GLASS": "0",
                  "GX_GUI_TEST_CLIP": clip}),
                ("buffered-clip-on",
                 {"GX_GUI_TEST_MODEL_GLASS": "1",
                  "GX_GUI_TEST_CLIP": clip}),
            )
            captures = {}
            for tag, extra in variants:
                captures[tag] = trace_run_shot(
                    "--title", {**base, **extra}, frames, shot_frame,
                    root / tag)
            first_shape = captures["direct-full-off"][0].shape
            for tag, (image, log) in captures.items():
                if image.shape != first_shape:
                    return False, f"{tag}: screenshot extent mismatch"
                if "AI_SCREENSHOT: capturing at frame 70 (" not in log:
                    return False, f"{tag}: capture frame not pinned to 70"
                direct = tag.startswith("direct-")
                if ("GUI audit: direct canvas 2 unbuffered" in log) != direct:
                    return False, f"{tag}: direct-canvas trace mismatch"

            def patch(image, point):
                px, py = point
                result = image[py - 4:py + 5, px - 4:px + 5].astype(np.float32)
                if result.shape != (9, 9, 3):
                    raise ValueError(f"glass clip patch shape {result.shape}")
                return result

            def blue(image, point):
                mean = patch(image, point).reshape(-1, 3).mean(axis=0)
                return (bool(mean[0] < 60.0 and 100.0 < mean[1] < 200.0
                             and mean[2] > 170.0), mean)

            for tag in ("direct-full-off", "direct-full-on"):
                image = captures[tag][0]
                for label, point in (("inside", inside),
                                     ("outside", outside)):
                    ok_blue, mean = blue(image, point)
                    if not ok_blue:
                        return False, (f"{tag}: {label} swatch not blue "
                                       f"({mean[0]:.0f},{mean[1]:.0f},{mean[2]:.0f})")
            outside_deltas = []
            for mode in ("direct", "buffered"):
                off_img = captures[f"{mode}-clip-off"][0]
                on_img = captures[f"{mode}-clip-on"][0]
                for state, image in (("off", off_img), ("on", on_img)):
                    tag = f"{mode}-clip-{state}"
                    ok_in, mean_in = blue(image, inside)
                    ok_out, mean_out = blue(image, outside)
                    if not ok_in:
                        return False, (f"{tag}: clipped-in swatch lost "
                                       f"({mean_in[0]:.0f},{mean_in[1]:.0f},{mean_in[2]:.0f})")
                    if ok_out:
                        return False, (f"{tag}: scissor escaped clip after model "
                                       f"glass ({mean_out[0]:.0f},{mean_out[1]:.0f},{mean_out[2]:.0f})")
                    if state == "on":
                        notes.append(
                            f"{tag} out={mean_out[0]:.0f}/{mean_out[1]:.0f}/{mean_out[2]:.0f}")
                outside_delta = float(np.abs(
                    patch(off_img, outside) - patch(on_img, outside)).mean())
                if outside_delta > 2.0:
                    return False, (f"{mode}: clipped glass changed outside swatch "
                                   f"(delta {outside_delta:.3f})")
                outside_deltas.append(f"{mode}={outside_delta:.3f}")

            def target_lines(log, frame=None):
                lines = [line for line in log.splitlines()
                         if "DRAW_TARGET:" in line]
                if frame is not None:
                    marker = f"frame={frame} "
                    lines = [line for line in lines if marker in line]
                return lines

            def target_counts(lines):
                begins = sum("DRAW_TARGET: begin" in line for line in lines)
                ends = sum("DRAW_TARGET: end" in line for line in lines)
                return begins, ends

            for tag in ("direct-clip-off", "direct-clip-on",
                        "buffered-clip-off", "buffered-clip-on"):
                log = captures[tag][1]
                counts = target_counts(target_lines(log))
                if counts[0] != counts[1]:
                    return False, f"{tag}: target scope imbalance {counts}"
                frame_counts = target_counts(target_lines(log, shot_frame))
                if frame_counts[0] != frame_counts[1]:
                    return False, (f"{tag}: frame {shot_frame} target scope "
                                   f"imbalance {frame_counts}")

            direct_off70 = target_counts(target_lines(
                captures["direct-clip-off"][1], shot_frame))
            direct_on70 = target_counts(target_lines(
                captures["direct-clip-on"][1], shot_frame))
            direct_ends70 = [
                line for tag in ("direct-clip-off", "direct-clip-on")
                for line in target_lines(captures[tag][1], shot_frame)
                if "DRAW_TARGET: end" in line]
            if not (direct_on70[0] == direct_off70[0] + 1
                    and all("stack=0" in line for line in direct_ends70)):
                return False, (f"direct frame {shot_frame} glass target scope "
                               f"wrong off={direct_off70} on={direct_on70}")

            def nested_scope_counts(log):
                begins = 0
                restored = 0
                open_scopes = 0
                ordered_ok = True
                for line in target_lines(log, shot_frame):
                    if ("DRAW_TARGET: begin" in line
                            and "stack=2" in line):
                        begins += 1
                        open_scopes += 1
                    elif ("DRAW_TARGET: end" in line
                          and "stack=1" in line):
                        if (open_scopes <= 0
                                or "bindMatch=1 vpMatch=1 matrixMatch=1"
                                not in line):
                            ordered_ok = False
                            break
                        open_scopes -= 1
                        restored += 1
                return begins, restored, open_scopes, ordered_ok

            buffered_off = captures["buffered-clip-off"][1]
            buffered_on = captures["buffered-clip-on"][1]
            for tag in ("buffered-clip-off", "buffered-clip-on"):
                log = captures[tag][1]
                if ("bindMatch=0" in log or "vpMatch=0" in log
                        or "matrixMatch=0" in log):
                    return False, f"{tag}: nested target restoration mismatch"
            off_nested = nested_scope_counts(buffered_off)
            on_nested = nested_scope_counts(buffered_on)
            if not (on_nested[0] == off_nested[0] + 1
                    and off_nested[0] == off_nested[1]
                    and on_nested[0] == on_nested[1]
                    and off_nested[2] == 0 and on_nested[2] == 0
                    and off_nested[3] and on_nested[3]):
                return False, (f"buffered frame {shot_frame} nested glass target "
                               f"restore wrong off={off_nested} on={on_nested}")
    except (RuntimeError, ValueError) as error:
        return False, str(error)
    return True, ("model glass restores canvas scissor in direct and buffered "
                  "clipped runs; outside delta " + ", ".join(outside_deltas)
                  + "; " + ", ".join(notes))


#ai: idea=GX-I352 — multipass shader loops must balance nested targets and preserve frame output.
def row_shader_loop_scope(rows):
    base = {
        "GX_GUI_TEMPLATE_FORCE": "GUITESTER",
        "GX_DRAW_TARGET_TRACE": "1",
        "GX_SHOT_READY_FRAMES": "60",
    }
    frames, shot_frame = 40, 30
    captures = {}
    try:
        with tempfile.TemporaryDirectory(prefix="gx352_shader_loop_") as tmp:
            root = Path(tmp)
            for loops in ("1", "2"):
                captures[loops] = trace_run_shot(
                    "--title",
                    {**base, "GX_GUI_TEST_SHADER_LOOPS": loops},
                    frames, shot_frame, root / f"loops-{loops}")
            shape = captures["1"][0].shape
            for loops, (image, log) in captures.items():
                if image.shape != shape:
                    return False, f"loops {loops}: screenshot extent mismatch"
                if "AI_SCREENSHOT: capturing at frame 30 (" not in log:
                    return False, f"loops {loops}: capture frame not pinned to 30"
                lines = [line for line in log.splitlines()
                         if "DRAW_TARGET:" in line]
                begins = sum("DRAW_TARGET: begin" in line for line in lines)
                ends = sum("DRAW_TARGET: end" in line for line in lines)
                if begins != ends:
                    return False, (f"loops {loops}: target scopes unbalanced "
                                   f"begin={begins} end={ends}")
                if "DRAW: target scope stack full" in log:
                    return False, f"loops {loops}: target scope stack overflowed"
                if ("bindMatch=0" in log or "vpMatch=0" in log
                        or "matrixMatch=0" in log):
                    return False, f"loops {loops}: nested target restore mismatch"

            one_img, one_log = captures["1"]
            two_img, two_log = captures["2"]
            elements = parse_elements(one_log)
            plain = find_named(elements, "plain", canvas=2)
            inlined = find_named(elements, "inlined", canvas=2)
            if not plain or not inlined:
                return False, "shader loop CSS swatch targets missing"
            width, height = int(shape[1]), int(shape[0])
            shader_point = (
                int(round((0.5 + 1.5) * width / 8.0)),
                int(round((6.6 + 0.15) * height / 8.0)))
            def swatch_point(element):
                sx, sy, sw, sh = element["rect"]
                return (int(round(sx + sw * 0.5)),
                        int(round(sy + sh * 0.25)))

            blue_point = swatch_point(plain)
            green_point = swatch_point(inlined)

            def patch(image, point):
                px, py = point
                if not (px - 4 >= 0 and px + 4 < image.shape[1]
                        and py - 4 >= 0 and py + 4 < image.shape[0]):
                    raise ValueError(f"shader loop sample out of bounds {point}")
                result = image[py - 4:py + 5, px - 4:px + 5].astype(np.float32)
                if result.shape != (9, 9, 3):
                    raise ValueError(f"shader loop patch shape {result.shape}")
                return result

            def color_ok(image, point, expected):
                mean = patch(image, point).reshape(-1, 3).mean(axis=0)
                return (all(abs(float(mean[i]) - float(expected[i])) < 4.0
                            for i in range(3)), mean)

            for loops, image in (("1", one_img), ("2", two_img)):
                for label, point, expected in (
                        ("green shader center", shader_point, (0, 255, 0)),
                        ("following blue swatch", blue_point, (0, 150, 220)),
                        ("following green swatch", green_point, (0, 255, 0))):
                    ok_color, mean = color_ok(image, point, expected)
                    if not ok_color:
                        return False, (f"loops {loops}: {label} wrong "
                                       f"({mean[0]:.1f},{mean[1]:.1f},{mean[2]:.1f})")
            frame_delta = float(np.abs(
                one_img.astype(np.float32)
                - two_img.astype(np.float32)).mean())
            if frame_delta > 0.75:
                return False, (f"multipass shader altered frame output "
                               f"(mean delta {frame_delta:.3f})")

            def frame_targets(log):
                return [line for line in log.splitlines()
                        if "DRAW_TARGET:" in line
                        and f"frame={shot_frame} " in line]

            def frame_shape(log):
                lines = frame_targets(log)
                begins = sum("DRAW_TARGET: begin" in line for line in lines)
                ends = sum("DRAW_TARGET: end" in line for line in lines)
                if begins != ends or not lines:
                    return None, (f"frame {shot_frame} target balance wrong "
                                  f"begin={begins} end={ends}")
                depth = 0
                max_depth = 0
                nested_begins = 0
                for line in lines:
                    match = re.search(r"stack=(\d+)", line)
                    if not match:
                        return None, f"frame {shot_frame} target stack missing"
                    declared = int(match.group(1))
                    if "DRAW_TARGET: begin" in line:
                        if declared != depth + 1:
                            return None, (f"frame {shot_frame} bad begin depth "
                                          f"{declared} from {depth}")
                        depth = declared
                        max_depth = max(max_depth, depth)
                        if depth == 2:
                            nested_begins += 1
                    elif "DRAW_TARGET: end" in line:
                        if depth <= 0 or declared != depth - 1:
                            return None, (f"frame {shot_frame} bad end depth "
                                          f"{declared} from {depth}")
                        if (depth == 2 and
                                "bindMatch=1 vpMatch=1 matrixMatch=1"
                                not in line):
                            return None, (f"frame {shot_frame} nested restore "
                                          f"fields wrong")
                        depth = declared
                    else:
                        return None, f"frame {shot_frame} unknown target line"
                if depth != 0:
                    return None, f"frame {shot_frame} ended at depth {depth}"
                return (begins, nested_begins, max_depth), None

            one_frame, error = frame_shape(one_log)
            if error:
                return False, f"loops 1: {error}"
            two_frame, error = frame_shape(two_log)
            if error:
                return False, f"loops 2: {error}"
            if one_frame[1:] != (0, 1):
                return False, f"loops 1 frame target shape wrong {one_frame}"
            if not (two_frame[1] == 1 and two_frame[2] == 2
                    and two_frame[0] == one_frame[0] + 1):
                return False, (f"loops 2 frame {shot_frame} target shape wrong "
                               f"one={one_frame} two={two_frame}")
            invalid_img, invalid_log = trace_run_shot(
                "--title",
                {**base, "GX_GUI_TEST_SHADER_LOOPS": "3"},
                frames, shot_frame, root / "loops-invalid")
            if ("AI_SCREENSHOT: capturing at frame 30 (" not in invalid_log
                    or "DRAW: target scope stack full" in invalid_log):
                return False, "invalid loop probe did not settle by frame 30"
            invalid_lines = [line for line in invalid_log.splitlines()
                             if "DRAW_TARGET:" in line]
            if (sum("DRAW_TARGET: begin" in line
                    for line in invalid_lines)
                    != sum("DRAW_TARGET: end" in line
                           for line in invalid_lines)):
                return False, "invalid loop probe unbalanced target scopes"
            invalid_frame, error = frame_shape(invalid_log)
            if error:
                return False, f"invalid loop probe: {error}"
            invalid_delta = float(np.abs(
                one_img.astype(np.float32)
                - invalid_img.astype(np.float32)).mean())
            if invalid_frame != one_frame or invalid_delta > 0.75:
                return False, (f"invalid loop probe changed default "
                               f"shape={invalid_frame} delta={invalid_delta:.3f}")
    except (RuntimeError, ValueError) as error:
        return False, str(error)
    return True, ("multipass shader loop keeps green/blue output and frame "
                  "parity with one balanced nested target scope; "
                  f"delta={frame_delta:.3f}")


#ai: idea=GX-I353 — shader final quads must honor canvas clipRect in direct, buffered and multipass draws.
def row_shader_clip(rows):
    base = {
        "GX_GUI_TEMPLATE_FORCE": "GUITESTER",
        "GX_DRAW_TARGET_TRACE": "1",
        "GX_SHOT_READY_FRAMES": "60",
    }
    frames, shot_frame = 40, 30
    captures = {}
    try:
        with tempfile.TemporaryDirectory(prefix="gx353_shader_clip_") as tmp:
            root = Path(tmp)
            captures["direct-full"] = trace_run_shot(
                "--title",
                {**base, "GX_GUI_TEST_DIRECT_CANVAS": "2"},
                frames, shot_frame, root / "direct-full")
            captures["buffered-full"] = trace_run_shot(
                "--title", base, frames, shot_frame, root / "buffered-full")
            full_img, full_log = captures["direct-full"]
            width, height = int(full_img.shape[1]), int(full_img.shape[0])
            grid_x = width / 8.0
            grid_y = height / 8.0
            shader_x = int(round(0.5 * grid_x))
            shader_y = int(round(6.6 * grid_y))
            shader_w = int(round(3.0 * grid_x))
            shader_h = int(round(0.3 * grid_y))
            clip_w = max(8, shader_w // 2)
            clip = f"2,{shader_x},{shader_y},{clip_w},{shader_h}"
            inside = (shader_x + clip_w // 2, shader_y + shader_h // 2)
            outside = (
                shader_x + clip_w
                + max(8, (shader_w - clip_w) // 2),
                shader_y + shader_h // 2)
            plain = find_named(parse_elements(full_log), "plain", canvas=2)
            if not plain:
                return False, "shader clip CSS control target missing"
            px, py, pw, ph = plain["rect"]
            control_clip = (
                f"2,{int(round(px))},{int(round(py))},"
                f"{max(8, int(round(pw * 0.5)))},"
                f"{max(8, int(round(ph)))}")
            variants = (
                ("buffered-control",
                 {"GX_GUI_TEST_CLIP": control_clip}),
                ("buffered-clip",
                 {"GX_GUI_TEST_CLIP": clip}),
                ("buffered-clip-loops2",
                 {"GX_GUI_TEST_CLIP": clip,
                  "GX_GUI_TEST_SHADER_LOOPS": "2"}),
                ("direct-control",
                 {"GX_GUI_TEST_DIRECT_CANVAS": "2",
                  "GX_GUI_TEST_CLIP": control_clip}),
                ("direct-clip",
                 {"GX_GUI_TEST_DIRECT_CANVAS": "2",
                  "GX_GUI_TEST_CLIP": clip}),
            )
            for tag, extra in variants:
                captures[tag] = trace_run_shot(
                    "--title", {**base, **extra}, frames, shot_frame,
                    root / tag)
            shape = full_img.shape
            for tag, (image, log) in captures.items():
                if image.shape != shape:
                    return False, f"{tag}: screenshot extent mismatch"
                if "AI_SCREENSHOT: capturing at frame 30 (" not in log:
                    return False, f"{tag}: capture frame not pinned to 30"
                direct = tag.startswith("direct-")
                if ("GUI audit: direct canvas 2 unbuffered" in log) != direct:
                    return False, f"{tag}: direct-canvas trace mismatch"
                if "DRAW: target scope stack full" in log:
                    return False, f"{tag}: target scope stack overflowed"
                lines = [line for line in log.splitlines()
                         if "DRAW_TARGET:" in line]
                if (sum("DRAW_TARGET: begin" in line for line in lines)
                        != sum("DRAW_TARGET: end" in line for line in lines)):
                    return False, f"{tag}: target scopes unbalanced"

            def patch(image, point):
                sample_x, sample_y = point
                if not (sample_x - 4 >= 0 and sample_x + 4 < image.shape[1]
                        and sample_y - 4 >= 0 and sample_y + 4 < image.shape[0]):
                    raise ValueError(f"shader clip sample out of bounds {point}")
                result = image[sample_y - 4:sample_y + 5,
                               sample_x - 4:sample_x + 5].astype(np.float32)
                if result.shape != (9, 9, 3):
                    raise ValueError(f"shader clip patch shape {result.shape}")
                return result

            def green(image, point):
                mean = patch(image, point).reshape(-1, 3).mean(axis=0)
                ok = bool(mean[0] < 60.0 and mean[1] > 200.0
                          and mean[2] < 60.0)
                return ok, mean

            for tag in ("direct-full", "buffered-full"):
                image = captures[tag][0]
                for label, point in (("inside", inside),
                                     ("outside", outside)):
                    ok, mean = green(image, point)
                    if not ok:
                        return False, (f"{tag}: {label} shader not green "
                                       f"({mean[0]:.0f},{mean[1]:.0f},{mean[2]:.0f})")
            for tag in ("buffered-control", "direct-control"):
                ok, mean = green(captures[tag][0], outside)
                if ok:
                    return False, (f"{tag}: clipped control still painted green "
                                   f"outside shader clip")
            for tag, control in (
                    ("buffered-clip", "buffered-control"),
                    ("buffered-clip-loops2", "buffered-control"),
                    ("direct-clip", "direct-control")):
                image = captures[tag][0]
                ok_in, mean_in = green(image, inside)
                ok_out, mean_out = green(image, outside)
                if not ok_in:
                    return False, (f"{tag}: clipped-in shader lost green "
                                   f"({mean_in[0]:.0f},{mean_in[1]:.0f},{mean_in[2]:.0f})")
                if ok_out:
                    return False, (f"{tag}: shader escaped canvas clip "
                                   f"({mean_out[0]:.0f},{mean_out[1]:.0f},{mean_out[2]:.0f})")
                delta = float(np.abs(
                    patch(image, outside)
                    - patch(captures[control][0], outside)).mean())
                if delta > 2.0:
                    return False, (f"{tag}: clipped background differs from "
                                   f"control (delta {delta:.3f})")

            def target_lines(log, frame=None):
                lines = [line for line in log.splitlines()
                         if "DRAW_TARGET:" in line]
                if frame is not None:
                    marker = f"frame={frame} "
                    lines = [line for line in lines if marker in line]
                return lines

            def frame_shape(log):
                lines = target_lines(log, shot_frame)
                begins = sum("DRAW_TARGET: begin" in line for line in lines)
                ends = sum("DRAW_TARGET: end" in line for line in lines)
                if begins != ends or not lines:
                    return None, (f"frame {shot_frame} target balance wrong "
                                  f"begin={begins} end={ends}")
                depth = 0
                max_depth = 0
                nested = 0
                for line in lines:
                    match = re.search(r"stack=(\d+)", line)
                    if not match:
                        return None, f"frame {shot_frame} target stack missing"
                    declared = int(match.group(1))
                    if "DRAW_TARGET: begin" in line:
                        if declared != depth + 1:
                            return None, (f"frame {shot_frame} bad begin depth "
                                          f"{declared} from {depth}")
                        depth = declared
                        max_depth = max(max_depth, depth)
                        if depth == 2:
                            nested += 1
                    elif "DRAW_TARGET: end" in line:
                        if depth <= 0 or declared != depth - 1:
                            return None, (f"frame {shot_frame} bad end depth "
                                          f"{declared} from {depth}")
                        if (depth == 2 and
                                "bindMatch=1 vpMatch=1 matrixMatch=1"
                                not in line):
                            return None, (f"frame {shot_frame} nested restore "
                                          f"fields wrong")
                        depth = declared
                    else:
                        return None, f"frame {shot_frame} unknown target line"
                if depth != 0:
                    return None, f"frame {shot_frame} ended at depth {depth}"
                return (begins, nested, max_depth), None

            single_shape, error = frame_shape(captures["buffered-clip"][1])
            if error:
                return False, f"buffered-clip: {error}"
            loop_shape, error = frame_shape(
                captures["buffered-clip-loops2"][1])
            if error:
                return False, f"buffered-clip-loops2: {error}"
            if single_shape[1:] != (0, 1):
                return False, (f"buffered-clip unexpected frame target shape "
                               f"{single_shape}")
            if not (loop_shape[1] == 1 and loop_shape[2] == 2
                    and loop_shape[0] == single_shape[0] + 1):
                return False, (f"buffered-clip-loops2 missing multipass target "
                               f"single={single_shape} loops={loop_shape}")
    except (RuntimeError, ValueError) as error:
        return False, str(error)
    return True, ("shader final quad honors clipRect in direct, buffered and "
                  "multipass runs; outside matches clipped control; "
                  "two-loop scope balanced")


#ai: idea=GX-I354 — buffered canvas offset, nonuniform scale and rotation must match composite pixels and picking.
def row_canvas_transform(rows):
    base = {
        "GX_GUI_TEMPLATE_FORCE": "GUITESTER",
        "GX_SHOT_READY_FRAMES": "60",
    }
    frames, shot_frame = 40, 30
    ox, oy, sx, sy, angle = -50.0, 40.0, 1.2, 0.8, 25.0
    spec = "2,-50,40,1.2,0.8,25"

    def screen_point(buffer, width, height):
        cx = ox + width * 0.5
        cy = oy + height * 0.5
        rx = buffer[0] - width * 0.5
        ry = buffer[1] - height * 0.5
        ux = rx * sx
        uy = ry * sy
        a = math.radians(angle)
        cos_a = math.cos(a)
        sin_a = math.sin(a)
        return (cx + ux * cos_a - uy * sin_a,
                cy + ux * sin_a + uy * cos_a)

    try:
        with tempfile.TemporaryDirectory(prefix="gx354_transform_") as tmp:
            root = Path(tmp)
            identity_img, identity_log = trace_run_shot(
                "--title", base, frames, shot_frame, root / "identity")
            transform_img, transform_log = trace_run_shot(
                "--title",
                {**base, "GX_GUI_TEST_CANVAS_TRANSFORM": spec},
                frames, shot_frame, root / "transformed")
            if identity_img.shape != transform_img.shape:
                return False, "canvas transform screenshot extent mismatch"
            for label, log in (("identity", identity_log),
                               ("transformed", transform_log)):
                if "AI_SCREENSHOT: capturing at frame 30 (" not in log:
                    return False, f"{label}: capture frame not pinned to 30"

            width, height = int(transform_img.shape[1]), int(
                transform_img.shape[0])
            grid_x = width / 8.0
            grid_y = height / 8.0
            green_buffer = (3.25 * grid_x, 0.9 * grid_y)
            blue_buffer = (5.25 * grid_x, 0.9 * grid_y)
            blue_edge = (5.85 * grid_x, 0.9 * grid_y)
            elements = parse_elements(identity_log)
            plain = find_named(elements, "plain", canvas=2)
            checkbox = find_prefix(elements, "[ ]", canvas=2)
            if not plain or not checkbox:
                return False, "canvas transform CSS/checkbox targets missing"
            plain_buffer = (float(center(plain)[0]),
                            float(center(plain)[1]))
            checkbox_buffer = center(checkbox)
            checkbox_label = checkbox["text"].strip()
            checked_label = checkbox_label.replace("[ ]", "[X]", 1)
            if checked_label == checkbox_label:
                return False, "canvas transform checkbox label format drifted"
            if (abs(checkbox_buffer[0] - 4.75 * grid_x) > 2.0
                    or abs(checkbox_buffer[1] - 5.2 * grid_y) > 2.0):
                return False, "canvas transform checkbox geometry drifted"
            sample_points = (
                ("green block", green_buffer, (0, 255, 0)),
                ("blue block", blue_buffer, (0, 0, 255)),
                ("blue edge", blue_edge, (0, 0, 255)),
                ("plain swatch", plain_buffer, (0, 150, 220)),
            )

            def patch(image, point):
                px, py = int(round(point[0])), int(round(point[1]))
                if not (px - 4 >= 0 and px + 4 < image.shape[1]
                        and py - 4 >= 0 and py + 4 < image.shape[0]):
                    raise ValueError(f"canvas transform sample out of bounds {point}")
                result = image[py - 4:py + 5, px - 4:px + 5].astype(np.float32)
                if result.shape != (9, 9, 3):
                    raise ValueError(f"canvas transform patch shape {result.shape}")
                return result

            def color_ok(image, point, expected):
                mean = patch(image, point).reshape(-1, 3).mean(axis=0)
                ok = all(abs(float(mean[i]) - float(expected[i])) < 4.0
                         for i in range(3))
                return ok, mean

            for label, point, expected in sample_points:
                ok, mean = color_ok(identity_img, point, expected)
                if not ok:
                    return False, (f"identity: {label} wrong at "
                                   f"{point}: {mean.astype(int).tolist()}")
            for label, point, expected in sample_points:
                moved = screen_point(point, width, height)
                ok, mean = color_ok(transform_img, moved, expected)
                if not ok:
                    return False, (f"transformed {label} missing at "
                                   f"({moved[0]:.1f},{moved[1]:.1f}): "
                                   f"{mean.astype(int).tolist()}")
                old_ok, old_mean = color_ok(transform_img, point, expected)
                if old_ok:
                    return False, (f"transformed {label} still matched at old "
                                   f"sample position {point}: "
                                   f"{old_mean.astype(int).tolist()}")

            for label, invalid_spec in (
                    ("zero-scale", "2,-50,40,0,0.8,25"),
                    ("trailing-junk", "2,-50,40,1.2,0.8,25junk"),
                    ("overflow-index",
                     "4294967298,-50,40,1.2,0.8,25"),
                    ("nonfinite-scale", "2,-50,40,nan,0.8,25")):
                invalid_img, invalid_log = trace_run_shot(
                    "--title",
                    {**base, "GX_GUI_TEST_CANVAS_TRANSFORM": invalid_spec},
                    frames, shot_frame, root / f"invalid-{label}")
                if "AI_SCREENSHOT: capturing at frame 30 (" not in invalid_log:
                    return False, (f"invalid {label} transform capture not "
                                   f"pinned to 30")
                if invalid_img.shape != identity_img.shape:
                    return False, f"invalid {label} transform extent mismatch"
                invalid_delta = float(np.abs(
                    identity_img.astype(np.float32)
                    - invalid_img.astype(np.float32)).mean())
                if invalid_delta > 0.75:
                    return False, (f"invalid {label} transform altered frame "
                                   f"(mean delta {invalid_delta:.3f})")

            moved_checkbox = screen_point(
                (4.94 * grid_x, float(checkbox_buffer[1])), width, height)
            transformed_base = {
                **base,
                "GX_GUI_TEST_CANVAS_TRANSFORM": spec,
            }
            old_then_moved = ";".join((
                click_point(1.0, checkbox_buffer[0], checkbox_buffer[1]),
                click_point(2.0, moved_checkbox[0], moved_checkbox[1]),
            ))
            click_cases = (
                ("identity",
                 {**base, "GX_AI_INPUT": click_point(
                     1.0, checkbox_buffer[0], checkbox_buffer[1])},
                 True, 1, frames_for(1.4)),
                ("transformed-mapped",
                 {**transformed_base, "GX_AI_INPUT": click_point(
                     1.0, moved_checkbox[0], moved_checkbox[1])},
                 True, 1, frames_for(1.4)),
                ("old-position",
                 {**transformed_base, "GX_AI_INPUT": click_point(
                     1.0, checkbox_buffer[0], checkbox_buffer[1])},
                 False, 0, frames_for(1.4)),
                ("old-then-mapped",
                 {**transformed_base, "GX_AI_INPUT": old_then_moved},
                 True, 1, frames_for(2.3)),
            )
            for (label, environment, should_toggle, expected_clicks,
                    frames) in click_cases:
                code, log = trace_run("--title", environment, frames)
                if code != 0:
                    return False, (f"canvas transform {label} click "
                                   f"exited {code}")
                checkbox_trace = [
                    element for element in parse_elements(log)
                    if element["canvas"] == checkbox["canvas"]
                    and element["element"] == checkbox["element"]]
                if (not checkbox_trace
                        or checkbox_trace[0]["text"].strip() != checkbox_label):
                    return False, (f"canvas transform {label} click missing "
                                   f"initial unchecked checkbox trace")
                if checkbox_trace[-1]["text"].strip() != (
                        checked_label if should_toggle else checkbox_label):
                    return False, (f"canvas transform {label} click wrong "
                                   f"final checkbox state "
                                   f"{checkbox_trace[-1]['text'].strip()!r}")
                checkbox_clicks = [
                    event for event in parse_events(log)
                    if event["type"] == "click"
                    and event["canvas"] == checkbox["canvas"]
                    and event["element"] == checkbox["element"]]
                details = [event["detail"] for event in checkbox_clicks]
                if (len(checkbox_clicks) != expected_clicks
                        or any(detail != checkbox_label
                               for detail in details)):
                    return False, (f"canvas transform {label} click wrong "
                                   f"checkbox events "
                                   f"{len(checkbox_clicks)} != "
                                   f"{expected_clicks} details={details!r}")
    except (RuntimeError, ValueError) as error:
        return False, str(error)
    return True, ("canvas offset/nonuniform scale/rotation composite matches "
                  "mapped colors; transformed click toggles, old point no "
                  "longer toggles, invalid transforms ignored")


#ai: idea=GX-I355 — batch shape elements must flush queued native backgrounds and draw unculled.
def row_shape_paint(rows):
    base = {
        "GX_GUI_TEMPLATE_FORCE": "GUITESTER",
        "GX_SHOT_READY_FRAMES": "60",
    }
    frames, shot_frame = 40, 30
    try:
        with tempfile.TemporaryDirectory(prefix="gx355_shape_") as tmp:
            root = Path(tmp)
            on_img, on_log = trace_run_shot(
                "--title", base, frames, shot_frame, root / "shapes")
            off_img, off_log = trace_run_shot(
                "--title", {**base, "GX_GUI_TEST_SHAPES_OFF": "1"},
                frames, shot_frame, root / "shapes-off")
            invalid_img, invalid_log = trace_run_shot(
                "--title", {**base, "GX_GUI_TEST_SHAPES_OFF": "2"},
                frames, shot_frame, root / "shapes-invalid")
            for label, log in (("default", on_log), ("shape-off", off_log),
                               ("invalid", invalid_log)):
                if "AI_SCREENSHOT: capturing at frame 30 (" not in log:
                    return False, f"shape paint {label}: capture frame not pinned to 30"
            if (off_img.shape != on_img.shape
                    or invalid_img.shape != on_img.shape):
                return False, "shape paint screenshot extent mismatch"

            width, height = int(on_img.shape[1]), int(on_img.shape[0])
            grid_x = width / 8.0
            grid_y = height / 8.0
            rx = 4.5 * grid_x
            ry = 3.5 * grid_y
            rw = 3.0 * grid_x
            rh = 0.5 * grid_y

            def patch(image, point):
                px, py = int(round(point[0])), int(round(point[1]))
                if not (px - 4 >= 0 and px + 4 < image.shape[1]
                        and py - 4 >= 0 and py + 4 < image.shape[0]):
                    raise ValueError(f"shape paint sample out of bounds {point}")
                result = image[py - 4:py + 5, px - 4:px + 5].astype(np.float32)
                if result.shape != (9, 9, 3):
                    raise ValueError(f"shape paint patch shape {result.shape}")
                return result

            def color_ok(image, point, expected):
                mean = patch(image, point).reshape(-1, 3).mean(axis=0)
                ok = all(abs(float(mean[i]) - float(expected[i])) < 4.0
                         for i in range(3))
                return ok, mean

            def count_color(image, box, expected, tolerance):
                x0 = max(0, int(box[0]))
                y0 = max(0, int(box[1]))
                x1 = min(image.shape[1], int(box[2]))
                y1 = min(image.shape[0], int(box[3]))
                if x1 <= x0 or y1 <= y0:
                    raise ValueError(f"shape paint region invalid {box}")
                sub = image[y0:y1, x0:x1].astype(np.float32)
                diff = np.abs(sub - np.asarray(expected, dtype=np.float32)).max(axis=2)
                return int((diff <= tolerance).sum())

            circle_point = (rx + 0.083 * rw, ry + 0.375 * rh)
            triangle_point = (
                (rx + 0.292 * rw + rx + 0.354 * rw + rx + 0.417 * rw) / 3.0,
                (ry + 0.667 * rh + ry + 0.25 * rh + ry + 0.75 * rh) / 3.0)
            line_box = (rx + 0.125 * rw - 4.0, ry + 0.583 * rh - 4.0,
                        rx + 0.25 * rw + 4.0, ry + 0.75 * rh + 4.0)
            point_xy = (rx + 0.479 * rw, ry + 0.667 * rh)
            point_box = (point_xy[0] - 4.0, point_xy[1] - 4.0,
                         point_xy[0] + 4.0, point_xy[1] + 4.0)
            bezier_box = (rx + 0.5 * rw, ry, 6.2 * grid_x, ry + rh)
            patch_checks = (
                ("circle", circle_point, (255, 200, 0)),
                ("triangle", triangle_point, (200, 50, 200)),
            )
            region_checks = (
                ("line", line_box, (0, 200, 255), 30.0, 20),
                ("point", point_box, (255, 0, 0), 60.0, 1),
                ("bezier", bezier_box, (0, 255, 0), 60.0, 10),
            )
            for label, image in (("default", on_img),
                                 ("invalid", invalid_img)):
                for name, point, expected in patch_checks:
                    ok_color, mean = color_ok(image, point, expected)
                    if not ok_color:
                        return False, (f"{label} {name} patch missing expected "
                                       f"color: {mean.astype(int).tolist()}")
                for name, box, expected, tolerance, minimum in region_checks:
                    count = count_color(image, box, expected, tolerance)
                    if count < minimum:
                        return False, (f"{label} {name} pixels missing "
                                       f"({count} < {minimum})")
            for name, point, expected in patch_checks:
                off_color, off_mean = color_ok(off_img, point, expected)
                if off_color:
                    return False, (f"shape-off control still painted {name}: "
                                   f"{off_mean.astype(int).tolist()}")
                off_bg, off_bg_mean = color_ok(off_img, point, (40, 40, 40))
                if not off_bg:
                    return False, (f"shape-off control missing authored {name} "
                                   f"background: "
                                   f"{off_bg_mean.astype(int).tolist()}")
            for name, box, expected, tolerance, minimum in region_checks:
                count_off = count_color(off_img, box, expected, tolerance)
                if count_off > 0:
                    return False, (f"shape-off control still painted {name} "
                                   f"({count_off} pixels)")

            invalid_delta = float(np.abs(
                on_img.astype(np.float32)
                - invalid_img.astype(np.float32)).mean())
            if invalid_delta > 0.75:
                return False, (f"invalid shape-off probe changed default frame "
                               f"(mean delta {invalid_delta:.3f})")
    except (RuntimeError, ValueError) as error:
        return False, str(error)
    return True, ("circle/triangle patches and line/point/bezier samples "
                  "painted; shape-off control absent; invalid probe matches "
                  "default")


#ai: idea=GX-I356 — visible shape/model elements must occlude clicks and paint over lower controls.
def row_occlusion_picking(rows):
    base = {
        "GX_GUI_TEMPLATE_FORCE": "GUITESTER",
        "GX_SHOT_READY_FRAMES": "60",
    }
    frames, shot_frame = 40, 30
    try:
        with tempfile.TemporaryDirectory(prefix="gx356_occ_") as tmp:
            root = Path(tmp)
            shots = {}
            for name, override in (
                    ("baseline", {}),
                    ("invalid", {"GX_GUI_TEST_OCCLUSION": "bogus"}),
                    ("shape", {"GX_GUI_TEST_OCCLUSION": "shape"}),
                    ("shape-hidden", {"GX_GUI_TEST_OCCLUSION": "shape-hidden"}),
                    ("model", {"GX_GUI_TEST_OCCLUSION": "model"}),
                    ("model-hidden", {"GX_GUI_TEST_OCCLUSION": "model-hidden"})):
                img, log = trace_run_shot(
                    "--title", {**base, **override},
                    frames, shot_frame, root / name)
                if "AI_SCREENSHOT: capturing at frame 30 (" not in log:
                    return False, (f"occlusion {name}: capture frame not "
                                   f"pinned to 30")
                shots[name] = img
            extent = shots["baseline"].shape
            for name, img in shots.items():
                if img.shape != extent:
                    return False, f"occlusion {name}: screenshot extent mismatch"

            width, height = int(extent[1]), int(extent[0])
            grid_x = width / 8.0
            grid_y = height / 8.0
            rx = 0.5 * grid_x
            ry = 0.5 * grid_y
            rw = 3.0 * grid_x
            rh = 0.6 * grid_y
            center_point = (rx + 0.5 * rw, ry + 0.5 * rh)
            fill_point = (rx + 0.25 * rw, ry + 0.5 * rh)

            def patch(image, point):
                px, py = int(round(point[0])), int(round(point[1]))
                if not (px - 4 >= 0 and px + 4 < image.shape[1]
                        and py - 4 >= 0 and py + 4 < image.shape[0]):
                    raise ValueError(f"occlusion sample out of bounds {point}")
                result = image[py - 4:py + 5, px - 4:px + 5].astype(np.float32)
                if result.shape != (9, 9, 3):
                    raise ValueError(f"occlusion patch shape {result.shape}")
                return result

            def color_ok(image, point, expected):
                mean = patch(image, point).reshape(-1, 3).mean(axis=0)
                ok = all(abs(float(mean[i]) - float(expected[i])) < 4.0
                         for i in range(3))
                return ok, mean

            def button_ok(image, point):
                mean = patch(image, point).reshape(-1, 3).mean(axis=0)
                ok = (float(mean[0]) < 40.0
                      and 65.0 < float(mean[1]) < 160.0
                      and float(mean[2]) > 110.0)
                return ok, mean

            def patch_count(image, point, expected, tolerance=4.0):
                colors = patch(image, point).reshape(-1, 3)
                diff = np.abs(
                    colors - np.asarray(expected, dtype=np.float32)).max(axis=1)
                return int((diff <= tolerance).sum())

            invalid_delta = float(np.abs(
                shots["baseline"].astype(np.float32)
                - shots["invalid"].astype(np.float32)).mean())
            if invalid_delta > 0.75:
                return False, (f"invalid occlusion probe changed default frame "
                               f"(mean delta {invalid_delta:.3f})")

            ok, mean = color_ok(shots["shape"], center_point, (255, 200, 0))
            if not ok:
                return False, (f"shape visible center missing yellow: "
                               f"{mean.astype(int).tolist()}")
            ok, mean = color_ok(shots["shape"], fill_point, (40, 40, 40))
            if not ok:
                return False, (f"shape visible background wrong: "
                               f"{mean.astype(int).tolist()}")
            if patch_count(shots["shape-hidden"], center_point, (255, 200, 0)) != 0:
                return False, "shape-hidden still shows yellow shape paint"
            ok, mean = button_ok(shots["shape-hidden"], fill_point)
            if not ok:
                return False, (f"shape-hidden button fill missing: "
                               f"{mean.astype(int).tolist()}")

            ok, mean = color_ok(shots["model"], center_point, (204, 204, 204))
            if not ok:
                return False, (f"model visible center missing cube pixels: "
                               f"{mean.astype(int).tolist()}")
            ok, mean = color_ok(shots["model"], fill_point, (10, 20, 40))
            if not ok:
                return False, (f"model visible background wrong: "
                               f"{mean.astype(int).tolist()}")
            if patch_count(shots["model-hidden"], center_point, (204, 204, 204)) != 0:
                return False, "model-hidden still shows cube pixels"
            ok, mean = button_ok(shots["model-hidden"], fill_point)
            if not ok:
                return False, (f"model-hidden button fill missing: "
                               f"{mean.astype(int).tolist()}")

            for mode, label, should_click, want_visible, want_disabled in (
                    ("shape", "OCC-SHAPE-BTN", False, 1, 0),
                    ("shape-hidden", "OCC-SHAPE-BTN", True, 0, 0),
                    ("shape-disabled", "OCC-SHAPE-BTN", True, 1, 1),
                    ("model", "OCC-MODEL-BTN", False, 1, 0),
                    ("model-hidden", "OCC-MODEL-BTN", True, 0, 0),
                    ("model-disabled", "OCC-MODEL-BTN", True, 1, 1)):
                code, log = trace_run(
                    "--title",
                    {**base, "GX_GUI_TEST_OCCLUSION": mode,
                     "GX_AI_INPUT": click_point(
                         1.0, center_point[0], center_point[1])},
                    frames_for(1.4))
                if code != 0:
                    return False, f"occlusion {mode} click exited {code}"
                elements = parse_elements(log)
                button = next((
                    item for item in elements
                    if item["canvas"] == 2 and item["visible"]
                    and item["clickable"] and not item["disabled"]
                    and item["text"].strip() == label),
                    None)
                if not button:
                    return False, f"occlusion {mode}: probe button missing"
                top = next((
                    item for item in elements
                    if item["canvas"] == 2
                    and item["element"] != button["element"]
                    and all(abs(a - b) <= 1.0
                            for a, b in zip(item["rect"], button["rect"]))),
                    None)
                if not top:
                    return False, (f"occlusion {mode}: overlapping upper "
                                   f"element missing")
                if (top["visible"] != want_visible
                        or top["disabled"] != want_disabled):
                    return False, (f"occlusion {mode}: upper state "
                                   f"visible={top['visible']} "
                                   f"disabled={top['disabled']} want "
                                   f"{want_visible}/{want_disabled}")
                events = parse_events(log)
                clicks = [event for event in events if event["type"] == "click"]
                if should_click:
                    if (len(clicks) != 1 or clicks[0]["canvas"] != button["canvas"]
                            or clicks[0]["element"] != button["element"]
                            or clicks[0]["detail"] != label):
                        return False, (f"occlusion {mode}: expected one button "
                                       f"click, got {clicks}")
                elif clicks:
                    return False, (f"occlusion {mode}: visible top did not "
                                   f"block clicks: {clicks}")
    except (RuntimeError, ValueError) as error:
        return False, str(error)
    return True, ("shape/model visible pixels paint and block clicks; hidden "
                  "shape/model reveal button and fall back; disabled top "
                  "still falls through; invalid probe matches baseline")


#ai: GX-I345 — native text input dispatch through GX_AI_INPUT and the GUI frame update.
def row_native_text_dispatch(rows):
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "GUITESTER"}, 90)
    if code != 0:
        return False, f"guitester text discovery exited {code}"
    elements = parse_elements(log)
    field = find_named(elements, "tiText", canvas=2)
    header = next((item for item in elements
                   if item["canvas"] == 2 and item["visible"]
                   and item["text"].strip() == "GUI Test Suite"), None)
    if not field or not header:
        return False, "guitester text field/header target missing"
    if not field["clickable"] or not field["focusable"]:
        return False, "guitester text field is not clickable/focusable"
    x, y = center(field)

    def text_commits(run_log):
        return [event["detail"] for event in parse_events(run_log)
                if event["type"] == "text-commit"
                and event["canvas"] == 2
                and event["element"] == field["element"]]

    # Ordinary insertion, commit, Ctrl+A selection, replacement, commit.
    script = (click_actions((1.0, field))
              + ";1.8 key 33;2.0 key 32;2.2 key 72 1;2.4 key 73 1"
              + ";2.9 key 257;3.4 key 65 0 1;3.6 key 88 1;4.0 key 257")
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "GUITESTER", "GX_AI_INPUT": script},
        frames_for(4.3))
    if code != 0:
        return False, f"native text edit run exited {code}"
    commits = text_commits(log)
    if commits != ["Hello! HI", "X"]:
        return False, f"native text commits {commits!r}, expected ['Hello! HI', 'X']"

    # Unfocused printable input must be dropped, not replayed after refocus.
    script = (click_actions((0.8, header))
              + ";1.6 key 33;2.4 move %d %d 200;2.7 click %d %d;3.4 key 257"
              % (x, y, x, y))
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "GUITESTER", "GX_AI_INPUT": script},
        frames_for(3.7))
    if code != 0:
        return False, f"unfocused text discard run exited {code}"
    commits = text_commits(log)
    if commits != ["Hello"]:
        return False, f"unfocused input replayed: commits {commits!r}, expected ['Hello']"
    return True, "native typing commits 'Hello! HI', Ctrl+A replaces with 'X', unfocused input dropped"


#ai: idea=GX-I360 — long text input clips to its field and restores canvas clip.
def row_textinput_clip(rows):
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "GUITESTER"}, 100)
    if code != 0:
        return False, f"textinput clip discovery exited {code}"
    field = find_named(parse_elements(log), "tiText", canvas=2)
    if not field or not field["clickable"] or not field["focusable"]:
        return False, "guitester text input target missing"
    x, y, width, height = field["rect"]
    if width < 40.0 or height < 12.0:
        return False, f"guitester text input too small: {width}x{height}"
    x0 = int(round(x))
    y0 = int(round(y))
    x1 = int(round(x + width))
    y1 = int(round(y + height))
    cx = int(round(x + width * 0.5))
    cy = int(round(y + height * 0.5))
    click = f"0.8 move {cx} {cy} 100; 1.0 click {cx} {cy}"
    typing = click
    t = 1.10
    for _ in range(12):
        typing += f"; {t:.2f} key 87 1"
        t += 0.08
    base = {"GX_GUI_TEMPLATE_FORCE": "GUITESTER",
            "GX_SHOT_READY_FRAMES": "140"}
    try:
        with tempfile.TemporaryDirectory(prefix="gx360_textinput_") as tmp:
            root = Path(tmp)
            focus_img, focus_log = trace_run_shot(
                "--title", {**base, "GX_AI_INPUT": click}, 135, 125,
                root / "focused")
            long_img, long_log = trace_run_shot(
                "--title", {**base, "GX_AI_INPUT": typing}, 135, 125,
                root / "long")
            for label, capture_log in (("focused", focus_log),
                                       ("long", long_log)):
                if "AI_SCREENSHOT: capturing at frame 125 (" not in capture_log:
                    return False, (f"textinput {label} capture not pinned "
                                   f"to 125")
            if focus_img.shape != long_img.shape:
                return False, "textinput focus/long screenshot extent mismatch"
            diff = np.abs(long_img.astype(np.float32)
                          - focus_img.astype(np.float32))
            outside = np.ones(long_img.shape[:2], dtype=bool)
            outside[y0:y1, x0:x1] = False
            outside_max = float(diff[outside].max()) if outside.any() else 0.0
            outside_over = int((diff[outside].sum(axis=1) > 30).sum())
            inside_change = int((diff[~outside].sum(axis=1) > 30).sum())
            caret_x0 = max(x0, x1 - 10)
            caret_x1 = max(caret_x0 + 1, x1 - 4)
            caret = long_img[y0 + 2:y1 - 2, caret_x0:caret_x1].astype(np.int32)
            white_rows = np.all(caret >= 240, axis=2)
            best_run = 0
            for column in range(white_rows.shape[1]):
                run = 0
                for white in white_rows[:, column]:
                    run = run + 1 if white else 0
                    best_run = max(best_run, run)
            if best_run < 16:
                return False, (f"textinput scrolled caret missing at right edge "
                               f"(white run {best_run})")
            if outside_max > 2.0 or outside_over != 0:
                return False, (f"textinput overflow escaped field (outside "
                               f"max {outside_max:.1f}, pixels {outside_over})")
            if inside_change < 40:
                return False, (f"textinput typing did not change clipped field "
                               f"({inside_change} pixels)")
            clip = f"2,{x0},{y0},{x1 - x0},{y1 - y0}"
            clip_img, clip_log = trace_run_shot(
                "--title", {**base, "GX_GUI_TEST_CLIP": clip,
                            "GX_AI_INPUT": typing}, 135, 125, root / "clip")
            enclosing = f"2,400,300,{1024 - 400},{768 - 300}"
            enclosed_img, enclosed_log = trace_run_shot(
                "--title", {**base, "GX_GUI_TEST_CLIP": enclosing,
                            "GX_AI_INPUT": typing}, 135, 125,
                root / "enclosed")
            control_img, control_log = trace_run_shot(
                "--title", {**base, "GX_GUI_TEST_CLIP": "2,64,10,1,1",
                            "GX_AI_INPUT": f"0.8 move {cx} {cy} 100"},
                135, 125, root / "control")
            for label, capture_log in (("clip", clip_log),
                                       ("enclosed", enclosed_log),
                                       ("control", control_log)):
                if "AI_SCREENSHOT: capturing at frame 125 (" not in capture_log:
                    return False, (f"textinput {label} capture not pinned "
                                   f"to 125")
            for label, image in (("clip", clip_img),
                                 ("enclosed", enclosed_img),
                                 ("control", control_img)):
                if image.shape != long_img.shape:
                    return False, (f"textinput {label} screenshot extent "
                                   f"mismatch")
            clip_diff = np.abs(clip_img.astype(np.float32)
                               - control_img.astype(np.float32))
            later = clip_diff[:, 700:]
            later_max = float(later.max()) if later.size else 0.0
            if later_max > 2.0:
                return False, (f"textinput clip leaked later elements outside "
                               f"canvas clip (max {later_max:.1f})")
            inside_mean = float(clip_diff[y0:y1, x0:x1].mean())
            if inside_mean < 5.0:
                return False, (f"textinput clipped field not visible "
                               f"(inside mean {inside_mean:.2f})")
            enclosed_diff = np.abs(enclosed_img.astype(np.float32)
                                   - control_img.astype(np.float32))
            outside_enclosed = np.ones(long_img.shape[:2], dtype=bool)
            outside_enclosed[300:768, 400:1024] = False
            enclosed_max = float(enclosed_diff[outside_enclosed].max())
            if enclosed_max > 2.0:
                return False, (f"textinput enclosing clip leaked outside "
                               f"canvas clip (max {enclosed_max:.1f})")
            glass = long_img[670:710, 900:960]
            glass_target = enclosed_img[670:710, 900:960]
            glass_control = control_img[670:710, 900:960]
            glass_visible = float(np.abs(
                glass.astype(np.float32)
                - glass_control.astype(np.float32)).mean())
            if glass_visible < 5.0:
                return False, (f"textinput reference glass region not visible "
                               f"against tiny clip (delta {glass_visible:.2f})")
            glass_delta = float(np.abs(
                glass.astype(np.float32) - glass_target.astype(np.float32)).mean())
            if glass_delta > 2.0:
                return False, (f"textinput enclosing clip hid later element "
                               f"(glass delta {glass_delta:.2f})")
            sdf_target = enclosed_img[350:430, 820:980]
            sdf_full = long_img[350:430, 820:980]
            sdf_control = control_img[350:430, 820:980]
            sdf_visible = float(np.abs(
                sdf_full.astype(np.float32)
                - sdf_control.astype(np.float32)).mean())
            if sdf_visible < 5.0:
                return False, (f"textinput reference SDF region not visible "
                               f"against tiny clip (delta {sdf_visible:.2f})")
            sdf_delta = float(np.abs(
                sdf_target.astype(np.float32) - sdf_full.astype(np.float32)).mean())
            if sdf_delta > 2.0:
                return False, (f"textinput enclosing clip hid later SDF "
                               f"(delta {sdf_delta:.2f})")
            long_base = {"GX_GUI_TEMPLATE_FORCE": "GUITESTER",
                         "GX_SHOT_READY_FRAMES": "60",
                         "GX_GUI_TEST_TEXT_LONG": "1"}
            partial_clip = (f"2,{x0},{y0},{max(8, (x1 - x0) // 2)},"
                            f"{y1 - y0}")
            partial_img, partial_log = trace_run_shot(
                "--title", {**long_base, "GX_GUI_TEST_CLIP": partial_clip},
                40, 30, root / "partial")
            partial_ref, partial_ref_log = trace_run_shot(
                "--title", {"GX_GUI_TEMPLATE_FORCE": "GUITESTER",
                            "GX_SHOT_READY_FRAMES": "60",
                            "GX_GUI_TEST_CLIP": partial_clip},
                40, 30, root / "partial-default")
            partial_ctrl, partial_ctrl_log = trace_run_shot(
                "--title", {**long_base, "GX_GUI_TEST_CLIP": "2,64,10,1,1"},
                40, 30, root / "partial-control")
            for label, capture_log in (("partial", partial_log),
                                       ("partial-default", partial_ref_log),
                                       ("partial-control", partial_ctrl_log)):
                if "AI_SCREENSHOT: capturing at frame 30 (" not in capture_log:
                    return False, (f"textinput {label} capture not pinned "
                                   f"to 30")
            if (partial_img.shape != long_img.shape
                    or partial_ref.shape != long_img.shape
                    or partial_ctrl.shape != long_img.shape):
                return False, "textinput partial clip extent mismatch"
            partial_diff = np.abs(partial_img.astype(np.float32)
                                  - partial_ctrl.astype(np.float32))
            partial_x1 = min(x1, x0 + max(8, (x1 - x0) // 2))
            outside_partial = np.ones(long_img.shape[:2], dtype=bool)
            outside_partial[y0:y1, x0:partial_x1] = False
            partial_max = float(partial_diff[outside_partial].max())
            if partial_max > 2.0:
                return False, (f"textinput partial clip escaped intersection "
                               f"(max {partial_max:.1f})")
            partial_inside = float(partial_diff[y0:y1, x0:partial_x1].mean())
            if partial_inside < 5.0:
                return False, (f"textinput partial clip field invisible "
                               f"(inside mean {partial_inside:.2f})")
            partial_text_diff = np.abs(
                partial_img[y0:y1, x0:partial_x1].astype(np.float32)
                - partial_ref[y0:y1, x0:partial_x1].astype(np.float32))
            partial_text_pixels = int(
                (partial_text_diff.sum(axis=2) > 30).sum())
            if partial_text_pixels < 20:
                return False, (f"textinput long probe produced no glyph-level "
                               f"difference ({partial_text_pixels} pixels)")
            default_img, default_log = trace_run_shot(
                "--title", {"GX_GUI_TEMPLATE_FORCE": "GUITESTER",
                            "GX_SHOT_READY_FRAMES": "60"},
                40, 30, root / "default")
            invalid_img, invalid_log = trace_run_shot(
                "--title", {**long_base, "GX_GUI_TEST_TEXT_LONG": "2"},
                40, 30, root / "invalid-long")
            for label, capture_log in (("default", default_log),
                                       ("invalid-long", invalid_log)):
                if "AI_SCREENSHOT: capturing at frame 30 (" not in capture_log:
                    return False, (f"textinput {label} capture not pinned "
                                   f"to 30")
            if default_img.shape != long_img.shape or invalid_img.shape != long_img.shape:
                return False, "textinput default/invalid extent mismatch"
            invalid_roi_diff = np.abs(
                default_img[y0:y1, x0:x1].astype(np.float32)
                - invalid_img[y0:y1, x0:x1].astype(np.float32))
            invalid_roi_mean = float(invalid_roi_diff.mean())
            invalid_roi_max = float(invalid_roi_diff.max())
            if invalid_roi_mean > 0.75 or invalid_roi_max > 2.0:
                return False, (f"textinput invalid long probe altered field "
                               f"(mean {invalid_roi_mean:.3f}, max "
                               f"{invalid_roi_max:.1f})")
    except ValueError as error:
        return False, str(error)
    return True, (f"text input clips to {int(width)}x{int(height)} field, "
                  f"scrolls caret (run {best_run}), restores enclosing canvas "
                  f"clip (outside {outside_max:.1f}, inside {inside_change} px, "
                  f"clip inside {inside_mean:.1f}, partial {partial_inside:.1f})")




#ai: idea=GX-I361 — pointer clicks and drags position the text-input caret with scroll-aware mapping.
def row_textinput_caret(rows):
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "GUITESTER"}, 90)
    if code != 0:
        return False, f"textinput caret discovery exited {code}"
    field = find_named(parse_elements(log), "tiText", canvas=2)
    if not field or not field["clickable"] or not field["focusable"]:
        return False, "guitester text input target missing"
    x, y, width, height = field["rect"]
    if width < 40.0 or height < 12.0:
        return False, f"guitester text input too small: {width}x{height}"
    cy = int(round(y + height * 0.5))

    def at(dx):
        return int(round(x + dx * width / 115.0))

    def check(label, script, expected, frames, extra=None):
        env = {"GX_GUI_TEMPLATE_FORCE": "GUITESTER", "GX_AI_INPUT": script}
        if extra:
            env.update(extra)
        run_code, run_log = trace_run("--title", env, frames)
        if run_code != 0:
            return False, f"textinput caret {label} run exited {run_code}"
        got = [event["detail"] for event in parse_events(run_log)
               if event["type"] == "text-commit"
               and event["canvas"] == 2
               and event["element"] == field["element"]]
        if got != expected:
            return False, (f"textinput caret {label} commits {got!r}, "
                           f"expected {expected!r}")
        return True, ""

    click_script = (
        f"1.0 move {at(12)} {cy} 100; 1.2 click {at(12)} {cy}; "
        f"1.8 key 88 1; 2.1 key 257; "
        f"2.5 move {at(4)} {cy} 100; 2.7 click {at(4)} {cy}; "
        f"3.3 key 65 1; 3.6 key 257; "
        f"4.0 move {at(107)} {cy} 100; 4.2 click {at(107)} {cy}; "
        f"4.8 key 89 1; 5.1 key 257")
    ok, message = check("click placement", click_script,
                        ["HXello", "AHXello", "AHXelloY"], frames_for(5.2))
    if not ok:
        return False, message
    for label, start_dx, end_dx, duration, key, expected in (
        ("drag left-to-right release", 4, 49, 180, 81, ["Q"]),
        ("drag right-to-left", 107, 4, 300, 90, ["Z"]),
        ("drag partial", 4, 29, 300, 90, ["Zlo"]),
    ):
        drag_script = (f"1.0 drag {at(start_dx)} {cy} {at(end_dx)} {cy} "
                       f"{duration} LMB; 1.8 key {key} 1; 2.1 key 257")
        ok, message = check(label, drag_script, expected, frames_for(2.2))
        if not ok:
            return False, message
    scroll_script = (
        f"0.8 move {at(100)} {cy} 100; 1.0 click {at(100)} {cy}; "
        f"1.5 key 269; "
        f"2.0 drag {at(4)} {cy} {at(107)} {cy} 300 LMB; "
        f"2.8 key 259; 3.1 key 257")
    ok, message = check("scroll-aware drag", scroll_script,
                        ["Long field value clips"], frames_for(3.2),
                        {"GX_GUI_TEST_TEXT_LONG": "1"})
    if not ok:
        return False, message
    shrink_script = (
        f"0.8 move {at(100)} {cy} 100; 1.0 click {at(100)} {cy}; "
        f"1.4 key 269; "
        f"1.7 key 259 0 1; 1.95 key 259 0 1; 2.2 key 259 0 1; "
        f"2.45 key 259 0 1; 2.7 key 259 0 1; "
        f"3.1 move {at(4)} {cy} 100; 3.3 click {at(4)} {cy}; "
        f"3.8 key 88 1; 4.1 key 257")
    ok, message = check("scroll clamp after shrink", shrink_script,
                        ["XLong "], frames_for(4.2),
                        {"GX_GUI_TEST_TEXT_LONG": "1"})
    if not ok:
        return False, message
    edge_script = (
        f"0.8 move {at(100)} {cy} 100; 1.0 click {at(100)} {cy}; "
        f"1.4 key 269; 1.8 move {at(1)} {cy} 100; 2.0 click {at(1)} {cy}; "
        f"2.6 key 259; 2.9 key 257")
    ok, message = check("scroll edge click", edge_script,
                        ["Long field value clis inside it"], frames_for(3.0),
                        {"GX_GUI_TEST_TEXT_LONG": "1"})
    if not ok:
        return False, message
    return True, ("pointer clicks place caret at interior/start/end, drags "
                  "select both directions and partial text, scrolled edge "
                  "clicks stay stationary, scrolled suffix drag uses the "
                  "visible scroll offset, and shrinking clamps the view so "
                  "text stays visible")


#ai: idea=GX-I363 — measured UTF-8-safe ellipsis renders expected fitted text inside rects.
def row_text_ellipsis(rows):
    base = {"GX_GUI_TEMPLATE_FORCE": "GUITESTER"}
    specs = (
        ("single", "text-ellipsis-single", "text-ellipsis-single-ref", 0, 1),
        ("wrapped", "text-ellipsis-wrapped", "text-ellipsis-wrapped-ref", 1, 3),
        ("hardline", "text-ellipsis-hardline", "text-ellipsis-hardline-ref", 0, 2),
    )
    names = [name for spec in specs for name in spec[1:3]]
    code, default_log = trace_run("--title", base, 90)
    if code != 0:
        return False, f"text ellipsis discovery exited {code}"
    default_elements = [element for element in parse_elements(default_log)
                        if element["canvas"] == 2]
    if any(find_named(default_elements, name, canvas=2) for name in names):
        return False, "text ellipsis probes present without env"
    code, probe_log = trace_run(
        "--title", {**base, "GX_GUI_TEST_TEXT_ELLIPSIS": "1"}, 90)
    if code != 0:
        return False, f"text ellipsis probe exited {code}"
    probe_elements = [element for element in parse_elements(probe_log)
                      if element["canvas"] == 2]
    probes = {}
    notes = []
    for label, probe_name, ref_name, expect_wrap, min_lines in specs:
        probe = find_named(probe_elements, probe_name, canvas=2)
        ref = find_named(probe_elements, ref_name, canvas=2)
        if not probe or not ref:
            return False, f"text ellipsis {label} probe/reference missing"
        if label == "single":
            wanted = ("WWWWWW", "\u4f60\u597d", "iii")
            if not all(part in probe["text"] for part in wanted):
                return False, (f"text ellipsis single probe text unexpected "
                               f"{probe['text']!r}")
        elif label == "wrapped":
            if "WWWW" not in probe["text"]:
                return False, f"text ellipsis wrapped probe text {probe['text']!r}"
        else:
            if "fit first" not in probe["text"] or "WWWW" not in probe["text"]:
                return False, f"text ellipsis hardline probe text {probe['text']!r}"
        width = probe["rect"][2]
        height = probe["rect"][3]
        fit_w, fit_h = probe["textfit"]
        if width <= 0.0 or height <= 0.0:
            return False, f"text ellipsis {label} rect too small {width}x{height}"
        if probe["wraps"] != expect_wrap:
            return False, (f"text ellipsis {label} wraps={probe['wraps']}, "
                           f"expected {expect_wrap}")
        if probe["truncated"] != 1:
            return False, f"text ellipsis {label} not truncated"
        if probe["overflow"] != 0:
            return False, f"text ellipsis {label} overflowed its rect"
        if fit_w <= 0.0 or fit_w > width + 1.0:
            return False, (f"text ellipsis {label} fit width {fit_w:.1f} "
                           f"outside rect {width:.1f}")
        if fit_w < width * 0.5:
            return False, (f"text ellipsis {label} fit width {fit_w:.1f} "
                           f"left too much of rect {width:.1f} unused")
        if fit_h <= 0.0 or fit_h > height + 1.0:
            return False, (f"text ellipsis {label} fit height {fit_h:.1f} "
                           f"outside rect {height:.1f}")
        if (abs(ref["rect"][2] - width) > 0.01
                or abs(ref["rect"][3] - height) > 0.01):
            return False, f"text ellipsis {label} reference rect mismatch"
        if ref["truncated"] != 0 or ref["overflow"] != 0:
            return False, f"text ellipsis {label} reference unexpectedly clipped"
        ref_w, ref_h = ref["textfit"]
        if ref_w <= 0.0 or ref_w > width + 1.0 or ref_h <= 0.0 or ref_h > height + 1.0:
            return False, (f"text ellipsis {label} reference fit "
                           f"{ref_w:.1f}x{ref_h:.1f} outside {width:.1f}x{height:.1f}")
        probes[label] = (probe, ref, min_lines)
        notes.append(f"{label} fit={fit_w:.1f}/{width:.1f}")

    def element_signature(elements):
        keys = ("element", "name", "text", "rect", "visible", "disabled",
                "clickable", "focusable", "textfit", "wraps", "truncated",
                "overflow", "shrink")
        return [tuple(element[key] for key in keys) for element in elements]

    code, invalid_log = trace_run(
        "--title", {**base, "GX_GUI_TEST_TEXT_ELLIPSIS": "2"}, 90)
    if code != 0:
        return False, f"text ellipsis invalid probe exited {code}"
    invalid_elements = [element for element in parse_elements(invalid_log)
                        if element["canvas"] == 2]
    if any(find_named(invalid_elements, name, canvas=2) for name in names):
        return False, "text ellipsis invalid env enabled probes"
    if element_signature(invalid_elements) != element_signature(default_elements):
        return False, "text ellipsis invalid env changed element trace"

    def crop(image, rect):
        x, y, width, height = rect
        if (x < 0.0 or y < 0.0
                or x + width > image.shape[1] + 0.001
                or y + height > image.shape[0] + 0.001):
            return None, None
        x0 = int(math.floor(x))
        y0 = int(math.floor(y))
        x1 = int(math.floor(x + width))
        y1 = int(math.floor(y + height))
        if x1 <= x0 or y1 <= y0:
            return None, None
        return image[y0:y1, x0:x1].astype(np.float32), (x0, y0, x1, y1)

    def white_row_runs(pixels):
        rows = np.all(pixels >= 180.0, axis=2).sum(axis=1) > 5
        runs = 0
        inside = False
        for value in rows:
            if value and not inside:
                runs += 1
                inside = True
            elif not value:
                inside = False
        return runs

    try:
        with tempfile.TemporaryDirectory(prefix="gx363_ellipsis_") as tmp:
            root = Path(tmp)

            def capture(extra, directory):
                return trace_run_shot(
                    "--title", {**base, "GX_SHOT_READY_FRAMES": "60", **extra},
                    40, 30, directory)

            default_img, default_cap_log = capture({}, root / "default")
            probe_img, probe_cap_log = capture(
                {"GX_GUI_TEST_TEXT_ELLIPSIS": "1"}, root / "probe")
            invalid_img, invalid_cap_log = capture(
                {"GX_GUI_TEST_TEXT_ELLIPSIS": "2"}, root / "invalid")
            for label, capture_log in (("default", default_cap_log),
                                       ("probe", probe_cap_log),
                                       ("invalid", invalid_cap_log)):
                if "AI_SCREENSHOT: capturing at frame 30 (" not in capture_log:
                    return False, (f"text ellipsis {label} capture not pinned "
                                   f"to 30")
            if (probe_img.shape != default_img.shape
                    or invalid_img.shape != default_img.shape):
                return False, "text ellipsis screenshot extent mismatch"
            invalid_diff = np.abs(invalid_img.astype(np.float32)
                                  - default_img.astype(np.float32))
            invalid_mean = float(invalid_diff.mean())
            invalid_max = float(invalid_diff.max())
            if invalid_mean > 0.75 or invalid_max > 2.0:
                return False, (f"text ellipsis invalid env altered pixels "
                               f"(mean {invalid_mean:.3f}, max {invalid_max:.1f})")
            diff = np.abs(probe_img.astype(np.float32)
                          - default_img.astype(np.float32))
            outside = np.ones(diff.shape[:2], dtype=bool)
            for label, (probe, ref, min_lines) in probes.items():
                probe_pixels, probe_box = crop(probe_img, probe["rect"])
                default_pixels, _ = crop(default_img, probe["rect"])
                ref_pixels, ref_box = crop(probe_img, ref["rect"])
                if probe_pixels is None or ref_pixels is None:
                    return False, f"text ellipsis {label} rect outside image"
                if probe_pixels.shape != ref_pixels.shape:
                    return False, f"text ellipsis {label} reference crop mismatch"
                if (probe_pixels.shape != default_pixels.shape
                        or probe_pixels.size == 0):
                    return False, f"text ellipsis {label} probe crop empty"
                changed = int((np.abs(probe_pixels - default_pixels).sum(axis=2)
                               > 30).sum())
                if changed < 20:
                    return False, (f"text ellipsis {label} probe drew no glyphs "
                                   f"({changed} px)")
                white = int(np.all(probe_pixels >= 180.0, axis=2).sum())
                if white < 20:
                    return False, (f"text ellipsis {label} probe glyph pixels "
                                   f"missing ({white} px)")
                runs = white_row_runs(probe_pixels)
                if runs < min_lines:
                    return False, (f"text ellipsis {label} rendered {runs} white "
                                   f"row runs, expected {min_lines}")
                pair_diff = np.abs(probe_pixels - ref_pixels)
                pair_max = float(pair_diff.max())
                if pair_max > 2.0:
                    return False, (f"text ellipsis {label} rendered text differs "
                                   f"from expected reference (max {pair_max:.1f})")
                for box in (probe_box, ref_box):
                    x0, y0, x1, y1 = box
                    outside[y0:y1, x0:x1] = False
                notes.append(f"{label} {white}w/{runs}r/{pair_max:.1f}")
            outside_max = float(diff[outside].max()) if outside.any() else 0.0
            if outside_max > 2.0:
                return False, (f"text ellipsis probe pixels escaped rects "
                               f"(max {outside_max:.1f})")
    except ValueError as error:
        return False, str(error)
    return True, ("measured ellipsis matches expected single/wrapped/hardline "
                  "renders: " + ", ".join(notes))


def row_guitester_checkbox(rows):
    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "GUITESTER"}, 90)
    if code != 0:
        return False, f"guitester discovery exited {code}"
    checkbox = find_prefix(parse_elements(log), "[", canvas=2)
    if not checkbox:
        return False, "guitester checkbox target missing"
    before = checkbox["text"].strip()
    script = click_actions((1.0, checkbox))
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "GUITESTER", "GX_AI_INPUT": script},
                          frames_for(1.4))
    events = parse_events(log)
    elements = parse_elements(log)
    toggled = any(element["canvas"] == 2 and element["text"].strip().startswith("[X]")
                  for element in elements)
    rebuilt = any(build["index"] == 2 for build in parse_builds(log))
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": before},
    ]) and rebuilt and toggled
    return ok, f"checkbox '{before}' click rebuilds as checked"


#ai: GX-I304 — clipped canvas regions stay unpainted and unpickable in flat and SDF modes.
def row_clip_picking_sdf(rows):
    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "GUITESTER"}, 90)
    if code != 0:
        return False, f"clip discovery exited {code}"
    checkbox = find_prefix(parse_elements(log), "[", canvas=2)
    if not checkbox:
        return False, "guitester checkbox target missing"
    x, y, width, height = checkbox["rect"]
    if width < 8.0 or height < 4.0:
        return False, f"checkbox target too small: {width}x{height}"
    cx = int(round(x))
    cy = int(round(y))
    cw = max(4, int(width * 0.5))
    ch = max(2, int(height))
    left = (int(round(x + width * 0.25)), int(round(y + height * 0.5)))
    right = (int(round(x + width * 0.75)), int(round(y + height * 0.5)))
    before = checkbox["text"].strip()
    clip = f"2,{cx},{cy},{cw},{ch}"
    notes = []
    with tempfile.TemporaryDirectory(prefix="gx304_clip_") as tmp:
        root = Path(tmp)
        for label, extra in (("flat", {"GX_GUI_SDF": "0"}), ("sdf", {})):
            base_over = {"GX_GUI_TEMPLATE_FORCE": "GUITESTER", **extra}
            base_img, _ = trace_run_shot(
                "--title", base_over, 40, 30, root / f"{label}_base")
            clip_over = {**base_over, "GX_GUI_TEST_CLIP": clip}
            right_over = {**clip_over,
                          "GX_AI_INPUT": click_point(1.0, right[0], right[1])}
            right_img, right_log = trace_run_shot(
                "--title", right_over, frames_for(1.3), 30,
                root / f"{label}_right")
            if any(event["type"] == "click" and event["detail"] == before
                   for event in parse_events(right_log)):
                return False, f"{label}: clipped half still clicked"
            if any(element["canvas"] == 2
                   and element["text"].strip().startswith("[X]")
                   for element in parse_elements(right_log)):
                return False, f"{label}: clipped half toggled checkbox"
            left_patch = base_img[left[1] - 2:left[1] + 3,
                                  left[0] - 2:left[0] + 3].astype(np.float32)
            left_clipped = right_img[left[1] - 2:left[1] + 3,
                                     left[0] - 2:left[0] + 3].astype(np.float32)
            right_patch = base_img[right[1] - 2:right[1] + 3,
                                   right[0] - 2:right[0] + 3].astype(np.float32)
            right_clipped = right_img[right[1] - 2:right[1] + 3,
                                      right[0] - 2:right[0] + 3].astype(np.float32)
            left_delta = float(np.abs(left_clipped - left_patch).mean())
            right_delta = float(np.abs(right_clipped - right_patch).mean())
            if left_delta > 2.0 or right_delta < 15.0:
                return False, (f"{label}: clip paint mismatch "
                               f"(left {left_delta:.1f}, right {right_delta:.1f})")
            left_over = {**clip_over,
                         "GX_AI_INPUT": click_point(1.0, left[0], left[1])}
            code, left_log = trace_run("--title", left_over, frames_for(1.3))
            if code != 0 or not any(
                    event["type"] == "click" and event["detail"] == before
                    for event in parse_events(left_log)):
                return False, f"{label}: visible half click missing"
            if not any(element["canvas"] == 2
                       and element["text"].strip().startswith("[X]")
                       for element in parse_elements(left_log)):
                return False, f"{label}: visible half click did not toggle"
            notes.append(f"{label} {left_delta:.1f}/{right_delta:.1f}")
    return True, ("clip hides and blocks the clipped half in flat+SDF; "
                  "visible half clicks (" + ", ".join(notes) + ")")



#ai: idea=GX-I362 — clipRect gates keyboard focus cycles and scroll-list wheel/thumb input.
def row_clip_focus_scroll(rows):
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "GUITESTER"}, 90)
    if code != 0:
        return False, f"clip focus discovery exited {code}"
    field = find_named(parse_elements(log), "tiText", canvas=2)
    if not field or not field["clickable"] or not field["focusable"]:
        return False, "guitester text input target missing"
    x, y, width, height = field["rect"]
    fx0 = int(round(x))
    fy0 = int(round(y))
    fx1 = int(round(x + width))
    fy1 = int(round(y + height))
    cx = int(round(x + width * 0.5))
    cy = int(round(y + height * 0.5))
    clip = f"2,{fx0},{fy0},{fx1 - fx0},{fy1 - fy0}"
    script = click_point(1.0, cx, cy)
    for i in range(10):
        script += f";{1.8 + i * 0.20:.2f} key 258"
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "GUITESTER",
         "GX_GUI_TEST_CLIP": clip, "GX_AI_INPUT": script},
        frames_for(3.7))
    if code != 0:
        return False, f"clip focus cycle run exited {code}"
    focus_events = [event for event in parse_events(log)
                    if event["type"] in ("focus", "focus-clear")]
    first_field = next((index for index, event in enumerate(focus_events)
                        if event["type"] == "focus"
                        and event["canvas"] == 2
                        and event["element"] == field["element"]), -1)
    if first_field < 0:
        return False, "clipped field click did not focus tiText"
    after = focus_events[first_field:]
    leaked = [event for event in after
              if event["type"] == "focus"
              and event["canvas"] == 2
              and event["element"] != field["element"]]
    if leaked:
        return False, (f"clip focus cycle entered clipped canvas-2 control: "
                       f"{leaked[:3]}")
    field_focus = sum(1 for event in after
                      if event["type"] == "focus"
                      and event["canvas"] == 2
                      and event["element"] == field["element"])
    if (field_focus < 2
            or not any(event["type"] == "focus" and event["canvas"] == 0
                       for event in after)):
        return False, (f"clip focus cycle did not wrap through title "
                       f"controls (field_focus={field_focus})")

    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "THEMLAB"}, 90)
    if code != 0:
        return False, f"clip scroll discovery exited {code}"
    elements = latest_canvas_elements(log)
    list_items = sorted(
        (item for item in elements
         if item["canvas"] == 2 and item["clickable"]
         and 420.0 <= item["rect"][1] <= 600.0
         and item["rect"][0] < 100.0),
        key=lambda item: item["rect"][1])
    initial = ["continue", "new game", "load game"]
    if [item["text"].strip() for item in list_items] != initial:
        return False, ("themlab scroll list initial rows unexpected: "
                       f"{[item['text'] for item in list_items]}")
    thumb = next((item for item in elements
                  if item["canvas"] == 2 and not item["clickable"]
                  and 200.0 <= item["rect"][0] <= 230.0
                  and 420.0 <= item["rect"][1] <= 500.0
                  and item["rect"][2] >= 40.0
                  and 40.0 < item["rect"][3] < 120.0), None)
    if not thumb:
        return False, "themlab scrollbar thumb missing"
    wx = int(round(list_items[0]["rect"][0]
                   + list_items[0]["rect"][2] * 0.5))
    wy = int(round(list_items[0]["rect"][1]
                   + list_items[0]["rect"][3] * 0.5))
    tx = int(round(thumb["rect"][0] + thumb["rect"][2] * 0.5))
    ty = int(round(thumb["rect"][1] + thumb["rect"][3] * 0.5))
    list_bottom = int(round(max(item["rect"][1] + item["rect"][3]
                                for item in list_items)))
    wheel_script = f"1.0 move {wx} {wy} 100; 1.295 wheel -1"
    drag_script = (f"1.0 drag {tx} {ty} {tx} {list_bottom - 8} "
                   f"300 LMB")
    wheel_rows = ["new game", "load game", "settings"]
    drag_rows = ["extras", "credits", "quit"]

    def scroll_rows(label, extra, script):
        run_code, run_log = trace_run(
            "--title",
            {"GX_GUI_TEMPLATE_FORCE": "THEMLAB",
             "GX_AI_INPUT": script, **extra}, 160)
        if run_code != 0:
            return None, f"clip scroll {label} run exited {run_code}"
        latest = latest_canvas_elements(run_log)
        items = sorted(
            (item for item in latest
             if item["canvas"] == 2 and item["clickable"]
             and 420.0 <= item["rect"][1] <= 600.0
             and item["rect"][0] < 100.0),
            key=lambda item: item["rect"][1])
        return [item["text"].strip() for item in items], ""

    clip_away = {"GX_GUI_TEST_CLIP": "2,0,0,1024,300"}
    clip_in = {"GX_GUI_TEST_CLIP": "2,0,400,1024,368"}
    for label, extra, script, expected in (
        ("wheel unclipped", {}, wheel_script, wheel_rows),
        ("wheel clipped-away", clip_away, wheel_script, initial),
        ("wheel clipped-in", clip_in, wheel_script, wheel_rows),
        ("thumb drag unclipped", {}, drag_script, drag_rows),
        ("thumb drag clipped-away", clip_away, drag_script, initial),
        ("thumb drag clipped-in", clip_in, drag_script, drag_rows),
    ):
        got, message = scroll_rows(label, extra, script)
        if message:
            return False, message
        if got != expected:
            return False, (f"clip scroll {label} rows {got!r}, "
                           f"expected {expected!r}")
    return True, ("clipRect gates keyboard focus cycles and scroll-list "
                  "wheel/thumb input (clipped-away runs stay, visible and "
                  "unclipped runs scroll)")

def row_settings_toggle(rows):
    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "SETTINGS"}, 90)
    if code != 0:
        return False, f"settings discovery exited {code}"
    toggle = find_element(parse_elements(log), "Invert Y", canvas=2)
    if not toggle:
        return False, "settings toggle target missing"
    before = toggle["text"].strip()
    script = click_actions((1.0, toggle))
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "SETTINGS", "GX_AI_INPUT": script},
                          frames_for(1.4))
    events = parse_events(log)
    elements = parse_elements(log)
    rebuilt = any(build["index"] == 2 for build in parse_builds(log))
    toggled = any(
        element["canvas"] == 2 and element["visible"] and not element["disabled"]
        and element["text"].strip() != before
        and element["text"].strip().lower().startswith("invert y")
        for element in elements)
    ok = code == 0 and ordered(events, [
        {"type": "click", "detail": before},
    ]) and rebuilt and toggled
    return ok, f"settings toggle '{before}' click rebuilds its state"


#ai: GX-I308 — binding-page Reset Keys resets bindings only and states the
#  Escape recovery key; the live row guards the callback/label wiring.
def row_settings_bind_reset(rows):
    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "SETTINGS"}, 90)
    if code != 0:
        return False, f"settings discovery exited {code}"
    bindings = find_element(parse_elements(log), "Key Bindings", canvas=2)
    if not bindings:
        return False, "settings Key Bindings target missing"
    script = click_actions((1.0, bindings))
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "SETTINGS", "GX_AI_INPUT": script},
                          frames_for(1.5))
    elements = parse_elements(log)
    reset = find_element(elements, "Reset Keys", canvas=2)
    hint = find_element(elements, "Esc always backs out (recovery key)",
                        canvas=2, clickable=False)
    if code != 0 or not reset or not hint:
        return False, "bindings page Reset Keys/recovery hint missing"
    script = click_actions((1.0, bindings), (2.0, reset))
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "SETTINGS", "GX_AI_INPUT": script},
                          frames_for(2.6))
    events = parse_events(log)
    echo = "Settings keyboard bindings reset to defaults" in log
    ok = (code == 0
          and ordered(events, [
              {"type": "click", "detail": "Key Bindings"},
              {"type": "click", "detail": "Reset Keys"},
          ])
          and echo
          and find_element(parse_elements(log), "Reset Keys", canvas=2) is not None)
    return ok, "binding page Reset Keys resets only bindings and states Escape recovery"


#ai: GX-I315 — settings Reset refreshes the active host with default values,
#  and leaving with dirty state reports unsaved changes on the title route.
def row_settings_reset_exit(rows):
    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "SETTINGS"}, 90)
    if code != 0:
        return False, f"settings discovery exited {code}"
    elements = parse_elements(log)
    defaults = find_element(elements, "Defaults", canvas=2)
    back = find_element(elements, "BACK", canvas=2)
    volume = next((item for item in elements
                   if item["canvas"] == 2 and item["visible"]
                   and item["focusable"] and not item["clickable"]
                   and not item["text"].strip()
                   and item["rect"][0] < 200 and item["rect"][1] > 350
                   and item["rect"][2] > 300 and item["rect"][3] >= 40), None)
    if not defaults or not back or not volume:
        return False, "settings reset/exit targets missing"
    x, y, width, height = volume["rect"]
    volume_point = (x + width * 0.8, y + height * 0.5)
    script = (
        f"1.0 move {int(round(volume_point[0]))} "
        f"{int(round(volume_point[1]))} 200;"
        f"1.3 click {int(round(volume_point[0]))} "
        f"{int(round(volume_point[1]))};"
        + click_actions((2.2, defaults)) + ";"
        + click_actions((3.4, back))
    )
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "SETTINGS", "GX_AI_INPUT": script},
        frames_for(3.8))
    events = parse_events(log)
    elements = parse_elements(log)
    reset_line = ("Settings reset applied volume=1.000 sens=3.000 "
                  "fov=90.0 toolUi=1.250")
    toast = "Unsaved changes — click Save to keep them"
    ok = (code == 0
          and any(event["type"] == "focus" and event["canvas"] == 2
                  and event["element"] == volume["element"]
                  for event in events)
          and ordered(events, [
              {"type": "click", "detail": "Defaults"},
              {"type": "click", "detail": "BACK"},
          ])
          and reset_line in log
          and "Settings exit: unsaved changes reported" in log
          and any(element["text"].strip() == toast for element in elements))
    return ok, ("Reset refreshes settings hosts to defaults; dirty title exit shows unsaved toast")


#ai: GX-I315 — capture near the end of the second binding column; Escape cancels
#  and restores the originating slot, a replacement commits and restores focus.
def row_settings_bind_capture(rows):
    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "SETTINGS"}, 90)
    if code != 0:
        return False, f"settings discovery exited {code}"
    bindings = find_element(parse_elements(log), "Key Bindings", canvas=2)
    if not bindings:
        return False, "settings Key Bindings target missing"
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "SETTINGS",
         "GX_AI_INPUT": click_actions((1.0, bindings))},
        frames_for(1.5))
    if code != 0:
        return False, f"bindings discovery exited {code}"
    slots = [item for item in parse_elements(log)
             if item["canvas"] == 2 and item["visible"] and item["clickable"]
             and item["rect"][1] < 600]
    if not slots:
        return False, "binding slots missing"
    target = slots[-1]
    target_id = target["element"]
    before = target["text"].strip()
    if before != "--":
        return False, f"last binding slot expected empty, got {before!r}"

    def build_script(key_code):
        return ";".join([
            click_actions((1.0, bindings)),
            click_actions((2.0, target)),
            f"3.0 key {key_code}",
        ])

    def slot_text(elements):
        rows_for_slot = [item for item in elements
                         if item["canvas"] == 2
                         and item["element"] == target_id]
        return rows_for_slot[-1]["text"].strip() if rows_for_slot else ""

    def focus_after_click(log):
        events = parse_events(log)
        click_index = next((index for index, event in enumerate(events)
                            if event["type"] == "click"
                            and event["detail"] == before), -1)
        if click_index < 0:
            return False
        return any(event["type"] == "focus" and event["canvas"] == 2
                   and event["element"] == target_id
                   for event in events[click_index + 1:])

    code, cancel_log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "SETTINGS",
         "GX_AI_INPUT": build_script(256)},
        frames_for(3.4))
    cancel_elements = parse_elements(cancel_log)
    hints = [item["text"].strip() for item in cancel_elements
             if item["canvas"] == 2 and not item["clickable"]
             and ("Esc always backs out" in item["text"]
                  or "Press a key; Esc cancels capture" in item["text"])]
    cancel_ok = (code == 0
                 and "Press a key; Esc cancels capture" in hints
                 and hints and hints[-1] == "Esc always backs out (recovery key)"
                 and "Settings key capture canceled" in cancel_log
                 and slot_text(cancel_elements) == before
                 and focus_after_click(cancel_log))

    code, commit_log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "SETTINGS",
         "GX_AI_INPUT": build_script(75)},
        frames_for(3.4))
    commit_elements = parse_elements(commit_log)
    commit_ok = (code == 0
                 and "Settings key captured index=20 slot=1 key=75" in commit_log
                 and slot_text(commit_elements) == "K"
                 and focus_after_click(commit_log))
    ok = cancel_ok and commit_ok
    return ok, ("capture cancel keeps slot and restores focus; replacement commits to the final column slot")


#ai: GX-I309 — ThemLab sample buttons report preview-only results and the
#  miniature title menu is an inert visual preview; TOAST demonstrates a toast.
def row_themlab_samples(rows):
    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "THEMLAB"}, 90)
    if code != 0:
        return False, f"themlab discovery exited {code}"
    elements = parse_elements(log)
    play = find_element(elements, "PLAY", canvas=2)
    toast = find_element(elements, "TOAST", canvas=2)
    preview = find_element(elements, "RESUME", canvas=2, clickable=False)
    if not play or not toast or not preview:
        return False, "themlab sample targets missing"
    if preview["clickable"] or preview["focusable"]:
        return False, "themlab miniature menu is still focusable/clickable"
    script = click_actions((1.0, play), (2.0, toast))
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "THEMLAB",
                           "GX_AI_INPUT": script},
                          frames_for(2.6))
    events = parse_events(log)
    elements = parse_elements(log)
    ok = (code == 0
          and ordered(events, [
              {"type": "click", "detail": "PLAY"},
              {"type": "click", "detail": "TOAST"},
          ])
          and find_element(elements, "Button sample: PLAY (preview only)",
                           canvas=2, clickable=False) is not None
          and find_element(elements, "Toast demo (preview only)",
                           clickable=False) is not None)
    return ok, "sample buttons report preview-only state; TOAST shows its demo; preview menu inert"


#ai: GX-I310 — GuiEditor lists live target elements with readable labels and
#  pages through them; page 5 reaches the named title controls.
def row_guieditor_paging(rows):
    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "GUIEDITOR"}, 90)
    if code != 0:
        return False, f"guieditor discovery exited {code}"
    elements = parse_elements(log)
    next_button = find_element(elements, "NEXT", canvas=2)
    header = find_element(elements, "GUI EDITOR", canvas=2, clickable=False)
    page_one = next((element for element in elements
                     if element["canvas"] == 2
                     and element["text"].strip().startswith("1/")), None)
    first_row = find_prefix(elements, "[00]", canvas=2)
    if not next_button or not header or not page_one or not first_row:
        return False, "guieditor header/list/pager missing"
    if not header["text"].endswith("live)"):
        return False, f"guieditor header not live-counted: {header['text']!r}"
    script = click_actions((1.0, next_button), (2.0, next_button),
                           (3.0, next_button), (4.0, next_button))
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "GUIEDITOR",
                           "GX_AI_INPUT": script},
                          frames_for(4.6))
    events = parse_events(log)
    elements = parse_elements(log)
    next_clicks = sum(1 for event in events
                      if event["type"] == "click" and event["detail"] == "NEXT")
    open_gfx_row = None
    for element in elements:
        if (element["canvas"] == 2 and element["clickable"]
                and "OPEN GFX" in element["text"]):
            open_gfx_row = element
            break
    page_five = next((element for element in elements
                      if element["canvas"] == 2
                      and element["text"].strip().startswith("5/")), None)
    slot_48 = find_prefix(elements, "[48]", canvas=2)
    live_header = next((element for element in elements
                        if element["canvas"] == 2
                        and element["text"].startswith("GUI EDITOR -")
                        and not element["text"].endswith("(0 live)")), None)
    ok = (code == 0 and next_clicks == 4 and open_gfx_row is not None
          and page_five is not None and slot_48 is not None
          and live_header is not None)
    return ok, "GuiEditor live list pages to the final named target controls"


def find_settings_volume(elements):
    return next((item for item in elements
                 if item["canvas"] == 2 and item["visible"]
                 and item["focusable"] and not item["clickable"]
                 and not item["text"].strip()
                 and item["rect"][0] < 200 and item["rect"][1] > 350
                 and item["rect"][2] > 300 and item["rect"][3] >= 40), None)


def parse_detail_number(detail, key):
    match = re.search(rf"\b{re.escape(key)}=(-?[\d.]+)", detail)
    return float(match.group(1)) if match else None


def focus_stays_on(events, canvas, element, start_index):
    return all(event["canvas"] == canvas and event["element"] == element
               for event in events[start_index:]
               if event["type"] == "focus")


#ai: GX-I316 — GuiEditor's live-sync timer rebuilds for changed readouts and
#  restores the focused slider so repeated keyboard edits keep hitting it.
def row_guieditor_live_sync(rows):
    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "GUIEDITOR"}, 90)
    if code != 0:
        return False, f"guieditor discovery exited {code}"
    row = find_prefix(parse_elements(log), "[00]", canvas=2)
    if not row:
        return False, "guieditor first row missing"
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "GUIEDITOR",
         "GX_AI_INPUT": click_actions((1.0, row))},
        frames_for(2.2))
    if code != 0:
        return False, f"guieditor selection run exited {code}"
    slider = next((item for item in parse_elements(log)
                   if item["canvas"] == 2 and item["visible"]
                   and item["focusable"] and not item["clickable"]
                   and 250 <= item["rect"][0] <= 300
                   and 620 <= item["rect"][1] <= 670
                   and item["rect"][2] > 200
                   and 30 <= item["rect"][3] <= 45), None)
    if not slider:
        return False, "guieditor x slider missing after selection"
    script = (click_actions((1.0, row), (2.4, slider))
              + ";4.0 key 262;4.6 key 262;5.2 key 262")
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "GUIEDITOR", "GX_AI_INPUT": script},
        frames_for(5.4))
    if code != 0:
        return False, f"guieditor sync run exited {code}"
    events = parse_events(log)
    adjust = [event for event in events
              if event["type"] == "slider-adjust"
              and event["canvas"] == 2
              and event["element"] == slider["element"]]
    values = [parse_detail_number(event["detail"], "value")
              for event in adjust]
    focus_index = next((index for index, event in enumerate(events)
                        if event["type"] == "focus"
                        and event["canvas"] == 2
                        and event["element"] == slider["element"]), -1)
    builds = sum(1 for build in parse_builds(log) if build["index"] == 2)
    ok = (len(values) == 3 and all(value is not None for value in values)
          and values[0] < values[1] < values[2]
          and abs((values[1] - values[0]) - (values[2] - values[1])) < 1.0
          and focus_index >= 0
          and sum(1 for event in events if event["type"] == "focus"
                  and event["canvas"] == 2
                  and event["element"] == slider["element"]) >= 2
          and focus_stays_on(events, 2, slider["element"], focus_index)
          and builds >= 3)
    return ok, (
        "GuiEditor sync rebuilds changed readouts only and keeps slider "
        f"focus across timer periods (steps "
        + ",".join(f"{value:.1f}" for value in values if value is not None)
        + ")")


#ai: GX-I316 — D-pad left/right adjusts focused sliders like arrow keys;
#  D-pad up/down navigates the focused scroll list like arrow keys.
def row_gui_directional_parity(rows):
    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "SETTINGS"}, 90)
    if code != 0:
        return False, f"settings discovery exited {code}"
    volume = find_settings_volume(parse_elements(log))
    if not volume:
        return False, "settings volume slider missing"
    script = (click_actions((1.0, volume))
              + ";2.2 key 263;2.6 key 262;3.0 pad 0 dpad-left;"
              + "3.4 pad 0 dpad-right")
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "SETTINGS", "GX_AI_INPUT": script},
        frames_for(3.8))
    events = parse_events(log)
    adjust = [event for event in events
              if event["type"] == "slider-adjust"
              and event["canvas"] == 2
              and event["element"] == volume["element"]]
    values = [parse_detail_number(event["detail"], "value")
              for event in adjust]
    focus_index = next((index for index, event in enumerate(events)
                        if event["type"] == "focus"
                        and event["canvas"] == 2
                        and event["element"] == volume["element"]), -1)
    slider_ok = (code == 0 and len(values) == 4
                 and all(value is not None for value in values)
                 and values[1] - values[0] > 0.05
                 and abs(values[2] - values[0]) < 0.001
                 and abs(values[3] - values[1]) < 0.001
                 and abs((values[1] - values[0])
                         - (values[3] - values[2])) < 0.001
                 and focus_index >= 0
                 and focus_stays_on(events, 2, volume["element"],
                                    focus_index))

    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "THEMLAB"}, 90)
    if code != 0:
        return False, f"themlab discovery exited {code}"
    row = find_element(parse_elements(log), "continue", canvas=2)
    if not row:
        return False, "themlab list first row missing"
    script = (click_actions((1.0, row))
              + ";2.2 key 264;3.0 pad 0 dpad-down;"
              + "3.8 key 265;4.6 pad 0 dpad-up")
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "THEMLAB", "GX_AI_INPUT": script},
        frames_for(5.0))
    events = parse_events(log)
    selects = [event for event in events
               if event["type"] == "list-select"
               and event["canvas"] == 2
               and event["element"] == row["element"]]
    selected = [parse_detail_number(event["detail"], "selected")
                for event in selects]
    focus_index = next((index for index, event in enumerate(events)
                        if event["type"] == "focus"
                        and event["canvas"] == 2
                        and event["element"] == row["element"]), -1)
    builds = sum(1 for build in parse_builds(log) if build["index"] == 2)
    list_ok = (code == 0 and selected == [1.0, 2.0, 1.0, 0.0]
               and focus_index >= 0
               and focus_stays_on(events, 2, row["element"], focus_index)
               and builds >= 5)
    return slider_ok and list_ok, (
        "settings slider keys "
        + ",".join(f"{value:.3f}" for value in values if value is not None)
        + " match D-pad; ThemLab list key/pad selected "
        + ",".join(str(int(value)) for value in selected if value is not None))


def latest_canvas_elements(log, canvas_index=2):
    marker = f"GUITRACE: canvas-build index={canvas_index} "
    pos = log.rfind(marker)
    return parse_elements(log[pos:] if pos >= 0 else log)


def rects_overlap(a, b):
    ax, ay, aw, ah = a["rect"]
    bx, by, bw, bh = b["rect"]
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


#ai: GX-I317 — EscapeMenu actions/hints fit with padding; Settings binding
#  labels stay clear of their key buttons and use readable tokenized labels.
def row_overlay_typography(rows):
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "ESCAPEMENU"}, 90)
    if code != 0:
        return False, f"escapemenu discovery exited {code}"
    elements = latest_canvas_elements(log)
    back = find_element(elements, "Back to Title", canvas=2)
    hint = find_element(elements, "ESC to close", canvas=2, clickable=False)
    pause = find_element(elements, "Pause", canvas=2, clickable=False)
    if not back or not hint or not pause:
        return False, "escapemenu typography targets missing"
    escape_ok = (back["textfit"][0] <= back["rect"][2] - 48.0
                 and hint["textfit"][0] <= hint["rect"][2] - 24.0
                 and pause["textfit"][0] <= pause["rect"][2] - 24.0)

    code, log = trace_run("--title", {"GX_GUI_TEMPLATE_FORCE": "SETTINGS"}, 90)
    if code != 0:
        return False, f"settings discovery exited {code}"
    bindings = find_element(latest_canvas_elements(log), "Key Bindings", canvas=2)
    if not bindings:
        return False, "settings Key Bindings target missing"
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "SETTINGS",
         "GX_AI_INPUT": click_actions((1.0, bindings))},
        frames_for(1.5))
    if code != 0:
        return False, f"bindings page run exited {code}"
    elements = latest_canvas_elements(log)
    labels = [item for item in elements
              if item["canvas"] == 2 and item["visible"]
              and not item["clickable"] and item["text"].strip()
              and 130 <= item["rect"][1] <= 600]
    buttons = [item for item in elements
               if item["canvas"] == 2 and item["visible"]
               and item["clickable"] and 130 <= item["rect"][1] <= 600]
    hint_text = find_element(elements,
                             "Esc always backs out (recovery key)",
                             canvas=2, clickable=False)
    overlaps = [(label["text"], button["text"])
                for label in labels for button in buttons
                if rects_overlap(label, button)]
    binding_ok = bool(labels and buttons and hint_text) and not overlaps
    return escape_ok and binding_ok, (
        f"EscapeMenu action/hint padding and {len(labels)} binding labels "
        f"clear of {len(buttons)} key buttons")


#ai: GX-I318 — lab cards center symmetrically under stable caption strips,
#  title footer groups separate/align, and telemetry labels/values align.
def row_visual_polish(rows):
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "MATERIALSLAB"}, 90)
    if code != 0:
        return False, f"materialslab discovery exited {code}"
    elements = latest_canvas_elements(log)
    flat = find_element(elements, "FLAT", canvas=2, clickable=False)
    plastic = find_element(elements, "PLASTIC", canvas=2, clickable=False)
    glass = find_element(elements, "GLASS", canvas=2, clickable=False)
    metal = find_element(elements, "METAL", canvas=2, clickable=False)
    if not all((flat, plastic, glass, metal)):
        return False, "materials lab card captions missing"
    materials_ok = (
        abs(flat["rect"][0]
            - (1024.0 - (plastic["rect"][0] + plastic["rect"][2]))) <= 2.0
        and abs(glass["rect"][0]
                - (1024.0 - (metal["rect"][0] + metal["rect"][2]))) <= 2.0)

    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "SHADERLAB"}, 90)
    if code != 0:
        return False, f"shaderlab discovery exited {code}"
    elements = latest_canvas_elements(log)
    frost = find_element(elements, "FROST", canvas=2, clickable=False)
    lens = find_element(elements, "LENS", canvas=2, clickable=False)
    shader_ok = bool(frost and lens) and (
        abs(frost["rect"][0]
            - (1024.0 - (lens["rect"][0] + lens["rect"][2]))) <= 2.0)

    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "TITLEGX"}, 90)
    if code != 0:
        return False, f"title discovery exited {code}"
    elements = latest_canvas_elements(log)
    hint = find_element(elements, "ARROWS SELECT", canvas=2, clickable=False)
    help_button = find_element(elements, "HELP", canvas=2)
    if not hint or not help_button:
        return False, "title footer hint/links missing"
    footer_ok = (
        hint["rect"][0] + hint["rect"][2] <= help_button["rect"][0] - 24.0
        and abs(hint["rect"][1] - help_button["rect"][1]) <= 1.0
        and abs(hint["rect"][3] - help_button["rect"][3]) <= 1.0)

    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "DEBUGDISPLAY"}, 90)
    if code != 0:
        return False, f"debugdisplay discovery exited {code}"
    elements = latest_canvas_elements(log)
    label = find_element(elements, "screen", canvas=2, clickable=False)
    value = find_element(elements, "1024x768", canvas=2, clickable=False)
    telemetry_ok = bool(label and value) and (
        abs(label["rect"][0] - 16.0) <= 1.0
        and abs(value["rect"][0] - 108.0) <= 1.0
        and abs(label["rect"][1] - value["rect"][1]) <= 1.0)
    ok = materials_ok and shader_ok and footer_ok and telemetry_ok
    return ok, (
        f"lab card grids symmetric/captioned={materials_ok and shader_ok}, "
        f"title footer separated/aligned={footer_ok}, "
        f"telemetry column aligned={telemetry_ok}")


#ai: GX-I319 — Settings actions align to the content edges with equal gaps,
#  the footer row aligns, and ThemLab rows/right panel fill their insets.
def row_spacing_rhythm(rows):
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "SETTINGS"}, 90)
    if code != 0:
        return False, f"settings discovery exited {code}"
    elements = latest_canvas_elements(log)
    names = ("Defaults", "Key Bindings", "Apply", "Save")
    buttons = [find_element(elements, name, canvas=2) for name in names]
    back = find_element(elements, "BACK", canvas=2)
    version = find_element(elements, "v0.46.0 BETA", canvas=2,
                           clickable=False)
    if not all(buttons) or not back or not version:
        return False, "settings action/footer targets missing"
    left = buttons[0]["rect"][0]
    right = buttons[-1]["rect"][0] + buttons[-1]["rect"][2]
    gaps = [buttons[i + 1]["rect"][0]
            - (buttons[i]["rect"][0] + buttons[i]["rect"][2])
            for i in range(3)]
    settings_ok = (
        abs(left - 102.0) <= 2.0
        and abs(right - 922.0) <= 2.0
        and all(17.0 <= gap <= 21.0 for gap in gaps)
        and back["rect"][1]
        - (buttons[0]["rect"][1] + buttons[0]["rect"][3]) >= 10.0
        and abs(version["rect"][1] - back["rect"][1]) <= 1.0
        and abs(version["rect"][3] - back["rect"][3]) <= 1.0)

    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "THEMLAB"}, 90)
    if code != 0:
        return False, f"themlab discovery exited {code}"
    elements = latest_canvas_elements(log)
    minus = find_element(elements, "-", canvas=2)
    plus = find_element(elements, "+", canvas=2)
    progress = find_element(elements, "73%", canvas=2, clickable=False)
    checkbox = find_element(elements, "[ ] check", canvas=2)
    toggle = find_element(elements, "toggle: ON", canvas=2)
    dialog = find_element(elements, "DIALOG", canvas=2)
    chip_left = find_element(elements, "canvas", canvas=2, clickable=False)
    chip_right = find_element(elements, "raised", canvas=2, clickable=False)
    input_el = next((
        item for item in elements
        if item["canvas"] == 2 and item["visible"] and item["clickable"]
        and abs(item["rect"][0] - 442.0) <= 2.0
        and abs(item["rect"][2] - 141.0) <= 2.0), None)
    themlab_ok = bool(
        minus and plus and progress and checkbox and toggle and dialog
        and chip_left and chip_right and input_el) and (
        abs(minus["rect"][0] - 19.0) <= 2.0
        and plus["rect"][0] + plus["rect"][2]
        <= progress["rect"][0] - 10.0
        and abs(progress["rect"][0] + progress["rect"][2] - 582.0) <= 2.0
        and abs(toggle["rect"][0]
                - (checkbox["rect"][0] + checkbox["rect"][2]) - 13.0) <= 2.0
        and abs(input_el["rect"][0]
                - (toggle["rect"][0] + toggle["rect"][2]) - 13.0) <= 2.0
        and abs(input_el["rect"][0] + input_el["rect"][2] - 582.0) <= 2.0
        and abs(dialog["rect"][0] + dialog["rect"][2] - 582.0) <= 2.0
        and abs(chip_left["rect"][0] - 666.0) <= 2.0
        and abs(chip_right["rect"][0] + chip_right["rect"][2] - 986.0) <= 2.0)
    return settings_ok and themlab_ok, (
        f"Settings action edges/gaps aligned={settings_ok}, "
        f"ThemLab row/panel insets aligned={themlab_ok}")


#ai: GX-I324 — Settings full visual refresh: accent header/level selector with
#  override indication, card grid, binding card and shared slider rail/thumb.
def row_settings_refresh(rows):
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "SETTINGS"}, 90)
    if code != 0:
        return False, f"settings discovery exited {code}"
    elements = latest_canvas_elements(log)
    title = find_element(elements, "SETTINGS", canvas=2, clickable=False)
    sub = find_element(elements, "Effective level:", canvas=2,
                       clickable=False)
    basic = find_element(elements, "(*) Basic", canvas=2)
    adv = find_element(elements, "( ) Advanced", canvas=2)
    expert = find_element(elements, "( ) Expert", canvas=2)
    display = find_element(elements, "Display", canvas=2, clickable=False)
    controls = find_element(elements, "Controls", canvas=2, clickable=False)
    if not all((title, sub, basic, adv, expert, display, controls)):
        return False, "settings header/cards/level targets missing"
    layout_ok = (
        abs(title["rect"][0] - 125.0) <= 2.0
        and "Advanced (override)" in sub["text"]
        and abs(basic["rect"][0] - 416.0) <= 2.0
        and abs(adv["rect"][0] - 576.0) <= 2.0
        and abs(expert["rect"][0] - 774.0) <= 2.0
        and abs(expert["rect"][0] + expert["rect"][2] - 922.0) <= 2.0
        and abs(basic["rect"][1] - adv["rect"][1]) <= 1.0
        and abs(adv["rect"][1] - expert["rect"][1]) <= 1.0
        and abs(display["rect"][0] - 142.0) <= 2.0
        and abs(controls["rect"][0] - 577.0) <= 2.0)

    keys = find_element(elements, "Key Bindings", canvas=2)
    if not keys:
        return False, "settings Key Bindings target missing"
    code, log = trace_run(
        "--title",
        {"GX_GUI_TEMPLATE_FORCE": "SETTINGS",
         "GX_AI_INPUT": click_actions((1.0, keys))},
        frames_for(1.6))
    if code != 0:
        return False, f"settings bindings discovery exited {code}"
    bind = parse_elements(log)
    btitle = find_element(bind, "KEYBOARD BINDINGS", canvas=2,
                          clickable=False)
    lab = find_element(bind, "Move Fwd", canvas=2, clickable=False)
    reset = find_element(bind, "Reset Keys", canvas=2)
    binding_ok = bool(btitle and lab and reset) and (
        abs(btitle["rect"][0] - 125.0) <= 2.0
        and abs(lab["rect"][0] - 128.0) <= 2.0
        and abs(lab["rect"][1] - 165.0) <= 2.0)

    with tempfile.TemporaryDirectory(prefix="gx324_settings_") as tmp:
        image, _ = trace_run_shot(
            "--title", {"GX_GUI_TEMPLATE_FORCE": "SETTINGS"},
            90, 80, Path(tmp) / "settings")
    x0, y0 = 0.95 * 128.0, 4.10 * 96.0
    width, height = 2.7 * 128.0, 0.48 * 96.0
    track_y = y0 + height - 6.5
    track_w = width - 16.0
    row = int(round(track_y + 1.5))
    left = image[row, int(round(x0 + 8.0 + track_w * 0.2))]
    right = image[row, int(round(x0 + 8.0 + track_w * 0.85))]
    thumb = image[row, int(round(x0 + 8.0 + track_w * 0.5))]
    slider_ok = (
        float(left[2]) > float(left[0]) + 80.0
        and float(right[2]) > float(right[0]) + 60.0
        and float(left[2]) > float(right[2]) + 30.0
        and float(thumb.min()) >= 200.0
        and float(thumb[2]) >= 240.0)
    ok = layout_ok and binding_ok and slider_ok
    return ok, (
        f"Settings header/cards/override aligned={layout_ok}, "
        f"binding card aligned={binding_ok}, "
        f"slider rail/fill/thumb visible={slider_ok}")


#ai: GX-I327 — template audit polish: ShaderLab lower-row columns, ThemLab
#  hero label/three-row list/visible 2D spinner and centered EscapeMenu hint.
def row_audit_polish(rows):
    with tempfile.TemporaryDirectory(prefix="gx327_polish_") as tmp:
        tmp_path = Path(tmp)
        theme_image, log = trace_run_shot(
            "--title", {"GX_GUI_TEMPLATE_FORCE": "THEMLAB"},
            90, 80, tmp_path / "themlab")
        elements = latest_canvas_elements(log)
        row0 = find_element(elements, "continue", canvas=2)
        row1 = find_element(elements, "new game", canvas=2)
        row2 = find_element(elements, "load game", canvas=2)
        row3 = find_element(elements, "settings", canvas=2)
        hero = find_element(elements, "hero band", canvas=2, clickable=False)
        spinner = next((item for item in elements
                        if item["canvas"] == 2 and item["visible"]
                        and abs(item["rect"][0] - 0.15 * 128.0) <= 2.0
                        and abs(item["rect"][1] - 6.85 * 96.0) <= 2.0
                        and abs(item["rect"][2] - 0.5 * 128.0) <= 2.0
                        and abs(item["rect"][3] - 0.5 * 96.0) <= 2.0), None)
        list_ok = bool(row0 and row1 and row2 and not row3) and (
            abs(row0["rect"][0] - 0.15 * 128.0) <= 2.0
            and abs(row1["rect"][1] - row0["rect"][1]
                    - 0.6 * 96.0) <= 2.0
            and abs(row2["rect"][1] - row1["rect"][1]
                    - 0.6 * 96.0) <= 2.0
            and row2["rect"][1] + row2["rect"][3]
            <= 6.25 * 96.0 + 2.0)
        hero_ok = bool(hero) and (
            abs(hero["rect"][0] - 5.20 * 128.0) <= 2.0
            and abs(hero["rect"][1] - 0.82 * 96.0) <= 2.0
            and abs(hero["rect"][2] - 2.50 * 128.0) <= 2.0
            and abs(hero["rect"][3] - 0.40 * 96.0) <= 2.0)
        center_px = theme_image[682, 51]
        inner_px = theme_image[682, 61]
        corner_px = theme_image[660, 20]
        #ai: GX-I342 — the spinner pulses; require its blue circle at any
        #   deterministic frame phase to stay distinct from the panel corner.
        spinner_ok = bool(spinner) and (
            float(center_px[2]) > 110.0
            and float(center_px[2]) > float(center_px[0]) + 35.0
            and float(inner_px[2]) > 100.0
            and float(inner_px[2]) > float(corner_px[2]) + 30.0
            and float(center_px[2]) > float(corner_px[2]) + 40.0)

        code, log = trace_run("--title",
                              {"GX_GUI_TEMPLATE_FORCE": "SHADERLAB"}, 90)
        if code != 0:
            return False, f"shaderlab discovery exited {code}"
        elements = latest_canvas_elements(log)
        top = [find_element(elements, name, canvas=2, clickable=False)
               for name in ("FROST", "GLASS", "LENS")]
        low = [find_element(elements, name, canvas=2, clickable=False)
               for name in ("CHROMA", "GRADE", "POSTER")]
        shader_ok = all(top) and all(low) and all(
            abs(a["rect"][0] - b["rect"][0]) <= 1.0
            and abs(a["rect"][2] - b["rect"][2]) <= 1.0
            for a, b in zip(top, low)) and (
            abs(low[0]["rect"][1] - low[1]["rect"][1]) <= 1.0
            and abs(low[1]["rect"][1] - low[2]["rect"][1]) <= 1.0
            and low[0]["rect"][1] > top[0]["rect"][1])

        esc_image, log = trace_run_shot(
            "--title", {"GX_GUI_TEMPLATE_FORCE": "ESCAPEMENU"},
            90, 80, tmp_path / "escapemenu")
        hint = find_element(latest_canvas_elements(log), "ESC to close",
                            canvas=2, clickable=False)
        hint_ok = False
        if hint:
            x, y, width, height = hint["rect"]
            x0, y0 = int(round(x)), int(round(y))
            region = esc_image[y0:y0 + int(round(height)),
                               x0:x0 + int(round(width))]
            ink_y, _ = np.where(region.max(axis=2) > 150)
            if len(ink_y):
                ink_center = y0 + (float(ink_y.min())
                                   + float(ink_y.max())) * 0.5
                hint_ok = abs(ink_center - (y + height * 0.5)) <= 2.0
        ok = list_ok and hero_ok and spinner_ok and shader_ok and hint_ok
        return ok, (
            f"ThemLab rows/hero/spinner={list_ok and hero_ok and spinner_ok}, "
            f"ShaderLab lower row aligned={shader_ok}, "
            f"EscapeMenu hint centered={hint_ok}")


#ai: GX-I313 — docking the GUI editor widens the window past the logical
#  screen; raylib-native canvas text must follow the logical RHI projection
#  instead of the window-sized RLGL projection.
DOCK_GEOMETRY_RE = re.compile(
    r"GUI: dock engaged \((\d+)x(\d+), left margin (\d+)px\)")
SETTINGS_SCREEN_RE = re.compile(
    r"SETTINGS_EFFECTIVE:.*?\bscreen=(\d+)x(\d+)\b")
SETTINGS_WINDOW_RE = re.compile(
    r"SETTINGS_EFFECTIVE:.*?\bwindow=(\d+)x(\d+)\b")
EDITOR_DOCK_RIGHT_INSET = 340.0


def row_editor_docked_text(rows):
    with tempfile.TemporaryDirectory(prefix="gx313_dock_") as tmp:
        image, log = trace_run_shot(
            "--title", {"GX_TOOLS_OPEN": "editor", "GX_TOUR": "0"},
            110, 90, Path(tmp))
    dock = DOCK_GEOMETRY_RE.search(log)
    screen = SETTINGS_SCREEN_RE.search(log)
    if ("Tools: GUI editor open" not in log or dock is None
            or screen is None):
        return False, "docked editor geometry/trace missing"
    win_w, win_h, left = (float(value) for value in dock.groups())
    logical_w, logical_h = (float(value) for value in screen.groups())
    usable = win_w - left - EDITOR_DOCK_RIGHT_INSET
    scale = min(usable / logical_w, win_h / logical_h, 1.0)
    if scale <= 0.0:
        return False, "docked viewport has no scale"
    viewport_x = left
    viewport_y = (win_h - logical_h * scale) * 0.5
    elements = parse_elements(log)
    checked = []
    for label in ("OPEN GFX", "SAVE SLOTS", "SETTINGS"):
        element = next((item for item in elements
                        if item["canvas"] == 0 and item["visible"]
                        and item["text"].strip() == label), None)
        if element is None:
            return False, f"title control {label!r} missing from trace"
        x, y, width, height = element["rect"]
        sx = viewport_x + x * scale
        sy = viewport_y + y * scale
        sw = width * scale
        sh = height * scale
        x0 = int(round(sx + sw * 0.08))
        x1 = int(round(sx + sw * 0.92))
        y0 = int(round(sy + sh * 0.15))
        y1 = int(round(sy + sh * 0.85))
        region = image[y0:y1, x0:x1]
        mask = ((region[:, :, 0] > 190) & (region[:, :, 1] > 190)
                & (region[:, :, 2] > 190))
        ys, xs = np.where(mask)
        if len(xs) == 0:
            return False, f"{label}: label pixels missing in docked viewport"
        ink_left = x0 + int(xs.min())
        ink_right = x0 + int(xs.max())
        center = (ink_left + ink_right) * 0.5
        expected = viewport_x + (x + width * 0.5) * scale
        ink_width = ink_right - ink_left + 1
        fit_width = element["textfit"][0] * scale
        if (abs(center - expected) > 4.0
                or ink_width < fit_width * 0.85
                or ink_width > fit_width * 1.15):
            return False, (
                f"{label}: docked text misaligned "
                f"(center {center:.1f} vs {expected:.1f}, "
                f"width {ink_width:.0f} vs {fit_width:.0f})")
        checked.append(f"{label} dx={center - expected:+.1f}")
    return True, ("docked template text follows the logical viewport ("
                  + ", ".join(checked) + ")")


#ai: GX-I346 — docked direct-canvas SDF boxes/cursor map into framebuffer pixels.
def row_direct_sdf_docked(rows):
    base = {
        "GX_TOOLS_OPEN": "editor",
        "GX_TOUR": "0",
        "GX_GUI_TEMPLATE_FORCE": "GUITESTER",
        "GX_GUI_TEST_DIRECT_CANVAS": "2",
    }
    with tempfile.TemporaryDirectory(prefix="gx346_sdf_") as tmp:
        root = Path(tmp)
        try:
            flat_img, flat_log = trace_run_shot(
                "--title", {**base, "GX_GUI_SDF": "0"}, 110, 90,
                root / "flat")
            sdf_img, sdf_log = trace_run_shot(
                "--title", {**base, "GX_GUI_SDF": "1"}, 110, 90,
                root / "sdf")
        except RuntimeError as error:
            return False, str(error)
    dock = DOCK_GEOMETRY_RE.search(sdf_log)
    flat_dock = DOCK_GEOMETRY_RE.search(flat_log)
    screen = SETTINGS_SCREEN_RE.search(sdf_log)
    if (not dock or not flat_dock or not screen
            or dock.groups() != flat_dock.groups()
            or "Tools: GUI editor open" not in sdf_log
            or "GUI audit: direct canvas 2 unbuffered" not in sdf_log
            or "GUI audit: direct canvas 2 unbuffered" not in flat_log):
        return False, "docked direct SDF geometry/trace missing"
    win_w, win_h, left = (float(value) for value in dock.groups())
    logical_w, logical_h = (float(value) for value in screen.groups())
    usable = win_w - left - EDITOR_DOCK_RIGHT_INSET
    scale = min(usable / logical_w, win_h / logical_h, 1.0)
    vp_w = int(logical_w * scale)
    vp_h = int(logical_h * scale)
    vp_x = int(left)
    box_y = (win_h - logical_h * scale) * 0.5
    if vp_w <= 0 or vp_h <= 0:
        return False, "docked direct SDF viewport has no size"
    sx = vp_w / logical_w
    sy = vp_h / logical_h
    top = int(box_y + logical_h * scale) - vp_h
    elements = parse_elements(sdf_log)
    by_id = {}
    for element in elements:
        if element["canvas"] == 2 and element["visible"]:
            by_id[element["element"]] = element
    swatches = sorted(
        (element for element in by_id.values()
         if element["rect"][1] == 58.0 and element["rect"][2] == 192.0
         and element["rect"][3] == 58.0),
        key=lambda element: element["rect"][0])
    if len(swatches) != 4:
        return False, f"GuiTester swatch row missing ({len(swatches)}/4)"

    def saturated(pixel, hue):
        r, g, b = (float(value) for value in pixel)
        if hue == "red":
            return r > 180 and g < 90 and b < 90
        if hue == "green":
            return g > 180 and r < 90 and b < 90
        if hue == "blue":
            return b > 180 and r < 90 and g < 90
        return r > 180 and g > 180 and b < 90

    hues = ("red", "green", "blue", "yellow")
    notes = []
    red_center = None
    green_center = None
    red_box = None
    for swatch, hue in zip(swatches, hues):
        rx, ry, rw, rh = swatch["rect"]
        x0 = vp_x + rx * sx
        y0 = top + ry * sy
        box_w = rw * sx
        box_h = rh * sy
        cx = int(round(x0 + box_w * 0.5))
        cy = int(round(y0 + box_h * 0.5))
        if hue == "red":
            red_center = (cx, cy)
            red_box = (x0, y0, box_w, box_h)
        elif hue == "green":
            green_center = (cx, cy)
        flat_center = flat_img[cy, cx]
        sdf_center = sdf_img[cy, cx]
        if not saturated(flat_center, hue):
            return False, (f"{hue} flat control center missing: "
                           f"{flat_center.tolist()}")
        if not saturated(sdf_center, hue):
            return False, (f"{hue} SDF center misaligned: "
                           f"{sdf_center.tolist()}")
        if float(np.max(np.abs(sdf_center - flat_center))) > 20.0:
            return False, (f"{hue} SDF center drifted from flat: "
                           f"{sdf_center.tolist()} vs {flat_center.tolist()}")
        bx0 = int(round(x0))
        bx1 = int(round(x0 + box_w))
        by0 = int(round(y0))
        by1 = int(round(y0 + box_h))
        inner = np.abs(
            sdf_img[by0 + 5:by1 - 5, bx0 + 5:bx1 - 5].astype(np.float32)
            - flat_img[by0 + 5:by1 - 5, bx0 + 5:bx1 - 5].astype(np.float32))
        interior = float(inner.mean()) if inner.size else 99.0
        if interior > 4.0:
            return False, (f"{hue} SDF interior mismatch "
                           f"mean={interior:.2f}")
        box = np.abs(
            sdf_img[by0:by1, bx0:bx1].astype(np.float32)
            - flat_img[by0:by1, bx0:bx1].astype(np.float32))
        changed = int((box.max(axis=2) > 10.0).sum()) if box.size else 0
        box_mean = float(box.mean()) if box.size else 0.0
        if box_mean < 4.0 or changed < 100:
            return False, (f"{hue} SDF edge/border path not witnessed "
                           f"mean={box_mean:.2f} changed={changed}")
        edge = np.abs(sdf_img[cy, bx0:bx0 + 3].astype(np.float32)
                      - flat_img[cy, bx0:bx0 + 3].astype(np.float32))
        if float(edge.max()) < 8.0:
            return False, f"{hue} SDF left edge not mapped to swatch bound"
        for label, (px, py) in (
                ("left", (bx0 - 4, cy)), ("right", (bx1 + 4, cy)),
                ("top", (cx, by0 - 4)), ("bottom", (cx, by1 + 4))):
            outside = sdf_img[py, px]
            outside_flat = flat_img[py, px]
            if saturated(outside, hue):
                return False, (f"{hue} SDF fill leaks {label} outside box: "
                               f"{outside.tolist()}")
            if float(np.max(np.abs(outside.astype(np.float32)
                                      - outside_flat.astype(np.float32)))) > 8.0:
                return False, (f"{hue} SDF exterior drifts {label}: "
                               f"{outside.tolist()} vs {outside_flat.tolist()}")
        notes.append(f"{hue} box={box_mean:.1f}/{changed}")

    # Cursor light must follow the mapped window-space cursor on direct SDF.
    with tempfile.TemporaryDirectory(prefix="gx346_sdf_cursor_") as tmp:
        cursor_root = Path(tmp)
        theme_path = cursor_root / "cursor-theme.json"
        theme = json.loads(
            (audit.ROOT / "resources" / "style" / "theme.json").read_text(
                encoding="utf-8"))
        theme["cursorLight"] = {
            "strength": 0.8, "radius": 120.0, "color": [255, 235, 205, 255]}
        theme["core"]["cornerRadius"] = 20.0
        theme["core"]["borderWidth"] = 4.0
        theme_path.write_text(json.dumps(theme), encoding="utf-8")
        cursor_base = {**base, "GX_GUI_SDF": "1",
                       "GX_GUI_THEME": str(theme_path)}
        try:
            on_img, _ = trace_run_shot(
                "--title",
                {**cursor_base,
                 "GX_AI_INPUT": f"1.0 move {red_center[0]} {red_center[1]} 300"},
                110, 100, cursor_root / "on")
            off_img, _ = trace_run_shot(
                "--title",
                {**cursor_base, "GX_AI_INPUT": "1.0 move 10 10 300"},
                110, 100, cursor_root / "off")
        except RuntimeError as error:
            return False, str(error)
    cx, cy = red_center
    gx, gy = green_center
    cursor_roi = 12
    cursor_delta = float(np.abs(
        on_img[cy - cursor_roi:cy + cursor_roi,
               cx - cursor_roi:cx + cursor_roi]
        - off_img[cy - cursor_roi:cy + cursor_roi,
                  cx - cursor_roi:cx + cursor_roi]).mean())
    far_delta = float(np.abs(
        on_img[gy - cursor_roi:gy + cursor_roi,
               gx - cursor_roi:gx + cursor_roi]
        - off_img[gy - cursor_roi:gy + cursor_roi,
                  gx - cursor_roi:gx + cursor_roi]).mean())
    if cursor_delta < 20.0:
        return False, (f"direct SDF cursor light missed mapped swatch "
                       f"center delta={cursor_delta:.2f}")
    ratio = far_delta / cursor_delta if cursor_delta > 0.0 else 0.0
    if far_delta < 1.0 or ratio < 0.03 or ratio > 0.30:
        return False, (f"direct SDF cursor-light falloff wrong: "
                       f"center={cursor_delta:.2f} far={far_delta:.2f} "
                       f"ratio={ratio:.3f}")
    # Pronounced themed radius/border must be scaled into framebuffer pixels.
    ix0 = int(red_box[0])
    iy0 = int(red_box[1])
    edge_offset = int(np.ceil(4.0 * sx)) + 1
    corner_offset = int(round(20.0 * sx * 0.293)) + 1
    style_edge = off_img[cy, ix0 + edge_offset]
    if not saturated(style_edge, "red"):
        return False, (f"SDF border width not scaled: edge pixel "
                       f"offset={edge_offset} {style_edge.tolist()}")
    style_corner = off_img[iy0 + corner_offset, ix0 + corner_offset]
    if float(np.mean(style_corner)) < 110.0:
        return False, (f"SDF corner radius not scaled: corner pixel "
                       f"offset={corner_offset} {style_corner.tolist()}")
    notes.append(f"cursor={cursor_delta:.1f}/{far_delta:.1f}")
    notes.append(f"style_edge={style_edge.tolist()} style_corner={style_corner.tolist()}")
    return True, ("docked direct SDF swatches stay inside mapped bounds "
                  "with interior/edge/exterior, cursor-light/falloff and "
                  "radius/border witnesses (" + ", ".join(notes) + ")")


#ai: idea=GX-I347 — asymmetric top inset must place flat/SDF and direct/buffered
#   native output at the shared top-down viewport coordinates.
def row_asymmetric_viewport_gui(rows):
    top_inset = 80.0
    base = {
        "GX_TOOLS_OPEN": "editor",
        "GX_TOUR": "0",
        "GX_GUI_TEMPLATE_FORCE": "GUITESTER",
        "GX_GUI_TEST_TOP_INSET": f"{top_inset:.0f}",
    }
    variants = (
        ("direct-flat", {"GX_GUI_TEST_DIRECT_CANVAS": "2", "GX_GUI_SDF": "0"}),
        ("direct-sdf", {"GX_GUI_TEST_DIRECT_CANVAS": "2", "GX_GUI_SDF": "1"}),
        ("buffered-flat", {"GX_GUI_SDF": "0"}),
        ("buffered-sdf", {"GX_GUI_SDF": "1"}),
    )
    captures = {}
    with tempfile.TemporaryDirectory(prefix="gx347_viewport_") as tmp:
        root = Path(tmp)
        for tag, extra in variants:
            try:
                captures[tag] = trace_run_shot(
                    "--title", {**base, **extra}, 110, 90, root / tag)
            except RuntimeError as error:
                return False, f"{tag}: {error}"
    for tag, (_, log) in captures.items():
        if ("Tools: GUI editor open" not in log
                or "GUI audit: viewport top inset=80" not in log):
            return False, f"{tag}: top-inset/editor trace missing"
        direct = "direct" in tag
        has_direct = "GUI audit: direct canvas 2 unbuffered" in log
        if has_direct != direct:
            return False, f"{tag}: direct-unbuffered trace mismatch"
    log = captures["direct-sdf"][1]
    dock = DOCK_GEOMETRY_RE.search(log)
    screen = SETTINGS_SCREEN_RE.search(log)
    if not dock or not screen:
        return False, "top-inset geometry/screen trace missing"
    win_w, win_h, left = (float(value) for value in dock.groups())
    logical_w, logical_h = (float(value) for value in screen.groups())
    usable = win_w - left - EDITOR_DOCK_RIGHT_INSET
    avail_h = win_h - top_inset
    scale = min(usable / logical_w, avail_h / logical_h, 1.0)
    vp_w = int(logical_w * scale)
    vp_h = int(logical_h * scale)
    vp_x = int(left)
    box_y = top_inset + (avail_h - logical_h * scale) * 0.5
    gl_y = int(win_h) - int(box_y + logical_h * scale)
    top = int(win_h) - gl_y - vp_h
    old_top = int(win_h) - int(box_y) - vp_h
    shift = top - old_top
    if vp_w <= 0 or vp_h <= 0 or shift < 40:
        return False, (f"top-inset viewport geometry invalid "
                       f"vp={vp_w}x{vp_h} shift={shift}")
    sx = vp_w / logical_w
    sy = vp_h / logical_h

    def saturated(pixel, hue):
        r, g, b = (float(value) for value in pixel)
        if hue == "red":
            return r > 180 and g < 90 and b < 90
        if hue == "green":
            return g > 180 and r < 90 and b < 90
        if hue == "blue":
            return b > 180 and r < 90 and g < 90
        return r > 180 and g > 180 and b < 90

    elements = parse_elements(log)
    by_id = {}
    for element in elements:
        if element["canvas"] == 2 and element["visible"]:
            by_id[element["element"]] = element
    swatches = sorted(
        (element for element in by_id.values()
         if element["rect"][1] == 58.0
         and element["rect"][2] == 192.0
         and element["rect"][3] == 58.0),
        key=lambda element: element["rect"][0])
    if len(swatches) != 4:
        return False, f"GuiTester swatch row missing ({len(swatches)}/4)"
    hues = ("red", "green", "blue", "yellow")
    centers = []
    for swatch, hue in zip(swatches, hues):
        rx, ry, rw, rh = swatch["rect"]
        x0 = vp_x + rx * sx
        y0 = top + ry * sy
        box_w = rw * sx
        box_h = rh * sy
        centers.append((hue, int(round(x0 + box_w * 0.5)),
                        int(round(y0 + box_h * 0.5)),
                        int(round(x0)), int(round(y0)),
                        max(1, int(round(box_w))), max(1, int(round(box_h)))))
    for tag, (img, _) in captures.items():
        for hue, cx, cy, bx0, by0, box_w, box_h in centers:
            pixel = img[cy, cx]
            if not saturated(pixel, hue):
                return False, (f"{tag}: {hue} center displaced from mapped "
                               f"viewport at ({cx},{cy}): {pixel.tolist()}")
            stale_y = cy - shift
            if stale_y >= 0 and saturated(img[stale_y, cx], hue):
                return False, (f"{tag}: {hue} remains at old displaced "
                               f"position ({cx},{stale_y})")
    for mode in ("direct", "buffered"):
        flat_img = captures[f"{mode}-flat"][0]
        sdf_img = captures[f"{mode}-sdf"][0]
        for hue, cx, cy, bx0, by0, box_w, box_h in centers:
            flat_center = flat_img[cy, cx]
            sdf_center = sdf_img[cy, cx]
            if float(np.max(np.abs(sdf_center - flat_center))) > 20.0:
                return False, (f"{mode} SDF center drifted under top inset: "
                               f"{sdf_center.tolist()} vs {flat_center.tolist()}")
            by1 = min(by0 + box_h, sdf_img.shape[0])
            bx1 = min(bx0 + box_w, sdf_img.shape[1])
            box = np.abs(
                sdf_img[by0:by1, bx0:bx1].astype(np.float32)
                - flat_img[by0:by1, bx0:bx1].astype(np.float32))
            changed = int((box.max(axis=2) > 10.0).sum()) if box.size else 0
            box_mean = float(box.mean()) if box.size else 0.0
            if box_mean < 4.0 or changed < 100:
                return False, (f"{mode} SDF edges missing under top inset "
                               f"({hue} mean={box_mean:.2f} changed={changed})")
    checkbox = find_prefix(list(by_id.values()), "[", canvas=2)
    if checkbox is None:
        return False, "GuiTester checkbox missing under top inset"
    _, flat_log = captures["direct-flat"]
    flat_screen = SETTINGS_SCREEN_RE.search(flat_log)
    flat_window = SETTINGS_WINDOW_RE.search(flat_log)
    if not flat_screen or not flat_window:
        return False, "top-inset clip screen/window trace missing"
    logical_w, logical_h = (
        float(value) for value in flat_screen.groups())
    clip_win_w, clip_win_h = (
        float(value) for value in flat_window.groups())
    wa = clip_win_w / (clip_win_h - top_inset)
    sa = logical_w / logical_h
    if wa > sa + 0.001:
        clip_w = (clip_win_h - top_inset) * sa
        clip_x = (clip_win_w - clip_w) * 0.5
        clip_h = clip_win_h - top_inset
    else:
        clip_w = clip_win_w
        clip_x = 0.0
        clip_h = clip_win_w / sa
    clip_sx = clip_w / logical_w
    clip_sy = clip_h / logical_h
    clip_y = top_inset + ((clip_win_h - top_inset) - clip_h) * 0.5

    def to_window(lx, ly):
        return (int(round(clip_x + lx * clip_sx)),
                int(round(clip_y + ly * clip_sy)))

    x, y, width, height = checkbox["rect"]
    visible_logical = (x + width * 0.5, y + height * 0.25)
    clipped_logical = (x + width * 0.5, y + height * 0.75)
    visible_point = to_window(*visible_logical)
    clipped_point = to_window(*clipped_logical)
    clip = f"2,{int(round(x))},{int(round(y))}," \
        f"{max(4, int(width))},{max(2, int(height * 0.5))}"
    clip_base = {
        "GX_GUI_TEMPLATE_FORCE": "GUITESTER",
        "GX_GUI_TEST_TOP_INSET": f"{top_inset:.0f}",
        "GX_GUI_TEST_DIRECT_CANVAS": "2",
        "GX_GUI_SDF": "0",
    }
    before = checkbox["text"].strip()
    with tempfile.TemporaryDirectory(prefix="gx347_clip_") as tmp:
        clip_root = Path(tmp)
        try:
            base_img, _ = trace_run_shot(
                "--title", clip_base, 40, 30, clip_root / "base")
            clipped_over = {
                **clip_base, "GX_GUI_TEST_CLIP": clip,
                "GX_AI_INPUT": click_point(
                    1.0, clipped_point[0], clipped_point[1])}
            clipped_img, clipped_log = trace_run_shot(
                "--title", clipped_over, frames_for(1.3), 30,
                clip_root / "clipped")
            visible_over = {
                **clip_base, "GX_GUI_TEST_CLIP": clip,
                "GX_AI_INPUT": click_point(
                    1.0, visible_point[0], visible_point[1])}
            visible_code, visible_log = trace_run(
                "--title", visible_over, frames_for(1.3))
        except RuntimeError as error:
            return False, str(error)
    if visible_code != 0:
        return False, f"top-inset clip click run exited {visible_code}"
    if any(event["type"] == "click" and event["detail"] == before
           for event in parse_events(clipped_log)):
        return False, "top-inset clipped half still clicked"
    if any(element["canvas"] == 2
           and element["text"].strip().startswith("[X]")
           for element in parse_elements(clipped_log)):
        return False, "top-inset clipped half toggled checkbox"
    visible_delta = float(np.abs(
        clipped_img[visible_point[1] - 2:visible_point[1] + 3,
                   visible_point[0] - 2:visible_point[0] + 3]
        - base_img[visible_point[1] - 2:visible_point[1] + 3,
                   visible_point[0] - 2:visible_point[0] + 3]
    ).mean())
    clipped_delta = float(np.abs(
        clipped_img[clipped_point[1] - 2:clipped_point[1] + 3,
                    clipped_point[0] - 2:clipped_point[0] + 3]
        - base_img[clipped_point[1] - 2:clipped_point[1] + 3,
                   clipped_point[0] - 2:clipped_point[0] + 3]
    ).mean())
    if visible_delta > 2.0 or clipped_delta < 15.0:
        return False, (f"top-inset horizontal clip paint mismatch "
                       f"(visible {visible_delta:.1f}, "
                       f"clipped {clipped_delta:.1f})")
    if not any(event["type"] == "click" and event["detail"] == before
               for event in parse_events(visible_log)):
        return False, "top-inset visible half click missing"
    if not any(element["canvas"] == 2
               and element["text"].strip().startswith("[X]")
               for element in parse_elements(visible_log)):
        return False, "top-inset visible half click did not toggle"
    return True, (f"top-down viewport inset {top_inset:.0f}px maps direct/"
                  f"buffered flat/SDF swatches, old position miss "
                  f"{shift}px and horizontal scissor/pick half span "
                  f"({visible_delta:.1f}/{clipped_delta:.1f}; " + ", ".join(
                      f"{tag}=ok" for tag, _ in variants) + ")")


#ai: GX-I311 — ViewportGrid shows four labelled camera tiles with explicit
#  unavailable-view identity when the renderer grid is not populated.
def row_viewport_grid_labels(rows):
    code, log = trace_run("--title",
                          {"GX_GUI_TEMPLATE_FORCE": "VIEWPORTGRID"}, 90)
    if code != 0:
        return False, f"viewportgrid discovery exited {code}"
    elements = parse_elements(log)
    labels = set()
    unavailable = {}
    for element in elements:
        if element["canvas"] != 2 or not element["visible"]:
            continue
        text = element["text"].strip()
        if text in ("VIEW 1", "VIEW 2", "VIEW 3", "VIEW 4"):
            labels.add(text)
        if text == "renderer preview unavailable":
            unavailable[element["element"]] = element
    ok = (len(labels) == 4 and len(unavailable) == 4
          and all(not element["clickable"] for element in unavailable.values()))
    return ok, "ViewportGrid shows four camera labels and explicit unavailable tile identity"


ROWS = [
    ("title-saves-back", row_title_saves_back),
    ("title-help-back", row_title_help_back),
    ("title-settings-back", row_title_settings_back),
    ("title-demos-back", row_title_demos_back),
    ("title-battle-launch", row_title_battle_launch),
    ("title-gfx-launch", row_title_gfx_launch),
    ("title-background-launch", row_title_background_launch),
    ("title-raymarch-launch", row_title_raymarch_launch),
    ("title-quit-cancel", row_title_quit_cancel),
    ("menu-continue", row_menu_continue),
    ("escape-resume", row_escape_resume),
    ("renderer-direct-dialog", row_renderer_direct_dialog),
    ("direct-glass-scope", row_direct_glass_scope),
    ("glass-clip-restore", row_glass_clip_restore),
    ("shader-loop-scope", row_shader_loop_scope),
    ("shader-clip", row_shader_clip),
    ("canvas-transform", row_canvas_transform),
    ("shape-paint", row_shape_paint),
    ("occlusion-picking", row_occlusion_picking),
    ("native-text-dispatch", row_native_text_dispatch),
    ("textinput-clip", row_textinput_clip),
    ("textinput-caret", row_textinput_caret),
    ("text-ellipsis", row_text_ellipsis),
    ("guitester-checkbox", row_guitester_checkbox),
    ("clip-picking-sdf", row_clip_picking_sdf),
    ("clip-focus-scroll", row_clip_focus_scroll),
    ("settings-toggle", row_settings_toggle),
    ("settings-bind-reset", row_settings_bind_reset),
    ("settings-reset-exit", row_settings_reset_exit),
    ("settings-bind-capture", row_settings_bind_capture),
    ("themlab-samples", row_themlab_samples),
    ("guieditor-paging", row_guieditor_paging),
    ("guieditor-live-sync", row_guieditor_live_sync),
    ("gui-directional-parity", row_gui_directional_parity),
    ("overlay-typography", row_overlay_typography),
    ("visual-polish", row_visual_polish),
    ("spacing-rhythm", row_spacing_rhythm),
    ("settings-refresh", row_settings_refresh),
    ("audit-polish", row_audit_polish),
    ("editor-docked-text", row_editor_docked_text),
    ("direct-sdf-docked", row_direct_sdf_docked),
    ("asymmetric-viewport-gui", row_asymmetric_viewport_gui),
    ("viewport-grid-labels", row_viewport_grid_labels),
]


def main():
    parser = argparse.ArgumentParser(
        description="Drive the canvas GUI through virtual input and assert the "
                    "GUITRACE interaction readout.")
    parser.add_argument("--only", metavar="NAMES",
                        help="comma-separated row names")
    args = parser.parse_args()
    if not audit.BIN.is_file():
        print(f"GUI_INTERACTION_CHECK: FAIL — missing binary: {audit.BIN}",
              file=sys.stderr)
        return 1
    names = {item.strip() for item in args.only.split(",") if item.strip()} \
        if args.only else set()
    known = {name for name, _ in ROWS}
    unknown = sorted(names - known)
    if unknown:
        parser.error("unknown row(s): " + ", ".join(unknown))
    rows = Rows(names)
    try:
        for name, function in ROWS:
            rows.run(name, function)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"GUI_INTERACTION_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    failures = [name for name, ok, _ in rows.results if not ok]
    print(f"\nGUI_INTERACTION_CHECK: {'PASS' if not failures else 'FAIL'} "
          f"({len(rows.results) - len(failures)}/{len(rows.results)} rows)")
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"GUI_INTERACTION_CHECK: FAIL — {exc}", file=sys.stderr)
        sys.exit(1)
