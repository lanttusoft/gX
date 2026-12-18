# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: native timing contracts pin enum/table identity, unchanged pass execution order and frame-matched benchmark windows.
import csv
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import gfx_benchmark as benchmark
import gfx_capacity_benchmark as capacity


ROOT = Path(__file__).resolve().parents[1]
#ai: native/CSV probes share the harness-neutral scratch override used by existing audits.
SCRATCH = benchmark.audit.SCRATCH
SCRATCH.mkdir(parents=True, exist_ok=True)


def pass_contract(source):
    enum = source[source.index("typedef enum gX_GFX_PassId"):source.index("} gX_GFX_PassId;")]
    identifiers = re.findall(r"^\s*(PASS_[A-Z_]+)", enum, re.M)
    table = source[source.index("static const gX_GFX_Pass s_gfxPasses"):source.index("static gX_I0 Pass_RunRange")]
    names = re.findall(r'\{"([a-z_]+)"', table)
    return identifiers[:-1], names


PASS_ENTRY_RE = re.compile(
    r'\{\s*"([a-z_]+)"\s*,\s*([A-Za-z_][A-Za-z0-9_]*|NULL)\s*,\s*'
    r'([A-Za-z_][A-Za-z0-9_]*)\s*,\s*"([^"]*)"\s*,\s*"([^"]*)"\s*\}',
    re.S)

#ai: GX-I224 P2-1 — independent ordered pass table contract (name, predicate,
#    callback, reads, writes), not derived from the production table.
EXPECTED_PASSES = [
    ("shadow", "NULL", "Pass_Run_Shadow", "models", "sun.map,csm,pointarray"),
    ("reflections", "NULL", "Pass_Run_Reflections", "models,sky", "planar,cubemap"),
    ("scene_setup", "NULL", "Pass_Run_SceneSetup", "-", "LDR,sky,seed,second.rt"),
    ("planar_owner", "Pass_On_PlanarOwner", "Pass_Run_PlanarOwner", "models", "planarOwner"),
    ("clusters", "NULL", "Pass_Run_Clusters", "lights", "tile grid"),
    ("opaque", "NULL", "Pass_Run_Opaque", "models", "second.rt"),
    ("terrain", "NULL", "Pass_Run_Terrain", "-", "second.rt depth"),
    ("velocity", "NULL", "Pass_Run_Velocity", "VP matrices", "velocity.map"),
    ("resolve", "NULL", "Pass_Run_Resolve", "hdrMSAA", "hdrScene"),
    ("raymarch_depth", "Pass_On_RaymarchDepth", "Pass_Run_RaymarchDepth",
     "SDF,camera,hdrScene depth-test", "hdrScene color,depth"),
    ("water", "NULL", "Pass_Run_Water", "hdrScene,cube,planar", "hdrScene"),
    ("labels", "NULL", "Pass_Run_Labels", "-", "hdrScene"),
    ("transparent", "NULL", "Pass_Run_Transparent", "hdrScene",
     "hdrScene,refractionBg"),
    ("oracle_gpu", "Pass_On_OracleGPU", "Pass_Run_OracleGPU",
     "hdrScene,models", "hdrScene"),
    ("ssr_inputs", "NULL", "Pass_Run_SsrInputs", "hdrScene",
     "normalMap,mips,skyLut,fogLut,hiz"),
    ("ssr", "NULL", "Pass_Run_Ssr", "hdrScene,hiz,LUTs", "ssr.map"),
    ("ssr_vis", "Pass_On_SsrVis", "Pass_Run_SsrVis", "ssr.map", "hdrScene"),
    ("scene_copy", "Pass_On_SceneCopy", "Pass_Run_SceneCopy", "hdrScene/LDR",
     "bloom.scene/ssrScene"),
    ("ssr_resolve", "Pass_On_SsrResolve", "Pass_Run_SsrResolve",
     "ssr.map,ssrScene", "bloom.ssrScene"),
    ("reflection_source", "NULL", "Pass_Run_ReflectionSource",
     "material,ssr.map", "reflectionSource"),
    ("ssgi", "Pass_On_Ssgi", "Pass_Run_Ssgi", "hdrScene.depth,color",
     "ssgi.map,accum"),
    ("fog", "Pass_On_OptionalPost", "Pass_Run_Fog",
     "hdrScene/ssrScene,depth", "fogVolume.genMap"),
    ("bloom", "NULL", "Pass_Run_Bloom", "hdrScene/ssrScene", "bloom.scene"),
    ("diffraction", "Pass_On_Diffraction", "Pass_Run_Diffraction",
     "hdrComposite", "hdrComposite,diffraction.map"),
    ("godray", "Pass_On_OptionalPost", "Pass_Run_Godray",
     "hdrComposite,depth", "hdrComposite"),
    ("display", "NULL", "Pass_Run_Display", "hdrComposite/hdrScene",
     "bloom.scene"),
    ("lensflare", "Pass_On_OptionalPost", "Pass_Run_Lensflare",
     "displayTarget,sceneColorLDR,hdrScene.depth", "displayTarget"),
    ("ssr_comp", "Pass_On_SsrComp", "Pass_Run_SsrComp", "ssr.map",
     "bloom.scene"),
    ("posttarget", "Pass_On_PostTarget", "Pass_Run_PostTarget", "outputRT",
     "compositeTarget"),
    ("depthvis", "Pass_On_DepthVis", "Pass_Run_DepthVis", "depth",
     "bloom.scene/hdrScene"),
    ("present", "NULL", "Pass_Run_Present", "bloom.scene/hdr/LDR", "canvas"),
    ("scene_mask", "Pass_On_SceneMask", "Pass_Run_SceneMask",
     "hdrScene.depth", "canvas alpha"),
    ("particles", "Pass_On_Particles", "Pass_Run_Particles",
     "compositeTarget", "compositeTarget"),
    ("weather", "Pass_On_Weather", "Pass_Run_Weather", "compositeTarget",
     "compositeTarget"),
    ("splat", "Pass_On_Splat", "Pass_Run_Splat", "compositeTarget",
     "compositeTarget"),
    ("motionblur", "Pass_On_MotionBlur", "Pass_Run_MotionBlur",
     "compositeTarget", "compositeTarget"),
    ("dof", "Pass_On_Dof", "Pass_Run_Dof", "compositeTarget",
     "compositeTarget"),
    ("taa", "Pass_On_Taa", "Pass_Run_Taa", "compositeTarget",
     "compositeTarget"),
    ("ssao", "Pass_On_Ssao", "Pass_Run_Ssao", "hdrScene.depth", "hdrScene"),
    ("contact", "Pass_On_Contact", "Pass_Run_Contact", "hdrScene.depth",
     "contact.map"),
    ("oracle_preview", "Pass_On_OraclePreview", "Pass_Run_OraclePreview",
     "rayPreview,raster.present", "canvas.preview"),
    ("overlays", "NULL", "Pass_Run_Overlays", "-", "overlayTgt"),
    ("hud", "NULL", "Pass_Run_Hud", "-", "overlayTgt"),
    ("palette", "Pass_On_Palette", "Pass_Run_Palette", "canvas,sceneColorLDR",
     "canvas"),
    ("interlace", "Pass_On_Interlace", "Pass_Run_Interlace",
     "canvas,sceneColorLDR", "canvas"),
    ("rtview", "Pass_On_RtView", "Pass_Run_RtView", "debug RT", "canvas"),
]


