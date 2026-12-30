#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: global editor host pin — the toolbar is always summonable (F9) and
#   renders the application menu bar in any scene, not only while an editor is
#   open. The sky editor is the pilot panel. F9 is raylib KEY_F9 = 298.

#ai: GX-I254 — label these UI/HDR engine captures in GX_GATE_PROFILE_JSON.
#ai: GX-I349 — run independent editor-host scenarios through a bounded worker
#   pool and resolve results in the original validation/print order.
import contextlib
from concurrent.futures import ThreadPoolExecutor, wait as wait_futures
import re
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "editor_host_check"
WIDTH = 1024
HEIGHT = 768
TOP = 46  # menu bar + workspace tab row
#ai: GX-I349 — bounded nested launch concurrency, matching CapturePool's
#   default worker bound for independent hidden-window probes.
PARALLEL_JOBS = 4
SCENARIO_HOOK_PREFIXES = (
    "GX_BG_", "GX_PHYSICS_", "GX_SKY_", "GX_SYNTH_", "GX_TEXTWRITER_",
    "GX_THEME_", "GX_WAVETABLE_",
)
SCENARIO_HOOK_KEYS = (
    "GX_LOG_FILE", "GX_LOG_FILE_BUFFERED", "GX_LOG_FILE_LEVEL",
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_PROFILE_TRACE",
    "GX_PROFILE_TRACE_EVENTS",
)


@contextlib.contextmanager
def private_settings():
    scratch = audit.SCRATCH
    scratch.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="gx_settings_", dir=scratch))
    try:
        yield directory / "settings.json"
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def strip_scenario_hooks(environment):
    for key in list(environment):
        if key.startswith(SCENARIO_HOOK_PREFIXES) or key in SCENARIO_HOOK_KEYS:
            environment.pop(key, None)


def scenario_environment(overrides):
    environment = audit.scene_env({}, clean=True)
    strip_scenario_hooks(environment)
    for key, value in overrides.items():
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

    def wait(self):
        if self._futures:
            wait_futures(self._futures.values())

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
TAB_RE = re.compile(r'EDITOR_HOST: tab=Sky x=(\d+) y=(\d+) w=(\d+) h=(\d+)')
TAB_ALL_RE = re.compile(r'EDITOR_HOST: tab=(\S+) x=(\d+) y=(\d+) w=(\d+) h=(\d+)')
DOCK_RE = re.compile(r'GFX_DOCK:.*viewport=\(([-0-9.]+),([-0-9.]+),([-0-9.]+),([-0-9.]+)\)')
DOCK_META_RE = re.compile(
    r'GFX_DOCK: docked=(\d+) window=(\d+)x(\d+) '
    r'viewport=\(([-0-9.]+),([-0-9.]+),([-0-9.]+),([-0-9.]+)\) '
    r'inset=([-0-9.]+) inspector=([-0-9.]+) scene=([-0-9.]+)')
PAUSE_PANEL_RE = re.compile(
    r'GUITRACE: element canvas=5 element=2 .*?'
    r'rect=([-0-9.]+),([-0-9.]+),([-0-9.]+),([-0-9.]+)')
PANELS_RE = re.compile(r'GFX_DOCK:.*panels=(\d)/(\d)')
UI_RE = re.compile(
    r'GFX_UI_(LAB|SECTION): level=(\w+) name=(\S+) min=(\w+) visible=([01])')
UI_RANK = {"Basic": 0, "Advanced": 1, "Expert": 2}
UI_ALL_LABS = {"Models", "Sky", "World", "FX", "Lights", "Render", "Water",
               "Ray", "Particles", "Refl", "Debug"}
UI_LABS = {
    "Basic": {"Models", "Sky", "World", "FX", "Lights", "Render"},
    "Advanced": {"Models", "Sky", "World", "FX", "Lights", "Render",
                 "Water", "Particles", "Refl"},
    "Expert": UI_ALL_LABS,
}
UI_SECTIONS = {
    "Basic": {
        "visible": {"quality", "look", "ssao", "bloom"},
        "hidden": {"shader_tuning", "gl_level", "render_toggles",
                   "texture_tools", "quality_shader", "quality_aux",
                   "ssao_kernel", "ssgi", "map_tuning", "material_overrides",
                   "profiler", "watches", "sky_lab", "decals", "fog_volume",
                   "godrays", "lensflare", "csm", "bloom_shape",
                   "bloom_auto_exposure", "look_detail", "look_extras",
                   "look_gpu"},
    },
    "Advanced": {
        "visible": {"quality", "look", "ssao", "bloom",
                    "render_toggles", "texture_tools", "quality_shader",
                    "ssao_kernel", "material_overrides", "profiler",
                    "sky_lab", "decals", "fog_volume", "godrays",
                    "lensflare", "csm", "bloom_shape", "look_detail",
                    "look_extras", "look_gpu"},
        "hidden": {"shader_tuning", "gl_level", "quality_aux", "ssgi",
                   "map_tuning", "watches", "bloom_auto_exposure"},
    },
    "Expert": {
        "visible": {"shader_tuning", "gl_level", "quality_aux", "ssgi",
                    "map_tuning", "watches", "bloom_auto_exposure"},
        "hidden": set(),
    },
}


