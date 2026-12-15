<!-- //ai: prepared static map viewing contract and dynamic-preview labeling. -->
# Prepared static maps — dynamic preview

gX can load a prepared, static, triangular GLB converted from a Source-style
map and render it with the normal GFX pipeline. This is a **dynamic preview**:
lighting comes from the authored scene sun/ambient plus the GLB's
`KHR_lights_punctual` point and spot lights at runtime. It is not a BSP/PVS
runtime, does not execute Source entities or shaders, and does not reproduce
Source lighting, fog controllers or lightmaps unless a static lightmap is
explicitly baked and bound.

Use the label **dynamic preview** in notes and screenshots unless a specific
prepared scene/profile has its own reference-matched evidence. Do not call
metadata/import success visual parity or release certification.

## What the loader reports

The GLB metadata pass logs a one-line lighting label and the light budget:

```text
GLB: lighting=dynamic-preview lightmapUV2=no staticLightmap=no
GLB: light budget eligible=42 vacancies=32 shaderLimit=32 created=32 source=49
GLB: skipped 7 directional lights from local light slots
GLB: skipped 10 point/spot lights over the 32-slot upload budget
```

- `lightmapUV2` reports **source coverage**: `yes` when every source mesh
  primitive has `TEXCOORD_1`. Runtime lightmap use additionally requires
  native mesh UV2 (`texcoords2`), a valid used `lightmapID` slot whose texture
  loads, a bound sampler and nonzero strength; an unbaked or unused UV2 layer
  can still contribute nothing.
- `staticLightmap` reports configuration only: `yes` when the preset enables
  `params.hasLightmap` with `params.lightmapID >= 0`, not proof that the atlas
  loaded or contributes. The Surface panel therefore says "static lightmap
  configured" rather than claiming active baked lighting.
- In the GFX editor, selecting a loaded GLB model shows the same
  dynamic-preview/static-lightmap status in the surface panel (authoring
  builds).
- The diagnostics describe the current scene, not a lighting-equivalence
  promise.

## Preparation recipe

1. **Export one evaluated static scene.** Bake modifiers/curves/instances as
   needed, freeze poses, record the exporter/version and keep a companion
   inventory of used objects, materials, textures, lights and exclusions.
   Keep the original map file intact.
2. **Fix scale, transform and camera.** Prefer an identity model transform
   with declared units/scale and an authored in-map camera. The model
   parameters (`pos`, `rotation`, `scale`) apply to geometry and imported
   lights; imported light positions/directions and an owned environment sun
   follow model TRS every frame.
3. **Choose one lighting path.**
   - **Dynamic preview:** rely on the authored preset sun/ambient plus imported
     point/spot lights. This is the default for a GLB without a baked bind.
   - **Baked static lighting:** export `TEXCOORD_1` and bake a padded linear
     RGBA8 atlas with [`lightmap_baking.md`](lightmap_baking.md), add it to the
     preset `textures` heap, and set `hasLightmap`/`lightmapID`. The lightmap
     term is additive; disable/trim dynamic diffuse terms if the bake should
     replace them. One mesh without valid UV2 disables the model lightmap.
4. **Choose the sun policy.** Imported point/spot lights are automatic within
   the shader budget. Directional `KHR_lights_punctual` lights are not local
   slots: leave `glbEnvironmentSun` off to keep the authored preset sun, or
   enable it on the model when every directional definition is valid and
   equivalent. Ambiguous or incomplete sets warn and keep the authored sun.
   The model owns the applied sun and restores the previous sun fields when
   that single active owner model unloads. Ordinary saves serialize the live
   sun state, so if an imported sun is active, restore or keep the authored
   fallback separately before saving; out-of-order removal of multiple
   environment-sun models is not a transitive stack.
