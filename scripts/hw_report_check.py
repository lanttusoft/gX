#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: hardware report gate — runs the engine with GX_HW_REPORT=1 and
#   GX_DUMP_CAPS=1 and validates the capability block, the RHI context/limit
#   lines, the parallel raylib snapshot and the raylib/RHI compare pairs.
#   Cross-checks repeated fields instead of accepting presence alone, and
#   runs a synthetic positive/negative parser self-test. The classifier is
#   cross-checked against the same tier rules.
# [ai: idea=GX-I301, reason="validate renderer class and honest software flag"]

import json
import os
import re
import sys

import audit_common as audit

VENDOR_RE = re.compile(
    r'HW_REPORT: vendor="([^"]*)" renderer="([^"]*)" version="([^"]*)" '
    r'glsl="([^"]*)"')
LEVEL_RE = re.compile(r"HW_REPORT: gl=(\d+)\.(\d+) es=(\d) shader=(\d+)")
FLAGS_RE = re.compile(r"HW_REPORT: flags (.+)")
FLAG_ITEM_RE = re.compile(r"(\w+)=(-?\d+)(?=\s|$)")
LIMITS_RE = re.compile(
    r"HW_REPORT: limits texture_units=(\d+) texture_size=(\d+) "
    r"color_attachments=(\d+) uniform_components=(\d+)")
TIER_RE = re.compile(r'HW_REPORT: tier=(\S+) reason="([^"]*)"')
RENDERER_CLASS_RE = re.compile(
    r"HW_REPORT: renderer_class=(hardware|software|unknown)")
VIRTUAL_RE = re.compile(
    r"HW_REPORT: virtual_gpu=(\S+) vram_mb=(\d+) simulated=1")
SOFTWARE_RENDERER_NAMES = (
    "llvmpipe", "softpipe", "swrast", "software", "swiftshader",
    "basic render driver", "gdi generic",
)
STARTUP_RE = re.compile(
    r"RHI_CAPS label=startup backend=(?:GL|GLES) version=.+ "
    r"renderer=.+ vendor=.+ glsl=.+$", re.MULTILINE)
HARDWARE_RE = re.compile(r"RHI_CAPS hardware (.+)$", re.MULTILINE)
ANISO_RE = re.compile(
    r"RHI_CAPS limits .*anisotropy=([0-9.]+)$", re.MULTILINE)
CONTEXT_RE = re.compile(
    r"RHI_CAPS context profile=(\S+) flags=0x([0-9a-fA-F]+) "
    r"forward=(\d) debug=(\d)")
FB_RE = re.compile(
    r"RHI_CAPS framebuffer samples=(\d+) sampleBuffers=(\d+) "
    r"double=(\d) stereo=(\d)")
SAMPLES_RE = re.compile(
    r"RHI_CAPS limits .*samples=(\d+) anisotropy=")
LIMITS2_RE = re.compile(
    r"RHI_CAPS limits2 maxSamples=(\d+) vertexAttribs=(\d+) "
    r"arrayLayers=(\d+) texture3D=(\d+) extensions=(\d+) "
    r"compressed=(\d+) programBinary=(-?\d+)")
LIMITS3_RE = re.compile(
    r"RHI_CAPS limits3 uboAlign=(-?\d+) ssboAlign=(-?\d+)")
COMPUTE_RE = re.compile(
    r"RHI_CAPS compute invocations=(-?\d+) "
    r"count=(-?\d+)x(-?\d+)x(-?\d+) size=(-?\d+)x(-?\d+)x(-?\d+) "
    r"shared=(-?\d+)")
RAYLIB_RE = re.compile(
    r"RAYLIB_GL: compiled=(\d+)\.(\d+) es=(\d) gpuReady=(\d) "
    r"fbCache=(\d+)x(\d+) render=(\d+)x(\d+) screen=(\d+)x(\d+) "
    r"dpi=([0-9.]+)x([0-9.]+)")
RAYLIB_STATE_RE = re.compile(
    r"RAYLIB_GL: state activeFbo=(\d+) defaultShader=(\d+) "
    r"defaultTexture=(\d+) defaultVS=(\d+) defaultFS=(\d+)")
RAYLIB_SUPPORT_RE = re.compile(r"RAYLIB_GL: support (.+)")
SUPPORT_ITEM_RE = re.compile(r"(\w+)=([-0-9.]+)")
RAYLIB_COMPARE_RE = re.compile(
    r"RAYLIB_GL: compare api=(\d+)\.(\d+)/(\d+)\.(\d+) "
    r"es=(\d)/(\d) fbCache=(\d+)x(\d+) viewport=(\d+)x(\d+) "
    r"fbo=(\d+)/(-?\d+) compute=(\d+)/(\d+) ssbo=(\d+)/(\d+) "
    r"instancing=(\d+)/(\d+) aniso=([0-9.]+)/([0-9.]+)")
TIER_NAMES = ("below-minimum", "minimum", "standard", "recommended")
PROFILES = ("core", "compat", "legacy", "es", "none")
RECORD_PREFIXES = (
    ("RHI_CAPS label=startup", "startup record"),
    ("RHI_CAPS limits textureUnits=", "limits record"),
    ("RHI_CAPS context", "context record"),
    ("RHI_CAPS framebuffer", "framebuffer record"),
    ("RHI_CAPS limits2", "limits2 record"),
    ("RHI_CAPS limits3", "limits3 record"),
    ("RHI_CAPS compute", "compute record"),
    ("RHI_CAPS hardware", "hardware record"),
    ("RAYLIB_GL: compiled=", "raylib snapshot record"),
    ("RAYLIB_GL: state", "raylib state record"),
    ("RAYLIB_GL: support", "raylib support record"),
    ("RAYLIB_GL: compare", "raylib/RHI compare record"),
)
REPORT_ORDER = (
    (STARTUP_RE, "startup block"),
    (SAMPLES_RE, "limits block"),
    (CONTEXT_RE, "context line"),
    (FB_RE, "framebuffer line"),
    (LIMITS2_RE, "extended limits line"),
    (LIMITS3_RE, "alignment line"),
    (COMPUTE_RE, "compute line"),
    (HARDWARE_RE, "hardware flags line"),
    (RAYLIB_RE, "raylib snapshot line"),
    (RAYLIB_STATE_RE, "raylib state line"),
    (RAYLIB_SUPPORT_RE, "raylib support line"),
    (RAYLIB_COMPARE_RE, "raylib/RHI compare line"),
)