#ai: one runtime pin for the Basic/Advanced/Expert editor surface — every
#   traced row must match its minimum level, and the lab/section sets must
#   stay complete (no silently ungated panel slipping back into Basic).
def check_ui_level(tag, level, overrides):
    environment = dict(overrides)
    environment.update({
        "GX_UI_LEVEL": level.lower(),
        "GX_UI_TRACE": "1",
        "GX_GFX_PANEL_LABS": str((1 << 11) - 1),
    })
    code, log, _ = run(tag, "--gfx", environment, frames=30, shot=20)
    if code != 0:
        raise RuntimeError(f"UI level {level} run failed ({code})")
    rows = {}
    for kind, rowLevel, name, minimum, visible in UI_RE.findall(log):
        if rowLevel != level:
            continue
        rows[(kind, name)] = (minimum, visible == "1")
    if not rows:
        raise RuntimeError(f"UI level {level}: GFX_UI trace missing")
    for (kind, name), (minimum, visible) in rows.items():
        expected = UI_RANK[level] >= UI_RANK[minimum]
        if visible != expected:
            raise RuntimeError(
                f"UI level {level}: {kind} {name} min={minimum} "
                f"visible={int(visible)}, expected {int(expected)}")
    labs = {name for (kind, name) in rows if kind == "LAB"}
    if labs != UI_ALL_LABS:
        raise RuntimeError(
            f"UI level {level}: lab coverage {sorted(labs)}")
    visibleLabs = {name for (kind, name), (_, visible) in rows.items()
                   if kind == "LAB" and visible}
    if visibleLabs != UI_LABS[level]:
        raise RuntimeError(
            f"UI level {level}: visible labs {sorted(visibleLabs)}")
    sections = {name for (kind, name) in rows if kind == "SECTION"}
    expected = UI_SECTIONS[level]
    missingVisible = expected["visible"] - sections
    missingHidden = expected["hidden"] - sections
    if missingVisible or missingHidden:
        raise RuntimeError(
            f"UI level {level}: section trace missing "
            f"visible={sorted(missingVisible)} hidden={sorted(missingHidden)}")
    for (kind, name), (_, visible) in rows.items():
        if kind != "SECTION":
            continue
        if name in expected["hidden"] and visible:
            raise RuntimeError(
                f"UI level {level}: section {name} leaked into the surface")
        if name in expected["visible"] and not visible:
            raise RuntimeError(
                f"UI level {level}: section {name} missing from the surface")
    return len(rows)


#ai: virtual-screen presentation — the scene renders at 320x240 while the
#   window stays 1024x768; Soft (linear) must reduce pixel-level blockiness
#   against Sharp (nearest), and the trace must report the split.
CONSOLE_RE = re.compile(
    r"MAIN: virtual=(\d+)x(\d+) window=(\d+)x(\d+) "
    r"render=(\d+)x(\d+) filter=(\d)")


def check_console_240p(tag, mode):
    code, log, image = run(tag, "--gfx", {
        "GX_VIRTUAL_WIDTH": "320",
        "GX_VIRTUAL_HEIGHT": "240",
        "GX_PRESENT_FILTER": mode,
        "GX_WINDOW_TRACE": "1",
    }, frames=30, shot=20)
    if code != 0:
        raise RuntimeError(f"console {mode} run failed ({code})")
    match = CONSOLE_RE.search(log)
    if not match:
        raise RuntimeError(f"console {mode}: virtual-screen trace missing")
    values = tuple(int(value) for value in match.groups())
    expected = (320, 240, WIDTH, HEIGHT, 320, 240, 1 if mode == "soft" else 0)
    if values != expected:
        raise RuntimeError(
            f"console {mode}: trace {values}, expected {expected}")
    if image is None or image.shape[:2] != (HEIGHT, WIDTH):
        raise RuntimeError(
            f"console {mode}: capture {None if image is None else image.shape}")
    gray = image.mean(axis=2)
    crop = gray[100:-100, 100:-100]
    laplacian = np.abs(4.0 * crop[1:-1, 1:-1] - crop[:-2, 1:-1]
        - crop[2:, 1:-1] - crop[1:-1, :-2] - crop[1:-1, 2:])
    return float(laplacian.mean())


#ai: Console Max — full feature closure + ultra quality at 320x240 must beat
#   the same preset at 1024x768 (relative, host-independent); the absolute
#   frame time is reported, not hard-gated.
MAX_PLAN_RE = re.compile(
    r"GFX_PLAN mask=0x([0-9a-fA-F]+) count=(\d+) needHdr=(\d+) "
    r"effects=(\d+) missing=0x([0-9a-fA-F]+)")
MAX_PROFILE_RE = re.compile(
    r"GX_PROFILE: frame=(\d+) total_ms=([\d.]+) min_ms=([\d.]+) "
    r"avg_ms=([\d.]+) max_ms=([\d.]+)")
MAX_QUALITY_RE = re.compile(
    r"Quality preset 3 applied \(filter=(\d+) shader=(\d+) msaa=(\d+) "
    r"lod=([-+.\d]+)\)")


def check_console_max(tag, virtual, full=False):
    environment = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "240",
        "GX_CONSOLE_MAX": "1",
        "GX_BENCHMARK_UNCAPPED": "1",
        "GX_GFX_PLAN": "1",
        "GX_WINDOW_TRACE": "1",
        "GX_PROFILE_DUMP": "120",
        "GX_PRESENT_FILTER": "soft",
    }
    if full:
        environment["GX_CONSOLE_MAX_FULL"] = "1"
    if virtual:
        environment["GX_VIRTUAL_WIDTH"] = "320"
        environment["GX_VIRTUAL_HEIGHT"] = "240"
    env = scenario_environment(environment)
    result = audit.run_scene("--gfx", env, width=WIDTH, height=HEIGHT,
        fps=None, frames=240, screenshot_dir=None, timeout=180, check=False,
        profile_label=f"editor-host:{tag}:--gfx")
    if result.returncode != 0:
        raise RuntimeError(f"console max {tag} failed ({result.returncode})")
    log = audit.strip_ansi(result.stdout or "")
    plan = MAX_PLAN_RE.search(log)
    if not plan:
        raise RuntimeError(f"console max {tag}: GFX_PLAN missing")
    mask, count, needHdr, effects, missing = plan.groups()
    maskValue = int(mask, 16)
    required = (1 << 15) | (1 << 16) | (1 << 21)
    forbidden = ((1 << 4) | (1 << 5) | (1 << 10) | (1 << 11)
                 | (1 << 12) | (1 << 13) | (1 << 17))
    if full:
        required = 0x3FFFF | (1 << 21)
        forbidden = 0
    if maskValue & required != required or maskValue & forbidden:
        raise RuntimeError(f"console max {tag}: feature mask 0x{mask}")
    expectedCount = 19 if full else 3
    expectedEffects = "1" if full else "0"
    if int(count) != expectedCount or needHdr != "1" \
            or effects != expectedEffects or int(missing, 16) != 0:
        raise RuntimeError(
            f"console max {tag}: plan count={count} hdr={needHdr} "
            f"effects={effects} missing=0x{missing}")
    requiredFeatures = (("ssgi", "planar-reflections", "volume-fog", "dof",
                         "taa", "fxaa", "diffraction") if full
                        else ("planar-reflections", "fxaa", "gfx-scene"))
    for feature in requiredFeatures:
        if f"GFX_PLAN feature={feature} " not in log:
            raise RuntimeError(f"console max {tag}: {feature} missing")
    if not full:
        for feature in ("ssgi", "ssr", "taa", "dof", "motion-blur",
                        "volume-fog", "diffraction"):
            if f"GFX_PLAN feature={feature} " in log:
                raise RuntimeError(
                    f"console max {tag}: forced experimental {feature}")
    expectedTrace = ("Console Max Full applied: all features + quality"
                     if full
                     else "Console Max quality applied (scene features preserved)")
    if expectedTrace not in log:
        raise RuntimeError(f"console max {tag}: Max trace missing")
    if not any(shader == "2" and msaa == "4"
               for _, shader, msaa, _ in MAX_QUALITY_RE.findall(log)):
        raise RuntimeError(f"console max {tag}: quality tier not applied")
    trace = CONSOLE_RE.search(log)
    expected = ((320, 240, WIDTH, HEIGHT, 320, 240, 1) if virtual
                else (WIDTH, HEIGHT, WIDTH, HEIGHT, WIDTH, HEIGHT, 1))
    if not trace or tuple(int(value) for value in trace.groups()) != expected:
        raise RuntimeError(
            f"console max {tag}: trace "
            f"{trace.groups() if trace else None}, expected {expected}")
    profiles = MAX_PROFILE_RE.findall(log)
    if not profiles:
        raise RuntimeError(f"console max {tag}: profile missing")
    frame, total, minimum, average, maximum = profiles[-1]
    if int(frame) < 240:
        raise RuntimeError(f"console max {tag}: early profile frame {frame}")
    return float(average)


