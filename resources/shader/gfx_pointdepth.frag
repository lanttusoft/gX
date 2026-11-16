#version 330

in vec3 worldPos;
in vec2 fragTexCoord;

uniform vec3 lightPos;
uniform float farPlane = 50.0;

//ai: opt-in point-depth alpha cutout; the renderer binds the material albedo
//   on the dedicated depth-pass unit. Disabled casters never sample it.
uniform sampler2D cutoutMap;
uniform int cutoutEnabled = 0;
uniform float cutoutThreshold = 0.5;
uniform vec2 cutoutUvScale = vec2(1.0, 1.0);
uniform vec2 cutoutUvOffset = vec2(0.0, 0.0);

out vec4 fragColor;

void main() {
    if (cutoutEnabled == 1) {
        vec2 cutoutUv = cutoutUvScale * fragTexCoord - cutoutUvOffset;
        if (texture(cutoutMap, cutoutUv).a < cutoutThreshold) discard;
    }
    float depth = length(worldPos - lightPos);
    gl_FragDepth = depth / farPlane;
    fragColor = vec4(0.0, 0.0, 0.0, 1.0);
}
