#ai: GX-I268 — gX target APIs need 3.13; bundled raylib requires 3.25.
cmake_minimum_required(VERSION 3.25)
project(gX_build LANGUAGES C CXX ASM)

set(CMAKE_MODULE_PATH ${CMAKE_CURRENT_SOURCE_DIR}/cmake)

include(CompilerFlags)

#ai: GX-I204 — explicit build profile. Default is the full Release artifact;
#   Core is a separate, explicitly selected artifact once its sub-cap is
#   measured. Development keeps the test/instrumentation lane.
set(GX_PROFILE "default" CACHE STRING "Build profile (default, core, development)")
set_property(CACHE GX_PROFILE PROPERTY STRINGS default core development)
if(NOT GX_PROFILE MATCHES "^(default|core|development)$")
    message(FATAL_ERROR "GX_PROFILE must be default, core or development")
endif()

#ai: opt-in compiler runtimes. The capability probes above decide support;
#   these flags stay off the default build.
option(GX_SANITIZE "Build gX targets with ASan + UBSan" OFF)
option(GX_TSAN "Build gX targets with ThreadSanitizer" OFF)
option(GX_COVERAGE "Build gX targets with gcov coverage instrumentation" OFF)
option(GX_HARDEN "Build gX targets with runtime hardening flags" OFF)
if(GX_HARDEN AND NOT CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
    message(FATAL_ERROR "GX_HARDEN requires GCC or Clang")
endif()
if(GX_SANITIZE AND (NOT GX_HAVE_SANITIZE_ADDRESS OR NOT GX_HAVE_SANITIZE_UNDEFINED))
    message(FATAL_ERROR "GX_SANITIZE requested but ASan/UBSan support was not detected")
endif()
if(GX_TSAN AND NOT GX_HAVE_SANITIZE_THREAD)
    message(FATAL_ERROR "GX_TSAN requested but ThreadSanitizer support was not detected")
endif()
if(GX_SANITIZE AND GX_TSAN)
    message(FATAL_ERROR "GX_SANITIZE and GX_TSAN are separate builds")
endif()
if(GX_COVERAGE AND NOT GX_HAVE_COVERAGE)
    message(FATAL_ERROR "GX_COVERAGE requested but coverage support was not detected")
endif()

#ai: winpthreads provides the POSIX threads API on MinGW; CMake resolves the
#   right target on every platform.
set(THREADS_PREFER_PTHREAD_FLAG ON)
find_package(Threads REQUIRED)

#ai: Windows modules link this generated import library from the exe.
if(WIN32)
    set(GX_MODULE_IMPORT_LIB libgX_build.dll.a)
endif()

#opencode: v0.5.0 — compute/SSBO light culling. raylib must build with
#   GRAPHICS_API_OPENGL_43 (OPENGL_VERSION=4.3) or compute+SSBO compile out
#   of rlgl with only log warnings. Default build stays GL 3.3 (uniform
#   lights, 32-slot ceiling); the 3.3 binary ignores the SSBO path.
option(GX_COMPUTE "Build raylib with OpenGL 4.3 + enable SSBO light path" OFF)
#ai: GX-I171 — Linux desktop GLES 3.x loader/context target. The generated
#   glad loader matches the ES3.2 entry-point set; raylib requests an ES 3.0
#   context through GLFW EGL. This is a named desktop target, not a mobile or
#   Web port claim.
option(GX_GLES "Build the GLES 3.x loader/context target" OFF)
if(GX_GLES AND GX_COMPUTE)
    message(FATAL_ERROR "GX_GLES and GX_COMPUTE are separate profiles (ES3.x has no desktop compute profile)")
endif()
if(GX_GLES AND NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
    message(FATAL_ERROR "GX_GLES currently supports the Linux desktop target")
endif()
if(GX_GLES)
    add_definitions(-DGX_GLES=1 -DGLAD_GLES2_USE_SYSTEM_EGL)
    #ai: the profile is compile/headless only; keep the vendored GLFW build on
    #    X11 so no Wayland window backend is dragged into the test profile.
    set(GLFW_BUILD_WAYLAND OFF CACHE BOOL "" FORCE)
    set(GLFW_BUILD_X11 ON CACHE BOOL "" FORCE)
    set(OPENGL_VERSION "ES 3.0" CACHE STRING "raylib OpenGL version" FORCE)
elseif(GX_COMPUTE)
    add_definitions(-DGX_COMPUTE)
    set(OPENGL_VERSION "4.3" CACHE STRING "raylib OpenGL version" FORCE)
else()
    set(OPENGL_VERSION "OFF" CACHE STRING "raylib OpenGL version" FORCE)
endif()

#opencode: kernel cluster — renderer/scene form an atomic unit
#   (scene uses renderer). Setting GX_ENABLE_RENDERER or
#   GX_ENABLE_SCENE=OFF drops both source dirs (kernel-only build:
#   lifecycle + gui/tools, masterIndex stays NULL).
#   NOTE: gX_ENABLE_GAME keeps its config.h default (0 = game-content
#   headers absent) in BOTH configs — it is not a cmake option yet.
#   cmake -B build/kernel -DGX_ENABLE_RENDERER=OFF && cmake --build build/kernel
option(GX_ENABLE_RENDERER "Enable renderer module (atomic with scene+game sources)" ON)
option(GX_ENABLE_SCENE "Enable scene module (atomic with renderer+game sources)" ON)
if(NOT GX_ENABLE_RENDERER OR NOT GX_ENABLE_SCENE)
    set(GX_ENABLE_RENDERER OFF CACHE BOOL "Enable renderer module (atomic with scene+game sources)" FORCE)
    set(GX_ENABLE_SCENE OFF CACHE BOOL "Enable scene module (atomic with renderer+game sources)" FORCE)
endif()
if(GX_ENABLE_RENDERER)
    add_definitions(-DgX_ENABLE_RENDERER=1)
else()
    add_definitions(-DgX_ENABLE_RENDERER=0)
endif()
if(GX_ENABLE_SCENE)
    add_definitions(-DgX_ENABLE_SCENE=1)
else()
    add_definitions(-DgX_ENABLE_SCENE=0)
endif()

#ai: optional ODE rigid-body backend for the physics wrapper
#   (wrappers/physics.c). When found, the wrapper compiles its ODE
#   implementation; otherwise no-op stubs keep the engine building without
#   the dependency. Disable explicitly with -DGX_USE_ODE=OFF.
option(GX_USE_ODE "Enable the ODE rigid-body physics backend (stubs when off/missing)" ON)
if(GX_USE_ODE)
    find_path(GX_ODE_INCLUDE_DIR ode/ode.h)
    find_library(GX_ODE_LIBRARY ode)
    if(GX_ODE_INCLUDE_DIR AND GX_ODE_LIBRARY)
        add_definitions(-DGX_USE_ODE)
        message(STATUS "ODE: found (${GX_ODE_LIBRARY}) — physics enabled")
    else()
        set(GX_USE_ODE OFF)
        message(STATUS "ODE: not found — physics stubs active")
    endif()
else()
    message(STATUS "ODE: disabled — physics stubs active")
endif()

#ai: opt-in AngelScript scripting shell (host + distilled core/state API).
#   OFF by default — the default Release payload and the lean gate stay
#   untouched. Its own config + gate: cmake -B build/scripting
#   -DGX_USE_ANGELSCRIPT=ON (see Makefile check-scripting).
option(GX_USE_ANGELSCRIPT "Enable the AngelScript scripting shell (opt-in)" OFF)
if(GX_USE_ANGELSCRIPT AND NOT GX_ENABLE_SCENE)
    set(GX_USE_ANGELSCRIPT OFF CACHE BOOL "Enable the AngelScript scripting shell (opt-in)" FORCE)
    message(STATUS "AngelScript: disabled (kernel-only build — scripting needs the scene module)")
endif()
#ai: GX-I273 — native-module trust policy. Default builds load modules only
#   through explicit --module/GX_MODULE paths; implicit modules/ discovery is
#   a development-profile-only opt-in and the clean public package ships no
#   module binaries.
option(GX_MODULE_AUTOLOAD "Allow implicit modules/*.so discovery (development profile only)" OFF)
if(GX_MODULE_AUTOLOAD AND NOT GX_PROFILE STREQUAL "development")
    message(FATAL_ERROR "GX_MODULE_AUTOLOAD requires -DGX_PROFILE=development")
endif()

set(GX_RHI_DEPTH_PROBE_SRC src/rhi/rhi_depth_probe.c)
#ai: GX-I204 — the screen-code presenter is optional-authoring; Core keeps
#   the shared codec and drops only the presentation mode.
set(GX_COLOR_CODE_PRESENT_SRC src/tools/color_code_present.c)
if(GX_PROFILE STREQUAL "core")
    set(GX_COLOR_CODE_PRESENT_SRC "")
endif()
if(GX_GLES)
    set(GX_RHI_DEPTH_PROBE_SRC src/rhi/rhi_depth_probe_stub.c)
endif()

set(GX_SOURCES
    src/main.c
    src/main_load.c
    src/main_loop.c
    src/main_unload.c
    src/main_update.c
    src/main_parse.c
    src/main_tests.c
    #opencode: dynamic module host (dlopen loader + hook registry)
    src/module/module.c
    src/audio.c
    src/audio/filter.c
    src/audio/filter_tests.c
    src/audio/sfx.c
    src/audio/sfx_tests.c
    src/audio/opx.c
    src/audio/opx_schema.c
    src/audio/opx_tests.c
    src/audio/pad.c
    src/audio/pad_schema.c
    src/audio/pad_tests.c
    src/audio/synth.c
    src/audio/synth_schema.c
    src/audio/synth_tests.c
    src/camera.c
    src/input.c
    src/common/heap.c
    src/common/log.c
    src/common/json_escape.c
    src/common/error.c
    src/common/debug.c
    src/common/enum.c
    src/common/alloc.c
    src/common/random.c
    src/common/profiler.c
    src/common/utils.c
    src/common/shader_compiler.c
    # [ai: idea=GX-I275] shared external-content admission helpers.
    src/common/admission.c
    src/common/path.c
    src/common/platform.c
    src/common/msg.c
    src/common/hardware.c
    src/common/hashmap.c
    src/common/pool.c
    src/common/polisher.c
    src/common/data.c
    src/common/color_code.c
    src/common/color_code_tv.c
    src/common/color_code_detect.c
    src/common/color_code_tests.c
    src/common/threading.c
    src/common/threading_tests.c
    src/common/utils/billboard.c
    src/common/utils/shader.c
    src/common/utils/pointercast.c
    src/common/marshal/json.c
    src/common/marshal/marshal.c
    src/common/marshal/schema_json.c
    src/common/marshal/json_impl.c
    src/rhi/batch.c
    src/rhi/gl_draw.c
    src/rhi/renderdoc_hook.c
    src/rhi/gl_state.c
    src/rhi/rhi_buf.c
    src/rhi/rhi_caps.c
    src/rhi/rhi_bindless.c
    #opencode: opt-in runtime render-target lifecycle tracing.
    src/rhi/rhi_buffer_audit.c
    src/rhi/rhi_debug.c
    src/rhi/rhi_event_log.c
    src/rhi/rhi_fbo.c
    src/rhi/rhi_matrix.c
    src/rhi/rhi_query.c
    src/rhi/rhi_state.c
    src/rhi/rhi_tex.c
    #ai: opt-in depth storage precision diagnostics, compiled out of lean Release.
    ${GX_RHI_DEPTH_PROBE_SRC}
    src/rhi/rhi_validate.c
    src/rhi/rhi_mesh.c
    src/game/ephemeris.c
    src/backend/raylib/raylib_wrappers.c
    src/backend/raylib/raylib_wrappers_texture.c
    src/backend/raylib/raylib_wrappers_model.c
    src/backend/raylib/raylib_wrappers_load.c
    src/backend/raylib/raylib_wrappers_control.c
    src/backend/raylib/raylib_wrappers_query.c
    src/wrappers/camera.c
    src/wrappers/drawing.c
    src/wrappers/model.c
    src/wrappers/shader.c
    src/wrappers/texture.c
    src/wrappers/wrappers.c
    src/wrappers/convert.c
    src/wrappers/color.c
    src/wrappers/image.c
    src/wrappers/file.c
    src/wrappers/collision.c
    src/wrappers/physics.c

    #ai: physics module — shared simulation world (fixed-step accumulator)
    src/physics/physics.c
    src/physics/physics_tests.c
    src/physics/ragdoll.c
    #ai: element table + EM applier (charged-body fields) + thermal applier
    src/physics/elements.c
    src/physics/em.c
    src/physics/relativity.c
    src/physics/thermal.c
    src/physics/fluid.c

    src/wrappers/wrappers_gl.c
    src/wrappers/input.c
    src/wrappers/audio.c
    src/wrappers/window.c
    src/wrappers/misc.c
    src/wrappers/text.c
    src/wrappers/shape.c
    src/gui/enum.c
    src/gui/utils.c
    src/gui/canvas.c
    src/gui/builder.c
    src/gui/gui.c
    src/gui/respond.c
    src/gui/make.c
    src/gui/update.c
    src/gui/schema.c
    src/gui/builder_widgets.c
    src/gui/widgetsdf.c
    src/gui/css.c
    src/gui/markup.c
    #opencode: v0.4.0 — gX Tools suite: vendored Dear ImGui runtime (imgui
    #   core + rlImGui raylib backend). Tools = in-engine editors whose chrome
    #   does NOT depend on the gX GUI itself (breaks the gui-creates-gui loop).
    src/tools/imgui/imgui.cpp
    src/tools/imgui/imgui_draw.cpp
    src/tools/imgui/imgui_tables.cpp
    src/tools/imgui/imgui_widgets.cpp
    src/tools/imgui/rlImGui.cpp
    src/tools/imgui/imgui_gx.cpp
    src/tools/imgui/imgui_property.cpp
    src/tools/editor/editor.cpp
    src/tools/editor/editor_closeguard.c
    src/tools/editor/editor_commands.c
    src/tools/editor/editor_documents.c
    src/tools/editor/editor_input.c
    src/tools/editor/editor_modal.c
    src/tools/editor/editor_notify.c
    src/tools/editor/editor_panels.c
    src/tools/editor/editor_picker.cpp
    src/tools/editor/editor_palette.cpp
    src/tools/tools_ui.cpp
    src/tools/theme/theme_editor.cpp
    src/tools/gfx/gfx_editor.cpp
    #ai: GX-I194 — UI level/domain gate split out of gfx_editor.cpp.
    src/tools/gfx/gfx_editor_ui.cpp
    #ai: GX-I194 — F1 guide + shortcut footer overlays split out.
    src/tools/gfx/gfx_editor_overlay.cpp
    #ai: GX-I194 — raymarch authoring panel split out.
    src/tools/gfx/raymarch_panel.cpp
    #ai: GX-I194 — Render lab split out.
    src/tools/gfx/render_panel.cpp
    #ai: GX-I194 — FX lab split out.
    src/tools/gfx/fx_panel.cpp
    #ai: GX-I194 — Lights lab split out.
    src/tools/gfx/lights_panel.cpp
    #ai: GX-I194 — Debug lab split out.
    src/tools/gfx/debug_panel.cpp
    #ai: GX-I194 — model animation panel split out.
    src/tools/gfx/animation_panel.cpp
    #ai: GX-I194 — model motion-path panel split out.
    src/tools/gfx/model_orbit_panel.cpp
    #ai: GX-I194 — model material/map panels split out.
    src/tools/gfx/model_material_panel.cpp
    #ai: GX-I194 — model surface/reflection panel split out.
    src/tools/gfx/model_surface_panel.cpp
    #ai: GX-I194 — model overrides panel split out.
    src/tools/gfx/model_overrides_panel.cpp
    #ai: GX-I194 — scene create panel split out.
    src/tools/gfx/scene_create_panel.cpp
    #ai: GX-I194 — decals panel split out.
    src/tools/gfx/decals_panel.cpp
    #ai: GX-I194 — prefab panel split out.
    src/tools/gfx/scene_prefabs_panel.cpp
    #ai: GX-I194 — postprocess chain panel split out.
    src/tools/gfx/pp_panel.cpp
    #ai: GX-I194 — texture/material-set panel split out.
    src/tools/gfx/texture_panel.cpp
    #ai: GX-I194 — model detail/text sections split out.
    src/tools/gfx/model_text_panel.cpp
    #ai: GX-I194 — live scene audit split out.
    src/tools/gfx/scene_audit.cpp
    #ai: GX-I194 — model selector/transform inspector split out.
    src/tools/gfx/model_inspector_panel.cpp
    #ai: GX-I194 — Reflect lab panel split out.
    src/tools/gfx/reflect_panel.cpp
    #opencode: synth wavetable authoring panel (draw/generate + .f32 fixtures).
    src/tools/synth/wavetable_editor.cpp
    #ai: playable synth instrument with LMMS key rows, tuning and patches.
    src/tools/synth/synth_lab.cpp
    #opencode: textwriter authoring panel (lines/tags/choices + preview).
    src/tools/textwriter/textwriter_editor.cpp
    #opencode: background tuning body (shared by the GFX + background editors).
    src/tools/background/bg_panel.cpp
    #opencode: standalone background editor (presets/polisher/react).
    src/tools/background/background_editor.cpp
    #opencode: sky editor (look params + ephemeris clock + presets).
    src/tools/sky/sky_editor.cpp
    #ai: physics sandbox/applier tuning panel with JSON presets.
    src/tools/physics/physics_editor.cpp
    #ai: private leaf panels keep their asset/history ownership in the editor.
    src/tools/gfx/water_panel.cpp
    src/tools/gfx/glass_panel.cpp
    src/tools/editor_host.cpp
    src/tools/tools.c
    #ai: GX-I338 — dev-only headless agent protocol query/command-file runner.
    src/tools/agent/agent_protocol.c
    #ai: standalone screen-code presentation mode.
    ${GX_COLOR_CODE_PRESENT_SRC}
    #ai: shared crosshair/tool mode (GMod-style toolgun) for editors.
    src/tools/toolgun.c
    src/gui/style.c
    src/gui/transition.c
    src/gui/colorpicker.c
    src/gui/element/element.c
    src/gui/element/animation.c
    src/gui/element/attribute.c
    src/gui/element/color.c
    src/gui/element/data.c
    src/gui/element/layout.c
    src/gui/element/make.c
    src/gui/element/model.c
    src/gui/element/shader.c
    src/gui/element/shape.c
    src/gui/element/sound.c
    src/gui/element/text.c
    src/gui/element/textinput.c
    src/gui/element/texture.c
    src/gui/element/timer.c
    src/gui/templates/template_registry.c
    src/gui/templates/element.c
    src/gui/templates/element_template_registry.c
    src/ui/layout_debug.c
    src/gui/templates/templates.c
    src/gui/templates/settings.c
    src/gui/templates/titlegx.c
    src/gui/templates/guitester.c
    src/gui/templates/guieditor.c
    src/gui/templates/themlab.c
    src/gui/templates/materialslab.c
    src/gui/templates/shaderlab.c
    src/gui/templates/lab_common.c
    src/gui/binding.c
    #ai: gX-240 cartridge save states (cartridge/video/camera JSON) and playback clock.
    src/gui/console_state.c
    src/gui/console_playback.c

    # Resource manager (kernel: always on)
    src/resource/rmheap.c
    src/resource/resource.c
    src/game/game.c
    src/settings.c
    src/resource/loaddefaults.c

    # gxmath — pure math library (no external dependencies)
    src/gxmath/calculus.c
    src/gxmath/color.c
    src/gxmath/convert.c
    src/gxmath/easing.c
    src/gxmath/fourier.c
    src/gxmath/gxmath.c
    src/gxmath/gxmath_tests.c
    src/tools/toolgun_tests.c
    src/gxmath/matrix.c
    src/gxmath/physics.c
    src/gxmath/quaternion.c
    src/gxmath/random.c
    src/gxmath/scalar.c
    src/gxmath/sdf.c
    src/gxmath/vector2.c
    src/gxmath/vector3.c
    src/gxmath/vector4.c
    src/gxmath/vectormath.s
)

#ai: GX-I171 — the GLES profile carries a generated core loader instead of
#   raylib's desktop glad.
if(GX_GLES)
    list(APPEND GX_SOURCES external/glad_gles32/src/gles2.c)
endif()

#opencode: kernel cluster sources — renderer/scene compile only in
#   full builds (GX_ENABLE_RENDERER=ON, the default). Kernel-only builds
#   drop the cluster atomically; call sites are #if-guarded.
#   NOTE: game/ (ephemeris math + shim, dependency-free like gxmath)
#   stays always-on; gX_ENABLE_GAME keeps its config.h default (0) in
#   both configs and gates only the absent game-content headers.
if(GX_ENABLE_RENDERER)
    set(GX_SOURCES ${GX_SOURCES}
        src/scene/scene.c
        src/scene/battle.c
        src/scene/battle_ai.c
        src/scene/battle_actions.c
        src/scene/battle_logic.c
        src/scene/battle_runtime.c
        src/scene/battle_tests.c
        src/scene/title.c
        #ai: physics sandbox scene — props in the shared physics world
        src/scene/physics.c
        src/scene/physics_tests.c
        #opencode: synth visualizer scene — playable keyboard + visualizer composite
        src/scene/synthvis.c
        src/scene/synthvis_tests.c
        #opencode: the synthvis keyboard template reads scene.synthvis — keep it
        #   in the renderer/scene cluster (kernel builds have no scene).
        src/gui/templates/synthvis.c
        src/renderer/renderer.c
        src/renderer/renderer_tests.c
        src/renderer/compositor.c
        src/renderer/analog.c
        src/renderer/analog/analog_shader.c
        src/renderer/analog/ntsc_pal.c
        src/renderer/analog/row_fft.c
        src/renderer/analog/vhs/vhs.c
        src/external/crt_core.c
        src/external/crt_ntsc.c
        src/renderer/clock.c
        src/renderer/fractal.c
        src/renderer/fractal/fractal_preset.c
        src/renderer/sky.c
        src/renderer/sky_preset.c
        src/renderer/teletext.c
        src/renderer/water.c
        src/renderer/wireframe.c
        src/renderer/generate.c
        src/renderer/gfx.c
        src/renderer/cubemap.c
        src/renderer/oscillo.c
        src/renderer/lissajous.c
        src/renderer/spectrum.c
        src/renderer/ws2d.c
        src/renderer/gfx/bloom.c
        src/renderer/gfx/camera.c
        src/renderer/gfx/decal.c
        src/renderer/gfx/dof.c
        src/renderer/gfx/draw.c
        src/renderer/gfx/fog_volume.c
        src/renderer/gfx/clusters.c
        src/renderer/gfx/features.c
        src/renderer/gfx/contact.c
        src/renderer/gfx/fullscreen_pass.c
        src/renderer/gfx/gfx_pipeline.c
        #ai: explicit --gfx-profile owns frame-matched query/file lifetime.
        src/renderer/gfx/profile.c
        src/renderer/gfx/showcase.c
        src/renderer/gfx/gfx_render.c
        src/renderer/gfx/glb_loader.c
        src/renderer/gfx/glb_writer.c
        src/renderer/gfx/gl_level.c
        src/renderer/gfx/godray.c
        src/renderer/gfx/rt_helpers.c
        src/renderer/gfx/terrain.c
        src/renderer/gfx/lensflare.c
        #ai: aperture diffraction post pass
        src/renderer/gfx/diffraction.c
        src/renderer/gfx/layout.c
        src/renderer/gfx/light.c
        src/renderer/gfx/load.c
        src/renderer/gfx/model.c
        src/renderer/gfx/motion_path.c
        src/renderer/gfx/animation.c
        src/renderer/gfx/motionblur.c
        src/renderer/gfx/particle.c
        src/renderer/gfx/splat.c
        src/renderer/gfx/mirror.c
        src/renderer/gfx/weather.c
        src/renderer/gfx/oracle_gpu.c
        src/renderer/gfx/scene.c
        src/renderer/gfx/schema.c
        src/renderer/gfx/shader.c
        src/renderer/gfx/sun_uv.c
        src/renderer/gfx/taa.c
        src/renderer/gfx/temporal_history.c
        src/renderer/gfx/texture.c
        src/renderer/gfx/update.c
        src/renderer/gfx/velocity.c
        src/renderer/gfx/view_effect.c
        src/renderer/gfx/viewport_grid.c
        src/renderer/background.c
        src/renderer/background/param.c
        src/renderer/param_json.c
        src/renderer/background/schema.c
        src/renderer/background/imgpro.c
        src/renderer/background/transition.c
        src/renderer/background/tests.c
        #opencode: sky preset tests — headless pins (test-only code)
        src/renderer/sky_tests.c
        src/renderer/background/polisher.c
        src/renderer/postprocess.c
        src/renderer/postprocess/shader.c
        src/renderer/postprocess/schema.c
        src/renderer/raymarch.c
        src/renderer/raymarch/schema.c
        src/renderer/raymarch/schema2.c
        src/renderer/raymarch/tests.c
        src/renderer/postprocess/tests.c
        src/renderer/textwriter.c
        #opencode: textwriter parser tests — headless pins (test-only code)
        src/renderer/textwriter_tests.c
    )
endif()

#ai: engine-core archive boundary (docs/engine_library.md). The archive holds
#   the reusable engine sources; the executable keeps main/lifecycle, demo
#   scenes and authoring tools. This is a build boundary only: the engine still
#   owns the global maindata contract, so a game frontend must supply its host
#   state before linking the archive.
set(GX_APP_SOURCES ${GX_SOURCES})
list(FILTER GX_APP_SOURCES INCLUDE REGEX "^src/(main|tools|scene)")
set(GX_CORE_SOURCES ${GX_SOURCES})
list(FILTER GX_CORE_SOURCES EXCLUDE REGEX "^src/(main|tools|scene)")
add_library(gx_engine_core STATIC ${GX_CORE_SOURCES})

#ai: AngelScript scripting shell — built as the gx_shell dynamic module
#   (docs/dynamic_modules.md): the default exe stays lean; the shell links
#   against the exe's curated exports at dlopen (Route A). The SDK is the
#   vendored source subset in external/angelscript, compiled in-tree (the
#   upstream base source list; per-architecture files are preprocessor-guarded).
if(GX_USE_ANGELSCRIPT)
    set(GX_AS_DIR ${CMAKE_CURRENT_SOURCE_DIR}/external/angelscript)
    set(GX_AS_SOURCES
        ${GX_AS_DIR}/source/as_atomic.cpp
        ${GX_AS_DIR}/source/as_builder.cpp
        ${GX_AS_DIR}/source/as_bytecode.cpp
        ${GX_AS_DIR}/source/as_callfunc.cpp
        ${GX_AS_DIR}/source/as_callfunc_mips.cpp
        ${GX_AS_DIR}/source/as_callfunc_x86.cpp
        ${GX_AS_DIR}/source/as_callfunc_x64_gcc.cpp
        ${GX_AS_DIR}/source/as_callfunc_x64_msvc.cpp
        ${GX_AS_DIR}/source/as_callfunc_x64_mingw.cpp
        ${GX_AS_DIR}/source/as_compiler.cpp
        ${GX_AS_DIR}/source/as_configgroup.cpp
        ${GX_AS_DIR}/source/as_context.cpp
        ${GX_AS_DIR}/source/as_datatype.cpp
        ${GX_AS_DIR}/source/as_gc.cpp
        ${GX_AS_DIR}/source/as_generic.cpp
        ${GX_AS_DIR}/source/as_globalproperty.cpp
        ${GX_AS_DIR}/source/as_memory.cpp
        ${GX_AS_DIR}/source/as_module.cpp
        ${GX_AS_DIR}/source/as_objecttype.cpp
        ${GX_AS_DIR}/source/as_outputbuffer.cpp
        ${GX_AS_DIR}/source/as_parser.cpp
        ${GX_AS_DIR}/source/as_restore.cpp
        ${GX_AS_DIR}/source/as_scriptcode.cpp
        ${GX_AS_DIR}/source/as_scriptengine.cpp
        ${GX_AS_DIR}/source/as_scriptfunction.cpp
        ${GX_AS_DIR}/source/as_scriptnode.cpp
        ${GX_AS_DIR}/source/as_scriptobject.cpp
        ${GX_AS_DIR}/source/as_string.cpp
        ${GX_AS_DIR}/source/as_string_util.cpp
        ${GX_AS_DIR}/source/as_thread.cpp
        ${GX_AS_DIR}/source/as_tokenizer.cpp
        ${GX_AS_DIR}/source/as_typeinfo.cpp
        ${GX_AS_DIR}/source/as_variablescope.cpp
        ${GX_AS_DIR}/add_on/scriptstdstring/scriptstdstring.cpp
        ${GX_AS_DIR}/add_on/scriptstdstring/scriptstdstring_utils.cpp
        ${GX_AS_DIR}/add_on/scriptarray/scriptarray.cpp
    )
    add_library(gx_shell SHARED
        ${GX_AS_SOURCES}
        src/module/gx_shell.c
        src/scripting.cpp
        src/scripting/provider.cpp
        src/scripting/script.cpp
        src/scripting/hooks.cpp
        src/scripting/api_core.cpp
        src/scripting/api_state.cpp
        #ai: debugger panel — chrome over the scripting debug API (tools/ImGui).
        src/tools/script/script_panel.cpp
        #opencode: camera rail editor — module-side panel over the shell rail
        #   (docs/editors.md placement: the rail is shell-owned).
        src/tools/tour/rail_editor.cpp
        #ai: console front-end — core + one-liner bridge + ImGui panel.
        src/console/console.c
        src/console/console_exec.cpp
        src/console/console_panel.cpp
        #ai: tour APIs — all landed (camera/gfx/audio/background/synth/
        #   opx/pad/textwriter/overlay/raymarch/pp); gX-native remakes of the
        #   reel surface.
        src/scripting/tour/tour_camera.cpp
        src/scripting/tour/tour_gfx.cpp
        src/scripting/tour/tour_audio.cpp
        src/scripting/tour/tour_background.cpp
        src/scripting/tour/tour_synth.cpp
        src/scripting/tour/tour_opx.cpp
        src/scripting/tour/tour_pad.cpp
        src/scripting/tour/tour_textwriter.cpp
        src/scripting/tour/tour_overlay.cpp
        src/scripting/tour/tour_raymarch.cpp
        src/scripting/tour/tour_pp.cpp
    )
    set_target_properties(gx_shell PROPERTIES
        POSITION_INDEPENDENT_CODE ON
        PREFIX ""
        LIBRARY_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
    target_compile_definitions(gx_shell PRIVATE GX_USE_ANGELSCRIPT)
    target_include_directories(gx_shell PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/src
        ${GX_AS_DIR}/include
        ${GX_AS_DIR}/source
        ${GX_AS_DIR}/add_on
        ${CMAKE_CURRENT_SOURCE_DIR}/external/raylib/src
        ${CMAKE_CURRENT_SOURCE_DIR}/external/raylib/src/external
        ${CMAKE_CURRENT_SOURCE_DIR}/external)
    #opencode: modules resolve engine symbols from the exe at dlopen
    #   (Route A) — no engine link, only libc/libm/libstdc++.
    if(WIN32)
        #ai: PE needs the exe import library; the exe exports the module ABI.
        add_dependencies(gx_shell ${PROJECT_NAME})
        set_target_properties(gx_shell PROPERTIES
            RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
        target_link_directories(gx_shell PRIVATE ${CMAKE_BINARY_DIR})
        target_link_libraries(gx_shell Threads::Threads ${GX_MODULE_IMPORT_LIB})
    else()
        target_link_libraries(gx_shell m Threads::Threads)
    endif()

    #ai: the vendored AngelScript SDK is third-party source — keep gX's
    #   warning budget clean by compiling it without project warnings.
    if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
        set_source_files_properties(${GX_AS_SOURCES} PROPERTIES COMPILE_OPTIONS "-w")
    endif()

    message(STATUS "AngelScript: gx_shell module enabled (${GX_AS_DIR})")
endif()

#ai: devcube lab module — the engine avatar. Output stays under build/labs so
#   the host never auto-loads it; --module/GX_MODULE opt in explicitly.
#ai: Windows modules link the exe's import library (the exe exports the
#   module-facing symbol set); Linux keeps the unresolved-symbol/dlopen model.
if(GX_ENABLE_RENDERER)
    add_library(gx_devcube SHARED src/module/devcube.c)
    set_target_properties(gx_devcube PROPERTIES
        POSITION_INDEPENDENT_CODE ON
        PREFIX ""
        LIBRARY_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/labs)
    target_include_directories(gx_devcube PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/src)
    if(WIN32)
        add_dependencies(gx_devcube ${PROJECT_NAME})
        #ai: PE resolves the exe import by name, so the DLL lives next to it;
        #   it is still opt-in (`--module`), never auto-loaded.
        set_target_properties(gx_devcube PROPERTIES
            RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
        #ai: link the exe's import library after the object. CMake resolves the
        #   name to -lgX_build, so point the linker at the build directory.
        target_link_directories(gx_devcube PRIVATE ${CMAKE_BINARY_DIR})
        target_link_libraries(gx_devcube ${GX_MODULE_IMPORT_LIB})
    else()
        target_link_libraries(gx_devcube m)
    endif()
endif()

add_executable(${PROJECT_NAME} ${GX_APP_SOURCES})
target_link_libraries(${PROJECT_NAME} gx_engine_core)

#ai: compiler capability flags apply to gX targets only; vendored code keeps
#   its own warning budget. Generator expressions select the C/C++ list.
foreach(gx_target ITEMS ${PROJECT_NAME} gx_engine_core gx_shell gx_devcube)
    if(TARGET ${gx_target})
        target_compile_options(${gx_target} PRIVATE
            $<$<COMPILE_LANGUAGE:C>:${GX_FEATURE_FLAGS_C}>
            $<$<COMPILE_LANGUAGE:CXX>:${GX_FEATURE_FLAGS_CXX}>)
        if(GX_SANITIZE)
            target_compile_options(${gx_target} PRIVATE
                -fsanitize=address,undefined -fno-sanitize-recover=all
                -fno-omit-frame-pointer -g)
            if(CMAKE_VERSION VERSION_GREATER_EQUAL 3.13)
                target_link_options(${gx_target} PRIVATE -fsanitize=address,undefined)
            else()
                set_property(TARGET ${gx_target} APPEND_STRING PROPERTY
                    LINK_FLAGS " -fsanitize=address,undefined")
            endif()
        endif()
        if(GX_TSAN)
            target_compile_options(${gx_target} PRIVATE
                -fsanitize=thread -fno-omit-frame-pointer -g)
            if(CMAKE_VERSION VERSION_GREATER_EQUAL 3.13)
                target_link_options(${gx_target} PRIVATE -fsanitize=thread)
            else()
                set_property(TARGET ${gx_target} APPEND_STRING PROPERTY
                    LINK_FLAGS " -fsanitize=thread")
            endif()
        endif()
        if(GX_COVERAGE)
            target_compile_options(${gx_target} PRIVATE --coverage -g)
            if(CMAKE_VERSION VERSION_GREATER_EQUAL 3.13)
                target_link_options(${gx_target} PRIVATE --coverage)
            else()
                set_property(TARGET ${gx_target} APPEND_STRING PROPERTY
                    LINK_FLAGS " --coverage")
            endif()
        endif()
        if(GX_HARDEN)
            if(GX_HAVE_STACK_PROTECTOR)
                target_compile_options(${gx_target} PRIVATE
                    -fstack-protector-strong)
            endif()
            if(GX_HAVE_STACK_CLASH)
                target_compile_options(${gx_target} PRIVATE
                    -fstack-clash-protection)
            endif()
            if(GX_HAVE_CF_PROTECTION)
                target_compile_options(${gx_target} PRIVATE
                    -fcf-protection=full)
            endif()
            if(GX_HAVE_FORMAT_SECURITY)
                target_compile_options(${gx_target} PRIVATE
                    -Wformat -Wformat-security -Werror=format-security)
            endif()
            # FORTIFY only has an effect with optimization; keep Debug clean.
            if(UNIX AND NOT APPLE
               AND CMAKE_BUILD_TYPE MATCHES "Release|RelWithDebInfo|MinSizeRel")
                target_compile_options(${gx_target} PRIVATE
                    -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=2)
            endif()
            if(UNIX AND NOT APPLE
               AND (gx_target STREQUAL PROJECT_NAME
                    OR gx_target STREQUAL gx_engine_core))
                target_compile_options(${gx_target} PRIVATE -fPIE)
            endif()
            if(gx_target STREQUAL PROJECT_NAME)
                if(CMAKE_VERSION VERSION_GREATER_EQUAL 3.13)
                    if(UNIX AND NOT APPLE)
                        target_link_options(${gx_target} PRIVATE
                            -pie -Wl,-z,relro,-z,now -Wl,-z,noexecstack
                            -Wl,-z,separate-code)
                    elseif(WIN32)
                        target_link_options(${gx_target} PRIVATE
                            -Wl,--dynamicbase,--nxcompat,--high-entropy-va)
                    endif()
                else()
                    if(UNIX AND NOT APPLE)
                        set_property(TARGET ${gx_target} APPEND_STRING PROPERTY
                            LINK_FLAGS " -pie -Wl,-z,relro,-z,now -Wl,-z,noexecstack -Wl,-z,separate-code")
                    elseif(WIN32)
                        set_property(TARGET ${gx_target} APPEND_STRING PROPERTY
                            LINK_FLAGS " -Wl,--dynamicbase,--nxcompat,--high-entropy-va")
                    endif()
                endif()
            endif()
        endif()
    endif()
endforeach()

#ai: the Win32 exe link writes the module import library; declare the output
#   so Ninja can order the module link after it.
if(WIN32)
    add_custom_command(OUTPUT ${GX_MODULE_IMPORT_LIB}
        COMMAND ${CMAKE_COMMAND} -E true
        DEPENDS ${PROJECT_NAME}
        COMMENT "Recording the gX module import library")
endif()


#ai: embed a best-effort source revision for offline bug reports. The custom
#   target runs every build but rewrites the header only when the revision or
#   dirty state changes, so incremental builds stay cheap.
set(GX_BUILD_INFO_DIR ${CMAKE_CURRENT_BINARY_DIR}/generated)
file(MAKE_DIRECTORY ${GX_BUILD_INFO_DIR})
add_custom_target(gx_build_info ALL
    COMMAND ${CMAKE_COMMAND}
        -DGX_SOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}
        -DGX_PROFILE=${GX_PROFILE}
        -DGX_OUTPUT=${GX_BUILD_INFO_DIR}/gx_build_info.h
        -P ${CMAKE_CURRENT_SOURCE_DIR}/cmake/GenerateBuildInfo.cmake
    COMMENT "Recording gX source revision"
    VERBATIM)
add_dependencies(${PROJECT_NAME} gx_build_info)
#ai: the engine-core archive includes the same generated revision/date header.
add_dependencies(gx_engine_core gx_build_info)

#opencode: the exe exports the curated module-facing symbol set (Route A); the
#   list is generated from the module undefined symbols (make module-exports)
#   and is the ABI — append-only within GX_MODULE_ABI_VERSION. Applies to the
#   default profile too: devcube is a lab module loaded without the shell.
if(EXISTS ${CMAKE_CURRENT_SOURCE_DIR}/modules/module_exports.txt
   AND UNIX AND NOT APPLE)
    target_link_options(${PROJECT_NAME} PRIVATE
        "LINKER:--dynamic-list=${CMAKE_CURRENT_SOURCE_DIR}/modules/module_exports.txt")
    set_property(TARGET ${PROJECT_NAME} APPEND PROPERTY
        LINK_DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/modules/module_exports.txt)
else()
    message(WARNING "modules/module_exports.txt missing — build the module-less exe only, or run 'make module-exports'")
endif()

#ai: party simulation, CPU raymarch, authoring, schema and shader parsing favor size;
# shader tracing stays on the GPU and the main GFX renderer remains O3.
if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
    # [ai: idea=GX-I268] Release size tiers come from the probed C/C++ flags.
    if(GX_RELEASE_OS_OPTION)
    set_source_files_properties(
        src/scene/battle_runtime.c src/gui/style.c
        src/tools/gfx/gfx_editor.cpp src/tools/gfx/gfx_editor_ui.cpp
        src/tools/gfx/gfx_editor_overlay.cpp src/tools/gfx/raymarch_panel.cpp
        src/tools/gfx/render_panel.cpp src/tools/gfx/fx_panel.cpp
        src/tools/gfx/lights_panel.cpp src/tools/gfx/debug_panel.cpp
        src/tools/gfx/animation_panel.cpp src/tools/gfx/model_orbit_panel.cpp
        src/tools/gfx/model_material_panel.cpp
        src/tools/gfx/model_surface_panel.cpp
        src/tools/gfx/model_overrides_panel.cpp
        src/tools/gfx/scene_create_panel.cpp src/tools/gfx/decals_panel.cpp
        src/tools/gfx/scene_prefabs_panel.cpp src/tools/gfx/pp_panel.cpp
        src/tools/gfx/texture_panel.cpp src/tools/gfx/model_text_panel.cpp
        src/tools/gfx/scene_audit.cpp src/tools/gfx/model_inspector_panel.cpp
        src/tools/gfx/reflect_panel.cpp
        # [ai: idea=GX-I264] logging is diagnostic infrastructure; size-favor
        #   Release payload alongside the profiler.
        src/common/log.c
        src/common/json_escape.c
        src/common/profiler.c
        #ai: GX-I189 — shared path/platform/message helpers are utility paths;
        #   Release favors size for them alongside diagnostics.
        src/common/path.c src/common/platform.c src/common/admission.c src/common/msg.c
        #ai: GX-I189 — enum string tables/name lookup are cold UI/log helpers.
        src/common/enum.c
        #ai: GX-I189 — CSS parsing/reload runs on stylesheet changes, not per
        #   frame; keep the runtime style/canvas path at O3.
        src/gui/css.c
        src/common/shader_compiler.c
        #ai: GX-I189 — screen-code codec is a dedicated presentation route,
        #   not the normal frame path; size-favor its transfer/math tables.
        src/common/color_code.c
        src/tools/gfx/water_panel.cpp src/tools/gfx/glass_panel.cpp
        #ai: vendored Dear ImGui is tool-UI only (editor panels and tool
        #   chrome, never the game render loop); the GX-I017 headroom pass
        #   measured Release -Os saving 278,144 B payload without changing
        #   tool capabilities. Keep the font-awesome opt-out below.
        src/tools/imgui/imgui.cpp src/tools/imgui/imgui_draw.cpp
        src/tools/imgui/imgui_tables.cpp src/tools/imgui/imgui_widgets.cpp
        src/tools/imgui/rlImGui.cpp src/tools/imgui/imgui_gx.cpp
        src/tools/imgui/imgui_property.cpp
        #ai: GUI/theme editors are pointer-driven tool UIs; Release favors
        #   size for the same reason as gfx_editor.cpp.
        src/tools/editor/editor.cpp src/tools/editor/editor_picker.cpp
        src/tools/editor/editor_palette.cpp src/tools/tools_ui.cpp
        src/tools/theme/theme_editor.cpp
        #ai: CLI parsing runs once at startup, never on the frame path.
        src/main_parse.c
        #ai: GX-I189 — settings schema registration and persistence dominate
        #   this TU and are cold; the small per-frame update hooks join the
        #   Release size tier with it (8.4 KiB reclaimed).
        src/settings.c
        src/renderer/gfx/schema.c
        #[ai: idea=GX-I246, reason="cold GLB export is Release authoring I/O"]
        src/renderer/gfx/glb_writer.c
        #ai: GX-I189 — background/postprocess preset schemas are file-I/O cold.
        src/renderer/background/schema.c src/renderer/postprocess/schema.c
        #ai: physics demo cold paths — sandbox/ragdoll/EM/element code is not
        #   frame-critical math (the shared world module in src/physics/physics.c
        #   stays O3); this keeps the Release lean gate honest.
        src/scene/physics.c src/physics/ragdoll.c src/physics/em.c
        src/physics/relativity.c
        src/physics/elements.c src/physics/thermal.c src/physics/fluid.c
        #ai: battle presentation is a self-contained demo scene whose CPU
        #   runtime (battle_runtime.c above) is already size-favored; its HUD
        #   is 2D rects/text, so -Os costs no meaningful frame time.
        src/scene/battle.c
        #ai: cold UI/dispatch — the title menu builds per view change (not per
        #   frame), the scene dispatcher is a few branch flags, GUI event
        #   callbacks fire on input, the title scene is a fixed menu backdrop,
        #   the settings screen is a form rebuild, and the GUI-editor screen
        #   is a tool UI (like gfx_editor.cpp above); all favor size over
        #   speed.
        src/gui/templates/titlegx.c src/gui/templates/settings.c
        src/gui/templates/guieditor.c src/scene/scene.c
        src/gui/binding.c src/scene/title.c
        #ai: synth schema — note/event-rate parameter plumbing is cold; the
        #   audio engine itself uses the smaller -Oz tier below.
        src/audio/synth_schema.c
        #ai: the procedural SFX pool (wave synthesis + voice pick) only runs
        #   on impact events; size-favored along with the rest of the audio
        #   off-frame paths. The preset schemas are cold too (file IO).
        src/audio/sfx.c
        src/audio/opx_schema.c src/audio/pad_schema.c
        #ai: model loading, attribute finalization and async queue plumbing are
        #   load-time paths; the per-frame draw wrappers stay thin. Size-favor
        #   this translation unit to keep the Release lean gate honest.
        src/wrappers/model.c
        #ai: GX-I171 — RHI texture/FBO lifecycle wrappers are thin GL-call
        #   dispatchers; size-favor them so transactional allocation checks do
        #   not consume the payload reserve.
        src/rhi/rhi_tex.c src/rhi/rhi_fbo.c
        #opencode: synthvis demo scene — keyboard polling + canvas panel layout
        #   (per-key note plumbing, no frame-critical math), and its keyboard
        #   template (24 rect elements rebuilt per frame); size-favored.
        src/scene/synthvis.c src/gui/templates/synthvis.c
        #opencode: synthvis scene tests — test-only code, size-favored.
        src/scene/synthvis_tests.c
        #opencode: textwriter parser tests — test-only code, size-favored.
        src/renderer/textwriter_tests.c
        #opencode: sky preset tests — test-only code, size-favored.
        src/renderer/sky_tests.c
        #opencode: dynamic module host — a few pointer checks + registration
        #   lookups per frame, off the frame-critical path; -Oz keeps the
        #   default profile's module capability cheap.
        src/module/module.c
        #ai: GX-I337 — cold GUI serialization schema, markup builder and
        #   template/lab registry paths; not part of per-frame draw loops.
        src/gui/schema.c src/gui/markup.c
        src/gui/templates/templates.c src/gui/templates/themlab.c
        src/gui/templates/element_template_registry.c
        #ai: GX-I337 — Editor host commands and shared tools runtime are
        #   tool-UI/event paths; remaining non-input editor helpers join
        #   editor.cpp in the Release size tier.
        src/tools/editor_host.cpp src/tools/tools.c
        src/tools/editor/editor_commands.c src/tools/editor/editor_documents.c
        src/tools/editor/editor_modal.c src/tools/editor/editor_notify.c
        src/tools/editor/editor_panels.c src/tools/editor/editor_closeguard.c
        #ai: GX-I337 — battle demo helper paths match the size-favored
        #   battle.c/battle_runtime.c tier.
        src/scene/battle_ai.c src/scene/battle_actions.c src/scene/battle_logic.c
        PROPERTIES
        COMPILE_OPTIONS "${GX_RELEASE_OS_OPTION}")
    endif()

    #ai: the physics demo cold paths go further (-Oz): the sandbox scene plus
    #   ragdoll/EM/elements/thermal/fluid are all off the frame-critical path
    #   (the shared world module stays O3) and the lean gate is payload-bound;
    #   the fluid/water slice needed the extra size tier rather than a budget
    #   bump. Codegen size only — no behavior change.
    if(GX_RELEASE_TINY_OPTION)
    set_source_files_properties(
        src/scene/physics.c src/physics/ragdoll.c src/physics/em.c
        src/physics/relativity.c
        src/physics/elements.c src/physics/thermal.c src/physics/fluid.c
        #ai: the SI physics math (Coulomb/Lorentz/dipoles/Planck) is applier
        #   cold path too — only the sim hook calls it, never per-frame
        #   render code — so it joins the size tier.
        src/gxmath/physics.c
        #opencode: the synthvis demo scene is also off the frame-critical path
        #   (key polling + panel layout); the lean gate is payload-bound, so it
        #   joins the extra size tier rather than a budget bump.
        src/scene/synthvis.c src/gui/templates/synthvis.c
        #opencode: the wavetable editor is a tool UI (pointer-driven, opens on
        #   demand) — it takes the extra size tier like the physics cold set.
        src/tools/synth/wavetable_editor.cpp
        #ai: the synth lab is the same class of tool UI.
        src/tools/synth/synth_lab.cpp
        #opencode: the textwriter editor is the same class of tool UI.
        src/tools/textwriter/textwriter_editor.cpp
        #ai: the physics editor is the same class of tool UI.
        src/tools/physics/physics_editor.cpp
        #opencode: the shared background tuning body is the same class of UI.
        src/tools/background/bg_panel.cpp
        #opencode: the standalone background editor is the same class of UI.
        src/tools/background/background_editor.cpp
        #opencode: the sky editor is the same class of UI.
        src/tools/sky/sky_editor.cpp
        #ai: the raymarch host is a cold authoring/upload path (the shader
        #   does the tracing); -Oz funds the camera preset contract without
        #   dropping authored data in Release.
        src/renderer/raymarch.c src/renderer/raymarch/schema2.c
        #ai: JSON parse/serialize and the schema bridge are file-I/O cold
        #   paths; -Oz keeps the finite-save guards inside the payload cap.
        src/common/marshal/json_impl.c src/common/marshal/schema_json.c
        #ai: the synth render loop only runs while a note sounds and is not
        #   render-frame critical; the extra size tier pays for the race-free
        #   scope publication without a budget bump.
        src/audio/synth.c
        PROPERTIES COMPILE_OPTIONS "${GX_RELEASE_TINY_OPTION}")
    endif()
endif()
#opencode: Debug builds export symbols so crash traces name functions.
if(UNIX AND NOT APPLE)
    target_link_options(${PROJECT_NAME} PRIVATE $<$<CONFIG:Debug>:-rdynamic>)
endif()

#opencode: v0.4.0 — vendored rlImGui: skip the FontAwesome icon font (not
#   used by the tools; avoids shipping the icon glyph header + font data)
set_source_files_properties(src/tools/imgui/rlImGui.cpp PROPERTIES COMPILE_DEFINITIONS NO_FONT_AWESOME)

if(NOT WIN32)
    target_link_libraries(${PROJECT_NAME} m)
endif()

#ai: ODE link/include for the physics wrapper (see the GX_USE_ODE option).
if(GX_USE_ODE)
    target_include_directories(${PROJECT_NAME} PRIVATE ${GX_ODE_INCLUDE_DIR})
    target_link_libraries(${PROJECT_NAME} ${GX_ODE_LIBRARY})
endif()

# Define raylib backend (also keeps GAME_BACKEND_GX active to block gameX infra)
add_definitions(-DGAME_BACKEND_RAYLIB -DGAME_BACKEND_GX)
#opencode: enable gX's GPU-skinning plumbing (bone attribute upload/binding and
#   the per-model bone matrix upload in the raylib backend).
add_definitions(-DGX_GPU_SKINNING=1)
#opencode: release-lean — unit tests and harness-only code are development
#   features (make check runs them on the Debug build); tagging Release keeps
#   them out of the shipped payload.
if(CMAKE_BUILD_TYPE MATCHES "Release")
    add_definitions(-DGX_LEAN_RELEASE=1)
endif()
#ai: GX-I204 — the profile is a build identity for every configuration; the
#   Core guard uses GX_PROFILE_CORE once the capability pilot lands.
target_compile_definitions(${PROJECT_NAME} PRIVATE
    "GX_PROFILE=\"${GX_PROFILE}\"")
if(GX_PROFILE STREQUAL "core")
    target_compile_definitions(${PROJECT_NAME} PRIVATE GX_PROFILE_CORE=1)
endif()

# raylib: build from bundled submodule (external/raylib)
set(GX_RAYLIB_DIR ${CMAKE_CURRENT_SOURCE_DIR}/external/raylib)
add_subdirectory(${GX_RAYLIB_DIR} raylib_build EXCLUDE_FROM_ALL)
#opencode: raylib's UploadMesh gates the boneIds/boneWeights VBO upload on
#   SUPPORT_GPU_SKINNING (config.h default 0); without it skinned meshes have
#   no bone buffers and the skinned shaders read the generic defaults.
target_compile_definitions(raylib PRIVATE SUPPORT_GPU_SKINNING=1)
include_directories(${GX_RAYLIB_DIR}/src)
include_directories(${GX_RAYLIB_DIR}/src/external)  # for "glad.h" (RHI) + par_shapes.h
include_directories(${CMAKE_CURRENT_SOURCE_DIR}/external)  # for "raylib/src/external/par_shapes.h"
if(GX_GLES)
    target_include_directories(${PROJECT_NAME} PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/external/glad_gles32/include)
    #ai: generated ES glad must precede raylib's system GLES headers so the
    #    two type sets cannot be included in opposite orders.
    target_compile_options(${PROJECT_NAME} PRIVATE
        -D_GNU_SOURCE -include glad/gles2.h)
    find_library(GX_EGL_LIB EGL)
    find_library(GX_GLESV2_LIB GLESv2)
    if(NOT GX_EGL_LIB OR NOT GX_GLESV2_LIB)
        message(FATAL_ERROR "GX_GLES requires EGL and GLESv2")
    endif()
    target_link_libraries(${PROJECT_NAME} ${GX_EGL_LIB} ${GX_GLESV2_LIB})
endif()
target_link_libraries(${PROJECT_NAME} raylib)
target_include_directories(${PROJECT_NAME} PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/src/backend/raylib)
#ai: platform link set — X11/GLX on Linux, Win32/OpenGL on Windows, Cocoa on
#   macOS. The raylib target already carries its own window backend.
if(WIN32)
    #ai: self-contained exe — no MinGW runtime DLLs next to the build. The
    #   export-all table + import library are the module ABI (Route A on
    #   Windows; see docs/dynamic_modules.md).
    target_link_options(${PROJECT_NAME} PRIVATE -static
        -Wl,--export-all-symbols
        -Wl,--out-implib=${CMAKE_BINARY_DIR}/libgX_build.dll.a)
    #ai: GX-I338 — Windows named-pipe owner-only DACL needs advapi32.
    target_link_libraries(${PROJECT_NAME} Threads::Threads opengl32 gdi32 winmm advapi32)
elseif(APPLE)
    target_link_libraries(${PROJECT_NAME} Threads::Threads
        "-framework Cocoa" "-framework IOKit" "-framework CoreVideo"
        "-framework OpenGL")
else()
    target_link_libraries(${PROJECT_NAME} Threads::Threads
        X11 Xrandr Xinerama Xcursor Xi Xxf86vm GL dl)
endif()

target_include_directories(${PROJECT_NAME} PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/src
    ${GX_BUILD_INFO_DIR})

#ai: the archive compiles the same engine headers/definitions as the exe.
target_include_directories(gx_engine_core PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/src
    ${CMAKE_CURRENT_SOURCE_DIR}/src/backend/raylib
    ${GX_RAYLIB_DIR}/src
    ${GX_RAYLIB_DIR}/src/external
    ${CMAKE_CURRENT_SOURCE_DIR}/external
    ${GX_BUILD_INFO_DIR})
target_compile_definitions(gx_engine_core PRIVATE
    GAME_BACKEND_RAYLIB
    GAME_BACKEND_GX
    GX_GPU_SKINNING=1
    "gX_ENABLE_RENDERER=$<BOOL:${GX_ENABLE_RENDERER}>"
    "gX_ENABLE_SCENE=$<BOOL:${GX_ENABLE_SCENE}>")
if(GX_GLES)
    target_include_directories(gx_engine_core PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/external/glad_gles32/include)
    target_compile_options(gx_engine_core PRIVATE -D_GNU_SOURCE -include glad/gles2.h)
endif()
if(GX_USE_ODE)
    target_include_directories(gx_engine_core PRIVATE ${GX_ODE_INCLUDE_DIR})
    target_compile_definitions(gx_engine_core PRIVATE GX_USE_ODE)
endif()
if(CMAKE_BUILD_TYPE MATCHES "Release")
    target_compile_definitions(gx_engine_core PRIVATE GX_LEAN_RELEASE=1)
endif()
target_compile_definitions(gx_engine_core PRIVATE
    "GX_PROFILE=\"${GX_PROFILE}\"")
if(GX_PROFILE STREQUAL "core")
    target_compile_definitions(gx_engine_core PRIVATE GX_PROFILE_CORE=1)
endif()
if(GX_MODULE_AUTOLOAD)
    target_compile_definitions(${PROJECT_NAME} PRIVATE GX_MODULE_AUTOLOAD=1)
    target_compile_definitions(gx_engine_core PRIVATE GX_MODULE_AUTOLOAD=1)
endif()

#ai: scripting shell include roots — the AngelScript public header, the
#   library's internal source headers (as_config.h etc.) and the add-on
#   headers (scriptstdstring/scriptarray).
if(GX_USE_ANGELSCRIPT)
    target_include_directories(${PROJECT_NAME} PRIVATE
        ${GX_AS_DIR}/include
        ${GX_AS_DIR}/source
        ${GX_AS_DIR}/add_on)
endif()
