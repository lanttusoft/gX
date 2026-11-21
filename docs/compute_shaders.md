<!-- //ai: GX-I121 compute-shader admission slice. -->
# Compute shader admission

Status: first slice, GX-I121. This document pins the three compute assets, not
the whole GL 4.3 feature path. Actual GPU dispatch/parity remains
`make compute-feature-check`.

## Assets

| Shader | Version | Workgroup | Bindings | C consumer |
| --- | --- | --- | --- | --- |
| `light_cull.comp` | 430 | 1×1×1 | SSBO 1, image 1 (`rg32ui`) | `clusters.c` |
| `oracle_gpu.comp` | 430 | 8×8×1 | image 0/1 (`rgba16f`), SSBO 2/3/4 | `oracle_gpu.c` |
| `gfx_particle_update.glsl` | 430 | 64×1×1 | SSBO 0 | `particle.c` |

The C side must match:

- `clusters.c`: projected-light SSBO 1, grid image 1, dispatch
  `tilesX × tilesY × 1`, and the `GX_COMPUTE` build guard with the CPU path
  otherwise.
- `oracle_gpu.c`: scene/accumulation images 0/1, triangle/BVH/index SSBOs
  2/3/4, dispatch `ceil(width/8) × ceil(height/8) × 1`, and the
  `hasCompute && hasSSBO` gate.
- `particle.c`: particle SSBO 0, dispatch covering
  `[emitOffset, emitOffset+count)` in 64-wide groups, and the explicit
  “GPU path unavailable (no compute)” fallback.

## Gate

```bash
make compute-shader-check
```

It runs unit controls, checks version/workgroup/binding facts against the
table, greps the exact C binding/dispatch/fallback contract, and compiles each
asset offline with `glslangValidator -S comp`. It does not create a GL context,
dispatch a kernel or claim driver conformance.

The static contract is intentionally narrow: changing a binding requires
changing the shader, the C site and this table together. A change that only
makes the shader compile but leaves the C binding stale fails the gate.
