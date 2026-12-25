# Hardware requirements

<!-- [ai: idea=GX-I301, reason="accurate tier/context/renderer and startup diagnostics"] -->
gX targets a modern OpenGL stack. The tiers below are **feature levels** the
engine classifies at runtime (`--hw-report`); the example hardware is guidance
for planning, not a support list. A tier is a capability report, not a
performance or compatibility certification. Performance bands are measured
separately in [`minimum_hardware.md`](minimum_hardware.md) — notably, the
shipped default showcase needs a GTX 1060 6 GB class GPU for 60 fps at
1024x768. Context and startup failures are covered below.

## Tiers

| Tier | Requires (detected capabilities) | Unlocks | Example hardware |
| --- | --- | --- | --- |
| **below minimum** | — | not supported: no GLSL 3.30 (desktop) / 3.00 (ES) or no framebuffer objects | GL 2.x / ES 2.0-era GPUs |
| **minimum** | desktop GL 3.3 / GLSL 330 (opt-in Linux ES 3.2 target; see [`backends.md`](backends.md)) + FBOs | forward renderer, GUI/editor, demo scenes when the standard shader is admitted (16-unit GPUs need the opt-in low-sampler preview for the full standard shader), raymarch at low render scale | Intel HD 4000, GTX 460, Radeon HD 5000 |
| **standard** | compute + SSBO (GL 4.3 / `ARB_compute_shader`), or the desktop GL 4.2+ raster path (raster branch does not imply compute) | compute-tier paths (GPU light culling, compute effect gates), raymarch at mid render scale | GTX 750 Ti, RX 550, Iris Xe |
| **recommended** | full desktop set: compute + SSBO + bindless + cube-map arrays + tessellation | the whole engine plus raymarch at render scale 1.0 with every shader feature | GTX 1060 6GB, RX 580, Arc A380 and up |

Notes:

- The default desktop build requests an OpenGL **3.3 core** context; the
  opt-in `GX_COMPUTE` profile requests 4.3 core. The `GX_GL30/31/32_CONTEXT`
  hooks request a 3.x any-profile context and `GX_GL43_CONTEXT` requests 4.3
  core for experiments. `GX_DUMP_CAPS=1` reports the live profile
  (`RHI_CAPS context profile=...`). The opt-in `GX_GLES` target is a headless
  GLES 3.2 loader/context gated on EGL-surfaceless Mesa software; windowed ES
  is disabled because NVIDIA/Xwayland reset KWin locally, and the program
  must not create an ES window.
- The GL version string may read `3.3` even when the driver exposes every
  ARB extension. The classifier therefore uses probed capability flags, not
  the version string: `bindless` requires the extension plus its resolved
  entry points, and `fbo`/`transformfeedback` come from context level or
  extension probes. The educational `GX_GL_LEVEL` ladder
  (`docs/architecture.md`) can force lower policy levels to test forward
  compatibility.
- `renderer_class` is a renderer-string heuristic, not an acceleration
  probe: `software` matches known software rasterizers (llvmpipe, softpipe,
  swrast, software, SwiftShader, Basic Render Driver, GDI Generic), `hardware`
  means any other nonempty renderer string, and `unknown` means no renderer
  string. It does not change tier, defaults or presets.
- The full standard shader declares up to 32 sampler uniforms (26 active at
  Low) on fixed units up to 31 (`src/renderer/gfx/constants.h`); the opt-in
  low-sampler preview reduces that to 15 active samplers on units 0-15. The
  report's `texture_units` is the combined GL limit (often much higher on
  NVIDIA).
- VRAM/CPU guidance: 2 GB + any 2015-era dual/quad-core covers the minimum
  tier at 1080p; 4 GB+ for HDR/bloom-heavy presets; 6 GB+ and a discrete GPU
  for raymarch at 1.0 render scale.
- Raymarch cost scales with `parameters.renderScale` (the module renders at a
  fraction of the window and upscales). Measured on GTX 1060 6GB at 1024x768
  with `make raymarch-benchmark` (GPU draw p50): 0.25 → 0.63 ms, 0.35 → 1.06,
  0.5 → 1.57, 0.75 → 2.73, 1.0 → 4.44; terrain is ~76% of the default row and
  objects ~40%. These numbers are advisory and host-specific.

