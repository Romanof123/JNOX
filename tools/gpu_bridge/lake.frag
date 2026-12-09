// Fragment coordinates are top-down so glReadPixels can stream directly to VGA.
uniform vec4 paint;
out vec4 pixel;

float hash(vec2 p) {
    vec3 q = fract(p.xyx * vec3(.1031, .1030, .0973));
    q += dot(q, q.yzx + 33.33);
    return fract((q.x + q.y) * q.z);
}

float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x),
               mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
}

float terrain(vec2 p) {
    float value = 0.0;
    float amplitude = .5;
    for (int i = 0; i < 6; i++) {
        value += amplitude * noise(p);
        p = p * 2.13 + 9.45;
        amplitude *= .48;
    }
    return value;
}

float tree(vec2 p) {
    float scale = hash(vec2(floor(p.x), 7.0));
    float y = p.y / (.5 + .5 * scale);
    float radius = .43 * (1.0 - y) * (.6 + .4 * fract(y * 6.0));
    return (y > 0.0 && y < 1.0 && abs(fract(p.x) - .5) < radius) ? 1.0 : 0.0;
}

void main() {
    vec2 uv = gl_FragCoord.xy / vec2(768, 432);
    float horizon = .658;
    float depth = max(uv.y - horizon, 0.0);
    vec2 p = uv;
    float wave = terrain(uv * vec2(24.0, 245.0));
    if (depth > 0.0) {
        p.y = horizon - depth + (wave - .5) * (.015 + .20 * depth);
        p.x += (noise(uv * vec2(17, 195)) - .5) * (.01 + depth * .23);
    }
    vec2 sun = (p - vec2(.637, .405)) * vec2(1.777778, 1);
    float d = length(sun);
    vec3 color = mix(vec3(.032, .061, .179), vec3(.23, .32, .62), smoothstep(-.04, .33, p.y));
    color = mix(color, vec3(.96, .399, .451), smoothstep(.19, .51, p.y));
    color += vec3(.46, .30, .055) * exp(-5.3 * d);
    vec2 stars = p * vec2(245, 138);
    if (hash(floor(stars)) > .982)
        color += .85 * (1.0 - smoothstep(.03, .26, length(fract(stars) - .5))) *
                 (1.0 - smoothstep(.055, .32, p.y));
    float cloud = terrain(vec2(p.x * 6.0 + p.y * 3.2, p.y * 24.0));
    color = mix(color, vec3(1, .62, .51), smoothstep(.52, .78, cloud) * smoothstep(.08, .40, p.y));
    color += paint.rgb * .21 * exp(-14.0 * abs(d - .098));
    color = mix(color, paint.rgb, 1.0 - smoothstep(.096, .099, d));

    for (int i = 0; i < 5; ++i) {
        float layer = float(i);
        float peak = terrain(vec2(p.x * (6.0 + layer), layer * 21.23 + 11.0));
        float ridge = .526 + layer * .047 - peak * .188 -
                      abs(p.x - .61) * (.30 - layer * .025);
        float forest = i >= 3 ? tree(vec2(p.x * 187.0, (ridge - p.y) * 42.0)) : 0.0;
        vec3 rock = mix(vec3(.584, .263, .431), vec3(.025, .097, .185), layer * .25);
        rock += vec3(.49, .215, .10) * exp(-4.0 * d) * (1.0 - .21 * layer);
        rock += vec3(.10, .115, .132) * smoothstep(ridge, ridge + .085, p.y);
        color = mix(color, rock, max(forest, smoothstep(ridge - .001, ridge + .001, p.y)));
    }
    if (depth > 0.0) {
        color = mix(color, vec3(.045, .14, .245), .27 + .8 * depth);
        float glow = exp(-abs(p.x - .637) * 15.0);
        color += glow * vec3(.74, .29, .114) * (.28 + wave);
        color = mix(color, paint.rgb, smoothstep(.49, .71, wave) *
                    exp(-abs(p.x - .637) * 28.0) * .94);
        color += vec3(.3, .4, .5) * smoothstep(.63, .82, wave) * depth;
    }

    float shore = .927 - pow(abs(uv.x - .55) * 1.85, 3.0) * .31 +
                  terrain(vec2(uv.x * 7.0, 2.8)) * .17;
    float firs = tree(vec2(uv.x * 41.0, (shore - uv.y) * 4.0));
    color = mix(color, vec3(.014, .041, .099), max(firs, step(shore, uv.y)));
    pixel = vec4(color, 1.0);
}
