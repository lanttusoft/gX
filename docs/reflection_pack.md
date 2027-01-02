# gX Reflection Pack

Status: **Beta — as-built contract (2026-12-10).**

This document is the normative reference for the reflection pack as it runs
today. It describes sources, ownership, capture composition, freshness,
defaults and evidence. It is not a fidelity claim and not a target design.
Sections marked **[PROPOSED]** or **[HISTORICAL]** are design/evidence records
and are not part of the contract.

<!-- [ai: reflection hardening as-built contract; reconciles the implemented
     owner/capture/source-map slices with the older proposed hierarchy.] -->

## 1. As-built definition (normative)

### 1.1 What the pack is

The reflection pack is the set of reflection sources plus the rules that make
them compose:

- the source that owns a visible reflection pixel,
- the capture/composition rules that produce each source's input,
- the freshness and rejection rules that decide whether a source is usable,
- the color/exposure/fog rules that let sources meet without a seam,
- the debug/evidence surface that reports the same decision production uses.

A technique table alone is not the pack. A source that cannot state its owner,
its fallback and its freshness token is not admitted to the contract.

### 1.2 Scope and non-goals

In scope:

- opaque forward reflections on GFX models, including flat and explicit curved
  planar receivers;
- screen-space reflections and their planar fallback;
- probe A/B, dynamic cubemap, sky LUT and IBL environment sources;
- water reflections where the water pass consumes the pack;
- forward refraction as a non-reflection consumer of the scene copy.

Out of scope for this contract:

- the SDF/raymarch reflection lab (separate docs);
- hardware ray tracing, a production software BVH, and temporal reflection
  history;
- debug-only environment hooks as production behavior;
- transparent/refractive surfaces as SSR or planar receivers. They remain
  forward-owned; they may appear **in** a reflection source.

### 1.3 Source ids (implemented)

The production source map uses the ids declared in
`src/renderer/gfx/reflection.h`:

| Id | Source | Meaning |
|---:|---|---|
| 0 | `none` | no reflection owner |
| 1 | `planar` | exact planar capture |
| 2 | `ssr` | SSR primary current hit |
| 3 | `probeA` | nearest/primary probe |
| 4 | `probeB` | second probe in the crossfade |
| 5 | `dynamic` | dynamic cubemap |
| 6 | `skyLut` | directional sky LUT |
| 7 | `ibl` | split-sum IBL environment |
| 8 | `fallback` | committed planar-to-SSR terminal route (published from the current SSR committed bit) |

The generic resolve publishes `2` when SSR confidence is above the threshold
and the bit is uncommitted, `8` when the current SSR pass marks the committed
terminal route and confidence is above the threshold, otherwise the forward
source id. Id `8` is **not** inferred from confidence or an owner id: the SSR
shader writes one committed bit per fragment into the SSR map depth while the
source map is enabled, and the resolve pass reads that current bit. Radiance
and confidence stay untouched. The bit is unavailable when the map is disabled
or the SSR march did not run; those runs publish `0–7`.

Known as-built limits:

- Forward ids are model-level. A model can be labeled `planar` while its
  per-pixel planar contribution is zero.
- Probe B cannot win the forward `>0.5` label because its blend weight is
  capped; `probeB` is expected mainly in SSR-side classification.
- The source map reports the **resolved** source, not the full capture chain.
- The committed bit is carried by the SSR map depth only in source-map mode;
  the default path does not retain or read that bit. At SSR divisors `2`/`4`
  the bit is map-resolution and point-sampled into the full-res source map.
- The source map is a production-frame readback. Do not combine it with SSR
  debug modes that replace the SSR map's radiance or alpha.
- The forward palette uses the model-level forward id. The per-pixel SSR
  palette and the numeric map use the committed bit; a post-SSR forward
  overlay that samples the map is not implemented.

### 1.4 Receiver outcomes (current)

These outcomes are produced by independent model/state flags today. A single
resolved enum is a hardening item, not an implemented contract.

| Outcome | Current trigger | Owner | Fallback |
|---|---|---|---|
| Flat planar | `planarReflection=1`, `nonPlanarReflection=0`, planar state and a current capture | that receiver's plane capture | probe/cube at off-plane or capture-edge confidence |
| Explicit curved planar | `planarReflection=1` **and** `nonPlanarReflection=1` | per-fragment local-plane intersection into the global capture | exact ray/AABB environment fallback |
| SSR receiver | `receiveSSR=1` (default), SSR enabled and the map/Hi-Z are current | SSR primary hit plus the optional secondary march (`maxBounces`) | dynamic cube/sky (default), probe A/B (opt-in), terminal planar fallback (opt-in) |
| Direct environment | `enableReflections=1` | probe/dynamic cube/sky, sampled directly | IBL, then sky |
| Water | water consumer | SSR geometry hit only; misses and water-surface self-hits are transparent, plus forward sky cube | sky LUT/cube, previous LUT when accepted |
| Forward refraction | `enableRefraction=1` | refracted `refractionBg` copy | surface shading, no SSR/planar ownership |
| None | no reflection flag | none | none |

The target rule is that planar exact wins on a tagged plane and SSR is
suppressed for on-plane origins. Exact owner-map arbitration is now used by
both owner-gate and terminal-fallback modes: defer requires a current owner
id/confidence and that owner plane's current capture bit, independent of
plane-0/pair aux admission; fallback-only mode never falls back to plane
proximity, so a non-owner or rejected sibling keeps ordinary SSR. A planar
receiver must not be treated as also owning an SSR hit on the same pixel.
Transparent/refractive surfaces never claim those owners.

SSR is a screen-space effect, not a planar mirror system: it can synthesize
reflection-like content from any visible surface and is **not** constrained by
the planar capture inclusion rules. It is also not a recursion engine: it has
a primary current hit plus one optional secondary march (the shipped
`maxBounces`), both sampling pre-SSR scene color, and no temporal reflection
history. An SSR hit on a planar receiver returns that receiver's forward color,
which may already contain its planar reflection, so a pixel can show a second
reflective surface even though the planar capture itself is single-bounce.
Bounce controls are bounded: presets, runtime/editor state and diagnostic hooks
clamp `maxBounces` to 0..3 extra bounces, `bounceAtten` to 0..1, and
`maxDistance` to 1..200. `maxDistance` is a cumulative travel budget across the
whole bounce chain, not reset per bounce. Defaults remain `maxBounces=1`,
`bounceAtten=0.4`, and `maxDistance=100`.

#### Reflection depth model (as-built intent)

The pack is deliberately hybrid: the non-SSR sources provide one stable
reflection, and SSR supplements one additional bounce where that bounce is
visible on screen.

| Route | Native depth | What it returns |
|---|---:|---|
| Planar capture | 1 | scene radiance from the mirrored camera; other planar receivers are excluded |
| Non-planar analytic | 1 | global-plane capture plus environment fallback |
| Cubemap / probe | 1 | baked or static environment from the probe origin |
| SSR | 1 primary + optional secondary | primary hit color plus the pre-SSR color from the optional secondary march |
| Planar + SSR | up to 3 with `maxBounces=1` | the planar owner, the primary SSR hit and the optional secondary, all screen-space-limited |
| Tagged facing pair | A/B history | each side samples the other's previous history; decaying, explicit `mirrorPair` only |
| Facing pair + SSR | A/B history + SSR | the pair history plus the primary/secondary SSR supplement; no unbounded chain |
| Terminal planar-to-SSR | 1 terminal hit | one different eligible plane, opt-in |
| Off-screen second bounce | 0 | probes, cube and sky are one-bounce; there is no off-screen recursion |
| N-mirror recursion | 0 | not supported |

This is why the planar capture excludes other planar receivers: SSR is the
supplement for mirror-in-mirror when the second surface is on screen, not the
planar pass. The effective depth is source-relative and screen-space-limited,
not a pack-wide “N reflections” guarantee. Off-screen or behind-camera extra
bounces remain unavailable; that is the real limitation, not a hidden
recursion rule.

Two facing mirrors are the one deliberate mutual case. They must be tagged
with `mirrorPair`; the pair path swaps **decaying history** rather than
capturing N images per frame. The tagged pair is an exclusive scene: if an
unrelated ordinary planar receiver is also present, the pair is disabled with
a one-shot warning and every plane falls back to regular per-plane captures,
so the unrelated mirror is not silently displaced. An incomplete or
odd-resize pair supplies no SSR aux/defer from A alone; that path requires the
current committed pair. Untagged facing planar mirrors exclude each
other from their captures. SSR does not turn this into arbitrary recursion:
it has a primary hit plus one optional secondary march, both pre-SSR, and no
temporal history, so it can supplement the pair on visible content but cannot
chain SSR→SSR. The recursive look is therefore bounded by the pair history,
its decay and the shipped secondary march; it is not an N-mirror recursion
guarantee.

### 1.5 Capture composition (as-built)

Planar:

- One color capture per unique authored plane, up to `GFX_PLANAR_MAX` (6).
- Planes group by world normal `dot > 0.9995` and distance within `0.002`.
- Plane 0 is the legacy shared target; extra planes own their color/depth
  target and VP.
- Unmatched receivers fail closed; plane 0 is not substituted.
- Overflow beyond the plane cap and duplicate-plane edge cases are logged but
  are not fully specified; they are a hardening item.

The color fill includes:

- loaded models that are not `excludeFromPlanarCapture`,
- not a `reflectionSource` model,
- not a planar source/receiver, except tagged mirror-pair counterparts,
- the sky.

**Consequence (settled limit):** all planar receivers are excluded from every
plane's color capture, not only the plane being captured. A closed mirror room
therefore reflects the sky and non-planar objects, not the other mirror walls
or floor. Tagged `mirrorPair` counterparts are the explicit exception: they
sample the counterpart history rather than joining the regular color fill.
This is the current planar-capture beta policy, not a fidelity claim.

This limits the **planar capture path only**. SSR supplements it: it may hit a
planar receiver whose forward color already contains its planar reflection, so
the final image can show a second reflective surface on visible content. The
pack does not promise a global one-reflection bound, and it does not promise
an off-screen second bounce.

Opt-in extensions:

- `GX_T_PLANAR_COVERAGE=1` renders the other planar receivers into a
  depth-only coverage target.
- `GX_PLANAR_BOUNCES=2` renders one extra bounded color bounce; it is not
  general mirror recursion.
- The owner prepass (`GX_T_PLANAR_OWNER=1` / `GX_T_PLANAR_OWNER_GATE=1`) and
  the terminal SSR fallback (`GX_T_PLANAR_SSR_FALLBACK=1`) are separate
  admission/fallback paths, not color-capture inclusion.

Other capture rules:

- The planar fill clips fragments on the back side of the capturing plane.
- A zero-VAO mesh in the planar fill, or a rejected requested procedural-sky
  submission, invalidates the whole plane capture instead of publishing a
  partial image.
- The planar capture is unjittered; the main jitter is restored before the
  forward pass.
- The capture owns its FBO attachments, draw/read buffers, depth clear and
  viewport. An incomplete or failed capture is not published.
- The planar color target has no explicit mip-chain contract; minification is
  linear-filtered. High-frequency content can alias under strong minification.
- SSR owns its own reduced-resolution map, current scene-color mips, depth and
  Hi-Z. The default resolve is pre-bloom linear HDR; the legacy post-display
  composite remains selectable.
- Mixed GLB BLEND primitives are excluded from the SSR normal and material
  data prepasses as well as the depth/owner prepasses and forward SSR/planar
  reception.
- Probes are up to four baked cubes, baked after settle with a consumer,
  generation-tagged and crossfaded nearest-two. They are opt-in.
- The dynamic cubemap is six faces plus mips, excluding planar/reflective
  sources to avoid recursion. Face acceptance propagates model-draw failures
  in all builds (including Lean); a rejected face set publishes neither cube
  mips nor probe generation state. It is current-frame gated.
- The sky LUT is per-frame for SSR; water may accept the previous LUT by its
  own contract. IBL is separate forward lighting, not an SSR sampler.

### 1.6 Freshness and rejection

A source is usable only when its whole tuple is current:

- Planar: color, sampleable depth, extent, VP, writer frame and generation.
  Any mismatch means no capture. No plane-0 fallback.
- Owner gate: exact receiver plane id plus G*B confidence. Missing/stale owner
  data fails closed. Per-pixel SSR defer and terminal fallback require the
  owner plane's current capture bit and a current owner prepass; plane-0/pair
  aux validity is not owner-map authority. The owner prepass publishes the
  current frame only after its render call is accepted.
