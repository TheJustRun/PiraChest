from __future__ import annotations

import errno
import hashlib
import html
import ipaddress
import mimetypes
import os
import re
import secrets
import select
import socket
import socketserver
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import weakref
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

SSDP_ADDR = ('239.255.255.250', 1900)
AVTRANSPORT = 'urn:schemas-upnp-org:service:AVTransport:1'
RENDERING = 'urn:schemas-upnp-org:service:RenderingControl:1'
CONNECTION = 'urn:schemas-upnp-org:service:ConnectionManager:1'
SEARCH_TARGETS = (
    'urn:schemas-upnp-org:device:MediaRenderer:1',
    'urn:schemas-upnp-org:service:AVTransport:1',
)
_UA = 'PiraChest/1.2 UPnP/1.0 DLNADOC/1.50'
_LAN = urllib.request.build_opener(urllib.request.ProxyHandler({}))
discovery_errors: set[int] = set()
_SEGMENT_MIMES = {
    '.ts': 'video/mp2t', '.mpegts': 'video/mp2t', '.m2ts': 'video/mp2t',
    '.mp4': 'video/mp4', '.m4s': 'video/mp4', '.m4v': 'video/mp4', '.cmfv': 'video/mp4',
    '.m4a': 'audio/mp4', '.cmfa': 'audio/mp4', '.aac': 'audio/aac', '.mp3': 'audio/mpeg',
    '.vtt': 'text/vtt', '.webvtt': 'text/vtt', '.webm': 'video/webm',
}
_EXT_FOR_MIME = {
    'application/vnd.apple.mpegurl': '.m3u8', 'application/x-mpegurl': '.m3u8',
    'video/mp4': '.mp4', 'video/x-matroska': '.mkv', 'video/webm': '.webm',
    'video/mp2t': '.ts', 'video/quicktime': '.mov', 'video/x-msvideo': '.avi',
    'audio/mpeg': '.mp3', 'audio/mp4': '.m4a', 'audio/aac': '.aac', 'audio/flac': '.flac',
    'audio/ogg': '.ogg', 'audio/wav': '.wav', 'image/jpeg': '.jpg', 'image/png': '.png',
}
_AUDIO_MIMES = {
    '.mp3': 'audio/mpeg', '.m4a': 'audio/mp4', '.aac': 'audio/aac', '.flac': 'audio/flac',
    '.ogg': 'audio/ogg', '.oga': 'audio/ogg', '.opus': 'audio/ogg', '.wav': 'audio/wav',
    '.webm': 'audio/webm', '.mkv': 'video/x-matroska', '.mp4': 'video/mp4',
    '.m4v': 'video/mp4', '.mov': 'video/quicktime', '.m3u8': 'application/vnd.apple.mpegurl',
    '.ts': 'video/mp2t',
}


class CastError(RuntimeError):
    pass


def _is_playlist(url: str, mime: str | None) -> bool:
    low = (mime or '').lower()
    if 'mpegurl' in low:
        return True
    return urllib.parse.urlsplit(url).path.lower().endswith('.m3u8')


def _single_variant(text: str) -> str:
    lines = text.splitlines()
    pairs = [(i, lines[i]) for i in range(len(lines) - 1) if lines[i].startswith('#EXT-X-STREAM-INF')]
    if len(pairs) < 2:
        return text

    def rank(item) -> tuple:
        attrs = item[1]
        res = re.search(r'RESOLUTION=\d+x(\d+)', attrs)
        bw = re.search(r'(?<!AVERAGE-)BANDWIDTH=(\d+)', attrs)
        codecs = re.search(r'CODECS="([^"]+)"', attrs)
        code = (codecs.group(1) if codecs else '').lower()
        avc = 'avc1' in code or 'avc3' in code or not code
        height = int(res.group(1)) if res else 0
        return (avc, height <= 1080, height if height <= 1080 else -height, int(bw.group(1)) if bw else 0)

    keep = max(pairs, key=rank)[0]
    drop = {i for i, _l in pairs if i != keep} | {i + 1 for i, _l in pairs if i != keep}
    return '\n'.join(l for i, l in enumerate(lines) if i not in drop)


def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def _child(elem, name: str):
    if elem is None:
        return None
    for item in elem:
        if _local(item.tag) == name:
            return item
    return None


def _children(elem, name: str) -> list:
    if elem is None:
        return []
    return [item for item in elem if _local(item.tag) == name]


def _text(elem, name: str, default: str = '') -> str:
    node = _child(elem, name)
    return (node.text or '').strip() if node is not None else default


