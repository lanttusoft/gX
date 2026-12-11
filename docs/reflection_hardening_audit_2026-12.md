# Reflection hardening audit — December 2026

<!-- [ai: GX-I201 read-only reflection-pack audit against the as-built contract;
     no code, gate, default, threshold or preset change.] -->

Date: 2026-12-10. Baseline: `9d36948`. Method: read-only
`openai/gpt-6.2-sol` source audit of the as-built reflection pack. No builds,
gates or proofs were run. Counts cover the findings below and exclude
documented limits.

## Verdict

**0 P0 / 6 P1 / 5 P2.**

The regular planar fill excludes other planar receivers, and regular forward
binding rejects unmatched planes instead of substituting plane 0. SSR reads
`hdrScene` before either resolve, so there is no SSR-output feedback or
temporal SSR chain in that path.

The one-hit contract is nevertheless contradicted: the shipped march can take
an additional screen-space hit from the primary hit’s origin. That is the
shipped `maxBounces=1` behavior, not an SSR-output feedback loop.

## P1 findings

| Area | Evidence and impact | Contract status |
|---|---|---|
| SSR hit budget | `src/renderer/gfx/constants.h:182` and `resources/tools/axis_mirrors_ssr.json:137` set one extra bounce. `draw.c:5118–5128` uploads it; `gfx_ssr.frag:1300–1359` accumulates a hit, re-marches, and can sample another geometry hit or environment. Every lookup still reads pre-SSR color (`draw.c:4817–4836`; `gfx_pipeline.c:2341–2354`). | Contract mismatch: “one current hit” is wrong; “primary + one optional secondary, pre-SSR” is the shipped behavior. No SSR-output feedback found. |
| Source-map truth | `gfx_reflection_source.frag:20–30` can emit only `2` or the forward ID. `gfx_ssr.frag:1824–1829` exposes the committed bit only in debug mode 35, so a committed terminal route cannot publish id `8` in the numeric map. `reflection_source_map_check.py:199–222` requires zero `8`s and checks the bit separately. `standard.frag:2510–2511` and SSR debug mode 19 classify independently of the numeric map. | Violation: missing committed-route publication and palette parity. Model-level forward ids remain a known limit. |
| Pair admission and freshness | Pair collection requires exactly one A and B (`draw.c:2098–2139`), but `Mirror_Active` checks only existence (`mirror.c:59–74`). Forward binding uses the weaker predicate and only checks a nonzero color id (`model.c:2544–2565,2951–2983`). At `641×479`, half-res B is `320×239` (`update.c:653–659`), so the exact aspect guard skips it (`draw.c:2384–2395`), yet forward B can still bind it. Duplicate tags can bind retained B, or bind A after the shared target was used for an ordinary capture. A valid pair also skips collection of unrelated untagged planes (`draw.c:2163–2204,2284`). | Violation: unvalidated pair texture can be consumed; mixed pair/ordinary ownership needs a fixture. |
| Dynamic cube freshness | Forward selection checks the current write flag, but writes the selected cube into the persistent model material. On a skip or failed write there is no replacement before material binding (`model.c:2229–2242,2765–2770,2827–2851,2888–2904,3077–3116`). The shader still samples `cubeMap` for direct reflection or planar fallback (`standard.frag:1322–1348`). `dynamic_origin_check.py:116–134` checks `current=0` in the trace, with no skipped-image assertion. | Violation: a rejected cube can still contribute retained color. |
| Planar/SSR rejection | `model.c:2505–2513` suppresses SSR on admitted flat planar models using plane count and **plane 0’s** fill flag, before checking the receiver’s own tuple at `2544–2547`. A rejected or overflow plane can therefore lose SSR without acquiring planar. In the single-plane path, `draw.c:5265–5270,5406–5471` sets the owner flag independently of the tuple and only uploads plane coefficients when aux is bound; defer still uses those coefficients (`gfx_ssr.frag:1706–1709,1859–1863`). | Violation on rejected captures; broader per-pixel arbitration is a documented gap. The warning at `draw.c:2252–2256` claiming plane-0 fallback is inaccurate. |
| Refractive/transparent receiver admission | `model.c:2514–2520` excludes refraction and model blending from SSR, but `planarActive` has no corresponding exclusion (`2562–2565`). `standard.frag:2261–2269` can run refraction and planar reflection for the same lit draw. | Violation: the contract excludes transparent/refractive receivers; they may still appear in a capture. |