# [ai: idea=GX-I301, reason="proposed reference-card simulator profile expectations"]
# Nominal upper bounds from src/rhi/rhi_caps.c. Runtime validation derives the
# effective caps from the unclamped host baseline (min/logical AND), because a
# virtual profile may only lower what the running context actually reports.
REFERENCE_PROFILE_EXPECTATIONS = {
    "gl33-floor": {
        "vram": 1024, "tier": "minimum", "gl": (3, 3), "shader": 330,
        "texture_units": 32, "texture_size": 8192,
        "color_attachments": 4, "uniform_components": 1024,
        "flags": {"compute": 0, "ssbo": 0, "bindless": 0, "tess": 0,
                  "cubemaparray": 0, "fbo": 1},
    },
    "hd4000-1gb": {
        "vram": 1024, "tier": "standard", "gl": (4, 2), "shader": 420,
        "texture_units": 32, "texture_size": 16384,
        "color_attachments": 8, "uniform_components": 1024,
        "flags": {"compute": 0, "ssbo": 0, "bindless": 0, "tess": 1,
                  "cubemaparray": 1, "fbo": 1},
    },
    "gtx750ti-2gb": {
        "vram": 2048, "tier": "recommended", "gl": (4, 4), "shader": 440,
        "texture_units": 128, "texture_size": 16384,
        "color_attachments": 8, "uniform_components": 4096,
        "flags": {"compute": 1, "ssbo": 1, "bindless": 1, "tess": 1,
                  "cubemaparray": 1, "fbo": 1},
    },
    "gtx950-2gb": {
        "vram": 2048, "tier": "recommended", "gl": (4, 5), "shader": 450,
        "texture_units": 128, "texture_size": 16384,
        "color_attachments": 8, "uniform_components": 4096,
        "flags": {"compute": 1, "ssbo": 1, "bindless": 1, "tess": 1,
                  "cubemaparray": 1, "fbo": 1},
    },
    "gtx1050-2gb": {
        "vram": 2048, "tier": "recommended", "gl": (4, 5), "shader": 450,
        "texture_units": 128, "texture_size": 16384,
        "color_attachments": 8, "uniform_components": 4096,
        "flags": {"compute": 1, "ssbo": 1, "bindless": 1, "tess": 1,
                  "cubemaparray": 1, "fbo": 1},
    },
    "rx550-2gb": {
        "vram": 2048, "tier": "recommended", "gl": (4, 5), "shader": 450,
        "texture_units": 128, "texture_size": 16384,
        "color_attachments": 8, "uniform_components": 4096,
        "flags": {"compute": 1, "ssbo": 1, "bindless": 1, "tess": 1,
                  "cubemaparray": 1, "fbo": 1},
    },
    "gt210-512mb": {
        "vram": 512, "tier": "minimum", "gl": (3, 3), "shader": 330,
        "texture_units": 96, "texture_size": 8192,
        "color_attachments": 8, "uniform_components": 1024,
        "flags": {"compute": 0, "ssbo": 0, "bindless": 0, "tess": 0,
                  "cubemaparray": 0, "fbo": 1},
    },
    "gt420-1gb": {
        "vram": 1024, "tier": "standard", "gl": (4, 2), "shader": 420,
        "texture_units": 96, "texture_size": 16384,
        "color_attachments": 8, "uniform_components": 1024,
        "flags": {"compute": 0, "ssbo": 0, "bindless": 0, "tess": 1,
                  "cubemaparray": 1, "fbo": 1},
    },
    "hd7750-1gb": {
        "vram": 1024, "tier": "standard", "gl": (4, 2), "shader": 420,
        "texture_units": 32, "texture_size": 16384,
        "color_attachments": 8, "uniform_components": 1024,
        "flags": {"compute": 0, "ssbo": 0, "bindless": 0, "tess": 1,
                  "cubemaparray": 1, "fbo": 1},
    },
    "hd5770-1gb": {
        "vram": 1024, "tier": "standard", "gl": (4, 4), "shader": 440,
        "texture_units": 32, "texture_size": 16384,
        "color_attachments": 8, "uniform_components": 1024,
        "flags": {"compute": 1, "ssbo": 1, "bindless": 0, "tess": 1,
                  "cubemaparray": 1, "fbo": 1},
    },
    "uhd620-2gb": {
        "vram": 2048, "tier": "standard", "gl": (4, 5), "shader": 450,
        "texture_units": 128, "texture_size": 16384,
        "color_attachments": 8, "uniform_components": 4096,
        "flags": {"compute": 1, "ssbo": 1, "bindless": 0, "tess": 1,
                  "cubemaparray": 1, "fbo": 1},
    },
}

PROFILE_LIMIT_KEYS = ("texture_units", "texture_size",
                      "color_attachments", "uniform_components")
PROFILE_FLAG_KEYS = ("compute", "ssbo", "bindless", "tess",
                     "cubemaparray", "fbo")


def clamp_cap(actual, cap):
    if actual <= 0 or cap <= 0:
        return actual
    return min(actual, cap)


def derive_profile_expectations(baseline, nominal):
    """Apply the simulator's min/logical-AND clamp to a host baseline."""
    gl = min(tuple(baseline["gl"]), tuple(nominal["gl"]))
    shader = min(baseline["shader"], nominal["shader"])
    limits = {key: clamp_cap(baseline[key], nominal[key])
              for key in PROFILE_LIMIT_KEYS}
    flags = {key: int(bool(nominal["flags"].get(key, 0))
                      and bool(baseline["flags"].get(key, 0)))
             for key in PROFILE_FLAG_KEYS}
    tier = expected_tier(gl[0], gl[1], baseline.get("is_es", 0), shader,
                         flags)
    return {"gl": gl, "shader": shader, "limits": limits,
            "flags": flags, "tier": tier}


FULL_BASELINE = {
    "gl": (4, 6), "shader": 460, "is_es": 0,
    "texture_units": 192, "texture_size": 32768,
    "color_attachments": 8, "uniform_components": 4096,
    "flags": {key: 1 for key in PROFILE_FLAG_KEYS},
}
WEAK_BASELINE = {
    "gl": (3, 3), "shader": 330, "is_es": 0,
    "texture_units": 16, "texture_size": 8192,
    "color_attachments": 4, "uniform_components": 1024,
    "flags": {"compute": 0, "ssbo": 0, "bindless": 0, "tess": 0,
              "cubemaparray": 0, "fbo": 1},
}

