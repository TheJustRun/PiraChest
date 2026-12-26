from __future__ import annotations

import logging
import mimetypes
import os
import threading
import time
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPainter, QPainterPath, QRegion
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QListWidgetItem, QSizePolicy, QStackedWidget,
    QStyledItemDelegate, QVBoxLayout, QWidget,
)
from qfluentwidgets import (
    BodyLabel, CaptionLabel, FluentIcon, IconWidget, IndeterminateProgressBar, ListWidget,
    MaskDialogBase, PrimaryPushButton, PushButton, StrongBodyLabel, qconfig, SubtitleLabel, TransparentToolButton,
)

from src.core import casting
from src.core.theme import dialog_gradient
from src.core.translations import tr
from src.gui.design import ALIGN_LEFT, RADIUS, after_paint, alpha, elide, fg, font, muted, paint_rounded, pal, toast


def _media_url(media: dict, server: casting.CastServer) -> tuple[str, str, str, dict]:
    title = str(media.get('title') or 'Media')
    path = str(media.get('path') or '')
    if media.get('kind') == 'file' or (path and os.path.isfile(path)):
        if not path or not os.path.isfile(path):
            raise casting.CastError('The media file does not exist')
        mime = str(media.get('mime') or casting._mime_for(path))
        url = server.add_file(path, mime=mime, title=title)
    else:
        src = str(media.get('url') or '')
        if not src:
            raise casting.CastError('Nothing is currently playing')
        headers = dict(media.get('headers') or {})
        referer = media.get('referer')
        if referer and not any(k.lower() == 'referer' for k in headers):
            headers['Referer'] = referer
        mime = str(media.get('mime') or casting._mime_for(src))
        provider = media.get('position')
        try:
            start_ms = int(provider()) if callable(provider) else 0
        except Exception:
            start_ms = 0
        url = server.add_remote(src, headers=headers, mime=mime, title=title, start_ms=start_ms)
    mime = casting.output_mime(url, mime)
    info = {k: str(media.get(k) or '') for k in ('artist', 'album')}
    info['duration'] = int(media.get('duration') or 0)
    cover = str(media.get('cover') or '')
    try:
        if cover and os.path.isfile(cover):
            info['art'] = server.add_file(cover, mime=mimetypes.guess_type(cover)[0] or 'image/jpeg')
        elif cover.startswith(('http://', 'https://')):
            info['art'] = server.add_remote(cover, mime=mimetypes.guess_type(urlsplit(cover).path)[0] or 'image/jpeg', ext='.jpg')
    except casting.CastError:
        pass
    return url, title, mime, info


