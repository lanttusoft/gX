<!-- //ai: root RHI boundary contract, reconciled with the GX-I171 audit and subsequent renderer admission work. -->
# gX RHI Root Contract

**Status: normative target boundary for the public beta.** This document
defines what callers may rely on, what an implementation must preserve and
where the current implementation still needs caller discipline. It is not
a claim of complete single ownership, backend portability or certification.

The shipped engine uses raylib and OpenGL. The RHI is currently a GL façade
with substantial ownership and validation machinery. The
[RHI boundary audit](rhi_boundary_audit_2026-11.md) records the original
findings and their remediation; its historical findings are not a list of
current defects.

**Must** and **must not** below specify the contract. **Current** describes
implemented behavior. **Gap** identifies a limit of the present boundary.

## 1. Authority

The RHI owns the engine's interface to GPU operations. The renderer owns
the meaning of those operations and whether their results may be consumed.

| Owner | Authority | Boundary |
|---|---|---|
| [RHI](../src/rhi/) | GL entry points, capability detection, engine-created GPU objects, bindings, submission, queries and diagnostics | No scene policy, effect selection or frame-freshness decisions |
| [Raylib backend](../src/backend/raylib/) | Native context/window integration, raylib resources, native drawing and default objects | Exposes backend operations through the wrapper seam; native objects retain their native ownership |
| [Wrappers](../src/wrappers/) | Engine-facing handles, conversions, native/RHI dispatch, shader wrappers, binary-cache key/load/save, batch and target transitions | Must preserve provenance and use the matching destruction path |
| [Shader compiler](../src/common/shader_compiler.c) | Preprocessing, include/dependency resolution, watch registration and candidate source construction | The program owner admits the linked interface and authorizes replacement |
| [Renderer](../src/renderer/) | Pass order, resource requirements, binding layouts, feature admission, barriers, rollback and publication | Must consume RHI failure and submission results |
| [Tooling](../src/tools/) | Inspection, editing, capture requests and explicit diagnostic controls | Uses the same resource and state contracts as runtime callers |

New renderer and tooling code must use `gX_RHI_*`, the engine drawing
wrappers or an established higher-level owner. Direct `gl*` and `rl*`
operations require an explicit seam identifying the operation, owner,
capability guard, state effects, restoration and evidence. A diagnostic
build alone does not grant an exception.

Current direct-GL seams include the integer grid and compute path in
[clusters.c](../src/renderer/gfx/clusters.c), texture inspection/copy in
[oracle_gpu.c](../src/renderer/gfx/oracle_gpu.c), and readback probes in
[terrain.c](../src/renderer/gfx/terrain.c) and
[draw.c](../src/renderer/gfx/draw.c). These are existing boundary debt,
not templates for new general-purpose GL access.

### Context and backend transitions

<!-- [ai: idea=GX-I349] live-program verification bounds repeat-bind skipping. -->
- The main thread owns the current GL context, including creation, uploads,
  compilation/linking, drawing, readback and destruction. Workers may prepare
  CPU data; completion of a CPU job does not transfer context ownership.
- Initialize RHI context diagnostics after context creation. Release GPU
  resources before losing the context. Cached caps and object names belong
  to that context; a numeric name is not a cross-context identity.
- Flush pending native and gX batches before changing state on which queued
  work depends. At a native/raw transition, reconcile or invalidate every
  affected cache before relying on a cached bind.