### Implementation update — 2026-12-10

Refractive/transparent planar admission is fixed. The shared
`gfx_glass_post_capture` predicate now gates SSR, planar reception and planar
source admission, so a glass surface cannot run refraction and planar
reflection in the same draw. The `reflection-limit-check` fixture now includes
a refractive sphere with `planarReflection=1`; it remains
`plane=-1/active=0` while the planar capture still includes it as forward
geometry. `glass_refraction_check` remains PASS.

Source-map id `8` is fixed. The SSR shader writes only its committed-route
bit into the SSR map depth while the source map is enabled; the resolve pass
reads that current bit and publishes id `8` for committed pixels. The map
never infers id `8` from confidence or owner data. The source-map gate reports
`388,458` id-8 pixels inside the `391,491`-pixel committed set, with the
mode-19 palette matching the published set and an exact beauty image.
`standard.frag`'s forward palette remains the model-level forward tier (a
documented limit); the per-pixel SSR palette and the numeric map share the
committed bit.

The secondary march is now witnessed. `reflection-secondary-march-check`
(diagnostic tier) reports `bounce1=35,594` vs `0`, `15,996` changed pixels
(mean `0.0840`), `16,268` secondary geometry hits, pre-SSR provenance
`13,366/13,368` (median `0.00037` vs `0.61` for the resolved SSR target), and
an off-screen marker red count `1,358` vs `0`. Debug modes 37/38 expose the
secondary hit UV and sampled color for the provenance comparison; forcing the
secondary record away from pre-SSR fails at median `0.8486`.

The planar-limit witness is tightened. `reflection-limit-check` now captures
every active plane (`0/1/2`), checks frame-local `PLANAR_BIND_DEPTH`
color/depth bindings, requires the non-planar blue object in planes `0/1` and
the central ROI, excludes the red/green planar walls from every plane, and
keeps the red wall in the non-planar control. A mutation that excludes planar
receivers only for plane 0 fails with
`plane 1 captured a planar wall (44,633 green pixels)`.

The SSR-supplement witness is tightened. `reflection-ssr-supplement-check`
now pins the sphere ROI, accepted geometry hit UVs in the wall ROI, retained
confidence (`206/206` alpha > `0.01`), and the pre-SSR wall color (`205/206`
green at the hit UV); planar-off/object-off controls are `0/0`, bounce-0 is
`207`, and a rejected march is not inspectable.

## Follow-up audit — 2026-12-11

A read-only `openai/gpt-6.2-sol` audit at `085dd9d` found no P0, two P1s and
three P2s. The first P1 is fixed: single-plane SSR defer now uploads the
validated plane tuple even when the optional aux view is off. The
`reflection-ssr-defer-check` diagnostic reports wall alpha `0.0000` with aux
off/on and after warm recovery, `0.7932` when the mirror capture is rejected,
sphere SSR `0.7903/0.7907`, and resolved HDR `0.0000` vs `0.6577` against the
SSR-off reference.

The second P1 is fixed. A tagged A/B pair is now an exclusive scene: if an
unrelated ordinary planar receiver is present, the pair is disabled with a
one-shot warning and every plane falls back to regular per-plane captures, so
the unrelated mirror is not silently displaced. The SSR aux/defer path now
requires the current committed pair (`Mirror_Current`), so an incomplete,
duplicate-tag, odd-resize or failed-write pair cannot supply aux/defer from A
alone. `reflection-pair-mixed-check` pins the exclusive control and the
three-plane fallback with no pair history; `ssr-aux-pair-check` adds an
odd-resize arm that requires `planes=0 enabled=0 valid=0`.

Two more P2s are fixed. Owner ids are integer labels, so the beauty gate and
the SSR owner reader now use `texelFetch` on the exact texel instead of a
bilinear `texture`/`textureLod` sample; an adjacent plane id can no longer
blend into the compare. The SSR shader now defines `gl_FragDepth = 1.0` as
the first statement of `main`, and only the committed fallback writes `0.25`,
so glass/sky/debug early returns cannot inherit the quad's raster depth and
publish a false ID 8. The source-map gate still reports zero ID 8 outside the
committed bit, and the owner gates keep their identity, offset-rejection and
seam arms.

