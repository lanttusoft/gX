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
#include <strings.h>

#if defined(_WIN32)
#include <windows.h>
#include <io.h>
#else
#include <errno.h>
#include <poll.h>
#include <unistd.h>
#endif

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
    gX_I1 channelOnly;
    gX_I1 readOnly;
    gX_I32 capability;
} gX_AgentCommandSpec;

#define GX_AGENT_CAP_OBSERVE 0
#define GX_AGENT_CAP_AUTHOR 1
static gX_I32 gX_AgentCapabilityLevel = GX_AGENT_CAP_OBSERVE;

static const gX_I8 *gX_AgentCapabilityName(gX_I32 capability)
{
    return capability >= GX_AGENT_CAP_AUTHOR
        ? (const gX_I8 *)"author" : (const gX_I8 *)"observe";
}

static gX_I1 gX_Agent_ChannelIsActive(gX_I0);

typedef struct gX_AgentItem {
    gX_I8 id[64];
    gX_I8 command[64];
    struct json_object *args;
    gX_I1 argsPresent;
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
      (const gX_I8 *)"Protocol handshake and engine build identity",
      0, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"capabilities",
      (const gX_I8 *)"Supported protocol metadata, commands and limits",
      0, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"commands",
      (const gX_I8 *)"Command descriptors with runtime/capability requirements",
      0, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"scenes",
      (const gX_I8 *)"Scene indices and names",
      0, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"tools",
      (const gX_I8 *)"Tool catalog metadata",
      0, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"log_levels",
      (const gX_I8 *)"Named log levels and numeric thresholds",
      0, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"settings.schema",
      (const gX_I8 *)"Persisted settings field manifest",
      0, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"state",
      (const gX_I8 *)"Current engine, scene, window and module state",
      1, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"settings.values",
      (const gX_I8 *)"Current effective settings values by schema key",
      1, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"logs.recent",
      (const gX_I8 *)"Recent bounded log history lines",
      1, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"error.last",
      (const gX_I8 *)"Last structured error slot",
      1, 0, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"subscribe",
      (const gX_I8 *)"Enable structured log event stream (channel only)",
      1, 1, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"unsubscribe",
      (const gX_I8 *)"Disable structured log event stream (channel only)",
      1, 1, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"shutdown",
      (const gX_I8 *)"Request clean channel exit (channel only)",
      1, 1, 1, GX_AGENT_CAP_OBSERVE },
    { (const gX_I8 *)"scene.switch",
      (const gX_I8 *)"Request a scene switch by index or name (channel + author)",
      1, 1, 0, GX_AGENT_CAP_AUTHOR },
    { (const gX_I8 *)"settings.set",
      (const gX_I8 *)"Set one persisted settings field (channel + author)",
      1, 1, 0, GX_AGENT_CAP_AUTHOR },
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

static gX_I1 gX_Agent_ObjectField(struct json_object *object,
    const char *key, struct json_object **value)
{
    *value = NULL;
    if (!object || !json_object_object_has_key(object, key)) return 0;
    *value = json_object_object_get(object, key);
    return 1;
}

static gX_I1 gX_Agent_StringValid(struct json_object *object,
    gX_I1 allowEmpty)
{
    if (!object || json_object_get_type(object) != json_type_string)
        return 0;
    const char *text = json_object_get_string(object);
    int length = json_object_get_string_length(object);
    if (!text || length < 0) return 0;
    if (!allowEmpty && length == 0) return 0;
    return strlen(text) == (size_t)length ? 1 : 0;
}

static gX_I1 gX_Agent_HasEscapedNul(const gX_I8 *text, size_t length)
{
    if (!text) return 0;
    for (size_t i = 0; i + 5 < length; i++) {
        if (text[i] == '\\' && text[i + 1] == 'u'
            && text[i + 2] == '0' && text[i + 3] == '0'
            && text[i + 4] == '0' && text[i + 5] == '0')
            return 1;
    }
    return 0;
}

