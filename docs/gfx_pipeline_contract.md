# gX GFX pipeline contract

<!-- //ai: stage/space/optionality contract; target state with explicit migration gaps. -->

Status: partial (2026-11-19). The first two display slices are implemented:
separate HDR bloom compose, an always-running display transform for HDR scenes,
explicit display routing, LDR fallback, the Raw operator, and a reversible Raw
effective mask with separate manual/adapted exposure. The remaining migration
rows name the deviations explicitly. This is not a frame-graph implementation
and does not certify the renderer as complete.

Related:

- [`architecture.md`](architecture.md) — subsystem layout and feature closure.
- [`feature_manifest.md`](feature_manifest.md) — feature table and dependencies.
- [`gfx_feature_study.md`](gfx_feature_study.md) — when a feature is worth using.
- [`reflection_pack.md`](reflection_pack.md) — reflection ownership details.
- [`gfx_shader_inventory.md`](gfx_shader_inventory.md) — shader/pass inventory.

## 1. Vocabulary

| Term | Meaning | gX examples |
| --- | --- | --- |
| **Asset preprocessing** | Work done before a frame, usually offline or at load/import time | texture compression/mips, normal/height bake, UV/tangent generation, IBL convolution, BRDF LUT, lightmap bake, SDF generation, shader cache |
| **Frame prepass** | Per-frame auxiliary scene work required by later shading/effects | sun/point shadow maps, planar/probe captures, velocity buffer, depth/normal inputs, light clusters |
| **In-processing effect** | Optional screen-space work that changes the scene image before display | SSAO/GTAO, SSGI, SSR, contact shadows, screen-space water detail |
| **HDR compose** | Additive/multiplicative composition in scene-linear HDR before display | bloom add, SSGI add, SSR resolve, diffraction, god rays, volume fog |
| **Display transform** | The one required mapping from scene-linear HDR to display-referred output | exposure, ACES/AgX/Reinhard or Raw, gamma-2.2 transfer approximation, quantization dither |
| **Display overlay** | Artistic work on the display-referred image after the one transform | lens flare, particles/weather/splat, HUD |
| **Postprocessing** | Creative/filter work on the display-referred image | TAA, motion blur, DOF, FXAA, vignette, saturation/contrast, palette, interlace |
| **Presentation** | Final copy/composition to the output target | final blit, particle/weather overlays, HUD, RT view |
| **Raw image** | Scene render + display transform, with no creative HDR compose or postprocessing | no bloom, TAA, DOF, motion blur, god rays, lens flare, volume fog, diffraction, vignette, grading, dither; SSR/SSAO/SSGI may be soloed as in-processing effects |

“Raw” has two separate pieces:

- **Raw display operator** — exposure → clamp → selected linear/gamma-2.2
  transfer (an approximation, not the piecewise sRGB OETF); no filmic curve,
  vignette, grading or dither.
- **Raw look** — a reversible *effective* effect mask that turns optional
  post and fog contributions off for inspection. In-processing SSR/SSAO/SSGI
  keep their own authored controls so one can be soloed. It must not mutate
  the authored `ENABLE_*` flags.

The Raw look must remain useful for debugging in-processing effects: the user
can keep the Raw display operator and enable one in-processing effect at a
time. A masked pass must also disable its producers, consumers and temporal
history, not just its draw call.

**Implemented 2026-11-19:** the mask is applied at draw time by
`gX_RendererGFX_Feature_FogEnabled`, `..._VolumeFogEnabled` and
`..._SsrHdrEnabled` (plus the existing `!raw` pass predicates). The
editor button toggles Raw and no longer clears authored flags. Planar fog and
water fog, the volume-fog LUT producer, planar-reflection fog and the IBL/SSR
fog-LUT consumers share the mask; SSGI remains composited so Raw can solo
SSR/SSAO/SSGI.

Known migration exceptions: the legacy `SSR_HDR=0` route composites its
resolved contribution after the display transform by contract; HDR SSR is the
default. Lens flare is an explicit display-domain artistic overlay: it runs
after the one transform and is not scene-linear light or HDR compose.
Particles, weather and splat are post-present overlays and are not part of the
Raw effective mask.

## 2. Stage contract

The target order is:

```
asset preprocessing
        ↓
frame prepasses
        ↓
scene HDR render
        ↓
optional in-processing effects
        ↓
HDR compose
        ↓
display transform (Raw or filmic)
        ↓
optional postprocessing
        ↓
presentation / overlays / output
```

