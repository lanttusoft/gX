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

#include "../../common/enum.h"
#include "../../common/log.h"
#include "../../common/path.h"
#include "../../common/shader_compiler.h"
#include "../../gxmath/fourier.h"
#include "../../main.h"
#include "../../rhi/rhi.h"
#include "../../rhi/rhi_tex.h"
#include "../../wrappers/wrappers.h"
#include "../gfx/gl_level.h"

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

//ai: the FFT and compose stages work in normalized [0,1] so the CPU and GPU
//   paths can share the same luma texture contract.
static gX_F32 row_fft_luma(gX_U32 pixel)
{
    gX_F32 r = (gX_F32)(pixel & 0xFFu) / 255.0f;
    gX_F32 g = (gX_F32)((pixel >> 8) & 0xFFu) / 255.0f;
    gX_F32 b = (gX_F32)((pixel >> 16) & 0xFFu) / 255.0f;
    return 0.299f * r + 0.587f * g + 0.114f * b;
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

static gX_I0 row_fft_texture_params(gX_U32 texture)
{
    gX_RHI_Tex_Param(texture, gX_RHI_TEXTURE_2D,
        gX_RHI_TEXTURE_MIN_FILTER, gX_RHI_LINEAR);
    gX_RHI_Tex_Param(texture, gX_RHI_TEXTURE_2D,
        gX_RHI_TEXTURE_MAG_FILTER, gX_RHI_LINEAR);
    gX_RHI_Tex_Param(texture, gX_RHI_TEXTURE_2D,
        gX_RHI_TEXTURE_WRAP_S, gX_RHI_CLAMP_TO_EDGE);
    gX_RHI_Tex_Param(texture, gX_RHI_TEXTURE_2D,
        gX_RHI_TEXTURE_WRAP_T, gX_RHI_CLAMP_TO_EDGE);
}

static gX_I0 row_fft_compose_unload(gX_Analog_RowFFT_Compose *compose)
{
    if (!compose) return;
    if (compose->shader.id > 0
        && compose->shader.id != gX_RHI_Shader_GetDefault())
        gX_Shader_Unload(compose->shader);
    memset(compose, 0, sizeof(*compose));
}

static gX_I32 row_fft_compose_load(gX_Analog_RowFFT_Compose *compose)
{
    compose->shader = gX_Shader_Load_Ex(NULL,
        GX_PATH("shader", "analog_fft_compose.frag"), NULL);
    if (compose->shader.id == 0
        || compose->shader.id == gX_RHI_Shader_GetDefault()) {
        memset(compose, 0, sizeof(*compose));
        return 0;
    }
    compose->locInput = gX_Shader_GetLocation(compose->shader,
        "inputTexture");
    compose->locLuma = gX_Shader_GetLocation(compose->shader,
        "lumaTexture");
    compose->locResolution = gX_Shader_GetLocation(compose->shader,
        "resolution");
    compose->locRadius = gX_Shader_GetLocation(compose->shader,
        "chromaRadius");
    compose->locDelay = gX_Shader_GetLocation(compose->shader,
        "chromaDelay");
    compose->locGhost = gX_Shader_GetLocation(compose->shader,
        "chromaGhost");
    if (compose->locInput < 0 || compose->locLuma < 0
        || compose->locResolution < 0 || compose->locRadius < 0
        || compose->locDelay < 0 || compose->locGhost < 0) {
        row_fft_compose_unload(compose);
        return 0;
    }
    return 1;
}

static gX_I0 row_fft_compose_draw(gX_Analog_RowFFT *fft,
    gX_Analog_RowFFT_Compose *compose, gX_Texture source, gX_Texture luma)
{
    gX_F32 resolution[2] = { (gX_F32)fft->width, (gX_F32)fft->height };
    gX_F32 radius = (gX_F32)fft->chromaRadius;
    gX_F32 delay = fft->chromaDelay;
    gX_F32 ghost = fft->chromaGhost;
    gX_Drawing_BeginShader(compose->shader);
    gX_Shader_SetValue_TextureSlot(compose->shader, compose->locInput,
        source, 0);
    gX_Shader_SetValue_TextureSlot(compose->shader, compose->locLuma,
        luma, 1);
    gX_Shader_SetValue(compose->shader, compose->locResolution, resolution,
        gX_SHADER_UNIFORM_VEC2);
    gX_Shader_SetValue(compose->shader, compose->locRadius, &radius,
        gX_SHADER_UNIFORM_FLOAT);
    gX_Shader_SetValue(compose->shader, compose->locDelay, &delay,
        gX_SHADER_UNIFORM_FLOAT);
    gX_Shader_SetValue(compose->shader, compose->locGhost, &ghost,
        gX_SHADER_UNIFORM_FLOAT);
    gX_Drawing_DrawScreenQuad(0, 0, (gX_F32)maindata.renderWidth,
        (gX_F32)maindata.renderHeight);
    gX_Drawing_EndShader();
}

static gX_F32 *row_fft_source_floats(const gX_U32 *pixels,
    gX_I32 width, gX_I32 height, gX_U32 outWidth, gX_U32 outHeight)
{
    gX_F32 *data = (gX_F32*)malloc((size_t)outWidth * outHeight * 4
        * sizeof(gX_F32));
    if (!data) return NULL;
    for (gX_U32 y = 0; y < outHeight; y++) {
        for (gX_U32 x = 0; x < outWidth; x++) {
            gX_U32 pixel = 0;
            if ((gX_I32)x < width && (gX_I32)y < height)
                pixel = pixels[y * (gX_U32)width + x];
            size_t index = ((size_t)y * outWidth + x) * 4;
            data[index + 0] = (gX_F32)(pixel & 0xFFu) / 255.0f;
            data[index + 1] = (gX_F32)((pixel >> 8) & 0xFFu) / 255.0f;
            data[index + 2] = (gX_F32)((pixel >> 16) & 0xFFu) / 255.0f;
            data[index + 3] = (gX_F32)(pixel >> 24) / 255.0f;
        }
    }
    return data;
}

static gX_I32 row_fft_upload_source(gX_U32 image, const gX_U32 *pixels,
    gX_I32 width, gX_I32 height, gX_U32 outWidth, gX_U32 outHeight)
{
    gX_F32 *data = row_fft_source_floats(pixels, width, height,
        outWidth, outHeight);
    if (!data) return 0;
    gX_RHI_Tex_Upload(image, gX_RHI_TEXTURE_2D, 0, 0, 0,
        outWidth, outHeight, gX_RHI_RGBA, gX_RHI_FLOAT, data);
    free(data);
    return 1;
}

static gX_I0 row_fft_cpu_cleanup(gX_Analog_RowFFT *fft)
{
    if (!fft) return;
    row_fft_compose_unload(&fft->cpuCompose);
    if (fft->cpuSrc > 0) gX_RHI_Tex_Delete(fft->cpuSrc);
    if (fft->cpuDst > 0) gX_RHI_Tex_Delete(fft->cpuDst);
    fft->cpuSrc = 0;
    fft->cpuDst = 0;
    fft->cpuSrcTex = (gX_Texture){0};
    fft->cpuDstTex = (gX_Texture){0};
    fft->cpuReady = 0;
}

static gX_I32 row_fft_cpu_upload(gX_Analog_RowFFT *fft,
    const gX_U32 *pixels, gX_I32 width, gX_I32 height)
{
    if (!fft->cpuReady) {
        if (fft->cpuTried) return 0;
        fft->cpuTried = 1;
        fft->cpuSrc = gX_RHI_Tex_Create2D_Immutable(fft->width, fft->height,
            gX_RHI_RGBA32F, gX_RHI_RGBA, gX_RHI_FLOAT, NULL,
            "row_fft_cpu_src");
        fft->cpuDst = gX_RHI_Tex_Create2D_Immutable(fft->width, fft->height,
            gX_RHI_R32F, gX_RHI_RED, gX_RHI_FLOAT, NULL, "row_fft_cpu_luma");
        if (!fft->cpuSrc || !fft->cpuDst
            || !row_fft_compose_load(&fft->cpuCompose)) {
            gX_TraceLog_RENDERER(gX_LOG_WARNING,
                "ANALOG_ROW_FFT: CPU compose unavailable");
            row_fft_cpu_cleanup(fft);
            return 0;
        }
        row_fft_texture_params(fft->cpuSrc);
        row_fft_texture_params(fft->cpuDst);
        fft->cpuSrcTex = (gX_Texture){fft->cpuSrc, (gX_I32)fft->width,
            (gX_I32)fft->height, 1, 0};
        fft->cpuDstTex = (gX_Texture){fft->cpuDst, (gX_I32)fft->width,
            (gX_I32)fft->height, 1, 0};
        fft->cpuReady = 1;
    }
    if (!row_fft_upload_source(fft->cpuSrc, pixels, width, height,
            fft->width, fft->height)) {
        row_fft_cpu_cleanup(fft);
        return 0;
    }
    gX_RHI_Tex_Upload(fft->cpuDst, gX_RHI_TEXTURE_2D, 0, 0, 0,
        fft->width, fft->height, gX_RHI_RED, gX_RHI_FLOAT, fft->lumaImg);
    return 1;
}

static gX_I0 row_fft_gpu_cleanup(gX_Analog_RowFFT *fft)
{
    if (!fft) return;
    row_fft_compose_unload(&fft->gpuCompose);
    if (fft->gpuProgram > 0) gX_RHI_Shader_Delete(fft->gpuProgram);
    if (fft->gpuSrc > 0) gX_RHI_Tex_Delete(fft->gpuSrc);
    if (fft->gpuDst > 0) gX_RHI_Tex_Delete(fft->gpuDst);
    fft->gpuReady = 0;
    fft->gpuProgram = 0;
    fft->gpuSrc = 0;
    fft->gpuDst = 0;
    fft->gpuSrcTex = (gX_Texture){0};
    fft->gpuDstTex = (gX_Texture){0};
    fft->gpuUploaded = 0;
}

static gX_I32 row_fft_gpu_init(gX_Analog_RowFFT *fft)
{
    if (!fft) return 0;
    if (fft->gpuReady) return 1;
    if (!gX_GL.hasCompute || fft->gpuTried) return 0;
    fft->gpuTried = 1;
    gX_U64 length = 0;
    gX_I8 *source = gX_Shader_Compiler_Preprocess(
        GX_PATH("shader", "row_fft_lab.comp"), NULL, &length);
    if (!source) {
        gX_TraceLog_RENDERER(gX_LOG_WARNING,
            "ANALOG_ROW_FFT: compute source preprocess failed");
        return 0;
    }
    gX_I8 error[1024] = {0};
    fft->gpuProgram = gX_RHI_Shader_Compile_Compute(source,
        "row_fft_lab", error, sizeof(error));
    free(source);
    if (fft->gpuProgram == 0) {
        gX_TraceLog_RENDERER(gX_LOG_WARNING,
            "ANALOG_ROW_FFT: compute compile failed: %s", error);
        return 0;
    }
    fft->gpuSrc = gX_RHI_Tex_Create2D_Immutable(fft->width, fft->height,
        gX_RHI_RGBA32F, gX_RHI_RGBA, gX_RHI_FLOAT, NULL, "row_fft_src");
    fft->gpuDst = gX_RHI_Tex_Create2D_Immutable(fft->width, fft->height,
        gX_RHI_R32F, gX_RHI_RED, gX_RHI_FLOAT, NULL, "row_fft_luma");
    if (!fft->gpuSrc || !fft->gpuDst
        || !row_fft_compose_load(&fft->gpuCompose)) {
        gX_TraceLog_RENDERER(gX_LOG_WARNING,
            "ANALOG_ROW_FFT: GPU texture/compose allocation failed");
        row_fft_gpu_cleanup(fft);
        return 0;
    }
    row_fft_texture_params(fft->gpuSrc);
    row_fft_texture_params(fft->gpuDst);
    fft->gpuSrcTex = (gX_Texture){fft->gpuSrc, (gX_I32)fft->width,
        (gX_I32)fft->height, 1, 0};
    fft->gpuDstTex = (gX_Texture){fft->gpuDst, (gX_I32)fft->width,
        (gX_I32)fft->height, 1, 0};
    fft->locWidth = gX_RHI_GetUniformLocation(fft->gpuProgram, "width");
    fft->locHeight = gX_RHI_GetUniformLocation(fft->gpuProgram, "height");
    fft->locFftSize = gX_RHI_GetUniformLocation(fft->gpuProgram, "fftSize");
    fft->locLog2Size = gX_RHI_GetUniformLocation(fft->gpuProgram,
        "log2Size");
    fft->locCutoff = gX_RHI_GetUniformLocation(fft->gpuProgram, "cutoff");
    if (fft->locWidth < 0 || fft->locHeight < 0 || fft->locFftSize < 0
        || fft->locLog2Size < 0 || fft->locCutoff < 0) {
        gX_TraceLog_RENDERER(gX_LOG_WARNING,
            "ANALOG_ROW_FFT: compute interface incomplete");
        row_fft_gpu_cleanup(fft);
        return 0;
    }
    fft->gpuReady = 1;
    gX_TraceLog_RENDERER(gX_LOG_NOTICE,
        "ANALOG_ROW_FFT: GPU row FFT ready (%ux%u, fft %u)",
        fft->width, fft->height, fft->fftSize);
    return 1;
}

static gX_I32 row_fft_gpu_process(gX_Analog_RowFFT *fft,
    const gX_U32 *pixels, gX_I32 width, gX_I32 height)
{
    if (!row_fft_gpu_init(fft)) return 0;
    if (!fft->gpuUploaded) {
        if (!row_fft_upload_source(fft->gpuSrc, pixels, width, height,
                fft->width, fft->height)) {
            row_fft_gpu_cleanup(fft);
            return 0;
        }
        fft->gpuUploaded = 1;
    }
    gX_RHI_Shader_Use(fft->gpuProgram);
    gX_RHI_Image_Bind(fft->gpuSrc, 0, gX_RHI_READ_ONLY, gX_RHI_RGBA32F);
    gX_RHI_Image_Bind(fft->gpuDst, 1, gX_RHI_WRITE_ONLY, gX_RHI_R32F);
    gX_RHI_UniformInt(fft->locWidth, (gX_I32)fft->width);
    gX_RHI_UniformInt(fft->locHeight, (gX_I32)fft->height);
    gX_RHI_UniformInt(fft->locFftSize, (gX_I32)fft->fftSize);
    gX_RHI_UniformInt(fft->locLog2Size,
        (gX_I32)row_fft_log2(fft->fftSize));
    gX_RHI_Uniform_Float(fft->locCutoff, fft->cutoff);
    gX_RHI_DispatchCompute(fft->height, 1, 1);
    gX_RHI_MemoryBarrier(gX_RHI_SHADER_IMAGE_ACCESS_BARRIER_BIT
        | gX_RHI_TEXTURE_FETCH_BARRIER_BIT
        | gX_RHI_TEXTURE_UPDATE_BARRIER_BIT);
    gX_RHI_Shader_Use(0);
    return 1;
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
    //ai: the first chroma lab defaults; both CPU and GPU compose use them.
    fft->chromaCutoff = 0.35f;
    fft->chromaDelay = 2.0f;
    fft->chromaGhost = 0.25f;
    fft->chromaRadius = (gX_U32)((1.0f - fft->chromaCutoff)
        * (gX_F32)GX_ANALOG_ROW_FFT_CHROMA_RADIUS_MAX + 0.5f);
    fft->lumaImg = (gX_F32*)calloc((size_t)width * height,
        sizeof(gX_F32));
    if (!fft->lumaImg) return -1;
    fft->workspace = gX_Fourier_Workspace_Create(
        row_fft_log2(fft->fftSize));
    if (!fft->workspace) {
        free(fft->lumaImg);
        fft->lumaImg = NULL;
        return -1;
    }
    fft->ready = 1;
    return 0;
}

gX_I0 gX_Analog_RowFFT_Uninit(gX_Analog_RowFFT *fft)
{
    if (!fft) return;
    row_fft_cpu_cleanup(fft);
    row_fft_gpu_cleanup(fft);
    if (fft->workspace) gX_Fourier_Workspace_Destroy(fft->workspace);
    free(fft->lumaImg);
    memset(fft, 0, sizeof(*fft));
}

gX_I0 gX_Analog_RowFFT_ProcessCPU(gX_Analog_RowFFT *fft,
    const gX_U32 *pixels, gX_I32 width, gX_I32 height)
{
    if (!fft || !fft->ready || !fft->lumaImg || !pixels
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
        for (gX_U32 x = 0; x < copyWidth; x++)
            fft->lumaImg[y * fft->width + x] = crealf(row[x]);
        for (gX_U32 x = copyWidth; x < fft->width; x++)
            fft->lumaImg[y * fft->width + x] = 0.0f;
    }
    for (gX_U32 y = copyHeight; y < fft->height; y++)
        memset(fft->lumaImg + y * fft->width, 0,
            (size_t)fft->width * sizeof(gX_F32));
    fft->processed = 1;
    free(row);
}

gX_I0 gX_Analog_RowFFT_Process(gX_Analog_RowFFT *fft,
    const gX_U32 *pixels, gX_I32 width, gX_I32 height)
{
    if (!fft || !fft->ready || !pixels || width <= 0 || height <= 0) return;
    if (gX_GL.hasCompute
        && row_fft_gpu_process(fft, pixels, width, height)) {
        fft->processed = 1;
        return;
    }
    gX_Analog_RowFFT_ProcessCPU(fft, pixels, width, height);
    if (!row_fft_cpu_upload(fft, pixels, width, height)) {
        fft->processed = 0;
        return;
    }
    fft->processed = 1;
}

gX_I1 gX_Analog_RowFFT_Draw(gX_Analog_RowFFT *fft)
{
    if (!fft || !fft->ready) return 0;
    if (fft->gpuReady && fft->gpuCompose.shader.id > 0) {
        row_fft_compose_draw(fft, &fft->gpuCompose, fft->gpuSrcTex,
            fft->gpuDstTex);
        return 1;
    }
    if (fft->cpuReady && fft->cpuCompose.shader.id > 0) {
        row_fft_compose_draw(fft, &fft->cpuCompose, fft->cpuSrcTex,
            fft->cpuDstTex);
        return 1;
    }
    return 0;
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
    gX_F32 tolerance = 2.0f / 255.0f;
    gX_F32 flat = fft.lumaImg[0];
    gX_F32 flatRef = 128.0f / 255.0f;
    if (fabsf(flat - flatRef) > tolerance) {
        gX_TraceLog(gX_LOG_ERROR,
            "ANALOG_ROW_FFT: constant row changed (%.4f vs %.4f)",
            flat, flatRef);
        errors++;
    }
    gX_F32 row0 = fft.lumaImg[8];
    gX_F32 row1 = fft.lumaImg[32 + 8];
    if (fabsf(row0 - row1) > tolerance) {
        gX_TraceLog(gX_LOG_ERROR,
            "ANALOG_ROW_FFT: rows are not independent (%.4f vs %.4f)",
            row0, row1);
        errors++;
    }
    gX_F32 highEnergy = 0.0f;
    for (gX_I32 x = 1; x < 32; x += 2)
        highEnergy += fabsf(fft.lumaImg[64 + x] - 0.5f);
    if (highEnergy > 32.0f / 255.0f) {
        gX_TraceLog(gX_LOG_ERROR,
            "ANALOG_ROW_FFT: high-frequency row not attenuated (%.4f)",
            highEnergy);
        errors++;
    }
    gX_Analog_RowFFT_Uninit(&fft);
    if (errors == 0)
        gX_TraceLog(gX_LOG_INFO, "ANALOG_ROW_FFT tests: all passed");
    return errors;
}
