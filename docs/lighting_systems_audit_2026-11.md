<!-- //ai: read-only GPT-6.2 Sol audit requested 2026-11-24; static source review at 1cfef57, no builds or gates run. -->
# Lighting systems audit — 2026-11-24

Scope: `main` at `1cfef57`. Read-only static review of raster sun, point and
spot transport; shadow production, sampling and copy admission; the transient
LED shade list and Forward+ tile grid; material-light response; preset/editor
state, quality and shader lifecycle; and the evidence supplied by lighting
gates. The audit was run with `openai/gpt-6.2-sol`; no build, unit test, GPU
gate, capture or fault injection was run for this report. Findings are
source-proven behavior under the stated trigger or explicitly labelled
hypotheses. They are not fixed by this document.

**Result: 0 P0 / 5 P1 / 8 P2.**

## Scope and non-goals

Terrain, volumetric fog and reflection captures are considered where they
consume lighting state or shadow products. Non-goals: re-auditing the general
frame graph, shader compiler, display transfer, sky, SSR or raymarch transport;
judging the teapot's look; and proposing physically calibrated lighting or a
renderer rewrite. The review uses the frame-prepass and scene-linear contracts
in `docs/gfx_pipeline_contract.md:96–125`, and the model hierarchy in
`docs/api_reference.md:318–330` and `docs/ideas.md:174`.

"Proven" means the source establishes the stated behavior under the trigger,
not that the visual outcome was captured. "Hypothesis" means runtime
reachability or causality is missing.

## Executive summary

- **Forward+ builds its tile grid after the opaque pass that consumes it.**
  The grid has no current-view admission check and no dimension guard at its
  fixed storage boundary. Build it before consumers and fall back to bounded
  direct iteration when a grid is unavailable or unsuitable.
- **Point-shadow ownership breaks at the authored heap boundary.** A caster
  beyond slot 63 can write slot 63's six layers even though that later caster
  is outside the forward shading budget. Layered shadows also bypass the
  transparent-caster exclusion used by the six-pass route.
- **Surface shadow admission confuses requested state and allocated storage
  with current production.** This is distinct from the already-reported fog
  shadow-copy defect, G25. GX-I143 fixed fog output/LUT freshness, not the
  validity of their copied shadow inputs.
- **The implemented lighting models are distinct looks, not equivalent
  transport at different costs.** Live Phong uses only cascade 0; PBR ignores
  several controls that Phong honors; Gouraud has no local-light loop. Tests
  that show different images for the five modes do not establish the
  individual light and material contracts.
- **`golden_teapot_rgblights.json` is credible as an RGB point-light/Phong
  demo, not as a complete lighting gate.** It has three real casting point
  lights, but no eligible LED merge, no PBR receiver, no isolated solar
  cascade witness, and no fixed display exposure.

## Findings

Paths in the table are relative to the repository root. Controls are
proposals, not executed tests.

