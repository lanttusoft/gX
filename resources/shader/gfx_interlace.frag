#version 330

in vec2 fragTexCoord;

uniform sampler2D sceneTex;
uniform int interlaceMode = 0;      //opencode: 0 off, 1 horizontal, 2 vertical, 3 dot
uniform float interlaceStrength = 0.35;
uniform float interlacePhase = 0.0;

out vec4 finalColor;

void main() {
    //opencode: final display treatment samples the already presented LDR image.
    vec2 uv = vec2(fragTexCoord.x, 1.0 - fragTexCoord.y);
    vec4 source = texture(sceneTex, uv);
    vec3 color = source.rgb;
    float x = floor(gl_FragCoord.x + interlacePhase);
    float y = floor(gl_FragCoord.y + interlacePhase);
    float interlaceActive = 0.0;
    if (interlaceMode == 1) interlaceActive = mod(y, 2.0);
    else if (interlaceMode == 2) interlaceActive = mod(x, 2.0);
    else if (interlaceMode == 3) interlaceActive = mod(x + y, 2.0);
    float strength = clamp(interlaceStrength, 0.0, 1.0);
    color *= 1.0 - interlaceActive * (0.45 * strength);
    //ai: GX-I197 — preserve the caller's alpha through the scanline pass.
    finalColor = vec4(color, source.a);
}
