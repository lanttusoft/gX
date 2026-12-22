# gX — agent guide

<!-- //ai: agent-drafted; maintainer review follows docs/ai_policy.md. -->

This is the entry point for AI coding agents working on gX. It is
harness-neutral: Codex, Claude Code, OpenCode and plain scripts read the same
contract. Read [`docs/ai_policy.md`](docs/ai_policy.md) and
[`CONTRIBUTING.md`](CONTRIBUTING.md) first; this file adds the practical
workflow.

<!-- [ai: idea=GX-I270] short precedence and build-free agent loop contract. -->
## Agent quick contract

Use this table to resolve common precedence questions; the linked contracts
remain authoritative, and ask/review when a change needs human judgment.

| Topic | Precedence / default |
|---|---|
| Build language vs style | Build is GNU11 C (C++11 for tools); write C99/POSIX-style code with gX aliases (`cmake/CompilerFlags.cmake`, `docs/static_analysis.md`). |
| Raw types and bool | New engine code uses gX aliases and no `stdbool.h`; existing raw declarations in the type-audit baseline are legacy, not permission to add more. |
| Braces and comments | New code uses Allman braces and no comments inside function bodies; legacy exceptions in existing files are not a template. |
| Structs | New engine structs start with `name[128]`/`description[256]` where required; ABI, serialization and third-party layouts keep their documented shape — never change a layout blindly. |
| AI markers vs fields | Mark AI-authored changes (`//[ai: ...]`, `#[ai: ...]`, `<!-- [ai: ...] -->`); legacy `//ai:`/`//opencode:` stay accepted. Fields are optional; the marker is not, and report-only marker audit rules do not waive it. |
| Script headers | Python/shell files carry GPL-3.0-or-later SPDX and copyright; follow existing year/owner wording and do not invent owners. |
| Human review / licensing | AI output is a draft; humans own scope, architecture, licenses, visual direction and merge/publish/release decisions. Every committed asset needs provenance. |

### Working loops (build-free first)

- **Plan first:** `make plan-changed BASE=<ref> TIER=quick` (or
  `python3 scripts/gates.py plan --files ...`) previews affected gates without
  building; `PLAN_JSON=1`/`--json` includes resolved base/head, paths,
  untracked policy, selected count and required capabilities.
- **Preview local capabilities:** `make env-preview` reports capability probes
  and local PASS/SKIP/BLOCKED gate semantics; it is report-only and never
  installs tools.
- **Get stage advice:** `make verify-advice STAGE=commit BASE=<ref>` prints the
  recommended verification ladder step, selected gates, commands and cautions
  from the current diff (report-only; modeled on `lean-bump-advice`).
- **Look up paired updates:** `make change-impact PATHS=src/renderer/gfx/schema.c`
  (or `BASE=origin/main`) prints advisory producer/generated-output,
  focused-test, gate/capability/profile and paired-update metadata from
  `change_impact.toml`; it never runs commands or replaces the gate planner.
- **Find aliases, hooks and fixtures:** `make code-lookup LOOKUP_QUERY=bloom`
  (or `LOOKUP_HOOK=GX_T_SSR_MARCH_TRACE`, `LOOKUP_PATH=schema.c`) searches the
  generated gate/script/Make-target/tool/plan, hook and fixture indexes; it is
  report-only and `gates.toml`/`plans.toml` stay authoritative.
- `make check-changed` runs the full `check-cpu` lane before planning and is
  developer-only partial evidence; use `plan-changed` before paying that cost.
- **Verification ladder:** plan/preview → `./build.sh` +
  `./build/gX_build --test-only` → focused gate(s) → `make check-fast`
  (integration, historically ~12–16 min, display-heavy) → `make check`
  (admission; needs sibling `../proofs`; 32-gate plan) → `make check-all`
  (full 212-gate release evidence). Contribution minimum is build + unit +
  focused gate; admission is separate. `SKIP`, cache hits and retries are not
  fresh PASS claims; report exactly what ran.
- **Read-only work** does not edit or run heavy gates. Before editing, follow
  the worktree/bus rules below; on handoff record notes and release claims.
  Never remove/prune worktrees, branches or unknown files without approval.

## What this repository is

- gX is a raylib-only game engine built as GNU11 C (C++11 for tools) in a
  C99/POSIX style, licensed GPL-3.0-or-later. It is a public beta: engine
  core, demo scenes and engine-native tooling.
- It is not a game, an asset library or a modeller/paint application. New
  feature work stays inside the engine and tooling scope
  ([`docs/tooling_scope.md`](docs/tooling_scope.md)).