def _local_ip(target: str = '') -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((target or '8.8.8.8', 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith('127.'):
                return ip
    except OSError:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith('127.'):
            return ip
    except OSError:
        pass
    return '127.0.0.1'


def _local_ipv4s() -> list[str]:
    ips: list[str] = []
    try:
        import psutil
        for addrs in psutil.net_if_addrs().values():
            ips += [a.address for a in addrs if a.family == socket.AF_INET]
    except Exception:
        pass
    if not ips and os.name == 'posix':
        try:
            import fcntl
            req = 0x8915 if sys.platform.startswith('linux') else 0xC0206921
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                for _, name in socket.if_nameindex():
                    try:
                        buf = fcntl.ioctl(sock.fileno(), req, struct.pack('256s', name.encode()[:15]))
                        ips.append(socket.inet_ntoa(buf[20:24]))
                    except OSError:
                        pass
        except Exception:
            pass
    if not ips:
        try:
            ips += socket.gethostbyname_ex(socket.gethostname())[2]
        except OSError:
            pass
    ips.append(_local_ip())
    out: list[str] = []
    for ip in ips:
        if ip and not ip.startswith(('127.', '169.254.')) and ip not in out:
            out.append(ip)
    return out


def _http_get(url: str, timeout: float = 3.0) -> bytes:
    req = urllib.request.Request(url, headers={'User-Agent': _UA})
    with _LAN.open(req, timeout=timeout) as resp:
        return resp.read(512 * 1024)


def parse_device_description(xml_text: str | bytes, location: str) -> dict | None:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    found = None
    base = _text(root, 'URLBase') or location
    for device in root.iter():
        if _local(device.tag) != 'device':
            continue
        name = _text(device, 'friendlyName')
        model = _text(device, 'modelName')
        udn = _text(device, 'UDN')
        services = {}
        for service_list in _children(device, 'serviceList'):
            for node in _children(service_list, 'service'):
                service_type = _text(node, 'serviceType')
                if service_type not in (AVTRANSPORT, RENDERING, CONNECTION):
                    continue
                control = _text(node, 'controlURL')
                if control:
                    services[service_type] = urllib.parse.urljoin(base, control)
        if AVTRANSPORT not in services:
            continue
        found = {
            'name': name or model or 'DLNA device',
            'model': model,
            'udn': udn,
            'location': location,
            'host': urllib.parse.urlsplit(location).hostname or '',
            'avtransport': services.get(AVTRANSPORT, ''),
            'rendering': services.get(RENDERING, ''),
            'connection': services.get(CONNECTION, ''),
            'services': services,
        }
        break
    if found is None or not found.get('avtransport'):
        return None
    return found


def _ssdp_socket(ip: str):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 4)
        sock.bind((ip, 0))
        if ip:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
    except OSError:
        sock.close()
        return None
    if hasattr(socket, 'SIO_UDP_CONNRESET'):
        try:
            sock.ioctl(socket.SIO_UDP_CONNRESET, False)
        except OSError:
            pass
    return sock


def discover_devices(timeout: float = 3.0, on_device=None) -> list[dict]:
    discovery_errors.clear()
    deadline = time.monotonic() + max(0.5, timeout)
    locations: list[str] = []
    seen_loc: set[str] = set()
    socks = [s for s in (_ssdp_socket(ip) for ip in (_local_ipv4s() or [''])) if s is not None]

    def send_all() -> None:
        for sock in socks:
            for st in SEARCH_TARGETS:
                msg = (
                    'M-SEARCH * HTTP/1.1\r\n'
                    f'HOST: {SSDP_ADDR[0]}:{SSDP_ADDR[1]}\r\n'
                    'MAN: "ssdp:discover"\r\n'
                    'MX: 2\r\n'
                    f'ST: {st}\r\n'
                    f'USER-AGENT: {_UA}\r\n\r\n'
                ).encode('utf-8')
                try:
                    sock.sendto(msg, SSDP_ADDR)
                except OSError as exc:
                    discovery_errors.add(exc.errno or 0)

    try:
        send_all()
        resend_at = time.monotonic() + 0.8
        while socks and time.monotonic() < deadline:
            if resend_at and time.monotonic() >= resend_at:
                send_all()
                resend_at = 0.0
            ready, _, _ = select.select(socks, [], [], 0.25)
            for sock in ready:
                try:
                    data, _addr = sock.recvfrom(65535)
                except OSError:
                    continue
                headers = {}
                for line in data.decode('utf-8', 'replace').splitlines()[1:]:
                    if ':' in line:
                        key, value = line.split(':', 1)
                        headers[key.strip().lower()] = value.strip()
                loc = headers.get('location')
                if loc and loc not in seen_loc:
                    seen_loc.add(loc)
                    locations.append(loc)
    finally:
        for sock in socks:
            sock.close()

    def fetch(loc):
        try:
            return parse_device_description(_http_get(loc), loc)
        except Exception:
            return None

    devices: list[dict] = []
    if locations:
        with ThreadPoolExecutor(max_workers=min(8, len(locations))) as pool:
            for device in pool.map(fetch, locations):
                if device is None:
                    continue
                key = device.get('udn') or device.get('location')
                if any((d.get('udn') or d.get('location')) == key for d in devices):
                    continue
                devices.append(device)
                if on_device is not None:
                    try:
                        on_device(device)
                    except Exception:
                        pass
    devices.sort(key=lambda d: (str(d.get('name') or '').casefold(), str(d.get('location') or '')))
    return devices


def _soap(control_url: str, service_type: str, action: str, args: dict, timeout: float = 8.0) -> dict:
    if not control_url:
        raise CastError('This device does not expose the required control service')
    parts = []
    for key, value in args.items():
        parts.append(f'<{key}>{escape(str(value))}</{key}>')
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        f'<s:Body><u:{action} xmlns:u="{service_type}">{"".join(parts)}</u:{action}></s:Body>'
        '</s:Envelope>'
    ).encode('utf-8')
    req = urllib.request.Request(
        control_url, data=body, method='POST',
        headers={
            'Content-Type': 'text/xml; charset="utf-8"',
            'SOAPACTION': f'"{service_type}#{action}"',
            'User-Agent': _UA,
        },
    )
    try:
        with _LAN.open(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = ''
        try:
            err_root = ET.fromstring(exc.read())
            code = ''
            desc = ''
            for node in err_root.iter():
                if _local(node.tag) == 'errorCode':
                    code = (node.text or '').strip()
                elif _local(node.tag) == 'errorDescription':
                    desc = (node.text or '').strip()
            detail = f'{code} {desc}'.strip()
        except Exception:
            detail = ''
        raise CastError(detail or f'Device returned HTTP {exc.code}') from exc
    except urllib.error.URLError as exc:
        raise CastError(f'Could not reach device: {exc.reason}') from exc
    except OSError as exc:
        raise CastError(str(exc)) from exc
    out = {}
    if not raw.strip():
        return out
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise CastError('Invalid response from device') from exc
    for node in root.iter():
        if _local(node.tag) in ('Response', 'Envelope', 'Body'):
            continue
        if len(node):
            continue
        local = _local(node.tag)
        if local and node.text is not None:
            out.setdefault(local, node.text)
    return out


def _hms_to_ms(value: str) -> int:
    value = (value or '').strip()
    if not value or value in ('NOT_IMPLEMENTED', '00:00:00'):
        return 0
    parts = value.split(':')
    try:
        nums = [float(x) for x in parts]
    except ValueError:
        return 0
    while len(nums) < 3:
        nums.insert(0, 0.0)
    return int((nums[-3] * 3600 + nums[-2] * 60 + nums[-1]) * 1000)


def _ms_to_hms(ms: int) -> str:
    sec = max(0, int(ms) // 1000)
    return f'{sec // 3600:02d}:{(sec % 3600) // 60:02d}:{sec % 60:02d}'


def _mime_for(url_or_path: str) -> str:
    path = urllib.parse.urlsplit(url_or_path).path
    ext = os.path.splitext(path)[1].lower()
    return _AUDIO_MIMES.get(ext) or mimetypes.guess_type(path)[0] or 'audio/mpeg'


def is_live(url: str) -> bool:
    return url.endswith('/live.ts')


def output_mime(url: str, mime: str) -> str:
    if is_live(url):
        return 'video/mpeg'
    return 'video/mp4' if url.endswith('/remux.mp4') else mime


def _features(url: str) -> str:
    seek = '00;DLNA.ORG_CI=1' if is_live(url) else '01;DLNA.ORG_CI=0'
    return f'DLNA.ORG_OP={seek};DLNA.ORG_FLAGS=01700000000000000000000000000000'


def _didl(title: str, url: str, mime: str, item_class: str = '', info: dict | None = None) -> str:
    info = info or {}
    kind = item_class or ('object.item.videoItem' if mime.startswith('video/') else 'object.item.audioItem.musicTrack')
    protocol = f'http-get:*:{mime}:{_features(url)}'
    tags = ''
    if info.get('artist'):
        tags += f'<dc:creator>{html.escape(info["artist"])}</dc:creator><upnp:artist>{html.escape(info["artist"])}</upnp:artist>'
    if info.get('album'):
        tags += f'<upnp:album>{html.escape(info["album"])}</upnp:album>'
    if info.get('art'):
        tags += f'<upnp:albumArtURI dlna:profileID="JPEG_TN">{html.escape(info["art"])}</upnp:albumArtURI>'
    duration = f' duration="{_ms_to_hms(int(info["duration"]) * 1000)}"' if info.get('duration') else ''
    return (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
        'xmlns:dlna="urn:schemas-dlna-org:metadata-1-0/">'
        '<item id="0" parentID="-1" restricted="1">'
        f'<dc:title>{html.escape(title or "Media")}</dc:title>{tags}'
        f'<upnp:class>{kind}</upnp:class>'
        f'<res protocolInfo="{protocol}"{duration}>{html.escape(url)}</res>'
        '</item></DIDL-Lite>'
    )


class CastClient:
    def __init__(self, device: dict):
        self.device = dict(device)
        self.av = self.device.get('avtransport') or self.device.get('services', {}).get(AVTRANSPORT, '')
        self.rendering = self.device.get('rendering') or self.device.get('services', {}).get(RENDERING, '')
        self.connection = self.device.get('connection') or self.device.get('services', {}).get(CONNECTION, '')
        if not self.av:
            raise CastError('This device does not support media casting')

    @property
    def name(self) -> str:
        return self.device.get('name') or 'DLNA device'

    def _av(self, action: str, _timeout: float = 8.0, **args) -> dict:
        return _soap(self.av, AVTRANSPORT, action, {'InstanceID': 0, **args}, timeout=_timeout)

    def _rc(self, action: str, **args) -> dict:
        if not self.rendering:
            raise CastError('This device does not support volume control')
        return _soap(self.rendering, RENDERING, action, {'InstanceID': 0, **args})

    def set_uri(self, url: str, title: str = '', mime: str | None = None, metadata: str | None = None, info: dict | None = None) -> None:
        mime = mime or _mime_for(url)
        meta = metadata if metadata is not None else _didl(title, url, mime, info=info)
        self._av('SetAVTransportURI', CurrentURI=url, CurrentURIMetaData=meta)

    def play_media(self, url: str, title: str = '', mime: str | None = None, metadata: str | None = None, seek_ms: int = 0, info: dict | None = None) -> None:
        self.set_uri(url, title=title, mime=mime, metadata=metadata, info=info)
        if seek_ms > 0:
            self.seek(seek_ms)
        for attempt in range(3):
            try:
                self._av('Play', Speed='1')
                return
            except CastError:
                if attempt == 2:
                    raise
                time.sleep(0.25 * (attempt + 1))

    def play(self) -> None:
        self._av('Play', Speed='1')

    def pause(self) -> None:
        self._av('Pause')

    def stop(self) -> None:
        self._av('Stop', _timeout=2.0)

    def next(self) -> None:
        self._av('Next')

    def previous(self) -> None:
        self._av('Previous')

    def seek(self, ms: int) -> None:
        self._av('Seek', Unit='REL_TIME', Target=_ms_to_hms(ms))

    def status(self) -> dict:
        info = self._av('GetTransportInfo')
        state = info.get('CurrentTransportState') or 'UNKNOWN'
        pos = self._av('GetPositionInfo')
        return {
            'state': state,
            'state_name': {
                'PLAYING': 'playing', 'PAUSED_PLAYBACK': 'paused', 'PAUSED': 'paused',
                'STOPPED': 'stopped', 'NO_MEDIA_PRESENT': 'stopped', 'TRANSITIONING': 'buffering',
            }.get(state, state.lower()),
            'position': _hms_to_ms(pos.get('RelTime', '')),
            'duration': _hms_to_ms(pos.get('TrackDuration', '')),
            'uri': pos.get('TrackURI', ''),
        }

    def get_volume(self) -> int:
        out = self._rc('GetVolume', Channel='Master')
        try:
            return max(0, min(100, int(out.get('CurrentVolume', '0'))))
        except (TypeError, ValueError):
            return 0

    def set_volume(self, volume: int) -> None:
        self._rc('SetVolume', Channel='Master', DesiredVolume=max(0, min(100, int(volume))))

    def set_mute(self, muted: bool) -> None:
        self._rc('SetMute', Channel='Master', DesiredMute='1' if muted else '0')


class _Httpd(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def _ffmpeg_exe() -> str:
    try:
        from src.core.config import paths
        path = os.path.join(paths.yt_dir, 'ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')
        if os.path.isfile(path):
            return path
    except ImportError:
        pass
    return shutil.which('ffmpeg') or ''


_jobs: weakref.WeakSet = weakref.WeakSet()


def cancel_jobs() -> None:
    for job in list(_jobs):
        job.cancel()


class _Job:
    def __init__(self, source: str, headers: dict, live: bool, start_ms: int = 0):
        from src.core.config import paths
        root = os.path.join(paths.cache_dir, 'cast')
        os.makedirs(root, exist_ok=True)
        self.folder = tempfile.mkdtemp(dir=root)
        _jobs.add(self)
        self.path = os.path.join(self.folder, 'live.ts' if live else 'remux.mp4')
        self.live = live
        self.proc = None
        self.cancelled = False
        self.lock = threading.Lock()
        self.started = threading.Event()
        self.done = threading.Event()
        threading.Thread(target=self._run, args=(source, headers, start_ms), daemon=True, name='pirachest-cast-ffmpeg').start()

    @property
    def ok(self) -> bool:
        return self.proc is not None and self.proc.returncode == 0

    def _run(self, source: str, headers: dict, start_ms: int) -> None:
        try:
            ffmpeg = _ffmpeg_exe()
            source_args = []
            if source.lower().startswith(('http://', 'https://')):
                source_args = ['-reconnect', '1', '-reconnect_streamed', '1', '-reconnect_delay_max', '5']
                if headers:
                    source_args += ['-headers', ''.join(f'{k}: {v}\r\n' for k, v in headers.items())]
            source_args += ['-i', source]
            probe = subprocess.run([ffmpeg, '-hide_banner', '-nostdin', *source_args], stdin=subprocess.DEVNULL,
                                   capture_output=True, timeout=30, creationflags=_NO_WINDOW)
            video = re.search(r'Video: (\w+)([^\n]*)', probe.stderr.decode('utf-8', 'replace'))
            copy = bool(video) and (video[1] == 'hevc' or video[1] == 'h264' and not re.search(r'p1[02]|422|444', video[2]))
            codec = ['-c:v', 'copy'] if copy else [
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22', '-pix_fmt', 'yuv420p',
                '-vf', 'scale=trunc(min(1920\\,iw)/2)*2:-2']
            if copy and video[1] == 'hevc' and not self.live:
                codec += ['-tag:v', 'hvc1']
            seek = ['-ss', f'{start_ms / 1000:.3f}'] if start_ms > 0 else []
            container = ['-f', 'mpegts'] if self.live else ['-movflags', '+faststart', '-f', 'mp4']
            cmd = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', *seek, *source_args,
                   '-map', '0:V:0?', '-map', '0:a:0?', '-sn', '-dn', *codec,
                   '-c:a', 'aac', '-b:a', '192k', '-ac', '2', *container, self.path]
            with self.lock:
                if self.cancelled:
                    return
                self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
            self.started.set()
            self.proc.wait()
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            self.started.set()
            self.done.set()
            if self.cancelled:
                shutil.rmtree(self.folder, ignore_errors=True)

    def cancel(self) -> None:
        with self.lock:
            self.cancelled = True
            if self.proc is not None and self.proc.poll() is None:
                self.proc.kill()
        self.done.wait(2)
        shutil.rmtree(self.folder, ignore_errors=True)


class CastServer:
    def __init__(self, host: str = '0.0.0.0', port: int = 0, advertise_ip: str | None = None, peer: str = ''):
        self._entries: dict[str, dict] = {}
        self._remote_cache: dict[tuple, str] = {}
        self._lock = threading.Lock()
        self.hits = 0
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def _entry(self):
                path = urllib.parse.urlsplit(self.path).path
                match = re.match(r'^/media/([A-Za-z0-9_-]+)(?:/.*)?$', path)
                if not match:
                    return None
                with server._lock:
                    return server._entries.get(match.group(1))

            def end_headers(self):
                self.send_header('contentFeatures.dlna.org', _features(self.path))
                super().end_headers()

            def do_HEAD(self):
                self._serve(head=True)

            def do_GET(self):
                self._serve(head=False)

            def _serve(self, head: bool):
                server.hits += 1
                entry = self._entry()
                if entry is None:
                    self.send_error(404)
                    return
                if entry['kind'] == 'remote':
                    self._proxy(entry, head)
                elif entry['kind'] == 'live':
                    self._live(entry['job'], head)
                elif entry['kind'] == 'remux':
                    entry['job'].done.wait()
                    if entry['job'].ok:
                        self._file({'path': entry['job'].path, 'mime': 'video/mp4'}, head)
                    else:
                        self.send_error(502)
                else:
                    self._file(entry, head)

            def _file(self, entry, head: bool):
                path = entry['path']
                try:
                    size = os.path.getsize(path)
                except OSError:
                    self.send_error(404)
                    return
                start, end, partial = 0, size - 1, False
                ranged = self.headers.get('Range', '')
                if ranged.startswith('bytes='):
                    spec = ranged[6:].split(',')[0].strip()
                    first, _, last = spec.partition('-')
                    try:
                        if first:
                            start = int(first)
                            end = int(last) if last else size - 1
                        elif last:
                            start = max(0, size - int(last))
                        else:
                            start = 0
                    except ValueError:
                        self.send_error(416)
                        return
                    if start >= size or end < start:
                        self.send_response(416)
                        self.send_header('Content-Range', f'bytes */{size}')
                        self.send_header('Content-Length', '0')
                        self.end_headers()
                        return
                    end = min(end, size - 1)
                    partial = True
                length = max(0, end - start + 1)
                self.send_response(206 if partial else 200)
                self.send_header('Content-Type', entry.get('mime') or _mime_for(path))
                self.send_header('Accept-Ranges', 'bytes')
                self.send_header('Content-Length', str(length))
                if partial:
                    self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
                self.send_header('transferMode.dlna.org', 'Streaming')
                self.send_header('Connection', 'close')
                self.end_headers()
                if head:
                    return
                try:
                    with open(path, 'rb') as fh:
                        fh.seek(start)
                        left = length
                        while left > 0:
                            chunk = fh.read(min(65536, left))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            left -= len(chunk)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def _live(self, job, head: bool):
                job.started.wait(40)
                while not head and not job.done.is_set() and not (os.path.isfile(job.path) and os.path.getsize(job.path)):
                    time.sleep(0.1)
                if job.proc is None or job.cancelled or job.done.is_set() and not job.ok:
                    self.send_error(502)
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'video/mpeg')
                self.send_header('transferMode.dlna.org', 'Streaming')
                self.send_header('Connection', 'close')
                self.end_headers()
                if head:
                    return
                try:
                    with open(job.path, 'rb') as fh:
                        while not job.cancelled:
                            finished = job.done.is_set()
                            chunk = fh.read(65536)
                            if chunk:
                                self.wfile.write(chunk)
                            elif finished:
                                break
                            else:
                                time.sleep(0.1)
                except OSError:
                    pass

            def _proxy(self, entry, head: bool):
                url = entry['url']
                headers = {'User-Agent': _UA, **dict(entry.get('headers') or {})}
                ranged = self.headers.get('Range')
                playlist_hint = _is_playlist(url, entry.get('mime'))
                if ranged and not playlist_hint:
                    headers['Range'] = ranged
                req = urllib.request.Request(url, headers=headers)
                try:
                    resp = urllib.request.urlopen(req, timeout=20)
                except urllib.error.HTTPError as exc:
                    if exc.code == 416:
                        self.send_response(416)
                        self.send_header('Content-Range', exc.headers.get('Content-Range', 'bytes */*'))
                        self.send_header('Content-Length', '0')
                        self.end_headers()
                        return
                    self.send_error(502)
                    return
                except Exception:
                    self.send_error(502)
                    return
                with resp:
                    status = getattr(resp, 'status', 200) or 200
                    ctype = resp.headers.get('Content-Type') or ''
                    low = ctype.lower()
                    generic = (not low or low.startswith((
                        'application/octet-stream', 'binary/octet-stream', 'text/plain',
                        'application/x-download', 'application/force-download',
                    )))
                    path_ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1].lower()
                    if generic and entry.get('mime'):
                        ctype = entry['mime']
                    elif not ctype:
                        ctype = entry.get('mime') or _mime_for(url)
                    playlist = playlist_hint or _is_playlist(url, ctype)
                    sniff = not playlist and not ranged and (generic or not path_ext)
                    prefix = b''
                    if sniff:
                        try:
                            prefix = resp.read(32)
                        except Exception:
                            prefix = b''
                        if prefix.lstrip(b'\xef\xbb\xbf \t\r\n').startswith(b'#EXTM3U'):
                            playlist = True
                    if playlist:
                        try:
                            raw = prefix + resp.read(4 << 20)
                        except Exception:
                            self.send_error(502)
                            return
                        text = _single_variant(raw.decode('utf-8', 'replace'))
                        body = server._rewrite_playlist(text, resp.geturl() or url, entry.get('headers') or {}, entry.get('mime'))
                        data = body.encode('utf-8')
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/vnd.apple.mpegurl')
                        self.send_header('Content-Length', str(len(data)))
                        self.send_header('Cache-Control', 'no-cache')
                        self.send_header('transferMode.dlna.org', 'Streaming')
                        self.send_header('Connection', 'close')
                        self.end_headers()
                        if not head:
                            try:
                                self.wfile.write(data)
                            except (BrokenPipeError, ConnectionResetError, OSError):
                                pass
                        return
                    if entry.get('segment'):
                        ext_mime = _SEGMENT_MIMES.get(path_ext)
                        if ext_mime:
                            ctype = ext_mime
                        elif low.startswith('image/') or low in ('application/octet-stream', 'binary/octet-stream'):
                            ctype = 'video/mp2t'
                    self.send_response(status)
                    self.send_header('Content-Type', ctype)
                    length = resp.headers.get('Content-Length')
                    if length:
                        self.send_header('Content-Length', length)
                    for key in ('Content-Range', 'Accept-Ranges'):
                        value = resp.headers.get(key)
                        if value:
                            self.send_header(key, value)
                    self.send_header('transferMode.dlna.org', 'Streaming')
                    self.send_header('Connection', 'close')
                    self.end_headers()
                    if head:
                        return
                    try:
                        if prefix:
                            self.wfile.write(prefix)
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass

        self._httpd = _Httpd((host, port), Handler)
        self.port = self._httpd.server_address[1]
        self.host = advertise_ip or _local_ip(peer)
        self._thread = threading.Thread(target=self._httpd.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True, name='pirachest-cast-server')
        self._thread.start()

    @staticmethod
    def _needs_remux(url: str, mime: str) -> bool:
        ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1].lower()
        playlist = _is_playlist(url, mime)
        if not (playlist or mime.lower().startswith('video/')) or not _ffmpeg_exe():
            return False
        return playlist or ext not in ('.mp4', '.m4v')

    def _add_job(self, source: str, headers: dict, live: bool, start_ms: int = 0) -> str:
        token = secrets.token_urlsafe(18)
        job = _Job(source, headers, live, start_ms)
        name = os.path.basename(job.path)
        with self._lock:
            self._entries[token] = {'kind': 'live' if live else 'remux', 'job': job, 'name': name}
        return f'http://{self.host}:{self.port}/media/{token}/{name}'

    def add_file(self, path: str, mime: str | None = None, title: str = '') -> str:
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            raise CastError('The file to cast no longer exists')
        real_mime = mime or _mime_for(path)
        if self._needs_remux(urllib.request.pathname2url(path), real_mime):
            return self._add_job(path, {}, False)
        token = secrets.token_urlsafe(18)
        name = urllib.parse.quote(os.path.basename(path) or 'media')
        with self._lock:
            self._entries[token] = {'kind': 'file', 'path': path, 'mime': real_mime, 'title': title}
        return f'http://{self.host}:{self.port}/media/{token}/{name}'

    def _remote_url(self, url: str, headers: dict | None = None, mime: str | None = None, title: str = '', ext: str = '', segment: bool = False) -> str:
        headers = dict(headers or {})
        key = (url, tuple(sorted(headers.items())), mime or '', segment)
        with self._lock:
            token = self._remote_cache.get(key)
            if token and token in self._entries:
                return f'http://{self.host}:{self.port}/media/{token}/{self._entries[token]["name"]}'
            token = secrets.token_urlsafe(18)
            clean = urllib.parse.urlsplit(url).path
            base_ext = os.path.splitext(clean)[1].lower()
            if not base_ext or len(base_ext) > 6 or not re.fullmatch(r'\.[a-z0-9]+', base_ext):
                mime_key = (mime or '').lower().split(';')[0].strip()
                base_ext = _EXT_FOR_MIME.get(mime_key) or ('.m3u8' if _is_playlist(url, mime) else (ext or '.ts'))
            name = ('stream' if not segment else 'seg') + base_ext
            entry_mime = mime or (_mime_for(url) if not segment else None)
            self._entries[token] = {'kind': 'remote', 'url': url, 'headers': headers, 'mime': entry_mime, 'title': title, 'name': name, 'segment': segment}
            self._remote_cache[key] = token
        return f'http://{self.host}:{self.port}/media/{token}/{name}'

    def add_remote(self, url: str, headers: dict | None = None, mime: str | None = None, title: str = '', ext: str = '', start_ms: int = 0) -> str:
        real_mime = mime or _mime_for(url)
        if self._needs_remux(url, real_mime):
            return self._add_job(url, dict(headers or {}), True, start_ms)
        return self._remote_url(url, headers, real_mime, title, ext)

    def _rewrite_playlist(self, text: str, base_url: str, headers: dict, mime: str | None) -> str:
        out = []
        variant_next = False
        for line in text.splitlines():
            s = line.strip()
            if not s:
                out.append(line)
                continue
            if s.startswith('#'):
                upper = s.upper()
                if upper.startswith('#EXT-X-MEDIA:') and 'TYPE=SUBTITLES' in upper:
                    continue
                if upper.startswith('#EXT-X-STREAM-INF:'):
                    s = re.sub(r',?SUBTITLES="[^"]*"', '', s)
                    variant_next = True
                match = re.search(r'URI="([^"]+)"', s)
                if match:
                    u = urllib.parse.urljoin(base_url, match.group(1))
                    tag = upper.split(':', 1)[0]
                    if tag in ('#EXT-X-KEY', '#EXT-X-SESSION-KEY'):
                        child = self._remote_url(u, headers, 'application/octet-stream', segment=False)
                    else:
                        pl = _is_playlist(u, '') or tag in (
                            '#EXT-X-MEDIA', '#EXT-X-I-FRAME-STREAM-INF', '#EXT-X-RENDITION-REPORT',
                        )
                        child = self._remote_url(u, headers, 'application/vnd.apple.mpegurl' if pl else None, segment=not pl)
                    s = s[:match.start(1)] + child + s[match.end(1):]
                out.append(s)
                continue
            u = urllib.parse.urljoin(base_url, s)
            pl = variant_next or _is_playlist(u, '')
            variant_next = False
            out.append(self._remote_url(u, headers, 'application/vnd.apple.mpegurl' if pl else None, segment=not pl))
        return '\n'.join(out) + '\n'

    def remove(self, url: str) -> None:
        match = re.search(r'/media/([A-Za-z0-9_-]+)', urllib.parse.urlsplit(url).path if '://' in url else url)
        if not match:
            return
        with self._lock:
            entry = self._entries.pop(match.group(1), None)
            self._remote_cache = {k: v for k, v in self._remote_cache.items() if v != match.group(1)}
        if entry and 'job' in entry:
            entry['job'].cancel()

    def clear(self) -> None:
        with self._lock:
            entries = list(self._entries.values())
            self._entries.clear()
            self._remote_cache.clear()
        for entry in entries:
            if 'job' in entry:
                entry['job'].cancel()

    def close(self) -> None:
        try:
            self._httpd.shutdown()
        except Exception:
            pass
        try:
            self._httpd.server_close()
        except Exception:
            pass
        self.clear()