### 2.1 Asset preprocessing

- Runs before the frame; never a pass in the frame graph.
- Outputs are asset/data inputs (maps, LUTs, probes, baked lighting, compressed
  textures, shader binaries).
- A Raw view does not “disable” preprocessing; it shows the baked result.
- Debugging is bake-vs-unbaked or source-vs-baked, not a runtime toggle.
- Every baked output must have a provenance/generation path and a deterministic
  regeneration command where practical.

### 2.2 Frame prepasses

- May read scene transforms, cameras and assets.
- Write auxiliary targets only; do not apply the display transform.
- Required prepasses for base shading (for example shadow maps) are part of the
  scene render, not optional post.
- Optional prepasses/effects must invalidate their consumers when disabled or
  resized.
- Clustered lighting is admitted only for a view whose 16px tile grid fits the
  fixed 256×256 storage; an oversized/empty view falls back to bounded
  non-clustered iteration before any grid write or dispatch. The grid is built
  before the opaque consumer every frame, and a mask bit beyond the current
  `lightsAmount` is rejected rather than selecting a retained tail record.
  <!-- [ai: idea=GX-I349] compact CPU grid clear and one-bank tile writes. -->
  CPU grid assembly clears only the active `tilesX*tilesY` compact word span
  and writes each admitted light's bit into its single RG32UI bank; the
  compute path writes the same active tiles through `imageStore`. The
  fixed-capacity tail is not consumed.
- Point-shadow production admits only authored slots inside the shared
  64-light six-layer range. A slot beyond that range is skipped and reported,
  never clamped onto the last admitted light's layers.
- Every opaque shadow route (sun, six-pass point and layered point) excludes
  post-capture refractive/blended models through the shared
  `gfx_shadow_caster()` predicate; alpha-tested cutout shadows stay a
  per-mesh feature.
- Forward shadow sampling is admitted only from a nonzero current-frame
  producer stamp: the sun/CSM map or the point slot's six layers. A skipped,
  failed or out-of-range write falls back to lit transport instead of a
  retained map. A CSM-shaped light without array storage publishes the actual
  single-map VP and cascade count `1`. Terrain consumes the same validated
  sun/CSM tuple and selects its cascade from the marched `hitDepth`, not the
  screen-quad raster depth.
- Volume-fog shadow samples use only copies whose source producer wrote this
  frame and whose copy completed. A stale, rejected or unavailable copy
  publishes an unshadowed march; a multi-to-single cascade transition resets
  the admitted count, VPs and splits. A point tile is published only after all
  six face copies succeed, and a partial CSM prefix leaves the interval beyond
  its last admitted split lit instead of stretching the last map.
- Velocity consumers admit the buffer only from a nonzero current-frame write
  stamp with a valid previous VP. A skipped, failed or resource-missing
  producer publishes no-velocity (depth fallback), never a retained warm map;
  resize and scene load clear the stamp.
- A prepass must never sample a target it is writing in the same draw.
- A prepass target is not a display image; debug views may show it, but
  production composition must treat its space explicitly.

### 2.3 Scene HDR render

- Writes the canonical scene colour target in linear HDR.
- Scene shaders may apply the legacy upstream `state.exposure` material gain
  (a scene-linear control), but **not** the display exposure (`bloom.exposure`)
  or the display transform. Material/lighting radiance stays linear until the
  display boundary.
- Scene shaders must not apply ACES/AgX/Reinhard, gamma, vignette, dither or
  palette quantization.
- Flat-sky fog: when `matchVoidColor` links fog to the clear/sky color and the
  visible sky is actually flat, the surface gain is applied **before** the fog
  blend, so a fully fogged fragment reaches the sky color exactly. Procedural
  and visible-image skies keep the legacy path until a direction-aware horizon
  blend exists; alpha layers do not solve equal-RGB convergence.
- Alpha/coverage semantics must be documented per pass; a pass that writes
  coverage must not accidentally replace radiance.
- Water, labels, transparent surfaces and (eventually) particles belong here or
  in an explicitly documented HDR overlay sub-stage, not after display.
- Water sky reflections use a current procedural LUT, a current dynamic cube
  face set, or a declared panorama/flat fallback. An allocated but
  never-rendered or retired cube is not a source; the water consumer also
  keeps the capture gate alive in a water-only scene.

### 2.4 In-processing effects

- Optional screen-space effects that change the scene image (SSAO/GTAO, SSGI,
  SSR, contact shadows).