| ID | Severity | Status/evidence class | File:line | Symptom and trigger | Gate gap | Proposed control |
|---|---|---|---|---|---|---|
| L01 | P1 | Proven — pass order and admission | `src/renderer/gfx/gfx_pipeline.c:1659–1684`; `src/renderer/gfx/shader.c:1038–1065,1082–1126`; `resources/shader/standard.frag:1776–1802,1818–1829` | Opaque PBR consumes a previous tile mask once clustering is initialized. Camera/light movement, first frame after re-enable, preset change or resize can mismatch the mask with current pixels and light slots. The clustered loop does not re-check a fetched slot against current `lightsAmount`; in the SSBO path a stale bit can select a retained tail record after the upload shrinks. | The settled specular fixture and CPU/compute parity do not test the first consuming draw after a discontinuity. | Warm A, then change camera, resize, remove a high-index light and load B in separate arms. Require first-draw current view/size/light-span identity and ROI parity to explicit grid-off B. Moving the build back below opaque or retaining an A bit must fail. |
| L02 | P1 | Proven — fixed-buffer boundary | `src/renderer/gfx/clusters.h:31–44`; `src/renderer/gfx/clusters.c:150–170,224–236,301–315,335–367`; `src/main_load.c:70–77,83–95,136–145`; `src/main_parse.c:381–385` | Grid storage is 256×256 tiles, but grid build and upload use unchecked render dimensions. A dimension over 4096 exceeds the texture on that axis; if total tiles exceed 65,536, an all-tiles light drives CPU writes past the array. The virtual-screen clamp does not bound the normal window/scale calculation. Actual backend admission of a large window was not tested. | Ordinary resolutions and virtual resize stress stay below the boundary. | CPU dimension cases at 4096, 4097, and 5120×4096, with an all-tiles light. Require clean grid-off fallback or correctly sized storage before any writes/dispatch; removing the dimension guard must fail the CPU check. |
| L03 | P1 | Proven — two authored slots share one writer range | `src/renderer/gfx.c:211–213`; `src/renderer/gfx/constants.h:37–52,145–146`; `src/renderer/gfx/draw.c:459–461,489–495,531–537,1157–1161`; `src/renderer/gfx/shader.c:1038–1052` | The heap permits 128 authored lights, but a casting slot ≥64 is clamped to slot 63 for shadow output. With both slots occupied, the six-pass arm can clear and redraw slot 63 with the wrong light; layered draws can write into the same six layers. On the uniform path, even slots 32–63 can incur shadow work with no forward consumer. | Two-slot reuse and a 64-light non-shadowing compute row never introduce the colliding writer. | Give slots 63 and 64 disjoint blocker directions. Adding slot 64 must not change slot 63's six layers or its receiver ROI. Separately assert reported admission at slots 31/32 and 63/64, including a heap hole. |
| L04 | P1 | Proven — caster policy divergence | `src/renderer/gfx/draw.c:466–520,550–554`; `src/renderer/gfx/model.c:2087–2094`; `src/renderer/gfx/gfx_render.c:89–102`; `src/renderer/gfx/glass_contract.h:38–46` | An otherwise eligible static post-capture glass/blended model reaches the layered point-depth draw. Sun and six-pass point shadows apply `gfx_shadow_caster`; the layered path does not. Cutout still has its own per-mesh bind, so this is not a reason to disable cutout shadows. | The transparent and layered gates do not require the combined case to exercise the exclusion on both routes. | Cross glass/opaque/MASK with layered off/on. Keep the opaque positive shadow, preserve MASK holes, and require glass to match no caster. Removing only the layered caster predicate must fail. |
| L05 | P1 | Proven — missing current-write admission; GPU outcome unverified | `src/renderer/gfx/draw.c:438–444,924–944,994–998`; `src/renderer/gfx/shader.c:616–645,739–746,832,1104–1110` | A skipped depth producer does not revoke forward permission to sample. Sun admission uses the global bit; CSM selection follows authored count even if storage is absent and the producer falls back to a single map. Point admission uses shared depth ID and far, not successful production of the corresponding six layers. After a warm skip, a retained map can be sampled with changed light state. | Neither radial-depth math nor the selector test forces a missed write after a warm render. | Move a caster or light and suppress exactly one depth write. Require current shadow data or explicit lit fallback; for missing CSM storage, require the actual single-map VP/count. Fail on a warm sentinel or mismatched VP. |
| L06 | P2 | Proven — editor control has different raster semantics | `src/tools/gfx/gfx_editor.cpp:9313–9314,9438–9442`; `src/renderer/gfx/draw.c:924–944`; `src/renderer/gfx/shader.c:832`; `src/renderer/gfx/oracle_gpu.c:1149` | Turning off **sun casts shadows** alone does not disable raster sun production or standard surface sampling when `ENABLE_SHADOWS` is true. The oracle GPU path tests both flags. | Global shadows-on/off does not exercise the per-sun checkbox. | Exercise all four global/per-sun combinations on a sun-only blocker. Agree on the two controls' meanings before requiring raster, fog and oracle consumers to match that contract. |
| L07 | P2 | Proven — live Phong is cascade-0 only | `resources/shader/standard.frag:700–747,1656–1695,1928–1935,2016–2017`; `src/renderer/gfx/shader.c:624–652` | Explicit and legacy-resolved Phong both use a single cascade-0 lookup and a hard-coded `0.85` mask for both sun terms. With CSM enabled, the uploaded VP is the **near-cascade** VP, not the single-map full-scene VP. A valid blocker in an outer cascade is never queried by this branch. Authored diffuse/specular shadow weights do not reach this combine. | CSM source tokens in the unused `phong()` helper can satisfy a source assertion without proving live Phong coverage. | Put receivers on both sides of each split, including one covered only by an outer cascade. Require shadow response and a continuous transition for the supported model(s); force cascade 0 to show the far witness fail. |
| L08 | P2 | Proven — point range, far, FOV and resolution are not interchangeable | `src/renderer/gfx/light.c:227–240`; `resources/shader/common/shadow.glsl:199–217,236–259`; `resources/shader/standard.frag:1828–1829,1958–1959`; `src/renderer/gfx/shader.c:753–761,1101–1103`; `src/tools/gfx/gfx_editor.cpp:9404–9410` | Positive `shadowRange` suppresses **direct light**, not just shadows; the uniform path zeroes it for non-casters while SSBO uploads it regardless. Past `shadowFar + bias`, even a clear sample compares blocked. Capture accepts `shadowFov` while cube lookup assumes 90° (FOV canonicalized to 90° in C10, with `GX_T_POINT_SHADOW_FOV_LEGACY=1` as the authored control; `cube-projection-check` passes), and the shared array overwrites authored per-light resolution with 512. | The CPU radial test explicitly expects clear-beyond to compare blocked; that pins arithmetic, not the intended visible policy. | Use a no-blocker distance strip across range/far, repeat after `castShadows` off on both upload paths, and use off-axis blockers at six labeled face directions. Require fixed 90°/512 or a declared supported alternative; deliberately change producer FOV to prove the face test is sensitive. |
| L09 | P2 | Proven — cookie disable diverges by upload path | `src/renderer/gfx/shader.c:1101–1102,1113–1118,1183–1220`; `resources/shader/standard.frag:360–375,1843–1862,1974–1994` | A spot retaining its authored cookie flag keeps that flag in the compute SSBO when global cookies are disabled. Clearing uniform flags does not clear `L_COOKIE(i)` in that permutation. A previously bound atlas can therefore still be sampled; cold binding behavior is unverified. | Cookie upload tests cover conversion/bounds and check the uniform-clear source, not a same-process SSBO on→off transition. | Project a black/white asymmetric cookie, then disable globally without touching the light. Off must equal no-cookie on first draw on both builds. Leaving the SSBO flag set must fail; add a white-cookie identity arm. |
| L10 | P2 | Proven — authored lobe controls lack a consistent model contract | `src/tools/gfx/gfx_editor.cpp:9317–9318,9396–9403`; `src/renderer/gfx/shader.c:1007–1029,1094–1100,1152–1157`; `resources/shader/standard.frag:1647–1655,1755–1760,1878–1882,1928–1932,2010–2017`; `resources/shader/standard.vert:163–171` | In PBR, diffuse intensity scales the combined direct BRDF, specular controls do not independently scale it, and the generic lighting toggles do not gate PBR as they do Phong. Local diffuse/specular tints are authored but not in the standard light payload. Gouraud uses vertex sun/flat ambient, with no local-light loop. | Mode distinctness and remove/re-add tests do not test lobe identity, zero response, or whether enabled controls have a consumer. | Use a rough dielectric and a metal under one source at a time. Toggle each lobe/factor/tint independently; require the declared lobe-only delta or hide/label an unsupported control. Include explicit and legacy-resolved models. |
| L11 | P2 | Proven — culler is not conservative under stated inputs | `src/renderer/gfx/clusters.c:64–116,121–148,270–282`; `resources/shader/standard.frag:1776–1802,1828–1841` | The radius uses an intensity cutoff absent from direct shading, and the projected disc uses `r/depth`. For an on-axis perspective sphere at `d>r`, the silhouette extends to `r/sqrt(d²−r²)` in focal-length units, not `r/d`; an influencing sphere can cross a tile the approximation omits. The special near-plane test measures distance to the eye, not distance to the plane. | CPU/compute agreement shares this projection; one behind-camera fixture does not cover off-axis near-plane intersection or tile edges. | Compare the grid to independently projected sphere bounds and a brute-force receiver strip. Move the light sub-tile, including off-axis near-plane overlap. Keep a separate error budget for intentionally dropped attenuation tails. |
| L12 | P2 | Proven — parallax self-shadow uses a position-like sun vector and masks unrelated light | `resources/shader/standard.vert:156–159`; `src/renderer/gfx/shader.c:779–781`; `resources/shader/standard.frag:1571–1585,1884–1902,2010–2017` | At High with a height map and mode ≥2, the self-shadow ray subtracts tangent-space fragment position from a transformed **direction**. Translating identical geometry can change the direction. PBR then multiplies its accumulated sun, IBL and local light by that mask; live Phong does not consume it. | Material-map deltas prove a visible effect, not translation invariance or which light was occluded. | Translate a height-mapped receiver and camera together under fixed sun direction. Separately switch between sun-only and local-only; a raised-slope witness must change the declared direct lobe, not unrelated IBL/local input. |
| L13 | P2 | Proven — fixture coverage mismatch; load not verified | `resources/tools/golden_teapot_rgblights.json:2–3,38–75,108,184–196,260–287,600–649,1258–1689`; `src/renderer/gfx/model.h:97–102`; `src/renderer/gfx/model.c:1938–1972`; `src/renderer/gfx/light.c:395–403` | The scene description says PBR, but explicit `lightingModel: 3` selects Phong over `usePBR:true`. All three RGB lights cast, so none are eligible for LED merging. Neutral display does not disable metering; the baseline also contains moving lights, AO, fog and planar floor reflections. | Not an isolated PBR, Forward+, LED, CSM or exposure witness. | Keep the user scene intact. Derive separate fixed-light, no-meter control variants, with explicit mode and route assertions; see fixture assessment below. |

