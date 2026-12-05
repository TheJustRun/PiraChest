from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
import weakref
from collections import OrderedDict
from urllib.parse import urlsplit
from urllib.request import url2pathname

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QImage, QImageReader, QPainter, QPainterPath, QPixmap
from shiboken6 import isValid as _alive

from src.core.cache import looks_image
from src.core.config import paths
from src.core.worker import CPU, IO, Priority, engine

logger = logging.getLogger(__name__)

COVER = 0
FIT = 1
FRAME = 2

_STORE = os.path.join(paths.cache_dir, 'images')
_MAX_BYTES = 16 * 1024 * 1024
_PIXMAP_BUDGET = 64 * 1024 * 1024
_DISK_BUDGET = 512 * 1024 * 1024
_MISS_TTL = 6.0
_COOLDOWN = 5.0
_TOUCH_AFTER = 6 * 3600.0
_SWATCH = 40
_THUMB = 512
_LQ_DPR = 1.25
_COLOR_LIMIT = 512
_AVIF_MAX_PIXELS = 20_000_000
_AVIF_ANIM_WIDTH = 480
_AVIF_ANIM_FRAMES = 120
_AVIF_ANIM_BUDGET = 32 * 1024 * 1024
_TRIM_EVERY = 64 * 1024 * 1024
_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
       'Chrome/124.0 Safari/537.36')
_WIKIMEDIA_UA = 'PiraChest/1.0 (desktop app; +https://github.com/) httpx'
_FALLBACK_COLORS = ('#5b1a4a', '#1c2a4a', '#150a17', '#3a1230', '#241436')

QImageReader.setAllocationLimit(64)

_client = None
_client_lock = threading.Lock()
_cooldown: dict[str, float] = {}
_cooldown_lock = threading.Lock()
_trim_growth = 0
_trim_scheduled = False
_trim_lock = threading.Lock()


def _request_trim() -> None:
    global _trim_scheduled
    with _trim_lock:
        if _trim_scheduled:
            return
        _trim_scheduled = True
    engine().submit(_trim_store, priority=Priority.PREFETCH, pool=IO)


def _note_store_growth(size: int) -> None:
    global _trim_growth
    with _trim_lock:
        _trim_growth += max(0, int(size))
        due = _trim_growth >= _TRIM_EVERY
    if due:
        _request_trim()


def _http_client():
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                import httpx

                from .net import LazyHttpClient, shared_ssl_context
                _client = LazyHttpClient(
                    headers={'User-Agent': _UA, 'Accept': 'image/*,*/*;q=0.8', 'Accept-Encoding': 'gzip, deflate'},
                    follow_redirects=True, trust_env=False, timeout=httpx.Timeout(25.0, connect=12.0),
                    limits=httpx.Limits(max_connections=16, max_keepalive_connections=16),
                    verify=shared_ssl_context(),
                )
    return _client


class _Quiet(Exception):
    quiet = True


def _is_local(src: str) -> bool:
    return src.startswith('file://') or '://' not in src


def _local_path(src: str) -> str:
    if src.startswith('file://'):
        parts = urlsplit(src)
        if parts.netloc and parts.netloc.lower() != 'localhost':
            raise _Quiet(f'refusing artwork from a network share: {src}')
        return url2pathname(parts.path)
    if src.lstrip().startswith(('\\\\', '//')):
        raise _Quiet(f'refusing artwork from a network share: {src}')
    return src


def _slot(src: str) -> str:
    digest = hashlib.blake2b(src.encode('utf-8', 'ignore'), digest_size=16).hexdigest()
    return os.path.join(_STORE, digest[:2], digest[2:])


def _cached(path: str) -> bool:
    root = os.path.normcase(os.path.abspath(paths.cache_dir)) + os.sep
    return os.path.normcase(os.path.abspath(path)).startswith(root)


