/**********************************************************************************************
*
*   [gX: src/renderer/analog/row_fft.c]
*   CPU row-scanline FFT luma filter for analog-style display effects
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
*
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/

#include "row_fft.h"

#include "../../common/log.h"
#include "../../gxmath/fourier.h"
#include "../../main.h"
#include "../../wrappers/wrappers.h"

#include <complex.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

static gX_U32 row_fft_pow2(gX_U32 value)
{
    gX_U32 size = 1;
    while (size < value && size < GX_ANALOG_ROW_FFT_MAX) size <<= 1;
    return size;
}

static gX_U32 row_fft_log2(gX_U32 value)
{
    gX_U32 log = 0;
    while ((1u << log) < value) log++;
    return log;
}

static gX_F32 row_fft_luma(gX_U32 pixel)
{
    gX_F32 r = (gX_F32)(pixel & 0xFFu);
    gX_F32 g = (gX_F32)((pixel >> 8) & 0xFFu);
    gX_F32 b = (gX_F32)((pixel >> 16) & 0xFFu);
    return 0.299f * r + 0.587f * g + 0.114f * b;
}

static gX_U32 row_fft_pack(gX_F32 r, gX_F32 g, gX_F32 b, gX_U32 alpha)
{
    if (r < 0.0f) r = 0.0f;
    if (r > 255.0f) r = 255.0f;
    if (g < 0.0f) g = 0.0f;
    if (g > 255.0f) g = 255.0f;
    if (b < 0.0f) b = 0.0f;
    if (b > 255.0f) b = 255.0f;
    return ((gX_U32)(r + 0.5f))
        | ((gX_U32)(g + 0.5f) << 8)
        | ((gX_U32)(b + 0.5f) << 16)
        | ((alpha & 0xFFu) << 24);
}

static gX_I0 row_fft_inverse(gX_Fourier_Workspace *workspace,
    gX_F32_complex *data)
{
    gX_U32 size = workspace->n;
    for (gX_U32 i = 0; i < size; i++) data[i] = conjf(data[i]);
    gX_Fourier_FFT(workspace, data);
    for (gX_U32 i = 0; i < size; i++)
        data[i] = conjf(data[i]) / (gX_F32)size;
}

gX_I32 gX_Analog_RowFFT_Init(gX_Analog_RowFFT *fft,
    gX_U32 width, gX_U32 height, gX_F32 cutoff)
{
    if (!fft || width == 0 || height == 0
        || width > GX_ANALOG_ROW_FFT_MAX || height > GX_ANALOG_ROW_FFT_MAX)
        return -1;
    memset(fft, 0, sizeof(*fft));
    fft->width = width;
    fft->height = height;
    fft->fftSize = row_fft_pow2(width);
    fft->cutoff = (cutoff > 0.0f && cutoff < 1.0f) ? cutoff : 0.32f;
    fft->outputImg = (gX_U32*)calloc((size_t)width * height,
        sizeof(gX_U32));
    if (!fft->outputImg) return -1;
    fft->workspace = gX_Fourier_Workspace_Create(
        row_fft_log2(fft->fftSize));
    if (!fft->workspace) {
        free(fft->outputImg);
        fft->outputImg = NULL;
        return -1;
    }
    fft->ready = 1;
    return 0;
}

gX_I0 gX_Analog_RowFFT_Uninit(gX_Analog_RowFFT *fft)
{
    if (!fft) return;
    if (fft->output.id > 0) gX_Texture_Unload(fft->output);
    if (fft->workspace) gX_Fourier_Workspace_Destroy(fft->workspace);
    free(fft->outputImg);
    memset(fft, 0, sizeof(*fft));
}

gX_I0 gX_Analog_RowFFT_ProcessCPU(gX_Analog_RowFFT *fft,
    const gX_U32 *pixels, gX_I32 width, gX_I32 height)
{
    if (!fft || !fft->ready || !fft->outputImg || !pixels
        || width <= 0 || height <= 0) return;
    gX_U32 copyWidth = (gX_U32)width < fft->width
        ? (gX_U32)width : fft->width;
    gX_U32 copyHeight = (gX_U32)height < fft->height
        ? (gX_U32)height : fft->height;
    gX_F32_complex *row = (gX_F32_complex*)malloc(
        (size_t)fft->fftSize * sizeof(gX_F32_complex));
    if (!row) return;
    for (gX_U32 y = 0; y < copyHeight; y++) {
        for (gX_U32 x = 0; x < fft->fftSize; x++) {
            if (x < copyWidth)
                row[x] = row_fft_luma(pixels[y * (gX_U32)width + x]);
            else
                row[x] = 0.0f;
        }
        gX_Fourier_FFT(fft->workspace, row);
        for (gX_U32 k = 0; k < fft->fftSize; k++) {
            gX_F32 frequency = (gX_F32)(k < fft->fftSize - k
                ? k : fft->fftSize - k) / (gX_F32)(fft->fftSize / 2);
            gX_F32 ratio = frequency / fft->cutoff;
            gX_F32 response = 1.0f / (1.0f + ratio * ratio * ratio * ratio);
            row[k] *= response;
        }
        row_fft_inverse(fft->workspace, row);
        for (gX_U32 x = 0; x < copyWidth; x++) {
            gX_U32 pixel = pixels[y * (gX_U32)width + x];
            gX_F32 r = (gX_F32)(pixel & 0xFFu);
            gX_F32 g = (gX_F32)((pixel >> 8) & 0xFFu);
            gX_F32 b = (gX_F32)((pixel >> 16) & 0xFFu);
            gX_F32 i0 = 0.596f * r - 0.274f * g - 0.322f * b;
            gX_F32 q0 = 0.211f * r - 0.523f * g + 0.312f * b;
            gX_F32 filtered = crealf(row[x]);
            gX_F32 nr = filtered + 0.956f * i0 + 0.621f * q0;
            gX_F32 ng = filtered - 0.272f * i0 - 0.647f * q0;
            gX_F32 nb = filtered - 1.106f * i0 + 1.703f * q0;
            fft->outputImg[y * fft->width + x] =
                row_fft_pack(nr, ng, nb, pixel >> 24);
        }
        for (gX_U32 x = copyWidth; x < fft->width; x++)
            fft->outputImg[y * fft->width + x] = 0;
    }
    fft->processed = 1;
    free(row);
}

gX_I0 gX_Analog_RowFFT_Process(gX_Analog_RowFFT *fft,
    const gX_U32 *pixels, gX_I32 width, gX_I32 height)
{
    gX_Analog_RowFFT_ProcessCPU(fft, pixels, width, height);
    if (!fft || !fft->ready) return;
    if (fft->output.id == 0) {
        fft->output = gX_Texture_LoadFromData(fft->width, fft->height,
            (const gX_U8*)fft->outputImg);
    } else {
        gX_Texture_Update(fft->output, (const gX_I0*)fft->outputImg);
    }
}

gX_I0 gX_Analog_RowFFT_Draw(gX_Analog_RowFFT *fft)
{
    if (!fft || !fft->ready || fft->output.id == 0) return;
    gX_Texture_Draw(fft->output, (gX_Texture_Draw_Params){
        .dst = (gX_Rectangle){0, 0, (gX_F32)maindata.renderWidth,
            (gX_F32)maindata.renderHeight},
        .scale = {1, 1},
        .tint = (gX_Color){255, 255, 255, 255}
    });
}

//ai: CPU KAT — constant row preserved, high-frequency row attenuated, and a
//   row stays independent from its neighbour. No GL context is needed.
gX_I32 gX_Analog_RowFFT_Test(gX_I0)
{
    gX_I32 errors = 0;
    gX_Analog_RowFFT fft = {0};
    if (gX_Analog_RowFFT_Init(&fft, 32, 3, 0.25f) != 0) {
        gX_TraceLog(gX_LOG_ERROR, "ANALOG_ROW_FFT: init failed");
        return 1;
    }
    gX_U32 pixels[32 * 3];
    for (gX_I32 y = 0; y < 3; y++) {
        for (gX_I32 x = 0; x < 32; x++) {
            gX_U32 value = 128;
            if (y == 1 && x == 0) value = 255;
            if (y == 2) value = (x & 1) ? 255 : 0;
            pixels[y * 32 + x] = (255u << 24)
                | (value << 16) | (value << 8) | value;
        }
    }
    gX_Analog_RowFFT_ProcessCPU(&fft, pixels, 32, 3);
    gX_U32 flat = fft.outputImg[0];
    gX_U32 flatRef = pixels[0];
    gX_I32 flatR = (gX_I32)(flat & 0xFFu);
    gX_I32 flatRefR = (gX_I32)(flatRef & 0xFFu);
    if (abs(flatR - flatRefR) > 2) {
        gX_TraceLog(gX_LOG_ERROR,
            "ANALOG_ROW_FFT: constant row changed (%d vs %d)",
            flatR, flatRefR);
        errors++;
    }
    gX_I32 row0R = (gX_I32)(fft.outputImg[8] & 0xFFu);
    gX_I32 row1R = (gX_I32)(fft.outputImg[32 + 8] & 0xFFu);
    if (abs(row0R - row1R) > 2) {
        gX_TraceLog(gX_LOG_ERROR,
            "ANALOG_ROW_FFT: rows are not independent (%d vs %d)",
            row0R, row1R);
        errors++;
    }
    gX_I32 highEnergy = 0;
    for (gX_I32 x = 1; x < 32; x += 2)
        highEnergy += abs((gX_I32)(fft.outputImg[64 + x] & 0xFFu) - 128);
    if (highEnergy > 32) {
        gX_TraceLog(gX_LOG_ERROR,
            "ANALOG_ROW_FFT: high-frequency row not attenuated (%d)",
            highEnergy);
        errors++;
    }
    gX_Analog_RowFFT_Uninit(&fft);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "ANALOG_ROW_FFT tests: all passed");
    return errors;
}