- Read scene colour/depth/normal/velocity as declared; write their own targets.
- Do not apply the display transform.
- Must be individually bypassable without changing the base scene render.
- Scene-color mips are an SSR-internal pre-fog chain: they are generated
  before the SSR march and used for roughness-filtered hit sampling. The
  mipmap min filter is restored to linear after the march (and when SSR is
  off), and every post-SSR consumer (bloom extraction/meter, fog, diffraction,
  lens flare, display compose) samples explicit level 0. A retained chain is
  never a post-fog color source.
- Reflection source ids are explicit: planar, SSR, planar→SSR fallback,
  probe A/B, dynamic cube, sky LUT, IBL and rejected. The forward receiver trace reports the selected
  tier; `GX_REFLECTION_DEBUG=1` color-codes it, and SSR debug mode 19 uses the
  same palette for hit/sky/fallback. Debug off is byte-identical. A unified
  per-pixel debug source map now resolves the forward id and SSR confidence
  (`GX_T_REFLECTION_SOURCE_MAP=1`, GX-I165); production source arbitration and
  the actual SSR probe fallback remain later slices.
- The source map is an RGBA8 diagnostic target: R is the final source id, G is
  the current-frame SSR confidence, B is the forward source id and A is 1. The
  SSR id is `2` when confidence is above `0.01`; a committed planar→SSR
  fallback is id `8` when the current owner map marks a planar origin.
  Otherwise the forward id is preserved. It runs independently of SSR enable,
  while the material prepass is still skipped for F0-only scenes. `GX_T_REFLECTION_SOURCE_STATS=1` logs
  the per-id pixel counts. The map is debug-only: enabling it, with or without
  F0, leaves the rendered beauty viewport byte-identical.
- SSR misses can use receiver-local probes with
  `GX_T_SSR_PROBE_FALLBACK=1`: up to four baked probes bind to the SSR pass,
  the shader selects the nearest two from the receiver world position, box-
  projects the exit ray against the shared probe box and crossfades them.
  Probes replace the global dynamic-cube/sky fallback only on misses; with
  the flag off, the legacy camera-nearest probe route is preserved.
  `GX_T_SSR_PROBE_TRACE` reports enabled/ready/count.
- Preset/scene loads and `ClearScene` transitions invalidate the dynamic
  reflection cubemap and probe grid; retained probe faces from the previous
  scene are never sampled by the new scene. A probe becomes ready only after
  a successful six-face capture in the current generation. Probe rebakes start
  after the load and direct consumers fall back to the recreated dynamic cube
  until all allocated probes are ready; a failed refresh clears readiness.
- The dynamic reflection cubemap captures only for a live consumer: a
  reflective or planar model, SSR, water, or the IBL fallback while
  `ENABLE_ENV_AMBIENT` is enabled and the IBL pair is not ready. The default
  `ENABLE_PLANAR_REFLECTIONS` state alone does not render six faces in a scene
  with no planar receiver.
- Planar reflection captures have opt-in exposure ownership
  (`GX_T_REFLECTION_CAPTURE_EXPOSURE=1`): capture geometry and terrain render
  unexposed, the forward receiver applies `state.exposure` once, and SSR's
  planar aux multiplies the captured sample by the current exposure. The
  legacy arm keeps the historical `E^2` planar geometry. Dynamic/probe captures
  remain a later slice.
