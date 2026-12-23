#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I197 — the coverage verdict must reject wrong extents, invisible
#   effects, sparse writes and alpha drift through the live judge.
#ai: GX-I287 — identical-control reuse validates producer/consumer identity,
#   explicit fault activation and reference-vs-reuse image equivalence.

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import audit_common as audit
import gfx_post_coverage_check as gate
import gfx_post_reject_check as reject


class CoverageVerdictTests(unittest.TestCase):
    def setUp(self):
        self.off = np.full((100, 100, 4), 0.4, dtype=np.float32)
        self.off[..., 3] = 1.0
        self.on = self.off.copy()
        self.on[25:75, 25:75, :3] = 0.8

    def judge(self, off=None, on=None, width=100, height=100):
        return gate.judge_coverage(
            "fixture", self.off if off is None else off,
            self.on if on is None else on, width, height)

    def test_visible_patch_passes(self):
        failures, metrics = self.judge()
        self.assertEqual(failures, [])
        self.assertGreater(metrics["changed"], gate.CHANGED_FLOOR)

    def test_invisible_effect_fails(self):
        failures, _ = self.judge(on=self.off.copy())
        self.assertTrue(any("invisible" in item for item in failures), failures)

    def test_sparse_write_fails(self):
        sparse = self.off.copy()
        sparse[0, 0, :3] = 1.0
        failures, _ = self.judge(on=sparse)
        self.assertTrue(any("coverage" in item for item in failures), failures)

    def test_alpha_drift_fails(self):
        drifted = self.on.copy()
        drifted[..., 3] = 0.5
        failures, _ = self.judge(on=drifted)
        self.assertTrue(any("alpha" in item for item in failures), failures)

    def test_wrong_extent_fails(self):
        failures, _ = self.judge(width=101, height=100)
        self.assertTrue(any("extent" in item for item in failures), failures)

    def test_mismatched_shapes_fail(self):
        failures, _ = self.judge(on=self.on[:50])
        self.assertTrue(any("extent" in item for item in failures), failures)

    #ai: GX-I197 — the live gate must cover the final RGB filters and their
    #   rejected-copy arms, not only motion blur and DOF.
    def test_final_filters_and_rejected_copy_are_covered(self):
        source = Path(gate.__file__).read_text(encoding="utf-8")
        for needle in ("palette", "interlace", "GX_T_PALETTE_BLIT_FAIL",
                       "GX_T_INTERLACE_BLIT_FAIL"):
            self.assertIn(needle, source)

    #ai: GX-I197 — the live gate proves both bloom blur programs cached
    #   non-negative locations.
    def test_bloom_h_v_locations_are_probed(self):
        source = Path(gate.__file__).read_text(encoding="utf-8")
        for needle in ("BLOOM_LOCS_RE", "bloom H/V locations incomplete"):
            self.assertIn(needle, source)

    #ai: GX-I287 — the gate exposes the opt-in reuse/compare pilot and a
    #   failure-only explicit final-filter rejection trace.
    def test_control_reuse_pilot_and_fault_trace_are_wired(self):
        source = Path(gate.__file__).read_text(encoding="utf-8")
        for needle in ("--reuse-controls", "--compare-controls",
                       "POST_COVERAGE_RUN", "POST_COVERAGE_COMPARE",
                       "validate_reused_control", "judge_fault_activation",
                       "FINAL_FILTER_COPY_RE", "judge_rejected_copy"):
            self.assertIn(needle, source)
        pipeline = (Path(gate.__file__).resolve().parents[1]
                    / "src/renderer/gfx/gfx_pipeline.c").read_text(
                        encoding="utf-8")
        for needle in ("FINAL_FILTER_COPY: filter=palette",
                       "FINAL_FILTER_COPY: filter=interlace",
                       "rejected=1 injected=%d"):
            self.assertIn(needle, pipeline)


def small_frames(effect=False):
    base = np.full((4, 4, 4), 0.4, dtype=np.float32)
    base[..., 3] = 1.0
    if effect:
        base[1:3, 1:3, :3] = 0.8
    return {frame: base.copy() for frame in reject.EXPECTED_FRAMES}


