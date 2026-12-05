# C ↔ Lean 4 correspondence audit — December 2026

<!-- //ai: GX-I188 report-only two-pass C/Lean correspondence audit; no code, gate, threshold or default change. -->

**Status: draft, read-only, runtime-unverified.** This audit reviews what the
Lean corpus and its source guards establish about the C engine. It is not a
translation proof, a gate result or a repair authorization. No build, Lean
check, GPU/display gate or capture was run; the host-freeze P0 is still being
isolated and the sdb SMART test is active.

## Audited identity and method

- Engine snapshot: `50e3758` (signed).
- Proof pin: `../proofs` at `87ebd3c04077428fef875e5adc0a28594784a1d5`,
  matching `proofs.lock.json` (60 core / 126 total modules).
- Current HEAD `1c8ac80` only adds the GX-I182 report-only string audit; it
  does not change C, shaders or the proof checkout.
- Two focused read-only passes with `openai/gpt-6.2-sol`: core/renderer
  (`GxProofs` + `GxProofsGfx`) and GxMath (`GxMath` + matrix bridges).
- Inputs were file reads, `git show`, `git diff`, source guards and existing
  gate evidence. No files were changed.

**Verdict:** no P0 was established in either pass. The corpus is a set of
mathematically checked models, bounded native witnesses and source-text
guards, not a verified refinement of C. Twelve P1 evidence/correspondence
candidates remain, concentrated at producer acceptance and math oracle
precision.

## What the labels establish

The kernel audit establishes root coverage and standard axioms for the
selected modules. It does not establish that the Lean model is the C
implementation. `checked`, `grounded`, `guarded` and `complete` are static
evidence labels; they do not prove that a named guard runs, covers the claimed
declarations, or can fail on a semantically wrong C change. The corpus itself
states this boundary in `docs/lean_proofs.md` and `docs/math_pass.md`.

Correspondence strength used below:

- **Text guard:** source comparison; can usually survive identifier binding,
  macro, caller or same-typed parameter changes.
- **Polynomial/expression extraction:** checks selected C expressions, not the
  complete function or its call context.
- **Sampled oracle:** fixed/seeded or native fixture; bounded inputs only.
- **Model only:** an exact-real or abstract result with no direct C witness.
- **Absent:** no current C counterpart or no current Lean model.

| Surface | Lean evidence | C guard / witness | Strength |
|---|---|---|---|
| Kernel flags, resize ladder, pools | `MainDataSwitch`, `MainDataRefresh`, `MainDataReset`, `BufferPool` | token checks; native GUI resize cases | Model + partial text; no allocator ownership proof |
| RHI FBO, state, programs, buffers | `RhiFbo`, `RhiState`, `GLState`, `RhiStateScope`, `RhiProgramRegistry`, `RhiBuf` | fake-GL and GL 3.3 fixtures; source tokens | Strong finite cases; no full C refinement |
| Lifecycle and temporal history | `RenderTextureLifecycle`, `TemporalHistory`, `TemporalSnapshots` | native lifecycle matrices; source tokens | Good bookkeeping alignment; production success is a premise |
| Display and postprocess | `EffectSources`, `DisplayTransform`, `PostprocessContracts` | header truth table; scalar/native helpers | Partial; freshness provenance is supplied |
| Shadow, reflection, SSR | `GfxLightShadowSlots`, `PointShadowFaces`, `CascadeSplits`, `SsrCoverage`, `PlanarReflection` | finite geometry/slot/route fixtures | Selected geometry; no per-layer write acceptance |
| Math and matrix bridges | `GxMath.*`, `MatrixField`, `MatrixTuple`, `MatrixBridge` | math dumps, polynomial/body checks | Exact-real models; not IEEE execution |
| Audio and editor state | `BoundedQueue`, `Audio.*`, `CursorState`, `ToolsState` | native FIFO/editor/audio witnesses | Bounded; callback concurrency and live filter model are separate |

## P1 — producer acceptance and display

### P1-1. Failed MSAA color resolve can retain the previous frame

