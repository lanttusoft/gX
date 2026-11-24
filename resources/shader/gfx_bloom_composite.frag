//ai: HDR compose only — scene + bloom + SSGI. This pass must stay in linear
//    HDR and must never tonemap, grade, gamma-encode or dither. The separate
//    gfx_tonemap.frag owns the display transform.
#version 330

in vec2 fragTexCoord;

uniform sampler2D sceneTex;
uniform sampler2D bloomTex;
uniform sampler2D ssgiTex;
uniform float ssgiGain = 0.0;
uniform float intensity = 0.0;

out vec4 finalColor;

void main() {
    //opencode: error sentinel - magenta if finalColor is never assigned
    finalColor = vec4(1.0, 0.0, 1.0, 1.0);
    vec2 uv = vec2(fragTexCoord.x, 1.0 - fragTexCoord.y);

    vec3 color = textureLod(sceneTex, uv, 0.0).rgb;
    if (intensity > 0.0) {
        vec3 bloom = texture(bloomTex, uv).rgb;
        bloom = vec3(bloom.r == bloom.r ? bloom.r : 0.0,
                     bloom.g == bloom.g ? bloom.g : 0.0,
                     bloom.b == bloom.b ? bloom.b : 0.0);
        color += bloom * intensity;
    }
    if (ssgiGain > 0.001)
        color += max(texture(ssgiTex, uv).rgb, vec3(0.0)) * ssgiGain;

    finalColor = vec4(color, 1.0);
}
