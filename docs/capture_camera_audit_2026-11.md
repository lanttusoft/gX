# Offscreen capture camera ownership audit — 2026-11-27

Read-only review by **GPT-6.2 Sol (`openai/gpt-6.2-sol`)** at `7e951f9`,
with the planar-sky change landed in `156c862`. Source and display-free checks
only; no build, GPU gate or repository edit was performed by the reviewer.
The audit covers the GFX frame graph, the renderer entry points that feed or
share capture code, and adjacent shadow/depth producers.

## Verdict

**No P0 established.** The planar-sky fix is correct: at the normal capture
extent, sky and models use the same reflected forward/up, vertical FOV and
storage orientation. A roll or tilted plane does not require another UV flip.
The supplied gate detects the original wrong-camera route, but its single
sky-colour patch does not establish per-ray registration or state restoration.

The highest-value follow-up is to stop mirror and cubemap geometry from
reading the **main view's** screen-space lighting: the Forward+ light grid,
SSAO and contact-shadow maps were built for the main camera, not the capture
view.

## Findings

| Priority | Finding |
|---|---|
| **P1 C01** | **Capture geometry consumes main-view screen-space inputs. FIXED (2026-11-27).** `gfx_pipeline.c:1882-1889` schedules reflections before this view's grid. The standard program kept `clusteredEnabled`, `enableSSAO` and contact enabled; the mirror/cubemap setup overrode camera/lighting but not those consumers. Light tiles were indexed by capture pixel but built for the main view; AO/contact sampled `gl_FragCoord / resolution`. `gX_RendererGFX_Shader_SetCaptureScreenSpace` now scopes all three off for planar and cubemap model draws and restores them for the main pass. `capture-screen-space-check`: main SSAO delta 17.02, planar 3D ROI 0.0000/0.0, trace main=0 -> main=1; the legacy control keeps main=1 through the capture. A poisoned AO/contact field remains the stronger visual follow-up. |
| **P1 C02** | **Tagged SSR aux mixed plane ownership and bounce depth. FIXED (2026-11-27).** The pair loop writes A's `reflection.mvp` but the shared normal/distance ended with B; the aux path bound A's color/D24/VP with B's `n,d`. It now requires a current A write (`filledThisFrame`) and uses A's `planarDist[0]`/`planarNormal[0]`; `GX_T_SSR_AUX_PAIR_LEGACY=1` keeps the old mixed tuple as the control. `ssr-aux-pair-check` reports exact `n=(1,0,0)` vs legacy `n=(-1,0,0)` and a 6.27-mean image delta. The optional second bounce now renders into a **private sampleable D24**; the consumer binds that depth, and `GX_T_PLANAR_BOUNCE_LEGACY=1` pairs the bounce color with the first-bounce D24 as the control. The capture previously attached `planarDepthTex[bounce plane]`, overwriting the first-bounce depth used by other consumers. `gfx-planar-material-check`: bounce depth 112 vs first 100, legacy 100/100; floor image delta 1.499 mean / 11.30% pixels, legacy exact with the one-bounce image. Pair history now tracks **per-side plane normal/distance, frame continuity and successful writes**, and stores the history MVP separately; a half-filled pair clears both histories instead of committing one stale side, and `GX_T_MIRROR_PAIR_HISTORY_LEGACY=1` keeps stale history as the control. `ssr-aux-pair-check` move arm: moved slab at frame 12, current clears history, legacy keeps it, image delta 7.537 mean / 26.43% at frame 14. `mirror-check` settle 0.000 after pinning auto exposure off in the fixture (the old 2.536 was exposure adaptation, not feedback). |
| **P1 C03** | **Legacy forward dynamic-cube reader invents the eye. FIXED (2026-11-27).** The producer reflects once across the first eligible plane and records that position; the default reader mirrored `camera.camera3D.position` across each receiver's plane and admitted `cubeReady` without a current completed cube. The consumer now requires `cubeUpdatedThisFrame` and a nonzero dynamic cube, uses the producer's `dynamicCapturePosition` for every consumer, and keeps the old per-receiver gameplay-camera origin behind `GX_T_DYNAMIC_LEGACY_ORIGIN=1`. `dynamic-origin-check`: fixed translation shake on the two-plane pair fixture; current consumers match `recorded=(13.5912,3.6943,5.7276)`, legacy splits into `(-1.768,3.804,5.768)` / `(-9.768,3.804,5.768)`, image delta 1.768 mean / 38.41% pixels; `GX_T_CUBEMAP_SKIP_FROM=25` captures nothing and reports `current=0`. The corrected env origin also reduces the probe-vs-env near delta (`probe-check`: 0.0174 mean / 0.0001 fraction vs 0.0220 / 0.0010 before), so that gate now has a 0.005 mean floor plus a 0.00005 fraction floor; a zero response still fails. `water-check` fails at `sky-top 5.029` identically at pre-C03, recorded as pre-existing. The planar owner gate also re-baselines with the corrected env origin: `curved_control=774820/max1.7526`, `owner_fallback=3146/0.0514`, seam legacy max 90.92; exact p99.9 5.67 is unchanged. |
| **P1 C04** | **Hybrid SDF uses the gameplay camera against render-camera buffers. FIXED (2026-11-27).** All nonzero `hybridMode` paths used `camera.camera3D`, while GFX refreshes `camera.render3D` and opaque/SSR use it. Under view shake, SDF silhouettes, depth comparisons, normals and vector ownership named different rays. Hybrid modes now select `camera.render3D`; standalone/backdrop keep the internal/gameplay selection. The low-res color fill maps its target pixel to the host raster extent (mode 1 at `renderScale=0.35` is 224x168 against a 640x480 source) and starts from the host projection aspect, while all shared modes receive the common TAA jitter (mode 1 previously had none). `GX_T_RAYMARCH_HYBRID_LEGACY=1` keeps the gameplay camera, target-res mapping and mode-1 zero jitter as the control; standalone/cubemap draws reset the shared source extent to zero. `hybrid-camera-check` fixes translation shake and compares combined depth against analytic sphere rays: current SDF depth matches `render=(-0.1765,-0.1093,7.9599)` at 4.05e-7 and misses the gameplay camera by 0.0203; legacy matches `gameplay=(0,0,8)` at 2.52e-7 and misses the render camera by 0.022; current-vs-legacy depth differs on 55,361 pixels (max 0.0216), static depth is identical, and repeat is exact. Mode 1/4/5 share the TAA jitter set; legacy mode 1 stays zero and source extent zero. |
| **P1 C05** | **IBL BRDF LUT reads inverted roughness. FIXED (2026-11-27).** The producer integrated `roughness=fragTexCoord.y`; the consumer looks up `(NdotV, rough)` in native storage, so a `.1` material received `.9` coefficients while sampling the low-roughness prefilter mip. The producer now writes `1.0 - fragTexCoord.y`, making roughness increase with native V. `test_ibl_brdf_roughness_contract.py` pins the mapping and the consumer; `pbr-night-check` passes. `pbr-check`'s IBL-refresh arm reports delta 3.44 on this software display, identical with the old and new line, so it is not a BRDF regression. The asymmetric roughness-ramp GPU witness remains a follow-up. |
| P2 C06 | Planar target scope leaks: the initial `BeginTexture` had no matching end; procedural sky pushes/pops its own target; the later begin ends at the capture end or a failure exit. **FIXED (2026-11-27).** The initial clear is closed before the sky and the dedicated FBO's draw/read buffers are selected only after binding. The geometry `BeginTexture` now names the actual dedicated FBO (not the wrapper), so the buffer audit's `target_end` identity matches. `gX_Drawing_BeginTexture`/`EndTexture` keep a target stack: a nested sky restores the enclosing dedicated FBO, viewport and projection/modelview; top-level ends keep the historical unbind-to-default contract. `planar-scope-check` runs `GX_GFX_BUFFER_AUDIT=1` plus `GX_DRAW_TARGET_TRACE=1` and requires zero `frame_scope_leak`, zero `target_end match=0`, no scope underflow/overflow, balanced scopes and at least one nested FBO/viewport restore; it reports `nested_restores=30`. Planar sky/owner/capture/material and reflection gates pass; the owner fallback remains 3146 px. |
| P2 C07 | Cubemap and IBL setup leak state outside their advertised captures: seamless filtering is enabled outside the saved cap set; sky-only callback leaves RHI ortho installed; IBL binds its own FBO before saving state and deletes it on success; convolution loses split read bindings. **FIXED (2026-11-27).** `gX_GL_State` now snapshots/restores `TEXTURE_CUBE_MAP_SEAMLESS` and the split draw/read bindings (only for caller FBOs; default `GL_BACK` is left alone). `gX_Cubemap_Render`/`RenderEx` snapshot and restore the RHI modelview/projection/mode, so the sky-only early return cannot leave ortho installed; `RenderEx` logs `CUBEMAP_STATE` fbo/seamless/rhi restore and diffs the full GL state. The IBL block snapshots before binding its scratch FBO, restores the caller FBO/draw/read/viewport/matrices/program, pops the scoped state and logs `IBL_STATE`; the scratch FBO is deleted after the caller state is restored. `cubemap-state-check` runs IBL + four probe captures: 60 `CUBEMAP_STATE` lines all `fbo_ok=1 seamless_ok=1 rhi_ok=1`, one IBL line with draw/read restored, no `GL_STATE_DIFF cubemap_capture/ibl_capture`; `rhi-gl33-check` passes split-fbo/nested-pop. |
| P2 C08 | Sky/fog angular convention is correct; seam, source and per-view freshness are weaker. RT loader clamps both axes; water accepts age-one sky LUT; `skyLutFrame` has no texture generation; fog keys by frame + fog texture, not producing view/sky generation. **FIXED (2026-11-27).** Equirect targets carry an `equirect` flag; the RT loader sets longitude `REPEAT` and latitude `CLAMP_TO_EDGE` on load/reload. The sky LUT stores its texture generation and a sky-state token (sun/sky/base inputs, excluding the animated clock); `Sky_LutFresh` rejects a missing/reloaded texture or a changed token, while water may still use age-one cloud phase only when the token matches. `GX_T_SKY_LUT_TOKEN_LEGACY=1` keeps the old age-only acceptance as the control. The fog LUT stores a view token (render VP/fovy/aspect) plus its texture generation; `FogVolume_LutFresh`/`Current` require the current sky token and view token, so a camera move rejects age-one fog until the producer republishes. `sky-fog-freshness-check`: wrap `s=10497/t=33071`; a frame-12 sky edit drops water from `lut` to `cube` with the token and recovers at frame 13; the legacy token keeps `lut`; a frame-12 camera move makes fog freshness `0`, recovering to `1` at frame 14. `water-sky-freshness-check` still passes. |
| P2 C09 | Projection/jitter differs at composition boundaries: water DrawTo supplies unjittered P against jittered scene depth; contact/SSAO use unjittered matrices against raster jitter; planar sky receives RT aspect while geometry/VP/coverage/fog recompute from scene extent (currently equal). **FIXED (2026-11-27).** One `gfx_projection_jittered` helper folds the active `taa.jitter` into the projection used by water DrawTo (vertex and inverse VP), SSGI, GTAO and contact; SSR keeps the same jittered VP. `GX_T_WATER_LEGACY_JITTER=1` and `GX_T_AO_LEGACY_JITTER=1` keep only their own unjittered controls. The planar sky remains intentionally unjittered (the mirror capture zeros TAA jitter); the capture now rejects a target whose aspect differs from the scene extent and traces `PLANAR_SKY_EXTENT`. `jitter-boundary-check` on a 961x601 TAA frame requires water/SSGI/GTAO/contact to share one nonzero jitter, water-only and AO-only legacy controls to drop only their paths, and every planar sky target/render extent to match. |
| P2 C10 | Raymarch cube API has the face camera but not a face-sized projection; point-shadow non-90° FOV is incompatible with canonical sampling. **FIXED (2026-11-27).** Point-shadow capture now uses the canonical 90° face projection regardless of authored `shadowFov`; `GX_T_POINT_SHADOW_FOV_LEGACY=1` keeps the authored value as the control. Owned cubemap FBOs attach a temporary 2D color before depth so they are complete on GL 3.3 (the prior colorless FBO made the simple render path draw nothing). `rm_cubemap_draw_face` draws one face-sized ortho quad, overrides `res` to the face extent and keeps the canonical 90° face camera; `GX_T_RAYMARCH_CUBE_LEGACY=1` restores the `Begin3D` perspective quad. `GX_T_RAYMARCH_CUBE_PROBE` samples all six generated faces after the host frame. `cube-projection-check`: authored 60/90 current frames are pixel-equal (mean <0.05), legacy 60 vs 90 differ by 2.94 mean / 5.18% pixels, all six RM faces carry content (`std=0.0089..0.0975`, direction-sensitive means) while the legacy faces are a uniform 0.4773-luma clear. |
| P2 C11 | `GX_PLANAR_VIEW` tests handles, not current-capture freshness; it blits a scene-sized source rectangle and presents through the normal pipeline. `planar-sky-check` repeats an ROI mean, not a pixelwise exact frame. **FIXED (2026-11-27).** The diagnostic now calls `gX_RendererGFX_Planar_GetCapture(gfx, 0, …)` and presents only a current plane-0 color/depth/generation tuple; a rejected capture falls back to the composite. It blits `planarView.width/height`, not the scene extent, and traces `PLANAR_VIEW` with scene/capture/generation/valid/source/dest/fbo/color. `planar-sky-check` now compares full frames pixelwise (`max=0`), requires the frame-30 trace to be current with source/dest 960x600, and runs a `GX_T_PLANAR_CAPTURE_FAIL=0` arm whose view and normal composites are pixel-identical. The gate input closure now includes `gfx_pipeline.c`, `reflection.h`, `load.c`, `update.c`, `showcase.c` and `scene.c`. The same gate adds a rolled-camera/odd-aspect arm (`GX_CAM_ROLL=18`, 961x601): the mirror-RT landmark projection is 1.97 px from the logged mirror VP oracle, the composite direct/ghost left edges are 0.14 px from the main-VP reflected-cube oracle, the sky asymmetry is 25.8/62.0, plane depth is finite at 961x601, and both rolled frames repeat pixelwise. |

