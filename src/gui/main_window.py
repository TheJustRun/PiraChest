from __future__ import annotations

import collections
import ctypes
import faulthandler
import gc
import logging
import math
import os
import re
import shlex
import signal
import struct
import subprocess
import sys
import threading
import time
import weakref
from contextlib import suppress
from functools import partial
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QAbstractNativeEventFilter,
    Property,
    QAbstractAnimation,
    QEasingCurve,
    QElapsedTimer,
    QEvent,
    qInstallMessageHandler,
    QObject,
    QParallelAnimationGroup,
    QSequentialAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QtMsgType,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QIcon,
    QImage,
    QImageReader,
    QKeySequence,
    QMatrix4x4,
    QMouseEvent,
    QMovie,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QPixmapCache,
    QShortcut,
    QSurfaceFormat,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtOpenGL import (
    QOpenGLBuffer,
    QOpenGLFramebufferObject,
    QOpenGLShader,
    QOpenGLShaderProgram,
    QOpenGLTexture,
    QOpenGLVersionFunctionsFactory,
    QOpenGLVersionProfile,
    QOpenGLVertexArrayObject,
)
from PySide6.QtOpenGLWidgets import (
    QOpenGLWidget,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDial,
    QDialog,
    QFrame,
    QGraphicsBlurEffect,
    QGraphicsOpacityEffect,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollBar,
    QSlider,
    QSystemTrayIcon,
    QTableView,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    CheckBox,
    FluentIcon,
    FluentWindow,
    IconWidget,
    InfoBadge,
    InfoBadgePosition,
    InfoBar,
    InfoBarPosition,
    MessageBox,
    MessageBoxBase,
    NavigationItemPosition,
    Pivot,
    PrimaryPushButton,
    ProgressBar,
    PushButton,
    qconfig,
    setFont,
    setTheme,
    SplashScreen,
    StrongBodyLabel,
    SubtitleLabel,
    Theme,
    themeColor,
    ToolTip,
    ToolTipPosition,
    TransparentToolButton,
)
from qfluentwidgets.components.navigation.navigation_panel import NavigationDisplayMode
from shiboken6 import (
    isValid as _qt_is_valid,
)

from src.core import system as host
from src.core.config import (
    APP_NAME,
    apply_settings,
    nav_order,
    extract_cli_targets,
    ICON_FILE,
    is_admin,
    IS_CANARY,
    LOGO_FILE,
    paths,
    resolve_theme,
    save_settings,
    settings,
)
from src.core.theme import (
    gl_surface_format,
    opengl_available,
    dialog_gradient,
    activate_theme,
    active_preset_id,
    all_preset_ids,
    animations_enabled,
    apply_label_theme,
    apply_pivot_theme,
    apply_tool_button_theme,
    ChromeChip,
    ensure_contrast,
    fade_in,
    filled_icon,
    global_app_qss,
    manager as theme_manager,
    open_theme_maker,
    palette,
    preset_meta,
    register_theme_refresh,
    resolve_font_families,
    set_popout_sfx_hook,
    settings_qss,
    theme_background,
    theme_background_scope,
    theme_shader_aa,
    theme_shader_fps,
    theme_shader_image_path,
    theme_shader_path,
    theme_shader_scale,
    themed_icon,
    themed_nav_icon,
    to_color,
    trimmed_icon,
    WindowChrome,
)
from src.core.translations import (
    register_locale_refresh,
    tr,
)

from .stuff import install_icon_cache as _install_icon_cache
_install_icon_cache()

from .pages.home_page import (
    HomePage,
)
from .pages.settings_page import (
    apply_qfluentwidgets_font_families,
    apply_theme_font_families,
    confirm_experimental_features,
    get_sound_manager,
    install_ui_sound_filter,
    play_popout_sfx,
    set_debug_console_visible,
    SettingsPage,
    SHORTCUT_DEFAULTS,
    shortcut_map,
    show_update_dialog,
    tr_or,
    update_controller,
    UpdateOverlay,
)
from .stuff.onboarding import run_onboarding

set_popout_sfx_hook(play_popout_sfx)
logger = logging.getLogger(__name__)
DISCORD_URL = 'https://discord.gg/j7dBxTZMDE'

_LOG_FORMAT = '%(asctime)s [%(levelname)s] %(name)s — %(message)s'
_LOG_FILE_HANDLER: logging.FileHandler | None = None
_PREV_EXCEPTHOOK = None
_CRASH_FILE = None
_PENDING_CRASH_REPORT = ''
_QT_MESSAGE_HANDLER_INSTALLED = False
_LOG_MAX_BYTES = 2 * 1024 * 1024
_LOG_BACKUPS = 3

_REDACT_MAGNET_RE = re.compile(r'magnet:\?[^\s"\'<>]+', re.IGNORECASE)
_REDACT_URL_QUERY_RE = re.compile(r'(\b(?:https?|ftp)://[^\s"\'<>?]+)\?[^\s"\'<>]*', re.IGNORECASE)
_REDACT_URL_AUTH_RE = re.compile(r'(\b(?:https?|ftp)://)[^/\s"\'<>@]+@', re.IGNORECASE)
_REDACT_SECRET_RE = re.compile(
    r'(?i)\b(token|api[_-]?key|apikey|password|passwd|secret|auth|authorization|passkey)[=:]\s*[^\s&,;"\'<>]+')
_REDACT_BEARER_RE = re.compile(r'(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}')
_REDACT_WIN_USER_RE = re.compile(r'(?i)(\b[A-Z]:\\Users\\)[^\\\s"\']+')
_REDACT_UNIX_USER_RE = re.compile(r'(?i)(/home/)[^/\s"\']+')


def _redact_text(text: str) -> str:
    if not text:
        return text
    try:
        text = _REDACT_MAGNET_RE.sub('magnet:[redacted]', text)
        text = _REDACT_URL_QUERY_RE.sub(r'\1?<redacted>', text)
        text = _REDACT_URL_AUTH_RE.sub(r'\1<redacted>@', text)
        text = _REDACT_SECRET_RE.sub(lambda match: f'{match.group(1)}=<redacted>', text)
        text = _REDACT_BEARER_RE.sub(r'\1 <redacted>', text)
        text = _REDACT_WIN_USER_RE.sub(r'\1<user>', text)
        text = _REDACT_UNIX_USER_RE.sub(r'\1<user>', text)
    except Exception:
        logger.debug('Ignored exception', exc_info=True)
    return text


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return _redact_text(super().format(record))


def log_file_path() -> str:
    return os.path.join(paths.app_data_dir, 'logs', 'app.log')


def _crash_excepthook(exc_type, exc_value, exc_tb) -> None:
    logging.getLogger().critical('Unhandled exception', exc_info=(exc_type, exc_value, exc_tb))
    if _PREV_EXCEPTHOOK is not None:
        _PREV_EXCEPTHOOK(exc_type, exc_value, exc_tb)


def _thread_excepthook(args) -> None:
    if args.exc_type is SystemExit:
        return
    name = getattr(args.thread, 'name', '?')
    logging.getLogger().critical(
        'Unhandled exception in thread %s', name, exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def _unraisable_hook(unraisable) -> None:
    logging.getLogger().error(
        'Unraisable exception: %s (object=%r)', unraisable.err_msg or '', unraisable.object,
        exc_info=(unraisable.exc_type, unraisable.exc_value, unraisable.exc_traceback))


def _sigint_quit(signum, frame) -> None:
    app = QApplication.instance()
    if app is None:
        raise KeyboardInterrupt
    app.quit()


def _install_sigint_handler() -> None:
    try:
        signal.signal(signal.SIGINT, _sigint_quit)
    except (ValueError, OSError):
        pass


def _install_native_crash_log() -> None:
    global _CRASH_FILE, _PENDING_CRASH_REPORT
    if _CRASH_FILE is not None:
        return
    path = os.path.join(paths.app_data_dir, 'logs', 'crash.log')
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            with open(path, encoding='utf-8', errors='replace') as handle:
                _PENDING_CRASH_REPORT = handle.read().strip()
        _CRASH_FILE = open(path, 'w', encoding='utf-8')
        faulthandler.enable(file=_CRASH_FILE, all_threads=True)
    except Exception:
        logger.exception('Could not enable native crash log')


def _report_previous_crash() -> None:
    global _PENDING_CRASH_REPORT
    if _PENDING_CRASH_REPORT:
        report, _PENDING_CRASH_REPORT = _PENDING_CRASH_REPORT, ''
        logging.getLogger().critical('Previous run crashed natively:\n%s', report)


def install_exception_hooks() -> None:
    global _PREV_EXCEPTHOOK
    if _PREV_EXCEPTHOOK is None:
        _PREV_EXCEPTHOOK = sys.excepthook
        sys.excepthook = _crash_excepthook
        threading.excepthook = _thread_excepthook
        sys.unraisablehook = _unraisable_hook
        _install_sigint_handler()
    _install_native_crash_log()


def set_file_logging_enabled(enabled: bool) -> None:
    global _LOG_FILE_HANDLER
    root_logger = logging.getLogger()
    if enabled:
        if _LOG_FILE_HANDLER is not None:
            return
        path = log_file_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handler = RotatingFileHandler(
            path, maxBytes=_LOG_MAX_BYTES, backupCount=_LOG_BACKUPS, encoding='utf-8')
        handler.setFormatter(_RedactingFormatter(_LOG_FORMAT))
        root_logger.addHandler(handler)
        if root_logger.level > logging.INFO or root_logger.level == logging.NOTSET:
            root_logger.setLevel(logging.INFO)
        _LOG_FILE_HANDLER = handler
        logger.info('File logging enabled: %s', path)
        _report_previous_crash()
    elif _LOG_FILE_HANDLER is not None:
        root_logger.removeHandler(_LOG_FILE_HANDLER)
        _LOG_FILE_HANDLER.close()
        _LOG_FILE_HANDLER = None


def configure_logging(enable_file: bool = True) -> None:
    install_exception_hooks()
    install_qt_message_handler()
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(level=logging.INFO, format=_LOG_FORMAT)
    elif root_logger.level > logging.INFO or root_logger.level == logging.NOTSET:
        root_logger.setLevel(logging.INFO)
    formatter = _RedactingFormatter(_LOG_FORMAT)
    for handler in root_logger.handlers:
        handler.setFormatter(formatter)
    for name in ('httpx', 'httpcore', 'urllib3', 'asyncio', 'multipart'):
        logging.getLogger(name).setLevel(logging.WARNING)
    if enable_file:
        set_file_logging_enabled(True)


def _qt_message_handler(mode, context, message) -> None:
    levels = {
        QtMsgType.QtDebugMsg: logging.DEBUG,
        QtMsgType.QtInfoMsg: logging.INFO,
        QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR,
        QtMsgType.QtFatalMsg: logging.CRITICAL,
    }
    logging.getLogger('qt').log(levels.get(mode, logging.INFO), message)


def install_qt_message_handler() -> None:
    global _QT_MESSAGE_HANDLER_INSTALLED
    if _QT_MESSAGE_HANDLER_INSTALLED:
        return
    qInstallMessageHandler(_qt_message_handler)
    _QT_MESSAGE_HANDLER_INSTALLED = True


def shutdown_logging() -> None:
    global _LOG_FILE_HANDLER
    if _LOG_FILE_HANDLER is not None:
        logging.getLogger().removeHandler(_LOG_FILE_HANDLER)
        _LOG_FILE_HANDLER.close()
        _LOG_FILE_HANDLER = None
    logging.shutdown()


_GL_COLOR_BUFFER_BIT = 0x4000
_GL_TRIANGLE_STRIP = 0x0005
_GL_FLOAT = 0x1406
_GL_TEXTURE_2D = 0x0DE1
_GL_TEXTURE0 = 0x84C0
_GL_FRAMEBUFFER = 0x8D40
_GL_BLEND = 0x0BE2
_GL_SRC_ALPHA = 0x0302
_GL_ONE_MINUS_SRC_ALPHA = 0x0303
_GL_ONE = 1
_BLUR_DOWN = 4
_GL_MULTISAMPLE = 0x809D
_GL_TEXTURE_MAG_FILTER = 0x2800
_GL_TEXTURE_MIN_FILTER = 0x2801
_GL_LINEAR = 0x2601

_VERTEX_SHADER = """#version 330
layout(location = 0) in vec2 qt_Vertex;
layout(location = 1) in vec2 qt_UV;
uniform mat4 qt_Matrix;
uniform float flipV;
out vec2 qt_TexCoord0;
void main() {
    qt_TexCoord0 = vec2(qt_UV.x, mix(qt_UV.y, 1.0 - qt_UV.y, flipV));
    gl_Position = qt_Matrix * vec4(qt_Vertex, 0.0, 1.0);
}
"""

_BLIT_FRAG = """#version 330
in vec2 qt_TexCoord0;
out vec4 fragColor;
uniform sampler2D src;
uniform float qt_Opacity;
void main() {
    vec4 c = texture(src, qt_TexCoord0) * qt_Opacity;
    fragColor = vec4(c.rgb, 1.0);
}
"""

_SOLID_FRAG = """#version 330
out vec4 fragColor;
uniform vec4 color;
void main() {
    fragColor = color;
}
"""

_MEDIA_BLUR_FRAG = """#version 330
in vec2 qt_TexCoord0;
out vec4 fragColor;
uniform sampler2D src;
uniform float qt_Opacity;
uniform vec2 direction;
uniform float sigma;

vec4 fetch(vec2 uv) {
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) return vec4(0.0);
    return texture(src, uv);
}

void main() {
    if (sigma < 0.05) { fragColor = vec4(texture(src, qt_TexCoord0).rgb * qt_Opacity, 1.0); return; }

    const int MAXR = 96;
    int radius = int(min(float(MAXR), ceil(sigma * 3.0)));
    float inv2s2 = 1.0 / (2.0 * sigma * sigma);

    float wsum = 1.0;
    vec4 acc = fetch(qt_TexCoord0);
    // Two neighbouring taps folded into one bilinear fetch: 2K+1 weights for K+1 reads.
    for (int i = 1; i <= MAXR; i += 2) {
        if (i > radius) break;
        float w1 = exp(-float(i * i) * inv2s2);
        float w2 = (i + 1 <= radius) ? exp(-float((i + 1) * (i + 1)) * inv2s2) : 0.0;
        float w  = w1 + w2;
        float off = (float(i) * w1 + float(i + 1) * w2) / w;
        acc  += (fetch(qt_TexCoord0 + direction * off) + fetch(qt_TexCoord0 - direction * off)) * w;
        wsum += 2.0 * w;
    }
    vec4 o = (acc / wsum) * qt_Opacity;
    fragColor = vec4(o.rgb, 1.0);
}
"""

_VERSION_RE = re.compile(r'#version[^\n]*')
_BUF_BLOCK_RE = re.compile(r'layout\s*\(\s*std140[^)]*\)\s*uniform\s+buf\s*\{(.*?)\}\s*;', re.S)
_SAMPLER_BINDING_RE = re.compile(r'layout\s*\(\s*binding\s*=\s*\d+\s*\)\s*uniform\s+')
_LOCATION_RE = re.compile(r'layout\s*\(\s*location\s*=\s*\d+\s*\)\s*(?=in\b|out\b)')


def _translate_fragment(source: str) -> str:
    if _VERSION_RE.search(source):
        source = _VERSION_RE.sub('#version 330', source, count=1)
    else:
        source = '#version 330\n' + source

    def _expand(match: re.Match) -> str:
        body = re.sub(r'//[^\n]*', '', match.group(1))
        return '\n'.join('uniform ' + part.strip() + ';' for part in body.split(';') if part.strip())

    source = _BUF_BLOCK_RE.sub(_expand, source)
    source = _SAMPLER_BINDING_RE.sub('uniform ', source)
    return _LOCATION_RE.sub('', source)


def _file_stamp(path: str):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _shader_aa_samples() -> int:
    env_val = os.environ.get('PIRACHEST_SHADER_AA')
    if env_val is not None:
        try:
            n = int(env_val)
        except (TypeError, ValueError):
            n = 0
        return n if n in (2, 4, 8) else 0
    theme_aa = theme_shader_aa(active_preset_id())
    if theme_aa in (2, 4, 8):
        return theme_aa
    try:
        n = int(getattr(settings, 'shader_aa', 0))
    except Exception:
        n = 0
    return n if n in (2, 4, 8) else 0


def _max_shader_aa_samples() -> int:
    if os.environ.get('PIRACHEST_SHADER_AA') is not None:
        return _shader_aa_samples()
    samples = [_shader_aa_samples()]
    try:
        for preset_id in all_preset_ids():
            meta = preset_meta(preset_id)
            if meta is None or meta.background_type != 'shader':
                continue
            aa = theme_shader_aa(preset_id)
            if aa in (2, 4, 8):
                samples.append(aa)
    except Exception:
        logger.exception('Could not scan themes for shader AA')
    return max(samples)


def _gl_surface_wanted() -> bool:
    try:
        for pid in all_preset_ids():
            meta = preset_meta(pid)
            if meta is not None and meta.background_type == 'shader':
                return True
    except Exception:
        logger.exception('Could not scan themes for shader backgrounds')
    try:
        path = (settings.background_image_path or '') if settings.background_image_enabled else ''
        return os.path.splitext(path)[1].lower() in ('.gif', '.mp4', '.webm', '.mov', '.mkv', '.avi')
    except Exception:
        return False


def _report_bg_mode(mode: str, detail: str = '') -> None:
    logger.warning('[PiraChest] Background renderer: %s%s', mode, f' ({detail})' if detail else '')


class _Program:

    __slots__ = ('program', 'gl', '_locations')

    def __init__(self, program: QOpenGLShaderProgram, gl) -> None:
        self.program = program
        self.gl = gl
        self._locations: dict[str, int] = {}

    def bind(self) -> None:
        self.program.bind()

    def release(self) -> None:
        self.program.release()

    def delete_later(self) -> None:
        self.program.deleteLater()

    def _location(self, name: str) -> int:
        try:
            return self._locations[name]
        except KeyError:
            location = self.program.uniformLocation(name)
            self._locations[name] = location
            return location

    def set(self, name: str, value) -> None:
        location = self._location(name)
        if location < 0:
            return
        if isinstance(value, QMatrix4x4):
            self.program.setUniformValue(location, value)
        elif isinstance(value, QColor):
            self.gl.glUniform4f(location, value.redF(), value.greenF(), value.blueF(), value.alphaF())
        elif isinstance(value, QPointF):
            self.gl.glUniform2f(location, value.x(), value.y())
        elif isinstance(value, bool):
            self.gl.glUniform1i(location, int(value))
        elif isinstance(value, int):
            self.gl.glUniform1i(location, value)
        else:
            self.gl.glUniform1f(location, float(value))

    def has(self, name: str) -> bool:
        return self._location(name) >= 0

    def f1(self, name: str, value: float) -> None:
        location = self._location(name)
        if location >= 0:
            self.gl.glUniform1f(location, value)

    def f2(self, name: str, x: float, y: float) -> None:
        location = self._location(name)
        if location >= 0:
            self.gl.glUniform2f(location, x, y)

    def f4(self, name: str, r: float, g: float, b: float, a: float) -> None:
        location = self._location(name)
        if location >= 0:
            self.gl.glUniform4f(location, r, g, b, a)


_STD_SAMPLERS = ('source', 'src', 'iChannel0', 'tex', 'image', 'uTexture')
_MOUSE_UNIFORMS = ('mousePosition', 'mouseVelocity', 'clickPosition', 'clickTime', 'movementSpeed')

if sys.platform == 'win32':
    from ctypes import wintypes as _wintypes
    try:
        _user32 = ctypes.WinDLL('user32')
        _TIMERPROC = ctypes.WINFUNCTYPE(None, _wintypes.HWND, _wintypes.UINT, ctypes.c_size_t, _wintypes.DWORD)
        _SetTimer = _user32.SetTimer
        _SetTimer.argtypes = [_wintypes.HWND, ctypes.c_size_t, _wintypes.UINT, _TIMERPROC]
        _SetTimer.restype = ctypes.c_size_t
        _KillTimer = _user32.KillTimer
        _KillTimer.argtypes = [_wintypes.HWND, ctypes.c_size_t]
        _KillTimer.restype = _wintypes.BOOL
    except (AttributeError, OSError):
        _TIMERPROC = _SetTimer = _KillTimer = None
else:
    _TIMERPROC = _SetTimer = _KillTimer = None


class _ModalFramePump:

    _TIMER_ID = 0x5043
    _RETIRE_AFTER = 45

    def __init__(self, owner) -> None:
        self._owner = weakref.ref(owner)
        self._hwnd = 0
        self._healthy = 0
        self._proc = _TIMERPROC(self._on_timer) if _TIMERPROC is not None else None

    @property
    def available(self) -> bool:
        return self._proc is not None and _SetTimer is not None

    def kick(self) -> None:
        self._healthy = 0
        if not self.available:
            return
        owner = self._owner()
        if owner is None or not _qt_is_valid(owner):
            return
        try:
            hwnd = int(owner.window().winId())
        except Exception:
            return
        if not hwnd or hwnd == self._hwnd:
            return
        self.stop()
        if _SetTimer(hwnd, self._TIMER_ID, 10, self._proc):
            self._hwnd = hwnd

    def stop(self) -> None:
        hwnd, self._hwnd = self._hwnd, 0
        if hwnd and _KillTimer is not None:
            _KillTimer(hwnd, self._TIMER_ID)

    def _on_timer(self, _hwnd, _msg, _timer_id, _tick) -> None:
        try:
            owner = self._owner()
            if owner is None or not _qt_is_valid(owner):
                self.stop()
            elif owner.drive_if_starved():
                self._healthy = 0
            else:
                self._healthy += 1
                if self._healthy >= self._RETIRE_AFTER:
                    self.stop()
        except Exception:
            logger.exception('modal frame pump failed')
            self.stop()


class _GLBackground(QOpenGLWidget):

    def __init__(self, parent=None, *, alpha: bool = True, samples: int | None = None) -> None:
        super().__init__(parent)
        aa = _shader_aa_samples() if samples is None else samples
        # Shared alpha buffers and multisampling are not always available on
        # Mesa/GLX; the opaque path avoids an unmatchable FBConfig and still
        # composites fine.
        if sys.platform.startswith('linux'):
            alpha, aa = False, 0
        self.setFormat(gl_surface_format(alpha=alpha, samples=aa))
        self._samples = aa
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._gl = None
        self._vao = None
        self._vbo = None

    def _init_gl(self) -> bool:
        if self._gl is not None:
            return True
        profile = QOpenGLVersionProfile()
        fmt = self.format()
        profile.setVersion(fmt.majorVersion(), fmt.minorVersion())
        profile.setProfile(fmt.profile())
        try:
            functions = QOpenGLVersionFunctionsFactory.get(profile, self.context())
            if functions is None:
                return False
            with suppress(Exception):
                functions.initializeOpenGLFunctions()
            if self._samples:
                functions.glEnable(_GL_MULTISAMPLE)

            quad = struct.pack(
                '<16f',
                -1.0, -1.0, 0.0, 0.0,
                1.0, -1.0, 1.0, 0.0,
                -1.0, 1.0, 0.0, 1.0,
                1.0, 1.0, 1.0, 1.0,
            )
            vao = QOpenGLVertexArrayObject()
            if not vao.create():
                return False
            vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            if not vbo.create():
                vao.destroy()
                return False
            vbo.bind()
            vbo.allocate(quad, len(quad))

            setup = QOpenGLShaderProgram()
            if not setup.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, _VERTEX_SHADER):
                vbo.destroy()
                vao.destroy()
                return False
            vao.bind()
            vbo.bind()
            setup.enableAttributeArray(0)
            setup.setAttributeBuffer(0, _GL_FLOAT, 0, 2, 16)
            setup.enableAttributeArray(1)
            setup.setAttributeBuffer(1, _GL_FLOAT, 8, 2, 16)
            vao.release()
            vbo.release()
        except Exception:
            logger.exception('OpenGL initialisation failed')
            return False
        self._gl = functions
        self._vao = vao
        self._vbo = vbo
        return True

    def _build_program(self, fragment_source: str):
        program = QOpenGLShaderProgram()
        if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, _VERTEX_SHADER):
            return None, program.log()
        if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fragment_source):
            return None, program.log()
        program.bindAttributeLocation('qt_Vertex', 0)
        program.bindAttributeLocation('qt_UV', 1)
        if not program.link():
            return None, program.log()
        return _Program(program, self._gl), ''

    def _draw_quad(self, program: _Program, matrix: QMatrix4x4, *,
                   texture: int = 0, flip: bool = False, opacity: float = 1.0) -> None:
        gl = self._gl
        program.bind()
        program.set('qt_Matrix', matrix)
        program.set('flipV', 1.0 if flip else 0.0)
        program.set('qt_Opacity', float(opacity))
        if texture:
            gl.glActiveTexture(_GL_TEXTURE0)
            gl.glBindTexture(_GL_TEXTURE_2D, texture)
            program.set('src', 0)
        gl.glDisable(_GL_BLEND)
        self._vao.bind()
        gl.glDrawArrays(_GL_TRIANGLE_STRIP, 0, 4)
        self._vao.release()
        program.release()

    def _cover_matrix(self, media_w: int, media_h: int) -> QMatrix4x4:
        w = max(1, self.width())
        h = max(1, self.height())
        scale = max(w / max(1, media_w), h / max(1, media_h))
        draw_w = media_w * scale
        draw_h = media_h * scale
        dx = (w - draw_w) / 2.0
        dy = (h - draw_h) / 2.0
        matrix = QMatrix4x4()
        matrix.translate(2.0 * (dx + draw_w / 2.0) / w - 1.0, 1.0 - 2.0 * (dy + draw_h / 2.0) / h)
        matrix.scale(draw_w / w, draw_h / h)
        return matrix


class ShaderBackgroundWidget(_GLBackground):

    errorOccurred = Signal(str)

    def __init__(self, parent=None, *, samples: int | None = None) -> None:
        super().__init__(parent, samples=samples)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._base_color = QColor('#101010')
        self._transparent_window = False
        self._active = True
        self._target_fps = 0.0
        self._failed = False
        self._pending_frag = None
        self._frag_path = None
        self._program = None
        self._image_program = None
        self._frag_stamp = None
        self._samplers = ()
        self._uses_mouse = True
        self._identity = QMatrix4x4()
        self._pump = None
        self._scale = 1.0
        self._scale_fbo = None
        self._scale_program = None
        self._last_paint_t = self._last_tick_t = time.monotonic()

        self._time = 0.0
        self._delta = 0.0
        self._tilt_angle = 0.0
        self._tilt_velocity = 0.0
        self._mouse_pos = QPointF(0.0, 0.0)
        self._mouse_velocity = QPointF(0.0, 0.0)
        self._click_pos = QPointF(0.0, 0.0)
        self._click_time = -1000.0
        self._window_pos = QPoint(0, 0)
        self._window_velocity = QPointF(0.0, 0.0)
        self._accent_color = QColor('#00b7c3')
        self._page_index = 0.0

        self._image_path = None
        self._image_tex = None
        self._image_tex_path = None

        self._mouse_timer = QElapsedTimer()
        self._mouse_timer.start()
        self._last_mouse_pos = None
        self._move_timer = QElapsedTimer()
        self._move_timer.start()
        self._last_window_pos = None
        self._clock = QElapsedTimer()
        self._clock.start()

        self._anim = QTimer(self)
        self._anim.setTimerType(Qt.TimerType.CoarseTimer)
        self._anim.timeout.connect(self._tick)
        self._active_interval = 16
        self._idle_interval = 16
        self._last_input = time.monotonic()
        self._restart_anim()

    @property
    def uses_mouse(self) -> bool:
        return self._uses_mouse

    def sync_samples(self, samples: int | None = None) -> bool:
        want = _max_shader_aa_samples() if samples is None else samples
        if want <= self._samples or self._gl is not None:
            return True
        fmt = self.format()
        fmt.setSamples(want)
        self.setFormat(fmt)
        self._samples = want
        return True

    def set_shader(self, frag_path: str) -> bool:
        if self.is_active_shader(frag_path):
            return True
        self._pending_frag = frag_path
        self._failed = False
        self.update()
        return True

    def is_active_shader(self, frag_path: str) -> bool:
        return (self._frag_path == frag_path and self._program is not None
                and self._frag_stamp == _file_stamp(frag_path))

    def clear(self) -> None:
        if self._program is not None:
            self._program.delete_later()
        self._program = None
        self._frag_path = None
        self._frag_stamp = None
        self._pending_frag = None
        self._failed = False
        self._samplers = ()
        self._uses_mouse = True
        self._release_scale_fbo()
        self._release_image()
        self._image_path = None
        self.update()

    def set_accent_color(self, color) -> None:
        color = QColor(color)
        if color == self._accent_color:
            return
        self._accent_color = color
        self.update()

    def set_base_color(self, color) -> None:
        try:
            color = QColor(color)
        except Exception:
            return
        if color == self._base_color:
            return
        self._base_color = color
        self.update()

    def set_transparent_window(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._transparent_window:
            return
        self._transparent_window = enabled
        self.update()

    def set_image(self, image_path: str | None) -> None:
        if image_path == self._image_path:
            return
        self._image_path = image_path
        if image_path is None:
            self._release_image()
        self.update()

    def _release_scale_fbo(self) -> None:
        if self._scale_fbo is not None and self.context() is not None:
            self.makeCurrent()
            self._scale_fbo = None
            self.doneCurrent()

    def _bind_scaled_target(self):
        if self._scale >= 1.0 or self._transparent_window:
            return None
        if self._scale_program is None:
            self._scale_program, log = self._build_program(_BLIT_FRAG)
            if self._scale_program is None:
                logger.warning('Shader scaling disabled: %s', log)
                self._scale = 1.0
                return None
        dpr = self.devicePixelRatioF()
        full = (max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr)))
        size = QSize(max(1, round(full[0] * self._scale)), max(1, round(full[1] * self._scale)))
        gl = self._gl
        if self._scale_fbo is None or self._scale_fbo.size() != size:
            self._scale_fbo = QOpenGLFramebufferObject(size)
            if not self._scale_fbo.isValid():
                self._scale_fbo = None
                self._scale = 1.0
                gl.glBindFramebuffer(_GL_FRAMEBUFFER, int(self.defaultFramebufferObject()))
                return None
            gl.glBindTexture(_GL_TEXTURE_2D, self._scale_fbo.texture())
            gl.glTexParameteri(_GL_TEXTURE_2D, _GL_TEXTURE_MIN_FILTER, _GL_LINEAR)
            gl.glTexParameteri(_GL_TEXTURE_2D, _GL_TEXTURE_MAG_FILTER, _GL_LINEAR)
        self._scale_fbo.bind()
        gl.glViewport(0, 0, size.width(), size.height())
        return full

    def _present_scaled(self, full) -> None:
        gl = self._gl
        gl.glBindFramebuffer(_GL_FRAMEBUFFER, int(self.defaultFramebufferObject()))
        gl.glViewport(0, 0, *full)
        self._draw_quad(self._scale_program, self._identity, texture=self._scale_fbo.texture())

    def _release_image(self) -> None:
        if self._image_tex is not None and self.context() is not None:
            self.makeCurrent()
            self._image_tex.destroy()
            self.doneCurrent()
        self._image_tex = None
        self._image_tex_path = None

    def set_fps(self, fps: float) -> None:
        fps = max(0.0, float(fps))
        if fps == self._target_fps:
            return
        self._target_fps = fps
        self._restart_anim()

    def _wake(self) -> None:
        self._last_input = time.monotonic()
        if self._anim.interval() != self._active_interval:
            self._clock.restart()
            self._anim.setInterval(self._active_interval)

    def set_page_index(self, index: int) -> None:
        self._page_index = float(index)

    def set_active(self, active: bool) -> None:
        active = bool(active)
        if active == self._active:
            return
        self._active = active
        self._restart_anim()
        self.update()

    def report_mouse_move(self, pos: QPointF) -> None:
        now = self._mouse_timer.restart()
        dt = max(now / 1000.0, 1.0 / 240.0)
        last = self._last_mouse_pos
        self._last_mouse_pos = QPointF(pos)
        self._wake()
        if last is None:
            return
        self._mouse_velocity = QPointF((pos.x() - last.x()) / dt, (pos.y() - last.y()) / dt)
        self._mouse_pos = QPointF(pos)

    def report_mouse_click(self, pos: QPointF) -> None:
        self._click_pos = QPointF(pos)
        self._click_time = self._time
        self._wake()

    def report_window_moved(self, pos: QPoint) -> None:
        self._wake()
        elapsed_ms = self._move_timer.restart()
        dt = max(elapsed_ms / 1000.0, 1.0 / 240.0)
        last = self._last_window_pos
        self._last_window_pos = QPoint(pos)
        if last is None:
            self._window_pos = QPoint(pos)
            return
        if dt > 0.2:
            return
        raw_vx = (pos.x() - last.x()) / dt
        raw_vy = (pos.y() - last.y()) / dt
        blend = 0.35
        vx = self._window_velocity.x() + (raw_vx - self._window_velocity.x()) * blend
        vy = self._window_velocity.y() + (raw_vy - self._window_velocity.y()) * blend
        self._window_pos = QPoint(pos)
        self._window_velocity = QPointF(max(-2500.0, min(2500.0, vx)), max(-2500.0, min(2500.0, vy)))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._restart_anim()
        self.update()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._anim.stop()
        if self._pump is not None:
            self._pump.stop()

    def note_native_loop(self, drive: bool = True) -> None:
        if _TIMERPROC is not None:
            if self._pump is None:
                self._pump = _ModalFramePump(self)
            self._pump.kick()
        if drive:
            self.drive_if_starved()

    def drive_if_starved(self) -> bool:
        if not (self._active and self._program is not None and not self._failed and self.isVisible()):
            return False
        now = time.monotonic()
        stall = max(0.04, self._anim.interval() / 1000.0 * 2.5)
        if now - self._last_paint_t < stall:
            return False
        if now - self._last_tick_t >= stall:
            self._advance(driven=True)
        self.update()
        QApplication.sendPostedEvents(self.window(), int(QEvent.Type.UpdateRequest))
        return True

    def _restart_anim(self) -> None:
        base = self._target_fps if self._target_fps > 0 else 60.0
        self._active_interval = max(1, round(1000.0 / base))
        self._idle_interval = max(self._active_interval, round(1000.0 / min(base, 30.0)))
        idle = time.monotonic() - self._last_input > 1.0
        self._anim.setInterval(self._idle_interval if idle else self._active_interval)
        if self._active and self.isVisible():
            self._clock.restart()
            self._last_paint_t = self._last_tick_t = time.monotonic()
            self._anim.start()
        else:
            self._anim.stop()

    def _tick(self) -> None:
        if self._anim.interval() != self._idle_interval and time.monotonic() - self._last_input > 1.0:
            self._clock.restart()
            self._anim.setInterval(self._idle_interval)
        self._advance()
        self.update()

    def _advance(self, driven: bool = False) -> None:
        elapsed = self._clock.restart() / 1000.0
        dt = elapsed if (driven or self._target_fps <= 0) else self._anim.interval() / 1000.0
        self._last_tick_t = time.monotonic()
        self._time += dt
        self._delta = max(0.0, min(0.25, dt))

        velocity = self._window_velocity
        if velocity.x() != 0.0 or velocity.y() != 0.0:
            decay = math.pow(0.25, self._delta)
            nx, ny = velocity.x() * decay, velocity.y() * decay
            nx = 0.0 if abs(nx) < 1.0 else nx
            ny = 0.0 if abs(ny) < 1.0 else ny
            self._window_velocity = QPointF(nx, ny)
        velocity = self._mouse_velocity
        if velocity.x() != 0.0 or velocity.y() != 0.0:
            decay = math.pow(0.02, self._delta)
            nx, ny = velocity.x() * decay, velocity.y() * decay
            nx = 0.0 if abs(nx) < 0.01 else nx
            ny = 0.0 if abs(ny) < 0.01 else ny
            self._mouse_velocity = QPointF(nx, ny)

        target = max(-0.6, min(0.6, self._window_velocity.x() * 0.0009))
        accel = (target - self._tilt_angle) * 18.0 - self._tilt_velocity * 6.0
        self._tilt_velocity += accel * self._delta
        self._tilt_angle += self._tilt_velocity * self._delta

    def initializeGL(self) -> None:
        if not self._init_gl():
            self._fail(tr('bg.err.opengl'))
            return
        self._gl.glClearColor(0.0, 0.0, 0.0, 1.0)
        self._gl.glClear(_GL_COLOR_BUFFER_BIT)

    def paintGL(self) -> None:
        if self._gl is None:
            return
        self._last_paint_t = time.monotonic()
        if self._pending_frag is not None and not self._failed:
            self._compile_pending()
        if self._image_path is not None and self._image_tex_path != self._image_path:
            self._load_image_texture()

        gl = self._gl
        full = self._bind_scaled_target() if self._program is not None and not self._failed else None
        base = self._base_color
        if self._transparent_window:
            gl.glClearColor(0.0, 0.0, 0.0, 0.0)
        else:
            gl.glClearColor(base.redF(), base.greenF(), base.blueF(), 1.0)
        gl.glClear(_GL_COLOR_BUFFER_BIT)

        if self._image_tex is not None:
            matrix = self._cover_matrix(self._image_tex.width(), self._image_tex.height())
            self._draw_quad(self._image_program, matrix, texture=self._image_tex.textureId(), flip=True)

        if self._program is None or self._failed:
            return

        program = self._program
        program.bind()
        program.set('qt_Matrix', self._identity)
        program.f1('qt_Opacity', 1.0)
        program.f1('flipV', 1.0)
        if self._image_tex is not None:
            gl.glActiveTexture(_GL_TEXTURE0)
            gl.glBindTexture(_GL_TEXTURE_2D, self._image_tex.textureId())
            for name in self._samplers:
                program.set(name, 0)
        f1, f2 = program.f1, program.f2
        wv, mv, mp, cp, wp = self._window_velocity, self._mouse_velocity, self._mouse_pos, self._click_pos, self._window_pos
        acc = self._accent_color
        f1('time', self._time)
        f1('deltaTime', self._delta)
        f2('resolution', float(max(1, self.width())), float(max(1, self.height())))
        f2('mousePosition', mp.x(), mp.y())
        f2('mouseVelocity', mv.x(), mv.y())
        f2('clickPosition', cp.x(), cp.y())
        f1('clickTime', self._click_time)
        f2('windowPosition', float(wp.x()), float(wp.y()))
        f2('windowVelocity', wv.x(), wv.y())
        f1('windowMovement', math.hypot(wv.x(), wv.y()))
        f1('movementSpeed', math.hypot(mv.x(), mv.y()))
        f1('pageIndex', self._page_index)
        f1('tiltAngle', self._tilt_angle)
        f1('tiltVelocity', self._tilt_velocity)
        program.f4('accentColor', acc.redF(), acc.greenF(), acc.blueF(), acc.alphaF())
        gl.glEnable(_GL_BLEND)
        gl.glBlendFunc(_GL_SRC_ALPHA, _GL_ONE_MINUS_SRC_ALPHA)
        self._vao.bind()
        gl.glDrawArrays(_GL_TRIANGLE_STRIP, 0, 4)
        self._vao.release()
        program.release()
        gl.glDisable(_GL_BLEND)
        if full is not None:
            self._present_scaled(full)

    def _compile_pending(self) -> None:
        path = self._pending_frag
        self._pending_frag = None
        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                source = _translate_fragment(f.read())
        except OSError as exc:
            self._fail(tr('bg.err.shader_missing', path=path, error=exc))
            return
        program, log = self._build_program(source)
        if program is None:
            self._fail(tr('bg.err.shader_compile', log=(log or tr('bg.err.unknown_compile')).strip()))
            return
        if self._program is not None:
            self._program.delete_later()
        self._program = program
        self._frag_path = path
        self._frag_stamp = _file_stamp(path)
        self._scale = theme_shader_scale(active_preset_id())
        self._uses_mouse = any(program.has(n) for n in _MOUSE_UNIFORMS)
        self._samplers = tuple(n for n in _STD_SAMPLERS if program.has(n))

    def _fail(self, message: str) -> None:
        if self._failed:
            return
        self._failed = True
        self._frag_path = None
        self._frag_stamp = None
        logger.warning('Shader background disabled: %s', message)
        QTimer.singleShot(0, self, lambda: self.errorOccurred.emit(message))

    def _load_image_texture(self) -> None:
        image = QImage(self._image_path)
        if image.isNull():
            self._image_path = None
            self._image_tex_path = None
            return
        if self._image_program is None:
            self._image_program, _ = self._build_program(_BLIT_FRAG)
        if self._image_tex is not None:
            self._image_tex.destroy()
        self._image_tex = QOpenGLTexture(image, QOpenGLTexture.MipMapGeneration.DontGenerateMipMaps)
        self._image_tex.setMinificationFilter(QOpenGLTexture.Filter.Linear)
        self._image_tex.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
        self._image_tex.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
        self._image_tex_path = self._image_path


