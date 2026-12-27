# gX — Scripting (AngelScript shell)

<!-- //ai: shell contract — gx_shell.so dynamic module, gate in check-scripting. -->
Status: **a dynamic module** (`gx_shell.so`) — `GX_USE_ANGELSCRIPT` (default
`OFF`) now builds the module instead of a second exe. The default exe compiles
no scripting code and stays module-capable through the kernel host
(`src/module/`, `docs/dynamic_modules.md`); the default Release payload and
the lean gate are untouched.

```bash
cmake -B build/scripting -DGX_USE_ANGELSCRIPT=ON -DCMAKE_BUILD_TYPE=Debug
cmake --build build/scripting -j$(nproc)
make check-scripting          # the same build + the module/host behavior probes
./build/scripting/gX_build --module build/scripting/gx_shell.so \
    --script path/to/script.as      # or GX_MODULE=<path> (explicit only)
```

The exe and the module must come from the same build profile (the module
resolves engine symbols from the exe's curated export list,
`modules/module_exports.txt`; `make module-exports` regenerates it and relinks
— `make check-scripting` fails on drift). `--script`, `--console` and
`--script-editor` stay in the default CLI and warn when no module is loaded.

## Role

A shell for gX: script-authored demo/art tours and engine-internal test/audit
drivers. The 2026-10-12 port (from gameX's `src/scripting*`) distilled the
host and a core API subset; the game-content, GUI-test, AI-probe and
demoscript bindings did **not** come along. See `docs/porting.md` for the
feature-first porting contract and the drop-list decision note.

## Architecture

- `src/scripting.h` / `src/scripting.cpp` — host: engine lifecycle, script
  heap, per-frame execution, mtime hot-reload, runaway watchdog, per-script
  virtual-input merge, companion-script events, shell counters. Failed
  `AddScript`/`AddScriptWithLibs` calls clean up their partial slot; ordinary
  (non-provider) reload keeps restart semantics (`execute=true`), while
  provider-owned scripts reload transactionally and stay compile-only;
  slice-5+ `gx_shell` skips the automatic state save in agent modes.
- `src/scripting/provider.cpp` — module-only agent script provider
  (`gX_AgentProvider` callbacks): `AgentCmd_*` discovery/validation,
  compile-only loading/global-init deferral with lazy init and quarantine,
  transactional hot reload, per-call fresh-context invocation with a nested-hook
  watchdog/wall-clock guard and post-cleanup shell-state restore, plus
  deterministic UTF-8-safe command metadata (see the agent script provider
  section below).
- `src/scripting/script.{h,cpp}` — `.as` file loading (single or with library
  files prepended), module compilation with unique internally generated module
  names (`gx_script_<monotonic serial>`; display basename stays in
  `gX_Script.name`), per-script context + line callback; provider compilation
  defers global variable initialization.
- `src/scripting/hooks.{h,cpp}` — named callback registry (`Hook(name, func)`
  from scripts). `Hook_RemoveAll(NULL)` removes all hooks, and script-module
  hooks are removed and their callback references released before module
  discard so old callbacks stop after reload/removal.
- `src/scripting/api_core.{h,cpp}` — math/easing, `Print`, `Yield`/`Sleep`,
  key state, mouse state, time, render scale, screenshot, `SwitchScene` +
  `SCENE_*`, `Vec3`, virtual input (`GUIClick`/`GUIKey`/`GUIClickElement`),
  GUI canvas/element queries (`GUIFindElement`, text/rect/state getters,
  `GUIAssertTextContains`), the Hook bridge, and the shell assert/quit
  harness.
- `src/scripting/api_state.{h,cpp}` — `ScriptSet*/ScriptGet*` KV store that
  survives hot-reload, plus file persistence (JSON; default
  `save/script_state.json`, `GX_SCRIPT_STATE` overrides, `=0` disables;
  loaded at shell load, saved at unload, explicit via
  `ScriptSaveState`/`ScriptLoadState`).
- `src/tools/script/script_panel.cpp` — the ImGui debugger panel (script
  list, pause state, breakpoint toggles, Continue/Step/Over/Out); opened by
  `--script-editor` or `GX_TOOLS_OPEN=script`.
- `src/console/` — the developer console: `console.c` (ring log, history,
  built-ins, dispatch), `console_exec.cpp` (one-liner AngelScript bridge) and
  `console_panel.cpp` (ImGui panel). `--console` opens it at load, F10
  toggles, `GX_CONSOLE_EXEC` runs a newline-separated batch headlessly.
- `external/angelscript/` — vendored SDK 2.38.0 source subset (zlib/libpng),
  compiled in-tree. See `license/NOTICE.md`.

Wiring: `src/module/gx_shell.c` (the module entry registers the frame/scene/
lifecycle hooks and the kernel interop: markup onclick + companion scripts,
the ImGui debugger panel, the console overlay; it also exports the optional
`gX_Module_AgentProvider` symbol when not `GX_LEAN_RELEASE` and resets the
provider script table on shutdown before unloading scripting), `main_load` (module load
before the tools/markup builds), `main_loop` (scene → **modules** →
renderer/gui; draw hooks after the GUI), `main_unload` (module shutdown before
engine teardown), `main_update` (`scene_exit`/`scene_enter` around the module
responses), `src/gui/markup.c` (host interop seam).

## Behavior contract

- `void main()` is the entry point. It runs when the script is added; once it
  returns, the script stops, unless it suspends via `Yield()`/`Sleep(ms)` —
  then it resumes on a later frame (and `Sleep` waits on `maindata.timeElapsed`).
- Runaway watchdog: a line callback counts executed lines per frame; a script
  over the budget is suspended + killed (the frame loop never hangs).
- Hot-reload: `.as` files are mtime-watched (rate-limited, CSS-style).
  Ordinary (non-provider) scripts keep prior restart semantics: reload sets
  `execute=true` and restarts a suspended or completed `main()` from the top,
  including a completed one-shot that had stopped with `execute=false`.
  Provider-owned scripts reload transactionally and stay compile-only
  (`execute=false`) (see the provider section below).
- Hooks: `Hook("name", Func)` registers a `void()` callback; `TriggerHook`
  fires callbacks on fresh contexts. Built-in hooks: `scene_enter` (after the
  new scene's flags are set) and `scene_exit` (before the old scene's flags
  are cleared). `Hook_RemoveAll(NULL)` removes all hooks; unloading/discarding
  a script module removes its hooks before `Discard` (ordinary unload, provider
  reload/shutdown), so old callbacks never run after reload/removal.
- Module ownership: AngelScript modules compiled from scripts use unique
  internally generated module names (`gx_script_<monotonic serial>`) instead of
  the basename while `gX_Script.name` remains the display basename. Console
  one-liners (`console_N`), ordinary/markup/`/exec` scripts and provider reload
  candidates therefore cannot discard or hide each other by matching basename.
  Provider scripts are marked provider-owned and provider lookups ignore
  ordinary non-provider slots; the provider still enforces its own
  basename-collision rule among provider scripts.
- State: `ScriptSetInt/Float/String` + getters survive hot-reload; the module
  rebuild resets script globals, the C-side store does not. It also persists
  across processes: loaded at shell load and saved at unload to
  `save/script_state.json` (JSON array of typed entries; `GX_SCRIPT_STATE`
  overrides the path, `=0` disables). Agent modes (`--agent-query`,
  `--agent-file`, `--agent-stdio`, `--agent-socket`) skip that automatic save
  on unload for `gx_shell` built with slice 5 or later; an explicit script
  `ScriptSaveState()` remains explicit. An older pre-slice-5 shell module can
  still auto-save script state inside its own unload (the host cannot prevent
  module-internal work). Agent modes never auto-save Settings either.
- Debugger: breakpoints (16 per script) pause the line callback; Continue
  passes the paused line once, Step/StepOver/StepOut move the context.
  `DebugIsPaused`/`DebugGetLine` read state; `ScriptCount`/`ScriptGetPath`/
  `ScriptGetName` enumerate. The ImGui panel (`--script-editor`,
  `GX_TOOLS_OPEN=script`) wraps the same API.
- Shell harness: `AssertTrue`, `AssertEqual`, `AssertFloat`, `Fail`,
  `FailCount`, `Quit(code)`. Any failed assert (or explicit `Quit`) drives the
  process exit code — `gX_build --script gate.as` returns non-zero on failure.
- Markup bridge: a markup's `script` file lazy-loads at build time; an
  element's `onclick` runs the named handler via
  `gX_Scripting_RunFunctionByName` (fresh context; safe while `main()` sleeps).
- Load paths: `--script <path>` (one-shot), the boot scan of
  `resources/script/*.as` (`GX_SCRIPT_SCAN=0` opts out, `GX_SCRIPT_DIR`
  overrides the directory and is also the agent `script.load` admission root;
  default `resources/script`), the mod scan of
  `<mods>/<name>/script/*.as` (`GX_SCRIPT_MOD_DIR` overrides the root, default
  `custom`), and markup companion scripts. Scans load in sorted order for
  deterministic boots.
- Headless markup: `GX_GUI_MARKUP=<path>` registers a markup template and
  builds it on the audit canvas (2) *without* the editor, so scripts can
  query and click it (`--tools` remains the editor path; its edit lock keeps
  element actions inert by design).
- Per-script virtual input: each script owns a `gX_Input_Virtual` slot,
  folded into `input.virtInput` at the end of the update. `GUIClick`/`GUIKey`
  write to the executing script's slot; `GUIClickElement` converts an
  element's buffer-space rect center to screen pixels via
  `gX_GUI_Canvas_ToScreenPoint` (offset/scale/angle aware).

<!-- [ai: idea=GX-I338] optional AngelScript agent provider via gx_shell. -->
## Agent script provider (slice 5)

`gx_shell` optionally supplies the agent protocol's script provider
(`docs/agent_protocol.md`): `src/scripting/provider.cpp` is built into the
module only (`GX_USE_ANGELSCRIPT=ON`; default and `GX_LEAN_RELEASE` builds
compile no scripting/provider code), and `src/module/gx_shell.c` exports the
optional symbol

```c
const gX_AgentProvider *gX_Module_AgentProvider(gX_I0);
```

Usage on a live author channel (module build; the provider is unavailable in
the default build and in early offline queries):

```bash
cmake -B build/scripting -DGX_USE_ANGELSCRIPT=ON -DCMAKE_BUILD_TYPE=Debug
cmake --build build/scripting -j$(nproc)
GX_SCRIPT_DIR=/path/to/scripts GX_SCRIPT_SCAN=0 \
  ./build/scripting/gX_build --module build/scripting/gx_shell.so \
  --gfx --agent-stdio --agent-capability author
# send {"schema":1,"command":"script.load","args":{"path":"provider.as"}}
# then {"schema":1,"command":"script.echo","args":{"value":7}}
```

(guarded by `#if !defined(GX_LEAN_RELEASE)` for Release compile compatibility).
The host resolves it after the module ABI handshake and exposes it through
`gX_Module_GetAgentProvider()` (NULL without a provider) without changing
`gX_Module_Host`, `GX_MODULE_ABI_VERSION` or the module export list. The
accessor returns the first structurally valid active provider slot in module
load order, skipping absent/old-ABI/wrong-size/wrong-name/incomplete
declarations so an invalid declaration cannot mask a later valid provider.
Snapshot handling is transactional: when the current valid provider pointer
differs from the snapshot's provider the old snapshot is cleared before
refresh, a failed `describe` for a new provider leaves no old dynamic names
advertised/invocable, a failed `describe` for the same provider keeps the
previous valid snapshot, and an absent/unloaded provider clears it. The module
entry loads scripting before the host calls the provider; provider callbacks
check that `g_scripting.loaded` and `g_scripting.engine` are live; script-module
hooks are removed before module discard; shutdown resets the provider script
table before scripting unload/clear. An absent, old, invalid or failed provider
never fails boot or stops the engine; only script commands fail, and
`docs/dynamic_modules.md` covers the optional symbol. Agent-mode no-auto-save
for script state applies to slice-5+ `gx_shell`; an older pre-slice-5 shell
module can still auto-save inside its own unload.

### Script convention

A loaded provider script (`.as`) exposes public functions with the exact
signature:

```angelscript
string AgentCmd_<suffix>(const string &in argsJson)
```

Each valid function maps to wire command `script.<suffix>`. The suffix must be
lowercase `[a-z0-9_]{1,40}`, the full command name at most 63 characters, and
`suffix` may not be `load` (`script.load` is the static loader). A provider
script must define at least one `AgentCmd_` function; any invalid signature,
invalid/reserved/duplicate name or command-table overflow rejects the script
with `provider_error`. Provider scripts must also have unique basenames by
provider convention (independent of unique internal AngelScript module names)
and may not reuse a path already loaded outside the provider. Provider scripts
are tracked as provider-owned and provider lookups ignore ordinary non-provider
script slots. Total provider commands across loaded scripts are capped at 16
and provider scripts at 8; a duplicate canonical path of a valid existing script
is idempotent (`alreadyLoaded:true`, no duplicate script slot or commands).

```json
{"schema":1,"id":"load","command":"script.load","args":{"path":"provider.as"}}
{"schema":1,"id":"echo","command":"script.echo","args":{"value":7,"name":"x"}}
```

The `args` object (optional; omitted arrives as `"{}"`) is serialized as compact
JSON (<=8192 bytes) in the exe and copied before the provider call; `argsJson`
is a `std::string` argument and the script returns a JSON text `std::string`.
Results must be strict UTF-8, NUL-free, recursively valid (every string key/value
length == `strlen`, valid UTF-8, no unpaired surrogates; valid surrogate pairs
and literal escaped backslashes accepted) and parse to a non-null JSON value;
both the raw bytes and the canonical compact plain serialization
(`JSON_C_TO_STRING_PLAIN`, including slash escaping) must fit 32768 bytes. The
host validates and maps failures to `invalid_result`, `result_too_large`,
`provider_error`, `provider_timeout` or `provider_unavailable` as described in
`docs/agent_protocol.md`. Only UTF-8 C strings and provider status codes cross
the module boundary; JSON serialization/parsing stays in the exe's shared JSON
layer.

### Compile-only loading, global initialization and lifecycle

`script.load` admits a relative-local `.as` path from `GX_SCRIPT_DIR` or
`resources/script` (max 256 KiB, canonical/symlink-contained by the shared
admission layer) and calls the provider's `loadScript`. Path admission follows
the shared containment rules: on POSIX a root without Windows-style/drive syntax
treats `\` literally (not a separator/boundary; trailing `\` is literal), while
Windows-style/Windows roots accept both separators with case-insensitive root
comparison on `_WIN32` and junction/symlink-aware canonicalization; provider
canonical-path duplicate checks are case-insensitive on Windows; Windows path
APIs use the active narrow code page, so non-ASCII script paths require a
matching ANSI/UTF-8 code page (Windows runtime is not locally verified).
`loadScript` validates the path/size, prunes stale provider records and rejects paths already
loaded outside the provider (duplicate canonical path returns
`alreadyLoaded:true` for a valid existing script).

The provider:

- fixes `gX_Scripting_AddScript`/`AddScriptWithLibs` to clean up a partially
  created slot (unload/clear/mark heap slot unused) on failure, so a compile
  error does not leak the slot and the same path can succeed after the file is
  fixed;
- compiles compile-only scripts with AngelScript's
  `asEP_INIT_GLOBAL_VARS_AFTER_BUILD` property set to `0` (previous value saved
  and restored around `Build`), leaving module globals uninitialized. No script
  code — including global initializers or `main()` — runs during `script.load`
  or provider validation, even for a rejected script; `main()` is never
  auto-invoked or scheduled;
- validates all `AgentCmd_` functions (exact signature, suffix/name rules,
  duplicate/reserved names across loaded provider scripts, at least one command,
  totals <=16 commands / <=8 scripts, unique basenames), removes the script on
  any failure and returns FAILED with a bounded sanitized detail. A rejected
  script still runs no script code (including its global initializers). On
  success the host refreshes the dynamic command snapshot.

On the first provider command invocation for a script, its module globals are
initialized lazily on the guarded fresh context (`ResetGlobalVars(ctx)` after
attaching the provider line callback and before preparing the target function)
under the same watchdog/deadline and shell-state snapshot/restore as the call.
An initializer that suspends via `Yield`/`Sleep` returns `provider_timeout`; a
failed/timed-out initialization quarantines further invocations of that script
(`provider_error`) until a valid reload replaces it, and removes hooks
registered by the failed initializer. Reload clears the globals-ready/failed
state. Provider validation rejects `shared` functions/types (shared definitions
could otherwise keep stale bodies across reload) and compares full basenames
case-insensitively on Windows.

Provider scripts are marked provider-owned and stay separate from ordinary
scripts (provider lookups ignore non-provider slots). AngelScript module names
are uniquely generated (`gx_script_<monotonic serial>`) rather than the
basename, while `gX_Script.name` remains the display basename; console
`console_N`, ordinary scripts, markup/`/exec` loads and reload candidates
therefore cannot discard/hide each other or a provider module by matching
basename. Unloading/discarding a script module removes hooks owned by it before
and after `Discard` (covering provider reload/shutdown and ordinary unload),
including bound-method delegates and callbacks registered by global destructors
during teardown, so old callbacks never run after reload/removal;
`Hook_RemoveAll(NULL)` removes all hooks. Provider-owned unload runs under a
cleanup watchdog guard (engine internal/destructor contexts use registered
engine context callbacks so they receive the same line callback) and disables
engine auto-GC for the discard, bounding destructor loops and preventing a
rejected load from collecting deferred cyclic garbage from an earlier command.

Provider hot reload is transactional and compile-only. Ordinary (non-provider)
`gX_Script_Reload` keeps prior restart semantics (`execute=true`, completed
one-shots restart); provider-owned scripts call provider reload instead:

- re-run root admission against the current `GX_SCRIPT_DIR`/`resources/script`
  root (`.as`, regular file, <=256 KiB, current resolved path equals the stored
  canonical path, no symlink/traversal/sibling escape) and read replacement
  bytes from the opened regular file (POSIX `O_NOFOLLOW|O_CLOEXEC`, fstat and
  complete bounded read) so admission/open TOCTOU is minimized;
- compile the candidate into a new module with global initialization deferred
  and validate `AgentCmd_*` signatures/names/uniqueness/totals across all
  provider scripts before swapping;
- on any admission/compile/validation failure discard the candidate and keep
  the previous valid module, commands and invocability (no catalog/invoke
  divergence or stranded slot); the watcher retries when the file changes
  again;
- on success swap slot contents, clear global-init state, unload the old module
  (removing its hooks), and keep `execute=false`. Duplicate `script.load` of a
  valid existing script continues to return `alreadyLoaded:true`.

Provider invoke revalidates the target script's `AgentCmd_*` definitions (or
relies on the enforced invariant) and refuses to dispatch invalid/duplicate
commands. Provider unload/shutdown clears the provider script table. Agent
modes skip the automatic `gX_Scripting_State_Save()` on unload for `gx_shell`
built with slice 5 or later (`--agent-query`, `--agent-file`, `--agent-stdio`,
`--agent-socket`); an explicit `ScriptSaveState()` call remains explicit and
still writes, and agent modes never auto-save Settings. An older pre-slice-5
shell module can still auto-save script state inside its own unload; the host
cannot prevent module-internal work.

### Invocation, watchdog, redaction and isolation

Each `script.<suffix>` call finds the function across the loaded provider
scripts, creates a fresh `asIScriptContext`, passes the copied `argsJson` with
`SetArgObject` and copies the `std::string` return with `GetReturnObject`. Main
contexts are never reused or suspended by a call, and function pointers are not
cached across reloads. A missing/unknown function returns provider FAILED
(`provider_error`). The target module's `AgentCmd_*` definitions are validated
again before dispatch; invalid/duplicate definitions are rejected without
executing.

A dedicated per-call watchdog line callback plus wall-clock guard bounds
invocation. The default budget is 100,000 executed lines and 200 ms; the line
budget is a separate safety cap and wall-clock time is sampled on every line
callback and after `Execute`/global initialization. Development/test builds
honor `GX_T_AGENT_PROVIDER_TIMEOUT_MS` (default 200) and
`GX_T_AGENT_PROVIDER_MAX_LINES` (default 100000) environment overrides, parsed
and clamped only outside `GX_LEAN_RELEASE`, so tests can exercise wall-clock and
line-budget timeouts independently. On limit/timeout the active/suspended
context is aborted and the call returns `GX_AGENT_PROVIDER_TIMEOUT`
(`provider_timeout`); it does not touch the shared frame watchdog state or mark
the script `watchdogKilled`. `Yield()` and `Sleep()` inside a handler suspend
the context and return `provider_timeout` (no async continuation). Exceptions
return FAILED with a bounded sanitized detail (`provider_error`). An infinite
loop returns promptly while the engine and other clients stay responsive.

The watchdog guard also covers nested hook execution: while a provider
invocation is active, `gX_Scripting_Hook_Trigger` attaches the provider line
callback to its fresh hook contexts. If a hook hits the limit, calls
`Suspend`/`Sleep`/`Yield` or times out, the guard is marked timed out, the hook
context is aborted, further hooks are not triggered and the outer provider
invocation returns `provider_timeout`. A hook exception marks the guard failed,
stops subsequent hook triggers and returns `provider_error` with a bounded
detail. Timeout/failure aborts already-active outer contexts; the line callback
aborts (not just suspends) because AngelScript auto-resumes suspended destructor
contexts. Engine context callbacks ensure internal/destructor contexts created
during cleanup also receive the callback and are bounded. Timeout or hook
failure raised during final context release overrides a previously selected
success status; global destructor loops on provider reload or shutdown run
under the bounded cleanup guard.

The provider snapshots `g_scripting.shellFailures`,
`g_scripting.shellExitCode` and `maindata.loop` before any provider script
execution/global initialization. On every return path it releases/aborts the
provider context (running local destructors) before restoring those values and
keeps the watchdog guard active through context release, so script/destructor/
nested-hook `Quit`/`Fail`/assert/`Yield`/exceptions cannot stop the process,
force the wrapper exit code, poison the shell harness or leave the script
`watchdogKilled`. Scripts still inherit the shell API surface and are
**operator-trusted code, not sandboxed**: side effects such as `SwitchScene`,
screenshots, preset saves and state-KV edits remain possible. Load only
operator-owned scripts.

Provider error details are bounded valid UTF-8 and scrubbed out-of-place for
POSIX absolute paths, Windows drive paths, UNC `\\server\share` /
`//server/share` and quoted paths containing spaces; invalid result bytes and
raw host absolute paths are never emitted to clients. Provider loads/reloads
and hot-reload watcher log lines emit the script basename or a generic message
rather than canonical absolute paths to agent log subscriptions; ordinary
script parse-path logs keep existing behavior.

### Describe and metadata

`describe` scans loaded provider script modules for valid `AgentCmd_` functions,
sorts names deterministically, caps at 16 and labels descriptions for example
`Script command from <sanitized basename>` in valid UTF-8, truncated at 160
bytes on codepoint boundaries with invalid bytes replaced, so long multibyte
basenames never make host snapshot refresh fail and suppress later commands.
Basename collision detection compares the full basename (case-insensitively on
Windows) rather than the truncated display name, so distinct long basenames
remain loadable while genuine same-basename collisions are still rejected;
`shared` functions/types are rejected because AngelScript would otherwise reuse
stale shared definitions across reload.
Invalid signatures, duplicates or over-cap state make `describe` fail: for the
same provider the host keeps the previous valid dynamic snapshot; for a new/
different provider the host clears the old snapshot before refresh, so stale
names are never advertised or dispatchable; a load success refreshes it, and an
absent/unloaded provider clears it. Host-side `commands`/`capabilities`/`ready`
metadata, forced author + channel-only policy, observe/query/file restrictions
and the stable provider error codes are specified in `docs/agent_protocol.md`.

## Tour APIs

gX-native remakes of gameX's reel-scripting surface (`src/scripting/tour/`,
all in the shell build). Landed: camera, gfx, audio, background, synth,
textwriter, overlay, raymarch, pp — the reel surface is complete.

