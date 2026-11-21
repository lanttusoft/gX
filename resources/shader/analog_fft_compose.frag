//[ai: idea=GX-I122, reason="filtered luma plus chroma bandwidth/delay/ghost"]
// Display-domain compose for the row-FFT lab: replace Y, then filter I/Q
// horizontally. CPU and GPU luma paths share this stage. Texel fetches keep
// the blur and delay deterministic at sharp testcard edges.
#version 330

#define MAX_CHROMA_RADIUS 4

in vec2 fragTexCoord;

uniform sampler2D inputTexture;
uniform sampler2D lumaTexture;
uniform vec2 resolution;
uniform float chromaRadius;
uniform float chromaDelay;
uniform float chromaGhost;

out vec4 finalColor;

vec4 sourceAt(ivec2 pixel)
{
    ivec2 size = ivec2(resolution);
    pixel = clamp(pixel, ivec2(0), size - ivec2(1));
    return texelFetch(inputTexture, pixel, 0);
}

vec2 chromaAt(ivec2 pixel)
{
    vec3 rgb = sourceAt(pixel).rgb;
    return vec2(
        dot(rgb, vec3(0.596, -0.274, -0.322)),
        dot(rgb, vec3(0.211, -0.523, 0.312)));
}

vec2 blurredChroma(int x, int y)
{
    vec2 sum = vec2(0.0);
    float count = 0.0;
    int radius = int(chromaRadius + 0.5);
    for (int i = -MAX_CHROMA_RADIUS; i <= MAX_CHROMA_RADIUS; i++) {
        if (abs(i) > radius) continue;
        sum += chromaAt(ivec2(x + i, y));
        count += 1.0;
    }
    return sum / max(count, 1.0);
}

void main()
{
    ivec2 size = ivec2(resolution);
    ivec2 pixel = clamp(ivec2(floor(fragTexCoord * resolution)),
        ivec2(0), size - ivec2(1));
    vec4 source = texelFetch(inputTexture, pixel, 0);
    float filteredY = texelFetch(lumaTexture, pixel, 0).r;
    int delayedX = clamp(pixel.x - int(chromaDelay + 0.5),
        0, size.x - 1);
    vec2 current = blurredChroma(pixel.x, pixel.y);
    vec2 delayed = blurredChroma(delayedX, pixel.y);
    vec2 iq = mix(current, delayed, clamp(chromaGhost, 0.0, 1.0));
    vec3 rgb = vec3(
        filteredY + 0.956 * iq.x + 0.621 * iq.y,
        filteredY - 0.272 * iq.x - 0.647 * iq.y,
        filteredY - 1.106 * iq.x + 1.703 * iq.y);
    finalColor = vec4(clamp(rgb, 0.0, 1.0), source.a);
}