def _flatten_on_black(image: QImage) -> QImage:
    if not image.hasAlphaChannel():
        return image
    flat = QImage(image.size(), QImage.Format.Format_RGB32)
    flat.fill(Qt.GlobalColor.black)
    painter = QPainter(flat)
    painter.drawImage(0, 0, image)
    painter.end()
    return flat


class MediaBackgroundWidget(_GLBackground):

    failed = Signal(str)

    SIGMA_PER_RADIUS = 0.468

    def __init__(self, parent=None) -> None:
        super().__init__(parent, alpha=False)
        self._kind = ''
        self._blur = 0
        self._darken = 0
        self._media_active = True
        self._failed = False
        self._player = None
        self._sink = None
        self._movie = None
        self._frame_image = None
        self._frame_tex = None
        self._vid_fbo = None
        self._attached = False
        self._tick_pending = False
        self._last_paint = 0.0
        self._fbo_a = None
        self._fbo_b = None
        self._fbo_size = None
        self._blur_program = None
        self._blit_program = None
        self._solid_program = None

    def start(self, kind: str, path: str, blur: int, darken: int) -> None:
        self._failed = False
        self._stop_media()
        self._kind = kind
        self._blur = int(blur)
        self._darken = int(darken)
        if kind == 'video':
            self._ensure_player()
            self._player.load(path)
            self._sync_media_active()
        elif kind == 'gif':
            movie = QMovie(path, parent=self)
            if not movie.isValid():
                self._fail(tr('bg.err.gif'))
                return
            self._movie = movie
            movie.frameChanged.connect(self._on_movie_frame)
            self._sync_media_active()
        self.update()

    def set_params(self, blur: int, darken: int) -> None:
        self._blur = int(blur)
        self._darken = int(darken)
        self.update()

    def set_active(self, active: bool) -> None:
        self._media_active = bool(active)
        self._sync_media_active()

    def stop(self) -> None:
        self._stop_media()
        self._kind = ''
        self._frame_image = None
        self.update()

    def _ensure_player(self) -> None:
        if self._player is not None:
            return
        from src.core.playback import MpvPlayer
        player = MpvPlayer(self, video=True)
        player._set_prop('aid', 'no')
        player._set_prop('hr-seek', 'no')
        player._set_prop('cache', 'no')
        player._set_prop('demuxer-max-bytes', '4MiB')
        player._set_prop('demuxer-max-back-bytes', '0')
        player._set_prop('vd-lavc-skiploopfilter', 'all')
        player._set_prop('vd-lavc-fast', 'yes')
        player._set_prop('vd-lavc-threads', '2')
        player._set_prop('sws-fast', 'yes')
        player._set_prop('scale', 'bilinear')
        player._set_prop('dscale', 'bilinear')
        player.set_loop(True)
        self._player = player

    _VIDEO_FPS_CAP = 24

    def mpv_update(self) -> None:
        wait = 1000.0 / self._VIDEO_FPS_CAP - (time.monotonic() - self._last_paint) * 1000.0
        if wait <= 1.0:
            self.update()
        elif not self._tick_pending:
            self._tick_pending = True
            QTimer.singleShot(int(wait), self._kick)

    def _kick(self) -> None:
        self._tick_pending = False
        self.update()

    def _paint_video(self, player) -> None:
        if self._blur_program is None or self._failed:
            return
        if not self._attached:
            from src.core.playback.mpv import gl_get_proc_address
            if not player.attach_render(self, gl_get_proc_address) or player.software:
                self._fail(tr('bg.err.mpv'))
                return
            self._attached = True
            player._rf_flip.value = 0
        vw, vh = player.video_size()
        if vw <= 0 or vh <= 0:
            return
        dpr = self.devicePixelRatioF()
        fw = max(1, int(round(self.width() * dpr)))
        fh = max(1, int(round(self.height() * dpr)))
        cap = 480 if self._blur > 0 else min(1280, max(fw, fh))
        k = min(1.0, cap / max(vw, vh))
        rw, rh = max(2, int(vw * k)), max(2, int(vh * k))
        fbo = self._vid_fbo
        if fbo is None or fbo.width() != rw or fbo.height() != rh:
            fbo = self._vid_fbo = QOpenGLFramebufferObject(rw, rh)
        if not fbo.isValid() or not player.render_frame(fbo.handle(), rw, rh):
            return
        self._last_paint = time.monotonic()
        gl = self._gl
        gl.glBindFramebuffer(_GL_FRAMEBUFFER, int(self.defaultFramebufferObject()))
        gl.glViewport(0, 0, fw, fh)
        gl.glDisable(_GL_BLEND)
        self._compose(fbo.texture(), rw, rh)

    def _sync_media_active(self) -> None:
        running = self._media_active
        if self._player is not None:
            timer = getattr(self, '_frame_timer', None)
            if running and self._kind == 'video':
                self._player.play()
                if timer is not None:
                    timer.start()
            else:
                self._player.pause()
                if timer is not None:
                    timer.stop()
        if self._movie is not None and self._kind == 'gif':
            if running:
                if self._movie.state() == QMovie.MovieState.NotRunning:
                    self._movie.start()
                else:
                    self._movie.setPaused(False)
            elif self._movie.state() == QMovie.MovieState.Running:
                self._movie.setPaused(True)

    def _stop_media(self) -> None:
        if self._player is not None:
            self._player.stop()
            timer = getattr(self, '_frame_timer', None)
            if timer is not None:
                timer.stop()
        if self._movie is not None:
            self._movie.stop()
            with suppress(RuntimeError, TypeError):
                self._movie.frameChanged.disconnect(self._on_movie_frame)
            self._movie.deleteLater()
            self._movie = None

    def _poll_frame(self) -> None:
        player = self._player
        if player is None:
            return
        image = player.grab_image()
        if image is not None and not image.isNull():
            self._frame_image = image
            self.update()

    def _on_movie_frame(self, _index: int) -> None:
        movie = self._movie
        if movie is None:
            return
        pixmap = movie.currentPixmap()
        if not pixmap.isNull():
            self._frame_image = pixmap.toImage()
            self.update()

    def _fail(self, message: str) -> None:
        if self._failed:
            return
        self._failed = True
        summary = message.strip().splitlines()[0][:120] if message.strip() else 'unknown error'
        logger.warning('Media background disabled, using CPU path: %s', summary)
        _report_bg_mode('CPU (OpenGL failed)', summary)
        QTimer.singleShot(0, self, lambda: self.failed.emit(message))

    def initializeGL(self) -> None:
        if not self._init_gl():
            self._fail(tr('bg.err.opengl'))
            return
        self._gl.glClearColor(0.0, 0.0, 0.0, 1.0)
        self._gl.glClear(_GL_COLOR_BUFFER_BIT)
        self._blur_program, log = self._build_program(_MEDIA_BLUR_FRAG)
        if self._blur_program is None:
            self._fail(tr('bg.err.blur_compile', log=log))
            return
        self._blit_program, log = self._build_program(_BLIT_FRAG)
        if self._blit_program is None:
            self._fail(tr('bg.err.blit_compile', log=log))
            return
        self._solid_program, log = self._build_program(_SOLID_FRAG)
        if self._solid_program is None:
            self._fail(tr('bg.err.overlay_compile', log=log))
            return
        aa = _shader_aa_samples()
        _report_bg_mode('OpenGL', f'media, AA={str(aa) + "x" if aa else "off"}')

    def paintGL(self) -> None:
        gl = self._gl
        if gl is None:
            return
        gl.glClearColor(0.0, 0.0, 0.0, 1.0)
        gl.glClear(_GL_COLOR_BUFFER_BIT)

        if self._kind == 'video' and self._player is not None:
            self._paint_video(self._player)
            return
        image = self._frame_image
        if image is None or self._blur_program is None or self._failed:
            return
        self._sync_frame_texture(image)
        if self._frame_tex is None:
            return
        self._compose(self._frame_tex.textureId(), image.width(), image.height())

    def _compose(self, tex: int, mw: int, mh: int) -> None:
        gl = self._gl
        w = max(1, self.width())
        h = max(1, self.height())
        cover = max(w / max(1, mw), h / max(1, mh))
        sigma = self._blur * self.SIGMA_PER_RADIUS * cover
        cover_matrix = self._cover_matrix(mw, mh)
        full_matrix = QMatrix4x4()

        if self._blur > 0 and sigma >= 0.05 and self._ensure_fbos():
            dpr = self.devicePixelRatioF()
            fw = max(1, int(round(w * dpr)))
            fh = max(1, int(round(h * dpr)))
            bw, bh = self._fbo_size
            gl.glViewport(0, 0, bw, bh)
            self._fbo_a.bind()
            self._draw_quad(self._blit_program, cover_matrix, texture=tex, flip=True)
            self._fbo_b.bind()
            sg = sigma * dpr / _BLUR_DOWN
            self._blur_pass(self._fbo_a.texture(), (1.0 / bw, 0.0), sg, full_matrix)
            gl.glBindFramebuffer(_GL_FRAMEBUFFER, int(self.defaultFramebufferObject()))
            gl.glViewport(0, 0, fw, fh)
            self._blur_pass(self._fbo_b.texture(), (0.0, 1.0 / bh), sg, full_matrix)
        else:
            self._draw_quad(self._blit_program, cover_matrix, texture=tex, flip=True)

        if self._darken > 0 and self._solid_program is not None:
            self._solid_program.bind()
            self._solid_program.set('qt_Matrix', full_matrix)
            self._solid_program.set('color', QColor(0, 0, 0, int(round(255 * min(100, self._darken) / 100.0))))
            gl.glEnable(_GL_BLEND)
            gl.glBlendFunc(_GL_ONE, _GL_ONE_MINUS_SRC_ALPHA)
            self._vao.bind()
            gl.glDrawArrays(_GL_TRIANGLE_STRIP, 0, 4)
            self._vao.release()
            self._solid_program.release()
            gl.glDisable(_GL_BLEND)

    def _blur_pass(self, texture: int, direction, sigma: float, matrix: QMatrix4x4) -> None:
        program = self._blur_program
        gl = self._gl
        program.bind()
        program.set('qt_Matrix', matrix)
        program.set('flipV', 0.0)
        program.set('qt_Opacity', 1.0)
        program.set('direction', QPointF(*direction))
        program.set('sigma', float(sigma))
        gl.glActiveTexture(_GL_TEXTURE0)
        gl.glBindTexture(_GL_TEXTURE_2D, texture)
        program.set('src', 0)
        gl.glDisable(_GL_BLEND)
        self._vao.bind()
        gl.glDrawArrays(_GL_TRIANGLE_STRIP, 0, 4)
        self._vao.release()
        program.release()

    def _sync_frame_texture(self, image: QImage) -> None:
        texture = self._frame_tex
        w, h = image.width(), image.height()
        if texture is not None and (texture.width() != w or texture.height() != h):
            texture.destroy()
            texture = None
        rgba = image.convertToFormat(QImage.Format.Format_RGBA8888_Premultiplied).mirrored(False, True)
        pixels = bytes(rgba.constBits())
        if texture is not None:
            try:
                texture.setData(QOpenGLTexture.PixelFormat.RGBA, QOpenGLTexture.PixelType.UInt8, pixels)
                return
            except Exception:
                texture.destroy()
        texture = QOpenGLTexture(QOpenGLTexture.Target.Target2D)
        texture.setFormat(QOpenGLTexture.TextureFormat.RGBA8_UNorm)
        texture.setSize(w, h)
        texture.setMipLevels(1)
        texture.allocateStorage(QOpenGLTexture.PixelFormat.RGBA, QOpenGLTexture.PixelType.UInt8)
        texture.setMinificationFilter(QOpenGLTexture.Filter.Linear)
        texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
        texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
        texture.setData(QOpenGLTexture.PixelFormat.RGBA, QOpenGLTexture.PixelType.UInt8, pixels)
        self._frame_tex = texture

    def _ensure_fbos(self) -> bool:
        dpr = self.devicePixelRatioF()
        size = (max(1, int(self.width() * dpr) // _BLUR_DOWN), max(1, int(self.height() * dpr) // _BLUR_DOWN))
        if self._fbo_a is not None and self._fbo_size == size and self._fbo_a.isValid() and self._fbo_b.isValid():
            return True
        self._fbo_a = QOpenGLFramebufferObject(size[0], size[1])
        self._fbo_b = QOpenGLFramebufferObject(size[0], size[1])
        if not self._fbo_a.isValid() or not self._fbo_b.isValid():
            self._fail(tr('bg.err.fbo'))
            return False
        self._fbo_size = size
        return True


_ET = QEvent.Type
_ET_TOOLTIP, _ET_ENTER, _ET_LEAVE, _ET_PRESS, _ET_HIDE, _ET_DESTROY, _ET_DEACTIVATE = (
    _ET.ToolTip, _ET.Enter, _ET.Leave, _ET.MouseButtonPress, _ET.Hide, _ET.Destroy, _ET.ApplicationDeactivate)
_ET_KEY, _ET_FOCUS_IN, _ET_RESIZE, _ET_MOVE = _ET.KeyPress, _ET.FocusIn, _ET.Resize, _ET.MouseMove
_MAIN_FILTER_TYPES = frozenset({_ET_KEY, _ET_FOCUS_IN, _ET_RESIZE, _ET_MOVE, _ET_PRESS})
_CARD_NAV_KEYS = frozenset((
    Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
    Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space,
    Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_End,
    Qt.Key.Key_Tab, Qt.Key.Key_Backtab,
))

_KONAMI_CODE = (
    Qt.Key.Key_Up, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Down,
    Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Left, Qt.Key.Key_Right,
    Qt.Key.Key_B, Qt.Key.Key_A,
)
_KONAMI_URL = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'


class _ResizeWatcher(QObject):

    def __init__(self, target, callback) -> None:
        super().__init__(target)
        self._callback = callback
        self._queued = False
        target.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show) and not self._queued:
            self._queued = True
            QTimer.singleShot(0, self._fire)
        return False

    def _fire(self) -> None:
        self._queued = False
        self._callback()


class _NavGhost(QWidget):

    def __init__(self, pixmap, parent) -> None:
        super().__init__(parent)
        self._pixmap = pixmap
        self.setFixedSize(pixmap.deviceIndependentSize().toSize())
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._pixmap)