static gX_I1 gX_Agent_FileHasEscapedNul(const char *path)
{
    FILE *file = fopen(path, "rb");
    if (!file) return 0;
    gX_I8 chunk[4100];
    size_t carry = 0;
    gX_I1 found = 0;
    while (!found) {
        size_t got = fread(chunk + carry, 1, sizeof(chunk) - carry, file);
        size_t total = carry + got;
        if (gX_Agent_HasEscapedNul(chunk, total)) {
            found = 1;
            break;
        }
        if (got == 0) break;
        carry = total < 5 ? total : 4;
        memmove(chunk, chunk + total - carry, carry);
    }
    fclose(file);
    return found;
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
    gX_Agent_AddString(response, "type", (const gX_I8 *)"response");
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
    if (!text || strcmp(text, "null") == 0) {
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
    gX_I1 writable = gX_AgentCapabilityLevel >= GX_AGENT_CAP_AUTHOR
        && gX_Agent_ChannelIsActive();
    gX_Agent_AddString(result, "protocol", (const gX_I8 *)"gX-agent");
    json_object_object_add(result, "schema",
        json_object_new_int(GX_AGENT_PROTOCOL_SCHEMA));
    json_object_object_add(result, "read_only",
        json_object_new_boolean(writable ? 0 : 1));
    struct json_object *transports = json_object_new_array();
    json_object_array_add(transports,
        json_object_new_string("cli-query"));
    json_object_array_add(transports,
        json_object_new_string("cli-command-file"));
    json_object_array_add(transports,
        json_object_new_string("stdio-jsonl"));
    json_object_object_add(result, "transports", transports);
    json_object_object_add(result, "events", json_object_new_boolean(1));
    const gX_I8 *transport = (const gX_I8 *)"none";
    if (gX_Agent_ChannelIsActive())
        transport = (const gX_I8 *)"stdio-jsonl";
    else if (arguments.hasAgentQuery)
        transport = (const gX_I8 *)"cli-query";
    else if (arguments.hasAgentFile)
        transport = (const gX_I8 *)"cli-command-file";
    gX_Agent_AddString(result, "transport", transport);
    struct json_object *commands = json_object_new_array();
    size_t count = sizeof(gX_Agent_CommandSpecs)
        / sizeof(gX_Agent_CommandSpecs[0]);
    for (size_t i = 0; i < count; i++) {
        json_object_array_add(commands, json_object_new_string(
            (const char *)gX_Agent_CommandSpecs[i].name));
    }
    json_object_object_add(result, "commands", commands);
    gX_Agent_AddString(result, "capability",
        gX_AgentCapabilityName(gX_AgentCapabilityLevel));
    json_object_object_add(result, "writable",
        json_object_new_boolean(writable ? 1 : 0));
    struct json_object *tiers = json_object_new_array();
    json_object_array_add(tiers, json_object_new_string("observe"));
    json_object_array_add(tiers, json_object_new_string("author"));
    json_object_object_add(result, "capabilities", tiers);
    struct json_object *limits = json_object_new_object();
    json_object_object_add(limits, "max_commands",
        json_object_new_int(GX_AGENT_MAX_COMMANDS));
    json_object_object_add(limits, "max_output_bytes",
        json_object_new_int64((int64_t)GX_AGENT_MAX_OUTPUT_BYTES));
    json_object_object_add(limits, "max_line_bytes",
        json_object_new_int(GX_AGENT_CHANNEL_MAX_LINE));
    json_object_object_add(limits, "max_requests_per_frame",
        json_object_new_int(8));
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
        json_object_object_add(entry, "channelOnly",
            json_object_new_boolean(gX_Agent_CommandSpecs[i].channelOnly));
        json_object_object_add(entry, "readOnly",
            json_object_new_boolean(gX_Agent_CommandSpecs[i].readOnly));
        gX_Agent_AddString(entry, "requiredCapability",
            gX_AgentCapabilityName(gX_Agent_CommandSpecs[i].capability));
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
    json_object_object_add(sceneState, "pending",
        json_object_new_boolean((maindata.masterIndexSwitch
            || maindata.masterIndexSwitched) ? 1 : 0));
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
    if (item->argsPresent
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
    if (spec->capability > gX_AgentCapabilityLevel) {
        *errorCode = (const gX_I8 *)"capability_denied";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' requires %s capability",
            (const char *)item->command,
            (const char *)gX_AgentCapabilityName(spec->capability));
        return NULL;
    }
    if (spec->requiresRuntime && !runtimeAvailable) {
        *errorCode = (const gX_I8 *)"runtime_unavailable";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' requires loaded runtime state",
            (const char *)item->command);
        return NULL;
    }
    if (spec->channelOnly) {
        *errorCode = (const gX_I8 *)"channel_required";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' requires --agent-stdio channel",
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
    if (!gX_Agent_ObjectField(root, "schema", &schema)
        || json_object_get_type(schema) != json_type_int
        || json_object_get_int(schema) != GX_AGENT_PROTOCOL_SCHEMA) {
        snprintf((char *)message, messageSize,
            "unsupported schema; expected %d", GX_AGENT_PROTOCOL_SCHEMA);
        return (const gX_I8 *)"invalid_schema";
    }
    struct json_object *commands = NULL;
    if (!gX_Agent_ObjectField(root, "commands", &commands)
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
        if (!gX_Agent_ObjectField(entry, "command", &command)
            || !gX_Agent_StringValid(command, 0)) {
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
        if (gX_Agent_ObjectField(entry, "id", &id)) {
            if (!gX_Agent_StringValid(id, 1)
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
        if (gX_Agent_ObjectField(entry, "args", &args)) {
            if (json_object_get_type(args) != json_type_object) {
                snprintf((char *)message, messageSize,
                    "commands[%u].args must be an object", (gX_U32)i);
                return (const gX_I8 *)"invalid_schema";
            }
            item->argsPresent = 1;
            item->args = args;
        }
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
    if (gX_Agent_FileHasEscapedNul((const char *)filePath)) {
        free(out.data);
        return gX_Agent_WriteError(outputPath, (const gX_I8 *)"batch",
            (const gX_I8 *)"agent.file", (const gX_I8 *)"invalid_json",
            (const gX_I8 *)"command file contains a NUL escape");
    }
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

gX_I32 gX_Agent_SetCapability(const gX_I8 *name)
{
    if (!name || !name[0]
        || strcasecmp((const char *)name, "observe") == 0) {
        gX_AgentCapabilityLevel = GX_AGENT_CAP_OBSERVE;
        return 0;
    }
    if (strcasecmp((const char *)name, "author") == 0) {
        gX_AgentCapabilityLevel = GX_AGENT_CAP_AUTHOR;
        return 0;
    }
    return 1;
}

static struct json_object *gX_Agent_ActionSceneSwitch(
    const gX_AgentItem *item, const gX_I8 **errorCode,
    gX_I8 *errorMessage, size_t errorMessageSize)
{
    *errorCode = NULL;
    errorMessage[0] = '\0';
    if (!item->argsPresent || !item->args
        || json_object_get_type(item->args) != json_type_object) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "scene.switch requires an args object with index or name");
        return NULL;
    }
    struct json_object *indexValue = NULL;
    struct json_object *nameValue = NULL;
    gX_I1 hasIndex = gX_Agent_ObjectField(item->args, "index",
        &indexValue);
    gX_I1 hasName = gX_Agent_ObjectField(item->args, "name",
        &nameValue);
    if (!hasIndex && !hasName) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "scene.switch requires index or name");
        return NULL;
    }
    gX_I32 resolved = -1;
    if (hasName) {
        if (!gX_Agent_StringValid(nameValue, 0)) {
            *errorCode = (const gX_I8 *)"invalid_argument";
            snprintf((char *)errorMessage, errorMessageSize,
                "scene.switch name must be a string");
            return NULL;
        }
        const char *name = json_object_get_string(nameValue);
        for (gX_I32 i = 1; i < 4096; i++) {
            const gX_I8 *candidate = gX_Scenes_String(i);
            if (!candidate
                || strcmp((const char *)candidate, "undefined") == 0)
                break;
            if (name && strcasecmp(name, (const char *)candidate) == 0) {
                resolved = i;
                break;
            }
        }
        if (resolved < 0) {
            *errorCode = (const gX_I8 *)"invalid_argument";
            snprintf((char *)errorMessage, errorMessageSize,
                "unknown scene name");
            return NULL;
        }
    }
    if (hasIndex) {
        if (json_object_get_type(indexValue) != json_type_int) {
            *errorCode = (const gX_I8 *)"invalid_argument";
            snprintf((char *)errorMessage, errorMessageSize,
                "scene.switch index must be an integer");
            return NULL;
        }
        gX_I32 index = json_object_get_int(indexValue);
        const gX_I8 *name = index >= 1 ? gX_Scenes_String(index) : NULL;
        if (!name || strcmp((const char *)name, "undefined") == 0) {
            *errorCode = (const gX_I8 *)"invalid_argument";
            snprintf((char *)errorMessage, errorMessageSize,
                "unknown scene index");
            return NULL;
        }
        if (resolved >= 0 && resolved != index) {
            *errorCode = (const gX_I8 *)"invalid_argument";
            snprintf((char *)errorMessage, errorMessageSize,
                "scene.switch index and name do not match");
            return NULL;
        }
        resolved = index;
    }
    if (resolved < 1) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "scene.switch could not resolve a scene");
        return NULL;
    }
#if gX_ENABLE_SCENE == 1
    if (!gX_Scene_IsSupported(resolved)) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "scene target is not supported by the dispatcher");
        return NULL;
    }
