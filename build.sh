#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2025-2026 lanttu, opencode
# This file is part of gX. See LICENSE.

# gX build helper — mirrors gameX build.sh interface
set -e
BUILD_TYPE="${1:-Debug}"
BUILD_DIR="build"
GX_COMPUTE="${GX_COMPUTE:-0}"

#opencode: vendor patches for the frozen raylib submodule (idempotent,
# zero-effect unless their env hooks are set). Must run before the build so
# a fresh clone gets the same raylib behavior as an incremental tree.
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
bash "$ROOT_DIR/scripts/apply_raylib_patches.sh"

#ai: GX-I178 — skip a no-op CMake reconfigure. Configure rewrites dozens of
#   generated files even when nothing changed; the stamp covers every source
#   that can change the generated tree.
if command -v sha256sum >/dev/null 2>&1; then
    GX_HASH_CMD="sha256sum"
elif command -v shasum >/dev/null 2>&1; then
    GX_HASH_CMD="shasum -a 256"
else
    GX_HASH_CMD=""
fi
GX_CONFIG_STAMP="$BUILD_DIR/.gx_configure_stamp"
GX_CONFIG_HASH=""
if [ -n "$GX_HASH_CMD" ]; then
    GX_CONFIG_HASH="$({
        printf 'type=%s\ncompute=%s\ncc=%s\ncxx=%s\nflags=%s\n' \
            "$BUILD_TYPE" "$GX_COMPUTE" "${CC:-}" "${CXX:-}" \
            "${CFLAGS:-} ${CXXFLAGS:-} ${LDFLAGS:-}"
        cmake --version 2>/dev/null | sed -n '1p'
        ${CC:-cc} --version 2>/dev/null | sed -n '1p'
        find "$ROOT_DIR/CMakeLists.txt" "$ROOT_DIR/cmake" \
            "$ROOT_DIR/external/raylib" "$ROOT_DIR/modules" \
            "$ROOT_DIR/patches" -type f \
            \( -name 'CMakeLists.txt' -o -name '*.cmake' \
               -o -name 'module_exports.txt' -o -name '*.patch' \) \
            -print0 2>/dev/null | xargs -0 $GX_HASH_CMD
    } | $GX_HASH_CMD | cut -d' ' -f1)"
fi
if [ -n "$GX_CONFIG_HASH" ] \
    && [ -f "$GX_CONFIG_STAMP" ] \
    && [ -f "$BUILD_DIR/CMakeCache.txt" ] \
    && [ -f "$BUILD_DIR/Makefile" ] \
    && [ "$(cat "$GX_CONFIG_STAMP")" = "$GX_CONFIG_HASH" ]; then
    echo "Build configure cache hit: $BUILD_DIR"
else
    cmake -B "$BUILD_DIR" . -DCMAKE_BUILD_TYPE="$BUILD_TYPE" -DGX_COMPUTE="$GX_COMPUTE"
    if [ -n "$GX_CONFIG_HASH" ]; then
        printf '%s\n' "$GX_CONFIG_HASH" > "$GX_CONFIG_STAMP"
    fi
fi
cmake --build "$BUILD_DIR" -j"$(nproc)"
echo "Build complete: $BUILD_DIR/gX_build"
