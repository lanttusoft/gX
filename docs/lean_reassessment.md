# Lean reassessment — 2026-10-03

<!-- //ai: measured assessment and proposals, not authorization to increase budgets. -->

## Outcome

Do not raise the cap automatically when a feature fills it. First reclaim
measured capacity from non-hot-path code; then decide which capabilities belong
in each shipping profile. A useful new capability legitimately costs bytes:
reuse is not a promise of zero growth, and a fixed budget needs an explicit
product scope rather than an endless sequence of feature-sized increases.

**Recommended next implementation:** Release-only `-Os` for
`src/common/shader_compiler.c` and `src/renderer/gfx/schema.c`, followed by
existing admission, shader-dialect and preset/camera regressions and GPU gates.
The isolated combined link saves **33,472 bytes** without cutting a feature.
The two-file Release optimization is now applied; the measurements below retain
their original isolated-experiment status. See the implementation validation
record below for production-build results rather than treating those probes as
behavior/performance certification.

**2026-11-29 RHI transaction headroom:** the RHI texture/FBO wrappers join
the Release-only `-Os` tier alongside the model wrapper. Measured
`make lean`: payload 4,192,847 bytes (1,457 bytes headroom) and BSS
2,704,128 bytes (872 bytes headroom) after the transactional CSM/Hi-Z,
MSAA creation/resolve, VAO/texture/sampler round-trip, Hi-Z attached-mip
isolation, formatted RT teardown, mutable mip storage, validation/query
binding preservation, shader cache/location negatives, render-target format
labels, opt-in strict validation rejection, GL_DEBUG pass attribution and
the GPT-6.2 Sol audit follow-up.

**2026-11-28 OBJ close-out headroom:** the load-time model wrapper
(`src/wrappers/model.c`: OBJ parsing, mesh-run mapping, attribute
finalization and async queue plumbing) joined the Release-only `-Os` tier.
Measured `make lean`: payload 4,191,855 bytes (2,449 bytes headroom) and BSS
2,702,240 bytes (2,760 bytes headroom). This is a size-only compiler choice on
a load-time translation unit; Debug and the per-frame draw path are unchanged.

## Frozen measurement

Assessed HEAD: `b8cfd25`; GCC 16.2.1; default GL3.3 Release. Existing raylib
worktree modifications and the author's untracked scene were untouched.
Re-linking existing objects into a scratch binary reproduced all four gated
section sizes exactly; the production objects/binary were not replaced.

| Metric | Current | Approved cap | Headroom |
| --- | ---: | ---: | ---: |
| Payload: `.text + .rodata + .data` | 3,906,555 | 3,906,576 | 21 |
| BSS | 2,577,472 | 2,705,000 | 127,528 |

Payload sections are text 3,233,103; rodata 531,452; data 142,000 bytes.
Stored baseline payload is 3,639,995: current growth is 266,560 bytes.
The whole ELF is 4,586,736 bytes; file size is not the gated payload.

### Retained input contributions

GNU ld map inputs reconcile exactly to the gated sections and BSS. This is
more reliable than classifying only named symbols. Strings/constants can be
merged across object files: the map can charge a large shared pool to the first
input (here `main.c`). That is **not** evidence that main owns those strings.
Treat those pools globally instead of making false source-level savings claims.

| Group | Retained payload excluding pooled strings/constants |
| --- | ---: |
| raylib, including bundled platform implementation | 1,118,951 |
| renderer | 760,468 |
| ImGui and bridge | 625,747 |
| engine GUI (distinct from ImGui) | 260,843 |
| authoring tools | 189,121 |
| common | 168,622 |
| other engine | 139,665 |
| RHI/backend | 83,074 |
| scenes | 54,681 |
| audio | 18,044 |
| runtime/other | 247 |
| Globally pooled strings/constants | 449,447 |
| Alignment fill across the three payload sections | 37,645 |

These add to 3,906,555. They are retained-byte contributions, **not** guaranteed
removal savings. Dependencies, shared data, strings, and padding change on relink.
The ImGui/tool rows cannot simply be subtracted to predict an editor-free build.

Largest bundled raylib inputs include audio 354,116, textures 252,752 and models
240,736 bytes (excluding globally pooled constants). Disabling codecs/model
formats would require a resource/guest-asset capability audit; it is not a free
deduplication and is not recommended as an unreviewed shortcut.

## Isolated experiments

All probes use the existing compiler flags/objects and link with garbage
collection; results are not estimated by subtracting symbol sizes.

