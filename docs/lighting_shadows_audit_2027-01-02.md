<!-- [ai: idea=GX-I366] read-only GPT-6.3 Astra lighting/shadows correctness, performance and stencil-shadow audit at e1551498. -->
# Lighting and shadows audit — 2027-01-02

Scope: published `main` at `e1551498` (`e15514980a088cda1bb7db7c42704184ca7fc70d`).
Read-only source review of raster sun/CSM, point and spot shadow production
and sampling, caster classification, transient light upload paths, material
light response, editor controls and quality/preset lifecycle. Two
`openai/gpt-6.3-astra` review passes were used: a correctness pass and a
parallel performance pass. No build, unit test, live gate, GPU capture or
fault-injection run was performed for this audit report. Findings describe
source-proven behavior under the stated trigger unless explicitly labelled a
hypothesis. The report does not itself fix any finding; the disposition section
records which items were selected for the first implementation slice.

**Correctness result: 0 P0 / 4 P1 / 9 P2 / 1 P3.**
**Performance track: candidate P1/P2 findings listed separately below.**

## Executive summary

- **Local point-shadow casters have two proven correctness holes.** Opaque
  skinned casters take the legacy generic point-depth draw, whose VAO fast path
  never enables the per-mesh skinning switch, so the shadow can render the bind
  pose or collapse instead of the animated pose. Mixed-material GLB `BLEND`
  primitives also leak into six-pass and layered point/spot shadow draws even
  though the model-level caster predicate passes and sun depth already excludes
  primitive-level blend.
- **Direct-light transport is coupled to shadow coverage.** A positive
  `shadowRange` removes the entire local light beyond the range in the active
  Phong and PBR paths, and a receiver beyond the point capture `shadowFar`
  compares as fully blocked. Uniform and compute-SSBO upload paths also
  disagree on shadow/cookie admission and capacity.
- **Sun/CSM projection is origin- and static-frustum-bound.** The sun shadow
  camera stays aimed at the origin, single-cascade extent is an origin-centred
  AABB half extent, and multi-cascade extents are derived from split distance
  and main-camera FOV rather than the translated scene centre or travelling
  camera. Moving the scene or camera out of that fixed volume loses shadows.
- **Several lighting controls do not match their UI or model contract.** Live
  Phong samples only cascade 0 and a hard-coded shadow weight; the sun
  `cast shadows` checkbox does not gate raster production; editor local
  directional lights are shaded and shadowed as point lights; PBR ignores
  authored local diffuse/specular lobe controls; parallax self-shadow depends on
  world translation; cookie atlas rects do not match sub-cell image sizes.
- **Performance work should start with the repeated shadow and cluster work, not
  micro-optimizations.** The largest candidates are full forward-shader setup
  inside sun depth passes, per-face/per-light caster traversal and transform
  recomputation, the fixed full point-shadow array/whole-array layered clear,
  unconditional predecessor-cascade PCF, and publishing a Forward+ grid before
  storage/upload/dispatch success.
- **Stencil shadow volumes are not ready for a general default path.** They are
  only a plausible narrow opt-in experiment for validated closed static opaque
  meshes under one supported light; they need a packed depth/stencil target,
  explicit RHI stencil operations, edge/extrusion robustness and isolated light
  composition. Existing shadow correctness and the GX-I213 work should stay
  first.

## Findings

Paths are relative to the repository root. Line references are against
`e1551498`.

