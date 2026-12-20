#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I190 — display-free controls for fresh HDR producer records and the
#    shared CPU-derived alpha coverage guard used by the oracle gates.
from pathlib import Path
import tempfile
import unittest

import numpy as np

import audit_common as audit
import oracle_cpu_path as oracle
import oracle_gpu_check as gpu
import oracle_surface_detail_check as detail


ROOT = Path(__file__).resolve().parents[1]


class OracleHdrContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        audit.SCRATCH.mkdir(parents=True, exist_ok=True)

    def test_producer_record_and_fresh_file_are_required(self):
        with tempfile.TemporaryDirectory(
                prefix="oracle-hdr-contract-", dir=audit.SCRATCH) as temp:
            path = Path(temp) / "scene.bin"
            with self.assertRaises(RuntimeError):
                audit.require_hdr_dump("", str(path), 40, 48, 32)
            path.write_bytes(b"GXHDR1")
            with self.assertRaises(RuntimeError):
                audit.require_hdr_dump(
                    f"HDRDUMP path={path} size=1x1 frame=1",
                    str(path), 40, 48, 32)
            audit.require_hdr_dump(
                f"HDRDUMP path={path} size=48x32 frame=40",
                str(path), 40, 48, 32)

    def test_every_hdr_capture_requires_a_fresh_producer_record(self):
        for name in ("oracle_hdr_check.py", "oracle_gpu_check.py"):
            source = (ROOT / "scripts" / name).read_text()
            self.assertIn("os.remove(target)", source)
            self.assertIn("require_hdr_dump", source)
            self.assertIn("fresh_capture_root", source)
        for name in ("oracle_gpu_multibounce_check.py",
                     "oracle_gpu_reflection_check.py",
                     "oracle_gpu_reference_check.py"):
            source = (ROOT / "scripts" / name).read_text()
            self.assertIn("fresh_capture_root", source)
            self.assertIn("enabled=False", source)

    def test_multi_frame_hdr_dump_is_debug_only_and_paired(self):
        source = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.assertIn("gX_RendererGFX_DumpHDRFrames", source)
        self.assertIn(
            "if (gX_RendererGFX_DumpHDRFrames(gfx)) return;", source)
        self.assertIn(
            "strchr((const char *)FrameHook, ',')", source)
        self.assertIn(
            "strchr((const char *)PathHook, ',')", source)
        self.assertIn(
            'gX_TraceLog_GFX(gX_LOG_NOTICE,\n'
            '                                "HDRDUMP path=%s size=%ux%u frame=%d"',
            source)

    def test_shared_coverage_guard_rejects_interior_dropout(self):
        bvh, _ = oracle.make_scene(matte_fixture=False)
        aov = oracle.surface_aovs(bvh, gpu.WIDTH, gpu.HEIGHT)
        interior = detail.erode(aov["coverage"], 1)
        self.assertGreater(int(interior.sum()), 0)

        image = np.ones((gpu.HEIGHT, gpu.WIDTH, 4), dtype=np.float32)
        alpha = image[::-1, :, 3]
        alpha[aov["coverage"]] = 0.5

        gate, mask, _ = gpu.coverage_guard(bvh, image)
        self.assertEqual(gate["depth_unexplained_count"], 0)
        self.assertGreater(int(mask.sum()), 0)

        y, x = np.argwhere(interior)[0]
        alpha[y, x] = 1.0
        gate, _, _ = gpu.coverage_guard(bvh, image)
        self.assertEqual(gate["depth_unexplained_count"], 1)


if __name__ == "__main__":
    unittest.main()
