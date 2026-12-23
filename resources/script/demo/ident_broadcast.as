//ai: gX shell non-GFX ident demo — a broadcast test-card ident assembled
//   from the Background renderer, TextWriter tagged draws, the Overlay paint
//   list and the Synth/OPX/PAD audio engines. No 3D GFX scene is involved.
//
//   Run:  ./build/scripting/gX_build --module build/scripting/gx_shell.so \
//             --script resources/script/demo/ident_broadcast.as
//   (the boot scan only reads flat resources/script/*.as, so the demo stays
//   inert unless started explicitly).
//
//   Keys: Space next card, 1-4 select card, A auto cycle, M sound mute,
//         F cycle fonts (bundled CC0 fonts + optional external font),
//         B cycle background preset/backdrop. Engines start muted (gX
//         default); press M or launch with GX_*_MUTE=0 to open audio.
//
//   Optional external CJK font: seed shell state keys "ident_font_path" and
//   "ident_font_charset" (for example with a local FZKai file and a short
//   UTF-8 charset) before launch; F cycles it in, and the demo never bundles
//   the font. Bundled CC0 fonts stay the deterministic fallback.
//
//   Self-test: run with state key "ident_selftest" = 1 (optionally
//   "ident_preset_path" for the preset round-trip and "ident_capture" = 1
//   for a screenshot request via GX_SCREENSHOT_DIR). The scripting gate runs
//   the self-test and an interactive boot smoke.

// ---- state ------------------------------------------------------------------

int gCard = 0;
float gCardTime = 0.0f;
float gShowTime = 0.0f;
bool gAuto = true;
bool gSound = false;
bool gHasExternalFont = false;
int gFontMode = 0;
int gBgPreset = 0;
string gExternalFontPath = "";
string gExternalFontCharset = "";
string gFontLabel = "";
string gStatus = "";
int gOpxVoice = -1;
int gSynthVoice = -1;
int[] gPadVoices;
int gPadCount = 0;

float[] gRoots = { 110.0f, 146.83f, 98.0f, 130.81f };
float[] gShape = { 1.0f, 1.5f, 2.0f };

// ---- card copy --------------------------------------------------------------

string CardTitle(int card)
{
    if (card == 0) return "gX";
    if (card == 1) return "PICTURE";
    if (card == 2) return "TYPE";
    return "SOUND";
}

string CardSubtitle(int card)
{
    if (card == 0) return "BROADCAST IDENT / CH 320";
    if (card == 1) return "PICTURE / PROCEDURAL BACKDROP";
    if (card == 2) return "TYPE / CUSTOM FONT STACK";
    return "SOUND / SYNTH + OPX + PAD";
}

string CardTag(int card)
{
    if (card == 0) return "CARD 01 / 04  -  SIGN-ON";
    if (card == 1) return "CARD 02 / 04  -  TEST CARD";
    if (card == 2) return "CARD 03 / 04  -  TYPOGRAPHY";
    return "CARD 04 / 04  -  PLAYOUT";
}

string CardBody(int card, int line)
{
    if (card == 0) {
        if (line == 0) return "An engine-native broadcast test card assembled from";
        if (line == 1) return "Background, TextWriter, Overlay and the audio engines.";
        return "No 3D GFX pass is running behind this transmission.";
    }
    if (card == 1) {
        if (line == 0) return "The project SMPTE test card warped by live sinusoids.";
        if (line == 1) return "Each card change reconfigures the duotone look and";
        return "fires a Background pulse, warp or shake reaction.";
    }
    if (card == 2) {
        if (line == 0) return "Tagged overlay captions use bundled CC0 fonts, with an";
        if (line == 1) return "optional external CJK face loaded through the shared";
        return "gX_TextWriter_LoadFont path. Press F to cycle faces.";
    }
    if (line == 0) return "Every card change cues a PAD chord, an OPX bell and a";
    if (line == 1) return "SYNTH stab. The engines boot muted: press M to open";
    return "the transmission and A to hold the card cycle.";
}

string CardAccentColor(int card)
{
    if (card == 0) return "yellow";
    if (card == 1) return "cyan";
    if (card == 2) return "green";
    return "magenta";
}

