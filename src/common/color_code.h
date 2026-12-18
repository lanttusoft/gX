/**********************************************************************************************
*
*   [gX: src/common/color_code.h]
*   gX — a game engine
*
*   Copyright (c) 2025-2026 lanttu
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
**********************************************************************************************/

#ifndef GX_COMMON_COLOR_CODE_H
#define GX_COMMON_COLOR_CODE_H

#include "types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GX_COLOR_CODE_GRID              45
#define GX_COLOR_CODE_QUIET             2
#define GX_COLOR_CODE_BORDER            3
#define GX_COLOR_CODE_META_ROWS         3
#define GX_COLOR_CODE_META_BYTES        26
#define GX_COLOR_CODE_BITS_PER_CELL_16  4
#define GX_COLOR_CODE_BITS_PER_CELL_8   3
#define GX_COLOR_CODE_BITS_PER_CELL_4   2
#define GX_COLOR_CODE_BITS_PER_CELL     GX_COLOR_CODE_BITS_PER_CELL_16
#define GX_COLOR_CODE_PALETTE_SIZE      16
#define GX_COLOR_CODE_PALETTE_16COLOR   2
#define GX_COLOR_CODE_PALETTE_8COLOR    3
#define GX_COLOR_CODE_PALETTE_4COLOR    4
#define GX_COLOR_CODE_8COLOR_SIZE       8
#define GX_COLOR_CODE_4COLOR_SIZE       4
#define GX_COLOR_CODE_ACTIVE            (GX_COLOR_CODE_GRID - 2 * GX_COLOR_CODE_QUIET)
#define GX_COLOR_CODE_INNER             (GX_COLOR_CODE_ACTIVE - 2 * GX_COLOR_CODE_BORDER)
#define GX_COLOR_CODE_CELLS             (GX_COLOR_CODE_GRID * GX_COLOR_CODE_GRID)
#define GX_COLOR_CODE_META_CELLS_16     ((GX_COLOR_CODE_META_BYTES * 8 + GX_COLOR_CODE_BITS_PER_CELL_16 - 1) / GX_COLOR_CODE_BITS_PER_CELL_16)
#define GX_COLOR_CODE_META_CELLS_8      ((GX_COLOR_CODE_META_BYTES * 8 + GX_COLOR_CODE_BITS_PER_CELL_8 - 1) / GX_COLOR_CODE_BITS_PER_CELL_8)
#define GX_COLOR_CODE_META_CELLS_4      ((GX_COLOR_CODE_META_BYTES * 8 + GX_COLOR_CODE_BITS_PER_CELL_4 - 1) / GX_COLOR_CODE_BITS_PER_CELL_4)
#define GX_COLOR_CODE_META_CELLS        GX_COLOR_CODE_META_CELLS_16
#define GX_COLOR_CODE_META_REGION_CELLS (GX_COLOR_CODE_META_ROWS * GX_COLOR_CODE_INNER)
#define GX_COLOR_CODE_DATA_START_ROW    (GX_COLOR_CODE_QUIET + GX_COLOR_CODE_BORDER + GX_COLOR_CODE_META_ROWS)
#define GX_COLOR_CODE_DATA_ROWS         (GX_COLOR_CODE_GRID - GX_COLOR_CODE_DATA_START_ROW - GX_COLOR_CODE_QUIET - GX_COLOR_CODE_BORDER)
#define GX_COLOR_CODE_DATA_CELLS        (GX_COLOR_CODE_DATA_ROWS * GX_COLOR_CODE_INNER)
#define GX_COLOR_CODE_DATA_BITS_16      (GX_COLOR_CODE_DATA_CELLS * GX_COLOR_CODE_BITS_PER_CELL_16)
#define GX_COLOR_CODE_DATA_BITS_8       (GX_COLOR_CODE_DATA_CELLS * GX_COLOR_CODE_BITS_PER_CELL_8)
#define GX_COLOR_CODE_DATA_BITS_4       (GX_COLOR_CODE_DATA_CELLS * GX_COLOR_CODE_BITS_PER_CELL_4)
#define GX_COLOR_CODE_DATA_BITS         GX_COLOR_CODE_DATA_BITS_16
#define GX_COLOR_CODE_ECC_BITS          13
#define GX_COLOR_CODE_MAX_COMPRESSED    (GX_COLOR_CODE_DATA_BITS / GX_COLOR_CODE_ECC_BITS)
#define GX_COLOR_CODE_MAX_ENCODED       (GX_COLOR_CODE_MAX_COMPRESSED + (GX_COLOR_CODE_MAX_COMPRESSED + 7) / 8)
#define GX_COLOR_CODE_MAX_PAYLOAD       304
#define GX_COLOR_CODE_ECC_SECDED_XOR    2
#define GX_COLOR_CODE_ECC_RS            3
#define GX_COLOR_CODE_RS_DATA           16
#define GX_COLOR_CODE_RS_PARITY         2
#define GX_COLOR_CODE_RS_BLOCK          (GX_COLOR_CODE_RS_DATA + GX_COLOR_CODE_RS_PARITY)
#define GX_COLOR_CODE_RS_MAX_PAYLOAD    303
#define GX_COLOR_CODE_8COLOR_MAX_PAYLOAD    228
#define GX_COLOR_CODE_8COLOR_RS_MAX_PAYLOAD 227
#define GX_COLOR_CODE_4COLOR_MAX_PAYLOAD    151
#define GX_COLOR_CODE_4COLOR_RS_MAX_PAYLOAD 151
//opencode: 56 KiB multi-frame budget; frameTotal is one byte. At the cap,
//   non-RS needs 252 frames (8-colour) / 189 (16-colour); RS needs 253 / 190;
//   4-colour mode tops out at 255 frames (38,505 B).
#define GX_COLOR_CODE_MAX_MULTI_PAYLOAD 57344
#define GX_COLOR_CODE_MAX_MULTI_FRAMES  255
#if GX_COLOR_CODE_MAX_MULTI_FRAMES > 255
#error "color-code multi-frame count exceeds the one-byte frameTotal"
#endif
#define GX_COLOR_CODE_MAX_IMAGE_BYTES   (64 * 1024 * 1024)
#define GX_COLOR_CODE_DIAGNOSTIC_MAGIC  0x47445847u
#define GX_COLOR_CODE_DIAGNOSTIC_SIZE   20
#define GX_COLOR_CODE_DIAGNOSTIC_VERSION 1

