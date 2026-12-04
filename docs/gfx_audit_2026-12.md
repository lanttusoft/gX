# Monthly GFX audit — December 2026 (read-only source pass)

<!-- //ai: GX-I187 report-only December source audit; no code, gate, default or threshold change. -->

**Status: draft, read-only, runtime-unverified.** This is the source-review
portion of the monthly audit, not the full admission run. GPU/display gates,
`make check`, proofs and captures were deliberately not run because the
host-freeze P0 is still being isolated and the sdb SMART test is active.

## Audited identity and method

- Signed HEAD: `79e4a323d3e5df21cff91af6baa67fa507a10ef0`
  (`tooling: add gate telemetry and watchdog`).
- Method: read-only source, shader, gate and November-evidence review by
  `openai/gpt-6.2-sol`. No repository files were edited by the auditor.
- No builds, unit tests, proofs, GPU/display checks, screenshots or SMART
  commands ran. All current-HEAD runtime and pixel outcomes are unverified.
- Historical gate results are identified as historical; they are not a fresh
  result at this HEAD.

## Verdict

No renderer P0 was established in the read-only pass. Five P1 correctness or
admission gaps and three P2 ownership/diagnostic gaps remain. The deferred
runtime evidence is required before any of these findings is treated as a
confirmed regression or a gate failure.

## P1 — Correctness and admission

| # | Finding | Evidence and impact | Smallest fix and negative control |
| --- | --- | --- | --- |
| 1 | Failed MSAA color resolve can present the previous frame. | `src/renderer/gfx/draw.c:196-245` detects color failure but clears only depth; `src/renderer/gfx/gfx_pipeline.c:436-446` receives no status; `src/renderer/gfx/bloom.c:443-478` still admits HDR from its handles. A failed resolve can send retained color through the current display transform. The existing failure arm accepts untouched color (`scripts/msaa_depth_resolve_check.py:129-140`). | Publish color resolve success separately from depth; on color failure invalidate the scene input and take the existing clear route. Warm with color A, switch to B, fail only the next color resolve, and assert neither resolved color nor final output presents A. Keep the depth-only failure arm as the current-color positive control. |
| 2 | Strict RHI rejection can still publish a fresh display. | `src/rhi/gl_draw.c:614-615` can skip submission; the void fullscreen helper (`src/wrappers/drawing.c:208-212`) hides the result; `src/renderer/gfx/bloom.c:426-429` returns success regardless, and `src/renderer/gfx/gfx_pipeline.c:842-851` sets `displayFresh`. FXAA similarly promotes its scratch after an unchecked draw (`:1212-1269`). | Propagate draw acceptance through the fullscreen helper; publish display only on acceptance and retain the valid pre-FXAA source when FXAA rejects. Seed each scratch, reject only that draw, and require a cleared output for rejected tonemap and the original display image for rejected FXAA. |
| 3 | SSR admits allocated Hi-Z storage after a skipped build. | `src/renderer/gfx/draw.c:4159-4162` can return without a write, but `:4332-4338,4456-4457` admits SSR on allocation and binds that chain. The existing RHI fix isolates attached mips during a successful build; it does not prevent marching against a previous view's hierarchy or a newly allocated, unwritten chain. | Reset a per-draw Hi-Z result and publish it only after the required levels are accepted. Skip SSR when no current chain exists. Warm with depth A, change to B, reject one build or middle level, and require the no-SSR baseline; a valid B build must still produce a localized hit. |
| 4 | Shadow producers can publish failed layers to surface and fog consumers. | Sun stamps the requested cascade count after unchecked attachments and draws (`src/renderer/gfx/draw.c:1072-1117`); point stamps after unchecked layered or six-face work (`:563-637,701-719`). Fog rejects a failed copy (`src/renderer/gfx/fog_volume.c:295-325`), but a successful copy can transfer stale source depth. The four-cascade gate checks a count and an aggregate shadow, so cascade 0 can satisfy its image criterion alone (`scripts/shadow_admission_check.py:160-171`). | Publish only accepted cascades and complete six-face point slots; reuse the current lit fallback on rejected inputs. Warm distinct depths per layer/face, reject a far cascade or one point face, and assert both native depth and a localized surface/fog receiver. Leave a neighboring accepted slot shadowed. |
| 5 | The display gate can pass without true LDR. | `scripts/gfx_display_raw_check.py:51-76,144-172` launches `--gfx` and checks image sanity, while the GFX scene requests HDR (`src/renderer/gfx/features.c:111-114,139`). The filmic/Raw comparison also changes the post stack. The advertised "LDR fallback live" result does not establish that route. | Force and assert actual LDR admission, including `unencoded=1`, and compare fixed numeric patches. Compare Raw and filmic with identical post flags and fixed exposure. Forcing HDR in the LDR arm or bypassing the filmic operator must fail. |

