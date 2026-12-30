<!-- //ai: GFX root authority, ownership and admission contract; source-reviewed at f3d563ac. -->
# gX GFX Root Canon

Status: **normative in-repo architecture contract; partially implemented.**
This document defines which renderer decisions are authoritative and what a
consumer may assume about its inputs. It is not a formal proof, a release
receipt or certification. Implementation notes describe the source at
`f3d563ac`; an implementation gap does not relax the rule.

## 1. Scope and precedence

This is the root contract for GFX. It owns the cross-pass invariants and the
division of responsibility between scene state, planning, production,
consumption and presentation. The following documents own the details:

| Document | Authority |
|---|---|
| [Pipeline contract](gfx_pipeline_contract.md) | Stage vocabulary, target spaces, optionality, display routes and migration exceptions |
| [State machines](gfx_state_machines.md) | Freshness, shader replacement and display publication transitions |
| [Reflection and normal-map contract](reflection_normal_contract.md) | Geometric, tangent and world-space calculations |
| [Reflection pack](reflection_pack.md) | Receiver ownership, capture contents, source selection and diagnostics |
| [Feature manifest](feature_manifest.md) | Feature table, dependency closure and scene target requirements |
| [Feature study](gfx_feature_study.md) | Selection guidance and cost/quality tradeoffs, not runtime admission |

The [November pipeline audit](gfx_buffer_pipeline_audit_2026-11.md) and
[December follow-up](gfx_audit_2026-12_followup.md) are dated evidence.
Their findings and counts are not a live defect list. Consult the
[decision ledger](ideas.md) and current source before carrying a finding forward.

For an ownership conflict, this document takes precedence. For a detailed
transition or calculation, use the relevant specialist contract. Record a
disagreement between source and contract as a gap; do not silently redefine
the contract to match a fallback or a historical implementation.

**Evidence notation:** *implemented* means the named path contains the
relevant mechanism; *partial* identifies a narrower implementation or an
outstanding boundary. Neither means every driver, scene or failure was tested.
Unless qualified, source anchors below are relative to
[`src/renderer/gfx/`](../src/renderer/gfx/).

## 2. Canonical owners

| Decision | Authoritative owner | Consumers may not substitute |
|---|---|---|
| Authored intent | Scene/model state, schema and explicit editor/API edits | A temporary render mask or hardware fallback |
| Feature requirements | `features.c` feature table and `gX_RendererGFX_Feature_NeedHdr` | A second hand-maintained feature list |
| View and execution order | `gfx_pipeline.c::gX_RendererGFX_DrawTo` and `s_gfxPasses` | Global frame number alone or incidental call order |
| Resource lifetime | The allocating subsystem and its load/resize/unload path | A borrowed handle or a debug viewer |
| Product validity | The producer's accepted write, copy or retained-history contract | Allocation, a nonzero name or an enabled checkbox |
| Shader admission | Shader owner validator and compiler/wrapper transaction | Link success or the backend default program |
| Light and shadow availability | Admitted light records, grid and shadow producers | Authored count or allocated layer count |
| Reflection ownership | Receiver policy, accepted captures and resolve | An inferred debug color or confidence alone |
| Display and output | Display router, Present and the selected output owner | The last allocated scene or bloom texture |

## 3. Intent, planning and view identity

### 3.1 Authored state is not effective state

**Rule.** Authored state is the user's requested scene, material and effect
configuration. Effective state is the work admitted for this view after
dependencies, masks, capabilities and available products are considered.
Temporary suppression must not rewrite the authored request.

**Implemented for the feature and Raw paths.** `features.c` owns
`gX_RendererGFX_Feature_Set`, `gX_RendererGFX_Feature_HasEffects`,
`gX_RendererGFX_Feature_FogEnabled` and `gX_RendererGFX_Feature_SsrHdrEnabled`.
The feature setter applies dependency closure in both directions (enabling
prerequisites and disabling dependants). Direct flag edits and preset loads can
bypass that closure; `gX_RendererGFX_Feature_PlanLog` reports a
missing-dependency mask rather than silently correcting it. Raw is reversible.
A masked producer must also cease supplying its consumers and history.

### 3.2 A view is a rendering invocation, not merely a frame

**Rule.** A frame is a simulation/render time step. A view is a particular
render invocation with its camera, projection, extent, destination and
capture role. Two views can share a frame number. A view-dependent product
must match its consuming view or have an explicit cross-view reuse contract.

**Partial.** `gfx_pipeline.c::gX_RendererGFX_DrawTo` refreshes the render
camera and resets display routing per invocation;
`viewport_grid.c::gX_RendererGFX_ViewportGrid_Draw` renders multiple targets.
Several freshness predicates still use frame stamps rather than a complete
view identity. Safe-state restrictions are not general multi-view isolation.

## 4. Resource ownership and production

### 4.1 Storage is not content

