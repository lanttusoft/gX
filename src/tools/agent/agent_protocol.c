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

#include <errno.h>

#if defined(_WIN32)
#include <windows.h>
#include <io.h>
#include <sddl.h>
#else
#include <fcntl.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/un.h>
#include <unistd.h>
#endif

#include "gx_build_info.h"
#include "../../common/admission.h"
#include "../../common/data.h"
#include "../../common/enum.h"
#include "../../common/error.h"
#include "../../common/log.h"
#include "../../common/marshal/json_impl.h"
#include "../../common/path.h"
#include "../../common/platform.h"
#include "../../main.h"
#include "../../module/module.h"
#include "../../resource/resource.h"
#include "../../settings.h"
#include "../editor/editor_modal.h"
#include "../editor_host.h"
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
    //[ai: idea=GX-I338] provider gate metadata for static catalog entries.
    gX_I1 requiresProvider;
    const gX_I8 *provider;
} gX_AgentCommandSpec;

//[ai: idea=GX-I338] host-side validated provider command snapshot.
#define GX_AGENT_PROVIDER_DETAIL_MAX 256
typedef struct gX_AgentDynamicCommand {
    gX_I8 name[64];
    gX_I8 description[192];
} gX_AgentDynamicCommand;

typedef struct gX_AgentProviderSnapshot {
    const gX_AgentProvider *provider;
    gX_U32 count;
    gX_AgentDynamicCommand commands[GX_AGENT_PROVIDER_MAX_COMMANDS];
} gX_AgentProviderSnapshot;

static gX_AgentProviderSnapshot gX_AgentProviderCommands;

#define GX_AGENT_CAP_OBSERVE 0
#define GX_AGENT_CAP_AUTHOR 1
static gX_I32 gX_AgentCapabilityLevel = GX_AGENT_CAP_OBSERVE;

//[ai: idea=GX-I338] per-request effective capability/transport context.
typedef struct gX_AgentRequestContext {
    gX_I32 capability;
    gX_I1 channelActive;
    const gX_I8 *transport;
    //[ai: idea=GX-I340] 1-based local client slot (0 for direct/stdio).
    gX_I32 client;
} gX_AgentRequestContext;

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

//[ai: idea=GX-I340] bounded structured command audit entries (no args/messages).
typedef struct gX_AgentAuditEntry {
    gX_U64 seq;
    gX_U64 frame;
    gX_I32 client;
    gX_I32 capability;
    gX_I1 readOnly;
    gX_I1 ok;
    gX_I8 id[64];
    gX_I8 command[64];
    gX_I8 error[32];
    gX_I8 transport[24];
    gX_I8 provider[16];
} gX_AgentAuditEntry;

static gX_AgentAuditEntry gX_AgentAuditEntries[GX_AGENT_AUDIT_CAPACITY];
static gX_U64 gX_AgentAuditSeq = 0;
static gX_U32 gX_AgentAuditCount = 0;
static gX_U32 gX_AgentAuditNext = 0;

//[ai: idea=GX-I338] read-only command catalog; slice 1 has no mutation or
//   script execution. Runtime commands defer until gX_Load completes.
static const gX_AgentCommandSpec gX_Agent_CommandSpecs[] = {
    { (const gX_I8 *)"hello",
      (const gX_I8 *)"Protocol handshake and engine build identity",
      0, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"capabilities",
      (const gX_I8 *)"Supported protocol metadata, commands and limits",
      0, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"commands",
      (const gX_I8 *)"Command descriptors with runtime/capability requirements",
      0, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"scenes",
      (const gX_I8 *)"Scene indices and names",
      0, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"tools",
      (const gX_I8 *)"Tool catalog metadata",
      0, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"log_levels",
      (const gX_I8 *)"Named log levels and numeric thresholds",
      0, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"settings.schema",
      (const gX_I8 *)"Persisted settings field manifest",
      0, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"state",
      (const gX_I8 *)"Current engine, scene, window and module state",
      1, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"settings.values",
      (const gX_I8 *)"Current effective settings values by schema key",
      1, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"logs.recent",
      (const gX_I8 *)"Recent bounded log history lines",
      1, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"error.last",
      (const gX_I8 *)"Last structured error slot",
      1, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"resources",
      (const gX_I8 *)"Runtime resource-manager slots and loaded resource inventory",
      1, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"editor.state",
      (const gX_I8 *)"Runtime editor/tool flags, active editor, host and modal state",
      1, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"modules",
      (const gX_I8 *)"Loaded dynamic module slots and registered hook flags",
      1, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"audit.recent",
      (const gX_I8 *)"Recent bounded structured command audit entries",
      0, 0, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"subscribe",
      (const gX_I8 *)"Enable structured log event stream (channel only)",
      1, 1, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"unsubscribe",
      (const gX_I8 *)"Disable structured log event stream (channel only)",
      1, 1, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"shutdown",
      (const gX_I8 *)"Request clean channel exit (channel only)",
      1, 1, 1, GX_AGENT_CAP_OBSERVE, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"scene.switch",
      (const gX_I8 *)"Request a scene switch by index or name (channel + author)",
      1, 1, 0, GX_AGENT_CAP_AUTHOR, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"settings.set",
      (const gX_I8 *)"Set one persisted settings field (channel + author)",
      1, 1, 0, GX_AGENT_CAP_AUTHOR, 0, (const gX_I8 *)"builtin" },
    { (const gX_I8 *)"script.load",
      (const gX_I8 *)"Load an admitted AngelScript provider script (channel + author)",
      1, 1, 0, GX_AGENT_CAP_AUTHOR, 1, (const gX_I8 *)"script" },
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

//[ai: idea=GX-I340] bounded structured command audit ring (no args/messages).
static gX_I0 gX_Agent_AuditCopy(gX_I8 *destination, size_t capacity,
    const gX_I8 *source)
{
    if (!destination || capacity == 0) return;
    if (!source) {
        destination[0] = '\0';
        return;
    }
    size_t length = strlen((const char *)source);
    if (length >= capacity) length = capacity - 1;
    memcpy(destination, source, length);
    destination[length] = '\0';
}

static gX_I0 gX_Agent_AuditRecord(const gX_AgentRequestContext *context,
    const gX_AgentItem *item, gX_I1 ok, const gX_I8 *errorCode)
{
    if (!item) return;
    const gX_AgentCommandSpec *spec =
        gX_Agent_FindCommand(item->command);
    gX_AgentAuditEntry *entry =
        &gX_AgentAuditEntries[gX_AgentAuditNext];
    memset(entry, 0, sizeof(*entry));
    entry->seq = ++gX_AgentAuditSeq;
    entry->frame = maindata.frameCount;
    entry->client = context ? context->client : 0;
    entry->capability = context ? context->capability
        : gX_AgentCapabilityLevel;
    gX_Agent_AuditCopy(entry->id, sizeof(entry->id), item->id);
    gX_Agent_AuditCopy(entry->command, sizeof(entry->command),
        item->command);
    gX_Agent_AuditCopy(entry->transport, sizeof(entry->transport),
        context && context->transport
            ? context->transport : (const gX_I8 *)"none");
    if (spec) {
        entry->readOnly = spec->readOnly ? 1 : 0;
        gX_Agent_AuditCopy(entry->provider, sizeof(entry->provider),
            spec->provider ? spec->provider
                : (const gX_I8 *)"builtin");
    } else {
        entry->readOnly = 0;
        gX_Agent_AuditCopy(entry->provider, sizeof(entry->provider),
            strncmp((const char *)item->command, "script.", 7) == 0
                ? (const gX_I8 *)"script"
                : (const gX_I8 *)"builtin");
    }
    entry->ok = (ok && !errorCode) ? 1 : 0;
    if (!entry->ok)
        gX_Agent_AuditCopy(entry->error, sizeof(entry->error),
            errorCode ? errorCode : (const gX_I8 *)"internal_error");
    gX_AgentAuditNext = (gX_AgentAuditNext + 1)
        % GX_AGENT_AUDIT_CAPACITY;
    if (gX_AgentAuditCount < GX_AGENT_AUDIT_CAPACITY)
        gX_AgentAuditCount++;
}

static gX_I32 gX_Agent_Utf8CharLen(const gX_I8 *text, size_t remaining)
{
    if (!text || remaining == 0) return 0;
    gX_U8 first = (gX_U8)text[0];
    if (first < 0x80) return 1;
    if (first >= 0xC2 && first <= 0xDF) {
        if (remaining < 2) return 0;
        gX_U8 next = (gX_U8)text[1];
        return (next >= 0x80 && next <= 0xBF) ? 2 : 0;
    }
    if (first >= 0xE0 && first <= 0xEF) {
        if (remaining < 3) return 0;
        gX_U8 next = (gX_U8)text[1];
        gX_U8 last = (gX_U8)text[2];
        if (last < 0x80 || last > 0xBF) return 0;
        if (first == 0xE0)
            return (next >= 0xA0 && next <= 0xBF) ? 3 : 0;
        if (first == 0xED)
            return (next >= 0x80 && next <= 0x9F) ? 3 : 0;
        return (next >= 0x80 && next <= 0xBF) ? 3 : 0;
    }
    if (first >= 0xF0 && first <= 0xF4) {
        if (remaining < 4) return 0;
        gX_U8 next = (gX_U8)text[1];
        gX_U8 second = (gX_U8)text[2];
        gX_U8 last = (gX_U8)text[3];
        if (second < 0x80 || second > 0xBF
            || last < 0x80 || last > 0xBF)
            return 0;
        if (first == 0xF0)
            return (next >= 0x90 && next <= 0xBF) ? 4 : 0;
        if (first == 0xF4)
            return (next >= 0x80 && next <= 0x8F) ? 4 : 0;
        return (next >= 0x80 && next <= 0xBF) ? 4 : 0;
    }
    return 0;
}

static gX_I1 gX_Agent_Utf8Valid(const gX_I8 *text, size_t length)
{
    size_t offset = 0;
    while (offset < length) {
        gX_I32 step = gX_Agent_Utf8CharLen(
            text + offset, length - offset);
        if (step <= 0) return 0;
        offset += (size_t)step;
    }
    return 1;
}

static gX_I8 *gX_Agent_Utf8Sanitize(const char *text)
{
    size_t length = strlen(text);
    gX_I8 *fixed = (gX_I8 *)malloc(length + 1);
    if (!fixed) return NULL;
    size_t offset = 0;
    size_t written = 0;
    while (offset < length) {
        gX_I32 step = gX_Agent_Utf8CharLen(
            (const gX_I8 *)text + offset, length - offset);
        if (step > 0) {
            memcpy(fixed + written, text + offset, (size_t)step);
            written += (size_t)step;
            offset += (size_t)step;
        } else {
            fixed[written++] = '?';
            offset++;
        }
    }
    fixed[written] = '\0';
    return fixed;
}

static gX_I0 gX_Agent_Utf8Preview(char *out, size_t outSize,
    const char *text, size_t maxBytes)
{
    if (!out || outSize == 0) return;
    out[0] = '\0';
    if (!text) return;
    size_t length = strlen(text);
    size_t offset = 0;
    size_t written = 0;
    while (offset < length && written < maxBytes) {
        gX_I32 step = gX_Agent_Utf8CharLen(
            (const gX_I8 *)text + offset, length - offset);
        if (step <= 0) step = 1;
        if (written + (size_t)step > maxBytes
            || written + (size_t)step >= outSize)
            break;
        memcpy(out + written, text + offset, (size_t)step);
        written += (size_t)step;
        offset += (size_t)step;
    }
    if (offset < length && written + 3 < outSize
        && written + 3 <= maxBytes) {
        memcpy(out + written, "...", 3);
        written += 3;
    }
    out[written] = '\0';
}

//[ai: idea=GX-I338] validated optional provider snapshot and policy helpers.
static const gX_AgentProvider *gX_Agent_ValidProvider(void)
{
    const gX_AgentProvider *provider = gX_Module_GetAgentProvider();
    if (!provider) return NULL;
    if (provider->abiVersion != GX_AGENT_PROVIDER_ABI) return NULL;
    if (provider->structSize != (gX_U32)sizeof(gX_AgentProvider)) return NULL;
    if (!provider->name
        || strcmp((const char *)provider->name, "script") != 0)
        return NULL;
    if (!provider->describe || !provider->loadScript || !provider->invoke)
        return NULL;
    return provider;
}

static gX_I1 gX_Agent_ProviderAvailable(void)
{
    return gX_Agent_ValidProvider() ? 1 : 0;
}

static gX_I1 gX_Agent_BoundedCString(gX_I8 *out, size_t outSize,
    const gX_I8 *text)
{
    if (!out || outSize < 2 || !text) return 0;
    size_t length = 0;
    while (length < outSize - 1 && text[length]) length++;
    if (text[length] != '\0') return 0;
    if (!gX_Agent_Utf8Valid(text, length)) return 0;
    memcpy(out, text, length + 1);
    return gX_Agent_Utf8Valid(out, length);
}

static gX_I1 gX_Agent_DynamicNameValid(const gX_I8 *name)
{
    if (!name) return 0;
    if (strncmp((const char *)name, "script.", 7) != 0) return 0;
    size_t total = strlen((const char *)name);
    if (total <= 7 || total > 63) return 0;
    size_t suffixLength = total - 7;
    if (suffixLength < 1 || suffixLength > 40) return 0;
    const char *suffix = (const char *)name + 7;
    for (size_t i = 0; i < suffixLength; i++) {
        char c = suffix[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')
                || c == '_'))
            return 0;
    }
    if (strcmp((const char *)name, "script.load") == 0) return 0;
    for (size_t i = 0;
         i < sizeof(gX_Agent_CommandSpecs) / sizeof(gX_Agent_CommandSpecs[0]);
         i++) {
        if (strcasecmp((const char *)name,
                (const char *)gX_Agent_CommandSpecs[i].name) == 0)
            return 0;
    }
    return 1;
}

