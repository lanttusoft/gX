#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I240 — compile the production GLB animation decoder and sampler
#   against cgltf, then exercise owned GLBs for normalized integer rotations,
#   strided and sparse accessors, cubic-spline clips, step holds and rejected
#   accessor/interpolation layouts. The witness is CPU-only.

import json
import math
import os
import shlex
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GLB_LOADER = ROOT / "src/renderer/gfx/glb_loader.c"
GLB_HEADER = ROOT / "src/renderer/gfx/glb_loader.h"
ANIMATION = ROOT / "src/renderer/gfx/animation.c"
CGLTF = ROOT / "external/raylib/src/external/cgltf.h"

GLB_MAGIC = 0x46546C67
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942
FLOAT = 5126
SHORT = 5122
USHORT = 5123


def source_block(path, marker, end_marker="//ai: GX-I240 end"):
    text = path.read_text()
    start = text.index(marker)
    end = text.index(end_marker, start) + len(end_marker)
    return text[start:end]


def align4(data):
    return data + b"\x00" * ((4 - len(data) % 4) % 4)


class GlbBuilder:
    def __init__(self):
        self.blob = bytearray()
        self.views = []
        self.accessors = []

    def add_view(self, payload, stride=None):
        self.blob.extend(b"\x00" * (-len(self.blob) % 4))
        view = {"buffer": 0, "byteOffset": len(self.blob),
                "byteLength": len(payload)}
        if stride is not None:
            view["byteStride"] = stride
        index = len(self.views)
        self.views.append(view)
        self.blob.extend(payload)
        return index

    def add_accessor(self, view, component, count, kind, normalized=False,
                     byte_offset=0, sparse=None, bounds=None):
        accessor = {"bufferView": view, "componentType": component,
                    "count": count, "type": kind}
        if normalized:
            accessor["normalized"] = True
        if byte_offset:
            accessor["byteOffset"] = byte_offset
        if sparse is not None:
            accessor["sparse"] = sparse
        if bounds is not None:
            accessor["min"] = [bounds[0]]
            accessor["max"] = [bounds[1]]
        index = len(self.accessors)
        self.accessors.append(accessor)
        return index

    def add_times(self, times, stride=None, offset=0):
        if stride is None:
            raw = struct.pack("<" + "f" * len(times), *times)
        else:
            raw = b"".join(struct.pack("<f", value) + b"\x00" * (stride - 4)
                           for value in times)
        view = self.add_view(raw, stride=stride)
        return self.add_accessor(view, FLOAT, len(times), "SCALAR",
                                 byte_offset=offset, bounds=(min(times), max(times)))

    def animation(self, name, inputs, outputs, paths, interpolation, nodes=None):
        samplers = []
        channels = []
        for index, output in enumerate(outputs):
            samplers.append({"input": inputs, "output": output,
                             "interpolation": interpolation})
            target_node = nodes[index] if nodes is not None else 0
            channels.append({"sampler": index,
                             "target": {"node": target_node,
                                        "path": paths[index]}})
        return {"name": name, "samplers": samplers, "channels": channels}

    def write(self, path, animations, nodes=None, extra_views=None):
        document = {
            "asset": {"version": "2.0", "generator": "gX animation decode witness"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": nodes or [{"name": "joint"}],
            "animations": animations,
            "accessors": self.accessors,
            "bufferViews": self.views,
            "buffers": [{"byteLength": len(self.blob)}],
        }
        encoded = json.dumps(document, separators=(",", ":")).encode("utf-8")
        encoded += b" " * ((4 - len(encoded) % 4) % 4)
        binary = bytes(self.blob) + b"\x00" * ((4 - len(self.blob) % 4) % 4)
        body = struct.pack("<II", len(encoded), CHUNK_JSON) + encoded
        body += struct.pack("<II", len(binary), CHUNK_BIN) + binary
        path.write_bytes(struct.pack("<III", GLB_MAGIC, 2, 12 + len(body)) + body)


def normalized_rotation_glb(path):
    builder = GlbBuilder()
    times = builder.add_times([0.0, 1.0, 2.0])
    shorts = [0, 0, 0, 32767,
              0, 0, 16384, 28378,
              0, 0, 0, 32767]
    view = builder.add_view(struct.pack("<12h", *shorts))
    output = builder.add_accessor(view, SHORT, 3, "VEC4", normalized=True)
    builder.write(path, [builder.animation(
        "normalized", times, [output], ["rotation"], "LINEAR")])


def strided_glb(path):
    builder = GlbBuilder()
    times = builder.add_times([0.0, 1.0, 2.0], stride=8)
    payload = b"".join(
        struct.pack("<3f", *value) + b"\xa5" * 20
        for value in ((0.0, 0.0, 0.0), (1.0, 2.0, 3.0), (4.0, 5.0, 6.0)))
    view = builder.add_view(payload, stride=32)
    output = builder.add_accessor(view, FLOAT, 3, "VEC3")
    builder.write(path, [builder.animation(
        "strided", times, [output], ["translation"], "LINEAR")])


def sparse_glb(path):
    builder = GlbBuilder()
    times = builder.add_times([0.0, 1.0, 2.0])
    identities = struct.pack("<12f", *([0.0, 0.0, 0.0, 1.0] * 3))
    base = builder.add_view(identities)
    override = [0.0, 0.0, math.sqrt(0.5), math.sqrt(0.5)]
    indices = builder.add_view(struct.pack("<H", 1))
    values = builder.add_view(struct.pack("<4f", *override))
    output = builder.add_accessor(base, FLOAT, 3, "VEC4", sparse={
        "count": 1,
        "indices": {"bufferView": indices, "componentType": USHORT,
                    "byteOffset": 0},
        "values": {"bufferView": values, "byteOffset": 0},
    })
    builder.write(path, [builder.animation(
        "sparse", times, [output], ["rotation"], "LINEAR")])


def cubic_glb(path):
    builder = GlbBuilder()
    times = builder.add_times([0.0, 1.0])
    values = [
        9.0, 9.0, 9.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
        -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 9.0, 9.0, 9.0,
    ]
    view = builder.add_view(struct.pack("<18f", *values))
    output = builder.add_accessor(view, FLOAT, 6, "VEC3")
    builder.write(path, [builder.animation(
        "cubic", times, [output], ["translation"], "CUBICSPLINE")])


def step_glb(path):
    builder = GlbBuilder()
    times = builder.add_times([0.0, 1.0, 2.0])
    values = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 2.0, 0.0, 0.0]
    view = builder.add_view(struct.pack("<9f", *values))
    output = builder.add_accessor(view, FLOAT, 3, "VEC3")
    builder.write(path, [builder.animation(
        "step", times, [output], ["translation"], "STEP")])