| ID | Severity | Status / evidence class | Primary locations | Symptom | Proposed control |
|---|---|---|---|---|---|
| P1-1 | P1 | Proven — draw routing and backend fast path | `src/renderer/gfx/draw.c:1174-1189`; `src/backend/raylib/raylib_wrappers_model.c:597-635`; `src/renderer/gfx/model.c:2224-2241,2469-2492` | Opaque skinned models in the six-pass point-shadow producer use `gX_Model_Draw_Parameters` because only cutout is routed to the per-mesh raw loop. The generic backend switches `gX_UseSkinning` and binds bone attributes only inside the failed-VAO fallback (`rlEnableVertexArray` false); loaded meshes use the VAO fast path, so the point-depth shader keeps skinning off and can render bind pose/incorrect animation. Layered shadows explicitly fall back for skinned models, but that fallback lands in this broken six-pass route. | Route skinned models through the existing per-mesh point-shadow draw (`PointShadow_DrawMeshes`/`MeshSkinning`), upload the bone palette, and require animated receiver masks to follow pose on both six-pass and layered-requested runs. |
| P1-2 | P1 | Proven — shader and upload contract | `resources/shader/standard.frag:904-963,2160-2213,2321-2377`; `src/renderer/gfx/shader.c:1244-1267,1400-1424`; `resources/shader/common/shadow.glsl:236-259` | `shadowRange > 0` skips the entire direct light contribution in active PBR, PBR-Phong/fallback and Phong loops, not just shadow lookup. Beyond the point capture `shadowFar`, a clear receiver still compares `currentDepth > stored * farPlane` and becomes fully shadowed, darkening direct light. Uniform and SSBO paths also disagree: SSBO carries cookie/range bits without the global-cookie/current-shadow gating used by the uniform path. | Keep range/far as shadow-only inputs: inside range/far sample shadows, outside treat as lit/fallback without deleting direct light; align far/range/cookie flags across uniform and SSBO upload from the current admitted shadow tuple. Test distance strips across range/far with both paths and castShadows off. |
| P1-3 | P1 | Proven — primitive classification | `src/renderer/gfx/draw.c:1037-1067,1140-1190`; `src/renderer/gfx/model.c:2264-2297,2435-2492`; `src/renderer/gfx/glb_loader.c:1202-1221,1370-1401` | `gfx_shadow_caster` only sees model-level refraction/blending/opacity. A mixed-material GLB with `enableBlending=false` passes it, then every primitive is drawn into six-pass or layered point-depth; the main draw's per-primitive `primitiveBlend` exclusion was only applied to the sun depth/main prepass, not local shadows. `BLEND` primitives therefore cast opaque point/spot shadows. | Share the per-primitive GLB blend classification and skip `BLEND` primitives in both six-pass `PointShadow_DrawMeshes` and layered `PointShadow_DrawInstancedMeshes`; keep opaque and `MASK` cutout primitive shadows. Verify positive opaque/MASK shadows and zero shadow delta from the blend primitive on both routes. |
| P1-4 | P1 | Proven — projection construction | `src/renderer/gfx/update.c:1347-1419`; `src/renderer/gfx/light.c:455-481`; `src/renderer/gfx/camera.c:29-43`; `src/renderer/gfx/draw.c:1772-1869` | The sun camera target remains the initialized origin. Single-cascade `sceneSize` uses only the uncentred world AABB width/depth, ignoring rotation and translated centre; CSM cascade extents use split distance × main-camera FOV, not the camera's current position/travel. Ortho projection is therefore centred near the origin and can clip a translated scene or a camera that travels away from it. | Build the CSM volume around the translated scene/camera frustum in light space, include rotation, and validate projection coverage while translating a blocker/receiver pair and moving the camera across cascades. |
| P2-1 | P2 | Proven — live Phong shader branch | `resources/shader/standard.frag:2258-2270,2379-2382` | The active `lightingModel == 3` Phong branch samples only `shadowMap` with `fs_in.lightspaceFragPosition` (cascade 0) and applies a hard-coded `1.0 - shadow * 0.85`; with CSM it uses the near-cascade VP and never queries outer cascades. The fuller cascade helper in the unused helper path does not prove live coverage. | Put receivers in all cascade bands and require shadow response/transition from the live Phong branch; test authored shadow diffuse/specular weights rather than the constant 0.85. |
| P2-2 | P2 | Proven — partial prefix and split semantics | `src/renderer/gfx/draw.c:1872-1881`; `src/renderer/gfx/shader.c:1284-1328`; `resources/shader/standard.frag:1976-2010` | A partially admitted CSM prefix publishes `sunCascades = admitted` but uploads the full authored `csmSplits`; PBR selects farther distances using split thresholds and clamps to an admitted layer (the layer-1 branch has no `cascadeCount >= 2` guard) instead of switching to the single-map fallback. Partial failure can therefore sample a near cascade outside its coverage. | Define explicit partial-prefix policy (fail to single map or clamp split upload with coverage); exercise forced failure at layers 1, 2 and 3 with far receivers and exact VP/split assertions. |
| P2-3 | P2 | Proven — upload-path divergence | `src/renderer/gfx/shader.c:1244-1267,2031-2074`; `resources/shader/standard.frag:444-447,461-464` | Compute SSBO packs cookie bit `(light->cookieEnabled ? 4 : 0)` and cookie rect regardless of global `ENABLE_COOKIES`/atlas readiness; the uniform path clears cookie flags when global cookies are off or atlas is unavailable. Turning global cookies off can therefore leave the SSBO path sampling a retained atlas. | Gate SSBO cookie bit/rect with the same global-cookie and atlas-ready predicate as the uniform path; test same-process on→off transition and atlas-unready control on both builds. |
| P2-4 | P2 | Proven — atlas geometry | `src/renderer/gfx/shader.c:2096-2188` | `CookieAtlas_Rebuild` assigns every light a full 256×256 cell rect, but uploads an image of arbitrary `width × height` at the cell origin without resizing or adjusting the rect. Smaller/non-square cookies sample white/unwritten cell texels or stretch; only the top-left sub-rect contains the authored image. | Scale or pad each cookie into its cell and/or derive the rect from the uploaded image dimensions; test 1×1, non-square and 256×256 cookies with an asymmetric pattern and edge projections. |
| P2-5 | P2 | Proven — non-conservative projection | `src/renderer/gfx/clusters.c:105-159,253-330` | Light sphere coverage uses a small-angle `radius * projScale / depth` disc instead of the conservative silhouette `radius / sqrt(depth² - radius²)` and checks behind/near-plane reach using eye distance to the sphere centre rather than distance to the near plane. Off-axis or near-plane-overlapping spheres can miss tiles that contain lit fragments. | Compare tile masks against an independently projected conservative bound and brute-force receiver strip; move a sphere off-axis and across the near plane and require all lit tiles, with a documented attenuation-tail budget. |
| P2-6 | P2 | Proven — control does not gate raster path | `src/tools/gfx/lights_panel.cpp:76-80`; `src/renderer/gfx/update.c:1429-1435`; `src/renderer/gfx/draw.c:1753`; `src/renderer/gfx/shader.c:1339-1341`; `src/renderer/gfx/oracle_gpu.c:1198,1285` | The UI checkbox writes `sun.castShadows`, but raster sun production gates only on `ENABLE_SHADOWS` and the shader enables sun shadows from `ENABLE_SHADOWS && sunShadowCurrent`; the oracle path does test both. Toggling the checkbox alone does not change raster shadows. | Decide and enforce one contract across raster, fog and oracle for the four global/per-sun combinations; add a sun-only blocker matrix witness. |
| P2-7 | P2 | Proven — local directional conflation | `src/tools/gfx/lights_panel.cpp:127-150,182-204`; `resources/shader/standard.frag:2148-2214,2309-2377`; `src/renderer/gfx/draw.c:948,2117`; `src/renderer/gfx/light.c:483-505` | The editor allows local heap lights with `type = 0` ("directional", including the 3-point studio buttons), but local shading treats every non-spot light as a point light using `pos`/attenuation and the point-shadow producer builds cube faces/matrices for any non-sun caster. The authored `dir` is ignored for these lights. | Either disallow/wrap local directional lights as sun lights or implement directional local shading without point attenuation/cube shadow; add an editor creation witness and directional-vs-point shading check. |
| P2-8 | P2 | Proven — PBR lobe control mismatch | `src/tools/gfx/lights_panel.cpp:190-198`; `src/renderer/gfx/shader.c:1980-2010`; `resources/shader/standard.frag:2150-2214,2216-2223` | PBR local radiance uses `L_BRIGHT * L_COLOR * L_DIFF(i)`; `L_SPEC(i)`, per-light diffuse/specular tints and the generic lighting diffuse/specular toggles do not separately drive the PBR BRDF, while Phong applies them. `specularFactor` is uploaded but has no PBR consumer. | Define which controls are supported per lighting model; either apply them to PBR direct lobes or label/disable unsupported controls. Test lobe-only zero/delta behavior on PBR and Phong. |
| P2-9 | P2 | Proven — translation-dependent parallax shadow | `resources/shader/standard.vert:189-193`; `resources/shader/standard.frag:1874-1879,2216-2218` | `tangentLightPosition` is `matTNB * lightPosition` (a transformed direction-like vector), and `tangentFragPosition` is `matTNB * fragPosition`; subtracting them in the fragment shader makes the self-shadow ray depend on world translation. Moving receiver and camera together under a fixed sun direction can change the parallax shadow. | Pass tangent-space light direction separately from object/world position; test translation invariance and separate sun-only/local-only occlusion attribution. |
| P3-1 | P3 | Proven — per-light resolution overwritten | `src/renderer/gfx/light.c:394-407`; `src/renderer/gfx/draw.c:984` | All point lights share one point-shadow array whose size is global; `gX_AttachPointShadowToArray` overwrites `light->shadowSize` with the global `pointShadowSize`, so the editor's per-light shadow resolution slider has no effect for casters. | Document the shared-atlas resolution contract and hide/label the per-light control, or allocate per-light regions when supported. |

