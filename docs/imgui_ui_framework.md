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
`RowFloat` is a slider; `RowFloatDrag` adds a drag speed. `resetValue` may be
`NAN` for floats to disable the reset menu.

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

## Migration rules

- one row per persisted property;
- stable `snake_case` IDs that survive label changes;
- the default value is the reset target;
- a one-line tooltip for every non-obvious control;
- keep special layouts (clock scrub + play button, path + load/save) raw;
- do not add a second event loop, retained tree, docking rewrite or native GUI
  replacement.

## Remaining

`RowInt`, `RowEnum`, `RowVec2/3/4`, `RowColor`, `RowText`; mixed values;
dirty/undo routing through `gX_EditorCommands`; search/filter; more panel
migrations; a display-free trace-parser test.
