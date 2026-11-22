<!-- //ai: read-only GPT-6.2 Sol audit requested 2026-11-22; static source review at f64c68b, no builds or gates run. -->
# GFX buffer and pipeline audit — 2026-11-22

Scope: `main` at `f64c68b`. Read-only static review of GFX effect
enablement, render-target/buffer ownership, pass ordering and diagnostic
freshness, requested after reports of effects not turning on, stale buffers,
lens flare not culling offscreen, diffraction spikes and volumetric fog.
The audit was run with `openai/gpt-6.2-sol`; no build, unit test, GPU gate,
capture or fault injection was run for this report. Findings are
source-proven behavior under the stated trigger or explicitly labelled
hypotheses. They are not fixed by this document.

**Result: 0 P0 / 13 P1 / 14 P2.**

## Executive summary

1. **Lens flare does not reject a front-facing offscreen sun.** Projection
   clamps the UV to the viewport before the caller can test visibility. The
   flare can draw at that edge if the source is bright and unobstructed. God
   rays share the projection behavior, but shafts entering from outside the
   frame may be intentional.
2. **Volumetric fog reconstructs the wrong world position for a translated
   camera.** The shader divides view-space XYZ by homogeneous W but passes the
   old W into inverse view, scaling camera translation by depth. Main fog also
   reconstructs with an unjittered projection against potentially jittered
   raster depth. Separately, the fog inspector can show an old or mirrored-view
   map as current; that does **not** establish stale main-view fog in normal
   beauty.
3. **Diffraction has separate enablement and stale-content risks.** A cold
   bloom-off run can lack the shader needed to stage optical HDR effects, while
   the Bloom panel can leave diffraction active after bloom has warmed that
   shader. No production consumer was found for a **skipped** star map. The HDR
   **destination**, however, can retain old spikes if compose inherits additive
   blending. That mechanism is concrete under injected state; its reachability
   on the reported route is unverified.

"Proven" means the source establishes the stated behavior under the trigger,
not that the visual outcome was captured. "Hypothesis" means runtime
reachability or causality is missing. Bare C/H filenames below refer to
`src/renderer/gfx/`.

## Findings

