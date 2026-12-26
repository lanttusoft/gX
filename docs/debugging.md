# gX debugging

Five layers, each with a gate:

1. **Recoverable failures** — boundary error codes and traces
   ([`error_handling.md`](error_handling.md)); GL/RHI error recipes in
   [`error_hints.md`](error_hints.md); sentinel colors in
   [`debug_colors.md`](debug_colors.md). `GX_ASSERT(cond)` covers states that
   must never happen: it sets the error slot (`name=assert`, code 10) before
   logging the `error.assert` event with the expression/file/line/function,
   and with `GX_ASSERT_FATAL=1`, aborts so the crash handler captures the full
   trace. Boundary failures keep using `GX_ERROR_SET` with a return.
   `GX_DEBUG_ASSERT_TEST=<frame>` fires a deliberate failing assert for the
   gate.
2. **Crashes** — `src/common/debug.c`: SIGSEGV/SIGABRT/SIGFPE/SIGBUS/SIGILL
   dump the register file (x86_64 RIP/RSP/RBP, RAX-R15, EFLAGS), the recent
   log lines (`LOG TAIL`), a stack with frames and an
   `addr2line -e build/gX_build -f -C <addr>` recipe, then exit with
   `128 + signal`. The tail comes from the crash-context ring
   (`GX_LOG_RING=<N>`, default 32, 0 disables; heap-backed, signal-safe
   `dprintf` dump). `make debug-check` pins the trace and the tail.
3. **Variable traces** — watches sample addresses per frame and trace changes
   as `GX_WATCH: name=value changed`:
   - headless: `GX_DEBUG_WATCH="name=0xADDR:type,..."` (types
     f32/i32/u32/u64/v3/color; addresses via `nm build/gX_build | grep sym`),
     `GX_DEBUG_WATCH_FRAMES=N` samples every N frames. Append `:OP VALUE` to a
     scalar watch (e.g. `frameCount=0xADDR:u64:>30`) and it logs only the
     rising edge — `GX_WATCH: name=value crossed >30` — instead of every
     change; ops are `> >= < <= == !=`;
   - editor: Scene panel -> Watches (add frame count, live values, clear);
   - `GX_DEBUG_WATCH_TEST=1` registers `frameCount` for the gate.
<!-- [ai: idea=GX-I263] hierarchical profiler detail and rolling window -->
<!-- [ai: idea=GX-I269] use the actual profiler macro and focused target names. -->
4. **Frame timing** — the profiler builds a parent tree from
   `section:update`/`section:draw` scopes, main-loop checkpoint phases and
   nested zones (including `pass:*` GFX pass zones and `module:*` content
   zones). Each entry records inclusive and self time, call counts, depth and
   parent. `GX_PROFILE_DUMP=<N>` traces the last snapshot every N frames; the
   legacy `name=… calls=… ms=… pct=…` line is preserved and extended with
   `self_ms`, `self_pct`, rolling `p50_ms`/`p95_ms`/`max_ms` (last 32 active
   frames), `self_p50_ms`/`self_p95_ms`/`self_max_ms`, `depth`, `parent`,
   `index`, `window` and `total_calls`. The Scene panel's Profiler tree is
   collapsible with calls, inclusive/self and rolling p50/p95/max
   columns; `GX_PROFILE_SECTION_BEGIN/END` and
   `gX_Profiler_PhaseBegin/End` are the scoped instrumentation hooks, and
   `gX_Profiler_Shutdown()` frees the heap-backed rings at unload.
   `GX_PROFILE_TRACE=<path>` records section, phase and zone instances into a
   heap ring and writes a structured Chrome trace JSON at shutdown (open it in
   Perfetto or speedscope) with per-event `parent`, `depth`, `slot` and
   `self_ms` args; `GX_PROFILE_TRACE_EVENTS=N` overrides the ring capacity
   (default 65536, oldest events overwritten). `make gfx-profile-check` pins the
   dump hierarchy/rolling fields and the structured trace export.
   `GX_FRAME_WATCHDOG_MS=<ms>` flags frames over the budget: the overrun emits
   a `profiler.overrun` event, dumps the causal log tail first and then the
   zone dump (`profiler.dump`) (rate-limited to one dump per 60 frames), and
   `GX_FRAME_WATCHDOG_ABORT=1` aborts on the first overrun so the crash handler
   captures everything.

