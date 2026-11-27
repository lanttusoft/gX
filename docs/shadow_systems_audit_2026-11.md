# gX — shadow systems debt audit

<!-- //ai: read-only shadow debt audit; remediation not implemented. -->

Date: 2026-11-26. Base: `c9b2f79`. Method: read-only `openai/gpt-6.2-sol`
audit of sun/CSM, point, spot/cookie and fog shadow routes, admission and
gates. No builds, gates, captures or mutations were run.

## Verdict

**Overall debt: high. No P0 identified.**

GX-I150/I152/I153/I154 materially improved slot isolation, glass exclusion
and warm-skip behavior. Remaining debt is concentrated where a recorded pass
is treated as a successful GPU write or copy, and where consumers interpret
the same map differently. CSM has the largest design debt; fog copies and
terrain have the clearest admission gaps. Point face placement has
comparatively strong image coverage; spot/cookie has the weakest end-to-end
contract.

| Area | Debt | Concentration |
|---|---|---|
| CSM design/quality | High | Split selection, projection fit, texel stability, Phong coverage |
| Ownership/lifetime | High | Submission stamps treated as valid depth; copy publication |
| Fog copies | High | Metadata published before all blits; failed faces |
| Spot/cookie | High | No dedicated depth contract; cookie lifetime/projection |
| Terrain | High | Bypasses admission and selects on the wrong depth |
| Gates | Moderate–high | Positive traces; few transferred-depth or failure witnesses |
| Performance | Moderate | 384-layer allocation, repeated scans, unused copies |

## Implemented routes

| Route | Producer, storage, admission and consumers | Caster/sampling and gate |
|---|---|---|
| **Sun/CSM** | Shadow prepass precedes scene/capture consumers. Cascade 0 is the fixed legacy 2D RT; cascades 1–3 are D24 array layers 1–3; layer 0 is unused. Standard PBR uses current frame/count/VPs; absent array storage gives the single-map route; skipped producer is fully lit. Live Phong uses map 0 only. Flat/Gouraud/Unlit do not receive the maps. Terrain has a separate receiver. | Shared model glass exclusion, per-mesh MASK and posed depth; sun front-face culling with double-sided override. Map 0 uses 16+16 taps; outer layers nine. `shadow-admission`, `csm-contract`, `transparent-shadow`, `cutout-shadow`. |
| **Point** | Both routes write the same 512² D24 array, six layers per authored slot `0..63` in `+X,-X,+Y,-Y,+Z,-Z`. GL 3.3 attaches/clears each face; opt-in GL 4.3 clears the array and instances static meshes; loaded skinned meshes force six-pass. PBR/Phong preserve heap holes, consume 32 uniform or 64 SSBO slots, and use zero far as the stale/disabled mask. | Excludes post-capture glass and models whose local AABB contains the emitter; two-sided raster; per-mesh MASK. Near 0.1; stored depth radius/far. Five manual PCF taps with face-edge reprojection; world-distance bias. `point-shadow-depth`, `light-bounds`, `gfx-shadow`, `layered-shadows`, admission/caster gates. |
| **Spot/cookie** | A casting spot shares the point array and its own six-layer slot. No cone-depth producer, spot depth atlas or cookie depth shader. Lighting cone uses `fov` and a smooth outer-inner ramp; capture uses point near/far and `shadowFov`, independent of aim. Cookies are independent of `castShadows`: dirty rebuild into an 8×8 grid of 256-pixel cells, RGBA8, white invalid cells, linear sampling. Standard PBR/Phong project along spot direction and multiply raw red; fog applies cone and optional point-style depth, no cookie modulation. | Same caster/bias rules as points. Cookie upload tests cover conversion/bounds; presentation spots usually non-casting. No dedicated casting-spot/cookie image gate. |
| **Fog copies** | Main/mirror fog march and sky LUT share the solar admission binder. Map 0 is sampled directly; farther CSM layers blit to plain 2D D24 maps. Local lights pack up to eight dense entries with up to four copied casters in a 12,288×512 D24 strip, six faces each. Current source stamps are required; consumer count/`shadowEnabled`/`tile.w` gate sampling. Missing data leaves inscatter lit. | Inherits caster policy; one tap per march sample, constant solar projected bias and local radial bias. Fog selects by ray length, without surface CSM blending. `fog-shadow-admission`, `fog-light`. |

