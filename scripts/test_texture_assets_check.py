#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free controls for the committed-sidecar gate: metrics, fixtures,
#   parallel probe orchestration, ambient isolation and cleanup.

import ast
from concurrent.futures import ThreadPoolExecutor as RealThreadPoolExecutor
import contextlib
import hashlib
import io
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np
from PIL import Image

import texture_assets_check as check


EXPECTED_SCENARIO_HOOK_KEYS = (
    "GX_GL_MESSAGE_EXPORT", "GX_DUMP_SHADER", "GX_MATH_DUMP",
    "GX_PROFILE_TRACE", "GX_PROFILE_TRACE_EVENTS", "GX_THEME",
    "GX_ASSERT_FATAL", "GX_FORCE_BACKEND_FAIL", "GX_FRAME_WATCHDOG_MS",
    "GX_FRAME_WATCHDOG_ABORT", "GX_HIZ_DUMP", "GX_LABEL_DUMP",
    "GX_PROFILE_DUMP", "GX_REFLECTION_DEBUG", "GX_RAW_OUTPUT",
    "GX_RUN_TESTS", "GX_NO_TEXTURE_DDS", "GX_GLASS_TEST_MOVE", "GX_GTAO",
)
AMBIENT_PREFIX_HOOKS = (
    "GX_T_AMBIENT_HOOK", "GX_T_DDS_FORMAT_TRACE", "GX_T_DDS_MIP_FAIL",
    "GX_TEXTURE_PROBE", "GX_TEXTURE_AMBIENT",
    "GX_BG_TEST_EDIT", "GX_CUBEMAP_HDR_PREFIX", "GX_CURSOR_TRACE",
    "GX_DEBUG_CRASH_TEST", "GX_DOCK_DISABLE", "GX_GLASS_AMBIENT",
    "GX_HDRDUMP_FRAME", "GX_LED_CLUSTER_TRACE", "GX_LOG_FILE",
    "GX_MATERIAL_DEBUG_MODE", "GX_PHYSICS_FREECAM",
    "GX_SCRIPT_STATE", "GX_SCRIPT_DIR", "GX_SKY_TEST_SAVE",
    "GX_SYNTH_TEST_SAVE", "GX_TEXTWRITER_TEST_EDIT", "GX_THEME_SAVE",
    "GX_WATER_DEPTH_TINT_DIAGNOSTIC", "GX_WAVETABLE_TEST_SAVE",
    "GX_GFX_PRESET_LOAD", "GX_AI_INPUT", "GX_EDITOR_HOST",
    "GX_T_LEDCLUSTER", "GX_PASS_DUMP",
)
EXPECTED_FORMAT_NAMES = (
    "bc1-legacy.dds", "bc3-legacy.dds", "bc3-dx10.dds", "bc3-srgb.dds",
)
EXPECTED_FORMAT_VALUES = (0x83F1, 0x83F3, 0x83F3, 0x8C4F)
EXPECTED_FIXTURE_DIGESTS = {
    "odd.dds": (
        160, "cb67b087a6e32f603d7219c454802e2f9a854f450e70199cc7edc32d1f61f258"),
    "bc1-legacy.dds": (
        136, "dcf6b36f16596695bf15d8dd802a9ffff4074801ac58205e91c133eccf3ddef7"),
    "bc3-legacy.dds": (
        144, "8fe9a30bb4b7d45fd8d2eeecbb705a9713a6ca8b1cc79b0e486930c0e0cb0974"),
    "bc3-dx10.dds": (
        164, "23411d32b2d8cfb2d94037d7cf466d1821d49211a828f9a8a350055de59d49b5"),
    "bc3-srgb.dds": (
        164, "a4b9de54f1474aa844ecd722f03e60820750eafdb2ab7bf0b80d7f48a6e7ffcb"),
}
PNG_LOG = "editor capture log\n"
DDS_LOG = "editor capture log\nDDS: loaded orb.dds, testcard.dds\n"
FALLBACK_MISSING_LOG = (
    "TEXTURE_PROBE: path=/missing_asset.png id=4 width=4 height=4 mips=1 "
    "format=0x83f1 fallback=1\n")
FALLBACK_REAL_LOG = (
    "TEXTURE_PROBE: path=/resources/texture/orb.png id=4 width=64 height=64 "
    "mips=1 format=0x83f1 fallback=0\n")
MIP_NORMAL_LOG = (
    "DDS_MIPS: id=4 declared=3 generated=1 maxLevel=2 hint=0x0\n"
    "DDS: loaded orb.dds\n")
MIP_REJECTED_LOG = (
    "DDS_MIPS: id=4 declared=1 generated=0 maxLevel=0 hint=0x0\n")
FORMAT_LOGS = {
    "bc1-legacy.dds": (
        "DDS_FORMAT: fourCC=0x31545844 dxgi=0 internal=0x83f1\n"),
    "bc3-legacy.dds": (
        "DDS_FORMAT: fourCC=0x35545844 dxgi=0 internal=0x83f3\n"),
    "bc3-dx10.dds": (
        "DDS_FORMAT: fourCC=0x30315844 dxgi=77 internal=0x83f3\n"),
    "bc3-srgb.dds": (
        "DDS_FORMAT: fourCC=0x30315844 dxgi=78 internal=0x8c4f\n"),
}
FIFO_OK_LOG = (
    "TEXTURE_PROBE: path=/fifo/orb.png id=4 width=64 height=64 mips=1 "
    "format=0x83f1 fallback=0\n")
EXPECTED_GATE_SOURCE_DIGEST = (
    "df121c655906a7d0819df4bb8374da3e7d4f424ec4bb89bbc1c48bc74ae63199")


def normalize_node(node):
    if isinstance(node, ast.AST):
        fields = []
        for name, value in ast.iter_fields(node):
            if value is None:
                continue
            if isinstance(value, list) and not value:
                continue
            fields.append((name, normalize_node(value)))
        return (type(node).__name__, tuple(fields))
    if isinstance(node, list):
        return tuple(normalize_node(item) for item in node)
    if isinstance(node, (str, int, float, bool)) or node is None:
        return node
    return str(node)


def gate_source_digest(source):
    tree = ast.parse(source)
    parts = [normalize_node(node) for node in tree.body]
    encoded = json.dumps(
        parts, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def replace_in_function(source, name, old, new):
    if "." in name:
        cls, method = name.split(".", 1)
        cls_start = source.index(f"class {cls}:")
        start = source.index(f"    def {method}(", cls_start)
        candidates = [
            index for index in (
                source.find("\n    def ", start + 1),
                source.find("\ndef ", start + 1),
                source.find("\nclass ", start + 1),
            ) if index != -1]
        end = min(candidates) if candidates else len(source)
    else:
        start = source.index(f"def {name}(")
        next_start = source.find("\ndef ", start + 1)
        end = len(source) if next_start == -1 else next_start
    block = source[start:end]
    if old not in block:
        raise AssertionError(f"pattern not found in {name}: {old}")
    return source[:start] + block.replace(old, new, 1) + source[end:]


def sample_png():
    return np.zeros((8, 8, 3), dtype=np.int16)


def sample_dds():
    image = sample_png()
    image[0, 0, 0] = 1
    return image


def make_asset_root(base, orb_sidecar_bytes=11, testcard_sidecar_bytes=13):
    texture = base / "resources" / "texture"
    (texture / "misc").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (10, 20, 30)).save(texture / "orb.png")
    Image.new("RGB", (6, 4), (40, 50, 60)).save(
        texture / "misc" / "testcard.png")
    if orb_sidecar_bytes is not None:
        (texture / "orb.dds").write_bytes(b"o" * orb_sidecar_bytes)
    if testcard_sidecar_bytes is not None:
        (texture / "misc" / "testcard.dds").write_bytes(
            b"t" * testcard_sidecar_bytes)
    return base


def default_pool_results(fifo=False):
    results = {
        "png": (sample_png(), PNG_LOG),
        "dds": (sample_dds(), DDS_LOG),
        "fallback_missing": FALLBACK_MISSING_LOG,
        "fallback_real": FALLBACK_REAL_LOG,
        "dds_mip_normal": MIP_NORMAL_LOG,
        "dds_mip_rejected": MIP_REJECTED_LOG,
    }
    for name in EXPECTED_FORMAT_NAMES:
        results["dds_format:" + name] = FORMAT_LOGS[name]
    if fifo:
        results["fifo"] = (0, FIFO_OK_LOG)
    return results


def fallback_log(path="missing_asset.png", id_=4, width=4, height=4,
                 fallback=1):
    return (
        f"TEXTURE_PROBE: path={path} id={id_} width={width} height={height} "
        f"mips=1 format=0x83f1 fallback={fallback}\n")


def mip_log(declared=3, generated=1, max_level=2, hint="0x0", loaded=True):
    text = (
        f"DDS_MIPS: id=4 declared={declared} generated={generated} "
        f"maxLevel={max_level} hint={hint}\n")
    if loaded:
        text += "DDS: loaded orb.dds\n"
    return text


class FakePool:
    def __init__(self, events=None, results=None, close_error=None,
                 submit_error=None):
        self.events = [] if events is None else events
        self.results = (
            default_pool_results() if results is None else results)
        self.close_error = close_error
        self.submit_error = submit_error
        self.submissions = []
        self.submitted = {}
        self.result_keys = []
        self.closed = []

    def submit(self, key, function, *args, **kwargs):
        if key in self.submitted:
            raise ValueError(f"duplicate scenario key: {key}")
        if key == self.submit_error:
            self.events.append(("submit-error", key))
            raise RuntimeError("injected submit failure")
        self.submissions.append((key, function, args, kwargs))
        self.submitted[key] = (function, args, kwargs)
        self.events.append(("submit", key))

    def result(self, key):
        if key not in self.submitted:
            raise KeyError(f"unknown scenario key: {key}")
        self.result_keys.append(key)
        self.events.append(("result", key))
        if key not in self.results:
            raise KeyError(f"missing fake result: {key}")
        value = self.results[key]
        if isinstance(value, BaseException):
            raise value
        return value

    def close(self, cancel=False):
        self.closed.append(cancel)
        self.events.append(("close", cancel))
        if self.close_error is not None:
            raise self.close_error


def failing_tempdir_patch(error):
    real = tempfile.TemporaryDirectory

    class FailingTemporaryDirectory:
        def __init__(self, *args, **kwargs):
            self._inner = real(*args, **kwargs)

        def __enter__(self):
            return self._inner.__enter__()

        def __exit__(self, exc_type, exc, traceback):
            self._inner.__exit__(exc_type, exc, traceback)
            raise error

    return mock.patch.object(
        check.tempfile, "TemporaryDirectory", FailingTemporaryDirectory)