5. **Memory** — `GX_MEM_DEBUG=1` dumps the allocator accounting after the
   unload (`GX_MEM: live=… bytes=… peak=… allocs=… frees=… leaks=…`) plus the
   still-live allocations as a leak report. Every leak carries its allocation
   site: `symbol+0xoff` via `dladdr` for exported callers, or a base-relative
   `+0xoff` (the binary is PIE) that resolves with
   `addr2line -e build/gX_build -f -C 0xOFF`. Scope: the
   `gX_Malloc/Calloc/Realloc/Free` path — raylib-internal allocations and the
   modules that still call libc `malloc` directly are not tracked. The first
   run reports ~28 live allocations (~12 KB) at exit; `make debug-check` pins
   that the totals balance (`allocs − frees == live`), the peaks dominate, and
   the leak count stays under 64.

<!-- [ai: idea=GX-I264] structured logging, scopes, sinks, rotation, summary and error report -->
## Logging

`src/common/log.c` carries the levels (TRACE…ERROR) with per-module overrides
(`gX_LogState.moduleLevels`), ANSI details, the backend rerouting and the
on-screen `gX_Msg` feed. Env hooks:

- `GX_LOG_FILE=<path>` mirrors every emitted line to a plain transcript (no
  ANSI escapes, line-buffered so a crash leaves the tail on disk);
  `GX_LOG_CONSOLE=0` silences stdout (audits keep it by default).
- `GX_LOG_FILE_BUFFERED=1` switches the transcript to a 64 KiB full buffer
  for high-volume runs; warnings/errors and normal exit still flush it. Leave
  it off when a hard crash must preserve the last lines.
- `GX_LOG_FILE_MAX_BYTES=<n>` and `GX_LOG_FILE_KEEP=<1..9>` (default 3) enable
  opt-in file rotation (`path.1` … `path.N`); unset keeps the existing
  truncate-on-open behavior.
- `GX_LOG_FILE_LEVEL=<level>` and `GX_LOG_CONSOLE_LEVEL=<level>` add
  independent per-sink thresholds (trace/trace2/trace3/debug/info/notice/
  warning/error; the crash ring still captures before sink filters).
- `GX_LOG_DEDUP=1` collapses consecutive identical messages into one line
  plus a `last message repeated N times` note (dedup keys include module and
  severity; FATAL always terminates). Opt-in on purpose: the audit gates parse
  every line, and the crash ring always keeps the raw truth.
- `GX_LOG_RING=<N>` keeps the crash-context tail (layer 2; default 32, 0
  disables, clamped to 4096 with checked sizing).
- `GX_LOG_MODULE_LEVELS="gfx=debug,gui=info"` overrides per-module levels at
  startup (applied before the first record is filtered; names match the
  detail tags, case-insensitive; levels
  trace/trace2/trace3/debug/info/notice/warning/error). The UI can still
  change them afterwards.
- `GX_LOG_JSON=1` emits the legacy machine-readable four-key lines
  (`{"ts","level","module","msg"}`) instead of the ANSI format; the audit
  gates keep the default. Raw `printf` output (math dumps) stays raw.