## Light transport and shadows

**Sun and CSM.** Standard raster passes the negative of the authored sun travel
direction to the shader. The shadow producer renders cascade 0 into a separate
2D target and higher cascades into array layers; when the multi-cascade
producer runs, it saves and restores the sun camera/target state
(`src/renderer/gfx/shader.c:779–781`; `src/renderer/gfx/draw.c:940–997`). PBR
chooses a cascade by reconstructed view depth and blends from the previous
cascade over 10% of the split distance times `csmBlendScale`. Phong's live path
is the exception in L07. Array and 2D PCF use normalized projected depth with
angular bias (`resources/shader/common/shadow.glsl:130–190`); point PCF uses
radial depth and world-distance bias. A numeric bias copied between those paths
is not equivalent. Gate acne and peter-panning separately: use an unoccluded
grazing receiver for self-shadow and an opaque blocker touching a receiver for
contact gap. Score both the expected shadow and a nearby anti-ROI; “more bias
makes the image brighter” is not a pass.

**Point and spot.** Standard local lighting uses
`brightness × RGB / (kc + kl·d + kq·d²)`, with model-specific lobes. Bytes are
normalized numerically and the default coefficients are `1 / 0.09 / 0.032`;
these are authored scene units, not a calibrated lumen or candela contract
(`src/renderer/gfx/light.c:69–93`; `src/renderer/gfx/shader.c:1094–1100`;
`resources/shader/standard.frag:1831–1862,1961–1994`). Spot adds cone falloff
and a projected **red-channel scalar** cookie in PBR and Phong; it is not RGB
transmission in standard shading. The shadow producer accepts any non-sun
caster and uses six cube views, including for a spot selected to cast.
`gfx_pointdepth.frag:23–25` writes radial distance divided by far;
`common/shadow.glsl:199–259` maps ±X/±Y/±Z and reprojects taps that cross a face
edge. That is good structure, not proof of placement. A useful image fixture
uses distinct asymmetric blockers in all six faces and across at least one
edge, with a deliberately swapped-face negative arm. Also include a coincident
emitter/receiver numeric case: PBR and Phong compute `delta / dist` without the
zero-distance guard present in Flat (`standard.frag:1831–1839,1961–1968,2030–2035`);
the late NaN-to-black guard is not a transport policy.