## Finding details

### Local point/spot casters and transport

- **P1-1 (skinned opaque casters).** `gX_RendererGFX_PointShadow_Draw` only
  routes models with `gX_RendererGFX_Model_PointShadow_NeedsCutout` through the
  per-mesh raw loop. Ordinary skinned models use `gX_Model_Draw_Parameters`,
  which reaches `raylib_Mesh_Draw`; the `gX_UseSkinning` uniform and bone
  attributes are configured only in the fallback branch after
  `rlEnableVertexArray` fails. Uploaded meshes have a VAO, so the point-depth
  program never enables skinning. `PointShadow_DrawMeshes` already contains the
  bone upload, `MeshSkinning` switch and raw draw needed by the fix; layered
  mode also already excludes skinned models through `AllStatic`. The missing
  piece is selecting that path for skinned (and primitive-blended) models and
  proving pose-following shadows.
- **P1-3 (mixed-material GLB blend leak).** The model-level
  `gfx_shadow_caster` predicate is necessary but not sufficient for a mixed GLB:
  `hasBlendedMaterials` and per-primitive `blendOpacity`/`alphaMode` are resolved
  per primitive in `gX_RendererGFX_Model_Draw` (including `primitiveBlend` for
  SSR/planar prepasses), while the point-shadow six-pass and layered loops only
  apply the model predicate. A blend primitive in an otherwise opaque model
  therefore writes opaque depth into the cube array. Sun depth already skips
  `primitiveBlend` primitives in `depthMode`; local shadows need the same shared
  classification, while `MASK` cutout and opaque primitives stay casters.
