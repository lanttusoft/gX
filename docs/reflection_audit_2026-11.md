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