- `gX_RHI_Shader_Use` makes the requested engine program active without
  changing raylib's shader tracker. The raylib backend installs an
  active-program observer after window creation: raylib's `rlEnableShader`,
  `rlDisableShader` and batch binds and the engine's direct validation and
  depth-probe binds notify the cache, so a request matching the notified
  active program skips a redundant `glUseProgram` without a GL query while
  validation is disabled. An out-of-band direct `glUseProgram` while that
  observer is installed requires a `gX_RHI_Shader_NotifyProgramUse` call
  afterward; un-notified foreign binds are outside this cache contract. With
  no observer installed, repeated requests query live `GL_CURRENT_PROGRAM` and
  repair desync before skipping. Observer enable/disable stays paired with
  callback registration/removal: enabling starts invalid and disabling clears
  the cache and restores live-query fallback. The backend removes the callback
  and disables the observer before context teardown. Validation-enabled binds
  remain unconditional. The skip assumes the supported engine-managed shader
  lifecycle (successfully linked programs, no active transform feedback) and
  is not an error/relink probe. Raw-program registration selects the
  mesh/uniform dispatch path; it does not transfer ownership or set up
  material maps.
- Current non-lean thread assertions reject foreign calls on instrumented
  paths. They are neither a context lock nor coverage of every GL entry point.

See [architecture](architecture.md), [backend study](backends.md) and
[porting conventions](porting.md).

## 2. Capability and failure admission

[`gX_RHI_GetCaps`](../src/rhi/rhi_caps.h) reports detected capabilities.
The renderer's [GL feature policy](../src/renderer/gfx/gl_level.h) may
restrict them. A requested level, compiled API, extension string or editor
checkbox alone cannot admit an operation.

Before creating a resource or selecting a shader variant, the owner must:

1. Check the required feature, usable entry points and supported format/path.
2. Fit dimensions, levels, layers, samples, attachment count, stage-specific
   sampler budgets, combined units, uniform budgets and indexed bindings to
   the applicable hardware **and** engine limits.
3. Check arithmetic before narrowing counts, offsets or allocation sizes.
   Use the fitted bone and instance palettes consistently in shaders and
   uploads. A six-face point-shadow allocation consumes six array layers.
4. Choose a defined fallback, reduced configuration or rejection when the
   request cannot fit. Never silently address storage beyond the admitted size.

The caps struct is not an exhaustive GL limit table. Query additional limits
through the boundary when required. Hardware support and successful storage
allocation are separate admission decisions.

### Resource transaction

Construct a candidate privately: validate inputs → allocate names → allocate
storage → initialize required contents → attach/link → check → publish.
A generated name alone proves neither storage nor usability.

On failure, release every owned partial object, undo temporary bindings and
return the documented failure result. Preserve the previous admitted tuple
when replacing it transactionally; otherwise leave a coherent unavailable
state. Never publish a mixture of old and candidate handles. A failed
allocation must not turn a subsequent attachment into an operation on FBO 0.

Current APIs have different result conventions: object constructors commonly
return zero on failure; `Tex_Storage2D/3D` and `FBO_Gen` use status returns.
Check the specific API and generated names. Thin `void` calls do not provide
a success receipt. A producer must establish acceptance before publishing.

## 3. Resource postconditions

### Textures and samplers

See [rhi_tex.h](../src/rhi/rhi_tex.h), [rhi_tex.c](../src/rhi/rhi_tex.c)
and [wrapper texture ownership](../src/wrappers/texture.c).

| Operation | Required postcondition |
|---|---|
| Create/import | The live name has the correct target. Register externally created non-2D objects before target-dependent operations. |
| Allocate 2D/cube/array | Dimensions, sized internal format, face/layer count and allocated levels match the admitted description. Cube faces follow the engine's documented orientation and order. |
| Allocate mip levels | Every advertised level exists on immutable and mutable paths; `MAX_LEVEL` fits storage. Allocation does not imply initialized mip contents. |
| Publish format | Preserve the real storage format for compatibility decisions. A wrapper format hint may be approximate; unknown is preferable to a fabricated layout. |
| Filter/wrap/bias | Apply parameters to the object's target. Select mip filtering only with a usable chain. Replay applicable policy after late load, resize or bias-only edits. |
| Anisotropy | Set min/mag as well as the requested limit, clamp to detected support, reset to 1 on downgrade and omit unsupported extension writes. |
| Multisample | Require support and compatible sample counts/formats. Do not apply ordinary filtering, wrapping or mip generation; resolve before ordinary `sampler2D` consumption. |
| Shared sampling | Use a per-unit sampler when consumers need different sampling policy on a shared allocation. Restore or remove the override when its scope ends. |
| Delete/reuse | Retire the owned name once, unregister its target and evict its unit references. A recycled name must not inherit the previous object's metadata. |