class _AdminShield(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('adminShield')
        self.setFixedSize(26, 16)

    def paintEvent(self, _event) -> None:
        try:
            color = QColor(themeColor())
        except Exception:
            color = QColor('#00b7c3')
        x, y, w, h = 8.0, 1.0, 12.0, 14.0
        shield = QPainterPath()
        shield.moveTo(x + w / 2, y)
        shield.lineTo(x + w, y + h * 0.18)
        shield.lineTo(x + w, y + h * 0.52)
        shield.cubicTo(x + w, y + h * 0.78, x + w * 0.72, y + h * 0.92, x + w / 2, y + h)
        shield.cubicTo(x + w * 0.28, y + h * 0.92, x, y + h * 0.78, x, y + h * 0.52)
        shield.lineTo(x, y + h * 0.18)
        shield.closeSubpath()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillPath(shield, color)
        pen = QPen(QColor('#ffffff') if color.lightness() < 160 else QColor('#1b1b1b'), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        tick = QPainterPath()
        tick.moveTo(x + w * 0.28, y + h * 0.50)
        tick.lineTo(x + w * 0.45, y + h * 0.66)
        tick.lineTo(x + w * 0.74, y + h * 0.34)
        painter.drawPath(tick)
        painter.end()


def _darken_alpha(percent: int) -> int:
    return max(0, min(255, int(255 * percent / 100)))


def _darken_pixmap(pixmap: QPixmap, darken_percent: int) -> QPixmap:
    if darken_percent <= 0:
        return pixmap
    result = QPixmap(pixmap.size())
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.drawPixmap(0, 0, pixmap)
    painter.fillRect(result.rect(), QColor(0, 0, 0, _darken_alpha(darken_percent)))
    painter.end()
    return result


class _BlurRenderer:
    def __init__(self):
        self._scene = None
        self._item = None
        self._effect = None
        self._radius = None

    def _ensure(self, radius: int) -> None:
        if self._scene is None:
            self._scene = QGraphicsScene()
            self._scene.setBackgroundBrush(Qt.BrushStyle.NoBrush)
            self._item = QGraphicsPixmapItem()
            self._effect = QGraphicsBlurEffect()
            self._effect.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
            self._item.setGraphicsEffect(self._effect)
            self._scene.addItem(self._item)
        if self._radius != radius:
            self._effect.setBlurRadius(radius)
            self._radius = radius

    def render(self, pixmap: QPixmap, radius: int, darken_percent: int) -> QPixmap:
        source = pixmap
        side = max(pixmap.width(), pixmap.height())
        cap = 480 if radius >= 12 else 720
        if side > cap:
            k = cap / side
            source = pixmap.scaled(max(1, round(pixmap.width() * k)), max(1, round(pixmap.height() * k)),
                                   Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            radius = max(1, round(radius * k))
        self._ensure(radius)
        self._item.setPixmap(source)
        size = source.size()
        out = QPixmap(size)
        out.fill(Qt.GlobalColor.transparent)
        painter = QPainter(out)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        self._scene.render(painter, target=QRectF(out.rect()), source=QRectF(source.rect()))
        if darken_percent > 0:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.fillRect(out.rect(), QColor(0, 0, 0, _darken_alpha(darken_percent)))
        painter.end()
        return out


_blur_renderer: _BlurRenderer | None = None


def _process_background_pixmap(pixmap: QPixmap, blur_radius: int, darken_percent: int) -> QPixmap:
    global _blur_renderer
    if blur_radius > 0:
        if _blur_renderer is None:
            _blur_renderer = _BlurRenderer()
        return _blur_renderer.render(pixmap, blur_radius, darken_percent)
    return _darken_pixmap(pixmap, darken_percent)


_GUI_DIR = Path(__file__).resolve().parent
_FONT_DIR = _GUI_DIR / 'lang' / 'fonts'
_FIGTREE_FILENAMES = ('Inter.ttf',)


def _load_bundled_figtree_fonts() -> bool:
    files = [p for p in (os.path.join(_FONT_DIR, name) for name in _FIGTREE_FILENAMES) if os.path.isfile(p)]
    return any([QFontDatabase.addApplicationFont(p) != -1 for p in files])


_FLUENT_UPLIFT_APPLIED = False


def _apply_checkbox_contrast() -> None:
    from PySide6.QtWidgets import QCheckBox, QStyle, QStyleOptionButton
    from qfluentwidgets.components.widgets.check_box import CheckBox as _FluentCheckBox, CheckBoxIcon
    from src.core.theme import text_on

    def paintEvent(self, e):
        QCheckBox.paintEvent(self, e)
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing)
        opt = QStyleOptionButton()
        opt.initFrom(self)
        rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, opt, self)
        background = self._backgroundColor()
        painter.setPen(self._borderColor())
        painter.setBrush(background)
        painter.drawRoundedRect(rect, 4.5, 4.5)
        state = self.checkState()
        if state != Qt.CheckState.Unchecked:
            icon = CheckBoxIcon.ACCEPT if state == Qt.CheckState.Checked else CheckBoxIcon.PARTIAL_ACCEPT
            if self.isEnabled():
                icon.render(painter, rect, fill=QColor(text_on(background)).name())
            else:
                painter.setOpacity(0.8)
                icon.render(painter, rect)
        painter.end()

    _FluentCheckBox.paintEvent = paintEvent


def _event_x(e, *accessors: str) -> float:
    for name in accessors:
        fn = getattr(e, name, None)
        if callable(fn):
            with suppress(Exception):
                return float(fn().x())
    return 0.0


def _apply_switch_uplift() -> None:
    from qfluentwidgets.common.style_sheet import ThemeColor, isDarkTheme
    from qfluentwidgets.components.widgets.switch_button import Indicator, SwitchButton
    from src.core.theme import text_on

    def patch(owner, name):
        def install(fn):
            setattr(owner, name, fn)
            return fn
        return install

    Indicator.normalKnobSize, Indicator.hoverKnobSize = 12, 14
    Indicator.pressedKnobWidth, Indicator.pressedKnobHeight = 17, 14
    Indicator.knobSlotWidth, Indicator.trackLeft = 20, 1
    Indicator.offSliderX, Indicator.onSliderX, Indicator.dragThreshold = 5, 25, 2
    Indicator.controlFastDuration, Indicator.controlFasterDuration = 167, 83
    Indicator.stateEvents = (QEvent.Type.EnabledChange, QEvent.Type.MouseButtonPress,
                             QEvent.Type.Enter, QEvent.Type.Leave)

    _orig_indicator_init = Indicator.__init__

    @patch(Indicator, '__init__')
    def _indicator_init(self, parent):
        _orig_indicator_init(self, parent)
        self._sliderX = Indicator.offSliderX
        self._knobWidth = self._knobHeight = Indicator.normalKnobSize
        self._checkedProgress = 0
        self._isDragging, self._pressX, self._pressSliderX = False, None, Indicator.offSliderX
        curve = Indicator._fastOutSlowInCurve()
        self.slideAni = QPropertyAnimation(self, b'sliderX', self)
        self.checkedAni, self.knobWidthAni, self.knobHeightAni = (QVariantAnimation(self) for _ in range(3))
        self.checkedAni.valueChanged.connect(self.setCheckedProgress)
        self.knobWidthAni.valueChanged.connect(self.setKnobWidth)
        self.knobHeightAni.valueChanged.connect(self.setKnobHeight)
        for ani, duration, easing in [
            (self.slideAni, Indicator.controlFastDuration, curve),
            (self.checkedAni, Indicator.controlFasterDuration, QEasingCurve.Linear),
            (self.knobWidthAni, Indicator.controlFasterDuration, curve),
            (self.knobHeightAni, Indicator.controlFasterDuration, curve),
        ]:
            ani.setDuration(duration)
            ani.setEasingCurve(easing)

    @patch(Indicator, '_fastOutSlowInCurve')
    @staticmethod
    def _fastOutSlowInCurve():
        curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
        curve.addCubicBezierSegment(QPointF(0, 0), QPointF(0, 1), QPointF(1, 1))
        return curve

    @patch(Indicator, 'event')
    def _indicator_event(self, e: QEvent):
        result = super(Indicator, self).event(e)
        if e.type() in Indicator.stateEvents:
            self._updateKnobSize()
        return result

    @patch(Indicator, 'mousePressEvent')
    def _indicator_press(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._startDrag(_event_x(e, 'position', 'pos'))
        super(Indicator, self).mousePressEvent(e)

    @patch(Indicator, 'mouseMoveEvent')
    def _indicator_move(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton and self._moveDrag(_event_x(e, 'position', 'pos')):
            e.accept()
            return
        super(Indicator, self).mouseMoveEvent(e)

    @patch(Indicator, 'mouseReleaseEvent')
    def _indicator_release(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._endDrag():
            self.checkedChanged.emit(self.isChecked())
            e.accept()
            return
        super(Indicator, self).mouseReleaseEvent(e)
        self._updateKnobSize()
        self.checkedChanged.emit(self.isChecked())

    @patch(Indicator, '_toggleSlider')
    def _toggleSlider(self):
        self._startAnimation(self.slideAni, Indicator.onSliderX if self.isChecked() else Indicator.offSliderX, self.sliderX)
        self._startAnimation(self.checkedAni, 1 if self.isChecked() else 0, self.checkedProgress)

    @patch(Indicator, '_startDrag')
    def _startDrag(self, x, updateDown=False):
        self._isDragging, self._pressX, self._pressSliderX = False, x, self.sliderX
        if updateDown:
            self.setDown(True)

    @patch(Indicator, '_moveDrag')
    def _moveDrag(self, x):
        if self._pressX is None or not self.isEnabled():
            return False
        dx = x - self._pressX
        if not self._isDragging:
            if abs(dx) < Indicator.dragThreshold:
                return False
            self._isDragging = True
            self.slideAni.stop()
            self.checkedAni.stop()
        self.setSliderX(self._pressSliderX + dx)
        self.setCheckedProgress((self.sliderX - Indicator.offSliderX) / Indicator.knobSlotWidth)
        return True

    @patch(Indicator, '_endDrag')
    def _endDrag(self):
        isDragging = self._isDragging
        self._pressX = None
        self._isDragging = False
        if not isDragging:
            return False
        self.setDown(False)
        if self.sliderX <= 15 if self.isChecked() else self.sliderX >= 15:
            self.toggle()
        else:
            self._toggleSlider()
        return True

    @patch(Indicator, 'setDown')
    def _setDown(self, isDown: bool):
        self.isPressed = isDown
        super(Indicator, self).setDown(isDown)
        self._updateKnobSize()

    @patch(Indicator, 'setHover')
    def _setHover(self, isHover: bool):
        self.isHover = isHover
        self._updateKnobSize()

    @patch(Indicator, '_drawCircle')
    def _drawCircle(self, painter):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._sliderColor())
        painter.drawEllipse(self._knobRect())

    @patch(Indicator, '_knobRect')
    def _knobRect(self):
        w = self.knobWidth
        h = self.knobHeight
        y = (self.height() - h) / 2
        if self.isPressed and self.isEnabled():
            progress = self._progress()
            x = Indicator.trackLeft + 3 + (Indicator.knobSlotWidth * 2 - w - 6) * progress
        else:
            idle = not (self._isDragging or self.slideAni.state() == QAbstractAnimation.State.Running)
            sx = (Indicator.onSliderX if self.isChecked() else Indicator.offSliderX) if idle else self.sliderX
            x = sx + (Indicator.normalKnobSize - w) / 2
        return QRectF(x, y, w, h)

    @patch(Indicator, '_updateKnobSize')
    def _updateKnobSize(self):
        if not self.isEnabled():
            size = (Indicator.normalKnobSize, Indicator.normalKnobSize)
        elif self.isPressed:
            size = (Indicator.pressedKnobWidth, Indicator.pressedKnobHeight)
        elif self.isHover:
            size = (Indicator.hoverKnobSize, Indicator.hoverKnobSize)
        else:
            size = (Indicator.normalKnobSize, Indicator.normalKnobSize)
        self._startKnobAnimation(*size)

    @patch(Indicator, '_startKnobAnimation')
    def _startKnobAnimation(self, width, height):
        if self.knobWidth == width and self.knobHeight == height:
            return
        self._startAnimation(self.knobWidthAni, width, self.knobWidth)
        self._startAnimation(self.knobHeightAni, height, self.knobHeight)

    @patch(Indicator, '_startAnimation')
    @staticmethod
    def _startAnimation(ani: QPropertyAnimation, endValue, startValue):
        ani.stop()
        if not animations_enabled():
            if not isinstance(ani, QPropertyAnimation):
                ani.valueChanged.emit(endValue)  # no target object: drive the connected setter
                return
            target = ani.targetObject()
            if target is not None:
                name = ani.propertyName()
                if not isinstance(name, str):
                    name = bytes(name).decode()
                target.setProperty(name, endValue)
            return
        ani.setStartValue(startValue)
        ani.setEndValue(endValue)
        ani.start()

    @patch(Indicator, '_backgroundColor')
    def _backgroundColor(self):
        return self._transitionColor(self._offBackgroundColor, self._onBackgroundColor)

    @patch(Indicator, '_onBackgroundColor')
    def _onBackgroundColor(self, isDark: bool):
        if not self.isEnabled():
            return QColor(255, 255, 255, 41) if isDark else QColor(0, 0, 0, 56)
        return ThemeColor.PRIMARY.color()

    @patch(Indicator, '_offBackgroundColor')
    def _offBackgroundColor(self, isDark: bool):
        if not self.isEnabled():
            return QColor(0, 0, 0, 0)
        if self.isPressed:
            return _switch_ink(24)
        elif self.isHover:
            return _switch_ink(14)
        return QColor(0, 0, 0, 0)

    @patch(Indicator, '_borderColor')
    def _borderColor(self):
        return self._transitionColor(self._offBorderColor, self._onBorderColor)

    @patch(Indicator, '_onBorderColor')
    def _onBorderColor(self, isDark: bool):
        if self.isEnabled():
            return self._onBackgroundColor(isDark)
        return QColor(0, 0, 0, 0)

    @patch(Indicator, '_offBorderColor')
    def _offBorderColor(self, isDark: bool):
        return _switch_ink(153 if self.isEnabled() else 41)

    @patch(Indicator, '_sliderColor')
    def _sliderColor(self):
        return self._transitionColor(self._offSliderColor, self._onSliderColor)

    @patch(Indicator, '_onSliderColor')
    def _onSliderColor(self, isDark: bool):
        if self.isEnabled():
            return QColor(text_on(ThemeColor.PRIMARY.color()))
        return _switch_ink(77)

    @patch(Indicator, '_offSliderColor')
    def _offSliderColor(self, isDark: bool):
        return _switch_ink(201 if self.isEnabled() else 96)

    @patch(Indicator, '_transitionColor')
    def _transitionColor(self, offColor, onColor):
        return self._mixColor(offColor(isDarkTheme()), onColor(isDarkTheme()), self._progress())

    @patch(Indicator, '_progress')
    def _progress(self):
        if self._isDragging or self.checkedAni.state() == QAbstractAnimation.State.Running:
            return self.checkedProgress
        return float(self.isChecked())

    @patch(Indicator, '_mixColor')
    @staticmethod
    def _mixColor(start: QColor, end: QColor, progress: float):
        progress = max(0, min(1, progress))
        return QColor(
            round(start.red() + (end.red() - start.red()) * progress),
            round(start.green() + (end.green() - start.green()) * progress),
            round(start.blue() + (end.blue() - start.blue()) * progress),
            round(start.alpha() + (end.alpha() - start.alpha()) * progress)
        )

    @patch(Indicator, 'setSliderX')
    def setSliderX(self, x):
        self._sliderX = max(Indicator.offSliderX, min(Indicator.onSliderX, x))
        self.update()

    @patch(Indicator, 'getKnobWidth')
    def getKnobWidth(self):
        return self._knobWidth

    @patch(Indicator, 'setKnobWidth')
    def setKnobWidth(self, width):
        self._knobWidth = width
        self.update()

    @patch(Indicator, 'getKnobHeight')
    def getKnobHeight(self):
        return self._knobHeight

    @patch(Indicator, 'setKnobHeight')
    def setKnobHeight(self, height):
        self._knobHeight = height
        self.update()

    @patch(Indicator, 'getCheckedProgress')
    def getCheckedProgress(self):
        return self._checkedProgress

    @patch(Indicator, 'setCheckedProgress')
    def setCheckedProgress(self, progress):
        if progress is None:
            return
        self._checkedProgress = max(0, min(1, progress))
        self.update()

    Indicator.knobWidth = Property(float, getKnobWidth, setKnobWidth)
    Indicator.knobHeight = Property(float, getKnobHeight, setKnobHeight)
    Indicator.checkedProgress = Property(float, getCheckedProgress, setCheckedProgress)

    Indicator.sliderX = Property(float, Indicator.getSliderX, setSliderX)

    _orig_init_widget = SwitchButton._SwitchButton__initWidget

    @patch(SwitchButton, '_SwitchButton__initWidget')
    def _initWidget(self):
        _orig_init_widget(self)
        with suppress(Exception):
            self.label.installEventFilter(self)

    def _indicator_x(indicator, e):
        if hasattr(e, 'globalPosition'):
            return indicator.mapFromGlobal(e.globalPosition().toPoint()).x()
        return _event_x(e, 'globalPosition', 'globalPos')

    @patch(SwitchButton, 'eventFilter')
    def _sb_event_filter(self, obj, e: QEvent):
        if obj in (self, self.label) and self.isEnabled():
            et, left, indicator = e.type(), Qt.MouseButton.LeftButton, self.indicator
            if et == _ET_PRESS and e.button() == left:
                indicator._startDrag(_indicator_x(indicator, e), True)
            elif et == _ET_MOVE and e.buttons() & left and indicator._moveDrag(_indicator_x(indicator, e)):
                return True
            elif et == _ET.MouseButtonRelease and e.button() == left:
                if not indicator._endDrag():
                    indicator.setDown(False)
                    indicator.toggle()
                return True
            elif et == _ET_ENTER:
                indicator.setHover(True)
            elif et == _ET_LEAVE:
                indicator.setHover(False)
        return super(SwitchButton, self).eventFilter(obj, e)


_PIVOT_MOTION_PATCHED = False


def _apply_pivot_motion_patch() -> None:
    global _PIVOT_MOTION_PATCHED
    if _PIVOT_MOTION_PATCHED:
        return
    original = Pivot.setCurrentItem

    def setCurrentItem(self, routeKey):
        if animations_enabled():
            return original(self, routeKey)
        if routeKey not in self.items or routeKey == self.currentRouteKey():
            return
        self._currentRouteKey = routeKey
        self.slideAni.stop()
        for k, item in self.items.items():
            item.setSelected(k == routeKey)
        self.slideAni.setValue(self.currentIndicatorGeometry())
        self.currentItemChanged.emit(routeKey)
        self.update()

    Pivot.setCurrentItem = setCurrentItem
    _PIVOT_MOTION_PATCHED = True


_SCROLL_MOTION_PATCHED = False


def _apply_scroll_motion_patch() -> None:
    global _SCROLL_MOTION_PATCHED
    if _SCROLL_MOTION_PATCHED:
        return
    from qfluentwidgets.common.smooth_scroll import SmoothScroll
    from qfluentwidgets.components.widgets.scroll_bar import SmoothScrollBar

    original_set_value = SmoothScrollBar.setValue
    original_wheel = SmoothScroll.wheelEvent

    def setValue(self, value, useAni=True):
        return original_set_value(self, value, useAni and animations_enabled())

    def wheelEvent(self, e):
        if not animations_enabled():
            return QAbstractScrollArea.wheelEvent(self.widget, e)
        return original_wheel(self, e)

    SmoothScrollBar.setValue = setValue
    SmoothScroll.wheelEvent = wheelEvent
    _SCROLL_MOTION_PATCHED = True


def apply_fluent_uplifts() -> None:
    global _FLUENT_UPLIFT_APPLIED
    if _FLUENT_UPLIFT_APPLIED:
        return
    try:
        _apply_pivot_motion_patch()
    except Exception:
        logger.exception('Fluent uplift failed: pivot-motion')
    try:
        _apply_scroll_motion_patch()
    except Exception:
        logger.exception('Fluent uplift failed: scroll-motion')
    if os.environ.get('PIRACHEST_NO_FLUENT_UPLIFT') == '1':
        return
    try:
        _apply_switch_uplift()
    except Exception:
        logger.exception('Fluent uplift failed: switch-button')
    try:
        _apply_checkbox_contrast()
    except Exception:
        logger.exception('Fluent uplift failed: check-box')
    _FLUENT_UPLIFT_APPLIED = True
apply_fluent_uplifts()


def _gc_engine_call(method: str, value) -> None:
    with suppress(Exception):
        from src.core import worker
        getattr(worker.engine(), method)(value)


def _hold_gc(ms: int) -> None:
    _gc_engine_call('hold_gc', ms)


def _hold_gc_for(seconds: float) -> None:
    _gc_engine_call('hold_for', seconds)


def _quiesce_qt_tree(root: QWidget) -> None:
    try:
        if not _qt_is_valid(root):
            return
        for obj in (root, *root.findChildren(QObject)):
            if not _qt_is_valid(obj):
                continue
            if isinstance(obj, (QTimer, QAbstractAnimation)):
                obj.stop()
            attrs = getattr(obj, '__dict__', None)
            if not attrs:
                continue
            ani = attrs.get('ani')
            if isinstance(ani, QAbstractAnimation) and _qt_is_valid(ani):
                ani.stop()
                if hasattr(ani, 'setTargetObject'):
                    ani.setTargetObject(None)

                if ani.parent() is None:
                    ani.setParent(obj)
            attrs.pop('setVerticalScrollBarPolicy', None)
            attrs.pop('setHorizontalScrollBarPolicy', None)
    except Exception:
        logger.exception('Failed to quiesce page before deletion')


class _PageOpQueue:

    _q: collections.deque = collections.deque()
    _active = False
    _GAP_MS = 12

    @classmethod
    def post(cls, fn) -> None:
        cls._q.append(fn)
        if not cls._active:
            cls._active = True
            QTimer.singleShot(0, cls._run)

    @classmethod
    def _run(cls) -> None:
        if not cls._q:
            cls._active = False
            return
        try:
            cls._q.popleft()()
        except Exception:
            logger.exception('LazyPage operation failed')
        if cls._q:
            QTimer.singleShot(cls._GAP_MS, cls._run)
        else:
            cls._active = False


def _idle_call(ctx, delay, fn, tries=0):
    def go(n=tries):
        if _PageOpQueue._active and n < 20:
            QTimer.singleShot(250, ctx, lambda: go(n + 1))
        else:
            fn()
    QTimer.singleShot(delay, ctx, go)


class LazyPage(QWidget):
    __slots__ = (
        '_factory', '_keep_alive', '_shutdown', '_warm_up', '_on_ready',
        '_page', '_layout', '_generation', '_construct_pending', '_warmed_up',
        '_pending_calls',
    )

    def __init__(self, factory, *, keep_alive=False, shutdown=None, warm_up=None, on_ready=None, parent=None):
        super().__init__(parent)
        self._factory = factory
        self._keep_alive = keep_alive
        self._shutdown = shutdown
        self._warm_up = warm_up
        self._on_ready = on_ready
        self._page: QWidget | None = None
        self._generation = 0
        self._construct_pending = False
        self._warmed_up = False
        self._pending_calls: list[tuple[str, tuple, dict]] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._layout = layout

    @property
    def page(self) -> QWidget | None:
        return self._page

    def call_when_ready(self, method: str, *args, **kwargs) -> None:
        if self._page is not None:
            getattr(self._page, method)(*args, **kwargs)
            return
        self._pending_calls.append((method, args, kwargs))
        self._schedule_construction()

    def showEvent(self, event) -> None:
        if self._warm_up is not None and not self._warmed_up:
            self._warmed_up = True
            QTimer.singleShot(0, self._warm_up)
        self._schedule_construction()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        if not self._keep_alive:
            self._teardown()
        super().hideEvent(event)

    def _schedule_construction(self) -> None:
        if self._page is not None or self._construct_pending:
            return
        self._construct_pending = True
        generation = self._generation
        _PageOpQueue.post(lambda: self._construct(generation))

    def _construct(self, generation: int) -> None:
        if generation != self._generation:
            return
        self._construct_pending = False
        if not _qt_is_valid(self) or self._page is not None:
            return

        _hold_gc_for(3)
        page = self._factory()
        self._page = page
        self._layout.addWidget(page)
        try:
            if not getattr(self.window(), '_splash_active', False):
                fade_in(page)
        except Exception:
            logger.debug('Ignored exception', exc_info=True)
        if self._on_ready is not None:
            try:
                self._on_ready(page)
            except Exception:
                logger.exception('on_ready callback failed for %s', type(page).__name__)
        pending, self._pending_calls = self._pending_calls, []
        for method, args, kwargs in pending:
            try:
                getattr(page, method)(*args, **kwargs)
            except Exception:
                logger.exception('Deferred call to %s() failed after lazy page construction', method)

    def _teardown(self) -> None:
        self._generation += 1
        self._construct_pending = False
        if self._page is None:
            return
        page = self._page
        self._page = None
        self._pending_calls.clear()

        _hold_gc_for(3)
        page.hide()
        self._layout.removeWidget(page)
        _hold_gc(800)
        _PageOpQueue.post(lambda: self._finish_teardown(page))

    def _finish_teardown(self, page: QWidget) -> None:
        if not _qt_is_valid(page):
            return
        _hold_gc_for(3)
        self._run_shutdown(page)
        if _qt_is_valid(page):
            _quiesce_qt_tree(page)
            page.deleteLater()
        _hold_gc(800)

    def _run_shutdown(self, page: QWidget) -> None:
        if self._shutdown is not None:
            try:
                self._shutdown(page)
            except Exception:
                logger.exception('Shutdown callback failed for %s', type(page).__name__)

    def shutdown_now(self) -> None:
        if self._page is None:
            return
        page = self._page
        self._page = None
        self._generation += 1
        self._pending_calls.clear()
        self._run_shutdown(page)
        page.hide()
        self._layout.removeWidget(page)
        _quiesce_qt_tree(page)
        page.deleteLater()


def _shutdown_page(page: QWidget) -> None:
    page.shutdown()


def _shutdown_repacks_page(page: QWidget) -> None:
    from src.core import worker
    tabs = getattr(page, '_tabs', {}).values()
    for owner in (page, *tabs):
        try:
            worker.cancel_owner(owner)
        except Exception:
            logger.exception('Failed to cancel repacks tasks during page unload')
    for tab in tabs:
        try:
            tab.shutdown()
        except Exception:
            logger.exception('Failed to shut down repacks source tab during page unload')


class _GlobalToolTipFilter(QObject):
    _DELAY = 300
    _MAX_WIDTH = 320

    def __init__(self, app):
        super().__init__(app)
        self._widget = None
        self._tip = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._show)

    def eventFilter(self, obj, event) -> bool:
        et = event.type()
        if et == _ET_TOOLTIP:
            if not isinstance(obj, QWidget):
                return True
            self._widget = obj
            self._timer.stop()
            found = self._resolve() is not None or bool(obj.toolTip())
            self._show()
            return found
        if et == _ET_ENTER:
            self._arm(obj)
        elif et == _ET_PRESS or et == _ET_DEACTIVATE:
            self._dismiss()
        elif obj is self._widget and (et == _ET_LEAVE or et == _ET_HIDE or et == _ET_DESTROY):
            self._dismiss()
        return False

    def _arm(self, obj) -> None:
        if not isinstance(obj, QWidget):
            return
        self._widget = obj
        self._timer.start(self._DELAY)

    def _dismiss(self) -> None:
        self._timer.stop()
        self._widget = None
        if self._tip is not None:
            try:
                self._tip.hide()
            except RuntimeError:
                self._tip = None

    @staticmethod
    def _item_tip(view, pos):
        try:
            index = view.indexAt(pos)
            if index is None or not index.isValid():
                return '', None
            text = index.data(Qt.ItemDataRole.ToolTipRole) or ''
            return str(text), (view.visualRect(index) if text else None)
        except Exception:
            return '', None

    @staticmethod
    def _menu_tip(menu):
        try:
            action = menu.actionAt(menu.mapFromGlobal(QCursor.pos()))
            return (action.toolTip() if action is not None else '') or ''
        except Exception:
            return ''

    def _resolve(self):
        widget = self._widget
        if widget is None:
            return None
        pos = QCursor.pos()
        while widget is not None:
            if not widget.isEnabled():
                break
            if isinstance(widget, QAbstractItemView):
                view_pos = widget.viewport().mapFromGlobal(pos) \
                    if isinstance(widget, QAbstractScrollArea) else widget.mapFromGlobal(pos)
                text, rect = self._item_tip(widget, view_pos)
                if text:
                    return text, widget, rect
            text = widget.toolTip()
            if text:
                return text, widget, None
            if isinstance(widget, QMenu):
                text = self._menu_tip(widget)
                if text:
                    return text, widget, None
            widget = widget.parentWidget()
        return None

    def _ensure_tip(self, window, text):
        from qfluentwidgets.components.widgets.tool_tip import ItemViewToolTip
        tip = self._tip
        if tip is not None:
            with suppress(RuntimeError):
                if tip.parent() is window:
                    if tip.text() != text:
                        tip.setText(text)
                    return tip
                tip.hide()
                tip.deleteLater()
            self._tip = None
        tip = ItemViewToolTip(text, window)
        tip.label.setWordWrap(True)
        tip.label.setMaximumWidth(self._MAX_WIDTH)
        tip.adjustSize()
        tip.setDuration(-1)
        if host.LINUX:
            tip.setWindowFlags(Qt.WindowType.Widget)
            tip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._tip = tip
        return tip

    def _place_linux(self, tip, anchor, rect) -> None:
        try:
            window = tip.parentWidget()
            if window is None:
                return
            origin = window.mapToGlobal(QPoint(0, 0))
            if rect is None:
                base = anchor.mapToGlobal(QPoint(0, 0))
                x = base.x() - origin.x() + (anchor.width() - tip.width()) // 2
                y = base.y() - origin.y() - tip.height() - 2
                if y < 4:
                    y = base.y() - origin.y() + anchor.height() + 2
            else:
                viewport = anchor.viewport() if isinstance(anchor, QAbstractScrollArea) else anchor
                base = viewport.mapToGlobal(rect.topLeft())
                x = base.x() - origin.x()
                y = base.y() - origin.y() - tip.height() + 10
            x = max(4, min(x, window.width() - tip.width() - 4))
            y = max(4, min(y, window.height() - tip.height() - 4))
            tip.move(x, y)
            tip.raise_()
        except Exception:
            logger.debug('Could not position Linux tooltip', exc_info=True)

    def show_at_cursor(self, text: str, widget: QWidget) -> None:
        if not text or not _qt_is_valid(widget):
            self._dismiss()
            return
        window = widget.window()
        if window is None:
            return
        self._timer.stop()
        self._widget = widget
        tip = self._ensure_tip(window, text)
        if host.LINUX:
            origin = window.mapToGlobal(QPoint(0, 0))
            cursor = QCursor.pos() + QPoint(10, 14)
            x = max(4, min(cursor.x() - origin.x(), window.width() - tip.width() - 4))
            y = max(4, min(cursor.y() - origin.y(), window.height() - tip.height() - 4))
            tip.move(x, y)
            tip.raise_()
        else:
            tip.move(QCursor.pos() + QPoint(10, 14))
        tip.show()

    def _show(self) -> None:
        widget = self._widget
        if widget is None:
            return
        if QApplication.activePopupWidget() is not None:
            self._dismiss()
            return
        try:
            if not _qt_is_valid(widget) or not widget.isVisible():
                self._dismiss()
                return
            resolved = self._resolve()
        except Exception:
            logger.exception('Failed to resolve tooltip text')
            self._dismiss()
            return
        if not resolved:
            self._dismiss()
            return
        text, anchor, rect = resolved
        try:
            from qfluentwidgets.components.widgets.tool_tip import ItemViewToolTipType
            window = anchor.window()
            if window is None:
                return
            tip = self._ensure_tip(window, text)
            if host.LINUX:
                self._place_linux(tip, anchor, rect)
            elif rect is None:
                ToolTip.adjustPos(tip, anchor, ToolTipPosition.TOP)
            else:
                tip_type = ItemViewToolTipType.TABLE if isinstance(anchor, QTableView) else ItemViewToolTipType.LIST
                tip.adjustPos(anchor, rect, tip_type)
            if tip.isVisible() and tip.text() == text:
                return
            tip.show()
        except Exception:
            logger.exception('Failed to show fluent tooltip')
            self._tip = None


_global_tool_tip: _GlobalToolTipFilter | None = None


def install_global_tool_tip(app) -> None:
    global _global_tool_tip
    if _global_tool_tip is not None:
        return
    # qfluentwidgets' per-widget filters would draw a second tooltip over ours
    from qfluentwidgets import ToolTipFilter
    ToolTipFilter.showToolTip = lambda self: None
    _global_tool_tip = _GlobalToolTipFilter(app)
    app.installEventFilter(_global_tool_tip)


def show_global_tooltip(text: str, widget: QWidget) -> None:
    if _global_tool_tip is not None:
        _global_tool_tip.show_at_cursor(text, widget)


def hide_global_tooltip() -> None:
    if _global_tool_tip is not None:
        _global_tool_tip._dismiss()


class VPNDisclaimerDialog(MessageBoxBase):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.widget.setMinimumWidth(480)
        head = QHBoxLayout()
        head.setSpacing(10)
        icon = IconWidget(FluentIcon.INFO, self.widget)
        icon.setFixedSize(22, 22)
        head.addWidget(icon)
        head.addWidget(SubtitleLabel(tr('disclaimer.title'), self.widget), 1)
        self.viewLayout.addLayout(head)
        self.viewLayout.setSpacing(10)
        for key in ('disclaimer.safety', 'disclaimer.legal'):
            label = BodyLabel(tr(key), self.widget)
            label.setWordWrap(True)
            self.viewLayout.addWidget(label)
        etiquette = StrongBodyLabel(tr('disclaimer.etiquette'), self.widget)
        etiquette.setWordWrap(True)
        self.viewLayout.addWidget(etiquette)
        self._chk_never_show = CheckBox(tr('disclaimer.never_show'), self.widget)
        self.viewLayout.addWidget(self._chk_never_show)
        self.yesButton.setText(tr('disclaimer.confirm'))
        self.cancelButton.hide()

    def never_show_again(self) -> bool:
        return self._chk_never_show.isChecked()


class _LanCallRelay(QObject):
    requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.requested.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def _run(self, fn) -> None:
        try:
            fn()
        except Exception:
            logger.exception('Phone link callback failed')


class PhoneLinkDialog(MessageBoxBase):
    def __init__(self, parent=None, bridge=None):
        super().__init__(parent)
        self._bridge = bridge
        self.widget.setMinimumWidth(520)
        head = QHBoxLayout()
        head.setSpacing(10)
        icon = IconWidget(FluentIcon.CONNECT, self.widget)
        icon.setFixedSize(22, 22)
        head.addWidget(icon)
        head.addWidget(SubtitleLabel(tr_or('phone_link.title', 'Phone link'), self.widget), 1)
        self.viewLayout.addLayout(head)
        try:
            from src.gui.pages.settings_page import _PhoneLinkQr
            self._qr = _PhoneLinkQr(self.widget)
        except Exception:
            self._qr = None
        if self._qr is not None:
            self.viewLayout.addWidget(self._qr, 0, Qt.AlignmentFlag.AlignHCenter)
            qr_hint = BodyLabel(tr_or('phone_link.qr_help', 'Scan with PiraChest on Android'), self.widget)
            self.viewLayout.addWidget(qr_hint, 0, Qt.AlignmentFlag.AlignHCenter)
        self._status_label = BodyLabel(self.widget)
        self._status_label.setWordWrap(True)
        self.viewLayout.addWidget(self._status_label)
        self._address_label = StrongBodyLabel(self.widget)
        self._address_label.setWordWrap(True)
        self._address_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.viewLayout.addWidget(self._address_label)
        self._code_label = StrongBodyLabel(self.widget)
        self._code_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        code_font = self._code_label.font()
        code_font.setPointSize(max(code_font.pointSize() + 8, 18))
        code_font.setBold(True)
        self._code_label.setFont(code_font)
        self.viewLayout.addWidget(self._code_label)
        row = QHBoxLayout()
        row.setSpacing(10)
        self._new_code_btn = PushButton(FluentIcon.SYNC, tr_or('phone_link.new_code', 'New code'), self.widget)
        self._new_code_btn.clicked.connect(self._rotate_code)
        row.addWidget(self._new_code_btn)
        self._copy_btn = PushButton(FluentIcon.COPY, tr_or('phone_link.copy', 'Copy link'), self.widget)
        self._copy_btn.clicked.connect(self._copy_link)
        row.addWidget(self._copy_btn)
        self._reset_btn = PushButton(FluentIcon.DELETE, tr_or('phone_link.reset_devices', 'Forget all phones'), self.widget)
        self._reset_btn.clicked.connect(self._forget_all)
        row.addWidget(self._reset_btn)
        row.addStretch(1)
        self.viewLayout.addLayout(row)
        self._steps_label = CaptionLabel(
            tr_or('phone_link.step_pc', 'On this PC: Settings → Integrations → Phone link (this window).') + '\n'
            + tr_or('phone_link.step_phone', 'On your phone: Settings → Integrations → Desktop link → Scan QR code or Scan local network.'),
            self.widget)
        self._steps_label.setWordWrap(True)
        self.viewLayout.addWidget(self._steps_label)
        self._devices_label = BodyLabel(self.widget)
        self._devices_label.setWordWrap(True)
        self.viewLayout.addWidget(self._devices_label)
        self._payload = ''
        self._addresses_text = ''
        self._seen_pairs = self._pair_count()
        self._seen_devices = len(self._devices())
        self.yesButton.setText(tr_or('phone_link.close', 'Close'))
        self.cancelButton.hide()
        self._refresh()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._auto_refresh)
        self._timer.start(2000)

    def _devices(self):
        try:
            return self._bridge.state.list_devices() if self._bridge is not None else []
        except Exception:
            return []

    def _pair_count(self) -> int:
        try:
            return int(self._bridge.state.pairings) if self._bridge is not None else 0
        except Exception:
            return 0

    def _auto_refresh(self) -> None:
        if not self.isVisible():
            return
        pairs, devices = self._pair_count(), len(self._devices())
        if pairs != self._seen_pairs or devices != self._seen_devices:
            self._seen_pairs, self._seen_devices = pairs, devices
            self._refresh()
            self._status_label.setText(tr_or('phone_link.paired_done', 'Paired') + '!')
        else:
            self._refresh(keep_status=True)

    def _copy_link(self) -> None:
        if not getattr(self, '_payload', ''):
            return
        with suppress(Exception):
            QApplication.clipboard().setText(self._payload)
            self._status_label.setText(tr_or('phone_link.copied', 'Pairing link copied. Paste it on Android or scan the QR code.'))

    def _refresh(self, keep_status: bool = False) -> None:
        from src.core.lan_bridge import local_addresses
        bridge = self._bridge
        if bridge is None or not getattr(bridge, 'running', False):
            if getattr(self, '_qr', None) is not None:
                self._qr.set_payload('')
                self._qr.hide()
            self._status_label.setText(tr_or(
                'phone_link.offline',
                'Phone link is not running. The network port may already be in use by another app.'))
            self._address_label.setText('')
            self._code_label.setText('')
            self._devices_label.setText('')
            self._new_code_btn.setEnabled(False)
            self._reset_btn.setEnabled(False)
            return
        port = bridge.port
        code = bridge.state.current_code()
        ips = local_addresses()
        host = ips[0] if ips else '127.0.0.1'
        addresses = ' / '.join(f'{ip}:{port}' for ip in ips) if ips else f'<this computer>:{port}'
        if getattr(self, '_qr', None) is not None:
            self._qr.set_payload(f'pirachest://pair?host={host}&port={port}&code={code}' if ips else '')
            self._qr.setVisible(bool(ips))
        self._payload = f'pirachest://pair?host={host}&port={port}&code={code}' if ips else ''
        self._addresses_text = addresses
        if not keep_status:
            self._status_label.setText(tr_or(
                'phone_link.help',
                'On your phone or Android TV, open PiraChest → Settings → Integrations → Desktop link. Scan the QR code or the local network, or enter the address and pairing code below. Both devices must be on the same Wi-Fi.'))
        self._address_label.setText(f"{tr_or('phone_link.address', 'Address')}: {addresses}")
        self._code_label.setText(f"{tr_or('phone_link.code', 'Pairing code')}:  {code}")
        devices = self._devices()
        if devices:
            parts = []
            for d in devices:
                state = (tr_or('phone_link.online', 'online') if d.get('online')
                         else (tr_or('phone_link.offline_device', 'offline') if d.get('last_seen')
                               else tr_or('phone_link.never_seen', 'not connected yet')))
                parts.append(f"{d['name']} ({state})")
            self._devices_label.setText(f"{tr_or('phone_link.paired', 'Paired phones')}: " + ', '.join(parts))
        else:
            self._devices_label.setText(tr_or('phone_link.no_paired', 'No phones paired yet.'))
        self._new_code_btn.setEnabled(True)
        self._reset_btn.setEnabled(bool(devices))

    def _rotate_code(self) -> None:
        if self._bridge is not None:
            self._bridge.state.rotate_code()
        self._refresh()

    def _forget_all(self) -> None:
        if self._bridge is None:
            return
        with suppress(Exception):
            self._bridge.state.forget_all()
        self._refresh()


def _maybe_run_onboarding(parent: MainWindow) -> None:
    if not settings.onboarding_completed:
        _trim_working_set_now()
        try:
            run_onboarding(parent)
        except Exception:
            logger.exception('Onboarding failed')
        parent._sync_optional_pages()
        if parent.settings_page is not None and parent.settings_page._built:
            parent.settings_page._populate()
        _trim_idle_working_set(600)
    else:
        _trim_idle_working_set(1800)
    _idle_call(parent, 3500, parent._init_sailseek)
    QTimer.singleShot(2500, parent, parent._freeze_gc)
    _maybe_show_vpn_disclaimer(parent)
    _idle_call(parent, 15000, parent._check_update_on_startup)
    _idle_call(parent, 25000, parent._check_vyla_on_startup)


def _maybe_show_vpn_disclaimer(parent: MainWindow) -> None:
    if settings.hide_vpn_disclaimer:
        return
    dialog = VPNDisclaimerDialog(parent)
    dialog.exec()
    if dialog.never_show_again():
        settings.hide_vpn_disclaimer = True
        with suppress(Exception):
            save_settings(settings)


def _lazy_repacks(s):
    def build():
        from .pages.repacks_page import RepacksPage
        return RepacksPage(s.download_manager)
    return build


def _lazy_tbhb(s):
    def build():
        from .pages.tbhb_page import TBHBPage
        return TBHBPage(s.download_manager)
    return build


def _make_minerva_page(s):
    from .pages.minerva_page import MinervaPage
    return MinervaPage(s)


def _lazy_tv(download_manager):
    from .pages.tv_page import TV_page
    page = TV_page()
    page.set_download_manager(download_manager)
    return page


class _ToolSignals(QObject):
    progress = Signal(object, object, str)
    done = Signal(str)


def _fetch_tools(signals: _ToolSignals, cancelled: threading.Event) -> None:
    state = {'name': '', 'base': 0, 'last': 0}

    def emit(signal, *args) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:
            pass

    def progress(name: str, done: int, total: int) -> None:
        if cancelled.is_set():
            return
        if name != state['name']:
            state['base'] += state['last']
            state['name'] = name
        state['last'] = int(total or done)
        emit(signals.progress, state['base'] + int(done), state['base'] + state['last'], name)

    try:
        from src.core import net
        from src.core.yt import provider as yt_provider
        net.guard()
        yt_provider.download_yt_tools(progress, cancelled.is_set)
        if not cancelled.is_set():
            emit(signals.done, '')
    except Exception as exc:
        if not cancelled.is_set():
            logger.warning('First-run tool download failed: %s', exc)
            emit(signals.done, str(exc) or type(exc).__name__)


def _refresh_ytdlp() -> None:
    try:
        from src.core import net
        from src.core.yt import provider as yt_provider
        net.guard()
        yt_provider.update_ytdlp_if_stale(1)
    except Exception as exc:
        logger.debug('yt-dlp refresh skipped: %s', exc)


class _ThemedSplash(SplashScreen):

    def __init__(self, icon, parent=None, enableShadow: bool = True) -> None:
        super().__init__(icon, parent, enableShadow)
        self.titleBar.setStyleSheet('background: transparent;')
        self._concealed: set[QWidget] = set()

    def conceal_title_bar(self, title_bar: QWidget) -> None:
        keep = (title_bar.minBtn, title_bar.maxBtn, title_bar.closeBtn)
        pending = [title_bar]
        while pending:
            for child in pending.pop().findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
                if child in keep:
                    continue
                if any(child.isAncestorOf(button) for button in keep):
                    pending.append(child)
                elif not (child.isHidden() and child.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide)):
                    child.hide()
                    self._concealed.add(child)

    def restore_title_bar(self) -> None:
        for widget in self._concealed:
            with suppress(RuntimeError):
                widget.show()
        self._concealed.clear()

    def eventFilter(self, obj, event) -> bool:
        handled = super().eventFilter(obj, event)
        if obj is self.parent() and event.type() == QEvent.Type.ChildAdded and self.isVisible():
            title_bar = getattr(obj, 'titleBar', None)
            if title_bar is not None:
                title_bar.raise_()
        return handled

    def paintEvent(self, _event) -> None:
        try:
            bg = to_color(palette().get('page_bg'), '#121212')
        except Exception:
            bg = QColor(18, 18, 18)
        bg.setAlpha(255)
        p = QPainter(self)
        if active_preset_id() == 'XMB':
            p.fillRect(self.rect(), dialog_gradient(QRectF(self.rect())))
        else:
            p.fillRect(self.rect(), bg)
        p.end()


_DWMWA_TRANSITIONS_FORCEDISABLED = 3
_DWMWA_CLOAK = 13


def _set_dwm_flag(hwnd: int, attribute: int, enabled: bool) -> None:
    if sys.platform != 'win32':
        return
    with suppress(Exception):
        value = ctypes.c_int(int(enabled))
        ctypes.WinDLL('dwmapi').DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), ctypes.c_uint(attribute), ctypes.byref(value), ctypes.sizeof(value))


def _flush_dwm() -> None:
    if sys.platform != 'win32':
        return
    with suppress(Exception):
        ctypes.WinDLL('dwmapi').DwmFlush()


class _SplashFade(QWidget):

    finished = Signal()

    def __init__(self, splash: QWidget, duration: int = 90) -> None:
        super().__init__(splash.parentWidget())
        self._pixmap = splash.grab()
        self._opacity = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(splash.geometry())
        self.stackUnder(splash)
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(duration)
        self._animation.setStartValue(1.0)
        self._animation.setEndValue(0.0)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._set_opacity)
        self._animation.finished.connect(self._complete)

    def start(self) -> None:
        self.show()
        self._animation.start()

    def _set_opacity(self, value) -> None:
        self._opacity = float(value)
        self.update()

    def _complete(self) -> None:
        self.hide()
        self.deleteLater()
        self.finished.emit()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setOpacity(self._opacity)
        painter.drawPixmap(0, 0, self._pixmap)
        painter.end()


def _send_to_torrent_client(target):
    from .pages.repacks_page import send_to_external_torrent_client
    return send_to_external_torrent_client(target)


_KB_DECORATIVE = {'Indicator', 'Knob', 'Handle', 'Thumb', 'Dot', 'Tick'}


class _KeyboardFocusRing(QWidget):
    def __init__(self, host):
        super().__init__(host)
        self._host = host
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()

    def paintEvent(self, event):
        with suppress(Exception):
            try:
                color = QColor(themeColor())
            except Exception:
                color = QColor('#00b7c3')
            color.setAlpha(235)
            radius = 8.0
            try:
                radius = float(self._host.getBorderRadius())
            except Exception:
                radius = 8.0
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            fill = QColor(color)
            fill.setAlpha(34)
            radius = 8.0
            try:
                radius = float(self._host.getBorderRadius())
            except Exception:
                radius = 8.0
            path = QPainterPath()
            path.addRoundedRect(QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0), radius, radius)
            painter.fillPath(path, fill)
            pen = QPen(color, 2)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
            painter.end()
        super().paintEvent(event)


def _trim_idle_working_set(delay_ms: int = 900) -> None:
    if sys.platform != 'win32':
        return
    with suppress(Exception):
        QTimer.singleShot(int(delay_ms), _trim_working_set_now)


def _trim_working_set_now() -> None:
    if sys.platform != 'win32':
        return
    with suppress(Exception):
        psapi = ctypes.WinDLL('psapi')
        kernel32 = ctypes.WinDLL('kernel32')
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
        psapi.EmptyWorkingSet.restype = ctypes.c_int
        psapi.EmptyWorkingSet(kernel32.GetCurrentProcess())


@dataclass(frozen=True)
class _DonateCoin:
    key: str
    ticker: str
    name: str
    network: str
    address: str
    stablecoin: bool = False


_EVM_ADDRESS = '0xD8e4d1408aF248B97C2cdCe85afbeD83e61Cc3f8'

