# Monthly GFX audit — December 2026 follow-up

<!-- [ai: GX-I187 follow-up; read-only GPT-6.2 Sol audit at 076f1ac, retained runtime evidence at 949c1a3.] -->

Status: **read-only follow-up, retained-runtime evidence only.** The source
review is at `076f1ac`; the latest completed release receipt is at `949c1a3`.
No builds, gates, screenshots or proofs ran for this audit. The two new
fixture false-pass paths found by the companion fixture audit were fixed at
`108a9a3`; they are recorded at the end and are not part of the 9/12 open
count below.

## Evidence boundary

- `build/receipts/check-all.json` verifies: **212/212 PASS**, 2453.3 s wall,
  4863.1 s gate time, zero failed/skipped/blocked/cached, no dispatcher retry.
- The ordered gate list matches the current `release` plan; the manifest and
  binary SHA-256 digests match the local files.
- The receipt records `tracked_dirty: true`. It does not identify the dirty
  inputs. `resources/tools/gx_logo_brushed_plate.json` is a direct input to
  `material-maps`, so the receipt cannot establish whether those same edits
  were present during the run.
- `git diff 949c1a3..076f1ac` is certificate code, tests/configuration and docs
  only. Renderer, shaders, assets, Make targets, gate scripts and plans are
  identical between the committed revisions.
- The receipt cannot satisfy clean `076f1ac` provenance. It supports the
  exercised fixture paths, not a clean-tree release claim.
- **Clean follow-up (2026-12-10):** the `965445a` run is **212/212** in
  **2449.5 s** wall with `tracked_dirty=false`. Silver is **CERTIFIED** with
  bound evidence; gold is missing only `dogfood-walk`; platinum is missing
  `dogfood-walk`, `hardware-coverage`, `operations-signoff` and
  `rc-ledger-complete`.

## Verdict

No new P0 or P1 regression was found in the lens-flare, water or certificate
changes. The eight December P1 fixes remain in place. The open queue is
**0 P0 / 9 P1 / 12 P2**.

The P1s are boundary/coverage defects, not a green-gate regression. Several
are runtime-unverified at the current source because the retained receipt is
dirty and only covers the exercised matrix arms.

## December P1/P2 dispositions

| Item | Disposition | Retained evidence |
|---|---|---|
| P1-1 MSAA color resolve | Fixed | `msaa-depth-resolve` compares resolved and presented pixels; failed color clears, depth-only failure presents B. |
| P1-2 display publication | Fixed | `gfx-draw-acceptance` reads final output for rejected tonemap, FXAA fallback, rejected compose and Present failure. |
| P1-3 Hi-Z/SSR | Fixed | `ssr-hiz-route` reads positive even/odd mip data; skip, failed-level and rejected-march arms check traces. A stale-pixel comparison against an SSR-off B frame is still unwitnessed. |
| P1-4 shadow publication | Fixed for the reported prefix/slot defect | `shadow-admission` verifies fallback, prefix and fog admission. Per-layer/face receiver coverage remains open (P1-7). |
| P1-5 true LDR | Fixed | `display-raw` requires LDR, the unencoded producer and no display transform; Raw/filmic share post flags and exposure. |
| P1-6 TAA resolve / fog LUT | Fixed for rejected production | `taa-resolve-acceptance` and `sky-fog-freshness` check rejection/refusal and recovery. |
| P1-7 IBL pair commit | Fixed | `ibl-pair-acceptance` checks IDs/release counts; `pbr` provides a separate positive image. Rejected-refresh sampled-radiance comparison is still absent. |
| P1-8 cluster radius | Fixed | CPU and compute share the radius classification; `cluster-radius` covers zero, finite and all-tiles branches. |
| P2-1 read-FBO cache restore | Fixed | `rhi-fake-gl` exercises asymmetric bindings after invalidation. |
| P2-2 SSGI/contact freshness | Fixed for the original single-view stale-output/allocation cases | Narrower same-frame/view/history gaps remain (P2-1/P2-2 below). |
| P2-3 reflection source ID 8 | Fixed | Debug mode 35 exposes the committed fallback bit; the source map checks a nonzero readback and zero inferred labels. |