- Receiver F0/material: the material prepass publishes the current frame only
  after its render call is accepted; binding, source-map material input and
  terminal-fallback F0 require that current material frame.
- Coverage-only planar depth: the terminal fallback requires a current-frame
  successful coverage-pass write, not merely an allocated texture.
- Glass interface record: the record frame is current only when the pre-glass
  copy and every refractive model draw in the record pass are accepted.
- SSR: current accepted march (`drewThisFrame` plus the current `mapFrame`
  stamp) and current Hi-Z at the expected size. The HDR resolve stamps
  `resolveFrame` only after the accepted composite; evidence and inspectors
  never publish a retained or cleared map/scene.
- Probes: current generation and a complete six-face bake whose callbacks
  report model-draw acceptance.
- Dynamic cube: current write flag and a successful face set; model-return
  rejection in a callback fails the face set, including Lean builds.
- A rejected source contributes zero weight. It never contributes a retained
  color as if it were current.

### 1.7 Color, exposure, fog and filtering (as-built)

The pack resolves in scene-linear HDR and applies the display transform once.
That is the shared target, not yet a uniform guarantee:

- Receiver F0 is opt-in on the direct/SSR paths; the paths are not fully
  unified.
- Planar/aux capture exposure ownership is opt-in; the legacy path can differ.
- Fog is applied at declared stages, not identically on every source.
- Roughness selects a filter level per path; the LOD policy is not identical
  across planar, probe, cube and SSR.
- The dynamic cube's clear/sun policy, the sky LUT and the probe captures are
  not yet radiometrically identical.

These are known limits. A source must not apply its own display exposure,
tonemap, gamma or dither; the receiver applies the response once.

### 1.8 Defaults and capabilities

- Planar and SSR are preset/editor-owned; the engine does not force them on.
- `receiveSSR` defaults true so existing scenes keep their coverage.
- Probes, probe fallback, owner gate, terminal planar fallback, capture
  exposure and F0 response are opt-in.
- The contract and gates are pinned on the GL33 lane. GLES and lean-profile
  behavior is not certified by these gates.
- No default, threshold or preset change is admitted from this document alone.

### 1.9 Observability

- The numeric source map is the production-derived owner report. The SSR
  palette (mode 19) and the numeric map consume the same committed bit; the
  forward palette uses the model-level forward tier.
- Debug off must be byte-identical to the production image.
- Traces such as `REFLECTION_SOURCE`, `PLANAR_BIND`, `PLANAR_CAPTURE` and the
  SSR traces are evidence, not substitutes for a numeric readback.
- SSR debug modes 37/38 expose the secondary hit UV and sampled color for the
  pre-SSR provenance witness.
- SSR debug mode 40 reports the cumulative travel-budget ratio, final bounce
  index / 3 and clamped bounce limit / 3 (A = 1 on active pixels) for the
  bounce-bound and cumulative-distance witness.
- Diagnostics read only current tuples: the planar inspector rejects a failed
  or stale plane, the SSR inspector/visualizer and raw stats/dump require a
  current accepted march, the HDR `ssr` selector requires a current accepted
  resolve, and the cube inspector requires a current accepted cube capture.
- A screenshot alone is not evidence. Gates read linear HDR or native source
  ids, not only tonemapped PNGs.

### 1.10 Gates that pin this contract

| Gate | What it pins |
|---|---|
| `reflection-independence` | SSR-only, planar-only, both and neither remain distinct |
| `planar-capture-check` | per-plane failure, no plane-0 substitution, no cross-receiver change |
| `planar-owner-check` / `planar-owner-gate-check` | exact owner id/confidence and fail-closed admission; a `+1` adjacent-id mutation is rejected (`28,774` changed pixels) |
| `planar-ssr-fallback-check` | committed terminal route and id 8; exact-owner fixture has no same-plane terminal hit, so the mode-2 same-plane mutation is a no-op there and the predicate is pinned by the display-free contract; independent front-face predicate and flipped-predicate control; plane-0 rejection preserves the plane-1->2 route (`71,678/71,678`) and HDR; rejected plane 1 keeps ordinary SSR (`288,755` pixels, mean `0.0829`) exactly equal to `GX_T_DEFER=0` with no ID 8; refractive glass splits a committed ROI (`34,601/37,077`), clears route/ID 8/SSR alpha and fallback HDR inside glass with velocity on or off, and restores ID 8 (`32,174`) on the uncovered plane-1->2 ROI when glass is removed |
| `reflection-source-map` / `reflection-source-debug` | numeric source ids `0–8`, committed-route publication, palette parity and beauty identity |
| `ssr-prebloom-check` | linear HDR resolve before bloom |
| `ssr-hiz-route` | current-frame Hi-Z build/march/composite admission; the default reduction matches an independent CPU min oracle at even/odd extents; skipped or rejected marches are not inspectable (`1/0`); composite acceptance is traced after submission with batch/error validation, forced ADD/restoration is verified with same-factor and distinct-alpha inherited states, accepted resolved HDR bytes/source match the frame-30 composite target, rejected composite arms refuse HDR dumps (`HDRDUMP_REJECT`) and compare final canvas (`postfx`) output (drop differs on RGB; error/pending match base; setup/batch match drop); rejected-evidence witness warms 19, skips Hi-Z 20, rejects march 21 and recovers 22: raw stats and frame-addressed map dumps are enabled throughout the run (accepted warm-up frames 2–18 also emit them), while within the four-frame observation window raw stats/files, HDR `ssr` selector dumps/sources and `GX_RT_VIEW=ssr` dumps are accepted only on 19/22 and absent on 20/21, rejected frames log `HDRDUMP_REJECT` and `SSR_MAP_STATS_REJECT`, accepted HDR matches a clean control run byte-for-byte whose view-shake frames differ, the single-frame selector rejects frame 20 without provenance, rejected map/scene targets are pinned by readback-verified magenta clears with restored state, and RT view dumps match raw map payloads for frames 19/22; early single/multi selector requests reject stale frames without writing the missed path, the no-frame-hook control dumps the first rendering frame, and atomic dump write failures preserve symlink destinations; showcase debug view 4 draws the current SSR map and suppresses stale/rejected maps |
| `ssr-probe-fallback-check` | receiver-local probe selection and fallback |
| `reflection-alignment` | plane, mirror VP, UV and ownership alignment |
| `mirror-check` | tagged pair response/decay/repeat, current-pair odd-resize consumer validation, and A view→B slab→histA / B view→A slab→histB correspondence with a swapped-mapping control |
| `planar-capture-check` (diagnostic) | per-plane rejection does not alias plane 0; a rejected floor keeps SSR on the resolved target (`118,876` vs `28,276`) while a valid floor is `129,828/129,828`; the planar inspector publishes a valid current capture and rejects a failed one (`1/0`) |
| `reflection-limit-check` (diagnostic) | per-plane composition: every active plane's native capture contains the non-planar blue object and excludes the planar red/green walls; plane 0's control includes the red wall when non-planar; frame-local depth bindings; a plane-1-only exclusion mutation fails (`44,633` green pixels); with volume fog, plane 0 changes under the planar-fog skip hook (`0.007709` mean, `26,808` pixels) while plane 1 is byte-identical; plane 0/1 blue ROIs are pinned at `(430.9,257.3)`/`(78.9,258.5)` with a 100 px minimum extent |
| `reflection-ssr-supplement-check` (diagnostic) | SSR supplement of a planar reflection on visible content: a green object behind the camera appears in the native SSR map only with planar + object (`206` green, `206` with alpha > `0.01`, `205/206` matching the pre-SSR wall color at accepted geometry hit UVs in the wall ROI; controls `0/0`, bounce-0 `207`, rejected march not inspectable) |
| `reflection-secondary-march-check` (diagnostic) | secondary march exists only at bounce 1 (`35,594` vs `0`), contributes visible radiance (`15,996` changed pixels, mean `0.0840`), samples pre-SSR color at `13,366/13,368` comparable hits (median `0.00037` vs `0.61` for resolved SSR), and does not reconstruct an off-screen marker (red `1,358` vs `0`) |
| `reflection-ssr-defer-check` (diagnostic) | a vertical mirror defers SSR with aux off/on (`0.0000` wall alpha), a non-planar sphere keeps SSR (`0.7887`), a rejected capture keeps SSR (`0.7931`), the next frame recovers (`0.0000`), resolved HDR matches the SSR-off reference (`0.0000` vs `0.6576`), a non-owner slab `0.05` from the mirror plane keeps ordinary SSR unchanged (`307,073` pixels, mean `0.5050`) against `GX_T_DEFER=0` and fallback-off controls, curved owner alpha `0.5` keeps authored SSR (`2,902` confidence-qualified owner pixels, `2,881` SSR pixels, mean `0.6407`) equal to `GX_T_DEFER=0`, a curved `receiveSSR=0` planar opt-out with fallback enabled leaks zero SSR (`2,902` owner pixels), an authored curved `receiveSSR=1` receiver with fallback enabled and no curved-origin opt-in commits zero routes, and explicit curved-origin fallback splits `865` committed / `2,037` uncommitted marker pixels with zero SSR on the uncommitted set |
| `reflection-pair-mixed-check` (diagnostic) | a tagged A/B pair binds its history and captures exclusively; adding an unrelated ordinary planar receiver warns once, disables the pair, captures all three planes regularly and binds no pair history; a rejected plane-0 capture fails closed while planes 1/2 keep regular captures and no pair history binds; an incomplete odd-resize pair supplies no SSR aux (`planes=0 enabled=0 valid=0`) |
| `reflection-suite` / `reflect-check` | isolated fidelity rows |
| `reflection-f0-identity` / `ssr-reflection-f0` | receiver-response parity and sign controls |
| `offscreen-reflection` | dynamic cube vs SSR off-screen witness |
| `water-check` / water reflection gates | object-cube reflection parity, SSR miss/self-hit transparency (alpha <= 1e-6, miss RGB <= 1e-5 and pre/post RGB HDR within 1e-5; exact zero observed in the fixture), empty calm/displaced-water zero-hit controls, low-profile/shoreline prop ROI hits and clean controls, and water SSR/sky freshness |

Known gate gaps: multi-plane **color** composition, per-pixel source-map truth
for forward ids, exposure/fog identity across all sources, planar RT
minification, overflow/pair edge cases, and a general off-screen
second-surface reconstruction (not implemented). The 2026-12-12 Astra
reflection audit's default Hi-Z footprint (GX-I130), source/planar role split,
tagged-pair forward SSR ownership and mirror-history scene invalidation are
fixed and witnessed by `ssr-hiz-route-check`, `reflection-source-roles-check`,
`ssr-aux-pair-check` and `mirror-scene-swap-check`; the last requires a clear
and no red-marker carryover into the new green scene. The mixed-pair fallback
also has a rejected-capture arm: plane 0 fails closed while planes 1/2 keep
regular captures and no pair history binds. A separate 2026-12-12
SSR/planar/curved audit records five open P1 ownership/admission gaps
(planar-defer proximity, GLB BLEND exclusion, rejected planar writes, pair
feedback and secondary-direction reconstruction); see
[the audit](ssr_planar_curved_audit_2026-12-12.md). The SSR supplement is witnessed by
`reflection-ssr-supplement-check`; the secondary march, pre-SSR provenance and
off-screen-marker negative control are witnessed by
`reflection-secondary-march-check`.

The December 2026 audit's code-level findings are fixed for source-map id 8
publication/palette parity, pair B capture validation, retained dynamic-cube
color, rejected-plane SSR suppression and refractive/transparent planar
admission. See [reflection hardening audit](reflection_hardening_audit_2026-12.md).
The later reflection audit keeps the default Hi-Z correctness and
mirror-history scene-boundary items open; equivalence to the legacy Hi-Z path
is not a correctness proof.

`reflection-limit-check` is **diagnostic-tier**: it is a focused witness for
the limit above, runs through its Make target, and is intentionally outside
the 32-gate admission and 212-gate release plans. Promoting it requires a plan
count update and fresh release receipts.

### 1.11 Hard limits (as-built)

These are deliberate limits, not bugs to rediscover. An audit must treat them
as contract unless a change explicitly updates this table.

