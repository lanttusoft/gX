#version 330

in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;
in vec4 vertexColor;
in vec4 vertexTangent;
in vec2 vertexTexCoord2;
//opencode: GPU skinning — same contract as standard.vert (raylib attribute
//   locations 7/8, per-mesh switch set by the backend at mesh draw time).
layout(location = 7) in vec4 vertexBoneIndices;
layout(location = 8) in vec4 vertexBoneWeights;
#ifndef GX_BONE_PALETTE_SIZE
#define GX_BONE_PALETTE_SIZE 128
#endif
uniform mat4 boneMatrices[GX_BONE_PALETTE_SIZE];
uniform int gX_UseSkinning = 0;

uniform mat4 matModelDepth;
uniform mat4 matLightSpace;
#if GX_GL_HAS_LAYERED_SHADOWS
//ai: E5 layered point shadows — one instanced draw writes all six faces.
uniform mat4 matPointLayers[6];
uniform int gX_LayeredShadow;
uniform int gX_LayerBase;
#endif

out vec3 worldPos;
out vec2 fragTexCoord;

void main() {
    vec3 localPosition = vertexPosition;
    float boneWeightSum = dot(vertexBoneWeights, vec4(1.0));
    if (gX_UseSkinning == 1 && boneWeightSum > 0.0) {
        mat4 skin = mat4(0.0);
        for (int i = 0; i < 4; i++) {
            float weight = vertexBoneWeights[i];
            if (weight <= 0.0) continue;
            skin += boneMatrices[int(vertexBoneIndices[i])] * weight;
        }
        localPosition = (skin * vec4(vertexPosition, 1.0)).xyz;
    }
    worldPos = (matModelDepth * vec4(localPosition, 1.0)).xyz;
    fragTexCoord = vertexTexCoord;
#if GX_GL_HAS_LAYERED_SHADOWS
    if (gX_LayeredShadow == 1) {
        gl_Layer = gX_LayerBase + gl_InstanceID;
        gl_Position = matPointLayers[gl_InstanceID]
            * matModelDepth * vec4(localPosition, 1.0);
        return;
    }
#endif
    gl_Position = matLightSpace * matModelDepth * vec4(localPosition, 1.0);
}
