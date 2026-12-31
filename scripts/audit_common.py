#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#opencode: shared helpers for the gX GPU audit scripts — settings safety,
#   deterministic scene runs, capture loading, image metrics, and a parallel
#   capture pool with private per-probe directories and optional caching.
#
#   Usage (typical):
#       from audit_common import (BIN, CapturePool, diff_frac, mean_luma,
#                                 run_scene, settings_preserved, strip_ansi)
#
#   Everything here is GPU-display dependent (DISPLAY, default :1) and must be
#   called under `make <gate>` or with DISPLAY exported, exactly like the
#   existing per-effect checks.

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

import audit_cache
#ai: GX-I254 — opt-in gate-internal process timing around engine runs.
import gate_profile
import gx_paths

#opencode: gates whose assertions depend on the engine's own window geometry
#   (absolute pixel bands, picked targets, camera crops) call
#   keep_engine_size() once so the smaller default audit window does not
#   apply to them.
_keep_engine_size = False


def keep_engine_size():
    global _keep_engine_size
    _keep_engine_size = True
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build" / "gX_build"
#ai: GX-I178 — scratch/cache roots prefer tmpfs and stay env-overridable.
SCRATCH = gx_paths.scratch_root()
CACHE_ROOT = gx_paths.cache_root()
SHADER_CACHE = gx_paths.shader_cache()
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
LUMA_WEIGHTS = np.array([0.299, 0.587, 0.114], dtype=np.float32)

DEFAULT_TIMEOUT = 120
MATRIX_WIDTH = 1024
MATRIX_HEIGHT = 768
MATRIX_FPS = 60
DEFAULT_SHOT_FRAME = 120

#opencode: ambient test hooks a probe must be able to override authoritatively.
HOOK_PREFIXES = ("GX_T_", "GX_CAM_", "GX_FOG_", "GX_SNOW_", "GX_SNOWFALL_",
                 "GX_RAIN_", "GX_FOGSPRITE_", "GX_SPLAT_", "GX_MIRROR_",
                 "GX_PROBE_", "GX_EXTRA_", "GX_LAYOUT_", "GX_RAYMARCH_",
                 "GX_UI_", "GX_VIRTUAL_", "GX_PRESENT_", "GX_WINDOW_",
                 "GX_CONSOLE_", "GX_RESIZE_", "GX_GUI_", "GX_CARTRIDGE_",
                 "GX_RT_", "GX_GFX_PRESET_", "GX_BENCHMARK_",
                 "GX_TRANSITION_", "GX_GFX_", "GX_PP_", "GX_DRAW_",
                 "GX_TOOLS_", "GX_EDITOR_")
#ai: idea=GX-I341 — GX_MODULE is an ambient module selection hook.
HOOK_KEYS = ("GX_SCREENSHOT_DIR", "GX_SHOT_FRAME", "GX_SHOT_FORCE", "GX_FRAMES",
              "GX_FIXED_DT", "GX_SKY_CHECK", "GX_GFX_RAYMARCH_DEPTH",
              "GX_REDUCE_MOTION", "GX_GFX_BUFFER_AUDIT", "GX_AI_INPUT",
              "GX_SHOT_READY_FRAMES", "GX_NO_SHADER_CACHE",
              "GX_LOW_GPU_PREVIEW", "GX_LOW_SAMPLER_FRAG", "GX_MODULE")


def display():
    return os.environ.get("DISPLAY", ":1")


#ai: GX-I195 — a complete child environment from scene_env(). run_scene must
#   use it as-is instead of merging ambient hooks a second time.
class SceneEnvironment(dict):
    """Complete child environment produced by scene_env()."""


def strip_hooks(environment):
    """Remove ambient test hooks so a probe's own overrides are authoritative."""
    for key in list(environment):
        if key == "GX_SETTINGS_PATH":
            continue
        if key.startswith(HOOK_PREFIXES) or key in HOOK_KEYS:
            environment.pop(key, None)
    return environment


