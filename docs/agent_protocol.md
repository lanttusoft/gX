<!-- [ai: idea=GX-I338] gX agent communication protocol slices 1–5 and Astra hardening: headless queries/command files, live stdio JSONL channel, local Unix-domain socket / Windows named-pipe transport, typed capability-gated actions and the optional gx_shell AngelScript script provider. -->
<!-- [ai: idea=GX-I339] read-only runtime resources and editor.state observe queries and tools availability metadata. -->
<!-- [ai: idea=GX-I340] bounded structured command audit ring and audit.recent query. -->
<!-- [ai: idea=GX-I341] read-only runtime modules query and module slot introspection. -->
# gX agent protocol (slices 1–5, GX-I339, GX-I340, GX-I341)

A small, harness-neutral JSON data/control boundary for tools and agents to
query gX. Slices 1–5 are **local**: they cover offline and runtime queries, a
command-file runner, a live stdio JSONL channel, a local Unix-domain socket or
Windows named-pipe transport with structured log event subscriptions, typed
channel-only mutation actions gated behind an explicit `author` capability, and
an optional script provider exported by the `gx_shell` module. GX-I339 adds
two read-only observe runtime queries (`resources`, `editor.state`) and an
additive `available` field in the static `tools` catalog; GX-I340 adds the
bounded in-memory structured command audit ring exposed by `audit.recent`;
GX-I341 adds the read-only runtime `modules` snapshot of loaded dynamic module
slots and registered hook flags. They do not start a network/TCP server, act as
a daemon, expose credentials or provide an arbitrary OS shell. Script loading/invocation exists only when the
optional `gx_shell` module (built with `GX_USE_ANGELSCRIPT=ON`) is loaded and a
live channel client holds the `author` capability.

Status: development/tooling feature. The implementation is compiled out of
`GX_LEAN_RELEASE` (`GX_LEAN_RELEASE` builds keep no agent code or payload) and
the core/static agent protocol does not depend on AngelScript or `gx_shell`.
Default builds compile no scripting code; the script provider is optional, and
an absent, old, invalid or failed provider declaration never fails boot or
stops the engine — it only affects commands that need the provider. Follow-up
hardening addressed the GPT-6.3 Astra slices 1–3 audit findings (write-failure
exit status, no automatic settings persistence, validated scene targets,
pending state, strict request validation, boundary limits and console stream
ordering). Slice 4 adds the local socket/named-pipe transport on the same
main-thread command/channel model; slice 5 adds the optional `gx_shell`
AngelScript provider (`script.load` and dynamic `script.<suffix>` commands).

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

# optional script provider: load the gx_shell module (built with
# -DGX_USE_ANGELSCRIPT=ON) and use a live author channel. GX_SCRIPT_DIR is the
# script.load admission root; GX_SCRIPT_SCAN=0 skips the boot scan.
DISPLAY=:1 GX_AUDIT_WINDOW=hidden \
  GX_SCRIPT_DIR=/path/to/scripts GX_SCRIPT_SCAN=0 \
  ./build/scripting/gX_build --module build/scripting/gx_shell.so \
  --gfx --agent-stdio --agent-capability author