_NO_WINDOW = 0x08000000 if sys.platform == 'win32' else 0
_MAC_PANE = 'x-apple.systempreferences:com.apple.preference.security?Privacy_LocalNetwork'


def _run(cmd: list[str], timeout: float = 5.0):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None


def _win_rule() -> str:
    return 'PiraChest Cast ' + hashlib.sha1(sys.executable.lower().encode()).hexdigest()[:8]


def _win_rule_missing() -> bool:
    r = _run(['netsh', 'advfirewall', 'firewall', 'show', 'rule', f'name={_win_rule()}', 'dir=in'])
    return r is not None and r.returncode != 0


def _linux_firewall() -> str:
    if shutil.which('firewall-cmd'):
        r = _run(['firewall-cmd', '--state'])
        if r and r.stdout.strip() == 'running':
            return 'firewalld'
    if shutil.which('ufw'):
        try:
            with open('/etc/ufw/ufw.conf', encoding='utf-8') as fh:
                if re.search(r'^ENABLED=yes', fh.read(), re.M):
                    return 'ufw'
        except OSError:
            pass
    return ''


def _lan_subnet() -> str:
    ip = next((i for i in _local_ipv4s() if ipaddress.ip_address(i).is_private), _local_ip())
    return str(ipaddress.ip_network(ip + '/24', strict=False))


