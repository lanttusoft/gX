/**********************************************************************************************
*
*   [gX: src/renderer/water.h]
*   gX — a game engine
*
*   Copyright (c) 2025-2026 lanttu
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


#ifndef RENDERER_WATER_H
#define RENDERER_WATER_H

#ifdef __cplusplus
extern "C" {
#endif

#include "../common/types.h"
#include "../common/types/state.h"

#define GX_WATER_MAX_RIPPLES 16

//opencode: water plane mesh
#define GX_WATER_PLANE_SIZE_X   40.0f
#define GX_WATER_PLANE_SIZE_Z   40.0f
//ai: authored visible pool extent; the shader fades alpha at this boundary.
//    The default keeps the legacy full 40x40 plane.
#define GX_WATER_POOL_HALF_SIZE_DEFAULT 20.0f
#define GX_WATER_POOL_HALF_SIZE_MIN      2.0f
#define GX_WATER_POOL_EDGE_MARGIN        2.0f
//ai: depth-tint density is per world unit; zero preserves the legacy gradient.
#define GX_WATER_DEPTH_DENSITY_DEFAULT   0.35f
#define GX_WATER_DEPTH_DENSITY_MAX       2.0f
// N64 uses lower tessellation (32x32 = 1K verts) vs PC (128x128 = 16K verts)
#define GX_WATER_PLANE_SEGMENTS 128 //opencode: 257^2 verts overflows the U16 index buffer — do not raise without U32 indices
#define GX_WATER_MAX_WAVES      6

//opencode: ripple operational constants
#define GX_WATER_RIPPLE_SPAWN_INTERVAL 1.5f     // seconds between automatic spawns
#define GX_WATER_RIPPLE_POS_RANGE      15.0f    // spawn position range from origin
#define GX_WATER_RIPPLE_AMP_MIN        0.1f     // minimum random amplitude at spawn
#define GX_WATER_RIPPLE_AMP_MAX        0.5f     // maximum random amplitude at spawn
#define GX_WATER_RIPPLE_INIT_RADIUS    0.5f     // initial ripple radius at spawn
#define GX_WATER_RIPPLE_INIT_PHASE     0.0f     // initial ripple phase at spawn
#define GX_WATER_RIPPLE_INIT_LIFETIME  0.0f     // initial ripple lifetime at spawn
#define GX_WATER_RIPPLE_ANGULAR_SPEED  4.0f     // phase change rate (radians/sec)
#define GX_WATER_RIPPLE_EXPAND_SPEED   2.0f     // radial expansion speed (units/sec)
#define GX_WATER_RIPPLE_FADE_FACTOR    0.997f   // per-60Hz-step amplitude decay reference
#define GX_WATER_RIPPLE_AMP_THRESHOLD  0.005f   // cull ripples below this amplitude
#define GX_WATER_RIPPLE_MAX_LIFETIME   8.0f     // maximum ripple lifetime (seconds)
//ai: footstep sources stay small and recycle the weakest slot instead of
//    refusing new steps when the 16-ripple pool is full.
#define GX_WATER_RIPPLE_FOOTSTEP_AMP   0.025f
#define GX_WATER_RIPPLE_FOOTSTEP_MAX   0.08f
//ai: reusable wading source defaults; stride phase advances by distance.
#define GX_WATER_WADE_STRIDE_DEFAULT        0.75f
#define GX_WATER_WADE_FOOT_OFFSET_DEFAULT   0.12f
#define GX_WATER_WADE_AMPLITUDE_DEFAULT     GX_WATER_RIPPLE_FOOTSTEP_AMP
#define GX_WATER_WADE_MAX_STEPS             8

//opencode: standalone water camera
#define GX_WATER_STANDALONE_CAM_POS_Y  2.0f
#define GX_WATER_STANDALONE_CAM_POS_Z  5.0f
#define GX_WATER_STANDALONE_CAM_TAR_Y -0.3f

//opencode: external ripple spawn
#define GX_WATER_RIPPLE_SPAWN_RADIUS 0.3f

//opencode: forward decl for GFX integration
typedef struct gX_RendererGFX gX_RendererGFX;

//ai: caller-owned walking source. The phase advances by world distance, so
//    the step cadence is frame-rate independent; feet alternate around the
//    movement direction and outside-pool contacts are counted as rejected.
typedef struct gX_RendererWater_WadeSource {
    gX_F32v2 position;
    gX_F32v2 direction;
    gX_F32 phase;
    gX_F32 strideLength;
    gX_F32 footOffset;
    gX_F32 stepAmplitude;
    gX_I32 stepCount;
    gX_I32 leftSteps;
    gX_I32 rightSteps;
    gX_I32 rejectedSteps;
    gX_I32 audioSteps;
    gX_I1 initialized;
    gX_I1 rightFoot;
} gX_RendererWater_WadeSource;

typedef struct gX_RendererWater {
    gX_I8 name[128];
    gX_I8 description[256];

    gX_LoadingState loadingstate;

    // Shader
    gX_Shader shader;
    //ai: GX-I108 — one-shot linked-program sampler witness.
    gX_U32 samplerAuditedId;
    gX_I32 shader_timeLoc;
    gX_I32 shader_resLoc;
    gX_I32 shader_camposLoc;
    gX_I32 shader_camtarLoc;
    gX_I32 shader_camupLoc;
    gX_I32 shader_camfovLoc;
    //ai: scene fog on the above-water surface (standard-shader contract).
    gX_I32 shader_fogEnabledLoc;
    gX_I32 shader_fogNearLoc;
    gX_I32 shader_fogFarLoc;
    gX_I32 shader_fogColorLoc;

    // Wave uniform locations
    gX_I32 shader_waveCountLoc;
    gX_I32 shader_waveDirsLoc[GX_WATER_MAX_WAVES];
    gX_I32 shader_waveAmpsLoc[GX_WATER_MAX_WAVES];
    gX_I32 shader_waveFreqsLoc[GX_WATER_MAX_WAVES];
    gX_I32 shader_waveSpeedsLoc[GX_WATER_MAX_WAVES];
    gX_I32 shader_waveSteepsLoc[GX_WATER_MAX_WAVES];

    // Ripple uniform locations
    gX_I32 shader_rippleCountLoc;
    gX_I32 shader_ripplePosLoc[GX_WATER_MAX_RIPPLES];
    gX_I32 shader_rippleAmpLoc[GX_WATER_MAX_RIPPLES];
    gX_I32 shader_rippleRadiusLoc[GX_WATER_MAX_RIPPLES];
    gX_I32 shader_ripplePhaseLoc[GX_WATER_MAX_RIPPLES];
    //ai: independent height scale; 0 keeps normal rings on a near-flat surface.
    gX_I32 shader_rippleHeightScaleLoc;
    //ai: authored pool boundary shared by the surface edge and SSR footprint.
    gX_I32 shader_poolHalfSizeLoc;
    gX_I32 shader_poolCenterLoc;

    // Sky/sun uniform locations
    gX_I32 shader_skyBoxLoc;
    gX_I32 shader_skyTex2DLoc;   // 2D panorama fallback
    gX_I32 shader_skyUse2DLoc;   // bool: 1=use skyTex2D, 0=use skyBox cubemap
    gX_I32 shader_skyGfxLutLoc;  //ai: GFX SSS sky LUT uses no +0.5 yaw offset
    //ai: G08 — explicit flat-sky fallback when no current cube/LUT source exists.
    gX_I32 shader_skyFallbackLoc;
    gX_I32 shader_skyFallbackColorLoc;
    gX_I32 shader_underwaterLoc; // bool: 1=camera below water surface
    gX_I32 shader_sunDirLoc;
    gX_I32 shader_sunColorLoc;
    gX_I32 shader_sunBrightLoc;

    // GFX shared uniform locations (matView, matProjection)
    gX_I32 shader_matViewLoc;
    gX_I32 shader_matProjLoc;
    gX_I32 shader_matModelLoc;
    //opencode: velocity replay uses the same water program with a compact
    //   current/previous clip-space branch; color shading remains mode 0.
    gX_I32 shader_velocityModeLoc;
    gX_I32 shader_velocityCurrVPLoc;
    gX_I32 shader_velocityPrevVPLoc;
    gX_I32 shader_velocityPrevTimeLoc;

    // Mesh
    gX_Model model;
    gX_Texture tex;

    //opencode: custom VAO (bypasses raylib mesh upload which produces invalid VAOs)
    gX_U32 customVao;
    gX_U32 customVbo;
    gX_U32 customEbo;
    gX_I32 customTriCount;

    //opencode: editable water appearance persists as source paths and values.
    gX_Texture normalMapTex;
    gX_TextLine normalMapPath;
    gX_F32      normalMapStrength;
    gX_F32v2    normalMapScale;
    //ai: independent shader-generated surface detail controls, saved with GFX presets.
    gX_F32      proceduralNormalStrength;
    gX_F32      proceduralNormalScale;
    //ai: authored UV-units-per-second rates; zero freezes detail without disabling normals.
    gX_F32v2    normalMapScroll;
    gX_Color    tint;
    gX_I32     shader_normalMapLoc;
    gX_I32     shader_normalStrengthLoc;
    gX_I32     shader_normalScaleLoc;
    gX_I32     shader_proceduralNormalStrengthLoc;
    gX_I32     shader_proceduralNormalScaleLoc;
    gX_I32     shader_normalScrollLoc;
    gX_I32     shader_tintLoc;

    // Wave state
    gX_I32  waveCount;
    gX_F32  waveDirections[GX_WATER_MAX_WAVES];
    gX_F32  waveAmplitudes[GX_WATER_MAX_WAVES];
    gX_F32  waveFrequencies[GX_WATER_MAX_WAVES];
    gX_F32  waveSpeeds[GX_WATER_MAX_WAVES];
    gX_F32  waveSteepness[GX_WATER_MAX_WAVES];

    // Ripple state
    gX_I32   rippleCount;
    gX_F32v2 ripplePos[GX_WATER_MAX_RIPPLES];
    gX_F32   rippleAmp[GX_WATER_MAX_RIPPLES];
    gX_F32   rippleRadius[GX_WATER_MAX_RIPPLES];
    gX_F32   ripplePhase[GX_WATER_MAX_RIPPLES];
    gX_F32   rippleLifetime[GX_WATER_MAX_RIPPLES];
    gX_F32   rippleTimer;
    //ai: 0 = normal-only rings, 1 = full authored ripple height (default).
    gX_F32   rippleHeightScale;
    //ai: authored gate for periodic ripple sources only; explicit splashes remain independent.
    gX_I1    automaticRipples;

    // Sky cubemap (standalone mode)
    gX_Texture skyCubemap;
    gX_I1      skyCubemapLoaded;

    // Sun direction (standalone mode)
    gX_F32v3 sunDirection;
    gX_F32v3 sunColorVec;
    gX_F32   sunBrightnessVal;

    // GFX reference (when integrated)
    gX_RendererGFX *gfxRef;

    // Plane position / height
    gX_F32 planeHeight;
    //ai: visible half extent of the square pool; 20 = the legacy 40x40 plane.
    gX_F32 poolHalfSize;
    //ai: world-space pool center on the XZ plane; zero preserves legacy.
    gX_F32v2 poolCenter;
    //ai: opt-in scene-depth tint; density 0 preserves the legacy height gradient.
    gX_I1 depthTintEnabled;
    gX_F32 depthDensity;

    //opencode: buoyancy demo — floating test object
    gX_Model  buoyModel;              // sphere mesh
    gX_F32v3  buoyPos;                // world position
    gX_F32v3  buoyVel;                // velocity
    gX_F32    buoyRadius;             // sphere radius
    gX_I1     buoySplashDone;         // prevent repeat splash ripples
    gX_I1     enableAudio;            //opencode: disable when used as GFX sub-renderer
    //opencode: --lake calm water - still-lake state: ripple rain off,
    //   wave amps scaled at scene setup (uploads read struct per frame).
    gX_I1     calmWater;

    //ai: authored runtime refraction enable; default off preserves legacy water.
    gX_I1 sceneRefractionEnabled;
    //ai: pass-local immutable pre-water inputs; never part of the preset schema.
    gX_RenderTexture refractionCapture;
    gX_I1 refractionValid;
    gX_I1 refractionTraced;

} gX_RendererWater;

gX_I32 gX_RendererWater_Load(gX_RendererWater *water);
gX_I32 gX_RendererWater_Unload(gX_RendererWater *water);

gX_I0 gX_RendererWater_Update(gX_RendererWater *water);
gX_I0 gX_RendererWater_Draw(gX_RendererWater *water);

//opencode: draw to specific RT with camera override (for GFX integration)
gX_I0 gX_RendererWater_DrawTo(gX_RendererWater *water, gX_RenderTexture *target,
                              gX_Camera3D *cam, gX_Matrix *viewMat, gX_Matrix *projMat);
gX_I0 gX_RendererWater_DrawVelocity(gX_RendererWater *water,
                                    gX_Matrix *currVP, gX_Matrix *prevVP,
                                    gX_I1 hasPrevVP);

//opencode: spawn a ripple at world position
gX_I0 gX_RendererWater_SpawnRipple(gX_RendererWater *water, gX_F32 x, gX_F32 z,
                                    gX_F32 amplitude);

//ai: footstep/wading source. Clamps to a small amplitude, recycles the weakest
//    live ripple when the pool is full, and leaves periodic rain independent.
gX_I0 gX_RendererWater_SpawnFootstepRipple(gX_RendererWater *water,
                                    gX_F32 x, gX_F32 z, gX_F32 strength);

//ai: authored pool extent test. Ripple sources outside the visible pool are
//    ignored; the default half-size 20 matches the legacy plane.
gX_I1 gX_RendererWater_Contains(gX_RendererWater *water, gX_F32 x, gX_F32 z);

//ai: reusable wading source. Defaults/Reset initialize a caller-owned state;
//    Update advances the stride by the XZ distance and spawns alternating
//    footstep ripples inside the pool. Returns the number of accepted steps.
gX_RendererWater_WadeSource gX_RendererWater_WadeSource_Defaults(
    gX_F32 x, gX_F32 z);
gX_I0 gX_RendererWater_WadeSource_Reset(gX_RendererWater_WadeSource *source,
    gX_F32 x, gX_F32 z);
gX_I32 gX_RendererWater_WadeSource_Update(gX_RendererWater *water,
    gX_RendererWater_WadeSource *source, gX_F32 x, gX_F32 z, gX_F32 speed);

//opencode: wave height query — evaluates Gerstner + ripple height at (x,z)
//   at the current time. Returns displacement above planeHeight.
//   Useful for buoyancy, displacement, or placing objects on the water surface.
gX_F32 gX_RendererWater_GetHeight(gX_RendererWater *water, gX_F32 x, gX_F32 z);

#ifdef __cplusplus
}
#endif

#endif //RENDERER_WATER_H
