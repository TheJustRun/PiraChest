from __future__ import annotations

import ctypes as C
import atexit
import locale
import logging
import os
import platform
import re
import sys
import tempfile
import threading
import time
import weakref
from collections import deque
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QObject, QSize, QTimer, Signal
from PySide6.QtGui import QImage

logger = logging.getLogger(__name__)

_LIVE: 'weakref.WeakSet' = weakref.WeakSet()


def _shutdown_players() -> None:
    for player in list(_LIVE):
        try:
            player.close()
        except Exception:
            pass
    _LIVE.clear()


atexit.register(_shutdown_players)


_LIB_NAMES = {
    'win32': ('libmpv-2.dll', 'mpv-2.dll', 'libmpv.dll'),
    'darwin': ('libmpv.2.dylib', 'libmpv.dylib'),
}
_DEFAULT_NAMES = ('libmpv.so.2', 'libmpv.so.1', 'libmpv.so')


def _arch() -> str:
    m = platform.machine().lower()
    if m in ('amd64', 'x86_64'):
        return 'x64'
    if m in ('arm64', 'aarch64'):
        return 'arm64'
    return m or 'x64'


def _platform_key() -> str:
    if sys.platform == 'win32':
        return f'win-{_arch()}'
    if sys.platform == 'darwin':
        return f'mac-{_arch()}'
    return f'linux-{_arch()}'


def _root() -> Path:
    return Path(__file__).resolve().parents[3]


def libmpv_candidates() -> list[Path]:
    names = _LIB_NAMES.get(sys.platform, _DEFAULT_NAMES)
    out: list[Path] = []
    env = os.environ.get('PIRACHEST_MPV_LIB')
    if env:
        out.append(Path(env))
    roots = [Path(getattr(sys, '_MEIPASS', '') or '.'), _root(), Path(sys.executable).resolve().parent]
    for root in roots:
        for name in names:
            out.append(root / 'vendor' / 'mpv' / _platform_key() / name)
            out.append(root / 'src' / 'vendor' / 'mpv' / _platform_key() / name)
            out.append(root / name)
            out.append(root / 'mpv' / name)
    for name in names:
        out.append(Path(name))
    seen: list[Path] = []
    for path in out:
        if path not in seen:
            seen.append(path)
    return seen


def libmpv_path() -> Optional[Path]:
    for path in libmpv_candidates():
        try:
            if path.exists() and path.is_file():
                return path
        except OSError:
            continue
    return None


FORMAT_NONE = 0
FORMAT_STRING = 1
FORMAT_FLAG = 3
FORMAT_INT64 = 4
FORMAT_DOUBLE = 5
FORMAT_NODE_ARRAY = 7
FORMAT_NODE_MAP = 8
FORMAT_BYTE_ARRAY = 9

EVENT_NONE = 0
EVENT_SHUTDOWN = 1
EVENT_LOG_MESSAGE = 2
EVENT_START_FILE = 6
EVENT_END_FILE = 7
EVENT_FILE_LOADED = 8
EVENT_PROPERTY_CHANGE = 22
EVENT_PLAYBACK_RESTART = 21

END_FILE_EOF = 0
END_FILE_STOP = 2
END_FILE_QUIT = 3
END_FILE_ERROR = 4
ERROR_NOTHING_TO_PLAY = -16

RENDER_PARAM_API_TYPE = 1
RENDER_PARAM_OPENGL_INIT_PARAMS = 2
RENDER_PARAM_OPENGL_FBO = 3
RENDER_PARAM_FLIP_Y = 4
RENDER_PARAM_BLOCK_FOR_TARGET_TIME = 12
RENDER_PARAM_SW_SIZE = 17
RENDER_PARAM_SW_FORMAT = 18
RENDER_PARAM_SW_STRIDE = 19
RENDER_PARAM_SW_POINTER = 20


class _MpvEventProperty(C.Structure):
    _fields_ = [('name', C.c_char_p), ('format', C.c_int), ('data', C.c_void_p)]


class _MpvEventEndFile(C.Structure):
    _fields_ = [('reason', C.c_int), ('error', C.c_int),
                ('playlist_entry_id', C.c_int64), ('playlist_insert_id', C.c_int64),
                ('playlist_insert_num_entries', C.c_int)]


class _MpvEventLogMessage(C.Structure):
    _fields_ = [('prefix', C.c_char_p), ('level', C.c_char_p),
                ('text', C.c_char_p), ('log_level', C.c_int)]


class _MpvEvent(C.Structure):
    _fields_ = [('event_id', C.c_int), ('error', C.c_int),
                ('reply_userdata', C.c_uint64), ('data', C.c_void_p)]


class _MpvOpenGLInitParams(C.Structure):
    _fields_ = [('get_proc_address', C.c_void_p), ('get_proc_address_ctx', C.c_void_p)]


class _MpvOpenGLFBO(C.Structure):
    _fields_ = [('fbo', C.c_int), ('w', C.c_int), ('h', C.c_int), ('internal_format', C.c_int)]


class _MpvRenderParam(C.Structure):
    _fields_ = [('type', C.c_int), ('data', C.c_void_p)]


class _MpvNodeUnion(C.Union):
    _fields_ = [('string', C.c_char_p), ('flag', C.c_int), ('int64', C.c_int64),
                ('double_', C.c_double), ('list', C.c_void_p), ('ba', C.c_void_p)]


class _MpvNode(C.Structure):
    pass


_MpvNode._fields_ = [('u', _MpvNodeUnion), ('format', C.c_int)]


class _MpvNodeList(C.Structure):
    _fields_ = [('num', C.c_int), ('values', C.POINTER(_MpvNode)),
                ('keys', C.POINTER(C.c_char_p))]


class _MpvByteArray(C.Structure):
    _fields_ = [('data', C.c_void_p), ('size', C.c_size_t)]


_GET_PROC = C.CFUNCTYPE(C.c_void_p, C.c_void_p, C.c_char_p)
_UPDATE_CB = C.CFUNCTYPE(None, C.c_void_p)


class MpvError(RuntimeError):
    pass