```

Flags (development builds only):

| Flag | Meaning |
| --- | --- |
| `--agent-query <name>` | Run one query. Offline queries run before boot; runtime queries defer until after `gX_Load`. |
| `--agent-file <path>` | Run a schema-1 JSON command batch. If any command needs runtime state, the whole batch runs after `gX_Load` in input order. |
| `--agent-out <path>` | Write JSONL responses atomically to `path`. Without it, responses go to stdout (normal engine logs may share stdout; use `--agent-out` or `--logLevel none`). |
| `--agent-stdio` | Start the live runtime channel after `gX_Load`. Requests arrive on stdin; ready/responses/events are written to stdout. Engine console logs are routed to stderr. |
| `--agent-socket <endpoint>` | Start the live multi-client runtime channel after `gX_Load` on a POSIX Unix-domain stream socket path or a Windows named pipe path (`\\.\pipe\...`). The protocol uses only the endpoint; console logs are **not** redirected. Mutually exclusive with `--agent-stdio`, `--agent-query`, `--agent-file` and `--agent-out`. |
| `--agent-capability <tier>` | Permission tier for this process: `observe` (default, read-only) or `author` (adds typed channel-only actions and, when the script provider is loaded, `script.load` / dynamic `script.<suffix>` commands). Requires an agent mode. Query/file modes remain read-only even under `author`; actions require a live channel (`--agent-stdio` or `--agent-socket`). |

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

Agent modes are read-only with respect to Settings and script-state
persistence: they never auto-save `resources/settings.json` on unload, and
`settings.set` changes stay in memory for the process lifetime only. With
`gx_shell` built with slice 5 or later, agent modes (`--agent-query`,
`--agent-file`, `--agent-stdio` and `--agent-socket`) also skip the automatic
script-state save (`gX_Scripting_State_Save()`) during scripting unload; an
explicit script `ScriptSaveState()` call remains explicit. The script-state
guarantee applies to slice-5+ shell modules: an older pre-slice-5 `gx_shell`
can still auto-save script state inside its own unload, which the host cannot
prevent (module-internal work). Settings persistence is host-side and remains
disabled in agent modes. This applies to query, command-file, stdio and local
socket/named-pipe modes.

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
- Requests must be valid UTF-8 and strict JSON. Request strings/keys reject
  raw NUL bytes and `\u0000` escapes that decode to NUL (literal `\\u0000`
  text is allowed); the parser rejects unpaired UTF-16 surrogate escapes
  (valid surrogate pairs decode to UTF-8 and are accepted) and rejects object
  keys containing embedded NUL before insertion. The host recursively validates
  every parsed request line and command file: every string key/value must have
  byte length equal to `strlen` (no embedded NUL), valid UTF-8 and no unpaired
  surrogates; valid surrogate pairs and literal escaped backslashes pass.
  Nested args crossing the provider ABI are validated the same way. Recursive
  request/file validation failures return `invalid_json` (schema-shape errors
  remain `invalid_schema`); malformed entries fail the batch before any command
  executes.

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
`internal_error`, plus the script-provider codes `provider_unavailable`,
`provider_error`, `provider_timeout`, `invalid_result` and `result_too_large`.
Existing codes are unchanged.
File-level failures before a batch can be parsed use `id:"batch"` and
`command:"agent.file"`.

## Live stdio runtime channel (`--agent-stdio`)

After `gX_Load` succeeds, gX emits one ready line and then enters the normal
frame loop:

```json
{"schema":1,"type":"ready","result":{"protocol":"gX-agent","schema":1,"engine":{"name":"gX","version":"0.46.0 beta","revision":"…","build_date":"…","profile":"default","license":"GPL-3.0-or-later"}},"subscribed":false,"events":true,"capability":"observe","writable":false,"transport":"stdio-jsonl","providerAvailable":false}
```

`providerAvailable` is an additive boolean reporting whether the optional
script provider is currently available; it is `false` without a loaded
`gx_shell` provider (including early `--agent-query` runs, which execute before
module load).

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

Capabilities are an explicit process startup grant; there is no in-channel or
per-client capability negotiation. On `--agent-socket`, each accepted client
receives an immutable snapshot of the process startup grant, so all local
clients of an endpoint inherit the same grant (all clients of an `author`
endpoint are `author`; there is no mixed observe/author endpoint). Endpoint
ownership/permissions are the local authentication boundary. Query and file
modes remain read-only.

- `observe` (default): all queries, channel control and event subscription.
  Mutating commands and dynamic script provider commands return
  `capability_denied`.
- `author`: observe plus the typed channel-only actions `scene.switch`,
  `settings.set` and, when the optional script provider is loaded,
  `script.load` and dynamic `script.<suffix>` commands. Query/file modes remain
  read-only: using an action there returns `channel_required` (or
  `capability_denied` under `observe`).
- Every request is evaluated against its client's immutable startup capability
  snapshot. The provider command catalog is process-global, but capability and
  channel checks are enforced per request from that snapshot: an `observe`
  process cannot invoke `author` script commands (observe denial is exercised
  with a separate `observe` process), and query/file modes under `author`
  remain `channel_required`.

`capabilities` reports the effective read/write state: `read_only` is `false`
and `writable` is `true` only when the process has `author` **and** is using a
live channel (`stdio-jsonl`, `unix-socket` or `windows-pipe`); `transport`
names the active mode (`cli-query`, `cli-command-file`, `stdio-jsonl`,
`unix-socket`, `windows-pipe` or `none`), and `transports` lists the transports
available in this build including the platform local transport name
(`unix-socket` on POSIX, `windows-pipe` on Windows). `commands` lists currently
available command names only: unavailable `script.load` is excluded, and
validated dynamic `script.<suffix>` names are included when the provider is
available. `provider` reports the optional script provider:
`{"name":"script","available":bool,"commands":[...],"maxCommands":16,"maxScripts":8,"maxResultBytes":32768}`.
`commands[].readOnly` remains the command policy (mutating and dynamic script
commands are never read-only); `commands[]` descriptors also carry additive
`provider` (`"builtin"` or `"script"`) and `available` booleans (see the
script provider section). The `ready` line carries the same effective
`capability`/`writable` pair plus a matching `transport` field and an additive
`providerAvailable` boolean (existing fields are kept). `limits` keeps
`max_line_bytes` (8192) and `max_requests_per_frame` (8), adds `max_clients`
(4) for the local transport cap, `max_audit_entries` (32) for the GX-I340
command audit ring, and (slice 5) adds `max_provider_commands` (16),
`max_provider_scripts` (8) and `max_provider_result_bytes` (32768). `ready` is
emitted once per accepted local connection.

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
local-only (no TCP/UDP listener, daemon or network protocol) and adds no
transport-level script execution, shell or general file-browsing surface; the
optional script provider, when loaded, is the same channel-only author surface
available on stdio. A second server process on the same live endpoint fails
closed and leaves the first server untouched.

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
  they do not close the client by themselves. Each client has its own immutable
  snapshot of the same process capability grant and its own subscription state.
  A malformed/null/NUL `shutdown` request is rejected by validation and does not
  execute.
- **Shutdown:** `shutdown` from any connected client enqueues its
  `{shutdown:true, frame}` response, flushes best-effort and requests a clean
  loop exit. Transport stop closes the listener and all clients and unlinks
  the owned socket; the process exits `0`. Agent modes still never auto-save
  Settings on unload.

## Optional AngelScript script provider (slice 5)

Script loading and invocation are an optional extension supplied by the
`gx_shell` module (`GX_USE_ANGELSCRIPT=ON`). The core/static protocol, default
build and `GX_LEAN_RELEASE` stay free of scripting code; without a loaded
provider every script command fails with a stable provider error and all other
agent behavior is unchanged.

### Module symbol and provider ABI

- `gx_shell` may export the optional module→host symbol
  `const gX_AgentProvider *gX_Module_AgentProvider(gX_I0)`. The host resolves it
  after the module ABI handshake with the existing module symbol resolver,
  stores it per module slot, ignores absence, and clears it on unload. Host
  code (dev-only, `#ifndef GX_LEAN_RELEASE`) reads the first structurally valid
  active provider slot in module load order via `gX_Module_GetAgentProvider()`
  (NULL when none); absent, old-ABI, wrong-size, wrong-name or incomplete
  declarations are skipped so an invalid declaration cannot mask a later valid
  provider. This does **not** change `gX_Module_Host`, `GX_MODULE_ABI_VERSION`
  or `modules/module_exports.txt`, and adds no host-exported `gX_Agent_*` symbol
  (`docs/dynamic_modules.md`).