class CastController(QObject):
    devices_changed = Signal(list)
    searching_changed = Signal(bool)
    state_changed = Signal(bool, str)
    _discovered = Signal(int, list)
    problem = Signal(object)
    fix_finished = Signal(bool)
    returned = Signal(str, int)
    progress = Signal(int, int, str)
    finished = Signal()
    _polled = Signal(object, object)

    def __init__(self, parent=None, discover=None, server_cls=None, client_cls=None):
        super().__init__(parent)
        self._discover = discover or casting.discover_devices
        self._server_cls = server_cls or casting.CastServer
        self._client_cls = client_cls or casting.CastClient
        self._generation = 0
        self._client = None
        self._server = None
        self._device = None
        self._offset = 0
        self._cast_url = ''
        self._media_key = ''
        self._owner = ''
        self._snap: dict = {}
        self._seen_playing = False
        self._cast_started_at = 0.0
        self._polling = False
        self._poll = QTimer(self)
        self._poll.setInterval(1000)
        self._poll.timeout.connect(self._poll_device)
        self._polled.connect(self._on_polled)
        self._message = ''
        self._devices: list[dict] = []
        self.last_issue: dict | None = None
        self._vol_pending = -1
        self._vol_timer = QTimer(self)
        self._vol_timer.setSingleShot(True)
        self._vol_timer.setInterval(250)
        self._vol_timer.timeout.connect(self._flush_volume)
        self._discovered.connect(self._on_discovered)

    @property
    def active(self) -> bool:
        return self._client is not None

    @property
    def owner(self) -> str:
        return self._owner if self._client is not None else ''

    @property
    def message(self) -> str:
        return self._message

    @property
    def devices(self) -> list[dict]:
        return list(self._devices)

    @property
    def device(self) -> dict | None:
        return dict(self._device) if self._device else None

    def refresh(self, timeout: float = 2.5) -> None:
        self._generation += 1
        generation = self._generation
        self.last_issue = None
        self.searching_changed.emit(True)

        def work() -> None:
            try:
                devices = self._discover(timeout=timeout)
            except Exception:
                logging.getLogger(__name__).exception('cast discovery failed')
                devices = []
            try:
                self._discovered.emit(generation, list(devices or []))
            except RuntimeError:
                pass
            if not devices and generation == self._generation:
                self._diagnose('no_devices')

        threading.Thread(target=work, daemon=True, name='pirachest-cast-discovery').start()

    def _diagnose(self, symptom: str) -> None:
        try:
            issue = casting.diagnose(symptom)
        except Exception:
            logging.getLogger(__name__).exception('cast diagnose failed')
            return
        if issue:
            self.last_issue = issue
            try:
                self.problem.emit(issue)
            except RuntimeError:
                pass

    def _check_fetch(self, server) -> None:
        if server is self._server and getattr(server, 'hits', 1) == 0:
            threading.Thread(target=self._diagnose, args=('no_fetch',), daemon=True, name='pirachest-cast-diagnose').start()

    def fix(self, code: str) -> None:
        def work() -> None:
            try:
                ok = casting.fix(code)
            except Exception:
                logging.getLogger(__name__).exception('cast fix failed')
                ok = False
            try:
                self.fix_finished.emit(bool(ok))
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name='pirachest-cast-fix').start()

    def _on_discovered(self, generation: int, devices: list) -> None:
        if generation != self._generation:
            return
        self._devices = devices
        self.searching_changed.emit(False)
        self.devices_changed.emit(list(devices))

    def _set_state(self, active: bool, message: str) -> None:
        self._message = message
        self.state_changed.emit(active, message)

    @staticmethod
    def _device_key(device: dict) -> str:
        return str(device.get('udn') or device.get('location') or f"{device.get('host', '')}|{device.get('name', '')}")

    def cast(self, device: dict, media: dict) -> bool:
        provider = media.get('position')
        try:
            start_ms = int(provider()) if callable(provider) else 0
        except Exception:
            start_ms = 0
        same = bool(self._client is not None and self._device
                    and self._device_key(self._device) == self._device_key(device))
        if not same:
            self.stop(silent=True)
        server = self._server if same else None
        client = self._client if same else None
        fresh = not same
        try:
            if fresh:
                server = self._server_cls(peer=str(device.get('host') or ''))
                client = self._client_cls(device)
            url, title, mime, info = _media_url(media, server)
            client.play_media(url, title=title, mime=mime, info=info)
        except Exception as exc:
            if fresh:
                if server is not None:
                    try:
                        server.close()
                    except Exception:
                        pass
                self._set_state(False, str(exc) or 'Cast failed')
            else:
                self._message = str(exc) or 'Cast failed'
            return False
        if fresh:
            self._client, self._server, self._device = client, server, dict(device)
        else:
            old_url, self._cast_url = self._cast_url, ''
            if old_url and old_url != url:
                try:
                    server.remove(old_url)
                except Exception:
                    pass
        self._cast_url = url
        self._offset = start_ms if casting.is_live(url) else 0
        if start_ms > 0 and not self._offset:
            threading.Thread(target=self._seek_when_ready, args=(client, start_ms), daemon=True, name='pirachest-cast-seek').start()
        self._media_key = str(media.get('path') or media.get('url') or '')
        self._owner = str(media.get('owner') or '')
        self._seen_playing = False
        self._cast_started_at = time.monotonic()
        self.last_issue = None
        self._set_state(True, tr('music.cast_to', 'Casting to {name}').format(name=client.name))
        try:
            duration_ms = int(info.get('duration') or 0) * 1000
        except (TypeError, ValueError):
            duration_ms = 0
        pos_ms = start_ms if same or self._offset else 0
        self._snap = {'state_name': 'playing', 'position': pos_ms, 'duration': duration_ms}
        self.progress.emit(pos_ms, duration_ms, 'playing')
        if fresh:
            self._poll.start()
            QTimer.singleShot(8000, lambda s=server: self._check_fetch(s))
        return True

    @staticmethod
    def _seek_when_ready(client, ms: int) -> None:
        for _ in range(8):
            time.sleep(0.6)
            try:
                client.seek(ms)
                return
            except Exception:
                continue

    def follow(self, media: dict | None) -> bool:
        if not self.active or not media:
            return False
        if str(media.get('path') or media.get('url') or '') == self._media_key:
            return True
        return self.cast(dict(self._device), media)

    def stop(self, silent: bool = False, wait: bool = False) -> None:
        had = self._client is not None
        client, server = self._client, self._server
        self._client = self._server = self._device = None
        self._cast_url = ''
        self._offset = 0
        self._poll.stop()
        self._polling = False
        if client is not None:
            try:
                client.stop()
            except Exception:
                logging.getLogger(__name__).debug('cast stop failed', exc_info=True)
        if server is not None:
            try:
                server.close()
            except Exception:
                logging.getLogger(__name__).debug('cast server close failed', exc_info=True)
        if had and not silent:
            self._set_state(False, tr('music.cast_stopped', 'Casting stopped'))

    def _poll_device(self) -> None:
        client = self._client
        if client is None or self._polling:
            return
        self._polling = True

        def work() -> None:
            try:
                status = client.status()
            except Exception:
                status = None
            try:
                self._polled.emit(client, status)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name='pirachest-cast-poll').start()

    def _on_polled(self, client, status) -> None:
        self._polling = False
        if client is not self._client or not status:
            return
        status['position'] = int(status.get('position') or 0) + self._offset
        self._snap = status
        if time.monotonic() - self._cast_started_at < 1.0:
            return
        state = status.get('state_name', '')
        if state == 'playing':
            self._seen_playing = True
        elif state in ('stopped', 'no_media_present') and self._seen_playing:
            if time.monotonic() - self._cast_started_at < 2.5:
                return
            self._seen_playing = False
            self.finished.emit()
            return
        self.progress.emit(int(status.get('position') or 0), int(status.get('duration') or 0), state)

    def _send(self, action) -> None:
        client = self._client
        if client is None:
            return

        def work() -> None:
            try:
                action(client)
            except Exception:
                logging.getLogger(__name__).debug('cast command failed', exc_info=True)

        threading.Thread(target=work, daemon=True, name='pirachest-cast-cmd').start()

    def toggle_pause(self) -> str:
        playing = self._snap.get('state_name') == 'playing'
        state = 'paused' if playing else 'playing'
        self._snap = {**self._snap, 'state_name': state}
        self.progress.emit(int(self._snap.get('position') or 0), int(self._snap.get('duration') or 0), state)
        self._send((lambda c: c.pause()) if playing else (lambda c: c.play()))
        return state

    def seek(self, ms: int) -> None:
        self._snap = {**self._snap, 'position': int(ms)}
        offset = self._offset
        self._send(lambda c: c.seek(max(0, int(ms) - offset)))

    def return_to_app(self) -> None:
        if self._client is not None:
            self.returned.emit(self._owner, int(self._snap.get('position') or 0))

    def set_volume(self, volume: int) -> bool:
        client = self._client
        if client is None:
            return False
        try:
            client.set_volume(max(0, min(100, int(volume))))
            return True
        except Exception:
            logging.getLogger(__name__).debug('cast volume failed', exc_info=True)
            return False

    def queue_volume(self, volume: int) -> None:
        if self._client is not None:
            self._vol_pending = int(volume)
            self._vol_timer.start()

    def _flush_volume(self) -> None:
        vol, client = self._vol_pending, self._client
        if client is None or vol < 0:
            return

        def work() -> None:
            try:
                client.set_volume(max(0, min(100, vol)))
            except Exception:
                logging.getLogger(__name__).debug('cast volume failed', exc_info=True)

        threading.Thread(target=work, daemon=True, name='pirachest-cast-volume').start()


