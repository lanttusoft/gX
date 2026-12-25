#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I120 quick collector — local-only machine and engine report. It
#   invokes the existing hardware report, unit suite and a fixed title smoke;
#   it never opens a network connection, uploads a file or writes outside the
#   requested output directory. Raw hardware identifiers are opt-in.

import argparse
import datetime
import json
import math
import os
import platform
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import unit_result


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build" / "gX_build"
README = ROOT / "readme.txt"
CMAKE_CACHE = ROOT / "build" / "CMakeCache.txt"
SCHEMA = "gx.diagnostic_report/1"
COMPARE_SCHEMA = "gx.diagnostic_compare/1"
GENERATOR = "scripts/gx_diagnose.py"
MAX_LOG_BYTES = 4 * 1024 * 1024

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
HW_VENDOR_RE = re.compile(
    r'HW_REPORT: vendor="([^"]*)" renderer="([^"]*)" version="([^"]*)" '
    r'glsl="([^"]*)"')
HW_LEVEL_RE = re.compile(r"HW_REPORT: gl=(\d+)\.(\d+) es=(\d) shader=(\d+)")
HW_FLAGS_RE = re.compile(r"HW_REPORT: flags (.+)")
HW_FLAG_ITEM_RE = re.compile(r"(\w+)=(\d)")
HW_LIMITS_RE = re.compile(
    r"HW_REPORT: limits texture_units=(\d+) texture_size=(\d+) "
    r"color_attachments=(\d+) uniform_components=(\d+)")
HW_TIER_RE = re.compile(r'HW_REPORT: tier=(\S+) reason="([^"]*)"')
HW_RENDERER_CLASS_RE = re.compile(
    r"HW_REPORT: renderer_class=(hardware|software|unknown)")
HW_VIRTUAL_RE = re.compile(
    r"HW_REPORT: virtual_gpu=(\S+) vram_mb=(\d+) simulated=1")
TEST_RE = re.compile(r"TEST_ONLY: (\d+) errors")
VERSION_RE = re.compile(r"v?(\d+\.\d+\.\d+)(?:_([0-9A-Za-z]+))?\s+\(([^)]+)\)")
CACHE_BUILD_RE = re.compile(r"^CMAKE_BUILD_TYPE:[A-Z]+=(.*)$", re.M)
CACHE_CC_RE = re.compile(r"^CMAKE_C_COMPILER:[A-Z]+=(.*)$", re.M)
CACHE_CXX_RE = re.compile(r"^CMAKE_CXX_COMPILER:[A-Z]+=(.*)$", re.M)

FEATURE_HOOKS = (
    ("shadows", "GX_T_SHADOWS"),
    ("ssao", "GX_T_SSAO"),
    ("ssr", "GX_T_SSR"),
    ("bloom", "GX_T_BLOOM"),
    ("volume-fog", "GX_T_FOG"),
    ("particles", "GX_T_PARTICLES"),
    ("dof", "GX_T_DOF"),
    ("motion-blur", "GX_T_MOTIONBLUR"),
    ("fxaa", "GX_T_FXAA"),
    ("taa", "GX_T_TAA"),
    ("lens-flare", "GX_T_LENSFLARE"),
)

FEATURE_NOTES = {
    "shadows": "sun-shadow path",
    "ssao": "GX_T_SSAO also enables the default SSGI path; the top stage "
            "may be ssgi rather than ssao",
    "ssr": "HDR screen-space reflections",
    "bloom": "toggles the HDR bloom composite/display path",
    "volume-fog": "uses shadow inputs; may be a no-op without shadows",
    "particles": "particle update/render buffers",
    "dof": "depth-of-field chain",
    "motion-blur": "velocity/motion-blur chain",
    "fxaa": "display-domain FXAA",
    "taa": "temporal accumulation/resolve",
    "lens-flare": "display-domain overlay; may depend on bloom",
}

PRIVACY_OMITTED = (
    "hostname",
    "username",
    "home_directory",
    "environment_dump",
    "ip_address",
    "mac_address",
    "hardware_serial",
    "raw_cpu_model",
    "raw_gpu_vendor_renderer",
    "raw_driver_version",
    "process_list",
    "screenshots",
    "full_logs",
)


def strip_ansi(text):
    return ANSI_RE.sub("", text or "")


def repo_revision():
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"], cwd=ROOT,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            timeout=10, check=True).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=10, check=True).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return "unknown", False
    return (revision or "unknown"), dirty


def engine_identity():
    label = "unknown"
    version = "unknown"
    channel = "unknown"
    if README.is_file():
        first = README.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in first[:12]:
            match = VERSION_RE.search(line)
            if match:
                version = match.group(1)
                channel = match.group(3).strip()
                label = line.strip()
                break
    build_type = "unknown"
    compiler = "unknown"
    if CMAKE_CACHE.is_file():
        cache = CMAKE_CACHE.read_text(encoding="utf-8", errors="replace")
        match = CACHE_BUILD_RE.search(cache)
        if match and match.group(1):
            build_type = match.group(1)
        match = CACHE_CC_RE.search(cache) or CACHE_CXX_RE.search(cache)
        if match and match.group(1):
            compiler = Path(match.group(1)).name
    revision, dirty = repo_revision()
    return {
        "version": version,
        "channel": channel,
        "label": label,
        "revision": revision,
        "dirty": dirty,
        "build_type": build_type,
        "compiler": compiler,
    }


def cores_class(cores):
    if cores is None:
        return "unknown"
    if cores <= 2:
        return "1-2"
    if cores <= 4:
        return "3-4"
    if cores <= 8:
        return "5-8"
    if cores <= 16:
        return "9-16"
    return "17+"


def ram_class(gib):
    if gib is None:
        return "unknown"
    if gib < 8:
        return "<8 GiB"
    if gib < 16:
        return "8-15 GiB"
    if gib < 32:
        return "16-31 GiB"
    if gib < 64:
        return "32-63 GiB"
    return "64+ GiB"


def cpu_info(include_identifiers):
    cores = None
    try:
        cores = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        cores = os.cpu_count()
    info = {
        "logical_cores": cores,
        "core_class": cores_class(cores),
    }
    if include_identifiers:
        model = None
        try:
            for line in Path("/proc/cpuinfo").read_text(
                    encoding="utf-8", errors="replace").splitlines():
                if line.lower().startswith("model name"):
                    model = line.split(":", 1)[1].strip()
                    break
        except OSError:
            pass
        info["model"] = model or "unknown"
    return info


def memory_info(include_identifiers):
    total = None
    try:
        for line in Path("/proc/meminfo").read_text(
                encoding="utf-8", errors="replace").splitlines():
            if line.startswith("MemTotal:"):
                total = int(line.split()[1]) / (1024.0 * 1024.0)
                break
    except (OSError, ValueError):
        pass
    info = {"class": ram_class(total)}
    if include_identifiers and total is not None:
        info["total_gib"] = round(total, 1)
    return info


def os_info():
    return {
        "family": platform.system() or "unknown",
        "arch": platform.machine() or "unknown",
        "kernel": platform.release() or "unknown",
    }


def vendor_class(vendor):
    lowered = (vendor or "").lower()
    for name in ("nvidia", "amd", "intel", "mesa", "apple", "microsoft"):
        if name in lowered:
            return name
    return "other"