#define GX_COLOR_CODE_OK                 0
#define GX_COLOR_CODE_ERR_ARGUMENT      -1
#define GX_COLOR_CODE_ERR_CAPACITY      -2
#define GX_COLOR_CODE_ERR_GEOMETRY      -3
#define GX_COLOR_CODE_ERR_METADATA      -4
#define GX_COLOR_CODE_ERR_CHECKSUM      -5
#define GX_COLOR_CODE_ERR_ECC           -6
#define GX_COLOR_CODE_ERR_COMPRESSION   -7
#define GX_COLOR_CODE_ERR_VERSION       -8
#define GX_COLOR_CODE_ERR_PALETTE       -9
#define GX_COLOR_CODE_ERR_ERASURE      -10

//ai: a bounded 45x45 screen-code frame; cells hold palette indices.
typedef struct gX_ColorCodeFrame {
    gX_I8   name[128];
    gX_I8   description[256];
    gX_U8   cells[GX_COLOR_CODE_CELLS];
    gX_U16  payloadLength;
    gX_U16  compressedLength;
    gX_U8   compression;
    gX_U8   palette;
    gX_U8   frameIndex;
    gX_U8   frameTotal;
    gX_U16  payloadID;
    gX_U32  fullPayloadCRC;
} gX_ColorCodeFrame;

//opencode: 20-byte diagnostic record for a target with no text channel.
typedef struct gX_ColorCodeDiagnostic {
    gX_U8  schemaVersion;
    gX_U8  flags;
    gX_U16 sceneID;
    gX_U32 buildHash;
    gX_U32 errorCode;
    gX_U32 frameCounter;
} gX_ColorCodeDiagnostic;

