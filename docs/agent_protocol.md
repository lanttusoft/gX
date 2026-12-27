<!-- [ai: idea=GX-I338] gX agent communication protocol slices 1-3 and Astra hardening: headless queries/command files, live stdio JSONL channel and typed capability-gated actions. -->
# gX agent protocol (slices 1–3)

A small, harness-neutral JSON data/control boundary for tools and agents to
query gX. Slices 1–3 are **local**: they cover offline and runtime queries, a
command-file runner, a live stdio JSONL channel with structured log event
subscriptions, and typed channel-only mutation actions gated behind an
explicit `author` capability. They do not start a network server, load scripts
or expose shell/filesystem operations.

Status: development/tooling feature. The implementation is compiled out of
`GX_LEAN_RELEASE` (`GX_LEAN_RELEASE` builds keep no agent code or payload) and
does not depend on AngelScript or the optional `gx_shell` module. Follow-up
hardening addressed the GPT-6.3 Astra slices 1–3 audit findings (write-failure
exit status, no automatic settings persistence, validated scene targets,
pending state, strict request validation, boundary limits and console stream
ordering).

## CLI

```bash
# one read-only query (offline queries exit before any window/GPU work)
./build/gX_build --agent-query hello --agent-out /tmp/hello.jsonl

# runtime query: boots the engine normally (same display/backend requirements
# as a headless audit), executes after load and exits without a render loop
DISPLAY=:1 GX_AUDIT_WINDOW=hidden \
  ./build/gX_build --gfx --agent-query state --agent-out /tmp/state.jsonl

# batch command file
./build/gX_build --agent-file commands.json --agent-out responses.jsonl --logLevel none

# live runtime channel: driver writes JSONL requests to stdin and reads ready,
# responses and subscribed events from stdout (engine logs move to stderr)
DISPLAY=:1 GX_AUDIT_WINDOW=hidden \
  ./build/gX_build --gfx --agent-stdio

# opt in to typed channel-only actions (scene.switch, settings.set)
DISPLAY=:1 GX_AUDIT_WINDOW=hidden \
  ./build/gX_build --gfx --agent-stdio --agent-capability author
```

Flags (development builds only):

| Flag | Meaning |
| --- | --- |
| `--agent-query <name>` | Run one query. Offline queries run before boot; runtime queries defer until after `gX_Load`. |
| `--agent-file <path>` | Run a schema-1 JSON command batch. If any command needs runtime state, the whole batch runs after `gX_Load` in input order. |
| `--agent-out <path>` | Write JSONL responses atomically to `path`. Without it, responses go to stdout (normal engine logs may share stdout; use `--agent-out` or `--logLevel none`). |
| `--agent-stdio` | Start the live runtime channel after `gX_Load`. Requests arrive on stdin; ready/responses/events are written to stdout. Engine console logs are routed to stderr. |
| `--agent-capability <tier>` | Permission tier for this process: `observe` (default, read-only) or `author` (adds typed channel-only actions). Requires an agent mode. Query/file modes remain read-only even under `author`; actions require the live stdio channel. |

`--agent-query` and `--agent-file` are mutually exclusive. `--agent-stdio`
cannot be combined with `--agent-query`, `--agent-file` or `--agent-out`. Agent
modes cannot be combined with `--test-only`, shader-dump modes or the
color-code presentation flags. Engine logs still go to their normal file sink;
in `--agent-stdio` mode console logs (including parse-time theme logs) go to
stderr from argument parsing onward so stdout stays pure JSONL.

Agent modes are read-only with respect to Settings persistence: they never
auto-save `resources/settings.json` on unload, and `settings.set` changes stay
in memory for the process lifetime only.

Exit code is `0` when every command succeeded and the response was written,
`1` when a command failed, input was invalid or output could not be written.
A failed query/file command still writes its structured error response. The
stdio channel exits `0` on `shutdown` or stdin EOF and `1` if its stdout write
fails (POSIX `SIGPIPE` is ignored so a closed reader is reported as exit `1`).
On EOF a final line without a trailing newline is still processed.

## Request batch schema (`--agent-file`)

```json
{
  "schema": 1,
  "commands": [
    {"id": "hello", "command": "hello"},
    {"id": "state", "command": "state"},
    {"id": "settings", "command": "settings.values"}
  ]
}
```

- `schema` must be integer `1`.
- `commands` must contain `1..64` objects.
- `id` is an optional short string (default `cmd-<index>`; the single-query
  form uses `query`; stdio requests default to `req-<n>`).
- `command` is a required non-empty string from the command table.
- `args` is optional and must be an object if present; an explicit JSON
  `null` is rejected rather than treated as absent.
- Request strings must not contain raw NUL bytes or `\u0000` escapes; malformed
  entries fail the batch with `invalid_json` or `invalid_schema` before any
  command executes.

