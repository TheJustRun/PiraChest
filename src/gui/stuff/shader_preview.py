from __future__ import annotations

import hashlib
import logging
import os
import struct
from contextlib import suppress

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QMatrix4x4, QOffscreenSurface, QOpenGLContext, QPixmap, QSurfaceFormat
from PySide6.QtOpenGL import (
    QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture,
    QOpenGLVersionFunctionsFactory, QOpenGLVersionProfile, QOpenGLVertexArrayObject,
)
from PySide6.QtWidgets import QApplication

from src.core.config import paths, settings
from src.core.theme import opengl_available, preset_meta

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 320, 180
STILL_TIME = 8.0
_IDLE_MS = 5000
_GL_FLOAT = 0x1406
_GL_TRIANGLE_STRIP = 0x0005
_GL_COLOR_BUFFER_BIT = 0x4000
_GL_TEXTURE_2D = 0x0DE1
_GL_TEXTURE0 = 0x84C0
_SAMPLERS = ('source', 'src', 'iChannel0', 'tex', 'image', 'uTexture')


def _accent(meta) -> QColor:
    custom = '' if meta.locked_accent else str(getattr(settings, 'accent_color', '') or '')
    color = QColor(custom) if custom else QColor()
    return color if color.isValid() else QColor(meta.palette['accent'])


def _cache_path(meta) -> str | None:
    try:
        stamp = os.stat(meta.background_shader_path)
    except (OSError, TypeError):
        return None
    key = f'{meta.background_shader_path}|{stamp.st_mtime_ns}|{stamp.st_size}|{_accent(meta).name()}|' \
          f'{meta.background_shader_image_path}'
    folder = os.path.join(paths.app_data_dir, 'cache', 'shader_previews')
    return os.path.join(folder, hashlib.sha1(key.encode()).hexdigest() + '.png')


class _Renderer:

    def __init__(self):
        fmt = QSurfaceFormat()
        fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        self.context = QOpenGLContext()
        self.context.setFormat(fmt)
        if not self.context.create():
            raise RuntimeError('OpenGL context creation failed')
        self.surface = QOffscreenSurface()
        self.surface.setFormat(self.context.format())
        self.surface.create()
        if not self.context.makeCurrent(self.surface):
            raise RuntimeError('OpenGL context is unavailable')
        self.programs: dict = {}
        self.textures: dict = {}
        profile = QOpenGLVersionProfile()
        profile.setVersion(3, 3)
        profile.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        self.gl = QOpenGLVersionFunctionsFactory.get(profile, self.context)
        if self.gl is None:
            raise RuntimeError('OpenGL 3.3 is unavailable')
        with suppress(Exception):
            self.gl.initializeOpenGLFunctions()
        quad = struct.pack('<16f', -1, -1, 0, 0, 1, -1, 1, 0, -1, 1, 0, 1, 1, 1, 1, 1)
        self.vao = QOpenGLVertexArrayObject()
        self.vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        if not self.vao.create() or not self.vbo.create():
            raise RuntimeError('OpenGL buffers are unavailable')
        self.vao.bind()
        self.vbo.bind()
        self.vbo.allocate(quad, len(quad))
        from ..main_window import _VERTEX_SHADER
        setup = QOpenGLShaderProgram()
        if not setup.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, _VERTEX_SHADER):
            raise RuntimeError(f'Preview vertex shader failed: {setup.log()}')
        for index, offset in ((0, 0), (1, 8)):
            setup.enableAttributeArray(index)
            setup.setAttributeBuffer(index, _GL_FLOAT, offset, 2, 16)
        self.vao.release()
        self.vbo.release()
        self.fbo = QOpenGLFramebufferObject(WIDTH, HEIGHT)
        self.context.doneCurrent()

    def _program(self, path: str):
        if path not in self.programs:
            from ..main_window import _VERTEX_SHADER, _translate_fragment
            self.programs[path] = None
            with open(path, encoding='utf-8', errors='replace') as handle:
                source = _translate_fragment(handle.read())
            program = QOpenGLShaderProgram()
            if (program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, _VERTEX_SHADER)
                    and program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, source)
                    and program.link()):
                self.programs[path] = program
            else:
                logger.warning('Shader preview failed for %s: %s', path, program.log())
        return self.programs[path]

    def _texture(self, path: str):
        if path not in self.textures:
            image = QImage(path)
            self.textures[path] = None if image.isNull() else QOpenGLTexture(image)
        return self.textures[path]

    def render(self, meta, seconds: float) -> QImage | None:
        if not self.context.makeCurrent(self.surface):
            return None
        try:
            program = self._program(meta.background_shader_path)
            if program is None:
                return None
            gl = self.gl
            self.fbo.bind()
            gl.glViewport(0, 0, WIDTH, HEIGHT)
            gl.glClearColor(0.0, 0.0, 0.0, 1.0)
            gl.glClear(_GL_COLOR_BUFFER_BIT)
            program.bind()
            location = program.uniformLocation
            program.setUniformValue(location('qt_Matrix'), QMatrix4x4())
            for name, value in (('qt_Opacity', 1.0), ('flipV', 1.0), ('time', seconds),
                                ('deltaTime', 1 / 30), ('clickTime', -1000.0)):
                gl.glUniform1f(location(name), value)
            gl.glUniform2f(location('resolution'), float(WIDTH), float(HEIGHT))
            accent = _accent(meta)
            gl.glUniform4f(location('accentColor'), accent.redF(), accent.greenF(), accent.blueF(), 1.0)
            texture = self._texture(meta.background_shader_image_path) if meta.background_shader_image_path else None
            if texture is not None:
                gl.glActiveTexture(_GL_TEXTURE0)
                gl.glBindTexture(_GL_TEXTURE_2D, texture.textureId())
                for name in _SAMPLERS:
                    gl.glUniform1i(location(name), 0)
            self.vao.bind()
            gl.glDrawArrays(_GL_TRIANGLE_STRIP, 0, 4)
            self.vao.release()
            program.release()
            image = self.fbo.toImage().convertToFormat(QImage.Format.Format_RGB32)
            self.fbo.release()
            return image
        finally:
            self.context.doneCurrent()

    def close(self) -> None:
        if not self.context.makeCurrent(self.surface):
            return
        for texture in self.textures.values():
            if texture is not None:
                texture.destroy()
        self.textures.clear()
        self.programs.clear()
        self.fbo = None
        self.vao.destroy()
        self.vbo.destroy()
        self.context.doneCurrent()
        self.surface.destroy()