## P1 debt

| Class | Finding | Evidence |
|---|---|---|
| Ownership/lifetime | **A current stamp proves submission, not valid depth.** CSM publishes texture/FBO/loaded state without transactional validation; sun and point stamp after void render/layer operations. Point initialization checks one attached layer, not later layered binds/writes. The standard point sampler unit is assigned only if an array exists, so a cold allocation failure can leave a sampler-type collision. | `update.c:1113–1147`, `draw.c:518–575,579–667,976–1058`, `light.c:186–223`, `shader.c:723–754`; driver outcome needs repro |
| Ownership/lifetime | **Fog publication is weaker than the copy contract.** CSM checks the read FBO only and advances the contiguous count after a void blit. Point makes the tile visible *before* six unchecked blits. `GX_T_FOG_PT_COPY_FAIL` rejects a candidate before copying; it does not simulate a failed face. Failed attachments/rejected destination/device limits can expose stale/undefined data. | `fog_volume.c:109–145,194–264`, `src/rhi/rhi_fbo.c:269–285`; actual pixels need repro |
| Correctness | **Terrain bypasses GX-I153 and selects on the wrong depth.** It uploads requested enable/count/raw VPs, so warm skip or missing array storage can expose old data. The fullscreen quad writes hit depth in `gl_FragDepth`, then selects using `gl_FragCoord.z`, the quad's raster depth; writing fragment depth does not alter that input. | `terrain.c:470–505,994–1001`, `resources/shader/gfx_terrain_depth.frag:153–155,191–225` |
| Correctness/design | **Remaining GX-I148 local-light contracts.** Clear surface depth compares blocked beyond `far+bias`, while fog stays lit. Positive `shadowRange` clips direct light even during warm fallback; SSBO retains it for non-casters. Editable `shadowFov` can disagree with the fixed 90° lookup (**FOV fixed 2026-11-27:** capture canonicalizes to 90° and `GX_T_POINT_SHADOW_FOV_LEGACY=1` keeps the authored control; `cube-projection-check` passes); authored size is overwritten; no local projection guard for `far <= near`. | `light.c:227–253`, `shader.c:756–781,1139–1151`, `standard.frag:1930–1975,2059–2107`, `common/shadow.glsl:236–259` |

## P2 debt

- **Cookie masks/rectangles have different lifetimes.** SSBO flags ignore
  global disable and rects upload before a dirty rebuild; the uniform clear
  does not touch the SSBO. Full-cell UVs have no inset/gutters, so a linear
  tap can read a neighbor; smaller images occupy only part of the cell. Cone
  FOV governs intensity while cookie UV uses a fixed 90° footprint. Visible
  leakage/first-frame behavior needs repro. `shader.c:1139–1159,1220–1346`.
- **CSM coverage is scene-anchored and heuristic.** Authored splits are
  individually clamped to camera far without strict ordering or
  blend-overlap validation. Square extent is `split*tan(fov/2)*max(aspect,1)`
  about the sun target; no split-slice fit, caster-depth fit or texel
  snapping. Light near 0.1, far 4×extent; the last split sizes the map but
  does not terminate selection. The prior map is sampled beyond the split
  during fade with no guaranteed overlap. PBR 2D/array kernels and normalized
  bias imply changing world blur/bias across cascades; no cascade-scaled
  normal offset. Projection guards omit `z<0`. Live Phong is cascade-0-only
  and uses a fixed 0.85 mask; raster ignores the per-sun cast box. Mechanism
  proven; visual severity needs repro.
- **Caster/bias coverage differs from beauty.** Normal/detail maps and
  `flipNormals` can change receiver angular bias without changing depth
  geometry; there is no geometric receiver-normal offset. Sun front-cull
  versus local two-sided raster changes thin-card/contact behavior. Depth
  MASK samples albedo alpha when a texture exists; beauty also checks map
  enable and can use base alpha. Model-level glass exclusion does not examine
  blended GLB primitives. The point AABB rule can remove disconnected
  blockers along with intended lamp shells.
