<!-- [ai: idea=GX-I338] gX agent communication protocol slice 1: headless read-only queries and command-file runner. -->
# gX agent protocol (slice 1)

A small, harness-neutral JSON data/control boundary for tools and agents to
query gX. Slice 1 is **read-only, headless and local**: it covers an offline
capability/state query surface, a command-file runner and structured JSONL
responses. It does not start a network server, load scripts or expose
mutating actions.

Status: development/tooling feature. The implementation is compiled out of
`GX_LEAN_RELEASE` (`GX_LEAN_RELEASE` builds keep no agent code or payload) and
does not depend on AngelScript or the optional `gx_shell` module.

## CLI

```bash
# one read-only query (offline queries exit before any window/GPU work)
./build/gX_build --agent-query hello --agent-out /tmp/hello.jsonl

# runtime query: boots the engine normally (same display/backend requirements
# as a headless audit), executes after load and exits without a render loop
DISPLAY=:1 GX_AUDIT_WINDOW=hidden GX_NO_SETTINGS_SAVE=1 \
  ./build/gX_build --gfx --agent-query state --agent-out /tmp/state.jsonl

# batch command file
./build/gX_build --agent-file commands.json --agent-out responses.jsonl --logLevel none
```

Flags (development builds only):

| Flag | Meaning |
| --- | --- |
| `--agent-query <name>` | Run one query. Offline queries run before boot; runtime queries defer until after `gX_Load`. |
| `--agent-file <path>` | Run a schema-1 JSON command batch. If any command needs runtime state, the whole batch runs after `gX_Load` in input order. |
| `--agent-out <path>` | Write JSONL responses atomically to `path`. Without it, responses go to stdout (normal engine logs may share stdout; use `--agent-out` or `--logLevel none`). |

`--agent-query` and `--agent-file` are mutually exclusive. Agent mode cannot
be combined with `--test-only` or shader-dump modes. Engine logs still go to
their normal sinks; the command file is not echoed into the log.

Exit code is `0` when every command succeeded and the response was written,
`1` when a command failed, input was invalid or output could not be written.
A failed command still writes its structured error response.

## Request batch schema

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
  form uses `query`).
- `command` is a required non-empty string from the command table.
- `args` is optional and must be an object if present; slice 1 commands do not
  require arguments.

Limits: at most 64 commands per batch and 8 MiB of response output.

## Response envelope

Responses are newline-delimited JSON objects, one line per command:

```json
{"schema":1,"id":"hello","command":"hello","ok":true,"result":{"protocol":"gX-agent","schema":1,"engine":{"name":"gX","version":"0.46.0 beta","revision":"…","build_date":"…","profile":"default","license":"GPL-3.0-or-later"}}}
{"schema":1,"id":"bad","command":"bogus","ok":false,"error":{"code":"unknown_command","message":"unknown command 'bogus'"}}
```

Every response has `schema`, `id` and `command`, plus either `ok:true` with
`result`, or `ok:false` with an `error` object containing a stable `code` and
a human-readable `message`.

Stable error codes: `invalid_file`, `invalid_json`, `invalid_schema`,
`invalid_command`, `invalid_argument`, `unknown_command`, `runtime_unavailable`,
`internal_error`. File-level failures before a batch can be parsed use
`id:"batch"` and `command:"agent.file"`.

## Commands

| Command | Runtime | Result |
| --- | --- | --- |
| `hello` | no | Protocol name/schema and engine identity: name, version, revision, build date, profile, license. |
| `capabilities` | no | Protocol metadata, read-only/transports, command-name list and limits. |
| `commands` | no | Array of `{name, description, requiresRuntime, readOnly}` descriptors. |
| `scenes` | no | Array of `{index, name}` for every registered scene index. |
| `tools` | no | Array of static tool catalog entries: `{index, id, name, description, tier}`. |
| `log_levels` | no | Array of `{name, level}` for every named log threshold. |
| `settings.schema` | no | Persisted settings field manifest: `{key, label, type, level, min, max, recommended, unit}`. |
| `state` | yes | Snapshot of scene index/name/loaded/switching, frame/time, target FPS, master volume, load commit, backend/audio flags, window/screen/render sizes, virtual-screen/filter flags, module-loaded and settings-dirty state. |
| `settings.values` | yes | Current effective settings values keyed by `settings.schema` keys (types match the schema: bool/i32/u32/f32). |
| `logs.recent` | yes | `{count, lines}` from the bounded recent log history (`NOTICE` and above; up to 16 lines). |
| `error.last` | yes | `{present, code, name, message, file, line}` from the structured last-error slot; `present:false` when empty. |

"Runtime" commands need engine load state (settings, scene, maindata) and
therefore boot the backend like a normal headless audit run. Offline commands
never initialize a window or GPU.

## Output and safety

- Response files are written through `gX_Platform_WriteFileAtomic` (temporary
  sibling then replace) so an agent never reads a partial response.
- No mutation, script execution, shell, filesystem listing or network surface
  exists in slice 1: every command is a fixed, read-only query.
- JSON construction uses the shared marshal layer and stable field names;
  output is UTF-8 JSONL with one object per command.
- Runtime queries are development tooling only and remain compiled out of
  `GX_LEAN_RELEASE`.

## Intended follow-up slices

1. stdio runtime channel (`--agent-stdin` or equivalent) with the same
   envelope, event subscription and bounded command queue;
2. typed mutation/action commands with explicit capability tiers;
3. local socket/named-pipe transport, optional loopback token only if needed;
4. optional AngelScript `script.load`/command providers through `gx_shell`.