| Probe | Payload | Savings | Meaning |
| --- | ---: | ---: | --- |
| Shader compiler `-Os` | 3,873,819 | 32,736 | Keep capabilities; change size/speed tradeoff. |
| GFX schema serializer `-Os` | 3,905,819 | 736 | Keep capabilities; change size/speed tradeoff. |
| Both `-Os` | 3,873,083 | 33,472 | Combined measured result; headroom 33,493. |
| Cut Vulkan-dump call root in scratch main | 3,879,611 | 26,944 | Exclude a CLI capability; not a production patch. |

BSS is unchanged for the optimization probes. Cutting the dump root reduces
BSS by 32 bytes. Savings from separate probes must not be added blindly.
`-Os` can affect compilation/load latency; validate those costs and shader
output/contracts before adopting it. Runtime rendering/math remains outside
the proposed optimization scope.

The Vulkan rewrite is retained by the intended `--vk-dump-shader` handler in
`src/main.c`, despite the raylib-only runtime. Follow-up validation found that
the ES/Vulkan dump options are not registered in `src/main_parse.c`: the baseline
CLI probe launched the application and timed out rather than dumping a shader.
Thus a retained handler is not evidence of a working CLI capability. No parser
repair or feature exclusion is part of this size change. A profile decision
should explicitly restore or reject those requests, not silently ignore them.

The GPU oracle is **not purely a test fixture**: `gfx_pipeline.c` invokes it
for both audit rendering and an editor progressive preview. Removing it solely
because of its name would remove authoring functionality. Review these uses
separately before proposing any exclusion.

## Budget proposal (not adopted)

1. **Immediate capacity recovery:** apply the two measured optimization changes,
   validate, and retain the existing absolute caps/baseline. Do not sacrifice
   functionality or obscure residual failures to save bytes.
2. **Visible costs:** record before/after payload, BSS and capability/performance
   consequences for meaningful feature batches. Use retained linker inputs to
   find candidates, but accept savings only after relink measurements.
3. **Planning reserve:** target at least 32 KiB payload headroom after a batch.
   This is a proposed planning signal, not a new failure threshold or promise
   that 32 KiB covers every compiler change. A near-full build triggers review,
   not forced shortening of useful instructions or an automatic cap bump.
4. **Product profiles:** evaluate runtime/demo, authoring, and development
   diagnostic builds. Share source modules and schemas; avoid cloning the engine.
   Define capabilities before baselines, then gate every profile with explicit
   payload/BSS budgets and a report of the full authoring/distribution footprint.
   Removing tools from one profile must not hide their cost or remove them from
   the product. The existing kernel build is not an editor-free 3D runtime.
5. **Deliberate capacity decisions:** if a reviewed capability genuinely needs
   growth after reclamation, approve a bounded product/release envelope and
   rationale. Do not rebaseline or add exactly enough bytes per feature merely
   to obtain PASS. Keep toolchain-driven baseline changes distinct from growth.

Splitting profiles is larger work and should follow the immediate reclaim,
not block reported bug investigation. Engine GUI and ImGui are different
dependencies; a profile needs reference-root/entry-point analysis, explicit
unavailable-feature errors and build/test coverage before size claims.

### Metric caveats

The current blocking script sums precisely three sections, not every allocated
ELF section or the complete resident footprint. For example, `.data.rel.ro`
contains another 11,232 bytes of relocatable read-only program data, outside
this payload sum. Unwind tables, loader metadata, resources, heap allocations,
and GPU storage also have costs. Keep the existing metric unchanged during
reclamation; separately propose an allocated-image/resource-footprint advisory
and review any future metric migration explicitly. Compression of packaging
does not reduce the current payload and is not a solution to this gate.

## Evidence and validation status

Local assessment evidence is retained under `/tmp/opencode/lean_reassessment/`:
`release.map`, `attribute.py`, `attribution.json`, `probe.py`, `experiments.json`
and compile/link logs. Scratch probes are not shipping binaries or test-suite
substitutes. No caps/baselines or production compile settings changed in this
assessment. Existing admission/GPU certification belongs to the assessed HEAD;
experimental binaries have size measurements only.

### Implementation validation

The subsequent two-file `-Os` change preserves the existing CLI, serializer,
Debug settings and main renderer optimization. Caps/baseline are unchanged.
Validation evidence is kept separately under `/tmp/opencode/lean_optimization/`;
The production payload is **3,873,083 bytes**, saving **33,472 bytes** and leaving
**33,493 bytes headroom** under the unchanged cap. BSS remains 2,577,472 bytes.

