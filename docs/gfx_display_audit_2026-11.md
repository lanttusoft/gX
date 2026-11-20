# GFX display audit — 2026-11-18

<!-- //ai: read-only post-slice audit; no GPU gates were run by the auditor. -->

**Scope:** `2b2601a` — bloom, tonemapping, HDR/LDR boundary, Raw display,
display routing, post/TAA interaction, and the gates that pin them.

**Method:** read-only source audit by `openai/gpt-6.2-sol#xhigh`; committed
blobs and the parent diff were read, plus the static display tests in memory.
The auditor did not edit files and did not run GPU/display gates or
`make check`. The LED-cluster slice was uncommitted at audit time and was
excluded from this audit.

**Verdict:** no P0. Six P1 findings and several P2 gaps. The normal raster
path with valid resources runs one display transform for HDR (even with bloom
off) and none for a true LDR scene. The bloom shader is HDR-compose-only.

## P1 findings

| # | Finding | Impact | Smallest fix |
| --- | --- | --- | --- |
| 1 | `displayFresh` records a submitted draw, not a validated image. The legacy RT loader can return handles on an incomplete FBO, the GFX loader sets `loaded=true`, and shader compile failure can fall back to the default program. | Present can show an untransformed, stale or blank image while the trace claims a fresh display. | Reject incomplete RTs and placeholder programs before drawing; validate distinct color attachments; mark display fresh only after a successful draw; consume only an explicit successful display or genuine LDR route. |
| 2 | Display-target lifetime is still tied to optional effects. `bloom.scene` loads at init/resize but updates only under `HasEffects`; the display quad always uses global render dimensions. | Bloom-off HDR scenes can switch to LDR on resize; a smaller caller RT is cropped and a larger one is partly written. | Allocate/update the display intermediate whenever a valid HDR scene is rendered; use actual source/destination extents for fallback; make HDR ownership consistent across resize. |
| 3 | The editor ray preview still runs the old fused composite shader, zeros bloom/SSGI, and uploads display uniforms that no longer exist. | Ray/split preview no longer tonemaps; highlights clip and raster/ray halves do not display-match. | Use one shared tonemap draw helper for raster and ray preview. |
| 4 | “Raw look” clears twelve authored flags without restoring them. Raw also misses planar fog/fog-LUT producers, discards SSGI, and leaves SSR-prebomb routing tied to authored bloom. | Leaving Raw does not restore the previous look; fog can remain in reflections; SSGI cannot be soloed; bloom toggles can move SSR across the display boundary. | Make Raw look a reversible effective mask; apply it to fog producers/consumers; add explicit SSGI and SSR-prebomb predicates. |
| 5 | Auto-exposure remains bloom-owned while exposure is display-owned. Raw freezes the last adapted value rather than a separate manual value. | A fresh bloom-off session and a bloom-on→off session can use different exposure for the same scene/settings. | Separate manual and adapted exposure; meter valid HDR input whenever auto-exposure is effective; choose a reproducible manual value for Raw. |
| 6 | TAA on a caller RT writes the global canvas as well as the caller target (inherited from the parent). | Compositor-layer draws can overwrite unrelated canvas content. | Remove the duplicate canvas copy; keep the resolve on the actual presented target. |

## P2 findings

- `hdrComposite` is correctly sized and HDR on the successful path, but its
  filter policy, named pass-audit registration and GFX unload are missing.
  It is allocated even when no HDR compose is needed; `colorOnly` drops depth
  only under RT diet.
- Dither has two owners with FXAA. The tonemap writes dither into the float
  intermediate; FXAA can add it again before RGBA8, while flat pixels early
  return. Palette suppression is driven by the env request, not actual
  palette eligibility, and the split changed the last Bayer row relative to
  FXAA.
- `GX_T_TONEMAP=0` selects Raw with gamma off. That is useful for numeric
  oracles, but it also removes bloom from the `bloom_audit` “tonemap off”
  variant, so that delta cannot isolate tonemapping. `GX_ORACLE_TAA=1` now
  requests a resolve that Raw suppresses.
- Raw TAA bypass works in ordinary frame sequencing; display-history
  invalidation is partial. The Raw signature bit is checked only inside the
  resolve, gamma/ACES/AgX reset history, grading/dither do not, and the
  jitter reset happens after geometry has used it. Velocity can keep running
  on authored TAA/MB flags during Raw.
