//[ai: idea=GX-I122, reason="recombine filtered luma with original chroma"]
// Display-domain compose for the row-FFT lab: replace Y only.
#version 330

in vec2 fragTexCoord;

uniform sampler2D inputTexture;
uniform sampler2D lumaTexture;

out vec4 finalColor;

void main()
{
    vec4 source = texture(inputTexture, fragTexCoord);
    float filteredY = texture(lumaTexture, fragTexCoord).r;
    float i = dot(source.rgb, vec3(0.596, -0.274, -0.322));
    float q = dot(source.rgb, vec3(0.211, -0.523, 0.312));
    vec3 rgb = vec3(
        filteredY + 0.956 * i + 0.621 * q,
        filteredY - 0.272 * i - 0.647 * q,
        filteredY - 1.106 * i + 1.703 * q);
    finalColor = vec4(clamp(rgb, 0.0, 1.0), source.a);
}