The target registry and unit shadow are bounded. The current unit shadow
tracks 32 slots and distinguishes simultaneous bindings by target. It is
not the driver's combined-unit limit or a complete view of foreign binds.
After registry overflow, the unit-bind path refuses to guess an unknown
target. Do not depend on implicit 2D fallback for a non-2D object.

A draw must not sample a texture image that it is simultaneously writing
without a specifically supported isolation mechanism. The normal Hi-Z path
uses a scratch copy; its legacy feedback control is not a general exception.

### Framebuffers and render targets

See [rhi_fbo.h](../src/rhi/rhi_fbo.h) and
[rhi_fbo.c](../src/rhi/rhi_fbo.c).

| Operation | Required postcondition |
|---|---|
| Assemble | Check the name, intended attachment kind, target, face/layer/level, dimensions, samples and draw/read routing. Check completeness after the configuration is established. |
| Borrow depth | Record the actual owner. Attachment does not transfer ownership. Restore displaced attachments before returning a borrowed target. |
| Delete | Destroy the owned FBO and only its owned attachments. Preserve unrelated split bindings; a deleted bound FBO cannot be restored by name. |
| Resolve | Check color and depth separately, verify compatible depth formats and restore both prior bindings on every exit. |
| Read back | Verify the read target, destination capacity and transfer layout. Isolate pack state and pixel-pack buffer bindings when reading into CPU memory. |

Completeness does not prove that depth is a texture, that it is sampleable,
or that any attachment contains current-frame data.

Current `gX_RHI_FBO_Create` binds the new FBO on success; an incomplete
candidate is deleted and the bindings return to zero. `gX_RHI_Blit` binds
its source for read and destination for draw. Neither is a general
save/restore scope. `CreateLayerDepth` preserves split bindings.
`DeleteWithAttachments` takes zero for a borrowed depth. Formatted RHI
targets use that ownership path; legacy native targets use backend unload.

The renderer owns resolve freshness. A failed color resolve cannot admit
color or depth consumers. With fresh color, a verified far-depth clear may
admit the defined fallback; a failed clear cannot. See
[GFX state machines](gfx_state_machines.md).

### Buffers, vertex input and compute

- The [buffer API](../src/rhi/rhi_buf.h) owns engine VAO/buffer operations.
  The mesh owner supplies compatible attributes, strides, offsets, index
  width and counts. Element-buffer binding belongs to the VAO.
- A zero or unusable VAO is not a successful mesh submission. Validate the
  index byte range, including offset, against the actual EBO allocation.
- Validate subdata ranges against actual storage. Changing or orphaning
  storage invalidates assumptions about its contents and capacity.
- UBO/SSBO indexed bindings must fit the applicable limits and provide the
  range required by the linked block. A nonzero SSBO name alone is insufficient.
- Compute requires admitted shader, dispatch dimensions, live SSBO/image
  bindings and compatible access/format. The producer selects barriers for
  the next consumer. Dispatch alone does not establish visibility.
- Lifetime belongs to the creator or an explicit transferee. Foreign
  raylib buffers are not owned merely because the debug registry observed
  them. Registry generations support diagnosis, not automatic lifetime safety.

See [submission](../src/rhi/gl_draw.c), [buffer implementation](../src/rhi/rhi_buf.c)
and [compute admission](compute_shaders.md).

### Programs, queries and labels

The backend default program, its location table and default texture are
borrowed. Never delete them, free their tables or admit the default program
as an owned raw registration, cache entry or reload candidate.

