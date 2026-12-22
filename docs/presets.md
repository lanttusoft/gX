# gX — GFX preset envelope and external presets

<!-- //ai: v1/v2 dual-read, external asset roots and the path guard. -->

Status: **dual-read v1/v2 implemented** (2026-11-17). Writes remain v1 until
the public presets are migrated; v2 comments are read-only for now.

## v1 (current write format)

The existing flat root is still accepted:

```json
{
  "name": "scene",
  "description": "...",
  "created_date": "2026-11-17",
  "created_time": "12:00:00",
  "state": { ... },
  "models": [ ... ],
  "lights": [ ... ]
}
```

The editor keeps writing this shape. Existing presets and tools remain valid.

### Compact saves

Preset saves omit fields whose runtime value equals the descriptor's declared
default (for example zero transforms, white tints, empty label strings, zero
path arrays and unset `-1` texture-slot arrays). This is opt-in per schema
field (`hasDefault`); fields without a declared default are always written.
Omitted defaults load as `GX_SCHEMA_MISSING_IGNORE`, keeping the initialized
runtime value, and saving the loaded document again is a fixed point.
Non-default authored values and file-derived emission resets are preserved;
see `scripts/gfx_color_decode_check.py` for the compact fixed-point case.
In authoring builds, editing or explicitly promoting an imported GLB light
makes it authored and appends the replaced source definition index to the
model's `glbSuppressedLights` (16 entries, `-1` unused; omitted when all
unused); ordinary saves include the light and model unload/reload preserves it
without duplicating the source. Presets with the older nested
`models[].params.glbSuppressedLights` U32[8] bitmask migrate into the list on
load when they fit the 16-entry bound; larger masks are rejected. Lean
Release rejects presets containing either override form instead of silently
duplicating the source.

## v2 (read format)

```json
{
  "format": "gx.preset",
  "version": 2,
  "header": {
    "name": "scene",
    "description": "...",
    "created_date": "2026-11-17",
    "created_time": "12:00:00",
    "tool": "gfx-editor",
    "assetRoot": "."
  },
  "comments": [
    { "author": "", "date": "2026-11-17", "text": "author note" },
    "plain notes are accepted too"
  ],
  "body": {
    "state": { ... },
    "models": [ ... ],
    "lights": [ ... ],
    "camera": { ... }
  }
}
```

- `body` is passed through the existing GFX schema loader; the scene schema is
  unchanged.
- `header` is metadata only. `name`/`description` are applied to the renderer
  scene name/description; unknown header fields are ignored.
- `comments` is a top-level, human-authored array. The editor reads it into a
  read-only **Comments (v2)** section. A v1 save drops comments; the panel says
  so. A v2 writer and migration are the next slice.
- `assetRoot` is optional. It is resolved relative to the preset file when
  relative, must be a local directory, and only affects relative asset lookup.

## External presets and assets

Use **Load path** in the inspector to load the typed path (the picker remains
the browsable local list). The picker's **Open**, double-click and Enter paths
all deliver through the shared callback now. External paths show a warning in
the load confirmation.

For relative model/texture paths, the editor tries:

1. the header `assetRoot` (v2);
2. the preset directory;
3. each ancestor of the preset directory (this finds a project root for a
   preset stored under `<repo>/resources/tools/`);
4. the current working directory, via the existing loader fallback.

A `gX_Path` override makes the resolved root apply to model, texture, cubemap,
image/cookie and font loads, including the async model loader. The preset keeps
its original relative paths, so a later v1 save does not have to embed
absolute paths.

The one-shot `GX_GFX_PRESET_LOAD` hook used by local editor/audit runs is kept
in Lean Release builds as well as Debug, so a Release binary can load an
external scratch preset through `--gfx --gfx-editor` without changing normal
interactive preset loading. Keep user map assets and source paths outside the
tracked tree; the advisory `scripts/gfx_performance_audit.py` harness writes
local scratch variants and redacts source paths from its report.

## Security guard

<!-- [ai: idea=GX-I275] shared external-content admission contract. -->
- Preset and external asset admission share the `gX_Admission_*` contract in
  `src/common/admission.h`: local files/directories only, URI/`data:`/`file:`
  schemes rejected, `/proc`, `/sys` and `/dev` (including the exact roots)
  rejected for the preset and for `assetRoot`, relative references validated
  before joining (both separator spellings, no `..`, no colon/drive prefix),
  and canonical paths checked with regular-file/directory and size rules.
- Preset paths must be local regular files (not URLs or special files);
  relative asset paths with `..` or backslash traversal and symlinks whose
  canonical target leaves the resolved asset root are rejected; the loader
  fails closed instead of falling back to the original relative path.
  Absolute asset paths remain an explicit trusted-input escape hatch and are
  not confined to `assetRoot`.
- Optional `.dds` sidecars are admitted as regular files only and, under an
  external `assetRoot`, go through the same `gX_Admission_InRoot` containment
  check as the primary texture. A non-regular or out-of-root sidecar is ignored
  in favor of the admitted PNG.
- glTF external image/buffer URIs use the same shared canonical confinement
  helper (`gX_Admission_InRoot`), rejecting lexical escapes, colon/drive/URL
  forms, symlink escapes and failed canonicalization while accepting in-root
  regular files and embedded `data:` URIs.
- The preset is capped at 16 MiB; assets are capped at 512 MiB during path
  validation.
- `comments` and header fields are not trusted as paths; the declared asset
  list is advisory only.
- The existing shipped-preset save guard and overwrite confirmation remain.
- The contract is not a sandbox or TOCTOU guarantee: only load external
  presets you trust, since accepted assets can still reference local models,
  textures and shaders that the existing loaders parse.

## Gate

```bash
make gfx-preset-external-check
make external-content-check
python3 scripts/gfx_preset_external_check.py
```

The external-preset gate builds an isolated external tree with the existing
cube primitive and checks v1/v2 loads, two v2 comments, ancestor asset-root
inference, the picker accept callback, a rejected `/proc` asset root, and
`/dev/null`/`/proc` preset rejection. Five display-free fixture/parser tests
run first. `make external-content-check` audits the shared contract wiring and
compiles a native harness covering schemes, traversal, pseudo-roots, root
boundaries, symlink escapes, regular/directory admission and size caps.