def invalid_channel_glb(path):
    builder = GlbBuilder()
    times = builder.add_times([0.0, 1.0, 2.0])
    wrong = builder.add_view(struct.pack("<9f", *([0.0] * 9)))
    wrong_accessor = builder.add_accessor(wrong, FLOAT, 3, "VEC3")
    good = builder.add_view(struct.pack(
        "<9f", 0.0, 0.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0))
    good_accessor = builder.add_accessor(good, FLOAT, 3, "VEC3")
    builder.write(path, [builder.animation(
        "mixed", times, [wrong_accessor, good_accessor],
        ["rotation", "translation"], "LINEAR")])


#ai: GX-I250 — exercise bounded clip and channel extraction warnings.
def bounded_clips_glb(path, count):
    builder = GlbBuilder()
    times = builder.add_times([0.0, 1.0])
    animations = []
    for index in range(count):
        view = builder.add_view(struct.pack(
            "<6f", float(index), 0.0, 0.0, float(index) + 0.5, 0.0, 0.0))
        output = builder.add_accessor(view, FLOAT, 2, "VEC3")
        animations.append(builder.animation(
            f"clip{index}", times, [output], ["translation"], "LINEAR"))
    builder.write(path, animations)


def bounded_channels_glb(path, count):
    builder = GlbBuilder()
    times = builder.add_times([0.0, 1.0])
    outputs = []
    paths = []
    target_nodes = []
    for index in range(count):
        view = builder.add_view(struct.pack(
            "<6f", float(index), 0.0, 0.0, float(index) + 0.5, 0.0, 0.0))
        outputs.append(builder.add_accessor(view, FLOAT, 2, "VEC3"))
        paths.append("translation")
        target_nodes.append(index)
    nodes = [{"name": f"joint{index}"} for index in range(count)]
    builder.write(path, [builder.animation(
        "nine", times, outputs, paths, "LINEAR", target_nodes)], nodes=nodes)