- Admission: PASS.
- Headless native shader API witness: 16 ES/Vulkan outputs byte-identical between
  reconstructed baseline O3 and the production Os compiler object. This bypasses
  the absent CLI wiring, not the compiler implementation. Initial CLI timeout
  evidence is retained; those flags are not certified as working.
- Existing preset, camera-render/section-roundtrip and hosted GLSL130 gates run
  against the actual Release binary: PASS.
- Reflection and bloom gates: PASS. Feature matrix: FAIL only on the unchanged
  particles/probes/mirror residuals. GL-state: zero errors, 13 retained warnings.
- Settings/art hashes remain stable; pre-existing raylib/authoring scene untouched.

Whole headless-witness process median was 4.824 ms baseline versus 5.164 ms
optimized (one run per fixture, including startup and file I/O). This observation
is not a compiler-only benchmark, a universal speed bound or proof of unchanged
latency. No performance thresholds, size caps or known matrix residuals were
relaxed to admit this change.
This is capacity recovery, not adoption of the proposed profile/reserve policy.

The offline reporter has author real-use evidence from two local JSON/PNG
reports. The author also confirmed the SSGI fix is stripe-free in the live scene.
After capacity reclamation, investigate the 3D-label-position and lens-flare
reports, then resume the proposed SSR proof batch.

### GX-I017 capacity recovery (2026-11-06)

<!-- //ai: measured reclamation after the OSD slice; caps and baseline unchanged. -->

After the gX-240 live OSD local commit (`d9eb892`), the production Release
measured 4,192,955 B payload (cap 4,194,304; 1,349 B headroom) and 2,700,960 B
BSS (cap 2,705,000; 4,040 B headroom). This pass keeps that metric, cap and
stored baseline; it does not adopt a new reserve or remove a capability.

Scratch relinks measured isolated Release `-Os` candidates without replacing
production objects. The savings are relink deltas, not sums of symbol sizes:

| Candidate | Payload saved |
| --- | ---: |
| `src/tools/editor/editor.cpp` (GUI editor) | 13,120 |
| `src/tools/theme/theme_editor.cpp` (theme editor) | 3,136 |
| `src/main_parse.c` (startup CLI parser) | 1,440 |
| GUI editor + theme editor + CLI parser | 17,728 |
| `src/gui/templates/templates.c` | 2,208 |
| `src/settings.c` | 6,912 |
| `src/tools/editor_host.cpp` | 3,136 |

The adopted set is the GUI editor, theme editor and CLI parser. The editors
are pointer-driven tool UIs already documented as size-favored; CLI parsing
runs once at startup. `templates.c`, `settings.c` and `editor_host.cpp` were
measured but not selected: they contain live or always-available paths (the
debug-display template, the per-frame audio sync and the always-summonable host
chrome). Their measurements remain candidates for a later reviewed pass.

The production change is Release-only (`COMPILE_OPTIONS` with
`$<$<CONFIG:Release>:-Os>`), so Debug code generation is unchanged. The
post-change Release measured **4,175,227 B** payload (**19,077 B** headroom)
and **2,700,960 B** BSS (4,040 B headroom). Validation: `make lean`,
`make payload-audit`, `make check-fast`, `make ui-audit`,
`make gui-interaction-check`, `make check`, and Release captures of the GUI
editor (`--tools`, temporary markup copy) and theme editor
(`GX_TOOLS_OPEN=theme`). Shipped resource hashes were unchanged.

The subsequent GX-I010 playback slice added 3,552 B payload and 128 B BSS;
the GX-I008 2x SSAA slice added 2,368 B payload and 96 B BSS; the GX-I009
PRISM-1 slice added 2,016 B payload and 64 B BSS; the particle composite
follow-up added 224 B payload and 32 B BSS; the RAY-1 profile added 2,560 B
payload and 64 B BSS; the particle cartridge profile added 1,024 B payload; the
hidden 4x SSAA probe hook added 64 B. The film-grain slice reduced the current
payload by 352 B through code/layout changes. Current Release: **4,186,683 B**
payload (**7,621 B** headroom) and **2,701,344 B** BSS (3,656 B headroom).
Caps and baseline remain unchanged; the focused playback, SSAA/4x probe,
PRISM-1, RAY-1, particle, grain and console gates pass.

### GX-I017 headroom recovery (2026-11-07)

<!-- //ai: ImGui tool-UI -Os recovery after the console/GX-I024 feature run. -->

