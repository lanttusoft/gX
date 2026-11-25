# gX — planar-to-SSR fallback audit

<!-- //ai: read-only GX-I168 fallback audit; implementation is partial. -->

Date: 2026-11-25, recorded 2026-11-26. Method: read-only
`openai/gpt-6.2-sol` review of the proposed opt-in planar→SSR fallback before
implementation. This is the standing issue record for GX-I168; the ownership
slice landed later and is recorded below.

## What was audited

A planar capture excludes planar receivers, so an untagged planar-to-planar
reflection is a **single-bounce beta limitation**. The proposed fallback is
screen-space: `hdrScene` already contains the other planar receiver's
forward-planar color, so an SSR ray from one planar receiver can hit it.

The question was not "can SSR hit a planar surface?" but "when may a planar
receiver use that hit, and what proves the pixel is a hole rather than a valid
surface or sky?"

## Verdict

**Proceed only as a masked, one-terminal-hit fallback, not as an
`ssrPlanarDefer` toggle.**

No P0 defect was established. The pass-order/color-source precondition was
checked and is safe: reflections run before opaque shading, SSR reads
`hdrScene` and writes a separate map, and scene copy seeds the HDR resolve
afterward. Do **not** feed SSR-resolved or previous-frame color into the march;
that would create extra reflection generations and a feedback surface.

## Issues found

| Severity | Issue | Why it matters |
|---|---|---|
| P0 precondition (safe) | The fallback may sample the other receiver's forward-planar color from `hdrScene`. | The current pass order permits it; using SSR-resolved or previous-frame color would not. |
| P1 | Two independent suppressors block the fallback: the C-side multi-plane rule forces planar models to `receiveSSR=0` (`model.c`), and the shader `ssrPlanarDefer`/`hasPlanarOwner` conjunction zeroes RGBA on plane-hinted pixels, including misses. | They may be bypassed only for **qualified origins**, not globally. Otherwise ordinary planar pixels lose exact ownership or SSR output. |
| P1 | Capture depth is evidence, not ownership. A valid wall depth behind an omitted mirror is not a hole; clear depth can accompany legitimate sky. | The fallback must not infer “planar owns this pixel” from a depth buffer. It needs a visible receiver/plane ID plus planar validity at main-view pixels. |
| P1 | Coverage/occlusion is a separate proof. | Depth-test omitted mirrors in a coverage-only capture, or conservatively project a validated SSR hit on B into A's capture and prove B is nearer than the captured surface. |
| P1 | The fallback must be one accepted, front-facing terminal hit on a **different** eligible planar receiver. | Fetch its current pre-SSR color; do not add a second marched term. Exact-planar pixels get zero fallback RGB/alpha. |
| P1 | The composite must replace, not add: `out = (1 - c) * baseline + c * candidate`, with the receiver response applied once. On the F0 path use camera-facing Schlick and premultiplied `ONE / ONE_MINUS_SRC_ALPHA`. | Adding the candidate washes or double-counts the mirror; straight-alpha blending violates the premultiplied contract. |
| P1 | Do not apply aux `captureExposure` to `hdrScene` samples, which already carry the main-scene gain. | Exposure would be applied twice; the fallback signal should scale near 4× between exposure 0.5 and 2, not 16×. |
| P1 | The source map must report the committed route — exact planar, planar→SSR hit, or the actual lower tier — not a generic `alpha > 0.01` SSR label. | The gate and the debug view must agree on which source owns the pixel. |
| P1 | Publish color, depth/coverage, VP, dimensions and plane ID as one current-frame/current-storage record. Fail closed on stale or missing data; never silently substitute plane 0. | Stale or aliased plane data turns a valid hole into a wrong-plane reflection. |
| P1 | Fallback decisions and composite must stay at full resolution. | Quarter-res SSR upsampling smears owner boundaries and defeats the per-pixel ownership proof. |

## Ownership slice (implemented)

`GX_T_PLANAR_OWNER=1` allocates a full-res RGBA8 map and an opt-in prepass.
R is the authored plane index + 1; G is on-plane confidence. The prepass draws
every opaque model into its own depth buffer; non-planar models write zero but
still occlude, and pair-tagged receivers are excluded.

`planar-owner-check` on `axis_mirrors_ssr.json` reports five visible owners
(121,765; 327,154; 115,569; 114,651; 78,797 pixels), 28,496 unowned/zero-ID
pixels, a 121,765-pixel drop when one model's planar flag is disabled, exact
beauty identity and exact repeat. Every captured plane exposes sampleable D24
depth; the gate reports five planes and 32,167 geometry pixels (floor and back
wall; wall/ceiling mirror views are sky-only). The opt-in coverage-only pass
(`GX_T_PLANAR_COVERAGE=1`) renders the other planar receivers into a second
depth target: 2,529,887 hole pixels on the five-plane fixture, zero on the
single-plane control.

The map still has **no beauty reader**: per-pixel comparison, the terminal
screen-space hit, full-res resolve/composite and the committed-route source
map remain.

## Remaining implementation order

1. Wire the owner map into the beauty/SSR path; reject capture-depth-as-
   ownership. One visible-surface decision shared by forward planar sampling,
   SSR defer and aux.
2. Add the dedicated terminal hit on a different eligible planar, with the
   replace blend and current pre-SSR color.
3. Add the full-res resolve/composite and committed-route source map.
4. Add the gate arms and mutations below.

## Gate plan

- Arms: planar-only; planar+ordinary SSR with fallback off; fallback on and
  exact repeat; SSR-off and planar-off controls; landmark moved/recolored;
  warm producer skip, odd resize and same-size preset reload; tagged-pair and
  transparent/refractive controls.
- Require zero fallback IDs on exact-planar, wrong-plane, self-hit and rejected
  edge pixels; byte-identical planar-owned HDR; no stale/aliased target
  admission; and a predeclared eroded A-hole ROI with at least 64 pixels of
  the correct A→B IDs and a landmark-correlated linear-RGB delta above 0.01
  that is absent in the negative arms.
- With the capture-exposure opt-in, an isolated fallback signal should scale
  near 4× between exposure 0.5 and 2, not 16×.
- Mutations that must fail: restore the multi-plane `receiveSSR` mask; restore
  unconditional `ssrPlanarDefer`; substitute plane-0 depth; ignore the
  generation; clamp edge UVs; permit a same-plane or second hit; use
  straight-alpha blending on premultiplied output.

## Settled limits

No recursive planar claim, off-screen reconstruction, oracle beauty parity,
tagged-pair rewrite or default/preset change. Tagged `mirrorPair` A/B remains
the only supported mutual planar case; the untagged planar-to-planar limit is
explicit beta behavior.

## References

- [`docs/reflection_pack.md`](reflection_pack.md) — source hierarchy and the
  proposed fallback.
- [`docs/reflection_debt_audit_2026-11.md`](reflection_debt_audit_2026-11.md)
  — later ownership-boundary debt audit.
- [`docs/gfx_pipeline_contract.md`](gfx_pipeline_contract.md) — pass order and
  freshness.
- `resources/tools/axis_mirrors_ssr.json`, `scripts/planar_owner_check.py`,
  `scripts/oracle_preset_reference.py`.
- GX-I167 (ideal-mirror oracle) and GX-I168 (fallback) in
  [`docs/ideas.md`](ideas.md).
