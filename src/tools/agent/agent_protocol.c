/**********************************************************************************************
*
*   [gX: src/tools/agent/agent_protocol.c]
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

#include "agent_protocol.h"

#ifndef GX_LEAN_RELEASE

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "gx_build_info.h"
#include "../../common/data.h"
#include "../../common/enum.h"
#include "../../common/error.h"
#include "../../common/log.h"
#include "../../common/marshal/json_impl.h"
#include "../../common/path.h"
#include "../../common/platform.h"
#include "../../main.h"
#include "../../module/module.h"
#include "../../settings.h"
#include "../tools.h"
#if gX_ENABLE_SCENE == 1
#include "../../scene/scene.h"
#endif

typedef struct gX_AgentCommandSpec {
    const gX_I8 *name;
    const gX_I8 *description;
    gX_I1 requiresRuntime;
} gX_AgentCommandSpec;

typedef struct gX_AgentItem {
    gX_I8 id[64];
    gX_I8 command[64];
    struct json_object *args;
} gX_AgentItem;

typedef struct gX_AgentOutput {
    gX_I8 *data;
    size_t length;
    size_t capacity;
    gX_I1 failed;
} gX_AgentOutput;

//[ai: idea=GX-I338] read-only command catalog; slice 1 has no mutation or
//   script execution. Runtime commands defer until gX_Load completes.
static const gX_AgentCommandSpec gX_Agent_CommandSpecs[] = {
    { (const gX_I8 *)"hello",
      (const gX_I8 *)"Protocol handshake and engine build identity", 0 },
    { (const gX_I8 *)"capabilities",
      (const gX_I8 *)"Supported protocol metadata, commands and limits", 0 },
    { (const gX_I8 *)"commands",
      (const gX_I8 *)"Command descriptors with runtime requirements", 0 },
    { (const gX_I8 *)"scenes",
      (const gX_I8 *)"Scene indices and names", 0 },
    { (const gX_I8 *)"tools",
      (const gX_I8 *)"Tool catalog metadata", 0 },
    { (const gX_I8 *)"log_levels",
      (const gX_I8 *)"Named log levels and numeric thresholds", 0 },
    { (const gX_I8 *)"settings.schema",
      (const gX_I8 *)"Persisted settings field manifest", 0 },
    { (const gX_I8 *)"state",
      (const gX_I8 *)"Current engine, scene, window and module state", 1 },
    { (const gX_I8 *)"settings.values",
      (const gX_I8 *)"Current effective settings values by schema key", 1 },
    { (const gX_I8 *)"logs.recent",
      (const gX_I8 *)"Recent bounded log history lines", 1 },
    { (const gX_I8 *)"error.last",
      (const gX_I8 *)"Last structured error slot", 1 },
};

static const gX_AgentCommandSpec *gX_Agent_FindCommand(const gX_I8 *name)
{
    if (!name) return NULL;
    for (size_t i = 0;
         i < sizeof(gX_Agent_CommandSpecs) / sizeof(gX_Agent_CommandSpecs[0]);
         i++) {
        if (strcmp((const char *)name,
                (const char *)gX_Agent_CommandSpecs[i].name) == 0)
            return &gX_Agent_CommandSpecs[i];
    }
    return NULL;
}

static gX_I0 gX_Agent_AddString(struct json_object *object, const char *key,
    const gX_I8 *value)
{
    if (!object) return;
    json_object_object_add(object, key,
        json_object_new_string(value ? (const char *)value : ""));
}

static gX_I0 gX_Agent_OutputAppend(gX_AgentOutput *out, const char *text,
    size_t length)
{
    if (out->failed || !text) return;
    if (length > (size_t)GX_AGENT_MAX_OUTPUT_BYTES
        || out->length > (size_t)GX_AGENT_MAX_OUTPUT_BYTES - length) {
        out->failed = 1;
        return;
    }
    size_t needed = out->length + length + 1;
    if (needed > out->capacity) {
        size_t capacity = out->capacity ? out->capacity : 256;
        while (capacity < needed) capacity *= 2;
        if (capacity > (size_t)GX_AGENT_MAX_OUTPUT_BYTES + 1)
            capacity = (size_t)GX_AGENT_MAX_OUTPUT_BYTES + 1;
        gX_I8 *next = (gX_I8 *)realloc(out->data, capacity);
        if (!next) {
            out->failed = 1;
            return;
        }
        out->data = next;
        out->capacity = capacity;
    }
    memcpy(out->data + out->length, text, length);
    out->length += length;
    out->data[out->length] = '\0';
}

static struct json_object *gX_Agent_MakeResponse(const gX_I8 *id,
    const gX_I8 *command, struct json_object *result,
    const gX_I8 *errorCode, const gX_I8 *errorMessage)
{
    struct json_object *response = json_object_new_object();
    if (!response) {
        if (result) json_object_put(result);
        return NULL;
    }
    json_object_object_add(response, "schema",
        json_object_new_int(GX_AGENT_PROTOCOL_SCHEMA));
    gX_Agent_AddString(response, "id", id);
    gX_Agent_AddString(response, "command", command);
    if (errorCode) {
        json_object_object_add(response, "ok", json_object_new_boolean(0));
        struct json_object *error = json_object_new_object();
        gX_Agent_AddString(error, "code", errorCode);
        gX_Agent_AddString(error, "message", errorMessage);
        json_object_object_add(response, "error", error);
        if (result) json_object_put(result);
    } else {
        json_object_object_add(response, "ok", json_object_new_boolean(1));
        json_object_object_add(response, "result",
            result ? result : json_object_new_object());
    }
    return response;
}

static gX_I0 gX_Agent_AppendResponse(gX_AgentOutput *out, const gX_I8 *id,
    const gX_I8 *command, struct json_object *result,
    const gX_I8 *errorCode, const gX_I8 *errorMessage)
{
    struct json_object *response = gX_Agent_MakeResponse(id, command, result,
        errorCode, errorMessage);
    if (!response) {
        out->failed = 1;
        return;
    }
    const char *text = json_object_to_json_string_ext(response,
        JSON_C_TO_STRING_PLAIN);
    if (!text) {
        out->failed = 1;
        json_object_put(response);
        return;
    }
    gX_Agent_OutputAppend(out, text, strlen(text));
    gX_Agent_OutputAppend(out, "\n", 1);
    json_object_put(response);
}

static gX_I32 gX_Agent_WriteOutput(const gX_AgentOutput *out,
    const gX_I8 *outputPath)
{
    if (out->failed) {
        GX_ERROR_SET(GX_ERR_IO, "agent response failed or exceeded limit");
        return 1;
    }
    if (outputPath && outputPath[0]) {
        if (gX_Platform_WriteFileAtomic(outputPath,
                out->data ? out->data : (const gX_I8 *)"",
                (gX_U64)out->length, 0) != 0) {
            GX_ERROR_SET(GX_ERR_IO, "agent output write failed: %s",
                outputPath);
            return 1;
        }
        return 0;
    }
    if (out->length > 0) {
        if (fwrite(out->data, 1, out->length, stdout) != out->length
            || fflush(stdout) != 0) {
            GX_ERROR_SET(GX_ERR_IO, "agent stdout write failed");
            return 1;
        }
    }
    return 0;
}

static gX_I32 gX_Agent_WriteError(const gX_I8 *outputPath, const gX_I8 *id,
    const gX_I8 *command, const gX_I8 *code, const gX_I8 *message)
{
    gX_AgentOutput out = {0};
    gX_Agent_AppendResponse(&out, id, command, NULL, code, message);
    (void)gX_Agent_WriteOutput(&out, outputPath);
    free(out.data);
    return 1;
}

static struct json_object *gX_Agent_ResultHello(void)
{
    struct json_object *result = json_object_new_object();
    gX_Agent_AddString(result, "protocol", (const gX_I8 *)"gX-agent");
    json_object_object_add(result, "schema",
        json_object_new_int(GX_AGENT_PROTOCOL_SCHEMA));
    struct json_object *engine = json_object_new_object();
    gX_Agent_AddString(engine, "name", gX_Data_String_gX);
    gX_Agent_AddString(engine, "version", gX_Data_String_gX_version);
    gX_Agent_AddString(engine, "revision",
        (const gX_I8 *)GX_BUILD_REVISION);
    gX_Agent_AddString(engine, "build_date",
        (const gX_I8 *)GX_BUILD_DATE);
    gX_Agent_AddString(engine, "profile",
        (const gX_I8 *)GX_BUILD_PROFILE);
    gX_Agent_AddString(engine, "license", gX_Data_String_gX_license);
    json_object_object_add(result, "engine", engine);
    return result;
}

static struct json_object *gX_Agent_ResultCapabilities(void)
{
    struct json_object *result = json_object_new_object();
    gX_Agent_AddString(result, "protocol", (const gX_I8 *)"gX-agent");
    json_object_object_add(result, "schema",
        json_object_new_int(GX_AGENT_PROTOCOL_SCHEMA));
    json_object_object_add(result, "read_only", json_object_new_boolean(1));
    struct json_object *transports = json_object_new_array();
    json_object_array_add(transports,
        json_object_new_string("cli-query"));
    json_object_array_add(transports,
        json_object_new_string("cli-command-file"));
    json_object_object_add(result, "transports", transports);
    struct json_object *commands = json_object_new_array();
    size_t count = sizeof(gX_Agent_CommandSpecs)
        / sizeof(gX_Agent_CommandSpecs[0]);
    for (size_t i = 0; i < count; i++) {
        json_object_array_add(commands, json_object_new_string(
            (const char *)gX_Agent_CommandSpecs[i].name));
    }
    json_object_object_add(result, "commands", commands);
    struct json_object *limits = json_object_new_object();
    json_object_object_add(limits, "max_commands",
        json_object_new_int(GX_AGENT_MAX_COMMANDS));
    json_object_object_add(limits, "max_output_bytes",
        json_object_new_int64((int64_t)GX_AGENT_MAX_OUTPUT_BYTES));
    json_object_object_add(result, "limits", limits);
    return result;
}

static struct json_object *gX_Agent_ResultCommands(void)
{
    struct json_object *result = json_object_new_array();
    size_t count = sizeof(gX_Agent_CommandSpecs)
        / sizeof(gX_Agent_CommandSpecs[0]);
    for (size_t i = 0; i < count; i++) {
        struct json_object *entry = json_object_new_object();
        gX_Agent_AddString(entry, "name", gX_Agent_CommandSpecs[i].name);
        gX_Agent_AddString(entry, "description",
            gX_Agent_CommandSpecs[i].description);
        json_object_object_add(entry, "requiresRuntime",
            json_object_new_boolean(gX_Agent_CommandSpecs[i].requiresRuntime));
        json_object_object_add(entry, "readOnly", json_object_new_boolean(1));
        json_object_array_add(result, entry);
    }
    return result;
}

static struct json_object *gX_Agent_ResultScenes(void)
{
    struct json_object *result = json_object_new_array();
    for (gX_I32 i = 1; i < 4096; i++) {
        const gX_I8 *name = gX_Scenes_String(i);
        if (!name || strcmp((const char *)name, "undefined") == 0) break;
        struct json_object *entry = json_object_new_object();
        json_object_object_add(entry, "index", json_object_new_int(i));
        gX_Agent_AddString(entry, "name", name);
        json_object_array_add(result, entry);
    }
    return result;
}

static struct json_object *gX_Agent_ResultTools(void)
{
    struct json_object *result = json_object_new_array();
    gX_I32 count = gX_Tools_Status_Count();
    for (gX_I32 i = 0; i < count; i++) {
        const gX_ToolStatus *status = gX_Tools_Status_At(i);
        if (!status) continue;
        struct json_object *entry = json_object_new_object();
        json_object_object_add(entry, "index", json_object_new_int(i));
        gX_Agent_AddString(entry, "id", status->id);
        gX_Agent_AddString(entry, "name", status->name);
        gX_Agent_AddString(entry, "description", status->description);
        gX_Agent_AddString(entry, "tier",
            gX_Tools_Status_TierLabel(status->tier));
        json_object_array_add(result, entry);
    }
    return result;
}

static struct json_object *gX_Agent_ResultLogLevels(void)
{
    static const gX_I8 *names[] = {
        (const gX_I8 *)"all", (const gX_I8 *)"trace5",
        (const gX_I8 *)"trace4", (const gX_I8 *)"trace3",
        (const gX_I8 *)"trace2", (const gX_I8 *)"trace",
        (const gX_I8 *)"debug", (const gX_I8 *)"info",
        (const gX_I8 *)"notice", (const gX_I8 *)"warning",
        (const gX_I8 *)"error", (const gX_I8 *)"alert",
        (const gX_I8 *)"fatal", (const gX_I8 *)"none"
    };
    struct json_object *result = json_object_new_array();
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
        struct json_object *entry = json_object_new_object();
        gX_Agent_AddString(entry, "name", names[i]);
        json_object_object_add(entry, "level",
            json_object_new_int(gX_Log_LevelParse(names[i])));
        json_object_array_add(result, entry);
    }
    return result;
}

static const gX_I8 *gX_Agent_FieldTypeName(gX_Settings_FieldType type)
{
    switch (type) {
        case GX_SETTINGS_FIELD_BOOL: return (const gX_I8 *)"bool";
        case GX_SETTINGS_FIELD_I32: return (const gX_I8 *)"i32";
        case GX_SETTINGS_FIELD_U32: return (const gX_I8 *)"u32";
        case GX_SETTINGS_FIELD_F32: return (const gX_I8 *)"f32";
        default: return (const gX_I8 *)"unknown";
    }
}

static struct json_object *gX_Agent_ResultSettingsSchema(void)
{
    struct json_object *result = json_object_new_array();
    for (gX_U32 i = 0; i < gX_Settings_FieldCount(); i++) {
        const gX_Settings_FieldInfo *field = gX_Settings_FieldAt(i);
        if (!field) continue;
        struct json_object *entry = json_object_new_object();
        gX_Agent_AddString(entry, "key", field->key);
        gX_Agent_AddString(entry, "label", field->label);
        gX_Agent_AddString(entry, "type",
            gX_Agent_FieldTypeName(field->type));
        gX_Agent_AddString(entry, "level",
            gX_Settings_UILevelName((gX_I32)field->level));
        json_object_object_add(entry, "min",
            json_object_new_double((double)field->minimum));
        json_object_object_add(entry, "max",
            json_object_new_double((double)field->maximum));
        json_object_object_add(entry, "recommended",
            json_object_new_double((double)field->recommended));
        gX_Agent_AddString(entry, "unit", field->unit);
        json_object_array_add(result, entry);
    }
    return result;
}

static struct json_object *gX_Agent_ResultState(void)
{
    struct json_object *result = json_object_new_object();
    struct json_object *sceneState = json_object_new_object();
    json_object_object_add(sceneState, "index",
        json_object_new_int(maindata.masterIndex));
    gX_Agent_AddString(sceneState, "name",
        gX_Scenes_String(maindata.masterIndex));
#if gX_ENABLE_SCENE == 1
    json_object_object_add(sceneState, "loaded",
        json_object_new_boolean(scene.loaded ? 1 : 0));
    json_object_object_add(sceneState, "switchResponse",
        json_object_new_boolean(scene.masterIndexSwitchResponse ? 1 : 0));
#endif
    json_object_object_add(result, "scene", sceneState);
    json_object_object_add(result, "frame",
        json_object_new_int64((int64_t)maindata.frameCount));
    json_object_object_add(result, "time",
        json_object_new_double(maindata.timeElapsed));
    json_object_object_add(result, "targetFPS",
        json_object_new_double((double)maindata.targetFPS));
    json_object_object_add(result, "masterVolume",
        json_object_new_double((double)maindata.masterVolume));
    json_object_object_add(result, "loadCommitted",
        json_object_new_boolean(maindata.loadCommitted ? 1 : 0));
    struct json_object *backend = json_object_new_object();
    json_object_object_add(backend, "loaded",
        json_object_new_boolean(maindata.backendLoaded ? 1 : 0));
    json_object_object_add(backend, "audio",
        json_object_new_boolean(maindata.backendAudioLoaded ? 1 : 0));
    json_object_object_add(result, "backend", backend);
    struct json_object *window = json_object_new_object();
    json_object_object_add(window, "width",
        json_object_new_int(maindata.windowWidth));
    json_object_object_add(window, "height",
        json_object_new_int(maindata.windowHeight));
    json_object_object_add(result, "window", window);
    struct json_object *screen = json_object_new_object();
    json_object_object_add(screen, "width",
        json_object_new_int(maindata.screenWidth));
    json_object_object_add(screen, "height",
        json_object_new_int(maindata.screenHeight));
    json_object_object_add(result, "screen", screen);
    struct json_object *render = json_object_new_object();
    json_object_object_add(render, "width",
        json_object_new_int(maindata.renderWidth));
    json_object_object_add(render, "height",
        json_object_new_int(maindata.renderHeight));
    json_object_object_add(render, "scale",
        json_object_new_double((double)maindata.renderScale));
    json_object_object_add(result, "render", render);
    json_object_object_add(result, "virtualScreen",
        json_object_new_boolean(maindata.virtualScreen ? 1 : 0));
    json_object_object_add(result, "presentFilter",
        json_object_new_int(maindata.presentFilter));
    json_object_object_add(result, "moduleLoaded",
        json_object_new_boolean(gX_Module_AnyLoaded() ? 1 : 0));
    json_object_object_add(result, "settingsDirty",
        json_object_new_boolean(settings.dirtyFlag ? 1 : 0));
    return result;
}

static struct json_object *gX_Agent_ResultSettingsValues(void)
{
    struct json_object *result = json_object_new_object();
    const gX_U8 *base = (const gX_U8 *)&settings;
    for (gX_U32 i = 0; i < gX_Settings_FieldCount(); i++) {
        const gX_Settings_FieldInfo *field = gX_Settings_FieldAt(i);
        if (!field) continue;
        const gX_U8 *value = base + field->offset;
        struct json_object *jsonValue = NULL;
        switch (field->type) {
            case GX_SETTINGS_FIELD_BOOL: {
                gX_I1 v = 0;
                memcpy(&v, value, sizeof(v));
                jsonValue = json_object_new_boolean(v ? 1 : 0);
                break;
            }
            case GX_SETTINGS_FIELD_I32: {
                gX_I32 v = 0;
                memcpy(&v, value, sizeof(v));
                jsonValue = json_object_new_int(v);
                break;
            }
            case GX_SETTINGS_FIELD_U32: {
                gX_U32 v = 0;
                memcpy(&v, value, sizeof(v));
                jsonValue = json_object_new_int64((int64_t)v);
                break;
            }
            case GX_SETTINGS_FIELD_F32: {
                gX_F32 v = 0.0f;
                memcpy(&v, value, sizeof(v));
                jsonValue = json_object_new_double((double)v);
                break;
            }
            default:
                jsonValue = json_object_new_object();
                break;
        }
        json_object_object_add(result, (const char *)field->key, jsonValue);
    }
    return result;
}

static struct json_object *gX_Agent_ResultLogsRecent(void)
{
    struct json_object *result = json_object_new_object();
    struct json_object *lines = json_object_new_array();
    gX_U32 count = gX_LogState.historyCount;
    if (count > MAX_HISTORY) count = MAX_HISTORY;
    for (gX_U32 i = 0; i < count; i++) {
        json_object_array_add(lines,
            json_object_new_string((const char *)gX_LogState.history[i]));
    }
    json_object_object_add(result, "count", json_object_new_int((gX_I32)count));
    json_object_object_add(result, "lines", lines);
    return result;
}

static struct json_object *gX_Agent_ResultErrorLast(void)
{
    struct json_object *result = json_object_new_object();
    const gX_ErrorInfo *slot = gX_Error_Get();
    gX_I1 present = slot && slot->code != GX_ERR_NONE;
    json_object_object_add(result, "present",
        json_object_new_boolean(present ? 1 : 0));
    if (!present) return result;
    json_object_object_add(result, "code",
        json_object_new_int((gX_I32)slot->code));
    gX_Agent_AddString(result, "name", gX_Error_Name(slot->code));
    gX_Agent_AddString(result, "message", slot->message);
    gX_Agent_AddString(result, "file", gX_Path_Basename(slot->file));
    json_object_object_add(result, "line",
        json_object_new_int(slot->line));
    return result;
}

static struct json_object *gX_Agent_Execute(const gX_AgentItem *item,
    gX_I1 runtimeAvailable, const gX_I8 **errorCode, gX_I8 *errorMessage,
    size_t errorMessageSize)
{
    *errorCode = NULL;
    errorMessage[0] = '\0';
    if (!item || !item->command[0]) {
        *errorCode = (const gX_I8 *)"invalid_command";
        snprintf((char *)errorMessage, errorMessageSize,
            "missing command name");
        return NULL;
    }
    if (item->args
        && json_object_get_type(item->args) != json_type_object) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' args must be an object", (const char *)item->command);
        return NULL;
    }
    const gX_AgentCommandSpec *spec = gX_Agent_FindCommand(item->command);
    if (!spec) {
        *errorCode = (const gX_I8 *)"unknown_command";
        snprintf((char *)errorMessage, errorMessageSize,
            "unknown command '%s'", (const char *)item->command);
        return NULL;
    }
    if (spec->requiresRuntime && !runtimeAvailable) {
        *errorCode = (const gX_I8 *)"runtime_unavailable";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' requires loaded runtime state",
            (const char *)item->command);
        return NULL;
    }
    if (strcmp((const char *)item->command, "hello") == 0)
        return gX_Agent_ResultHello();
    if (strcmp((const char *)item->command, "capabilities") == 0)
        return gX_Agent_ResultCapabilities();
    if (strcmp((const char *)item->command, "commands") == 0)
        return gX_Agent_ResultCommands();
    if (strcmp((const char *)item->command, "scenes") == 0)
        return gX_Agent_ResultScenes();
    if (strcmp((const char *)item->command, "tools") == 0)
        return gX_Agent_ResultTools();
    if (strcmp((const char *)item->command, "log_levels") == 0)
        return gX_Agent_ResultLogLevels();
    if (strcmp((const char *)item->command, "settings.schema") == 0)
        return gX_Agent_ResultSettingsSchema();
    if (strcmp((const char *)item->command, "state") == 0)
        return gX_Agent_ResultState();
    if (strcmp((const char *)item->command, "settings.values") == 0)
        return gX_Agent_ResultSettingsValues();
    if (strcmp((const char *)item->command, "logs.recent") == 0)
        return gX_Agent_ResultLogsRecent();
    if (strcmp((const char *)item->command, "error.last") == 0)
        return gX_Agent_ResultErrorLast();
    *errorCode = (const gX_I8 *)"internal_error";
    snprintf((char *)errorMessage, errorMessageSize,
        "command '%s' is not implemented", (const char *)item->command);
    return NULL;
}

static gX_I1 gX_Agent_CopyText(gX_I8 *out, size_t outSize,
    const gX_I8 *text)
{
    if (!out || outSize == 0 || !text) return 0;
    gX_I32 written = snprintf((char *)out, outSize, "%s",
        (const char *)text);
    return written > 0 && (size_t)written < outSize ? 1 : 0;
}

static const gX_I8 *gX_Agent_ParseBatch(struct json_object *root,
    gX_AgentItem *items, gX_I32 *itemCount, gX_I8 *message,
    size_t messageSize)
{
    *itemCount = 0;
    if (!root || json_object_get_type(root) != json_type_object) {
        snprintf((char *)message, messageSize,
            "command file root must be an object");
        return (const gX_I8 *)"invalid_schema";
    }
    struct json_object *schema = NULL;
    if (!json_object_object_get_ex(root, "schema", &schema)
        || json_object_get_type(schema) != json_type_int
        || json_object_get_int(schema) != GX_AGENT_PROTOCOL_SCHEMA) {
        snprintf((char *)message, messageSize,
            "unsupported schema; expected %d", GX_AGENT_PROTOCOL_SCHEMA);
        return (const gX_I8 *)"invalid_schema";
    }
    struct json_object *commands = NULL;
    if (!json_object_object_get_ex(root, "commands", &commands)
        || json_object_get_type(commands) != json_type_array) {
        snprintf((char *)message, messageSize,
            "commands must be an array");
        return (const gX_I8 *)"invalid_schema";
    }
    size_t count = json_object_array_length(commands);
    if (count == 0 || count > GX_AGENT_MAX_COMMANDS) {
        snprintf((char *)message, messageSize,
            "commands count must be 1..%d", GX_AGENT_MAX_COMMANDS);
        return (const gX_I8 *)"invalid_schema";
    }
    for (size_t i = 0; i < count; i++) {
        struct json_object *entry = json_object_array_get_idx(commands, i);
        if (!entry || json_object_get_type(entry) != json_type_object) {
            snprintf((char *)message, messageSize,
                "commands[%u] must be an object", (gX_U32)i);
            return (const gX_I8 *)"invalid_schema";
        }
        struct json_object *command = NULL;
        if (!json_object_object_get_ex(entry, "command", &command)
            || json_object_get_type(command) != json_type_string
            || json_object_get_string(command)[0] == '\0') {
            snprintf((char *)message, messageSize,
                "commands[%u].command must be a non-empty string",
                (gX_U32)i);
            return (const gX_I8 *)"invalid_schema";
        }
        gX_AgentItem *item = &items[i];
        memset(item, 0, sizeof(*item));
        if (!gX_Agent_CopyText(item->command, sizeof(item->command),
                (const gX_I8 *)json_object_get_string(command))) {
            snprintf((char *)message, messageSize,
                "commands[%u].command is too long", (gX_U32)i);
            return (const gX_I8 *)"invalid_schema";
        }
        struct json_object *id = NULL;
        if (json_object_object_get_ex(entry, "id", &id)) {
            if (json_object_get_type(id) != json_type_string || !id
                || !gX_Agent_CopyText(item->id, sizeof(item->id),
                    (const gX_I8 *)json_object_get_string(id))) {
                snprintf((char *)message, messageSize,
                    "commands[%u].id must be a short string", (gX_U32)i);
                return (const gX_I8 *)"invalid_schema";
            }
        } else {
            snprintf((char *)item->id, sizeof(item->id), "cmd-%u",
                (gX_U32)(i + 1));
        }
        struct json_object *args = NULL;
        if (json_object_object_get_ex(entry, "args", &args))
            item->args = args;
        items[i] = *item;
    }
    *itemCount = (gX_I32)count;
    return NULL;
}

static gX_I32 gX_Agent_ExecuteQuery(const gX_I8 *query, const gX_I8 *filePath,
    const gX_I8 *outputPath, gX_I1 runtimeAvailable)
{
    gX_AgentOutput out = {0};
    gX_I1 anyError = 0;
    if (query) {
        gX_AgentItem item;
        memset(&item, 0, sizeof(item));
        snprintf((char *)item.id, sizeof(item.id), "query");
        if (!gX_Agent_CopyText(item.command, sizeof(item.command), query)) {
            gX_Agent_AppendResponse(&out, item.id, (const gX_I8 *)query, NULL,
                (const gX_I8 *)"invalid_argument",
                (const gX_I8 *)"query name too long");
            anyError = 1;
        } else {
            const gX_AgentCommandSpec *spec =
                gX_Agent_FindCommand(item.command);
            if (!runtimeAvailable && spec && spec->requiresRuntime) {
                free(out.data);
                return GX_AGENT_DEFER;
            }
            const gX_I8 *errorCode = NULL;
            gX_I8 errorMessage[192];
            struct json_object *result = gX_Agent_Execute(&item,
                runtimeAvailable, &errorCode, errorMessage,
                sizeof(errorMessage));
            if (!result) anyError = 1;
            gX_Agent_AppendResponse(&out, item.id, item.command, result,
                errorCode, errorCode ? errorMessage : NULL);
        }
        if (gX_Agent_WriteOutput(&out, outputPath) != 0) anyError = 1;
        free(out.data);
        return anyError != 0 ? 1 : 0;
    }
    if (!filePath || !filePath[0]) {
        free(out.data);
        return gX_Agent_WriteError(outputPath, (const gX_I8 *)"batch",
            (const gX_I8 *)"agent.file", (const gX_I8 *)"invalid_file",
            (const gX_I8 *)"missing command file path");
    }
    FILE *probe = fopen((const char *)filePath, "rb");
    if (!probe) {
        free(out.data);
        return gX_Agent_WriteError(outputPath, (const gX_I8 *)"batch",
            (const gX_I8 *)"agent.file", (const gX_I8 *)"invalid_file",
            (const gX_I8 *)"cannot open command file");
    }
    fclose(probe);
    struct json_object *root = json_object_from_file((const char *)filePath);
    if (!root) {
        free(out.data);
        return gX_Agent_WriteError(outputPath, (const gX_I8 *)"batch",
            (const gX_I8 *)"agent.file", (const gX_I8 *)"invalid_json",
            (const gX_I8 *)"command file is not valid JSON");
    }
    gX_AgentItem items[GX_AGENT_MAX_COMMANDS];
    gX_I32 itemCount = 0;
    gX_I8 message[192];
    message[0] = '\0';
    const gX_I8 *schemaError = gX_Agent_ParseBatch(root, items, &itemCount,
        message, sizeof(message));
    if (schemaError) {
        json_object_put(root);
        free(out.data);
        return gX_Agent_WriteError(outputPath, (const gX_I8 *)"batch",
            (const gX_I8 *)"agent.file", schemaError, message);
    }
    if (!runtimeAvailable) {
        gX_I1 needsRuntime = 0;
        for (gX_I32 i = 0; i < itemCount; i++) {
            const gX_AgentCommandSpec *spec =
                gX_Agent_FindCommand(items[i].command);
            if (spec && spec->requiresRuntime) {
                needsRuntime = 1;
                break;
            }
        }
        if (needsRuntime) {
            json_object_put(root);
            free(out.data);
            return GX_AGENT_DEFER;
        }
    }
    for (gX_I32 i = 0; i < itemCount; i++) {
        const gX_I8 *errorCode = NULL;
        gX_I8 errorMessage[192];
        struct json_object *result = gX_Agent_Execute(&items[i],
            runtimeAvailable, &errorCode, errorMessage, sizeof(errorMessage));
        if (!result) anyError = 1;
        gX_Agent_AppendResponse(&out, items[i].id, items[i].command, result,
            errorCode, errorCode ? errorMessage : NULL);
        if (out.failed) {
            anyError = 1;
            break;
        }
    }
    json_object_put(root);
    if (gX_Agent_WriteOutput(&out, outputPath) != 0) anyError = 1;
    free(out.data);
    return anyError != 0 ? 1 : 0;
}

gX_I32 gX_Agent_RunEarly(const gX_I8 *query, const gX_I8 *filePath,
    const gX_I8 *outputPath)
{
    return gX_Agent_ExecuteQuery(query, filePath, outputPath, 0);
}

gX_I32 gX_Agent_RunRuntime(const gX_I8 *query, const gX_I8 *filePath,
    const gX_I8 *outputPath)
{
    return gX_Agent_ExecuteQuery(query, filePath, outputPath, 1);
}

#endif //GX_LEAN_RELEASE
