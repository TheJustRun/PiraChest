from __future__ import annotations
from src.core.net import LazyHttpClient
from src.core.playback import MpvPlayer
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from src.core.models import MusicItem as Song
import re as _tm_re
from src.core.theme import animations_enabled
from src.core.config import paths as app_paths
from dataclasses import dataclass, field
import httpx
import json
import logging
import math
from src.core.music import metadata, stream, ytmusic
from src.core import servers
import os
from functools import partial
import random
import re
from src.core.worker import NET, Priority, submit
from contextlib import suppress
import sys
import time
from datetime import timedelta
from src.core.translations import tr
import types
import uuid


def _clean_query(text: str) -> str:
    value = _tm_re.sub('\\s+', ' ', str(text or '')).strip()
    return value.strip('"\'.,;:!?()[]{}<>')

logger = logging.getLogger(__name__)


def _tr_or(key: str, default: str) -> str:
    try:
        v = tr(key)
    except Exception:
        return default
    return default if not v or v == key else v

_ROW_H, _BAR_H, _CARD_W, _CARD_H, _COVER = (54, 96, 180, 244, 168)

_ROW_COVER = _ROW_H - 14

_DCARD, _DGAP = (160, 18)


_PLAYLISTS_DIR = os.path.join(app_paths.config_dir, 'music')

_PLAYLISTS_FILE = os.path.join(_PLAYLISTS_DIR, 'music_playlists.json')

_BL_URL = 'https://api.betterlyrics.org/'

_RAW_KEEP = {'bitrate', 'bit_rate', 'br', 'sample_rate', 'samplerate', 'sr', 'sampling_rate', 'channels', 'channel', 'nchannels'}

_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'

_LRC_RE = re.compile('\\[(\\d+):(\\d+(?:\\.\\d+)?)\\]')

_http = LazyHttpClient(timeout=30, follow_redirects=True, headers={'User-Agent': _UA}, limits=httpx.Limits(max_connections=8, max_keepalive_connections=8))

_MUSIC_CFG_DIR = os.path.join(app_paths.config_dir, 'music')

_MUSIC_SETTINGS_FILE = os.path.join(_MUSIC_CFG_DIR, 'music_settings.json')

DEFAULT_SOURCES = [ytmusic.SOURCE]

MAX_SEARCH_SIZE = 50

SLOW_OR_GATED_SOURCES = ()

QUALITY_TIERS = ['lossless', 'mp3', 'aac', 'other']

@dataclass


class MusicSettings:
    download_dir: str = field(default_factory=lambda: os.path.join(app_paths.download_root, 'music'))
    preferred_sources: list[str] = field(default_factory=lambda: list(DEFAULT_SOURCES))
    quality_filters: list[str] = field(default_factory=lambda: list(QUALITY_TIERS))
    search_size_per_source: int = MAX_SEARCH_SIZE
    max_concurrent_searches: int = 16
    lyrics_font_family: str = ''
    lyrics_custom_font_path: str = ''
    lyrics_font_scale: float = 1.0
    lyrics_align: str = 'center'
    prefer_online_lyrics: bool = False
    reduce_motion: bool = False
    sls_autologin: bool = True
    playback_speed: float = 1.0
    keep_pitch: bool = True
    pitch_semitones: float = 0.0
    crossfade_s: float = 0.0
    gapless: bool = True
    speed_by_song: dict = field(default_factory=dict)
    column_fracs: list | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}

    @classmethod
    def from_dict(cls, data: dict) -> 'MusicSettings':
        data = dict(data)
        data['preferred_sources'] = list(DEFAULT_SOURCES)
        size = data.get('search_size_per_source')
        if not isinstance(size, int) or size < MAX_SEARCH_SIZE:
            data['search_size_per_source'] = MAX_SEARCH_SIZE
        if not isinstance(data.get('max_concurrent_searches'), int) or data['max_concurrent_searches'] < 16:
            data['max_concurrent_searches'] = 16
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


