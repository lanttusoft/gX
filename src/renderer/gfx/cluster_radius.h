/**********************************************************************************************
*
*   [gX: src/renderer/gfx/cluster_radius.h]
*   gX — a game engine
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

//ai: P1-8 — shared CPU cluster-radius policy. It mirrors the proved
//    LightAttenuation.lean branches: negative decay is unbounded, a
//    non-positive brightness target is zero, linear-only uses target/k1,
//    constant-above-epsilon is unbounded, and the quadratic root is finite.
//    Non-finite machine inputs are conservatively unbounded. Kept as a pure
//    header so the CPU truth-table gate compiles the same decision.

#ifndef RENDERER_GFX_CLUSTER_RADIUS_H
#define RENDERER_GFX_CLUSTER_RADIUS_H

#include <math.h>

#define GX_CLUSTER_RADIUS_EPS 0.004f

typedef enum gX_RendererGFX_ClusterRadiusKind {
    GX_CLUSTER_RADIUS_ZERO = 0,
    GX_CLUSTER_RADIUS_FINITE,
    GX_CLUSTER_RADIUS_UNBOUNDED
} gX_RendererGFX_ClusterRadiusKind;

typedef struct gX_RendererGFX_ClusterRadiusResult {
    gX_RendererGFX_ClusterRadiusKind kind;
    float distance;
} gX_RendererGFX_ClusterRadiusResult;

static inline gX_RendererGFX_ClusterRadiusResult
gX_RendererGFX_ClusterRadius_Policy(float brightness, float k0, float k1,
    float k2)
{
    gX_RendererGFX_ClusterRadiusResult result = {
        GX_CLUSTER_RADIUS_ZERO, 0.0f
    };
    if (!isfinite(brightness) || !isfinite(k0)
        || !isfinite(k1) || !isfinite(k2)) {
        result.kind = GX_CLUSTER_RADIUS_UNBOUNDED;
        return result;
    }
    if (k1 < 0.0f || k2 < 0.0f) {
        result.kind = GX_CLUSTER_RADIUS_UNBOUNDED;
        return result;
    }
    float target = brightness / GX_CLUSTER_RADIUS_EPS - k0;
    if (!isfinite(target)) {
        result.kind = GX_CLUSTER_RADIUS_UNBOUNDED;
        return result;
    }
    if (target <= 0.0f) return result;
    if (k2 == 0.0f) {
        if (k1 > 0.0f) {
            result.kind = GX_CLUSTER_RADIUS_FINITE;
            result.distance = target / k1;
        } else {
            result.kind = GX_CLUSTER_RADIUS_UNBOUNDED;
        }
        return result;
    }
    float discriminant = k1 * k1 + 4.0f * k2 * target;
    float root = (-k1 + sqrtf(discriminant)) / (2.0f * k2);
    if (!isfinite(root)) {
        result.kind = GX_CLUSTER_RADIUS_UNBOUNDED;
        return result;
    }
    if (root < 0.0f) root = 0.0f;
    result.kind = GX_CLUSTER_RADIUS_FINITE;
    result.distance = root;
    return result;
}

#endif //RENDERER_GFX_CLUSTER_RADIUS_H