@contextlib.contextmanager
def _settings_override(seed_bytes=None, seed_json=None):
    """Point the engine at a private settings file for this process tree."""
    base = SCRATCH
    base.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="gx_settings_", dir=base))
    path = directory / "settings.json"
    if seed_bytes is not None:
        path.write_bytes(seed_bytes)
    elif seed_json is not None:
        path.write_text(json.dumps(seed_json, indent=2) + "\n", encoding="utf-8")
    previous = os.environ.get("GX_SETTINGS_PATH")
    os.environ["GX_SETTINGS_PATH"] = str(path)
    try:
        yield path
    finally:
        if previous is None:
            os.environ.pop("GX_SETTINGS_PATH", None)
        else:
            os.environ["GX_SETTINGS_PATH"] = previous
        shutil.rmtree(directory, ignore_errors=True)


def fresh_capture_root(name):
    """Create a per-run capture directory under the audit scratch root."""
    root = SCRATCH / name
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="run-", dir=root))


#ai: GX-I195 — gates that publish a browsable matrix still need one private
#   directory per invocation, or a concurrent run can overwrite its evidence.
def fresh_output_root(base):
    """Create a private run directory under a caller-selected output root."""
    root = Path(base).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    return str(Path(tempfile.mkdtemp(prefix="run-", dir=root)))


#ai: GX-I195 — publish the completed run atomically so reviewers never need
#   to guess which private run directory is current.
def publish_run_pointer(base, run, report, mode, rows, failures=0):
    root = Path(base).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": 1,
        "run": str(Path(run).resolve()),
        "report": str(Path(report).resolve()),
        "mode": str(mode),
        "rows": int(rows),
        "failures": int(failures),
    }
    names = ["latest.json"]
    if mode in ("full", "quick"):
        names.append(f"latest-{mode}.json")
    for name in names:
        target = root / name
        descriptor, temporary = tempfile.mkstemp(
            prefix=".latest-", dir=str(root))
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return payload


def read_run_pointer(base, mode=None):
    root = Path(base).expanduser()
    name = f"latest-{mode}.json" if mode else "latest.json"
    try:
        data = json.loads((root / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != 1:
        return None
    return data


def require_hdr_dump(log, path, frame, width, height):
    """Require the producer's own path/extent/frame record for this run."""
    marker = f"HDRDUMP path={path} size={width}x{height} frame={frame}"
    if marker not in log:
        raise RuntimeError(f"HDR dump producer record missing: {marker}")
    if not os.path.isfile(path):
        raise RuntimeError(f"HDR dump was not produced: {path}")


def strip_ansi(text):
    return ANSI_RE.sub("", text)


#opencode: scene viewport from the editor's GX_DOCK_TRACE line, clamped to the
#   capture — gates compare scene pixels without the panels (whose text varies
#   with the run).
DOCK_RE = re.compile(r"GFX_DOCK:.*viewport=\((\d+),(\d+),(\d+),(\d+)\)")


def dock_viewport(log, width, height):
    """Last traced dock viewport, or the full capture when untraced."""
    match = None
    for candidate in DOCK_RE.findall(log or ""):
        match = candidate
    if not match:
        return (0, 0, width, height)
    x, y, w, h = (int(value) for value in match)
    x = max(0, min(x, width - 1))
    y = max(0, min(y, height - 1))
    w = max(1, min(w, width - x))
    h = max(1, min(h, height - y))
    return (x, y, w, h)


@contextlib.contextmanager
def settings_preserved():
    """Run against a private copy of the user's settings file."""
    settings = ROOT / "resources" / "settings.json"
    previous = settings.read_bytes() if settings.exists() else None
    with _settings_override(seed_bytes=previous):
        yield


@contextlib.contextmanager
def settings_clean():
    """Run visual gates against an empty settings seed, not user UI state."""
    with _settings_override(seed_json={}):
        yield


#ai: GX-I123 — per-run gate scratch. A passing run removes its own directory;
#   a failure or GX_KEEP_EVIDENCE keeps it and prints the path. The helper only
#   removes directories it created, never a caller's pre-existing path.
def keep_evidence(value=None):
    if value is None:
        value = os.environ.get("GX_KEEP_EVIDENCE", "")
    return str(value).strip().lower() in ("1", "true", "yes", "on")


@contextlib.contextmanager
def scratch_run(name, root=None, keep=None):
    """Yield a run dir directly under root (default SCRATCH/name)."""
    base = Path(root) if root is not None else (SCRATCH / name)
    base_existed = base.exists()
    base.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=base))
    keep_run = keep_evidence(keep)
    try:
        yield run
    except BaseException:
        print(f"EVIDENCE: failure evidence kept at {run}", file=sys.stderr)
        raise
    else:
        if keep_run:
            print(f"EVIDENCE: kept at {run}")
            return
        shutil.rmtree(run, ignore_errors=True)
        if run.exists():
            print(f"EVIDENCE: cleanup incomplete at {run}",
                  file=sys.stderr)
        if not base_existed:
            try:
                base.rmdir()
            except OSError:
                pass