static gX_I32 gX_Agent_DynamicCommandCompare(const gX_I0 *left,
    const gX_I0 *right)
{
    const gX_AgentDynamicCommand *a = (const gX_AgentDynamicCommand *)left;
    const gX_AgentDynamicCommand *b = (const gX_AgentDynamicCommand *)right;
    return (gX_I32)strcmp((const char *)a->name, (const char *)b->name);
}

static gX_I0 gX_Agent_ProviderSnapshotClear(void)
{
    memset(&gX_AgentProviderCommands, 0, sizeof(gX_AgentProviderCommands));
}

static gX_I0 gX_Agent_ProviderSnapshotRefresh(void)
{
    const gX_AgentProvider *provider = gX_Agent_ValidProvider();
    if (!provider) {
        gX_Agent_ProviderSnapshotClear();
        return;
    }
    //[ai: idea=GX-I338] provider identity change invalidates the old snapshot first.
    if (gX_AgentProviderCommands.provider != provider)
        gX_Agent_ProviderSnapshotClear();
    gX_AgentProviderCommand raw[GX_AGENT_PROVIDER_MAX_COMMANDS];
    memset(raw, 0, sizeof(raw));
    gX_U32 count = 0;
    gX_I32 status = provider->describe(provider->user, raw,
        GX_AGENT_PROVIDER_MAX_COMMANDS, &count);
    if (status != GX_AGENT_PROVIDER_OK) return;
    if (count > GX_AGENT_PROVIDER_MAX_COMMANDS) return;
    gX_AgentProviderSnapshot next;
    memset(&next, 0, sizeof(next));
    next.provider = provider;
    for (gX_U32 i = 0; i < count; i++) {
        if (!raw[i].name || !raw[i].description) return;
        if (!gX_Agent_BoundedCString(next.commands[i].name,
                sizeof(next.commands[i].name), raw[i].name))
            return;
        if (!gX_Agent_DynamicNameValid(next.commands[i].name)) return;
        if (!gX_Agent_BoundedCString(next.commands[i].description,
                sizeof(next.commands[i].description), raw[i].description))
            return;
        for (gX_U32 j = 0; j < i; j++) {
            if (strcasecmp((const char *)next.commands[j].name,
                    (const char *)next.commands[i].name) == 0)
                return;
        }
        next.count++;
    }
    if (next.count > 1) {
        qsort(next.commands, next.count, sizeof(next.commands[0]),
            (int (*)(const void *, const void *))
                gX_Agent_DynamicCommandCompare);
    }
    gX_AgentProviderCommands = next;
}

static const gX_AgentDynamicCommand *gX_Agent_FindDynamicCommand(
    const gX_I8 *name)
{
    if (!name) return NULL;
    for (gX_U32 i = 0; i < gX_AgentProviderCommands.count; i++) {
        if (strcmp((const char *)name,
                (const char *)gX_AgentProviderCommands.commands[i].name) == 0)
            return &gX_AgentProviderCommands.commands[i];
    }
    return NULL;
}

