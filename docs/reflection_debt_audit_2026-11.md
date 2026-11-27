# gX — Reflection-pack debt audit

<!-- //ai: read-only reflection debt audit; remediation not implemented. -->

Date: 2026-11-26. Base: `5079a20`. Method: read-only `openai/gpt-6.2-sol`
audit of the reflection source hierarchy and its implementation. No builds,
gates or proofs were run. The audit is architecture/debt review, not a new
fidelity claim.

## Verdict

**Overall: high debt, concentrated at the planar/SSR ownership boundary. No
P0 established.**

The pack has working producers, bounded modes and useful runtime witnesses.
The main debt is that *a capture exists*, *a model requests planar* and *this
visible pixel owns a valid planar sample* are treated as interchangeable.
Forward shading, SSR defer, the owner prepass and the source visualizer can
disagree at the same pixel.

| Area | Debt | Concentration |
|---|---|---|
| Correctness | High | Curved/off-plane admission, wrong-plane fallback, aux overriding SSR |
| Ownership/state | High | Plane-0 coupling, pair history, unequal freshness checks |
| Gates | Moderate–high | Good isolated A/Bs; weak evidence at ownership transitions |
| Design | High | Independent shading routes, not one source hierarchy |
| Performance | Moderate | Late defer, broad six-face capture, extra depth/storage |
| Docs | Moderate | Historical recipes and proposed invariants mixed with current behavior |

## Implemented routes

These are not one production priority chain. Captures run before opaque;
water/transparency, owner/material diagnostics and SSR inputs follow; SSR
renders into its own map; scene copy and HDR resolve follow. The legacy SSR
composite is post-display.

| Source | Ownership and fallback | Current witness |
|---|---|---|
| **Exact planar** | Mirrored camera captures clipped geometry and terrain; forward `standard.frag` projects through the capture MVP and mixes with probe/cube by `pconf`. Plane 0 gates forward admission and is the default binding if another plane is missing or unmatched. Tagged pairs use separate history. | `reflect-check`, `gfx-planar-material-check`, `reflection-independence-check`, owner diagnostics, `mirror-check` |
| **SSR current hit** | Current pre-resolve scene color mips, depth/Hi-Z and reconstructed normals; optional RGBA16F raster normals use `standard.frag`. Geometry hits sample scene color; sky/exit/overrun reach environment. Roughness >0.85 and missing depth produce no overlay. | `reflect-check`, `ssr-hiz-route-check`, `ssr-prebloom-check`, `ssr-scene-seed-check`, F0/normal lanes |
| **Probe A/B** | Up to four cubes, baked one per frame after frame 30 with a consumer; admitted when all baked, retained or refreshed round-robin. Forward picks around model position; legacy SSR picks around camera. Optional SSR probe fallback selects two at the receiver. | `probe-check`, `ssr-probe-fallback-check` |
| **Dynamic cube** | Six faces plus mips from the camera reflected across the first applicable model plane; capture excludes reflective/planar models to avoid recursion. Forward admits on `cubeReady`; SSR/water/IBL also require a write flag. | `offscreen-reflection-check`, direct-cube A/B, six-face audit, water-sky freshness |
| **Sky LUT / IBL** | SSR inputs produce a directional LUT; SSR requires this frame or uses flat sky. Water accepts the previous LUT. Split-sum IBL is separate forward lighting, not SSR's last sampler. | `pbr-check`, `pbr-night`, water/sky freshness lanes |

`docs/reflection_pack.md` labels the ordered hierarchy as a proposal; its
current section overstates defer accuracy and understates capture triggers.
SSR aux can request capture without a planar receiver; a planar-only scene can
render cubes; ordinary shading can retain IBL under SSR. The x-flipped
screen-UV recipe describes a geometric convention, not today's forward MVP
lookup.

## P1 debt

