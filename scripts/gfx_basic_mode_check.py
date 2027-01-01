#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GFX editor Basic-mode gate. Pins the visible basic labs/sections, rejects
#   advanced/expert leakage, checks the basic layout at 100/175% and combines
#   the static hierarchy inventory. No default UI level change.
"""Check the GFX editor Basic surface and layout at 100/175% scale."""

from concurrent.futures import ThreadPoolExecutor, wait as wait_for_futures
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

import audit_common as audit
import gfx_layout_analyzer as hierarchy


ROOT = audit.ROOT
BIN = audit.BIN
OUT = audit.SCRATCH / "gfx_basic_mode"
WIDTH = 1024
HEIGHT = 768
FRAME = 80
LAB_RE = re.compile(
    r"GFX_UI_LAB: level=(\w+) name=(\S+) min=(\w+) visible=(\d)")
SECTION_RE = re.compile(
    r"GFX_UI_SECTION: level=(\w+) name=(\S+) min=(\w+) visible=(\d)")
LAYOUT_RE = re.compile(
    r"GFX_LAYOUT: window=(\d+)x(\d+) scene=(\d+) inspector=(\d+) "
    r"stage=(\d+) viewport=(\d+) pick=(\d+) buttons=(\d+) preset=(\d+) "
    r"presetW=(\d+)/(\d+) labs=(\d+) rows=(\d+) footer=(\d+) (\d+)x(\d+)")
ESSENTIAL_LABS = ("Models", "Sky", "World", "FX", "Lights", "Render")
HIDDEN_LABS = ("Water", "Particles", "Refl", "Ray", "Debug")
ESSENTIAL_SECTIONS = ("bloom", "look", "ssao", "quality", "reflection_basic")
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_CUBEMAP_", "GX_CURSOR_", "GX_DEBUG_", "GX_DOCK_",
    "GX_GLASS_", "GX_HDRDUMP_", "GX_LED_", "GX_LOG_",
    "GX_MATERIAL_DEBUG_", "GX_PHYSICS_", "GX_SCRIPT_", "GX_SKY_",
    "GX_SSR_", "GX_SYNTH_", "GX_TEXTURE_", "GX_TEXTWRITER_", "GX_THEME_",
    "GX_WATER_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_REFLECTION_DEBUG", "GX_RAW_OUTPUT",
    "GX_RUN_TESTS", "GX_NO_TEXTURE_DDS", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
CAPTURE_CASES = (
    ("basic-100", "1.00", None, "basic"),
    ("basic-175", "1.75", None, "basic"),
    ("basic-reflection", "1.00", {
        "GX_GFX_REFLECT_FOCUS": "1",
        "GX_GFX_REFLECT_TRACE": "1",
    }, "basic"),
    ("basic-default", "1.00", None, None),
)


def strip_scenario_hooks(environment):
    for key in list(environment):
        if (key.startswith(SCENARIO_HOOK_PREFIXES)
                or key in SCENARIO_HOOK_KEYS
                or (key.startswith("GX_") and key.endswith("_DUMP"))):
            environment.pop(key, None)


def scenario_env(overrides=None):
    environment = audit.scene_env({}, clean=True)
    strip_scenario_hooks(environment)
    environment["GX_SCRIPT_STATE"] = "0"
    environment["GX_SKIP_TESTS"] = "1"
    environment.pop("GX_EDITOR_DEFAULT_SCENE", None)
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
        executor = self._executor
        interrupted = None
        while True:
            try:
                if cancel:
                    for future in self._futures.values():
                        future.cancel()
                pending = [
                    future for future in self._futures.values()
                    if not future.cancelled() and not future.done()
                ]
                if pending:
                    wait_for_futures(pending)
                    continue
                executor.shutdown(wait=True, cancel_futures=cancel)
                break
            except (KeyboardInterrupt, SystemExit) as error:
                if interrupted is None:
                    interrupted = error
                cancel = True
        self._executor = None
        if interrupted is not None:
            raise interrupted

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close(cancel=exc_type is not None)
        return False


