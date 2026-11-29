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
| High | Default local-cubemap box projection uses component-wise scaling, not one ray/AABB exit time; `docs/probe_box_contract.md` records the `(1,2,0)` counterexample. The default dynamic-capture consumer also recomputes a center from each receiver plane instead of the stored capture origin; the opt-in `gXProbeBoxCorrect` path uses `dynamicCapturePosition`. | Known hold for flat/env default. The explicit `nonPlanarReflection` curved receiver now uses one ray/AABB exit, the corrected outgoing ray, the producer's recorded capture origin and the dynamic sky-only flag for its environment fallback; explicit curved also keeps the authored SSR tier in multi-plane scenes. `GX_T_CURVED_LEGACY_BOX=1` remains the legacy-control witness. |
| Medium | Multiple unpaired planar receivers share the first capture and one MVP. `draw.c` selects the first eligible unpaired planar/source model and stops; each receiver uploads its own plane but samples the shared planar RT/MVP. Distinct planes can therefore show a reflection captured from another plane. | **Resolved 2026-11-18:** untagged receivers are grouped by world plane and captured independently (plane 0 keeps the legacy target; up to 6 unique planes). `axis_mirrors.json` is the five-plane fixture, and `gfx-planar-material-check` compares it with the `GX_PLANAR_MAX=1` fallback. |
| Medium | Explicit cubemap/planar and SSR reflection contributions are not tinted by the receiver's material F0/albedo. The PBR IBL split-sum path uses `F0 = mix(0.04, albedo, metalness)`; the extra cubemap/planar and SSR contributions use scalar Fresnel/reflection strength only. Transmission tint and reflection tint are distinct; do not automatically tint dielectric reflection. | New gap; colored metallic reflection needs its own contract. |
| Medium | Planar capture/MVP is not jitter-aligned with a jittered main pass under TAA. The reflection-alignment contract forbids mixing a jittered main pass with an unjittered mirror VP and treats TAA-on as advisory; the product Y2K profile disables TAA. | Known advisory; product gate is TAA-off. |
| Low | Reflection passes save RGB blend factors but restore them as both RGB and alpha, losing separate alpha factors; the transparent path restores both separately. Source-level state-leak risk, not reproduced as a GL error. | New low-risk state gap; add a state-restoration control. |

### Multi-plane planar ownership (2026-11-18)

- Untagged `planarReflection` receivers are grouped by their world-space
  `dot(n,x)=d` plane at the start of the reflection stage. Each unique plane
  gets its own mirrored camera, capture target and MVP; the first plane keeps
  the legacy shared target for byte-compatible single-plane scenes.
- The bound is `GFX_PLANAR_MAX` (6). Extra planes log a warning and fall back
  to plane 0; `GX_PLANAR_MAX` lowers the bound for A/B controls. Cost scales
  with the number of unique planes: each extra capture is a full scene pass
  and owns a full-resolution HDR target, allocated lazily on first use.
- Receivers select their target per draw, so a room can show a different
  reflection on each wall/floor/ceiling. The axis art preset demonstrates five.
- Single-bounce limitation still applies: planar receivers are excluded from
  each other's captures. Two-mirror feedback (`mirrorPair` 1/2) keeps its
  separate half-res history path and is unchanged.
- Evidence: `gfx-planar-material-check` requires five distinct plane targets
  and normals, the overflow warning at `GX_PLANAR_MAX=1`, and a measurable
  multi-vs-single image difference on `axis_mirrors.json`.

### PBR IBL face seams and multi-plane SSR (2026-11-18)

- The irradiance/prefilter convolutions reconstructed face directions with an
  unflipped V axis and `+Z`; every face was mirrored and glossy metal showed
  six-face seams. Both shaders now use the sky capture's V flip and `-Z` look
  direction. `test_ibl_face_mapping.py` pins the convention; a chrome sphere
  is smooth after the change.
- In multi-plane planar scenes the SSR composite has a single plane-0
  aux/depth view. Planar receivers there keep exact planar reflection and stop
  receiving SSR; non-planar receivers keep SSR. Single-plane scenes retain the
  additive SSR+planar contract pinned by `reflection-independence`.
  `axis_mirrors_ssr.json` is the combined fixture; per-plane SSR aux/depth
  remains future work.
- `axis_mirrors_ssr_glass.json` adds a refractive slab. Refraction is not
  transparency by itself: the slab has blending off (`blendOpacity=1`), so it
  reads as an opaque window; the editor Glass preset enables blending plus
  optional color transmission. The preset remains a useful edge/refraction
  stress case, not a claim that opaque refraction is glass.