#ai: resolution/buffer audit — all active render targets must reload at the
#   new virtual size, and a runtime-resized frame must match a cold capture.
TARGET_RE = re.compile(
    r"frame=(\d+).*op=frame_target_summary target=(\S+).*"
    r"size=(\d+)x(\d+)")


def last_rt_targets(path):
    frames = {}
    for line in Path(path).read_text(errors="replace").splitlines():
        match = TARGET_RE.search(line)
        if match:
            name = match.group(2)
            width = int(match.group(3))
            height = int(match.group(4))
            #ai: raw RHI fallback ids are allocation-order labels, not target
            #    identity. Compare an unnamed target by its extent instead.
            if name.startswith("fbo_"):
                name = f"unnamed:{width}x{height}"
            frames.setdefault(int(match.group(1)), {})[name] = (
                width, height)
    if not frames:
        raise RuntimeError(f"no buffer-audit target summaries in {path}")
    return frames[max(frames)]


def check_console_resize():
    directory = OUT / "console-resize"
    directory.mkdir(parents=True, exist_ok=True)
    common = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_CONSOLE_MAX": "1",
        "GX_CONSOLE_MAX_FULL": "1",
        "GX_PRESENT_FILTER": "soft",
        #ai: GX-I200 — pin console presentation state; the user profile's
        #    PRISM/grain/SSAA must not decide cold-vs-resize parity.
        "GX_CONSOLE_PRISM": "0",
        "GX_CONSOLE_GRAIN": "0",
        "GX_CONSOLE_SSAA": "0",
    }
    cold_audit = directory / "cold-buffers.log"
    resize_audit = directory / "resize-buffers.log"
    cold_env = dict(common)
    cold_env.update({
        "GX_VIRTUAL_WIDTH": "320",
        "GX_VIRTUAL_HEIGHT": "240",
        "GX_GFX_BUFFER_AUDIT": str(cold_audit),
    })
    resize_env = dict(common)
    resize_env.update({
        "GX_RESIZE_TEST": "320x240",
        "GX_RESIZE_TEST_FRAME": "30",
        "GX_GFX_BUFFER_AUDIT": str(resize_audit),
    })
    images = {}
    for tag, environment in (("cold", cold_env), ("resize", resize_env)):
        shot_dir = directory / tag
        shot_dir.mkdir(parents=True, exist_ok=True)
        env = scenario_environment(environment)
        result = audit.run_scene("--gfx", env, width=WIDTH, height=HEIGHT,
            fps=None, frames=100, shot_frame=90, screenshot_dir=shot_dir,
            timeout=180, check=False,
            profile_label=f"editor-host-resize:{tag}")
        log = audit.strip_ansi(result.stdout or "")
        if result.returncode != 0:
            raise RuntimeError(f"console resize {tag} failed "
                               f"({result.returncode})")
        if "ERROR!" in log or "FATAL!" in log:
            raise RuntimeError(f"console resize {tag}: engine error")
        shot = audit.newest_shot(shot_dir)
        if shot is None:
            raise RuntimeError(f"console resize {tag}: capture missing")
        images[tag] = np.asarray(audit.Image.open(shot).convert("RGB"),
                                 dtype=np.float32)
    if images["cold"].shape[:2] != (HEIGHT, WIDTH) \
            or images["resize"].shape[:2] != (HEIGHT, WIDTH):
        raise RuntimeError("console resize: capture size mismatch")
    cold = last_rt_targets(cold_audit)
    resized = last_rt_targets(resize_audit)
    if cold != resized:
        onlyCold = sorted(set(cold) - set(resized))
        onlyResize = sorted(set(resized) - set(cold))
        mismatches = sorted(name for name in set(cold) & set(resized)
                            if cold[name] != resized[name])
        raise RuntimeError(
            f"console resize: target mismatch onlyCold={onlyCold} "
            f"onlyResize={onlyResize} sizes={mismatches}")
    if len(cold) < 25:
        raise RuntimeError(
            f"console resize: too few active targets ({len(cold)})")
    parity = float(np.abs(images["cold"] - images["resize"]).mean())
    if parity >= 2.0:
        raise RuntimeError(
            f"console resize: cold/resize parity {parity:.3f}")
    return len(cold), parity


