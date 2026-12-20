#version 440
// "The Other Side", optimized. Aurora by nimitz 2017 (@stormoid), CC BY-NC-SA 3.0, modified.
// Hashes: Dave Hoskins (MIT). Gradient noise: Inigo Quilez (MIT).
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

#ifndef EXPOSURE
#define EXPOSURE 1.0
#endif

#define PI  3.14159265359
#define TAU 6.28318530718

const float CAM_HEIGHT = 1.2;
const float HORIZON    = 0.374;
const float FOCAL      = 1.5;

#ifndef AURORA_STEPS
#define AURORA_STEPS 32
#endif
#ifndef AURORA_STEPS_REFL
#define AURORA_STEPS_REFL 12
#endif
const float AURORA_REFL_GAIN = 0.3;

vec3 gCamPos = vec3(0.0, CAM_HEIGHT, 0.0);

vec3 skyBase(vec3 rd);
vec3 skyBase(vec3 rd, float starGain);
vec4 aurora(vec3 ro, vec3 rd, int steps);
vec3 skyFull(vec3 rd, int steps);
vec3 skyRefl(vec3 rd, vec3 rdAur, int steps);
vec3 water(vec3 ro, vec3 rd);
float waterSwellHeight(vec2 xz);
vec4 boat(vec3 ro, vec3 rd, float footprint, float soft, out float t);
float boatSeaHeight(vec2 xz);

mat2 rot(float a) {
    float c = cos(a), s = sin(a);
    return mat2(c, s, -s, c);
}

float hash11(float p) {
    p = fract(p * 0.1031);
    p *= p + 33.33;
    p *= p + p;
    return fract(p);
}

float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}

vec3 hash33i(ivec3 q) {
    uvec3 p = uvec3(q);
    p = p * uvec3(374761393U, 1103515245U, 668265263U) + p.zxy + p.yzx;
    p = p.yzx * (p.zxy ^ (p >> 3U));
    return vec3(p ^ (p >> 16U)) * (1.0 / float(0xffffffffU));
}

