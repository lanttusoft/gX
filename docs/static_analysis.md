# Static analysis and type gates

gX layers three checks so a type mistake is caught by the cheapest tool that
can see it:

| Layer | Tool | Gate | Dependency |
| --- | --- | --- | --- |
| Compiler capability + alias contract | CMake probes, GCC/Clang warnings, `_Static_assert` | `make compiler-check` (inside `make check`) | configured build |
| AST type audit | `scripts/type_audit.py` (libclang) | `make type-audit-check` (tooling tier) | `python3-clang` |
| Lint gate | `scripts/lint_check.py` (clang-tidy diff) | `make lint-check` (tooling tier) | `clang-tidy` + `clang-tidy-diff.py` |

## Compiler capability probes

`cmake/CompilerFeatures.cmake` checks the compiler instead of assuming it:

- warning flags are probed and only then enabled:
  `-Werror=bool-compare`, `-Werror=bool-operation`,
  `-Werror=pointer-to-int-cast`, `-Werror=int-to-pointer-cast`, and
  Clang's `-Werror=tautological-constant-out-of-range-compare`;
- quality warnings are probed and enabled on gX targets only (vendored code
  keeps its own warning budget): `-Wimplicit-fallthrough`, `-Wformat=2`,
  `-Wundef`, `-Wvla`, `-Wpointer-arith`, `-Wwrite-strings`,
  `-Wold-style-definition`, plus GCC's `-Wduplicated-cond` and
  `-Wlogical-op`, with matching `-Werror=` forms; null-deref coverage stays
  in the clang-analyzer lint gate (GCC's optimizer oracle is too noisy here);
- attribute/builtin support is probed (`format`, `visibility`, `noinline`,
  `aligned`, `popcount`, `return_address`), as are `_Noreturn`, `_Alignas`
  and `__has_include`;
- sanitizer (`address`, `undefined`), coverage, LTO, stack-protector and
  `-fno-common` support are recorded; `-fno-common` is enabled by default;
- C11 features are probed (`_Static_assert`, `_Thread_local`, `_Generic`,
  `<stdatomic.h>`, `__atomic`, `__builtin_expect`);
- the results are written to `build/generated/compiler_features.txt`;
- `src/common/types/primary.h` asserts the alias sizes and that `gX_I1` is
  `_Bool`, so an ABI or typedef change fails to compile.

`make compiler-check` fails when the compiler is unsupported, a required
capability or quality warning is missing, the gX target flags do not carry the
required errors, or the alias probe fails. It also compiles a small
`primary.h` probe with `CC` so the check is independent of the configured
build. Optional capabilities (sanitizers, LTO, coverage, stack protector) are
printed but not required; they are available for opt-in build configurations.

## AST type audit

`scripts/type_audit.py` uses the compile database
(`build/lint/compile_commands.json`) and libclang's typed AST. It catches what
the compiler does not:

- `gX_I1`/`bool` initialized or assigned a sentinel (`gX_I1 flag = -1`);
- `gX_I1` counters, compound assignments and out-of-range comparisons;
- `gX_I1` functions returning `-1`/other non-boolean values;
- `gX_I1` casts of negative literals;
- `stdbool.h` outside `src/common/types*`;
- raw host-type declarations growing in engine core.

Raw types are ratcheted by `scripts/fixtures/type_audit_baseline.json`
(generated from the release tree). Existing files are grandfathered; a new
file or a higher count fails. Regenerate deliberately with:

```bash
python3 scripts/type_audit.py --update-baseline
```

The default scope is the source changes since the latest tag, so a release
tree is clean by construction. `--all` scans every database entry (slow,
manual use).

## Symbol census

<!-- //ai: GX-I069 lexical symbol census; inventory, not a type gate. -->
`scripts/symbol_census.py` is the lexical inventory sibling of the AST audit.
It counts file-scope enums/enumerators, macros (object/function/include guard),
function declarations/definitions, typedefs/types, globals/statics/externs and
AI markers, and emits deterministic JSON/Markdown. It is not a compiler and
does not replace libclang.

```bash
python3 scripts/symbol_census.py --format both --out-dir /tmp/opencode/symbol_census
python3 scripts/symbol_census.py --diff HEAD~1
python3 scripts/symbol_census.py --check --baseline scripts/fixtures/symbol_census_baseline.json
```

The baseline stores totals, per-subsystem totals and public `gX_*` header
candidates; per-file counts stay in the generated report. `symbol-census-check`
fails on parse errors or a removed/renamed public API candidate, and reports
ordinary count changes without treating them as regressions. Regenerate the
baseline deliberately:

```bash
make symbol-census-update-baseline
```

The lexical tier counts every preprocessor branch and does not expand macros.
The libclang declaration/definition tier and the GX-I068 hierarchy merge remain
later slices.

## API definition coverage

<!-- [ai: idea=GX-I269] declared-vs-defined API audit spans executable and engine-core objects. -->
`make api-definition-check` compares public `gX_*` header declarations with
normal-build object definitions across both `build/CMakeFiles/gX_build.dir`
and `build/CMakeFiles/gx_engine_core.dir`, demangling C++ symbols so
C++-linkage helpers count as definitions. See
[`api_reference.md`](api_reference.md) for the command, the unchanged
65-entry known-missing baseline and `--strict` behavior.
`scripts/test_api_definition_check.py` is registered in the CPU test manifest.

## Lint gate

`scripts/lint_check.py` runs `clang-tidy` over the diff against the latest
tag. The check set is deliberately narrow: the clang static analyzer
(`core`, `deadcode`, `unix`) plus high-signal bugprone checks
(`signed-char-misuse`, `misplaced-widening-cast`, `sizeof-expression`,
`suspicious-memset-usage`, `incorrect-roundings`, `too-small-loop-variable`,
`narrowing-conversions`) and a few `misc`/`portability` checks. Only changed
lines are graded; the compile database is configured automatically in
`build/lint` when missing.

Manual use:

```bash
make lint-check                 # gate
python3 scripts/lint_check.py --all --advisory
```

## Compiler hardening and Clang

<!-- [ai: idea=GX-I267] hardening-check uses RelWithDebInfo to run the real unit suite. -->
Two opt-in build lanes keep the default Debug/Release path unchanged:

```bash
make hardening-check   # RelWithDebInfo + GX_HARDEN=ON, ELF checks and real unit tests
make clang-check       # Clang build, compiler-feature check and --test-only
```

`GX_HARDEN=ON` adds, when the compiler supports each flag:

- `-fstack-protector-strong`, `-fstack-clash-protection`;
- `-D_FORTIFY_SOURCE=2` in optimized builds;
- `-fPIE` plus `-pie`, full RELRO (`-z relro -z now`) and non-exec stack;
- `-Wformat-security`/`-Werror=format-security`;
- `-fcf-protection=full` on supported x86 targets;
- MinGW PE `--dynamicbase`, `--nxcompat`, `--high-entropy-va`.

`hardening-check` runs `readelf` against the optimized, test-enabled
`RelWithDebInfo` binary and requires PIE, GNU_RELRO, BIND_NOW, a
non-executable stack, `__stack_chk_fail`, at least one FORTIFY checked-libc
symbol, the hardening flags in the compile database, and a real passing
`--test-only` unit suite (the Release test stub is rejected). This is an
engineering check, not a security certification.

Clang is already accepted by `compiler-check`; `clang-check` keeps the lane
building against the Clang features and catches GCC-only drift. GCC remains the
release reference and MinGW cross-compiler. Sanitizer/coverage/LTO/CFI stay
separate opt-in lanes; Clang CFI (LTO + visibility) is parked because it can
break the module/raylib boundary.

<!-- [ai: idea=GX-I268] compiler-check binds probes to the configured toolchain and validates effective flags. -->
`compiler-check` reads the configured C/C++ driver paths, target/sysroot,
language modes (`gnu11`/`c++11`) and probed flag tiers from
`compiler_features.txt`; the type and warning probes use those recorded drivers
(never an ambient `$CC`/`cc`), and a missing path/mode fails closed. It also
compiles negative fixtures to confirm the required C and C++ `-Werror=` flags
are actually enforced. CMake probes `-Os`/`-Oz`, `-ffile-prefix-map`,
`-ffunction-sections`/`-fdata-sections` and `-Wl,--gc-sections` for both drivers
before applying them; Release size tiers report `Oz`, reviewed `Os` fallback or
`none`. The CMake floor is 3.25 (bundled raylib requires 3.25; gX target APIs
need 3.13). GCC `optimize("Os")` attributes/pragmas are
scoped through `GX_NOINLINE`/`GX_OPTIMIZE_OS` macros and excluded from Clang.

### Hardened verification lane

<!-- [ai: idea=GX-I272] aggregate opt-in hardened evidence lane; no new certification claim. -->
`make check-hardened` runs `python3 scripts/hardened_lane.py --run` across the
existing opt-in stages (`compiler-check`, `hardening-check`, `sanitize-check`,
`clang-check`, `tsan-check`). Each stage keeps its existing separate build
directory; the lane adds no display/GPU requirement and changes no gate,
plan, receipt, cap or default Release payload/BSS. Native `--test-only` steps
require `scripts/unit_result.py` real-suite markers (the Lean Release stub
fails). The script records host, tool versions, configurations, commands,
markers, durations and bounded failure tails; `--json` and `--summary PATH`
emit local evidence, while `--plan` is the default dry-run. Stage results are
`PASS`, `FAIL`, `SKIPPED` or `UNAVAILABLE` (missing tools or unsupported
sanitizer/TSan flags); overall `HARDENED_LANE` verdict `PASS` requires every
stage to pass, while `FAIL` or any `SKIPPED`/`UNAVAILABLE` stage yields
`INCOMPLETE` and a nonzero exit. This is engineering evidence only and is
not release certification or a Lean proof.

## Runtime instrumentation (opt-in)

The compiler probes also gate two separate build configurations:

```bash
make sanitize-check   # build/sanitize: ASan + UBSan, then --test-only
make tsan-check       # build/tsan: ThreadSanitizer, then --test-only
make coverage-check   # build/coverage: gcov, then --test-only + line summary
```

`GX_SANITIZE=ON` requires the probed ASan/UBSan support and adds
`-fsanitize=address,undefined -fno-sanitize-recover=all
-fno-omit-frame-pointer` to gX targets. `GX_TSAN=ON` adds
`-fsanitize=thread` and halts on the first race. `GX_COVERAGE=ON` adds
`--coverage`.
Both keep the default `build/` configuration untouched. The sanitizer run
disables leak detection (`detect_leaks=0`) because the test harness keeps
process-lifetime allocations; UBSan halts on the first error. Coverage writes
`build/coverage/coverage.json` and prints the lowest-covered sources.

<!-- //ai: M11-01 native capacity regression also runs without a display. -->
`sanitize-check` additionally runs `scripts/test_raylib_mesh_upload.py` with
ASan/UBSan and leak detection enabled. It compiles the complete mesh backend,
load wrapper and conversion units, and uses the bundled raylib destructor's
actual capacity/loop with instrumented allocation and GL boundaries. Rigid,
skinned, all-attribute, repeated-lifetime and already-uploaded controls must
match raylib's nine-slot destruction contract, even without wrapper skinning.
The ordinary guarded-allocation variant also runs in `check` and `check-fast`.
This is a CPU ownership/bounds test, not a replacement for sanitized water
and physics scene runs with a real GL context.

<!-- //ai: GX-I024 GUI shader relocation regression runs headless. -->
The sanitizer suite also includes headless resource-lifetime regressions for
GUI shader, texture and model elements: each keeps a stable RM filename, a
forced heap growth frees the old slice, and resolve/draw must use the live
slot. No GL context is needed; sanitized 24-frame water, physics and editor
runs cover the real relocation path.

<!-- //ai: GX-I024 async OBJ deindexing regression. -->
The same suite deindexes synthetic OBJ triangles and quads with shared,
missing or indexed normals/UVs through the real async parser; the sanitized
editor preset fixtures cover the worker and renderer path in a GL context.

<!-- //ai: GX-I024 generated-model ownership and rollback regression. -->
`sanitize-check` also links `scripts/fixtures/generated_model_lifecycle_probe.c`
against the sanitized engine archive with a wrapped `malloc`. It requires the
generated-owner path to free every material map array and each injected
allocation failure to release the reserved model slot and partial buffers
under LeakSanitizer.

<!-- //ai: GX-I024 tangent boundary regression. -->
The headless unit suite also exercises indexed-quad tangent generation and
rejects a partial non-indexed triangle soup, so the public mesh boundary is
checked under ASan without a GL context.

<!-- //ai: GX-I024 non-planar reflection reference regression. -->
`test_probe_nonplanar_reference.py` runs the real two-component reflection
oracle against the committed `scripts/fixtures/reflection/nonplanar_y45.png`
capture. It pins the unchanged 0.30/0.50 gates, the yaw-only calibration and
the oracle output without a display; the live `reflect-check` covers the
renderer path with user settings removed for determinism.

## Presets, clangd and fuzzing

`CMakePresets.json` standardizes the build trees: `default` (build/), `debug`,
`release`, `lint` (compile database for clang-tidy/clangd), `sanitize`, `tsan`,
`coverage`, `kernel` and `gl43`. Every preset exports
`compile_commands.json`; `.clangd` points at `build/lint`:

```bash
cmake --preset lint
cmake --build --preset lint
```

The JSON parser has a libFuzzer + ASan harness:

```bash
make fuzz-json                 # 60 s default
python3 scripts/fuzz_json.py --seconds 120 --runs 0
```

It compiles `fuzz/fuzz_json.c` and `src/common/platform.c` (the shared atomic
writer used by JSON saves) with `-fsanitize=fuzzer,address`, seeds from
`resources/tools/*.json`, and writes crash artifacts under
`build/fuzz-artifacts/`. It is a manual/tooling target, not a gate.

## External tool checks

The installed host tools are wired as manual/tooling targets:

```bash
make cppcheck-check   # cppcheck project audit; errors block, warnings advisory
make size-report      # bloaty section attribution of build/release/gX_build
make perf-stat        # perf software counters for --test-only
make coverage-check   # gcov report + gcovr HTML when installed
```

Current cppcheck baseline: **0 errors, 0 warnings**. The remaining
`dangerousTypeCast` class is filtered for `src/tools/**` C++ files because
Dear ImGui's API takes `float*`/`bool*` and the old-style casts are
intentional; clang-tidy still owns C++ cast style there. Allocation guards in
billboard/water/wireframe/raylib wrappers, printf format fixes and the
remaining null/array guards are real source fixes. `bloaty` on the
Release payload reports 3.26 MiB `.text`, 2.57 MiB `.bss`, 547 KiB `.rodata`.
`perf record` is blocked by the host's `perf_event_paranoid`; `perf stat`
works. `semgrep` is installed but currently fails to start (missing
`opentelemetry.exporter` Python dependency), so it is not wired in.

## Why this split

A `gX_I1` assignment from `-1` compiles silently (`bool` becomes `true`);
the AST audit catches it. A bool comparison or pointer-to-int cast is a
compiler warning, so the build makes it an error instead of duplicating the
pattern in an audit. The November 2026 render-target diet regression
(`gX_I1 trace = -1`, always-on logging) is the worked example for the first
rule.