//[ai: idea=GX-I338] out-of-place bounded path scrubber for provider details.
static gX_I1 gX_Agent_PathStartsAt(const char *text, size_t length,
    size_t index)
{
    if (!text || index >= length) return 0;
    char c = text[index];
    if (c == '/') return 1;
    if (((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'))
        && index + 2 < length && text[index + 1] == ':'
        && (text[index + 2] == '/' || text[index + 2] == '\\'))
        return 1;
    return c == '\\' && index + 1 < length && text[index + 1] == '\\';
}

static gX_I0 gX_Agent_ScrubAppend(char *out, size_t outSize, size_t *written,
    const char *text, size_t length)
{
    if (!out || !written || outSize == 0 || *written + 1 >= outSize) return;
    size_t room = outSize - 1 - *written;
    if (length > room) length = room;
    if (text && length > 0) {
        memcpy(out + *written, text, length);
        *written += length;
    }
    out[*written] = '\0';
}

static gX_I0 gX_Agent_RedactPaths(const char *input, char *output,
    size_t outputSize)
{
    if (!output || outputSize == 0) return;
    output[0] = '\0';
    if (!input) return;
    size_t length = strlen(input);
    size_t read = 0;
    size_t written = 0;
    while (read < length && written + 1 < outputSize) {
        char c = input[read];
        if ((c == '"' || c == '\'')
            && gX_Agent_PathStartsAt(input, length, read + 1)) {
            gX_Agent_ScrubAppend(output, outputSize, &written, &c, 1);
            gX_Agent_ScrubAppend(output, outputSize, &written, "<path>", 6);
            read++;
            while (read < length && input[read] != c
                && input[read] != '\n' && input[read] != '\r')
                read++;
            if (read < length && input[read] == c) {
                gX_Agent_ScrubAppend(output, outputSize, &written,
                    &input[read], 1);
                read++;
            }
            continue;
        }
        if (gX_Agent_PathStartsAt(input, length, read)) {
            gX_Agent_ScrubAppend(output, outputSize, &written, "<path>", 6);
            while (read < length && input[read] != ' '
                && input[read] != '\t' && input[read] != '\n'
                && input[read] != '\r' && input[read] != '\f'
                && input[read] != '\v' && input[read] != '"'
                && input[read] != '\'')
                read++;
            continue;
        }
        gX_Agent_ScrubAppend(output, outputSize, &written, &c, 1);
        read++;
    }
    output[written] = '\0';
}

static gX_I0 gX_Agent_ProviderMessage(gX_I8 *errorMessage,
    size_t errorMessageSize, const char *prefix, const gX_I8 *detail)
{
    if (!errorMessage || errorMessageSize == 0) return;
    errorMessage[0] = '\0';
    char cleaned[GX_AGENT_PROVIDER_DETAIL_MAX + 1];
    size_t length = detail ? strlen((const char *)detail) : 0;
    if (length > GX_AGENT_PROVIDER_DETAIL_MAX)
        length = GX_AGENT_PROVIDER_DETAIL_MAX;
    size_t written = 0;
    for (size_t i = 0; i < length && written < GX_AGENT_PROVIDER_DETAIL_MAX;
         i++) {
        gX_U8 ch = (gX_U8)detail[i];
        cleaned[written++] = (ch >= 0x20 && ch != 0x7F) ? (char)ch : ' ';
    }
    cleaned[written] = '\0';
    char redacted[GX_AGENT_PROVIDER_DETAIL_MAX + 1];
    gX_Agent_RedactPaths(cleaned, redacted, sizeof(redacted));
    gX_I8 *sanitized = gX_Agent_Utf8Sanitize(redacted);
    const char *safe = sanitized ? sanitized : "";
    size_t prefixLength = prefix ? strlen(prefix) : 0;
    if (prefixLength > errorMessageSize - 1)
        prefixLength = errorMessageSize - 1;
    if (prefixLength > 0) {
        memcpy(errorMessage, prefix, prefixLength);
        errorMessage[prefixLength] = '\0';
    }
    size_t used = prefixLength;
    if (safe[0]) {
        size_t separator = used > 0 ? 2 : 0;
        if (used + separator + 2 < errorMessageSize) {
            if (separator > 0) {
                errorMessage[used++] = ':';
                errorMessage[used++] = ' ';
                errorMessage[used] = '\0';
            }
            size_t remaining = errorMessageSize - used;
            size_t maxText = remaining > 1 ? remaining - 1 : 0;
            if (maxText > 160) maxText = 160;
            gX_Agent_Utf8Preview((char *)errorMessage + used, remaining,
                safe, maxText);
        }
    } else if (used == 0) {
        snprintf((char *)errorMessage, errorMessageSize,
            "provider failure");
    }
    free(sanitized);
}

static gX_I0 gX_Agent_AddString(struct json_object *object, const char *key,
    const gX_I8 *value)
{
    if (!object) return;
    const char *text = value ? (const char *)value : "";
    gX_I8 *sanitized = NULL;
    size_t length = strlen(text);
    if (!gX_Agent_Utf8Valid((const gX_I8 *)text, length)) {
        sanitized = gX_Agent_Utf8Sanitize(text);
        text = sanitized ? (const char *)sanitized : "";
    }
    json_object_object_add(object, key, json_object_new_string(text));
    free(sanitized);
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
    if (strlen(text) != (size_t)length) return 0;
    return gX_Agent_Utf8Valid((const gX_I8 *)text, (size_t)length);
}

static gX_I1 gX_Agent_EscapedNulFeed(gX_U8 byte, gX_I32 *slashes,
    gX_I32 *match)
{
    if (*match > 0) {
        if (byte == '0') {
            (*match)++;
            return *match >= 5 ? 1 : 0;
        }
        *match = 0;
    }
    if (byte == '\\') {
        (*slashes)++;
        return 0;
    }
    if (byte == 'u' && ((*slashes) % 2) == 1)
        *match = 1;
    *slashes = 0;
    return 0;
}

static gX_I1 gX_Agent_HasEscapedNul(const gX_I8 *text, size_t length)
{
    gX_I32 slashes = 0;
    gX_I32 match = 0;
    if (!text) return 0;
    for (size_t i = 0; i < length; i++) {
        if (gX_Agent_EscapedNulFeed((gX_U8)text[i], &slashes, &match))
            return 1;
    }
    return 0;
}

static gX_I1 gX_Agent_Utf8Feed(gX_U8 byte, gX_I32 *need, gX_U8 *nextMin,
    gX_U8 *nextMax)
{
    if (*need > 0) {
        if (byte < *nextMin || byte > *nextMax) return 0;
        *nextMin = 0x80;
        *nextMax = 0xBF;
        (*need)--;
        return 1;
    }
    if (byte < 0x80) return 1;
    if (byte >= 0xC2 && byte <= 0xDF) {
        *need = 1;
        *nextMin = 0x80;
        *nextMax = 0xBF;
        return 1;
    }
    if (byte >= 0xE0 && byte <= 0xEF) {
        *need = 2;
        if (byte == 0xE0) {
            *nextMin = 0xA0;
            *nextMax = 0xBF;
        } else if (byte == 0xED) {
            *nextMin = 0x80;
            *nextMax = 0x9F;
        } else {
            *nextMin = 0x80;
            *nextMax = 0xBF;
        }
        return 1;
    }
    if (byte >= 0xF0 && byte <= 0xF4) {
        *need = 3;
        if (byte == 0xF0) {
            *nextMin = 0x90;
            *nextMax = 0xBF;
        } else if (byte == 0xF4) {
            *nextMin = 0x80;
            *nextMax = 0x8F;
        } else {
            *nextMin = 0x80;
            *nextMax = 0xBF;
        }
        return 1;
    }
    return 0;
}

#define GX_AGENT_FILE_ERROR_NUL 1
#define GX_AGENT_FILE_ERROR_UTF8 2

static gX_I32 gX_Agent_FileScanError(const char *path)
{
    FILE *file = fopen(path, "rb");
    if (!file) return 0;
    gX_I8 chunk[4096];
    gX_I32 slashes = 0;
    gX_I32 match = 0;
    gX_I32 need = 0;
    gX_U8 nextMin = 0x80;
    gX_U8 nextMax = 0xBF;
    gX_I32 error = 0;
    for (;;) {
        size_t got = fread(chunk, 1, sizeof(chunk), file);
        if (got == 0) break;
        for (size_t i = 0; i < got; i++) {
            gX_U8 byte = (gX_U8)chunk[i];
            if (byte == 0) {
                error = GX_AGENT_FILE_ERROR_NUL;
                break;
            }
            if (gX_Agent_EscapedNulFeed(byte, &slashes, &match)) {
                error = GX_AGENT_FILE_ERROR_NUL;
                break;
            }
            if (!gX_Agent_Utf8Feed(byte, &need, &nextMin, &nextMax)) {
                error = GX_AGENT_FILE_ERROR_UTF8;
                break;
            }
        }
        if (error != 0) break;
    }
    if (error == 0 && need != 0) error = GX_AGENT_FILE_ERROR_UTF8;
    fclose(file);
    return error;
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

static struct json_object *gX_Agent_ResultCapabilities(
    const gX_AgentRequestContext *context)
{
    gX_I32 capability = context ? context->capability : gX_AgentCapabilityLevel;
    gX_I1 writable = capability >= GX_AGENT_CAP_AUTHOR
        && context && context->channelActive;
    //[ai: idea=GX-I338] refresh and expose optional provider metadata.
    gX_Agent_ProviderSnapshotRefresh();
    gX_I1 providerAvailable = gX_Agent_ProviderAvailable();
    struct json_object *result = json_object_new_object();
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
#if defined(_WIN32)
    json_object_array_add(transports,
        json_object_new_string("windows-pipe"));
#else
    json_object_array_add(transports,
        json_object_new_string("unix-socket"));
#endif
    json_object_object_add(result, "transports", transports);
    json_object_object_add(result, "events", json_object_new_boolean(1));
    const gX_I8 *transport = (context && context->transport)
        ? context->transport : (const gX_I8 *)"none";
    gX_Agent_AddString(result, "transport", transport);
    struct json_object *commands = json_object_new_array();
    size_t count = sizeof(gX_Agent_CommandSpecs)
        / sizeof(gX_Agent_CommandSpecs[0]);
    for (size_t i = 0; i < count; i++) {
        if (gX_Agent_CommandSpecs[i].requiresProvider
            && !providerAvailable)
            continue;
        json_object_array_add(commands, json_object_new_string(
            (const char *)gX_Agent_CommandSpecs[i].name));
    }
    if (providerAvailable) {
        for (gX_U32 i = 0; i < gX_AgentProviderCommands.count; i++) {
            json_object_array_add(commands, json_object_new_string(
                (const char *)gX_AgentProviderCommands.commands[i].name));
        }
    }
    json_object_object_add(result, "commands", commands);
    struct json_object *provider = json_object_new_object();
    gX_Agent_AddString(provider, "name", (const gX_I8 *)"script");
    json_object_object_add(provider, "available",
        json_object_new_boolean(providerAvailable ? 1 : 0));
    struct json_object *providerCommands = json_object_new_array();
    if (providerAvailable) {
        for (gX_U32 i = 0; i < gX_AgentProviderCommands.count; i++) {
            json_object_array_add(providerCommands,
                json_object_new_string((const char *)
                    gX_AgentProviderCommands.commands[i].name));
        }
    }
    json_object_object_add(provider, "commands", providerCommands);
    json_object_object_add(provider, "maxCommands",
        json_object_new_int(GX_AGENT_PROVIDER_MAX_COMMANDS));
    json_object_object_add(provider, "maxScripts",
        json_object_new_int(GX_AGENT_PROVIDER_MAX_SCRIPTS));
    json_object_object_add(provider, "maxResultBytes",
        json_object_new_int(GX_AGENT_PROVIDER_MAX_RESULT_BYTES));
    json_object_object_add(result, "provider", provider);
    gX_Agent_AddString(result, "capability",
        gX_AgentCapabilityName(capability));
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
    json_object_object_add(limits, "max_clients",
        json_object_new_int(GX_AGENT_LOCAL_MAX_CLIENTS));
    json_object_object_add(limits, "max_audit_entries",
        json_object_new_int(GX_AGENT_AUDIT_CAPACITY));
    json_object_object_add(limits, "max_provider_commands",
        json_object_new_int(GX_AGENT_PROVIDER_MAX_COMMANDS));
    json_object_object_add(limits, "max_provider_scripts",
        json_object_new_int(GX_AGENT_PROVIDER_MAX_SCRIPTS));
    json_object_object_add(limits, "max_provider_result_bytes",
        json_object_new_int(GX_AGENT_PROVIDER_MAX_RESULT_BYTES));
    json_object_object_add(result, "limits", limits);
    return result;
}

static struct json_object *gX_Agent_ResultCommands(void)
{
    //[ai: idea=GX-I338] static descriptors carry provider/available metadata.
    gX_Agent_ProviderSnapshotRefresh();
    gX_I1 providerAvailable = gX_Agent_ProviderAvailable();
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
        gX_Agent_AddString(entry, "provider",
            gX_Agent_CommandSpecs[i].provider
                ? gX_Agent_CommandSpecs[i].provider
                : (const gX_I8 *)"builtin");
        gX_I1 available = !gX_Agent_CommandSpecs[i].requiresProvider
            || providerAvailable;
        json_object_object_add(entry, "available",
            json_object_new_boolean(available ? 1 : 0));
        json_object_array_add(result, entry);
    }
    if (providerAvailable) {
        for (gX_U32 i = 0; i < gX_AgentProviderCommands.count; i++) {
            struct json_object *entry = json_object_new_object();
            gX_Agent_AddString(entry, "name",
                gX_AgentProviderCommands.commands[i].name);
            gX_Agent_AddString(entry, "description",
                gX_AgentProviderCommands.commands[i].description);
            json_object_object_add(entry, "requiresRuntime",
                json_object_new_boolean(1));
            json_object_object_add(entry, "channelOnly",
                json_object_new_boolean(1));
            json_object_object_add(entry, "readOnly",
                json_object_new_boolean(0));
            gX_Agent_AddString(entry, "requiredCapability",
                gX_AgentCapabilityName(GX_AGENT_CAP_AUTHOR));
            gX_Agent_AddString(entry, "provider",
                (const gX_I8 *)"script");
            json_object_object_add(entry, "available",
                json_object_new_boolean(1));
            json_object_array_add(result, entry);
        }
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

//[ai: idea=GX-I339] additive module-dependent tool availability metadata.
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
        json_object_object_add(entry, "available",
            json_object_new_boolean(gX_Tools_ToolAvailable(i) ? 1 : 0));
        json_object_array_add(result, entry);
    }
    return result;
}

//[ai: idea=GX-I339] read-only resource and editor state snapshots.
static const gX_I8 *gX_Agent_SafeResourceName(const gX_I8 *name)
{
    if (!name || !name[0]) return (const gX_I8 *)"";
    if (gX_Admission_IsRelativeLocal(name)) return name;
    const gX_I8 *base = gX_Path_Basename(name);
    if (base && base[0] && gX_Admission_IsRelativeLocal(base))
        return base;
    return (const gX_I8 *)"<path>";
}

static struct json_object *gX_Agent_ResultResources(void)
{
    struct json_object *result = json_object_new_object();
    json_object_object_add(result, "defaultsLoadAsap",
        json_object_new_boolean(resources.defaultsLoadAsap ? 1 : 0));
    json_object_object_add(result, "defaultsLoaded",
        json_object_new_boolean(resources.defaultsLoaded ? 1 : 0));
    json_object_object_add(result, "defaultsReload",
        json_object_new_boolean(resources.defaultsReload ? 1 : 0));
    json_object_object_add(result, "state",
        json_object_new_int64((int64_t)resources.state));
    json_object_object_add(result, "maxSlots",
        json_object_new_int(GX_RESOURCE_SLOT_COUNT));
    struct json_object *slots = json_object_new_array();
    gX_I32 activeSlots = 0;
    for (gX_U32 si = 0; si < GX_RESOURCE_SLOT_COUNT; si++) {
        gX_ResourceSlot *slot = &resources.slots[si];
        if (!slot->active) continue;
        activeSlots++;
        struct json_object *entry = json_object_new_object();
        json_object_object_add(entry, "index",
            json_object_new_int((gX_I32)si));
        json_object_object_add(entry, "type",
            json_object_new_int(slot->type));
        gX_Agent_AddString(entry, "typeName",
            gX_Datatypes_String(slot->type));
        gX_Agent_AddString(entry, "name", slot->name);
        gX_Agent_AddString(entry, "directory", slot->directory);
        gX_Heap *heap = &slot->heap;
        json_object_object_add(entry, "blockSize",
            json_object_new_int64((int64_t)heap->blockSize));
        json_object_object_add(entry, "capacity",
            json_object_new_int64((int64_t)heap->max));
        json_object_object_add(entry, "allocated",
            json_object_new_int64((int64_t)heap->amount));
        struct json_object *entries = json_object_new_array();
        gX_I32 used = 0;
        gX_I32 stale = 0;
        if (heap->meta) {
            for (gX_U32 hi = 0; hi < heap->amount; hi++) {
                if (!heap->meta[hi].USED) continue;
                used++;
                gX_I1 isStale = (slot->stale && slot->stale[hi]) ? 1 : 0;
                if (isStale) stale++;
                struct json_object *item = json_object_new_object();
                json_object_object_add(item, "index",
                    json_object_new_int((gX_I32)hi));
                const gX_I8 *name1 = (heap->fileName
                    && heap->fileName[hi][0])
                    ? heap->fileName[hi] : (const gX_I8 *)"";
                const gX_I8 *name2 = (heap->fileName2
                    && heap->fileName2[hi][0])
                    ? heap->fileName2[hi] : (const gX_I8 *)"";
                gX_Agent_AddString(item, "fileName",
                    gX_Agent_SafeResourceName(name1));
                gX_Agent_AddString(item, "fileName2",
                    gX_Agent_SafeResourceName(name2));
                json_object_object_add(item, "stale",
                    json_object_new_boolean(isStale));
                json_object_array_add(entries, item);
            }
        }
        json_object_object_add(entry, "used",
            json_object_new_int(used));
        json_object_object_add(entry, "stale",
            json_object_new_int(stale));
        json_object_object_add(entry, "entries", entries);
        json_object_array_add(slots, entry);
    }
    json_object_object_add(result, "activeSlots",
        json_object_new_int(activeSlots));
    json_object_object_add(result, "slots", slots);
    return result;
}

static const gX_I8 *const gX_Agent_EditorIds[] = {
    (const gX_I8 *)"editor",
    (const gX_I8 *)"theme",
    (const gX_I8 *)"gfx",
    (const gX_I8 *)"script",
    (const gX_I8 *)"wavetable",
    (const gX_I8 *)"synth",
    (const gX_I8 *)"textwriter",
    (const gX_I8 *)"physics",
    (const gX_I8 *)"rail",
    (const gX_I8 *)"background",
    (const gX_I8 *)"sky"
};

static struct json_object *gX_Agent_EditorInfo(gX_I32 editorId)
{
    struct json_object *info = json_object_new_object();
    gX_I32 count = (gX_I32)(sizeof(gX_Agent_EditorIds)
        / sizeof(gX_Agent_EditorIds[0]));
    if (editorId < 0 || editorId >= count) {
        json_object_object_add(info, "index", json_object_new_int(-1));
        gX_Agent_AddString(info, "id", (const gX_I8 *)"");
        gX_Agent_AddString(info, "name", (const gX_I8 *)"");
        return info;
    }
    const gX_I8 *wanted = gX_Agent_EditorIds[editorId];
    const gX_I8 *name = wanted;
    gX_I32 toolCount = gX_Tools_Status_Count();
    for (gX_I32 i = 0; i < toolCount; i++) {
        const gX_ToolStatus *status = gX_Tools_Status_At(i);
        if (status && status->id
            && strcmp((const char *)status->id,
                (const char *)wanted) == 0) {
            name = status->name;
            break;
        }
    }
    json_object_object_add(info, "index", json_object_new_int(editorId));
    gX_Agent_AddString(info, "id", wanted);
    gX_Agent_AddString(info, "name", name);
    return info;
}

static gX_I0 gX_Agent_AddRuntimeFlag(struct json_object *flags,
    const char *name, const gX_I1 *flag)
{
    json_object_object_add(flags, name,
        json_object_new_boolean(flag && *flag ? 1 : 0));
}

static struct json_object *gX_Agent_ResultEditorState(void)
{
    struct json_object *result = json_object_new_object();
    json_object_object_add(result, "runtimeActive",
        json_object_new_boolean(gX_Tools_RuntimeActive() ? 1 : 0));
    json_object_object_add(result, "activeEditor",
        gX_Agent_EditorInfo(gX_Tools_ActiveEditorId()));
    json_object_object_add(result, "hostOpen",
        json_object_new_boolean(gX_EditorHost_IsOpenState() ? 1 : 0));
    json_object_object_add(result, "hostActive",
        json_object_new_boolean(gX_EditorHost_ActiveState() ? 1 : 0));
    struct json_object *modal = json_object_new_object();
    json_object_object_add(modal, "active",
        json_object_new_boolean(gX_EditorModal_Active() ? 1 : 0));
    json_object_object_add(modal, "count",
        json_object_new_int(gX_EditorModal_Count()));
    gX_Agent_AddString(modal, "top", gX_EditorModal_Top());
    json_object_object_add(result, "modal", modal);
    json_object_object_add(result, "sessionValid",
        json_object_new_boolean(gX_Tools_Session_Valid() ? 1 : 0));
    json_object_object_add(result, "escapeAvailable",
        json_object_new_boolean(gX_Tools_EscapeAvailable() ? 1 : 0));
    struct json_object *flags = json_object_new_object();
    gX_Agent_AddRuntimeFlag(flags, "editor",
        gX_Tools_RuntimeEditorFlag());
    gX_Agent_AddRuntimeFlag(flags, "theme",
        gX_Tools_RuntimeThemeFlag());
    gX_Agent_AddRuntimeFlag(flags, "gfx",
        gX_Tools_RuntimeGfxFlag());
    gX_Agent_AddRuntimeFlag(flags, "script",
        gX_Tools_RuntimeScriptFlag());
    gX_Agent_AddRuntimeFlag(flags, "wavetable",
        gX_Tools_RuntimeWavetableFlag());
    gX_Agent_AddRuntimeFlag(flags, "synth",
        gX_Tools_RuntimeSynthFlag());
    gX_Agent_AddRuntimeFlag(flags, "textwriter",
        gX_Tools_RuntimeTextwriterFlag());
    gX_Agent_AddRuntimeFlag(flags, "physics",
        gX_Tools_RuntimePhysicsFlag());
    gX_Agent_AddRuntimeFlag(flags, "rail",
        gX_Tools_RuntimeRailFlag());
    gX_Agent_AddRuntimeFlag(flags, "background",
        gX_Tools_RuntimeBackgroundFlag());
    gX_Agent_AddRuntimeFlag(flags, "sky",
        gX_Tools_RuntimeSkyFlag());
    json_object_object_add(result, "flags", flags);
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

//[ai: idea=GX-I341] read-only loaded-module slot and hook-flag snapshot.
static gX_I0 gX_Agent_AddModuleFlag(struct json_object *item,
    const char *key, gX_U32 flags, gX_U32 mask)
{
    json_object_object_add(item, key,
        json_object_new_boolean((flags & mask) ? 1 : 0));
}

static struct json_object *gX_Agent_ResultModules(void)
{
    struct json_object *result = json_object_new_object();
    gX_I32 loaded = gX_Module_InfoCount();
    json_object_object_add(result, "loaded", json_object_new_int(loaded));
    json_object_object_add(result, "max",
        json_object_new_int(GX_MODULE_MAX));
    json_object_object_add(result, "toolsAvailable",
        json_object_new_boolean(gX_Module_ToolsAvailable() ? 1 : 0));
    json_object_object_add(result, "providerAvailable",
        json_object_new_boolean(gX_Module_GetAgentProvider() ? 1 : 0));
    struct json_object *modules = json_object_new_array();
    for (gX_I32 i = 0; i < loaded; i++) {
        const gX_I8 *name = gX_Module_InfoName(i);
        gX_U32 flags = gX_Module_InfoFlags(i);
        struct json_object *item = json_object_new_object();
        json_object_object_add(item, "index", json_object_new_int(i));
        gX_Agent_AddString(item, "name",
            name ? name : (const gX_I8 *)"");
        gX_Agent_AddModuleFlag(item, "update", flags,
            GX_MODULE_FLAG_UPDATE);
        gX_Agent_AddModuleFlag(item, "draw", flags,
            GX_MODULE_FLAG_DRAW);
        gX_Agent_AddModuleFlag(item, "sceneEnter", flags,
            GX_MODULE_FLAG_SCENE_ENTER);
        gX_Agent_AddModuleFlag(item, "sceneExit", flags,
            GX_MODULE_FLAG_SCENE_EXIT);
        gX_Agent_AddModuleFlag(item, "shutdown", flags,
            GX_MODULE_FLAG_SHUTDOWN);
        gX_Agent_AddModuleFlag(item, "exitCode", flags,
            GX_MODULE_FLAG_EXIT_CODE);
        gX_Agent_AddModuleFlag(item, "markupClick", flags,
            GX_MODULE_FLAG_MARKUP_CLICK);
        gX_Agent_AddModuleFlag(item, "markupEnsure", flags,
            GX_MODULE_FLAG_MARKUP_ENSURE);
        gX_Agent_AddModuleFlag(item, "toolsDraw", flags,
            GX_MODULE_FLAG_TOOLS_DRAW);
        gX_Agent_AddModuleFlag(item, "overlayOpen", flags,
            GX_MODULE_FLAG_OVERLAY_OPEN);
        gX_Agent_AddModuleFlag(item, "overlayDraw", flags,
            GX_MODULE_FLAG_OVERLAY_DRAW);
        gX_Agent_AddModuleFlag(item, "agentProvider", flags,
            GX_MODULE_FLAG_AGENT_PROVIDER);
        json_object_array_add(modules, item);
    }
    json_object_object_add(result, "modules", modules);
    return result;
}

//[ai: idea=GX-I340] expose the bounded structured command audit chronologically.
static struct json_object *gX_Agent_ResultAuditRecent(void)
{
    struct json_object *result = json_object_new_object();
    json_object_object_add(result, "capacity",
        json_object_new_int(GX_AGENT_AUDIT_CAPACITY));
    json_object_object_add(result, "count",
        json_object_new_int((gX_I32)gX_AgentAuditCount));
    struct json_object *entries = json_object_new_array();
    gX_U32 start = gX_AgentAuditCount < GX_AGENT_AUDIT_CAPACITY
        ? 0 : gX_AgentAuditNext;
    for (gX_U32 i = 0; i < gX_AgentAuditCount; i++) {
        const gX_AgentAuditEntry *entry =
            &gX_AgentAuditEntries[(start + i) % GX_AGENT_AUDIT_CAPACITY];
        struct json_object *item = json_object_new_object();
        json_object_object_add(item, "seq",
            json_object_new_int64((int64_t)entry->seq));
        json_object_object_add(item, "frame",
            json_object_new_int64((int64_t)entry->frame));
        json_object_object_add(item, "client",
            json_object_new_int(entry->client));
        gX_Agent_AddString(item, "transport", entry->transport);
        gX_Agent_AddString(item, "id", entry->id);
        gX_Agent_AddString(item, "command", entry->command);
        gX_Agent_AddString(item, "capability",
            gX_AgentCapabilityName(entry->capability));
        json_object_object_add(item, "readOnly",
            json_object_new_boolean(entry->readOnly));
        gX_Agent_AddString(item, "provider", entry->provider);
        json_object_object_add(item, "ok",
            json_object_new_boolean(entry->ok));
        gX_Agent_AddString(item, "error", entry->error);
        json_object_array_add(entries, item);
    }
    json_object_object_add(result, "entries", entries);
    return result;
}

static struct json_object *gX_Agent_ActionSceneSwitch(
    const gX_AgentItem *item, const gX_I8 **errorCode,
    gX_I8 *errorMessage, size_t errorMessageSize);
static struct json_object *gX_Agent_ActionSettingsSet(
    const gX_AgentItem *item, const gX_I8 **errorCode,
    gX_I8 *errorMessage, size_t errorMessageSize);
static struct json_object *gX_Agent_ActionScriptLoad(
    const gX_AgentItem *item, const gX_I8 **errorCode,
    gX_I8 *errorMessage, size_t errorMessageSize);
static struct json_object *gX_Agent_ActionScriptInvoke(
    const gX_AgentItem *item, const gX_AgentProvider *provider,
    const gX_I8 **errorCode, gX_I8 *errorMessage,
    size_t errorMessageSize);

//[ai: idea=GX-I338] centralized static/dynamic command policy and dispatch.
static struct json_object *gX_Agent_Execute(const gX_AgentItem *item,
    gX_I1 runtimeAvailable, const gX_AgentRequestContext *context,
    const gX_I8 **errorCode, gX_I8 *errorMessage,
    size_t errorMessageSize)
{
    *errorCode = NULL;
    errorMessage[0] = '\0';
    gX_I32 capability = context ? context->capability
        : gX_AgentCapabilityLevel;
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
    if (spec) {
        if (spec->capability > capability) {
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
        if (spec->channelOnly && !(context && context->channelActive)) {
            *errorCode = (const gX_I8 *)"channel_required";
            snprintf((char *)errorMessage, errorMessageSize,
                "command '%s' requires a live agent channel",
                (const char *)item->command);
            return NULL;
        }
        if (spec->requiresProvider && !gX_Agent_ProviderAvailable()) {
            *errorCode = (const gX_I8 *)"provider_unavailable";
            snprintf((char *)errorMessage, errorMessageSize,
                "command '%s' requires the script provider",
                (const char *)item->command);
            return NULL;
        }
        if (strcmp((const char *)item->command, "hello") == 0)
            return gX_Agent_ResultHello();
        if (strcmp((const char *)item->command, "capabilities") == 0)
            return gX_Agent_ResultCapabilities(context);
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
        if (strcmp((const char *)item->command, "resources") == 0)
            return gX_Agent_ResultResources();
        if (strcmp((const char *)item->command, "editor.state") == 0)
            return gX_Agent_ResultEditorState();
        if (strcmp((const char *)item->command, "modules") == 0)
            return gX_Agent_ResultModules();
        if (strcmp((const char *)item->command, "audit.recent") == 0)
            return gX_Agent_ResultAuditRecent();
        if (strcmp((const char *)item->command, "scene.switch") == 0)
            return gX_Agent_ActionSceneSwitch(item, errorCode,
                errorMessage, errorMessageSize);
        if (strcmp((const char *)item->command, "settings.set") == 0)
            return gX_Agent_ActionSettingsSet(item, errorCode,
                errorMessage, errorMessageSize);
        if (strcmp((const char *)item->command, "script.load") == 0)
            return gX_Agent_ActionScriptLoad(item, errorCode,
                errorMessage, errorMessageSize);
        *errorCode = (const gX_I8 *)"internal_error";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' is not implemented", (const char *)item->command);
        return NULL;
    }
    //[ai: idea=GX-I338] observe cannot probe the dynamic script namespace.
    if (capability < GX_AGENT_CAP_AUTHOR
        && strncmp((const char *)item->command, "script.", 7) == 0) {
        *errorCode = (const gX_I8 *)"capability_denied";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' requires %s capability",
            (const char *)item->command,
            (const char *)gX_AgentCapabilityName(GX_AGENT_CAP_AUTHOR));
        return NULL;
    }
    gX_Agent_ProviderSnapshotRefresh();
    const gX_AgentDynamicCommand *dynamic =
        gX_Agent_FindDynamicCommand(item->command);
    if (!dynamic) {
        *errorCode = (const gX_I8 *)"unknown_command";
        snprintf((char *)errorMessage, errorMessageSize,
            "unknown command '%s'", (const char *)item->command);
        return NULL;
    }
    if (capability < GX_AGENT_CAP_AUTHOR) {
        *errorCode = (const gX_I8 *)"capability_denied";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' requires %s capability",
            (const char *)item->command,
            (const char *)gX_AgentCapabilityName(GX_AGENT_CAP_AUTHOR));
        return NULL;
    }
    if (!(context && context->channelActive)) {
        *errorCode = (const gX_I8 *)"channel_required";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' requires a live agent channel",
            (const char *)item->command);
        return NULL;
    }
    if (!runtimeAvailable) {
        *errorCode = (const gX_I8 *)"runtime_unavailable";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' requires loaded runtime state",
            (const char *)item->command);
        return NULL;
    }
    const gX_AgentProvider *provider = gX_Agent_ValidProvider();
    if (!provider) {
        *errorCode = (const gX_I8 *)"provider_unavailable";
        snprintf((char *)errorMessage, errorMessageSize,
            "command '%s' requires the script provider",
            (const char *)item->command);
        return NULL;
    }
    return gX_Agent_ActionScriptInvoke(item, provider, errorCode,
        errorMessage, errorMessageSize);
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
    gX_AgentRequestContext context;
    context.capability = gX_AgentCapabilityLevel;
    context.channelActive = 0;
    context.transport = query ? (const gX_I8 *)"cli-query"
        : (const gX_I8 *)"cli-command-file";
    context.client = 0;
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
                runtimeAvailable, &context, &errorCode, errorMessage,
                sizeof(errorMessage));
            if (!result) anyError = 1;
            gX_Agent_AuditRecord(&context, &item,
                result != NULL && errorCode == NULL, errorCode);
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
    gX_I32 fileScan = gX_Agent_FileScanError((const char *)filePath);
    if (fileScan != 0) {
        free(out.data);
        return gX_Agent_WriteError(outputPath, (const gX_I8 *)"batch",
            (const gX_I8 *)"agent.file", (const gX_I8 *)"invalid_json",
            fileScan == GX_AGENT_FILE_ERROR_NUL
                ? (const gX_I8 *)"command file contains a NUL byte"
                : (const gX_I8 *)"command file is not valid UTF-8");
    }
    struct json_object *root = json_object_from_file((const char *)filePath);
    if (!root) {
        free(out.data);
        return gX_Agent_WriteError(outputPath, (const gX_I8 *)"batch",
            (const gX_I8 *)"agent.file", (const gX_I8 *)"invalid_json",
            (const gX_I8 *)"command file is not valid JSON");
    }
    //[ai: idea=GX-I338] recursively reject invalid strings and keys in files.
    if (!json_object_strict_valid(root)) {
        json_object_put(root);
        free(out.data);
        return gX_Agent_WriteError(outputPath, (const gX_I8 *)"batch",
            (const gX_I8 *)"agent.file", (const gX_I8 *)"invalid_json",
            (const gX_I8 *)"command file contains invalid string data");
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
            runtimeAvailable, &context, &errorCode, errorMessage,
            sizeof(errorMessage));
        if (!result) anyError = 1;
        gX_Agent_AuditRecord(&context, &items[i],
            result != NULL && errorCode == NULL, errorCode);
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
        gX_I8 preview[72];
        gX_Agent_Utf8Preview((char *)preview, sizeof(preview), keyText, 64);
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "unknown settings key '%s'", preview);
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