- The provider ABI (`GX_AGENT_PROVIDER_ABI` 1), `gX_AgentProvider` /
  `gX_AgentProviderCommand` types and constants live in
  `src/tools/agent/agent_protocol.h`. The provider exposes `describe`,
  `loadScript` and `invoke` callbacks plus an opaque `user` pointer; its `name`
  must be `"script"`. The host validates `abiVersion`, `structSize`, name,
  callbacks and command descriptors atomically. The dynamic command snapshot is
  tied to the provider pointer: when the current valid provider differs from
  the snapshot's provider, the old snapshot is cleared before refresh; a failed
  `describe` for a new provider leaves no old names advertised or dispatchable,
  while a failed `describe` for the same provider keeps the previous valid
  dynamic snapshot. An absent or unloaded provider clears it.
- Only UTF-8 C strings and status codes cross the module boundary: the exe
  serializes JSON arguments before the call and validates/parses the returned
  JSON result after it. The provider implementation and script convention live
  in `docs/scripting.md`.

### Static and dynamic commands

- The static catalog stays authoritative. `gX_AgentCommandSpec` gains additive
  metadata (`requiresProvider` and the `"script"` provider label). Static
  `script.load` has description `Load an admitted AngelScript provider script
  (channel + author)`, `requiresRuntime:true`, `channelOnly:true`,
  `readOnly:false`, `requiredCapability:"author"`, `provider:"script"` and
  `available:false` when no provider is loaded (`true` when it is).
- The provider contributes dynamic commands named `script.<suffix>`: the suffix
  is lowercase `[a-z0-9_]{1,40}`, the full name is at most 63 characters, names
  are unique, never `script.load`, and never collide with any static spec
  (exact or case-insensitive). There are at most 16 provider commands across
  all loaded provider scripts. Dynamic descriptors are always forced to
  `requiresRuntime:true`, `channelOnly:true`, `readOnly:false`,
  `requiredCapability:"author"` and `provider:"script"` regardless of what the
  provider claims. Builtins keep catalog order; dynamic names are appended in
  deterministic sorted order.
- Policy is centralized and evaluated consistently. For a static command the
  order is args-shape (object if present) → static lookup → capability →
  runtime → channel-only → provider availability → dispatch. Existing
  channel-only static commands (`scene.switch`, `settings.set`, `subscribe`,
  `unsubscribe`, `shutdown`) keep working; the channel-only check accepts a
  live channel (`context->channelActive`) and rejects query/file modes with
  `channel_required`. `script.load` goes through the generic
  `gX_Agent_Execute` path.
- An `observe` request for any non-static `script.*` name is denied with
  `capability_denied` before provider-catalog lookup so it cannot probe dynamic
  command existence. For an `author` request with an unknown command name, the
  host refreshes the provider snapshot before answering: if still not found
  the result is `unknown_command` (even when the provider is absent). For a
  dynamic `script.<suffix>` found in the snapshot under `author`, channel and
  runtime policy are checked — query/file modes return `channel_required` and
  runtime is required — and only then is the provider invoked.

### `script.load`

- Args must be an object with a required non-empty UTF-8 string `path`; extra
  keys are ignored (consistent with existing actions); missing, `null`,
  non-string or empty values return `invalid_argument`.