- **P1-2 (far/range contract).** `gX_PointShadow_PCF` compares radial distance
  against `stored * farPlane`. Geometry outside the producer far plane has no
  depth sample or is clipped, so any visible fragment beyond `shadowFar` sees a
  clear depth of 1 and compares blocked when `currentDepth > farPlane`. At the
  same time, shader loops `continue` on `worldDist > shadowRange`, deleting the
  light's direct contribution. The editor description calls these shadow
  controls; the visible contract currently conflates light reach and shadow
  lookup. The SSBO path additionally packs `d[18]` cookie/cast bits and
  `d[24..27]` cookie rects independently of global cookie state, diverging from
  the uniform path's cleared flags.

### Sun/CSM

- **P1-4 (origin-bound projection).** `update.c` computes the single-cascade
  extent from world-space AABB half-widths around the origin without subtracting
  the scene centre or accounting for rotation, then `Light_Update` derives the
  sun camera position from that target and direction. CSM splits use
  split distance and the main camera's FOV for half-extent, again without the
  camera's world position, so camera travel and translated scene content move
  outside the captured ortho volume while the light target stays at the origin.
- **P2-1 (live Phong cascade-0-only).** The live `lightingModel == 3` branch
  samples `shadowMap` at `fs_in.lightspaceFragPosition`; in CSM mode that is
  cascade 0's VP, so outer-cascade receivers see near-cascade data. The combine
  uses `1.0 - shadow * 0.85` rather than authored shadow bias weights. The older
  helper containing a cascade loop is not the executed path.