**P1-1 fixed (2026-12-04):** the resolve now returns color acceptance,
clears a failed color image to the known black clear, and sets a per-frame
`sceneColorFresh` status. Bloom refuses to publish an invalid scene; scene
copy, SSR/SSGI, fog, diffraction, water/labels/transparency, reflection-source,
oracle/RT/depth debug views, TAA/motion-blur/DOF, palette/interlace and the
showcase debug view skip an invalid scene, so Present takes its existing
cleared route. The output and
HDR clears force full color write/scissor state, validate the actual GL draw
binding and draw buffer, and report submission failure. `msaa-depth-resolve-check` warms A, cuts to B, fails only
B's color resolve, and asserts the resolved color and present dump are cleared
while frame 21 matches a no-failure recovery reference; a clear-failure arm
retains A, proves it is not copied, and still clears Present. The depth-only
arm must match a no-failure camera-cut B reference. The controls are
`GX_T_MSAA_COLOR_FAIL_FRAME`, `GX_T_MSAA_COLOR_CLEAR_FAIL`,
`GX_T_MSAA_DEPTH_FAIL_FRAME`, `GX_T_MSAA_COLOR_DUMP` and
`GX_T_MSAA_PRESENT_DUMP`.

**P1-2 fixed (2026-12-04):** `gX_RHI_DrawArrays` now returns submission
acceptance, `gX_Drawing_DrawScreenQuad` returns 0 when the RHI rejects or the
quad resources fail, and the tonemap/FXAA paths consume that result. A rejected
tonemap does not set `displayFresh` and Present takes its clear route; a
rejected FXAA draw keeps the pre-FXAA display source instead of promoting its
scratch. `gfx-draw-acceptance-check` forces both rejects under llvmpipe and
compares the final present dump.

**P1-3 fixed (2026-12-04):** the Hi-Z chain publishes `hizFresh/hizFrame`
only after all required levels are accepted; skipped or failed builds cannot
admit the march. The march sets `drewThisFrame` only after an accepted draw,
and the composite checks that flag. `ssr-hiz-route-check` adds warm-A/cut-B
skip, fail-level and march-reject arms; all three skip the composite at frame
20 and recover at 21.

**P1-4 fixed (2026-12-04):** sun/CSM publishes only the accepted cascade
prefix, or no map when cascade 0 fails; point slots publish only after all six
faces or the layered pass are accepted, and a failed rewrite clears the slot
stamp. Each layer checks target completeness and draw-validation rejection.
`shadow-admission-check` adds far-cascade, first-cascade and single-face arms,
asserting surface `cascades/surface`, fog `csm/source/valid_far`, the point slot
mask, and a valid neighboring slot.

**P1-5 fixed (2026-12-04):** `display-raw` adds a true no-HDR arm with every
HDR requester forced off; it requires the `LDR_UNENCODED` route trace and
`unencoded=1 exposure=0 transfer=0`, and rejects any display-transform or
display-pass trace there. Filmic and Raw are now compared with identical
optional-post flags at fixed exposure. The tonemap-reject arm requires HDR and
LDR both loaded and the HDR producer chosen before the draw is cleared.

**P1-6 fixed (2026-12-04):** a rejected TAA resolve no longer copies
beauty/history, advances parity/index or moves `lastResolveFrame`; the pass is
rejected through `TemporalHistory_RejectPass`, leaving history invalid with a
clear pending. A same-frame second-view reject invalidates the first view's
history. The fog LUT publishes its tuple only after an accepted draw and GL-clean
submission; a reject clears the tuple. `taa-resolve-acceptance-check` and the
extended `sky-fog-freshness` gate cover single reject, two-view reject and
recovery.

**P1-7 fixed (2026-12-04):** irradiance and prefilter now publish through one
shared pair commit. Each face/mip checks target completeness, clear and draw
acceptance; a missing second candidate or rejected late mip releases each
candidate once and keeps both old names active.
`ibl-pair-acceptance-check` covers swap, skipped prefilter and failed mip.
`pbr-check` pins manual exposure so the IBL comparison measures the pair rather
than auto-exposure history.