- `path` must be relative-local: no absolute path, URL scheme or traversal
  (`gX_Admission_IsRelativeLocal` rules), and the extension must be `.as`. The
  admission root is `GX_SCRIPT_DIR` when set, otherwise `resources/script`.
  The host calls the shared
  `gX_Admission_InRoot(root, path, GX_AGENT_PROVIDER_MAX_SCRIPT_BYTES,
  resolved, sizeof resolved)` and requires the resolved length to be below
  `GX_AGENT_PROVIDER_MAX_SCRIPT_PATH` (256). Path containment uses canonical
  paths: on POSIX a root without Windows-style/drive syntax treats `\` literally
  (not as a separator or boundary; a trailing `\` is literal and not stripped)
  and comparisons are case-sensitive, while Windows-style/Windows roots accept
  both `\` and `/`, compare roots case-insensitively on `_WIN32` and resolve
  junctions/symlinks during canonicalization. Provider canonical-path duplicate
  checks are case-insensitive on Windows. `REJECTED` (including traversal,
  symlink escape, wrong extension or oversize file) maps to `invalid_argument`;
  `ABSENT` maps to `invalid_file`. On Windows these path APIs use the active
  narrow code page; non-ASCII script paths require a matching ANSI/UTF-8 code
  page (Windows runtime is not locally verified).
- Policy checks run first: `observe` returns `capability_denied` and query/file
  modes under `author` return `channel_required`. For a live `author` request
  with no provider loaded, `script.load` returns `provider_unavailable` before
  action-specific path validation/load.
- The canonical resolved path is passed to `loadScript`. Success returns
  `{"loaded":true,"path":"<original relative path>","alreadyLoaded":bool,"provider":"script"}`.
  A duplicate canonical path of a valid existing script is idempotent
  (`alreadyLoaded:true`) and creates no duplicate script slot or commands.
  Status mapping: `FAILED` → `provider_error` with sanitized detail,
  `UNAVAILABLE` → `provider_unavailable`, `TIMEOUT` → `provider_timeout`,
  `TOO_LARGE` → `result_too_large`, any unknown status → `provider_error`.
  After success the provider command snapshot is refreshed.
- Loading is **compile-only**: the provider compiles with AngelScript's
  `asEP_INIT_GLOBAL_VARS_AFTER_BUILD` property set to `0` (previous value saved
  and restored around `Build`), leaving module globals uninitialized. No script
  code — including global initializers or `main()` — executes during
  `script.load` or provider validation, even for rejected scripts; `main()` is
  never auto-invoked or scheduled. On the first provider command invocation for
  that script, module globals are initialized lazily on the guarded fresh
  context (`ResetGlobalVars` after attaching the watchdog line callback and
  before preparing the target function) under the same watchdog/deadline and
  shell-state snapshot/restore. An initializer that suspends via `Yield`/
  `Sleep` returns `provider_timeout`; a failed/timed-out initialization
  quarantines further invocations of that script (`provider_error`) until a
  valid reload replaces it, and any hooks registered by the failed initializer
  are removed. Reload clears the globals-ready/failed state. Provider-side
  validation enforces the `AgentCmd_` convention, at least one command, unique
  names and limits, rejects `shared` functions/types (stale shared definitions
  would survive reload), and compares full basenames case-insensitively on
  Windows; a rejected script returns `provider_error` with a bounded detail
  (see `docs/scripting.md`).
- Provider scripts are marked provider-owned and kept separate from ordinary
  scripts (provider lookups ignore non-provider slots). AngelScript modules use
  unique internally generated names (`gx_script_<monotonic serial>`) while
  `gX_Script.name` remains the display basename, so ordinary/markup/console/
  `/exec` scripts and provider reload candidates cannot discard or hide each
  other by matching basename; the provider still rejects basename collisions by
  its own convention.
- Provider hot reload is transactional and stays compile-only. Ordinary
  (non-provider) script reload keeps prior restart semantics (`execute=true`,
  including completed one-shots). For provider-owned scripts, the watcher
  re-runs root admission against the current `GX_SCRIPT_DIR`/`resources/script`
  root (`.as`, regular file, <=256 KiB, current resolved path equals the stored
  canonical path, no symlink/traversal/sibling escape; replacement bytes are
  read from the opened regular file with POSIX `O_NOFOLLOW|O_CLOEXEC`, fstat and
  complete bounded read), compiles a candidate module with global initialization
  deferred and validates `AgentCmd_*` signatures/names/uniqueness/totals across
  provider scripts before swapping. Any admission/compile/validation failure
  discards the candidate and keeps the previous valid module, command catalog
  and invocations (no stranded slot or catalog/invoke divergence); the watcher
  retries when the file changes again. On success it swaps slot contents, clears
  global-init state, unloads the old module and removes its hooks, and keeps
  `execute=false`. Unloading/discarding any script module removes its hooks
  before and after `Discard` (covering provider reload/shutdown and ordinary
  unload), including bound-method delegates and callbacks registered by global
  destructors during teardown; `Hook_RemoveAll(NULL)` removes all hooks, so old
  callbacks never run after reload/removal. Provider-owned unload runs under a
  cleanup watchdog guard that also disables engine auto-GC for the discard, so
  destructor loops are bounded and a rejected load cannot trigger collection of
  deferred cyclic garbage from an earlier provider command. Provider invoke
  revalidates the target script's `AgentCmd_*` definitions and refuses to
  dispatch invalid/duplicate names.

### Dynamic `script.<suffix>` invocation

- `args` is optional. If present it must serialize as compact JSON
  (`JSON_C_TO_STRING_PLAIN`) of at most `GX_AGENT_PROVIDER_MAX_ARGS_BYTES`
  (8192) bytes, otherwise `invalid_argument`; when omitted the provider
  receives `"{}"`. The serialized string is copied before the provider call.
  Serialization stays in the exe using the shared JSON layer, and nested string
  keys/values are validated by the strict JSON rules above.
- The host allocates a result buffer of
  `GX_AGENT_PROVIDER_MAX_RESULT_BYTES + 1` (32769) bytes and a 256-byte detail
  buffer. On status OK it requires `resultLength <= 32768`, a NUL terminator at
  `resultLength` and no embedded NUL; the raw bytes must be strict UTF-8 and
  parse with `json_object_from_string` to a non-null JSON value (empty text,
  `null` and trailing garbage are rejected). The parsed tree is validated
  recursively: every string key/value must have byte length equal to `strlen`
  (no embedded NUL), valid UTF-8 and no unpaired surrogates (valid surrogate
  pairs and literal escaped backslashes pass). The validated tree is then
  serialized as canonical compact plain JSON (`JSON_C_TO_STRING_PLAIN`,
  including slash escaping) and that serialized length must also be <= 32768;
  raw or canonical expansion over cap (for example slash escaping or decimal
  formatting) returns `result_too_large`. This guarantees the final response
  line fits the 64 KiB per-client outbox with bounded envelope fields.
- Result mapping: over-cap raw/canonical output or status `TOO_LARGE` →
  `result_too_large`; invalid UTF-8/NUL/parse/strict-tree failure →
  `invalid_result`; provider `FAILED`, exception or compile failure →
  `provider_error`; `TIMEOUT` → `provider_timeout`; `UNAVAILABLE` →
  `provider_unavailable`; unknown status → `provider_error`. Error details are
  bounded, valid UTF-8 and path-scrubbed; invalid result bytes and raw host
  absolute paths are never leaked to the client. Provider invoke also
  revalidates the target script's `AgentCmd_*` definitions and refuses to
  dispatch invalid/duplicate names.
- The provider runs each call on a fresh context with a dedicated per-call
  watchdog line callback and wall-clock guard. The default budget is about
  100,000 executed lines or 200 ms; the line budget is a separate safety cap,
  and wall-clock time is sampled on every line callback and after `Execute` /
  global initialization. Development/test builds accept
  `GX_T_AGENT_PROVIDER_TIMEOUT_MS` (default 200) and
  `GX_T_AGENT_PROVIDER_MAX_LINES` (default 100000) environment overrides
  (parsed/clamped only outside `GX_LEAN_RELEASE`) so line-budget and wall-clock
  timeouts can be tested independently.
- The watchdog guard is shared with nested hook execution: while an invocation
  is active, `gX_Scripting_Hook_Trigger` attaches the provider line callback to
  its fresh hook contexts; a hook that hits the limit, suspends via
  `Suspend`/`Sleep`/`Yield` or times out marks the guard timed out, aborts the
  hook context, stops triggering further hooks and makes the outer provider
  invocation return `provider_timeout`. A hook exception marks the guard
  failed, stops further hook triggers and returns `provider_error` with a
  bounded sanitized detail; timeout/failure abort already-active outer contexts
  rather than only suspending them, so destructor contexts (which AngelScript
  auto-resumes on suspend) stay bounded. Engine context callbacks attach the
  same guard to internal/destructor contexts. Timeout aborts the active/
  suspended context and returns `provider_timeout` without changing the shared
  frame watchdog state or marking the script `watchdogKilled`; `Yield()` and
  `Sleep()` inside a handler likewise return `provider_timeout` (there is no
  async continuation). Script exceptions return `provider_error` with a
  sanitized bounded detail; an infinite loop returns promptly and leaves the
  engine and other clients responsive.
- Around provider script execution/global initialization the provider snapshots
  `g_scripting.shellFailures`, `g_scripting.shellExitCode` and
  `maindata.loop`. On every return path it releases/aborts the provider context
  (running local destructors) before restoring those values and keeps the
  watchdog guard active through context release, so destructors or nested hooks
  calling `Quit`/`Fail`/`Yield` or throwing cannot stop the process, force the
  wrapper exit code, poison the shell harness or leave the script
  `watchdogKilled`; timeout or hook-failure raised during final cleanup overrides
  a previously selected success status. Global destructor loops during provider
  reload/shutdown run under the same bounded cleanup guard.
- Provider error details and logs are bounded valid UTF-8; the out-of-place path
  scrubber handles POSIX absolute paths, Windows drive paths, UNC
  `\\server\share` / `//server/share` and quoted paths containing spaces.
  Provider load/reload and hot-reload watcher log lines emit the script
  basename or a generic message rather than canonical absolute paths to agent
  log subscriptions; ordinary script parse-path logs keep existing behavior.