## P1 — open correctness and admission findings

| # | Finding | Evidence and impact | Smallest fix and negative control |
|---|---|---|---|
| 1 | PP preset loading is fixed; a canvas refresh still drops its executable chain. | `src/renderer/postprocess/schema.c:370-404` stages programs, but canvas refresh reloads PP and unloads every shader while recreating only textures (`src/renderer/renderer.c:609-628`; `src/renderer/postprocess.c:252-313`). The retained inversion witness does not resize after load. | Resize PP targets independently of programs. Load inversion, resize to an odd extent, compare with a cold inverted reference; destroying programs during resize must fail. |
| 2 | Palette/interlace overwrite caller alpha and can consume an unchecked copy. | The passes check scene freshness and FBO names but ignore the scratch blit result; both shaders output alpha 1 (`src/renderer/gfx/gfx_pipeline.c:230-240,1772-1835,1838-1903`; `resources/shader/gfx_palette.frag:93`; `resources/shader/gfx_interlace.frag:24`). | Require admitted beauty and a checked, non-aliasing copy; preserve original alpha. Use a ramp-alpha caller RT and reject each copy after warming scratch. |
| 3 | GTAO still commits unchecked output. | Gather, blur and accumulation ignore fullscreen acceptance; accumulation is committed anyway. Forward admission checks epoch/handle and may fall back to allocated blur (`src/renderer/gfx/draw.c:1159-1189,1236-1246`; `src/renderer/gfx/shader.c:1311-1323`). `gtao-resize` exercises reallocation, not rejected production. | Track accepted products through all three stages; use neutral AO when none is valid. Reject gather, blur and accumulation independently and compare history/forward receiver against neutral/current controls. |
| 4 | Main/planar HDR fog and optical scratch publication remain unchecked. | Fog composites and stamps after an unchecked generate draw; diffraction and god rays composite scratch without testing generation acceptance (`src/renderer/gfx/fog_volume.c:614-647,943-970`; `src/renderer/gfx/diffraction.c:150-172`; `src/renderer/gfx/godray.c:156-181`). | Composite and stamp only after accepted generation. Seed scratch with nonzero color, reject each generation stage at B, require effect-off B pixels. |
| 5 | Bloom and AO/GI shader admission is not per program. | Both blur programs receive locations queried from V; AO/GI locations refresh only once all six programs load, although routes can run with a subset (`src/renderer/gfx/update.c:1152-1172,2481-2498`; `src/renderer/gfx/bloom.c:288-301,631-642`). | Cache and validate required locations per program. Relink only H with different locations; hold one unrelated GI program unavailable while exercising AO. |
| 6 | Installed PP and compositor PP disagree on input and feedback ownership. | The panel controls embedded `renderer.pp`; embedded feedback copies the global canvas, while compositor PP receives a destination and still reads the global canvas/feedback. `pp-routing` seeds those globals in a synthetic probe (`src/tools/gfx/pp_panel.cpp:75-99`; `src/renderer/renderer.c:775-786`; `src/renderer/compositor.c:208-212`; `src/renderer/postprocess.c:618-631,669-672`). | Pass the owning input/feedback target at each call site; capture feedback from that owner's accepted output. Test two layer colors/histories and verify no cross-layer bleed. |
| 7 | Shadow depth-layer and receiver coverage remains open — coverage-only. | The far-cascade arm checks prefix/fog traces plus aggregate shadow; the point-pair failure checks slot/tile counts. Layered parity can pass with an unobserved face missing in both paths (`scripts/shadow_admission_check.py:210-212,235-272`; `scripts/gfx_layered_shadows_check.py:125-145`). | Put distinct casters/receivers in the far cascade and all six directions; read native depth and localized surface/fog output. Drop one far layer or face and require the witness to fail. |
| 8 | Motion blur does not prove direction or source — coverage-only. | The matrix uses a spinning camera and unsigned change; the odd-extent gate checks change, coverage and alpha. Neither distinguishes axis/sign or object velocity from depth reprojection (`scripts/gfx_feature_matrix.py:132-139,249-254`; `scripts/gfx_post_coverage_check.py:34-57`; `src/renderer/gfx/motionblur.c:89-111`). | Use an asymmetric translating marker, including stationary-camera/object-only motion. Require directional pixel support; swap X/Y, reverse sign, force the wrong source. |
| 9 | Catch-all path matches still suppress wider changed selection — planner only. | `scripts/gate_manifest.py:206-225` treats any match as mapped. `src/rhi/rhi_fbo.c` selects six gates; `src/tools/imgui/imgui.cpp` selects two; `resources/model/primitive/cube.glb` selected 14 and omitted the water gate before `108a9a3` added it (`gates.toml:559-566`). Strict release selection is unaffected. | Add consumer dependencies and make broad tooling-only matches insufficient to suppress a render/GUI fallback. Use those paths as planner negatives. |

