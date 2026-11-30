/**********************************************************************************************
*
*   [gX: src/rhi/rhi_depth_probe_stub.c]
*   gX — a game engine
*
*   Copyright (c) 2026 lanttu, opencode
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


//ai: GX-I171 — the depth-storage diagnostic uses desktop-only entry points.
//    The GLES profile keeps the public hook as a no-op.
#include "rhi_depth_probe.h"
#include "../common/log.h"

gX_I0 gX_RHI_Depth_Probe(gX_U32 sceneDepth, gX_U32 multisampleDepth)
{
    (void)sceneDepth;
    (void)multisampleDepth;
    gX_TraceLog(gX_LOG_WARNING,
        "RHI_DEPTH_PROBE: unavailable in the GLES profile");
}