- **P2-2 (CSM split/partial prefix).** `Draw_Shadow` publishes `admitted`
  cascades after a partial layer failure, while `shader.c` still uploads all
  `csm.splits[0..2]` and a shader path selecting `csmVP[1]` when
  `vDist > csmSplits.x` without an explicit `cascadeCount >= 2` guard in the
  PBR branch. A failed cascade 2/3 can therefore leave far receivers clamped to
  the last admitted layer rather than using the single-map fallback or a valid
  bounded split.
- **P2-9 (parallax translation leak).** The vertex shader transforms
  `lightPosition` and the fragment position into tangent space; because one
  operand is a transformed light vector rather than a point relative to the
  receiver, subtracting them mixes world translation into the height-map ray
  direction. Translation invariance is the required control.

### Light controls and upload paths

- **Cookie toggle and atlas (P2-3, P2-4).** Uniform upload clears
  `lightsCookieEnabled` when `ENABLE_COOKIES` is off or the atlas is not ready;
  SSBO stores bit 4 from `light->cookieEnabled` and rects independent of global
  state. The atlas rebuild writes each image into a full-cell rect at the cell
  origin without scaling or cropping, so smaller/non-square textures leave
  white/unwritten cell texels in the sampled rectangle.
- **Sun checkbox and local directional lights (P2-6, P2-7).** The sun checkbox
  updates `gfx->sun.castShadows`, while raster production/sampling uses
  `ENABLE_SHADOWS` and admitted frame state; the oracle checks both. Local heap
  lights can be authored as `type = 0` from the editor and studio buttons, but
  local shading and point-shadow production treat all non-spot lights as
  positional point lights, ignoring `dir`.
- **PBR lobe controls and shared point resolution (P2-8, P3-1).** PBR local
  radiance consumes diffuse factor only (through `L_DIFF`) and ignores specular
  factor/tints; `lights_panel` still exposes those controls. The point-shadow
  array uses a global resolution and overwrites each caster's `shadowSize`.
- **Forward+ coverage (P2-5).** The cluster builder's projected disc uses a
  small-angle `radius/depth` approximation and an eye-distance near-plane test;
  it is not conservative for large or near-plane-crossing spheres.
  `standard.frag` trusts the grid bits for PBR local loops.

## Performance track

These are optimization candidates, separate from the correctness counts. They
were identified by source inspection only; no timing or GPU profiling was run
for this audit.

