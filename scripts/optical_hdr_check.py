#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I112 C2c optical placement gate. Diffraction and god rays must write
#   the same private linear HDR target the display pass transforms; lens flare
#   must write the display target after that transform. Each effect must also
#   remain visible on a scene where it is authored. This pins placement and
#   contribution, not art direction.

import re
import sys

import numpy as np

import audit_common as audit


OUT = audit.SCRATCH / "optical_hdr_check"
SHOWCASE = "--showcase"
CARTRIDGE = "--cartridge-y2k"
BASE = {
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_NO_AE": "1",
    "GX_T_HUD": "0",
    "GX_T_TAA": "0",
    "GX_T_BLOOM": "0",
    "GX_T_SSR": "0",
    "GX_T_SSAO": "0",
    "GX_T_FOG": "0",
    "GX_T_DIFFRACTION": "0",
    "GX_T_GODRAY": "0",
    "GX_T_LENSFLARE": "0",
}
#ai: GX-I140 — hold HDR staging constant while bloom/SSGI stay off. SSAO
#   requires HDR but does not load the bloom composite shader.
STAGED_BASE = {**BASE, "GX_T_SSAO": "1"}
CARTRIDGE_BASE = {
    "GX_FIXED_DT": "%.12f" % (1.0 / 60.0),
    "GX_T_TAA": "0",
    "GX_T_BLOOM": "0",
    "GX_T_SSAO": "1",
}


def capture(tag, extra, *, scene=SHOWCASE, base=BASE, width=640, height=480,
            frames=90, shot_frame=80, trace=False):
    directory = OUT / tag
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob("*.png"):
        old.unlink()
    environment = dict(base)
    environment.update(extra)
    if trace:
        environment["GX_TONEMAP_TRACE"] = "1"
    result = audit.run_scene(scene, audit.scene_env(environment, clean=True),
        width=width, height=height, frames=frames, shot_frame=shot_frame,
        screenshot_dir=directory, timeout=180, check=False)
    log = audit.strip_ansi(result.stdout or "")
    shot = audit.newest_shot(directory)
    if result.returncode != 0 or shot is None:
        raise RuntimeError(f"{tag}: exit {result.returncode}, shot={shot}")
    if "[ ERROR ]" in log or "GL_DEBUG [HIGH]" in log:
        raise RuntimeError(f"{tag}: engine/GL error in log")
    return audit.load_rgb(shot), log


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


#ai: GX-I200 — the positive contribution must be the flare's narrow sun-to-
#   center band, not any sufficiently large image change.
def flare_region_metrics(diff, sun_x):
    height, width = diff.shape
    yy, xx = np.mgrid[0:height, 0:width]
    uvx = (xx + 0.5) / width
    uvy = 1.0 - (yy + 0.5) / height
    band = (np.abs(uvx - sun_x) < 0.05) & (uvy > 0.35)
    mask = diff > 4.0
    total = float(mask.sum())
    inside = float((mask & band).sum())
    return {
        "band_fraction": inside / total if total else 0.0,
        "band_mean": float(diff[band].mean()),
        "outside_mean": float(diff[~band].mean()),
        "changed": float(mask.mean()),
    }


