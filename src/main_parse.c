/**********************************************************************************************
*
*   [gX: src/main_parse.c]
*   CLI argument parsing
*
*   Copyright (c) 2026 lanttu
*
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*   gX is free software: you can redistribute it and/or modify it under the
*   terms of the GNU General Public License as published by the Free Software
*   Foundation, either version 3 of the License, or (at your option) any later
*   version.
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/

#include "common/platform.h"
#include <ctype.h>
#include <getopt.h>
#include <string.h>
#include <strings.h>
#include <stdio.h>
#include <stdlib.h>

#include "main.h"
#include "common/alloc.h"
#include "common/enum.h"
#include "common/color_code.h"
#include "gui/style.h"
#include "common/log.h"

//opencode: help function + expanded option handlers
//[ai: idea=GX-I338] --agent-socket (local-only dev channel endpoint).
static gX_I0 gX_Parse_Help(const gX_I8 *name) {
    fprintf(stdout,
        "\n"
        "Usage: %s [options]\n"
        "\n"
        "Examples:\n"
        "  %s --title                Front end (title menu)\n"
        "  %s --gfx                  GFX renderer demo\n"
        "  %s --console-shell        gX-240 console boot view\n"
        "  %s --showcase-y2k         Y2K showcase\n"
        "\n"
        "A tree with no resources/settings.json and no save opens --gfx on a\n"
        "plain launch; use --title (or GX_SKIPTITLE=0) for the front end.\n"
        "\n"
        "Options:\n"
        "  -w, --screenWidth <px>     Window width\n"
        "  -h, --screenHeight <px>    Window height\n"
        "      --virtualWidth <px>    Virtual screen width (window stays native)\n"
        "      --virtualHeight <px>   Virtual screen height\n"
        "      --renderScale <0-1>    Render resolution scale\n"
        "      --presentFilter <s>    Virtual-screen upscale: sharp (nearest) or soft (linear)\n"
        "      --cartridge-y2k       Boot the Y2K CGI cartridge (320x240 soft, Max quality)\n"
        "      --cartridge-ray1      Boot the RAY-1 raymarch cartridge (320x240 soft, Full quality)\n"
        "      --cartridge-particle  Boot the particle sandbox cartridge (320x240 soft)\n"
        "      --console-shell       Boot into the gX-240 shell menu\n"
        "      --targetFPS <n>        Target framerate\n"
        "      --seed <n>             Fixed random seed\n"
        "      --masterIndex <n>      Startup scene index\n"
        "      --fullScreen           Start in fullscreen\n"
        "      --monitor <n>          Monitor index\n"
        "      --logLevel <level>     Log threshold: trace5..trace, debug, info,\n"
        "                             notice, warning, error, alert, fatal, none\n"
        "                             (or 0-13; alias --log-level)\n"
        "      --configFlags <n>      Window config flags\n"
        "      --masterVolume <0-1>   Master volume\n"
        "      --preset <n>           Configuration preset\n"        "      --assets <dir>         Guest asset root, repeatable (fallback-only search dir)\n"
        "      --guest-model <p>[:n]  Spawn n instances of a guest model in the showcase\n"
        "      --disableAudio         Disable audio module\n"
        "      --disableGUI           Disable GUI module\n"
        "      --test-only            Run unit tests and exit (no window)\n"
#ifndef GX_LEAN_RELEASE
        "      --agent-query <name>   Run one read-only agent query and exit (dev)\n"
        "      --agent-file <path>    Run a JSON agent command file (dev)\n"
        "      --agent-out <path>     Write agent JSONL responses to file (default stdout)\n"
        "      --agent-stdio          Live JSONL runtime channel on stdin/stdout (dev; logs to stderr)\n"
        "      --agent-socket <path>  Local agent channel: Unix socket path (POSIX)\n"
        "                             or named pipe \\\\.\\pipe\\name (Windows) (dev)\n"
        "      --agent-capability <t> Agent tier: observe (default) or author (dev)\n"
#endif
        "      --color-code <text>    Show a screen color code; SPACE fit/1:1,\n"
        "                             F fullscreen, ESC close\n"
        "      --color-code-tv <text> Same, displayed through a simulated CRT/TV\n"
        "      --color-code-ecc <s>   ECC for --color-code: secded (default) or rs\n"
        "      --color-code-palette <n> Palette for --color-code: 16 (default), 8 or 4\n"
        "      --color-code-file <p>  Binary payload for --color-code (max 56 KiB)\n"
        "      --ai-screenshot-final  Headless capture: screenshot + exit after\n"
        "                             180 frames (vision verification/parity audits)\n"
        "      --ai-screenshot-after <n>  Same, capture at frame n\n"
        "      --layout-dump <path>    Write structured JSON layout dump (element rects)\n"
        "      --layout-dump-frame N  Frame for the layout dump (default 8)\n"
        "      --minimized            Start iconified (interactive use; NOT for\n"
        "                             --ai-screenshot captures — those read\n"
        "                             the backbuffer, which iconified\n"
        "                             windows never present)\n"
        "      --debug-view <0-12>    Showcase: preset raw-RT view (1=ssao 2=ssaoBlur\n"
        "                             3=depth 4=ssr 5=hdrScene 6=LDR 7=bloom.scene\n"
        "                             8=planar 9=skyLUT 10=cookies 11=contact 12=velocity;\n"
        "                             D key cycles all; linearized depth via GX_T_DEPTHVIS)\n"
        "      --ledrow               Showcase: night LED testbed (moonlit slab, PBR\n"
        "                             centerpiece, LED ring, orbit/blink/hue rig;\n"
        "                             GX_T_LEDORBIT/BLINK/HUE electives)\n"
        "      --transparency-lab     Known-alpha 3D compositing fixture (two\n"
        "                             overlapping transparent panes, fixed camera)\n"
        "      --showcase-y2k         Showcase: opt-in Bryce/Y2K abstract terrain\n"
        "                             study (glass, metal, neon; live editor-ready)\n"
        "      --forest               Showcase: dead-forest testbed (~36 guest trees\n"
        "                             via GX_ASSETS guest fallback, thick fog;\n"
        "                             set GX_ASSETS=<external-assets>/resources)\n"
        "      --lake                 Showcase: forest-ringed lake (water plane,\n"
        "                             banks, ~26 guest trees, thin fog)\n"
        "      --help                 Show this help and exit\n"
        "      --textwriter           Jump to textwriter scene\n"
        "      --synthvis             Jump to synth visualizer scene (playable\n"
        "                             keyboard: Z X C V B N M , . / Q W E R +\n"
        "                             S D G H J 2 3 5 6 7; GX_SYNTHVIS_AUTOPLAY=1\n"
        "                             plays a demo arpeggio for captures)\n"
        "      --title                Jump to title scene\n"
        "      --gfx                  Jump to 3D renderer scene\n"
        "      --background           Fullscreen procedural background preset\n"
        "      --tools <markup>      gX Tools: GUI editor on markup template\n"
        "                              (shipped: resources/tools/tools_demo.json)\n"
        "      --theme-editor <path>   gX Tools: theme editor on the live scene\n"
        "                              (edits design tokens in place, save back to file)\n"
        "      --themlab               gX Tools: live design preview — THEMLAB widget\n"
        "                              gallery over the title scene + theme editor\n"
        "      --materialslab          gX Tools: SpecularCSS-inspired GUI material\n"
        "                              response gallery over the title scene\n"
        "      --shaderlab             gX Tools: translucency/lens/color-math GUI\n"
        "                              shader experiments over the title scene\n"
        "      --gfx-editor          gX Tools: live GFX editor (models/materials/\n"
        "                              reflections/lights/post effects)\n"
        "                              over the GFX scene (routes there; pair\n"
        "                              with --masterIndex N to edit elsewhere)\n"
        "      --wavetable-editor    gX Tools: synth wavetable editor (draw/\n"
        "                              generate, preview, raw .f32 load/save)\n"
        "      --synth-lab           gX Tools: playable synth (LMMS key rows,\n"
        "                              tuning/transpose, patch load/save)\n"
        "      --textwriter-editor   gX Tools: textwriter editor (lines/tags/\n"
        "                              choices with live scene preview)\n"
        "      --physics-editor      gX Tools: physics sandbox/applier tuning\n"
        "                              with JSON presets (routes to --physics)\n"
        "      --rail-editor         gX Tools: camera rail editor (keyframe\n"
        "                              grabs, play, JSON presets; needs gx_shell)\n"
        "      --background-editor   gX Tools: background editor (palette/\n"
        "                              decomposer/presets; routes to --background)\n"
        "      --sky-editor          gX Tools: sky editor (look + ephemeris\n"
        "                              clock; routes to --sky)\n"
        "      --gl-diagnostics      Audit GL state at module boundaries\n"
        "      --gl-diagnostics-verbose  Include per-stage GL state dumps\n"
        "      --theme <path>         Aesthetic preset file (GX_THEME env fallback;\n"
        "                              shipped: resources/style/theme_blueprint.json)\n"
        "      --battle               Jump to battle scene\n"
        "      --map                  Jump to map scene\n"
        "      --menu                 Jump to menu scene\n"
        "      --editor               Jump to editor scene\n"
        "      --rooms                Jump to rooms scene\n"
        "      --analog               Jump to analog CRT scene\n"
        "      --analog-mode <m>      Analog mode: ntsc, legacy, vhs or fft\n"
        "                              (fft = row-scanline luma filter lab)\n"
        "      --clock                Jump to PS2 clock scene\n"
        "      --sky                  Jump to sky scene\n"
        "      --teletext             Jump to teletext scene\n"
        "      --water                Jump to water scene\n"
        "      --wireframe            Jump to wireframe scene\n"
        "      --raymarch             Jump to raymarch scene\n"
        "      --physics              Jump to rigid-body props sandbox\n"
        "                              (GX_PHYSICS_PROPS=<n> prop count,\n"
        "                              GX_PHYSICS_RAGDOLLS=<n> pre-spawns ragdolls,\n"
        "                              GX_PHYSICS_EM=1 charges props, M toggles, GX_PHYSICS_B=x,y,z B field;\n"
        "                              GX_PHYSICS_TEMP=<K> pre-heats, H heats;\n"
        "                              GX_PHYSICS_HEAT/J, GX_PHYSICS_THERMAL=0)\n"
        "      --module <path.so>     Load a dynamic module explicitly (default\n"
        "                              build; GX_MODULE=a:b is the env fallback;\n"
        "                              modules/*.so scan only with development\n"
        "                              GX_MODULE_AUTOLOAD=ON; see docs/dynamic_modules.md)\n"
        "      --module-scene         Start the empty module-owned scene\n"
        "                              (docs/engine_frontend_contract.md)\n"
        "      --script <path>        Run an AngelScript shell script (needs the\n"
        "                              gx_shell module)\n"
        "      --script-editor        Open the scripting debugger panel (module)\n"
        "      --console              Open the developer console (module;\n"
        "                              F10 toggles at runtime)\n"
        "\n",
        name ? name : "gX_build",
        name ? name : "gX_build",
        name ? name : "gX_build",
        name ? name : "gX_build",
        name ? name : "gX_build");
}

gX_MainArguments arguments;

//opencode: payloads can reach 56 KiB, so keep the CLI buffer off the static
//   argument struct and allocate it only when --color-code is used.
static gX_I1 color_code_payload_set(const char *payload)
{
    if (!payload) payload = "";
    if (strlen(payload) > GX_COLOR_CODE_MAX_MULTI_PAYLOAD)
    {
        fprintf(stderr, "PARSE: --color-code payload exceeds %d bytes\n",
            (gX_I32)GX_COLOR_CODE_MAX_MULTI_PAYLOAD);
        return 0;
    }
    if (!arguments.colorCodePayload)
        arguments.colorCodePayload = (gX_I8 *)gX_Calloc(
            GX_COLOR_CODE_MAX_MULTI_PAYLOAD + 1);
    if (!arguments.colorCodePayload)
    {
        fprintf(stderr, "PARSE: --color-code payload allocation failed\n");
        return 0;
    }
    snprintf((char *)arguments.colorCodePayload,
        GX_COLOR_CODE_MAX_MULTI_PAYLOAD + 1, "%s", payload);
    return 1;
}

#ifndef GX_LEAN_RELEASE
static gX_I1 agent_path_set(gX_I8 **destination, const char *value)
{
    if (!destination || !value || !value[0]) return 0;
    size_t length = strlen(value);
    if (length > 4095) return 0;
    gX_I8 *copy = (gX_I8 *)gX_Calloc((gX_U32)(length + 1));
    if (!copy) return 0;
    memcpy(copy, value, length + 1);
    if (*destination) gX_Free((gX_I0 *)*destination);
    *destination = copy;
    return 1;
}
#endif

gX_I32 gX_Parse(int argc, char **argv);
gX_I32 gX_Parse(int argc, char **argv) {
    gX_I32 errors = 0;

    gX_I32 c = 0;
    gX_I32 option_index = 0;
    //ai: user-facing CLI — no parser debug noise, and getopt must not print
    //   its own message before we can fail with one actionable line.
    opterr = 0;
    static struct option long_options[] = {
        {"screenWidth", required_argument,  NULL, 0},
        {"screenHeight",required_argument,  NULL, 0},
        {"virtualWidth", required_argument, NULL, 0},
        {"virtualHeight",required_argument, NULL, 0},
        {"renderScale", required_argument,  NULL, 0},
        {"presentFilter", required_argument, NULL, 0},
        {"cartridge-y2k",no_argument,       NULL, 0},
        {"cartridge-ray1",no_argument,      NULL, 0},
        {"cartridge-particle",no_argument,  NULL, 0},
        {"console-shell",no_argument,       NULL, 0},
        {"targetFPS",   required_argument,  NULL, 0},
        {"seed",        required_argument,  NULL, 0},
        {"masterIndex", required_argument,  NULL, 0},
        {"fullScreen",  no_argument,        NULL, 0},
        {"monitor",     required_argument,  NULL, 0},
        {"logLevel",    required_argument,  NULL, 0},
        {"log-level",   required_argument,  NULL, 0},
        {"configFlags", required_argument,  NULL, 0},
        {"masterVolume",required_argument,  NULL, 0},
        {"preset",      required_argument,  NULL, 0},
        {"assets",      required_argument,  NULL, 0},    //opencode: v0.3.8 guest asset root (repeatable)
        {"guest-model", required_argument,  NULL, 0},    //opencode: v0.3.8 guest model injection
        {"no-gl-debug", no_argument,        NULL, 0},    //opencode: v0.3.8 skip the GL debug callback
        {"minimized",   no_argument,        NULL, 0},    //opencode: interactive iconified start (NOT for captures: backbuffer reads)
        {"disableAudio",no_argument,        NULL, 0},
        {"test-only",   no_argument,        NULL, 0},
#ifndef GX_LEAN_RELEASE
        {"agent-query", required_argument,  NULL, 0},
        {"agent-file",  required_argument,  NULL, 0},
        {"agent-out",   required_argument,  NULL, 0},
        {"agent-stdio", no_argument,        NULL, 0},
        {"agent-socket", required_argument, NULL, 0},
        {"agent-capability", required_argument, NULL, 0},
#endif
        {"color-code",  required_argument,  NULL, 0},
        {"color-code-tv", required_argument, NULL, 0},
        {"color-code-ecc", required_argument, NULL, 0},
        {"color-code-palette", required_argument, NULL, 0},
        {"color-code-file", required_argument, NULL, 0},
        {"ai-screenshot-final", no_argument, NULL, 0},
        {"ai-screenshot-after", required_argument, NULL, 0},
        {"layout-dump", required_argument, NULL, 0},
        {"layout-dump-frame", required_argument, NULL, 0},
        {"debug-view",  required_argument, NULL, 0},
        {"ssr-debug",   required_argument, NULL, 0},
        {"gfx-profile", optional_argument, NULL, 0},
        {"raymarch-profile", optional_argument, NULL, 0},
        {"hw-report", no_argument, NULL, 0},
        {"gfx-safe-mode", no_argument, NULL, 0},
        {"disableGUI",  no_argument,        NULL, 0},
        {"help",        no_argument,        NULL, 0},
        {"textwriter",  no_argument,        NULL, 0},
        {"synthvis",    no_argument,        NULL, 0},
        {"title",       no_argument,        NULL, 0},
        //opencode: register the documented native battle shortcut.
        {"battle",      no_argument,        NULL, 0},
        {"gfx",         no_argument,        NULL, 0},
        {"showcase",    no_argument,        NULL, 0},
        {"showcase-water", no_argument,     NULL, 0},
        {"showcase-minimal", no_argument,   NULL, 0},
        {"showcase-offscreen", no_argument, NULL, 0},
        {"reflectrow", no_argument,     NULL, 0},
        {"ledrow", no_argument,     NULL, 0},
        {"transparency-lab", no_argument, NULL, 0},
        {"showcase-y2k", no_argument, NULL, 0},
        {"forest", no_argument,     NULL, 0},
        {"lake", no_argument,       NULL, 0},
        {"layout-test", no_argument,   NULL, 0},
        {"layout-check", no_argument,  NULL, 0},
        {"showcase-planar", no_argument,    NULL, 0},
        {"analog",      no_argument,        NULL, 0},
        {"analog-mode", required_argument,  NULL, 0},
        {"background",  no_argument,        NULL, 0},
        {"bg-imgpro",         required_argument,  NULL, 0},
        {"bg-harness",        no_argument,        NULL, 0},
        {"bg-preset",         required_argument,  NULL, 0},
        {"bg-palette-mode",   required_argument,  NULL, 0},
        {"bg-react",          required_argument,  NULL, 0},
        {"bg-transition",     required_argument,  NULL, 0},
        {"theme",             required_argument,  NULL, 0},
        {"tools",             required_argument,  NULL, 0},
        {"theme-editor",      required_argument,  NULL, 0},
        {"themlab",           no_argument,        NULL, 0},
        {"materialslab",      no_argument,        NULL, 0},
        {"shaderlab",         no_argument,        NULL, 0},
        {"gfx-editor",        no_argument,        NULL, 0},
        //opencode: --wavetable-editor — synth wavetable authoring panel.
        {"wavetable-editor",  no_argument,        NULL, 0},
        //ai: --synth-lab — playable demo synth panel.
        {"synth-lab",         no_argument,        NULL, 0},
        //opencode: --textwriter-editor — textwriter authoring panel.
        {"textwriter-editor", no_argument,        NULL, 0},
        //ai: --physics-editor — sandbox/applier tuning panel.
        {"physics-editor",   no_argument,        NULL, 0},
        //opencode: --rail-editor — camera rail editor (module panel).
        {"rail-editor",      no_argument,        NULL, 0},
        //opencode: --background-editor — background authoring panel.
        {"background-editor", no_argument,       NULL, 0},
        //opencode: --sky-editor — sky look + ephemeris clock panel.
        {"sky-editor",       no_argument,        NULL, 0},
        {"gl-diagnostics", no_argument, NULL, 0},
        {"gl-diagnostics-verbose", no_argument, NULL, 0},
        {"clock",       no_argument,        NULL, 0},
        {"sky",         no_argument,        NULL, 0},
        {"teletext",    no_argument,        NULL, 0},
        {"water",       no_argument,        NULL, 0},
        {"wireframe",   no_argument,        NULL, 0},
        {"raymarch",    no_argument,        NULL, 0},
        {"physics",     no_argument,        NULL, 0},
        {"pp",          no_argument,        NULL, 0},
        //ai: dynamic modules — load a .so (shell = gx_shell.so) and the
        //   shell-facing args (inert until a module registers).
        {"module",      required_argument,  NULL, 0},
        {"module-scene", no_argument,       NULL, 0},
        {"script",      required_argument,  NULL, 0},
        {"script-editor", no_argument,      NULL, 0},
        {"console",     no_argument,        NULL, 0},
        {NULL, 0, NULL, 0}
    };
    while ((c = getopt_long(argc,argv,"w:h:",long_options,&option_index)) != -1) {
        switch (c) {
            case 0: {
                if (long_options[option_index].flag != 0) break;
                if (!strcmp(long_options[option_index].name,"renderScale")) {
                    arguments.renderScale = (gX_F32)atof(optarg);
                    arguments.hasRenderScale = true;
                }
                if (!strcmp(long_options[option_index].name,"presentFilter")) {
                    arguments.presentFilter = (strcmp(optarg, "soft") == 0
                        || strcmp(optarg, "linear") == 0
                        || strcmp(optarg, "1") == 0) ? 1 : 0;
                    arguments.hasPresentFilter = true;
                }
                if (!strcmp(long_options[option_index].name,"screenWidth")) {
                    arguments.screenWidth = (gX_U16)atoi(optarg);
                    arguments.hasScreenWidth = true;
                }
                if (!strcmp(long_options[option_index].name,"screenHeight")) {
                    arguments.screenHeight = (gX_U16)atoi(optarg);
                    arguments.hasScreenHeight = true;
                }
                if (!strcmp(long_options[option_index].name,"virtualWidth")) {
                    arguments.virtualWidth = (gX_U32)atoi(optarg);
                    arguments.hasVirtualWidth = true;
                }
                if (!strcmp(long_options[option_index].name,"virtualHeight")) {
                    arguments.virtualHeight = (gX_U32)atoi(optarg);
                    arguments.hasVirtualHeight = true;
                }
                if (!strcmp(long_options[option_index].name,"masterIndex")) {
                    arguments.masterIndex = (gX_I32)atoi(optarg);
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"targetFPS")) {
                    arguments.targetFPS = (gX_F32)atof(optarg);
                    arguments.hasTargetFPS = true;
                }
                if (!strcmp(long_options[option_index].name,"seed")) {
                    arguments.seed = (gX_U32)strtoul(optarg, NULL, 10);
                    arguments.hasSeed = true;
                }
                if (!strcmp(long_options[option_index].name,"test-only")) {
                    arguments.hasTestOnly = true;
                }
#ifndef GX_LEAN_RELEASE
                if (!strcmp(long_options[option_index].name,"agent-query")) {
                    if (!optarg || !optarg[0]
                        || (optarg[0] == '-' && optarg[1] == '-')
                        || strlen(optarg) >= sizeof(arguments.agentQuery)) {
                        fprintf(stderr,
                            "PARSE: --agent-query requires a query name; run --help for usage\n");
                        errors = 1;
                        goto parse_ret;
                    }
                    snprintf((char *)arguments.agentQuery,
                        sizeof(arguments.agentQuery), "%s", optarg);
                    arguments.hasAgentQuery = true;
                }
                if (!strcmp(long_options[option_index].name,"agent-file")) {
                    if (!optarg || !optarg[0]
                        || (optarg[0] == '-' && optarg[1] == '-')
                        || !agent_path_set(&arguments.agentFilePath, optarg)) {
                        fprintf(stderr,
                            "PARSE: --agent-file requires a path; run --help for usage\n");
                        errors = 1;
                        goto parse_ret;
                    }
                    arguments.hasAgentFile = true;
                }
                if (!strcmp(long_options[option_index].name,"agent-out")) {
                    if (!optarg || !optarg[0]
                        || (optarg[0] == '-' && optarg[1] == '-')
                        || !agent_path_set(&arguments.agentOutputPath, optarg)) {
                        fprintf(stderr,
                            "PARSE: --agent-out requires a path; run --help for usage\n");
                        errors = 1;
                        goto parse_ret;
                    }
                }
                if (!strcmp(long_options[option_index].name,"agent-stdio")) {
                    arguments.hasAgentStdio = true;
                }
                //[ai: idea=GX-I338] --agent-socket endpoint path copy.
                if (!strcmp(long_options[option_index].name,"agent-socket")) {
                    if (!optarg || !optarg[0]
                        || (optarg[0] == '-' && optarg[1] == '-')
                        || !agent_path_set(&arguments.agentSocketPath, optarg)) {
                        fprintf(stderr,
                            "PARSE: --agent-socket requires an endpoint path; run --help for usage\n");
                        errors = 1;
                        goto parse_ret;
                    }
                    arguments.hasAgentSocket = true;
                }
                if (!strcmp(long_options[option_index].name,
                        "agent-capability")) {
                    if (!optarg || (strcasecmp(optarg, "observe") != 0
                            && strcasecmp(optarg, "author") != 0)) {
                        fprintf(stderr,
                            "PARSE: --agent-capability expects observe or author\n");
                        errors = 1;
                        goto parse_ret;
                    }
                    arguments.hasAgentCapability = true;
                    arguments.agentCapabilityAuthor =
                        strcasecmp(optarg, "author") == 0 ? 1 : 0;
                }
#endif
#ifdef GX_PROFILE_CORE
                //ai: GX-I204 — Core excludes the screen-code presenter; reject
                //    the family before allocation or backend init.
                if (!strncmp(long_options[option_index].name,
                        "color-code", 10)) {
                    fprintf(stderr,
                        "PARSE: --%s is not available in the Core profile\n",
                        long_options[option_index].name);
                    errors++;
                    return errors;
                }
#endif
                if (!strcmp(long_options[option_index].name,"color-code")) {
                    arguments.hasColorCode = true;
                    arguments.hasColorCodeFile = false;
                    arguments.colorCodeTv = false;
                    if (!color_code_payload_set(optarg)) return 0;
                }
                if (!strcmp(long_options[option_index].name,"color-code-tv")) {
                    arguments.hasColorCode = true;
                    arguments.hasColorCodeFile = false;
                    arguments.colorCodeTv = true;
                    if (!color_code_payload_set(optarg)) return 0;
                }
                if (!strcmp(long_options[option_index].name,"color-code-ecc")) {
                    if (optarg && !strcmp(optarg, "rs"))
                        arguments.colorCodeEcc = GX_COLOR_CODE_ECC_RS;
                    else if (optarg && !strcmp(optarg, "secded"))
                        arguments.colorCodeEcc = GX_COLOR_CODE_ECC_SECDED_XOR;
                    else {
                        fprintf(stderr, "PARSE: --color-code-ecc expects secded or rs\n");
                        return 0;
                    }
                }
                if (!strcmp(long_options[option_index].name,"color-code-palette")) {
                    if (optarg && !strcmp(optarg, "16"))
                        arguments.colorCodePalette = GX_COLOR_CODE_PALETTE_16COLOR;
                    else if (optarg && !strcmp(optarg, "8"))
                        arguments.colorCodePalette = GX_COLOR_CODE_PALETTE_8COLOR;
                    else if (optarg && !strcmp(optarg, "4"))
                        arguments.colorCodePalette = GX_COLOR_CODE_PALETTE_4COLOR;
                    else {
                        fprintf(stderr, "PARSE: --color-code-palette expects 16, 8 or 4\n");
                        return 0;
                    }
                }
                if (!strcmp(long_options[option_index].name,"color-code-file")) {
                    arguments.hasColorCode = true;
                    arguments.hasColorCodeFile = true;
                    arguments.colorCodeTv = false;
                    snprintf(arguments.colorCodeFilePath,
                        sizeof(arguments.colorCodeFilePath), "%s",
                        optarg ? optarg : "");
                }
                //ai: dynamic module — --module <path.so>
                if (!strcmp(long_options[option_index].name,"module")) {
                    strncpy(arguments.modulePath, optarg, sizeof(arguments.modulePath) - 1);
                    arguments.hasModule = true;
                }
                //ai: module-owned scene — generic empty frame for a module.
                if (!strcmp(long_options[option_index].name,"module-scene")) {
                    arguments.masterIndex = gX_SCENE_MODULE;
                    arguments.hasMasterIndex = true;
                }
                //ai: scripting shell — --script <path.as> (needs a module)
                if (!strcmp(long_options[option_index].name,"script")) {
                    strncpy(arguments.asScriptPath, optarg, sizeof(arguments.asScriptPath) - 1);
                    arguments.hasAsScript = true;
                }
                //ai: scripting debugger panel — --script-editor
                if (!strcmp(long_options[option_index].name,"script-editor")) {
                    arguments.scriptEditor = true;
                }
                //ai: developer console — --console
                if (!strcmp(long_options[option_index].name,"console")) {
                    arguments.console = true;
                }
                //opencode: headless capture — screenshot then exit
                if (!strcmp(long_options[option_index].name,"ai-screenshot-final")) {
                    arguments.aiScreenshotFinal = true;
                }
                if (!strcmp(long_options[option_index].name,"ai-screenshot-after")) {
                    arguments.hasAiScreenshotAfter = true;
                    arguments.aiScreenshotAfter = (gX_U32)atoi(optarg);
                }
                if (!strcmp(long_options[option_index].name,"layout-dump")) {
                    snprintf(arguments.layoutDumpPath,
                        sizeof(arguments.layoutDumpPath), "%s", optarg);
                    arguments.hasLayoutDump = true;
                }
                if (!strcmp(long_options[option_index].name,"layout-dump-frame")) {
                    arguments.layoutDumpFrame = atoi(optarg);
                    if (arguments.layoutDumpFrame < 1) arguments.layoutDumpFrame = 1;
                }
                if (!strcmp(long_options[option_index].name,"debug-view")) {
                    arguments.hasDebugView = true;
                    arguments.debugView = (gX_U32)atoi(optarg);
                }
                if (!strcmp(long_options[option_index].name,"ssr-debug")) {
                    arguments.hasSsrDebug = true;
                    arguments.ssrDebug = (gX_I32)atoi(optarg);
                }
                //opencode: --gfx-profile[=path.csv] — per-frame GPU timing CSV
                if (!strcmp(long_options[option_index].name,"gfx-profile")) {
                    arguments.gfxProfile = true;
                    if (optarg) snprintf(arguments.gfxProfilePath, sizeof(arguments.gfxProfilePath), "%s", optarg);
                }
                //ai: --hw-report — capability report + hardware tier
                if (!strcmp(long_options[option_index].name,"hw-report")) {
                    arguments.hasHwReport = true;
                }
                //ai: --raymarch-profile[=path.csv] — per-frame raymarch GPU timers
                if (!strcmp(long_options[option_index].name,"raymarch-profile")) {
                    arguments.raymarchProfile = true;
                    snprintf(arguments.raymarchProfilePath,
                        sizeof(arguments.raymarchProfilePath), "%s",
                        optarg ? optarg : "profiles/raymarch_timing.csv");
                }
                if (!strcmp(long_options[option_index].name,"gfx-safe-mode")) {
                    arguments.gfxSafeMode = true;
                }
                if (!strcmp(long_options[option_index].name,"gl-diagnostics")) {
                    arguments.hasGlDiagnostics = true;
                }
                if (!strcmp(long_options[option_index].name,"gl-diagnostics-verbose")) {
                    arguments.hasGlDiagnostics = true;
                    arguments.hasGlDiagnosticsVerbose = true;
                }
                if (!strcmp(long_options[option_index].name,"fullScreen")) {
                    arguments.fullScreen = true;
                }
                if (!strcmp(long_options[option_index].name,"monitor")) {
                    arguments.monitor = (gX_I32)atoi(optarg);
                }
                if (!strcmp(long_options[option_index].name,"logLevel")
                    || !strcmp(long_options[option_index].name,"log-level")) {
                    gX_I32 level = gX_Log_LevelParse((const gX_I8 *)optarg);
                    if (level < 0) {
                        fprintf(stderr, "PARSE: --logLevel expects trace5..trace, "
                            "debug, info, notice, warning, error, alert, fatal, "
                            "none, or 0-13; got '%s'\n", optarg);
                        errors = 1;
                        goto parse_ret;
                    }
                    arguments.logLevel = level;
                    arguments.hasLogLevel = true;
                }
                if (!strcmp(long_options[option_index].name,"configFlags")) {
                    arguments.configFlags = (gX_U32)atoi(optarg);
                    arguments.hasConfigFlags = true;
                }
                if (!strcmp(long_options[option_index].name,"masterVolume")) {
                    arguments.masterVolume = (gX_F32)atof(optarg);
                    arguments.hasMasterVolume = true;
                }
                if (!strcmp(long_options[option_index].name,"preset")) {
                    arguments.hasPreset = true;
                    arguments.preset = (gX_I32)atoi(optarg);
                }
                //opencode: v0.3.8 - guest asset system: --assets registers an
                //   external resource root (fallback-only priority, repeatable
                //   up to 8); --guest-model injects foreign models into the
                //   showcase as an additive ring for gfx perf testing
                if (!strcmp(long_options[option_index].name,"assets")) {
                    if (arguments.guestAssetCount < 8) {
                        gX_I32 n = snprintf(arguments.guestAssets[arguments.guestAssetCount],
                            sizeof(arguments.guestAssets[0]), "%s", optarg);
                        if (n > 0) arguments.guestAssetCount++;
                    } else {
                        fprintf(stderr, "PARSE: --assets max 8 roots, ignoring '%s'\n", optarg);
                    }
                }
if (!strcmp(long_options[option_index].name,"guest-model")) {
                    gX_I8 gm[256];
                    gX_I32 n = snprintf(gm, sizeof(gm), "%s", optarg ? optarg : "");
                    if (n > 0 && (gX_U32)n < sizeof(gm)) {
                        // format: subpath[:count] — count defaults to 1, capped at 64
                        gX_I8 *colon = (gX_I8 *)strrchr((const char *)gm, ':');
                        arguments.guestCount = 1;
                        if (colon && colon != gm) {
                            arguments.guestCount = atoi((const char *)colon + 1);
                            if (arguments.guestCount < 1) arguments.guestCount = 1;
                            if (arguments.guestCount > 64) arguments.guestCount = 64;
                            *colon = 0;
                        }
                        snprintf(arguments.guestModel, sizeof(arguments.guestModel), "%s", gm);
                        fprintf(stderr, "PARSE: guest model '%s' x%d\n", arguments.guestModel, arguments.guestCount);
                    }
                }
                //opencode: v0.3.8 — skip the GL debug callback entirely
                //   (headless/harness runs; identical to gameX's --no-gl-debug)
                if (!strcmp(long_options[option_index].name,"no-gl-debug")) {
                    arguments.noGlDebug = true;
                }
                //opencode: iconified start (interactive only — captures read
                //   the backbuffer; see gX_Backend_Init limitation note).
                if (!strcmp(long_options[option_index].name,"minimized")) {
                    arguments.minimized = true;
                }
                if (!strcmp(long_options[option_index].name,"disableAudio")) {
                    arguments.disableModuleAudio = true;
                }
                if (!strcmp(long_options[option_index].name,"disableGUI")) {
                    arguments.disableModuleGUI = true;
                }
                if (!strcmp(long_options[option_index].name,"help")) {
                    //ai: help is a successful query, not a parse failure.
                    gX_Parse_Help(argv[0]);
                    arguments.showHelp = true;
                    errors = 0;
                    goto parse_ret;
                }
                //opencode: scene shortcuts
                if (!strcmp(long_options[option_index].name,"textwriter")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_TEXTWRITER;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"synthvis")) {
                    arguments.masterIndex = gX_SCENE_SYNTHVIS;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"title")) {
                    arguments.masterIndex = gX_SCENE_TITLE;
                    arguments.hasMasterIndex = true;
                }
                //opencode: route the native battle shortcut to the battle scene.
                if (!strcmp(long_options[option_index].name,"battle")) {
                    arguments.masterIndex = gX_SCENE_BATTLE;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"gfx")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"showcase")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                }
                if (!strcmp(long_options[option_index].name,"showcase-water")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseWater = true;
                }
                //opencode: v0.1.24 — minimal reflection verification scene
                //   (--showcase-minimal) and its exact-planar oracle variant
                //   (--showcase-planar, same scene but the plane mirrors via
                //   the planar-reflection RT instead of SSR)
                if (!strcmp(long_options[option_index].name,"showcase-minimal")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseMinimal = true;
                }
                //ai: GX-I104 — off-screen cubemap vs screen-space witness.
                if (!strcmp(long_options[option_index].name,"showcase-offscreen")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseOffscreen = true;
                }
                //opencode: v0.3.4 - reflection material-sweep row testbed
                if (!strcmp(long_options[option_index].name,"reflectrow")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseReflectRow = true;
                }
                //opencode: night LED testbed - moonlit slab, PBR centerpiece,
                //   LED ring, animated light rig (orbit/blink/hue)
                if (!strcmp(long_options[option_index].name,"ledrow")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseLedRow = true;
                }
                //ai: known-alpha 3D compositing fixture on the proven minimal
                //    showcase path; safe mode keeps effects/tonemap out.
                if (!strcmp(long_options[option_index].name,"transparency-lab")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseMinimal = true;
                    arguments.gfxSafeMode = true;
                    arguments.transparencyLab = true;
                }
                //opencode: opt-in visual direction study — never changes the
                //   default GFX scene or any reflection verification fixture.
                if (!strcmp(long_options[option_index].name,"showcase-y2k")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseY2K = true;
                }
                //ai: bootable cartridge profile — the same Y2K scene with the
                //   low-res presentation, authored textures, diffraction and
                //   Max quality applied as a fixed console profile.
                if (!strcmp(long_options[option_index].name,"cartridge-y2k")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseY2K = true;
                    arguments.cartridgeY2K = true;
                    arguments.cartridgeRay1 = false;
                    arguments.cartridgeParticle = false;
                }
                //ai: bootable RAY-1 raymarch cartridge — Full quality and a
                //   fixed authored camera over the 320x240 console profile.
                if (!strcmp(long_options[option_index].name,"cartridge-ray1")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_RAYMARCH;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = false;
                    arguments.showcaseY2K = false;
                    arguments.cartridgeY2K = false;
                    arguments.cartridgeRay1 = true;
                    arguments.cartridgeParticle = false;
                }
                //ai: bootable particle/physics cartridge — deterministic
                //   sandbox entry with an authored overview camera.
                if (!strcmp(long_options[option_index].name,"cartridge-particle")) {
                    arguments.masterIndex = gX_SCENE_PHYSICS;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = false;
                    arguments.showcaseY2K = false;
                    arguments.cartridgeY2K = false;
                    arguments.cartridgeRay1 = false;
                    arguments.cartridgeParticle = true;
                }
                //ai: gX-240 shell boot route — the title template opens the
                //   console view instead of the main menu.
                if (!strcmp(long_options[option_index].name,"console-shell")) {
                    arguments.masterIndex = gX_SCENE_TITLE;
                    arguments.hasMasterIndex = true;
                    arguments.consoleShell = true;
                }
                //opencode: dead-forest testbed - 110 guest trees via the
                //   GX_ASSETS guest fallback + thick volume fog (batch read)
                if (!strcmp(long_options[option_index].name,"forest")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseForest = true;
                }
                //opencode: forest-ringed lake testbed - water plane + banks
                //   + tree ring via the GX_ASSETS guest fallback + thin fog
                if (!strcmp(long_options[option_index].name,"lake")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseLake = true;
                }
                if (!strcmp(long_options[option_index].name,"showcase-planar")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.showcaseMinimal = true;
                    arguments.showcasePlanar = true;
                }
                //opencode: layout harness — broken scene + headless verifier
                if (!strcmp(long_options[option_index].name,"layout-test")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.layoutTest = true;
                }
                if (!strcmp(long_options[option_index].name,"layout-check")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                    arguments.showcase = true;
                    arguments.layoutTest = true;
                    arguments.layoutCheck = true;
                }
                //opencode: new renderer scene shortcuts
                if (!strcmp(long_options[option_index].name,"analog")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_ANALOG;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"analog-mode")) {
                    arguments.hasAnalogMode = true;
                    if (!strcmp(optarg, "ntsc")) arguments.analogMode = 0;
                    else if (!strcmp(optarg, "legacy")) arguments.analogMode = 1;
                    else if (!strcmp(optarg, "vhs")) arguments.analogMode = 2;
                    else if (!strcmp(optarg, "fft")) arguments.analogMode = 3;
                    else {
                        arguments.hasAnalogMode = false;
                        fprintf(stderr,
                            "PARSE: --analog-mode expects ntsc, legacy, vhs or fft\n");
                    }
                }
                if (!strcmp(long_options[option_index].name,"background")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_BACKGROUND;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"clock")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_CLOCK;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"sky")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_SKY;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"teletext")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_TELETEXT;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"water")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_WATER;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"wireframe")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_WIREFRAME;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"bg-imgpro")) {
                    strncpy(arguments.bgImgProPath, optarg, sizeof(arguments.bgImgProPath) - 1);
                    arguments.hasBgImgPro = true;
                }
                if (!strcmp(long_options[option_index].name,"bg-harness")) {
                    arguments.bgHarness = true;
                }
                if (!strcmp(long_options[option_index].name,"bg-preset")) {
                    strncpy(arguments.bgPresetPath, optarg, sizeof(arguments.bgPresetPath) - 1);
                    arguments.hasBgPreset = true;
                }
                if (!strcmp(long_options[option_index].name,"bg-palette-mode")) {
                    arguments.bgPaletteMode = atoi(optarg);
                    arguments.hasBgPaletteMode = true;
                }
                if (!strcmp(long_options[option_index].name,"bg-react")) {
                    arguments.bgReactType = atoi(optarg);
                    arguments.hasBgReact = true;
                }
                if (!strcmp(long_options[option_index].name,"bg-transition")) {
                    strncpy(arguments.bgTransitionPath, optarg, sizeof(arguments.bgTransitionPath) - 1);
                    arguments.hasBgTransition = true;
                    arguments.bgTransitionDuration = 2.0f;
                }
                if (!strcmp(long_options[option_index].name,"theme")) {
                    strncpy(arguments.themePath, optarg, sizeof(arguments.themePath) - 1);
                    arguments.hasThemePath = true;
                }
                if (!strcmp(long_options[option_index].name,"tools")) {
                    //ai: required_argument would otherwise consume the next
                    //   flag as a markup path; fail closed with one clear line.
                    if (!optarg || !optarg[0]
                        || (optarg[0] == '-' && optarg[1] == '-')) {
                        fprintf(stderr,
                            "PARSE: --" "tools requires a markup path; run --help for usage\n");
                        errors = 1;
                        goto parse_ret;
                    }
                    strncpy(arguments.toolsMarkupPath, optarg, sizeof(arguments.toolsMarkupPath) - 1);
                    arguments.hasTools = true;
                    arguments.masterIndex = gX_SCENE_GUIPLAYGROUND;
                    arguments.hasMasterIndex = true;
                }
                if (!strcmp(long_options[option_index].name,"theme-editor")) {
                    strncpy(arguments.themeEditorPath, optarg, sizeof(arguments.themeEditorPath) - 1);
                    arguments.hasThemeEditor = true;
                }
                //opencode: v0.6.2 — --themlab — live design preview. Routes
                //   to the title scene and forces the THEMLAB template onto
                //   canvas 2 (via gX_Tools_ThemLab_Init in main_load) — a
                //   clean preview only. Pair with --theme-editor <path> to
                //   edit tokens live against the gallery.
                if (!strcmp(long_options[option_index].name,"themlab")) {                    arguments.themlab = true;
                    arguments.masterIndex = gX_SCENE_TITLE;
                    arguments.hasMasterIndex = true;
                    //opencode: build via the gui.c GX_GUI_TEMPLATE_FORCE audit
                    //   hook (same early path as the working guitester) — a
                    //   late AddMake leaves shapes/shaders unable to draw.
                    setenv("GX_GUI_TEMPLATE_FORCE", "THEMLAB", 1);
                }
                //opencode: --materialslab — deterministic material response
                //   gallery on canvas 2 over the title scene.
                if (!strcmp(long_options[option_index].name,"materialslab")) {
                    arguments.masterIndex = gX_SCENE_TITLE;
                    arguments.hasMasterIndex = true;
                    setenv("GX_GUI_TEMPLATE_FORCE", "MATERIALSLAB", 1);
                }
                //opencode: --shaderlab — translucency/lens/color-math GUI
                //   shader experiments on canvas 2 over the title scene.
                if (!strcmp(long_options[option_index].name,"shaderlab")) {
                    arguments.masterIndex = gX_SCENE_TITLE;
                    arguments.hasMasterIndex = true;
                    setenv("GX_GUI_TEMPLATE_FORCE", "SHADERLAB", 1);
                }
                //opencode: --gfx-editor — GFX editor over the live scene.
                //   Routes to the GFX scene by default (nothing to edit
                //   elsewhere; mirrors --tools→GUIPLAYGROUND). An explicit
                //   --masterIndex later on the command line wins (parse order).
                //   Opened via Tools_Gfx_Init in main_load.
                if (!strcmp(long_options[option_index].name,"gfx-editor")) {
                    arguments.hasGfxEditor = true;
                    arguments.masterIndex = gX_SCENE_RENDERER_GFX;
                    arguments.hasMasterIndex = true;
                }
                //opencode: --wavetable-editor — synth wavetable editor. No
                //   routing: it edits engine synth state, usable over any
                //   scene (title by default). Opened in main_load.
                if (!strcmp(long_options[option_index].name,"wavetable-editor")) {
                    arguments.hasWavetableEditor = true;
                }
                //ai: --synth-lab — playable synth; no routing (works over
                //   any scene, and avoids double note handling on synthvis).
                if (!strcmp(long_options[option_index].name,"synth-lab")) {
                    arguments.hasSynthLab = true;
                }
                //opencode: --textwriter-editor — textwriter editor. Routes to
                //   the textwriter scene by default (the preview surface); an
                //   explicit --masterIndex later on the command line wins.
                if (!strcmp(long_options[option_index].name,"textwriter-editor")) {
                    arguments.hasTextwriterEditor = true;
                    arguments.masterIndex = gX_SCENE_RENDERER_TEXTWRITER;
                    arguments.hasMasterIndex = true;
                }
                //ai: --physics-editor — sandbox tuning. Routes to the physics
                //   scene (the tuning target); an explicit --masterIndex later
                //   on the command line wins.
                if (!strcmp(long_options[option_index].name,"physics-editor")) {
                    arguments.hasPhysicsEditor = true;
                    arguments.masterIndex = gX_SCENE_PHYSICS;
                    arguments.hasMasterIndex = true;
                }
                //opencode: --rail-editor — camera rail editor (module panel;
                //   no routing, it works over any scene).
                if (!strcmp(long_options[option_index].name,"rail-editor")) {
                    arguments.hasRailEditor = true;
                }
                //opencode: --background-editor — focused background authoring;
                //   the opener routes to the --background scene.
                if (!strcmp(long_options[option_index].name,"background-editor")) {
                    arguments.hasBackgroundEditor = true;
                }
                //opencode: --sky-editor — sky look + ephemeris clock; the
                //   opener routes to the --sky scene.
                if (!strcmp(long_options[option_index].name,"sky-editor")) {
                    arguments.hasSkyEditor = true;
                }
                if (!strcmp(long_options[option_index].name,"raymarch")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_RAYMARCH;
                    arguments.hasMasterIndex = true;
                }
                //ai: --physics — rigid-body props sandbox (shared physics world)
                if (!strcmp(long_options[option_index].name,"physics")) {
                    arguments.masterIndex = gX_SCENE_PHYSICS;
                    arguments.hasMasterIndex = true;
                }
                //ai: --pp — the postprocess shader-chain scene
                if (!strcmp(long_options[option_index].name,"pp")) {
                    arguments.masterIndex = gX_SCENE_RENDERER_PP;
                    arguments.hasMasterIndex = true;
                }
                break;
            }
            case 'w': {
                arguments.screenWidth = (gX_U16)atoi(optarg);
                arguments.hasScreenWidth = true;
                break;
            }
            case 'h': {
                arguments.screenHeight = (gX_U16)atoi(optarg);
                arguments.hasScreenHeight = true;
                break;
            }
            case '?': {
                //ai: fail closed with one actionable line; a typo must not
                //   fall through to a windowed boot.
                if (optopt == 'w' || optopt == 'h')
                    fprintf(stderr, "missing argument for -%c; run --help for usage\n", optopt);
                else if (optopt == 0 && optind > 0 && optind <= argc
                    && argv[optind - 1][0] == '-' && argv[optind - 1][1] == '-'
                    && !strcmp(argv[optind - 1] + 2, "tools"))
                    fprintf(stderr,
                        "PARSE: --" "tools requires a markup path; run --help for usage\n");
#ifndef GX_LEAN_RELEASE
                else if (optopt == 0 && optind > 0 && optind <= argc
                    && argv[optind - 1][0] == '-' && argv[optind - 1][1] == '-'
                    && !strcmp(argv[optind - 1] + 2, "agent-socket"))
                    fprintf(stderr,
                        "PARSE: --agent-socket requires an endpoint path; run --help for usage\n");
#endif
                else
                    fprintf(stderr, "unknown option; run --help for valid options\n");
                errors = 1;
                goto parse_ret;
            }
            default: break;
        }
    }

#ifndef GX_LEAN_RELEASE
    if (arguments.hasAgentQuery && arguments.hasAgentFile) {
        fprintf(stderr,
            "PARSE: --agent-query and --agent-file are mutually exclusive\n");
        errors = 1;
    }
    if (arguments.hasAgentStdio && (arguments.hasAgentQuery
            || arguments.hasAgentFile || arguments.agentOutputPath)) {
        fprintf(stderr,
            "PARSE: --agent-stdio cannot be combined with --agent-query, --agent-file or --agent-out\n");
        errors = 1;
    }
    //[ai: idea=GX-I338] --agent-socket conflicts and agent-mode checks.
    if (arguments.hasAgentSocket && (arguments.hasAgentStdio
            || arguments.hasAgentQuery || arguments.hasAgentFile
            || arguments.agentOutputPath)) {
        fprintf(stderr,
            "PARSE: --agent-socket cannot be combined with --agent-stdio, --agent-query, --agent-file or --agent-out\n");
        errors = 1;
    }
    if ((arguments.hasAgentQuery || arguments.hasAgentFile
            || arguments.hasAgentStdio || arguments.hasAgentSocket)
        && (arguments.hasTestOnly || arguments.hasEsDumpShader
            || arguments.hasVkDumpShader)) {
        fprintf(stderr,
            "PARSE: agent mode cannot be combined with test-only or shader dump modes\n");
        errors = 1;
    }
    if (arguments.agentOutputPath && !arguments.hasAgentQuery
        && !arguments.hasAgentFile) {
        fprintf(stderr,
            "PARSE: --agent-out requires --agent-query or --agent-file\n");
        errors = 1;
    }
    if (arguments.hasAgentCapability
        && !(arguments.hasAgentQuery || arguments.hasAgentFile
            || arguments.hasAgentStdio || arguments.hasAgentSocket)) {
        fprintf(stderr,
            "PARSE: --agent-capability requires an agent mode\n");
        errors = 1;
    }
    if ((arguments.hasAgentQuery || arguments.hasAgentFile
            || arguments.hasAgentStdio || arguments.hasAgentSocket)
        && arguments.hasColorCode) {
        fprintf(stderr,
            "PARSE: agent mode cannot be combined with color-code presentation\n");
        errors = 1;
    }
    if (errors) goto parse_ret;
    if (arguments.hasAgentStdio)
        gX_Log_SetConsoleStream(stderr);
#endif

    //opencode: v0.3.8 — aesthetic presets: --theme <path> wins, GX_THEME env
    //   falls back (consumed before gX_GUI_Load via gX_GUI_Style_SetThemePath)
    if (!arguments.hasThemePath) {
        const gX_I8 *envTheme = getenv("GX_THEME");
        if (envTheme && envTheme[0]) {
            strncpy(arguments.themePath, envTheme, sizeof(arguments.themePath) - 1);
            arguments.hasThemePath = true;
        }
    }
    if (arguments.hasThemePath) {
        gX_GUI_Style_SetThemePath(arguments.themePath);
        gX_TraceLog(gX_LOG_INFO, "Style: theme preset '%s' (CLI/env)", arguments.themePath);
    } else if (arguments.hasThemeEditor) {
        //opencode: v0.4.0 — the theme editor targets its own theme file, so
        //   the scene renders with it from frame one (same pre-load path as
        //   --theme)
        gX_GUI_Style_SetThemePath(arguments.themeEditorPath);
        gX_TraceLog(gX_LOG_INFO, "Style: theme editor target '%s'", arguments.themeEditorPath);
    }

    return errors;

parse_ret:
    return errors;
}