| Limit | As-built behavior | Status / evidence |
|---|---|---|
| Planar capture depth | **One planar color capture per receiver plane.** A planar receiver reflects the captured scene; another planar receiver is not in that regular color capture, so the regular planar path cannot show a planar-in-planar reflection. Tagged `mirrorPair` counterparts use their own A/B history instead. | Settled planar-capture beta limit; `reflection-limit-check` proves per active plane that the non-planar object is captured, the planar walls are not (red/green `0/0/0`), and the planar-off control includes the red wall (36,554 red); a plane-1-only exclusion mutation fails with 44,633 green pixels. `GX_PLANAR_BOUNCES=2` is an opt-in bounded extra bounce, not general recursion. **This is not a pack-wide reflection-depth bound:** SSR can hit a planar receiver whose forward color already contains its planar reflection. |
| SSR / combined depth | One primary SSR hit plus up to three extra bounces (`maxBounces` clamped 0..3, default 1) supplement the base source within the cumulative `maxDistance` budget (clamped 1..200). All sample pre-SSR scene color; there is no SSR→SSR feedback or temporal chain. The sampled color may already contain a forward planar reflection. | `reflection-ssr-supplement-check` proves the primary supplement (206 green vs 0/0 controls); `reflection-secondary-march-check` proves the secondary march, pre-SSR provenance and the off-screen-marker control; `ssr-hiz-route` covers bounce bounds and cumulative distance. |
| Off-screen second bounce | Not available. Probes, cube and sky are one-bounce, and SSR is screen-space. | By design; a second bounce behind the camera or outside the view is not reconstructed. |
| Planar plane count | Up to 6 unique planes (`GFX_PLANAR_MAX`). | `planar-capture-check`; overflow is logged, not fully specified. |
| Planar color contents | Sky and non-planar models. All planar receivers, `reflectionSource` models and `excludeFromPlanarCapture` models are excluded. | `draw.c` fill policy; a closed mirror room reflects only sky/non-planar content. |
| Planar filtering | No explicit mip-chain contract; linear minification. | Planar RT loader; high-frequency content can alias. |
| Mirror recursion | No general recursion. Untagged planar captures exclude planar receivers. The tagged `mirrorPair` A/B path is the only supported mutual case and uses decaying history; two facing mirrors can look recursive over frames within that bound. SSR has a primary hit plus an optional secondary march and no temporal chain, so it can supplement but not recurse. | `mirror-check`, `ssr-aux-pair-check`, pair-history gates. |
| Probe count and resolution | Up to 4 probes, 128², baked after settle, one per frame, static after bake; moving lights/models do not invalidate. | `probe-check`; opt-in. |
| Probe crossfade | Nearest two, capped 0.5 weight; probe B cannot win a forward `>0.5` label. | Source-map limit. |
| Dynamic cube | One origin, six faces; excludes planar/reflective sources; no recursion. The material cube override is draw-local; a skipped/failed write restores the authored cube instead of retaining the previous capture. | `offscreen-reflection`, six-face audit, `dynamic-origin-check` material trace. |
| SSR depth | One primary screen-space hit plus up to three extra bounces (`maxBounces` clamped 0..3, default 1, pre-SSR; cumulative `maxDistance` budget); no temporal reflection history; roughness > 0.85 and missing depth produce no overlay. | `reflect-check`, SSR lanes; `reflection-secondary-march-check` covers the secondary-only, pre-SSR provenance and off-screen-marker controls; `ssr-hiz-route` covers bounce bounds and cumulative distance. |
| SSR resolution | Map divisor 1/2/4; default 1 unless the preset selects otherwise. | `ssr-prebloom`, source map. |
| Terminal fallback | Opt-in, one front-facing terminal hit on a different eligible plane; exact owner-texel ids and the origin/hit capture-mask bits are required, owner-plane 0/pair aux is not a veto, and a rejected owner keeps ordinary SSR. Defer never uses plane proximity in map modes; the planar `3.0` alpha marker is distinct from generic/glass `2.0`. Same-plane/self hits and back-face terminal hits are rejected by an independent predicate. | `planar-ssr-fallback-check`; source id 8 is published from the current committed bit when the source map is enabled. |
| Water | One dedicated receiver; the previous LUT may be accepted by its own contract. | Water reflection/freshness gates. |
| Transparent/refractive | Forward-owned; not SSR/planar receivers or planar sources; not recursively reflected. The shared `gfx_glass_post_capture` predicate gates SSR, planar reception and planar source admission. | `glass-refraction-check`, `reflection-limit-check` (refractive sphere remains `plane=-1/active=0`), GX-I052/GX-I084 gates. |
| Source-map forward ids | Model-level; a planar label can coexist with zero per-pixel contribution. | Debt audit; per-pixel truth is a hardening item. |
| Color/exposure/fog | Not yet identical across all sources. | Known mismatch list in §1.7. |
| Hardware RT/BVH/temporal | Not implemented and not claimed. | Out of scope in §1.2. |

### 1.12 Change rule

Any new source, mode, capture-inclusion rule or fallback must:

1. update the tables in §1.3–§1.6,
2. add or update a gate with a positive, negative and stale/rejected control,
3. keep debug-off byte-identical,
4. pass admission before becoming default-on.

A proposed section is not authorization to implement or promote it.

## 2. Technique record [non-normative]

The sections below record techniques, historical design and evidence. They do
not override §1. Where they conflict with §1, §1 is the as-built contract.

## 3. Techniques

| Technique | Path | Surfaces | Fidelity (yaw45, diag cube) |
|---|---|---|---|
| **Planar RT** | `draw.c` planar pass → `reflection.planar.wrapper.rt` → `standard.frag` planar branch | Flat mirror surfaces (`params.planarReflection`) | **54.69% (A)** |
| **Non-planar analytic** | per-fragment local plane → global mirror-plane intersect → planar RT (`standard.frag` non-planar branch) | Curved mirrors (`planarReflection && nonPlanarReflection`, model.c:802) | **A (suite-gated)** — `reflect_suite.py` nonplanar row: two-component oracle (`probe_nonplanar_verify.py`) on the yaw-only fixture scores planar-RT floor-bounce 0.702 (gate 0.30) + cubemap-fallback direct image 0.678 (gate 0.50) |
| **SSR** | Hi-Z ray march (`ssr.*`) → composite | Model receivers (`params.receiveSSR`, default on); dedicated water receiver | 44.86–57.25% across the current three-angle gate |
| **Probe grid** | 4×128² baked probes, nearest + second-nearest distance crossfade on shared cubemap slots, box projection unmodified | Direct env, planar fallback, SSR env (`GX_PROBE_GRID=1`, opt-in; `GX_PROBE_BLEND=0` disables crossfade) | bisector fixture live; full-scene fidelity unchanged |
| **Dynamic cubemap** | `gX_Cubemap_RenderEx`, 6 faces/frame | IBL fallback + SSR env fallback + direct samplers | direct A/B + face audit (A) |
| **IBL** | BRDF LUT + irradiance + prefilter | All PBR when `ENABLE_ENV_AMBIENT` and maps generated | live procedural-sky refresh |

## Reflection source hierarchy (proposed 2026-11-24) [HISTORICAL]

<!-- //ai: GX-I155 design record; no renderer behavior or default changed. -->

Status: **historical proposal.** This section names the intended source order
and ownership contract; it is not an implementation or a fidelity claim. The
implemented slices below (source map, probe fallback, terminal planar fallback)
and the as-built contract in §1 take precedence where they differ.

The hierarchy answers one question: which source owns a reflection pixel when
SSR cannot see the hit? It is a source pyramid, not another screen-space
effect.

| Priority | Source | Owns | Missing-data role |
|---|---|---|---|
| 0 | Exact planar capture | Tagged planar receivers | Exact mirror; SSR suppressed there |
| 1 | SSR current hit | Non-planar receivers | Near-field parallax and contact reflections |
| 2 | Local probe A/B | SSR miss, off-screen or out-of-frustum | Behind-camera and off-plane geometry |
| 3 | Dynamic cubemap | No valid local probe | One-origin world fallback |
| 4 | Sky LUT / IBL | No local capture | Infinite environment |

Probe A/B blending is the only intra-tier blend. Outside that pair, one source
owns the pixel; SSR and probe radiance are blended by confidence, never added.

### Miss taxonomy

- **OFFSCREEN** — the ray leaves the view. Sample the probe along the exit
  direction, not the screen-edge color.
- **BACKFACE / THICKNESS** — the crossing is not a reliable surface. Use the
  probe or IBL; never reuse the front surface.
- **STEP_BUDGET** — the march exhausted its budget. Use the probe.
- **ROUGH** — do not trace a rough reflection. Use the prefiltered probe/IBL
  level and keep SSR for low roughness.
- **NO_DEPTH** — use IBL.

### Ownership and freshness invariants

1. Planar exact wins on a tagged plane; SSR is suppressed there (GX-I081).
2. SSR fallback selects probes by **receiver**, not by camera.
3. Probe lookup uses the exit direction and exact ray/AABB box projection; an
   outside-box origin falls back to the unprojected direction.
4. Two-nearest probes crossfade with a declared weight, not a hard switch.
5. Every source has a freshness token; a stale source yields to the next tier.
6. Refractive and alpha-blended surfaces stay on the forward path (GX-I084).
7. A debug view reports source id, miss reason and confidence.

### Existing pieces and gaps

`GX_PROBE_GRID` already bakes four 128² probes and crossfades the nearest two
for direct env, planar fallback and SSR env. The gaps are that SSR selects the
probe by camera position, samples it direction-only without box projection,
and the grid remains opt-in/static. The box-projection candidate
(`GX_PROBE_BOX_CORRECT`) is diagnostic and failed unchanged full-image
budgets; it is not a drop-in fix.

### First slice (implemented 2026-11-25)

Opt-in `GX_T_SSR_PROBE_FALLBACK=1` binds up to four baked probes to the SSR
pass. The shader selects the nearest two from the receiver world position,
box-projects the exit ray against the shared probe box, and crossfades them
0.5/0.5 at equal distance. Probes replace the global dynamic-cube/sky fallback
only on misses; the default off path, missing-probe fallback and SSR-off route
stay unchanged. `ssr-probe-fallback-check` measured a legacy-vs-per-pixel SSR
delta of 0.011111, a probe-vs-none delta of 0.050300, a 4.091-mean /
39,466-pixel image change, exact repeat and a forward control; forcing
`probeCount=0` fails the gate. Miss-reason classification, per-pixel production
arbitration, a planar-suppression witness and freshness generations remain
later work.

Proposed gate `ssr-probe-fallback`: an off-screen/behind-camera colored wall
and an irregular metal receiver; SSR-only must show the global environment,
the probe arm the wall in the off-screen mask; require distinct miss masks, no
screen-edge reuse, no A/B seam, exact planar suppression, refresh after a
scene/light change, exact repeat and a freshness mutation control.

Not part of the first slice: hardware ray tracing, a production software BVH,
temporal reflection-history reuse, or a default-on promotion. Those need their
own scope, budget and gates.

### Color identity across sources

<!-- //ai: GX-I156 proposed radiometric identity contract; no defaults changed. -->

Seamless mixing needs two different guarantees:

- **geometric continuity** — the hierarchy picks a source without a visible
  boundary (GX-I155);
- **radiometric identity** — every source returns the same linear radiance for
  the same incoming environment and the same receiver response (GX-I156).

Let `L_src(p, d)` be the scene-linear RGB radiance a source returns for receiver
point `p` and outgoing direction `d`, **before** receiver weighting. Let
`R(p)` be the receiver response (Fresnel/F0, metallic tint, roughness). The
composite is:

```text
reflection(p, d) = R(p) * sum_i w_i * L_i(p, d),   w_i >= 0, sum_i w_i = 1
```

`R` is applied once after source selection. A source must not apply its own
F0/tint, display exposure, tonemap, gamma or dither.

Invariants:

1. For one environment and direction, all source radiances agree in linear RGB
   within a declared filtering tolerance.
2. Every capture uses the same scene-linear state: exposure, sky, sun and fog
   policy, no display transform.
3. The same sky/sun function feeds planar, probe, dynamic-cube and sky-LUT
   paths; the analytic sun disc is added exactly once.
4. Fog/atmosphere is applied once at a declared stage. A source must not return
   already-fogged radiance while another returns unfogged radiance.
5. Roughness selects a filter level, not a tint. Planar, probe, cubemap and SSR
   use the same LOD policy for the same roughness.
6. Source weights are nonnegative and sum to one; a stale or unavailable source
   contributes zero weight, never a retained color.
7. Transparent/refractive surfaces remain forward-owned (GX-I084) and are out
   of the opaque reflection blend.