def _rm(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _headers(url: str) -> dict:
    parts = urlsplit(url)
    host = parts.netloc.lower()
    if host == 'wikimedia.org' or host.endswith('.wikimedia.org'):
        return {'User-Agent': _WIKIMEDIA_UA}
    origin = f'{parts.scheme}://{parts.netloc}'
    return {'Referer': origin + '/', 'Origin': origin}


_host_sems: dict = {}


def _host_sem(host: str):
    with _cooldown_lock:
        sem = _host_sems.get(host)
        if sem is None:
            sem = _host_sems[host] = threading.BoundedSemaphore(6)
        return sem


def _download(url: str, dest: str) -> None:
    import httpx
    host = urlsplit(url).netloc.lower()
    for attempt in range(3):
        with _cooldown_lock:
            wait = _cooldown.get(host, 0.0) - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, _COOLDOWN))
        try:
            with _host_sem(host):
                _download_once(url, dest)
            return
        except (httpx.ConnectError, httpx.TimeoutException):
            if attempt == 2:
                raise
            time.sleep(0.4 * (attempt + 1))


def _download_once(url: str, dest: str) -> None:
    import httpx
    host = urlsplit(url).netloc.lower()
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = f'{dest}.{os.getpid()}.{threading.get_ident()}.part'
    try:
        size = 0
        with _http_client().stream('GET', url, headers=_headers(url)) as resp:
            resp.raise_for_status()
            with open(tmp, 'wb') as fh:
                for chunk in resp.iter_bytes(1 << 16):
                    size += len(chunk)
                    if size > _MAX_BYTES:
                        raise ValueError('image exceeds size limit')
                    fh.write(chunk)
        if not size:
            raise ValueError('empty image response')
        if not looks_image(tmp):
            raise _Quiet('response is not an image')
        try:
            os.replace(tmp, dest)
        except PermissionError:
            if not os.path.exists(dest):
                raise
            return
        _note_store_growth(size)
    except httpx.HTTPError as exc:
        exc.quiet = True
        if isinstance(exc, httpx.ConnectError):
            with _cooldown_lock:
                _cooldown[host] = time.monotonic() + _COOLDOWN
        raise
    finally:
        _rm(tmp)


def _resolve(src: str) -> str:
    if _is_local(src):
        return _local_path(src)
    slot = _slot(src)
    try:
        age = time.time() - os.stat(slot).st_mtime
    except OSError:
        _download(src, slot)
        return slot
    if not looks_image(slot):
        _rm(slot)
        _download(src, slot)
        return slot
    if age > _TOUCH_AFTER:
        try:
            os.utime(slot)
        except OSError:
            pass
    return slot