After the console, reflection, GUI-lifetime and ecosystem-tooling slices, the
production Release measured **4,192,667 B** payload (cap 4,194,304; **1,637 B**
headroom) and **2,701,344 B** BSS (3,656 B headroom). Scratch relinks measured
the vendored Dear ImGui tool-UI group in isolation without replacing production
objects:

| Candidate | Release `-Os` payload saved | Release `-Oz` payload saved |
| --- | ---: | ---: |
| `src/tools/imgui/*.cpp` (six files) | 278,144 | 281,920 |

`-Os` was adopted: `-Oz` recovered only 3,776 B more and the tool UI is
pointer-driven, so the less aggressive size tier keeps panel interaction
responsive. The six files are `imgui.cpp`, `imgui_draw.cpp`, `imgui_tables.cpp`,
`imgui_widgets.cpp`, `rlImGui.cpp` and `imgui_gx.cpp`. They are tool chrome and
editor panels only; they are not in the game render loop. The existing
`NO_FONT_AWESOME` define and the Debug `-O0` path are unchanged.

The post-change Release measured **3,914,523 B** payload (**279,781 B**
headroom) and **2,701,344 B** BSS (3,656 B headroom). The later title
newcomer polish added 1,344 B; the logging-hygiene and console GL
fixes added 2,560 B; the GUI-editor usability pass added 256 B and the
GFX-editor guide added 1,088 B, and the GFX-editor narrow-layout pass added
2,208 B, leaving **3,921,979 B** payload (**272,325 B** headroom) and
**2,701,376 B** BSS (3,624 B headroom). Caps, baseline and capabilities are
unchanged; the title slice
changed labels/help only, with no renderer or resource hash change. Validation:
`make release`, `make lean`, `make payload-audit`, `make check-fast`,
`make check`, the Release tool-mode smoke for all twelve `GX_TOOLS_OPEN`
entries, `make ui-audit`, `make gui-interaction-check`, and the focused editor
checks. This is capacity recovery, not a new reserve policy.

### GX-I033 BSS headroom recovery (2026-11-09)

The v0.42.3 controller diagnostics left BSS at 2,702,272 B (2,728 B headroom),
leaving no realistic static budget for the next feature slice. A Release-symbol
audit found `s_uniformTrace[256]` (29,696 B) in `src/wrappers/shader.c`: a
diagnostic cache used only when `GX_UNIFORM_TRACE` is set. It is now allocated
lazily with `calloc` on first use and freed by `gX_Shader_Trace_Shutdown()`
from the normal unload path. Capacity, entry layout, tracing behavior and the
`uniform-trace-check` gate remain unchanged.

Post-change Release: payload **3,929,115 B** (265,189 B headroom; +160 B),
BSS **2,672,544 B** (**32,456 B** headroom; -29,728 B). `make lean`,
`uniform-trace-check`, `--test-only` and `make check-fast` pass. Caps, baseline
and capabilities are unchanged. This is a measured BSS reclaim, not a cap
change.

### GX-I182 semantic attribution (2026-12-01)

`make payload-audit-semantic` adds a report-only semantic axis to
`payload_audit.py`. Exact linked sections remain the lean-gate contract;
named-symbol classes are `nm`-size estimates filtered by each section VMA;
printable rodata strings are low-confidence approximations. It does not
change caps, gates or removal decisions.

Current Release measurement:

```text
text    code named 3,377,428 / unnamed 50,447
rodata  named 59,011 / unnamed 541,849
data    named 157,180 / unnamed 7,444
bss     named 2,700,452 / unnamed 3,676
strings 13,702 entries, 497,419 bytes
        literal 393,126; format 82,112; path 19,943; shader 2,238
        rodata_other 103,441
```

The named-symbol axis can overlap through aliases, inlining and linker GC;
it is labelled medium confidence. The largest exact strings are vendor/feature
data: a 3,295 B gamepad-mapping block, the 448 B OBJ exporter comment and the
350 B WaveAsCode exporter banner. Exact duplicate groups (>= 8 chars) total
**1,641 duplicate bytes** across 61 groups; the largest is 94 B from three
copies of `gl_Position = mvp * vec4(vertexPosition, 1.0);`, followed by shader
snippets, controller labels and small asset paths. Name-heuristic numeric
table candidates total **5,652 B across 12 symbols** (1,024 B each for
`crc_table`, `inverse_db_table` and `GCrc32LookupTable`; 640 B for
`stbir__compute_weights`; then smaller CRC/audio/index tables). Adjacent
file-section gaps total **7,597 B**, but those gaps can contain headers or
metadata and are labelled low confidence. None of these is a removal target
by itself; pooled-string ownership, exact table ownership and source-object
attribution need a reviewed follow-up before any byte is treated as removable.

