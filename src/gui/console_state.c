/**********************************************************************************************
*
*   [gX: src/gui/console_state.c]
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

//ai: gX-240 save states — cartridge id, video profile and orbit camera in one
//   small JSON slot per cartridge. The scene itself is deterministic from the
//   cartridge profile, so no object graph is stored.

#include "console_state.h"
#include "console_playback.h"
#include "gui.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>


#include "../main.h"
#include "../settings.h"
#include "../camera.h"
//ai: save/load need the renderer/scene/showcase; keep the title-side readers
//   (Exists/Describe) renderer-free so the kernel build still links.
#if gX_ENABLE_RENDERER == 1
#include "../renderer/renderer.h"
#include "../renderer/gfx.h"
#include "../renderer/gfx/showcase.h"
#endif
#if gX_ENABLE_SCENE == 1
#include "../scene/scene.h"
#endif
#include "../common/log.h"
#include "../common/marshal/json_impl.h"
#include "../wrappers/wrappers.h"

static const gX_I8 *console_state_dir(gX_I0) {
    const gX_I8 *hook = getenv("GX_CONSOLE_SAVE_DIR");
    return (hook && hook[0]) ? hook : (const gX_I8 *)"save";
}

static gX_I1 console_state_path(gX_I32 slot, gX_I8 *out, gX_I32 size) {
    if (!out || size <= 0 || slot < 1 || slot > GX_CONSOLE_SAVE_SLOTS)
        return 0;
    gX_I32 written = snprintf((char *)out, (size_t)size,
        "%s/console_slot_%d.json", (const char *)console_state_dir(), slot);
    return (written > 0 && written < size) ? 1 : 0;
}

gX_I1 gX_ConsoleState_Exists(gX_I32 slot) {
    gX_I8 path[512];
    if (!console_state_path(slot, path, sizeof(path))) return 0;
    FILE *file = fopen((const char *)path, "rb");
    if (!file) return 0;
    fclose(file);
    return 1;
}

//ai: save/load need the GFX showcase, raymarch module and cartridge scene;
//   the kernel build compiles only the file readers below.
#if gX_ENABLE_RENDERER == 1
static const gX_I8 *console_state_cartridge(gX_I0) {
    if (arguments.cartridgeY2K) return (const gX_I8 *)"y2k";
    if (maindata.masterIndex == gX_SCENE_RENDERER_RAYMARCH)
        return (const gX_I8 *)"ray-1";
    if (maindata.masterIndex == gX_SCENE_PHYSICS)
        return (const gX_I8 *)"particle";
    return NULL;
}

static gX_I32 console_state_save(gX_I32 slot) {
    gX_I8 path[512];
    if (!console_state_path(slot, path, sizeof(path))) {
        gX_TraceLog(gX_LOG_ERROR, "CONSOLE_STATE: invalid slot %d", slot);
        return -1;
    }
    const gX_I8 *guard = getenv("GX_NO_SETTINGS_SAVE");
    if (guard && guard[0] == '1') {
        gX_TraceLog(gX_LOG_ERROR,
            "CONSOLE_STATE: refusing save under the harness guard: %s",
            (const char *)path);
        return -1;
    }
    const gX_I8 *cartridge = console_state_cartridge();
    if (!cartridge) {
        gX_TraceLog(gX_LOG_ERROR,
            "CONSOLE_STATE: save requires a running cartridge");
        return -1;
    }
    const gX_I8 *folder = console_state_dir();
    if (!DirectoryExists((const char *)folder)
        && MakeDirectory((const char *)folder) != 0) {
        gX_TraceLog(gX_LOG_ERROR, "CONSOLE_STATE: cannot create %s",
            (const char *)folder);
        return -1;
    }

    struct json_object *root = json_object_new_object();
    if (!root) return -1;
    json_object_object_add(root, "version", json_object_new_int(1));
    json_object_object_add(root, "slot", json_object_new_int(slot));
    json_object_object_add(root, "cartridge",
        json_object_new_string((const char *)cartridge));
    {
        gX_I8 date[32] = "";
        gX_I8 clock[32] = "";
        //ai: localtime is the portable form used by the rest of the tree;
        //   MinGW has no localtime_r.
        time_t now = time(NULL);
        struct tm local;
        struct tm *localTime = localtime(&now);
        if (localTime) {
            local = *localTime;
            strftime((char *)date, sizeof(date), "%Y-%m-%d", &local);
            strftime((char *)clock, sizeof(clock), "%H:%M", &local);
        }
        json_object_object_add(root, "created_date",
            json_object_new_string((const char *)date));
        json_object_object_add(root, "created_time",
            json_object_new_string((const char *)clock));
    }
    {
        struct json_object *video = json_object_new_object();
        //ai: store the effective video profile, not the persisted preference;
        //   the explicit mode keeps Native stable when the window changes.
        gX_I1 Virtual = maindata.virtualScreen ? 1 : 0;
        gX_U32 VideoWidth = Virtual ? maindata.consoleOutputWidth
            : maindata.windowWidth;
        gX_U32 VideoHeight = Virtual ? maindata.consoleOutputHeight
            : maindata.windowHeight;
        json_object_object_add(video, "mode",
            json_object_new_string(Virtual ? "virtual" : "native"));
        json_object_object_add(video, "width",
            json_object_new_int((gX_I32)VideoWidth));
        json_object_object_add(video, "height",
            json_object_new_int((gX_I32)VideoHeight));
        json_object_object_add(video, "windowWidth",
            json_object_new_int((gX_I32)maindata.windowWidth));
        json_object_object_add(video, "windowHeight",
            json_object_new_int((gX_I32)maindata.windowHeight));
        json_object_object_add(video, "filter",
            json_object_new_int(maindata.presentFilter));
        json_object_object_add(video, "ssaa",
            json_object_new_int(maindata.consoleSSAA == 2 ? 2 : 0));
        json_object_object_add(video, "prism",
            json_object_new_int(maindata.consolePRISM1 ? 1 : 0));
        json_object_object_add(video, "grain",
            json_object_new_int(maindata.consoleGrain ? 1 : 0));
        json_object_object_add(root, "video", video);
    }
    {
        struct json_object *camera = json_object_new_object();
        gX_Showcase_CameraState state;
        gX_Showcase_CameraGet(&state);
        json_object_object_add(camera, "yaw",
            json_object_new_double((gX_F64)state.yaw));
        json_object_object_add(camera, "pitch",
            json_object_new_double((gX_F64)state.pitch));
        json_object_object_add(camera, "dist",
            json_object_new_double((gX_F64)state.dist));
        struct json_object *target = json_object_new_array();
        json_object_array_add(target,
            json_object_new_double((gX_F64)state.target.x));
        json_object_array_add(target,
            json_object_new_double((gX_F64)state.target.y));
        json_object_array_add(target,
            json_object_new_double((gX_F64)state.target.z));
        json_object_object_add(camera, "target", target);
        json_object_object_add(root, "camera", camera);
    }
    if (strcmp((const char *)cartridge, "ray-1") == 0
        || strcmp((const char *)cartridge, "particle") == 0) {
        //ai: RAY-1 and the particle sandbox use the free global camera, not
        //   the Y2K orbit request.
        struct json_object *camera3d = json_object_new_object();
        struct json_object *position = json_object_new_array();
        struct json_object *target = json_object_new_array();
        struct json_object *up = json_object_new_array();
        gX_F32 pos[3] = { camera.camera3D.position.x,
            camera.camera3D.position.y, camera.camera3D.position.z };
        gX_F32 tgt[3] = { camera.camera3D.target.x,
            camera.camera3D.target.y, camera.camera3D.target.z };
        gX_F32 upv[3] = { camera.camera3D.up.x,
            camera.camera3D.up.y, camera.camera3D.up.z };
        for (gX_I32 i = 0; i < 3; i++) {
            json_object_array_add(position, json_object_new_double((gX_F64)pos[i]));
            json_object_array_add(target, json_object_new_double((gX_F64)tgt[i]));
            json_object_array_add(up, json_object_new_double((gX_F64)upv[i]));
        }
        json_object_object_add(camera3d, "position", position);
        json_object_object_add(camera3d, "target", target);
        json_object_object_add(camera3d, "up", up);
        json_object_object_add(camera3d, "fovy",
            json_object_new_double((gX_F64)camera.camera3D.fovy));
        json_object_object_add(root, "camera3d", camera3d);
    }
    //ai: write a sibling temp then replace the slot; a crash or full disk
    //   leaves the previous save intact.
    gX_I8 tempPath[520];
    gX_I32 written = snprintf((char *)tempPath, sizeof(tempPath), "%s.tmp",
        (const char *)path);
    gX_I32 result = -1;
    if (written > 0 && written < (gX_I32)sizeof(tempPath)) {
        result = json_object_to_file_ext((const char *)tempPath, root,
            JSON_C_TO_STRING_PRETTY_TAB);
        if (result == 0 && rename((const char *)tempPath,
                (const char *)path) != 0) {
            remove((const char *)path);
            if (rename((const char *)tempPath, (const char *)path) != 0)
                result = -1;
        }
        if (result != 0) remove((const char *)tempPath);
    }
    json_object_put(root);
    if (result != 0) {
        gX_TraceLog(gX_LOG_ERROR, "CONSOLE_STATE: save failed %s",
            (const char *)path);
        return -1;
    }
    gX_TraceLog(gX_LOG_NOTICE, "CONSOLE_STATE: save slot=%d cartridge=%s path=%s",
        slot, (const char *)cartridge, (const char *)path);
    return 0;
}

static gX_F64 console_state_number(struct json_object *object,
    const gX_I8 *key, gX_F64 fallback) {
    struct json_object *value = NULL;
    if (!object || !json_object_object_get_ex(object, (const char *)key,
            &value)) return fallback;
    return json_object_get_double(value);
}

static gX_I1 console_state_vec3(struct json_object *object, const gX_I8 *key,
    gX_F32v3 *out) {
    struct json_object *value = NULL;
    if (!object || !out || !json_object_object_get_ex(object, (const char *)key,
            &value) || json_object_array_length(value) < 3) return 0;
    out->x = (gX_F32)json_object_get_double(json_object_array_get_idx(value, 0));
    out->y = (gX_F32)json_object_get_double(json_object_array_get_idx(value, 1));
    out->z = (gX_F32)json_object_get_double(json_object_array_get_idx(value, 2));
    return 1;
}

static gX_I32 console_state_load(gX_I32 slot) {
    gX_I8 path[512];
    if (!console_state_path(slot, path, sizeof(path))) return -1;
    struct json_object *root = json_object_from_file((const char *)path);
    if (!root) {
        gX_TraceLog(gX_LOG_ERROR, "CONSOLE_STATE: missing slot %d (%s)",
            slot, (const char *)path);
        return -1;
    }
    struct json_object *value = NULL;
    gX_I8 cartridge[32] = "y2k";
    if (json_object_object_get_ex(root, "cartridge", &value)) {
        const gX_I8 *name = (const gX_I8 *)json_object_get_string(value);
        if (name && name[0])
            snprintf((char *)cartridge, sizeof(cartridge), "%s",
                (const char *)name);
    }

    if (json_object_object_get_ex(root, "video", &value)) {
        gX_U32 width = (gX_U32)console_state_number(value, "width", 320.0);
        gX_U32 height = (gX_U32)console_state_number(value, "height", 240.0);
        gX_F32 filter = (gX_F32)console_state_number(value, "filter", 1.0);
        gX_F32 ssaa = (gX_F32)console_state_number(value, "ssaa", 0.0);
        gX_F32 prism = (gX_F32)console_state_number(value, "prism", 0.0);
        gX_F32 grain = (gX_F32)console_state_number(value, "grain", 0.0);
        //ai: an explicit mode survives a window-size change; legacy slots fall
        //   back to comparing the saved size with the saved/current window.
        const gX_I8 *modeText = NULL;
        struct json_object *modeValue = NULL;
        if (json_object_object_get_ex(value, "mode", &modeValue)) {
            const gX_I8 *text =
                (const gX_I8 *)json_object_get_string(modeValue);
            if (text) modeText = text;
        }
        gX_I1 Native = (modeText
            && strcmp((const char *)modeText, "native") == 0) ? 1 : 0;
        gX_I1 Virtual = (modeText
            && strcmp((const char *)modeText, "virtual") == 0) ? 1 : 0;
        if (!Native && !Virtual) {
            gX_U32 savedWindowWidth = (gX_U32)console_state_number(value,
                "windowWidth", (gX_F64)maindata.windowWidth);
            gX_U32 savedWindowHeight = (gX_U32)console_state_number(value,
                "windowHeight", (gX_F64)maindata.windowHeight);
            Native = (width == savedWindowWidth
                && height == savedWindowHeight) ? 1 : 0;
        }
        gX_I1 Applied = 0;
        if (Native) {
            settings.screenWidth = maindata.windowWidth;
            settings.screenHeight = maindata.windowHeight;
            settings.presentFilter = 0;
            settings.consoleSSAA2x = 0;
            Applied = 1;
        } else if (width >= 64 && width <= 4096
            && height >= 64 && height <= 4096) {
            settings.screenWidth = width;
            settings.screenHeight = height;
            settings.presentFilter = filter != 0.0f ? 1 : 0;
            settings.consoleSSAA2x = ssaa >= 2.0f ? 1 : 0;
            Applied = 1;
        }
        if (Applied) {
            settings.consolePRISM1 = prism != 0.0f ? 1 : 0;
            settings.consoleGrain = grain != 0.0f ? 1 : 0;
            gX_Settings_Apply_VirtualScreen();
            settings.dirtyFlag = 1;
        }
    }

    gX_Showcase_CameraState camera = {0};
    gX_I1 hasCamera = 0;
    if (strcmp((const char *)cartridge, "y2k") == 0
        && json_object_object_get_ex(root, "camera", &value)) {
        camera.yaw = (gX_F32)console_state_number(value, "yaw", 0.0);
        camera.pitch = (gX_F32)console_state_number(value, "pitch", 0.0);
        camera.dist = (gX_F32)console_state_number(value, "dist", 9.0);
        struct json_object *target = NULL;
        if (json_object_object_get_ex(value, "target", &target)
            && json_object_array_length(target) >= 3) {
            camera.target.x = (gX_F32)json_object_get_double(
                json_object_array_get_idx(target, 0));
            camera.target.y = (gX_F32)json_object_get_double(
                json_object_array_get_idx(target, 1));
            camera.target.z = (gX_F32)json_object_get_double(
                json_object_array_get_idx(target, 2));
        }
        hasCamera = 1;
    }
    gX_Camera3D camera3d = {0};
    gX_I1 hasCamera3d = 0;
    if ((strcmp((const char *)cartridge, "ray-1") == 0
            || strcmp((const char *)cartridge, "particle") == 0)
        && json_object_object_get_ex(root, "camera3d", &value)
        && console_state_vec3(value, "position", &camera3d.position)
        && console_state_vec3(value, "target", &camera3d.target)) {
        if (!console_state_vec3(value, "up", &camera3d.up))
            camera3d.up = (gX_F32v3){0.0f, 1.0f, 0.0f};
        camera3d.fovy = (gX_F32)console_state_number(value, "fovy", 50.0);
        camera3d.projection = gX_CAMERA_PERSPECTIVE;
        hasCamera3d = 1;
    }
    json_object_put(root);

    arguments.cartridgeY2K = 0;
    arguments.cartridgeRay1 = 0;
    arguments.cartridgeParticle = 0;
    arguments.showcaseY2K = 0;
    arguments.showcase = 0;
    gX_I32 sceneIndex = gX_SCENE_TITLE;
    if (strcmp((const char *)cartridge, "y2k") == 0) {
        arguments.showcase = 1;
        arguments.showcaseY2K = 1;
        arguments.cartridgeY2K = 1;
        sceneIndex = gX_SCENE_RENDERER_GFX;
        gX_Renderer_GFX_ColdBoot();
    } else if (strcmp((const char *)cartridge, "ray-1") == 0) {
        arguments.cartridgeRay1 = 1;
        gX_RendererRaymarch_Cartridge_Apply();
        sceneIndex = gX_SCENE_RENDERER_RAYMARCH;
    } else if (strcmp((const char *)cartridge, "particle") == 0) {
        arguments.cartridgeParticle = 1;
#if gX_ENABLE_SCENE == 1
        gX_ScenePhysics_Cartridge_Apply(&scene.physicsScene);
#endif
        sceneIndex = gX_SCENE_PHYSICS;
    }
    if (hasCamera) gX_Showcase_CameraSet(&camera);
    if (hasCamera3d) gX_Camera_Request_View(&camera3d);
    gX_MainData_Switch(sceneIndex);
    if (hasCamera3d)
        gX_TraceLog(gX_LOG_NOTICE,
            "CONSOLE_STATE: load slot=%d cartridge=%s camera=%.1f/%.1f/%.1f "
            "target=%.1f/%.1f/%.1f fovy=%.0f",
            slot, (const char *)cartridge, camera3d.position.x,
            camera3d.position.y, camera3d.position.z, camera3d.target.x,
            camera3d.target.y, camera3d.target.z, camera3d.fovy);
    else if (hasCamera)
        gX_TraceLog(gX_LOG_NOTICE,
            "CONSOLE_STATE: load slot=%d cartridge=%s camera=%.1f/%.1f/%.1f",
            slot, (const char *)cartridge, camera.yaw, camera.pitch,
            camera.dist);
    else
        gX_TraceLog(gX_LOG_NOTICE, "CONSOLE_STATE: load slot=%d cartridge=%s",
            slot, (const char *)cartridge);
    return 0;
}
#endif //gX_ENABLE_RENDERER

//ai: all save/load callers, including hotkeys, share success and failure OSD feedback.
gX_I32 gX_ConsoleState_Save(gX_I32 slot)
{
#if gX_ENABLE_RENDERER == 1
    gX_I32 Result = console_state_save(slot);
    gX_GUI_ConsoleOSD_Notify(slot, Result == 0 ? "SAVED" : "SAVE FAILED");
    return Result;
#else
    (void)slot;
    gX_TraceLog(gX_LOG_WARNING,
        "CONSOLE_STATE: save requires the renderer");
    return -1;
#endif
}

gX_I32 gX_ConsoleState_Load(gX_I32 slot)
{
#if gX_ENABLE_RENDERER == 1
    gX_I32 Result = console_state_load(slot);
    //ai: loading resumes real time; playback speed never persists across slots.
    gX_ConsolePlayback_Reset();
    gX_GUI_ConsoleOSD_Notify(slot, Result == 0 ? "LOADED" : "LOAD FAILED");
    return Result;
#else
    (void)slot;
    gX_TraceLog(gX_LOG_WARNING,
        "CONSOLE_STATE: load requires the renderer");
    return -1;
#endif
}

gX_I0 gX_ConsoleState_Describe(gX_I32 slot, gX_I8 *out, gX_I32 size) {
    if (!out || size <= 0) return;
    gX_I8 path[512];
    out[0] = '\0';
    if (!console_state_path(slot, path, sizeof(path))) return;
    struct json_object *root = json_object_from_file((const char *)path);
    if (!root) return;
    struct json_object *value = NULL;
    const gX_I8 *cartridge = (const gX_I8 *)"?";
    const gX_I8 *timeText = (const gX_I8 *)"";
    if (json_object_object_get_ex(root, "cartridge", &value)) {
        const gX_I8 *name = (const gX_I8 *)json_object_get_string(value);
        if (name && name[0]) cartridge = name;
    }
    if (json_object_object_get_ex(root, "created_time", &value)) {
        const gX_I8 *stamp = (const gX_I8 *)json_object_get_string(value);
        if (stamp) timeText = stamp;
    }
    const gX_I8 *label = strcmp((const char *)cartridge, "y2k") == 0
        ? (const gX_I8 *)"Y2K CGI"
        : (strcmp((const char *)cartridge, "ray-1") == 0
            ? (const gX_I8 *)"RAY-1"
            : (strcmp((const char *)cartridge, "particle") == 0
                ? (const gX_I8 *)"SANDBOX" : cartridge));
    snprintf((char *)out, (size_t)size, "%s  %s", (const char *)label,
        (const char *)timeText);
    json_object_put(root);
}
