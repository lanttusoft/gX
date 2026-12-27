/**********************************************************************************************
*
*   [gX: src/gui/templates/templates.c]
*   gX — a game engine
*
*   Copyright (c) 2026 lanttu, opencode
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


//opencode: ported from gameX — essential templates using gX_GUI_Builder API.
//For GAME_BACKEND_GX, builder functions allocate elements without rendering,
//so templates build correctly but elements won't draw.

#include "template_header.h"
#include "../binding.h"
#include "../console_state.h"
#include "../console_playback.h"

#if gX_ENABLE_RENDERER == 1
    #include "../../renderer/renderer.h"
    #include "../../renderer/gfx/viewport_grid.h"

    //opencode: phase-1 GFX dashboard tile labels. The template owns
    //   composition; the renderer owns only the four live output RTs.
    static const gX_I8 *s_viewportGridLabels[GX_GFX_VIEWPORT_GRID_COUNT] = {
        "VIEW 1", "VIEW 2", "VIEW 3", "VIEW 4"
    };
#endif

//=============================================================================
// Demo
//=============================================================================

gX_I0 gX_GUI_Template_Demo(gX_I32 canvasindex);
gX_I0 gX_GUI_Template_Demo(gX_I32 canvasindex) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasindex);
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas, "Demo", "demo", gX_GUI_TEMPLATE_DEMO);

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 64, 64, 64, 64);
        gX_GUI_Builder_Color(&b, 0, 128, 0, 255);
        gX_GUI_Builder_Shader_Begin(&b);
            gX_GUI_Builder_Shader_Frag(&b, "guisurface.frag");
            gX_GUI_Builder_Shader_Draw(&b, true);
        gX_GUI_Builder_Shader_End(&b);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 256, 64, 400, 128);
        gX_GUI_Builder_Color(&b, 255, 0, 0, 255);
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b, "testing text");
            gX_GUI_Builder_Text_FontSize(&b, 24.0f);
        gX_GUI_Builder_Text_End(&b);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Free(&b);
}

//=============================================================================
// Demo2
//=============================================================================

gX_I0 gX_GUI_Template_Demo2(gX_I32 canvasindex);
gX_I0 gX_GUI_Template_Demo2(gX_I32 canvasindex) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasindex);
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas, "Demo2", "demo 2", gX_GUI_TEMPLATE_DEMO2);

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 64, 256, 64, 64);
        gX_GUI_Builder_Color(&b, 0, 255, 0, 255);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 64, 64, 256, 128);
        gX_GUI_Builder_Color(&b, 0, 0, 255, 255);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Free(&b);
}

//=============================================================================
// Scene — full-screen canvas. On GX backend, uses a solid fill since no
// renderer canvas texture is available.
//=============================================================================

gX_I0 gX_GUI_Template_Scene(gX_I32 canvasindex);
gX_I0 gX_GUI_Template_Scene(gX_I32 canvasindex) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasindex);
    //opencode: gX — transparent canvas. The scene (title gradient / GFX
    //   lavender sky) draws its own background; a white fill here would
    //   cover it.
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas, "Scene", "transparent full-screen canvas", gX_GUI_TEMPLATE_SCENE);
    gX_GUI_Builder_Free(&b);
}

//opencode: GUI composition endpoint for GX_GFX_GRID=1. Each texture pointer
//   refers into the single GFX renderer's stable viewport-grid state; no scene
//   data is duplicated and no UI rebuild is needed after RT allocation.
gX_I0 gX_GUI_Template_ViewportGrid(gX_I32 canvasindex);
gX_I0 gX_GUI_Template_ViewportGrid(gX_I32 canvasindex) {
#if gX_ENABLE_RENDERER == 1
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasindex);
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas, "ViewportGrid",
        "Shared GFX scene rendered in four GUI viewport tiles",
        gX_GUI_TEMPLATE_VIEWPORTGRID);
    gX_F32 margin = 8.0f;
    gX_F32 titleHeight = 28.0f;
    gX_F32 tileWidth = ((gX_F32)b.width - margin * 3.0f) * 0.5f;
    gX_F32 tileHeight = ((gX_F32)b.height - titleHeight - margin * 3.0f) * 0.5f;

    canvas->doTransition = false;
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 0.0f, 0.0f, (gX_F32)b.width, (gX_F32)b.height);
        gX_GUI_Builder_Color(&b, 8, 10, 16, 255);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, margin, 4.0f,
            (gX_F32)b.width - margin * 2.0f, titleHeight - 4.0f);
        gX_GUI_Builder_Color(&b, 20, 28, 42, 255);
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b, "GFX VIEWPORT GRID  |  shared scene, four cameras");
            gX_GUI_Builder_Text_FontSize(&b, 16.0f);
            gX_GUI_Builder_Text_Offset(&b, 8.0f, 3.0f);
            gX_GUI_Builder_Text_Color(&b, gX_WHITE);
        gX_GUI_Builder_Text_End(&b);
    gX_GUI_Builder_Element_End(&b);

    gX_RendererGFX *gfx = renderer.gfx.data;
    gX_I1 liveGrid = gX_RendererGFX_ViewportGrid_Enabled();
    for (gX_U32 i = 0; gfx && i < GX_GFX_VIEWPORT_GRID_COUNT; i++) {
        gX_U32 column = i % 2u;
        gX_U32 row = i / 2u;
        gX_F32 x = margin + (gX_F32)column * (tileWidth + margin);
        gX_F32 y = titleHeight + margin + (gX_F32)row * (tileHeight + margin);
        gX_Texture *texture = gX_RendererGFX_ViewportGrid_GetTexture(gfx, i);
        gX_I1 available = (texture && texture->id > 0);
        //[ai: idea=GX-I342] Keep the live texture element when the grid will
        //   render into its targets after this build; only a non-rendering
        //   grid shows the static unavailable identity.
        gX_I1 showTexture = (texture && (available || liveGrid));
        //[ai: idea=GX-I311, reason="unavailable grid tiles render an explicit dark identity instead of a blank white rectangle"]
        gX_GUI_Builder_Element_Begin(&b);
            gX_GUI_Builder_Rect(&b, x, y, tileWidth, tileHeight);
            if (showTexture) {
                gX_GUI_Builder_ColorV(&b, gX_WHITE);
                b.currentElement->stateRendering.RECT_NO_DRAW = true;
                gX_GUI_Builder_Texture_Begin(&b);
                    gX_GUI_Builder_Texture_Set(&b, texture);
                gX_GUI_Builder_Texture_End(&b);
            } else {
                gX_GUI_Builder_Color(&b, 18, 26, 40, 255);
            }
        gX_GUI_Builder_Element_End(&b);
        if (!showTexture) {
            gX_GUI_Builder_Element_Begin(&b);
                gX_GUI_Builder_Rect(&b, x + 12.0f,
                    y + tileHeight * 0.5f - 12.0f, tileWidth - 24.0f, 24.0f);
                gX_GUI_Builder_Color(&b, 0, 0, 0, 0);
                b.currentElement->stateRendering.RECT_NO_DRAW = true;
                gX_GUI_Builder_Text_Begin(&b);
                    gX_GUI_Builder_Text_Set(&b,
                        "renderer preview unavailable");
                    gX_GUI_Builder_Text_FontSize(&b, 13.0f);
                    b.currentElement->stateRendering.TEXT_CENTER_X = true;
                    gX_GUI_Builder_Text_Color(&b,
                        (gX_Color){150, 170, 205, 255});
                gX_GUI_Builder_Text_End(&b);
            gX_GUI_Builder_Element_End(&b);
        }
        //[ai: idea=GX-I311, reason="camera identifiers sit on compact dark backplates over any texture"]
        gX_GUI_Builder_Element_Begin(&b);
            gX_GUI_Builder_Rect(&b, x + 8.0f, y + 8.0f, 112.0f, 30.0f);
            gX_GUI_Builder_Color(&b, 10, 16, 26, 230);
            gX_GUI_Builder_Text_Begin(&b);
                gX_GUI_Builder_Text_Set(&b, s_viewportGridLabels[i]);
                gX_GUI_Builder_Text_FontSize(&b, 15.0f);
                gX_GUI_Builder_Text_Offset(&b, 8.0f, 0.0f);
                b.currentElement->stateRendering.TEXT_CENTER_Y = true;
                gX_GUI_Builder_Text_Color(&b, gX_WHITE);
            gX_GUI_Builder_Text_End(&b);
        gX_GUI_Builder_Element_End(&b);
    }
    gX_GUI_Builder_Free(&b);
#else
    (void)canvasindex;
#endif
}

//=============================================================================
// Example — color bar test using macros (legacy compatibility)
//=============================================================================

gX_I0 gX_GUI_Template_Example(gX_I32 canvasindex);
gX_I0 gX_GUI_Template_Example(gX_I32 canvasindex) {
    GUI_TEMPLATE_PROLOGUE(Example,"example gui template",EXAMPLE)
    
    GUI_TEMPLATE_ADD_ELEMENT_RECTWHD_COLOR(0.0f,7.0f,1.0f,1.0f,   0,  0,  0,127)
    GUI_TEMPLATE_ADD_ELEMENT_RECTWHD_COLOR(1.0f,7.0f,1.0f,1.0f,   0,  0,255,127)
    GUI_TEMPLATE_ADD_ELEMENT_RECTWHD_COLOR(2.0f,7.0f,1.0f,1.0f,   0,255,  0,127)
    GUI_TEMPLATE_ADD_ELEMENT_RECTWHD_COLOR(3.0f,7.0f,1.0f,1.0f,   0,255,255,127)
    GUI_TEMPLATE_ADD_ELEMENT_RECTWHD_COLOR(4.0f,7.0f,1.0f,1.0f, 255,  0,  0,127)
    GUI_TEMPLATE_ADD_ELEMENT_RECTWHD_COLOR(5.0f,7.0f,1.0f,1.0f, 255,  0,255,127)
    GUI_TEMPLATE_ADD_ELEMENT_RECTWHD_COLOR(6.0f,7.0f,1.0f,1.0f, 255,255,  0,127)
    GUI_TEMPLATE_ADD_ELEMENT_RECTWHD_COLOR(7.0f,7.0f,1.0f,1.0f, 255,255,255,127)
    
    GUI_TEMPLATE_EPILOGUE
}

//=============================================================================
// SDFT — minimal shader-rasterization repro (v0.2 debug)
//   Row A y=64:  batch-path red rect (control, 200x100 @ x64)
//   Row B y=200: batch-path blue rect + guisurface.frag attached (magenta expected)
//   Row C y=336: batch-path green rect + sdfmag.frag attached (magenta expected)
//=============================================================================
gX_I0 gX_GUI_Template_SDFT(gX_I32 canvasindex);
gX_I0 gX_GUI_Template_SDFT(gX_I32 canvasindex) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasindex);
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas, "SDFT", "sdf repro", gX_GUI_TEMPLATE_SDFT);

    // control: pure batch red
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 64, 64, 200, 100);
        gX_GUI_Builder_Color(&b, 255, 0, 0, 255);
    gX_GUI_Builder_Element_End(&b);

    // test 1: blue rect + guisurface (full SDF source)
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 300, 200, 200, 100);
        gX_GUI_Builder_Color(&b, 0, 0, 255, 255);
        gX_GUI_Builder_Shader_Begin(&b);
            gX_GUI_Builder_Shader_Frag(&b, "guisurface.frag");
            gX_GUI_Builder_Shader_Draw(&b, true);
        gX_GUI_Builder_Shader_End(&b);
    gX_GUI_Builder_Element_End(&b);

    // test 2: green rect + sdfmag (constant magenta)
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 536, 336, 200, 100);
        gX_GUI_Builder_Color(&b, 0, 255, 0, 255);
        gX_GUI_Builder_Shader_Begin(&b);
            gX_GUI_Builder_Shader_Frag(&b, "sdfmag.frag");
            gX_GUI_Builder_Shader_Draw(&b, true);
        gX_GUI_Builder_Shader_End(&b);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Free(&b);
}

//=============================================================================
// EscapeMenu — full pause overlay (ported from gameX, engine-scoped)
//=============================================================================

//opencode: v0.4.1 — full pause menu port from gameX. Blur + dim + panel +
//   title + engine buttons (Resume/Settings/Back to Title) + X close +
//   ESC hint. The game-side buttons (Inventory/Quests/Bestiary/Save Game)
//   are dropped per the pivot (engine-only). Consumes the gui.style.escape.*
//   tokens that the theme schema already carried (previously unused) and
//   the gui.ping blur machinery.
//ai: the console pause panel fits a centered native 560x560 area; the regular
//   pause template and editor surfaces retain their original grid geometry.
static gX_I0 console_pause_rect(gX_GUI_Builder *b,
    gX_F32 x, gX_F32 y, gX_F32 width, gX_F32 height)
{
    gX_F32 Scale = fminf((gX_F32)b->width / 1024.0f,
        (gX_F32)b->height / 768.0f);
    gX_GUI_Builder_Rect(b, ((gX_F32)b->width - 560.0f * Scale) * 0.5f + x * Scale,
        ((gX_F32)b->height - 560.0f * Scale) * 0.5f + y * Scale,
        width * Scale, height * Scale);
}

//ai: GUI-M3 — grid text must follow the height-limited cell size, not only
//   the width-based text scaler. 16:9 windows otherwise make labels taller
//   than their 0.5-grid rows (pause buttons and the debug overlay).
static gX_F32 grid_text_scale(gX_GUI_Builder *b) {
    if (b->width <= 0 || b->height <= 0) return 1.0f;
    gX_F32 widthScale = (gX_F32)b->width / 1024.0f;
    gX_F32 heightScale = (gX_F32)b->height / 768.0f;
    if (widthScale <= 0.0f) return 1.0f;
    return heightScale / widthScale;
}

//ai: explicit-size console button for split rows (video/output, playback).
static gX_I0 console_pause_button_at(gX_GUI_Builder *b, const gX_I8 *label,
    gX_F32 x, gX_F32 y, gX_F32 width, gX_F32 height,
    gX_I0 (*clickFn)(gX_I0 *), gX_F32 textScale)
{
    gX_GUI_Builder_Element_Begin(b);
        console_pause_rect(b, x, y, width, height);
        gX_GUI_Builder_Color(b, gui.style.escape.buttonBg.r, gui.style.escape.buttonBg.g,
            gui.style.escape.buttonBg.b, gui.style.escape.buttonBg.a);
        gX_GUI_Element_Template_Button(b->currentElement);
        gX_GUI_Builder_ColorV(b, gui.style.escape.buttonBg);
        gX_GUI_Builder_Widget_AddHoverColor(b, (gX_Color){127, 255, 127, 191}, 0.1f);
        gX_GUI_Builder_Class(b, "pause-btn");
        b->currentElement->state.FOCUSABLE = true;
        gX_GUI_Builder_Sound_Begin(b);
            b->curSound->sound = gX_Audio_SoundGet("buttonHover");
            b->curSound->execute.hovered = true;
            b->curSound->execute.once = true;
            b->curSound->params.volume = 0.5f;
        gX_GUI_Builder_Sound_End(b);
        gX_GUI_Builder_Sound_Begin(b);
            b->curSound->sound = gX_Audio_SoundGet("buttonConfirm");
            b->curSound->execute.clickedLeft = true;
            b->curSound->execute.once = true;
            b->curSound->params.volume = 0.7f;
        gX_GUI_Builder_Sound_End(b);
        gX_GUI_Builder_Text_Begin(b);
            gX_GUI_Builder_Text_Set(b, label);
            gX_GUI_Builder_Text_CenterX(b);
            gX_GUI_Builder_Text_CenterY(b);
            gX_GUI_Builder_Text_FontSize(b, 20.0f * textScale);
            if (b->curText) b->curText->autoShrink = true;
        gX_GUI_Builder_Text_End(b);
        gX_GUI_OnClick(b->currentElement, clickFn, 0);
    gX_GUI_Builder_Element_End(b);
}

//ai: the half-width playback row keeps Step and Fast Forward inside the
//   existing 560x560 console panel, below the five primary actions.
static gX_I0 console_playback_button(gX_GUI_Builder *b, const gX_I8 *label,
    gX_F32 x, gX_F32 width, gX_I0 (*clickFn)(gX_I0 *), gX_F32 textScale)
{
    console_pause_button_at(b, label, x, 432.0f, width, 44.0f, clickFn,
        textScale);
}

//ai: cartridge playback specializes this canvas as the compact gX-240 menu.
//   Callback-owned pause controls must not inherit Button_Standard's legacy title-scene writes.
gX_I0 gX_GUI_Template_EscapeMenu(gX_I32 canvasindex);
gX_I0 gX_GUI_Template_EscapeMenu(gX_I32 canvasindex) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasindex);
    //[ai: idea=GX-I311, reason="establish the full-screen canvasBox before builder grid math is derived"]
    if (canvas)
        canvas->canvasBox = (gX_Rectangle){0, 0, (gX_F32)maindata.screenWidth, (gX_F32)maindata.screenHeight};
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas, "EscapeMenu", "escape menu", gX_GUI_TEMPLATE_ESCAPEMENU);
    gX_I1 ConsoleMenu = arguments.cartridgeY2K
        || arguments.cartridgeRay1
        || arguments.cartridgeParticle;
    gX_F32 ConsoleTextScale = fminf(1.0f,
        (gX_F32)b.height * 4.0f / (3.0f * (gX_F32)b.width));
    if (ConsoleMenu)
        gX_TraceLog(gX_LOG_NOTICE, "CONSOLE_MENU: active");

    //opencode: blur shader element — reads from gui.ping for blurred background
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 0, 0, (gX_F32)b.width, (gX_F32)b.height);
        gX_GUI_Builder_Color(&b, 255, 255, 255, 255);
        gX_GUI_Builder_Shader_Begin(&b);
            gX_GUI_Builder_Shader_Frag(&b, "postprocess/blur.frag");
            gX_GUI_Builder_Shader_Draw(&b, true);
            gX_GUI_Builder_Shader_Uniform(&b, 0, (gX_F32v4){2.0f, 0.0f, 0.0f, 0.0f});
        gX_GUI_Builder_Shader_End(&b);
        b.currentElement->stateRendering.RECT_NO_DRAW = true;
        b.currentElement->state.IGNORE_OCCLUSION = true;
    gX_GUI_Builder_Element_End(&b);

    //opencode: semi-transparent overlay — token color + cssClass hook
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 0, 0, (gX_F32)b.width, (gX_F32)b.height);
        gX_GUI_Builder_Color(&b, gui.style.escape.dimOverlay.r, gui.style.escape.dimOverlay.g,
            gui.style.escape.dimOverlay.b, gui.style.escape.dimOverlay.a);
        gX_GUI_Builder_Class(&b, "pause-dim");
        b.currentElement->state.IGNORE_OCCLUSION = true;
    gX_GUI_Builder_Element_End(&b);

    //menu panel
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, 1.5f, 1.5f, 5.0f, 5.5f);
        if (ConsoleMenu) console_pause_rect(&b, 0, 0, 560, 560);
        gX_GUI_Builder_Color(&b, gui.style.escape.panelBg.r, gui.style.escape.panelBg.g,
            gui.style.escape.panelBg.b, gui.style.escape.panelBg.a);
        b.currentElement->cornerRadius = gui.style.cornerRadius;
        //opencode: production glass — themes with non-zero glass tokens get a
        //   glass pause panel; the flat fill is the fallback (default).
        gX_GUI_Builder_Shader_Begin(&b);
            gX_GUI_Builder_Shader_Glass(&b);
        gX_GUI_Builder_Shader_End(&b);
        gX_GUI_Builder_Class(&b, "pause-panel");
    gX_GUI_Builder_Element_End(&b);

    //panel title
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, 3.25f, 1.6f, 1.5f, 0.5f);
        if (ConsoleMenu) console_pause_rect(&b, 24, 20, 440, 52);
        gX_GUI_Builder_Color(&b, gui.style.escape.titleBarBg.r, gui.style.escape.titleBarBg.g,
            gui.style.escape.titleBarBg.b, gui.style.escape.titleBarBg.a);
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b,
                ConsoleMenu ? "gX-240" : "Pause");
            gX_GUI_Builder_Text_Color(&b, gui.style.escape.titleText);
            //[ai: idea=GX-I317, reason="center the pause heading optically at a distinct heading scale"]
            gX_GUI_Builder_Text_CenterX(&b);
            gX_GUI_Builder_Text_CenterY(&b);
            if (ConsoleMenu)
            {
                gX_GUI_Builder_Text_FontSize(&b, 22.0f * ConsoleTextScale);
            }
            else
            {
                gX_GUI_Builder_Text_FontSize(&b, gui.style.bodySize * 1.5f);
            }
        gX_GUI_Builder_Text_End(&b);
        gX_GUI_Builder_Class(&b, "pause-title");
    gX_GUI_Builder_Element_End(&b);

    //opencode: button helper macro — hover sound, focusable, click sound,
    //   token colors + cssClass hook
    //[ai: idea=GX-I311, reason="pause macro is non-console only; console layout uses console_pause_button_at"]
    #define GX_PAUSE_BTN(label, y, clickFn, arg) \
        gX_GUI_Builder_Element_Begin(&b); \
            gX_GUI_Builder_RectGrid(&b, 2.2f, y, 3.6f, 0.50f); \
            gX_GUI_Builder_Color(&b, gui.style.escape.buttonBg.r, gui.style.escape.buttonBg.g, \
                gui.style.escape.buttonBg.b, gui.style.escape.buttonBg.a); \
            gX_GUI_Element_Template_Button(b.currentElement); \
            gX_GUI_Builder_ColorV(&b, gui.style.escape.buttonBg); \
            gX_GUI_Builder_Widget_AddHoverColor(&b, (gX_Color){127, 255, 127, 191}, 0.1f); \
            gX_GUI_Builder_Class(&b, "pause-btn"); \
            b.currentElement->state.FOCUSABLE = true; \
            gX_GUI_Builder_Sound_Begin(&b); \
                b.curSound->sound = gX_Audio_SoundGet("buttonHover"); \
                b.curSound->execute.hovered = true; \
                b.curSound->execute.once = true; \
                b.curSound->params.volume = 0.5f; \
            gX_GUI_Builder_Sound_End(&b); \
            gX_GUI_Builder_Sound_Begin(&b); \
                b.curSound->sound = gX_Audio_SoundGet("buttonConfirm"); \
                b.curSound->execute.clickedLeft = true; \
                b.curSound->execute.once = true; \
                b.curSound->params.volume = 0.7f; \
            gX_GUI_Builder_Sound_End(&b); \
            gX_GUI_Builder_Text_Begin(&b); \
                gX_GUI_Builder_Text_Set(&b, label); \
                gX_GUI_Builder_Text_CenterX(&b); \
                gX_GUI_Builder_Text_CenterY(&b); \
                gX_GUI_Builder_Text_FontSize(&b, 36.0f * grid_text_scale(&b)); \
                gX_GUI_Builder_Text_Spacing(&b, 5); \
                if (b.curText) b.curText->autoShrink = true; \
            gX_GUI_Builder_Text_End(&b); \
            gX_GUI_OnClick(b.currentElement, clickFn, (gX_I0*)(gX_U64)(uintptr_t)arg); \
        gX_GUI_Builder_Element_End(&b)

    if (ConsoleMenu) {
        const gX_I8 *VideoLabel = !maindata.virtualScreen ? "Video: Native"
            : (maindata.consoleOutputWidth != 320
                || maindata.consoleOutputHeight != 240 ? "Video: Virtual"
                : (maindata.consoleSSAA > 1 ? "Video: SSAA 2x"
                    : (maindata.presentFilter ? "Video: Soft"
                        : "Video: Sharp")));
        const gX_I8 *LoadLabel = gX_ConsoleState_Exists(1)
            ? "Load Slot 1" : "Load Slot 1 (empty)";
        console_pause_button_at(&b, "Resume", 24.0f, 96.0f, 512.0f, 48.0f,
            gX_Widget_OnClick_CloseEscapeMenu, ConsoleTextScale);
        console_pause_button_at(&b, "Save Slot 1 (F5)", 24.0f, 152.0f,
            512.0f, 48.0f, gX_Widget_OnClick_ConsolePauseSave,
            ConsoleTextScale);
        console_pause_button_at(&b, LoadLabel, 24.0f, 208.0f, 512.0f, 48.0f,
            gX_Widget_OnClick_ConsolePauseLoad, ConsoleTextScale);
        console_pause_button_at(&b, VideoLabel, 24.0f, 264.0f, 512.0f, 48.0f,
            gX_Widget_OnClick_ConsolePauseVideo, ConsoleTextScale);
        {
            gX_I1 Native = !maindata.virtualScreen
                || maindata.consoleOutputWidth != 320
                || maindata.consoleOutputHeight != 240;
            const gX_I8 *PrismLabel = Native ? "PRISM-1: N/A"
                : (maindata.consolePRISM1 ? "PRISM-1: ON" : "PRISM-1: OFF");
            const gX_I8 *GrainLabel = Native ? "GRAIN: N/A"
                : (maindata.consoleGrain ? "GRAIN: ON" : "GRAIN: OFF");
            console_pause_button_at(&b, PrismLabel, 24.0f, 320.0f, 248.0f,
                48.0f, gX_Widget_OnClick_ConsolePRISM, ConsoleTextScale);
            if (Native) b.currentElement->state.DISABLED = true;
            console_pause_button_at(&b, GrainLabel, 288.0f, 320.0f, 248.0f,
                48.0f, gX_Widget_OnClick_ConsoleGrain, ConsoleTextScale);
            if (Native) b.currentElement->state.DISABLED = true;
        }
        console_pause_button_at(&b, "Exit to Shell", 24.0f, 376.0f, 512.0f,
            48.0f, gX_Widget_OnClick_ConsoleExitShell, ConsoleTextScale);
        {
            gX_I8 FastForward[24];
            gX_I32 Multiplier = gX_ConsolePlayback_FastForward();
            if (Multiplier > 0)
                snprintf(FastForward, sizeof(FastForward), "FF: %dx", Multiplier);
            else
                snprintf(FastForward, sizeof(FastForward), "FF: Off");
            console_playback_button(&b, "Step (F6)", 24.0f, 248.0f,
                gX_Widget_OnClick_ConsolePauseStep, ConsoleTextScale);
            console_playback_button(&b, FastForward, 288.0f, 248.0f,
                gX_Widget_OnClick_ConsolePauseFastForward, ConsoleTextScale);
        }
    } else {
        GX_PAUSE_BTN("Resume", 2.35f,
            gX_Widget_OnClick_CloseEscapeMenu, 0);
        GX_PAUSE_BTN("Settings", 3.00f,
            gX_Widget_OnClick_OpenSettings, 0);
        GX_PAUSE_BTN("Back to Title", 3.65f,
            gX_Widget_OnClick_SwitchToTitle, 0);

        gX_GUI_Builder_Widget_Slider(&b, 2.3f, 4.55f, 3.4f, 0.34f,
            "Master", &settings.masterVolume, 0.0f, 2.0f);
        gX_GUI_Builder_Widget_Slider(&b, 2.3f, 4.92f, 3.4f, 0.34f,
            "Music", &settings.musicVolume, 0.0f, 1.0f);
        gX_GUI_Builder_Widget_Slider(&b, 2.3f, 5.29f, 3.4f, 0.34f,
            "Effects", &settings.sfxVolume, 0.0f, 1.0f);
        gX_GUI_Builder_Widget_Slider(&b, 2.3f, 5.66f, 3.4f, 0.34f,
            "Synth", &settings.synthVolume, 0.0f, 1.0f);
    }


    #undef GX_PAUSE_BTN

    //close button (top-right of panel)
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, 6.1f, 1.6f, 0.4f, 0.4f);
        if (ConsoleMenu) console_pause_rect(&b, 492, 20, 44, 44);
        gX_GUI_Builder_Color(&b, gui.style.escape.closeBg.r, gui.style.escape.closeBg.g,
            gui.style.escape.closeBg.b, gui.style.escape.closeBg.a);
        gX_GUI_Element_Template_Button(b.currentElement);
        gX_GUI_Builder_Widget_AddHoverColor(&b, (gX_Color){127, 255, 127, 191}, 0.1f);
        gX_GUI_Builder_Class(&b, "pause-close");
        b.currentElement->state.FOCUSABLE = true;
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b, "X");
            gX_GUI_Builder_Text_CenterX(&b);
            gX_GUI_Builder_Text_CenterY(&b);
            //[ai: idea=GX-I317, reason="pause close glyph shares overlay close scale and optical centering"]
            if (b.curText) {
                b.curText->fontSize = ConsoleMenu
                    ? 18.0f * ConsoleTextScale : gui.style.bodySize;
                b.curText->autoShrink = true;
            }
        gX_GUI_Builder_Text_End(&b);
        gX_GUI_OnClick(b.currentElement, gX_Widget_OnClick_CloseEscapeMenu, 0);
    gX_GUI_Builder_Element_End(&b);

    //Esc hint text
    //ai: hint chip — a quiet dark backing keeps the light hint legible on the
    //   Aero glass panel (the bare panel can composite light scene pixels).
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, 2.65f, 6.30f, 2.7f, 0.55f);
        if (ConsoleMenu) console_pause_rect(&b, 24, 486, 512, 56);
        //[ai: idea=GX-I342] keep this non-interactive hint strip out of the
        //   SDF cursor-light pass so Aero's glow cannot wash out the hint text.
        gX_GUI_Builder_ColorV(&b, gui.style.a11y.surfaceSunken);
        b.currentElement->stateRendering.RECT_SDF_SURFACE = 0;
        b.currentElement->cornerRadius = gui.style.cornerRadius;
    gX_GUI_Builder_Element_End(&b);
    gX_GUI_Builder_Element_Begin(&b);
        //opencode: the hint was 1.5 grid units wide for a 254px label (layout
        //   pass); widen the box and keep a shrink guard for themes with
        //   wider type.
        gX_GUI_Builder_RectGrid(&b, 2.8f, 6.35f, 2.4f, 0.4f);
        if (ConsoleMenu) console_pause_rect(&b, 36, 494, 488, 44);
        gX_GUI_Builder_Color(&b, 0, 0, 0, 0);
        b.currentElement->stateRendering.RECT_NO_DRAW = true;
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b,
                ConsoleMenu ? "F6 STEP   F7 FF\nSTART / ESC RESUME   SOUTH SELECT   EAST BACK" : "ESC to close");
            gX_GUI_Builder_Text_Color(&b, gui.style.a11y.textOnSunken);
            gX_GUI_Builder_Text_CenterX(&b);
            //[ai: idea=GX-I327, reason="regular and console hints share vertical centering inside the hint chip"]
            gX_GUI_Builder_Text_CenterY(&b);
            if (b.curText) b.curText->autoShrink = true;
            //[ai: idea=GX-I317, reason="keyboard hint uses caption scale distinct from action buttons"]
            if (b.curText && !ConsoleMenu)
                b.curText->fontSize = gui.style.smallSize;
            if (ConsoleMenu)
            {
                //ai: two hint lines must clear the playback row and the
                //   panel bottom; 14px keeps both lines inside the chip.
                gX_GUI_Builder_Text_FontSize(&b, 14.0f * ConsoleTextScale);
            }
        gX_GUI_Builder_Text_End(&b);
        gX_GUI_Builder_Class(&b, "pause-hint");
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Free(&b);
}

//=============================================================================
// DebugDisplay — live engine stats overlay (gX: rebuilds every frame while
//   SHOW_DEBUGDISPLAY is set, so the text rows carry current values)
//=============================================================================

//opencode: v0.4.1 — unified FPS counter (same D10 pattern as the direct-
//   draw FPS overlay in gX_Drawing_FPS; kept here so canvas text can show it)
static gX_I32 gX_GUI_DebugDisplay_FPS(gX_I0) {
    static gX_F64 lastFpsUpdate = 0.0;
    static gX_I32 frameCount = 0;
    static gX_I32 currentFps = 0;
    gX_F64 now = gX_Time_Get();
    frameCount++;
    if (now - lastFpsUpdate >= 1.0) {
        currentFps = frameCount;
        frameCount = 0;
        lastFpsUpdate = now;
    }
    return currentFps;
}

gX_I0 gX_GUI_Template_DebugDisplay(gX_I32 canvasindex);
gX_I0 gX_GUI_Template_DebugDisplay(gX_I32 canvasindex) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasindex);
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas, "DebugDisplay", "debug overlay", gX_GUI_TEMPLATE_DEBUGDISPLAY);

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 8, 8, 280, 132);
        //[ai: idea=GX-I318, reason="telemetry panel uses the shared overlay surface token"]
        gX_GUI_Builder_ColorV(&b, gui.style.shared.panelDark);
    gX_GUI_Builder_Element_End(&b);

    gX_I8 value[4][128];
    const gX_I8 *labels[5];
    gX_I32 fps = gX_GUI_DebugDisplay_FPS();

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_Rect(&b, 16, 14, 260, 20);
        gX_GUI_Builder_Color(&b, 0, 0, 0, 0);
        b.currentElement->stateRendering.RECT_NO_DRAW = true;
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b, "debug display");
            gX_GUI_Builder_Text_Color(&b, gui.style.a11y.textOnOverlay);
            //opencode: rows are 18-20px tall — the 32px default clipped every
            //   label into the next row (layout pass); widget scale fits.
            if (b.curText) { b.curText->fontSize = gui.style.smallSize * grid_text_scale(&b); b.curText->autoShrink = true; }
        gX_GUI_Builder_Text_End(&b);
    gX_GUI_Builder_Element_End(&b);

    snprintf(value[0], sizeof(value[0]), "%d", fps);
    snprintf(value[1], sizeof(value[1]), "%s", gX_Scenes_String(maindata.masterIndex));
    snprintf(value[2], sizeof(value[2]), "%ux%u", maindata.screenWidth, maindata.screenHeight);
    snprintf(value[3], sizeof(value[3]), "%u", gui.canvases.amount);
    labels[0] = (const gX_I8 *)"fps";
    labels[1] = (const gX_I8 *)"scene";
    labels[2] = (const gX_I8 *)"screen";
    labels[3] = (const gX_I8 *)"canvases";
    labels[4] = NULL;

    for (gX_I32 i = 0; labels[i]; i++) {
        gX_GUI_Builder_Element_Begin(&b);
            gX_GUI_Builder_Rect(&b, 16, 40 + (gX_F32)i * 22.0f, 84, 18);
            gX_GUI_Builder_Color(&b, 0, 0, 0, 0);
            b.currentElement->stateRendering.RECT_NO_DRAW = true;
            gX_GUI_Builder_Text_Begin(&b);
                gX_GUI_Builder_Text_Set(&b, labels[i]);
                gX_GUI_Builder_Text_Color(&b, gui.style.a11y.textOnSunken);
                if (b.curText) { b.curText->fontSize = gui.style.smallSize * grid_text_scale(&b); b.curText->autoShrink = true; }
            gX_GUI_Builder_Text_End(&b);
        gX_GUI_Builder_Element_End(&b);
        gX_GUI_Builder_Element_Begin(&b);
            gX_GUI_Builder_Rect(&b, 108, 40 + (gX_F32)i * 22.0f, 164, 18);
            gX_GUI_Builder_Color(&b, 0, 0, 0, 0);
            b.currentElement->stateRendering.RECT_NO_DRAW = true;
            gX_GUI_Builder_Text_Begin(&b);
                gX_GUI_Builder_Text_Set(&b, value[i]);
                gX_GUI_Builder_Text_Color(&b, gui.style.a11y.textOnOverlay);
                if (b.curText) { b.curText->fontSize = gui.style.smallSize * grid_text_scale(&b); b.curText->autoShrink = true; }
            gX_GUI_Builder_Text_End(&b);
        gX_GUI_Builder_Element_End(&b);
    }

    gX_GUI_Builder_Free(&b);
}

//=============================================================================
// Message — toast popup (ported from gameX; gX previously SET toastMessage
//   but never rendered it — the Message canvas was empty)
//=============================================================================

gX_I0 gX_GUI_Template_Message(gX_I32 canvasindex);
//[ai: idea=GX-I334, reason="size-optimize the toast builder to keep multiline containment within the lean payload"]
GX_NOINLINE_OPTIMIZE_OS
gX_I0 gX_GUI_Template_Message(gX_I32 canvasindex) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasindex);
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas, "Message", "message overlay", gX_GUI_TEMPLATE_MESSAGE);
    //[ai: idea=GX-I312, reason="compact content-sized toast reserves a close column and bounds wrapped text"]
    //[ai: idea=GX-I330, reason="top-anchor compact toast over a subtle dim with height from actual wrapped lines"]
    const gX_I8 *message = gui.state.toastMessage[0]
        ? gui.state.toastMessage : (const gX_I8 *)"message";
    gX_F32 bodySize = gui.style.bodySize > 0.0f ? gui.style.bodySize : 18.0f;
    gX_F32 heightDiv = b.heightDiv > 0.0f ? b.heightDiv : 96.0f;
    gX_F32 charUnits = 0.122f * (bodySize / 18.0f);
    gX_U32 msgLen = (gX_U32)strlen((const char *)message);
    if (msgLen == 0) msgLen = 1;
    gX_F32 panelW = 0.20f + (gX_F32)msgLen * charUnits + 0.62f + 0.10f;
    if (panelW < 2.6f) panelW = 2.6f;
    if (panelW > 5.6f) panelW = 5.6f;
    gX_F32 textW = panelW - 0.20f - 0.62f - 0.10f;
    if (textW < 0.5f) textW = 0.5f;
    gX_F32 panelX = (8.0f - panelW) * 0.5f;
    gX_F32 panelY = 0.35f;
    gX_F32 closeSize = 0.38f;
    gX_I32 panelSlot = -1;
    gX_I32 leftSlot = -1;
    gX_I32 textSlot = -1;

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, 0.0f, 0.0f, 8.0f, 8.0f);
        gX_GUI_Builder_Color(&b, 0, 0, 0, 80);
    gX_GUI_Builder_Element_End(&b);
    gX_GUI_Builder_Element_Begin(&b);
        panelSlot = b.elementIndex;
        gX_GUI_Builder_RectGrid(&b, panelX, panelY, panelW, 0.60f);
        gX_GUI_Builder_ColorV(&b, gui.style.a11y.surfaceSunken);
    gX_GUI_Builder_Element_End(&b);
    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, panelX, panelY, panelW, 0.04f);
        gX_GUI_Builder_ColorV(&b, gui.style.blueprint.accentColor);
    gX_GUI_Builder_Element_End(&b);
    gX_GUI_Builder_Element_Begin(&b);
        leftSlot = b.elementIndex;
        gX_GUI_Builder_RectGrid(&b, panelX, panelY, 0.04f, 0.60f);
        gX_GUI_Builder_ColorV(&b, gui.style.blueprint.accentColor);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Element_Begin(&b);
        textSlot = b.elementIndex;
        gX_GUI_Builder_RectGrid(&b, panelX + 0.20f, panelY + 0.17f,
            textW, 0.26f);
        gX_GUI_Builder_Color(&b, 0, 0, 0, 0);
        b.currentElement->stateRendering.RECT_NO_DRAW = true;
        b.currentElement->stateRendering.TEXT_CENTER_Y = true;
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b, message);
            gX_GUI_Builder_Text_Color(&b, gui.style.a11y.textOnSunken);
            gX_GUI_Builder_Text_FontSize(&b, bodySize);
            gX_GUI_Builder_Text_Wrap(&b, true);
        gX_GUI_Builder_Text_End(&b);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Element *textEl = (gX_GUI_Element*)gX_Heap_SeekPtr_Index(
        &canvas->elements, (gX_U32)textSlot);
    gX_F32 textHeight = 0.0f;
    if (textEl) {
        gX_GUI_Element_Text_Layout layout =
            gX_GUI_Element_Text_Analyze(textEl, 0);
        if (layout.bounds.height > 0.0f) {
            textHeight = layout.bounds.height;
        } else if (layout.lineHeight > 0.0f) {
            gX_I32 charsPerLine = (gX_I32)(textW / charUnits);
            if (charsPerLine < 8) charsPerLine = 8;
            gX_I32 estLines = (gX_I32)((msgLen + (gX_U32)charsPerLine - 1u)
                / (gX_U32)charsPerLine);
            if (estLines < 1) estLines = 1;
            if (estLines > 8) estLines = 8;
            textHeight = (gX_F32)estLines * layout.lineHeight;
        }
        //[ai: idea=GX-I334, reason="shrink pathological multiline toast text to stay inside the capped panel"]
        gX_F32 maxTextHeight = (5.4f - 0.34f) * heightDiv * 0.98f;
        if (textHeight > maxTextHeight) {
            gX_GUI_Element_Text *text =
                gX_GUI_Element_Text_Get(textEl, 0);
            if (text) {
                text->fontSize *= maxTextHeight / textHeight;
                gX_F32 shrunk = gX_GUI_Element_Text_Analyze(
                    textEl, 0).bounds.height;
                textHeight = shrunk > 0.0f ? shrunk : maxTextHeight;
            }
        }
    }
    gX_F32 panelH = 0.60f;
    if (textHeight > 0.0f) {
        panelH = textHeight / heightDiv + 0.36f;
        if (panelH < 0.60f) panelH = 0.60f;
        if (panelH > 5.4f) panelH = 5.4f;
    }
    gX_GUI_Element *panelEl = (gX_GUI_Element*)gX_Heap_SeekPtr_Index(
        &canvas->elements, (gX_U32)panelSlot);
    if (panelEl) panelEl->rect.height = panelH * heightDiv;
    gX_GUI_Element *leftEl = (gX_GUI_Element*)gX_Heap_SeekPtr_Index(
        &canvas->elements, (gX_U32)leftSlot);
    if (leftEl) leftEl->rect.height = panelH * heightDiv;
    if (textEl) textEl->rect.height = (panelH - 0.34f) * heightDiv;
    gX_F32 closeX = panelX + panelW - 0.14f - closeSize;
    gX_F32 closeY = panelY + (panelH - closeSize) * 0.5f;

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, closeX, closeY, closeSize, closeSize);
        gX_GUI_Builder_ColorV(&b, gui.style.a11y.surfaceRaised);
        gX_GUI_Element_Template_Button(b.currentElement);
        b.currentElement->state.FOCUSABLE = true;
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b, "X");
            gX_GUI_Builder_Text_Color(&b, gui.style.a11y.textOnRaised);
            //[ai: idea=GX-I317, reason="message close glyph matches the overlay close scale"]
            gX_GUI_Builder_Text_FontSize(&b, gui.style.bodySize);
            b.currentElement->stateRendering.TEXT_CENTER_X = true;
            b.currentElement->stateRendering.TEXT_CENTER_Y = true;
            if (b.curText) b.curText->autoShrink = true;
        gX_GUI_Builder_Text_End(&b);
        gX_GUI_OnClick(b.currentElement, gX_Widget_OnClick_DismissToast, 0);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Free(&b);
}

//=============================================================================
// Dialog — modal confirm/alert (F1). Dim backdrop + centered panel with title,
//   message, OK and optional Cancel. Buttons request close; the update
//   boundary drains it after dispatch so the stored onOk/onCancel fires and
//   the modal stack pops to the menu (if any).
//=============================================================================

//ai: GX-I114 G1 — buttons request close; Dialog_Close would clear the canvas
//    and free this callback's data heap while dispatch is still on its stack.
static gX_I0 gX_Dialog_OnOk_Clicked(gX_I0 *arg) {
    (void)arg;
    gX_GUI_Dialog_RequestClose(true);
}

static gX_I0 gX_Dialog_OnCancel_Clicked(gX_I0 *arg) {
    (void)arg;
    gX_GUI_Dialog_RequestClose(false);
}

gX_I0 gX_GUI_Template_Dialog(gX_I32 canvasindex);
gX_I0 gX_GUI_Template_Dialog(gX_I32 canvasindex) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(canvasindex);
    gX_GUI_Builder b = gX_GUI_Builder_New(canvas, "Dialog", "modal dialog", gX_GUI_TEMPLATE_DIALOG);
    gX_I1 hasCancel = gui.dialogHasCancel;
    //[ai: idea=GX-I312, reason="dialog sizes to wrapped title/body and shrinks action labels inside bounded buttons"]
    const gX_I8 *title = gui.dialogTitle[0]
        ? gui.dialogTitle : (const gX_I8 *)"Confirm";
    const gX_I8 *message = gui.dialogMessage[0]
        ? gui.dialogMessage : (const gX_I8 *)"Are you sure?";
    const gX_I8 *okLabel = gui.dialogOkLabel[0]
        ? gui.dialogOkLabel : (const gX_I8 *)"OK";
    const gX_I8 *cancelLabel = gui.dialogCancelLabel[0]
        ? gui.dialogCancelLabel : (const gX_I8 *)"Cancel";
    gX_F32 bodySize = gui.style.bodySize > 0.0f ? gui.style.bodySize : 18.0f;
    gX_F32 titleSize = bodySize * 1.35f;
    gX_F32 heightDiv = b.heightDiv > 0.0f ? b.heightDiv : 96.0f;
    gX_F32 panelW = 4.6f;
    gX_F32 panelPadX = 0.22f;
    gX_F32 innerW = panelW - panelPadX * 2.0f;
    gX_U32 titleLen = (gX_U32)strlen((const char *)title);
    gX_U32 msgLen = (gX_U32)strlen((const char *)message);
    if (titleLen == 0) titleLen = 1;
    if (msgLen == 0) msgLen = 1;
    gX_F32 titleCharUnits = 0.17f * (titleSize / 24.0f);
    gX_F32 bodyCharUnits = 0.13f * (bodySize / 18.0f);
    gX_I32 titleChars = (gX_I32)(innerW / titleCharUnits);
    gX_I32 bodyChars = (gX_I32)(innerW / bodyCharUnits);
    if (titleChars < 8) titleChars = 8;
    if (bodyChars < 10) bodyChars = 10;
    gX_I32 titleLines = (gX_I32)((titleLen + (gX_U32)titleChars - 1u)
        / (gX_U32)titleChars);
    gX_I32 bodyLines = (gX_I32)((msgLen + (gX_U32)bodyChars - 1u)
        / (gX_U32)bodyChars);
    if (titleLines < 1) titleLines = 1;
    if (titleLines > 6) titleLines = 6;
    if (bodyLines < 1) bodyLines = 1;
    if (bodyLines > 10) bodyLines = 10;
    gX_F32 titleH = (gX_F32)titleLines * (titleSize * 1.5f / heightDiv) + 0.04f;
    gX_F32 bodyH = (gX_F32)bodyLines * (bodySize * 1.5f / heightDiv) + 0.06f;
    gX_F32 topPad = 0.18f;
    gX_F32 titleGap = 0.08f;
    gX_F32 dividerH = 0.04f;
    gX_F32 dividerGap = 0.12f;
    gX_F32 buttonGap = 0.26f;
    gX_F32 buttonH = 0.55f;
    gX_F32 bottomPad = 0.22f;
    gX_F32 panelH = topPad + titleH + titleGap + dividerH + dividerGap
        + bodyH + buttonGap + buttonH + bottomPad;
    if (panelH > 7.4f) panelH = 7.4f;
    gX_F32 panelX = (8.0f - panelW) * 0.5f;
    gX_F32 panelY = (8.0f - panelH) * 0.5f;
    if (panelY < 0.2f) panelY = 0.2f;
    gX_F32 titleY = panelY + topPad;
    gX_F32 dividerY = titleY + titleH + titleGap;
    gX_F32 bodyY = dividerY + dividerH + dividerGap;
    gX_F32 buttonY = bodyY + bodyH + buttonGap;
    if (buttonY + buttonH > 7.8f) buttonY = 7.8f - buttonH;

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, 0.0f, 0.0f, 8.0f, 8.0f);
        //[ai: idea=GX-I317, reason="dialog dimmer and action surfaces use theme tokens"]
        gX_GUI_Builder_ColorV(&b, gui.style.shared.panelDark);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, panelX, panelY, panelW, panelH);
        gX_GUI_Builder_ColorV(&b, gui.style.a11y.surfaceSunken);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, panelX, dividerY, panelW, dividerH);
        gX_GUI_Builder_ColorV(&b, gui.style.blueprint.accentColor);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, panelX + panelPadX, titleY,
            innerW, titleH);
        gX_GUI_Builder_Color(&b, 0, 0, 0, 0);
        b.currentElement->stateRendering.RECT_NO_DRAW = true;
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b, title);
            gX_GUI_Builder_Text_Color(&b, gui.style.a11y.textOnSunken);
            gX_GUI_Builder_Text_FontSize(&b, titleSize);
            gX_GUI_Builder_Text_Wrap(&b, true);
        gX_GUI_Builder_Text_End(&b);
    gX_GUI_Builder_Element_End(&b);

    gX_GUI_Builder_Element_Begin(&b);
        gX_GUI_Builder_RectGrid(&b, panelX + panelPadX, bodyY,
            innerW, bodyH);
        gX_GUI_Builder_Color(&b, 0, 0, 0, 0);
        b.currentElement->stateRendering.RECT_NO_DRAW = true;
        gX_GUI_Builder_Text_Begin(&b);
            gX_GUI_Builder_Text_Set(&b, message);
            gX_GUI_Builder_Text_Color(&b, gui.style.a11y.textOnSunken);
            gX_GUI_Builder_Text_FontSize(&b, bodySize);
            gX_GUI_Builder_Text_Wrap(&b, true);
        gX_GUI_Builder_Text_End(&b);
    gX_GUI_Builder_Element_End(&b);

    if (hasCancel) {
        gX_GUI_Builder_Element_Begin(&b);
            gX_GUI_Builder_RectGrid(&b, panelX + 0.25f, buttonY, 1.95f, buttonH);
            gX_GUI_Builder_ColorV(&b, gui.style.a11y.surfaceRaised);
            gX_GUI_Element_MakeClickable(b.currentElement);
            b.currentElement->state.FOCUSABLE = true;
            gX_GUI_Builder_Text_Begin(&b);
                gX_GUI_Builder_Text_Set(&b, cancelLabel);
                gX_GUI_Builder_Text_Color(&b, gui.style.a11y.textOnRaised);
                gX_GUI_Builder_Text_FontSize(&b, bodySize);
                b.currentElement->stateRendering.TEXT_CENTER_X = true;
                b.currentElement->stateRendering.TEXT_CENTER_Y = true;
                if (b.curText) b.curText->autoShrink = true;
            gX_GUI_Builder_Text_End(&b);
            gX_GUI_OnClick(b.currentElement, gX_Dialog_OnCancel_Clicked, 0);
        gX_GUI_Builder_Element_End(&b);

        gX_GUI_Builder_Element_Begin(&b);
            gX_GUI_Builder_RectGrid(&b, panelX + panelW - 0.25f - 1.95f,
                buttonY, 1.95f, buttonH);
            gX_GUI_Builder_ColorV(&b, gui.style.title2.quitBg);
            gX_GUI_Element_MakeClickable(b.currentElement);
            b.currentElement->state.FOCUSABLE = true;
            gX_GUI_Builder_Text_Begin(&b);
                gX_GUI_Builder_Text_Set(&b, okLabel);
                gX_GUI_Builder_Text_Color(&b, gui.style.title2.quitText);
                gX_GUI_Builder_Text_FontSize(&b, bodySize);
                b.currentElement->stateRendering.TEXT_CENTER_X = true;
                b.currentElement->stateRendering.TEXT_CENTER_Y = true;
                if (b.curText) b.curText->autoShrink = true;
            gX_GUI_Builder_Text_End(&b);
            gX_GUI_OnClick(b.currentElement, gX_Dialog_OnOk_Clicked, 0);
        gX_GUI_Builder_Element_End(&b);
    } else {
        gX_GUI_Builder_Element_Begin(&b);
            gX_GUI_Builder_RectGrid(&b, panelX + (panelW - 2.2f) * 0.5f,
                buttonY, 2.2f, buttonH);
            gX_GUI_Builder_ColorV(&b, gui.style.selectedBg);
            gX_GUI_Element_MakeClickable(b.currentElement);
            b.currentElement->state.FOCUSABLE = true;
            gX_GUI_Builder_Text_Begin(&b);
                gX_GUI_Builder_Text_Set(&b, okLabel);
                gX_GUI_Builder_Text_Color(&b, gui.style.buttonText);
                gX_GUI_Builder_Text_FontSize(&b, bodySize);
                b.currentElement->stateRendering.TEXT_CENTER_X = true;
                b.currentElement->stateRendering.TEXT_CENTER_Y = true;
                if (b.curText) b.curText->autoShrink = true;
            gX_GUI_Builder_Text_End(&b);
            gX_GUI_OnClick(b.currentElement, gX_Dialog_OnOk_Clicked, 0);
        gX_GUI_Builder_Element_End(&b);
    }

    gX_GUI_Builder_Free(&b);
}