class _Lib:
    _instance: Optional['_Lib'] = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        path = libmpv_path()
        if path is None:
            raise MpvError('libmpv was not found. Run tools/fetch_mpv.py or reinstall PiraChest.')
        if sys.platform == 'win32':
            try:
                os.add_dll_directory(str(path.parent))
            except (AttributeError, OSError):
                pass
        self.path = path
        try:
            self.lib = C.CDLL(str(path))
        except OSError as exc:
            raise MpvError(f'Could not load libmpv from {path}: {exc}') from exc
        lib = self.lib
        lib.mpv_create.restype = C.c_void_p
        lib.mpv_initialize.argtypes = [C.c_void_p]
        lib.mpv_initialize.restype = C.c_int
        lib.mpv_terminate_destroy.argtypes = [C.c_void_p]
        lib.mpv_set_option_string.argtypes = [C.c_void_p, C.c_char_p, C.c_char_p]
        lib.mpv_set_option_string.restype = C.c_int
        lib.mpv_set_property_string.argtypes = [C.c_void_p, C.c_char_p, C.c_char_p]
        lib.mpv_set_property_string.restype = C.c_int
        lib.mpv_get_property_string.argtypes = [C.c_void_p, C.c_char_p]
        lib.mpv_get_property_string.restype = C.c_void_p
        lib.mpv_free.argtypes = [C.c_void_p]
        lib.mpv_command.argtypes = [C.c_void_p, C.POINTER(C.c_char_p)]
        lib.mpv_command.restype = C.c_int
        lib.mpv_command_node.argtypes = [C.c_void_p, C.POINTER(_MpvNode), C.POINTER(_MpvNode)]
        lib.mpv_command_node.restype = C.c_int
        lib.mpv_free_node_contents.argtypes = [C.POINTER(_MpvNode)]
        lib.mpv_observe_property.argtypes = [C.c_void_p, C.c_uint64, C.c_char_p, C.c_int]
        lib.mpv_observe_property.restype = C.c_int
        lib.mpv_request_log_messages.argtypes = [C.c_void_p, C.c_char_p]
        lib.mpv_request_log_messages.restype = C.c_int
        lib.mpv_unobserve_property.argtypes = [C.c_void_p, C.c_uint64]
        lib.mpv_wait_event.argtypes = [C.c_void_p, C.c_double]
        lib.mpv_wait_event.restype = C.POINTER(_MpvEvent)
        lib.mpv_error_string.argtypes = [C.c_int]
        lib.mpv_error_string.restype = C.c_char_p
        lib.mpv_render_context_create.argtypes = [C.POINTER(C.c_void_p), C.c_void_p,
                                                  C.POINTER(_MpvRenderParam)]
        lib.mpv_render_context_create.restype = C.c_int
        lib.mpv_render_context_render.argtypes = [C.c_void_p, C.POINTER(_MpvRenderParam)]
        lib.mpv_render_context_render.restype = C.c_int
        lib.mpv_wakeup.argtypes = [C.c_void_p]
        lib.mpv_render_context_update.argtypes = [C.c_void_p]
        lib.mpv_render_context_update.restype = C.c_uint64
        lib.mpv_render_context_report_swap.argtypes = [C.c_void_p]
        lib.mpv_render_context_set_update_callback.argtypes = [C.c_void_p, _UPDATE_CB, C.c_void_p]
        lib.mpv_render_context_free.argtypes = [C.c_void_p]

    @classmethod
    def get(cls) -> '_Lib':
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def error(self, code: int) -> str:
        try:
            return C.string_at(self.lib.mpv_error_string(code)).decode('utf-8', 'replace')
        except Exception:
            return f'mpv error {code}'


def available() -> bool:
    try:
        _Lib.get()
        return True
    except MpvError:
        return False


_gl_proc_impl = None


def gl_get_proc_address(name: str) -> int:
    global _gl_proc_impl
    if _gl_proc_impl is None:
        if sys.platform == 'win32':
            import ctypes.wintypes as wt
            opengl = C.WinDLL('opengl32.dll')
            wgl = opengl.wglGetProcAddress
            wgl.restype = C.c_void_p
            wgl.argtypes = [C.c_char_p]
            getaddr = C.WinDLL('kernel32').GetProcAddress
            getaddr.restype = C.c_void_p
            getaddr.argtypes = [C.c_void_p, C.c_char_p]
            module = C.WinDLL('kernel32').GetModuleHandleW
            module.restype = C.c_void_p
            module.argtypes = [C.c_wchar_p]
            handle = module('opengl32.dll')

            def _impl(name: str) -> int:
                addr = wgl(name.encode())
                if not addr:
                    addr = getaddr(handle, name.encode())
                return int(addr or 0)
        elif sys.platform == 'darwin':
            lib = C.CDLL(None)
            lib.dlsym.restype = C.c_void_p
            lib.dlsym.argtypes = [C.c_void_p, C.c_char_p]

            def _impl(name: str) -> int:
                return int(lib.dlsym(None, name.encode()) or 0)
        else:
            lib = C.CDLL('libGL.so.1')
            proc = lib.glXGetProcAddressARB
            proc.restype = C.c_void_p
            proc.argtypes = [C.c_char_p]

            def _impl(name: str) -> int:
                return int(proc(name.encode()) or 0)
        _gl_proc_impl = _impl
    return _gl_proc_impl(name)


_TRACK_PROPS = ('id', 'type', 'title', 'lang', 'codec', 'selected', 'external', 'albumart', 'default')