class TextureHelperTests(unittest.TestCase):
    def test_compare_metrics_and_latest(self):
        reference = np.zeros((4, 4, 3), dtype=np.int16)
        variant = reference.copy()
        variant[0, 0, 0] = 1
        variant[1, 1, 1] = 40
        metrics = check.compare(reference, variant)
        delta = np.abs(reference - variant)
        mse = float((delta.astype(np.float64) ** 2).mean())
        self.assertAlmostEqual(
            metrics["psnr"], 10.0 * math.log10((255.0 ** 2) / mse))
        self.assertAlmostEqual(metrics["mean"], float(delta.mean()))
        self.assertEqual(metrics["max"], 40)
        self.assertIsInstance(metrics["max"], int)
        self.assertAlmostEqual(
            metrics["outlier"],
            float((delta.max(axis=2) > check.OUTLIER_DELTA).mean()))
        self.assertAlmostEqual(
            metrics["changed"],
            float((delta.max(axis=2) > 0).mean()))
        identical = check.compare(reference, reference.copy())
        self.assertEqual(identical, {
            "psnr": float("inf"),
            "mean": 0.0,
            "max": 0,
            "outlier": 0.0,
            "changed": 0.0,
        })
        self.assertIsInstance(identical["psnr"], float)
        shot = Path("/tmp/shot.png")
        with mock.patch.object(
                check.audit, "newest_shot", return_value=shot) as newest:
            self.assertEqual(check.latest(Path("/tmp/png")), shot)
            newest.assert_called_once_with(Path("/tmp/png"))
        with mock.patch.object(check.audit, "newest_shot", return_value=None):
            with self.assertRaisesRegex(
                    RuntimeError, "png produced no screenshot"):
                check.latest(Path("/tmp/png"))

    def test_capture_exact_env_args_pixels_cleanup_and_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            out = base / "out"
            out.mkdir()
            shootdir = out / "png"
            shootdir.mkdir()
            (shootdir / "stale.png").write_bytes(b"stale")
            (shootdir / "notes.txt").write_text("keep", encoding="utf-8")
            shot = base / "shot.png"
            rgb = np.zeros((6, 10, 3), dtype=np.uint8)
            rgb[..., 0] = 11
            rgb[..., 1] = 22
            rgb[..., 2] = 33
            Image.fromarray(rgb, "RGB").save(shot)
            log = "\x1b[32mENGINE LOG\x1b[0m\n"
            ambient = {
                "GX_SCRIPT_STATE": "/ambient/state.json",
                "GX_RUN_TESTS": "1",
                "GX_SKIP_TESTS": "0",
                "GX_RAW_OUTPUT": "1",
                "GX_TEXTURE_PROBE": "/ambient/probe.dds",
                "GX_NO_TEXTURE_DDS": "1",
                "GX_T_DDS_FORMAT_TRACE": "1",
                "GX_T_PNG_AMBIENT": "1",
                "GX_DOCK_DISABLE": "1",
                "GX_MATERIAL_DEBUG_MODE": "baseColorMap",
                "GX_PASS_DUMP": "/ambient/pass.dump",
            }
            calls = []
            with mock.patch.dict(os.environ, ambient, clear=True):
                before = dict(os.environ)
                with mock.patch.object(
                        check.audit, "run_scene",
                        side_effect=lambda *args, **kwargs: (
                            calls.append((args, kwargs)) or
                            SimpleNamespace(stdout=log, returncode=0))):
                    with mock.patch.object(
                            check.audit, "newest_shot",
                            return_value=shot) as newest:
                        for tag, no_dds in (("png", True), ("dds", False)):
                            with self.subTest(tag=tag):
                                pixels, text = check.capture(
                                    out, tag, no_dds)
                                self.assertEqual(pixels.dtype, np.int16)
                                self.assertTrue(np.array_equal(
                                    pixels, rgb.astype(np.int16)))
                                self.assertEqual(text, "ENGINE LOG\n")
                                self.assertEqual(
                                    newest.call_args_list[-1],
                                    mock.call(out / tag))
                self.assertEqual(dict(os.environ), before)
            self.assertFalse((shootdir / "stale.png").exists())
            self.assertEqual(
                (shootdir / "notes.txt").read_text(encoding="utf-8"), "keep")
            self.assertEqual(len(calls), 2)
            for index, (tag, no_dds) in enumerate(
                    (("png", True), ("dds", False))):
                with self.subTest(tag=tag):
                    args, kwargs = calls[index]
                    self.assertEqual(len(args), 2)
                    self.assertEqual(args[0], check.SCENE)
                    env = args[1]
                    self.assertIsInstance(env, check.audit.SceneEnvironment)
                    expected_env = {
                        "GX_GFX_PRESET_LOAD": check.PRESET,
                        "GX_NO_TEXTURE_DDS": "1" if no_dds else "0",
                        "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
                        "GX_T_TAA": "0",
                        "GX_T_SSR": "0",
                        "GX_T_BLOOM": "0",
                        "GX_T_SSAO": "0",
                        "GX_T_PARTICLES": "0",
                        "GX_T_HUD": "0",
                        "GX_SCRIPT_STATE": "0",
                        "GX_SKIP_TESTS": "1",
                    }
                    for key, value in expected_env.items():
                        self.assertEqual(env[key], value, key)
                    for key in ambient:
                        if key in expected_env:
                            continue
                        self.assertNotIn(key, env, key)
                    self.assertEqual(kwargs, {
                        "width": check.WIDTH,
                        "height": check.HEIGHT,
                        "frames": check.FRAME + 20,
                        "shot_frame": check.FRAME,
                        "screenshot_dir": out / tag,
                        "timeout": 120,
                        "check": True,
                        "extra_args": ("--showcase-minimal",),
                    })
            with mock.patch.object(
                    check.audit, "run_scene",
                    return_value=SimpleNamespace(stdout=log, returncode=0)):
                with mock.patch.object(
                        check.audit, "newest_shot", return_value=None):
                    with self.assertRaisesRegex(
                            RuntimeError, "png produced no screenshot"):
                        check.capture(out, "png", True)

    def test_probe_env_and_run_wrappers(self):
        with tempfile.TemporaryDirectory() as temporary:
            probe = Path(temporary) / "orb.dds"
            ambient = {
                "GX_T_DDS_FORMAT_TRACE": "0",
                "GX_T_DDS_MIP_FAIL": "0",
                "GX_TEXTURE_PROBE": "/ambient/probe.dds",
                "GX_NO_TEXTURE_DDS": "1",
                "GX_RUN_TESTS": "1",
                "GX_RAW_OUTPUT": "1",
                "GX_SCRIPT_STATE": "/ambient/state.json",
                "GX_SKIP_TESTS": "0",
                "GX_MATERIAL_DEBUG_MODE": "baseColorMap",
                "GX_DOCK_DISABLE": "1",
                "GX_SSR_BOUNCES": "3",
                "GX_REFLECTION_DEBUG": "1",
                "GX_PASS_DUMP": "/ambient/pass.dump",
            }
            dt = "%.12f" % (1.0 / 60.0)
            with mock.patch.dict(os.environ, ambient, clear=True):
                before = dict(os.environ)
                environment = check.probe_env(
                    probe, {"GX_T_DDS_MIP_FAIL": "1"})
                self.assertIsInstance(
                    environment, check.audit.SceneEnvironment)
                self.assertEqual(
                    environment["GX_TEXTURE_PROBE"], str(probe))
                self.assertEqual(environment["GX_FIXED_DT"], dt)
                self.assertEqual(environment["GX_T_DDS_MIP_FAIL"], "1")
                self.assertNotIn("GX_T_DDS_FORMAT_TRACE", environment)
                self.assertNotIn("GX_NO_TEXTURE_DDS", environment)
                self.assertNotIn("GX_RUN_TESTS", environment)
                self.assertNotIn("GX_RAW_OUTPUT", environment)
                self.assertNotIn("GX_MATERIAL_DEBUG_MODE", environment)
                self.assertNotIn("GX_DOCK_DISABLE", environment)
                self.assertNotIn("GX_SSR_BOUNCES", environment)
                self.assertNotIn("GX_REFLECTION_DEBUG", environment)
                self.assertNotIn("GX_PASS_DUMP", environment)
                self.assertEqual(environment["GX_SCRIPT_STATE"], "0")
                self.assertEqual(environment["GX_SKIP_TESTS"], "1")
                plain = check.probe_env(probe)
                self.assertNotIn("GX_T_DDS_FORMAT_TRACE", plain)
                self.assertNotIn("GX_T_DDS_MIP_FAIL", plain)
                with_none = check.probe_env(
                    probe, {"GX_T_DDS_MIP_FAIL": None})
                self.assertNotIn("GX_T_DDS_MIP_FAIL", with_none)

                def run_wrapper(function, kwargs, returncode=0):
                    with mock.patch.object(
                            check.audit, "run_scene",
                            return_value=SimpleNamespace(
                                stdout="\x1b[32mPROBE LOG\x1b[0m\n",
                                returncode=returncode)) as scene:
                        result = function()
                        scene.assert_called_once()
                        args, actual_kwargs = scene.call_args
                        self.assertEqual(len(args), 2)
                        self.assertEqual(args[0], "--showcase")
                        env = args[1]
                        self.assertIsInstance(
                            env, check.audit.SceneEnvironment)
                        self.assertEqual(
                            env["GX_TEXTURE_PROBE"], str(probe))
                        self.assertEqual(env["GX_FIXED_DT"], dt)
                        self.assertEqual(env["GX_SCRIPT_STATE"], "0")
                        self.assertEqual(env["GX_SKIP_TESTS"], "1")
                        self.assertNotIn("GX_NO_TEXTURE_DDS", env)
                        self.assertNotIn("GX_RUN_TESTS", env)
                        self.assertNotIn("GX_RAW_OUTPUT", env)
                        self.assertNotIn(
                            "GX_MATERIAL_DEBUG_MODE", env)
                        self.assertNotIn("GX_DOCK_DISABLE", env)
                        self.assertNotIn("GX_SSR_BOUNCES", env)
                        self.assertNotIn("GX_REFLECTION_DEBUG", env)
                        self.assertNotIn("GX_PASS_DUMP", env)
                        self.assertEqual(actual_kwargs, kwargs)
                        return result, env

                result, environment = run_wrapper(
                    lambda: check.fallback_run(probe), {
                        "width": 320, "height": 240, "frames": 2,
                        "shot_frame": 1, "timeout": 30, "check": True,
                    })
                self.assertEqual(result, "PROBE LOG\n")
                self.assertNotIn("GX_T_DDS_FORMAT_TRACE", environment)
                self.assertNotIn("GX_T_DDS_MIP_FAIL", environment)
                result, environment = run_wrapper(
                    lambda: check.dds_mip_run(probe, {}), {
                        "width": 64, "height": 64, "frames": 2,
                        "shot_frame": 1, "timeout": 30, "check": False,
                    })
                self.assertEqual(result, "PROBE LOG\n")
                self.assertNotIn("GX_T_DDS_FORMAT_TRACE", environment)
                self.assertNotIn("GX_T_DDS_MIP_FAIL", environment)
                result, environment = run_wrapper(
                    lambda: check.dds_mip_run(
                        probe, {"GX_T_DDS_MIP_FAIL": "1"}), {
                        "width": 64, "height": 64, "frames": 2,
                        "shot_frame": 1, "timeout": 30, "check": False,
                    })
                self.assertEqual(result, "PROBE LOG\n")
                self.assertEqual(environment["GX_T_DDS_MIP_FAIL"], "1")
                self.assertNotIn("GX_T_DDS_FORMAT_TRACE", environment)
                result, environment = run_wrapper(
                    lambda: check.dds_format_run(probe), {
                        "width": 64, "height": 64, "frames": 2,
                        "shot_frame": 1, "timeout": 30, "check": False,
                    })
                self.assertEqual(result, "PROBE LOG\n")
                self.assertEqual(
                    environment["GX_T_DDS_FORMAT_TRACE"], "1")
                self.assertNotIn("GX_T_DDS_MIP_FAIL", environment)
                result, environment = run_wrapper(
                    lambda: check.fifo_run(probe), {
                        "width": 320, "height": 240, "frames": 2,
                        "shot_frame": 1, "timeout": 30, "check": False,
                    }, returncode=3)
                self.assertEqual(result, (3, "PROBE LOG\n"))
                self.assertNotIn("GX_T_DDS_FORMAT_TRACE", environment)
                self.assertNotIn("GX_T_DDS_MIP_FAIL", environment)
                self.assertEqual(dict(os.environ), before)

    def test_dds_fixture_files_match_base_layout(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mip = check.dds_mip_file(root)
            self.assertEqual(mip, root / "odd.dds")
            data = mip.read_bytes()
            size, digest = EXPECTED_FIXTURE_DIGESTS["odd.dds"]
            self.assertEqual(len(data), size)
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            self.assertEqual(data[0:4], b"DDS ")
            self.assertEqual(struct.unpack_from("<I", data, 4)[0], 124)
            self.assertEqual(struct.unpack_from("<I", data, 8)[0], 0x00081007)
            self.assertEqual(struct.unpack_from("<I", data, 12)[0], 5)
            self.assertEqual(struct.unpack_from("<I", data, 16)[0], 7)
            self.assertEqual(struct.unpack_from("<I", data, 28)[0], 1)
            self.assertEqual(struct.unpack_from("<I", data, 76)[0], 32)
            self.assertEqual(struct.unpack_from("<I", data, 80)[0], 0x4)
            self.assertEqual(data[84:88], b"DXT1")
            self.assertEqual(struct.unpack_from("<I", data, 108)[0], 0x1000)
            self.assertEqual(data[128:], bytes([0xFF] * 32))
            cases = check.dds_format_cases(root)
            self.assertEqual(
                tuple(name for name, _path, _expected in cases),
                EXPECTED_FORMAT_NAMES)
            self.assertEqual(
                tuple(expected for _name, _path, expected in cases),
                EXPECTED_FORMAT_VALUES)
            self.assertEqual(
                len({path.parent for _name, path, _expected in cases}),
                1)
            for name, path, _expected in cases:
                with self.subTest(name=name):
                    data = path.read_bytes()
                    size, digest = EXPECTED_FIXTURE_DIGESTS[name]
                    self.assertEqual(len(data), size)
                    self.assertEqual(
                        hashlib.sha256(data).hexdigest(), digest)
                    self.assertEqual(data[0:4], b"DDS ")
                    self.assertEqual(
                        struct.unpack_from("<I", data, 12)[0], 4)
                    self.assertEqual(
                        struct.unpack_from("<I", data, 16)[0], 4)
                    self.assertEqual(
                        struct.unpack_from("<I", data, 28)[0], 1)
                    self.assertEqual(
                        struct.unpack_from("<I", data, 76)[0], 32)
                    self.assertEqual(
                        struct.unpack_from("<I", data, 80)[0], 0x4)
                    self.assertEqual(
                        struct.unpack_from("<I", data, 108)[0], 0x1000)
            bc1 = dict(
                (name, path) for name, path, _expected in cases)
            data = bc1["bc1-legacy.dds"].read_bytes()
            self.assertEqual(data[84:88], b"DXT1")
            self.assertEqual(struct.unpack_from("<I", data, 20)[0], 8)
            self.assertEqual(data[128:], b"\0" * 8)
            data = bc1["bc3-legacy.dds"].read_bytes()
            self.assertEqual(data[84:88], b"DXT5")
            self.assertEqual(struct.unpack_from("<I", data, 20)[0], 16)
            self.assertEqual(data[128:], b"\0" * 16)
            data = bc1["bc3-dx10.dds"].read_bytes()
            self.assertEqual(data[84:88], b"DX10")
            self.assertEqual(
                struct.unpack_from("<IIIII", data, 128),
                (77, 3, 0, 1, 0))
            self.assertEqual(data[148:], b"\0" * 16)
            data = bc1["bc3-srgb.dds"].read_bytes()
            self.assertEqual(data[84:88], b"DX10")
            self.assertEqual(
                struct.unpack_from("<IIIII", data, 128),
                (78, 3, 0, 1, 0))
            self.assertEqual(data[148:], b"\0" * 16)

    def test_probe_parsers_and_logs(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary)
            missing = (
                "lead\nTEXTURE_PROBE: path=/tmp/missing.png id=9 width=4 "
                "height=4 mips=1 format=0x83f1 fallback=1\ntail\n")
            real = (
                "TEXTURE_PROBE: path=/a/b/orb.png id=10 width=64 height=32 "
                "mips=6 format=0x8c4f fallback=0\n")
            parsed = check.fallback_probe(out, missing, real)
            self.assertEqual(parsed, {
                "missing_id": 9,
                "missing_size": [4, 4],
                "missing_fallback": 1,
                "real_id": 10,
                "real_fallback": 0,
            })
            self.assertEqual(
                (out / "fallback_missing.log").read_text(encoding="utf-8"), missing)
            self.assertEqual(
                (out / "fallback_real.log").read_text(encoding="utf-8"), real)
            for missing_text, real_text in (
                    ("no line", real), (missing, "no line")):
                with self.subTest(
                        missing=missing_text[:10], real=real_text[:10]):
                    with self.assertRaisesRegex(
                            RuntimeError,
                            "texture fallback probe did not report"):
                        check.fallback_probe(out, missing_text, real_text)
                    self.assertEqual(
                        (out / "fallback_missing.log").read_text(encoding="utf-8"),
                        missing_text)
                    self.assertEqual(
                        (out / "fallback_real.log").read_text(encoding="utf-8"),
                        real_text)
            normal = (
                "DDS_MIPS: id=7 declared=3 generated=1 maxLevel=-1 "
                "hint=0x1a\nDDS: loaded odd.dds\n")
            rejected = (
                "DDS_MIPS: id=7 declared=1 generated=0 maxLevel=0 "
                "hint=0x0\n")
            parsed = check.dds_mip_probe(out, normal, rejected)
            self.assertEqual(parsed, {
                "declared": 3,
                "generated": 1,
                "max_level": -1,
                "hint": 0x1A,
                "rejected_declared": 1,
                "rejected_generated": 0,
                "rejected_max_level": 0,
                "loaded": True,
            })
            self.assertEqual(
                (out / "dds_mip_normal.log").read_text(encoding="utf-8"), normal)
            self.assertEqual(
                (out / "dds_mip_rejected.log").read_text(encoding="utf-8"), rejected)
            unloaded = check.dds_mip_probe(
                out, "DDS_MIPS: id=1 declared=3 generated=1 maxLevel=2 "
                "hint=0x0\n", rejected)
            self.assertFalse(unloaded["loaded"])
            for normal_text, rejected_text in (
                    ("no line", rejected), (normal, "no line")):
                with self.subTest(normal=normal_text[:10]):
                    with self.assertRaisesRegex(
                            RuntimeError, "DDS mip probe did not report"):
                        check.dds_mip_probe(
                            out, normal_text, rejected_text)
                    self.assertEqual(
                        (out / "dds_mip_normal.log").read_text(encoding="utf-8"),
                        normal_text)
                    self.assertEqual(
                        (out / "dds_mip_rejected.log").read_text(encoding="utf-8"),
                        rejected_text)
            fifo = check.fifo_sidecar(
                out, (0, "TEXTURE_PROBE: id=1 width=4\n"))
            self.assertEqual(fifo, {"probe": True, "dds_loaded": False})
            self.assertEqual(
                (out / "fifo_sidecar.log").read_text(encoding="utf-8"),
                "TEXTURE_PROBE: id=1 width=4\n")
            fifo = check.fifo_sidecar(
                out, (0, "TEXTURE_PROBE: id=1\nDDS: loaded orb.dds\n"))
            self.assertEqual(fifo, {"probe": True, "dds_loaded": True})
            with self.assertRaisesRegex(
                    RuntimeError, "FIFO sidecar probe exited 7"):
                check.fifo_sidecar(out, (7, "TEXTURE_PROBE: id=1\n"))
            self.assertEqual(
                (out / "fifo_sidecar.log").read_text(encoding="utf-8"),
                "TEXTURE_PROBE: id=1\n")
            with self.assertRaisesRegex(
                    RuntimeError,
                    "FIFO sidecar probe did not report a texture"):
                check.fifo_sidecar(out, (0, "no probe\n"))
            self.assertEqual(
                (out / "fifo_sidecar.log").read_text(encoding="utf-8"), "no probe\n")
            with mock.patch.object(
                    check, "os",
                    SimpleNamespace(name="posix", mkfifo=lambda: None)):
                self.assertTrue(check.fifo_available())
            with mock.patch.object(
                    check, "os", SimpleNamespace(name="posix")):
                self.assertFalse(check.fifo_available())
            with mock.patch.object(
                    check, "os",
                    SimpleNamespace(name="nt", mkfifo=lambda: None)):
                self.assertFalse(check.fifo_available())

    def test_dds_format_probe_order_and_failure_precedence(self):
        cases = (
            ("a.dds", Path("/a.dds"), 0x83F1),
            ("b.dds", Path("/b.dds"), 0x8C4F),
        )
        logs = {
            "a.dds": "lead DDS_FORMAT: fourCC=0x1 dxgi=1 internal=0x83f1\n",
            "b.dds": "DDS_FORMAT: fourCC=0x2 dxgi=78 internal=0x8c4f\n",
        }
        requested = []

        def fetch_success(name):
            requested.append(name)
            return logs[name]

        found = check.dds_format_probe(cases, fetch_success)
        self.assertEqual(found, {"a.dds": 0x83F1, "b.dds": 0x8C4F})
        self.assertEqual(list(found), ["a.dds", "b.dds"])
        self.assertEqual(requested, ["a.dds", "b.dds"])

        for label, bad_log, expected in (
                ("missing", "no trace", "DDS format trace missing for a.dds"),
                ("wrong", logs["a.dds"].replace(
                    "0x83f1", "0x83f3"),
                 "a.dds: internal 0x83f3 != 0x83f1")):
            with self.subTest(label=label):
                requested = []

                def fetch(name, bad_log=bad_log):
                    requested.append(name)
                    return bad_log if name == "a.dds" else logs[name]

                with self.assertRaisesRegex(
                        RuntimeError, expected):
                    check.dds_format_probe(cases, fetch)
                self.assertEqual(requested, ["a.dds"])
        requested = []

        def fetch_b_error(name):
            requested.append(name)
            if name == "b.dds":
                raise RuntimeError("later fetch failure")
            return logs[name]

        with self.assertRaisesRegex(RuntimeError, "later fetch failure"):
            check.dds_format_probe(cases, fetch_b_error)
        self.assertEqual(requested, ["a.dds", "b.dds"])
        requested = []

        def fetch_later_bad(name):
            requested.append(name)
            if name == "b.dds":
                return logs["b.dds"].replace("0x8c4f", "0x83f3")
            return logs[name]

        with self.assertRaisesRegex(
                RuntimeError, "b.dds: internal 0x83f3 != 0x8c4f"):
            check.dds_format_probe(cases, fetch_later_bad)
        self.assertEqual(requested, ["a.dds", "b.dds"])


class TexturePoolTests(unittest.TestCase):
    def test_scenario_pool_runs_independent_tasks_concurrently(self):
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        active = 0
        peak = 0
        calls = {}

        def fake(tag, **kwargs):
            nonlocal active, peak
            calls[tag] = kwargs
            with lock:
                active += 1
                peak = max(peak, active)
            barrier.wait(timeout=5)
            with lock:
                active -= 1
            return f"result:{tag}"

        with check.ScenarioPool(jobs=2) as pool:
            pool.submit("first", fake, "first")
            pool.submit("second", fake, "second", frames=12)
            self.assertEqual(pool.result("second"), "result:second")
            self.assertEqual(pool.result("first"), "result:first")
        self.assertEqual(peak, 2)
        self.assertEqual(calls, {
            "first": {},
            "second": {"frames": 12},
        })

    def test_scenario_pool_close_cancels_only_on_error(self):
        with mock.patch.object(check, "ThreadPoolExecutor") as executor_class:
            pool = check.ScenarioPool(jobs=1)
            executor = executor_class.return_value
            self.assertFalse(pool.__exit__(None, None, None))
            executor.shutdown.assert_called_once_with(
                wait=True, cancel_futures=False)
            pool.close()
            self.assertEqual(executor.shutdown.call_count, 1)
        with mock.patch.object(check, "ThreadPoolExecutor") as executor_class:
            pool = check.ScenarioPool(jobs=1)
            executor = executor_class.return_value
            self.assertFalse(
                pool.__exit__(RuntimeError, RuntimeError("boom"), None))
            executor.shutdown.assert_called_once_with(
                wait=True, cancel_futures=True)

    def test_scenario_pool_close_drains_workers_on_interrupt(self):
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def work():
            started.set()
            release.wait(5)
            finished.set()

        class Wrapped:
            def __init__(self, **kwargs):
                self.real = RealThreadPoolExecutor(**kwargs)
                self.calls = []

            def submit(self, *args, **kwargs):
                return self.real.submit(*args, **kwargs)

            def shutdown(self, wait=True, cancel_futures=False):
                self.calls.append((wait, cancel_futures))
                if len(self.calls) == 1:
                    raise KeyboardInterrupt("shutdown interrupt")
                return self.real.shutdown(
                    wait=wait, cancel_futures=cancel_futures)

        created = []

        def factory(**kwargs):
            wrapped = Wrapped(**kwargs)
            created.append(wrapped)
            return wrapped

        with mock.patch.object(
                check, "ThreadPoolExecutor", side_effect=factory):
            pool = check.ScenarioPool(jobs=1)
            pool.submit("work", work)
            self.assertTrue(started.wait(5))
            timer = threading.Timer(0.05, release.set)
            timer.start()
            try:
                with self.assertRaisesRegex(
                        KeyboardInterrupt, "shutdown interrupt"):
                    pool.close()
            finally:
                release.set()
                timer.cancel()
        self.assertTrue(finished.is_set())
        self.assertEqual(
            created[0].calls, [(True, False), (True, True)])
        self.assertIsNone(pool._executor)

    def test_scenario_pool_default_jobs_and_key_validation(self):
        with mock.patch.object(
                check, "ThreadPoolExecutor") as executor_class:
            default_pool = check.ScenarioPool()
            executor_class.assert_called_once_with(max_workers=4)
            self.assertEqual(default_pool.jobs, 4)
            default_pool.close()
            executor_class.return_value.shutdown.assert_called_once_with(
                wait=True, cancel_futures=False)
        with mock.patch.object(
                check, "ThreadPoolExecutor") as executor_class:
            explicit_pool = check.ScenarioPool(jobs=3)
            executor_class.assert_called_once_with(max_workers=3)
            self.assertEqual(explicit_pool.jobs, 3)
            explicit_pool.close()
        with mock.patch.object(
                check, "ThreadPoolExecutor") as executor_class:
            clamped_pool = check.ScenarioPool(jobs=0)
            executor_class.assert_called_once_with(max_workers=1)
            self.assertEqual(clamped_pool.jobs, 1)
            clamped_pool.close()
        pool = check.ScenarioPool()
        try:
            self.assertEqual(pool.jobs, 4)
            pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                    ValueError, "duplicate scenario key: same"):
                pool.submit("same", lambda: "ok")
            with self.assertRaisesRegex(
                    KeyError, "unknown scenario key"):
                pool.result("missing")
            self.assertEqual(pool.result("same"), "ok")
        finally:
            pool.close()