**Casters and markers.** The six-pass point and sun paths share the post-capture
glass exclusion; MASK uses a separate cutoff, so opaque and perforated depth are
both intentional. Both point routes skip an entire model when its local AABB
contains the light (`src/renderer/gfx/draw.c:509–515,567–578`). That avoids
self-occluding lamp shells but also omits real blockers in a concave or
disconnected model with an empty interior region inside its AABB. Test a lamp
shell and a disconnected baffle separately before changing that policy. Markers
are drawn from authored lights, not the merged shade list; their shader has a
visibility compression branch, so marker RGB is not a radiance measurement
(`src/renderer/gfx/draw.c:4295`; `resources/shader/standard.frag:1523–1529`).

**Copy consumers.** Keep buffer-audit **G25** as the owner of the fog copy
defect (`docs/gfx_buffer_pipeline_audit_2026-11.md:50`). At HEAD, the CSM copy
loop still issues unvalidated blits and the point-atlas code stamps before
admission/copy; the main fog CSM consumer still has a `cascadeCount > 1` setup
arm (`src/renderer/gfx/fog_volume.c:120–130,161–174,435–458`). A current fog LUT
or generation target can therefore contain lighting derived from an invalid
shadow copy. This is not a reopening of GX-I143. Reuse G25's warm
3→1/disabled/rejected-copy controls, and make the source-map production stamp
from L05 a prerequisite rather than a substitute for copy success.