class MpvPlayer(QObject):

    state_changed = Signal(str)
    position_changed = Signal(int)
    duration_changed = Signal(int)
    status_changed = Signal(str)
    error = Signal(str)
    meta_changed = Signal(dict)
    tracks_changed = Signal()
    level = Signal(float)
    file_loaded = Signal()
    _render_update = Signal()

    _OBSERVED = (
        ('pause', FORMAT_FLAG), ('time-pos', FORMAT_DOUBLE), ('duration', FORMAT_DOUBLE),
        ('paused-for-cache', FORMAT_FLAG), ('cache-buffering-state', FORMAT_DOUBLE),
        ('eof-reached', FORMAT_FLAG), ('track-list', FORMAT_NONE), ('metadata', FORMAT_NONE),
        ('idle-active', FORMAT_FLAG),
    )

    def __init__(self, parent: Optional[QObject] = None, video: bool = False, silent: bool = False) -> None:
        super().__init__(parent)
        self._lib = _Lib.get()
        self._lib_c = self._lib.lib
        self._video = bool(video)
        self._silent = bool(silent)
        self._handle: Optional[int] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._render = None
        self._sw = False
        self._render_widget = None
        self._render_cb = None
        self._gl_get_proc = None
        self._gl_init = None
        self._gl_ctx = None
        self._proc_cache: dict = {}
        self._url = ''
        self._state = 'stopped'
        self._duration = 0
        self._position = 0
        self._meta: dict = {}
        self._filters: list[str] = []
        self._clock = None
        self._hint = None
        self._stalled = False
        self._rb_missing = False
        self._rb_engine = 'finer' if (os.cpu_count() or 2) >= 4 else 'faster'
        self._lim_missing = True
        self._pitch = 0.0
        self._speed = 1.0
        self._volume = 100.0
        self._muted = False
        self._level_on = False
        self._level_path = Path(tempfile.gettempdir()) / f'pirachest_mpv_level_{os.getpid()}_{id(self)}.txt'
        self._level_timer = QTimer(self)
        self._level_timer.setInterval(120)
        self._level_timer.timeout.connect(self._poll_level)
        self._pitch_idle = QTimer(self)
        self._pitch_idle.setSingleShot(True)
        self._pitch_idle.setInterval(1500)
        self._pitch_idle.timeout.connect(self._drop_idle_pitch)
        self._render_update.connect(self._do_render_update)
        self._closed = False
        self._update_pending = False
        self._pos_interval = 0.2 if self._video else 0.33
        self._next_pos_emit = 0.0
        self._last_pos_emit_ms = 0
        self._rf_params = None
        self._log: deque = deque(maxlen=8)
        self._safe = False
        self._retried = False
        _LIVE.add(self)
        self._create()

    def _create(self) -> None:
        lib = self._lib_c
        locale.setlocale(locale.LC_NUMERIC, 'C')
        handle = lib.mpv_create()
        if not handle:
            raise MpvError('mpv_create() failed')
        self._handle = handle
        opts = {
            'idle': 'yes',
            'terminal': 'no',
            'config': 'no',
            'load-scripts': 'no',
            'input-default-bindings': 'no',
            'input-vo-keyboard': 'no',
            'osc': 'no',
            'osd-level': '0',
            'ytdl': 'no',
            'audio-client-name': 'PiraChest',
            'audio-pitch-correction': 'yes',
            'audio-channels': 'auto-safe',
            'audio-normalize-downmix': 'yes',
            'volume-max': '100',
            'cache': 'yes',
            'cache-secs': '10',
            'demuxer-max-bytes': '4MiB',
            'demuxer-max-back-bytes': '1MiB',
            'demuxer-readahead-secs': '3',
            'ad-lavc-threads': '1',
            'audio-buffer': '0.2',
            'sid': 'no',
            'gpu-shader-cache': 'no',
            'icc-cache': 'no',
            'network-timeout': '15',
            'stream-lavf-o': 'reconnect=1,reconnect_streamed=1,reconnect_on_network_error=1,reconnect_delay_max=5',
            'cache-pause-wait': '0.05',
            'keep-open': 'no',
            'sub-auto': 'no',
            'screenshot-directory': 'no',
            'msg-level': 'all=warn',
            'input-media-keys': 'no',
            'input-cursor': 'no',
            'cursor-autohide': 'no',
            'osd-bar': 'no',
            'load-stats-overlay': 'no',
            'load-console': 'no',
            'sub-create-cc-track': 'no',
            'taskbar-progress': 'no',
            'force-window': 'no',
            'stream-buffer-size': '512KiB',
        }
        if self._video:
            opts.update({'profile': 'fast', 'vo': 'libmpv', 'gpu-api': 'opengl',
                         'demuxer-lavf-probesize': '1000000', 'demuxer-lavf-analyzeduration': '1',
                         'demuxer-readahead-secs': '2',
                         'hwdec': 'auto-safe' if sys.platform == 'darwin' else 'd3d11va-copy,nvdec-copy,auto-copy', 'video-sync': 'audio',
                         'interpolation': 'no', 'scale': 'catmull_rom', 'dscale': 'mitchell',
                         'cscale': 'bilinear', 'dither-depth': 'auto', 'deband': 'no',
                         'vd-lavc-dr': 'no', 'framedrop': 'vo',
                         'blend-subtitles': 'no', 'vd-lavc-threads': str(min(4, os.cpu_count() or 2)),
                         'fbo-format': 'rgba8',
                         'gpu-dumb-mode': 'auto', 'hdr-compute-peak': 'no'})
        else:
            opts.update({'vid': 'no', 'vo': 'null', 'audio-display': 'no', 'demuxer-lavf-probesize': '1000000'})
        if self._silent:
            opts.update({'aid': 'no', 'ao': 'null', 'video-sync': 'desync', 'scale': 'bilinear', 'vd-lavc-threads': '2',
                         'hwdec': 'videotoolbox-copy' if sys.platform == 'darwin' else 'd3d11va-copy,nvdec-copy,auto-copy'})
        for key, value in opts.items():
            lib.mpv_set_option_string(handle, key.encode(), str(value).encode())
        code = lib.mpv_initialize(handle)
        if code < 0:
            raise MpvError(f'mpv_initialize() failed: {self._lib.error(code)}')
        lib.mpv_request_log_messages(handle, b'warn')
        for index, (name, fmt) in enumerate(self._OBSERVED, start=1):
            lib.mpv_observe_property(handle, index, name.encode(), fmt)
        self._thread = threading.Thread(target=self._event_loop, name='mpv-events', daemon=True)
        self._thread.start()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        _LIVE.discard(self)
        self._stop.set()
        self._level_timer.stop()
        self._pitch_idle.stop()
        widget = self._render_widget
        if widget is not None:
            try:
                widget.detach()
            except Exception:
                pass
        self._detach_render()
        if self._handle:
            try:
                self._lib_c.mpv_wakeup(self._handle)
            except Exception:
                pass
            try:
                self._cmd('quit')
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        handle, self._handle = self._handle, None
        if handle:
            try:
                self._lib_c.mpv_terminate_destroy(handle)
            except Exception:
                logger.debug('mpv terminate failed', exc_info=True)
        try:
            self._level_path.unlink()
        except OSError:
            pass

    def _event_loop(self) -> None:
        lib = self._lib_c
        while not self._stop.is_set() and self._handle:
            try:
                event = lib.mpv_wait_event(self._handle, 1.0)
            except Exception:
                break
            if not event:
                continue
            ev = event.contents
            try:
                self._dispatch(ev)
            except Exception:
                logger.debug('mpv event dispatch failed', exc_info=True)

    def _dispatch(self, ev: _MpvEvent) -> None:
        eid = ev.event_id
        if eid == EVENT_PROPERTY_CHANGE:
            prop = C.cast(ev.data, C.POINTER(_MpvEventProperty)).contents
            self._on_property(prop)
        elif eid == EVENT_FILE_LOADED:
            self._apply_filters(True)
            self._ensure_filters()
            self._set_prop('speed', f'{self._speed:.4f}')
            self._refresh_meta()
            self._duration = int(self._get_float('duration') * 1000)
            self.duration_changed.emit(self._duration)
            self.file_loaded.emit()
            self.status_changed.emit('loaded')
            self.tracks_changed.emit()
            self._set_state('playing' if not self._get_flag('pause') else 'paused')
        elif eid == EVENT_PLAYBACK_RESTART:
            self._ensure_filters()
            if self._video:
                logger.info('mpv video: codec=%s hwdec=%s',
                            self._get_str('video-codec'), self._get_str('hwdec-current') or 'no (SOFTWARE)')
        elif eid == EVENT_END_FILE:
            end = C.cast(ev.data, C.POINTER(_MpvEventEndFile)).contents
            if end.reason == END_FILE_EOF:
                self._set_state('stopped')
                self.status_changed.emit('ended')
            elif end.reason == END_FILE_ERROR:
                if end.error == ERROR_NOTHING_TO_PLAY and self._url and not self._retried:
                    self._reload_safe()
                    return
                message = self._lib.error(end.error) if end.error else 'Playback failed'
                self._fail(message)
            elif end.reason == END_FILE_STOP:
                self._set_state('stopped')
        elif eid == EVENT_LOG_MESSAGE:
            msg = C.cast(ev.data, C.POINTER(_MpvEventLogMessage)).contents
            text = (msg.text or b'').decode('utf-8', 'replace')
            self._on_log(f"{(msg.prefix or b'').decode('utf-8', 'replace')}: {text}".strip())

    def _on_property(self, prop: _MpvEventProperty) -> None:
        name = (prop.name or b'').decode('utf-8', 'replace')
        data = prop.data
        if name == 'pause':
            paused = bool(C.cast(data, C.POINTER(C.c_int)).contents.value) if data else False
            self._freeze_clock()
            self._set_state('paused' if paused else 'playing')
        elif name == 'time-pos' and data:
            ms = self._fix_pos(int(C.cast(data, C.POINTER(C.c_double)).contents.value * 1000))
            self._position = ms
            now = time.monotonic()
            if now >= self._next_pos_emit or abs(ms - self._last_pos_emit_ms) > 750:
                self._next_pos_emit = now + self._pos_interval
                self._last_pos_emit_ms = ms
                self.position_changed.emit(ms)
        elif name == 'duration' and data:
            self._duration = int(C.cast(data, C.POINTER(C.c_double)).contents.value * 1000)
            self.duration_changed.emit(self._duration)
        elif name == 'paused-for-cache' and data:
            stalled = bool(C.cast(data, C.POINTER(C.c_int)).contents.value)
            self._freeze_clock()
            self._stalled = stalled
            self.status_changed.emit('stalled' if stalled else 'loaded')
        elif name == 'cache-buffering-state' and data:
            value = C.cast(data, C.POINTER(C.c_double)).contents.value
            if value < 100:
                self.status_changed.emit('buffering')
        elif name == 'eof-reached' and data:
            if C.cast(data, C.POINTER(C.c_int)).contents.value:
                self.status_changed.emit('ended')
        elif name == 'track-list':
            self.tracks_changed.emit()
        elif name == 'metadata':
            self._refresh_meta()
        elif name == 'idle-active' and data:
            if C.cast(data, C.POINTER(C.c_int)).contents.value:
                self._set_state('stopped')

    def _fix_pos(self, raw: int) -> int:
        if not self._clocked():
            self._clock = None
            return raw
        dur = self._duration
        clock = self._clock_ms()
        if clock is None:
            clock = self._hint if self._hint is not None else raw
            self._hint = None
            self._clock = (clock, time.monotonic())
        return int(max(0, min(clock, dur) if dur > 0 else clock))

    def _clocked(self) -> bool:
        return self._rb_missing and abs(self._pitch) > 0.01

    def _clock_ms(self) -> Optional[float]:
        clk = self._clock
        if clk is None:
            return None
        base, t0 = clk
        if self._state != 'playing' or self._stalled:
            return base
        return base + (time.monotonic() - t0) * 1000.0 * self._speed

    def _freeze_clock(self) -> None:
        now = self._clock_ms()
        if now is not None:
            self._clock = (now, time.monotonic())

    def _on_log(self, text: str) -> None:
        self._log.append(text)
        low = text.lower()
        if (not self._rb_missing and 'rubberband' in low
                and any(w in low for w in ('error', 'fail', 'no such', 'not found', 'unknown'))):
            self._rb_missing = True
            self._apply_filters(True)

    def _reload_safe(self) -> None:
        if abs(self._pitch) > 0.01 and not getattr(self, '_lim_missing', False):
            logger.warning('mpv rejected the pitch limiter, retrying without it')
            self._lim_missing = True
            self._filter_key = None
            self._apply_filters(True)
            self._set_prop('start', f'{self._position / 1000.0:.3f}')
            self._cmd('loadfile', self._url, 'replace')
            self.play()
            return
        if '@rb' in (getattr(self, '_filter_key', None) or '') and not self._rb_missing:
            logger.warning('mpv could not start with rubberband, retrying with the resample pitch fallback')
            self._rb_missing = True
            self._apply_filters(True)
            self._set_prop('start', f'{self._position / 1000.0:.3f}')
            self._cmd('loadfile', self._url, 'replace')
            self.play()
            return
        logger.warning('mpv found nothing to play, retrying with a bare pipeline: %s', ' / '.join(self._log))
        self._retried = self._safe = True
        self._filter_key = None
        self._set_prop('audio-device', 'auto')
        self._set_prop('demuxer-lavf-probesize', '5000000')
        self._set_prop('demuxer-lavf-analyzeduration', '5')
        self._cmd('af', 'set', '')
        self._set_prop('start', f'{self._position / 1000.0:.3f}')
        self._cmd('loadfile', self._url, 'replace')
        self.play()

    def _set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.state_changed.emit(state)

    def _fail(self, message: str) -> None:
        logger.warning('mpv error: %s | %s', message, ' / '.join(self._log))
        self._set_state('stopped')
        self.status_changed.emit('error')
        self.error.emit(message)

    def _cmd(self, *args: str) -> int:
        if not self._handle:
            return -1
        encoded = [str(a).encode('utf-8') for a in args]
        array = (C.c_char_p * (len(encoded) + 1))(*encoded, None)
        return self._lib_c.mpv_command(self._handle, array)

    def _set_prop(self, name: str, value: str) -> int:
        if not self._handle:
            return -1
        return self._lib_c.mpv_set_property_string(self._handle, name.encode(), str(value).encode())

    def _get_str(self, name: str) -> str:
        if not self._handle:
            return ''
        ptr = self._lib_c.mpv_get_property_string(self._handle, name.encode())
        if not ptr:
            return ''
        try:
            return C.string_at(ptr).decode('utf-8', 'replace')
        finally:
            self._lib_c.mpv_free(ptr)

    def _get_float(self, name: str) -> float:
        try:
            return float(self._get_str(name) or 0.0)
        except ValueError:
            return 0.0

    def _get_flag(self, name: str) -> bool:
        return self._get_str(name).strip() in ('yes', 'true', '1')

    @property
    def url(self) -> str:
        return self._url

    @property
    def state(self) -> str:
        return self._state

    def is_playing(self) -> bool:
        return self._state == 'playing'

    def is_seekable(self) -> bool:
        return self._get_flag('seekable')

    def position(self) -> int:
        clock = self._clock_ms()
        if clock is not None and self._clocked():
            dur = self._duration
            return int(max(0, min(clock, dur) if dur > 0 else clock))
        return self._position

    def duration(self) -> int:
        return self._duration

    def load(self, url: str, headers: Optional[dict] = None, referer: Optional[str] = None,
             start_ms: int = 0, live: bool = False) -> None:
        if not self._handle:
            return
        self._url = url
        self._clock = None
        self._stalled = False
        self._hint = max(0, start_ms)
        self._position = 0
        self._duration = 0
        self._meta = {}
        self._log.clear()
        self._safe = self._retried = False
        self._set_state('stopped')
        self.status_changed.emit('loading')
        if headers or referer:
            fields = ','.join(f'{k}: {v}'.replace('\r', '').replace('\n', '').replace(',', '\\,') for k, v in (headers or {}).items() if v)
            self._set_prop('http-header-fields', fields)
            self._set_prop('referrer', referer or '')
        else:
            self._set_prop('http-header-fields', '')
            self._set_prop('referrer', '')
        self._set_prop('cache', 'yes')
        self._tune_cache(url, live)
        if start_ms > 0:
            self._set_prop('start', f'{start_ms / 1000.0:.3f}')
        else:
            self._set_prop('start', '0')
        if (abs(self._pitch) > 0.01 or self._level_on
                or any(abs(g) > 0.05 for g in (getattr(self, '_eq', None) or ()))
                or self._keeps_rubberband()):
            self._apply_filters(True)
        self._cmd('loadfile', url, 'replace')
        self.play()

    def _tune_cache(self, url: str, live: bool) -> None:
        if live:
            fwd, back, secs = ('8MiB' if self._video else '2MiB'), '1MiB', '4'
        elif '://' not in url or url.startswith('file://'):
            fwd, back, secs = ('16MiB' if self._video else '2MiB'), ('4MiB' if self._video else '0'), '4'
        else:
            fwd, back, secs = ('16MiB' if self._video else '6MiB'), ('4MiB' if self._video else '1MiB'), '4'
        if self._silent:
            fwd, back = '2MiB', '0'
        self._set_prop('demuxer-max-bytes', fwd)
        self._set_prop('demuxer-max-back-bytes', back)
        self._set_prop('cache-secs', secs)

    def play(self) -> None:
        self._set_prop('pause', 'no')

    def pause(self) -> None:
        self._set_prop('pause', 'yes')

    def toggle_pause(self) -> None:
        self._set_prop('pause', 'no' if self._get_flag('pause') else 'yes')

    def stop(self) -> None:
        self._url = ''
        self._cmd('stop')
        self._set_state('stopped')

    def seek(self, ms: int) -> None:
        ms = max(0, int(ms))
        self._position = ms
        self._clock = (float(ms), time.monotonic()) if self._clocked() else None
        self._hint = ms
        self._cmd('seek', f'{ms / 1000.0:.3f}', 'absolute')

    def set_volume(self, value: float) -> None:
        self._volume = max(0.0, min(1.0, float(value))) * 100.0
        self._set_prop('volume', f'{self._volume:.2f}')

    def volume(self) -> float:
        return self._volume / 100.0

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        self._set_prop('mute', 'yes' if muted else 'no')

    def is_muted(self) -> bool:
        return self._muted

    def set_speed(self, speed: float) -> None:
        speed = max(0.1, min(8.0, float(speed)))
        if speed == self._speed and getattr(self, '_speed_set', False):
            return
        self._freeze_clock()
        self._speed, self._speed_set = speed, True
        self._set_prop('audio-pitch-correction', 'yes')
        self._set_prop('speed', f'{self._speed:.4f}')

    def speed(self) -> float:
        return self._speed

    def set_pitch(self, semitones: float) -> None:
        semitones = float(semitones)
        if semitones == self._pitch and getattr(self, '_pitch_set', False):
            return
        self._pitch_set = True
        was = self.position()
        self._pitch = semitones
        self._clock = (float(was), time.monotonic()) if self._clocked() and self._duration else None
        self._hint = was if self._clocked() else None
        self._apply_filters()
        if abs(self._pitch) <= 0.01:
            self._pitch_idle.start()
        else:
            self._pitch_idle.stop()

    def _drop_idle_pitch(self) -> None:
        if abs(self._pitch) <= 0.01 and abs(self._speed - 1.0) <= 0.001 and self._keeps_rubberband():
            self._rb_in = False
            self._apply_filters()

    def set_pitch_correction(self, on: bool) -> None:
        self._set_prop('audio-pitch-correction', 'yes' if on else 'no')

    def set_eq(self, gains: Optional[list[float]]) -> None:
        self._eq = list(gains or [])
        self._apply_filters()

    def set_level_meter(self, on: bool) -> None:
        if on == self._level_on:
            return
        self._level_on = bool(on)
        if on:
            try:
                self._level_path.unlink()
            except OSError:
                pass
            self._level_timer.start()
        else:
            self._level_timer.stop()
            try:
                self._level_path.unlink()
            except OSError:
                pass
        self._apply_filters()

    def _poll_level(self) -> None:
        if not self._level_on or self._state != 'playing':
            return
        try:
            db = float(self._get_str('af-metadata/lvl/lavfi.astats.Overall.RMS_level'))
        except ValueError:
            return
        self.level.emit(min(1.0, max(0.0, 10 ** (db / 20.0))))

    def _pitch_stage(self) -> str:
        q = 2 ** (self._pitch / 12.0)
        if not self._rb_missing:
            return (f'@rb:rubberband=pitch-scale={q:.5f}:engine={self._rb_engine}:pitch=consistency:'
                    f'formant=shifted:channels=together:transients=mixed:detector=compound:phase=laminar')
        return f'aresample=48000,asetrate={48000 * q:.3f},aresample=48000,atempo={1 / q:.5f}'

    def _lim_stage(self) -> str:
        return '@lim:lavfi=[alimiter=level=0:limit=0.97:attack=7:release=300:latency=1]'

    def _chain_alive(self, label: str) -> bool:
        return f'"{label}"' in self._get_str('af') or f'@{label}' in self._get_str('af')

    def _keeps_rubberband(self) -> bool:
        return getattr(self, '_rb_in', False) and not self._rb_missing

    def _send_pitch(self) -> bool:
        q = 2 ** (self._pitch / 12.0)
        return self._cmd('af-command', 'rb', 'set-pitch', f'{q:.5f}') >= 0

    def _apply_filters(self, force: bool = False) -> None:
        if self._safe:
            return
        pitched = abs(self._pitch) > 0.01
        rubber = not self._rb_missing and (pitched or (not force and self._keeps_rubberband()))
        lim = rubber and not getattr(self, '_lim_missing', False)
        gains = tuple(getattr(self, '_eq', None) or ())
        label = 'lvl' if self._level_on else 'fx'
        struct = (self._level_on, rubber, lim, pitched and self._rb_missing, gains, self._rb_missing)
        if (not force and rubber and struct == getattr(self, '_struct', None)
                and getattr(self, '_rb_ok', False) and self._send_pitch()):
            return
        was = self.position()
        graph: list[str] = []
        if self._level_on:
            graph.append('astats=metadata=1:reset=4:measure_perchannel=none:measure_overall=RMS_level')
        if pitched and self._rb_missing:
            graph.append(self._pitch_stage())
        if gains:
            for freq, gain in zip((32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000), gains):
                if abs(gain) > 0.05:
                    graph.append(f'equalizer=f={freq}:t=o:w=1:g={gain:.2f}')
        chain = [f'@{label}:lavfi=[' + ','.join(graph) + ']'] if graph else []
        if rubber:
            chain.append(self._pitch_stage())
        if lim:
            chain.append(self._lim_stage())
        key = ','.join(chain)
        if not force and key == getattr(self, '_filter_key', None):
            return
        self._struct, self._rb_ok, self._filter_key = struct, False, key
        code = self._cmd('af', 'set', key)
        if code < 0 and rubber:
            if lim:
                self._lim_missing = True
                self._filter_key = None
                self._apply_filters(True)
                return
            if self._rb_engine == 'finer':
                logger.info('rubberband R3 rejected (%s); trying R2', self._lib.error(code))
                self._rb_engine = 'faster'
                self._apply_filters(True)
                return
            logger.info('rubberband unavailable (%s); using resample fallback', self._lib.error(code))
            self._rb_missing = True
            self._apply_filters(True)
            return
        if code < 0:
            logger.debug('mpv rejected filter chain %r: %s', key, self._lib.error(code))
            return
        self._rb_ok = self._rb_in = rubber
        if not force and self._duration and was > 0:
            self.seek(was)

    def _ensure_filters(self) -> None:
        want = self._keeps_rubberband() or abs(self._pitch) > 0.01 or self._level_on or any(abs(g) > 0.05 for g in (getattr(self, '_eq', None) or ()))
        if not want or self._safe:
            return
        label = 'lvl' if self._level_on else 'fx'
        alive = self._chain_alive('rb') if getattr(self, '_rb_ok', False) else True
        if getattr(self, '_rb_ok', False) and not getattr(self, '_lim_missing', False):
            alive = alive and self._chain_alive('lim')
        if self._level_on or any(abs(g) > 0.05 for g in (getattr(self, '_eq', None) or ())) or self._rb_missing:
            alive = alive and self._chain_alive(label)
        if not alive:
            self._apply_filters(True)
        elif getattr(self, '_rb_ok', False):
            self._send_pitch()

    def _track_count(self) -> int:
        try:
            return int(self._get_str('track-list/count') or 0)
        except ValueError:
            return 0

    def _tracks(self, kind: str) -> list[dict]:
        out: list[dict] = []
        for i in range(self._track_count()):
            if self._get_str(f'track-list/{i}/type') != kind:
                continue
            item = {key: self._get_str(f'track-list/{i}/{key}') for key in _TRACK_PROPS}
            if item.get('albumart') == 'yes':
                continue
            item['index'] = int(item['id'] or 0)
            out.append(item)
        return out

    def audio_tracks(self) -> list[dict]:
        return self._tracks('audio')

    def subtitle_tracks(self) -> list[dict]:
        return self._tracks('sub')

    def set_audio_track(self, index: int) -> None:
        self._set_prop('aid', str(index))

    def set_subtitle_track(self, index: int) -> None:
        self._set_prop('sid', str(index) if index >= 0 else 'no')

    def add_subtitle_file(self, path: str, select: bool = True) -> None:
        self._cmd('sub-add', path, 'select' if select else 'auto')

    def set_audio_channels(self, layout: str = 'auto-safe') -> None:
        self._set_prop('audio-channels', layout)

    def set_loop(self, on: bool) -> None:
        self._set_prop('loop-file', 'inf' if on else 'no')

    def set_subtitle_delay(self, ms: int) -> None:
        self._set_prop('sub-delay', f'{int(ms) / 1000.0:.3f}')

    def video_size(self) -> tuple[int, int]:
        for wname, hname in (('dwidth', 'dheight'), ('width', 'height')):
            try:
                w = int(float(self._get_str(wname) or 0))
                h = int(float(self._get_str(hname) or 0))
            except ValueError:
                continue
            if w > 0 and h > 0:
                return w, h
        return 0, 0

    def grab_image(self) -> Optional[QImage]:
        if not self._handle:
            return None
        values = (_MpvNode * 2)()
        values[0].format = FORMAT_STRING
        values[0].u.string = b'screenshot-raw'
        values[1].format = FORMAT_STRING
        values[1].u.string = b'video'
        node_list = _MpvNodeList(2, values, None)
        args = _MpvNode()
        args.format = FORMAT_NODE_ARRAY
        args.u.list = C.cast(C.pointer(node_list), C.c_void_p)
        result = _MpvNode()
        code = self._lib_c.mpv_command_node(self._handle, C.byref(args), C.byref(result))
        if code < 0:
            return None
        try:
            if result.format != FORMAT_NODE_MAP:
                return None
            nodes = C.cast(result.u.list, C.POINTER(_MpvNodeList)).contents
            info: dict = {}
            for i in range(nodes.num):
                key = (nodes.keys[i] or b'').decode('utf-8', 'replace')
                node = nodes.values[i]
                if node.format == FORMAT_STRING:
                    info[key] = (node.u.string or b'').decode('utf-8', 'replace')
                elif node.format == FORMAT_INT64:
                    info[key] = int(node.u.int64)
                elif node.format == FORMAT_BYTE_ARRAY:
                    blob = C.cast(node.u.ba, C.POINTER(_MpvByteArray)).contents
                    info[key] = C.string_at(blob.data, blob.size)
            data = info.get('data')
            width, height, stride = int(info.get('w') or 0), int(info.get('h') or 0), int(info.get('stride') or 0)
            fmt = info.get('format') or 'rgb0'
            if not isinstance(data, (bytes, bytearray)) or width <= 0 or height <= 0:
                return None
            mapping = {'rgb0': QImage.Format.Format_RGBA8888,
                       'bgr0': QImage.Format.Format_ARGB32,
                       'rgb24': QImage.Format.Format_RGB888,
                       'bgr24': QImage.Format.Format_BGR888}
            if fmt not in mapping:
                return None
            return QImage(data, width, height, stride, mapping[fmt]).copy()
        finally:
            self._lib_c.mpv_free_node_contents(C.byref(result))

    def _refresh_meta(self) -> None:
        meta = {
            'title': self._get_str('metadata/by-key/title') or self._get_str('media-title'),
            'artist': self._get_str('metadata/by-key/artist'),
            'album': self._get_str('metadata/by-key/album'),
            'bitrate': self._get_str('audio-bitrate'),
            'cover': self._get_str('metadata/by-key/coverart'),
        }
        if meta != self._meta:
            self._meta = meta
            self.meta_changed.emit(dict(meta))

    def metadata(self) -> dict:
        return dict(self._meta)

    def attach_render(self, widget, get_proc_address: Callable[[str], int], sw_only: bool = False) -> bool:
        self._detach_render()
        if not self._handle:
            return False
        lib = self._lib_c
        self._render_widget = widget
        self._gl_proc = get_proc_address
        self._proc_cache = {}
        self._gl_get_proc = _GET_PROC(self._get_proc)
        init = _MpvOpenGLInitParams(C.cast(self._gl_get_proc, C.c_void_p), None)
        self._gl_init = init
        ctx = C.c_void_p()
        self._sw = False
        for kind in ((b'sw',) if sw_only else (b'opengl', b'sw')):
            api = C.c_char_p(kind)
            params = (_MpvRenderParam * 3)(
                _MpvRenderParam(RENDER_PARAM_API_TYPE, C.cast(api, C.c_void_p)),
                _MpvRenderParam(RENDER_PARAM_OPENGL_INIT_PARAMS, C.cast(C.pointer(init), C.c_void_p)) if kind == b'opengl'
                else _MpvRenderParam(0, None),
                _MpvRenderParam(0, None),
            )
            self._gl_ctx = api
            code = lib.mpv_render_context_create(C.byref(ctx), C.c_void_p(self._handle), params)
            if code >= 0:
                self._sw = kind == b'sw'
                break
            logger.warning('mpv %s render context failed: %s', kind.decode(), self._lib.error(code))
        else:
            return False
        self._render = ctx
        self._update_pending = False
        self._render_cb = _UPDATE_CB(self._on_mpv_update)
        lib.mpv_render_context_set_update_callback(ctx, self._render_cb, None)
        if self._sw:
            self._sw_size = (C.c_int * 2)(1, 1)
            self._sw_fmt = C.c_char_p(b'bgr0')
            self._sw_stride = C.c_size_t(0)
            self._rf_block = C.c_int(0)
            self._rf_params = (_MpvRenderParam * 6)(
                _MpvRenderParam(RENDER_PARAM_SW_SIZE, C.cast(self._sw_size, C.c_void_p)),
                _MpvRenderParam(RENDER_PARAM_SW_FORMAT, C.cast(self._sw_fmt, C.c_void_p)),
                _MpvRenderParam(RENDER_PARAM_SW_STRIDE, C.cast(C.pointer(self._sw_stride), C.c_void_p)),
                _MpvRenderParam(RENDER_PARAM_SW_POINTER, None),
                _MpvRenderParam(RENDER_PARAM_BLOCK_FOR_TARGET_TIME, C.cast(C.pointer(self._rf_block), C.c_void_p)),
                _MpvRenderParam(0, None),
            )
            return True
        self._rf_target = _MpvOpenGLFBO(0, 1, 1, 0)
        self._rf_flip = C.c_int(1)
        self._rf_block = C.c_int(0)
        self._rf_params = (_MpvRenderParam * 4)(
            _MpvRenderParam(RENDER_PARAM_OPENGL_FBO, C.cast(C.pointer(self._rf_target), C.c_void_p)),
            _MpvRenderParam(RENDER_PARAM_FLIP_Y, C.cast(C.pointer(self._rf_flip), C.c_void_p)),
            _MpvRenderParam(RENDER_PARAM_BLOCK_FOR_TARGET_TIME, C.cast(C.pointer(self._rf_block), C.c_void_p)),
            _MpvRenderParam(0, None),
        )
        return True

    def _get_proc(self, _ctx, name) -> int:
        key = name or b''
        addr = self._proc_cache.get(key)
        if addr is None:
            try:
                addr = int(self._gl_proc(key.decode('utf-8', 'replace')) or 0)
            except Exception:
                logger.debug('GL proc lookup failed for %r', name, exc_info=True)
                addr = 0
            self._proc_cache[key] = addr
        return addr

    def _on_mpv_update(self, _data) -> None:
        if self._update_pending:
            return
        self._update_pending = True
        self._render_update.emit()

    def _do_render_update(self) -> None:
        self._update_pending = False
        widget = self._render_widget
        if widget is not None:
            try:
                widget.mpv_update()
            except RuntimeError:
                pass

    def detach_render(self) -> None:
        self._detach_render()

    def _detach_render(self) -> None:
        ctx, self._render = self._render, None
        self._rf_params = None
        if ctx is not None:
            try:
                self._lib_c.mpv_render_context_set_update_callback(ctx, _UPDATE_CB(), None)
                self._lib_c.mpv_render_context_free(ctx)
            except Exception:
                logger.debug('mpv render free failed', exc_info=True)
        self._render_cb = None
        self._render_widget = None

    @property
    def software(self) -> bool:
        return self._sw

    def render_frame_sw(self, image: QImage) -> bool:
        if self._render is None or self._rf_params is None:
            return False
        lib = self._lib_c
        lib.mpv_render_context_update(self._render)
        self._sw_size[0], self._sw_size[1] = image.width(), image.height()
        self._sw_stride.value = image.bytesPerLine()
        self._rf_params[3].data = C.addressof(C.c_char.from_buffer(image.bits()))
        return lib.mpv_render_context_render(self._render, self._rf_params) >= 0

    def render_frame(self, fbo: int, width: int, height: int) -> bool:
        if self._render is None or self._rf_params is None:
            return False
        lib = self._lib_c
        lib.mpv_render_context_update(self._render)
        target = self._rf_target
        target.fbo, target.w, target.h = int(fbo), max(1, int(width)), max(1, int(height))
        if lib.mpv_render_context_render(self._render, self._rf_params) < 0:
            return False
        lib.mpv_render_context_report_swap(self._render)
        return True


