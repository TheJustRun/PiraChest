#version 440
// "another synthwave sunset thing" (Shadertoy), modified.

layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;

layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float time;
    float deltaTime;
    vec2 resolution;
    vec2 mousePosition;
    vec2 mouseVelocity;
    vec2 clickPosition;
    float clickTime;
    vec2 windowPosition;
    vec2 windowVelocity;
    float windowMovement;
    float movementSpeed;
    float scrollPosition;
    vec4 accentColor;
    float pageIndex;
    float tiltAngle;
    float tiltVelocity;
};

#define STEPS 96
#define SPEED 10.0

float jTime;

float pow512(float a) { a *= a; a *= a; a *= a; a *= a; a *= a; a *= a; a *= a; a *= a; return a * a; }
float hash21(vec2 co) { return fract(sin(dot(co, vec2(1.9898, 7.233))) * 45758.5433); }

float height(vec2 uv)
{
    float a = smoothstep(1., 8., abs(uv.x));
    if (a <= 0.) return 0.;
    float w = 1. - .4 * pow512(.51 + .49 * sin((.02 * (uv.y + .5 * uv.x) - jTime) * 2.));
    float h = hash21(uv);
    return a * h * sqrt(h) * w * .125;
}

vec2 trinoise(vec2 uv)
{
    uv.x *= 1.22474487;
    uv.y -= .5 * uv.x;
    vec2 d = fract(uv);
    uv -= d;
    bool c = d.x + d.y > 1.;
    vec2 dd = 1. - d;
    vec2 da = c ? dd : d, db = c ? d : dd;
    float nn = height(uv + float(c));
    float n2 = height(uv + vec2(1, 0));
    float n3 = height(uv + vec2(0, 1));
    float nmid = mix(n2, n3, d.y);
    float ns = mix(nn, c ? n2 : n3, da.y);
    float dx = da.x / db.y;
    return vec2(mix(ns, nmid, dx), min(min((1. - dx) * db.y, da.x), da.y));
}

vec2 map(vec3 p)
{
    vec2 n = trinoise(p.xz);
    return vec2(p.y - 2. * n.x, n.y);
}

vec3 grad(vec3 p)
{
    const vec2 e = vec2(.005, 0);
    float a = map(p).x;
    return vec3(map(p + e.xyy).x - a, map(p + e.yxy).x - a, map(p + e.yyx).x - a) / e.x;
}

vec2 intersect(vec3 ro, vec3 rd)
{
    float d = 0.;
    for (int i = 0; i < STEPS; i++) {
        vec3 p = ro + d * rd;
        if (p.y > 2. && rd.y >= 0.) break;
        vec2 s = map(p);
        d += s.x * .5;
        if (abs(s.x) < .003 * d) return vec2(d, s.y);
        if (d > 60. || p.y > 2.) break;
    }
    return vec2(-1);
}

float starnoise(vec3 rd)
{
    float c = 0.;
    vec3 p = normalize(rd) * 300.;
    for (int k = 0; k < 3; k++) {
        float i = float(k);
        vec3 q = fract(p) - .5;
        vec3 id = floor(p);
        c += smoothstep(.5, 0., length(q)) * step(hash21(id.xz / id.y), .06 - i * i * 0.005);
        p = p * .6 + .5 * p * mat3(.6, 0, .8, 0, 1, 0, -.8, 0, .6);
    }
    c *= c;
    float g = dot(sin(rd * 10.512), cos(rd.yzx * 10.512));
    c *= smoothstep(-3.14, -.9, g) * .5 + .5 * smoothstep(-.3, 1., g);
    return c * c;
}

vec3 gsky(vec3 rd, vec3 ld, bool mask)
{
    float haze = exp2(-5. * (abs(rd.y) - .2 * dot(rd, ld)));
    float st = mask && haze < 1. ? starnoise(rd) * (1. - haze) : 0.;
    vec3 col = clamp(mix(vec3(.4, .1, .7), vec3(.7, .1, .4), haze) + st, 0., 1.);
    if (mask) {
        float sun = smoothstep(.21, .2, distance(rd, ld));
        if (sun > 0.) {
            sun *= smoothstep(-.8, 0., sin(3.1 * exp(-(rd.y - ld.y) * 14.)));
            col = mix(col, vec3(1., .8, .4) * .75, sun);
        }
    }
    return col;
}

void main()
{
    vec2 fragCoord = vec2(qt_TexCoord0.x, 1.0 - qt_TexCoord0.y) * resolution;
    vec2 uv = (2. * fragCoord - resolution) / resolution.y;
    jTime = mod(time, 4000.);
    vec3 ro = vec3(0., 1., -20000. + jTime * SPEED);
    vec3 rd = normalize(vec3(uv, 4. / 3.));
    vec2 hit = rd.y < 0.0 ? intersect(ro, rd) : vec2(-1.0);
    float d = hit.x;
    vec3 ld = normalize(vec3(0, .125 + .05 * sin(.1 * jTime), 1));
    vec3 col = gsky(rd, ld, d < 0.);
    if (d > 0.) {
        vec3 n = normalize(grad(ro + d * rd));
        float diff = dot(n, ld) + .1 * n.y;
        vec3 ground = vec3(.1, .11, .18) * diff;
        vec3 rfcol = gsky(reflect(rd, n), ld, true);
        ground = mix(ground, rfcol, .05 + .95 * pow(max(1. + dot(rd, n), 0.), 5.));
        ground = mix(ground, vec3(.8, .1, .92), smoothstep(.05, .0, hit.y));
        col = mix(col, ground, exp2(-d * vec3(.14, .1, .28)));
    }
    fragColor = vec4(clamp(col, 0., 1.) * 0.85, 1.0) * qt_Opacity;
}