**Receiver-response slice implemented (2026-11-25).** The F0 path now uses
the camera-facing `N·V` sign, stores premultiplied response/coverage in the SSR
map, and composites with `ONE / ONE_MINUS_SRC_ALPHA`; the F0-off path keeps the
legacy response and composite. `ssr-reflection-f0` requires an SSR-mask beauty
delta (R/G 1.016->1.185, 14.063 mean over 41,453 pixels) and fails when the
sign is reverted. The planar capture exposure slice is also implemented: opt-in
`GX_T_REFLECTION_CAPTURE_EXPOSURE=1` keeps planar geometry/terrain unexposed and
lets the receiver apply exposure once; SSR planar aux compensates with
`captureExposure`. Native HDR ratio: legacy E^2 52.75, capture owner 4.00.
Dynamic/probe captures and the remaining mismatches below are still open.

Known mismatches to resolve before claiming seamlessness:

- explicit cubemap/planar and SSR contributions use scalar Fresnel/reflection
  strength, while PBR IBL uses split-sum `F0 = mix(0.04, albedo, metalness)`;
- planar exposure has a single/double-application question (`mirrorFill` vs
  `standard.frag`);
- SSR HDR resolve and the legacy post-bloom path are not color-order
  equivalent;
- the dynamic cube clears to flat sky and adds an analytic sun disc, while the
  sky LUT/probe captures carry the sky function directly;
- fog and roughness filtering are not applied at the same stage on every path.

Proposed gate `reflection-color-identity`: a uniform-radiance enclosure with a
mirror plane, a rough metal sphere, a curved metal receiver and an off-screen
wall. Isolate planar, SSR, probe, dynamic-cube and sky-LUT arms; read linear
HDR, not tonemapped PNGs. Require per-channel mean/max delta, chromaticity
delta and energy ratio within declared tolerances, a sun-disc-present-once
control, exposure 0.5/2, metallic/F0 sweep, roughness sweep, homogeneous-fog
control and an exact-repeat arm. Boundary pixels must satisfy the same blend
contract as the interiors.

### Reflection source debug map (implemented palette, proposed miss taxonomy)

<!-- //ai: GX-I157 source/reason/confidence palette; GX-I162/GX-I165 implement
     the source-map ids and debug palette. -->

The source ids and debug palette are implemented and gated by
`reflection-source-map` and `reflection-source-debug`. The **miss-reason**
taxonomy below remains proposed; the current map reports source and
confidence, not the full reason set.

A mixed-reflection debug view must answer **which source owns this pixel** and
**why**, using the same arbitration as production. Reimplementing the choice in
a debug shader would let the visualization disagree with the image.

Modes:

| Mode | Output |
| --- | --- |
| `source` | Flat source id: planar, SSR direct, SSR bounce, planar→SSR fallback, probe A, probe B, dynamic cube, sky LUT, IBL |
| `reason` | Flat miss reason: offscreen, backface/thickness, step budget, rough, no depth, no source |
| `confidence` | Grayscale accepted-hit/fallback confidence |
| `weight` | Probe A/B weights, or source contribution weight |
| `seam` | Source-boundary radiance delta / seam heat |

Proposed source palette (final values pinned by the gate and checked for
color-blind separability):

| Source | Color role |
| --- | --- |
| None / unsupported | black |
| Exact planar | blue |
| SSR direct | green |
| SSR bounce | teal |
| Probe A | orange |
| Probe B | amber |
| Dynamic cube | magenta |
| Sky LUT | cyan |
| IBL only | white |
| Stale / rejected | red |

Invariants:

1. The debug map consumes the production source-selection result; it does not
   duplicate the branch logic.
2. Debug colors are constant display-referred values, not lit or exposed scene
   radiance. The debug path bypasses the normal display transform so the
   palette is stable.
3. Debug off is byte-identical to the production image.
4. A stale or unavailable source keeps its own rejected color; it is not
   silently painted as the next tier.
5. The palette and legend live in one contract, including a color-blind
   separability check.
6. A numeric source-id/reason readback exists for gates; a screenshot alone is
   not evidence.

Proposed gate `reflection-source-debug-check`: a fixture with planar, SSR,
probe-only, sky-only and stale-source regions. Capture each mode, assert the
palette per ROI, assert the reason map for an injected miss, require debug-off
identity and exact repeat, and mutate the source selection to prove the map
follows production rather than a stale copy.

### Live procedural-sky IBL


The IBL source is the sky-only procedural cubemap. When the authored sky
atmosphere or sun direction changes, the renderer invalidates the sky cube and
rebuilds the irradiance/prefilter maps; the BRDF LUT is reused. The previous
map pair stays bound while the replacement is generated and is released only
after the swap, so a live edit never falls back to the dummy or dynamic
cubemap for a frame (double-buffered refresh). Each
convolution pass sets its own 2D ortho projection instead of inheriting the
previous 3D camera matrix. A two-frame
settle plus a 12-frame minimum interval keeps slider drags from convolving on
every frame, and a slow cadence still refreshes an animated sun. Software
rasterizers keep the one-time startup capture because the convolution is too
expensive there. `make pbr-check` verifies that a live density change matches
a fresh capture, that the old pair holds across the swap (12-frame burst), and
that disabling the refresh leaves stale IBL.

### Optional SSR shading-normal buffer

Set `GX_SSR_NORMALS=1` to render a full-resolution, rasterized interpolated
shading-normal buffer for the SSR pass. This adds one opaque model pass and
replaces depth-reconstructed normals for covered model pixels, reducing
faceting on curved mirrors. The default remains disabled for GL33 production
behavior; terrain and uncovered pixels continue to use depth reconstruction.
For the colored-model material check, combine it with `--ledrow` and
`GX_T_SSR_NORMALMAP=1`; that opt-in fixture injects the existing brick normal
map into the teapot and colored models. Water is separate and retains its
analytic normal path.

<!-- //ai: optional target precision repair, not a default-on promotion or broader visibility certificate. -->
The optional target uses RGBA16F: packed `0.5` must represent zero normal
components exactly. RGBA8 biased even a flat normal and shifted environment
lookups past an occluder. `scripts/ssr_normal_precision_check.py` verifies native
normal/ray precision and the owned occlusion fixture; `--before-binary` adds
normals-disabled identity against an explicit snapshot. See
[`ssr_coverage_contract.md`](ssr_coverage_contract.md) for evidence and limits.

Default-on evaluation (2026-09-20, verdict: remain opt-in): the corrected
paired capture found that the raw planar-fill path reused the shared standard
shader after the normal pre-pass without clearing `ssrNormalPass`. The final
normal-pass model therefore left the next frame's planar fill emitting encoded
normals instead of lit reflection content. The fill now explicitly resets that
uniform before drawing. With the fix, normal-on planar rows match the normal-off
baseline (53.77 / 55.01 / 55.98%), and the regular SSR rows retain their
baseline grades. The curved non-planar fixture still diverges because the
buffer changes the SSR ray normal on the sphere (planar 0.253, cubemap 0.653,
F versus 0.458 / 0.711, A− off); it is not promoted until that quality tradeoff
is understood. Perf cost remains unmeasurable (~8.3s vs ~8.2s per 180 showcase
frames). The flag stays opt-in.

Historical investigation evidence (before the precision repair): the corrected RenderDoc pair shows a populated RGBA8
normal target with binary coverage, world-normal encoding, and the SSR sampler
bound to the same resource. The planar model/cube region is identical after
the uniform reset; the remaining non-planar difference is in the intended SSR
shading-normal path, not normal-target coverage, orientation, or binding.

The repeatable diagnostic lane is `make ssr-normal-check`. It captures
normals-off/on minimal and planar scenes, validates the `GXNRM1` RGBA8
compatibility conversion (binary alpha coverage, unit-length decode, and bottom-left readback),
and writes decoded normal views, the `GX_SSR_DEBUG=28` disagreement heatmap,
plus `report.json` to
`/tmp/opencode/ssr_normal_check`. The lane is advisory and does not change
`make reflect-check` grades or the production normals-off default. A single
raw target dump can be requested with
`GX_SSR_NORMAL_DUMP=/tmp/opencode/normals.rgba`.

Debug mode 28 renders green for camera-oriented agreement, red for angular
disagreement, and blue for water/uncovered pixels. The comparison orients
each candidate independently before measuring the angle, so a back-face sign
convention cannot masquerade as a full-frame disagreement. The current fixture
reads 99.9% aligned overall, with 0.2% cube-edge and 0.4% sphere-edge
disagreement; this rules out a global normal encoding/orientation failure, but
does not justify graduation because the curved-scene A/B quality tradeoff
remains.

The shared SDF/raster path has a separate attributed reflection fixture:
`make gfx-raymarch-reflection-check` analytically traces a sphere's specular rays
to a visible green cube and removes the cube for the negative control. It tests
accepted hit/color recall, false hits, authored roughness early-outs, and
environment miss routing from two cameras; this is not a promotion of the
shading-normal path above. See `docs/raymarch.md` for the bounded gap traversal
and planar-depth interpolation contract. Debug 32 returns native candidate
world gap, signed view-depth residual, and candidate presence for rejected-hit
triage.

### SSR receiver routing (Beta closure)

`params.receiveSSR` controls whether a model's visible surface can receive the
screen-space reflection overlay. It defaults to true so existing scenes keep
their current coverage. Roughness remains in `[0,1]`; the HDR alpha channel
carries `2.0` for a generic opt-out (including unlit surfaces and the
transparent roughness-repair pass) and `3.0` for a valid forward planar
receiver (`planarReflection` active, `receiveSSR=0`). The opt-in terminal
fallback accepts only the planar `3.0` marker together with the owner map and
current capture bit, so a glass/generic `2.0` pixel cannot reopen fallback;
debug 31 treats both markers as opted out. No additional render target is
required.

This flag is independent of `params.enableReflections`, which controls direct
environment/IBL shading. An SSR-opted-out model still appears in the scene
color/depth used as a reflection source for other receivers. Water remains a
dedicated SSR receiver with its analytic wave normal. `GX_SSR_DEBUG=31` shows
receivers green and opted-out model pixels red; `reflect_suite.py` checks both
classes in the minimal fixture.

For edge experiments only, `GX_SSR_NORMAL_FALLBACK_DEG=N` makes SSR select the
depth-reconstructed candidate when the raster/depth disagreement exceeds `N`
degrees. The default is zero (disabled). The current sweep is not a candidate:
1° worsens the minimal fixture, 5° trades a small planar loss for a small cube
gain, and 10° is effectively unchanged. The hook remains diagnostic and does
not alter production presets.

The same lane captures `GX_SSR_DEBUG=2`, which encodes the active primary
reflection ray for normals-off/on comparison, and correlates its angular delta
with hit-class changes from `GX_SSR_DEBUG=14`. The current fixture reads a
0.764°/0.833° mean delta and a roughly 1° p95, but the rare hit-class-changing
pixels move by 25.642°/22.890° versus 0.752°/0.806° for stable hits. This
points to edge-ray classification sensitivity rather than a global normal
space error. The follow-up A/B isolates the silhouette-jump gate as the active
classifier; see `docs/ssr_edge_ray_2026-09-23.md`.

The lane also captures `GX_SSR_DEBUG=30` for the primary lift-off vector and
`GX_SSR_DEBUG=11` for confirmation, phantom-rejection, and crossing counts.
The start delta mean/p95 is 0.00286/0.00784 in the minimal fixture and
0.00312/0.00784 in the planar fixture; class-changing pixels reach
0.08923/0.07917 versus 0.00285/0.00305 for stable hits. Confirmation remains
effectively unchanged, while phantom/crossing deltas are 0.0302/0.1282
(minimal) and 0.0403/0.1390 (planar), versus 0.0005/0.0001 for stable hits.
The evidence now points specifically at lift-off-induced crossing and phantom
classification, not LOD confirmation.

The controlled lift-off variants use `GX_SSR_NORMAL_LIFTOFF_MODE=1` for the
depth normal only at ray start, `2` to remove the normal-aligned lift, and `3`
for half-strength lift. Mode `4` uses the depth normal only when the normal
disagreement exceeds `GX_SSR_NORMAL_LIFTOFF_DEG`.
They leave the raster normal in the reflection direction and are captured
automatically by `make ssr-normal-check`; mode zero is the production/default
path. The current sweep leaves the minimal score at
55.06% with depth-only lift, while no-lift and half-lift fall to 53.99% and
54.49%. On the curved fixture, depth-only lift changes planar/cube from
0.582/0.693 to 0.587/0.688; no-lift and half-lift are worse. Lift-off is
therefore causal but has no safe universal variant yet. The disagreement-gated
hybrid is also mixed at 0.587/0.686, so further lift heuristics are deferred.

