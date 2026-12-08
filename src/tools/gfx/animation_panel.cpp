/**********************************************************************************************
*
*   [gX: src/tools/gfx/animation_panel.cpp]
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
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/

//ai: GX-I194 — model animation panel split out of gfx_editor.cpp. Timeline,
//    key selection and pose authoring; the rig/selection state and the item
//    rect helper stay caller-owned through GfxAnimationPanelContext.

#include "raylib.h"
#include "raymath.h"
#include "../../common/types.h"
#if gX_ENABLE_RENDERER == 1
#include "animation_panel.h"
#include "gfx_editor_ui.h"
#include "../../common/log.h"
#include "../../renderer/gfx.h"
#include "../../renderer/gfx/animation.h"
#include "../../renderer/gfx/glb_loader.h"
#include "../imgui/imgui.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

static gX_I32 s_rigBone = 0;
static gX_I32 s_rigBoneModel = -1;
static gX_I32 s_selectedModel = -1;
static gX_I0 (*s_itemRect)(gX_F32 *);

static gX_F32 gfx_model_animation_neighbor_key(
    struct gX_RendererGFX_GLB_Animation *animation, gX_F32 time, gX_I1 forward) {
    gX_F32 best = forward ? 3.4e38f : -3.4e38f;
    for (gX_I32 ci = 0; ci < animation->channelCount; ci++) {
        gX_RendererGFX_GLB_AnimChannel *channel = &animation->channels[ci];
        if (!channel->times || channel->keyframeCount <= 0) continue;
        for (gX_I32 ki = 0; ki < channel->keyframeCount; ki++) {
            gX_F32 keyTime = channel->times[ki];
            if (forward ? (keyTime > time + 0.0005f)
                        : (keyTime < time - 0.0005f)) {
                if (forward ? (keyTime < best) : (keyTime > best))
                    best = keyTime;
            }
        }
    }
    return best;
}

static gX_I32 gfx_model_animation_timeline(gX_RendererGFX_Model *model,
    struct gX_RendererGFX_GLB_Data *glb, gX_I32 clip, gX_F32 duration,
    gX_F32 rangeStart, gX_F32 rangeEnd) {
    gX_RendererGFX_Model_Parameters *params = &model->params;
    struct gX_RendererGFX_GLB_Animation *animation = &glb->animations[clip];
    if (duration <= 0.0f) duration = 1.0f;
    ImVec2 size = ImGui::GetContentRegionAvail();
    if (size.x < 96.0f) size.x = 96.0f;
    ImGui::InvisibleButton("##anim_timeline", ImVec2(size.x, 48.0f));
    ImVec2 rectMin = ImGui::GetItemRectMin();
    ImVec2 rectMax = ImGui::GetItemRectMax();
    ImDrawList *draw = ImGui::GetWindowDrawList();
    gX_F32 x0 = rectMin.x + 8.0f;
    gX_F32 x1 = rectMax.x - 8.0f;
    gX_F32 scale = (x1 - x0) / duration;
    gX_F32 barTop = rectMin.y + 26.0f;
    gX_F32 barBottom = rectMax.y - 6.0f;
    draw->AddRectFilled(rectMin, rectMax, IM_COL32(16, 18, 22, 255), 4.0f);
    draw->AddRectFilled(ImVec2(x0, barTop), ImVec2(x1, barBottom),
        IM_COL32(44, 48, 56, 255), 2.0f);
    gX_F32 trimX0 = x0 + rangeStart * scale;
    gX_F32 trimX1 = x0 + rangeEnd * scale;
    draw->AddRectFilled(ImVec2(trimX0, barTop), ImVec2(trimX1, barBottom),
        IM_COL32(74, 96, 136, 255), 2.0f);
    //opencode: merged key ticks (3px merge radius keeps dense clips readable).
    gX_F32 lastTick = -3.4e38f;
    gX_I32 mergedKeys = 0;
    for (gX_I32 ci = 0; ci < animation->channelCount; ci++) {
        gX_RendererGFX_GLB_AnimChannel *channel = &animation->channels[ci];
        if (!channel->times || channel->keyframeCount <= 0) continue;
        for (gX_I32 ki = 0; ki < channel->keyframeCount; ki++) {
            gX_F32 keyTime = channel->times[ki];
            gX_F32 keyX = x0 + keyTime * scale;
            if (keyX - lastTick < 3.0f) continue;
            lastTick = keyX;
            mergedKeys++;
            gX_I1 inside = (keyTime >= rangeStart - 0.0005f
                && keyTime <= rangeEnd + 0.0005f);
            draw->AddLine(ImVec2(keyX, rectMin.y + 8.0f),
                ImVec2(keyX, barBottom),
                inside ? IM_COL32(236, 206, 118, 255)
                       : IM_COL32(120, 108, 72, 150), 1.0f);
        }
    }
    gX_F32 playheadX = x0 + (gX_F32)params->animTime * scale;
    if (playheadX < x0) playheadX = x0;
    if (playheadX > x1) playheadX = x1;
    draw->AddLine(ImVec2(playheadX, rectMin.y + 4.0f),
        ImVec2(playheadX, rectMax.y - 2.0f), IM_COL32(255, 96, 96, 255), 2.0f);
    draw->AddTriangleFilled(ImVec2(playheadX - 5.0f, rectMin.y + 3.0f),
        ImVec2(playheadX + 5.0f, rectMin.y + 3.0f),
        ImVec2(playheadX, rectMin.y + 11.0f), IM_COL32(255, 96, 96, 255));
    draw->AddRectFilled(ImVec2(trimX0 - 2.0f, barTop - 2.0f),
        ImVec2(trimX0 + 2.0f, barBottom + 2.0f), IM_COL32(198, 220, 255, 255));
    draw->AddRectFilled(ImVec2(trimX1 - 2.0f, barTop - 2.0f),
        ImVec2(trimX1 + 2.0f, barBottom + 2.0f), IM_COL32(198, 220, 255, 255));
    if (ImGui::IsItemActive()) {
        ImVec2 mouse = ImGui::GetIO().MousePos;
        gX_F32 time = (mouse.x - x0) / scale;
        if (time < 0.0f) time = 0.0f;
        if (time > duration) time = duration;
        gX_I1 onStart = fabsf(mouse.x - trimX0) <= 6.0f;
        gX_I1 onEnd = fabsf(mouse.x - trimX1) <= 6.0f;
        if (trimX1 - trimX0 < 12.0f) { onStart = 0; onEnd = 0; }
        if (onStart && !onEnd) {
            if (time < rangeEnd - 0.02f) params->animStart = time;
        } else if (onEnd) {
            if (time > rangeStart + 0.02f) params->animEnd = time;
        } else {
            if (time < rangeStart) time = rangeStart;
            if (time > rangeEnd) time = rangeEnd;
            params->animTime = time;
        }
    }
    //opencode: harness hook — the animation gate reads the track rect and the
    //   resolved range to aim virtual-input clicks at the timeline.
    const gX_I8 *uiTrace = getenv("GX_ANIM_UI_TRACE");
    if (uiTrace && uiTrace[0] && uiTrace[0] != '0'
        && (ImGui::GetFrameCount() % 30u) == 0u) {
        gX_TraceLog(gX_LOG_INFO,
            "GFX_ANIMUI: x0=%.1f y0=%.1f x1=%.1f y1=%.1f duration=%.3f "
            "start=%.3f end=%.3f time=%.3f",
            x0, rectMin.y, x1, rectMax.y, duration, rangeStart, rangeEnd,
            params->animTime);
    }
    return mergedKeys;
}

static gX_I0 gfx_model_animation_panel(gX_RendererGFX_Model *model) {
    if (!gfx_ui_section((const gX_I8 *)"animation",
            GX_SETTINGS_UI_ADVANCED)) return;
    struct gX_RendererGFX_GLB_Data *glb = model->glbData;
    gX_I32 clipCount = glb ? glb->animCount : 0;
    if (clipCount <= 0) return;
    //opencode: harness hook — expand the section and scroll it into view so
    //   virtual-input gates can reach the timeline without scrolling by hand.
    const gX_I8 *focusHook = getenv("GX_GFX_ANIM_FOCUS");
    gX_I1 focus = (focusHook && focusHook[0] && focusHook[0] != '0') ? 1 : 0;
    const gX_I8 *poseFocusHook = getenv("GX_ANIMPOSE_FOCUS");
    gX_I1 poseFocus = (poseFocusHook && poseFocusHook[0]
        && poseFocusHook[0] != '0') ? 1 : 0;
    if (focus) ImGui::SetNextItemOpen(1, ImGuiCond_Always);
    if (!ImGui::CollapsingHeader("Animation")) return;
    //opencode: the pose edit runs first; hand the scroll to the timeline once
    //   the pose keys are in place so the scrub clicks remain reachable.
    if (focus && (!poseFocus || maindata.frameCount >= 200))
        ImGui::SetScrollHereY(0.0f);
    gX_RendererGFX_Model_Parameters *params = &model->params;
    gX_F32 saveKeyRect[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    gX_I32 clip = params->animClip;
    if (clip < 0 || clip >= clipCount) clip = 0;
    //opencode: harness hook — deterministic scrub for the keyed-pose
    //   round trip when the inspector is scrolled to the pose controls.
    const gX_I8 *scrubAway = getenv("GX_ANIM_SCRUB_AWAY");
    const gX_I8 *scrubBack = getenv("GX_ANIM_SCRUB_BACK");
    if (scrubAway && maindata.frameCount == 240) {
        params->animTime = (gX_F32)atof((const char *)scrubAway);
        params->animPlaying = 0;
        gX_TraceLog(gX_LOG_NOTICE, "GFX_ANIM_SCRUB: frame=240 time=%.3f",
            params->animTime);
    }
    if (scrubBack && maindata.frameCount == 300) {
        params->animTime = (gX_F32)atof((const char *)scrubBack);
        params->animPlaying = 0;
        gX_TraceLog(gX_LOG_NOTICE, "GFX_ANIM_SCRUB: frame=300 time=%.3f",
            params->animTime);
    }
    if (ImGui::BeginCombo("clip", glb->animations[clip].name)) {
        for (gX_I32 ci = 0; ci < clipCount; ci++) {
            if (ImGui::Selectable(glb->animations[ci].name, ci == clip)) {
                params->animClip = ci;
                params->animTime = 0.0;
                params->animPlaying = 1;
            }
        }
        ImGui::EndCombo();
    }
    //opencode: cross-fade — secondary clip and blend weight (0 = primary only,
    //   1 = secondary only); the primary drives the shared playhead.
    gX_I32 clip2 = params->animClip2;
    const gX_I8 *clip2Name = (clip2 >= 0 && clip2 < clipCount)
        ? glb->animations[clip2].name : "none";
    if (ImGui::BeginCombo("blend clip", clip2Name)) {
        if (ImGui::Selectable("none", clip2 < 0)) params->animClip2 = -1;
        for (gX_I32 ci = 0; ci < clipCount; ci++) {
            if (ImGui::Selectable(glb->animations[ci].name, ci == clip2))
                params->animClip2 = ci;
        }
        ImGui::EndCombo();
    }
    gX_I1 blendEnabled = (clip2 >= 0 && clip2 < clipCount) ? 1 : 0;
    gX_F32 blendRect[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    ImGui::BeginDisabled(!blendEnabled);
    ImGui::SetNextItemWidth(140.0f);
    ImGui::DragFloat("blend", &params->animBlend, 0.01f, 0.0f, 1.0f);
    s_itemRect(blendRect);
    ImGui::SameLine();
    if (ImGui::SmallButton("Swap") && blendEnabled) {
        params->animClip = clip2;
        params->animClip2 = clip;
        params->animBlend = 1.0f - params->animBlend;
        clip = params->animClip;
    }
    ImGui::EndDisabled();
    //opencode: harness hook — the animation gate aims a virtual-input drag at
    //   the blend slider from this rect trace.
    const gX_I8 *blendTrace = getenv("GX_ANIM_UI_TRACE");
    if (blendTrace && blendTrace[0] && blendTrace[0] != '0'
        && (ImGui::GetFrameCount() % 30u) == 0u) {
        gX_TraceLog(gX_LOG_INFO,
            "GFX_ANIMBLEND: w=%.3f enabled=%d rect=(%.0f,%.0f,%.0f,%.0f)",
            params->animBlend, blendEnabled, blendRect[0], blendRect[1],
            blendRect[2], blendRect[3]);
    }
    gX_F32 duration = 0.0f;
    for (gX_I32 ci = 0; ci < glb->animations[clip].channelCount; ci++) {
        gX_RendererGFX_GLB_AnimChannel *channel = &glb->animations[clip].channels[ci];
        if (!channel->times || channel->keyframeCount <= 0) continue;
        gX_F32 end = channel->times[channel->keyframeCount - 1];
        if (end > duration) duration = end;
    }
    gX_F32 rangeStart = 0.0f;
    gX_F32 rangeEnd = duration;
    gX_RendererGFX_Animation_ClipRange(params->animStart, params->animEnd,
        duration, &rangeStart, &rangeEnd);
    gX_I1 playing = params->animPlaying ? 1 : 0;
    if (ImGui::Button(playing ? "Pause##anim" : "Play##anim"))
        params->animPlaying = playing ? 0 : 1;
    ImGui::SameLine();
    if (ImGui::Button("Restart")) {
        params->animTime = rangeStart;
        params->animPlaying = 1;
    }
    ImGui::SameLine();
    gX_I1 loop = params->animLoop ? 1 : 0;
    if (ImGui::Checkbox("Loop##anim", (bool *)&loop))
        params->animLoop = loop;
    ImGui::SameLine();
    ImGui::SetNextItemWidth(90.0f);
    ImGui::DragFloat("speed", &params->animSpeed, 0.05f, -4.0f, 4.0f);
    struct gX_RendererGFX_GLB_Animation *animation = &glb->animations[clip];
    gX_I32 mergedKeys = gfx_model_animation_timeline(model, glb, clip,
        duration, rangeStart, rangeEnd);
    gX_F32 time = (gX_F32)params->animTime;
    if (ImGui::ArrowButton("##anim_start", ImGuiDir_Left)) {
        gX_F32 key = gfx_model_animation_neighbor_key(animation, time, 0);
        if (key > -3.0e37f) {
            if (key < rangeStart) key = rangeStart;
            if (key > rangeEnd) key = rangeEnd;
            params->animTime = key;
        }
    }
    ImGui::SameLine();
    if (ImGui::ArrowButton("##anim_end", ImGuiDir_Right)) {
        gX_F32 key = gfx_model_animation_neighbor_key(animation, time, 1);
        if (key < 3.0e37f) {
            if (key < rangeStart) key = rangeStart;
            if (key > rangeEnd) key = rangeEnd;
            params->animTime = key;
        }
    }
    ImGui::SameLine();
    ImGui::TextDisabled("%.2fs / %.2fs", time, duration);
    gX_F32 trimWidth = ImGui::GetContentRegionAvail().x * 0.38f;
    if (trimWidth < 64.0f) trimWidth = 64.0f;
    gX_F32 startField = rangeStart;
    ImGui::SetNextItemWidth(trimWidth);
    if (ImGui::DragFloat("##anim_trim_start", &startField, 0.01f, 0.0f,
            duration, "start %.2fs"))
        params->animStart = startField;
    ImGui::SameLine();
    gX_F32 endField = rangeEnd;
    ImGui::SetNextItemWidth(trimWidth);
    if (ImGui::DragFloat("##anim_trim_end", &endField, 0.01f, 0.0f, duration,
            "end %.2fs"))
        params->animEnd = endField;
    ImGui::SameLine();
    if (ImGui::SmallButton("Full clip")) {
        params->animStart = 0.0f;
        params->animEnd = -1.0f;
    }
    ImGui::TextDisabled("clip %d/%d, %.2fs, %d channels, %d keys",
        clip, clipCount, duration, animation->channelCount, mergedKeys);

    //opencode: pose editing — cycle/select a bone, author a live transform
    //   override, and key the effective pose into the selected clip. The fields
    //   stay laid out (disabled) without an override so the harness trace can
    //   aim at them before the first click.
    if (poseFocus) ImGui::SetNextItemOpen(1, ImGuiCond_Always);
    if (ImGui::TreeNodeEx("Pose")) {
        //opencode: harness hook — pose controls sit below the timeline; scroll
        //   the section to the top until the timeline handoff frame.
        if (poseFocus && maindata.frameCount < 200)
            ImGui::SetScrollHereY(0.0f);
        gX_ModelSkeleton *skeleton = &model->model.skeleton;
        gX_I32 boneCount = skeleton->boneCount;
        if (boneCount <= 0 || !model->model.currentPose) {
            ImGui::TextDisabled("No skeleton to pose.");
        } else {
            if (s_rigBoneModel != s_selectedModel) {
                s_rigBoneModel = s_selectedModel;
                s_rigBone = 0;
            }
            if (s_rigBone >= boneCount) s_rigBone = 0;
            if (ImGui::ArrowButton("##rig_prev", ImGuiDir_Left))
                s_rigBone = (s_rigBone + boneCount - 1) % boneCount;
            ImGui::SameLine();
            if (ImGui::ArrowButton("##rig_next", ImGuiDir_Right))
                s_rigBone = (s_rigBone + 1) % boneCount;
            ImGui::SameLine();
            ImGui::Text("%d: %s", s_rigBone, skeleton->bones[s_rigBone].name);
            gX_I32 overrideCount = params->poseOverrideCount;
            if (overrideCount > gX_GFX_MODEL_POSE_OVERRIDES)
                overrideCount = gX_GFX_MODEL_POSE_OVERRIDES;
            gX_I32 overrideIndex = -1;
            for (gX_I32 oi = 0; oi < overrideCount; oi++) {
                if ((gX_I32)params->poseOverrides[oi * 11] == s_rigBone) {
                    overrideIndex = oi;
                    break;
                }
            }
            gX_F32 overrideRect[4] = {0.0f, 0.0f, 0.0f, 0.0f};
            gX_F32 rotationRect[4] = {0.0f, 0.0f, 0.0f, 0.0f};
            gX_F32 keyRect[4] = {0.0f, 0.0f, 0.0f, 0.0f};
            gX_F32 clearRect[4] = {0.0f, 0.0f, 0.0f, 0.0f};
            if (overrideIndex < 0) {
                if (ImGui::SmallButton("Override")) {
                    if (params->poseOverrideCount
                        < gX_GFX_MODEL_POSE_OVERRIDES) {
                        gX_Transform pose = model->model.currentPose[s_rigBone];
                        gX_F32 *entry = &params->poseOverrides[
                            params->poseOverrideCount * 11];
                        entry[0] = (gX_F32)s_rigBone;
                        entry[1] = pose.translation.x;
                        entry[2] = pose.translation.y;
                        entry[3] = pose.translation.z;
                        entry[4] = pose.rotation.x;
                        entry[5] = pose.rotation.y;
                        entry[6] = pose.rotation.z;
                        entry[7] = pose.rotation.w;
                        entry[8] = pose.scale.x;
                        entry[9] = pose.scale.y;
                        entry[10] = pose.scale.z;
                        params->poseOverrideCount++;
                        overrideIndex = params->poseOverrideCount - 1;
                    }
                }
                s_itemRect(overrideRect);
            } else {
                ImGui::TextDisabled("override active at %.2fs", time);
            }
            gX_I1 hasOverride = overrideIndex >= 0;
            gX_F32 *entry = hasOverride
                ? &params->poseOverrides[overrideIndex * 11] : NULL;
            gX_F32 translation[3] = {0.0f, 0.0f, 0.0f};
            gX_F32 rotation[4] = {0.0f, 0.0f, 0.0f, 1.0f};
            gX_F32 scale[3] = {1.0f, 1.0f, 1.0f};
            if (entry) {
                translation[0] = entry[1];
                translation[1] = entry[2];
                translation[2] = entry[3];
                rotation[0] = entry[4];
                rotation[1] = entry[5];
                rotation[2] = entry[6];
                rotation[3] = entry[7];
                scale[0] = entry[8];
                scale[1] = entry[9];
                scale[2] = entry[10];
            }
            ImGui::BeginDisabled(!hasOverride);
            if (ImGui::DragFloat3("bone pos", translation, 0.01f) && entry) {
                entry[1] = translation[0];
                entry[2] = translation[1];
                entry[3] = translation[2];
            }
            if (ImGui::DragFloat4("bone rot", rotation, 0.01f) && entry) {
                gX_F32 length = sqrtf(rotation[0] * rotation[0]
                    + rotation[1] * rotation[1] + rotation[2] * rotation[2]
                    + rotation[3] * rotation[3]);
                if (length > 0.0001f) {
                    rotation[0] /= length;
                    rotation[1] /= length;
                    rotation[2] /= length;
                    rotation[3] /= length;
                } else {
                    rotation[0] = 0.0f;
                    rotation[1] = 0.0f;
                    rotation[2] = 0.0f;
                    rotation[3] = 1.0f;
                }
                entry[4] = rotation[0];
                entry[5] = rotation[1];
                entry[6] = rotation[2];
                entry[7] = rotation[3];
            }
            s_itemRect(rotationRect);
            if (ImGui::DragFloat3("bone scale", scale, 0.01f) && entry) {
                entry[8] = scale[0];
                entry[9] = scale[1];
                entry[10] = scale[2];
            }
            if (ImGui::SmallButton("Key") && entry) {
                gX_RendererGFX_Animation_PoseKey(model, s_rigBone);
                //opencode: the new key now drives the pose — drop the override
                //   (swap-remove keeps the array compact).
                params->poseOverrides[overrideIndex * 11] =
                    params->poseOverrides[(params->poseOverrideCount - 1) * 11];
                params->poseOverrideCount--;
                entry = NULL;
                hasOverride = 0;
            }
            s_itemRect(keyRect);
            ImGui::SameLine();
            if (ImGui::SmallButton("Clear") && entry) {
                params->poseOverrides[overrideIndex * 11] =
                    params->poseOverrides[(params->poseOverrideCount - 1) * 11];
                params->poseOverrideCount--;
                entry = NULL;
                hasOverride = 0;
            }
            s_itemRect(clearRect);
            ImGui::EndDisabled();
            //opencode: harness hook — the animation gate aims virtual-input
            //   clicks/drags at the pose widgets from this rect trace.
            const gX_I8 *poseTrace = getenv("GX_ANIMPOSE_TRACE");
            if (poseTrace && poseTrace[0] && poseTrace[0] != '0'
                && (ImGui::GetFrameCount() % 30u) == 0u) {
                gX_I32 totalKeys = 0;
                for (gX_I32 ci = 0; ci < animation->channelCount; ci++)
                    totalKeys += animation->channels[ci].keyframeCount;
                gX_TraceLog(gX_LOG_INFO,
                    "GFX_ANIMPOSE: bone=%d over=%d keys=%d "
                    "ovr=(%.0f,%.0f,%.0f,%.0f) rot=(%.0f,%.0f,%.0f,%.0f) "
                    "key=(%.0f,%.0f,%.0f,%.0f) clr=(%.0f,%.0f,%.0f,%.0f)",
                    s_rigBone, hasOverride ? 1 : 0, totalKeys,
                    overrideRect[0], overrideRect[1], overrideRect[2],
                    overrideRect[3], rotationRect[0], rotationRect[1],
                    rotationRect[2], rotationRect[3], keyRect[0], keyRect[1],
                    keyRect[2], keyRect[3], clearRect[0], clearRect[1],
                    clearRect[2], clearRect[3]);
            }
        }
        ImGui::TreePop();
    }
    //opencode: authored-key persistence — writes every clip channel key to the
    //   `<model>.anim.json` sidecar next to the model (loaded on model load).
    if (ImGui::SmallButton("Save keys")) {
        gX_I32 saved = gX_RendererGFX_Animation_SidecarSave(model);
        gX_TraceLog(gX_LOG_NOTICE, "GfxEd: anim sidecar save %s",
            saved ? "ok" : "failed");
    }
    s_itemRect(saveKeyRect);
    //opencode: harness hook — the save row is below the pose scroll; persist
    //   the in-memory keys without requiring an off-screen click.
    const gX_I8 *headlessSave = getenv("GX_ANIM_SIDECAR_SAVE");
    if (headlessSave && headlessSave[0] && headlessSave[0] != '0'
        && maindata.frameCount == 300) {
        gX_I32 saved = gX_RendererGFX_Animation_SidecarSave(model);
        gX_TraceLog(gX_LOG_NOTICE, "GfxEd: anim sidecar headless %s",
            saved ? "ok" : "failed");
    }
    ImGui::SameLine();
    if (ImGui::SmallButton("Reload"))
        gX_RendererGFX_Animation_SidecarLoad(model);
    ImGui::SameLine();
    ImGui::TextDisabled("<model>.anim.json");
    //opencode: harness hook — the animation gate aims a click at Save keys.
    const gX_I8 *saveTrace = getenv("GX_ANIM_UI_TRACE");
    if (saveTrace && saveTrace[0] && saveTrace[0] != '0'
        && (ImGui::GetFrameCount() % 30u) == 0u) {
        gX_TraceLog(gX_LOG_INFO,
            "GFX_ANIMSAVE: rect=(%.0f,%.0f,%.0f,%.0f)", saveKeyRect[0],
            saveKeyRect[1], saveKeyRect[2], saveKeyRect[3]);
    }
}
gX_I0 gfx_editor_rig_panel(gX_RendererGFX *gfx, gX_RendererGFX_Model *model,
    const GfxAnimationPanelContext *Context)
{
    if (!Context || !Context->RigBone || !Context->RigBoneModel
        || !Context->SelectedModel) return;
    s_rigBone = *Context->RigBone;
    s_rigBoneModel = *Context->RigBoneModel;
    s_selectedModel = *Context->SelectedModel;
    s_itemRect = Context->ItemRect;
    if (!gfx_ui_section((const gX_I8 *)"rig",
            GX_SETTINGS_UI_ADVANCED)) return;
    static gX_I8 s_rigTracePath[128] = {0};
    const gX_I8 *trace = getenv("GX_GFX_RIG_TRACE");
    if (!model->loaded) {
        if (ImGui::CollapsingHeader("Rig"))
            ImGui::TextDisabled("Waiting for the model load.");
        return;
    }
    gX_ModelSkeleton *skeleton = &model->model.skeleton;
    struct gX_RendererGFX_GLB_Data *glb = model->glbData;
    gX_I32 clipCount = glb ? glb->animCount : 0;
    if (trace && trace[0] && trace[0] != '0'
        && strcmp(s_rigTracePath, model->path) != 0) {
        snprintf(s_rigTracePath, sizeof(s_rigTracePath), "%s", model->path);
        gX_TraceLog(gX_LOG_INFO,
            "GfxEd: rig model=%d path=%s bones=%d clips=%d anim0=%s channels=%d",
            s_selectedModel, model->path, skeleton->boneCount, clipCount,
            clipCount > 0 ? glb->animations[0].name : "-",
            clipCount > 0 ? glb->animations[0].channelCount : 0);
    }
    if (!ImGui::CollapsingHeader("Rig")) return;
    if (s_rigBoneModel != s_selectedModel) {
        s_rigBoneModel = s_selectedModel;
        s_rigBone = 0;
    }
    gX_I1 showSkeleton = gfx->state.SHOW_SKELETON ? 1 : 0;
    if (ImGui::Checkbox("show in viewport", (bool *)&showSkeleton))
        gfx->state.SHOW_SKELETON = showSkeleton ? 1 : 0;
    ImGui::TextDisabled("Bind-pose joints and parent links for every rigged model.");
    if (skeleton->boneCount > 0) {
        ImGui::Text("bones: %d", skeleton->boneCount);
        gX_F32 listHeight = ImGui::GetTextLineHeightWithSpacing() * 8.0f
            + ImGui::GetStyle().WindowPadding.y * 2.0f;
        ImGui::BeginChild("GfxRigBones", ImVec2(0.0f, listHeight), true);
        for (gX_I32 bi = 0; bi < skeleton->boneCount; bi++) {
            gX_I8 label[96];
            snprintf(label, sizeof(label), "%d: %s (parent %d)", bi,
                skeleton->bones[bi].name, skeleton->bones[bi].parent);
            if (ImGui::Selectable(label, bi == s_rigBone)) s_rigBone = bi;
        }
        ImGui::EndChild();
        if (s_rigBone >= skeleton->boneCount) s_rigBone = 0;
        gX_Transform bind = skeleton->bindPose[s_rigBone];
        ImGui::TextDisabled("bind pos %.3f %.3f %.3f", bind.translation.x,
            bind.translation.y, bind.translation.z);
        ImGui::TextDisabled("bind rot %.3f %.3f %.3f %.3f", bind.rotation.x,
            bind.rotation.y, bind.rotation.z, bind.rotation.w);
        ImGui::TextDisabled("bind scale %.3f %.3f %.3f", bind.scale.x,
            bind.scale.y, bind.scale.z);
    } else {
        ImGui::TextDisabled("No skeleton on this model.");
    }
    ImGui::Separator();
    if (clipCount > 0) {
        static const gX_I8 *pathNames[] = {
            "translation", "rotation", "scale", "weights", "uv_offset"
        };
        ImGui::Text("clips: %d", clipCount);
        for (gX_I32 ci = 0; ci < clipCount; ci++) {
            gX_RendererGFX_GLB_Animation *clip = &glb->animations[ci];
            ImGui::TextDisabled("%d: %s", ci, clip->name);
            for (gX_I32 ki = 0; ki < clip->channelCount; ki++) {
                gX_RendererGFX_GLB_AnimChannel *channel = &clip->channels[ki];
                const gX_I8 *nodeName = "-";
                if (channel->targetNode >= 0 && channel->targetNode < glb->nodeCount)
                    nodeName = glb->nodes[channel->targetNode].name;
                const gX_I8 *pathName = channel->targetPath >= 0
                    && channel->targetPath < 5
                    ? pathNames[channel->targetPath] : "?";
                gX_F32 duration = channel->keyframeCount > 0
                    ? channel->times[channel->keyframeCount - 1] : 0.0f;
                ImGui::TextDisabled("   %s.%s  %d keys  %.2fs", nodeName,
                    pathName, channel->keyframeCount, duration);
            }
        }
    } else {
        ImGui::TextDisabled("No parsed GLB clips.");
    }
    ImGui::TextDisabled("Read-only; posing and playback are follow-ups.");
    *Context->RigBone = s_rigBone;
    *Context->RigBoneModel = s_rigBoneModel;
    *Context->SelectedModel = s_selectedModel;
}


gX_I0 gfx_editor_animation_panel(gX_RendererGFX_Model *model,
    const GfxAnimationPanelContext *Context)
{
    if (!Context || !Context->RigBone || !Context->RigBoneModel
        || !Context->SelectedModel) return;
    s_rigBone = *Context->RigBone;
    s_rigBoneModel = *Context->RigBoneModel;
    s_selectedModel = *Context->SelectedModel;
    s_itemRect = Context->ItemRect;
    gfx_model_animation_panel(model);
    *Context->RigBone = s_rigBone;
    *Context->RigBoneModel = s_rigBoneModel;
    *Context->SelectedModel = s_selectedModel;
}

#endif //gX_ENABLE_RENDERER
