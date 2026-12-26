/**********************************************************************************************
*
*   [gX: src/gui/templates/settings.c]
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


//opencode: settings template — builder API, binds settings including live theme presets.
#include <stdio.h>

#include "settings.h"
#include "template_header.h"

#include "../builder.h"
#include "../binding.h"
#include "../gui.h"
#include "../canvas.h"
#include "../element/element.h"

#include "../../settings.h"
#include "../../common/enum.h"
#include "../../common/log.h"
#include "../../common/macros.h"
#if gX_ENABLE_SCENE == 1
    #include "../../scene/scene.h"
#endif
#include "../../main.h"

//opencode: tint a widget after the shared builder creates it, keeping its
//   hover animation synchronized with the new Settings accent surface.
static gX_I0 gX_GUI_Template_Settings_TintCurrent(gX_GUI_Builder *b, gX_Color color) {
    gX_GUI_Element_Color *hover;
    if (!b || !b->currentElement) return;
    b->currentElement->color = color;
    hover = gX_GUI_Element_Color_Get(b->currentElement, 0);
    if (hover) {
        hover->color = color;
        hover->colorOriginal = color;
    }
}

//[ai: idea=GX-I324, reason="shared Settings header, card, heading and footer helpers"]
static gX_I0 gX_GUI_Template_Settings_Header(gX_GUI_Builder *b,
    const gX_I8 *title, const gX_I8 *subtitle, gX_I1 showLevels) {
    gX_GUI_Builder_Element_Begin(b);
        gX_GUI_Builder_RectGrid(b, 0.80f, 0.80f, 0.08f, 0.34f);
        gX_GUI_Builder_ColorV(b, gui.style.blueprint.accentColor);
    gX_GUI_Builder_Element_End(b);
    gX_GUI_Builder_Element_Begin(b);
        gX_GUI_Builder_RectGrid(b, 0.98f, 0.76f, showLevels ? 2.18f : 4.0f, 0.36f);
        gX_GUI_Builder_Color(b, 0, 0, 0, 0);
        b->currentElement->stateRendering.RECT_NO_DRAW = true;
        gX_GUI_Builder_Text_Begin(b);
            gX_GUI_Builder_Text_Set(b, title);
            b->currentElement->stateRendering.TEXT_CENTER_Y = true;
            if (b->curText) {
                b->curText->fontSize = 24;
                b->curText->autoShrink = true;
                b->curText->color = gui.style.title2.saveHeaderText;
            }
        gX_GUI_Builder_Text_End(b);
    gX_GUI_Builder_Element_End(b);
    if (subtitle && subtitle[0]) {
        gX_GUI_Builder_Element_Begin(b);
            gX_GUI_Builder_RectGrid(b, 0.98f, 1.13f, 4.6f, 0.18f);
            gX_GUI_Builder_Color(b, 0, 0, 0, 0);
            b->currentElement->stateRendering.RECT_NO_DRAW = true;
            gX_GUI_Builder_Text_Begin(b);
                gX_GUI_Builder_Text_Set(b, subtitle);
                if (b->curText) {
                    b->curText->fontSize = 10;
                    b->curText->autoShrink = true;
                    b->curText->color = gui.style.title2.saveSlotText;
                }
            gX_GUI_Builder_Text_End(b);
        gX_GUI_Builder_Element_End(b);
    }
    if (showLevels) {
        gX_GUI_Builder_Widget_Radio(b, 3.25f, 0.78f, 1.15f, 0.32f,
            "Basic", GX_SETTINGS_UI_BASIC, &settings.uiLevel);
        gX_GUI_Builder_Widget_Radio(b, 4.50f, 0.78f, 1.45f, 0.32f,
            "Advanced", GX_SETTINGS_UI_ADVANCED, &settings.uiLevel);
        gX_GUI_Builder_Widget_Radio(b, 6.05f, 0.78f, 1.15f, 0.32f,
            "Expert", GX_SETTINGS_UI_EXPERT, &settings.uiLevel);
    }
    gX_GUI_Builder_Element_Begin(b);
        gX_GUI_Builder_RectGrid(b, 0.80f, 1.38f, 6.40f, 0.025f);
        gX_GUI_Builder_ColorV(b, gui.style.a11y.surfaceRaised);
    gX_GUI_Builder_Element_End(b);
}

static gX_I0 gX_GUI_Template_Settings_Card(gX_GUI_Builder *b,
    gX_F32 x, gX_F32 y, gX_F32 w, gX_F32 h) {
    gX_GUI_Builder_Element_Begin(b);
        gX_GUI_Builder_RectGrid(b, x, y, w, h);
        gX_GUI_Builder_ColorV(b, gui.style.a11y.surfaceOverlay);
        if (b->currentElement) b->currentElement->cornerRadius = gui.style.cornerRadius;
    gX_GUI_Builder_Element_End(b);
}

static gX_I0 gX_GUI_Template_Settings_CardHeading(gX_GUI_Builder *b,
    gX_F32 x, gX_F32 y, gX_F32 w, const gX_I8 *label) {
    gX_GUI_Builder_Element_Begin(b);
        gX_GUI_Builder_RectGrid(b, x, y + 0.02f, 0.06f, 0.22f);
        gX_GUI_Builder_ColorV(b, gui.style.blueprint.accentColor);
    gX_GUI_Builder_Element_End(b);
    gX_GUI_Builder_Element_Begin(b);
        gX_GUI_Builder_RectGrid(b, x + 0.16f, y, w - 0.16f, 0.28f);
        gX_GUI_Builder_Color(b, 0, 0, 0, 0);
        b->currentElement->stateRendering.RECT_NO_DRAW = true;
        gX_GUI_Builder_Text_Begin(b);
            gX_GUI_Builder_Text_Set(b, label);
            b->currentElement->stateRendering.TEXT_CENTER_Y = true;
            if (b->curText) {
                b->curText->fontSize = 14;
                b->curText->autoShrink = true;
                b->curText->color = gui.style.a11y.textOnOverlay;
            }
        gX_GUI_Builder_Text_End(b);
    gX_GUI_Builder_Element_End(b);
}

static gX_I0 gX_GUI_Template_Settings_Version(gX_GUI_Builder *b) {
    gX_GUI_Builder_Element_Begin(b);
        gX_GUI_Builder_RectGrid(b, 0.8f, 7.13f, 1.8f, 0.42f);
        gX_GUI_Builder_Color(b, 0, 0, 0, 0);
        b->currentElement->stateRendering.RECT_NO_DRAW = true;
        gX_GUI_Builder_Text_Begin(b);
            gX_GUI_Builder_Text_Set(b, "v0.46.0 BETA");
            b->currentElement->stateRendering.TEXT_CENTER_Y = true;
            if (b->curText) { b->curText->fontSize = 10; b->curText->color = gui.style.title2.versionText; }
        gX_GUI_Builder_Text_End(b);
    gX_GUI_Builder_Element_End(b);
}

//opencode: settings keyboard-bind labels and compact two-column layout.
static const gX_I8 *gX_Settings_BindLabels[gX_BIND_COMMON_AMOUNT] = {
    "Move Fwd", "Move Back", "Move Left", "Move Right", "Move Up", "Move Down",
    "Rotate CW", "Rotate CCW", "Tilt More", "Tilt Less", "Zoom More", "Zoom Less",
    "FOV Zoom", "FOV Wide", "FOV Reset", "Speed Fast", "Speed Slow", "Cursor",
    "Confirm", "Cancel", "Menu"
};

static const gX_I8 *gX_Settings_KeyLabel(gX_I32 key) {
    if (key < 0) return "--";
    return gX_Keys_String(key);
}

static gX_I0 gX_GUI_Template_Settings_BindLabel(gX_GUI_Builder *b,
    gX_F32 gx, gX_F32 gy, const gX_I8 *text) {
    gX_GUI_Builder_Element_Begin(b);
        //[ai: idea=GX-I317, reason="binding labels stop before the key column and use the paired panel text token"]
        //[ai: idea=GX-I324, reason="binding labels share the card inset and center vertically with key buttons"]
        gX_GUI_Builder_RectGrid(b, gx, gy, 1.1f, 0.30f);
        gX_GUI_Builder_Color(b, 0, 0, 0, 0);
        b->currentElement->stateRendering.RECT_NO_DRAW = true;
        gX_GUI_Builder_Text_Begin(b);
            gX_GUI_Builder_Text_Set(b, text);
            b->currentElement->stateRendering.TEXT_CENTER_Y = true;
            if (b->curText) {
                b->curText->fontSize = 11;
                b->curText->autoShrink = true;
                b->curText->color = gui.style.title2.saveSlotText;
            }
        gX_GUI_Builder_Text_End(b);
    gX_GUI_Builder_Element_End(b);
}

static gX_I0 gX_GUI_Template_Settings_BindButton(gX_GUI_Builder *b,
    gX_F32 gx, gX_F32 gy, gX_F32 gw, const gX_I8 *text,
    gX_GUI_BindCaptureContext *context) {
    gX_GUI_Builder_Element_Begin(b);
    if (!b->currentElement) return;
        gX_GUI_Builder_RectGrid(b, gx, gy, gw, 0.30f);
        gX_GUI_Builder_ColorV(b, gui.style.blueprint.accentColor);
        gX_GUI_Element_Template_Button(b->currentElement);
        gX_GUI_Builder_Text_Begin(b);
            gX_GUI_Builder_Text_Set(b, text);
            b->currentElement->stateRendering.TEXT_CENTER_X = true;
            b->currentElement->stateRendering.TEXT_CENTER_Y = true;
            if (b->curText) {
                b->curText->fontSize = 11;
                b->curText->autoShrink = true;
                b->curText->color = gui.style.buttonText;
            }
        gX_GUI_Builder_Text_End(b);
        gX_GUI_Builder_Widget_AddHoverColor(b, gX_WHITE, 0.35f);
        gX_GUI_Builder_Widget_AddHoverClickSounds(b);
        gX_GUI_OnClick_Context(b->currentElement, gX_Widget_OnClick_CaptureBind,
            context, sizeof(*context));
        gX_GUI_Builder_Widget_AddButtonAnimations(b, 0, 0);
    gX_GUI_Builder_Element_End(b);
}

static gX_I0 gX_GUI_Template_Settings_Bindings(gX_GUI_Builder *b) {
    //[ai: idea=GX-I317, reason="short-lived binding contexts only need to outlive the copying builder call"]
    //[ai: idea=GX-I324, reason="binding rows live in one grouped card with column headers and centered labels"]
    gX_GUI_BindCaptureContext bindContexts[gX_BIND_COMMON_AMOUNT][2];
    gX_GUI_Template_Settings_Card(b, 0.80f, 1.54f, 6.40f, 4.50f);
    for (gX_I32 i = 0; i < gX_BIND_COMMON_AMOUNT; i++) {
        gX_I32 column = i / 11;
        gX_I32 row = i % 11;
        gX_F32 x = column == 0 ? 1.0f : 4.1f;
        gX_F32 y = 1.72f + (gX_F32)row * 0.39f;
        gX_GUI_Template_Settings_BindLabel(b, x, y, gX_Settings_BindLabels[i]);
        for (gX_I32 slot = 0; slot < 2; slot++) {
            gX_I8 keyLabel[32];
            const gX_I8 *key = gX_Settings_KeyLabel(settings.bindKeys[i][slot]);
            if (input.bindCaptureActive && input.bindCaptureIndex == (gX_U32)i
                && input.bindCaptureSlot == (gX_U32)slot) key = "PRESS KEY";
            snprintf(keyLabel, sizeof(keyLabel), "%s", key);
            bindContexts[i][slot].bindIndex = (gX_U32)i;
            bindContexts[i][slot].keySlot = (gX_U32)slot;
            gX_GUI_Template_Settings_BindButton(b, x + 1.18f + (gX_F32)slot * 0.89f,
                y, 0.83f, keyLabel, &bindContexts[i][slot]);
        }
    }

    //[ai: idea=GX-I308, reason="binding-page Defaults resets keyboard bindings only and states the Escape recovery key"]
    gX_GUI_Builder_Widget_TextButton(b, 0.8f, 6.56f, 2.0f, 0.45f,
        "Reset Keys", gui.style.blueprint.accentColor, 0.35f,
        0, 0, gX_Widget_OnClick_ResetBindings, 0);
    gX_GUI_Builder_Widget_Button(b, 3.0f, 6.56f, 2.0f, 0.45f,
        "Save", 1, &settings.saveFlag);
    gX_GUI_Builder_Widget_TextButton(b, 5.2f, 6.56f, 2.0f, 0.45f,
        "Back", gui.style.title2.backBg, 0.35f,
        0, 0, gX_Widget_OnClick_BackToSettings, 0);
    gX_GUI_Builder_Element_Begin(b);
        gX_GUI_Builder_RectGrid(b, 0.8f, 6.12f, 6.4f, 0.30f);
        gX_GUI_Builder_ColorV(b, gui.style.a11y.surfaceSunken);
        if (b->currentElement) b->currentElement->cornerRadius = gui.style.cornerRadius;
    gX_GUI_Builder_Element_End(b);
    gX_GUI_Builder_Element_Begin(b);
        gX_GUI_Builder_RectGrid(b, 0.8f, 6.12f, 6.4f, 0.30f);
        gX_GUI_Builder_Color(b, 0, 0, 0, 0);
        b->currentElement->stateRendering.RECT_NO_DRAW = true;
        gX_GUI_Builder_Text_Begin(b);
            //[ai: idea=GX-I315, reason="key capture names Escape as the cancel gesture without changing the idle recovery hint"]
            gX_GUI_Builder_Text_Set(b, input.bindCaptureActive
                ? "Press a key; Esc cancels capture"
                : "Esc always backs out (recovery key)");
            b->currentElement->stateRendering.TEXT_CENTER_X = true;
            b->currentElement->stateRendering.TEXT_CENTER_Y = true;
            if (b->curText) {
                b->curText->fontSize = 11;
                b->curText->autoShrink = true;
                b->curText->color = gui.style.title2.saveSlotText;
            }
        gX_GUI_Builder_Text_End(b);
    gX_GUI_Builder_Element_End(b);
    gX_GUI_Template_Settings_Version(b);
}


gX_I0 gX_GUI_Template_Settings(gX_I32 canvasindex);
//[ai: idea=GX-I324, reason="size-optimize the template builder to keep the refresh within the lean payload cap"]
GX_NOINLINE_OPTIMIZE_OS
gX_I0 gX_GUI_Template_Settings(gX_I32 canvasindex) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasindex);
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas, "Settings", "settings panel", gX_GUI_TEMPLATE_SETTINGS);

    //ai: hide the title footer/hints behind the settings modal.
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 0.0f, 0.0f, (gX_F32)b.width, (gX_F32)b.height);
        //[ai: idea=GX-I317, reason="settings modal dimmer uses the shared escape dim token"]
        gX_GUI_Builder_ColorV(&b, gui.style.escape.dimOverlay);
        b.currentElement->state.IGNORE_OCCLUSION = true;
    gX_GUI_Builder_Element_End(&b);

    //opencode: menu shell unity — frame settings like the saves/extras views.
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, 0.5f, 0.5f, 7.0f, 7.2f);
        gX_GUI_Builder_ColorV(&b, gui.style.title2.savePanelBg);
    gX_GUI_Builder_Element_End(&b);

    //[ai: idea=GX-I324, reason="Settings uses an accent header, compact level selector and grouped cards"]
    if (settings.bindView) {
        gX_GUI_Template_Settings_Header(&b, (const gX_I8*)"KEYBOARD BINDINGS",
            (const gX_I8*)"Select a slot, then press a key", false);
        gX_GUI_Template_Settings_Bindings(&b);
        gX_GUI_Builder_Free(&b);
        return;
    }
    gX_I8 subtitle[64];
    gX_Settings_UILevel effective = gX_Settings_UILevelEffective();
    if (effective != (gX_Settings_UILevel)settings.uiLevel)
        snprintf((char*)subtitle, sizeof(subtitle),
            "Effective level: %s (override)",
            (const char*)gX_Settings_UILevelName((gX_I32)effective));
    else
        snprintf((char*)subtitle, sizeof(subtitle), "Player configuration");
    gX_GUI_Template_Settings_Header(&b, (const gX_I8*)"SETTINGS",
        subtitle, true);

    gX_GUI_Template_Settings_Card(&b, 0.80f, 1.54f, 3.0f, 1.90f);
    gX_GUI_Template_Settings_CardHeading(&b, 0.95f, 1.70f, 2.7f,
        (const gX_I8*)"Display");
    gX_GUI_Builder_Widget_ToggleSwitch(&b, 0.95f, 2.06f, 2.7f, 0.42f,
        "Fullscreen", &settings.fullScreen);
    gX_GUI_Builder_Widget_Stepper(&b, 0.95f, 2.58f, 2.7f, 0.42f,
        "FPS", &settings.targetFPS, gX_DATATYPE_F32, 15.0f, 30.0f, 240.0f);
    {
        gX_I8 resLabel[64];
        snprintf(resLabel, sizeof(resLabel),
            "Virtual: %ux%u", settings.screenWidth, settings.screenHeight);
        gX_GUI_Builder_Element_Begin(&b);
            gX_GUI_Builder_RectGrid(&b, 0.95f, 3.08f, 2.7f, 0.26f);
            gX_GUI_Builder_Color(&b, 0, 0, 0, 0);
            b.currentElement->stateRendering.RECT_NO_DRAW = true;
            gX_GUI_Builder_Text_Begin(&b);
                gX_GUI_Builder_Text_Set(&b, resLabel);
                b.currentElement->stateRendering.TEXT_CENTER_Y = true;
                if (b.curText) {
                    b.curText->fontSize = 14;
                    b.curText->autoShrink = true;
                    b.curText->color = gui.style.title2.saveSlotText;
                }
            gX_GUI_Builder_Text_End(&b);
        gX_GUI_Builder_Element_End(&b);
    }

    gX_GUI_Template_Settings_Card(&b, 0.80f, 3.58f, 3.0f, 1.16f);
    gX_GUI_Template_Settings_CardHeading(&b, 0.95f, 3.74f, 2.7f,
        (const gX_I8*)"Audio");
    gX_GUI_Builder_Widget_Slider(&b, 0.95f, 4.10f, 2.7f, 0.48f,
        "Volume", &settings.masterVolume, 0.0f, 2.0f);

    gX_GUI_Template_Settings_Card(&b, 0.80f, 4.88f, 3.0f, 1.54f);
    gX_GUI_Template_Settings_CardHeading(&b, 0.95f, 5.04f, 2.7f,
        (const gX_I8*)"UI Theme");
    gX_GUI_Builder_Widget_Radio(&b, 0.95f, 5.36f, 2.7f, 0.30f,
        "Default", GX_SETTINGS_UI_THEME_DEFAULT, &settings.uiThemePreset);
    gX_GUI_Builder_Widget_Radio(&b, 0.95f, 5.70f, 2.7f, 0.30f,
        "High contrast", GX_SETTINGS_UI_THEME_HIGH_CONTRAST, &settings.uiThemePreset);
    gX_GUI_Builder_Widget_Radio(&b, 0.95f, 6.04f, 2.7f, 0.30f,
        "Color-safe", GX_SETTINGS_UI_THEME_COLOR_VISION, &settings.uiThemePreset);

    {
        gX_I1 advanced = gX_Settings_UILevelAllows(GX_SETTINGS_UI_ADVANCED);
        gX_F32 accH = advanced ? 2.24f : 1.16f;
        gX_F32 ctrlY = advanced ? 3.92f : 2.84f;
        gX_F32 ctrlH = advanced ? 2.50f : 1.80f;
        gX_F32 sensY = advanced ? 4.46f : 3.34f;
        gX_F32 invertY = advanced ? 5.14f : 3.96f;
        gX_GUI_Template_Settings_Card(&b, 4.20f, 1.54f, 3.0f, accH);
        gX_GUI_Template_Settings_CardHeading(&b, 4.35f, 1.70f, 2.7f,
            (const gX_I8*)"Accessibility");
        //ai: A1 — wire the real preference; screen flash/shake effects do not
        //   exist in gX, so the old dead toggles are gone.
        gX_GUI_Builder_Widget_ToggleSwitch(&b, 4.35f, 2.04f, 2.7f, 0.44f,
            "Reduce Motion", &settings.reduceMotion);
        if (advanced) {
            gX_GUI_Builder_Widget_ToggleSwitch(&b, 4.35f, 2.58f, 2.7f, 0.44f,
                "Tool Keyboard Nav", &settings.toolKeyboardNav);
            //ai: "Tool UI" names the scope without truncating the shared slider box
            //   the way "Tool scale: 1.000" did.
            gX_GUI_Builder_Widget_Slider(&b, 4.35f, 3.12f, 2.7f, 0.48f,
                "Tool UI", &settings.toolUiScale, 1.0f, 1.75f);
        }

        gX_GUI_Template_Settings_Card(&b, 4.20f, ctrlY, 3.0f, ctrlH);
        gX_GUI_Template_Settings_CardHeading(&b, 4.35f, ctrlY + 0.16f, 2.7f,
            (const gX_I8*)"Controls");
        gX_GUI_Builder_Widget_Slider(&b, 4.35f, sensY, 2.7f, 0.48f,
            "Sensitivity", &settings.cameraSens, 0.5f, 10.0f);
        gX_GUI_Builder_Widget_ToggleSwitch(&b, 4.35f, invertY, 2.7f, 0.44f,
            "Invert Y", &settings.invertY);
        if (advanced) {
            gX_GUI_Builder_Widget_Slider(&b, 4.35f, 5.76f, 2.7f, 0.48f,
                "FOV", &settings.cameraFov, 60.0f, 120.0f);
        } else {
            gX_GUI_Template_Settings_Card(&b, 4.20f, 4.78f, 3.0f, 1.64f);
            gX_GUI_Template_Settings_CardHeading(&b, 4.35f, 4.94f, 2.7f,
                (const gX_I8*)"Advanced options");
            gX_GUI_Builder_Element_Begin(&b);
                gX_GUI_Builder_RectGrid(&b, 4.35f, 5.26f, 2.7f, 0.98f);
                gX_GUI_Builder_Color(&b, 0, 0, 0, 0);
                b.currentElement->stateRendering.RECT_NO_DRAW = true;
                gX_GUI_Builder_Text_Begin(&b);
                    gX_GUI_Builder_Text_Set(&b,
                        "Tool Keyboard Nav\nTool UI scale\nField of view\n\n"
                        "Pick Advanced or Expert.");
                    if (b.curText) {
                        b.curText->fontSize = 11;
                        b.curText->autoShrink = true;
                        b.curText->color = gui.style.a11y.textOnSunken;
                    }
                gX_GUI_Builder_Text_End(&b);
            gX_GUI_Builder_Element_End(&b);
        }
    }

    //opencode: action row combines settings actions and the keyboard-bindings view.
    gX_GUI_Builder_Widget_Button(&b, 0.8f, 6.56f, 1.45f, 0.45f,
        "Defaults", 1, &settings.resetFlag);
    gX_GUI_Template_Settings_TintCurrent(&b, gui.style.blueprint.latticeColor);
    gX_GUI_Builder_Widget_TextButton(&b, 2.4f, 6.56f, 1.75f, 0.45f,
        "Key Bindings", gui.style.blueprint.accentColor, 0.35f,
        0, 0, gX_Widget_OnClick_OpenKeyBindings, 0);
    gX_GUI_Builder_Widget_Button(&b, 4.3f, 6.56f, 1.3f, 0.45f,
        "Apply", 1, &settings.applyFlag);
    gX_GUI_Template_Settings_TintCurrent(&b, gui.style.blueprint.accentColor);
    gX_GUI_Builder_Widget_Button(&b, 5.75f, 6.56f, 1.45f, 0.45f,
        "Save", 1, &settings.saveFlag);

    // Back button — returns to escape menu
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, 3.0f, 7.13f, 2.0f, 0.42f);
        gX_GUI_Builder_ColorV(&b, gui.style.title2.backBg);
        gX_GUI_Element_Template_Button(b.currentElement);
        gX_GUI_Element_MakeClickable(b.currentElement);
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b, "BACK");
            b.currentElement->stateRendering.TEXT_CENTER_X = true;
            b.currentElement->stateRendering.TEXT_CENTER_Y = true;
            if (b.curText) { b.curText->fontSize = 14; b.curText->color = gui.style.title2.backText; }
        gX_GUI_Builder_Text_End(&b);
        gX_GUI_OnClick(b.currentElement, gX_Widget_OnClick_BackToEscapeMenu, 0);
    gX_GUI_Builder_Element_End(&b);

    //ai: version lives inside the settings panel now; the title footer leaked over subviews.
    gX_GUI_Template_Settings_Version(&b);

    gX_GUI_Builder_Free(&b);
}