def parse_pass_entries(source):
    identifiers, names = pass_contract(source)
    table = source[source.index("static const gX_GFX_Pass s_gfxPasses"):
                   source.index("static gX_I0 Pass_RunRange")]
    entries = PASS_ENTRY_RE.findall(table)
    declared_rows = len(re.findall(r'\{"', table))
    return identifiers, names, entries, declared_rows


def validate_pass_contract(source, expected=EXPECTED_PASSES):
    identifiers, names, entries, declared_rows = parse_pass_entries(source)
    if len(entries) != declared_rows:
        raise AssertionError(
            f"unparsed pass rows: entries={len(entries)} declared={declared_rows}")
    if len(entries) != len(expected):
        raise AssertionError(
            f"pass count {len(entries)} != expected {len(expected)}")
    if len(identifiers) != len(entries):
        raise AssertionError(
            f"enum count {len(identifiers)} != table count {len(entries)}")
    entry_names = [entry[0] for entry in entries]
    if len(set(entry_names)) != len(entry_names):
        raise AssertionError(f"duplicate pass name in {entry_names}")
    enum_names = [name.removeprefix("PASS_").lower() for name in identifiers]
    if enum_names != entry_names or names != entry_names:
        raise AssertionError("pass enum/name order mismatch")
    for index, (entry, want) in enumerate(zip(entries, expected)):
        if tuple(entry) != tuple(want):
            raise AssertionError(
                f"pass {index} contract drift: got {entry} expected {want}")


