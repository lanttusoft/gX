<!-- [ai: idea=GX-I338] gX agent communication protocol slices 1–4 and Astra hardening: headless queries/command files, live stdio JSONL channel, local Unix-domain socket / Windows named-pipe transport and typed capability-gated actions. -->
# gX agent protocol (slices 1–4)

A small, harness-neutral JSON data/control boundary for tools and agents to
query gX. Slices 1–4 are **local**: they cover offline and runtime queries, a
command-file runner, a live stdio JSONL channel, a local Unix-domain socket or
Windows named-pipe transport with structured log event subscriptions, and
typed channel-only mutation actions gated behind an explicit `author`
capability. They do not start a network/TCP server, act as a daemon, load
scripts or expose shell, arbitrary filesystem operations or credentials.

Status: development/tooling feature. The implementation is compiled out of
`GX_LEAN_RELEASE` (`GX_LEAN_RELEASE` builds keep no agent code or payload) and
does not depend on AngelScript or the optional `gx_shell` module. Follow-up
hardening addressed the GPT-6.3 Astra slices 1–3 audit findings (write-failure
exit status, no automatic settings persistence, validated scene targets,
pending state, strict request validation, boundary limits and console stream
ordering). Slice 4 adds the local socket/named-pipe transport on the same
main-thread command/channel model.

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

# live local transport: POSIX Unix-domain stream-socket path in a directory
# owned by the user and not group/world-writable (e.g. under XDG_RUNTIME_DIR);
# on Windows use a named pipe such as \\.\pipe\gX-agent-<pid>. Console logs are
# not redirected.
DISPLAY=:1 GX_AUDIT_WINDOW=hidden \
  ./build/gX_build --gfx --agent-socket "$XDG_RUNTIME_DIR/gx-agent.sock"
```

Flags (development builds only):

| Flag | Meaning |
| --- | --- |
| `--agent-query <name>` | Run one query. Offline queries run before boot; runtime queries defer until after `gX_Load`. |
| `--agent-file <path>` | Run a schema-1 JSON command batch. If any command needs runtime state, the whole batch runs after `gX_Load` in input order. |
| `--agent-out <path>` | Write JSONL responses atomically to `path`. Without it, responses go to stdout (normal engine logs may share stdout; use `--agent-out` or `--logLevel none`). |
| `--agent-stdio` | Start the live runtime channel after `gX_Load`. Requests arrive on stdin; ready/responses/events are written to stdout. Engine console logs are routed to stderr. |
| `--agent-socket <endpoint>` | Start the live multi-client runtime channel after `gX_Load` on a POSIX Unix-domain stream socket path or a Windows named pipe path (`\\.\pipe\...`). The protocol uses only the endpoint; console logs are **not** redirected. Mutually exclusive with `--agent-stdio`, `--agent-query`, `--agent-file` and `--agent-out`. |
| `--agent-capability <tier>` | Permission tier for this process: `observe` (default, read-only) or `author` (adds typed channel-only actions). Requires an agent mode. Query/file modes remain read-only even under `author`; actions require a live channel (`--agent-stdio` or `--agent-socket`). |

`--agent-query` and `--agent-file` are mutually exclusive. `--agent-stdio`
cannot be combined with `--agent-query`, `--agent-file` or `--agent-out`.
`--agent-socket` cannot be combined with `--agent-stdio`, `--agent-query`,
`--agent-file` or `--agent-out`; it takes a required non-empty endpoint
value (missing or empty values are rejected) and combines with
`--agent-capability`. Agent modes cannot be combined with `--test-only`,
shader-dump modes or the color-code presentation flags. Engine logs still go
to their normal file sink; in `--agent-stdio` mode console logs (including
parse-time theme logs) go to stderr from argument parsing onward so stdout
stays pure JSONL. `--agent-socket` does **not** redirect console logs: stdout
and stderr keep their normal behavior and the protocol travels only on the
local endpoint. On POSIX, `SIGPIPE` is ignored for both `--agent-stdio` and
`--agent-socket` runs.

Agent modes are read-only with respect to Settings persistence: they never
auto-save `resources/settings.json` on unload, and `settings.set` changes stay
in memory for the process lifetime only. This applies to query, command-file,
stdio and local socket/named-pipe modes.

Exit code is `0` when every command succeeded and the response was written,
`1` when a command failed, input was invalid or output could not be written.
A failed query/file command still writes its structured error response. The
stdio channel exits `0` on `shutdown` or stdin EOF and `1` if its stdout write
fails (POSIX `SIGPIPE` is ignored so a closed reader is reported as exit `1`).
On EOF a final line without a trailing newline is still processed.

The local `--agent-socket` transport has different failure boundaries:
invalid or insecure endpoints, live endpoints, lock contention, bind/listen
failure or other startup errors exit nonzero cleanly without hanging, leaking
files or unlinking unrelated endpoints. After startup, a client EOF (a
half-close drains the final buffered request and flushes its output before
closing that client), write failure or outbox overflow closes only that client;
it is not a process failure, does not exit the frame loop and does not stop
other clients. Malformed requests return structured error responses and do not
close the client by themselves. A client `shutdown` request responds, asks the
loop to exit cleanly, stops the transport and removes its owned endpoint; the
process exits `0`.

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
  form uses `query`; live stdio and local socket requests default to
  `req-<n>`).
- `command` is a required non-empty string from the command table.
- `args` is optional and must be an object if present; an explicit JSON
  `null` is rejected rather than treated as absent.
- Requests must be valid UTF-8; request strings must not contain raw NUL bytes
  or `\u0000` escape sequences that decode to NUL (literal `\\u0000` text is
  allowed). Malformed entries fail the batch with `invalid_json` or
  `invalid_schema` before any command executes.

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
{"schema":1,"type":"ready","result":{"protocol":"gX-agent","schema":1,"engine":{"name":"gX","version":"0.46.0 beta","revision":"…","build_date":"…","profile":"default","license":"GPL-3.0-or-later"}},"subscribed":false,"events":true,"capability":"observe","writable":false,"transport":"stdio-jsonl"}
```

