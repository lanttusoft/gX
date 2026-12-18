<!-- //ai: finite-state specification for the GFX freshness, reload and display transitions. -->
# GFX state machines

This document fixes the small state machines that decide whether a frame's
color/depth may be consumed, whether a shader candidate may replace the
admitted program, and whether a display image may be published. It is an
in-repo specification plus an exhaustive executable model
(`scripts/gfx_state_machine_check.py`), not a kernel-checked proof. A future
maintainer-owned Lean module can mirror these tables in the pinned
`../proofs` repository; no claim is made that the C engine and this document
are formally equivalent.

## 1. Frame freshness

State:

| Field | Values |
|---|---|
| `color` | `stale`, `fresh` |
| `depth` | `stale`, `resolved`, `cleared` |

Producer transitions from `gX_RendererGFX_MSAA_Resolve`:

| Transition | `color` | `depth` |
|---|---|---|
| no MSAA / no target | `fresh` (single-sample scene) | `resolved` |
| color blit ok, depth blit ok | `fresh` | `resolved` |
| color blit ok, depth blit fails, far clear ok | `fresh` | `cleared` |
| color blit fails, color clear ok, depth blit/clear ok | `stale` | `cleared` |
| depth blit fails, far clear fails | `fresh` | `stale` |
| missing scene target | `stale` | `stale` |

Admission predicates:

- A **color consumer** is admitted only when `color = fresh`.
- A **depth consumer** is admitted only when `color = fresh` and
  `depth ∈ {resolved, cleared}`.

Invariants:

1. `depthConsumerAdmitted ⇒ depth != stale`.
2. `depthConsumerAdmitted ⇒ color = fresh`.
3. A failed far clear never admits a depth consumer.
4. A failed color resolve never admits a color or depth consumer.

Source anchors:

- `src/renderer/gfx/draw.c`: `sceneDepthFresh = depthResolved || depthCleared`,
  with separate `resolved`/`cleared` trace fields.
- `src/renderer/gfx/gfx_pipeline.c`: depth consumers (`ssr`, `ssr_vis`,
  `raymarch_depth`, `depthvis`, `motionblur`, `dof`, `taa`, `ssao`, `contact`,
  `ssgi`, `fog`, `scene_mask`) admit through one predicate:
  `gfx_common_depth_admitted(&gfx->common)` = `sceneColorFresh &&
  sceneDepthFresh`; a failed color resolve suppresses every depth consumer
  while a successful color resolve with verified far depth clear still admits
  them.

## 2. Shader reload transaction

State:

| Field | Values |
|---|---|
| `admitted` | program id or `none` |
| `candidate` | program id or `none` |
| `phase` | `idle`, `building`, `rejected`, `swapped` |
| `borrowed` | `true` when `admitted` is the backend default |

Transitions:

| Event | Precondition | Effect |
|---|---|---|
| `begin` | `phase = idle` | `phase = building`, candidate set |
| `reject-build` | `phase = building` | `candidate = none`, `phase = rejected`, `admitted` unchanged |
| `reject-interface` | `phase = building`, candidate linked but fails the owner validator (explicit or automatic file-watch) | same as `reject-build` |
| `reject-borrowed` | candidate is zero/default | same as `reject-build` |
| `swap` | `phase = building`, candidate owned and valid | old `admitted` retired if owned, `admitted = candidate`, `phase = swapped` |
| `retire` | `admitted` owned | `admitted = none` |
| `retire` | `admitted` borrowed | no-op |

Invariants:

1. `phase = rejected ⇒ admitted` is the same id/key as before `begin`.
2. A borrowed default is never retired, unwatched, raw-registered or cached as
   an owned candidate.
3. `swap` never publishes a zero/default candidate.
4. A rejected define request restores the previous recipe and is latched; it is
   not rebuilt every frame.