_CONTROLLER: CastController | None = None


def get_cast_controller() -> CastController:
    global _CONTROLLER
    if _CONTROLLER is None:
        _CONTROLLER = CastController()
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(lambda: _CONTROLLER.stop(silent=True, wait=True))
    return _CONTROLLER


_FIX_LABELS = {
    'win_firewall': ('music.cast_fix_win', 'Allow through Windows Firewall'),
    'linux_firewall': ('music.cast_fix_linux', 'Open firewall for my network'),
    'mac_local_network': ('music.cast_fix_mac', 'Open Local Network settings'),
}
_CASTING = Qt.ItemDataRole.UserRole + 1
_ROW = 64
_RADIUS = 12
_MIN_LIST = 72
_MAX_LIST = _ROW * 5


def _key(device: dict) -> str:
    return str(device.get('udn') or device.get('location') or '')


class _DeviceDelegate(QStyledItemDelegate):

    def __init__(self, parent):
        super().__init__(parent)
        self._icon = FluentIcon.CONNECT.icon()
        self._live = tr('music.cast_active', 'Casting')
        self._cast = tr('music.cast_cast', 'Cast')
        self._hover = -1

    def setHoverRow(self, row: int) -> None:
        self._hover = row

    def setPressedRow(self, row: int) -> None:
        pass

    def setSelectedRows(self, indexes) -> None:
        pass

    def sizeHint(self, option, index):
        return QSize(0, _ROW)

    def paint(self, p, opt, index):
        dev = index.data(Qt.ItemDataRole.UserRole) or {}
        live = bool(index.data(_CASTING))
        hot = index.row() == self._hover
        accent = pal('accent')
        r = QRectF(opt.rect).adjusted(2, 3, -2, -3)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = alpha(accent, 34) if live else pal('hover_tint') if hot else None
        paint_rounded(p, r, fill, radius=RADIUS['card'], border=alpha(accent, 120) if live else None)
        badge = QRectF(r.left() + 12, r.center().y() - 19, 38, 38)
        paint_rounded(p, badge, alpha(accent, 46) if live else pal('surface_tint'), radius=RADIUS['pill'])
        self._icon.paint(p, badge.adjusted(10, 10, -10, -10).toRect())
        right = r.right() - 12
        tag = self._live if live else self._cast if hot else ''
        if tag:
            p.setFont(font(opt.font, 11, QFont.Weight.DemiBold))
            w = p.fontMetrics().horizontalAdvance(tag) + 22
            pill = QRectF(right - w, r.center().y() - 12, w, 24)
            paint_rounded(p, pill, alpha(accent, 60) if live else pal('surface_tint'), radius=RADIUS['pill'])
            p.setPen(accent if live else fg())
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, tag)
            right -= w + 10
        x = badge.right() + 14
        width = right - x
        p.setFont(font(opt.font, 14, QFont.Weight.DemiBold))
        p.setPen(fg())
        p.drawText(QRectF(x, r.top() + 10, width, 20), ALIGN_LEFT,
                   elide(p.fontMetrics(), str(dev.get('name') or 'DLNA device'), width))
        detail = ' \u2022 '.join(s for s in (str(dev.get('model') or ''), str(dev.get('host') or '')) if s)
        p.setFont(font(opt.font, 12))
        p.setPen(muted())
        p.drawText(QRectF(x, r.top() + 31, width, 18), ALIGN_LEFT, elide(p.fontMetrics(), detail, width))
        p.restore()


