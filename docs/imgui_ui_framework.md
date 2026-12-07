<!-- //ai: GX-I193 first-slice design note. -->
# ImGui UI component layer

Status: **first slice** — typed rows/sections/forms plus the Sky editor
migration and the `sky-editor-check` trace arm. This is a component layer over
the existing ImGui tool kernel, not a second UI toolkit.

## Why

Dear ImGui supplies widgets, input routing, draw lists, layout primitives and
the platform/renderer backend. It deliberately does not supply an application
UI framework: retained state, declarative composition, typed property/asset
rows, commands, document/dirty lifecycle, undo, persistence, accessibility or
a testable UI tree.

gX already has two layers:

- the native retained GUI (`src/gui`: canvas/elements, CSS, markup, builder,
  bindings, templates) for runtime UI;
- the ImGui tool kernel (`src/tools/editor*`, `src/tools/imgui`) with themes,
  scale, input capture, picker, command registry, document state and panel
  registry (GX-I043).

The gap is the row/section layer. Tool panels still hand-write hundreds of
`DragFloat`/`SliderFloat`/`Checkbox`/`SetNextItemWidth` calls, so labels,
widths, IDs, tooltips, reset behavior and test traces drift independently.

## Contract

### Form

```c
gX_Tools_UI_Form_Begin("sky.form", labelWidth, controlWidth);
...
gX_Tools_UI_Form_End();
```

Widths are in current UI pixels; callers scale base values with
`gX_Tools_UI_Scale()`. `controlWidth <= 0` uses the remaining width.

### Section

```c
if (gX_Tools_UI_Section_Begin("sky.look", "sky look",
        GX_TOOLS_UI_TIER_EXPERT, 1)) {
    ...
    gX_Tools_UI_Section_End();
}
```

`Section_Begin` is a stable-ID collapsing header. It returns `1` only when the
body is visible; call `Section_End` only then. A section above the current tier
is hidden without drawing a header. The tier is `BASIC`, `ADVANCED` or
`EXPERT`; the default is Expert (show everything).

### Rows

```c
gX_Tools_UI_RowFloat("density", "density", &value, 0.0f, 3.0f,
    "%.3f", 1.0f, "Atmospheric density");
gX_Tools_UI_RowBool("show_helpers", "show helpers", &enabled, 0,
    "Draw helpers");
```

Rows own the label column, stable ID scope, tooltip and right-click reset
menu. The result carries `changed`, `reset`, `hovered` and `active` flags.
`RowFloat` is a slider; `RowFloatDrag` adds a drag speed; `RowInt` is a
clamped integer slider; `RowEnum` is a combo over a caller-owned label array.
`resetValue` may be `NAN` for floats to disable the reset menu.

### Trace

`GX_T_UI_TRACE=1` emits one line per form, section and row:

```
UI_FORM: id=sky.form label=150.0 control=386.0 window=60.0,60.0,820.0,780.0
UI_SECTION: id=sky.look label="sky look" tier=2 open=1
UI_ROW: section=sky.look id=density kind=float label="density" value=1     changed=0 reset=0 hovered=0 active=0 rect=247.5,200.0,712.5,222.0
```

`sky-editor-check` runs the panel at 100% and 175%, requires the expected
section/row IDs, rejects duplicate or missing rows, checks finite values and
requires each row's width and top edge to fit the panel window. The panel is
scrollable, so rows may extend below the window.

## Generic row core

The typed leaves are wrappers over one function-pointer core:

```c
typedef struct gX_Tools_UI_RowOps {
    const char *kind;
    gX_I1 (*draw)(gX_Tools_UI_RowSpec *row, const gX_Tools_UI_RowLayout *layout);
    gX_I1 (*extras)(gX_Tools_UI_RowSpec *row);
    gX_I1 (*reset)(gX_Tools_UI_RowSpec *row);
    gX_I0 (*format)(gX_Tools_UI_RowSpec *row, char *out, size_t size);
    gX_I0 (*changed)(gX_Tools_UI_RowSpec *row);
} gX_Tools_UI_RowOps;

gX_Tools_UI_RowResult gX_Tools_UI_Row(gX_Tools_UI_RowSpec *spec,
    const gX_Tools_UI_RowOps *ops);
```

The core owns the label column, ID scope, tier visibility, tooltip, reset
menu, trace and dirty callback. `draw` only draws the control; `extras` is for
rows below the value (the tuning row); `reset` writes the default; `format`
supplies the trace value; `changed` is the dirty/undo hook. A tool can provide
its own static `RowOps` without adding a framework function per type.

## Range, scaling and tuning

`gX_Tools_UI_Range` carries `minimum`, `maximum`, `defaultValue`, `scale` and
flags:

- `GX_TOOLS_UI_RANGE_CLAMP` — slider with clamping (default);
- `GX_TOOLS_UI_RANGE_UNBOUNDED` — drag with no clamp, typed input allowed;
- `GX_TOOLS_UI_RANGE_TUNING` — arms the summonable numeric action row;
- `GX_TOOLS_UI_SCALE_LOG` — logarithmic slider, minimum must be positive.

The tuning row is the gX version of the gameX `background_param.cpp` button
array: `-1`, `-.1`, `-.01`, `C` (default), `+.01`, `+.1`, `+1`, `x2`, `/2`,
`x10`, `/10`, `0`, `1`, `neg`, `inv`. It is collapsible, range-aware, and
enabled by the tool or the `GX_T_UI_TUNING=1` hook. `sky-editor-check` requires
the `UI_BUTTON_ROW` trace and the `C`/`inv`/`x10` actions.

## Direction leaf

`gX_Tools_UI_RowDirection` keeps a canonical `gX_F32v3` and presents either
spherical `(azimuth, elevation)` or Cartesian `(x, y, z)`. The mode is
caller-owned and row-scoped, so two directions cannot collide (the gameX
reference used file-static `H/V/Prev` state). Optional normalization runs after
an edit. The same pattern covers color (RGB/HSV) and angles (deg/rad) as future
representation ops.

The `GX_T_UI_DIRECTION_DEMO=1` hook adds the Sky editor witness row; it is not
part of the normal panel. gameX is a read-only design reference here; no gameX
code or assets are imported.

## Action row

`gX_Tools_UI_ButtonRow` draws a caller-summoned row of actions. Each action can
run a direct callback or a `gX_EditorCommands_*` id; the registry supplies the
enabled state and the command trace. The row is stateless: the caller decides
when to summon it (a command, a host toggle or a panel disclosure). The trace
reports `UI_ACTION_ROW` with the action list and `UI_ACTION` on a click.

## Node tree

`gX_Tools_UI_Tree_Attach` takes a caller-owned `gX_Tools_UI_Node` array and the
layer records the visible form, open sections, rows and action rows with
parent/depth links. `gX_Tools_UI_Tree_Walk` visits them. There is no global
allocation and no persistent path storage; a visitor reconstructs paths from
parent links. The caller detaches after walking so the layer never retains a
stack pointer. Forms/sections are non-terminal; rows and action rows are
terminal.

## Migration rules

- one row per persisted property;
- stable `snake_case` IDs that survive label changes;
- the default value is the reset target;
- a one-line tooltip for every non-obvious control;
- keep special layouts (clock scrub + play button, path + load/save) raw;
- do not add a second event loop, retained tree, docking rewrite or native GUI
  replacement.

## Remaining

`RowVec2/3/4`, `RowColor`, `RowText`; mixed values; dirty/undo routing through
`gX_EditorCommands`; search/filter over the node tree; more panel migrations;
a display-free trace-parser test. Lean headroom is tight, so future slices
must stay small.