## Material response

- **Ambient has separate owners.** Phong uses scene ambient color/strength,
  optional albedo and screen AO; the environment-ambient mix in the old
  `phong()` helper does not describe live Phong. PBR uses split-sum
  irradiance/prefilter/BRDF; the environment flag zeroes its gain, and the
  shader applies texture AO plus screen AO in the indirect term. Texture AO also
  multiplies the direct **sun** contribution but not the local PBR loop. The
  opt-in specular occlusion is already tracked by GX-I056 and must not be
  treated as default-on (`resources/shader/standard.frag:645–660,700–718,1640–1647,1723–1765,1878–1882`;
  `src/renderer/gfx/shader.c:1007–1029`). A baked lightmap samples UV2 and adds
  an albedo-weighted term after the selected lighting model, except for Unlit;
  it is not an automatic replacement for ambient or dynamic diffuse
  (`standard.frag:458–462,2061–2064`). A neutral UV2 chart should exercise
  zero/half/unit strength under identical HDR input, plus Unlit and missing-UV2
  controls.
- **BRDF claims need a boundary.** PBR uses GGX/Smith/Schlick and
  `kD = (1−F)(1−metalness)` for the direct split. That is not an end-to-end
  energy bound covering authored F0/specular tint, scaled IBL, additive
  lightmaps, rim, emissive, and reflection/refraction. Phong is an artistic
  reflection-vector lobe: metalness acts as a specular gain and its
  Fresnel-like factor depends on `V·R`, not a matched PBR Fresnel model
  (`standard.frag:674–694,1357–1378,1647–1648,1884–1902`). Use unclipped HDR
  wedges for metalness endpoints, roughness sweep, grazing specular and
  dielectric diffuse; do not use equality across lighting models as the oracle.
  The API already narrowly describes bounded reflection as **not** a full
  energy-conserving BRDF (`docs/api_reference.md:272–275`).
- **Normal and height spaces.** The vertex basis includes tangent handedness and
  a missing/degenerate tangent fallback. Live Phong transforms the sun into the
  shading basis; point-shadow angular bias and IBL cube lookup use world-space
  normals. The fixes for non-unit and non-finite normals in GX-I125/GX-I129 are
  not reopened. The remaining checks are interpolation on curved surfaces,
  mirrored UVs, non-uniform transform and the distinct parallax vector in L12.
  Use a direction-labeled light rig and a flat normal-map identity arm, not
  merely “not black” (`resources/shader/standard.vert:119–159`;
  `resources/shader/standard.frag:1610–1614,1713–1724,1865–1874,1909–1919,1997–2006`;
  `docs/ideas.md:173,177`).
- **Emissive, rim and transmission are not light sources.** The additive
  emissive term is evaluated before the shared reflection/refraction stage in
  PBR, after those stages for other models. Rim is an additive PBR look term at
  supported quality. Refraction/color transmission is a screen-background
  operation, not colored shadow transport; Unlit skips the receiving operations
  but still keeps emissive/alpha/fog/display (`standard.frag:1884–1903,2052–2085`).
  The reflection and stained-glass work should remain the owners of that
  transport. Use an emissive-only dark room to distinguish emission from scene
  illumination and a separate backlit panel to test tinting.
- **Color interpretation.** Treat albedo and emissive as color and
  normal/height/ORM/AO as data. The existing opt-in `gltfColorDecode` contract
  covers the former without changing the latter; the user fixture does not set
  it. This is a legacy interpretation choice for the fixture, not a new C1
  finding. Read pre-display HDR for additive-light assertions; Neutral clamps
  and gamma-encodes when enabled, so an equal final image does not establish
  equal radiance (`docs/api_reference.md:310–317`;
  `docs/gfx_color_systems_audit_2026-11.md:95–119,178ff`).

## Enablement and lifecycle