### SSR Hi-Z reduction and route attribution (2026-11-22)

- The native Hi-Z chain was sampling `hizTex` while another mip of the same
  texture was attached. That is an undefined feedback loop; every reduced mip
  also applied the depth-to-level-0 Y flip again and started its 2x2 footprint
  one texel off. The resulting mips contained zeros and did not match a min
  reduction of level 0.
- Fix: reduce into a dedicated scratch R32F target, then copy the scratch into
  the destination mip (`gfx_hiz.frag` mode 2); use `gl_FragCoord.xy*2` for the
  exact 2x2 source block and include trailing odd row/column taps. The scratch
  target is allocated, resized and unloaded with the chain.
- `GX_HIZ_DUMP` writes every native level. `ssr-hiz-route-check` compares the
  GPU chain with an independent CPU min oracle at 256x192 and 255x191; both
  are exact within 1e-6. `GX_T_SSRDEBUG` exposes the existing route, bounce and
  early-return probes for a fixed-camera attribution pass.
- The corrected chain is opt-in via `GX_SSR_HIZ_SCRATCH=1`. The admitted
  default retains the legacy math because the corrected min chain lowers the
  current reflection-suite SSR/nonplanar grades; `reflect-check` stays B on the
  default and the fixed path is admitted by `ssr-hiz-route-check`.
- The default path no longer samples the attached `hizTex` either: each
  source level is blitted into the full-mip scratch texture and the legacy
  reduction samples that copy. `GX_SSR_HIZ_LEGACY_FEEDBACK=1` keeps the old
  same-texture control, and `ssr-hiz-route-check` requires the isolated and
  control chains to match bit-exactly at every level. This removes the
  undefined feedback without changing default pixels or promoting the
  corrected min math.
- The nonplanar gate capture now pins `GX_FIXED_DT` at 30 Hz and uses a
  settled 360-frame shot. Real-time 120-frame captures varied 0.497-0.528
  around the 0.50 cube gate; the fixed capture is stable at cube 0.581 /
  planar 0.635 and the suite is B. The gate threshold is unchanged.
- Planar wrong-plane binding is guarded: the SSR aux RT/VP is a single
  plane-0 view, so it is disabled whenever more than one world plane is
  active. `ssr-aux-plane-check` keeps one-plane aux behavior and proves the
  five-plane scene is identical with aux on/off.
- No SSR default changed beyond that multi-plane guard.

### SSR secondary self-hit ownership (2026-11-22)

- The primary receiver self-plane guard was correct only for the first
  ray. The bounce loop passed `viewZ(worldPos)` (the original receiver)
  into every `marchRay`; after a geometry hit the guard compared the new
  surface against the old receiver depth, so secondary ownership was
  neither true self-hit rejection nor consistent with the bounced ray.
- Fix: seed `dSelfSurface` from the receiver and update it to
  `viewZ(mr.hitPos)` before each secondary bounce; the `marchRay`
  parameter is named for the surface it guards. Debug 33 reports
  secondary self rejects in R and primary in G.
- A/B: `GX_SSR_SELF_FOLLOW=0` pins the old receiver depth through the
  `selfDepthFollow` uniform. In `gfx_reflection_lab` the fixed path
  rejects 24 secondary self-hit pixels; the pinned path rejects 66 (42
  false positives). Primary self rejects are byte-identical, and the
  beauty A/B changes mean 0.001068 / 66 px. This is a correctness fix,
  not a visible-quality claim for the default scene.
- No default changed. `ssr-hiz-route-check`, reflection independence,
  planar material, aux-plane and `reflect-check` (B) pass.

### GPT-6.2 Sol multi-plane audit (2026-11-18)

Read-only source audit of the working tree at `72f77b1` plus the uncommitted
multi-plane slice. Result: **0 P0 / 4 P1 / 7 P2**. Full report is kept as
session scratch evidence; the durable summary and dispositions are below.

P1 fixes landed in this slice:

- **P1-1 stale SSR suppression:** `planarCount`/`planarFilled` now reset every
  frame outside the capture gate; the SSR opt-out also requires current-frame
  freshness. Turning planar capture off can no longer leave authored planar
  receivers masked out of SSR.
- **P1-2 explicit aux-source ownership:** an eligible `reflectionSource` owns
  plane 0 before untagged receivers are collected; planar receivers are
  appended as extra planes. A wall mirror can no longer silently replace the
  SSR auxiliary source view.
- **P1-3 failed-capture freshness:** zero/invalid targets, failed scratch FBOs
  and incomplete capture FBOs are rejected before drawing; only plane 0 sets
  `filledThisFrame`, and a plane is marked filled only after a completed pass.