- The opt-in planar ownership probe (`GX_T_PLANAR_OWNER=1`) writes a
  full-res RGBA8 target: R is the authored plane index + 1, G is the
  position confidence and B is the surface-normal alignment. It draws every
  opaque model into a private depth buffer; non-planar models write zero but
  still occlude, and pair-tagged receivers are excluded. The gate requires
  five distinct ids on `axis_mirrors_ssr.json`, exact beauty identity and a
  planar-flag control. Every captured plane also exposes sampleable D24
  depth; the opt-in second-bounce target owns a separate D24 that its receiver
  binds, and `GX_T_PLANAR_BOUNCE_LEGACY=1` keeps the first-bounce depth as the
  control. `GX_T_PLANAR_DEPTH_STATS` reports per-plane min/max/geometry for the
  coverage comparison. The opt-in coverage-only pass
  (`GX_T_PLANAR_COVERAGE=1`) renders the other planar receivers into a second
  depth target; the stats report coverage and hole counts. The single-plane
  control has zero holes.
  `GX_PLANAR_VIEW` presents only a validated current plane-0 capture at the
  capture's own extent; a rejected tuple leaves the composite, and the
  diagnostic traces scene/capture/generation/valid/source/dest. The planar-sky
  gate repeats full frames pixelwise, covers the stale fallback, and adds an
  18° rolled-camera `961x601` arm with a mirror-VP landmark oracle, a CPU
  main-VP direct/ghost oracle, finite plane depth and asymmetric sky.
  Point-shadow captures use the canonical 90-degree face projection; owned
  cubemap FBOs carry a temporary color attachment; the raymarch face API uses
  one face-sized ortho quad. `cube-projection-check` covers both.
  Water, SSGI, GTAO and contact consume the active TAA-jittered projection;
  the unjittered planar sky uses the scene aspect and the capture rejects a
  mismatched target. `jitter-boundary-check` covers both legacy controls.
  Equirect LUTs wrap longitude and clamp latitude; the sky LUT carries a
  texture generation + sky token and the fog LUT a view token. Water's age-one
  admission and fog freshness require those tokens, with
  `GX_T_SKY_LUT_TOKEN_LEGACY=1` as the age-only control.
  Cubemap and IBL captures snapshot the caller FBO, split draw/read bindings,
  seamless cap and RHI matrices; the sky-only callback cannot leave ortho
  installed. `cubemap-state-check` covers the IBL and probe-grid captures.
  Capture target scopes use the actual dedicated FBO; a bounded
  `gX_Drawing_BeginTexture`/`EndTexture` stack restores an enclosing FBO,
  viewport and projection for nested targets, while top-level ends keep the
  legacy unbind-to-default contract. `GX_DRAW_TARGET_TRACE=1` exposes the
  begin/end pair and restored FBO/viewport.
  Phase 1 adds the opt-in beauty/SSR receiver gate
  (`GX_T_PLANAR_OWNER_GATE=1`): the owner pass runs after scene setup and
  before opaque, a conservative AABB thin-axis admission rejects volumetric
  models unless `nonPlanarReflection` is explicit, and forward planar
  sampling plus SSR defer/aux require the receiver's own plane id and a
  confident G*B sample. Flat receivers stay byte-identical; the gate's
  curved arm equals its planar-off control, including with SSR on, while the
  explicit curved path is unchanged. Missing/stale owner data fails closed;
  plane 0 is not substituted. Phase 2 adds a validated
  `gX_RendererGFX_PlanarCapture` tuple (color, sampleable depth, per-plane
  extents, VP, writer frame/generation). Unmatched receivers return `-1` and
  fail closed; `planar-capture-check` invalidates one plane and proves the
  receiver goes inactive instead of aliasing plane 0. Pair A/B history and
  the explicit second bounce keep their dedicated targets. The terminal hole
  resolve and committed-route source map remain separate slices.
- The opt-in terminal planar-to-planar fallback
  (`GX_T_PLANAR_SSR_FALLBACK=1`, with `GX_T_REFLECTION_F0=1`) lets a planar
  receiver replace a screen-space hole with one accepted front-facing SSR hit
  on a different, currently captured planar receiver. It reads the full-res
  owner map at the origin and hit, forces a full-res march, rejects
  same-plane/self hits, missing/stale owner data, missing capture bits and
  missing coverage depth, and keeps the forward baseline otherwise. The hit
  is projected into the source plane's capture VP and must match the
  coverage-only depth. It is off by default; no shipped preset changes.
- Direct forward reflections have an opt-in receiver F0 response
  (`GX_T_REFLECTION_F0=1`): PBR `F0 = mix(0.04, albedo, metalness)` tints and
  weights planar/probe/cubemap radiance after the source lookup. The same
  opt-in enables a compact RGBA8 prepass (F0 RGB, source id in alpha) consumed
  by the SSR pass, so opaque SSR receivers use the same response; water keeps
  its authored scalar floor. On the F0 path the SSR view sign is corrected and
  the map is premultiplied (response/coverage in RGB and alpha, composite
  `ONE / ONE_MINUS_SRC_ALPHA`) so F0 is applied once. The F0-off path keeps the
  legacy response and `SRC_ALPHA` composite byte-identical. Default is off and
  no shipped preset changes.
- A Raw display may keep these available for solo debugging; the Raw **look**
  template turns them off by default.

### 2.5 HDR compose

- Additive/multiplicative composition in linear HDR:
  `hdrComposite = scene + bloom + ssgi + optional HDR effects`.