# [ai: idea=GX-I301, reason="renderer class and startup failure codes"]
def classify_startup_failure(log):
    text = (log or "").lower()
    if not text:
        return None
    if ("display environment variable is missing" in text
            or "failed to connect to the wayland display" in text
            or "cannot open display" in text
            or "failed to open x11 display" in text):
        return "no_display"
    if ("backend: forced failure" in text
            or "forced failure (gx_force_backend_fail" in text):
        return "forced_failure"
    if "failed to initialize glfw" in text:
        return "glfw_init_failed"
    if ("failed to initialize graphics device" in text
            or "failed to initialize window" in text
            or "backend: initwindow failed" in text
            or "backend window/context acquisition failed" in text
            or "glx:" in text or "egl:" in text or "wgl:" in text):
        return "context_failed"
    return None


def parse_hardware_report(log, include_identifiers):
    vendor = HW_VENDOR_RE.search(log)
    level = HW_LEVEL_RE.search(log)
    flags = HW_FLAGS_RE.search(log)
    limits = HW_LIMITS_RE.search(log)
    tier = HW_TIER_RE.search(log)
    renderer_class = HW_RENDERER_CLASS_RE.search(log)
    virtual = HW_VIRTUAL_RE.search(log)
    if not (vendor and level and flags and limits and tier):
        data = {"status": "unavailable"}
        failure = classify_startup_failure(log)
        if failure:
            data["startup_failure"] = failure
        return data
    data = {
        "status": "pass",
        "vendor_class": vendor_class(vendor.group(1)),
        "renderer_class": (renderer_class.group(1)
                           if renderer_class else "unknown"),
        "gl": f"{int(level.group(1))}.{int(level.group(2))}",
        "es": bool(int(level.group(3))),
        "shader_model": int(level.group(4)),
        "flags": {key: int(value) for key, value in
                  HW_FLAG_ITEM_RE.findall(flags.group(1))},
        "limits": {
            "texture_units": int(limits.group(1)),
            "texture_size": int(limits.group(2)),
            "color_attachments": int(limits.group(3)),
            "uniform_components": int(limits.group(4)),
        },
        "tier": tier.group(1),
        "reason": tier.group(2),
    }
    if virtual:
        data["virtual_gpu"] = virtual.group(1)
        data["virtual_vram_mb"] = int(virtual.group(2))
    if include_identifiers:
        data["vendor"] = vendor.group(1)
        data["renderer"] = vendor.group(2)
        data["version"] = vendor.group(3)
        data["glsl"] = vendor.group(4)
    return data


def audio_info(log):
    if "AUDIO: Device initialized successfully" in log:
        return {"available": True}
    if "AUDIO: Loading skipped" in log or "AUDIO: Device closed" in log:
        return {"available": False}
    if "AUDIO:" in log and ("failed" in log.lower() or "error" in log.lower()):
        return {"available": False}
    return {"available": None}


def clean_env(settings_path):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GX_")}
    if platform.system() == "Linux":
        env.setdefault("DISPLAY", os.environ.get("DISPLAY", ":1"))
    env.update({
        "GX_NO_SETTINGS_SAVE": "1",
        "GX_SETTINGS_PATH": str(settings_path),
        "GX_AUDIT_WINDOW": "hidden",
        "GX_AUDIO_MUTE": "1",
        "GX_SYNTH_MUTE": "1",
        "GX_OPX_MUTE": "1",
        "GX_PAD_MUTE": "1",
    })
    return env


def run_engine(args, settings_path, env_extra, timeout):
    env = clean_env(settings_path)
    env.update(env_extra or {})
    started = time.monotonic()
    try:
        result = subprocess.run(
            [str(BIN), *args], cwd=ROOT, env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout)
        output = strip_ansi(result.stdout or "")
        return {
            "exit_code": result.returncode,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "log": output[:MAX_LOG_BYTES],
            "complete_log": output,
        }
    except subprocess.TimeoutExpired:
        return {
            "exit_code": None,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "log": "",
            "complete_log": "",
            "error": "timeout",
        }
    except OSError as error:
        return {
            "exit_code": None,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "log": "",
            "complete_log": "",
            "error": type(error).__name__,
        }


def run_recipe(name, args, settings_path, env_extra, timeout):
    run = run_engine(args, settings_path, env_extra, timeout)
    run["name"] = name
    run["args"] = list(args)
    return run


def finding(kind, severity, confidence, summary):
    return {
        "kind": kind,
        "severity": severity,
        "confidence": confidence,
        "summary": summary,
    }


# [ai: idea=GX-I279] validate the complete captured --test-only output through
#   the shared real-suite witness before truncation; keep only a sanitized
#   failure reason in the anonymous report.
def test_result(run):
    output = run.get("complete_log", run.get("log", ""))
    match = TEST_RE.search(output)
    errors = int(match.group(1)) if match else None
    exit_code = run["exit_code"]
    validation_error = unit_result.validate(
        exit_code, output, require_suite=True, label="diagnostic unit tests")
    reason = None
    if exit_code is None:
        status = "error"
        reason = ("timeout" if run.get("error") == "timeout"
                  else "execution_error")
    elif exit_code != 0:
        status = "fail"
        reason = "exit_nonzero"
    elif validation_error:
        status = "fail"
        if "Release test stub" in validation_error:
            reason = "release_stub"
        elif "did not run the unit suite" in validation_error:
            reason = "missing_suite"
        elif "did not report zero errors" in validation_error:
            reason = "missing_zero_errors"
        else:
            reason = "validation_error"
    elif errors != 0:
        status = "fail"
        reason = "nonzero_errors"
    else:
        status = "pass"
    result = {
        "status": status,
        "exit_code": exit_code,
        "errors": errors,
        "duration_ms": run["duration_ms"],
    }
    if reason:
        result["reason"] = reason
    return result


def smoke_result(run):
    return {
        "status": "pass" if run["exit_code"] == 0 else "fail",
        "exit_code": run["exit_code"],
        "duration_ms": run["duration_ms"],
    }


def build_findings(hardware, audio, tests, smoke):
    findings = []
    if hardware.get("virtual_gpu"):
        findings.append(finding(
            "simulated_gpu", "medium", "high",
            "caps/VRAM were simulated by the diagnostic virtual-GPU hooks; "
            "results are not real hardware evidence"))
    if hardware.get("renderer_class") == "software":
        findings.append(finding(
            "software_renderer", "medium", "high",
            "the OpenGL renderer identifies a software rasterizer; timings "
            "are not hardware-GPU evidence"))
    if hardware.get("tier") == "below-minimum":
        findings.append(finding(
            "hardware_below_minimum", "high", "high",
            "detected OpenGL caps are below gX's minimum shader/FBO tier"))
    if hardware.get("status") != "pass":
        findings.append(finding(
            "hardware_report_unavailable", "medium", "high",
            "the hardware capability report did not produce a complete block"))
    if tests["status"] != "pass":
        findings.append(finding(
            "unit_tests_failed", "high", "high",
            "the offline unit suite did not finish with zero errors"))
    if smoke["status"] != "pass":
        findings.append(finding(
            "title_smoke_failed", "high", "high",
            "the fixed title smoke run did not exit cleanly"))
    if audio.get("available") is False:
        findings.append(finding(
            "audio_device_unavailable", "low", "high",
            "the audio device did not initialize; rendering is unaffected"))
    return findings


def privacy_block(include_identifiers):
    return {
        "mode": "identifiers" if include_identifiers else "anonymous",
        "include_identifiers": include_identifiers,
        "omitted": [] if include_identifiers else list(PRIVACY_OMITTED),
        "note": ("raw hardware identifiers were explicitly included"
                 if include_identifiers else
                 "no direct identifiers collected by default"),
    }


def hypothesis(rule, confidence, conclusion, because, next_steps):
    return {
        "rule": rule,
        "confidence": confidence,
        "conclusion": conclusion,
        "because": list(because),
        "next": list(next_steps),
    }


