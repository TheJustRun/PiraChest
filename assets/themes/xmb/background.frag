#version 440

layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;

layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;

    float time;
    float deltaTime;
    vec2  resolution;
    vec2  mousePosition;
    vec2  mouseVelocity;
    vec2  clickPosition;
    float clickTime;
    vec2  windowPosition;
    vec2  windowVelocity;
    float windowMovement;
    float movementSpeed;
    float scrollPosition;
    vec4  accentColor;
    float pageIndex;
    float tiltAngle;
    float tiltVelocity;
};

const vec2 scale = vec2(7., 5.);
const float strength = 1.;

float sinOffset(float x) {
    return 0.2 * sin((time + x) * 0.3);
}

float getY(float i, float t, float xs, float off) {
    float a = (1. + (sin(i) * 0.04)) * i + t;
    return off + (sin(a * 1.2) * sin(xs * 0.5 * cos(a) - t * 3. + a)) / scale.y;
}

float fabric(float low, float high, float p, float px) {
    if (p < low - px || p > high + px) {
        return 0.;
    }
    float cover = clamp((p - low) / px + 0.5, 0., 1.) * clamp((high - p) / px + 0.5, 0., 1.);
    high -= low;
    p -= low;
    p /= high;
    p = p * 2. - 1.;
    return cover * (p * p + 0.1) / high / 100. * strength;
}

float N21(vec2 p) {
    vec3 a = fract(vec3(p.xyx) * vec3(213.897, 653.453, 253.098));
    a += dot(a, a.yzx + 79.76);
    return fract((a.x + a.y) * a.z);
}

vec2 N22(vec2 p) {
    float n = N21(p);
    return vec2(n, N21(p + n));
}

vec4 node(vec2 cell) {
    float t = time + 10.;
    vec2 n22 = N22(cell);
    float c = cos(n22.x * -t * 3.) * 2.;
    return vec4(cell, 0., 0.) + vec4(sin(n22.x * t), cos(n22.y * t), c * c * c - 2., sin(n22.y * -t)) * 0.4 + 0.5;
}

float glitter(vec2 uv) {
    vec4 p = node(floor(uv));
    float m = p.a * smoothstep(0., 3., 0.07 / distance(uv, p.xy) * p.z);
    return max(0., (m - 0.5) * 3.);
}

vec3 gradient(float y) {
    vec3 base_top = vec3(0.16, 0.13, 0.35);
    vec3 base_bot = vec3(0.28, 0.16, 0.44);
    vec3 top = mix(base_top, accentColor.rgb, 0.35);
    vec3 bot = mix(base_bot, accentColor.rgb, 0.55);
    return mix(bot, top, clamp(y, 0.0, 1.0));
}

void main() {
    vec2 tc = qt_TexCoord0;
    vec2 fragCoordPix = tc * resolution;
    float t = 0.05 * time + 1000.;
    float oldY = getY(0., t, tc.x * scale.x, sinOffset(tc.x * scale.x));

    vec3 rgb = gradient(tc.y);

    vec2 uv = tc * 2. - 1.;
    float xs = uv.x * scale.x;
    float off = sinOffset(xs);
    vec3 fabricColor = mix(vec3(1.0), accentColor.rgb, 0.5);
    float px = 2. / resolution.y;
    for (float i = 1.; i < 6.; i++) {
        float Y = getY(i, t, xs, off);
        rgb += fabricColor * fabric(min(Y, oldY), max(Y, oldY), uv.y, px);
        oldY = Y;
    }

    float glitterStrength = max(0., 0.3 - abs(sinOffset(6. * uv.x) - uv.y));
    if (glitterStrength > 0.) {
        rgb += glitterStrength * (glitter(fragCoordPix / 100.) + glitter(fragCoordPix / 50.) + glitter(fragCoordPix / 25.));
    }

    fragColor = vec4(rgb, 1.) * qt_Opacity;
}