- `GX_LOG_JSONL=1` selects the extended JSONL schema (takes precedence over
  `GX_LOG_JSON`): `schema`, `seq`, `ts`, `elapsed_us`, `frame`, `thread`,
  `level`, `module`, `section`, `event`, `fields`, `source`, `line`, `func`,
  `truncated`, `msg`. `gX_Log_ScopeBegin(section, event, fields)` /
  `gX_Log_ScopeEnd()` attach bounded context (`fields` is a bounded
  key=value string), `gX_Log_SetFrame(frame)` sets the frame id (the main loop
  wraps `section:update`/`section:draw` as `update`/`draw` scopes), and
  `gX_Log_MessageAt(module, level, file, line, function, fmt, ...)` attaches an
  optional call site with a basename-only `source`. Legacy `gX_TraceLog`/
  `gX_Log_Message` wrappers stay source-less and byte-compatible.
- Stable structured events use the composite `section.event` IDs:
  `json.document` (one DEBUG load/save summary with action/status/field
  count), `json.field` (TRACE-only per-field detail; raw data addresses are
  omitted), `error.assert` (ERROR, with the error slot set before logging),
  `profiler.overrun` (watchdog warning/error) and `profiler.dump` (INFO dump
  header and rows). Per-field `JSON:` INFO lines are gone; default DEBUG
  logging keeps only the concise document event, while `--logLevel trace`
  shows field events. `JSON_SCHEMA:` warnings and the `GX_PROFILE:`/
  `GX_ASSERT:`/`GX_WATCHDOG:` plain-text prefixes stay compatible. Watchdog
  overruns dump the log ring before the profiler zone dump so the causal tail
  is not overwritten by the larger dump.

### Runtime diagnostic severity and frequency contract

Use log severity by consequence, not by module noise:

| Level | Meaning | Typical use |
| --- | --- | --- |
| TRACE…DEBUG | Routine flow and per-item detail | init/unload steps, per-field JSON; keep off the default `INFO` path |
| INFO | Normal lifecycle success | loaded/saved/applied events, expected first-run missing optional files |
| NOTICE | Significant expected transition, no corrective action | scene switch, recovery from a degraded fallback |
| WARNING | Unexpected degradation with usable continuation/fallback | missing optional asset skipped, HDR target fallback, corrupt settings ignored with defaults, trailing bytes ignored |
| ERROR | Requested operation failed; its contract was not met | failed save/load with no usable result, async parse rejection; use `GX_ERROR_SET` for boundary failures so the slot and one trace agree |
| ALERT | Cannot continue; caller owns orderly shutdown | unrecoverable runtime state before explicit teardown |
| FATAL | Immediate termination unsafe to continue | fatal exit after minimal flush |

- `GX_ERROR_SET` stores the error slot and emits one `ERROR` line: do not add
  a second `ERROR` for the same failure. Development invariants use
  `GX_ASSERT`/`error.assert` where continuing would corrupt state; data
  queries and intentional no-ops stay documented and silent as in
  [`error_handling.md`](error_handling.md).
- Emit structured events with
  `GX_LOG_EVENT(module, level, section, event, fields, fmt, ...)`
  (`src/common/log.h`), or use `gX_Log_ScopeBegin` / `gX_Log_MessageAt` /
  `gX_Log_ScopeEnd` directly. Fields are bounded `key=value` text (96-byte
  scope buffer, nesting depth 8); JSONL adds `seq`, `frame`, `thread` and a
  basename-only `source`/`func` automatically. Keep the plain message text
  compatible with existing gates.
- Control frequency at the transition or resource boundary instead of
  repeating per frame or per draw. The GX-I336 runtime event set:
  - `gfx.target_fallback` — `gfx` WARNING once when HDR scene depth is
    requested but `hdrScene` is unavailable and the frame falls back to
    `sceneColorLDR`, then `gfx` NOTICE once with `reason=recovered` when the
    target is usable again.
  - `gui.draw_skipped` / `gui.texture_resolved` — `gui` WARNING once per
    missing texture path in a bounded 16-key set, and `gui` NOTICE once when
    that path resolves; repeated draws stay quiet until state changes.
  - `settings.load_fallback` — `settings` INFO with `reason=missing` for
    expected first-run absence, or WARNING with `reason=io`/`reason=parse`
    when a present or unreadable settings file falls back to defaults;
    `settings.save_failed` adds structured `result`/`dirty`/`action` context
    on ERROR and keeps dirty state.
  - `scene.switch` — `scene` NOTICE only on an actual master-index transition
    with `from`/`to` fields and the existing
    `gX_Scene: switched to masterIndex …` text; `scene.unsupported` is WARNING
    when no scene responds to the index.
  - `audio.wavetable_load` — `audio` NOTICE on success with
    `slot`/`samples`/`bytes`, WARNING for trailing partial-sample bytes, and
    ERROR with `reason=open|seek|size|small|oom|short-read` plus
    requested/read counts; loads use a temporary buffer so a failed or short
    read never publishes a partially overwritten table.