## Runtime report

```text
./build/gX_build --hw-report          # or GX_HW_REPORT=1
HW_REPORT: vendor="..." renderer="..." version="..." glsl="..."
HW_REPORT: gl=4.6 es=0 shader=460
HW_REPORT: flags compute=1 ssbo=1 bindless=1 tess=1 ...
HW_REPORT: limits texture_units=32 texture_size=32768 color_attachments=8 uniform_components=4096
HW_REPORT: renderer_class=hardware
HW_REPORT: tier=recommended reason="full feature set: ..."
```

The tier reason names the deciding rule: **below-minimum** names the missing
GLSL version and/or framebuffer-object requirement (with the detected shader
model when the shader level fails), **standard** distinguishes
`compute + SSBO` from the desktop GL 4.2+ raster path, and **minimum** reports
the unavailable compute+SSBO tier.

`make hw-report-check` runs the report under the hidden audit window, validates
the block, and cross-checks the tier against the same rules; the classifier
itself is unit-tested headlessly (`HW TESTS: all passed` in `--test-only`,
part of `make check`).

`--hw-report` needs a working context, so it cannot describe a launch that
failed before context creation. Before window creation the backend logs the
requested context (`Backend: InitWindow(...) requesting desktop OpenGL 3.3
core`); when creation fails it names the unavailable context, points at the
preceding GLFW error for driver detail, and prints the graphical-session/driver
check plus `--test-only` for CPU tests. The failure still exits nonzero without
committing settings. Local [`gx_diagnose.py`](diagnostics.md) keeps a missing
hardware block `unavailable` and records a coarse `startup_failure` class
(`no_display`, `context_failed`, `glfw_init_failed`, `forced_failure`).

## Virtual GPU lab

Diagnostic builds (compiled out of `GX_LEAN_RELEASE`) accept
`GX_VIRTUAL_GPU=<profile>` to clamp the detected RHI caps to a tech-spec
profile, and `GX_VIRTUAL_VRAM_MB=<mb>` to set a synthetic render-target/
shadow budget. This is a local hypothesis tool, not a real device, driver or
FPS measurement; it never changes defaults, presets, quality policy or saved
settings.

| Profile | Nominal clamp (upper bound on real caps) | VRAM budget |
| --- | --- | ---: |
| `gl33-floor` | GL 3.3, 32 combined / 16 fragment units, 8K texture, 1K uniforms, 4 attachments, no compute/SSBO/bindless/tessellation/cube-array/immutable storage | 1024 MB |
| `hd4000-1gb` | GL 4.2 raster, 16 fragment units, 16K texture, 1K uniforms, no compute/SSBO/bindless, tessellation/cube-array enabled | 1024 MB |
| `gtx750ti-2gb` | GL 4.4, full feature flags, 128 combined / 32 fragment units, 16K texture, 4K uniforms | 2048 MB |
| `gtx950-2gb` | GL 4.5, full feature flags, same 128/32-unit and 2 GB nominal limits | 2048 MB |
| `gtx1050-2gb` | GL 4.5, full feature flags, same 128/32-unit and 2 GB nominal limits | 2048 MB |
| `rx550-2gb` | GL 4.5, full feature flags, same 128/32-unit and 2 GB nominal limits | 2048 MB |
| `gt210-512mb` | GL 3.3 raster, 96 combined / 32 fragment units, 8K texture, 1K uniforms, 8 attachments, no compute/SSBO/bindless/tessellation/cube-array/immutable storage | 512 MB |
| `gt420-1gb` | GL 4.2 raster, 96 combined / 32 fragment units, 16K texture, 1K uniforms, tessellation/cube-array/immutable/BPTC enabled, no compute/SSBO/bindless/layered shadows | 1024 MB |
| `hd7750-1gb` | GL 4.2 raster, 32 combined / 16 fragment units, 16K texture, 1K uniforms, tessellation/cube-array/immutable/BPTC enabled, no compute/SSBO/bindless/layered shadows | 1024 MB |
| `hd5770-1gb` | GL 4.4/compute stress hypothesis (driver-dependent; verify real caps), 32 combined / 16 fragment units, 16K texture, 1K uniforms, tessellation/cube-array/immutable/BPTC enabled, no bindless/layered shadows | 1024 MB |
| `uhd620-2gb` | GL 4.5, compute + SSBO, 128 combined / 32 fragment units, 16K texture, 4K uniforms, tessellation/cube-array/immutable/layered shadows/BPTC enabled, no bindless | 2048 MB |