Limits: at most 64 commands per batch and 8 MiB of response output for query
and file modes.

## Response envelope

Responses are newline-delimited JSON objects, one line per command:

```json
{"schema":1,"type":"response","id":"hello","command":"hello","ok":true,"result":{"protocol":"gX-agent","schema":1,"engine":{"name":"gX","version":"0.46.0 beta","revision":"…","build_date":"…","profile":"default","license":"GPL-3.0-or-later"}}}
{"schema":1,"type":"response","id":"bad","command":"bogus","ok":false,"error":{"code":"unknown_command","message":"unknown command 'bogus'"}}
```

Every response has `schema`, `type:"response"`, `id` and `command`, plus
either `ok:true` with `result`, or `ok:false` with an `error` object containing
a stable `code` and a human-readable `message`.

Stable error codes: `invalid_file`, `invalid_json`, `invalid_schema`,
`invalid_command`, `invalid_argument`, `unknown_command`, `runtime_unavailable`,
`channel_required`, `capability_denied`, `line_too_long`, `busy`,
`internal_error`.
File-level failures before a batch can be parsed use `id:"batch"` and
`command:"agent.file"`.

## Live stdio runtime channel (`--agent-stdio`)

After `gX_Load` succeeds, gX emits one ready line and then enters the normal
frame loop:

```json
{"schema":1,"type":"ready","result":{"protocol":"gX-agent","schema":1,"engine":{"name":"gX","version":"0.46.0 beta","revision":"…","build_date":"…","profile":"default","license":"GPL-3.0-or-later"}},"subscribed":false,"events":true,"capability":"observe","writable":false}
```

- **Requests** are one JSON object per line on stdin using the same fields as a
  batch item: `schema:1`, optional `id`, required `command`, optional object
  `args`. Blank lines are ignored.
- **Responses** use the same envelope with `type:"response"`. Requests are
  executed on the engine main thread at frame boundaries (after the frame
  update and before draw), so they cannot race scene/GL state.
- **Bounds:** request lines are capped at 8192 payload bytes excluding the
  line terminator (`LF` or `CRLF`); an exact 8192-byte payload is accepted.
  An oversized line emits `line_too_long` and the remainder is discarded
  through its newline. At most 8 requests are processed per frame (shared
  across both buffering passes). Input is polled non-blocking each frame; there
  is no engine-side daemon or worker command thread. Stdin may be a pipe or a
  redirected regular file (Windows handles disk and broken-pipe EOF).
- **Shutdown:** `shutdown` responds with `{"shutdown":true,"frame":…}` and
  requests a clean loop exit after the current frame. Closing stdin (EOF) also
  ends the loop cleanly after any buffered requests (including a final
  unterminated line) are processed.
- **Logs:** engine console output is redirected to stderr for `--agent-stdio`
  runs, starting before parse-time theme logging, so stdout carries only JSONL
  ready/responses/events.
- **Backpressure:** responses and events are written and flushed synchronously
  on the main thread. The engine keeps no unbounded response queue; a consumer
  that stops draining stdout blocks the frame loop, and a closed stdout makes
  the next write fail and exits `1`. Readers should continuously drain stdout
  while writing requests.

### Event subscription

`subscribe` enables structured log events from the existing logging system;
`unsubscribe` disables them. Both only work on the live channel (file/query
modes return `channel_required`).

```json
{"schema":1,"id":"sub","command":"subscribe","args":{"level":"error"}}
{"schema":1,"type":"response","id":"sub","command":"subscribe","ok":true,"result":{"subscribed":true,"level":"ERROR","levelNumber":10}}
```

- `args.level` is optional and accepts any named threshold string or integer
  level from `log_levels`; the default is `notice`. Events below the threshold
  are filtered. The engine's own log threshold still applies before the tap.
  Debug-class special log types are normalized to `DEBUG`/`WARNING` for
  filtering and event output.
- Events are emitted as JSONL after the engine accepts and logs a record:

```json
{"schema":1,"type":"event","event":{"seq":42,"frame":5,"level":"ERROR","module":"","section":"test","event":"error","fields":"kind=failure","source":"","line":0,"func":"","truncated":false,"msg":"GX_ERROR: …"}}
```

The event fields mirror the JSONL logging fields (`seq`, `frame`, `level`,
`module`, `section`, `event`, `fields`, source basename, `line`, `func`,
`truncated`, `msg`). Logs emitted before subscription are not replayed; use
`logs.recent` for the bounded history.

### Capability tiers and channel-only actions

Capabilities are an explicit startup grant; there is no in-channel escalation.

- `observe` (default): all queries, channel control and event subscription.
  Mutating commands return `capability_denied`.
- `author`: observe plus the typed channel-only actions `scene.switch` and
  `settings.set`. Query/file modes remain read-only: using an action there
  returns `channel_required` (or `capability_denied` under `observe`).

