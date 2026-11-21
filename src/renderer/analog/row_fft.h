/**********************************************************************************************
*
*   [gX: src/renderer/analog/row_fft.h]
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

#ifndef ANALOG_ROW_FFT_H
#define ANALOG_ROW_FFT_H

#ifdef __cplusplus
extern "C" {
#endif

#include "../../common/types.h"
#include "../../wrappers/shader.h"
#include "../../wrappers/texture.h"

#define GX_ANALOG_ROW_FFT_MAX 1024

//ai: one row FFT is applied to luma per scanline; chroma is preserved. The
//   CPU path is the baseline oracle and visible fallback. The GPU compute lab
//   will reuse the same row/filter contract.
typedef struct gX_Analog_RowFFT {
    gX_U32 width;
    gX_U32 height;
    gX_U32 fftSize;
    gX_F32 cutoff;
    gX_U32 *outputImg;
    gX_Texture output;
    struct gX_Fourier_Workspace *workspace;
    gX_I1 ready;
    gX_I1 processed;

    //ai: GL 4.3 compute path; gpuReady=0 keeps the CPU oracle.
    gX_I1 gpuReady;
    gX_I1 gpuTried;
    gX_U32 gpuProgram;
    gX_U32 gpuSrc;
    gX_U32 gpuDst;
    gX_Texture gpuSrcTex;
    gX_Texture gpuDstTex;
    gX_Shader compose;
    gX_I32 locInput;
    gX_I32 locLuma;
    gX_I32 locWidth;
    gX_I32 locHeight;
    gX_I32 locFftSize;
    gX_I32 locLog2Size;
    gX_I32 locCutoff;
    gX_I1 gpuUploaded;
} gX_Analog_RowFFT;

gX_I32 gX_Analog_RowFFT_Init(gX_Analog_RowFFT *fft,
    gX_U32 width, gX_U32 height, gX_F32 cutoff);
gX_I0  gX_Analog_RowFFT_Uninit(gX_Analog_RowFFT *fft);
//ai: CPU-only path, no GL context required; tests call this directly.
gX_I0  gX_Analog_RowFFT_ProcessCPU(gX_Analog_RowFFT *fft,
    const gX_U32 *pixels, gX_I32 width, gX_I32 height);
//ai: CPU process + texture upload; call with a live renderer context.
gX_I0  gX_Analog_RowFFT_Process(gX_Analog_RowFFT *fft,
    const gX_U32 *pixels, gX_I32 width, gX_I32 height);
gX_I0  gX_Analog_RowFFT_Draw(gX_Analog_RowFFT *fft);

gX_I32 gX_Analog_RowFFT_Test(gX_I0);

#ifdef __cplusplus
}
#endif

#endif //ANALOG_ROW_FFT_H