Clamps only lower what the running context reports (`min`/logical AND); a
profile can never raise an unsupported capability. The context profile is
still the real one, so a GL 4.2 profile needs a host context that can request
it (for example `GX_GL43_CONTEXT=1` where supported). `GX_VIRTUAL_VRAM_MB`
overrides the profile budget and works without a profile (`virtual_gpu=none`).
Invalid values and unknown profile names log a warning and leave real caps
unchanged. Named card profiles are conservative nominal clamps, not exact
driver property dumps; check `--hw-report` on the real card first.

```text
GX_VIRTUAL_GPU=gl33-floor ./build/gX_build --title --hw-report
HW_REPORT: virtual_gpu=gl33-floor vram_mb=1024 simulated=1
HW_REPORT: tier=minimum reason="... compute+SSBO tier unavailable"
RT_VIRTUAL: denied target ... (when the synthetic budget is exceeded)
POINT_SHADOW: virtual budget denied ... (placeholder remains usable)
```

The report adds `HW_REPORT: virtual_gpu=<profile|none> vram_mb=<mb>
simulated=1` and `GX_DUMP_CAPS=1` adds `RHI_CAPS virtual profile=...
vram_mb=... simulated=1`; most `RHI_CAPS` live limit queries still show the
host driver's raw limits (anisotropy may be clamped, and `uniform_components`
is the vertex-uniform limit), while `HW_REPORT limits`, tier/flags and the
`RHI_CAPS hardware` flags show the clamped engine caps. `GX_COMPUTE=ON`
builds still compile their compile-time GLSL 430/SSBO paths under a virtual
GL 3.3 profile; use a raster build for GL 3.3-floor shader/compute evidence.
`scripts/gx_diagnose.py` flags simulated attempts
with a `simulated_gpu` finding and `H_VIRTUAL_GPU` hypothesis. A denied render
target is unloaded and reported `RT_VIRTUAL: denied target`; a denied point
shadow array keeps its existing placeholder usable. Use these probes to test
capability admission, fallback and cleanup—not to claim real hardware support
or frame rates.

### Proposed real-hardware reference matrix

The proposed physical cards for the next measurement pass are listed below.
No physical weak/used GPU is available to the current automated environment, so
these entries are targets, not measured support or performance claims. Keep
the GTX 1060 6 GB as the reference anchor and use the named simulator profiles
only for capability and VRAM-budget pre-checks.

| Vendor | Card | Nominal class / memory | Simulator profile | Role in the pass |
| --- | --- | --- | --- | --- |
| NVIDIA | GTX 750 Ti 2 GB | Maxwell GM107, GL 4.4+ class, 2 GB GDDR5 | `gtx750ti-2gb` | Primary older NVIDIA candidate; compare against the GTX 1060 anchor |
| NVIDIA | GT 420 1 GB | Fermi GF108, conservative GL 4.2 raster class, 1 GB GDDR3 | `gt420-1gb` | Older discrete NVIDIA raster/VRAM tier (2 GB variants: `GX_VIRTUAL_VRAM_MB=2048`) |
| NVIDIA | GT 210 512 MB | Tesla GT218, GL 3.3, 512 MB DDR3 | `gt210-512mb` | Feature-floor, old-driver and low-VRAM stress; not a 60 fps target (1 GB variants: `GX_VIRTUAL_VRAM_MB=1024`) |
| AMD | Radeon RX 550 2 GB | Polaris 12, GL 4.5 class, 2 GB GDDR5 | `rx550-2gb` | Modern low-end AMD discrete baseline |
| AMD | Radeon HD 7750 1 GB | GCN 1.0 Cape Verde, conservative GL 4.2 raster class, 1 GB GDDR5 | `hd7750-1gb` | Older AMD 1 GB card and 16-fragment-unit shader stress |
| AMD | Radeon HD 5770 1 GB | TeraScale 2 Juniper, old driver-dependent GL class (the profile is a conservative GL 4.4/compute stress hypothesis, not a driver dump), 1 GB GDDR5 | `hd5770-1gb` | Pre-GCN AMD driver/compatibility and 16-fragment-unit stress; record the real `--hw-report` |
| Intel | HD Graphics 4000 | Ivy Bridge GT2 iGPU, GL 4.0/4.2 driver-dependent, 1 GB shared budget | `hd4000-1gb` | Old iGPU minimum-tier example |
| Intel | UHD Graphics 620 | Kaby Lake-R/Whiskey Lake GT2 iGPU, GL 4.4-4.6 driver-dependent, 2 GB shared budget | `uhd620-2gb` | Common low-end laptop iGPU |