**Rule.** The resource owner allocates, resizes and retires storage. The
producer establishes the meaning, coverage and freshness of its contents.
The consumer checks the producer's admission predicate. Allocation, FBO
existence, successful binding and attempted submission are insufficient.

A product is usable only when its required writes completed for the right
target, extent, view and lifetime. A partial product is usable only where
its owner explicitly describes the accepted subset. Never sample an image
being written by the same draw.

**Implemented on named paths.** `gfx_pipeline.c::Pass_Run_SceneCopy` and
`features.c::gX_RendererGFX_Feature_SceneCopyCurrent` distinguish a current
copy and its destination. `draw.c::gX_RendererGFX_Planar_GetCapture` admits
a capture rather than treating an allocated plane texture as a result.

### 4.2 Freshness is product-specific

**Rule.** Current-frame products expire on a skipped or rejected production.
Persistent assets and temporal histories have separate validity rules.
Resize, replacement, scene change or discontinuity must invalidate affected
products before reuse. A recycled graphics name is not a lifetime identity.

**Implemented on named paths; partial across views.**
`velocity.c::gX_RendererGFX_Velocity_Draw` clears and republishes its write
stamp; `velocity_invalidate_continuity` invalidates motion continuity.
`contact.c::gX_RendererGFX_Contact_Current` deliberately admits the immediately
preceding frame's accepted map. `taa.c::gX_RendererGFX_TAA_CheckHistory`
owns TAA continuity. Do not generalize one product's age rule to another.

### 4.3 Color and depth are separate admissions

**Rule.** A scene-color consumer requires fresh color. A scene-depth
consumer requires fresh color and accepted depth. A verified far-depth
clear is usable fallback depth, not recovered scene geometry. Failed color
resolve rejects both classes of consumer; a failed depth clear rejects depth
consumers even if color survived.

**Implemented.** `draw.c::gX_RendererGFX_MSAA_Resolve` distinguishes resolve
and clear outcomes; `common.h::gfx_common_depth_admitted` is the shared
consumer predicate. The [freshness table](gfx_state_machines.md) specifies
the transition cases.

## 5. Execution and shader admission

### 5.1 Order follows dependencies

**Rule.** Execute producers before their current-view consumers. Declare
previous-frame dependencies explicitly. Keep scene-linear work before the
display transform and display-referred work after it, subject to the
documented compatibility routes.

**Implemented as an ordered pass table.** `gfx_pipeline.c::s_gfxPasses` is
the execution authority. Shadow and reflection captures precede scene
shading; clusters precede opaque lighting; resolve precedes resolved-depth
effects; transparent color precedes SSR inputs; HDR SSR resolve precedes fog
and bloom; display precedes Present. Present is not the last table entry:
output effects, history producers, overlays and inspection have later slots.
The conceptual stage diagram is not a second executable schedule.

### 5.2 Shader replacement is transactional

**Rule.** Admit an owned, non-default candidate only after compilation,
linking, resource admission and owner interface validation. Rejection retains
the admitted program and recipe. Automatic reload must pass the same owner
validation before a deferred swap. Never retire a borrowed default.

**Implemented for the validated GFX path.** See
`shader.c::gX_RendererGFX_Shader_LoadInternal`,
`gX_RendererGFX_Shader_ValidateCandidate` and `gX_RendererGFX_Shader_Reload`,
[`gX_Shader_Wrapper_Reload_Validated`](../src/wrappers/shader.c) and
[`gX_Shader_Compiler_Watch_Ex`](../src/common/shader_compiler.c).
Validated replacement transactions watch the resolved include closure for
every supplied stage; dependency definitions follow defines changes and
successful reloads rebuild the closure before publishing a new program.

## 6. Materials, lighting and reflections

### 6.1 Preserve the meaning and space of each input

**Rule.** Decode color according to its declared import policy, once.
Normal, height, roughness, metalness, AO and masks are data. Transform
tangent-space shading normals before world-space calculations. Exact
planar projection uses the geometric plane; parallax changes shading UVs,
not macro depth, the plane or the SSR origin.

**Implemented on the standard material path.** `model.h::gltfColorDecode`
is an opt-in import control. In
[`standard.frag`](../resources/shader/standard.frag), `GX_TANGENT_NORMAL`,
`calc_normal`, `calc_ssr_normal` and `reflection` distinguish detail normals,
world-space SSR normals and geometric mirror projection. Depth-derived
normals cannot recover normal-map detail.

### 6.2 Lighting consumes admitted records and storage

**Rule.** Bound light iteration by the current admitted record count and
physical storage. Build a view's cluster grid only if its dimensions fit.
An unavailable grid uses bounded non-clustered lighting; stale mask bits
must not select retained tail records.

