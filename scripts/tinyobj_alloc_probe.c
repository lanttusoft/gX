// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (c) 2026 lanttu, opencode
// This file is part of gX. See LICENSE.

//ai: GX-I175 — inject every tinyobj allocation reached by this fixture and
//   require either a complete parse or an empty OOM result, with no live
//   allocations left behind.
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(_WIN32)
#include <direct.h>
#define PROBE_CHDIR _chdir
#else
#include <unistd.h>
#define PROBE_CHDIR chdir
#endif

static size_t AllocCall;
static size_t FailAt;
static size_t Live;
static size_t MallocCalls;
static size_t CallocCalls;
static size_t ReallocCalls;
static int ResultSuccess;

static void *ProbeMalloc(size_t size)
{
    void *pointer;
    AllocCall++;
    MallocCalls++;
    if (FailAt != 0 && AllocCall == FailAt) return NULL;
    pointer = malloc(size);
    if (pointer) Live++;
    return pointer;
}

static void *ProbeCalloc(size_t count, size_t size)
{
    void *pointer;
    AllocCall++;
    CallocCalls++;
    if (FailAt != 0 && AllocCall == FailAt) return NULL;
    pointer = calloc(count, size);
    if (pointer) Live++;
    return pointer;
}

static void ProbeFree(void *pointer)
{
    if (!pointer) return;
    Live--;
    free(pointer);
}

static void *ProbeRealloc(void *pointer, size_t size)
{
    void *grown;
    AllocCall++;
    ReallocCalls++;
    if (FailAt != 0 && AllocCall == FailAt) return NULL;
    if (!pointer)
    {
        grown = realloc(NULL, size);
        if (grown) Live++;
        return grown;
    }
    if (size == 0)
    {
        ProbeFree(pointer);
        return NULL;
    }
    return realloc(pointer, size);
}

#define TINYOBJ_MALLOC ProbeMalloc
#define TINYOBJ_CALLOC ProbeCalloc
#define TINYOBJ_REALLOC ProbeRealloc
#define TINYOBJ_FREE ProbeFree
#define TINYOBJ_LOADER_C_IMPLEMENTATION
#include "../external/raylib/src/external/tinyobj_loader_c.h"

static char ObjBuffer[32768];
static size_t ObjLength;
static int ObjOverflow;

static void append_obj(const char *format, ...)
{
    va_list args;
    int written;
    size_t available = sizeof(ObjBuffer) - ObjLength;
    va_start(args, format);
    written = vsnprintf(ObjBuffer + ObjLength, available, format, args);
    va_end(args);
    if (written < 0 || (size_t)written >= available)
    {
        ObjOverflow = 1;
        return;
    }
    ObjLength += (size_t)written;
}

static void build_obj(void)
{
    unsigned int index;
    ObjLength = 0;
    ObjOverflow = 0;
    append_obj("mtllib tinyobj_probe.mtl\no first\n");
    for (index = 0; index < 5; index++)
        append_obj("v %u 0 %u\n", index, index & 1u);
    for (index = 0; index < 5; index++)
        append_obj("vt 0 %u\n", index);
    for (index = 0; index < 5; index++)
        append_obj("vn 0 0 1\n");
    append_obj("usemtl red\nf 1/1/1 2/2/2 3/3/3 4/4/4 5/5/5\n");
    append_obj("o second\n");
    for (index = 0; index < 3; index++)
        append_obj("v %u 1 0\n", index);
    for (index = 0; index < 3; index++)
        append_obj("vt 0 %u\n", index);
    for (index = 0; index < 3; index++)
        append_obj("vn 0 0 1\n");
    append_obj("usemtl blue\nf 6/6/6 7/7/7 8/8/8\n");
    append_obj("o third\n");
    for (index = 0; index < 65; index++)
        append_obj("v %u 2 0\n", index);
    append_obj("f");
    for (index = 0; index < 65; index++)
        append_obj(" %u", 9 + index);
    append_obj("\n");
}

static const char *MTL_TEXT =
    "map_Kd preamble.png\n"
    "newmtl red\nKd 1 0 0\n"
    "map_Kd xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
    "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
    "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx.png\n"
    "newmtl blue\nKd 0 0 1";

static int write_text(const char *path, const char *text)
{
    FILE *file = fopen(path, "wb");
    size_t length = strlen(text);
    if (!file) return 0;
    if (fwrite(text, 1, length, file) != length)
    {
        fclose(file);
        return 0;
    }
    fclose(file);
    return 1;
}

static int empty_result(const tinyobj_attrib_t *attrib,
    const tinyobj_shape_t *shapes, unsigned int numShapes,
    const tinyobj_material_t *materials, unsigned int numMaterials)
{
    return attrib->vertices == NULL && attrib->normals == NULL
        && attrib->texcoords == NULL && attrib->faces == NULL
        && attrib->face_num_verts == NULL && attrib->material_ids == NULL
        && shapes == NULL && numShapes == 0
        && materials == NULL && numMaterials == 0;
}