## P2 — open hardening and witness gaps

| # | Finding | Evidence and impact | Smallest fix and negative control |
|---|---|---|---|
| 1 | SSGI same-frame publication and reinjection remain open. | The final stamp clears after early exits; a color-valid/depth-invalid second draw can skip SSGI yet pass Bloom's frame-only test. Multibounce binds history by allocation/parity, not valid continuity (`src/renderer/gfx/gfx_pipeline.c:266-270,2517-2525`; `src/renderer/gfx/draw.c:876-884,936-948,1005-1080`; `scripts/ssgi_acceptance_check.py:90-107`). | Invalidate output at draw entry and gate reinjection on valid history. Warm A, skip B in the same frame, reject blur/accumulation, run without accumulation targets, read final HDR and recovery. |
| 2 | Contact is frame-owned, not view-owned. | The original loaded-only/resize bugs are fixed; the consumer checks the previous-frame stamp but no view identity (`src/renderer/gfx/contact.c:59-65,208-213`; `src/renderer/gfx/update.c:753-764`; `scripts/contact_freshness_check.py:67-141`). | Associate the stamp with the main-view identity and extent. Cut/switch view after warm A, resize oddly; rejected receiver must match the lit baseline. |
| 3 | Lens-flare negative was not tied to an accepted shot-frame depth sample. | **Fixed at `108a9a3`:** the probe now logs per frame with the shader's nearest texel; `optical-hdr` parses the last probe, requires `ok=1`, and requires a localized sun-to-center band (band fraction `0.661`, outside mean `0.349`). | The positive requires a sun-to-center band; the occluded arm requires `ok=1` and `d < 0.999`. A corner-patch synthetic fails the band test. |
| 4 | Water demonstrated a reflected band but did not prove the sampled route. | **Fixed at `108a9a3`:** the gate requires the live `WATER_SKY` cube route on both arms, one fixture model and a zero remaining unload, reflection attenuation below the body, an absent-arm darkness control, and a body-paste negative. The selector parses the exact mode. | `WATER-CHECK` passes with route `cube/cube`, models `1`, unloaded `0`, reflection `57.55`/`90.2%`, open water `0.000/0.011`, sky `0.000`. |
| 5 | TAA discontinuity and copy acceptance are only partly covered. | Feature-signature changes reset history; resolve rejection is fixed. Beauty/history copies still precede unconditional commit without checked copy acceptance (`src/renderer/gfx/taa.c:215-229,651-695`). | Check history write before commit. Poison history, reject just its copy, compare next frame to a reset-history reference after a view/look change. |
| 6 | Motion blur's depth fallback uses an unjittered inverse VP. | The fallback uses resolved depth with a projection built without current TAA jitter (`src/renderer/gfx/motionblur.c:76-91,96-111`). Retained motion gates do not isolate this combination. | Reconstruct with the projection that wrote depth while excluding jitter from apparent motion. Force no velocity with stationary geometry and alternating jitter; require near-zero motion. |
| 7 | AE-only admission/cadence is still open. | Metering is bloom-independent and checks draw/readback; AE is not an HDR requester, and the four-write cadence is not isolated (`src/renderer/gfx/features.c:117-139`; `src/renderer/gfx/bloom.c:83-135`). | Define the AE-only route and test a dark-to-bright step with bloom off, including a rejected meter draw on the read cadence. |
| 8 | Dither handoff remains conditional on FXAA actually running. | Tonemap yields based on loaded FXAA resources; Present has additional extent/alias checks and can reject. The dither positive forces FXAA on (`src/renderer/gfx/bloom.c:440-448`; `src/renderer/gfx/gfx_pipeline.c:1465-1473,1521-1528`; `scripts/dither_check.py:31-38`). | Align admission/fallback ownership. Use a low-gradient ramp with FXAA accepted, aliased and rejected; detect absent and double dither. |
| 9 | Optical/fog/display quality witnesses remain narrow — coverage-only. | Optical placement uses target IDs/ordering from one arm; effect visibility is measured in separate RGB captures. Flare uses additive alpha with alpha-1 output. True LDR/Raw checks establish routes/deltas, not patch values (`scripts/optical_hdr_check.py`; `src/renderer/gfx/lensflare.c:169-192`; `resources/shader/gfx_lensflare.frag:68-73`). | Read known linear/display patches and alpha in the same placement arm. Inject a wrong depth tap, inherited blend equation or double transfer; require the patch to fail. |
| 10 | Scene smoke still accepts wrong nonblack content — coverage-only. | The gate checks luma mean and peak, so a flat bright image or another scene can satisfy it (`scripts/gfx_scene_smoke.py:68-75`). | Require scene identity from the producer and one discriminating ROI per scene. Test a flat image and a swapped-scene image through the verdict. |
| 11 | Texture sidecar identity remains incomplete — coverage-only. | `texture-assets` checks filename occurrences, format/fallback and image-error upper bounds; exact identity passes those upper bounds even if both arms sample the same source (`scripts/texture_assets_check.py:278-323`). | Bind a sidecar-specific marker to a sampled material/ROI. Log the DDS load but deliberately bind the PNG; the witness must fail. |
| 12 | Retry and shared-control provenance remains incomplete. | Shared OFF requests include fixture/camera inputs and the pool validates export. The matrix can still retry a semantic ON failure against the original OFF, and dispatcher retry applies to any parallel FAIL within budget. The receipt records dispatcher retries, not every child attempt (`scripts/gfx_feature_matrix.py:523-545,627-646`; `scripts/audit_summary.py:383-407`). | Retry typed capture failures only; keep attempt/export identity and record which OFF/ON pair decided the result. A validly exported semantic failure followed by a good retry must remain a failure. |