class ProfilePassContract(unittest.TestCase):
    def setUp(self):
        self.source = (ROOT / "src/renderer/gfx/gfx_pipeline.c").read_text()
        self.identifiers, self.names = pass_contract(self.source)

    def test_enum_matches_execution_table(self):
        self.assertEqual([name.removeprefix("PASS_").lower() for name in self.identifiers], self.names)

    def test_ordered_callbacks_and_predicates_pinned(self):
        validate_pass_contract(self.source)

    def mutate_table(self, transform):
        start = self.source.index("static const gX_GFX_Pass s_gfxPasses")
        end = self.source.index("static gX_I0 Pass_RunRange")
        table = self.source[start:end]
        mutated = transform(table)
        self.assertNotEqual(mutated, table)
        return self.source[:start] + mutated + self.source[end:]

    def table_row(self, table, name):
        for line in table.splitlines(True):
            if line.strip().startswith(f'{{"{name}",'):
                return line
        raise AssertionError(f"missing table row {name}")

    def test_callback_exchange_mutations_fail_contract(self):
        mutations = {
            "fog_bloom_callbacks": lambda table: (
                table.replace("Pass_Run_Fog", "__SWAP__")
                .replace("Pass_Run_Bloom", "Pass_Run_Fog")
                .replace("__SWAP__", "Pass_Run_Bloom")),
            "taa_dof_predicates": lambda table: (
                table.replace("Pass_On_Dof", "__SWAP__")
                .replace("Pass_On_Taa", "Pass_On_Dof")
                .replace("__SWAP__", "Pass_On_Taa")),
        }
        for label, transform in mutations.items():
            with self.subTest(mutation=label):
                mutated = self.mutate_table(transform)
                with self.assertRaisesRegex(AssertionError,
                                            "contract drift"):
                    validate_pass_contract(mutated)

    def test_producer_reorder_duplicate_and_missing_mutations_fail(self):
        def swap_rows(first, second):
            def transform(table):
                row_a = self.table_row(table, first)
                row_b = self.table_row(table, second)
                return (table.replace(row_a, "__ROW_A__", 1)
                        .replace(row_b, row_a, 1)
                        .replace("__ROW_A__", row_b, 1))
            return transform

        def duplicate_row(name):
            def transform(table):
                row = self.table_row(table, name)
                return table.replace(row, row + row, 1)
            return transform

        def remove_row(name):
            def transform(table):
                row = self.table_row(table, name)
                return table.replace(row, "", 1)
            return transform

        mutations = {
            "reorder_fog_bloom": swap_rows("fog", "bloom"),
            "duplicate_scene_copy_producer": duplicate_row("scene_copy"),
            "missing_scene_copy_producer": remove_row("scene_copy"),
            "present_taa_reorder": swap_rows("present", "taa"),
        }
        for label, transform in mutations.items():
            with self.subTest(mutation=label):
                mutated = self.mutate_table(transform)
                with self.assertRaises(AssertionError):
                    validate_pass_contract(mutated)

    def test_every_pass_executes_once_in_existing_order(self):
        draw = self.source[self.source.index("gX_I0 gX_RendererGFX_DrawTo("):]
        ranges = re.findall(r"Pass_RunRange\(gfx, outputRT, (PASS_[A-Z_]+), (PASS_[A-Z_]+)\)", draw)
        identifiers = self.identifiers + ["PASS_COUNT"]
        indices = []
        for start, end in ranges:
            self.assertLess(identifiers.index(start), identifiers.index(end))
            indices.extend(range(identifiers.index(start), identifiers.index(end)))
        self.assertEqual(indices, list(range(len(self.names))))
        self.assertEqual(self.names[10:17],
            ["water", "labels", "transparent", "oracle_gpu",
             "ssr_inputs", "ssr", "ssr_vis"])

    def test_pass_stream_runtime_witness_is_wired(self):
        draw = self.source[self.source.index("static gX_I0 Pass_RunRange"):]
        for token in ("if (!p->enabled || p->enabled(gfx))",
                      "gX_RHI_BufferAudit_BeginPass(p->name)",
                      "gX_RHI_BufferAudit_EndPass()"):
            self.assertIn(token, draw)
        gate = (ROOT / "scripts/planar_scope_check.py").read_text()
        for token in ("GFX_BUFFER_AUDIT frame=",
                      "op=pass_(begin|end)", "PASS_ORDER", "CORE_PASSES",
                      "validate_pass_stream", "require_taa=True",
                      "present_before_taa=yes", "taa_stream"):
            self.assertIn(token, gate)

    def test_ssr_timer_contains_only_actual_ssr_draw(self):
        draw = self.source[self.source.index("gX_I0 gX_RendererGFX_DrawTo("):]
        begin = draw.index("gX_RHI_Query_Timer_Begin(&gfx->timerSSR)")
        end = draw.index("gX_RHI_Query_Timer_End(&gfx->timerSSR)", begin)
        ranges = re.findall(r"Pass_RunRange\(gfx, outputRT, (PASS_[A-Z_]+), (PASS_[A-Z_]+)\)", draw[begin:end])
        self.assertEqual(len(ranges), 1)
        start, finish = ranges[0]
        self.assertEqual(self.names[self.identifiers.index(start):self.identifiers.index(finish)], ["ssr"])

    def test_frame_profile_is_opt_in(self):
        self.assertRegex(self.source, r"if \(arguments\.gfxProfile && !gfx->profileAttempted\)")

    def test_all_profile_intervals_are_bracketed_once(self):
        begin = re.findall(r"Profile_StageBegin\(gfx->profile, (GX_GFX_PROFILE_[A-Z_]+)\)", self.source)
        end = re.findall(r"Profile_StageEnd\(gfx->profile, (GX_GFX_PROFILE_[A-Z_]+)\)", self.source)
        self.assertEqual(begin, end)
        self.assertEqual(len(begin), 20)
        self.assertEqual(len(set(begin)), 20)