//[ai: idea=GX-I338] script.load admits a relative .as path and compiles only.
static struct json_object *gX_Agent_ActionScriptLoad(
    const gX_AgentItem *item, const gX_I8 **errorCode,
    gX_I8 *errorMessage, size_t errorMessageSize)
{
    *errorCode = NULL;
    errorMessage[0] = '\0';
    const gX_AgentProvider *provider = gX_Agent_ValidProvider();
    if (!provider) {
        *errorCode = (const gX_I8 *)"provider_unavailable";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script provider unavailable", NULL);
        return NULL;
    }
    if (!item->argsPresent || !item->args
        || json_object_get_type(item->args) != json_type_object) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "script.load requires an args object with path");
        return NULL;
    }
    struct json_object *pathValue = NULL;
    if (!gX_Agent_ObjectField(item->args, "path", &pathValue)
        || !gX_Agent_StringValid(pathValue, 0)) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "script.load requires a non-empty path string");
        return NULL;
    }
    const gX_I8 *pathText = (const gX_I8 *)json_object_get_string(pathValue);
    if (!gX_Admission_IsRelativeLocal(pathText)
        || gX_Admission_HasScheme(pathText)
        || gX_Admission_IsAbsoluteLocal(pathText)) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "script.load path must be relative and local");
        return NULL;
    }
    const gX_I8 *extension = gX_Path_Extension(pathText);
    if (!extension || strcmp((const char *)extension, ".as") != 0) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "script.load path must end in .as");
        return NULL;
    }
    const gX_I8 *root = (const gX_I8 *)getenv("GX_SCRIPT_DIR");
    if (!root || !root[0]) root = (const gX_I8 *)"resources/script";
    gX_I8 resolved[1024];
    memset(resolved, 0, sizeof(resolved));
    gX_I32 admitted = gX_Admission_InRoot(root, pathText,
        (gX_I64)GX_AGENT_PROVIDER_MAX_SCRIPT_BYTES, resolved,
        (gX_U32)sizeof(resolved));
    if (admitted == GX_ADMISSION_REJECTED) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "script.load path is not admitted under the script root");
        return NULL;
    }
    if (admitted == GX_ADMISSION_ABSENT) {
        *errorCode = (const gX_I8 *)"invalid_file";
        snprintf((char *)errorMessage, errorMessageSize,
            "script.load file not found");
        return NULL;
    }
    if (admitted != GX_ADMISSION_ACCEPTED) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "script.load path is not admitted under the script root");
        return NULL;
    }
    if (strlen((const char *)resolved)
        >= (size_t)GX_AGENT_PROVIDER_MAX_SCRIPT_PATH) {
        *errorCode = (const gX_I8 *)"invalid_argument";
        snprintf((char *)errorMessage, errorMessageSize,
            "script.load resolved path is too long");
        return NULL;
    }
    gX_I1 alreadyLoaded = 0;
    gX_I8 detail[GX_AGENT_PROVIDER_DETAIL_MAX];
    memset(detail, 0, sizeof(detail));
    gX_I32 status = provider->loadScript(provider->user, resolved,
        &alreadyLoaded, detail, (gX_U32)sizeof(detail));
    detail[sizeof(detail) - 1] = '\0';
    if (status == GX_AGENT_PROVIDER_OK) {
        struct json_object *result = json_object_new_object();
        json_object_object_add(result, "loaded", json_object_new_boolean(1));
        gX_Agent_AddString(result, "path", pathText);
        json_object_object_add(result, "alreadyLoaded",
            json_object_new_boolean(alreadyLoaded ? 1 : 0));
        gX_Agent_AddString(result, "provider", (const gX_I8 *)"script");
        gX_Agent_ProviderSnapshotRefresh();
        return result;
    }
    if (status == GX_AGENT_PROVIDER_UNAVAILABLE) {
        *errorCode = (const gX_I8 *)"provider_unavailable";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script provider unavailable", detail);
    } else if (status == GX_AGENT_PROVIDER_TIMEOUT) {
        *errorCode = (const gX_I8 *)"provider_timeout";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script provider timed out", detail);
    } else if (status == GX_AGENT_PROVIDER_TOO_LARGE) {
        *errorCode = (const gX_I8 *)"result_too_large";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script provider result too large", detail);
    } else {
        *errorCode = (const gX_I8 *)"provider_error";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script provider failed", detail);
    }
    return NULL;
}