// ---- helpers ----------------------------------------------------------------

string SizeTag(float size)
{
    if (size < 8.0f) size = 8.0f;
    return "<size v='" + int(size) + "' />";
}

string TeletextTag()
{
    return "<font path='resources/font/EuropeanTeletext.ttf' />";
}

void DrawRight(string text, float rightX, float y, float sizeHint)
{
    float width = TextWriter_MeasureTagged(text, sizeHint);
    TextWriter_DrawTagged(text, rightX - width, y, sizeHint);
}

// ---- fonts ------------------------------------------------------------------

bool ApplyFontMode(int mode)
{
    if (mode == 1) {
        TextWriter_SetFontWithCharset("resources/font/EuropeanTeletext.ttf",
            "gX 320 BROADCAST");
        if (TextWriter_HasFont()) {
            gFontMode = 1;
            gFontLabel = "European Teletext / CC0";
            return true;
        }
    } else if (mode == 2 && gHasExternalFont) {
        TextWriter_SetFontWithCharset(gExternalFontPath, gExternalFontCharset);
        if (TextWriter_HasFont()) {
            gFontMode = 2;
            gFontLabel = "External CJK / charset";
            return true;
        }
    }
    TextWriter_SetFontWithCharset("resources/font/KenneyMiniSquareMono.ttf",
        "gX 320 BROADCAST");
    gFontMode = 0;
    gFontLabel = "Kenney Mini Square / CC0";
    if (!TextWriter_HasFont()) {
        TextWriter_ResetFont();
        gFontLabel = "default fallback";
        gStatus = "font load failed - default fallback";
        return false;
    }
    return true;
}

void SetupFont()
{
    gHasExternalFont = false;
    gExternalFontPath = ScriptGetString("ident_font_path");
    gExternalFontCharset = ScriptGetString("ident_font_charset");
    if (gExternalFontPath != "") {
        if (gExternalFontCharset == "") {
            gExternalFontCharset = "放送開始試験電波";
        }
        TextWriter_SetFontWithCharset(gExternalFontPath, gExternalFontCharset);
        gHasExternalFont = TextWriter_HasFont();
        if (!gHasExternalFont) {
            TextWriter_ResetFont();
            gStatus = "external font missing - CC0 fallback";
        }
    }
    ApplyFontMode(0);
}

void CycleFont()
{
    int modes = gHasExternalFont ? 3 : 2;
    int next = (gFontMode + 1) % modes;
    if (!ApplyFontMode(next)) ApplyFontMode(0);
    gStatus = "FONT // " + gFontLabel;
}

// ---- background -------------------------------------------------------------

void SetupBackground()
{
    SwitchScene(SCENE_RENDERER_BACKGROUND);
    Sleep(150.0f);
    Background_LoadBuiltIn(BG_PRESET_TITLE2);
    Background_SetTexture("resources/texture/misc/testcard.png");
    int waited = 0;
    while (!Background_IsTextureReady() && waited < 120) {
        Sleep(50.0f);
        waited++;
    }
    Background_SetParamEnable(true);
    Background_SetBoundaryEnable(false);
    Background_SetHdmaEnable(false);
    Background_SetUseTransformMatrix(false);
    Background_SetUseDirectMatrix(false);
    Background_SetPaletteEnable(true);
    Background_SetPaletteSize(256.0f);
    Background_SetPaletteRowCount(16);
    Background_SetPaletteAmount(24.0f);
    Background_SetPaletteFrequency(0.65f);
    Background_SetPaletteBgBoundary(0.05f);
    Background_SetPaletteFgBoundary(0.94f);
    int i = 0;
    while (i < 8) {
        Background_SetSinusoidAmplitude(i, 0.0f, 0.0f, 0.0f, 0.0f);
        Background_SetSinusoidFrequency(i, 0.0f, 0.0f, 0.0f, 0.0f);
        Background_SetSinusoidPhase(i, 0.0f, 0.0f, 0.0f, 0.0f);
        Background_SetSinusoidSpeed(i, 0.0f, 0.0f, 0.0f, 0.0f);
        Background_SetSinusoidExponent(i, 1.0f);
        Background_SetSinusoidAttenuation(i, 0.0f);
        Background_SetSinusoidCenter(i, 0.5f, 0.5f);
        i++;
    }
}

