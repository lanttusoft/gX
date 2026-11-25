<!-- //ai: GX-I121 compute-shader admission slice; GX-I122 adds row FFT. -->
# Compute shader admission

Status: beta slice, GX-I121 plus the GX-I122 lab. This document pins the
compute assets, not the whole GL 4.3 feature path. Actual GPU
dispatch/parity remains `make compute-feature-check` and
`make row-fft-compute-check`.

## Assets

| Shader | Version | Workgroup | Bindings | C consumer |
| --- | --- | --- | --- | --- |
| `light_cull.comp` | 430 | 1×1×1 | SSBO 1, image 1 (`rg32ui`) | `clusters.c` |
| `oracle_gpu.comp` | 430 | 8×8×1 | image 0/1 (`rgba16f`), SSBO 2/3/4 | `oracle_gpu.c` |
| `gfx_particle_update.glsl` | 430 | 64×1×1 | SSBO 0 | `particle.c` |
| `row_fft_lab.comp` | 430 | 256×1×1 | image 0 (`rgba32f`, read), image 1 (`r32f`, write) | `analog/row_fft.c` |

The C side must match:

- `clusters.c`: projected-light SSBO 1, grid image 1, dispatch
  `tilesX × tilesY × 1`, and the `GX_COMPUTE` build guard with the CPU path
  otherwise.
- `oracle_gpu.c`: scene/accumulation images 0/1, triangle/BVH/index SSBOs
  2/3/4, dispatch `ceil(width/8) × ceil(height/8) × 1`, and the
  `hasCompute && hasSSBO` gate. The opt-in M9 reference
  (`GX_T_ORACLE_GPU_REFERENCE`) replaces the full-resolution HDR image and
  runs a bounded perfect-mirror chain; it is independent of the M5/M8 hooks.
- `particle.c`: particle SSBO 0, dispatch covering
  `[emitOffset, emitOffset+count)` in 64-wide groups, and the explicit
  “GPU path unavailable (no compute)” fallback.
- `analog/row_fft.c`: source image 0 (`rgba32f`), luma image 1 (`r32f`), one
  256-thread workgroup per scanline (`height × 1 × 1`), the `hasCompute`
  gate and the `CPU fallback` branch. The compose fragment shader recombines
  filtered luma with chroma that is horizontally blurred, delayed and
  ghosted; the CPU path uses the same compose shader.

## Gate

```bash
make compute-shader-check
```

It runs unit controls, checks version/workgroup/binding facts against the
table, greps the exact C binding/dispatch/fallback contract, and compiles each
asset offline with `glslangValidator -S comp`. It does not create a GL context,
dispatch a kernel or claim driver conformance.

`make row-fft-compute-check` is the execution lane for `row_fft_lab.comp`: it
builds `build/compute` with `GX_COMPUTE=ON`, runs the analog FFT mode, requires
the compile/ready/GPU markers, and compares the GPU compose capture against the
CPU oracle (mean ≤ 0.05, max ≤ 2 LSB, changed ≤ 2%). Both captures must differ
from the raw testcard, so a silent fallback cannot pass.

The static contract is intentionally narrow: changing a binding requires
changing the shader, the C site and this table together. A change that only
makes the shader compile but leaves the C binding stale fails the gate.