//[ai: idea=GX-I338] dynamic script.<suffix> invocation with bounded results.
static struct json_object *gX_Agent_ActionScriptInvoke(
    const gX_AgentItem *item, const gX_AgentProvider *provider,
    const gX_I8 **errorCode, gX_I8 *errorMessage,
    size_t errorMessageSize)
{
    *errorCode = NULL;
    errorMessage[0] = '\0';
    if (!provider) {
        *errorCode = (const gX_I8 *)"provider_unavailable";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script provider unavailable", NULL);
        return NULL;
    }
    gX_I8 argsBuffer[GX_AGENT_PROVIDER_MAX_ARGS_BYTES + 1];
    if (item->argsPresent) {
        if (!item->args
            || json_object_get_type(item->args) != json_type_object) {
            *errorCode = (const gX_I8 *)"invalid_argument";
            snprintf((char *)errorMessage, errorMessageSize,
                "command '%s' args must be an object",
                (const char *)item->command);
            return NULL;
        }
        const char *serialized = json_object_to_json_string_ext(item->args,
            JSON_C_TO_STRING_PLAIN);
        if (!serialized) {
            *errorCode = (const gX_I8 *)"invalid_argument";
            snprintf((char *)errorMessage, errorMessageSize,
                "command '%s' args could not be serialized",
                (const char *)item->command);
            return NULL;
        }
        size_t length = strlen(serialized);
        if (length > (size_t)GX_AGENT_PROVIDER_MAX_ARGS_BYTES) {
            *errorCode = (const gX_I8 *)"invalid_argument";
            snprintf((char *)errorMessage, errorMessageSize,
                "command '%s' args exceed %u bytes",
                (const char *)item->command,
                (gX_U32)GX_AGENT_PROVIDER_MAX_ARGS_BYTES);
            return NULL;
        }
        memcpy(argsBuffer, serialized, length + 1);
    } else {
        memcpy(argsBuffer, "{}", 3);
    }
    gX_I8 resultBuffer[GX_AGENT_PROVIDER_MAX_RESULT_BYTES + 1];
    memset(resultBuffer, 0xAA, sizeof(resultBuffer));
    gX_U32 resultLength = 0;
    gX_I8 detail[GX_AGENT_PROVIDER_DETAIL_MAX];
    memset(detail, 0, sizeof(detail));
    gX_I32 status = provider->invoke(provider->user, item->command,
        argsBuffer, resultBuffer, (gX_U32)sizeof(resultBuffer),
        &resultLength, detail, (gX_U32)sizeof(detail));
    detail[sizeof(detail) - 1] = '\0';
    if (status == GX_AGENT_PROVIDER_OK) {
        if (resultLength > GX_AGENT_PROVIDER_MAX_RESULT_BYTES) {
            *errorCode = (const gX_I8 *)"result_too_large";
            gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
                "script command result too large", NULL);
            return NULL;
        }
        if (resultBuffer[resultLength] != '\0'
            || memchr(resultBuffer, '\0', resultLength) != NULL
            || !gX_Agent_Utf8Valid((const gX_I8 *)resultBuffer,
                (size_t)resultLength)) {
            *errorCode = (const gX_I8 *)"invalid_result";
            gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
                "script command returned invalid result", NULL);
            return NULL;
        }
        struct json_object *parsed = json_object_from_string(
            (const char *)resultBuffer);
        if (!parsed) {
            *errorCode = (const gX_I8 *)"invalid_result";
            gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
                "script command returned invalid JSON", NULL);
            return NULL;
        }
        //[ai: idea=GX-I338] validate result tree and canonical compact size.
        if (!json_object_strict_valid(parsed)) {
            json_object_put(parsed);
            *errorCode = (const gX_I8 *)"invalid_result";
            gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
                "script command returned invalid string data", NULL);
            return NULL;
        }
        const char *canonical = json_object_to_json_string_ext(parsed,
            JSON_C_TO_STRING_PLAIN);
        if (!canonical || strcmp(canonical, "null") == 0) {
            json_object_put(parsed);
            *errorCode = (const gX_I8 *)"invalid_result";
            gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
                "script command returned invalid JSON", NULL);
            return NULL;
        }
        if (strlen(canonical) > (size_t)GX_AGENT_PROVIDER_MAX_RESULT_BYTES) {
            json_object_put(parsed);
            *errorCode = (const gX_I8 *)"result_too_large";
            gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
                "script command result too large", NULL);
            return NULL;
        }
        return parsed;
    }
    if (status == GX_AGENT_PROVIDER_FAILED) {
        *errorCode = (const gX_I8 *)"provider_error";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script command failed", detail);
    } else if (status == GX_AGENT_PROVIDER_TIMEOUT) {
        *errorCode = (const gX_I8 *)"provider_timeout";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script command timed out", detail);
    } else if (status == GX_AGENT_PROVIDER_UNAVAILABLE) {
        *errorCode = (const gX_I8 *)"provider_unavailable";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script provider unavailable", detail);
    } else if (status == GX_AGENT_PROVIDER_TOO_LARGE) {
        *errorCode = (const gX_I8 *)"result_too_large";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script command result too large", detail);
    } else {
        *errorCode = (const gX_I8 *)"provider_error";
        gX_Agent_ProviderMessage(errorMessage, errorMessageSize,
            "script command failed", detail);
    }
    return NULL;
}

#define GX_AGENT_CHANNEL_LINES_PER_UPDATE 8

//[ai: idea=GX-I338] accept max payload plus LF or CRLF terminator; reject
//   any longer logical line before command dispatch.
static gX_I1 gX_Agent_LineTooLong(const gX_I8 *line, size_t length)
{
    if (length <= GX_AGENT_CHANNEL_MAX_LINE) return 0;
    if (length == GX_AGENT_CHANNEL_MAX_LINE + 1
        && line[length - 1] == '\r')
        return 0;
    return 1;
}

#define GX_AGENT_TRANSPORT_NONE 0
#define GX_AGENT_TRANSPORT_STDIO 1
#define GX_AGENT_TRANSPORT_LOCAL 2

typedef struct gX_AgentSession {
    gX_I1 subscribed;
    gX_I1 exitRequested;
    gX_I32 minLevel;
    gX_I32 capability;
    gX_U64 requestSeq;
} gX_AgentSession;

typedef gX_I0 (*gX_AgentEmitFn)(gX_I0 *context, struct json_object *object);

typedef struct gX_AgentEmitter {
    gX_AgentEmitFn emit;
    gX_I0 *context;
    gX_I1 channelActive;
    const gX_I8 *transport;
    //[ai: idea=GX-I340] 1-based local client slot (0 for stdio).
    gX_I32 client;
} gX_AgentEmitter;

typedef struct gX_AgentChannel {
    gX_I1 active;
    gX_I1 eof;
    gX_I1 writeFailed;
    gX_I1 discarding;
    gX_AgentSession session;
    gX_I8 *input;
    size_t inputLength;
    size_t inputCapacity;
} gX_AgentChannel;

typedef struct gX_AgentLocalClient {
    gX_I1 used;
    gX_I32 slot;
    gX_I1 dead;
    gX_I1 writeFailed;
    gX_I1 readEof;
    gX_I1 flushClose;
    gX_I1 discarding;
    gX_AgentSession session;
    gX_I8 input[GX_AGENT_CHANNEL_MAX_LINE + 3];
    size_t inputLength;
    gX_I8 outbox[GX_AGENT_LOCAL_OUTBOX_BYTES];
    size_t outLength;
    size_t outOffset;
#if defined(_WIN32)
    HANDLE pipe;
#else
    gX_I32 fd;
#endif
} gX_AgentLocalClient;

typedef struct gX_AgentLocalState {
    gX_I1 active;
    gX_I1 exitRequested;
    gX_I32 capability;
    gX_I32 nextClient;
#if defined(_WIN32)
    HANDLE listener;
    gX_I8 endpoint[256];
#else
    gX_I32 listener;
    gX_I1 socketOwned;
    dev_t socketDev;
    ino_t socketIno;
    gX_I8 endpoint[128];
#endif
    gX_AgentLocalClient clients[GX_AGENT_LOCAL_MAX_CLIENTS];
} gX_AgentLocalState;

static gX_AgentChannel gX_AgentChannelState;
static gX_AgentLocalState gX_AgentLocalChannelState;
static gX_I32 gX_AgentActiveTransport = GX_AGENT_TRANSPORT_NONE;

static gX_I1 gX_Agent_ChannelIsActive(gX_I0)
{
    return gX_AgentActiveTransport != GX_AGENT_TRANSPORT_NONE;
}

//[ai: idea=GX-I338] transport names are platform-specific for the local channel.
static const gX_I8 *gX_Agent_LocalTransportName(gX_I0)
{
#if defined(_WIN32)
    return (const gX_I8 *)"windows-pipe";
#else
    return (const gX_I8 *)"unix-socket";
#endif
}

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

static gX_I0 gX_Agent_StdioEmit(gX_I0 *context, struct json_object *object)
{
    (void)context;
    gX_Agent_ChannelEmit(object);
}

static struct json_object *gX_Agent_MakeReady(gX_I32 capability,
    const gX_I8 *transport)
{
    struct json_object *ready = json_object_new_object();
    if (!ready) return NULL;
    json_object_object_add(ready, "schema",
        json_object_new_int(GX_AGENT_PROTOCOL_SCHEMA));
    gX_Agent_AddString(ready, "type", (const gX_I8 *)"ready");
    json_object_object_add(ready, "result", gX_Agent_ResultHello());
    json_object_object_add(ready, "subscribed", json_object_new_boolean(0));
    json_object_object_add(ready, "events", json_object_new_boolean(1));
    gX_Agent_AddString(ready, "capability",
        gX_AgentCapabilityName(capability));
    json_object_object_add(ready, "writable",
        json_object_new_boolean(capability >= GX_AGENT_CAP_AUTHOR ? 1 : 0));
    gX_Agent_AddString(ready, "transport", transport);
    //[ai: idea=GX-I338] additive provider availability on ready.
    json_object_object_add(ready, "providerAvailable",
        json_object_new_boolean(gX_Agent_ProviderAvailable() ? 1 : 0));
    return ready;
}