- The renderer, editor and gates are the product surface. A change that only
  looks right in a screenshot is not done until its gate is green.
- `gameX`/`game3`/`game2` mentions in source comments and the teletext page
  are intentional lineage/easter eggs. They carry no private assets or paths;
  do not scrub them as a privacy cleanup.

## Build and verify

```bash
make plan-changed BASE=origin/main TIER=quick  # build-free affected-gate preview
make env-preview                 # build-free local capability/skip preview
./build.sh                       # Debug build (build/gX_build)
./build/gX_build --test-only     # unit tests, no window
make check-fast                  # fast admission (build + focused gates)
make check-changed BASE=HEAD     # developer-only affected-feature lane (partial)
make check                       # admission CI: build, tests, 32-gate admission plan
make check-all                   # full evidence: CPU lane + 212-gate release plan
make gates-check                 # gate matrix manifest consistency
make version-check               # version format/consistency
```

- `make check` is the admission gate for a change; `make check-fast` is the
  useful inner loop. The full gate includes the Lean proof audit, which
  expects the public `gx-proofs` repo as a sibling `../proofs` checkout at the
  tag recorded in `proofs.lock.json`. Without it, use `check-fast` plus the
  focused gates.
- Run the focused gate for the surface you touched (each script documents its
  own contract; the matrix is `gates.toml`).
- Local gates are authoritative. GitHub Actions is intentionally disabled;
  do not enable it or add workflows as part of a change.
- `make compiler-check` probes compiler warning flags and C11 features and
  asserts the alias sizes plus the `gX_I1` bool identity; `make check` runs
  it. `make type-audit-check` and `make lint-check` are tooling-tier static
  analysis (libclang AST audit / clang-tidy diff); see
  `docs/static_analysis.md`.
- Release hardening: `make secret-scan` and `make sbom-check` run inside
  `make check`/`check-fast`; `make reproducible-check` rebuilds the Release
  from two clean archives and compares bytes, and `make release-archive-check`
  verifies the deterministic source archive. See
  `docs/release_hardening.md`.
- If a gate fails, fix the cause. A known cold-start flake may be retried once
  and recorded as a retry, never hidden.

<!-- [ai: idea=GX-I269] source registration, editor setup and feature lookup pointers. -->
## Repository map

- `src/` — engine (renderer, RHI, tools, GUI, scene, audio, math)
- `resources/` — shaders, demo assets, editor presets; every new resource
  needs a provenance entry
- `docs/` — contracts; start at [`docs/README.md`](docs/README.md), and use
  [`docs/feature_owner_index.md`](docs/feature_owner_index.md) when you know a
  feature name but not its files or focused gates
- `scripts/` — gates, audits and evidence tools
- `../proofs/` — optional sibling Lean proof checkout (`make proofs`); the
  pinned corpus is external, see [`docs/lean_proofs.md`](docs/lean_proofs.md)

Source registration is in the root [`CMakeLists.txt`](CMakeLists.txt)
(`GX_SOURCES` and its conditional additions);
[`src/CMakeLists.txt`](src/CMakeLists.txt) is a partial legacy list not
consumed by the root build and should not be edited for new translation units.
For editor navigation, use the `lint` CMake preset or export
`compile_commands.json` as described in
[`docs/static_analysis.md`](docs/static_analysis.md); `.clangd` points at
`build/lint`.

## Code conventions

- C99/POSIX-style C compiled as GNU11 (C++11 for tools). Use gX types
  (`gX_I8`..`gX_I64`, `gX_F32`, `gX_I0`, `gX_I1`); do not add `stdbool.h` or
  raw `int` outside wrappers and the backend.
- Variables are `pascalCase`; functions are `gX_Struct_SubStruct_Method()`.
  Allman braces. No comments inside function bodies. Include guards on
  headers. Structs start with `name[128]` and `description[256]`.
- Public `gX_*` families need an entry in
  [`docs/api_reference.md`](docs/api_reference.md); new enums need their
  `String()` implementation.
- gxmath is row-major. Upload matrices with the transpose flag the renderer
  expects; never mix in raylib `MatrixMultiply` on gxmath data. Read
  [`docs/porting.md`](docs/porting.md) before touching transforms.
- GPU skinning, texture-unit and cubemap-face conventions have hard limits
  documented there and in [`docs/architecture.md`](docs/architecture.md).
  Check them before changing renderer state.

## AI attribution and review

- Mark AI-authored changes with `//[ai: ...]` above the affected code
  (`#[ai: ...]` in shell/Makefile, `<!-- [ai: ...] -->` in Markdown). Legacy
  `//ai:` / `//opencode:` markers remain accepted. One marker per logical
  change is enough; do not decorate every line. The optional `key=value`
  fields, placement and audit rules are in
  [`docs/comment_attribution.md`](docs/comment_attribution.md).
