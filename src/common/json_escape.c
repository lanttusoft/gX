/**********************************************************************************************
*
*   [gX: src/common/json_escape.c]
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

//[ai: idea=GX-I189, reason="shared bounded JSON string escaping for diagnostics"]
#include "json_escape.h"

#include <stdio.h>
#include <string.h>

static gX_I32 gX_JSON_Utf8Length(const gX_I8 *text)
{
    gX_U8 first = (gX_U8)text[0];
    gX_I32 length;
    if (first < 0x80) return 1;
    if (first >= 0xC2 && first <= 0xDF) length = 2;
    else if (first >= 0xE0 && first <= 0xEF) length = 3;
    else if (first >= 0xF0 && first <= 0xF4) length = 4;
    else return 0;
    for (gX_I32 i = 1; i < length; i++) {
        gX_U8 next = (gX_U8)text[i];
        if (next < 0x80 || next > 0xBF) return 0;
    }
    return length;
}

gX_I0 gX_JSON_Escape(const gX_I8 *in, gX_I8 *out, gX_I32 outSize,
    gX_I1 *truncated)
{
    gX_I32 o = 0;
    gX_I32 i = 0;
    if (!out || outSize <= 0) return;
    if (!in) in = (const gX_I8 *)"";
    while (in[i] && o < outSize - 1) {
        gX_U8 c = (gX_U8)in[i];
        gX_I8 esc[8];
        gX_I32 need = 1;
        if (c >= 0x80) {
            gX_I32 length = gX_JSON_Utf8Length(&in[i]);
            if (length > 1) {
                if (o + length >= outSize) {
                    if (truncated) *truncated = 1;
                    break;
                }
                memcpy(&out[o], &in[i], (size_t)length);
                o += length;
                i += length;
                continue;
            }
            esc[0] = '?';
            need = 1;
        } else if (c == '"' || c == '\\') {
            esc[0] = '\\'; esc[1] = (gX_I8)c; need = 2;
        } else if (c == '\n') {
            esc[0] = '\\'; esc[1] = 'n'; need = 2;
        } else if (c == '\r') {
            esc[0] = '\\'; esc[1] = 'r'; need = 2;
        } else if (c == '\t') {
            esc[0] = '\\'; esc[1] = 't'; need = 2;
        } else if (c < 0x20) {
            snprintf((char *)esc, sizeof(esc), "\\u%04x", (unsigned int)c);
            need = 6;
        } else {
            esc[0] = (gX_I8)c; need = 1;
        }
        if (o + need >= outSize) {
            if (truncated) *truncated = 1;
            break;
        }
        memcpy(&out[o], esc, (size_t)need);
        o += need;
        i++;
    }
    if (in[i] != 0 && truncated) *truncated = 1;
    out[o] = 0;
}

gX_I1 gX_JSON_EscapeFile(FILE *file, const gX_I8 *in)
{
    if (!file) return 0;
    if (!in) in = (const gX_I8 *)"";
    for (gX_I32 i = 0; in[i];) {
        gX_U8 c = (gX_U8)in[i];
        if (c >= 0x80) {
            gX_I32 length = gX_JSON_Utf8Length(&in[i]);
            if (length > 1) {
                fwrite(&in[i], 1, (size_t)length, file);
                i += length;
                continue;
            }
            fputc('?', file);
            i++;
            continue;
        }
        switch (c) {
            case '"': fputs("\\\"", file); break;
            case '\\': fputs("\\\\", file); break;
            case '\n': fputs("\\n", file); break;
            case '\r': fputs("\\r", file); break;
            case '\t': fputs("\\t", file); break;
            default:
                if (c < 0x20) fprintf(file, "\\u%04x", (unsigned int)c);
                else fputc((int)c, file);
                break;
        }
        i++;
    }
    return ferror(file) ? 0 : 1;
}
