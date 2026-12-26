from __future__ import annotations

import functools
import os
import sys
from contextlib import suppress
from PySide6.QtGui import QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PySide6.QtOpenGL import QOpenGLShader, QOpenGLShaderProgram, QOpenGLVersionFunctionsFactory, QOpenGLVersionProfile

GL_VERSION = (4, 1) if sys.platform == "darwin" else (3, 3)
_GL_LINUX = sys.platform.startswith("linux")
# Qt asks GLX for an exact FBConfig match. Mesa/Intel setups often reject the
# CoreProfile request even when the driver can render, so probe NoProfile too.
_GL_PROFILES = ((QSurfaceFormat.OpenGLContextProfile.NoProfile,
                 QSurfaceFormat.OpenGLContextProfile.CoreProfile)
                if _GL_LINUX else (QSurfaceFormat.OpenGLContextProfile.CoreProfile,))
_GL_CHOSEN: tuple[QSurfaceFormat.OpenGLContextProfile, tuple[int, int]] | None = None


def _probe_gl(profile, version: tuple[int, int]) -> bool:
    ctx = surface = share = None
    made_current = False
    try:
        fmt = QSurfaceFormat()
        fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
        fmt.setVersion(*version)
        fmt.setProfile(profile)
        fmt.setAlphaBufferSize(0)
        ctx = QOpenGLContext()
        ctx.setFormat(fmt)
        if not ctx.create() or ctx.isOpenGLES() or ctx.format().version() < version:
            return False
        surface = QOffscreenSurface()
        surface.setFormat(ctx.format())
        surface.create()
        if not surface.isValid():
            return False
        made_current = ctx.makeCurrent(surface)
        if not made_current:
            return False
        vp = QOpenGLVersionProfile()
        vp.setVersion(*version)
        vp.setProfile(profile)
        if QOpenGLVersionFunctionsFactory.get(vp, ctx) is None:
            return False
        share = QOpenGLContext()
        share.setFormat(ctx.format())
        share.setShareContext(ctx)
        if not share.create():
            return False
        prog = QOpenGLShaderProgram()
        header = "#version 330\n"
        return (prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex,
                                             header + "void main(){gl_Position=vec4(0.0);}")
                and prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment,
                                                 header + "out vec4 c;void main(){c=vec4(1.0);}")
                and prog.link())
    except Exception:
        return False
    finally:
        with suppress(Exception):
            if made_current:
                ctx.doneCurrent()
            if surface is not None:
                surface.destroy()


@functools.cache
def opengl_available() -> bool:
    global _GL_CHOSEN
    if os.environ.get('PIRACHEST_GL_DISABLED') == '1':
        return False
    for profile in _GL_PROFILES:
        if _probe_gl(profile, GL_VERSION):
            _GL_CHOSEN = (profile, GL_VERSION)
            return True
    return False


def gl_surface_format(alpha: bool = False, samples: int = 0) -> QSurfaceFormat:
    """Surface format for the GL widgets, matching the probe that succeeded."""
    profile, version = _GL_CHOSEN or (
        _GL_PROFILES[0] if _GL_PROFILES else QSurfaceFormat.OpenGLContextProfile.CoreProfile, GL_VERSION)
    fmt = QSurfaceFormat()
    fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    fmt.setVersion(*version)
    fmt.setProfile(profile)
    fmt.setAlphaBufferSize(8 if alpha else 0)
    if samples:
        fmt.setSamples(samples)
    return fmt
