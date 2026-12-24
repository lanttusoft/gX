//ai: GX-I292 — gX Stage Compositor demo. A script-driven three-act show on
//   SCENE_RENDERER_STAGE, which composites the Background titlecard layer
//   under a transparent GFX layer, runs the embedded PostProcess chain over
//   that composite, and then lets the module draw hooks (TextWriter tagged
//   draws + Overlay paint list) render post-PP topmost.
//
//   Run:  ./build/scripting/gX_build --module build/scripting/gx_shell.so \
//             --script resources/script/demo/stage_compositor.as
//   (the boot scan only reads flat resources/script/*.as, so the demo stays
//   inert unless started explicitly).
//
//   Acts: 01 TITLE CARD — Background titlecard + post-PP TextWriter/Overlay,
//         stage offstage and PostProcess standby.
//         02 STAGE — primitive PBR stage, coloured lights and bloom over
//         the transparent GFX layer, still without PostProcess.
//         03 FULL STACK — vignette + CRT geometry PostProcess over the
//         composite, with crisp TextWriter/Overlay drawn after the chain.
//
//   Keys: Space next act, 1-3 select act, A auto cycle/hold, P toggle
//         PostProcess, C camera sway, M synth sound (engines start muted).
//
//   Self-test: state key "stage_selftest" = 1, optional "stage_capture" = 1
//   with GX_SCREENSHOT_DIR for a screenshot request. The scripting gate runs
//   the self-test/capture and an interactive boot smoke.

// ---- state ------------------------------------------------------------------

int gAct = 0;
float gActTime = 0.0f;
float gShowTime = 0.0f;
bool gAuto = true;
bool gCameraSway = true;
bool gSound = false;
bool gPostWanted = false;
bool gPostChainBuilt = false;
bool gStageVisible = false;

int gDeck = -1;
int gRiser = -1;
int gRing = -1;
int gCore = -1;
int gTowerL = -1;
int gTowerR = -1;
int gOrb0 = -1;
int gOrb1 = -1;
int gOrb2 = -1;
int gLight0 = -1;
int gLight1 = -1;
int gLight2 = -1;
int gSynthVoice = -1;

float[] gActFreqs = { 220.0f, 293.66f, 369.99f };

// ---- copy -------------------------------------------------------------------

string ActTitle(int act)
{
    if (act == 0) return "TITLE CARD";
    if (act == 1) return "STAGE";
    return "FULL STACK";
}

string ActTag(int act)
{
    if (act == 0) return "ACT 01 / 03  -  BACKGROUND TITLECARD";
    if (act == 1) return "ACT 02 / 03  -  TRANSPARENT GFX COMPOSITE";
    return "ACT 03 / 03  -  POSTPROCESS UNDER CRISP TYPE";
}

string ActAccent(int act)
{
    if (act == 0) return "yellow";
    if (act == 1) return "cyan";
    return "green";
}