| ID | Severity | Status | File:line | Symptom and trigger | Gate gap | Proposed control |
|---|---|---|---|---|---|---|
| G20 | P1 | Proven | `sun_uv.c:57-75`; `sun_uv.h:39-43`; `lensflare.c:64-87,99-121`; `resources/shader/gfx_lensflare.frag:30-42` | **Offscreen sun becomes an edge flare.** A front-facing sun outside the viewport is clamped to the edge; only `sunBehind` is rejected. A bright, clear-depth edge can then emit flare. | `lensflare-check` supplies synthetic UVs directly to GLSL; `optical-hdr` checks positive contribution, not CPU rejection. | Return raw UV and/or an explicit visibility flag. Cull before drawing using a declared flare margin. Sweep inside, outside all four edges, and behind. Assert zero offscreen flare delta before TAA. |
| G23 | P1 | Proven | `resources/shader/gfx_fog_vol_gen.frag:75-80,177-187`; `fog_volume.c:348-354,397-409,663-673`; `resources/shader/standard.vert:182` | **Fog world reconstruction is wrong at translated poses.** `invView * vec4(viewXYZ / w, w)` scales translation by `w`; the normalized point needs `w=1`, or the division must follow full inverse VP. This affects main and planar depth reconstruction. Main fog also omits raster TAA jitter. The equirectangular branch does not use this reconstruction. | `fog-volume` checks visibility/tint, not reconstructed positions. | CPU projection round-trip at two depths with a translated eye. GPU horizontal translation of camera and geometry together, shadows/points off; compare native fog, then test mirrored VP and jitter separately. |
| G01 | P1 | Proven | `update.c:939-959`; `bloom.c:56-62,483-500`; `godray.c:73-80`; `diffraction.c:81-96` | **Cold optical-only no-op.** God rays/diffraction request HDR staging, but composite shader loading and location caching require bloom or effective SSGI. A warm bloom-on→off run can hide the dependency. | `optical-hdr` should catch this **if** its showcase reaches the requested cold flags (`scripts/optical_hdr_check.py:21-32,71-87,131-139`). Startup diffraction can force bloom (`load.c:296-322`); shader-only gates cannot test staging. | Fresh process per optical effect; keep bloom/SSGI off, assert effective flags, real composite program, private HDR target and positive native contribution. Compare warm on→off. |
| G21 | P1 | Hypothesis for the report; conditional mechanism proven | `bloom.c:537-577`; `resources/shader/gfx_bloom_composite.frag:21-32`; `src/wrappers/drawing.c:157-194,288-318`; `diffraction.c:155-182` | **Inherited additive blend can retain spikes in `hdrComposite`.** Compose neither clears that target nor forces a replace write. Alpha 1 overwrites under ordinary source-alpha blending, not `FUNC_ADD, ONE, ONE`. Diffraction saves/restores the incoming separate blend state; its additive block is not itself evidence of a leak. It sets additive factors but does not explicitly set the equation for that draw. | `optical-hdr` does not seed non-default entry state or check consecutive pre/post-compose buffers. | Seed the destination and compare blend disabled, straight alpha and injected `ADD/ONE/ONE`. Dump the destination before and after diffraction through the toggle strip below. |
| G25 | P1 | Proven admission defect; GL outcome unverified | `fog_volume.c:74-112,128-179,194-222,411-440,572-598,675-701`; `resources/shader/gfx_fog_vol_gen.frag:96-115` | **Fog can admit shadow data without a successful current copy.** CSM/point copy stamps are set before success. A >1→1 cascade transition leaves the shared generation program's old count/splits because there is no reset arm. There is no explicit unshadowed sun branch for an unavailable map. | `fog-volume`/`fog-light` do not assert copy success or the multi→single transition. | Warm three cascades and one occupied point tile; switch to one, turn shadows off, or reject a copy. Assert actual count, VP, tile depths and neutral fallback. |
| G02 | P1 | Proven | `draw.c:166-205`; `gfx_pipeline.c:367-393,422-429,490-519` | **MSAA can publish current color without current depth.** The software-renderer branch skips depth resolve; depth effects still receive the destination handle, which can contain clear or retained depth. | Shared-raymarch depth coverage is fixture-specific; color/bloom checks cannot certify depth. | 1×→4× depth wedge. Dump native depth immediately after resolve, before water/SDF writes; require known values or explicit degraded routing. |
| G03 | P1 | Proven admission; actual appearance unverified | `gfx_pipeline.c:498-519`; `draw.c:2817-2848,3321-3341,3391-3404`; `fog_volume.c:499-514,549-570,609`; `shader.c:690-702`; `update.c:1143-1150`; `texture.c:563-577` | **Reflection fog requires SSR and a current procedural sky LUT; direct fog does not.** Forward accepts the previous LUT before generation. SSR can also accept it when the current producer skips. The old delta can encode the previous camera, sky base and fog parameters. A diet reload can replace storage without invalidating the stamp. | `fog-volume`, `fog-sky` and the LUT contract tests do not cross producer skips, source changes and image generations. | Procedural/image/flat × SSR on/off; inject one and two LUT skips, step camera/tint/density, toggle fog and diet. Assert texture generation, write age and actual consumer admission separately. |
| G04 | P1 | Proven | `gfx_pipeline.c:501-505,1656-1666`; `fog_volume.c:330-338,454-479`; `resources/shader/gfx_bloom_extract.frag:16`; `resources/shader/gfx_diffraction.frag:54-58` | **HDR lower mips can be stale.** Legacy SSR generates mips before fog mutates level 0. Turning SSR off stops generation without restoring the min filter on this route. Implicit-LOD consumers can see pre-fog or previous-frame color. | `godray-check` covers god rays' explicit LOD 0, not extraction/diffraction using implicit LOD through transitions. | Red→green bright checker at SSR-off; dump levels 0/1 and extraction. With legacy SSR and fog, compare implicit vs forced LOD 0. |
| G05 | P1 | Proven | `update.c:588-607,1165-1183,1602-1614`; `shader.c:879-889`; `draw.c:863-902` | **GTAO's final alias can outlive storage.** Resize replaces accumulation RTs without dropping the alias before opaque can bind it. Late AO ordinarily replaces the alias only afterward. | `gfx-rt-diet` and settled captures do not show the first opaque binding. | Warm GTAO, resize/flip diet, inspect unit 12 at first opaque, then skip one AO pass. Require matching generation or neutral AO. |
| G06 | P1 | Proven | `gfx_pipeline.c:619-637,786-805`; `display_router.h:117-125`; `features.c:177-184,224-235`; `bloom.c:48-53` | **Missing `bloom.scene` can admit unseeded `ssrScene`.** Scene copy returns to caller/canvas, but HDR SSR still blends into the retained/unwritten scene; downstream fog/bloom/display can publish it. | `ssr-prebloom` exercises successful staging; display/router tests do not combine that route with scratch allocation failure. | Warm `ssrScene` magenta, fail only `bloom.scene`, draw green. No magenta in zero-confidence regions. |
| G07 | P1 | Proven | `velocity.c:98-114`; `update.c:1110-1120`; `draw.c:3373-3384`; `taa.c:504-516` | **SSR glass classification can sample old velocity.** SSR-only does not request generation but binds any loaded map, ignoring the producer's `hasPrevVP=false` on its no-work path. TAA also lacks a current-write token on velocity resource failure. | Healthy reflection/temporal gates do not turn off the final velocity producer while retaining allocation. | Warm TAA with glass, turn off every velocity producer, move/remove glass, and compare SSR-only against cold SSR-only. |
| G08 | P1 | Proven | `draw.c:1195-1202,2471-2501,2593-2596`; `src/renderer/water.c:658-695`; `update.c:1625-1670` | **Water can sample allocated but never-rendered or retired cube faces.** The outer capture gate omits water; the consumer tests `cubeReady`, not capture freshness. Its LUT branch also first requires cube allocation. | `water`/`water-refraction` do not establish cube freshness on a water-only transition. | Water-only procedural sky, then warm the cube and disable the last reflection feature. Assert selected route and face/LUT write epochs. |
| G09 | P1 | Proven | `update.c:483-493,1116-1120`; `rt_helpers.c:39-50`; `texture.c:466-469,529-539` | **Velocity resize loses old GPU ownership.** Resize clears `loaded` without unloading; the next load overwrites the handles. Repeated resizes can exhaust RT resources. | Temporal screenshots and host sanitizers do not count live GL allocations. | Alternate two odd sizes 20 times, including disabled-across-resize; require one live velocity FBO/color/depth tuple and balanced deletion. |
| G22 | P2 | Proven | `src/tools/gfx/gfx_editor.cpp:9474-9476,9994-9999`; `features.c:135,267-308`; `gfx_pipeline.c:694-697` | **Bloom checkbox bypasses dependency disable.** Bloom-off can leave diffraction authored on. In a warm run, a freshly generated spike can be mistaken for retained content. | Feature-plan checks closure, not the direct widget sequence. | Compare Bloom checkbox vs Features-panel disable. Assert both authored flags and native star-map write. Decide explicitly whether diffraction requires bloom or only HDR staging. |
| G24 | P2 | Proven | `resources/shader/gfx_fog_vol_gen.frag:148-178`; `fog_volume.c:397-409,551-555`; `gfx_pipeline.c:1645-1654` | **Main/planar fog ignores all near-clear depth, not only procedural sky.** Flat/image sky, glass over sky and failed depth resolve can all take the zero-delta branch. LUT mode instead marches a sky segment. | Fog gates do not compare this policy across depth/sky ownership. | Native near/far/clear wedge plus glass over sky; assert the declared delta policy per route. |
| G26 | P2 | Proven | `taa.c:92-147,198-211`; `update.c:863-885,1261-1266`; `schema.c:913-922` | **Fog TAA invalidation is partial.** Signature covers fog toggle, density, scattering, height falloff and scene fog color, but not volume tint/match mode, HG asymmetry, point-light enable or producer loss. | `test_fog_history_contract.py` and `temporal` do not exercise all omitted inputs. | Step each omitted control after warm-up. Compare signature, jitter and pre/post-TAA data against a TAA-off oracle. |
| G27 | P2 | Proven math mismatch; appearance unverified | `resources/shader/gfx_fog_vol_gen.frag:263-290`; `resources/shader/gfx_ssr.frag:1089-1101,1172-1181`; `resources/shader/standard.frag:1733-1745,1757-1758` | **Sky fog delta is reused on different radiance.** SSR can use a different environment base; IBL adds the LUT delta after BRDF weighting. `sky*(T-1)+scatter` is not a transferable operator on another base. | Reflection/LUT gates do not vary base radiance and BRDF weights independently. | Two known bases, fixed transmittance/scatter and a BRDF wedge; compare with the declared `base*T+scatter` contract. |
| G10 | P2 | Proven | `src/tools/gfx/gfx_editor.cpp:9764-9806`; `schema.c:984,1685-1697`; `draw.c:2859-2876`; `shader.c:585-600`; `texture.c:523-526` | **Cubemap checkbox is not a visible-image selector.** Visible image also requires default-off `visibleImageSky`. Legacy environment binding ignores the checkbox and `loaded`; unloading leaves the old ID. | `sky-editor`/`sky-azimuth` do not cross-check GFX visible and environment consumers. | Six-color cube; toggle both flags independently, clear asset, inspect bound environment image. |
| G11 | P2 | Proven | `src/tools/gfx/gfx_editor.cpp:4406-4419,9775-9794`; `texture.c:543-546` | **Clear→Browse can leave a new cube dormant.** Browse copies paths but does not raise `loadAsap` or set `isSkybox`, unlike Set path. | A preset round-trip is not this widget sequence. | Compare Clear→Browse and Clear→Set path using the same known cube. Require next-update native binding. |
| G12 | P2 | Proven | `gfx_pipeline.c:233-238,1683-1685`; `shader.c:891-903`; `update.c:483-624,1248-1257` | **Contact apply accepts allocation, not production.** Forward reads before late generation, producer and consumer predicates differ, and the target is absent from the resize block. | No focused transition gate identified. | Seed dark, skip generation, resize/switch view; require neutral output and correct extent. |
| G13 | P2 | Proven debug behavior; incident attribution unverified | `gfx_pipeline.c:158-162,588-596,1070-1086,1517-1529,1601-1609`; `fog_volume.h:57-60`; `fog_volume.c:450-489,619-639,712-730` | **Debug can present stale data as current.** SSR/planar debug use `loaded`. `fog` can show a mirrored map if planar ran and main skipped, or old bytes if both skipped. `fogLut` debug likewise uses allocation alone. `genFrame` is trace-only; contrary to the header, Bloom is not a `genMap` reader. | Debug fixtures normally keep writers active. `scripts/test_fog_hdr_contract.py:36-56` checks stamp presence, not freshness or writer provenance. | Distinct main/planar/LUT sentinels, skip writers one at a time. Assert no stale production use and explicitly report or suppress retained/wrong-view diagnostic data. |
| G14 | P2 | Proven | `features.c:117-139,216-221`; `update.c:1550-1577`; `bloom.c:80-94,116-150,167-173` | **AE-only does not request HDR.** Cold true LDR cannot meter; hot re-enable can use an old adapted value until the next cadenced read. | `bloom`/`display-raw` do not isolate AE-only cold admission and re-enable cadence. | Cold exposure-only; step two luminances across disable/re-enable and trace effective gain and meter epoch. |
| G15 | P2 | Proven | `draw.c:3072-3075,3211-3217,3319-3320` | **Hi-Z allocation is mistaken for production.** The build can skip on missing shader while SSR binds the chain and claims it drew. Distinct from GX-I130 feedback. | `ssr-hiz-route` exercises working reductions, not an isolated missed write. | Depth A→B, skip one build, require a current chain or explicit base-depth/no-SSR route. |
| G16 | P2 | Proven | `draw.c:608-612,683-755`; `bloom.c:479-482,558-573` | **SSGI skip can retain contribution.** Gather early-return leaves the final alias; skipping blur does not bar downstream sampling of its output. | `ssgi-temporal` exercises a working chain. | Warm colored bounce, remove source, skip gather/blur independently; require zero or a current fallback. |
| G17 | P2 | Proven | `gfx_pipeline.c:982-990`; `features.c:134`; `bloom.c:457-468`; `update.c:1550-1557` | **FXAA-only can no-op on cold true LDR.** Its scratch would alias the presented source, so it correctly skips but has no alternate scratch. | Positive FXAA can run with independent HDR/LDR scratch; true-LDR fallback alone does not test this. | Cold FXAA off/on on a fixed diagonal, then repeat after warming HDR. Require distinct scratch or explicit ineligibility. |
| G18 | P2 | Proven | `gfx_pipeline.c:651-671,756-781`; `fog_volume.c:454-479,714-730`; `lensflare.c:101-125`; `src/rhi/gl_state.c:84-87` | **Several restores overwrite separate alpha blend state.** RGB-only saves cannot restore independent alpha factors/equation. This does not establish additive RGB leaking from diffraction. | Optical/SSR/fog gates do not seed asymmetric blend state. | Compare full entry/exit state and render a known-alpha quad immediately afterward. |
| G19 | P2 | Boundary defects proven; ordinary-path reachability unverified | `src/rhi/batch.c:142-159,192-213`; `gfx_pipeline.c:1359-1394`; `bloom.c:122-150` | **Inactive batch append can overrun; failed reads can publish invalid data.** Inactive flush cannot make room at capacity. RT dump/AE do not validate read success before publication; the normal 64² RGBA-float meter fits its buffer, but static storage can retain old bytes on failure. | Sanitizers need the invalid append sequence; capture gates assume valid reads. | Capacity and capacity+1 with/without Begin, canaries and checked upload bytes. Successful red read→rejected read; require no valid meter/dump from retained data. |