class ProfileFrameWindow(unittest.TestCase):
    def rows(self):
        return [dict(frame=i, draw=i - 1, readback_frame=i + 2, total_ms=10.0, ssr_ms=8.0) for i in range(1, 8)]

    def read(self, rows, columns=None):
        with tempfile.TemporaryDirectory(prefix="gfx_profile_csv_", dir=SCRATCH) as directory:
            path = Path(directory) / "gpu.csv"
            with path.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=columns or list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            return benchmark.read_gpu_window(path, 2, 3)

    def test_source_frame_window_not_csv_tail(self):
        values, metadata = self.read(self.rows())
        self.assertEqual(values, [10.0] * 3)
        self.assertEqual(metadata["frame_ids"], [3, 4, 5])
        self.assertEqual(metadata["samples"], 3)

    def test_out_of_order_readbacks_are_sorted_by_source_frame(self):
        values, metadata = self.read(list(reversed(self.rows())))
        self.assertEqual(metadata["frame_ids"], [3, 4, 5])
        self.assertEqual(len(values), 3)

    def test_stage_columns_are_parsed_per_source_frame(self):
        rows = self.rows()
        for row in rows:
            row["opaque_ms"] = float(row["frame"])
            row["ssao_ms"] = float(row["frame"]) * 0.5
        with tempfile.TemporaryDirectory(prefix="gfx_profile_csv_", dir=SCRATCH) as directory:
            path = Path(directory) / "gpu.csv"
            with path.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            totals, stages, metadata = benchmark.read_gpu_profile(path, 2, 3)
        self.assertEqual(totals, [10.0] * 3)
        self.assertEqual(metadata["frame_ids"], [3, 4, 5])
        self.assertEqual(stages["opaque_ms"], [3.0, 4.0, 5.0])
        self.assertEqual(stages["ssao_ms"], [1.5, 2.0, 2.5])
        self.assertEqual(stages["total_ms"], [10.0] * 3)

    def test_missing_source_frame_fails(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            self.read([r for r in self.rows() if r["frame"] != 4])

    def test_duplicate_frame_fails_instead_of_counting_stale_rows(self):
        rows = self.rows()
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            self.read(rows + [dict(rows[3])])

    def test_multiple_draws_per_frame_require_explicit_aggregation(self):
        rows = self.rows()
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            self.read(rows + [dict(rows[3], draw=55)])

    def test_legacy_profile_has_no_frame_identity_contract(self):
        with self.assertRaisesRegex(RuntimeError, "frame identity"):
            self.read([dict(frame=i, total_ms=10) for i in range(1, 8)])

    def test_readback_cannot_precede_source_frame(self):
        rows = self.rows()
        rows[3]["readback_frame"] = 1
        with self.assertRaisesRegex(RuntimeError, "readback"):
            self.read(rows)

    def test_duplicate_draw_ids_fail(self):
        rows = self.rows()
        rows[3]["draw"] = rows[2]["draw"]
        with self.assertRaisesRegex(RuntimeError, "draw"):
            self.read(rows)

    def test_non_finite_or_negative_times_fail(self):
        for value in (float("nan"), float("inf"), -1.0):
            with self.subTest(value=value):
                rows = self.rows()
                rows[3]["ssr_ms"] = value
                with self.assertRaisesRegex(RuntimeError, "timing"):
                    self.read(rows)

    def test_incomplete_timing_row_fails(self):
        rows = self.rows()
        rows[3]["ssr_ms"] = None
        with self.assertRaisesRegex(RuntimeError, "timing"):
            self.read(rows)


class ProfileCpuWindow(unittest.TestCase):
    def read(self, rows):
        with tempfile.TemporaryDirectory(prefix="gfx_cpu_window_", dir=SCRATCH) as directory:
            path = Path(directory) / "cpu.csv"
            with path.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=["frame", "cpu_ms"])
                writer.writeheader()
                writer.writerows(rows)
            return benchmark.read_cpu_window(path, 2, 3)

    def test_drain_frames_are_not_measured(self):
        rows = [dict(frame=i, cpu_ms=float(i)) for i in range(1, 8)]
        self.assertEqual(self.read(rows), [3.0, 4.0, 5.0])

    def test_missing_or_duplicate_measured_frames_fail(self):
        rows = [dict(frame=i, cpu_ms=1.0) for i in range(1, 8)]
        with self.assertRaisesRegex(RuntimeError, "missing"):
            self.read([r for r in rows if r["frame"] != 4])
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            self.read(rows + [dict(rows[3])])

    def test_non_finite_cpu_timing_fails(self):
        rows = [dict(frame=i, cpu_ms=1.0) for i in range(1, 8)]
        rows[3]["cpu_ms"] = float("nan")
        with self.assertRaisesRegex(RuntimeError, "timing"):
            self.read(rows)