class TextureEnvironmentTests(unittest.TestCase):
    def test_scenario_environment_strips_ambient_hooks(self):
        ambient = {
            "GX_SETTINGS_PATH": "/ambient/settings.json",
            "DISPLAY": ":1",
        }
        for index, key in enumerate(
                AMBIENT_PREFIX_HOOKS + check.SCENARIO_HOOK_KEYS):
            ambient[key] = (
                "0" if key == "GX_LOG_CONSOLE"
                else f"/ambient/hook-{index}")
        ambient["GX_RUN_TESTS"] = "1"
        ambient["GX_SKIP_TESTS"] = "0"
        ambient["GX_PASS_DUMP"] = "/ambient/pass.dump"
        ambient["GX_TEXTURE_PROBE"] = "/ambient/probe.dds"
        raw = dict(ambient)
        check.strip_scenario_hooks(raw)
        for key in list(raw):
            if key in check.SCENARIO_HOOK_KEYS:
                self.fail(f"hook key survived direct strip: {key}")
            if key.startswith(check.SCENARIO_HOOK_PREFIXES):
                self.fail(f"hook prefix survived direct strip: {key}")
            if key.startswith("GX_") and key.endswith("_DUMP"):
                self.fail(f"dump suffix survived direct strip: {key}")
        self.assertIn("GX_T_AMBIENT_HOOK", raw)
        self.assertIn("GX_T_DDS_FORMAT_TRACE", raw)
        self.assertIn("GX_T_DDS_MIP_FAIL", raw)
        self.assertEqual(
            raw["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertEqual(raw["GX_SKIP_TESTS"], "0")
        for key in (
                "GX_RUN_TESTS", "GX_SCRIPT_STATE", "GX_SCRIPT_DIR",
                "GX_TEXTURE_PROBE", "GX_TEXTURE_AMBIENT",
                "GX_NO_TEXTURE_DDS", "GX_MATERIAL_DEBUG_MODE",
                "GX_DOCK_DISABLE", "GX_REFLECTION_DEBUG",
                "GX_LOG_FILE", "GX_GLASS_AMBIENT"):
            self.assertNotIn(key, raw)
        overrides = {
            "GX_TEXTURE_PROBE": "/probe/orb.dds",
            "GX_NO_TEXTURE_DDS": "0",
            "GX_T_DDS_FORMAT_TRACE": "1",
            "GX_T_DDS_MIP_FAIL": "1",
            "GX_FIXED_DT": "0.0166666667",
            "GX_GFX_PRESET_LOAD": "/preset.json",
            "GX_SCRIPT_STATE": None,
        }
        with mock.patch.dict(os.environ, ambient, clear=True):
            before = dict(os.environ)
            environment = check.scenario_env(overrides)
            self.assertEqual(dict(os.environ), before)
        self.assertIsInstance(environment, check.audit.SceneEnvironment)
        for key in (*AMBIENT_PREFIX_HOOKS, *check.SCENARIO_HOOK_KEYS,
                    "GX_PASS_DUMP"):
            if key in overrides:
                continue
            self.assertNotIn(key, environment, key)
        for key, value in overrides.items():
            if key == "GX_SCRIPT_STATE":
                continue
            self.assertEqual(environment[key], value, key)
        self.assertEqual(environment["GX_SCRIPT_STATE"], "0")
        self.assertEqual(environment["GX_SKIP_TESTS"], "1")
        self.assertNotIn("GX_RUN_TESTS", environment)
        self.assertEqual(
            environment["GX_SETTINGS_PATH"], "/ambient/settings.json")
        self.assertEqual(environment["DISPLAY"], ":1")
        self.assertEqual(environment["GX_NO_SETTINGS_SAVE"], "1")
        self.assertEqual(environment["GX_UI_LEVEL"], "advanced")
        self.assertEqual(environment["GX_EDITOR_DEFAULT_SCENE"], "0")
        self.assertEqual(environment["GX_AUDIT_WINDOW"], "hidden")
        self.assertEqual(environment["TZ"], "UTC")
        self.assertEqual(environment["LC_ALL"], "C")
        self.assertEqual(environment["LANG"], "C")
        with mock.patch.dict(
                os.environ, ambient, clear=True):
            before = dict(os.environ)
            plain = check.scenario_env()
            self.assertEqual(dict(os.environ), before)
        self.assertEqual(plain["GX_SCRIPT_STATE"], "0")
        self.assertEqual(plain["GX_SKIP_TESTS"], "1")
        for key in (
                "GX_TEXTURE_PROBE", "GX_NO_TEXTURE_DDS",
                "GX_T_DDS_FORMAT_TRACE", "GX_T_DDS_MIP_FAIL",
                "GX_RUN_TESTS", "GX_PASS_DUMP"):
            self.assertNotIn(key, plain)


class TextureChecksTests(unittest.TestCase):
    def invoke_checks(self, *, fifo=False, mutate_results=None,
                      close_error=None, submit_error=None,
                      compare_result=None, orb_sidecar_bytes=11,
                      testcard_sidecar_bytes=13, extra_patches=None,
                      pool_factory=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        out = base / "out"
        out.mkdir()
        root = make_asset_root(
            base / "root", orb_sidecar_bytes, testcard_sidecar_bytes)
        results = default_pool_results(fifo)
        if mutate_results is not None:
            replacement = mutate_results(results)
            if replacement is not None:
                results = replacement
        events = []
        factory = FakePool if pool_factory is None else pool_factory
        pool = factory(
            events, results, close_error=close_error,
            submit_error=submit_error)
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(check.audit, "ROOT", root))
            stack.enter_context(
                mock.patch.object(
                    check, "fifo_available", return_value=fifo))
            stack.enter_context(
                mock.patch.object(check, "ScenarioPool", return_value=pool))
            if compare_result is not None:
                stack.enter_context(
                    mock.patch.object(
                        check, "compare", return_value=compare_result))
            for patch in extra_patches or ():
                stack.enter_context(patch)
            with contextlib.redirect_stdout(stdout):
                with contextlib.redirect_stderr(stderr):
                    try:
                        code = check.checks(out)
                        error = None
                    except BaseException as exc:
                        code = None
                        error = exc
        return SimpleNamespace(
            code=code, error=error, stdout=stdout.getvalue(),
            stderr=stderr.getvalue(), out=out, root=root, pool=pool,
            events=events, results=results, base=base)

    def assert_no_temp_dirs(self, out):
        names = {path.name for path in out.iterdir()}
        for prefix in (
                "texture-fallback-", "dds-mip-", "dds-format-",
                "fifo-sidecar-"):
            self.assertFalse(
                any(name.startswith(prefix) for name in names),
                names)

    def assert_success(self, result, fifo):
        self.assertIsNone(result.error)
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stderr, "")
        expected_keys = [
            "png", "dds", "fallback_missing", "fallback_real",
            "dds_mip_normal", "dds_mip_rejected",
            *["dds_format:" + name for name in EXPECTED_FORMAT_NAMES],
        ]
        if fifo:
            expected_keys.append("fifo")
        self.assertEqual(
            [submission[0] for submission in result.pool.submissions],
            expected_keys)
        self.assertEqual(result.pool.result_keys, expected_keys)
        labels = [event[0] for event in result.events]
        first_result = labels.index("result")
        self.assertTrue(
            all(label == "submit" for label in labels[:first_result]))
        self.assertTrue(all(
            label in ("result", "close")
            for label in labels[first_result:]))
        self.assertEqual(result.events[-1], ("close", False))
        self.assertEqual(result.pool.closed, [False])
        by_key = {
            submission[0]: submission
            for submission in result.pool.submissions}
        for key in expected_keys:
            self.assertEqual(by_key[key][3], {})
        self.assertIs(by_key["png"][1], check.capture)
        self.assertEqual(
            by_key["png"][2], (result.out, "png", True))
        self.assertIs(by_key["dds"][1], check.capture)
        self.assertEqual(
            by_key["dds"][2], (result.out, "dds", False))
        self.assertIs(by_key["fallback_missing"][1], check.fallback_run)
        missing = by_key["fallback_missing"][2][0]
        self.assertIsInstance(missing, Path)
        self.assertEqual(missing.name, "missing_asset.png")
        self.assertEqual(missing.parent.parent, result.out)
        self.assertTrue(
            missing.parent.name.startswith("texture-fallback-"))
        self.assertIs(by_key["fallback_real"][1], check.fallback_run)
        self.assertEqual(
            by_key["fallback_real"][2],
            (result.root / "resources" / "texture" / "orb.png",))
        self.assertIs(by_key["dds_mip_normal"][1], check.dds_mip_run)
        self.assertIs(
            by_key["dds_mip_rejected"][1], check.dds_mip_run)
        mip_normal = by_key["dds_mip_normal"][2]
        mip_rejected = by_key["dds_mip_rejected"][2]
        self.assertIs(mip_normal[0], mip_rejected[0])
        self.assertEqual(mip_normal[0].name, "odd.dds")
        self.assertEqual(mip_normal[0].parent.parent, result.out)
        self.assertTrue(mip_normal[0].parent.name.startswith("dds-mip-"))
        self.assertEqual(mip_normal[1], {})
        self.assertEqual(
            mip_rejected[1], {"GX_T_DDS_MIP_FAIL": "1"})
        format_paths = []
        for name in EXPECTED_FORMAT_NAMES:
            key = "dds_format:" + name
            self.assertIs(by_key[key][1], check.dds_format_run)
            args = by_key[key][2]
            self.assertEqual(len(args), 1)
            self.assertEqual(args[0].name, name)
            format_paths.append(args[0])
        self.assertEqual(
            len({path.parent for path in format_paths}), 1)
        self.assertEqual(format_paths[0].parent.parent, result.out)
        self.assertTrue(
            format_paths[0].parent.name.startswith("dds-format-"))
        if fifo:
            self.assertIs(by_key["fifo"][1], check.fifo_run)
            fifo_args = by_key["fifo"][2]
            self.assertEqual(len(fifo_args), 1)
            self.assertEqual(fifo_args[0].name, "orb.png")
            self.assertEqual(fifo_args[0].parent.parent, result.out)
            self.assertTrue(
                fifo_args[0].parent.name.startswith("fifo-sidecar-"))
        metrics = check.compare(sample_png(), sample_dds())
        self.assertAlmostEqual(metrics["changed"], 1.0 / 64.0)
        self.assertAlmostEqual(metrics["mean"], 1.0 / 192.0)
        self.assertEqual(metrics["max"], 1)
        self.assertEqual(metrics["outlier"], 0.0)
        report = {
            "frame": check.FRAME,
            "size": [check.WIDTH, check.HEIGHT],
            "metrics": metrics,
            "loaded": ["orb.dds", "testcard.dds"],
            "leaked": [],
            "sizes": {
                "orb.dds": {
                    "file_bytes": 11,
                    "raw_rgba8_bytes": 256,
                    "ratio": 11 / 256,
                },
                "testcard.dds": {
                    "file_bytes": 13,
                    "raw_rgba8_bytes": 96,
                    "ratio": 13 / 96,
                },
            },
            "dds_mips": {
                "declared": 3,
                "generated": 1,
                "max_level": 2,
                "hint": 0,
                "rejected_declared": 1,
                "rejected_generated": 0,
                "rejected_max_level": 0,
                "loaded": True,
            },
            "dds_formats": {
                name: expected
                for name, expected in zip(
                    EXPECTED_FORMAT_NAMES, EXPECTED_FORMAT_VALUES)
            },
            "fallback": {
                "missing_id": 4,
                "missing_size": [4, 4],
                "missing_fallback": 1,
                "real_id": 4,
                "real_fallback": 0,
            },
            "fifo_sidecar": (
                {"probe": True, "dds_loaded": False} if fifo else None),
        }
        report_text = (result.out / "report.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(report_text), report)
        self.assertEqual(
            report_text,
            json.dumps(report, indent=2, sort_keys=True) + "\n")
        self.assertEqual(
            (result.out / "fallback_missing.log").read_text(
                encoding="utf-8"),
            FALLBACK_MISSING_LOG)
        self.assertEqual(
            (result.out / "fallback_real.log").read_text(
                encoding="utf-8"),
            FALLBACK_REAL_LOG)
        self.assertEqual(
            (result.out / "dds_mip_normal.log").read_text(
                encoding="utf-8"),
            MIP_NORMAL_LOG)
        self.assertEqual(
            (result.out / "dds_mip_rejected.log").read_text(encoding="utf-8"),
            MIP_REJECTED_LOG)
        expected_output = (
            f"TEXTURE_ASSETS: frame={check.FRAME} "
            f"{check.WIDTH}x{check.HEIGHT}\n"
            f"  image: PSNR {metrics['psnr']:.2f} dB "
            f"mean {metrics['mean']:.4f} max {metrics['max']} "
            f"outlier {metrics['outlier'] * 100.0:.6f}% "
            f"changed {metrics['changed'] * 100.0:.4f}%\n"
            "  orb.dds: 11 B vs RGBA8 256 B (0.04x)\n"
            "  testcard.dds: 13 B vs RGBA8 96 B (0.14x)\n"
            "  fallback: missing=4/4x4 flag=1 real=4 flag=0\n"
            "  DDS mips: declared=3 generated=1 maxLevel=2 hint=0x0 "
            "rejected=1/0/0\n"
            "DDS_FORMATS: bc1=0x83f1 bc3=0x83f3 dx10=0x83f3 srgb=0x8c4f\n"
        )
        expected_names = {
            "report.json", "fallback_missing.log", "fallback_real.log",
            "dds_mip_normal.log", "dds_mip_rejected.log",
        }
        if fifo:
            self.assertEqual(
                (result.out / "fifo_sidecar.log").read_text(encoding="utf-8"),
                FIFO_OK_LOG)
            expected_names.add("fifo_sidecar.log")
            expected_output += (
                "  FIFO sidecar: PNG probe survived, DDS loaded=False\n")
        expected_output += (
            "TEXTURE_ASSETS: PASS — sidecars load, image budget and VRAM "
            "hold\n")
        self.assertEqual(result.stdout, expected_output)
        self.assertEqual(
            {path.name for path in result.out.iterdir()},
            expected_names)
        self.assert_no_temp_dirs(result.out)

    def test_checks_success_without_fifo(self):
        result = self.invoke_checks(fifo=False)
        self.assert_success(result, fifo=False)
        self.assertFalse((result.out / "fifo_sidecar.log").exists())

    @unittest.skipUnless(
        hasattr(os, "mkfifo"), "FIFO probe requires POSIX mkfifo")
    def test_checks_success_with_fifo(self):
        result = self.invoke_checks(fifo=True)
        self.assert_success(result, fifo=True)

    def test_checks_metric_and_sidecar_failures(self):
        base_metrics = {
            "psnr": 60.0, "mean": 0.0, "max": 0, "outlier": 0.0,
            "changed": 0.0,
        }
        metric_cases = (
            ("psnr", {**base_metrics, "psnr": 51.99},
             "  FAIL PSNR 51.99 < 52.00\n"),
            ("mean", {**base_metrics, "mean": 0.0501},
             "  FAIL mean 0.0501 > 0.0500\n"),
            ("max", {**base_metrics, "max": 129},
             "  FAIL max 129 > 128\n"),
            ("outlier", {**base_metrics, "outlier": 0.0006},
             "  FAIL outlier 0.000600 > 0.000500\n"),
            ("changed", {**base_metrics, "changed": 0.0201},
             "  FAIL changed 0.0201 > 0.0200\n"),
        )
        for label, metrics, expected in metric_cases:
            with self.subTest(metric=label):
                result = self.invoke_checks(compare_result=metrics)
                self.assertIsNone(result.error)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.stderr, "")
                self.assertIn(expected, result.stdout)
                self.assertTrue(
                    result.stdout.endswith("TEXTURE_ASSETS: FAIL\n"))
                self.assertNotIn("TEXTURE_ASSETS: PASS", result.stdout)
                self.assertEqual(result.pool.closed, [False])
                report = json.loads(
                    (result.out / "report.json").read_text(encoding="utf-8"))
                self.assertEqual(report["metrics"], metrics)
                self.assert_no_temp_dirs(result.out)
        sidecar_cases = (
            ("missing_one", "dds",
             (sample_dds(), "orb.dds only\n"),
             "  FAIL sidecars not loaded: testcard.dds\n"),
            ("missing_both", "dds", (sample_dds(), "no sidecars\n"),
             "  FAIL sidecars not loaded: orb.dds, testcard.dds\n"),
            ("leaked_one", "png", (sample_png(), "orb.dds\n"),
             "  FAIL PNG arm loaded sidecars: orb.dds\n"),
            ("leaked_both", "png",
             (sample_png(), "orb.dds testcard.dds\n"),
             "  FAIL PNG arm loaded sidecars: orb.dds, testcard.dds\n"),
        )
        for label, key, value, expected in sidecar_cases:
            with self.subTest(case=label):
                result = self.invoke_checks(
                    mutate_results=lambda results, key=key, value=value:
                        results.__setitem__(key, value))
                self.assertIsNone(result.error)
                self.assertEqual(result.code, 1)
                self.assertIn(expected, result.stdout)
                self.assertEqual(result.pool.closed, [False])
                report = json.loads(
                    (result.out / "report.json").read_text(encoding="utf-8"))
                if key == "dds":
                    self.assertNotIn(
                        "testcard.dds", report["loaded"])
                else:
                    self.assertIn("orb.dds", report["leaked"])
                self.assert_no_temp_dirs(result.out)
        size_cases = (
            ("orb-exact", 128, 13,
             ["  FAIL orb.dds is not at least 2x smaller than RGBA8"]),
            ("testcard-exact", 11, 48,
             ["  FAIL testcard.dds is not at least 2x smaller than "
              "RGBA8"]),
            ("both", 128, 48,
             ["  FAIL orb.dds is not at least 2x smaller than RGBA8",
              "  FAIL testcard.dds is not at least 2x smaller than "
              "RGBA8"]),
        )
        for label, orb_bytes, card_bytes, expected_lines in size_cases:
            with self.subTest(case=label):
                result = self.invoke_checks(
                    orb_sidecar_bytes=orb_bytes,
                    testcard_sidecar_bytes=card_bytes)
                self.assertIsNone(result.error)
                self.assertEqual(result.code, 1)
                fail_lines = [
                    line for line in result.stdout.splitlines()
                    if line.startswith("  FAIL ")]
                self.assertEqual(fail_lines, expected_lines)
                self.assert_no_temp_dirs(result.out)

    def test_checks_boundary_validation_passes(self):
        boundary = {
            "psnr": 52.0, "mean": 0.05, "max": 128,
            "outlier": 0.0005, "changed": 0.02,
        }
        result = self.invoke_checks(
            compare_result=boundary, orb_sidecar_bytes=127,
            testcard_sidecar_bytes=47)
        self.assertIsNone(result.error)
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("  FAIL ", result.stdout)
        self.assertTrue(result.stdout.endswith(
            "TEXTURE_ASSETS: PASS — sidecars load, image budget and VRAM "
            "hold\n"))
        report = json.loads((result.out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["metrics"], boundary)
        self.assertEqual(
            report["sizes"]["orb.dds"]["ratio"], 127 / 256)
        self.assertEqual(
            report["sizes"]["testcard.dds"]["ratio"], 47 / 96)

    def test_checks_fallback_and_mip_failures_and_order(self):
        fallback_cases = (
            ("missing-id", {"fallback_missing": fallback_log(id_=0)}, {
                "missing_id": 0, "missing_size": [4, 4],
                "missing_fallback": 1, "real_id": 4,
                "real_fallback": 0}),
            ("missing-size", {
                "fallback_missing": fallback_log(width=5)}, {
                "missing_id": 4, "missing_size": [5, 4],
                "missing_fallback": 1, "real_id": 4,
                "real_fallback": 0}),
            ("missing-flag", {
                "fallback_missing": fallback_log(fallback=0)}, {
                "missing_id": 4, "missing_size": [4, 4],
                "missing_fallback": 0, "real_id": 4,
                "real_fallback": 0}),
            ("real-id", {"fallback_real": fallback_log(
                id_=0, fallback=0)}, {
                "missing_id": 4, "missing_size": [4, 4],
                "missing_fallback": 1, "real_id": 0,
                "real_fallback": 0}),
            ("real-flag", {
                "fallback_real": fallback_log(fallback=1)}, {
                "missing_id": 4, "missing_size": [4, 4],
                "missing_fallback": 1, "real_id": 4,
                "real_fallback": 1}),
        )
        for label, updates, expected_fallback in fallback_cases:
            with self.subTest(case=label):
                result = self.invoke_checks(
                    mutate_results=lambda results, updates=updates:
                        results.update(updates))
                self.assertIsNone(result.error)
                self.assertEqual(result.code, 1)
                fail_lines = [
                    line for line in result.stdout.splitlines()
                    if line.startswith("  FAIL ")]
                self.assertEqual(len(fail_lines), 1)
                self.assertTrue(fail_lines[0].startswith(
                    "  FAIL texture fallback identity failed: "))
                report = json.loads(
                    (result.out / "report.json").read_text(encoding="utf-8"))
                self.assertEqual(
                    report["fallback"], expected_fallback)
                self.assert_no_temp_dirs(result.out)
        mip_generated_cases = (
            ("loaded", {"dds_mip_normal": mip_log(loaded=False)}),
            ("declared", {"dds_mip_normal": mip_log(declared=2)}),
            ("generated", {"dds_mip_normal": mip_log(generated=0)}),
            ("max-level", {"dds_mip_normal": mip_log(max_level=3)}),
            ("hint", {"dds_mip_normal": mip_log(hint="0x1")}),
        )
        for label, updates in mip_generated_cases:
            with self.subTest(case="generated-" + label):
                result = self.invoke_checks(
                    mutate_results=lambda results, updates=updates:
                        results.update(updates))
                self.assertIsNone(result.error)
                self.assertEqual(result.code, 1)
                fail_lines = [
                    line for line in result.stdout.splitlines()
                    if line.startswith("  FAIL ")]
                self.assertEqual(len(fail_lines), 1)
                self.assertTrue(fail_lines[0].startswith(
                    "  FAIL DDS generated mip arm failed: "))
                self.assert_no_temp_dirs(result.out)
        mip_rejected_cases = (
            ("declared", {
                "dds_mip_rejected": mip_log(
                    declared=2, generated=0, max_level=0),
            }, {
                "rejected_declared": 2,
                "rejected_generated": 0,
                "rejected_max_level": 0,
            }),
            ("generated", {
                "dds_mip_rejected": mip_log(
                    declared=1, generated=1, max_level=0),
            }, {
                "rejected_declared": 1,
                "rejected_generated": 1,
                "rejected_max_level": 0,
            }),
            ("max-level", {
                "dds_mip_rejected": mip_log(
                    declared=1, generated=0, max_level=1),
            }, {
                "rejected_declared": 1,
                "rejected_generated": 0,
                "rejected_max_level": 1,
            }),
        )
        for label, updates, expected_rejected in mip_rejected_cases:
            with self.subTest(case="rejected-" + label):
                result = self.invoke_checks(
                    mutate_results=lambda results, updates=updates:
                        results.update(updates))
                self.assertIsNone(result.error)
                self.assertEqual(result.code, 1)
                fail_lines = [
                    line for line in result.stdout.splitlines()
                    if line.startswith("  FAIL ")]
                self.assertEqual(len(fail_lines), 1)
                self.assertTrue(fail_lines[0].startswith(
                    "  FAIL DDS mip rejection failed: "))
                report = json.loads(
                    (result.out / "report.json").read_text(encoding="utf-8"))
                for key, value in expected_rejected.items():
                    self.assertEqual(report["dds_mips"][key], value, key)
                self.assertEqual(report["dds_mips"]["declared"], 3)
                self.assertEqual(report["dds_mips"]["generated"], 1)
                self.assertEqual(report["dds_mips"]["max_level"], 2)
                self.assert_no_temp_dirs(result.out)
        combined = self.invoke_checks(
            compare_result={
                "psnr": 51.0, "mean": 0.1, "max": 200,
                "outlier": 0.001, "changed": 0.1,
            },
            orb_sidecar_bytes=128,
            mutate_results=lambda results: results.update({
                "dds": (sample_dds(), "orb.dds only\n"),
                "png": (sample_png(), "orb.dds\n"),
                "fallback_missing": fallback_log(id_=0),
                "dds_mip_normal": mip_log(declared=2),
                "dds_mip_rejected": mip_log(declared=2),
            }))
        self.assertIsNone(combined.error)
        self.assertEqual(combined.code, 1)
        fail_lines = [
            line for line in combined.stdout.splitlines()
            if line.startswith("  FAIL ")]
        self.assertEqual(len(fail_lines), 11)
        prefixes = (
            "PSNR 51.00 < 52.00",
            "mean 0.1000 > 0.0500",
            "max 200 > 128",
            "outlier 0.001000 > 0.000500",
            "changed 0.1000 > 0.0200",
            "sidecars not loaded: testcard.dds",
            "PNG arm loaded sidecars: orb.dds",
            "orb.dds is not at least 2x smaller than RGBA8",
            "texture fallback identity failed: ",
            "DDS generated mip arm failed: ",
            "DDS mip rejection failed: ",
        )
        for line, prefix in zip(fail_lines, prefixes):
            self.assertTrue(
                line.startswith("  FAIL " + prefix),
                (line, prefix))
        self.assert_no_temp_dirs(combined.out)

    @unittest.skipUnless(
        hasattr(os, "mkfifo"), "FIFO probe requires POSIX mkfifo")
    def test_checks_fifo_loaded_failure(self):
        result = self.invoke_checks(
            fifo=True,
            mutate_results=lambda results: results.__setitem__(
                "fifo", (0, FIFO_OK_LOG + "DDS: loaded orb.dds\n")))
        self.assertIsNone(result.error)
        self.assertEqual(result.code, 1)
        self.assertIn(
            "  FIFO sidecar: PNG probe survived, DDS loaded=True\n",
            result.stdout)
        fail_lines = [
            line for line in result.stdout.splitlines()
            if line.startswith("  FAIL ")]
        self.assertEqual(
            fail_lines, ["  FAIL FIFO .dds sidecar was opened"])
        self.assertEqual(result.pool.closed, [False])
        report = json.loads((result.out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(
            report["fifo_sidecar"], {"probe": True, "dds_loaded": True})
        self.assertEqual(
            (result.out / "fifo_sidecar.log").read_text(encoding="utf-8"),
            FIFO_OK_LOG + "DDS: loaded orb.dds\n")
        self.assert_no_temp_dirs(result.out)

    def test_checks_probe_errors_propagate_and_cleanup(self):
        cases = (
            ("png-error",
             {"png": RuntimeError("png capture failed")},
             ["png"], RuntimeError, "png capture failed"),
            ("dds-error",
             {"dds": RuntimeError("dds capture failed")},
             ["png", "dds"], RuntimeError, "dds capture failed"),
            ("fallback-missing-error",
             {"fallback_missing": RuntimeError("fallback missing failed")},
             ["png", "dds", "fallback_missing"], RuntimeError,
             "fallback missing failed"),
            ("fallback-missing-log",
             {"fallback_missing": "no probe\n"},
             ["png", "dds", "fallback_missing", "fallback_real"],
             RuntimeError, "texture fallback probe did not report"),
            ("mip-rejected-log",
             {"dds_mip_rejected": "no mips\n"},
             ["png", "dds", "fallback_missing", "fallback_real",
              "dds_mip_normal", "dds_mip_rejected"],
             RuntimeError, "DDS mip probe did not report"),
            ("format-late-wrong",
             {"dds_format:bc3-srgb.dds": FORMAT_LOGS[
                 "bc3-srgb.dds"].replace("0x8c4f", "0x83f3")},
             ["png", "dds", "fallback_missing", "fallback_real",
              "dds_mip_normal", "dds_mip_rejected",
              "dds_format:bc1-legacy.dds",
              "dds_format:bc3-legacy.dds",
              "dds_format:bc3-dx10.dds",
              "dds_format:bc3-srgb.dds"],
             RuntimeError, "bc3-srgb.dds: internal 0x83f3 != 0x8c4f"),
            ("format-fetch-error",
             {"dds_format:bc3-dx10.dds": RuntimeError(
                 "format dx10 run failed")},
             ["png", "dds", "fallback_missing", "fallback_real",
              "dds_mip_normal", "dds_mip_rejected",
              "dds_format:bc1-legacy.dds",
              "dds_format:bc3-legacy.dds",
              "dds_format:bc3-dx10.dds"],
             RuntimeError, "format dx10 run failed"),
            ("format-earlier-precedence",
             {"dds_format:bc1-legacy.dds": FORMAT_LOGS[
                 "bc1-legacy.dds"].replace("0x83f1", "0x0"),
              "dds_format:bc3-legacy.dds": RuntimeError(
                  "later fetch failure")},
             ["png", "dds", "fallback_missing", "fallback_real",
              "dds_mip_normal", "dds_mip_rejected",
              "dds_format:bc1-legacy.dds"],
             RuntimeError, "bc1-legacy.dds: internal 0x0 != 0x83f1"),
        )
        for label, updates, expected_keys, error_type, message in cases:
            with self.subTest(case=label):
                result = self.invoke_checks(
                    mutate_results=lambda results, updates=updates:
                        results.update(updates))
                self.assertIsInstance(result.error, error_type)
                self.assertEqual(str(result.error), message)
                self.assertIsNone(result.code)
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.pool.result_keys, expected_keys)
                self.assertEqual(result.pool.closed, [True])
                self.assertFalse(
                    (result.out / "report.json").exists())
                self.assert_no_temp_dirs(result.out)
        for error_type in (KeyboardInterrupt, SystemExit):
            with self.subTest(interrupt=error_type.__name__):
                result = self.invoke_checks(
                    mutate_results=lambda results, error_type=error_type:
                        results.__setitem__(
                            "dds_mip_normal",
                            error_type("stop interrupt")))
                self.assertIsInstance(result.error, error_type)
                self.assertEqual(str(result.error), "stop interrupt")
                self.assertEqual(result.pool.closed, [True])
                self.assertEqual(
                    result.pool.result_keys,
                    ["png", "dds", "fallback_missing", "fallback_real",
                     "dds_mip_normal"])
                self.assertFalse(
                    (result.out / "report.json").exists())
                self.assert_no_temp_dirs(result.out)

    @unittest.skipUnless(
        hasattr(os, "mkfifo"), "FIFO probe requires POSIX mkfifo")
    def test_checks_fifo_run_errors_propagate(self):
        for label, value, message in (
                ("exit", (7, FIFO_OK_LOG),
                 "FIFO sidecar probe exited 7"),
                ("missing", (0, "no probe\n"),
                 "FIFO sidecar probe did not report a texture")):
            with self.subTest(case=label):
                result = self.invoke_checks(
                    fifo=True,
                    mutate_results=lambda results, value=value:
                        results.__setitem__("fifo", value))
                self.assertIsInstance(result.error, RuntimeError)
                self.assertEqual(str(result.error), message)
                self.assertIsNone(result.code)
                self.assertEqual(result.pool.closed, [True])
                self.assertTrue(
                    "fifo" in result.pool.result_keys)
                self.assertTrue(
                    (result.out / "fifo_sidecar.log").exists())
                self.assertFalse(
                    (result.out / "report.json").exists())
                self.assert_no_temp_dirs(result.out)

    def test_checks_cleanup_and_setup_failures(self):
        result = self.invoke_checks(close_error=OSError("close failed"))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "close failed")
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.pool.closed, [False])
        self.assertFalse((result.out / "report.json").exists())
        self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(close_error=OSError())
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "OSError")
        self.assertEqual(result.pool.closed, [False])
        self.assertFalse((result.out / "report.json").exists())
        self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(
            close_error=OSError("close failed"),
            mutate_results=lambda results: results.__setitem__(
                "dds", RuntimeError("primary failed")))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "primary failed")
        self.assertEqual(result.stdout, "")
        self.assertEqual(
            result.stderr, "TEXTURE_ASSETS: FAIL — close failed\n")
        self.assertEqual(result.pool.closed, [True])
        self.assertFalse((result.out / "report.json").exists())
        self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(
            close_error=OSError(),
            mutate_results=lambda results: results.__setitem__(
                "dds", RuntimeError("primary failed")))
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "primary failed")
        self.assertEqual(
            result.stderr, "TEXTURE_ASSETS: FAIL — OSError\n")
        self.assertEqual(result.pool.closed, [True])
        self.assert_no_temp_dirs(result.out)
        for label, primary, expected_cancel in (
                ("success", None, False),
                ("failure", RuntimeError("primary failed"), True)):
            with self.subTest(case="interrupt-" + label):
                mutate = None
                if primary is not None:
                    mutate = lambda results: results.__setitem__(
                        "dds", primary)
                result = self.invoke_checks(
                    close_error=KeyboardInterrupt("cleanup interrupt"),
                    mutate_results=mutate)
                self.assertIsInstance(result.error, KeyboardInterrupt)
                self.assertEqual(str(result.error), "cleanup interrupt")
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.pool.closed, [expected_cancel])
                self.assertFalse(
                    (result.out / "report.json").exists())
                self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(
            extra_patches=[mock.patch.object(
                check, "dds_mip_file",
                side_effect=RuntimeError("fixture setup failed"))])
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "fixture setup failed")
        self.assertEqual(
            [submission[0] for submission in result.pool.submissions],
            ["png", "dds", "fallback_missing", "fallback_real"])
        self.assertEqual(
            result.pool.result_keys,
            ["png", "dds", "fallback_missing", "fallback_real"])
        self.assertEqual(result.pool.closed, [True])
        self.assertFalse((result.out / "report.json").exists())
        self.assertTrue(
            (result.out / "fallback_missing.log").exists())
        self.assertFalse((result.out / "dds_mip_normal.log").exists())
        self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(submit_error="fallback_real")
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "injected submit failure")
        self.assertEqual(
            [submission[0] for submission in result.pool.submissions],
            ["png", "dds", "fallback_missing"])
        self.assertEqual(
            result.pool.result_keys,
            ["png", "dds", "fallback_missing"])
        self.assertEqual(result.pool.closed, [True])
        self.assertFalse((result.out / "report.json").exists())
        self.assertFalse(
            (result.out / "fallback_missing.log").exists())
        self.assert_no_temp_dirs(result.out)

    def test_checks_setup_and_submit_failure_precedence(self):
        base_keys = [
            "png", "dds", "fallback_missing", "fallback_real",
            "dds_mip_normal", "dds_mip_rejected",
            *["dds_format:" + name for name in EXPECTED_FORMAT_NAMES],
        ]
        real_tempdir = tempfile.TemporaryDirectory

        def fallback_temp_failure(*args, **kwargs):
            if kwargs.get("prefix") == "texture-fallback-":
                raise OSError("fallback setup failed")
            return real_tempdir(*args, **kwargs)

        real_format_file = check.dds_format_file

        def second_format_failure(root, name, *args, **kwargs):
            if name == "bc3-legacy.dds":
                raise OSError("format write failed")
            return real_format_file(root, name, *args, **kwargs)

        with self.subTest(case="fifo-setup-dds-error"):
            result = self.invoke_checks(
                fifo=True,
                mutate_results=lambda results: results.__setitem__(
                    "dds", RuntimeError("dds capture failed")),
                extra_patches=[mock.patch.object(
                    check.os, "mkfifo",
                    side_effect=OSError("mkfifo failed"), create=True)])
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(str(result.error), "dds capture failed")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                base_keys)
            self.assertEqual(result.pool.result_keys, ["png", "dds"])
            self.assertEqual(result.pool.closed, [True])
            self.assertEqual(result.stdout, "")
            self.assertEqual(result.stderr, "")
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="fifo-setup-only"):
            result = self.invoke_checks(
                fifo=True,
                extra_patches=[mock.patch.object(
                    check.os, "mkfifo",
                    side_effect=OSError("mkfifo failed"), create=True)])
            self.assertIsInstance(result.error, OSError)
            self.assertEqual(str(result.error), "mkfifo failed")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                base_keys)
            self.assertEqual(result.pool.result_keys, base_keys)
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assertFalse((result.out / "fifo_sidecar.log").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="fifo-submit-only"):
            result = self.invoke_checks(
                fifo=True, submit_error="fifo",
                extra_patches=[mock.patch.object(
                    check.os, "mkfifo", create=True)])
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(
                str(result.error), "injected submit failure")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                base_keys)
            self.assertEqual(result.pool.result_keys, base_keys)
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="fifo-setup-validation-precedence"):
            result = self.invoke_checks(
                fifo=True,
                mutate_results=lambda results: results.__setitem__(
                    "dds_format:bc1-legacy.dds",
                    FORMAT_LOGS["bc1-legacy.dds"].replace(
                        "0x83f1", "0x83f3")),
                extra_patches=[mock.patch.object(
                    check.os, "mkfifo",
                    side_effect=OSError("mkfifo failed"), create=True)])
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(
                str(result.error),
                "bc1-legacy.dds: internal 0x83f3 != 0x83f1")
            self.assertEqual(
                result.pool.result_keys,
                base_keys[:-3])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="fallback-setup-png-error"):
            result = self.invoke_checks(
                mutate_results=lambda results: results.__setitem__(
                    "png", RuntimeError("png capture failed")),
                extra_patches=[mock.patch.object(
                    check.tempfile, "TemporaryDirectory",
                    side_effect=fallback_temp_failure)])
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(str(result.error), "png capture failed")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                ["png", "dds"])
            self.assertEqual(result.pool.result_keys, ["png"])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="fallback-setup-only"):
            result = self.invoke_checks(
                extra_patches=[mock.patch.object(
                    check.tempfile, "TemporaryDirectory",
                    side_effect=fallback_temp_failure)])
            self.assertIsInstance(result.error, OSError)
            self.assertEqual(str(result.error), "fallback setup failed")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                ["png", "dds"])
            self.assertEqual(result.pool.result_keys, ["png", "dds"])
            self.assertEqual(result.pool.closed, [True])
            self.assertEqual(result.stdout, "")
            self.assertFalse((result.out / "report.json").exists())
            self.assertFalse(
                (result.out / "fallback_missing.log").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="fallback-real-submit-png-error"):
            result = self.invoke_checks(
                submit_error="fallback_real",
                mutate_results=lambda results: results.__setitem__(
                    "png", RuntimeError("png capture failed")))
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(str(result.error), "png capture failed")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                ["png", "dds", "fallback_missing"])
            self.assertEqual(result.pool.result_keys, ["png"])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assertFalse(
                (result.out / "fallback_missing.log").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="fallback-real-submit-missing-error"):
            result = self.invoke_checks(
                submit_error="fallback_real",
                mutate_results=lambda results: results.__setitem__(
                    "fallback_missing",
                    RuntimeError("missing probe failed")))
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(str(result.error), "missing probe failed")
            self.assertEqual(
                result.pool.result_keys,
                ["png", "dds", "fallback_missing"])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assertFalse(
                (result.out / "fallback_missing.log").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="mip-setup-fallback-parse-precedence"):
            result = self.invoke_checks(
                mutate_results=lambda results: results.__setitem__(
                    "fallback_missing", "no probe\n"),
                extra_patches=[mock.patch.object(
                    check, "dds_mip_file",
                    side_effect=OSError("mip setup failed"))])
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(
                str(result.error),
                "texture fallback probe did not report")
            self.assertEqual(
                result.pool.result_keys,
                ["png", "dds", "fallback_missing", "fallback_real"])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assertTrue(
                (result.out / "fallback_missing.log").exists())
            self.assertFalse((result.out / "dds_mip_normal.log").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="mip-setup-only"):
            result = self.invoke_checks(
                extra_patches=[mock.patch.object(
                    check, "dds_mip_file",
                    side_effect=OSError("mip setup failed"))])
            self.assertIsInstance(result.error, OSError)
            self.assertEqual(str(result.error), "mip setup failed")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                ["png", "dds", "fallback_missing", "fallback_real"])
            self.assertEqual(
                result.pool.result_keys,
                ["png", "dds", "fallback_missing", "fallback_real"])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assertFalse((result.out / "dds_mip_normal.log").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="mip-rejected-submit-normal-error"):
            result = self.invoke_checks(
                submit_error="dds_mip_rejected",
                mutate_results=lambda results: results.__setitem__(
                    "dds_mip_normal",
                    RuntimeError("normal probe failed")))
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(str(result.error), "normal probe failed")
            self.assertEqual(
                result.pool.result_keys,
                ["png", "dds", "fallback_missing", "fallback_real",
                 "dds_mip_normal"])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="capture-dds-submit-png-error"):
            result = self.invoke_checks(
                submit_error="dds",
                mutate_results=lambda results: results.__setitem__(
                    "png", RuntimeError("png capture failed")))
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(str(result.error), "png capture failed")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                ["png"])
            self.assertEqual(result.pool.result_keys, ["png"])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="capture-dds-submit-only"):
            result = self.invoke_checks(submit_error="dds")
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(
                str(result.error), "injected submit failure")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                ["png"])
            self.assertEqual(result.pool.result_keys, ["png"])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="format-write-success-precedence"):
            result = self.invoke_checks(
                extra_patches=[mock.patch.object(
                    check, "dds_format_file",
                    side_effect=second_format_failure)])
            self.assertIsInstance(result.error, OSError)
            self.assertEqual(str(result.error), "format write failed")
            expected_keys = base_keys[:6] + [
                "dds_format:bc1-legacy.dds"]
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                expected_keys)
            self.assertEqual(result.pool.result_keys, expected_keys)
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="format-write-validation-precedence"):
            result = self.invoke_checks(
                mutate_results=lambda results: results.__setitem__(
                    "dds_format:bc1-legacy.dds",
                    FORMAT_LOGS["bc1-legacy.dds"].replace(
                        "0x83f1", "0x83f3")),
                extra_patches=[mock.patch.object(
                    check, "dds_format_file",
                    side_effect=second_format_failure)])
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(
                str(result.error),
                "bc1-legacy.dds: internal 0x83f3 != 0x83f1")
            self.assertEqual(
                result.pool.result_keys,
                base_keys[:6] + ["dds_format:bc1-legacy.dds"])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="format-write-mip-parse-precedence"):
            result = self.invoke_checks(
                mutate_results=lambda results: results.__setitem__(
                    "dds_mip_normal", "no mips\n"),
                extra_patches=[mock.patch.object(
                    check, "dds_format_file",
                    side_effect=second_format_failure)])
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(
                str(result.error), "DDS mip probe did not report")
            self.assertEqual(
                result.pool.result_keys,
                ["png", "dds", "fallback_missing", "fallback_real",
                 "dds_mip_normal", "dds_mip_rejected"])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="format-submit-precedence"):
            result = self.invoke_checks(
                submit_error="dds_format:bc3-legacy.dds")
            self.assertIsInstance(result.error, RuntimeError)
            self.assertEqual(
                str(result.error), "injected submit failure")
            expected_keys = base_keys[:6] + [
                "dds_format:bc1-legacy.dds"]
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                expected_keys)
            self.assertEqual(result.pool.result_keys, expected_keys)
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="setup-interrupt-immediate"):
            result = self.invoke_checks(
                extra_patches=[mock.patch.object(
                    check, "dds_mip_file",
                    side_effect=KeyboardInterrupt("setup interrupt"))])
            self.assertIsInstance(result.error, KeyboardInterrupt)
            self.assertEqual(str(result.error), "setup interrupt")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                ["png", "dds", "fallback_missing", "fallback_real"])
            self.assertEqual(result.pool.result_keys, [])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assertFalse((result.out / "dds_mip_normal.log").exists())
            self.assert_no_temp_dirs(result.out)
        with self.subTest(case="submit-interrupt-immediate"):
            class InterruptPool(FakePool):
                def submit(self, key, function, *args, **kwargs):
                    if key == "fallback_real":
                        raise KeyboardInterrupt("submit interrupt")
                    return super().submit(key, function, *args, **kwargs)

            result = self.invoke_checks(pool_factory=InterruptPool)
            self.assertIsInstance(result.error, KeyboardInterrupt)
            self.assertEqual(str(result.error), "submit interrupt")
            self.assertEqual(
                [submission[0] for submission in result.pool.submissions],
                ["png", "dds", "fallback_missing"])
            self.assertEqual(result.pool.result_keys, [])
            self.assertEqual(result.pool.closed, [True])
            self.assertFalse((result.out / "report.json").exists())
            self.assert_no_temp_dirs(result.out)

    def test_checks_temp_cleanup_preserves_primary_and_reports(self):
        cleanup = OSError("temp cleanup failed")
        result = self.invoke_checks(
            extra_patches=[failing_tempdir_patch(cleanup)])
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "temp cleanup failed")
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.pool.closed, [False])
        self.assertFalse((result.out / "report.json").exists())
        self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(
            extra_patches=[failing_tempdir_patch(OSError())])
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "OSError")
        self.assertEqual(result.pool.closed, [False])
        self.assertFalse((result.out / "report.json").exists())
        self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(
            mutate_results=lambda results: results.__setitem__(
                "dds", RuntimeError("primary failed")),
            extra_patches=[failing_tempdir_patch(cleanup)])
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "primary failed")
        self.assertEqual(result.stdout, "")
        self.assertEqual(
            result.stderr,
            "TEXTURE_ASSETS: FAIL — temp cleanup failed\n")
        self.assertEqual(result.pool.closed, [True])
        self.assertFalse((result.out / "report.json").exists())
        self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(
            mutate_results=lambda results: results.__setitem__(
                "fallback_missing", "no probe\n"),
            extra_patches=[failing_tempdir_patch(cleanup)])
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(
            str(result.error), "texture fallback probe did not report")
        self.assertEqual(
            result.stderr,
            "TEXTURE_ASSETS: FAIL — temp cleanup failed\n")
        self.assertEqual(result.pool.closed, [True])
        self.assertFalse((result.out / "report.json").exists())
        self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(
            mutate_results=lambda results: results.__setitem__(
                "dds_mip_normal", KeyboardInterrupt("stop interrupt")),
            extra_patches=[failing_tempdir_patch(cleanup)])
        self.assertIsInstance(result.error, KeyboardInterrupt)
        self.assertEqual(str(result.error), "stop interrupt")
        self.assertEqual(
            result.stderr,
            "TEXTURE_ASSETS: FAIL — temp cleanup failed\n")
        self.assertEqual(result.pool.closed, [True])
        self.assertFalse((result.out / "report.json").exists())
        self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(
            close_error=OSError("close failed"),
            extra_patches=[failing_tempdir_patch(cleanup)])
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "close failed")
        self.assertEqual(
            result.stderr,
            "TEXTURE_ASSETS: FAIL — temp cleanup failed\n")
        self.assertEqual(result.pool.closed, [False])
        self.assertFalse((result.out / "report.json").exists())
        self.assert_no_temp_dirs(result.out)
        result = self.invoke_checks(
            close_error=OSError(),
            mutate_results=lambda results: results.__setitem__(
                "dds", RuntimeError("primary failed")),
            extra_patches=[failing_tempdir_patch(cleanup)])
        self.assertIsInstance(result.error, RuntimeError)
        self.assertEqual(str(result.error), "primary failed")
        self.assertEqual(
            result.stderr,
            "TEXTURE_ASSETS: FAIL — OSError\n"
            "TEXTURE_ASSETS: FAIL — temp cleanup failed\n")
        self.assertEqual(result.pool.closed, [True])
        self.assert_no_temp_dirs(result.out)