Suggested physical order: first GTX 750 Ti, RX 550, UHD Graphics 620 and HD
Graphics 4000 for old discrete/laptop coverage; then GT 420 and HD 7750 for
1 GB raster-tier behavior; then GT 210 and HD 5770 for feature-floor,
old-driver and VRAM stress. Record the real `--hw-report`, driver/GL limits,
first correct frame, editor/picking/reload behavior, and 30/60 fps only from
the benchmark harness. The simulator clamps do not model shader throughput or
driver performance.

<!-- [ai: idea=GX-I301, reason="opt-in low-sampler standard shader preview"] -->
## Low-sampler standard shader preview

Development builds accept `GX_LOW_SAMPLER_FRAG=1` to compile only
`resources/shader/standard.frag` with `QUALITY=0` forced and guarded optional
sampler uniforms omitted. The linked interface drops from 26 active samplers
at Low (32 declared) to 15 required material, shadow, cubemap and light-grid
samplers, and the fixed units are compacted into 0-15 for this preview, so it
fits a 16-fragment-unit context such as `gl33-floor` or `hd4000-1gb`. The
omitted optional paths are planar owner/depth, reflection texture, terrain
albedo/detail, lightmap, probe proxy sky, second probe cube, SSAO, contact
shadow and cookie atlas; their existing disabled/none/unlit values are used
when the preview is selected.

```text
GX_VIRTUAL_GPU=gl33-floor GX_LOW_SAMPLER_FRAG=1 GX_T_SAMPLER_AUDIT=1 \
  ./build/gX_build --gfx --screenWidth 640 --screenHeight 480
LOW_SAMPLER: reduced standard shader interface (fragment_units=16 active<=15)
PROGRAM_SAMPLER: label=resources/shader/standard.frag program=... name=... unit=...
```

The hook is opt-in and defaults off: unset or `GX_LOW_SAMPLER_FRAG=0` keeps
the full standard shader (which is still rejected at 16 fragment units). It
only changes the injected define for `standard.frag`, the env hook is compiled
out of `GX_LEAN_RELEASE`, and it does not change defaults, presets, quality
policy, saved settings or capable-GPU output. Use it to validate admission
and the first frame on limited-unit profiles; it is a diagnostic preview, not
real weak-GPU compatibility or frame-rate evidence.

<!-- [ai: idea=GX-I301, reason="opt-in reversible low-GPU preview profile"] -->
## Low-GPU preview profile

Development builds accept `GX_LOW_GPU_PREVIEW=1` for an opt-in, reversible
low-end runtime preview. It is off by default and compiled out of
`GX_LEAN_RELEASE`; unsetting it restores normal startup with no saved
settings, preset, quality-policy or default change. While active it forces:

- LOW shader quality (`QUALITY=0`), which also selects the 15-sampler
  low-sampler `standard.frag` interface with its fixed units compacted into
  0-15, bilinear filtering and no MSAA;
- render-target diet, bloom and optical HDR effects off, no SSR, SSAO/SSGI,
  TAA, point or layered shadows, volumetric fog, DOF, motion blur, god rays,
  lens flare, diffraction, planar reflections, cookies, environment
  ambient/IBL generation, per-model reflection sampling, occlusion culling or
  bindless textures. The display intermediate, shared reflection cubemap and
  scratch targets required by enabled fog or particles remain allocated, and
  enabled water can still trigger its cubemap/refraction capture;