- The display gate proves less than it says: every capture uses `--gfx`,
  which requires HDR, so the LDR fallback is not exercised. The filmic/Raw
  comparison changes the whole post stack; equality of two fresh Raw launches
  cannot prove a toggle, per-effect bypass, alpha, MSAA or caller-RT
  ownership. The static suites passed four in-memory mutations: skipping the
  display when bloom is off, adding noise in Raw, sampling `hdrComposite`
  while writing it, and submitting two display draws.
- Healthy LDR fallback and self-blit are handled, but there is no transfer
  applied on the LDR route; RGBA8 storage alone is not an sRGB encode. The
  self-blit guard compares FBO IDs, not shared color attachments.

## Confirmed good

- Normal raster HDR path: one display transform, bloom-off included.
- Bloom compose is HDR-only with a bloom NaN guard.
- Separate single-sample `hdrComposite`; MSAA resolves before sampling.
- Raw bypasses optional post, TAA jitter/history, FXAA, palette and interlace.
- `GX_T_TONEMAP=0` reaches numeric oracles through Raw with gamma off.
- Resize, RT-diet recreation, unload and generic VRAM accounting cover
  `hdrComposite`; filter/pass-audit/unload gaps are listed above.
- Healthy LDR fallback returns before the shader and skips a same-FBO blit.

## Recommended order

1. Checked display freshness, RT/program admission and target lifetime
   (P1-1/P1-2), plus `hdrComposite` lifecycle/filter/pass audit.
2. Raw effective mask, fog/SSGI/SSR-prebomb predicates, exposure ownership
   (P1-4/P1-5).
3. Shared ray-preview tonemap (P1-3).
4. TAA caller-RT ownership (P1-6 inherited), then a single dither owner and
   the Raw jitter ordering (P2).
5. Upgrade the gates: CPU routing with invalid FBO/program, stale producer,
   aliased attachment, resize/diet and caller-RT cases; a fixed-exposure
   asymmetric HDR patch for Raw/filmic, bloom-off, zero-intensity bloom,
   localized glow and a separately forced true-LDR route.

## Slice 1 implementation (2026-11-19)

P1-1/P1-2 and the `hdrComposite` P2 lifecycle gaps are closed:

- `gX_RendererGFX_RenderTexture_Load` admits a target only after binding it and
  checking `gX_RHI_FBO_IsComplete`; incomplete targets are unloaded and
  `loaded` stays false. Bloom/display shader checks reject the engine default
  program after a compile fallback.
- `bloom.scene` is updated outside `HasEffects`, so the display intermediate
  survives bloom-off and resize. The display quad, FXAA input and Present blit
  use the real source/destination extents; a smaller caller RT is no longer
  cropped and self-blits are skipped by FBO identity.
- Present consumes only a validated fresh display result or the genuine LDR
  route, and clears the output with an error trace when neither exists. The
  old `hdrScene`/`bloom.scene`/LDR inference fallbacks are gone.
- `bloom.hdrComposite` is filter-synced, registered in the named pass audit and
  unloaded with the bloom programs.
- `scripts/test_display_routing_contract.py` pins the failure routes statically.
  Full `make check` passed on the slice.

Remaining from this audit: the raw effective mask/SSGI/fog/SSR-prebomb
predicates and exposure ownership (P1-4/P1-5), the shared ray-preview tonemap
(P1-3), TAA caller-RT ownership (P1-6), and the gate upgrades.

## Slice 2 implementation (2026-11-19)

P1-4/P1-5 are closed without mutating authored flags:

- `gX_RendererGFX_Feature_FogEnabled`, `..._VolumeFogEnabled` and
  `..._SsrHdrEnabled` are the single draw-time effective mask. The
  forward/water fog uniform, fog-LUT producer (`FogVolume_LutPass`),
  planar-reflection fog, IBL/SSR fog-LUT consumers and both HDR/legacy SSR
  routes ask these predicates. Raw removes fog consistently and bloom flags
  cannot move SSR across the display boundary.
- SSGI is no longer `!raw` in the HDR compose. The SSGI pass already runs as
  an in-processing effect, so Raw can solo it with SSR/SSAO.
- The editor Raw look button is a reversible toggle; it no longer clears the
  twelve authored `ENABLE_*` flags. Leaving Raw restores the authored look.