- `GX_LOG_SUMMARY=1` prints one `GX_LOG_SUMMARY: emitted=… filtered=…
  deduped=… truncated=… ring_overwritten=… sink_errors=… rotations=…` line at
  normal exit (valid JSON event line when JSON/JSONL mode is active);
  `gX_Log_GetStats()` reads the same counters and `gX_Log_PrintSummary()`
  writes the line on demand.
- `GX_LOG_ERROR_REPORT=<path>` enables `gX_Log_ErrorWriteReport()` as a
  single-file, bounded, nonrecursive JSON report on `ERROR` records (actual
  event module/source/message/sequence/frame plus legacy and structured
  `gX_Error_Get()` slot metadata; source/file paths use basenames). Unset is a
  no-op, so normal runs create no error files. The full report writer is a
  development-build feature; `GX_LEAN_RELEASE` builds keep a no-op stub to
  preserve the Lean payload budget.
- The Scene panel stays on its existing sections; Expert **Watches** includes
  a bounded **Log filter** (substring plus all/notice+/warning+/error+) over
  the last 128 on-screen history entries without changing console/file/crash
  behavior. Filtering/counting uses the shared `gX_Msg_Output_Query()` helper
  in `src/common/msg.c`; JSON diagnostics share `gX_JSON_Escape()` /
  `gX_JSON_EscapeFile()` and log thresholds share `gX_Log_LevelParse()`. The
  UI filter itself is a development-build feature (`GX_LEAN_RELEASE` omits
  it).
- `GX_GL_BACKTRACE=1` prints a native call stack to stderr for each
  `GL_INVALID_OPERATION` reported by the GL debug callback (Linux builds).
  It is diagnostic-only and does not change rendering.
- `GX_GL_CALL_TRACE=1` records instrumented RHI calls (`UseProgram`, uniform
  uploads, texture binds, the raylib slot boundary) in the existing event
  ring. The first GL error or pending-error observation dumps
  `RHI_TRACE_FIRST` with the active call and the last eight retained events.
  Combine with `GX_VALIDATE=1`/`=2`. It is debug-only and compiled out of
  `GX_LEAN_RELEASE`, so the lean gate is unchanged.
- `GX_GL_ERROR_BUDGET=1` reports nonzero `RHI_BUDGET pass=...` and
  `RHI_BUDGET frame=...` summaries. Callback errors are counted before dedup,
  pending-error observations and strict rejects are separate, and the frame
  summary includes the outside-pass bucket. Debug-only and compiled out of
  `GX_LEAN_RELEASE`.
- `GX_GL_MESSAGE_RING=N` keeps a bounded opt-in heap ring of raw GL callback
  messages, captured before dedup with source/type/id/severity/frame/group,
  active call and truncated text. `GX_GL_MESSAGE_EXPORT=<path>` writes the
  retained messages as JSONL at normal shutdown; `gX_RHI_Debug_MessageExport`
  can also be called explicitly. Debug-only and compiled out of
  `GX_LEAN_RELEASE`.
- `gX_RHI_Debug_CaptureState(&snapshot)` / `gX_RHI_Debug_DumpState(label)`
  take a read-only snapshot of live and tracked draw/read FBOs, cache validity,
  program, VAO, viewport, active unit, sampler, texture bindings and color/depth
  attachment kind/level/layer. It uses only read queries and never drains a
  pending GL error. Debug-only and compiled out of `GX_LEAN_RELEASE`.
