# Reflection and normal-map contract

<!-- //ai: normal maps perturb shading, not exact planar capture geometry. -->

Status: implemented 2026-11-18. This contract covers opaque reflections; the
transparent/refraction path owns its own pixels and is covered by
`refraction-contract` and `glass-refraction-check`.

## The rule

A normal map changes the **shading normal**, never the **geometric plane** used
for an exact planar mirror. The shading normal drives the reflection vector,
Fresnel and roughness response. The geometric plane normal drives the mirrored
camera and planar lookup. Mixing the two spaces produces mirror misalignment,
false hits and reflection shattering.

## Path matrix

| Path | Projection / ray normal | Normal map | Space |
| --- | --- | --- | --- |
| Exact planar mirror | Geometric plane normal, mirrored camera `reflMVP` | Allowed for Fresnel/strength; must not move the planar UV | World plane, world fragment position |
| Non-planar local plane | World-space shading normal, world-space plane intersection | Allowed; perturbation changes the hit point | World |
| SSR | World-space shading normal from the normal buffer | Allowed and preferred; it breaks up flat screen-space artifacts | World |
| IBL / probe | World-space shading normal | Allowed; use roughness LOD | World |
| Glass / refraction | Shading normal for refraction and Fresnel | Allowed for the forward path; not opaque SSR | World / tangent as required by the path |

## Required rules

1. **One space per calculation.** Sample the normal map in tangent space,
   normalize it, then transform it with the TBN before any world-space ray or
   plane calculation. Never dot a tangent-space normal with a world plane.
2. **Exact mirror stays exact.** A planar receiver uses the geometric plane
   normal for the projected lookup. A normal map may modulate reflection
   strength or Fresnel, but not the mirror UV. If you want the normal map to
   distort the reflection, use SSR or a rough/probe path.
3. **SSR needs the world normal.** Enable the normal buffer
   (`GX_SSR_NORMALS=1` / `normalBufferEnabled: true`). The depth-reconstructed
   fallback is a flat surface and cannot see normal-map detail.
4. **Detail normals count too.** A detail-only material still needs the
   tangent-space position, view, light and reflection transforms. The shader
   must use `(hasNormalMap || hasDetailNormalMap)` for tangent-path decisions,
   not only `hasNormalMap`.
5. **Filtering is part of the contract.** Normal maps use linear/trilinear or
   anisotropic min/mag. Point-filtered normals make reflection rays change per
   texel and produce faceted/noisy reflections.
6. **Roughness must agree with the normal map.** A near-mirror surface should
   keep normal strength low or use the geometric normal for exactness. Rough
   surfaces should use normal detail plus roughness-scaled SSR blur and an
   environment/probe fallback.
7. **Fallback is mandatory.** SSR is screen-space and misses off-screen
   geometry. Normal-mapped reflections must fall back to env/probe/planar at
   screen edges, invalid depths and rough misses.
8. **Transparent ownership.** Refractive/alpha-blended surfaces do not receive
   the opaque-depth SSR composite. Their normal maps affect the forward
   refraction/Fresnel path, not opaque SSR.

## Height and parallax

Height/parallax is shading-space detail, not geometry. The normal map is
sampled after the parallax UV offset; the geometric plane, depth buffer and SSR
ray origin stay on the macro surface. Do not write parallax height into depth.

- Exact planar mirrors use the macro plane; height must not move the planar UV.
- SSR uses the parallax-shifted normal but the macro depth origin. Keep height
  scale modest on SSR receivers and fade to env/probe/planar at grazing angles
  or strong offsets where the two disagree.
- Height and normal maps should share UV scale/offset and, ideally, the normal
  map should derive from the same height field.
- The current alpha test samples the pre-parallax UV; for alpha-tested height
  surfaces, disable parallax or move the alpha test after the offset if the
  silhouette matters.
- Parallax self-shadow belongs to direct lighting; do not apply it to reflected
  radiance.

## Current gX implementation

- `standard.frag::calc_normal()` samples the base and detail normal in tangent
  space for forward lighting.
- `calc_ssr_normal()` samples the same maps and transforms the result to world
  space for the SSR normal buffer.
- `reflection()` transforms the reflection vector back to world for probe and
  planar fallback. The exact planar branch projects the world fragment position
  through the mirrored `reflMVP`, so normal maps do not move the exact mirror.
- The non-planar local-plane branch must transform both the shading normal and
  view direction to world before intersecting `reflectionPlaneNormal` and
  `reflectionPlaneHeight`.
- `GX_TANGENT_NORMAL` is the single predicate for tangent-space normal
  transforms, including detail-only maps.
- Injected normal/detail IDs do not override the authored `hasNormalMap`,
  `hasDetailNormalMap` or `hasDetailHeightMap` flags. `detailNormalMix` is the
  0..1 blend between the base normal and the combined detail normal;
  `detailNormalMapFactor` remains the layer strength. Both the forward and SSR
  normal consumers use the same blend.

## Beyond reflections

The same geometric/tangent/world split applies to direct lighting, IBL, SSAO
and SSGI, refraction, parallax self-shadow, the normal prepass, decals,
terrain, water, particles and TAA velocity. Each consumer should declare which
normal it needs rather than growing another `hasNormalMap` branch. The shared
surface-normal interface is tracked as GX-I103; this document remains the
reflection-specific application of that contract.

## Evidence

- Static: `test_reflection_normal_contract.py` pins the macro, non-planar
  world-space transform, SSR normal-buffer transform and documentation.
- Runtime: `ssr-normal-check` covers the SSR normal buffer and decoded normal
  coverage; `gfx-planar-material-check` covers exact planar alignment and the
  material/reflection paths.
- Authoring check: compare a mirror with normal strength 0, 0.25 and 1.0. At 0
  the exact planar alignment must be unchanged; at 1 the reflection should
  become visibly rough/distorted rather than shifted or shattered.
