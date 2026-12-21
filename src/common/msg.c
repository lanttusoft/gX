/**********************************************************************************************
*
*   [gX: src/common/msg.c]
*
*   Copyright (c) 2025 lanttu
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

//opencode: added gX_Msg_Output_Push_Type + timestamp for fade-out
#include <string.h>

#include "msg.h"

#include "../main.h"

gX_Msg msg;

gX_I32 gX_Msg_Init(gX_I0) {
    
    strcpy(msg.msg,"message");
    
    msg.output.startpoint = 0;
    
    return 0;
}

gX_I32 gX_Msg_Output_Push(const gX_I8 *message) {
    return gX_Msg_Output_Push_Type(message, 0); // default type (INFO)
}

//ai: RC-H1 — bounded copy into the fixed on-screen history entry. Returns 0
//   for a complete copy, 1 when the marker-truncated result was written, and
//   -1 for a missing source or invalid destination.
static gX_I32 gX_Msg_Output_Copy(gX_I8 *target, gX_U32 capacity, const gX_I8 *source) {
    if (!target || capacity < 4) return -1;
    if (!source) {
        target[0] = '\0';
        return -1;
    }
    gX_U32 length = (gX_U32)strlen(source);
    if (length >= capacity) {
        gX_U32 keep = capacity - 4;
        memcpy(target, source, keep);
        target[keep] = '.';
        target[keep + 1] = '.';
        target[keep + 2] = '.';
        target[capacity - 1] = '\0';
        return 1;
    }
    memcpy(target, source, length + 1);
    return 0;
}

gX_I32 gX_Msg_Output_Push_Type(const gX_I8 *message, gX_I32 type) {
    if (!message) return -1;
    gX_U32 pos = msg.output.startpoint;
    gX_Msg_Output_Copy(msg.output.history[pos], (gX_U32)sizeof(msg.output.history[pos]), message);
    msg.output.type[pos] = type;
    msg.output.time[pos] = maindata.timeElapsed;
    msg.output.startpoint++;
    msg.output.startpoint %= 128;
    return 0;
}

//[ai: idea=GX-I189, reason="shared newest-first bounded history query"]
gX_U32 gX_Msg_Output_Query(const gX_Msg_Output *output, gX_I32 minLevel,
    const gX_I8 *substring, gX_Msg_Output_Match *out, gX_U32 limit,
    gX_U32 *matchedTotal)
{
    gX_U32 written = 0;
    gX_U32 matches = 0;
    gX_U32 count;
    gX_U32 start;
    if (matchedTotal) *matchedTotal = 0;
    if (!output) return 0;
    count = (gX_U32)(sizeof(output->history) / sizeof(output->history[0]));
    if (count == 0) return 0;
    start = output->startpoint % count;
    for (gX_U32 li = 0; li < count; li++) {
        gX_U32 index = (start + count - 1 - li) % count;
        const gX_I8 *entry = (const gX_I8 *)output->history[index];
        if (!entry[0]) continue;
        if (minLevel > 0 && output->type[index] < minLevel) continue;
        if (substring && substring[0]
            && !strstr((const char *)entry, (const char *)substring))
            continue;
        matches++;
        if (out && written < limit) {
            out[written].text = entry;
            out[written].type = output->type[index];
            written++;
        }
    }
    if (matchedTotal) *matchedTotal = matches;
    return written;
}

//ai: RC-H1 regression — 127 bytes fit, 128+ bytes truncate with marker, and
//   a null source is rejected without touching the destination.
gX_I32 gX_Msg_Tests(gX_I0) {
    gX_I8 buffer[128];
    gX_I8 source[201];
    gX_I32 errors = 0;
    memset(buffer, 0, sizeof(buffer));
    memset(source, 'A', 127);
    source[127] = '\0';
    if (gX_Msg_Output_Copy(buffer, (gX_U32)sizeof(buffer), source) != 0) errors++;
    if (strcmp(buffer, source) != 0) errors++;
    memset(source, 'B', 128);
    source[128] = '\0';
    if (gX_Msg_Output_Copy(buffer, (gX_U32)sizeof(buffer), source) != 1) errors++;
    if (strlen(buffer) != 127) errors++;
    if (strcmp(buffer + 124, "...") != 0) errors++;
    if (buffer[127] != '\0') errors++;
    memset(source, 'C', 200);
    source[200] = '\0';
    if (gX_Msg_Output_Copy(buffer, (gX_U32)sizeof(buffer), source) != 1) errors++;
    if (buffer[127] != '\0') errors++;
    if (gX_Msg_Output_Copy(buffer, (gX_U32)sizeof(buffer), NULL) != -1) errors++;
    if (buffer[0] != '\0') errors++;
    {
        gX_Msg_Output output;
        gX_Msg_Output_Match matches[2];
        gX_U32 matched = 0;
        memset(&output, 0, sizeof(output));
        output.startpoint = 4;
        gX_Msg_Output_Copy(output.history[0], (gX_U32)sizeof(output.history[0]),
            (const gX_I8 *)"alpha");
        output.type[0] = 8;
        gX_Msg_Output_Copy(output.history[1], (gX_U32)sizeof(output.history[1]),
            (const gX_I8 *)"beta warning");
        output.type[1] = 9;
        gX_Msg_Output_Copy(output.history[2], (gX_U32)sizeof(output.history[2]),
            (const gX_I8 *)"gamma error");
        output.type[2] = 10;
        gX_Msg_Output_Copy(output.history[3], (gX_U32)sizeof(output.history[3]),
            (const gX_I8 *)"delta warning");
        output.type[3] = 9;
        if (gX_Msg_Output_Query(&output, 0, NULL, matches, 2, &matched) != 2
            || matched != 4 || strcmp((const char *)matches[0].text,
                "delta warning") != 0
            || strcmp((const char *)matches[1].text, "gamma error") != 0)
            errors++;
        if (gX_Msg_Output_Query(&output, 9, (const gX_I8 *)"warn", matches, 2,
                &matched) != 2 || matched != 2
            || strcmp((const char *)matches[0].text, "delta warning") != 0
            || strcmp((const char *)matches[1].text, "beta warning") != 0)
            errors++;
        if (gX_Msg_Output_Query(&output, 10, NULL, matches, 1, &matched) != 1
            || matched != 1 || strcmp((const char *)matches[0].text,
                "gamma error") != 0)
            errors++;
        if (gX_Msg_Output_Query(NULL, 0, NULL, matches, 2, &matched) != 0
            || matched != 0)
            errors++;
    }
    return errors;
}
