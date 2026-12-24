/**********************************************************************************************
*
*   [gX: src/tools/theme/theme_editor.cpp]
*   gX — a game engine
*
*   Copyright (c) 2025-2026 lanttu, opencode
*
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*   gX is free software: you can redistribute it and/or modify it under the
*   terms of the GNU General Public License as published by the Free Software
*   Foundation, either version 3 of the License, or (at your option) any later
*   version.
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/

//opencode: v0.4.0 — gX Tools suite, second tool: theme editor. Immediate-
//   mode ImGui panels over the live title (or any) scene, editing the
//   design-token structs (gui.style) directly. Write-through mutations call
//   gX_GUI_Style_MarkRefresh — the same rebuild path the theme hot-reload
//   uses — so the title re-skins in the same frame, no file round-trip.
//   SAVE writes the live token values back through the style JSON schema
//   (gX_JSON_Save reads dataPtr contents), keeping theme files the single
//   source of truth. The chrome runs on ImGui, so the editor never depends
//   on the gX GUI system being complete (the gui-creates-gui loop broken
//   by the suite's GUI editor applies to theming too).
extern "C" {
#include "../../gui/style.h"
#include "../../common/types.h"
#include "../../common/marshal/json.h"
#include "../../main.h"
#include "../../common/log.h"
#include "../../common/enum/keys.h"
#include "../../input.h"
}

#include "../imgui/imgui.h"
#include "../tools_ui_scale.h"
#include "../tools.h"
#include "../editor/editor_input.h"

#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <ctype.h>

static gX_I8  s_themePath[256] = { 0 };
static gX_I8  s_pendingSave[256] = { 0 };
static gX_I8  s_pendingEditKey[64] = { 0 };
static gX_U8  s_pendingEditColor[4] = { 0 };
static gX_I1  s_pendingEditSet = 0;
static gX_I1  s_edited = 0;
//[ai: idea=GX-I294, reason="failed reload keeps edits, baseline and active theme"]
static gX_I8  s_lastError[192] = { 0 };

//opencode: v0.4.0 — reset-to-default baseline. Captured from the token
//   structs at Open (before any headless edit) and after Reload-from-file;
//   per-token/group/all reset restores from it + MarkRefresh.
#define GX_TOOLS_THEME_MAXTOKENS 256
static gX_U8   s_baseline[GX_TOOLS_THEME_MAXTOKENS][4];
static gX_U32  s_baseSize[GX_TOOLS_THEME_MAXTOKENS];
static gX_I32  s_baselineCount = 0;
static gX_I8   s_search[64] = { 0 };

static gX_U32 theme_token_size(gX_U32 dt) {
    switch (dt) {
        case gX_DATATYPE_COLOR: return sizeof(gX_Color);
        case gX_DATATYPE_F32:   return 4;
        case gX_DATATYPE_I32:   return 4;
        case gX_DATATYPE_I16:   return 2;
        case gX_DATATYPE_I8:    return 1;
        case gX_DATATYPE_I1:    return 1;
        default:                return 0;
    }
}

extern "C" gX_I0 gX_EditorHost_CloseDecision(const gX_I8 *label);
extern "C" gX_I1 gX_Tools_Theme_CloseGuard(gX_I0);
extern "C" gX_I1 gX_Tools_Theme_CloseGuard(gX_I0) {
    if (!*gX_Tools_RuntimeThemeFlag()) return 1;
    if (!s_edited) return 1;
    gX_EditorHost_CloseDecision((const gX_I8 *)"Theme editor");
    return 0;
}

static gX_I0 theme_capture_baseline(gX_I0) {
    s_baselineCount = gX_GUI_Style_TokenCount();
    if (s_baselineCount > GX_TOOLS_THEME_MAXTOKENS) s_baselineCount = GX_TOOLS_THEME_MAXTOKENS;
    for (gX_I32 i = 0; i < s_baselineCount; i++) {
        gX_U32 sz = theme_token_size(gX_GUI_Style_TokenDatatype(i));
        s_baseSize[i] = sz;
        if (sz > 0 && gX_GUI_Style_TokenPtr(i)) {
            memcpy(s_baseline[i], gX_GUI_Style_TokenPtr(i), sz);
        }
    }
}

//opencode: v0.6.6 — value undo (Ctrl+Z / Ctrl+Y). Full-token snapshots
//   (same capture as baseline); pushed on edit-gesture start, popped on
//   hotkey. Restores set edited-by-compare-against-baseline + refresh.
//opencode: heap snapshots (1KB each, malloc on push) — static rings
//   cost 64KB BSS and trip the lean gate; heap only spends while undoable.
#define GX_TOOLS_THEME_UNDO_MAX 32
#define GX_TOOLS_THEME_SNAPSIZE (GX_TOOLS_THEME_MAXTOKENS * 4)
static gX_U8 *s_undoStack[GX_TOOLS_THEME_UNDO_MAX] = { 0 };
static gX_I32 s_undoHead = 0, s_undoCount = 0;
static gX_U8 *s_redoStack[GX_TOOLS_THEME_UNDO_MAX] = { 0 };
static gX_I32 s_redoHead = 0, s_redoCount = 0;
//[ai: idea=GX-I299, reason="one undo snapshot per token edit gesture, committed only on change"]
static gX_I32 s_themeEditGesture = -1;
//ai: panel-visible trace — the CLI and runtime open paths must both draw the
//   editor, not just set the runtime flag.
static gX_I1 s_panelTraced = 0;

static gX_I0 theme_snap_capture(gX_U8 *dst) {
    gX_I32 n = gX_GUI_Style_TokenCount();
    if (n > GX_TOOLS_THEME_MAXTOKENS) n = GX_TOOLS_THEME_MAXTOKENS;
    for (gX_I32 i = 0; i < n; i++) {
        gX_U32 sz = theme_token_size(gX_GUI_Style_TokenDatatype(i));
        if (sz > 0 && sz <= 4 && gX_GUI_Style_TokenPtr(i))
            memcpy(dst + (gX_U32)i * 4, gX_GUI_Style_TokenPtr(i), sz);
    }
}

static gX_I0 theme_refresh_dirty(gX_I0) {
    gX_I32 count = gX_GUI_Style_TokenCount();
    if (count > GX_TOOLS_THEME_MAXTOKENS) count = GX_TOOLS_THEME_MAXTOKENS;
    s_edited = 0;
    for (gX_I32 i = 0; i < count && i < s_baselineCount; i++) {
        gX_U32 sz = theme_token_size(gX_GUI_Style_TokenDatatype(i));
        gX_I0 *ptr = gX_GUI_Style_TokenPtr(i);
        if (sz > 0 && ptr && memcmp(ptr, s_baseline[i], sz) != 0) {
            s_edited = 1;
            break;
        }
    }
}

static gX_I0 theme_snap_restore(gX_U8 *src) {
    gX_I32 n = gX_GUI_Style_TokenCount();
    if (n > GX_TOOLS_THEME_MAXTOKENS) n = GX_TOOLS_THEME_MAXTOKENS;
    for (gX_I32 i = 0; i < n; i++) {
        gX_U32 sz = theme_token_size(gX_GUI_Style_TokenDatatype(i));
        if (sz > 0 && sz <= 4 && gX_GUI_Style_TokenPtr(i))
            memcpy(gX_GUI_Style_TokenPtr(i), src + (gX_U32)i * 4, sz);
    }
    theme_refresh_dirty();
    gX_GUI_Style_MarkRefresh();
}

static gX_U8 *theme_snap_alloc(gX_U8 **slot) {
    if (!*slot) *slot = (gX_U8 *)malloc(GX_TOOLS_THEME_SNAPSIZE);
    return *slot;
}

static gX_I0 theme_history_clear(gX_I0) {
    for (gX_I32 i = 0; i < GX_TOOLS_THEME_UNDO_MAX; i++) {
        if (s_undoStack[i]) { free(s_undoStack[i]); s_undoStack[i] = 0; }
        if (s_redoStack[i]) { free(s_redoStack[i]); s_redoStack[i] = 0; }
    }
    s_undoHead = 0;
    s_undoCount = 0;
    s_redoHead = 0;
    s_redoCount = 0;
    s_themeEditGesture = -1;
}

static gX_I0 theme_undo_push(gX_I0) {
    gX_U8 *dst = theme_snap_alloc(&s_undoStack[s_undoHead]);
    if (dst) theme_snap_capture(dst);
    s_undoHead = (s_undoHead + 1) % GX_TOOLS_THEME_UNDO_MAX;
    if (s_undoCount < GX_TOOLS_THEME_UNDO_MAX) s_undoCount++;
    for (gX_I32 i = 0; i < GX_TOOLS_THEME_UNDO_MAX; i++) {
        if (s_redoStack[i]) { free(s_redoStack[i]); s_redoStack[i] = 0; }
    }
    s_redoCount = 0;
    s_redoHead = 0;
}

static gX_I0 theme_undo_pop(gX_I0) {
    if (s_undoCount <= 0) return;
    gX_U8 *rd = theme_snap_alloc(&s_redoStack[s_redoHead]);
    if (rd) theme_snap_capture(rd);
    s_redoHead = (s_redoHead + 1) % GX_TOOLS_THEME_UNDO_MAX;
    if (s_redoCount < GX_TOOLS_THEME_UNDO_MAX) s_redoCount++;
    s_undoHead = (s_undoHead - 1 + GX_TOOLS_THEME_UNDO_MAX) % GX_TOOLS_THEME_UNDO_MAX;
    s_undoCount--;
    if (s_undoStack[s_undoHead]) theme_snap_restore(s_undoStack[s_undoHead]);
    gX_TraceLog(gX_LOG_INFO, "THEME_EDITOR: undo");
}

static gX_I0 theme_redo_pop(gX_I0) {
    if (s_redoCount <= 0) return;
    gX_U8 *ud = theme_snap_alloc(&s_undoStack[s_undoHead]);
    if (ud) theme_snap_capture(ud);
    s_undoHead = (s_undoHead + 1) % GX_TOOLS_THEME_UNDO_MAX;
    if (s_undoCount < GX_TOOLS_THEME_UNDO_MAX) s_undoCount++;
    s_redoHead = (s_redoHead - 1 + GX_TOOLS_THEME_UNDO_MAX) % GX_TOOLS_THEME_UNDO_MAX;
    s_redoCount--;
    if (s_redoStack[s_redoHead]) theme_snap_restore(s_redoStack[s_redoHead]);
    gX_TraceLog(gX_LOG_INFO, "THEME_EDITOR: redo");
}

static gX_I1 theme_token_matches_filter(gX_I32 i);

static gX_I1 theme_token_differs(gX_I32 i) {
    if (i < 0 || i >= s_baselineCount || s_baseSize[i] == 0) return 0;
    gX_I0 *ptr = gX_GUI_Style_TokenPtr(i);
    if (!ptr) return 0;
    return memcmp(ptr, s_baseline[i], s_baseSize[i]) != 0 ? 1 : 0;
}

static gX_I1 theme_reset_token(gX_I32 i) {
    if (!theme_token_differs(i)) return 0;
    memcpy(gX_GUI_Style_TokenPtr(i), s_baseline[i], s_baseSize[i]);
    theme_refresh_dirty();
    return 1;
}

//[ai: idea=GX-I299, reason="shared reset path pushes history only when a baseline value differs"]
static gX_I1 theme_reset_tokens(const gX_I8 *group, gX_I1 useFilter,
    gX_I1 pushHistory) {
    gX_I32 count = gX_GUI_Style_TokenCount();
    if (count > GX_TOOLS_THEME_MAXTOKENS) count = GX_TOOLS_THEME_MAXTOKENS;
    if (count > s_baselineCount) count = s_baselineCount;
    gX_I1 differs = 0;
    for (gX_I32 i = 0; i < count; i++) {
        const gX_I8 *tokenGroup = gX_GUI_Style_TokenGroup(i);
        if (group && (!tokenGroup || strcmp(tokenGroup, group) != 0))
            continue;
        if (useFilter && !theme_token_matches_filter(i)) continue;
        if (theme_token_differs(i)) { differs = 1; break; }
    }
    if (!differs) return 0;
    if (pushHistory) theme_undo_push();
    gX_I1 changed = 0;
    for (gX_I32 i = 0; i < count; i++) {
        const gX_I8 *tokenGroup = gX_GUI_Style_TokenGroup(i);
        if (group && (!tokenGroup || strcmp(tokenGroup, group) != 0))
            continue;
        if (useFilter && !theme_token_matches_filter(i)) continue;
        if (theme_reset_token(i)) changed = 1;
    }
    if (changed) {
        theme_refresh_dirty();
        gX_GUI_Style_MarkRefresh();
    }
    return changed;
}

//[ai: idea=GX-I299, reason="per-token gesture capture uses pre-mutation snapshots"]
static gX_I0 theme_edit_begin(gX_I32 tokenIndex) {
    if (s_themeEditGesture == tokenIndex) return;
    theme_undo_push();
    s_themeEditGesture = tokenIndex;
}

static gX_I0 theme_edit_end_frame(gX_I0) {
    if (s_themeEditGesture < 0) return;
    if (ImGui::IsAnyItemActive()) return;
    if (ImGui::IsPopupOpen((const char *)0, (ImGuiPopupFlags)(
            ImGuiPopupFlags_AnyPopupId | ImGuiPopupFlags_AnyPopupLevel)))
        return;
    s_themeEditGesture = -1;
}

static gX_I1 theme_token_matches_filter(gX_I32 i) {
    if (!s_search[0]) return 1;
    const gX_I8 *key = gX_GUI_Style_TokenKey(i);
    const gX_I8 *group = gX_GUI_Style_TokenGroup(i);
    if (!key) return 0;
    for (gX_U32 si = 0; si < strlen(s_search); si++)
        s_search[si] = (gX_I8)tolower((gX_U8)s_search[si]);
    gX_I8 hay[160];
    snprintf(hay, sizeof(hay), "%s.%s", group ? group : "", key);
    for (gX_I8 *p = hay; *p; p++) *p = (gX_I8)tolower((gX_U8)*p);
    return strstr(hay, s_search) != NULL;
}

static gX_I0 theme_apply_pending_edit(gX_I0) {
    if (!s_pendingEditSet) return;
    gX_I32 count = gX_GUI_Style_TokenCount();
    for (gX_I32 i = 0; i < count; i++) {
        const gX_I8 *key = gX_GUI_Style_TokenKey(i);
        const gX_I8 *group = gX_GUI_Style_TokenGroup(i);
        if (!key) continue;
        //opencode: accept both the bare token key ("bgGradientTop") and the
        //   dotted group-qualified form ("title2.bgGradientTop")
        gX_I1 matches = strcmp(key, s_pendingEditKey) == 0;
        if (!matches && group && s_pendingEditKey[0]) {
            gX_I8 full[96];
            snprintf(full, sizeof(full), "%s.%s", group, key);
            matches = strcmp(full, s_pendingEditKey) == 0;
        }
        if (matches) {
            gX_I0 *ptr = gX_GUI_Style_TokenPtr(i);
            gX_U32 dt = gX_GUI_Style_TokenDatatype(i);
            if (ptr && dt == gX_DATATYPE_COLOR) {
                gX_Color *c = (gX_Color *)ptr;
                c->r = s_pendingEditColor[0];
                c->g = s_pendingEditColor[1];
                c->b = s_pendingEditColor[2];
                c->a = s_pendingEditColor[3];
                gX_TraceLog(gX_LOG_INFO, "Tools: theme edit '%s' -> {%u,%u,%u,%u}",
                    key, c->r, c->g, c->b, c->a);
                s_pendingEditSet = 0;
                //[ai: idea=GX-I295, reason="pending edits compare against the saved baseline"]
                theme_refresh_dirty();
                gX_GUI_Style_MarkRefresh();
            }
            return;
        }
    }
    gX_TraceLog(gX_LOG_WARNING, "Tools: GX_THEME_EDIT token '%s' not found",
        s_pendingEditKey);
    s_pendingEditSet = 0;
}

//[ai: idea=GX-I295, reason="saved tokens become the reset/undo baseline"]
static gX_I1 theme_save(const gX_I8 *path) {
    if (!path || !path[0]) return 0;
    if (gX_GUI_Style_Save(path) == 0) {
        theme_capture_baseline();
        s_edited = 0;
        s_lastError[0] = '\0';
        gX_TraceLog(gX_LOG_INFO, "Tools: theme saved '%s'", path);
        return 1;
    }
    strncpy(s_lastError, "Save failed — unsaved changes kept.",
        sizeof(s_lastError) - 1);
    s_lastError[sizeof(s_lastError) - 1] = '\0';
    return 0;
}

//[ai: idea=GX-I294, reason="commit baseline, CSS and dirty state only after a successful theme load"]
static gX_I1 theme_load_path(const gX_I8 *path) {
    if (!path || !path[0]) return 0;
    gX_GUI_Style_SetThemePath(path);
    if (gX_GUI_Style_LoadDefault() != 0) {
        strncpy(s_lastError, "Reload failed — keeping current edits and theme.",
            sizeof(s_lastError) - 1);
        s_lastError[sizeof(s_lastError) - 1] = '\0';
        gX_TraceLog(gX_LOG_WARNING, "Tools: theme reload failed '%s' — keeping edits",
            (const char *)path);
        return 0;
    }
    s_lastError[0] = '\0';
    gX_GUI_Style_MarkRefresh();
    s_edited = 0;
    theme_capture_baseline();
    gX_TraceLog(gX_LOG_INFO, "Tools: theme reloaded '%s' tokens=%i",
        (const char *)path, gX_GUI_Style_TokenCount());
    return 1;
}

//=============================================================================
// token panels — write-through on change
//=============================================================================

//opencode: v0.6.6 — plain-language group guide (hover the header).
static const gX_I8 *theme_group_desc(const gX_I8 *group) {
    if (!strcmp(group, "title2")) return "Title screen: hero band, wordmark, menu buttons, save slots.";
    if (!strcmp(group, "blueprint")) return "Line-art preview (Theme Lab): ink/accent ink, lattice grid.";
    if (!strcmp(group, "core")) return "Global: fonts, radius, borders, shadows, widget look.";
    if (!strcmp(group, "shared")) return "Accents used across screens: hps, bars, highlights.";
    if (!strcmp(group, "escape")) return "Pause menu: panel, buttons, entries.";
    if (!strcmp(group, "battle")) return "Battle HUD: bars, log, menus.";
    if (!strcmp(group, "a11y")) return "Surfaces (canvas/raised/overlay/sunken/inverse + text pairs) and motion durations.";
    return "";
}

//opencode: v0.6.7 — per-token plain descriptions (most-tweaked tokens;
//   fallback is the group guide). Keyed "group.key".
static const gX_I8 *theme_token_desc(const gX_I8 *group, const gX_I8 *key) {
    static gX_I8 id[160];
    snprintf(id, sizeof(id), "%s.%s", group, key);
    struct { const gX_I8 *id; const gX_I8 *d; } table[] = {
        {"title2.heroBand", "Title hero stripe behind the wordmark."},
        {"title2.wordmarkText", "Big gX title text color."},
        {"title2.menuBg1", "Menu button 1 (CONTINUE) fill."},
        {"title2.menuBg2", "Menu button 2 fill."},
        {"title2.menuBg3", "Menu button 3 fill."},
        {"title2.menuBg4", "Menu button 4 fill."},
        {"title2.menuBg5", "DEMOS button fill."},
        {"title2.menuBg6", "EXTRAS button fill."},
        {"title2.menuText1", "Menu button 1 label."},
        {"title2.menuText2", "Menu button 2 label."},
        {"title2.menuText3", "Menu button 3 label."},
        {"title2.quitBg", "QUIT button fill."},
        {"title2.savePanelBg", "Save/extras/credits panel fill."},
        {"title2.saveSlotBg", "Save slot + extras entry fill."},
        {"title2.backBg", "BACK button fill."},
        {"blueprint.inkColor", "Line-art ink (borders, hero outline)."},
        {"blueprint.accentColor", "Line-art accent (hero fill, highlights)."},
        {"blueprint.latticeColor", "Lattice grid line color."},
        {"blueprint.latticeAlpha", "Lattice opacity (0 hides)."},
        {"blueprint.latticeCell", "Lattice cell size, px."},
        {"core.cornerRadius", "Widget corner rounding, px."},
        {"core.borderWidth", "Widget border thickness, px."},
        {"core.shadowOpacity", "Drop shadow strength."},
        {"core.gradientStrength", "Button gradient depth."},
        {"core.buttonBase", "Default button fill."},
        {"core.playBase", "PLAY accent button fill."},
        {"core.backBase", "BACK button fill."},
        {"core.extraBase", "EXTRA button fill."},
        {"core.quitBase", "QUIT button fill."},
        {"core.widgetSDF", "SDF widget surfaces (rounded/AA). Off = flat rects."},
        {"shared.hpGreen", "Healthy bar green."},
        {"shared.textInputBg", "Text field fill."},
        {"a11y.surfaceCanvas", "Base canvas surface."},
        {"a11y.surfaceRaised", "Raised cards/buttons surface."},
        {"a11y.surfaceOverlay", "Overlays/popups surface."},
        {"a11y.surfaceSunken", "Sunken wells/inputs surface."},
        {"a11y.surfaceInverse", "Inverted (dark-on-light) surface."},
        {"a11y.motionShort", "Hover pulse ms."},
        {"a11y.motionBase", "Standard transition ms."},
        {"a11y.motionLong", "Slow transition ms."},
        {"a11y.motionReduced", "Snap instead of animate (reduced motion)."},
        {0, 0},
    };
    for (gX_I32 i = 0; table[i].id; i++) {
        if (!strcmp(id, table[i].id)) return table[i].d;
    }
    return 0;
}

static gX_I0 theme_panel_group(const gX_I8 *group, const gX_I8 *label) {
    //opencode: v0.6.8 — collapsed by default (declutter; ~119 rows hid
    //   the canvas). A non-empty search forces groups open so matches show.
    bool forceOpen = s_search[0] != '\0';
    if (forceOpen) ImGui::SetNextItemOpen(true, ImGuiCond_Always);
    if (!ImGui::CollapsingHeader(label)) return;
    if (ImGui::IsItemHovered() && theme_group_desc(group)[0])
        ImGui::SetTooltip("%s", theme_group_desc(group));
    gX_I32 count = gX_GUI_Style_TokenCount();
    gX_I32 shown = 0;
    for (gX_I32 i = 0; i < count; i++) {
        const gX_I8 *g = gX_GUI_Style_TokenGroup(i);
        if (!g || strcmp(g, group) != 0) continue;
        if (theme_token_matches_filter(i)) shown++;
    }
    if (s_search[0] && shown == 0) {
        ImGui::TextDisabled("(no matches)");
        return;
    }

    {
        gX_I8 resetLabel[64];
        snprintf((char *)resetLabel, sizeof(resetLabel),
            "Reset group##reset-%s", (const char *)group);
        if (ImGui::SmallButton((const char *)resetLabel))
            theme_reset_tokens(group, 1, 1);
    }

    for (gX_I32 i = 0; i < count; i++) {
        const gX_I8 *g = gX_GUI_Style_TokenGroup(i);
        if (!g || strcmp(g, group) != 0) continue;
        if (!theme_token_matches_filter(i)) continue;
        const gX_I8 *key = gX_GUI_Style_TokenKey(i);
        gX_I0 *ptr = gX_GUI_Style_TokenPtr(i);
        if (!key || !ptr) continue;
        gX_U32 dt = gX_GUI_Style_TokenDatatype(i);

        gX_I8 labelBuf[96];
        snprintf(labelBuf, sizeof(labelBuf), "%s##%s-%i", key, group, i);
        bool changed = false;
        switch (dt) {
            case gX_DATATYPE_COLOR: {
                gX_Color *c = (gX_Color *)ptr;
                float col[4] = { c->r / 255.0f, c->g / 255.0f, c->b / 255.0f, c->a / 255.0f };
                changed = ImGui::ColorEdit4(labelBuf, col, ImGuiColorEditFlags_AlphaBar);
                if (changed) {
                    theme_edit_begin(i);
                    c->r = (gX_U8)(col[0] * 255.0f + 0.5f);
                    c->g = (gX_U8)(col[1] * 255.0f + 0.5f);
                    c->b = (gX_U8)(col[2] * 255.0f + 0.5f);
                    c->a = (gX_U8)(col[3] * 255.0f + 0.5f);
                }
                break;
            }
            case gX_DATATYPE_F32: {
                float v = *(float *)ptr;
                changed = ImGui::DragFloat(labelBuf, &v, 0.01f, -1024.0f, 1024.0f, "%.3f");
                if (changed) {
                    theme_edit_begin(i);
                    *(float *)ptr = v;
                }
                break;
            }
            case gX_DATATYPE_I32: {
                gX_I32 v = *(gX_I32 *)ptr;
                changed = ImGui::DragInt(labelBuf, &v, 1, -1024, 1024);
                if (changed) {
                    theme_edit_begin(i);
                    *(gX_I32 *)ptr = v;
                }
                break;
            }
            case gX_DATATYPE_I8: {
                gX_I32 v = *(gX_I8 *)ptr;
                changed = ImGui::DragInt(labelBuf, &v, 1, -1024, 1024);
                if (changed) {
                    theme_edit_begin(i);
                    *(gX_I8 *)ptr = (gX_I8)v;
                }
                break;
            }
            case gX_DATATYPE_I16: {
                gX_I32 v = *(gX_I16 *)ptr;
                changed = ImGui::DragInt(labelBuf, &v, 1, -1024, 1024);
                if (changed) {
                    theme_edit_begin(i);
                    *(gX_I16 *)ptr = (gX_I16)v;
                }
                break;
            }
            case gX_DATATYPE_I1: {
                bool b = *((gX_I1 *)ptr) != 0;
                changed = ImGui::Checkbox(labelBuf, &b);
                if (changed) {
                    theme_edit_begin(i);
                    *((gX_I1 *)ptr) = b ? 1 : 0;
                }
                break;
            }
            default:
                ImGui::TextDisabled("%s (type %u)", key, dt);
                break;
        }
        {
            const gX_I8 *td = theme_token_desc(group, key);
            if (ImGui::IsItemHovered())
                ImGui::SetTooltip("%s", td ? td : theme_group_desc(group));
        }
        if (s_baseSize[i] > 0) {
            ImGui::SameLine();
            char rl[16];
            snprintf(rl, sizeof(rl), "R##%s-%i", group, i);
            if (ImGui::SmallButton(rl)) {
                if (theme_token_differs(i)) {
                    theme_undo_push();
                    theme_reset_token(i);
                    changed = true;
                }
            }
        }
        if (changed) {
            //[ai: idea=GX-I295, reason="reset/UI edits compute dirty against the saved baseline"]
            theme_refresh_dirty();
            gX_GUI_Style_MarkRefresh();
        }
    }
}

//=============================================================================
// entry
//=============================================================================

extern "C" gX_I0 gX_Tools_Theme_Open(const gX_I8 *themePath);
extern "C" gX_I0 gX_Tools_Theme_Open(const gX_I8 *themePath) {
    //[ai: idea=GX-I297, reason="display and baseline follow the active style path; explicit loads must succeed first"]
    s_lastError[0] = '\0';
    const gX_I8 *activePath = gX_GUI_Style_GetThemePath();
    if (!activePath || !activePath[0])
        activePath = (const gX_I8 *)GX_GUI_STYLE_DEFAULT_PATH;
    const gX_I8 *requested = (themePath && themePath[0]) ? themePath : activePath;
    gX_I1 ready = 1;
    if (strcmp((const char *)requested, (const char *)activePath) != 0) {
        ready = theme_load_path(requested);
        if (ready) {
            strncpy(s_themePath, requested, sizeof(s_themePath) - 1);
            s_themePath[sizeof(s_themePath) - 1] = '\0';
        } else if (!s_themePath[0]) {
            strncpy(s_themePath, activePath, sizeof(s_themePath) - 1);
            s_themePath[sizeof(s_themePath) - 1] = '\0';
            theme_capture_baseline();
            theme_refresh_dirty();
        }
    } else {
        strncpy(s_themePath, activePath, sizeof(s_themePath) - 1);
        s_themePath[sizeof(s_themePath) - 1] = '\0';
        theme_capture_baseline();
        theme_refresh_dirty();
    }
    //[ai: idea=GX-I299, reason="failed explicit opens keep existing undo/redo history"]
    if (ready) theme_history_clear();
    gX_TraceLog(gX_LOG_INFO, "Tools: theme editor open — theme '%s'",
        s_themePath[0] ? s_themePath : "(none)");
    gX_TraceLog(gX_LOG_INFO, "THEME_EDITOR: open displayed=%s active=%s ready=%d",
        s_themePath[0] ? (const char *)s_themePath : "(none)",
        (const char *)activePath, (gX_I32)ready);

    if (ready) {
        //opencode: headless hooks — GX_THEME_EDIT=<key>=<r,g,b,a> applies a token
        //   write-through (capture verification of live re-skin),
        //   GX_THEME_SAVE=<path> writes the theme file once at open
        const char *editEnv = getenv("GX_THEME_EDIT");
        if (editEnv && editEnv[0]) {
            char key[64] = { 0 };
            unsigned r = 0, g = 0, b = 0, a = 0;
            if (sscanf(editEnv, "%63[^=]=%u,%u,%u,%u", key, &r, &g, &b, &a) == 5) {
                strncpy(s_pendingEditKey, key, sizeof(s_pendingEditKey) - 1);
                s_pendingEditColor[0] = (gX_U8)r;
                s_pendingEditColor[1] = (gX_U8)g;
                s_pendingEditColor[2] = (gX_U8)b;
                s_pendingEditColor[3] = (gX_U8)a;
                s_pendingEditSet = 1;
                const char *editFrame = getenv("GX_THEME_EDIT_FRAME");
                const gX_I32 editAt = (editFrame && editFrame[0])
                    ? atoi((const char *)editFrame) : 0;
                if (editAt <= 0) {
                    theme_undo_push();
                    theme_apply_pending_edit();
                }
            } else {
                gX_TraceLog(gX_LOG_WARNING,
                    "Tools: GX_THEME_EDIT expects '<key>=<r,g,b,a>' — got '%s'", editEnv);
            }
        }
        const char *saveEnv = getenv("GX_THEME_SAVE");
        if (saveEnv && saveEnv[0])
            strncpy(s_pendingSave, saveEnv, sizeof(s_pendingSave) - 1);
        if (s_pendingSave[0]) theme_save(s_pendingSave);
#ifndef GX_LEAN_RELEASE
        const char *saveActive = getenv("GX_THEME_TEST_SAVE_ACTIVE");
        if (saveActive && saveActive[0] && saveActive[0] != '0'
            && s_themePath[0]) {
            theme_save(s_themePath);
        }
#endif
    }
}

extern "C" gX_I0 gX_Tools_Theme_Draw(gX_I0);
extern "C" gX_I0 gX_Tools_Theme_Draw(gX_I0) {
    //opencode: v0.6.9 Phase B — dock in left margin when docked (slim);
    //   overlay 520px otherwise. Fluid rows fit either width.
    {
        gX_F32 tsw = (gX_F32)maindata.windowWidth;
        gX_F32 tsh = (gX_F32)maindata.windowHeight;
        if (tsw <= 0) { tsw = ImGui::GetIO().DisplaySize.x; tsh = ImGui::GetIO().DisplaySize.y; }
        //opencode: dock hardening — falling-edge snap (see editor).
        static gX_I1 s_prevDocked = 0;
        gX_I1 dockNow = (gui.viewportDocked && (tsw > 0)) ? 1 : 0;
        if (gui.viewportDocked && tsw > 0) {
            gX_F32 mgn = gui.viewportBox.x;
            if (mgn < 160) mgn = 160;
            ImGui::SetNextWindowPos(ImVec2(0, 0), ImGuiCond_Always);
            ImGui::SetNextWindowSize(ImVec2(mgn, tsh), ImGuiCond_Always);
        } else {
            static int sizeFrames = 0;
            if (s_prevDocked) sizeFrames = 0;
            if (sizeFrames < 5) {
                //ai: the host workspace tabs are a second ImGui bar above the
                //   floating tool; a fixed y=40 covered them at high text scale.
                extern gX_I1 gX_EditorHost_IsOpen(gX_I0);
                gX_F32 top = ImGui::GetFrameHeight();
                if (gX_EditorHost_IsOpen()) top += ImGui::GetFrameHeight();
                top += 6.0f;
                if (sizeFrames == 0)
                    ImGui::SetNextWindowPos(ImVec2(40, top), ImGuiCond_Always);
                gX_F32 height = tsh > top + 70.0f ? tsh - top - 30.0f : 1000.0f;
                gX_F32 panelW = gX_Tools_UI_ScaleWidth(520.0f);
                gX_F32 maxPanel = ImGui::GetIO().DisplaySize.x * 0.62f;
                if (panelW > maxPanel) panelW = maxPanel;
                ImGui::SetNextWindowSize(ImVec2(panelW, height), ImGuiCond_Always);
                sizeFrames++;
            }
        }
        s_prevDocked = dockNow;
    }
#ifndef GX_LEAN_RELEASE
    {
        //ai: display-backed dirty-guard control; never sets a token value.
        static gX_I1 testEditDone = 0;
        const gX_I8 *testEdit = getenv("GX_THEME_TEST_EDIT");
        if (!testEditDone && testEdit && testEdit[0] && testEdit[0] != '0') {
            testEditDone = 1;
            s_edited = 1;
            gX_TraceLog(gX_LOG_INFO, "THEME_EDITOR: test dirty");
        }
    }
    {
        //[ai: idea=GX-I299, reason="delayed edit hook applies GX_THEME_EDIT after startup settings load"]
        const gX_I8 *editFrame = getenv("GX_THEME_EDIT_FRAME");
        if (editFrame && editFrame[0]) {
            static gX_I1 delayedEditDone = 0;
            const gX_I32 editAt = atoi((const char *)editFrame);
            if (!delayedEditDone && editAt > 0
                && maindata.frameCount >= (gX_U64)editAt
                && s_pendingEditSet) {
                delayedEditDone = 1;
                theme_undo_push();
                theme_apply_pending_edit();
            }
        }
    }
#endif
    ImGui::PushItemWidth(-FLT_MIN);
    gX_I1 modalOwned = gX_EditorInput_ModalOwned();
    gX_I1 popupOwned = gX_EditorInput_PopupOwned();
    bool thOpen = (*gX_Tools_RuntimeThemeFlag()) != 0;
    const char *themeTitle = gui.viewportDocked
        ? "gX Tools - Theme###theme_editor"
        : "gX Tools - Theme Editor###theme_editor";
    if (!thOpen) {
        s_themeEditGesture = -1;
        gX_Tools_RequestClose();
        return;
    }
    if (!ImGui::Begin(themeTitle, &thOpen)) {
        s_themeEditGesture = -1;
        ImGui::End();
        ImGui::PopItemWidth();
        if (!thOpen) gX_Tools_RequestClose();
        return;
    }
    ImGui::BeginDisabled(modalOwned);
    static gX_I1 topTraced = 0;
    if (!topTraced && getenv("GX_TOOLS_LAYOUT_TRACE")) {
        topTraced = 1;
        ImVec2 wpos = ImGui::GetWindowPos();
        ImVec2 wsize = ImGui::GetWindowSize();
        extern gX_I1 gX_EditorHost_IsOpen(gX_I0);
        gX_F32 barH = ImGui::GetFrameHeight();
        gX_F32 hostBottom = barH * (gX_EditorHost_IsOpen() ? 2.0f : 1.0f);
        gX_TraceLog(gX_LOG_INFO,
            "THEME_EDITOR: panel=%.0f,%.0f,%.0f,%.0f hostbottom=%.0f",
            wpos.x, wpos.y, wpos.x + wsize.x, wpos.y + wsize.y, hostBottom);
    }
    if (!thOpen) gX_Tools_RequestClose();
    if (!s_panelTraced) {
        s_panelTraced = 1;
        gX_TraceLog(gX_LOG_INFO, "THEME_EDITOR: panel=1");
    }
    ImGui::TextWrapped("Theme: %s", s_themePath[0] ? s_themePath : "(none)");
    ImGui::Text("Tokens: %i%s", gX_GUI_Style_TokenCount(),
        s_edited ? " (edited)" : "");
    //ai: the preview canvas cannot receive clicks while the paired runtime
    //   tool owns input, so the accessible Back route lives on the panel.
    if (ImGui::Button("Back to title")) {
        gX_Tools_RequestClose();
        gX_TraceLog(gX_LOG_INFO, "THEME_EDITOR: back");
    }
    if (ImGui::IsItemHovered())
        ImGui::SetTooltip("Close the theme editor and its preview, return to the title.");
    ImGui::InputTextWithHint("##search", "filter tokens... (R = reset)", s_search, sizeof(s_search));
    if (ImGui::SmallButton("Reset all"))
        theme_reset_tokens(NULL, 0, 1);
    ImGui::Separator();

    //opencode: v0.6.6 — undo hotkeys (skip while typing so the search field
    //   keeps its own text undo).
    {
        ImGuiIO &tio = ImGui::GetIO();
        //[ai: idea=GX-I299, reason="theme shortcuts yield to foreign modals and ordinary ImGui popups"]
        if (!tio.WantTextInput && !popupOwned) {
            if (tio.KeyCtrl && ImGui::IsKeyPressed(ImGuiKey_Z)) {
                if (tio.KeyShift) theme_redo_pop();
                else theme_undo_pop();
            }
            if (tio.KeyCtrl && ImGui::IsKeyPressed(ImGuiKey_Y)) theme_redo_pop();
        }
    }
    ImGui::TextWrapped("Edits apply live. R resets a token. Ctrl+Z undoes.");
    theme_panel_group("title2", "title2");
    theme_panel_group("blueprint", "blueprint");
    theme_panel_group("core", "core");
    theme_panel_group("shared", "shared");
    theme_panel_group("escape", "escape");
    theme_panel_group("battle", "battle");
    theme_panel_group("a11y", "a11y");

    ImGui::Separator();
    ImGui::TextWrapped("Compare presets (undoable via Ctrl+Z):");
    if (ImGui::SmallButton("Default")) {
        theme_undo_push();
        gX_I8 previousPath[sizeof(s_themePath)];
        memcpy(previousPath, s_themePath, sizeof(previousPath));
        strncpy(s_themePath, "resources/style/theme.json", sizeof(s_themePath) - 1);
        s_themePath[sizeof(s_themePath) - 1] = '\0';
        if (!theme_load_path(s_themePath))
            memcpy(s_themePath, previousPath, sizeof(s_themePath));
    }
    ImGui::SameLine();
    if (ImGui::SmallButton("Blueprint")) {
        theme_undo_push();
        gX_I8 previousPath[sizeof(s_themePath)];
        memcpy(previousPath, s_themePath, sizeof(previousPath));
        strncpy(s_themePath, "resources/style/theme_blueprint.json", sizeof(s_themePath) - 1);
        s_themePath[sizeof(s_themePath) - 1] = '\0';
        if (!theme_load_path(s_themePath))
            memcpy(s_themePath, previousPath, sizeof(s_themePath));
    }
    ImGui::Separator();
    ImGui::InputTextWithHint("##savepath", "save path", s_themePath, sizeof(s_themePath));
    bool dirty = s_edited;
    if (ImGui::Button("Save theme")) theme_save(s_themePath);
    ImGui::SameLine();
    ImGui::SameLine();
    if (ImGui::Button("Close")) gX_Tools_RequestClose();
    if (ImGui::Button("Reload from file") && s_themePath[0])
        theme_load_path(s_themePath);
    if (s_lastError[0]) {
        ImGui::SameLine();
        ImGui::TextColored(ImVec4(1.0f, 0.45f, 0.35f, 1.0f), "%s", s_lastError);
    }
    if (dirty) {
        ImGui::SameLine();
        ImGui::TextColored(ImVec4(1.0f, 0.8f, 0.2f, 1.0f), "unsaved changes");
    }
#ifndef GX_LEAN_RELEASE
    //[ai: idea=GX-I299, reason="headless probe asserts actual token/dirty restoration"]
    {
        const gX_I8 *probe = getenv("GX_THEME_PROBE");
        if (probe && probe[0]) {
            gX_I32 count = gX_GUI_Style_TokenCount();
            gX_I32 probeIdx = -1;
            for (gX_I32 i = 0; i < count; i++) {
                const gX_I8 *key = gX_GUI_Style_TokenKey(i);
                const gX_I8 *group = gX_GUI_Style_TokenGroup(i);
                if (!key) continue;
                if (strcmp(key, probe) == 0) { probeIdx = i; break; }
                if (group && probe[0]) {
                    gX_I8 full[128];
                    snprintf((char *)full, sizeof(full), "%s.%s", group, key);
                    if (strcmp(full, probe) == 0) { probeIdx = i; break; }
                }
            }
            if (probeIdx >= 0) {
                gX_U8 bytes[4] = { 0, 0, 0, 0 };
                gX_U32 sz = theme_token_size(
                    gX_GUI_Style_TokenDatatype(probeIdx));
                if (sz > 4) sz = 4;
                gX_I0 *ptr = gX_GUI_Style_TokenPtr(probeIdx);
                if (ptr && sz > 0) memcpy(bytes, ptr, sz);
                static gX_U8 lastBytes[4] = { 0, 0, 0, 0 };
                static gX_I1 haveLast = 0;
                static gX_I32 lastDirty = -1;
                gX_I32 nowDirty = s_edited ? 1 : 0;
                if (!haveLast || memcmp(lastBytes, bytes, 4) != 0
                    || lastDirty != nowDirty) {
                    memcpy(lastBytes, bytes, 4);
                    haveLast = 1;
                    lastDirty = nowDirty;
                    gX_TraceLog(gX_LOG_INFO,
                        "THEME_EDITOR: probe key=%s value=%u,%u,%u,%u dirty=%d",
                        probe, bytes[0], bytes[1], bytes[2], bytes[3],
                        nowDirty);
                }
            }
        }
    }
#endif
    theme_edit_end_frame();
    ImGui::EndDisabled();
    ImGui::End();
    ImGui::PopItemWidth();
}

#ifndef GX_LEAN_RELEASE
//[ai: idea=GX-I294, reason="headless regression hooks for theme reload isolation"]
extern "C" gX_I32 gX_Tools_Theme_TestReload(const gX_I8 *path) {
    if (!path || !path[0]) return 0;
    strncpy(s_themePath, path, sizeof(s_themePath) - 1);
    s_themePath[sizeof(s_themePath) - 1] = '\0';
    return theme_load_path(s_themePath) ? 1 : 0;
}

extern "C" gX_I32 gX_Tools_Theme_TestDirty(gX_I0) {
    return s_edited ? 1 : 0;
}

extern "C" const gX_I8 *gX_Tools_Theme_TestPath(gX_I0) {
    return s_themePath;
}

extern "C" gX_I32 gX_Tools_Theme_TestBaseline(const gX_I8 *key, gX_U8 *out, gX_U32 cap) {
    if (!key || !out) return 0;
    for (gX_I32 i = 0; i < s_baselineCount; i++) {
        const gX_I8 *k = gX_GUI_Style_TokenKey(i);
        if (!k || strcmp((const char *)k, (const char *)key) != 0) continue;
        if (s_baseSize[i] == 0 || s_baseSize[i] > cap) return 0;
        memcpy(out, s_baseline[i], s_baseSize[i]);
        return (gX_I32)s_baseSize[i];
    }
    return 0;
}

extern "C" gX_I32 gX_Tools_Theme_TestEditColor(const gX_I8 *key,
    gX_U32 r, gX_U32 g, gX_U32 b, gX_U32 a) {
    if (!key || !key[0]) return 0;
    theme_undo_push();
    strncpy(s_pendingEditKey, key, sizeof(s_pendingEditKey) - 1);
    s_pendingEditKey[sizeof(s_pendingEditKey) - 1] = '\0';
    s_pendingEditColor[0] = (gX_U8)r;
    s_pendingEditColor[1] = (gX_U8)g;
    s_pendingEditColor[2] = (gX_U8)b;
    s_pendingEditColor[3] = (gX_U8)a;
    s_pendingEditSet = 1;
    theme_apply_pending_edit();
    return s_pendingEditSet ? 1 : 0;
}

extern "C" gX_I32 gX_Tools_Theme_TestSave(const gX_I8 *path) {
    return theme_save(path) ? 1 : 0;
}

extern "C" gX_I32 gX_Tools_Theme_TestResetAll(gX_I0) {
    theme_reset_tokens(NULL, 0, 1);
    return s_edited ? 1 : 0;
}

extern "C" gX_I32 gX_Tools_Theme_TestUndo(gX_I0) {
    theme_undo_pop();
    return s_edited ? 1 : 0;
}

extern "C" gX_I32 gX_Tools_Theme_TestRedo(gX_I0) {
    theme_redo_pop();
    return s_edited ? 1 : 0;
}
#endif