### Limits and provider metadata

| Limit | Value | Constant |
| --- | --- | --- |
| Provider ABI version | 1 | `GX_AGENT_PROVIDER_ABI` |
| Provider commands (total) | 16 | `GX_AGENT_PROVIDER_MAX_COMMANDS` |
| Provider scripts | 8 | `GX_AGENT_PROVIDER_MAX_SCRIPTS` |
| Result JSON bytes | 32768 (32 KiB) | `GX_AGENT_PROVIDER_MAX_RESULT_BYTES` |
| Args JSON bytes | 8192 (8 KiB) | `GX_AGENT_PROVIDER_MAX_ARGS_BYTES` |
| Script file bytes | 262144 (256 KiB) | `GX_AGENT_PROVIDER_MAX_SCRIPT_BYTES` |
| Resolved script path bytes | 256 | `GX_AGENT_PROVIDER_MAX_SCRIPT_PATH` |

Provider status constants are `GX_AGENT_PROVIDER_OK` (0), `FAILED` (1),
`TIMEOUT` (2), `UNAVAILABLE` (3) and `TOO_LARGE` (4). Provider watchdog
defaults are 200 ms and 100,000 lines; dev/test environment overrides
`GX_T_AGENT_PROVIDER_TIMEOUT_MS` and `GX_T_AGENT_PROVIDER_MAX_LINES` are
parsed/clamped only outside `GX_LEAN_RELEASE`.

- **`commands`** returns every static descriptor plus additive `provider`
  (`"builtin"` or `"script"`) and `available` (boolean) fields, then appends
  validated dynamic descriptors (forced policy fields, `provider:"script"`,
  `available:true`) only while the provider is available. Builtins preserve
  catalog order; dynamic names are sorted deterministically. Provider
  `describe` descriptions are valid UTF-8 text of the form
  `Script command from <sanitized basename>`, capped at 160 bytes on codepoint
  boundaries with invalid bytes replaced, so long multibyte basenames cannot
  break snapshot refresh.
- **`capabilities`** lists only currently available command names in
  `commands`, adds the `provider` object
  `{"name":"script","available":bool,"commands":[...],"maxCommands":16,"maxScripts":8,"maxResultBytes":32768}`,
  and adds `limits.max_provider_commands` (16),
  `limits.max_provider_scripts` (8) and `limits.max_provider_result_bytes`
  (32768). Existing fields and limits are unchanged.