A candidate must contain every required shader stage, link successfully and
pass its owner's interface checks: required attributes, uniforms, sampler
types/units, blocks and resource budgets. Optional optimized-out locations
must be explicitly permitted. Preserve the [matrix upload convention](porting.md).

A [binary-cache](shader_cache.md) hit must match processed inputs, driver,
dialect and cache version, pass link checks and rebuild the required location
table. Invalid entries fall back to source. Cache success does not replace
interface admission.

Both explicit and watched reloads must validate before swap. Rejection
retains the admitted program and recipe; successful replacement transfers
the new owned tuple and retires the old owned tuple once. Invalidate stale
locations, registrations and validation descriptors on retirement. See
[shader wrappers](../src/wrappers/shader.c) and
[reload transitions](gfx_state_machines.md).

[Queries](../src/rhi/rhi_query.h) require target availability, balanced
execution and explicit deletion. Poll before consuming a result; do not
overwrite a pending timer pair. `Timer_GetMs` is explicitly blocking.
Debug object labels and balanced pass groups provide attribution where
supported; neither a label nor a missing callback establishes validity.

## 4. State scopes

A state-changing operation must declare whether it leaves state installed,
restores its caller or establishes a documented baseline. A restoring scope
must unwind on success, rejection, cancellation and every early return.

| State | Scope postcondition |
|---|---|
| Framebuffers | Preserve draw and read independently. Save actual bindings at a foreign boundary; invalidate stale tracking before restoring. Restore applicable draw/read buffer selection. |
| Blending | Restore enable, four RGB/alpha factors and both equations. Restore factors first because the factor helper resets the equation to ADD. |
| Raster | Restore viewport origin and extent, scissor enable and box, cull enable/mode, front-face winding and applicable polygon mode. |
| Depth/color | Restore depth test, comparison, write mask and all color write channels. Scope additional stencil/clear state when changed. |
| Program/vertex input | Restore the previous program, including zero, and VAO. Preserve any VAO contents modified by the operation separately. |
| Texture/sampler | Restore active unit, its per-target bindings and sampler; repair unit tracking. Scope every additional unit touched. |
| Matrices | Balance projection/modelview stacks and restore the correct backend or RHI matrix state for the transition. |
| Transfer/indexed state | Explicitly scope pixel pack/unpack, PBO, image, indexed buffer and MRT routing changes outside the general snapshot. |

Current [GL state save/restore](../src/rhi/gl_state.c) covers the active
unit's 2D, 3D, cube, 2D-array and multisample bindings, not all units. It
records draw buffer 0, not an arbitrary MRT vector. It is not a complete GL
context snapshot. Use [narrow state helpers](../src/rhi/rhi_state.h) where
their postconditions suffice.

`GetDrawFBO`/`GetReadFBO` can report zero for an invalidated tracker.
`Resolved` handles that sentinel; `Actual` queries GL even when a populated
cache disagrees. Unknown state is not evidence that the default FBO is bound.

[Drawing target scopes](../src/wrappers/drawing.c) drain both queues.
Nested `BeginTexture`/`EndTexture` restores the enclosing draw/read split,
viewport, drawing metadata and matrices. The outermost end deliberately
returns to the default framebuffer and screen projection. Keep scopes
balanced and within the current eight-entry target stack; overflow does
not provide a valid nested restoration guarantee.

## 5. Validation and observability

Checked operations must separate pre-existing GL errors from errors caused
by the operation. Drain at an intentional attribution boundary and inspect
each critical result before another drain can erase it. Do not classify an
error as harmless from its numeric code alone.

Inspection must preserve the state it examines. Texture parameter and
viewport probes restore temporary bindings. The non-lean debug state
snapshot compares live and tracked state without consuming pending errors.
Pre-draw validation deliberately drains pending errors; fault injection
deliberately mutates test state. Neither is a passive snapshot.

The GFX scene reads the debug environment switches at scene setup; the
editor's RHI panel can toggle the main and strict flags interactively.