class _Panel(QFrame):
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = pal('accent')
        paint_rounded(p, self.rect(), alpha(accent, 24), radius=RADIUS['card'], border=alpha(accent, 80))
        p.end()


class _Callout(_Panel):
    def __init__(self, parent):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(16, 12, 16, 12)
        col.setSpacing(10)
        self.text = BodyLabel(self)
        self.text.setWordWrap(True)
        self.button = PushButton(FluentIcon.SETTING, '', self)
        col.addWidget(self.text)
        col.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)


class _Strip(_Panel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedHeight(52)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 4, 8, 4)
        row.setSpacing(4)
        self.label = BodyLabel(self)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.back = TransparentToolButton(FluentIcon.RETURN, self)
        self.pause = TransparentToolButton(FluentIcon.PAUSE, self)
        self.stop = TransparentToolButton(FluentIcon.CLOSE, self)
        self.back.setToolTip(tr('music.cast_back', 'Back to player'))
        self.pause.setToolTip(tr('music.cast_pause', 'Pause'))
        self.stop.setToolTip(tr('music.cast_stop', 'Stop casting'))
        row.addWidget(self.label, 1)
        row.addWidget(self.back)
        row.addWidget(self.pause)
        row.addWidget(self.stop)


class _Card(QFrame):
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        try:
            brush = dialog_gradient(r)
        except Exception:
            brush = alpha(pal('dialog_bg'), 255)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(brush)
        p.drawRoundedRect(r, _RADIUS, _RADIUS)
        paint_rounded(p, r, None, radius=_RADIUS, border=pal('dialog_border'))
        p.end()