<!-- [ai: idea=GX-I349] active-span clear, batched full masks and banked tile writes preserve grid admission. -->
**Implemented on the bounded grid and light-upload paths.**
`clusters.c::gX_RendererGFX_LightClusters_Build` checks grid admission;
`shader.c::gfx_light_ssbo_storage_ok` checks backing storage.
`standard.frag::main` owns the clustered and direct iteration branches.
`clusters.c::Cluster_ClearActiveGrid` clears only the compact `tilesX*tilesY`
active span for partial coverage, `Cluster_OrTileRect` writes each admitted
light's partial bit into its one RG32UI bank across compact rows, and
`Cluster_ApplyAllTiles` batches full-coverage masks across both banks in one
active-span pass without a separate clear when no partial light exists. The
fixed-capacity tail is never uploaded or sampled, and the grid optimization
must not become the authority for which lights exist.

<!-- [ai: idea=GX-I247] point-atlas capacity and transactional admission update -->
### 6.3 Shadow publication requires accepted coverage

**Rule.** Publish only the sun/CSM layers and complete point-light face sets
actually produced. Point slots must fit both the engine limit and the
hardware layer budget divided by six. Never alias an excess slot onto
another light. Missing coverage is lit, not a retained shadow.

**Implemented for source admission and fog point-atlas admission.**
`light.c::gX_RendererGFX_PointShadow_CacheLimits` and
`gX_RendererGFX_PointShadow_InitArray` own capacity and promotion.
`draw.c::gX_RendererGFX_Draw_Shadow`, `gX_RendererGFX_PointShadow_Draw`
and `gX_RendererGFX_Shadow_GetSun` own production and selection.
`fog_volume.c::FogVolume_UpdatePointShadowCopies` independently validates
admitted current copies, fits the atlas tile to `maxTextureSize`, and
initializes texture/FBO state transactionally before publishing tiles.

### 6.4 Reflection priority belongs to the receiver

**Rule.** Prefer an accepted exact capture on a tagged planar receiver.
Use the explicit local-plane path for curved receivers. SSR supplements
eligible visible geometry; a miss must retain an admitted environment,
probe, sky or explicitly enabled planar fallback. Forward refraction owns
its own pixels. Water has its own sky and object-hit policy.

**Partial.** `draw.c::gX_RendererGFX_Planar_ModelAdmitted`,
`gfx_pipeline.c::Pass_Run_PlanarOwner`, `Pass_Run_SsrResolve` and
`standard.frag::reflection` provide separate admission and ownership
mechanisms. The [reflection pack](reflection_pack.md) records the current
flag combinations and remaining arbitration limitations. A source-map label
reports the resolved source; it does not confer ownership.

## 7. Display, publication and failure safety

### 7.1 Transform once; publish explicitly

**Rule.** HDR beauty crosses one display transform. Scene material gain is
not display exposure. Raw still performs its display mapping. The direct
no-HDR linear-UNORM route and legacy post-display SSR route are explicit
exceptions in the pipeline contract, not interchangeable HDR inputs.

**Implemented on the declared routes.** `bloom.c::gX_RendererGFX_Display_Draw`
checks the actual draw destination; `gfx_pipeline.c::Pass_Run_Display` and
`Pass_Run_Present` route the result. Beauty, verified output clear and
failed publication are distinct outcomes. `taa.c::gX_RendererGFX_TAA_Resolve`
requires beauty; neither a clear nor a failed publish supplies history.

### 7.2 Admit limits before use; fail without publishing partial state

**Rule.** Check stage-specific GPU budgets, dimensions, array layers,
storage sizes and CPU count arithmetic before allocation, upload or dispatch.
Stage replacements until complete. On failure retain a still-valid previous
resource or disable the affected product, release partial ownership and
report the fallback. Never silently narrow an index or claim missing data.

**Partial.** `shader.c::gX_RendererGFX_Shader_LoadInternal`,
`model.c::gfx_model_bone_upload_cap`, `particle.c::gX_RendererGFX_Particle_Init`,
`weather.c::gX_RendererGFX_Weather_Init`, `splat.c::gX_RendererGFX_Splat_Init`
and `glb_loader.c::glb_extract_animations` provide bounded or transactional
paths; animation clip and per-clip channel truncation reports imported,
source and limit counts. The transparent model sort workspace covers the full
model heap (`gX_GFX_MODELS_HEAP_MAX`), so models beyond the former 128-entry
bound are not dropped. These are not a renderer-wide guarantee of allocation
recovery.

## 8. Known open boundaries

Source-visible gaps at the review revision, not a complete audit queue:

- **View identity:** frame-only stamps such as `contact.c::gX_RendererGFX_Contact_Current`
  do not independently establish camera or destination continuity.

A fix closes a boundary only for the behavior it establishes. Record the
owner, rejected case, fallback and recovery witness alongside the change.
Use the [gate matrix](../gates.toml) for executable evidence; a passing
unrelated gate or a plausible screenshot does not establish admission.
