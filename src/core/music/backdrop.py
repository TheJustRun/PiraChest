from __future__ import annotations

import logging
import math
import time
from array import array

from PySide6.QtCore import QSize, Qt, QTimer, QEvent
from PySide6.QtGui import (QColor, QImage, QLinearGradient, QMatrix4x4, QOpenGLContext, QPainter, QSurfaceFormat,
                           QVector2D, QVector3D)
from PySide6.QtOpenGL import (QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat,
                              QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture, QOpenGLVertexArrayObject,
                              QOpenGLVersionFunctionsFactory, QOpenGLVersionProfile)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QWidget

from src.core.theme import gl_surface_format, opengl_available


_FS_VS = '''#version 330
out vec2 vUv;
void main() {
  vec2 p[3] = vec2[3](vec2(-1.0, -1.0), vec2(3.0, -1.0), vec2(-1.0, 3.0));
  vec2 position = p[gl_VertexID];
  vUv = position * 0.5 + 0.5;
  gl_Position = vec4(position, 0.0, 1.0);
}'''
_BLEND_FS = '''#version 330
in vec2 vUv;
uniform sampler2D uPrevious;
uniform sampler2D uCurrent;
uniform float uMix;
out vec4 outColor;
void main() { outColor = mix(texture(uPrevious, vUv), texture(uCurrent, vUv), uMix); }'''
_ROTATE_VS = '''#version 330
uniform vec3 uAng;
uniform float uAspect;
uniform float uBlackScrim;
uniform float uInstanceStep;
out vec2 vUv;
out float vScrim;
mat2 rot(float a) { float c = cos(a), s = sin(a); return mat2(c, s, -s, c); }
void main() {
  vec2 quad[4] = vec2[4](vec2(-1.0, -1.0), vec2(-1.0, 1.0), vec2(1.0, 1.0), vec2(1.0, -1.0));
  vec2 uvs[4] = vec2[4](vec2(0.0, 0.0), vec2(0.0, 1.0), vec2(1.0, 1.0), vec2(1.0, 0.0));
  uint order[6] = uint[6](0u, 1u, 2u, 0u, 2u, 3u);
  int k = int(order[gl_VertexID]);
  int n = gl_InstanceID;
  vec3 m[3] = vec3[3](vec3(0.0, 0.0, 1.5), vec3(-0.25, 0.15, 0.7), vec3(0.7, 0.7, 0.7));
  vec2 p = rot(-uAng[n]) * quad[k];
  p = p * m[n].z + m[n].xy;
  if (n == 2) p = rot(-uAng[0]) * p;
  p = uAspect >= 1.0 ? vec2(p.x, p.y * uAspect) : vec2(p.x / uAspect, p.y);
  gl_Position = vec4(p, 0.0, 1.0);
  vUv = uvs[k];
  vScrim = uBlackScrim + float(n) * uInstanceStep;
}'''
_ROTATE_FS = '''#version 330
in vec2 vUv;
in float vScrim;
uniform sampler2D uArtwork;
uniform float uContrast;
uniform float uSaturation;
out vec4 outColor;
void main() {
  vec3 c = texture(uArtwork, vUv).rgb;
  c = mix(c, vec3(0.0), vScrim);
  c = (c - 0.5) * uContrast + 0.5;
  float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
  c = mix(vec3(l), c, uSaturation);
  outColor = vec4(c, 1.0);
}'''
_BLUR_FS = '''#version 330
in vec2 vUv;
uniform sampler2D uTexture;
uniform vec2 uTexel;
uniform vec2 uDir;
uniform float uSigma;
uniform int uRadius;
out vec4 outColor;
void main() {
  float sigma2 = uSigma * uSigma;
  vec4 sum = texture(uTexture, vUv);
  float total = 1.0;
  for (int i = 1; i <= uRadius; i++) {
    float fi = float(i);
    float w = exp(-0.5 * fi * fi / sigma2);
    vec2 delta = uDir * uTexel * fi;
    vec2 uvA = vUv + delta;
    vec2 uvB = vUv - delta;
    vec4 s = vec4(0.0);
    if (all(greaterThanEqual(uvA, vec2(0.0))) && all(lessThanEqual(uvA, vec2(1.0)))) s += texture(uTexture, uvA);
    if (all(greaterThanEqual(uvB, vec2(0.0))) && all(lessThanEqual(uvB, vec2(1.0)))) s += texture(uTexture, uvB);
    sum += s * w;
    total += 2.0 * w;
  }
  outColor = sum / total;
}'''
_PINCH_VS = '''#version 330
layout(location = 0) in vec2 aUv;
layout(location = 1) in vec2 aFrom;
layout(location = 2) in vec2 aTo;
uniform float uPinchMix;
uniform float uWarpMix;
out vec2 vUv;
void main() {
  vec2 base = (aUv - 0.5) * (2.0 + 0.5 * (1.0 - uPinchMix));
  vec2 warped = mix(aFrom, aTo, uWarpMix);
  vUv = aUv;
  gl_Position = vec4(mix(base, warped, uPinchMix), 0.0, 1.0);
}'''
_PINCH_FS = '''#version 330
in vec2 vUv;
uniform sampler2D uBlurred;
uniform float uWhiteScrim;
uniform float uBrightness;
uniform float uGrade;
uniform float uDitherStep;
out vec4 outColor;
float gradeWindow(float h, float centre, float halfWidth) {
  float d = abs(h - centre);
  d = mod(d, 360.0);
  d = min(d, 360.0 - d);
  return d < halfWidth ? 0.5 * (1.0 + cos(3.141592653589793 * d / halfWidth)) : 0.0;
}
vec3 grade(vec3 c) {
  float mx = max(c.r, max(c.g, c.b));
  float mn = min(c.r, min(c.g, c.b));
  float chroma = mx - mn;
  if (chroma < 1e-4 || mx < 1e-4) return c;
  float s = chroma / mx;
  float h;
  if (mx == c.r) h = mod((c.g - c.b) / chroma + 6.0, 6.0);
  else if (mx == c.g) h = (c.b - c.r) / chroma + 2.0;
  else h = (c.r - c.g) / chroma + 4.0;
  h *= 60.0;
  float wr = gradeWindow(h, 0.0, 56.0);
  float wb = gradeWindow(h, 241.0, 57.0);
  float value = mx * (1.0 - s * (0.336 * wr + 0.312 * wb));
  float sat = s * (1.0 - (1.0 - 0.828 * s) * (0.473 * wr + 0.397 * wb));
  vec3 t = (c - mn) / chroma;
  return value * (1.0 - sat * (1.0 - t));
}
float dither(vec2 position, float step) {
  uvec2 p = uvec2(position);
  uint h = p.x * 0x8da6b343u ^ p.y * 0xd8163841u;
  h ^= h >> 16;
  h *= 0x7feb352du;
  h ^= h >> 15;
  h *= 0x846ca68bu;
  h ^= h >> 16;
  float a = float(h & 0xffffu) / 65535.0;
  float b = float(h >> 16) / 65535.0;
  return (a + b - 1.0) * step;
}
void main() {
  vec4 s = texture(uBlurred, vUv);
  vec3 c = s.rgb / max(s.a, 1e-3);
  c = mix(c, vec3(1.0), uWhiteScrim);
  if (uGrade > 0.5) c = grade(c);
  c *= uBrightness;
  c += dither(gl_FragCoord.xy, uDitherStep);
  outColor = vec4(clamp(c, 0.0, 1.0), 1.0);
}'''