| Control | Current behavior |
|---|---|
| `GX_VALIDATE=1` | Pre-draw diagnostics for program, FBO, viewport, tracked textures and pending errors; ordinary validation failures log and continue |
| `GX_VALIDATE=2` | Strict rejection on failed instrumented checks; skipped draws are counted |
| `GX_VALIDATE_SAMPLERS=1` | With validation, inspect active samplers, units, targets and format classes |
| `GX_VALIDATE_COMPUTE=1` | With validation, preflight active SSBO ranges and image bindings |
| `GX_BUFFER_TRACE`, `GX_DUMP_CAPS` | Buffer ownership diagnostics and live capability/backend comparison |
| `GX_GL_CALL_TRACE`, `GX_GL_ERROR_BUDGET`, `GX_GL_MESSAGE_RING` | First-error context, pass/frame accounting and bounded callback history |

Sampler and compute checks are separate opt-ins because a gated shader path
may park an active resource on an unbound unit. Known-dead buffer guards
and foreign-thread rejection have their own skip behavior.

The [validation](../src/rhi/rhi_validate.c) and
[debug](../src/rhi/rhi_debug.h) guards define the payload boundary.
`GX_LEAN_RELEASE` removes extended diagnostics including ownership tracking,
thread assertions, sampler/compute preflight, injection and detailed traces.
Do not make correctness depend on those checks. Basic pre-draw validation
and extended debug instrumentation are distinct surfaces.

A draw reaching GL is not proof of correct pixels. Conversely, a skipped
draw cannot publish a fresh producer result. Consume submission status or
the applicable reject witness at the producer boundary.

## 6. Evidence and remaining limits

The [gate matrix](../gates.toml) and individual fixtures define evidence
scope. These are regression witnesses, not a statement that every path,
driver or combination has been exercised.

| Make target | Boundary witnessed |
|---|---|
| [`rhi-fake-gl-check`](../scripts/rhi_fake_gl_check.py) | CPU fake GL: target/name reuse, eviction, borrowed attachments, split binds, allocation failures and rollback |
| [`rhi-gl33-check`](../scripts/rhi_gl33_check.py) | Strict desktop 3.3: sampler transitions, mutable mips, state round trip, validation negatives, thread and debug probes |
| [`rhi-compute-check`](../scripts/rhi_compute_check.py) | Desktop 4.3: SSBO/image dispatch and rejection, readback, object labels and groups |
| [`rhi-gles-check`](../scripts/rhi_gles_check.py) | Isolated surfaceless EGL, Mesa software ES 3.2, loader, texture/FBO/VAO/shader/readback and ES preprocessing |
| [`msaa-depth-resolve-check`](../scripts/msaa_depth_resolve_check.py) | Resolve success, forced failure and current-frame fallback/publication |
| `texture-filter-asset-check`, `ssr-hiz-route-check` | Live sampler policy replay and isolated mip reduction |
| `shader-cache-check`, `gfx-shader-reload-check` | Cold/warm/corrupt binaries and candidate admission/rejection |
| `light-bounds-check`, `compute-feature-check` | Renderer capability fitting and compute resource failure/recovery |
| `hw-report-check`, `editor-host-check` | Backend/caps comparison and editor diagnostic surface |
| `gl-audit` | Static scope and selected raw-state patterns; not a runtime state oracle |

See also [static analysis](static_analysis.md) and the
[RHI source contract tests](../scripts/test_rhi_boundary_contract.py).

**Remaining limits:** raylib and gX still share live GL state; raw seams,
bounded trackers and caller-managed restoration remain. Buffer ranges,
resource provenance, barrier choice and transactional publication are not
universally enforced by opaque handles or by every low-level helper.

The headless GLES loader/context slice exists. Windowed ES remains disabled
at startup following a compositor-impacting failure. The isolated ES fixture
does not establish a safe window path, ES 3.0-only hardware support, real-device
coverage, ES compute, or mobile/Web platform integration. Those portability
boundaries remain deferred as described in the [backend study](backends.md).