`src/renderer/gfx/draw.c:196-245` detects color failure but clears only depth;
`src/renderer/gfx/gfx_pipeline.c:436-446` receives no color status and
`src/renderer/gfx/bloom.c:443-478` still admits HDR from its metadata.
`RenderTextureLifecycle.attempt` models allocation, and
`EffectSources.presentSource` starts from supplied freshness; neither models a
failed resolve. `scripts/msaa_depth_resolve_check.py:129-140` explicitly
accepts untouched color.

**Control:** warm A, switch to B, fail only B's color resolve, and assert that
neither the resolved source nor Present admits A. Keep depth-only failure as a
positive control that still admits B's color.

**Fixed (2026-12-04):** `gX_RendererGFX_MSAA_Resolve` returns color
acceptance, a failed resolve clears the HDR scene to the known black clear and
publishes `sceneColorFresh = 0`; `Bloom_Draw` refuses to validate a display,
and scene-copy/SSR/SSGI/fog/diffraction/water/labels/transparency,
reflection-source, oracle/RT/depth debug views, TAA/motion-blur/DOF,
palette/interlace and the showcase debug view skip the invalid scene. The output and HDR clears validate
the actual GL draw binding and draw buffer before clearing. `msaa-depth-resolve-check` performs the exact
warm-A/cut-B/exact-frame failure control: the failed resolved color and
present dump are cleared while frame 21 matches a no-failure recovery
reference, and the depth-only arm must match a no-failure B render. A
clear-failure arm retains A, proves it is not copied, and still clears
Present.
`GX_T_MSAA_COLOR_FAIL_FRAME`, `GX_T_MSAA_COLOR_CLEAR_FAIL`,
`GX_T_MSAA_DEPTH_FAIL_FRAME`, `GX_T_MSAA_COLOR_DUMP` and
`GX_T_MSAA_PRESENT_DUMP` are the controls.

### P1-2. Rejected draws can still publish `displayFresh`

`src/rhi/gl_draw.c:614-615` can return before submission; the void fullscreen
helper at `src/wrappers/drawing.c:208-212` loses that result;
`src/renderer/gfx/bloom.c:426-429` reports success and
`src/renderer/gfx/gfx_pipeline.c:849-851,1263-1269` publishes or promotes.
`DrawState` models scope balance, `EffectSources` assumes freshness and
`DisplayTransform` proves scalar output; none establishes draw acceptance.

**Control:** force metadata admission and then reject the draw. The tonemap
path must clear (or keep its documented fallback), and FXAA must retain its
valid input rather than promote an unwritten scratch.

**Fixed (2026-12-04):** `gX_RHI_DrawArrays` returns 0 when validation rejects
the submission, `gX_Drawing_DrawScreenQuad` propagates that acceptance (and
fails closed on quad-resource failure), and the tonemap/FXAA callers consume
it. A rejected tonemap does not publish `displayFresh`; rejected FXAA retains
the original display source. `gfx-draw-acceptance-check` forces both rejects
and compares the final present dump.

### P1-3. SSR can march an allocated but unwritten Hi-Z chain

The builder can return at `src/renderer/gfx/draw.c:4159-4162`; the consumer
gates on `hizInited` at `:4332-4338` and binds at `:4456-4457`; `drewThisFrame`
is set before the march at `:5055-5057`. `ReflectFlags.renderSSR` models a
successful transition, not build acceptance. The Hi-Z gate checks reduction
and isolation, not current depth.

**Control:** warm depth A, switch to B, reject one middle level or skip the
builder, and assert the marcher is not called. Separately reject only the march
and assert the composite does not accept the map.

**Fixed (2026-12-04):** the chain now returns build acceptance and publishes
`hizFresh` / `hizFrame` only after level 0 and every reduced level are accepted;
a skipped or failed level invalidates the whole chain. The march gate requires
`hizFresh`, sets `drewThisFrame` only after an accepted draw, and the composite
passes check that flag. Controls: `GX_T_HIZ_SKIP_BUILD`,
`GX_T_HIZ_SKIP_FRAME`, `GX_T_HIZ_FAIL_LEVEL` + `GX_T_HIZ_FAIL_FRAME`, and
`GX_T_SSR_MARCH_FAIL_FRAME`. `ssr-hiz-route-check` warms frame 19, cuts to B
at frame 20, and asserts no march/composite at 20 with recovery at 21.

