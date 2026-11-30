# gX — RHI boundary audit

<!-- //ai: RHI boundary audit with incremental remediation slices. -->

Status: audit at `fd2bb81`; remediation is tracked in the log below. The
anisotropic 2D texture fix in that commit is confirmed.

## Method

Read-only `openai/gpt-6.2-sol` audit of the RHI (`src/rhi/`), the raylib
backend (`src/backend/raylib/`), the wrapper seam (`src/wrappers/`) and the
direct-GL sites in `src/renderer/gfx/`. No builds, unit tests or GPU gates
were run by the auditor.

Motivating case: `gX_Texture_SetFilter` delegated 2D textures to raylib's
`SetTextureFilter`, whose anisotropic branch set only the anisotropy limit
and left the loader's `GL_NEAREST` min/mag in place. The target-aware RHI
path already set linear min/mag, but 2D never reached it. The runtime trace
now reports filter 5, min/mag 9729 and limit 16.

Historical context: the gameX GLFW backend was the single-owner path — GLFW
created the context and input, gX owned GL state. [`backends.md`](backends.md)
records it as roughly 3,800 lines of raylib modules replaced
(draw2d/matrix/batch/text). The public tree currently ships only the raylib
backend, so the dual-owner problem described here is the cost of that bridge,
not a missing renderer feature.

## Verdict

No P0. gX has a GL façade rather than one owner of GL state and resource
lifetime. The highest-risk boundary gaps are below; each is a candidate for
a focused fixture before any renderer-default change.

## P1 findings

| Finding | Evidence | First test |
| --- | --- | --- |
| Borrowed raylib default shader can enter the owned hot-reload/raw registry and later be deleted. | `src/wrappers/shader.c:522`, `src/renderer/gfx/shader.c:417`, `src/common/shader_compiler.c:1372` | Inject initial compile/link failure then a valid edit; assert default ID/table and native text survive, no fallback enters the cache/owned registry, and a failed geometry stage is not admitted as V+F. |
| Formatted RT teardown bypasses RHI target/unit/FBO bookkeeping; raylib deletes the currently attached depth and clears both FBO bindings. | `src/wrappers/texture.c:526`, `src/rhi/rhi_tex.c:329`, `src/backend/raylib/raylib_wrappers_texture.c:280` | CPU fake-GL: repeated create/reallocate/unload with name reuse, distinct read/draw bindings and a borrowed depth; check registry, cache and actual attachments. |
| State save/restore is not a round trip: blend equations restore before factors; VAO/texture/sampler/scissor are not saved; FBOs restore through cached binds. | `src/rhi/gl_state.c:84`, `src/rhi/rhi_state.c:181`, `src/wrappers/drawing.c:288` | Seed asymmetric blend state, split FBOs, CW winding and program zero; round-trip native flush → RHI draw → restore and a nested scope. |
| Sampler policy diverges: anisotropic → point/bilinear/trilinear does not reset the anisotropy limit; LOD-only changes skip loaded RTs; bias/filter code hardcodes 2D. | `src/wrappers/texture.c:321`, `src/renderer/gfx/update.c:293`, `src/renderer/gfx/texture.c:104` | Same-object point → 16× → trilinear → point, then bias-only edits and late load/resize; inspect min/mag, float anisotropy/bias, wrap and levels on 2D/cube/array/MSAA. |
| Allocation failure is not transactional in CSM, Hi-Z and FBO-name paths; a partial tuple can be published. | `src/renderer/gfx/update.c:1052`, `src/renderer/gfx/update.c:1902`, `src/rhi/rhi_fbo.c:91` | Fail first/second texture, FBO name and attachment independently; assert no partial tuple, no default-FBO attachment, no leaked half on retry. |
| MSAA depth resolve is not a complete contract: legacy unsized depth can be 32F; color failure is drained before the separate depth blit; the blit replaces both FBO bindings. | `src/renderer/gfx/texture.c:426`, `src/renderer/gfx/draw.c:166`, `src/rhi/rhi_fbo.c:223` | Extend `msaa-depth-resolve-check` with legacy depth, color failure and split bindings; verify actual color/depth pixels and binding postconditions. |
| Unit tracking is advisory: one entry per unit cannot represent simultaneous 2D/cube/array binds; Hi-Z can sample an attached mip without isolation. | `src/rhi/gl_draw.c:505`, `src/wrappers/shader.c:916`, `src/renderer/gfx/draw.c:3622` | Per-draw fixture with two sampler types, slot aliases and an attached texture; compare Hi-Z with a CPU min pyramid on odd sizes. |

