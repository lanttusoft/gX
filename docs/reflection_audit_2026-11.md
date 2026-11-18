<!-- //ai: read-only reflection audit; static source/doc review, no gate changes. -->
# Reflection audit — 2026-11-16

Scope: `main` at `c76349e`, complementing the landed refraction/transmission
work. This was a read-only source and gate review; no builds, engine captures
or GPU gates were run for this audit. Findings are hypotheses until the listed
controls are implemented.

## Findings

| Severity | Finding | Status |
| --- | --- | --- |
| High | Direct cubemap reflection uses the legacy `reflect(viewDir, normal)` sign. `standard.frag` defines `viewDir` as surface-to-camera, so the outgoing ray should be `reflect(-viewDir, normal)`; the correction is opt-in (`gXProbeBoxCorrect=1`). The docs already record the sign witness and the corrected path is unadmitted after a reflection-suite regression. | Known hold; default unchanged. |
| High | Default local-cubemap box projection uses component-wise scaling, not one ray/AABB exit time; `docs/probe_box_contract.md` records the `(1,2,0)` counterexample. The default dynamic-capture consumer also recomputes a center from each receiver plane instead of the stored capture origin; the opt-in `gXProbeBoxCorrect` path uses `dynamicCapturePosition`. | Known hold; exact-box/capture-owner candidate remains unadmitted. |
| Medium | Multiple unpaired planar receivers share the first capture and one MVP. `draw.c` selects the first eligible unpaired planar/source model and stops; each receiver uploads its own plane but samples the shared planar RT/MVP. Distinct planes can therefore show a reflection captured from another plane. | New gap; needs a multi-plane fixture. |
| Medium | Explicit cubemap/planar and SSR reflection contributions are not tinted by the receiver's material F0/albedo. The PBR IBL split-sum path uses `F0 = mix(0.04, albedo, metalness)`; the extra cubemap/planar and SSR contributions use scalar Fresnel/reflection strength only. Transmission tint and reflection tint are distinct; do not automatically tint dielectric reflection. | New gap; colored metallic reflection needs its own contract. |
| Medium | Planar capture/MVP is not jitter-aligned with a jittered main pass under TAA. The reflection-alignment contract forbids mixing a jittered main pass with an unjittered mirror VP and treats TAA-on as advisory; the product Y2K profile disables TAA. | Known advisory; product gate is TAA-off. |
| Low | Reflection passes save RGB blend factors but restore them as both RGB and alpha, losing separate alpha factors; the transparent path restores both separately. Source-level state-leak risk, not reproduced as a GL error. | New low-risk state gap; add a state-restoration control. |

## Gate coverage notes

- The broad `reflection-suite` covers SSR/planar/cubemap/water/receiver response
  but does not require planar/SSR/cubemap agreement on the same material.
- `reflection-alignment` is a numeric planar ownership check; its product run is
  TAA-off.
- `probe` refresh is compared on a static scene, so it can pass without proving
  a refresh occurred. `mirror` does not inspect the fallback log it documents.
- `reflection-ui`/`mirror-alignment` prove UI/schema actions, not rendered
  reflection output.
- The `probe` and `mirror` Makefile targets are not registered in `gates.toml`;
  `gfx-art-reflection-check`, the GPU reflection oracle and the SSR
  gap/normal/boundary diagnostics are Makefile-only or advisory.
- No reviewed reflection gate forces capability loss (float target, texture
  units, cubemap size, depth texture) or provides a driver matrix.

## Proposed complementary gates

1. **Reflection ray/box known-answer** — asymmetric six-face cubemap plus the
   documented origin/normal and `(1,2,0)` box witnesses; compare against an
   independent CPU reflection/ray-AABB oracle. Keep the corrected path opt-in
   until the visual regression is resolved.
2. **Planar multi-plane ownership** — two unpaired receivers on distinct planes
   with uniquely colored targets; require each receiver's reflected target
   centroid to match its own CPU mirror projection within a fixed pixel bound.