def diagnose(symptom: str) -> dict | None:
    if sys.platform == 'win32':
        if _win_rule_missing():
            exe = os.path.basename(sys.executable)
            return {'code': 'win_firewall', 'fixable': True,
                    'text': f'Windows Firewall is probably blocking {exe}. Allow it so devices can answer the search and fetch the media.'}
    elif sys.platform == 'darwin':
        if symptom == 'no_devices' and discovery_errors & {errno.EHOSTUNREACH, errno.EPERM, errno.EACCES}:
            return {'code': 'mac_local_network', 'fixable': True,
                    'text': 'macOS is blocking this app from reaching devices on your network. Allow it under Privacy & Security > Local Network, then search again.'}
    else:
        kind = _linux_firewall()
        if kind:
            return {'code': 'linux_firewall', 'fixable': True,
                    'text': f'Your firewall ({kind}) is probably blocking devices on your network from answering or fetching the media.'}
    if symptom == 'no_fetch':
        return {'code': 'no_fetch', 'fixable': False,
                'text': 'The device accepted the command but never requested the media. A firewall or security app on this computer is probably blocking incoming connections.'}
    return {'code': 'receiver', 'fixable': False,
            'text': 'Nothing answered. Phone apps such as BubbleUPnP or YAACC only appear when their receiver / local renderer option is on, and both devices must share the same Wi-Fi (not a guest network).'}