- automatic PBR medium-quality escalation suppressed, so LOW quality stays
  effective, and auto-exposure metering off (no luminance readback);
- sun shadows, distance fog, sky, FXAA, particles/water/decals and the rest
  of the scene remain available. Pass `--renderScale 0.5`/`0.75` or a smaller
  window to lower resolution.

One status line is logged on first use (`LOW_GPU_PREVIEW: active (...)`), and
the state is re-applied each frame so showcase defaults and runtime toggles
cannot re-enable the disabled effects while the hook is set. The editor locks
its quality controls while the preview is active, and preset saves are refused
with an explanatory status so the effective preview state is never persisted
into authored presets. Forced Mesa llvmpipe (`__GLX_VENDOR_LIBRARY_NAME=mesa`,
`LIBGL_ALWAYS_SOFTWARE=1`, `GALLIUM_DRIVER=llvmpipe`) is exercised by
`scripts/hw_report_check.py` under `hd7750-1gb`: the probe must report
`renderer_class=software` and the `software=1` hardware flag, admit the
compacted 15-sampler interface, show no high/error GL diagnostics and render a
valid 320x240 smoke frame. That is a bounded software-GL diagnostic check; the
default showcase still cannot host llvmpipe. It is a diagnostic preview for
the reference profiles above—not compatibility or frame-rate evidence—and
real weak/used-GPU measurements are still required.

```text
GX_VIRTUAL_GPU=hd7750-1gb GX_LOW_GPU_PREVIEW=1 ./build/gX_build --gfx \
  --screenWidth 640 --screenHeight 480 --renderScale 0.75
LOW_GPU_PREVIEW: active (preset=0 quality=0 msaa=0 rt_diet=1 ...)
```

<!-- [ai: GX-I185 parallel raylib/RHI GL report] -->
## Parallel raylib diagnostics

`GX_DUMP_CAPS=1` (debug builds) adds RHI context/framebuffer/limit detail and a
read-only raylib snapshot beside it:

```text
RHI_CAPS context profile=core flags=0x0 forward=0 debug=0
RHI_CAPS framebuffer samples=0 sampleBuffers=0 double=1 stereo=0
RHI_CAPS limits2 maxSamples=32 vertexAttribs=16 arrayLayers=2048 ...
RAYLIB_GL: compiled=3.3 es=0 gpuReady=1 fbCache=320x240 render=320x240 ...
RAYLIB_GL: state activeFbo=0 defaultShader=3 defaultTexture=1 ...
RAYLIB_GL: support ... compute=0 ssbo=0 aniso=16.00 raylibDepthBits=32
RAYLIB_GL: compare api=3.3/3.3 es=0/0 fbCache=320x240 viewport=320x240 fbo=0/0 \
  compute=0/1 ssbo=0/1 instancing=1/1 aniso=16.00/16.00
```

The two sources are intentionally not normalized. raylib reports the profile
it was compiled for and its own `ExtSupported` flags; the RHI reports the live
context, extension/entry-point probes and the `software` renderer-class bit on
its `RHI_CAPS hardware` line (`1` = same heuristic as `renderer_class=software`).
The `fbCache` pair is raylib's cached default
framebuffer versus the live GL `viewport`, so a mid-frame sub-viewport can
legitimately differ. The `fbo` pair is two live
`GL_DRAW_FRAMEBUFFER_BINDING` reads (raylib and RHI) and should match. A
visible mismatch is evidence to investigate, not an automatic failure. The report is debug-only and compiled out of
`GX_LEAN_RELEASE`; use it for portability and bug-report triage, not as a
runtime feature switch.

## Gates

- `make hw-report-check` — runtime report + tier consistency + virtual-GPU
  clamp/VRAM-budget + low-sampler preview admission + classifier tests.
- `make raymarch-benchmark` / `make raymarch-benchmark-check` — raymarch cost
  rows and the resolution-scaling trend.
- `make gfx-benchmark` / `make gfx-benchmark-reference-check` — the renderer's
  CPU/GPU benchmark and the host-pinned reference budgets.
