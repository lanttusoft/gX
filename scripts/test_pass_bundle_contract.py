#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I207 — display-free controls for the M×N pass-grid compositor:
#   row-major placement, fit, text values, layout manifest and sequence GIF.
import json
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

import pass_bundle


def frame(index):
    return {
        "index": index,
        "frame": 8 + index,
        "sim_time": index * 0.033333,
        "wall_time": index * 0.033333,
        "dt": 0.033333,
        "camera": {
            "position": [1.0, 2.0, 3.0],
            "target": [0.0, 0.0, 0.0],
            "up": [0.0, 1.0, 0.0],
            "fovy": 45.0,
            "projection": 0,
        },
    }


class PassBundleContract(unittest.TestCase):
    def test_grid_and_cells(self):
        self.assertEqual(pass_bundle.parse_grid("2x2"), (2, 2))
        self.assertEqual(pass_bundle.parse_grid("3x1"), (3, 1))
        with self.assertRaises(pass_bundle.PassBundleError):
            pass_bundle.parse_grid("2")
        with self.assertRaises(pass_bundle.PassBundleError):
            pass_bundle.parse_cells("color,normal", 2, 2)
        self.assertEqual(
            pass_bundle.cell_rect(3, 2, 2, 10, 20), (10, 20, 10, 20))

    def test_row_major_composition(self):
        with tempfile.TemporaryDirectory(
                prefix="pass_grid_", dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            passes = {}
            for name, color in (("color", (255, 0, 0)),
                                ("normal", (0, 255, 0)),
                                ("depth", (0, 0, 255))):
                path = root / (name + ".png")
                Image.new("RGB", (8, 8), color).save(path)
                passes[name] = path
            cells = ["color", "normal", "depth", "text"]
            image = pass_bundle.compose_frame(
                passes, cells, 2, 2, 64, 64, "contain", frame(0),
                False, pass_bundle.load_font(8), 8)
            self.assertEqual(image.size, (128, 128))
            self.assertEqual(image.getpixel((10, 10)), (255, 0, 0))
            self.assertEqual(image.getpixel((74, 10)), (0, 255, 0))
            self.assertEqual(image.getpixel((10, 74)), (0, 0, 255))
            text = image.crop((66, 66, 128, 128))
            self.assertIsNotNone(text.getbbox())

    def test_gxrt_conversion(self):
        with tempfile.TemporaryDirectory(
                prefix="gxrt_", dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            normal = np.zeros((2, 2, 4), dtype="<f4")
            normal[..., 0] = 0.75
            normal[..., 1] = 0.25
            normal[..., 2] = 0.5
            path = root / "normal_000001.gxrt"
            path.write_bytes(struct.pack("<8sIII", b"GXRTF32\x00", 2, 2, 4)
                             + normal.tobytes())
            image = pass_bundle.gxrt_to_image(path, "normal")
            self.assertEqual(image.size, (2, 2))
            self.assertGreater(image.getpixel((0, 0))[0], 180)
            depth = np.array([[[0.0], [0.5]], [[1.0], [0.25]]],
                             dtype="<f4")
            path = root / "depth_000001.gxrt"
            path.write_bytes(struct.pack("<8sIII", b"GXRTF32\x00", 2, 2, 1)
                             + depth.tobytes())
            image = pass_bundle.gxrt_to_image(path, "depth")
            # GXRT rows are GL bottom-up; the reader flips them top-down.
            self.assertEqual(image.getpixel((0, 1))[0], 255)
            self.assertEqual(image.getpixel((0, 0))[0], 0)
            color = np.ones((2, 2, 4), dtype="<f4")
            path = root / "color_000001.gxrt"
            path.write_bytes(struct.pack("<8sIII", b"GXRTF32\x00", 2, 2, 4)
                             + color.tobytes())
            image = pass_bundle.gxrt_to_image(path, "linear_color")
            self.assertGreater(image.getpixel((0, 0))[0], 150)
            bad = root / "bad.gxrt"
            bad.write_bytes(b"not a dump")
            with self.assertRaises(pass_bundle.PassBundleError):
                pass_bundle.gxrt_to_image(bad, "normal")

    def test_text_lines_and_layout(self):
        lines = pass_bundle.text_lines(
            frame(2), 2, 2, ["color", "normal", "depth", "text"])
        text = "\n".join(lines)
        self.assertIn("frame 10", text)
        self.assertIn("cam (1.000, 2.000, 3.000)", text)
        self.assertIn("grid 2x2", text)
        self.assertIn("normal: encoded RGB 0..1", text)
        static = "\n".join(pass_bundle.text_lines(
            {"frame": 8, "camera": {"source": "RT dumps"}},
            2, 2, ["color", "normal", "depth", "text"]))
        self.assertIn("frame 8", static)
        self.assertIn("camera RT dumps", static)
        self.assertNotIn("sim ", static)
        self.assertNotIn("wall ", static)
        self.assertNotIn("dt ", static)
        layout = pass_bundle.layout_document(
            2, 2, ["color", "blank", "depth", "text"], 64, 64,
            "contain", {}, "out.png")
        self.assertEqual(layout["rows"], 2)
        self.assertEqual(layout["width"], 128)
        self.assertEqual(layout["cells"][1]["kind"], "blank")
        self.assertEqual(layout["cells"][3]["kind"], "text")

    def test_compose_cli_and_missing_pass(self):
        with tempfile.TemporaryDirectory(
                prefix="pass_cli_", dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            color = root / "color.png"
            normal = root / "normal.png"
            depth = root / "depth.png"
            Image.new("RGB", (8, 8), (255, 0, 0)).save(color)
            Image.new("RGB", (8, 8), (0, 255, 0)).save(normal)
            Image.new("RGB", (8, 8), (0, 0, 255)).save(depth)
            out = root / "grid.png"
            result = pass_bundle.main([
                "compose", "--grid", "2x2",
                "--cells", "color,normal,depth,text",
                "--color", str(color), "--normal", str(normal),
                "--depth", str(depth), "--out", str(out),
                "--cell-width", "64", "--cell-height", "64",
                "--no-labels"])
            self.assertEqual(result, 0)
            self.assertTrue(out.is_file())
            layout = json.loads(out.with_suffix(".json").read_text())
            self.assertEqual(layout["cells"][0]["name"], "color")
            result = pass_bundle.main([
                "compose", "--grid", "2x2",
                "--cells", "color,normal,depth,text",
                "--color", str(color), "--normal", str(normal),
                "--out", str(root / "bad.png"),
                "--cell-width", "64", "--cell-height", "64"])
            self.assertEqual(result, 1)

    def test_sequence_uses_manifest_passes(self):
        with tempfile.TemporaryDirectory(
                prefix="pass_manifest_", dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            manifest_frames = []
            for index in range(2):
                passes = {}
                for name, color in (("linear_color", (255, 0, 0)),
                                    ("normal", (0, 255, 0)),
                                    ("depth", (0, 0, 255))):
                    directory = root / "passes"
                    directory.mkdir(parents=True, exist_ok=True)
                    stem = "aov_color" if name == "linear_color" else \
                        f"aov_{name}"
                    path = directory / f"{stem}_{8 + index:06d}.png"
                    Image.new("RGB", (8, 8), color).save(path)
                    passes[name] = f"passes/{path.name}"
                record = frame(index)
                record["path"] = f"frames/{index:06d}.png"
                record["passes"] = passes
                manifest_frames.append(record)
            manifest = root / "capture.json"
            manifest.write_text(json.dumps({
                "schema_version": 1, "width": 8, "height": 8,
                "frame_count": 2, "every": 1, "start_frame": 8,
                "loop": 0, "camera": {},
                "passes": {
                    "schema_version": 1, "source": "gxrt",
                    "names": ["linear_color", "normal", "depth"],
                    "channels": {"linear_color": 4, "normal": 4,
                                 "depth": 1},
                },
                "frames": manifest_frames,
            }))
            out = root / "sequence"
            result = pass_bundle.main([
                "sequence", "--grid", "2x2",
                "--cells", "linear_color,normal,depth,text",
                "--manifest", str(manifest),
                "--out", str(out),
                "--cell-width", "64", "--cell-height", "64",
                "--no-labels", "--no-video"])
            self.assertEqual(result, 0)
            layout = json.loads((out / "grid.json").read_text())
            self.assertEqual(layout["frame_count"], 2)
            self.assertEqual(layout["passes"]["names"],
                             ["linear_color", "normal", "depth"])
            with Image.open(out / "frames/000000.png") as image:
                self.assertEqual(image.getpixel((10, 10)), (255, 0, 0))
                self.assertEqual(image.getpixel((74, 10)), (0, 255, 0))
                self.assertEqual(image.getpixel((10, 74)), (0, 0, 255))

    def test_sequence_gif(self):
        with tempfile.TemporaryDirectory(
                prefix="pass_seq_", dir="/tmp/opencode") as temporary:
            root = Path(temporary)
            manifest_frames = []
            for index in range(2):
                for name, color in (("color", (255, 0, 0)),
                                    ("normal", (0, 255, 0)),
                                    ("depth", (0, 0, 255))):
                    directory = root / name / "frames"
                    directory.mkdir(parents=True, exist_ok=True)
                    Image.new("RGB", (8, 8), color).save(
                        directory / f"{index:06d}.png")
                record = frame(index)
                record["path"] = f"frames/{index:06d}.png"
                manifest_frames.append(record)
            manifest = root / "capture.json"
            manifest.write_text(json.dumps({
                "schema_version": 1, "width": 8, "height": 8,
                "frame_count": 2, "every": 1, "start_frame": 8,
                "loop": 0, "camera": {},
                "frames": manifest_frames,
            }))
            out = root / "sequence"
            result = pass_bundle.main([
                "sequence", "--grid", "2x2",
                "--cells", "color,normal,depth,text",
                "--manifest", str(manifest),
                "--color-dir", str(root / "color"),
                "--normal-dir", str(root / "normal"),
                "--depth-dir", str(root / "depth"),
                "--out", str(out),
                "--cell-width", "64", "--cell-height", "64",
                "--no-labels", "--no-video"])
            self.assertEqual(result, 0)
            self.assertTrue((out / "frames/000000.png").is_file())
            self.assertTrue((out / "frames/000001.png").is_file())
            self.assertTrue((out / "animation.gif").is_file())
            layout = json.loads((out / "grid.json").read_text())
            self.assertEqual(layout["frame_count"], 2)


if __name__ == "__main__":
    unittest.main()