- `bloom.exposure` is the manual display exposure and `adaptedExposure` is the
  meter. `gX_RendererGFX_Bloom_EffectiveExposure` selects one for the display
  transform and the ray preview. Auto exposure meters a valid HDR scene even
  when bloom is off, and Raw always uses the manual value.
- `scripts/test_display_effective_mask.py` pins the predicates, reversible
  button and exposure ownership. Focused `gfx-display-raw-check` and
  `gfx-check-fast` passed.

Remaining: shared ray-preview tonemap (P1-3), TAA caller-RT ownership (P1-6),
the P2 dither/jitter cleanup and the gate upgrades.

## Slice 3 implementation (2026-11-19)

P1-3/P1-6 are closed:

- `gX_RendererGFX_Display_Draw` is the single display-transform draw in
  `bloom.c`. `Bloom_Draw` supplies the raster HDR source and display target;
  the GL4.3 ray preview supplies its accumulated preview texture and preview
  display target. Exposure, the Raw/filmic choice, vignette/saturation/
  contrast, ACES/AgX, gamma, dither and the source/destination validation all
  live in one place. The old fused `gfx_bloom_composite.frag` preview path and
  its dead display-uniform fields are gone.
- The TAA resolve now copies only to `taaSrc` (the caller RT when supplied,
  the canvas otherwise) and to history. The duplicate `renderer.canvas` copy
  is removed, so a compositor-layer draw cannot overwrite unrelated canvas
  content.
- `scripts/test_display_shared_tonemap.py` pins the shared helper, the
  ray-preview caller, the removed preview uniforms and the TAA single-target
  write. The existing display routing/effective-mask contracts remain green.

### Invariant-audit follow-up (2026-11-19)

The read-only math/Lean audit in
[`gfx_display_invariant_audit_2026-11.md`](gfx_display_invariant_audit_2026-11.md)
found one slice-3 P1 and several P2/gaps. Closed here:

- The ray preview now **fails closed**: if the shared display transform is
  rejected, it returns before copying the untreated linear preview, leaving
  the raster image intact.
- The RT admission probe restores the real read and draw bindings separately.
- Display exposure is sanitized to a finite nonnegative value (fallback 1.0,
  upper bound 64) before the shader, so the Reinhard denominator cannot hit
  the `-1` singularity.
- The TAA beauty copy uses the presented target extents; a smaller caller RT
  is not cropped and a larger one is not partially filled.

Still open and not claimed as complete: `displayFresh` certifies a successful
submission, not a readback-verified image; caller-scratch/alias routing and the
TAA alpha policy remain P2; the pinned Lean `EffectSources` still models the
old untreated-HDR fallback and has no theorem for Raw/exposure/presented-target
ownership. The audit's proposed theorem set and gate controls are the repair
plan.

### P2 output-ownership slice (2026-11-19)

- A missing composite scratch now fails closed: SceneCopy chooses the explicit
  caller RT or canvas as `compositeTarget` and skips the copy/SSR chain. The
  HDR SSR predicate requires a loaded `ssrScene` and is independent of bloom.
- Present and FXAA compare the attached color texture, not FBO names, and FXAA
  requires a loaded LDR scratch.
- The TAA beauty copy uses the presented extent and preserves destination
  alpha with a color-mask write; display grading and manual/fallback exposure
  are part of the history signature.
- Dither has one final owner: the palette pass when actually eligible, else
  FXAA when it runs, else the display transform; Raw never dithers.
- Auto exposure now requires a finite meter readback (`meterValid`); a missing
  or invalid meter uses the manual value instead of a frozen adapted value.
  The display helper also requires the `sceneTex` interface.
- A successful RT load now consumes `loadAsap`; the velocity-target resize
  path explicitly re-raises it. `editor-host-check` caught the initial
  omission, so `test_display_output_ownership.py` pins that pairing.

`scripts/test_display_output_ownership.py` pins these contracts. Lean
correspondence is repaired in the local `v0.19.1-proofs-local` pin: the stale
`EffectSources` final-blit model is replaced, `RenderTextureLifecycle` is
failure-aware, and `GxProofsGfx.Postprocess.DisplayTransform` covers the
Raw/exposure math; `make proofs` and `make proofs-full` pass. Still open:
readback-verified freshness, actual attachment identity beyond texture IDs,
the fixed-numeric/caller-RT/alpha GPU gate and the proposed gate upgrades.