- AI output is a draft until a human reviews it. The author of record owns
  the change, its license and its claims.
- Do not add AI-generated assets without a `license/provenance.json` entry
  (`"origin": "ai-generated"`) and the review described in
  [`docs/ai_policy.md`](docs/ai_policy.md).

## Contribution rules

- GPL-3.0-or-later only. Submit only code and assets you can license.
- No third-party code without a compatible license and a
  `license/NOTICE.md` attribution.
- No private or unrelated material: no credentials, personal data, private
  paths, proprietary assets or content from other projects.
- Keep diffs scoped. Do not mix a fix, a refactor and a feature in one
  change; do not reformat untouched code.
- Do not commit build output, user settings, editor layouts, shader binary
  caches or screenshots unless the change is specifically their gate
  evidence.

## Agent workflow

<!-- //ai: durable proposal/outcome memory across sessions and harnesses. -->
Before proposing features or follow-up work, search
[`docs/ideas.md`](docs/ideas.md) and its linked subsystem backlogs. Reuse the
existing idea ID and record substantial new ideas, decisions and outcomes
there. Keep deferred/declined reasons; do not reopen them merely because a
session is new. A ledger entry is not authorization to implement it.

<!-- //ai: shared worktree/branch memory; observation is not cleanup permission. -->
Follow [`docs/worktree_tracking.md`](docs/worktree_tracking.md) when creating,
switching, handing off or finishing a workstream. Refresh the shared local
inventory and record purpose, related idea IDs, verification and disposition
in its notes. Include branches without worktrees. Unknown work stays unreviewed;
never remove/prune worktrees or delete branches without explicit approval.

1. Read this file, [`docs/README.md`](docs/README.md) and the contract for the
   surface you will touch.
2. Make the smallest change that satisfies the contract, on a branch.
3. Build, run `--test-only`, then `make check-fast` and the focused gate.
4. Update the API reference, docs and provenance when the change adds a
   public surface or a resource.
5. Report the exact commands and results. Do not claim a gate you did not
   run, and do not describe a beta as certified or release-grade.
6. Leave tags, releases and publishing to the maintainer.
7. When delegating to a GPT-family model, use the OpenAI provider
   (`openai/gpt-*`), not a reseller or aggregator. For GPT-6.2 Sol audits,
   the exact model ID is `openai/gpt-6.2-sol` (append the requested reasoning
   variant, such as `#xhigh`); do not substitute a suffixed catalog variant or
   another provider.

<!-- //ai: advisory parallel-session coordination; never a hard lock or cleanup approval. -->
## Parallel sessions and the local agent bus

Another session may be editing a different worktree of the same repository at
the same time. Before touching files:

- run `git status` and `python3 scripts/agent_bus.py list`;
- read [`docs/agent_coordination.md`](docs/agent_coordination.md);
- treat unknown modified, untracked or ignored files as another session's
  work — never `git add -A`, commit, delete, clean or reformat them without
  explicit approval;
- post intent and claim the paths you will edit, then release when done;
- use unique scratch paths and coordinate GPU/display-heavy gates.

The bus is advisory, lives under the Git common dir (or `GX_AGENT_BUS`), and is
not a lock, sandbox or cleanup authorization. Subagents receive the bus root
and session ID from the parent. The durable record remains
[`docs/worktree_tracking.md`](docs/worktree_tracking.md).

<!-- [ai: idea=GX-I269] feature owner index entry point. -->
## Where to start

- [`docs/feature_owner_index.md`](docs/feature_owner_index.md) — curated feature-to-code/docs/resource/test/gate lookup
- [`docs/architecture.md`](docs/architecture.md) — entry points and system layout
- [`docs/porting.md`](docs/porting.md) — matrix/renderer traps
- [`docs/api_reference.md`](docs/api_reference.md) — public API index
- [`docs/ideas.md`](docs/ideas.md) — ideas, decisions, remaining work and revisit conditions
- [`docs/worktree_tracking.md`](docs/worktree_tracking.md) — shared branch/worktree inventory and cleanup review
- [`docs/agent_coordination.md`](docs/agent_coordination.md) — advisory cross-session bus and parallel-write rules
- [`gates.toml`](gates.toml) — the audit matrix
- [`docs/ai_policy.md`](docs/ai_policy.md) — AI contribution policy
- [`AI_CONTRIBUTING.md`](AI_CONTRIBUTING.md) — the short reviewer checklist