def run(tag, scene, extra, frames=30, shot=20, extra_args=(),
        capture_dir=None):
    directory = Path(capture_dir) if capture_dir is not None else OUT / tag
    directory.mkdir(parents=True, exist_ok=True)
    with private_settings() as settings_path:
        overrides = {
            "GX_FIXED_DT": "0.0166666667",
            "GX_FRAMES": str(frames),
            "GX_NO_SETTINGS_SAVE": "1",
            #ai: UI-level checks must not inherit persisted per-domain overrides.
            "GX_SETTINGS_PATH": str(settings_path),
        }
        overrides.update(extra)
        environment = scenario_environment(overrides)
        result = audit.run_scene(scene, environment, width=WIDTH, height=HEIGHT,
            fps=None, frames=frames, shot_frame=shot, screenshot_dir=directory,
            timeout=150, check=False, extra_args=extra_args,
            profile_label=f"editor-host:{tag}:{scene}")
    log = audit.strip_ansi(result.stdout or "")
    image = None
    shot_file = audit.newest_shot(directory)
    if shot_file is not None:
        image = np.asarray(audit.Image.open(shot_file).convert("RGB"),
                           dtype=np.float32)
    return result.returncode, log, image


def top_band(image):
    return image[:TOP, :, :]


#ai: GX-I256 — validate Default workspace and tab hit boxes from one traced run.
def validate_default_workspace(log):
    if "EDITOR_HOST: workspace=Default" not in log:
        raise RuntimeError("Default workspace was not applied")
    if "EDITOR_HOST: active=none" not in log:
        raise RuntimeError("Default workspace unexpectedly opened an editor")


def validate_tab_rects(log):
    if not TAB_RE.search(log):
        raise RuntimeError("workspace tab rect trace missing")
    tabs = [(name, int(x), int(y), int(w), int(h))
            for name, x, y, w, h in TAB_ALL_RE.findall(log)]
    if len(tabs) < 3:
        raise RuntimeError(f"workspace tab rects missing ({len(tabs)})")
    for name, x, y, w, h in tabs:
        if w > 200:
            raise RuntimeError(
                f"workspace tab '{name}' is too wide ({w}px)")
    for index in range(len(tabs) - 1):
        name, x, y, w, h = tabs[index]
        next_x = tabs[index + 1][1]
        if x + w > next_x:
            raise RuntimeError(
                f"workspace tab '{name}' overlaps the next tab")
    return tabs


#ai: idea=GX-I347 — native menu pixels must sit at the same top-down viewport
#   as the hosted GFX renderer-direct blit; pre-fix drew the overlay one inset up.
def check_hosted_gfx_menu():
    with tempfile.TemporaryDirectory(prefix="gfx-host-menu-", dir=OUT) as tmp:
        code, log, image = run("gfx-host-menu", "--gfx", {
            "GX_EDITOR_HOST": "1", "GX_TOOLS_OPEN": "gfx",
            "GX_GUI_SHOW_MENU": "1", "GX_GUI_TRACE": "1",
            "GX_DOCK_TRACE": "1"}, frames=70, shot=60, capture_dir=tmp)
        if code != 0 or image is None:
            raise RuntimeError(f"hosted GFX menu run failed ({code})")
        docks = DOCK_META_RE.findall(log)
        if not docks:
            raise RuntimeError("hosted GFX menu dock trace missing")
        docked, win_w, win_h, vx, vy, vw, vh, inset, inspector, scene = (
            float(value) for value in docks[-1])
        if (docked != 0.0 or vy < 40.0
                or "EDITOR_HOST: open=1" not in log):
            raise RuntimeError(
                f"hosted GFX menu viewport trace invalid "
                f"(docked={docked:.0f} inset={inset:.0f} y={vy:.0f})")
        if (image.shape[1] != int(win_w) or image.shape[0] != int(win_h)):
            raise RuntimeError(
                f"hosted GFX menu capture extent {image.shape[1]}x"
                f"{image.shape[0]} != trace {win_w:.0f}x{win_h:.0f}")
        panel = PAUSE_PANEL_RE.search(log)
        if panel is None:
            raise RuntimeError("hosted GFX native pause panel trace missing")
        px, py, pw, ph = (float(value) for value in panel.groups())
        sx = vw / 1024.0
        sy = vh / 768.0
        panel_left = vx + px * sx
        panel_right = vx + (px + pw) * sx
        panel_top = vy + py * sy
        panel_bottom = vy + (py + ph) * sy
        x0 = max(int(panel_left) + 20, int(scene) + 10)
        x1 = min(int(panel_right) - 20, int(win_w) - int(inspector) - 10)
        above_y0 = max(int(vy) + 4, int(panel_top) - 18)
        above_y1 = max(above_y0 + 2, int(panel_top) - 6)
        inside_y0 = min(int(panel_bottom) - 32, image.shape[0] - 8)
        inside_y1 = min(int(panel_bottom) - 12, image.shape[0] - 4)
        if x1 - x0 < 80 or inside_y1 <= inside_y0:
            raise RuntimeError(
                f"hosted GFX menu ROI too small x={x0}..{x1}")
        above_roi = image[above_y0:above_y1, x0:x1]
        inside_roi = image[inside_y0:inside_y1, x0:x1]
        if above_roi.size == 0 or inside_roi.size == 0:
            raise RuntimeError("hosted GFX menu ROI empty")
        if not np.isfinite(above_roi).all() or not np.isfinite(inside_roi).all():
            raise RuntimeError("hosted GFX menu ROI nonfinite")
        above = float(above_roi.mean())
        inside = float(inside_roi.mean())
        if not np.isfinite(above) or not np.isfinite(inside):
            raise RuntimeError("hosted GFX menu ROI mean nonfinite")
        if above <= inside + 60.0:
            raise RuntimeError(
                f"hosted GFX native pause panel misaligned "
                f"(above={above:.1f} inside={inside:.1f} top={panel_top:.1f})")
        return above, inside, panel_top