_LANDSCAPE = (
    ((0.0, 0.0, 0.13, 0.0, 0.25, 0.0, 0.38, 0.0, 0.5, 0.0, 0.63, 0.0, 0.75, 0.0, 0.88, 0.0, 1.0, 0.0, 0.0, 0.13, 0.13, 0.13, 0.25, 0.13, 0.38, 0.13, 0.5, 0.13, 0.63, 0.13, 0.75, 0.13, 0.88, 0.13, 1.0, 0.13, 0.0, 0.25, 0.13, 0.25, 0.25, 0.25, 0.38, 0.25, 0.5, 0.25, 0.63, 0.25, 0.75, 0.25, 0.88, 0.25, 1.0, 0.25, 0.0, 0.38, 0.13, 0.38, 0.25, 0.38, 0.38, 0.38, 0.5, 0.38, 0.63, 0.38, 0.75, 0.38, 0.88, 0.38, 1.0, 0.38, 0.0, 0.5, 0.13, 0.5, 0.25, 0.5, 0.38, 0.5, 0.5, 0.5, 0.63, 0.5, 0.75, 0.5, 0.88, 0.5, 1.0, 0.5, 0.0, 0.63, 0.13, 0.63, 0.25, 0.63, 0.38, 0.63, 0.5, 0.63, 0.63, 0.63, 0.75, 0.63, 0.88, 0.63, 1.0, 0.63, 0.0, 0.75, 0.13, 0.75, 0.25, 0.75, 0.38, 0.75, 0.5, 0.75, 0.63, 0.75, 0.75, 0.75, 0.88, 0.75, 1.0, 0.75, 0.0, 0.88, 0.13, 0.88, 0.25, 0.88, 0.38, 0.88, 0.5, 0.88, 0.63, 0.88, 0.75, 0.88, 0.88, 0.88, 1.0, 0.88, 0.0, 1.0, 0.13, 1.0, 0.25, 1.0, 0.38, 1.0, 0.5, 1.0, 0.63, 1.0, 0.75, 1.0, 0.88, 1.0, 1.0, 1.0), (-0.2292, -0.0529, -0.0402, -0.127, 0.1116, -0.3122, 0.0923, -0.336, 1.1205, -0.164, 1.0089, -0.0635, 1.1205, -0.0529, 1.1116, -0.0899, 1.1979, -0.0741, -0.2202, 0.2685, 0.0238, 0.1435, 0.0997, 0.0933, 0.0774, 0.1091, 0.75, 0.0933, 0.7738, 0.1091, 0.7991, 0.1435, 1.2798, 0.088, 1.1801, 0.1435, -0.1667, 0.3611, 0.0432, 0.25, 0.1116, 0.25, 0.0923, 0.2791, 0.5387, 0.2791, 0.5908, 0.3161, 0.625, 0.3161, 0.9896, 0.2791, 1.0893, 0.2341, -0.1176, 0.4544, 0.0625, 0.3909, 0.1503, 0.4418, 0.1637, 0.4306, 0.4836, 0.3909, 0.6161, 0.4544, 0.6458, 0.4544, 0.7411, 0.3909, 1.064, 0.338, -0.0625, 0.5344, 0.0997, 0.5159, 0.2664, 0.5721, 0.2589, 0.5721, 0.4836, 0.5344, 0.7113, 0.5344, 0.7411, 0.5344, 0.7991, 0.5159, 1.0461, 0.5, -0.0402, 0.6574, 0.375, 0.713, 0.3929, 0.6574, 0.375, 0.625, 0.5, 0.6038, 0.7991, 0.5721, 0.808, 0.625, 0.875, 0.625, 1.0461, 0.6435, -0.0298, 0.7685, 0.3586, 0.9041, 0.4063, 0.8003, 0.4568, 0.75, 0.625, 0.6574, 0.8616, 0.67, 0.8408, 0.713, 0.8943, 0.7288, 1.1265, 0.8214, -0.0402, 0.9041, 0.2589, 1.0152, 0.4747, 0.9676, 0.4568, 0.8882, 0.7411, 0.8538, 0.8616, 0.8538, 0.8408, 0.875, 0.9211, 0.9438, 1.1116, 0.9676, -0.0625, 1.0979, 0.0238, 1.2196, 0.3304, 1.0688, 0.375, 1.0, 0.7887, 1.0556, 0.8408, 1.0556, 0.875, 1.0688, 0.9435, 1.0688, 1.0893, 1.2196)),
    ((0.0, 0.0, 0.13, 0.0, 0.25, 0.0, 0.38, 0.0, 0.5, 0.0, 0.63, 0.0, 0.75, 0.0, 0.88, 0.0, 1.0, 0.0, 0.0, 0.13, 0.13, 0.13, 0.25, 0.13, 0.38, 0.13, 0.5, 0.13, 0.63, 0.13, 0.75, 0.13, 0.88, 0.13, 1.0, 0.13, 0.0, 0.25, 0.13, 0.25, 0.25, 0.25, 0.38, 0.25, 0.5, 0.25, 0.63, 0.25, 0.75, 0.25, 0.88, 0.25, 1.0, 0.25, 0.0, 0.38, 0.13, 0.38, 0.25, 0.38, 0.38, 0.38, 0.5, 0.38, 0.63, 0.38, 0.75, 0.38, 0.88, 0.38, 1.0, 0.38, 0.0, 0.5, 0.13, 0.5, 0.25, 0.5, 0.38, 0.5, 0.5, 0.5, 0.63, 0.5, 0.75, 0.5, 0.88, 0.5, 1.0, 0.5, 0.0, 0.63, 0.13, 0.63, 0.25, 0.63, 0.38, 0.63, 0.5, 0.63, 0.63, 0.63, 0.75, 0.63, 0.88, 0.63, 1.0, 0.63, 0.0, 0.75, 0.13, 0.75, 0.25, 0.75, 0.38, 0.75, 0.5, 0.75, 0.63, 0.75, 0.75, 0.75, 0.88, 0.75, 1.0, 0.75, 0.0, 0.88, 0.13, 0.88, 0.25, 0.88, 0.38, 0.88, 0.5, 0.88, 0.63, 0.88, 0.75, 0.88, 0.88, 0.88, 1.0, 0.88, 0.0, 1.0, 0.13, 1.0, 0.25, 1.0, 0.38, 1.0, 0.5, 1.0, 0.63, 1.0, 0.75, 1.0, 0.88, 1.0, 1.0, 1.0), (-0.1726, -0.1984, 0.0551, -0.2593, 0.2158, -0.2593, 0.3839, -0.1984, 0.5119, -0.1984, 0.6473, -0.1243, 0.744, -0.2698, 1.0179, -0.4259, 1.2515, -0.2698, 0.0, 0.0562, 0.125, 0.1971, 0.2381, 0.2679, 0.375, 0.2917, 0.5, 0.2202, 0.625, 0.125, 0.8467, -0.1111, 1.0, -0.1528, 1.1042, 0.0146, -0.0193, 0.0357, 0.125, 0.1766, 0.25, 0.25, 0.375, 0.3082, 0.5, 0.25, 0.625, 0.1766, 0.7887, 0.0146, 0.9598, -0.0648, 1.0551, -0.0172, 0.0, 0.3353, 0.125, 0.3896, 0.2167, 0.3444, 0.375, 0.3231, 0.5119, 0.3772, 0.625, 0.3353, 0.7768, 0.1025, 0.9464, 0.0562, 1.0685, 0.1647, -0.0521, 0.5192, 0.125, 0.4471, 0.2229, 0.3824, 0.375, 0.3444, 0.5119, 0.3933, 0.6577, 0.4353, 0.75, 0.4677, 0.8601, 0.4353, 1.1473, 0.2345, -0.0402, 0.6442, 0.125, 0.5192, 0.2277, 0.4, 0.375, 0.3664, 0.5119, 0.4074, 0.6577, 0.4677, 0.75, 0.5, 0.8527, 0.4471, 1.128, 0.2345, -0.0253, 0.7718, 0.1116, 0.5675, 0.2339, 0.4353, 0.3708, 0.4219, 0.5148, 0.4353, 0.6726, 0.5, 0.7649, 0.578, 0.8601, 0.5357, 1.1622, 0.3082, -0.0253, 0.9041, 0.0982, 0.7718, 0.2381, 0.6872, 0.375, 0.6442, 0.5119, 0.6442, 0.6577, 0.6872, 0.8229, 0.7348, 0.875, 0.875, 1.2411, 1.1343, -0.0521, 1.1005, 0.0982, 1.0556, 0.2277, 1.0556, 0.3557, 1.0556, 0.5, 1.1587, 0.625, 1.1799, 0.7649, 1.3677, 0.8958, 1.4841, 1.0685, 1.3519)),
    ((0.0, 0.0, 0.13, 0.0, 0.25, 0.0, 0.38, 0.0, 0.5, 0.0, 0.63, 0.0, 0.75, 0.0, 0.88, 0.0, 1.0, 0.0, 0.0, 0.13, 0.13, 0.13, 0.25, 0.13, 0.38, 0.13, 0.5, 0.13, 0.63, 0.13, 0.75, 0.13, 0.88, 0.13, 1.0, 0.13, 0.0, 0.25, 0.13, 0.25, 0.25, 0.25, 0.38, 0.25, 0.5, 0.25, 0.63, 0.25, 0.75, 0.25, 0.88, 0.25, 1.0, 0.25, 0.0, 0.38, 0.13, 0.38, 0.25, 0.38, 0.38, 0.38, 0.5, 0.38, 0.63, 0.38, 0.75, 0.38, 0.88, 0.38, 1.0, 0.38, 0.0, 0.5, 0.13, 0.5, 0.25, 0.5, 0.38, 0.5, 0.5, 0.5, 0.63, 0.5, 0.75, 0.5, 0.88, 0.5, 1.0, 0.5, 0.0, 0.63, 0.13, 0.63, 0.25, 0.63, 0.38, 0.63, 0.5, 0.63, 0.63, 0.63, 0.75, 0.63, 0.88, 0.63, 1.0, 0.63, 0.0, 0.75, 0.13, 0.75, 0.25, 0.75, 0.38, 0.75, 0.5, 0.75, 0.63, 0.75, 0.75, 0.75, 0.88, 0.75, 1.0, 0.75, 0.0, 0.88, 0.13, 0.88, 0.25, 0.88, 0.38, 0.88, 0.5, 0.88, 0.63, 0.88, 0.75, 0.88, 0.88, 0.88, 1.0, 0.88, 0.0, 1.0, 0.13, 1.0, 0.25, 1.0, 0.38, 1.0, 0.5, 1.0, 0.63, 1.0, 0.75, 1.0, 0.88, 1.0, 1.0, 1.0), (-0.064, -0.1323, 0.0893, -0.1614, 0.25, -0.0608, 0.5729, -0.1614, 0.6771, -0.1614, 0.7292, -0.1614, 0.7634, -0.1217, 0.875, -0.0608, 1.0164, -0.0423, -0.0714, 0.1091, 0.2054, 0.0985, 0.2292, 0.1091, 0.375, 0.125, 0.5357, 0.2077, 0.6131, 0.25, 0.6458, 0.125, 0.75, -0.0284, 1.0164, 0.1091, -0.0565, 0.25, 0.1696, 0.2077, 0.1771, 0.2262, 0.2143, 0.2262, 0.375, 0.1759, 0.625, 0.2937, 0.6369, 0.3161, 0.6652, 0.2262, 1.0104, 0.2262, -0.0565, 0.375, 0.0997, 0.375, 0.125, 0.375, 0.1771, 0.3882, 0.3616, 0.2077, 0.6131, 0.3406, 0.6548, 0.3406, 0.7068, 0.375, 1.0313, 0.3538, -0.1429, 0.6058, 0.1414, 0.5, 0.1563, 0.5, 0.1949, 0.5, 0.5193, 0.2937, 0.6964, 0.4517, 0.7158, 0.4517, 0.7902, 0.4841, 1.0461, 0.4841, -0.0714, 0.6753, 0.2054, 0.625, 0.2054, 0.625, 0.2292, 0.625, 0.6131, 0.375, 0.7158, 0.5298, 0.7634, 0.5456, 0.8557, 0.625, 1.0789, 0.625, -0.0565, 0.8108, 0.2143, 0.75, 0.2292, 0.75, 0.25, 0.7315, 0.6652, 0.6865, 0.7634, 0.6462, 0.8095, 0.7077, 0.8914, 0.75, 1.0923, 0.75, -0.0565, 0.9306, 0.2054, 0.9067, 0.2054, 0.9306, 0.2292, 0.9411, 0.625, 0.875, 0.7634, 0.7718, 0.8557, 0.8108, 0.939, 0.8538, 1.0789, 0.9306, 0.0, 1.0, -0.0714, 1.2169, 0.125, 1.4021, 0.25, 1.0794, 0.625, 1.0794, 0.7902, 1.0794, 0.875, 1.0794, 0.9509, 1.0582, 1.0104, 1.0794)),
    ((0.0, 0.0, 0.13, 0.0, 0.25, 0.0, 0.38, 0.0, 0.5, 0.0, 0.63, 0.0, 0.75, 0.0, 0.88, 0.0, 1.0, 0.0, 0.0, 0.13, 0.13, 0.13, 0.25, 0.13, 0.38, 0.13, 0.5, 0.13, 0.63, 0.13, 0.75, 0.13, 0.88, 0.13, 1.0, 0.13, 0.0, 0.25, 0.13, 0.25, 0.25, 0.25, 0.38, 0.25, 0.5, 0.25, 0.63, 0.25, 0.75, 0.25, 0.88, 0.25, 1.0, 0.25, 0.0, 0.38, 0.13, 0.38, 0.25, 0.38, 0.38, 0.38, 0.5, 0.38, 0.63, 0.38, 0.75, 0.38, 0.88, 0.38, 1.0, 0.38, 0.0, 0.5, 0.13, 0.5, 0.25, 0.5, 0.38, 0.5, 0.5, 0.5, 0.63, 0.5, 0.75, 0.5, 0.88, 0.5, 1.0, 0.5, 0.0, 0.63, 0.13, 0.63, 0.25, 0.63, 0.38, 0.63, 0.5, 0.63, 0.63, 0.63, 0.75, 0.63, 0.88, 0.63, 1.0, 0.63, 0.0, 0.75, 0.13, 0.75, 0.25, 0.75, 0.38, 0.75, 0.5, 0.75, 0.63, 0.75, 0.75, 0.75, 0.88, 0.75, 1.0, 0.75, 0.0, 0.88, 0.13, 0.88, 0.25, 0.88, 0.38, 0.88, 0.5, 0.88, 0.63, 0.88, 0.75, 0.88, 0.88, 0.88, 1.0, 0.88, 0.0, 1.0, 0.13, 1.0, 0.25, 1.0, 0.38, 1.0, 0.5, 1.0, 0.63, 1.0, 0.75, 1.0, 0.88, 1.0, 1.0, 1.0), (-0.2292, -0.3968, 0.0699, -0.3439, 0.2217, -0.1799, 0.3512, -0.1376, 0.6533, -0.2407, 0.6845, -0.164, 0.7753, -0.3148, 0.9494, -0.3677, 1.381, -0.5476, -0.1711, 0.0827, -0.0387, -0.1263, 0.25, 0.125, 0.2887, 0.125, 0.5, 0.125, 0.5565, 0.125, 0.7827, -0.0787, 0.9182, -0.1799, 1.2039, -0.0628, -0.1057, 0.2209, 0.0268, 0.1918, 0.25, 0.25, 0.2679, 0.2844, 0.2887, 0.2685, 0.3958, 0.2844, 0.6771, 0.125, 0.9702, 0.0542, 1.2113, 0.1091, -0.1176, 0.2983, 0.1101, 0.33, 0.25, 0.42, 0.317, 0.42, 0.3571, 0.42, 0.3958, 0.42, 0.6369, 0.2983, 0.9107, 0.2844, 1.2113, 0.33, -0.1533, 0.375, 0.1533, 0.375, 0.2292, 0.42, 0.375, 0.5, 0.4301, 0.5377, 0.4583, 0.5377, 0.6845, 0.4735, 0.811, 0.4735, 1.1369, 0.463, -0.0938, 0.5728, 0.1533, 0.4054, 0.3363, 0.5, 0.4167, 0.5377, 0.5, 0.625, 0.5476, 0.6991, 0.7887, 0.6118, 0.8378, 0.588, 1.1563, 0.5608, -0.0789, 0.75, 0.25, 0.5608, 0.3958, 0.5608, 0.4732, 0.625, 0.5402, 0.75, 0.5967, 0.7976, 0.8839, 0.7361, 0.8839, 0.7811, 1.1563, 0.6389, -0.1057, 0.9226, 0.125, 0.875, 0.2976, 0.875, 0.4464, 0.8882, 0.5908, 0.9041, 0.625, 0.875, 0.9702, 0.9041, 1.0268, 1.0, 1.1726, 1.0443, -0.0387, 1.1138, 0.0878, 1.1349, 0.2292, 1.1138, 0.4301, 1.1852, 0.625, 1.2804, 0.625, 1.3254, 1.0372, 1.2328, 0.9568, 1.2328, 1.0938, 1.2328)),
    ((0.0, 0.0, 0.13, 0.0, 0.25, 0.0, 0.38, 0.0, 0.5, 0.0, 0.63, 0.0, 0.75, 0.0, 0.88, 0.0, 1.0, 0.0, 0.0, 0.13, 0.13, 0.13, 0.25, 0.13, 0.38, 0.13, 0.5, 0.13, 0.63, 0.13, 0.75, 0.13, 0.88, 0.13, 1.0, 0.13, 0.0, 0.25, 0.13, 0.25, 0.25, 0.25, 0.38, 0.25, 0.5, 0.25, 0.63, 0.25, 0.75, 0.25, 0.88, 0.25, 1.0, 0.25, 0.0, 0.38, 0.13, 0.38, 0.25, 0.38, 0.38, 0.38, 0.5, 0.38, 0.63, 0.38, 0.75, 0.38, 0.88, 0.38, 1.0, 0.38, 0.0, 0.5, 0.13, 0.5, 0.25, 0.5, 0.38, 0.5, 0.5, 0.5, 0.63, 0.5, 0.75, 0.5, 0.88, 0.5, 1.0, 0.5, 0.0, 0.63, 0.13, 0.63, 0.25, 0.63, 0.38, 0.63, 0.5, 0.63, 0.63, 0.63, 0.75, 0.63, 0.88, 0.63, 1.0, 0.63, 0.0, 0.75, 0.13, 0.75, 0.25, 0.75, 0.38, 0.75, 0.5, 0.75, 0.63, 0.75, 0.75, 0.75, 0.88, 0.75, 1.0, 0.75, 0.0, 0.88, 0.13, 0.88, 0.25, 0.88, 0.38, 0.88, 0.5, 0.88, 0.63, 0.88, 0.75, 0.88, 0.88, 0.88, 1.0, 0.88, 0.0, 1.0, 0.13, 1.0, 0.25, 1.0, 0.38, 1.0, 0.5, 1.0, 0.63, 1.0, 0.75, 1.0, 0.88, 1.0, 1.0, 1.0), (-0.0952, -0.1561, 0.0997, -0.1561, 0.2396, -0.0847, 0.3586, -0.0608, 0.4926, -0.0608, 0.6086, -0.1561, 0.7426, -0.1772, 0.8616, -0.1561, 1.064, -0.2275, -0.0521, 0.0933, -0.0521, 0.3062, 0.2708, 0.375, 0.375, 0.3485, 0.4926, 0.3062, 0.625, 0.2335, 0.75, 0.125, 0.875, -0.0337, 1.064, -0.1772, -0.125, 0.3611, 0.0789, 0.5, 0.2827, 0.4147, 0.3824, 0.375, 0.4926, 0.33, 0.625, 0.25, 0.75, 0.1812, 0.8988, 0.0146, 1.0804, -0.123, -0.0952, 0.5119, 0.1518, 0.5344, 0.2827, 0.4683, 0.3824, 0.4147, 0.4926, 0.375, 0.625, 0.2851, 0.7589, 0.2163, 0.8988, 0.2335, 1.119, 0.4147, -0.0521, 0.625, 0.2827, 0.5344, 0.2961, 0.5985, 0.3646, 0.5119, 0.4926, 0.3995, 0.6324, 0.3062, 0.7589, 0.2619, 0.9286, 0.3062, 1.1071, 0.4683, -0.1399, 0.6938, 0.2902, 0.5721, 0.2604, 0.6759, 0.3586, 0.5344, 0.5, 0.4286, 0.6414, 0.33, 0.8006, 0.3062, 0.9673, 0.375, 1.119, 0.5985, -0.0521, 0.7897, 0.192, 0.8294, 0.25, 0.75, 0.2708, 0.6759, 0.5, 0.5119, 0.7738, 0.5589, 0.8988, 0.7315, 0.9286, 0.713, 1.119, 0.75, -0.0685, 0.9438, 0.1518, 0.9438, 0.1979, 0.875, 0.25, 0.957, 0.5, 0.7718, 0.7738, 0.7315, 0.936, 0.9755, 1.0, 1.0205, 1.1726, 0.957, -0.0283, 1.0873, 0.0997, 1.1561, 0.125, 1.1799, 0.2604, 1.1243, 0.4926, 1.0688, 0.8006, 1.0873, 0.9167, 1.1376, 1.0313, 1.2698, 1.1548, 1.3228)),
)
_PORTRAIT = (
    ((0.0, 0.0, 0.2, 0.0, 0.4, 0.0, 0.6, 0.0, 0.8, 0.0, 1.0, 0.0, 0.0, 0.2, -0.0933, 0.4, 0.4, 0.2, 0.6, 0.2, 0.3653, 0.1335, 1.0, 0.2, 0.0, 0.4, 0.4232, 0.359, 0.3429, 0.5349, 0.6, 0.4, 0.832, 0.4148, 1.0, 0.4, 0.0, 0.6, 0.2, 0.6, 0.2293, 0.7775, 0.7829, 0.5595, 0.6514, 0.7302, 1.0, 0.6, 0.0, 0.8, 0.2, 0.8, 0.28, 0.9195, 0.4773, 0.8, 0.8, 0.8, 1.0, 0.8, 0.0, 1.0, 0.6514, 1.1073, 0.4, 1.0, 1.0, 1.0317, 1.0, 1.1302, 1.0, 1.0), (0.0, 0.0, 0.2, 0.0, 0.4, 0.0, 0.6, 0.0, 0.8, 0.0, 1.0, 0.0, 0.0, 0.2, -0.0933, 0.4, 0.4, 0.2, 0.6, 0.2, 0.8587, 0.2234, 1.0, 0.2, 0.0, 0.4, 0.4526, 0.6053, 0.3429, 0.5349, 0.6, 0.4, 0.832, 0.4148, 1.0, 0.4, 0.0, 0.6, 0.2, 0.6, 0.2293, 0.7775, 0.7829, 0.5595, 0.6514, 0.7302, 1.0, 0.6, 0.0, 0.8, 0.2, 0.8, 0.28, 0.9195, 0.4773, 0.8, 0.8, 0.8, 1.0, 0.8, 0.0, 1.0, 0.6514, 1.1073, 0.4, 1.0, 1.0, 1.0317, 1.0, 1.1302, 1.0, 1.0)),
    ((0.0, 0.0, 0.2, 0.0, 0.4, 0.0, 0.6, 0.0, 0.8, 0.0, 1.0, 0.0, 0.0, 0.2, 0.3265, 0.3839, 0.4, 0.2, 0.462, 0.3424, 0.683, 0.2797, 1.0, 0.2, 0.0, 0.4, 0.2, 0.4, 0.4, 0.4, 0.6, 0.4903, 0.6574, 0.4903, 1.1357, 0.4, -0.1173, 0.4597, 0.3771, 0.4384, 0.6415, 0.5947, 0.8254, 0.6935, 0.9334, 0.5862, 1.0, 0.6, -0.0437, 0.6533, 0.2, 0.6618, 0.683, 0.7362, 0.8139, 0.833, 0.9104, 0.8085, 1.0, 0.8, 0.0, 1.0, 0.2, 1.0, 0.4, 1.0, 0.6, 1.0, 0.8, 1.0, 1.0, 1.0), (0.0, 0.0, 0.2, 0.0, 0.4, 0.0, 0.6, 0.0, 0.8, 0.0, 1.0, 0.0, 0.0, 0.2, 0.2437, 0.4392, 0.4, 0.2, 0.462, 0.3424, 0.683, 0.2797, 1.0, 0.2, 0.0, 0.4, 0.1494, 0.4787, 0.4, 0.5063, 0.6966, 0.516, 0.8139, 0.4478, 1.1357, 0.4, -0.1173, 0.4597, 0.2437, 0.6085, 0.6414, 0.5756, 0.8254, 0.6935, 0.9334, 0.5862, 1.0, 0.6, -0.0437, 0.6533, 0.2, 0.6618, 0.683, 0.7362, 0.8139, 0.833, 0.9104, 0.8085, 1.0, 0.8, 0.0, 1.0, 0.2, 1.0, 0.4, 1.0, 0.6, 1.0, 0.8, 1.0, 1.0, 1.0)),
    ((0.0, 0.0, 0.2, 0.0, 0.4, 0.0, 0.7465, -0.0935, 0.9702, -0.0872, 1.5935, -0.0308, -0.1675, 0.2878, 0.7185, 0.3087, 0.5952, 0.0728, 0.7823, 0.0815, 0.9318, 0.301, 1.1369, 0.3756, 0.0, 0.4, 0.3295, 0.4607, 0.7823, 0.3087, 0.7465, 0.365, 0.9514, 0.4305, 1.1514, 0.4424, 0.0, 0.6, 0.2, 0.6, 0.3295, 0.4424, 0.5703, 0.5, 0.7887, 0.4847, 1.0, 0.6, 0.0, 0.8, 0.2414, 0.7926, 0.0418, 0.7303, 0.5952, 0.4688, 0.9433, 0.6929, 1.0, 0.8, 0.0, 1.0, 0.2, 1.0, 0.4, 1.0, 0.6, 1.0, 0.8, 1.0, 1.0, 1.0), (0.0, 0.0, 0.2, 0.0, 0.4, 0.0, 0.7465, -0.0935, 0.9702, -0.0872, 1.5935, -0.0308, -0.1675, 0.2878, 0.5414, 0.2825, 0.5952, 0.0728, 0.7823, 0.0815, 0.9318, 0.301, 1.1369, 0.3756, 0.0, 0.4, 0.2881, 0.4479, 0.7823, 0.3087, 0.8363, 0.3661, 0.9514, 0.4305, 1.1514, 0.4424, 0.0, 0.6, 0.177, 0.6, 0.4, 0.4775, 0.5703, 0.5, 0.7887, 0.4847, 1.0, 0.6, 0.0, 0.8, 0.2414, 0.7926, 0.1499, 0.7324, 0.5952, 0.5623, 0.9433, 0.6929, 1.0, 0.8, 0.0, 1.0, 0.2, 1.0, 0.4, 1.0, 0.6, 1.0, 0.8, 1.0, 1.0, 1.0)),
    ((0.0, 0.0, 0.2, 0.0, 0.4, 0.0, 0.7465, -0.0935, 0.9702, -0.0872, 1.5935, -0.0308, -0.1675, 0.2878, 0.7185, 0.3087, 0.5952, 0.0728, 0.7823, 0.0815, 0.9318, 0.301, 1.1369, 0.3756, 0.0, 0.4, 0.3295, 0.4607, 0.7823, 0.3087, 0.7465, 0.365, 0.9514, 0.4305, 1.1514, 0.4424, 0.0, 0.6, 0.2, 0.6, 0.3295, 0.4424, 0.5703, 0.5, 0.7887, 0.4847, 1.0, 0.6, 0.0, 0.8, 0.2414, 0.7926, 0.0418, 0.7303, 0.5952, 0.4688, 0.9433, 0.6929, 1.0, 0.8, 0.0, 1.0, 0.2, 1.0, 0.4, 1.0, 0.6, 1.0, 0.8, 1.0, 1.0, 1.0), (0.0, 0.0, 0.2, 0.0, 0.4, 0.0, 0.7465, -0.0935, 0.9702, -0.0872, 1.5935, -0.0308, -0.1675, 0.2878, 0.5414, 0.2825, 0.5952, 0.0728, 0.7823, 0.0815, 0.9318, 0.301, 1.1369, 0.3756, 0.0, 0.4, 0.2881, 0.4479, 0.7823, 0.3087, 0.8363, 0.3661, 0.9514, 0.4305, 1.1514, 0.4424, 0.0, 0.6, 0.177, 0.6, 0.4, 0.4775, 0.5703, 0.5, 0.7887, 0.4847, 1.0, 0.6, 0.0, 0.8, 0.2414, 0.7926, 0.1499, 0.7324, 0.5952, 0.5623, 0.9433, 0.6929, 1.0, 0.8, 0.0, 1.0, 0.2, 1.0, 0.4, 1.0, 0.6, 1.0, 0.8, 1.0, 1.0, 1.0)),
    ((-0.2351, -0.0967, 0.2135, -0.1414, 0.9221, -0.0908, 0.9221, -0.0685, 1.3027, 0.0253, 1.2351, 0.1786, -0.3768, 0.1851, 0.2, 0.2, 0.6615, 0.3146, 0.9543, 0.0, 0.6969, 0.1911, 1.0, 0.2, 0.0, 0.4, 0.2, 0.4, 0.0776, 0.2318, 0.6, 0.4, 0.6615, 0.3851, 1.0, 0.4, 0.0, 0.6, 0.1291, 0.6, 0.4, 0.6, 0.4, 0.4304, 0.4264, 0.5792, 1.2029, 0.8188, -0.1192, 1.0, 0.6, 0.8, 0.4264, 0.8104, 0.6, 0.8, 0.8, 0.8, 1.0, 0.8, 0.0, 1.0, 0.0776, 1.0283, 0.4, 1.0, 0.6, 1.0, 0.8, 1.0, 1.1868, 1.0283), (-0.2351, -0.0967, 0.2135, -0.1414, 0.9221, -0.0908, 0.9221, -0.0685, 1.3027, 0.0253, 1.2351, 0.1786, -0.3768, 0.1851, 0.1839, 0.2, 0.7034, 0.2952, 0.9543, 0.0, 0.7775, 0.3339, 1.0, 0.2, 0.0, 0.4, 0.0357, 0.5369, 0.0776, 0.2318, 0.6, 0.4, 0.6615, 0.3851, 1.0, 0.4, 0.0, 0.6, 0.2, 0.6878, 0.4, 0.6, 0.5, 0.5896, 0.6454, 0.6878, 1.2029, 0.8188, -0.1192, 1.0, 0.6193, 0.9027, 0.4264, 0.8104, 0.6, 0.8, 0.8, 0.8, 1.0, 0.8, 0.0, 1.0, 0.0776, 1.0283, 0.4, 1.0, 0.6, 1.0, 0.8, 1.0, 1.1868, 1.0283)),
)