- On GL 4.3, `gX_RHI_Debug_Label` names every RHI-created object: textures,
  buffers, VAOs, FBOs, renderbuffers, queries, samplers and programs. A
  supplied name wins; unnamed objects get `gX_<kind>_<id>` so RenderDoc/NSight
  never show a blank resource. `gX_RHI_Debug_PushGroup`/`PopGroup` bracket the
  GFX passes (`GFX_Shadow`, `GFX_Reflections`, `GFX_SSR`, `GFX_Bloom`, ...).
  The fallback names are non-lean only; the lean path keeps the old named-only
  behavior.
- With `GX_VALIDATE=1`/`=2`, `Buffer_SubData` ranges, EBO size before indexed
  draws and UBO/SSBO binding indices are checked. Strict mode skips the
  invalid call; log-only mode still submits it. Debug-only.
- With `GX_VALIDATE` or `GX_BUFFER_TRACE=1`, debug builds keep a
  buffer-ownership registry: names, sizes, labels, indexed UBO/SSBO binds and
  image binds. The opt-in adds a `glIsBuffer`/`glIsTexture` liveness check,
  skips a known dead buffer instead of submitting a GL error, and reports
  `RHI_VALIDATE: buffer ... use after delete` once per generation.
  `gX_RHI_Buffer_DebugDump(label)` prints the retained owners and indexed/image
  bindings. Deleting a buffer still referenced by a target or indexed bind is
  reported at TRACE so normal teardown stays quiet. A freshly generated name
  that has never been bound is allowed through and becomes a foreign owner on
  its first upload. Debug-only and compiled out of `GX_LEAN_RELEASE`.
- `GX_VALIDATE_COMPUTE=1` (with `GX_VALIDATE` enabled) adds a dispatch
  preflight: every active SSBO block needs a live binding with enough capacity,
  and every active image uniform needs a live texture bind. Defects are
  reported as `RHI_VALIDATE: compute`; `GX_VALIDATE=2` skips the dispatch,
  while log-only mode reports and continues. This is opt-in because a shader
  can gate a resource off and intentionally leave its unit unbound; a GFX
  oracle run reports the gated preview accumulation image but still dispatches
  in log-only mode. Debug-only and compiled out of `GX_LEAN_RELEASE`.
- `gX_RHI_Validate_InjectNaN(program)` injects NaN into every active scalar,
  vector, matrix and array float uniform with the matching `glUniform*` type,
  leaves integer uniforms untouched, and restores the previously bound
  program. It is a deliberately destructive debug hook for NaN-detector tests;
  debug-only and compiled out of `GX_LEAN_RELEASE`.
<!-- //ai: GX-I186 gate telemetry/watchdog. -->
- **Gate telemetry/watchdog.** `scripts/gate_telemetry.py` wraps an explicit
  command and writes one JSONL record per interval with PSI CPU/memory/IO
  pressure, `meminfo`, per-disk throughput deltas, load average and optional
  NVIDIA temperature/utilization/memory. It writes a summary JSON and aborts
  the child by default on high memory/IO pressure, low available memory or
  high GPU temperature; use `--no-abort` for a report-only run:
  ```bash
  python3 scripts/gate_telemetry.py --out /tmp/opencode/gate.jsonl \
      -- make check-gpu
  python3 scripts/gate_telemetry.py --seconds 60 --no-gpu
  ```
  It is not a gate and does not start GPU work by itself.
<!-- //ai: GX-I186 host-freeze isolation matrix. -->
- **Host-freeze isolation matrix.** `scripts/isolation_matrix.py` prints the
  six ordered proof/CPU/display/GPU/combined steps by default. `--run --step
  N` executes one step through the telemetry wrapper; display/GPU steps need
  `--allow-display`, step 6 also needs `--allow-combined`, and output under
  `/mnt/Data1`, `/mnt/Data3` or `/mnt/share` is refused. It never launches
  the whole matrix at once. See `docs/check_pipeline.md`.