#else
    *errorCode = (const gX_I8 *)"invalid_argument";
    snprintf((char *)errorMessage, errorMessageSize,
        "scene switching is unavailable in this build");
    return NULL;
#endif
    const gX_I8 *canonical = gX_Scenes_String(resolved);
    gX_I1 pending = (maindata.masterIndexSwitch
        || maindata.masterIndexSwitched) ? 1 : 0;
    struct json_object *result = json_object_new_object();
    json_object_object_add(result, "index",
        json_object_new_int(resolved));
    gX_Agent_AddString(result, "name", canonical);
    if (resolved == maindata.masterIndex) {
        json_object_object_add(result, "requested",
            json_object_new_boolean(0));
        json_object_object_add(result, "pending",
            json_object_new_boolean(pending ? 1 : 0));
        json_object_object_add(result,
            pending ? "alreadyPending" : "alreadyActive",
            json_object_new_boolean(1));
        return result;
    }
    if (pending) {
        json_object_put(result);
        *errorCode = (const gX_I8 *)"busy";
        snprintf((char *)errorMessage, errorMessageSize,
            "scene switch already pending");
        return NULL;
    }
    if (gX_MainData_Switch(resolved) != 0) {
        json_object_put(result);
        *errorCode = (const gX_I8 *)"internal_error";
        snprintf((char *)errorMessage, errorMessageSize,
            "scene switch request failed");
        return NULL;
    }
    json_object_object_add(result, "requested",
        json_object_new_boolean(1));
    json_object_object_add(result, "pending",
        json_object_new_boolean(1));
    return result;
}

