# Shader program cache

<!-- //ai: agent-drafted contract for the GL program-binary cache. -->

The renderer compiles GLSL at load time. On a cold start the driver's
compile/link step dominates shader loading; the cache stores the linked
program binary and skips that step on later runs.

## Key

A cache entry is valid only for the exact inputs that produced it:

- the **processed** vertex and fragment sources (includes and defines are
  already expanded, so a shader edit or a quality/feature-define change
  produces a different key),
- the GL renderer and version strings (driver identity),
- the compiler mode (desktop GLSL, GLES, legacy GLSL level, Vulkan),
- the cache format version.

The key is a 64-bit FNV-1a hash. Editing a shader file, changing an include,
changing a define, updating the driver or bumping the cache version all
invalidate the entry; a stale binary cannot shadow new source.

## Storage

- Directory: `gx_shader_cache/` under the engine working directory, or
  `GX_SHADER_CACHE_DIR` when set. Audit/gate runs point this at a disposable
  tmpfs cache instead of the repository tree.
- File: `<key>.bin`, with a small header (magic, format version, driver hash,
  key, program-binary format, length) before the driver blob.
- The directory is local scratch state, gitignored and never shipped.
- Entries are capped at 8 MiB. Corrupt, truncated, mismatched or
  link-failing entries are deleted and the shader is compiled normally.

## Fallback

The cache is an optimization, not a dependency. When the driver does not
advertise `GL_ARB_get_program_binary` (or the GLES equivalent), or the load
fails, the normal compile path runs and the frame is unchanged.

## Hooks

| Variable | Effect |
| --- | --- |
| `GX_NO_SHADER_CACHE=1` | Disable cache reads and writes for the run |
| `GX_SHADER_CACHE_DIR=<path>` | Override the cache directory (audits use tmpfs) |
| `GX_SHADER_TIME=1` | Log `SHADER_TIME: <fragment> <ms> (compiled\|binary cache)` per shader |

The timing hook is diagnostic only; it is not part of the gate contract.

## Verification

`scripts/shader_cache_check.py` runs the same scene twice — once cold with
the cache directory removed and once warm — and requires:

- at least one `binary cache` hit on the warm run,
- the cold and warm captures to match within the usual image tolerance,
- the warm total shader time to be lower than the cold total.

The check also corrupts the 32-byte header of every entry and, separately,
the payload, then reruns. Each invalid arm must compile more shaders than the
warm run, keep the frame within tolerance, and republish valid entries; a
link-failing binary is deleted and recompiled.

The cache-hit path repopulates the raylib custom-shader location table,
including `vertexBoneIndices`, `vertexBoneWeights`, `instanceTransform` and
`boneMatrices`, matching `LoadShaderFromMemory`. The source contract is pinned
by `scripts/test_shader_cache_contract.py` and runs in check/check-fast.

The speed ratio is advisory (machine load varies); the image, hit, invalid-
binary and republish requirements are strict. Run it with
`make shader-cache-check`.

Reference measurement (GTX 1060 6 GB, editor preset, 46 shaders):

| Run | Shader time |
| --- | ---: |
| Cold (cache removed) | 7,266 ms |
| Warm (binary cache) | 134 ms |

The cold and warm captures matched exactly (mean absolute difference 0.00).
Most of the win is the driver's GLSL compile/link, which the cached program
binary skips entirely.