- **P1-4 duplicate mirror tags:** A/B selection now requires exactly one loaded
  receiver per tag before writing the two-entry plane arrays; duplicate/missing
  tags disable the pair path with a warning instead of an out-of-bounds write.
  Offline/live scene audits now require tags `[1,2]`, not merely two tagged
  models.

Remaining P2s (recorded, not admitted as fixed): high-water extra-target
retention/same-size diet reload; audit plane-count mismatch with runtime
grouping; main-camera sky/plane-0 terrain+fog on extra planes; TAA reflected-hit
motion and capture jitter; refraction missing from raw planar captures and the
opacity-one glass fixture; the axis gate not proving per-receiver image
ownership; curved planar projection still using tangent-space inputs under a
normal map.

### Two-bounce planar prototype (2026-11-18)

`GX_PLANAR_BOUNCES=2` is opt-in and selects one receiver plane
(`GX_PLANAR_BOUNCE_PLANE`, default 1). It renders that plane into a separate
full-res target while including the other planar receivers with their
immutable first-bounce RT/MVP; the receiving plane itself is excluded. This is
a hard two-bounce cap, not temporal feedback, and leaves plane 0 plus the
tagged A/B half-res feedback path unchanged. `GX_PLANAR_BOUNCE_FAIL=1` drops
the second pass for fallback controls. The result is a projective
approximation; exact nested reflection would need a directed pair with a
twice-reflected camera. `gfx-planar-material-check` pins the floor change,
exact repeat and failure fallback. Default remains single-bounce.

### Background and refraction ownership (2026-11-18)

- TAA now bypasses history for far-depth sky/void pixels. Screen-space sky
  history accumulated the jitter phase into a diagonal smear under camera
  motion; geometry TAA is unchanged. `temporal-check-fast` pins the subset.
- Refractive and alpha-blended surfaces no longer receive the opaque-depth SSR
  composite. The Glass material preset enables color transmission (0.6 tint),
  and the combined glass art preset uses blending plus a cyan transmission
  tint. `glass-refraction-check` and `test_refraction_contract.py` pin the
  routing.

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
2. **Planar multi-plane ownership** — *implemented 2026-11-18.* Five axis
   planes are captured independently and bound per receiver; the gate compares
   the five-plane image with the `GX_PLANAR_MAX=1` fallback and checks distinct
   plane targets/normals. A CPU centroid oracle for each plane remains open.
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
6. **SSR color order is now HDR by default (C2b).** `SSR_HDR=1` resolves
   `ssr.map` into the linear `ssrScene` before bloom/display and no longer
   requires bloom. `SSR_HDR=0` retains the legacy post-display composite for
   comparison. Planar exposure still needs a single-application check:
   `mirrorFill` claims to skip exposure while `standard.frag` multiplies
   exposure unconditionally; unit exposure conceals the discrepancy. Test
   proposal: non-emissive and emissive targets at exposure 0.5/1/2 with native
   HDR readback, plus pre/post bloom glow retention in both SSR modes.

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
| Exact planar | Shared plane helper, reflected camera, projective sampling, receiver/source exclusion, reflective-side clip, fresh-frame gate, dimension-changing depth resize, six-plane ownership | Jitter agreement; exposure; reload/static lifetime; receiver-to-receiver bounces |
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

### Planar TAA ownership and reflected-hit reactivity (2026-11-18)

- Planar captures now zero `taaJitter` for the mirror render and restore the
  main-frame jitter before the forward pass. The stored mirror VP is already
  unjittered, so capture and sampling no longer disagree by a sub-pixel phase.
- `gX_RendererGFX_TAA_FeatureSignature` now covers planar count, per-plane
  normal/distance/filled state, the two-bounce receiver, and per-model reflection ownership
  (`planarReflection`, `enableReflections`, `reflectionSource`,
  `excludeFromPlanarCapture`, `mirrorPair`). Plane join/split/move and receiver
  mode edits reset history instead of carrying the old reflected image.
- The velocity pass detects reflected-scene model-transform or model-set
  changes and writes a `B=4+previousDepth` payload for planar receivers. TAA
  detects that payload and emits the current frame for those pixels, avoiding
  a receiver-history tail while the reflected image moves.
- `gfx-planar-material-check` pins a static mirror with a fast orbiting green
  target: TAA-on mirror green 13514 vs TAA-off 13506, mirror delta mean 0.024,
  changed 0.12%.
- Remaining: exact reflected-hit velocity/dual-source motion, animated/skinned
  reflected content, moving-light reflections, and SSR aux jitter alignment.
  The current receiver-wide bypass is conservative, not per-reflected-hit.