## Capture matrix summary

- **Main scene, SSR, water, fog:** current DrawTo `camera.render3D` with matching
  `camera.renderView`, scene aspect/clips and standard jitter.
- **Planar color/geometry:** literal reflected camera per plane; procedural sky
  uses the same reflected basis. Stored VP and coverage use the same unjittered
  projection; forward sampling uses the capture VP without an extra flip.
- **Planar owner/coverage:** owner = main camera, raster list; coverage =
  reflected camera with a temporary depth-shader VP. The owner map's screen UV
  expects the main view; the coverage depth expects the mirror VP.
- **Dynamic cube / probe / IBL:** square 90° face cameras with canonical
  `+X,-X,+Y,-Y,+Z,-Z` targets and `-Y,-Y,+Z,-Z,-Y,-Y` ups. Sky is rotation-only
  from the canonical face basis, independent of the face eye.
- **SSR normal/material/source/Hi-Z:** main camera and jitter; auxiliary/terminal
  planar paths use the producer tuple. No extra camera render.
- **Sky/fog LUTs:** rotation-only main basis for sky; fog keeps the main
  position for positional fog; both store bottom row `+Y`, yaw from `+X`.
- **Hybrid SDF:** host render camera and raster source extent/jitter since C04;
  standalone/backdrop keep the internal/gameplay camera.