## Confirmed healthy

- The retained release plan matches 226 registrations minus three superseded
  quick rows and eleven tooling/compute-only rows. It includes the eight
  December fix families, reflection suite, postprocess gates, `matrix`,
  `optical-hdr` and `water`.
- Feature-matrix blank-arm verdict and zero-exit child SKIP handling are fixed.
  DOF resolution/true-motion controls, MB/DOF rejection and odd-extent
  coverage, GUI forced-template identity and F1 open/close are exercised by
  retained passing rows.
- Standard GFX and raymarch reload rejection compare pixels with a no-reload
  baseline; accepted equivalent swaps require the new program in the draw
  trace. PP preset rejection retains the chain and the final image has the
  expected inversion; the generic rejected-pass arm reads its fallback image.
- Changed-path collection is fixed for merge-base, staged/worktree separation,
  rename endpoints and fatal Git errors. Strict named plans and receipt
  membership are intact.

## Next audit

Anchor the next report to a completed clean receipt and retain a compact
evidence bundle for three mutation pairs:

1. Far-cascade/point-face depth plus localized receivers.
2. Rejected GTAO/HDR-fog/SSGI stages plus final consumed pixels.
3. Cube-only water source rejection plus a shot-frame lens-flare depth check.

A second driver on those small fixtures adds more coverage than another
aggregate PASS. Keep long-run GL object balance, cross-FBO attachment aliasing
and host-freeze causality outside the claims of the retained run.