class SyntheticRecordMixin:
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(
            audit.audit_cache, "build_input_digest",
            return_value="fixture-inputs")
        patcher.start()
        self.addCleanup(patcher.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def make_record(self, name, root, extra, frames=None, *, width=4,
                    height=4, renderer="llvmpipe", request_id=None,
                    request_env=None, frame_digest=None,
                    dump_records=None, log_extra="", log=None):
        frames = small_frames() if frames is None else frames
        environment = (reject.probe_env(extra) if request_env is None
                       else request_env)
        if request_id is None:
            request_id = audit.capture_identity(
                "--showcase", environment, width=width, height=height, fps=60)
        if dump_records is None:
            dump_records = tuple(
                (frame, width, height) for frame in reject.EXPECTED_FRAMES)
        if log is None:
            log = (
                f"Renderer: {renderer}\n"
                + "".join(
                    f"RT_DUMP: postfx frame={frame} {width}x{height} "
                    f"channels=4\n"
                    for frame, _, _ in dump_records)
                + log_extra)
        return reject.CaptureRecord(
            name=name, root=Path(root), directory=Path(root) / name,
            request_env=environment, request_id=request_id,
            renderer=renderer, width=width, height=height, frames=frames,
            frame_digest=(reject.capture_digest(frames)
                          if frame_digest is None else frame_digest),
            dump_records=dump_records, log=log)


class FaultActivationTests(unittest.TestCase):
    def test_matching_injected_trace_passes(self):
        log = ("FINAL_FILTER_COPY: filter=palette frame=20 "
               "rejected=1 injected=1\n")
        failures, metrics = gate.judge_fault_activation(
            "palette", log, "palette")
        self.assertEqual(failures, [])
        self.assertEqual(metrics["target_frame"], 20)
        self.assertEqual(metrics["injected"], 1)

    def test_missing_wrong_filter_wrong_frame_and_uninjected_fail(self):
        valid = ("FINAL_FILTER_COPY: filter=palette frame=20 "
                 "rejected=1 injected=1")
        cases = (
            "",
            "no trace",
            valid.replace("filter=palette", "filter=interlace"),
            valid.replace("frame=20", "frame=19"),
            valid.replace("injected=1", "injected=0"),
            valid.replace("rejected=1", "rejected=0"),
            "FINAL_FILTER_COPY: filter=palette frame=20",
        )
        for log in cases:
            with self.subTest(log=log):
                failures, _ = gate.judge_fault_activation(
                    "palette", log, "palette")
                self.assertTrue(failures)


class RejectedCopyVerdictTests(unittest.TestCase):
    def setUp(self):
        self.control = np.full((100, 100, 4), 0.4, dtype=np.float32)
        self.control[..., 3] = 1.0

    def test_identical_rejected_copy_passes(self):
        failures, metrics = gate.judge_rejected_copy(
            "reject", self.control, self.control.copy())
        self.assertEqual(failures, [])
        self.assertEqual(metrics["rgb"], 0.0)
        self.assertEqual(metrics["alpha"], 0.0)

    def test_sparse_partial_write_fails_below_mean_tolerance(self):
        partial = self.control.copy()
        partial[0, 0, 0] += 0.01
        failures, metrics = gate.judge_rejected_copy(
            "partial", self.control, partial)
        self.assertLess(metrics["rgb"], gate.REJECT_TOLERANCE)
        self.assertGreater(metrics["rgb_max"], gate.REJECT_TOLERANCE)
        self.assertTrue(any("rejected copy published" in item
                            for item in failures), failures)

    def test_alpha_drift_and_corrupt_values_fail(self):
        drift = self.control.copy()
        drift[0, 0, 3] = 0.99
        failures, _ = gate.judge_rejected_copy(
            "alpha", self.control, drift)
        self.assertTrue(any("rejected copy published" in item
                            for item in failures), failures)
        corrupt = self.control.copy()
        corrupt[0, 0, 0] = np.nan
        failures, _ = gate.judge_rejected_copy(
            "corrupt", self.control, corrupt)
        self.assertTrue(any("invalid" in item for item in failures), failures)

    def test_wrong_extent_fails(self):
        failures, _ = gate.judge_rejected_copy(
            "extent", self.control, self.control[:50])
        self.assertTrue(any("extent" in item for item in failures), failures)

    def test_coverage_judge_rejects_non_finite_frames(self):
        off = np.full((100, 100, 4), 0.4, dtype=np.float32)
        on = off.copy()
        on[..., 2] = np.nan
        failures, _ = gate.judge_coverage("nan", off, on, 100, 100)
        self.assertTrue(any("non-finite" in item for item in failures),
                        failures)


class CaptureRecordValidationTests(SyntheticRecordMixin, unittest.TestCase):
    EXTRA = {"GX_T_PALETTE_MODE": "0", "GX_GFX_TRANSPARENT_BG": "1"}

    def setUp(self):
        super().setUp()
        self.record = self.make_record(
            "palette_off", self.root, self.EXTRA)
        self.env = reject.probe_env(self.EXTRA)

    def validate(self, record=None, **kwargs):
        parameters = {
            "root": self.root, "expected_env": self.env,
            "width": 4, "height": 4,
        }
        parameters.update(kwargs)
        return (self.record if record is None else record).validate(
            **parameters)

    def test_valid_capture_record_passes(self):
        self.assertIs(self.validate(), self.record)

    def test_wrong_frame_rejected(self):
        frames = small_frames()
        frames[reject.TARGET_FRAME + 5] = frames.pop(reject.TARGET_FRAME)
        record = self.make_record(
            "wrong_frame", self.root, self.EXTRA, frames,
            frame_digest="0" * 64)
        with self.assertRaisesRegex(RuntimeError, "expected present frames"):
            self.validate(record)
        bad_log = self.make_record(
            "wrong_dump", self.root, self.EXTRA,
            log=(self.record.log.replace("frame=20", "frame=22")))
        with self.assertRaisesRegex(RuntimeError, "producer dump records"):
            self.validate(bad_log)
        mismatch = self.make_record("dump_mismatch", self.root, self.EXTRA)
        mismatch.dump_records = ((19, 4, 4), (22, 4, 4), (21, 4, 4))
        with self.assertRaisesRegex(RuntimeError, "producer dump record"):
            self.validate(mismatch)

    def test_wrong_renderer_rejected(self):
        record = self.make_record(
            "wrong_renderer", self.root, self.EXTRA, renderer="zink",
            log="Renderer: zink\n")
        with self.assertRaisesRegex(RuntimeError, "not llvmpipe"):
            self.validate(record)
        missing = self.make_record("no_renderer", self.root, self.EXTRA)
        missing.log = missing.log.replace("Renderer: llvmpipe\n", "")
        with self.assertRaisesRegex(RuntimeError, "renderer producer record"):
            self.validate(missing)

    def test_wrong_extent_rejected(self):
        frames = small_frames()
        frames[reject.TARGET_FRAME] = np.zeros((5, 4, 4), dtype=np.float32)
        record = self.make_record("extent", self.root, self.EXTRA, frames)
        with self.assertRaisesRegex(RuntimeError, "extent 4x5 != 4x4"):
            self.validate(record)
        wrong_size = self.make_record(
            "size", self.root, self.EXTRA,
            log=self.record.log.replace("4x4", "5x4"))
        with self.assertRaisesRegex(RuntimeError, "extent 5x4 != 4x4"):
            self.validate(wrong_size)

    def test_nonfinite_and_digest_mismatch_rejected(self):
        frames = small_frames()
        frames[reject.TARGET_FRAME][0, 0, 0] = np.inf
        corrupt = self.make_record(
            "nonfinite", self.root, self.EXTRA, frames)
        with self.assertRaisesRegex(RuntimeError, "non-finite"):
            self.validate(corrupt)
        stale = self.make_record(
            "digest", self.root, self.EXTRA, frame_digest="0" * 64)
        with self.assertRaisesRegex(RuntimeError, "content digest mismatch"):
            self.validate(stale)
        mutated = self.make_record("digest_mutated", self.root, self.EXTRA)
        mutated.frames[reject.TARGET_FRAME][0, 0, 0] += 0.25
        with self.assertRaisesRegex(RuntimeError, "content digest mismatch"):
            self.validate(mutated)

    def test_corrupt_present_file_rejected(self):
        bad = self.root / "bad.gxrt"
        bad.write_bytes(b"not-a-gxrt")
        with self.assertRaisesRegex(RuntimeError, "invalid present dump"):
            reject.read_present(bad)
        header = b"GXRTF32\0" + (4).to_bytes(4, "little") * 3
        bad.write_bytes(header + b"\0" * 8)
        with self.assertRaisesRegex(RuntimeError, "invalid present dump"):
            reject.read_present(bad)
        values = np.zeros(4 * 4 * 4, dtype="<f4")
        values[0] = np.nan
        bad.write_bytes(header + values.tobytes())
        with self.assertRaisesRegex(RuntimeError, "non-finite"):
            reject.read_present(bad)

    def test_stale_capture_directory_rejected(self):
        reject.fresh_capture_directory(self.root, "stale")
        with self.assertRaisesRegex(RuntimeError, "already exists"):
            reject.fresh_capture_directory(self.root, "stale")

    def test_mismatched_config_identity_and_stale_root_rejected(self):
        other_env = reject.probe_env(
            {**self.EXTRA, "GX_T_DITHER_MODE": "1"})
        with self.assertRaisesRegex(RuntimeError, "config mismatch"):
            self.validate(expected_env=other_env)
        forged = self.make_record(
            "forged", self.root, self.EXTRA, request_id="deadbeef")
        with self.assertRaisesRegex(RuntimeError, "request identity mismatch"):
            self.validate(forged)
        foreign = Path(tempfile.mkdtemp())
        self.addCleanup(foreign.rmdir)
        foreign_record = self.make_record(
            "foreign", foreign, self.EXTRA)
        with self.assertRaisesRegex(RuntimeError, "current run root"):
            self.validate(foreign_record)

    def test_missing_or_invalid_reused_control_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "reused control missing"):
            gate.validate_reused_control(
                "palette", None, root=self.root, expected_env=self.env)
        with self.assertRaisesRegex(RuntimeError, "record invalid"):
            gate.validate_reused_control(
                "palette", {"name": "palette_off"}, root=self.root,
                expected_env=self.env)
        with self.assertRaisesRegex(RuntimeError, "stale"):
            gate.validate_reused_control(
                "palette", self.record, root=self.root / "other",
                expected_env=self.env)

    def test_unexpected_exit_fails_without_retry(self):
        result = subprocess.CompletedProcess(
            ["gX_build"], 7, stdout="boom")
        with mock.patch.object(
                reject.audit, "run_scene", return_value=result) as run:
            with self.assertRaisesRegex(RuntimeError, "process failed"):
                reject.capture_record(
                    self.root, "exit_fail", self.EXTRA,
                    width=4, height=4)
        self.assertEqual(run.call_count, 1)