### P1-4. Shadow producers can publish failed layers

`src/renderer/gfx/draw.c:563-637,701-719,1072-1117` stamps point slots or the
requested cascade count after unchecked work. `src/renderer/gfx/fog_volume.c:
116-167,270-325` can copy source data from a falsely current source. Slot
arithmetic and geometry are modeled; per-layer write acceptance is not. The
four-cascade gate checks a count and aggregate shadow, which cascade 0 can
satisfy alone (`scripts/shadow_admission_check.py:160-171`).

**Control:** publish an accepted cascade prefix or no sun map; publish a point
slot only after all six faces (or the equivalent layered operation) are
accepted. Inject a far-layer and a single-face failure, then assert producer
stamps and both surface/fog admission. Keep a neighboring valid slot as the
positive control.

**Fixed (2026-12-04):** sun/CSM publishes only an accepted cascade prefix (or no
map); each layer requires a complete target, no validation-rejected draw and a
successful render before it joins the prefix. Point slots are stamped only
after all six faces (legacy) or the layered submission are accepted, and the
stamp is cleared before a rewrite. `sunRequested` keeps a prefix from being
stretched to the far plane by fog. Controls: `GX_T_SHADOW_FAIL_SUN_LAYER`,
`GX_T_SHADOW_FAIL_POINT_SLOT`, `GX_T_SHADOW_FAIL_POINT_FACE`;
`shadow-admission-check` rejects the far cascade (prefix 2), rejects cascade 0
(no map), and fails one face of one of two point lights while the neighboring
slot stays admitted. Surface `cascades/surface`, fog `csm/source/valid_far` and
the point `slots` mask are asserted.

## P1 — other correspondence and gate gaps

### P1-5. Direct LDR exists, but the image gate need not exercise it

`src/renderer/gfx/gfx_pipeline.c:355-404` and `bloom.c:447-468` route a real
unencoded linear-UNORM branch. `src/renderer/gfx/features.c:111-114,139,232-237`
makes ordinary `--gfx` an HDR requester. `scripts/gfx_display_raw_check.py:
51-76,144-172` checks image sanity and compares filmic/Raw with different post
settings. `EffectSources.rejected_ldr` and the native `display_router.h` truth
table model parts correctly, but the image arm does not establish that the LDR
branch ran.

**Control:** add an HDR-present/LDR-loaded/rejected-display case that must
clear, and an actual no-HDR arm requiring `unencoded=1 exposure=0 transfer=0`.
Isolate filmic versus Raw with identical optional post and fixed exposure.

**Fixed (2026-12-04):** `DISPLAY_ROUTE` records the actual producer choice.
`display-raw` now runs a true no-HDR `--showcase-y2k` arm with every HDR
requester forced off, requires `hdr=0 ldr=1 producer=2` and
`DISPLAY: LDR ... unencoded=1 exposure=0 transfer=0`, and rejects a tonemap or
`DISPLAY_PASS` trace on that arm. Filmic versus Raw is compared with identical
optional-post flags and `GX_NO_AE=1` fixed exposure. The draw-acceptance reject
arm requires `hdr=1 ldr=1 producer=1` before the rejected draw clears.

### P1-6. Temporal and fog publication share an acceptance hole

`src/renderer/gfx/taa.c:562-631` can continue after a rejected fullscreen
resolve, then copy beauty/history, advance parity and publish
`lastResolveFrame`. `src/renderer/gfx/fog_volume.c:804-809` stamps a cleared
LUT after an unchecked quad; the frame/texture/view checks at `:688-726`
cannot detect that rejection. `TemporalHistory.commitPass` is bookkeeping and
`TemporalSnapshots.commitTimed` supplies successful production as a premise.

**Control:** inject a rejection after setup and assert TAA parity/index/stamp
are unchanged; exercise two views in one frame so a first view's stamp cannot
authorize a rejected second view. Publish the fog tuple only on accepted
production.