static gX_I0 gX_Agent_SessionReject(const gX_AgentEmitter *emitter,
    const gX_I8 *id, const gX_I8 *command, const gX_I8 *code,
    const gX_I8 *message)
{
    if (!emitter || !emitter->emit) return;
    emitter->emit(emitter->context,
        gX_Agent_MakeResponse(id, command, NULL, code, message));
}

static gX_I0 gX_Agent_SessionEmitResult(const gX_AgentEmitter *emitter,
    const gX_I8 *id, const gX_I8 *command, struct json_object *result,
    const gX_I8 *errorCode, const gX_I8 *errorMessage)
{
    if (!emitter || !emitter->emit) {
        if (result) json_object_put(result);
        return;
    }
    emitter->emit(emitter->context,
        gX_Agent_MakeResponse(id, command, result, errorCode,
            errorCode ? errorMessage : NULL));
}

//[ai: idea=GX-I338] shared request-line validation and command dispatch for
//   stdio and local sessions; all mutable state lives in the session.
static gX_I0 gX_Agent_SessionProcessLine(gX_AgentSession *session,
    const gX_AgentEmitter *emitter, const gX_I8 *line, size_t length)
{
    while (length > 0 && (line[length - 1] == '\n'
            || line[length - 1] == '\r'))
        length--;
    if (length == 0) return;
    if (memchr(line, '\0', length) != NULL
        || gX_Agent_HasEscapedNul(line, length)) {
        gX_Agent_SessionReject(emitter, (const gX_I8 *)"input",
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_json",
            (const gX_I8 *)"request line contains a NUL byte");
        return;
    }
    if (!gX_Agent_Utf8Valid((const gX_I8 *)line, length)) {
        gX_Agent_SessionReject(emitter, (const gX_I8 *)"input",
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_json",
            (const gX_I8 *)"request line is not valid UTF-8");
        return;
    }
    gX_I8 *copy = (gX_I8 *)malloc(length + 1);
    if (!copy) {
        gX_Agent_SessionReject(emitter, (const gX_I8 *)"input",
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"internal_error",
            (const gX_I8 *)"request allocation failed");
        return;
    }
    memcpy(copy, line, length);
    copy[length] = '\0';
    session->requestSeq++;
    gX_I8 defaultId[64];
    snprintf((char *)defaultId, sizeof(defaultId), "req-%llu",
        (unsigned long long)session->requestSeq);
    struct json_object *root = json_object_from_string((const char *)copy);
    free(copy);
    if (!root) {
        gX_Agent_SessionReject(emitter, defaultId,
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_json",
            (const gX_I8 *)"request line is not valid JSON");
        return;
    }
    //[ai: idea=GX-I338] recursively reject invalid strings and keys in requests.
    if (!json_object_strict_valid(root)) {
        gX_Agent_SessionReject(emitter, defaultId,
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_json",
            (const gX_I8 *)"request line contains invalid string data");
        json_object_put(root);
        return;
    }
    if (json_object_get_type(root) != json_type_object) {
        gX_Agent_SessionReject(emitter, defaultId,
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_schema",
            (const gX_I8 *)"request root must be an object");
        json_object_put(root);
        return;
    }
    struct json_object *schema = NULL;
    if (!gX_Agent_ObjectField(root, "schema", &schema)
        || json_object_get_type(schema) != json_type_int
        || json_object_get_int(schema) != GX_AGENT_PROTOCOL_SCHEMA) {
        gX_Agent_SessionReject(emitter, defaultId,
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_schema",
            (const gX_I8 *)"unsupported schema; expected 1");
        json_object_put(root);
        return;
    }
    struct json_object *command = NULL;
    if (!gX_Agent_ObjectField(root, "command", &command)
        || !gX_Agent_StringValid(command, 0)) {
        gX_Agent_SessionReject(emitter, defaultId,
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"invalid_schema",
            (const gX_I8 *)"command must be a non-empty string");
        json_object_put(root);
        return;
    }
    gX_AgentItem item;
    memset(&item, 0, sizeof(item));
    if (!gX_Agent_CopyText(item.command, sizeof(item.command),
            (const gX_I8 *)json_object_get_string(command))) {
        gX_Agent_SessionReject(emitter, defaultId,
            (const gX_I8 *)"agent.channel",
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
            gX_Agent_SessionReject(emitter, defaultId,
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
            gX_Agent_SessionReject(emitter, item.id, item.command,
                (const gX_I8 *)"invalid_argument",
                (const gX_I8 *)"args must be an object");
            json_object_put(root);
            return;
        }
    }
    gX_AgentRequestContext context;
    context.capability = session->capability;
    context.channelActive = emitter ? emitter->channelActive : 0;
    context.transport = emitter ? emitter->transport : NULL;
    context.client = emitter ? emitter->client : 0;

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
                    gX_Agent_AuditRecord(&context, &item, 0,
                        (const gX_I8 *)"invalid_argument");
                    gX_Agent_SessionReject(emitter, item.id, item.command,
                        (const gX_I8 *)"invalid_argument",
                        (const gX_I8 *)"subscribe level must be a string or integer");
                    json_object_put(root);
                    return;
                }
                if (level < gX_LOG_ALL || level > gX_LOG_NONE) {
                    gX_Agent_AuditRecord(&context, &item, 0,
                        (const gX_I8 *)"invalid_argument");
                    gX_Agent_SessionReject(emitter, item.id, item.command,
                        (const gX_I8 *)"invalid_argument",
                        (const gX_I8 *)"subscribe level is not a known log level");
                    json_object_put(root);
                    return;
                }
            }
        }
        session->subscribed = 1;
        session->minLevel = level;
        struct json_object *result = json_object_new_object();
        json_object_object_add(result, "subscribed",
            json_object_new_boolean(1));
        gX_Agent_AddString(result, "level", gX_Agent_LevelName(level));
        json_object_object_add(result, "levelNumber",
            json_object_new_int(level));
        gX_Agent_AuditRecord(&context, &item, 1, NULL);
        gX_Agent_SessionEmitResult(emitter, item.id, item.command, result,
            NULL, NULL);
        json_object_put(root);
        return;
    }
    if (strcmp((const char *)item.command, "unsubscribe") == 0) {
        session->subscribed = 0;
        struct json_object *result = json_object_new_object();
        json_object_object_add(result, "subscribed",
            json_object_new_boolean(0));
        gX_Agent_AuditRecord(&context, &item, 1, NULL);
        gX_Agent_SessionEmitResult(emitter, item.id, item.command, result,
            NULL, NULL);
        json_object_put(root);
        return;
    }
    if (strcmp((const char *)item.command, "shutdown") == 0) {
        struct json_object *result = json_object_new_object();
        json_object_object_add(result, "shutdown",
            json_object_new_boolean(1));
        json_object_object_add(result, "frame",
            json_object_new_int64((int64_t)maindata.frameCount));
        gX_Agent_AuditRecord(&context, &item, 1, NULL);
        gX_Agent_SessionEmitResult(emitter, item.id, item.command, result,
            NULL, NULL);
        session->exitRequested = 1;
        maindata.loop = false;
        json_object_put(root);
        return;
    }

    const gX_I8 *errorCode = NULL;
    gX_I8 errorMessage[192];
    struct json_object *result = gX_Agent_Execute(&item, 1, &context,
        &errorCode, errorMessage, sizeof(errorMessage));
    gX_Agent_AuditRecord(&context, &item,
        result != NULL && errorCode == NULL, errorCode);
    gX_Agent_SessionEmitResult(emitter, item.id, item.command, result,
        errorCode, errorCode ? errorMessage : NULL);
    json_object_put(root);
}

//[ai: idea=GX-I338] local channel: bounded per-client sessions and outboxes.
static gX_I0 gX_Agent_LocalResetState(gX_AgentLocalState *local)
{
    memset(local, 0, sizeof(*local));
#if defined(_WIN32)
    local->listener = INVALID_HANDLE_VALUE;
    for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++)
        local->clients[i].pipe = INVALID_HANDLE_VALUE;
#else
    local->listener = -1;
    for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++)
        local->clients[i].fd = -1;
#endif
}

static gX_I0 gX_Agent_LocalResetClient(gX_AgentLocalState *local,
    gX_AgentLocalClient *client)
{
    memset(client, 0, sizeof(*client));
#if defined(_WIN32)
    client->pipe = INVALID_HANDLE_VALUE;
#else
    client->fd = -1;
#endif
    client->used = 1;
    client->slot = (gX_I32)(client - local->clients);
    client->session.minLevel = gX_LOG_NOTICE;
    client->session.capability = local->capability;
}

static gX_I1 gX_Agent_LocalQueueLine(gX_AgentLocalClient *client,
    const gX_I8 *text, size_t length)
{
    if (!client || !client->used || client->dead
        || client->writeFailed) return 0;
    if (!text) {
        client->dead = 1;
        return 0;
    }
    if (client->outLength == 0) client->outOffset = 0;
    if (length >= sizeof(client->outbox)) {
        client->dead = 1;
        return 0;
    }
    size_t needed = length + 1;
    if (client->outOffset > 0
        && client->outOffset + client->outLength + needed
            > sizeof(client->outbox)) {
        memmove(client->outbox, client->outbox + client->outOffset,
            client->outLength);
        client->outOffset = 0;
    }
    if (client->outLength > sizeof(client->outbox) - needed) {
        client->dead = 1;
        return 0;
    }
    memcpy(client->outbox + client->outOffset + client->outLength, text,
        length);
    client->outbox[client->outOffset + client->outLength + length] = '\n';
    client->outLength += needed;
    return 1;
}

static gX_I0 gX_Agent_LocalEmitObject(gX_I0 *context,
    struct json_object *object)
{
    gX_AgentLocalClient *client = (gX_AgentLocalClient *)context;
    if (!object) {
        if (client) client->dead = 1;
        return;
    }
    if (!client || !client->used || client->dead
        || client->writeFailed) {
        json_object_put(object);
        return;
    }
    const char *text = json_object_to_json_string_ext(object,
        JSON_C_TO_STRING_PLAIN);
    if (!text || strcmp(text, "null") == 0) {
        json_object_put(object);
        client->dead = 1;
        return;
    }
    gX_Agent_LocalQueueLine(client, (const gX_I8 *)text, strlen(text));
    json_object_put(object);
}

static gX_I0 gX_Agent_LocalSendReady(gX_AgentLocalClient *client)
{
    gX_Agent_LocalEmitObject((gX_I0 *)client,
        gX_Agent_MakeReady(client->session.capability,
            gX_Agent_LocalTransportName()));
}

#if defined(_WIN32)
static gX_I1 gX_Agent_LocalValidWindowsEndpoint(const gX_I8 *endpoint)
{
    static const gX_I8 prefix[] = "\\\\.\\pipe\\";
    if (!endpoint || !endpoint[0]) return 0;
    size_t prefixLength = sizeof(prefix) - 1;
    if (strncmp((const char *)endpoint, (const char *)prefix,
            prefixLength) != 0)
        return 0;
    size_t length = strlen((const char *)endpoint);
    if (length <= prefixLength || length >= 256) return 0;
    return 1;
}

static HANDLE gX_Agent_LocalCreatePipe(gX_AgentLocalState *local,
    gX_I1 firstInstance)
{
    PSECURITY_DESCRIPTOR descriptor = NULL;
    if (!ConvertStringSecurityDescriptorToSecurityDescriptorA(
            "D:P(A;;GA;;;OW)", SDDL_REVISION_1, &descriptor, NULL))
        return INVALID_HANDLE_VALUE;
    SECURITY_ATTRIBUTES attributes;
    memset(&attributes, 0, sizeof(attributes));
    attributes.nLength = sizeof(attributes);
    attributes.lpSecurityDescriptor = descriptor;
    attributes.bInheritHandle = FALSE;
    DWORD openMode = PIPE_ACCESS_DUPLEX;
    if (firstInstance) openMode |= FILE_FLAG_FIRST_PIPE_INSTANCE;
    DWORD pipeMode = PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_NOWAIT;
#ifdef PIPE_REJECT_REMOTE_CLIENTS
    pipeMode |= PIPE_REJECT_REMOTE_CLIENTS;
#endif
    HANDLE pipe = CreateNamedPipeA((const char *)local->endpoint,
        openMode, pipeMode, GX_AGENT_LOCAL_MAX_CLIENTS + 1, 4096, 4096,
        0, &attributes);
    LocalFree(descriptor);
    if (pipe == INVALID_HANDLE_VALUE) return INVALID_HANDLE_VALUE;
    SetHandleInformation(pipe, HANDLE_FLAG_INHERIT, 0);
    return pipe;
}