static int check_result(unsigned int expectedVertices,
    unsigned int expectedFaces, unsigned int expectedShapes,
    unsigned int expectedMaterials)
{
    tinyobj_attrib_t attrib;
    tinyobj_shape_t *shapes = NULL;
    tinyobj_material_t *materials = NULL;
    unsigned int numShapes = 0;
    unsigned int numMaterials = 0;
    int code;

    tinyobj_attrib_init(&attrib);
    code = tinyobj_parse_obj(&attrib, &shapes, &numShapes, &materials,
        &numMaterials, ObjBuffer, (unsigned int)ObjLength,
        TINYOBJ_FLAG_TRIANGULATE);
    ResultSuccess = code == TINYOBJ_SUCCESS;
    if (code == TINYOBJ_SUCCESS)
    {
        if (attrib.num_vertices != expectedVertices
            || attrib.num_faces != expectedFaces
            || numShapes != expectedShapes
            || numMaterials != expectedMaterials)
        {
            fprintf(stderr,
                "TINYOBJ_ALLOC_PROBE: inconsistent success %zu: "
                "v=%u f=%u s=%u m=%u\n", FailAt, attrib.num_vertices,
                attrib.num_faces, numShapes, numMaterials);
            return 1;
        }
        if (expectedMaterials >= 2 && materials
            && (materials[1].diffuse[0] != 0.0f
                || materials[1].diffuse[1] != 0.0f
                || materials[1].diffuse[2] != 1.0f))
        {
            fprintf(stderr,
                "TINYOBJ_ALLOC_PROBE: final MTL line was not parsed at %zu\n",
                FailAt);
            return 1;
        }
    }
    else if (code == TINYOBJ_ERROR_OUT_OF_MEMORY)
    {
        if (!empty_result(&attrib, shapes, numShapes, materials,
                numMaterials))
        {
            fprintf(stderr,
                "TINYOBJ_ALLOC_PROBE: partial OOM result at %zu\n", FailAt);
            return 1;
        }
    }
    else
    {
        fprintf(stderr, "TINYOBJ_ALLOC_PROBE: unexpected code %d at %zu\n",
            code, FailAt);
        return 1;
    }

    tinyobj_attrib_free(&attrib);
    tinyobj_shapes_free(shapes, numShapes);
    tinyobj_materials_free(materials, numMaterials);
    if (Live != 0)
    {
        fprintf(stderr, "TINYOBJ_ALLOC_PROBE: %zu leaked at fault %zu\n",
            Live, FailAt);
        return 1;
    }
    return 0;
}

int main(int argc, char **argv)
{
    const char *directory = argc > 1 ? argv[1] : ".";
    unsigned int expectedVertices;
    unsigned int expectedFaces;
    unsigned int expectedShapes;
    unsigned int expectedMaterials;
    size_t calls;
    size_t mallocCalls;
    size_t callocCalls;
    size_t reallocCalls;
    size_t optional = 0;
    tinyobj_attrib_t control;
    tinyobj_shape_t *controlShapes = NULL;
    tinyobj_material_t *controlMaterials = NULL;
    unsigned int controlShapesCount = 0;
    unsigned int controlMaterialsCount = 0;

    if (PROBE_CHDIR(directory) != 0 || !write_text("tinyobj_probe.mtl", MTL_TEXT))
    {
        fprintf(stderr, "TINYOBJ_ALLOC_PROBE: cannot prepare fixture\n");
        return 2;
    }
    build_obj();
    if (ObjOverflow || ObjLength == 0)
    {
        fprintf(stderr, "TINYOBJ_ALLOC_PROBE: fixture build failed\n");
        return 2;
    }

    tinyobj_attrib_init(&control);
    AllocCall = 0;
    MallocCalls = 0;
    CallocCalls = 0;
    ReallocCalls = 0;
    FailAt = 0;
    Live = 0;
    if (tinyobj_parse_obj(&control, &controlShapes, &controlShapesCount,
            &controlMaterials, &controlMaterialsCount, ObjBuffer,
            (unsigned int)ObjLength, TINYOBJ_FLAG_TRIANGULATE)
        != TINYOBJ_SUCCESS)
    {
        fprintf(stderr, "TINYOBJ_ALLOC_PROBE: control parse failed\n");
        return 1;
    }
    calls = AllocCall;
    mallocCalls = MallocCalls;
    callocCalls = CallocCalls;
    reallocCalls = ReallocCalls;
    expectedVertices = control.num_vertices;
    expectedFaces = control.num_faces;
    expectedShapes = controlShapesCount;
    expectedMaterials = controlMaterialsCount;
    if (expectedMaterials < 2 || !controlMaterials
        || controlMaterials[1].diffuse[0] != 0.0f
        || controlMaterials[1].diffuse[1] != 0.0f
        || controlMaterials[1].diffuse[2] != 1.0f)
    {
        fprintf(stderr, "TINYOBJ_ALLOC_PROBE: control MTL semantics failed\n");
        return 1;
    }
    tinyobj_attrib_free(&control);
    tinyobj_shapes_free(controlShapes, controlShapesCount);
    tinyobj_materials_free(controlMaterials, controlMaterialsCount);
    if (Live != 0 || calls == 0 || expectedFaces == 0)
    {
        fprintf(stderr, "TINYOBJ_ALLOC_PROBE: control cleanup failed\n");
        return 1;
    }

    for (size_t fault = 1; fault <= calls; fault++)
    {
        FailAt = fault;
        AllocCall = 0;
        Live = 0;
        if (check_result(expectedVertices, expectedFaces,
                expectedShapes, expectedMaterials))
            return 1;
        if (ResultSuccess) optional++;
    }

    printf("TINYOBJ_ALLOC_PROBE: PASS calls=%zu faults=%zu optional=%zu "
        "malloc=%zu calloc=%zu realloc=%zu\n",
        calls, calls, optional, mallocCalls, callocCalls, reallocCalls);
    return 0;
}