- `GX_DUMP_CAPS=1` dumps a one-shot `RHI_CAPS` report at startup after backend/debug setup:
  <!-- [ai: idea=GX-I301, reason="report software renderer class in caps hardware line"] -->
  GL/GLES version, context profile/flags, renderer/vendor/GLSL, default
  framebuffer samples, texture/UBO/SSBO/image/compute limits, extension and
  format counts, anisotropy, the hardware/extension feature flag set (not the
  selected GL level including honest FBO/bindless probes) and the `software`
  renderer-class bit. An active virtual-GPU clamp adds a
  `RHI_CAPS virtual profile=... vram_mb=... simulated=1` line; synthetic
  VRAM denials log `RT_VIRTUAL: denied target` or
  `POINT_SHADOW: virtual budget denied`. It then prints a parallel `RAYLIB_GL` snapshot
  (compiled API, cached framebuffer, default resource ids, raylib's
  `ExtSupported` flags, anisotropy/depth bits) and a `compare` line with
  raylib/RHI pairs. Differences such as raylib's GL 3.3 build reporting no
  compute/SSBO while the RHI sees the runtime extensions stay visible instead
  of being silently normalized. Both reports are emitted together after
  backend/debug setup, independent of `--no-gl-debug`; `gX_RHI_Debug_DumpCaps`
  and `gX_Hardware_ReportParallel` remain callable on demand. Debug-only and
  compiled out of `GX_LEAN_RELEASE`; this is a report, not a GLES port claim.
  <!-- [ai: GX-I185 parallel raylib/RHI GL report] -->
- `gX_RHI_Debug_ContextInit(label)` records the GL owner thread at context
  startup. Pre-draw, dispatch, buffer, texture, sampler and FBO bind paths
  call `gX_RHI_Debug_AssertThread`; a non-owner call is logged once and
  skipped. `gX_RHI_Debug_ThreadOwned()` exposes the same check without a GL
  call. Debug-only and compiled out of `GX_LEAN_RELEASE`.
<!-- [ai: GX-I171 editor RHI panel.] -->
- The GFX editor's Expert **Debug** lab opens with an **RHI state** section:
  caps/backend, owner-thread status, the read-only live state snapshot,
  message-ring count, `Dump caps` / `Dump state` / `Dump buffers` actions and
  the validation, strict, sampler, compute and call-trace switches. The panel
  uses only the read-only snapshot; the dumps append to the normal log.
  `editor_host_check.py` runs the Expert Debug lab and rejects foreign-thread
  calls or pending GL errors. Debug-only.
- `GX_VALIDATE_SAMPLERS=1` (with `GX_VALIDATE` enabled) adds sampler checks:
  out-of-range unit, a missing expected target (2D/cube/array/3D/MS), a
  deleted texture, a float sampler on an integer format or the reverse, and a
  shadow sampler on a non-depth format, with the shader uniform name and draw
  label. Active samplers whose shader path is gated off are legitimately
  parked on an unbound unit, so this is opt-in. Results are cached until an
  RHI texture/sampler bind, unit-table reset, sampler-uniform upload or
  program deletion, so a stable pass is not re-queried per draw; a raw GL bind
  that bypasses both the RHI and the unit-table reset is not a cache trigger.
  Strict mode skips the invalid call; log-only mode still submits it.
  Debug-only and compiled out of `GX_LEAN_RELEASE`.

`--logLevel` accepts named thresholds as well as the numeric enum:
`trace5`/`trace4`/`trace3`/`trace2`/`trace`, `debug`, `info`, `notice`,
`warning` (aliases `warnings`/`warn`), `error`, `alert`, `fatal`, `none`
(`off`). For a quiet diagnostic run use `--logLevel warning` or the
`--log-level warning` alias; it emits only warning, error, alert and fatal
lines. Special display types (`GREEN`, `MAGENTA`, debug/trace notices) are
mapped to their real threshold, so warning mode does not leak them. An invalid
name fails closed before boot.