## P2 findings

- Mip/format metadata can disagree with storage; ordinary 2D filtering uses
  raylib for point/bilinear/trilinear while cube/array use RHI; mip-less PNGs
  fall back to linear for trilinear/anisotropic; immutable-level fallback
  advertises levels it may not have generated.
- Buffer/compute ownership is caller-side: VAO/EBO and index width are
  part of the raylib ABI, no shared range/orphan contract, and barriers are
  consumer-specific.
- Shader cache/location contracts need cold/warm/invalid-binary and
  recycled-ID negative tests.
- Portability: GLES is not a working port; anisotropy has no capability
  check; a complete FBO does not prove its depth is a sampleable texture;
  the generic `0x502` benign label has no call attribution.
- Validation logs rather than rejects and can itself change texture binding
  state; scalar NaN injection is not type-aware.

## First slice

Two small fixtures, no renderer-default change:

1. A CPU fake-GL ownership/failure test for the target registry, RT teardown
   and borrowed-shader fallback.
2. A strict GL 3.3 fixture for same-object sampler transitions, split-FBO
   restore and a raylib/RHI state round-trip.

The GLFW backend remains the historical reference for a single-owner path;
reviving it is a scope decision, not a prerequisite for these fixes.

## Remediation log

<!-- //ai: fixture and state-round-trip slice of GX-I171. -->

- **2026-11-25 — same-object sampler reset and bias replay.** Anisotropy is
  reset to 1 on a point/bilinear/trilinear downgrade for 2D and registered
  cube/array targets. The requested limit clamps to
  `gX_RHI_Caps.maxAnisotropy`, detected from
  `GL_EXT_texture_filter_anisotropic`, so an unsupported context skips the
  extension parameter instead of emitting it. Bias-only changes now replay to
  loaded render targets (per-target `filterLodBias`), late 2D loads inherit
  the current bias, and filter/bias writes use the object's registered target
  instead of hardcoded `GL_TEXTURE_2D`.
  `GX_T_TEXTURE_FILTER_STEPS` and `GX_T_TEXTURE_FILTER_BIAS_STEPS` replay
  deterministic steps on one live object;
  `texture-filter-asset-check` witnesses `5/16 -> 2/1 -> 0/1 -> 5/16` and
  `0.5 -> -0.5` target-bias replay.

- **2026-11-26 — first fixtures and state round-trip.** `rhi-fake-gl-check`
  compiles `rhi_tex.c` and `rhi_fbo.c` against a CPU fake GL surface and
  covers target registration, unit eviction, name reuse, split binds,
  incomplete-FBO rollback and injected name-allocation failure.
  `rhi-gl33-check` links the engine archive into a hidden strict GL 3.3
  context and covers one live object through anisotropic -> trilinear ->
  point, target-aware 2D-array filtering, and a split-FBO save/restore.
  The fixtures found three state gaps, now fixed: blend factors restore
  before the equation (the factor helper resets ADD), the scissor box is
  saved/restored/diffed, and the polygon-mode snapshot initializes its back
  slot because some drivers write only the front value for
  `GL_POLYGON_MODE` (the core profile still restores one mode for both
  faces). A fallback compile that borrows raylib's default shader is no
  longer raw-registered or hot-reload watched, so a later edit cannot swap
  and delete the borrowed program.

