#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#[ai: idea=GX-I248, reason="native persistence witness for authored weather fields and env overrides"]
import subprocess
import tempfile
import unittest
from pathlib import Path

from weather_follow_check import ROOT, extract


WEATHER = ROOT / "src/renderer/gfx/weather.c"
RANDOM = ROOT / "src/gxmath/random.c"


def harness():
    source = WEATHER.read_text()
    names = (
        "Weather_NextRandom", "Weather_VerticalBand",
        "Weather_RespawnFlake", "Weather_RespawnRain", "Weather_RespawnFog",
        "Weather_ProfileValue", "Weather_ApplyRainEnv",
        "Weather_ApplyFogEnv", "Weather_ApplyEnv",
    )
    helpers = "\n".join(extract(source, name) for name in names)
    return r'''#define _POSIX_C_SOURCE 200809L
#include "src/renderer/gfx/weather.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct gX_RendererGFX {
    gX_RendererGFX_Weather weather;
    struct { gX_I1 ENABLE_SNOWFALL, ENABLE_RAIN, ENABLE_FOGSPRITE; } state;
};
struct { struct { gX_F32v3 position, target; } render3D; } camera;

''' + helpers + r'''

static gX_I32 Errors = 0;

#define CHECK(condition, label) do { \
    if (!(condition)) { \
        printf("FAIL: %s\n", label); \
        Errors++; \
    } \
} while (0)

static gX_I0 clear_env(gX_I0)
{
    const char *names[] = {
        "GX_SNOWFALL_SEED", "GX_SNOWFALL_RATE", "GX_SNOWFALL_WIND",
        "GX_SNOWFALL_WINDZ", "GX_SNOWFALL_SPEED", "GX_SNOWFALL_GUST",
        "GX_SNOWFALL_TURBULENCE", "GX_SNOWFALL_SIZE", "GX_SNOWFALL_ALPHA",
        "GX_RAIN_SEED", "GX_RAIN_RATE", "GX_RAIN_WIND",
        "GX_RAIN_WINDZ", "GX_RAIN_SPEED",
        "GX_FOGSPRITE_SEED", "GX_FOGSPRITE_COUNT", "GX_FOGSPRITE_WIND",
        "GX_FOGSPRITE_OPACITY",
    };
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++)
        unsetenv(names[i]);
}

static gX_I0 set_editor_values(gX_RendererGFX_Weather *w)
{
    memset(w, 0, sizeof(*w));
    w->enabled = 1;
    w->seed = 99;
    w->rainSeed = 777;
    w->fogSeed = 555;
    w->targetCount = 123;
    w->windX = 3.25f;
    w->windZ = -2.5f;
    w->fallSpeed = 17.5f;
    w->gustStrength = 0.75f;
    w->turbulenceStrength = 1.25f;
    w->flakeSizeScale = 1.75f;
    w->flakeAlphaScale = 0.45f;
    w->floorY = -4.5f;
    w->halfExtent = 9.5f;
    w->spawnTop = 22.5f;
    w->rainTarget = 234;
    w->rainWindX = -4.5f;
    w->rainWindZ = 3.5f;
    w->rainFall = 23.5f;
    w->rainLength = 12.25f;
    w->fogTarget = 17;
    w->fogWindX = -3.25f;
    w->fogWindZ = 1.75f;
    w->fogOpacity = 0.42f;
    w->fogScale = 7.5f;
}

static gX_I0 apply_all(gX_RendererGFX_Weather *w)
{
    Weather_ApplyEnv(w);
    Weather_ApplyRainEnv(w);
    Weather_ApplyFogEnv(w);
}

static gX_I0 check_editor_values(gX_RendererGFX_Weather *w)
{
    CHECK(w->targetCount == 123, "snow targetCount overwritten");
    CHECK(w->windX == 3.25f, "snow windX overwritten");
    CHECK(w->windZ == -2.5f, "snow windZ overwritten");
    CHECK(w->fallSpeed == 17.5f, "snow fallSpeed overwritten");
    CHECK(w->gustStrength == 0.75f, "snow gust overwritten");
    CHECK(w->turbulenceStrength == 1.25f, "snow turbulence overwritten");
    CHECK(w->flakeSizeScale == 1.75f, "snow size overwritten");
    CHECK(w->flakeAlphaScale == 0.45f, "snow alpha overwritten");
    CHECK(w->floorY == -4.5f, "snow floorY overwritten");
    CHECK(w->halfExtent == 9.5f, "snow halfExtent overwritten");
    CHECK(w->spawnTop == 22.5f, "snow spawnTop overwritten");
    CHECK(w->rainTarget == 234, "rain target overwritten");
    CHECK(w->rainWindX == -4.5f, "rain windX overwritten");
    CHECK(w->rainWindZ == 3.5f, "rain windZ overwritten");
    CHECK(w->rainFall == 23.5f, "rain fall overwritten");
    CHECK(w->rainLength == 12.25f, "rain length overwritten");
    CHECK(w->fogTarget == 17, "fog target overwritten");
    CHECK(w->fogWindX == -3.25f, "fog windX overwritten");
    CHECK(w->fogWindZ == 1.75f, "fog windZ overwritten");
    CHECK(w->fogOpacity == 0.42f, "fog opacity overwritten");
    CHECK(w->fogScale == 7.5f, "fog scale overwritten");
}

int main(void)
{
    gX_RendererGFX_Weather w;
    clear_env();
    set_editor_values(&w);
    apply_all(&w);
    apply_all(&w);
    apply_all(&w);
    check_editor_values(&w);

    set_editor_values(&w);
    setenv("GX_SNOWFALL_RATE", "96", 1);
    setenv("GX_SNOWFALL_WIND", "1.8", 1);
    setenv("GX_SNOWFALL_SPEED", "2.0", 1);
    setenv("GX_SNOWFALL_GUST", "0.25", 1);
    setenv("GX_SNOWFALL_TURBULENCE", "1.0", 1);
    setenv("GX_SNOWFALL_SIZE", "1.5", 1);
    setenv("GX_SNOWFALL_ALPHA", "0.7", 1);
    Weather_ApplyEnv(&w);
    CHECK(w.targetCount == 96, "snow rate override");
    CHECK(w.windX == 1.8f, "snow windX override");
    CHECK(w.windZ == -2.5f, "snow unset windZ changed");
    CHECK(fabsf(w.fallSpeed - 1.1f) < 1e-5f, "snow speed override");
    CHECK(w.gustStrength == 0.25f, "snow gust override");
    CHECK(w.turbulenceStrength == 1.0f, "snow turbulence override");
    CHECK(w.flakeSizeScale == 1.5f, "snow size override");
    CHECK(w.flakeAlphaScale == 0.7f, "snow alpha override");
    CHECK(w.floorY == -4.5f && w.halfExtent == 9.5f
        && w.spawnTop == 22.5f, "snow bounds changed by hook");
    setenv("GX_SNOWFALL_RATE", "9999", 1);
    Weather_ApplyEnv(&w);
    CHECK(w.targetCount == gX_WEATHER_SNOW_MAX, "snow rate upper clamp");
    setenv("GX_SNOWFALL_RATE", "-5", 1);
    Weather_ApplyEnv(&w);
    CHECK(w.targetCount == 0, "snow rate lower clamp");
    setenv("GX_SNOWFALL_SPEED", "99", 1);
    Weather_ApplyEnv(&w);
    CHECK(fabsf(w.fallSpeed - 2.2f) < 1e-5f, "snow speed clamp");
    setenv("GX_SNOWFALL_RATE", "", 1);
    w.targetCount = 41;
    Weather_ApplyEnv(&w);
    CHECK(w.targetCount == 41, "empty snow hook treated as absent");
    clear_env();

    set_editor_values(&w);
    setenv("GX_RAIN_RATE", "1024", 1);
    setenv("GX_RAIN_WIND", "2.5", 1);
    setenv("GX_RAIN_SPEED", "2.0", 1);
    Weather_ApplyRainEnv(&w);
    CHECK(w.rainTarget == gX_WEATHER_RAIN_MAX, "rain rate upper clamp");
    CHECK(w.rainWindX == 2.5f, "rain windX override");
    CHECK(w.rainWindZ == 3.5f, "rain unset windZ changed");
    CHECK(fabsf(w.rainFall - 14.0f) < 1e-5f, "rain speed override");
    CHECK(w.rainLength == 12.25f, "rain length changed by hook");
    setenv("GX_RAIN_WINDZ", "-1.5", 1);
    setenv("GX_RAIN_RATE", "-9", 1);
    setenv("GX_RAIN_SPEED", "-1", 1);
    Weather_ApplyRainEnv(&w);
    CHECK(w.rainTarget == 0, "rain rate lower clamp");
    CHECK(w.rainWindZ == -1.5f, "rain windZ override");
    CHECK(w.rainFall == 0.0f, "rain speed lower clamp");
    clear_env();

    set_editor_values(&w);
    setenv("GX_FOGSPRITE_COUNT", "999", 1);
    setenv("GX_FOGSPRITE_WIND", "2.0", 1);
    setenv("GX_FOGSPRITE_OPACITY", "0.75", 1);
    Weather_ApplyFogEnv(&w);
    CHECK(w.fogTarget == gX_WEATHER_FOGSPRITE_MAX, "fog count upper clamp");
    CHECK(w.fogWindX == 2.0f, "fog windX override");
    CHECK(fabsf(w.fogWindZ - 1.2f) < 1e-5f, "fog windZ coupling");
    CHECK(w.fogOpacity == 0.5f, "fog opacity upper clamp");
    CHECK(w.fogScale == 7.5f, "fog scale changed by hook");
    setenv("GX_FOGSPRITE_COUNT", "-3", 1);
    setenv("GX_FOGSPRITE_OPACITY", "-0.2", 1);
    Weather_ApplyFogEnv(&w);
    CHECK(w.fogTarget == 0, "fog count lower clamp");
    CHECK(w.fogOpacity == 0.0f, "fog opacity lower clamp");
    clear_env();

    set_editor_values(&w);
    w.targetCount = -7;
    w.rainTarget = 9999;
    w.fogTarget = 9999;
    apply_all(&w);
    CHECK(w.targetCount == 0, "authored snow target clamped");
    CHECK(w.rainTarget == gX_WEATHER_RAIN_MAX, "authored rain target clamped");
    CHECK(w.fogTarget == gX_WEATHER_FOGSPRITE_MAX,
        "authored fog target clamped");

    gX_F32 snowX[gX_WEATHER_SNOW_MAX], snowY[gX_WEATHER_SNOW_MAX];
    gX_F32 snowZ[gX_WEATHER_SNOW_MAX], flakeSize[gX_WEATHER_SNOW_MAX];
    gX_F32 flakeAlpha[gX_WEATHER_SNOW_MAX], flakePhase[gX_WEATHER_SNOW_MAX];
    gX_F32 flakeSpeed[gX_WEATHER_SNOW_MAX];
    gX_F32 rainX[gX_WEATHER_RAIN_MAX], rainY[gX_WEATHER_RAIN_MAX];
    gX_F32 rainZ[gX_WEATHER_RAIN_MAX], rainAlpha[gX_WEATHER_RAIN_MAX];
    gX_F32 fogX[gX_WEATHER_FOGSPRITE_MAX], fogY[gX_WEATHER_FOGSPRITE_MAX];
    gX_F32 fogZ[gX_WEATHER_FOGSPRITE_MAX], fogAlpha[gX_WEATHER_FOGSPRITE_MAX];
    gX_F32 fogSize[gX_WEATHER_FOGSPRITE_MAX];
    set_editor_values(&w);
    w.posX = snowX; w.posY = snowY; w.posZ = snowZ;
    w.flakeSize = flakeSize; w.flakeAlpha = flakeAlpha;
    w.flakePhase = flakePhase; w.flakeSpeed = flakeSpeed;
    w.rainPosX = rainX; w.rainPosY = rainY; w.rainPosZ = rainZ;
    w.rainAlpha = rainAlpha;
    w.fogPosX = fogX; w.fogPosY = fogY; w.fogPosZ = fogZ;
    w.fogAlpha = fogAlpha; w.fogSize = fogSize;
    camera.render3D.position = (gX_F32v3){0.0f, 2.0f, 0.0f};
    camera.render3D.target = (gX_F32v3){0.0f, 2.0f, -6.0f};
    setenv("GX_SNOWFALL_SEED", "4242", 1);
    setenv("GX_RAIN_SEED", "7332", 1);
    setenv("GX_FOGSPRITE_SEED", "4243", 1);
    Weather_ApplyEnv(&w);
    Weather_ApplyRainEnv(&w);
    Weather_ApplyFogEnv(&w);
    CHECK(w.seed == 4242u && w.timeAccum == 0.0f, "snow seed hook");
    CHECK(w.rainSeed == 7332u && w.rainRng != 0u, "rain seed hook");
    CHECK(w.fogSeed == 4243u && w.fogRng != 0u, "fog seed hook");
    CHECK(w.posX[0] != 0.0f || w.posZ[0] != 0.0f, "snow respawn on seed");
    clear_env();

    printf("WEATHER_EDITOR_PERSISTENCE: %s errors=%d\n",
        Errors ? "FAIL" : "PASS", Errors);
    return Errors ? 1 : 0;
}
'''


class WeatherEditorPersistence(unittest.TestCase):
    def test_authored_fields_survive_and_env_overrides_are_bounded(self):
        with tempfile.TemporaryDirectory(
                prefix="weather_editor_", dir="/tmp/opencode") as directory:
            source = Path(directory) / "probe.c"
            binary = Path(directory) / "probe"
            source.write_text(harness())
            compile_result = subprocess.run(
                ["cc", "-std=gnu11", "-O0", "-ffunction-sections",
                 "-fdata-sections", "-I" + str(ROOT), str(source),
                 str(RANDOM), "-Wl,--gc-sections", "-lm", "-o", str(binary)],
                capture_output=True, text=True)
            if compile_result.returncode:
                self.fail(compile_result.stdout + compile_result.stderr)
            result = subprocess.run([str(binary)], capture_output=True,
                                    text=True, env={"PATH": "/usr/bin:/bin"})
            self.assertEqual(result.returncode, 0,
                             result.stdout + result.stderr)
            self.assertIn("WEATHER_EDITOR_PERSISTENCE: PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