- **Requests** are one JSON object per line on stdin using the same fields as a
  batch item: `schema:1`, optional `id`, required `command`, optional object
  `args`. Blank lines are ignored.
- **Responses** use the same envelope with `type:"response"`. Requests are
  executed on the engine main thread at frame boundaries (after the frame
  update and before draw), so they cannot race scene/GL state.
- **Bounds:** request lines are capped at an 8192-byte payload excluding the
  line terminator (`LF` or `CRLF`); an exact 8192-byte payload with either
  terminator is accepted. An oversized line emits `line_too_long` and the
  remainder is discarded through its newline. At most 8 requests are processed
  per frame (shared across both buffering passes). Input is polled non-blocking
  each frame; there is no engine-side daemon or worker command thread. Stdin
  may be a pipe or a redirected regular file (Windows handles disk and
  broken-pipe EOF).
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

`--agent-socket` shares the same request/response envelope, validation rules
and channel commands but uses separate per-client connections, bounded outboxes
and endpoint lifecycle; it does not redirect console logs. See the local
socket/named-pipe transport section below.

### Event subscription

`subscribe` enables structured log events from the existing logging system;
`unsubscribe` disables them. Both only work on a live channel
(`--agent-stdio` or `--agent-socket`); file/query modes return
`channel_required`. On `--agent-socket`, subscriptions are per-client: each
connection has its own `subscribed` state and minimum level, so one client's
`subscribe`/`unsubscribe` does not affect another.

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

On `--agent-stdio`, subscribed events are written directly to stdout by the
main-thread log tap as synchronous JSONL. On the local transport the log tap
does not write sockets directly: it appends event lines into each eligible
subscribed client's bounded outbox, and `ChannelUpdate()` flushes the sockets
on the main thread. Engine logging is currently main-thread oriented; this
transport keeps that constraint, and a broad logging-subsystem worker-thread
rewrite is outside this slice. If one client's outbox overflows, only that
client is closed/dropped.

### Capability tiers and channel-only actions

Capabilities are an explicit startup grant; there is no in-channel escalation.
On `--agent-socket`, each accepted client receives an immutable snapshot of the
process startup grant. All local clients of an `author` endpoint inherit it:
endpoint ownership/permissions are the local authentication boundary. Query
and file modes remain read-only.

