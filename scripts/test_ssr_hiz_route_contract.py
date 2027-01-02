#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu
# This file is part of gX. See LICENSE.

#ai: display-free contract for GX-I130. Hi-Z reduction reads a scratch target
#   instead of sampling the attached mip chain; the live gate owns the CPU
#   min oracle and fixed-camera route classification.

from pathlib import Path
import json
import re
import struct
import subprocess
import tempfile
import unittest

import numpy as np

import ssr_hiz_route_check as check


ROOT = Path(__file__).resolve().parents[1]
HIZ = ROOT / "resources/shader/gfx_hiz.frag"
SSR = ROOT / "resources/shader/gfx_ssr.frag"
DRAW = ROOT / "src/renderer/gfx/draw.c"
LOAD = ROOT / "src/renderer/gfx/load.c"
UPDATE = ROOT / "src/renderer/gfx/update.c"
SSR_H = ROOT / "src/renderer/gfx/ssr.h"
CONSTANTS = ROOT / "src/renderer/gfx/constants.h"
SCHEMA = ROOT / "src/renderer/gfx/schema.c"
SHOWCASE = ROOT / "src/renderer/gfx/showcase.c"
PIPELINE = ROOT / "src/renderer/gfx/gfx_pipeline.c"
REFLECT_PANEL = ROOT / "src/tools/gfx/reflect_panel.cpp"
GFX_EDITOR = ROOT / "src/tools/gfx/gfx_editor.cpp"
GATE = ROOT / "scripts/ssr_hiz_route_check.py"
MAKEFILE = ROOT / "Makefile"


class SsrHizRouteContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hiz = HIZ.read_text()
        cls.draw = DRAW.read_text()
        cls.load = LOAD.read_text()
        cls.update = UPDATE.read_text()
        cls.ssr_h = SSR_H.read_text()
        cls.pipeline = PIPELINE.read_text()
        cls.gate = GATE.read_text()
        cls.makefile = MAKEFILE.read_text()

    def test_reduction_does_not_sample_the_attached_chain(self):
        self.assertIn("hizScratchTex", self.ssr_h)
        self.assertIn("hizScratchFbo", self.ssr_h)
        self.assertIn("gX_RHI_BindFBO(gfx->ssr.hizScratchFbo)", self.draw)
        self.assertIn("gfx->ssr.hizScratchTex, gX_GFX_TEXUNIT_HIZ", self.draw)
        self.assertIn("gfx->ssr.hizScratchTex.id", self.load)
        self.assertIn("gfx->ssr.hizScratchFbo", self.update)
        self.assertIn("gX_I1 hizScratchFix = 1;", self.draw)
        self.assertIn("GX_SSR_HIZ_SCRATCH", self.draw)
        self.assertIn("GX_SSR_HIZ_LEGACY_FEEDBACK", self.draw)
        self.assertIn("scratch=None", self.gate)
        self.assertIn("HIZ_ISOLATE", self.draw)
        self.assertIn("gX_RHI_Blit(gfx->ssr.hizFbo, gfx->ssr.hizScratchFbo",
                      self.draw)
        self.assertIn("hizScratchMode", self.hiz)
        self.assertIn("hizScratchTex.id", self.update)
        self.assertIn("GX_HIZ_ISOLATE_TRACE", self.gate)
        self.assertIn("isolated_levels", self.gate)
        self.assertIn("feedback=exact", self.gate)

    def test_shader_has_scratch_copy_and_odd_tail_taps(self):
        self.assertIn("else if (mode == 2)", self.hiz)
        self.assertIn("texelFetch(hizMap, ivec2(gl_FragCoord.xy), 0)", self.hiz)
        self.assertIn("base.x + 2 == srcSize.x - 1", self.hiz)
        self.assertIn("base.y + 2 == srcSize.y - 1", self.hiz)
        self.assertIn("base = ivec2(gl_FragCoord.xy) * 2", self.hiz)
        self.assertIn("limitX", self.hiz)
        self.assertIn("limitY", self.hiz)

    def test_native_dump_and_route_hooks_exist(self):
        self.assertIn("GX_HIZ_DUMP", self.draw)
        self.assertIn("'H','I','Z','D','0','0','0','1'", self.draw)
        self.assertIn("GX_T_SSRDEBUG", self.draw)
        self.assertIn("GX_RT_VIEW", self.gate)
        self.assertIn("reduce_level", self.gate)
        self.assertIn("ROUTE_DEBUG_MODES", self.gate)
        self.assertIn("dSelfSurface", SSR.read_text())
        self.assertIn("secondarySelfRejects", SSR.read_text())
        self.assertIn("selfDepthFollow", SSR.read_text())
        self.assertIn("GX_SSR_SELF_FOLLOW", self.draw)
        self.assertIn("GX_SSR_BOUNCES", self.draw)
        self.assertIn("GX_T_SSR_SECONDARY_LEGACY", self.draw)
        self.assertIn("legacy_secondary", self.gate)
        self.assertIn("GX_T_SSR_SECONDARY_LEGACY", self.gate)
        self.assertIn("secondary_self", self.gate)
        self.assertIn("pinned_self", self.gate)
        self.assertIn("beauty_self_pinned", self.gate)
        self.assertIn("inspector-valid", self.gate)
        self.assertIn("inspector-fail", self.gate)
        self.assertIn("rejected SSR march was still inspectable", self.gate)

    def test_inspectors_require_current_capture_or_march(self):
        self.assertIn("gfx->ssr.drewThisFrame", self.pipeline)
        self.assertIn(
            "gX_RendererGFX_Planar_GetCapture(gfx, plane, &capture)",
            self.pipeline)
        self.assertIn("gX_RendererGFX_Planar_GetCapture(gfx,",
                      self.draw)
        self.assertIn("sourcePlane, &sourceCapture", self.draw)

    def test_build_acceptance_is_current_frame(self):
        for token in ("hizFresh", "hizFrame"):
            self.assertIn(token, self.ssr_h)
        for token in ("gX_I1 gX_RendererGFX_SSR_HiZ_Chain",
                      "gfx->ssr.hizFresh = 0",
                      "gfx->ssr.hizFresh = ok",
                      "GX_T_HIZ_SKIP_BUILD", "GX_T_HIZ_SKIP_FRAME",
                      "GX_T_HIZ_FAIL_LEVEL", "GX_T_HIZ_FAIL_FRAME",
                      "HIZ_BUILD:", "gfx_hiz_draw", "gfx->ssr.hizFresh)",
                      "GX_T_SSR_MARCH_FAIL_FRAME", "SSR_MARCH:",
                      "gfx->ssr.drewThisFrame = marchAccepted"):
            self.assertIn(token, self.draw)
        for token in ("gfx->ssr.hizFresh = 0",
                      "GX_T_SSR_COMP_TRACE", "SSR_COMP:"):
            self.assertIn(token, self.pipeline)
        for token in ("check_build_admission", "march-fail",
                      "GX_T_HIZ_FAIL_LEVEL",
                      "GX_T_SSR_MARCH_FAIL_FRAME",
                      "GX_T_SSR_COMP_TRACE"):
            self.assertIn(token, self.gate)

    #ai: GX-I364 — rejected SSR evidence paths fail closed and stay current.
    def test_rejected_evidence_paths_require_current_frame(self):
        for token in ("mapFrame", "resolveFrame",
                      "gX_RendererGFX_SSR_MapCurrent",
                      "gX_RendererGFX_SSR_ResolveCurrent"):
            self.assertIn(token, self.ssr_h)
        for token in ("gfx->ssr.mapFrame = 0",
                      "gfx->ssr.mapFrame = marchAccepted",
                      "gfx->ssr.drewThisFrame = marchAccepted",
                      "SSR_MAP_STATS_REJECT:",
                      "SSR_MAP_POISON:",
                      "SSR_MAP_DUMP:",
                      "GX_T_SSR_MAP_POISON_REJECT_FRAME",
                      "GX_T_SSR_MARCH_SETUP_ERROR_FRAME",
                      "GX_T_SSR_MARCH_PENDING_ERROR_FRAME",
                      "gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION)",
                      "gX_Drawing_RejectNextScreenQuad()",
                      "gX_RHI_Validate_PendingErrors()",
                      "gX_RHI_Validate_DrawRejects()",
                      "gX_RHI_COLOR_CLEAR_VALUE",
                      "{frame}", "ssr_map_dump_path"):
            self.assertIn(token, self.draw)
        for token in ("gX_RendererGFX_SSR_MapCurrent",
                      "gX_RendererGFX_SSR_ResolveCurrent",
                      "HDRDUMP_REJECT",
                      "gfx->ssr.resolveFrame = maindata.frameCount",
                      "gfx->reflection.cubeUpdatedThisFrame",
                      "gX_RendererGFX_Planar_GetCapture(gfx, plane",
                      "gX_Batch_LastFlushAccepted()",
                      "gX_RHI_Validate_PendingErrors()",
                      "GX_T_SCENE_COPY_BATCH_REJECT",
                      "SCENE_COPY_SEED_CHECK: frame=%llu target=ssr"):
            self.assertIn(token, self.pipeline)
        showcase = (ROOT / "src/renderer/gfx/showcase.c").read_text()
        for token in ("gX_RendererGFX_SSR_MapCurrent(&gfx->ssr",
                      "gX_RendererGFX_Planar_GetCapture(gfx, 0",
                      "if (tex.id > 0)"):
            self.assertIn(token, showcase)
        for token in ("check_rejected_evidence", "ssr_map_{frame}.f32",
                      "GX_T_SSR_MAP_POISON_REJECT_FRAME",
                      "GX_T_SCENE_COPY_SEED", "EVIDENCE_REJECTED",
                      "HDRDUMP_REJECT", "SSR_MAP_STATS_REJECT",
                      "read_ssr_map_dump", "magenta_fraction",
                      "rejected-evidence-single",
                      "validate_evidence_log", "validate_single_hdr_reject",
                      "march-setup-error", "march-pending-error",
                      "SCENE_COPY_SEED_CHECK", "EVIDENCE_MIN_SCENE_DIFF_MEAN",
                      "scene_diff", "SSR rejected evidence",
                      "showcase_view_capture", "check_showcase_ssr_view",
                      "showcase-ssr-view",
                      "showcase view 4 did not draw",
                      "showcase view 4 drew a stale or rejected SSR map",
                      "SSR showcase view4",
                      "parse_build_march_records", "EVIDENCE_FIRST_FRAME",
                      "(0, 1, False)", "control HDR frame",
                      "check_hdr_early_reject", "hdr-early",
                      "stale-frame", "SSR HDR selector early-frame reject",
                      "early implicit", "early write-fail",
                      "write-fail="):
            self.assertIn(token, self.gate)
        for token in ("0xFFFFFFFF", "extent too large", "SSR_MAP_DUMP_FAIL",
                      "SSR_MAP_DUMP: frame", "gX_Platform_WriteFileAtomic",
                      "SSR_MAP_DUMP_FAIL: frame=%llu path=%s"):
            self.assertIn(token, self.draw)
        for token in ("stale-frame", "HDRDUMP write failed:",
                      "HDRDUMP_REJECT: frame=%d source=%s reason=%s",
                      "gX_Platform_WriteFileAtomic", "explicitFrame"):
            self.assertIn(token, self.pipeline)
        platform = (ROOT / "src/common/platform.c").read_text()
        for token in ("gX_Platform_TargetRegularOrAbsent",
                      "S_ISREG(info.st_mode)", "GetFileAttributesA",
                      "FILE_ATTRIBUTE_REPARSE_POINT"):
            self.assertIn(token, platform)

    #ai: GX-I364 — rejected evidence readers reject malformed map payloads.
    def test_rejected_evidence_readers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            width, height = 4, 3
            header = b"SSRMAP01" + struct.pack("<II", width, height)
            payload = np.zeros((height, width, 4), dtype="<f4").tobytes()
            path = root / "map.f32"
            path.write_bytes(header + payload)
            image = check.read_ssr_map_dump(path, width, height)
            self.assertEqual(image.shape, (height, width, 4))
            path.write_bytes(b"BADMAGIC" + payload)
            with self.assertRaisesRegex(RuntimeError, "header"):
                check.read_ssr_map_dump(path, width, height)
            path.write_bytes(header + payload[:-1])
            with self.assertRaisesRegex(RuntimeError, "payload length"):
                check.read_ssr_map_dump(path, width, height)
            dirty = np.zeros((height, width, 4), dtype="<f4")
            dirty[1, 2, 3] = np.nan
            path.write_bytes(header + dirty.tobytes())
            with self.assertRaisesRegex(RuntimeError, "non-finite"):
                check.read_ssr_map_dump(path, width, height)
        magenta = np.zeros((2, 2, 4), dtype=np.float32)
        magenta[..., 0] = 1.0
        magenta[..., 2] = 1.0
        self.assertEqual(check.magenta_fraction(magenta), 1.0)
        magenta[1, :, :] = 0.0
        self.assertEqual(check.magenta_fraction(magenta), 0.5)

    #ai: GX-I364 — strict rejected-evidence trace validation fixtures.
    def _valid_evidence_log(self, directory):
        lines = []
        comp = ("SSR_COMP: frame={frame} target=69 accepted=1 draw=1 "
                "valid=1 map=1 rejects=0 glerr=0 pending=0")
        blend = ("SSR_COMP_BLEND: frame={frame} applied_enabled=1 "
                 "applied_src=770 applied_dst=771 applied_srcA=770 "
                 "applied_dstA=771 applied_eq=32774 applied_eqA=32774 "
                 "restored_enabled=1 restored_src=770 restored_dst=771 "
                 "restored_srcA=770 restored_dstA=771 restored_eq=32774 "
                 "restored_eqA=32774 match=1")
        for frame in range(check.EVIDENCE_FIRST_FRAME,
                           check.EVIDENCE_LAST_FRAME + 1):
            if frame == 20:
                lines.append(
                    "HIZ_BUILD: frame=20 fresh=0 levels=11 skip=1")
                lines.append(
                    "SSR_MARCH: frame=20 accepted=0 fresh=0 skipped=1")
                continue
            lines.append(
                f"HIZ_BUILD: frame={frame} fresh=1 levels=11 "
                "fail_level=-1 fail_frame=0")
            if frame == 21:
                lines.append("SSR_MARCH: frame=21 accepted=0 fresh=1")
                continue
            lines.append(f"SSR_MARCH: frame={frame} accepted=1 fresh=1")
            lines.append(
                f"SSR_MAP_STATS: frame={frame} size=1024x768 "
                "mean=0.100000,0.100000,0.100000,0.100000")
            lines.append(
                f"SSR_MAP_DUMP: frame={frame} "
                f"path={directory}/ssr_map_{frame:06d}.f32 size=1024x768")
            lines.append(comp.format(frame=frame))
            lines.append(blend.format(frame=frame))
        for frame in (19, 22):
            lines.append(
                f"HDRDUMP path={directory}/hdr_{frame}.bin "
                f"size=1024x768 frame={frame}")
            lines.append(
                f"HDRDUMP_SOURCE: frame={frame} source=ssr tex=69 rt=28")
            lines.append(
                f"RT_DUMP: ssr frame={frame} 1024x768 channels=4")
        for frame in (19, 20, 21, 22):
            lines.append(
                f"SCENE_COPY_SEED: frame={frame} ssr=1 scene=0")
            lines.append(
                f"SCENE_COPY_SEED_CHECK: frame={frame} target=ssr ok=1 "
                "r=1.000 g=0.000 b=1.000 a=1.000 restored=1")
        for frame in (20, 21):
            lines.append(
                f"SSR_MAP_STATS_REJECT: frame={frame} accepted=0 "
                "map_frame=0 loaded=1")
            lines.append(
                f"HDRDUMP_REJECT: frame={frame} source=ssr reason=current "
                "resolve_frame=0")
        lines.append(
            "SSR_MAP_POISON: frame=20 phase=rejected-map ok=1 "
            "r=1.000 g=0.000 b=1.000 a=1.000 restored=1")
        return "\n".join(lines)

    def test_rejected_evidence_trace_validator(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            valid = self._valid_evidence_log(root)
            parsed = check.validate_evidence_log(valid, root)
            accepted = [frame for frame in range(
                check.EVIDENCE_FIRST_FRAME, check.EVIDENCE_LAST_FRAME + 1)
                if frame not in check.EVIDENCE_REJECTED]
            self.assertEqual(parsed["accepted_frames"], accepted)
            self.assertEqual(parsed["rejected_frames"], [20, 21])
            missing_warm_build = "\n".join(
                line for line in valid.splitlines()
                if not (line.startswith("HIZ_BUILD: frame=10 ")
                        or line.startswith("SSR_MARCH: frame=10 ")))
            missing_warm_stats = "\n".join(
                line for line in valid.splitlines()
                if not line.startswith("SSR_MAP_STATS: frame=10 "))
            bad_cases = {
                "duplicate build": valid.replace(
                    "HIZ_BUILD: frame=19 fresh=1 levels=11 fail_level=-1 "
                    "fail_frame=0",
                    "HIZ_BUILD: frame=19 fresh=1 levels=11 fail_level=-1 "
                    "fail_frame=0\nHIZ_BUILD: frame=19 fresh=1 levels=11 "
                    "fail_level=-1 fail_frame=0", 1),
                "duplicate march": valid + "\nSSR_MARCH: frame=19 accepted=1 fresh=1",
                "duplicate stats": valid + "\nSSR_MAP_STATS: frame=19 "
                    "size=1024x768 mean=0.1,0.1,0.1,0.1",
                "malformed march": valid.replace(
                    "SSR_MARCH: frame=21 accepted=0 fresh=1",
                    "SSR_MARCH: frame=21 accepted=0 fresh=1 junk", 1),
                "skipped fresh one": valid.replace(
                    "SSR_MARCH: frame=21 accepted=0 fresh=1",
                    "SSR_MARCH: frame=21 accepted=0 fresh=1 skipped=1", 1),
                "build disagree": valid.replace(
                    "HIZ_BUILD: frame=21 fresh=1 levels=11 fail_level=-1 "
                    "fail_frame=0",
                    "HIZ_BUILD: frame=21 fresh=0 levels=11 fail_level=-1 "
                    "fail_frame=0", 1),
                "rejected stats": valid.replace(
                    "SSR_MAP_STATS: frame=19", "SSR_MAP_STATS: frame=20", 1),
                "missing stats reject": valid.replace(
                    "SSR_MAP_STATS_REJECT: frame=21 accepted=0 "
                    "map_frame=0 loaded=1\n", "", 1),
                "wrong dump path": valid.replace(
                    f"{root}/ssr_map_000019.f32", "/tmp/wrong.f32", 1),
                "hdr source mismatch": valid.replace(
                    "HDRDUMP_SOURCE: frame=19 source=ssr tex=69 rt=28",
                    "HDRDUMP_SOURCE: frame=19 source=ssr tex=70 rt=28", 1),
                "missing hdr reject": valid.replace(
                    "HDRDUMP_REJECT: frame=20 source=ssr reason=current "
                    "resolve_frame=0\n", "", 1),
                "extra rt reject": valid + "\nRT_DUMP: ssr frame=20 1024x768 channels=4",
                "bad poison": valid.replace(
                    "SSR_MAP_POISON: frame=20 phase=rejected-map ok=1 "
                    "r=1.000 g=0.000 b=1.000 a=1.000 restored=1",
                    "SSR_MAP_POISON: frame=20 phase=rejected-map ok=1 "
                    "r=0.000 g=0.000 b=0.000 a=1.000 restored=1", 1),
                "warm-only seed check": valid.replace(
                    "SCENE_COPY_SEED_CHECK: frame=20 target=ssr ok=1 "
                    "r=1.000 g=0.000 b=1.000 a=1.000 restored=1\n", "", 1),
                "duplicate source": valid + "\nHDRDUMP_SOURCE: frame=19 "
                    "source=ssr tex=69 rt=28",
                "missing warm build": missing_warm_build,
                "missing warm stats": missing_warm_stats,
            }
            for name, bad in bad_cases.items():
                with self.subTest(name=name):
                    with self.assertRaises(RuntimeError):
                        check.validate_evidence_log(bad, root)
        self.assertEqual(
            check.validate_single_hdr_reject(
                "HDRDUMP_REJECT: frame=20 source=ssr reason=current "
                "resolve_frame=0\n"),
            ("20", "ssr", "current", "0"))
        with self.assertRaisesRegex(RuntimeError, "HDR path"):
            check.validate_single_hdr_reject(
                "HDRDUMP path=/tmp/x.bin size=1x1 frame=20\n"
                "HDRDUMP_REJECT: frame=20 source=ssr reason=current "
                "resolve_frame=0\n")
        with self.assertRaisesRegex(RuntimeError, "HDR source"):
            check.validate_single_hdr_reject(
                "HDRDUMP_SOURCE: frame=20 source=ssr tex=69 rt=28\n"
                "HDRDUMP_REJECT: frame=20 source=ssr reason=current "
                "resolve_frame=0\n")
        with self.assertRaisesRegex(RuntimeError, "reject count"):
            check.validate_single_hdr_reject("")

    #ai: GX-I364 — SSR composite acceptance and blend restore contract.
    def test_composite_acceptance_and_blend_restore(self):
        start = self.pipeline.index("static gX_I1 Pass_Run_SsrComposite")
        end = self.pipeline.index("\nstatic gX_I0 Pass_Run_SsrComp(", start)
        body = self.pipeline[start:end]
        for token in ("env->ssrCompDrawRejectSet", "env->ssrCompBatchRejectSet",
                      "env->ssrCompSetupErrorSet", "env->ssrCompErrorSet",
                      "env->ssrCompBlendSeed", "gX_Batch_RejectNextFlush()",
                      "gX_RHI_Blend_Equation_Separate(gX_RHI_FUNC_ADD, gX_RHI_FUNC_ADD)",
                      "SSR_COMP_BLEND:", "accepted=%d draw=%d",
                      "applied_eq=%u", "restored_eq=%u",
                      "restoredMatch", "gX_RHI_Validate_DrawRejects()",
                      "gX_RHI_GetError()", "gX_Batch_LastFlushAccepted()",
                      "setupError", "gX_RHI_Debug_InjectError(gX_RHI_INVALID_OPERATION)",
                      "pendingBefore", "pendingErrors", "gX_RHI_ActiveTexture(0xFFFF)",
                      "gX_RHI_Validate_PendingErrors()", "pending=%u",
                      "accepted = drawSubmitted && rejects == 0 && pendingErrors == 0",
                      "env->ssrCompPendingErrorSet",
                      "if (env->ssrCompTrace)\n        gX_RHI_Blend_Save(&applied);",
                      "if (env->ssrCompTrace)\n        gX_RHI_Blend_Save(&restored);",
                      "while (gX_RHI_GetError() != gX_RHI_NO_ERROR) {}"):
            self.assertIn(token, body, token)
        for token in ("GX_T_SSR_COMP_DRAW_REJECT_FRAME",
                      "GX_T_SSR_COMP_BATCH_REJECT_FRAME",
                      "GX_T_SSR_COMP_SETUP_ERROR_FRAME",
                      "GX_T_SSR_COMP_PENDING_ERROR_FRAME",
                      "GX_T_SSR_COMP_ERROR_FRAME",
                      "GX_T_SSR_COMP_BLEND_SEED"):
            self.assertIn(token, self.pipeline)
        for token in ("check_composite_acceptance", "composite_capture",
                      "read_composite_hdr", "parse_composite_trace",
                      "parse_ssr_composite_trace", "parse_trace_values",
                      "require_composite_tuple", "COMP_SUCCESS",
                      "hdr_byte_identical", "require_composite_applied",
                      "composite_delta", "GX_T_SSR_COMP_DRAW_REJECT_FRAME",
                      "GX_T_SSR_COMP_BATCH_REJECT_FRAME",
                      "GX_T_SSR_COMP_SETUP_ERROR_FRAME",
                      "GX_T_SSR_COMP_PENDING_ERROR_FRAME",
                      "GX_T_SSR_COMP_ERROR_FRAME",
                      "GX_T_SSR_COMP_BLEND_SEED", "GX_T_BLEND_INHERIT",
                      "GX_T_SSR_COMP_TRACE", "HDRDUMP_SOURCE", "drop_mean",
                      "seed_eq", "inherit_alpha", "error_gl", "setup_gl", "pending_err",
                      "1282", "32779", "32778", "COMP_DIFF_PIXEL"):
            self.assertIn(token, self.gate)
        comp = ("SSR_COMP: frame={frame} target=70 accepted={accepted} "
                "draw={draw} valid=1 map=1 rejects=0 glerr={glerr} pending=0")
        blend = ("SSR_COMP_BLEND: frame={frame} applied_enabled=1 "
                 "applied_src={src} applied_dst=771 applied_srcA={src} "
                 "applied_dstA=771 applied_eq=32774 applied_eqA=32774 "
                 "restored_enabled=1 restored_src={src} restored_dst=771 "
                 "restored_srcA={src} restored_dstA=771 restored_eq=32774 "
                 "restored_eqA=32774 match=1")
        lines = [comp.format(frame=29, accepted=1, draw=1, glerr=0),
                 blend.format(frame=29, src=770),
                 comp.format(frame=30, accepted=1, draw=1, glerr=0),
                 blend.format(frame=30, src=770)]
        records = check.parse_composite_trace("\n".join(lines), "valid")
        self.assertEqual(records[2]["accepted"], 1)
        check.require_composite_applied("valid", records[3])
        bad = dict(records[3], applied_src=771)
        with self.assertRaisesRegex(RuntimeError, "factors"):
            check.require_composite_applied("bad factor", bad)
        with self.assertRaisesRegex(RuntimeError, "composite tuple"):
            check.require_composite_tuple(
                "bad tuple", dict(records[2], rejects=1), check.COMP_SUCCESS)
        with self.assertRaisesRegex(RuntimeError, "composite tuple"):
            check.require_composite_tuple(
                "pending tuple", dict(records[2], pending=1), check.COMP_SUCCESS)
        duplicate = "\n".join(lines + [lines[2]])
        with self.assertRaisesRegex(RuntimeError, "duplicate SSR_COMP frame"):
            check.parse_composite_trace(duplicate, "duplicate")
        duplicate_key = "\n".join(
            lines[:2] + [lines[2] + " target=71"] + lines[3:])
        with self.assertRaisesRegex(RuntimeError, "duplicate trace key"):
            check.parse_composite_trace(duplicate_key, "duplicate key")
        malformed = "\n".join(lines[:2] + [lines[2] + " junk"] + lines[3:])
        with self.assertRaisesRegex(RuntimeError, "malformed trace token"):
            check.parse_composite_trace(malformed, "malformed")
        missing = "\n".join(
            lines[:2] + [lines[2].replace(" map=1", "")] + lines[3:])
        with self.assertRaisesRegex(RuntimeError, "missing trace keys"):
            check.parse_composite_trace(missing, "missing")
        missing_pending = "\n".join(
            lines[:2] + [lines[2].replace(" pending=0", "")] + lines[3:])
        with self.assertRaisesRegex(RuntimeError, "missing trace keys"):
            check.parse_composite_trace(missing_pending, "missing pending")
        disagree = "\n".join(lines[:-1])
        with self.assertRaisesRegex(RuntimeError, "disagree"):
            check.parse_composite_trace(disagree, "disagree")
        left = np.zeros((4, 4, 4), dtype=np.float32)
        alpha_only = np.zeros((4, 4, 4), dtype=np.float32)
        alpha_only[..., 3] = 1.0
        mean, changed, maximum = check.composite_delta(
            "alpha", left, alpha_only)
        self.assertEqual((mean, changed, maximum), (0.0, 0.0, 0.0))
        rgb = left.copy()
        rgb[0, 0, 0] = 0.25
        mean, changed, maximum = check.composite_delta("rgb", left, rgb)
        self.assertGreater(mean, 0.0)
        self.assertGreater(changed, 0.0)
        self.assertAlmostEqual(maximum, 0.25)
        negative_zero = left.copy()
        negative_zero[0, 0, 0] = -0.0
        self.assertFalse(check.hdr_byte_identical(left, negative_zero))
        for token in ("gX_Batch_LastFlushAccepted",
                      "gX_Batch_RejectNextFlush",
                      "gX_I1 gX_RHI_DrawElements"):
            source = (ROOT / "src/rhi/batch.c").read_text() + \
                (ROOT / "src/rhi/batch.h").read_text() + \
                (ROOT / "src/rhi/gl_draw.c").read_text() + \
                (ROOT / "src/rhi/rhi.h").read_text()
            self.assertIn(token, source)

    #ai: GX-I364 — primary opaque hit admission witnesses and preset cleanup.
    def test_primary_admission_shader_contract(self):
        shader = SSR.read_text()
        for token in (
                "SELF_HIT_VARIANTS", "self_hit_document",
                "convex_self_hit_document", "validate_self_hit_maps",
                "validate_convex_self_hit", "check_self_hit_admission",
                "MIN_SELF_BEAUTY_MEAN", "MIN_SELF_BEAUTY_CHANGED",
                "SELF_HIT_MAX_RATIO", "SELF_HIT_MIN_SIGNED",
                "positive_rois", "negative_rois", "sky_bracket",
                "debug=39",
                "beauty_self_follow_repeat", "beauty_self_pinned_repeat",
                "duplicate geometry masks",
                "self_hit = check_self_hit_admission(run)"):
            self.assertIn(token, self.gate)
        for token in (
                "int strictPrimaryHit",
                "bool strictBracketFailed = false",
                "bool exactDepthResidual(vec3 point, out float residual)",
                "if (raw >= 0.999) return false;",
                "float depthFootprintAt(vec2 uv, float raw)",
                "float rayGapAt(vec3 surfacePoint, vec3 rayOrigin, vec3 rayDir)",
                "if (strictBracketFailed || !finalProjection || !finalDepth)",
                "float allowedGap = min(worldGapThreshold, footprint * 4.0);",
                "r.candidateGapLimit = allowedGap;",
                "if (facing < 0.0)",
                "if (reliableNormal) phantom = true;",
                "float finalAllowed = min(worldGapThreshold,",
                "for (int k = 0; k < 8; k++)",
                "depthFootprintAt(um, rawM) * 0.25",
                "if (debugMode == 39)",
                "firstMr.candidateGapLimit",
                "int strictPrimaryHit = (b == 0 && !isWater && "
                "hybridGapTraversal == 0) ? 1 : 0;"):
            self.assertIn(token, shader)
        self.assertEqual(
            shader.count("if (strictPrimaryHit != 0) t += step; else t += lastStep;"),
            3)
        self.assertIn("//[ai: idea=GX-I364]", shader)

    def test_lab_preset_cleanup(self):
        data = json.loads(
            (ROOT / "resources/tools/gfx_reflection_lab.json").read_text())
        self.assertEqual(len(data["models"]), 7)
        self.assertEqual(
            data["models"][0]["path"], "resources/model/teapot.glb")
        self.assertEqual(
            data["models"][1]["path"],
            "resources/model/primitive/sphere.glb")
        self.assertIs(
            data["models"][2]["params"]["planarReflection"], False)
        signatures = [json.dumps(model, sort_keys=True)
                      for model in data["models"]]
        self.assertEqual(len(signatures), len(set(signatures)))
        cylinders = [model for model in data["models"]
                     if model["path"].endswith("primitive/cylinder.glb")]
        self.assertEqual(len(cylinders), 1)

    def synthetic_self_hit_maps(self):
        size = 40
        debug14 = np.zeros((size, size, 4), dtype=np.float32)
        debug14[..., 1] = 1.0
        debug14[2, 3] = (1.0, 0.0, 0.0, 1.0)
        debug39 = np.zeros((size, size, 4), dtype=np.float32)
        debug39[2, 3] = (0.5, 0.5, 0.01, 1.0)
        debug36 = np.zeros((size, size, 4), dtype=np.float32)
        debug36[2, 3] = (0.5, 0.5, 0.01, 1.0)
        return debug14, debug39, debug36

    def test_primary_admission_map_validation_and_mutations(self):
        spec = {"min_hits": 1, "max_hits": 1}
        debug14, debug39, debug36 = self.synthetic_self_hit_maps()
        metrics = check.validate_self_hit_maps(
            "fixture", debug14, debug39, debug36, spec)
        self.assertEqual(metrics["hits"], 1)
        self.assertEqual(metrics["sky"], 1599)
        self.assertAlmostEqual(metrics["max_final_ratio"], 0.5, places=6)
        self.assertAlmostEqual(metrics["max_candidate_ratio"], 0.5, places=6)
        self.assertAlmostEqual(metrics["min_signed"], 0.01, places=6)
        self.assertTrue(np.array_equal(metrics["mask"], debug14[..., 0] > 0.5))

        positive_spec = dict(
            spec, positive_rois=[
                {"name": "hit", "rows": [2, 3], "cols": [3, 4],
                 "min_hits": 1}])
        positive = check.validate_self_hit_maps(
            "fixture", debug14, debug39, debug36, positive_spec)
        self.assertEqual(positive["positive_rois"]["hit"], 1)
        missed_roi = dict(
            spec, positive_rois=[
                {"name": "miss", "rows": [0, 2], "cols": [0, 2],
                 "min_hits": 1}])
        with self.assertRaisesRegex(RuntimeError, "positive self-reflection ROI"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, debug36, missed_roi)
        capped = dict(
            spec, negative_rois=[
                {"name": "guard", "rows": [2, 3], "cols": [3, 4],
                 "max_hits": 0}])
        with self.assertRaisesRegex(RuntimeError, "negative sky-bracket ROI"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, debug36, capped)
        allowed = dict(
            spec, negative_rois=[
                {"name": "guard", "rows": [2, 3], "cols": [3, 4],
                 "max_hits": 1}])
        metrics = check.validate_self_hit_maps(
            "fixture", debug14, debug39, debug36, allowed)
        self.assertEqual(metrics["negative_rois"]["guard"], 1)

        missing = debug39.copy()
        missing[2, 3, 3] = 0.0
        with self.assertRaisesRegex(RuntimeError, "final verification"):
            check.validate_self_hit_maps(
                "fixture", debug14, missing, debug36, spec)

        final_ratio = debug39.copy()
        final_ratio[2, 3, 0] = 1.2
        with self.assertRaisesRegex(RuntimeError, "final sampled ray-gap"):
            check.validate_self_hit_maps(
                "fixture", debug14, final_ratio, debug36, spec)

        candidate_ratio = debug39.copy()
        candidate_ratio[2, 3, 1] = 1.2
        with self.assertRaisesRegex(RuntimeError, "candidate ray-gap"):
            check.validate_self_hit_maps(
                "fixture", debug14, candidate_ratio, debug36, spec)

        negative_signed = debug39.copy()
        negative_signed[2, 3, 2] = -0.03
        with self.assertRaisesRegex(RuntimeError, "signed candidate residuals"):
            check.validate_self_hit_maps(
                "fixture", debug14, negative_signed, debug36, spec)

        positive_signed = debug39.copy()
        positive_signed[2, 3, 2] = 0.07
        with self.assertRaisesRegex(RuntimeError, "signed candidate residuals"):
            check.validate_self_hit_maps(
                "fixture", debug14, positive_signed, debug36, spec)

        zero_depth = debug36.copy()
        zero_depth[2, 3, 2] = 0.0
        with self.assertRaisesRegex(RuntimeError, "non-positive final view"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, zero_depth, spec)

        far = debug36.copy()
        far[2, 3, 2] = 1.0
        with self.assertRaisesRegex(RuntimeError, "far/sky depth"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, far, spec)

        state = debug36.copy()
        state[2, 3, 3] = 2.0
        with self.assertRaisesRegex(RuntimeError, "not geometry state"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, state, spec)

        bad_uv = debug36.copy()
        bad_uv[2, 3, 0] = 1.2
        with self.assertRaisesRegex(RuntimeError, "UVs are out of range"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39, bad_uv, spec)

        too_many = debug14.copy()
        too_many[3, 3] = (1.0, 0.0, 0.0, 1.0)
        with self.assertRaisesRegex(RuntimeError, "outside admission band"):
            check.validate_self_hit_maps(
                "fixture", too_many, debug39, debug36, spec)

        no_sky = debug14.copy()
        no_sky[..., :3] = 0.0
        no_sky[2, 3] = (1.0, 0.0, 0.0, 1.0)
        with self.assertRaisesRegex(RuntimeError, "did not run over the sky"):
            check.validate_self_hit_maps(
                "fixture", no_sky, debug39, debug36, spec)

        nonfinite = debug39.copy()
        nonfinite[2, 3, 0] = np.nan
        with self.assertRaisesRegex(RuntimeError, "non-finite SSR map"):
            check.validate_self_hit_maps(
                "fixture", debug14, nonfinite, debug36, spec)

        with self.assertRaisesRegex(RuntimeError, "map shape mismatch"):
            check.validate_self_hit_maps(
                "fixture", debug14, debug39[:-1], debug36, spec)

        cone = debug14.copy()
        cone[2, 3] = (0.0, 1.0, 0.0, 1.0)
        self.assertEqual(
            check.validate_convex_self_hit("sphere", cone)["hits"], 0)
        with self.assertRaisesRegex(RuntimeError, "convex control accepted"):
            check.validate_convex_self_hit("sphere", debug14)

    def test_self_hit_fixture_isolation_and_controls(self):
        source = json.loads(
            (ROOT / "resources/tools/gfx_reflection_lab.json").read_text())
        base = check.self_hit_document(
            source, check.SELF_HIT_VARIANTS["base"])
        self.assertEqual(len(base["models"]), 1)
        self.assertEqual(base["models"][0]["path"],
                         "resources/model/teapot.glb")
        self.assertIs(base["models"][0]["params"]["receiveSSR"], True)
        self.assertIs(base["models"][0]["params"]["planarReflection"], False)
        self.assertIs(base["state"]["ENABLE_SSR"], True)
        self.assertIs(base["state"]["ENABLE_PLANAR_REFLECTIONS"], False)
        self.assertIs(base["state"]["ENABLE_SSR_AUXVIEW"], False)
        self.assertEqual(base["ssr"]["maxBounces"], 0)
        rotated = check.self_hit_document(
            source, check.SELF_HIT_VARIANTS["rot35"])
        self.assertEqual(rotated["models"][0]["params"]["rotation"],
                         [0.0, 35.0, 0.0])
        moved = check.self_hit_document(
            source, check.SELF_HIT_VARIANTS["camleft"])
        self.assertEqual(moved["camera"]["position"], [4.6, 4.4, 9.2])
        self.assertEqual(moved["cameras"][0]["view"]["target"],
                         [-1.45, 0.95, 0.25])
        close = check.self_hit_document(
            source, check.SELF_HIT_VARIANTS["closecam"])
        self.assertEqual(close["camera"]["position"], [0.1, 2.2, 2.4])
        self.assertEqual(close["models"][0]["params"]["scale"],
                         [0.55, 0.55, 0.55])
        sphere = check.convex_self_hit_document(source)
        self.assertEqual(len(sphere["models"]), 1)
        self.assertEqual(sphere["models"][0]["path"],
                         "resources/model/primitive/sphere.glb")
        self.assertIs(sphere["state"]["ENABLE_SSR"], True)

    #ai: GX-I364 — validate/clamp bounce settings and cumulative distance.
    def test_bounce_bounds_source_contract(self):
        constants = CONSTANTS.read_text()
        for name, value in (("gX_GFX_SSR_MAX_BOUNCE_LIMIT", "3"),
                            ("gX_GFX_SSR_MIN_DISTANCE", "1.0f"),
                            ("gX_GFX_SSR_MAX_DISTANCE_LIMIT", "200.0f")):
            self.assertRegex(
                constants,
                r"#define\s+" + name + r"\s+" + re.escape(value) + r"\b")
        ssr_h = SSR_H.read_text()
        self.assertIn('#include "constants.h"', ssr_h)
        for token in (
                "gX_RendererGFX_SSR_ClampMaxBounces",
                "gX_RendererGFX_SSR_ClampBounceAtten",
                "gX_RendererGFX_SSR_ClampMaxDistance",
                "gX_RendererGFX_SSR_ParseMaxBounces",
                "gX_RendererGFX_SSR_NormalizeBounceSettings",
                "if (Value < 0) return 0;",
                "if (Value > gX_GFX_SSR_MAX_BOUNCE_LIMIT)",
                "if (!(Value > 0.0f)) return 0.0f;",
                "if (!(Value >= gX_GFX_SSR_MIN_DISTANCE))",
                "if (Value > gX_GFX_SSR_MAX_DISTANCE_LIMIT)",
                "long Value = strtol((const char *)Text, NULL, 10);"):
            self.assertIn(token, ssr_h)
        load = LOAD.read_text()
        self.assertIn("gX_RendererGFX_SSR_NormalizeBounceSettings(&gfx->ssr);",
                      load)
        schema = SCHEMA.read_text()
        schema_load = schema.index("gX_Schema_JSON_LoadFromObjPath(gfx_root_fields")
        schema_clamp = schema.index(
            "gX_RendererGFX_SSR_NormalizeBounceSettings(&gfx->ssr);")
        self.assertLess(schema_load, schema_clamp)
        draw = DRAW.read_text()
        for token in (
                "gX_RendererGFX_SSR_ClampMaxBounces",
                "gX_RendererGFX_SSR_ParseMaxBounces",
                "gX_RendererGFX_SSR_ClampBounceAtten",
                "gX_RendererGFX_SSR_ClampMaxDistance",
                'getenv("GX_SSR_BOUNCES")',
                "gfx->ssr.bounceAttenLoc,",
                "gfx->ssr.maxDistanceLoc,"):
            self.assertIn(token, draw)
        self.assertNotIn("atoi((const char *)bounceHook)", draw)
        showcase = SHOWCASE.read_text()
        for token in (
                'getenv("GX_T_BOUNCES")',
                'getenv("GX_T_MAXDIST")',
                "gX_RendererGFX_SSR_ParseMaxBounces",
                "gX_RendererGFX_SSR_ClampMaxDistance"):
            self.assertIn(token, showcase)
        self.assertNotIn('atoi(getenv("GX_T_BOUNCES"))', showcase)
        self.assertNotIn(
            'if (getenv("GX_T_BOUNCES")) gfx->ssr.maxBounces = '
            'atoi(getenv("GX_T_BOUNCES"));', showcase)
        self.assertNotIn(
            'if (getenv("GX_T_MAXDIST")) gfx->ssr.maxDistance = '
            '(gX_F32)atof(getenv("GX_T_MAXDIST"));', showcase)
        panel = REFLECT_PANEL.read_text()
        self.assertIn("gX_GFX_SSR_MAX_BOUNCE_LIMIT", panel)
        self.assertIn("gX_RendererGFX_SSR_ClampBounceAtten", panel)
        self.assertIn("gX_RendererGFX_SSR_NormalizeBounceSettings",
                      GFX_EDITOR.read_text())

    def test_bounce_bounds_native_probe(self):
        constants = CONSTANTS.read_text()
        macros = re.findall(
            r"^#define\s+gX_GFX_SSR_(?:MAX_BOUNCE_LIMIT|MIN_DISTANCE|"
            r"MAX_DISTANCE_LIMIT)\s+[^\n]+$", constants, re.M)
        self.assertEqual(len(macros), 3)
        ssr_h = SSR_H.read_text()
        start = ssr_h.index(
            "//[ai: idea=GX-I364] single-source clamp helpers")
        end = ssr_h.index("//ai: GX-I226 P2-3", start)
        helpers = ssr_h[start:end]
        probe = r'''
#include <assert.h>
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef void gX_I0;
typedef char gX_I8;
typedef int32_t gX_I32;
typedef float gX_F32;
typedef struct gX_RendererGFX_SSR
{
    gX_I32 maxBounces;
    gX_F32 bounceAtten;
    gX_F32 maxDistance;
} gX_RendererGFX_SSR;
''' + "\n".join(macros) + "\n" + helpers + r'''
int main(void)
{
    assert(gX_RendererGFX_SSR_ClampMaxBounces(-7) == 0);
    assert(gX_RendererGFX_SSR_ClampMaxBounces(INT32_MIN) == 0);
    assert(gX_RendererGFX_SSR_ClampMaxBounces(0) == 0);
    assert(gX_RendererGFX_SSR_ClampMaxBounces(1) == 1);
    assert(gX_RendererGFX_SSR_ClampMaxBounces(3) == 3);
    assert(gX_RendererGFX_SSR_ClampMaxBounces(4) == 3);
    assert(gX_RendererGFX_SSR_ClampMaxBounces(INT32_MAX) == 3);
    assert(gX_RendererGFX_SSR_ClampBounceAtten(-5.0f) == 0.0f);
    assert(!signbit(gX_RendererGFX_SSR_ClampBounceAtten(-0.0f)));
    assert(gX_RendererGFX_SSR_ClampBounceAtten(NAN) == 0.0f);
    assert(gX_RendererGFX_SSR_ClampBounceAtten(0.4f) == 0.4f);
    assert(gX_RendererGFX_SSR_ClampBounceAtten(1.0f) == 1.0f);
    assert(gX_RendererGFX_SSR_ClampBounceAtten(2.0f) == 1.0f);
    assert(gX_RendererGFX_SSR_ClampBounceAtten(INFINITY) == 1.0f);
    assert(gX_RendererGFX_SSR_ClampBounceAtten(-INFINITY) == 0.0f);
    assert(gX_RendererGFX_SSR_ClampMaxDistance(NAN) == 1.0f);
    assert(gX_RendererGFX_SSR_ClampMaxDistance(-INFINITY) == 1.0f);
    assert(gX_RendererGFX_SSR_ClampMaxDistance(-10.0f) == 1.0f);
    assert(gX_RendererGFX_SSR_ClampMaxDistance(0.0f) == 1.0f);
    assert(gX_RendererGFX_SSR_ClampMaxDistance(1.0f) == 1.0f);
    assert(gX_RendererGFX_SSR_ClampMaxDistance(100.0f) == 100.0f);
    assert(gX_RendererGFX_SSR_ClampMaxDistance(200.0f) == 200.0f);
    assert(gX_RendererGFX_SSR_ClampMaxDistance(201.0f) == 200.0f);
    assert(gX_RendererGFX_SSR_ClampMaxDistance(INFINITY) == 200.0f);
    assert(gX_RendererGFX_SSR_ParseMaxBounces(NULL) == 0);
    assert(gX_RendererGFX_SSR_ParseMaxBounces("") == 0);
    assert(gX_RendererGFX_SSR_ParseMaxBounces("0") == 0);
    assert(gX_RendererGFX_SSR_ParseMaxBounces("1") == 1);
    assert(gX_RendererGFX_SSR_ParseMaxBounces("3") == 3);
    assert(gX_RendererGFX_SSR_ParseMaxBounces("4") == 3);
    assert(gX_RendererGFX_SSR_ParseMaxBounces("-1") == 0);
    assert(gX_RendererGFX_SSR_ParseMaxBounces("4294967295") == 3);
    assert(gX_RendererGFX_SSR_ParseMaxBounces("-4294967295") == 0);
    assert(gX_RendererGFX_SSR_ParseMaxBounces(
        "999999999999999999999999") == 3);
    assert(gX_RendererGFX_SSR_ParseMaxBounces(
        "-999999999999999999999999") == 0);
    assert(gX_RendererGFX_SSR_ParseMaxBounces("abc") == 0);
    gX_RendererGFX_SSR ssr = { -9, -2.0f, -50.0f };
    gX_RendererGFX_SSR_NormalizeBounceSettings(&ssr);
    assert(ssr.maxBounces == 0);
    assert(ssr.bounceAtten == 0.0f);
    assert(ssr.maxDistance == 1.0f);
    ssr = (gX_RendererGFX_SSR){ 999, 99.0f, 9999.0f };
    gX_RendererGFX_SSR_NormalizeBounceSettings(&ssr);
    assert(ssr.maxBounces == 3);
    assert(ssr.bounceAtten == 1.0f);
    assert(ssr.maxDistance == 200.0f);
    ssr = (gX_RendererGFX_SSR){ 1, 0.4f, 100.0f };
    gX_RendererGFX_SSR_NormalizeBounceSettings(&ssr);
    assert(ssr.maxBounces == 1);
    assert(ssr.bounceAtten == 0.4f);
    assert(ssr.maxDistance == 100.0f);
    gX_RendererGFX_SSR_NormalizeBounceSettings(NULL);
    puts("bounce clamp probe ok");
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "probe.c"
            source.write_text(probe)
            subprocess.run(
                ["cc", "-std=gnu11", "-O0", "-g", "-Wall", "-Wextra",
                 "-Werror", str(source), "-o", str(root / "probe"), "-lm"],
                check=True)
            result = subprocess.run(
                [str(root / "probe")], check=True, capture_output=True,
                text=True)
            self.assertIn("bounce clamp probe ok", result.stdout)

    def test_bounce_shader_and_gate_contract(self):
        shader = SSR.read_text()
        for token in (
                "const int GX_SSR_MAX_BOUNCE_LIMIT = 3;",
                "MarchResult emptyMarchResult(vec3 rayStart, float stepSz)",
                "MarchResult r = emptyMarchResult(rayStart, stepSz);",
                "int bounceLimit = clamp(maxBounces, 0, "
                "GX_SSR_MAX_BOUNCE_LIMIT);",
                "float travelBudget = (maxDistance > 0.0) ? "
                "maxDistance : 0.0;",
                "float bounceAttenClamped = (bounceAtten > 0.0)\n"
                "        ? min(bounceAtten, 1.0) : 0.0;",
                "accMul *= bounceAttenClamped;",
                "float totalTrav = 0.0;",
                "int geometryHits = 0;",
                "MarchResult firstMr = emptyMarchResult(rayStart, traceStep);",
                "for (int b = 0; b <= GX_SSR_MAX_BOUNCE_LIMIT; b++) {",
                "if (b > bounceLimit) break;",
                "if (b > 0 && totalTrav >= travelBudget) break;",
                "float bounceMaxT = max(travelBudget - totalTrav, 0.0);",
                "mr.trav = clamp(mr.trav, 0.0, bounceMaxT);",
                "totalTrav += mr.trav;",
                "geometryHits += 1;",
                "float lift = curStep * 2.0 * 0.75;",
                "if (totalTrav + lift >= travelBudget) break;",
                "totalTrav += lift;",
                "curStart = mr.hitPos + outDir * lift;",
                "if (b == 0) firstMr = mr;",
                "if (b >= bounceLimit) break;",
                "if (debugMode == 40) {",
                "finalColor = vec4(totalTrav / budgetDenom,",
                "if (debugMode == 41) {",
                "finalColor = vec4(float(geometryHits), float(finalBounce),",
                "totalTrav / budgetDenom, 1.0);"):
            self.assertIn(token, shader)
        for stale in (
                "for (int b = 0; b <= maxBounces; b++)",
                "curMaxT = maxDistance - mr.trav;",
                "if (b >= maxBounces) break;",
                "bool firstSet = false;",
                "if (!firstSet) { firstMr = mr; firstSet = true; }",
                "curStart = mr.hitPos + outDir * (curStep * 2.0 * 0.75);"):
            self.assertNotIn(stale, shader)
        gate = GATE.read_text()
        for token in (
                "BOUNCE_DEBUG = 40",
                "BOUNCE_LIMIT = 3",
                "def bounce_document(overrides):",
                "def showcase_capture(",
                "def bounce_metrics(image, label):",
                "def require_bounce_limit(metrics, expected, label):",
                "def check_bounce_budget(run):",
                "bounds_preset_neg",
                "bounds_hook_neg",
                "bounds_preset_neg_first",
                "bounds_preset_high",
                "bounds_hook_high",
                "bounds_cumulative_near",
                "bounds_cumulative_far",
                "bounds_cumulative_hits_near",
                "bounds_cumulative_hits_far",
                "bounds_cumulative_hits_near3",
                "bounds_maxdist_neg",
                "bounds_maxdist_floor",
                "bounds_maxdist_high",
                "bounds_maxdist_max",
                "bounds_atten_neg",
                "bounds_atten_zero",
                "bounds_atten_high",
                "bounds_atten_one",
                "bounds_showcase_neg",
                "bounds_showcase_high",
                "bounds_showcase_maxdist",
                "bounds_showcase_maxdist_floor",
                "bounds_roundtrip_neg",
                "bounds_roundtrip_high",
                "bounds_roundtrip_default",
                "def bounce_hit_metrics(",
                "def preset_roundtrip(",
                "GX_GFX_PRESET_SAVE",
                "GX_T_BOUNCES",
                "GX_T_MAXDIST",
                "cumulative travel ratio out of bounds",
                "negative maxBounces left firstMr uninitialized",
                "negative bounceAtten was not clamped to zero",
                "high bounceAtten was not clamped to one",
                "cumulative budget did not restrict later geometry hits",
                "cumulative budget retained",
                "far fixture missing third geometry hits",
                "if not np.array_equal(neg_preset, neg_hook):",
                "if not np.array_equal(high_preset, high_hook):",
                "if not np.array_equal(md_neg, md_floor):",
                "if not np.array_equal(md_high, md_max):",
                "if not np.array_equal(show_md_map, show_md_floor):",
                "if neg_ssr.get(\"maxBounces\") != 0",
                "if high_ssr.get(\"maxBounces\") != 3",
                "if default_ssr.get(\"maxBounces\") != 1",
                "bounds = check_bounce_budget(run)"):
            self.assertIn(token, gate)

    def test_bounce_gate_metrics_and_document_helpers(self):
        source = json.loads(
            (ROOT / "resources/tools/gfx_reflection_lab.json").read_text())
        document = check.bounce_document({"maxDistance": 4.0})
        self.assertEqual(document["ssr"]["maxDistance"], 4.0)
        self.assertEqual(source["ssr"]["maxDistance"], 100.0)
        fresh = check.bounce_document({})
        self.assertEqual(fresh["ssr"]["maxDistance"], 100.0)
        clean = np.zeros((40, 40, 4), dtype=np.float32)
        clean[..., 3] = 1.0
        metrics = check.bounce_metrics(clean, "clean")
        self.assertEqual(metrics["active"], clean.shape[0] * clean.shape[1])
        self.assertEqual(float(metrics["ratio"].max()), 0.0)
        self.assertEqual(set(metrics["limit"].tolist()), {0})
        check.require_bounce_limit(metrics, 0, "clean")
        with self.assertRaisesRegex(RuntimeError, "bounce limit"):
            check.require_bounce_limit(metrics, 1, "clean")
        with self.assertRaisesRegex(RuntimeError, "too few active"):
            hidden = clean.copy()
            hidden[..., 3] = 0.0
            check.bounce_metrics(hidden, "hidden")
        nonfinite = clean.copy()
        nonfinite[0, 0, 0] = np.nan
        with self.assertRaisesRegex(RuntimeError, "non-finite SSR map"):
            check.bounce_metrics(nonfinite, "nonfinite")
        over = clean.copy()
        over[0, 0, 0] = 1.5
        with self.assertRaisesRegex(RuntimeError, "cumulative travel ratio"):
            check.bounce_metrics(over, "over")
        bad_limit = clean.copy()
        bad_limit[0, 0, 2] = 1.5
        with self.assertRaisesRegex(RuntimeError, "decoded bounce limit"):
            check.bounce_metrics(bad_limit, "bad limit")
        bad_final = clean.copy()
        bad_final[0, 0, 1] = 1.0 / 3.0
        with self.assertRaisesRegex(RuntimeError, "final bounce exceeds"):
            check.bounce_metrics(bad_final, "bad final")
        hit_clean = np.zeros((40, 40, 4), dtype=np.float32)
        hit_clean[..., 3] = 1.0
        hit_clean[..., 0] = 2.0
        hit_clean[..., 1] = 2.0
        hit_clean[..., 2] = 0.5
        hit_metrics = check.bounce_hit_metrics(hit_clean, "hit clean")
        self.assertEqual(hit_metrics["active"], 1600)
        self.assertEqual(set(hit_metrics["hits"].tolist()), {2})
        self.assertEqual(set(hit_metrics["final"].tolist()), {2})
        self.assertAlmostEqual(float(hit_metrics["ratio"].max()), 0.5)
        with self.assertRaisesRegex(RuntimeError, "too few active"):
            hidden_hits = hit_clean.copy()
            hidden_hits[..., 3] = 0.0
            check.bounce_hit_metrics(hidden_hits, "hidden hits")
        with self.assertRaisesRegex(RuntimeError, "cumulative travel ratio"):
            over_hits = hit_clean.copy()
            over_hits[0, 0, 2] = 1.5
            check.bounce_hit_metrics(over_hits, "over hits")
        with self.assertRaisesRegex(RuntimeError, "decoded geometry hit"):
            many_hits = hit_clean.copy()
            many_hits[0, 0, 0] = 5.0
            check.bounce_hit_metrics(many_hits, "many hits")
        with self.assertRaisesRegex(RuntimeError, "decoded final bounce"):
            far_final = hit_clean.copy()
            far_final[0, 0, 1] = 4.0
            check.bounce_hit_metrics(far_final, "far final")
        with self.assertRaisesRegex(RuntimeError, "geometry hits exceed"):
            impossible = hit_clean.copy()
            impossible[0, 0, 0] = 3.0
            impossible[0, 0, 1] = 1.0
            check.bounce_hit_metrics(impossible, "impossible hits")

    def test_gate_is_registered(self):
        self.assertIn("ssr-hiz-route-check", self.makefile)
        self.assertIn(
            "test_ssr_hiz_route_contract.py",
            self.makefile
            + (ROOT / "scripts" / "fixtures" / "check_fast_tests.txt").read_text())


if __name__ == "__main__":
    unittest.main()