## Effect-enable path and sky suspects

- **Editor/settings → authored state → effective predicate → ready resources
  → pass → shader contribution.** The Features panel applies dependency
  closure (`src/tools/gfx/gfx_editor.cpp:9667`; `features.c:267-308`), but
  individual panels and presets can set fields directly. Raw masks optional
  post, fog and TAA jitter/resolve without clearing authored flags
  (`features.c:157-185`; `gfx_pipeline.c:163-177,212-223`;
  `update.c:863-886`). SSGI requires SSAO; TAA jitter is chosen before resolve
  readiness is known. Log each stage of enablement with a skip reason, not just
  the checkbox.
- **Visible sky, reflection sky and fog sky are separate.** The scene uses
  procedural sky, explicitly visible image or clear color. SSR's offscreen sky
  producer is procedural-only (`draw.c:2817-2887`); SSR then independently
  chooses sky/flat fallback, environment and fog delta
  (`draw.c:3321-3404`). Water has its own cube/prior-LUT route. IBL also
  requires environment ambient, shader quality and a ready source
  (`update.c:1286-1315,1370-1376`; `shader.c:1011-1012`;
  `resources/shader/standard.frag:1709-1715`). A visible image is not proof of
  an available reflection LUT or IBL source. First checks: G03, G08, G10 and
  G11.