static gX_I32 gX_Agent_LocalStartPlatform(gX_AgentLocalState *local,
    const gX_I8 *endpoint)
{
    if (!gX_Agent_LocalValidWindowsEndpoint(endpoint)) return 1;
    size_t length = strlen((const char *)endpoint);
    memcpy(local->endpoint, endpoint, length + 1);
    local->listener = gX_Agent_LocalCreatePipe(local, 1);
    if (local->listener == INVALID_HANDLE_VALUE) return 1;
    return 0;
}
#else
static gX_I1 gX_Agent_LocalWouldBlock(gX_I0)
{
#if defined(EWOULDBLOCK) && EWOULDBLOCK != EAGAIN
    return (errno == EAGAIN || errno == EWOULDBLOCK) ? 1 : 0;
#else
    return errno == EAGAIN ? 1 : 0;
#endif
}

static gX_I32 gX_Agent_LocalSetNonblockingCloexec(gX_I32 fd)
{
    gX_I32 flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0) return 1;
    if (fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) return 1;
    gX_I32 descriptorFlags = fcntl(fd, F_GETFD, 0);
    if (descriptorFlags < 0) return 1;
    if (fcntl(fd, F_SETFD, descriptorFlags | FD_CLOEXEC) < 0) return 1;
    return 0;
}

static gX_I0 gX_Agent_LocalUnlinkMatch(const gX_I8 *endpoint, dev_t dev,
    ino_t ino)
{
    struct stat check;
    if (!endpoint || !endpoint[0]) return;
    if (lstat((const char *)endpoint, &check) != 0) return;
    if (!S_ISSOCK(check.st_mode)) return;
    if (check.st_uid != geteuid()) return;
    if (check.st_dev != dev || check.st_ino != ino) return;
    unlink((const char *)endpoint);
}

static gX_I1 gX_Agent_LocalParentDir(const gX_I8 *endpoint, gX_I8 *parent,
    size_t parentSize)
{
    const gX_I8 *slash = (const gX_I8 *)strrchr((const char *)endpoint, '/');
    if (!slash) {
        if (parentSize < 2) return 0;
        parent[0] = '.';
        parent[1] = '\0';
        return 1;
    }
    size_t length = (size_t)(slash - endpoint);
    if (length == 0) {
        if (parentSize < 2) return 0;
        parent[0] = '/';
        parent[1] = '\0';
        return 1;
    }
    if (length + 1 > parentSize) return 0;
    memcpy(parent, endpoint, length);
    parent[length] = '\0';
    return 1;
}

static gX_I1 gX_Agent_LocalStaleSocket(const gX_I8 *endpoint)
{
    struct sockaddr_un address;
    memset(&address, 0, sizeof(address));
    address.sun_family = AF_UNIX;
    size_t length = strlen((const char *)endpoint);
    memcpy(address.sun_path, endpoint, length + 1);
    gX_I32 probe = socket(AF_UNIX, SOCK_STREAM, 0);
    if (probe < 0) return 0;
    gX_I32 flags = fcntl(probe, F_GETFL, 0);
    if (flags < 0 || fcntl(probe, F_SETFL, flags | O_NONBLOCK) < 0) {
        close(probe);
        return 0;
    }
    gX_I32 result = connect(probe, (struct sockaddr *)&address,
        (socklen_t)sizeof(address));
    gX_I32 saved = errno;
    close(probe);
    if (result == 0) return 0;
    return (saved == ECONNREFUSED || saved == ENOENT) ? 1 : 0;
}

static gX_I32 gX_Agent_LocalLockEndpoint(const gX_I8 *endpoint)
{
    gX_I8 lockPath[512];
    int written = snprintf((char *)lockPath, sizeof(lockPath),
        "%s.lock", (const char *)endpoint);
    if (written < 0 || (size_t)written >= sizeof(lockPath)) return -1;
    int flags = O_CREAT | O_RDWR;
#ifdef O_CLOEXEC
    flags |= O_CLOEXEC;
#endif
#ifdef O_NOFOLLOW
    flags |= O_NOFOLLOW;
#endif
    gX_I32 lockFd = open((const char *)lockPath, flags, 0600);
    if (lockFd < 0) return -1;
    struct stat lockStat;
    if (fstat(lockFd, &lockStat) != 0 || !S_ISREG(lockStat.st_mode)
        || lockStat.st_uid != geteuid()) {
        close(lockFd);
        return -1;
    }
    if (fchmod(lockFd, 0600) != 0) {
        close(lockFd);
        return -1;
    }
    struct flock lock;
    memset(&lock, 0, sizeof(lock));
    lock.l_type = F_WRLCK;
    lock.l_whence = SEEK_SET;
    lock.l_start = 0;
    lock.l_len = 0;
    if (fcntl(lockFd, F_SETLK, &lock) != 0) {
        close(lockFd);
        return -1;
    }
    return lockFd;
}

static gX_I32 gX_Agent_LocalStartPlatform(gX_AgentLocalState *local,
    const gX_I8 *endpoint)
{
    if (!endpoint || !endpoint[0]) return 1;
    size_t length = strlen((const char *)endpoint);
    if (length >= sizeof(((struct sockaddr_un *)0)->sun_path)) return 1;
    if (endpoint[length - 1] == '/') return 1;
    gX_I8 parent[4096];
    if (!gX_Agent_LocalParentDir(endpoint, parent, sizeof(parent))) return 1;
    struct stat parentStat;
    if (stat((const char *)parent, &parentStat) != 0) return 1;
    if (!S_ISDIR(parentStat.st_mode)) return 1;
    if (parentStat.st_uid != geteuid()) return 1;
    if ((parentStat.st_mode & 0022) != 0) return 1;
    gX_I32 lockFd = gX_Agent_LocalLockEndpoint(endpoint);
    if (lockFd < 0) return 1;
    gX_I32 listener = -1;
    gX_I32 result = 1;
    struct stat bound;
    memset(&bound, 0, sizeof(bound));
    struct stat existing;
    if (lstat((const char *)endpoint, &existing) == 0) {
        if (!S_ISSOCK(existing.st_mode)
            || existing.st_uid != geteuid()
            || !gX_Agent_LocalStaleSocket(endpoint))
            goto done;
        struct stat recheck;
        if (lstat((const char *)endpoint, &recheck) == 0) {
            if (!S_ISSOCK(recheck.st_mode)
                || recheck.st_uid != geteuid()
                || recheck.st_dev != existing.st_dev
                || recheck.st_ino != existing.st_ino)
                goto done;
            if (unlink((const char *)endpoint) != 0 && errno != ENOENT)
                goto done;
        } else if (errno != ENOENT) {
            goto done;
        }
    } else if (errno != ENOENT) {
        goto done;
    }
    listener = socket(AF_UNIX, SOCK_STREAM, 0);
    if (listener < 0) goto done;
    if (gX_Agent_LocalSetNonblockingCloexec(listener) != 0) goto done;
    struct sockaddr_un address;
    memset(&address, 0, sizeof(address));
    address.sun_family = AF_UNIX;
    memcpy(address.sun_path, endpoint, length + 1);
    mode_t previousMask = umask(0077);
    gX_I32 bindResult = bind(listener, (struct sockaddr *)&address,
        (socklen_t)sizeof(address));
    gX_I32 bindError = errno;
    umask(previousMask);
    errno = bindError;
    if (bindResult != 0) goto done;
    if (lstat((const char *)endpoint, &bound) != 0
        || !S_ISSOCK(bound.st_mode) || bound.st_uid != geteuid()) {
        if (bound.st_dev != 0 || bound.st_ino != 0)
            gX_Agent_LocalUnlinkMatch(endpoint, bound.st_dev, bound.st_ino);
        goto done;
    }
    if (chmod((const char *)endpoint, 0600) != 0
        || listen(listener, GX_AGENT_LOCAL_MAX_CLIENTS) != 0) {
        gX_Agent_LocalUnlinkMatch(endpoint, bound.st_dev, bound.st_ino);
        goto done;
    }
    local->listener = listener;
    listener = -1;
    local->socketOwned = 1;
    local->socketDev = bound.st_dev;
    local->socketIno = bound.st_ino;
    memcpy(local->endpoint, endpoint, length + 1);
    result = 0;
done:
    if (listener >= 0) close(listener);
    close(lockFd);
    return result;
}
#endif

static gX_I0 gX_Agent_LocalAccept(gX_AgentLocalState *local)
{
#if defined(_WIN32)
    for (;;) {
        gX_I32 active = 0;
        for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++)
            if (local->clients[i].used) active++;
        if (active >= GX_AGENT_LOCAL_MAX_CLIENTS) break;
        if (local->listener == INVALID_HANDLE_VALUE) {
            local->listener = gX_Agent_LocalCreatePipe(local, 0);
            if (local->listener == INVALID_HANDLE_VALUE) break;
        }
        if (!ConnectNamedPipe(local->listener, NULL)) {
            DWORD error = GetLastError();
            if (error == ERROR_NO_DATA) {
                DisconnectNamedPipe(local->listener);
                continue;
            }
            if (error != ERROR_PIPE_CONNECTED) break;
        }
        gX_AgentLocalClient *client = NULL;
        for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++) {
            if (!local->clients[i].used) {
                client = &local->clients[i];
                break;
            }
        }
        if (!client) break;
        HANDLE pipe = local->listener;
        local->listener = INVALID_HANDLE_VALUE;
        gX_Agent_LocalResetClient(local, client);
        client->pipe = pipe;
        gX_Agent_LocalSendReady(client);
        local->listener = gX_Agent_LocalCreatePipe(local, 0);
        if (local->listener == INVALID_HANDLE_VALUE) break;
    }
#else
    for (;;) {
        gX_I32 active = 0;
        for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++)
            if (local->clients[i].used) active++;
        if (active >= GX_AGENT_LOCAL_MAX_CLIENTS) break;
        gX_I32 fd = accept(local->listener, NULL, NULL);
        if (fd < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (gX_Agent_LocalSetNonblockingCloexec(fd) != 0) {
            close(fd);
            continue;
        }
        gX_AgentLocalClient *client = NULL;
        for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++) {
            if (!local->clients[i].used) {
                client = &local->clients[i];
                break;
            }
        }
        if (!client) {
            close(fd);
            break;
        }
        gX_Agent_LocalResetClient(local, client);
        client->fd = fd;
        gX_Agent_LocalSendReady(client);
    }
#endif
}

static gX_I32 gX_Agent_LocalReadClient(gX_AgentLocalClient *client,
    gX_I8 *buffer, size_t capacity, gX_I1 *eof)
{
#if defined(_WIN32)
    if (client->pipe == INVALID_HANDLE_VALUE) {
        *eof = 1;
        return 0;
    }
    DWORD available = 0;
    if (!PeekNamedPipe(client->pipe, NULL, 0, NULL, &available, NULL)) {
        DWORD error = GetLastError();
        if (error == ERROR_BROKEN_PIPE || error == ERROR_PIPE_NOT_CONNECTED
            || error == ERROR_NO_DATA)
            *eof = 1;
        return 0;
    }
    if (available == 0) return 0;
    DWORD want = available < capacity ? available : (DWORD)capacity;
    DWORD got = 0;
    if (!ReadFile(client->pipe, buffer, want, &got, NULL)) {
        DWORD error = GetLastError();
        if (error == ERROR_BROKEN_PIPE || error == ERROR_PIPE_NOT_CONNECTED
            || error == ERROR_NO_DATA)
            *eof = 1;
        return 0;
    }
    if (got == 0) *eof = 1;
    return (gX_I32)got;
#else
    for (;;) {
        ssize_t count = recv(client->fd, buffer, capacity, 0);
        if (count > 0) return (gX_I32)count;
        if (count == 0) {
            *eof = 1;
            return 0;
        }
        if (errno == EINTR) continue;
        if (gX_Agent_LocalWouldBlock()) return 0;
        *eof = 1;
        return 0;
    }
#endif
}

static gX_I0 gX_Agent_LocalFlushClient(gX_AgentLocalClient *client)
{
#if defined(_WIN32)
    while (client->used && !client->dead && client->outLength > 0) {
        if (client->pipe == INVALID_HANDLE_VALUE) {
            client->writeFailed = 1;
            client->outLength = 0;
            client->outOffset = 0;
            break;
        }
        DWORD written = 0;
        if (!WriteFile(client->pipe,
                client->outbox + client->outOffset,
                (DWORD)client->outLength, &written, NULL)) {
            DWORD error = GetLastError();
            if (error == ERROR_IO_PENDING || error == ERROR_PIPE_BUSY)
                break;
            client->writeFailed = 1;
            client->outLength = 0;
            client->outOffset = 0;
            break;
        }
        if (written == 0) break;
        client->outOffset += (size_t)written;
        client->outLength -= (size_t)written;
        if (client->outLength == 0) client->outOffset = 0;
    }
#else
    while (client->used && !client->dead && client->outLength > 0) {
        ssize_t written;
#ifdef MSG_NOSIGNAL
        written = send(client->fd, client->outbox + client->outOffset,
            client->outLength, MSG_NOSIGNAL);
#else
        written = write(client->fd, client->outbox + client->outOffset,
            client->outLength);
#endif
        if (written > 0) {
            client->outOffset += (size_t)written;
            client->outLength -= (size_t)written;
            if (client->outLength == 0) client->outOffset = 0;
            continue;
        }
        if (written == 0) {
            client->writeFailed = 1;
            client->outLength = 0;
            client->outOffset = 0;
            break;
        }
        if (errno == EINTR) continue;
        if (gX_Agent_LocalWouldBlock()) break;
        client->writeFailed = 1;
        client->outLength = 0;
        client->outOffset = 0;
        break;
    }
#endif
}