**Fixed (2026-12-04):** the TAA resolve now consumes the fullscreen draw
result. A reject restores state, aborts the pass through
`TemporalHistory_RejectPass` (history invalid + clear pending, parity/index/
stamp unchanged), and skips the beauty/history copies and commit. A
`GX_T_TAA_SECOND_VIEW_REJECT` control performs a second same-frame resolve;
its reject invalidates the first view's history so the shared stamp cannot
authorize it. The fog LUT checks its fullscreen draw and GL error; a reject
clears `fogLutFrame/TexId/ViewToken` before any consumer sees it. Controls:
`GX_T_TAA_DRAW_REJECT`, `GX_T_TAA_SECOND_VIEW_REJECT`,
`GX_T_FOG_LUT_DRAW_REJECT`, `GX_T_FOG_LUT_SECOND_VIEW_REJECT`;
`taa-resolve-acceptance-check` covers both TAA arms and `sky-fog-freshness`
adds fog reject and two-view recovery.

### P1-7. IBL pair publication is not atomic

`src/renderer/gfx/update.c:1638-1642,1705-1709` allows either producer body to
be skipped; `:1795-1809` independently deletes and replaces each side. Late
face/mip draws are unchecked (`:1683-1699,1765-1789`). `pbr_check.py:290-332`
observes normal refresh without a fallback flash, not identity or rollback
under a one-sided failure. `IblSwap.commit/fail` promises a complete pair.

**Control:** one shared commit after both sides complete. Inject a missing
second candidate and a rejected late mip independently; assert both old names
survive and all pending names are released once.

**Fixed (2026-12-04):** irradiance/prefilter now accumulate a local pending
pair and publish through one `pairOk` commit. Both old names are replaced only
after both sides pass per-face/mip target completeness, clear and draw
acceptance; a missing candidate or rejected late mip releases each candidate
once and keeps the active pair. Controls: `GX_T_IBL_FORCE_REFRESH`,
`GX_T_IBL_SKIP_PREFILTER`, `GX_T_IBL_FAIL_FRAME` + `GX_T_IBL_FAIL_MIP`;
`ibl-pair-acceptance-check` covers swap, skip and late-mip failure. `pbr-check`
now pins manual exposure for the live/reference comparison so it measures the
pair rather than auto-exposure history.

### P1-8. Cluster radius policy is not production culling

`GxProofsGfx/Renderer/LightAttenuation.lean:19-29,115-122` sends negative
decay to unbounded and has separate linear-only and constant branches.
`src/renderer/gfx/clusters.c:63-90` substitutes `0.0001f` whenever
`attenQuad <= 0` and has no corresponding all-tiles classification for
non-finite coefficients. `resources/shader/light_cull.comp:35-58` consumes the
CPU projection, so it cannot correct the radius. A constant positive light
above epsilon receives a finite C radius even though the shading denominator
stays constant.

**Control:** mark those branches design-only unless implemented. If adopting
the proved policy, exercise the actual CPU radius for zero, linear-only,
constant-above-epsilon, and negative/non-finite cases.

**Fixed (2026-12-04):** adopted the proved policy in a shared pure header
(`cluster_radius.h`): negative decay is unbounded, a non-positive target is
zero, linear-only uses `target/k1`, constant-above-epsilon is unbounded, and
quadratic uses the positive root; non-finite machine inputs are conservatively
unbounded. The CPU grid and compute projection both consume the same
classification, and `CLUSTER_RADIUS` traces the actual radius/coverage.
`cluster-radius-check` exercises zero, finite linear, constant, negative
quadratic/linear and non-finite lights, asserting the all-tiles route for every
unbounded branch.

## P1 — math oracle and guard precision

### P1-9. Small SI values can false-pass the math oracle

`src/gxmath/physics.c:153-156` returns photon energy from `h*c/λ`; the oracle
uses `max(1, |expected|)` in `scripts/math_pass.py:1093` and
`scripts/math_random_check.py:333`. A zero result therefore passes positive
photon fixtures whose expected values are around `2e-19`–`2e-18`; the same
tolerance permits zero Wien peaks and zero Lorentz components. The
perpendicularity check accepts the zero vector. This is an oracle evidence
gap, not a known wrong shipped formula.

**Control:** scale those slots in physical units or give each an explicit
absolute floor plus relative tolerance; add zero/sign mutations and a
perpendicular-basis Lorentz witness with a nonzero expected component.