- **2026-11-29 — transactional CSM/Hi-Z allocation.** New RHI helpers
  (`gX_RHI_Tex_CreateArrayDepth`, `gX_RHI_Tex_CreateMipped2D`,
  `gX_RHI_FBO_CreateLayerDepth`) allocate atomically and restore split
  bindings. CSM publishes its array/FBO only after storage and a complete
  layer-0 attachment; Hi-Z publishes only a complete texture/scratch/FBO
  pair. Storage, name, FBO-generation and incomplete-attachment failures
  delete every partial handle and leave the runtime structs zeroed for a
  later retry. `rhi-fake-gl-check` adds success, texture-name, storage,
  FBO-name and incomplete-layer arms (`transactional-array-depth`);
  `rhi-gl33-check`, `fog-shadow-admission-check` and `ssr-hiz-route-check`
  pass. The RHI texture/FBO translation units join the Release `-Os` tier;
  lean payload is 4,187,663 B with 6,641 B headroom.

- **2026-11-29 — MSAA creation/resolve transaction and split-binding preflight.**
  `gX_RendererGFX_MSAA_Create` allocates both multisample attachments first,
  checks the FBO name and completeness, destroys the FBO before its
  attachments, and restores the caller's split draw/read bindings on every
  exit. `gX_RendererGFX_MSAA_Resolve` saves split bindings, drains errors,
  probes the color blit, requires matching scene/MSAA depth formats before the
  depth blit, falls back to a known far depth clear on color/format/blit
  failure, and restores the previous bindings. `GX_T_MSAA_COLOR_FAIL` adds the
  color-failure arm. `msaa-depth-resolve-check` passes the resolved, forced
  depth-failure and forced color-failure cases; `gpu-depth-precision-check`
  and `cartridge-check` remain green. Lean payload is 4,188,751 B with
  5,553 B headroom.

- **2026-11-29 — VAO/texture/sampler unit round-trip.** `gX_GL_State` now
  saves/restores the active unit's 2D, 3D, cube, 2D-array and multisample
  bindings, the sampler binding and the VAO name. The unit tracker keeps one
  binding per target so simultaneous 2D/cube/array binds on one unit survive;
  restored binds update the tracker without re-running the feedback audit.
  `rhi-gl33-check` seeds and restores all of them alongside the existing split
  FBO/scissor/blend state; `rhi-fake-gl-check` covers simultaneous target
  bindings and delete eviction. Lean payload is 4,190,735 B with 3,569 B
  headroom; BSS is 2,703,328 B with 1,672 B headroom.

- **2026-11-29 — Hi-Z attached-mip isolation.** The default reduction no longer
  samples `hizTex` while another mip is attached to the draw framebuffer. Each
  source level is copied with a level-to-level framebuffer blit into the
  scratch texture, which now owns the full mip chain, and the reduction samples
  that copy. `GX_SSR_HIZ_LEGACY_FEEDBACK=1` preserves the old same-texture path
  as an A/B control. `ssr-hiz-route-check` proves the isolated and feedback
  chains are bit-exact at every level, keeps the CPU min oracle for the
  corrected scratch chain at even/odd sizes, and reports unchanged default
  route, bounce and self-hit numbers. The corrected scratch math remains
  opt-in (`GX_SSR_HIZ_SCRATCH=1`) because promoting it changes the current
  reflection grades; this slice removes the undefined feedback without
  changing default pixels.

- **2026-11-29 — formatted RT teardown through the RHI.** Formatted targets
  created by `gX_RenderTexture_Load_Format_Levels` now record RHI ownership in
  the existing RT tracker. `gX_RenderTexture_Unload` deletes those FBOs and
  attachments through the new
  `gX_RHI_FBO_DeleteWithAttachments`, which evicts target and unit entries,
  restores whichever side of a split draw/read binding did not point at the
  destroyed FBO, and leaves a borrowed depth alive when the caller passes zero.
  Legacy raylib targets keep the backend unload path.
  `rhi-fake-gl-check` adds split-draw/read, unit-eviction and borrowed-depth
  teardown arms; `rhi-gl33-check` loads a real formatted target, splits it
  against a guard FBO, unloads it, and verifies the surviving binding and
  registry state. `texture-assets-check` remains green. Lean payload is
  4,192,175 B with 2,129 B headroom; BSS is 2,703,456 B with 1,544 B headroom.