class ShaderPreviews(QObject):
    ready = Signal(str)
    _instance: 'ShaderPreviews | None' = None

    def __init__(self):
        super().__init__(QApplication.instance())
        self._stills: dict[str, tuple[tuple, QPixmap]] = {}
        self._queue: dict[str, str] = {}
        self._failed: set[str] = set()
        self._renderer: _Renderer | None = None
        self._next = QTimer(self)
        self._next.setSingleShot(True)
        self._next.setInterval(15)
        self._next.timeout.connect(self._render_next)
        self._idle = QTimer(self)
        self._idle.setSingleShot(True)
        self._idle.setInterval(_IDLE_MS)
        self._idle.timeout.connect(self.release)
        QApplication.instance().aboutToQuit.connect(self.release)

    @classmethod
    def get(cls) -> 'ShaderPreviews':
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def still(self, option_id: str) -> QPixmap | None:
        meta = preset_meta(option_id)
        if meta is None:
            return None
        key = (meta, _accent(meta).rgba())
        cached = self._stills.get(option_id)
        if cached is not None and cached[0][0] is key[0] and cached[0][1] == key[1]:
            return cached[1]
        if self._queue.get(option_id) is not None:
            return None
        path = _cache_path(meta)
        if path is None:
            return None
        if os.path.isfile(path):
            pixmap = QPixmap(path)
            if not pixmap.isNull():
                self._stills[option_id] = (key, pixmap)
                return pixmap
        if path not in self._failed and opengl_available():
            self._queue[option_id] = path
            if not self._next.isActive():
                self._next.start()
        return None

    def frame(self, option_id: str, seconds: float) -> QPixmap | None:
        meta = preset_meta(option_id)
        if meta is None:
            return None
        image = self._render(meta, seconds)
        return None if image is None else QPixmap.fromImage(image)

    def _render(self, meta, seconds: float) -> QImage | None:
        if not opengl_available():
            return None
        try:
            if self._renderer is None:
                self._renderer = _Renderer()
            self._idle.start()
            return self._renderer.render(meta, seconds)
        except Exception:
            logger.exception('Shader preview rendering failed')
            return None

    def _render_next(self) -> None:
        if not self._queue:
            return
        option_id = next(iter(self._queue))
        path = self._queue.pop(option_id)
        meta = preset_meta(option_id)
        image = self._render(meta, STILL_TIME) if meta is not None else None
        if image is None:
            self._failed.add(path)
        else:
            with suppress(OSError):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                image.save(path, 'PNG')
            self._stills[option_id] = ((meta, _accent(meta).rgba()), QPixmap.fromImage(image))
            self.ready.emit(option_id)
        if self._queue:
            self._next.start()

    def release(self) -> None:
        renderer, self._renderer = self._renderer, None
        if renderer is not None:
            with suppress(Exception):
                renderer.close()