def run(tag, scale, binary, extra=None, force_level="basic"):
    environment = scenario_env({
        "GX_AUDIT_WINDOW": "hidden",
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_SKIP_TESTS": "1",
        "GX_DOCK_DISABLE": "1",
        "GX_FRAMES": str(FRAME),
        "GX_UI_SCALE": scale,
        "GX_GFX_PANEL_LABS": "0x3f",
        "GX_UI_TRACE": "1",
        "GX_GFX_LAYOUT_TRACE": "1",
    })
    if force_level:
        environment["GX_UI_LEVEL"] = force_level
    else:
        environment.pop("GX_UI_LEVEL", None)
    if extra:
        for key, value in extra.items():
            if value is not None:
                environment[key] = str(value)
    result = subprocess.run(
        [str(binary), "--gfx", "--gfx-editor",
         "--screenWidth", str(WIDTH), "--screenHeight", str(HEIGHT)],
        cwd=str(ROOT), env=environment, text=True, encoding="utf-8",
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    log = audit.strip_ansi(result.stdout or "")
    (OUT / f"{tag}.log").parent.mkdir(parents=True, exist_ok=True)
    (OUT / f"{tag}.log").write_text(log, encoding="utf-8")
    if result.returncode != 0:
        raise RuntimeError(f"{tag}: editor exited {result.returncode}: "
                           f"{log[-500:]}")
    if "GL_INVALID_OPERATION" in log or "0x502" in log:
        raise RuntimeError(f"{tag}: GL error in the basic editor surface")
    return log


def capture_cases(binary, consume=None):
    scenarios = None
    failed = False
    submitted = []
    pending_error = None
    logs = {}
    try:
        scenarios = ScenarioPool()
        for tag, scale, extra, force_level in CAPTURE_CASES:
            try:
                scenarios.submit(
                    tag, run, tag, scale, binary, extra, force_level)
                submitted.append(tag)
            except Exception as error:
                pending_error = error
                break
        for tag in submitted:
            logs[tag] = scenarios.result(tag)
            if consume is not None:
                consume(tag, logs[tag])
        if pending_error is not None:
            raise pending_error
    except BaseException:
        failed = True
        raise
    finally:
        try:
            if scenarios is not None:
                scenarios.close(cancel=failed)
        except Exception as error:
            message = str(error) or type(error).__name__
            if failed:
                print(f"GFX_BASIC_MODE_CHECK: FAIL — {message}",
                      file=sys.stderr)
            else:
                raise RuntimeError(message) from error
    return logs


def parse(log):
    labs = [{
        "level": match.group(1),
        "name": match.group(2),
        "min": match.group(3),
        "visible": match.group(4) == "1",
    } for match in LAB_RE.finditer(log)]
    sections = [{
        "level": match.group(1),
        "name": match.group(2),
        "min": match.group(3),
        "visible": match.group(4) == "1",
    } for match in SECTION_RE.finditer(log)]
    layout_rows = LAYOUT_RE.findall(log)
    layout = None
    if layout_rows:
        values = [int(value) for value in layout_rows[-1]]
        keys = ("windowW", "windowH", "scene", "inspector", "stage",
                "viewport", "pick", "buttons", "preset", "presetTextW",
                "presetFieldW", "labs", "rows", "footer", "footerW",
                "footerH")
        layout = dict(zip(keys, values))
    return {"labs": labs, "sections": sections, "layout": layout}


def validate_surface(parsed):
    if not parsed["labs"]:
        raise RuntimeError("no lab visibility traces")
    if not parsed["sections"]:
        raise RuntimeError("no section visibility traces")
    visible_advanced = [
        item for item in parsed["labs"] + parsed["sections"]
        if item["visible"] and item["min"] != "Basic"
    ]
    if visible_advanced:
        names = ", ".join(f"{item['name']}({item['min']})"
                          for item in visible_advanced)
        raise RuntimeError(f"advanced/expert surface visible in Basic: {names}")
    visible_labs = {item["name"] for item in parsed["labs"] if item["visible"]}
    hidden_labs = {item["name"] for item in parsed["labs"] if not item["visible"]}
    for name in ESSENTIAL_LABS:
        if name not in visible_labs:
            raise RuntimeError(f"essential basic lab missing: {name}")
    for name in HIDDEN_LABS:
        if name in visible_labs:
            raise RuntimeError(f"advanced lab visible in Basic: {name}")
    visible_sections = {item["name"] for item in parsed["sections"]
                        if item["visible"]}
    for name in ESSENTIAL_SECTIONS:
        if name not in visible_sections:
            raise RuntimeError(f"essential basic section missing: {name}")
    return {
        "visible_labs": sorted(visible_labs),
        "hidden_labs": sorted(hidden_labs),
        "visible_sections": sorted(visible_sections),
    }


def validate_reflection(parsed, log):
    #ai: Basic keeps the four-mode selector and hides the eight-mode matrix.
    basic = [item for item in parsed["sections"]
             if item["name"] == "reflection_basic"]
    advanced = [item for item in parsed["sections"]
                if item["name"] == "reflection_advanced"]
    if not basic or not basic[-1]["visible"]:
        raise RuntimeError("Basic reflection section is not visible")
    if advanced and advanced[-1]["visible"]:
        raise RuntimeError("Advanced reflection section is visible in Basic")
    if "GFX_REFLECT_BASIC_MODE:" not in log:
        raise RuntimeError("Basic reflection selector was not drawn")
    if "GFX_REFLECT_MODE:" in log:
        raise RuntimeError("Advanced reflection matrix was drawn in Basic")


def validate_layout(parsed, label):
    layout = parsed["layout"]
    if not layout:
        raise RuntimeError(f"{label}: GFX_LAYOUT trace missing")
    if layout["windowW"] != WIDTH or layout["windowH"] != HEIGHT:
        raise RuntimeError(f"{label}: window size mismatch")
    if layout["labs"] != 1 or layout["rows"] < 1:
        raise RuntimeError(f"{label}: basic lab strip does not fit")
    if layout["pick"] != 1 or layout["buttons"] != 1 or layout["preset"] != 1:
        raise RuntimeError(f"{label}: basic scene/preset row clips")
    if layout["stage"] < 150:
        raise RuntimeError(f"{label}: stage only {layout['stage']}px")
    if layout["presetTextW"] > layout["presetFieldW"]:
        raise RuntimeError(f"{label}: preset path exceeds its field")
    return layout


def checks(out, binary):
    out.mkdir(parents=True, exist_ok=True)
    report = {}

    def consume_case(tag, log):
        parsed = parse(log)
        if tag == "basic-100":
            surface = validate_surface(parsed)
            layout = validate_layout(parsed, "basic-100")
            report["basic-100"] = {"surface": surface, "layout": layout}
        elif tag == "basic-175":
            surface = validate_surface(parsed)
            layout = validate_layout(parsed, "basic-175")
            report["basic-175"] = {"surface": surface, "layout": layout}
        elif tag == "basic-reflection":
            validate_surface(parsed)
            validate_reflection(parsed, log)
            report["basic-reflection"] = {"selector": "basic"}
        else:
            #ai: out-of-box — no GX_UI_LEVEL override and no persisted
            #   settings file must resolve to Basic, not headless Advanced.
            validate_surface(parsed)
            levels = {
                item["level"] for item in parsed["labs"] + parsed["sections"]}
            if levels != {"Basic"}:
                raise RuntimeError(
                    f"out-of-box UI level is {sorted(levels)}, "
                    "expected Basic")
            report["basic-default"] = {"level": "Basic"}

    with audit.engine_default_settings():
        capture_cases(binary, consume_case)
    source = hierarchy.default_source_text()
    static = hierarchy.analyze_source(source, hierarchy.DEFAULT_SOURCE)
    totals = hierarchy.check_report(static)
    if totals["tiers"].get("BASIC", 0) < 20:
        raise RuntimeError(f"only {totals['tiers'].get('BASIC', 0)} "
                           "explicit basic controls")
    if totals["tiers"].get("ADVANCED", 0) <= 0:
        raise RuntimeError("no advanced controls in the inventory")
    report["static"] = totals
    (out / "report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("GFX_BASIC_MODE_CHECK: PASS "
          f"labs={','.join(report['basic-100']['surface']['visible_labs'])}; "
          f"basic-controls={totals['tiers'].get('BASIC', 0)}; "
          f"reflection=basic; default=Basic; "
          f"layout 100% stage={report['basic-100']['layout']['stage']} "
          f"175% stage={report['basic-175']['layout']['stage']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BIN)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if not args.binary.is_file():
        print(f"GFX_BASIC_MODE_CHECK: missing binary {args.binary}",
              file=sys.stderr)
        return 1
    try:
        #ai: the Basic surface is the out-of-box contract; never inherit the
        #   user's persisted uiLevel/domain overrides into this gate.
        with audit.engine_default_settings():
            checks(args.out.resolve(), args.binary.resolve())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"GFX_BASIC_MODE_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
