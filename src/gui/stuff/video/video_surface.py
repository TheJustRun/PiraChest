from __future__ import annotations

import logging
from typing import Optional

from PySide6.QtCore import QSize, QTimer, Qt, Signal
from PySide6.QtGui import QImage, QOpenGLContext, QPainter, QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QSizePolicy, QWidget

from src.core.playback.mpv import gl_get_proc_address
from src.core.theme import gl_surface_format, opengl_available

logger = logging.getLogger(__name__)


class VideoSurface(QOpenGLWidget):

    videoSizeChanged = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setStyleSheet('background:black;')
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        fmt = QSurfaceFormat(self.format())
        fmt.setDepthBufferSize(0)
        fmt.setStencilBufferSize(0)
        fmt.setSamples(0)
        if opengl_available():
            chosen = gl_surface_format(alpha=False)
            fmt.setVersion(chosen.majorVersion(), chosen.minorVersion())
            fmt.setProfile(chosen.profile())
        self.setFormat(fmt)
        self.setTextureFormat(0x8058)
        self._player = None
        self._attached = False
        self._last_size = QSize()
        self._frame = QImage()

    def attach(self, player) -> None:
        valid = self.isValid()
        if valid:
            self.makeCurrent()
        try:
            if self._player is not None and self._player is not player:
                self._detach_player()
            if player is not None and player is not self._player:
                try:
                    player.file_loaded.connect(self._on_file_loaded)
                except (AttributeError, TypeError):
                    pass
            self._player = player
            if valid:
                self._attach_now()
        finally:
            if valid:
                self.doneCurrent()
        if self.isVisible():
            self.update()

    def detach(self) -> None:
        valid = self.isValid()
        if valid:
            self.makeCurrent()
        try:
            self._detach_player()
        finally:
            if valid:
                self.doneCurrent()
        self.update()

    def _detach_player(self) -> None:
        player, self._player = self._player, None
        if player is not None:
            try:
                player.file_loaded.disconnect(self._on_file_loaded)
            except (AttributeError, TypeError, RuntimeError):
                pass
        if self._attached and player is not None:
            player.detach_render()
        self._attached = False

    def _on_gl_destroying(self) -> None:
        if not self._attached:
            return
        self.makeCurrent()
        try:
            if self._player is not None:
                self._player.detach_render()
            self._attached = False
        finally:
            self.doneCurrent()

    def _on_file_loaded(self) -> None:
        self._emit_video_size()
        self.update()

    def _attach_now(self) -> None:
        if QOpenGLContext.currentContext() is None or self._player is None:
            return
        self._attached = self._player.attach_render(self, gl_get_proc_address)
        if not self._attached:
            logger.warning('Could not create the libmpv render context')
        self._emit_video_size()
        QTimer.singleShot(0, self.update)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.update()

    def mpv_update(self) -> None:
        if self.isVisible():
            self.update()

    def videoSize(self) -> QSize:
        player = self._player
        if player is None:
            return QSize()
        width, height = player.video_size()
        return QSize(width, height) if width > 0 and height > 0 else QSize()

    def _emit_video_size(self) -> None:
        size = self.videoSize()
        if size != self._last_size:
            self._last_size = size
            self.videoSizeChanged.emit()

    def videoSink(self):
        return None

    def clear(self) -> None:
        self.update()

    def initializeGL(self) -> None:
        self._attached = False
        ctx = self.context()
        if ctx is not None:
            ctx.aboutToBeDestroyed.connect(self._on_gl_destroying, Qt.ConnectionType.DirectConnection)
        self._attach_now()
        self._fill_black()

    def paintGL(self) -> None:
        player = self._player
        if player is not None and self._attached:
            ratio = self.devicePixelRatioF()
            w, h = max(1, int(self.width() * ratio)), max(1, int(self.height() * ratio))
            if player.software:
                if self._frame.size() != QSize(w, h):
                    self._frame = QImage(w, h, QImage.Format.Format_RGB32)
                if player.render_frame_sw(self._frame):
                    painter = QPainter(self)
                    painter.drawImage(self.rect(), self._frame)
                    painter.end()
                    return
            elif player.render_frame(self.defaultFramebufferObject(), w, h):
                return
        self._fill_black()

    def _fill_black(self) -> None:
        ctx = QOpenGLContext.currentContext()
        if ctx is None:
            return
        try:
            fns = ctx.functions()
            fns.glClearColor(0.0, 0.0, 0.0, 1.0)
            fns.glClear(0x00004000)
        except Exception:
            logger.debug('Could not clear the video surface', exc_info=True)


class _FallbackVideoSurface(QWidget):
    """Black placeholder used when OpenGL is unavailable (external player mode)."""

    videoSizeChanged = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setStyleSheet('background:black;')
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._player = None
        self._last_size = QSize()

    def attach(self, player) -> None:
        self._player = player

    def detach(self) -> None:
        self._player = None

    def clear(self) -> None:
        self.update()

    def mpv_update(self) -> None:
        self.update()

    def videoSink(self):
        return None

    def videoSize(self) -> QSize:
        player = self._player
        if player is None:
            return QSize()
        width, height = player.video_size()
        return QSize(width, height) if width > 0 and height > 0 else QSize()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        painter.end()


def create_video_surface(parent: Optional[QWidget] = None):
    if opengl_available():
        return VideoSurface(parent)
    return _FallbackVideoSurface(parent)