- **Sun/CSM/point/spot:** world-space light cameras, independent of the view
  capture; point/spot faces use canonical 90° bases.

## Verification and sequencing

Existing gates: `planar-sky-check` pins the repaired vs legacy planar sky at
960x600 and a repeat mean; `reflect-check` covers reflection fidelity and cube
orientation; `planar-owner-gate-check`, `planar-capture-check`,
`planar-ssr-fallback-check`, `ssr-aux-plane-check` and `mirror-check` cover
ownership/routes; `reflection-systems-lab-check` covers tier counts and probe
generation; `hybrid-camera-check` pins the hybrid SDF render camera, host
source extent/jitter and the legacy control.

The first hardening slice is partially landed:

1. **Done:** scope `clusteredEnabled=0`, `enableSSAO=0` and
   `enableContact=0` around mirror and cubemap geometry; keep world-space
   lights/shadows. `capture-screen-space-check` pins the helper trace, the
   main-view SSAO delta and the unchanged mirror 3D ROI.
2. **Scope leak and identity done:** the initial wrapper scope closes before
   the sky, the dedicated FBO selects its buffers after binding, and the
   geometry scope names that FBO; nested targets restore it. `planar-scope-check`
   requires zero buffer-audit leaks, zero target-identity mismatches and a
   nested FBO/viewport restore.
