/**********************************************************************************************
*
*   [gX: src/tools/synth/synth_lab.cpp]
*   Synth Lab — playable demo synth with LMMS key rows, tuning and patches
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


//ai: engine-native synth instrument over gX_Synth_*: LMMS lower/upper key
//   rows, an on-screen two-octave keyboard, live scope, A4 tuning, transpose,
//   octave, the demo synth's envelope/filter/LFO/FM/delay/arp surface and
//   patch file I/O. Opened by --synth-lab, GX_TOOLS_OPEN=synth, or the editor
//   host; OPX/PAD editing stays in their script demos for now.
#include "../imgui/imgui.h"
#include "../tools_ui_scale.h"

#include "../../audio/synth.h"
#include "../../common/enum/keys.h"
#include "../../common/log.h"
#include "../../input.h"

#include <float.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern "C" gX_I1 *gX_Tools_RuntimeSynthFlag(gX_I0);
extern "C" gX_I0 gX_Tools_RequestClose(gX_I0);
extern "C" gX_I0 gX_EditorHost_CloseDecision(const gX_I8 *label);

#define SYNTH_LAB_WHITE 14
#define SYNTH_LAB_BLACK 10
#define SYNTH_LAB_NOTES 24
#define SYNTH_LAB_PATH_MAX 256

static const gX_I32 s_lowerCodes[12] = {
    gX_KEY_Z, gX_KEY_S, gX_KEY_X, gX_KEY_D, gX_KEY_C, gX_KEY_V,
    gX_KEY_G, gX_KEY_B, gX_KEY_H, gX_KEY_N, gX_KEY_J, gX_KEY_M
};
static const gX_I32 s_upperCodes[12] = {
    gX_KEY_Q, gX_KEY_TWO, gX_KEY_W, gX_KEY_THREE, gX_KEY_E, gX_KEY_R,
    gX_KEY_FIVE, gX_KEY_T, gX_KEY_SIX, gX_KEY_Y, gX_KEY_SEVEN, gX_KEY_U
};
static const gX_I32 s_whiteSemitones[SYNTH_LAB_WHITE] = {
    0, 2, 4, 5, 7, 9, 11, 12, 14, 16, 17, 19, 21, 23
};
static const gX_I32 s_blackSemitones[SYNTH_LAB_BLACK] = {
    1, 3, 6, 8, 10, 13, 15, 18, 20, 22
};
static const gX_I32 s_blackLeftWhite[SYNTH_LAB_BLACK] = {
    0, 1, 3, 4, 5, 7, 8, 10, 11, 12
};
static const char *s_noteNames[12] = {
    "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"
};
static const char *s_waveNames[6] = {
    "sine", "square", "saw", "triangle", "noise", "wavetable"
};
static const char *s_filterNames[4] = {
    "none", "lowpass", "highpass", "bandpass"
};
static const char *s_lfoTargetNames[3] = {"pitch", "amp", "filter"};
static const char *s_lfoWaveNames[5] = {
    "sine", "square", "saw", "triangle", "noise"
};
static const char *s_fmNames[5] = {
    "off", "simple", "serial", "parallel", "feedback"
};
static const char *s_arpNames[5] = {
    "off", "up", "down", "up/down", "random"
};

static gX_I32 s_noteVoice[SYNTH_LAB_NOTES];
static gX_I1 s_physicalHeld[SYNTH_LAB_NOTES];
static gX_I32 s_mouseSemitone = -1;
static gX_I32 s_mouseVoice = -1;
static gX_F32 s_tuningA4 = 440.0f;
static gX_I32 s_transpose = 0;
static gX_I32 s_octave = 0;
static gX_I1 s_sound = 0;
static gX_I8 s_patchPath[SYNTH_LAB_PATH_MAX] =
    "resources/audio/presets/synth_lab.json";
static gX_I8 s_patchName[GX_SYNTH_PATCH_NAME_MAX] = "synth lab";
static gX_I8 s_status[192] = "ready";
//ai: X2-01 — the patch capture is the saved document. Compare the current
//   patch projection with this baseline before allowing close.
static gX_Synth_Patch s_patchBaseline;
static gX_I1 s_patchBaselineValid = 0;
static gX_I1 s_synthSeenOpen = 0;

static gX_I0 SynthLab_Status(const char *fmt, ...) {
    va_list args;
    va_start(args, fmt);
    vsnprintf((char *)s_status, sizeof(s_status), fmt, args);
    va_end(args);
    gX_TraceLog(gX_LOG_INFO, "SYNTH_LAB: %s", s_status);
}

static gX_I32 SynthLab_MidiNote(gX_I32 semitone) {
    return 60 + semitone + s_octave * 12 + s_transpose;
}

static gX_F32 SynthLab_Frequency(gX_I32 semitone) {
    return gX_Synth_TunedFrequency(s_tuningA4,
        SynthLab_MidiNote(semitone) - 69);
}

static gX_I0 SynthLab_NoteName(gX_I32 semitone, char *out, size_t size) {
    gX_I32 midi = SynthLab_MidiNote(semitone);
    gX_I32 pitchClass = midi % 12;
    if (pitchClass < 0) pitchClass += 12;
    snprintf(out, size, "%s%d", s_noteNames[pitchClass], midi / 12 - 1);
}

static gX_I32 SynthLab_Play(gX_F32 frequency) {
    if (g_synth.arp.mode != GX_SYNTH_ARP_OFF) {
        gX_Synth_Arp_NoteOn(frequency, 0.8f);
        return -2;
    }
    return gX_Synth_NoteOn(frequency, 0.8f, g_synth.defaultWaveform);
}

static gX_I0 SynthLab_Stop(gX_I32 *voice, gX_I32 semitone) {
    if (*voice == -2) {
        gX_Synth_Arp_NoteOff(SynthLab_Frequency(semitone));
    } else if (*voice >= 0) {
        gX_Synth_NoteOff((gX_U32)*voice);
    }
    *voice = -1;
}

static gX_I0 SynthLab_TraceNote(const char *event, const char *source,
    gX_I32 semitone) {
    const char *trace = getenv("GX_SYNTH_LAB_TRACE");
    if (!trace || trace[0] == '0' || trace[0] == '\0') return;
    char name[16];
    SynthLab_NoteName(semitone, name, sizeof(name));
    gX_TraceLog(gX_LOG_INFO,
        "SYNTH_LAB_NOTE: %s source=%s semitone=%d note=%s midi=%d hz=%.3f",
        event, source, semitone, name, SynthLab_MidiNote(semitone),
        SynthLab_Frequency(semitone));
}

static gX_I0 SynthLab_ReleasePhysical(gX_I0) {
    for (gX_I32 i = 0; i < SYNTH_LAB_NOTES; i++) {
        if (!s_physicalHeld[i]) continue;
        s_physicalHeld[i] = 0;
        SynthLab_TraceNote("off", "key", i);
        SynthLab_Stop(&s_noteVoice[i], i);
    }
}

static gX_I0 SynthLab_ReleaseMouse(gX_I0) {
    if (s_mouseVoice != -1 && s_mouseSemitone >= 0) {
        SynthLab_TraceNote("off", "mouse", s_mouseSemitone);
        SynthLab_Stop(&s_mouseVoice, s_mouseSemitone);
    }
    s_mouseVoice = -1;
    s_mouseSemitone = -1;
}

static gX_I0 SynthLab_ReleaseAll(gX_I0) {
    SynthLab_ReleasePhysical();
    SynthLab_ReleaseMouse();
    gX_Synth_Arp_AllNotesOff();
    gX_Synth_AllNotesOff();
}

static gX_I1 SynthLab_NoteHeld(gX_I32 semitone) {
    if (s_noteVoice[semitone] != -1) return 1;
    return s_mouseSemitone == semitone && s_mouseVoice != -1;
}

static gX_I32 SynthLab_KeyAt(ImVec2 mouse, ImVec2 pos, gX_F32 width,
    gX_F32 height) {
    if (mouse.x < pos.x || mouse.x > pos.x + width
        || mouse.y < pos.y || mouse.y > pos.y + height) return -1;
    gX_F32 whiteWidth = width / (gX_F32)SYNTH_LAB_WHITE;
    gX_F32 blackWidth = whiteWidth * 0.62f;
    gX_F32 blackHeight = height * 0.62f;
    if (mouse.y <= pos.y + blackHeight) {
        for (gX_I32 i = 0; i < SYNTH_LAB_BLACK; i++) {
            gX_F32 x = pos.x + (gX_F32)(s_blackLeftWhite[i] + 1) * whiteWidth
                - blackWidth * 0.5f;
            if (mouse.x >= x && mouse.x <= x + blackWidth)
                return s_blackSemitones[i];
        }
    }
    gX_I32 white = (gX_I32)((mouse.x - pos.x) / whiteWidth);
    if (white < 0) white = 0;
    if (white >= SYNTH_LAB_WHITE) white = SYNTH_LAB_WHITE - 1;
    return s_whiteSemitones[white];
}

static gX_I0 SynthLab_PollPhysical(gX_I1 focused) {
    if (!focused) {
        SynthLab_ReleasePhysical();
        return;
    }
    for (gX_I32 row = 0; row < 2; row++) {
        const gX_I32 *codes = row == 0 ? s_lowerCodes : s_upperCodes;
        for (gX_I32 i = 0; i < 12; i++) {
            gX_I32 semitone = row * 12 + i;
            gX_I1 down = input.keyboard.keys[codes[i]].state.DOWN ? 1 : 0;
            if (down && !s_physicalHeld[semitone]) {
                s_physicalHeld[semitone] = 1;
                SynthLab_TraceNote("on", "key", semitone);
                s_noteVoice[semitone] =
                    SynthLab_Play(SynthLab_Frequency(semitone));
            } else if (!down && s_physicalHeld[semitone]) {
                s_physicalHeld[semitone] = 0;
                SynthLab_TraceNote("off", "key", semitone);
                SynthLab_Stop(&s_noteVoice[semitone], semitone);
            }
        }
    }
}

static gX_I0 SynthLab_PollMouse(gX_I1 active, ImVec2 pos, gX_F32 width,
    gX_F32 height) {
    if (!active) {
        SynthLab_ReleaseMouse();
        return;
    }
    gX_I32 semitone = SynthLab_KeyAt(ImGui::GetIO().MousePos, pos, width,
        height);
    if (semitone == s_mouseSemitone) return;
    SynthLab_ReleaseMouse();
    if (semitone < 0) return;
    s_mouseSemitone = semitone;
    SynthLab_TraceNote("on", "mouse", semitone);
    s_mouseVoice = SynthLab_Play(SynthLab_Frequency(semitone));
}

static gX_I0 SynthLab_Scope(gX_I0) {
    ImVec2 pos = ImGui::GetCursorScreenPos();
    gX_F32 width = ImGui::GetContentRegionAvail().x;
    gX_F32 height = 70.0f * gX_Tools_UI_Scale();
    ImGui::InvisibleButton("##synth_scope", ImVec2(width, height));
    ImDrawList *draw = ImGui::GetWindowDrawList();
    ImVec2 maxPos(pos.x + width, pos.y + height);
    draw->AddRectFilled(pos, maxPos, IM_COL32(16, 20, 28, 235));
    draw->AddLine(ImVec2(pos.x, pos.y + height * 0.5f),
        ImVec2(maxPos.x, pos.y + height * 0.5f),
        IM_COL32(62, 80, 104, 140));
    draw->AddRect(pos, maxPos, IM_COL32(70, 90, 120, 200));
    gX_Synth_ScopeSnapshot scope;
    if (!gX_Synth_Scope_Snapshot(&scope)) return;
    gX_U32 count = scope.count;
    if (count > 512) count = 512;
    if (count > 1) {
        ImVec2 prev(pos.x, pos.y + height * 0.5f);
        for (gX_U32 i = 0; i < count; i++) {
            gX_U32 index = (scope.write + GX_SYNTH_SCOPE_SIZE
                - count + i) % GX_SYNTH_SCOPE_SIZE;
            gX_F32 value = scope.samples[index];
            if (value < -1.0f) value = -1.0f;
            if (value > 1.0f) value = 1.0f;
            ImVec2 point(pos.x + width * (gX_F32)i / (gX_F32)(count - 1),
                pos.y + height * (0.5f - value * 0.45f));
            if (i > 0) draw->AddLine(prev, point,
                IM_COL32(120, 220, 180, 255), 1.25f);
            prev = point;
        }
    }
}

static gX_I0 SynthLab_Keyboard(gX_I0) {
    ImVec2 pos = ImGui::GetCursorScreenPos();
    gX_F32 width = ImGui::GetContentRegionAvail().x;
    gX_F32 height = 130.0f * gX_Tools_UI_Scale();
    ImGui::InvisibleButton("##synth_keys", ImVec2(width, height));
    gX_I1 active = ImGui::IsItemActive();
    SynthLab_PollMouse(active, pos, width, height);

    ImDrawList *draw = ImGui::GetWindowDrawList();
    gX_F32 whiteWidth = width / (gX_F32)SYNTH_LAB_WHITE;
    for (gX_I32 i = 0; i < SYNTH_LAB_WHITE; i++) {
        ImVec2 minPos(pos.x + whiteWidth * (gX_F32)i, pos.y);
        ImVec2 maxPos(minPos.x + whiteWidth - 1.0f, pos.y + height);
        gX_I1 held = SynthLab_NoteHeld(s_whiteSemitones[i]);
        ImU32 fill = held ? IM_COL32(120, 220, 180, 255)
            : IM_COL32(232, 236, 242, 255);
        draw->AddRectFilled(minPos, maxPos, fill, 3.0f);
        draw->AddRect(minPos, maxPos, IM_COL32(38, 44, 56, 255), 3.0f);
    }
    gX_F32 blackWidth = whiteWidth * 0.62f;
    gX_F32 blackHeight = height * 0.62f;
    for (gX_I32 i = 0; i < SYNTH_LAB_BLACK; i++) {
        gX_F32 x = pos.x + (gX_F32)(s_blackLeftWhite[i] + 1) * whiteWidth
            - blackWidth * 0.5f;
        ImVec2 minPos(x, pos.y);
        ImVec2 maxPos(x + blackWidth, pos.y + blackHeight);
        gX_I1 held = SynthLab_NoteHeld(s_blackSemitones[i]);
        ImU32 fill = held ? IM_COL32(84, 176, 146, 255)
            : IM_COL32(24, 28, 36, 255);
        draw->AddRectFilled(minPos, maxPos, fill, 2.0f);
        draw->AddRect(minPos, maxPos, IM_COL32(10, 12, 16, 255), 2.0f);
    }
    ImFont *font = ImGui::GetFont();
    gX_F32 fontSize = ImGui::GetFontSize() * 0.72f;
    for (gX_I32 i = 0; i < SYNTH_LAB_WHITE; i += 7) {
        char label[16];
        SynthLab_NoteName(s_whiteSemitones[i], label, sizeof(label));
        ImVec2 textSize = font->CalcTextSizeA(fontSize, FLT_MAX, 0.0f, label);
        draw->AddText(font, fontSize,
            ImVec2(pos.x + whiteWidth * (gX_F32)i
                + (whiteWidth - textSize.x) * 0.5f,
                pos.y + height - textSize.y - 6.0f),
            IM_COL32(48, 54, 66, 255), label);
    }
}

static gX_I0 SynthLab_CapturePatch(gX_Synth_Patch *patch) {
    gX_Synth_Patch_Init(patch);
    strncpy((char *)patch->name, (const char *)s_patchName,
        GX_SYNTH_PATCH_NAME_MAX - 1);
    patch->waveform = g_synth.defaultWaveform;
    patch->attackTime = g_synth.defaultAttackTime;
    patch->decayTime = g_synth.defaultDecayTime;
    patch->sustainLevel = g_synth.defaultSustainLevel;
    patch->releaseTime = g_synth.defaultReleaseTime;
    patch->filterMode = g_synth.defaultFilterMode;
    patch->filterCutoff = g_synth.defaultFilterCutoff;
    patch->filterRes = g_synth.defaultFilterRes;
    patch->lfoTarget = g_synth.defaultLfoTarget;
    patch->lfoFreq = g_synth.defaultLfoFreq;
    patch->lfoDepth = g_synth.defaultLfoDepth;
    patch->lfoWaveform = g_synth.defaultLfoWaveform;
    patch->pulseWidth = g_synth.defaultPulseWidth;
    patch->portamentoTime = g_synth.defaultPortamentoTime;
    patch->fm = g_synth.defaultFM;
}

static gX_I0 SynthLab_ApplyPatch(gX_Synth_Patch *patch) {
    gX_Synth_Patch_Apply(patch);
    g_synth.defaultFM = patch->fm;
    gX_Synth_ApplyDefaultsToActive();
    strncpy((char *)s_patchName, (const char *)patch->name,
        GX_SYNTH_PATCH_NAME_MAX - 1);
    s_patchName[GX_SYNTH_PATCH_NAME_MAX - 1] = '\0';
}

static gX_I1 SynthLab_PatchExists(const char *path) {
    FILE *file = fopen(path, "rb");
    if (!file) return 0;
    fclose(file);
    return 1;
}

static gX_I0 SynthLab_CaptureBaseline(void) {
    SynthLab_CapturePatch(&s_patchBaseline);
    s_patchBaselineValid = 1;
}

static gX_I1 SynthLab_PatchDirty(void) {
    if (!s_patchBaselineValid) return 0;
    gX_Synth_Patch current;
    SynthLab_CapturePatch(&current);
    return memcmp(&current, &s_patchBaseline, sizeof(current)) != 0;
}

static gX_I32 SynthLab_SavePatch(const gX_I8 *path) {
    gX_Synth_Patch patch;
    SynthLab_CapturePatch(&patch);
    gX_I32 rc = gX_Synth_Patch_Save(&patch, path);
    if (rc == 0) {
        SynthLab_CaptureBaseline();
        SynthLab_Status("saved %s", path);
    } else {
        SynthLab_Status("SAVE FAILED -> %s", path);
    }
    return rc;
}

static gX_I32 SynthLab_LoadPatch(const gX_I8 *path) {
    gX_Synth_Patch patch;
    gX_I32 rc = gX_Synth_Patch_Load(&patch, path);
    if (rc == 0) {
        SynthLab_ApplyPatch(&patch);
        SynthLab_CaptureBaseline();
        SynthLab_Status("loaded %s", path);
    } else {
        SynthLab_Status("LOAD FAILED <- %s", path);
    }
    return rc;
}

extern "C" gX_I1 gX_Tools_Synth_CloseGuard(gX_I0);
extern "C" gX_I1 gX_Tools_Synth_CloseGuard(gX_I0) {
    if (!*gX_Tools_RuntimeSynthFlag()) return 1;
    if (!SynthLab_PatchDirty()) return 1;
    gX_EditorHost_CloseDecision((const gX_I8 *)"Synth Lab");
    return 0;
}

extern "C" gX_I0 gX_Tools_Synth_Reset(gX_I0);
extern "C" gX_I0 gX_Tools_Synth_Reset(gX_I0) {
    s_synthSeenOpen = 0;
    s_patchBaselineValid = 0;
    for (gX_I32 i = 0; i < SYNTH_LAB_NOTES; i++) {
        s_noteVoice[i] = -1;
        s_physicalHeld[i] = 0;
    }
    s_mouseSemitone = -1;
    s_mouseVoice = -1;
    gX_Synth_AllNotesOff();
    gX_Synth_Arp_AllNotesOff();
    s_sound = gX_Synth_IsMuted() ? 0 : 1;
    const char *path = getenv("GX_SYNTH_LAB_PATCH");
    if (path && path[0]) {
        strncpy((char *)s_patchPath, path, SYNTH_LAB_PATH_MAX - 1);
        s_patchPath[SYNTH_LAB_PATH_MAX - 1] = '\0';
    }
    const char *a4 = getenv("GX_SYNTH_LAB_A4");
    if (a4 && a4[0]) {
        gX_F32 value = (gX_F32)atof(a4);
        if (value >= 415.0f && value <= 466.0f) s_tuningA4 = value;
    }
    const char *transpose = getenv("GX_SYNTH_LAB_TRANSPOSE");
    if (transpose && transpose[0]) {
        gX_I32 value = atoi(transpose);
        if (value >= -24 && value <= 24) s_transpose = value;
    }
    const char *octave = getenv("GX_SYNTH_LAB_OCTAVE");
    if (octave && octave[0]) {
        gX_I32 value = atoi(octave);
        if (value >= -3 && value <= 3) s_octave = value;
    }
    const char *selftest = getenv("GX_SYNTH_LAB_SELFTEST");
    if (selftest && selftest[0] && selftest[0] != '0') {
        gX_Synth_Patch saved;
        SynthLab_CapturePatch(&saved);
        gX_I32 saveRc = gX_Synth_Patch_Save(&saved, s_patchPath);
        gX_Synth_SetDefaultWaveform(GX_SYNTH_WAVE_SAWTOOTH);
        gX_Synth_SetDefaultADSR(0.5f, 0.5f, 0.5f, 0.5f);
        gX_Synth_Patch loaded;
        gX_I32 loadRc = gX_Synth_Patch_Load(&loaded, s_patchPath);
        if (saveRc == 0 && loadRc == 0) SynthLab_ApplyPatch(&loaded);
        if (saveRc == 0 && loadRc == 0
            && g_synth.defaultWaveform == saved.waveform
            && fabsf(g_synth.defaultAttackTime - saved.attackTime) < 1e-4f
            && fabsf(g_synth.defaultFM.op1Ratio - saved.fm.op1Ratio) < 1e-4f)
            SynthLab_Status("selftest ok");
        else
            SynthLab_Status("selftest FAIL");
        return;
    }
    SynthLab_Status("ready — Z/S/X/D/C lower row, Q/2/W/3/E upper row");
}

extern "C" gX_I0 gX_Tools_Synth_Shutdown(gX_I0);
extern "C" gX_I0 gX_Tools_Synth_Shutdown(gX_I0) {
    SynthLab_ReleaseAll();
}

extern "C" gX_I0 gX_Tools_Synth_Draw(gX_I0);
extern "C" gX_I0 gX_Tools_Synth_Draw(gX_I0) {
    gX_I1 open = *gX_Tools_RuntimeSynthFlag();
    if (!open) {
        s_synthSeenOpen = 0;
        SynthLab_ReleaseAll();
        return;
    }
    if (!s_synthSeenOpen) {
        SynthLab_CaptureBaseline();
        s_synthSeenOpen = 1;
    }
#ifndef GX_LEAN_RELEASE
    {
        static gX_I1 testEditDone = 0;
        const gX_I8 *testEdit = getenv("GX_SYNTH_TEST_EDIT");
        if (!testEditDone && s_patchBaselineValid && testEdit
            && testEdit[0] && testEdit[0] != '0') {
            testEditDone = 1;
            snprintf((char *)s_patchName, sizeof(s_patchName),
                "synth edit");
            gX_TraceLog(gX_LOG_INFO, "SYNTH_LAB: test dirty");
        }
    }
    {
        //ai: exercise the same checked patch saver the buttons use.
        static gX_I1 testSaveDone = 0;
        const gX_I8 *testSave = getenv("GX_SYNTH_TEST_SAVE");
        if (!testSaveDone && testSave && testSave[0]
            && SynthLab_PatchDirty()) {
            testSaveDone = 1;
            SynthLab_SavePatch((const gX_I8 *)testSave);
        }
    }
#endif

    gX_F32 windowHeight = ImGui::GetIO().DisplaySize.y - 40.0f;
    if (windowHeight > 780.0f) windowHeight = 780.0f;
    if (windowHeight < 520.0f) windowHeight = 520.0f;
    ImGui::SetNextWindowSize(
        ImVec2(gX_Tools_UI_ScaleWidth(640.0f), windowHeight),
        ImGuiCond_FirstUseEver);
    ImGui::SetNextWindowPos(ImVec2(80.0f, 40.0f), ImGuiCond_FirstUseEver);
    if (ImGui::Begin("gX Tools - Synth Lab", &open)) {
        gX_I1 focused = ImGui::IsWindowFocused(
            ImGuiFocusedFlags_RootAndChildWindows);
        gX_I1 keysAllowed = focused && !ImGui::GetIO().WantTextInput;
        SynthLab_PollPhysical(keysAllowed);

        if (ImGui::Button(s_sound ? "SOUND ON" : "SOUND OFF")) {
            s_sound = s_sound ? 0 : 1;
            gX_Synth_SetMuted(s_sound ? 0 : 1);
            SynthLab_Status("sound %s", s_sound ? "on" : "off");
        }
        ImGui::SameLine();
        if (ImGui::Button("All notes off")) {
            SynthLab_ReleaseAll();
            SynthLab_Status("all notes off");
        }
        ImGui::SameLine();
        ImGui::TextDisabled("A4 %.1f Hz  transpose %+d  octave %+d",
            s_tuningA4, s_transpose, s_octave);

        gX_F32 volume = g_synth.masterVolume;
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        if (ImGui::SliderFloat("master volume", &volume, 0.0f, 1.5f, "%.2f"))
            gX_Synth_SetMasterVolume(volume);

        SynthLab_Scope();
        SynthLab_Keyboard();

        ImGui::SeparatorText("tuning");
        gX_F32 tuning = s_tuningA4;
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        if (ImGui::SliderFloat("A4 reference", &tuning, 415.0f, 466.0f,
                "%.1f Hz")) {
            s_tuningA4 = tuning;
            SynthLab_ReleaseAll();
        }
        ImGui::SameLine();
        if (ImGui::SmallButton("440")) {
            s_tuningA4 = 440.0f;
            SynthLab_ReleaseAll();
        }
        ImGui::SameLine();
        if (ImGui::SmallButton("432")) {
            s_tuningA4 = 432.0f;
            SynthLab_ReleaseAll();
        }
        ImGui::SameLine();
        if (ImGui::SmallButton("415")) {
            s_tuningA4 = 415.0f;
            SynthLab_ReleaseAll();
        }
        gX_I32 transpose = s_transpose;
        gX_I32 octave = s_octave;
        ImGui::SetNextItemWidth(180.0f * gX_Tools_UI_Scale());
        if (ImGui::SliderInt("transpose", &transpose, -24, 24, "%+d st")) {
            s_transpose = transpose;
            SynthLab_ReleaseAll();
        }
        ImGui::SameLine();
        ImGui::SetNextItemWidth(140.0f * gX_Tools_UI_Scale());
        if (ImGui::SliderInt("octave", &octave, -3, 3, "%+d")) {
            s_octave = octave;
            SynthLab_ReleaseAll();
        }

        ImGui::SeparatorText("oscillator");
        gX_I32 waveform = g_synth.defaultWaveform;
        ImGui::SetNextItemWidth(160.0f * gX_Tools_UI_Scale());
        if (ImGui::Combo("waveform", &waveform, s_waveNames, 6))
            gX_Synth_SetDefaultWaveform(waveform);
        if (waveform == GX_SYNTH_WAVE_WAVETABLE) {
            gX_I32 slot = g_synth.defaultWavetableIndex;
            ImGui::SameLine();
            ImGui::SetNextItemWidth(80.0f * gX_Tools_UI_Scale());
            if (ImGui::SliderInt("table", &slot, 0, GX_SYNTH_MAX_WT - 1))
                g_synth.defaultWavetableIndex = slot;
            ImGui::SameLine();
            ImGui::TextDisabled("%s", (slot >= 0
                && (gX_U32)slot < GX_SYNTH_MAX_WT
                && g_synth.wavetables[slot].loaded) ? "loaded" : "empty");
        }
        gX_F32 pulse = g_synth.defaultPulseWidth;
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        if (ImGui::SliderFloat("pulse width", &pulse, 0.01f, 0.99f, "%.2f"))
            gX_Synth_SetDefaultPulseWidth(pulse);

        ImGui::SeparatorText("envelope");
        gX_F32 attack = g_synth.defaultAttackTime;
        gX_F32 decay = g_synth.defaultDecayTime;
        gX_F32 sustain = g_synth.defaultSustainLevel;
        gX_F32 release = g_synth.defaultReleaseTime;
        gX_I1 adsr = 0;
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        adsr |= ImGui::SliderFloat("attack", &attack, 0.001f, 4.0f,
            "%.3f s");
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        adsr |= ImGui::SliderFloat("decay", &decay, 0.001f, 4.0f,
            "%.3f s");
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        adsr |= ImGui::SliderFloat("sustain", &sustain, 0.0f, 1.0f,
            "%.2f");
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        adsr |= ImGui::SliderFloat("release", &release, 0.001f, 6.0f,
            "%.3f s");
        if (adsr)
            gX_Synth_SetDefaultADSR(attack, decay, sustain, release);

        ImGui::SeparatorText("filter");
        gX_I32 filter = g_synth.defaultFilterMode + 1;
        ImGui::SetNextItemWidth(160.0f * gX_Tools_UI_Scale());
        if (filter < 0) filter = 0;
        if (filter > 3) filter = 3;
        if (ImGui::Combo("mode", &filter, s_filterNames, 4))
            gX_Synth_SetDefaultFilter(filter - 1,
                g_synth.defaultFilterCutoff, g_synth.defaultFilterRes);
        gX_F32 cutoff = g_synth.defaultFilterCutoff;
        gX_F32 resonance = g_synth.defaultFilterRes;
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        gX_I1 filterChanged = ImGui::SliderFloat("cutoff", &cutoff,
            0.001f, 0.999f, "%.3f");
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        filterChanged |= ImGui::SliderFloat("resonance", &resonance,
            0.0f, 1.0f, "%.2f");
        if (filterChanged)
            gX_Synth_SetDefaultFilter(filter - 1, cutoff, resonance);

        ImGui::SeparatorText("LFO");
        gX_I32 lfoTarget = g_synth.defaultLfoTarget;
        gX_I32 lfoWave = g_synth.defaultLfoWaveform;
        gX_F32 lfoFreq = g_synth.defaultLfoFreq;
        gX_F32 lfoDepth = g_synth.defaultLfoDepth;
        gX_I1 lfoChanged = 0;
        ImGui::SetNextItemWidth(140.0f * gX_Tools_UI_Scale());
        lfoChanged |= ImGui::Combo("target", &lfoTarget, s_lfoTargetNames, 3);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(140.0f * gX_Tools_UI_Scale());
        lfoChanged |= ImGui::Combo("shape", &lfoWave, s_lfoWaveNames, 5);
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        lfoChanged |= ImGui::SliderFloat("rate", &lfoFreq, 0.0f, 20.0f,
            "%.2f Hz");
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        lfoChanged |= ImGui::SliderFloat("depth", &lfoDepth, 0.0f, 1.0f,
            "%.2f");
        if (lfoChanged)
            gX_Synth_SetDefaultLFO(lfoFreq, lfoDepth, lfoWave, lfoTarget);

        ImGui::SeparatorText("FM");
        gX_I32 fmAlgorithm = g_synth.defaultFM.algorithm;
        gX_F32 op1Ratio = g_synth.defaultFM.op1Ratio;
        gX_F32 op1Level = g_synth.defaultFM.op1Level;
        gX_F32 op2Ratio = g_synth.defaultFM.op2Ratio;
        gX_F32 op2Level = g_synth.defaultFM.op2Level;
        gX_F32 feedback = g_synth.defaultFM.feedback;
        gX_I1 fmChanged = 0;
        ImGui::SetNextItemWidth(160.0f * gX_Tools_UI_Scale());
        fmChanged |= ImGui::Combo("algorithm", &fmAlgorithm, s_fmNames, 5);
        ImGui::SetNextItemWidth(150.0f * gX_Tools_UI_Scale());
        fmChanged |= ImGui::SliderFloat("op1 ratio", &op1Ratio, 0.0f, 8.0f,
            "%.2f");
        ImGui::SameLine();
        ImGui::SetNextItemWidth(150.0f * gX_Tools_UI_Scale());
        fmChanged |= ImGui::SliderFloat("op1 level", &op1Level, 0.0f, 1.0f,
            "%.2f");
        ImGui::SetNextItemWidth(150.0f * gX_Tools_UI_Scale());
        fmChanged |= ImGui::SliderFloat("op2 ratio", &op2Ratio, 0.0f, 8.0f,
            "%.2f");
        ImGui::SameLine();
        ImGui::SetNextItemWidth(150.0f * gX_Tools_UI_Scale());
        fmChanged |= ImGui::SliderFloat("op2 level", &op2Level, 0.0f, 1.0f,
            "%.2f");
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        fmChanged |= ImGui::SliderFloat("feedback", &feedback, 0.0f, 1.0f,
            "%.2f");
        if (fmChanged)
            gX_Synth_SetDefaultFM(fmAlgorithm, op1Ratio, op1Level, op2Ratio,
                op2Level, feedback);

        ImGui::SeparatorText("performance");
        gX_F32 portamento = g_synth.defaultPortamentoTime;
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        if (ImGui::SliderFloat("portamento", &portamento, 0.0f, 2.0f,
                "%.2f s"))
            gX_Synth_SetDefaultPortamento(portamento);

        gX_I1 delayOn = g_synth.delay.enabled;
        if (ImGui::Checkbox("delay", &delayOn))
            gX_Synth_Delay_Enable(delayOn);
        gX_F32 delayTime = g_synth.delay.delayTime;
        gX_F32 delayFeedback = g_synth.delay.feedback;
        gX_F32 delayMix = g_synth.delay.mix;
        gX_F32 delaySpread = g_synth.delay.stereoSpread;
        gX_I1 delayChanged = 0;
        ImGui::SetNextItemWidth(150.0f * gX_Tools_UI_Scale());
        delayChanged |= ImGui::SliderFloat("time", &delayTime, 0.02f, 2.0f,
            "%.2f s");
        ImGui::SameLine();
        ImGui::SetNextItemWidth(150.0f * gX_Tools_UI_Scale());
        delayChanged |= ImGui::SliderFloat("feedback", &delayFeedback, 0.0f,
            0.95f, "%.2f");
        ImGui::SetNextItemWidth(150.0f * gX_Tools_UI_Scale());
        delayChanged |= ImGui::SliderFloat("mix", &delayMix, 0.0f, 1.0f,
            "%.2f");
        ImGui::SameLine();
        ImGui::SetNextItemWidth(150.0f * gX_Tools_UI_Scale());
        delayChanged |= ImGui::SliderFloat("spread", &delaySpread, 0.0f, 1.0f,
            "%.2f");
        if (delayChanged)
            gX_Synth_Delay_Set(delayTime, delayFeedback, delayMix,
                delaySpread);

        gX_I32 arpMode = g_synth.arp.mode;
        ImGui::SetNextItemWidth(160.0f * gX_Tools_UI_Scale());
        if (ImGui::Combo("arp", &arpMode, s_arpNames, 5)) {
            gX_Synth_Arp_SetMode(arpMode);
            SynthLab_ReleaseAll();
        }
        gX_F32 arpRate = g_synth.arp.rate;
        gX_F32 arpGate = g_synth.arp.gate;
        ImGui::SetNextItemWidth(150.0f * gX_Tools_UI_Scale());
        if (ImGui::SliderFloat("arp rate", &arpRate, 0.02f, 1.0f,
                "%.2f s"))
            gX_Synth_Arp_SetRate(arpRate);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(150.0f * gX_Tools_UI_Scale());
        if (ImGui::SliderFloat("arp gate", &arpGate, 0.05f, 1.0f,
                "%.2f"))
            gX_Synth_Arp_SetGate(arpGate);

        ImGui::SeparatorText("patch");
        ImGui::SetNextItemWidth(220.0f * gX_Tools_UI_Scale());
        ImGui::InputText("name", (char *)s_patchName,
            sizeof(s_patchName));
        ImGui::SetNextItemWidth(-1.0f);
        ImGui::InputText("path", (char *)s_patchPath, sizeof(s_patchPath));
        if (ImGui::Button("Init")) {
            gX_Synth_Patch patch;
            gX_Synth_Patch_Init(&patch);
            SynthLab_ApplyPatch(&patch);
            SynthLab_Status("initialized");
        }
        ImGui::SameLine();
        if (ImGui::Button("Save")) {
            SynthLab_SavePatch((const gX_I8 *)s_patchPath);
        }
        ImGui::SameLine();
        if (ImGui::Button("Load")) {
            if (!SynthLab_PatchExists((const char *)s_patchPath)) {
                SynthLab_Status("missing %s", s_patchPath);
            } else {
                SynthLab_LoadPatch((const gX_I8 *)s_patchPath);
            }
        }
        ImGui::SameLine();
        ImGui::TextDisabled("%s", s_status);
    }
    ImGui::End();
    if (!open) gX_Tools_RequestClose();
}