- **Performance/duplication.** One caster can allocate all 384 layers
  (~288 MiB packed, ~384 MiB at four bytes/texel) even with point shadows off
  or an out-of-budget slot. Six-pass repeats model scans/TRS/inverse work;
  fixed CSM storage is recreated on resolution reload; fog allocates an unused
  cascade-0 copy and can issue 24 local depth blits/frame. Dead `phong()`
  duplicates selector/cookie code; `cookieFallback` is allocated but never
  selected by cookie upload.

## Gate strength

**A broken route can pass.** Admission traces attest CPU metadata.
`shadow_admission_check.py` has positive images, warm skips vs explicit off
and absent-array vs single-map; its four-cascade arm checks a shadow plus
count, so cascade 0 alone can satisfy it. `fog_shadow_admission_check.py`
covers warm skips, missing storage and 2→1; rejected-copy arms check metadata
only. Neither proves transferred depth in a specific far layer or face.

Source tests include a CPU CSM transcription, point radial arithmetic and
wiring pins; they do not validate FBOs. Runtime gates cover transparent/glass
masks, cutout, layered parity, six-direction point seams and acne ROIs, but
lack:

- localized far-cascade and split-crossing images
- first-draw slot rotation/reuse with heap holes
- casting spot/cookie on→off→on in both builds
- layered MASK and imported BLEND
- real copy destination/face rejection with a warm sentinel
- shadow/fog assertions across MSAA/depth formats, resize, preset switch and
  shader reload

## Remediation order

1. **GX-I153 + GX-I171:** publish a validated actual target/count/VP tuple;
   add partial allocation/attachment and reload/resize negatives. Move
   terrain to the same tuple and select from hit depth. Use asymmetric layer
   readback and a first-consumer ROI.
2. **GX-I154:** commit tile metadata only after all six copies are accepted;
   validate both endpoints and define rejected-cascade interval behavior.
   Use different warm depth patterns per slot/face, reject a middle face, and
   compare the failed region with unshadowed fog while a neighbor stays
   shadowed.
3. **GX-I148 + GX-I150:** declare local capture versus illumination range;
   test clear near/far strips, FOV mismatch, rotating casters and heap reuse
   at 31/32 and 63/64. Fix cookie masks/rect publication with an asymmetric
   casting spot and separate white-cookie, no-caster and global-off controls.
4. **GX-I148:** establish ordered splits and projected coverage before
   tuning. Walk a fixed blocker over every split with PBR and Phong receivers;
   pan sub-texel, score contact gap and grazing acne separately, and cross
   two-sided/flip, flat normal map, MASK and imported BLEND. Use a forced
   wrong-cascade or swapped-face negative.
5. **GX-I169:** retire dead shader paths and unused resources after live-path
   witnesses exist; profile allocation and clear/copy costs before changing
   budgets.

## Settled decisions

Reject slots ≥64 without clamping, keep authored-slot identity and the
six-pass baseline, keep layered opt-in, keep post-capture glass out of opaque
depth while retaining MASK, and keep neutral visibility on unavailable data.
Preserve gxmath transpose conventions and the lighting-model hierarchy. A
dedicated spot map, colored transmission or fog storage rewrite is not
required for the first fixes.

## Implementation update — 2026-11-26

First P1 slice landed without changing defaults:

- `gX_RendererGFX_Shadow_GetSun` returns one validated current sun/CSM tuple
  (stamp, cascade count, 2D map, array, VPs). Terrain consumes it and selects
  cascades from the marched hit depth, not the screen-quad raster depth.
- Fog CSM copies publish a layer only after a complete, error-free blit; a
  partial prefix tracks `csmValidFar` and leaves the interval beyond its last
  admitted split lit.
- Point fog tiles are published only after all six faces copy successfully.
  `GX_T_FOG_PT_COPY_FACE_FAIL` injects a failed face and the light remains
  unshadowed; the tile is cleared.
- Gates: `terrain-shadow-check` (`csm=4`, warm skip off, single-map fallback)
  and the extended `fog-shadow-admission-check` (CSM prefix `valid_far`, point
  face failure). Full admission remains the outer gate.

Still open: the other P1s (transactional target lifecycle, local range/FOV,
cookie publication), CSM split/projection design, and the broader image
witness matrix.