- **Optical effects do not read the sky LUT.** God rays require HDR staging and
  sample bright depth-qualified sky at LOD 0; lens flare requires a fresh,
  non-aliasing display target and uses `sceneColorLDR` plus HDR depth
  (`godray.c:56-145`; `lensflare.c:57-121`). A dark/blocked source is a valid
  negative case, separate from G01's missing stage.
- **Offscreen policy must be per effect.** Lens flare should admit against raw
  UV with a declared margin and test zero contribution before TAA, at the
  *same* pose with flare on/off and god rays off. Then test live motion with TAA
  separately; history can retain previous flare even with no new flare draw.
  God rays currently steer toward the clamped endpoint, affecting direction
  and falloff (`godray.c:102-114`;
  `resources/shader/gfx_godray_gen.frag:35-80`). This is source-proven
  behavior, not necessarily a bug: keep an explicit edge-shaft policy or use
  the true direction with bounded taps. The flare defect does not require
  stale display contents or bloom.

## Pass order and stale-buffer inventory

Actual order: `gfx_pipeline.c:1635-1694,1905-2006`.

```text
shadow → planar/cube capture → sky seed → opaque/terrain → velocity
  → MSAA resolve → hybrid depth → water → labels → glass/decals
  → SSR normals/color mips/sky+fog LUTs/Hi-Z → SSR/debug
  → scene copy → HDR SSR resolve → SSGI → main volume fog
  → bloom/HDR compose → diffraction/god rays → display → lens flare
  → legacy SSR composite → present → canvas effects/TAA → SSAO/contact
  → overlays/presentation FX → RT inspector
```

