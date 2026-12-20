#version 440
// "Plants growing from nowhere" by paperu, modified.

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

#define TAU 6.283185307
#define PI 3.1415926535
#define MAX_D 30.0
#define LIM 0.001
#define STEPS 110

int mat_id;

mat2 rot(float a) { return mat2(cos(a), sin(a), -sin(a), cos(a)); }

float smin(float d1, float d2, float k)
{
    float h = clamp(0.5 + 0.5 * (d2 - d1) / k, 0.0, 1.0);
    return mix(d2, d1, h) - k * h * (1.0 - h);
}

float petal(vec3 p, float w)
{
    p.y -= .45;
    p.z -= .5;
    p.zy *= rot((w - .015) * 2.);
    float dcp = length(vec2(abs(p.x) + .25 + .25 * w, p.y)) - .5;
    p.x = abs(p.x);
    p.xz *= rot(-.25);
    return max(max(dcp, abs(length(p.yz) - .5) - .01), p.z);
}

float flower(vec3 p, float count, float w)
{
    p.xy *= rot(-(TAU / count) * floor((atan(p.x, p.y) / TAU + .5) * count) - PI - TAU / (count * 2.));
    return petal(p, w);
}

float df(vec3 p)
{
    p.y = -p.y;
    p.xz *= rot(1.016);
    p.xy *= rot(-0.640);
    float dd = 1e9, ee = 1e9;
    vec2 n = vec2(cos(PI * .125), sin(PI * .125));
    for (int k = 0; k < 3; k++) {
        float g = float(k);
        p = (k & 1) == 0 ? p.xzy : p.zxy;
        float r = length(p.xy);
        vec3 q = vec3(log(r) - time * (.1 + ((g + 1.) * .051)), atan(p.x, p.y), p.z / r);
        float e = dot(q.xy, n), f = dot(q.xy, vec2(n.y, -n.x));
        e = mod(e, 1.2021) - .60105;
        f += 1.3;
        bool red = mod(floor(f / .65) + g, 3.) == 0.;
        f = mod(f, .65) - .325;
        float d = (length(vec2(e, q.z)) - 0.015 / r) * r;
        dd = smin(dd, d, .1);
        float ff = flower(vec3(e, f, q.z + .06) * 4., smoothstep(-1., 1., r * r) * (red ? 5. : 2.),
                          smoothstep(1., 0., r * r)) * .25 * r;
        if (ff <= ee) {
            ee = ff;
            mat_id = red ? 1 : 0;
        }
    }
    if (dd <= ee) mat_id = 0;
    return min(dd, ee) * .8;
}

vec3 calcNormal(vec3 p)
{
    const vec2 k = vec2(1, -1);
    const float h = .0005;
    return normalize(k.xyy * df(p + k.xyy * h) + k.yyx * df(p + k.yyx * h)
                     + k.yxy * df(p + k.yxy * h) + k.xxx * df(p + k.xxx * h));
}

void main()
{
    vec2 fragCoord = vec2(qt_TexCoord0.x, 1.0 - qt_TexCoord0.y) * resolution;
    vec2 st = (fragCoord - resolution * .5) / resolution.x;
    vec3 c = vec3(0., 0., -10.), rd = normalize(vec3(st, 1.));
    vec3 sky = vec3(0.955, 0.912, 0.931) - dot(st, st) * .2;
    vec3 color = sky;
    float fall = smoothstep(0.5, 3., dot(st, st) * 10.);

    float t = 0.;
    bool hit = false;
    if (fall < 1.) {
        for (int i = 0; i < STEPS; i++) {
            float d = df(c + rd * t);
            if (d < max(LIM, t * .00015)) { hit = true; break; }
            t += d;
            if (t > 25.) break;
        }
    }
    if (hit) {
        vec3 p = c + rd * t;
        int id = mat_id;
        float diff = max(0., dot(calcNormal(p), normalize(vec3(0., 1., -.1))));
        color = mix(vec3(0.500, 0.763, 0.915), vec3(1.), diff);
        color *= id == 1 ? vec3(0.905, 0.170, 0.292) : vec3(0.885, 0.882, 0.945);
        color = mix(color, sky, smoothstep(20., 25., t));
        color = mix(color, sky, fall);
    }
    fragColor = vec4(color, 1.0) * qt_Opacity;
}