- Bloom extraction/blur/composition lives here. Bloom composition must not
  tonemap, grade or dither.
- A composite scratch is admitted only when the current frame's scene-copy
  pass seeded that exact target. A missing or failed `bloom.scene`/`ssrScene`
  copy publishes no seed: HDR resolve and the legacy post-display composite
  are skipped, and downstream fog/bloom/display consume the scene target
  instead of a retained scratch.
- Volume fog, god rays and diffraction belong here as scene-light
  contributions. `HDR_COMPOSE` stages a private `hdrComposite` copy; those
  effects generate from the resolved linear scene and write only that private
  target, and the separate `display` pass is the only consumer that applies
  exposure, the tone curve and transfer. Lens flare is
  a declared display-domain overlay instead: it writes `displayTarget` after
  the transform and must never be described as HDR light. Lens flare culls a
  front-facing offscreen sun from the raw projected UV; god rays keep their
  explicit clamped edge-shaft policy. The HDR compose fullscreen write forces
  a replace write (blend disabled with full state restore), so inherited
  additive state cannot retain previous HDR content; additive diffraction,
  god-ray and fog composites set `FUNC_ADD` explicitly.
- Volume fog generates its delta from the resolved linear scene and composites
  it back into that linear scene before bloom. Bloom, SSGI and the display
  transform therefore see the fogged scene, and bright sources are attenuated
  rather than added after the fact. Planar fog and the SSR fog LUT keep their
  declared domains.
- The reflection fog LUT uses the same equirect pitch convention as the sky
  LUT. A producer stamps the frame, writer and texture generation. Forward IBL
  may sample the current or immediately preceding frame; SSR runs after the
  producer and requires the current generation. A retained, never-produced or
  storage-replaced LUT is not a valid atmosphere source. The `fog` and
  `fogLut` inspector views require the same current generation and report a
  stale view instead of dumping retained content. The fog gate injects
  never-produced, one-frame-retained and two-frame-retained producer skips so
  admission is checked at write ages 0, 1 and 2.
- The procedural sky LUT is valid only when the current frame actually
  produced it. SSR falls back to the authored flat sky color when production
  did not run; the fog LUT requires a current sky base; GFX water uses the
  unshifted LUT yaw while the standalone panorama keeps its historical offset.
- PBR IBL has an explicit environment source: the procedural sky when enabled,
  the image skybox only when `ENABLE_SKYBOX` is enabled, otherwise the current
  dynamic reflection cube. Preset/scene changes invalidate the IBL pair; a
  disabled image-skybox asset must never light PBR, and a dark preset must not
  retain the previous day environment.
- Every HDR compose effect is optional and has a bypass predicate.
- No LDR filter may read an HDR target without an explicit display transform.

### 2.6 Display transform

Exactly one display transform runs per presented frame.

- Input: linear HDR scene/composite.
- Output: display-referred LDR target (gamma-2.2-encoded when gamma is enabled;
  this is an approximation, not the piecewise sRGB OETF).
- Owns: exposure, tone-map operator selection, gamma-2.2 transfer, quantization
  dither.
- Mode set: `Neutral` (exposure + clamp + transfer only; bloom and optional
  post still run), `Raw` (the same display math, but the separate Raw look
  mask bypasses optional post), `Reinhard`, `ACES`, `AgX`.
- Neutral is the engine default. ACES/AgX are authored opt-ins, not defaults.
  Selecting a display transform in the editor leaves the Raw look; the Raw
  button is the explicit optional-post bypass.
- Freshness: `displayFresh` currently certifies a successful draw submission,
  admitted metadata and the required `sceneTex` interface, not a GPU readback
  of the pixels. Readback-verified freshness remains a gate gap.
- Output ownership: a missing composite scratch selects the explicit caller RT
  or canvas rather than writing an unrelated target; Present/FXAA compare the
  attached color texture, not FBO names; TAA preserves presented alpha and
  uses the presented extent.
- Dither owner: the palette pass when actually eligible, else FXAA when it
  runs, else the display transform; Raw never dithers.
- Raw must always be selectable, independently of bloom/TAA/SSR.
- The display transform must run even when bloom and every optional effect are
  off.
- Vignette/saturation/contrast are **postprocessing**, not part of the required
  display transform; Raw skips them.

### 2.7 Postprocessing

- Operates on display-referred LDR.
- Owns TAA, motion blur, DOF, FXAA, vignette, grading, palette and interlace.
- Each effect is optional and independently bypassable.
- TAA/history must be invalidated on scene/preset/feature discontinuities and
  on reflected-content reactivity; history from a different display transform
  is not valid.