class ReuseFlowTests(SyntheticRecordMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.width_patch = mock.patch.object(gate, "WIDTH", 4)
        self.height_patch = mock.patch.object(gate, "HEIGHT", 4)
        self.width_patch.start()
        self.height_patch.start()
        self.addCleanup(self.width_patch.stop)
        self.addCleanup(self.height_patch.stop)
        self.calls = []

    def fake_capture(self, root, name, extra, width=4, height=4):
        self.calls.append(name)
        log_extra = "BLOOM_LOCS: h=(0,0,0) v=(0,0,0)\n"
        if name == "palette_reject_fail":
            log_extra += (
                "FINAL_FILTER_COPY: filter=palette frame=20 "
                "rejected=1 injected=1\n")
        elif name == "interlace_reject_fail":
            log_extra += (
                "FINAL_FILTER_COPY: filter=interlace frame=20 "
                "rejected=1 injected=1\n")
        frames = small_frames(effect=name.endswith("_on"))
        return self.make_record(
            name, root, extra, frames, width=width, height=height,
            log_extra=log_extra)

    def run_mode(self, reuse):
        self.calls = []
        with mock.patch.object(
                reject, "capture_record", side_effect=self.fake_capture):
            result = gate.run_checks(self.root, reuse=reuse)
        return result

    def test_reference_mode_runs_twelve_independent_launches(self):
        result = self.run_mode(False)
        self.assertEqual(result["mode"], "reference")
        self.assertEqual(result["launches"], 12)
        self.assertEqual(len(self.calls), 12)
        self.assertEqual(result["reuses"], [])
        self.assertIn("palette_reject_off", result["records"])
        self.assertIn("interlace_reject_off", result["records"])
        self.assertEqual(result["order"], [
            "motionblur_off", "motionblur_on", "dof_off", "dof_on",
            "palette_off", "palette_on", "interlace_off", "interlace_on",
            "palette_reject_off", "palette_reject_fail",
            "interlace_reject_off", "interlace_reject_fail",
        ])

    def test_reuse_mode_runs_ten_launches_and_records_two_links(self):
        result = self.run_mode(True)
        self.assertEqual(result["mode"], "reuse")
        self.assertEqual(result["launches"], 10)
        self.assertEqual(len(self.calls), 10)
        self.assertNotIn("palette_reject_off", result["records"])
        self.assertNotIn("interlace_reject_off", result["records"])
        self.assertIn("palette_reject_fail", result["records"])
        self.assertIn("interlace_reject_fail", result["records"])
        links = [(item["producer"], item["consumer"])
                 for item in result["reuses"]]
        self.assertEqual(links, [
            ("palette_off", "palette_reject"),
            ("interlace_off", "interlace_reject"),
        ])
        for item in result["reuses"]:
            self.assertEqual(len(item["request_id"]), 64)
            self.assertEqual(len(item["frame_digest"]), 64)
        self.assertIn("palette_reject", result["checks"])
        self.assertIn("interlace_reject", result["checks"])

    def test_reuse_rejects_wrong_control_and_missing_control(self):
        session = gate.CaptureSession(self.root)
        common = {"GX_T_PALETTE_MODE": "1", "GX_T_DITHER_MODE": "0",
                  "GX_T_INTERLACE_MODE": "0",
                  "GX_GFX_TRANSPARENT_BG": "1"}
        wrong = self.make_record(
            "wrong_control", self.root,
            {**common, "GX_T_PALETTE_MODE": "1"})
        with self.assertRaisesRegex(RuntimeError, "config mismatch"):
            gate.check_rejected_copy(
                session, "palette", common, "GX_T_PALETTE_MODE",
                "GX_T_PALETTE_BLIT_FAIL", control=wrong)
        missing = self.make_record(
            "missing_control", self.root,
            {**common, "GX_T_PALETTE_MODE": "0"})
        gate.validate_reused_control(
            "palette", missing, root=self.root,
            expected_env=reject.probe_env(
                {**common, "GX_T_PALETTE_MODE": "0"}))
        with self.assertRaisesRegex(RuntimeError, "record invalid"):
            gate.validate_reused_control(
                "palette", object(), root=self.root,
                expected_env=reject.probe_env(common))

    def test_compare_enforces_launch_counts_and_exact_reference_frames(self):
        self.root_reference = self.root / "reference"
        self.root_reuse = self.root / "reuse"
        self.root_reference.mkdir()
        self.root_reuse.mkdir()
        with mock.patch.object(
                reject, "capture_record", side_effect=self.fake_capture):
            reference = gate.run_checks(self.root_reference, reuse=False)
        with mock.patch.object(
                reject, "capture_record", side_effect=self.fake_capture):
            reuse = gate.run_checks(self.root_reuse, reuse=True)
        failures, detail = gate.compare_runs(reference, reuse)
        self.assertEqual(failures, [])
        self.assertEqual(set(detail), {
            "reference_palette_controls",
            "reference_interlace_controls",
            "shared_palette_control",
            "shared_interlace_control",
            "palette_rejected_fail",
            "interlace_rejected_fail",
        })
        self.assertTrue(all(item["max_abs_delta"] == 0.0
                            for item in detail.values()))
        self.assertTrue(all(item["same_digest"]
                            for item in detail.values()))
        changed = reuse["records"]["palette_off"].frames[
            reject.TARGET_FRAME].copy()
        changed[0, 0, 0] += 0.25
        reuse["records"]["palette_off"].frames[reject.TARGET_FRAME] = changed
        failures, _ = gate.compare_runs(reference, reuse)
        self.assertTrue(any("shared_palette_control" in item
                            for item in failures), failures)
        del reuse["records"]["interlace_off"]
        failures, _ = gate.compare_runs(reference, reuse)
        self.assertTrue(any("shared_interlace_control: capture missing"
                            in item for item in failures), failures)

    def test_report_summary_contains_identity_not_private_paths(self):
        result = self.run_mode(True)
        summary = gate.summarize_run(result)
        encoded = str(summary)
        self.assertNotIn(str(self.root), encoded)
        self.assertIn("request_id", summary["records"]["palette_off"])
        self.assertIn("frame_digest", summary["records"]["palette_off"])
        self.assertEqual(len(summary["reuses"]), 2)


if __name__ == "__main__":
    unittest.main()