def quick_hypotheses(document):
    hypotheses = []
    gpu = document.get("gpu", {})
    engine = document.get("engine", {})
    runs = document.get("runs", {})
    if gpu.get("status") != "pass":
        because = ["gpu.status is not pass"]
        next_steps = ["run --hw-report on the same machine",
                      "check driver/context creation and the log for GL errors"]
        failure = gpu.get("startup_failure")
        if failure:
            because.append(f"gpu.startup_failure={failure}")
            if failure == "no_display":
                next_steps = [
                    "start the app from a graphical session with DISPLAY or "
                    "Wayland available",
                    "for CPU-only checks use a development build with --test-only"]
            elif failure in ("context_failed", "glfw_init_failed"):
                next_steps = [
                    "check the active graphics adapter/driver and desktop "
                    "OpenGL support",
                    "retry --hw-report after a desktop OpenGL context can be created",
                    "for CPU-only checks use a development build with --test-only"]
            elif failure == "forced_failure":
                next_steps = [
                    "unset GX_FORCE_BACKEND_FAIL and retry",
                    "forced backend failure is a test hook, not a hardware diagnosis"]
        hypotheses.append(hypothesis(
            "H_GPU_REPORT_UNAVAILABLE", "high",
            "the hardware capability report is incomplete",
            because, next_steps))
    if gpu.get("renderer_class") == "software":
        hypotheses.append(hypothesis(
            "H_SOFTWARE_RENDERER", "high",
            "the session uses a software OpenGL renderer",
            ["gpu.renderer_class=software"],
            ["do not use this report as a GPU performance baseline",
             "check the active graphics adapter/driver and session GL path"]))
    if gpu.get("virtual_gpu"):
        hypotheses.append(hypothesis(
            "H_VIRTUAL_GPU", "high",
            "the report uses simulated virtual-GPU caps or VRAM budget",
            [f"gpu.virtual_gpu={gpu['virtual_gpu']}",
             f"gpu.virtual_vram_mb={gpu.get('virtual_vram_mb')}"],
            ["do not use this report as real hardware compatibility or "
             "performance evidence",
             "rerun without the virtual-GPU hooks for real caps"]))
    if gpu.get("tier") == "below-minimum":
        hypotheses.append(hypothesis(
            "H_HARDWARE_BELOW_MINIMUM", "high",
            "the machine is below gX's minimum shader/FBO tier",
            ["gpu.tier=below-minimum"],
            ["run --hw-report", "use GLSL 3.30/FBO-capable hardware or driver",
             "try the same build on a supported machine before filing a bug"]))
    if runs.get("unit_tests", {}).get("status") not in (None, "pass"):
        hypotheses.append(hypothesis(
            "H_UNIT_TEST_FAILURE", "high",
            "the offline unit suite failed",
            ["runs.unit_tests.status is not pass"],
            ["run --test-only and capture the first error",
             "compare with a clean revision/worktree"]))
    if runs.get("title_smoke", {}).get("status") not in (None, "pass"):
        hypotheses.append(hypothesis(
            "H_STARTUP_SMOKE_FAILURE", "high",
            "the fixed title smoke did not exit cleanly",
            ["runs.title_smoke.status is not pass"],
            ["rerun with GX_LOG_FILE and inspect the first ERROR",
             "check backend/audio/asset readiness before blaming rendering"]))
    if document.get("audio", {}).get("available") is False:
        hypotheses.append(hypothesis(
            "H_AUDIO_UNAVAILABLE", "high",
            "the audio device did not initialize",
            ["audio.available=false"],
            ["check the output device and driver",
             "rendering and input tests remain valid without audio"]))
    if engine.get("dirty"):
        hypotheses.append(hypothesis(
            "H_DIRTY_WORKTREE", "high",
            "the report comes from a dirty worktree",
            ["engine.dirty=true"],
            ["build a clean revision before code-regression comparisons",
             "keep this report as environment evidence only"]))
    return hypotheses


def render_hypotheses(document):
    hypotheses = quick_hypotheses(document)
    matrix = document.get("feature_matrix", {})
    if matrix.get("status") != "pass":
        hypotheses.append(hypothesis(
            "H_GPU_PROFILE_UNAVAILABLE", "high",
            "GPU timestamp stage profiling was unavailable",
            ["feature_matrix.status is not pass"],
            ["check GL timestamp-query support",
             "use the CPU/unit lanes and a different host for feature-cost A/B"]))
    else:
        for item in matrix.get("features", []):
            if item.get("status") != "measured":
                continue
            if item.get("confidence") not in ("high", "medium"):
                continue
            if item.get("delta_p50_ms", 0.0) <= 0.0:
                continue
            hypotheses.append(hypothesis(
                "H_FEATURE_COST", item["confidence"],
                f"{item['name']} has a measurable positive cost in this run",
                [f"delta_p50_ms={item['delta_p50_ms']}",
                 f"noise_ms={item['noise_ms']}",
                 f"top_stage={item['top_stage']}"],
                ["compare the same report recipe on another machine",
                 "inspect the top stage and its capability path",
                 "do not treat a single host as a performance certification"]))
    return hypotheses


def compare_hypotheses(document):
    hypotheses = []
    summary = document.get("comparability", {})
    differences = document.get("differences", [])
    if summary.get("status") == "not_comparable":
        hypotheses.append(hypothesis(
            "H_NOT_COMPARABLE", "high",
            "the reports do not share a code/run identity",
            summary.get("reasons", []),
            ["regenerate both reports from the same revision and recipe",
             "keep environment-only comparisons labeled as such"]))
    if summary.get("caveats"):
        hypotheses.append(hypothesis(
            "H_DIRTY_WORKTREE", "high",
            "both reports come from dirty worktrees",
            summary.get("caveats", []),
            ["verify the same source state before attributing a regression",
             "use a clean build for the final before/after"]))
    regressions = [item for item in differences
                   if item.get("classification") == "regression"]
    environment = [item for item in differences
                   if item.get("classification") == "environment"]
    if regressions and environment:
        hypotheses.append(hypothesis(
            "H_ENVIRONMENT_CAUSE", "medium",
            "a run regression coincides with an environment/capability "
            "difference",
            [f"regression: {item['field']}" for item in regressions[:3]]
            + [f"environment: {item['field']}" for item in environment[:3]],
            ["compare the exact cap/flag and driver class",
             "test the failing run with the missing capability disabled",
             "do not call the environment a proven root cause"]))
    elif regressions:
        hypotheses.append(hypothesis(
            "H_UNEXPLAINED_REGRESSION", "medium",
            "a run regressed without an observed environment difference",
            [f"regression: {item['field']}" for item in regressions[:4]],
            ["capture the failing log and rerun the same recipe",
             "compare the exact revision and dirty state",
             "inspect the focused gate for the failing surface"]))
    unexplained = [item for item in differences
                   if item.get("classification") == "unexplained"]
    if unexplained and not regressions:
        hypotheses.append(hypothesis(
            "H_UNEXPLAINED_DIFFERENCE", "low",
            "a non-run fact differs with the same revision/recipe",
            [f"difference: {item['field']}" for item in unexplained[:4]],
            ["inspect the affected report section",
             "rerun to distinguish a one-off from a stable difference"]))
    return hypotheses