SELF_TEST_LOG = """\
HW_REPORT: vendor="vendor" renderer="renderer" version="4.6" glsl="4.60"
HW_REPORT: gl=4.6 es=0 shader=460
HW_REPORT: flags compute=1 ssbo=1 bindless=1 tess=1 cubemaparray=1 fbo=1
HW_REPORT: limits texture_units=32 texture_size=32768 color_attachments=8 uniform_components=4096
HW_REPORT: renderer_class=hardware
HW_REPORT: tier=recommended reason="full feature set"
RHI_CAPS label=startup backend=GL version=4.6.0 renderer=renderer vendor=vendor glsl=4.60
RHI_CAPS limits textureUnits=32 combined=192 vertexTexture=32 textureSize=32768 cubeSize=32768 renderbuffer=32768 viewport=32768x32768 drawBuffers=8 samples=32 anisotropy=16.00
RHI_CAPS context profile=core flags=0x0 forward=0 debug=0
RHI_CAPS framebuffer samples=0 sampleBuffers=0 double=1 stereo=0
RHI_CAPS limits2 maxSamples=32 vertexAttribs=16 arrayLayers=2048 texture3D=16384 extensions=390 compressed=23 programBinary=1
RHI_CAPS limits3 uboAlign=256 ssboAlign=16
RHI_CAPS compute invocations=1536 count=2147483647x65535x65535 size=1536x1024x64 shared=49152
RHI_CAPS hardware gles=0 fbo=1 transformFeedback=1 tessellation=1 subroutine=1 programBinary=1 bindless=1 multiDraw=1 compute=1 ssbo=1 cubeArray=1 geometry=1 ms=1 instancing=1 immutable=1 layered=1 bptc=1 rgtc=1 software=0
RAYLIB_GL: compiled=3.3 es=0 gpuReady=1 fbCache=320x240 render=320x240 screen=320x240 dpi=1.00x1.00
RAYLIB_GL: state activeFbo=0 defaultShader=3 defaultTexture=1 defaultVS=1 defaultFS=2
RAYLIB_GL: support vao=1 instancing=1 texNPOT=1 texDepth=1 texFloat32=1 texFloat16=1 texCompDXT=1 texCompETC1=0 texCompETC2=1 texCompPVRT=0 texCompASTC=0 texMirrorClamp=1 texAniso=1 compute=0 ssbo=0 aniso=16.00 raylibDepthBits=32
RAYLIB_GL: compare api=3.3/4.6 es=0/0 fbCache=320x240 viewport=320x240 fbo=0/0 compute=0/1 ssbo=0/1 instancing=1/1 aniso=16.00/16.00
"""


def expected_tier(gl_major, gl_minor, is_es, shader, flags):
    if flags.get("fbo", 0) != 1:
        return "below-minimum"
    if is_es:
        if shader < 300:
            return "below-minimum"
    elif shader < 330:
        return "below-minimum"
    if (not is_es and flags.get("compute", 0) and flags.get("ssbo", 0)
            and flags.get("bindless", 0) and flags.get("cubemaparray", 0)
            and flags.get("tess", 0)):
        return "recommended"
    if flags.get("compute", 0) and flags.get("ssbo", 0):
        return "standard"
    if not is_es and gl_major == 4 and gl_minor >= 2:
        return "standard"
    return "minimum"


def require_single(pattern, text, name, problems):
    count = len(pattern.findall(text))
    if count != 1:
        problems.append(f"{name} count {count} (expected 1)")