_DONATE_COINS: tuple[_DonateCoin, ...] = (
    _DonateCoin('btc', 'BTC', 'Bitcoin', 'donate.net_btc', 'bc1qkghdq757u9lwntjr3029ljg3phwv9yffj926vv'),
    _DonateCoin('eth', 'ETH', 'Ethereum', 'donate.net_eth', _EVM_ADDRESS),
    _DonateCoin('ltc', 'LTC', 'Litecoin', 'donate.net_ltc', 'Lb3qSpBgc8Bb1xAnBKpPvuCSEwFjMNeuPm'),
    _DonateCoin('sol', 'SOL', 'Solana', 'donate.net_sol', 'Fe1JqgUTPkq45r7aSx9BYtz2nAbH6cPMSWztBJYu7Mc8'),
    _DonateCoin('usdc', 'USDC', 'USD Coin', 'donate.net_stable', _EVM_ADDRESS, True),
    _DonateCoin('usdt', 'USDT', 'Tether', 'donate.net_stable', _EVM_ADDRESS, True),
)

_DONATE_SELF_PAINTED = 'background: transparent; border: none;'


def _switch_ink(alpha: int) -> QColor:
    color = QColor(_donate_color('primary_text', '#ffffff'))
    color.setAlpha(alpha)
    return color


def _donate_color(role: str, fallback: str = '#808080') -> QColor:
    return to_color(palette().get(role, fallback), fallback)


def _donate_px(name: str, default: int) -> int:
    with suppress(Exception):
        match = re.match(r'\s*(\d+)', str(theme_manager.layout().get(name, '')))
        if match:
            return int(match.group(1))
    return default


def _photo_path(*names: str) -> str | None:
    roots = [_GUI_DIR]
    bundle = getattr(sys, '_MEIPASS', None)
    if bundle:
        roots.append(Path(bundle) / 'src' / 'gui')
    return next((str(p) for n in names for r in roots if (p := r / 'photos' / n).is_file()), None)


def _discord_icon_path() -> str | None:
    for candidate in (_GUI_DIR.parent / 'photo' / 'd.png', _GUI_DIR / 'photo' / 'd.png'):
        if candidate.is_file():
            return str(candidate)
    path = _photo_path('d.png')
    if path is None:
        logger.warning('Discord icon not found')
    return path


_WM_SETICON = 0x0080
_ICON_SMALL, _ICON_BIG = 0, 1
_IMAGE_ICON, _LR_LOADFROMFILE = 1, 0x0010
_SM_CXICON, _SM_CYICON, _SM_CXSMICON, _SM_CYSMICON = 11, 12, 49, 50


def _load_native_icon(path: str, big: bool):
    user32 = ctypes.windll.user32
    user32.LoadImageW.restype = ctypes.c_void_p
    user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    w = user32.GetSystemMetrics(_SM_CXICON if big else _SM_CXSMICON)
    h = user32.GetSystemMetrics(_SM_CYICON if big else _SM_CYSMICON)
    return user32.LoadImageW(None, path, _IMAGE_ICON, w, h, _LR_LOADFROMFILE)


def _donate_qr_path(key: str) -> str | None:
    return _photo_path(f'donations/{key}-qr.png')


def _donate_wrap(address: str) -> str:
    mid = (len(address) + 1) // 2
    return f'{address[:mid]}\n{address[mid:]}'


class _DonateWarnLabel(CaptionLabel):

    def _applyThemeColor(self) -> None:
        color = ensure_contrast(_donate_color('state_verifying'), _donate_color('dialog_bg'), 4.5)
        self.setTextColor(color, color)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._applyThemeColor()


class _DonateQrTile(QFrame):

    IMAGE = 168
    PAD = 12

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setStyleSheet(_DONATE_SELF_PAINTED)
        side = self.IMAGE + self.PAD * 2
        self.setFixedSize(side, side)
        self._pixmap: QPixmap | None = None
        self._missing = ''

    def set_content(self, pixmap: QPixmap | None, missing_text: str) -> None:
        self._pixmap, self._missing = pixmap, missing_text
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        radius = _donate_px('card_radius', 10)
        p.setBrush(QColor('#ffffff'))
        p.setPen(QPen(_donate_color('surface_border'), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        if self._pixmap is not None:
            p.drawPixmap(self.PAD, self.PAD, self._pixmap)
        else:
            p.setPen(QColor('#555555'))
            p.drawText(QRectF(self.rect()).adjusted(16, 16, -16, -16),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._missing)


class _DonateAddressField(QFrame):

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setStyleSheet(_DONATE_SELF_PAINTED)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._hover = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 11)
        self._label = QLabel('')
        self._label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setFamilies(['Cascadia Mono', 'Consolas', font.family()])
        font.setPixelSize(14)
        self._label.setFont(font)
        layout.addWidget(self._label)
        self.refresh()

    def set_address(self, address: str) -> None:
        self._label.setText(_donate_wrap(address))

    def refresh(self) -> None:
        self._label.setStyleSheet(f"color: {palette()['primary_text']}; background: transparent; border: none;")
        self.update()

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        self.update()
        super().focusOutEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        focused = self.hasFocus()
        width = float(_donate_px('input_border_width_focus', 2) if focused else _donate_px('input_border_width', 1))
        border = _donate_color('input_border_focus' if focused else 'input_border_hover' if self._hover else 'input_border')
        if not focused:
            border.setAlpha(110 if self._hover else 70)
        radius = _donate_px('input_radius', 6)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = _donate_color('input_bg')
        fill.setAlpha(120 if self._hover else 90)
        p.setBrush(fill)
        p.setPen(QPen(border, width))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(width / 2, width / 2, -width / 2, -width / 2), radius, radius)


class DonateDialog(MessageBoxBase):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._coin = _DONATE_COINS[0]
        self._qr_cache: dict[str, QPixmap | None] = {}
        self._fade: QPropertyAnimation | None = None
        self._copy_timer = QTimer(self)
        self._copy_timer.setSingleShot(True)
        self._copy_timer.timeout.connect(self._show_copy_idle)
        self.widget.setMinimumWidth(580)

        self._title = SubtitleLabel('')
        self._intro = BodyLabel('')
        self._intro.setWordWrap(True)
        apply_label_theme(self._intro, 'dialog_body_text')
        self.viewLayout.addWidget(self._title)
        self.viewLayout.addSpacing(2)
        self.viewLayout.addWidget(self._intro)
        self.viewLayout.addSpacing(14)

        self._pivot = Pivot(self)
        for coin in _DONATE_COINS:
            self._pivot.addItem(routeKey=coin.key, text=coin.ticker)
        apply_pivot_theme(self._pivot)
        self.viewLayout.addWidget(self._pivot)
        self.viewLayout.addSpacing(14)

        self._detail = QWidget()
        self._detail.setObjectName('donateDetail')
        self._detail.setStyleSheet('#donateDetail { background: transparent; }')
        row = QHBoxLayout(self._detail)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(22)

        self._qr = _DonateQrTile()
        row.addWidget(self._qr, 0, Qt.AlignmentFlag.AlignTop)

        column = QVBoxLayout()
        column.setSpacing(0)
        self._name = StrongBodyLabel('')
        name_font = self._name.font()
        name_font.setPixelSize(18)
        self._name.setFont(name_font)
        self._network = CaptionLabel('')
        column.addWidget(self._name)
        column.addSpacing(2)
        column.addWidget(self._network)
        column.addSpacing(10)
        self._warn = _DonateWarnLabel('')
        self._warn.setWordWrap(True)
        column.addWidget(self._warn)
        column.addStretch(1)
        self._address = _DonateAddressField()
        self._address.clicked.connect(self._copy)
        column.addWidget(self._address)
        column.addSpacing(10)
        self._copy_btn = PushButton('')
        self._copy_btn.clicked.connect(self._copy)
        column.addWidget(self._copy_btn, 0, Qt.AlignmentFlag.AlignLeft)
        row.addLayout(column, 1)
        self.viewLayout.addWidget(self._detail)

        self.viewLayout.addSpacing(14)
        self._note = CaptionLabel('')
        self._note.setWordWrap(True)
        apply_label_theme(self._note, 'dialog_body_text')
        self.viewLayout.addWidget(self._note)

        self.cancelButton.hide()
        self._pivot.currentItemChanged.connect(self._on_tab)
        self._pivot.setCurrentItem(self._coin.key)
        self._apply_locale()
        self._show_coin(animate=False)
        register_theme_refresh(self, self._apply_theme)
        with suppress(Exception):
            register_locale_refresh(self, self._apply_locale)

    def _apply_theme(self) -> None:
        self._address.refresh()
        self._qr.update()
        self._warn._applyThemeColor()
        if not self._copy_timer.isActive():
            self._show_copy_idle()

    def _apply_locale(self) -> None:
        self._title.setText(tr('donate.title'))
        self._intro.setText(tr('donate.intro'))
        self._note.setText(tr('donate.verify'))
        self._warn.setText(tr('donate.stablecoin_warning'))
        self.yesButton.setText(tr('donate.close'))
        self._network.setText(tr(self._coin.network))
        self._show_copy_idle()

    def _load_qr(self, coin: _DonateCoin) -> QPixmap | None:
        if coin.key in self._qr_cache:
            return self._qr_cache[coin.key]
        pixmap: QPixmap | None = None
        path = _donate_qr_path(coin.key)
        if path is None:
            logger.warning('Missing donation QR image for %s', coin.key)
        else:
            source = QPixmap(str(path))
            if source.isNull():
                logger.warning('Could not read donation QR image: %s', path)
            else:
                dpr = self.devicePixelRatioF()
                side = round(_DonateQrTile.IMAGE * dpr)
                pixmap = source.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                pixmap.setDevicePixelRatio(dpr)
        self._qr_cache[coin.key] = pixmap
        return pixmap

    def _on_tab(self, key: str) -> None:
        coin = next((c for c in _DONATE_COINS if c.key == key), None)
        if coin is not None and coin is not self._coin:
            self._coin = coin
            self._show_coin(animate=True)

    def _show_coin(self, *, animate: bool) -> None:
        coin = self._coin
        self._name.setText(coin.name)
        self._network.setText(tr(coin.network))
        self._qr.set_content(self._load_qr(coin), tr('donate.qr_missing'))
        self._address.set_address(coin.address)
        self._warn.setVisible(coin.stablecoin)
        self._show_copy_idle()
        if animate:
            self._swap_fade()

    def _swap_fade(self) -> None:
        if self._fade is not None:
            with suppress(Exception):
                self._fade.finished.disconnect()
            self._fade.stop()
        if not animations_enabled():
            self._detail.setGraphicsEffect(None)
            return
        effect = QGraphicsOpacityEffect(self._detail)
        self._detail.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b'opacity', self._detail)
        anim.setDuration(180)
        anim.setStartValue(0.35)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutExpo)
        anim.finished.connect(lambda: self._detail.setGraphicsEffect(None))
        self._fade = anim
        anim.start()

    def _copy(self) -> None:
        QApplication.clipboard().setText(self._coin.address)
        self._copy_btn.setText(tr('donate.copied'))
        self._copy_btn.setIcon(themed_icon(None, FluentIcon.ACCEPT, 16))
        self._copy_timer.start(1800)

    def _show_copy_idle(self) -> None:
        self._copy_timer.stop()
        self._copy_btn.setText(tr('donate.copy'))
        self._copy_btn.setIcon(themed_icon('download.donate_copy_address', FluentIcon.COPY, 16))