def _trim_store() -> None:
    global _trim_growth, _trim_scheduled
    try:
        files, total = [], 0
        for root, _dirs, names in os.walk(_STORE):
            for name in names:
                path = os.path.join(root, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if name.endswith('.part') and time.time() - st.st_mtime > 3600:
                    _rm(path)
                    continue
                files.append((st.st_mtime, st.st_size, path))
                total += st.st_size
        if total <= _DISK_BUDGET:
            return
        for _mtime, size, path in sorted(files):
            _rm(path)
            total -= size
            if total <= _DISK_BUDGET * 0.8:
                break
    finally:
        with _trim_lock:
            _trim_growth = 0
            _trim_scheduled = False


def _wipe_store() -> None:
    for root, _dirs, names in os.walk(_STORE):
        for name in names:
            _rm(os.path.join(root, name))


_dpr_value: float | None = None
_dpr_hooked = False
_hooked_screens: set[int] = set()


def _reset_dpr(*_args) -> None:
    global _dpr_value
    _dpr_value = None


def _dpr() -> float:
    global _dpr_value, _dpr_hooked
    if _dpr_value is not None:
        return _dpr_value
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return 1.0
    _dpr_value = round(screen.devicePixelRatio(), 2)
    if not _dpr_hooked:
        _dpr_hooked = True
        app = QGuiApplication.instance()
        if app is not None:
            app.primaryScreenChanged.connect(_reset_dpr)
            app.screenAdded.connect(_reset_dpr)
            app.screenRemoved.connect(_reset_dpr)
    if id(screen) not in _hooked_screens:
        _hooked_screens.add(id(screen))
        try:
            screen.logicalDotsPerInchChanged.connect(_reset_dpr)
        except (RuntimeError, TypeError):
            pass
    return _dpr_value


def _dims(size) -> tuple[int, int]:
    if isinstance(size, QSize):
        return max(0, size.width()), max(0, size.height())
    if isinstance(size, (tuple, list)):
        return max(0, int(size[0])), max(0, int(size[1]))
    value = max(0, int(size))
    return value, value


def _thumb(path: str, pw: int, ph: int) -> str:
    if max(pw, ph) > _THUMB:
        return path
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return path
    out = _slot(f'{path}|{stamp}|{_THUMB}') + '.t'
    if os.path.isfile(out):
        return out
    reader = QImageReader(path)
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)
    size = reader.size()
    big = max(size.width(), size.height())
    if big <= _THUMB:
        return path
    reader.setScaledSize(QSize(max(1, size.width() * _THUMB // big), max(1, size.height() * _THUMB // big)))
    image = reader.read()
    if image.isNull():
        return path
    tmp = f'{out}.{threading.get_ident()}.part'
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if image.save(tmp, 'PNG' if image.hasAlphaChannel() else 'JPEG', 80):
            os.replace(tmp, out)
            return out
    except OSError:
        pass
    _rm(tmp)
    return path


def _key(src, size, mode: int, hq: bool) -> tuple:
    width, height = _dims(size)
    hq = hq or mode == FIT
    return str(src), width, height, mode, _dpr() if hq else min(_dpr(), _LQ_DPR), hq


def _decode(path: str, width: int, height: int, mode: int, dpr: float, hq: bool) -> QImage:
    pw, ph = round(width * dpr), round(height * dpr)
    if not hq:
        path = _thumb(path, pw, ph)
    reader = QImageReader(path)
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)
    native = reader.size()
    known = pw > 0 and ph > 0 and native.isValid() and native.width() > 0 and native.height() > 0
    pick = max if mode == COVER else min
    if known:
        scale = pick(pw / native.width(), ph / native.height())
        tw, th = max(1, round(native.width() * scale)), max(1, round(native.height() * scale))
        reader.setScaledSize(QSize(tw, th))
        if mode == COVER:
            reader.setScaledClipRect(QRect((tw - pw) // 2, (th - ph) // 2, min(pw, tw), min(ph, th)))
    image = reader.read()
    if image.isNull():
        image = _decode_avif(path, pw, ph, mode)
        image = _fit(image, pw, ph, mode)
    if image.isNull():
        return image
    if not known and pw > 0 and ph > 0:
        image = _fit(image, pw, ph, mode)
    if mode == FRAME:
        image = _frame(image, pw, ph, dpr)
    fmt = QImage.Format.Format_ARGB32_Premultiplied if image.hasAlphaChannel() else QImage.Format.Format_RGB32
    if image.format() != fmt:
        image = image.convertToFormat(fmt)
    image.setDevicePixelRatio(dpr)
    return image


def _frame(image: QImage, pw: int, ph: int, dpr: float = 1.0) -> QImage:
    if image.isNull() or pw <= 0 or ph <= 0 or image.height() <= 0:
        return image
    ratio = (image.width() / image.height()) / (pw / ph)
    if 0.75 <= ratio <= 1.33:
        return image.scaled(pw, ph, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    canvas = QImage(pw, ph, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    x, y = (pw - image.width()) // 2, (ph - image.height()) // 2
    radius = 6 * dpr
    clip = QPainterPath()
    clip.addRoundedRect(x, y, image.width(), image.height(), radius, radius)
    painter.setClipPath(clip)
    painter.drawImage(x, y, image)
    painter.end()
    return canvas


def _fit(image: QImage, pw: int, ph: int, mode: int) -> QImage:
    if image.isNull() or pw <= 0 or ph <= 0:
        return image
    ratio = Qt.AspectRatioMode.KeepAspectRatioByExpanding if mode == COVER else Qt.AspectRatioMode.KeepAspectRatio
    image = image.scaled(pw, ph, ratio, Qt.TransformationMode.SmoothTransformation)
    if mode == COVER and (image.width() > pw or image.height() > ph):
        image = image.copy((image.width() - pw) // 2, (image.height() - ph) // 2, pw, ph)
    return image


def _avif_frame_image(frame, width: int = 0, height: int = 0) -> QImage:
    if width > 0 and height > 0 and (frame.width != width or frame.height != height):
        frame = frame.reformat(width=width, height=height, format='rgba')
    else:
        frame = frame.reformat(format='rgba')
    plane = frame.planes[0]
    return QImage(bytes(plane), frame.width, frame.height, plane.line_size,
                  QImage.Format.Format_RGBA8888).copy()


def _avif_target(width: int, height: int, max_width: int, max_height: int = 0) -> tuple[int, int]:
    if width <= 0 or height <= 0:
        return 0, 0
    scale = max_width / width if max_width and width > max_width else 1.0
    if max_height and height * scale > max_height:
        scale = max_height / height
    return max(1, round(width * scale)), max(1, round(height * scale))


def _avif_container(path: str):
    with open(path, 'rb') as fh:
        head = fh.read(64)
    if len(head) < 12 or head[4:8] != b'ftyp' or (b'avif' not in head and b'avis' not in head):
        return None
    import av

    return av.open(path)


def _decode_avif(path: str, width: int = 0, height: int = 0, mode: int = COVER) -> QImage:
    try:
        container = _avif_container(path)
        if container is None:
            return QImage()
        with container:
            stream = container.streams.video[0]
            if (stream.width or 0) * (stream.height or 0) > _AVIF_MAX_PIXELS:
                return QImage()
            tw = th = 0
            if width > 0 and height > 0 and stream.width and stream.height:
                pick = max if mode == COVER else min
                scale = pick(width / stream.width, height / stream.height)
                tw, th = max(1, round(stream.width * scale)), max(1, round(stream.height * scale))
            for frame in container.decode(stream):
                if frame.width * frame.height > _AVIF_MAX_PIXELS:
                    return QImage()
                return _avif_frame_image(frame, tw, th)
    except Exception:
        logger.debug('AVIF decode failed', exc_info=True)
    return QImage()


def avif_animation(path: str, max_frames: int = _AVIF_ANIM_FRAMES,
                   max_width: int = _AVIF_ANIM_WIDTH) -> list[tuple[QImage, int]]:
    frames: list[tuple[QImage, int]] = []
    try:
        container = _avif_container(path)
        if container is None:
            return frames
        with container:
            stream = container.streams.video[0]
            if (stream.width or 0) * (stream.height or 0) > _AVIF_MAX_PIXELS:
                return frames
            tw, th = _avif_target(stream.width or 0, stream.height or 0, max_width)
            frame_bytes = max(1, tw * th * 4)
            budget_frames = max(1, _AVIF_ANIM_BUDGET // frame_bytes)
            limit = max(1, min(int(max_frames), budget_frames))
            time_base = float(stream.time_base or 0.04)
            previous = 0.0
            for frame in container.decode(stream):
                if frame.width * frame.height > _AVIF_MAX_PIXELS:
                    break
                try:
                    stamp = float(frame.pts * time_base) if frame.pts is not None else previous + 0.04
                except (TypeError, ValueError):
                    stamp = previous + 0.04
                delay = stamp - previous if frames else max(0.02, stamp)
                delay = min(0.5, max(0.02, delay))
                frames.append((_avif_frame_image(frame, tw, th), int(round(delay * 1000))))
                previous = stamp
                if len(frames) >= limit:
                    break
    except Exception:
        logger.debug('AVIF animation decode failed', exc_info=True)
    return frames


def image_file(src) -> str:
    value = str(src or '')
    if not value:
        return ''
    try:
        path = _resolve(value)
    except Exception:
        return ''
    return path if path and os.path.isfile(path) else ''


def _swatches(path: str, count: int) -> list[QColor]:
    reader = QImageReader(path)
    reader.setScaledSize(QSize(_SWATCH, _SWATCH))
    image = reader.read()
    if image.isNull():
        return []
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    raw, stride = bytes(image.constBits()), image.bytesPerLine()
    buckets: dict[int, list] = {}
    for y in range(image.height()):
        for x in range(image.width()):
            off = y * stride + x * 4
            b, g, r = raw[off], raw[off + 1], raw[off + 2]
            hi, lo = max(r, g, b), min(r, g, b)
            if hi < 24 or (hi > 236 and lo > 222):
                continue
            acc = buckets.setdefault((r >> 4 << 8) | (g >> 4 << 4) | (b >> 4), [0, 0, 0, 0])
            acc[0] += r
            acc[1] += g
            acc[2] += b
            acc[3] += 1
    def weight(acc: list) -> float:
        return acc[3] * (0.3 + QColor(acc[0] // acc[3], acc[1] // acc[3], acc[2] // acc[3]).getHsv()[1] / 255)

    picked: list[QColor] = []
    for acc in sorted(buckets.values(), key=weight, reverse=True):
        c = QColor(acc[0] // acc[3], acc[1] // acc[3], acc[2] // acc[3])
        if all(abs(c.red() - p.red()) + abs(c.green() - p.green()) + abs(c.blue() - p.blue()) >= 110 for p in picked):
            picked.append(c)
        if len(picked) >= count:
            break
    while picked and len(picked) < count:
        hue, sat, val, _ = picked[0].getHsv()
        shifted = QColor()
        shifted.setHsv((max(hue, 0) + 45 * len(picked)) % 360, sat, val, 255)
        picked.append(shifted)
    return picked


def _colors_job(src: str, count: int) -> list[QColor]:
    from .cache import cache
    key = f"{hashlib.blake2b(src.encode('utf-8', 'ignore'), digest_size=16).hexdigest()}:{count}"
    saved = cache.load('palette2', key, None)
    if isinstance(saved, list) and len(saved) == count:
        colors = [QColor(c) for c in saved if isinstance(c, str)]
        if len(colors) == count and all(c.isValid() for c in colors):
            return colors
    try:
        colors = _swatches(_resolve(src), count)
    except Exception:
        colors = []
    if colors:
        cache.save('palette2', key, [c.name() for c in colors])
    return colors or [QColor(c) for c in _FALLBACK_COLORS[:count]]


class _Req:
    __slots__ = ('waiters', 'job', 'prio')

    def __init__(self, prio: int):
        self.waiters: list[tuple[int, object, object]] = []
        self.job = None
        self.prio = prio


class _Images:
    def __init__(self):
        self._pix: 'OrderedDict[tuple, QPixmap]' = OrderedDict()
        self._used = 0
        self._reqs: dict[tuple, _Req] = {}
        self._tokens: dict[int, tuple] = {}
        self._owned = weakref.WeakKeyDictionary()
        self._misses: dict[str, float] = {}
        self._tries: dict[tuple, int] = {}
        self._colors: 'OrderedDict[tuple, list[QColor]]' = OrderedDict()
        self._color_waiters: dict[tuple, list[tuple[object, object]]] = {}
        self._seq = 0
        self._closed = False
        self._trimmed = False


    def get(self, src, size, callback, mode: int = COVER, owner=None, priority: int = Priority.VISIBLE, hq: bool = False) -> int:
        if self._closed or not src or not callable(callback):
            return 0
        key = _key(src, size, mode, hq)
        hit = self._pix.get(key)
        if hit is not None:
            self._pix.move_to_end(key)
            callback(hit)
            return 0
        if self._misses.get(key[0], 0.0) > time.monotonic():
            callback(QPixmap())
            return 0
        if not self._trimmed:
            self._trimmed = True
            _request_trim()
        self._seq += 1
        token = self._seq
        self._tokens[token] = key
        if owner is not None:
            self._owned.setdefault(owner, set()).add(token)
        req = self._reqs.get(key)
        if req is None:
            req = self._reqs[key] = _Req(int(priority))
            req.waiters.append((token, callback, owner))
            self._start(key, req)
        else:
            req.waiters.append((token, callback, owner))
            if int(priority) > req.prio:
                req.prio = int(priority)
                if req.job is not None:
                    engine().reprioritize(req.job, req.prio)
        return token

    def peek(self, src, size, mode: int = COVER, hq: bool = False):
        if not src:
            return None
        key = _key(src, size, mode, hq)
        hit = self._pix.get(key)
        if hit is not None:
            self._pix.move_to_end(key)
        return hit

    def cancel(self, token: int) -> None:
        key = self._tokens.pop(token, None)
        req = self._reqs.get(key) if key else None
        if req is None:
            return
        for w in req.waiters:
            if w[0] == token:
                self._forget(token, w[2])
        req.waiters = [w for w in req.waiters if w[0] != token]
        if not req.waiters:
            self._reqs.pop(key, None)
            if req.job is not None:
                engine().cancel(req.job)

    def release(self, owner) -> None:
        for token in list(self._owned.pop(owner, ())):
            self.cancel(token)
        for key, waiters in list(self._color_waiters.items()):
            kept = [w for w in waiters if w[1] is None or w[1] is not owner]
            if kept:
                self._color_waiters[key] = kept
            else:
                del self._color_waiters[key]

    def dominant(self, src, callback, count: int = 1, owner=None) -> None:
        if self._closed or not src or not callable(callback):
            return
        key = (str(src), count)
        hit = self._colors.get(key)
        if hit is not None:
            self._colors.move_to_end(key)
            callback(list(hit))
            return
        waiting = self._color_waiters.get(key)
        if waiting is not None:
            waiting.append((callback, owner))
            return
        self._color_waiters[key] = [(callback, owner)]
        engine().submit(_colors_job, key, on_done=lambda colors, k=key: self._deliver_colors(k, colors),
                        key=('color',) + key, priority=Priority.LOW, pool=IO)

    def trim(self, max_bytes: int = 24 * 1024 * 1024) -> None:
        while self._used > max_bytes and len(self._pix) > 1:
            _key, evicted = self._pix.popitem(last=False)
            self._used -= evicted.width() * evicted.height() * 4

    def clear(self) -> None:
        self._pix.clear()
        self._colors.clear()
        self._misses.clear()
        self._used = 0
        engine().submit(_wipe_store, priority=Priority.PREFETCH, pool=IO)

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        for state in (self._reqs, self._color_waiters, self._tokens, self._owned, self._pix, self._colors):
            state.clear()
        self._used = 0
        if _client is not None:
            try:
                _client.close()
            except Exception:
                pass


    def _start(self, key: tuple, req: _Req) -> None:
        src = key[0]
        if _is_local(src):
            try:
                path = _local_path(src)
            except _Quiet:
                self._fail(key)
                return
            self._decode_stage(key, req, path)
            return
        req.job = engine().submit(_resolve, (src,), on_done=lambda path, k=key: self._on_resolved(k, path),
                                  on_error=lambda e, k=key: self._fail(k, e), key=('src', src),
                                  priority=req.prio, pool=IO)

    def _on_resolved(self, key: tuple, path: str) -> None:
        req = self._reqs.get(key)
        if req is not None and not self._closed:
            self._decode_stage(key, req, path)

    def _decode_stage(self, key: tuple, req: _Req, path: str) -> None:
        req.job = engine().submit(_decode, (path, key[1], key[2], key[3], key[4], key[5]),
                                  on_done=lambda img, k=key, p=path: self._on_decoded(k, p, img),
                                  on_error=lambda _e, k=key: self._fail(k), key=('dec',) + key,
                                  priority=req.prio, pool=CPU)

    def _on_decoded(self, key: tuple, path: str, image: QImage) -> None:
        req = self._reqs.get(key)
        if req is None or self._closed:
            return
        if image is None or image.isNull():
            tries = self._tries.get(key, 0)
            try:
                fresh = time.time() - os.stat(path).st_mtime < 10
            except OSError:
                fresh = False
            if _is_local(key[0]) and tries < 4 and fresh:
                self._tries[key] = tries + 1
                QTimer.singleShot(300 * (tries + 1), lambda k=key, p=path: self._retry(k, p))
                return
            self._tries.pop(key, None)
            if not _is_local(key[0]) or _cached(path):
                engine().submit(_rm, (path,), priority=Priority.PREFETCH, pool=IO)
            self._fail(key, _Quiet('image could not be decoded'))
            return
        del self._reqs[key]
        self._tries.pop(key, None)
        pixmap = QPixmap.fromImage(image)
        if not pixmap.isNull():
            self._remember(key, pixmap)
        self._notify(req.waiters, pixmap)

    def _retry(self, key: tuple, path: str) -> None:
        req = self._reqs.get(key)
        if req is not None and not self._closed:
            self._decode_stage(key, req, path)

    def _fail(self, key: tuple, exc: Exception | None = None) -> None:
        if exc is not None:
            (logger.debug if getattr(exc, 'quiet', False) else logger.warning)('image failed: %s -> %s: %s', key[0], type(exc).__name__, exc)
        req = self._reqs.pop(key, None)
        now = time.monotonic()
        if len(self._misses) > 1024:
            self._misses = {s: t for s, t in self._misses.items() if t > now}
        self._misses[key[0]] = now + _MISS_TTL
        if req is not None and not self._closed:
            self._notify(req.waiters, QPixmap())

    def _forget(self, token: int, owner) -> None:
        self._tokens.pop(token, None)
        bucket = self._owned.get(owner) if owner is not None else None
        if bucket is not None:
            bucket.discard(token)
            if not bucket:
                try:
                    del self._owned[owner]
                except KeyError:
                    pass

    def _notify(self, waiters, pixmap: QPixmap) -> None:
        for token, callback, owner in waiters:
            self._forget(token, owner)
            if owner is not None and not _alive(owner):
                continue
            try:
                callback(pixmap)
            except RuntimeError:
                pass
            except Exception:
                logger.warning('image callback raised', exc_info=True)

    def _remember(self, key: tuple, pixmap: QPixmap) -> None:
        old = self._pix.pop(key, None)
        if old is not None:
            self._used -= old.width() * old.height() * 4
        self._pix[key] = pixmap
        self._used += pixmap.width() * pixmap.height() * 4
        while self._used > _PIXMAP_BUDGET and len(self._pix) > 1:
            _k, evicted = self._pix.popitem(last=False)
            self._used -= evicted.width() * evicted.height() * 4

    def _deliver_colors(self, key: tuple, colors: list) -> None:
        waiters = self._color_waiters.pop(key, ())
        if self._closed:
            return
        self._colors[key] = colors
        while len(self._colors) > _COLOR_LIMIT:
            self._colors.popitem(last=False)
        for callback, owner in waiters:
            if owner is not None and not _alive(owner):
                continue
            try:
                callback(list(colors))
            except RuntimeError:
                pass


images = _Images()