//ai: orientation 0=identity, 1=90CW, 2=180, 3=270, 4=mirror H,
//    5=mirror V, 6=transpose, 7=anti-transpose.
//ai: decoded payload plus bounded diagnostics; no allocation escapes the call.
typedef struct gX_ColorCodeResult {
    gX_I8   name[128];
    gX_I8   description[256];
    gX_U8   payload[GX_COLOR_CODE_MAX_PAYLOAD];
    gX_U16  payloadLength;
    gX_U16  compressedLength;
    gX_U16  correctedBits;
    gX_U16  correctedErasures;
    gX_U16  erasedCells;
    gX_U8   frameIndex;
    gX_U8   frameTotal;
    gX_U16  payloadID;
    gX_U32  fullPayloadCRC;
    gX_I32  orientation;
    gX_I32  status;
} gX_ColorCodeResult;

//ai: RGBA8 camera image with explicit grid origin and integer cell pitch.
typedef struct gX_ColorCodeImage {
    gX_I8        name[128];
    gX_I8        description[256];
    const gX_U8 *pixels;
    gX_U32       width;
    gX_U32       height;
    gX_U32       originX;
    gX_U32       originY;
    gX_U32       cellSize;
    gX_I1        autoOrientation;
    //ai: optional projected full-grid corners (TL, TR, BR, BL) in image pixels.
    gX_I1        perspective;
    gX_F32       corners[8];
} gX_ColorCodeImage;

//ai: select the ECC mode for subsequent encodes; the decoder auto-detects.
gX_I32 gX_ColorCode_SetEccMode(gX_I32 mode);
gX_I32 gX_ColorCode_GetEccMode(gX_I0);

//opencode: select the palette density for subsequent encodes; 16-colour/4-bit
//   (ID 2) is the default, 8-colour/3-bit (ID 3) is the high-contrast fallback.
gX_I32 gX_ColorCode_SetPaletteMode(gX_I32 mode);
gX_I32 gX_ColorCode_GetPaletteMode(gX_I0);

//ai: encode a bounded payload into a calibration/control/metadata/payload frame.
gX_I32 gX_ColorCode_Encode(const gX_U8 *payload, gX_U32 length,
    gX_U32 frameIndex, gX_U32 frameTotal, gX_ColorCodeFrame *frame);

//ai: encode one multi-frame chunk with its payload ID and whole-payload CRC.
gX_I32 gX_ColorCode_EncodeChunk(const gX_U8 *chunk, gX_U32 chunkLength,
    gX_U16 payloadID, gX_U32 fullPayloadCRC, gX_U32 frameIndex,
    gX_U32 frameTotal, gX_ColorCodeFrame *frame);

//ai: split a bounded payload into sequential frames; returns the frame count.
gX_I32 gX_ColorCode_EncodeMulti(const gX_U8 *payload, gX_U32 length,
    gX_ColorCodeFrame *frames, gX_U32 maxFrames, gX_U32 *frameCount);

//ai: concatenate a complete decoded frame set in index order and verify it.
gX_I32 gX_ColorCode_Reassemble(const gX_ColorCodeResult *frames,
    gX_U32 frameCount, gX_U8 *payload, gX_U32 capacity,
    gX_U32 *payloadLength);

//ai: decode an axis-aligned camera image with explicit grid geometry.
gX_I32 gX_ColorCode_Decode(const gX_ColorCodeImage *image,
    gX_ColorCodeResult *result);

//ai: render the frame into an RGBA8 image for screen display or a test camera.
gX_I32 gX_ColorCode_Render(const gX_ColorCodeFrame *frame, gX_U8 *pixels,
    gX_U32 width, gX_U32 height, gX_U32 originX, gX_U32 originY,
    gX_U32 cellSize);

//ai: expose one palette entry for renderers and diagnostics.
gX_I0 gX_ColorCode_Palette(gX_U8 index, gX_U8 *r, gX_U8 *g, gX_U8 *b);

//opencode: pack/unpack the 20-byte diagnostic record used by screen-only
//   targets; the payload remains inert bytes.
gX_I32 gX_ColorCode_Diagnostic_Pack(const gX_ColorCodeDiagnostic *diagnostic,
    gX_U8 *payload, gX_U32 capacity, gX_U32 *length);
gX_I32 gX_ColorCode_Diagnostic_Unpack(const gX_U8 *payload, gX_U32 length,
    gX_ColorCodeDiagnostic *diagnostic);

#ifdef __cplusplus
}
#endif

#endif
