#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I262 display-free controls for the advisory GFX performance audit:
#   preset variants, profiles/views, map stats, log validation, capacity
#   search, environment separation and path-redacted reporting.

import contextlib
import io
import json
import math
import os
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock
from pathlib import Path

import gfx_benchmark as bench
import gfx_performance_audit as perf


ROOT = Path(__file__).resolve().parents[1]


def write_glb(path, document):
    raw = json.dumps(document, separators=(",", ":")).encode("utf-8")
    raw += b" " * ((-len(raw)) % 4)
    total = 12 + 8 + len(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<II", len(raw), 0x4E4F534A) + raw)


def sample_gltf():
    return {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [
            {"attributes": {"POSITION": 0, "TEXCOORD_1": 1},
             "indices": 2},
            {"attributes": {"POSITION": 3}},
        ]}],
        "accessors": [
            {"count": 3}, {"count": 3}, {"count": 6}, {"count": 12},
        ],
        "materials": [{"name": "map"}],
        "textures": [{"source": 0}],
        "images": [{"uri": "map.png"}],
        "extensions": {
            "KHR_lights_punctual": {
                "lights": [
                    {"type": "directional"},
                    {"type": "point"},
                    {"type": "spot"},
                ],
            },
        },
        "extensionsUsed": ["KHR_lights_punctual"],
    }


def camera_dict(position, target=(0.0, 0.0, 0.0)):
    return {
        "position": list(position),
        "target": list(target),
        "up": [0.0, 1.0, 0.0],
        "fovy": 60.0,
        "projection": 0,
    }


def make_preset(root, name="map", v2=False, camera=None, cameras=None,
                state=None, models=None, extra=None, preset_subdir=""):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    glb = root / "models" / "map.glb"
    if not glb.exists():
        write_glb(glb, sample_gltf())
    document = {
        "name": name,
        "description": "synthetic map fixture",
        "state": dict(state or {"ENABLE_SSR": True, "qualityPreset": 3}),
        "models": models if models is not None else [
            {"path": "models/map.glb", "params": {
                "pos": [0.0, 0.0, 0.0],
                "scale": [1.0, 1.0, 1.0],
                "rotation": [0.0, 0.0, 0.0],
                "instanceCount": 1,
            }},
        ],
        "lights": [],
        "textures": [],
        "cameras": list(cameras or []),
    }
    if camera is not None:
        document["camera"] = camera
    if extra:
        document.update(extra)
    directory = root / preset_subdir
    directory.mkdir(parents=True, exist_ok=True)
    if v2:
        envelope = {
            "format": "gx.preset",
            "version": 2,
            "header": {
                "name": name,
                "description": "synthetic map fixture",
                "tool": "test",
            },
            "comments": ["fixture comment"],
            "body": document,
        }
        path = directory / "preset.json"
        path.write_text(json.dumps(envelope, indent=2) + "\n",
                        encoding="utf-8")
        return path, envelope
    path = directory / "preset.json"
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return path, document


def condition_record(resolution, ms=5.0, cpu_ms=4.0, gpu_ms=3.0):
    cpu = bench.statistics([cpu_ms] * 10)
    gpu = bench.statistics([gpu_ms] * 10)
    bottleneck = bench.statistics([max(cpu_ms, gpu_ms)] * 10)
    return {
        "valid": True,
        "invalid_reason": None,
        "resolution": list(resolution),
        "requested": list(resolution),
        "actual_render": list(resolution),
        "cpu": cpu,
        "gpu": gpu,
        "bottleneck": bottleneck,
        "gpu_stages": {},
        "fps": perf.fps_metrics(cpu, gpu, bottleneck),
        "budget": perf.build_budget(cpu, gpu, bottleneck, 16.6667,
                                    "p99", "bottleneck"),
        "load": {"log_interval_ms": 5.0},
        "preset_load": {"model_load_events": 1},
        "memory": {"render_target_peak_bytes": 1024},
        "frame_hitches": {"warmup_max_cpu_ms": 20.0},
        "observations": {"pbr_quality_raised": False},
        "window": {"render": list(resolution)},
        "hardware": None,
        "capacity_audit": None,
        "repeats": [{"peak_rss_bytes": 2048}],
    }


class PresetVariantTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="gfx_perf_test_")
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_v1_variant_wraps_v2_asset_root_and_preserves_body(self):
        camera = camera_dict((1.0, 2.0, 3.0))
        preset, original = make_preset(
            self.root / "project", v2=False, camera=camera,
            preset_subdir="presets")
        original_bytes = preset.read_bytes()
        spec = perf.read_preset_spec("town=%s" % preset, 0)
        self.assertEqual(spec["format"], "v1")
        asset_root = spec["asset_root"]
        self.assertEqual(asset_root, str((self.root / "project").resolve()))
        self.assertEqual(spec["views"][0]["label"], "default")
        view = spec["views"][0]
        variant_path = self.root / "variant.json"
        perf.write_variant(spec["document"], "minimal", asset_root, view,
                           variant_path)
        self.assertEqual(preset.read_bytes(), original_bytes)
        variant = json.loads(variant_path.read_text(encoding="utf-8"))
        self.assertEqual(variant["format"], "gx.preset")
        self.assertEqual(variant["version"], 2)
        self.assertEqual(variant["header"]["assetRoot"], asset_root)
        self.assertEqual(variant["header"]["name"], "map")
        body = variant["body"]
        self.assertEqual(body["models"], original["models"])
        self.assertEqual(body["camera"], camera)
        self.assertFalse(body["state"]["ENABLE_SSR"])
        self.assertEqual(body["state"]["qualityPreset"], 0)

    def test_v2_relative_asset_root_is_absolutized_and_comments_kept(self):
        preset, envelope = make_preset(
            self.root / "project", v2=True,
            camera=camera_dict((0.0, 1.0, 5.0)),
            preset_subdir="nested/presets")
        envelope["header"]["assetRoot"] = "../.."
        preset.write_text(json.dumps(envelope, indent=2) + "\n",
                          encoding="utf-8")
        spec = perf.read_preset_spec("town=%s" % preset, 0)
        self.assertEqual(spec["format"], "v2")
        expected = str((self.root / "project").resolve())
        self.assertEqual(spec["asset_root"], expected)
        variant = perf.apply_profile(
            spec["document"], "maximal", spec["asset_root"],
            spec["views"][0])
        self.assertEqual(variant["header"]["assetRoot"], expected)
        self.assertEqual(variant["header"]["tool"], "test")
        self.assertEqual(variant["comments"], ["fixture comment"])
        self.assertTrue(variant["body"]["state"]["ENABLE_SSR"])
        self.assertTrue(variant["body"]["state"]["ENABLE_SSAO"])

    def test_profile_overrides_preserve_geometry_and_content_flags(self):
        document = {
            "name": "fixture",
            "state": {"ENABLE_WATER": True, "ENABLE_SSR": False},
            "models": [{"path": "cube.glb", "params": {}}],
            "lights": [{"type": 1}],
            "cameras": [{"name": "view", "view": camera_dict((0, 0, 4))}],
            "water": {"planeHeight": 1.0},
        }
        authored = perf.apply_profile(document, "authored", "/tmp",
                                      {"camera": None})
        minimal = perf.apply_profile(document, "minimal", "/tmp",
                                     {"camera": None})
        maximal = perf.apply_profile(document, "maximal", "/tmp",
                                     {"camera": None})
        for variant in (minimal, maximal):
            self.assertEqual(variant["body"]["models"],
                             document["models"])
            self.assertEqual(variant["body"]["lights"], document["lights"])
            self.assertEqual(variant["body"]["cameras"],
                             document["cameras"])
            self.assertEqual(variant["body"]["water"], document["water"])
            self.assertTrue(variant["body"]["state"]["ENABLE_WATER"])
        self.assertEqual(authored["body"]["state"], document["state"])
        self.assertFalse(minimal["body"]["state"]["ENABLE_SSR"])
        self.assertTrue(maximal["body"]["state"]["ENABLE_SSR"])
        self.assertTrue(maximal["body"]["state"]["ENABLE_TAA"])
        self.assertEqual(maximal["body"]["state"]["qualityPreset"], 3)
        with self.assertRaises(RuntimeError):
            perf.apply_profile(document, "turbo", "/tmp", {"camera": None})

    def test_views_dedupe_selectors_and_camera_variant_override(self):
        hero_view = camera_dict((2.0, 2.0, 2.0))
        roof_view = camera_dict((-1.0, 5.0, -1.0))
        document = {
            "cameras": [
                {"name": "hero", "view": hero_view},
                {"name": "roof", "view": roof_view},
                {"name": "broken", "view": {"position": [0.0]}},
            ],
            "camera": hero_view,
        }
        views = perf.extract_views(document)
        self.assertEqual([entry["label"] for entry in views],
                         ["hero", "roof"])
        self.assertEqual(perf.parse_views("first", views),
                         [views[0]])
        self.assertEqual(perf.parse_views("#1", views), [views[1]])
        self.assertEqual(perf.parse_views("roof", views), [views[1]])
        with self.assertRaises(RuntimeError):
            perf.parse_views("missing", views)
        variant = perf.apply_profile(document, "authored", "/tmp", views[1])
        self.assertEqual(variant["body"]["camera"], roof_view)
        variant = perf.apply_profile(document, "authored", "/tmp",
                                     {"camera": None})
        self.assertEqual(variant["body"]["camera"], hero_view)

    def test_default_camera_added_when_distinct_from_authored_cameras(self):
        hero_view = camera_dict((2.0, 2.0, 2.0))
        default_view = camera_dict((0.0, 1.0, 9.0))
        views = perf.extract_views({
            "cameras": [{"name": "hero", "view": hero_view}],
            "camera": default_view,
        })
        self.assertEqual([entry["label"] for entry in views],
                         ["default", "hero"])
        views = perf.extract_views({"camera": default_view})
        self.assertEqual([entry["label"] for entry in views], ["default"])
        views = perf.extract_views({})
        self.assertEqual(views[0]["label"], "engine-default")
        self.assertIsNone(views[0]["camera"])


class MapStatsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="gfx_map_test_")
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_glb_stats_triangles_uv2_lights_and_instances(self):
        glb = self.root / "models" / "map.glb"
        write_glb(glb, sample_gltf())
        preset_data = {
            "models": [{
                "path": "models/map.glb",
                "params": {"instanceCount": 2, "hasLightmap": True,
                           "lightmapID": 1},
            }],
            "lights": [{"type": 1}],
            "cameras": [{"name": "hero", "view": camera_dict((1, 1, 1))}],
            "textures": [],
        }
        preset, _ = make_preset(self.root, models=preset_data["models"],
                                extra={"lights": preset_data["lights"],
                                       "cameras": preset_data["cameras"]})
        spec = perf.read_preset_spec("map=%s" % preset, 0)
        stats = spec["map_stats"]
        self.assertEqual(stats["models"], 1)
        self.assertEqual(stats["unique_model_assets"], 1)
        self.assertEqual(stats["triangles"], 12)
        self.assertEqual(stats["vertices"], 30)
        self.assertEqual(stats["meshes"], 2)
        self.assertEqual(stats["lights"], 1)
        self.assertEqual(stats["cameras"], 1)
        self.assertEqual(stats["glb_light_definitions"], 3)
        self.assertEqual(stats["directional_lights"], 1)
        self.assertEqual(stats["point_lights"], 1)
        self.assertEqual(stats["spot_lights"], 1)
        self.assertEqual(stats["uv2_coverage"],
                         {"primitives": 2, "with_uv2": 1, "all_uv2": False})
        self.assertEqual(stats["static_lightmap_configured_models"], 1)
        self.assertEqual(stats["asset_count"], 1)
        self.assertEqual(stats["asset_bytes"], glb.stat().st_size)
        self.assertEqual(stats["missing_asset_count"], 0)
        self.assertEqual(spec["model_entries"], 1)

    def test_missing_model_asset_is_rejected_before_execution(self):
        preset, _ = make_preset(
            self.root, models=[{"path": "models/missing.glb", "params": {}}])
        with self.assertRaisesRegex(RuntimeError, "missing referenced asset"):
            perf.read_preset_spec("map=%s" % preset, 0)

    def test_asset_inventory_hasno_paths_and_manifest_changes_with_content(self):
        preset, _ = make_preset(self.root, camera=camera_dict((0, 0, 5)))
        spec = perf.read_preset_spec("map=%s" % preset, 0)
        serialized = json.dumps(spec["map_stats"])
        self.assertNotIn(str(self.root), serialized)
        self.assertNotIn("models/map.glb", serialized)
        other_root = self.root / "other"
        other_preset, _ = make_preset(other_root, camera=camera_dict((0, 0, 5)))
        other = perf.read_preset_spec("map=%s" % other_preset, 0)
        self.assertEqual(spec["map_stats"]["asset_manifest_sha256"],
                         other["map_stats"]["asset_manifest_sha256"])


