#version 330

//ai: GX-I165 — resolve forward source id + SSR confidence into one map.
in vec2 fragTexCoord;

uniform sampler2D materialMap;
uniform sampler2D ssrMap;
uniform int hasMaterial = 0;
uniform int hasSsr = 0;
uniform vec2 resolution = vec2(1.0);

out vec4 finalColor;

void main() {
    vec2 uv = gl_FragCoord.xy / max(resolution, vec2(1.0));
    int forwardSource = hasMaterial == 1
        ? int(textureLod(materialMap, uv, 0.0).a * 255.0 + 0.5) : 0;
    float confidence = hasSsr == 1
        ? textureLod(ssrMap, uv, 0.0).a : 0.0;
    int source = confidence > 0.01 ? 2 : forwardSource;
    finalColor = vec4(float(source) / 255.0, confidence,
        float(forwardSource) / 255.0, 1.0);
}