string ActCaption(int act, int line)
{
    if (act == 0) {
        if (line == 0) return "Background testcard + dark duotone palette; 3D stage offstage,";
        return "PostProcess standby. TextWriter/Overlay draw post-PP.";
    }
    if (act == 1) {
        if (line == 0) return "Primitive PBR models, bloom and coloured lights in a transparent";
        return "GFX layer composited over the Background testcard.";
    }
    if (line == 0) return "Vignette + CRT PostProcess the background + GFX composite;";
    return "TextWriter/Overlay draw after the chain and stay crisp.";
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

string LayerState(bool active)
{
    if (active) return "<green>ON</>";
    return "<yellow>STANDBY</>";
}

// ---- background + scene -----------------------------------------------------

void SetupScene()
{
    SwitchScene(SCENE_RENDERER_STAGE);
    Sleep(300.0f);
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
    Background_SetSinusoidAmplitude(0, 0.035f, 0.0f, 0.020f, 0.0f);
    Background_SetSinusoidFrequency(0, 0.50f, 0.0f, 0.70f, 0.0f);
    Background_SetSinusoidSpeed(0, 0.045f, 0.0f, 0.030f, 0.0f);
    Background_SetSinusoidAmplitude(2, 0.040f, 0.0f, 0.0f, 0.0f);
    Background_SetSinusoidFrequency(2, 0.40f, 0.0f, 0.0f, 0.0f);
    Background_SetSinusoidSpeed(2, 0.020f, 0.0f, 0.0f, 0.0f);
    Background_SetSinusoidExponent(2, 2.0f);

    Gfx_Flag_Set("skybox", false);
    Gfx_Flag_Set("procedural_sky", false);
    Gfx_Flag_Set("shadows", false);
    Gfx_Flag_Set("ssao", false);
    Gfx_Flag_Set("ssr", false);
    Gfx_Flag_Set("fxaa", true);
    Gfx_Flag_Set("bloom", true);
    Gfx_SetBloomThreshold(0.6f);
    Gfx_SetBloomIntensity(0.8f);
    Gfx_SetBloomBlur(0.5f);
    Gfx_SetBloomExposure(1.0f);
    Gfx_SetSunDir(-0.5f, -1.0f, -0.4f);
    Gfx_SetSunColor(255, 230, 200, 255);
    Gfx_SetSunBrightness(1.4f);
    Gfx_SetSkyColor(18, 28, 54, 255);
    Gfx_SetSkyStrength(0.4f);
    TextWriter_SetFontWithCharset("resources/font/KenneyMiniSquareMono.ttf", "gX STAGE");
}

void ApplyActLook()
{
    float bgR = 0.018f; float bgG = 0.012f; float bgB = 0.038f;
    float c1R = 0.040f; float c1G = 0.130f; float c1B = 0.250f;
    float c2R = 0.220f; float c2G = 0.045f; float c2B = 0.170f;
    float fgR = 0.320f; float fgG = 0.235f; float fgB = 0.100f;
    float freq = 0.78f;
    float speed = 0.060f;
    if (gAct == 1) {
        bgR = 0.010f; bgG = 0.014f; bgB = 0.035f;
        c1R = 0.026f; c1G = 0.070f; c1B = 0.180f;
        c2R = 0.150f; c2G = 0.040f; c2B = 0.130f;
        fgR = 0.220f; fgG = 0.180f; fgB = 0.120f;
        freq = 0.72f;
        speed = 0.050f;
    } else if (gAct == 2) {
        bgR = 0.010f; bgG = 0.012f; bgB = 0.036f;
        c1R = 0.022f; c1G = 0.080f; c1B = 0.200f;
        c2R = 0.170f; c2G = 0.038f; c2B = 0.125f;
        fgR = 0.240f; fgG = 0.190f; fgB = 0.115f;
        freq = 0.68f;
        speed = 0.070f;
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
}

// ---- stage ------------------------------------------------------------------

int AddStageModel(string path, float x, float y, float z,
    float sx, float sy, float sz, int r, int g, int b,
    float metalness, float roughness, float emissive)
{
    int idx = Model_Add(path);
    if (idx >= 0) {
        Model_SetPos(idx, Vec3_Create(x, y, z));
        Model_SetScale(idx, Vec3_Create(sx, sy, sz));
        Model_SetTint(idx, r, g, b, 255);
        Model_SetPBR(idx, metalness, roughness, emissive);
    }
    return idx;
}

void SetupStage()
{
    Model_Clear();
    Light_Clear();
    gDeck = AddStageModel("resources/model/primitive/cylinder.glb",
        0.0f, -0.22f, 0.0f, 4.0f, 0.22f, 4.0f, 48, 70, 110, 0.35f, 0.42f, 0.02f);
    gRiser = AddStageModel("resources/model/primitive/cylinder.glb",
        0.0f, 0.10f, 0.0f, 2.7f, 0.10f, 2.7f, 34, 52, 90, 0.50f, 0.30f, 0.05f);
    gRing = AddStageModel("resources/model/primitive/torus.glb",
        0.0f, 0.45f, 0.0f, 2.3f, 0.45f, 2.3f, 80, 220, 255, 0.55f, 0.18f, 0.55f);
    gCore = AddStageModel("resources/model/primitive/icosahedron2.glb",
        0.0f, 1.95f, 0.0f, 0.72f, 0.72f, 0.72f, 255, 190, 90, 0.65f, 0.15f, 0.55f);
    gTowerL = AddStageModel("resources/model/primitive/cube.glb",
        -3.0f, 1.45f, -0.8f, 0.26f, 1.65f, 0.26f, 210, 90, 255, 0.40f, 0.25f, 0.45f);
    gTowerR = AddStageModel("resources/model/primitive/cube.glb",
        3.0f, 1.45f, -0.8f, 0.26f, 1.65f, 0.26f, 70, 210, 255, 0.40f, 0.25f, 0.45f);
    gOrb0 = AddStageModel("resources/model/primitive/sphere.glb",
        1.9f, 1.95f, 0.0f, 0.26f, 0.26f, 0.26f, 255, 90, 180, 0.30f, 0.22f, 0.80f);
    gOrb1 = AddStageModel("resources/model/primitive/sphere.glb",
        -0.95f, 1.95f, 1.65f, 0.22f, 0.22f, 0.22f, 110, 255, 200, 0.30f, 0.22f, 0.80f);
    gOrb2 = AddStageModel("resources/model/primitive/sphere.glb",
        -0.95f, 1.95f, -1.65f, 0.22f, 0.22f, 0.22f, 255, 220, 110, 0.30f, 0.22f, 0.80f);

    gLight0 = Light_Add();
    if (gLight0 >= 0) {
        Light_SetPos(gLight0, Vec3_Create(4.0f, 5.2f, 3.2f));
        Light_SetColor(gLight0, 255, 210, 140, 255);
        Light_SetBrightness(gLight0, 3.5f);
    }
    gLight1 = Light_Add();
    if (gLight1 >= 0) {
        Light_SetPos(gLight1, Vec3_Create(-4.2f, 3.5f, 2.0f));
        Light_SetColor(gLight1, 80, 200, 255, 255);
        Light_SetBrightness(gLight1, 3.0f);
    }
    gLight2 = Light_Add();
    if (gLight2 >= 0) {
        Light_SetPos(gLight2, Vec3_Create(0.0f, 2.8f, -4.0f));
        Light_SetColor(gLight2, 255, 90, 190, 255);
        Light_SetBrightness(gLight2, 3.0f);
    }
}

void UpdateStage(float t)
{
    float off = gStageVisible ? 0.0f : -100.0f;
    float angle = t * 0.9f;
    if (gDeck >= 0) Model_SetPos(gDeck, Vec3_Create(0.0f, -0.22f + off, 0.0f));
    if (gRiser >= 0) Model_SetPos(gRiser, Vec3_Create(0.0f, 0.10f + off, 0.0f));
    if (gRing >= 0) {
        Model_SetPos(gRing, Vec3_Create(0.0f, 0.45f + off, 0.0f));
        Model_SetRotate(gRing, Vec3_Create(0.0f, t * 14.0f, 0.0f));
    }
    if (gCore >= 0) {
        Model_SetPos(gCore, Vec3_Create(0.0f, 1.95f + off, 0.0f));
        Model_SetRotate(gCore, Vec3_Create(0.0f, t * 34.0f, t * 10.0f));
    }
    if (gTowerL >= 0) {
        Model_SetPos(gTowerL, Vec3_Create(-3.0f, 1.45f + off, -0.8f));
        Model_SetRotate(gTowerL, Vec3_Create(0.0f, t * 18.0f, 0.0f));
    }
    if (gTowerR >= 0) {
        Model_SetPos(gTowerR, Vec3_Create(3.0f, 1.45f + off, -0.8f));
        Model_SetRotate(gTowerR, Vec3_Create(0.0f, -t * 18.0f, 0.0f));
    }
    if (gOrb0 >= 0) Model_SetPos(gOrb0,
        Vec3_Create(Cos(angle) * 2.0f, 1.95f + Sin(t * 2.2f) * 0.18f + off, Sin(angle) * 2.0f));
    if (gOrb1 >= 0) Model_SetPos(gOrb1,
        Vec3_Create(Cos(angle + 2.094f) * 2.0f, 1.95f + Sin(t * 2.2f + 2.094f) * 0.18f + off,
            Sin(angle + 2.094f) * 2.0f));
    if (gOrb2 >= 0) Model_SetPos(gOrb2,
        Vec3_Create(Cos(angle + 4.188f) * 2.0f, 1.95f + Sin(t * 2.2f + 4.188f) * 0.18f + off,
            Sin(angle + 4.188f) * 2.0f));
}

void UpdateCamera(float t)
{
    float angle = 0.0f;
    if (gCameraSway) angle = Sin(t * 0.30f) * 0.28f;
    Camera_SetPos(Vec3_Create(Sin(angle) * 10.2f, 2.7f + Sin(t * 0.5f) * 0.12f, Cos(angle) * 10.2f));
    Camera_SetTarget(Vec3_Create(0.0f, 1.55f, 0.0f));
    Camera_SetFov(42.0f);
}

// ---- postprocess + audio ----------------------------------------------------

void ApplyPost()
{
    if (gPostWanted) {
        if (!gPostChainBuilt) {
            PostProcess_LoadPreset(PP_PRESET_VIGNETTE);
            PostProcess_PushShader(PP_GEOMETRY_CRT);
            gPostChainBuilt = true;
        }
        PostProcess_SetEnabled(true);
    } else {
        PostProcess_SetEnabled(false);
    }
}

void SetupAudio()
{
    Synth_SetDefaultWaveform(SYNTH_WAVE_TRIANGLE);
    Synth_SetDefaultADSR(0.01f, 0.35f, 0.35f, 0.45f);
    Synth_SetDefaultFilter(SYNTH_FILTER_LOWPASS, 0.38f, 0.18f);
    Synth_SetDefaultLFO(4.0f, 0.06f, SYNTH_WAVE_SINE, SYNTH_LFO_AMP);
    Synth_SetDelay(0.25f, 0.35f, 0.24f, 0.45f);
    Synth_SetDelayEnable(true);
    Synth_SetMasterVolume(0.40f);
    gSound = !Synth_IsMuted();
    ApplySound();
}

void ApplySound()
{
    Synth_SetMuted(!gSound);
}

void ToggleSound()
{
    gSound = !gSound;
    ApplySound();
}

void PlayActCue()
{
    if (gSynthVoice >= 0) Synth_NoteOff(gSynthVoice);
    float freq = gActFreqs[gAct % int(gActFreqs.length())];
    gSynthVoice = Synth_NoteOn(freq, 0.55f);
    if (gSynthVoice >= 0) Synth_SetPan(gSynthVoice, (gAct % 2 == 0) ? -0.25f : 0.25f);
}

// ---- acts -------------------------------------------------------------------

void SetAct(int index)
{
    if (index < 0) index = 0;
    gAct = index % 3;
    gActTime = 0.0f;
    gStageVisible = (gAct != 0);
    gPostWanted = (gAct == 2);
    ApplyActLook();
    ApplyPost();
    UpdateStage(gShowTime);
    PlayActCue();
    if (gAct == 0) Background_React(BG_REACT_PULSE, 0.45f, 0.40f);
    else if (gAct == 1) Background_React(BG_REACT_WARP, 0.55f, 0.45f);
    else Background_React(BG_REACT_PULSE, 0.55f, 0.40f);
}

// ---- drawing ----------------------------------------------------------------

void DrawLayerStack(float x, float y, float s)
{
    float size = 15.0f * s;
    float step = 28.0f * s;
    TextWriter_DrawTagged(SizeTag(size) + TeletextTag() + "<cyan>LAYER STACK</>", x, y, size);
    string row1 = SizeTag(size) + TeletextTag() + "<white>01</> BACKGROUND / TITLE  " + LayerState(true);
    TextWriter_DrawTagged(row1, x, y + step, size);
    string row2 = SizeTag(size) + TeletextTag() + "<white>02</> GFX STAGE / PBR  " + LayerState(gStageVisible);
    TextWriter_DrawTagged(row2, x, y + step * 2.0f, size);
    string row3 = SizeTag(size) + TeletextTag() + "<white>03</> POSTPROCESS / LENS  " + LayerState(PostProcess_IsEnabled());
    TextWriter_DrawTagged(row3, x, y + step * 3.0f, size);
    string row4 = SizeTag(size) + TeletextTag() + "<white>04</> TEXT+OVERLAY / POST-PP  " + LayerState(true);
    TextWriter_DrawTagged(row4, x, y + step * 4.0f, size);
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

    float headerY = my * 0.65f;
    float headerSize = 17.0f * s;
    float ruleY = my + 30.0f * s;
    Overlay_SetColor(80, 230, 255, 150);
    Overlay_Rect(mx, ruleY, W - 2.0f * mx, 1.5f * s);
    TextWriter_DrawTagged(SizeTag(headerSize) + TeletextTag()
        + "<cyan>gX</><white> STAGE COMPOSITOR</>", mx, headerY, headerSize);
    string rightHead = SizeTag(headerSize) + TeletextTag()
        + "<green>TX</><white>  CH 320  ACT " + (gAct + 1) + "/3  " + (gAuto ? "AUTO" : "HOLD") + "</>";
    DrawRight(rightHead, W - mx, headerY, headerSize);

    if (W >= 1100.0f) {
        DrawLayerStack(W - mx - 390.0f * s, ruleY + 16.0f * s, s);
    }

    string accent = ActAccent(gAct);
    float actSize = 15.0f * s;
    TextWriter_DrawTagged(SizeTag(actSize) + TeletextTag()
        + "<cyan>" + ActTag(gAct) + "</>", mx + 2.0f * s, H * 0.135f, actSize);
    float titleSize = 64.0f * s;
    TextWriter_DrawTagged(SizeTag(titleSize) + "<" + accent + ">"
        + ActTitle(gAct) + "</>", mx, H * 0.165f, titleSize);
    float capSize = 15.0f * s;
    TextWriter_DrawTagged(SizeTag(capSize) + TeletextTag()
        + "<white>" + ActCaption(gAct, 0) + "</>", mx + 2.0f * s, H * 0.255f, capSize);
    TextWriter_DrawTagged(SizeTag(capSize) + TeletextTag()
        + "<white>" + ActCaption(gAct, 1) + "</>", mx + 2.0f * s, H * 0.255f + 24.0f * s, capSize);

    float footRuleY = H - my - 62.0f * s;
    Overlay_SetColor(80, 230, 255, 140);
    Overlay_Rect(mx, footRuleY, W - 2.0f * mx, 1.5f * s);
    float footY = H - my - 40.0f * s;
    float footSize = 14.0f * s;
    TextWriter_DrawTagged(SizeTag(footSize) + TeletextTag()
        + "<white>SPACE</> NEXT  <white>1-3</> ACT  <white>A</> AUTO  <white>P</> POST  "
        + "<white>C</> CAMERA  <white>M</> SOUND", mx, footY, footSize);
    string footRight = SizeTag(footSize) + TeletextTag()
        + "<cyan>CAMERA " + (gCameraSway ? "SWAY" : "FIXED")
        + "</>  <cyan>AUDIO " + (gSound ? "OPEN" : "MUTED") + "</>";
    if (W >= 1000.0f) DrawRight(footRight, W - mx, footY, footSize);

    float ratio = gActTime / 9.0f;
    if (ratio < 0.0f) ratio = 0.0f;
    if (ratio > 1.0f) ratio = 1.0f;
    Overlay_SetColor(90, 235, 255, 240);
    Overlay_Bar(mx, H - my * 0.82f, W - 2.0f * mx, 6.0f * s, ratio);
}

// ---- self-test (gate) -------------------------------------------------------

void SelfTest()
{
    SetupScene();
    SetupStage();
    SetupAudio();

    AssertTrue(Background_IsTextureReady(), "stage demo: testcard texture ready");
    AssertEqual(Background_GetPaletteMode(), 1, "stage demo: background look");
    AssertTrue(gDeck >= 0 && gRiser >= 0 && gRing >= 0 && gCore >= 0,
        "stage demo: stage models added");
    AssertTrue(gTowerL >= 0 && gTowerR >= 0 && gOrb0 >= 0 && gOrb1 >= 0 && gOrb2 >= 0,
        "stage demo: orbit models added");
    AssertTrue(gLight0 >= 0 && gLight1 >= 0 && gLight2 >= 0, "stage demo: stage lights added");

    SetAct(0);
    AssertTrue(!gStageVisible, "stage demo: titlecard stage offstage");
    AssertTrue(!PostProcess_IsEnabled(), "stage demo: pp standby on titlecard");
    SetAct(1);
    AssertEqual(gAct, 1, "stage demo: act select");
    AssertTrue(gStageVisible, "stage demo: stage visible");
    AssertTrue(!PostProcess_IsEnabled(), "stage demo: pp off on stage act");
    SetAct(2);
    AssertTrue(PostProcess_IsEnabled(), "stage demo: pp enabled on lens act");
    AssertEqual(PostProcess_GetShaderCount(), 2, "stage demo: pp chain count");
    gPostWanted = false;
    ApplyPost();
    AssertTrue(!PostProcess_IsEnabled(), "stage demo: pp toggle off");
    gPostWanted = true;
    ApplyPost();
    AssertTrue(PostProcess_IsEnabled(), "stage demo: pp toggle on");

    UpdateStage(gShowTime);
    UpdateCamera(gShowTime);
    DrawUI();
    AssertTrue(TextWriter_GetDrawCount() > 0, "stage demo: tagged draws queued");
    AssertTrue(Overlay_Count() > 0, "stage demo: overlay queued");

    gSound = false;
    ApplySound();
    AssertTrue(Synth_IsMuted(), "stage demo: synth muted by default");
    ToggleSound();
    AssertTrue(!Synth_IsMuted() && gSound, "stage demo: sound toggle");
    ToggleSound();
    AssertTrue(Synth_IsMuted() && !gSound, "stage demo: sound mute restored");
    PlayActCue();
    AssertTrue(gSynthVoice >= 0 && Synth_VoiceActive(gSynthVoice), "stage demo: synth cue");

    if (ScriptGetInt("stage_capture", 0) == 1) {
        int frame = 0;
        while (frame < 20) {
            gShowTime += 0.05f;
            UpdateStage(gShowTime);
            UpdateCamera(gShowTime);
            DrawUI();
            Sleep(50.0f);
            frame++;
        }
        TakeScreenshot();
        Sleep(200.0f);
        Print("stage demo: capture requested");
    }

    Synth_AllNotesOff();
    Print("stage demo: selftest ok");
}

// ---- main -------------------------------------------------------------------

void main()
{
    if (ScriptGetInt("stage_selftest", 0) == 1) {
        SelfTest();
        Quit(0);
        return;
    }

    SetupScene();
    SetupStage();
    SetupAudio();
    SetAct(0);

    while (true) {
        float dt = Time_GetDeltaTime();
        if (dt < 0.0f) dt = 0.0f;
        if (dt > 0.1f) dt = 0.1f;
        gShowTime += dt;
        gActTime += dt;

        if (IsKeyPressed(KEY_SPACE)) {
            SetAct(gAct + 1);
        } else if (IsKeyPressed(KEY_ONE)) {
            SetAct(0);
        } else if (IsKeyPressed(KEY_TWO)) {
            SetAct(1);
        } else if (IsKeyPressed(KEY_THREE)) {
            SetAct(2);
        } else if (IsKeyPressed(KEY_A)) {
            gAuto = !gAuto;
        } else if (IsKeyPressed(KEY_P)) {
            gPostWanted = !gPostWanted;
            ApplyPost();
        } else if (IsKeyPressed(KEY_C)) {
            gCameraSway = !gCameraSway;
        } else if (IsKeyPressed(KEY_M)) {
            ToggleSound();
        }

        if (gAuto && gActTime >= 9.0f) {
            SetAct(gAct + 1);
        }

        UpdateStage(gShowTime);
        UpdateCamera(gShowTime);
        DrawUI();
        Yield();
    }
}