class MainWindow(FluentWindow):
    _chrome = _shader_bg = _media_bg = _update_overlay = None
    _closing = False
    _resize_settle_timer = _bg_refresh_debounce_timer = _bg_scaled_cache = None
    _screen_hooked = False
    _hooked_screen = None
    _bg_modal_timer = None
    _bg_movie = _bg_player = _bg_video_timer = None

    def _remove_bottom_gaps(self) -> None:
        with suppress(Exception):
            lay = self.widgetLayout
            m = lay.contentsMargins()
            lay.setContentsMargins(m.left(), m.top(), m.right(), 0)
        with suppress(Exception):
            stacked = self.stackedWidget
            m = stacked.contentsMargins()
            stacked.setContentsMargins(m.left(), m.top(), m.right(), 0)
            if stacked.layout() is not None:
                m = stacked.layout().contentsMargins()
                stacked.layout().setContentsMargins(m.left(), m.top(), m.right(), 0)

    def _apply_theme_background(self, preset_id: str | None) -> None:
        try:
            if preset_id is None:
                self.setCustomBackgroundColor(QColor(palette(dark=False)['page_bg']), QColor(palette(dark=True)['page_bg']))
            else:
                meta = preset_meta(preset_id)
                bg = QColor(meta.palette['page_bg'])
                self.setCustomBackgroundColor(bg, bg)
        except Exception:
            logger.exception('Failed to set custom background color')

    def _apply_live_media_params(self) -> bool:
        media_bg = self._media_bg
        if media_bg is None or not media_bg.isVisible() or getattr(media_bg, '_failed', False):
            return False
        if theme_background(active_preset_id()) is not None:
            return False
        try:
            media_bg.set_params(int(settings.background_image_blur), int(settings.background_image_darken))
            return True
        except Exception:
            return False

    def _drop_background_photo(self) -> None:
        self._bg_photo_processed = None
        self._bg_fingerprint = None
        self._bg_pending_key = None
        self._bg_pending_token = getattr(self, '_bg_pending_token', 0) + 1
        self._stop_background_media()

    def _load_background_photo(self, key, path, blur, darken, token) -> None:
        if token != self._bg_pending_token or self._bg_pending_key != key:
            return
        self._bg_pending_key = None
        try:
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            size = reader.size()
            limit = 800 if blur > 0 else 1280
            radius = blur
            if size.isValid():
                old_max = max(size.width(), size.height())
                new_max = old_max
                if old_max > limit:
                    scaled = size.scaled(limit, limit, Qt.AspectRatioMode.KeepAspectRatio)
                    reader.setScaledSize(scaled)
                    new_max = max(scaled.width(), scaled.height())
                reference = min(old_max, 1280)
                if blur > 0 and reference and new_max != reference:
                    radius = max(1, round(blur * (new_max / reference)))
            image = reader.read()
            if image.isNull():
                return
            processed = _process_background_pixmap(QPixmap.fromImage(image), radius, darken)
            cache = self._bg_pixmap_cache
            cache[key] = processed
            while len(cache) > 2:
                cache.pop(next(iter(cache)))
            if token != self._bg_pending_token:
                return
            self._bg_photo_processed = processed
            self._bg_fingerprint = key
        except Exception:
            logger.exception('Failed to load background photo')
            return
        self.update()

    def _schedule_background_refresh(self, delay_ms: int = 120) -> None:
        if self._apply_live_media_params():
            return

        timer = self._bg_refresh_debounce_timer
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._refresh_background_photo)
            self._bg_refresh_debounce_timer = timer
        timer.start(delay_ms)

    def _defer_background_until_modal_closes(self) -> bool:
        if QApplication.activeModalWidget() is None:
            return False
        timer = self._bg_modal_timer
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(120)
            timer.timeout.connect(self._retry_background_after_modal)
            self._bg_modal_timer = timer
        if not timer.isActive():
            timer.start()
        return True

    def _retry_background_after_modal(self) -> None:
        if QApplication.activeModalWidget() is not None:
            return
        timer = self._bg_modal_timer
        if timer is not None:
            timer.stop()
        self._refresh_background_photo()

    def _track_native_window(self, build):
        was_visible, was_max = self.isVisible(), self.isMaximized()
        try:
            before = int(self.winId())
        except Exception:
            before = 0
        result = build()
        try:
            after = int(self.winId())
        except Exception:
            after = before
        if after != before:
            self._on_native_window_recreated(was_visible, was_max)
        return result

    def _on_native_window_recreated(self, was_visible: bool = False, was_max: bool = False) -> None:
        logger.info('Native window was recreated by Qt (first OpenGL child); re-arming window state')
        with suppress(Exception):
            update = getattr(self, 'updateFrameless', None)
            if update is not None:
                update()
        with suppress(Exception):
            self._apply_taskbar_icon()
        chrome = self._chrome
        if chrome is not None:
            with suppress(Exception):
                chrome.native_window_recreated()
        if was_visible and not self.isVisible():
            self.showMaximized() if was_max else self.show()
        if self.isVisible() and chrome is not None:
            QTimer.singleShot(0, chrome.apply)

    def _check_opengl(self) -> None:
        widget = self._shader_bg
        if opengl_available() and (widget is None or not widget.isVisible() or widget.isValid()):
            return
        if widget is not None:
            widget.hide()
            widget.clear()
        InfoBar.warning(
            title=tr('notifications.opengl_missing_title'),
            content=tr('notifications.opengl_missing_content'),
            orient=Qt.Orientation.Horizontal, isClosable=True,
            position=InfoBarPosition.TOP_RIGHT, duration=12000, parent=self)

    def _prepare_gl_surface(self) -> None:
        _idle_call(self, 1500, self._check_opengl)
        if not _gl_surface_wanted() or not opengl_available():
            return
        try:
            self._ensure_shader_bg()
        except Exception:
            logger.exception('Could not pre-create the GL background surface')

    def _ensure_shader_bg(self):
        widget = self._shader_bg
        if widget is not None:
            widget.sync_samples()
        else:
            widget = self._track_native_window(
                lambda: ShaderBackgroundWidget(self, samples=_max_shader_aa_samples()))
            widget.setGeometry(self.rect())
            widget.lower()
            widget.hide()
            widget.errorOccurred.connect(self._on_shader_background_error)
            chrome = self._chrome
            widget.set_base_color(QColor(palette()['page_bg']))
            widget.set_transparent_window(bool(chrome is not None and getattr(chrome, '_transparent', False)))
            self._shader_bg = widget
        return widget

    def _ensure_media_bg(self):
        widget = self._media_bg
        if widget is None:
            widget = self._track_native_window(lambda: MediaBackgroundWidget(self))
            widget.setGeometry(self.rect())
            widget.lower()
            widget.hide()
            widget.failed.connect(self._on_media_background_failed)
            self._media_bg = widget
        return widget

    def _clear_stale_background(self) -> None:
        shader_bg = self._shader_bg
        if shader_bg is not None and (shader_bg.isVisible() or shader_bg._frag_path is not None):
            shader_bg.hide()
            shader_bg.clear()
        self._drop_background_photo()
        self.update()

    def _refresh_background_photo(self) -> None:
        preset = active_preset_id()
        shader_frag = theme_shader_path(preset)
        if self._defer_background_until_modal_closes():
            if shader_frag is None:
                self._clear_stale_background()
                return
        if shader_frag is not None and opengl_available():
            self._drop_background_photo()
            shader_bg = self._ensure_shader_bg()
            shader_bg.setGeometry(self._shader_bg_rect())
            if not shader_bg.is_active_shader(shader_frag):
                if not shader_bg.set_shader(shader_frag):
                    shader_bg.hide()
                    self.update()
                    return
            shader_bg.set_image(theme_shader_image_path(preset))
            shader_bg.show()
            shader_bg.lower()
            _aa = _shader_aa_samples()
            _mode = f'theme shader, AA={str(_aa) + "x" if _aa else "off"}'
            if getattr(self, '_last_bg_mode', None) != _mode:
                self._last_bg_mode = _mode
                _report_bg_mode('OpenGL', _mode)
            shader_bg.set_accent_color(palette()['accent'])
            shader_bg.set_fps(theme_shader_fps(preset))
            self.update()
            return
        shader_bg = self._shader_bg
        if shader_bg is not None and (shader_bg.isVisible() or shader_bg._frag_path is not None):
            shader_bg.hide()
            shader_bg.clear()

        try:
            theme_bg = theme_background(preset)
            if theme_bg is not None:
                path, blur, darken = theme_bg
                scope = ('preset', preset)
            else:
                enabled = settings.background_image_enabled
                path = settings.background_image_path or ''
                if not enabled or not path or not os.path.isfile(path):
                    self._drop_background_photo()
                    self.update()
                    return
                blur = int(settings.background_image_blur)
                darken = int(settings.background_image_darken)
                scope = ('settings',)
            if not os.path.isfile(path):
                self._drop_background_photo()
                self.update()
                return
            try:
                stat = (os.path.getmtime(path), os.path.getsize(path))
            except OSError:
                stat = None
            key = (os.path.abspath(path), int(blur), int(darken), stat, scope)
            cached = self._bg_pixmap_cache.get(key)
            if cached is not None:
                if key != getattr(self, '_bg_fingerprint', None) or self._bg_photo_processed is None:
                    self._bg_pending_key = None
                    self._bg_pending_token += 1
                    self._bg_photo_processed = cached
                    self._bg_fingerprint = key
                return
            if key == getattr(self, '_bg_fingerprint', None) and self._bg_photo_processed is not None:
                return
            self._drop_background_photo()
            self._bg_blur = blur
            self._bg_darken = darken
            ext = os.path.splitext(path)[1].lower()
            if ext in ('.mp4', '.webm', '.mov', '.mkv', '.avi'):
                if self._start_media_background('video', path, blur, darken):
                    self._bg_fingerprint = key
                    return
                self._start_background_video(path, darken)
                self._bg_fingerprint = key
                return
            movie = QMovie(path)
            if movie.isValid() and movie.frameCount() != 1:
                if self._start_media_background('gif', path, blur, darken):
                    movie.deleteLater()
                    self._bg_fingerprint = key
                    return
                self._start_background_movie(movie, darken)
                self._bg_fingerprint = key
                return
            self._bg_pending_key = key
            token = self._bg_pending_token
            QTimer.singleShot(20, self, lambda: self._load_background_photo(key, path, blur, darken, token))
        except Exception:
            logger.exception('Failed to refresh background photo')
            self._bg_photo_processed = None
            self._bg_fingerprint = None
        finally:
            self.update()

    def _on_shader_background_error(self, message: str) -> None:
        logger.warning('Shader background failed, falling back: %s', message)
        _report_bg_mode('CPU/solid (shader failed)', (message or '').strip().splitlines()[0][:120] if (message or '').strip() else 'unknown error')
        shader_bg = self._shader_bg
        if shader_bg is not None:
            shader_bg.hide()
            shader_bg.clear()
        self.update()
        try:
            InfoBar.warning(
                title=tr('settings.shader_error_title'), content=message[:300],
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP_RIGHT, duration=6000, parent=self,
            )
        except Exception:
            logger.exception('Failed to show shader error notification')

    def _start_media_background(self, kind: str, path: str, blur: int, darken: int) -> bool:
        if os.environ.get('PIRACHEST_CPU_MEDIA_BG', '0') == '1':
            _report_bg_mode('CPU', 'forced by PIRACHEST_CPU_MEDIA_BG=1')
            return False
        if not opengl_available():
            _report_bg_mode('CPU', 'OpenGL unavailable')
            return False
        try:
            self._media_bg_fallback = (kind, path, darken)
            media_bg = self._ensure_media_bg()
            media_bg.setGeometry(self._shader_bg_rect())
            media_bg.show()
            media_bg.lower()
            media_bg.start(kind, path, blur, darken)
            self.update()
            return True
        except Exception:
            logger.exception('Media background failed to start; using CPU path')
            media_bg = self._media_bg
            if media_bg is not None:
                media_bg.hide()
            self._media_bg_fallback = None
            return False

    def _on_media_background_failed(self, message: str) -> None:
        fallback = getattr(self, '_media_bg_fallback', None)
        self._media_bg_fallback = None
        media_bg = self._media_bg
        if media_bg is not None:
            media_bg.stop()
            media_bg.hide()
        if fallback is None:
            return
        kind, path, darken = fallback

        try:
            if kind == 'video':
                self._start_background_video(path, darken)
            else:
                movie = QMovie(path)
                if movie.isValid():
                    self._start_background_movie(movie, darken)
        except Exception:
            logger.exception('CPU fallback for media background also failed')

    def _stop_background_media(self) -> None:
        media_bg = self._media_bg
        if media_bg is not None:
            media_bg.stop()
            media_bg.hide()
        self._media_bg_fallback = None
        movie = self._bg_movie
        if movie is not None:
            movie.stop()
            movie.frameChanged.disconnect(self._on_bg_movie_frame)
            self._bg_movie = None
        player = self._bg_player
        if player is not None:
            player.stop()
            self._bg_player = None
        timer = getattr(self, '_bg_video_timer', None)
        if timer is not None:
            timer.stop()
            self._bg_video_timer = None

    def _start_background_movie(self, movie: QMovie, darken: int) -> None:
        _report_bg_mode('CPU', 'GIF')
        self._bg_movie = movie
        self._bg_darken = darken
        self._bg_frame_at = 0.0
        movie.frameChanged.connect(self._on_bg_movie_frame)

        movie.start()
        self._sync_background_active()

    def _on_bg_movie_frame(self, _frame_index: int) -> None:
        now = time.monotonic()
        interval = 1 / 30 if getattr(self, '_bg_blur', 0) > 0 else 1 / 60
        if now - getattr(self, '_bg_frame_at', 0.0) < interval:
            return
        self._bg_frame_at = now
        movie = self._bg_movie
        if movie is None:
            return
        pix = movie.currentPixmap()
        if pix.isNull():
            return
        if pix.hasAlphaChannel():
            pix = QPixmap.fromImage(_flatten_on_black(pix.toImage()))
        self._bg_photo_processed = _process_background_pixmap(pix, getattr(self, '_bg_blur', 0), getattr(self, '_bg_darken', 0))
        self.update()

    def _start_background_video(self, path: str, darken: int) -> None:
        _report_bg_mode('OpenGL', 'video')
        from src.core.playback import MpvPlayer
        self._bg_darken = darken
        player = MpvPlayer(self, video=True)
        player._set_prop('vo', 'null')
        player._set_prop('vf', 'scale=-2:360,fps=12')
        player._set_prop('vd-lavc-threads', '1')
        player.set_loop(True)
        player.load(path)
        timer = QTimer(self)
        timer.setInterval(125 if getattr(self, '_bg_blur', 0) > 0 else 80)
        timer.timeout.connect(self._poll_bg_video)
        timer.start()
        self._bg_video_timer = timer
        self._bg_player = player
        self._sync_background_active()

    def _poll_bg_video(self) -> None:
        player = getattr(self, '_bg_player', None)
        if player is None:
            return
        image = player.grab_image()
        if image is None or image.isNull():
            return
        pix = QPixmap.fromImage(image)
        self._bg_photo_processed = _process_background_pixmap(
            pix, getattr(self, '_bg_blur', 0), getattr(self, '_bg_darken', 0))
        self.update()

    def _scaled_background(self, pixmap: QPixmap, size: QSize) -> QPixmap:
        key = (pixmap.cacheKey(), size.width(), size.height())
        cached = self._bg_scaled_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        scaled = pixmap.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        self._bg_scaled_cache = (key, scaled)
        return scaled

    def paintEvent(self, event) -> None:
        chrome = self._chrome
        if chrome is None:
            super().paintEvent(event)
            return
        framed = chrome.paint_frame(self)
        pixmap = getattr(self, '_bg_photo_processed', None)
        if pixmap is not None and not pixmap.isNull():
            painter = QPainter(self)
            target = self._bg_scope_rect(framed)
            painter.setClipRect(target)
            painter.fillRect(target, Qt.GlobalColor.black)
            scaled = self._scaled_background(pixmap, target.size())
            x = target.x() + (target.width() - scaled.width()) // 2
            y = target.y() + (target.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
            painter.end()
            return
        if framed:
            return
        super().paintEvent(event)

    def _normalBackgroundColor(self):
        base = super()._normalBackgroundColor()
        chrome = self._chrome
        return chrome.window_background(base) if chrome is not None else base

    def _start_screen(self):
        """The screen to open on: the one under the cursor (where the user launched from), else the window's own."""
        from PySide6.QtGui import QGuiApplication
        with suppress(Exception):
            screen = QGuiApplication.screenAt(QCursor.pos())
            if screen is not None:
                return screen
        return self.screen() or QGuiApplication.primaryScreen()

    def _apply_screen_policy(self, screen, first: bool = False) -> None:
        if screen is None:
            return
        avail = screen.availableGeometry()
        width, height, min_w, min_h = host.window_metrics(avail.width(), avail.height())
        self.setMinimumSize(min_w, min_h)
        self.setMaximumSize(host.QT_WIDGET_SIZE_MAX, host.QT_WIDGET_SIZE_MAX)
        if first:
            self.resize(width, height)
            self.move(avail.x() + (avail.width() - width) // 2, avail.y() + (avail.height() - height) // 2)
            return
        if self.isMaximized() or self.isFullScreen() or self.isMinimized():
            return
        cur_w, cur_h = self.width(), self.height()
        new_w, new_h = host.fit_size(cur_w, cur_h, avail.width(), avail.height())
        if (new_w, new_h) != (cur_w, cur_h):
            self.resize(max(new_w, min_w), max(new_h, min_h))

    def _hook_screen_signals(self) -> None:
        if self._screen_hooked:
            return
        handle = self.windowHandle()
        if handle is None:
            return
        self._screen_hooked = True
        handle.screenChanged.connect(self._on_screen_changed)
        self._watch_screen(handle.screen())

    def _watch_screen(self, screen) -> None:
        previous = self._hooked_screen
        if previous is screen:
            return
        if previous is not None:
            with suppress(Exception):
                previous.availableGeometryChanged.disconnect(self._on_screen_area_changed)
        self._hooked_screen = screen
        if screen is not None:
            screen.availableGeometryChanged.connect(self._on_screen_area_changed)

    def _on_screen_changed(self, screen) -> None:
        self._watch_screen(screen)
        self._apply_screen_policy(screen)

    def _on_screen_area_changed(self, _rect=None) -> None:
        # Resolution, DPI scale, taskbar/dock or panel changed on the current monitor.
        self._apply_screen_policy(self._hooked_screen or self.screen())

    def __init__(self, initial_targets: list | None = None):
        super().__init__()
        self._chrome = WindowChrome(self)
        self._chrome.install()
        self._chrome.applied.connect(self._on_chrome_applied)
        self.setVisible(False)
        self._ui_ready = False
        self._splash_active = True
        self._pending_open_targets = list(initial_targets or [])
        self.setWindowTitle(APP_NAME)
        self.setProperty('pirachestCanary', IS_CANARY)
        self._apply_screen_policy(self._start_screen(), first=True)
        app_icon_path = _photo_path(LOGO_FILE, ICON_FILE, 'icon.png', 'logo.png')
        if app_icon_path:
            self.setWindowIcon(QIcon(app_icon_path))
        self.splashScreen = _ThemedSplash(self.windowIcon(), self)
        self.splashScreen.setIconSize(QSize(112, 112))
        self._force_quit = False
        self._konami_pos = 0
        self._konami_seen = 0.0
        self._konami_cooldown = 0.0
        self._konami_stamp = None
        self._tray_icon = None
        self._downloads_badge = None
        self._downloads_badge_count = -1
        self._bg_photo_processed = None
        self._bg_fingerprint = None
        self._bg_pixmap_cache = {}
        self._bg_pending_key = None
        self._bg_pending_token = 0
        self._bg_movie = None
        self._bg_player = None
        self._bg_video_timer = None
        self._bg_blur = 0
        self._bg_darken = 0

        self._shader_bg = None
        self._media_bg = None
        self._media_bg_fallback = None
        self._app_active = True
        self._prepare_gl_surface()
        app = QApplication.instance()
        self._settings_prepare_timer = QTimer(self, singleShot=True, interval=120)
        self._settings_prepare_timer.timeout.connect(self._prepare_settings_page)
        app.installEventFilter(self)
        app.applicationStateChanged.connect(self._on_app_state_changed)

        resolve_theme(setTheme)
        try:
            self._theme_maker_shortcut = QShortcut(
                QKeySequence('Ctrl+Shift+T'), self, activated=self._open_theme_maker_checked)
        except Exception:
            logger.exception('Theme Maker shortcut failed')
        with suppress(Exception):
            saved_preset = settings.theme_preset
            preset_meta_obj = preset_meta(saved_preset) if saved_preset else None
            activate_theme(saved_preset if preset_meta_obj is not None else None)
            if preset_meta_obj is not None:
                apply_theme_font_families(resolve_font_families(preset_meta_obj))
            self._apply_theme_background(saved_preset if preset_meta_obj is not None else None)
            self._refresh_background_photo()
            self._sync_background_active()
        try:
            if settings.show_console:
                set_debug_console_visible(True)
        except Exception:
            logger.exception('Failed to restore debug console visibility')
        app_icon_path = _photo_path(LOGO_FILE, ICON_FILE, 'icon.png', 'logo.png')
        if app_icon_path:
            self.setWindowIcon(QIcon(app_icon_path))
        self._apply_taskbar_icon()
        self._enlarge_title_bar_branding()
        self._add_donate_button()
        self._add_discord_button()
        self._add_admin_shield()
        self._strip_titlebar_tooltips()
        self._update_overlay = UpdateOverlay(self)
        self._occ_overlay = None
        self._show_maximized_seamlessly()
        self._force_foreground_focus()
        QTimer.singleShot(0, self._force_foreground_focus)
        QTimer.singleShot(150, self._force_foreground_focus)
        self.navigationInterface.setExpandWidth(180)
        self.navigationInterface.setCollapsible(False)
        self.navigationInterface.setReturnButtonVisible(False)
        self.navigationInterface.setMenuButtonVisible(True)
        with suppress(Exception):
            self.navigationInterface.setIndicatorAnimationEnabled(animations_enabled())
        with suppress(Exception):
            self.navigationInterface.displayModeChanged.connect(self._on_nav_mode_changed)
            if bool(settings.nav_collapsed):
                QTimer.singleShot(0, self.navigationInterface.panel.collapse)
        self._remove_bottom_gaps()
        QTimer.singleShot(0, self._remove_bottom_gaps)
        QTimer.singleShot(400, self._remove_bottom_gaps)
        with suppress(Exception):
            _panel = self.navigationInterface.panel
            _hbar = _panel.scrollArea.horizontalScrollBar()
            _hbar.setValue(0)
            if not getattr(_panel, '_pirachest_hlocked', False):
                _panel._pirachest_hlocked = True
                _hbar.valueChanged.connect(
                    lambda _v: _panel.scrollArea.horizontalScrollBar().setValue(0))
        self._init_tray_icon()
        qconfig.themeChanged.connect(self._on_global_theme_changed)
        self.home_page = None
        self.pc_games_page: LazyPage | None = None
        self.tbhb_page: LazyPage | None = None
        self.music_page: LazyPage | None = None
        self.books_page: LazyPage | None = None
        self.yt_page: LazyPage | None = None
        self.tv_page: LazyPage | None = None
        self._books_manga_bridge = None
        self.yt_bridge = None
        self.sailseek = None
        from src.core.downloader import DownloadManager
        self.download_manager = DownloadManager(self)
        with suppress(Exception):
            self._init_lan_bridge()
        if self._pending_open_targets:
            QTimer.singleShot(0, self._flush_pending_open_targets)

        self.home_nav_page = HomePage(self)
        self.home_nav_page.setObjectName('homePage')
        self._nav_home = self.addSubInterface(self.home_nav_page, themed_nav_icon('nav.home', FluentIcon.HOME), tr('nav.home'), position=NavigationItemPosition.TOP)

        if settings.onboarding_completed:
            self._sync_optional_pages()

        def _build_downloads():
            from .pages.download_page import DownloadManagerPage
            return DownloadManagerPage(self.download_manager, self)

        self.download_page = LazyPage(_build_downloads, keep_alive=True)
        self.download_page.setObjectName('downloadPage')
        self._nav_downloads = self.addSubInterface(self.download_page, themed_nav_icon('nav.downloads', FluentIcon.DOWNLOAD), tr('nav.downloads'), position=NavigationItemPosition.BOTTOM)
        self.download_manager.all_downloads_finished.connect(self._on_all_downloads_finished)
        self.download_manager.item_added.connect(self._schedule_downloads_badge_update)
        self.download_manager.item_updated.connect(self._schedule_downloads_badge_update)
        self.download_manager.item_removed.connect(self._schedule_downloads_badge_update)
        self.download_manager.download_completed.connect(self._on_download_completed)
        self.download_manager.download_failed.connect(self._on_download_failed)

        from src.core.repacks.installer import get_install_coordinator
        self._install_bar = None
        self._install_progress_bar = None
        self._install_progress_ts = 0.0
        self.install_coordinator = get_install_coordinator(self)
        self.install_coordinator.bind(self.download_manager)
        self.install_coordinator.install_queued.connect(self._on_game_install_queued)
        self.install_coordinator.install_started.connect(self._on_game_install_started)
        self.install_coordinator.install_progress.connect(self._on_game_install_progress)
        self.install_coordinator.install_succeeded.connect(self._on_game_install_succeeded)
        self.install_coordinator.install_failed.connect(self._on_game_install_failed)

        self._downloads_badge_timer = QTimer(self)
        self._downloads_badge_timer.setSingleShot(True)
        self._downloads_badge_timer.setInterval(200)
        self._downloads_badge_timer.timeout.connect(self._update_downloads_badge)
        self._nav_state_timer = QTimer(self)
        self._nav_state_timer.setSingleShot(True)
        self._nav_state_timer.setInterval(600)
        self._nav_state_timer.timeout.connect(self._save_nav_state)
        self._update_downloads_badge()
        self.settings_page = SettingsPage(self)
        self.settings_page.bind_network(self.download_manager.net_prefs, self.download_manager.set_net_prefs)
        self.settings_page.setObjectName('settingsPage')
        self._nav_settings = self.addSubInterface(self.settings_page, themed_nav_icon('nav.settings', FluentIcon.SETTING), tr('nav.settings'), position=NavigationItemPosition.BOTTOM)
        self._settings_nav_widget = self.navigationInterface.widget('settingsPage')
        self.navigationInterface.addItem(
            routeKey='openDataFolder',
            icon=themed_nav_icon('nav.open_data_folder', FluentIcon.FOLDER),
            text=tr('nav.open_data_folder'),
            onClick=self._on_open_data_folder,
            selectable=False,
            position=NavigationItemPosition.BOTTOM,
        )
        self.about_page = LazyPage(self._create_about_page, keep_alive=True)
        self.about_page.setObjectName('aboutPage')
        self._nav_about = self.addSubInterface(self.about_page, themed_nav_icon('nav.about', FluentIcon.INFO), tr('nav.about'), position=NavigationItemPosition.BOTTOM)
        register_locale_refresh(self, self._refresh_nav_text)
        self._refresh_nav_icons()
        self._apply_content_surface_tint()
        self._center_scroll_nav_items()
        try:
            self.stackedWidget.currentChanged.connect(self._on_stacked_page_changed)
            self.stackedWidget.currentChanged.connect(self._record_nav_history)
            self.stackedWidget.currentChanged.connect(lambda _i: self._schedule_nav_state_save())
        except Exception:
            logger.exception('Failed to hook navigation sound effects')

        try:
            self._restore_startup_page()
        except Exception:
            logger.exception('Failed to restore the startup page')
        self.settings_page.settings_changed.connect(self._on_settings_changed)
        self._load_filters()
        _idle_call(self, 6000, self._auto_sync)
        self._init_keyboard_shortcuts()
        self._ui_ready = True
        self._start_tools_then_reveal()

    def _show_maximized_seamlessly(self) -> None:
        hwnd = int(self.winId())
        _set_dwm_flag(hwnd, _DWMWA_TRANSITIONS_FORCEDISABLED, True)
        _set_dwm_flag(hwnd, _DWMWA_CLOAK, True)
        try:
            self.showMaximized()
            for _ in range(2):
                self._sync_splash()
                QApplication.processEvents()
            self._sync_splash()
            self.repaint()
            _flush_dwm()
        finally:
            hwnd = int(self.winId())
            _set_dwm_flag(hwnd, _DWMWA_CLOAK, False)
            QTimer.singleShot(
                300, self, lambda: _set_dwm_flag(int(self.winId()), _DWMWA_TRANSITIONS_FORCEDISABLED, False))

    def _start_tools_then_reveal(self) -> None:
        self._reveal_when_ready()
        QTimer.singleShot(120, self, self._check_tools_after_reveal)

    def _check_tools_after_reveal(self) -> None:
        if not _qt_is_valid(self):
            return
        from src.core.yt import provider as yt_provider
        if yt_provider.has_yt_tools():
            _idle_call(self, 20000, lambda: threading.Thread(target=_refresh_ytdlp, daemon=True, name='ytdlp-refresh').start())
            return
        self._tools_cancel, self._tools_prev = threading.Event(), None
        self._tools_item = self.download_manager.add_external(
            game_name='Required components (yt-dlp, ffmpeg)', source='YouTube', category='youtube')
        self.download_manager.register_external_cancel(
            self._tools_item, self._tools_cancel.set, retry=self._start_tools_then_reveal)
        # Keep the signal object parentless: the worker thread may still emit
        # while the window is being torn down.
        self._tool_signals = _ToolSignals()
        self._tool_signals.progress.connect(self._on_tools_progress)
        self._tool_signals.done.connect(self._on_tools_done)
        threading.Thread(target=_fetch_tools, args=(self._tool_signals, self._tools_cancel), daemon=True,
                         name='tools-install').start()

    def _on_tools_progress(self, done: int, total: int, name: str) -> None:
        if not _qt_is_valid(self):
            return
        now = time.monotonic()
        prev = getattr(self, '_tools_prev', None)
        kw = {'downloaded_bytes': done, 'total_bytes': total}
        if prev is None or now - prev[0] >= 0.5:
            if prev is not None:
                kw['speed_down_kbps'] = max(0.0, (done - prev[1]) / (now - prev[0]) / 1024)
            self._tools_prev = (now, done)
        self.download_manager.update_external(self._tools_item, **kw)

    def _on_tools_done(self, error: str) -> None:
        if not _qt_is_valid(self):
            return
        if error:
            self.download_manager.fail_external(self._tools_item, error)
        else:
            from src.core.yt import provider as yt_provider
            self.download_manager.complete_external(self._tools_item, yt_provider._dir())

    def _page_loaded(self) -> bool:
        page = self.stackedWidget.currentWidget()
        inner = page.page if isinstance(page, LazyPage) else page
        if inner is None:
            return False
        return not (getattr(inner, '_is_loading', False) is True or getattr(inner, '_loading', False) is True)

    def _reveal_when_ready(self, tries: int = 0) -> None:
        if self.splashScreen is None:
            return
        if tries < 10 and not self._page_loaded():
            QTimer.singleShot(50, self, lambda: self._reveal_when_ready(tries + 1))
            return
        self._finish_splash()

    def _finish_splash(self) -> None:
        sp = self.splashScreen
        self.splashScreen = None
        self._splash_active = False
        self._sync_background_active()
        _idle_call(self, 6000, self._warm_audio)
        _idle_call(self, 500, self._start_occasion)
        try:
            fade = _SplashFade(sp)
            fade.start()
        except Exception:
            logger.exception('Failed to fade out the splash screen')
        QTimer.singleShot(220, self, self._start_onboarding_once)
        with suppress(Exception):
            sp.restore_title_bar()
        with suppress(Exception):
            sp.finish()
        self.titleBar.raise_()

    def _start_onboarding_once(self) -> None:
        if getattr(self, '_onboarding_started', False):
            return
        self._onboarding_started = True
        try:
            _maybe_run_onboarding(self)
        except Exception:
            logger.exception('Post-startup setup failed')

    def handle_external_args(self, args: list) -> None:
        targets = extract_cli_targets(args)
        if not targets:
            return
        self._pending_open_targets.extend(targets)
        self._flush_pending_open_targets()
        self._force_foreground_focus()

    def _flush_pending_open_targets(self) -> None:
        if not getattr(self, 'download_manager', None):
            return
        targets, self._pending_open_targets = self._pending_open_targets, []
        for target in targets:
            self._open_download_target(target)

    def _open_download_target(self, target: str) -> None:
        try:
            if _send_to_torrent_client(target):
                self._force_foreground_focus()
                return
            self.switchTo(self.download_page)
            self.download_page.call_when_ready('_start_selective_add', target, source_label='External')
            self._force_foreground_focus()
        except Exception:
            logger.exception('Failed to open external target: %s', target)

    def _init_sailseek(self) -> None:
        if self.sailseek is not None:
            return
        self.sailseek = LazySailSeek(self)

    def _start_occasion(self) -> None:
        from .stuff import occ as _occ
        self._occ_overlay = ov = _occ.install(self, settings)
        if ov is not None:
            ov.launch()

    def _warm_audio(self) -> None:
        with suppress(Exception):
            get_sound_manager().warm()

    def _prepare_settings_page(self) -> None:
        page = getattr(self, 'settings_page', None)
        if page is not None:
            page.prepare()

    def _freeze_gc(self) -> None:
        try:
            gc.collect(0)
            gc.freeze()
            logger.info('Garbage collector frozen (%d objects)', gc.get_freeze_count())
        except Exception:
            logger.debug('Could not freeze the garbage collector', exc_info=True)

    def _create_about_page(self):
        from .pages.about_page import AboutPage
        return AboutPage(self)

    def switchTo(self, interface: QWidget) -> None:
        stack = self.stackedWidget
        if stack.currentWidget() is interface:
            return
        if isinstance(interface, QAbstractScrollArea):
            interface.verticalScrollBar().setValue(0)
        view = getattr(stack, 'view', None)
        if view is None:
            super().switchTo(interface)
            return
        try:
            enabled = animations_enabled()
            view.setAnimationEnabled(enabled)
            view.setCurrentWidget(interface, False, True, 200 if enabled else 0,
                                  QEasingCurve.Type.OutCubic)
        except Exception:
            super().switchTo(interface)

    def _on_stacked_page_changed(self, _index: int) -> None:
        shader_bg = self._shader_bg
        if shader_bg is not None:
            shader_bg.set_page_index(_index)
        if self._ui_ready:
            with suppress(Exception):
                get_sound_manager().play('navigate')
        current = self.stackedWidget.currentWidget()
        try:
            lazy = getattr(self, 'pc_games_page', None)
            if lazy is not None and current is lazy:
                inner = lazy.page
                if inner is not None:
                    inner.refresh_visible()
                else:
                    lazy.call_when_ready('refresh_visible')
        except Exception:
            logger.exception('Failed to auto-refresh repacks on navigation')

    def _on_download_failed(self, item_id: str, error: str) -> None:
        with suppress(Exception):
            get_sound_manager().play('popout_error')

    def _on_download_completed(self, item_id: str, game_name: str) -> None:
        with suppress(Exception):
            get_sound_manager().play('popout_success')
        if not settings.notify_on_download_complete:
            return
        display_name = game_name or tr('download.rom_fallback')
        try:
            item = self.download_manager.get(item_id)
            if item is not None and str(getattr(item, 'category', '') or '') == 'repacks':
                from src.core.repacks.base import display_title

                display_name = display_title(display_name)
        except Exception:
            logger.debug('Could not clean the download-complete title', exc_info=True)
        try:
            if self._tray_icon is not None:
                title = tr('notifications.download_complete_title')
                body = tr('notifications.download_complete_content').format(name=display_name)
                self._tray_icon.showMessage(
                    title,
                    body,
                    QSystemTrayIcon.MessageIcon.Information,
                    5000,
                )
        except Exception:
            logger.exception('Failed to show download-complete notification')

    def _close_install_bar(self) -> None:
        bar, self._install_bar = self._install_bar, None
        self._install_progress_bar = None
        if bar is not None:
            with suppress(Exception):
                bar.close()

    def _install_tray_message(self, title: str, body: str, icon) -> None:
        if self._tray_icon is None or not settings.notify_on_download_complete:
            return
        try:
            self._tray_icon.showMessage(title, body, icon, 5000)
        except Exception:
            logger.debug('Could not show install tray notification', exc_info=True)

    def _on_game_install_queued(self, title: str) -> None:
        name = title or tr('download.rom_fallback')
        InfoBar.info(
            title=tr('notifications.install_queued_title'),
            content=tr('notifications.install_queued_content').format(name=name),
            orient=Qt.Orientation.Horizontal, isClosable=True,
            position=InfoBarPosition.TOP_RIGHT, duration=5000, parent=self)

    def _on_game_install_started(self, spec: dict) -> None:
        self._close_install_bar()
        title = (spec or {}).get('title') or tr('download.rom_fallback')
        self._install_progress_ts = 0.0
        try:
            self._install_bar = InfoBar.info(
                title=f"{tr('notifications.install_started_title')} · {title}",
                content=tr('notifications.install_preparing'),
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP_RIGHT, duration=-1, parent=self)
            self._install_progress_bar = ProgressBar(self)
            self._install_progress_bar.setFixedWidth(110)
            self._install_progress_bar.setValue(0)
            self._install_bar.addWidget(self._install_progress_bar)
        except Exception:
            logger.exception('Could not show install progress')
        self._install_tray_message(
            tr('notifications.install_started_title'),
            tr('notifications.install_started_content').format(name=title),
            QSystemTrayIcon.MessageIcon.Information)

    def _on_game_install_progress(self, title: str, pct: int, status: str) -> None:
        now = time.monotonic()
        if now - self._install_progress_ts < 0.5 and pct < 100:
            return
        self._install_progress_ts = now
        bar = self._install_bar
        if bar is None:
            return
        text = f'{pct}% · {status}' if pct >= 0 else status
        with suppress(Exception):
            bar.contentLabel.setText(text)
        if pct >= 0 and self._install_progress_bar is not None:
            with suppress(Exception):
                self._install_progress_bar.setValue(max(0, min(100, pct)))

    def _launch_game_from_record(self, record: dict) -> None:
        exe = str((record or {}).get('exe') or '')
        if not exe or not os.path.isfile(exe):
            InfoBar.warning(
                title=tr('library.play_failed_title'),
                content=tr('library.play_missing_exe'),
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP_RIGHT, duration=6000, parent=self)
            return
        try:
            args = str(record.get('args') or '').strip()
            cwd = str(record.get('cwd') or os.path.dirname(exe))
            if args:
                command = f'"{exe}" {args}' if sys.platform == 'win32' else [exe, *shlex.split(args)]
                subprocess.Popen(command, cwd=cwd, env=host.clean_env())
            else:
                host.open_path(exe)
        except Exception as exc:
            logger.exception('Could not launch installed game %s', exe)
            InfoBar.error(
                title=tr('library.play_failed_title'),
                content=str(exc),
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP_RIGHT, duration=8000, parent=self)

    def _on_game_install_succeeded(self, record) -> None:
        self._close_install_bar()
        title = (record or {}).get('title') or tr('download.rom_fallback')
        exe = str((record or {}).get('exe') or '')
        content = tr('notifications.install_done_content').format(name=title)
        if not exe:
            content = tr('library.install_no_exe')
        bar = InfoBar.success(
            title=tr('notifications.install_done_title'),
            content=content,
            orient=Qt.Orientation.Horizontal, isClosable=True,
            position=InfoBarPosition.TOP_RIGHT, duration=15000, parent=self)
        if exe:
            play = PrimaryPushButton(tr('library.play_now'), self)
            play.clicked.connect(lambda _=False, rec=dict(record): self._launch_game_from_record(rec))
            bar.addWidget(play)
        self._install_tray_message(
            tr('notifications.install_done_title'),
            content,
            QSystemTrayIcon.MessageIcon.Information)
        try:
            lazy = getattr(self, 'pc_games_page', None)
            if lazy is not None and getattr(lazy, 'page', None) is not None:
                lazy.page.refresh_visible()
        except Exception:
            logger.debug('Could not refresh the game library after install', exc_info=True)

    def _on_game_install_failed(self, title: str, message: str) -> None:
        self._close_install_bar()
        name = title or tr('download.rom_fallback')
        InfoBar.error(
            title=tr('notifications.install_failed_title'),
            content=f'{name}: {message}',
            orient=Qt.Orientation.Horizontal, isClosable=True,
            position=InfoBarPosition.TOP_RIGHT, duration=10000, parent=self)
        self._install_tray_message(
            tr('notifications.install_failed_title'),
            f'{name}: {message}',
            QSystemTrayIcon.MessageIcon.Critical)

    def _on_all_downloads_finished(self) -> None:
        action = settings.on_finish_action
        if action not in ('shutdown', 'sleep'):
            return
        title = tr('settings.finish_action_shutdown') if action == 'shutdown' else tr('settings.finish_action_sleep')
        countdown = {'seconds': 60}
        box = MessageBoxBase(self)
        box.titleLabel = SubtitleLabel(tr('settings.finish_confirm_title', action=title), box)
        box.viewLayout.addWidget(box.titleLabel)
        content_lbl = CaptionLabel(tr('settings.finish_confirm_content', action=title, seconds=countdown['seconds']))
        content_lbl.setWordWrap(True)
        box.viewLayout.addWidget(content_lbl)
        box.yesButton.setText(tr('settings.finish_confirm_proceed'))
        box.cancelButton.setText(tr('download.cancel'))
        timer = QTimer(box)
        timer.setInterval(1000)

        def _tick():
            countdown['seconds'] -= 1
            if countdown['seconds'] <= 0:
                timer.stop()
                box.accept()
                return
            content_lbl.setText(tr('settings.finish_confirm_content', action=title, seconds=countdown['seconds']))
        timer.timeout.connect(_tick)
        timer.start()
        result = box.exec()
        timer.stop()
        if not result:
            return
        self._perform_finish_action(action)

    def _perform_finish_action(self, action: str) -> None:
        try:
            if sys.platform == 'win32':
                cmd = ['shutdown', '/s', '/t', '0'] if action == 'shutdown' else ['rundll32.exe', 'powrprof.dll,SetSuspendState', '0,1,0']
            elif sys.platform == 'darwin':
                cmd = ['osascript', '-e', 'tell app "System Events" to shut down'] if action == 'shutdown' else ['pmset', 'sleepnow']
            else:
                cmd = ['systemctl', 'poweroff'] if action == 'shutdown' else ['systemctl', 'suspend']
            subprocess.Popen(cmd)
        except Exception:
            logger.exception('Failed to perform finish action: %s', action)

    def _schedule_downloads_badge_update(self, *_args) -> None:
        self._downloads_badge_timer.start()

    def _drop_downloads_badge(self) -> None:
        badge = self._downloads_badge
        self._downloads_badge = None
        if badge is None:
            return
        manager = getattr(badge, 'manager', None)
        if manager is not None:
            target = getattr(manager, 'target', None)
            if target is not None:
                with suppress(RuntimeError):
                    target.removeEventFilter(manager)
            with suppress(RuntimeError):
                manager.deleteLater()
            with suppress(Exception):
                badge.manager = None
        with suppress(RuntimeError):
            badge.hide()
            badge.deleteLater()

    def _update_downloads_badge(self, *_args) -> None:
        from src.core.downloader import DLState
        active = sum(1 for item in self.download_manager.items_in_order() if item.state in (DLState.queued, DLState.downloading, DLState.verifying))
        if active == self._downloads_badge_count:
            return
        self._downloads_badge_count = active

        badge = self._downloads_badge
        if badge is not None:
            try:
                badge.text()
            except RuntimeError:
                self._downloads_badge = None
                badge = None

        if active <= 0:
            self._drop_downloads_badge()
            return

        nav_widget = self.navigationInterface.widget(self.download_page.objectName())
        if nav_widget is None:
            return

        if badge is not None:
            manager = getattr(badge, 'manager', None)
            if manager is not None:
                try:
                    target = manager.target
                except RuntimeError:
                    target = None
                if target is not nav_widget:
                    self._drop_downloads_badge()
                    badge = None

        if badge is None:
            self._downloads_badge = InfoBadge.attension(active, parent=self, target=nav_widget, position=InfoBadgePosition.NAVIGATION_ITEM)
            return

        with suppress(RuntimeError):
            badge.setText(str(active))
            badge.adjustSize()
            manager = getattr(badge, 'manager', None)
            if manager is not None:
                badge.move(manager.position())
            badge.show()

    def _on_global_theme_changed(self, *_args) -> None:
        self._apply_theme_background(active_preset_id())
        self._repolish_theme()
        timer = self._bg_refresh_debounce_timer
        if timer is not None:
            timer.stop()
        if not self._apply_live_media_params():
            self._refresh_background_photo()

    def _repolish_theme(self) -> None:
        try:
            qss = global_app_qss()
            app = QApplication.instance()
            if app is not None:
                current = app.styleSheet()
                if current != qss:
                    accent = str(palette().get('accent') or '')
                    previous = getattr(self, '_theme_qss_accent', None)
                    meta = theme_manager._meta
                    dialogs = any(isinstance(w, QDialog) and w.isVisible()
                                  for w in app.topLevelWidgets())
                    fast = bool(accent and previous and previous != accent
                                and not dialogs and not (meta is not None and meta.custom_qss)
                                and re.sub(re.escape(previous), accent, current, flags=re.I).lower() == qss.lower())
                    if not fast:
                        self._stop_theme_repolish()
                        enabled = self.updatesEnabled()
                        self.setUpdatesEnabled(False)
                        try:
                            app.setStyleSheet(qss)
                            self._theme_qss_accent = accent
                        finally:
                            self.setUpdatesEnabled(enabled)
            self._chrome.apply()
            self._apply_content_surface_tint()
            self._refresh_nav_icons()
            self._center_scroll_nav_items()
        except Exception:
            logger.exception('Theme repolish failed')
        self._frame_invalidate()

    def _stop_theme_repolish(self) -> None:
        timer = getattr(self, '_theme_repolish_timer', None)
        if timer is not None:
            timer.stop()
        self._theme_repolish_queue = []

    def _frame_invalidate(self) -> None:
        chrome = self._chrome
        if chrome is not None:
            chrome._frame_pixmap = None
            chrome._frame_key = ()
        self._bg_scaled_cache = None
        shader = self._shader_bg
        if shader is not None and shader.isVisible():
            shader.update()
        self.update()

    def _release_idle_memory(self) -> None:
        chrome = self._chrome
        if chrome is not None:
            chrome._frame_pixmap = None
            chrome._frame_key = ()
        self._bg_scaled_cache = None
        with suppress(Exception):
            QPixmapCache.clear()
        _trim_idle_working_set()

    def _apply_content_surface_tint(self, *_args):
        style = settings_qss()
        with suppress(Exception):
            if self.settings_page.styleSheet() != style:
                self.settings_page.setStyleSheet(style)
        with suppress(Exception):
            if self.about_page.styleSheet() != style:
                self.about_page.setStyleSheet(style)

    def _force_foreground_focus(self) -> None:
        if sys.platform != 'win32':
            self.raise_()
            self.activateWindow()
            return
        try:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            hwnd = int(self.winId())
            fg_hwnd = user32.GetForegroundWindow()
            fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
            cur_tid = kernel32.GetCurrentThreadId()
            if fg_hwnd and fg_hwnd != hwnd and fg_tid != cur_tid:
                user32.AttachThreadInput(fg_tid, cur_tid, True)
                try:
                    user32.SetForegroundWindow(hwnd)
                    user32.BringWindowToTop(hwnd)
                finally:
                    user32.AttachThreadInput(fg_tid, cur_tid, False)
            else:
                user32.SetForegroundWindow(hwnd)
            self.raise_()
            self.activateWindow()
        except Exception:
            logger.exception('Failed to force foreground focus')
            self.raise_()
            self.activateWindow()

    def _add_donate_button(self) -> None:
        title_bar = getattr(self, 'titleBar', None)
        if title_bar is None:
            return
        try:
            chrome = self._chrome
            chip = ChromeChip(tr('download.donate'), trimmed_icon(filled_icon(FluentIcon.HEART, bake=64).pixmap(64, 64), fill=0.78), title_bar)
            chip.setObjectName('donateChip')
            chip.clicked.connect(lambda: DonateDialog(self).exec())
            if hasattr(title_bar, 'addChip'):
                title_bar.addChip(chip)
            else:
                title_bar.hBoxLayout.insertWidget(2, chip, 0, Qt.AlignmentFlag.AlignVCenter)
            if chrome is not None:
                with suppress(Exception):
                    chip.configure(chrome)
            self._donate_chip = chip
            register_locale_refresh(self, self._refresh_title_chip_text)
        except Exception:
            logger.exception('Failed to add donate button to title bar')

    def _add_admin_shield(self) -> None:
        title_bar = getattr(self, 'titleBar', None)
        if title_bar is None:
            return
        try:
            if not is_admin():
                return
            label = getattr(title_bar, 'titleLabel', None)
            layout, idx = None, -1
            if label is not None:
                for cand in (getattr(title_bar, 'hBoxLayout', None), label.parentWidget().layout() if label.parentWidget() else None):
                    if cand is not None and cand.indexOf(label) >= 0:
                        layout, idx = cand, cand.indexOf(label)
                        break
            if layout is None:
                logger.warning('Admin shield skipped: title label not found in the title bar layout')
                return
            shield = _AdminShield(title_bar)
            layout.insertWidget(idx + 1, shield, 0, Qt.AlignmentFlag.AlignVCenter)
            self._admin_shield = shield
        except Exception:
            logger.exception('Failed to add admin shield to title bar')

    def _add_discord_button(self) -> None:
        title_bar = getattr(self, 'titleBar', None)
        if title_bar is None:
            return
        try:
            chrome = self._chrome
            try:
                discord_label = tr('titlebar.discord')
            except Exception:
                discord_label = 'Discord'
            chip = ChromeChip(discord_label, FluentIcon.CHAT, title_bar)
            chip.setObjectName('discordChip')
            icon_path = _discord_icon_path()
            pixmap = QPixmap(icon_path) if icon_path else QPixmap()
            if not pixmap.isNull():
                chip.setIconSource(trimmed_icon(pixmap, fill=1.0))
            chip.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(DISCORD_URL)))
            if hasattr(title_bar, 'addChip'):
                title_bar.addChip(chip)
            else:
                title_bar.hBoxLayout.insertWidget(3, chip, 0, Qt.AlignmentFlag.AlignVCenter)
            if chrome is not None:
                with suppress(Exception):
                    chip.configure(chrome)
            self._discord_chip = chip
            register_locale_refresh(self, self._refresh_title_chip_text)
        except Exception:
            logger.exception('Failed to add Discord button to title bar')

    def _refresh_title_chip_text(self) -> None:
        with suppress(Exception):
            donate = getattr(self, '_donate_chip', None)
            if donate is not None:
                donate.setText(tr('download.donate'))
        with suppress(Exception):
            discord = getattr(self, '_discord_chip', None)
            if discord is not None:
                discord.setText(tr('titlebar.discord'))

    def _strip_titlebar_tooltips(self) -> None:
        title_bar = getattr(self, 'titleBar', None)
        if title_bar is None:
            return
        for widget in title_bar.findChildren(QWidget):
            with suppress(Exception):
                widget.setToolTip('')

    def _enlarge_title_bar_branding(self) -> None:
        self._chrome.apply()

    def _style_title_chips(self) -> None:
        chrome = self._chrome
        if chrome is None:
            return
        for chip in (getattr(self, '_donate_chip', None), getattr(self, '_discord_chip', None), getattr(self, '_admin_shield', None)):
            if chip is None:
                continue
            with suppress(Exception):
                if hasattr(chip, 'configure'):
                    chip.configure(chrome)
                else:
                    chip.update()
            with suppress(Exception):
                chip.update()

    def _apply_taskbar_icon(self) -> None:
        if sys.platform != 'win32':
            return
        path = _photo_path(ICON_FILE)
        if not path:
            return
        try:
            if getattr(self, '_native_icons', None) is None:
                self._native_icons = (_load_native_icon(path, True), _load_native_icon(path, False))
            big, small = self._native_icons
            hwnd = int(self.winId())
            send = ctypes.windll.user32.SendMessageW
            send.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            if big:
                send(hwnd, _WM_SETICON, _ICON_BIG, big)
            if small:
                send(hwnd, _WM_SETICON, _ICON_SMALL, small)
        except Exception:
            logger.warning('Failed to apply taskbar icon', exc_info=True)

    def _init_lan_bridge(self) -> None:
        if getattr(self, '_lan_bridge', None) is not None:
            return
        from src.core.lan_bridge import LanBridge
        self._lan_call_relay = _LanCallRelay(self)
        bridge = LanBridge(
            self.download_manager,
            dispatch=self._lan_dispatch,
            get_theme=self._bridge_theme_info,
            set_theme=self._bridge_apply_theme,
            notify=self._bridge_notify,
        )
        with suppress(Exception):
            bridge.start()
        self._lan_bridge = bridge

    def _lan_dispatch(self, fn, wait: bool = True, timeout: float = 6.0):
        relay = getattr(self, '_lan_call_relay', None)
        if relay is None or threading.current_thread() is threading.main_thread():
            return fn()
        done = threading.Event()
        box: list = []

        def run() -> None:
            try:
                box.append(fn())
            except Exception:
                logger.exception('Phone link action failed')
            finally:
                done.set()

        relay.requested.emit(run)
        if not wait:
            return None
        if not done.wait(timeout):
            return None
        return box[0] if box else None

    def _bridge_theme_info(self) -> dict:
        return {'theme_preset': settings.theme_preset, 'theme_mode': settings.theme_mode}

    def _bridge_apply_theme(self, preset, mode) -> bool:
        from src.core.config import ThemeMode
        try:
            modes = {
                'dark': ThemeMode.DARK,
                'light': ThemeMode.LIGHT,
                'system': ThemeMode.AUTO,
                'auto': ThemeMode.AUTO,
            }
            new_mode = settings.theme_mode if mode is None else modes.get(str(mode).strip().lower())
            if new_mode is None:
                return False
            preset_id = str(preset).strip() or None if preset is not None else None
            if preset_id and preset_id.lower() in ('desktop_light', 'desktop_dark'):
                desired = ThemeMode.DARK if preset_id.lower() == 'desktop_dark' else ThemeMode.LIGHT
                preset_id = None
                if mode is None:
                    new_mode = desired
            if preset_id:
                meta = preset_meta(preset_id)
                if meta is None:
                    canonical = next((p for p in theme_manager.preset_ids() if p.lower() == preset_id.lower()), None)
                    if canonical is None:
                        return False
                    preset_id = canonical
                    meta = preset_meta(preset_id)
                if meta is None:
                    return False
                activate_theme(preset_id)
                apply_theme_font_families(resolve_font_families(meta))
            else:
                dark = None if new_mode == ThemeMode.AUTO else new_mode == ThemeMode.DARK
                activate_theme(None, dark=dark)
                apply_theme_font_families(None)
            settings.theme_preset = preset_id
            settings.theme_mode = new_mode
            apply_settings(theme_preset=preset_id, theme_mode=new_mode)
            save_settings(settings)
            self._apply_theme_background(preset_id)
            if getattr(self.settings_page, '_built', False):
                with suppress(Exception):
                    self.settings_page._sync_theme_lock_state()
            return True
        except Exception:
            logger.exception('Failed to apply phone theme')
            return False

    def _bridge_notify(self, title: str, body: str) -> None:
        tray = getattr(self, '_tray_icon', None)
        if tray is not None:
            with suppress(Exception):
                tray.showMessage(title, body, self.windowIcon(), 4000)

    def _open_phone_link_dialog(self) -> None:
        try:
            dlg = PhoneLinkDialog(self, getattr(self, '_lan_bridge', None))
            dlg.exec()
        except Exception:
            logger.exception('Failed to open phone link dialog')

    def _init_tray_icon(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        _tray = _photo_path(ICON_FILE)
        self._tray_icon = QSystemTrayIcon(QIcon(_tray) if _tray else self.windowIcon(), self)
        self._tray_icon.setToolTip(APP_NAME)
        menu = QMenu()
        show_action = QAction(tr('tray.show'), self)
        show_action.triggered.connect(self._restore_from_tray)
        menu.addAction(show_action)
        menu.addSeparator()
        self._tray_downloads_action = QAction(tr('nav.downloads'), self)
        self._tray_downloads_action.triggered.connect(lambda: self._tray_open('download_page'))
        menu.addAction(self._tray_downloads_action)
        settings_action = QAction(tr('nav.settings'), self)
        settings_action.triggered.connect(lambda: self._tray_open('settings_page'))
        menu.addAction(settings_action)
        data_action = QAction(tr('nav.open_data_folder'), self)
        data_action.triggered.connect(self._on_open_data_folder)
        menu.addAction(data_action)
        link_action = QAction(tr_or('tray.phone_link', 'Phone link…'), self)
        link_action.triggered.connect(self._open_phone_link_dialog)
        menu.addAction(link_action)
        menu.addSeparator()
        exit_action = QAction(tr('tray.exit'), self)
        exit_action.triggered.connect(self._quit_from_tray)
        menu.addAction(exit_action)
        menu.aboutToShow.connect(self._refresh_tray_menu)
        self._tray_menu = menu
        self._tray_icon.setContextMenu(menu)
        self._tray_icon.activated.connect(self._on_tray_activated)
        self._tray_icon.show()

    def _active_download_count(self) -> int:
        try:
            from src.core.downloader import DLState
            active = (DLState.queued, DLState.downloading, DLState.verifying)
            return sum(1 for item in self.download_manager.items_in_order() if item.state in active)
        except Exception:
            return 0

    def _refresh_tray_menu(self) -> None:
        action = getattr(self, '_tray_downloads_action', None)
        if action is None:
            return
        count = self._active_download_count()
        label = tr('nav.downloads')
        if count > 0:
            label = tr('tray.downloads_active').format(count=count)
        action.setText(label)

    def _tray_open(self, attr: str) -> None:
        self._restore_from_tray()
        page = self._live_page(attr)
        if page is not None:
            with suppress(Exception):
                self.switchTo(page)

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._restore_from_tray()

    def _restore_from_tray(self):
        self.showNormal() if not self.isMaximized() else self.showMaximized()
        self.raise_()
        self.activateWindow()

    def _quit_from_tray(self):
        self._force_quit = True
        self.close()

    def _has_active_downloads(self) -> bool:
        try:
            from src.core.downloader import DLState
            items = self.download_manager.items_in_order()
            return any(item.state in (DLState.queued, DLState.downloading, DLState.verifying) for item in items)
        except Exception:
            try:
                summary = self.download_manager.summary()
                return bool(summary.get('active')) or bool(summary.get('queued'))
            except Exception:
                return False

    @staticmethod
    def tr_or(key: str, fallback: str) -> str:
        try:
            value = tr(key)
        except Exception:
            return fallback
        if not value or value == key:
            return fallback
        return value

    def _prompt_close_with_active_downloads(self) -> str:
        try:
            box = MessageBoxBase(self)
            box_layout = QVBoxLayout()
            box_layout.addWidget(StrongBodyLabel(tr('app.close_warning_title')))
            content_lbl = BodyLabel(tr('app.close_warning_content'))
            content_lbl.setWordWrap(True)
            box_layout.addWidget(content_lbl)
            box.viewLayout.addLayout(box_layout)
            choice = {'value': 'cancel'}

            def _pick(val):
                choice['value'] = val
                box.accept()
            with suppress(TypeError):
                box.yesButton.clicked.disconnect()
            with suppress(TypeError):
                box.cancelButton.clicked.disconnect()
            box.yesButton.setText(tr('app.close_anyway'))
            box.yesButton.clicked.connect(lambda: _pick('close'))
            box.cancelButton.setText(tr('app.close_cancel'))
            box.cancelButton.clicked.connect(lambda: _pick('cancel'))
            if self._tray_icon is not None:
                tray_btn = PushButton(tr('app.close_to_tray_instead'))
                tray_btn.clicked.connect(lambda: _pick('tray'))
                button_row = None
                try:
                    button_row = box.cancelButton.parentWidget().layout()
                except Exception:
                    button_row = None
                if button_row is not None:
                    button_row.insertWidget(0, tray_btn)
                else:
                    box.viewLayout.addWidget(tray_btn)
            box.widget.setMinimumWidth(360)
            box.exec()
            return choice['value']
        except Exception:
            logging.exception('Failed to show the close-with-active-downloads dialog; falling back to a plain confirm box')
            try:
                buttons = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                res = QMessageBox.warning(
                    self,
                    'Downloads in progress',
                    'A file is still downloading. Closing now can interrupt it. Close anyway?',
                    buttons,
                    QMessageBox.StandardButton.No,
                )
                return 'close' if res == QMessageBox.StandardButton.Yes else 'cancel'
            except Exception:
                return 'cancel'

    def _on_chrome_applied(self) -> None:
        self._style_title_chips()
        with suppress(Exception):
            chrome = self._chrome
            transparent = bool(chrome is not None and getattr(chrome, '_transparent', False))
            shader_bg = self._shader_bg
            if shader_bg is not None:
                shader_bg.set_base_color(QColor(palette()['page_bg']))
                shader_bg.set_transparent_window(transparent)
        rect = self._shader_bg_rect()
        shader_bg = self._shader_bg
        if shader_bg is not None:
            shader_bg.setGeometry(rect)
            shader_bg.lower()
        media_bg = self._media_bg
        if media_bg is not None and media_bg.isVisible():
            media_bg.setGeometry(rect)
            media_bg.lower()
        self.update()

    def _shader_bg_rect(self):
        return self._bg_scope_rect()

    def _bg_scope_rect(self, framed: bool | None = None):
        try:
            scope = theme_background_scope(active_preset_id())
        except Exception:
            scope = "client"
        if scope == "window":
            return self.rect()
        if scope == "content":
            with suppress(Exception):
                stacked = self.stackedWidget
                top_left = stacked.mapTo(self, QPoint(0, 0))
                return QRect(top_left.x(), top_left.y(), stacked.width(), stacked.height())
        chrome = self._chrome
        if chrome is None:
            return self.rect()
        if framed is None:
            try:
                framed = chrome.current.mode == "frame"
            except Exception:
                framed = False
        return chrome.client_rect() if framed else self.rect()

    def _sync_splash(self) -> None:
        sp = getattr(self, 'splashScreen', None)
        if sp is None:
            return
        with suppress(Exception):
            if _qt_is_valid(sp):
                sp.setGeometry(0, 0, self.width(), self.height())
                sp.raise_()
                sp.conceal_title_bar(self.titleBar)
                self.titleBar.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_splash()
        ov = getattr(self, '_occ_overlay', None)
        if ov is not None and ov.isVisible():
            ov.setGeometry(self.rect())
            ov.raise_()
            self.titleBar.raise_()
        chrome = self._chrome
        if chrome is not None:
            chrome.sync_geometry()

        overlay = self._update_overlay
        if overlay is not None and overlay.isVisible():
            overlay.setGeometry(self.rect())
        shader_bg = self._shader_bg
        if shader_bg is not None:
            shader_bg.setGeometry(self._shader_bg_rect())
            shader_bg.lower()
            if shader_bg.isVisible():
                shader_bg.note_native_loop(drive=False)
        media_bg = self._media_bg
        if media_bg is not None and media_bg.isVisible():
            media_bg.setGeometry(self._shader_bg_rect())
            media_bg.lower()

        timer = self._resize_settle_timer
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._on_resize_settled)
            self._resize_settle_timer = timer
        timer.start(180)

    def _on_resize_settled(self) -> None:
        self.update()

    def moveEvent(self, event):
        super().moveEvent(event)
        chrome = self._chrome
        if chrome is not None and not self.isMaximized() and not self.isFullScreen():
            # Repaint after the native window moves; translucent frameless
            # windows can otherwise leave stale regions behind while dragging.
            with suppress(Exception):
                chrome.sync_geometry()
                self.titleBar.update()
                page = self.stackedWidget.currentWidget() if getattr(self, 'stackedWidget', None) is not None else None
                if page is not None:
                    page.update()
            self.update()
        shader_bg = self._shader_bg
        if shader_bg is not None:
            shader_bg.report_window_moved(self.pos())
            if shader_bg.isVisible():
                shader_bg.note_native_loop()

    def _on_app_state_changed(self, state) -> None:
        self._app_active = state == Qt.ApplicationState.ApplicationActive
        self._sync_background_active()

    def _sync_background_active(self) -> None:
        active = self._app_active and self.isVisible() and not self.isMinimized() and not self._splash_active
        shader_bg = self._shader_bg
        if shader_bg is not None:
            shader_bg.set_active(active)
        media_bg = self._media_bg
        if media_bg is not None:
            media_bg.set_active(active)
        player = getattr(self, '_bg_player', None)
        if player is not None:
            timer = getattr(self, '_bg_video_timer', None)
            if active:
                player.play()
                if timer is not None:
                    timer.start()
            else:
                player.pause()
                if timer is not None:
                    timer.stop()
        movie = getattr(self, '_bg_movie', None)
        if movie is not None:
            if active:
                if movie.state() == QMovie.MovieState.NotRunning:
                    movie.start()
                else:
                    movie.setPaused(False)
            elif movie.state() == QMovie.MovieState.Running:
                movie.setPaused(True)

    def changeEvent(self, event):
        super().changeEvent(event)
        shader_bg = self._shader_bg
        if shader_bg is not None and event.type() == event.Type.WindowStateChange:
            shader_bg.setGeometry(self._shader_bg_rect())
            shader_bg.lower()
        if event.type() == event.Type.WindowStateChange:
            self._sync_background_active()
            chrome = self._chrome
            if chrome is not None:
                with suppress(Exception):
                    chrome.settle()
            self._sync_splash()
            minimized = bool(self.windowState() & Qt.WindowState.WindowMinimized)
            get_sound_manager().set_suspended(minimized)
            if minimized:
                controller = getattr(self, 'sailseek', None)
                if controller is not None:
                    with suppress(Exception):
                        controller.hide()
                self._release_idle_memory()

    def hideEvent(self, event):
        super().hideEvent(event)
        get_sound_manager().set_suspended(True)
        controller = getattr(self, 'sailseek', None)
        if controller is not None:
            with suppress(Exception):
                controller.hide()
        self._sync_background_active()
        self._release_idle_memory()

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_taskbar_icon()
        self._hook_screen_signals()
        chrome = self._chrome
        if chrome is not None:
            with suppress(Exception):
                chrome.settle()
        get_sound_manager().set_suspended(False)
        sp = getattr(self, "splashScreen", None)
        if sp is not None:
            self._sync_splash()
            QTimer.singleShot(0, self._sync_splash)
        shader_bg = self._shader_bg
        if shader_bg is not None:
            shader_bg.setGeometry(self._shader_bg_rect())
            shader_bg.lower()
        media_bg = self._media_bg
        if media_bg is not None and media_bg.isVisible():
            media_bg.setGeometry(self._shader_bg_rect())
            media_bg.lower()
        self._sync_background_active()

    def _observe_konami(self, event) -> None:
        stamp = (event.timestamp(), event.key())
        if event.isAutoRepeat() or stamp == self._konami_stamp:
            return
        self._konami_stamp = stamp
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                | Qt.KeyboardModifier.AltModifier
                                | Qt.KeyboardModifier.MetaModifier):
            return
        if QApplication.activeModalWidget() is not None:
            return
        with suppress(Exception):
            if self._kb_owns_arrows(QApplication.focusWidget()):
                return
        now = time.monotonic()
        if now < self._konami_cooldown:
            return
        if now - self._konami_seen > 2.2:
            self._konami_pos = 0
        self._konami_seen = now
        key = event.key()
        if key == _KONAMI_CODE[self._konami_pos]:
            self._konami_pos += 1
            if self._konami_pos == len(_KONAMI_CODE):
                self._konami_pos = 0
                self._konami_cooldown = now + 8.0
                QDesktopServices.openUrl(QUrl(_KONAMI_URL))
        else:
            self._konami_pos = 1 if key == _KONAMI_CODE[0] else 0

    def eventFilter(self, obj, event):
        et = event.type()
        if et == QEvent.Type.FileOpen:
            with suppress(Exception):
                url = event.url()
                target = url.toLocalFile() if url.isValid() and url.isLocalFile() else (
                    url.toString() if url.isValid() else event.file())
                if target:
                    self.handle_external_args([target])
                    return True
        if et != _ET_KEY and et not in _MAIN_FILTER_TYPES:
            if et == _ET_ENTER or et == _ET_LEAVE:
                nav = getattr(self, '_settings_nav_widget', None)
                if nav is not None and isinstance(obj, QWidget):
                    with suppress(RuntimeError):
                        if obj is nav or nav.isAncestorOf(obj):
                            timer = getattr(self, '_settings_prepare_timer', None)
                            if timer is not None:
                                if et == _ET_ENTER:
                                    timer.start()
                                else:
                                    timer.stop()
            return False
        if et == _ET_KEY:
            with suppress(Exception):
                self._observe_konami(event)
            if event.key() in _CARD_NAV_KEYS:
                try:
                    if self._handle_nav_arrow_key(obj, event):
                        return True
                except Exception:
                    pass
                try:
                    if self._handle_card_nav_key(obj, event):
                        return True
                except Exception:
                    logger.exception('Keyboard navigation failed')
        elif et == _ET_FOCUS_IN:
            if getattr(self, '_kb_nav_active', False):
                with suppress(Exception):
                    self._on_kb_focus_in(obj)
        elif et == _ET_RESIZE:
            ring = getattr(obj, '_kb_ring', None)
            if ring is not None:
                with suppress(RuntimeError):
                    if ring.isVisible():
                        ring.setGeometry(obj.rect())
        elif et == _ET_PRESS:
            self._on_app_mouse(et, event)
        else:
            shader_bg = self._shader_bg
            if shader_bg is not None and shader_bg.isVisible() and shader_bg.uses_mouse:
                self._on_app_mouse(et, event)
        return False

    def _on_app_mouse(self, et, event) -> None:
        if et == _ET_PRESS:
            self._kb_nav_active = False
            with suppress(Exception):
                self._kb_show_ring(None)
        shader_bg = self._shader_bg
        if shader_bg is None or not shader_bg.isVisible() or not shader_bg.uses_mouse:
            return
        if et == _ET_MOVE:
            clock = getattr(self, '_shader_mouse_clock', None)
            if clock is None:
                clock = self._shader_mouse_clock = QElapsedTimer()
                clock.start()
            elif clock.elapsed() < 16:
                return
            else:
                clock.restart()
            shader_bg.report_mouse_move(self.mapFromGlobal(event.globalPosition().toPoint()))
        else:
            shader_bg.report_mouse_click(self.mapFromGlobal(event.globalPosition().toPoint()))

    def show_update_overlay(self, title: str | None = None) -> None:
        self._update_overlay.show_overlay(title)

    def set_update_overlay_progress(self, downloaded: int, total: int) -> None:
        self._update_overlay.set_progress(downloaded, total)

    def set_update_overlay_indeterminate(self, title: str | None = None) -> None:
        if title is not None:
            self._update_overlay.set_title(title)
        self._update_overlay.set_indeterminate()

    def hide_update_overlay(self) -> None:
        self._update_overlay.hide_overlay()

    def closeEvent(self, event):
        with suppress(Exception):
            self._save_nav_state()
        close_to_tray = settings.close_to_tray
        has_active_downloads = (not self._force_quit) and self._has_active_downloads()
        if close_to_tray and (not self._force_quit) and (self._tray_icon is not None) and (not has_active_downloads):
            event.ignore()
            self.hide()
            return
        if has_active_downloads:
            choice = self._prompt_close_with_active_downloads()
            if choice == 'cancel':
                event.ignore()
                return
            if choice == 'tray':
                settings.close_to_tray = True
                apply_settings(close_to_tray=True)
                save_settings(settings)
                if getattr(self.settings_page, '_built', False):
                    with suppress(Exception):
                        self.settings_page._chk_close_to_tray.setChecked(True)
                if self._tray_icon is not None:
                    event.ignore()
                    self.hide()
                    return
        self._closing = True
        cancel_tools = getattr(self, '_tools_cancel', None)
        if cancel_tools is not None:
            with suppress(Exception):
                cancel_tools.set()
        controller = getattr(self, 'sailseek', None)
        if controller is not None:
            with suppress(Exception):
                controller.shutdown()
        with suppress(Exception):
            if getattr(self, '_lan_bridge', None) is not None:
                self._lan_bridge.shutdown()
        with suppress(Exception):
            self.install_coordinator.shutdown()
        with suppress(Exception):
            self.download_manager.shutdown()
        with suppress(Exception):
            update_controller.cancel_download()
        for lazy_page in (self.music_page, self.yt_page, self.tv_page, self.pc_games_page, self.tbhb_page, self.books_page):
            if lazy_page is not None:
                lazy_page.shutdown_now()
        self._shutdown_books_bridge()
        bridge, self.yt_bridge = self.yt_bridge, None
        if bridge is not None:
            with suppress(Exception):
                bridge.shutdown()
        with suppress(Exception):
            from src.core.tv.external import shutdown_external
            shutdown_external()
        from src.core.cache import cache
        cache.clear_namespace('repacks_page')
        cache.clear_namespace('repacks_details')
        cache.flush_all()
        if self._tray_icon is not None:
            self._tray_icon.hide()
        self._drop_downloads_badge()
        super().closeEvent(event)
        self.hide()
        from src.core.worker import shutdown_all_async

        def _quit():
            QApplication.quit()
        shutdown_all_async(_quit)

    def _on_settings_changed(self):
        with suppress(Exception):
            self._register_shortcuts()
        with suppress(Exception):
            self.navigationInterface.setIndicatorAnimationEnabled(animations_enabled())
        with suppress(Exception):
            view = getattr(self.stackedWidget, 'view', None)
            if view is not None:
                view.setAnimationEnabled(animations_enabled())
        with suppress(Exception):
            self._sync_optional_pages(animate=True)
        with suppress(Exception):
            if self.home_page:
                self.home_page.sync_model()
        with suppress(Exception):
            page = getattr(getattr(self, 'music_page', None), 'page', None)
            if page is not None:
                page.bar.apply_customization()
        with suppress(Exception):
            self.download_manager.set_global_limits(down_kbps=settings.speed_limit, up_kbps=settings.upload_speed_limit)
        with suppress(Exception):
            self.download_manager.set_global_port(settings.torrent_port)
        with suppress(Exception):
            seed_minutes = settings.seed_time
            for item_id in list(getattr(self.download_manager, '_items', {}).keys()):
                with suppress(Exception):
                    self.download_manager.set_torrent_settings(item_id, seed_time_limit_min=seed_minutes)

    def _remove_subinterface(self, page: QWidget | None) -> None:
        if page is None:
            return
        with suppress(Exception):
            self.navigationInterface.removeWidget(page.objectName())
        with suppress(Exception):
            self.stackedWidget.removeWidget(page)
        page.deleteLater()

    def _create_music_page(self):
        from .pages.music_page import MusicPage
        page = MusicPage()
        page.set_download_manager(self.download_manager)
        return page

    def _on_yt_ffmpeg_declined(self) -> None:
        if getattr(self.settings_page, '_built', False):
            self.settings_page._chk_youtube.setChecked(False)

    def _schedule_nav_center(self) -> None:
        timer = self.__dict__.get('_nav_center_timer')
        if timer is None:
            timer = self._nav_center_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(16)
            timer.timeout.connect(self._center_scroll_nav_items)
        if self.__dict__.get('_nav_anim_state') is not None:
            timer.start(120)
            return
        timer.start()

    def _nav_scroll_widgets(self, layout) -> list:
        widgets = []
        for i in range(layout.count()):
            item = layout.itemAt(i)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widgets.append(widget)
        return widgets

    def _center_scroll_nav_items(self) -> None:
        try:
            panel = self.navigationInterface.panel
            layout = panel.scrollLayout
        except Exception:
            logger.exception('Failed to access scrollable navigation layout')
            return
        try:
            if getattr(self, '_nav_resize_watcher', None) is None:
                self._nav_resize_watcher = _ResizeWatcher(panel, self._schedule_nav_center)
                self._nav_area_watcher = _ResizeWatcher(panel.scrollArea.viewport(), self._schedule_nav_center)
            for i in reversed(range(layout.count())):
                item = layout.itemAt(i)
                if item is not None and item.spacerItem() is not None:
                    layout.takeAt(i)
            widgets = [w for w in self._nav_scroll_widgets(layout) if not w.isHidden()]
            top = 0
            if widgets:
                spacing = max(layout.spacing(), 0)
                block = sum(max(w.height(), w.sizeHint().height()) for w in widgets) + spacing * (len(widgets) - 1)
                area = panel.scrollArea
                area_top = area.mapTo(panel, QPoint(0, 0)).y()
                free = area.viewport().height() - block
                desired = panel.height() / 2 - block / 2 - area_top - spacing
                top = int(max(0, min(desired, free)))
            if top:
                layout.insertSpacing(0, top)
            layout.addStretch(1)
        except Exception:
            logger.exception('Failed to center scrollable navigation items')

    def _nav_in_sync(self) -> bool:
        try:
            layout = self.navigationInterface.panel.scrollLayout
            shown = []
            for widget in self._nav_scroll_widgets(layout):
                for attr, flag, key, *_rest in self._OPTIONAL_PAGES:
                    if widget is getattr(self, f'_nav_{key}', None) and not widget.isHidden():
                        shown.append(key)
            desired = [k for k in nav_order()
                       if any(key == k and getattr(settings, flag) for _a, flag, key, *_r in self._OPTIONAL_PAGES)]
            return shown == desired and bool(shown)
        except Exception:
            return False

    def _nav_snapshot(self):
        if not self.isVisible():
            return None
        try:
            layout = self.navigationInterface.panel.scrollLayout
            return {w: w.pos() for w in self._nav_scroll_widgets(layout) if not w.isHidden()}
        except Exception:
            return None

    def _nav_clear_ghosts(self) -> None:
        state = self.__dict__.pop('_nav_anim_state', None)
        if state is None:
            return
        group, ghosts, widgets, layout = state
        group.stop()
        group.deleteLater()
        for ghost in ghosts:
            ghost.hide()
            ghost.deleteLater()
        for widget in widgets:
            with suppress(RuntimeError):
                widget.setGraphicsEffect(None)
        layout.setEnabled(True)
        layout.invalidate()
        layout.activate()

    def _animate_nav(self, before) -> None:
        gone = self.__dict__.pop('_nav_gone', [])
        if not animations_enabled():
            self._nav_clear_ghosts()
            QTimer.singleShot(0, self._schedule_nav_center)
            return
        if before is None:
            QTimer.singleShot(0, self._schedule_nav_center)
            QTimer.singleShot(350, self._schedule_nav_center)
            return
        try:
            self._nav_clear_ghosts()
            panel = self.navigationInterface.panel
            layout = panel.scrollLayout
            layout.activate()
            hidden_now = {g[0] for g in gone}
            now = [w for w in self._nav_scroll_widgets(layout) if not w.isHidden() and w not in hidden_now]
            removed = [(pix, pos) for _w, pix, pos in gone]
            wait = 110 if removed else 0
            jobs = []
            for widget in now:
                old = before.get(widget)
                new = widget.pos()
                if old is None:
                    jobs.append((widget, QPoint(-widget.width(), new.y()), new, 0, True))
                elif old != new:
                    jobs.append((widget, old, new, wait, False))
            if not jobs and not removed:
                return
            layout.setEnabled(False)
            group = QParallelAnimationGroup(self)
            ghosts, touched = [], []

            def track(target, start, end, delay, kind, duration, overshoot=0.0, fade=None):
                curve = QEasingCurve(kind)
                if overshoot:
                    curve.setOvershoot(overshoot)
                step = QParallelAnimationGroup()
                move = QPropertyAnimation(target, b'pos')
                move.setEasingCurve(curve)
                move.setDuration(duration)
                move.setStartValue(start)
                move.setEndValue(end)
                step.addAnimation(move)
                if fade is not None:
                    effect = QGraphicsOpacityEffect(target)
                    effect.setOpacity(fade[0])
                    target.setGraphicsEffect(effect)
                    alpha = QPropertyAnimation(effect, b'opacity')
                    alpha.setDuration(min(duration, 140))
                    alpha.setStartValue(fade[0])
                    alpha.setEndValue(fade[1])
                    step.addAnimation(alpha)
                seq = QSequentialAnimationGroup()
                if delay:
                    seq.addPause(delay)
                seq.addAnimation(step)
                group.addAnimation(seq)

            for widget, start, end, delay, fresh in jobs:
                widget.move(start)
                touched.append(widget)
                if fresh:
                    track(widget, start, end, delay, QEasingCurve.Type.OutBack, 300, 1.4, (0.0, 1.0))
                else:
                    track(widget, start, end, delay, QEasingCurve.Type.OutCubic, 260)
            for pix, pos in removed:
                ghost = _NavGhost(pix, panel.scrollWidget)
                ghost.move(pos)
                ghost.show()
                ghosts.append(ghost)
                track(ghost, pos, QPoint(-ghost.width() - 6, pos.y()), 0,
                      QEasingCurve.Type.InCubic, 190, 0.0, (1.0, 0.0))
            self._nav_anim_state = (group, ghosts, touched, layout)
            group.finished.connect(self._nav_clear_ghosts)
            group.start()
        except Exception:
            logger.exception('Failed to animate navigation items')
            self._nav_clear_ghosts()

    _OPTIONAL_PAGES = (
        ('home_page', 'minerva_enabled', 'minerva', FluentIcon.APPLICATION, 'minervaPage',
         lambda s: _make_minerva_page(s)),
        ('pc_games_page', 'pc_games_enabled', 'pc_games', FluentIcon.GAME, 'pcGamesPage',
         lambda s: LazyPage(_lazy_repacks(s), keep_alive=True, shutdown=_shutdown_repacks_page)),
        ('tbhb_page', 'tbhb_enabled', 'tbhb', FluentIcon.GLOBE, 'tbhbPage',
         lambda s: LazyPage(_lazy_tbhb(s), keep_alive=True, shutdown=_shutdown_page)),
        ('music_page', 'music_enabled', 'music', FluentIcon.MUSIC, 'musicPage',
         lambda s: LazyPage(s._create_music_page, keep_alive=True, shutdown=_shutdown_page)),
        ('books_page', 'books_enabled', 'books', FluentIcon.BOOK_SHELF, 'booksPage',
         lambda s: s._make_books_page()),
        ('yt_page', 'youtube_enabled', 'youtube', FluentIcon.PLAY, 'ytPage',
         lambda s: s._make_yt_page()),
        ('tv_page', 'tv_enabled', 'tv', FluentIcon.PROJECTOR, 'tvPageNav',
         lambda s: LazyPage(lambda: _lazy_tv(s.download_manager), keep_alive=True, shutdown=_shutdown_page)),
    )

    def _build_books_page(self):
        from .pages.books_page import BooksPage
        if self._books_manga_bridge is None:
            from src.core.books.manga.manager import MangaDownloadBridge
            self._books_manga_bridge = MangaDownloadBridge(self.download_manager, self)
        return BooksPage(self.download_manager, manga_download_bridge=self._books_manga_bridge)

    def _make_books_page(self) -> LazyPage:
        return LazyPage(
            self._build_books_page,
            keep_alive=True,
            shutdown=_shutdown_page,
        )

    def _make_yt_page(self) -> LazyPage:
        def build():
            from .pages.yt_page import YtPage
            page = YtPage(self.yt_page)
            page.set_download_bridge(self._ensure_yt_bridge())
            return page
        return LazyPage(build, keep_alive=True, shutdown=_shutdown_page,
                        on_ready=lambda page: page.ffmpeg_declined.connect(self._on_yt_ffmpeg_declined))

    def _shutdown_books_bridge(self) -> None:
        bridge, self._books_manga_bridge = self._books_manga_bridge, None
        if bridge is not None:
            try:
                bridge.shutdown()
            except Exception:
                logger.exception('Failed to shut down manga download bridge')

    def _ensure_yt_bridge(self):
        bridge = self.yt_bridge
        if bridge is None:
            from src.core.yt.job import YtDownloadBridge
            bridge = self.yt_bridge = YtDownloadBridge(self.download_manager, self)
        return bridge

    def _glide_home(self, target, start, end, kind, duration: int, overshoot: float, fade, done) -> None:
        curve = QEasingCurve(kind)
        if overshoot:
            curve.setOvershoot(overshoot)
        effect = QGraphicsOpacityEffect(target)
        effect.setOpacity(fade[0])
        target.setGraphicsEffect(effect)
        group = QParallelAnimationGroup(target)
        move = QPropertyAnimation(target, b'pos')
        move.setEasingCurve(curve)
        move.setDuration(duration)
        move.setStartValue(start)
        move.setEndValue(end)
        alpha = QPropertyAnimation(effect, b'opacity')
        alpha.setDuration(min(duration, 140))
        alpha.setStartValue(fade[0])
        alpha.setEndValue(fade[1])
        group.addAnimation(move)
        group.addAnimation(alpha)
        group.finished.connect(done)
        group.finished.connect(group.deleteLater)
        target.move(start)
        group.start()

    def _sync_home_nav(self, animate: bool = False) -> None:
        show = bool(settings.home_enabled)
        if not show and settings.start_page == 'homePage':
            settings.start_page = 'home'
            save_settings(settings)
        widget = getattr(self, '_nav_home', None)
        if widget is None or widget.isHidden() != show:
            return
        animate = animate and animations_enabled() and self.isVisible()
        panel = self.navigationInterface.panel
        pix, pos = widget.grab(), widget.pos()
        panel.setUpdatesEnabled(False)
        try:
            widget.setVisible(show)
            panel.layout().activate()
            self._center_scroll_nav_items()
            panel.scrollLayout.activate()
            end = widget.pos()
        finally:
            panel.setUpdatesEnabled(True)
        if not animate:
            return
        if show:
            self._glide_home(widget, QPoint(-widget.width(), end.y()), end,
                             QEasingCurve.Type.OutBack, 300, 1.4, (0.0, 1.0),
                             lambda: widget.setGraphicsEffect(None))
            return
        ghost = _NavGhost(pix, panel)
        ghost.move(pos)
        ghost.show()
        self._glide_home(ghost, pos, QPoint(-ghost.width() - 6, pos.y()),
                         QEasingCurve.Type.InCubic, 190, 0.0, (1.0, 0.0), ghost.deleteLater)

    def _sync_optional_pages(self, animate: bool = False) -> None:
        self._sync_home_nav(animate)
        if self._nav_in_sync():
            if getattr(self, 'home_nav_page', None) is not None:
                self.home_nav_page.on_features_changed()
            return
        snapshot = self._nav_snapshot() if animate else None
        gone = []
        for attr, flag, key, icon, object_name, build in self._OPTIONAL_PAGES:
            page, enabled = getattr(self, attr), getattr(settings, flag)
            if enabled and page is None:
                page = build(self)
                page.setObjectName(object_name)
                setattr(self, attr, page)
                setattr(self, f'_nav_{key}', self.addSubInterface(
                    page, themed_nav_icon(f'nav.{key}', icon), tr(f'nav.{key}'), position=NavigationItemPosition.SCROLL))
            elif not enabled and page is not None:
                nav_widget = getattr(self, f'_nav_{key}', None)
                if nav_widget is not None:
                    gone.append((nav_widget, nav_widget.grab(), nav_widget.pos()))
                    nav_widget.hide()
                if isinstance(page, LazyPage):
                    page.shutdown_now()
                self._remove_subinterface(page)
                setattr(self, attr, None)
                setattr(self, f'_nav_{key}', None)
                if attr == 'books_page':
                    self._shutdown_books_bridge()
        self._apply_nav_order()
        self._refresh_nav_icons()
        self._center_scroll_nav_items()
        self._nav_gone = gone
        self._animate_nav(snapshot)
        if getattr(self, 'home_nav_page', None) is not None:
            self.home_nav_page.on_features_changed()

    def _apply_nav_order(self) -> None:
        try:
            layout = self.navigationInterface.panel.scrollLayout
        except Exception:
            return
        wanted = []
        for key in nav_order():
            widget = getattr(self, f'_nav_{key}', None)
            if widget is not None:
                wanted.append(widget)
        if len(wanted) < 2:
            return
        members = set(wanted)
        slots = []
        current = []
        for i in range(layout.count()):
            item = layout.itemAt(i)
            widget = item.widget() if item is not None else None
            if widget in members:
                slots.append(i)
                current.append(widget)
        if current == wanted or len(current) != len(wanted):
            return
        for widget in current:
            layout.removeWidget(widget)
        for slot, widget in zip(slots, wanted):
            layout.insertWidget(slot, widget, 0, Qt.AlignmentFlag.AlignTop)
        layout.invalidate()

    def _on_open_data_folder(self) -> None:
        path = paths.app_data_dir
        try:
            os.makedirs(path, exist_ok=True)
            host.open_path(path)
        except Exception:
            logger.exception('Failed to open data folder %s', path)

    def _open_theme_maker_checked(self) -> None:
        if confirm_experimental_features(self):
            open_theme_maker(self)

    _FIXED_NAV = (
        ('home', 'homePage', FluentIcon.HOME),
        ('downloads', 'downloadPage', FluentIcon.DOWNLOAD),
        ('settings', 'settingsPage', FluentIcon.SETTING),
        ('about', 'aboutPage', FluentIcon.INFO),
    )

    def _nav_items(self):
        for key, route, icon in self._FIXED_NAV:
            yield getattr(self, f'_nav_{key}', None), route, key, icon
        for _attr, _flag, key, icon, *_rest in self._OPTIONAL_PAGES:
            yield getattr(self, f'_nav_{key}', None), None, key, icon

    def _refresh_nav_text(self) -> None:
        for widget, _route, key, _icon in self._nav_items():
            if widget is not None and key != 'home':
                with suppress(RuntimeError):
                    widget.setText(tr(f'nav.{key}'))
        with suppress(Exception):
            item = self.navigationInterface.widget('openDataFolder')
            if item is not None:
                item.setText(tr('nav.open_data_folder'))

    def _refresh_nav_icons(self) -> None:
        chrome = self._chrome

        def _apply(widget, slot_id, icon) -> None:
            themed = themed_nav_icon(slot_id, icon)
            with suppress(Exception):
                if widget.icon().cacheKey() == themed.cacheKey():
                    return
            widget.setIcon(themed)

        for widget, route_key, key, icon in self._nav_items():
            if widget is None:
                continue
            slot_id = f'nav.{key}'
            with suppress(Exception):
                if chrome is not None and route_key:
                    with suppress(Exception):
                        chrome.note_nav_item(route_key, slot_id, icon)
                _apply(widget, slot_id, icon)
        with suppress(Exception):
            item = self.navigationInterface.widget('openDataFolder')
            if item is not None:
                if chrome is not None:
                    with suppress(Exception):
                        chrome.note_nav_item('openDataFolder', 'nav.open_data_folder', FluentIcon.FOLDER)
                _apply(item, 'nav.open_data_folder', FluentIcon.FOLDER)
        with suppress(Exception):
            if chrome is not None:
                chrome.refresh_nav()

    def _ordered_pages(self) -> list:
        pages = []
        attr_by_key = {key: attr for attr, _flag, key, *_rest in self._OPTIONAL_PAGES}
        optional = [attr_by_key[key] for key in nav_order() if key in attr_by_key]
        head = ('home_nav_page',) if settings.home_enabled else ()
        for attr in (*head, *optional, 'download_page', 'settings_page', 'about_page'):
            try:
                page = getattr(self, attr, None)
            except Exception:
                page = None
            if page is not None:
                pages.append(page)
        return pages

    def _page_by_object_name(self, name: str):
        if not name:
            return None
        for page in self._ordered_pages():
            try:
                if page.objectName() == name:
                    return page
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
                continue
        return None

    def start_page_choices(self) -> list[tuple[str, str]]:
        labels = {
            'homePage': tr('nav.home'),
            'downloadPage': tr('nav.downloads'),
            'settingsPage': tr('nav.settings'),
            'aboutPage': tr('nav.about'),
            'minervaPage': tr('nav.minerva'),
            'pcGamesPage': tr('nav.pc_games'),
            'tbhbPage': tr('nav.tbhb'),
            'musicPage': tr('nav.music'),
            'booksPage': tr('nav.books'),
            'ytPage': tr('nav.youtube'),
            'tvPageNav': tr('nav.tv'),
        }
        default = (tr('settings.start_page_default') if settings.home_enabled
                   else tr('settings.start_page_default_first'))
        choices = [('home', default),
                   ('last', tr('settings.start_page_last'))]
        seen = {key for key, _label in choices}
        for page in self._ordered_pages():
            name = page.objectName()
            if not name or name in seen:
                continue
            seen.add(name)
            choices.append((name, labels.get(name, name)))
        return choices

    def _on_nav_mode_changed(self, mode) -> None:
        collapsed = mode not in (NavigationDisplayMode.EXPAND, NavigationDisplayMode.MENU)
        if collapsed == bool(settings.nav_collapsed):
            return
        settings.nav_collapsed = collapsed
        with suppress(Exception):
            save_settings(settings)

    def _capture_nav_state(self) -> tuple[str, dict]:
        try:
            current = self.stackedWidget.currentWidget()
        except Exception:
            return '', {}
        if current is None:
            return '', {}
        name = current.objectName() or ''
        inner = current.page if isinstance(current, LazyPage) else current
        fn = getattr(inner, 'nav_state', None) if inner is not None else None
        if not callable(fn):
            return name, {}
        try:
            state = fn()
        except Exception:
            logger.debug('nav_state failed for %s', name, exc_info=True)
            return name, {}
        return name, state if isinstance(state, dict) else {}

    def _schedule_nav_state_save(self) -> None:
        timer = getattr(self, '_nav_state_timer', None)
        if timer is not None:
            timer.start()

    def _save_nav_state(self) -> None:
        timer = getattr(self, '_nav_state_timer', None)
        if timer is not None:
            timer.stop()
        changed = False
        with suppress(Exception):
            panel = self.navigationInterface.panel
            collapsed = panel.displayMode not in (NavigationDisplayMode.EXPAND, NavigationDisplayMode.MENU)
            if collapsed != bool(settings.nav_collapsed):
                settings.nav_collapsed = collapsed
                changed = True
        name, state = self._capture_nav_state()
        if name and (name != settings.last_page or state != settings.last_route):
            settings.last_page = name
            settings.last_route = state
            changed = True
        if changed:
            with suppress(Exception):
                save_settings(settings)

    def _restore_startup_page(self) -> None:
        want = str(settings.start_page or 'home')
        state: dict = {}
        name = ''
        if want == 'last':
            name = str(settings.last_page or '')
            if isinstance(settings.last_route, dict):
                state = settings.last_route
        elif want != 'home':
            name = want
        target = self._page_by_object_name(name) if name else None
        if target is None:
            target = next(iter(self._ordered_pages()), self.home_nav_page)
            state = {}
        self.switchTo(target)
        if not state:
            return
        if isinstance(target, LazyPage):
            target.call_when_ready('restore_nav_state', state)
        else:
            QTimer.singleShot(0, lambda: self._apply_restore_state(target, state))

    def _apply_restore_state(self, page, state: dict) -> None:
        fn = getattr(page, 'restore_nav_state', None)
        if not callable(fn):
            return
        try:
            fn(state)
        except Exception:
            logger.exception('Failed to restore navigation state')

    def _init_keyboard_shortcuts(self) -> None:
        self._fixed_shortcuts = []

        def _add(key, handler):
            try:
                sc = QShortcut(QKeySequence(key), self)
                sc.setContext(Qt.ShortcutContext.WindowShortcut)
                sc.activated.connect(handler)
                self._fixed_shortcuts.append(sc)
            except Exception:
                logger.exception('Failed to register shortcut %s', key)

        _add('Alt+Left', lambda: self._cycle_page(-1))
        _add('Alt+Right', lambda: self._cycle_page(1))
        _add('F5', self._refresh_current_page)
        _add('F1', self._show_shortcuts_dialog)
        self._register_shortcuts()

    def _sailseek_signature(self, mapping: dict) -> tuple:
        names = sorted(n for n in dir(settings) if n.startswith('sailseek'))
        return (mapping.get('sailseek'), *((n, repr(getattr(settings, n, None))) for n in names))

    def _register_shortcuts(self) -> None:
        mapping = shortcut_map()
        page_sig = tuple((action_id, mapping[action_id]) for action_id, *_rest in SHORTCUT_DEFAULTS
                         if action_id != 'sailseek')
        if page_sig != self.__dict__.get('_page_shortcut_sig') or not self.__dict__.get('_page_shortcuts'):
            self._page_shortcut_sig = page_sig
            for sc in self.__dict__.get('_page_shortcuts') or []:
                with suppress(Exception):
                    sc.setEnabled(False)
                    sc.deleteLater()
            self._page_shortcuts = []
            for action_id, _default, _label, attr in SHORTCUT_DEFAULTS:
                if action_id == 'sailseek':
                    continue
                key = mapping[action_id]
                try:
                    handler = self._go_back_history if attr is None else partial(self._goto_shortcut_page, attr)
                    sc = QShortcut(QKeySequence(key), self)
                    sc.setContext(Qt.ShortcutContext.WindowShortcut)
                    sc.activated.connect(handler)
                    self._page_shortcuts.append(sc)
                except Exception:
                    logger.exception('Failed to register shortcut %s', key)
        controller = getattr(self, 'sailseek', None)
        signature = self._sailseek_signature(mapping)
        if controller is not None and signature != self.__dict__.get('_sailseek_sig'):
            self._sailseek_sig = signature
            with suppress(Exception):
                controller.apply_settings()

    def _set_page_shortcuts_enabled(self, enabled: bool) -> None:
        shortcuts = list(getattr(self, '_fixed_shortcuts', None) or [])
        shortcuts.extend(getattr(self, '_page_shortcuts', None) or [])
        theme_shortcut = getattr(self, '_theme_maker_shortcut', None)
        if theme_shortcut is not None:
            shortcuts.append(theme_shortcut)
        for sc in shortcuts:
            with suppress(Exception):
                sc.setEnabled(bool(enabled))
        controller = getattr(self, 'sailseek', None)
        if controller is not None:
            with suppress(Exception):
                controller.set_suspended(not enabled)

    @staticmethod
    def _focused_in_text_edit() -> bool:
        try:
            return isinstance(QApplication.focusWidget(), (QLineEdit, QTextEdit, QPlainTextEdit, QComboBox))
        except Exception:
            return False

    def _goto_shortcut_page(self, attr: str) -> None:
        if self._focused_in_text_edit():
            return
        try:
            page = self._live_page(attr)
        except Exception:
            return
        if page is None:
            return
        with suppress(Exception):
            self.switchTo(page)

    def _prune_history(self) -> list:
        try:
            stacked = self.stackedWidget
        except Exception:
            return []
        kept = []
        for widget in getattr(self, '_nav_history', None) or []:
            try:
                if widget is not None and _qt_is_valid(widget) and stacked.indexOf(widget) >= 0:
                    kept.append(widget)
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
                continue
        self._nav_history = kept[-50:]
        return self._nav_history

    def _record_nav_history(self, _index: int = 0) -> None:
        try:
            current = self.stackedWidget.currentWidget()
        except Exception:
            return
        if current is None:
            return
        hist = self._prune_history()
        if not hist or hist[-1] is not current:
            hist.append(current)
            self._nav_history = hist[-50:]

    def _go_back_history(self) -> None:
        if self._focused_in_text_edit():
            return
        hist = self._prune_history()
        try:
            current = self.stackedWidget.currentWidget()
        except Exception:
            return
        while hist and hist[-1] is current:
            hist.pop()
        if not hist:
            return
        target = hist.pop()
        self._nav_history = hist
        with suppress(Exception):
            self.switchTo(target)

    def _cycle_page(self, delta: int) -> None:
        pages = self._ordered_pages()
        if not pages:
            return
        try:
            current = self.stackedWidget.currentWidget()
        except Exception:
            return
        start = pages.index(current) if current in pages else (0 if delta > 0 else len(pages) - 1)
        with suppress(Exception):
            self.switchTo(pages[(start + delta) % len(pages)])

    def _refresh_current_page(self) -> None:
        try:
            current = self.stackedWidget.currentWidget()
        except Exception:
            return
        target = current
        with suppress(Exception):
            inner = getattr(current, 'page', None)
            if inner is not None:
                target = inner
        for name in ('refresh', 'on_features_changed'):
            fn = getattr(target, name, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    logger.exception('Page refresh shortcut failed')
                return

    def _handle_nav_arrow_key(self, obj, event) -> bool:
        key = event.key()
        if key not in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            return False
        try:
            nav = self.navigationInterface
            if nav is None or not nav.isAncestorOf(obj):
                return False
        except Exception:
            return False
        self._cycle_page(-1 if key == Qt.Key.Key_Up else 1)
        return True

    @staticmethod
    def _kb_native_input(widget) -> bool:
        try:
            return isinstance(widget, (QAbstractItemView, QAbstractScrollArea, QAbstractSpinBox,
                                       QComboBox, QDial, QLineEdit, QPlainTextEdit, QSlider,
                                       QTextEdit))
        except Exception:
            return False

    @staticmethod
    def _is_kb_card(widget) -> bool:
        if not isinstance(widget, QWidget):
            return False
        try:
            if not widget.isEnabled() or not widget.isVisible():
                return False
        except RuntimeError:
            return False
        if getattr(widget, '_pirachest_no_kb_nav', False):
            return False
        if getattr(widget, '_pirachest_kb_card', False):
            return True
        name = type(widget).__name__
        if name.endswith(('Card', 'Tile', 'Row')):
            return True
        with suppress(Exception):
            if isinstance(widget, CardWidget):
                return True
        return False

    @staticmethod
    def _kb_center(widget):
        r = widget.rect()
        tl = widget.mapToGlobal(r.topLeft())
        return (tl.x() + r.width() / 2.0, tl.y() + r.height() / 2.0)

    @staticmethod
    def _kb_order_point(widget):
        x, y = MainWindow._kb_center(widget)
        child = widget
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, QAbstractScrollArea):
                with suppress(Exception):
                    if child is parent.viewport():
                        x += parent.horizontalScrollBar().value()
                        y += parent.verticalScrollBar().value()
            child = parent
            parent = parent.parentWidget()
        return (x, y)

    def _kb_cards(self, focus):
        try:
            root = self.stackedWidget.currentWidget()
        except Exception:
            root = None
        if root is None:
            root = focus
        if root is None:
            return [], None

        scroll, w = None, focus
        while w is not None:
            if isinstance(w, QAbstractScrollArea):
                scroll = w
            w = w.parentWidget()
        if scroll is None:

            biggest = 0
            for area in root.findChildren(QAbstractScrollArea):
                try:
                    vp = area.viewport()
                    size = vp.width() * vp.height()
                except Exception:
                    logger.debug('Ignored exception', exc_info=True)
                    continue
                if size > biggest:
                    biggest, scroll = size, area

        viewport = None
        bounds = root
        if scroll is not None:
            try:
                viewport = scroll.viewport()
                bounds = scroll.widget() or root
            except Exception:
                viewport = None
        try:
            found = bounds.findChildren(QWidget)
        except Exception:
            return [], scroll
        cards = []
        for candidate in found:
            if not self._is_kb_card(candidate):
                continue
            if viewport is not None and not viewport.isAncestorOf(candidate):
                continue
            if self._kb_is_clipped(candidate, bounds):
                continue
            cards.append(candidate)
        if len(cards) > 1 and len(cards) < 500:

            cards = [c for c in cards if not any(o is not c and c.isAncestorOf(o) for o in cards)]
        for card in cards:

            with suppress(Exception):
                if card.focusPolicy() == Qt.FocusPolicy.NoFocus:
                    card.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return cards, scroll

    @staticmethod
    def _kb_is_clipped(widget, bounds) -> bool:
        w = widget
        while w is not None and w is not bounds:
            try:
                if w.height() <= 1:
                    return True
            except RuntimeError:
                return True
            w = w.parentWidget()
        return False

    @staticmethod
    def _kb_owns_arrows(widget) -> bool:
        w = widget if isinstance(widget, QWidget) else None
        while isinstance(w, QWidget):
            if getattr(w, '_pirachest_owns_arrows', False):
                return True
            w = w.parentWidget()
        return False

    @staticmethod
    def _kb_is_stop(widget) -> bool:
        if not isinstance(widget, QWidget):
            return False
        try:
            if not widget.isEnabled() or not widget.isVisible():
                return False
        except RuntimeError:
            return False
        if getattr(widget, '_pirachest_no_kb_nav', False):
            return False
        if type(widget).__name__ in _KB_DECORATIVE:
            return False
        if MainWindow._kb_in_scroll_chrome(widget):
            return False
        if isinstance(widget, QAbstractItemView):
            stoppable = True
        elif isinstance(widget, QAbstractScrollArea):
            stoppable = False
        else:
            stoppable = widget.focusPolicy() != Qt.FocusPolicy.NoFocus or MainWindow._is_kb_card(widget)
            if not stoppable and isinstance(widget, QAbstractButton):

                try:
                    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                    stoppable = True
                except Exception:
                    stoppable = False
        if not stoppable:
            return False
        return not MainWindow._kb_is_clipped(widget, None)

    @staticmethod
    def _kb_in_scroll_chrome(widget) -> bool:
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollBar) or 'ScrollBar' in type(parent).__name__:
                return True
            parent = parent.parentWidget()
        return False

    @staticmethod
    def _kb_reading_order(items: list) -> list:
        points = [(MainWindow._kb_order_point(w), w) for w in items]
        points.sort(key=lambda p: p[0][1])
        rows = []
        for (cx, cy), widget in points:
            height = max(widget.height(), 1)
            if rows:
                tolerance = max(16, min(height, rows[-1][1]) // 2)
                if abs(cy - rows[-1][0]) <= tolerance:
                    rows[-1][2].append((cx, widget))
                    continue
            rows.append([cy, height, [(cx, widget)]])
        ordered = []
        for _anchor, _height, entries in rows:
            entries.sort(key=lambda e: e[0])
            ordered.extend(widget for _cx, widget in entries)
        return ordered

    def _kb_tab_stops(self) -> list:
        try:
            found = self.findChildren(QWidget)
        except Exception:
            return []
        nav = getattr(self, 'navigationInterface', None)
        stops = []
        for w in found:
            try:
                in_rail = nav is not None and nav.isAncestorOf(w)
            except Exception:
                in_rail = False
            if in_rail and w.focusPolicy() == Qt.FocusPolicy.NoFocus and \
                    'Arrow' not in type(w).__name__ and \
                    (isinstance(w, QAbstractButton) or hasattr(w, 'clicked')):

                with suppress(Exception):
                    w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            if self._kb_is_stop(w):
                stops.append(w)
        if not stops:
            return []
        pool = set(stops)
        drop = set()
        for w in stops:
            parent = w.parentWidget()
            while parent is not None:
                if parent in pool:
                    drop.add(parent)
                parent = parent.parentWidget()
        stops = [w for w in stops if w not in drop]
        rail, body = [], []
        for w in stops:
            try:
                in_rail = nav is not None and nav.isAncestorOf(w)
            except Exception:
                in_rail = False
            (rail if in_rail else body).append(w)
        rail.sort(key=lambda w: self._kb_center(w)[1])
        return rail + self._kb_reading_order(body)

    def _kb_nearest_stop(self, stops: list, focus):
        if not isinstance(focus, QWidget) or focus.window() is not self:
            return stops[0]
        point = self._kb_order_point(focus)
        best, best_d = None, None
        for widget in stops:
            cx, cy = self._kb_order_point(widget)
            d = (cx - point[0]) ** 2 + (cy - point[1]) ** 2
            if best_d is None or d < best_d:
                best, best_d = widget, d
        return best

    def _kb_tab(self, backwards: bool) -> bool:
        stops = self._kb_tab_stops()
        if not stops:
            return False
        focus = self.focusWidget()
        target = None
        if isinstance(focus, QWidget):
            try:
                index = stops.index(focus)
            except ValueError:
                index = -1
            if index >= 0:
                target = stops[(index + (-1 if backwards else 1)) % len(stops)]
            else:
                target = self._kb_nearest_stop(stops, focus)
        else:
            target = stops[-1] if backwards else stops[0]
        if target is None or target is focus:
            return False
        self._kb_focus_widget(target, None)
        return True

    def _kb_main_scroll(self):
        try:
            root = self.stackedWidget.currentWidget()
        except Exception:
            root = None
        if root is None:
            return None
        best, best_size = None, 0
        for area in root.findChildren(QAbstractScrollArea):
            try:
                vp = area.viewport()
                size = vp.width() * vp.height()
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
                continue
            if size > best_size:
                best, best_size = area, size
        return best

    def _kb_scroll_step(self, key) -> bool:
        areas, seen = [], set()

        def _add(area):
            if area is not None and id(area) not in seen:
                seen.add(id(area))
                areas.append(area)

        w = self.focusWidget()
        while w is not None:
            if isinstance(w, QAbstractScrollArea):
                _add(w)
            w = w.parentWidget()
        _add(self._kb_main_scroll())
        for area in areas:
            try:
                viewport = area.viewport()
                vertical, horizontal = area.verticalScrollBar(), area.horizontalScrollBar()
                if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                    if vertical.maximum() <= vertical.minimum():
                        continue
                    step = max(80, viewport.height() // 2)
                    if not self._kb_set_bar(vertical, vertical.value() + step * (-1 if key == Qt.Key.Key_Up else 1)):
                        continue
                else:
                    if horizontal.maximum() <= horizontal.minimum():
                        continue
                    step = max(80, viewport.width() * 2 // 3)
                    if not self._kb_set_bar(horizontal, horizontal.value() + step * (-1 if key == Qt.Key.Key_Left else 1)):
                        continue
                return True
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
                continue
        return False

    def _kb_scroll_key(self, key) -> bool:
        scroll = self._kb_main_scroll()
        if scroll is None:
            return False
        try:
            bar = scroll.verticalScrollBar()
            viewport = scroll.viewport()
            if bar.maximum() <= bar.minimum():
                return False
            if key == Qt.Key.Key_PageDown:
                self._kb_set_bar(bar, bar.value() + viewport.height() - 48)
            elif key == Qt.Key.Key_PageUp:
                self._kb_set_bar(bar, bar.value() - viewport.height() + 48)
            elif key == Qt.Key.Key_Home:
                self._kb_set_bar(bar, bar.minimum())
            elif key == Qt.Key.Key_End:
                self._kb_set_bar(bar, bar.maximum())
            return True
        except Exception:
            return False

    @staticmethod
    def _kb_pick(cards, point, key):
        dx = {Qt.Key.Key_Left: -1.0, Qt.Key.Key_Right: 1.0}.get(key, 0.0)
        dy = {Qt.Key.Key_Up: -1.0, Qt.Key.Key_Down: 1.0}.get(key, 0.0)
        best, best_score = None, None
        for card in cards:
            cx, cy = MainWindow._kb_order_point(card)
            vx, vy = cx - point[0], cy - point[1]
            primary = vx * dx + vy * dy
            if primary <= 1.0:
                continue
            secondary = abs(vx * dy + vy * dx)
            score = primary + secondary * 3.0
            if best_score is None or score < best_score:
                best, best_score = card, score
        return best

    @staticmethod
    def _kb_set_bar(bar, value) -> bool:
        try:
            value = int(round(value))
            value = max(bar.minimum(), min(bar.maximum(), value))
            if value == bar.value():
                return False
            bar.setValue(value, useAni=False)
        except TypeError:
            try:
                bar.setValue(value)
            except Exception:
                return False
        except Exception:
            return False
        return True

    @staticmethod
    def _kb_reveal_axis(bar, lo: int, hi: int, extent: int, margin: int) -> None:
        if hi - lo >= extent:
            delta = (lo + hi - extent) * 0.5
        elif lo < margin:
            delta = lo - margin
        elif hi > extent - margin:
            delta = hi - extent + margin
        else:
            return
        MainWindow._kb_set_bar(bar, bar.value() + delta)

    @staticmethod
    def _kb_reveal(area, top, bottom) -> None:
        try:
            vp = area.viewport()
            tl = vp.mapFromGlobal(top)
            br = vp.mapFromGlobal(bottom)
            vw, vh = vp.width(), vp.height()
            hbar, vbar = area.horizontalScrollBar(), area.verticalScrollBar()
        except Exception:
            return
        MainWindow._kb_reveal_axis(hbar, tl.x(), br.x(), vw, min(48, max(8, vw // 5)))
        MainWindow._kb_reveal_axis(vbar, tl.y(), br.y(), vh, min(48, max(8, vh // 5)))

    @staticmethod
    def _kb_scroll_into_view(widget, scroll=None) -> None:
        try:
            top = widget.mapToGlobal(widget.rect().topLeft())
            bottom = widget.mapToGlobal(widget.rect().bottomRight())
        except RuntimeError:
            return
        seen = set()
        w = widget
        while w is not None:
            if isinstance(w, QAbstractScrollArea):
                seen.add(id(w))
                MainWindow._kb_reveal(w, top, bottom)
            w = w.parentWidget()
        if scroll is not None and id(scroll) not in seen:
            MainWindow._kb_reveal(scroll, top, bottom)

    def _kb_focus_widget(self, widget, scroll=None) -> None:
        with suppress(Exception):
            if widget.focusPolicy() == Qt.FocusPolicy.NoFocus:
                widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._kb_nav_active = True
        with suppress(Exception):
            widget.setFocus(Qt.FocusReason.TabFocusReason)
        self._kb_scroll_into_view(widget, scroll)

    @staticmethod
    def _kb_activate(widget) -> None:
        audible = isinstance(widget, QAbstractButton) or hasattr(widget, 'clicked')
        if not audible:
            get_sound_manager().play('click')

        target = widget
        primary = widget if isinstance(widget, QAbstractButton) else None
        if primary is None and callable(getattr(widget, 'click', None)):
            primary = widget
        if primary is None:

            for attr in ('switchButton', 'expandButton', 'button'):
                child = getattr(widget, attr, None)
                if child is None:
                    continue
                target = child
                if callable(getattr(child, 'click', None)):
                    primary = child
                    break
                if hasattr(child, 'isChecked') and callable(getattr(child, 'setChecked', None)):

                    try:
                        child.setChecked(not child.isChecked())
                    except Exception:
                        logger.exception('Keyboard activation failed')
                    return
                break
        if primary is not None:
            with suppress(Exception):
                primary.click()
                return
        try:
            center = QPointF(target.rect().center())
            press = QMouseEvent(QEvent.Type.MouseButtonPress, center, center,
                                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier)
            release = QMouseEvent(QEvent.Type.MouseButtonRelease, center, center,
                                  Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                  Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(target, press)
            QApplication.sendEvent(target, release)
        except Exception:
            logger.exception('Keyboard activation failed')

    @staticmethod
    def _kb_set_hover(widget, value: bool) -> None:
        with suppress(Exception):
            if hasattr(widget, 'isHover') and hasattr(widget, '_updateBackgroundColor'):
                widget.isHover = bool(value)
                widget._updateBackgroundColor()

    def _kb_show_ring(self, card) -> None:
        host = getattr(self, '_kb_ring_host', None)
        if host is not None and host is not card:
            with suppress(RuntimeError):
                self._kb_set_hover(host, host.underMouse())
                ring = getattr(host, '_kb_ring', None)
                if ring is not None:
                    ring.hide()
        self._kb_ring_host = card
        if card is None:
            return
        ring = getattr(card, '_kb_ring', None)
        if ring is None:
            try:
                ring = _KeyboardFocusRing(card)
                card._kb_ring = ring
            except Exception:
                return
        with suppress(RuntimeError):
            ring.setGeometry(card.rect())
            ring.show()
            ring.raise_()
            self._kb_set_hover(card, True)

    def _on_kb_focus_in(self, obj) -> None:
        if not getattr(self, '_kb_nav_active', False) or not isinstance(obj, QWidget):
            return
        try:
            if obj.window() is not self:
                return
        except Exception:
            return
        target = obj if self._kb_is_stop(obj) else None
        self._kb_show_ring(target)
        if target is not None and target is not getattr(self, '_kb_last_focus', None):
            get_sound_manager().play('hover')
        self._kb_last_focus = obj

    def _handle_card_nav_key(self, obj, event) -> bool:
        key = event.key()
        mods = event.modifiers()
        arrows = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down)
        enter_keys = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)
        scroll_keys = (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_End)
        is_tab = key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)

        focus = self.focusWidget()
        if not isinstance(focus, QWidget):
            focus = obj if isinstance(obj, QWidget) else None
        if focus is None:
            return False
        try:
            if focus.window() is not self:
                return False
        except Exception:
            return False
        if key in arrows and self._kb_owns_arrows(focus):
            return False
        try:
            nav = self.navigationInterface
            in_nav = nav is not None and nav.isAncestorOf(focus)
        except Exception:
            in_nav = False
        if in_nav and key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            return True
        with suppress(Exception):
            if focus.isKeyboardGrabber():
                return False

        if is_tab:
            if mods & ~Qt.KeyboardModifier.ShiftModifier:
                return False
            backwards = key == Qt.Key.Key_Backtab or bool(mods & Qt.KeyboardModifier.ShiftModifier)
            return self._kb_tab(backwards)

        if mods not in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier):
            return False
        if key in scroll_keys:
            if self._focused_in_text_edit() or self._kb_native_input(focus):
                return False
            return self._kb_scroll_key(key)
        if key not in arrows and key not in enter_keys:
            return False
        if self._focused_in_text_edit() or self._kb_native_input(focus):
            return False

        if key in enter_keys:
            if not (self._is_kb_card(focus) or callable(getattr(focus, 'click', None))):
                return False
            self._kb_activate(focus)
            return True

        cards, scroll = self._kb_cards(focus)
        if not cards:
            return False
        on_card = self._is_kb_card(focus)
        point = self._kb_order_point(focus)
        target = self._kb_pick([c for c in cards if c is not focus] if on_card else cards, point, key)
        if target is None:
            if not on_card:
                return False

            return self._kb_scroll_step(key)
        self._kb_focus_widget(target, scroll)
        return True

    def _show_shortcuts_dialog(self) -> None:
        if getattr(self, '_shortcuts_dialog_open', False):
            return
        try:
            box = MessageBoxBase(self)
            self._shortcuts_dialog_open = True
            box.titleLabel = StrongBodyLabel(tr('app.shortcuts_title'), box)
            box.viewLayout.addWidget(box.titleLabel)
            mapping = shortcut_map()
            labels = {aid: label for aid, _key, label, _attr in SHORTCUT_DEFAULTS}
            rows = [(mapping[aid].replace('+', ' + '), labels[aid]) for aid in mapping]
            rows += [
                ('Tab / Shift + Tab', tr('app.shortcuts_tab')),
                (tr('app.shortcuts_key_arrows'), tr('app.shortcuts_arrows')),
                ('Enter / Space', tr('app.shortcuts_open')),
                ('PageUp / PageDown / Home / End', tr('app.shortcuts_scroll')),
                ('Up / Down', tr('app.shortcuts_nav_arrows')),
                ('Alt + Left / Right', tr('app.shortcuts_cycle')),
                ('Esc', tr('app.shortcuts_back')),
                ('F5', tr('app.shortcuts_refresh')),
                ('F1', tr('app.shortcuts_help')),
            ]
            for keys, desc in rows:
                row = QHBoxLayout()
                key_lbl = StrongBodyLabel(keys, box)
                desc_lbl = BodyLabel(desc, box)
                desc_lbl.setWordWrap(True)
                row.addWidget(key_lbl)
                row.addWidget(desc_lbl, 1)
                box.viewLayout.addLayout(row)
            box.yesButton.setText(tr('app.close'))
            box.hideCancelButton()
            box.widget.setMinimumWidth(420)
            box.exec()
        except Exception:
            logger.exception('Failed to show shortcuts dialog')
        finally:
            self._shortcuts_dialog_open = False

    def _load_filters(self):
        if self.home_page is None:
            return
        with suppress(Exception):
            self.home_page.refresh_filters()
        with suppress(Exception):
            self.home_page.sync_model()

    def _auto_sync(self):
        if self.home_page is None:
            return
        if settings.sync_prompt_shown:
            return
        from src.core.minerva import database as db
        try:
            count = db.count_roms()
        except Exception:
            count = 0
        if count != 0:
            return
        settings.sync_prompt_shown = True
        with suppress(Exception):
            save_settings(settings)
        card = SyncPromptCard(self)
        card.sync_requested.connect(self.home_page.run_sync)
        card.show_anchored(self)

    def _check_vyla_on_startup(self):
        if not settings.tv_vyla_enabled:
            return
        from src.core import net, worker
        root = os.path.join(paths.app_data_dir, 'vyla')
        fn = net.install_vyla if settings.tv_vyla_auto_update else net.check_vyla
        done = None if settings.tv_vyla_auto_update else self._on_vyla_checked
        worker.submit(partial(fn, root), on_done=done, on_error=self._on_vyla_error)

    def _on_vyla_checked(self, version):
        mute = os.path.join(paths.app_data_dir, 'vyla', 'no_update_prompt')
        if not version or settings.tv_vyla_auto_update or os.path.exists(mute):
            return
        box = MessageBox(
            tr('vyla.update_title'),
            tr('vyla.update_body') + f' {version}',
            self)
        box.yesButton.setText(tr('vyla.update_now'))
        box.cancelButton.setText(tr('vyla.update_later'))
        chk = CheckBox(tr('disclaimer.never_show'), box)
        box.textLayout.addWidget(chk)
        accepted = box.exec()
        if chk.isChecked():
            with suppress(OSError):
                os.makedirs(os.path.dirname(mute), exist_ok=True)
                open(mute, 'w').close()
        if not accepted:
            return
        from src.core import net, worker
        root = os.path.join(paths.app_data_dir, 'vyla')
        worker.submit(partial(net.install_vyla, root), on_done=self._on_vyla_installed, on_error=self._on_vyla_error)

    def _on_vyla_installed(self, version):
        InfoBar.success(title=tr('vyla.updated'), content=str(version), position=InfoBarPosition.TOP_RIGHT, duration=3500, parent=self)

    def _on_vyla_error(self, error):
        logger.warning('Vyla SDK check or update failed: %s', error)

    def _check_update_on_startup(self):
        if not settings.auto_check_updates:
            return
        update_controller.disconnect_listeners()
        update_controller.check_finished.connect(self._on_startup_update_check_done)
        update_controller.check()

    def _on_startup_update_check_done(self, result):
        if result is None:
            return
        if settings.skip_update_tag == result['tag']:
            return
        choice = show_update_dialog(self, result, allow_skip=True)
        if choice != 'update':
            return
        update_controller.disconnect_listeners()
        update_controller.download_progress.connect(self._on_startup_update_download_progress)
        update_controller.download_finished.connect(self._on_startup_update_download_finished)
        update_controller.download_error.connect(self._on_startup_update_download_error)
        self.show_update_overlay(tr('update.downloading'))
        update_controller.download(result)

    def _on_startup_update_download_progress(self, downloaded: int, total: int):
        self.set_update_overlay_progress(downloaded, total)

    def _on_startup_update_download_finished(self, path: str):
        self.set_update_overlay_indeterminate(tr('update.restarting'))
        try:
            update_controller.apply_and_restart(path, self)
        except Exception:
            logger.exception('Failed to apply update')
            self.hide_update_overlay()
            InfoBar.error(title=tr('update.failed'), content='', orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP_RIGHT, duration=3500, parent=self)

    def _on_startup_update_download_error(self, msg: str):
        self.hide_update_overlay()
        InfoBar.error(title=tr('update.download_failed'), content=msg, orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP_RIGHT, duration=3500, parent=self)

class SyncPromptCard(CardWidget):
    sync_requested = Signal()
    dismissed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(360)

        self.setBorderRadius(8)
        self.setBackgroundColor(QColor(palette()['dialog_bg']))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.setSpacing(10)
        icon = IconWidget(themed_icon('app.sync_prompt_info', FluentIcon.INFO), self)
        icon.setFixedSize(20, 20)
        header.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
        self._title_lbl = StrongBodyLabel('')
        header.addWidget(self._title_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        self._close_btn = TransparentToolButton(themed_icon('app.sync_prompt_close', FluentIcon.CLOSE), self)
        apply_tool_button_theme(self._close_btn)
        self._close_btn.setFixedSize(26, 26)
        self._close_btn.setIconSize(QSize(11, 11))
        self._close_btn.clicked.connect(self._on_close)
        header.addWidget(self._close_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(header)
        self._body_lbl = BodyLabel('')
        self._body_lbl.setWordWrap(True)
        layout.addWidget(self._body_lbl)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)
        self._sync_btn = PrimaryPushButton('')
        self._sync_btn.setFixedHeight(30)
        self._sync_btn.clicked.connect(self._on_sync_clicked)
        btn_row.addWidget(self._sync_btn)
        layout.addLayout(btn_row)
        self._apply_locale()
        register_locale_refresh(self, self._apply_locale)

    def _apply_locale(self):
        self._title_lbl.setText(tr('rom_index.empty_title'))
        self._body_lbl.setText(tr('rom_index.empty_content'))
        self._sync_btn.setText(tr('rom_index.sync_now'))

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dialog_gradient(QRectF(self.rect())))
        painter.drawRoundedRect(QRectF(self.rect()), 8, 8)

    def _normalBackgroundColor(self):
        return QColor(palette()['dialog_bg'])

    def _hoverBackgroundColor(self):
        return self._normalBackgroundColor()

    def _pressedBackgroundColor(self):
        return self._normalBackgroundColor()

    def _on_close(self):
        self.dismissed.emit()
        self._fade_out()

    def _on_sync_clicked(self):
        self.sync_requested.emit()
        self._fade_out()

    def _fade_out(self):
        if not animations_enabled():
            for anim in getattr(self, '_entry_anims', ()):
                with suppress(Exception):
                    anim.stop()
            self.hide()
            self.deleteLater()
            return
        effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b'opacity', self)
        anim.setDuration(160)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.finished.connect(self.deleteLater)
        anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        self._fade_anim = anim

    def show_anchored(self, window: QWidget, margin: int=20, top: int=50) -> None:
        self.adjustSize()
        start_x = window.width() - self.width() - margin
        end_x = start_x
        self.move(start_x, top - 24)
        self.show()
        self.raise_()
        play_popout_sfx('info')
        if not animations_enabled():
            self.setWindowOpacity(1.0)
            self.move(end_x, top)
            return
        self.setWindowOpacity(0.0)
        pos_anim = QPropertyAnimation(self, b'pos', self)
        pos_anim.setDuration(220)
        pos_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        pos_anim.setStartValue(QPoint(start_x, top - 24))
        pos_anim.setEndValue(QPoint(end_x, top))
        opacity_anim = QPropertyAnimation(self, b'windowOpacity', self)
        opacity_anim.setDuration(220)
        opacity_anim.setStartValue(0.0)
        opacity_anim.setEndValue(1.0)
        pos_anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        opacity_anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        self._entry_anims = (pos_anim, opacity_anim)


class _ThemePickerDialog(MessageBoxBase):

    def __init__(self, parent, current: str):
        super().__init__(parent)
        from PySide6.QtWidgets import QListWidget, QListWidgetItem
        self._window, self._current = parent, current
        self.widget.setMinimumWidth(380)
        self.viewLayout.addWidget(SubtitleLabel(tr('settings.theme_choose')))
        self.viewLayout.addSpacing(8)
        self._list = QListWidget()
        self._list.setMinimumHeight(260)
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setStyleSheet(
            'QListWidget{background:transparent;border:none;outline:none;}'
            'QListWidget::item{padding:9px 12px;border-radius:6px;}')
        entries = [('dark', tr('settings.theme_dark')), ('light', tr('settings.theme_light'))]
        for pid in all_preset_ids():
            meta = preset_meta(pid)
            if meta is not None:
                label = getattr(meta, 'name', None) or getattr(meta, 'title', None) or str(pid)
                entries.append((pid, str(label)))
        for pid, label in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, pid)
            self._list.addItem(item)
            if pid == current:
                self._list.setCurrentItem(item)
        self.viewLayout.addWidget(self._list)
        self.yesButton.setText(tr('common.ok'))
        self._list.currentItemChanged.connect(self._preview)
        self._list.itemDoubleClicked.connect(lambda _i: self.accept())

    def _selected(self) -> str:
        item = self._list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else self._current

    def _apply(self, option: str) -> None:
        if option in ('dark', 'light'):
            activate_theme(None, dark=(option == 'dark'))
            apply_theme_font_families(None)
            preset = None
        else:
            meta = preset_meta(option)
            if meta is None:
                return
            activate_theme(option)
            apply_theme_font_families(resolve_font_families(meta))
            preset = option
        hook = getattr(self._window, '_apply_theme_background', None)
        if callable(hook):
            with suppress(Exception):
                hook(preset)

    def _preview(self, *_):
        with suppress(Exception):
            self._apply(self._selected())

    def revert(self) -> None:
        with suppress(Exception):
            self._apply(self._current)


def pick_theme(parent, current: str, on_accept=None) -> None:
    dialog = _ThemePickerDialog(parent, current)
    if dialog.exec():
        option = dialog._selected()
        if on_accept is not None:
            on_accept(option)
    else:
        dialog.revert()


def _build_app_font() -> QFont:
    font = QFont()
    font.setFamilies(['Figtree', 'Segoe UI Variable', 'Segoe UI', 'Inter', 'Noto Sans', 'Arial'])
    font.setPointSize(10)
    font.setStyleStrategy(
        QFont.StyleStrategy.PreferAntialias
        | QFont.StyleStrategy.PreferQuality
        | QFont.StyleStrategy.NoSubpixelAntialias
    )
    font.setHintingPreference(QFont.HintingPreference.PreferDefaultHinting)
    font.setKerning(False)
    font.setWeight(QFont.Weight.Normal)
    return font

def _install_clean_url_opener() -> None:
    try:
        original = QDesktopServices.openUrl

        def _open_url(url) -> bool:
            target = url.toLocalFile() if url.isLocalFile() else url.toString()
            return host.open_external(target) or original(url)

        QDesktopServices.openUrl = _open_url
    except Exception:
        logger.warning('Could not install the external link opener', exc_info=True)


WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
_HOTKEY_ID = 0x5043



class _EventHotKeyID(ctypes.Structure):
    _fields_ = [('signature', ctypes.c_uint32), ('id', ctypes.c_uint32)]


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [('event_class', ctypes.c_uint32), ('event_kind', ctypes.c_uint32)]


_MAC_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
_X11_ERROR = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

if sys.platform == 'win32':
    import ctypes.wintypes as _wintypes

    _user32 = ctypes.WinDLL('user32', use_last_error=True)
    _user32.RegisterHotKey.argtypes = [_wintypes.HWND, ctypes.c_int, _wintypes.UINT, _wintypes.UINT]
    _user32.RegisterHotKey.restype = _wintypes.BOOL
    _user32.UnregisterHotKey.argtypes = [_wintypes.HWND, ctypes.c_int]
    _user32.UnregisterHotKey.restype = _wintypes.BOOL
    _user32.VkKeyScanW.argtypes = [_wintypes.WCHAR]
    _user32.VkKeyScanW.restype = ctypes.c_short
    _x11 = None
    _carbon = None
elif sys.platform.startswith('linux'):
    _wintypes = None
    _user32 = None
    _carbon = None
    _x11 = None
    for _lib_name in ('libX11.so.6', 'libX11.so'):
        try:
            _x11 = ctypes.CDLL(_lib_name)
            break
        except OSError:
            continue
    if _x11 is not None:
        _x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        _x11.XOpenDisplay.restype = ctypes.c_void_p
        _x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        _x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        _x11.XDefaultRootWindow.restype = ctypes.c_ulong
        _x11.XGrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int]
        _x11.XGrabKey.restype = ctypes.c_int
        _x11.XUngrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong]
        _x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        _x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        _x11.XStringToKeysym.restype = ctypes.c_ulong
        _x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        _x11.XKeysymToKeycode.restype = ctypes.c_uint
        _x11.XPending.argtypes = [ctypes.c_void_p]
        _x11.XPending.restype = ctypes.c_int
        _x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        _x11.XNextEvent.restype = ctypes.c_int
        _x11.XSetErrorHandler.argtypes = [ctypes.c_void_p]
        _x11.XSetErrorHandler.restype = ctypes.c_void_p
elif sys.platform == 'darwin':
    _wintypes = None
    _user32 = None
    _x11 = None
    _carbon = None
    try:
        _carbon = ctypes.CDLL('/System/Library/Frameworks/Carbon.framework/Carbon')
    except OSError:
        _carbon = None
    if _carbon is not None:
        _carbon.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, _EventHotKeyID,
                                                ctypes.c_void_p, ctypes.c_uint32,
                                                ctypes.POINTER(ctypes.c_void_p)]
        _carbon.RegisterEventHotKey.restype = ctypes.c_int32
        _carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
        _carbon.GetApplicationEventTarget.argtypes = []
        _carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        _carbon.InstallEventHandler.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong,
                                                ctypes.POINTER(_EventTypeSpec), ctypes.c_void_p,
                                                ctypes.POINTER(ctypes.c_void_p)]
        _carbon.InstallEventHandler.restype = ctypes.c_int32
        _carbon.RemoveEventHandler.argtypes = [ctypes.c_void_p]