class CastDialog(MaskDialogBase):

    def __init__(self, media: dict, controller: CastController | None = None, parent=None):
        if parent is None:
            parent = QApplication.activeWindow()
        if parent is None:
            parent = QWidget()
            parent.resize(900, 640)
        self._fallback_parent = parent if parent is not QApplication.activeWindow() else None
        super().__init__(parent)
        self._media = dict(media or {})
        self._controller = controller or get_cast_controller()
        self._room = (parent.height() if parent is not None else 720) - 48
        self._keys: tuple = ()
        self._issue_code = ''
        self._searching = False
        self._started = False

        self.widget.setFixedWidth(500)
        outer = QVBoxLayout(self.widget)
        outer.setContentsMargins(0, 0, 0, 0)
        self._card = _Card(self.widget)
        outer.addWidget(self._card)
        col = self._col = QVBoxLayout(self._card)
        col.setContentsMargins(24, 22, 24, 22)
        col.setSpacing(14)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(SubtitleLabel(tr('music.cast_title', 'Cast to device'), self))
        sub = CaptionLabel(self)
        sub.setText(elide(sub.fontMetrics(), str(self._media.get('title') or '')
                          or tr('music.cast_subtitle', 'Play on a DLNA / UPnP device on your network'), 380))
        titles.addWidget(sub)
        head.addLayout(titles, 1)
        self._refresh_btn = TransparentToolButton(FluentIcon.SYNC, self)
        self._refresh_btn.setToolTip(tr('music.cast_refresh', 'Search again'))
        self._refresh_btn.clicked.connect(lambda: self._controller.refresh())
        head.addWidget(self._refresh_btn, 0, Qt.AlignmentFlag.AlignTop)
        col.addLayout(head)

        self._bar = IndeterminateProgressBar(self, start=False)
        self._bar.setFixedHeight(3)
        policy = self._bar.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self._bar.setSizePolicy(policy)
        self._bar.hide()
        col.addWidget(self._bar)

        self._stack = QStackedWidget(self)
        self._list = ListWidget(self)
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setUniformItemSizes(True)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setVerticalScrollMode(ListWidget.ScrollMode.ScrollPerPixel)
        self._list.setCursor(Qt.CursorShape.PointingHandCursor)
        self._list.viewport().setMouseTracking(True)
        self._list.setItemDelegate(_DeviceDelegate(self._list))
        self._list.itemClicked.connect(self._on_item)
        self._list.itemActivated.connect(self._on_item)
        self._stack.addWidget(self._list)
        self._empty = self._build_empty()
        self._stack.addWidget(self._empty)
        col.addWidget(self._stack)

        self._skin()
        self._callout = _Callout(self)
        self._callout.button.clicked.connect(self._apply_fix)
        self._callout.hide()
        col.addWidget(self._callout)

        self._strip = _Strip(self)
        self._strip.back.clicked.connect(self._back_to_player)
        self._strip.pause.clicked.connect(self._controller.toggle_pause)
        self._strip.stop.clicked.connect(lambda: self._controller.stop())
        self._stop_btn = self._strip.stop
        self._pause_btn = self._strip.pause
        self._strip.hide()
        col.addWidget(self._strip)

        done = PrimaryPushButton(tr('music.cast_close', 'Done'), self)
        done.setFixedHeight(38)
        done.clicked.connect(self.accept)
        col.addWidget(done)

        ctl = self._controller
        self._links = (
            (ctl.devices_changed, self._on_devices), (ctl.searching_changed, self._on_searching),
            (ctl.state_changed, self._on_state), (ctl.problem, self._on_problem),
            (ctl.fix_finished, self._on_fix_finished), (ctl.progress, self._on_progress), (ctl.returned, lambda *_: self.accept()),
        )
        for sig, slot in self._links:
            sig.connect(slot)
        self.finished.connect(self._unlink)

        self._on_devices(ctl.devices)
        if ctl.active:
            self._on_state(True, ctl.message)
        if ctl.last_issue:
            self._on_problem(ctl.last_issue)
        self._started = True
        ctl.refresh()

    def _skin(self) -> None:
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._list.setStyleSheet("background: transparent; border: none;")
        qconfig.themeChanged.connect(self._card.update)
        self.destroyed.connect(lambda *_: self._drop_theme_link())

    def _drop_theme_link(self) -> None:
        try:
            qconfig.themeChanged.disconnect(self._card.update)
        except Exception:
            pass

    def _mask(self) -> None:
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.widget.rect()), _RADIUS, _RADIUS)
        self.widget.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._mask()

    def _build_empty(self) -> QWidget:
        page = QWidget(self)
        col = QVBoxLayout(page)
        col.setSpacing(6)
        col.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon = IconWidget(FluentIcon.SEARCH, page)
        icon.setFixedSize(36, 36)
        self._e_title = StrongBodyLabel(page)
        self._e_body = CaptionLabel(tr('music.cast_none', 'No devices found. Make sure your TV, speaker or receiver '
                                       'is on the same network and allows DLNA / UPnP.'), page)
        self._e_body.setWordWrap(True)
        self._e_body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._e_body.setMaximumWidth(380)
        for w in (icon, self._e_title, self._e_body):
            col.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter)
        return page

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._fit()
        if not self._started:
            self._started = True
            self._controller.refresh()

    def _unlink(self, *_) -> None:
        for sig, slot in self._links:
            try:
                sig.disconnect(slot)
            except Exception:
                pass

    def _fit(self) -> None:
        n = self._list.count()
        want = max(_MIN_LIST, min(_MAX_LIST, n * _ROW + 8)) if n else 132
        self._stack.setFixedHeight(want)
        over = self._col.sizeHint().height() - self._room
        if over > 0:
            self._stack.setFixedHeight(max(_MIN_LIST, want - over))
        self.widget.setFixedHeight(min(self._col.sizeHint().height(), self._room))
        self._mask()

    def _render(self) -> None:
        if self._list.count():
            self._stack.setCurrentWidget(self._list)
        else:
            self._e_title.setText(tr('music.cast_searching', 'Looking for devices...') if self._searching
                                  else tr('music.cast_empty_title', 'No devices found'))
            self._e_body.setVisible(not self._searching)
            self._stack.setCurrentWidget(self._empty)
        self._fit()

    def _on_searching(self, on: bool) -> None:
        self._searching = bool(on)
        self._bar.setVisible(bool(on))
        (self._bar.start if on else self._bar.stop)()
        self._refresh_btn.setEnabled(not on)
        if on:
            self._callout.hide()
            self._render()

    def _on_devices(self, devices: list) -> None:
        keys = tuple(_key(d) for d in devices)
        if keys != self._keys:
            self._keys = keys
            self._list.clear()
            for d in devices:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, dict(d))
                self._list.addItem(item)
        self._mark_active()
        self._render()

    def _mark_active(self) -> None:
        cur = self._controller.device if self._controller.active else None
        for i in range(self._list.count()):
            item = self._list.item(i)
            item.setData(_CASTING, bool(cur and _key(item.data(Qt.ItemDataRole.UserRole)) == _key(cur)))
        self._list.viewport().update()

    def _on_item(self, item: QListWidgetItem) -> None:
        device = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(device, dict) and not item.data(_CASTING):
            self._controller.cast(device, self._media)

    def _stop(self) -> None:
        self._controller.stop()
        self._pause_btn.hide()
        self._stop_btn.hide()
        self._strip.hide()

    def _on_state(self, active: bool, message: str) -> None:
        if active:
            self._strip.label.setText(message)
            self._strip.pause.show()
            self._strip.stop.show()
            self._strip.show()
        else:
            self._strip.pause.hide()
            self._strip.stop.hide()
            self._strip.hide()
            self._strip.pause.setIcon(FluentIcon.PAUSE)
            if message:
                stopped = message == tr('music.cast_stopped', 'Casting stopped')
                toast(self, 'info' if stopped else 'error', message)
        self._mark_active()
        self._fit()

    def _back_to_player(self) -> None:
        self._controller.return_to_app()

    def _on_progress(self, _pos: int, _dur: int, state: str) -> None:
        paused = state == 'paused'
        self._strip.pause.setIcon(FluentIcon.PLAY if paused else FluentIcon.PAUSE)
        self._strip.pause.setToolTip(tr('music.cast_resume', 'Resume') if paused else tr('music.cast_pause', 'Pause'))

    def _on_problem(self, issue: dict) -> None:
        self._issue_code = str(issue.get('code') or '')
        self._callout.text.setText(tr(f'music.cast_help_{self._issue_code}', str(issue.get('text') or '')))
        label = _FIX_LABELS.get(self._issue_code) if issue.get('fixable') else None
        if label:
            self._callout.button.setText(tr(*label))
            self._callout.button.setEnabled(True)
        self._callout.button.setVisible(bool(label))
        self._callout.show()
        self._fit()

    def _apply_fix(self) -> None:
        self._callout.button.setEnabled(False)
        self._controller.fix(self._issue_code)

    def _on_fix_finished(self, ok: bool) -> None:
        self._callout.button.setEnabled(True)
        if ok:
            self._callout.hide()
            self._fit()
            self._controller.refresh()
        else:
            toast(self, 'error', tr('music.cast_fix_failed', 'Could not apply the fix automatically.'))