5. A manual reload clears the rejection latch and may retry.
6. An automatic file-watch candidate runs the owner validator before it is
   queued or swapped; `Watch_Ex` clears the validator and the owner
   re-registers it after each load.

Source anchors:

- `src/common/shader_compiler.c`: `gX_Shader_Compiler_SetValidator`,
  `validateCallback` before the deferred-swap branch,
  `SHADER_COMPILER: hot-reload interface rejected`.
- `src/wrappers/shader.c`: `gX_Shader_Wrapper_Reload_Validated`,
  `SHADER_RELOAD: candidate rejected`, `SHADER_INTERFACE: rejected`,
  `SHADER_RELOAD: swapped id=`.
- `src/renderer/gfx/shader.c`: `GFX_SHADER: rejected borrowed/zero program`
  before location/UBO setup; `gX_RendererGFX_Shader_Reload`;
  `gX_RendererGFX_Shader_ValidateCandidate` registration and the
  `gX_Shader_Compiler_SetDefines` recipe sync.
- `src/renderer/raymarch.c`: `rejectedDefine` latch,
  `rm_shader_interface_ok` registration and
  `gX_Renderer_RaymarchDepth_Set(0)` on rejected hybrid masking.

## 3. Display publish

State:

| Field | Values |
|---|---|
| `sourceFresh` | `true` when an accepted scene/display source exists |
| `displayFresh` | `true` after the display router accepted a target |
| `presented` | `true` after a successful publish |
| `outcome` | `none`, `beauty`, `cleared`, `failed` |

Transitions:

| Event | Precondition | Effect |
|---|---|---|
| `accept-display` | accepted source | `displayFresh = true`, target recorded |
| `present-ok` | `displayFresh = true`, current beauty copied or same image | `presented = true`, `outcome = beauty` |
| `present-clear` | copy failed, verified clear of the actual output | `presented = true`, `outcome = cleared` |
| `present-fail` | copy failed, clear failed/absent | `displayFresh = false`, `presented = false`, `outcome = failed` |
| `new-frame` | any | `displayFresh = false`, `presented = false` |

Invariants:

1. `presented ⇒ sourceFresh` for the same frame.
2. A failed publish never leaves `displayFresh = true` or presents the previous
   frame.
3. A cleared surface is explicitly published as cleared, never as the last good
   image.
4. TAA history requires `outcome = beauty`; `cleared` and `failed` reject the
   pass and invalidate history instead of accumulating the fallback.
5. `displayFresh` is published only after the display draw verifies the actual
   draw FBO, the color selector and a clean GL error queue (`DISPLAY_DRAW:`).

Source anchors:

- `src/renderer/gfx/gfx_pipeline.c`: `Pass_Run_Resolve`,
  `Pass_Run_Present`, `gX_RendererGFX_DisplayRouter_Present`,
  `presentOutcome` and `GX_GFX_PRESENT_{NONE,BEAUTY,CLEARED,FAILED}`;
  a final Present failure clears `displayFresh = 0` and traces
  `PRESENT_STATE`.
- `src/renderer/gfx/taa.c`: `presentOutcome != GX_GFX_PRESENT_BEAUTY` →
  `TemporalHistory_RejectPass`, `present-clear`/`present-fail` trace.
- `src/renderer/gfx/bloom.c`: `gX_RHI_GetDrawFBOActual`,
  `gX_RHI_DRAW_BUFFER0`, `targetOk`/`selectorOk`/`stillBound`,
  `DISPLAY_DRAW:` and `GX_T_DISPLAY_GL_FAIL`.
- `src/renderer/gfx/bloom.c`: `sceneColorFresh` admission.

## Gate

`make gfx-state-machine-check` runs:

- exhaustive enumeration of the freshness and reload state spaces and all
  listed transitions;
- source contracts that the C predicates carry the required freshness/guard
  tokens and that rejection paths preserve the admitted program.

The external Lean corpus remains pinned at `proofs.lock.json`; adding a Lean
module for these tables is a separate maintainer decision.