def validate_log(log):
    vendor = VENDOR_RE.search(log)
    level = LEVEL_RE.search(log)
    flags_line = FLAGS_RE.search(log)
    limits = LIMITS_RE.search(log)
    tier = TIER_RE.search(log)
    renderer_class = RENDERER_CLASS_RE.search(log)
    virtual = VIRTUAL_RE.search(log)
    startup = STARTUP_RE.search(log)
    context = CONTEXT_RE.search(log)
    framebuffer = FB_RE.search(log)
    max_samples_line = SAMPLES_RE.search(log)
    limits2 = LIMITS2_RE.search(log)
    limits3 = LIMITS3_RE.search(log)
    compute = COMPUTE_RE.search(log)
    raylib = RAYLIB_RE.search(log)
    raylib_state = RAYLIB_STATE_RE.search(log)
    raylib_support = RAYLIB_SUPPORT_RE.search(log)
    raylib_compare = RAYLIB_COMPARE_RE.search(log)
    hardware = HARDWARE_RE.search(log)
    anisotropy = ANISO_RE.search(log)
    problems = []
    for pattern, name in REPORT_ORDER:
        require_single(pattern, log, name, problems)
    for prefix, name in RECORD_PREFIXES:
        count = log.count(prefix)
        if count != 1:
            problems.append(f"{name} count {count} (expected 1)")
    position = 0
    for pattern, name in REPORT_ORDER:
        match = pattern.search(log, position)
        if not match:
            problems.append(f"{name} missing or out of order")
            break
        position = match.end()
    if startup:
        after = log[startup.end():].lstrip("\r\n")
        next_line = after.splitlines()[0] if after else ""
        if "RHI_CAPS limits textureUnits=" not in next_line:
            problems.append("startup header detached from the RHI block")
    if not vendor or not vendor.group(1) or not vendor.group(3):
        problems.append("vendor/renderer/version strings missing")
    if not level:
        problems.append("GL level line missing")
    if not flags_line:
        problems.append("feature flag line missing")
    if not limits:
        problems.append("limit line missing")
    if not tier:
        problems.append("tier line missing")
    if not renderer_class:
        problems.append("renderer class line missing")
    if "HW_REPORT: virtual_gpu=" in log and not virtual:
        problems.append("malformed virtual GPU line")
    if not startup:
        problems.append("extended caps report missing (use the Debug build; "
                        "GX_LEAN_RELEASE compiles it out)")
    if not context:
        problems.append("RHI context profile line missing")
    if not framebuffer:
        problems.append("RHI default framebuffer line missing")
    if not max_samples_line:
        problems.append("RHI max-sample limit line missing")
    if not limits2:
        problems.append("RHI extended limits line missing")
    if not limits3:
        problems.append("RHI UBO/SSBO alignment line missing")
    if not compute:
        problems.append("RHI compute-limit line missing")
    if not raylib:
        problems.append("raylib GL snapshot line missing")
    if not raylib_state:
        problems.append("raylib GL state line missing")
    if not raylib_support:
        problems.append("raylib support line missing")
    if not raylib_compare:
        problems.append("raylib/RHI compare line missing")
    if not hardware:
        problems.append("RHI hardware flags line missing")
    if not anisotropy:
        problems.append("RHI anisotropy limit line missing")
    if problems:
        raise RuntimeError("; ".join(problems))

    flags = {key: int(value) for key, value in
             FLAG_ITEM_RE.findall(flags_line.group(1))}
    for key in ("compute", "ssbo", "bindless", "tess", "cubemaparray",
                "fbo"):
        if key not in flags:
            raise RuntimeError(f"flag missing: {key}")
    gl_major, gl_minor, is_es, shader = (int(level.group(1)),
        int(level.group(2)), int(level.group(3)), int(level.group(4)))
    texture_units = int(limits.group(1))
    texture_size = int(limits.group(2))
    if not (8 <= texture_units <= 4096):
        raise RuntimeError(f"texture units out of range: {texture_units}")
    if not (1024 <= texture_size <= 65536):
        raise RuntimeError(f"texture size out of range: {texture_size}")
    if context.group(1) not in PROFILES:
        raise RuntimeError(f"unknown GL profile: {context.group(1)}")
    max_samples = int(limits2.group(1))
    old_max_samples = int(max_samples_line.group(1))
    if max_samples != old_max_samples:
        raise RuntimeError(
            f"max samples disagree: {max_samples} != {old_max_samples}")
    if int(limits2.group(2)) < 16:
        raise RuntimeError(f"vertex attribs out of range: {limits2.group(2)}")
    if int(limits2.group(5)) < 0:
        raise RuntimeError("extension count missing")
    fb_samples = int(framebuffer.group(1))
    fb_sample_buffers = int(framebuffer.group(2))
    if fb_samples > max_samples:
        raise RuntimeError(
            f"framebuffer samples exceed max: {fb_samples} > {max_samples}")
    if fb_sample_buffers not in (0, 1):
        raise RuntimeError(
            f"framebuffer sampleBuffers invalid: {fb_sample_buffers}")
    if fb_sample_buffers == 0 and fb_samples != 0:
        raise RuntimeError("sampleBuffers=0 with nonzero samples")
    if flags.get("compute", 0) == 1 and int(compute.group(1)) <= 0:
        raise RuntimeError("compute invocation limit missing")
    for group in (5, 6, 13, 14, 15, 16, 17, 18):
        if int(raylib_compare.group(group)) not in (0, 1):
            raise RuntimeError("compare boolean flag is not 0/1")
    if int(raylib.group(4)) != 1:
        raise RuntimeError("raylib GL snapshot is not ready")
    if int(raylib.group(5)) <= 0 or int(raylib.group(6)) <= 0:
        raise RuntimeError("raylib framebuffer size missing")
    if int(raylib_state.group(2)) <= 0 or int(raylib_state.group(3)) <= 0:
        raise RuntimeError("raylib default resources missing")
    support = {key: float(value) for key, value in
               SUPPORT_ITEM_RE.findall(raylib_support.group(1))}
    hardware_flags = {key: int(value) for key, value in
                      FLAG_ITEM_RE.findall(hardware.group(1))}
    rhi_anisotropy = float(anisotropy.group(1))
    if "software" not in hardware_flags or hardware_flags["software"] not in (
            0, 1):
        raise RuntimeError("RHI software flag missing or invalid")
    renderer_text = (vendor.group(2) if vendor else "").strip()
    expected_renderer_class = (
        "unknown" if not renderer_text else
        ("software" if any(name in renderer_text.lower()
                           for name in SOFTWARE_RENDERER_NAMES)
         else "hardware"))
    if renderer_class.group(1) != expected_renderer_class:
        raise RuntimeError(
            f"renderer class {renderer_class.group(1)} != expected "
            f"{expected_renderer_class} for renderer {renderer_text!r}")
    if hardware_flags["software"] != int(
            renderer_class.group(1) == "software"):
        raise RuntimeError("RHI software flag disagrees with renderer class")
    if virtual and int(virtual.group(2)) <= 0:
        raise RuntimeError("virtual VRAM budget must be positive")
    for key in ("compute", "ssbo", "instancing", "aniso"):
        if key not in support:
            raise RuntimeError(f"raylib support flag missing: {key}")
    if int(raylib_compare.group(1)) != int(raylib.group(1)) or int(
            raylib_compare.group(2)) != int(raylib.group(2)):
        raise RuntimeError("compare raylib API disagrees with snapshot")
    if int(raylib_compare.group(3)) != gl_major or int(
            raylib_compare.group(4)) != gl_minor:
        raise RuntimeError("compare RHI API disagrees with hardware report")
    if int(raylib_compare.group(5)) != int(raylib.group(3)):
        raise RuntimeError("compare raylib ES flag disagrees with snapshot")
    if int(raylib_compare.group(6)) != is_es:
        raise RuntimeError("compare RHI ES flag disagrees with hardware report")
    if (int(raylib_compare.group(7)), int(raylib_compare.group(8))) != (
            int(raylib.group(5)), int(raylib.group(6))):
        raise RuntimeError("compare cached framebuffer disagrees with snapshot")
    if int(raylib_compare.group(9)) <= 0 or int(
            raylib_compare.group(10)) <= 0:
        raise RuntimeError("compare RHI viewport missing")
    if int(raylib_compare.group(11)) != int(raylib_state.group(1)):
        raise RuntimeError("compare raylib active FBO disagrees with state")
    if int(raylib_compare.group(11)) != int(raylib_compare.group(12)):
        raise RuntimeError("raylib/RHI live draw FBO readings disagree")
    if int(raylib_compare.group(13)) != int(support["compute"]):
        raise RuntimeError("compare compute disagrees with raylib support")
    if int(raylib_compare.group(15)) != int(support["ssbo"]):
        raise RuntimeError("compare SSBO disagrees with raylib support")
    if int(raylib_compare.group(17)) != int(support["instancing"]):
        raise RuntimeError("compare instancing disagrees with raylib support")
    if abs(float(raylib_compare.group(19)) - support["aniso"]) > 0.01:
        raise RuntimeError("compare anisotropy disagrees with raylib support")
    if int(raylib_compare.group(14)) != hardware_flags.get("compute", -1):
        raise RuntimeError("compare compute disagrees with RHI hardware flags")
    if int(raylib_compare.group(16)) != hardware_flags.get("ssbo", -1):
        raise RuntimeError("compare SSBO disagrees with RHI hardware flags")
    if int(raylib_compare.group(18)) != hardware_flags.get("instancing", -1):
        raise RuntimeError(
            "compare instancing disagrees with RHI hardware flags")
    if abs(float(raylib_compare.group(20)) - rhi_anisotropy) > 0.01:
        raise RuntimeError("compare anisotropy disagrees with RHI limits")
    reported = tier.group(1)
    if reported not in TIER_NAMES:
        raise RuntimeError(f"unknown tier: {reported}")
    expected = expected_tier(gl_major, gl_minor, is_es, shader, flags)
    if reported != expected:
        raise RuntimeError(
            f"tier {reported} != classifier expectation {expected}")
    if not tier.group(2):
        raise RuntimeError("tier reason is empty")
    return {
        "renderer": vendor.group(2),
        "renderer_class": renderer_class.group(1),
        "gl_major": gl_major,
        "gl_minor": gl_minor,
        "gl": (gl_major, gl_minor),
        "is_es": is_es,
        "shader": shader,
        "profile": context.group(1),
        "tier": reported,
        "texture_units": texture_units,
        "texture_size": texture_size,
        "color_attachments": int(limits.group(3)),
        "uniform_components": int(limits.group(4)),
        "flags": flags,
        "virtual_gpu": virtual.group(1) if virtual else None,
        "virtual_vram_mb": int(virtual.group(2)) if virtual else 0,
        "raylib_major": int(raylib.group(1)),
        "raylib_minor": int(raylib.group(2)),
    }