static struct json_object *gX_Agent_ActionSettingsSet(
    const gX_AgentItem *item, const gX_I8 **errorCode,
    gX_I8 *errorMessage, size_t errorMessageSize)
{
    *errorCode = NULL;
    errorMessage[0] = '\0';
    if (!item->argsPresent || !item->args
        || json_object_get_type(item->args) != json_type_object) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "settings.set requires an args object with key and value");
        return NULL;
    }
    struct json_object *keyValue = NULL;
    struct json_object *value = NULL;
    if (!gX_Agent_ObjectField(item->args, "key", &keyValue)
        || !gX_Agent_StringValid(keyValue, 0)) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "settings.set requires a non-empty key string");
        return NULL;
    }
    if (!gX_Agent_ObjectField(item->args, "value", &value)) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "settings.set requires a value");
        return NULL;
    }
    const char *keyText = json_object_get_string(keyValue);
    const gX_Settings_FieldInfo *field = NULL;
    for (gX_U32 i = 0; i < gX_Settings_FieldCount(); i++) {
        const gX_Settings_FieldInfo *candidate = gX_Settings_FieldAt(i);
        if (candidate && strcmp((const char *)candidate->key,
                keyText) == 0) {
            field = candidate;
            break;
        }
    }
    if (!field) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "unknown settings key '%s'", keyText);
        return NULL;
    }
    gX_U8 *target = (gX_U8 *)&settings + field->offset;
    struct json_object *stored = NULL;
    switch (field->type) {
        case GX_SETTINGS_FIELD_BOOL: {
            if (json_object_get_type(value) != json_type_boolean) {
                *errorCode = (const gX_I8 *)"invalid_argument";
                snprintf((char *)errorMessage, errorMessageSize,
                    "settings field '%s' expects a boolean", keyText);
                return NULL;
            }
            gX_I1 v = json_object_get_boolean(value) ? 1 : 0;
            memcpy(target, &v, sizeof(v));
            stored = json_object_new_boolean(v ? 1 : 0);
            break;
        }
        case GX_SETTINGS_FIELD_I32: {
            if (json_object_get_type(value) != json_type_int) {
                *errorCode = (const gX_I8 *)"invalid_argument";
                snprintf((char *)errorMessage, errorMessageSize,
                    "settings field '%s' expects an integer", keyText);
                return NULL;
            }
            gX_I32 v = json_object_get_int(value);
            if ((gX_F64)v < (gX_F64)field->minimum
                || (gX_F64)v > (gX_F64)field->maximum) {
                *errorCode = (const gX_I8 *)"invalid_argument";
                snprintf((char *)errorMessage, errorMessageSize,
                    "settings field '%s' is outside its range", keyText);
                return NULL;
            }
            memcpy(target, &v, sizeof(v));
            stored = json_object_new_int(v);
            break;
        }
        case GX_SETTINGS_FIELD_U32: {
            if (json_object_get_type(value) != json_type_int) {
                *errorCode = (const gX_I8 *)"invalid_argument";
                snprintf((char *)errorMessage, errorMessageSize,
                    "settings field '%s' expects an integer", keyText);
                return NULL;
            }
            gX_I32 input = json_object_get_int(value);
            if (input < 0
                || (gX_F64)input < (gX_F64)field->minimum
                || (gX_F64)input > (gX_F64)field->maximum) {
                *errorCode = (const gX_I8 *)"invalid_argument";
                snprintf((char *)errorMessage, errorMessageSize,
                    "settings field '%s' is outside its range", keyText);
                return NULL;
            }
            gX_U32 v = (gX_U32)input;
            memcpy(target, &v, sizeof(v));
            stored = json_object_new_int64((int64_t)v);
            break;
        }
        case GX_SETTINGS_FIELD_F32: {
            if (json_object_get_type(value) != json_type_int
                && json_object_get_type(value) != json_type_double) {
                *errorCode = (const gX_I8 *)"invalid_argument";
                snprintf((char *)errorMessage, errorMessageSize,
                    "settings field '%s' expects a number", keyText);
                return NULL;
            }
            gX_F64 numeric = json_object_get_double(value);
            if (!isfinite(numeric)
                || numeric < (gX_F64)field->minimum
                || numeric > (gX_F64)field->maximum) {
                *errorCode = (const gX_I8 *)"invalid_argument";
                snprintf((char *)errorMessage, errorMessageSize,
                    "settings field '%s' is outside its range", keyText);
                return NULL;
            }
            gX_F32 v = (gX_F32)numeric;
            memcpy(target, &v, sizeof(v));
            stored = json_object_new_double((double)v);
            break;
        }
        default: {
            *errorCode = (const gX_I8 *)"internal_error";
            snprintf((char *)errorMessage, errorMessageSize,
                "settings field '%s' has an unsupported type", keyText);
            return NULL;
        }
    }
    settings.dirtyFlag = true;
    struct json_object *result = json_object_new_object();
    gX_Agent_AddString(result, "key", field->key);
    json_object_object_add(result, "value",
        stored ? stored : json_object_new_object());
    json_object_object_add(result, "dirty", json_object_new_boolean(1));
    return result;
}