- Palette/interlace, when enabled, are final presentation transforms after
  overlays; otherwise they must move before overlays and say so.
- Raw bypasses this entire stage. A debug “Raw + solo effect” may enable one
  post effect explicitly.

### 2.8 Presentation and overlays

- Final copy to the output target.
- Scene masks, particles/weather (until moved into HDR), HUD, overlays and RT
  views occur after display. Their space must be declared.
- HUD/overlays never participate in the production HDR/LDR image metrics.
- The final presented image must be deterministic under fixed dt/frame count.

## 3. Target-space rules

| Target class | Space | Encoding | Allowed readers |
| --- | --- | --- | --- |
| Scene HDR | linear | RGBA16F / R11G11B10F | HDR compose, display transform, debug views |
| HDR compose | linear | RGBA16F / R11G11B10F | display transform, debug views |
| Display LDR | display-referred | RGBA8 sRGB/quantized | postprocessing, presentation, overlays |
| Aux | pass-specific | depth/velocity/normal/coverage | declared consumers only |
| Debug | pass-specific | any | debug views only; never production composition |

Rules:

1. HDR → LDR only through the display transform.
2. LDR → HDR is forbidden in production.
3. Every pass declares its target space, not just a texture name.
4. A target is never read and written by the same draw.
5. A disabled effect must not leave a stale target sampled by a consumer.
6. Resize/reload invalidates targets and temporal history; the pass table must
   not retain stale texture IDs.
7. Raw output uses the same display-transform stage with the Raw operator; it
   does not bypass the target-space boundary.
8. A display pass requires a current producer and a valid attachment; “loaded”
   alone is insufficient. A failed display route must log and fall back
   explicitly, not write the wrong target.

**Direct LDR exception (legacy, unencoded):** when no HDR producer is active,
the scene shader writes `sceneColorLDR` as linear-UNORM RGBA8. That target is
clipped at 1 and has not received display exposure, a tone operator or a
transfer encode. Present consumes it as a pass-through producer; it is not
encoded display beauty and is not parity with Neutral. The trace records
`DISPLAY: LDR target=… unencoded=1 exposure=0 transfer=0`, and the editor labels
the route. Visual parity requires a separate linear staging image (or float
staging for full HDR range) and is a later slice; no per-material gamma,
self-sampling RT or UI encode is allowed as a shortcut.

### Asset color interpretation

| Asset role | Space | Owner | Default / opt-in |
| --- | --- | --- | --- |
| glTF base-color and emissive maps | sRGB-encoded RGB, linear alpha | texture import | Opt-in `gltfColorDecode`; loads as `GL_SRGB8_ALPHA8` and decodes once at sample time |
| PNG/JPEG/OBJ base-color and emissive maps | legacy stored code values | texture import | Legacy default remains raw until the typed path is extended |
| Normal, height, ORM, roughness, metalness, AO, lightmap, masks | linear/data | texture import | Always raw; never sRGB-decoded |
| Textureless or missing base color | authored color or default | material bind | Zero is valid black; an absent material slot defaults to white at bind time, never from a shader zero-to-white fallback |
| Material factors, vertex colors, `gX_Color`, UI theme | consumer-defined | material/UI | Not decoded by the texture path |

`gltfColorDecode` is per model, defaults off, is applied on load/reload, and
does not alter legacy preset bytes. It changes only the base-color and emissive
map slots; the paired data control is role-based, so a texture used in both a
color and a data slot keeps its raw copy for the data slot. The opt-in is not a
global sRGB switch and does not decode material factors, glTF `COLOR_0`, UI
tokens or already-linear HDR/cubemap inputs. A zero base color or tint is valid
black; only a genuinely absent material slot defaults to white, and that default
is supplied at the C binding boundary rather than inferred in the shader.

### SSR resolve route

HDR SSR is the default (`SSR_HDR=1`): `ssr.map` resolves into the linear
`ssrScene` after `scene_copy`, before bloom/SSGI and the display transform.
It does not require bloom or `bloom.scene`, and Bloom consumes the resolved
linear scene when present. `SSR_HDR=0` (or the legacy `GX_SSR_PREBLOOM` alias)
keeps the historical post-display composite into `bloom.scene`. Raw remains on
the legacy solo route. The two modes are separate contracts, not a selectable
color space.

## 4. Optionality contract