Defaults and preferences are not proof of execution. Standard startup has
shadows, point shadows and cookies off, while clustered lighting defaults on
and environmental ambient is enabled subject to policy
(`src/renderer/gfx/load.c:112–142,265–266,388–419`). Directional and point
producers are separate. Layered point shadows additionally require the GL
capability and instancing and fall back when the scene contains skinned meshes
(`src/renderer/gfx/draw.c:415–434,463–467`). Ordinary feature closure and
quality are separate: explicit PBR resolves to Phong at Low without mutating
the model; the legacy precedence is retained. `shaderQuality` is the relevant
shader tier, not a guarantee that the contents of a named quality preset ran
(`src/renderer/gfx/model.c:1938–1972`; `src/renderer/gfx/shader.c:1338–1374`).

The engine advances light orbits before building the transient LED shade list,
and ordinary shading data uses heap-indexed slots with zero-filled holes. The
uniform path caps at 32 slots, the compute path uses 64 × seven `vec4` records,
and terrain/fog have smaller consumer budgets. The standard UBO is not the live
light-state path. Those are bounded ordinary uploads; they do not solve stale
grid bits or the out-of-budget shadow writer (`src/renderer/gfx/update.c:851–866`;
`src/renderer/gfx/shader.c:559–564,1032–1176`; `src/renderer/gfx/terrain.c:552–554,604–606`;
`src/renderer/gfx/constants.h:187–189`). Distinguish **authored**,
**shading-admitted**, and **shadow-admitted** slots in traces and editor
diagnostics. Trace the per-view grid separately: moving the main build earlier
is necessary but not sufficient for a planar or probe view. Until a grid is
known to belong to that consumer, use bounded non-clustered iteration.

Standard hot reload has a location requery and sampler rebind callback; point
depth caches program-specific locations on its load/stale route
(`src/renderer/gfx/shader.c:432–451,1338–1374`;
`src/renderer/gfx/update.c:893–923`). This is not evidence of successful link,
compatible reflected array sizes, or a matching light/depth producer after every
reload. Extend the existing shader-admission work with one cold-off→on and one
reload-first-draw lighting witness: effective quality/model, admitted program,
light span, occupied layers, sampler types and current generation. Do not assume
the source contains a usable interface just because an identifier exists.

Preset load marks the cookie atlas dirty and resets several temporal products
(`src/renderer/gfx/schema.c:1686–1706`). That is not a replacement for consumer
checks on tile-grid and shadow generations. For scene switch A→B, B→empty and
resize, require first-consumer correctness, not merely eventual recovery.

## `golden_teapot_rgblights.json` assessment

**Untracked user work; inspected as text, not edited or committed.** Its
top-level `models`, `lights`, `textures` and camera shape corresponds to the
preset schema; the named teapot, checkerboard and brushed-normal files exist in
the tree. No structural omission was found that would prevent the three
authored lights from being described to the loader. That is a source/schema
assessment, not a parser or asset-load pass
(`src/renderer/gfx/schema.c:151–158,1183–1194,1653–1669`).

| Aspect | What the fixture actually supplies | What it cannot establish |
|---|---|---|
| RGB lights and shadows | Exactly three type-1 points, pure red/green/blue, brightness 8 each, identical attenuation, 512 slices, 90° shadow FOV, far 50, range 0, `castShadows:true`; global point shadows on and layered off. All three have live orbits (`resources/tools/golden_teapot_rgblights.json:38–44,1258–1685`). | Three lights fit both forward budgets and do not exercise holes, overflow, a removed caster, all six face directions, point FOV mismatch, spot or cookies. Orbits need a fixed tick/phase or should be paused for a deterministic baseline. |
| LED merge vs Forward+ | Both scene flags are on (`:55–56`). | The three casters are ineligible for LED grouping; no eligible LED group is authored. A tile grid can build, but neither authored receiver selects the live PBR grid consumer. A flag or allocation trace is not execution evidence. |
| Sun/CSM | Global sun shadows enabled, two cascades requested; sun brightness 0, `castShadows:false` (`:38,121–128,260–287`). | Under L06 the raster may still produce sun depth; zero sun radiance and Phong receivers make this a poor test of visible solar shadowing, outer layers or transition blending. Volume fog is off, so there is no fog shadow-copy witness either (`:82`). |
| Material | Teapot is gold-tinted **Phong** (`:600–639`), regardless of the legacy alias. Its injected normal index 0 names the sole texture. Although the stored `hasNormalMap` is false, the main mesh path resolves actual bindings and updates map flags, so the flag alone is not proof that normal mapping is off (`src/renderer/gfx/model.c:634–686,2611–2618,3202`). The floor resolves legacy Phong and has an active planar reflection request (`:1037–1054,1117–1127`). | No explicit PBR, height-map or detail-height witness, emissive, lightmap, cutout, or transmission receiver. The floor can show reflected lighting as well as its own direct lighting. Normal-path proof requires a valid slot and a bound-map trace or an explicit normal-off comparison; copying the model without its texture table makes index 0 unsafe as a dependency. The `path` exists, but a preset round trip and successful texture bind were not verified. |
| Display/exposure | Neutral on, Raw off, gamma on, bloom off, `state.exposure ≈ 1.36`, `bloom.exposure = 1`, `autoExposure:true`; fog, GTAO and 4× MSAA requested (`:37–75,89,108–119,184–209`). | The 1.36 value is upstream scene gain, not the manual display exposure. On an admitted HDR route the meter can run even without bloom; Neutral does not freeze it (`src/renderer/gfx/bloom.c:78–94,164–177,437–445`). Requested state is not an HDR route or MSAA execution assertion. |