def open_cast_dialog(parent: QWidget, media: dict, controller: CastController | None = None) -> None:
    host = parent.window() if parent is not None else QApplication.activeWindow()
    if media and host is not None:
        CastDialog(media, controller=controller, parent=host).exec()


def _first(song, *names):
    for name in names:
        value = getattr(song, name, None)
        if value:
            return value
    return ''


def _song_info(song) -> dict:
    artist = _first(song, 'artist', 'singers')
    if isinstance(artist, (list, tuple)):
        artist = ', '.join(str(a) for a in artist)
    try:
        duration = int(float(_first(song, 'duration_s')))
    except (TypeError, ValueError):
        duration = 0
    return {
        'artist': str(artist), 'album': str(_first(song, 'album')),
        'cover': str(_first(song, 'artwork_url', 'cover_url')),
        'duration': duration // 1000 if duration > 36000 else duration,
    }


def media_from_song(song, url: str = '', headers: dict | None = None, referer: str = '') -> dict | None:
    if song is None:
        return None
    title = str(getattr(song, 'song_name', '') or getattr(song, 'title', '') or 'Music')
    path = getattr(song, 'download_url', '') or ''
    if getattr(song, 'provider', '') == 'local' or (isinstance(path, str) and os.path.isfile(path)):
        return {'kind': 'file', 'path': str(path), 'title': title, **_song_info(song)}
    url = str(url or '')
    if not url and isinstance(path, str) and path.startswith(('http://', 'https://')):
        url = path
    if not url:
        return None
    headers = dict(headers or getattr(song, 'download_headers', None) or {})
    return {'kind': 'remote', 'url': url, 'title': title, 'headers': headers, 'referer': referer, **_song_info(song)}