def self_test():
    try:
        validate_log(SELF_TEST_LOG)
        software_log = (SELF_TEST_LOG
            .replace('renderer="renderer"', 'renderer="llvmpipe (LLVM 15.0)"')
            .replace("renderer_class=hardware", "renderer_class=software")
            .replace("rgtc=1 software=0", "rgtc=1 software=1"))
        validate_log(software_log)
        virtual_log = SELF_TEST_LOG.replace(
            "HW_REPORT: tier=",
            "HW_REPORT: virtual_gpu=gtx750ti-2gb vram_mb=2048 simulated=1\n"
            "HW_REPORT: tier=")
        parsed = validate_log(virtual_log)
        if parsed["virtual_gpu"] != "gtx750ti-2gb" or (
                parsed["virtual_vram_mb"] != 2048):
            return False
        for name, nominal in REFERENCE_PROFILE_EXPECTATIONS.items():
            full = derive_profile_expectations(FULL_BASELINE, nominal)
            if (full["tier"] != nominal["tier"]
                    or full["gl"] != nominal["gl"]
                    or full["flags"] != nominal["flags"]):
                return False
        weak_gtx = derive_profile_expectations(
            WEAK_BASELINE, REFERENCE_PROFILE_EXPECTATIONS["gtx750ti-2gb"])
        if (weak_gtx["gl"] != (3, 3) or weak_gtx["shader"] != 330
                or weak_gtx["flags"]["compute"] != 0
                or weak_gtx["flags"]["bindless"] != 0
                or weak_gtx["tier"] != "minimum"
                or weak_gtx["limits"]["texture_units"] != 16
                or weak_gtx["limits"]["texture_size"] != 8192):
            return False
        weak_uhd = derive_profile_expectations(
            WEAK_BASELINE, REFERENCE_PROFILE_EXPECTATIONS["uhd620-2gb"])
        if weak_uhd["tier"] != "minimum" or weak_uhd["flags"]["compute"] != 0:
            return False
    except (RuntimeError, ValueError, KeyError):
        return False
    mutations = [
        virtual_log.replace("vram_mb=2048", "vram_mb=0"),
        virtual_log.replace("simulated=1", "simulated=0"),
        SELF_TEST_LOG.replace("HW_REPORT: renderer_class=hardware\n", ""),
        SELF_TEST_LOG.replace("renderer_class=hardware",
                              "renderer_class=software"),
        SELF_TEST_LOG.replace("rgtc=1 software=0", "rgtc=1 software=1"),
        SELF_TEST_LOG.replace('renderer="renderer"',
                              'renderer="llvmpipe"'),
        SELF_TEST_LOG.replace("RHI_CAPS limits3 uboAlign=256 ssboAlign=16\n",
                              ""),
        SELF_TEST_LOG.replace("RHI_CAPS compute invocations=1536", ""),
        SELF_TEST_LOG.replace("RAYLIB_GL: support vao=1", "RAYLIB_GL: nope"),
        SELF_TEST_LOG.replace("fbo=0/0 compute=0/1", "fbo=0/1 compute=0/1"),
        SELF_TEST_LOG.replace("RAYLIB_GL: compare api=3.3/", "RAYLIB_GL: compare api=4.4/"),
        SELF_TEST_LOG.replace("RHI_CAPS framebuffer samples=0",
                              "RHI_CAPS framebuffer samples=64"),
        SELF_TEST_LOG.replace("maxSamples=32", "maxSamples=16"),
        SELF_TEST_LOG.replace("RHI_CAPS label=startup backend=GL version=4.6.0 renderer=renderer vendor=vendor glsl=4.60\n",
                              ""),
        SELF_TEST_LOG.replace("compute=0/1", "compute=0/0"),
        SELF_TEST_LOG.replace("ssbo=0/1", "ssbo=0/0"),
        SELF_TEST_LOG.replace("instancing=1/1", "instancing=1/0"),
        SELF_TEST_LOG.replace("RAYLIB_GL: compare api=3.3/4.6 es=0/0 fbCache=320x240 viewport=320x240 fbo=0/0 compute=0/1 ssbo=0/1 instancing=1/1 aniso=16.00/16.00\n",
                              "RAYLIB_GL: compare api=3.3/4.6 es=0/0 fbCache=320x240 viewport=320x240 fbo=0/0 compute=0/0 ssbo=0/1 instancing=1/1 aniso=16.00/16.00\nRAYLIB_GL: compare api=3.3/4.6 es=0/0 fbCache=320x240 viewport=320x240 fbo=0/0 compute=0/1 ssbo=0/1 instancing=1/1 aniso=16.00/16.00\n"),
        SELF_TEST_LOG.replace("compute=0/1", "compute=0/10"),
        SELF_TEST_LOG.replace("compute=1 ssbo=1", "compute=10 ssbo=1"),
        SELF_TEST_LOG.replace("RHI_CAPS label=startup backend=GL version=4.6.0 renderer=renderer vendor=vendor glsl=4.60\n", "") + "RHI_CAPS label=startup backend=GL version=4.6.0 renderer=renderer vendor=vendor glsl=4.60\n",
        SELF_TEST_LOG + "RHI_CAPS label=startup backend=GL version=4.6.0 renderer=renderer vendor=vendor glsl=4.60\n",
        SELF_TEST_LOG + "RAYLIB_GL: compare malformed\n",
    ]
    for text in mutations:
        try:
            validate_log(text)
        except (RuntimeError, ValueError):
            continue
        return False
    return True


def run_report(temp_root, env_extra=None, directory_name="report"):
    directory = temp_root / directory_name
    directory.mkdir(exist_ok=True)
    overrides = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_FRAMES": "5",
        "GX_HW_REPORT": "1",
        "GX_DUMP_CAPS": "1",
    }
    if env_extra:
        overrides.update(env_extra)
    environment = audit.scene_env(overrides, clean=True)
    result = audit.run_scene("--title", environment, width=None, height=None,
                             fps=None, frames=5, shot_frame=3,
                             screenshot_dir=directory, timeout=120,
                             check=True)
    return audit.strip_ansi(result.stdout or "")


def run_budget_probe():
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_SKIP_TESTS": "1",
        "GX_HW_REPORT": "1",
        "GX_DUMP_CAPS": "1",
        "GX_VIRTUAL_VRAM_MB": "8",
        "GX_T_MSAA": "0",
    }, clean=True)
    result = audit.run_scene("--gfx", environment, width=640, height=480,
                             fps=60, frames=4, timeout=120, check=True)
    return audit.strip_ansi(result.stdout or "")