- **2026-11-29 — mutable mip storage truth.** Without immutable storage,
  `gX_RHI_Tex_Create2D_ImmutableLevels` now allocates every advertised level
  and keeps `GL_TEXTURE_MAX_LEVEL` consistent with that chain. Previously only
  level 0 existed while `MAX_LEVEL` claimed the rest, so mipmap sampling went
  incomplete on the mutable fallback. Creation also deletes the name and
  returns 0 on a storage or upload GL error instead of publishing a partial
  texture. `rhi-fake-gl-check` asserts all five levels are allocated and that
  an injected image failure leaks no name; `rhi-gl33-check` forces
  `GX_NO_IMMUTABLE_STORAGE=1`, checks level 4 width and `MAX_LEVEL`, and sets
  trilinear only after the full chain exists. Lean payload is 4,192,335 B with
  1,969 B headroom; BSS remains 2,703,456 B with 1,544 B headroom.

- **2026-11-29 — validation and query binding preservation.** The viewport
  probe in `gX_RHI_Validate_PreDraw` now saves and restores the active unit's
  2D texture binding instead of leaving it cleared after querying the attached
  level. The read-only `gX_RHI_Tex_GetParam` and `GetParamf` helpers restore
  the target binding after each query (2D, 3D, cube, array or multisample), so
  sampler/filter audits no longer perturb the unit state they inspect.
  `rhi-gl33-check` binds a guard texture, runs validation against a mismatched
  viewport, and asserts the binding survives; it also queries another
  texture's min filter and LOD bias and asserts the guard remains bound.
  `ssr_boundary_footprint_check.py` runs with `GX_VALIDATE=1` and passes. Lean
  payload is 4,192,527 B with 1,777 B headroom; BSS is unchanged at
  2,703,456 B with 1,544 B headroom.

- **2026-11-29 — shader cache and location negatives.** A binary-cache hit now
  repopulates the same bone and instance standard locations as raylib's
  `LoadShaderFromMemory` (`vertexBoneIndices`, `vertexBoneWeights`,
  `instanceTransform`, `boneMatrices`), so skinned/instanced draws no longer
  see `-1` after a hit. `shader_cache_check.py` corrupts every entry's 32-byte
  header and, separately, its payload; each arm must compile more shaders than
  the warm run, keep the frame within tolerance, and republish valid entries.
  `test_shader_cache_contract.py` pins the processed-source/driver/dialect
  key, header/link rejection, location table and gate arms, and runs in
  check/check-fast. Lean payload is 4,192,591 B with 1,713 B headroom; BSS is
  unchanged at 2,703,456 B with 1,544 B headroom.

- **2026-11-29 — render-target format labels.** `gX_RenderTexture_Load_Format_Levels`
  now maps sized RHI formats through `gX_Texture_FormatHint` instead of
  labeling every non-RGBA8/R8 target as RGBA16F. R8, R16F, R32F, RGB8, RGBA8,
  sRGB8-alpha8, RGB16F, RGBA16F and RGBA32F get exact family labels; RG16F,
  R11G11B10F and RGB10_A2 use the nearest RGBA16F/RGBA8 family because raylib
  has no exact enum. Unknown formats publish 0 rather than inventing a layout;
  the depth attachment keeps raylib's `19` convention. `rhi-gl33-check`
  creates each target and asserts the published label. Lean payload is
  4,193,295 B with 1,009 B headroom; BSS remains 2,703,456 B with 1,544 B
  headroom.

