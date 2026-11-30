/**********************************************************************************************
*
*   [gX: src/rhi/rhi_gl.h]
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


//opencode: RHI GL — single inclusion point for GL types and functions.
//   Engine code includes this instead of glad.h/rlgl.h directly.
//   Only src/rhi/ and src/backend/ files may include glad.h/rlgl.h directly.
//   Desktop uses raylib's bundled glad.h (GL core 4.3); the opt-in GX_GLES
//   profile uses the generated external/glad_gles32 loader and raylib's ES3
//   context. raylib's rlgl.c also defines the desktop glad_gl* symbols. The
//   RL_* enums formerly taken from rlgl.h are provided by the RHI surface
//   (gX_RHI_*).
#ifndef RHI_GL_H
#define RHI_GL_H

#include "../common/config.h"

#if defined(GX_GLES)
    #include <glad/gles2.h>
    #define GLAD_GL_VERSION_4_3 0
    #define GLAD_GL_VERSION_3_3 1
    #define GLAD_GL_ARB_timer_query 0
    #define GLAD_GL_ARB_occlusion_query2 0
    #define GLAD_GL_ARB_debug_output 0
    #define glQueryCounter glQueryCounterEXT
    #define glGetQueryObjectui64v glGetQueryObjectui64vEXT
    #define glGetQueryObjectiv glGetQueryObjectivEXT
    #ifndef GL_TIMESTAMP
        #define GL_TIMESTAMP GL_TIMESTAMP_EXT
    #endif
    #ifndef GL_TIME_ELAPSED
        #define GL_TIME_ELAPSED GL_TIME_ELAPSED_EXT
    #endif
    // Desktop-only enums referenced by shared validation/state switches.
    // ES paths never select these targets at runtime.
    #ifndef GL_SAMPLES_PASSED
        #define GL_SAMPLES_PASSED 0x8914
    #endif
    #ifndef GL_FRAMEBUFFER_SRGB
        #define GL_FRAMEBUFFER_SRGB 0x8DB9
    #endif
    #ifndef GL_POLYGON_MODE
        #define GL_POLYGON_MODE 0x0B40
    #endif
    #ifndef GL_FILL
        #define GL_FILL 0x1B02
    #endif
    #ifndef GL_SAMPLER_1D
        #define GL_SAMPLER_1D 0x8B5D
    #endif
    #ifndef GL_INT_SAMPLER_1D
        #define GL_INT_SAMPLER_1D 0x8DC9
    #endif
    #ifndef GL_UNSIGNED_INT_SAMPLER_1D
        #define GL_UNSIGNED_INT_SAMPLER_1D 0x8DD1
    #endif
    #ifndef GL_TEXTURE_1D
        #define GL_TEXTURE_1D 0x0DE0
    #endif
    #ifndef GL_TEXTURE_BINDING_1D
        #define GL_TEXTURE_BINDING_1D 0x8068
    #endif
    #ifndef GL_DEPTH_COMPONENT32
        #define GL_DEPTH_COMPONENT32 0x81A7
    #endif
    #ifndef GL_IMAGE_1D
        #define GL_IMAGE_1D 0x904C
    #endif
    #ifndef GL_IMAGE_2D_RECT
        #define GL_IMAGE_2D_RECT 0x904F
    #endif
    #ifndef GL_IMAGE_1D_ARRAY
        #define GL_IMAGE_1D_ARRAY 0x9052
    #endif
    #ifndef GL_IMAGE_2D_MULTISAMPLE
        #define GL_IMAGE_2D_MULTISAMPLE 0x9055
    #endif
    #ifndef GL_IMAGE_2D_MULTISAMPLE_ARRAY
        #define GL_IMAGE_2D_MULTISAMPLE_ARRAY 0x9056
    #endif
    #ifndef GL_INT_IMAGE_1D
        #define GL_INT_IMAGE_1D 0x9057
    #endif
    #ifndef GL_INT_IMAGE_2D_RECT
        #define GL_INT_IMAGE_2D_RECT 0x905A
    #endif
    #ifndef GL_INT_IMAGE_1D_ARRAY
        #define GL_INT_IMAGE_1D_ARRAY 0x905D
    #endif
    #ifndef GL_INT_IMAGE_2D_MULTISAMPLE
        #define GL_INT_IMAGE_2D_MULTISAMPLE 0x9060
    #endif
    #ifndef GL_INT_IMAGE_2D_MULTISAMPLE_ARRAY
        #define GL_INT_IMAGE_2D_MULTISAMPLE_ARRAY 0x9061
    #endif
    #ifndef GL_UNSIGNED_INT_IMAGE_1D
        #define GL_UNSIGNED_INT_IMAGE_1D 0x9062
    #endif
    #ifndef GL_UNSIGNED_INT_IMAGE_2D_RECT
        #define GL_UNSIGNED_INT_IMAGE_2D_RECT 0x9065
    #endif
    #ifndef GL_UNSIGNED_INT_IMAGE_1D_ARRAY
        #define GL_UNSIGNED_INT_IMAGE_1D_ARRAY 0x9068
    #endif
    #ifndef GL_UNSIGNED_INT_IMAGE_2D_MULTISAMPLE
        #define GL_UNSIGNED_INT_IMAGE_2D_MULTISAMPLE 0x906B
    #endif
    #ifndef GL_UNSIGNED_INT_IMAGE_2D_MULTISAMPLE_ARRAY
        #define GL_UNSIGNED_INT_IMAGE_2D_MULTISAMPLE_ARRAY 0x906C
    #endif
    #define GX_RHI_GL_DEBUG_AVAILABLE (GLAD_GL_ES_VERSION_3_2 != 0)
#else
    #include <glad.h>
    #define GX_RHI_GL_DEBUG_AVAILABLE (GLAD_GL_VERSION_4_3 != 0)
#endif

#include "rhi.h"

#endif