def run_point_shadow_deny_probe():
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_SKIP_TESTS": "1",
        "GX_VIRTUAL_GPU": "gt210-512mb",
        "GX_VIRTUAL_VRAM_MB": "32",
        "GX_T_POINT_SHADOWS": "1",
        "GX_EXTRA_SHADOW_LIGHTS": "1",
        "GX_T_MSAA": "0",
    }, clean=True)
    result = audit.run_scene("--showcase", environment, width=320, height=240,
                             fps=60, frames=3, timeout=180, check=True)
    return audit.strip_ansi(result.stdout or "")


# [ai: idea=GX-I301, reason="low-sampler preview admission and sampler audit"]
def run_low_sampler_probe(profile="gl33-floor", extra=None):
    overrides = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_SKIP_TESTS": "1",
        "GX_VIRTUAL_GPU": profile,
        "GX_LOW_SAMPLER_FRAG": "1",
        "GX_T_MSAA": "0",
        "GX_T_SAMPLER_AUDIT": "1",
    }
    if extra:
        overrides.update(extra)
    environment = audit.scene_env(overrides, clean=True)
    result = audit.run_scene("--gfx", environment, width=640, height=480,
                             fps=60, frames=10, timeout=180, check=True)
    return audit.strip_ansi(result.stdout or "")


# [ai: idea=GX-I301, reason="low-GPU preview profile state and shader admission"]
SOFTWARE_GL_ENV = {
    "__GLX_VENDOR_LIBRARY_NAME": "mesa",
    "LIBGL_ALWAYS_SOFTWARE": "1",
    "GALLIUM_DRIVER": "llvmpipe",
}


def run_software_gl_probe(shot_dir):
    overrides = {
        **SOFTWARE_GL_ENV,
        "GX_FIXED_DT": "0.0166666667",
        "GX_SKIP_TESTS": "1",
        "GX_VIRTUAL_GPU": "hd7750-1gb",
        "GX_GL43_CONTEXT": "1",
        "GX_LOW_GPU_PREVIEW": "1",
        "GX_T_MSAA": "0",
        "GX_T_SAMPLER_AUDIT": "1",
        "GX_RT_MEMORY": "1",
        "GX_HW_REPORT": "1",
        "GX_DUMP_CAPS": "1",
        "GX_T_VELOCITY_RESIZE_TRACE": "1",
    }
    environment = audit.scene_env(overrides, clean=True)
    shot_dir.mkdir(parents=True, exist_ok=True)
    result = audit.run_scene("--gfx", environment, width=320, height=240,
                             fps=60, frames=6, shot_frame=5,
                             screenshot_dir=shot_dir, timeout=180, check=True)
    return audit.strip_ansi(result.stdout or "")


def run_low_gpu_probe(profile, shot_dir, extra=None, *, editor=False,
                      frames=10, shot_frame=8):
    overrides = {
        "GX_FIXED_DT": "0.0166666667",
        "GX_SKIP_TESTS": "1",
        "GX_VIRTUAL_GPU": profile,
        "GX_LOW_GPU_PREVIEW": "1",
        "GX_GL43_CONTEXT": "1",
        "GX_T_MSAA": "0",
        "GX_T_SAMPLER_AUDIT": "1",
        "GX_RT_MEMORY": "1",
    }
    if extra:
        overrides.update(extra)
    environment = audit.scene_env(overrides, clean=True)
    shot_dir.mkdir(parents=True, exist_ok=True)
    extra_args = ("--gfx-editor",) if editor else ()
    result = audit.run_scene("--gfx", environment, width=640, height=480,
                             fps=60, frames=frames, shot_frame=shot_frame,
                             screenshot_dir=shot_dir, timeout=180, check=True,
                             extra_args=extra_args)
    return audit.strip_ansi(result.stdout or "")


def run_preview_off_probe():
    environment = audit.scene_env({
        "GX_FIXED_DT": "0.0166666667",
        "GX_SKIP_TESTS": "1",
        "GX_VIRTUAL_GPU": "hd7750-1gb",
        "GX_LOW_GPU_PREVIEW": "0",
        "GX_GL43_CONTEXT": "1",
        "GX_T_MSAA": "0",
        "GX_T_SAMPLER_AUDIT": "1",
    }, clean=True)
    result = audit.run_scene("--gfx", environment, width=640, height=480,
                             fps=60, frames=4, timeout=180, check=True)
    return audit.strip_ansi(result.stdout or "")


def validate_low_gpu_log(log, expected_units, forbid_velocity=False,
                         forbid_shadow_array=False, max_rt_mb=96.0):
    validate_low_sampler_log(log, expected_units)
    for token in ("LOW_GPU_PREVIEW: active ",
                  "preset=0 quality=0 msaa=0 rt_diet=1",
                  "bloom=0 ssr=0 ssao=0 taa=0 point_shadows=0",
                  "volumetrics=0 planar=0 env=0 bindless=0",
                  "auto_exposure=0 pbr_auto_raise=0"):
        if token not in log:
            raise RuntimeError(f"low-GPU preview marker missing: {token}")
    if log.count("LOW_GPU_PREVIEW: active") != 1:
        raise RuntimeError("low-GPU preview marker not logged exactly once")
    if "PBR model requires MEDIUM quality" in log:
        raise RuntimeError("low-GPU preview allowed PBR quality raise")
    if "GL_DEBUG [HIGH]" in log or "GL_DEBUG [ERROR]" in log \
            or "GL_INVALID_" in log:
        raise RuntimeError("low-GPU preview reported a GL error")
    if "RT_VIRTUAL: denied target" in log:
        raise RuntimeError("low-GPU preview hit a denied render target")
    totals = [float(value) for value in re.findall(
        r"RT_MEMORY: .* total ([0-9.]+) MB", log)]
    if not totals:
        raise RuntimeError("low-GPU preview produced no RT_MEMORY trace")
    if max(totals) > max_rt_mb:
        raise RuntimeError(
            f"low-GPU preview RT diet total {max(totals):.3f} MB > "
            f"{max_rt_mb:.1f} MB")
    if forbid_velocity and "VELOCITY_STATE" in log:
        raise RuntimeError("low-GPU preview kept the velocity pass alive")
    if forbid_shadow_array:
        if "point shadow array created:" in log:
            raise RuntimeError(
                "low-GPU preview allocated the full point-shadow array")
        if "POINT_SHADOW: virtual budget denied" in log:
            raise RuntimeError(
                "disabled point shadows still hit VRAM admission")


LOW_SAMPLER_FIXED_UNITS = {
    "shadowMap": 8,
    "cubeMap": 9,
    "csmShadowMapArray": 10,
    "pointShadowMaps": 11,
    "lightGridTex": 12,
}