| ID | Candidate | Evidence | Suggested measurement / change |
|---|---|---|---|
| R1 | Forward+ grid is published fresh before storage/upload/dispatch success | `src/renderer/gfx/clusters.c:392-530`; `src/renderer/gfx/shader.c:1928-1932` | Validate compute shader, grid texture/shader buffer updates, GL errors and dispatch completion before setting `gridValid`/tiles; until then consumers fall back to bounded direct loops. Profile time spent in cluster build and SSBO upload separately. |
| R2 | Sun depth passes run full forward-shader preparation | `src/renderer/gfx/gfx_render.c:93-108`; `src/renderer/gfx/draw.c:1772-1869` | `Render_Draw` calls `gX_RendererGFX_Shader_Update(&gfx->shader)` and uploads forward view/projection state for each depth pass, even though only the depth shader is consumed. Add a depth-only draw entry that skips forward shader/uniform work and measure shadow pass vs forward pass. |
| R3 | Fixed full point array and whole-array layered clear | `src/renderer/gfx/light.c:275-391`; `src/renderer/gfx/draw.c:2098-2114` | Storage is allocated from a fixed array size/cap and layered mode clears every layer of the shared array each frame even when few lights are admitted. Size to admitted active layers, track active layer ranges, and clear only target layers/ranges; measure multi-light shadow GPU time. |
| R4 | Repeated caster traversal, TRS and inverse recomputation | `src/renderer/gfx/draw.c:1037-1068,1140-1170` | Each light/face loops all loaded models and recomputes the same TRS and inverse matrix; containment tests repeat per face. Cache per-frame model transforms and per-light caster visibility/classification once, then draw per face/layer. |
| R5 | Unnecessary predecessor-cascade PCF outside the blend band | `resources/shader/standard.frag:878-895,1988-2001` | Upper-cascade fragments always sample the previous cascade before `smoothstep` chooses zero blend far from the split boundary. Sample predecessor PCF only near the blend band (or use a tighter split query) and measure fragment/tile cost on cascade-crossing views. |
| R6 | Shadow acceptance GL-error/state gaps | `src/renderer/gfx/draw.c:944-1210,1750-1930`; `src/renderer/gfx/shader.c:1189-1210` | Producer checks FBO completeness and draw rejects, but raw pass setup/viewport/program/attach transitions are not uniformly drained or validated for pending GL errors before publishing stamps. Add a bounded validation wrapper (state save/restore plus error drain delegating to RHI) so acceptance work can be measured without per-draw `glGetError` cost. |
| R7 | Cluster/LED and cube-cache signature overhead | `src/renderer/gfx/light.c:630-850`; `src/renderer/gfx/clusters.c:338-530`; `src/renderer/gfx/draw.c:2520-2650` | Transient light merge/gating and cube cache hashing walk state/lights repeatedly per frame; cache expects static/unchanged shadow tuples and skip full grid rebuild when unchanged. Profile CPU time per frame on small and 64-light scenes. |
| R8 | No shadow-heavy benchmark | `scripts/*_shadow*`; `docs/lighting_systems_audit_2026-11.md` | Existing gates assert masks and byte identity, not throughput. Add an opt-in benchmark fixture with multiple casting point/spot lights, CSM cascades, layered/six-pass modes and a fixed camera; record CPU/GPU p50/p95 and draw submission counts separately from admission gates. |

## Stencil shadow volumes assessment

Stencil shadow volumes could deliver hard, pixel-sharp silhouettes, but the
repository's current shadow architecture does not make them a cheap drop-in:

- **Geometry contract:** reliable closed manifold edge extraction and
  degenerate/non-manifold handling are required; arbitrary GLB assets, skinned
  meshes, cutout cards and transparent blend primitives are not suitable
  default volume casters.
- **Target/state contract:** the renderer currently uses depth-only shadow
  targets; stencil volumes require a packed depth/stencil render target, explicit
  stencil test/write operations, depth-fail/increment wrapping state and robust
  light-position handling (extrusion to infinity and cap polygons), plus
  restoration of stencil state before subsequent passes.
- **Composition contract:** shadow volumes act as per-pixel visibility on a
  specific light; they would need an isolated composition path, caster/light
  opt-in flags, and a fallback to the existing map path. They do not replace
  CSM or point-shadow maps globally without a much larger renderer contract.
- **Acceptance contract:** existing gates require byte-identical layered vs
  legacy point-shadow images and specific caster exclusions; a volume experiment
  must stay opt-in behind a narrow cap/flag and must not perturb those defaults.

Recommendation: keep this as a narrow **proposed research candidate only** for
one supported light and validated closed static opaque meshes, after shadow
correctness and GX-I213 work. Do not change defaults, presets, quality levels or
gates for it now.