def make_document(engine, hardware, audio, tests, smoke, include_identifiers):
    now = datetime.datetime.now(datetime.timezone.utc)
    report_id = secrets.token_hex(4)
    document = {
        "schema": SCHEMA,
        "generator": GENERATOR,
        "report_id": report_id,
        "created_utc": now.isoformat(timespec="seconds"),
        "mode": "quick",
        "privacy": privacy_block(include_identifiers),
        "engine": engine,
        "machine": {
            "os": os_info(),
            "cpu": cpu_info(include_identifiers),
            "memory": memory_info(include_identifiers),
        },
        "display": {
            "mode": "hidden audit window",
            "requested": "1024x768",
        },
        "recipe": {
            "mode": "quick",
            "binary": "build/gX_build",
            "resolution": "1024x768",
            "hardware_frames": 5,
            "smoke_frames": 30,
            "fixed_dt": "0.0166666667",
            "settings": "defaults (isolated path)",
            "tests": "--test-only",
            "network": "none",
        },
        "audio": audio,
        "gpu": hardware,
        "runs": {
            "unit_tests": tests,
            "title_smoke": smoke,
        },
        "findings": build_findings(hardware, audio, tests, smoke),
        "limits": [
            "quick mode is not a benchmark or a support certification",
            "no network access, upload or background collection",
            "full logs and screenshots are not attached",
        ],
    }
    document["privacy"]["report_id_is_random"] = True
    document["hypotheses"] = quick_hypotheses(document)
    return document


def append_hypotheses(lines, document):
    lines += ["", "## Hypotheses", ""]
    hypotheses = document.get("hypotheses", [])
    if not hypotheses:
        lines.append("- No hypothesis rules matched.")
        return
    for item in hypotheses:
        lines.append(f"- **{item['rule']}** [{item['confidence']}] — "
                     f"{item['conclusion']}")
        if item.get("because"):
            lines.append("  - because: " + "; ".join(item["because"]))
        if item.get("next"):
            lines.append("  - next: " + "; ".join(item["next"]))