**Fixed (2026-12-04):** the physical/EM/thermal/Planck/relativity families use
a relative denominator with a `1e-30` floor, so a zero photon/Wien/Lorentz
result no longer passes. `math_property_check` now rejects zero basis vectors
and compares a deterministic perpendicular-basis Lorentz witness by relative
norm and direction. `math_mutation_check` adds photon-energy zero, Wien-zero
and Lorentz-sign mutations; all 8 mutations are detected.

### P1-10. The FFT fallback probe can pass non-finite output

`scripts/fourier_probe.c:36-63` compares with `error > tolerance` and signed
sine-bin inequalities; all are false for NaN. A fallback-only change producing
NaN in both components can transform the bins to non-finite values without
failing. The expected transform is sized from `ws->n` at `:23`, so a workspace
returning `n=1` for every request can pass as singleton transforms.

**Control:** verify `ws->n` against the requested length independently and
require finite real/imaginary values in every compared bin. Add explicit NaN
and wrong-length controls while keeping the shifted impulse and signed sine
cases.

**Fixed (2026-12-04):** the probe verifies `ws->n` against the requested
length and rejects non-finite impulse/sine bins; the NaN-twiddle control
already exercises the fallback. Add a wrong-length negative control that
forces `ws->n = 1` for every request, so finite singleton transforms cannot
pass. `test_fourier_fallback_native` covers normal/forced fallback, the legacy
brace control, NaN twiddle and wrong length.

### P1-11. Matrix correspondence is over-credited to the inverse guard

`IMPORTANCE.json` assigns `scripts/test_inverse_contract.py` as the guard for
`Matrix`, `MatrixField`, `MatrixTuple` and the matrix bridges. That checker
extracts the inverse polynomials; it does not inspect multiplication,
transpose, member order or the raw upload flag. Reversing
`gX_Matrix_Multiply` operands at `src/gxmath/matrix.c:244`, corrupting its
separate transpose at `:80`, or flipping the raw upload argument at
`src/wrappers/shader.c:957` leaves it untouched. A sign change in the final
inverse result can also preserve the matched expressions.

**Control:** credit the inverse checker only for cofactor expressions. Pin
multiplication, transpose, member order and the raw flag at their source
locations; require the extracted inverse dataflow to end at the checked
return. Use a labeled 16-slot struct, a noncommuting translation/scale case and
a CPU stub observing the actual raw uniform arguments.

**Fixed (2026-12-04):** `test_inverse_contract.py` now explicitly covers only
the cofactor/inverse expressions and requires the matched numerator dataflow
to end at `return result;`. `test_matrix_correspondence_contract.py` adds
native witnesses for a labeled 16-slot struct, physical column-major raw
order, logical translation fields, noncommuting `T*S`/`S*T`, transpose and the
row-vector transform, plus a compiled CPU stub that observes the actual raw
`gX_RHI_UniformMatrix(location, 1, 1, &matrix.m0)` arguments. `docs/lean_proofs.md`
records the split guard credit.

### P1-12. `NormalMatrix` models the direct block, not the shader's inverse transpose

`NormalMatrix.lean:22-36,53-66,75-102` proves non-degeneracy of the extracted
3×3 linear block. `resources/shader/standard.vert:95-120` computes
`transpose(inverse(mat3(modelMat)))`, and the raw upload goes through
`src/wrappers/shader.c:952-962`. For scale `(2,1,1)` and normal `(1,1,0)`, the
Lean model outputs `(2,1,0)`, while the shader direction is proportional to
`(1/2,1,0)`. The Lean `diagScale` also places translation in logical
`m3/m7/m11`, while `gX_Matrix_Translate` uses physical-order fields
`m12/m13/m14` (`src/gxmath/matrix.c:308-312`); `mat3` ignores the translation,
so the non-degeneracy result still holds, but the model does not represent the
renderer path.

**Control:** narrow the claim to extraction, correct the translation model,
and state a separate inverse-transpose theorem under invertibility. Use
nonuniform scale, a non-axis-aligned normal and translation; check that the
transformed normal stays orthogonal to a transformed tangent. No renderer
defect is inferred from this model mismatch.