| Ownership | Freshness implications |
|---|---|
| **Scene color/depth/mips** | Stable single-sample `hdrScene` identities do not certify color and depth both resolved. Water/glass use separate snapshots and reset capture-valid flags per invocation, but void blits cannot report success (`src/renderer/water.c:850-896`; `draw.c:3692-3735`; `src/rhi/rhi_fbo.c:269-285`). Labels and transparent color are already in SSR mips; transparent depth can remain the background's. SSGI gathers from `hdrScene`, before main fog, not the fogged `ssrScene` (`draw.c:608-633`). |
| **SSR/normals/planar/cube** | `drewThisFrame` resets on skip but is set before submission finishes. The opt-in normal pass clears private color/depth; `normalBufferEnabled` is not a completion token. Planar counts/filled and cube update flags reset at reflection entry; debug and water use weaker checks. Hi-Z builds before SSR but has no build-success token. The corrected GX-I130 scratch chain remains opt-in; its feedback finding, GX-I131 and GX-I132 are not re-reported. |
| **LUTs/AO/velocity/history** | SSR requires current `skyLutFrame`; earlier water permits age one. Fog LUT allows age one for both early forward and later SSR. These stamps do not distinguish texture generations or two draws at one engine frame. Late AO/contact are intentionally previous-draw inputs to forward; that does not admit deleted or wrong-view storage. TAA protects against resolve gaps (`taa.c:227-275`), not every upstream resource failure. |
| **Bloom/diffraction/display** | Display metadata resets per `DrawTo`; Present fails closed if no fresh display result (`gfx_pipeline.c:942-975,1863-1877`). Bloom-off compose neutralizes bloom and sets intensity zero (`bloom.c:537-573`). The half-res HDR star map clears when diffraction runs and is sampled only by that invocation's additive draw. No reader of a skipped star map was identified in bloom, display, RT inspector, preset reload or resize. Resize/unload own storage; buffer-audit registration can expose retained contents without a stale read (`load.c:942-945,1134-1135`; `update.c:565-567,1592-1595`; `gfx_pipeline.c:1777`; `diffraction.c:79-182`). The separate stale-destination hypothesis is G21. |
| **RHI state/buffers** | Texture wrappers flush and invalidate FBO caches; they are not a nestable state stack (`src/wrappers/drawing.c:288-334`). Split-blit sync updates both cached bindings. Hi-Z saves/restores projection and GL state. No new ordinary SSR unit collision established: SSR velocity uses 1, not fog LUT's 21 (`constants.h:89-122`; `draw.c:3373-3399`). Standard's UBO is dormant; inspected light SSBO staging matches the bounded 28-float stride (`shader.c:559-564,1051-1109`). No ordinary VBO/IBO overrun established. |

