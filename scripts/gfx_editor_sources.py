#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: GX-I194 — single source list for static GFX-editor contracts. The editor
#    is split into leaf modules; contracts read the whole surface, not one TU.

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCES = [
    ROOT / "src/tools/gfx/gfx_editor.cpp",
    ROOT / "src/tools/gfx/gfx_editor_ui.cpp",
    ROOT / "src/tools/gfx/gfx_editor_overlay.cpp",
    ROOT / "src/tools/gfx/raymarch_panel.cpp",
    ROOT / "src/tools/gfx/render_panel.cpp",
    ROOT / "src/tools/gfx/fx_panel.cpp",
    ROOT / "src/tools/gfx/lights_panel.cpp",
    ROOT / "src/tools/gfx/debug_panel.cpp",
    ROOT / "src/tools/gfx/animation_panel.cpp",
    ROOT / "src/tools/gfx/model_orbit_panel.cpp",
    ROOT / "src/tools/gfx/model_material_panel.cpp",
    ROOT / "src/tools/gfx/model_surface_panel.cpp",
    ROOT / "src/tools/gfx/model_overrides_panel.cpp",
    ROOT / "src/tools/gfx/scene_create_panel.cpp",
    ROOT / "src/tools/gfx/decals_panel.cpp",
    ROOT / "src/tools/gfx/scene_prefabs_panel.cpp",
    ROOT / "src/tools/gfx/pp_panel.cpp",
    ROOT / "src/tools/gfx/texture_panel.cpp",
    ROOT / "src/tools/gfx/model_text_panel.cpp",
    ROOT / "src/tools/gfx/scene_audit.cpp",
    ROOT / "src/tools/gfx/model_inspector_panel.cpp",
    ROOT / "src/tools/gfx/reflect_panel.cpp",
]


def editor_source_text():
    return "\n".join(path.read_text(encoding="utf-8") for path in SOURCES)