3. The rolled/odd-aspect planar arm is implemented: `planar-sky-check` covers
   an 18° rolled camera at `961x601`, an off-centre landmark projected through
   the logged mirror VP, the composite direct/ghost edges through a CPU main-VP
   oracle, finite plane depth and an asymmetric sky patch. A tilted-plane
   variant remains optional.
4. Re-run `reflect-check-fast`, `planar-owner-gate-check`, `view-effect-check`
   and `cluster-schedule-check`.

All C01-C11 audit items now have fixed behavior and gated witnesses; the
rolled/tilted per-ray registration witness remains a visual follow-up.
C02's pair tuple, bounce depth and history, C05 BRDF roughness and C06/C07
capture scopes are fixed with gated witnesses; C05's GPU roughness-ramp
witness remains.
`gfx_planar_material_check` now uses an empty settings seed so user UI state
cannot change its fixture. `mirror-check`'s settle arm now pins
`GX_T_BLOOMAE=0`: the old 2.536 difference was auto-exposure adaptation between
the two static frames, and the gate passes at 0.000. The `ssr-aux-plane-check`
single-plane arm (mean 0.0448) fails identically on this environment at
pre-C01 commits; it remains recorded as pre-existing.
`gfx-shadow-check` diagonal/Y face probes and the base-bias arms fail with
the same local/opposite values at `2233f6e` (pre-C10) and after the canonical
FOV change; the cardinal X/Z and wall probes pass. It is recorded as a
pre-existing diagonal/Y coverage issue, not a C10 regression.
`gfx-raymarch-depth-check` mode 1 (front axial holes 1.0),
`gfx-raymarch-shared-depth-check` DOF consumer (delta 0.0495, control 1.3389)
and `gfx_raymarch_temporal_check.py` (previous-depth max error 0.9815) fail
with identical numbers at `531369c`, before C04; they are pre-existing mode-1
overlay/consumer and reprojection issues, not camera regressions.

## Scope

No renderer rewrite, default/preset change or asset intake is proposed. This is
a camera/ownership audit, not a claim that every capture path is visually
certified.