PROBE_PRELUDE = """
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#define gX_LOG_WARNING 2
#define gX_LOG_TRACE 4
static void probe_log_emit(int level, const char *fmt, ...)
{
    (void)level;
    va_list args;
    va_start(args, fmt);
    printf("LOG ");
    vprintf(fmt, args);
    printf("\\n");
    va_end(args);
}
#define gX_TraceLog(level, ...) probe_log_emit((level), __VA_ARGS__)
#define CGLTF_IMPLEMENTATION
#include "CGLTF_HEADER"
#include "GLB_HEADER"
"""

PROBE_BODY = r"""
static gX_I32 probe_path(cgltf_animation_path_type path)
{
    if (path == cgltf_animation_path_type_translation) return 0;
    if (path == cgltf_animation_path_type_rotation) return 1;
    if (path == cgltf_animation_path_type_scale) return 2;
    if (path == cgltf_animation_path_type_weights) return 3;
    return -1;
}

static gX_I32 probe_accepts(const cgltf_animation_channel *channel,
    gX_I32 targetNode, gX_I32 targetPath)
{
    gX_RendererGFX_GLB_AnimChannel out;
    memset(&out, 0, sizeof(out));
    out.targetNode = targetNode;
    out.targetPath = targetPath;
    gX_I1 ok = glb_anim_decode_channel(channel, &out);
    free(out.times);
    free(out.values);
    return ok ? 1 : 0;
}

static void probe_require_reject(const char *label,
    const cgltf_animation_channel *channel, gX_I32 targetNode, gX_I32 targetPath)
{
    if (probe_accepts(channel, targetNode, targetPath))
    {
        fprintf(stderr, "unexpectedly accepted %s\n", label);
        exit(1);
    }
}

static void probe_invalid(void)
{
    cgltf_accessor input;
    cgltf_accessor output;
    cgltf_animation_sampler sampler;
    cgltf_animation_channel channel;
    memset(&input, 0, sizeof(input));
    memset(&output, 0, sizeof(output));
    memset(&sampler, 0, sizeof(sampler));
    memset(&channel, 0, sizeof(channel));
    input.type = cgltf_type_scalar;
    input.component_type = cgltf_component_type_r_32f;
    input.count = 2;
    output.type = cgltf_type_vec4;
    output.component_type = cgltf_component_type_r_32f;
    output.count = 2;
    sampler.input = &input;
    sampler.output = &output;
    sampler.interpolation = cgltf_interpolation_type_linear;
    channel.sampler = &sampler;
    channel.target_path = cgltf_animation_path_type_rotation;
    channel.sampler = NULL;
    probe_require_reject("null sampler", &channel, 0, 1);
    channel.sampler = &sampler;
    probe_require_reject("negative node", &channel, -1, 1);
    probe_require_reject("invalid target path", &channel, 0, -1);
    output.type = cgltf_type_vec3;
    probe_require_reject("vec3 for rotation", &channel, 0, 1);
    probe_require_reject("vec3 for wrong path", &channel, 0, 4);
    output.type = cgltf_type_vec4;
    output.count = 4;
    probe_require_reject("count mismatch", &channel, 0, 1);
    output.count = 2;
    sampler.interpolation = (cgltf_interpolation_type)99;
    probe_require_reject("invalid interpolation", &channel, 0, 1);
    sampler.interpolation = cgltf_interpolation_type_cubic_spline;
    probe_require_reject("cubic count mismatch", &channel, 0, 1);
    sampler.interpolation = cgltf_interpolation_type_linear;
    output.component_type = cgltf_component_type_r_16;
    output.normalized = 0;
    probe_require_reject("unnormalized integer output", &channel, 0, 1);
    output.component_type = cgltf_component_type_r_32u;
    output.normalized = 1;
    probe_require_reject("u32 output", &channel, 0, 1);
    output.component_type = cgltf_component_type_r_32f;
    output.normalized = 0;
    output.type = cgltf_type_vec3;
    input.type = cgltf_type_vec3;
    probe_require_reject("non-scalar input", &channel, 0, 0);
    input.type = cgltf_type_scalar;
    input.count = 0;
    probe_require_reject("empty input", &channel, 0, 0);
    input.count = 2;
    input.component_type = cgltf_component_type_r_16;
    input.normalized = 1;
    probe_require_reject("integer input", &channel, 0, 0);
    input.component_type = cgltf_component_type_r_32u;
    input.normalized = 1;
    probe_require_reject("normalized u32 input", &channel, 0, 0);
    input.component_type = cgltf_component_type_r_32f;
    input.normalized = 0;
    probe_require_reject("weights without mesh", &channel, 0, 3);
    printf("INVALID_OK\n");
}

static int probe_extract(const char *path)
{
    cgltf_options options;
    memset(&options, 0, sizeof(options));
    cgltf_data *data = NULL;
    if (cgltf_parse_file(&options, path, &data) != cgltf_result_success)
    {
        printf("PARSE_FAIL\n");
        return 1;
    }
    if (cgltf_load_buffers(&options, data, path) != cgltf_result_success
        || cgltf_validate(data) != cgltf_result_success)
    {
        printf("VALIDATE_FAIL\n");
        cgltf_free(data);
        return 1;
    }
    gX_RendererGFX_GLB_Data glb;
    memset(&glb, 0, sizeof(glb));
    glb.nodeCount = (gX_I32)data->nodes_count;
    glb_extract_animations(data, &glb);
    printf("EXTRACT %d %zu\n", glb.animCount,
        (size_t)data->animations_count);
    for (gX_I32 ai = 0; ai < glb.animCount; ai++)
    {
        gX_RendererGFX_GLB_Animation *clip = &glb.animations[ai];
        cgltf_animation *source = &data->animations[ai];
        printf("CLIP %d %s %d %zu\n", ai, clip->name[0] ? clip->name : "-",
            clip->channelCount, (size_t)source->channels_count);
        for (gX_I32 ci = 0; ci < clip->channelCount; ci++)
        {
            gX_RendererGFX_GLB_AnimChannel *channel = &clip->channels[ci];
            printf("CLIP_CHANNEL %d %d %d %d %d\n", ai, ci,
                channel->targetNode, channel->targetPath,
                channel->keyframeCount);
            free(channel->times);
            free(channel->values);
        }
    }
    cgltf_free(data);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc >= 2 && strcmp(argv[1], "invalid") == 0)
    {
        probe_invalid();
        return 0;
    }
    if (argc >= 3 && strcmp(argv[1], "extract") == 0)
        return probe_extract(argv[2]);
    if (argc < 2) return 2;
    int sampleCount = argc > 2 ? argc - 2 : 0;
    gX_F32 sampleTimes[16];
    if (sampleCount > 16) sampleCount = 16;
    for (int si = 0; si < sampleCount; si++)
        sampleTimes[si] = (gX_F32)atof(argv[si + 2]);
    cgltf_options options;
    memset(&options, 0, sizeof(options));
    cgltf_data *data = NULL;
    if (cgltf_parse_file(&options, argv[1], &data) != cgltf_result_success)
    {
        printf("PARSE_FAIL\n");
        return 1;
    }
    if (cgltf_load_buffers(&options, data, argv[1]) != cgltf_result_success
        || cgltf_validate(data) != cgltf_result_success)
    {
        printf("VALIDATE_FAIL\n");
        cgltf_free(data);
        return 1;
    }
    for (cgltf_size ai = 0; ai < data->animations_count; ai++)
    {
        cgltf_animation *animation = &data->animations[ai];
        printf("ANIM %zu %s\n", (size_t)ai,
            animation->name ? animation->name : "");
        cgltf_size limit = animation->channels_count < 8
            ? animation->channels_count : 8;
        for (cgltf_size ci = 0; ci < limit; ci++)
        {
            cgltf_animation_channel *channel = &animation->channels[ci];
            gX_RendererGFX_GLB_AnimChannel out;
            memset(&out, 0, sizeof(out));
            out.targetNode = -1;
            if (channel->target_node)
            {
                for (cgltf_size ni = 0; ni < data->nodes_count; ni++)
                {
                    if (&data->nodes[ni] == channel->target_node)
                    {
                        out.targetNode = (gX_I32)ni;
                        break;
                    }
                }
            }
            out.targetPath = probe_path(channel->target_path);
            gX_I1 ok = glb_anim_decode_channel(channel, &out);
            printf("CHANNEL %d %d %d %d %d %d\n", ok ? 1 : 0,
                out.targetNode, out.targetPath, out.keyframeCount,
                out.valueStride, out.interpolation);
            if (ok)
            {
                printf("TIMES %d", out.keyframeCount);
                for (gX_I32 ki = 0; ki < out.keyframeCount; ki++)
                    printf(" %.6f", out.times[ki]);
                printf("\n");
                gX_I32 factor = out.interpolation == 2 ? 3 : 1;
                gX_I32 count = out.keyframeCount * factor * out.valueStride;
                printf("VALUES %d", count);
                for (gX_I32 vi = 0; vi < count; vi++)
                    printf(" %.6f", out.values[vi]);
                printf("\n");
                for (int si = 0; si < sampleCount; si++)
                {
                    gX_F32 sampled[8] = {0};
                    Animation_SampleChannel(&out, sampleTimes[si], sampled);
                    printf("SAMPLE %zu %.6f", (size_t)ci, sampleTimes[si]);
                    for (gX_I32 vi = 0; vi < out.valueStride; vi++)
                        printf(" %.6f", sampled[vi]);
                    printf("\n");
                }
            }
            free(out.times);
            free(out.values);
        }
    }
    cgltf_free(data);
    return 0;
}
"""