## Disposition and follow-up queue

- **Slice 1 (selected for implementation):** P1-1 (skinned opaque point-shadow
  casters) and P1-3 (mixed-material GLB `BLEND` primitive exclusion on six-pass
  and layered point/spot shadows), with live animated-skinned, mixed-material,
  cutout and transparent receiver witnesses and display-free contract tests.
  Static mixed-material, cutout and transparent casters exercise both the
  six-pass and actual layered instanced routes; the animated skinned caster
  exercises six-pass and the layered-requested fallback to six-pass (a skinned
  model is intentionally not pushed through the static instanced path). See the
  `GX-I366` ledger row in [`ideas.md`](ideas.md).
- **Slice 2 (implemented on branch `fix/lighting-shadow-range` off `67c71bd6`):**
  P1-2 shadow-only range/far semantics and uniform/SSBO upload parity.
  `gX_PointShadow_PCF` returns lit outside `farPlane`; PBR, inline Phong and
  Flat loops no longer skip direct light on `shadowRange`; Forward+ clustering
  no longer caps the light influence sphere by `shadowRange`; fog point-shadow
  tiles publish per-light range and gate lookup on both range and far; and one
  shared publication rule computes far/range/cookie/rect from the authored slot
  and current point-shadow frame/global-cookie/atlas state for uniform and SSBO
  uploads; cookie upload runs before the setvalues trace and SSBO publication,
  and its lazy atlas rebuild precedes publication evaluation and upload. Live
  distance-strip arms cover PBR and Phong, unobstructed direct light controls,
  unlimited/range/far/both/cast-off/skipped/dark-cookie cases, pinned route GL
  level/context, strict matching build/dispatch route markers, and uniform plus
  opt-in compute routes; live spot-cookie on/off, immediate frame-20 transition
  and atlas-unready arms cover the P2-3 upload gating with asymmetric receiver
  patches on both routes. Full `shadow-admission-check` passes on both routes,
  the fog gate adds isolated positive and fog-specific fallback range controls,
  and 23/23 targeted mutations are killed.
  P2-4 cookie atlas rect geometry remains in the queue.
- **Slice 3 (implemented on branch `fix/lighting-shadow-csm` off `5dd742c2`):**
  P1-4 translated/rotated scene and camera-travel sun/CSM projection.
  Attached GLB directional-light updates and deferred CSM storage allocation
  now run before fitting; world-space model AABB corners include the shared
  SRT rotation matrix. Light-space bounds fit the translated scene and each
  cascade's gameplay-camera frustum slice extended through the shader blend
  endpoint, union only shadow-caster depth ranges, and compute lateral and
  depth padding independently. Per-cascade target, size, near and far planes
  are stored in `gX_RendererGFX_CSM` and applied with scoped save/restore
  during depth draws; missing CSM storage falls back to the single scene
  volume. `shadow-admission-check` adds a strict `CSM_VOLUME` parser and
  translated single, rotated single, and camera-travel cascade-0/1 PBR shadow
  arms with independent expected-volume checks; the cascade-1 arm samples a
  projected far-floor patch and verifies that failing layer 1 clears it. The
  original layer-3 sampling arm is preserved while the depth dump uses a
  separate capture. Full shadow admission passes on uniform and compute routes
  (`single=20026px rotated=21111px near=19876px far=4607px travel=8.893
  sizes=11.879/8.028 far-patch=98.45 fail-patch=137.70 fail-shadow=136px`,
  `csm-missing=0.000`); fog, terrain, transparent, cutout, view-effect,
  `csm-contracts` and point-depth checks pass. `test_view_effect_contract`
  adds a native projection helper probe (independent slice-corner coverage,
  padding independence, depth union, wrong-size/displaced/frozen-cascade
  negatives) and source ordering/wiring controls. Two read-only GPT-6.3 Astra
  review tracks completed three rounds plus clean final confirmations with no
  remaining P0-P3 findings after fixing cascade-1 witness coverage, layer-3
  sampling retention, independent slice fitting checks, blend-endpoint fitting,
  GLB light ordering, lateral/depth padding, deferred allocation ordering,
  shared expected caster geometry, tightened near-plane witness tolerance and
  premature ledger claims; 14 contract suites / 202 tests, 26/26 targeted
  mutation controls, Debug and compute builds, `--test-only` 0 errors and
  static 27/27 checks pass; clean-HEAD `make check-fast` recorded in evidence.