### Diffraction/bloom transition strip

At fixed dt with a stationary camera and one bright emitter, warm
bloom+diffraction. At frame N turn bloom off through its editor checkbox while
leaving diffraction on; remove the emitter at N+1; disable diffraction at N+2.
Capture native scene, bloom pong, HDR composite **before and after
diffraction**, star map and display, plus actual compose-entry blend state. Use
a diagnostic readback for the star map; the standard inspector does not select
it.

Run three controls: Features-panel disable, cold bloom-off, and injected
additive compose state with a seeded destination. A new star-map write plus a
post-diffraction delta identifies a live effect. A sentinel **before**
diffraction identifies retained HDR destination content. Retained star-map
bytes with no sample do not explain beauty. Run each sequence twice in clean
processes and compare native buffers on the same host.

### Volumetric fog: separate main scratch, planar scratch and reflection LUT

- **Main and planar `genMap` (G13).** Each admitted path clears and immediately
  consumes its own write. Main applies a signed delta to `hdrScene` or
  `ssrScene` before bloom; planar plane 0 uses mirrored VP/depth and adds to its
  capture before the main view samples it. Main skips before both generation
  and add. There is no later Bloom/display `genMap` read. `genFrame` is written
  after the main add and read only in traces
  (`fog_volume.c:324-338,366-368,450-489,619-639,712-730`). If only planar
  runs, `genMap` holds mirrored output and the main stamp does not advance. If
  neither runs, the loaded allocation can retain data indefinitely.
  `fog`/`fogNoTAA` and `fogLut` debug views select by `loaded` alone and can
  overwrite the displayed output with retained or wrong-view data. **That is a
  concrete inspector explanation, not confirmed incident attribution.**
- **Reflection `fogLut` (G03).** The producer requires current procedural sky
  and uses the main camera anchor, sky base and current fog settings; LUT mode
  excludes point lights and marches a fixed sky segment
  (`fog_volume.c:499-514,549-570`;
  `resources/shader/gfx_fog_vol_gen.frag:169-187`). Early forward can use the
  prior delta even when the later build is healthy. Later SSR can use it when
  the build skips. At age two, beauty rejects it, even if debug still shows old
  bytes. A full off frame normally ages out the pre-disable LUT before
  re-enable; same-engine-frame toggles or edits do not. Scene switch zeros both
  stamps; same-scene preset apply resets TAA but does not explicitly invalidate
  fog stamps (`update.c:1143-1150`; `schema.c:1699-1709`). Resize reloads main
  scratch without resetting its trace stamp; diet reload can change the LUT
  generation independently. `matchSceneFog` copies scene fog color on
  generation, not into retained LUT bytes; unchecking it without editing tint
  leaves the last copied authored value (`fog_volume.c:63-71`). The Features
  setter and editor flag writes do not clear these maps (`features.c:289`;
  `src/tools/gfx/gfx_editor.cpp:9918-9921`).
