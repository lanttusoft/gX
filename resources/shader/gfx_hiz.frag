//opencode: SSR Hi-Z min-reduction chain.
//   Level 0: exact copy of the hdrScene depth texture (R32F).
//   Levels 1..N: exact 2x2 MIN of the previous level - conservative for ray
//   marching (min-depth guarantees a surface is never averaged away in a
//   coarse texel, unlike GL-generate averaged mips which let rays tunnel
//   through thin walls). An odd source tail is included once by the final
//   destination block. GX_SSR_HIZ_SCRATCH=0 keeps the legacy A/B control.
#version 330

uniform sampler2D depthMap;   // hdrScene depth (level 0 source, bottom-left UV)
uniform sampler2D hizMap;     // previous Hi-Z level (reduce source)
uniform int mode;             // 0 = copy depth -> level 0, 1 = min-reduce from hizMap
uniform int srcLevel;         // hizMap level to fetch from (mode 1)
uniform int hizScratchMode = 0; // 1 = scratch target + exact 2x2/odd-tail reduction

in vec2 fragTexCoord;
out float outDepth;

void main() {
    //opencode: error sentinel - outDepth=1.0 (far) if never written
    outDepth = 1.0;
    //opencode: flip Y - screen Y-down vs texture Y-up convention (matches gfx_ssr.frag)
    vec2 uv = vec2(fragTexCoord.x, 1.0 - fragTexCoord.y);
    if (mode == 0)
    {
        outDepth = texture(depthMap, uv).r;
    }
    else if (mode == 2)
    {
        //ai: scratch -> destination mip copy; both are already in the same
        //    orientation, so preserve the exact texel grid.
        outDepth = texelFetch(hizMap, ivec2(gl_FragCoord.xy), 0).r;
    }
    else if (hizScratchMode == 1)
    {
        //ai: exact 2x2 footprint. Only the final destination coordinate of
        //    an odd source dimension expands to a 3x3 block so the trailing
        //    source row/column is not lost; interior blocks never overlap.
        //    gl_FragCoord maps the output pixel to its source block without a
        //    half-texel shift and reduced levels keep level 0's orientation.
        ivec2 srcSize = textureSize(hizMap, srcLevel);
        ivec2 base = ivec2(gl_FragCoord.xy) * 2;
        ivec2 maxCoord = srcSize - 1;
        int limitX = (base.x + 2 == srcSize.x - 1) ? 3 : 2;
        int limitY = (base.y + 2 == srcSize.y - 1) ? 3 : 2;
        float m = 1e9;
        for (int dy = 0; dy < limitY; dy++)
        {
            for (int dx = 0; dx < limitX; dx++)
            {
                ivec2 p = min(base + ivec2(dx, dy), maxCoord);
                m = min(m, texelFetch(hizMap, p, srcLevel).r);
            }
        }
        outDepth = m;
    }
    else
    {
        //opencode: legacy admitted reduction path, retained until the corrected
        //    scratch chain clears the visual reflection suite.
        ivec2 srcSize = textureSize(hizMap, srcLevel);
        ivec2 base = ivec2(uv * vec2(srcSize));
        base = min(base, srcSize - 1);
        float m = 1e9;
        for (int dy = 0; dy < 2; dy++)
        {
            for (int dx = 0; dx < 2; dx++)
                m = min(m, texelFetch(hizMap, base + ivec2(dx, dy), srcLevel).r);
        }
        outDepth = m;
    }
}