static gX_I0 gX_Agent_LocalCloseClient(gX_AgentLocalClient *client)
{
#if defined(_WIN32)
    if (client->used && client->pipe != INVALID_HANDLE_VALUE) {
        DisconnectNamedPipe(client->pipe);
        CloseHandle(client->pipe);
    }
    memset(client, 0, sizeof(*client));
    client->pipe = INVALID_HANDLE_VALUE;
#else
    if (client->used && client->fd >= 0) close(client->fd);
    memset(client, 0, sizeof(*client));
    client->fd = -1;
#endif
}

//[ai: idea=GX-I338] one line per client turn; EOF drains the final line.
static gX_I32 gX_Agent_LocalProcessOne(gX_AgentLocalClient *client)
{
    gX_AgentEmitter emitter;
    emitter.emit = gX_Agent_LocalEmitObject;
    emitter.context = (gX_I0 *)client;
    emitter.channelActive = 1;
    emitter.transport = gX_Agent_LocalTransportName();
    emitter.client = client->slot + 1;
    gX_I8 *newline = NULL;
    for (size_t i = 0; i < client->inputLength; i++) {
        if (client->input[i] == '\n') {
            newline = &client->input[i];
            break;
        }
    }
    if (newline) {
        size_t lineLength = (size_t)(newline - client->input);
        if (client->discarding) {
            client->discarding = 0;
        } else if (gX_Agent_LineTooLong(client->input, lineLength)) {
            gX_Agent_SessionReject(&emitter, (const gX_I8 *)"input",
                (const gX_I8 *)"agent.channel",
                (const gX_I8 *)"line_too_long",
                (const gX_I8 *)"request line exceeds limit");
        } else {
            gX_Agent_SessionProcessLine(&client->session, &emitter,
                client->input, lineLength);
        }
        size_t remaining = client->inputLength - (lineLength + 1);
        if (remaining > 0)
            memmove(client->input, newline + 1, remaining);
        client->inputLength = remaining;
        return 1;
    }
    if (client->discarding) {
        client->inputLength = 0;
        return 0;
    }
    if (gX_Agent_LineTooLong(client->input, client->inputLength)) {
        client->discarding = 1;
        client->inputLength = 0;
        gX_Agent_SessionReject(&emitter, (const gX_I8 *)"input",
            (const gX_I8 *)"agent.channel",
            (const gX_I8 *)"line_too_long",
            (const gX_I8 *)"request line exceeds limit");
        return 1;
    }
    if (client->readEof && client->inputLength > 0) {
        gX_Agent_SessionProcessLine(&client->session, &emitter,
            client->input, client->inputLength);
        client->inputLength = 0;
        return 1;
    }
    return 0;
}

static gX_I0 gX_Agent_LocalUpdate(gX_I0)
{
    gX_AgentLocalState *local = &gX_AgentLocalChannelState;
    if (!local->active) return;
    gX_Agent_LocalAccept(local);
    for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++) {
        gX_AgentLocalClient *client = &local->clients[i];
        if (!client->used || client->dead || client->readEof) continue;
        while (client->inputLength < sizeof(client->input)) {
            gX_I1 eof = 0;
            gX_I32 got = gX_Agent_LocalReadClient(client,
                client->input + client->inputLength,
                sizeof(client->input) - client->inputLength, &eof);
            if (got > 0) {
                client->inputLength += (size_t)got;
                continue;
            }
            if (eof) client->readEof = 1;
            break;
        }
    }
    gX_I32 budget = GX_AGENT_CHANNEL_LINES_PER_UPDATE;
    gX_I1 progress = 1;
    while (budget > 0 && progress && !local->exitRequested) {
        progress = 0;
        for (gX_I32 step = 0; step < GX_AGENT_LOCAL_MAX_CLIENTS; step++) {
            if (budget <= 0 || local->exitRequested) break;
            gX_I32 index = local->nextClient;
            local->nextClient = (local->nextClient + 1)
                % GX_AGENT_LOCAL_MAX_CLIENTS;
            gX_AgentLocalClient *client = &local->clients[index];
            if (!client->used || client->dead) continue;
            if (client->readEof && client->inputLength == 0) continue;
            gX_I32 processed = gX_Agent_LocalProcessOne(client);
            if (processed > 0) {
                budget--;
                progress = 1;
                if (client->session.exitRequested) {
                    local->exitRequested = 1;
                    maindata.loop = false;
                    break;
                }
            }
        }
    }
    for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++) {
        gX_AgentLocalClient *client = &local->clients[i];
        if (!client->used || client->dead) continue;
        if (client->readEof && client->inputLength == 0) {
            client->discarding = 0;
            client->flushClose = 1;
        }
    }
    for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++) {
        gX_AgentLocalClient *client = &local->clients[i];
        if (!client->used || client->dead || client->writeFailed) continue;
        gX_Agent_LocalFlushClient(client);
    }
    for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++) {
        gX_AgentLocalClient *client = &local->clients[i];
        if (!client->used) continue;
        gX_I1 closeClient = 0;
        if (client->dead) closeClient = 1;
        else if (client->writeFailed && client->inputLength == 0)
            closeClient = 1;
        else if (client->flushClose && client->outLength == 0)
            closeClient = 1;
        if (closeClient) gX_Agent_LocalCloseClient(client);
    }
}

static gX_I0 gX_Agent_LocalStop(gX_I0)
{
    gX_AgentLocalState *local = &gX_AgentLocalChannelState;
    for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++) {
        if (local->clients[i].used)
            gX_Agent_LocalCloseClient(&local->clients[i]);
    }
#if defined(_WIN32)
    if (local->listener != INVALID_HANDLE_VALUE)
        CloseHandle(local->listener);
#else
    if (local->listener >= 0) close(local->listener);
    if (local->socketOwned) {
        gX_Agent_LocalUnlinkMatch(local->endpoint, local->socketDev,
            local->socketIno);
        local->socketOwned = 0;
    }
#endif
    gX_Agent_LocalResetState(local);
}

//[ai: idea=GX-I338] log tap queues structured events only into eligible
//   per-client outboxes; local sockets are written later by ChannelUpdate on
//   the main thread. Engine logging is main-thread oriented, so no locks are
//   introduced here and worker-thread emission remains out of scope.
static gX_I0 gX_Agent_ChannelLogTap(gX_I32 module, gX_I32 logType,
    const gX_I8 *levelName, const gX_I8 *section, const gX_I8 *event,
    const gX_I8 *fields, const gX_I8 *message, const gX_I8 *sourceFile,
    gX_I32 sourceLine, const gX_I8 *function, gX_U64 seq, gX_U64 frame,
    gX_I1 truncated)
{
    if (gX_AgentActiveTransport == GX_AGENT_TRANSPORT_NONE) return;
    gX_AgentChannel *channel = &gX_AgentChannelState;
    gX_AgentLocalState *local = &gX_AgentLocalChannelState;
    gX_I1 stdio = gX_AgentActiveTransport == GX_AGENT_TRANSPORT_STDIO;
    if (stdio && (!channel->active || !channel->session.subscribed)) return;
    if (!stdio && !local->active) return;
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
    if (stdio) {
        if (severity < channel->session.minLevel) return;
    } else {
        gX_I1 eligible = 0;
        for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++) {
            gX_AgentLocalClient *client = &local->clients[i];
            if (client->used && !client->dead && !client->writeFailed
                && client->session.subscribed
                && severity >= client->session.minLevel) {
                eligible = 1;
                break;
            }
        }
        if (!eligible) return;
    }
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
    if (stdio) {
        gX_Agent_ChannelEmit(root);
        return;
    }
    const char *text = json_object_to_json_string_ext(root,
        JSON_C_TO_STRING_PLAIN);
    if (!text || strcmp(text, "null") == 0) {
        json_object_put(root);
        return;
    }
    size_t length = strlen(text);
    for (gX_I32 i = 0; i < GX_AGENT_LOCAL_MAX_CLIENTS; i++) {
        gX_AgentLocalClient *client = &local->clients[i];
        if (!client->used || client->dead || client->writeFailed
            || !client->session.subscribed
            || severity < client->session.minLevel)
            continue;
        gX_Agent_LocalQueueLine(client, (const gX_I8 *)text, length);
    }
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
    gX_AgentEmitter emitter;
    emitter.emit = gX_Agent_StdioEmit;
    emitter.context = NULL;
    emitter.channelActive = 1;
    emitter.transport = (const gX_I8 *)"stdio-jsonl";
    emitter.client = 0;
    while (*budget > 0 && !channel->session.exitRequested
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
            if (gX_Agent_LineTooLong(channel->input, channel->inputLength)) {
                channel->discarding = 1;
                channel->inputLength = 0;
                gX_Agent_SessionReject(&emitter, (const gX_I8 *)"input",
                    (const gX_I8 *)"agent.channel",
                    (const gX_I8 *)"line_too_long",
                    (const gX_I8 *)"request line exceeds limit");
                break;
            }
            if (channel->eof && channel->inputLength > 0) {
                gX_Agent_SessionProcessLine(&channel->session, &emitter,
                    channel->input, channel->inputLength);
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
            if (gX_Agent_LineTooLong(channel->input, lineLength)) {
                gX_Agent_SessionReject(&emitter, (const gX_I8 *)"input",
                    (const gX_I8 *)"agent.channel",
                    (const gX_I8 *)"line_too_long",
                    (const gX_I8 *)"request line exceeds limit");
            } else {
                gX_Agent_SessionProcessLine(&channel->session, &emitter,
                    channel->input, lineLength);
            }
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
    if (gX_AgentActiveTransport != GX_AGENT_TRANSPORT_NONE) return 1;
    memset(channel, 0, sizeof(*channel));
    channel->inputCapacity = (size_t)GX_AGENT_CHANNEL_MAX_LINE + 3u;
    channel->input = (gX_I8 *)malloc(channel->inputCapacity);
    if (!channel->input) return 1;
    channel->active = 1;
    channel->session.minLevel = gX_LOG_NOTICE;
    channel->session.capability = gX_AgentCapabilityLevel;
    gX_AgentActiveTransport = GX_AGENT_TRANSPORT_STDIO;
    gX_Log_SetEventTap(gX_Agent_ChannelLogTap);
    gX_Agent_ChannelEmit(gX_Agent_MakeReady(channel->session.capability,
        (const gX_I8 *)"stdio-jsonl"));
    if (channel->writeFailed) {
        (void)gX_Agent_ChannelStop();
        return 1;
    }
    return 0;
}

gX_I32 gX_Agent_ChannelStartLocal(const gX_I8 *endpoint)
{
    if (gX_AgentActiveTransport != GX_AGENT_TRANSPORT_NONE) return 1;
    gX_AgentLocalState *local = &gX_AgentLocalChannelState;
    gX_Agent_LocalResetState(local);
    if (gX_Agent_LocalStartPlatform(local, endpoint) != 0) {
        gX_Agent_LocalResetState(local);
        gX_TraceLog(gX_LOG_ERROR,
            "AGENT: local channel startup failed for '%s'",
            endpoint ? (const char *)endpoint : "");
        return 1;
    }
    local->capability = gX_AgentCapabilityLevel;
    local->active = 1;
    gX_AgentActiveTransport = GX_AGENT_TRANSPORT_LOCAL;
    gX_Log_SetEventTap(gX_Agent_ChannelLogTap);
    return 0;
}

gX_I0 gX_Agent_ChannelUpdate(gX_I0)
{
    if (gX_AgentActiveTransport == GX_AGENT_TRANSPORT_LOCAL) {
        gX_Agent_LocalUpdate();
        return;
    }
    if (gX_AgentActiveTransport != GX_AGENT_TRANSPORT_STDIO) return;
    gX_AgentChannel *channel = &gX_AgentChannelState;
    if (!channel->active || channel->writeFailed) return;
    gX_I32 budget = GX_AGENT_CHANNEL_LINES_PER_UPDATE;
    gX_Agent_ChannelProcessBuffered(channel, &budget);
    if (channel->session.exitRequested || channel->writeFailed) {
        maindata.loop = false;
        return;
    }
    if (!channel->eof && budget > 0) {
        if (channel->inputLength < channel->inputCapacity) {
            gX_I1 eof = 0;
            gX_I32 got = gX_Agent_ChannelReadRaw(
                channel->input + channel->inputLength,
                channel->inputCapacity - channel->inputLength, &eof);
            if (got > 0) channel->inputLength += (size_t)got;
            if (eof) channel->eof = 1;
        }
        if (channel->inputLength > 0)
            gX_Agent_ChannelProcessBuffered(channel, &budget);
    }
    if (channel->session.exitRequested || channel->writeFailed) {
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
    if (gX_AgentActiveTransport == GX_AGENT_TRANSPORT_LOCAL) {
        gX_Agent_LocalStop();
        gX_AgentActiveTransport = GX_AGENT_TRANSPORT_NONE;
        gX_Log_SetEventTap(NULL);
        return 0;
    }
    gX_AgentChannel *channel = &gX_AgentChannelState;
    gX_I32 failed = channel->writeFailed;
    gX_Log_SetEventTap(NULL);
    free(channel->input);
    memset(channel, 0, sizeof(*channel));
    gX_AgentActiveTransport = GX_AGENT_TRANSPORT_NONE;
    return failed ? 1 : 0;
}

#endif //GX_LEAN_RELEASE