- **Appearance versus stale content.** Distance fog is already applied in
  forward shading (`resources/shader/standard.frag:2107-2125`); direct volume
  then adds a delta, not a second sample of the same scratch. HDR SSR can
  combine a reflected-segment LUT and direct receiver fog; planar then direct
  fog likewise covers separate segments. Legacy SSR mixes after main
  fog/display. No blanket double-application of the same delta was established.
  Clear-depth bypass, mismatched VP, stale shadow copies and reuse of the wrong
  radiance base are separate failure modes (G24/G23/G25/G27).
- **Fog transition strip.** Start 1× MSAA, TAA/SSR/shadows/point lights off,
  with a translated fixed camera, depth wedge and uniform HDR base. Capture off,
  volume-only, distance-only and both. Then add a planar receiver and SSR escape
  ROI. Dump `fog`, `fogLut`, depth and pre/post-fog HDR each draw; use separate
  exact-repeat inspector runs or a non-presenting readback hook. Warm at A,
  step density/tint or camera to B, skip only main after planar, skip both
  writers, skip LUT production for two draws, then disable for a full frame and
  re-enable. Repeat across resize/diet. Record `(draw, view, generation,
  writer, write frame)` and both `hasFogLut` values. Use distinct
  main/planar/LUT sentinels: distinguish **one-draw production acceptance**,
  **persistent inspector retention**, and **no stale main HDR add**.

## Formal-verification candidates

The sibling proof checkout matched `proofs.lock.json:3-10`
(`87ebd3c04077428fef875e5adc0a28594784a1d5`). Existing abstractions include
`RenderTextureLifecycle`, `RhiFbo`, `RhiBuf`, `RhiStateScope`,
`TemporalHistory`, `EffectSources` and `PipelineOrder`. `PipelineOrder` orders
constants, not live conditional dispatch
(`../proofs/GxProofs/PipelineOrder.lean:36-66`). The pin, inventory and kernel
checks are distinct from the C-side source-drift checks
(`Makefile:2596-2615,2635-2650`; `docs/lean_proofs.md:14-29,153-160,230-240`;
`scripts/test_proof_source_contract.py:54-95`). None establishes C refinement.

| Invariant | Abstraction boundary | C-side witness | Difficulty | Would / would not prove |
|---|---|---|---|---|
| Published FBO has compatible live attachments | Image descriptors with generation, extent, samples, format class, aspect/mip/layer; backend success/failure is an input. | `texture.c:422-483`; `src/rhi/rhi_fbo.c:46-85,322-327`; actual incomplete attachment and failed-storage controls. | Medium | Publication/rollback preserve modeled invariants; not driver completeness or capability support. |
| No sampled image overlaps a draw attachment | Per-draw sampled subresources, conservatively including accessible implicit-LOD levels. | `src/rhi/rhi_buffer_audit.c:449-479`; distinct Hi-Z scratch positive and intentional same-image negative. | Medium | Disjoint declared image sets; not completeness of instrumentation or actual shader bindings. |
| Required producer precedes its consumer | Small conditional graph with authored/effective state, success/skip/failure and neutral alternatives. | `gfx_pipeline.c:1635-1709`; `features.c:177-184`; inject G06's missing scratch. | Medium | Every modeled admission has an earlier producer or explicit fallback; not GPU execution or pixel correctness. |
| Freshness implies a successful matching write | Token `(draw, view, generation, aspect, producer)`; commit only on modeled success; explicit prior-draw allowance. | `draw.c:2843-2848,3211-3217`; `fog_volume.c:481-489,499-514,609`; reload, skipped writer and same-frame multi-draw controls. | Medium | No stale token after skip/reload in the model; not truth of the underlying GPU completion signal. |
| Upload/readback range stays within capacity | Byte ranges with explicit integer width/overflow and known pointer extent. | `src/rhi/batch.c:142-213`; `src/rhi/rhi_buf.c:80-85`; `gfx_pipeline.c:1369-1394`; exact-boundary KATs. | Low locally; high across arbitrary callers | Range admission under supplied extents; not C pointer provenance or global memory safety. |
| Scoped state restores every declared field | Enumerated GL/cache state, stack, mutations, early returns and raw-call invalidation; do not posit restore as identity. | `src/rhi/gl_state.c:56-120`; `src/wrappers/drawing.c:288-334`; split-FBO and asymmetric alpha sentinels. | Medium | Equality of modeled exit fields; not unmodeled backend or driver state. |