else:
    _wintypes = None
    _user32 = None
    _x11 = None
    _carbon = None


_VK_KEYS = {
    Qt.Key.Key_Space: 0x20,
    Qt.Key.Key_Escape: 0x1B,
    Qt.Key.Key_Tab: 0x09,
    Qt.Key.Key_Backtab: 0x09,
    Qt.Key.Key_Backspace: 0x08,
    Qt.Key.Key_Return: 0x0D,
    Qt.Key.Key_Enter: 0x0D,
    Qt.Key.Key_Insert: 0x2D,
    Qt.Key.Key_Delete: 0x2E,
    Qt.Key.Key_Home: 0x24,
    Qt.Key.Key_End: 0x23,
    Qt.Key.Key_PageUp: 0x21,
    Qt.Key.Key_PageDown: 0x22,
    Qt.Key.Key_Left: 0x25,
    Qt.Key.Key_Up: 0x26,
    Qt.Key.Key_Right: 0x27,
    Qt.Key.Key_Down: 0x28,
    Qt.Key.Key_CapsLock: 0x14,
    Qt.Key.Key_NumLock: 0x90,
    Qt.Key.Key_ScrollLock: 0x91,
    Qt.Key.Key_Print: 0x2C,
    Qt.Key.Key_Pause: 0x13,
}