- **`ready`** adds the additive `providerAvailable` boolean. Early
  `--agent-query` runs before module load, so it always reports unavailable;
  runtime query/file runs and live channels after load see the actual provider.
- **Absent provider / early query:** with no module loaded (the default build
  or an old module without the export), live author `script.load` returns
  `provider_unavailable`, `observe` returns `capability_denied` (`script.*`
  namespace denial), a live author dynamic `script.echo` returns
  `unknown_command`, `capabilities.provider.available` is
  `false`, the `commands` descriptor for `script.load` reports
  `provider:"script"` and `available:false`, and the provider limits are still
  reported. The session survives and state/shutdown behavior is unchanged.

### Trust and side-effect boundary

Provider scripts are operator-trusted code adjacent to native modules and are
**not sandboxed**. They inherit the shell APIs (scene switching, screenshots,
preset saves, state KV, console/logging, virtual input, etc.). Around each
invocation/global initialization the provider snapshots and restores the shell
failure counter, requested exit code and `maindata.loop` only after releasing/
aborting the provider context (running local destructors), with the watchdog
guard still active, so script/destructor/nested-hook `Quit`/`Fail`/assert/
`Yield`/exceptions cannot stop the process, poison the wrapper exit code or
leave the script `watchdogKilled`; other side effects remain possible and
scripts should be loaded only from operator-owned locations. Agent modes never
auto-save Settings; slice-5+ `gx_shell` also skips the automatic script-state
save on unload, while an older pre-slice-5 shell module may still auto-save
script state in its own unload (the host cannot prevent module-internal work).
An explicit `ScriptSaveState()` remains explicit. Module handles are never
`dlclose`d; the provider resets its script table on shutdown before scripting
unload/clear, and script-module hooks are removed before module discard.

## Commands

| Command | Runtime | Result |
| --- | --- | --- |
| `hello` | no | Protocol name/schema and engine identity: name, version, revision, build date, profile, license. |
| `capabilities` | no | Protocol metadata, effective `read_only`/`writable` plus active `capability` and `transport` (`cli-query`, `cli-command-file`, `stdio-jsonl`, `unix-socket`, `windows-pipe` or `none`), all transports available in this build (including the platform local name), event-stream flag, capability tier list, currently available command-name list, `provider` object (`name`, `available`, `commands`, `maxCommands`, `maxScripts`, `maxResultBytes`) and limits (`max_commands`, `max_output_bytes`, `max_line_bytes`, `max_requests_per_frame`, `max_clients`, `max_audit_entries`, `max_provider_commands`, `max_provider_scripts`, `max_provider_result_bytes`). |
| `commands` | no | Array of `{name, description, requiresRuntime, channelOnly, readOnly, requiredCapability, provider, available}` descriptors; static descriptors stay in catalog order and validated provider `script.<suffix>` descriptors are appended when the provider is available. |
| `scenes` | no | Array of `{index, name}` for every registered scene index. |
| `tools` | no | Array of static tool catalog entries: `{index, id, name, description, tier, available}`; `available` reflects `gX_Tools_ToolAvailable` (module-dependent Rail/Script entries are `false` until a loaded module provides `toolsDraw`, e.g. `gx_shell`). |
| `log_levels` | no | Array of `{name, level}` for every named log threshold. |
| `settings.schema` | no | Persisted settings field manifest: `{key, label, type, level, min, max, recommended, unit}`. |
| `state` | yes | Snapshot of scene index/name/loaded/switchResponse/pending, frame/time, target FPS, master volume, load commit, backend/audio flags, window/screen/render sizes, virtual-screen/filter flags, module-loaded and settings-dirty state. |
| `settings.values` | yes | Current effective settings values keyed by `settings.schema` keys (types match the schema: bool/i32/u32/f32). |
| `logs.recent` | yes | `{count, lines}` from the rolling bounded recent log history (`NOTICE` and above; the newest up to 16 lines, in chronological order). |
| `error.last` | yes | `{present, code, name, message, file, line}` from the structured last-error slot; `present:false` when empty. |
| `resources` | yes | Read-only resource-manager snapshot: `{defaultsLoadAsap, defaultsLoaded, defaultsReload, state, maxSlots, activeSlots, slots}` with active slot metadata and used entry names; absolute resource paths are never echoed (see below). |
| `editor.state` | yes | Read-only editor/tool snapshot: `{runtimeActive, activeEditor, hostOpen, hostActive, modal, sessionValid, escapeAvailable, flags}`; `activeEditor.index` is `-1` with empty `id`/`name` when no tool is active. |
| `modules` | yes | Read-only dynamic-module snapshot: `{loaded, max, toolsAvailable, providerAvailable, modules}`; entries carry basename `name`, load-order `index` and registered hook flags (see below). |
| `audit.recent` | no | `{capacity, count, entries}` from the bounded in-memory command audit ring (capacity 32, oldest-to-newest); each entry is `{seq, frame, client, transport, id, command, capability, readOnly, provider, ok, error}` with no args or error messages (see below). |
| `subscribe` | yes, channel-only | Enable structured log events for this channel/client with optional `args.level` string or integer (default `notice`); returns `{subscribed:true, level, levelNumber}`. |
| `unsubscribe` | yes, channel-only | Disable structured log events for this channel/client; returns `{subscribed:false}`. |
| `shutdown` | yes, channel-only | Request clean channel/loop exit; returns `{shutdown:true, frame}`. On the local transport it exits the loop, closes all clients and removes the owned endpoint. |
| `scene.switch` | yes, channel-only + `author` | Request a supported scene switch by `args.index` or `args.name`; returns `{requested:true, pending:true, index, name}`, or a no-op with `requested:false` and `alreadyActive`/`alreadyPending` for the current scene; a different pending switch returns `busy`. |
| `settings.set` | yes, channel-only + `author` | Set one manifest field by `args.key`/`args.value` with strict type/range checks (including clamped bus volumes `0..1`); marks dirty in memory and returns `{key, value, dirty:true}`; agent modes never auto-save on unload. |
| `script.load` | yes, channel-only + `author` + provider | Load an admitted AngelScript provider script from relative `args.path` under `GX_SCRIPT_DIR`/`resources/script` (`.as`, <=256 KiB, resolved path <256 bytes, canonical/symlink contained); compiles only with global initializers deferred and `main()` never run (globals initialize lazily on first invocation under the watchdog/state guard); returns `{loaded:true, path, alreadyLoaded, provider:"script"}`; duplicate canonical path of a valid existing script is idempotent; transactional hot reload keeps the previous valid module/commands on reject; requires the optional provider (`provider_unavailable` without it). |
| `script.<suffix>` (dynamic) | yes, channel-only + `author` + provider | Validated provider command backed by `AgentCmd_<suffix>`; forced author + channel-only policy; optional object `args` (<=8 KiB compact JSON, copied before call) is passed to the script and the strict-JSON result (raw and canonical serialized <=32 KiB) is returned; watchdog/timeouts cover nested hooks and restore shell state after context cleanup; available only while the `gx_shell` provider is loaded. |