`GX_SSR_NORMAL_ACCEPT_MODE=1` is a separate diagnostic that skips only the
final phantom-hit rejection while leaving ray construction unchanged. It is
used by `make ssr-normal-check` to test the acceptance-side hypothesis; mode
zero remains the production/default path. The relaxed result is identical to
normal-on in both fixtures, ruling out that final gate. A controlled bypass of
the earlier self-plane swallow changes no hit class in the planar fixture;
varying the silhouette-jump threshold changes about 1.8% of classified hits
and improves the curved-reflector cube-zone oracle at yaw 30/45. These remain
opt-in experiments pending near-contact/ghost-ring validation; production
values remain `maxDepthDelta=0.6` and distance scale `0.5`. Reproduce with
`GX_T_MAXDEPTH`, `GX_T_MAXDEPTH_SCALE`, and `GX_SSR_SELFPLANE_REJECT`; details
and multi-angle numbers are in the audit report.

<!-- //ai: GX-I364 — primary opaque SSR hit admission and isolation witnesses. -->
### Primary opaque hit admission (GX-I364)

Ordinary primary opaque non-hybrid SSR hits now validate geometry before
sampling, without changing the serialized SSR defaults. A candidate must keep
a real level-zero signed depth bracket on non-empty samples; if the narrowed
bisection bracket loses its sign pair, the march retries from the original
sampled crossing before rejecting the candidate. A signed strict bracket is
further refined with a bounded eight-step level-zero loop until its width fits
a quarter screen-pixel footprint, so close-range/high-resolution intersections
are not rejected solely by the initial refinement width. Missing final
projection or empty/far final depth fails closed rather than accepting a
geometry hit. The world-gap bound is capped by four screen-pixel footprints at
the sampled surface depth (and still by `worldGapThreshold`), and reliable
facing rejects clearly wrong-side hits while leaving unresolved grazing normal
neighborhoods to the gap test. The post-accept silhouette re-snap rechecks the
moved sample against the same ray-gap/footprint limit. For strict primary
marches the self-plane, silhouette-jump and final phantom rejection branches
advance by the current step so the next bracket stays consistent; excluded
water, secondary and hybrid paths keep their previous advancement and
contracts.

Debug mode 39 exposes the per-hit admission record used by the witness:
R = post-resnap final ray-gap / local allowed gap, G = pre-resnap candidate
world-gap / local allowed gap, B = signed candidate view-depth residual, and
A = 1 only when the final sampled depth is valid and the candidate record is
present. Debug 36 remains the final hit UV, sampled view depth and terminal
state record.

`resources/tools/gfx_reflection_lab.json` cleans the fixture data: the torus
`planarReflection` is the boolean `false` (not a rotation array) and the
duplicate coincident flat cylinder is removed. `ssr-hiz-route` adds isolated
teapot admission witnesses at the authored view, +/-35 degree Y rotations, a
moved camera and a close-range camera, plus known lid/knob and spout
self-reflection ROIs on the authored view and a moved-camera sky-bracket guard
ROI. Every accepted geometry hit must carry a valid debug39 record with final
and candidate gap ratios <= 1, a signed residual in the configured depth
tolerance, positive non-far final view depth and a geometry terminal state; the
pose/camera control masks must be distinct, and an isolated convex sphere
remains a zero-geometry-hit negative control. Both arms of the secondary
self-depth beauty A/B are repeated byte-exactly and the delta remains nonzero
at the strict-primary-admission scale.

<!-- //ai: GX-I364 — bounded bounce settings and cumulative travel budget. -->
### Bounce bounds and cumulative distance (GX-I364)

The host clamps all three bounce controls through shared helpers in `ssr.h`:
`maxBounces` to 0..3, `bounceAtten` to 0..1 (NaN/negative direct values become
0, positive infinity becomes 1) and `maxDistance` to 1..200 (NaN/non-positive
direct values become the 1-unit floor, positive infinity becomes 200).
`schema_json_read_f32` rejects non-finite or overflowing JSON numbers before
normalization, so preset loading only reaches the helper with finite parsed
values; the helper's direct-value rules cover runtime, editor, hook and direct
callers. `gX_RendererGFX_SSR_ParseMaxBounces` parses `GX_SSR_BOUNCES` and
`GX_T_BOUNCES` with `strtol` and saturates extreme/overflowing values before
narrowing. Defaults in `load.c` pass the same normalizer, `schema.c` normalizes
loaded presets before runtime use, the editor apply path and reflect panel use
the same clamps, and `draw.c` clamps both runtime fields and hook values before
upload. `showcase.c` applies the same helpers/parser to `GX_T_BOUNCES` and
`GX_T_MAXDIST`. No serialized default or shipped preset value changes.

The shader enforces its own literal loop bound `GX_SSR_MAX_BOUNCE_LIMIT = 3`,
clamps `maxBounces`, clamps `bounceAtten`, and initializes `firstMr` with
`emptyMarchResult` before the primary bounce writes it, so a negative runtime
value cannot skip the loop and leave the result undefined. Each bounce result's
`mr.trav` is clamped to the segment budget before fade/diagnostic use, and
`totalTrav` accumulates that bounded travel. Starting another bounce charges
the `1.5 * curStep` origin lift; the next bounce receives
`max(travelBudget - totalTrav, 0)` and the chain stops before the lift or next
march would exhaust the cumulative `maxDistance` budget. Debug 40 exposes the
cumulative ratio and both bounce indices; debug 41 exposes geometry-hit count,
final bounce index and cumulative ratio for the multi-bounce witness.

`ssr-hiz-route` adds the live bounds witness on the reflection lab fixture and
`--showcase-minimal`: negative preset and `GX_SSR_BOUNCES=-5` controls clamp to
bounce limit 0 and produce a valid initialized debug36 first-hit record
(`17,071` geometry pixels); extreme `maxBounces=999`, `GX_SSR_BOUNCES=4294967295`
and `GX_T_BOUNCES=4294967295` controls saturate at limit 3; a 4-unit cumulative
budget with two extra bounces has `827` multi-bounce geometry-hit pixels versus
`2,749` at a 100-unit budget, with `near_sat=10,471` (after a hit) and
`far_ratio=0.256`; a 2-unit budget leaves `near_three=0` third geometry hits
versus `49` at 100 units; negative `maxDistance` equals an explicit 1-unit control and
`9999` equals the 200-unit ceiling; `bounceAtten=-5` equals `0` and `99` equals
`1` with a nonzero control difference; the showcase hooks clamp
`GX_T_BOUNCES=-5` to limit 0, `4294967295` to limit 3 and `GX_T_MAXDIST=-5` equals an
explicit 1-unit control. A headless preset load/save round-trip serializes
negative controls as `0/0/1`, high controls as `3/1/200`, and leaves the
in-range defaults at `1/0.4/100`. The native contract probe covers negative,
zero, high, overflow, NaN and infinite values for the clamp/parser helpers.
Emitted witness ratios are `negative_ratio=0.230`, `high_ratio=0.256`,
`far_ratio=0.256`, and `showcase_ratio=0.086`, with `near_three=0` and
`far_three=49`.

<!-- //ai: GX-I364 — exact owner-map defer, capture-mask routing and distinct glass/planar markers. -->
### Planar/SSR arbitration (GX-I364)

The SSR owner/fallback authority no longer derives from `planarAuxValid` or
geometry proximity. `draw.c` computes `ownerMapReady` from the current
owner-prepass frame in owner-gate/fallback modes and uploads
`hasPlanarOwner = ssrPlanarDefer && (exactOwnerMode ? ownerMapReady :
planarAuxValid)`. The shader samples only exact owner texels; `planarOwnedAtUv`
requires id/confidence and `gX_PlanarOwnerCaptured(id)` (the per-plane bit in
`planarCaptureMask`). Final defer is map-authoritative, not proximity-based;
missing/stale maps fail closed, and plane-0/pair aux state is not a veto for
other current planes. Fallback-only mode keeps the non-owner slab's SSR map
and HDR exactly equal to the `GX_T_DEFER=0` and fallback-off controls.

`standard.frag` writes `GX_SSR_ALPHA_OPT_OUT=2.0` for generic/unlit/glass
opt-outs (including the transparent roughness-repair pass) and
`GX_SSR_ALPHA_PLANAR=3.0` for a valid planar receiver with
`receiveSSR=0`. `gfx_ssr.frag` accepts only the planar `3.0` marker for the
terminal fallback. A glass overlay therefore leaves `packedRoughness` at the
generic opt-out, emits zero SSR alpha and publishes neither a committed route
nor source id 8; the glass test covers half of a known committed plane-1->2
ROI (`34,601` inside / `37,077` outside of `71,678` pixels, velocity mask
`108,773`), checks exact HDR identity inside glass and significant fallback
HDR outside, and restores `32,174` ID 8 pixels on the uncovered plane-1->2 ROI when
glass is removed. `GX_T_VELOCITY_SKIP_FROM=30` keeps the same zero leak with
velocity disabled; restored velocity/no-glass and velocity-on controls carry
`SSR_VELOCITY: frame=30 admitted=1/0` traces.

The route/mask witnesses reject plane 0 and plane 1 persistently on the
five-plane fixture. With plane 0 rejected (`capture_mask=0x1e`, owner map
ready/current), the plane-1->2 route stays `71,678/71,678` with identical HDR
on those pixels and no plane-0 ID 8. With plane 1 rejected (`0x1d`), its
owner-map pixels remain tagged but receive ordinary SSR (`288,755` pixels with
alpha > 0.01, mean `0.0829`), exactly matching `GX_T_DEFER=0` in both SSR map
and HDR on those pixels, with no plane-1 ID 8. The owner trace reports `ownerMap=1` and the fallback trace reports the
current `capture_mask`, so rejected owner tags cannot silently suppress SSR.
Explicit curved owners carry owner alpha `0.5`; ordinary map-mode defer uses
only flat alpha `1.0`, retaining the curved receiver's authored SSR (the
curved owner control compares defer on/off over `2,902` confidence-qualified
owner pixels with `2,881` SSR pixels, mean `0.6407`, using frame-matched
owner dumps). Marker `3.0` fallback admission also requires flat ownership
unless the explicit curved-origin fallback is enabled, and an admitted
uncommitted marker pixel is suppressed; the curved `receiveSSR=0` opt-out
control with fallback enabled leaks zero SSR over those `2,902` owner pixels.
With `GX_T_CURVED_OWNER_FALLBACK=1`, the terminal route commits `865` pixels
and leaves `2,037` uncommitted marker pixels suppressed (zero SSR alpha),
while the committed subset keeps fallback output. Without that opt-in, an
authored curved `receiveSSR=1` receiver with fallback enabled commits zero
routes. The opt-in curved-origin fallback remains a separate predicate.

## Optional normal/height/parallax material gate

Run `DISPLAY=:1 make material-maps-check` for a live-only A/B gate over the
`--ledrow` fixture. It compares flat materials, the injected brick normal map,
and the existing displacement texture through parallax modes 0 and 2. The
fixture is enabled only by `GX_T_MATERIAL_MAPS=normal|parallax`; production
scenes remain unchanged. `GX_T_PARALLAX_MODE=0|1|2` selects the per-model
quality mode for manual captures.

## Per-surface gating rules (current)

<!-- //ai: auxiliary images do not establish arbitrary off-plane ray visibility. -->
The optional SSR auxiliary view reuses a mirrored plane camera. Its origin
lookup is not a general off-plane intersection: even matching reflection
directions can have different ray origins. The current missing-depth-mask gate
also retains permissive legacy behavior. See
[`ssr_coverage_contract.md`](ssr_coverage_contract.md) for Lean counterexamples,
current routing invariants and a separate, unimplemented optional-camera policy.

- **Planar pass** runs iff ≥1 loaded model has `planarReflection=1`.
- **SSR post-pass** runs when enabled and its shader, target, and Hi-Z chain are
  available, including in scenes with planar surfaces. When a planar surface
  exists, the planar-defer uniform suppresses SSR output only for origins on
  the owned reflection plane; other receivers continue using SSR.
- **SSR receiver** is selected per model by `receiveSSR` (default true). This
  gates reflection origins, not ray-hit sources. Water is handled by its own
  surface test and remains a receiver independently of model flags.
- **Cubemap render** (6 faces) runs only when a consumer exists:
  1. a model with `enableReflections` samples it directly,
  2. the SSR env fallback — but only if the SSR pass will run,
  3. IBL maps are absent (fallback irradiance/prefilter),
  4. **the water pass** samples it for its sky reflection
     (`ENABLE_WATER && loaded`) — a water-only scene with SSR off must
     still render faces or the reflection collapses to black.
  Admitted planar receivers are cubemap consumers too through the projection
  fallback, so a planar-only scene can render faces.
