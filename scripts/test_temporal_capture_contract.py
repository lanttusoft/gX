#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I205 — display-free controls for the temporal capture timeline, the
#   GIF delay mapping and the manifest negative cases.
import copy
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

import temporal_capture as capture


ROOT = Path(__file__).resolve().parents[1]
MAIN_UPDATE = ROOT / "src/main_update.c"
GFX_PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
TOOL = ROOT / "scripts/temporal_capture.py"
GATE = ROOT / "scripts/temporal_capture_check.py"
GATES = ROOT / "gates.toml"
MAKEFILE = ROOT / "Makefile"
DOC = ROOT / "docs/temporal_capture.md"


def gxrt(path, width, height, channels):
    path.parent.mkdir(parents=True, exist_ok=True)
    header = struct.pack("<8sIII", b"GXRTF32\x00", width, height, channels)
    path.write_bytes(header + b"\0" * width * height * channels * 4)


def frame(index, path, sim, wall, dt, width=2, height=2):
    return {
        "index": index,
        "frame": 8 + index,
        "sim_time": sim,
        "wall_time": wall,
        "dt": dt,
        "path": path,
        "width": width,
        "height": height,
        "camera": {
            "position": [0.0, 0.0, 0.0],
            "target": [0.0, 0.0, 0.0],
            "up": [0.0, 1.0, 0.0],
            "fovy": 45.0,
            "projection": 0,
        },
    }


class TemporalCaptureContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main_update = MAIN_UPDATE.read_text()
        cls.gfx_pipeline = GFX_PIPELINE.read_text()
        cls.tool = TOOL.read_text()
        cls.gate = GATE.read_text()

    def test_engine_timeline_is_debug_only(self):
        for token in ("#ifndef GX_LEAN_RELEASE", "GX_TEMPORAL_CAPTURE",
                      "GX_CAPTURE_FRAMES", "GX_CAPTURE_EVERY",
                      "capture.json", "camera.render3D",
                      "gX_FrameTime_Get", "maindata.loop = false"):
            self.assertIn(token, self.main_update)
        for token in ("GX_T_AOV_DUMP", "GX_T_POSTFX_DUMP",
                      "gX_RendererGFX_Velocity_Current",
                      "GX_GFX_PRESENT_BEAUTY", "aov_color",
                      "aov_normal", "aov_depth", "aov_velocity",
                      "GX_RT_DUMP_EVERY", "Pass_Dump_AovBundle",
                      "#ifndef GX_LEAN_RELEASE"):
            self.assertIn(token, self.gfx_pipeline)

    def test_tool_accepts_aov_passes(self):
        for token in ("--aov", "GX_T_AOV_DUMP", "GX_RT_DUMP_DIR",
                      "GX_RT_DUMP_EVERY", "GX_T_POSTFX_DUMP",
                      "attach_passes", "validate_gxrt", "validate_pass_bundle",
                      "beauty_source", "postfx_", "linear_color",
                      "aov_color", "aov_normal", "aov_depth", "aov_velocity",
                      "\"passes\""):
            self.assertIn(token, self.tool)

    def test_tool_validates_and_publishes_gif(self):
        for token in ("capture.json", "animation.gif", "capture.summary.json",
                      "frame_delays_cs", "validate_capture", "validate_gif",
                      "ffconcat_text", "build_video", "probe_video",
                      "probe_frames", "frame timestamps", "validate_video",
                      "animation.mp4", "ffmpeg", "ffprobe",
                      "option framerate 1000",
                      "camera_moved", "--validate-only", "--video", "--taa",
                      "\"request\"", "\"taa\": bool(args.taa)", "clean=True"):
            self.assertIn(token, self.tool)
        self.assertIn("TEMPORAL_CAPTURE_CHECK: PASS", self.gate)
        self.assertIn("repeat=exact", self.gate)
        self.assertIn("negative", self.gate)

    def test_delay_mapping(self):
        frames = [frame(0, "a", 0.0, 0.0, 1.0 / 30.0),
                  frame(1, "b", 1.0, 1.0, 1.0 / 24.0),
                  frame(2, "c", 2.0, 2.0, 0.001),
                  frame(3, "d", 3.0, 3.0, 1000.0)]
        self.assertEqual(capture.frame_delays_cs(frames), [3, 4, 2, 65535])
        with self.assertRaises(capture.CaptureError):
            capture.frame_delays_cs([frame(0, "e", 0.0, 0.0, 0.0)])

    def test_ffconcat_timing(self):
        manifest = {
            "frames": [
                frame(0, "frames/000000.png", 0.0, 0.0, 0.033),
                frame(1, "frames/000001.png", 0.033, 0.033, 0.041),
            ],
        }
        text = capture.ffconcat_text(manifest)
        self.assertIn("ffconcat version 1.0", text)
        self.assertIn("file 'frames/000000.png'", text)
        self.assertIn("duration 0.033000000", text)
        self.assertIn("duration 0.041000000", text)
        self.assertIn("option framerate 1000", text)

    def test_manifest_validation_and_negatives(self):
        with tempfile.TemporaryDirectory(
                prefix="temporal_contract_", dir="/tmp/opencode") as temporary:
            out = Path(temporary)
            (out / "frames").mkdir()
            for name in ("000000.png", "000001.png"):
                Image.new("RGB", (2, 2), (0, 0, 0)).save(out / "frames" / name)
            manifest = {
                "schema_version": 1,
                "mode": "fixed",
                "source": "backbuffer",
                "width": 2,
                "height": 2,
                "frame_count": 2,
                "every": 1,
                "start_frame": 8,
                "loop": 0,
                "camera": {"source": "showcase-orbit"},
                "frames": [
                    frame(0, "frames/000000.png", 0.0, 0.0, 0.033),
                    frame(1, "frames/000001.png", 0.033, 0.033, 0.033),
                ],
            }
            result = capture.validate_capture(out, manifest)
            self.assertEqual(result["frame_count"], 2)
            self.assertEqual(result["delays_cs"], [3, 3])

            bad = copy.deepcopy(manifest)
            bad["frames"][1]["path"] = "frames/missing.png"
            with self.assertRaises(capture.CaptureError):
                capture.validate_capture(out, bad)

            bad = copy.deepcopy(manifest)
            bad["frames"][1]["sim_time"] = -1.0
            with self.assertRaises(capture.CaptureError):
                capture.validate_capture(out, bad)

            bad = copy.deepcopy(manifest)
            bad["frames"][1]["index"] = 0
            with self.assertRaises(capture.CaptureError):
                capture.validate_capture(out, bad)

            bad = copy.deepcopy(manifest)
            bad["frames"][0]["width"] = 3
            with self.assertRaises(capture.CaptureError):
                capture.validate_capture(out, bad)

    def test_aov_manifest_passes(self):
        with tempfile.TemporaryDirectory(
                prefix="temporal_aov_", dir="/tmp/opencode") as temporary:
            out = Path(temporary)
            (out / "frames").mkdir()
            for name in ("000000.png", "000001.png"):
                Image.new("RGB", (2, 2), (0, 0, 0)).save(out / "frames" / name)
            frames = [
                frame(0, "frames/000000.png", 0.0, 0.0, 0.033),
                frame(1, "frames/000001.png", 0.033, 0.033, 0.033),
            ]
            for item in frames:
                gxrt(out / f"passes/aov_color_{8 + item['index']:06d}.gxrt",
                     2, 2, 4)
                gxrt(out / f"passes/aov_normal_{8 + item['index']:06d}.gxrt",
                     2, 2, 4)
                gxrt(out / f"passes/aov_depth_{8 + item['index']:06d}.gxrt",
                     2, 2, 1)
                gxrt(out / f"passes/aov_velocity_{8 + item['index']:06d}.gxrt",
                     2, 2, 4)
                gxrt(out / f"passes/postfx_{8 + item['index']:06d}.gxrt",
                     2, 2, 4)
            manifest = {
                "schema_version": 1,
                "mode": "fixed",
                "source": "backbuffer",
                "width": 2,
                "height": 2,
                "frame_count": 2,
                "every": 1,
                "start_frame": 8,
                "loop": 0,
                "camera": {"source": "showcase-orbit"},
                "frames": frames,
            }
            capture.attach_passes(out, manifest)
            self.assertTrue((out / "capture.json").is_file())
            self.assertEqual(manifest["passes"]["names"],
                             ["linear_color", "normal", "depth", "velocity"])
            result = capture.validate_capture(out, manifest)
            self.assertEqual(result["passes"],
                             ["linear_color", "normal", "depth", "velocity"])
            self.assertEqual(result["pass_files"], 8)

            legacy_dir = out / "legacy"
            legacy_frames = []
            for index in range(2):
                files = {}
                for name, stem, channels in (
                        ("linear_color", "aov_color", 4),
                        ("normal", "aov_normal", 4),
                        ("depth", "aov_depth", 1)):
                    relative = f"passes/{stem}_{8 + index:06d}.gxrt"
                    gxrt(legacy_dir / relative, 2, 2, channels)
                    files[name] = relative
                legacy_frames.append({
                    "index": index, "frame": 8 + index, "passes": files,
                })
            legacy = {
                "schema_version": 1, "mode": "fixed", "source": "backbuffer",
                "width": 2, "height": 2, "frame_count": 2, "every": 1,
                "start_frame": 8, "loop": 0, "camera": {},
                "passes": {
                    "schema_version": 1, "source": "gxrt",
                    "names": ["linear_color", "normal", "depth"],
                    "channels": {"linear_color": 4, "normal": 4,
                                 "depth": 1},
                    "encoding": {
                        "linear_color": "linear HDR",
                        "normal": "encoded RGB 0..1",
                        "depth": "raw depth",
                    },
                    "rendering": {"ssr": 1, "ssr_normals": 1},
                },
                "frames": legacy_frames,
            }
            legacy_names, legacy_files = capture.validate_pass_bundle(
                legacy_dir, legacy)
            self.assertEqual(legacy_names,
                             ["linear_color", "normal", "depth"])
            self.assertEqual(legacy_files, 6)

            beauty = out / manifest["frames"][0]["path"]
            original = beauty.read_bytes()
            Image.new("RGB", (2, 2), (255, 0, 0)).save(beauty)
            with self.assertRaises(capture.CaptureError):
                capture.validate_capture(out, manifest)
            beauty.write_bytes(original)

            bad = copy.deepcopy(manifest)
            bad["frames"][0]["passes"]["normal"] = \
                "passes/aov_color_000009.gxrt"
            with self.assertRaises(capture.CaptureError):
                capture.validate_capture(out, bad)

            (out / "passes/aov_depth_000009.gxrt").unlink()
            with self.assertRaises(capture.CaptureError):
                capture.validate_capture(out, manifest)

            gxrt(out / "passes/aov_depth_000009.gxrt", 3, 2, 1)
            with self.assertRaises(capture.CaptureError):
                capture.validate_capture(out, manifest)

            gxrt(out / "passes/aov_depth_000009.gxrt", 2, 2, 4)
            with self.assertRaises(capture.CaptureError):
                capture.validate_capture(out, manifest)

            gxrt(out / "passes/aov_depth_000009.gxrt", 2, 2, 1)
            bad = copy.deepcopy(manifest)
            del bad["frames"][1]["passes"]["depth"]
            with self.assertRaises(capture.CaptureError):
                capture.validate_capture(out, bad)

    def capture_args(self, out, **overrides):
        values = dict(
            out=out, force=False, frames=2, start=8, every=1, loop=0,
            scene="--showcase-minimal", spin=4.0, yaw=None, pitch=None,
            dist=None, fps=30.0, width=2, height=2,
            binary=Path("/nonexistent"), timeout=1, no_gif=True,
            video=False, taa=False, aov=True)
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_capture_request_bounds_and_fresh_passes(self):
        with tempfile.TemporaryDirectory(
                prefix="temporal_bounds_", dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            with self.assertRaises(capture.CaptureError):
                capture.run_capture(self.capture_args(root / "zero", start=0))
            with self.assertRaises(capture.CaptureError):
                capture.run_capture(self.capture_args(root / "many", frames=601))
            with self.assertRaises(capture.CaptureError):
                capture.run_capture(self.capture_args(root / "stride", every=61))
            stale = root / "stale"
            (stale / "passes").mkdir(parents=True)
            (stale / "passes/old.gxrt").write_bytes(b"old")
            with self.assertRaises(capture.CaptureError):
                capture.run_capture(self.capture_args(stale))

    def test_gate_and_docs_registered(self):
        self.assertIn("[gate.temporal-capture]", GATES.read_text())
        self.assertIn("temporal-capture-check", MAKEFILE.read_text())
        doc = DOC.read_text()
        self.assertIn("capture.json", doc)
        self.assertIn("camera", doc)
        self.assertIn("GIF", doc)


if __name__ == "__main__":
    unittest.main()