| Class | Finding | Evidence |
|---|---|---|
| Correctness | `planarReflection` groups a whole model and enables its forward branch. `pconf` fades actual plane distance over 1–25 cm, so nearby off-plane slab sides or a curved patch can get the photo. `nonPlanarReflection` tests the projected intersection without validating the photographed hit. In multi-plane scenes the whole planar-flagged model loses SSR, including curved/off-plane or zero-weight pixels. | `model.c:2492–2547`, `standard.frag:1151–1251,2325` |
| Correctness | `ssrPlanarDefer` scans model flags; `hasPlanarOwner` is a frame-level fill/count, not owner-map membership. `gOnPlane`/`originOnPlane` use distance <0.10 and absolute normal alignment >0.80. An unrelated coplanar/near-plane opaque origin can lose SSR; a receiver with a tilted shading normal can keep it. Aux-off leaves plane coefficients default/retained; the final defer lacks an explicit water exclusion. | `draw.c:3721–3727,4177–4246`, `gfx_ssr.frag:1204–1208,1574–1697` |
| Correctness | A non-water off-plane origin can take the aux path on a miss with depth activity or a wrong-side hit. It samples the reflected origin; only an on-plane aux miss uses closest approach. Positive W, edge fade and occupied D24 are not reflected-ray visibility; missing depth permits sampling. Aux can overwrite a lower-tier result or a classified hit. | `gfx_ssr.frag:1586–1659`; Lean off-plane counterexample |
| Ownership | Unmatched/overflow receivers resolve to plane 0; an unfilled extra silently binds plane 0; a failed plane 0 can suppress valid extras. The owner prepass can publish an ID without a matching fresh capture. | `draw.c:1243–1257,2767–2773`, `model.c:2288–2300,2789–2815` |
| Ownership | Static attachment caches, global plane-0 depth and shared extent fields for per-plane depth arrays. On resize a writer can update the shared extent before later slots check their older storage. `cubemap.c` returns no success/face mask; draw still publishes fresh/baked, and direct consumers can read retained faces on a deliberate producer skip. | `draw.c:1880–2047`, `cubemap.c:164–241`, `draw.c:2944–3035` |
| Gates | Owner histogram/identity gates certify a diagnostic writer, not per-pixel arbitration. The source map calls any confidence >0.01 "SSR", including environment/aux; forward IDs are model-level, including planar when its contribution is zero. Probe B cannot win the forward >0.5 label with its capped weight. | `planar_owner_check.py:193–263`, `gfx_reflection_source.frag:15–21`, `model.c:2747–2762` |
| Design/color | Legacy planar geometry can apply exposure twice; opt-in fixes planar geometry/terrain and compensates aux, not all sources. Plane-0-only volume fog and an env-map sun term on the legacy probe binding prevent radiometric identity. | `draw.c:1448–1457,2781–2800,3897–3926`, `gfx_ssr.frag:277–288` |

**Source is not receiver.** The authored `reflectionSource` can nominate a
capture plane without receiving its image; `receiveSSR=0` only opts out as an
SSR origin. A curved object visible in a mirror is correct. Painting the
object itself from that photo is suspect unless it is the explicit analytic
approximation (`GX_NONPLANAR_TEST`). `GX_T_PLANAR_OWNER` records R=plane+1 and
G=actual-position confidence, behind private opaque depth and alpha test; pair
receivers get no ID. It does not test projection/coverage or feed defer; its
confidence is neither `pconf` nor the SSR plane heuristic.

## Multi-plane and tagged pairs

- Six planes by default; `GX_PLANAR_MAX` can lower the cap. Heap-order first
  match groups normals with dot >0.9995 and distances within 0.002. Same-facing
  coplanar duplicates share a capture; opposite normals are distinct sided
  planes. The explicit aux source gets slot 0 before receivers. Overflow is
  logged, but aliasing to 0 is not safe ownership; overflow dedup tracks only
  16 entries.
- Plane-follow rotates the normal and translates distance, then normalizes
  both; it is not general scale/deformation tracking
  (`reflection_plane.h:64–83`).
- Pair A/B checks exactly one loaded tagged receiver per side in the capture
  writer. A uses the legacy RT, B a separate fresh RT; each reads counterpart
  history, then commits decayed copies. `Mirror_Active` checks existence, not
  uniqueness or per-side write success. History clear keys on camera/size/
  exposure, not plane transform/identity; history MVP accessors share mutable
  capture MVPs. Pair capture leaves `planarCount=0` yet can bind aux: B
  overwrites shared coefficients while aux binds A color/depth/VP.
- Settled limit: untagged first-bounce capture omits planar receivers.
  `GX_PLANAR_BOUNCES=2` is a bounded experimental extra capture, not general
  mirror recursion or the terminal SSR fallback.

## Gates

Source pins catch wiring drift; coverage correspondence has mutation and
comment negatives. `test_ssr_gap_check.py` tests fixture/oracle math and
rejects synthetic occlusion/zero diagnostics; the opt-in live gap check
validates a flat receiver with aux off. The Lean coverage/ray modules prove
conditional routing and exact parallax, not texture readiness or GPU
visibility.

