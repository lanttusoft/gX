//ai: display transform — the only HDR→display boundary. Scene-linear input,
//    exposure, optional filmic operator, optional display-referred grading,
//    transfer encode and quantization dither. Raw keeps exposure + transfer
//    only. Bloom/SSGI composition happens before this pass.
#version 330

in vec2 fragTexCoord;

uniform sampler2D sceneTex;
uniform float exposure = 1.0;
uniform float vignette = 0.0;
uniform float saturation = 1.0;
uniform float contrast = 1.0;
uniform int enableACES = 1;
uniform int enableAgX = 0;
uniform int neutralDisplay = 0;
uniform int rawDisplay = 0;
uniform int enableGamma = 1;
uniform int ditherMode = 1;
uniform float ditherSeed = 0.0;
uniform float ditherStrength = 1.5;

out vec4 finalColor;

vec3 linearToSrgb(vec3 c) { return pow(c, vec3(1.0 / 2.2)); }

//opencode: ACES filmic tone mapping - Narkowicz 2015 fit.
vec3 toneMapACES(vec3 hdr) {
    vec3 x = hdr * exposure;
    float a = 2.51; float b = 0.03;
    float c = 2.43; float d = 0.59; float e = 0.14;
    return clamp((x * (a * x + b)) / (x * (c * x + d) + e), 0.0, 1.0);
}

//opencode: AgX display rendering transform (Sobotka minimal polynomial).
const mat3 agxInset = mat3(
    0.842479062253094,  0.0423282422610123, 0.0423756549057051,
    0.0783847640618072, 0.878468636469772,   0.0788494065771596,
    0.0792237451477643, 0.0791661274605434,  0.879142973793104);
const mat3 agxOutset = mat3(
    1.19687900512017,   -0.0980208811401368, -0.0990297440797205,
    -0.0528968517574562, 1.15190312990417,   -0.0989611768448433,
    -0.0529716355144438, -0.0989611768448433, 1.15107367264116);

vec3 agxDefaultContrastApprox(vec3 x) {
    vec3 x2 = x * x;
    vec3 x4 = x2 * x2;
    return 15.5     * x4 * x2
         - 40.14    * x4 * x
         + 31.96    * x4
         - 6.868    * x2 * x
         + 0.4298   * x2
         + 0.1191   * x
         - 0.00232;
}

vec3 toneMapAgX(vec3 hdr) {
    vec3 val = agxInset * (hdr * exposure);
    const float minEv = -12.47393;
    const float maxEv =   4.026069;
    val = clamp(log2(max(val, vec3(1e-10))), vec3(minEv), vec3(maxEv));
    val = (val - minEv) / (maxEv - minEv);
    val = agxDefaultContrastApprox(val);
    vec3 outLin = agxOutset * val;
    outLin = pow(max(outLin, vec3(0.0)), vec3(2.2));
    return clamp(outLin, 0.0, 1.0);
}

vec3 toneMapReinhard(vec3 hdr) {
    vec3 mapped = hdr * exposure;
    return mapped / (mapped + vec3(1.0));
}

float bayer4x4(vec2 pixel) {
    int x = int(mod(pixel.x, 4.0));
    int y = int(mod(pixel.y, 4.0));
    int index = y * 4 + x;
    if (index == 0) return 0.0;
    if (index == 1) return 8.0;
    if (index == 2) return 2.0;
    if (index == 3) return 10.0;
    if (index == 4) return 12.0;
    if (index == 5) return 4.0;
    if (index == 6) return 14.0;
    if (index == 7) return 6.0;
    if (index == 8) return 3.0;
    if (index == 9) return 11.0;
    if (index == 10) return 1.0;
    if (index == 11) return 9.0;
    if (index == 12) return 5.0;
    if (index == 13) return 13.0;
    if (index == 14) return 7.0;
    return 15.0;
}

float ditherSample(vec2 pixel) {
    if (ditherMode == 0) return 0.5;
    vec2 seededPixel = pixel + vec2(ditherSeed, ditherSeed * 1.6180339);
    if (ditherMode == 2)
        return (bayer4x4(seededPixel) + 0.5) / 16.0;
    if (ditherMode == 3)
        return fract(sin(dot(seededPixel, vec2(12.9898, 78.233))) * 43758.5453);
    return fract(52.9829189 * fract(dot(seededPixel, vec2(0.06711056, 0.00583715))));
}

void main() {
    finalColor = vec4(1.0, 0.0, 1.0, 1.0);
    vec2 uv = vec2(fragTexCoord.x, 1.0 - fragTexCoord.y);
    vec3 color = max(textureLod(sceneTex, uv, 0.0).rgb, vec3(0.0));

    //ai: Raw is the diagnostic display transform: exposure, clamp, transfer.
    //    It deliberately skips the filmic curve, vignette, grading and dither.
    if (rawDisplay == 1) {
        color = clamp(color * exposure, 0.0, 1.0);
        if (enableGamma == 1) color = linearToSrgb(color);
        finalColor = vec4(color, 1.0);
        return;
    }

    if (enableAgX == 1)
        color = toneMapAgX(color);
    else if (enableACES == 1)
        color = toneMapACES(color);
    else if (neutralDisplay == 1) {
        //ai: neutral operator: exposure, clamp, transfer. No filmic curve,
        //    vignette, grading or dither; bloom was already composed in HDR.
        color = clamp(color * exposure, 0.0, 1.0);
        if (enableGamma == 1) color = linearToSrgb(color);
        finalColor = vec4(color, 1.0);
        return;
    }
    else
        color = toneMapReinhard(color);

    vec2 vigUv = uv - 0.5;
    float vig = 1.0 - dot(vigUv, vigUv) * 2.0 * vignette;
    color *= clamp(vig, 0.0, 1.0);

    float lum = dot(color, vec3(0.299, 0.587, 0.114));
    color = mix(vec3(lum), color, saturation);
    color = clamp((color - 0.5) * contrast + 0.5, 0.0, 1.0);

    if (enableGamma == 1) color = linearToSrgb(color);
    color += (ditherSample(gl_FragCoord.xy) - 0.5) * (ditherStrength / 255.0);

    finalColor = vec4(color, 1.0);
}