5. **Set atmosphere deliberately.** Author sky/ambient, ordinary distance fog
   and optional volume fog in the preset; `ENABLE_VOLUME_FOG` is separate from
   distance fog. The Fog Volume "visible defaults" button enables volume fog
   and fills its defaults. The two links are independent: `matchVoidColor`
   copies sky color into ordinary fog, while `matchSceneFog` copies ordinary
   fog color into volume fog; both may be on only if that two-stage chain is
   intended.
6. **Use reflections only for prepared receivers.** Planar receivers trigger
   a six-face dynamic cubemap capture plus a planar capture; on dense maps this
   is much more expensive than the default preview. Add flat opaque mirror
   geometry and author its plane explicitly, or keep planar/SSR off and use
   sky/IBL fallback.
7. **Save and inspect the compact preset.** Ordinary saves omit declared
   defaults and derived GLB lights/emission; reload recreates derived lights
   and per-material emission. File-derived light/emission state is not
   duplicated in the JSON. In authoring builds (`!GX_LEAN_RELEASE`), editing
   an imported light or using **Promote to authored light** in the Lights panel
   clears its model owner and appends the replaced source index to the model's
   `glbSuppressedLights` list (16 I32 entries, `-1` unused; compact-omitted
   while all `-1`; legacy nested `params.glbSuppressedLights` bitmasks
   migrate on load within that bound, and larger masks are rejected). The
   edited light stops following model TRS, is saved in
   `lights`, survives model unload, and the replaced source definition is
   skipped on reload so it does not duplicate. Promotion fails without
   clearing ownership when the list is full or the model has no live source
   association and reverts the pending edit. Because indices are
   source-definition positions, re-exporting a reordered light list can
   retarget an override. Sparse list entries are accepted: any entry equal to
   a source index suppresses it. Lean Release omits the promotion authoring
   path and rejects presets that contain either override form rather than
   silently duplicating the source light. Deleting a promoted authored light
   does not clear its model's suppression entry; clear the set entries to
   `-1` (or remove the override field) to re-enable the imported source.

## Local light budget and conversion

- Directional KHR lights are counted and skipped from local slots.
- Point/spot lights are selected deterministically: free shader slots are
  counted first, then eligible definitions are ordered by highest glTF
  intensity with source order as the tie-breaker, capped at 64. The default
  uniform build uploads slots `0..31`; the `GX_COMPUTE` SSBO build uploads
  slots `0..63`. The budget warning reports definitions, not merged LED
  members or lit pixels.
- Engine conversion is artistic: RGB is quantized to 8-bit color,
  `brightness = intensity / 100`, spot outer cone becomes full FOV degrees
  (`2 * outer_cone_angle`), and raw KHR range/inner-cone metadata is not a
  separate engine field. Local light attenuation uses the engine's light
  parameters; this is not candela/lux equivalence.
- Imported lights start non-shadowing. Enabling point shadows and per-light
  shadow casting is bounded by the point-shadow slots and skips a caster model
  whose AABB contains the light; a single map-wide GLB may therefore suppress
  its own local shadows. Split a lamp housing or receiver shell if it must
  cast independently.

## Performance expectations

On the profiled town-scale test (many meshes, 32 admitted locals, legacy
Phong, 1024x768), the unused-cubemap gate removed a ~127 ms six-face capture
and left ~43 ms frames; the 32 locals were ~17-18 ms of that, PBR+IBL was
~49-50 ms, and a planar receiver re-enabled both cubemap and planar capture
(~144 ms + ~31-32 ms). Treat these as single-host profiling observations, not
a universal frame-time promise. Profile the actual map with the preset's
effects before enabling optional layers.

## Related contracts

- [`api_reference.md`](api_reference.md) — GLB metadata/light/sun behavior
- [`lightmap_baking.md`](lightmap_baking.md) — UV2 atlas and additive lightmap
- [`presets.md`](presets.md) — compact saves, v1/v2 envelope, asset roots
- [`guest_assets.md`](guest_assets.md) — external guest asset roots and DAE import
