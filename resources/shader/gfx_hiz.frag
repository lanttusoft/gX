//opencode: SSR Hi-Z min-reduction chain.
//   Level 0: exact copy of the hdrScene depth texture (R32F).
//   Levels 1..N: 2x2 MIN of the previous level - conservative for ray marching
//   (min-depth guarantees a surface is never averaged away in a coarse texel,
//   unlike GL-generate averaged mips which let rays tunnel through thin walls).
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
        //ai: reduced levels are written in the same orientation as level 0;
        //    flipping again inverted every mip. gl_FragCoord maps the output
        //    pixel to its exact 2x2 source block without the half-texel shift.
        ivec2 srcSize = textureSize(hizMap, srcLevel);
        ivec2 base = ivec2(gl_FragCoord.xy) * 2;
        float m = 1e9;
        for (int dy = 0; dy < 2; dy++)
        {
            for (int dx = 0; dx < 2; dx++)
            {
                ivec2 p = base + ivec2(dx, dy);
                if (p.x < srcSize.x && p.y < srcSize.y)
                    m = min(m, texelFetch(hizMap, p, srcLevel).r);
            }
        }
        //opencode: odd source dimensions leave one trailing row/column that
        //    a 2x2 floor reduction would otherwise never sample. Include it
        //    so the min chain stays conservative at the final levels.
        if (base.x + 2 < srcSize.x)
        {
            m = min(m, texelFetch(hizMap, ivec2(base.x + 2, base.y), srcLevel).r);
            if (base.y + 1 < srcSize.y)
                m = min(m, texelFetch(hizMap, ivec2(base.x + 2, base.y + 1), srcLevel).r);
            if (base.y + 2 < srcSize.y)
                m = min(m, texelFetch(hizMap, ivec2(base.x + 2, base.y + 2), srcLevel).r);
        }
        if (base.y + 2 < srcSize.y)
        {
            m = min(m, texelFetch(hizMap, ivec2(base.x, base.y + 2), srcLevel).r);
            if (base.x + 1 < srcSize.x)
                m = min(m, texelFetch(hizMap, ivec2(base.x + 1, base.y + 2), srcLevel).r);
            if (base.x + 2 < srcSize.x)
                m = min(m, texelFetch(hizMap, ivec2(base.x + 2, base.y + 2), srcLevel).r);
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
