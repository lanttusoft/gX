#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GFX editor narrow-layout gate — pin the scene/preset rows, renderer-lab
#   strip and shortcut footer at 1024x768 and 1600x900, including 150/175%
#   tool text scales. GFX_LAYOUT reports post-layout fit flags; display hidden.
from concurrent.futures import ThreadPoolExecutor
import os
import re
import subprocess
import sys
from pathlib import Path

import audit_common as audit
#ai: GX-I254 — label these layout engine probes in GX_GATE_PROFILE_JSON.
import gate_profile


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build" / "gX_build"
SETTINGS = ROOT / "resources" / "settings.json"
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_DEBUG_", "GX_HDRDUMP_", "GX_LOG_",
    "GX_PHYSICS_", "GX_SKY_", "GX_SYNTH_", "GX_TEXTWRITER_", "GX_THEME_",
    "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_RAW_OUTPUT",
)
#ai: GX-I258 — per-hook frame budgets: layout traces at 30/60, close hooks 3/5/50.
LAYOUT_FRAMES = 65
DOCUMENT_FRAMES = 40
CLOSE_FRAMES = 40
MUTATION_FRAMES = 65
SWITCH_FRAMES = 40
TRACE_RE = re.compile(
    r"GFX_LAYOUT: window=(\d+)x(\d+) scene=(\d+) inspector=(\d+) "
    r"stage=(\d+) viewport=(\d+) pick=(\d+) buttons=(\d+) preset=(\d+) "
    r"presetW=(\d+)/(\d+) labs=(\d+) rows=(\d+) footer=(\d+) (\d+)x(\d+)")
KEYS = ("windowW", "windowH", "scene", "inspector", "stage", "viewport",
        "pick", "buttons", "preset", "presetTextW", "presetFieldW", "labs",
        "rows", "footer", "footerW", "footerH")
GRID_RE = re.compile(
    r"GFX_ASSET_GRID path=(\S+) avail=(\d+) item=(\d+) "
    r"line=(\d+) height=(\d+)")
PICKER_GEOM_RE = re.compile(
    r"EDITOR_PICKER: geometry id=(\S+) window=(\d+),(\d+),(\d+),(\d+) "
    r"items=(\d+)")
PICKER_ITEM_RE = re.compile(
    r"EDITOR_PICKER: item id=(\S+) path=(\S+) avail=(\d+) item=(\d+)")


def strip_scenario_hooks(environment):
    for key in list(environment):
        if (key.startswith(SCENARIO_HOOK_PREFIXES)
                or key in SCENARIO_HOOK_KEYS
                or (key.startswith("GX_") and key.endswith("_DUMP"))):
            environment.pop(key, None)


def scenario_env(overrides=None):
    environment = dict(os.environ)
    audit.strip_hooks(environment)
    strip_scenario_hooks(environment)
    environment.update({
        "DISPLAY": audit.display(),
        "GX_AUDIT_WINDOW": "hidden",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_SKIP_TESTS": "1",
        "GX_DOCK_DISABLE": "1",
        "GX_SCRIPT_STATE": "0",
    })
    for key, value in (overrides or {}).items():
        if value is not None:
            environment[key] = str(value)
    return environment


class ScenarioPool:
    def __init__(self, jobs=PARALLEL_JOBS):
        self.jobs = max(1, int(jobs))
        self._executor = ThreadPoolExecutor(max_workers=self.jobs)
        self._futures = {}

    def submit(self, key, function, *args, **kwargs):
        if key in self._futures:
            raise ValueError(f"duplicate scenario key: {key}")
        self._futures[key] = self._executor.submit(
            function, *args, **kwargs)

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