- **2026-11-29 — opt-in strict validation rejection.** `gX_RHI_Validate_PreDraw`
  now returns whether the draw may proceed. Default validation still logs every
  issue and returns 1; `GX_VALIDATE=2` sets `g_rhiValidateStrict`, and the six
  draw wrappers skip submission when the program, FBO, viewport, texture or
  pending-error check fails, logging `strict reject before draw '<label>'`.
  `rhi-gl33-check` covers log-only versus strict behavior on an incomplete FBO;
  a 640x480 showcase run with `GX_VALIDATE=2` completed with zero rejects.
  Lean payload is 4,193,583 B with 721 B headroom; BSS is unchanged at
  2,703,456 B with 1,544 B headroom.

- **2026-11-29 — GL_DEBUG pass attribution.** The debug callback appends the
  current debug-group name to every `GL_DEBUG` line (`| group=<pass>`) through
  an eight-entry shadow stack that also works on the raylib GL 3.3 path where
  `glPushDebugGroup` is unavailable. A planar showcase now attributes shader
  recompile warnings to `GFX_Reflections`/`GFX_Bloom` instead of a bare
  program id. The stack is exposed as `gX_RHI_Debug_CurrentGroup` and covered
  by `rhi-gl33-check`; `GX_GL_BACKTRACE=1` remains the exact-call option.
  A GPT-6.2 Sol follow-up found two P1s, now fixed: debug init moved out of the
  planar capture into per-context startup (`--no-gl-debug` respected, ARB-only
  enums used), and strict validation resolves an invalidated FBO cache instead
  of treating it as FBO 0. The stack balances NULL/overflow scopes, dedup keys
  on source/group, pending errors are drained once, the viewport probe checks
  attachment type, every tracked unit target is checked, texture queries reject
  known target mismatches, mutable mips clamp to the dimension maximum and
  restore the previous binding on failure, and the cache gate proves recovery
  after corruption. Lean payload is 4,192,847 B with 1,457 B headroom; BSS is
  2,704,128 B with 872 B headroom.

- **2026-11-29 — opt-in RHI call trace.** `GX_GL_CALL_TRACE=1` records
  `UseProgram`, scalar/vector/matrix uniform uploads, texture binds and the
  raylib slot boundary in the existing event ring. The first GL error or
  pending-error observation latches once and dumps `RHI_TRACE_FIRST` with the
  active call plus the last eight retained events; the validation drain uses
  the same latch when no callback is installed. `rhi-gl33-check` covers the
  ring, the instrumented `UseProgram` path and the first-failure dump. The
  trace is debug-only and compiled out of `GX_LEAN_RELEASE`, so payload/BSS
  remain 4,192,847 B / 2,704,128 B.

- **2026-11-29 — frame/pass error budgets.** `GX_GL_ERROR_BUDGET=1` counts
  callback errors before dedup, distinguishes high non-error messages,
  pending-error observations and strict rejects, and snapshots the counters
  around each GFX pass. `RHI_BUDGET pass=...` reports a nonzero pass delta;
  `RHI_BUDGET frame=...` reports the app-frame total plus the outside-pass
  bucket. `rhi-gl33-check` covers the budget APIs and both summaries; the
  hooks in `main_loop.c` and `gfx_pipeline.c` are source-contracted. The
  budget is debug-only and compiled out of `GX_LEAN_RELEASE`, so payload/BSS
  remain 4,192,847 B / 2,704,128 B.

- **2026-11-29 — structured GL-message ring.** `GX_GL_MESSAGE_RING=N` allocates
  a bounded opt-in heap ring (up to 128) and records raw callback messages
  before dedup: frame, sequence, source, type, id, severity, group, active call
  and truncated text. `GX_GL_MESSAGE_EXPORT=<path>` writes JSONL at normal
  shutdown, or `gX_RHI_Debug_MessageExport` can be called explicitly; JSON
  control/quote escaping is covered by the GL 3.3 fixture. The ring is
  debug-only and compiled out of `GX_LEAN_RELEASE`, so payload/BSS remain
  4,192,847 B / 2,704,128 B.