#ai: M8 — console gates need a deterministic 320x240 Soft profile; an ignored
#   user settings file must not decide whether PRISM-1/GRAIN rows exist.
CONSOLE_SETTINGS = {
    "schema": 1,
    "screenWidth": 320,
    "screenHeight": 240,
    "windowWidth": 1024,
    "windowHeight": 768,
    "presentFilter": 1,
    "consoleSSAA2x": 0,
    "consolePRISM1": 0,
    "consoleGrain": 0,
}


@contextlib.contextmanager
def console_settings():
    """Run with a private console fixture; never touch the user file."""
    with _settings_override(seed_json=CONSOLE_SETTINGS):
        yield


def with_settings_preserved(callback):
    """Callback form kept for the existing per-effect checks."""
    with settings_preserved():
        callback()


@contextlib.contextmanager
def engine_default_settings():
    """Run with no persisted user settings (private, missing path).

    Reflection gates need deterministic window/FOV/console defaults; a
    gitignored 320x240 console settings file must not silently change the
    captured resolution or camera. The user file stays untouched.
    """
    with _settings_override():
        yield


def scene_env(env=None, clean=False, **extra):
    """Environment for one deterministic scene run (user settings protected).

    Audit runs default to an unmapped window (GX_AUDIT_WINDOW=hidden) so
    nothing appears on the desktop and the pointer is never grabbed; set
    GX_AUDIT_ONSCREEN=1 to opt back into a normal window for debugging.
    clean=True strips ambient test hooks first so the probe's overrides win.
    """
    result = dict(os.environ)
    if clean:
        strip_hooks(result)
    result["GX_NO_SETTINGS_SAVE"] = "1"
    try:
        SHADER_CACHE.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    result.setdefault("GX_SHADER_CACHE_DIR", str(SHADER_CACHE))
    #ai: the out-of-box level is Basic; headless editor gates default to the
    #   practical Advanced surface unless they explicitly pin a level.
    result.setdefault("GX_UI_LEVEL", "advanced")
    #opencode: scene probes exercise the scene, not the unit suite; the suite
    #   runs explicitly in --test-only (make check and the contract gates) and
    #   `--test-only` still forces it. Keeping it out of every capture avoids
    #   paying the suite per spawn and keeps a rare test-only fault from
    #   flaking unrelated gates. A probe can opt back in with GX_SKIP_TESTS=0.
    result.setdefault("GX_SKIP_TESTS", "1")
    #ai: audits keep the deterministic demo scene; the composed editor
    #    showcase is a manual/authoring default, not a gate fixture.
    result.setdefault("GX_EDITOR_DEFAULT_SCENE", "0")
    result["DISPLAY"] = display()
    #ai: GX-I195 — console timestamps and localized text are gate inputs; pin
    #   them so parsed evidence and screenshots do not vary by host locale.
    result["TZ"] = "UTC"
    result["LC_ALL"] = "C"
    result["LANG"] = "C"
    if os.environ.get("GX_AUDIT_ONSCREEN") != "1":
        result.setdefault("GX_AUDIT_WINDOW", "hidden")
    for source in (env, extra):
        for key, value in (source or {}).items():
            if value is not None:
                result[key] = str(value)
    return SceneEnvironment(result)


