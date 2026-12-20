#version 440
// "Auroras" by nimitz 2017 (@stormoid), modified. License CC BY-NC-SA 3.0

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

#define STEPS 30
const float STRIDE = 50.0 / float(STEPS);
const mat2 m2 = mat2(0.95534, 0.29552, -0.29552, 0.95534);

mat2 mm2(float a) { float c = cos(a), s = sin(a); return mat2(c, s, -s, c); }
float tri(float x) { return clamp(abs(fract(x) - .5), 0.01, 0.49); }
vec2 tri2(vec2 p) { return vec2(tri(p.x) + tri(p.y), tri(p.y + tri(p.x))); }

float triNoise2d(vec2 p, mat2 spin)
{
    float z = 1.8, z2 = 2.5, rz = 0.;
    p *= mm2(p.x * 0.06);
    vec2 bp = p;
    for (int i = 0; i < 5; i++) {
        vec2 dg = tri2(bp * 1.85) * .75;
        dg *= spin;
        p -= dg / z2;
        bp *= 1.3;
        z2 *= .45;
        z *= .42;
        p *= 1.21 + (rz - 1.0) * .02;
        rz += tri(p.x + tri(p.y)) * z;
        p *= -m2;
    }
    return clamp(1. / pow(rz * 29., 1.3), 0., .55);
}

float hash21(vec2 n) { return fract(sin(dot(n, vec2(12.9898, 4.1414))) * 43758.5453); }

vec4 aurora(vec3 ro, vec3 rd, vec2 fc)
{
    vec4 col = vec4(0), avgCol = vec4(0);
    mat2 spin = mm2(time * 0.06);
    float jitter = 0.006 * hash21(fc);
    float inv = 1.0 / (rd.y * 2. + 0.4);
    for (int j = 0; j < STEPS; j++) {
        float i = float(j) * STRIDE;
        float pt = ((.8 + pow(i, 1.4) * .002) - ro.y) * inv - jitter * smoothstep(0., 15., i);
        vec3 bpos = ro + pt * rd;
        float rzt = triNoise2d(bpos.zx, spin);
        vec4 col2 = vec4((sin(1. - vec3(2.15, -.5, 1.2) + i * 0.043) * 0.5 + 0.5) * rzt, rzt);
        avgCol = mix(avgCol, col2, .6);
        col += avgCol * exp2(-i * 0.065 - 2.5) * smoothstep(0., 5., i);
    }
    return col * clamp(rd.y * 15. + .4, 0., 1.) * 1.8 * STRIDE;
}

vec3 hash33(vec3 q)
{
    uvec3 p = uvec3(ivec3(q));
    p = p * uvec3(374761393U, 1103515245U, 668265263U) + p.zxy + p.yzx;
    p = p.yzx * (p.zxy ^ (p >> 3U));
    return vec3(p ^ (p >> 16U)) * (1.0 / float(0xffffffffU));
}

vec3 stars(vec3 p)
{
    vec3 c = vec3(0.);
    float scale = .15 * resolution.x;
    for (int k = 0; k < 3; k++) {
        float i = float(k);
        vec3 q = fract(p * scale) - 0.5;
        vec2 rn = hash33(floor(p * scale)).xy;
        float c2 = 1. - smoothstep(0., .6, length(q));
        c2 *= step(rn.x, .0005 + i * i * 0.001);
        c += c2 * (mix(vec3(1.0, 0.49, 0.1), vec3(0.75, 0.9, 1.), rn.y) * 0.1 + 0.9);
        p *= 1.3;
    }
    return c * c * .8;
}

vec3 bg(vec3 rd)
{
    float sd = pow(dot(normalize(vec3(-0.5, -0.6, 0.9)), rd) * 0.5 + 0.5, 5.);
    return mix(vec3(0.05, 0.1, 0.2), vec3(0.1, 0.05, 0.2), sd) * .63;
}

void main()
{
    vec2 fragCoord = vec2(qt_TexCoord0.x, 1.0 - qt_TexCoord0.y) * resolution;
    vec2 p = fragCoord / resolution - 0.5;
    p.x *= resolution.x / resolution.y;

    vec3 ro = vec3(0, 0, -6.7);
    vec3 rd = normalize(vec3(p, 1.3));
    rd.yz *= mm2(0.1);
    rd.xz *= mm2(-0.1 * resolution.x / resolution.y + sin(time * 0.05) * 0.2);

    bool sky = rd.y > 0.;
    float fade = smoothstep(0., 0.01, abs(rd.y)) * 0.1 + 0.9;
    vec3 col = bg(rd) * (sky ? fade : 0.6);
    rd.y = abs(rd.y);
    vec4 aur = smoothstep(0., sky ? 1.5 : 2.5, aurora(ro, rd, fragCoord)) * (sky ? fade : 1.0);
    col += stars(rd) * (sky ? 1.0 : 0.1);
    col = col * (1. - aur.a) + aur.rgb;
    if (!sky) {
        vec3 pos = ro + ((0.5 - ro.y) / rd.y) * rd;
        float nz2 = triNoise2d(pos.xz * vec2(.5, .7), mat2(1.0));
        col += mix(vec3(0.2, 0.25, 0.5) * 0.08, vec3(0.3, 0.3, 0.5) * 0.7, nz2 * 0.4);
    }
    fragColor = vec4(col * 0.85, 1.0) * qt_Opacity;
}