- **2026-11-29 — read-only RHI state snapshot.** `gX_RHI_Debug_CaptureState`
  records live and tracked draw/read FBOs (including an invalidated cache),
  program, VAO, viewport, active unit, sampler, 2D/3D/cube/array/MS bindings
  and color/depth attachment kind/level/layer. `DumpState` prints the same
  fields with the current group. The capture uses only read queries and leaves
  a pending GL error queued; `rhi-gl33-check` seeds an asymmetric split FBO,
  stale cache, nondefault VAO/sampler/texture unit and a queued
  `GL_INVALID_ENUM`, then asserts the snapshot and the surviving error. Debug-
  only and compiled out of `GX_LEAN_RELEASE`, so payload/BSS remain
  4,192,847 B / 2,704,128 B.

- **2026-11-29 — buffer range/index validation.** With `GX_VALIDATE` enabled,
  `Buffer_SubData` checks the bound target's actual `GL_BUFFER_SIZE` before
  the upload, indexed draws check the bound EBO against
  `count * index-size` (including raw-mesh and instanced paths), and
  UBO/SSBO binds reject binding indices above the queried limit. Strict mode
  skips the invalid call; log-only mode reports and still submits. GL 3.3
  covers oversized subdata, oversized EBO count and out-of-range UBO index
  with a clean GL error queue. Debug-only and compiled out of
  `GX_LEAN_RELEASE`, so payload/BSS remain 4,192,847 B / 2,704,128 B.

- **2026-11-29 — sampler target/format validation.** `PreDraw` now resolves
  the active program's sampler uniforms (including array elements), reads each
  configured unit, and checks the live binding on that unit: unit range, the
  sampler's expected target (1D/2D/3D/cube/2D array/cube array/2D MS), texture
  validity, float-versus-integer format class via `GL_TEXTURE_RED_TYPE`, and
  depth format for shadow samplers. Reports carry the shader uniform name,
  unit, format/type and draw label, and are deduplicated. The per-program
  descriptor cache is invalidated by RHI texture/sampler binds, unit-table
  resets, sampler-uniform uploads and program deletion, so a stable pass is
  checked once rather than per draw. Cube parameters are queried through
  `GL_TEXTURE_CUBE_MAP_POSITIVE_X`; `GL_TEXTURE_CUBE_MAP` itself is
  `GL_INVALID_ENUM` for `glGetTexLevelParameteriv` on the NVIDIA 3.3 path.
  NVIDIA also rejects an out-of-range sampler upload with `GL_INVALID_VALUE`,
  so the unit-range branch stays defensive and the GL 3.3 fixture covers
  missing target, float/uint format and shadow-on-color; the error queue is
  clean afterwards. The checks are opt-in with `GX_VALIDATE_SAMPLERS=1`
  (requires `GX_VALIDATE`) because gated shader paths legitimately park
  samplers on unbound units; a GFX scene run reports the parked CSM array and
  the unset clustered light grid, matching the engine's own gate comments.
  Debug-only and compiled out of `GX_LEAN_RELEASE`, so payload/BSS remain
  4,192,847 B / 2,704,128 B.

- **2026-11-30 — buffer ownership registry.** With `GX_VALIDATE` or
  `GX_BUFFER_TRACE`, debug builds track RHI-created buffer names, sizes,
  usage, labels and generations, plus indexed UBO/SSBO binds and image-unit
  binds. It checks `glIsBuffer`/`glIsTexture` liveness; `Buffer_Bind`,
  `Buffer_BindBase`,
  `Buffer_Data` and `Buffer_SubData` skip a known dead buffer instead of
  submitting a GL error, and report `RHI_VALIDATE: buffer ... use after delete`
  once per generation. Raw/raylib-created names are registered as foreign so
  name recycling is not misreported. `gX_RHI_Buffer_DebugDump` prints retained
  owners and indexed/image binds; delete-while-bound is a TRACE note so normal
  teardown stays quiet. A freshly generated name that has never been bound is
  allowed through and becomes a foreign owner on first upload; known dead
  names still warn. GL 3.3 covers foreign/raw deletion, a fresh raw first
  bind with a sentinel, RHI use-after-delete, indexed UBO use-after-delete,
  no-binding `Buffer_Data` and a clean error queue. Debug-only and compiled out
  of `GX_LEAN_RELEASE`, so payload/BSS remain 4,192,847 B / 2,704,128 B.