#define GX_AGENT_CHANNEL_LINES_PER_UPDATE 8

typedef struct gX_AgentChannel {
    gX_I1 active;
    gX_I1 subscribed;
    gX_I32 minLevel;
    gX_I1 exitRequested;
    gX_I1 eof;
    gX_I1 writeFailed;
    gX_I1 discarding;
    gX_U64 requestSeq;
    gX_I8 *input;
    size_t inputLength;
    size_t inputCapacity;
} gX_AgentChannel;

static gX_AgentChannel gX_AgentChannelState;

static gX_I1 gX_Agent_ChannelIsActive(gX_I0)
{
    return gX_AgentChannelState.active;
}

static gX_I0 gX_Agent_ChannelEmit(struct json_object *object);

static const gX_I8 *gX_Agent_LevelName(gX_I32 level)
{
    static const struct {
        gX_I32 value;
        const gX_I8 *name;
    } names[] = {
        { gX_LOG_ALL, (const gX_I8 *)"ALL" },
        { gX_LOG_TRACE5, (const gX_I8 *)"TRACE5" },
        { gX_LOG_TRACE4, (const gX_I8 *)"TRACE4" },
        { gX_LOG_TRACE3, (const gX_I8 *)"TRACE3" },
        { gX_LOG_TRACE2, (const gX_I8 *)"TRACE2" },
        { gX_LOG_TRACE, (const gX_I8 *)"TRACE" },
        { gX_LOG_DEBUG, (const gX_I8 *)"DEBUG" },
        { gX_LOG_INFO, (const gX_I8 *)"INFO" },
        { gX_LOG_NOTICE, (const gX_I8 *)"NOTICE" },
        { gX_LOG_WARNING, (const gX_I8 *)"WARNING" },
        { gX_LOG_ERROR, (const gX_I8 *)"ERROR" },
        { gX_LOG_ALERT, (const gX_I8 *)"ALERT" },
        { gX_LOG_FATAL, (const gX_I8 *)"FATAL" },
        { gX_LOG_NONE, (const gX_I8 *)"NONE" },
    };
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
        if (names[i].value == level) return names[i].name;
    }
    return (const gX_I8 *)"INFO";
}

static gX_I0 gX_Agent_ChannelEmit(struct json_object *object)
{
    gX_AgentChannel *channel = &gX_AgentChannelState;
    if (!object) {
        channel->writeFailed = 1;
        maindata.loop = false;
        return;
    }
    if (channel->writeFailed) {
        json_object_put(object);
        return;
    }
    const char *text = json_object_to_json_string_ext(object,
        JSON_C_TO_STRING_PLAIN);
    if (!text || strcmp(text, "null") == 0
        || fputs(text, stdout) == EOF || fputc('\n', stdout) == EOF
        || fflush(stdout) != 0) {
        channel->writeFailed = 1;
        maindata.loop = false;
    }
    json_object_put(object);
}

static gX_I0 gX_Agent_ChannelLogTap(gX_I32 module, gX_I32 logType,
    const gX_I8 *levelName, const gX_I8 *section, const gX_I8 *event,
    const gX_I8 *fields, const gX_I8 *message, const gX_I8 *sourceFile,
    gX_I32 sourceLine, const gX_I8 *function, gX_U64 seq, gX_U64 frame,
    gX_I1 truncated)
{
    gX_AgentChannel *channel = &gX_AgentChannelState;
    if (!channel->active || !channel->subscribed) return;
    gX_I32 severity = logType;
    switch (logType) {
        case gX_LOG_DEBUG_NOTICE:
        case gX_LOG_TRACE_NOTICE:
        case gX_LOG_TRACE2_NOTICE:
            severity = gX_LOG_DEBUG;
            break;
        case gX_LOG_DEBUG_WARNING:
        case gX_LOG_TRACE_WARNING:
        case gX_LOG_TRACE2_WARNING:
            severity = gX_LOG_WARNING;
            break;
        default:
            if (severity < gX_LOG_ALL || severity > gX_LOG_FATAL)
                severity = gX_LOG_INFO;
            break;
    }
    if (severity < channel->minLevel) return;
    struct json_object *root = json_object_new_object();
    json_object_object_add(root, "schema",
        json_object_new_int(GX_AGENT_PROTOCOL_SCHEMA));
    gX_Agent_AddString(root, "type", (const gX_I8 *)"event");
    struct json_object *entry = json_object_new_object();
    json_object_object_add(entry, "seq",
        json_object_new_int64((int64_t)seq));
    json_object_object_add(entry, "frame",
        json_object_new_int64((int64_t)frame));
    gX_Agent_AddString(entry, "level",
        levelName ? levelName : (const gX_I8 *)"INFO");
    gX_Agent_AddString(entry, "module", gX_Log_GetModuleName(module));
    gX_Agent_AddString(entry, "section", section);
    gX_Agent_AddString(entry, "event", event);
    gX_Agent_AddString(entry, "fields", fields);
    gX_Agent_AddString(entry, "source",
        sourceFile ? gX_Path_Basename(sourceFile) : (const gX_I8 *)"");
    json_object_object_add(entry, "line", json_object_new_int(sourceLine));
    gX_Agent_AddString(entry, "func", function);
    json_object_object_add(entry, "truncated",
        json_object_new_boolean(truncated ? 1 : 0));
    gX_Agent_AddString(entry, "msg", message);
    json_object_object_add(root, "event", entry);
    gX_Agent_ChannelEmit(root);
}