class TextureMainTests(unittest.TestCase):
    def test_main_missing_sidecars_and_dispatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = make_asset_root(base / "root")

            def run(arguments, root_path, checks_code=0):
                stdout = io.StringIO()
                with mock.patch.object(
                        check.audit, "ROOT", root_path):
                    with mock.patch.object(
                            check, "checks",
                            return_value=checks_code) as checks:
                        with mock.patch.object(
                                sys, "argv",
                                ["texture_assets_check.py", "--out"]
                                + arguments):
                            with contextlib.redirect_stdout(stdout):
                                code = check.main()
                return code, stdout.getvalue(), checks

            out = base / "out"
            code, stdout, checks = run([str(out)], root)
            self.assertEqual(code, 0)
            self.assertEqual(stdout, "")
            self.assertTrue(out.is_dir())
            checks.assert_called_once_with(out.resolve())
            out_checked = base / "out-checked"
            code, stdout, checks = run(
                [str(out_checked)], root, checks_code=1)
            self.assertEqual(code, 1)
            self.assertEqual(stdout, "")
            checks.assert_called_once_with(out_checked.resolve())
            (root / "resources" / "texture" / "orb.dds").unlink()
            out_missing = base / "out-missing"
            code, stdout, checks = run([str(out_missing)], root)
            self.assertEqual(code, 1)
            self.assertEqual(
                stdout,
                "TEXTURE_ASSETS: FAIL — missing sidecars: orb.dds\n")
            self.assertTrue(out_missing.is_dir())
            checks.assert_not_called()
            (root / "resources" / "texture" / "orb.dds").write_bytes(b"o")
            (root / "resources" / "texture" / "misc" /
             "testcard.dds").unlink()
            code, stdout, checks = run(
                [str(base / "out-card")], root)
            self.assertEqual(code, 1)
            self.assertEqual(
                stdout,
                "TEXTURE_ASSETS: FAIL — missing sidecars: testcard.dds\n")
            checks.assert_not_called()
            (root / "resources" / "texture" / "orb.dds").unlink()
            code, stdout, checks = run(
                [str(base / "out-both")], root)
            self.assertEqual(code, 1)
            self.assertEqual(
                stdout,
                "TEXTURE_ASSETS: FAIL — missing sidecars: "
                "orb.dds, testcard.dds\n")
            checks.assert_not_called()

    def test_main_default_out_argument(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = make_asset_root(base / "root")
            default_out = base / "default-out"
            stdout = io.StringIO()
            with mock.patch.object(check.audit, "ROOT", root):
                with mock.patch.object(
                        check, "DEFAULT_OUT", default_out):
                    with mock.patch.object(
                            check, "checks", return_value=0) as checks:
                        with mock.patch.object(
                                sys, "argv", ["texture_assets_check.py"]):
                            with contextlib.redirect_stdout(stdout):
                                code = check.main()
            self.assertEqual(code, 0)
            self.assertEqual(stdout.getvalue(), "")
            self.assertTrue(default_out.is_dir())
            checks.assert_called_once_with(default_out.resolve())

    def test_script_top_level_error_handler(self):
        with tempfile.TemporaryDirectory() as temporary:
            blocked = Path(temporary) / "blocked"
            blocked.write_text("not a directory", encoding="utf-8")
            result = subprocess.run(
                [sys.executable,
                 str(check.audit.ROOT / "scripts" /
                     "texture_assets_check.py"),
                 "--out", str(blocked)],
                cwd=check.audit.ROOT, capture_output=True,
                encoding="utf-8",
                env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        self.assertEqual(result.returncode, 1)
        self.assertTrue(
            result.stdout.startswith("TEXTURE_ASSETS: FAIL — "),
            result.stdout)
        self.assertEqual(result.stderr, "")

    def test_constants_manifest_and_makefile(self):
        self.assertEqual(check.PARALLEL_JOBS, 4)
        self.assertEqual(check.SCENARIO_HOOK_KEYS, EXPECTED_SCENARIO_HOOK_KEYS)
        self.assertEqual(check.ASSETS, (
            ("orb.dds", "resources/texture/orb.png"),
            ("testcard.dds", "resources/texture/misc/testcard.png"),
        ))
        self.assertEqual(
            tuple((name, expected) for name,
                  _fourcc, _dxgi, _block, expected in check.DDS_FORMAT_CASES),
            tuple(zip(EXPECTED_FORMAT_NAMES, EXPECTED_FORMAT_VALUES)))
        self.assertEqual(
            tuple(len(block) for _name, _fourcc, _dxgi, block, _expected
                  in check.DDS_FORMAT_CASES),
            (8, 16, 16, 16))
        self.assertEqual(check.PSNR_MIN, 52.0)
        self.assertEqual(check.MEAN_MAX, 0.05)
        self.assertEqual(check.MAX_DELTA, 128)
        self.assertEqual(check.OUTLIER_DELTA, 32)
        self.assertEqual(check.OUTLIER_FRAC_MAX, 0.0005)
        self.assertEqual(check.CHANGED_MAX, 0.02)
        self.assertEqual(check.SCENE, "--gfx-editor")
        self.assertEqual(
            check.PRESET, "resources/tools/gfx_materials.json")
        self.assertEqual(
            (check.FRAME, check.WIDTH, check.HEIGHT), (60, 1024, 768))
        self.assertEqual(
            check.DEFAULT_OUT,
            check.audit.SCRATCH / "texture_assets_check")
        entry = (
            "python3 -m unittest discover -s scripts -p "
            "test_texture_assets_check.py")
        manifest = (
            check.audit.ROOT / "scripts" / "fixtures" /
            "check_cpu_tests.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn(entry, manifest)
        self.assertEqual(manifest.count(entry), 1)
        makefile_lines = (
            check.audit.ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
        target = makefile_lines.index("texture-assets-check: all")
        recipe = []
        for line in makefile_lines[target + 1:]:
            if not line.startswith("\t"):
                break
            recipe.append(line)
        self.assertEqual(recipe, [
            "\t" + entry,
            "\tDISPLAY=$${DISPLAY:-:1} python3 scripts/gate_scratch.py "
            "--name texture_assets -- python3 "
            "scripts/texture_assets_check.py",
        ])

    def test_gate_source_manifest_matches_contract(self):
        source = (check.audit.ROOT / "scripts" /
                  "texture_assets_check.py").read_text(encoding="utf-8")
        self.assertEqual(
            gate_source_digest(source), EXPECTED_GATE_SOURCE_DIGEST)
        base = gate_source_digest(source)
        mutations = [
            ("no_scene_clean", "scenario_env",
             "    environment = audit.scene_env({}, clean=True)",
             "    environment = audit.scene_env({}, clean=False)"),
            ("no_local_strip", "scenario_env",
             "    strip_scenario_hooks(environment)\n", ""),
            ("no_dock_prefix", None, '"GX_DEBUG_", "GX_DOCK_",',
             '"GX_DEBUG_",'),
            ("no_texture_prefix", None,
             '"GX_SYNTH_", "GX_TEXTURE_", "GX_TEXTWRITER_",',
             '"GX_SYNTH_", "GX_TEXTWRITER_",'),
            ("no_material_debug_prefix", None,
             '"GX_LOG_",\n    "GX_MATERIAL_DEBUG_", "GX_PHYSICS_",',
             '"GX_LOG_", "GX_PHYSICS_",'),
            ("no_ssr_prefix", None, '"GX_SSR_", ', ""),
            ("no_no_texture_key", None, '"GX_NO_TEXTURE_DDS", ', ""),
            ("no_reflection_debug_key", None,
             '"GX_REFLECTION_DEBUG", ', ""),
            ("no_dump_suffix", "strip_scenario_hooks",
             '                or (key.startswith("GX_") '
             'and key.endswith("_DUMP"))):',
             "                ):"),
            ("no_script_state", "scenario_env",
             '    environment["GX_SCRIPT_STATE"] = "0"',
             '    environment["GX_SCRIPT_STATE"] = "1"'),
            ("no_skip_tests_pin", "scenario_env",
             '    environment["GX_SKIP_TESTS"] = "1"', ""),
            ("capture_env", "capture",
             "    environment = scenario_env({",
             "    environment = audit.scene_env({"),
            ("capture_preset", "capture",
             '"GX_GFX_PRESET_LOAD": PRESET',
             '"GX_GFX_PRESET_LOAD": "resources/other.json"'),
            ("capture_no_dds", "capture",
             '"GX_NO_TEXTURE_DDS": "1" if no_dds else "0"',
             '"GX_NO_TEXTURE_DDS": "0"'),
            ("capture_dt", "capture",
             '"GX_FIXED_DT": "%.12f" % (1.0 / 60.0)',
             '"GX_FIXED_DT": "0.0"'),
            ("capture_taa", "capture", '"GX_T_TAA": "0"',
             '"GX_T_TAA": "1"'),
            ("capture_scene", "capture", "SCENE, environment",
             '"--showcase", environment'),
            ("capture_width", "capture", "width=WIDTH",
             "width=WIDTH - 1"),
            ("capture_frames", "capture", "frames=FRAME + 20",
             "frames=FRAME"),
            ("capture_shot_frame", "capture", "shot_frame=FRAME",
             "shot_frame=FRAME - 1"),
            ("capture_timeout", "capture", "timeout=120",
             "timeout=121"),
            ("capture_check", "capture", "check=True",
             "check=False"),
            ("capture_extra_args", "capture",
             'extra_args=("--showcase-minimal",)',
             'extra_args=("--showcase",)'),
            ("compare_psnr", "compare",
             '10.0 * math.log10((255.0 ** 2) / mse)',
             '10.0 * math.log10((255.0 ** 2) / (mse + 1.0))'),
            ("compare_outlier", "compare",
             "(delta.max(axis=2) > OUTLIER_DELTA).mean()",
             "(delta > OUTLIER_DELTA).mean()"),
            ("probe_path", "probe_env",
             '"GX_TEXTURE_PROBE": str(path)',
             '"GX_TEXTURE_PROBE": "other"'),
            ("probe_extra", "probe_env",
             "    if extra:\n        overrides.update(extra)\n", ""),
            ("fallback_scene", "fallback_run", '"--showcase"',
             '"--gfx"'),
            ("fallback_width", "fallback_run", "width=320",
             "width=321"),
            ("fallback_frames", "fallback_run", "frames=2", "frames=3"),
            ("fallback_timeout", "fallback_run", "timeout=30",
             "timeout=31"),
            ("fallback_check", "fallback_run", "check=True",
             "check=False"),
            ("mip_width", "dds_mip_run", "width=64", "width=65"),
            ("mip_check", "dds_mip_run", "check=False",
             "check=True"),
            ("mip_probe_extra", "dds_mip_run",
             "probe_env(path, extra)", "probe_env(path)"),
            ("format_trace", "dds_format_run",
             '{"GX_T_DDS_FORMAT_TRACE": "1"}',
             '{"GX_T_DDS_FORMAT_TRACE": "0"}'),
            ("fifo_returncode", "fifo_run",
             "return result.returncode, audit.strip_ansi(result.stdout or \"\")",
             'return 0, audit.strip_ansi(result.stdout or "")'),
            ("fallback_regex", "fallback_probe",
             'fallback=(\\d)"', 'fallback=(\\d)\\d"'),
            ("fallback_error", "fallback_probe",
             "texture fallback probe did not report",
             "texture fallback probe missing"),
            ("mip_regex", "dds_mip_probe",
             'maxLevel=(-?\\d+)', 'maxLevel=(\\d+)'),
            ("mip_loaded", "dds_mip_probe",
             '"loaded": "DDS: loaded" in normal',
             '"loaded": True'),
            ("mip_error", "dds_mip_probe",
             "DDS mip probe did not report",
             "DDS mip probe missing"),
            ("format_regex", "dds_format_probe",
             'internal=0x([0-9a-f]+)', 'internal=0x([0-9A-F]+)'),
            ("format_fetch", "dds_format_probe",
             "        log = fetch_log(name)\n", ""),
            ("format_expected", "dds_format_probe",
             "if found[name] != expected:", "if False:"),
            ("fifo_available", "fifo_available",
             'os.name != "nt" and hasattr(os, "mkfifo")',
             'hasattr(os, "mkfifo")'),
            ("fifo_code", "fifo_sidecar",
             "if returncode != 0:", "if False:"),
            ("fifo_probe_check", "fifo_sidecar",
             'if "TEXTURE_PROBE:" not in log:',
             "if False:"),
            ("fifo_loaded", "fifo_sidecar",
             '"dds_loaded": "DDS: loaded" in log',
             '"dds_loaded": False'),
            ("dds_mip_header", "dds_mip_file",
             'header[84:88] = b"DXT1"',
             'header[84:88] = b"DXT5"'),
            ("dds_format_dxgi", None,
             '    ("bc3-srgb.dds", b"DX10", 78, b"\\0" * 16, 0x8C4F),',
             '    ("bc3-srgb.dds", b"DX10", 77, b"\\0" * 16, 0x8C4F),'),
            ("format_write_skip", "dds_format_file",
             "    path.write_bytes(bytes(header) + payload)\n", ""),
            ("checks_submit_order", "checks",
             '            submit_scenario("capture", "png", capture, out, '
             '"png", True)\n'
             '            submit_scenario("capture", "dds", capture, out, '
             '"dds", False)',
             '            submit_scenario("capture", "dds", capture, out, '
             '"dds", False)\n'
             '            submit_scenario("capture", "png", capture, out, '
             '"png", True)'),
            ("checks_no_fifo_submit", "checks",
             '                if pending_error is None and fifo_path is not '
             'None:\n'
             '                    submit_scenario("fifo", "fifo", fifo_run, '
             'fifo_path)',
             "                pass"),
            ("checks_submit_record", "checks",
             "        except Exception as error:\n"
             "            record(stage, error)\n"
             "            return False",
             "        except Exception as error:\n"
             "            raise"),
            ("checks_record_first", "checks",
             "        if pending_error is None:\n"
             "            pending_error = error\n"
             "            pending_stage = stage",
             "        if True:\n"
             "            pending_error = error\n"
             "            pending_stage = stage"),
            ("checks_raise_pending", "checks",
             "    def raise_pending(stage):\n"
             "        if pending_stage == stage:\n"
             "            raise pending_error",
             "    def raise_pending(stage):\n"
             "        if False:\n"
             "            raise pending_error"),
            ("checks_stack_secondary", "checks",
             "            try:\n"
             "                active_stack.close()\n"
             "            except Exception as error:\n"
             "                message = str(error) or type(error).__name__\n"
             "                print(f\"TEXTURE_ASSETS: FAIL — {message}\",\n"
             "                      file=sys.stderr)\n"
             "        raise",
             "            try:\n"
             "                active_stack.close()\n"
             "            except Exception:\n"
             "                pass\n"
             "        raise"),
            ("checks_stack_success_wrap", "checks",
             "        active_stack = stack\n"
             "        stack = None\n"
             "        try:\n"
             "            active_stack.close()\n"
             "        except Exception as error:\n"
             "            message = str(error) or type(error).__name__\n"
             "            raise RuntimeError(message) from error",
             "        active_stack = stack\n"
             "        stack = None\n"
             "        active_stack.close()"),
            ("checks_cancel", "checks",
             "                if scenarios is not None:\n"
             "                    scenarios.close(cancel=failed)",
             "                if scenarios is not None:\n"
             "                    scenarios.close(cancel=False)"),
            ("checks_cleanup_check", "checks",
             "                if failed:\n"
             "                    print(f\"TEXTURE_ASSETS: FAIL — {message}\",\n"
             "                          file=sys.stderr)",
             "                if False:\n"
             "                    print(f\"TEXTURE_ASSETS: FAIL — {message}\",\n"
             "                          file=sys.stderr)"),
            ("checks_cleanup_empty", "checks",
             "                message = str(error) or type(error).__name__",
             "                message = str(error)"),
            ("capture_ssr", "capture",
             '"GX_T_SSR": "0"', '"GX_T_SSR": "1"'),
            ("checks_psnr_bound", "checks",
             'if metrics["psnr"] < PSNR_MIN:', 'if False:'),
            ("checks_mean_bound", "checks",
             'if metrics["mean"] > MEAN_MAX:', 'if False:'),
            ("checks_max_bound", "checks",
             'if metrics["max"] > MAX_DELTA:', 'if False:'),
            ("checks_outlier_bound", "checks",
             'if metrics["outlier"] > OUTLIER_FRAC_MAX:',
             'if False:'),
            ("checks_changed_bound", "checks",
             'if metrics["changed"] > CHANGED_MAX:', 'if False:'),
            ("checks_loaded_check", "checks",
             'if len(loaded) != len(ASSETS):', 'if False:'),
            ("checks_leaked_check", "checks",
             'if leaked:', 'if False:'),
            ("checks_ratio_check", "checks",
             'if size["ratio"] >= 0.5:', 'if False:'),
            ("checks_fallback_check", "checks",
             'if (fallback["missing_id"] == 0',
             'if (False and fallback["missing_id"] == 0'),
            ("checks_mip_check", "checks",
             'if (not dds_mips["loaded"] or dds_mips["declared"] != 3',
             'if (False or dds_mips["declared"] != 3'),
            ("checks_rejection_check", "checks",
             'if (dds_mips["rejected_declared"] != 1',
             'if (False and dds_mips["rejected_declared"] != 1'),
            ("checks_report_write", "checks",
             '        (out / "report.json").write_text(',
             '        pass\n        if False: (out / "report.json").write_text('),
            ("checks_fifo_loaded_failure", "checks",
             '                failures.append("FIFO .dds sidecar was opened")',
             "                pass"),
            ("close_drain", "ScenarioPool.close",
             "            except (KeyboardInterrupt, SystemExit) as error:\n"
             "                if interrupted is None:\n"
             "                    interrupted = error\n"
             "                cancel = True\n"
             "                continue",
             "            except (KeyboardInterrupt, SystemExit):\n"
             "                raise"),
            ("pool_import", None,
             "from concurrent.futures import ThreadPoolExecutor",
             "from concurrent.futures import ProcessPoolExecutor"),
            ("parallel_jobs", None, "PARALLEL_JOBS = 4",
             "PARALLEL_JOBS = 1"),
            ("main_out_mkdir", "main",
             "    out.mkdir(parents=True, exist_ok=True)",
             "    pass"),
            ("main_missing_guard", "main", "    if missing:",
             "    if False:"),
            ("main_missing_text", "main",
             "missing sidecars: ", "missing sidecar: "),
            ("main_error_handler", None,
             "    except (OSError, RuntimeError, ValueError) as error:",
             "    except (OSError,) as error:"),
            ("main_guard", None,
             'if __name__ == "__main__":', "if False:"),
        ]
        for name, function, old, new in mutations:
            with self.subTest(name=name):
                if function is None:
                    self.assertEqual(source.count(old), 1)
                    mutated = source.replace(old, new, 1)
                else:
                    mutated = replace_in_function(source, function, old, new)
                self.assertNotEqual(mutated, source)
                self.assertNotEqual(gate_source_digest(mutated), base)


if __name__ == "__main__":
    unittest.main()