def _vk_for_key(key: int, char: str) -> Optional[int]:
    if key in _VK_KEYS:
        return _VK_KEYS[key]
    if int(Qt.Key.Key_A) <= key <= int(Qt.Key.Key_Z):
        return key
    if int(Qt.Key.Key_0) <= key <= int(Qt.Key.Key_9):
        return key
    if int(Qt.Key.Key_F1) <= key <= int(Qt.Key.Key_F24):
        return 0x70 + (key - int(Qt.Key.Key_F1))
    if _user32 is not None and char and len(char) == 1:
        try:
            scan = int(_user32.VkKeyScanW(char))
        except Exception:
            return None
        if scan != -1:
            return scan & 0xFF
    return None


_X11_KEYSYMS = {
    Qt.Key.Key_Space: 'space', Qt.Key.Key_Escape: 'Escape', Qt.Key.Key_Tab: 'Tab',
    Qt.Key.Key_Backtab: 'ISO_Left_Tab', Qt.Key.Key_Backspace: 'BackSpace',
    Qt.Key.Key_Return: 'Return', Qt.Key.Key_Enter: 'Return', Qt.Key.Key_Insert: 'Insert',
    Qt.Key.Key_Delete: 'Delete', Qt.Key.Key_Home: 'Home', Qt.Key.Key_End: 'End',
    Qt.Key.Key_PageUp: 'Prior', Qt.Key.Key_PageDown: 'Next', Qt.Key.Key_Left: 'Left',
    Qt.Key.Key_Up: 'Up', Qt.Key.Key_Right: 'Right', Qt.Key.Key_Down: 'Down',
    Qt.Key.Key_CapsLock: 'Caps_Lock', Qt.Key.Key_NumLock: 'Num_Lock',
    Qt.Key.Key_ScrollLock: 'Scroll_Lock', Qt.Key.Key_Print: 'Print', Qt.Key.Key_Pause: 'Pause',
}