**P1-8 fixed (2026-12-04):** the CPU cluster radius now follows the proved
attenuation policy: zero, finite linear/quadratic, unbounded for
constant-above-epsilon, negative decay and non-finite coefficients. The shared
classification feeds both the CPU grid and compute projection.
`cluster-radius-check` exercises all branches and requires the all-tiles route
for unbounded lights.

## P2 — Ownership and diagnostic gaps

| # | Finding | Evidence and impact | Smallest fix and negative control |
| --- | --- | --- | --- |
| 1 | Create/resolve can lose the caller's read FBO after cache invalidation. | `src/rhi/rhi_fbo.c:295-316` resolves unknown draw state from GL but returns zero for unknown read state. Layer-depth creation and MSAA resolve save that zero and restore it (`src/rhi/rhi_fbo.c:114-139`; `src/renderer/gfx/draw.c:184-187,227-228`). Existing fake-GL split tests use tracked bindings (`scripts/fixtures/rhi_fake_gl/harness.c:463-465`). | Add the symmetric resolved-read query. In fake GL, bind two nonzero native FBOs, invalidate the cache, then require both bindings to survive creation success and rollback. |
| 2 | SSGI can reuse skipped output; contact shadows still admit allocation alone. | SSGI's early return leaves the final alias, and accumulation can read blur when blur skips (`src/renderer/gfx/draw.c:724-728,804-877`; `src/renderer/gfx/bloom.c:477-482`). The opt-in contact reader checks `loaded` before the late writer runs, and resize omits its map (`src/renderer/gfx/shader.c:966-977`; `src/renderer/gfx/gfx_pipeline.c:1949-1950`; `src/renderer/gfx/update.c:676-754`). | Publish SSGI only from a current gather and blur; track the contact map's intended prior-draw view and extent and invalidate it on resize. Warm with distinct GI/contact sentinels, then independently skip gather, blur and contact production across an odd resize. Require current output or a neutral contribution. |
| 3 | Reflection source ID 8 is inferred, not proof of terminal fallback. | The march computes `fallbackCommitted` after owner, capture and coverage tests (`resources/shader/gfx_ssr.frag:1631-1675`), but the source visualizer emits ID 8 from confidence, fallback enablement and a nonzero owner ID (`resources/shader/gfx_reflection_source.frag:19-33`). The source-map gate counts labels (`scripts/reflection_source_map_check.py:167-181`), so positive ordinary SSR confidence on an owned pixel can be mislabeled. The separate terminal-fallback image controls are not invalidated. | Have the march publish its committed route and visualize that signal. Keep ordinary SSR confidence positive while forcing terminal coverage rejection; ID 8 must disappear in that ROI. |

**P2-1 fixed (2026-12-04):** `gX_RHI_GetReadFBOResolved` now queries
`GL_READ_FRAMEBUFFER_BINDING` when the cache holds the invalidation sentinel.
MSAA resolve and layer-depth creation use it, and the fake-GL
`test_resolved_split_binding` seeds asymmetric draw/read bindings, invalidates
the cache, and requires both bindings to survive layer-depth creation.

## Confirmed in source

- With valid resources the raster HDR path composes before one shared display
  transform, also used by the ray preview. Raw is an effective mask, and
  Present has no untreated-HDR fallback. Scene-copy admission rejects an
  unseeded HDR SSR route.
- Regular planar captures validate per-plane extent, frame and generation
  without substituting plane 0. Default Hi-Z reduction isolates the sampled
  mip chain. Velocity readers require a current write; formatted RT teardown
  evicts RHI tracking and preserves unrelated split bindings.
- November records the sphere/OBJ bounds, generated-model ownership and
  tangent repairs, plus positive feature-matrix floors. The full reflection
  suite is registered in `gates.toml`. Those are historical results, not a
  fresh current-HEAD admission.

## Residual coverage

- Numeric Raw/transfer and caller-RT alpha across resize.
- Actual attachment aliasing across different FBO names.
- Per-face and far-cascade depth under partial failure.
- Same-frame multi-view freshness.
- Long-run GL object balance through resize, reload and unload.
- Cross-driver behavior and host-freeze causality.

## Required follow-up

Re-run the full monthly admission and GPU/display evidence only after the
host-freeze isolation matrix and disk triage complete. Treat every P1 above as
a review candidate until a deterministic failing-before/passing-after control
exists. No source, gate, threshold or default change is made by this report.