- **Water**: object reflections come from SSR with analytic Gerstner wave
  normals (`isWater` branch in gfx_ssr.frag); the water pass itself paints
  the sky via the dynamic cubemap. Water SSR owns geometry hits only: primary
  misses and primary water-surface self-hits emit transparent black, so the
  additive composite leaves the forward water sky/body untouched instead of
  attenuating it through a nonzero miss alpha. The self-hit admission samples
  the final hit UV and matches the full authored Gerstner displacement,
  ripples and water plane/footprint within a distance-scaled vertical
  tolerance (`0.05 + 0.004 * camera distance`); it applies only to primary
  water rays, with low-profile prop and sloped shoreline witnesses. Water and
  planar reflections coexist: SSR still runs, while plane-origin results defer
  to the forward planar sample.
  Water uses a 12% Fresnel floor at normal incidence so high/face-on views
  keep visible object reflections instead of reading as "no reflection"; the
  water march step is capped at 0.5 u so thin props survive the coarser water
  cadence. A bright procedural sky is not a reflection gate — it can still
  wash out a weak reflection visually. The above-water surface also applies the
  scene fog (`enableFog`, near/far/color), and `standard.frag` evaluates SSAO
  before fog so a fully fogged surface converges to the fog color instead of
  being re-darkened by AO.
- **Planar receivers**: `standard.frag` samples the planar RT in the forward
  pass; the SSR composite defers on-plane origins to that result instead of
  globally disabling SSR for the frame.
- **Planar capture clip**: the full-lit planar fill discards fragments on the
  back side of the mirror plane (`dot(worldPos, n) < d`), so an object crossing
  or behind the plane cannot contribute an opposite-side ghost. The plane uses
  the same authored normal/distance as the receiver. `GX_PLANAR_NO_CLIP=1` is
  the A/B bypass; the debug solid-fill path is not clipped.
- **Non-planar gating**: the non-planar analytic branch fires only when a
  model sets BOTH `planarReflection` and `nonPlanarReflection`
  (model.c:802); the planar RT must exist, so the scene still needs ≥1
  planar surface. `nonPlanarReflection` defaults to false — enabled only
  by the `GX_NONPLANAR_TEST=1` fixture (scene.c), which adds a chrome
  sphere to `--showcase-planar`, and by the editor's curved reflection mode.
  The outgoing local reflection ray, projective `reflMVP` sample, and
  plane-membership gate are aligned with the CPU oracle. The environment
  fallback for an explicit curved receiver uses one ray/AABB exit and the
  corrected outgoing ray, so it no longer draws the legacy component-wise
  box seams along the cardinal axes. The exact fallback binds the producer's
  recorded `dynamicCapturePosition` and the dynamic probe's `skyOnly` flag;
  the flat legacy path keeps its receiver-plane reconstruction. Explicit
  curved receivers also keep the authored SSR tier in multi-plane scenes;
  flat planar receivers still suppress SSR. Flat receivers and the global
  `GX_PROBE_BOX_CORRECT` opt-in are unchanged; `GX_T_CURVED_LEGACY_BOX=1` is
  the gate's legacy-control witness only. `GX_T_PLANAR_WEIGHT_DEBUG=1` is a
  diagnostic readback: R=planar confidence, G=depth valid, B=owner. It is
  default-off and used by the curved weight witness.
  `GX_T_CURVED_NORMAL_WEIGHT=1` is the default-off normal-alignment
  diagnostic; it creates a `weight=9111/57185` split for ownership experiments,
  but a lab beauty A/B changed only 344 ball pixels >2, so it is not a
  production default. The CPU seam witness reports a 1.51° maximum adjacent
  step for the exact lookup versus 50.92° for the legacy box over a 180×360
  direction grid. The GPU HDR direction-encoded arm reports exact p99.9
  5.67° / max 9.48° versus legacy p99.9 85.01° / max 100.76° on an eroded
  alpha-sentinel sphere ROI. The direction field is continuous. The
  independent sky/ground offset control (`sky-ground-band-check`) changes
  the ball ROI by plus 4,067 px/2.942 and minus 4,171 px/6.103, with the
  lower-band peak moving from row 108 to 137/120; the band is content, not
  projection sampling. The opt-in owner map marks explicit curved pixels with
  A=0.5 (flat A=1.0) and plane id/confidence in R/G/B; the gate reports
  `owner_curved=18384`. Default-off `GX_T_CURVED_OWNER_FALLBACK=1` lets the
  terminal fallback accept a curved origin while the hit remains exact
  planar; the gate reports `owner_fallback=3121px/0.0445`. Per-pixel
  arbitration/default remains open.
- **Probe grid** (`GX_PROBE_GRID=1`, `GX_PROBE_SIZE`, `GX_PROBE_REFRESH`):
  opt-in; bake-after-settle (frame≥30 + consumer loaded); feeds direct
  env, planar fallback, and SSR env. One allocated probe bakes per eligible
  draw frame at frame 30 or later, until all allocated probes hold a
  successful six-face capture in the current scene generation; the grid is
  then static. `GX_PROBE_REFRESH=N` re-bakes one probe every N frames,
  round-robin, only while a consumer exists. A successful preset load or a
  built-in `ClearScene` transition invalidates the grid; the next update
  rebakes it. A failed bake clears that probe's readiness and the grid falls
  back to the environment path instead of sampling a partial cube. Moving
  lights or models still does not invalidate the grid by itself. With the grid on, `GX_PROBE_BLEND` defaults on: the nearest
  probe is sampled on the normal material map, the second-nearest on unit 31,
  and its weight falls from 0.5 at the bisector to 0 over a 3m distance gap.
  `GX_PROBE_BLEND=0` restores the MVP-1 nearest-only path.
  `GX_RT_VIEW=probe0-3/cube` inspects.
- **TAA default on** in showcase: retains SSR, hf −30%, edge −36%, fps
  unchanged (11=11). Harnesses pin `GX_T_TAA` explicitly for determinism.
- **Direct cubemap verification**: `reflect_suite.py` runs an isolated A/B on
  `--showcase-minimal` with `GX_CUBEMAP_TEST=1`. This marks the floating cube
  as a direct cubemap consumer while SSR, IBL ambient, and post effects are
  disabled. The gate requires finite, non-black frames plus a mean delta of at
  least `0.20` and at least 5% of the consumer ROI changing by more than 2
  levels. The ROI excludes the HUD and the lower mirror slab.
- **Off-screen witness**: `--showcase-offscreen` and
  `offscreen-reflection-check` place a bright cube entirely behind a fixed
  camera aimed at a mirror sphere. The cubemap arm must show it; the SSR-only
  arm (`GX_T_SSRENV=0`) and a hidden-cube baseline must be exact controls.
  The gate also requires zero colour leakage outside the sphere ROI and an
  exact repeat. `GX_PROBE_BOX_CORRECT=1` is pinned to place the head-on
  witness at the sphere centre.
- **Six-face audit**: with `GX_CUBEMAP_FACE_DEBUG=1`, the cubemap pass writes
  six unique colors and reads back the center of every face. The suite checks
  the expected target/up vectors, `TEXTURE_CUBE_MAP_SEAMLESS`, repeated face
  updates, and a visible response when the reflective cube rotates. This is
  an orientation/attachment/seam-state diagnostic, not production content.

## The x-flip sampler convention (formally verified)

The planar pass renders UNREFLECTED geometry from the MIRRORED camera
(`LookAt(reflect(pos), reflect(tgt), reflect(up))`). gxmath's LookAt
re-orthogonalizes to a right-handed frame whose right axis is the NEGATED
main-camera right axis (`cross((0,-1,0), yflip v) = -cross((0,1,0), v)`).
The RT therefore stores the ideal mirror image **horizontally flipped**;
the floor shader compensates:

```glsl
vec2 suv = vec2(1.0 - gl_FragCoord.x / resolution.x,
                gl_FragCoord.y / resolution.y);
```

Formally proven over exact rationals in gameX `lean/GameXProofs/PlanarReflection.lean`:
x negates, y/z preserve exactly, and clip-w of unreflected X equals clip-w
of R(X) from the main camera (above-plane geometry can never fall behind
the virtual camera).

## Capture screen-space inputs

Mirror and cubemap model draws scope off the main view's Forward+ light grid,
SSAO and contact-shadow map; the main opaque pass restores them. This keeps
capture pixels from indexing the main camera's screen-space resources while
leaving world-space lights and shadows intact. `capture-screen-space-check`
pins the helper trace (`main=0` during capture, `main=1` restore), the main
SSAO delta and the unchanged planar 3D ROI; `GX_T_CAPTURE_SCREEN_SPACE_LEGACY=1`
is the old main-camera-input control.

The capture's initial wrapper texture scope is closed after the clear; the
dedicated geometry FBO selects its draw/read buffers only after binding and is
the FBO named by the geometry scope. `gX_Drawing_BeginTexture`/`EndTexture`
keep a bounded target stack: a nested target (the planar sky) restores the
enclosing FBO, viewport and projection/modelview, while a top-level end keeps
the historical unbind-to-default contract. `planar-scope-check` runs the
buffer audit plus `GX_DRAW_TARGET_TRACE=1` over `--showcase-planar` and
requires zero `frame_scope_leak`, zero target-identity mismatches and a nested
FBO/viewport restore.

Nested planar raw fills own their complete shader state: the tagged pair
counterpart and the bounded-bounce source upload their own strength, clear the
owner gate/map/id, owner/pass/curved/skinning flags, reset the fallback
cubemap/probe and wave state, and the bounce source binds its validated
capture depth instead of inheriting the previous model draw. The diagnostic
`GX_T_PLANAR_RAW_POISON=strength0|strength1|owner|depth|fallback` injects
stale state immediately before a nested raw fill, while
`GX_T_PLANAR_RAW_NO_DEPTH=1` is the depth-off control. `GX_T_PLANAR_RAW_TRACE=1`
reads back the actual uniforms and bound depth/cubemap textures after each
draw upload and emits the frame's indexed capture-depth table;
`gfx-planar-material-check` parses every frame-300 record strictly, rejects
missing uniform locations, requires pair/bounce scene invariance to all
poisons, correlates each bounce source plane/capture id with the indexed
first-bounce depth texture and size, and requires visible pair-history and
bounce/depth positive controls in the same crop.

<!-- [ai: idea=GX-I364] SSR composite acceptance and blend restore contract. -->
The SSR composite validates its target, source map and batch draw acceptance
(`gX_Batch_LastFlushAccepted` plus strict draw rejects/GL error) before
recording acceptance (`SSR_COMP: frame=... accepted=... draw=...`), forces
`GL_FUNC_ADD/FUNC_ADD` equations even when the inherited blend factors match,
and restores the exact enabled/factor/equation state (`SSR_COMP_BLEND`).
`GX_T_SSR_COMP_DRAW_REJECT_FRAME` drops only that frame's composite draw,
`GX_T_SSR_COMP_BATCH_REJECT_FRAME` rejects only the batch submission with no
GL error, `GX_T_SSR_COMP_SETUP_ERROR_FRAME` injects a setup error before
submission, `GX_T_SSR_COMP_PENDING_ERROR_FRAME` injects a pending GL error
that non-strict validation drains before submission (`GX_VALIDATE=1`),
`GX_T_SSR_COMP_ERROR_FRAME` injects a post-submission GL error,
and `GX_T_SSR_COMP_BLEND_SEED` injects a same-factor
reverse-subtract/subtract state before the save. `HDRDUMP_SOURCE` records the
actual dump source and texture id; `ssr-hiz-route` requires the resolved SSR
source/target match and byte-identical resolved HDR bytes for the seeded and
inherited `GX_T_BLEND_INHERIT=1` accepted arms. Rejected composite arms refuse
HDR dumps (`HDRDUMP_REJECT` with no path/source) and compare final-canvas
`GX_T_POSTFX_DUMP` bytes: post-submission-error and pending-error match the
accepted base canvas, setup-error and batch-reject match the dropped-draw
canvas, and the dropped draw differs from base on RGB. The gate also checks
complete success tuples for positive frames, rejection/error tuples and
trace/pending counts for drop/batch/setup/post-error/pending arms
(`draw=0/0/0/1/1 accepted=0 glerr=0/0/1282/1282/0 pending=0/0/0/0/1`), and
exact restoration of distinct alpha factors and equations.