- **2026-11-30 — compute-dispatch ownership.** `GX_VALIDATE_COMPUTE=1` (with
  `GX_VALIDATE`) runs a preflight before every dispatch. Active SSBO blocks
  are resolved with `glGetProgramInterfaceiv`/`glGetProgramResourceiv`; the
  bound buffer must exist, be live and satisfy `GL_BUFFER_DATA_SIZE` through
  the indexed range size, with a named-buffer size fallback for drivers that
  return zero for the range query. Active image uniforms are resolved per
  array element and must have a live texture at their configured image unit.
  Program-resource entry points are null-checked, and defects are reported as
  `RHI_VALIDATE: compute`, deduplicated per program and resource. `GX_VALIDATE=2`
  skips the dispatch; log-only mode reports and continues. The check is opt-in
  because a shader can gate a resource off and leave its unit unbound; a GFX
  oracle reference run reports the gated preview accumulation image but keeps
  dispatching in log-only mode. A hidden GL 4.3 fixture covers valid dispatch
  with SSBO/image readback, unbound/undersized SSBO, unbound image, restored
  dispatch and a clean error queue. Debug-only and compiled out of
  `GX_LEAN_RELEASE`, so payload/BSS remain 4,192,847 B / 2,704,128 B.

- **2026-11-30 — typed NaN injection.** `gX_RHI_Validate_InjectNaN` now uses
  the active uniform's real type: `glUniform1fv`/`2fv`/`3fv`/`4fv` for scalar
  and vector arrays, `glUniformMatrix2fv`/`3fv`/`4fv` for matrix arrays, and
  leaves integer uniforms untouched. It saves and restores the previous
  program instead of assuming the supplied program is current, validates the
  program, and logs the type/size/location per injected uniform. The GL 3.3
  fixture sets scalar/vector/matrix/array uniforms, injects while program 0
  is current, verifies every element is NaN and the int uniform is unchanged,
  and checks a clean error queue. Debug-only and compiled out of
  `GX_LEAN_RELEASE`; lean remains 4,192,847 B / 2,704,128 B because the
  uncalled hook was already garbage-collected.

- **2026-11-30 — capability report and MS guard.** `GX_DUMP_CAPS=1` /
  `gX_RHI_Debug_DumpCaps(label)` reports GL/GLES version, renderer, vendor,
  GLSL, texture/UBO/SSBO/image limits, anisotropy and every caps feature flag.
  The read-only state snapshot now queries the 2D-multisample binding only when
  `hasMSTexture` is set, avoiding an ES 3.0 invalid pname. The GL 3.3 gate
  checks the report's `gles=0` feature line. This is evidence for the
  portability audit, not a working GLES port; `docs/backends.md` still records
  the loader/core-symbol gap.

- **2026-11-30 — RHI context owner thread.** `gX_RHI_Debug_ContextInit`
  records the thread that initialized the GL context. Pre-draw, dispatch,
  buffer, texture, sampler and FBO bind paths call
  `gX_RHI_Debug_AssertThread`; a foreign call is logged once and skipped
  instead of touching GL. `gX_RHI_Debug_ThreadOwned` exposes the ownership
  query without issuing GL. The GL 3.3 fixture starts a probe thread that
  verifies both the false ownership and the rejected assertion, then rejoins
  and confirms the main owner. Debug-only and compiled out of
  `GX_LEAN_RELEASE`; lean remains 4,192,847 B / 2,704,128 B.