def run(name, width, height, scale, level, frames=LAYOUT_FRAMES):
    environment = scenario_env({
        "GX_FRAMES": str(frames),
        "GX_UI_SCALE": scale,
        "GX_UI_LEVEL": level,
        "GX_GFX_LAYOUT_TRACE": "1",
    })
    try:
        result = gate_profile.run(
            [str(BIN), "--gfx", "--gfx-editor",
             "--screenWidth", str(width), "--screenHeight", str(height)],
            label=f"layout:{name}",
            cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{name}: {error}") from error
    log = audit.strip_ansi(result.stdout or "")
    if result.returncode != 0:
        raise RuntimeError(f"{name}: editor exited {result.returncode}: "
                           f"{log[-500:]}")
    matches = TRACE_RE.findall(log)
    if not matches:
        raise RuntimeError(f"{name}: GFX_LAYOUT trace missing")
    return dict(zip(KEYS, (int(value) for value in matches[-1])))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_asset_grid(name, width, height, scale, frames=LAYOUT_FRAMES):
    environment = scenario_env({
        "GX_FRAMES": str(frames),
        "GX_UI_SCALE": scale,
        "GX_GFX_LAYOUT_TRACE": "1",
        "GX_GFX_ASSET_BROWSER": "1",
    })
    try:
        result = gate_profile.run(
            [str(BIN), "--gfx", "--gfx-editor",
             "--screenWidth", str(width), "--screenHeight", str(height)],
            label=f"layout-grid:{name}",
            cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{name}: {error}") from error
    log = audit.strip_ansi(result.stdout or "")
    if result.returncode != 0:
        raise RuntimeError(f"{name}: asset browser exited {result.returncode}: "
                           f"{log[-500:]}")
    require("GFX_ASSET_BROWSER: open" in log,
            f"{name}: asset browser did not open")
    rows = GRID_RE.findall(log)
    require(rows, f"{name}: asset grid trace missing")
    for path, avail, item, line, item_height in rows:
        require(int(item) <= int(avail) + 1,
                f"{name}: grid path '{path}' is {item}px in a {avail}px cell")
        require(int(item_height) <= int(line) * 3 // 2 + 1,
                f"{name}: grid path '{path}' wraps to {item_height}px "
                f"(line {line}px)")


def check_preset_picker(name, width, height, scale, frames=LAYOUT_FRAMES):
    environment = scenario_env({
        "GX_FRAMES": str(frames),
        "GX_UI_SCALE": scale,
        "GX_GFX_LAYOUT_TRACE": "1",
        "GX_GFX_PRESET_PICKER": "1",
        "GX_EDITOR_PICKER_TRACE": "1",
    })
    try:
        result = gate_profile.run(
            [str(BIN), "--gfx", "--gfx-editor",
             "--screenWidth", str(width), "--screenHeight", str(height)],
            label=f"layout-picker:{name}",
            cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{name}: {error}") from error
    log = audit.strip_ansi(result.stdout or "")
    if result.returncode != 0:
        raise RuntimeError(f"{name}: preset picker exited {result.returncode}: "
                           f"{log[-500:]}")
    for command in ("gfx.preset.load", "gfx.preset.reload", "gfx.preset.save"):
        require(f"EDITOR_COMMAND: register {command}" in log,
                f"{name}: command {command} was not registered")
    geometry = PICKER_GEOM_RE.search(log)
    require(geometry, f"{name}: picker geometry trace missing")
    _, x0, y0, x1, y1, items = geometry.groups()
    require(int(x0) >= 0 and int(y0) >= 0
            and int(x1) <= width and int(y1) <= height,
            f"{name}: picker window {x0},{y0},{x1},{y1} leaves the display")
    require(int(items) > 0, f"{name}: picker has no preset items")
    rows = PICKER_ITEM_RE.findall(log)
    require(rows, f"{name}: picker item trace missing")
    for _, path, avail, item in rows:
        require(int(item) <= int(avail) + 16,
                f"{name}: picker path '{path}' is {item}px in a {avail}px row")


def check_preset_document(name, frames=DOCUMENT_FRAMES):
    environment = scenario_env({
        "GX_FRAMES": str(frames),
        "GX_UI_SCALE": "1.00",
        "GX_GFX_LAYOUT_TRACE": "1",
        "GX_GFX_PRESET_TOUCH": "1",
        "GX_GFX_PRESET_LOAD": "resources/tools/gfx_showcase.json",
        "GX_GFX_PRESET_CLOSE": "1",
    })
    try:
        result = gate_profile.run(
            [str(BIN), "--gfx", "--gfx-editor",
             "--screenWidth", "1024", "--screenHeight", "768"],
            label=f"layout-document:{name}",
            cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{name}: {error}") from error
    log = audit.strip_ansi(result.stdout or "")
    if result.returncode != 0:
        raise RuntimeError(f"{name}: document run exited {result.returncode}: "
                           f"{log[-500:]}")
    require("EDITOR_DOCUMENT: dirty id=gfx.preset" in log,
            f"{name}: preset document did not become dirty")
    require("EDITOR_DOCUMENT: clean id=gfx.preset" in log,
            f"{name}: preset load did not clear dirty state")
    require("GFX_PRESET: close guard=clean" in log,
            f"{name}: clean preset did not allow close")


def check_preset_close(name, frames=CLOSE_FRAMES):
    environment = scenario_env({
        "GX_FRAMES": str(frames),
        "GX_UI_SCALE": "1.00",
        "GX_GFX_LAYOUT_TRACE": "1",
        "GX_GFX_PRESET_TOUCH": "1",
        "GX_GFX_PRESET_CLOSE": "1",
        "GX_EDITOR_MODAL_TRACE": "1",
        "GX_EDITOR_INPUT_TRACE": "1",
    })
    try:
        result = gate_profile.run(
            [str(BIN), "--gfx", "--gfx-editor",
             "--screenWidth", "1024", "--screenHeight", "768"],
            label=f"layout-close:{name}",
            cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{name}: {error}") from error
    log = audit.strip_ansi(result.stdout or "")
    if result.returncode != 0:
        raise RuntimeError(f"{name}: close guard run exited {result.returncode}: "
                           f"{log[-500:]}")
    require("GFX_PRESET: close blocked dirty" in log,
            f"{name}: dirty preset allowed close")
    require("GFX_PRESET: close guard=dirty" in log,
            f"{name}: dirty close guard trace missing")
    require("GFX_PRESET: close prompt" in log,
            f"{name}: dirty close did not open the prompt")
    require("EDITOR_MODAL: open id=gfx.close" in log,
            f"{name}: dirty close did not register a modal")
    require("EDITOR_INPUT: owner=modal reason=gfx.close" in log,
            f"{name}: dirty close did not raise the modal input owner")


def check_preset_mutation(name, extra, marker, frames=MUTATION_FRAMES):
    environment = scenario_env({
        "GX_FRAMES": str(frames),
        "GX_UI_SCALE": "1.00",
        "GX_UI_LEVEL": "advanced",
        "GX_EDITOR_HOST": "1",
        "GX_EDITOR_CLOSE": "1",
        "GX_EDITOR_CLOSE_TRACE": "1",
        "GX_EDITOR_MODAL_TRACE": "1",
        "GX_EDITOR_INPUT_TRACE": "1",
    })
    environment.update(extra)
    try:
        result = gate_profile.run(
            [str(BIN), "--gfx", "--gfx-editor",
             "--screenWidth", "1024", "--screenHeight", "768"],
            label=f"layout-mutation:{name}",
            cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{name}: {error}") from error
    log = audit.strip_ansi(result.stdout or "")
    if result.returncode != 0:
        raise RuntimeError(f"{name}: mutation run exited {result.returncode}: "
                           f"{log[-500:]}")
    require(marker in log, f"{name}: real mutation was not applied")
    require("GFX_PRESET: close blocked dirty" in log,
            f"{name}: mutation did not mark the preset dirty")
    require("EDITOR_CLOSE_GUARD: veto id=gfx.preset" in log,
            f"{name}: dirty mutation bypassed the close-guard registry")
    require("GFX_PRESET: close prompt" in log,
            f"{name}: dirty mutation did not open the prompt")
    require("Tools: runtime tools closed" not in log,
            f"{name}: dirty mutation allowed teardown")


def check_preset_switch(name, dirty, frames=SWITCH_FRAMES):
    environment = scenario_env({
        "GX_FRAMES": str(frames),
        "GX_UI_SCALE": "1.00",
        "GX_GFX_LAYOUT_TRACE": "1",
        "GX_EDITOR_HOST": "1",
        "GX_EDITOR_SUITE_SWITCH": "Sky",
        "GX_EDITOR_MODAL_TRACE": "1",
        "GX_EDITOR_INPUT_TRACE": "1",
        "GX_EDITOR_CLOSE_TRACE": "1",
    })
    if dirty:
        environment["GX_GFX_PRESET_TOUCH"] = "1"
    try:
        result = gate_profile.run(
            [str(BIN), "--gfx", "--gfx-editor",
             "--screenWidth", "1024", "--screenHeight", "768"],
            label=f"layout-switch:{name}",
            cwd=str(ROOT), env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{name}: {error}") from error
    log = audit.strip_ansi(result.stdout or "")
    if result.returncode != 0:
        raise RuntimeError(f"{name}: workspace switch run exited "
                           f"{result.returncode}: {log[-500:]}")
    if dirty:
        require("GFX_PRESET: close blocked dirty" in log,
                f"{name}: dirty preset allowed a workspace switch")
        require("EDITOR_HOST: workspace blocked=dirty" in log,
                f"{name}: workspace switch did not report the dirty block")
        require("GFX_PRESET: close prompt" in log,
                f"{name}: dirty switch did not open the close prompt")
        require("EDITOR_MODAL: open id=gfx.close" in log,
                f"{name}: dirty switch did not register a modal")
        require("EDITOR_INPUT: owner=modal reason=gfx.close" in log,
                f"{name}: dirty switch did not raise the modal input owner")
        require("EDITOR_CLOSE_GUARD: veto id=gfx.preset" in log,
                f"{name}: dirty switch bypassed the close-guard registry")
        require("EDITOR_HOST: workspace=Sky" not in log,
                f"{name}: workspace switched despite the dirty preset")
    else:
        require("EDITOR_HOST: workspace=Sky" in log,
                f"{name}: clean workspace switch did not complete")
        require("EDITOR_MODAL: open id=gfx.close" not in log,
                f"{name}: clean switch registered a close modal")


def check_common(name, row, width, height, minimum_stage):
    require(row["windowW"] == width and row["windowH"] == height,
            f"{name}: unexpected window {row['windowW']}x{row['windowH']}")
    require(row["scene"] > 0 and row["inspector"] > 0,
            f"{name}: side panels did not resolve")
    require(row["stage"] >= minimum_stage,
            f"{name}: stage is only {row['stage']}px")
    for key in ("pick", "buttons", "preset", "labs"):
        require(row[key] == 1, f"{name}: {key} row clips")
    require(row["presetTextW"] <= row["presetFieldW"],
            f"{name}: preset path {row['presetTextW']}px exceeds the "
            f"{row['presetFieldW']}px field")


def main():
    if not BIN.is_file():
        print("GFX_EDITOR_LAYOUT_CHECK: FAIL — missing binary", file=sys.stderr)
        return 1
    before = SETTINGS.read_bytes() if SETTINGS.exists() else None
    settings_ok = True
    failure = None
    scenarios = ScenarioPool()
    failed = False
    try:
        tasks = (
            ("1024-125", run, "1024-125", 1024, 768, "1.25", "advanced"),
            ("1024-100", run, "1024-100", 1024, 768, "1.00", "advanced"),
            ("1024-150", run, "1024-150", 1024, 768, "1.50", "advanced"),
            ("1024-175-expert", run, "1024-175-expert", 1024, 768,
             "1.75", "expert"),
            ("asset-1024-100", check_asset_grid, "asset-1024-100",
             1024, 768, "1.00"),
            ("asset-1024-175", check_asset_grid, "asset-1024-175",
             1024, 768, "1.75"),
            ("preset-1024-100", check_preset_picker, "preset-1024-100",
             1024, 768, "1.00"),
            ("preset-1024-175", check_preset_picker, "preset-1024-175",
             1024, 768, "1.75"),
            ("preset-document", check_preset_document, "preset-document"),
            ("preset-close-dirty", check_preset_close, "preset-close-dirty"),
            ("preset-close-camera", check_preset_mutation,
             "preset-close-camera", {"GX_GFX_CAMERA_TEST": "1"},
             "GFX_CAMERA_TEST: added count="),
            ("preset-close-fog", check_preset_mutation,
             "preset-close-fog",
             {"GX_GFX_PANEL_LABS": "0x8", "GX_GFX_FOG_TEST": "1"},
             "GFX_FOG_TEST: visible defaults set"),
            ("preset-close-feature", check_preset_mutation,
             "preset-close-feature",
             {"GX_GFX_PANEL_LABS": "0x20", "GX_GFX_FEATURE_TEST": "1"},
             "GFX_FEATURE_TEST: toggled bloom"),
            ("preset-switch-dirty", check_preset_switch,
             "preset-switch-dirty", True),
            ("preset-switch-clean", check_preset_switch,
             "preset-switch-clean", False),
            ("1600-125", run, "1600-125", 1600, 900, "1.25", "advanced"),
        )
        for key, function, *args in tasks:
            scenarios.submit(key, function, *args)
        narrow = scenarios.result("1024-125")
        check_common("1024-125", narrow, 1024, 768, 300)
        require(narrow["footer"] == 1,
                f"1024-125: footer mode {narrow['footer']} is not minimal")
        require(narrow["footerH"] <= 80,
                f"1024-125: minimal footer is {narrow['footerH']}px tall")
        require(narrow["footerW"] <= narrow["stage"],
                "1024-125: footer is wider than the stage")

        base = scenarios.result("1024-100")
        check_common("1024-100", base, 1024, 768, 300)
        require(base["footer"] == 1,
                f"1024-100: footer mode {base['footer']} is not minimal")
        require(base["footerH"] <= 60,
                f"1024-100: minimal footer is {base['footerH']}px tall")

        middle = scenarios.result("1024-150")
        check_common("1024-150", middle, 1024, 768, 200)
        require(middle["footer"] == 0,
                "1024-150: footer should yield the stage")

        large = scenarios.result("1024-175-expert")
        check_common("1024-175-expert", large, 1024, 768, 150)
        require(large["rows"] >= 3,
                f"1024-175-expert: lab strip only used {large['rows']} rows")
        require(large["footer"] == 0,
                "1024-175-expert: footer should yield the stage")

        scenarios.result("asset-1024-100")
        scenarios.result("asset-1024-175")
        scenarios.result("preset-1024-100")
        scenarios.result("preset-1024-175")
        scenarios.result("preset-document")
        scenarios.result("preset-close-dirty")
        scenarios.result("preset-close-camera")
        scenarios.result("preset-close-fog")
        scenarios.result("preset-close-feature")
        scenarios.result("preset-switch-dirty")
        scenarios.result("preset-switch-clean")

        wide = scenarios.result("1600-125")
        check_common("1600-125", wide, 1600, 900, 600)
        require(wide["footer"] == 2,
                f"1600-125: footer mode {wide['footer']} is not compact")
        require(wide["footerH"] <= 100,
                f"1600-125: footer is {wide['footerH']}px tall")
        require(wide["footerW"] <= wide["stage"],
                "1600-125: footer is wider than the stage")
    except RuntimeError as error:
        failed = True
        failure = str(error)
    except BaseException:
        failed = True
        raise
    finally:
        try:
            try:
                scenarios.close(cancel=failed)
            except Exception as error:
                message = str(error) or type(error).__name__
                if failed:
                    print(f"GFX_EDITOR_LAYOUT_CHECK: FAIL — {message}",
                          file=sys.stderr)
                elif failure is None:
                    failure = message
                else:
                    print(f"GFX_EDITOR_LAYOUT_CHECK: FAIL — {message}",
                          file=sys.stderr)
        finally:
            after = SETTINGS.read_bytes() if SETTINGS.exists() else None
            if after != before:
                settings_ok = False
    if not settings_ok:
        print("GFX_EDITOR_LAYOUT_CHECK: FAIL — resources/settings.json changed",
              file=sys.stderr)
        return 1
    if failure is not None:
        print(f"GFX_EDITOR_LAYOUT_CHECK: FAIL — {failure}", file=sys.stderr)
        return 1
    print("GFX_EDITOR_LAYOUT_CHECK: PASS scene/preset/lab rows fit at "
          "1024/1600 and 100/125/150/175% scale; the 1024 footer is condensed; "
          "asset paths ellipsize, preset picker rows fit, preset dirty state "
          "clears on load and dirty close prompts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
