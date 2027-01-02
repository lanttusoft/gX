# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: compile the actual atlas rebuild against real raylib image conversion and a bounds/byte-checking GPU upload stub.
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

import audit_common as audit


ROOT = Path(__file__).resolve().parents[1]


# [ai: idea=GX-I366] extract a C function through its closing brace.
def function_block(source, signature):
    start = source.index(signature)
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise AssertionError(f"unterminated function {signature}")


class CookieUpload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        audit.SCRATCH.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix="cookie_upload_", dir=audit.SCRATCH)
        cls.directory = Path(cls.temporary.name)
        source = (ROOT / "src/renderer/gfx/shader.c").read_text()
        start = source.index("gX_I0 gX_RendererGFX_CookieAtlas_Rebuild(")
        end = source.index("//opencode: delete the cookie atlas", start)
        prelude = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "RAYLIB_HEADER"
#include "TYPES_HEADER"
#include "ENUM_HEADER"
#include "RHI_ENUMS_HEADER"
#define gX_Image Image
#define gX_Rectangle Rectangle
#define GX_COOKIE_ATLAS_CELLS 8
#define GX_COOKIE_ATLAS_CELL 256
#define gX_GFX_MAX_LIGHTS 32
#define gX_GFX_MAX_LIGHTS_SSBO 128
typedef struct {int cookieEnabled;char cookiePath[256];} gX_RendererGFX_Light;
typedef struct {unsigned cookieAtlasTex;int cookieAtlasDirty;int cookieAtlasReady;unsigned cookieAtlasGeneration;Rectangle cookieRects[128];} Common;
typedef struct {int USED;} Meta;
typedef struct {unsigned amount;void *data;Meta *meta;} Heap;
typedef struct {Common common;Heap lights;} gX_RendererGFX;
static int Mode,Logs,Loads,Unloads,Conversions,CellUploads,WhiteTiles;
static unsigned LastX,LastY,LastW,LastH;
static size_t SourceBytes;
static unsigned char *Atlas;
static const unsigned char Pixels[8]={10,20,30,7,200,150,100,250};
static void *gX_Calloc(unsigned size){return calloc(1,size);}
static void gX_Free(void *data){free(data);}
#define gX_TraceLog_GFX(...) ((void)Logs++)
static Image gX_Image_Load(const char *path)
{
    Loads++;
    if(Mode==0)
    {
        Image image=LoadImage(path);SourceBytes=(size_t)GetPixelDataSize(image.width,image.height,image.format);return image;
    }
    Image image={NULL,2,1,1,PIXELFORMAT_UNCOMPRESSED_R8G8B8A8};
    if(Mode==1 || Mode==10 || Mode==11)image.format=PIXELFORMAT_UNCOMPRESSED_GRAYSCALE;
    if(Mode==2)image.format=PIXELFORMAT_UNCOMPRESSED_GRAY_ALPHA;
    if(Mode==3)image.format=PIXELFORMAT_UNCOMPRESSED_R8G8B8;
    if(Mode==5)image.width=257;
    if(Mode==6)image.height=257;
    if(Mode==7)image.width=0;
    if(Mode==8)image.height=-1;
    if(Mode==12)image.format=PIXELFORMAT_COMPRESSED_DXT1_RGB;
    if(Mode==13)image.format=0;
    if(Mode==9)return image;
    SourceBytes=(Mode==7 || Mode==8 || Mode==12 || Mode==13) ? 16 : (size_t)GetPixelDataSize(image.width,image.height,image.format);
    image.data=malloc(SourceBytes);assert(image.data);memset(image.data,255,SourceBytes);
    if(Mode>=1 && Mode<=4)memcpy(image.data,Pixels,SourceBytes);
    return image;
}
static void gX_Image_Format(Image *image,int format)
{
    Conversions++;
    if(Mode==10)return;
    if(Mode==11){free(image->data);image->data=NULL;return;}
    ImageFormat(image,format);SourceBytes=(size_t)GetPixelDataSize(image->width,image->height,image->format);
}
static void gX_Image_Unload(Image image){Unloads++;UnloadImage(image);}
static unsigned gX_RHI_Tex_Create2D(unsigned w,unsigned h,unsigned a,unsigned b,unsigned c,void *data,const char *name)
{(void)a;(void)b;(void)c;(void)data;(void)name;assert(w==2048 && h==2048);return 1;}
static void gX_RHI_Tex_Param(unsigned a,unsigned b,unsigned c,unsigned d){(void)a;(void)b;(void)c;(void)d;}
static void gX_RHI_Tex_Upload(unsigned tex,unsigned target,int level,int x,int y,unsigned w,unsigned h,unsigned format,unsigned type,const void *data)
{
    assert(tex && target==gX_RHI_TEXTURE_2D && level==0 && format==gX_RHI_RGBA && type==gX_RHI_UNSIGNED_BYTE);
    assert(x>=0 && y>=0 && (unsigned)x+w<=2048 && (unsigned)y+h<=2048);
    if(w==2048 && h==2048){memcpy(Atlas,data,2048u*2048u*4u);return;}
    if(w==256 && h==256 && SourceBytes==0)
    {
        WhiteTiles++;
        for(unsigned row=0;row<h;row++)memcpy(Atlas+(((unsigned)y+row)*2048u+(unsigned)x)*4,(const unsigned char *)data+row*w*4,w*4);
        return;
    }
    assert(SourceBytes>=(size_t)w*h*4);
    CellUploads++;LastX=(unsigned)x;LastY=(unsigned)y;LastW=w;LastH=h;
    for(unsigned row=0;row<h;row++)memcpy(Atlas+(((unsigned)y+row)*2048u+(unsigned)x)*4,(const unsigned char *)data+row*w*4,w*4);
}
'''
        body = r'''