Start with **freshness tokens and conditional producer order**. They cover the
largest cluster of failures without modeling shading or OpenGL internals.

## Prioritized audit gate matrix

| Priority | Type | Required evidence |
|---|---|---|
| 1 | CPU KAT + live capture | **Projection:** translated-eye fog round-trip and untinted volume witness; front-facing sun inside/outside/behind with a bright clear edge. Assert positive inside and zero offscreen flare delta before TAA. |
| 1 | Live capture + injected state | **Optical admission and diffraction:** cold/warm bloom-off, Raw and editor-vs-closure toggle strips. Verify program/target and pre/post-compose native data; injected additive entry must make a non-replace path fail. |
| 1 | Live native capture + static contract | **Fog freshness:** main/planar/skip sentinels, age-one/age-two LUT decisions, complete disable/re-enable, image-generation change and diagnostic provenance. Replace the `genFrame` symbol-presence assertion with routing assertions. |
| 1 | CPU router KAT + live fault injection | **Fresh fallback:** missing `bloom.scene` with valid `ssrScene`, unresolved MSAA depth, failed fog shadow copy, skipped velocity/Hi-Z/SSGI, SSR-off mips and resize. Require current data or declared neutral fallback, never the warm sentinel. |
| 2 | Static contract + live state sentinel | **Resource and state ownership:** actual sampled attachment/aspect/mip/layer/generation, sampler unit/target, split FBOs, viewport/projection, blend, depth and masks. `Pass_ValidateTable` currently checks names/functions/tags, not dependency correctness (`gfx_pipeline.c:1786-1810`). |
| 2 | CPU KAT + GL object accounting | **Bounds, rollback and evidence:** capacities/strides and inactive append, failed read rejection, balanced create/delete. Exact same-host repetitions for static controls; exclude timing and PNG metadata. |

## Triage and remediation queue

This section is the maintainer-side triage, not part of the audit findings.
Each item is a separate slice; no item authorizes a default change.

1. **G23 — volfog world reconstruction.** Fix `viewPos.w = 1.0` after the
   homogeneous divide in `gfx_fog_vol_gen.frag`, then add the translated-eye
   CPU round-trip and a live main/planar fog capture. This is the first fix
   because it is source-proven, directly matches the "volfog looks wrong"
   report, and is independent of the stale-buffer ownership work.
2. **G20 — lens-flare offscreen culling.** Return raw UV and/or an explicit
   on-screen flag from `sun_uv`; cull in `lensflare.c` with a declared margin.
   Keep the god-ray edge policy explicit. Add a same-pose inside/outside/behind
   gate with zero offscreen flare delta before TAA.
3. **G01 + G22 — optical admission and bloom/diffraction closure.** Cold-process
   god-ray/diffraction runs with bloom/SSGI off, and a Bloom-panel vs
   Features-panel toggle sequence. Fix the staging dependency and the direct
   widget bypass together.
4. **G21 — diffraction destination freshness.** Seed the HDR destination and
   compare blend-disabled, straight-alpha and injected additive entry states;
   only then decide whether the compose path needs an explicit replace/clear.
5. **G03 + G13 — fog LUT/genMap freshness.** Tighten SSR's LUT admission to the
   current draw (or a declared prior-draw policy), add resource-generation and
   writer provenance, and replace the `genFrame` symbol-presence test with
   routing assertions. Add `fog-freshness-transition`.
6. **Remaining P1s.** G02, G04, G05, G06, G07, G08, G09 and G25 each need a
   focused transition/fault-injection gate before any fix.
7. **GX-I134 formal model.** Start with the freshness token and conditional
   producer-order invariants; use the C-side gates above as refinement
   witnesses. Do not model shading or claim C refinement.

## Not verified

No build, unit test, GPU/display gate, capture, benchmark, shader compile,
fault injection or proof check was run. No file was modified, created, deleted
or staged by the audit. The ordinary-route diffraction blend hypothesis,
driver-specific resolve/readback behavior, whether the fog inspector was
enabled, and the precise triggers of the maintainer's reports remain
unverified.