Every effect has three separate properties:

- **implemented** — the pass exists;
- **enabled** — the scene author wants it;
- **available** — the current target/context/quality can run it.

The raw path is a fourth property:

- **displayed** — whether the effect contributes to the presented image after
  the raw/optional mask is applied.

A master raw/post mask must be derivable without mutating the authored
`ENABLE_*` flags. The Raw display operator now supplies that mask for the
optional post chain and fog; the per-effect feature panel remains the solo
control for in-processing effects. The expected debug workflow is:

1. choose Raw display;
2. turn the optional effects off as a group (Raw look);
3. enable one in-processing effect at a time to inspect its contribution;
4. return to the authored look without losing the scene flags.

## 5. Current deviations (2026-11-20)

| Contract | Current state | Migration |
| --- | --- | --- |
| One display transform, always runs | **Implemented:** `gfx_tonemap.frag` runs for HDR scenes regardless of bloom; LDR scenes present the existing LDR target directly; the ray preview calls the same `gX_RendererGFX_Display_Draw` helper as the raster path | Keep the HDR/LDR split explicit; add more display witnesses |
| Bloom is HDR compose only | **Implemented:** `gfx_bloom_composite.frag` only adds bloom/SSGI into `hdrComposite` | None in this slice |
| Raw is always available | **Implemented:** Raw operator + reversible Raw look + `ENABLE_RAW_OUTPUT`; TAA jitter/history, optional post, bloom and fog are bypassed without mutating authored flags | Raw preset authoring if needed |
| Post is independently optional | **Implemented:** the Raw effective mask covers optional post and fog; SSR/SSAO/SSGI remain authored and soloable while Raw is active | Optional per-effect solo shortcuts |
| HDR/LDR boundary is explicit | **Implemented on the main HDR path:** `hdrComposite` is the private linear compose target; diffraction and god rays add to it and the separate `display` pass transforms it into `bloom.scene`. Lens flare is an explicit display overlay. The `SSR_HDR=0` legacy route and the direct no-HDR LDR producer keep their declared post-display/unencoded contracts | Rename/retarget: sceneHDR → hdrComposite → displayLDR; parity staging is separate |
| Volume fog is HDR compose | **Implemented:** delta generated from and composited into the linear scene before bloom; planar/LUT paths unchanged | None in this slice |
| TAA/DOF/MB are post-display | Run after present on the composite target; TAA writes only the actual caller RT/canvas and history, and invalidates atmosphere/sky edits before jitter selection | Keep as LDR post, document, or move to HDR in a separate slice |
| Particles are scene content | Drawn after present | Move to HDR scene or declare an HDR overlay sub-stage |
| Pass tags are validated | Read/write tags exist but full dataflow checking is future work | Add stage/space tags and hazard validation |

## 6. Audit corrections (GPT-6.2 Sol, 2026-11-18)

The read-only audit found two P0 risks and four P1 risks in the first draft.

### P0 — routing and owner selection

- Display can still be bypassed or overwritten: `HasEffects`, allocation
  state, `compositeTarget` inheritance and the `posttarget` condition can
  choose different sources/destinations. A shader split alone does not
  guarantee the display result reaches the output or that caller-RT/canvas
  paths agree.
- One insertion point cannot preserve both the current look and the proposed
  boundary. HDR compose now feeds diffraction and god rays before the separate
  display pass; lens flare is an explicit display overlay and the legacy SSR
  route remains selectable. Moving display changes composition math, so these
  need explicit routing and parity witnesses, not a rename.

Therefore **target ownership and presentation routing are part of slice 1**,
before or together with the shader split. The display pass must receive an
explicit source and destination; it must not infer them from
`Feature_HasEffects` or inherited `compositeTarget`.

### P1 — lifecycle and color math

- “Loaded” is not “produced this draw”, “valid attachment”, or “fresh
  scene-linear content”. Allocation, unload, diet resize and failed loads can
  leave old handles or mark a target loaded. A display pass needs a valid
  attachment and a current producer, with a logged degraded route on failure.
- Exposure is currently split: forward shading multiplies `state.exposure`;
  bloom/display has a second exposure. Auto-exposure meters before bloom/SSGI
  and only when bloom is enabled. Moving exposure changes bloom thresholds and
  reflected/direct agreement. The first split must preserve the bloom-on
  numeric order and treat exposure migration as a separate slice.
