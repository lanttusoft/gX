# gX error hints — every error carries its recipe

Errors log through three sites, all served by one table
(`gX_RHI_Hint_For` in `src/rhi/rhi_debug.c`): the GL debug callback,
the `RHI_SHADER` compile/link logs, and the `RHI_VALIDATE` warnings
(`GX_VALIDATE=1`; buffer dumps add `GX_BUFFER_TRACE=1`; sampler checks add
`GX_VALIDATE_SAMPLERS=1`; compute preflight adds `GX_VALIDATE_COMPUTE=1`). A
matching error line ends with `| HINT: ...`.
First substring match wins; matching is case-sensitive.

//opencode: error-hint table (idea 2, last piece).

## How to use

1. Copy the `HINT:` text — it names the check, not just the symptom.
2. Reproduce headless: same flags + `--ai-screenshot-final`, read the log
   (no vision needed — hints are text).
3. Isolate with the hook/view in the last column, then fix.

`GX_VALIDATE=1` is log-only. `GX_VALIDATE=2` also rejects the draw when a
pre-draw check fails (program, FBO completeness, viewport, bound texture or
pending GL error) and logs `RHI_VALIDATE: strict reject before draw '<label>'`.
The default remains log-only.

`GL_DEBUG` lines end with `| group=<pass>`. The debug-group shadow stack works
on the raylib GL 3.3 path where `glPushDebugGroup` is unavailable, so a 0x502
still names the pass. Use `GX_GL_BACKTRACE=1` when the group is too broad and
you need the engine call stack. `GX_GL_CALL_TRACE=1` additionally dumps the
active RHI call and the preceding event-ring entries on the first error or
pending-error observation (`RHI_TRACE_FIRST`). `GX_GL_ERROR_BUDGET=1` reports
nonzero per-pass and per-frame `RHI_BUDGET` totals, including the outside-pass
bucket. `GX_GL_MESSAGE_RING=N` plus `GX_GL_MESSAGE_EXPORT=<path>` keeps the raw
callback messages (before dedup) and writes them as JSONL at shutdown.
`gX_RHI_Debug_DumpState(label)` prints the current live/tracked RHI state
without draining a pending GL error. `GX_VALIDATE=1`/`=2` also reports
`RHI_VALIDATE: buffer` range, EBO-size and UBO/SSBO binding-index failures;
`GX_VALIDATE_SAMPLERS=1` adds `RHI_VALIDATE: sampler` target/format
mismatches with the uniform name and draw label. Strict mode skips the
invalid submission.

## Table

| Error text (substring) | Meaning | HINT (recipe) | Isolate with |
|---|---|---|---|
| `feedback loop` | Texture sampled while attached to DRAW FBO | Unbind the unit (planar unit 19?) or blit instead | `GX_VALIDATE=1` draw labels |
| `RHI_VALIDATE: buffer` | Buffer range, index, liveness or ownership failure | Check the bound target/size and the delete/unbind order; use-after-delete is skipped before GL | `GX_VALIDATE=1` / `GX_BUFFER_TRACE=1` dump |
| `RHI_VALIDATE: compute` | Active SSBO/image unbound, dead or too small at dispatch | Bind every active resource before dispatch; check binding index, buffer range/size and image unit; `GX_VALIDATE=2` skips, log-only continues | `GX_VALIDATE_COMPUTE=1` dispatch label |
| `incomplete` + `framebuffer` / `INCOMPLETE` | FBO missing/mismatched attachments | Depth-exclusive rule; layered vs 2D; equal sizes | `GX_VALIDATE=1` (reports color/depth ids) |
| `location` + `-1` | Bad uniform location | Hook-gated CacheLocs or optimized-out uniform; SetValues need `rlEnableShader` first | Shader error log (is the uniform active?) |
| `no program` / `program=0` | Draw with no program | Shader failed to load (NULL vertex path?) or BeginShader skipped | `--debug-view` (what pass is this?) |
| `not a valid GL program` | Deleted program still bound | Check hot-reload swap order | `GX_VALIDATE=1` |
| `out of memory` | GPU OOM | `nvidia-smi`; guest loads share nothing — batch/instance | `GX_FRAMES=30` + VRAM watch |
| `viewport` mismatch | Viewport vs FBO size | BeginTexture missed after an RT resize? | `--debug-view` the RT |
| `degenerate` viewport | 0-size viewport | Window minimized or RT sized 0? | log backtrace (which pass?) |
| `deleted` + `texture` / `invalid tex` | Use-after-delete on a unit | EvictUnits missed it? | `GX_VALIDATE=1` (names the unit) |
| `attrib` | VAO/attrib mismatch | Depth shader must declare all 6 standard attributes (raylib 6.0 layout) | `compile FAILED` grep |
| `nan` / `NaN` | NaN in pipeline | Typed `gX_RHI_Validate_InjectNaN` test left on? degenerate matrix (zero scale)? | `GX_COMPOSITE_TEX_STATS` / typed uniform readback |
| `pending GL error` | Earlier call left an error | Bisect with `GX_VALIDATE=1` labels (last label = nearest) | draw-label bisection |
| `undeclared identifier` (GLSL) | Unknown name in shader | Hot-reload `#include` search path? hook-gated uniform? vs/fs varying mismatch? | `GX_DUMP_SHADER=<substr>` |
| `undefined variable` / C1503 (NVIDIA) | Same as above, NVIDIA wording | Same as above | `GX_DUMP_SHADER=<substr>` |
| `no matching overloaded function` + `texture` | Sampler/kind mismatch | 2D vs 2DArray vs shadow sampler | `GX_DUMP_SHADER=<substr>` |
| `RHI_VALIDATE: sampler` | Unit/target/format mismatch at draw | Bind the matching target (2D/cube/array); isampler/usampler need an integer texture; shadow needs depth | `GX_VALIDATE_SAMPLERS=1` draw label |
| `syntax error` (GLSL) | Parse failure | Dump preprocessed source; errors follow `#line` directives to originals | `GX_DUMP_SHADER=<substr>` |
| `varyings` / `link error` | vs/fs interface mismatch | Names AND types must match; dump it | `GX_DUMP_SHADER=<substr>` |
| `'main'` | Missing entry point | Emptied TEMP region or bad revert? | `git diff` the shader |
| `cannot open` / `preprocessing failed` | Shader file not found | Check `resources/shader` + GX search dirs (falls back to direct load) | log shows the path tried |
| `MODEL: Failed to load` | Model file missing/bad | Check path + format (pre-existing hint, kept) | `GX_ASSETS` for guest roots |

## Rules for adding entries

1. One line, actionable (name the check, not the symptom).
2. First match wins — put specific pairs before single words.
3. Only ERROR/WARNING lines get hints (perf chatter stays clean).
4. No magic colors here — that's `docs/debug_colors.md`.
