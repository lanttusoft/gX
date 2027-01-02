# gX — API Reference

<!-- //ai: opt-in Debug diagnostic; not an engine precision guarantee. -->
`gX_RHI_Depth_Probe` queries live depth allocations and measures isolated
format-matched raster-write, shader-sample and MSAA depth-resolve fixtures.
It is excluded from lean Release and does not alter production texture contents.

Naming conventions: `gX_Struct_SubStruct_Method()`. Structs carry
`name[128]` + `description[256]` first. No `stdbool` — use `gX_I1`.
Types: `gX_I8..gX_I64`, `gX_U8..gX_U64`, `gX_F32`, `gX_F64`.

## Definition audit

<!-- [ai: idea=GX-I269] declaration-vs-definition coverage spans executable and engine-core objects. -->
`make api-definition-check` compares the `gX_*` declarations in `src/**/*.h`
with `T`/`W` symbols in every normal-build object from both the executable
(`build/CMakeFiles/gX_build.dir`, covering lifecycle, tools and scenes) and
the reusable engine archive (`build/CMakeFiles/gx_engine_core.dir`), so
linker-dropped declarations remain visible. C++ symbols are demangled before
matching, so C++-linkage helpers such as `gX_Tools_UI_*` count as definitions.
Repeat `--objdir` to inspect another build tree. `scripts/api_definition_check.py`
holds the checked baseline of 65 known default-engine declarations with no
definition; the default check fails only on new names, while `--strict` asks
for the full known list to be clean. Module-only `gx_shell` families
(`gX_Console_*`, `gX_Script*`, `gX_Scripting_*`, `gX_Tour*`) are excluded from
the default-engine list, and `scripts/test_api_definition_check.py` is
registered in the CPU test manifest to catch coverage or parser drift. The
dated audit report is retained in the release audit record; it is not part of
this source beta.

## gxmath (pure C, no deps)

- `gX_Math_*` — constants (PI, DEG2RAD, ...), random, clamp
- `gX_Random32_*` — deterministic PCG32 stream (Seed, Next, Bounded, F32,
  Range); per-consumer streams with platform-independent sequences
- `gX_F32_Convert_*` — unit/color/coordinate/astronomy conversions plus
  sRGB↔linear (exact IEC 61966-2-1), amplitude↔dB, MIDI note↔frequency and
  Celsius↔Fahrenheit
- `gX_F32v2/v3/v4` — vector ops (Add, Sub, Scale, Dot, Cross, Normalize,
  Lerp) via vector_macros instantiations
- `gX_Matrix_*` — multiply (row-major A×B), translate/scale/rotate,
  perspective/ortho, inverse
- `gX_Quaternion_*` — ops, slerp, to/from matrix
- `gX_Easing_*` (`gX_Easing_Apply(ease, t)`) — easing curves
- `gX_SDF_*` — signed distance field helpers
- `gX_Math_Calculus_*` — derivatives/integrals
- `gX_F32_*` — float helpers (clamp/lerp/random/root/rsqrt/equals) — `gX_F64_*`
- `gX_I32_*` / `gX_I64_*`, `gX_I32v2_*`, `gX_I32v3_*`, `gX_I32v4_*` — int +
  int-vector ops
- `gX_F32v2_*`, `gX_F32v3_*`, `gX_F32v4_*`, `gX_F64v4_*`, `gX_F32m2x2_*`,
  `gX_F32m3x3_*`, `gX_F32m4x4_*`, `gX_F32Qua_*` — instantiated
  vector/matrix/quaternion ops (the vector_macros instantiations)
- `gX_Color_*` — color math (Mul, Lerp, HSV/RGB)
- `gX_FormatCast_*` — numeric format/cast helpers
- `gX_FrameTime_*` — per-frame timing
- `gX_F32*_Physics_*` — SI physics formulas (Newton, energies, Lorentz
  contraction, Planck/Rayleigh-Jeans blackbody) plus the EM laws added for
  the sandbox: Coulomb force/potential, point-charge electric field, Lorentz
  force, cyclotron radius, photon energy, the magnetic-dipole set (field
  vector, torque, dipole-dipole force/potential and the on-axis/equatorial/
  coaxial scalars), the special-relativity set (beta, gamma, contracted
  length, dilated time, Doppler factor, velocity addition with a caller
  light speed, rapidity — `gX_F32_Physics_Relativity*`), and the thermal set
  (normalized
  blackbody RGB, Stefan-Boltzmann power, Wien peak); constants in
  `gxmath/config.h` (c, h/ħ, k_B, e, N_A, ε₀, k_e, μ₀, μ₀/4π, σ, Wien b,
  the relativity beta clamp)
- Shape/geometry helpers: `gX_Bezier_*`, `gX_Circle_*`, `gX_Circle3D_*`,
  `gX_Cube_*`, `gX_Capsule_*`, `gX_Cylinder_*`, `gX_Ellipse_*`, `gX_Grid_*`,
  `gX_Line_*`, `gX_Line3D_*`, `gX_Plane_*`, `gX_Point_*`, `gX_Polygon_*`,
  `gX_Ring_*`, `gX_Sphere_*`, `gX_Triangle_*`, `gX_Triangle3D_*`,
  `gX_BoundingBox_*`, `gX_Ray_*`, `gX_RayCollision_*`

## common

- `gX_Assert_*` (`GX_ASSERT`) — development-invariant asserts with
  expression/file/line/function context and an optional fatal abort;
  boundary failures stay on `GX_ERROR_SET`

- `gX_Heap_*` — dynamic array (Init/Add/SeekPtr_Index/Remove/Foreach),
  `GX_HEAP_FOREACH` macro.
  <!-- //ai: allocation failure contract from native rollback regressions. -->
  checked transactional resizing; failed growth preserves old storage/count and
  add/seek returns NULL. Successful resize invalidates pointers and may hold old
  plus new buffers temporarily.
- `gX_TraceLog(level, fmt, ...)` — logging with module macros
  (gX_TraceLog_GFX/GUI/MAIN/RENDER...)
- `gX_Log_MessageAt` / `GX_LOG_EVENT` / `gX_Log_ScopeBegin/End` /
  `gX_Log_SetFrame` / `gX_Log_GetStats` / `gX_Log_PrintSummary` /
  `gX_Log_ErrorWriteReport` — structured logging call sites, a
  section/event/fields + call-site source event macro, scoped context, frame
  id, bounded counters/summary and opt-in error report (see
  `docs/debugging.md`); legacy wrappers remain source-less and unchanged.
  Dev-only `gX_Log_SetEventTap`/`gX_Log_SetConsoleStream` support the live
  agent channel event stream and stderr console routing (GX-I338). The legacy
  bounded history is rolling (newest records retained).
- `gX_Log_LevelParse(text)` — shared named/numeric log threshold parser used
  by CLI options and log sink environment settings
- `gX_Path_Basename` / `gX_Path_Extension` / `gX_Path_WithinRoot` /
  `gX_Path_Join` — shared path component, extension, root-containment and
  bounded join helpers
- `gX_Platform_MonotonicNs` / `gX_Platform_MonotonicMs` /
  `gX_Platform_MonotonicSeconds` / `gX_Platform_ParseUnsigned` /
  `gX_Platform_EnvUnsigned` — shared monotonic-clock and checked
  environment/number parsing helpers
- `gX_Platform_ReplaceFile` / `gX_Platform_WriteFileAtomic` — shared
  transactional persistence: a writer-private sibling temp (O_EXCL), checked
  write/flush/close and optional `fsync`/`_commit`, then POSIX `rename` or
  Windows `MoveFileExA` replacement; rejects existing non-regular
  destinations (symlink, directory, special file), a failed save removes its
  temp and leaves the previous destination intact (GX-I274)