`capabilities` reports the effective read/write state: `read_only` is `false`
and `writable` is `true` only when the process has `author` **and** is using
the live channel; `transport` names the active mode (`cli-query`,
`cli-command-file`, `stdio-jsonl` or `none`). `commands[].readOnly` remains the
static command policy (mutating commands are never read-only). The `ready`
line carries the same effective `capability`/`writable` pair.

`settings.set` writes one manifest field with strict JSON type and manifest
range checks, marks Settings dirty, and returns the stored value. It is
in-memory only: agent modes never auto-save Settings on unload, and this slice
exposes no explicit save action. `scene.switch` resolves and validates the
index/name, rejects scenes the dispatcher does not support, and calls the same
`gX_MainData_Switch` path as the CLI. A different switch while one is pending
returns `busy` instead of overwriting it. Requesting the current scene is a
truthful no-op (`requested:false` with `alreadyActive:true` or
`alreadyPending:true`); `state.scene.pending` exposes whether a switch is in
flight. The scene change and its `scene.switch` event occur on a later frame.

## Commands

| Command | Runtime | Result |
| --- | --- | --- |
| `hello` | no | Protocol name/schema and engine identity: name, version, revision, build date, profile, license. |
| `capabilities` | no | Protocol metadata, effective `read_only`/`writable` plus active `capability` and `transport`, all transports (`cli-query`, `cli-command-file`, `stdio-jsonl`), event-stream flag, capability tier list, command-name list and limits (`max_commands`, `max_output_bytes`, `max_line_bytes`, `max_requests_per_frame`). |
| `commands` | no | Array of `{name, description, requiresRuntime, channelOnly, readOnly, requiredCapability}` descriptors. |
| `scenes` | no | Array of `{index, name}` for every registered scene index. |
| `tools` | no | Array of static tool catalog entries: `{index, id, name, description, tier}`. |
| `log_levels` | no | Array of `{name, level}` for every named log threshold. |
| `settings.schema` | no | Persisted settings field manifest: `{key, label, type, level, min, max, recommended, unit}`. |
| `state` | yes | Snapshot of scene index/name/loaded/switchResponse/pending, frame/time, target FPS, master volume, load commit, backend/audio flags, window/screen/render sizes, virtual-screen/filter flags, module-loaded and settings-dirty state. |
| `settings.values` | yes | Current effective settings values keyed by `settings.schema` keys (types match the schema: bool/i32/u32/f32). |
| `logs.recent` | yes | `{count, lines}` from the rolling bounded recent log history (`NOTICE` and above; the newest up to 16 lines, in chronological order). |
| `error.last` | yes | `{present, code, name, message, file, line}` from the structured last-error slot; `present:false` when empty. |
| `subscribe` | yes, channel-only | Enable structured log events with optional `args.level` string or integer (default `notice`); returns `{subscribed:true, level, levelNumber}`. |
| `unsubscribe` | yes, channel-only | Disable structured log events; returns `{subscribed:false}`. |
| `shutdown` | yes, channel-only | Request clean channel/loop exit; returns `{shutdown:true, frame}`. |
| `scene.switch` | yes, channel-only + `author` | Request a supported scene switch by `args.index` or `args.name`; returns `{requested:true, pending:true, index, name}`, or a no-op with `requested:false` and `alreadyActive`/`alreadyPending` for the current scene; a different pending switch returns `busy`. |
| `settings.set` | yes, channel-only + `author` | Set one manifest field by `args.key`/`args.value` with strict type/range checks (including clamped bus volumes `0..1`); marks dirty in memory and returns `{key, value, dirty:true}`; agent modes never auto-save on unload. |

"Runtime" commands need engine load state (settings, scene, maindata) and
therefore boot the backend like a normal headless audit run. Offline commands
never initialize a window or GPU.

## Output and safety

- Response files are written through `gX_Platform_WriteFileAtomic` (temporary
  sibling then replace) so an agent never reads a partial response.
- The stdio channel runs only when explicitly requested, executes on the main
  thread at frame boundaries, and writes direct flushed JSONL lines with
  synchronous backpressure (drain stdout while driving it).
- Mutating actions are limited to the typed, channel-only `scene.switch` and
  `settings.set` commands and require the explicit `author` startup capability;
  no script execution, shell, filesystem listing or network surface exists.
  Agent modes do not persist Settings on unload.
- All request strings reject raw or escaped NULs, explicit JSON `null` is not
  treated as an omitted field, and every channel request validates `args` as an
  object (if present) before dispatch.
- JSON construction uses the shared marshal layer and stable field names;
  output is UTF-8 JSONL with one object per command/event.
- Runtime queries/channel are development tooling only and remain compiled out
  of `GX_LEAN_RELEASE`.

## Intended follow-up slices

1. local socket/named-pipe transport, optional loopback token only if needed;
2. optional AngelScript `script.load`/command providers through `gx_shell`.