- **Slice 4 (implemented on branch `fix/lighting-shadow-phong` off `4d0c225c`):**
  P2-1/P2-2 live Phong cascade coverage and partial-prefix CSM policy.
  `standard.frag` shares `gX_SunShadowSample` across PBR, live Phong and the
  legacy helper; selection includes the layer-1 `cascadeCount >= 2` guard and a
  `csmValidFar` cutoff. Live Phong consumes outer cascades and applies authored
  `shadowDiffuseBias`/`shadowSpecularBias` separately instead of the hard-coded
  0.85 mask. `csm.h` defines `gfx_csm_valid_far` and
  `gfx_csm_upload_splits`: a partial accepted prefix stops at the split before
  the first missing cascade, clamps uploaded splits to that coverage, zeroes
  unadmitted VP slots in the surface and terrain uploads, and uploads
  `csmValidFar` to both shaders. Fog stops at the same split boundary using its
  own radial march distance, while surface/terrain cutoffs use linear view
  depth. `shadow-admission-check` adds a strict `CSM_UPLOAD` parser/witness with
  forced layer-1/2/3 boundary receivers, an in-coverage near-shadow positive
  control for each failure, exact VP hashes/splits/valid-far checks, four Phong
  cascade-band shadow arms, and authored diffuse/specular weight controls using
  an independent diffuse shadow mask plus a nonempty lit-region control. Full
  shadow admission passes on uniform and compute routes
  (`SHADOW_CSM_PREFIX: PASS ... full=13169/13409/13545 patch=98.69/98.69/98.69
  near=98.05/98.05/98.05 fails=8715/8901/9029 fail-patch=138.17/138.17/138.17
  fail-near=98.08/98.08/98.08`; `SHADOW_CSM_PHONG: PASS ...
  bands=21781/22821/22830/23772 diffuse=64.15 specular=45.52 spec-px=21732`);
  focused gates, 209 contract tests, 18/18 targeted mutations, Debug/compute
  builds, `--test-only` 0 errors and static 27/27 pass.
  `test_shadow_admission_contract`, `test_lighting_model_contract`,
  `test_shadow_terrain_contract` and `csm_contract_check` add native
  helper/parser/source negatives and pins, including terrain transition VP
  zero-fill readback. Two read-only GPT-6.3 Astra tracks completed three rounds
  plus clean final confirmations with no remaining P0-P3 findings after fixing
  independent specular masks, in-coverage partial-prefix positive controls,
  finite/transition terrain readbacks, helper probe typing, attribution
  placement and coverage-distance wording; clean-HEAD `make check-fast`
  recorded in evidence.
- **Remaining correctness queue (proposed order):**
  1. P2-4 cookie atlas rect scaling.
  2. P2-5 conservative cluster bound, P2-6 sun checkbox, P2-7 local
     directional policy, P2-8 PBR lobe controls, P2-9 parallax invariance,
     P3-1 shared resolution contract.
- **Performance queue:** R1–R8 candidates above, starting with R2/R4/R1 and a
  reproducible shadow-heavy benchmark (R8).

## Not verified

- No live render, GPU driver error, FBO completeness, shader link, GL context
  version, timing, memory or cross-device behavior was measured for this audit.
- No claim is made that the listed triggers were captured in screenshots; each
  is a source-level behavior or a clearly labelled control proposal.
- Existing earlier audits and fixes remain authoritative for their scopes;
  this report does not reopen passing reflection/lighting work. Slice 1 claims
  P1-1 and P1-3 and slice 2 claims P1-2 after their own live gates and reviews
  pass.