def main():
    if not audit.BIN.is_file():
        print(f"OPTICAL_HDR: missing binary: {audit.BIN}", file=sys.stderr)
        return 1
    try:
        _, log = capture("trace", {
            "GX_T_DIFFRACTION": "1",
            "GX_T_GODRAY": "1",
            "GX_T_LENSFLARE": "1",
        }, trace=True)
        hdr = re.search(r"HDR_COMPOSE: target=(\d+) staged=1 effects=1", log)
        state = re.search(r"STATE: ssr=\d+ bloom=(\d+)", log)
        diffraction = re.search(
            r"diffraction: .*domain=hdr source=(\d+) target=(\d+)", log)
        godray = re.search(
            r"godray: domain=hdr source=(\d+) target=(\d+)", log)
        display = re.search(
            r"DISPLAY_PASS: source=(\d+) target=(\d+) domain=display", log)
        lensflare = re.search(
            r"lensflare: domain=display target=(\d+) sunUV=\(([-\d.]+),([-\d.]+)\) onscreen=(\d)",
            log)
        require(hdr, "linear HDR compose trace missing")
        require(state, "state trace missing")
        require(state.group(1) == "0", "cold optical run forced bloom on")
        require(diffraction, "diffraction HDR-domain trace missing")
        require(godray, "god-ray HDR-domain trace missing")
        require(display, "display-pass trace missing")
        require(lensflare, "lens-flare display-domain trace missing")

        hdr_id = hdr.group(1)
        display_source = display.group(1)
        display_target = display.group(2)
        require(diffraction.group(2) == hdr_id,
            "diffraction did not write the HDR compose target")
        require(godray.group(2) == hdr_id,
            "god rays did not write the HDR compose target")
        require(diffraction.group(1) != hdr_id
                and godray.group(1) != hdr_id,
            "optical effect generated from its own compose target")
        require(display_source == hdr_id,
            "display did not transform the HDR compose target")
        require(display_target != hdr_id,
            "display target aliases the HDR compose target")
        require(lensflare.group(1) == display_target,
            "lens flare did not write the display target")
        require(lensflare.group(4) == "0",
            "default showcase sun should be offscreen for the cull case")

        order = [hdr, diffraction, godray, display, lensflare]
        positions = [log.find(match.group(0)) for match in order]
        require(all(position >= 0 for position in positions),
            "optical trace line missing")
        require(positions == sorted(positions),
            "optical pass order is not HDR effects -> display -> lens flare")

        off, _ = capture("diffraction_off", {
            "GX_CARTRIDGE_DIFFRACTION": "0",
            "GX_T_DIFFRACTION": "0",
        }, scene=CARTRIDGE, base=CARTRIDGE_BASE, width=1024, height=768,
            frames=120, shot_frame=100)
        on, on_log = capture("diffraction_on", {
            "GX_CARTRIDGE_DIFFRACTION": "1",
            "GX_T_DIFFRACTION": "1",
        }, scene=CARTRIDGE, base=CARTRIDGE_BASE, width=1024, height=768,
            frames=120, shot_frame=100)
        require("HDR_COMPOSE: target=" in on_log
                and "staged=1 effects=1" in on_log,
            "cold diffraction did not stage HDR")
        require("diffraction: " in on_log and "domain=hdr" in on_log,
            "cold diffraction did not reach the HDR pass")
        require(re.search(r"STATE: ssr=\d+ bloom=0", on_log) is not None,
            "cold diffraction forced bloom on")
        delta = audit.mean_abs_diff(off, on)
        changed = audit.diff_frac(off, on, cut=8.0)
        require(delta > 0.07 and changed > 0.002,
            "diffraction does not visibly contribute "
            f"(mean={delta:.3f}, changed={changed:.3%})")

        off, _ = capture("showcase_off", {}, base=STAGED_BASE)
        for effect, toggle in (("godray", "GX_T_GODRAY"),):
            image, _ = capture(effect, {toggle: "1"}, base=STAGED_BASE)
            delta = audit.mean_abs_diff(off, image)
            changed = audit.diff_frac(off, image, cut=4.0)
            require(delta > 0.02 and changed > 0.001,
                f"{effect} does not visibly contribute "
                f"(mean={delta:.3f}, changed={changed:.3%})")
        #ai: GX-I197 — a rejected star/scatter generation must not publish its
        #    scratch; the final frame must match the effect-off baseline.
        for effect, toggle, reject_hook, gl_fail_hook, trace_hook, zero_env in (
                ("godray", "GX_T_GODRAY",
                 "GX_T_GODRAY_DRAW_REJECT_FRAME",
                 "GX_T_GODRAY_DRAW_GL_FAIL_FRAME", "GX_T_GODRAY_TRACE",
                 {"GX_T_GODRAYDENSITY": "0", "GX_T_GODRAYWEIGHT": "0"}),
                ("diffraction", "GX_T_DIFFRACTION",
                 "GX_T_DIFFRACTION_DRAW_REJECT_FRAME",
                 "GX_T_DIFFRACTION_DRAW_GL_FAIL_FRAME",
                 "GX_T_DIFFRACTION_TRACE",
                 {"GX_T_DIFFRACTION_INTENSITY": "0"})):
            zero, _ = capture(f"{effect}_zero", {
                toggle: "1", **zero_env,
            }, base=STAGED_BASE)
            #ai: the screenshot request at frame 80 presents the frame-78
            #    render on this capture path; reject that rendered frame.
            rejected, rejected_log = capture(f"{effect}_reject", {
                toggle: "1", reject_hook: "78", trace_hook: "1",
            }, base=STAGED_BASE)
            delta = audit.mean_abs_diff(zero, rejected)
            changed = audit.diff_frac(zero, rejected, cut=4.0)
            require(delta < 0.01 and changed < 0.0001,
                f"rejected {effect} published its scratch "
                f"(mean={delta:.3f}, changed={changed:.3%})")
            require(re.search(
                rf"{effect.upper()}_ACCEPT: frame=78 accepted=0",
                rejected_log) is not None,
                f"rejected {effect} generation was not observed")
            gl_failed, gl_log = capture(f"{effect}_glfail", {
                toggle: "1", gl_fail_hook: "78", trace_hook: "1",
            }, base=STAGED_BASE)
            delta = audit.mean_abs_diff(zero, gl_failed)
            changed = audit.diff_frac(zero, gl_failed, cut=4.0)
            require(delta < 0.01 and changed < 0.0001,
                f"GL-error {effect} published its scratch "
                f"(mean={delta:.3f}, changed={changed:.3%})")
            require(re.search(
                rf"{effect.upper()}_ACCEPT: frame=78 accepted=0",
                gl_log) is not None,
                f"GL-error {effect} generation was not observed")

        #ai: GX-I136 — the showcase sun is offscreen and must not paint an edge
        #    flare. The shader-level lensflare-check owns positive on-screen
        #    star rendering; this gate owns the C admission/cull split.
        flare_off, _ = capture("lensflare_offscreen_off", {
            "GX_T_SUNDIR": "1,-0.8,1",
            "GX_LENSFLARE_TRACE": "1",
        }, base=STAGED_BASE)
        flare_on, flare_log = capture("lensflare_offscreen_on", {
            "GX_T_SUNDIR": "1,-0.8,1",
            "GX_T_LENSFLARE": "1",
            "GX_LENSFLARE_TRACE": "1",
        }, base=STAGED_BASE)
        require("LENSFLARE_CULL" in flare_log,
            "offscreen lens flare was not culled")
        cull_delta = audit.mean_abs_diff(flare_off, flare_on)
        cull_changed = audit.diff_frac(flare_off, flare_on, cut=4.0)
        require(cull_delta < 0.01 and cull_changed < 0.0001,
            "offscreen lens flare painted the edge "
            f"(mean={cull_delta:.3f}, changed={cull_changed:.3%})")

        #ai: GX-I200 — the flare source must be true sky. The old pitch -15
        #    pose sits below the floor (CAMDUMP y=-2.33), so the admitted sun
        #    is occluded at depth 0.99 and the flare correctly paints nothing.
        #    The positive pair is above the floor with an explicit in-front
        #    sun; the occluded pair keeps that sun and returns under the floor.
        flare_fixture = {
            "GX_CAM_YAW": "45",
            "GX_CAM_DIST": "9",
            "GX_CAM_FOV": "45",
            "GX_T_SUNDIR": "0.7,-0.14,0.7",
            "GX_LENSFLARE_TRACE": "1",
            "GX_LENSFLARE_DEPTH_PROBE": "1",
        }
        flare_sky_off, _ = capture("lensflare_onscreen_off", {
            **flare_fixture, "GX_CAM_PITCH": "10",
        }, base=STAGED_BASE)
        flare_sky_on, onscreen_log = capture("lensflare_onscreen", {
            **flare_fixture, "GX_CAM_PITCH": "10",
            "GX_T_LENSFLARE": "1",
        }, base=STAGED_BASE)
        hits = re.findall(
            r"LENSFLARE_SUN raw=\(([-\d.]+),([-\d.]+)\) onscreen=(\d) behind=(\d)",
            onscreen_log)
        require(hits and hits[-1][2] == "1",
            "on-screen lens flare pose was not admitted")
        require("LENSFLARE_CULL" not in onscreen_log,
            "on-screen lens flare was culled")
        probes = re.findall(
            r"LENSFLARE_DEPTH_PROBE: uv=\([-\d.]+,[-\d.]+\) "
            r"direct=(\d+),(\d+) d=([\d.]+) ok=(\d)", onscreen_log)
        require(probes and probes[-1][3] == "1"
                and float(probes[-1][2]) >= 0.999,
            "on-screen lens flare sun is not true sky depth")
        sky_delta = audit.mean_abs_diff(flare_sky_off, flare_sky_on)
        sky_changed = audit.diff_frac(flare_sky_off, flare_sky_on, cut=4.0)
        require(sky_delta > 0.1 and sky_changed > 0.005,
            "on-screen lens flare does not visibly contribute "
            f"(mean={sky_delta:.3f}, changed={sky_changed:.3%})")
        sun_x = float(hits[-1][0])
        flare = flare_region_metrics(
            np.abs(flare_sky_on - flare_sky_off).mean(axis=2), sun_x)
        require(flare["changed"] > 0.01 and flare["band_fraction"] > 0.6
                and flare["outside_mean"] < 0.5
                and flare["band_mean"] > 2.0,
            "on-screen lens flare is not a localized sun-to-center band "
            f"(changed={flare['changed']:.3%}, "
            f"band={flare['band_fraction']:.3f}, "
            f"outside={flare['outside_mean']:.3f})")

        flare_occ_off, _ = capture("lensflare_occluded_off", {
            **flare_fixture, "GX_CAM_PITCH": "-15",
        }, base=STAGED_BASE)
        flare_occ_on, occluded_log = capture("lensflare_occluded_on", {
            **flare_fixture, "GX_CAM_PITCH": "-15",
            "GX_T_LENSFLARE": "1",
        }, base=STAGED_BASE)
        occ_hits = re.findall(
            r"LENSFLARE_SUN raw=\(([-\d.]+),([-\d.]+)\) onscreen=(\d) behind=(\d)",
            occluded_log)
        require(occ_hits and occ_hits[-1][2] == "1",
            "occluded lens flare pose was not admitted")
        occ_probes = re.findall(
            r"LENSFLARE_DEPTH_PROBE: uv=\([-\d.]+,[-\d.]+\) "
            r"direct=(\d+),(\d+) d=([\d.]+) ok=(\d)", occluded_log)
        require(occ_probes and occ_probes[-1][3] == "1"
                and float(occ_probes[-1][2]) < 0.999,
            "occluded lens flare sun is not behind geometry")
        occ_delta = audit.mean_abs_diff(flare_occ_off, flare_occ_on)
        occ_changed = audit.diff_frac(flare_occ_off, flare_occ_on, cut=4.0)
        require(occ_delta < 0.01 and occ_changed < 0.0001,
            "occluded lens flare painted the source "
            f"(mean={occ_delta:.3f}, changed={occ_changed:.3%})")

        #ai: GX-I141 — seed inherited additive blend state before the HDR
        #    compose. The compose must replace, so the injected-additive frame
        #    must match the normal replace frame exactly.
        compose_base = {"GX_T_DIFFRACTION": "1"}
        compose_replace, _ = capture(
            "compose_replace", compose_base, scene="--showcase-minimal",
            frames=81, shot_frame=80)
        compose_add, compose_log = capture(
            "compose_add", {**compose_base, "GX_T_BLOOM_COMPOSE_ADD": "1"},
            scene="--showcase-minimal", frames=81, shot_frame=80)
        require("HDR_COMPOSE: target=" in compose_log
                and "staged=1 effects=1" in compose_log,
            "compose-add probe did not stage HDR")
        compose_delta = audit.mean_abs_diff(compose_replace, compose_add)
        compose_changed = audit.diff_frac(compose_replace, compose_add, cut=0.5)
        require(compose_delta < 0.01 and compose_changed < 0.0001,
            "inherited additive compose state changed the HDR image "
            f"(mean={compose_delta:.4f}, changed={compose_changed:.4%})")

        print("OPTICAL_HDR: PASS")
        print(f"  hdr target={hdr_id} display target={display_target}")
        print("  diffraction/godray=HDR before display; "
              "lensflare=display overlay")
        print(f"  lensflare offscreen cull: mean={cull_delta:.3f}, "
              f"changed={cull_changed:.3%}")
        print(f"  lensflare sky depth: {float(probes[-1][2]):.6f}, "
              f"mean={sky_delta:.3f}, changed={sky_changed:.3%}, "
              f"band={flare['band_fraction']:.3f}")
        print(f"  lensflare occluded depth: {float(occ_probes[-1][2]):.6f}, "
              f"mean={occ_delta:.3f}, changed={occ_changed:.3%}")
        print(f"  compose-add A/B: mean={compose_delta:.6f}, "
              f"changed={compose_changed:.6%}")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"OPTICAL_HDR: FAIL — {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