static gX_I0 gX_Agent_ChannelReject(const gX_I8 *id, const gX_I8 *command,
    const gX_I8 *code, const gX_I8 *message)
{
    gX_Agent_ChannelEmit(gX_Agent_MakeResponse(id, command, NULL, code,
        message));
}

static gX_I0 gX_Agent_ChannelProcessLine(gX_AgentChannel *channel,
    const gX_I8 *line, size_t length)
{
    while (length > 0 && (line[length - 1] == '\n'
            || line[length - 1] == '\r'))
        length--;
    if (length == 0) return;
    if (memchr(line, '\0', length) != NULL
        || gX_Agent_HasEscapedNul(line, length)) {
        gX_Agent_ChannelReject((const gX_I8 *)"input",
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_json",
            (const gX_I8 *)"request line contains a NUL byte");
        return;
    }
    gX_I8 *copy = (gX_I8 *)malloc(length + 1);
    if (!copy) {
        gX_Agent_ChannelReject((const gX_I8 *)"input",
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"internal_error",
            (const gX_I8 *)"request allocation failed");
        return;
    }
    memcpy(copy, line, length);
    copy[length] = '\0';
    channel->requestSeq++;
    gX_I8 defaultId[64];
    snprintf((char *)defaultId, sizeof(defaultId), "req-%llu",
        (unsigned long long)channel->requestSeq);
    struct json_object *root = json_object_from_string((const char *)copy);
    free(copy);
    if (!root) {
        gX_Agent_ChannelReject(defaultId, (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_json",
            (const gX_I8 *)"request line is not valid JSON");
        return;
    }
    if (json_object_get_type(root) != json_type_object) {
        gX_Agent_ChannelReject(defaultId, (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_schema",
            (const gX_I8 *)"request root must be an object");
        json_object_put(root);
        return;
    }
    struct json_object *schema = NULL;
    if (!gX_Agent_ObjectField(root, "schema", &schema)
        || json_object_get_type(schema) != json_type_int
        || json_object_get_int(schema) != GX_AGENT_PROTOCOL_SCHEMA) {
        gX_Agent_ChannelReject(defaultId, (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_schema",
            (const gX_I8 *)"unsupported schema; expected 1");
        json_object_put(root);
        return;
    }
    struct json_object *command = NULL;
    if (!gX_Agent_ObjectField(root, "command", &command)
        || !gX_Agent_StringValid(command, 0)) {
        gX_Agent_ChannelReject(defaultId, (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_schema",
            (const gX_I8 *)"command must be a non-empty string");
        json_object_put(root);
        return;
    }
    gX_AgentItem item;
    memset(&item, 0, sizeof(item));
    if (!gX_Agent_CopyText(item.command, sizeof(item.command),
            (const gX_I8 *)json_object_get_string(command))) {
        gX_Agent_ChannelReject(defaultId, (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_schema",
            (const gX_I8 *)"command name is too long");
        json_object_put(root);
        return;
    }
    struct json_object *id = NULL;
    if (gX_Agent_ObjectField(root, "id", &id)) {
        if (!gX_Agent_StringValid(id, 1)
            || !gX_Agent_CopyText(item.id, sizeof(item.id),
                (const gX_I8 *)json_object_get_string(id))) {
            gX_Agent_ChannelReject(defaultId,
                (const gX_I8 *)"agent.channel",
                (const gX_I8 *)"invalid_schema",
                (const gX_I8 *)"id must be a short string");
            json_object_put(root);
            return;
        }
    } else {
        snprintf((char *)item.id, sizeof(item.id), "%s", defaultId);
    }
    struct json_object *args = NULL;
    if (gX_Agent_ObjectField(root, "args", &args)) {
        item.argsPresent = 1;
        item.args = args;
        if (json_object_get_type(args) != json_type_object) {
            gX_Agent_ChannelReject(item.id, item.command,
                (const gX_I8 *)"invalid_argument",
                (const gX_I8 *)"args must be an object");
            json_object_put(root);
            return;
        }
    }

    if (strcmp((const char *)item.command, "subscribe") == 0) {
        gX_I32 level = gX_LOG_NOTICE;
        if (item.argsPresent) {
            struct json_object *levelValue = NULL;
            if (gX_Agent_ObjectField(item.args, "level", &levelValue)) {
                if (gX_Agent_StringValid(levelValue, 0)) {
                    level = gX_Log_LevelParse(
                        (const gX_I8 *)json_object_get_string(levelValue));
                } else if (json_object_get_type(levelValue)
                        == json_type_int) {
                    level = json_object_get_int(levelValue);
                } else {
                    gX_Agent_ChannelReject(item.id, item.command,
                        (const gX_I8 *)"invalid_argument",
                        (const gX_I8 *)"subscribe level must be a string or integer");
                    json_object_put(root);
                    return;
                }
                if (level < gX_LOG_ALL || level > gX_LOG_NONE) {
                    gX_Agent_ChannelReject(item.id, item.command,
                        (const gX_I8 *)"invalid_argument",
                        (const gX_I8 *)"subscribe level is not a known log level");
                    json_object_put(root);
                    return;
                }
            }
        }
        channel->subscribed = 1;
        channel->minLevel = level;
        struct json_object *result = json_object_new_object();
        json_object_object_add(result, "subscribed",
            json_object_new_boolean(1));
        gX_Agent_AddString(result, "level", gX_Agent_LevelName(level));
        json_object_object_add(result, "levelNumber",
            json_object_new_int(level));
        gX_Agent_ChannelEmit(gX_Agent_MakeResponse(item.id, item.command,
            result, NULL, NULL));
        json_object_put(root);
        return;
    }
    if (strcmp((const char *)item.command, "unsubscribe") == 0) {
        channel->subscribed = 0;
        struct json_object *result = json_object_new_object();
        json_object_object_add(result, "subscribed",
            json_object_new_boolean(0));
        gX_Agent_ChannelEmit(gX_Agent_MakeResponse(item.id, item.command,
            result, NULL, NULL));
        json_object_put(root);
        return;
    }
    if (strcmp((const char *)item.command, "shutdown") == 0) {
        struct json_object *result = json_object_new_object();
        json_object_object_add(result, "shutdown",
            json_object_new_boolean(1));
        json_object_object_add(result, "frame",
            json_object_new_int64((int64_t)maindata.frameCount));
        gX_Agent_ChannelEmit(gX_Agent_MakeResponse(item.id, item.command,
            result, NULL, NULL));
        channel->exitRequested = 1;
        maindata.loop = false;
        json_object_put(root);
        return;
    }
    if (strcmp((const char *)item.command, "scene.switch") == 0
        || strcmp((const char *)item.command, "settings.set") == 0) {
        if (gX_AgentCapabilityLevel < GX_AGENT_CAP_AUTHOR) {
            gX_Agent_ChannelReject(item.id, item.command,
                (const gX_I8 *)"capability_denied",
                (const gX_I8 *)"mutating commands require author capability");
        } else {
            const gX_I8 *actionError = NULL;
            gX_I8 actionMessage[192];
            struct json_object *actionResult =
                strcmp((const char *)item.command, "scene.switch") == 0
                ? gX_Agent_ActionSceneSwitch(&item, &actionError,
                    actionMessage, sizeof(actionMessage))
                : gX_Agent_ActionSettingsSet(&item, &actionError,
                    actionMessage, sizeof(actionMessage));
            gX_Agent_ChannelEmit(gX_Agent_MakeResponse(item.id, item.command,
                actionResult, actionError,
                actionError ? actionMessage : NULL));
        }
        json_object_put(root);
        return;
    }

    const gX_I8 *errorCode = NULL;
    gX_I8 errorMessage[192];
    struct json_object *result = gX_Agent_Execute(&item, 1, &errorCode,
        errorMessage, sizeof(errorMessage));
    gX_Agent_ChannelEmit(gX_Agent_MakeResponse(item.id, item.command, result,
        errorCode, errorCode ? errorMessage : NULL));
    json_object_put(root);
}

static gX_I32 gX_Agent_ChannelReadRaw(gX_I8 *buffer, size_t capacity,
    gX_I1 *eof)
{
    if (!buffer || capacity == 0) return 0;
#if defined(_WIN32)
    HANDLE handle = GetStdHandle(STD_INPUT_HANDLE);
    if (handle == INVALID_HANDLE_VALUE || handle == NULL) {
        *eof = 1;
        return 0;
    }
    DWORD type = GetFileType(handle);
    if (type == FILE_TYPE_DISK) {
        int count = _read(_fileno(stdin), buffer, (unsigned int)capacity);
        if (count > 0) return count;
        if (count == 0 || errno != EINTR) *eof = 1;
        return 0;
    }
    if (type == FILE_TYPE_UNKNOWN) {
        *eof = 1;
        return 0;
    }
    if (type != FILE_TYPE_PIPE) return 0;
    DWORD available = 0;
    if (!PeekNamedPipe(handle, NULL, 0, NULL, &available, NULL)) {
        *eof = 1;
        return 0;
    }
    if (available == 0) return 0;
    size_t want = available < capacity ? available : capacity;
    int count = _read(_fileno(stdin), buffer, (unsigned int)want);
    if (count > 0) return count;
    if (count == 0 || errno != EINTR) *eof = 1;
    return 0;
#else
    struct pollfd descriptor;
    descriptor.fd = STDIN_FILENO;
    descriptor.events = POLLIN;
    descriptor.revents = 0;
    int ready = poll(&descriptor, 1, 0);
    if (ready < 0) {
        if (errno != EINTR) *eof = 1;
        return 0;
    }
    if (ready == 0) return 0;
    if (!(descriptor.revents & (POLLIN | POLLHUP | POLLERR))) return 0;
    ssize_t count = read(STDIN_FILENO, buffer, capacity);
    if (count > 0) return (gX_I32)count;
    if (count == 0) *eof = 1;
    else if (errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK)
        *eof = 1;
    return 0;
#endif
}

static gX_I0 gX_Agent_ChannelProcessBuffered(gX_AgentChannel *channel,
    gX_I32 *budget)
{
    while (*budget > 0 && !channel->exitRequested
        && !channel->writeFailed) {
        gX_I8 *newline = NULL;
        for (size_t i = 0; i < channel->inputLength; i++) {
            if (channel->input[i] == '\n') {
                newline = &channel->input[i];
                break;
            }
        }
        if (!newline) {
            if (channel->discarding) {
                channel->inputLength = 0;
                break;
            }
            if (channel->inputLength > GX_AGENT_CHANNEL_MAX_LINE) {
                channel->discarding = 1;
                channel->inputLength = 0;
                gX_Agent_ChannelReject((const gX_I8 *)"input",
                    (const gX_I8 *)"agent.channel",
                    (const gX_I8 *)"line_too_long",
                    (const gX_I8 *)"request line exceeds limit");
                break;
            }
            if (channel->eof && channel->inputLength > 0) {
                gX_Agent_ChannelProcessLine(channel, channel->input,
                    channel->inputLength);
                channel->inputLength = 0;
                (*budget)--;
                break;
            }
            break;
        }
        size_t lineLength = (size_t)(newline - channel->input);
        if (channel->discarding) {
            channel->discarding = 0;
        } else {
            gX_Agent_ChannelProcessLine(channel, channel->input, lineLength);
            (*budget)--;
        }
        size_t remaining = channel->inputLength - (lineLength + 1);
        if (remaining > 0)
            memmove(channel->input, newline + 1, remaining);
        channel->inputLength = remaining;
    }
}

gX_I32 gX_Agent_ChannelStart(gX_I0)
{
    gX_AgentChannel *channel = &gX_AgentChannelState;
    memset(channel, 0, sizeof(*channel));
    channel->inputCapacity = (size_t)GX_AGENT_CHANNEL_MAX_LINE + 2u;
    channel->input = (gX_I8 *)malloc(channel->inputCapacity);
    if (!channel->input) return 1;
    channel->active = 1;
    channel->minLevel = gX_LOG_NOTICE;
    gX_Log_SetEventTap(gX_Agent_ChannelLogTap);
    struct json_object *ready = json_object_new_object();
    json_object_object_add(ready, "schema",
        json_object_new_int(GX_AGENT_PROTOCOL_SCHEMA));
    gX_Agent_AddString(ready, "type", (const gX_I8 *)"ready");
    json_object_object_add(ready, "result", gX_Agent_ResultHello());
    json_object_object_add(ready, "subscribed", json_object_new_boolean(0));
    json_object_object_add(ready, "events", json_object_new_boolean(1));
    gX_Agent_AddString(ready, "capability",
        gX_AgentCapabilityName(gX_AgentCapabilityLevel));
    json_object_object_add(ready, "writable",
        json_object_new_boolean(gX_AgentCapabilityLevel >= GX_AGENT_CAP_AUTHOR
            && gX_Agent_ChannelIsActive() ? 1 : 0));
    gX_Agent_ChannelEmit(ready);
    if (channel->writeFailed) {
        (void)gX_Agent_ChannelStop();
        return 1;
    }
    return 0;
}

gX_I0 gX_Agent_ChannelUpdate(gX_I0)
{
    gX_AgentChannel *channel = &gX_AgentChannelState;
    if (!channel->active || channel->writeFailed) return;
    gX_I32 budget = GX_AGENT_CHANNEL_LINES_PER_UPDATE;
    gX_Agent_ChannelProcessBuffered(channel, &budget);
    if (channel->exitRequested || channel->writeFailed) {
        maindata.loop = false;
        return;
    }
    if (!channel->eof && budget > 0) {
        if (channel->inputLength < channel->inputCapacity - 1) {
            gX_I1 eof = 0;
            gX_I32 got = gX_Agent_ChannelReadRaw(
                channel->input + channel->inputLength,
                channel->inputCapacity - 1 - channel->inputLength, &eof);
            if (got > 0) channel->inputLength += (size_t)got;
            if (eof) channel->eof = 1;
        }
        if (channel->inputLength > 0)
            gX_Agent_ChannelProcessBuffered(channel, &budget);
    }
    if (channel->exitRequested || channel->writeFailed) {
        maindata.loop = false;
        return;
    }
    if (channel->eof && channel->inputLength == 0) {
        channel->discarding = 0;
        maindata.loop = false;
    }
}

gX_I32 gX_Agent_ChannelStop(gX_I0)
{
    gX_AgentChannel *channel = &gX_AgentChannelState;
    gX_I32 failed = channel->writeFailed;
    gX_Log_SetEventTap(NULL);
    free(channel->input);
    memset(channel, 0, sizeof(*channel));
    return failed ? 1 : 0;
}

#endif //GX_LEAN_RELEASE
