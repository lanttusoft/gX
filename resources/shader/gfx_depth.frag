#version 330

in vec2 fragTexCoord;

//ai: opt-in alpha cutout for the sun depth pass. The material albedo is bound
//   to a dedicated 2D unit by the renderer; disabled models never sample it.
uniform sampler2D cutoutMap;
uniform int cutoutEnabled = 0;
uniform float cutoutThreshold = 0.5;
uniform vec2 cutoutUvScale = vec2(1.0, 1.0);
uniform vec2 cutoutUvOffset = vec2(0.0, 0.0);

void main() {
    //opencode: no color output - depth-only pass, GPU writes depth automatically
    //   Writing gl_FragDepth would disable early-Z; the interpolated depth is correct.
    if (cutoutEnabled == 1) {
        vec2 cutoutUv = cutoutUvScale * fragTexCoord - cutoutUvOffset;
        if (texture(cutoutMap, cutoutUv).a < cutoutThreshold) discard;
    }
}