3. **Capture freshness/cadence** — one camera, model and environment change;
   require the first eligible planar/cubemap/probe capture to match a fresh
   reference, a stale reference to exceed a minimum delta, and update counters
   to prove the refresh occurred.
4. **Reflected material response** — planar/SSR/cubemap receivers with
   high-contrast albedo, normal, roughness and metallic F0; each map/parameter
   change must move the expected ROI, with a flat/no-map control. Do not tint
   dielectric reflection by the transmission map.
5. **Reflection pass-state ownership** — seed distinct RGB/alpha blend factors
   and sentinel sampler/unit bindings around SSR, scene-copy and composite
   passes; require exact restoration and zero GL errors, with a deliberate
   aliasing mutation control.
6. **Capability fallback** — forced/real incomplete float target, reduced
   texture-unit/cubemap size, missing depth texture; require a documented
   fallback, finite output and no repeated capture failure.

## Registered independence gate

`make reflection-independence-check` uses the public
`resources/tools/gfx_reflection_lab.json` (no private `art.json`). It renders
SSR-only, planar-only, both and neither, then requires:
SSR-only and neither have no planar capture (`ORACLEDUMP f=` absent); planar-only
and both do; planar-vs-neither mean ≥2.0 and ≥5% changed; SSR-vs-neither mean
≥0.2 and ≥1% changed; both-vs-planar mean ≥0.2 and ≥1%; both-vs-SSR mean ≥2.0
and ≥5%; SSR-only repeat is exact; no GL errors. Reference means are 27.25,
3.13, 2.60 and 23.14. The original-art script remains Makefile-only because its
private `art.json` is not in the public tree. The public gate and the editor
SSR-only/Environment + SSR modes are admitted by the 128/128 matrix at
`1dd8441` (2,016.5 s wall / 3,974.2 s gate time, no retries).

## Defaults

No reflection default changed by this audit. The cubemap sign, exact box
projection, capture-owner binding, pre-bloom resolve and planar/SSR defaults
remain as currently admitted. Any promotion needs its own gate and visual
review; the existing known holds are not authorization to change them.

## Follow-up audit — 2026-11-18 (GPT-6.1 Sol, read-only)

<!-- //ai: read-only follow-up audit; source/doc review only, no builds or GPU captures. -->

Scope: current working tree plus commit `08e22ae` (TAA time-correct weights
and planar depth resize). A second read-only pass used OpenAI
`openai/gpt-6.1-sol`; no files were edited and no GPU gate was run for this
review. **No P0 was found.** The findings below remain source-level claims
until their controls are implemented and run.

### P1 gaps

1. **Basic “Screen-space” was not fallback-only ownership.** The audited Basic
   selector mapped Screen-space to engine mode 7 (`Environment + SSR`), which
   enables direct environment reflection *and* SSR. The follow-up maps it to
   mode 6 (SSR-only); SSR’s internal environment fallback remains. `standard.frag` adds environment
   reflection, `gfx_ssr.frag` supplies its own environment on misses, and the
   composite replaces the material output. This is not strictly “SSR, with
   environment only on a miss”. PBR specular IBL is also separate from the
   explicit reflection flags, so Basic **None** cannot be assumed to remove all
   environment specular lighting. Test proposal: one receiver with color-coded
   forward environment and SSR sources across all eight modes, including PBR
   and partial-confidence edges.
2. **Multiple unpaired planar receivers still share one capture.** `draw.c`
   selects the first eligible unpaired model; all unpaired receivers sample the
   shared texture/MVP while recomputing their own plane. Paired captures retain
   plane-0 MVP while overwriting shared plane metadata on both iterations, and
   SSR aux binds that shared MVP. Test proposal: horizontal/vertical receivers
   with unique colored targets, an independent mirror oracle, pair tags and SSR
   aux; model order must not change ownership.
