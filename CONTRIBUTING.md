# Contributing to gX

gX is a public beta. Bug reports and small, focused fixes are welcome. For a
larger feature, renderer change, or refactor, open an issue first so the engine
contract and audit surface can be agreed before code lands.

## Build and test

```bash
./build.sh
./build/gX_build --test-only
make check-fast
```

Run the specific renderer, scene, or feature gate touched by a change. The full
release audit matrix is part of the release process; a contribution should at
minimum build, pass the unit tests, and pass its own focused gate.

<!-- [ai: idea=GX-I269] source registration and feature lookup pointers. -->
New C/C++ translation units are registered in the root `CMakeLists.txt`
(`GX_SOURCES` and its conditional profile additions). `src/CMakeLists.txt` is
a partial legacy list not consumed by the root build; do not add new files
there. For feature-to-owner/docs/test/gate lookup and where to add tests, see
[`docs/feature_owner_index.md`](docs/feature_owner_index.md) and
[`docs/architecture.md`](docs/architecture.md). For clangd/compile-database
setup, see [`docs/static_analysis.md`](docs/static_analysis.md) and `.clangd`.

<!-- //ai: refactor budget; avoids treating every audit finding as a rewrite. -->
## Refactor budget

Refactoring is a capital expense, not routine maintenance. Fix locally unless
the failure keeps moving.

A structural refactor is justified when at least one of these holds:

- the same bug class recurs across consumers or ownership boundaries after
  local fixes;
- a required feature is blocked by the current structure;
- the gates cannot distinguish correct from broken behavior;
- an ownership or state decision is duplicated and every fix adds another
  exception.

When refactoring:

- define the target invariant before slicing — one owner, one decision, one
  transaction;
- keep behavior-preserving gates and exact baselines; preserve public API,
  ABI, preset/save formats and settled limits;
- do one deep refactor per subsystem at a time, not a sequence of shape
  changes; freeze the scope and stop if it pulls in unrelated systems;
- record the decision and its revisit trigger in [`docs/ideas.md`](docs/ideas.md).

High but stable debt is acceptable for the beta when the contract is met,
failures are bounded, and the limitation is gated or documented. Do not bundle
unrelated subsystems into one refactor.

## Code style

- C99/POSIX-style C compiled as GNU11 (C++11 for tools), with gX custom types
  (`gX_I8`..`gX_I64`, `gX_F32`, `gX_I0`, `gX_I1`); do not add `stdbool.h` or
  raw `int` outside wrappers and the backend.
- Variables are `pascalCase`; functions follow `gX_Struct_SubStruct_Method()`.
- Allman braces. Keep comments outside function bodies.
- New public `gX_*` families need an entry in `docs/api_reference.md`; new
  enums need their `String()` implementation.
- AI-assisted contributions are welcome and follow the same review and
  gates. Mark them with `//[ai: ...]` above the affected code (`#[ai: ...]` in
  shell/Makefile, `<!-- [ai: ...] -->` in Markdown); legacy `//ai:` /
  `//opencode:` aliases are also accepted. The marker is mandatory; optional
  fields are earned, not required (see
  [`docs/comment_attribution.md`](docs/comment_attribution.md)). Read
  [`AI_CONTRIBUTING.md`](AI_CONTRIBUTING.md) and the
  [AI policy](docs/ai_policy.md). Use `make plan-changed` and
  `make env-preview` for build-free planning/preflight; they are not gate
  evidence.

<!-- //ai: public agent entry points; see docs/ai_policy.md. -->
## Working with agents

Coding agents are welcome. [`AGENTS.md`](AGENTS.md) is the harness-neutral
agent guide: build/verify commands, conventions, the marker rules, the
evidence to report, and the limits of autonomous changes. The short
reviewer checklist is [`AI_CONTRIBUTING.md`](AI_CONTRIBUTING.md).

## Licensing, provenance, and scope

- gX is GPL-3.0-or-later. By submitting a contribution you confirm that you can license it
  under GPL-3.0-or-later and that it contains no incompatible third-party code.
- Do not add gameX assets, story content, private scenes, screenshots, or
  proprietary material. This repository is the engine-only beta.
- Every new model, texture, font, audio file, or other resource needs a
  `license/provenance.json` entry and a compatible license.
- Do not copy tutorial or third-party code without a clear license and an
  attribution entry in `license/NOTICE.md`.
- To raise a license, provenance, attribution or trademark concern, follow
  [`LEGAL.md`](LEGAL.md). Do not post disputed material publicly.

## Security and conduct

Do not open a public issue for a suspected vulnerability; use the repository's
private security reporting channel described in `SECURITY.md`.

Participation is covered by `CODE_OF_CONDUCT.md`. Keep reports reproducible and
free of credentials, personal data, and unrelated private files.