class ResolutionAndCapacityTests(unittest.TestCase):
    def test_resolution_parsing_ladder_and_bounds(self):
        self.assertEqual(perf.parse_resolutions("1024x768,640x360"),
                         [(1024, 768), (640, 360)])
        self.assertEqual(perf.parse_resolution_token("640,360"), (640, 360))
        for bad in ("", "1024", "1024x", "1024x768,1024x768",
                    "63x360", "4097x100", "1024x63"):
            with self.subTest(bad=bad):
                with self.assertRaises(RuntimeError):
                    perf.parse_resolutions(bad)
        ladder = perf.build_search_ladder((640, 360), (1280, 720), 320)
        self.assertEqual(ladder, [(640, 360), (960, 540), (1280, 720)])
        with self.assertRaises(RuntimeError):
            perf.build_search_ladder((640, 360), (1280, 720), 0)
        with self.assertRaises(RuntimeError):
            perf.build_search_ladder((640, 360), (1024, 768), 160)
        with self.assertRaises(RuntimeError):
            perf.build_search_ladder((640, 360), (1280, 720), 250)
        with self.assertRaises(RuntimeError):
            perf.build_search_ladder((640, 360), (1000, 562), 100)

    def test_fps_and_budget_metrics_and_equality(self):
        cpu = bench.statistics([4.0, 5.0, 8.0, 10.0])
        gpu = bench.statistics([3.0, 4.0, 6.0, 20.0])
        bottleneck = bench.statistics(
            [max(a, b) for a, b in zip([4.0, 5.0, 8.0, 10.0],
                                       [3.0, 4.0, 6.0, 20.0])])
        fps = perf.fps_metrics(cpu, gpu, bottleneck)
        self.assertAlmostEqual(fps["median_fps"],
                               1000.0 / bottleneck["median_ms"])
        self.assertAlmostEqual(fps["low1_fps"],
                               1000.0 / bottleneck["p99_ms"])
        self.assertAlmostEqual(fps["cpu"]["median_fps"],
                               1000.0 / cpu["median_ms"])
        budget = perf.build_budget(cpu, gpu, bottleneck,
                                   bottleneck["p99_ms"], "p99",
                                   "bottleneck")
        self.assertTrue(budget["pass"])
        self.assertEqual(budget["margin_ms"], 0.0)
        self.assertEqual(budget["limiting_stream"], "gpu")
        cpu_only = perf.build_budget(cpu, gpu, bottleneck,
                                     cpu["p99_ms"], "p99", "cpu")
        self.assertTrue(cpu_only["pass"])
        self.assertEqual(cpu_only["limiting_stream"], "gpu")
        self.assertEqual(cpu_only["selected_ms"], cpu["p99_ms"])
        self.assertFalse(perf.build_budget(
            cpu, gpu, bottleneck, 0.001, "p99", "bottleneck")["pass"])

    @staticmethod
    def _record(ms):
        return {
            "valid": True,
            "bottleneck": {"p99_ms": ms, "median_ms": ms},
            "gpu": {"p99_ms": ms, "median_ms": ms},
        }

    def test_capacity_binary_search_bracket_capped_below_and_reuse(self):
        ladder = [(640, 360), (800, 450), (960, 540), (1120, 630),
                  (1280, 720), (1440, 810), (1600, 900)]
        calls = []

        def measure_by_width_limit(limit):
            def measure(resolution):
                calls.append(resolution)
                return self._record(
                    resolution[0] / 100.0 if resolution[0] <= limit else
                    40.0)
            return measure

        cached = {ladder[0]: self._record(6.4),
                  ladder[-1]: self._record(40.0)}
        result = perf.resolution_capacity(
            ladder, cached, measure_by_width_limit(1280), 16.0,
            "bottleneck", "p99")
        self.assertEqual(result["status"], "bracketed")
        self.assertEqual(result["highest_pass"]["resolution"], [1280, 720])
        self.assertEqual(result["first_fail"]["resolution"], [1440, 810])
        self.assertNotIn(ladder[0], calls)
        self.assertNotIn(ladder[-1], calls)
        self.assertEqual(len(calls), 3)

        calls.clear()
        cached = {ladder[0]: self._record(2.0),
                  ladder[-1]: self._record(3.0)}
        capped = perf.resolution_capacity(
            ladder, cached, lambda resolution: self._record(1.0), 16.0,
            "bottleneck", "p99")
        self.assertEqual(capped["status"], "capped")
        self.assertEqual(capped["tested_max"], [1600, 900])
        self.assertEqual(calls, [])

        cached = {ladder[0]: self._record(30.0),
                  ladder[-1]: self._record(40.0)}
        below = perf.resolution_capacity(
            ladder, cached, lambda resolution: self._record(50.0), 16.0,
            "bottleneck", "p99")
        self.assertEqual(below["status"], "below-first")
        self.assertIsNone(below["highest_pass"])

    def test_capacity_nonmonotonic_invalid_and_custom_stream(self):
        ladder = [(640, 360), (800, 450), (960, 540), (1120, 630),
                  (1280, 720), (1440, 810), (1600, 900)]
        cached = {
            ladder[0]: self._record(2.0),
            ladder[2]: self._record(30.0),
            ladder[4]: self._record(3.0),
            ladder[-1]: self._record(40.0),
        }
        result = perf.resolution_capacity(
            ladder, cached, lambda resolution: self._record(10.0), 16.0,
            "bottleneck", "p99")
        self.assertEqual(result["status"], "nonmonotonic")
        self.assertEqual(result["highest_pass"]["resolution"], [1280, 720])
        self.assertEqual(result["first_fail"]["resolution"], [960, 540])

        invalid = {"valid": False, "invalid_reason": "bad capture"}
        cached = {ladder[0]: self._record(2.0), ladder[-1]: invalid}
        result = perf.resolution_capacity(
            ladder, cached, lambda resolution: self._record(10.0), 16.0,
            "bottleneck", "p99")
        self.assertEqual(result["status"], "inconclusive")
        cached = {ladder[0]: self._record(2.0),
                  ladder[-1]: self._record(40.0)}
        called = []

        def invalid_middle(resolution):
            called.append(resolution)
            return invalid

        result = perf.resolution_capacity(
            ladder, cached, invalid_middle, 16.0, "bottleneck", "p99")
        self.assertEqual(result["status"], "inconclusive")
        self.assertIn("search capture invalid", result["reason"])
        self.assertEqual(len(called), 1)

        cached = {ladder[0]: self._record(2.0),
                  ladder[-1]: self._record(40.0)}
        result = perf.resolution_capacity(
            ladder, cached,
            lambda resolution: {"valid": True,
                                "gpu": {"p99_ms": resolution[0] / 100.0}},
            16.0, "gpu", "p99")
        self.assertEqual(result["status"], "bracketed")
        self.assertEqual(result["highest_pass"]["resolution"], [1440, 810])
        self.assertEqual(result["first_fail"]["resolution"], [1600, 900])


class LogAndEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="gfx_log_test_")
        self.root = Path(self.temporary.name)
        self.variant = self.root / "variant.json"
        self.variant.write_text("{}\n", encoding="utf-8")
        self.asset_root = self.root / "assets"
        self.asset_root.mkdir()
        self.args = types.SimpleNamespace(
            warmup=20, frames=10, repeats=1, timeout=30.0,
            simulation_fps=60.0, budget_fps=60.0, seed=424242)

    def tearDown(self):
        self.temporary.cleanup()

    def valid_log(self, models=2, width=1280, height=720, capacity=True,
                  close_frame=8, failure=None, editor_close=True):
        lines = [
            "<10:00:00.000000000> [ INFO ] MAIN: virtual=%dx%d window=1024x768 render=%dx%d filter=0" % (
                width, height, width, height),
            '<10:00:00.100000000> [NOTICE] HW_REPORT: vendor="Test" renderer="Test GPU" version="1.0" glsl="3.30"',
            "<10:00:00.100000000> [NOTICE] HW_REPORT: gl=3.3 es=0 shader=330",
            '<10:00:00.100000000> [NOTICE] HW_REPORT: tier=recommended reason="fixture"',
            "<10:00:00.200000000> [ INFO ] [GFX] Model loaded in 99 ms: startup.glb (pre-preset)",
            "<10:00:01.000000000> [ INFO ] [GFX] Loading preset (new schema) from %s" % self.variant,
            "<10:00:01.002000000> [ INFO ] [GFX] GFX_PRESET: assetRoot=%s" % self.asset_root,
            "<10:00:01.003000000> [ INFO ] [GFX] GFX_PRESET: schema=v2 assetRoot=%s comments=1" % self.asset_root,
            "<10:00:01.004000000> [ INFO ] GFX_PRESET: comments=1 v2=1",
            "<10:00:01.005000000> [ INFO ] GFX_PRESET: Preset loaded",
            "<10:00:01.010000000> [ INFO ] [GFX] Model loaded in 2 ms: a.glb (meshes=1 vcount=3)",
            "<10:00:01.015000000> [ INFO ] [GFX] Model loaded in 5 ms: b.glb (meshes=1 vcount=4)",
            "<10:00:01.020000000> [NOTICE] [GFX] RT_MEMORY: +1.000 MB (640x360 fmt=0x881a depth=1) total 1.000 MB",
            "<10:00:01.030000000> [NOTICE] [GFX] RT_MEMORY: +2.500 MB (1280x720 fmt=0x881a depth=1) total 3.500 MB",
            "<10:00:01.040000000> [NOTICE] [GFX] qualityPreset=3 cascaded to filter=5 shader=2 msaa=4 lod=-0.5",
        ]
        if capacity:
            lines.append(
                "<10:00:01.050000000> [NOTICE] GFX_PRESET_STUB")
            lines.append(
                "GFX_CAPACITY_AUDIT: frame=7 preset=%s models=2 loaded=2 "
                "lights=1 activeLights=1 planar=0" % self.variant)
        if editor_close:
            lines.append(
                "<10:00:01.100000000> [ INFO ] EDITOR_SYSTEM: closed frame=%d"
                % close_frame)
        if failure:
            lines.append(failure)
        return "\n".join(lines) + "\n"

    def test_valid_log_parse_ignores_pre_preset_models(self):
        parsed = perf.parse_capture_log(
            self.valid_log(), self.variant, self.asset_root, (1280, 720),
            self.args, 2)
        self.assertEqual(parsed["schema"], "v2")
        self.assertEqual(parsed["comments"], 1)
        self.assertEqual(parsed["preset_load"]["model_load_events"], 2)
        self.assertEqual(parsed["preset_load"]["model_load_ms_total"], 7)
        self.assertEqual(parsed["preset_load"]["model_load_ms_max"], 5)
        self.assertAlmostEqual(
            parsed["preset_load"]["log_interval_ms"], 5.0, places=3)
        self.assertEqual(parsed["window"]["render"], [1280, 720])
        self.assertEqual(parsed["window"]["window"], [1024, 768])
        self.assertEqual(parsed["memory"]["render_target_peak_bytes"],
                         int(round(3.5 * 1024 * 1024)))
        self.assertEqual(parsed["memory"]["render_target_allocations"], 2)
        self.assertEqual(parsed["hardware"]["renderer"], "Test GPU")
        self.assertEqual(parsed["hardware"]["tier"], "recommended")
        self.assertEqual(parsed["editor_close_frame"], 8)
        self.assertEqual(parsed["capacity_audit"]["loaded"], 2)
        self.assertFalse(parsed["observations"]["pbr_quality_raised"])
        self.assertIn("qualityPreset=3", parsed["observations"][
            "quality_cascade"])
        rollback = self.valid_log().replace(
            "<10:00:01.005000000> [ INFO ] GFX_PRESET: Preset loaded",
            "<10:00:00.999000000> [ INFO ] GFX_PRESET: Preset loaded")
        parsed = perf.parse_capture_log(
            rollback, self.variant, self.asset_root, (1280, 720),
            self.args, 2)
        self.assertIsNone(parsed["preset_load"]["log_interval_ms"])
        midnight = self.valid_log().replace(
            "<10:00:01.000000000> [ INFO ] [GFX] Loading preset (new schema)",
            "<23:59:59.999000000> [ INFO ] [GFX] Loading preset (new schema)"
        ).replace(
            "<10:00:01.005000000> [ INFO ] GFX_PRESET: Preset loaded",
            "<00:00:00.001000000> [ INFO ] GFX_PRESET: Preset loaded")
        parsed = perf.parse_capture_log(
            midnight, self.variant, self.asset_root, (1280, 720),
            self.args, 2)
        self.assertAlmostEqual(
            parsed["preset_load"]["log_interval_ms"], 2.0, places=3)

    def test_log_validation_rejections(self):
        cases = [
            ("missing loaded marker", self.valid_log().replace(
                "GFX_PRESET: Preset loaded", "GFX_PRESET: nothing"),
             "Preset loaded"),
            ("wrong path", self.valid_log().replace(
                str(self.variant), str(self.root / "other.json")),
             "path mismatch"),
            ("wrong render size", self.valid_log(width=640),
             "effective render extent"),
            ("missing editor close", self.valid_log(editor_close=False),
             "editor close"),
            ("late editor close", self.valid_log(close_frame=21),
             "after warmup"),
            ("model count mismatch", self.valid_log(),
             "loaded model events"),
            ("failure marker", self.valid_log(
                failure="Model load FAILED: broken.glb"),
             "failure marker"),
            ("repeated capacity", self.valid_log() +
             "GFX_CAPACITY_AUDIT: frame=7 preset=%s models=2 loaded=2 "
             "lights=1 activeLights=1 planar=0\n" % self.variant,
             "repeated"),
        ]
        for label, log, expected in cases:
            with self.subTest(label=label):
                expected_models = 3 if label == "model count mismatch" else 2
                with self.assertRaisesRegex(perf.CaptureError, expected):
                    perf.parse_capture_log(
                        log, self.variant, self.asset_root, (1280, 720),
                        self.args, expected_models)
        bad_capacity = self.valid_log().replace("loaded=2", "loaded=1")
        with self.assertRaisesRegex(perf.CaptureError, "partial model load"):
            perf.parse_capture_log(
                bad_capacity, self.variant, self.asset_root, (1280, 720),
                self.args, 2)
        late_capacity = self.valid_log().replace("frame=7", "frame=21")
        with self.assertRaisesRegex(perf.CaptureError, "after warmup"):
            perf.parse_capture_log(
                late_capacity, self.variant, self.asset_root, (1280, 720),
                self.args, 2)

    def test_environment_and_command_contract(self):
        variant = self.root / "variant.json"
        environment = perf.build_engine_environment(
            variant, self.root / "cpu.csv", self.root / "gpu.csv",
            self.root / "missing-settings.json", self.root / "cache",
            types.SimpleNamespace(
                warmup=20, frames=10, simulation_fps=50.0, budget_fps=60.0,
                seed=7),
            (1280, 720))
        self.assertEqual(environment["GX_FIXED_DT"], "%.12f" % (1.0 / 50.0))
        self.assertEqual(environment["GX_FRAMES"], "46")
        self.assertEqual(environment["GX_AUDIT_WINDOW"], "hidden")
        self.assertEqual(environment["GX_TOOLS_CLOSE_AT"], "8")
        self.assertEqual(environment["GX_BENCHMARK_UNCAPPED"], "1")
        self.assertEqual(environment["GX_BENCHMARK_NO_FLUSH"], "1")
        self.assertEqual(environment["GX_T_HUD"], "0")
        self.assertEqual(environment["GX_WINDOW_TRACE"], "1")
        self.assertEqual(environment["GX_RT_MEMORY"], "1")
        self.assertEqual(environment["GX_HW_REPORT"], "1")
        self.assertEqual(environment["GX_GFX_PRESET_LOAD"], str(variant))
        self.assertNotIn("GX_AUDIT_ONSCREEN", environment)
        self.assertEqual(environment["GX_NO_SETTINGS_SAVE"], "1")
        self.assertEqual(environment["GX_SHADER_CACHE_DIR"],
                         str(self.root / "cache"))
        command = perf.build_engine_command(
            "/bin/true", self.root / "gpu.csv",
            types.SimpleNamespace(seed=7), (1280, 720))
        self.assertEqual(command[0], "/bin/true")
        for token in ("--gfx", "--gfx-editor", "--virtualWidth", "1280",
                      "--virtualHeight", "720", "--screenWidth", "1024",
                      "--screenHeight", "768", "--seed", "7",
                      "--gfx-profile=%s" % (self.root / "gpu.csv")):
            self.assertIn(token, command)

    def test_ambient_hooks_do_not_leak_into_environment(self):
        ambient = {
            "GX_T_SSR": "1",
            "GX_SCREENSHOT_DIR": "/tmp/stale",
            "GX_AUDIT_ONSCREEN": "1",
            "GX_FIXED_DT": "0.5",
            "GX_BENCHMARK_CPU_CSV": "/tmp/stale.csv",
        }
        with mock.patch.dict(os.environ, ambient, clear=False):
            environment = perf.build_engine_environment(
                self.variant, self.root / "cpu.csv", self.root / "gpu.csv",
                self.root / "settings.json", self.root / "cache",
                self.args, (640, 360))
        self.assertNotIn("GX_T_SSR", environment)
        self.assertNotIn("GX_SCREENSHOT_DIR", environment)
        self.assertNotIn("GX_AUDIT_ONSCREEN", environment)
        self.assertIn("GX_AUDIT_WINDOW", environment)
        self.assertEqual(environment["GX_AUDIT_WINDOW"], "hidden")
        self.assertEqual(environment["GX_BENCHMARK_CPU_CSV"],
                         str(self.root / "cpu.csv"))


class ReportingAndCliTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="gfx_report_test_")
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def _args(self, **overrides):
        values = {
            "preset": [], "profiles": "minimal", "resolutions": "640x360",
            "views": "all", "search_resolution": False, "search_min": "640x360",
            "search_max": "1280x720", "search_step": 320,
            "budget_fps": 60.0, "simulation_fps": 60.0,
            "budget_percentile": "p99", "budget_stream": "bottleneck",
            "warmup": 20, "frames": 10, "repeats": 2, "seed": 7,
            "timeout": 30.0, "binary": "/bin/true", "output": str(
                self.root / "out"), "quick": False, "keep_work": False,
            "run": False,
        }
        values.update(overrides)
        return types.SimpleNamespace(**values)

    def test_plan_requires_run_and_does_not_create_output(self):
        preset, _ = make_preset(self.root / "project",
                                camera=camera_dict((0, 0, 5)))
        output = self.root / "out"
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = perf.main([
                "--preset", "map=%s" % preset,
                "--profiles", "minimal",
                "--resolutions", "640x360",
                "--no-search-resolution",
                "--binary", "/nonexistent/benchmark",
                "--output", str(output),
            ])
        self.assertEqual(code, 0)
        text = stream.getvalue()
        self.assertIn("GFX-PERFORMANCE-AUDIT: PLAN", text)
        self.assertIn("planned captures: 1", text)
        self.assertIn("workload map", text)
        self.assertNotIn(str(preset), text)
        self.assertFalse(output.exists())

    def test_argument_validation_rejects_bad_values(self):
        args = self._args(preset=["map=/tmp/x.json"])
        args.warmup = 7
        with self.assertRaisesRegex(RuntimeError, "warmup"):
            perf.validate_arguments(args)
        args = self._args(preset=["map=/tmp/x.json"])
        args.budget_fps = float("nan")
        with self.assertRaisesRegex(RuntimeError, "budget-fps"):
            perf.validate_arguments(args)
        args = self._args(preset=["map=/tmp/x.json"], run=True,
                          binary="/nonexistent/binary")
        with self.assertRaisesRegex(RuntimeError, "missing executable"):
            perf.validate_arguments(args)
        args = self._args(preset=["map=/tmp/x.json"], search_resolution=True,
                          search_min="640x360", search_max="1024x768")
        with self.assertRaisesRegex(RuntimeError, "aspect ratio"):
            perf.validate_arguments(args)
        args = self._args(preset=[])
        with self.assertRaisesRegex(RuntimeError, "at least one --preset"):
            perf.validate_arguments(args)

    def test_build_report_and_markdown_redact_paths(self):
        preset, _ = make_preset(self.root / "project",
                                camera=camera_dict((0, 0, 5)))
        spec = perf.read_preset_spec("map=%s" % preset, 0)
        condition = condition_record((640, 360))
        profile_run = {
            "name": "minimal",
            "conditions": {(640, 360): condition},
            "capacities": {"minimal": {
                "status": "bracketed",
                "budget_stream": "bottleneck",
                "budget_percentile": "p99",
                "budget_ms": 16.6667,
                "highest_pass": {"resolution": [640, 360],
                                 "metric_ms": 5.0},
                "first_fail": {"resolution": [800, 450],
                               "metric_ms": 20.0},
            }},
        }
        runs = [{
            "views": [{
                "label": "default", "source": "camera",
                "camera": camera_dict((0, 0, 5)),
                "profiles": [profile_run],
            }],
            "profiles": {"default": [profile_run]},
        }]
        args = self._args(search_resolution=True)
        binary = self.root / "binary"
        binary.write_bytes(b"fixture binary")
        report = perf.build_report(
            args, [spec], ["minimal"], [(640, 360)],
            [(640, 360), (800, 450)], runs, binary)
        self.assertEqual(report["schema"], perf.SCHEMA)
        self.assertTrue(report["advisory"])
        self.assertTrue(report["all_captures_valid"])
        self.assertEqual(report["invalid_capture_count"], 0)
        self.assertEqual(report["summary"][0]["median_fps"],
                         condition["fps"]["median_fps"])
        markdown = perf.render_markdown(report)
        self.assertIn("Median FPS", markdown)
        self.assertIn("1% low", markdown)
        self.assertIn("dynamic preview", markdown)
        self.assertIn("bracketed", markdown)
        serialized = json.dumps(report) + markdown
        self.assertNotIn(str(preset), serialized)
        self.assertNotIn(str(binary), serialized)
        self.assertNotIn(str(self.root), serialized)

    def test_invalid_capture_is_marked_not_counted_as_fps(self):
        spec = {
            "label": "map",
            "preset_sha256": "a" * 64,
            "preset_bytes": 10,
            "format": "v1",
            "map_stats": {
                "models": 0, "unique_model_assets": 0, "meshes": 0,
                "triangles": 0, "vertices": 0, "geometry_complete": True,
                "lights": 0, "cameras": 0, "textures": 0,
                "glb_light_definitions": 0,
                "uv2_coverage": {"primitives": 0, "with_uv2": 0,
                                 "all_uv2": False},
                "static_lightmap_configured_models": 0,
                "asset_count": 0, "asset_bytes": 0,
                "asset_manifest_sha256": "b" * 64, "assets": [],
                "models_detail": [], "missing_assets": [],
                "missing_asset_count": 0,
            },
            "views": [{"label": "default"}],
        }
        invalid = perf.invalid_condition((640, 360), "preset load failed")
        profile_run = {
            "name": "minimal",
            "conditions": {(640, 360): invalid},
            "capacities": {"minimal": None},
        }
        runs = [{
            "views": [{"label": "default", "source": "camera",
                       "camera": None, "profiles": [profile_run]}],
            "profiles": {"default": [profile_run]},
        }]
        report = perf.build_report(
            self._args(), [spec], ["minimal"], [(640, 360)], None, runs,
            self.root / "binary")
        self.assertFalse(report["all_captures_valid"])
        self.assertEqual(report["invalid_capture_count"], 1)
        self.assertFalse(report["summary"][0]["valid"])
        self.assertNotIn("median_fps", report["summary"][0])


class SourceContractTests(unittest.TestCase):
    def test_lean_preset_load_hook_stays_available(self):
        source = (ROOT / "src" / "tools" / "gfx" / "gfx_editor.cpp").read_text(
            encoding="utf-8")
        start = source.index("static gX_I0 gfx_preset_headless_hooks(")
        lean_guard = source.index("#ifndef GX_LEAN_RELEASE", start)
        region = source[start:lean_guard]
        self.assertIn("#ifdef GX_LEAN_RELEASE", region)
        self.assertIn("GX_GFX_PRESET_LOAD", region)
        self.assertIn("gfx_preset_load(gfx);", region)
        self.assertIn("s_headlessPresetLoadDone = 1;", region)


if __name__ == "__main__":
    unittest.main()
