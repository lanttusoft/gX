# gX and the C ABI

<!-- //ai: research note; source compatibility is not a stable binary ABI promise. -->

Status: **research note**. gX is a C99 engine with a C-facing API, but it does
not currently promise a stable binary ABI for the whole engine. This note
separates source compatibility, compiler ABI and the one explicit binary
contract (dynamic modules).

## What is true today

- **Source-level C API.** Public headers are C99 and use the aliases in
  `src/common/types/primary.h`: `gX_I8` is `char`, `gX_I16`..`gX_I64` are
  `int16_t`..`int64_t`, `gX_U*` are the unsigned counterparts, `gX_F32/F64`
  are `float/double`, and `gX_I1` is `_Bool`. `_Static_assert`s pin the sizes
  and the bool identity.
- **C++ consumers.** Headers wrap declarations in `extern "C"` where needed.
  C++ is used internally by the tools/ImGui layer; those headers are not a C
  ABI and must not be treated as one.
- **Module ABI.** `GX_MODULE_ABI_VERSION` plus
  `modules/module_exports.txt` is the one explicit binary contract:
  append-only within an ABI major, verified by `scripts/module_exports.py`,
  with a host handshake and a Windows import library. See
  [`dynamic_modules.md`](dynamic_modules.md).
- **No whole-engine binary ABI.** Public structs are passed by value and
  contain pointers, arrays, enums and function pointers. Headers also use
  static inline helpers and macros. Layout and symbol visibility can change
  between releases, compilers and platforms.

## Why “gX types” are not a separate ABI

The `gX_*` names are source aliases, not opaque wrapper types. On a given
target they have the same representation as their underlying C types. The real
ABI questions are:

- `_Bool` versus C++ `bool` and the calling convention for one-byte returns;
- enum size (default `int`; do not build with `-fshort-enums`);
- struct padding/alignment and arrays embedded by value;
- `long`/`size_t`/pointer width differences between Linux and MinGW;
- symbol visibility and C++ name mangling at the boundary;
- ownership and lifetime of pointers, callbacks and heap allocations;
- global state (`maindata`, settings, registries) and reentrancy.

## Candidate audit

A future `abi-check` should be read-only and platform-specific:

1. Compile a small C consumer and a C++ consumer against the public headers
   with GCC and Clang; assert type sizes/alignments and selected struct offsets.
2. Inspect the exported symbol set with `nm`/`readelf`; internal symbols
   should not leak into a promised list.
3. Compare two builds with `abidiff`/`abi-compliance-checker` where available.
4. Check the MinGW PE side separately (import library, calling convention,
   `_Bool`/enum layout).
5. Keep the module export list as its own gate; do not conflate it with a
   whole-engine ABI.

## If a stable binary ABI is wanted

Create a **narrow C ABI shim**, not a promise over every header:

- opaque handles or structs with `size`/`version` fields;
- fixed-width integer and float types only;
- explicit ownership and error codes;
- no ImGui/C++ headers, no macros that expand implementation details;
- a shared library with a controlled export list and a version script;
- C and C++ consumer tests plus an ABI-diff gate.

Until then: source-level C compatibility is the contract; binary compatibility
is limited to the dynamic-module ABI. A future stable shim is speculative and
would need its own scope decision.

## Related

- [`dynamic_modules.md`](dynamic_modules.md) — the existing explicit ABI.
- [`engine_library.md`](engine_library.md) — engine-core boundary.
- [`kernel.md`](kernel.md) — tier and dependency boundaries.
- [`tiers.md`](tiers.md) — L0–L3 substitution model.