void ApplyCardLook()
{
    float bgR = 0.045f; float bgG = 0.010f; float bgB = 0.020f;
    float c1R = 0.042f; float c1G = 0.140f; float c1B = 0.220f;
    float c2R = 0.220f; float c2G = 0.050f; float c2B = 0.160f;
    float fgR = 0.290f; float fgG = 0.210f; float fgB = 0.085f;
    float freq = 0.65f;
    float speed = 0.07f;
    float a0x = 0.050f; float a0z = 0.025f;
    float f0x = 0.55f;  float f0z = 0.75f;
    float s0x = 0.060f; float s0z = 0.040f;
    float radialAmp = 0.060f;
    float radialFreq = 0.45f;
    float radialSpeed = 0.025f;
    float radialExp = 2.0f;

    if (gCard == 1) {
        bgR = 0.045f; bgG = 0.012f; bgB = 0.025f;
        c1R = 0.030f; c1G = 0.080f; c1B = 0.220f;
        c2R = 0.180f; c2G = 0.050f; c2B = 0.200f;
        fgR = 0.240f; fgG = 0.200f; fgB = 0.300f;
        freq = 0.80f;
        speed = 0.06f;
        a0x = 0.070f; a0z = 0.035f;
        f0x = 0.70f;  f0z = 0.90f;
        s0x = 0.075f; s0z = 0.050f;
        radialAmp = 0.085f;
        radialFreq = 0.55f;
        radialSpeed = 0.030f;
        radialExp = 1.5f;
    } else if (gCard == 2) {
        bgR = 0.045f; bgG = 0.012f; bgB = 0.010f;
        c1R = 0.030f; c1G = 0.200f; c1B = 0.120f;
        c2R = 0.030f; c2G = 0.120f; c2B = 0.240f;
        fgR = 0.260f; fgG = 0.240f; fgB = 0.085f;
        freq = 0.55f;
        speed = 0.08f;
        a0x = 0.050f; a0z = 0.035f;
        f0x = 0.45f;  f0z = 0.65f;
        s0x = 0.050f; s0z = 0.060f;
        radialAmp = 0.055f;
        radialFreq = 0.35f;
        radialSpeed = 0.020f;
        radialExp = 2.0f;
    } else if (gCard == 3) {
        bgR = 0.050f; bgG = 0.010f; bgB = 0.015f;
        c1R = 0.240f; c1G = 0.090f; c1B = 0.035f;
        c2R = 0.220f; c2G = 0.050f; c2B = 0.120f;
        fgR = 0.280f; fgG = 0.180f; fgB = 0.070f;
        freq = 0.72f;
        speed = 0.075f;
        a0x = 0.065f; a0z = 0.030f;
        f0x = 0.60f;  f0z = 0.80f;
        s0x = 0.070f; s0z = 0.045f;
        radialAmp = 0.075f;
        radialFreq = 0.50f;
        radialSpeed = 0.028f;
        radialExp = 1.75f;
    }

    Background_SetPaletteMode(1);
    Background_SetPaletteEnable(true);
    Background_SetPaletteSize(256.0f);
    Background_SetPaletteRowCount(16);
    Background_SetPaletteAmount(24.0f);
    Background_SetPaletteBgBoundary(0.05f);
    Background_SetPaletteFgBoundary(0.94f);
    Background_SetPaletteSpeed(speed);
    Background_SetPaletteFrequency(freq);
    Background_SetPaletteColor1(c1R, c1G, c1B, 1.0f);
    Background_SetPaletteColor2(c2R, c2G, c2B, 1.0f);
    Background_SetPaletteBgColor(bgR, bgG, bgB, 1.0f);
    Background_SetPaletteFgColor(fgR, fgG, fgB, 1.0f);

    Background_SetScale(1.0f + 0.015f * float(gCard));
    Background_SetRotate(0.0f);
    Background_SetTranslate(0.0f, 0.0f);

    int i = 0;
    while (i < 8) {
        Background_SetSinusoidAmplitude(i, 0.0f, 0.0f, 0.0f, 0.0f);
        Background_SetSinusoidFrequency(i, 0.0f, 0.0f, 0.0f, 0.0f);
        Background_SetSinusoidSpeed(i, 0.0f, 0.0f, 0.0f, 0.0f);
        i++;
    }
    Background_SetSinusoidAmplitude(0, a0x, 0.0f, a0z, 0.0f);
    Background_SetSinusoidFrequency(0, f0x, 0.0f, f0z, 0.0f);
    Background_SetSinusoidSpeed(0, s0x, 0.0f, s0z, 0.0f);
    Background_SetSinusoidAmplitude(2, radialAmp, 0.0f, 0.0f, 0.0f);
    Background_SetSinusoidFrequency(2, radialFreq, 0.0f, 0.0f, 0.0f);
    Background_SetSinusoidSpeed(2, radialSpeed, 0.0f, 0.0f, 0.0f);
    Background_SetSinusoidExponent(2, radialExp);
}