_log = logging.getLogger(__name__)
_BLEND_SIZE, _DOWN, _MAX_R = 512, 4, 512
_RENDER_SCALE, _BLACK, _WHITE, _STEP, _WARP, _TRANS, _BLUR_RATE = 0.5, 0.5, 0.1, 0.0075, 3.5, 0.8, 60.0
_FPS = 30
_FLOW = 2.5
_FALLBACK = ('#8a2a4a', '#2a4a9a', '#9a4a1a', '#4a2a8a', '#1a6a6a')
_PERIODS = ((None, 120.0), (None, 70.0), (0, 90.0))
_MODELS = ((0.0, 0.0, 1.5), (-0.25, 0.15, 0.7), (0.7, 0.7, 0.7))

_GL_TRIANGLES, _GL_TEX2D, _GL_TEX0, _GL_FLOAT, _GL_COLOR = 0x0004, 0x0DE1, 0x84C0, 0x1406, 0x4000
_GL_FRAMEBUFFER, _GL_RGBA16F = 0x8D40, 0x881A


_LOC: dict = {}
_GLF: list = [None]


def _set(p, name, v):
    key = (id(p), name)
    ent = _LOC.get(key)
    if ent is None:
        ent = _LOC[key] = [p.uniformLocation(name), None]
    loc = ent[0]
    if isinstance(v, (float, int)):
        if ent[1] == v:
            return
        ent[1] = v
        (_GLF[0].glUniform1f if isinstance(v, float) else _GLF[0].glUniform1i)(loc, v)
    else:
        k = (v.x(), v.y()) if hasattr(v, 'y') and not hasattr(v, 'z') else None
        if k is not None:
            if ent[1] == k:
                return
            ent[1] = k
        p.setUniformValue(loc, v)