### GX-I182 cross-object string ownership (2026-12-03)

The report now scans pre-link `.rodata*` strings per object and compares them
with the final binary's string table. It is still report-only: no cap, gate or
removal decision changes.

```text
objects          338 scanned, 278 with rodata strings
object strings   19,293 entries / 597,671 bytes
pre-link dup     1,160 groups / 21,964 duplicate bytes
final ownership  single 12,776 strings / 481,200 bytes
                 multi    856 strings /  10,372 bytes
                 none      70 strings /   5,847 bytes
```

The largest cross-object candidates are log/format strings (`GUI_ELEMENT:
Index exceeds max`, `GUI_ELEMENT: Index not in use`, `GX_NO_SETTINGS_SAVE`,
`Initializing values done`, `name: %s`). They are duplicated across 9-19
object files before the link; the linker already merges most, because the
final binary has only **1,641 duplicate bytes**. The 856 final strings with
multiple candidate objects (10,372 bytes) and the 70 unattributed strings
(5,847 bytes) are ownership gaps, not removable bytes. Object scanning is
labelled low confidence: `.rodata` can contain compiler metadata, linker GC
and merge can hide the original owner, and per-object duplicates may be
intentional. A future removal proposal needs feature/ownership review and a
failing-before/passing-after payload result.

### GX-I182 exact table ownership (2026-12-04)

The report now maps name-heuristic numeric-table candidates to their unique
object symbol origin. It remains report-only: no cap, gate or removal change.

```text
table candidates  12 symbols / 5,652 bytes
mapped            12 symbols / 5,652 bytes
unmapped           0 symbols /     0 bytes

raylib raudio.c.o   2,964 B / 9 symbols (audio/DB tables)
raylib rtextures.c.o 1,664 B / 2 symbols (CRC + stb image weights)
ImGui imgui.cpp.o   1,024 B / 1 symbol  (CRC lookup)
```

All current candidates are vendored raylib/ImGui tables, not gX-owned data.
This explains the table estimate and argues against treating it as a gX
feature-removal target. Object attribution is still a symbol-size estimate:
aliases, GC and linker pooling can hide ownership, and a table may be
intentional third-party support code.

## Core/Default profile split design (2026-12-11)

Recorded as proposed GX-I204 from a read-only `openai/gpt-6.2-sol` design pass.
Keep the existing Default Release under the 4 MiB payload cap; add Core as a
separate, explicitly selected Release artifact with its own measured sub-cap.
Core keeps the shared runtime/renderer/RHI, native GUI, input/camera, settings,
audio, resource loading and playback of authored content; it excludes editor
chrome, authoring operations, preview labs and dedicated diagnostic routes.
Development remains the test/instrumentation lane. The first slice is evidence
first: a profile/capability inventory plus hardened Default artifact identity
with a wrong-profile control, then the `--color-code` presentation family as
the first Core guard. No code, cap or default change yet.

### Profile inventory first slice (2026-12-11)

Implemented as proposed GX-I204: `GX_PROFILE` is an explicit CMake cache
value (`default`, `core`, `development`) recorded in `gx_build_info.h`, and
`profiles.toml` seeds the capability manifest (id, tier, profiles, requires,
sources, cmake targets, entry points, resources, witnesses).
`make lean-profile-check` validates the manifest against the tree and checks
the Default artifact's cache, flags, header and embedded revision; a
synthetic wrong-profile tree is the negative control. The Default caps are
unchanged (4,194,304 payload / 2,705,000 BSS; 4,194,095 measured, 209 B
headroom). The Core build directory, sub-cap and `--color-code` guard are the
next slice.

### Core guard pilot (2026-12-11)

The first optional-authoring boundary is implemented: Core excludes
`src/tools/color_code_present.c`, rejects the `--color-code*` family before
backend init, and keeps the shared codec objects in `gx_engine_core`.
`make core` builds `build/core` with `GX_PROFILE=core`; `make
core-guard-check` proves the presenter object/symbol is absent from Core,
the codec objects are present pre-GC, the CLI family exits nonzero without a
backend, and Core still boots `--gfx`. Core measured `4,169,359` payload and
`2,687,776` BSS; no sub-cap is set. The final Core link drops the unused
codec symbols because no Core consumer references them.