int BuiltinPreset()
{
    if (gBgPreset == 1) return BG_PRESET_TITLE;
    if (gBgPreset == 2) return BG_PRESET_BATTLE;
    if (gBgPreset == 3) return BG_PRESET_TEST;
    return BG_PRESET_TITLE2;
}

string BackdropName(int preset)
{
    if (preset == 1) return "TITLE";
    if (preset == 2) return "BATTLE";
    if (preset == 3) return "TEST";
    return "TITLE2";
}

void CycleBackdrop()
{
    gBgPreset = (gBgPreset + 1) % 4;
    Background_LoadBuiltIn(BuiltinPreset());
    Background_SetTexture("resources/texture/misc/testcard.png");
    int waited = 0;
    while (!Background_IsTextureReady() && waited < 120) {
        Sleep(50.0f);
        waited++;
    }
    Background_SetBoundaryEnable(false);
    Background_SetHdmaEnable(false);
    ApplyCardLook();
    gStatus = "BACKDROP // " + BackdropName(gBgPreset);
}

// ---- audio ------------------------------------------------------------------

void SetupAudio()
{
    Opx_Preset_Load("resources/audio/presets/opx_large_bell.json");
    Opx_SetDefaultAlgorithm(OPX_ALG_BELL);
    Opx_SetMasterVolume(0.55f);

    Pad_SetDefaultLayer(0, PAD_WAVE_SAW, -9.0f, 0.45f, -0.55f, 0.11f, 6.0f);
    Pad_SetDefaultLayer(1, PAD_WAVE_TRI, 7.0f, 0.50f, 0.05f, 0.17f, 5.0f);
    Pad_SetDefaultLayer(2, PAD_WAVE_SAW, 14.0f, 0.40f, 0.60f, 0.07f, 7.0f);
    Pad_SetDefaultADSR(1.2f, 1.5f, 0.85f, 1.6f);
    Pad_SetDefaultFilter(PAD_FILTER_LP, 0.06f, 0.15f);
    Pad_SetDefaultFilterLFO(0.09f, 0.35f);
    Pad_SetChorus(true, 0.6f, 0.6f, 0.5f, 0.25f);
    Pad_SetWidth(1.0f);
    Pad_SetMasterVolume(0.5f);

    Synth_SetDefaultWaveform(SYNTH_WAVE_SQUARE);
    Synth_SetDefaultADSR(0.01f, 0.12f, 0.35f, 0.18f);
    Synth_SetDefaultFilter(SYNTH_FILTER_LOWPASS, 0.42f, 0.22f);
    Synth_SetDefaultLFO(4.5f, 0.08f, SYNTH_WAVE_SINE, SYNTH_LFO_AMP);
    Synth_SetMasterVolume(0.42f);
    Synth_SetDelay(0.22f, 0.28f, 0.2f, 0.4f);
    Synth_SetDelayEnable(true);

    gSound = !Opx_IsMuted() && !Pad_IsMuted() && !Synth_IsMuted();
    ApplySound();
}

void ApplySound()
{
    bool muted = !gSound;
    Opx_SetMuted(muted);
    Pad_SetMuted(muted);
    Synth_SetMuted(muted);
}