<!-- [ai: idea=GX-I364] rejected SSR evidence routes fail closed. -->
Rejected SSR targets are never published as evidence. `gX_RendererGFX_SSR_MapCurrent`
requires an accepted current march (`drewThisFrame` plus `mapFrame`) and
`gX_RendererGFX_SSR_ResolveCurrent` requires a current accepted HDR resolve
(`resolveFrame`). `SSR_MAP_STATS` and `GX_T_SSR_MAP_DUMP` read/write only the
accepted current map; the dump path supports a `{frame}` placeholder for
frame-addressed files, and rejected frames emit `SSR_MAP_STATS_REJECT`
without reading back or writing a map. `GX_HDRDUMP_RT=ssr` validates the
current resolve in both single-frame and comma-separated multi-frame dumps,
logging `HDRDUMP_REJECT` instead of falling back to another target.
Explicit `GX_HDRDUMP_RT=ssr` requests use exact-frame scheduling: an
unavailable or already-passed target frame logs `HDRDUMP_REJECT`
(`stale-frame` when passed) and never dumps later data into an earlier
path, while a no-frame-hook request captures the first rendering frame and
non-SSR selector scheduling is unchanged. Raw/HDR dumps use
`gX_Platform_WriteFileAtomic` (private temporary file + rename): success and
provenance markers require a complete write/flush/close/replace
(`SSR_MAP_DUMP_FAIL`/`HDRDUMP write failed` on failure), existing non-regular
destinations (symlink/special/directory) are rejected before writing so they
are preserved on success and failure, failed writes leave the supplied
destination untouched, and oversized raw readbacks are rejected before the
32-bit allocation. `GX_RT_VIEW=ssr` requires the current map; generic
`GX_RT_VIEW=planar` uses the validated per-plane capture lookup;
`GX_RT_VIEW=cube` requires the current `cubeUpdatedThisFrame` write.
Showcase debug view 4 uses the current
SSR map predicate and view 8 uses the validated plane-0 capture; unavailable
views suppress the overlay draw (and their live witnesses compare the lower
canvas against the same view-0 baseline, so a retained map or capture cannot
pass through HUD text differences). `GX_T_SSR_MAP_POISON_REJECT_FRAME` clears
a rejected map to magenta, restores inherited clear/scissor state and verifies
the cleared pixel through a readback (`SSR_MAP_POISON ... ok=1 ... restored=1`);
`GX_T_SCENE_COPY_SEED=ssr|scene` clears its scratch with the same state
restoration and readback (`SCENE_COPY_SEED_CHECK ... ok=1 ... restored=1`).
Scene copy publishes its current seed only after actual batch submission,
strict draw rejects and validation pending errors are clean
(`GX_T_SCENE_COPY_BATCH_REJECT` and `GX_T_SCENE_COPY_BATCH_REJECT_FRAME`
inject batch rejection). The SSR march drains inherited GL errors before
setup, checks setup errors and pending validation errors before stamping
`mapFrame` (`GX_T_SSR_MARCH_SETUP_ERROR_FRAME`,
`GX_T_SSR_MARCH_PENDING_ERROR_FRAME`), and the `ssr-hiz-route`
rejected-evidence witness warms frame 19, skips Hi-Z at frame 20, rejects the
march at frame 21 and recovers at frame 22: raw stats and map dumps are
enabled across the run (accepted warm-up frames 2–18 also appear), while
within the four-frame observation window raw stats/files, HDR selector
dumps/sources and `GX_RT_VIEW=ssr` dumps are accepted only on 19/22 and
absent on 20/21; rejected frames instead record `HDRDUMP_REJECT` and
`SSR_MAP_STATS_REJECT`; an early single/multi request for missed frame 1
rejects at frame 2 as `stale-frame` and writes neither the missed path nor a
later frame into it, while the no-frame-hook control dumps the first
rendering frame and a write-failure control preserves symlink destinations
with explicit failure markers. The witness strictly parses the contiguous
build/march interval, pins rejected targets with readback-verified magenta
pixels, checks each frame's seed check, calibrates clean-control magenta
contamination independently, compares accepted frame 19/22 HDR byte-for-byte
with
a clean control run whose deterministic view-shake frames differ, checks
single-frame HDR rejection without contradictory provenance, and matches RT
view dumps with raw map payloads for frames 19/22. `dynamic-origin-check` adds
the cube inspector warm-skip control with capture traces proving a pre-skip
capture and no post-skip capture.

Owner ids are integer labels: the beauty ownership gate and the SSR owner
reader use exact `texelFetch` samples, so a bilinear adjacent-id blend cannot
enter the compare. The `GX_T_PLANAR_OWNER_ID_OFFSET` diagnostic is parsed with
a bounded `strtol` and compiled out of Lean. The SSR shader defines `gl_FragDepth` on every path and
writes the committed marker only for a committed terminal fallback; glass,
sky and debug early returns keep the uncommitted value.

The tagged A/B SSR auxiliary path requires the current committed pair
(`Mirror_Current`) and binds A's own plane coefficients;
`GX_T_SSR_AUX_PAIR_LEGACY=1` keeps the old mixed A-color/B-plane control. An
incomplete pair (one tag missing, duplicate tag, odd resize, skipped half or
write failure) fails closed and supplies no aux/defer from A alone. The optional second bounce now owns a private
sampleable D24 and its consumer binds that depth;
`GX_T_PLANAR_BOUNCE_LEGACY=1` pairs the bounce color with the first-bounce D24
as the control, and the bounce pass no longer overwrites the first-bounce
depth. `ssr-aux-pair-check` pins both the pair tuple and a moved-slab arm:
per-side plane normal/distance, frame continuity and write success clear both
histories, while `GX_T_MIRROR_PAIR_HISTORY_LEGACY=1` keeps the stale image as
the control;
`GX_T_MIRROR_PAIR_MOVE=1` moves slab A at frame 12 for that witness.

## Cubemap/IBL capture state

`gX_GL_State` snapshots `TEXTURE_CUBE_MAP_SEAMLESS` and split draw/read
bindings, restoring split bindings only for caller FBOs. Cubemap
`Render`/`RenderEx` additionally snapshot and restore the RHI
modelview/projection/mode, so the sky-only callback's ortho matrices cannot
escape. The IBL block snapshots before binding its scratch FBO, then restores
the caller FBO, split bindings, viewport, matrices and program before deleting
the scratch FBO. `cubemap-state-check` exercises IBL plus the probe grid and
requires `CUBEMAP_STATE fbo_ok/seamless_ok/rhi_ok=1`, an equal `IBL_STATE`
draw/read pair, and no `GL_STATE_DIFF` for either capture. `rhi-gl33-check`
covers split-FBO and nested-state pop.

## Jitter boundaries

Water DrawTo, SSGI, GTAO and contact consume one `gfx_projection_jittered`
projection, so depth reconstruction and sample reprojection use the same
active `taa.jitter` as the raster scene. Water additionally uses that
projection for its vertex output and inverse VP. `GX_T_WATER_LEGACY_JITTER=1`
and `GX_T_AO_LEGACY_JITTER=1` drop only their own path for the control. The
planar sky is intentionally unjittered because the mirror capture zeros TAA
jitter; the capture rejects a target aspect different from the scene extent.
`jitter-boundary-check` runs a 961x601 TAA frame, requires one shared nonzero
jitter, checks both legacy splits, and requires the planar sky target/render
extent to match.

## Cube capture extents

Point-shadow faces always use the canonical 90° projection that the cube
lookup inverts; an authored `shadowFov` is ignored, and
`GX_T_POINT_SHADOW_FOV_LEGACY=1` keeps it for the control. Owned cubemap FBOs
attach a temporary 2D color before the depth renderbuffer, because a colorless
FBO with no attachment is not complete on GL 3.3. The raymarch face-cubemap API
draws one face-sized ortho quad, overrides `res` to the face extent and keeps
the 90° face camera; `GX_T_RAYMARCH_CUBE_PROBE` samples all six faces after the
host frame. `cube-projection-check` compares current authored 60/90 frames,
the legacy FOV split, and the six populated raymarch faces against the legacy
uniform clear.

## Sky/fog LUT freshness

Equirectangular LUT targets set longitude repeat and latitude clamp so the
seam samples continuously. The sky LUT publishes a texture generation and a
sky-state token (sun/sky/base inputs, not the animated clock); `Sky_LutFresh`
requires the admitted texture and token. Water may use an age-one LUT only
when that token still matches; `GX_T_SKY_LUT_TOKEN_LEGACY=1` keeps the old
age-only acceptance as the control. The fog delta LUT also stores a view token
(render VP/fovy/aspect); freshness requires the current sky token and view
token, so a camera move cannot reuse the previous view's fog. `sky-fog-freshness-check`
edits the sky and moves the camera once, reporting water `lut` -> `cube` ->
`lut` and fog freshness `0` -> `1`, while the legacy token remains stale.

## Dynamic-cube origin ownership

The dynamic cube is captured once from the first eligible receiver plane and
records that world-space origin. Every current-cube consumer uses the recorded
origin; `GX_T_DYNAMIC_LEGACY_ORIGIN=1` keeps the old per-receiver
gameplay-camera reconstruction as the control. A warm-skipped or failed face
set is not a reflection source, so consumers fail closed instead of sampling
stale faces. `dynamic-origin-check` covers fixed translation shake, the
two-plane split, the warm-skip arm and the cube inspector's warm-skip
rejection: a current cube capture renders, while `GX_RT_VIEW=cube` after
`GX_T_CUBEMAP_SKIP_FROM` matches the no-inspector baseline instead of drawing
retained faces, with pre-skip capture and no post-skip capture traces.

## Mirror-RT sky camera

The planar capture draws the procedural sky with the **mirrored** camera.
Models were already mirrored, but the old main-camera sky left the mirror RT
with the main view's sky/ground band, so a planar receiver could show a
sky reflection that disagreed with its mirrored geometry. The main-camera
path is the `GX_T_PLANAR_SKY_LEGACY=1` control. `planar-sky-check` presents
the mirror RT (`GX_PLANAR_VIEW=1`) and measures a bottom-left sky patch:
exact B-G 25.6 versus legacy G-B 48.0.

The diagnostic presents only a validated current plane-0 capture from
`gX_RendererGFX_Planar_GetCapture`, blits that capture's own width/height, and
traces `PLANAR_VIEW` scene/capture/generation/valid/source/dest/fbo/color. A
rejected tuple leaves the composite in place. The gate compares two exact
frames pixelwise (`max=0`), requires the frame-30 trace to be current at
960x600, and runs `GX_T_PLANAR_CAPTURE_FAIL=0` to prove the stale arm is
pixel-identical to the normal composite.

`GX_CAM_ROLL` adds a deterministic view roll without changing the default
orbit. The rolled arm runs 18° at `961x601`: the mirror-RT magenta landmark
projects within 1.97 px of the logged mirror-VP oracle, the composite direct
and reflected-ghost left edges are within 0.14 px of a CPU main-VP reflected-
cube oracle, the sky patch is asymmetric (25.8/62.0 channel spread), and the
plane depth is finite at the odd extent. Both rolled view and scene frames
repeat pixelwise.

## gxmath rotation convention (oracle-critical)

`gX_Matrix_RotateXYZ` stores the Rz·Ry·Rx layout row-major; transforms use
ROW vectors (`p @ M`), so the ACTIVE rotation is the transpose — angles
negate in effect (+30° yaw acts as −30°). Any analytic prediction of model
silhouettes must apply `(Rz @ Ry @ Rx).T`. Isolation captures with
`GX_CUBE_ROT=0|Y|Z` verify conventions against the engine within 1px.

## Verification

```bash
# full fidelity table + gates (needs GPU display)
DISPLAY=:1 make reflect-check

# single capture trace
DISPLAY=:1 env GX_DIAG_CUBE=1 ./build/gX_build --showcase-planar \
    --ai-screenshot-final
python3 scripts/probe_reflect_verify.py --trace <png> --yaw 45 --pitch 25
```

- The oracle uses projection dimensions from the actual capture. The suite
  removes the gitignored `resources/settings.json` for the capture block and
  restores it afterwards, so a user 320x240 console profile cannot silently
  change the reflection resolution, console state or camera. It also preserves
  the engine-sized viewport rather than the smaller default audit window.
  Captures run serially by default: concurrent full-resolution GL contexts
  caused the planar capture to exit 139 on this GPU.
- The non-planar fixture uses the convention-free `GX_CUBE_ROT=Y` orientation.
  The default combined XYZ rotation leaves the analytic cube zone offset from
  the rendered silhouette; the yaw-only fixture scores 0.702/0.678 against the
  unchanged 0.30/0.50 gates. A quantized committed reference at
  `scripts/fixtures/reflection/nonplanar_y45.png` pins the oracle without a
  display; `scripts/test_probe_nonplanar_reference.py` runs in fast/full
  admission.