**Fixed (2026-12-04):** the guard credit is narrowed to extraction and
non-degeneracy only. `docs/lean_proofs.md` now states that `NormalMatrix` does
not model `transpose(inverse(mat3(modelMat)))` and explains the logical
`m3/m7/m11` vs physical `m12/m14` translation representation. A new
`normal_matrix_check.py` compiles a nonuniform scale/rotation/translation
witness: the inverse-transpose normal stays orthogonal to the transformed
tangent, while the direct `mat3` block does not. It also pins the shader
expression and the `gX_Shader_SetValue_Matrix` raw-upload call. The formal
inverse-transpose theorem remains a separate proofs-repository change and is
not claimed here.

## P2 — stale correspondence and evidence quality

- **RHI split read state.** `RhiFbo.getReadSafe` accurately models the
  sentinel-to-zero getter, but no transaction model proves that both live
  read/draw bindings survive invalidation. `src/rhi/rhi_fbo.c:114-139,295-316`
  and several GFX callers save the clamping read getter. Add a symmetric
  resolved-read query and seed two asymmetric actual bindings in fake GL.
  **Fixed (2026-12-04):** `gX_RHI_GetReadFBOResolved` queries
  `GL_READ_FRAMEBUFFER_BINDING` when the cache is invalid; MSAA resolve and
  layer-depth creation save through it, and the fake-GL
  `test_resolved_split_binding` seeds asymmetric bindings, invalidates the
  cache, and requires both sides to survive layer-depth creation.
- **Mirrored terrain restoration.** `src/renderer/gfx/terrain.c:1093-1105`
  enables depth testing and sets `LESS`; `:1126-1135` restores neither the
  previous enable nor the function. `RhiStateScope.mirror_scope_restores`
  claims both. The outer planar scope does not establish the helper's local
  contract. **Fixed (2026-12-05):** the mirror helper snapshots
  `GL_DEPTH_TEST` and `GL_DEPTH_FUNC`, restores both at scope exit, and
  `test_shadow_terrain_contract.py` pins the save/restore pair.
- **Producer freshness beyond the models.** SSGI can retain its final alias or
  read an old blur (`draw.c:724-728,804-877`; `bloom.c:477-482`); contact
  admits a loaded map before its late producer and lacks resize invalidation
  (`shader.c:966-977`; `gfx_pipeline.c:1949-1950`; `update.c:676-754`); glass
  `safeRead` assumes a current copy while `draw.c:5114-5121` sets readiness
  after a void blit; the normal scene-copy path stamps after a void draw
  (`gfx_pipeline.c:720-734,779-794`). **Glass slice fixed (2026-12-05):**
  the refraction blit checks the GL error and publishes `refractionReady` only
  on acceptance; `glass-refraction-check` adds accepted/rejected blit trace
  controls. **Scene-copy slice fixed (2026-12-05):** the copy checks the draw
  error before publishing `sceneCopyFrame`, falls back to the caller/canvas on
  rejection, and `ssr-scene-seed-check` adds HDR and legacy draw-failure arms
  that match the no-copy image. **SSGI slice fixed (2026-12-05):** the final
  alias carries a current-frame stamp and is published only after accepted
  gather/blur/accumulation; a rejected gather publishes no alias and frame 41
  recovers. `ssgi-acceptance-check` covers the rejection/recovery trace.
  **Contact slice fixed (2026-12-05):** the late producer publishes a frame
  stamp only after an accepted draw; the next frame's consumer accepts only
  exactly that previous accepted map, a loaded-but-unwritten or rejected map
  is refused, and resize/diet/scene-switch clear the stamp and extent.
  `contact-freshness-check` covers first production, forced rejection,
  recovery and a runtime resize.
- **Reflection ID 8 is inference.** `gfx_ssr.frag:1631-1675` computes
  `fallbackCommitted`, but `gfx_reflection_source.frag:19-33` estimates ID 8
  from confidence and owner ID. The source-map gate counts labels and can pass
  on ordinary confident SSR. Publish the committed bit or visualize it.
  **Fixed (2026-12-05):** the source-map shader no longer infers ID 8; it
  labels ordinary confident SSR as ID 2. The committed bit is visualized by
  SSR debug mode 35 and `reflection-source-map-check` dumps that target,
  requires the committed bit count, and asserts the inferred source-map
  fallback count is zero.