void ToggleSound()
{
    gSound = !gSound;
    ApplySound();
    gStatus = "AUDIO // " + (gSound ? "OPEN" : "MUTED");
}

void StopCues()
{
    if (gOpxVoice >= 0) {
        Opx_NoteOff(gOpxVoice);
        gOpxVoice = -1;
    }
    if (gSynthVoice >= 0) {
        Synth_NoteOff(gSynthVoice);
        gSynthVoice = -1;
    }
    int i = 0;
    while (i < gPadCount) {
        Pad_NoteOff(gPadVoices[i]);
        i++;
    }
    gPadCount = 0;
    Opx_AllNotesOff();
    Pad_AllNotesOff();
    Synth_AllNotesOff();
}

void PlayCardCue()
{
    StopCues();
    if (gPadVoices.length() < 4) gPadVoices.resize(4);
    float root = gRoots[gCard % int(gRoots.length())];
    int i = 0;
    while (i < int(gShape.length()) && gPadCount < 4) {
        int v = Pad_NoteOn(root * gShape[i], 0.68f);
        if (v >= 0) {
            gPadVoices[gPadCount] = v;
            gPadCount++;
        }
        i++;
    }
    gOpxVoice = Opx_NoteOn(root * 2.0f, 0.72f, OPX_ALG_BELL);
    if (gOpxVoice >= 0) Opx_SetPan(gOpxVoice, (gCard % 2 == 0) ? -0.35f : 0.35f);
    gSynthVoice = Synth_NoteOn(root * 0.5f, 0.58f);
    if (gSynthVoice >= 0) Synth_SetPan(gSynthVoice, (gCard % 2 == 0) ? 0.3f : -0.3f);
}

// ---- card control -----------------------------------------------------------

void TriggerCard(int index)
{
    if (index < 0) index = 0;
    gCard = index % 4;
    gCardTime = 0.0f;
    ApplyCardLook();
    PlayCardCue();
    if (gCard == 0) Background_React(BG_REACT_PULSE, 0.55f, 0.45f);
    else if (gCard == 1) Background_React(BG_REACT_WARP, 0.65f, 0.50f);
    else if (gCard == 2) Background_React(BG_REACT_PULSE, 0.65f, 0.45f);
    else Background_React(BG_REACT_SHAKE, 0.50f, 0.40f);
    gStatus = CardTag(gCard);
}

// ---- drawing ----------------------------------------------------------------

void DrawAudioMonitor(float ax, float ay, float areaW, float s)
{
    float labelSize = 15.0f * s;
    string head = SizeTag(labelSize) + TeletextTag() + "<white>AUDIO MONITOR</>  "
        + (gSound ? "<green>OPEN</>" : "<red>MUTED</>");
    TextWriter_DrawTagged(head, ax, ay, labelSize);

    float levelPad = 0.18f + 0.55f * Abs(Sin(gShowTime * 1.7f + 0.3f));
    float levelOpx = 0.12f + 0.50f * Abs(Sin(gShowTime * 2.3f + 1.1f));
    float levelSyn = 0.10f + 0.62f * Abs(Sin(gShowTime * 3.1f + 2.0f));
    if (gPadCount > 0 && Pad_VoiceActive(gPadVoices[0])) levelPad = Clamp(levelPad + 0.18f, 0.0f, 1.0f);
    if (gOpxVoice >= 0 && Opx_VoiceActive(gOpxVoice)) levelOpx = Clamp(levelOpx + 0.18f, 0.0f, 1.0f);
    if (gSynthVoice >= 0 && Synth_VoiceActive(gSynthVoice)) levelSyn = Clamp(levelSyn + 0.18f, 0.0f, 1.0f);

    float barX = ax + 48.0f * s;
    float barW = areaW - 48.0f * s;
    float barH = 8.0f * s;
    float barY = ay + 30.0f * s;
    float rowStep = 21.0f * s;
    float textSize = 13.0f * s;
    float textY = barY - 2.0f * s;

    TextWriter_DrawTagged(SizeTag(textSize) + TeletextTag() + "<white>PAD</>", ax, textY, textSize);
    Overlay_SetColor(95, 235, 255, 240);
    Overlay_Bar(barX, barY + 2.0f * s, barW, barH, levelPad);

    TextWriter_DrawTagged(SizeTag(textSize) + TeletextTag() + "<white>OPX</>", ax, textY + rowStep, textSize);
    Overlay_SetColor(255, 224, 130, 240);
    Overlay_Bar(barX, barY + 2.0f * s + rowStep, barW, barH, levelOpx);

    TextWriter_DrawTagged(SizeTag(textSize) + TeletextTag() + "<white>SYN</>", ax, textY + rowStep * 2.0f, textSize);
    Overlay_SetColor(255, 110, 190, 240);
    Overlay_Bar(barX, barY + 2.0f * s + rowStep * 2.0f, barW, barH, levelSyn);
}