## Logging guidelines

Use the lowest level that is still truthful:

- `TRACE`/`TRACE2`: routine entry/exit, per-item bind/draw/state detail and
  expected cache churn. The default `DEBUG` threshold hides these; use
  `--logLevel trace` when diagnosing.
- `DEBUG`: developer state, one-time setup detail and hot-reload mechanics.
  Hidden above `debug`.
- `INFO`: concise progress for normal successful startup, not per-frame work.
- `NOTICE`: an important normal milestone or user-visible state change; no
  action is required.
- `WARNING`: degraded or fallback behavior, or an unexpected condition that
  needs attention. A warning must be actionable and must not fire per frame
  or per bind.
- `ERROR`/`ALERT`/`FATAL`: a failed operation, forced shutdown, or immediate
  shutdown. Keep the existing stable prefixes so gates can parse them.

Rules:

- Never pass `gX_LogState.globalLevel` or `gX_TraceLog_logtypeLevel` as a
  message severity; that turns every routine prologue into a false warning
  under `--logLevel warning`. Use a fixed level. The default
  `gX_TRACELOG_PROLOGUE`/`EPILOGUE` macros use `TRACE`.
- Do not log per-frame or per-bind `INFO`/`WARNING` messages; use
  `TRACE`/`DEBUG`, dedupe, or emit a summary.
- A warning should name the consequence or fallback, not just the event.
- `--logLevel warning` must be quiet enough to read. If routine loading or
  cache lines appear, the call site has the wrong level.

The source guard rejects threshold-as-severity call sites and checks that the
routine prologue/epilogue macros stay at `TRACE`:

```bash
make logging-check
# equivalent:
python3 scripts/log_level_audit.py
python3 -m unittest discover -s scripts -p test_log_level_audit.py
```

Trace sub-levels are **real filter levels**: `--logLevel 5` (trace) hides the
TRACE2 per-item detail, `--logLevel 4` shows it (`DRAW:` per model, `SHADOW:`
per point-light pass). They used to be mapped to TRACE before filtering, so
the depth was unreachable; TRACE2/3 had no callers, so making them real was
safe.

Controlled fault for gate coverage: `GX_DEBUG_CRASH_TEST=<frame>` triggers a
null write at that frame (never set it in normal runs).

## Tests and scratch files

The unit suite is **opt-in**: `--test-only` always runs it, `GX_RUN_TESTS=1`
runs it on a normal boot, and `GX_SKIP_TESTS=1` suppresses it. Scene launches
skip it by default, so their logs no longer carry the suite's negative-test
diagnostics (shipped-path refusals, missing presets, allocation-failure
probes).

Tests that round-trip preset or text files resolve the scratch root as
`GX_SCRATCH` -> `TMPDIR` -> `/tmp`; the audit harness sets `GX_SCRATCH`.
A `--test-only` run intentionally logs expected ERROR lines from its negative
cases; the exit code is authoritative.

## Cursor state machine

`input.c` owns one cursor state: **UI** (visible, free) or **CAPTURED**
(hidden, pointer locked for look). Owners push with a priority and pop on
release; the scene default is restored on scene switches.

| Owner | State | Priority |
| --- | --- | ---: |
| scene default | UI or CAPTURED per scene | 0 |
| hosted tool/editor | UI | 10 |
| free camera (GFX/physics) | CAPTURED | 20 |
| editor host toolbar | UI | 30 |
| Insert/manual override | toggled | 40 |

Higher priority wins; ties keep the most recent push. `GX_CURSOR_TRACE=1`
logs `CURSOR: state=... owner=...` transitions and the applied OS cursor
state. Automated/audit runs never lock the pointer (`hidden=0`), while the
traced state still follows the machine. `make cursor-check` pins the title,
GFX editor, host, free-camera and host-over-free-camera cases.