def run_scene(scene, env=None, *, binary=None, width=MATRIX_WIDTH,
              height=MATRIX_HEIGHT,
              fps=MATRIX_FPS, frames=None, shot_frame=DEFAULT_SHOT_FRAME,
              screenshot_dir=None, timeout=DEFAULT_TIMEOUT, check=True,
              extra_args=(), screenshot_after=False, clean=False,
              profile_label=None):
    """Run the engine once; capture a screenshot when screenshot_dir is given.

    binary overrides the default build for checks that use an isolated
    configuration (e.g. build/gl-level33/gX_build).
    screenshot_after=True switches to --ai-screenshot-after (required by the
    GX_BURST multi-frame capture path) instead of --ai-screenshot-final.
    clean=True strips ambient audit hooks at the final subprocess boundary.
    A SceneEnvironment from scene_env() is already complete and authoritative;
    clean is ignored for it because re-merging would reintroduce ambient hooks.
    """
    #ai: GX-I195 — never clean and then re-merge the ambient environment.
    if isinstance(env, SceneEnvironment):
        environment = dict(env)
    else:
        environment = scene_env(env, clean=clean)
    if frames is not None:
        environment["GX_FRAMES"] = str(frames)
    command = [str(binary or BIN), scene]
    #opencode: None sizes keep the engine's own window defaults unless the
    #   audit-size override is active. Audits default to a smaller hidden
    #   window (much less desktop lag, faster frames); checks that need
    #   absolute pixel bands pass explicit sizes or set GX_AUDIT_FULLSIZE=1.
    if width is not None and height is not None:
        command += ["--screenWidth", str(width), "--screenHeight", str(height)]
    elif not _keep_engine_size and environment.get("GX_AUDIT_FULLSIZE") != "1":
        command += ["--screenWidth",
                    environment.get("GX_AUDIT_WIDTH", "1024"),
                    "--screenHeight",
                    environment.get("GX_AUDIT_HEIGHT", "768")]
    if fps:
        command += ["--targetFPS", str(fps)]
    if screenshot_dir is not None:
        environment["GX_SCREENSHOT_DIR"] = str(screenshot_dir)
        #opencode: None keeps whatever GX_SHOT_FRAME the probe env (or the
        #   engine default) already specifies.
        if shot_frame is not None:
            environment["GX_SHOT_FRAME"] = str(shot_frame)
        if screenshot_after:
            command += ["--ai-screenshot-after", str(shot_frame)]
        else:
            command.append("--ai-screenshot-final")
    command += list(extra_args)
    label = profile_label
    if label is None:
        parts = [f"engine:{scene}"]
        frame_count = environment.get("GX_FRAMES")
        if frame_count:
            parts.append(f"frames={frame_count}")
        if screenshot_dir is not None:
            parts.append("shot")
        tools = environment.get("GX_TOOLS_OPEN")
        if tools:
            parts.append(f"tools={tools}")
        label = ":".join(parts)
    result = gate_profile.run(
        command, label=label, cwd=ROOT, env=environment, text=True,
        encoding="utf-8", stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=timeout)
    if check and result.returncode != 0:
        raise RuntimeError(f"{scene} exited {result.returncode}\n"
                           f"{strip_ansi(result.stdout)[-2000:]}")
    return result


def newest_shot(directory):
    shots = list(Path(directory).glob("gXss_*.png"))
    return max(shots, key=lambda path: path.stat().st_mtime) if shots else None


def load_rgb(path):
    return np.asarray(Image.open(path).convert("RGB")).astype(np.float32)