def load_settings() -> MusicSettings:
    if os.path.isfile(_MUSIC_SETTINGS_FILE):
        try:
            with open(_MUSIC_SETTINGS_FILE, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
            return MusicSettings.from_dict(data)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning('Failed to load music settings: %s — using defaults', exc)
    return MusicSettings()


def save_settings(s: MusicSettings) -> None:
    os.makedirs(_MUSIC_CFG_DIR, exist_ok=True)
    try:
        with open(_MUSIC_SETTINGS_FILE, 'w', encoding='utf-8') as fh:
            json.dump(s.to_dict(), fh, indent=2)
    except OSError as exc:
        logger.error('Failed to save music settings: %s', exc)

settings = load_settings()


def apply_settings(**kwargs) -> None:
    for key, value in kwargs.items():
        if hasattr(settings, key):
            setattr(settings, key, value)
    save_settings(settings)

music_settings, apply_music_settings = (settings, apply_settings)


def available_sources() -> list[str]:
    return [ytmusic.SOURCE]


def _filter_by_quality(songs: list[Song]) -> list[Song]:
    allowed = set(settings.quality_filters)
    if not allowed or allowed >= set(('lossless', 'mp3', 'aac', 'other')):
        return songs
    return [s for s in songs if getattr(s, 'quality_tier', None) in allowed]


def search_streaming(query: str, on_source_done, sources=None, use_cache: bool=True, is_cancelled=None, per_source_timeout=None) -> list[Song]:
    size, stop = (settings.search_size_per_source, lambda: is_cancelled and is_cancelled())
    server = _filter_by_quality(servers.search_music(query, max(1, min(size, 25))))
    if server and not stop():
        on_source_done(server)
    head = _filter_by_quality(ytmusic.search_songs(query, 20))
    if head and (not stop()):
        on_source_done(head)
        stream.warm(head[:3])
    if size <= 20 or len(head) < 15 or stop():
        return server + head
    songs = _filter_by_quality(ytmusic.search_songs(query, size))
    if not stop():
        on_source_done(songs)
    return server + songs


def fetch_fallback_cover_url(song: Song) -> str | None:
    if not song.cover_url:
        metadata.enrich(song)
    return song.cover_url

music_service = types.SimpleNamespace(available_sources=available_sources, search_streaming=search_streaming, fetch_fallback_cover_url=fetch_fallback_cover_url)

try:
    if sys.platform != 'win32':
        raise ImportError('Windows only')
    from winrt.windows.foundation import Uri
    from winrt.windows.media import MediaPlaybackStatus, MediaPlaybackType, SystemMediaTransportControlsButton as Button, SystemMediaTransportControlsTimelineProperties
    from winrt.windows.media.playback import MediaPlayer
    from winrt.windows.storage.streams import RandomAccessStreamReference
except ImportError as exc:
    MediaPlayer = None
    if sys.platform == 'win32':
        logger.warning('Media overlay disabled, missing winrt package: %s', exc)


def _artist_all(cid: str) -> list:
    songs = list(ytmusic.artist_songs(cid) or [])
    if songs and len(songs) <= 10:
        name = _first_artist(songs[0])
        seen = {x.key for x in songs}
        with suppress(Exception):
            for x in ytmusic.search_songs(name, 50) or []:
                if x.key not in seen and name.casefold() in (x.singers or '').casefold():
                    seen.add(x.key)
                    songs.append(x)
    return songs


class MediaControls(QObject):
    _pressed = Signal(object)
    _seek_requested = Signal(int)

    def __init__(self, player):
        super().__init__(player)
        self._p = player
        self._ref_pos, self._ref_t = (0, time.monotonic())
        self._mp = MediaPlayer()
        self._mp.command_manager.is_enabled = False
        self._c = self._mp.system_media_transport_controls
        self._c.is_enabled = True
        self._c.is_play_enabled = self._c.is_pause_enabled = True
        self._c.add_button_pressed(lambda s, a: self._pressed.emit(a.button))
        self._c.add_playback_position_change_requested(lambda s, a: self._seek_requested.emit(int(a.requested_playback_position.total_seconds() * 1000)))
        self._actions = {Button.PLAY: player.resume, Button.PAUSE: player.pause, Button.NEXT: player.next, Button.PREVIOUS: player.previous, Button.STOP: player.stop}
        self._status = {'playing': MediaPlaybackStatus.PLAYING, 'paused': MediaPlaybackStatus.PAUSED, 'stopped': MediaPlaybackStatus.STOPPED}
        self._pressed.connect(lambda b: self._actions.get(b, lambda: None)())
        self._seek_requested.connect(player.seek)
        player.song_changed.connect(self._on_song)
        player.state_changed.connect(self._on_state)
        player.queue_changed.connect(self._sync_buttons)
        player.duration_changed.connect(lambda _: self._sync_timeline())
        player.position_changed.connect(self._on_position)

    def _on_song(self, song) -> None:
        u = self._c.display_updater
        u.type = MediaPlaybackType.MUSIC
        m = u.music_properties
        m.title, m.artist, m.album_title = (song.song_name or '', song.singers or '', song.album or '')
        try:
            u.thumbnail = RandomAccessStreamReference.create_from_uri(Uri(song.cover_url)) if song.cover_url else None
        except Exception:
            logger.debug('Media overlay cover failed for %r', song.cover_url)
        u.update()
        self._sync_buttons()

    def _on_state(self, state: str) -> None:
        self._c.playback_status = self._status.get(state, MediaPlaybackStatus.STOPPED)
        self._sync_buttons()
        self._sync_timeline()

    def _sync_buttons(self) -> None:
        self._c.is_next_enabled = self._p.has_next
        self._c.is_previous_enabled = self._p.has_previous

    def _sync_timeline(self) -> None:
        dur = self._p.duration
        if dur <= 0:
            return
        self._ref_pos, self._ref_t = (self._p.position, time.monotonic())
        t = SystemMediaTransportControlsTimelineProperties()
        t.start_time = t.min_seek_time = timedelta(0)
        t.end_time = t.max_seek_time = timedelta(milliseconds=dur)
        t.position = timedelta(milliseconds=self._ref_pos)
        self._c.update_timeline_properties(t)

    def _on_position(self, pos: int) -> None:
        expected = self._ref_pos + (time.monotonic() - self._ref_t) * 1000 * self._p.is_playing
        if abs(pos - expected) > 1500:
            self._sync_timeline()


def _attach_media_controls(player):
    if MediaPlayer is None:
        return None
    try:
        return MediaControls(player)
    except Exception:
        logger.warning('Media overlay init failed', exc_info=True)
        return None


class _Deck:
    __slots__ = ('player', 'gain', 'rated')

    def __init__(self, owner):
        self.player = MpvPlayer(owner)
        self.gain = 1.0
        self.rated = None


class MusicPreviewPlayer(QObject):
    state_changed = Signal(str)
    position_changed = Signal(int)
    duration_changed = Signal(int)
    song_changed = Signal(object)
    queue_changed = Signal()
    error = Signal(str)
    repeat_changed = Signal(int)
    level = Signal(float)
    crossfade_started = Signal(int)
    rate_changed = Signal(float)
    meta_changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tap = None
        self._tap_on = self._tap_want = False
        self._tap_timer = QTimer(self, singleShot=True, interval=400, timeout=self._tap_apply)
        self._tap_failed = False
        self._decks = [_Deck(self)]
        self._cur = self._decks[0]
        self._vol = 1.0
        self._pre = None
        self._fading = None
        self._fade_timer = QTimer(self, interval=16, timeout=self._fade_step, timerType=Qt.PreciseTimer)
        self._prefetch_timer = QTimer(self, singleShot=True, interval=300, timeout=self._prefetch_next)
        self._wire_deck(self._decks[0])
        self._current_song: Song | None = None
        self._queue: list[Song] = []
        self._pos_of: dict[str, int] = {}
        self._urls: dict[str, str] = {}
        self._order: list[int] = []
        self._index = -1
        self._queued: list[str] = []
        self._pending_seek = 0
        self._last_pos = 0
        self._generation = 0
        self._failed = True
        self._retries: dict[str, int] = {}
        self._repeat = 0
        self._shuffle = False
        self._media_controls = None
        self._media_controls_tried = False
        self._apply_rate()

    def _ensure_media_controls(self) -> None:
        if not self._media_controls_tried:
            self._media_controls_tried = True
            self._media_controls = _attach_media_controls(self)

    @property
    def _player(self):
        return self._cur.player

    def _wire_deck(self, deck) -> None:
        p = deck.player
        p.state_changed.connect(partial(self._on_state_changed, deck))
        p.position_changed.connect(partial(self._on_position_changed, deck))
        p.duration_changed.connect(partial(self._on_duration, deck))
        p.error.connect(partial(self._on_deck_error, deck))
        p.status_changed.connect(partial(self._on_media_status_changed, deck))
        p.meta_changed.connect(partial(self._on_meta, deck))

    def _ensure_deck(self):
        if len(self._decks) < 2:
            deck = _Deck(self)
            self._wire_deck(deck)
            deck.player.set_volume(0.0)
            deck.player.set_speed(self.speed())
            deck.player.set_pitch(music_settings.pitch_semitones)
            self._decks.append(deck)
        return self._decks[-1]

    def _set_gain(self, deck, gain: float) -> None:
        deck.gain = gain
        deck.player.set_volume(self._vol * gain)

    def _idle_deck(self):
        busy = {self._cur} | ({self._fading[0]} if self._fading else set())
        return next((d for d in self._decks if d not in busy), None)

    def _drop_preload(self) -> None:
        pre, self._pre = (self._pre, None)
        if pre:
            pre['deck'].player.stop()

    def _preload_url(self, key: str, gen: int, url: str) -> None:
        pre = self._pre
        if pre and pre['key'] == key and (gen == self._generation):
            d = pre['deck']
            self._set_gain(d, 0.0)
            d.player.load(url)
            d.player.pause()

    def _move_tap(self, old, new) -> None:
        if self._tap_on:
            with suppress(Exception):
                old.player.set_level_meter(False)
                new.player.set_level_meter(True)

    def _promote(self, fade_ms: int) -> None:
        pre, self._pre = (self._pre, None)
        self._end_fade()
        old, new = (self._cur, pre['deck'])
        self._cur, self._failed, self._last_pos = (new, False, 0)
        self._apply_rate()
        self._move_tap(old, new)
        new.player.play()
        if fade_ms > 0 and old.player.is_playing():
            self._fading = (old, new, time.monotonic(), fade_ms / 1000)
            self._set_gain(old, 1.0)
            self._set_gain(new, 0.0)
            self._fade_timer.start()
            self.crossfade_started.emit(fade_ms)
        else:
            old.player.stop()
            self._set_gain(old, 0.0)
            self._set_gain(new, 1.0)
        self.song_changed.emit(pre['song'])
        self.duration_changed.emit(new.player.duration())
        self.position_changed.emit(0)
        self._prefetch_timer.start()

    def _fade_step(self) -> None:
        old, new, t0, dur = self._fading
        t = min(1.0, (time.monotonic() - t0) / dur)
        t = t * t * (3 - 2 * t)
        g = (round(math.sin(t * math.pi / 2), 3), round(math.cos(t * math.pi / 2), 3))
        if g[0] != new.gain:
            self._set_gain(new, g[0])
            self._set_gain(old, g[1])
        if t >= 1.0:
            self._end_fade()
            self._prefetch_timer.start()

    def _end_fade(self) -> None:
        self._fade_timer.stop()
        if self._fading:
            old, new = self._fading[:2]
            self._fading = None
            old.player.stop()
            self._set_gain(old, 0.0)
            self._set_gain(new, 1.0)

    def _maybe_handoff(self, pos: int) -> None:
        pre = self._pre
        if not pre or not pre['ready'] or self._fading or (self._repeat == 2) or (pos < 1000):
            return
        dur = self._player.duration()
        rate = self.rate()
        fade = min(music_settings.crossfade_s * 1000, dur / rate / 2)
        left = (dur - pos) / rate
        if dur > 0 and left <= (fade or 150):
            self._index, self._current_song = (pre['idx'], pre['song'])
            self._consume(pre['song'].key)
            self._generation += 1
            self._promote(int(min(fade, left)) if fade else 0)

    def set_crossfade(self, seconds: float) -> None:
        music_settings.crossfade_s = max(0.0, min(12.0, float(seconds)))
        self._prefetch_next()

    def set_gapless(self, on: bool) -> None:
        music_settings.gapless = bool(on)
        self._prefetch_next()

    def set_queue(self, songs: list[Song], urls: dict[str, str]) -> None:
        current = self._current_song
        if len(songs) == len(self._queue) and all((a.key == b.key for a, b in zip(songs, self._queue))):
            self._urls.update(urls)
            return
        held = [self._queue[self._pos_of[k]] for k in self._queued]
        keys = {x.key for x in songs}
        self._queue = [*songs, *(x for x in held if x.key not in keys)]
        self._pos_of = {x.key: i for i, x in enumerate(self._queue)}
        self._urls.update(urls)
        self._rebuild_order(current)

    def _rebuild_order(self, keep_song: Song | None=None) -> None:
        self._drop_preload()
        n = len(self._queue)
        self._order = list(range(n))
        if self._shuffle:
            random.shuffle(self._order)
        song_idx = self._pos_of.get(keep_song.key) if keep_song is not None else None
        if song_idx is not None:
            if self._shuffle:
                j = self._order.index(song_idx)
                self._order[0], self._order[j] = (self._order[j], self._order[0])
            self._index = self._order.index(song_idx)
        else:
            self._index = -1
        self._splice_queued()
        self.queue_changed.emit()

    def queue_songs(self) -> list[Song]:
        return [self._queue[i] for i in self._order]

    def _consume(self, key: str) -> None:
        if key in self._queued:
            self._queued.remove(key)

    def _splice_queued(self) -> None:
        if not self._queued:
            return
        moving = [self._pos_of[k] for k in self._queued]
        cur = self._order[self._index] if 0 <= self._index < len(self._order) else None
        skip = set(moving) - {cur}
        order = [i for i in self._order if i not in skip]
        index = order.index(cur) if cur is not None else -1
        order[index + 1:index + 1] = [i for i in moving if i != cur]
        if order != self._order:
            self._drop_preload()
            self._order, self._index = order, index

    def add_to_queue(self, songs: list[Song], play_next: bool=False) -> int:
        current = self._current_song and self._current_song.key
        new = {s.key: s for s in songs if s.key != current}
        if not new:
            return 0
        self._drop_preload()
        for key, song in new.items():
            if key not in self._pos_of:
                self._pos_of[key] = len(self._queue)
                self._order.append(len(self._queue))
                self._queue.append(song)
            self._urls[key] = song.download_url
        rest = [k for k in self._queued if k not in new]
        self._queued = [*new, *rest] if play_next else [*rest, *new]
        self._splice_queued()
        self.queue_changed.emit()
        self._prefetch_timer.start()
        return len(new)

    def remove_from_queue(self, keys) -> None:
        drop = set(keys) & self._pos_of.keys()
        if self._current_song is not None:
            drop.discard(self._current_song.key)
        if not drop:
            return
        self._drop_preload()
        order = [self._queue[i].key for i in self._order]
        index = sum(k not in drop for k in order[:self._index + 1]) - 1
        self._queue = [s for s in self._queue if s.key not in drop]
        self._pos_of = {s.key: i for i, s in enumerate(self._queue)}
        self._order = [self._pos_of[k] for k in order if k not in drop]
        self._index = index
        self._queued = [k for k in self._queued if k not in drop]
        self.queue_changed.emit()
        self._prefetch_timer.start()

    def jump(self, song: Song) -> None:
        pos = self._pos_of.get(song.key)
        if pos is None:
            return
        self._consume(song.key)
        self._pending_seek = 0
        self._index = self._order.index(pos)
        self._splice_queued()
        self.queue_changed.emit()
        self._play_current()

    def set_repeat(self, mode: int) -> None:
        mode = max(0, min(2, int(mode)))
        if mode != self._repeat:
            self._repeat = mode
            self.repeat_changed.emit(mode)

    def cycle_repeat(self) -> None:
        self.set_repeat((self._repeat + 1) % 3)

    @property
    def repeat(self) -> int:
        return self._repeat

    def set_shuffle(self, enabled: bool) -> None:
        self._shuffle = enabled
        self._rebuild_order(self._current_song)

    @property
    def shuffle(self) -> bool:
        return self._shuffle

    def play_song(self, song: Song, url: str, queue: list[Song] | None=None, urls: dict[str, str] | None=None, start_ms: int=0) -> None:
        self._pending_seek = max(0, int(start_ms or 0))
        self._consume(song.key)
        if queue is not None:
            self.set_queue(queue, urls or {})
        elif song.key not in self._pos_of:
            self._pos_of[song.key] = len(self._queue)
            self._queue.append(song)
            self._rebuild_order(self._current_song)
        song_idx = self._pos_of.get(song.key)
        if song_idx is not None:
            if self._shuffle:
                self._rebuild_order(song)
            self._index = self._order.index(song_idx)
            self._splice_queued()
            self.queue_changed.emit()
        self._urls[song.key] = url
        self._play_current()

    def _play_current(self) -> None:
        if not 0 <= self._index < len(self._order):
            return
        song = self._queue[self._order[self._index]]
        url = self._urls.get(song.key)
        if not url:
            self.error.emit(tr('music.no_preview_content'))
            return
        self._consume(song.key)
        self._current_song = song
        self._generation += 1
        self._failed = True
        self._last_pos = self._pending_seek
        pre = self._pre
        if pre and pre['key'] == song.key and pre['ready'] and (not self._pending_seek):
            self._promote(0)
            return
        self._drop_preload()
        self._end_fade()
        for d in self._decks:
            d.player.stop()
            self._set_gain(d, 1.0 if d is self._cur else 0.0)
        self._player.stop()
        self._apply_rate()
        self._ensure_media_controls()
        self.song_changed.emit(song)
        if stream.is_sentinel(url):
            submit(stream.prepare, args=(song,), on_done=partial(self._resolved, self._generation), on_error=partial(self._resolve_failed, self._generation), priority=Priority.HIGH, pool=NET)
        else:
            self._open(url)

    def _open(self, url: str) -> None:
        self._failed = False
        self._player.load(url)

    def _next_index(self):
        nxt = self._index + 1
        if nxt >= len(self._order):
            if not self._repeat:
                return None
            nxt = 0
        return nxt if 0 <= nxt < len(self._order) else None

    def _prefetch_next(self) -> None:
        nxt = self._next_index()
        if nxt is None or self._current_song is None or self._repeat == 2:
            return
        song = self._queue[self._order[nxt]]
        url = self._urls.get(song.key)
        if song is self._current_song or not url:
            return
        warm = lambda err: logger.debug('Prefetch failed: %s', err)
        if not (music_settings.gapless or music_settings.crossfade_s > 0):
            self._drop_preload()
            if stream.is_sentinel(url):
                submit(stream.prepare, args=(song, True), on_error=warm, priority=Priority.PREFETCH, pool=NET)
            return
        if self._pre and self._pre['key'] == song.key:
            return
        deck = self._idle_deck()
        if deck is None and len(self._decks) < 2:
            deck = self._ensure_deck()
        if deck is None:
            return
        self._drop_preload()
        gen = self._generation
        self._pre = {'key': song.key, 'song': song, 'idx': nxt, 'deck': deck, 'ready': False}
        if stream.is_sentinel(url):
            submit(stream.prepare, args=(song,), on_done=partial(self._preload_url, song.key, gen), on_error=warm, priority=Priority.LOW, pool=NET)
        else:
            self._preload_url(song.key, gen, url)

    def _resolved(self, generation: int, url: str) -> None:
        if generation == self._generation and self._current_song is not None:
            self._open(url)

    def _resolve_failed(self, generation: int, err) -> None:
        if generation == self._generation and self._current_song is not None:
            self.error.emit(str(err)[:120])

    def tap_levels(self, on: bool) -> None:
        self._tap_want = on
        self._tap_timer.start()

    def _tap_apply(self) -> None:
        if self._tap_want == self._tap_on:
            return
        self._tap_on = self._tap_want
        with suppress(Exception):
            self._player.set_level_meter(self._tap_on)

    def _on_duration(self, deck, ms: int) -> None:
        if deck is self._cur:
            key = self._current_song and self._current_song.key
            if ms > 0 and key != getattr(deck, 'rated', None) and (music_settings.pitch_semitones or self.speed() != 1.0):
                deck.rated = key
                self._apply_rate()
                deck.player._ensure_filters()
            self.duration_changed.emit(ms)

    def _on_meta(self, deck, *_args) -> None:
        if deck is self._cur:
            self.meta_changed.emit(deck.player.metadata())

    def _on_deck_error(self, deck, text: str) -> None:
        if deck is self._cur:
            self._on_error(text)
        elif self._pre and self._pre['deck'] is deck:
            self._drop_preload()

    def _on_position_changed(self, deck, position: int) -> None:
        if deck is not self._cur:
            return
        if position > 0 and (not self._failed) and (not self._pending_seek):
            self._last_pos = position
            if position > 3000 and self._current_song is not None:
                self._retries.pop(self._current_song.key, None)
        self.position_changed.emit(position)
        self._maybe_handoff(position)

    @property
    def resume_position(self) -> int:
        return self._last_pos

    def next(self) -> None:
        if not self._order:
            return
        nxt = self._index + 1
        if nxt >= len(self._order):
            if not self._repeat:
                return
            nxt = 0
        self._index = nxt
        self._play_current()

    def previous(self) -> None:
        if not self._order:
            return
        prv = self._index - 1
        if prv < 0:
            if not self._repeat:
                prv = 0
            else:
                prv = len(self._order) - 1
        self._index = prv
        self._play_current()

    @property
    def has_next(self) -> bool:
        return self._index + 1 < len(self._order) or self._repeat

    @property
    def has_previous(self) -> bool:
        return self._index > 0 or self._repeat

    def pause(self) -> None:
        self._player.pause()

    def resume(self) -> None:
        self._player.play()

    def toggle_play_pause(self) -> None:
        if self.is_playing:
            self.pause()
        else:
            self.resume()

    def stop(self) -> None:
        self._generation += 1
        self._failed = True
        self._end_fade()
        self._drop_preload()
        for d in self._decks:
            d.player.stop()
            self._set_gain(d, 1.0 if d is self._cur else 0.0)
        self._current_song = None

    def speed(self) -> float:
        song = self._current_song
        return song and music_settings.speed_by_song.get(song.key) or music_settings.playback_speed

    def rate(self) -> float:
        return max(0.25, self.speed())

    def has_song_speed(self) -> bool:
        return bool(self._current_song and self._current_song.key in music_settings.speed_by_song)

    def _apply_speed(self) -> None:
        sp = self.speed()
        for d in self._decks:
            d.player.set_speed(sp)
        self.rate_changed.emit(self.rate())

    def _apply_pitch(self) -> None:
        st = music_settings.pitch_semitones
        for d in self._decks:
            d.player.set_pitch(st)

    def _apply_rate(self) -> None:
        self._apply_speed()
        self._apply_pitch()

    def set_pitch(self, pitch: float) -> None:
        music_settings.pitch_semitones = 12 * math.log2(max(0.5, pitch / 100)) if pitch != 100 else 0.0
        self._apply_pitch()

    def set_speed(self, speed: float, per_song: bool) -> None:
        song = self._current_song
        if per_song and song is not None:
            music_settings.speed_by_song[song.key] = speed
        else:
            music_settings.playback_speed = speed
            if song is not None:
                music_settings.speed_by_song.pop(song.key, None)
        self._apply_speed()

    def seek(self, position_ms: int) -> None:
        self._last_pos = max(0, position_ms)
        self._player.seek(position_ms)

    def set_volume(self, volume: float) -> None:
        self._vol = max(0.0, min(1.0, volume))
        for d in self._decks:
            d.player.set_muted(False)
            d.player.set_volume(self._vol * d.gain)

    def set_muted(self, muted: bool) -> None:
        for d in self._decks:
            d.player.set_muted(muted)

    @property
    def is_muted(self) -> bool:
        return self._cur.player.is_muted()

    @property
    def volume(self) -> float:
        return self._vol

    @property
    def position(self) -> int:
        return self._player.position()

    @property
    def duration(self) -> int:
        return self._player.duration()

    @property
    def current_song(self) -> Song | None:
        return self._current_song

    @property
    def is_playing(self) -> bool:
        return self._player.is_playing()

    def _on_state_changed(self, deck, state: str) -> None:
        if deck is not self._cur:
            return
        self.state_changed.emit(state)
        try:
            from src.gui.pages.settings_page import get_sound_manager
            get_sound_manager().set_media_playing('music', state == 'playing', owner=self)
        except Exception:
            logger.debug('Ambiance ducking update failed', exc_info=True)

    def _on_media_status_changed(self, deck, status: str) -> None:
        ready = ('loaded', 'playing')
        if deck is not self._cur:
            if self._pre and self._pre['deck'] is deck and (status in ready):
                self._pre['ready'] = True
            return
        if status in ready:
            self._prefetch_timer.start()
        if status in ready and self._pending_seek and self._player.is_seekable():
            position, self._pending_seek = (self._pending_seek, 0)
            self._player.seek(position)
        if status == 'ended' and (not self._failed):
            duration = self._player.duration()
            if duration > 0 and self._last_pos < duration - 5000:
                self._on_error('Stream ended early')
                return
            if self._repeat == 2 and self._current_song is not None:
                self._player.seek(0)
                self._player.play()
            elif self.has_next:
                self.next()
            else:
                self.stop()

    def _on_error(self, error_string: str) -> None:
        if self._failed:
            return
        self._failed = True
        song = self._current_song
        if song is not None and stream.is_sentinel(self._urls.get(song.key)) and (self._retries.get(song.key, 0) < 2):
            self._retries[song.key] = self._retries.get(song.key, 0) + 1
            stream.discard(song, bad=True)
            self._pending_seek = self._last_pos
            self._drop_preload()
            self._play_current()
            return
        logger.warning('Music preview player error: %s', error_string)
        self.error.emit(error_string)


def close_http_client() -> None:
    try:
        _http.close()
    except Exception:
        pass


def _format_ms(ms: int) -> str:
    s = max(0, ms) // 1000
    return f'{s // 60}:{s % 60:02d}'


def _format_source(src: str) -> str:
    if src == ytmusic.SOURCE:
        return ''
    for suf in ('MusicClient', 'Client'):
        if src and src.endswith(suf):
            return src[:-len(suf)] or src
    return src or ''


def _first_artist(song) -> str:
    return (song.singers or '').split(',')[0].strip()


def _playable(song) -> bool:
    return isinstance(song.download_url, str) and bool(song.download_url)


class Playlist:
    __slots__ = ('id', 'name', 'songs')

    def __init__(self, id: str, name: str, songs: list | None=None):
        self.id, self.name, self.songs = (id, name, songs if songs is not None else [])


class PlaylistStore(QObject):
    playlists_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pl: dict[str, Playlist] = {}
        try:
            with open(_PLAYLISTS_FILE, 'r', encoding='utf-8') as fh:
                entries = json.load(fh).get('playlists', [])
        except (OSError, json.JSONDecodeError):
            entries = []
        for e in entries:
            try:
                pid = e.get('id') or uuid.uuid4().hex
                self._pl[pid] = Playlist(pid, e.get('name') or tr('music.untitled'), [Song.from_dict(d) for d in e.get('songs', [])])
            except Exception:
                logger.exception('Failed to parse a saved playlist entry')

    def _commit(self) -> None:
        try:
            os.makedirs(_PLAYLISTS_DIR, exist_ok=True)
            payload = {'playlists': [{'id': p.id, 'name': p.name, 'songs': [s.to_dict() for s in p.songs]} for p in self._pl.values()]}
            with open(_PLAYLISTS_FILE + '.tmp', 'w', encoding='utf-8') as fh:
                json.dump(payload, fh)
            os.replace(_PLAYLISTS_FILE + '.tmp', _PLAYLISTS_FILE)
        except OSError as exc:
            logger.error('Failed to save music playlists: %s', exc)
        self.playlists_changed.emit()

    def all_playlists(self) -> list[Playlist]:
        return list(self._pl.values())

    def get(self, pid) -> Playlist | None:
        return self._pl.get(pid)

    def create(self, name: str) -> Playlist:
        pl = Playlist(uuid.uuid4().hex, (name or '').strip() or tr('music.untitled_playlist'))
        self._pl[pl.id] = pl
        self._commit()
        return pl

    def rename(self, pid: str, name: str) -> None:
        if pid in self._pl and name.strip():
            self._pl[pid].name = name.strip()
            self._commit()

    def delete(self, pid: str) -> None:
        if self._pl.pop(pid, None) is not None:
            self._commit()

    def add_song(self, pid: str, song) -> bool:
        pl = self._pl.get(pid)
        if pl is None or any((s.key == song.key for s in pl.songs)):
            return False
        pl.songs.append(song)
        self._commit()
        return True

    def add_songs(self, pid: str, songs: list) -> int:
        pl = self._pl.get(pid)
        if pl is None or not songs:
            return 0
        pl.songs.extend(songs)
        self._commit()
        return len(songs)

    def remove_songs(self, pid: str, keys) -> int:
        pl = self._pl.get(pid)
        if pl is None or not keys:
            return 0
        drop = {k if isinstance(k, str) else getattr(k, 'key', k) for k in keys}
        keep = [s for s in pl.songs if s.key not in drop]
        removed = len(pl.songs) - len(keep)
        if removed:
            pl.songs = keep
            self._commit()
        return removed

    def remove_song(self, pid: str, key: str) -> None:
        self.remove_songs(pid, [key])


def _reduced_motion() -> bool:
    return not animations_enabled()
