# Generated material fixtures

<!-- //ai: deterministic fixture set and regeneration contract. -->

This directory contains the checked-in 64x64 RGBA height/normal fixture pairs,
one fractal foliage cutout and one 128x128 cellular decorative-glass set used by
the material-map, transparency, cutout-shadow and glass work. They are
generated project data, not hand-painted or sampled textures.

| Fixture | Purpose |
| --- | --- |
| `flat` | canonical no-detail control; normal is exactly `128,128,255` |
| `ramp` | directional `+X` orientation control (not a tiling material) |
| `checker` | hard-edge tangent-space orientation and seam control |
| `brick` | staggered masonry pattern with mortar steps |
| `steps` | symmetric tileable staircase |
| `brushed` | anisotropic streaks with a wrapped value-noise lattice |
| `water_ripple`, `water_wave` | low-amplitude tileable water normals |
| `glass_smudge`, `glass_imperfection` | bounded glass breakup for refraction/specular tests |
| `foliage_cutout` | deterministic IFS fern alpha cutout for 3D foliage/cutout-shadow tests |
| `decorative_glass_color`, `decorative_glass_height`, `decorative_glass_normal` | 128x128 cellular stained-glass palette, lead/bevel height and tangent normal |

Every height/normal pair is a grayscale height map plus a tangent-space normal
baked with wrapped central differences. Water and glass heights stay centered
near `0.5` and within the amplitude bounds enforced by the gate. The normal maps
decode to unit length and remain in the `+Z` hemisphere. `foliage_cutout` is a
64x64 RGBA fern with binary alpha holes; its IFS mask/colour helpers live in
`scripts/fractal_foliage.py` and can seed future procedural leaf/frond and 3D
foliage-card fixtures. `decorative_glass` uses a wrapped Worley lattice: each
cell gets a palette colour and a lead/bevel edge, and the height/normal bake
captures the cell dome and groove. Its cells tile across both axes.

## Regenerate

Do not edit the PNGs by hand. Regenerate from the deterministic generator:

```bash
python3 scripts/gen_material_fixtures.py
```

The generator uses fixed coordinates, periods and sinusoids, a fixed xorshift
stream for the fern IFS and a fixed wrapped Worley lattice for the decorative
glass; it has no random seed, model or third-party sample. Regeneration is
byte-identical.

## Verify

```bash
make material-fixtures-check
```

The gate checks the exact 24-file manifest, dimensions and channels, grayscale
height data, non-flat histograms, the canonical flat normal, ramp orientation,
unit-length normals, wrapped normal seams, water/glass amplitude bounds, the
fractal cutout's binary alpha/foliage colour, the decorative-glass palette/lead
coverage and byte-identical regeneration. It runs as part of `make check-fast`
and the quick gate matrix. `make decorative-glass-check` adds the live
refractive A/B for the color and normal maps.

## License and provenance

The generator and its output are part of gX under **GPL-3.0-or-later**. The
PNGs are AI-generated, author-prompted deterministic project data (AI-written
generators directed by the project, with no random seed, model or third-party
sample); provenance records them as `ai-generated` and `license/NOTICE.md`
identifies the set. Optional BC compressed sidecars are a separate follow-up
(GX-I054). The cellular glass generator is `scripts/cellular_glass.py`.