- Camera (`tour_camera.cpp`): `Camera_GetPos/SetPos`, `GetTarget/SetTarget`
  (Vec3), `GetFov/SetFov`, `Camera_Keyframe_Clear/Add/AddBezier/Start/Stop/
  IsRunning`, `Camera_Rail_Count/AddGrab/Save/Load` (JSON persistence; saves
  refuse shipped preset paths under the harness guard) and `Time_GetDeltaTime`.
  The rail lives in the shell (gameX had it in `camera.c`; gX's module was
  left without one) and ticks from a scripting update hook, wall-clock timed,
  driving `camera.camera3D` (the renderer's scene camera). Keyframe `t` =
  duration of the segment arriving at that keyframe; `AddBezier` sets the
  outgoing position handles for the segment leaving the added keyframe;
  target/fov interpolate linearly. The rail editor (`src/tools/tour/
  rail_editor.cpp`) is a module-drawn panel over the same data — grabs from
  the live camera, per-keyframe t/pos/target/fov/bezier editing, reorder/
  remove, play, and JSON presets — opened by `--rail-editor`,
  `GX_TOOLS_OPEN=rail` or its EXTRAS card; its gate lives in
  `make check-scripting`. The shipped example `resources/script/tour/
  tour_demo.as` flies the rail sample (`resources/tools/camera/
  orbit_sample.json`) over the GFX scene with tagged captions and exits when
  the rail finishes — run it explicitly with `--script` (the flat boot scan
  skips subdirectories); the gate runs it headless alongside the rail
  round-trip probe.
- Gfx (`tour_gfx.cpp`): `Gfx_Flag_Get/Set` over a readable flag table
  (`"bloom"`, `"ssr"`, `"shadows"`, `"procedural_sky"`, ... — 50+ names over
  `renderer.gfx.state`), typed setters (`Gfx_SetFog*`, `Gfx_SetSky*`,
  `Gfx_SetSun*`, `Gfx_SetBloom*`, `Gfx_SetSSAO*`, `Gfx_SetCascadeCount`),
  and the dynamic scene: `Model_Add/SetPos/SetRotate/SetScale/SetTint/SetPBR/
  Remove/Clear`, `Light_Add/SetPos/SetColor/SetBrightness/Remove/Clear`
  (Vec3-based; `Model_SetTint` sets the albedo tint and `Model_SetPBR` selects
  PBR with metalness, roughness and tint-coloured emissive; `Light_SetColor`
  updates the shader colour and tint twins together).
- Audio (`tour_audio.cpp`): `Music_Load/Play/Stop/SetVolume/GetPosition/
  GetLength/IsPlaying`, `Sound_Beep(freq, ms, vol)`, and the master filter
  (`Audio_SetMasterFilter(enabled, type, cutoff, resonance)` +
  `Audio_GetMasterFilterEnabled/Mode/Cutoff/Resonance`, `AUDIO_FILTER_LP/
  HP/BP`) — the shared TPT core on the final mix, off by default.
  `Sound_PlayFile` is not bound yet (the sound pool lives behind the
  raylib-typed header the shell avoids).
- Background (`tour_background.cpp`): the live background heap
  (`renderer.background.data`; present in the title, battle and `--background`
  scenes) driven through the full param struct. Transform
  (`Background_SetScale/Rotate/Translate/Stretch/Perspective/Affine` +
  `*Vel/*Accel`, origins, `SetMatrixBlend`, `SetMatrixA/B`,
  `SetUseTransformMatrix/UseDirectMatrix`), special (`SetWarp*`,
  `SetWave*`, HDMA channel setters, noise mode/scale/speed/octaves),
  the 8 sinusoids (13 fields each, `SetSinusoid*`), palette
  (`SetPaletteMode/RowCount/Size/Amount/Speed/Frequency/Color1/Color2/
  Color/bg+fg boundaries/bg+fg colors`, blend/color-math), misc
  (`SetBoundaryXY/SetBoundaryZ/SetModulo`), state toggles,
  `Background_React(type, intensity, duration)` (`BG_REACT_*`), texture
  (`SetTexture/IsTextureReady`), presets (`LoadDefault/LoadBuiltIn/LoadPreset/
  SavePreset`, `BG_PRESET_*`) and the preset morph (`Transition(path, ms,
  ease)` + `BG_TRANS_*`, `TransitionStop/IsTransitionActive`). gX specifics
  the bindings respect: setters mark the module's dirty gates
  (`paramsDirty/colorsDirty/sinusoidDirty`) because the per-frame updates are
  skipped when nothing changed; read-backs (`GetScale/GetRotate/
  GetMatrixBlend/GetPaletteMode`) return the script-set `constant`; transition
  duration is milliseconds so it pairs directly with `Sleep`.
- Synth (`tour_synth.cpp`): `Synth_NoteOn/NoteOnPatch/NoteOff/AllNotesOff`
  (the note returns its voice slot for per-voice edits), per-voice
  `Synth_SetADSR/SetPan/SetFilter/SetLFO/SetFM/SetPulseWidth/SetPortamento`
  and the default-setting twins (`Synth_SetDefault*` applied to new notes,
  `Synth_ApplyDefaultsToActive`, `Synth_SetMasterVolume`), delay
  (`Synth_SetDelay/SetDelayEnable`), the arpeggiator (`Synth_Arp_*`) and the
  16-step sequencer (`Synth_Seq_*`) — the engine ticks both per frame now
  (`gX_Synth_Update`), so scripts only play notes — patches
  (`Synth_Patch_SaveToBank` returning 0/1, `Synth_Patch_LoadFromBank`,
  `Synth_NoteOnPatch`, `Synth_PatchCount`, `Synth_VoiceFilterCutoff`),
  full-engine presets (`Synth_Preset_Save/Load` return 0/1 so demos can show
  a status; the `Synth_GetDefault*` getters read the state back for UI sync),
  wavetables (`Synth_WavetableGenerate/Load` — the file loader reads raw
  float32 tables, 1..2048 samples, and returns 0/1; `Synth_SetWavetableIndex`
  plus `Synth_WavetableCount/Size/Sample` for script-side previews), and
  state/scope read-outs (`Synth_IsAttached`, `Synth_ScopeCount/ScopeAt`,
  `Synth_VoiceActive`).
  The mixer attaches lazily on the first sounding voice and detaches after
  ~1 s of silence (kept while delay/arp/sequencer are enabled), so a silent
  engine costs no audio-thread work. Output is **muted by default**
  (`Synth_IsMuted`; `GX_SYNTH_MUTE=0` at launch or `Synth_SetMuted(false)`
  opens it, and the check gate runs muted): voices, arp/sequencer and the
  scope keep running, so the visualizers stay live while nothing is
  audible. `SYNTH_*` constants cover waveforms, filters, LFO targets, FM
  algorithms and arp modes.
- OPX (`tour_opx.cpp`): the 8-operator FM engine — `Opx_NoteOn(freq, vel,
  algorithm)` returns the voice slot (or use the `OPX_ALG_*` constants;
  `Opx_AlgorithmCount/Name` list the table), `Opx_NoteOff/AllNotesOff`,
  per-voice operator edits (`Opx_SetOperator/SetOperatorEnabled/
  SetOperatorADSR/SetOperatorDetune/SetOperatorFeedback`, `Opx_SetPan`) and
  the defaults twins (`Opx_SetDefaultOperator*` plus
  `Opx_SetDefaultAlgorithm`/`Opx_SetMasterVolume`), readbacks for UI sync
  (`Opx_GetDefaultAlgorithm`, `Opx_GetOperatorRatio/Level/Enabled`,
  `Opx_GetMasterVolume`), state (`Opx_VoiceActive`, `Opx_IsAttached`,
  `Opx_IsMuted`/`Opx_SetMuted` — muted by default,
  `GX_OPX_MUTE=0` opens) and the JSON preset round trip
  (`Opx_Preset_Save/Load` return 0/1; resource-tree paths are refused under
  the harness guard).
- PAD (`tour_pad.cpp`): the layered ensemble engine — `Pad_NoteOn(freq,
  vel)` returns the voice slot, `Pad_NoteOff/AllNotesOff`,
  `Pad_VoiceActive`; layers via `Pad_SetLayer(voice, layer, waveform,
  detune, level, pan, driftRate, driftDepth)` and `Pad_SetDefaultLayer`
  (`PAD_WAVE_SAW/TRI`, three layers), the long envelope
  (`Pad_SetADSR`/`Pad_SetDefaultADSR`), the moving filter
  (`Pad_SetFilter`/`Pad_SetDefaultFilter` with `PAD_FILTER_LP/HP/BP`,
  `Pad_SetFilterLFO`/`Pad_SetDefaultFilterLFO`), pan and the engine-level
  `Pad_SetChorus(enabled, rate, depth, mix, stereoPhase)` /
  `Pad_SetWidth`, `Pad_SetMasterVolume`, readbacks
  (`Pad_GetLayerWaveform/Level/Pan`, `Pad_GetChorusEnabled`, `Pad_GetWidth`,
  `Pad_GetMasterVolume`, `Pad_IsAttached`, `Pad_IsMuted`/`Pad_SetMuted` —
  muted by default, `GX_PAD_MUTE=0` opens) and the preset round trip
  (`Pad_Preset_Save/Load`). The demo `resources/script/audio/opx_pad_demo.as`
  plays a PAD chord progression under an OPX bell melody + bass (A S D B V X Z R pick
  the OPX algorithm, C chorus, W width, M sound); the scripting
  gate runs its self-test and an interactive boot smoke. The companion
  `resources/script/audio/opx_bell_demo.as` loads
  `resources/audio/presets/opx_large_bell.json` and strikes four low bell
  roots (A S D V, Space) with a 2.5 s hold and an automatic 6 s cycle; the
  gate runs its self-test, preset round-trip and boot smoke too.
- TextWriter (`tour_textwriter.cpp`): the textwriter module
  (`renderer.textwriter.data`; it draws itself in the
  `SCENE_RENDERER_TEXTWRITER` scene and auto-loads
  `resources/text/textwriter.txt` on first update) via
  `TextWriter_LoadFile/LoadFileTXT/LoadFileYAML/UnloadFile/IsLoaded`, line
  navigation (`GetLine/GetLineCount/GetLineText/NextLine/JumpLine`), the
  reveal cursor (`SetReveal/GetReveal/SetRevealSpeed/GetRevealSpeed/
  IsRevealComplete`), fonts (`SetFont/SetFontWithCharset/ResetFont/HasFont`),
  colour (`SetColor`) and choices: a line carrying
  `<choice><option line='N'>text</option>...</choice>` entries exposes
  `HasChoices/GetChoiceCount/GetChoiceText`, and `SelectChoice(i)` jumps to
  option *i*'s target line and clears the list (options are collected at
  load/next/jump; scripts draw the option list themselves).
  `TextWriter_DrawTagged(text, x, y, size)` queues tagged strings that a
  shell draw hook replays after the GUI layer (topmost) (immediate draws
  during update would be erased by the renderer's canvas clear); colour/
  size/`<font path>` tags apply, while layout offsets, effects and matrices
  belong to the module's own draw path. `TextWriter_SetFont` and `<font>`
  paths use the shared bounded CJK-aware font loader (ASCII, kana, built-in
  kanji, punctuation); `TextWriter_SetFontWithCharset(path, charset)` adds
  UTF-8 glyphs from `charset` for custom fonts without atlas-loading an
  entire CJK face; the configured custom font keeps that charset-aware glyph
  set for `DrawTagged`/`MeasureTagged`, while inline `<font>` overrides use
  the per-word path cache. Fonts stay external/user-supplied unless a license and
  provenance entry permit bundling (for example a local FZKai copy); the
  shipped CC0 fonts remain the deterministic fallback. `MeasureText`/
  `MeasureTagged` return widths and `ClearDraws/GetDrawCount` manage the
  overlay list. YAML loading needs `GX_USE_YAML`, which gX does not enable
  — the shipped demo is TXT. The choice collection completes the subsystem
  gameX left unfinished (the arrays existed there but nothing ever filled
  them).
- Overlay (`tour_overlay.cpp`): a paint list replayed from the draw hook
  (topmost). Ops persist across `Sleep`/`Yield` and draw in call order:
  `Overlay_Text`, `Overlay_Rect`, `Overlay_RectBorder`, `Overlay_Bar`
  (progress), `Overlay_Line`, `Overlay_Circle`, `Overlay_Triangle` — all use
  the colour set by `Overlay_SetColor` (the bar derives its bg/border from
  it). The replay flushes pending raylib-native ops before the batch
  primitives (line/circle/triangle), so mixing fills with shapes keeps the
  declared order. `Overlay_TextWidth` measures with the default font (rich
  text stays with `TextWriter_*`), `Overlay_Width/Height` return screen
  pixels, and `Overlay_Clear/Count` manage the list. This is the gX successor
  of gameX's demo paint list (`PaintClear/DrawRect/DrawText/SetColorRGB`).
- The non-GFX broadcast ident demo: `resources/script/demo/ident_broadcast.as`
  (run explicitly with `--script`; the flat boot scan leaves it inert) drives
  `SCENE_RENDERER_BACKGROUND` with the project SMPTE testcard
  (`resources/texture/misc/testcard.png`) through a dark duotone palette,
  sinusoid warp and reactions, then layers TextWriter captions with Overlay
  frame/audio-monitor/card-progress graphics and cues Synth/OPX/PAD on each
  card. Keys: Space next card, 1-4 select, A auto cycle/hold, M sound mute,
  F cycle fonts (bundled CC0 fonts + optional external font), B cycle backdrop
  preset. Engines start muted. Its self-test (state `ident_selftest=1`,
  optional `ident_preset_path`/`ident_capture=1` with `GX_SCREENSHOT_DIR`)
  covers the texture, palette look, charset font load/measure path,
  missing-font fallback, tagged/overlay queues, audio cues/mute toggle and
  preset round trip. Optional external CJK font: seed
  `ident_font_path`/`ident_font_charset` shell state keys with a user-supplied
  font path (for example a local FZKai copy); no proprietary font is bundled
  and the CC0 fonts stay the deterministic fallback. The gate runs the
  self-test/capture and an interactive boot smoke.
- The stage compositor demo: `resources/script/demo/stage_compositor.as` (run
  explicitly with `--script`) uses the new `SCENE_RENDERER_STAGE` scene, which
  composites the Background layer under a transparent GFX layer and runs the
  embedded PostProcess chain over that composite; shell draw hooks remain
  post-PP topmost. Three acts: 01 `TITLE CARD` (Background SMPTE testcard +
  post-PP TextWriter/Overlay, stage offstage and PostProcess standby),
  02 `STAGE` (primitive PBR models, bloom and three coloured lights over the
  transparent GFX layer), 03 `FULL STACK` (vignette + CRT geometry
  PostProcess under crisp TextWriter/Overlay). Keys: Space next, 1-3 act,
  A auto cycle/hold, P toggle PostProcess, C camera sway, M Synth sound
  (muted by default). Self-test seeds `stage_selftest=1` (optional
  `stage_capture=1` with `GX_SCREENSHOT_DIR`); the gate runs the
  self-test/capture and an interactive boot smoke.
- Raymarch (`tour_raymarch.cpp`): the CPU raymarcher
  (`renderer.raymarch.data`; `--raymarch` scene) — terrain/water/fog/sun
  (gameX's `RmSet*` contract; byte colours 0..255), march parameters
  (bounces/steps/near/far/epsilon/stepMax plus gX's stepsPerBounce/
  distTotal/renderScale), the full flag set (terrain/water/fog/sky/AO/
  objects/lights plus glow/shadow/proxy/volumetric/sample debug), SDF
  objects (`SetObjectPos/Color/Type/Params/Scale/Rotate/Amount`,
  `RemoveObject`; set `SetObjectAmount` before `SetObjectType` — the safe
  setter needs the slot live) and lights, ambient/null colours, the internal
  time/camera switches, and presets (`LoadDefault/LoadRandom/LoadBuiltIn`
  with `RM_PRESET_DEFAULT/ISLAND/WATER/FLATLANDS/DESERT/ALIEN`,
  `LoadPreset/SavePreset`). The SDF graph and the clouds/volFog parameter
  blocks are not bound — presets carry those looks.
- PostProcess (`tour_pp.cpp`): the embedded chain (`renderer.pp`) —
  `PostProcess_SetEnabled/IsEnabled`, `PostProcess_Stop` (disable + clear
  chain), built-in presets (`PP_PRESET_*`, incl. the battle transitions),
  the chain editor (`PushShader/PopShader/ClearShaders/RemoveShader/
  MoveShader/ReloadShader/GetShaderCount`, with `PP_<TYPE>` constants for
  every chain shader), composite flags (`SetFeedback/SetInject/
  SetInjectCanvas`), feedback decay/blend (`PP_BLEND_*` modes), inject slots
  (`SetInjectAmount`, `SetInjectTexture`/`ClearInjectTexture` — resource
  paths, accepted as `resources/texture/...` or the resource-root subpath)
  and the canvas blend/tint. Enabling from the very first script frame races
  the initial scene response (the scene config re-asserts `usePP`); start
  with a `Sleep` or enable from a later frame, as tours do.
- The playable instrument built on this surface: `resources/script/synth/
  synth.as` (run with `--script`; the boot scan is flat, so it stays inert
  otherwise) — a two-octave on-screen keyboard plus envelope/filter/LFO/FM/
  delay/arp/volume controls, played with the mouse (click/drag, glissando)
  or the physical row `Z S X D C V G B H N J M` / `Q 2 W 3 E R 5 T 6 Y 7 U`
  (`,`/`.` shift the octave); SOUND toggles the default mute, and the scope
  visuals stay live behind the panel on the synthvis scene. A wavetable strip
  cycles slot 0 through four generated shapes and three shipped additive
  tables (`resources/audio/wavetable/*.f32`, regenerate with
  `scripts/gen_wavetables.py`), previews the loaded table via
  `Synth_WavetableSample` and switches the oscillator to WAVETABLE; SAVE/
  LOAD PRESET write the full engine preset to `save/synth_demo_preset.json`
  (the gate seeds `ScriptSetString("synth_preset_path", ...)`), and SAVE/ARM
  PATCH capture the current defaults into the in-memory bank (ARM routes new
  notes through `Synth_NoteOnPatch`). The gate runs its self-test (state key
  `synth_selftest`, including the wavetable/patch/preset round trips) and an
  interactive boot smoke.
- Host infrastructure: `gX_Scripting_RegisterUpdateHook` (after scripts each
  frame) and `gX_Scripting_RegisterDrawHook` (draw phase, after the GUI —
  topmost; used by the textwriter tagged draws and the overlay paint list).

## Console front-end

Port of gameX's `common/console.c` + ImGui panel, distilled (demoscript and
stringtable couplings dropped, `/scripts` and `/state` added):

- Built-ins: `/clear /cls /help /? /history /scene /scenes /msg /echo /time
  /stats /ls /reload /exec /run /scripts /state [save|load|clear]`.
- Anything else runs as AngelScript wrapped in `void main() { ... }` — a
  missing trailing `;` is appended for REPL ergonomics. Each one-liner is a
  throwaway module that is discarded after execution (gameX leaked them).
- Script errors and compile failures are reported in the console log and are
  not fatal.
- Surfaces: `--console` at load, F10 toggle at runtime, `GX_CONSOLE_EXEC`
  (newline-separated commands executed once at first update) for headless
  gates. The panel draws independently of the exclusive tool set.
- `/state save|load|clear` is the manual twin of the automatic state
  persistence; `/scripts` shows pause state next to the debugger API.

## Registered API (shell subset)

- math: `Sin Cos Tan Sqrt Abs Min Max Clamp EaseBezier EasePow`
- shell: `Print Yield Sleep`, `GetTotalTime GetFrameCount`,
  `AssertTrue AssertEqual AssertFloat Fail FailCount Quit`
- input: `IsKeyPressed IsKeyDown IsKeyReleased`, `Mouse_GetX/Y/Scroll/
  DeltaX/DeltaY`, `Mouse_IsPressed/IsDown`, `KEY_*` constants
- virtual input: `GUIClick GUIClickElement GUIKey GUIDeactivateVirtualInput`
- GUI/DOM: `GUIGetCanvasCount GUIGetCanvasElementCount GUIFindElement`,
  `GUIIsHovered/Clicked/Focused/Disabled`, `GUIGetElementName/Text/X/Y/W/H`,
  `GUIFocusElement`, `GUIAssertTextContains`
- view/scene: `SetRenderScale TakeScreenshot SwitchScene`, `SCENE_*`
- types: `Vec3` (value type with operators, `Vec3_Create`)
- hooks: `Hook`, `TriggerHook`
- script list + debugger: `ScriptCount`, `ScriptGetPath`, `ScriptGetName`,
  `DebugToggleBreakpoint`, `DebugClearBreakpoints`, `DebugHasBreakpoint`,
  `DebugContinue`, `DebugStep`, `DebugStepOver`, `DebugStepOut`,
  `DebugIsPaused`, `DebugGetLine`
- state: `ScriptSetInt ScriptGetInt ScriptSetFloat ScriptGetFloat
  ScriptSetString ScriptGetString ScriptHas ScriptClearState
  ScriptSaveState ScriptLoadState`

## Build note

The gX `extern "C"` include block in `scripting.h` must not pull raylib
headers through C++ (`raymath` operator overloads give a C-linkage clash);
`api_core.cpp` declares the one wrapper symbol it needs instead of including
`wrappers/wrappers.h` (same trap as `src/tools/gfx/gfx_editor.cpp` documents).

## Gate

`make check-scripting` builds `build/scripting` and runs
`scripts/scripting_check.py`: assert pack, failure exit code, cross-frame
sleep, scene hooks order, hot-reload resume, boot + mod scans, DOM query +
click through a real markup onclick, breakpoints/continue, state persistence
across processes, the debugger panel boot, console batch/one-liner/panel
behavior, the tour APIs (camera rail, gfx flags/settings, models/lights,
audio, the background param surface incl. presets/transition, the synth
surface incl. note/arp/sequencer/patch/preset, the textwriter file/reveal/
font surface incl. tagged draws, the overlay paint list, raymarch params/
objects/presets, postprocess chain/feedback/inject), the ident and stage
demo self-tests/captures + boot smokes, markup companion lazy-load, and the
agent script provider leg (temporary `GX_SCRIPT_DIR`/`GX_SCRIPT_SCAN=0`,
`GX_SCRIPT_STATE` sentinel and clean `SETTINGS_SEED`; module provider available
with zero dynamic commands before load; `script.load` success and idempotent
duplicate; compile-only global
initializer deferral and `main()` not run, including rejected scripts; valid
script global initialization deferred to first invocation under the watchdog/
state guard; `AgentCmd_` JSON round trip, capabilities/commands metadata and
forced policy; observe restrictions; path rejection matrix, compile/
validation failures and failed-add cleanup (compile error then valid rewrite);
8/9-script and
16/17-command capacities; long UTF-8 basename descriptions; spin/Sleep/nested
hook timeouts and line-budget vs wall-clock env-override probes; raw/canonical
32 KiB result boundaries with a real local Unix-socket probe; strict JSON
result validation for surrogates/NUL keys/values/escaped backslashes; exception
recovery and Quit/Fail/destructor isolation with clean exit; transactional hot
reload keeping the previous module/commands on compile/validation/admission
rejection, recovering on valid edits and removing old hooks; settings in-memory/
no-save checks; no automatic script-state save with an explicit
`ScriptSaveState()` still writing). Second-audit regressions additionally cover
failed/suspended global init quarantine and recovery, rejected shared
declarations, bounded destructor loops (return/Yield/exception/yield-loop and
global destructors on reload/shutdown), hook exceptions and delegate/teardown
hook ownership removal, long distinct basenames, deferred cyclic garbage across
rejected loads, same-process Unix-socket peer responsiveness, and wall-clock
early interruption with a completion marker.
Default builds (no module) are covered by `scripts/cli_contract_check.py`
(offline `script.load` forced descriptor, early capabilities excluding
unavailable script commands, provider metadata/limits) and
`scripts/debug_check.py` (default no-provider/absent-provider legs: provider
metadata, unavailable `script.load`, observe denial, unknown dynamic command,
runtime query/file `channel_required`, session survival, and strict JSON
channel cases for unpaired surrogates, valid surrogate pairs and escaped
backslashes); `scripts/module_exports.py --check` still passes because the
optional provider symbol does not change the host export list.

## Not in this slice

The tour API surface is complete (camera/gfx/audio/background/synth/
textwriter/overlay/raymarch/pp — see the Tour APIs section). Demoscript
`.gxdemo` remains a separate, still-dropped subsystem.
