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
import os
import platform
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path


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
TEST_RE = re.compile(r"TEST_ONLY: (\d+) errors")
VERSION_RE = re.compile(r"v?(\d+\.\d+\.\d+)(?:_([0-9A-Za-z]+))?\s+\(([^)]+)\)")
CACHE_BUILD_RE = re.compile(r"^CMAKE_BUILD_TYPE:[A-Z]+=(.*)$", re.M)
CACHE_CC_RE = re.compile(r"^CMAKE_C_COMPILER:[A-Z]+=(.*)$", re.M)
CACHE_CXX_RE = re.compile(r"^CMAKE_CXX_COMPILER:[A-Z]+=(.*)$", re.M)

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


def parse_hardware_report(log, include_identifiers):
    vendor = HW_VENDOR_RE.search(log)
    level = HW_LEVEL_RE.search(log)
    flags = HW_FLAGS_RE.search(log)
    limits = HW_LIMITS_RE.search(log)
    tier = HW_TIER_RE.search(log)
    if not (vendor and level and flags and limits and tier):
        return {"status": "unavailable"}
    data = {
        "status": "pass",
        "vendor_class": vendor_class(vendor.group(1)),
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
        output = result.stdout or ""
        return {
            "exit_code": result.returncode,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "log": strip_ansi(output)[:MAX_LOG_BYTES],
        }
    except subprocess.TimeoutExpired:
        return {
            "exit_code": None,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "log": "",
            "error": "timeout",
        }
    except OSError as error:
        return {
            "exit_code": None,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "log": "",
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


def test_result(run):
    match = TEST_RE.search(run["log"])
    errors = int(match.group(1)) if match else None
    if run["exit_code"] == 0 and errors == 0:
        status = "pass"
    elif run["exit_code"] is None:
        status = "error"
    else:
        status = "fail"
    return {
        "status": status,
        "exit_code": run["exit_code"],
        "errors": errors,
        "duration_ms": run["duration_ms"],
    }


def smoke_result(run):
    return {
        "status": "pass" if run["exit_code"] == 0 else "fail",
        "exit_code": run["exit_code"],
        "duration_ms": run["duration_ms"],
    }


def build_findings(hardware, audio, tests, smoke):
    findings = []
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


def make_document(engine, hardware, audio, tests, smoke, include_identifiers):
    now = datetime.datetime.now(datetime.timezone.utc)
    report_id = secrets.token_hex(4)
    document = {
        "schema": SCHEMA,
        "generator": GENERATOR,
        "report_id": report_id,
        "created_utc": now.isoformat(timespec="seconds"),
        "mode": "quick",
        "privacy": {
            "mode": "identifiers" if include_identifiers else "anonymous",
            "include_identifiers": include_identifiers,
            "omitted": [] if include_identifiers else list(PRIVACY_OMITTED),
            "note": ("raw hardware identifiers were explicitly included"
                     if include_identifiers else
                     "no direct identifiers collected by default"),
        },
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
    return document


def markdown_report(document):
    engine = document["engine"]
    hardware = document["gpu"]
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
            f"- GL: {hardware['gl']} (ES={int(hardware['es'])}, "
            f"shader {hardware['shader_model']})",
            f"- Tier: {hardware['tier']}",
            f"- Tier reason: {hardware['reason']}",
        ]
    else:
        lines.append("- GPU report: unavailable")
    lines += [
        f"- Audio device: {document['audio'].get('available')}",
        "",
        "## Runs",
        "",
        f"- Unit tests: {document['runs']['unit_tests']['status']} "
        f"({document['runs']['unit_tests']['errors']} errors, "
        f"{document['runs']['unit_tests']['duration_ms']} ms)",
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
    return {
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
        md_path.write_text(markdown_report(document), encoding="utf-8")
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


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "compare":
        return compare_main(argv[1:])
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
