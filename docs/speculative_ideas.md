# Speculative ideas — not a roadmap

<!-- //ai: speculative idea register; entries are not planned or promised. -->

Status: **speculative idea ledger**. An entry means only that the idea is
theoretically possible within gX's clean-room, technical and budget
constraints. It does **not** mean it will ever be implemented; most entries may
stay here forever. Nothing here is planned, approved, scheduled or promised,
and nothing is authorization to implement. A normal idea row in
[`ideas.md`](ideas.md) plus explicit owner approval is required before code or
content work starts.

Keeping them has value: the rationale and constraints survive sessions, the
same proposal is not re-litigated from scratch, and contributors can explore a
concept without implying a release commitment.

## Rules

- Clean-room only. No proprietary middleware, assets, animations, rigs, data
  or extracted material may enter gX. Public high-level ideas are references,
  not code to copy.
- Original names and terms stay original. A speculative entry must not imply
  affiliation with, or endorsement by, a third party.
- An entry is not a gate, a budget exception or a promise of support. If a
  concept is promoted, it gets a normal `GX-I###` row with scope, owner
  approval, gates and its own lean/performance budget.
- A declined or parked entry keeps its reason and revisit condition. Do not
  reopen it merely because a session is new.

## Sourcing

Entries may be seeded by a high-level review of the author's private gameX
design and engineering notes. Only paraphrased, engine-level concepts are
recorded here: no private paths, story content, assets, code or third-party
material. A gameX-side idea still needs its own public rationale, clean-room
implementation and owner promotion before it becomes work.

## Hardware lens

The ledger is primarily a **hardware-capability exploration**: what a target can
do, what it costs, and what gX would have to build to use it. The same idea can
move tiers when drivers, extensions or target hardware change.

| Capability tier | What it enables | Ledger examples |
| --- | --- | --- |
| Baseline GL 3.3 + CPU | PBR/shadows/SSR/SSGI/TAA/GTAO/bloom, 2D grid/SPH fluid, underwater absorption/screen-space shafts, SSS approximations, CPU wave/geodesic labs, heuristic optimization | S-008, S-009, S-012 (2D), S-016 (SSS), S-020 |
| GL 4.3 compute + SSBO | GPU particles/culling, 3D fluid, volumetric underwater shafts/caustics, path-trace accumulation/denoise, small NN inference, multi-GPU compute offload | S-004, S-010 (offline), S-011, S-012 (3D), S-014, S-020 |
| GL 4.6 / mesh / ray tracing | Mesh shaders, virtualized geometry, hardware RT, Lumen-like GI | S-013, S-016 (upper tier) |
| Vendor SDK / fixed-function | DLSS/XeSS/FSR-class upscaling and frame generation, console SDKs | S-016 (vendor), S-006 |
| Memory / IO / storage | Virtual texturing, streaming, compression, large worlds | S-016 (virtual texturing), future asset streaming |
| Retro / bare-metal | ROM/RAM overlays, bank switching, raster tricks, no W^X | S-006, S-007 |
| Network | Distributed simulation/render roles across machines | S-002 |
| CPU SIMD / threads | NP-hard heuristics, physics, path tracing, MLP classifiers | S-008, S-009, S-010, S-014 |

Hardware capability is necessary but not sufficient: portability, the lean
budget, gates, content pipeline and maintenance cost decide whether an idea is
promoted.

### Compute application candidates (2026-11-19)

The RHI already exposes compute dispatch, SSBO binding, image binding and
compute program compilation (`gX_RHI_DispatchCompute`, `gX_RHI_SSBO_Bind`,
`gX_RHI_Image_Bind`, `gX_RHI_Shader_CompileCompute`), and the oracle ray
preview is currently the only production user. Compute is capability-gated at
GL 4.3/ES 3.1; the default build is GL 3.3, so every candidate needs a fallback
and must stay opt-in. Candidate order:

- **Water heightfield simulation** (S-012, GX-I059): the first slice described
  in S-012; output height/normal textures consumed by the existing water
  shader, with the analytic ripple pool as the GL 3.3/CPU fallback.
- **GPU particle/weather update** (GX-I059): bounded particle advection in a
  compute pass; the existing particles stay CPU/vertex-driven.
- **Compute light culling** ([light_culling_research.md](light_culling_research.md)):
  replace the CPU cluster build with a compute/SSBO path on 4.3; CPU clustering
  remains the fallback.
- **Path-trace accumulation/denoise** (S-004): a natural compute workload, but
  it belongs to the opt-in path-trace lab, not the default renderer.
- **SDF/field updates** (S-003, S-016): offline/bake or lab work, not the 60 Hz
  default.

Each candidate needs a named owner, a fallback, bounded dispatch and
iterations, fixed seeds/dt, NaN/energy/divergence checks, a visible-effect or
numeric capture, and a frame/VRAM budget. No candidate changes the default
renderer or the GL 3.3 contract.

## Register

| ID | Idea | Status | Notes |
| --- | --- | --- | --- |
| S-001 | Embodied NPC (ENPC) | not implemented; no plan | An original gX term for an embodied character that explores the world, interacts with it, or joins the player as a party member. Design shorthand: **"Euphoria-style active body + Nextbot-style simple agency"** — behavioral references only; no third-party middleware, code, data, constants or assets, and no affiliation or endorsement. It does **not** imply a neural network, sentience or general intelligence; it is a game entity with authored behavior. The body-first contract is in [`active_ragdoll_lab.md`](active_ragdoll_lab.md); the visual lab, hybrid locomotion and ENPC behavior are not implemented, and the contract keeps ENPC behavior out of the lab. Revisit only after the hybrid controller, get-up state machine and performance budget exist, and the owner explicitly promotes it. |
| S-002 | Distributed role split for multiplayer | not implemented; no plan | Split one game across machines — for example a render node, a physics node, an AI node and a simulation authority — instead of running everything on one host. The realistic first form is an authoritative simulation plus one or more render clients, not fine-grained per-subsystem ownership: physics, AI and gameplay state are tightly coupled, so splitting them adds consistency, ordering and rollback problems before it adds throughput. Hard problems: frame pacing under LAN latency; one owner for mutable truth; cross-platform floating-point determinism (already flagged in [`battle_multiplayer_plan.md`](battle_multiplayer_plan.md)); GPU contexts cannot be shared across machines; join/leave/failure handling and host migration; serialization and time synchronization; and a network security boundary that does not exist today. LAN-first and opt-in; no public deployment, accounts, matchmaking or security promise. Revisit only with a headless authority, a fixed-role LAN prototype, a latency/failure budget and explicit owner promotion. |
| S-003 | Wavelet / wave-based graphics renderer | not implemented; no plan | Two distinct ideas share the name. **(a) Wavelet representation:** use wavelet transforms for radiance/lightmap compression, hierarchical GI, denoising or screen-space filtering. This is plausible as an acceleration/compression layer, not a replacement for the raster renderer. **(b) Wave-optics rendering:** propagate scalar fields (diffraction, interference, holography) instead of rays. This is not a candidate for the 60 Hz PBR path: cost scales with resolution and scene extent, needs FFT/propagation plus boundary and material models, and is best suited to offline or stylized diffraction captures. The existing PRISM-1 aperture diffraction in [`console_240p.md`](console_240p.md) is an analytic approximation, not a wave solver. First promotion candidate: a deterministic offline lab (wavelet GI/denoise or a scalar-diffraction still of a tiny scene) with energy/variance/NaN checks and a measured quality-per-cost win. Clean-room; own or clearly licensed transform code only. Revisit only with a concrete win over the existing path and owner approval. |
| S-004 | Complete path tracer (Cycles-style) | not implemented; no plan | A production path tracer replacing the raster/raymarch path: BVH over scene geometry, physically based materials and lights, next-event estimation/MIS, BSDF sampling, denoising, progressive accumulation, CPU/GPU scheduling and a deterministic capture contract. This is renderer-scale work, not a feature: Cycles-class parity implies a large material/lighting surface, a denoiser and long tuning, and it conflicts with the lean/raylib-only beta and current frame/VRAM budgets. The realistic first slice is an **opt-in progressive path-trace lab**, not a replacement: raster primary visibility, 1 spp/frame accumulation, a tiny analytic/GLB scene, fixed seed, 320x180 or 640x360, variance/NaN gates and raw-versus-patterned presentation. Full-scene BVH, production materials, denoising and real-time budgets are later gates. The name is descriptive; no Blender/Cycles affiliation or code. Keep the default renderer unchanged. Revisit only with a measured quality win, a hard frame/VRAM budget and owner approval. |
| S-005 | Vulkan backend | not implemented; no plan | An explicit Vulkan RHI path (pipelines, descriptor sets, memory, synchronization, SPIR-V) instead of the OpenGL surface. gX retains Vulkan dialect machinery and a SPIR-V corpus probe, but the [backend study](backends.md) measured only 1/153 shader files portable as-is and identified ~220 RHI entry points plus ~98 direct GL sites that would need re-routing, with deferred recording and per-draw descriptor rings as the structural cost. It conflicts with the raylib-only beta and has no demand signal. Parked; revisit only with a named product need, a maintained platform layer, a fully rewritten shader corpus and a dedicated backend budget/gate. |
| S-006 | Retro console backends | not implemented; no plan | N64/PS1/PS2-style targets with fixed memory, command-list or fixed-function rendering, palette/quantization, fixed-point math and separate asset/scene budgets. The author's gameX work explored these as engineering exercises; gX's scope is engine/tooling, not console ports, and [platform support](platforms.md) lists consoles as out of scope. A port would need a public homebrew toolchain, a self-contained demo, a hard memory/frame budget and no impact on the default build or lean caps. No proprietary SDKs, assets or extracted content. Parked; revisit only with a named homebrew target and explicit owner approval. |
| S-007 | Self-modifying code segment / runtime code generation | not planned; security-sensitive, platform-gated | A separate writable+executable `text2`-style segment, or patching already-executed code at runtime. **Scope:** only a platform layer with no W^X/NX and no process isolation (retro console, bare-metal, DOS-style) may ever use this; hosted Linux/Windows/macOS and the default desktop build must not. "Complete memory access" is not a green light: it means the platform cannot enforce W^X, so code/data aliasing remains a correctness risk, there is no privilege boundary, and untrusted input or a bad write can still corrupt or brick the program. This is still the wrong abstraction for the core: `text`, `data` and `bss` are section/segment names, and a new segment does not create a safe boundary. A retro backend should own a platform-specific overlay/code pool (linked to S-006), not a generic engine `text2`. On hosted systems, W+X is blocked or audited by kernels, hardened runtimes, CFI and antivirus, and any write primitive becomes code execution. If runtime generation is ever needed there, use an opt-in W^X JIT pool (dual RW/RX mappings or RW->RX transitions), cache flushes, strict validation, no untrusted input and a W^X audit gate. Prefer precompiled code, bytecode, GPU shaders or dynamic modules. Revisit only with a named platform target, a measured hot path, a security review and owner approval. |
| S-008 | General-relativity / spacetime lab | not implemented; no plan | A visualization/numerical lab for curved spacetime, distinct from the existing **special**-relativity applier (`gX_PhysicsRelativity_*`: a speed clamp and gamma mass scaling on top of ODE). A realistic slice is a fixed Schwarzschild metric with test-particle geodesics, gravitational time dilation/redshift and known-orbit checks (precession, photon ring), rendered as trails; weak-field approximations could later inform gameplay. Full numerical relativity, dynamical spacetime, matter coupling and tensor-field rendering are out of scope. Hard problems: 4D tensor maths, coordinate singularities, stable integrators, units and performance; it is not an ODE feature. Revisit only with a self-contained deterministic lab, analytic/oracle tolerances and owner approval. |
| S-009 | Quantum-mechanics / wavefunction lab | not implemented; no plan | A visualization/numerical lab for wave mechanics, not a replacement for the rigid-body solver: a 1D/2D wavefunction evolved with split-step Fourier or Crank-Nicolson, showing free-packet spreading, wells, tunneling, two-slit interference or harmonic modes; a small qubit/gate toy is a separate possible slice. Hard problems: complex arithmetic, FFT/grid cost, boundary conditions, normalization, measurement/decoherence and scale; GPU compute may be needed for larger grids. The classical sandbox stays unchanged. First slice would be deterministic 1D/2D cases with analytic tests (well eigenvalues, packet width, tunneling probability) and an existing-renderer view. Revisit only with a measured educational/visual win and owner approval. |
| S-010 | NP-hard optimization lab | not implemented; no plan | An offline lab for engine problems whose exact/optimal form is NP-hard or combinatorial. Candidates include render-graph/pass scheduling, draw-call batching, atlas/lightmap packing, shadow-casting light selection, LOD selection, shader-permutation selection, visibility set selection, frame-task scheduling, multi-agent/coverage navigation, gate/test selection and optimal BVH construction. The lab assumes **P ≠ NP** and is not a search for an exact polynomial solver. Exact solving is only for tiny instances; runtime must stay heuristic and P-first per the [runtime complexity policy](architecture.md#runtime-complexity-policy-2026-11-13). Compare exact/ILP/CP-SAT/brute force against the existing greedy/list heuristic on generated instances, report the optimality gap and runtime, and add no solver dependency to the default build. See the candidate queue below. |
| S-011 | Multi-GPU | not implemented; no plan | Use more than one GPU for rendering or compute. Explicit multi-adapter rendering (AFR/SFR, shared resources, cross-GPU synchronization) is not exposed by raylib/OpenGL 3.3 and is driver/platform-specific; SLI/CrossFire are effectively driver-managed and not a portable engine feature. A realistic opt-in slice is **compute offload** for offline/bake/path-trace work: one GPU owns presentation while worker devices take tiles or frames, with a single-GPU fallback. Hard problems: device/context affinity, resource sharing and transfers, synchronization, frame pacing, heterogeneous capabilities, power/thermal limits, PCIe bandwidth and dependency weight (Vulkan compute/OpenCL/CUDA-class). The distributed role split (S-002) is the network analogue. Not part of the default frame path; revisit only with a named compute workload, a measured speedup, a fallback and owner approval. |
| S-012 | 2D / 3D fluid simulation | 2D applicable; 3D not planned | A real fluid solver, distinct from the existing **still-water buoyancy applier** (`gX_PhysicsFluid_*`: a static region with Archimedes buoyancy, drag and splash events; no pressure solve or free surface). **2D is the applicable first target:** the cheapest tier is a linear wave-equation heightfield (local ripples with true superposition, reflection and damping, no pressure solve), followed by a stable-fluids MAC grid or SPH/PBF particle layer at a capped resolution, with bounded Jacobi/multigrid pressure iterations, spatial hashing for neighbors and a texture/heightfield presentation; it can serve the GUI/console/2.5D layers as well as a side-view physics lab. **3D is the later variant:** it adds a volumetric grid or 3D particles, GPU compute where available, surface extraction (marching cubes) and much more VRAM/frame cost. Both must stay P-first/quadratic-bounded: capped grids/particles, bounded solver iterations, no unbounded pressure solve. Hard problems: pressure/boundary conditions, volume conservation, two-way rigid coupling, determinism and frame budget. First lab would be a low-resolution opt-in 2D grid or SPH scene with divergence/volume/NaN gates, a fixed seed and existing-renderer output; the default sandbox and water applier stay unchanged. **Compute-shader water candidate (2026-11-19, user idea):** the first GPU-compute application would be an opt-in 2D heightfield surface (wave equation or shallow-water update) at a capped resolution, dispatched through the existing `gX_RHI_DispatchCompute`/SSBO/image-bind path and consumed by the water shader as height/normal input. It is not a replacement for the analytic ripple pool: the GL 3.3 baseline and the CPU path keep the current surface, and the compute lab runs only when `gX_GL.hasCompute` is true. The probe needs fixed dt/seed, bounded dispatch and iterations, wave-speed/damping stability against a CPU reference, energy/NaN checks, exact-repeat and visible-effect captures, and a frame/VRAM budget. 3D fluid remains the later variant. **Owner decision 2026-11-19:** keep this speculative; the compute-shader water/application candidate is noted for future consideration only, not promoted to a `GX-I###` row, scheduled or authorized. Revisit only with a measured visual win inside the budget and owner approval. |
| S-013 | Hardware tessellation / displacement | not implemented; no plan | OpenGL 4.0+ patch pipeline (tessellation control/evaluation) for displaced terrain, water or curved surfaces. gX's caps already expose `hasTessellation` at GL level 400, but the baseline is GL 3.3, ES never has it, and the existing water mesh is already pre-tessellated (128x128). Hardware tessellation adds shader variants, patch/crack handling, adaptive-factor tuning, driver variance and gate burden, and is often slower than pre-tessellated LOD at gX's low-poly scene sizes. An opt-in GL 4.x lab could compare a displaced patch/terrain against pre-tessellated and vertex-displacement paths, with capped factors/patches, wireframe/crack checks and a 3.3 fallback. Mesh shaders (GL 4.6/extensions) are a separate, less portable path. Revisit only with a measured visual/perf win and owner approval. |
| S-014 | Neural network / transformer applications | not implemented; no plan | Inference-only, pre-trained models for a bounded engine task: NPC steering/behavior scoring, animation blending or cleanup, asset tagging, denoising/upscaling, or a small dialogue/utility model. Training, large language models in the frame loop and untrusted model execution are out of scope; gX would not become an ML runtime. Any model weights need explicit provenance and a compatible license, and AI-generated assets follow [`ai_policy.md`](ai_policy.md). Start with a tiny deterministic CPU model against a hand-written baseline for one task; require fixed inputs, NaN/output checks, a hard time/memory budget and an opt-in build. Transformers are usually the wrong size for per-frame game logic; small MLPs/CNNs or classical heuristics come first. A local LLM belongs in tooling/authoring, not the default runtime. Revisit only with a measured win, a model-provenance review and owner approval. |
| S-015 | Diffusion-model applications | not implemented; no plan | Image/texture/material generation, inpainting, upscaling, style transfer or reference variants as an **offline authoring aid**, not a runtime renderer feature. Real-time diffusion is too heavy and nondeterministic for the frame loop; a small learned denoiser for the path-trace lab is a different, narrower model. Generated assets need a fixed seed, a [`license/provenance.json`](../license/provenance.json) entry, a compatible model license and manual review under [`ai_policy.md`](ai_policy.md) and [`asset_clearance.md`](asset_clearance.md). gX's tooling scope is engine-native editing, not an asset-generation application, so this belongs in an external/companion tool or an opt-in export pipeline. No network dependency, no training and no untrusted model execution. Revisit only with a measured workflow win, clear provenance and owner approval. |
| S-016 | Next-gen / AAA rendering systems | not implemented; no plan | A direction, not one feature: virtualized geometry, virtual texturing, GPU-driven culling/indirect draws, mesh shaders, hardware ray tracing, Lumen-like GI, temporal upscaling/frame generation, hair/fur, subsurface scattering and volumetrics. gX already ships simplified PBR, shadows, SSR, SSGI, TAA, GTAO, bloom, IBL and fog/volumetrics. Feasibility is tiered: GL 3.3 approximations and existing systems; opt-in GL 4.x compute/indirect/mesh-shader work; and Vulkan/DXR/vendor-SDK features that conflict with raylib-only and lean. Subsurface scattering is a good example of the middle tier: preintegrated skin plus a thickness/diffusion blur is feasible; a full BSSRDF is not. Do not chase parity; pick one measured slice with a frame/VRAM budget, fallback and gate. See the candidate tiers below. Revisit only with a named feature, a hardware target and owner approval. |
| S-017 | Stable C ABI / FFI surface | not implemented; no plan | A narrow binary-stable C interface for embedders, plugins and non-C callers, separate from the source-level C API and the existing dynamic-module ABI. The current `gX_*` types are source aliases (standard widths, `_Bool`, fixed-size asserts), not an opaque ABI; public structs, enums, inline helpers, ownership and global state still change between releases. A future shim would use opaque handles or size/versioned structs, fixed-width types, explicit ownership/error codes, a controlled symbol list and C/C++ consumer + ABI-diff tests. The module export list remains the only current binary contract. See [`c_abi.md`](c_abi.md). Revisit only with a named embedder/FFI use case and owner approval. |
| S-018 | Formally verified text layout and selection | not implemented; no plan | Prove the pure layout/selection invariants for the runtime canvas and GUI editor in `gx-proofs`, not GPU pixels: measured text boxes stay inside their container where the contract claims containment; wrapped lines never exceed the width budget; truncation/ellipsis keeps a prefix of the source; selection ranges are ordered and stay within the text; line/column mapping is monotone; and text/highlight rects share one geometry source. The C draw path, word-wrap, auto-shrink, centering, multi-line line-height and editor overlay must first be frozen into a small reference model and a trace relation, because today they are split across `src/gui/element/text.c`, layout containers and `src/tools/editor/editor.cpp`. Font metrics, atlas packing and rasterization are runtime-specific and explicitly out of the first proof; those belong to the atlas/provenance gates. Hard problems: model/spec drift, fractional font metrics, localization/IME text, atlas rebuilds and the external proof pin. Clean-room, own spec; Mathlib follows the existing proof lineage. Promote only after the text contract is stable, a pure model plus conformance traces exist, the proof pin is bumped and the owner approves. | 2026-11-14 | [Papers contract](papers/README.md), [GUI testing](gui_testing.md), [ideas GX-I050](ideas.md), `src/gui/element/text.c` |
| S-019 | GPU differential / conformance lab | not implemented; no plan | A CPU-reference versus GPU-output differential harness that classifies mismatches as spec-allowed variance, undefined behavior or a likely driver bug, rather than treating every pixel delta as an engine defect. Start with one bounded effect (TAA jitter/resolve, sRGB sampling or a small PBR lobe), a CPU oracle independent of the shader, a tolerance/region policy and a fixed capture contract; run the same scene on at least two vendor/driver stacks and retain raw outputs. This is a lab, not a claim that gX passes a conformance suite: it must not import proprietary conformance material or reverse-engineer drivers, and hardware coverage is the main cost. Hard problems: floating-point/rasterization rules, texture filtering, precision, undefined behavior, driver-specific extensions and test-matrix maintenance. Promote only with a named effect, an accepted tolerance policy, hardware coverage or an accepted gap, and owner approval. | 2026-11-14 | [Backend study](backends.md), [GPU audit](gfx_audit_2026-11.md), [ideas GX-I024](ideas.md) |
| S-020 | Deep-water / underwater rendering | not implemented; no plan | A rendering/medium tier, not an ocean or 3D-fluid solver. Current water is a bounded shallow pool with a surface-only underwater branch (`water.frag`: Snell's window, hardcoded fog, analytic sun shaft) and screen-space god rays (`gfx_godray_gen.frag`: four sky-masked taps toward the sun); there is no global underwater medium, caustics or volumetric shafts. Candidate tiers: **(1) underwater medium** as an HDR postprocess before the display transform — per-channel Beer-Lambert absorption plus in-scatter using scene depth and a camera-below-surface predicate, with a clean waterline transition; **(2) underwater light shafts** — first reuse the existing god-ray pass masked to the underwater region and driven by the refracted sun direction, then a bounded half-resolution raymarch through the water volume with shadow/geometry occlusion and exponential attenuation (reuse the fog-volume producer/blend if it fits); **(3) surface-from-below** — total internal reflection, Snell's window and wave distortion; **(4) caustics** as a separate projected/screen-space layer, not part of the shaft pass; **(5) physics depth cues** — local surface height for buoyancy, pressure/drag/currents, with full 3D fluid left to S-012. Constraints: GL 3.3 baseline and half-res bounded passes, no default change, opt-in lab; gates need a Beer-Lambert CPU reference, camera-crossing/waterline cases, shaft occlusion and no-shaft controls, exact repeat, NaN/energy checks, a visible-effect capture and a frame/VRAM budget. "Deep" means water depth/medium, not a deep-ocean simulation. | 2026-11-19 | User idea 2026-11-19, GX-I059, S-012, `src/renderer/water.c`, `resources/shader/water.frag`, `src/renderer/gfx/godray.c`, `resources/shader/gfx_godray_gen.frag`, `src/renderer/gfx/fog_volume.c` |
| S-021 | Langlands-like unifying GFX calculus | not implemented; no plan | An exploratory specification layer for graphics systems, borrowing only the *shape* of the Langlands program (a web of correspondences between apparently different representations) as a metaphor, not its number theory. Candidate cores: **(a) radiance/transport query** — direct light, shadows, IBL, SSR, planar reflections, SSGI and fog/volume in-scatter as one typed transport interface with explicit visibility and scattering kernels; **(b) field/representation dictionary** — height↔normal, depth↔position, SH↔cubemap↔irradiance, ray↔raster, tangent↔world normals, with round-trip and invariant laws; **(c) resampling/footprint algebra** — TAA, FXAA, bloom, DOF, mipmaps and upscaling as sample/reconstruct operators; **(d) typed pass/resource graph** — composition, ownership and the display boundary. Deliverable is a correspondence table, idealized Lean laws and differential gates, not a renderer rewrite or a forced single implementation. Every "derived" feature must state its approximation and assumptions; GPU/driver behavior remains external. Non-goals: replacing the GL 3.3/raylib path, claiming exact derivation of every effect, or accepting performance regressions. First promotion candidate: one measured pair (for example SSR/planar/IBL reflection radiance, or TAA/DOF resampling) sharing a typed interface with a CPU oracle and an A/B gate. Revisit only with a named pair, a measured clarity/performance win and owner approval. | 2026-11-19 | User idea 2026-11-19, GX-I103, S-016, `docs/gfx_pipeline_contract.md`, `docs/reflection_normal_contract.md` |

<!-- [ai: idea=S-022] optional custom C dialect / compiler extensions speculative entry. -->
| S-022 | Optional custom C dialect / compiler extensions | not implemented; no plan | An optional external experiment for gX-aware C syntax/diagnostics without making a custom compiler a production dependency. Distinct from S-017 stable C ABI: lowering must still emit standard C declarations, types, layout and calling conventions; the module export list is curated/append-only ABI v2 (Linux dynamic list vs Windows broad exports), general stable C ABI is still speculative, Lean source-drift guards are not formal translation proofs, and type/static analysis relies on ordinary TUs/compile DB. Feasibility tiers from the read-only GPT-6.3 Astra assessment: header macros/attributes (high, stock-C compatible, best first experiment); optional libclang diagnostic checker (high, extends the type-audit architecture without changing output); deterministic source-to-source translator (moderate, emits reviewable GNU11 C with stable paths and no mandatory runtime); optional GCC diagnostic plugin (moderate, pin GCC version/plugin headers and isolate the build; independent Clang/MinGW coverage still needed); mandatory custom frontend/semantic dialect (low, poor production dependency). Stock GCC/Clang/MinGW/archive builds must remain possible with the extension disabled; no new syntax initially. Candidate first prototype: an external diagnostic pass for one bounded rule (for example gX bool-return identity or checked allocation-result handling) tested with ordinary C fixtures against the existing libclang audit. Before generated/dialect code enters the engine: C/C++ layout/ABI/exports/ABI-handshake/module-load compatibility; deterministic generated sources/artifacts across extraction paths; positive/negative fixtures, sanitizers, math/source guards; compile DB/static analysis/census/attribution/proof guards inspect actual compiled C; unchanged Lean payload/BSS/performance caps. Poor fit as a mandatory production dependency or GCC fork. Revisit only with a named bounded experiment and owner approval. | 2026-12-21 | User discussion 2026-12-21, read-only GPT-6.3 Astra compiler audit, GX-I268, S-017, [C ABI notes](c_abi.md), [static analysis](static_analysis.md) |

### NP-hard candidate queue (S-010)

These are optimization problems, not claims that the current engine is doing
them badly. Most already have practical heuristics; the lab would measure how
far those heuristics are from a small exact solution.

- **Render-graph / pass scheduling** — precedence and resource hazards plus
  target reuse; list scheduling vs exact for small graphs.
- **Draw-call batching / instance grouping** — bin packing and clustering.
- **Atlas / lightmap / tile packing** — 2D rectangle and bin packing.
- **Shadow-casting light and light-list selection** — set cover or knapsack
  under a shadow/light budget.
- **LOD and budgeted mesh selection** — multiple-choice knapsack under
  triangle/VRAM limits; simplification itself stays heuristic.
- **Shader permutation / feature selection** — set cover or knapsack under
  variant and build-time budgets.
- **Visibility / occlusion set selection** — set cover; single-ray visibility
  is not NP-hard, so state the problem precisely.
- **Frame-task scheduling** — precedence-constrained multiprocessor
  scheduling.
- **Multi-agent / coverage navigation** (ENPC) — collision-free multi-agent
  planning or coverage, not single-agent shortest path.
- **Gate/test selection under a time budget** — knapsack or set cover.
- **Optimal BVH/tree construction** — exact optimal trees are combinatorial;
  production builders use greedy SAH-style heuristics.

### AAA / next-gen candidate tiers (S-016)

- **Already approximated in gX:** PBR materials, directional/point shadows, CSM,
  SSR, SSGI, TAA, GTAO, bloom, IBL, fog and volumetrics. Improve these before
  adding a new system.
- **Plausible opt-in GL 3.3/4.x:** GPU-driven culling and indirect draws,
  compute clustered lighting, GPU occlusion, mesh shaders (GL 4.6/extensions),
  virtual texturing, shader-based temporal upscaling, and screen-space or
  texture-space subsurface scattering. SSS should start with a preintegrated
  skin LUT or a thickness/diffusion blur, not a full BSSRDF; it needs a
  thickness source, a bounded blur radius and a no-light-leak/energy fixture.
  Each candidate needs a fallback and a measured win.
- **Out of the raylib-only/lean scope:** hardware ray tracing (no GL standard;
  Vulkan/DXR), DLSS/NGX-class upscaling and frame generation (vendor SDKs),
  Nanite-like virtualized geometry and Lumen-like full dynamic GI. These are
  reference directions, not near-term gX features.

## Template

```text
ID: S-###
Idea / search terms:
Status: speculative / parked / declined
Why it is hard:
Clean-room constraints:
What would promote it:
Revisit only if:
```

## Promotion

Promotion is a separate decision and the only way an entry becomes scope.
Create a `GX-I###` entry in [`ideas.md`](ideas.md), name the smallest contract
and gate, record the lean/performance cost, and update the relevant scope
document if the supported target/product surface changes. Until then, do not
add runtime code, resources, scenes or public claims for a speculative entry.