The planar-fog handoff is now witnessed. `reflection-limit-check` enables
volume fog and compares each plane against `GX_T_FOG_SKIP_PLANAR=1`: plane 0
changes (`0.007709` mean, `26,808` pixels, `0.293945` max) while plane 1 is
byte-identical, matching the documented plane-0-only handoff.

The owner-id diagnostic offset is now parsed with a bounded `strtol` instead
of unchecked `atoi`; the hook is debug-only and compiled out of Lean, which
restores 209 B of headroom. The adjacent-id gate still rejects the `+1`
mutation (`28,774` pixels).

The composition evidence is broadened: the gate pins native `640x480` dump
extents, frame-local depth bindings, plane-0 central and plane-1 left blue
ROIs with a 100 px minimum extent, and the plane-0-only fog handoff. A full
per-pixel composition mask remains outside this diagnostic's scope; the gate
can no longer pass on aggregate color alone.

The only remaining follow-up note is that the logging-only trace hooks still
enable on any defined value (including `"0"`). They do not change rendering,
so this is accepted rather than fixed. The owner offset, which could change
the uploaded id, is bounded and debug-only.

The pair-history correspondence P2 is witnessed. `mirror-check` now traces the
counterpart binding and requires A view→B slab→`histA` and B view→A
slab→`histB`; a test-only swap hook produces the exchanged mapping. The
existing energy/settle arms cover the one-decayed-prior-image bound, and the
commit copies fresh A→`histA`, fresh B→`histB`.

The owner-gate P2 is fixed. `standard.frag` requires the exact receiver id
instead of accepting an adjacent integer; `planar-owner-gate-check` adds a
test-only `+1` id-offset arm and reports `28,774` changed pixels, while the old
`1.5` tolerance leaves `0`. The terminal fallback now has an independent
front-face predicate; flipping it rejects every hit (`26` pixels, mean `0`).

Diagnostic freshness is fixed. The planar RT inspector now calls
`Planar_GetCapture`, so the rejection/generation/depth/extent checks apply;
`planar-capture-check` reports valid/failed inspector `1/0`. The SSR inspector
and visualizer require `drewThisFrame`; `ssr-hiz-route` reports inspector
`1/0`. The explicit planar bounce fill validates the source tuple with
`Planar_GetCapture` and binds the returned color/MVP.

The rejected-plane SSR finding's second layer — the shader-side global
`ssrPlanarDefer`/owner path — is fixed by the receiver-owned tuple plus the
validated `hasPlanarOwner`; see the rejected-plane update below.

Pair B validation is fixed. `gX_RendererGFX_Mirror_Current` requires both
fresh sides, a current commit, no capture in flight, and targets whose aspect
matches the scene extent. Forward pair binding uses it instead of the
existence-only `Mirror_Active`. `mirror-check` now warms the pair at even size
and resizes to `641x479`: the current predicate reports `pair_current=1/0`,
while the mutation back to `Mirror_Active` reports `1/1` and fails the gate.

Dynamic-cube material retention is fixed. The dynamic/probe cubemap
assignment is now draw-local: the authored material cube is saved before the
override and restored after the draw. `dynamic-origin-check` reads
`DYNAMIC_MATERIAL` on the current, warm-skip and never-baked arms and requires
`matCube != dynamic`; the mutation with the restore disabled fails with
`matCube=90, dynamic=90`.

Rejected-plane SSR suppression is fixed. The receiver-side suppression uses
the receiver’s own validated capture tuple, and the shader `hasPlanarOwner`
flag uses the validated plane-0/pair tuple instead of a sibling fill flag. The
`planar-capture-check` floor fixture reads the resolved SSR target:

- valid planar floor: `129,828/129,828` red with SSR on/off;
- rejected floor: `126,430` with SSR vs `28,276` without;
- reverting `hasPlanarOwner` to the filled-sibling flag: `28,276/28,276`,
  gate failure.

