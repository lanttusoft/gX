/**********************************************************************************************
*
*   [gX: src/gui/templates/lab_common.c]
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
*
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/

#include "lab_common.h"

#include "template_header.h"
#include "../binding.h"
#include "../style.h"

gX_I0 gX_GUI_Template_Lab_Shadow(gX_GUI_Builder *b,
    gX_F32 gridX, gX_F32 gridY)
{
    gX_GUI_Builder_Element_Begin(b);
        gX_GUI_Builder_RectGrid(b, gridX + 0.06f, gridY + 0.08f, 2.0f, 2.15f);
        gX_GUI_Builder_Color(b, 8, 8, 18, 130);
        gX_GUI_Builder_Shader_Begin(b);
            gX_GUI_Builder_Shader_Frag(b, "guisurface.frag");
            gX_GUI_Builder_Shader_Draw(b, true);
            gX_GUI_Builder_Shader_Uniform(b, 0, (gX_F32v4){
                gui.style.cornerRadius, 0.0f, 0.0f, 0.0f});
            gX_GUI_Builder_Shader_Uniform(b, 1,
                (gX_F32v4){0.0f, 0.0f, 0.0f, 1.0f});
            gX_GUI_Builder_Shader_Uniform(b, 2,
                (gX_F32v4){0.0f, 0.0f, 0.0f, 1.0f});
        gX_GUI_Builder_Shader_End(b);
    gX_GUI_Builder_Element_End(b);
}

//[ai: idea=GX-I307, reason="defer lab teardown until canvas dispatch completes so the Back callback storage stays valid"]
static gX_I1 gX_GUI_Template_LabClosePending = false;
static gX_I32 gX_GUI_Template_LabCloseTemplate = gX_GUI_TEMPLATE_NULL;
static gX_U32 gX_GUI_Template_LabCloseGeneration = 0;

gX_I1 gX_GUI_Template_Lab_RequestClose(gX_I32 templateID) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(2);
    if (!canvas || (gX_U32)(templateID - gX_GUI_TEMPLATE_THEMLAB) > 2u)
        return false;
    if (canvas->templateID != templateID
        || gui.auditTemplateID != templateID) return false;
    gX_GUI_Template_LabClosePending = true;
    gX_GUI_Template_LabCloseTemplate = templateID;
    gX_GUI_Template_LabCloseGeneration = canvas->buildGeneration;
    return true;
}

gX_I1 gX_GUI_Template_Lab_RequestActiveClose(gX_I0) {
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(2);
    return canvas ? gX_GUI_Template_Lab_RequestClose(canvas->templateID) : false;
}

gX_I0 gX_GUI_Template_Lab_FlushPending(gX_I0) {
    if (!gX_GUI_Template_LabClosePending) return;
    gX_I32 templateID = gX_GUI_Template_LabCloseTemplate;
    gX_U32 generation = gX_GUI_Template_LabCloseGeneration;
    gX_GUI_Template_LabClosePending = false;
    gX_GUI_Template_LabCloseTemplate = gX_GUI_TEMPLATE_NULL;
    gX_GUI_Template_LabCloseGeneration = 0;
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(2);
    if (!canvas || canvas->templateID != templateID
        || canvas->buildGeneration != generation
        || gui.auditTemplateID != templateID) return;
    extern gX_I32 gX_GUI_Template_TitleGX_GetView(gX_I0);
    extern gX_I32 gX_GUI_Template_TitleGX_ExtrasCardSlot(gX_I32 which);
    gui.auditTemplateID = -1;
    gX_GUI_Canvas_Clear(canvas);
    canvas->templateID = gX_GUI_TEMPLATE_NULL;
    if (gui.canvases.meta && gui.canvases.amount > 2) {
        gui.canvases.meta[2].UPDATE = false;
        gui.canvases.meta[2].DRAW = false;
    }
    gX_GUI_Canvas *title = gX_GUI_Canvas_FromIndex(0);
    if (title) title->refresh = true;
    //[ai: idea=GX-I307, reason="rebuild the title through its owner path even when a CLI-opened lab replaced the initial build"]
    gX_GUI_AddMake(gX_GUI_TEMPLATE_TITLEGX, 0);
    gX_GUI_Focus_Clear();
    //[ai: idea=GX-I331, reason="closing a gallery returns focus to its originating EXTRAS card after title rebuild"]
    if (gX_GUI_Template_TitleGX_GetView() == TITLEGX_VIEW_EXTRAS) {
        gX_I32 which = templateID == gX_GUI_TEMPLATE_THEMLAB ? 2
            : (templateID == gX_GUI_TEMPLATE_MATERIALSLAB ? 4 : 5);
        gui.focusRestoreCanvasID = 0;
        gui.focusRestoreElementID =
            gX_GUI_Template_TitleGX_ExtrasCardSlot(which);
    }
}

gX_I0 gX_GUI_Template_Lab_Back(gX_I0 *arg) {
    gX_I32 requested = (gX_I32)(gX_U64)(uintptr_t)arg;
    gX_GUI_Canvas *canvas = gX_GUI_Canvas_FromIndex(2);
    if (!canvas) return;
    gX_I32 active = canvas->templateID;
    if (requested != gX_GUI_TEMPLATE_NULL && requested != active) return;
    (void)gX_GUI_Template_Lab_RequestClose(active);
}
