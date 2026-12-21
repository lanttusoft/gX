# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# [ai: idea=GX-I268] Establish the GNU11/C++11 language modes before
#   probing capabilities, then apply probed warning/size/link flags only
#   where the configured C and C++ toolchains support them.
if(CMAKE_COMPILER_IS_GNUCC OR CMAKE_C_COMPILER_ID MATCHES "Clang")
    set(GX_C_LANGUAGE_MODE "gnu11")
    set(GX_CXX_LANGUAGE_MODE "c++11")
    set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -std=gnu11 -Wall -Wextra -Wno-unused-parameter -Wno-unused-function -Wno-missing-field-initializers -Werror=implicit-function-declaration")
    #opencode: hunt - implicit declarations are ERRORS (was suppressed):
    #   a missing prototype promotes float args to double, silently
    #   zeroing uniform uploads (DOF/motionblur/TAA/lensflare were dead).
    set(CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS} -std=c++11 -Wall -Wextra -Wno-unused-parameter -Wno-unused-function -Wno-missing-field-initializers")
endif()

include(CompilerFeatures)

if(CMAKE_COMPILER_IS_GNUCC OR CMAKE_C_COMPILER_ID MATCHES "Clang")
    #opencode: one section per function/data plus linker garbage collection
    #   trims unreferenced symbols from the Release payload the lean gate
    #   grades (source API is unchanged; only unreferenced code is dropped).
    if(GX_HAVE_FUNCTION_SECTIONS_C AND GX_HAVE_DATA_SECTIONS_C)
        set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -ffunction-sections -fdata-sections")
    endif()
    if(GX_HAVE_FUNCTION_SECTIONS_CXX AND GX_HAVE_DATA_SECTIONS_CXX)
        set(CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS} -ffunction-sections -fdata-sections")
    endif()
    if(GX_HAVE_GC_SECTIONS_C AND GX_HAVE_GC_SECTIONS_CXX)
        if(NOT CMAKE_EXE_LINKER_FLAGS MATCHES "gc-sections")
            set(CMAKE_EXE_LINKER_FLAGS "${CMAKE_EXE_LINKER_FLAGS} -Wl,--gc-sections")
        endif()
    endif()
    #ai: release builds are reproducible across extraction paths: source
    #   prefixes in __FILE__/debug data become relative. Debug keeps real
    #   paths for breakpoints.
    if(CMAKE_BUILD_TYPE MATCHES "Release")
        if(GX_HAVE_FILE_PREFIX_MAP_C)
            set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -ffile-prefix-map=${CMAKE_SOURCE_DIR}=.")
        endif()
        if(GX_HAVE_FILE_PREFIX_MAP_CXX)
            set(CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS} -ffile-prefix-map=${CMAKE_SOURCE_DIR}=.")
        endif()
    endif()
endif()