<!-- [ai: idea=GX-I275] external-content admission family. -->
- `gX_Admission_*` — shared external-content path admission (GX-I275):
  `HasScheme` (URI/`data:` schemes; drive paths excluded), `IsAbsoluteLocal`,
  `IsForbiddenRoot` (`/proc`, `/sys`, `/dev`), `HasTraversal` (both separator
  spellings), `IsRelativeLocal` (relative local paths without traversal or
  colon), `WithinRoot` (separator rules: Windows-style/Windows roots accept both
  `\` and `/` with case-insensitive root comparison on `_WIN32`; POSIX roots
  without Windows-style/path syntax treat `\` literally, not as a separator or
  boundary, and a trailing `\` is not stripped), `RegularFile` / `Directory`
  (canonical path, regular/directory check, forbidden-root rejection, optional
  byte cap) and `InRoot` (tri-state accepted/absent/rejected containment with
  `ENOENT`/`ENOTDIR` distinguished from canonicalization failures; Windows
  canonicalization resolves junctions/symlinks via
  `GetFinalPathNameByHandleA` with `_fullpath` fallback). Used by GFX presets,
  path overrides and glTF sidecar confinement; covered by
  `make external-content-check`.
- `gX_JSON_Escape` / `gX_JSON_EscapeFile` — bounded UTF-8-aware JSON string
  escaping for diagnostics
- `gX_Msg_Output_Query` — newest-first bounded on-screen log-history query
  (min level/substring/match count) reused by the Scene log filter
- `gX_LogState.globalLevel` — log threshold
- `gX_Text_Format/Replace/...` — string utils, including the screenshot path
  builder: `gX_Text_Screenshot` uses the fixed text-line buffer and
  `gX_Text_ScreenshotEx(buffer, size)` supports long capture roots
- `gX_ColorCode_*` — bounded 45×45 screen-transfer frame for screen-only
  hardware diagnostics:
  Encode/Decode/Render/Palette. The default 16-colour, 4-bit palette covers
  black/white, 25/50/75/100% red, green and blue, plus dark/light gray; the
  opt-in 8-colour/3-bit and 4-colour/2-bit modes use high-contrast subsets.
  Both horizontal borders calibrate the active palette. Metadata-at-edges,
  payload-in-middle, SECDED plus interleaved XOR-parity erasure recovery or
  opt-in RS(18,16) Reed–Solomon erasure recovery, CRC32 and raw/RLE
  compression; the decoder
  auto-detects eight rotation/mirror orientations from corner controls and
  accepts caller-supplied affine/perspective corners for rectification.
  `Detect` segments a dark-background frame by border-colour distance and
  returns the full-grid quad for perspective + auto-orientation decoding;
  `DetectClutter` is a bounded bright/clutter fallback that scans the four
  control patterns and accepts only a quad that decodes.
  `EncodeMulti`/`Reassemble` add ordered payloads up to 56 KiB with payload
  IDs, chunk CRCs and a whole-payload CRC. `SetEccMode`/`GetEccMode` select the
  opt-in RS(18,16) erasure layer (ECC ID 3) or the default SECDED + XOR layer
  (ECC ID 2). `SetPaletteMode`/`GetPaletteMode` select the default
  16-colour/4-bit palette (ID 2) or the opt-in 8-colour/3-bit (ID 3) and
  4-colour/2-bit (ID 4) high-contrast palettes; the decoder auto-detects them
  from the metadata header. `Diagnostic_Pack`/`Diagnostic_Unpack` handle the
  shipped 20-byte diagnostic record; `--color-code-file <path>` reads binary
  payloads up to 56 KiB. `gX_ColorCodeTv_*` — `Render` produces
  the deterministic simulated-CRT view used by `--color-code-tv` and the TV
  decode test. See `docs/color_code_format.md` and `--test-only`.
- `gX_JSON_Schema*` / `gX_JSON_Load/Save` / `gX_JSON_*` / `gX_Marshal_*` —
  marshal (custom json_impl, drop-in json-c subset).
  <!-- //ai: file input limits do not constrain programmatically built objects. -->
  File parsing is limited to 16 MiB and 64 nested containers; non-finite numeric
  overflow, malformed numbers and trailing data reject the document. Parsing
  rejects unpaired UTF-16 surrogate escapes (valid pairs decode to UTF-8) and
  object keys containing embedded NUL before insertion; agent request, command-
  file and provider-result validation additionally checks every string key/value
  recursively (byte length == `strlen`, valid UTF-8, no unpaired surrogates)
  before use. Saves validate the finite tree and serialize into the shared
  atomic writer, so a failed write or replacement leaves the previous valid file
  intact; identical saves are a no-op.
- `gX_Enum*` — X-macro enums (scenes, datatypes, keys, binds, texture
  formats) with `gX_*_String()`
- `gX_Shader_Compiler_*` — GLSL preprocessor/compiler (hot-reload, ES/VK
  dialect transforms). `gX_Shader_Compiler_Watch_Ex` stores the full resolved
  include closure for every supplied vertex, fragment and geometry stage;
  `gX_Shader_Compiler_SetDefines` and successful reloads rebuild the closure,
  and `gX_Shader_Compiler_GetDependencyCount` reports the watched count.
<!-- [ai: GX-I237 capability admission helpers and derived caps fields.] -->
- `gX_Shader_PaletteLimits` / `gX_Shader_MaxLevelForCaps` /
  `gX_Shader_AdmitSamplerInterface` / `gX_Shader_AdmitSamplerSlot` —
  capability admission helpers: skin/instance palette sizes fitted to the
  vertex uniform budget (1,024 -> 32/16, 2,048 -> 64/32, 4,096 -> 128/64;
  below 288 components rejects), backend feature level capped by combined and
  fragment texture units, per-stage sampler/unit admission, and combined-unit
  bounds for texture/cubemap slot binds.
- `gX_Path/GX_PATH(type, name)` — resource path resolution
- `gX_Profiler` / `GX_PROFILER_CHECK` — hierarchical frame profiling:
  sections/phases/zones, inclusive/self time, call counts, rolling
  p50/p95/max (`GX_PROFILE_SECTION_BEGIN/END`, `gX_Profiler_PhaseBegin/End`,
  `gX_Profiler_Shutdown`; see `docs/debugging.md`)
- `gX_Polisher_*` — runtime tuning of registered magic-number defaults
  (RegisterFloat/RegisterInt/Find/ResetAll/GenerateReport/ApplyEnv; the
  `GX_POLISHER="NAME=VALUE,..."` scripted hook). See the background
  module's preset/polisher documentation in its header.
- `gX_Hardware_Tier_*` / `gX_Hardware_Report` — hardware tier classifier
  (below-minimum/minimum/standard/recommended) over the RHI caps and the
  `--hw-report` capability report; tier reasons name the missing
  shader/FBO requirement or the deciding standard branch, and
  `renderer_class` separates software rasterizers from hardware-string
  reports. `gX_RHI_Caps.isSoftware` holds the same renderer-string
  heuristic; `virtualProfile` / `virtualVramMb` expose an active diagnostic
  virtual-GPU clamp and synthetic VRAM budget (`GX_VIRTUAL_GPU` /
  `GX_VIRTUAL_VRAM_MB`, development builds only; named profiles include the
  proposed reference cards in `docs/hardware.md`). `GX_LOW_SAMPLER_FRAG=1`
  selects the opt-in development-only 15-sampler `standard.frag` preview
  with fixed sampler units compacted into 0-15 (default off, compiled out of
  `GX_LEAN_RELEASE`; see `docs/hardware.md`).
  `GX_LOW_GPU_PREVIEW=1` enables the reversible development-only low-GPU
  runtime preview (LOW quality + low-sampler shader, RT diet, heavy effects
  off, PBR auto-raise/auto-exposure off, preset saves refused while active;
  default off, compiled out of `GX_LEAN_RELEASE`; see `docs/hardware.md`).
  `gX_Hardware_ReportParallel` adds the debug-only raylib/RHI
  comparison under `GX_DUMP_CAPS=1`. Failed context startup prints the
  requested context, driver/session check and `--test-only` CPU-test
  guidance; see `docs/hardware.md` <!-- [ai: GX-I185 parallel raylib/RHI GL report; GX-I301 diagnostics and low-sampler preview] -->
- `gX_Heap (alloc)` / `gX_Random_*` / `gX_HashMap_*` / `gX_Pool_*` /
  `gX_Alloc_*` — allocation helpers
- `gX_Thread_*` / `gX_Mutex_*` / `gX_AtomicI32_*` / `gX_WorkQueue_*` /
  `gX_ThreadPool_*` — threading and atomic completion flags
- `gX_Msg_*` — message/notification queue; `gX_Schema_*` — schema helpers
- `gX_SchemaField` / `GX_SCHEMA_*` — offset-based JSON descriptors. Partial
  objects retain initialized values; missing keys warn by default, required
  fields can report errors without aborting the load, and sparse fields can
  suppress omission diagnostics (`gX_SchemaMissingSeverity`). `key` points to a
  static string literal so descriptor tables stay compact. Use
  `gX_Schema_JSON_LoadFromObjPath` to prefix diagnostics for nested/external
  structs.
- `gX_String_*`, `gX_Log_*` (log config) / `gX_TraceLog_*` (module log
  macros: gX_TraceLog_GFX/GUI/MAIN/...), `gX_LoadingState_*`,
  `gX_Datatype_*`, `gX_Raw_*`, `gX_Profiler_*` (hierarchical sections/phases/
  zones, inclusive/self and rolling p50/p95/max; see
  `docs/debugging.md`), `gX_Error_*` (boundary codes + last-error slot; see
  `docs/error_handling.md`), `gX_Debug_*` (crash traces + variable watches;
  see `docs/debugging.md`), `gX_Path_*`
  (search-dir resolution; guest-root fallback via `gX_Path_GuestFallback`,
  see `docs/guest_assets.md`),
  `gX_PathGen_*`, `gX_PointerCast_*`, `gX_PointerReceive_*`,
  `gX_RMHeap_*` (load-or-404), `gX_Free_*`

## wrappers (backend-agnostic; only layer touching raylib)

- `gX_Texture_*` — Load, Draw (center-origin params: src/dst/origin/offset/
  scale/tint; backend auto-flips RT sources), IsRT, RT load
- `gX_Shader_*` — Load, LoadFromMemory, Load_Geo, SetValue_* (Int/Float/
  V2/V3/V4/Matrix/TextureSlot), GetLocation, Unload; hot-reload via
  `gX_Shader_Compiler_CheckReload`
- `gX_Model_*` — Load, AsyncLoad (Start/IsDone/Finish/Cancel by request
  handle), ObjParse/ObjFree, CountsValid, ObjRawProbe (test-only
  no-triangulate shape witness), PathIsObj (case-insensitive `.obj`
  predicate) (display-free OBJ triangle-soup deindexing; ObjData also carries
  ordered mesh-run/material IDs), PrepareAttributes/RefreshAttribute (public
  finite UV/normal finalization and VBO refresh), Draw, Mesh access, Unload.
  OBJ/MTL textures are model-owned and released by Unload;
  `gX_Mesh_Gen*` (plane/cube/sphere...)
- `gX_Font_*` — GetDefault, Load, Measure (gX_RawString_Measure)
- `gX_Sound_*` / `gX_Music_*` — Play/Stop/SetVolume/SetPan, GetLength
- `gX_Window_*` — Init, ShouldClose, resize, fullscreen
- `gX_Input_*` — keyboard/mouse/gamepad state, `gX_Bind_*` bind system
- `gX_Camera_*` (wrappers) — conversion helpers
- `gX_Drawing_*` — Begin/End, ClearBG, BeginTexture, blend modes,
  scissor (`BeginScissor(rect, logicalWidth, logicalHeight)` maps a logical
  top-left clip rect through the active viewport to GL scissor coordinates),
  viewport (`Viewport_GLRect(box, targetHeight, ...)` converts a top-down GUI
  viewport box to bottom-left GL/scissor pixels), `SyncBackendMatrices` (keeps
  raylib-native 2D text/shapes on the logical RHI projection when the window is
  resized or docked)
  <!-- [ai: idea=GX-I313, reason="document the RHI-to-backend matrix sync helper"] -->
  <!-- [ai: idea=GX-I347, reason="document the top-down to GL viewport conversion helper"] -->
- `gX_Rectangle_Draw_Parameters` — colored/gradient rects
- `gX_RawString_Draw` — text rendering
- `gX_Image_*`, `gX_File_*` / `gX_FileData_*`, `gX_Physics_*` (ODE),
  `gX_PhysicsBody_*` (incl. enable/auto-disable sleeping controls and
  mass/center-of-mass controls),
  `gX_PhysicsWorld_*`, `gX_PhysicsCollider_*`,
  `gX_PhysicsJoint_*` (ball/hinge/slider/universal/fixed/hinge2/AMotor/piston —
  hinge2 adds a suspension plus steering/spin motors and binds a NULL
  partner to a hidden kinematic anchor; the AMotor adds per-axis angular
  limits and motors, used for the ragdoll swing bands; the piston adds a
  slide with a free rotation about its axis; per-joint feedback
  reports the constraint force/torque for breaking), `gX_PhysicsMaterial_*`
  (friction, restitution,
  rolling/spin resistance and belt surface velocity), `gX_Ragdoll_*`,
  `gX_PhysicsEM_*` (charges + magnetic dipoles: `SetDipole`/`GetDipole`, and
  induced magnetism: `SetSusceptibility`/`GetSusceptibility`),
  `gX_PhysicsRelativity_*` (the tunable light-speed layer: a per-step
  speed clamp plus the gamma mass-dilation trick; `SetSettings`
  lightSpeed/clampMargin, `AddBody`/`RemoveBody` with rest masses,
  `GetBodyState` for the readout),
  `gX_PhysicsThermal_*`, `gX_PhysicsFluid_*` (still-water
  region: buoyancy/drag + surface entry events),
  `gX_Physics_ApplyTuning` (quality pin for the editor),
  `gX_Element_*` / `gX_Elements_*`
  (element table: densities/molar masses/thermal data, appearance and
  magnetic susceptibility), `gX_Collision_*`
- `gX_Backend_*` — backend lifecycle (Load/Unload/RerouteLogtype)
- `gX_Batch_*` — draw-batch control; `gX_Billboard_*`,
  `gX_DrawBillboard_*`; `gX_Cubemap_*`; `gX_Bindless_*`
  (RHI bindless handles)
- `gX_AudioStream_*`; `gX_Wave_*` — raw audio buffers
- `gX_Mesh_*` / `gX_MeshPtr_*` / `gX_ModelSkeleton_*`; `gX_Material_*` /
  `gX_MaterialMap_*`; `gX_RenderTexture_*`
- `gX_Skin_*` — shared per-draw bone-matrix upload cap
  (`gX_SKIN_MAX_BONES`) and `gX_Skin_UploadBoneCount` clamp
- Input/window: `gX_Key_*`, `gX_Mouse_*`, `gX_Gamepad_*`, `gX_Cursor_*`,
  `gX_Monitor_*`, `gX_Clipboard_*`, `gX_ExitKey_*`, `gX_TargetFPS_*`,
  `gX_MasterVolume_*`, `gX_Time_*`, `gX_URL_*`; `gX_Camera2D_*`,
  `gX_Camera3D_*` — camera conversion helpers
- `gX_Mouse_GetRay` takes coordinates in logical game-screen pixels
  (`maindata.screenWidth × maindata.screenHeight`), after viewport mapping.
- Text: `gX_RawString_*`, `gX_Rectangle_*`, `gX_Text_*`, `gX_Text3D_*`,
  `gX_TextGetter_*`, `gX_TextHandler_*`
- `gX_LoadTextureFromImage_*`, `gX_UpdateTexture_*`,
  `gX_UpdateTextureRec_*` — texture upload helpers
- `gX_GetScreenWidth_*`/`gX_GetScreenHeight_*`,
  `gX_GetRenderWidth_*`/`gX_GetRenderHeight_*`, `gX_GetCharPressed_*`,
  `gX_TakeScreenShot_*` — window/screen helpers;
  `gX_Backend_GlInfo` — debug-only read-only raylib GL snapshot used by the
  parallel report

## rhi (GL surface, raylib's glad)

- `gX_RHI_Tex_*` — create/bind/param/mipmap/delete cubemaps+2D
- `gX_RHI_BufferAudit_*` — opt-in render-target bind, clear, blit, draw,
  texture-bind, explicit full-write, feedback, and per-pass lifecycle tracing
  (`GX_GFX_BUFFER_AUDIT`)
- `gX_RHI_FBO_*` — FBO create/bind/attach/blit (deferred deletes)
- `gX_RHI_Validate_*` — per-draw validation; strict reject admission and the
  monotonic draw-reject count consumed by shadow layer acceptance
- `gX_RHI_DrawArraysInstanced`, `gX_RHI_DrawElementsInstanced` — instanced
  submission helpers returning acceptance; validation/EBO rejects return 0
<!-- //ai: RC-L4 — chronological event-log access after ring wrap. -->
- `gX_RHI_EventLog_*` — bounded draw/error breadcrumbs; `Count`/`At`/`Dropped`
  expose chronological order after wrap (`Get` remains the raw array)
- `gX_RHI_Buf_*` — VBO/UBO create/upload
- `gX_RHI_State_*` / `gl_state` — enable/disable/blend/depth/cull
<!-- [ai: GX-I237 derived capability admission fields.] -->
- `gX_RHI_Caps_*` — capability queries, including `maxFragmentTextureUnits`,
  `maxVertexTextureUnits` and the derived `maxBonePalette` /
  `maxInstancePalette` fields; `gX_RHI_CapsPaletteLimits` computes the latter
  from `maxUniformComponents`.
- `gX_RHI_Shader_SetLoading` / `gX_RHI_Shader_HasLoading` — scoped compile
  presentation callback; KHR/ARB completion polling keeps GL ownership on the
  context thread, callback zero cancels. Used by raymarch's RGB-gas loader.
<!-- [ai: idea=GX-I349] active-program request and observer seam. -->
- `gX_RHI_Shader_Use` / `gX_RHI_Shader_NotifyProgramUse` /
  `gX_RHI_Shader_EnableProgramObserver` — request an active program and keep
  the repeat-bind cache coherent through notified raylib/direct binds; with
  no observer installed, repeated requests fall back to a live GL query, and
  validation-enabled binds stay unconditional. Enabling the observer starts
  with an invalid cache and must stay paired with host callback
  registration/removal; removing only the callback leaves the cache enabled,
  while disabling restores live-query fallback and clears the cache for
  context changes.
- `gX_RHI_GetProcAddress` — extension lookup through the registered backend resolver.
- `gX_RHI_Matrix_*` — projection/modelview stack
<!-- [ai: GX-I171 debug tooling family.] -->
- `gX_RHI_Debug_*` — GL labels (named or auto `gX_<kind>_<id>`) plus
  debug-only caps/state/buffer dumps, `gX_RHI_Debug_ContextReady` loader/owner
  readiness, owner-thread assertion, call trace, message ring and frame/pass
  error budgets (`GX_LEAN_RELEASE` removes the debug-only parts)
- `gX_Batch_Flush` — force draw batch flush
- `gX_RHI_Bindless_*` — bindless texture handles
- `gX_RHI_Mesh_Upload` — raw mesh VAO upload
- `gX_GL_Detect` — GL version/feature detection
- `gX_GL_*` — raw GL layer (gl_detect/gl_state/gl_draw + shader-compiler
  raw compile paths, error capture)
- `gX_RenderDoc_*` — in-app RenderDoc capture trigger (`Init`/`Trigger`;
  active only when the process runs under RenderDoc injection, no-ops
  otherwise)

## renderer

<!-- [ai: reason="map-scale GLB metadata keeps full source materials, nodes and bounded lights"] -->
GLB loading retains the full source material and node tables plus compact
full-source alpha mode/cutoff/opacity arrays. `gX_RendererGFX_GLB_Free`
releases these with model metadata. MASK uploads reset per primitive; authored
model alpha-test settings retain precedence. BLEND routing covers all source
materials. Legacy water/transmission opacity remains unchanged. File emission
uses per-material metadata when present and falls back to native material RGB.
`KHR_lights_punctual` point and spot lights resolve transforms from the full
node table and carry the owning model identity so unload cannot remove a
reused slot. Directional KHR lights are skipped with a count because the scene
sun owns directional shading. Point/spot selection is deterministic: free
shader slots are counted first, then lights are chosen by highest glTF
intensity with source order as the tie-breaker, up to 64 entries. The default
uniform shader uploads slots 0-31 (slots 0-63 in the `GX_COMPUTE` SSBO build);
over-budget and creation-cap skips are reported separately. These are
addressable shader slots, not a semantic "first 32 lights" promise: merged LED
members stay at their seed slot, fog consumes a subset of shade entries, and
shadow admission is separately bounded. The loader's diagnostic is
`lighting=dynamic-preview lightmapUV2=yes|no staticLightmap=yes|no`:
`lightmapUV2` reports source primitive coverage and `staticLightmap` reports
preset configuration, neither proves runtime atlas binding. The model surface
panel shows the same configured/static status in authoring builds. See
[`source_map_viewing.md`](source_map_viewing.md) for the prepared-map recipe
and limits. This is a dynamic preview heuristic, not Source lightmap or
room-coverage parity. Model
parameter `glbEnvironmentSun` (default false) opts into using directional KHR
lights as the scene sun: it applies only when every directional definition is
valid and equivalent in direction, color and intensity; ambiguous sets keep
the authored scene sun. The applying model owns the scene sun and restores the
previous sun fields on unload. Imported light positions use the model's full
scale/rotation/translation every frame, and imported light directions and an
owned environment sun rotate with the model; asset-space bases are retained
for these updates. The model surface panel toggle reloads the
model. Ordinary preset saves omit derived GLB lights; the importing model
recreates them on load, so a save/reload does not duplicate them.
`gX_RendererGFX_Light_Promote` clears an imported light's model owner when an
authoring-build user edits it or chooses **Promote to authored light**, and
appends the replaced source definition index to the model's
`glbSuppressedLights` list (16 I32 entries, `-1` unused, compact-omitted while
all `-1`). Keeping the list on the model, outside editable `params`, means
reset/revert/snapshot/duplicate parameter operations cannot drop or copy it.
The light stops following model TRS, ordinary saves include it, model unload
preserves it, and model reload skips that source definition so it does not
duplicate. Promotion fails without clearing ownership if the list is full or
the model association is unavailable; a failed promotion reverts the pending
edit instead of leaving an unsavable change.
`gX_RendererGFX_Light_RestoreOwner` validates that the current
model still owns the light slot before restoring ownership, and keeps the
suppression list reversible through editor undo/redo. Suppression indices are
source-definition positions, so re-exporting a reordered light list may target
a different definition. Legacy presets with the older nested
`models[].params.glbSuppressedLights` U32[8] bitmask migrate into this list on
load when they fit the 16-entry bound; larger masks are rejected before the
scene is cleared. Sparse list entries are accepted: any entry equal to a
source index suppresses it. Lean Release keeps imported lights runtime-only, omits the
promotion authoring path, and rejects presets containing either override form
instead of silently duplicating the source. Deleting a promoted authored
light leaves that source suppressed in the model's saved list; clear the set
entries to `-1` (or remove the override field) to restore the imported
source. File-derived model emission
(`emissiveColor`/`emissiveFactor` seeded from GLB materials) is
also reset to defaults in ordinary saves and re-derived per material on load;
legacy presets whose saved emission matches the first used GLB emissive
material re-enable per-material resolution instead of treating it as
model-wide authored glow. Diagnostic snapshots retain the live heap and live
emission for inspection.

<!-- //ai: independent opt-in visible cubemap background. -->
Sky parameter `visibleImageSky` defaults false. With `ENABLE_SKYBOX` and a
loaded `skyboxPath`, it draws that cubemap as the visible scene background.
Missing images fall back to the legacy procedural/clear background. It does
not select the source for dynamic reflection captures or procedural sky LUTs;
existing IBL configuration remains independent. Orientation and color follow
the existing cubemap loader, without additional shader gamma conversion.
<!-- //ai: distinguish Lean routing guarantees from GPU and loader obligations. -->
`GxProofs.VisibleImageSky` models default-OFF selection, unavailable-image
fallback, shader readiness, and capture/LUT selector reset. These proofs do
not establish C translation equivalence, successful loading, orientation,
color conversion, or driver behavior; those require native/GPU validation.

<!-- //ai: backward-compatible bounded environment-reflection experiment. -->
Model parameter `balancedReflection` defaults false. When enabled on an
environment-reflective model, it mixes the already-lit surface and cubemap
using clamped `reflectionBias × Fresnel` instead of adding the environment
term. HDR radiance is not clamped; planar reflection behavior is unchanged.
This bounded mix is not a full energy-conserving BRDF.

<!-- //ai: per-model surface controls for imported one-sided and flipped assets. -->
Model parameters `doubleSided` and `flipNormals` default false; an old preset
that omits them loads unchanged. `doubleSided` disables backface culling for
that model's color, depth/shadow, instanced and planar-fill draws.
`flipNormals` inverts the standard vertex-path shading normal without changing
triangle winding or culling. Both values round-trip through the GFX preset
schema.

<!-- //ai: cubemap inspection reads actual face HDR without the replacement-color audit. -->
`GX_CUBEMAP_HDR_PREFIX=/tmp/.../capture` enables diagnostic float RGBA
readback of the six actual cubemap faces on the 30th `RenderEx` capture,
not necessarily frame 30. `GX_CUBEMAP_HDR_CAPTURE=N` selects a different
positive capture ordinal. It writes `capture.face0.bin` through
`capture.face5.bin` in the existing `GXHDR1` format (bottom-left rows).
It is inactive by default; paths outside `/tmp/` and faces larger than
4096 are refused. Do not combine it with the content-replacing
`GX_CUBEMAP_FACE_DEBUG` control.

- `gX_Renderer_Load/Unload/Update/Draw` — module dispatch via the
  GX_RENDERER_MODULES X-macro table (heaps, scene configs, compositor layers)
- `gX_Renderer_GetPresentTextureId/Width/Height` — presented scene target:
  the 320x240 console resolve when 2x SSAA is active, otherwise the renderer
  canvas and render dimensions.
<!-- [ai: GX-I238 failure-safety admission and transactional CPU buffers.] -->
- `gX_RendererGFX_Particle_Capable` — GPU particle admission requires
  compute+SSBO on detected hardware caps and the selected policy level before
  any GL resource exists; weather/splat CPU buffers allocate transactionally
  with rollback (`buffersReady`), and a failed splat shader candidate releases
  handles and latches failure until explicit unload/reload.
<!-- [ai: GX-I239 overflow-safe cluster ceiling and cookie/SSBO failure publication.] -->
- `gX_RendererGFX_LightClusters_TileCount` — overflow-safe
  `(extent - 1) / GX_CLUSTER_TILE + 1` tile count;
  `gX_RendererGFX_LightClusters_Admit` rejects non-positive dimensions and
  extents above 4,096 before tile division. Cookie atlas rebuilds fall back to
  a bounded white tile or abort publication (`cookieAtlasReady`); compute
  light SSBO publication requires valid storage.
- `gX_RendererGFX_Feature_*` — shared scene-feature closure predicates
  (`HasEffects`, `NeedHdr`, `HasSsgi`, `Trace`) used by the pass table, the
  render-target lifecycle and `GX_GFX_FEATURE_TRACE=1`.
- `gX_RendererGFX_Texture_CanonicalPath` / `gX_RendererGFX_Texture_Find` /
  `gX_RendererGFX_Texture_Retain` / `gX_RendererGFX_Texture_Release` —
  canonical texture identity and explicit lifetime for runtime assets.
  `Texture_Add` deduplicates canonical paths; heap indices remain the
  compatibility handles stored in model `textureID` and presets. Preset schema
  loads still allocate their authored slot order until the larger registry
  migration.
- `gX_RendererGFX_Texture_DecodeSRGB` — create an sRGB-decoding GPU texture
  from an already-loaded RGBA8 source. RGB is decoded at sample time; alpha
  and data-map values are unchanged.
  <!-- //ai: GX-I112 C1 opt-in glTF color interpretation. -->
  Model parameter `gltfColorDecode` (default false) applies that path to glTF
  base-color and emissive maps on load/reload. Normal, height, ORM, roughness,
  metalness and AO maps remain raw; legacy presets do not set the field.
<!-- [ai: GX-I235 point-shadow layer admission and transactional placeholder promotion.] -->
- `gX_RendererGFX_PointShadow_CacheLimits` /
  `gX_RendererGFX_PointShadow_AdmitLights` — cache
  `GL_MAX_ARRAY_TEXTURE_LAYERS` admission at GFX load; point-shadow arrays
  admit `floor(maxLayers / 6)` lights (engine cap 64), allocate only admitted
  layers, and keep the live placeholder if candidate storage/FBO creation
  fails until a later retry succeeds.
<!-- [ai: idea=GX-I366] per-mesh point-shadow caster selection for skinning and GLB blend filtering. -->
- `gX_RendererGFX_Model_PointShadow_NeedsPerMesh` — selects the raw per-mesh
  point-shadow draw for cutout, skinned and mixed-material GLB models. The
  per-mesh loop uploads the admitted bone palette and per-mesh skinning switch
  and skips GLB source `BLEND` primitives on both the six-pass and layered
  instanced point-shadow routes while opaque and cutout `MASK` primitives
  remain casters.
- `gX_RendererGFX_LightingModel_String` / `gX_RendererGFX_LightingModel_SceneModel`
  / `gX_RendererGFX_Model_LightingModel` — canonical per-model lighting model
  (`params.lightingModel`: Unlit 0, Flat 1, Gouraud 2, Phong 3, PBR 4; -1
  legacy/unset). The model resolver keeps the old scene precedence for omitted
  keys and falls explicit PBR back to Phong at Low quality without changing
  the authored value.
- `gX_RendererGFX_AlbedoTint_Apply` — applies per-model gain and tint to a
  material base color. A zero base or tint remains authored black; only a
  genuinely absent material color defaults to white at bind time.
- `gX_RendererGFX_Model_FileSize` — resolved model file size using the same
  external override and guest-root fallback as the loader; returns -1 when
  the path cannot be resolved.
- `gX_RendererGFX_*` — 3D forward PBR: Model_Add/AddGeneratedMesh,
  Light_Add, Light_Orbit_Update and LightShading_Build (transient LED cluster
  shade list; authored lights, markers, shadows and cookies stay separate),
  Animation_Update,
  Animation_ClipRange, Animation_PoseKey, and the
  <!-- [ai: GX-I240 accessor-aware GLB animation decode and interpolation sampling.] -->
  Animation_SidecarLoad/SidecarSave pair (GLB clip playback with
  accessor-aware normalized/strided/sparse and step/cubic-spline channel
  decoding, trimmed playback ranges, pose overrides, `<model>.anim.json`
  authored-key persistence, and GPU skinning matrices), shaders (standard/depth/procedural sky),
  render targets,
  reflections (planar + non-planar), CSM, IBL, SSR, SSAO, bloom, TAA,
  decals, particles, fog volume, god rays, lens flare, HDR pipeline
  <!-- [ai: idea=GX-I215] target admission, reflection shadow uniforms and translucent depth policy. -->
  `gX_RendererGFX_Render_Draw` admits colour targets by FBO/color
  attachment/extents and depth-only shadow targets by FBO/depth
  attachment/extents, returning acceptance so rejected shadow layers never
  advance a cascade stamp. `gX_RendererGFX_Model_Draw` and
  `gX_RendererGFX_Model_Draw_Occluded` return submission acceptance:
  zero-VAO meshes, rejected mesh/instanced draws and strict validation rejects
  invalidate the pass, so incomplete shadow or SSR-normal production is never
  published fresh. `gX_RendererGFX_Shader_UploadWorldShadows`
  republishes current-frame admitted sun/CSM/point-shadow uniforms after
  shadow production for planar/cubemap/probe captures; dynamic-cubemap reuse
  keys the admitted shadow tuple. Transparent beauty/repair/decal scopes keep
  depth writes disabled after `Begin3D`, and the roughness-alpha repair pass
  owns blend policy for opacity-one and blending-off transparent models.
  <!-- //ai: explicit terrain material sidecars preserve separate vertex color semantics. -->
  Material overrides optionally accept `terrainBlend` (default false),
  `terrainAlbedoMap` (second albedo), `terrainDetailMap` (optional non-color
  macro), and `terrainDetailScale` (default 0.1). Paths are texture-resource
  subpaths or absolute external paths. `GLB_TerrainMasksLoad` preserves the red
  channel of normalized/float `COLOR_1` in VAO attribute 9 without modifying
  `COLOR_0` tint or UV2/lightmaps. It mirrors the native all-node triangle
  traversal, including mesh instances. Missing/incompatible masks or unresolved
  second albedo disable blending for that mesh with a warning. Matching uses the
  existing bounded GLB material-name cache. Opted-in materials linearly blend
  decoded sRGB albedos, optionally multiply by macro RGB × 2, clamp, and re-encode
  for the existing color pipeline. Blend state resets per primitive in Phong,
  Gouraud and PBR; base texture alpha remains authoritative. Runtime buffers and
  externally loaded terrain textures are released with the model. The owned
  opt-in probe is `python3 scripts/terrain_material_blend_check.py`.
  <!-- //ai: backward-compatible label placement and authored water height. -->
  Model label parameters include `textOffset` (world-axis offset added to model
  position; omitted/zero preserves the legacy anchor), `textSpacing` (relative
  glyph advance, default `1.0`), and `textShadowColor`/`textShadowPixels`
  (default offset `1.0`; opacity alone now enables a visible shadow). These are
  saved with the model and used by billboard/flat text. GFX water initialization supplies height zero;
  updates preserve the authored `water.planeHeight` used by rendering and SSR.
  <!-- //ai: logo/detail layers stay independent of the base material maps. -->
  Model detail layers use `injectedDetailNormalMapID` and
  `injectedDetailHeightMapID` (texture-heap indices, `-1` off),
  `hasDetailNormalMap`/`hasDetailHeightMap`, and per-layer
  `*MapFactor`/`*MapScale`/`*MapOffset`. Detail normals blend in tangent space
  after the base normal; detail height adds to the optional base parallax field,
  so `parallaxMode` still owns displacement quality. The GFX
  editor exposes both layers under **Detail maps (logo overlay)**. The shipped
  `resources/tools/gx_logo_brushed_plate.json` maps the gX logo onto the cube
  atlas top face over a brushed base.
  <!-- //ai: periodic ripple sources are independently authored and backward-compatible. -->
  `water.automaticRipples` is saved by the GFX editor and defaults to enabled
  when omitted by legacy presets. Disabling it stops new periodic ripples;
  active ripples decay normally and `gX_RendererWater_SpawnRipple`/buoy splashes
  remain available. Lake calm-water mode still suppresses periodic sources.
  <!-- //ai: normal detail animation is independent of geometry and ripple sources. -->
  `water.normalMapScroll` stores signed U/V UV-units-per-second rates in the Water
  tab. Zero stops scrolling without disabling normals; legacy presets default to
  `(0.01, 0.01)`, including when loaded after an authored rate in the same process.
  <!-- //ai: authored pool bounds are backward-compatible. -->
  `water.poolHalfSize` sets the square full-water half-extent (default `20` = the
  legacy 40x40 plane); the 2-unit edge fade extends outward. `water.poolCenter`
  places that square in world XZ (default `(0, 0)`). Both are saved by the GFX
  editor, propagated to the water and SSR shaders, and
  `gX_RendererWater_Contains`/ripple spawns reject positions outside the pool.
  <!-- //ai: opt-in depth tint retains the legacy gradient on fallback. -->
  `water.depthTintEnabled` and `water.depthDensity` opt into a scene-depth tint:
  shallow water keeps the light color and deeper water moves toward the deep
  color. It requires the scene refraction/depth capture; density `0`, a missing
  capture or an invalid depth falls back to the legacy height gradient.
  <!-- //ai: caller-owned wading source advances stride by distance, not time. -->
  `gX_RendererWater_WadeSource_Defaults/Reset/Update` provide a caller-owned
  wading source: stride phase advances by XZ distance, feet alternate around
  the movement direction, outside-pool steps are rejected, and accepted steps
  spawn bounded footstep ripples. The optional `enableAudio` path plays a short
  procedural step sound; `audioSteps` counts accepted steps that reached the
  hook, and `GX_WATER_WADE_AUDIO=1` exercises it in the lab gate. Cadence is
  frame-rate independent.
  <!-- //ai: requested label styling retains old preset anchors. -->
  Labels also save `textAnchorTop`, `textGap`, `textWorldSize`, `textFit`,
  `textColor`, `textShadowColor` and `textShadowPixels`. New editor labels default
  above transformed mesh bounds; existing labels retain their placement. Bounds
  are the model's existing mesh AABB, not a certified animated/skinned envelope.
<!-- //ai: frustum culling is opt-in and preserves unsupported geometry. -->
  GFX `ENABLE_FRUSTUM_CULLING` uses conservative per-mesh bounds for static file
  geometry; no bounding-box corner must lie inside the view. Bounds belong to
  each model and reset on reload/unload. Skinned, mutable/generated, invalid,
  wave-displaced, orthographic, TAA and reflection-enabled cases remain unculled.
  Shadow, cubemap/reflection and velocity submission paths are unchanged.
  `make gfx-mesh-culling-check` runs owned cache/boundary and exact HDR controls.
- `gX_Billboard_Text_Draw_Styled` / `gX_Text3D_Draw_Styled` — fitted label raster,
  RGBA color and optional 0–4 pixel shadow; original text APIs remain available.
  World-size aspect fitting uses the shared 512×64 texture ratio, and raster
  sizing automatically fits measured glyphs to that texture instead of clipping.
- `gX_MotionPath_*` — shared authored motion-path evaluator: waypoint-polyline
  sampling with wrap, ping-pong, one-shot pause, Catmull-Rom smoothing, and
  per-point Bezier in/out handles (mirrored by default, independent when
  authored) via `gX_MotionPath_Bezier_Point` for models and point lights
- `gX_RendererGFX_Fullscreen_*` — explicit fullscreen pass begin/draw/end
  helper; preserves wrapper RT, shader, and screen-quad behavior
<!-- //ai: explicit profiling owns complete source-frame query sets, not cached per-frame CSV rows. -->
- `gX_RendererGFX_Profile_*` (`renderer/gfx/profile.h`) — opt-in
  `--gfx-profile=path` collector: Init/Begin/StageBegin/StageEnd/End/Deinit.
  Complete nonblocking interval sets retain native `frame`, per-renderer `draw`
  and `readback_frame`; pending/full-ring/tail samples are never fabricated.
  Renderer unload releases queries and closes the CSV before context teardown.
- `gX_RendererGFX_Preset_ToObj` / `gX_RendererGFX_Preset_CameraToObj` — owned
  in-memory JSON objects; caller releases with `json_object_put`. Diagnostic
  mode retains only renderer state/tuning, active camera and compositor flags;
  full preset mode retains the existing scene schema. No disk writes.
- `gX_RendererGFX_ViewportGrid_*` — opt-in `GX_GFX_GRID=1` shared-showcase
  2×2 output-target dashboard; phase 1 scopes cameras only and owns no
  per-tile scene or temporal history
- `gX_RendererGFX_RT_*` — sized render-target initialization and resize reload;
  deferred loading remains with `gX_RendererGFX_RenderTexture_Update`;
  `gX_RendererGFX_RT_VramReserve` / `gX_RendererGFX_RT_VramRelease` track
  non-RT allocations such as the point-shadow array in the synthetic VRAM
  total.
- `gX_RendererGFX_TemporalHistory_*` — explicit temporal reset, clear,
  frame-index, ping-pong target selection, and post-pass commit/reject state
- `gX_RendererGFX_TAA_TimeCorrect` / `gX_RendererGFX_TAA_Reset` — convert the
  authored 60 Hz history weight to the current frame time (clamped dt) and
  drop TAA history on preset or reflection/fog feature discontinuities
- `gX_RendererGFX_ViewEffect_*` — deterministic render-only view-space shake
  state: Reset/Trigger/Evaluate/ApplyMatrix/Update/Refresh. The effect composes
  `matrix * gameplayView`; Update/Refresh write only the render camera and view,
  never `camera.camera3D`. Reduce Motion, zero amplitude and expired duration
  return the unchanged gameplay pose.
- `gX_RendererParamJson_*` — one shared background/postprocess preset codec:
  F32/V2/V3/V4/Color JSON add/get plus the common param writer/reader
  (`constant`, `defaultvalue`, `velocity`, `acceleration`, `oscillators` with
  two amplitude/frequency/phase entries). Field order and missing-field
  fallback are shared by both schema files and pinned by
  `test_param_json_contract.py` plus the native V2 round trip.
- `gX_RendererBackground_*`, `gX_RendererPostProcess_*`,
  `gX_RendererTextWriter_*`, `gX_RendererSky_*`, `gX_RendererWater_*`,
  `gX_RendererRaymarch_*`, `gX_RendererAnalog_*` (CRT/VHS), fractal,
  teletext, wireframe, generate, oscillo/lissajous/spectrum, ws2d
- `gX_RendererRaymarch_Quality_Set/Get` — pure Draft/Balanced/High/Full tuning;
  Get returns -1 for Custom. Scene flags/geometry/materials are untouched.
- `gX_RendererRaymarch_Cartridge_Apply` — reset the RAY-1 cartridge profile to
  the default authored scene at Full quality; the camera is installed by the
  scene response.
- `gX_RendererRaymarch_DrawHybrid` — opt-in full-resolution opaque SDF overlay
  against current GFX raster depth, using the external perspective camera.
- `gX_RendererRaymarch_DrawSharedDepth` — opaque HDR color plus projected depth
  through the depth test, without sampling the attached scene depth.
- `gX_RendererRaymarch_DrawSharedNormals` — primary world normals and binary
  coverage into the opt-in SSR normal target, with private depth ownership;
  returns submission acceptance so a rejected draw cannot mark the target
  fresh.
- `gX_RendererRaymarch_DrawSharedTemporal` — opt-in SDF ownership markers for
  static camera-only TAA fallback, visibility-checked against separate shared depth.
- `gX_RendererRaymarch_Temporal_Signature` — authored-input fingerprint for
  invalidating static history without treating camera movement as a scene edit.
- `gX_RendererRaymarch_Graph_Compile` — validates a reachable 64-slot CSG DAG
  into at most 32 topological GPU nodes; root -1 bypasses. Cycles, malformed
  references, unsupported repetition and oversized programs return false,
  clear the runtime count, and expose `graph.error` (legacy objects still render).
- `gX_RendererRaymarch_Graph_Combine` — CPU scalar CSG reference, opcodes 2..7;
  difference is A minus B. Zero smoothing is the hard operator; invalid or
  nonfinite inputs return NaN. See [Raymarch](raymarch.md) for node encoding.
- `gX_RendererRaymarch_Object_Type_Set`, `Object_Scale_Get/Set`, `Object_Rotate`,
  `Object_Remove`, `Object_ToWorld` — pure SDF authoring commands. Type changes
  reset dimensions only; scale preserves basis directions; rotations are XYZ
  world-axis degree deltas. Removal compensates slot-dependent yaw and ToWorld
  inverts the stored SDF basis for matching proxy positions. Invalid commands
  fail without mutation; invalid/singular ToWorld returns zero/object center.
- `gX_Renderer_*` — module dispatch internals
- `gX_Renderer_RaymarchDepth_Set` — transient mode 0=off, 1=post-effects opaque
  visibility, 2=shared HDR depth before effects; restores layer
  routing and module flags when disabled, resets on scene changes.
- Sample-scene renderers: `gX_RendererFractal_*`, `gX_RendererGenerate_*`,
  `gX_RendererLissajous_*`, `gX_RendererOscillo_*`, `gX_RendererSpectrum_*`,
  `gX_RendererTeletext_*`, `gX_RendererWireframe_*`, `gX_RendererWS2D_*`,
  `gX_RendererClock_*`, `gX_RendererBG_*` / `gX_RenBG_*`, `gX_WS2D_*`
- `gX_Background_*` — background polisher helpers
- `gX_Analog_*` — analog renderer internals (NTSCPAL, VHS, legacy shaders,
  row-scanline FFT lab with CPU oracle, GPU compute and shared chroma);
  `gX_TextWriter_*` — textwriter internals (tags/effects/ruby, choice
  collection: `<option line='N'>` entries fill the writer list on
  load/next/jump, `SelectChoice` jumps; TXT load/save with the shipped-text
  harness guard; `gX_TextWriter_LoadFont(path, charset)` loads a caller-owned
  custom TTF with the bounded CJK-aware glyph set plus optional UTF-8 charset
  glyphs) —
- `gX_Showcase_*` — interactive demo controller (--showcase): orbit camera,
  effect hotkeys, model focus, HUD legend, serializable camera state
- `gX_ConsoleState_*` — gX-240 save slots (cartridge id, video profile and
  orbit camera in `save/console_slot_N.json`; save/describe/load)
- `gX_ConsolePlayback_*` — gX-240 playback clock: active/paused/input-blocked/
  simulating, simulation delta/time, 2x/4x/8x fast-forward, single 1/60 s step
  and OSD label. UI/OSD/audio keep real time; loads reset playback.
- `gX_Compositor_*` — layer compositing (blend modes per layer)

## gui

- `gX_GUI_Load/Unload/Update/Draw`, `gX_GUI_Handle_Back` — lifecycle,
  canvas system, and keyboard/gamepad Back routing
<!-- //ai: shared native console feedback used by save/load callers. -->
- `gX_GUI_ConsoleOSD_Notify(slot, message)` — transient gX-240 slot feedback;
  ignored outside console/cartridge sessions. Native status draws actual render
  dimensions and presentation mode, auto-hides, and respects idle blanking.
- `gX_GUI_Builder_*` — immediate widgets (Rect, Color, Text, Button,
  Slider, CheckBox, DropDown, Radio, Scroll, Toggle...)
- `gX_GUI_Element_*` — 15 element sub-modules (rect, color, text, texture,
  model, shader, sound, animation, attribute, data, layout, shape,
  textinput, timer)
- `gX_GUI_Element_Resource_Resolve(type, path, cache)` plus
  `gX_GUI_Element_Shader/Texture/Model_Resolve(element)` — re-bind a GUI
  element to its live resource-manager slot from the stable path; call before
  draw after heap growth instead of caching the returned pointer.
- `gX_GUI_Canvas_*` — canvas boxes, buffers, composites; `clipRect` is a
  logical top-left clip shared by picking, focus admission, scroll-list input
  and flat/direct/SDF paint, with `gX_GUI_Canvas_ClipContainsPoint` /
  `gX_GUI_Canvas_ClipOverlapsRect` providing the positive-area half-open clip
  predicates;
  `gX_GUI_Focus_Admitted` shares focus admission, modal close validates the
  saved element generation, `gX_GUI_Builder_Widget_ScrollList_InvalidateCanvas`
  drops one canvas's scroll geometry on rebuild while `gX_GUI_Builder_Widget_ScrollList_CancelCanvas`
  cancels active drag capture on teardown, and renderer-direct drawing includes
  the active modal above the menu <!-- [ai: idea=GX-I304, reason="document shared clip and focus/scroll/modal contracts"] -->
  <!-- [ai: idea=GX-I335, reason="document scroll drag teardown cancellation, slider transforms and Settings dirty baseline"] -->
- `gX_GUI_Style/CSS/Markup` — theme.json + css + markup templates;
  `gX_GUI_Markup_Load/Validate/Preflight` reject totals over 128, nesting
  beyond 8 containers, or more than 32 children per node before a reload
  clears a canvas; `gX_GUI_Markup_Build` reports build success and the
  registered-markup template stages replacement (keeping prior controls on
  rejection). `gX_MarkupElement` carries optional authoring fields for
  description, text layout/color/flags, transform scale/angle, state/render
  bitmasks, margins/flex, tag and corner radius; presence flags
  (`textPresent`, `transformPresent`, `statePresent`, `renderPresent`,
  `colorPresent`, `extrasPresent`) keep explicit false/zero/empty values
  lossless while old markup retains defaults. Container layout properties
  (`display`, `justify`, `align`, `gap`, `paddingTop/Right/Bottom/Left`,
  `wrap`) round-trip with default-skipped fields; canvas root `markupCss` and
  `markupScript` retain authored paths even when a stylesheet cannot load;
  `gX_GUI_Markup_OnClickInfo` recovers an authored handler/script from a live
  markup callback; `gX_GUI_Markup_ReplaceRegistered` performs a transactional
  rebuild only when the expected path matches the registered markup source and
  the target canvas slot is live (`USED`); `gX_GUI_CSS_GetSheetPath` exposes a cached sheet path; and
  builder texture/shader path fields keep missing resource paths stable so
  editor saves can preserve them
- `gX_GUI_Template_*` — registry (Example/Demo/Demo2/Scene/EscapeMenu/
  Message/DebugDisplay); `gX_GUI_Template_Lab_RequestClose`,
  `gX_GUI_Template_Lab_RequestActiveClose` and `gX_GUI_Template_Lab_FlushPending`
  defer and generation-validate MaterialsLab/ShaderLab closure until after
  canvas dispatch, cancel queued opens closed before Make drains, and
  `gX_GUI_Handle_Back` routes Escape/East through the same request;
  `gX_GUI_Template_TitleGX_RequestExtrasFocus` defers EXTRAS card focus
  restoration until TitleGX rebuilds and publishes the current card slot
  <!-- [ai: idea=GX-I307, reason="document deferred lab teardown API"] -->
  <!-- [ai: idea=GX-I334, reason="document queued close and deferred EXTRAS focus API"] -->
- `gX_GUI_OnClick` / `gX_Widget_*` — click callbacks
- `gX_GUI_AddMake(templateID, canvasIndex)` — rebuild a canvas
- `gX_GUI_Trace_*` — opt-in `GX_GUI_TRACE=1` audit readout (interaction
  events + per-build element maps) for the scripted GUI gates
- `gX_ColorPicker_*` — color-picker widget internals; `gX_UI_*` — layout
  debug panels (rulers/state panels)

## audio

- `gX_Audio_Init/Close` — device lifecycle; volume/pan
- `gX_Synth_*` — procedural FM/ADSR synthesizer (per-voice filters ride the
  shared TPT core from `src/audio/filter.h`; full-range cutoff): voices,
  patches,
  presets (Load/Save — full global state incl. oscillator/LFO/FM
  defaults), wavetable gen/file-load/file-save (`gX_Synth_WT_Generate`,
  `gX_Synth_WT_LoadFile` / `gX_Synth_WT_SaveFile` — raw float32
  1..2048 samples, 0/1 status; saves refuse shipped fixture paths under the
  harness guard), arpeggiator, delay, portamento; scope snapshot
  `gX_Synth_Scope_Count`/`gX_Synth_Scope_Snapshot` for the synth lab,
  lissajous/oscillo/spectrum renderers and script read-outs (coherent
  seqlock publication; readers never touch the callback ring).
  `gX_Synth_TunedFrequency`
  converts an A4 reference (440 default) and semitones-from-A4 into an
  equal-tempered frequency; invalid/non-finite references fall back to 440. `gX_Synth_Update` (per-frame
  driver: arp/sequencer ticking + lazy mixer attach/detach),
  `gX_Synth_Render` (offline stereo core shared by the raylib mixed
  processor and the unit tests), `gX_Synth_IsAttached`. Output is muted by
  default (`GX_SYNTH_MUTE=0` or `gX_Synth_SetMuted(0)` opens it); the
  engine and scope keep running while muted.
- `gX_Music_GetLength/GetTimePlayed` — streamed music queries
- `gX_OPX_*` — the 8-operator phase-modulation FM engine
  (`src/audio/opx.{h,c}`), separate from the demo synth: 8 sine operators
  per voice (own ratio, level, detune, self-feedback and ADSR), a fixed
  data-driven algorithm table (8 routings — `gX_OPX_AlgorithmCount/Name` +
  the `gX_OPX_AlgorithmRouting` readout; every modulator has a lower index
  than its target, so one forward pass evaluates the graph),
  `gX_OPX_NoteOn/NoteOff/NoteOff_ID/AllNotesOff`, default/operator surface
  (`gX_OPX_SetDefault*` for new notes, `gX_OPX_SetOperator*` for sounding
  notes), `gX_OPX_SetPan/MasterVolume`, offline core `gX_OPX_Render`
  (shared by the raylib mixed-processor adapter and the unit tests) and
  `gX_OPX_Update` (lazy attach/detach) and the JSON preset round trip
  (`gX_OPX_Preset_Save/Load` in `opx_schema.c`; resource paths refused under
  the harness guard). Output rides the synth bus and starts muted
  (`GX_OPX_MUTE=0` or `gX_OPX_SetMuted(0)` opens it).
- `gX_Pad_*` — the layered ensemble pad engine (`src/audio/pad.{h,c}`;
  per-voice filter on the shared TPT core):
  three detuned saw/tri layers per voice (`gX_Pad_Layer`: waveform,
  detuneCents, level, pan, driftRate/driftDepth), long ADSR, a per-voice
  resonant filter (`gX_Pad_SetVoiceFilter`, LP/HP/BP) with a slow filter
  LFO, an engine-level stereo `gX_Pad_SetChorus` and `gX_Pad_SetWidth`
  over the layer pans. Defaults→note and sounding-voice edit surfaces,
  `GX_PAD_MUTE` (default muted, `gX_Pad_SetMuted`), offline core
  `gX_Pad_Render` + `gX_Pad_Update` (lazy attach/detach) and the JSON preset
  round trip (`gX_Pad_Preset_Save/Load` in `pad_schema.c`; resource paths
  refused under the harness guard) — see `docs/audio.md`.
- `gX_Audio_Reverb_*` — heap-lazy reverb (allocates on first enable);
  `gX_Audio_Reverb_Process` is the device-free stereo core (damping is a
  one-pole absorbtion on the recirculating tap — the parameter used to be
  stored but ignored), `gX_Audio_Reverb_Clear` drops the tail
- `gX_AudioSFX_*` — procedural one-shot SFX pool
  (`src/audio/sfx.c`): `gX_AudioSFX_BuildWave` (pure, deterministic
  variant synthesis: thud/clack/metal/arc/click) + `gX_AudioSFX_WaveFrames`,
  `gX_AudioSFX_Play` (3D position/volume/pitch, bus-scaled, rate-limited,
  copies per variant so bursts overlap) and the pool lifetime; used by the
  sandbox's impact/tool audio
- `gX_Audio_Reverb_*` / `gX_Audio_Bus*` — mixer buses
  (`GX_AUDIO_BUS_MASTER/MUSIC/SFX/SYNTH`): `gX_Audio_BusSetVolume`/
  `BusGetVolume`/`BusGain` scale every gX playback path (registry sounds,
  one-shots, 3D/SFX, music, synth). Master is raylib's device master
  (0..2); the rest are 0..1 gains. `gX_Audio_Sound_PlayBus` plays a
  registry sound through the SFX bus; `gX_Audio_SetMuted`/`IsMuted` is the
  global playback mute (`GX_AUDIO_MUTE=1` for quiet audits)
- `gX_Audio_Filter_*` / `gX_Audio_MasterFilter_*` — the shared TPT/ZDF
  state-variable filter (`gX_Audio_Filter_Set/Prepare/Step/Process/Reset`;
  cutoff normalized to Nyquist so the whole 0..1 range is usable) and the
  engine-level master filter on the final mix (`MasterFilter_Set/Init/
  Unload/Update` — the Update keeps the processor at the mixed-chain tail
  as the engines attach lazily; persisted with the settings and exposed to
  scripts as `Audio_SetMasterFilter`/`Audio_GetMasterFilter*`)
- `gX_Audio_*` — full family: Init/Close, SoundGet/SoundRegister/SoundPlay,
  Update, Gen_Play (procedural SFX), Play3D (pitch-aware `Play3DEx`),
  Music; `gX_BackendAudio_*` — audio backend shim (`--disableAudio`
  actually skips the device)
- `gX_AudioStream_*` — custom audio streams (wrappers)

## resource

- `gX_ResourceManager_*` — typed heaps (font/model/music/shader/sound/
  texture), `gX_ResourceSlot_*` registry
- `gX_RMHeap_Load/CheckElseLoadFileName` — load-or-404 fallback chain
- `gX_Resource_Load*` — on-demand loading (defaults preloaded in
  `loaddefaults.c`; broken refs pruned at compression P2)

## camera / input (standalone modules)

- `gX_Camera_*` — camera modes (FREE/FIRSTPERSON/THIRDPERSON/TOP/ORTHO),
  orbit and one-shot view requests (`gX_Camera_Request_View`)
- `gX_Camera_Request_View` — one-shot authored/save-state view request; the
  next scene response applies it after the per-scene camera reset.
- `gX_Bind_*` — per-scene input binds; `gX_Input_*` — raw
  keyboard/mouse/gamepad state (input.c), including D-pad axis synthesis for
  digital pads; F4 exit + ESC-cancel handling; `gX_AI_Input_Synth` feeds
  scripted keyboard/mouse events to ImGui;
  `gX_Input_Action_Pressed` and `gX_Input_BackActionPressed` resolve captured
  Confirm/Cancel/Menu bindings for native actions (Escape recovery), and
  `gX_Input_Bind_ApplySettings` re-applies persisted keyboard slots
  <!-- [ai: idea=GX-I308, reason="document mapped native action binding helpers"] -->
- `gX_Cursor_*` — cursor state machine (input.h): UI (visible/free) vs
  captured (hidden/locked), owner stack with priorities
  (`gX_Cursor_Push(state, owner, priority)`, `Pop`, `SetDefault`, `Reset`),
  scene resets, Insert toggle; `GX_CURSOR_TRACE=1` logs transitions. The
  audit-window and automated-run guards keep the OS pointer visible
- `gX_Key_IsPressed/IsDown` — edge/held query via `gX_Keys` enum

## headless input (GX_AI_INPUT)

- Syntax: `"t click x y; t drag x1 y1 x2 y2 ms [R|X|Y|Z|RX|RY|RZ|CTRL+R|CTRL+RX|CTRL+RY|CTRL+RZ|CTRL+X|CTRL+Y|CTRL+Z]; t move x y ms; t key code [shift] [ctrl]"`
  (up to 16 actions; `t` = wall-clock seconds, coords = window px, key uses
  the gX_Keys enum value; shift/ctrl are optional 0/1 modifiers).
  `move` parks button-up (pre-position: clicks route by last-frame hover).
- Native input parity: scripted key Shift/Ctrl modifiers reach the native
  keyboard state for that action frame without leaking into the next action;
  key-only virtual input does not replace the native mouse position with stale
  virtual mouse fields.
- Engine mouse owns game coords (`Update_Mouse` maps once via the live
  viewport); scripts author window px (mapped on write). While a script
  runs it owns the cursor (idle frames park at last script pos).
- ImGui bridge: synth pos via events + left button edges, timed key events,
  and optional drag chord events (posted after `rlImGuiBegin`); the backend mouse
  poll is suppressed while scripted. Headless has no OS focus: mouse scripts
  may need an initial focus click; key-only actions also reach ImGui navigation
  and editor shortcuts.
- Related hooks: `GX_TOOLS_SELECT=<idx>`, `GX_TOOLS_CLOSE=<frame>`,
  `--ai-screenshot-after N`.

## scene

- `gX_Scene_Load/Unload/Update/Draw` — dispatcher; `gX_Scene_IsSupported`
  reports whether `masterIndex` has a dispatcher response (used by agent
  `scene.switch` validation)
- `gX_SceneTitle_*` — title demo (gradient + gX text)
  classification and the 32×48 teletext page builder
- `gX_SceneBattle_*` — native tactical battle arena + HUD; bounded grid,
  actor-owned three-member party/controller IDs, independent real-time ATB and
  cooldowns, optional control transfer, movement/facing, and a GL-free two-wave
  runtime (`Runtime_Init/Update/ConfirmAction/ConfirmActorAction/IsActorReady/
  GetControlledActor/SetControlledActor/SetActorController/SelectTarget/
  MoveActor/TurnActor/MovePlayer/TurnPlayer`). Party AI companions autofight;
  deterministic hostile profiles expose cached per-enemy telegraphs through
  `Runtime_GetEnemyIntent`. Target routing, spell selectors, guard/item rules,
  wave outcomes, bounded actor-indexed impact history, transient Polisher
  tuning, and pure grid/queue helpers remain headless-testable.
- `gX_Scene_*` — dispatcher sub-API (Load/Unload/Update/Draw helpers)
- `gX_SCENES` / `SCENE_RENDERER_STAGE` — scene-mode enum includes the
  GX-I292 stage compositor mode (Background titlecard layer + transparent GFX
  compositor layer + embedded PostProcess; used by
  `resources/script/demo/stage_compositor.as`)
- `gX_ScenePhysics_*` — rigid-body props + ragdoll sandbox (`--physics`): shared-world
  bodies, staggered spawn, mouse drag/spawn/delete, `T` ragdoll / `R` reset keys;
  props and limbs render through the GFX renderer (`GX_PHYSICS_PROPS`,
  `GX_PHYSICS_RAGDOLLS` set the counts), impact sparks drive the GPU particle
  emitters from contact events, ragdoll bones join the EM/thermal appliers
  (`gX_ScenePhysics_RagdollRegister`/`Unregister`), `K`/`GX_PHYSICS_DEBUG`
  draws the collider/contact debug overlay, joint rigs exercise the
  constraint family (hanging chain, hinged door, motorized windmill, slider
  rail — all mouse-draggable; `GX_PHYSICS_JOINTS=0` skips;
  `gX_ScenePhysics_BuildJointRigs` is the headless-test entry), contact
  materials (element friction/restitution via
  `gX_ScenePhysics_MaterialForElement`, steel/tissue/ground conventions,
  `GX_PHYSICS_MATERIALS=0` opts out), a walled water pool driven by
  `gX_PhysicsFluid_*` (buoyancy, drag, splash entries; `P` toggles,
  `GX_PHYSICS_WATER=0` skips; `gX_ScenePhysics_BuildWater` is the headless
  entry), a bar-magnet row with `gX_PhysicsEM_SetDipole` moments (`N`
  toggles the forces, `GX_PHYSICS_MAGNETS=0`/`=1`;
  `gX_ScenePhysics_BuildMagnets`/`SetMagnets` are the headless entries),
  iron test pieces registering their element susceptibility so the forces
  pull them in, a conveyor belt strip carried by the wrapper's surface
  velocity (`GX_PHYSICS_BELT=0` skips; `gX_ScenePhysics_BuildBelt` is the
  headless entry), kinematic movers — a driven lift platform (vertical
  sine) and a spinning turntable carrying payload crates
  (`GX_PHYSICS_MOVERS=0` skips; `gX_ScenePhysics_BuildMovers`/
  `DriveMovers`/`SpawnPayload` are the headless entries), balance posts —
  three identical planks whose top-heavy / centered / bottom-heavy mass
  centers decide the same tilt test (`B` re-poses and releases them,
  `GX_PHYSICS_COM=0` skips; `gX_ScenePhysics_BuildBalancePosts`/
  `NudgeBalance` are the headless entries), a hinge2 rover — a four-wheel
  cart on cylinder wheels (steered front wheels locked in the spawn pose,
  front-wheel drive, suspension lean) that laps the open floor
  (`GX_PHYSICS_ROVER=0` skips; `gX_ScenePhysics_BuildRover` is the
  headless entry) with standing cylinder props in the grid mix, a break
  target — a board welded to a gantry by a fixed joint whose feedback the
  scene polls; hits above the break force snap it and `R` rewelds
  (`GX_PHYSICS_TARGET=0` skips; `gX_ScenePhysics_BuildBreakTarget`/
  `UpdateBreakTarget` are the headless entries), a piston pump (a vertical
  plunger on a piston joint, square-wave driven with a rotation motor;
  `GX_PHYSICS_PUMP=0` skips) and a heightfield terrain mound past the
  belt's far end (`GX_PHYSICS_MOUND=0` skips; `BuildPump`/`DrivePump`/
  `BuildMound` are the headless entries), a tuning
  surface (`gX_ScenePhysics_Tuning_*`:
  defaults/live apply/JSON presets under `resources/tools/physics`;
  `--physics-editor`, `GX_TOOLS_OPEN=physics` or an EXTRAS card opens
  `src/tools/physics/physics_editor.cpp`; `GX_PHYSICS_PRESET=<json>` seeds a
  run) with a toolgun mode (its Toolgun button or `GX_TOOLS_TOOLGUN=1`)
  whose aims resolve through `gX_ScenePhysics_AimAtModel` and whose tools
  are the `ToolGrab`/`ToolRemove`/`ToolPin`/`ToolUnpin`/`PinCount`/
  `SetToolMode` surface (trigger pulls play a procedural tool tick), an
  impact-audio layer (queued contacts play the procedural SFX pool at the
  contact point — energy drives level/pitch, charge selects the arc,
  desaturated bright tints and hot bodies ring metal; `GX_PHYSICS_SFX=0`
  or the tuning's `sfx` toggle disables;
  `gX_ScenePhysics_ImpactSoundMap` is the pure mapping and
  `SetSFXEnabled`/`IsSFXEnabled` the live toggle), and
  `gX_Ragdoll_*` is the
  humanoid rig
  (create/destroy, T-pose reset, enable/disable, bone/joint queries; bones
  run at tonne-convention sim mass with the nominal kg kept for the thermal
  and impact-FX registries)
- `gX_ScenePhysics_Cartridge_Apply` — deterministic particle cartridge entry:
  rewinds sandbox content, installs the authored overview camera and marks
  camera ownership before the scene response.
- `masterIndex` switch via `gX_MainData_Switch`, subsystem
  `masterIndexSwitchResponse`
- `gX_SceneSynthVis_*` — playable synth visualizer scene (`--synthvis`,
  gameX port): the physical key rows (white `Z X C V B N M , . / Q W E R`,
  black `S D G H J 2 3 5 6 7`) drive `gX_Synth_*` notes; the scene composites
  the renderer's oscillo/lissajous/spectrum module RTs into `renderer.canvas`
  and the GUI keyboard canvas lights the held keys. Park silences notes on
  scene exit; `GX_SYNTHVIS_AUTOPLAY=1` holds a demo arpeggio for captures.

## main

- `gX_Parse` — CLI flags (--scene, --test-only, --logLevel/--log-level with
  named thresholds or 0-13, --module, ...)
- `gX_Module_*` — dynamic module host (Route A; `docs/dynamic_modules.md`):
  `Load` (dlopen `gX_Module_Entry`, ABI handshake, registration),
  `LoadConfigured` (explicit `--module <path.so>` or `GX_MODULE=a:b`; default
  builds never scan `modules/`, implicit discovery requires development-profile
  `-DGX_PROFILE=development -DGX_MODULE_AUTOLOAD=ON`), `Update` / `Draw` /
  `SceneEnter` / `SceneExit` (registry
  iterators called unconditionally by the loop), `PreUnload` / `Unload`
  (shutdown callbacks; handles never `dlclose`d), `ExitCode` (max of module
  getters drives the process exit), `AnyLoaded` / `ToolsAvailable`, and the
  kernel interop `MarkupClick` / `MarkupEnsure` / `ToolsDraw` / `OverlayOpen`
  / `OverlayDraw` (module-provided handlers for markup onclick, companion
  scripts, the debugger panel and the console overlay). The dev-only
  `GetAgentProvider` (declared under `#ifndef GX_LEAN_RELEASE`) returns the
  first structurally valid active module slot's optional
  `gX_Module_AgentProvider` pointer in module load order, skipping absent,
  old-ABI, wrong-size, wrong-name or incomplete declarations so an invalid
  declaration cannot mask a later valid provider (NULL when none); a module may
  export `const gX_AgentProvider *gX_Module_AgentProvider(gX_I0)`, which the
  host resolves after the ABI handshake, ignores when absent and clears on
  unload (`docs/dynamic_modules.md`). The host ties the dynamic command snapshot
  to the provider pointer (identity change clears the old snapshot before
  refresh; new-provider refresh failure leaves no stale commands; same-provider
  failure keeps the previous valid snapshot; absent/unloaded clears it). This
  adds no `gX_Module_Host` field, no `GX_MODULE_ABI_VERSION` bump and no
  export-list entry. `GX_MODULE_MAX` is `8`; dev-only read-only introspection
  `InfoCount`, `InfoName` (path basename) and `InfoFlags` (`GX_MODULE_FLAG_*`
  registered-callback bits) inspect active slots in load order via pointer
  checks only (GX-I341, `#ifndef GX_LEAN_RELEASE`). The export list
  (`modules/module_exports.txt`, `make module-exports`) is the ABI —
  append-only within `GX_MODULE_ABI_VERSION`.
- `gX_DevCube_*` — module-local 60 Hz phase helper (`PhaseTicks`,
  `PhaseSeconds`) shared by `gx_devcube` and its headless test; see
  `docs/dynamic_modules.md`.

## scripting (gx_shell dynamic module)

Build with `-DGX_USE_ANGELSCRIPT=ON` (`make check-scripting`), which now
builds the `gx_shell.so` dynamic module instead of a second exe; the default
build compiles no scripting code and the lean payload is unchanged, and the
shell args warn without a module. The shell contract, behavior guarantees and
the not-in-slice list live in `docs/scripting.md`.

- `gX_Scripting_*` — host lifecycle + script heap: `Load` / `Unload` /
  `Update` (engine, heap, per-frame execution, hot-reload watch,
  virtual-input merge), `AddScript` / `AddScriptWithLibs` / `GetScript` /
  `RemoveScript` / `RemoveAllScripts` (failed add cleans up its partial slot),
  `RegisterHook` / `TriggerHook`
  (named callbacks; `Hook("scene_enter", Func)` scene wiring; `Hook_RemoveAll`
  with NULL removes all hooks and unloading/discarding a script module removes
  its hooks before discard),
  `GetActiveVirt`, `CheckReload`, `RunFunctionByName` / `IsLoaded` /
  `EnsureLoaded` / `FireEvent` (companion-script dispatch on fresh contexts;
  markup `onclick`) and the `State_*` KV store surviving hot-reload; `Unload`
  skips its automatic state save in agent modes for slice-5+ `gx_shell`
  (`ScriptSaveState` stays explicit; an older pre-slice-5 shell module may
  still auto-save inside its own unload)
- `gX_Script_*` — script file/module/context lifecycle: `Load` / `Unload` /
  `Compile` / `Execute` / `Reload` (hot-reload preserves the path across the
  struct reset; ordinary non-provider reload keeps prior restart semantics with
  `execute=true`, including completed one-shots, while provider-owned scripts
  reload transactionally and stay compile-only; modules use unique internally
  generated names `gx_script_<monotonic serial>` while `name` stays the display
  basename; the gameX original silently lost the path). Compile-only provider
  compilation defers global initialization (`asEP_INIT_GLOBAL_VARS_AFTER_BUILD`
  0, saved/restored around `Build`) so no script code runs at load/validation;
  globals initialize lazily on the first guarded invocation (`ResetGlobalVars`
  under watchdog/state snapshot) and failed global init quarantines further
  invocations until reload.
- `src/scripting/provider.cpp` / `gX_Module_AgentProvider` — optional
  `gx_shell` agent script provider (`GX_USE_ANGELSCRIPT=ON` module only):
  `AgentCmd_<suffix>(const string &in argsJson)` commands; `script.load`
  compile-only transaction (no global initializers/`main()` during load,
  rejected scripts included; provider-owned slots separate from ordinary
  scripts); unique module names avoid ownership collisions; transactional hot
  reload re-admits the root, compiles/validates a candidate module before swap,
  keeps the previous valid module/commands/invocations on admission/compile/
  validation failure, removes old-module hooks on success and stays
  compile-only; fresh-context per-call invocation revalidates target commands
  and uses a watchdog guard covering nested hooks, per-line wall-clock sampling
  and a separate line budget (defaults 200 ms / 100000 lines; dev/test env
  overrides `GX_T_AGENT_PROVIDER_TIMEOUT_MS` / `GX_T_AGENT_PROVIDER_MAX_LINES`
  parsed/clamped only outside `GX_LEAN_RELEASE`), aborts active/suspended
  contexts on timeout, restores shell failure/exit/loop state only after
  context cleanup/destructors with the guard active, and returns sanitized
  path-scrubbed errors; provider load/reload/watcher logs emit basenames/generic
  text rather than canonical paths. Describe output is deterministic, sorted,
  capped at 16 and built as valid UTF-8 (descriptions <=160 bytes on codepoint
  boundaries); provider details/results use strict UTF-8/NUL-free JSON with raw
  and canonical compact serialization <=32 KiB; see `docs/scripting.md` and
  `docs/agent_protocol.md`
- Shell surface (script-visible): math/Print/Sleep, `Assert*`/`Fail`/`Quit`,
  key/mouse state + `KEY_*`, virtual input (`GUIClick`/`GUIClickElement`/
  `GUIKey`/`GUIDeactivateVirtualInput`), GUI/DOM queries (`GUIFindElement`,
  element name/text/rect/state getters, `GUIAssertTextContains`), `Vec3`,
  `Hook`/`TriggerHook`, `SwitchScene`, render scale, screenshot, state KV
  (`ScriptSaveState`/`ScriptLoadState` file persistence), script list +
  debugger (`ScriptCount`, `ScriptGetPath/Name`, `DebugToggleBreakpoint`,
  `DebugContinue/Step/StepOver/StepOut`, `DebugIsPaused`, `DebugGetLine`);
  boot scan (`resources/script/*.as`, `GX_SCRIPT_SCAN`/`GX_SCRIPT_DIR`) and
  mod scan (`custom/*/script/*.as`, `GX_SCRIPT_MOD_DIR`)
- `gX_Tools_OpenScript_Runtime` — scripting debugger panel
  (`--script-editor`, `GX_TOOLS_OPEN=script`; opt-in build)
- `gX_TourCamera_*` / `gX_TourGfx_*` / `gX_TourAudio_*` /
  `gX_TourBackground_*` / `gX_TourSynth_*` / `gX_TourOPX_*` /
  `gX_TourPad_*` / `gX_TourTextWriter_*` /
  `gX_TourOverlay_*` / `gX_TourRaymarch_*` / `gX_TourPostProcess_*` — tour API
  registration (`*_Register`; camera + keyframe rail, gfx flags/settings/
  models/lights, music + beep, the background param surface with
  presets/transition, synth notes/patches/arp/sequencer, textwriter files/
  lines/reveal/fonts/tagged draws, the overlay paint list, raymarch params/
  objects/presets, postprocess chain/feedback/inject); called by the
  shell's `RegisterAll`, and the
  module exposes the script-facing `Camera_*`, `Gfx_*`, `Model_*`, `Light_*`,
  `Music_*`, `Sound_Beep`, `Background_*`, `Synth_*`, `TextWriter_*`,
  `Overlay_*`, `Raymarch_*`, `PostProcess_*`, `Time_GetDeltaTime` names

## console (opt-in shell build)

- `gX_Console_*` — developer console: `Init`/`Uninit`, `Update` (F10 toggle +
  one-shot `GX_CONSOLE_EXEC` batch), `Draw` (ImGui panel), `SetOpen`/`IsOpen`,
  `AddLog`/`Clear`, `Execute` (built-in dispatch + AngelScript one-liner
  fall-through), log/history accessors. Opened by `--console`, toggled by F10
  (`input.consoleKey`); built-ins: `/clear /help /history /scene /scenes
  /msg /echo /time /stats /ls /reload /exec /run /scripts /state`.
  One-liners run as throwaway modules via `gX_Console_ExecScript`
  (`src/console/console_exec.cpp`). Compiled into `gx_shell.so`
  (`GX_USE_ANGELSCRIPT=ON`).
- `gX_Scripting_Shell_*` — assert failure count + requested exit code
  (`gX_build --script gate.as` returns non-zero on failed asserts)

## tools (ImGui suite, deterministic editor chrome)

<!-- [ai: idea=GX-I338] agent protocol slices 1–5 add local socket/named-pipe transport and optional script provider. -->
<!-- [ai: idea=GX-I339] read-only resources and editor.state observe queries and tools availability metadata. -->
<!-- [ai: idea=GX-I340] bounded command audit ring and audit.recent query. -->
<!-- [ai: idea=GX-I341] runtime modules query and module slot introspection accessors. -->
- `gX_Agent_*` — dev-only agent protocol (`RunEarly` / `RunRuntime`, plus
  `ChannelStart` / `ChannelStartLocal` / `ChannelUpdate` / `ChannelStop` for
  the live `--agent-stdio` and `--agent-socket` transports and
  `SetCapability` for `observe`/`author` tiers) implementing schema-1 JSON
  command files, read-only `--agent-query` queries (including runtime
  `resources` resource-manager slots/entries and `editor.state` tool, editor,
  host and modal snapshots with safe relative-or-basename resource names,
  additive `tools[].available`, bounded in-memory structured command audit via
  `audit.recent`/`GX_AGENT_AUDIT_CAPACITY` 32, and runtime `modules` loaded-slot
  hook-flag snapshots), JSONL responses/events,
  channel subscriptions and typed channel-only author actions (`scene.switch`,
  `settings.set`, plus optional provider `script.load` / dynamic
  `script.<suffix>`; `--agent-file`, `--agent-out`, `--agent-stdio`,
  `--agent-socket`, `--agent-capability`; `GX_AGENT_DEFER` marks runtime
  deferral). `ChannelStartLocal(const gX_I8 *endpoint)` binds a local POSIX
  Unix-domain stream socket or Windows named pipe after endpoint validation
  (parent directory owned by the effective uid and not group-/world-writable on
  POSIX, or owner-only pipe DACL on Windows; stale-socket cleanup without
  removing live/unrelated endpoints; a private sibling lock file with an
  advisory lock serializing concurrent POSIX startup across endpoint
  inspection/bind/listen so a second starter fails closed), caps clients at
  `GX_AGENT_LOCAL_MAX_CLIENTS` (4), uses bounded 64 KiB per-client outboxes and
  a shared fair 8-request/frame round-robin budget on the single main thread (no
  I/O/worker threads; the local log tap appends events to eligible clients'
  outboxes and `ChannelUpdate()` flushes sockets on the main thread, never
  writing a socket from the tap). Startup failure returns nonzero;
  `ChannelUpdate`/`ChannelStop` dispatch the active transport. Per-client EOF
  (half-close drains the final buffered request and flushes that client's
  output before closing it), write failure or outbox overflow closes only that
  client without stopping the engine, and malformed requests return structured
  errors without closing the client; reconnects receive a fresh `ready`. A
  client `shutdown` exits cleanly and removes the owned socket. Request
  validation rejects raw/escaped NULs, unpaired UTF-16 surrogate escapes (valid
  pairs decode to UTF-8), embedded-NUL object keys and explicit null arguments,
  and recursively validates parsed request lines/command files/provider result
  trees (byte length == `strlen`, valid UTF-8, no unpaired surrogates; invalid
  request/file -> `invalid_json`, invalid result -> `invalid_result`); effective
  `capabilities` report transport-aware `read_only`/`writable` plus active
  `transport` and `limits.max_clients`, `ready` carries the matching
  `transport`, stdio `ChannelStop` returns `1` after a failed stdout write, and
  agent modes never auto-save Settings or trigger the automatic script-state
  save on unload for slice-5+ `gx_shell` (an older pre-slice-5 shell module may
  still auto-save script state in its own unload; explicit `ScriptSaveState()`
  stays explicit); see [`agent_protocol.md`](agent_protocol.md). Slice 5 adds
  the optional `gx_shell` script provider: `src/tools/agent/agent_protocol.h`
  defines the dev-only (`#ifndef GX_LEAN_RELEASE`) provider ABI —
  `GX_AGENT_PROVIDER_ABI` (1), `GX_AGENT_PROVIDER_MAX_COMMANDS` (16),
  `GX_AGENT_PROVIDER_MAX_SCRIPTS` (8),
  `GX_AGENT_PROVIDER_MAX_RESULT_BYTES` (32768),
  `GX_AGENT_PROVIDER_MAX_SCRIPT_BYTES` (262144),
  `GX_AGENT_PROVIDER_MAX_SCRIPT_PATH` (256),
  `GX_AGENT_PROVIDER_MAX_ARGS_BYTES` (8192), statuses
  `GX_AGENT_PROVIDER_OK/FAILED/TIMEOUT/UNAVAILABLE/TOO_LARGE`,
  `gX_AgentProviderCommand` and `gX_AgentProvider` (`abiVersion`,
  `structSize`, `name` `"script"`, `describe`/`loadScript`/`invoke`, `user`) —
  resolved via the optional module-exported `gX_Module_AgentProvider` and
  `gX_Module_GetAgentProvider` with no host ABI/export-list change.
  `gX_Module_GetAgentProvider` returns the first structurally valid active slot
  in module load order (skipping absent/old-ABI/wrong-size/wrong-name/incomplete
  declarations so an invalid declaration cannot mask a later valid provider),
  and the host ties its command snapshot to the provider pointer: identity
  change clears the old snapshot before refresh, a failed describe for a new
  provider leaves no stale commands advertised/dispatchable, a failed describe
  for the same provider keeps the previous valid snapshot, and absent/unloaded
  clears it. Static `script.load` and dynamic `script.<suffix>` commands are
  always author + channel-only + runtime-required; `script.load` admits a
  relative-local `*.as` under `GX_SCRIPT_DIR`/`resources/script` (<=256 KiB,
  canonical/symlink containment via `gX_Admission_InRoot`; POSIX roots without
  Windows-style syntax treat `\` literally, Windows roots accept both
  separators with case-insensitive root comparison on `_WIN32` and
  junction/symlink-aware canonicalization; canonical duplicate checks are
  case-insensitive on Windows; Windows path APIs use the active narrow code
  page), compiles only (`execute=false`;
  `asEP_INIT_GLOBAL_VARS_AFTER_BUILD=0` saved/restored around `Build`, no
  global initializers/`main()` run during load/validation even for rejected
  scripts; globals initialize lazily on the first guarded invocation
  (`ResetGlobalVars` under watchdog/state restore), suspended init returns
  `provider_timeout`, failed init quarantines further invocations until reload
  and removes hooks registered during the failed init; `main()` is never
  auto-invoked/scheduled), is idempotent by canonical path for valid existing
  scripts and rejects invalid `AgentCmd_` signatures/names, duplicate commands,
  `shared` functions/types, >16 provider commands, >8 scripts, full-basename
  collisions (case-insensitive on Windows) or paths already loaded outside the
  provider.
  Provider scripts are provider-owned and kept separate from ordinary scripts
  (provider lookups ignore non-provider slots); unique internally generated
  AngelScript module names (`gx_script_<serial>`) while `name` stays the display
  basename prevent basename ownership collisions across ordinary/markup/console/
  reload candidates. Provider hot reload is transactional: it re-runs root
  admission (regular `.as`, <=256 KiB, stored canonical path, no symlink/
  traversal/sibling escape; POSIX `O_NOFOLLOW|O_CLOEXEC` open with fstat and
  bounded read), compiles/validates a candidate module before swapping, keeps
  the previous valid module/commands/invocations on any failure (watcher retries
  on later file change), removes old-module hooks on successful swap and stays
  compile-only; ordinary non-provider reload keeps restart semantics
  (`execute=true`, completed one-shots restart); script-module hooks (including
  bound-method delegates and callbacks registered by global destructors) are
  removed before and after discard, and `Hook_RemoveAll(NULL)` removes all
  hooks. Provider-owned module unload runs under a bounded cleanup watchdog
  guard (engine context callbacks cover internal/destructor contexts) and
  disables auto-GC for the discard, so destructor loops on reload/shutdown are
  bounded and rejected loads cannot collect deferred cyclic garbage.
  `AgentCmd_<suffix>(const string &in argsJson)` returns JSON text; the exe
  serializes optional `args` (<=8 KiB compact JSON, copied before the call) and
  validates strict UTF-8, NUL-free, recursively valid, non-null JSON results
  where both raw bytes and canonical compact plain serialization
  (`JSON_C_TO_STRING_PLAIN`, including slash escaping) fit 32768 bytes.
  Per-call fresh contexts run under a watchdog guard covering nested hook
  execution with per-line wall-clock sampling and a separate line budget
  (defaults 200 ms / 100000 lines; dev/test env overrides
  `GX_T_AGENT_PROVIDER_TIMEOUT_MS` / `GX_T_AGENT_PROVIDER_MAX_LINES`
  parsed/clamped only outside `GX_LEAN_RELEASE`; `Yield`/`Sleep`/loop/nested
  hook suspend -> `provider_timeout`; hook exception -> `provider_error` and
  stops later hook triggers), timeout/failure aborts active/suspended contexts
  and leaves the shared frame watchdog and script `watchdogKilled` untouched;
  exceptions -> `provider_error` with sanitized bounded detail; provider invoke
  revalidates target `AgentCmd_*` definitions and refuses invalid/duplicate
  dispatch. Cleanup timeout/failure overrides a previously selected success
  status. Invocation snapshots shell failure/exit/loop state before
  execution/global init and restores it only after context cleanup/destructors
  with the watchdog guard still active, so `Quit`/`Fail`/assert/`Yield`/
  exceptions from scripts or destructors cannot stop the process, poison the
  wrapper exit code or leave the script `watchdogKilled`; provider error
  details are bounded valid UTF-8 scrubbed out-of-place for POSIX absolute,
  Windows drive, UNC `\\server\share`/`//server/share` and quoted paths with
  spaces; provider load/reload/watcher logs emit basenames/generic text rather
  than canonical absolute paths to agent log subscriptions (ordinary parse-path
  logs keep existing behavior); scripts remain operator-trusted and not
  sandboxed. Provider `describe` labels are sorted/deterministic, capped at 16
  and valid UTF-8 (<=160 bytes on codepoint boundaries, invalid bytes replaced)
  so long multibyte basenames cannot break snapshot refresh. Metadata adds
  `provider`/`available` to `commands` descriptors, `capabilities.provider`
  (`name`/`available`/`commands`/`maxCommands`/`maxScripts`/`maxResultBytes`),
  `limits.max_provider_commands`/`max_provider_scripts`/
  `max_provider_result_bytes`, and `ready.providerAvailable`; early
  `--agent-query` runs before module load so the provider reads unavailable.
  Provider errors are `provider_unavailable`, `provider_error`,
  `provider_timeout`, `invalid_result`, `result_too_large`; observe `script.*`
  requests (including unknown dynamic names) return `capability_denied` before
  catalog lookup, query/file modes return `channel_required`, and without a
  loaded provider live author `script.load` returns `provider_unavailable`
  while unknown author dynamic names return `unknown_command`. Compiled out of
  `GX_LEAN_RELEASE`; default builds compile no script-provider code.
- `gX_Platform_*` — portable process/filesystem shims: `ExecutablePath`,
  `MakeDirectory`, `SetEnv`, `RealPath` (Windows resolves
  junctions/symlinks via `GetFinalPathNameByHandleA` with `_fullpath` fallback),
  `ReplaceFile` and `WriteFileAtomic` (Win32 and POSIX implementations in
  `src/common/platform.h`; these live in `src/common/platform.c` so POSIX
  feature macros stay out of shared headers)
- `gX_Tools_*` — runtime open/close + CLI inits (`--tools`, `--theme-editor`).
  Runtime openers share one guarded exclusive-switch helper: selecting the
  active editor is a no-op, dirty guards veto replacement before teardown, and
  approved switches keep the captured session origin. `gX_Tools_Close_Editor`
  remains the terminal close.
- `gX_Tools_UI_*` — bounded ImGui helpers shared by the standalone editors:
  `PresetList`, `Status`, the typed form/row layer (GX-I194) and
  `AssetPathRow` (path field with optional Load/Save/Refresh callbacks;
  returns a `GX_TOOLS_UI_PATH_*` action bitmask, caller owns the buffer and
  state)
- `gX_EditorHost_*` — always-summonable global host (F9): menu bar, editor
  registry, workspace suites and per-suite layouts. `Toggle`, `SetOpen`,
  `IsOpen`, `Active`, `IsOpenState`, `ActiveState` (pure current-state
  accessors that do not lazily initialize the host, for read-only probes such
  as `agent_protocol`), `Update`, `Draw`; `NoteEditorRequest` consumes a
  remembered startup workspace when an explicit editor opener runs. F9 summons
  the toolbar without auto-opening remembered workspaces, and leaving while an
  editor is active uses the guarded terminal close; switching to `Default`
  ends the captured session. `GX_EDITOR_HOST=1` opens it for captures (and
  restores a remembered selection) and `GX_EDITOR_WORKSPACE=<name>` selects a
  suite explicitly
- `gX_EditorCommands_*` — internal editor command registry (GX-I043):
  `Register`, `Unregister`, `Run`, `Enabled`, `Count`, `At`. Commands are
  copied into a bounded table; menus, buttons and headless probes share IDs.
- `gX_EditorPanels_*` — internal workspace panel registry (GX-I043):
  `Clear`, `Register`, `Count`, `At`, `Find`, `Visible`, `SetVisible`,
  `Toggle`, `Mask`, `ApplyMask`, `Reset`. Panels declare get/set callbacks;
  the host persists visibility as a 32-bit workspace mask. The GFX scene,
  inspector, asset, footer and renderer labs are registered first.
- `gX_EditorInput_*` — internal per-frame input owner (GX-I043): `BeginFrame`,
  `Set`, `Update`, `Owner`, `Reason`, `CapturesMouse`, `CapturesKeyboard`,
  `CapturesText`, `ModalOwned`, `PopupOwned`. Precedence is modal > ImGui >
  native GUI > game; `GX_EDITOR_INPUT_TRACE=1` logs transitions for gates.
  `ModalOwned` covers foreign blocking chrome (the modal stack and global
  report) used to disable editor panels and document menus. `PopupOwned`
  additionally covers any open ImGui popup (menus, combos, color pickers and
  modal popups) for shortcut/canvas-view suppression without disabling a
  popup's own widgets.
- `gX_EditorModal_*` — internal bounded modal stack (GX-I043): `Clear`, `Open`,
  `Close`, `Active`, `Top`, `Count`, `IsOpen`. The top ID is the input owner's
  modal reason; `GX_EDITOR_MODAL_TRACE=1` logs open/close.
- `gX_EditorCloseGuard_*` — internal close-guard registry (GX-I043): `Clear`,
  `Register`, `Unregister`, `CanClose`, `Count`. The host asks once before
  user-facing teardown; an active modal or the first vetoing tool blocks close.
  The registered guards include `gui.document`, `gfx.preset`, `theme.preset`,
  `bg.preset`, `physics.tuning`, `textwriter.doc`, `sky.preset`,
  `wavetable.slot` and `synth.patch`. `GX_EDITOR_CLOSE_TRACE=1` logs vetoes.
- `gX_EditorNotify_*` — internal bounded notification queue (GX-I043): `Post`,
  `Tick`, `Clear`, `Count`, `Text`. The host draws the entries; tools do not
  own a second window or input layer.
- `gX_EditorPicker_*` — internal shared ImGui picker (GX-I043): `Open`, `Draw`,
  `IsOpen`. The caller supplies the item list and accept callback; the picker
  never writes or loads by itself.
- `gX_EditorDocument_*` — internal document/session state (GX-I043):
  `Init`, `SetPath`, `Path`, `MarkDirty`, `ClearDirty`, `Dirty`, `Save`,
  `Load`, `CanClose`. Storage is caller-owned; `Save`/`Load` clear dirty only
  on callback success.
- `gX_EditorPalette_*` — internal Ctrl+P command palette (GX-I043): `Open`,
  `OpenGlobal`. It builds a filtered list from `gX_EditorCommands_*` and uses
  the shared picker; `GX_EDITOR_PALETTE=1` opens it headlessly.
- `gX_Tools_Gfx_LabPanel*` — renderer lab panels: `Mask`, `Count`,
  `Label` (Models/Sky/World/FX/Lights/Render/Water; bit order matches the
  panel list). `GX_GFX_PANEL_LABS=<mask>` pins the mask for captures and the
  host suites persist it.
- `gX_Tools_Editor_*` — GUI-document host adapters (GX-I299):
  `CanSave`/`SaveRequest`, `CanUndo`/`Undo`, `CanRedo`/`Redo`. They dispatch
  the active GUI document's shared save request and canvas-bound history for
  the host File/Edit menus and `editor.save`/`editor.undo`/`editor.redo`
  palette commands. GX-I300 extends the editor with canonical document-path
  save identity, dirty-preserving flat exports, the presence-gated Properties
  serialization contract and scoped ImGui IDs; the internal header-only
  `ToolsUIIdScope` helper in `src/tools/tools_ui_id.h` is editor-only.
- `gX_Tools_RuntimeActive` — any in-app tool open (draw gate)
- `gX_Tools_Toolgun_*` — the shared crosshair/tool mode for in-engine
  editors (open a tool table, step the input each frame, draw the crosshair
  + viewmodel overlay; the physics sandbox adopts it via
  `GX_TOOLS_TOOLGUN=1`/its Toolgun button)
- `gX_Tools_Open*_Runtime` — open the in-app tools from their buttons (the
  GUI editor, theme editor, theme lab, GFX editor, wavetable editor,
  synth lab, textwriter editor, physics editor, camera rail editor,
  background editor and sky editor; the script debugger opens through its
  runtime flag only).
  Openers: `Editor`, `Theme`, `ThemLab`, `Materials`, `ShaderLab`, `Gfx`,
  `Script`, `Wavetable`, `Synth`, `Textwriter`, `Physics`, `Rail`,
  `Background`, `Sky`. CLI equivalents: `--tools`, `--theme-editor`,
  `--themlab`, `--materialslab`, `--shaderlab`, `--gfx-editor`,
  `--script-editor`, `--wavetable-editor`, `--synth-lab`,
  `--textwriter-editor`, `--physics-editor`, `--rail-editor`,
  `--background-editor`, `--sky-editor`. `GX_TOOLS_OPEN` =
  editor|theme|themlab|materials|shaderlab|gfx|script|wavetable|textwriter|physics|rail|background|sky|synth
  is the headless hook; the rail panel is drawn by the gx_shell module.
- `gX_Tools_Close_Runtime` — close all runtime tools (window X closes one)
- `gX_Tools_Gfx_CloseGuard` — veto a GFX-editor close when its preset document
  is dirty; the host/GFX close menus call it and the editor opens its
  Save/Discard/Cancel prompt
- `tools_editor_system_tick` — deterministic open/close/reopen hook used by
  `editor-system-check`; not a user-facing control
- `gX_Tests` — unit tests (math + heap + JSON), 0 errors = green
- `gX_Load` → `gX_Loop` → `gX_Unload` — lifecycle
- `gX_Settings_*` — window/audio/accessibility persistence
  (the locally generated `settings.json` under `resources/`), including tool UI scale, keyboard navigation,
  and live-previewable Default, High Contrast, and Color Vision Friendly themes;
  dirty-flag + save-on-exit (persisted manifest fields are hashed against the
  saved baseline so direct widget edits mark dirty); CLI overrides window size/FOV;
  `gX_Settings_ResetBindings` restores keyboard bindings only;
  `GX_SETTINGS_PATH` points tests and audits at a private settings file
- `gX_MainData_*` — global state, scene switching, exit
- `gX_asm_*` — register/hello debug helpers (src/asm)
- `gX_AI_*` / `gX_AiScript_*` — AI probe (headers remain for resurrection;
  no active build flag is wired)