"Runtime" commands need engine load state (settings, scene, maindata) and
therefore boot the backend like a normal headless audit run. Offline commands
never initialize a window or GPU.

### Read-only resource and editor queries (GX-I339)

`resources` and `editor.state` are read-only `observe` runtime queries. They
require no capability tier, live channel or script provider and do not
initialize defaults, mutate resources/tools or trigger persistence.

`resources` reports the current in-memory resource manager without adding
side effects:

- Top-level fields: `defaultsLoadAsap`, `defaultsLoaded`, `defaultsReload`,
  numeric `state`, `maxSlots` (`GX_RESOURCE_SLOT_COUNT`, 6), `activeSlots` and
  `slots`.
- `slots` contains only active slots, each with `index` (slot array index),
  `type` (numeric datatype), `typeName` (`gX_Datatypes_String`), `name`,
  `directory`, `blockSize`, `capacity` (`heap.max`), `allocated`
  (`heap.amount`), `used`, `stale` and `entries`.
- `entries` contains only used heap slots: `{index, fileName, fileName2,
  stale}`. `fileName`/`fileName2` are emitted as relative local paths when
  admitted; absolute, scheme, traversal or drive-qualified names fall back to
  the basename, and `<path>` if that basename is still not relative-local, so
  a resource snapshot never echoes an absolute path.
- One-shot `--agent-query`/`--agent-file` runs execute after `gX_Load` but
  before the main loop, so they report only slots loaded during load and
  usually still show `defaultsLoaded:false`. Live channels process requests
  after the first frame update, where default resources are loaded
  (`defaultsLoaded:true`). The query itself never calls the resource update.

`editor.state` reports:

- `runtimeActive` (`gX_Tools_RuntimeActive`), `activeEditor`
  (`{index, id, name}`; `index` is the `gX_Tools_ActiveEditorId` value, not a
  `tools` catalog index, and is `-1` with empty strings when none),
  `hostOpen`/`hostActive` (pure `gX_EditorHost_IsOpenState`/`ActiveState`
  values, which do not lazily initialize the host), `modal`
  (`{active, count, top}` from the bounded editor modal stack; `top` is the
  modal id, not its label), `sessionValid` (`gX_Tools_Session_Valid`) and
  `escapeAvailable` (`gX_Tools_EscapeAvailable`).
- `flags` with one boolean per runtime tool flag: `editor`, `theme`, `gfx`,
  `script`, `wavetable`, `synth`, `textwriter`, `physics`, `rail`,
  `background`, `sky`.

The static `tools` catalog adds an additive boolean `available` from
`gX_Tools_ToolAvailable`: module-dependent Rail and Script entries report
`false` until a loaded module provides `toolsDraw` (for example `gx_shell`);
other entries report `true`.

### Module snapshot (GX-I341)

`modules` is a read-only `observe` runtime query listing the active dynamic
module slots loaded during `gX_Load` (it defers in offline query mode and is
empty when no module is loaded). It calls no module callback and exposes no
module directory path:

- Top-level fields: `loaded` (active module count), `max` (`GX_MODULE_MAX`, 8),
  `toolsAvailable` (`gX_Module_ToolsAvailable`), `providerAvailable`
  (`gX_Module_GetAgentProvider` valid) and `modules`.
- `modules` entries are in module load order: `{index, name, update, draw,
  sceneEnter, sceneExit, shutdown, exitCode, markupClick, markupEnsure,
  toolsDraw, overlayOpen, overlayDraw, agentProvider}`. `index` is the
  0-based active-slot ordinal, `name` is the loaded path basename only, and
  each boolean reports whether the slot registered that callback (or, for
  `agentProvider`, a structurally valid optional agent provider declaration).

The module host exposes the same read-only metadata to dev/tooling code via
`gX_Module_InfoCount`, `gX_Module_InfoName` and `gX_Module_InfoFlags` (plus
`GX_MODULE_FLAG_*` bits), declared under `#ifndef GX_LEAN_RELEASE`; these are
pointer checks only and do not alter module ABI, host layout or the module
export list.