float noise(vec2 x) {
    vec2 i = floor(x);
    vec2 f = fract(x);
    vec2 u = f * f * (3.0 - 2.0 * f);
    float a = hash12(i);
    float b = hash12(i + vec2(1.0, 0.0));
    float c = hash12(i + vec2(0.0, 1.0));
    float d = hash12(i + vec2(1.0, 1.0));
    return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

vec3 srgbToLinear(vec3 c) { return pow(c, vec3(2.2)); }
vec3 linearToSrgb(vec3 c) { return pow(max(c, 0.0), vec3(1.0 / 2.2)); }

vec3 hexColor(int h) {
    return srgbToLinear(vec3((h >> 16) & 255, (h >> 8) & 255, h & 255) / 255.0);
}

const int   SKY_TOP        = 0x003f5b;
const int   SKY_LIFT       = 0x007280;
const float SKY_LIFT_H     = 0.17;
const int   SKY_HAZE       = 0x8ea5a0;
const int   SKY_BAND       = 0x262c2c;
const float SKY_BAND_Y     = 0.016;
const float SKY_BAND_W     = 0.014;

const float SKY_SIDE_AZ    = 0.38;
const float SKY_SIDE_WL    = 0.65;
const float SKY_HAZE_WL    = 0.42;
const float SKY_SIDE_WR    = 0.30;
const float SKY_GAIN_LO    = 0.70;
const float SKY_GAIN_HI    = 1.58;
const float SKY_HAZE_LO    = 0.08;
const float SKY_HAZE_HI    = 0.85;
const float SKY_HAZE_HLO   = 0.065;
const float SKY_HAZE_HHI   = 0.095;

const float SKY_DIM        = 0.90;
const float SKY_DIM_TL     = 0.80;
const vec4  SKY_DIM_TL_R   = vec4(-0.05, -0.45, 0.08, 0.36);

const float STAR_CELL[3]   = float[](0.0105, 0.020, 0.050);
const float STAR_PROB[3]   = float[](0.75, 0.6, 0.5);
const float STAR_PEAK[3]   = float[](0.16, 0.42, 1.1);
const float STAR_SKEW      = 2.6;
const float STAR_SIZE      = 2.2e-4;
const float STAR_AA        = 0.42;
const float STAR_EXT       = 0.055;

const float STAR_TWINKLE   = 0.14;
const float STAR_TW_LOW    = 1.6;
const float STAR_TW_RATE   = 4.0;
const float STAR_TW_OCT2   = 0.6;
const float STAR_TW_FAINT  = 0.25;
const float STAR_TW_BRIGHT = 0.35;
const float STAR_TW_CHROMA = 0.4;

vec3 starNoise(ivec2 id, int salt, float t) {
    float n = floor(t);
    float f = t - n;
    f = f * f * (3.0 - 2.0 * f);
    int z = 0x100000 + salt + 8 * int(n);
    return mix(hash33i(ivec3(id, z)), hash33i(ivec3(id, z + 8)), f) - 0.5;
}

vec3 skyStars(vec3 rd, float az) {
    float el = asin(clamp(rd.y, -1.0, 1.0));
    vec2 sp = vec2(az, el);
    float cosEl = cos(el);

    float pa = 1.0 / (resolution.y * FOCAL);
    float s2 = STAR_SIZE * STAR_SIZE;
    float sigma2 = s2 + (STAR_AA * pa) * (STAR_AA * pa);
    float ref = STAR_AA / (1080.0 * FOCAL);
    float norm = (s2 + ref * ref) / sigma2;

    float airmass = 1.0 / (max(rd.y, 0.0) + 0.012);
    float ext = exp(-STAR_EXT * airmass) * smoothstep(-0.005, 0.01, rd.y);
    float twAmt = STAR_TWINKLE * min(pow(max(airmass * 0.4, 1.0), 0.4), STAR_TW_LOW);
    float twChroma = STAR_TW_CHROMA * smoothstep(0.1, 0.02, rd.y);

    vec3 col = vec3(0.0);
    for (int i = 0; i < 3; i++) {
        float cell = STAR_CELL[i];
        vec2 g = sp / cell;
        vec2 id = floor(g);
        vec3 h = hash33i(ivec3(id, 7919 * i + 17));
        if (h.z > STAR_PROB[i]) continue;
        vec3 k = hash33i(ivec3(id, 7919 * i + 18));

        vec2 d = (fract(g) - (0.2 + 0.6 * h.xy)) * cell;
        d.x *= cosEl;
        float shape = exp(-dot(d, d) / (2.0 * sigma2));

        float u = h.z / STAR_PROB[i];
        float b = STAR_PEAK[i] * pow(k.x, STAR_SKEW);
        if (shape * b < 1e-5) continue;

        vec3 tint = mix(vec3(0.78, 0.9, 1.0), vec3(1.0), fract(u * 7.0));
        tint = u > 0.95 ? vec3(1.0, 0.9, 0.78) : tint;

        float tt = time * STAR_TW_RATE * (0.7 + 0.6 * k.y) + 113.0 * k.z;
        vec3 n = starNoise(ivec2(id), 2 * i + 1, tt) + STAR_TW_OCT2 * starNoise(ivec2(id), 2 * i + 2, 2.37 * tt);
        n *= 4.02 / sqrt(1.0 + STAR_TW_OCT2 * STAR_TW_OCT2);
        float sig = twAmt * mix(STAR_TW_FAINT, 1.0, smoothstep(0.02, STAR_TW_BRIGHT, b * ext));
        b *= exp(sig * n.x - 0.5 * sig * sig);
        tint *= 1.0 + sig * twChroma * vec3(n.y, -0.5 * n.y + 0.866 * n.z, -0.5 * n.y - 0.866 * n.z);

        float lod = smoothstep(3.0, 6.0, cell / pa);
        col += tint * (b * shape * lod);
    }
    return col * norm * ext;
}

vec3 skyBase(vec3 rd, float starGain, float dim) {
    float y = max(rd.y, 0.0);
    float az = atan(rd.x, rd.z);
    float s = az - SKY_SIDE_AZ;
    float sh = s / (s < 0.0 ? SKY_HAZE_WL : SKY_SIDE_WR);
    s /= s < 0.0 ? SKY_SIDE_WL : SKY_SIDE_WR;
    float side = exp(-s * s);
    float sideHaze = exp(-sh * sh);

    vec3 col = hexColor(SKY_TOP) + hexColor(SKY_LIFT) * exp(-(y * y) / (SKY_LIFT_H * SKY_LIFT_H));
    col *= mix(SKY_GAIN_LO, SKY_GAIN_HI, side);
    float hh = y / mix(SKY_HAZE_HLO, SKY_HAZE_HHI, sideHaze);
    float haze = mix(SKY_HAZE_LO, SKY_HAZE_HI, sideHaze) * exp(-hh * hh);
    col = mix(col, hexColor(SKY_HAZE), haze);
    float band = (y - SKY_BAND_Y) / SKY_BAND_W;
    col += hexColor(SKY_BAND) * max(1.0 - band * band, 0.0);
    float tl = smoothstep(SKY_DIM_TL_R.x, SKY_DIM_TL_R.y, az) * smoothstep(SKY_DIM_TL_R.z, SKY_DIM_TL_R.w, y);
    col *= mix(1.0, mix(SKY_DIM, SKY_DIM_TL, tl), dim);
    if (starGain > 0.0) col += skyStars(rd, az) * starGain;
    return col;
}

vec3 skyBase(vec3 rd, float starGain) { return skyBase(rd, starGain, 0.0); }
vec3 skyBase(vec3 rd) { return skyBase(rd, 1.0, 1.0); }

const vec4  AUR_ARC_A      = vec4(0.02, 0.50, 0.178, 0.020);
const vec4  AUR_ARC_B      = vec4(0.0, 0.88, 0.126, 0.016);
const vec2  AUR_SKEW       = vec2(0.95, 0.52);
const vec2  AUR_FALL       = vec2(0.0, 2.8);
const float AUR_FOOT       = 0.8;
const float AUR_ARC_B_GAIN = 1.25;
const float AUR_GLOW       = 0.05;
const float AUR_HALO       = 0.10;
const float AUR_HALO_W     = 0.22;
const float AUR_WOBBLE     = 0.010;
const float AUR_DRIFT      = 0.03;
const float AUR_TEX_SCALE  = 6.0;
const float AUR_RAYS       = 0.4;
const float AUR_RAY_FREQ   = 14.0;
const float AUR_BODY       = 0.15;
const float AUR_DENSITY    = 1.3;
const float AUR_STRIDE     = 0.0015;
const float AUR_LEAN       = 0.78;
const float AUR_EXPOSE     = 1.5;
const float AUR_TOE        = 1.8;
const float AUR_HORIZON    = 0.65;
const float AUR_LEFT_BOOST = 1.3;
const float AUR_INTENSITY  = 0.55;
const float AUR_OPACITY    = 0.35;
const vec3  AUR_COL_LOW    = vec3(0.05, 1.00, 0.62);
const vec3  AUR_COL_HIGH   = vec3(0.02, 0.55, 0.65);
const vec3  AUR_COL_CORE   = vec3(0.45, 0.85, 0.52);
const vec2  AUR_CORE       = vec2(0.55, 0.95);
const vec3  AUR_COL_HALO   = vec3(0.006, 0.16, 0.14);

const float AUR_MOTION     = 0.5;
const vec3  AUR_SLIDE      = vec3(0.3, 0.35, 0.07);

const vec2  AUR_SLIDE_VAR  = vec2(0.10, 0.06);
const vec2  AUR_SLIDE_RATE = vec2(0.26, -0.34);
const float AUR_WAVE       = 0.012;
const vec2  AUR_WAVE_RATE  = vec2(0.70, 0.90);
const vec2  AUR_SURGE      = vec2(0.24, 0.16);
const float AUR_SURGE_OCT  = 0.35;
const float AUR_SHIMMER    = 0.22;

mat2 aurMm2(float a) { float c = cos(a), s = sin(a); return mat2(c, s, -s, c); }
const mat2 AUR_M2 = mat2(0.95534, 0.29552, -0.29552, 0.95534);
float aurTri(float x) { return clamp(abs(fract(x) - 0.5), 0.01, 0.49); }
vec2 aurTri2(vec2 p) { return vec2(aurTri(p.x) + aurTri(p.y), aurTri(p.y + aurTri(p.x))); }

float triNoise2d(vec2 p, mat2 spin) {
    float z = 1.8;
    float z2 = 2.5;
    float rz = 0.0;
    p *= aurMm2(p.x * 0.06);
    vec2 bp = p;
    for (float i = 0.0; i < 5.0; i++) {
        vec2 dg = aurTri2(bp * 1.85) * 0.75;
        dg *= spin;
        p -= dg / z2;

        bp *= 1.3;
        z2 *= 0.45;
        z *= 0.42;
        p *= 1.21 + (rz - 1.0) * 0.02;

        rz += aurTri(p.x + aurTri(p.y)) * z;
        p *= -AUR_M2;
    }
    return clamp(1.0 / pow(rz * 29.0, 1.3), 0.0, 0.55);
}

void aurArcSetup(float phi, vec4 arc, float skew, float fall, float t, float tm, float dir,
                 out float e, out float invW) {
    float hw = arc.y * (phi > arc.x ? skew : 1.0);
    float x = (phi - arc.x) / hw;
    float d = 1.0 / (1.0 + fall * x * x);
    e = arc.z * (1.0 - x * x) * d;
    float slope = -2.0 * arc.z * x * (1.0 + fall) * d * d / hw;

    e += AUR_WOBBLE * (0.6 * sin(phi * 9.0 + t * AUR_DRIFT * 2.3) + 0.4 * sin(phi * 17.0 - t * AUR_DRIFT * 1.7 + 1.3));

    vec2 ph = vec2(7.0, 12.0) * phi - dir * mod(AUR_WAVE_RATE * tm, TAU) + vec2(0.7, 2.9) * dir;
    float wa = AUR_WAVE * AUR_MOTION;
    e += wa * (0.6 * sin(ph.x) + 0.4 * sin(ph.y));
    slope += wa * (0.6 * 7.0 * cos(ph.x) + 0.4 * 12.0 * cos(ph.y));

    float w = arc.w * (1.0 + AUR_FOOT * clamp(1.0 - e / arc.z, 0.0, 1.0));

    invW = 1.0 / (w * sqrt(1.0 + slope * slope));
}

float aurProfile(float y) {
    float y2 = y * y;
    return exp(-y2) + AUR_GLOW * exp(-y2 * 0.15);
}
const float AUR_CUT = 5.5;

vec4 aurora(vec3 ro, vec3 rd, int steps) {
    if (rd.y <= 0.0) return vec4(0.0);

    float t = time;
    float tm = t * AUR_MOTION;
    float phi = atan(rd.x, rd.z);
    float eA, iwA, eB, iwB;
    aurArcSetup(phi, AUR_ARC_A, AUR_SKEW.x, AUR_FALL.x, t, tm, 1.0, eA, iwA);
    aurArcSetup(phi, AUR_ARC_B, AUR_SKEW.y, AUR_FALL.y, t + 50.0, tm, -1.0, eB, iwB);

    float sA = mix(noise(vec2(phi * 4.0 + t * AUR_DRIFT * 0.4 - tm * AUR_SURGE.x, 3.1 + tm * AUR_SURGE.y)),
                   noise(vec2(phi * 9.0 - tm * AUR_SURGE.x * 1.7, 13.7 + tm * AUR_SURGE.y * 1.6)), AUR_SURGE_OCT);
    float sB = mix(noise(vec2(phi * 5.0 - t * AUR_DRIFT * 0.3 + tm * AUR_SURGE.x, 7.3 + tm * AUR_SURGE.y)),
                   noise(vec2(phi * 10.0 + tm * AUR_SURGE.x * 1.7, 21.1 + tm * AUR_SURGE.y * 1.6)), AUR_SURGE_OCT);

    float gA = mix(0.4, 0.7, smoothstep(0.42, 0.1, phi));
    gA *= 0.55 + 0.45 * sA;
    gA *= 1.0 + AUR_LEFT_BOOST * smoothstep(-0.15, -0.32, phi) * smoothstep(-0.54, -0.38, phi);

    float gB = AUR_ARC_B_GAIN * smoothstep(-0.34, -0.18, phi) * mix(0.85, 1.05, smoothstep(0.1, 0.3, phi));
    gB *= 0.55 + 0.45 * sB;
    gB *= mix(1.0, 0.15, smoothstep(0.22, 0.45, phi));
    if (gB < 1e-3) eB = -1.0;
    float vHi = max(eA + AUR_CUT / iwA, eB + AUR_CUT / iwB);
    float vLo = min(eA - AUR_CUT / iwA, eB - AUR_CUT / iwB);

    float hz = length(rd.xz);
    float pt0 = 1.0 / (rd.y * 2.0 + 0.4);
    float v0 = (1.0 / (pt0 * hz) - 0.4) * 0.5;
    vec2 hy = vec2(v0 - eA, v0 - eB) * vec2(iwA, iwB) * AUR_HALO_W;
    vec3 halo = AUR_COL_HALO * AUR_HALO * (gA * exp(-hy.x * hy.x) + gB * exp(-hy.y * hy.y));
    halo *= clamp(rd.y * 20.0 + AUR_HORIZON, 0.0, 1.0);

    float layMax = 0.8 + pow(50.0, 1.4) * AUR_STRIDE;
    float vMin = (0.8 / (layMax * pt0 * hz * pow(0.8 / layMax, AUR_LEAN)) - 0.4) * 0.5;
    if (vMin > vHi) return vec4(halo, 0.0);
    vec4 col = vec4(0.0);
    vec4 avgCol = vec4(0.0);

    float k = 50.0 / float(steps);
    float dither = hash12(gl_FragCoord.xy);
    vec3 origin = vec3(ro.x, 0.0, ro.z - 6.7);

    mat2 spin = aurMm2(mod(time * mix(0.06, AUR_SHIMMER, AUR_MOTION), TAU));
    float drift = AUR_MOTION * (AUR_SLIDE.x + AUR_SLIDE.y * sin(mod(AUR_SLIDE.z * tm, TAU)));
    vec2 slVar = AUR_SLIDE_VAR * AUR_MOTION;
    vec2 slPh = mod(AUR_SLIDE_RATE * tm, TAU) + vec2(2.0, 3.5) * phi + vec2(0.0, 1.7);
    vec2 sl0 = slVar * sin(slPh);
    float ds = drift + sl0.x + sl0.y;
    float phiT = phi + ds;
    float shiftX = hz * ds;

    for (int j = 0; j < steps; j++) {
        float i = (float(j) + dither) * k;
        float of = 0.006 * k * dither * smoothstep(0.0, 15.0, i);
        float lay = 0.8 + pow(i, 1.4) * AUR_STRIDE;
        float pt = lay * pt0 - of;

        float v = (0.8 / (pt * hz * pow(0.8 / lay, AUR_LEAN)) - 0.4) * 0.5;
        if (v < vLo) break;
        vec4 col2 = vec4(0.0);
        if (v < vHi) {
            float band = gA * aurProfile((v - eA) * iwA) + gB * aurProfile((v - eB) * iwB);

            vec2 bzx = origin.zx + pt * vec2(rd.z, rd.x + shiftX);
            vec2 tp = bzx * AUR_TEX_SCALE * (1.0 - AUR_RAYS)
                    + vec2(phiT * AUR_RAY_FREQ, v * AUR_RAY_FREQ * 0.25) * AUR_RAYS;
            float rzt = (AUR_BODY + triNoise2d(tp, spin)) * band * AUR_DENSITY;
            col2 = vec4(mix(AUR_COL_LOW, AUR_COL_HIGH, smoothstep(0.0, 50.0, i)) * rzt, rzt);
        }
        avgCol = mix(avgCol, col2, 0.5);
        col += avgCol * exp2(-i * 0.065 - 2.5) * smoothstep(0.0, 5.0, i) * k;
    }

    col *= clamp(rd.y * 20.0 + AUR_HORIZON, 0.0, 1.0);

    col = 1.0 - exp(-pow(col * AUR_EXPOSE, vec4(AUR_TOE)));
    float core = smoothstep(AUR_CORE.x, AUR_CORE.y, col.a);
    col.rgb = mix(col.rgb, AUR_COL_CORE * col.a, core);
    return vec4(col.rgb * AUR_INTENSITY + halo, col.a * AUR_OPACITY);
}

const float METEOR_SLOT      = 4.0;
const float METEOR_PROB      = 0.5;
const vec2  METEOR_X0        = vec2(0.88, 1.05);
const vec2  METEOR_Y0        = vec2(0.92, 1.02);
const vec2  METEOR_X1        = vec2(-0.05, 0.12);
const vec2  METEOR_SLOPE     = vec2(0.13, 0.17);
const float METEOR_Y_MIN     = 0.57;
const vec2  METEOR_LIFE      = vec2(0.6, 1.2);
const float METEOR_RISE      = 0.08;
const vec2  METEOR_FADE      = vec2(0.6, 0.95);
const float METEOR_FADE_LEN  = 0.3;
const float METEOR_PEAK      = 1.5;
const float METEOR_TAIL_GAIN = 0.4;
const float METEOR_TAIL      = 0.025;
const float METEOR_WIDTH     = 1.5e-4;
const float METEOR_AA        = 0.5;
const float METEOR_HEAD_W    = 1.7;
const vec3  METEOR_HEAD_COL  = vec3(1.0, 1.0, 0.97);
const vec3  METEOR_TAIL_COL  = vec3(0.78, 0.9, 1.0);
const vec3  METEOR_END_COL   = vec3(0.62, 0.95, 0.86);

vec3 meteorDir(vec2 f) {
    return normalize(vec3((f.x - 0.5) * (16.0 / 9.0), f.y - HORIZON, FOCAL));
}

vec3 meteors(vec3 rd) {

    float pa = 1.0 / (resolution.y * FOCAL);
    float w2 = METEOR_WIDTH * METEOR_WIDTH;
    float sig = sqrt(w2 + (METEOR_AA * pa) * (METEOR_AA * pa));
    float ref = sqrt(w2 + pow(METEOR_AA / (1080.0 * FOCAL), 2.0));
    float sigH = sig * METEOR_HEAD_W;

    vec3 col = vec3(0.0);
    float slot0 = floor(time / METEOR_SLOT);
    for (int i = 0; i < 2; i++) {
        float slot = slot0 - float(i);
        vec3 h = hash33i(ivec3(int(slot), 4507, 21));
        vec3 k = hash33i(ivec3(int(slot), 4507, 22));
        vec3 m = hash33i(ivec3(int(slot), 4507, 23));
        float life = mix(METEOR_LIFE.x, METEOR_LIFE.y, m.y);
        if (h.x > METEOR_PROB) continue;
        float t0 = slot * METEOR_SLOT + METEOR_SLOT * h.y;
        float u = (time - t0) / life;
        if (u <= 0.0 || u >= 1.0) continue;

        vec2 f0 = vec2(mix(METEOR_X0.x, METEOR_X0.y, k.x), mix(METEOR_Y0.x, METEOR_Y0.y, k.y));
        float x1 = mix(METEOR_X1.x, METEOR_X1.y, k.z);
        float dx = abs(x1 - f0.x) * (16.0 / 9.0);
        float slope = mix(METEOR_SLOPE.x, min(METEOR_SLOPE.y, (f0.y - METEOR_Y_MIN) / dx), m.x);
        vec3 p0 = meteorDir(f0);
        vec3 p1 = meteorDir(vec2(x1, f0.y - slope * dx));

        float c = dot(p0, p1);
        vec3 t = normalize(p1 - c * p0);
        float x = dot(rd, cross(p0, t));
        if (abs(x) > 6.0 * sigH) continue;
        float len = acos(c);
        float tl = METEOR_TAIL * (len / life) * mix(0.8, 1.2, m.z);
        float s = atan(dot(rd, t), dot(rd, p0));
        float d = len * u * (1.1 - 0.1 * u) - s;
        if (d < -6.0 * sigH || d > 8.0 * tl) continue;

        float fade = mix(METEOR_FADE.x, METEOR_FADE.y, h.z);
        float env = smoothstep(0.0, METEOR_RISE, u)
                  * (1.0 - smoothstep(fade, min(fade + METEOR_FADE_LEN, 1.0), u))
                  * mix(0.8, 1.0, smoothstep(0.0, 0.5, u));
        float bri = METEOR_PEAK * mix(0.45, 1.0, hash12(vec2(slot, 4507.0))) * env * (ref / sig);
        float head = exp(-(d * d + x * x) / (2.0 * sigH * sigH));
        float tail = exp(-x * x / (2.0 * sig * sig) - max(d, 0.0) / tl)
                   * smoothstep(-sig, sig, d) * smoothstep(0.0, 0.5 * tl, s);
        float f = 1.0 - exp(-max(d, 0.0) / tl);
        vec3 tc = mix(METEOR_TAIL_COL, METEOR_END_COL, f * f);
        col += bri * (METEOR_HEAD_COL * head + tc * (METEOR_TAIL_GAIN * tail));
    }
    return col;
}

const vec3  BOAT_POS        = vec3(0.0, 0.0, 13.0);
const float BOAT_YAW        = 0.42;
const float BOAT_LEN        = 3.8;
const float BOAT_BEAM       = 1.3;
const float BOAT_FREEBOARD  = 0.31;
const float BOAT_BOW_RISE   = 0.24;
const float BOAT_STERN_RISE = 0.10;
const float BOAT_BOW_RAKE   = 0.45;
const float BOAT_STERN_RAKE = 0.18;
const float BOAT_TRANSOM    = 0.58;
const float BOAT_WALL       = 0.025;
const float BOAT_RAIL       = 0.022;
const float BOAT_RAIL_H     = 0.04;
const float BOAT_LOCK_X     = -0.12;
const float BOAT_LOCK_H     = 0.09;
const float BOAT_OAR_LEN    = 2.2;
const float BOAT_OAR_IN     = 0.62;
const vec2  BOAT_OAR_SWEEP  = vec2(-0.55, -1.25);
const float BOAT_OAR_FEATHER = 0.6;
const float BOAT_OAR_DIP    = 0.12;
const vec2  BOAT_BLADE      = vec2(0.55, 0.19);

const vec3  BOAT_RIDE       = vec3(1.0, 0.85, 0.8);
const vec2  BOAT_PROBE      = vec2(1.45, 0.55);

const vec3  BOAT_ALBEDO     = vec3(0.09, 0.083, 0.075);
const vec3  BOAT_SKY        = vec3(0.004, 0.075, 0.13);
const vec3  BOAT_GLOW       = vec3(0.06, 0.24, 0.30);
const vec3  BOAT_SEA        = vec3(0.002, 0.10, 0.16);
const float BOAT_INSIDE_AO  = 0.35;
const float BOAT_REFL_BLUR  = 0.02;
const vec2  BOAT_SEA_REACH  = vec2(3.0, 5.0);
const int   BOAT_STEPS      = 48;

float boatSheer(float x) {
    float xn = clamp(x / (0.5 * BOAT_LEN) + 0.1, -1.0, 1.0);
    return BOAT_FREEBOARD + xn * xn * (xn > 0.0 ? BOAT_BOW_RISE * (0.7 + 0.3 * xn) : BOAT_STERN_RISE);
}
float boatStem(float y) {
    float s = clamp(y / (BOAT_FREEBOARD + BOAT_BOW_RISE), 0.0, 1.0);
    return 0.5 * BOAT_LEN - BOAT_BOW_RAKE * (1.0 - s) * (1.0 - s) + 0.6 * min(y, 0.0);
}
float boatTransom(float y) {
    return -0.5 * BOAT_LEN + BOAT_STERN_RAKE * (1.0 - clamp(y / (BOAT_FREEBOARD + BOAT_STERN_RISE), 0.0, 1.0));
}

float boatHalfBeam(float x, float y, float xs, float xt, float sheer) {
    float u = clamp((x - xt) / (xs - xt), 0.0, 1.0);
    float a = clamp((u - 0.42) / 0.58, 0.0, 1.0);
    float c = clamp((0.42 - u) / 0.42, 0.0, 1.0);
    float plan = (1.0 - a * a) * (1.0 - (1.0 - BOAT_TRANSOM) * c * c);
    float sect = pow(clamp((y + 0.3) / (sheer + 0.3), 0.0, 1.0), 0.35);
    return 0.5 * BOAT_BEAM * plan * sect;
}

float boatOar(vec3 q, float sweep) {
    float out_ = BOAT_OAR_LEN - BOAT_OAR_IN;
    float drop = asin((boatSheer(BOAT_LOCK_X) + 0.045 + BOAT_OAR_DIP) / out_);
    vec3 d = vec3(-sin(sweep) * cos(drop), -sin(drop), cos(sweep) * cos(drop));
    vec3 w = normalize(cross(vec3(0.0, 1.0, 0.0), d));
    vec3 n = cross(d, w);
    float cf = cos(BOAT_OAR_FEATHER), sf = sin(BOAT_OAR_FEATHER);
    vec3 wf = cf * w + sf * n, nf = cf * n - sf * w;
    float a = dot(q, d);
    float loom = length(q - clamp(a, -BOAT_OAR_IN, out_ - 0.5 * BOAT_BLADE.x) * d)
               - (a < -0.45 ? 0.016 : 0.021);

    float u = clamp((a - (out_ - BOAT_BLADE.x)) / BOAT_BLADE.x, 0.0, 1.0);
    float hw = BOAT_BLADE.y * (0.3 + 0.2 * sqrt(u));
    vec3 b = vec3(abs(a - (out_ - 0.5 * BOAT_BLADE.x)) - 0.5 * BOAT_BLADE.x,
                  abs(dot(q, wf)) - hw, abs(dot(q, nf)) - 0.012);
    float blade = length(max(b, 0.0)) + min(max(b.x, max(b.y, b.z)), 0.0);
    return min(loom, blade);
}

float boatSdf(vec3 p) {
    float sheer = boatSheer(p.x);
    float xs = boatStem(p.y), xt = boatTransom(p.y);
    float hb = boatHalfBeam(p.x, p.y, xs, xt, sheer);
    float ends = max(p.x - xs, xt - p.x);
    float hull = max(max(abs(p.z) - hb, p.y - sheer), max(ends, -0.3 - p.y));
    float cavity = max(max(abs(p.z) - (hb - BOAT_WALL), -0.15 - p.y),
                       max(p.x - (xs - 3.0 * BOAT_WALL), (xt + BOAT_WALL) - p.x));
    hull = max(hull, -cavity);

    float rail = max(max(abs(abs(p.z) - hb + 0.5 * (BOAT_WALL - BOAT_RAIL)) - 0.5 * (BOAT_WALL + BOAT_RAIL),
                         abs(p.y - sheer + 0.5 * BOAT_RAIL_H) - 0.5 * BOAT_RAIL_H),
                     max(p.x - xs + 0.05, xt + 0.01 - p.x));
    hull = min(hull, rail);

    float ls = boatSheer(BOAT_LOCK_X);
    float lz = boatHalfBeam(BOAT_LOCK_X, ls, boatStem(ls), boatTransom(ls), ls) - 0.5 * BOAT_WALL;
    vec3 l = vec3(p.x - BOAT_LOCK_X, p.y - ls, abs(p.z) - lz);
    vec3 b = abs(l - vec3(0.0, 0.015, 0.0)) - vec3(0.035, 0.015, 0.02);
    float lock = length(max(b, 0.0)) + min(max(b.x, max(b.y, b.z)), 0.0);
    vec2 horn = vec2(abs(l.x) - 0.028, l.z);
    lock = min(lock, max(length(horn) - 0.009, abs(l.y - 0.5 * BOAT_LOCK_H) - 0.5 * BOAT_LOCK_H));

    vec3 pv = vec3(BOAT_LOCK_X, ls + 0.045, lz);
    float oar = min(boatOar(vec3(p.x, p.y, -p.z) - pv, BOAT_OAR_SWEEP.x),
                    boatOar(p - pv, BOAT_OAR_SWEEP.y));
    return min(min(hull, lock), oar);
}

vec3 boatNormal(vec3 p, float e0) {
    vec2 e = vec2(e0, -e0);
    return normalize(e.xyy * boatSdf(p + e.xyy) + e.yyx * boatSdf(p + e.yyx) +
                     e.yxy * boatSdf(p + e.yxy) + e.xxx * boatSdf(p + e.xxx));
}

vec3 boatShade(vec3 p, vec3 n, vec3 glowDir) {
    vec3 e = BOAT_SKY * (0.5 + 0.5 * n.y)
           + BOAT_GLOW * 0.35 * max(dot(n, glowDir), 0.0)
           + BOAT_SEA * 0.6 * (0.5 - 0.5 * n.y);
    float sheer = boatSheer(p.x);
    float hb = boatHalfBeam(p.x, p.y, boatStem(p.y), boatTransom(p.y), sheer);
    float inside = step(abs(p.z), hb - 0.5 * BOAT_WALL) * smoothstep(0.0, 0.25, sheer - p.y);
    return BOAT_ALBEDO * e * mix(1.0, BOAT_INSIDE_AO, inside);
}

float boatSeaHeight(vec2 xz) {
    float r = length(xz - BOAT_POS.xz);
    if (r >= BOAT_SEA_REACH.y) return 0.0;
    return waterSwellHeight(xz) * (1.0 - smoothstep(BOAT_SEA_REACH.x, BOAT_SEA_REACH.y, r));
}

vec3 boatRide(vec2 axis, vec2 nrm) {
    vec2 c = BOAT_POS.xz;
    float hBow   = waterSwellHeight(c + BOAT_PROBE.x * axis);
    float hStern = waterSwellHeight(c - BOAT_PROBE.x * axis);
    float hFar   = waterSwellHeight(c + BOAT_PROBE.y * nrm);
    float hNear  = waterSwellHeight(c - BOAT_PROBE.y * nrm);
    float hMid   = waterSwellHeight(c);
    float heave = (hBow + hStern + hFar + hNear + 2.0 * hMid) / 6.0;
    float pitch = atan(hBow - hStern, 2.0 * BOAT_PROBE.x);
    float roll  = atan(hFar - hNear, 2.0 * BOAT_PROBE.y);
    return BOAT_RIDE * vec3(heave, pitch, roll);
}

vec3 gRide;
bool gRideSet = false;

vec4 boat(vec3 ro, vec3 rd, float footprint, float soft, out float t) {
    t = 0.0;

    vec2 axis = vec2(cos(BOAT_YAW), sin(BOAT_YAW));
    vec2 nrm = vec2(-axis.y, axis.x);
    vec3 o = ro - BOAT_POS;
    o = vec3(dot(o.xz, axis), o.y, dot(o.xz, nrm));
    vec3 d = vec3(dot(rd.xz, axis), rd.y, dot(rd.xz, nrm));

    float zo = 0.5 * BOAT_BEAM + (BOAT_OAR_LEN - BOAT_OAR_IN) + 0.15;
    vec3 bmin = vec3(-0.5 * BOAT_LEN - 0.08, -0.32, -zo);
    vec3 bmax = vec3( 0.5 * BOAT_LEN + 0.08, BOAT_FREEBOARD + BOAT_BOW_RISE + 0.12, zo);
    vec3 inv = 1.0 / d;
    vec3 ta = (bmin - 0.35 - o) * inv, tb = (bmax + 0.35 - o) * inv;
    vec3 tn = min(ta, tb), tf = max(ta, tb);
    if (max(max(max(tn.x, tn.y), tn.z), 0.0) >= min(min(tf.x, tf.y), tf.z)) return vec4(0.0);

    if (!gRideSet) {
        gRide = boatRide(axis, nrm);
        gRideSet = true;
    }
    vec3 ride = gRide;
    o.y -= ride.x;
    o.xy = rot(-ride.y) * o.xy; d.xy = rot(-ride.y) * d.xy;
    o.zy = rot(-ride.z) * o.zy; d.zy = rot(-ride.z) * d.zy;

    inv = 1.0 / d;
    ta = (bmin - o) * inv; tb = (bmax - o) * inv;
    tn = min(ta, tb); tf = max(ta, tb);
    float t0 = max(max(max(tn.x, tn.y), tn.z), 0.0);
    float t1 = min(min(tf.x, tf.y), tf.z);
    if (t0 >= t1) return vec4(0.0);

    float s = t0, best = 1e9, tBest = t0;
    for (int i = 0; i < BOAT_STEPS; i++) {
        float h = 0.7 * boatSdf(o + s * d);
        float w = s * footprint + soft;
        if (h / w < best) { best = h / w; tBest = s; }
        if (h < 0.02 * w) { best = 0.0; break; }
        s += max(h, 0.25 * w);
        if (s > t1) break;
    }
    float cov = clamp(1.0 - best, 0.0, 1.0);
    if (cov <= 0.0) return vec4(0.0);
    t = tBest;

    vec3 pw = ro + tBest * rd;
    float w = tBest * footprint + soft;
    cov *= clamp((pw.y - waterSwellHeight(pw.xz)) / w + 1.0, 0.0, 1.0);
    if (cov <= 0.0) return vec4(0.0);

    vec3 p = o + tBest * d;
    vec3 n = boatNormal(p, max(0.004, 0.5 * w));

    vec3 g = normalize(vec3(0.0, 0.25, 1.0));
    g = vec3(dot(g.xz, axis), g.y, dot(g.xz, nrm));
    g.xy = rot(-ride.y) * g.xy; g.zy = rot(-ride.z) * g.zy;
    return vec4(boatShade(p, n, g), cov);
}

vec3 skyFull(vec3 rd, int steps) {
    vec4 a = aurora(gCamPos, rd, steps);
    return skyBase(rd) * (1.0 - a.a) + a.rgb + meteors(rd);
}

vec3 skyRefl(vec3 rd, vec3 rdAur, int steps) {
    vec4 a = aurora(gCamPos, rdAur, steps) * AURORA_REFL_GAIN;
    return skyBase(rd, 0.0) * (1.0 - a.a) + a.rgb;
}

#define WATER_SWELLS 6
const float WATER_SWELL_LAMBDA = 14.0;
const float WATER_SWELL_DECAY  = 0.68;
const float WATER_SWELL_SLOPE  = 0.09;
const float WATER_SWELL_SLOPE_DECAY = 0.85;
const float WATER_SWELL_SPREAD = 0.6;
const float WATER_SWELL_ANGLE  = 0.12;
const float WATER_WARP_SCALE   = 0.05;
const float WATER_WARP_AMOUNT  = 2.2;
const float WATER_SWELL_SHARP  = 1.4;

#define WATER_RIPPLE_OCTAVES 2
const vec2  WATER_RIPPLE_FREQ  = vec2(0.32, 1.0);
const float WATER_RIPPLE_AMP   = 0.014;
const float WATER_RIPPLE_GAIN  = 0.45;
const float WATER_RIPPLE_LACUN = 2.3;
const float WATER_RIPPLE_REFL  = 0.5;
const vec2  WATER_RIPPLE_DRIFT = vec2(0.03, -0.25);

const float WATER_TIME_SCALE   = 0.55;

const float WATER_AA           = 0.6;
const float WATER_MASK_TILT    = 1.2;
const float WATER_MASK_REACH   = 1.0;
const float WATER_ROUGH_LOSS   = 30.0;

const vec3  WATER_BODY         = vec3(0.000, 0.047, 0.103);
const vec3  WATER_TINT         = vec3(0.03, 0.95, 1.05);
const float WATER_TINT_DIST    = 150.0;
const float WATER_F0           = 0.02;
const float WATER_REFL_GAIN    = 0.85;
const float WATER_AUR_FLATTEN  = 0.5;
const float WATER_NEAR_DARK    = 0.0;
const float WATER_NEAR_DIST    = 6.0;

vec3 waterNoised(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u  = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
    vec2 du = 30.0 * f * f * (f * (f - 2.0) + 1.0);

    vec2 ga = hash22(i) * 2.0 - 1.0;
    vec2 gb = hash22(i + vec2(1.0, 0.0)) * 2.0 - 1.0;
    vec2 gc = hash22(i + vec2(0.0, 1.0)) * 2.0 - 1.0;
    vec2 gd = hash22(i + vec2(1.0, 1.0)) * 2.0 - 1.0;

    float va = dot(ga, f);
    float vb = dot(gb, f - vec2(1.0, 0.0));
    float vc = dot(gc, f - vec2(0.0, 1.0));
    float vd = dot(gd, f - vec2(1.0, 1.0));

    float k = va - vb - vc + vd;
    float v = va + u.x * (vb - va) + u.y * (vc - va) + u.x * u.y * k;
    vec2 d = ga + u.x * (gb - ga) + u.y * (gc - ga) + u.x * u.y * (ga - gb - gc + gd)
           + du * (u.yx * k + vec2(vb, vc) - va);
    return vec3(v, d);
}

float waterFilter(vec2 kv, vec2 v, vec2 fp) {
    float kAlong  = dot(kv, v);
    float kAcross = kv.x * v.y - kv.y * v.x;
    vec2 s = vec2(kAcross, kAlong) * fp * WATER_AA;
    return exp(-0.5 * dot(s, s));
}

vec4 waterGradient(vec2 xz, float dist, out vec2 gRipple) {
    float t = time * WATER_TIME_SCALE;

    float fpAcross = dist / (FOCAL * resolution.y);
    float sinGraze = clamp(gCamPos.y / max(dist, 1e-3), 1e-3, 1.0);
    vec2 fp = vec2(fpAcross, fpAcross / sinGraze);
    vec2 toP = xz - gCamPos.xz;
    vec2 v = toP / max(length(toP), 1e-4);

    vec2 grad = vec2(0.0);
    float varLost = 0.0;
    float varAll = 0.0;

    vec3 w = waterNoised(xz * WATER_WARP_SCALE + vec2(0.0, t * 0.01));
    float warp = WATER_WARP_AMOUNT * w.x;
    vec2 dWarp = WATER_WARP_AMOUNT * WATER_WARP_SCALE * w.yz;

    float lambda = WATER_SWELL_LAMBDA;
    float slope = WATER_SWELL_SLOPE;
    for (int i = 0; i < WATER_SWELLS; i++) {
        float fi = float(i);
        float ang = WATER_SWELL_ANGLE + (hash11(fi * 7.31 + 1.7) - 0.5) * 2.0 * WATER_SWELL_SPREAD;
        vec2 dir = vec2(sin(ang), -cos(ang));
        float k = TAU / lambda;
        float omega = sqrt(9.81 * k);
        vec2 kv = dir * k;

        float ph = dot(kv, xz) - omega * t + hash11(fi * 3.17 + 0.3) * TAU + warp * (lambda / WATER_SWELL_LAMBDA + 0.3);
        vec2 dph = kv + dWarp * (lambda / WATER_SWELL_LAMBDA + 0.3);
        float att = waterFilter(dph, v, fp);
        float a = slope / k;

        float shape = exp(WATER_SWELL_SHARP * (sin(ph) - 1.0));
        grad += att * a * cos(ph) * shape * dph;

        float var = 0.5 * exp(-1.39 * WATER_SWELL_SHARP) * slope * slope;
        varAll += var;
        varLost += var * (1.0 - att * att);
        lambda *= WATER_SWELL_DECAY;
        slope *= WATER_SWELL_SLOPE_DECAY;
    }

    vec2 freq = WATER_RIPPLE_FREQ;
    float amp = WATER_RIPPLE_AMP;
    vec2 drift = WATER_RIPPLE_DRIFT;
    mat2 r = mat2(1.0);
    gRipple = vec2(0.0);
    for (int i = 0; i < WATER_RIPPLE_OCTAVES; i++) {

        vec2 rxz = r * xz;
        vec3 n = waterNoised(rxz * freq + drift * freq * t + float(i) * 31.7);
        vec2 gq = n.yz * freq;
        vec2 g = gq * r;

        vec2 kv = (vec2(freq.x, freq.y) * PI) * r;
        float att = waterFilter(kv, v, fp);
        gRipple += att * amp * g;

        float var = 0.36 * amp * amp * dot(freq, freq);
        varAll += var;
        varLost += var * (1.0 - att * att);
        freq *= WATER_RIPPLE_LACUN;
        amp *= WATER_RIPPLE_GAIN;
        drift *= 0.6;
        r = r * rot(0.35);
    }

    return vec4(grad + gRipple, varLost, varAll);
}

float waterSwellHeight(vec2 xz) {
    float t = time * WATER_TIME_SCALE;
    float q = max(WATER_SWELL_SHARP, 1e-3);

    float q2 = 0.25 * q * q;
    float mean = exp(-q) * (1.0 + q2 + q2 * q2 / 4.0 + q2 * q2 * q2 / 36.0);
    float warp = WATER_WARP_AMOUNT * waterNoised(xz * WATER_WARP_SCALE + vec2(0.0, t * 0.01)).x;
    float lambda = WATER_SWELL_LAMBDA;
    float slope = WATER_SWELL_SLOPE;
    float h = 0.0;
    for (int i = 0; i < WATER_SWELLS; i++) {
        float fi = float(i);
        float ang = WATER_SWELL_ANGLE + (hash11(fi * 7.31 + 1.7) - 0.5) * 2.0 * WATER_SWELL_SPREAD;
        float k = TAU / lambda;
        float ph = dot(vec2(sin(ang), -cos(ang)) * k, xz) - sqrt(9.81 * k) * t
                 + hash11(fi * 3.17 + 0.3) * TAU + warp * (lambda / WATER_SWELL_LAMBDA + 0.3);
        h += slope / k / q * (exp(q * (sin(ph) - 1.0)) - mean);
        lambda *= WATER_SWELL_DECAY;
        slope *= WATER_SWELL_SLOPE_DECAY;
    }
    return h;
}

vec3 water(vec3 ro, vec3 rd) {
    float t = -ro.y / min(rd.y, -1e-4);
    vec3 p = ro + t * rd;

    float hs = boatSeaHeight(p.xz);
    t = (hs - ro.y) / min(rd.y, -1e-4);
    p = ro + t * rd;
    vec2 gRipple;
    vec4 gv = waterGradient(p.xz, t, gRipple);

    vec2 gRefl = gv.xy - (1.0 - WATER_RIPPLE_REFL) * gRipple;
    vec3 n = normalize(vec3(-gRefl.x, 1.0, -gRefl.y));
    vec3 nFull = normalize(vec3(-gv.x, 1.0, -gv.y));

    float sigma = sqrt(gv.w);
    float sinGraze = -rd.y;
    float mask = WATER_MASK_TILT * sigma * exp(-sinGraze / (WATER_MASK_REACH * sigma));
    vec2 toCam = -normalize(rd.xz + 1e-6);
    n = normalize(n + vec3(toCam.x, 0.0, toCam.y) * mask);
    nFull = normalize(nFull + vec3(toCam.x, 0.0, toCam.y) * mask);

    vec3 r = reflect(rd, n);
    r.y = abs(r.y);
    float cosI = max(dot(nFull, -rd), 0.0);
    float fres = WATER_F0 + (1.0 - WATER_F0) * pow(1.0 - cosI, 5.0);

    fres /= 1.0 + WATER_ROUGH_LOSS * gv.z;

    float near = 1.0 - WATER_NEAR_DARK * (1.0 - smoothstep(0.0, WATER_NEAR_DIST, t));

    vec3 rA = reflect(rd, normalize(mix(n, vec3(0.0, 1.0, 0.0), WATER_AUR_FLATTEN)));
    rA.y = abs(rA.y);

    float far = 1.0 - exp(-t / WATER_TINT_DIST);
    vec3 tint = mix(WATER_TINT, vec3(1.0), far * far);
    vec3 refl = skyRefl(r, rA, AURORA_STEPS_REFL) * tint * WATER_REFL_GAIN * near;

    float pa = 1.0 / (resolution.y * FOCAL), tb;
    vec4 bt = boat(p, r, pa, t * pa + BOAT_REFL_BLUR, tb);
    refl = mix(refl, bt.rgb, bt.a);
    return mix(WATER_BODY, refl, fres);
}

vec3 boatCam(vec3 col, vec3 ro, vec3 rd) {
    float t;
    vec4 b = boat(ro, rd, 1.0 / (resolution.y * FOCAL), 0.0, t);
    return mix(col, b.rgb, b.a);
}

void camera(vec2 fragCoord, out vec3 ro, out vec3 rd) {
    ro = vec3(0.0, CAM_HEIGHT + 0.02 * sin(time * 0.4), 0.0);
    vec2 uv = (fragCoord - vec2(0.5 * resolution.x, HORIZON * resolution.y)) / resolution.y;
    rd = normalize(vec3(uv, FOCAL));
    rd.xz = rot(0.02 * sin(time * 0.05)) * rd.xz;
}

vec3 post(vec3 col, vec2 fragCoord) {
    col *= EXPOSURE;
    vec3 shoulder = 0.6 + 0.4 * (1.0 - exp(-(max(col, 0.6) - 0.6) / 0.4));
    col = mix(col, shoulder, step(0.6, col));

    vec2 q = fragCoord / resolution;
    col *= mix(0.78, 1.0, pow(16.0 * q.x * q.y * (1.0 - q.x) * (1.0 - q.y), 0.25));

    col = linearToSrgb(col);
    col += (hash12(fragCoord + fract(time * 7.13) * 371.0) - 0.5) * (3.0 / 255.0);
    return col;
}

void main() {
    vec2 fragCoord = vec2(qt_TexCoord0.x, 1.0 - qt_TexCoord0.y) * resolution;
    vec3 ro, rd;
    camera(fragCoord, ro, rd);
    gCamPos = ro;
    vec3 col = rd.y > 0.0 ? skyFull(rd, AURORA_STEPS) : water(ro, rd);
    col = boatCam(col, ro, rd);
    fragColor = vec4(post(col, fragCoord), 1.0) * qt_Opacity;
}