def decode_frames(path: str, target: Callable[[int, int], tuple[int, int]], max_frames: int = 1,
                  budget: int = 32 * 1024 * 1024, timeout: float = 5.0) -> list[tuple[QImage, int]]:
    core = _Lib.get()
    lib = core.lib
    locale.setlocale(locale.LC_NUMERIC, 'C')
    handle = lib.mpv_create()
    if not handle:
        raise MpvError('mpv_create() failed')
    ctx = C.c_void_p()
    frames: list[tuple[QImage, float]] = []
    duration = 0.0

    def get(name: str) -> str:
        ptr = lib.mpv_get_property_string(handle, name.encode())
        if not ptr:
            return ''
        try:
            return C.string_at(ptr).decode('utf-8', 'replace')
        finally:
            lib.mpv_free(ptr)

    def command(*args: str) -> None:
        lib.mpv_command(handle, (C.c_char_p * (len(args) + 1))(*(a.encode() for a in args), None))

    try:
        for key, value in (('config', 'no'), ('terminal', 'no'), ('load-scripts', 'no'), ('ytdl', 'no'),
                           ('vo', 'libmpv'), ('ao', 'null'), ('aid', 'no'), ('sid', 'no'), ('hwdec', 'no'),
                           ('pause', 'yes'), ('keep-open', 'yes'), ('speed', '100'), ('osd-level', '0'), ('vd-lavc-threads', '2'), ('keepaspect', 'no')):
            lib.mpv_set_option_string(handle, key.encode(), value.encode())
        if lib.mpv_initialize(handle) < 0:
            raise MpvError('mpv_initialize() failed')
        api = C.c_char_p(b'sw')
        params = (_MpvRenderParam * 2)(_MpvRenderParam(RENDER_PARAM_API_TYPE, C.cast(api, C.c_void_p)),
                                       _MpvRenderParam(0, None))
        if lib.mpv_render_context_create(C.byref(ctx), C.c_void_p(handle), params) < 0:
            raise MpvError('mpv software render context unavailable')
        size = (C.c_int * 2)()
        fmt = C.c_char_p(b'bgr0')
        stride = C.c_size_t()
        block = C.c_int(0)
        render = (_MpvRenderParam * 6)(
            _MpvRenderParam(RENDER_PARAM_SW_SIZE, C.cast(size, C.c_void_p)),
            _MpvRenderParam(RENDER_PARAM_SW_FORMAT, C.cast(fmt, C.c_void_p)),
            _MpvRenderParam(RENDER_PARAM_SW_STRIDE, C.cast(C.pointer(stride), C.c_void_p)),
            _MpvRenderParam(RENDER_PARAM_SW_POINTER, None),
            _MpvRenderParam(RENDER_PARAM_BLOCK_FOR_TARGET_TIME, C.cast(C.pointer(block), C.c_void_p)),
            _MpvRenderParam(0, None))
        # libmpv wants the pointer and stride aligned to 64 bytes, so it renders into
        # our own cleared buffer rather than straight into a QImage.
        raw = view = None

        def draw() -> bool:
            return lib.mpv_render_context_render(ctx, render) >= 0

        def snapshot() -> QImage:
            data = bytearray(view)
            data[3::4] = b'\xff' * (len(data) // 4)  # bgr0 leaves the alpha byte undefined
            padded = QImage(data, stride.value // 4, size[1], stride.value, QImage.Format.Format_RGB32)
            return padded.copy(0, 0, size[0], size[1])

        fresh = False

        def wait(done: Callable[[int], bool]) -> bool:
            nonlocal fresh
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                event = lib.mpv_wait_event(handle, 0.002).contents.event_id
                if event in (EVENT_END_FILE, EVENT_SHUTDOWN):
                    return False
                if lib.mpv_render_context_update(ctx) & 1 and view is not None:
                    fresh = draw()
                if done(event):
                    return True
            return False

        command('loadfile', path)
        if not wait(lambda event: event == EVENT_PLAYBACK_RESTART):
            return []
        width, height = int(get('dwidth') or 0), int(get('dheight') or 0)
        if width <= 0 or height <= 0 or width * height > 20_000_000:
            return []
        out_w, out_h = target(width, height)
        row = (out_w * 4 + 63) & ~63
        raw = (C.c_ubyte * (row * out_h + 63))()
        offset = -C.addressof(raw) % 64
        view = (C.c_ubyte * (row * out_h)).from_buffer(raw, offset)
        size[0], size[1], stride.value = out_w, out_h, row
        render[3].data = C.addressof(view)
        duration = float(get('duration') or 0)
        step = 1.5 / float(get('container-fps') or 25)
        limit = max(1, min(max_frames, budget // max(1, out_w * out_h * 4)))
        while draw():
            pos = float(get('time-pos') or 0)
            frames.append((snapshot(), pos))
            if len(frames) >= limit or pos + step > duration or get('eof-reached') == 'yes':
                break
            fresh = False
            command('frame-step')
            if not wait(lambda _event: get('eof-reached') == 'yes'
                        or (fresh and get('pause') == 'yes' and float(get('time-pos') or 0) > pos)):
                break
            if float(get('time-pos') or 0) <= pos:
                break
    finally:
        if ctx:
            lib.mpv_render_context_free(ctx)
        lib.mpv_terminate_destroy(handle)
    ends = [pos for _, pos in frames[1:]]
    if frames:
        ends.append(frames[-1][1] + ends[-1] - frames[-2][1] if ends else duration)
    return [(frame, round(min(0.5, max(0.02, end - pos)) * 1000)) for (frame, pos), end in zip(frames, ends)]


class MpvFrameSink(QObject):
    frame_ready = Signal(QImage)
    error = Signal(str)

    def __init__(self, parent: Optional[QObject] = None, max_width: int = 640, loop: bool = True) -> None:
        super().__init__(parent)
        self._max_w = max(16, int(max_width))
        self._image = QImage()
        self.player = MpvPlayer(self, video=True, silent=True)
        self.player.error.connect(self.error)
        self.destroyed.connect(lambda *_, player=self.player: player.close())
        self.player.set_loop(loop)
        if not self.player.attach_render(self, lambda _name: 0, sw_only=True):
            self.player.close()
            raise MpvError('mpv software render context unavailable')

    def load(self, url: str) -> None:
        self.player.load(url)

    def play(self) -> None:
        self.player.play()

    def pause(self) -> None:
        self.player.pause()

    def stop(self) -> None:
        self.player.stop()

    def close(self) -> None:
        self.player.close()

    def mpv_update(self) -> None:
        w, h = self.player.video_size()
        if w <= 0 or h <= 0:
            w, h = self._max_w, self._max_w * 9 // 16
        width = max(16, min(w, self._max_w) & ~15)
        size = QSize(width, max(2, round(width * h / w)))
        if self._image.size() != size:
            self._image = QImage(size, QImage.Format.Format_RGB32)
        if self.player.render_frame_sw(self._image):
            self.frame_ready.emit(self._image.copy())

    def detach(self) -> None:
        pass