def luma(image):
    return (image * LUMA_WEIGHTS).sum(axis=2)


def diff_frac(a, b, cut=10.0):
    """Fraction of pixels whose mean channel delta exceeds cut (0..255)."""
    return float((np.abs(a - b).mean(axis=2) > cut).mean())


def mean_luma(image):
    return float(luma(image).mean())


def mean_abs_diff(a, b):
    """Mean absolute RGB delta in 0..255 units (pairwise, same shape)."""
    return float(np.abs(a.astype(np.float32) - b.astype(np.float32)).mean())


def blown_fraction(image, cut=250.0):
    """Fraction of pixels above the blow-out cut on any channel."""
    return float((image > cut).mean())


def black_fraction(image, cut=8.0):
    return float((image.mean(axis=2) < cut).mean())


def magenta_fraction(image):
    #opencode: bloom/composite shaders write a magenta error sentinel when a
    #   pass fails to assign finalColor; any surviving sentinel is a defect.
    red, green, blue = image[..., 0], image[..., 1], image[..., 2]
    return float(((red > 200) & (green < 60) & (blue > 200)).mean())


def chroma_spread(image):
    """Mean (max channel - min channel); 0 = grayscale, high = saturated."""
    return float((image.max(axis=2) - image.min(axis=2)).mean())


def luma_std(image):
    return float(luma(image).std())


def edge_center_ratio(image, border=0.12):
    """Border-ring luma over center luma; vignette darkens the ring."""
    height, width = image.shape[:2]
    values = luma(image)
    bx, by = int(width * border), int(height * border)
    ring = np.concatenate([values[:by, :].ravel(), values[-by:, :].ravel(),
                           values[:, :bx].ravel(), values[:, -bx:].ravel()])
    center = values[by:-by, bx:-bx]
    center_mean = float(center.mean()) if center.size else 1.0
    return float(ring.mean()) / max(center_mean, 1e-4)


#ai: fingerprint the selected binary, including its identity, for isolated profiles.
def _fingerprint(scene, env, width, height, fps, shot_frame, extra_args=(), binary=None):
    selected_binary = Path(binary or BIN).resolve()
    #ai: source-input identity, not the relinked binary's mtime/size. The
    #    sibling CMakeCache is included for isolated-build binaries.
    inputs = audit_cache.build_input_digest(binary=selected_binary)
    payload = {
        "scene": scene,
        "env": sorted((key, str(value)) for key, value in (env or {}).items()
                      if key not in ("GX_SCREENSHOT_DIR", "GX_SHOT_FRAME")),
        "width": width, "height": height, "fps": fps,
        "shot_frame": shot_frame,
        "args": list(extra_args),
        "inputs": inputs,
        "binary_path": str(selected_binary),
    }
    digest = hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return digest[:16]


#ai: GX-I287 — stable producer/consumer identity for bounded control reuse.
#   Output-only destination variables are ignored; every input that selects
#   rendered pixels or files is included.
CAPTURE_IDENTITY_VERSION = 1