def _win_admin(lines: list[str]) -> bool:
    fd, path = tempfile.mkstemp(suffix='.cmd')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\r\n') as fh:
            fh.write('@echo off\nchcp 65001 >nul\n' + '\n'.join(lines) + '\n')
        quoted = path.replace("'", "''")
        ps = f"Start-Process -FilePath '{quoted}' -Verb RunAs -Wait -WindowStyle Hidden"
        r = _run(['powershell', '-NoProfile', '-NonInteractive', '-Command', ps], timeout=180)
        return bool(r and r.returncode == 0)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def fix(code: str) -> bool:
    if code == 'win_firewall' and sys.platform == 'win32':
        exe = sys.executable
      
        ok = _win_admin([
            f'netsh advfirewall firewall delete rule name=all dir=in program="{exe}"',
            f'netsh advfirewall firewall add rule name="{_win_rule()}" dir=in action=allow program="{exe}" profile=any enable=yes',
        ])
        return ok and not _win_rule_missing()
    if code == 'linux_firewall' and shutil.which('pkexec'):
        net = _lan_subnet()
        kind = _linux_firewall()
        cmd = {
            'ufw': f'ufw allow from {net}',
            'firewalld': f'firewall-cmd --permanent --zone=trusted --add-source={net} && firewall-cmd --reload',
        }.get(kind)
        r = _run(['pkexec', 'sh', '-c', cmd], timeout=180) if cmd else None
        return bool(r and r.returncode == 0)
    if code == 'mac_local_network' and sys.platform == 'darwin':
        return _run(['open', _MAC_PANE]) is not None
    return False