- `observe` (default): all queries, channel control and event subscription.
  Mutating commands return `capability_denied`.
- `author`: observe plus the typed channel-only actions `scene.switch` and
  `settings.set`. Query/file modes remain read-only: using an action there
  returns `channel_required` (or `capability_denied` under `observe`).

`capabilities` reports the effective read/write state: `read_only` is `false`
and `writable` is `true` only when the process has `author` **and** is using a
live channel (`stdio-jsonl`, `unix-socket` or `windows-pipe`); `transport`
names the active mode (`cli-query`, `cli-command-file`, `stdio-jsonl`,
`unix-socket`, `windows-pipe` or `none`), and `transports` lists the transports
available in this build including the platform local transport name
(`unix-socket` on POSIX, `windows-pipe` on Windows). `commands[].readOnly`
remains the static command policy (mutating commands are never read-only). The
`ready` line carries the same effective `capability`/`writable` pair plus a
matching `transport` field (additive; existing fields are kept). `limits`
keeps `max_line_bytes` (8192) and `max_requests_per_frame` (8) and adds
`max_clients` (4) for the local transport cap. `ready` is emitted once per
accepted local connection.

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

## Local socket / named-pipe transport (`--agent-socket`)

The dev-only `--agent-socket <endpoint>` mode starts the same schema-1 runtime
channel after `gX_Load` on a local IPC endpoint instead of stdin/stdout. It is
local-only (no TCP/UDP listener, daemon or network protocol) and adds no script
execution, shell or general file-browsing surface. A second server process on
the same live endpoint fails closed and leaves the first server untouched.

### Endpoint and startup security

- **POSIX:** `<endpoint>` is a Unix-domain stream-socket path. It must be
  non-empty and shorter than `sizeof(sun_path)`. Its parent directory must
  exist, be a directory owned by the effective uid, and not be group- or
  world-writable (`(mode & 0022) == 0`; owned `0755`-style directories are
  accepted). The listener is bound with a private mode (`umask(0077)` /
  `chmod 0600`), a small listen backlog (4), and non-blocking listener/client
  fds with `FD_CLOEXEC` set on the listener and accepted descriptors.
- **Concurrent startup lock:** POSIX startup uses a private sibling lock file
  (e.g. `<endpoint>.lock`, mode `0600`) with an advisory `fcntl` lock held
  during endpoint inspection, bind and listen. This serializes concurrent
  starters so a second instance fails closed instead of unlinking a server
  between bind and listen; stale/live endpoint handling below is unchanged.
- **Stale endpoints vs live endpoints:** an existing endpoint path is never
  blindly removed. Only a stale socket owned by the effective uid whose
  non-blocking connect probe fails with `ECONNREFUSED`/`ENOENT` is unlinked; a
  live endpoint, regular file, symlink, directory or endpoint owned by someone
  else is never unlinked. The atomic bind remains the final race guard. The
  transport records its bound socket's device/inode and unlinks the path at
  cleanup only if it still matches that socket/device/inode and owner.