The source-map P1 is fixed. The SSR shader writes its committed-route bit into
the SSR map depth while the source map is enabled; the resolve pass reads that
current bit and publishes id `8` only for committed pixels. The numeric map
reports `388,458` id-8 pixels, all inside the `391,491`-pixel committed set,
and the mode-19 palette reports the same `388,458` red pixels. The source-map
gate requires non-zero publication, no id-8 pixels outside the committed bit,
palette parity, and an exact beauty image with the map enabled.

## P2 findings

| Area | Evidence and impact | Contract status |
|---|---|---|
| Owner gate and terminal fallback | `standard.frag:1284–1294` accepts an adjacent integer owner id (`abs(diff) == 1` is below `1.5`). SSR aux/defer uses any confident nonzero owner (`gfx_ssr.frag:978–981,1706–1728`). Terminal commit has no independent front-face predicate (`1638–1675`); the generic facing test is bypassed at the shipped `-1` setting (`732–736`; `axis_mirrors_ssr.json:142`). | Violation in opt-in routes. |
| Diagnostic freshness | The planar RT inspector checks frame/fill but bypasses `Planar_GetCapture`’s rejection, generation and depth/extent checks (`gfx_pipeline.c:2063–2079`; `draw.c:1776–1808`). The SSR inspector and visualizer admit a loaded map without an accepted current march (`gfx_pipeline.c:165–170,2044–2048`). The explicit planar bounce fill checks `planarFilled` rather than the validated source tuple (`draw.c:3073–3079,3373–3381`). | Violation at these consumers; the normal SSR composite has a separate current-draw guard. |
| Pair-history correspondence | When rendering A, the B counterpart samples `histA`; when rendering B, the A counterpart samples `histB` (`draw.c:2318,3303–3336`). Commit copies fresh A→histA and B→histB after both fills (`mirror.c:235–258`). That is one decayed prior image per capture; the depth-table wording is ambiguous between the drawn mesh and the capture being written. | Gate gap: bounded history is present; cross-capture exchange is not demonstrated. |
| Planar limit witness | Reads only `planar0`; checks whole-frame colors and frame-agnostic binding logs (`reflection_limit_check.py:156–204,216–239`). | Gate gap. |
| SSR supplement witness | Counts green across the entire RGB buffer (`reflection_ssr_supplement_check.py:137–176`) with neither accepted-hit attribution nor current-march validation. It inherits `maxBounces=1` from its seed. | Gate gap. |

## Confirmed limits

- Ordinary planar fill excludes other admitted planar receivers; the extra
  planar bounce is explicitly opt-in.
- The tagged pair uses bounded history and is not N-mirror recursion.
- There is no general off-screen second-surface reconstruction; an
  environment lookup on a secondary SSR leg does not establish one.
- Legacy exposure, fog and filtering differences remain documented. Exposure
  is neutralized for planar fill only when opted in; planar volume fog runs
  only for plane 0.

## Diagnostic witness review

`reflection-limit-check` is a useful plane-0 composition witness: blue is a
positive control for live geometry, and clearing the red wall’s planar flag
shows that it can appear in the same capture. It can pass if exclusion
regresses only on `planar1+`, or if the right aggregate colors appear in the
wrong regions. It should require native dimensions, frame-local plane identity
and an extra-plane mutation.

`reflection-ssr-supplement-check` establishes a planar/object-dependent green
signal with two useful removal controls. It does not establish that the
sphere’s first SSR hit sampled the wall, that the map was produced on the dump
frame, or that the controls are byte-exact. It should pin a sphere-origin ROI
and first-hit wall UV, retain alpha, join the native march and pre-SSR color,
and add secondary-only, stale-map and off-screen controls.

Both witnesses are correctly diagnostic-tier and outside admission/release.

## Recommended next slices

1. **SSR depth and provenance:** align the contract to the shipped primary +
   one optional secondary march, then add first-hit, secondary-only,
   off-screen and wrong-input controls.
2. **Freshness and ownership:** exercise warm rejection for pair, regular
   planar and cube consumers. Use distinct per-plane landmarks and require no
   stale color or SSR suppression on a rejected plane.
3. **Source-map parity:** carry the accepted route into the numeric map and
   drive its palette from that result; then tighten owner-id and terminal
   front-face negatives.
4. **Broaden diagnostic coverage:** add per-plane composition masks and native
   HDR exposure/fog handoff witnesses.

No default, threshold or preset change follows from this audit.