- The fused shader grades after mapping but before transfer, uses `pow(1/2.2)`
  rather than exact sRGB, and dithers into a float target. A “clean” split that
  grades in encoded LDR or quantizes earlier is not parity. Keep a
  display-referred float intermediate if needed; distinguish semantic space,
  transfer and storage format.
- Dither has multiple potential owners (bloom composite, FXAA, palette). Define
  exactly one dither owner per quantization step; Raw does not dither.
- Raw solo is a dependency/history change: SSAO/SSGI, contact shadows, TAA
  jitter/velocity and diffraction (HDR staging, not bloom) all cross pass and
  allocation boundaries. Resolve *work* dependencies separately from
  *contribution* dependencies; a solo SSGI may need AO infrastructure without
  applying forward AO.
- Post/presentation already have two owners: GFX runs particles/weather/splat,
  motion blur/DOF/TAA after present; the engine `usePP` chain runs after GFX and
  can inject the canvas. “Exactly one display transform” is scoped to each
  production GFX `DrawTo` output; engine PP/console presentation is a separate
  documented surface.
- History must be invalidated when display mode, transfer, tonemap, grading or
  dither policy changes; a TAA history produced under another display contract
  is not comparable.

### Gate changes

- Add a CPU routing/lifecycle gate for all-off, bloom-on→off, direct canvas and
  caller RT, resize/reload and unavailable resources: one fresh display
  producer, valid attachments, distinct source/destination, no stray canvas
  write, history reset on display change.
- Add one asymmetric HDR fixture with patches below/above 1, fixed exposure/dt,
  no overlays/dither. Check Raw clamp/transfer and filmic output with bloom off;
  compare bloom-off vs bloom-on/intensity-zero at the same transform; require a
  localized positive glow at nonzero intensity. Include an MSAA or caller-RT
  case and check alpha separately.
- Keep existing `gfx_pp_check`/`pp_routing_check` as regressions, not as
  evidence for the GFX contract.

## 7. Migration slices

1. **Display split (done 2026-11-18):** new `gfx_tonemap.frag`; bloom composite
   only adds bloom/SSGI; tonemap always runs; Raw operator; bloom-off tonemap
   witness.
2. **Raw look and debug solo (done 2026-11-19):** reversible Raw look, draw-time
   post/fog/SSR-prebomb effective mask, SSGI solo, editor control; manual and
   adapted exposure have separate owners. Optional per-effect solo shortcuts
   remain.
3. **Target naming and boundary:** `sceneHDR`, `hdrComposite`, `displayLDR`;
   update reads/writes tags and debug views.
4. **HDR effect placement (done 2026-11-20):** volume fog, diffraction and
   god rays run before the display pass; lens flare is documented and gated as
   a display-domain overlay. The `optical-hdr-check` gate pins the target/order
   contract and each effect's visible contribution.
5. **LDR post ownership (TAA target fixed 2026-11-19):** decide TAA/DOF/MB
   ordering relative to present and overlays; keep all on `displayLDR`. TAA no
   longer writes the global canvas when a caller RT is presented.
6. **Scene content ordering:** move particles/weather/decals to their declared
   stage or label the current post-present composition honestly.
7. **Validation:** stage/space tags, no-feedback and HDR→LDR checks, raw gates,
   deterministic captures, color-impact report.

## 8. Gates

- `gfx-pp-check` and `pp-routing-check` — presentation/post chain ownership.
- `bloom-audit` / `bloom-audit-quick` — bloom stage isolation and washout.
- `temporal-check` — TAA history/reprojection and 30/60/120/240 Hz weights
  and stability rows.
- `gfx-planar-material-check` and `reflection-independence-check` — reflection
  ownership and planar capture.
- `offscreen-reflection-check` — cubemap sees behind-camera content while SSR
  does not, with hidden-baseline, outside-ROI leak and exact-repeat controls.
- `gfx-check` / `gfx-check-fast` — feature matrix.
- `gates-check` — manifest consistency.
- **Implemented:** `gfx-display-raw-check` — Raw post bypass is exact,
  filmic/raw differ, in-processing SSR solo is visible, and the all-off LDR
  fallback stays live; `test_display_contract.py` pins the shader/pass split.
- Remaining: a bloom color-impact witness and full stage/space dataflow
  validation.

## 9. Non-goals

This contract does not claim a complete frame graph, automatic scheduling,
physical correctness, a renderer performance certification, or that every
current pass is already in its ideal stage. It defines the boundary and the
migration order so a pass cannot silently change space or optionality.