- **Catalog/guard metadata.** Missing named guards include
  `test_window_resize_contract.py`, `test_gfx_camera_render_contract.py`,
  `test_gfx_preset_overwrite_contract.py`,
  `test_gfx_light_shadow_slots_contract.py`,
  `test_gfx_light_attenuation_contract.py` and
  `test_water_height_contract.py`. `proof_inventory` derives `guarded` from
  path/target existence and `proof_certify` runs declared commands without
  checking that each invokes its named guard. **Guard slice added
  (2026-12-05):** the six named files now pin the live resize/dock floor
  (0.62, intentionally lowered from 0.70 by `d1d6b780` for the 1.25 UI scale),
  camera-render transaction, preset overwrite confirmation, shadow slot/layer
  admission, TPT attenuation/cluster policy and the live water-height query.
  `WaterHeight.lean` models a fixed-point horizontal-offset inversion with 12
  iterations; the shipped `gX_RendererWater_GetHeight` sums Gerstner and ripple
  height directly at the query position with no inversion, so its guard pins
  the live branch and records that proof-model gap. `proofs`/`proofs-full` run
  the guards through `proof-guards-check`; the temporary missing-guard and
  title-flow allowlists are empty, so a future deletion is a hard failure.
  `proof_guard_check --check` reports 0 issues / 0 known warnings; the external
  proof models were not edited.
- **Audio ring and filter drift.** `BoundedQueue` models a sequential
  drop-new FIFO, not the synth oscilloscope's callback-written overwrite ring
  (`src/audio/synth.c`; readers use the published snapshot). The 2026-12-05
  follow-up replaced the raw callback/UI globals with a seqlock snapshot
  (`gX_Synth_Scope_Count`/`gX_Synth_Scope_Snapshot`) and added a two-thread
  `--test-only` witness, so the payload/cursor publication is race-free.
  `Audio.SynthFilter` still
  describes the retired Chamberlin core; the live TPT filter uses `tanf`, a
  `[.001,.99]` cutoff clamp and `k = 1 - resonance`
  (`src/audio/filter.c:69-110`). **Live contract pinned (2026-12-05):**
  `test_audio_synth_contract.py` models the overwrite ring (latest capacity
  values, count/write wrap, 512-sample display window) against the drop-new
  FIFO and pins the live TPT coefficients/clamps, while the existing
  `filter_tests.c` exercises the full cutoff range. The external
  `BoundedQueue` and `Audio.SynthFilter` models remain stale and need a
  proofs-repo update; no external proof file was changed.
- **Math P2s.** Quaternion threshold/signed-zero/overflow boundaries
  (`quaternion.c:68-90,128-154`); vector/calculus epsilon branches
  (`vector3.c:106`; `calculus.c:38-41,116-124`); Simpson signature/callback
  binding; color cast/parameter order; wrap/integer bounds and F32-exported
  integer tests; FFT size limits and missing radix-2 proof; coordinate signed
  zero/poles and sky constant pinning; missing F32v2/F32v4, easing dispatch,
  remaining SDF Lipschitz and a public inverse-FFT model. **Boundary slice
  fixed (2026-12-05):** every calculus derivative entry point now rejects a
  null callback or a scalar-equal zero stride before invoking it; the FFT
  workspace rejects `log2_n > 30` and uses an unsigned `1u << log2_n` shift.
  `test_math_boundary_contract.py` pins the source branches and
  `math_boundary_probe.c` executes zero-stride no-callback and exponent-31
  rejection through the production objects; `math-check` runs both. The
  integer slice adds checked factorial ranges (I32 12, I64 20), unsigned
  signed-GCD/LCM magnitudes, 64-bit nCr/nPr intermediates, an `abs(INT_MIN)`
  sentinel, and a non-finite/degenerate wrap guard; the same native probe
  executes those boundaries and `math_pass` updated only the degenerate-wrap
  edge expectation. Simpson callback binding now has a native call-order probe
  (endpoints, interior parity, zero steps and null callback). Coordinate
  conversions canonicalize signed-zero planar/origin poles, clamp
  `acos`/`asin` arguments, and return finite pole values; a native probe covers
  the cylindrical/spherical and horizontal/equatorial cases. The vector
  zero-length epsilon and quaternion zero/threshold branches remain pinned by
  the existing quaternion/vector contracts. Remaining: the public inverse-FFT
  model and the external dock/water/audio proof-model updates.