- **Windows:** `<endpoint>` is a named-pipe path beginning with `\\.\pipe\`
  with a bounded length. Bounded pipe instances are created with
  `CreateNamedPipeA`, `FILE_FLAG_FIRST_PIPE_INSTANCE`, byte-stream mode,
  non-inheritable handles, remote-client rejection where supported and an
  owner-only DACL (`D:P(A;;GA;;;OW)`); polling and I/O are non-blocking, each
  client is closed individually, and the named-pipe namespace cleans up the
  endpoint automatically when handles close. Windows-only changes (including
  any `advapi32` link dependency) stay under `WIN32`; the Linux build is
  unaffected.
- **Startup failure:** an invalid or insecure endpoint (including a missing or
  empty path value), a live endpoint, lock contention, bind/listen failure or
  unsupported endpoint returns nonzero cleanly without hanging, leaking
  descriptors or unlinking unrelated files. Startup runs only after `gX_Load`
  succeeds; error, unload and normal cleanup stop the transport.

### Main-thread executor and shared limits

- **No worker threads:** all polling, reads, command execution and writes run
  on the engine main thread inside the existing per-frame
  `gX_Agent_ChannelUpdate()` call. There is no I/O thread, per-connection
  thread or background daemon. Each frame polls the listener/clients
  non-blockingly once, accepts bounded new connections, reads available
  bytes, processes complete request lines and flushes bounded outboxes with
  non-blocking partial writes.
- **Multi-client sessions:** at most 4 concurrent clients
  (`GX_AGENT_LOCAL_MAX_CLIENTS`, reported as `capabilities.limits.max_clients`)
  are served by one process. Each accepted connection receives a `ready` line
  on that connection and owns independent session state: input line buffer
  (8192-byte payload cap plus newline room), oversize-discard state,
  subscription/minimum level, request sequence counter defaulting to `req-<n>`,
  outbox/write offset and dead/failed state. There are no global mutable
  per-connection fields.
- **Shared request budget:** the 8-request-per-frame budget is shared fairly
  round-robin across local clients, so one client cannot exceed the frame
  budget or starve another.
- **Framing and validation:** requests use the same schema-1 rules as stdio:
  strict explicit-key/presence checks, no raw or escaped NULs, explicit `null`
  rejected, `args` object validated when present, action type/range and scene
  validation. An exact 8192-byte payload is accepted with either `LF` or `CRLF`
  terminator (terminator excluded from the limit); a 8193-byte or larger line
  emits `line_too_long` and its remainder is discarded through the newline
  before parsing resumes. Malformed requests return structured validation error
  responses and do not close the client by themselves. Blank lines are ignored.
- **Bounded output:** responses and events are ordered per client and written
  as JSONL one line at a time with non-blocking writes and partial-write
  handling. Each client has a bounded 64 KiB outbox. A slow reader, overflowing
  outbox or write failure closes only that client: the engine frame loop never
  stalls, the engine does not stop and other clients are unaffected.
- **Logs:** socket mode does **not** redirect console logs. stdout/stderr keep
  their normal behavior and engine logs still go to their normal sinks; only
  the local endpoint carries the protocol. Log-tap events are appended to each
  eligible subscribed client's bounded outbox and flushed by
  `ChannelUpdate()` on the main thread; the tap never writes a socket directly,
  and a client whose outbox overflows is dropped/closed individually.

### Client lifecycle, reconnect and shutdown

- **EOF/half-close and disconnect:** when a client half-closes its write side
  (EOF), the server drains any final buffered request line within the limit,
  processes it, flushes that client's queued output best-effort, then closes
  only that client. A full disconnect or local write failure likewise closes
  only that client. The server and engine keep running and accept reconnects;
  a new connection receives a fresh `ready` line and can issue requests such
  as `state`. Client EOF or write failure is not a process failure and does not
  exit the loop.
- **Isolation:** malformed, explicit-null or NUL-containing requests, invalid
  actions, subscription errors, slow reads or disconnects on one client do not
  cancel another client's requests, subscriptions, output or connection.
  Malformed requests return structured errors and leave the client connected;
  they do not close the client by themselves. Each client has an independent
  capability snapshot and subscription state. A malformed/null/NUL `shutdown`
  request is rejected by validation and does not execute.
- **Shutdown:** `shutdown` from any connected client enqueues its
  `{shutdown:true, frame}` response, flushes best-effort and requests a clean
  loop exit. Transport stop closes the listener and all clients and unlinks
  the owned socket; the process exits `0`. Agent modes still never auto-save
  Settings on unload.

## Commands

| Command | Runtime | Result |
| --- | --- | --- |
| `hello` | no | Protocol name/schema and engine identity: name, version, revision, build date, profile, license. |
| `capabilities` | no | Protocol metadata, effective `read_only`/`writable` plus active `capability` and `transport` (`cli-query`, `cli-command-file`, `stdio-jsonl`, `unix-socket`, `windows-pipe` or `none`), all transports available in this build (including the platform local name), event-stream flag, capability tier list, command-name list and limits (`max_commands`, `max_output_bytes`, `max_line_bytes`, `max_requests_per_frame`, `max_clients`). |
| `commands` | no | Array of `{name, description, requiresRuntime, channelOnly, readOnly, requiredCapability}` descriptors. |
| `scenes` | no | Array of `{index, name}` for every registered scene index. |
| `tools` | no | Array of static tool catalog entries: `{index, id, name, description, tier}`. |
| `log_levels` | no | Array of `{name, level}` for every named log threshold. |
| `settings.schema` | no | Persisted settings field manifest: `{key, label, type, level, min, max, recommended, unit}`. |
| `state` | yes | Snapshot of scene index/name/loaded/switchResponse/pending, frame/time, target FPS, master volume, load commit, backend/audio flags, window/screen/render sizes, virtual-screen/filter flags, module-loaded and settings-dirty state. |
| `settings.values` | yes | Current effective settings values keyed by `settings.schema` keys (types match the schema: bool/i32/u32/f32). |
| `logs.recent` | yes | `{count, lines}` from the rolling bounded recent log history (`NOTICE` and above; the newest up to 16 lines, in chronological order). |
| `error.last` | yes | `{present, code, name, message, file, line}` from the structured last-error slot; `present:false` when empty. |
| `subscribe` | yes, channel-only | Enable structured log events for this channel/client with optional `args.level` string or integer (default `notice`); returns `{subscribed:true, level, levelNumber}`. |
| `unsubscribe` | yes, channel-only | Disable structured log events for this channel/client; returns `{subscribed:false}`. |
| `shutdown` | yes, channel-only | Request clean channel/loop exit; returns `{shutdown:true, frame}`. On the local transport it exits the loop, closes all clients and removes the owned endpoint. |
| `scene.switch` | yes, channel-only + `author` | Request a supported scene switch by `args.index` or `args.name`; returns `{requested:true, pending:true, index, name}`, or a no-op with `requested:false` and `alreadyActive`/`alreadyPending` for the current scene; a different pending switch returns `busy`. |
| `settings.set` | yes, channel-only + `author` | Set one manifest field by `args.key`/`args.value` with strict type/range checks (including clamped bus volumes `0..1`); marks dirty in memory and returns `{key, value, dirty:true}`; agent modes never auto-save on unload. |

"Runtime" commands need engine load state (settings, scene, maindata) and
therefore boot the backend like a normal headless audit run. Offline commands
never initialize a window or GPU.

## Output and safety

- Response files are written through `gX_Platform_WriteFileAtomic` (temporary
  sibling then replace) so an agent never reads a partial response.
- The live channels run only when explicitly requested, execute on the main
  thread at frame boundaries and never spawn I/O/worker threads. `--agent-stdio`
  writes direct flushed JSONL lines with synchronous backpressure (drain stdout
  while driving it); its main-thread log tap writes subscribed events directly
  to stdout. `--agent-socket` appends local log-tap events to eligible
  per-client bounded outboxes (64 KiB) and flushes them non-blockingly in
  `ChannelUpdate()` on the main thread; the tap never writes a socket directly,
  and a slow or broken client closes only itself.
- Mutating actions are limited to the typed, channel-only `scene.switch` and
  `settings.set` commands and require the explicit `author` startup capability;
  no script execution, shell, filesystem listing, TCP/network protocol,
  daemon or credentials surface exists. On the local transport, endpoint
  access controls (a parent directory owned by the effective uid and not
  group-/world-writable on POSIX, or the owner-only pipe DACL on Windows) are
  the local authentication boundary; there is no optional loopback token in
  this slice. Agent modes do not persist Settings on unload.
- Requests must be valid UTF-8; all request strings reject raw NUL bytes and
  NUL-decoding escapes, explicit JSON `null` is not treated as an omitted
  field, and every channel request validates `args` as an object (if present)
  before dispatch. Outgoing agent strings are sanitized so JSONL stays valid
  UTF-8.
- JSON construction uses the shared marshal layer and stable field names;
  output is UTF-8 JSONL with one object per command/event.
- Runtime queries/channels and the local socket/named-pipe transport are
  development tooling only and remain compiled out of `GX_LEAN_RELEASE`.

## Intended follow-up slices

Slices 1–4 are implemented. Remaining intended follow-up:

1. optional AngelScript `script.load`/command providers through `gx_shell`
   (still opt-in and compiled out of default/Lean builds).