def markdown_report(document):
    engine = document["engine"]
    hardware = document["gpu"]
    unit_tests = document["runs"]["unit_tests"]
    unit_test_summary = (
        f"({unit_tests['errors']} errors, {unit_tests['duration_ms']} ms"
        + (f", reason: {unit_tests['reason']}"
           if unit_tests.get("reason") else "")
        + ")")
    lines = [
        "# gX diagnostic report",
        "",
        f"- Report: `{document['report_id']}`",
        f"- Created: {document['created_utc']}",
        f"- Mode: {document['mode']}",
        f"- Privacy: {document['privacy']['mode']}",
        "",
        "## Engine",
        "",
        f"- Version: {engine['version']} ({engine['channel']})",
        f"- Revision: `{engine['revision']}`"
        + (" (dirty)" if engine['dirty'] else ""),
        f"- Build: {engine['build_type']} / {engine['compiler']}",
        "",
        "## Machine",
        "",
        f"- OS: {document['machine']['os']['family']} "
        f"{document['machine']['os']['arch']} "
        f"(kernel {document['machine']['os']['kernel']})",
        f"- CPU class: {document['machine']['cpu']['core_class']} "
        f"({document['machine']['cpu']['logical_cores']} logical cores)",
        f"- Memory class: {document['machine']['memory']['class']}",
    ]
    if hardware.get("status") == "pass":
        lines += [
            f"- GPU vendor class: {hardware['vendor_class']}",
            f"- Renderer class: {hardware.get('renderer_class', 'unknown')}",
            f"- GL: {hardware['gl']} (ES={int(hardware['es'])}, "
            f"shader {hardware['shader_model']})",
            f"- Tier: {hardware['tier']}",
            f"- Tier reason: {hardware['reason']}",
        ]
        if hardware.get("virtual_gpu"):
            lines.append(
                f"- Virtual GPU: {hardware['virtual_gpu']} "
                f"(simulated; vram {hardware.get('virtual_vram_mb', 0)} MB)")
    else:
        lines.append("- GPU report: unavailable")
        if hardware.get("startup_failure"):
            lines.append(
                f"- Startup failure class: {hardware['startup_failure']}")
    lines += [
        f"- Audio device: {document['audio'].get('available')}",
        "",
        "## Runs",
        "",
        f"- Unit tests: {unit_tests['status']} {unit_test_summary}",
        f"- Title smoke: {document['runs']['title_smoke']['status']} "
        f"({document['runs']['title_smoke']['duration_ms']} ms)",
        "",
        "## Findings",
        "",
    ]
    if document["findings"]:
        for item in document["findings"]:
            lines.append(f"- **{item['kind']}** [{item['severity']}, "
                         f"{item['confidence']}] — {item['summary']}")
    else:
        lines.append("- No quick-mode findings.")
    append_hypotheses(lines, document)
    lines += [
        "",
        "## Limits",
        "",
    ]
    for item in document["limits"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def load_report(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise RuntimeError(f"{path}: not a {SCHEMA} report")
    return data


def add_difference(differences, field, baseline, suspect, classification):
    if baseline == suspect:
        return
    differences.append({
        "field": field,
        "baseline": baseline,
        "suspect": suspect,
        "classification": classification,
    })


def compare_reports(baseline, suspect):
    reasons = []
    caveats = []
    if baseline.get("mode") != suspect.get("mode"):
        reasons.append("mode differs")
    baseline_engine = baseline.get("engine", {})
    suspect_engine = suspect.get("engine", {})
    if baseline_engine.get("revision") != suspect_engine.get("revision"):
        reasons.append("revision differs")
    baseline_dirty = bool(baseline_engine.get("dirty"))
    suspect_dirty = bool(suspect_engine.get("dirty"))
    if baseline_dirty != suspect_dirty:
        reasons.append("dirty state differs")
    elif baseline_dirty and suspect_dirty:
        caveats.append("both worktrees are dirty; code identity is not proven")
    baseline_recipe = baseline.get("recipe")
    suspect_recipe = suspect.get("recipe")
    if baseline_recipe != suspect_recipe:
        reasons.append("run recipe differs")
    comparable = not reasons

    differences = []
    add_difference(differences, "mode", baseline.get("mode"),
                   suspect.get("mode"),
                   "same" if comparable else "not_comparable")
    for key in ("version", "channel", "revision", "dirty", "build_type",
                "compiler"):
        classification = ("not_comparable" if key in ("revision", "dirty")
                          else "configuration")
        add_difference(differences, f"engine.{key}",
                       baseline_engine.get(key), suspect_engine.get(key),
                       classification)
    add_difference(differences, "recipe", baseline_recipe, suspect_recipe,
                   "not_comparable" if not comparable else "same")

    baseline_machine = baseline.get("machine", {})
    suspect_machine = suspect.get("machine", {})
    for section in ("os", "cpu", "memory"):
        baseline_value = baseline_machine.get(section, {})
        suspect_value = suspect_machine.get(section, {})
        for key in sorted(set(baseline_value) | set(suspect_value)):
            add_difference(differences, f"machine.{section}.{key}",
                           baseline_value.get(key), suspect_value.get(key),
                           "environment")
    baseline_display = baseline.get("display", {})
    suspect_display = suspect.get("display", {})
    for key in sorted(set(baseline_display) | set(suspect_display)):
        add_difference(differences, f"display.{key}",
                       baseline_display.get(key), suspect_display.get(key),
                       "configuration")

    baseline_gpu = baseline.get("gpu", {})
    suspect_gpu = suspect.get("gpu", {})
    for key in ("status", "tier", "vendor_class", "gl", "es", "shader_model"):
        add_difference(differences, f"gpu.{key}", baseline_gpu.get(key),
                       suspect_gpu.get(key), "environment")
    for group in ("flags", "limits"):
        baseline_values = baseline_gpu.get(group, {})
        suspect_values = suspect_gpu.get(group, {})
        for key in sorted(set(baseline_values) | set(suspect_values)):
            add_difference(differences, f"gpu.{group}.{key}",
                           baseline_values.get(key), suspect_values.get(key),
                           "environment")
    add_difference(differences, "audio.available",
                   baseline.get("audio", {}).get("available"),
                   suspect.get("audio", {}).get("available"), "environment")

    baseline_runs = baseline.get("runs", {})
    suspect_runs = suspect.get("runs", {})
    for run_name in sorted(set(baseline_runs) | set(suspect_runs)):
        baseline_status = baseline_runs.get(run_name, {}).get("status")
        suspect_status = suspect_runs.get(run_name, {}).get("status")
        if baseline_status == suspect_status:
            continue
        if not comparable:
            classification = "not_comparable"
        elif baseline_status == "pass" and suspect_status != "pass":
            classification = "regression"
        elif baseline_status != "pass" and suspect_status == "pass":
            classification = "improvement"
        else:
            classification = "unexplained"
        add_difference(differences, f"runs.{run_name}.status",
                       baseline_status, suspect_status, classification)

    baseline_findings = {(item.get("kind"), item.get("summary"))
                         for item in baseline.get("findings", [])}
    suspect_findings = {(item.get("kind"), item.get("summary"))
                        for item in suspect.get("findings", [])}
    for kind, summary in sorted(suspect_findings - baseline_findings):
        add_difference(differences, f"finding.{kind}", None, summary,
                       "unexplained" if comparable else "not_comparable")
    for kind, summary in sorted(baseline_findings - suspect_findings):
        add_difference(differences, f"finding.{kind}", summary, None,
                       "improvement" if comparable else "not_comparable")

    returned = []
    if reasons:
        returned.append(finding(
            "not_comparable", "high", "high",
            "reports differ in " + ", ".join(reasons)))
    if caveats:
        returned.append(finding(
            "dirty_worktree", "low", "high",
            "both reports come from dirty worktrees; code identity is "
            "not proven"))
    has_regression = any(item["classification"] == "regression"
                         for item in differences)
    for item in differences:
        if item["classification"] == "regression":
            returned.append(finding(
                "run_regression", "high", "high",
                f"{item['field']} changed from pass to "
                f"{item['suspect']}"))
        elif item["classification"] == "environment" and (
                item["field"].startswith("gpu.")
                or item["field"].startswith("machine.")):
            if has_regression:
                returned.append(finding(
                    "possible_environment_cause", "low", "medium",
                    f"{item['field']} differs; inspect caps/OS/CPU context"))
            elif not comparable:
                returned.append(finding(
                    "environment_difference", "low", "medium",
                    f"{item['field']} differs; reports are not comparable"))
        elif item["classification"] == "unexplained":
            returned.append(finding(
                "unexplained_difference", "medium", "low",
                f"{item['field']} differs with the same revision/recipe"))

    status = ("not_comparable" if reasons else
              ("comparable_with_caveat" if caveats else "comparable"))
    summary = {
        "status": status,
        "reasons": reasons,
        "caveats": caveats,
        "differences": len(differences),
        "regressions": sum(1 for item in differences
                           if item["classification"] == "regression"),
        "improvements": sum(1 for item in differences
                            if item["classification"] == "improvement"),
        "environment": sum(1 for item in differences
                           if item["classification"] == "environment"),
        "unexplained": sum(1 for item in differences
                           if item["classification"] == "unexplained"),
    }
    now = datetime.datetime.now(datetime.timezone.utc)
    document = {
        "schema": COMPARE_SCHEMA,
        "report_id": secrets.token_hex(4),
        "created_utc": now.isoformat(timespec="seconds"),
        "baseline": {
            "report_id": baseline.get("report_id"),
            "created_utc": baseline.get("created_utc"),
            "revision": baseline_engine.get("revision"),
            "dirty": baseline_engine.get("dirty"),
            "mode": baseline.get("mode"),
        },
        "suspect": {
            "report_id": suspect.get("report_id"),
            "created_utc": suspect.get("created_utc"),
            "revision": suspect_engine.get("revision"),
            "dirty": suspect_engine.get("dirty"),
            "mode": suspect.get("mode"),
        },
        "comparability": summary,
        "differences": differences,
        "findings": returned,
        "limits": [
            "quick mode does not measure frame time; durations are not "
            "performance evidence",
            "correlation is not a root-cause proof",
            "no network access or upload",
        ],
    }
    document["hypotheses"] = compare_hypotheses(document)
    return document


def markdown_compare(document):
    baseline = document["baseline"]
    suspect = document["suspect"]
    summary = document["comparability"]
    lines = [
        "# gX diagnostic comparison",
        "",
        f"- Report: `{document['report_id']}`",
        f"- Created: {document['created_utc']}",
        f"- Status: **{summary['status']}**",
        "",
        "## Reports",
        "",
        f"- Baseline: `{baseline['report_id']}` "
        f"(revision `{baseline['revision']}`, mode {baseline['mode']})",
        f"- Suspect: `{suspect['report_id']}` "
        f"(revision `{suspect['revision']}`, mode {suspect['mode']})",
    ]
    if summary["reasons"]:
        lines += ["", "Not comparable because:", ""]
        for reason in summary["reasons"]:
            lines.append(f"- {reason}")
    if summary.get("caveats"):
        lines += ["", "Caveats:", ""]
        for caveat in summary["caveats"]:
            lines.append(f"- {caveat}")
    lines += [
        "",
        "## Differences",
        "",
        "| Field | Baseline | Suspect | Class |",
        "| --- | --- | --- | --- |",
    ]
    for item in document["differences"]:
        lines.append(
            f"| `{item['field']}` | {item['baseline']} | "
            f"{item['suspect']} | {item['classification']} |")
    lines += ["", "## Findings", ""]
    if document["findings"]:
        for item in document["findings"]:
            lines.append(f"- **{item['kind']}** [{item['severity']}, "
                         f"{item['confidence']}] — {item['summary']}")
    else:
        lines.append("- No differences or findings.")
    append_hypotheses(lines, document)
    lines += ["", "## Limits", ""]
    for item in document["limits"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def compare_main(arguments):
    parser = argparse.ArgumentParser(
        description="Compare two local gX diagnostic reports.")
    parser.add_argument("baseline")
    parser.add_argument("suspect")
    parser.add_argument("--json", type=Path, help="write comparison JSON")
    parser.add_argument("--markdown", type=Path,
                        help="write comparison Markdown")
    parser.add_argument("--out", type=Path,
                        help="write both to this directory")
    arguments = parser.parse_args(arguments)
    try:
        baseline = load_report(arguments.baseline)
        suspect = load_report(arguments.suspect)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"GX_DIAGNOSE: FAIL — {error}", file=sys.stderr)
        return 1
    document = compare_reports(baseline, suspect)
    json_path = arguments.json
    markdown_path = arguments.markdown
    if arguments.out:
        arguments.out.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y%m%d-%H%M%S")
        stem = f"gx-compare-{stamp}-{document['report_id']}"
        json_path = arguments.out / f"{stem}.json"
        markdown_path = arguments.out / f"{stem}.md"
    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(document, indent=2) + "\n",
                             encoding="utf-8")
    if markdown_path:
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(markdown_compare(document), encoding="utf-8")
    summary = document["comparability"]
    print(f"GX_DIAGNOSE: compare {summary['status']} — "
          f"{summary['differences']} differences, "
          f"{summary['regressions']} regressions, "
          f"{summary['environment']} environment")
    if summary["reasons"]:
        print("  reasons: " + "; ".join(summary["reasons"]))
    if summary.get("caveats"):
        print("  caveats: " + "; ".join(summary["caveats"]))
    if json_path:
        print(f"  JSON: {json_path}")
    if markdown_path:
        print(f"  Markdown: {markdown_path}")
    return 0


def write_report(document, out_dir, markdown=True):
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y%m%d-%H%M%S")
    stem = f"gx-report-{stamp}-{document['report_id']}"
    json_path = out_dir / f"{stem}.json"
    json_path.write_text(json.dumps(document, indent=2) + "\n",
                         encoding="utf-8")
    md_path = None
    if markdown:
        md_path = out_dir / f"{stem}.md"
        text = (markdown_render(document)
                if document.get("mode") == "render"
                else markdown_report(document))
        md_path.write_text(text, encoding="utf-8")
    return json_path, md_path


def quick_report(out_dir, include_identifiers, markdown=True):
    if not BIN.is_file():
        raise RuntimeError("missing build/gX_build; run ./build.sh first")
    engine = engine_identity()
    with tempfile.TemporaryDirectory(prefix="gx_diagnose_") as temporary:
        settings = Path(temporary) / "settings.json"
        hardware_run = run_recipe(
            "hardware_report",
            ["--hw-report", "--title", "--screenWidth", "1024",
             "--screenHeight", "768"],
            settings,
            {"GX_HW_REPORT": "1", "GX_FRAMES": "5",
             "GX_SKIP_TESTS": "1", "GX_FIXED_DT": "0.0166666667"},
            120)
        smoke_run = run_recipe(
            "title_smoke",
            ["--title", "--screenWidth", "1024", "--screenHeight", "768"],
            settings,
            {"GX_FRAMES": "30", "GX_SKIP_TESTS": "1",
             "GX_FIXED_DT": "0.0166666667"},
            120)
        tests_run = run_recipe(
            "unit_tests",
            ["--test-only"],
            settings,
            {"GX_FRAMES": "1"},
            300)
    hardware = parse_hardware_report(hardware_run["log"],
                                     include_identifiers)
    if hardware.get("status") == "pass":
        hardware["duration_ms"] = hardware_run["duration_ms"]
        hardware["exit_code"] = hardware_run["exit_code"]
    audio = audio_info(hardware_run["log"])
    tests = test_result(tests_run)
    smoke = smoke_result(smoke_run)
    document = make_document(engine, hardware, audio, tests, smoke,
                             include_identifiers)
    document["runs"]["hardware_report"] = {
        "status": hardware.get("status", "unavailable"),
        "exit_code": hardware_run["exit_code"],
        "duration_ms": hardware_run["duration_ms"],
    }
    return write_report(document, out_dir, markdown)


def median(values):
    ordered = sorted(values)
    if not ordered:
        return None
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def percentile(values, fraction):
    ordered = sorted(values)
    if not ordered:
        return None
    index = int(round((len(ordered) - 1) * fraction))
    index = max(0, min(index, len(ordered) - 1))
    return ordered[index]


def profile_stats(path, warmup_frames):
    if not path.is_file():
        return None
    lines = [line for line in path.read_text(
        encoding="utf-8", errors="replace").splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    header = lines[0].split(",")
    if len(header) < 4 or header[2] != "readback_frame":
        return None
    stages = [name[:-3] if name.endswith("_ms") else name
              for name in header[3:]]
    rows = []
    for line in lines[1:]:
        fields = line.split(",")
        if len(fields) != len(header):
            continue
        try:
            frame = int(float(fields[0]))
            values = [float(value) for value in fields[3:]]
        except ValueError:
            continue
        if not all(math.isfinite(value) for value in values):
            continue
        if frame < warmup_frames:
            continue
        rows.append(values)
    if len(rows) < 2:
        return None
    stage_stats = {}
    for index, stage in enumerate(stages):
        values = [row[index] for row in rows]
        stage_stats[stage] = {
            "p50_ms": median(values),
            "p95_ms": percentile(values, 0.95),
        }
    return {"frames": len(rows), "stages": stage_stats}


def feature_result(name, hook, baseline_stats, feature_stats, repeats):
    baseline_stats = [item for item in baseline_stats if item]
    feature_stats = [item for item in feature_stats if item]
    if not baseline_stats or not feature_stats:
        return {
            "name": name,
            "hook": hook,
            "status": "unavailable",
            "confidence": "none",
        }
    baseline_totals = [item["stages"].get("total", {}).get("p50_ms")
                       for item in baseline_stats]
    feature_totals = [item["stages"].get("total", {}).get("p50_ms")
                      for item in feature_stats]
    baseline_totals = [value for value in baseline_totals if value is not None]
    feature_totals = [value for value in feature_totals if value is not None]
    if not baseline_totals or not feature_totals:
        return {
            "name": name,
            "hook": hook,
            "status": "unavailable",
            "confidence": "none",
        }
    baseline = median(baseline_totals)
    suspect = median(feature_totals)
    baseline_spread = max(baseline_totals) - min(baseline_totals)
    feature_spread = max(feature_totals) - min(feature_totals)
    noise = max(baseline_spread, feature_spread)
    delta = suspect - baseline
    stage_deltas = {}
    for stage in baseline_stats[0]["stages"]:
        baseline_values = [item["stages"].get(stage, {}).get("p50_ms")
                           for item in baseline_stats]
        feature_values = [item["stages"].get(stage, {}).get("p50_ms")
                          for item in feature_stats]
        baseline_values = [value for value in baseline_values
                           if value is not None]
        feature_values = [value for value in feature_values
                          if value is not None]
        if baseline_values and feature_values:
            stage_deltas[stage] = (median(feature_values)
                                   - median(baseline_values))
    top_stage = "none"
    stage_delta = 0.0
    for stage, value in stage_deltas.items():
        if stage == "total":
            continue
        if value > stage_delta:
            top_stage = stage
            stage_delta = value
    if repeats < 2:
        confidence = "unverified"
    elif delta <= 0.0:
        confidence = "none"
    elif delta > max(0.1, noise * 2.0):
        confidence = "high"
    elif delta > noise:
        confidence = "medium"
    else:
        confidence = "low"
    return {
        "name": name,
        "hook": hook,
        "status": "measured",
        "baseline_total_p50_ms": round(baseline, 3),
        "feature_total_p50_ms": round(suspect, 3),
        "delta_p50_ms": round(delta, 3),
        "delta_pct": round(delta / baseline * 100.0, 1)
        if baseline > 0.0 else None,
        "noise_ms": round(noise, 3),
        "top_stage": top_stage,
        "top_stage_delta_ms": round(stage_delta, 3),
        "confidence": confidence,
    }


def make_render_document(engine, hardware, audio, matrix,
                         include_identifiers, frames, repeats):
    now = datetime.datetime.now(datetime.timezone.utc)
    findings = []
    if hardware.get("virtual_gpu"):
        findings.append(finding(
            "simulated_gpu", "medium", "high",
            "caps/VRAM were simulated by the diagnostic virtual-GPU hooks; "
            "results are not real hardware evidence"))
    if hardware.get("renderer_class") == "software":
        findings.append(finding(
            "software_renderer", "medium", "high",
            "the OpenGL renderer identifies a software rasterizer; timings "
            "are not hardware-GPU evidence"))
    if hardware.get("tier") == "below-minimum":
        findings.append(finding(
            "hardware_below_minimum", "high", "high",
            "detected OpenGL caps are below gX's minimum shader/FBO tier"))
    if matrix["status"] != "pass":
        findings.append(finding(
            "feature_matrix_unavailable", "medium", "high",
            "GPU timestamp profiling did not produce usable stage rows"))
    measured = [item for item in matrix["features"]
                if item["status"] == "measured"
                and item["confidence"] in ("high", "medium")
                and item["delta_p50_ms"] > 0.0]
    for item in sorted(measured, key=lambda row: -row["delta_p50_ms"])[:3]:
        findings.append(finding(
            "feature_hotspot", "info", item["confidence"],
            f"{item['name']} added {item['delta_p50_ms']:.2f} ms "
            f"({item['delta_pct']}%) in this run; top stage "
            f"{item['top_stage']}"))
    document = {
        "schema": SCHEMA,
        "generator": GENERATOR,
        "report_id": secrets.token_hex(4),
        "created_utc": now.isoformat(timespec="seconds"),
        "mode": "render",
        "privacy": privacy_block(include_identifiers),
        "engine": engine,
        "machine": {
            "os": os_info(),
            "cpu": cpu_info(include_identifiers),
            "memory": memory_info(include_identifiers),
        },
        "display": {
            "mode": "hidden audit window",
            "requested": "1024x768",
        },
        "audio": audio,
        "gpu": hardware,
        "recipe": {
            "mode": "render",
            "scene": "showcase",
            "resolution": "1024x768",
            "frames": frames,
            "repeats": repeats,
            "warmup_frames": max(5, frames // 5),
            "fixed_dt": "0.0166666667",
            "settings": "defaults (isolated path)",
            "network": "none",
        },
        "runs": {
            "hardware_report": {
                "status": hardware.get("status", "unavailable"),
            },
            "feature_matrix": {"status": matrix["status"]},
        },
        "feature_matrix": matrix,
        "findings": findings,
        "limits": [
            "observed feature cost is not a benchmark certification",
            "GPU stage timers and driver behavior are host-specific",
            "single-run results are marked unverified",
            "no network access or upload",
        ],
    }
    document["hypotheses"] = render_hypotheses(document)
    return document


def markdown_render(document):
    matrix = document["feature_matrix"]
    engine = document["engine"]
    lines = [
        "# gX render diagnostic",
        "",
        f"- Report: `{document['report_id']}`",
        f"- Created: {document['created_utc']}",
        f"- Mode: render",
        f"- Privacy: {document['privacy']['mode']}",
        "",
        "## Engine",
        "",
        f"- Version: {engine['version']} ({engine['channel']})",
        f"- Revision: `{engine['revision']}`"
        + (" (dirty)" if engine['dirty'] else ""),
        f"- Build: {engine['build_type']} / {engine['compiler']}",
        "",
        "## Recipe",
        "",
        f"- Scene: {document['recipe']['scene']}",
        f"- Resolution: {document['recipe']['resolution']}",
        f"- Frames: {document['recipe']['frames']} × "
        f"{document['recipe']['repeats']} repeat(s)",
        f"- Warm-up: {document['recipe']['warmup_frames']} frames",
        "",
        "## Feature cost",
        "",
    ]
    if matrix["status"] == "pass":
        lines.append(f"- Baseline total p50: "
                     f"{matrix['baseline']['total_p50_ms']:.2f} ms")
        lines += [
            "",
            "| Feature | Δ p50 | Δ % | Top stage | Noise | Confidence |",
            "| --- | ---: | ---: | --- | ---: | --- |",
        ]
        for item in matrix["features"]:
            if item["status"] != "measured":
                lines.append(f"| {item['name']} | — | — | — | — | "
                             f"{item['confidence']} |")
                continue
            lines.append(
                f"| {item['name']} | {item['delta_p50_ms']:+.2f} ms | "
                f"{item['delta_pct']:+.1f}% | {item['top_stage']} | "
                f"{item['noise_ms']:.2f} ms | {item['confidence']} |")
        if matrix.get("notes"):
            lines += ["", "Notes:", ""]
            for name, note in matrix["notes"].items():
                if note:
                    lines.append(f"- `{name}`: {note}")
    else:
        lines.append("- GPU timestamp profiling unavailable.")
    lines += ["", "## Findings", ""]
    if document["findings"]:
        for item in document["findings"]:
            lines.append(f"- **{item['kind']}** [{item['severity']}, "
                         f"{item['confidence']}] — {item['summary']}")
    else:
        lines.append("- No render-mode findings.")
    append_hypotheses(lines, document)
    lines += ["", "## Limits", ""]
    for item in document["limits"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def render_report(out_dir, include_identifiers, frames=90, repeats=2,
                  features=None, markdown=True):
    if not BIN.is_file():
        raise RuntimeError("missing build/gX_build; run ./build.sh first")
    if frames < 20 or frames > 300:
        raise RuntimeError("frames must be in 20..300")
    if repeats < 1 or repeats > 3:
        raise RuntimeError("repeats must be in 1..3")
    requested = features or [name for name, _ in FEATURE_HOOKS]
    hooks = dict(FEATURE_HOOKS)
    unknown = [name for name in requested if name not in hooks]
    if unknown:
        raise RuntimeError("unknown feature(s): " + ", ".join(unknown))
    engine = engine_identity()
    warmup = max(5, frames // 5)
    base_env = {
        "GX_SKIP_TESTS": "1",
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": str(frames),
        "GX_NO_AE": "1",
        "GX_T_HUD": "0",
        "GX_T_BLOOMAE": "0",
        "GX_T_LIGHT_MARKERS": "0",
    }
    for _, hook in FEATURE_HOOKS:
        base_env[hook] = "0"
    with tempfile.TemporaryDirectory(prefix="gx_render_") as temporary:
        temp = Path(temporary)
        settings = temp / "settings.json"
        hardware_run = run_recipe(
            "hardware_report",
            ["--hw-report", "--title", "--screenWidth", "1024",
             "--screenHeight", "768"],
            settings,
            {"GX_HW_REPORT": "1", "GX_FRAMES": "5",
             "GX_SKIP_TESTS": "1", "GX_FIXED_DT": "0.0166666667"},
            120)
        hardware = parse_hardware_report(hardware_run["log"],
                                         include_identifiers)
        baseline_stats = []
        for repeat in range(repeats):
            csv_path = temp / f"baseline-{repeat}.csv"
            run = run_recipe(
                "feature_baseline",
                ["--showcase", "--screenWidth", "1024",
                 "--screenHeight", "768", "--targetFPS", "240",
                 f"--gfx-profile={csv_path}"],
                settings, base_env, 180)
            baseline_stats.append(profile_stats(csv_path, warmup))
        feature_rows = []
        for name in requested:
            hook = hooks[name]
            feature_stats = []
            for repeat in range(repeats):
                csv_path = temp / f"{name}-{repeat}.csv"
                env = dict(base_env)
                env[hook] = "1"
                run_recipe(
                    "feature_" + name,
                    ["--showcase", "--screenWidth", "1024",
                     "--screenHeight", "768", "--targetFPS", "240",
                     f"--gfx-profile={csv_path}"],
                    settings, env, 180)
                feature_stats.append(profile_stats(csv_path, warmup))
            feature_rows.append(feature_result(
                name, hook, baseline_stats, feature_stats, repeats))
    usable_baseline = [item for item in baseline_stats if item]
    matrix = {
        "status": "pass" if usable_baseline else "unavailable",
        "scene": "showcase",
        "resolution": "1024x768",
        "frames": frames,
        "repeats": repeats,
        "warmup_frames": warmup,
        "notes": {name: FEATURE_NOTES.get(name, "")
                  for name in requested},
        "features": feature_rows,
    }
    if usable_baseline:
        totals = [item["stages"].get("total", {}).get("p50_ms")
                  for item in usable_baseline]
        totals = [value for value in totals if value is not None]
        p95s = [item["stages"].get("total", {}).get("p95_ms")
                for item in usable_baseline]
        p95s = [value for value in p95s if value is not None]
        if totals:
            matrix["baseline"] = {
                "total_p50_ms": round(median(totals), 3),
                "total_p95_ms": round(median(p95s), 3) if p95s else None,
            }
        else:
            matrix["status"] = "unavailable"
    audio = audio_info(hardware_run["log"])
    document = make_render_document(
        engine, hardware, audio, matrix, include_identifiers, frames, repeats)
    return write_report(document, out_dir, markdown)


def pr_notes_text(compare, title=None):
    summary = compare["comparability"]
    baseline = compare["baseline"]
    suspect = compare["suspect"]
    regressions = [item for item in compare["differences"]
                   if item["classification"] == "regression"]
    if title is None:
        if regressions:
            title = "Fix: regression in " + regressions[0]["field"]
        else:
            title = "Diagnostic: " + summary["status"] + " comparison"
    lines = [
        f"# {title}",
        "",
        "<!-- Draft generated by scripts/gx_diagnose.py pr-notes. "
        "Review, trim private context and submit manually. -->",
        "",
        "## Diagnostic comparison",
        "",
        f"- Status: **{summary['status']}**",
        f"- Baseline report: `{baseline['report_id']}` "
        f"(revision `{baseline['revision']}`, mode {baseline['mode']})",
        f"- Suspect report: `{suspect['report_id']}` "
        f"(revision `{suspect['revision']}`, mode {suspect['mode']})",
        f"- Regressions: {summary['regressions']}",
        f"- Environment differences: {summary['environment']}",
        f"- Unexplained differences: {summary['unexplained']}",
    ]
    if summary.get("reasons"):
        lines += ["", "Not comparable because:", ""]
        for reason in summary["reasons"]:
            lines.append(f"- {reason}")
    if summary.get("caveats"):
        lines += ["", "Caveats:", ""]
        for caveat in summary["caveats"]:
            lines.append(f"- {caveat}")
    lines += [
        "",
        "## Observed difference",
        "",
        "| Field | Baseline | Suspect | Class |",
        "| --- | --- | --- | --- |",
    ]
    for item in compare["differences"]:
        lines.append(
            f"| `{item['field']}` | {item['baseline']} | "
            f"{item['suspect']} | {item['classification']} |")
    lines += ["", "## Hypotheses", ""]
    if compare.get("hypotheses"):
        for item in compare["hypotheses"]:
            lines.append(f"- **{item['rule']}** [{item['confidence']}] — "
                         f"{item['conclusion']}")
            if item.get("because"):
                lines.append("  - because: " + "; ".join(item["because"]))
            if item.get("next"):
                lines.append("  - next: " + "; ".join(item["next"]))
    else:
        lines.append("- No hypothesis rules matched.")
    lines += [
        "",
        "## Reproduction",
        "",
        "```bash",
        "# quick environment/test facts",
        "python3 scripts/gx_diagnose.py --out reports/",
        "# optional GPU feature matrix",
        "python3 scripts/gx_diagnose.py render --out reports/",
        "# compare the same recipe before/after",
        "python3 scripts/gx_diagnose.py compare before.json after.json "
        "--out reports/compare",
        "```",
        "",
        "## Verification",
        "",
        "- [ ] Rebuild from the exact revision/worktree state.",
        "- [ ] Run `./build/gX_build --test-only`.",
        "- [ ] Rerun the focused gate for the changed surface.",
        "- [ ] Run `make check-fast`.",
        "- [ ] Compare the fixed report with the baseline; no regression.",
        "- [ ] Run `make check` before requesting review.",
        "",
        "## Contribution",
        "",
        "- [ ] Read `CONTRIBUTING.md` and keep the diff scoped.",
        "- [ ] Add the `//[ai: ...]` marker when AI-assisted.",
        "- [ ] Add provenance for any new resource.",
        "- [ ] Do not commit private reports or raw identifiers.",
        "",
        "## Notes",
        "",
        "- The comparison is evidence, not a proven root cause.",
        "- Quick/render durations are not performance certifications.",
        "- Human review and maintainer approval remain required.",
        "",
    ]
    return "\n".join(lines)


def pr_notes_main(arguments):
    parser = argparse.ArgumentParser(
        description="Draft local PR notes from two diagnostic reports.")
    parser.add_argument("baseline")
    parser.add_argument("suspect")
    parser.add_argument("--out", type=Path, default=Path("reports/PR_NOTES.md"),
                        help="output Markdown (default: reports/PR_NOTES.md)")
    parser.add_argument("--title", help="PR title")
    arguments = parser.parse_args(arguments)
    try:
        baseline = load_report(arguments.baseline)
        suspect = load_report(arguments.suspect)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"GX_DIAGNOSE: FAIL — {error}", file=sys.stderr)
        return 1
    compare = compare_reports(baseline, suspect)
    text = pr_notes_text(compare, arguments.title)
    arguments.out.parent.mkdir(parents=True, exist_ok=True)
    arguments.out.write_text(text, encoding="utf-8")
    print(f"GX_DIAGNOSE: PR notes written to {arguments.out}")
    return 0


def render_main(arguments):
    parser = argparse.ArgumentParser(
        description="Local GPU feature-cost diagnostic (GX-I120).")
    parser.add_argument("--out", default="reports",
                        help="output directory (default: reports)")
    parser.add_argument("--include-identifiers", action="store_true",
                        help="include raw CPU/GPU/driver identifiers")
    parser.add_argument("--frames", type=int, default=90,
                        help="frames per run (20..300, default 90)")
    parser.add_argument("--repeats", type=int, default=2,
                        help="runs per baseline/feature (1..3, default 2)")
    parser.add_argument("--features", default="",
                        help="comma-separated feature names (default: all)")
    parser.add_argument("--no-markdown", action="store_true",
                        help="write JSON only")
    arguments = parser.parse_args(arguments)
    features = [name.strip() for name in arguments.features.split(",")
                if name.strip()]
    try:
        json_path, md_path = render_report(
            Path(arguments.out), arguments.include_identifiers,
            arguments.frames, arguments.repeats, features,
            not arguments.no_markdown)
    except (OSError, RuntimeError) as error:
        print(f"GX_DIAGNOSE: FAIL — {error}", file=sys.stderr)
        return 1
    print("GX_DIAGNOSE: render report written")
    print(f"  JSON: {json_path}")
    if md_path:
        print(f"  Markdown: {md_path}")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "compare":
        return compare_main(argv[1:])
    if argv and argv[0] == "render":
        return render_main(argv[1:])
    if argv and argv[0] == "pr-notes":
        return pr_notes_main(argv[1:])
    parser = argparse.ArgumentParser(
        description="Local-only gX diagnostic report (GX-I120).")
    parser.add_argument("--out", default="reports",
                        help="output directory (default: reports)")
    parser.add_argument("--include-identifiers", action="store_true",
                        help="include raw CPU/GPU/driver identifiers")
    parser.add_argument("--no-markdown", action="store_true",
                        help="write JSON only")
    arguments = parser.parse_args(argv)
    try:
        json_path, md_path = quick_report(
            Path(arguments.out), arguments.include_identifiers,
            not arguments.no_markdown)
    except (OSError, RuntimeError) as error:
        print(f"GX_DIAGNOSE: FAIL — {error}", file=sys.stderr)
        return 1
    print("GX_DIAGNOSE: quick report written")
    print(f"  JSON: {json_path}")
    if md_path:
        print(f"  Markdown: {md_path}")
    if not arguments.include_identifiers:
        print("  Privacy: anonymous default; raw identifiers omitted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