def validate_low_sampler_log(log, expected_units):
    notice = ("LOW_SAMPLER: reduced standard shader interface "
              f"(fragment_units={expected_units} active<=15)")
    if notice not in log:
        raise RuntimeError(f"low-sampler fallback notice missing: {notice}")
    if ("GFX_SHADER_SAMPLER/BUDGET: rejected "
            "resources/shader/standard.frag") in log:
        raise RuntimeError("low-sampler standard shader was rejected")
    if ("GFX_SHADER_INTERFACE: rejected "
            "resources/shader/standard.frag") in log:
        raise RuntimeError("low-sampler standard interface rejected")
    if ("GL_DEBUG [HIGH]" in log or "GL_DEBUG [ERROR]" in log
            or "GL_INVALID_" in log):
        raise RuntimeError("low-sampler probe reported a GL error")
    if "RT_VIRTUAL: denied target" in log:
        raise RuntimeError("low-sampler preview hit a denied target")
    samplers = re.findall(
        r"PROGRAM_SAMPLER: label=resources/shader/standard\.frag "
        r"program=(\d+) name=(\S+) unit=(\d+) type=(0x[0-9a-fA-F]+)", log)
    if not samplers:
        raise RuntimeError("low-sampler audit trace missing")
    last_program = samplers[-1][0]
    by_name = {}
    for program, name, unit, type_hex in samplers:
        if program != last_program:
            continue
        if name in by_name and by_name[name] != (int(unit), int(type_hex, 16)):
            raise RuntimeError(f"sampler {name} bound inconsistently")
        by_name[name] = (int(unit), int(type_hex, 16))
    expected = {
        "albedoMap": 0x8b5e, "shadowMap": 0x8b5e, "normalMap": 0x8b5e,
        "metalnessMap": 0x8b5e, "roughnessMap": 0x8b5e,
        "glossMap": 0x8b5e, "occlusionMap": 0x8b5e, "emissionMap": 0x8b5e,
        "heightMap": 0x8b5e, "detailNormalMap": 0x8b5e,
        "detailHeightMap": 0x8b5e, "lightGridTex": 0x8dd2,
        "csmShadowMapArray": 0x8dc1, "pointShadowMaps": 0x8dc1,
        "cubeMap": 0x8b60,
    }
    if set(by_name) != set(expected):
        missing = sorted(set(expected) - set(by_name))
        extra = sorted(set(by_name) - set(expected))
        raise RuntimeError(
            f"low-sampler standard interface mismatch "
            f"(missing={missing}, extra={extra})")
    nonzero_owners = {}
    for name, sampler_type in expected.items():
        unit, found_type = by_name[name]
        if found_type != sampler_type:
            raise RuntimeError(
                f"sampler {name} type 0x{found_type:x} != 0x{sampler_type:x}")
        if unit < 0 or unit >= expected_units:
            raise RuntimeError(
                f"sampler {name} unit {unit} outside 0..{expected_units - 1}")
        fixed = LOW_SAMPLER_FIXED_UNITS.get(name)
        if fixed is not None and unit != fixed:
            raise RuntimeError(
                f"sampler {name} unit {unit} != expected {fixed}")
        if unit > 0:
            owner = nonzero_owners.get(unit)
            if owner is not None and owner != name:
                raise RuntimeError(
                    f"sampler {name} conflicts with {owner} on unit {unit}")
            nonzero_owners[unit] = name
    if not set(LOW_SAMPLER_FIXED_UNITS.values()).issubset(nonzero_owners):
        raise RuntimeError("low-sampler fixed units did not bind compactly")


def validate_presented_shot(shot):
    if shot is None or shot.stat().st_size <= 0:
        raise RuntimeError("preview produced no screenshot")
    image = audit.load_rgb(shot)
    if image.ndim != 3 or image.shape[2] != 3:
        raise RuntimeError(f"preview screenshot has bad shape {image.shape}")
    if image.shape[1] < 320 or image.shape[0] < 240:
        raise RuntimeError(f"preview screenshot too small {image.shape}")
    if float(image.std()) < 2.0:
        raise RuntimeError("preview screenshot is flat/blank")
    if audit.black_fraction(image, 8.0) > 0.99:
        raise RuntimeError("preview screenshot is almost entirely black")
    if audit.magenta_fraction(image) > 0.02:
        raise RuntimeError("preview screenshot contains magenta error pixels")


def validate_low_gpu_reload_probe(log, denied_save):
    validate_low_gpu_log(log, 16, forbid_velocity=True,
                         forbid_shadow_array=True)
    if "GFX_PRESET: schema=" not in log:
        raise RuntimeError("low-GPU reload probe did not load its preset")
    if "PRESET_SAVE: rejected while GX_LOW_GPU_PREVIEW is active" not in log:
        raise RuntimeError("low-GPU preview did not refuse preset save")
    if denied_save.exists():
        raise RuntimeError("low-GPU preview wrote a preset file")


def run_unit_tests():
    import subprocess
    result = subprocess.run([str(audit.BIN), "--test-only"], cwd=str(audit.ROOT),
                            text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=300)
    return audit.strip_ansi(result.stdout or "")