def _clamp(v, lo, hi):
    return min(hi, max(lo, v))


def _bez(t, a, b):
    u = 1 - t
    return 3 * u * u * t * a + 3 * u * t * t * b + t ** 3


def _cubic(x, p1x, p1y, p2x, p2y):
    x = _clamp(x, 0.0, 1.0)
    if x <= 0 or x >= 1:
        return x
    t = x
    for _ in range(8):
        cx = _bez(t, p1x, p2x) - x
        u = 1 - t
        dx = 3 * u * u * p1x + 6 * u * t * (p2x - p1x) + 3 * t * t * (1 - p2x)
        if abs(cx) < 1e-5 or dx == 0:
            break
        t = _clamp(t - cx / dx, 0.0, 1.0)
    return _bez(t, p1y, p2y)


def _ease_out(x):
    return _cubic(x, 0, 0, 0.3, 1)


def _ease_in_out(x):
    return _cubic(x, 0.42, 0, 0.58, 1)


def _seed_index(text: str) -> int:
    h = 14695981039346656037
    for b in text.encode('utf-8'):
        h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return h % 5


def _subdivide(pts, cells):
    w = 2 * cells + 1
    pt = lambda i, j: pts[j * (cells + 1) + i]

    def face(i, j):
        a, b, c, d = pt(i, j), pt(i + 1, j), pt(i, j + 1), pt(i + 1, j + 1)
        return ((a[0] + b[0] + c[0] + d[0]) * .25, (a[1] + b[1] + c[1] + d[1]) * .25)
    q = [None] * (w * w)
    for j in range(cells):
        for i in range(cells):
            q[(2 * j + 1) * w + 2 * i + 1] = face(i, j)
    for j in range(cells + 1):
        for i in range(cells):
            a, b = pt(i, j), pt(i + 1, j)
            ex, ey = a[0] + b[0], a[1] + b[1]
            if j in (0, cells):
                q[2 * j * w + 2 * i + 1] = (ex * .5, ey * .5)
            else:
                f1, f2 = face(i, j - 1), face(i, j)
                q[2 * j * w + 2 * i + 1] = ((ex + f1[0] + f2[0]) * .25, (ey + f1[1] + f2[1]) * .25)
    for j in range(cells):
        for i in range(cells + 1):
            a, b = pt(i, j), pt(i, j + 1)
            ex, ey = a[0] + b[0], a[1] + b[1]
            if i in (0, cells):
                q[(2 * j + 1) * w + 2 * i] = (ex * .5, ey * .5)
            else:
                f1, f2 = face(i - 1, j), face(i, j)
                q[(2 * j + 1) * w + 2 * i] = ((ex + f1[0] + f2[0]) * .25, (ey + f1[1] + f2[1]) * .25)
    for j in range(cells + 1):
        for i in range(cells + 1):
            v = pt(i, j)
            ey, ex = j in (0, cells), i in (0, cells)
            if ey and ex:
                r = (v[0], v[1])
            elif ey:
                a, b = pt(i - 1, j), pt(i + 1, j)
                r = ((a[0] + 6 * v[0] + b[0]) / 8, (a[1] + 6 * v[1] + b[1]) / 8)
            elif ex:
                a, b = pt(i, j - 1), pt(i, j + 1)
                r = ((a[0] + 6 * v[0] + b[0]) / 8, (a[1] + 6 * v[1] + b[1]) / 8)
            else:
                f = (face(i - 1, j - 1), face(i, j - 1), face(i - 1, j), face(i, j))
                fx, fy = sum(x[0] for x in f) * .25, sum(x[1] for x in f) * .25
                n = (pt(i - 1, j), pt(i + 1, j), pt(i, j - 1), pt(i, j + 1))
                nx, ny = sum(x[0] for x in n) * .25, sum(x[1] for x in n) * .25
                r = ((fx + nx + 2 * v[0]) * .25, (fy + ny + 2 * v[1]) * .25)
            q[2 * j * w + 2 * i] = r
    return q