def capture_identity(scene, env, *, width, height, fps=MATRIX_FPS,
                     extra_args=(), binary=None):
    selected = Path(binary or BIN).resolve()
    ignored = ("GX_RT_DUMP_DIR", "GX_SCREENSHOT_DIR")
    canonical_env = sorted(
        (str(key), str(value)) for key, value in (env or {}).items()
        if value is not None and str(key) not in ignored)
    payload = {
        "version": CAPTURE_IDENTITY_VERSION,
        "scene": str(scene),
        "env": canonical_env,
        "width": int(width),
        "height": int(height),
        "fps": None if fps is None else int(fps),
        "args": [str(arg) for arg in extra_args],
        "inputs": audit_cache.build_input_digest(binary=selected),
        "binary_path": str(selected),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


#ai: GX-I195 — consume the producer's export record instead of trusting a
#   filename or mtime. Requested and rendered frames must match.
EXPORT_RE = re.compile(
    r"SCREENSHOT_EXPORT: requested=(\d+) rendered=(\d+) stage=(\w+) "
    r"path=(\S+) size=(\d+)x(\d+) accepted=(\d+) ready=(\d) slow=(\d)")


def verify_export_record(log, requested=None, width=None, height=None,
                         path=None):
    matches = EXPORT_RE.findall(log or "")
    if not matches:
        return False, "screenshot export record missing"
    req, rendered, stage, record_path, record_w, record_h, accepted, ready, slow =         matches[-1]
    if accepted != "1":
        return False, "screenshot export was rejected"
    if requested is not None and int(req) != int(requested):
        return False, f"export requested frame {req} != {requested}"
    if int(rendered) != int(req):
        return False, f"export rendered frame {rendered} != requested {req}"
    if width is not None and int(record_w) != int(width):
        return False, f"export width {record_w} != {width}"
    if height is not None and int(record_h) != int(height):
        return False, f"export height {record_h} != {height}"
    if path is not None and Path(record_path).name != Path(path).name:
        return False, f"export path {record_path} != {path}"
    return True, ""


#ai: GX-I195 — child producer record for the effective settings fixture.
SETTINGS_EFFECTIVE_RE = re.compile(
    r"SETTINGS_EFFECTIVE: source=(\S+) screen=(\d+)x(\d+) "
    r"window=(\d+)x(\d+) uiScale=([\d.]+) uiLevel=(-?\d+) theme=(-?\d+) "
    r"prism=(\d) grain=(\d) ssaa=(\d) filter=(\d)")


def verify_effective_settings(log, source_contains=None, screen=None,
                              window=None, ui_scale=None, ui_level=None,
                              theme=None, prism=None, grain=None, ssaa=None,
                              present_filter=None):
    matches = SETTINGS_EFFECTIVE_RE.findall(log or "")
    if not matches:
        return False, "effective settings record missing"
    (source, sw, sh, ww, wh, scale, level, theme_value, prism_value,
     grain_value, ssaa_value, filter_value) = matches[-1]
    if source_contains and source_contains not in source:
        return False, f"settings source {source} does not contain {source_contains}"
    if screen is not None and (int(sw), int(sh)) != tuple(screen):
        return False, f"settings screen {sw}x{sh} != {screen}"
    if window is not None and (int(ww), int(wh)) != tuple(window):
        return False, f"settings window {ww}x{wh} != {window}"
    for expected, actual, name in (
            (ui_scale, float(scale), "uiScale"),
            (ui_level, int(level), "uiLevel"),
            (theme, int(theme_value), "theme"),
            (prism, int(prism_value), "prism"),
            (grain, int(grain_value), "grain"),
            (ssaa, int(ssaa_value), "ssaa"),
            (present_filter, int(filter_value), "filter")):
        if expected is not None and actual != expected:
            return False, f"settings {name} {actual} != {expected}"
    return True, ""


def _env_positive_int(name):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


class CapturePool:
    """Deterministic scene captures in parallel, one private dir per probe.

    cache=True reuses a capture only when the binary fingerprint and the full
    request (scene + env + geometry) match — safe for local iteration, and
    opt-in because it can hide driver-side regressions in CI.
    """

    #ai: keep profile selection local to the pool rather than changing module globals.
    def __init__(self, jobs=4, raw_dir=None, timeout=DEFAULT_TIMEOUT, cache=False,
                 binary=None, strict_export=False):
        self.jobs = max(1, int(jobs))
        self.raw_dir = Path(raw_dir or (SCRATCH / "audit_raw"))
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.cache = cache
        self.binary = Path(binary) if binary is not None else None
        self.strict_export = strict_export
        self.logs = {}
        self.last_capture = None
        self._stats_lock = threading.Lock()

    def _cached(self, key, fingerprint):
        sidecar = self.raw_dir / f"{key}.json"
        shot = self.raw_dir / f"{key}.png"
        if not (self.cache and shot.is_file() and sidecar.is_file()):
            return None
        try:
            if json.loads(sidecar.read_text())["fingerprint"] == fingerprint:
                return shot
        except (OSError, ValueError, KeyError):
            pass
        return None

    def _record_capture_event(self, events, key, phase, attempt, outcome,
                              reason, seconds):
        with self._stats_lock:
            events.append({
                "key": key,
                "phase": phase,
                "attempt": attempt,
                "outcome": outcome,
                "reason": reason,
                "seconds": round(seconds, 4),
            })

    def _capture(self, key, scene, env, width, height, fps, shot_frame, retries,
                 extra_args=(), *, stats=None, phase="direct"):
        fingerprint = _fingerprint(scene, env, width, height, fps, shot_frame,
                                   extra_args, self.binary)
        cached = self._cached(key, fingerprint)
        if cached is not None:
            if stats is not None:
                self._record_capture_event(
                    stats, key, "cache", 0, "cached", "", 0.0)
            return cached
        destination = self.raw_dir / f"{key}.png"
        for attempt in range(1, retries + 2):
            started = time.monotonic()
            private = Path(tempfile.mkdtemp(prefix=f"{key}_", dir=self.raw_dir))
            outcome = "failure"
            reason = ""
            try:
                result = run_scene(
                    scene, env, binary=self.binary, width=width, height=height,
                    fps=fps, shot_frame=shot_frame, screenshot_dir=private,
                    timeout=self.timeout, extra_args=extra_args)
                self.logs[key] = result.stdout or ""
                shot = newest_shot(private)
                if self.strict_export:
                    accepted, _detail = verify_export_record(
                        result.stdout, requested=shot_frame, width=width,
                        height=height, path=shot)
                    if not accepted:
                        reason = "strict-export"
                    elif shot:
                        shutil.copyfile(shot, destination)
                        (self.raw_dir / f"{key}.json").write_text(
                            json.dumps({"fingerprint": fingerprint}))
                        outcome = "success"
                    else:
                        reason = "missing-screenshot"
                elif shot:
                    shutil.copyfile(shot, destination)
                    (self.raw_dir / f"{key}.json").write_text(
                        json.dumps({"fingerprint": fingerprint}))
                    outcome = "success"
                else:
                    reason = "missing-screenshot"
            except subprocess.TimeoutExpired:
                reason = "timeout"
            except subprocess.SubprocessError:
                reason = "subprocess-error"
            except OSError:
                reason = "os-error"
            except BaseException as error:
                if stats is not None:
                    self._record_capture_event(
                        stats, key, phase, attempt, "failure",
                        "exception:" + type(error).__name__,
                        time.monotonic() - started)
                raise
            finally:
                shutil.rmtree(private, ignore_errors=True)
            if stats is not None:
                self._record_capture_event(
                    stats, key, phase, attempt, outcome, reason,
                    time.monotonic() - started)
            if outcome == "success":
                return destination
        return None

    def _summarize_capture(self, events, keys, results):
        order = {"cache": -1, "parallel": 0, "direct": 0, "serial-recovery": 1}
        by_key = {key: [] for key in keys}
        for event in events:
            by_key.setdefault(event["key"], []).append(event)
        failure_causes = {}
        first_failure_causes = {}
        key_summaries = {}
        cached_keys = []
        retried_keys = []
        recovered_keys = []
        failed_keys = []
        serial_recovery_keys = []
        total_attempts = 0
        parallel_attempts = 0
        serial_recovery_attempts = 0
        for key in sorted(keys):
            key_events = sorted(
                by_key.get(key, []),
                key=lambda item: (order.get(item["phase"], 2),
                                  item["attempt"]))
            cached = any(event["outcome"] == "cached" for event in key_events)
            attempts = [event for event in key_events
                        if event["outcome"] != "cached"]
            failures = [event for event in attempts
                        if event["outcome"] == "failure"]
            first_failure = failures[0]["reason"] if failures else ""
            if cached:
                outcome = "cached"
                cached_keys.append(key)
            elif key in results:
                outcome = "success"
            else:
                outcome = "failed"
                failed_keys.append(key)
            if len(attempts) > 1:
                retried_keys.append(key)
            if outcome == "success" and failures:
                recovered_keys.append(key)
            if any(event["phase"] == "serial-recovery"
                   for event in key_events):
                serial_recovery_keys.append(key)
            if first_failure:
                first_failure_causes[first_failure] = (
                    first_failure_causes.get(first_failure, 0) + 1)
            for failure in failures:
                cause = failure["reason"]
                failure_causes[cause] = failure_causes.get(cause, 0) + 1
            phases = {}
            for event in attempts:
                phase = event["phase"]
                phases[phase] = phases.get(phase, 0) + 1
            key_summaries[key] = {
                "attempts": len(attempts),
                "phases": dict(sorted(phases.items())),
                "failures": len(failures),
                "first_failure": first_failure,
                "outcome": outcome,
                "seconds": round(
                    sum(event["seconds"] for event in attempts), 4),
            }
            total_attempts += len(attempts)
            parallel_attempts += phases.get("parallel", 0)
            serial_recovery_attempts += phases.get("serial-recovery", 0)
        outer_jobs = _env_positive_int("GX_AUDIT_OUTER_JOBS")
        inner_jobs = self.jobs
        return {
            "gate": os.environ.get("GX_AUDIT_GATE", ""),
            "outer_jobs": outer_jobs,
            "inner_jobs": inner_jobs,
            "worker_bound": (inner_jobs * outer_jobs
                             if outer_jobs is not None else inner_jobs),
            "concurrency_scope": ("outer-and-nested"
                                  if outer_jobs is not None else "nested-only"),
            "requests": len(keys),
            "cached_keys": sorted(cached_keys),
            "retried_keys": sorted(retried_keys),
            "recovered_keys": sorted(recovered_keys),
            "failed_keys": sorted(failed_keys),
            "serial_recovery_keys": sorted(serial_recovery_keys),
            "total_attempts": total_attempts,
            "parallel_attempts": parallel_attempts,
            "serial_recovery_attempts": serial_recovery_attempts,
            "first_failure_causes": dict(sorted(first_failure_causes.items())),
            "failure_causes": dict(sorted(failure_causes.items())),
            "keys": key_summaries,
        }

    def capture_all(self, requests, *, width=MATRIX_WIDTH, height=MATRIX_HEIGHT,
                    fps=MATRIX_FPS, shot_frame=DEFAULT_SHOT_FRAME, retries=1):
        """requests: {key: (scene, env[, extra_args])} -> {key: Path}.

        Captures run in parallel first; any stragglers are retried one at a
        time, because GPU context contention makes a few parallel launches
        fail intermittently while serial runs are reliable.
        """
        safe = {}
        for key, request in requests.items():
            scene, env = request[0], request[1]
            extra_args = request[2] if len(request) > 2 else ()
            safe[re.sub(r"[^A-Za-z0-9_.-]", "_", key)] = (scene, env, extra_args)
        results = {}
        events = []
        self.logs.clear()
        with ThreadPoolExecutor(max_workers=self.jobs) as executor:
            futures = {
                executor.submit(self._capture, key, scene, env, width, height,
                                fps, shot_frame, retries, extra_args,
                                stats=events, phase="parallel"): key
                for key, (scene, env, extra_args) in safe.items()
            }
            for future in as_completed(futures):
                key = futures[future]
                try:
                    path = future.result()
                except Exception:
                    path = None
                if path is not None:
                    results[key] = path
        for key, (scene, env, extra_args) in safe.items():
            if key in results:
                continue
            path = self._capture(key, scene, env, width, height, fps,
                                 shot_frame, retries + 1, extra_args,
                                 stats=events, phase="serial-recovery")
            if path is not None:
                results[key] = path
        self.last_capture = self._summarize_capture(events, safe, results)
        gate_profile.record_capture_stats(self.last_capture)
        return results
