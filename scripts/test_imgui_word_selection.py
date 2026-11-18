#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

#ai: display-free regression for double-click word selection in the bundled
#   ImGui. A filepath's trailing period is a separator: selecting the name
#   must stop before it, so Backspace leaves the extension's period intact.

import os
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
IMGUI = ROOT / "src/tools/imgui"
SOURCES = ("imgui.cpp", "imgui_draw.cpp", "imgui_tables.cpp",
           "imgui_widgets.cpp")
PROBE = r'''
#include "imgui.h"
#include "imgui_internal.h"
#include <cstdio>
#include <cstring>

static char buf[256] = "resources/tools/gfx_showcase.json";
static ImGuiID pathId = 0;

static void frame()
{
    ImGui::NewFrame();
    ImGui::SetNextWindowPos(ImVec2(0, 0));
    ImGui::SetNextWindowSize(ImVec2(700, 200));
    ImGui::Begin("Path", nullptr,
        ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoMove);
    ImGui::InputText("##path", buf, sizeof(buf));
    pathId = ImGui::GetItemID();
    ImGui::End();
    ImGui::Render();
}

static void mouse(ImGuiIO &io, float x, float y, bool down)
{
    io.AddMousePosEvent(x, y);
    io.AddMouseButtonEvent(0, down);
    frame();
}

int main()
{
    ImGui::CreateContext();
    ImGuiIO &io = ImGui::GetIO();
    io.IniFilename = nullptr;
    io.LogFilename = nullptr;
    io.DisplaySize = ImVec2(800, 300);
    io.DeltaTime = 1.0f / 60.0f;
    unsigned char *pixels = nullptr;
    int width = 0, height = 0;
    io.Fonts->GetTexDataAsRGBA32(&pixels, &width, &height);
    ImGuiStyle &style = ImGui::GetStyle();
    style.WindowPadding = ImVec2(0, 0);
    style.FramePadding = ImVec2(4, 3);
    frame();
    frame();
    float x = style.WindowPadding.x + style.FramePadding.x
        + ImGui::CalcTextSize("resources/tools/gfx_").x + 2.0f;
    float y = style.WindowPadding.y + style.FramePadding.y
        + ImGui::GetTextLineHeight() * 0.5f;
    mouse(io, x, y, true);
    mouse(io, x, y, false);
    mouse(io, x, y, true);
    mouse(io, x, y, false);
    ImGuiInputTextState *state = ImGui::GetInputTextState(pathId);
    if (!state)
    {
        printf("no active input state\n");
        return 1;
    }
    int start = state->GetSelectionStart();
    int end = state->GetSelectionEnd();
    printf("selection start=%d end=%d text=[%.*s]\n",
        start, end, end - start, buf + start);
    if (start != 16 || end != 28)
    {
        printf("expected selection [16,28), the filename without its period\n");
        return 2;
    }
    io.AddKeyEvent(ImGuiKey_Backspace, true);
    frame();
    io.AddKeyEvent(ImGuiKey_Backspace, false);
    frame();
    printf("after backspace=[%s]\n", buf);
    if (strcmp(buf, "resources/tools/.json") != 0)
    {
        printf("expected the period to survive Backspace\n");
        return 3;
    }
    ImGui::DestroyContext();
    printf("IMGUI_WORD_SELECT: PASS selection excludes the filepath period\n");
    return 0;
}
'''


def main():
    scratch = Path("/tmp/opencode")
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="imgui_word_", dir=scratch) as tmp:
        tmp = Path(tmp)
        source = tmp / "probe.cpp"
        source.write_text(PROBE)
        binary = tmp / "probe"
        compiler = os.environ.get("CXX", "c++")
        command = [compiler, "-std=c++17", "-O0", "-I" + str(IMGUI),
                   str(source)]
        command += [str(IMGUI / name) for name in SOURCES]
        command += ["-o", str(binary), "-lm"]
        build = subprocess.run(command, text=True, capture_output=True,
                               timeout=180)
        if build.returncode:
            print("IMGUI_WORD_SELECT: FAIL — probe build failed")
            print((build.stdout + build.stderr)[-4000:])
            return 1
        run = subprocess.run([str(binary)], text=True, capture_output=True,
                             timeout=30)
        print((run.stdout or "").rstrip())
        if run.returncode:
            print("IMGUI_WORD_SELECT: FAIL — selection regression")
            print((run.stderr or "").rstrip())
            return 1
        if "IMGUI_WORD_SELECT: PASS" not in (run.stdout or ""):
            print("IMGUI_WORD_SELECT: FAIL — missing PASS marker")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