def main():
    if not self_test():
        print("HW_REPORT_CHECK: FAIL — parser self-test", file=sys.stderr)
        return 1
    if not audit.BIN.is_file():
        print("HW_REPORT_CHECK: missing binary", file=sys.stderr)
        return 1
    try:
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory(prefix="hw_report_",
                                         dir=str(audit.SCRATCH.parent)) as temp:
            log = run_report(Path(temp))
            info = validate_log(log)
            virtual_log = run_report(
                Path(temp), {"GX_VIRTUAL_GPU": "gl33-floor"}, "virtual")
            virtual_info = validate_log(virtual_log)
            baseline43_log = run_report(
                Path(temp), {"GX_GL43_CONTEXT": "1"}, "baseline-gl43")
            baseline43 = validate_log(baseline43_log)
            for profile, expected in REFERENCE_PROFILE_EXPECTATIONS.items():
                profile_log = run_report(
                    Path(temp),
                    {"GX_VIRTUAL_GPU": profile, "GX_GL43_CONTEXT": "1"},
                    f"ref-{profile}")
                profile_info = validate_log(profile_log)
                derived = derive_profile_expectations(baseline43, expected)
                if (profile_info["virtual_gpu"] != profile
                        or profile_info["virtual_vram_mb"]
                        != expected["vram"]):
                    raise RuntimeError(
                        f"{profile} virtual header missing or wrong")
                if profile_info["gl"] != derived["gl"]:
                    raise RuntimeError(
                        f"{profile} GL {profile_info['gl']} != derived "
                        f"{derived['gl']} from baseline {baseline43['gl']}")
                if profile_info["shader"] != derived["shader"]:
                    raise RuntimeError(
                        f"{profile} shader {profile_info['shader']} != "
                        f"derived {derived['shader']}")
                if profile_info["tier"] != derived["tier"]:
                    raise RuntimeError(
                        f"{profile} tier {profile_info['tier']} != derived "
                        f"{derived['tier']}")
                for key in PROFILE_LIMIT_KEYS:
                    want = derived["limits"][key]
                    if profile_info[key] != want:
                        raise RuntimeError(
                            f"{profile} {key} {profile_info[key]} != {want}")
                for key in PROFILE_FLAG_KEYS:
                    want = derived["flags"][key]
                    if profile_info["flags"].get(key) != want:
                        raise RuntimeError(
                            f"{profile} flag {key} disagrees with clamp")
        if (virtual_info["virtual_gpu"] != "gl33-floor"
                or virtual_info["virtual_vram_mb"] != 1024):
            raise RuntimeError("virtual profile header missing or wrong")
        if virtual_info["tier"] != "minimum":
            raise RuntimeError(
                f"gl33-floor tier {virtual_info['tier']} != minimum")
        if (virtual_info["flags"].get("compute", 1) != 0
                or virtual_info["flags"].get("ssbo", 1) != 0
                or virtual_info["flags"].get("bindless", 1) != 0
                or virtual_info["flags"].get("tess", 1) != 0):
            raise RuntimeError("gl33-floor compute/bindless flags not clamped")
        if (virtual_info["texture_units"] > 32
                or virtual_info["texture_size"] > 8192
                or virtual_info["color_attachments"] > 4
                or virtual_info["uniform_components"] > 1024):
            raise RuntimeError("gl33-floor limits not clamped")
        budget_log = run_budget_probe()
        if ("HW_REPORT: virtual_gpu=none vram_mb=8 simulated=1"
                not in budget_log):
            raise RuntimeError("virtual VRAM budget header missing")
        if "RT_VIRTUAL: denied target" not in budget_log:
            raise RuntimeError("virtual VRAM budget did not deny a target")
        shadow_log = run_point_shadow_deny_probe()
        for marker in ("POINT_SHADOW: virtual budget denied",
                       "point shadow placeholder created: 8x8 layers=1",
                       "keeping=placeholder"):
            if marker not in shadow_log:
                raise RuntimeError(
                    f"point-shadow budget denial marker missing: {marker}")
        if "point shadow array created:" in shadow_log:
            raise RuntimeError(
                "denied point-shadow promotion created the full array")
        validate_low_sampler_log(run_low_sampler_probe(), 16)
        validate_low_sampler_log(
            run_low_sampler_probe("hd7750-1gb", {"GX_GL43_CONTEXT": "1"}),
            16)
        off_log = run_preview_off_probe()
        if "LOW_GPU_PREVIEW:" in off_log:
            raise RuntimeError("low-GPU preview activated with hook=0")
        if ("GFX_SHADER_SAMPLER/BUDGET: rejected "
                "resources/shader/standard.frag") not in off_log:
            raise RuntimeError("default 16-unit shader rejection changed")
        with tempfile.TemporaryDirectory(
                prefix="hw_preview_", dir=str(audit.SCRATCH.parent)) as preview:
            preview_hd7750 = Path(preview) / "hd7750"
            low_log = run_low_gpu_probe(
                "hd7750-1gb", preview_hd7750,
                {"GX_T_VELOCITY_RESIZE_TRACE": "1"})
            validate_low_gpu_log(
                low_log, 16, forbid_velocity=True)
            validate_presented_shot(audit.newest_shot(preview_hd7750))
            preview_gt210 = Path(preview) / "gt210"
            gt210_log = run_low_gpu_probe(
                "gt210-512mb", preview_gt210,
                {"GX_EXTRA_SHADOW_LIGHTS": "1",
                 "GX_T_POINT_SHADOW_MAX_LAYERS": "256",
                 "GX_T_VELOCITY_RESIZE_TRACE": "1"})
            validate_low_gpu_log(
                gt210_log, 32, forbid_velocity=True,
                forbid_shadow_array=True)
            validate_presented_shot(audit.newest_shot(preview_gt210))
            preview_reload = Path(preview) / "reload"
            preset_path = Path(preview) / "reload-heavy.json"
            denied_save = Path(preview) / "denied-save.json"
            showcase = json.loads((audit.ROOT / "resources/tools/gfx_showcase.json").read_text())
            state = showcase.setdefault("state", {})
            state.update({
                "ENABLE_POINT_SHADOWS": True,
                "ENABLE_BLOOM": True,
                "ENABLE_TAA": True,
                "ENABLE_SSR": True,
                "ENABLE_SSAO": True,
                "ENABLE_GODRAYS": True,
                "ENABLE_VOLUME_FOG": True,
                "ENABLE_RT_DIET": False,
                "qualityPreset": 3,
                "shaderQuality": 1,
                "msaaLevel": 4,
            })
            preset_path.write_text(json.dumps(showcase))
            reload_log = run_low_gpu_probe(
                "hd7750-1gb", preview_reload,
                {"GX_GFX_PRESET_LOAD": str(preset_path),
                 "GX_GFX_PRESET_SAVE": str(denied_save),
                 "GX_T_VELOCITY_RESIZE_TRACE": "1"},
                editor=True, frames=12, shot_frame=10)
            validate_low_gpu_reload_probe(reload_log, denied_save)
            validate_presented_shot(audit.newest_shot(preview_reload))
            preview_software = Path(preview) / "software"
            software_log = run_software_gl_probe(preview_software)
            software_info = validate_log(software_log)
            if software_info["renderer_class"] != "software":
                raise RuntimeError(
                    "forced software-GL probe did not report software")
            if "llvmpipe" not in software_info["renderer"].lower():
                raise RuntimeError(
                    "forced software-GL probe did not select llvmpipe: "
                    f"{software_info['renderer']!r}")
            if (software_info["virtual_gpu"] != "hd7750-1gb"
                    or software_info["tier"] != "standard"):
                raise RuntimeError(
                    "forced software-GL profile/tier mismatch")
            validate_low_gpu_log(software_log, 16, forbid_velocity=True,
                                 forbid_shadow_array=True)
            validate_presented_shot(audit.newest_shot(preview_software))
        unit_log = run_unit_tests()
        if "HW TESTS: all passed" not in unit_log:
            raise RuntimeError("hardware classifier unit tests did not pass")
    except (OSError, RuntimeError, ValueError) as error:
        print(f"HW_REPORT_CHECK: FAIL — {error}", file=sys.stderr)
        return 1
    print(f"HW_REPORT_CHECK: PASS (renderer \"{info['renderer']}\", "
          f"class={info['renderer_class']}, "
          f"gl={info['gl_major']}.{info['gl_minor']}, "
          f"profile={info['profile']}, tier={info['tier']}, "
          f"texture units {info['texture_units']}, "
          f"raylib={info['raylib_major']}.{info['raylib_minor']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