void DrawUI()
{
    float W = Overlay_Width();
    float H = Overlay_Height();
    if (W < 1.0f || H < 1.0f) return;

    float mx = W * 0.04f;
    float my = H * 0.055f;
    float s = H / 720.0f;
    if (s < 0.45f) s = 0.45f;

    Overlay_Clear();
    TextWriter_ClearDraws();
    TextWriter_SetColor(255, 255, 255, 255);

    // frame + corner brackets
    float frameX = mx * 0.55f;
    float frameY = my * 0.45f;
    float frameW = W - mx * 1.1f;
    float frameH = H - my * 0.9f;
    float arm = 24.0f * s;
    float thick = 3.0f * s;
    Overlay_SetColor(6, 12, 24, 185);
    Overlay_RectBorder(frameX, frameY, frameW, frameH);
    Overlay_SetColor(90, 235, 255, 230);
    Overlay_Rect(frameX, frameY, arm, thick);
    Overlay_Rect(frameX, frameY, thick, arm);
    Overlay_Rect(frameX + frameW - arm, frameY, arm, thick);
    Overlay_Rect(frameX + frameW - thick, frameY, thick, arm);
    Overlay_Rect(frameX, frameY + frameH - thick, arm, thick);
    Overlay_Rect(frameX, frameY + frameH - arm, thick, arm);
    Overlay_Rect(frameX + frameW - arm, frameY + frameH - thick, arm, thick);
    Overlay_Rect(frameX + frameW - thick, frameY + frameH - arm, thick, arm);

    // header
    float headerY = my * 0.65f;
    float headerSize = 17.0f * s;
    float ruleY = my + 30.0f * s;
    Overlay_SetColor(80, 230, 255, 150);
    Overlay_Rect(mx, ruleY, W - 2.0f * mx, 1.5f * s);
    TextWriter_DrawTagged(SizeTag(headerSize) + TeletextTag()
        + "<cyan>gX</><white> BROADCAST LABS</>", mx, headerY, headerSize);
    string rightHead = SizeTag(headerSize) + TeletextTag()
        + "<green>TX</><white>  CH 320  " + (gAuto ? "AUTO" : "HOLD")
        + "  T+" + int(gShowTime) + "s</>";
    DrawRight(rightHead, W - mx, headerY, headerSize);

    // card markers below the rule, right aligned
    float markerW = 24.0f * s;
    float markerH = 6.0f * s;
    float markerGap = 7.0f * s;
    float markerY = my + 46.0f * s;
    float markerX = W - mx - 4.0f * (markerW + markerGap) + markerGap;
    int i = 0;
    while (i < 4) {
        if (i == gCard) Overlay_SetColor(255, 224, 130, 255);
        else Overlay_SetColor(70, 95, 120, 200);
        Overlay_Rect(markerX + i * (markerW + markerGap), markerY, markerW, markerH);
        i++;
    }

    // audio monitor on wide layouts
    if (W >= 900.0f) {
        float areaW = 190.0f * s;
        float ax = W - mx - areaW;
        float ay = my + 78.0f * s;
        DrawAudioMonitor(ax, ay, areaW, s);
    }

    // card copy (left column)
    float contentX = mx;
    string accent = CardAccentColor(gCard);
    float tagSize = 15.0f * s;
    TextWriter_DrawTagged(SizeTag(tagSize) + TeletextTag() + "<cyan>"
        + CardTag(gCard) + "</>", contentX, H * 0.165f, tagSize);

    float titleSize = 106.0f * s;
    TextWriter_DrawTagged(SizeTag(titleSize) + "<" + accent + ">"
        + CardTitle(gCard) + "</>", contentX, H * 0.225f, titleSize);

    float subSize = 30.0f * s;
    TextWriter_DrawTagged(SizeTag(subSize) + "<white>"
        + CardSubtitle(gCard) + "</>", contentX + 2.0f * s, H * 0.435f, subSize);

    float bodySize = 22.0f * s;
    float bodyX = contentX + 2.0f * s;
    float bodyY = H * 0.545f;
    float lineStep = bodySize * 1.55f;
    int line = 0;
    while (line < 3) {
        TextWriter_DrawTagged(SizeTag(bodySize) + "<white>"
            + CardBody(gCard, line) + "</>", bodyX, bodyY + lineStep * float(line), bodySize);
        line++;
    }

    if (gFontMode == 2 && gHasExternalFont) {
        float cjkSize = 25.0f * s;
        TextWriter_DrawTagged(SizeTag(cjkSize) + "<yellow>放送開始  /  試験電波  gX</>",
            bodyX, bodyY + lineStep * 3.0f, cjkSize);
    }

    if (gStatus != "") {
        float statusSize = 14.0f * s;
        TextWriter_DrawTagged(SizeTag(statusSize) + TeletextTag()
            + "<cyan>SYS</> <white>" + gStatus + "</>", bodyX,
            H - my - 80.0f * s, statusSize);
    }

    // footer
    float footRuleY = H - my - 62.0f * s;
    Overlay_SetColor(80, 230, 255, 140);
    Overlay_Rect(mx, footRuleY, W - 2.0f * mx, 1.5f * s);
    float footY = H - my - 40.0f * s;
    float footSize = 14.0f * s;
    TextWriter_DrawTagged(SizeTag(footSize) + TeletextTag()
        + "<white>SPACE</> NEXT  <white>A</> AUTO  <white>M</> SOUND  "
        + "<white>F</> FONT  <white>B</> BACKDROP  <white>1-4</> CARD",
        mx, footY, footSize);
    if (W >= 1000.0f) {
        string fontLine = SizeTag(footSize) + TeletextTag()
            + "<cyan>FONT</> " + gFontLabel;
        DrawRight(fontLine, W - mx, footY, footSize);
    }

    // card progress bar
    float ratio = gCardTime / 8.0f;
    if (ratio < 0.0f) ratio = 0.0f;
    if (ratio > 1.0f) ratio = 1.0f;
    Overlay_SetColor(90, 235, 255, 240);
    Overlay_Bar(mx, H - my * 0.82f, W - 2.0f * mx, 6.0f * s, ratio);
}

