//opencode: particle velocity fragment shader — valid motion plus opaque flag.
#version 430
#if defined(GX_GLSL_ES)
#define GX_UNIFORM_LOC(n)
#else
#define GX_UNIFORM_LOC(n) layout(location = n)
#endif

layout(location = 0) in vec2 vVel;
GX_UNIFORM_LOC(16) uniform float uGlass = 1.0;
layout(location = 0) out vec4 fragColor;

void main()
{
    fragColor = vec4(vVel, 1.0, uGlass);
}