### Structured command audit (GX-I340)

The agent process keeps a bounded in-memory ring of `GX_AGENT_AUDIT_CAPACITY`
(32) structured command audit entries. `audit.recent` is an offline-capable,
read-only `observe` query returning `{capacity, count, entries}` in
oldest-to-newest order; `count` is the current ring occupancy and entries
carry monotonically increasing `seq` values. Each entry has:

- `seq`, `frame` (current `maindata.frameCount`, 0 before the loop), `client`
  (0 for `cli-query`, `cli-command-file` and `--agent-stdio`; 1-based local
  client slot `1..4` for `--agent-socket`).
- `transport` (`cli-query`, `cli-command-file`, `stdio-jsonl`,
  `unix-socket` or `windows-pipe`), `id` and `command` (bounded to the normal
  request lengths).
- `capability` (effective tier `observe`/`author` at execution),
  `readOnly` (true only for a recognized static read-only command; mutating
  static commands, dynamic script commands and unknown commands are false),
  `provider` (namespace owner: `script` for `script.load`, dynamic
  `script.<suffix>` commands and unresolved names in the `script.` namespace
  even when the provider is unavailable; `builtin` otherwise), `ok` and
  `error` (empty on success, else the stable error code).

A command is recorded after it reaches dispatch: static/dynamic commands,
channel-only `subscribe`/`unsubscribe`/`shutdown` (including `subscribe`
argument errors), and policy/runtime/provider failures returned by dispatch.
Request framing/schema validation failures that reject a request before
dispatch (invalid JSON, NUL/UTF-8, schema, parse-time batch errors, channel
args-shape rejection) are not audit entries. Args and error messages are never
stored or echoed; only the bounded identifiers, command name,
transport/classification fields and error code are kept. One-shot query/file
modes, stdio and local
transports share the same ring; for a batch, later commands observe earlier
entries, and a query does not include itself in its own result. A `shutdown`
command is recorded before the channel exits, so a later `audit.recent` on that
channel cannot observe its entry. The ring is reset only with process state and
is not persisted to disk.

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
- Mutating actions are the typed, channel-only `scene.switch` and
  `settings.set` commands and, when the optional `gx_shell` script provider is
  loaded, the channel-only `author` `script.load` / dynamic `script.<suffix>`
  commands; all require the explicit `author` startup capability and a live
  channel. Without a loaded provider there is no script execution surface.
  There is no filesystem-browsing, TCP/network protocol, daemon, credentials or
  arbitrary OS shell surface. Script execution is operator-trusted code
  adjacent to native modules and is not sandboxed (see the script provider
  section above). On the local transport, endpoint access controls (a parent
  directory owned by the effective uid and not group-/world-writable on POSIX,
  or the owner-only pipe DACL on Windows) are the local authentication
  boundary; there is no optional loopback token in this slice. Agent modes do
  not persist Settings or trigger the automatic script-state save on unload for
  slice-5+ `gx_shell` (an older pre-slice-5 shell module may still auto-save
  script state in its own unload; the host cannot prevent module-internal
  work); an explicit script `ScriptSaveState()` remains explicit.
- Requests must be valid UTF-8 and strict JSON; all request strings/keys reject
  raw NUL bytes, NUL-decoding escapes and unpaired UTF-16 surrogate escapes
  (valid pairs decode to UTF-8), object keys with embedded NUL are rejected
  before insertion, and the host recursively validates every parsed request
  line/command file and nested provider args (byte length == `strlen`, valid
  UTF-8, no unpaired surrogates; valid pairs and literal escaped backslashes
  pass). Explicit JSON `null` is not treated as an omitted field, and every
  channel request validates `args` as an object (if present) before dispatch.
  Outgoing agent strings are sanitized so JSONL stays valid UTF-8. Provider
  args/results cross the module boundary as UTF-8 C strings and are serialized/
  validated/parsed on the exe side with the shared JSON layer; provider results
  must be strict UTF-8, NUL-free, recursively valid and parse to a non-null JSON
  value, with both raw bytes and canonical serialized JSON within 32 KiB.
  Error details and logs apply the bounded out-of-place path scrubber described
  above; provider load/reload/watcher logs emit basenames or generic text rather
  than canonical absolute paths on agent log subscriptions.
- JSON construction uses the shared marshal layer and stable field names;
  output is UTF-8 JSONL with one object per command/event.
- Runtime queries/channels, the local socket/named-pipe transport and the
  optional `gx_shell` script provider are development tooling only and remain
  compiled out of `GX_LEAN_RELEASE`; default builds compile no scripting or
  provider code.

## Slices 1–5 and follow-ups (GX-I339, GX-I340, GX-I341)

Slices 1–5 are implemented. Slice 5 adds the optional `gx_shell` AngelScript
script provider (`script.load` plus dynamic `script.<suffix>` commands), still
local, opt-in and compiled out of default/Lean builds; its audit hardening
covers fail-closed provider selection/snapshot identity, compile-only global
deferral and quarantine, unique module names, transactional reload/hook removal,
strict JSON and canonical result caps, path containment and host-path
redaction. GX-I339 adds the read-only `resources` and `editor.state` observe
queries and the additive `tools[].available` field; GX-I340 adds the bounded
in-memory structured command audit ring and `audit.recent` query; GX-I341 adds
the read-only `modules` snapshot and dev-only module-info accessors. They
change no capability, provider, gate, default or persistence rule. Network/TCP
transports, daemons, credentials and arbitrary OS shell surfaces remain out of
scope.