// ---- self-test (gate) -------------------------------------------------------

void SelfTest()
{
    SetupBackground();
    SetupFont();
    SetupAudio();

    AssertTrue(TextWriter_HasFont(), "ident demo: default font loaded");
    AssertTrue(TextWriter_MeasureText("gX 320", 32.0f) > 0.0f, "ident demo: text measure");
    AssertTrue(TextWriter_MeasureTagged("<size v='64' /><yellow>gX</>", 32.0f) > 0.0f,
        "ident demo: tagged text measure");
    AssertTrue(Background_IsTextureReady(), "ident demo: testcard texture ready");
    AssertEqual(Background_GetPaletteMode(), 1, "ident demo: background look");

    TextWriter_SetFont("resources/font/definitely_missing_ident.ttf");
    AssertTrue(!TextWriter_HasFont(), "ident demo: missing font rejected");
    TextWriter_SetFontWithCharset("resources/font/EuropeanTeletext.ttf", "gX 320");
    AssertTrue(TextWriter_HasFont(), "ident demo: charset font loaded");
    AssertTrue(TextWriter_MeasureText("gX 320", 32.0f) > 0.0f, "ident demo: charset font measure");
    ApplyFontMode(0);

    DrawUI();
    AssertTrue(TextWriter_GetDrawCount() > 0, "ident demo: tagged draws queued");
    AssertTrue(Overlay_Count() > 0, "ident demo: overlay queued");

    TriggerCard(1);
    AssertEqual(gCard, 1, "ident demo: card select");
    AssertEqual(Background_GetPaletteMode(), 1, "ident demo: card look applied");
    AssertEqual(Opx_GetDefaultAlgorithm(), OPX_ALG_BELL, "ident demo: opx bell patch");
    AssertTrue(gPadCount > 0 && Pad_VoiceActive(gPadVoices[0]), "ident demo: pad cue");
    AssertTrue(gOpxVoice >= 0 && Opx_VoiceActive(gOpxVoice), "ident demo: opx cue");
    AssertTrue(gSynthVoice >= 0 && Synth_VoiceActive(gSynthVoice), "ident demo: synth cue");

    AssertTrue(Opx_IsMuted(), "ident demo: opx muted by default");
    AssertTrue(Pad_IsMuted(), "ident demo: pad muted by default");
    AssertTrue(Synth_IsMuted(), "ident demo: synth muted by default");
    ToggleSound();
    AssertTrue(gSound && !Opx_IsMuted() && !Pad_IsMuted() && !Synth_IsMuted(),
        "ident demo: sound toggle");
    ToggleSound();
    AssertTrue(!gSound && Opx_IsMuted() && Pad_IsMuted() && Synth_IsMuted(),
        "ident demo: sound mute restored");

    int before = gBgPreset;
    CycleBackdrop();
    AssertTrue(gBgPreset != before, "ident demo: backdrop cycle");
    while (gBgPreset != 0) CycleBackdrop();
    ApplyCardLook();

    string presetPath = ScriptGetString("ident_preset_path");
    if (presetPath == "") presetPath = "save/ident_broadcast_bg.json";
    Background_SetScale(1.23f);
    Background_SetPaletteMode(1);
    Background_SavePreset(presetPath);
    Background_SetScale(1.0f);
    Background_SetPaletteMode(3);
    Background_LoadPreset(presetPath);
    AssertFloat(Background_GetScale(), 1.23f, 0.001f, "ident demo: preset scale restored");
    AssertEqual(Background_GetPaletteMode(), 1, "ident demo: preset mode restored");
    ApplyCardLook();
    gStatus = CardTag(gCard);

    if (ScriptGetInt("ident_capture", 0) == 1) {
        int frame = 0;
        while (frame < 12) {
            DrawUI();
            Sleep(50.0f);
            frame++;
        }
        TakeScreenshot();
        Sleep(200.0f);
        Print("ident demo: capture requested");
    }

    StopCues();
    Print("ident demo: selftest ok");
}

