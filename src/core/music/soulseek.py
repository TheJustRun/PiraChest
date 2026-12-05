from __future__ import annotations

import asyncio
import logging
import os
import re
import socket
import threading
import time

from src.core import credentials
from src.core.models import MusicItem

logger = logging.getLogger(__name__)
logging.getLogger('aioslsk').setLevel(logging.ERROR)

SOURCE = 'Soulseek'
_AUDIO_EXT = {'mp3', 'flac', 'wav', 'm4a', 'aac', 'ogg', 'opus', 'wma', 'ape', 'alac', 'aiff'}
_PREFIX = 'soulseek:'
_AUTH_REASONS = {
    'INVALIDPASS': 'Wrong password, or that username is already taken. A new username is registered automatically on first login.',
    'INVALIDUSERNAME': 'That username is not allowed by Soulseek (check length, spaces and characters).',
    'SVRFULL': 'The Soulseek server is full, try again later.',
    'SVRPRIVATE': 'The Soulseek server is private.',
}
_TRACK_NO = re.compile(r'^\d{1,3}\s*[-.)_ ]\s*')


class _AsyncioShim:
    def __getattr__(self, name):
        return getattr(asyncio, name)

    async def open_connection(self, host, port, **kwargs):
        from src.core import net
        net.guard()
        source = net.source_ip()
        if source:
            kwargs['local_addr'] = (source, 0)
        return await asyncio.open_connection(host, port, **kwargs)

    async def start_server(self, cb, host=None, port=None, **kwargs):
        from src.core import net
        net.guard()
        return await asyncio.start_server(cb, net.source_ip() or host, port, **kwargs)


def _patch_sockets() -> None:
    from aioslsk.network import connection
    if not isinstance(connection.asyncio, _AsyncioShim):
        connection.asyncio = _AsyncioShim()


def _check_network() -> None:
    from src.core import net
    net.guard()
    if net.proxy_url():
        raise RuntimeError('Soulseek cannot be routed through a proxy. Disable the proxy or use a VPN bind address.')
    if ':' in net.source_ip():
        raise RuntimeError('Soulseek needs an IPv4 bind address')


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('', 0))
        return sock.getsockname()[1]


def _err(exc: BaseException) -> str:
    return (str(exc) or type(exc).__name__)[:300]


def is_sentinel(url) -> bool:
    return isinstance(url, str) and url.startswith(_PREFIX)


def parse_sentinel(url: str) -> tuple[str, str]:
    parts = str(url or '').split(':', 2)
    if len(parts) != 3 or parts[0] != 'soulseek':
        raise ValueError('Invalid Soulseek track reference')
    return parts[1], parts[2]


def _split(filename: str) -> tuple[str, str, str]:
    path = filename.replace('\\', '/').split('/')
    raw = os.path.splitext(path[-1])[0].replace('_', ' ').strip()
    folder = path[-2].strip() if len(path) > 1 else ''
    stem = _TRACK_NO.sub('', raw).strip() or raw
    if ' - ' in stem:
        artist, title = stem.split(' - ', 1)
        return title.strip() or stem, artist.strip(), folder
    if '-' in stem and '-' in folder:
        artist, title = stem.split('-', 1)
        if folder.replace('_', ' ').casefold().startswith(artist.strip().casefold()):
            return title.strip() or stem, artist.strip(), folder
    return stem or 'Unknown', '', folder


def dir_of(filename: str) -> str:
    return filename[:max(filename.rfind('\\'), filename.rfind('/'))] if ('\\' in filename or '/' in filename) else ''


def _norm(path: str) -> str:
    return path.replace('/', '\\').rstrip('\\').casefold()


def result_to_song(username: str, data, peer=None) -> MusicItem | None:
    filename = getattr(data, 'filename', '') or ''
    ext = (getattr(data, 'extension', '') or filename.rsplit('.', 1)[-1]).lower().lstrip('.')
    if not filename or ext not in _AUDIO_EXT:
        return None
    title, artist, folder = _split(filename)
    try:
        attrs = {k.name: v for k, v in data.get_attribute_map().items()}
    except Exception:
        attrs = {}
    bitrate = attrs.get('BITRATE')
    duration = attrs.get('DURATION')
    return MusicItem(
        provider=SOURCE,
        id=f'{username}:{filename}',
        title=title,
        artist=artist or username,
        album=folder,
        duration_s=int(duration) if duration else None,
        duration=f'{int(duration) // 60}:{int(duration) % 60:02d}' if duration else None,
        ext=ext,
        bitrate=int(bitrate) if bitrate else None,
        file_size_bytes=int(getattr(data, 'filesize', 0) or 0) or None,
        source=SOURCE,
        download_url=f'{_PREFIX}{username}:{filename}',
        raw={'username': username, 'filename': filename, 'artist': artist,
             'free': bool(getattr(peer, 'has_free_slots', False)),
             'speed': int(getattr(peer, 'avg_speed', 0) or 0),
             'queue': int(getattr(peer, 'queue_size', 0) or 0),
             'sources': [[username, filename]]},
    )