int main(int argc,char **argv)
{
    assert(argc==3);Mode=atoi(argv[1]);
    Atlas=malloc(2048u*2048u*4u);assert(Atlas);memset(Atlas,0,2048u*2048u*4u);
    gX_RendererGFX gfx={0};gX_RendererGFX_Light lights[65]={0};Meta meta[65]={0};gfx.lights.data=lights;gfx.lights.meta=meta;gfx.common.cookieAtlasDirty=1;
    unsigned index=3;
    if(Mode==14){index=63;gfx.lights.amount=65;lights[64].cookieEnabled=1;meta[64].USED=1;strcpy(lights[64].cookiePath,"ignored");gfx.common.cookieRects[64].x=-1;}
    else gfx.lights.amount=index+1;
    meta[index].USED=1;lights[index].cookieEnabled=1;snprintf(lights[index].cookiePath,sizeof(lights[index].cookiePath),"%s",argv[2]);
    if(Mode==15)meta[index].USED=0;
    if(Mode==16)lights[index].cookieEnabled=0;
    if(Mode==17)lights[index].cookiePath[0]=0;
    gX_RendererGFX_CookieAtlas_Rebuild(&gfx);
    if(Mode==0)
    {
        assert(CellUploads==1 && Conversions==1 && LastW==256 && LastH==256);
        assert(LastX==768 && LastY==0);
        int dark=0,light=0;
        for(unsigned y=0;y<256;y++)for(unsigned x=0;x<256;x++)
        {
            unsigned char *p=Atlas+((y*2048u+768u+x)*4u);
            assert(p[0]==p[1] && p[1]==p[2] && p[3]==255);
            if(p[0]<64)dark=1;
            if(p[0]>192)light=1;
        }
        assert(dark && light);
        for(unsigned y=0;y<2048u;y++)for(unsigned x=0;x<2048u;x++)
        {
            if(y<256 && x>=768 && x<1024)continue;
            assert(Atlas[(y*2048u+x)*4u]==255);
        }
    }
    else if(Mode>=1 && Mode<=4)
    {
        const unsigned char expected[4][8]={{10,10,10,255,20,20,20,255},{10,10,10,20,30,30,30,7},{10,20,30,255,7,200,150,255},{10,20,30,7,200,150,100,250}};
        assert(CellUploads==1 && LastX==768 && LastY==0 && LastW==2 && LastH==1);
        assert(Conversions==(Mode==4 ? 0 : 1));
        assert(!memcmp(Atlas+768*4,expected[Mode-1],8));
        assert(Atlas[(768+2)*4]==255 && Atlas[(2048+768)*4]==255);
    }
    else if(Mode==14)
    {
        assert(CellUploads==1 && Loads==1 && LastX==1792 && LastY==1792 && gfx.common.cookieRects[64].x==-1);
    }
    else if(Mode==18)
    {
        assert(WhiteTiles==64 && CellUploads==1 && LastX==768 && LastY==0 && LastW==2 && LastH==1);
        assert(gfx.common.cookieAtlasReady==1 && !gfx.common.cookieAtlasDirty && gfx.common.cookieAtlasGeneration==1);
        for(unsigned y=0;y<2048u;y++)for(unsigned x=0;x<2048u;x++)
        {
            if(y<1 && x>=768 && x<770)continue;
            assert(Atlas[(y*2048u+x)*4u]==255);
        }
    }
    else if(Mode==19)
    {
        assert(WhiteTiles==0 && CellUploads==0 && Loads==0 && Unloads==0 && Logs>=1);
        assert(gfx.common.cookieAtlasReady==0 && gfx.common.cookieAtlasDirty && gfx.common.cookieAtlasGeneration==0);
    }
    else
    {
        assert(CellUploads==0 && WhiteTiles==0);
        for(unsigned i=0;i<2048u*2048u*4u;i++)assert(Atlas[i]==255);
        if(Mode>=15)assert(Loads==0 && Unloads==0 && Logs==0);
        else {assert(Loads==1 && Unloads==1 && Logs>0);assert(Conversions==((Mode==10 || Mode==11) ? 1 : 0));}
    }
    if(Mode==19)return 0;
    if(Mode<15 || Mode==18)assert(Loads==Unloads);
    assert(gfx.common.cookieAtlasReady==1 && !gfx.common.cookieAtlasDirty && gfx.common.cookieAtlasGeneration==1);free(Atlas);return 0;
}
'''
        prelude = (prelude.replace("RAYLIB_HEADER", str(ROOT / "external/raylib/src/raylib.h"))
                   .replace("TYPES_HEADER", str(ROOT / "src/common/types.h"))
                   .replace("ENUM_HEADER", str(ROOT / "src/common/enum.h"))
                   .replace("RHI_ENUMS_HEADER", str(ROOT / "src/rhi/rhi_enums.h")))
        path = cls.directory / "probe.c"
        path.write_text(prelude + source[start:end] + body)
        compiler = shlex.split(os.environ.get("CC", "cc"))
        cls.executables = {}
        for compute in (False, True):
            executable = cls.directory / ("compute" if compute else "forward")
            command = compiler + ["-std=gnu11", "-O0", "-g", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function"]
            if os.environ.get("GX_COOKIE_TEST_SANITIZE"):
                command += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
            if compute:
                command += ["-DGX_COMPUTE"]
            command += [str(path), str(ROOT / "build/raylib_build/raylib/libraylib.a"), "-lGL", "-lX11", "-lm", "-lpthread", "-ldl", "-lrt", "-o", str(executable)]
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode:
                raise AssertionError(result.stdout + result.stderr)
            cls.executables[compute] = executable

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def run_case(self, mode, compute=False):
        environment = dict(os.environ)
        environment.pop("GX_T_COOKIE_STAGING_FAIL", None)
        if mode == 18:
            environment["GX_T_COOKIE_STAGING_FAIL"] = "1"
        elif mode == 19:
            environment["GX_T_COOKIE_STAGING_FAIL"] = "2"
        result = subprocess.run([str(self.executables[compute]), str(mode), str(ROOT / "resources/texture/cookie_window.png")], capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_owned_native_grayscale_cookie(self):
        self.run_case(0)

    def test_grayscale_gray_alpha_rgb_rgba(self):
        for mode in range(1, 5):
            with self.subTest(mode=mode):
                self.run_case(mode)

    def test_oversized_dimensions_rejected_without_resizing(self):
        for mode in (5, 6):
            with self.subTest(mode=mode):
                self.run_case(mode)

    def test_missing_or_invalid_dimensions_keep_white_cell(self):
        for mode in (7, 8, 9):
            with self.subTest(mode=mode):
                self.run_case(mode)

    def test_failed_conversion_never_uploads_old_or_missing_bytes(self):
        for mode in (10, 11):
            with self.subTest(mode=mode):
                self.run_case(mode)

    def test_unsupported_formats_are_not_converted_or_uploaded(self):
        for mode in (12, 13):
            with self.subTest(mode=mode):
                self.run_case(mode)

    def test_last_compute_cell_and_capacity_boundary(self):
        self.run_case(14, compute=True)

    def test_unused_disabled_or_empty_path_is_not_loaded(self):
        for mode in (15, 16, 17):
            with self.subTest(mode=mode):
                self.run_case(mode)

    def test_global_disable_clears_per_light_cookie_flags(self):
        source = (ROOT / "src/renderer/gfx/shader.c").read_text()
        block = function_block(
            source, "static gX_I0 gfx_upload_cookie_lights(")
        self.assertIn("disabledCookieFlags", block)
        self.assertIn("disabledCookieRects", block)
        self.assertIn("if (!gfx->state.ENABLE_COOKIES", block)
        self.assertIn("lightsCookieEnabledLoc", block)
        self.assertIn("lightsCookieRectsLoc", block)

    #[ai: idea=GX-I366] SSBO cookie bits and rects share the uniform tuple.
    def test_shared_cookie_tuple_gates_ssbo_and_uniform_upload(self):
        source = (ROOT / "src/renderer/gfx/shader.c").read_text()
        cookie = function_block(
            source, "static gX_I0 gfx_upload_cookie_lights(")
        cookie_start = source.index(
            "static gX_I0 gfx_upload_cookie_lights(")
        helper_start = source.index(
            "typedef struct gfx_shadow_publish_slot")
        helper = source[helper_start:cookie_start]
        for token in (
                "gfx->state.ENABLE_COOKIES && gfx->common.cookieAtlasReady",
                "gfx->common.cookieAtlasTex > 0 && light->cookieEnabled",
                "out->cookie = 1;",
                "out->cookieRect = gfx->common.cookieRects[slot];"):
            self.assertIn(token, helper)
        for token in (
                "gfx_shadow_publish_eval",
                "cookieEnabledRects",
                "disabledCookieRects",
                "gX_RendererGFX_CookieAtlas_Rebuild(gfx);"):
            self.assertIn(token, cookie)
        ssbo_start = source.index(
            "static gX_I0 gfx_upload_compute_light_ssbo")
        ssbo_end = source.index(
            "static gX_I0 gfx_upload_world_shadows", ssbo_start)
        ssbo = " ".join(source[ssbo_start:ssbo_end].split())
        for token in (
                "(publish.cookie ? 4 : 0)",
                "if (publish.cookie) {",
                "rlReadShaderBuffer(gfx->clusters.lightSsbo, readback,",
                "SHADOW_SSBO: frame=%llu stage=%s flags=%.9g"):
            self.assertIn(token, ssbo)
        for token in (
                "cookieRect0=%.4f,%.4f,%.4f,%.4f",
                "gX_RHI_GetUniformfv(shader->shader.id, "
                "l->lightsCookieRectsLoc,"):
            self.assertIn(token, source)
        self.assertIn("gfx_upload_cookie_lights(shader, gfx, shadowFrame);",
                      source)
        self.assertLess(
            source.index("gfx_upload_cookie_lights(shader, gfx, shadowFrame);"),
            source.index('gfx_upload_world_shadows(shader, gfx, '
                         '(const gX_I8 *)"setvalues");'))
        update = (ROOT / "src/renderer/gfx/update.c").read_text()
        for token in ("GX_T_COOKIES_FROM", "COOKIE_TEST_OFF: frame=%llu",
                      "Gfx->state.ENABLE_COOKIES = 0;"):
            self.assertIn(token, update)

    def test_staging_failure_uses_bounded_tile_fallback(self):
        self.run_case(18)
        self.run_case(18, compute=True)

    def test_staging_failure_aborts_publication_without_upload(self):
        self.run_case(19)
        self.run_case(19, compute=True)

    def test_shader_requires_ready_atlas_and_fallback(self):
        source = (ROOT / "src/renderer/gfx/shader.c").read_text()
        for token in ("cookieAtlasReady", "cookiesReady",
                      "cookieFallback.id", "publication aborted"):
            self.assertIn(token, source)

    def test_compute_uses_same_format_and_rejection_contract(self):
        for mode in range(14):
            with self.subTest(mode=mode):
                self.run_case(mode, compute=True)


if __name__ == "__main__":
    unittest.main()