- **2026-11-30 — editor RHI panel.** The GFX editor's Expert **Debug** lab
  now exposes an **RHI state** section: caps/backend, owner-thread status,
  the read-only live snapshot, message-ring count, on-demand caps/state/buffer
  dumps and the validation, strict, sampler, compute and call-trace switches.
  It is compiled only for renderer builds outside `GX_LEAN_RELEASE`, and
  `rhi_buf.h` gained the `extern "C"` guards the C++ editor include needs.
  `editor_host_check.py` opens the Expert Debug lab and requires the
  `GFX_RHI_PANEL` trace with `owner=1`, the main `RHI_CONTEXT` report, no
  foreign-thread calls and no pending GL errors. This is debugger surface,
  not a renderer-default change; lean remains 4,192,847 B / 2,704,128 B.

- **2026-11-30 — RenderDoc marker coverage.** On GL 4.3,
  `gX_RHI_Debug_Label` now names every RHI-created object instead of silently
  skipping unnamed ones: a caller name wins, otherwise the object gets
  `gX_<kind>_<id>`. Renderbuffer creation, raw `FBO_Gen` names, occlusion
  queries, timer-query pairs and the bindless default sampler now label as
  well. The fallback generation is non-lean only, preserving the lean build.
  The hidden GL 4.3 compute fixture reads labels back with
  `glGetObjectLabel` for named/anonymous textures, buffers, VAOs, FBOs,
  generated FBOs, renderbuffers and queries, and checks the native debug-group
  stack depth. `RHI_LABELS: PASS` is part of the `rhi-compute` witness.

- **2026-11-30 — headless GLES loader/context.** The opt-in `GX_GLES`
  profile builds raylib ES 3.0 with the generated glad 2.0.8 `gles2=3.2`
  loader, switches `rhi_gl.h` to the ES header/loader, enables the ES shader
  rewrite from `caps->isGLES`, and guards desktop-only calls (multisample
  storage, depth clear, polygon mode, cube-map-seamless, LOD bias, depth
  probe, debug-output branch, compute/SSBO). The ES shader rewrite supplies
  default precision, `GX_GLSL_LEGACY=0`, `GX_GLSL_ES=1`, and ES macros that
  suppress desktop uniform locations; `lens.frag`/`background_new.frag`
  gained ES-conformant local expressions. Windowed ES is explicitly disabled
  in startup: NVIDIA/Xwayland reset KWin with a windowed ES context
  (`EGL_BAD_CONTEXT` in the journal), so the program must not create an ES
  window (P0 external-effect boundary). `make rhi-gles-check` compiles and
  runs a **headless EGL surfaceless** fixture on Mesa llvmpipe inside an
  unprivileged bwrap namespace that removes `/dev/dri` and display sockets,
  pins the Mesa EGL vendor, checks the actual ES 3.2 software renderer, and
  proves RHI texture/FBO/VAO/shader/readback plus the shipped velocity ES
  preprocessor. It has no X11/Wayland/display or hardware-DRM access.

- **2026-11-30 — parallel raylib/RHI GL diagnostics.** `GX_DUMP_CAPS=1`
  now prints the RHI context profile/flags, default framebuffer samples,
  extended limits and format/extension counts, then a read-only `RAYLIB_GL`
  snapshot of raylib's compiled API, cached framebuffer, default resource ids
  and `ExtSupported` flags, followed by a raylib/RHI `compare` line.
  `patches/raylib-gx-gl-diagnostics.patch` adds only the accessor; no raylib
  behavior changes. `hw-report-check` validates the block. The first run
  shows raylib's compiled GL 3.3 profile reporting compute/SSBO off while the
  live RHI probes both, which is exactly the kind of difference this report
  keeps visible. Debug-only and compiled out of `GX_LEAN_RELEASE`.
  <!-- [ai: GX-I185 parallel raylib/RHI GL report] -->

Remaining from the audit: mobile/Web ES platform membrane, a safe windowed
context path proven not to affect the compositor, ES 3.0-only hardware and
real-device validation; the headless desktop loader/context gap is closed.