- Oracle: luminance-aware magenta detection + exact mirrored-hull convex
  zone (`scripts/probe_reflect_verify.py --trace`).
- The current three-angle sweep measures SSR `45.82–58.43%` and planar
  `55.41–57.61%`; these are strict diagnostic-cube hull scores, not a claim
  that every visible reflection pixel must be magenta.
- The suite reports a calibrated A-F grade for every row and uses the worst
  row as its overall grade. Default bands are SSR A/B/C/D at `45/35/25/20`,
  planar at `50/40/35/30`, and water at `95/90/85/80` percent. Cubemap uses
  ROI mean/coverage bands of A `0.60/10%`, B `0.40/8%`, C `0.30/6%`, and D
  `0.20/5%`. The face audit uses A/B/C bands of minimum face count
  `60/20/3`, colored ROI fraction `0.08/0.05/0.02`, and rotation delta
  `6.0/3.0/1.0`. A row below its configured floor, or with missing/invalid/black
  captures, receives F and the suite exits nonzero. The configured floors
  remain planar ≥30%, SSR ≥20% per angle, water ≥80% non-black, and the direct
  cubemap ROI checks above.
- Always pin `DISPLAY=:1` (NVIDIA); `:2` is software and renders no models.

## History note

Two consecutive "engine bugs" (v0.1.34 failure ring, v0.1.35 wedge) were
verification-oracle defects: inflated AABB+margin zones, absolute
thresholds missing dimmed reflections, and the rotation-convention error
above. Rule: before hunting engine bugs in a mismatch, validate the
predictor with zero/single-axis isolation captures.

## Temporal convergence (TAA + oracle jitter)

- TAA source fix (`taa.c`): NULL `compositeTarget` resolves to the canvas,
  not pre-composite `hdrScene` — TAA previously ate SSR output.
- Static-pixel clamp bypass (`gfx_taa_resolve.frag`): still pixels skip the
  neighborhood clamp; churn 11.0→1.31/frame, near the oracle ceiling.
- E7 velocity fix: explicit `layout(location)` 0/4/8/12/16 in
  `gfx_velocity.vert/frag` — the dense linker bases overlapped and smeared
  motion; spin captures now bit-identical run-to-run.
- Oracle jitter (Paper 1): coherent per-frame phase/lobe shift converges in
  ~10 TAA frames. Tested alternatives all lost and were fully reverted:
  fwidth weight (checkerboard), static jitter (grain), hit-LOD, thickness
  min-run, and IGN spatiotemporal noise (E8: lower churn 1.23 but coarser
  residual grain hf 3.55 vs ~2.75; coherent beats incoherent at TAA
  timescales). Rule: single-sample SSR wants temporal coherence, not
  spatial decorrelation.
- Root cause of residual faceting: single-sample march-step quantization at
  grazing silhouettes (inter-bracket jumps bisection cannot fix); step
  0.0625 helps at ~37% cost. Production answer is TAA convergence, not
  finer marching.

## Planar-to-SSR fallback (proposed)

<!-- //ai: GX-I168 — audit before implementation; one terminal screen-space hit. -->
A planar capture excludes planar receivers, so untagged planar-to-planar
reflection is a **single-bounce beta limitation**; the tagged `mirrorPair` A/B
path is the only supported mutual case. The useful fallback is screen-space:
`hdrScene` already contains the other planar receiver's forward-planar color,
so an SSR ray from one planar receiver can hit it. The pass order is safe for
this: reflections run before opaque shading, SSR reads `hdrScene` and writes a
separate map, and scene copy seeds the HDR resolve afterward. Do **not** feed
SSR-resolved or previous-frame color into the march; that would create extra
reflection generations and a feedback surface.

The proposed slice is opt-in (`GX_T_PLANAR_SSR_FALLBACK=1`), not an
`ssrPlanarDefer` toggle. Two independent suppressors must be bypassed only for
qualified origins:

1. The C-side multi-plane rule forces planar models to `receiveSSR=0`
   (`model.c`); forward shading packs the opt-out marker into HDR alpha
   (now `2.0` generic/glass, `3.0` planar receiver) and SSR returns on it.
2. The shader-side `ssrPlanarDefer`/`hasPlanarOwner` conjunction zeroes RGBA on
   plane-hinted pixels, including misses, and the aux-off route leaves the
   plane coefficients and depth state unqualified.

The first implementation must produce **ownership**, not infer it from capture
depth. An untagged planar receiver is omitted from the capture, so a valid wall
depth behind the omitted mirror is not evidence that the planar capture owns
the pixel; clear depth can also accompany legitimate sky. Produce a visible
receiver/plane ID plus planar validity at main-view pixels, sharing the forward
draw's plane selection, projection, sidedness, cutout and depth visibility.
Prove coverage separately: depth-test omitted mirrors in a coverage-only
capture, or conservatively project a validated SSR hit on B into A's capture
and prove B is nearer than the captured surface. Use exact, unmipped ID/
coverage fetches, strict positive-W/in-bounds checks, a declared depth space
and a precision/slope tolerance; publish color, depth/coverage, VP, dimensions
and plane ID as one current-frame/current-storage record. Fail closed on stale
or missing data, never silently substitute plane 0, and keep fallback decisions
and composite at full resolution (the fixture's quarter-res SSR would upsample
owner boundaries).

The composite is one accepted, front-facing terminal hit on a **different**
eligible planar receiver; fetch its current pre-SSR color and do not add a
second marched term. Exact-planar pixels get zero fallback RGB/alpha. For a
hole, use bounded confidence to replace, not add:
`out = (1 - c) * baseline + c * candidate`, with the receiver response applied
once; on the F0 path use camera-facing Schlick and premultiplied
`ONE / ONE_MINUS_SRC_ALPHA`. Do not apply aux `captureExposure` to `hdrScene`
samples, which already carry the main-scene gain. Rejected steps/backfaces/
budget keep the baseline; an explicit off-screen miss may select a fresh
probe→dynamic→sky/IBL source by exit direction, never edge color. The source
map must report the committed route (exact planar, planar→SSR hit, or the actual
lower tier), not a generic `alpha > 0.01` SSR label.

This remains an approximation: B's sampled color is its main-camera view, not
the direction A's reflected ray requires. Gate on the screen-space-reachable
subset and ownership/coverage, not pixel parity with the oracle reference.

**Ownership slice implemented (2026-11-25).** `GX_T_PLANAR_OWNER=1` allocates a
full-res RGBA8 map and an opt-in prepass. R is the authored plane index + 1, G
is on-plane confidence. The prepass draws every opaque model into its own
depth buffer; non-planar models write zero but still occlude, and pair-tagged
receivers are excluded. `planar-owner-check` on `axis_mirrors_ssr.json`
reports five distinct ids (121,765 / 327,154 / 115,569 / 114,651 / 78,797
pixels), on-plane counts equal to each id, a 121,765-pixel drop when one
model's planar flag is disabled, exact beauty identity and exact repeat. Every
captured plane now exposes sampleable D24 depth; the same gate reports five
planes and 32,167 geometry pixels (floor and back wall; the wall/ceiling mirror
views are sky-only). The opt-in coverage-only pass renders the other planar
receivers into a second depth target: the five-plane fixture reports 2,529,887
hole pixels and the single-plane control reports zero. Phase 1 adds a reader for the receiver gate: the owner pass now runs before
opaque, B carries surface-normal alignment, and the opt-in
`GX_T_PLANAR_OWNER_GATE=1` requires the receiver's own plane id plus G*B
confidence for forward planar sampling and SSR defer/aux. A conservative
AABB admission rejects volumetric models unless `nonPlanarReflection` is
explicit; flat receivers remain byte-identical and the curved gate arm equals
its planar-off control, including with SSR on.

Phase 2 adds the validated per-plane tuple: color, sampleable depth,
per-plane extents, VP, writer frame and generation are read through
`gX_RendererGFX_Planar_GetCapture`. An unmatched receiver returns `-1` and
fails closed; pair A/B history and the explicit second bounce keep their
dedicated targets. `planar-capture-check` invalidates one plane and proves
the receiver becomes inactive rather than aliasing plane 0. The per-pixel
terminal screen-space hit, full-res resolve/composite and committed-route
source map remain.

`resources/tools/axis_mirrors_ssr.json` is the five-plane ownership fixture.
Preset/scene loads invalidate the dynamic reflection cubemap and probe grid;
retained probe faces from the previous scene must never appear in a new
mirror. `resources/tools/reflection_systems_lab.json` is the interactive systems lab:
a planar checkerboard floor, Cornell-style planar enclosure, ceiling light
and four coloured mirror balls covering environment, SSR, environment+SSR and
rough SSR. Launch it with `GX_T_REFLECTION_F0=1` to tint the metal reflections;
without F0 the environment highlights dominate and the ball colours are weak.
The editor's curved mode on any ball exercises the exact-box environment
fallback; the old component-wise look is reproducible only with
`GX_T_CURVED_LEGACY_BOX=1`. `resources/tools/axis_mirrors_ssr.json` is the
five-plane fixture:
five planar receivers, SSR on, aux view off, a reflective sphere and an axis
model. The ideal-mirror
oracle reference in `scripts/oracle_preset_reference.py` shows what the planar
captures should contain, including mirror-in-mirror copies; run
`make oracle-preset-reference-check` on a GL4.3 display.

Proposed gate, after ownership lands:

- Arms: planar-only; planar+ordinary SSR with fallback off; fallback on and
  exact repeat; SSR-off and planar-off controls; landmark moved/recolored;
  warm producer skip, odd resize and same-size preset reload; tagged-pair and
  transparent/refractive controls.
- Require zero fallback IDs on exact-planar, wrong-plane, self-hit and rejected
  edge pixels; byte-identical planar-owned HDR; no stale/aliased target
  admission; and a predeclared eroded A-hole ROI with at least 64 pixels of the
  correct A→B IDs and a landmark-correlated linear-RGB delta above 0.01 that is
  absent in the negative arms. With the capture-exposure opt-in, an isolated
  fallback signal should scale near 4× between exposure 0.5 and 2, not 16×.
- Mutations that must fail: restore the multi-plane `receiveSSR` mask; restore
  unconditional `ssrPlanarDefer`; substitute plane-0 depth; ignore the
  generation; clamp edge UVs; permit a same-plane or second hit; use
  straight-alpha blending on premultiplied output.

Implementation order: the ownership map is in place; coverage proof is next,
then the dedicated terminal hit and full-res resolve, then the beauty/source
map gate. No recursive planar claim, off-screen reconstruction, oracle beauty
parity, tagged-pair rewrite or default/preset change.

**Terminal fallback slice implemented (2026-11-26).** The opt-in
`GX_T_PLANAR_SSR_FALLBACK=1` path (with `GX_T_REFLECTION_F0=1`) reads the
full-res owner map at the origin and at the accepted SSR hit, requires a
different plane with a current capture bit on both sides, projects the hit
into the source plane's capture VP, and requires the coverage-only depth to
match the hit depth. The march is forced to full resolution while the fallback
is on, so owner boundaries are not upsampled. Missing owner data, a zero
capture mask, missing coverage, F0-off, planar-off and SSR-off are exact
baseline controls; repeat is exact.
`planar-ssr-fallback-check` on `axis_mirrors_ssr.json` reports
`changed=537,107` pixels, `mean=0.0126`, `max=0.1683`, `route=592,605`,
`zero_owner=0` and `overlap=537,107`; forcing plane 0 coverage changes
`414,586` pixels. The exact-owner fixture has no same-plane terminal hit, so
the mode-2 same-plane mutation changes `0` pixels; the predicate is pinned by
the display-free contract and the route validator rejects same-plane commits.
The landmark recolour arm changes `300,454` route pixels with fallback on vs
`273,274` with it off. The source map labels the committed route as id `8`.
The resize witness alternates 1024x768/641x479 and ends with all five planes
at 641x479 and active; a same-size reload and a preset reload at frame 20 stay
byte-identical. Slice 4 adds the plane-0/plane-1 rejection and glass-marker
witnesses listed in the verification ladder below; remaining mutation arms
and multi-plane selection stay open.

## Known limits

- SSR structural ceiling: far faces absent from screen space (~74%).
- Planar requires flat mirrors; curved surfaces use SSR/cubemap/probes,
  or the non-planar analytic path (`GX_NONPLANAR_TEST`, suite-gated).
- Reflection color mixes at `bias+0.45`; raise for truer mirrors,
  lower for artistic blending (standard.frag planar branch).
- Vision-noted ghost band near contact region and plane scanlines are
  scene lighting/shadow features, not reflection-path defects.