def _pinch_mesh(landscape: bool, idx: int, strength: float = 1.0) -> bytes:
    src_from, src_to = (_LANDSCAPE if landscape else _PORTRAIT)[idx]
    cells = 8 if landscape else 5

    def ctrl(data):
        out = []
        for k in range((cells + 1) ** 2):
            fx, fy = (k % (cells + 1)) / cells, (k // (cells + 1)) / cells
            out.append(((fx + (data[2 * k] - fx) * strength) * 2 - 1, (fy + (data[2 * k + 1] - fy) * strength) * 2 - 1))
        return out
    a, b, n = ctrl(src_from), ctrl(src_to), cells
    for _ in range(2):
        a, b, n = _subdivide(a, n), _subdivide(b, n), n * 2
    w = n + 1
    for q in (a, b):
        for k in range(w * w):
            x, y = q[k]
            j, i = divmod(k, w)
            q[k] = (min(x, -1.0) if i == 0 else max(x, 1.0) if i == n else x,
                    min(y, -1.0) if j == 0 else max(y, 1.0) if j == n else y)
    verts = array('f')
    for j in range(n):
        for i in range(n):
            p = j * w + i
            for k in (p, p + w + 1, p + w, p, p + 1, p + w + 1):
                verts.extend((k % w / n, k // w / n, a[k][0], a[k][1], b[k][0], b[k][1]))
    return verts.tobytes()


def _blur_target(landscape): return 120.0 if landscape else 85.0
def _sat_target(landscape): return 2.4 if landscape else 2.0


class _FallbackBackdrop(QWidget):
    """Plain-widget backdrop used when OpenGL is unavailable."""

    def __init__(self, parent=None, reduced=None):
        super().__init__(parent)
        self._reduced = reduced or (lambda: False)
        self._colors: list = []
        self._cover = None
        self._held = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_colors(self, colors: list, ms: int = 900) -> None:
        self._colors = [c for c, _ in colors if c.isValid()][:3]
        self.update()

    def set_cover(self, pm, seed: str = '') -> None:
        if pm is None or pm.isNull():
            return
        self._cover = pm
        self.update()

    def set_held(self, on: bool) -> None:
        self._held = bool(on)

    def set_playing(self, on: bool) -> None:
        self.update()

    def set_level(self, value: float) -> None:
        pass

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        cols = self._colors or [QColor(c) for c in _FALLBACK]
        g = QLinearGradient(0, 0, self.width(), self.height())
        for i, c in enumerate(cols):
            g.setColorAt(0 if len(cols) == 1 else i / (len(cols) - 1), c)
        p.fillRect(self.rect(), g)
        p.end()


def create_backdrop(parent=None, reduced=None):
    if opengl_available():
        return AMLBackdrop(parent, reduced)
    return _FallbackBackdrop(parent, reduced)


class AMLBackdrop(QOpenGLWidget):
    def __init__(self, parent=None, reduced=None):
        super().__init__(parent)
        fmt = gl_surface_format(alpha=False)
        fmt.setSwapInterval(1)
        self.setFormat(fmt)
        self.setUpdateBehavior(QOpenGLWidget.UpdateBehavior.PartialUpdate)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._reduced = reduced or (lambda: False)
        self._still = False
        self._failed = False
        self._gl = None
        self._colors: list = []
        self._have_cover = False
        self._pending: QImage | None = None
        self._pending_seed = None
        self._seed = 0
        self._speed = self._goal = 0.0
        self._level, self._level_at, self._avg, self._peak = 0.0, 0.0, 0.0, 0.05
        self._spectrum = ([0.0] * 4, [0.0] * 4)
        self._time = 0.0
        self._xfade = self._pinch = 1.0
        self._pinch = 0.0
        self._blur = self._sat = 0.0
        self._init_state = False
        self._cur_tex = None
        self._prev_id = 0
        self._blend_dirty = True
        self._blend_rendered = False
        self._mesh = None
        self._mesh_key = None
        self._rot = self._ba = self._bb = None
        self._last = 0.0
        self._filtered = False
        self._held = False
        self._running = False
        self._sdt = 0.0
        self._power = [0.0] * 4
        self._t = QTimer(self, interval=1000 // _FPS, timeout=self.update)
        self._t.setTimerType(Qt.TimerType.CoarseTimer)

    def set_colors(self, colors: list, ms: int = 900) -> None:
        self._colors = [c for c, _ in colors if c.isValid()][:3]
        if not self._have_cover:
            self._queue(self._placeholder(), None)

    def set_cover(self, pm, seed: str = '') -> None:
        if pm is None or pm.isNull():
            return
        self._have_cover = True
        self._queue(pm.toImage(), seed)

    def set_held(self, on: bool) -> None:
        self._held = on
        self._sync()
        if not on:
            self.update()

    def set_playing(self, on: bool) -> None:
        self._goal = 1.0 if on else 0.0
        self._sync()

    def set_level(self, value: float) -> None:
        pass

    def _placeholder(self) -> QImage:
        cols = self._colors or [QColor(c) for c in _FALLBACK]
        img = QImage(64, 64, QImage.Format.Format_RGBA8888)
        g = QLinearGradient(0, 0, 64, 64)
        for i, c in enumerate(cols):
            g.setColorAt(0 if len(cols) == 1 else i / (len(cols) - 1), c)
        p = QPainter(img)
        p.fillRect(img.rect(), g)
        p.end()
        return img

    def _queue(self, img: QImage, seed) -> None:
        self._pending, self._pending_seed = img, seed
        self._blend_dirty = True
        self._sync()
        self.update()

    def _upload(self) -> None:
        img, seed = self._pending, self._pending_seed
        self._pending = None
        if seed is not None:
            self._seed = _seed_index(seed)
            self._mesh_key = None
        side = 512
        img = img.convertToFormat(QImage.Format.Format_RGBA8888).scaled(
            side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side).mirrored(False, True)
        tex = QOpenGLTexture(img, QOpenGLTexture.MipMapGeneration.DontGenerateMipMaps)
        tex.setMinMagFilters(QOpenGLTexture.Filter.Linear, QOpenGLTexture.Filter.Linear)
        tex.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
        if self._blend_rendered:
            QOpenGLFramebufferObject.blitFramebuffer(self._hold, self._blend)
            self._prev_id = self._hold.texture()
            self._xfade = 0.0
        else:
            self._prev_id = 0
            self._xfade = 1.0
        if self._cur_tex is not None:
            self._cur_tex.destroy()
        self._cur_tex = tex
        self._blend_dirty = True

    def _fbo(self, w, h, half=False):
        f = QOpenGLFramebufferObjectFormat()
        if half:
            f.setInternalTextureFormat(_GL_RGBA16F)
        fbo = QOpenGLFramebufferObject(max(1, w), max(1, h), f)
        gl = self._gl
        gl.glBindTexture(_GL_TEX2D, fbo.texture())
        gl.glTexParameteri(_GL_TEX2D, 0x2801, 0x2601)
        gl.glTexParameteri(_GL_TEX2D, 0x2800, 0x2601)
        gl.glBindTexture(_GL_TEX2D, 0)
        return fbo

    def _prog(self, vs, fs):
        p = QOpenGLShaderProgram()
        if not (p.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, vs)
                and p.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fs) and p.link()):
            raise RuntimeError(p.log())
        return p

    def initializeGL(self) -> None:
        try:
            _LOC.clear()
            self._cur_tex, self._rot, self._ba, self._bb = None, None, None, None
            self._prev_id, self._blend_rendered, self._blend_dirty, self._mesh_key = 0, False, True, None
            self._xfade = self._pinch = 1.0
            self._init_state = False
            prof = QOpenGLVersionProfile()
            fmt = self.format()
            prof.setVersion(fmt.majorVersion(), fmt.minorVersion())
            prof.setProfile(fmt.profile())
            self._gl = gl = QOpenGLVersionFunctionsFactory.get(prof, self.context())
            _GLF[0] = gl
            gl.initializeOpenGLFunctions()
            self._p_blend = self._prog(_FS_VS, _BLEND_FS)
            self._p_rot = self._prog(_ROTATE_VS, _ROTATE_FS)
            self._p_blur = self._prog(_FS_VS, _BLUR_FS)
            self._p_pinch = self._prog(_PINCH_VS, _PINCH_FS)
            self._vao_empty = QOpenGLVertexArrayObject()
            self._vao_empty.create()
            self._vao_mesh = QOpenGLVertexArrayObject()
            self._vao_mesh.create()
            self._vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            self._vbo.create()
            self._blend = self._fbo(_BLEND_SIZE, _BLEND_SIZE)
            self._hold = self._fbo(_BLEND_SIZE, _BLEND_SIZE)
            self.context().aboutToBeDestroyed.connect(self._free)
        except Exception:
            _log.exception('backdrop init failed')
            self._failed = True
            self._halt()

    def _halt(self) -> None:
        self._running = False
        self._t.stop()

    def _free(self) -> None:
        self.makeCurrent()
        if self._cur_tex is not None:
            self._cur_tex.destroy()
            self._cur_tex = None
        self._blend = self._hold = self._rot = self._ba = self._bb = None
        self.doneCurrent()

    def _ensure_targets(self, w, h):
        tw, th = max(1, int(w * _RENDER_SCALE) // _DOWN), max(1, int(h * _RENDER_SCALE) // _DOWN)
        if self._rot is not None and self._rot.width() == tw and self._rot.height() == th:
            return
        self._rot, self._ba, self._bb = (self._fbo(tw, th, True) for _ in range(3))

    def _load_mesh(self, landscape):
        key = (landscape, self._seed)
        if key == self._mesh_key:
            return
        data = _pinch_mesh(landscape, self._seed)
        self._vao_mesh.bind()
        self._vbo.bind()
        self._vbo.allocate(data, len(data))
        self._p_pinch.bind()
        for loc, off in ((0, 0), (1, 8), (2, 16)):
            self._p_pinch.enableAttributeArray(loc)
            self._p_pinch.setAttributeBuffer(loc, _GL_FLOAT, off, 2, 24)
        self._p_pinch.release()
        self._vao_mesh.release()
        self._mesh_count = len(data) // 24
        self._mesh_key = key

    def _advance(self, dt: float, landscape: bool) -> None:
        now = time.monotonic()
        self._speed += (self._goal - self._speed) * (1 - math.exp(-dt / 0.5))
        if self._goal == 0.0 and self._speed < 0.003:
            self._speed = 0.0
        self._time += dt * self._speed * (0.1 if self._still else _FLOW)
        rate = dt / (_TRANS / 2)
        self._xfade = min(1.0, self._xfade + rate)
        self._pinch = min(1.0, self._pinch + rate)
        bt, st = _blur_target(landscape), _sat_target(landscape)
        if not self._init_state:
            self._blur, self._sat, self._init_state = bt, st, True
        else:
            step = _BLUR_RATE * dt
            self._blur += min(step, max(-step, bt - self._blur))
            self._sat += (st - self._sat) * min(1.0, rate)

    def _matrix(self, i: int, aspect: float) -> QMatrix4x4:
        p = self._power
        mm = p[0] + (p[1] - p[0]) * 0.1
        s = 1 + mm * mm * 0.33
        ang = 2 * math.pi * self._time
        tx, ty, sc = _MODELS[i]
        parent, period = _PERIODS[i]
        m = QMatrix4x4()
        m.scale(s, s, 1)
        if aspect >= 1:
            m.scale(1, aspect, 1)
        else:
            m.scale(1 / aspect, 1, 1)
        if parent is not None:
            m.rotate(-math.degrees(ang / _PERIODS[parent][1]), 0, 0, 1)
        m.translate(tx, ty, 0)
        m.scale(sc, sc, 1)
        m.rotate(-math.degrees(ang / period), 0, 0, 1)
        return m

    def _idle(self) -> bool:
        return (self._speed == 0.0 and self._goal == 0.0 and self._pending is None and self._xfade >= 1.0
                and self._pinch >= 1.0 and True)

    def _fill(self) -> None:
        c = self._colors[0] if self._colors else QColor(_FALLBACK[0])
        f = self.context().functions()
        f.glClearColor(c.redF() * 0.4, c.greenF() * 0.4, c.blueF() * 0.4, 1.0)
        f.glClear(_GL_COLOR)

    def paintGL(self) -> None:
        gl = self._gl
        if self._failed or gl is None or (self._cur_tex is None and self._pending is None):
            self._fill()
            return
        try:
            self._frame(gl)
        except Exception:
            _log.exception('backdrop frame failed')
            self._failed = True
            self._halt()
            self._fill()

    def _bind_tex(self, unit, tex_id):
        self._gl.glActiveTexture(_GL_TEX0 + unit)
        self._gl.glBindTexture(_GL_TEX2D, tex_id)

    def _frame(self, gl) -> None:
        dpr = self.devicePixelRatioF()
        w, h = max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr))
        landscape = w > h
        now = time.monotonic()
        dt = min(0.1, max(0.0, now - self._last)) if self._last else 1 / _FPS
        self._sdt = dt if not self._last or self._sdt == 0.0 else self._sdt * 0.85 + dt * 0.15
        dt = self._sdt
        self._last = now
        if self._pending is not None:
            self._upload()
        if self._cur_tex is None:
            return
        self._ensure_targets(w, h)
        self._advance(dt, landscape)
        self._load_mesh(landscape)
        gl.glDisable(0x0B71)
        gl.glDisable(0x0BE2)
        gl.glDisable(0x0B44)
        gl.glDisable(0x0C11)
        gl.glDisable(0x0BE2)
        gl.glColorMask(True, True, True, True)
        gl.glClearColor(0.0, 0.0, 0.0, 1.0)
        self._vao_empty.bind()
        if self._blend_dirty or self._xfade < 1.0:
            self._blend.bind()
            gl.glViewport(0, 0, _BLEND_SIZE, _BLEND_SIZE)
            pb = self._p_blend
            pb.bind()
            self._bind_tex(0, self._prev_id or self._cur_tex.textureId())
            self._bind_tex(1, self._cur_tex.textureId())
            _set(pb, 'uPrevious', 0)
            _set(pb, 'uCurrent', 1)
            _set(pb, 'uMix', float(_ease_out(self._xfade)) if self._prev_id else 1.0)
            gl.glDrawArrays(_GL_TRIANGLES, 0, 3)
            self._blend.release()
            self._blend_rendered = True
            self._blend_dirty = self._xfade < 1.0
        rot = self._rot
        rot.bind()
        gl.glViewport(0, 0, rot.width(), rot.height())
        gl.glClear(_GL_COLOR)
        pr = self._p_rot
        pr.bind()
        tau = 2 * math.pi * self._time
        _set(pr, 'uAng', QVector3D((tau / 120.0) % (2 * math.pi), (tau / 70.0) % (2 * math.pi), (tau / 90.0) % (2 * math.pi)))
        _set(pr, 'uAspect', float(w / h))
        _set(pr, 'uBlackScrim', _BLACK)
        _set(pr, 'uContrast', 1 + self._power[0] * 0.076)
        _set(pr, 'uSaturation', self._sat + self._power[2] * 0.166)
        _set(pr, 'uInstanceStep', _STEP)
        self._bind_tex(0, self._blend.texture())
        _set(pr, 'uArtwork', 0)
        gl.glDrawArraysInstanced(_GL_TRIANGLES, 0, 6, 3)
        rot.release()
        sigma_key = round(self._blur * _RENDER_SCALE * dpr / _DOWN * 2)
        src_id = rot.texture()
        if sigma_key >= 1:
            sigma = sigma_key / 2
            pbl = self._p_blur
            pbl.bind()
            _set(pbl, 'uTexel', QVector2D(1 / rot.width(), 1 / rot.height()))
            _set(pbl, 'uSigma', float(sigma))
            _set(pbl, 'uRadius', int(min(_MAX_R, max(1, math.ceil(3 * sigma)))))
            _set(pbl, 'uTexture', 0)
            for dst, d, src in ((self._ba, QVector2D(1, 0), src_id), (self._bb, QVector2D(0, 1), self._ba.texture())):
                dst.bind()
                gl.glViewport(0, 0, dst.width(), dst.height())
                _set(pbl, 'uDir', d)
                self._bind_tex(0, src)
                gl.glDrawArrays(_GL_TRIANGLES, 0, 3)
                dst.release()
            src_id = self._bb.texture()
        self._vao_empty.release()
        gl.glBindFramebuffer(_GL_FRAMEBUFFER, self.defaultFramebufferObject())
        gl.glViewport(0, 0, w, h)
        gl.glClear(_GL_COLOR)
        self._vao_empty.bind()
        pb = self._p_blend
        pb.bind()
        self._bind_tex(0, src_id)
        self._bind_tex(1, src_id)
        _set(pb, 'uPrevious', 0)
        _set(pb, 'uCurrent', 1)
        _set(pb, 'uMix', 1.0)
        gl.glDrawArrays(_GL_TRIANGLES, 0, 3)
        self._vao_empty.release()
        pp = self._p_pinch
        pp.bind()
        _set(pp, 'uPinchMix', float(_ease_in_out(self._pinch)))
        _set(pp, 'uWarpMix', (math.sin(self._time / _WARP) + 1) * 0.5)
        _set(pp, 'uWhiteScrim', _WHITE)
        _set(pp, 'uBrightness', 1.0)
        _set(pp, 'uGrade', 1.0)
        _set(pp, 'uDitherStep', 1 / 255)
        self._bind_tex(0, src_id)
        _set(pp, 'uBlurred', 0)
        self._vao_mesh.bind()
        gl.glDrawArrays(_GL_TRIANGLES, 0, self._mesh_count)
        self._vao_mesh.release()
        pp.release()
        if self._idle():
            self._halt()

    def _tick(self) -> None:
        if self._running:
            self.update()

    def _sync(self) -> None:
        live = self.isVisible() and not self._held and not self._failed and not self.window().isMinimized() and not self._still
        if live and (self._pending is not None or not self._idle()):
            if not self._running:
                self._last = 0.0
                self._running = True
                self._t.start()
                self.update()
        elif not live:
            self._halt()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._still = bool(self._reduced())
        if not self._filtered:
            self._filtered = True
            self.window().installEventFilter(self)
        self.update()
        self._sync()

    def hideEvent(self, e) -> None:
        self._halt()
        super().hideEvent(e)

    def eventFilter(self, o, e):
        if e.type() == QEvent.Type.WindowStateChange:
            self._sync()
        return False