class GlbAnimationDecode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = Path("/tmp/opencode")
        if not scratch.is_dir():
            scratch = Path(tempfile.gettempdir())
        cls.temporary = tempfile.TemporaryDirectory(prefix="glb_anim_decode_",
                                                     dir=scratch)
        cls.directory = Path(cls.temporary.name)
        prelude = (PROBE_PRELUDE
                   .replace("CGLTF_HEADER", str(CGLTF))
                   .replace("GLB_HEADER", str(GLB_HEADER)))
        source = (prelude
                  + source_block(
                      GLB_LOADER,
                      "//ai: GX-I240 — accessor-aware GLB animation channel decoding.")
                  + "\n"
                  + source_block(
                      GLB_LOADER,
                      "//ai: GX-I250 — bounded clip and channel extraction reports truncation counts.",
                      "//ai: GX-I250 end")
                  + "\n"
                  + source_block(
                      ANIMATION,
                      "//ai: GX-I240 — interpolation-aware animation sampling.")
                  + "\n" + PROBE_BODY)
        probe_source = cls.directory / "probe.c"
        probe_source.write_text(source)
        executable = cls.directory / "probe"
        command = shlex.split(os.environ.get("CC", "cc")) + [
            "-std=gnu11", "-O0", "-g", "-Wall", "-Wextra", "-Werror",
            "-Wno-unused-function", "-Wno-unused-parameter",
            str(probe_source), "-lm", "-o", str(executable)]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        cls.executable = executable

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def decode(self, builder, name, samples=()):
        path = self.directory / f"{name}.glb"
        builder(path)
        result = subprocess.run(
            [str(self.executable), str(path)] + [str(value) for value in samples],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("VALIDATE_FAIL", result.stdout)
        channels = []
        current = None
        for line in result.stdout.splitlines():
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "CHANNEL":
                current = {
                    "ok": int(parts[1]), "node": int(parts[2]),
                    "path": int(parts[3]), "keys": int(parts[4]),
                    "stride": int(parts[5]), "interp": int(parts[6]),
                    "times": [], "values": [], "samples": {},
                }
                channels.append(current)
            elif parts[0] == "TIMES":
                current["times"] = [float(v) for v in parts[2:]]
            elif parts[0] == "VALUES":
                current["values"] = [float(v) for v in parts[2:]]
            elif parts[0] == "SAMPLE":
                current["samples"][float(parts[2])] = [
                    float(v) for v in parts[3:]]
        return channels

    def extract(self, builder, name):
        path = self.directory / f"{name}.glb"
        builder(path)
        result = subprocess.run(
            [str(self.executable), "extract", str(path)],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("VALIDATE_FAIL", result.stdout)
        extracted = {"logs": [], "clips": [], "anim_count": 0,
                     "source_clips": 0}
        current = None
        for line in result.stdout.splitlines():
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "LOG":
                extracted["logs"].append(line[4:])
            elif parts[0] == "EXTRACT":
                extracted["anim_count"] = int(parts[1])
                extracted["source_clips"] = int(parts[2])
            elif parts[0] == "CLIP":
                current = {
                    "index": int(parts[1]),
                    "name": "" if parts[2] == "-" else parts[2],
                    "channels": int(parts[3]),
                    "source_channels": int(parts[4]),
                    "channel_rows": [],
                }
                extracted["clips"].append(current)
            elif parts[0] == "CLIP_CHANNEL":
                current["channel_rows"].append({
                    "clip": int(parts[1]), "index": int(parts[2]),
                    "node": int(parts[3]), "path": int(parts[4]),
                    "keys": int(parts[5]),
                })
        return extracted

    def assert_close(self, actual, expected, tolerance=1.0e-3):
        self.assertEqual(len(actual), len(expected))
        for a, b in zip(actual, expected):
            self.assertLessEqual(abs(a - b), tolerance,
                                 f"{actual} != {expected}")

    def test_normalized_short_rotation_decodes_and_samples(self):
        channels = self.decode(normalized_rotation_glb, "rotation",
                               samples=(0.5, 1.0, 1.5))
        self.assertEqual(len(channels), 1)
        channel = channels[0]
        self.assertEqual(channel["ok"], 1)
        self.assertEqual(channel["interp"], 0)
        self.assertEqual(channel["stride"], 4)
        self.assertEqual(channel["times"], [0.0, 1.0, 2.0])
        self.assert_close(channel["values"][0:4], [0.0, 0.0, 0.0, 1.0])
        # The fixture's second key is the normalized half-angle quaternion
        # [0, 0, sin(30 deg), cos(30 deg)]; halfway to identity is 15 deg.
        self.assert_close(channel["values"][4:8],
                          [0.0, 0.0, 0.5, math.cos(math.radians(30.0))])
        self.assert_close(channel["values"][8:12], [0.0, 0.0, 0.0, 1.0])
        quarter = math.radians(15)
        self.assert_close(channel["samples"][0.5],
                          [0.0, 0.0, math.sin(quarter), math.cos(quarter)])
        self.assert_close(channel["samples"][1.5],
                          [0.0, 0.0, math.sin(quarter), math.cos(quarter)])

    def test_strided_input_and_output(self):
        channels = self.decode(strided_glb, "strided", samples=(1.5,))
        channel = channels[0]
        self.assertEqual(channel["ok"], 1)
        self.assertEqual(channel["times"], [0.0, 1.0, 2.0])
        self.assert_close(channel["values"],
                          [0.0, 0.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
        self.assert_close(channel["samples"][1.5], [2.5, 3.5, 4.5])

    def test_sparse_accessor_overrides_base_value(self):
        channels = self.decode(sparse_glb, "sparse", samples=(1.0,))
        channel = channels[0]
        self.assertEqual(channel["ok"], 1)
        self.assert_close(channel["values"][4:8],
                          [0.0, 0.0, math.sqrt(0.5), math.sqrt(0.5)])
        self.assert_close(channel["samples"][1.0],
                          [0.0, 0.0, math.sqrt(0.5), math.sqrt(0.5)])

    def test_cubic_spline_layout_and_hermite_sampling(self):
        channels = self.decode(cubic_glb, "cubic", samples=(0.25, 0.5, 1.0))
        channel = channels[0]
        self.assertEqual(channel["ok"], 1)
        self.assertEqual(channel["interp"], 2)
        self.assertEqual(channel["keys"], 2)
        self.assertEqual(len(channel["values"]), 18)
        self.assert_close(channel["values"][0:6], [9.0, 9.0, 9.0, 0.0, 0.0, 0.0])
        self.assert_close(channel["samples"][0.5], [0.25, 0.0, 0.0])
        self.assert_close(channel["samples"][0.25], [0.1875, 0.0, 0.0])
        self.assert_close(channel["samples"][1.0], [0.0, 0.0, 0.0])

    def test_step_interpolation_holds_previous_key(self):
        channels = self.decode(step_glb, "step", samples=(0.5, 1.0, 1.999, 2.0))
        channel = channels[0]
        self.assertEqual(channel["interp"], 1)
        self.assert_close(channel["samples"][0.5], [0.0, 0.0, 0.0])
        self.assert_close(channel["samples"][1.0], [1.0, 0.0, 0.0])
        self.assert_close(channel["samples"][1.999], [1.0, 0.0, 0.0])
        self.assert_close(channel["samples"][2.0], [2.0, 0.0, 0.0])

    def test_invalid_channel_skipped_next_channel_decodes(self):
        channels = self.decode(invalid_channel_glb, "mixed")
        self.assertEqual(len(channels), 2)
        self.assertEqual(channels[0]["ok"], 0)
        self.assertEqual(channels[1]["ok"], 1)
        self.assert_close(channels[1]["values"],
                          [0.0, 0.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0])

    def test_decoder_rejects_invalid_layouts(self):
        result = subprocess.run([str(self.executable), "invalid"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("INVALID_OK", result.stdout)

    def test_capacity_warns_and_truncates_clips_at_16(self):
        extracted = self.extract(
            lambda path: bounded_clips_glb(path, 17), "clips17")
        self.assertEqual(extracted["anim_count"], 16)
        self.assertEqual(extracted["source_clips"], 17)
        self.assertEqual(len(extracted["clips"]), 16)
        self.assertEqual(extracted["clips"][0]["name"], "clip0")
        self.assertEqual(extracted["clips"][-1]["name"], "clip15")
        self.assertTrue(all(
            clip["channel_rows"][0]["keys"] == 2
            for clip in extracted["clips"]))
        self.assertIn(
            "GLB: animations truncated: imported=16 source=17 limit=16",
            extracted["logs"])

    def test_capacity_warns_and_truncates_channels_at_8(self):
        extracted = self.extract(
            lambda path: bounded_channels_glb(path, 9), "channels9")
        self.assertEqual(extracted["anim_count"], 1)
        self.assertEqual(len(extracted["clips"]), 1)
        clip = extracted["clips"][0]
        self.assertEqual(clip["name"], "nine")
        self.assertEqual(clip["channels"], 8)
        self.assertEqual(clip["source_channels"], 9)
        self.assertEqual([row["node"] for row in clip["channel_rows"]],
                         list(range(8)))
        self.assertTrue(all(row["keys"] == 2
                            for row in clip["channel_rows"]))
        self.assertIn(
            "GLB: anim 'nine' channels truncated: "
            "imported=8 source=9 limit=8", extracted["logs"])

    def test_capacity_boundaries_do_not_warn(self):
        clips = self.extract(
            lambda path: bounded_clips_glb(path, 16), "clips16")
        self.assertEqual(clips["anim_count"], 16)
        self.assertEqual(len(clips["clips"]), 16)
        self.assertFalse(any("truncated" in line for line in clips["logs"]))
        channels = self.extract(
            lambda path: bounded_channels_glb(path, 8), "channels8")
        clip = channels["clips"][0]
        self.assertEqual(clip["channels"], 8)
        self.assertEqual(clip["source_channels"], 8)
        self.assertFalse(any("truncated" in line for line in channels["logs"]))

    def test_production_uses_accessor_decode_and_interpolation(self):
        loader = GLB_LOADER.read_text()
        animation = ANIMATION.read_text()
        header = GLB_HEADER.read_text()
        self.assertIn("glb_anim_decode_channel(cc, gc)", loader)
        self.assertIn("glb_extract_animations(data, glb);", loader)
        self.assertIn("glb_extract_animations(const cgltf_data *data,", loader)
        self.assertIn(
            "GLB: animations truncated: imported=%d source=%zu limit=%d",
            loader)
        self.assertIn(
            "GLB: anim '%s' channels truncated: imported=%d source=%zu limit=%d",
            loader)
        self.assertIn("cgltf_accessor_read_float", loader)
        self.assertNotIn("srcT", loader)
        self.assertNotIn("srcV", loader)
        self.assertIn("GX_GLB_MAX_ANIM_CHANNELS", header)
        self.assertIn("channels[GX_GLB_MAX_ANIM_CHANNELS]", header)
        self.assertIn("channelCount >= GX_GLB_MAX_ANIM_CHANNELS", animation)
        self.assertIn("gX_I32  interpolation;", header)
        self.assertIn("Animation_ChannelValue", animation)
        self.assertIn("channel->interpolation == 2", animation)
        makefile = (ROOT / "Makefile").read_text()
        self.assertIn("python3 scripts/test_glb_animation_decode.py", makefile)
        gates = (ROOT / "gates.toml").read_text()
        self.assertIn("accessor-aware", gates)


if __name__ == "__main__":
    unittest.main()