_MAC_CHARS = {
    'a': 0x00, 's': 0x01, 'd': 0x02, 'f': 0x03, 'h': 0x04, 'g': 0x05, 'z': 0x06, 'x': 0x07,
    'c': 0x08, 'v': 0x09, 'b': 0x0B, 'q': 0x0C, 'w': 0x0D, 'e': 0x0E, 'r': 0x0F, 'y': 0x10,
    't': 0x11, '1': 0x12, '2': 0x13, '3': 0x14, '4': 0x15, '6': 0x16, '5': 0x17, '=': 0x18,
    '9': 0x19, '7': 0x1A, '-': 0x1B, '8': 0x1C, '0': 0x1D, ']': 0x1E, 'o': 0x1F, 'u': 0x20,
    '[': 0x21, 'i': 0x22, 'p': 0x23, 'l': 0x25, 'j': 0x26, "'": 0x27, 'k': 0x28, ';': 0x29,
    '\\': 0x2A, ',': 0x2B, '/': 0x2C, 'n': 0x2D, 'm': 0x2E, '.': 0x2F, '`': 0x32,
}

_MAC_KEYS = {
    Qt.Key.Key_Space: 0x31, Qt.Key.Key_Return: 0x24, Qt.Key.Key_Enter: 0x24,
    Qt.Key.Key_Tab: 0x30, Qt.Key.Key_Backspace: 0x33, Qt.Key.Key_Escape: 0x35,
    Qt.Key.Key_Insert: 0x72, Qt.Key.Key_Delete: 0x75, Qt.Key.Key_Home: 0x73,
    Qt.Key.Key_End: 0x77, Qt.Key.Key_PageUp: 0x74, Qt.Key.Key_PageDown: 0x79,
    Qt.Key.Key_Left: 0x7B, Qt.Key.Key_Right: 0x7C, Qt.Key.Key_Up: 0x7E,
    Qt.Key.Key_Down: 0x7D, Qt.Key.Key_CapsLock: 0x39, Qt.Key.Key_Print: 0x69,
    Qt.Key.Key_Pause: 0x71,
}
_MAC_KEYS.update({
    Qt.Key.Key_F1: 0x7A, Qt.Key.Key_F2: 0x78, Qt.Key.Key_F3: 0x63, Qt.Key.Key_F4: 0x76,
    Qt.Key.Key_F5: 0x60, Qt.Key.Key_F6: 0x61, Qt.Key.Key_F7: 0x62, Qt.Key.Key_F8: 0x64,
    Qt.Key.Key_F9: 0x65, Qt.Key.Key_F10: 0x6D, Qt.Key.Key_F11: 0x67, Qt.Key.Key_F12: 0x6F,
})


def _x11_keycode(display, key: int, char: str) -> int:
    name = _X11_KEYSYMS.get(key)
    if name is None:
        if int(Qt.Key.Key_A) <= key <= int(Qt.Key.Key_Z) or int(Qt.Key.Key_0) <= key <= int(Qt.Key.Key_9):
            name = chr(key).lower()
        elif int(Qt.Key.Key_F1) <= key <= int(Qt.Key.Key_F24):
            name = f'F{key - int(Qt.Key.Key_F1) + 1}'
        elif char and len(char) == 1 and char.isprintable():
            name = char.lower()
    if not name:
        return 0
    sym = int(_x11.XStringToKeysym(name.encode()))
    return int(_x11.XKeysymToKeycode(display, sym)) if sym else 0


def _mac_keycode(key: int, char: str) -> Optional[int]:
    code = _MAC_KEYS.get(key)
    if code is not None:
        return code
    if char and len(char) == 1:
        return _MAC_CHARS.get(char.lower())
    return None


import ctypes as _ctypes


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, hotkey: 'GlobalHotkey') -> None:
        super().__init__()
        self._hotkey = hotkey

    def nativeEventFilter(self, event_type, message):
        if sys.platform == 'win32':
            if not self._hotkey._registered:
                return False, 0
            try:
                addr = int(message)
                if _ctypes.c_uint.from_address(addr + _ctypes.sizeof(_ctypes.c_void_p)).value == WM_HOTKEY:
                    if int(_wintypes.MSG.from_address(addr).wParam) == self._hotkey.hotkey_id:
                        self._hotkey.fire()
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
        return False, 0


class GlobalHotkey(QObject):
    triggered = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.hotkey_id = _HOTKEY_ID
        self._registered = False
        self._filter: Optional[_HotkeyFilter] = None
        self._x_display = None
        self._x_thread: Optional[threading.Thread] = None
        self._x_stop: Optional[threading.Event] = None
        self._x_root = 0
        self._x_keycode = 0
        self._x_mods: tuple = ()
        self._mac_ref = None
        self._mac_handler = None
        self._mac_handler_ref = None
        self.error = ''

    @property
    def registered(self) -> bool:
        return self._registered

    def register(self, sequence_text: str) -> bool:
        self.unregister()
        self.error = ''
        sequence = QKeySequence(str(sequence_text or '').strip())
        if sequence.count() != 1 or sequence.isEmpty():
            self.error = tr('sailseek.hotkey_invalid')
            return False
        combo = sequence[0]
        key = int(combo.key())
        modifiers = combo.keyboardModifiers()
        char = ''
        try:
            if 0 < key < 0x110000:
                char = chr(key)
        except ValueError:
            char = ''
        if sys.platform == 'win32':
            return self._register_windows(key, char, modifiers)
        if sys.platform.startswith('linux'):
            return self._register_x11(key, char, modifiers)
        if sys.platform == 'darwin':
            return self._register_mac(key, char, modifiers)
        self.error = tr('sailseek.hotkey_unavailable')
        return False

    def _register_windows(self, key: int, char: str, modifiers) -> bool:
        if _user32 is None:
            self.error = tr('sailseek.hotkey_unavailable')
            return False
        mods = 0
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            mods |= MOD_CONTROL
        if modifiers & Qt.KeyboardModifier.AltModifier:
            mods |= MOD_ALT
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            mods |= MOD_SHIFT
        if modifiers & Qt.KeyboardModifier.MetaModifier:
            mods |= MOD_WIN
        vk = _vk_for_key(key, char)
        if vk is None:
            self.error = tr('sailseek.hotkey_unsupported')
            return False
        try:
            ok = bool(_user32.RegisterHotKey(None, self.hotkey_id, mods | MOD_NOREPEAT, int(vk)))
        except Exception:
            logger.exception('RegisterHotKey failed')
            ok = False
        if not ok:
            code = ctypes.get_last_error()
            self.error = tr('sailseek.hotkey_conflict', code=code)
            return False
        self._filter = _HotkeyFilter(self)
        app = QApplication.instance()
        if app is None:
            _user32.UnregisterHotKey(None, self.hotkey_id)
            self._filter = None
            self.error = tr('sailseek.hotkey_unavailable')
            return False
        app.installNativeEventFilter(self._filter)
        self._registered = True
        return True

    def _register_x11(self, key: int, char: str, modifiers) -> bool:
        if _x11 is None:
            self.error = tr('sailseek.hotkey_unavailable')
            return False
        if (os.environ.get('XDG_SESSION_TYPE', '').lower() == 'wayland'
                or os.environ.get('QT_QPA_PLATFORM', '').lower().startswith('wayland')):
            self.error = tr('sailseek.hotkey_unavailable')
            return False
        try:
            display = _x11.XOpenDisplay(None)
        except Exception:
            display = None
        if not display:
            self.error = tr('sailseek.hotkey_unavailable')
            return False
        root = int(_x11.XDefaultRootWindow(display))
        code = _x11_keycode(display, key, char)
        if not code:
            _x11.XCloseDisplay(display)
            self.error = tr('sailseek.hotkey_unsupported')
            return False
        mods = 0
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            mods |= 1 << 0
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            mods |= 1 << 2
        if modifiers & Qt.KeyboardModifier.AltModifier:
            mods |= 1 << 3
        if modifiers & Qt.KeyboardModifier.MetaModifier:
            mods |= 1 << 6
        grabs = tuple(dict.fromkeys(mods | extra for extra in (0, 2, 16, 18)))
        errors: list = []

        def _on_error(_d, _e):
            errors.append(1)
            return 0

        callback = _X11_ERROR(_on_error)
        previous = None
        try:
            previous = _x11.XSetErrorHandler(ctypes.cast(callback, ctypes.c_void_p))
            for value in grabs:
                _x11.XGrabKey(display, code, value, root, 1, 1, 1)
            _x11.XSync(display, 0)
        finally:
            if previous is not None:
                _x11.XSetErrorHandler(previous)
        if errors:
            for value in grabs:
                _x11.XUngrabKey(display, code, value, root)
            _x11.XSync(display, 0)
            _x11.XCloseDisplay(display)
            self.error = tr('sailseek.hotkey_conflict', code=1)
            return False
        self._x_display = display
        self._x_root = root
        self._x_keycode = code
        self._x_mods = grabs
        self._x_stop = threading.Event()
        self._x_thread = threading.Thread(target=self._x11_loop, args=(display, self._x_stop),
                                          name='sailseek-hotkey', daemon=True)
        self._x_thread.start()
        self._registered = True
        return True

    def _x11_loop(self, display, stop: threading.Event) -> None:
        buf = ctypes.create_string_buffer(192)
        try:
            while not stop.is_set():
                while _x11.XPending(display):
                    _x11.XNextEvent(display, buf)
                    if ctypes.cast(buf, ctypes.POINTER(ctypes.c_int))[0] == 2:
                        self.fire()
                stop.wait(0.05)
        except Exception:
            logger.debug('Global hotkey loop stopped', exc_info=True)

    def _register_mac(self, key: int, char: str, modifiers) -> bool:
        if _carbon is None:
            self.error = tr('sailseek.hotkey_unavailable')
            return False
        code = _mac_keycode(key, char)
        if code is None:
            self.error = tr('sailseek.hotkey_unsupported')
            return False
        mods = 0
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            mods |= 0x0200
        if modifiers & Qt.KeyboardModifier.AltModifier:
            mods |= 0x0800
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            mods |= 0x0100
        if modifiers & Qt.KeyboardModifier.MetaModifier:
            mods |= 0x1000
        ref = ctypes.c_void_p()
        try:
            status = _carbon.RegisterEventHotKey(code, mods, _EventHotKeyID(0x50524348, 1),
                                                 None, 0, ctypes.byref(ref))
        except Exception:
            logger.exception('RegisterEventHotKey failed')
            status = -1
        if status != 0:
            self.error = tr('sailseek.hotkey_conflict', code=status)
            return False
        spec = _EventTypeSpec(0x6B657962, 5)
        handler_ref = ctypes.c_void_p()
        callback = _MAC_HANDLER(self._mac_fired)
        try:
            status = _carbon.InstallEventHandler(_carbon.GetApplicationEventTarget(),
                                                 ctypes.cast(callback, ctypes.c_void_p), 1,
                                                 ctypes.byref(spec), None, ctypes.byref(handler_ref))
        except Exception:
            logger.exception('InstallEventHandler failed')
            status = -1
        if status != 0:
            _carbon.UnregisterEventHotKey(ref)
            self.error = tr('sailseek.hotkey_unavailable')
            return False
        self._mac_ref = ref
        self._mac_handler = callback
        self._mac_handler_ref = handler_ref
        self._registered = True
        return True

    def _mac_fired(self, _call, _event, _user) -> int:
        self.fire()
        return 0

    def unregister(self) -> None:
        app = QApplication.instance()
        if self._filter is not None and app is not None:
            try:
                app.removeNativeEventFilter(self._filter)
            except Exception:
                logger.debug('Could not remove the SailSeek hotkey filter', exc_info=True)
        self._filter = None
        if self._registered and _user32 is not None:
            try:
                _user32.UnregisterHotKey(None, self.hotkey_id)
            except Exception:
                logger.debug('Could not unregister the SailSeek hotkey', exc_info=True)
        stop, self._x_stop = self._x_stop, None
        if stop is not None:
            stop.set()
        thread, self._x_thread = self._x_thread, None
        if thread is not None:
            with suppress(Exception):
                thread.join(0.3)
        display, self._x_display = self._x_display, None
        if display and _x11 is not None:
            try:
                for value in self._x_mods:
                    _x11.XUngrabKey(display, self._x_keycode, value, self._x_root)
                _x11.XSync(display, 0)
                _x11.XCloseDisplay(display)
            except Exception:
                logger.debug('Could not release the X11 hotkey', exc_info=True)
        self._x_mods = ()
        if self._mac_handler_ref is not None and _carbon is not None:
            with suppress(Exception):
                _carbon.RemoveEventHandler(self._mac_handler_ref)
        if self._mac_ref is not None and _carbon is not None:
            with suppress(Exception):
                _carbon.UnregisterEventHotKey(self._mac_ref)
        self._mac_ref = None
        self._mac_handler = None
        self._mac_handler_ref = None
        self._registered = False

    def fire(self) -> None:
        self.triggered.emit()


_TRIGGER = f"pirachest-sailseek-{os.environ.get('USER') or os.environ.get('USERNAME') or ''}"


def send_toggle() -> bool:
    sock = QLocalSocket()
    sock.connectToServer(_TRIGGER)
    if not sock.waitForConnected(800):
        return False
    sock.write(b'1')
    sock.waitForBytesWritten(800)
    sock.disconnectFromServer()
    return True


def _activate_app() -> None:
    if sys.platform != 'darwin':
        return
    try:
        objc = ctypes.cdll.LoadLibrary('/usr/lib/libobjc.A.dylib')
        objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
        send = ctypes.cast(objc.objc_msgSend, ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p))
        app = send(objc.objc_getClass(b'NSApplication'), objc.sel_registerName(b'sharedApplication'))
        ctypes.cast(objc.objc_msgSend, ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool))(
            app, objc.sel_registerName(b'activateIgnoringOtherApps:'), True)
    except Exception:
        logger.debug('Could not activate the app', exc_info=True)



class LazySailSeek(QObject):
    status_changed = Signal(str)

    def __init__(self, main_window) -> None:
        super().__init__(main_window)
        self._mw = main_window
        self._real = None
        self._hotkey: Optional[GlobalHotkey] = None
        self._trigger: Optional[QLocalServer] = None
        self._fallback: Optional[QShortcut] = None
        self._suspended = False
        self._status = ''
        self._hotkey = GlobalHotkey(self)
        self._hotkey.triggered.connect(self.toggle)
        self._trigger = QLocalServer(self)
        QLocalServer.removeServer(_TRIGGER)
        if self._trigger.listen(_TRIGGER):
            self._trigger.newConnection.connect(self._on_trigger)
        self.register_shortcut()

    def status_text(self) -> str:
        return self._real.status_text() if self._real is not None else self._status

    def _set_status(self, text: str) -> None:
        if text != self._status:
            self._status = text
            self.status_changed.emit(text)

    def _on_trigger(self) -> None:
        while self._trigger is not None and self._trigger.hasPendingConnections():
            self._trigger.nextPendingConnection().deleteLater()
            self.toggle()

    def _teardown_shortcut(self) -> None:
        if self._hotkey is not None:
            self._hotkey.unregister()
        shortcut, self._fallback = self._fallback, None
        if shortcut is not None:
            with suppress(Exception):
                shortcut.setEnabled(False)
                shortcut.deleteLater()

    def register_shortcut(self) -> None:
        self._teardown_shortcut()
        if not bool(getattr(settings, 'sailseek_enabled', True)):
            self._set_status(tr('sailseek.status_disabled'))
            return
        if self._suspended:
            self._set_status(tr('sailseek.status_suspended'))
            return
        try:
            from .pages.settings_page import shortcut_map
            key = str(shortcut_map().get('sailseek', 'Ctrl+Shift+Space'))
        except Exception:
            key = 'Ctrl+Shift+Space'
        registered = self._hotkey.register(key)
        error = '' if registered else (
            self._hotkey.error or tr('sailseek.hotkey_unavailable'))
        if registered:
            self._set_status(tr('sailseek.status_global', shortcut=key))
            return
        try:
            shortcut = QShortcut(QKeySequence(key), self._mw)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(self.toggle)
            self._fallback = shortcut
            self._set_status(tr('sailseek.status_window', error=error))
        except Exception:
            self._set_status(tr('sailseek.status_invalid', error=error))

    def _ensure(self):
        if self._real is None:
            self._teardown_shortcut()
            self._hotkey.deleteLater()
            self._hotkey = None
            if self._trigger is not None:
                self._trigger.close()
                self._trigger = None
            from .stuff.sailseek import SailSeekController
            real = SailSeekController(self._mw)
            real.status_changed.connect(self.status_changed)
            self._real = real
            if self._suspended:
                real.set_suspended(True)
            self.status_changed.emit(real.status_text())
        return self._real

    def set_suspended(self, suspended: bool) -> None:
        suspended = bool(suspended)
        if suspended == self._suspended:
            return
        self._suspended = suspended
        if self._real is not None:
            self._real.set_suspended(suspended)
        else:
            self.register_shortcut()

    def apply_settings(self) -> None:
        if self._real is not None:
            self._real.apply_settings()
        else:
            self.register_shortcut()

    def toggle(self) -> None:
        if self._suspended or not bool(getattr(settings, 'sailseek_enabled', True)):
            return
        if QApplication.activeModalWidget() is not None:
            return
        self._ensure().toggle()

    def show(self) -> None:
        if not self._suspended and bool(getattr(settings, 'sailseek_enabled', True)):
            self._ensure().show()

    def hide(self) -> None:
        if self._real is not None:
            self._real.hide()

    def reset_geometry(self) -> None:
        self._ensure().reset_geometry()

    def shutdown(self) -> None:
        if self._real is not None:
            self._real.shutdown()
            return
        if self._trigger is not None:
            self._trigger.close()
        self._teardown_shortcut()


class _AutoScrollBadge(QWidget):
    SIZE = 34

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.direction = 0

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = palette()
        page = to_color(pal.get('page_bg'), '#1c1c1c')
        card = to_color(pal.get('card_bg'), '#2b2b2b')
        mix = card.alphaF()
        surface = QColor(*(round(c * mix + b * (1 - mix)) for c, b in zip(card.getRgb()[:3], page.getRgb()[:3])), 240)
        accent = themeColor()
        idle = to_color(pal.get('muted'), '#a0a0a0')
        p.setPen(QPen(to_color(pal.get('surface_border'), '#40808080'), 1))
        p.setBrush(surface)
        p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        mid = self.SIZE / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawEllipse(QPointF(mid, mid), 2.5, 2.5)
        for sign in (-1, 1):
            color = accent if self.direction == sign else idle
            p.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            chevron = QPainterPath(QPointF(mid - 4, mid + sign * 7))
            chevron.lineTo(mid, mid + sign * 11)
            chevron.lineTo(mid + 4, mid + sign * 7)
            p.drawPath(chevron)


class _AutoScroller(QObject):
    DEAD_ZONE = 12
    GAIN = 2.6
    CURVE = 1.32
    MAX_SPEED = 2200.0
    RESPONSE = 14.0

    def __init__(self, app) -> None:
        super().__init__(app)
        self._area = None
        self._badge = None
        self._swallow = Qt.MouseButton.NoButton
        self._holding = False
        self._origin = QPoint()
        self._speed = self._carry = 0.0
        self._clock = QElapsedTimer()
        self._since = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        app.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) and isinstance(obj, QWidget):
            if self._area is not None:
                area = self._area
                double = (event.button() == Qt.MouseButton.MiddleButton
                          and self._since.elapsed() <= QApplication.doubleClickInterval()
                          and (event.globalPosition().toPoint() - self._origin).manhattanLength() <= self.DEAD_ZONE)
                self._swallow = event.button()
                self.stop()
                if double:
                    with suppress(RuntimeError):
                        bar = area.verticalScrollBar()
                        bar.setValue(bar.minimum())
                return True
            if event.button() == Qt.MouseButton.MiddleButton:
                return self._start(event.globalPosition().toPoint())
        elif kind == QEvent.Type.MouseButtonRelease and isinstance(obj, QWidget):
            if event.button() == self._swallow:
                self._swallow = Qt.MouseButton.NoButton
                return True
            if self._area is not None and event.button() == Qt.MouseButton.MiddleButton:
                self._holding = False
                if abs(event.globalPosition().y() - self._origin.y()) > self.DEAD_ZONE:
                    self.stop()
                return True
        elif self._area is not None:
            if kind == QEvent.Type.KeyPress:
                self.stop()
                return event.key() == Qt.Key.Key_Escape
            if kind in (QEvent.Type.Wheel, QEvent.Type.ApplicationDeactivate):
                self.stop()
        return False

    @staticmethod
    def _target(pos):
        widget = QApplication.widgetAt(pos)
        if widget is None:
            return None
        # Fluent dialogs are child widgets of the main window, so window() is not the dialog
        dialog = widget
        while dialog is not None and not isinstance(dialog, QDialog):
            dialog = dialog.parentWidget()
        # dialog rows are often clickable (hand cursor): still scroll over them
        if dialog is None and widget.cursor().shape() == Qt.CursorShape.PointingHandCursor:
            return None
        if isinstance(widget, (QAbstractButton, QLineEdit, QScrollBar)):
            return None
        while widget is not None:
            if isinstance(widget, (QTextEdit, QPlainTextEdit)) and not widget.isReadOnly():
                return None
            if isinstance(widget, QAbstractScrollArea):
                bar = widget.verticalScrollBar()
                if bar.maximum() > bar.minimum():
                    return widget
            widget = widget.parentWidget()
        if dialog is not None:  # pointer on the header or margins: scroll the dialog's list
            for area in dialog.findChildren(QAbstractScrollArea):
                bar = area.verticalScrollBar()
                if area.isVisible() and bar.maximum() > bar.minimum() and not (
                        isinstance(area, (QTextEdit, QPlainTextEdit)) and not area.isReadOnly()):
                    return area
        return None

    def _start(self, pos) -> bool:
        area = self._target(pos)
        if area is None:
            return False
        self._area, self._origin, self._holding = area, pos, True
        self._speed = self._carry = 0.0
        window = area.window()
        badge = self._badge = _AutoScrollBadge(window)
        badge.move(window.mapFromGlobal(pos) - QPoint(badge.SIZE // 2, badge.SIZE // 2))
        badge.show()
        badge.raise_()
        QApplication.setOverrideCursor(Qt.CursorShape.BlankCursor)
        screen = window.screen()
        self._clock.start()
        self._since.start()
        self._timer.start(max(4, int(1000 / max(60.0, screen.refreshRate() if screen else 60.0))))
        return True

    def stop(self) -> None:
        if self._area is None:
            return
        self._area = None
        self._timer.stop()
        QApplication.restoreOverrideCursor()
        badge, self._badge = self._badge, None
        with suppress(RuntimeError):
            badge.hide()
            badge.deleteLater()

    def _unit(self) -> float:
        area = self._area
        if isinstance(area, QPlainTextEdit):
            return float(area.fontMetrics().lineSpacing())
        if isinstance(area, QAbstractItemView) and area.verticalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerItem:
            return float(max(area.sizeHintForRow(0), 24))
        return 1.0

    def _tick(self) -> None:
        try:
            if not self._area.isVisible():
                self.stop()
                return
            dt = min(self._clock.restart() / 1000.0, 0.05)
            cursor = QCursor.pos()
            half = self._badge.SIZE // 2
            self._badge.move(self._badge.parentWidget().mapFromGlobal(cursor) - QPoint(half, half))
            offset = cursor.y() - self._origin.y()
            pull = max(0, abs(offset) - self.DEAD_ZONE)
            direction = (offset > 0) - (offset < 0) if pull else 0
            goal = direction * min(self.MAX_SPEED, self.GAIN * pull ** self.CURVE)
            self._speed += (goal - self._speed) * (1.0 - math.exp(-self.RESPONSE * dt))
            self._carry += self._speed * dt / self._unit()
            step = int(self._carry)
            if step:
                self._carry -= step
                bar = self._area.verticalScrollBar()
                bar.setValue(bar.value() + step)
            if self._badge.direction != direction:
                self._badge.direction = direction
                self._badge.update()
        except RuntimeError:
            self.stop()


def create_application(argv: list | None=None):
    setTheme(Theme.DARK)
    if sys.platform == 'win32':
        os.environ.setdefault('QT_OPENGL', 'desktop')
    surface_format = QSurfaceFormat()

    surface_format.setSwapInterval(0 if os.environ.get('PIRACHEST_VSYNC') == '0' else 1)
    surface_format.setSwapBehavior(QSurfaceFormat.SwapBehavior.DoubleBuffer)

    surface_format.setSamples(0)
    if sys.platform.startswith('linux'):
        surface_format.setVersion(3, 3)
        surface_format.setProfile(QSurfaceFormat.OpenGLContextProfile.NoProfile)
    QSurfaceFormat.setDefaultFormat(surface_format)
    if not os.environ.get('QT_SCALE_FACTOR'):
        try:
            scale = int(settings.ui_scale)
        except Exception:
            scale = 100
        if 70 <= scale <= 150 and scale != 100:
            os.environ['QT_SCALE_FACTOR'] = f'{scale / 100:g}'
    app = QApplication(argv if argv is not None else sys.argv)
    if '--sailseek' in (argv if argv is not None else sys.argv):
        sys.exit(0 if send_toggle() else 1)
    if host.LINUX and getattr(sys, 'frozen', False):
        _install_clean_url_opener()
    app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    _logo = _photo_path(LOGO_FILE)
    if _logo and not host.MACOS:
        app.setWindowIcon(QIcon(_logo))
    app.setOrganizationName('PiraChest')
    app.setQuitOnLastWindowClosed(False)
    _load_bundled_figtree_fonts()
    apply_qfluentwidgets_font_families()
    base_font = _build_app_font()
    app.setFont(base_font)
    setFont(app, fontSize=base_font.pointSize())

    app.setStyleSheet(global_app_qss())
    with suppress(Exception):
        saved_preset = settings.theme_preset
        bg_hex = '#1c1c1c'
        if saved_preset:
            meta = preset_meta(saved_preset)
            if meta is not None:
                bg_hex = meta.palette.get('page_bg', bg_hex)
        pal = app.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(bg_hex))
        pal.setColor(QPalette.ColorRole.Base, QColor(bg_hex))
        app.setPalette(pal)
    try:
        if settings.log_to_file:
            set_file_logging_enabled(True)
    except Exception:
        logger.exception('Failed to initialize file logging')
    try:
        install_ui_sound_filter(app)
        install_global_tool_tip(app)
    except Exception:
        logger.exception('Failed to initialize sound manager')
    _AutoScroller(app)
    try:
        from src.core.net import apply_network_policy
        apply_network_policy()
    except Exception:
        logger.exception('Failed to install the network guard')
    return app