class SoulseekService:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._client = None
        self._stop: asyncio.Event | None = None
        self._ready = threading.Event()
        self._state = 'offline'
        self._error = ''
        self._username = ''
        self._auth_failed = False

    @property
    def state(self) -> str:
        return self._state

    @property
    def username(self) -> str:
        return self._username

    @property
    def error(self) -> str:
        return self._error

    @property
    def online(self) -> bool:
        return self._state == 'online'

    def login(self, username: str, password: str, download_dir: str) -> None:
        _check_network()
        username, password = (username or '').strip(), password or ''
        if not username or not password:
            raise RuntimeError('Soulseek username and password are required')
        for attempt in range(2):
            try:
                return self._login_once(username, password, download_dir)
            except PermissionError:
                raise
            except RuntimeError:
                if attempt or 'already connecting' in self._error:
                    raise
                self.logout()

    def _login_once(self, username: str, password: str, download_dir: str) -> None:
        with self._lock:
            if self._state == 'online':
                return
            if self._thread is not None and self._thread.is_alive():
                self._error = 'already connecting'
                raise RuntimeError('Soulseek is already connecting')
            self._state, self._error, self._username, self._auth_failed = 'connecting', '', username, False
            self._ready.clear()
            self._thread = threading.Thread(target=self._run, args=(username, password, download_dir),
                                            daemon=True, name='soulseek')
            self._thread.start()
        if not self._ready.wait(60):
            self._error = 'Timed out connecting to Soulseek'
            self.logout()
            raise RuntimeError(self._error)
        if self._state != 'online':
            error = self._error or 'Soulseek login failed'
            raise (PermissionError if self._auth_failed else RuntimeError)(error)

    def logout(self) -> None:
        with self._lock:
            loop, stop, thread = self._loop, self._stop, self._thread
        if loop is not None and stop is not None:
            try:
                loop.call_soon_threadsafe(stop.set)
            except RuntimeError:
                pass
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(10)
        with self._lock:
            self._thread = self._loop = self._client = self._stop = None
            self._state = 'offline'
            self._username = ''

    def _run(self, username: str, password: str, download_dir: str) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._main(username, password, download_dir))
        except BaseException as exc:
            self._auth_failed = isinstance(exc, PermissionError)
            logger.warning('Soulseek session ended: %s', _err(exc), exc_info=not isinstance(exc, (RuntimeError, PermissionError)))
            self._error = _err(exc)
        finally:
            self._state = 'offline'
            self._ready.set()
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            loop.close()
            self._loop = None

    async def _main(self, username: str, password: str, download_dir: str) -> None:
        from aioslsk.client import SoulSeekClient
        from aioslsk.settings import Settings
        from src.core import net

        _patch_sockets()
        prefs = net._prefs()
        settings = Settings(credentials={'username': username, 'password': password})
        settings.shares.download = download_dir
        settings.shares.scan_on_start = False
        settings.network.listening.port = _free_port()
        settings.network.listening.obfuscated_port = _free_port()
        settings.network.upnp.enabled = bool(prefs.upnp) and not prefs.anonymous and not net.source_ip()
        settings.network.upnp.search_timeout = 3
        settings.network.peer.obfuscate = bool(prefs.require_encryption)
        settings.network.server.reconnect.auto = True
        client = SoulSeekClient(settings)
        self._stop = asyncio.Event()
        try:
            await client.start()
            try:
                await asyncio.wait_for(client.login(), 30)
            except asyncio.TimeoutError:
                raise RuntimeError('Soulseek server did not answer the login request') from None
            except Exception as exc:
                if type(exc).__name__ == 'AuthenticationError':
                    reason = str(exc.args[0] if exc.args else '').upper()
                    raise PermissionError(_AUTH_REASONS.get(reason, f'Soulseek rejected the login ({reason or "unknown reason"})')) from None
                raise
            logger.info('Soulseek logged in as %s', username)
            self._client = client
            self._state = 'online'
            self._ready.set()
            await self._stop.wait()
        finally:
            self._client = None
            try:
                await client.stop()
            except Exception:
                logger.debug('Soulseek shutdown failed', exc_info=True)

    def _call(self, coro, timeout: float | None = None):
        try:
            _check_network()
        except RuntimeError:
            coro.close()
            self.logout()
            raise
        loop = self._loop
        if self._state != 'online' or loop is None or not loop.is_running():
            coro.close()
            raise RuntimeError('Soulseek is not connected')
        try:
            return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout)
        except TimeoutError as exc:
            raise RuntimeError('Soulseek request timed out') from exc

    async def _search(self, query: str, timeout: float, on_count=None, is_cancelled=None, user: str = ''):
        client = self._client
        if client is None:
            raise RuntimeError('Soulseek is not connected')
        request = await (client.searches.search_user(user, query) if user else client.searches.search(query))
        start = time.monotonic()
        seen = files = 0
        try:
            while True:
                await asyncio.sleep(0.25)
                elapsed = time.monotonic() - start
                for r in request.results[seen:]:
                    files += len(r.shared_items)
                    seen += 1
                if on_count is not None:
                    on_count(files)
                if elapsed >= timeout or (elapsed >= 4 and files >= 1500):
                    break
                if is_cancelled is not None and is_cancelled():
                    break
            results = list(request.results)
        finally:
            try:
                client.searches.remove_request(request)
            except Exception:
                pass
        return sorted(results, key=lambda r: (not r.has_free_slots, r.queue_size or 0, -(r.avg_speed or 0)))

    def search(self, query: str, timeout: float = 10.0, on_count=None, is_cancelled=None, user: str = '') -> list[MusicItem]:
        query = (query or '').strip()
        if not query:
            return []
        results = []
        for _ in range(2):
            try:
                results = self._call(self._search(query, timeout, on_count, is_cancelled, user), timeout + 15)
            except RuntimeError:
                raise
            except Exception as exc:
                raise RuntimeError(f'Soulseek search failed: {_err(exc)}') from None
            if results or (is_cancelled is not None and is_cancelled()):
                break
        found: dict[tuple[str, int], MusicItem] = {}
        for result in results:
            username = getattr(result, 'username', '') or ''
            for data in getattr(result, 'shared_items', None) or []:
                filename = getattr(data, 'filename', '') or ''
                key = (filename.replace('\\', '/').rsplit('/', 1)[-1].casefold(),
                       int(getattr(data, 'filesize', 0) or 0))
                song = found.get(key)
                if song is not None:
                    sources = song.raw['sources']
                    if all(user != username for user, _name in sources):
                        sources.append([username, filename])
                    continue
                if len(found) >= 3000:
                    continue
                try:
                    song = result_to_song(username, data, result)
                except Exception:
                    logger.debug('Bad Soulseek result skipped', exc_info=True)
                    continue
                if song is not None:
                    found[key] = song
        return list(found.values())

    async def _folder(self, username: str, directory: str):
        from aioslsk.commands import PeerGetDirectoryContentCommand
        client = self._client
        if client is None:
            raise RuntimeError('Soulseek is not connected')
        command = PeerGetDirectoryContentCommand(username, directory)
        return await asyncio.wait_for(client.execute(command, response=True), 25)

    async def _shares(self, username: str):
        from aioslsk.commands import PeerGetSharesCommand
        client = self._client
        if client is None:
            raise RuntimeError('Soulseek is not connected')
        return await asyncio.wait_for(client.execute(PeerGetSharesCommand(username), response=True), 60)

    @staticmethod
    def _peer(raw: dict):
        return type('Peer', (), {'has_free_slots': raw.get('free'), 'avg_speed': raw.get('speed'),
                                 'queue_size': raw.get('queue')})()

    @staticmethod
    def _tracks(username: str, directory: str, files, peer) -> list[MusicItem]:
        songs = []
        for data in files:
            full = result_to_song(username, type('File', (), {
                'filename': f'{directory}\\{data.filename}', 'extension': data.extension, 'filesize': data.filesize,
                'get_attribute_map': data.get_attribute_map})(), peer)
            if full is not None:
                songs.append(full)
        return songs

    def folder(self, song: MusicItem) -> list[MusicItem]:
        username, filename = parse_sentinel(song.download_url)
        directory = dir_of(filename)
        if not directory:
            return []
        listing, error = None, None
        for _ in range(2):
            try:
                listing = self._call(self._folder(username, directory), 30)
                break
            except Exception as exc:
                error = exc
                if not self.online:
                    break
        if listing is None:
            raise RuntimeError(f'Could not open the folder: {_err(error)}')
        wanted = _norm(directory)
        entries = [e for e in listing or [] if _norm(e.name) == wanted] or \
                  [e for e in listing or [] if e.files and _norm(e.name).endswith(wanted.rsplit('\\', 1)[-1])][:1]
        peer = self._peer(song.raw or {})
        return [t for entry in entries for t in self._tracks(username, directory, entry.files, peer)]

    def browse(self, username: str) -> dict[str, list[MusicItem]]:
        try:
            directories, _locked = self._call(self._shares(username), 70)
        except Exception as exc:
            raise RuntimeError(f"Could not browse {username}'s shares: {_err(exc)}") from None
        tree = {}
        for entry in directories or []:
            songs = self._tracks(username, entry.name.rstrip('\\'), entry.files, self._peer({}))
            if songs:
                tree[entry.name.rstrip('\\')] = songs
        return dict(sorted(tree.items(), key=lambda kv: kv[0].casefold()))

    async def _download(self, username: str, filename: str, dest_dir: str, on_progress, is_cancelled,
                        on_status, patience: float):
        from aioslsk.transfer.state import TransferState
        client = self._client
        if client is None:
            raise RuntimeError('Soulseek is not connected')
        os.makedirs(dest_dir, exist_ok=True)
        client.settings.shares.download = dest_dir
        transfer = await client.transfers.download(username, filename)
        start = last_move = last_t = time.monotonic()
        asked, last, shown, place_task, failed_at = start, -1, '', None, 0.0
        try:
            while True:
                state = transfer.state.VALUE
                done = int(transfer.bytes_transfered or 0)
                total = int(transfer.filesize or 0)
                now = time.monotonic()
                if done != last:
                    if on_progress is not None:
                        speed = (done - last) / max(now - last_t, 0.001) if last >= 0 else 0.0
                        try:
                            on_progress(done, total, speed)
                        except Exception:
                            pass
                    last, last_move, last_t = done, now, now
                if state == TransferState.COMPLETE:
                    if not transfer.local_path:
                        raise RuntimeError('Soulseek finished without a local file')
                    path = transfer.local_path
                    try:
                        await client.transfers.remove(transfer)
                    except Exception:
                        logger.debug('Could not clear a finished transfer', exc_info=True)
                    return path
                if state == TransferState.FAILED:
                    failed_at = failed_at or now
                    if transfer.fail_reason or now - failed_at > 20:
                        raise RuntimeError(str(transfer.fail_reason or 'Could not reach this user'))
                else:
                    failed_at = 0.0
                if state == TransferState.ABORTED:
                    raise RuntimeError(str(transfer.abort_reason or 'Soulseek download aborted'))
                if is_cancelled is not None and is_cancelled():
                    raise RuntimeError('Cancelled')
                if state == TransferState.DOWNLOADING:
                    text = 'Downloading'
                    if now - last_move > 60:
                        raise RuntimeError('The transfer stalled')
                else:
                    if state == TransferState.INITIALIZING:
                        text = f'Connecting to {username}'
                    elif transfer.remotely_queued:
                        place = transfer.place_in_queue
                        text = f"Waiting in {username}'s queue" + (f' (#{place})' if place else '')
                        if now - asked > 10 and (place_task is None or place_task.done()):
                            asked = now
                            place_task = asyncio.ensure_future(client.transfers.request_place_in_queue(transfer))
                            place_task.add_done_callback(lambda t: t.cancelled() or t.exception())
                    else:
                        text = f'Contacting {username}'
                    if now - max(start, last_move) > patience:
                        raise RuntimeError(f'{username} did not start the transfer')
                if text != shown and on_status is not None:
                    shown = text
                    on_status(text)
                await asyncio.sleep(0.25)
        except BaseException:
            for action in (client.transfers.abort, client.transfers.remove):
                try:
                    await action(transfer)
                except Exception:
                    pass
            raise
        finally:
            if place_task is not None:
                place_task.cancel()

    def download(self, username: str, filename: str, dest_dir: str, on_progress=None, is_cancelled=None,
                 on_status=None, patience: float = 1800) -> str:
        return self._call(self._download(username, filename, dest_dir, on_progress, is_cancelled,
                                         on_status, patience), None)

    def download_song(self, song: MusicItem, dest_dir: str, on_progress=None, is_cancelled=None,
                      on_status=None) -> str:
        first = list(parse_sentinel(getattr(song, 'download_url', '')))
        extra = (getattr(song, 'raw', None) or {}).get('sources') or []
        sources = [first] + [list(x) for x in extra if list(x) != first][:7]
        for index, (username, filename) in enumerate(sources):
            last = index == len(sources) - 1
            for attempt in range(2 if last else 1):
                try:
                    return self.download(username, filename, dest_dir, on_progress, is_cancelled,
                                         on_status, 1800 if last else 40)
                except Exception as exc:
                    if not self.online or (is_cancelled is not None and is_cancelled()) or (last and attempt):
                        raise
                    logger.info('Soulseek source %s failed (%s), retrying', username, _err(exc))
                    if last:
                        time.sleep(3)
                    else:
                        break
        raise RuntimeError('No Soulseek source available')


soulseek = SoulseekService()
credentials.on_wipe(soulseek.logout)