**Supplementary local load check (ad hoc, not part of the audit).** A separate
`--gfx-editor` run with `GX_GFX_PRESET_LOAD=resources/tools/golden_teapot_rgblights.json`
loaded the preset successfully (`GFX_PRESET: Preset loaded`) and created a
512×512 point-shadow array with 384 layers. The loader warned that
`models[1].params.lightingModel` is absent and retained the default; the
teapot explicitly resolves to Phong. The run was not an admission gate and did
not establish any visual or shadow-correctness claim.

**Recommended derivative controls, not edits to the user fixture:** use fixed
camera/light poses, verified HDR route, no meter, scene/display gain 1, and a
matte neutral receiver. Capture dark baseline, each primary alone, and all
three together; compare baseline-subtracted **linear** ROIs against the sum and
require a positive response for each primary. Toggle markers alone and require
the receiver ROI to stay unchanged. Add one opaque blocker per isolated casting
arm and require its loss to affect that light's channel, not the other two. Use
a separate explicit-PBR arm for Forward+, and a separate same-chroma, close,
non-casting, no-cookie light group for LED merging. Leave the original as the
presentation/demo arm.

## Gate coverage

The table describes the assertions in the checked-in scripts, not results at
this HEAD.

| Existing gate or check | Evidence it is designed to provide | Limit |
|---|---|---|
| `gfx-light-check`, `gfx-art-light-check`, `gfx-shadow-check` | PBR/Phong response for two slots, PBR backface isolation, reuse, editor light ownership and point-shadow placement/bias ROIs (`Makefile:2019–2049`; `scripts/gfx_light_check.py:118–145`; `scripts/gfx_shadow_check.py:486–507,698–807`). | No full slot-boundary or warm rejected-write cases. GX-I129 records that the four-axis/acne check failed identically before and after that fix (`docs/ideas.md:177`); confirm its baseline before treating it as green or as evidence against the fix. |
| `transparent-shadow`, `cutout-shadow`, `layered-shadows` | Glass vs no-caster under sun/point, opaque vs cutout under cutoff changes, and exact layered vs six-pass output for the gated fixtures, with a layer-activation marker (`gates.toml:1208–1226,1488–1494`; `scripts/transparent_shadow_check.py:267–297`; `scripts/cutout_shadow_check.py:347–379`; `scripts/gfx_layered_shadows_check.py:94–145`). | Run the *crossed* caster/route matrix; equality and a route marker alone are not an independent proof that a shadow exists or occupies the right layer. |
| `point-shadow-depth-check`, `csm-contract-check` | Point radial encoding/decoding and bias/error witnesses from native math plus source checks; CPU CSM selector/fade and projection cases (`scripts/point_shadow_depth_check.py:38–59,62–109`; `scripts/csm_contract_check.py:39–55,61–109`). | No GPU raster coverage, depth quantization, live Phong cascade selection, wrong-cascade negative image, or current copy/attachment proof. |
| `light-culling-specular`, `compute-feature-check`, `led-cluster` | Fixed behind-camera PBR specular and clustered/unclustered image comparison; 64-light compute/CPU grid parity plus separate GL33 comparison; LED 8→1, chroma/extent splits, cookie bypass and exact repeat (`scripts/light_culling_specular_check.py:97–122,154–171`; `scripts/compute_feature_check.py:115–168`; `scripts/led_cluster_check.py:110–162`). | Add route admission at the consuming draw and an independent geometry oracle. Author `ENABLE_CLUSTERED` differently in the on/off presets as well as tracing the route: the existing specular fixture authors `true` in both and requests off via `GX_NO_CLUSTER`; the init env assignment and schema field are separate writers (`scripts/light_culling_specular_check.py:86–93,109`; `src/renderer/gfx/load.c:265–266`; `src/renderer/gfx/schema.c:787`). Compute parity with shared projection does not prove correctness. |
| `lighting-model`, `material-maps`, `phong-ambient`, lightmap checks | Five-model resolver/round-trip and teapot ROI checks, a real teapot normal-map/black-pixel regression, focused Phong ambient check, and UV2/baker contract with advisory live lightmap review (`gates.toml:648–677`; `scripts/lighting_model_check.py:106–187`; `scripts/material_maps_check.py:194–218,250–272`; `Makefile:2084–2099`). | These do not isolate per-light diffuse/specular controls, TBN handedness, indirect/direct AO ownership, color clipping, or parallax translation invariance. |
| Cookie upload, fog-light, and feature/shader admission | Cookie tests run native conversion/bounds cases on both compile arms and inspect uniform-clear source; fog-light checks relative sun/color/point/shadow response; existing shader checks cover selected compile, route and capability assertions (`scripts/test_gfx_cookie_upload.py:181–231`; `scripts/fog_light_check.py:71–87`; `docs/gfx_shader_admission_audit_2026-11.md:53–67`). | None proves SSBO cookie off→on→off, live shadow/copy generation, or lighting-specific first-draw binding across a program or resource change. |