Runtime witnesses are useful but narrow: independence tests effect
separation; aux-plane tests single/multi image deltas, not correct origins;
planar-owner tests five IDs, repeat, flag drop, single-plane zero holes and
unchanged HDR, not a reader or spatial validity. Its hole count uses a fixed
device-depth epsilon. Probe fallback has no-probe/repeat controls; F0/source/
exposure have recorded mutations. Exposure tests forward geometry scaling, not
aux, pair or terrain ownership. The optional GL4.3 preset oracle tests
ideal-mirror visibility with bounce/move/flag controls, not raster parity.
`planar-owner-check` and the preset oracle have Make targets but no manifest
entries. Wrong defer or wrong-plane fallback can pass these aggregate/
identity tests.

## Remediation order

1. **GX-I168 + GX-I167:** Pin native owner ID, coverage and actual SSR output
   in separate eroded ROIs: flat mirror, thick edge, curved flagged/unflagged
   receiver, unrelated coplanar occluder and tilted plane. Move/recolor a
   landmark; use aux off/on and missing-depth controls. Use the oracle for
   eligible visibility, not beauty parity. Then make exact-planar admission/
   defer share one visible-surface decision; reject plane-0 substitution.
2. **GX-I168 + GX-I171:** Publish per-plane color/depth/VP/extent/writer
   generations together. Gate warm skip/failure, odd resize, same-size reload,
   overflow, duplicate tags and rotating pair; assert no stale plane or
   mismatched pair record. Preserve the pair algorithm.
3. **GX-I168:** Then add the opt-in full-res hole resolve: one terminal
   front-facing hit on a different eligible mirror, current pre-SSR color,
   confidence replacement. Require exact baseline outside the hole and
   mutations for wrong-plane depth, unconditional defer, stale generation,
   edge clamp, self/second hit and wrong blend.
4. **GX-I155/GX-I156:** Pin committed tier and reason on probe bisector, screen
   exit, cube skip, refresh and multi-plane seams; use colored sources and
   exact disabled controls. Extend native HDR exposure 0.5→2 scaling to aux/
   terrain and source handoffs; test sun-once and F0-once separately.
5. **GX-I169:** Register or explicitly classify diagnostic lanes; reconcile
   docs and remove proven dead state separately. Profile before reducing
   passes.

## Settled limits

Do not reopen the single-bounce beta limit, tagged A/B feedback design, or the
opt-in fallback policy. No default or shipped-preset change without both a
focused gate and visual evidence.

## Implementation update — 2026-11-26

The first ownership slice landed without changing defaults:

- The owner prepass now runs after scene setup and before opaque, so the
  beauty and SSR readers see the current mask.
- The mask writes R=plane id + 1, G=position confidence, B=surface-normal
  alignment; the existing diagnostic G counts are unchanged.
- A conservative AABB thin-axis admission rejects volumetric models unless
  `nonPlanarReflection` is explicit. Flat meshes now keep a valid
  zero-thickness AABB.
- `GX_T_PLANAR_OWNER_GATE=1` requires the receiver's own plane id and G*B
  confidence in forward planar sampling and SSR defer/aux. Missing/stale
  data fails closed; no plane-0 substitution.
- `planar-owner-gate-check`: flat receivers are byte-identical, the curved
  planar-flagged control (35,257 changed pixels, max 1.0768) becomes exactly
  the planar-off image with the gate on, the explicit curved path is
  unchanged, and the SSR-on curved arm is also exact.

Still open from the audit: terminal hole resolve, capture transaction/
generation records, multi-plane selection, committed-route source map and
the remaining negative/mutation arms.

## Second ownership slice — 2026-11-26

- Regular planar receivers now read one validated
  `gX_RendererGFX_PlanarCapture` tuple: color, sampleable depth, per-plane
  width/height, VP, writer frame and generation.
- Shared depth/coverage extents are gone; each plane owns its dimensions.
  Cleanup bumps a generation, so a stale tuple cannot pair with a recreated
  target.
- `gX_RendererGFX_Planar_IndexForModel` returns `-1` for an unmatched plane.
  Forward and SSR consumers fail closed instead of substituting plane 0.
  Pair A/B history and the explicit second-bounce target keep their dedicated
  paths.
- `planar-capture-check` invalidates plane 1 and plane 0 in turn:
  `base_planes=5`, `fail1_planes=4` (327,154 changed pixels),
  `fail0_planes=4` (121,765 changed pixels); no other receiver changes.