if __name__ == '__main__':
    xml = (
        '<root xmlns="urn:schemas-upnp-org:device-1-0"><device><friendlyName>T</friendlyName>'
        f'<UDN>uuid:1</UDN><serviceList><service><serviceType>{AVTRANSPORT}</serviceType>'
        '<controlURL>/ctl</controlURL></service></serviceList></device></root>'
    )
    dev = parse_device_description(xml, 'http://192.168.1.5:80/d.xml')
    assert dev and dev['name'] == 'T' and dev['avtransport'] == 'http://192.168.1.5:80/ctl'
    srv = CastServer(host='127.0.0.1', advertise_ip='127.0.0.1')
    try:
        urllib.request.install_opener(urllib.request.build_opener(
            urllib.request.ProxyHandler({'http': 'http://127.0.0.1:9'})))
        assert _http_get(srv.add_file(__file__), timeout=3).startswith(b'from __future__') and srv.hits == 1
    finally:
        srv.close()
        urllib.request.install_opener(urllib.request.build_opener())
    meta = _didl('T', 'http://x/a.mp3', 'audio/mpeg', info={'artist': 'A & B', 'album': 'Al', 'art': 'http://x/c.jpg', 'duration': 205})
    node = ET.fromstring(meta)
    assert 'albumArtURI' in meta and 'duration="00:03:25"' in meta and node is not None
    issue = diagnose('no_devices')
    assert issue is None or issue['code']
    print('interfaces:', _local_ipv4s(), 'diagnosis:', issue and issue['code'])
    for d in discover_devices(4.0):
        print(d['name'], d['host'], d['avtransport'])
    print('done')