// ---- main -------------------------------------------------------------------

void main()
{
    if (ScriptGetInt("ident_selftest", 0) == 1) {
        SelfTest();
        Quit(0);
        return;
    }

    SetupBackground();
    SetupFont();
    SetupAudio();
    TriggerCard(0);

    while (true) {
        float dt = Time_GetDeltaTime();
        if (dt < 0.0f) dt = 0.0f;
        if (dt > 0.1f) dt = 0.1f;
        gShowTime += dt;
        gCardTime += dt;

        if (IsKeyPressed(KEY_SPACE)) {
            TriggerCard(gCard + 1);
        } else if (IsKeyPressed(KEY_ONE)) {
            TriggerCard(0);
        } else if (IsKeyPressed(KEY_TWO)) {
            TriggerCard(1);
        } else if (IsKeyPressed(KEY_THREE)) {
            TriggerCard(2);
        } else if (IsKeyPressed(KEY_FOUR)) {
            TriggerCard(3);
        } else if (IsKeyPressed(KEY_A)) {
            gAuto = !gAuto;
            gStatus = gAuto ? "SCAN // AUTO" : "SCAN // HOLD";
        } else if (IsKeyPressed(KEY_M)) {
            ToggleSound();
        } else if (IsKeyPressed(KEY_F)) {
            CycleFont();
        } else if (IsKeyPressed(KEY_B)) {
            CycleBackdrop();
        }

        if (gAuto && gCardTime >= 8.0f) {
            TriggerCard(gCard + 1);
        }

        DrawUI();
        Yield();
    }
}