class CapacityFixtureContract(unittest.TestCase):
    def row(self, load, cpu_ms, gpu_ms):
        return {
            "load": load,
            "cpu": {"median_ms": cpu_ms, "p95_ms": cpu_ms + 1.0},
            "gpu": {"median_ms": gpu_ms, "p95_ms": gpu_ms + 1.0},
        }

    def test_capacity_interpolates_target_and_half_crossings(self):
        rows = [self.row(0, 2.0, 2.0), self.row(10, 6.0, 6.0),
                self.row(20, 12.0, 12.0), self.row(40, 24.0, 24.0)]
        target = capacity.capacity_for(rows, 16.67, "gpu", "median_ms")
        self.assertEqual(target["status"], "bracketed")
        self.assertEqual(target["last_pass"], 20)
        self.assertEqual(target["first_fail"], 40)
        self.assertAlmostEqual(target["capacity"], 27.7833, places=3)
        self.assertEqual(target["recoveries"], [])
        half = capacity.capacity_for(rows, 33.34, "cpu", "p95_ms")
        self.assertEqual(half["status"], "capped")
        self.assertEqual(half["capacity"], 40)
        capped = capacity.capacity_for(rows, 100.0, "gpu", "median_ms")
        self.assertEqual(capped["status"], "capped")
        self.assertEqual(capped["tested_max"], 40)

    def test_capacity_first_crossing_flags_recoveries_and_baseline(self):
        rows = [self.row(0, 10.0, 10.0), self.row(4, 19.0, 19.0),
                self.row(8, 12.0, 12.0)]
        target = capacity.capacity_for(rows, 16.67, "gpu", "median_ms")
        self.assertEqual(target["status"], "bracketed")
        self.assertEqual(target["capacity"], 2.964)
        self.assertEqual(target["recoveries"],
                         [{"load": 8, "value": 12.0}])
        baseline = capacity.capacity_for(rows[:2], 9.0, "gpu", "p95_ms")
        self.assertEqual(baseline["status"], "below-baseline")
        self.assertEqual(baseline["capacity"], 0)
        self.assertEqual(baseline["baseline_load"], 0)
        self.assertIn("baseline over budget", capacity.capacity_cell(baseline))
        missing = capacity.capacity_for([], 16.67, "gpu", "median_ms")
        self.assertEqual(missing["status"], "no-pass")
        self.assertIsNone(missing["capacity"])
        self.assertIn("missing data", capacity.capacity_cell(missing))
        recovered = capacity.capacity_for(
            [self.row(0, 20.0, 20.0), self.row(4, 10.0, 10.0)],
            16.67, "gpu", "median_ms")
        self.assertEqual(recovered["status"], "below-baseline")
        self.assertEqual(recovered["recoveries"],
                         [{"load": 4, "value": 10.0}])
        self.assertIn("recovered at 4", capacity.recovery_text(recovered))
        nonzero = capacity.capacity_for(
            [self.row(8, 20.0, 20.0), self.row(16, 12.0, 12.0)],
            16.67, "gpu", "median_ms")
        self.assertEqual(nonzero["status"], "below-first-load")
        self.assertIsNone(nonzero["capacity"])
        self.assertEqual(nonzero["baseline_load"], 8)
        self.assertEqual(nonzero["recoveries"],
                         [{"load": 16, "value": 12.0}])
        self.assertIn("< 8 (first tested load over budget)",
                      capacity.capacity_cell(nonzero))

    def test_capacity_fixtures_keep_modes_and_counts_explicit(self):
        assets = SCRATCH / "capacity_fixture.glb"
        lights = capacity.build_document("lights", 4, assets, 16)
        self.assertEqual(len(lights["lights"]), 4)
        self.assertTrue(all(light["type"] == 1 for light in lights["lights"]))
        base_lights = capacity.build_document("lights", 0, assets, 16)
        self.assertEqual(base_lights["state"]["ENABLE_LIGHTING_AMBIENT"],
                         lights["state"]["ENABLE_LIGHTING_AMBIENT"])
        cubes = capacity.build_document("cubes", 16, assets, 16)
        self.assertEqual(len(cubes["models"]), 16)
        cell_x, cell_y = capacity.grid_cell(16, 3.0, 2.0)
        side = cubes["models"][0]["params"]["scale"][0] * 2.0
        self.assertLessEqual(side, 0.75 * min(cell_x, cell_y) + 1e-9)
        self.assertLess(side, min(cell_x, cell_y))
        single = capacity.build_document("cubes", 1, assets, 16)
        self.assertEqual(single["models"][0]["params"]["pos"], [0.0, 0.0, 0.0])
        two = capacity.build_document("cubes", 2, assets, 16)
        self.assertTrue(all(m["params"]["pos"][1] == 0.0
                            for m in two["models"]))
        dense = capacity.build_document("cubes", 1024, assets, 16)
        dense_side = dense["models"][0]["params"]["scale"][0] * 2.0
        dense_x, dense_y = capacity.grid_cell(1024, 3.0, 2.0)
        self.assertLess(dense_side, min(dense_x, dense_y))
        mirrors = capacity.build_document("mirrors", 2, assets, 16)
        mirror_flags = [m["params"].get("planarReflection", False)
                        for m in mirrors["models"]]
        self.assertEqual(sum(mirror_flags), 2)
        highpoly = capacity.build_document("highpoly", 4, assets, 16)
        self.assertEqual(len(highpoly["models"]), 4)
        self.assertEqual(highpoly["models"][0]["path"], str(assets))
        with self.assertRaisesRegex(RuntimeError, "unknown capacity mode"):
            capacity.build_document("nope", 1, assets, 16)
        with self.assertRaisesRegex(RuntimeError, "suite limit"):
            capacity.build_document("lights", 33, assets, 16)
        with self.assertRaisesRegex(RuntimeError, "suite limit"):
            capacity.build_document("mirrors", 7, assets, 16)
        for bad_level in (-1, 1.0, "4", True):
            with self.subTest(level=bad_level):
                with self.assertRaisesRegex(RuntimeError, "nonnegative"):
                    capacity.build_document("lights", bad_level, assets, 16)
        for bad_grid in (1, 256, 2.0, True):
            with self.subTest(grid=bad_grid):
                with self.assertRaisesRegex(RuntimeError, "between 2 and 255"):
                    capacity.build_document("highpoly", 1, assets, bad_grid)

    def test_parse_levels_rejects_invalid_overrides(self):
        defaults = capacity.parse_levels(None)
        self.assertTrue(all(defaults[mode] for mode in capacity.DEFAULT_LEVELS))
        self.assertEqual(capacity.parse_levels('{"lights":[4,0,4]}')["lights"],
                         [0, 4])
        invalid = [
            '{"lights":[]}', '{"lights":[-1]}', '{"lights":[1.5]}',
            '{"lights":["32"]}', '{"lights":[true]}', '{"lights":[null]}',
            '{}', '[]', '{"unknown":[1]}',
        ]
        for raw in invalid:
            with self.subTest(raw=raw):
                with self.assertRaises(RuntimeError):
                    capacity.parse_levels(raw)

    def test_highpoly_glb_generator_is_bounded_and_valid(self):
        with tempfile.TemporaryDirectory(prefix="gfx_capacity_glb_",
                                         dir=SCRATCH) as directory:
            path = Path(directory) / "fixture.glb"
            capacity.write_highpoly_glb(path, 8)
            raw = path.read_bytes()
            rejected = Path(directory) / "rejected.glb"
            with self.assertRaisesRegex(RuntimeError, "between 2 and 255"):
                capacity.write_highpoly_glb(rejected, 256)
            self.assertFalse(rejected.exists())
        self.assertEqual(raw[:4], b"glTF")
        self.assertEqual(int.from_bytes(raw[4:8], "little"), 2)
        self.assertEqual(int.from_bytes(raw[8:12], "little"), len(raw))
        for grid in (1, 0, 256, -1, 2.0, True):
            with self.subTest(grid=grid):
                with self.assertRaisesRegex(RuntimeError, "between 2 and 255"):
                    capacity.write_highpoly_glb(Path("/tmp/opencode/never.glb"),
                                                grid)

    def test_capacity_fps_labels_handle_zero_and_use_equivalent_frames(self):
        self.assertIsNone(capacity.fps_from_ms(0.0))
        self.assertIsNone(capacity.fps_from_ms(float("nan")))
        self.assertEqual(capacity.fps_from_ms(20.0), 50.0)
        self.assertEqual(capacity.format_fps(None), "n/a")
        repeat_data = [([2.0], [4.0], {"opaque_ms": [4.0]}, {"samples": 1},
                        {"frame": 7, "preset": "/tmp/p.json", "models": 0,
                         "loaded": 0, "lights": 0, "activeLights": 0,
                         "planar": 0})]
        row = capacity.summarize_row("lights", 0, repeat_data)
        self.assertEqual(row["gpu_equivalent_fps_at_p50"], 250.0)
        self.assertEqual(row["gpu_equivalent_fps_at_p95"], 250.0)
        self.assertNotIn("fps_median", row)
        self.assertNotIn("fps_p95", row)

    def test_capacity_audit_requires_loaded_workload_and_settled_window(self):
        preset = "/tmp/opencode/main/presets/lights-0004.json"
        good = (
            f"Loading preset (new schema) from {preset}\n"
            "GFX_PRESET: Preset loaded\n"
            f"GFX_CAPACITY_AUDIT: frame=7 preset={preset} models=2 loaded=2 "
            "lights=4 activeLights=4 planar=0\n"
        )
        row = capacity.validate_capacity_log(good, preset, 2, 4, 0, 8)
        self.assertEqual(row["frame"], 7)
        self.assertEqual(row["activeLights"], 4)
        failed = good.replace("GFX_PRESET: Preset loaded",
                              "GFX_PRESET: Preset load failed")
        with self.assertRaisesRegex(RuntimeError,
                                    "preset load failed|did not load"):
            capacity.validate_capacity_log(failed, preset, 2, 4, 0, 8)
        partial = good.replace("loaded=2", "loaded=1")
        with self.assertRaisesRegex(RuntimeError, "workload counts"):
            capacity.validate_capacity_log(partial, preset, 2, 4, 0, 8)
        wrong_lights = good.replace("activeLights=4", "activeLights=3")
        with self.assertRaisesRegex(RuntimeError, "workload counts"):
            capacity.validate_capacity_log(wrong_lights, preset, 2, 4, 0, 8)
        late = good.replace("frame=7", "frame=9")
        with self.assertRaisesRegex(RuntimeError, "not before"):
            capacity.validate_capacity_log(late, preset, 2, 4, 0, 8)
        with self.assertRaisesRegex(RuntimeError, "preset path mismatch"):
            capacity.validate_capacity_log(good, "/tmp/opencode/other.json",
                                           2, 4, 0, 8)
        with self.assertRaisesRegex(RuntimeError, "missing or repeated"):
            capacity.validate_capacity_log(
                good.replace("GFX_CAPACITY_AUDIT:", "NO_AUDIT:"),
                preset, 2, 4, 0, 8)

    def test_capacity_run_rejects_failed_load_with_valid_timing_stream(self):
        with tempfile.TemporaryDirectory(prefix="capacity_run_",
                                         dir=SCRATCH) as directory:
            root = Path(directory)
            preset = root / "preset.json"
            preset.write_text("{}")
            output = root / "out"
            args = types.SimpleNamespace(
                warmup=8, frames=2, repeats=1, width=320, height=240,
                target_fps=60.0, timeout=30.0)
            expected = {"models": 0, "lights": 0, "planar": 0}
            valid_log = (
                f"Loading preset (new schema) from {preset}\n"
                "GFX_PRESET: Preset loaded\n"
                f"GFX_CAPACITY_AUDIT: frame=7 preset={preset} models=0 "
                "loaded=0 lights=0 activeLights=0 planar=0\n"
            )
            failed_log = (
                f"Loading preset (new schema) from {preset}\n"
                "GFX_PRESET: Preset load failed\n"
                f"GFX_CAPACITY_AUDIT: frame=7 preset={preset} models=0 "
                "loaded=0 lights=0 activeLights=0 planar=0\n"
            )
            state = {"fail": False}

            def fake_run(scene, environment, **kwargs):
                del scene
                cpu_path = Path(environment["GX_BENCHMARK_CPU_CSV"])
                with cpu_path.open("w", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(["frame", "cpu_ms"])
                    for frame in range(1, 27):
                        writer.writerow([frame, 2.5])
                gpu_path = cpu_path.parent / "gpu.csv"
                for item in kwargs.get("extra_args", ()):
                    if item.startswith("--gfx-profile="):
                        gpu_path = Path(item.split("=", 1)[1])
                with gpu_path.open("w", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(["frame", "draw", "readback_frame",
                                     "total_ms", "ssr_ms"])
                    for frame in range(1, 27):
                        writer.writerow([frame, frame - 1, frame + 1,
                                         4.0, 1.0])
                return types.SimpleNamespace(
                    returncode=0,
                    stdout=failed_log if state["fail"] else valid_log)

            with mock.patch.object(capacity.audit, "run_scene",
                                   side_effect=fake_run):
                result = capacity.run_one(
                    Path("/bin/true"), preset, "lights", 0, 0, args,
                    output, expected)
                self.assertEqual(result[4]["loaded"], 0)
                state["fail"] = True
                with self.assertRaisesRegex(RuntimeError,
                                            "preset load failed|did not load"):
                    capacity.run_one(
                        Path("/bin/true"), preset, "lights", 0, 1, args,
                        output, expected)

    def test_capacity_cli_rejects_early_window_and_invalid_inputs(self):
        script = ROOT / "scripts" / "gfx_capacity_benchmark.py"
        cases = [
            (["--warmup", "7", "--modes", "lights",
              "--levels", '{"lights":[0]}'], "warmup"),
            (["--target-fps", "nan", "--modes", "lights",
              "--levels", '{"lights":[0]}'], "target-fps"),
            (["--timeout", "0", "--modes", "lights",
              "--levels", '{"lights":[0]}'], "timeout"),
            (["--highpoly-grid", "256", "--modes", "lights",
              "--levels", '{"lights":[0]}'], "highpoly-grid"),
            (["--modes", "lights", "--levels", '{"lights":[]}',
              "--check"], "levels"),
            (["--modes", "lights", "--levels", '{"lights":[33]}'],
             "suite limit"),
        ]
        for extra, expected in cases:
            with self.subTest(extra=extra):
                result = subprocess.run(
                    [sys.executable, str(script)] + extra,
                    capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)


#ai: compile the actual collector with owned RHI/allocation stubs; no GPU or duplicate model of its ring logic.
class NativeProfileCollector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="gfx_profile_native_", dir=SCRATCH)
        cls.directory = Path(cls.temporary.name)
        cls.executable = cls.directory / "collector"
        source = (ROOT / "src/renderer/gfx/profile.c").read_text()
        source = re.sub(r"^#include[^\n]*\n", "", source, flags=re.M)
        prelude = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "PROFILE_HEADER"
#include "QUERY_HEADER"
#define gX_RHI_TIMESTAMP 0x8E28
static unsigned InitCalls,DeleteCalls,AllocCalls,FreeCalls,NextId=1,BlockedId;
static int InitFailAt,AllocationFails,Ready,Unavailable,LogCount;
static void *TestAlloc(unsigned amount) {AllocCalls++;return AllocationFails ? NULL : calloc(1,amount);}
static int TestFree(void *pointer) {FreeCalls++;free(pointer);return 0;}
#define gX_Calloc TestAlloc
#define gX_Free TestFree
#define gX_TraceLog_GFX(...) ((void)LogCount++)
gX_I1 gX_RHI_Query_IsAvailable(gX_U32 target) {(void)target;return !Unavailable;}
gX_I32 gX_RHI_Query_Timer_Init(gX_RHI_Query_Timer *timer,const gX_I8 *name)
{
    (void)name;
    InitCalls++;
    if (InitFailAt && InitCalls==(unsigned)InitFailAt) return -1;
    timer->queryIds[0]=NextId++;
    timer->queryIds[1]=NextId++;
    return 0;
}
gX_I0 gX_RHI_Query_Timer_Begin(gX_RHI_Query_Timer *timer)
{
    assert(!timer->started || timer->available);
    timer->started=1;timer->available=0;timer->active=1;
}
gX_I0 gX_RHI_Query_Timer_End(gX_RHI_Query_Timer *timer)
{
    assert(timer->active);timer->active=0;
}
gX_I1 gX_RHI_Query_Timer_Get(gX_RHI_Query_Timer *timer)
{
    if (!timer->started || timer->active || !Ready || timer->queryIds[0]==BlockedId) return 0;
    timer->available=1;timer->elapsedMs=(double)timer->queryIds[0]*0.001;return 1;
}
gX_I0 gX_RHI_Query_Timer_Deinit(gX_RHI_Query_Timer *timer)
{
    assert(timer->queryIds[0]);DeleteCalls++;
}
'''.replace("PROFILE_HEADER", str(ROOT / "src/renderer/gfx/profile.h")).replace("QUERY_HEADER", str(ROOT / "src/rhi/rhi_query.h"))
        body = r'''
static void draw(gX_RendererGFX_Profile *profile,unsigned frame)
{
    gX_RendererGFX_Profile_Begin(profile,frame);
    for (unsigned stage=0;stage<GX_GFX_PROFILE_TOTAL;stage++)
    {
        gX_RendererGFX_Profile_StageBegin(profile,stage);
        gX_RendererGFX_Profile_StageEnd(profile,stage);
    }
    gX_RendererGFX_Profile_End(profile);
}
int main(int argc,char **argv)
{
    assert(argc==3);
    int mode=atoi(argv[1]);
    if (mode==1) InitFailAt=7;
    if (mode==2) AllocationFails=1;
    if (mode==4) Unavailable=1;
    gX_RendererGFX_Profile *profile=gX_RendererGFX_Profile_Init(argv[2]);
    if (mode>=1 && mode<=4)
    {
        assert(!profile);
        assert(DeleteCalls==(mode==1 ? 6u : 0u));
        assert(FreeCalls==((mode==1 || mode==3) ? 1u : 0u));
        assert(LogCount==1);
        return 0;
    }
    assert(profile);
    if (mode==5)
    {
        draw(profile,1);
        gX_RendererGFX_Profile_Deinit(profile,2);
        assert(LogCount==1 && DeleteCalls==GX_GFX_PROFILE_RING*GX_GFX_PROFILE_STAGES);
        return 0;
    }
    if (mode==6)
    {
        draw(profile,1);Ready=1;
        gX_RendererGFX_Profile_Begin(profile,2);
        assert(profile->fileFailed && profile->current<0);
        assert(LogCount>=1);
        gX_RendererGFX_Profile_Deinit(profile,2);
        return 0;
    }
    for (unsigned frame=1;frame<=GX_GFX_PROFILE_RING;frame++) draw(profile,frame);
    gX_RendererGFX_Profile_Begin(profile,17);
    assert(profile->current<0 && profile->dropped==1);
    assert(profile->slots[0].frame==1 && profile->slots[0].pending);
    Ready=1;
    BlockedId=profile->slots[0].timers[GX_GFX_PROFILE_SSR].queryIds[0];
    gX_RendererGFX_Profile_Collect(profile,18);
    assert(profile->slots[0].pending);
    for (unsigned slot=1;slot<GX_GFX_PROFILE_RING;slot++) assert(!profile->slots[slot].pending);
    BlockedId=0;
    draw(profile,18);
    draw(profile,18);
    gX_RendererGFX_Profile_Deinit(profile,19);
    assert(DeleteCalls==GX_GFX_PROFILE_RING*GX_GFX_PROFILE_STAGES && FreeCalls==1);
    return 0;
}
'''
        path = cls.directory / "probe.c"
        path.write_text(prelude + source + body)
        result = subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(path), "-o", str(cls.executable)], capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def run_case(self, mode, path=None):
        path = path or self.directory / ("case_%d.csv" % mode)
        environment = dict(os.environ)
        environment.pop("GX_BENCHMARK_NO_FLUSH", None)
        result = subprocess.run([str(self.executable), str(mode), str(path)], capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return path

    def test_complete_sets_pending_pairs_overflow_and_same_frame_draws(self):
        path = self.run_case(0)
        with path.open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 18)
        self.assertEqual(len({row["draw"] for row in rows}), 18)
        self.assertEqual(sum(int(row["frame"]) == 18 for row in rows), 2)
        self.assertNotIn("17", {row["frame"] for row in rows})
        self.assertEqual([row["frame"] for row in rows][-3], "1")
        self.assertTrue(all(int(row["readback_frame"]) >= int(row["frame"]) for row in rows))

    def test_partial_query_initialization_rolls_back(self):
        self.run_case(1)

    def test_allocation_failure_does_not_allocate_queries(self):
        self.run_case(2)

    def test_invalid_output_path_rolls_back_allocation(self):
        self.run_case(3, self.directory / "missing" / "gpu.csv")

    def test_unsupported_queries_do_not_allocate(self):
        self.run_case(4)

    def test_pending_tail_is_not_fabricated_or_forced_ready(self):
        path = self.run_case(5)
        with path.open() as stream:
            self.assertEqual(list(csv.DictReader(stream)), [])

    def test_csv_write_failure_stops_new_captures(self):
        self.run_case(6, Path("/dev/full"))


if __name__ == "__main__":
    unittest.main()