For new gates, pair the **route assertion** with a nonzero positive witness, a
zero or neutral control, and a repeat after a state transition. Prefer fixed,
linear HDR readbacks for light math; use depth/layer readback plus a localized
receiver ROI for shadows. Mutate one ownership condition at a time so a failure
identifies the boundary rather than just a changed whole image.

## Remediation queue

1. **Bound first, then schedule.** Guard tile dimensions and slot access before
   grid writes/fetches (L02), and reject out-of-budget shadow writers instead of
   clamping (L03). Then build/admit the grid against the consuming view,
   dimensions and light generation, with a bounded direct-loop fallback (L01).
   Keep LED grouping independent of tile culling.
2. **Make shadow admission explicit.** Publish the actual current sun map/VP/count
   and per-slot point layer coverage; use neutral visibility on skipped or
   rejected writes (L05). Consume this contract in G25's copy path and require
   separate copy success. Share the existing caster predicate in both point
   routes and add the crossed cutoff/glass gate (L04).
3. **Define the exposed transport knobs.** Decide global vs per-sun semantics,
   whether live Phong supports CSM or declares single-map-only, and separate
   illumination range from capture/far semantics (L06–L08). Fix cookie global
   admission in both upload paths (L09). Gate the authored/effective values
   before changing existing looks.
4. **Constrain approximation and material claims.** Make the projected bound
   conservative for the chosen support radius and document the attenuation-tail
   budget (L11). Establish model-specific lobe/AO semantics and repair the
   directional parallax invariant before changing default appearance (L10, L12).
5. **Keep demo and control assets separate.** Preserve the untracked scene;
   propose the small deterministic derivatives described above (L13). Extend
   existing gates where possible rather than adding another aggregate screenshot
   gate.

## Not verified

- No actual shader link/reflection output, GL errors, FBO completeness, driver
  state, depth quantization, cube-face placement, acne/peter-panning,
  large-window backend admission, or runtime failure on any listed trigger.
- The audit itself did not load the fixture. A separate ad-hoc editor-path load
  reported success but did not verify visual output, texture decode, animation
  phase, HDR/Neutral route, auto-exposure value, shadow coverage, LED count, or
  exact-image repeat.
- No same-process transition or cross-device measurement for GL 3.3/4.3,
  CPU/compute culling, layered vs six-pass shadows, camera/probe views, or
  scene/preset/resize transitions.
- Prior audits remain authoritative for their own scopes: G01–G27 for general
  buffer ownership; color, reflection/normal, sky, shader admission and
  raymarch correctness for their respective issues. No GX-I140–GX-I147 fix is
  reopened here. G25 remains a separate shadow-input copy issue; L05 covers the
  upstream surface producer/consumer contract.