def main():
    if not audit.BIN.is_file():
        print("EDITOR_HOST_CHECK: FAIL — missing binary", file=sys.stderr)
        return 1
    scenarios = None
    temporary_root = None
    failed = False
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        temporary_root = tempfile.TemporaryDirectory(
            prefix="host-run-", dir=OUT)
        root = Path(temporary_root.name)
        state_dir = str(root / "state")
        Path(state_dir).mkdir(parents=True, exist_ok=True)
        (Path(state_dir) / "gx_editor_workspace.txt").write_text(
            "GUI\n", encoding="utf-8")
        presetDir = root / "presets"
        guestDir = root / "guest"
        presetDir.mkdir(parents=True, exist_ok=True)
        (guestDir / "tools").mkdir(parents=True, exist_ok=True)
        source = audit.ROOT / "resources/tools/gfx_showcase.json"
        shutil.copyfile(source, presetDir / "custom.json")
        shutil.copyfile(source, guestDir / "tools" / "guest.json")
        presetRoot = str(presetDir)
        guestRoot = str(guestDir)
        scenarios = ScenarioPool()
        scenarios.submit("base", run, "base", "--title", {})
        scenarios.submit("host", run, "host", "--title",
            {"GX_EDITOR_HOST": "1"})
        scenarios.submit("theme_cli", run, "theme-cli", "--theme-editor", {},
            frames=90, shot=70,
            extra_args=("resources/style/theme_blueprint.json",))
        scenarios.submit("sky_editor_float", run, "sky-editor-float", "--sky-editor", {},
            frames=90, shot=70)
        scenarios.submit("toggle", run, "toggle", "--title", {
            "GX_AI_INPUT": "1.0 key 298;2.0 key 298",
        }, frames=200, shot=150)
        scenarios.submit("f9_remembered", run, "f9-remembered", "--title", {
            "GX_EDITOR_STATE_DIR": state_dir,
            "GX_NO_SETTINGS_SAVE": "0",
            "GX_AI_INPUT": "0.5 key 298 1; 1.5 key 298 1",
        }, frames=150, shot=110)
        scenarios.submit("f9_editor_close", run, "f9-editor-close", "--title", {
            "GX_TOOLS_OPEN": "editor",
            "GX_EDITOR_HOST": "1",
            "GX_TOUR": "0",
            "GX_DOCK_DISABLE": "1",
            "GX_EDITOR_CLOSE_TRACE": "1",
            "GX_AI_INPUT": "0.5 key 298 1; 1.5 key 298 1",
        }, frames=160, shot=120)
        scenarios.submit("gfx", run, "gfx", "--gfx", {"GX_EDITOR_HOST": "1"},
                                   frames=30, shot=20)
        scenarios.submit("sky", run, "sky", "--title",
            {"GX_EDITOR_HOST": "1", "GX_EDITOR_WORKSPACE": "Sky"},
            frames=90, shot=70)
        scenarios.submit("background", run, "background", "--title",
            {"GX_EDITOR_HOST": "1", "GX_EDITOR_WORKSPACE": "Background"},
            frames=60, shot=40)
        scenarios.submit("gfx_base", run, "gfx-base", "--gfx",
            {"GX_TOOLS_OPEN": "gfx", "GX_DOCK_TRACE": "1"},
            frames=80, shot=60)
        scenarios.submit("gfx_host", run, "gfx-host", "--gfx",
            {"GX_EDITOR_HOST": "1", "GX_TOOLS_OPEN": "gfx",
             "GX_DOCK_TRACE": "1"}, frames=80, shot=60)
        scenarios.submit("hosted_gfx_menu", check_hosted_gfx_menu)
        scenarios.submit("gfx_focus", run, "gfx-focus", "--gfx",
            {"GX_EDITOR_HOST": "1", "GX_TOOLS_OPEN": "gfx",
             "GX_GFX_PANEL_SCENE": "0", "GX_DOCK_TRACE": "1"},
            frames=80, shot=60)
        scenarios.submit("gfx_noinsp", run, "gfx-noinsp", "--gfx",
            {"GX_EDITOR_HOST": "1", "GX_TOOLS_OPEN": "gfx",
             "GX_GFX_PANEL_INSPECTOR": "0", "GX_DOCK_TRACE": "1"},
            frames=80, shot=60)
        scenarios.submit("gfx_suite", run, "gfx-suite", "--gfx",
            {"GX_EDITOR_HOST": "1", "GX_EDITOR_WORKSPACE": "GFX",
             "GX_DOCK_TRACE": "1"}, frames=90, shot=60)
        scenarios.submit("gfx_focus_suite", run, "gfx-focus-suite", "--gfx",
            {"GX_EDITOR_HOST": "1", "GX_EDITOR_WORKSPACE": "GFX Focus",
             "GX_DOCK_TRACE": "1"}, frames=90, shot=60)
        scenarios.submit("gfx_aux", run, "gfx-aux", "--gfx",
            {"GX_EDITOR_HOST": "1", "GX_TOOLS_OPEN": "gfx",
             "GX_GFX_PANEL_ASSET": "1", "GX_GFX_PANEL_FOOTER": "0",
             "GX_DOCK_TRACE": "1"}, frames=90, shot=60)
        scenarios.submit("gfx_labs", run, "gfx-labs", "--gfx",
            {"GX_EDITOR_HOST": "1", "GX_TOOLS_OPEN": "gfx",
             "GX_GFX_PANEL_LABS": "3", "GX_DOCK_TRACE": "1"},
            frames=90, shot=60)
        scenarios.submit("gfx_rhi_panel", run, "gfx-rhi-panel", "--gfx",
            {"GX_EDITOR_HOST": "1", "GX_TOOLS_OPEN": "gfx",
             "GX_UI_LEVEL": "expert", "GX_GFX_PANEL_LABS": "1024"},
            frames=90, shot=60)
        scenarios.submit("ui_basic", check_ui_level, "ui-basic", "Basic",
                         {"GX_TOOLS_OPEN": "gfx"})
        scenarios.submit("ui_advanced", check_ui_level, "ui-advanced",
                         "Advanced", {"GX_TOOLS_OPEN": "gfx"})
        scenarios.submit("ui_expert", check_ui_level, "ui-expert",
                         "Expert", {"GX_TOOLS_OPEN": "gfx"})
        scenarios.submit("console_soft", check_console_240p, "console-soft", "soft")
        scenarios.submit("console_sharp", check_console_240p, "console-sharp", "sharp")
        scenarios.submit("console_resize", check_console_resize)
        scenarios.submit("gfx_preset_dir", run, "gfx-preset-dir", "--gfx",
            {"GX_EDITOR_HOST": "1", "GX_TOOLS_OPEN": "gfx",
             "GX_GFX_PRESET_DIR": presetRoot,
             "GX_ASSETS": guestRoot,
             "GX_GFX_PRESET_SCAN": "1", "GX_DOCK_TRACE": "1"},
            frames=60, shot=40)
        scenarios.submit("default", run, "default", "--title",
            {"GX_EDITOR_HOST": "1", "GX_EDITOR_WORKSPACE": "Default",
             "GX_EDITOR_HOST_TAB_TRACE": "1"}, frames=60, shot=40)
        base_code, base_log, base = scenarios.result("base")
        host_code, host_log, host = scenarios.result("host")
        if base_code != 0 or host_code != 0:
            raise RuntimeError(f"title runs failed ({base_code}/{host_code})")
        if "EDITOR_HOST: open=1" not in host_log:
            raise RuntimeError("host env did not open the toolbar")
        if base is None or host is None:
            raise RuntimeError("title captures missing")
        delta = float(np.abs(top_band(base) - top_band(host)).mean())
        if delta < 5.0:
            raise RuntimeError(
                f"toolbar bar not visible in the title (top delta {delta:.2f})")

        #ai: the CLI theme-editor route must draw its panel, not only set the
        #   runtime flag (the runtime route is covered by ui-audit captures).
        theme_code, theme_log, _ = scenarios.result("theme_cli")
        if theme_code != 0 or "THEME_EDITOR: panel=1" not in theme_log:
            raise RuntimeError("CLI theme editor did not draw its panel")

        #ai: floating tool windows keep the scene full-width; only the docked
        #   editor/GFX/theme panels may reserve the left gutter.
        sky_code, sky_log, _ = scenarios.result("sky_editor_float")
        if sky_code != 0 or "Tools: sky editor opened at runtime" not in sky_log:
            raise RuntimeError("floating sky editor did not open")
        if "GUI: dock engaged" in sky_log:
            raise RuntimeError("floating sky editor requested the viewport dock")

        toggle_code, toggle_log, _ = scenarios.result("toggle")
        if toggle_code != 0:
            raise RuntimeError(f"F9 toggle run failed ({toggle_code})")
        if toggle_log.count("EDITOR_HOST: open=1") < 1:
            raise RuntimeError("F9 did not open the toolbar")
        if toggle_log.count("EDITOR_HOST: open=0") < 1:
            raise RuntimeError("F9 did not close the toolbar")
        closed = audit.newest_shot(OUT / "toggle")
        if closed is None:
            raise RuntimeError("F9 toggle capture missing")
        closed_img = np.asarray(audit.Image.open(closed).convert("RGB"),
                                dtype=np.float32)
        closed_delta = float(np.abs(top_band(base) - top_band(closed_img)).mean())
        if closed_delta > 3.0:
            raise RuntimeError(
                f"toolbar did not hide on the second F9 (delta {closed_delta:.2f})")

        #ai: GX-I297 F9 — a remembered workspace must not auto-open an editor
        #   when F9 only summons the toolbar on the title.
        remember_code, remember_log, _ = scenarios.result("f9_remembered")
        if remember_code != 0:
            raise RuntimeError(f"F9 remembered-workspace run failed ({remember_code})")
        remember_ok = (
            "EDITOR_HOST: open=1" in remember_log
            and "EDITOR_HOST: open=0" in remember_log
            and "EDITOR_HOST: remembered workspace=GUI idle" in remember_log
            and "EDITOR_HOST: workspace=GUI" not in remember_log
            and "Tools: GUI editor opened at runtime" not in remember_log
            and "EDITOR_HOST: active=none" in remember_log)
        print(f"{'f9-remember':<12} {'PASS' if remember_ok else 'FAIL'}  "
              f"F9 does not auto-open remembered workspace")
        if not remember_ok:
            raise RuntimeError(
                "F9 auto-opened a persisted workspace instead of only the toolbar")

        #ai: GX-I297 F9 — leaving an open toolbar with an active editor closes
        #   it through the guarded terminal path and returns to a bare toolbar.
        close_code, close_log, _ = scenarios.result("f9_editor_close")
        if close_code != 0:
            raise RuntimeError(f"F9 active-editor run failed ({close_code})")
        close_ok = (
            "Tools: GUI editor opened at runtime" in close_log
            and close_log.count("EDITOR_HOST: open=1") >= 2
            and "EDITOR_HOST: open=0" in close_log
            and "Tools: runtime tools closed" in close_log
            and "TOOLS_SESSION: end" in close_log
            and "EDITOR_HOST: active=none" in close_log)
        print(f"{'f9-close':<12} {'PASS' if close_ok else 'FAIL'}  "
              f"F9 closes active editor and reopens bare toolbar")
        if not close_ok:
            raise RuntimeError(
                "F9 hid the toolbar while the active editor stayed running")

        gfx_code, gfx_log, _ = scenarios.result("gfx")
        if gfx_code != 0 or "EDITOR_HOST: open=1" not in gfx_log:
            raise RuntimeError("host did not open in the gfx scene")

        sky_code, sky_log, sky = scenarios.result("sky")
        if sky_code != 0:
            raise RuntimeError(f"sky host run failed ({sky_code})")
        if "EDITOR_HOST: open=1" not in sky_log:
            raise RuntimeError("host missing in the sky run")
        if "SKY_EDITOR_UI: panel=1" not in sky_log:
            raise RuntimeError("sky panel did not open")
        if "EDITOR_HOST: active=Sky" not in sky_log:
            raise RuntimeError("editor registry did not report Sky as active")
        if "EDITOR_HOST: workspace=Sky" not in sky_log:
            raise RuntimeError("Sky workspace was not applied")
        if sky is None:
            raise RuntimeError("sky capture missing")
        #opencode: the sky scene opens its own (wider) window; compare the
        #   toolbar band on the common left edge.
        if sky.shape[1] < WIDTH:
            raise RuntimeError(f"sky capture too narrow ({sky.shape[1]})")
        sky_delta = float(np.abs(top_band(base) - sky[:TOP, :WIDTH, :]).mean())
        if sky_delta < 5.0:
            raise RuntimeError("toolbar bar missing in the sky capture")

        bg_code, bg_log, _ = scenarios.result("background")
        if bg_code != 0:
            raise RuntimeError(f"background host run failed ({bg_code})")
        if "EDITOR_HOST: active=Background" not in bg_log:
            raise RuntimeError("editor registry did not report Background")
        if "EDITOR_HOST: workspace=Background" not in bg_log:
            raise RuntimeError("Background workspace was not applied")
        if "BG_EDITOR_UI: panel=1" not in bg_log:
            raise RuntimeError("background panel did not open")

        #opencode: the GFX editor is hosted now; its panels/viewport must start
        #   below the host menu bar + workspace tab strip.
        base_gfx_code, base_gfx_log, _ = scenarios.result("gfx_base")
        host_gfx_code, host_gfx_log, _ = scenarios.result("gfx_host")
        if base_gfx_code != 0 or host_gfx_code != 0:
            raise RuntimeError("hosted GFX editor run failed")
        if "Tools: GFX editor opened" not in host_gfx_log:
            raise RuntimeError("GFX editor did not open under the host")
        if "EDITOR_HOST: active=GFX" not in host_gfx_log:
            raise RuntimeError("host registry did not report GFX active")
        base_dock = DOCK_RE.findall(base_gfx_log)
        host_dock = DOCK_RE.findall(host_gfx_log)
        if not base_dock or not host_dock:
            raise RuntimeError("GFX dock trace missing")
        base_y = float(base_dock[-1][1])
        host_y = float(host_dock[-1][1])
        if host_y < 40.0:
            raise RuntimeError(
                f"GFX viewport does not clear the host bars (y={host_y:.0f})")
        if host_y <= base_y:
            raise RuntimeError(
                f"host inset did not move the GFX viewport (base {base_y:.0f}, "
                f"host {host_y:.0f})")
        if "panels=1/1" not in host_gfx_log:
            raise RuntimeError("hosted GFX panels do not default to 1/1")
        if "labs=0" not in host_gfx_log:
            raise RuntimeError("GFX lab panels do not default closed")
        menu_above, menu_inside, menu_top = scenarios.result("hosted_gfx_menu")
        print(f"HOSTED_GFX_MENU: above={menu_above:.1f} "
              f"inside={menu_inside:.1f} top={menu_top:.1f}")

        focus_code, focus_log, _ = scenarios.result("gfx_focus")
        noinsp_code, noinsp_log, _ = scenarios.result("gfx_noinsp")
        if focus_code != 0 or noinsp_code != 0:
            raise RuntimeError("GFX panel toggle runs failed")
        if "panels=0/1" not in focus_log:
            raise RuntimeError("scene panel did not hide")
        if "panels=1/0" not in noinsp_log:
            raise RuntimeError("inspector panel did not hide")
        host_dock = DOCK_RE.findall(host_gfx_log)
        focus_dock = DOCK_RE.findall(focus_log)
        noinsp_dock = DOCK_RE.findall(noinsp_log)
        if not host_dock or not focus_dock or not noinsp_dock:
            raise RuntimeError("GFX panel dock traces missing")
        host_x = float(host_dock[-1][0])
        focus_x = float(focus_dock[-1][0])
        noinsp_x = float(noinsp_dock[-1][0])
        if focus_x >= host_x:
            raise RuntimeError(
                f"hiding the scene panel did not reclaim the left margin "
                f"({focus_x:.0f} vs {host_x:.0f})")
        if noinsp_x <= host_x:
            raise RuntimeError(
                f"hiding the inspector did not widen the viewport start "
                f"({noinsp_x:.0f} vs {host_x:.0f})")

        #opencode: suites carry GFX panel masks; the built-in Focus suite
        #   restores the scene panel hidden.
        suite_code, suite_log, _ = scenarios.result("gfx_suite")
        focus_suite_code, focus_suite_log, _ = scenarios.result("gfx_focus_suite")
        if suite_code != 0 or focus_suite_code != 0:
            raise RuntimeError("GFX suite runs failed")
        if "EDITOR_HOST: workspace=GFX" not in suite_log:
            raise RuntimeError("GFX suite did not apply")
        if "panels=1/1" not in suite_log:
            raise RuntimeError("GFX suite did not restore both panels")
        if "labs=1" not in suite_log:
            raise RuntimeError("GFX suite did not restore the Models lab")
        if "EDITOR_HOST: workspace=GFX Focus" not in focus_suite_log:
            raise RuntimeError("GFX Focus suite did not apply")
        if "panels=0/1" not in focus_suite_log:
            raise RuntimeError("GFX Focus suite did not hide the scene panel")
        if "labs=0" not in focus_suite_log:
            raise RuntimeError("GFX Focus suite did not close the labs")
        suite_dock = DOCK_RE.findall(suite_log)
        focus_suite_dock = DOCK_RE.findall(focus_suite_log)
        if not suite_dock or not focus_suite_dock:
            raise RuntimeError("GFX suite dock traces missing")
        if float(focus_suite_dock[-1][0]) >= float(suite_dock[-1][0]):
            raise RuntimeError("GFX Focus suite did not reclaim the left margin")
        if "aux=0/1" not in host_gfx_log:
            raise RuntimeError("hosted GFX aux panels do not default to 0/1")
        aux_code, aux_log, _ = scenarios.result("gfx_aux")
        if aux_code != 0:
            raise RuntimeError("GFX aux panel run failed")
        if "aux=1/0" not in aux_log:
            raise RuntimeError("GFX asset/footer toggles did not apply")

        #ai: renderer labs are independent floating panels. Summoning two must
        #   draw both and must not resize the docked viewport (they float over
        #   the stage, unlike the fixed scene/inspector panels).
        labs_code, labs_log, _ = scenarios.result("gfx_labs")
        if labs_code != 0:
            raise RuntimeError("GFX lab panel run failed")
        if "labs=3" not in labs_log:
            raise RuntimeError("GFX lab panel mask did not apply")
        for name in ("Models", "Sky"):
            if f"GFX_LAB: panel={name} open=1" not in labs_log:
                raise RuntimeError(f"GFX {name} lab panel did not draw")
        labs_dock = DOCK_RE.findall(labs_log)
        if not labs_dock:
            raise RuntimeError("GFX lab dock trace missing")
        if labs_dock[-1][:4] != host_dock[-1][:4]:
            raise RuntimeError("GFX lab panels resized the docked viewport")

        #ai: the Expert Debug lab carries the RHI panel. It must draw the
        #   Debug lab, report caps/state/owner once, and stay free of
        #   foreign-thread calls and pending GL errors.
        rhi_code, rhi_log, _ = scenarios.result("gfx_rhi_panel")
        if rhi_code != 0:
            raise RuntimeError("GFX RHI panel run failed")
        if "GFX_LAB: panel=Debug open=1" not in rhi_log:
            raise RuntimeError("Expert Debug lab did not draw")
        if "GFX_RHI_PANEL: caps=" not in rhi_log:
            raise RuntimeError("RHI panel trace missing")
        for token in ("gles=0", "owner=1", "state=fbo=", "messages="):
            if token not in rhi_log:
                raise RuntimeError(f"RHI panel trace missing {token}")
        if "RHI_CONTEXT label=main owner=1" not in rhi_log:
            raise RuntimeError("RHI panel did not start on the owner thread")
        if "non-owner thread" in rhi_log or "pending GL error" in rhi_log:
            raise RuntimeError("RHI panel mutated or offloaded GL state")

        #ai: Basic/Advanced/Expert surface coverage — labs and the gated
        #   sections must match the declared minimum level at runtime.
        uiRows = {
            "Basic": scenarios.result("ui_basic"),
            "Advanced": scenarios.result("ui_advanced"),
            "Expert": scenarios.result("ui_expert"),
        }

        #ai: virtual-screen/present-filter contract — 320x240 render into a
        #   1024x768 window, with a measurable Soft/Sharp blockiness split.
        consoleSoft = scenarios.result("console_soft")
        consoleSharp = scenarios.result("console_sharp")
        if consoleSharp <= 0.5 or consoleSoft >= consoleSharp * 0.6:
            raise RuntimeError(
                f"console 240p filter split weak "
                f"(soft {consoleSoft:.3f}, sharp {consoleSharp:.3f})")

        #ai: quality Max preserves the scene mask and must not be slower at
        #   320; the experimental Full path carries the resolution budget.
        scenarios.wait()
        consoleMax320 = check_console_max("console-max-320", True)
        consoleMax1024 = check_console_max("console-max-1024", False)
        if consoleMax320 <= 0.0 or consoleMax1024 <= 0.0 \
                or consoleMax320 > 100.0 or consoleMax1024 > 100.0:
            raise RuntimeError(
                f"console quality max frame time implausible "
                f"(320 {consoleMax320:.2f} ms, 1024 {consoleMax1024:.2f} ms)")
        consoleFull320 = check_console_max("console-full-320", True,
                                           full=True)
        consoleFull1024 = check_console_max("console-full-1024", False,
                                            full=True)
        if consoleFull320 <= 0.0 or consoleFull1024 <= 0.0 \
                or consoleFull320 >= consoleFull1024 * 0.9:
            raise RuntimeError(
                f"console full max budget weak "
                f"(320 {consoleFull320:.2f} ms, 1024 {consoleFull1024:.2f} ms)")
        print(f"CONSOLE_MAX: quality 320x240 {consoleMax320:.2f} ms vs "
              f"1024x768 {consoleMax1024:.2f} ms; full 320x240 "
              f"{consoleFull320:.2f} ms vs 1024x768 {consoleFull1024:.2f} ms")

        #ai: a runtime virtual-resolution change must reload every target
        #   and produce the same frame as a cold 320 start.
        resizeTargets, resizeParity = scenarios.result("console_resize")
        print(f"CONSOLE_RESIZE: targets={resizeTargets} parity={resizeParity:.3f}")

        #ai: the preset browser root is env-overridable for authoring outside
        #   the shipped resource tree.
        preset_code, preset_log, _ = scenarios.result("gfx_preset_dir")
        if preset_code != 0:
            raise RuntimeError("GFX preset-dir run failed")
        if f"GFX_PRESET_SCAN: primary={presetRoot} roots=4 presets=2" not in preset_log:
            raise RuntimeError("GFX preset-dir/guest scan mismatch")
        if f"GFX_PRESET_DEFAULT: path={presetRoot}/untitled.json" not in preset_log:
            raise RuntimeError("GFX preset-dir default save path is wrong")

        default_code, default_log, _ = scenarios.result("default")
        if default_code != 0:
            raise RuntimeError(f"default workspace run failed ({default_code})")
        validate_default_workspace(default_log)
        validate_tab_rects(default_log)
    except (OSError, RuntimeError, ValueError) as error:
        failed = True
        print(f"EDITOR_HOST_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    except BaseException:
        failed = True
        raise
    finally:
        if scenarios is not None:
            scenarios.close(cancel=failed)
        if temporary_root is not None:
            temporary_root.cleanup()
    print("EDITOR_HOST_CHECK: PASS toolbar in title/gfx, F9 open+close, "
          "F9 remembered-workspace/editor-close guards, "
          "Sky/Background/Default workspaces, tab hit boxes sane, GFX hosted "
          "below the bars, hosted GFX native menu aligned, "
          "scene/inspector panels summonable, "
          "GFX/GFX Focus suite masks, aux asset/footer panels, "
          "renderer lab panels summonable without moving the dock, "
          "RHI state panel, "
          "Basic/Advanced/Expert lab and section coverage, "
          "320x240 virtual screen Soft/Sharp split, "
          "Console Max quality mask + Full 320<1024 budget, "
          "runtime buffer resize audit, "
          "preset-dir override")
    return 0


if __name__ == "__main__":
    sys.exit(main())