## Inventory reconciliation

- `docs/proof_inventory.md` and `docs/math_pass.md` still say `wrap` is
  missing, but `Scalar.lean:57,144,169` has wrap-range and period contracts.
  The missing pieces are IEEE boundaries, an exact source-expression guard and
  integer/tolerance contracts.
- “No native inverse FFT” should say **no public gxmath inverse**; the private
  analog path implements `conj(FFT(conj(x)))/n`.
- `checked`/`grounded`/`guarded`/`complete` are static labels. Root coverage is
  not semantic coverage, and a named gate is not a per-declaration evidence
  link. The catalog should distinguish body text, polynomial extraction,
  differential samples, invariant samples and missing guards.

## Confirmed scoped correspondences

- Temporal bookkeeping: begin preserves outputs on rejection, commit flips
  parity and wraps at `INT32_MAX`, abort leaves prior history intact; the
  ordinary skipped-resolve gap invalidation and private TAA VP snapshot exist
  in C.
- Present has no untreated-HDR fallback; Raw's shader branch matches the ideal
  clamp, approximate gamma-2.2 transfer and alpha-one behavior.
- Draw-only FBO color inspection preserves the read side under the documented
  coherence premise; formatted-RT teardown queries live split bindings;
  regular planar capture validates the requested plane's frame, generation,
  extent and depth without substituting plane 0; normal Hi-Z reduction isolates
  the sampled mip.
- Matrix field order and the current raw `GL_TRUE` route implement the
  documented row action; the extracted inverse polynomials agree; quaternion
  action is the Hamilton sandwich and differs from the literal-one matrix off
  the unit sphere; Simpson endpoint/parity/scale formulas, color truncation
  order and the four sky transforms match their scoped models.
- These are scoped correspondences, not driver, GPU-completion, IEEE,
  concurrent-callback or full C-refinement claims.

## Follow-up order

1. Add producer-acceptance controls for MSAA color, display/FXAA, Hi-Z,
   shadow layers, TAA/fog and IBL publication. These are the highest-value
   correspondence gaps and do not require a new proof corpus.
2. Add the math precision and FFT-finiteness controls; they are CPU-only and
   can run while the host is not using display/GPU lanes.
3. Correct the catalog/guard pointers and the stale wrap/inverse-FFT wording.
4. Only after the host-freeze isolation and disk triage complete, re-run the
   relevant GPU gates and the full monthly admission.

No source, gate, threshold or default change is made by the audit itself.

## Implemented follow-up controls (2026-12-03)

- `scripts/math_pass.py` and `scripts/math_random_check.py` now use a relative
  denominator for the small-value physical families (`physics`, `em`,
  `dipole`, `thermal`, `planck`, `relativity`) instead of the blanket `1.0`
  floor. Zero photon, Wien and Lorentz results no longer pass.
- `scripts/fourier_probe.c` checks the workspace length against the requested
  length and rejects non-finite impulse/sine bins; the native test adds a
  NaN-twiddle negative control.
- `scripts/proof_guard_check.py --check` validates `IMPORTANCE.json` source,
  guard and make-target pointers. The six former guard-file warnings and the
  `title-flow` gate-name mismatch were resolved on 2026-12-05; the allowlists
  are now empty and new missing paths fail. The check is wired into
  `make proofs`.
- `scripts/test_matrix_correspondence_contract.py` pins multiply operand/index
  order, transpose field order, translation initializer order and the raw
  matrix upload transpose flag. It is wired into `math-check` and
  `proofs-full`, covering operations the inverse checker does not inspect.
- `proof_inventory`/`math_pass` now state that wrap contracts exist and that
  the missing inverse FFT is a **public gxmath** gap, not the private analog
  path. These remain exact-real/model claims, not IEEE proofs.
- These are controls and evidence hardening only; they do not change the
  renderer, proof claims or payload budget.