**Terminal fallback slice (2026-11-26).** The opt-in
`GX_T_PLANAR_SSR_FALLBACK=1` path now commits one front-facing terminal SSR
hit on a different, currently captured planar receiver, using the full-res
owner map at origin and hit, forcing a full-res march, and matching the
coverage-only depth in the source plane's capture. Same-plane/self hits,
missing owner data, a zero capture mask, missing coverage, F0-off, planar-off
and SSR-off are exact baseline controls. `planar-ssr-fallback-check` reports
386,310 changed pixels with zero changed pixels outside the planar owner mask.
The landmark recolour arm changes 154,928 route pixels with fallback on vs
126,065 with it off, and the unified source map labels the committed route as
id `8` (388,458 pixels). The resize witness alternates 1024x768/641x479 and ends with all five
planes at 641x479 and active; a same-size reload stays byte-identical with all
five planes active. A same-size preset reload stays byte-identical with all
five planes active. Permitting same-plane terminal hits changes 133 route
pixels. Still open: the remaining mutation arms and multi-plane selection.

**Probe lifecycle slice (2026-11-27).** `gX_Cubemap_RenderEx` now reports
six-face completion, and a probe is published only after a successful capture
in the current generation. `bakedGeneration`/`probeGeneration` make stale or
partially written probes ineligible, refresh is consumer-gated, and
`ClearScene` invalidates the grid. The lab reload arm reports
`probe_gen=2/4 probe_states=4`; completion still does not prove per-face
content or readback correctness.

**Curved weight witness (2026-11-27).** The default-off
`GX_T_PLANAR_WEIGHT_DEBUG=1` hook and the scaled curved-sphere arm record
88,150 photo-hit / 0 photo-miss pixels against the SSR receiver mask: the
default explicit curved planar confidence is saturated across the receiver.
The diagnostic `GX_T_CURVED_NORMAL_WEIGHT=1` multiplies pconf by the
receiver-normal/plane alignment and produces 9,111 photo-hit / 57,185
photo-miss pixels. That is a usable ownership signal, but it is default-off;
the visual A/B, default decision and per-pixel arbitration remain open. The
gate reports `default_weight=88150/0` and `weight=9111/57185`; it requires
the diagnostic split and does not claim the default is arbitrated. A
same-camera lab beauty A/B (F0, SSR off) changed 344 ball pixels >2
(mean 0.55, max 106), so the normal-weight diagnostic is not promoted;
default off remains.

**CPU seam witness (2026-11-27).** `test_probe_box_contract.py` samples a
180×360 direction grid: the exact ray/AABB lookup's maximum adjacent angular
step is 1.51°, versus 50.92° for the legacy component-wise box. The GPU
direction-encoded HDR arm adds an alpha-sentinel sphere ROI: exact p99.9
5.67° / max 9.48° versus legacy p99.9 85.01° / max 100.76°. This is
direction-field continuity, not cubemap radiance; the remaining horizontal
band is consistent with content. The independent sky/ground offset control
now confirms it: `sky-ground-band-check` reports plus `4067 px/2.942`, minus
`4171 px/6.103` in the ball ROI, and lower-band peaks at rows 108/137/120
for offsets 0/+0.25/-0.25. The band follows the procedural transition, so
it is content rather than projection sampling.

**Curved owner flag (2026-11-27).** The opt-in owner map now encodes
A=0.5 for explicit curved receivers (R=plane+1, G/B confidence) and A=1.0
for flat receivers. `planar-owner-gate-check` reports `owner_curved=18384`
on the curved arm; the flat arm remains curved=0. This is an ownership
foundation, not a per-pixel arbitration or default change.

**Curved owner fallback (2026-11-27).** Default-off
`GX_T_CURVED_OWNER_FALLBACK=1` lets the terminal planar fallback accept an
explicit curved origin when the owner alpha is curved; the hit still requires
exact planar confidence and a current capture. `planar-owner-gate-check`
reports `owner_fallback=3121px/0.0445`; the default path is unchanged and the
visual/default decision remains open.

**Planar mirror sky (2026-11-27).** The planar capture previously drew its
procedural sky with the main camera while the models were already mirrored.
The mirror RT therefore mixed a mirrored floor/scene with the main view's
sky/ground band, which is visible as a wrong sky reflection on a planar
receiver. The capture now uses the mirrored camera; the old main-camera path
is the `GX_T_PLANAR_SKY_LEGACY=1` control. `planar-sky-check` presents the
mirror RT (`GX_PLANAR_VIEW=1`) and measures a bottom-left sky patch: exact
B-G 25.6 versus legacy G-B 48.0, with an exact repeat. This is a camera-space
fix, not a new sky or reflection default.