3. **TAA planar alignment and reflected-hit motion remain unresolved.** The
   stored mirror VP excludes TAA jitter while the shared shader retains the
   main-frame jitter; capture and sampling can disagree. TAA reprojects using
   primary-surface depth/velocity, not reflected-hit motion, so a static mirror
   with a moving reflected object appears static to the classifier. Test
   proposal: fixed camera/mirror, moving emissive target, abrupt removal, TAA
   on/off at 30/60/120 Hz; add jitter-phase UV agreement controls.
4. **Per-model reflection changes did not invalidate TAA history.** The TAA
   feature signature covers only seven global booleans. Mode, fitted plane,
   plane flip, follow and capture-exclusion changes were not represented.
   The current follow-up adds a history reset to the discrete reflection-mode
   and plane edits; a rendered transition policy is still required.
5. **Default cubemap geometry still violates the documented ray contract.**
   The legacy `reflect(viewDir, normal)` sign, component-wise box projection and
   per-receiver dynamic capture origin remain the default. The corrected
   `gXProbeBoxCorrect` candidate stays unadmitted; do not promote or relax its
   budgets from this audit.
6. **Default SSR color order remains post-bloom.** `GX_SSR_PREBLOOM=1` is still
   opt-in. Linear SSR output is composited after bloom/tonemap by default.
   Planar exposure also needs a single-application check: `mirrorFill` claims
   to skip exposure while `standard.frag` multiplies exposure unconditionally;
   unit exposure conceals the discrepancy. Test proposal: non-emissive and
   emissive targets at exposure 0.5/1/2 with native HDR readback, plus pre/post
   bloom glow retention.

### P2 gaps

- The private planar FBO/depth statics have no renderer-unload cleanup and the
  reattach path keys on numeric texture-ID change. Dimension-changing resize is
  covered; same-size reload, texture-name reuse and context recreation are not.
- SSR aux can replace misses, wrong-side hits and seams; a missing depth mask is
  permissive and the available mask only tests nonempty content. This is not
  reflection-ray visibility.
- Transparent SSR mixes glass color/roughness with background depth/normals;
  roughness encoding was repaired, not surface identity.
- Static probe refresh equality can pass without proving changed capture
  content. The older audit's note that `probe`/`mirror` are unregistered is now
  stale: both are registered in `gates.toml`.
- Reflection sections in the Surface panel still use global
  `gfx_ui_section()`; the current follow-up routes them through the Materials
  domain so Materials Expert under global Basic exposes the matrix.

### Four-path assessment

| Path | Holds at source level | Broken / not proven |
| --- | --- | --- |
| Exact planar | Shared plane helper, reflected camera, projective sampling, receiver/source exclusion, reflective-side clip, fresh-frame gate, dimension-changing depth resize | Multi-plane ownership; jitter agreement; exposure; reload/static lifetime |
| SSR | Per-model opt-out, fresh-map routing, confidence output, environment fallback | Default post-bloom color agreement; glass depth ownership; reflected-hit temporal motion |
| Environment / IBL | Baked-probe capture-position binding; corrected candidate isolated | Default outgoing sign, box projection, dynamic ownership; exclusive material/F0 composition |
| Planar aux | Fresh-capture binding; empty available mask rejection; water exclusion | Missing-mask permissiveness; general ray visibility; paired frame consistency; fallback exclusivity |

### Smallest next actions

1. Add one asymmetric all-eight-mode ownership fixture covering Basic mappings,
   two distinct planes and direct/aux frame metadata. Keep runtime defaults
   unchanged.
2. Add a synchronized moving-reflection/disappearance temporal oracle plus
   per-model mode-change reset checks; remove “ghost tail” from the temporal
   gate description until measured.
3. Extend the planar fixture with nonunit exposure, same-size reload and native
   depth/attachment freshness checks.

No reflection default was changed by this audit. The known holds are not
authorization to change the cubemap sign, box projection, capture owner,
pre-bloom resolve or planar/SSR defaults.
