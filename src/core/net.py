from __future__ import annotations

import base64
import hashlib
import http.client
import importlib.util
import io
import ipaddress
import json
import os
import platform
import random
import re
import socket
import ssl
import struct
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
import weakref
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

_lock = threading.Lock()
_context: ssl.SSLContext | None = None
_clients: weakref.WeakSet = weakref.WeakSet()


class NetworkBlocked(RuntimeError):
    pass

def _tr(key: str, **kw) -> str:
    from src.core.translations import tr
    return tr(key, **kw)



def _prefs():
    from src.core.downloader import NET
    return NET


def guard() -> None:
    message = _prefs().leak_guard()
    if message:
        raise NetworkBlocked(message)


def proxy_url() -> str:
    net = _prefs()
    return net.proxy_url() if net.has_proxy else ''


def _loopback_proxy() -> bool:
    return _prefs().proxy_host.strip().lower() in ('127.0.0.1', 'localhost', '::1')


def source_ip() -> str:
    net = _prefs()
    if net.has_proxy and _loopback_proxy():
        return ''
    return net.bind_ip()


_block_ipv6 = True
_getaddrinfo = socket.getaddrinfo
_DOH = {
    'cloudflare': ('https://1.1.1.1/dns-query', 'https://[2606:4700:4700::1111]/dns-query'),
    'google': ('https://8.8.8.8/resolve', 'https://[2001:4860:4860::8888]/resolve'),
    'quad9': ('https://9.9.9.9:5053/dns-query', 'https://[2620:fe::fe]:5053/dns-query'),
}
_dns_cache: dict[tuple[str, str, int], tuple[float, list[str]]] = {}
_dns_local = threading.local()


def _ip_version(value: str) -> int:
    try:
        return ipaddress.ip_address(value).version
    except ValueError:
        return 0


def _is_ip(host: str) -> bool:
    return bool(_ip_version(host))


_doh_session = None
_doh_lock = threading.Lock()


def _doh_client():
    global _doh_session
    session = _doh_session
    if session is None:
        with _doh_lock:
            if _doh_session is None:
                _doh_session = guarded_requests(2)
            session = _doh_session
    return session


def _doh_lookup(urls: tuple, host: str, version: int) -> list[str]:
    last: Exception | None = None
    for index, url in enumerate(urls):
        if index and _block_ipv6:
            break
        try:
            response = _doh_client().get(url, params={'name': host, 'type': 'AAAA' if version == 6 else 'A'},
                                         headers={'accept': 'application/dns-json'}, timeout=5)
            response.raise_for_status()
            return [a['data'] for a in response.json().get('Answer', [])
                    if _ip_version(a.get('data', '')) == version]
        except Exception as exc:
            last = exc
    raise last or OSError('no DoH endpoint')


def _udp_lookup(server: str, host: str, version: int) -> list[str]:
    qid = random.randrange(65536)
    query = struct.pack('>HHHHHH', qid, 0x0100, 1, 0, 0, 0)
    query += b''.join(bytes([len(p)]) + p.encode('idna') for p in host.rstrip('.').split('.')) + b'\x00'
    query += struct.pack('>HH', 28 if version == 6 else 1, 1)
    family = socket.AF_INET6 if _ip_version(server) == 6 else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        source = source_ip()
        if source and (_ip_version(source) == 6) == (family == socket.AF_INET6):
            sock.bind((source, 0))
        sock.connect((server, 53))
        sock.send(query)
        data = sock.recv(2048)
    if len(data) < 12 or struct.unpack('>H', data[:2])[0] != qid:
        raise OSError('DNS reply does not match the query')
    if data[3] & 0x0F:
        raise OSError(f'DNS error code {data[3] & 0x0F}')
    answers, pos = struct.unpack('>H', data[6:8])[0], 12
    while data[pos]:
        pos += data[pos] + 1
    pos += 5
    ips = []
    for _ in range(answers):
        while data[pos] and not data[pos] & 0xC0:
            pos += data[pos] + 1
        pos += 2 if data[pos] & 0xC0 else 1
        rtype, _cls, _ttl, length = struct.unpack('>HHIH', data[pos:pos + 10])
        pos += 10
        if version == 4 and rtype == 1 and length == 4:
            ips.append(socket.inet_ntop(socket.AF_INET, data[pos:pos + 4]))
        elif version == 6 and rtype == 28 and length == 16:
            ips.append(socket.inet_ntop(socket.AF_INET6, data[pos:pos + 16]))
        pos += length
    return ips


def _lookup(choice: str, host: str, version: int) -> list[str]:
    key = (choice, host, version)
    now = time.monotonic()
    hit = _dns_cache.get(key)
    if hit and hit[0] > now:
        return hit[1]
    try:
        if choice in _DOH:
            ips = _doh_lookup(_DOH[choice], host, version)
        elif _is_ip(choice):
            ips = _udp_lookup(choice, host, version)
        else:
            return []
    except Exception:
        ips = []
    _dns_cache[key] = (now + (300 if ips else 30), ips)
    return ips


def _custom_resolve(host, family) -> list[str] | None:
    if not isinstance(host, str) or not host or _is_ip(host) or host.lower() == 'localhost':
        return None
    prefs = _prefs()
    choices = [c for c in ((prefs.dns or '').strip().lower(), (prefs.dns2 or '').strip().lower())
               if c and c != 'system']
    if not choices or proxy_url() or getattr(_dns_local, 'busy', False):
        return None
    want_v6 = not _block_ipv6 and family in (0, socket.AF_UNSPEC, socket.AF_INET6)
    want_v4 = family in (0, socket.AF_UNSPEC, socket.AF_INET)
    _dns_local.busy = True
    try:
        ips = []
        for choice in choices:
            ips = (_lookup(choice, host, 4) if want_v4 else []) + (_lookup(choice, host, 6) if want_v6 else [])
            if ips:
                break
    finally:
        _dns_local.busy = False
    return ips or None


def _port_number(port) -> int:
    text = str(port or '')
    if text.isdigit():
        return int(text)
    try:
        return socket.getservbyname(text) if text else 0
    except OSError:
        return 0


def _ipv4_only(host, port, family=0, type=0, proto=0, flags=0):
    ips = _custom_resolve(host, family)
    if ips:
        kind = type or socket.SOCK_STREAM
        number = _port_number(port)
        entries = []
        for ip in ips:
            v6 = ':' in ip
            entries.append((socket.AF_INET6 if v6 else socket.AF_INET, kind,
                            17 if kind == socket.SOCK_DGRAM else 6, '',
                            (ip, number, 0, 0) if v6 else (ip, number)))
        return entries
    results = _getaddrinfo(host, port, family, type, proto, flags)
    if not _block_ipv6:
        return results
    if family in (0, socket.AF_UNSPEC, socket.AF_INET6):
        ipv4 = [entry for entry in results if entry[0] == socket.AF_INET]
        if ipv4:
            return ipv4
    return results


def apply_network_policy() -> None:
    global _block_ipv6
    from src.core.downloader import reset_proxy_login
    reset_proxy_login()
    _block_ipv6 = bool(_prefs().block_ipv6)
    _dns_cache.clear()
    if socket.getaddrinfo is not _ipv4_only:
        socket.getaddrinfo = _ipv4_only
    if 'requests' in sys.modules:
        ensure_requests_guard()
    install_urllib_guard()
    reset_clients()
    try:
        common = sys.modules.get('src.core.books.books.common')
        if common is not None and hasattr(common, 'reset_session'):
            common.reset_session()
    except Exception:
        pass


def _transport_options(verify, extra):
    proxy = proxy_url()
    if proxy and not proxy.startswith(('http://', 'https://')) and importlib.util.find_spec('socksio') is None:
        raise NetworkBlocked(_tr('net.err.socks_missing'))
    source = source_ip()
    if not proxy and not source and not extra:
        return None
    options = {'proxy': proxy or None, 'local_address': source or None}
    if verify is not None:
        options['verify'] = verify
    options.update(extra)
    return options


def httpx_transport(verify=None, **extra):
    import httpx

    options = _transport_options(verify, extra)
    return None if options is None else httpx.HTTPTransport(**options)


def async_httpx_transport(verify=None, **extra):
    import httpx

    options = _transport_options(verify, extra)
    return None if options is None else httpx.AsyncHTTPTransport(**options)


def reset_clients() -> None:
    for client in list(_clients):
        try:
            client.close()
        except Exception:
            pass
    global _shared_http, _doh_session
    _shared_http = None
    session, _doh_session = _doh_session, None
    if session is not None:
        try:
            session.close()
        except Exception:
            pass


_shared_http = None
_shared_http_lock = threading.Lock()


def http_client(timeout: float = 20.0):
    global _shared_http
    client = _shared_http
    if client is not None:
        return client
    import httpx

    with _shared_http_lock:
        if _shared_http is None:
            _shared_http = LazyHttpClient(
                follow_redirects=True, trust_env=False,
                timeout=httpx.Timeout(timeout, connect=8.0),
                limits=httpx.Limits(max_connections=32, max_keepalive_connections=16,
                                    keepalive_expiry=30),
            )
        return _shared_http


def _requests_adapter(connections: int = 4):
    import requests.adapters

    class _BoundAdapter(requests.adapters.HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            source = source_ip()
            if source:
                kwargs['source_address'] = (source, 0)
            super().init_poolmanager(*args, **kwargs)

        def proxy_manager_for(self, proxy, **kwargs):
            source = source_ip()
            if source:
                kwargs['source_address'] = (source, 0)
            return super().proxy_manager_for(proxy, **kwargs)

    return _BoundAdapter(pool_connections=8, pool_maxsize=max(1, connections))


def guarded_requests(connections: int = 4):
    ensure_requests_guard()
    import requests

    guard()
    session = requests.Session()
    adapter = _requests_adapter(connections)
    session.mount('http://', adapter)
    session.mount('https://', adapter)
    session.trust_env = False
    if url := proxy_url():
        session.proxies = {'http': url, 'https': url}
    return session


_requests_guard_ready = False


def ensure_requests_guard() -> None:
    global _requests_guard_ready
    if _requests_guard_ready:
        return
    _install_requests_guard()
    _requests_guard_ready = True


def _install_requests_guard() -> None:
    import requests

    original = requests.Session.request
    if getattr(original, '_pira_guard', False):
        return

    def request(self, method, url, **kwargs):
        guard()
        url_proxy = proxy_url()
        if 'proxies' not in kwargs:
            current = (self.proxies or {}).get('https') or (self.proxies or {}).get('http') or ''
            if current != url_proxy:
                kwargs['proxies'] = {'http': url_proxy or None, 'https': url_proxy or None}
        source = source_ip()
        if source:
            for adapter in self.adapters.values():
                options = getattr(getattr(adapter, 'poolmanager', None), 'connection_pool_kw', None)
                if isinstance(options, dict):
                    options['source_address'] = (source, 0)
        return original(self, method, url, **kwargs)

    request._pira_guard = True
    requests.Session.request = request


def shared_ssl_context() -> ssl.SSLContext:
    global _context
    ctx = _context
    if ctx is not None:
        return ctx
    with _lock:
        if _context is None:
            if os.name == 'nt' and not os.environ.get('SSL_CERT_FILE'):
                # Windows' system trust store is ready almost instantly, while
                # parsing certifi's PEM bundle costs ~150 ms on every launch.
                try:
                    _context = ssl.create_default_context()
                except Exception:
                    _context = None
            if _context is None:
                cafile = os.environ.get('SSL_CERT_FILE')
                if not cafile:
                    try:
                        import certifi

                        cafile = certifi.where()
                    except ImportError:
                        cafile = None
                _context = ssl.create_default_context(cafile=cafile)
        return _context


class LazyHttpClient:

    __slots__ = ('_kwargs', '_transport_factory', '_client', '_lock', '__weakref__')

    def __init__(self, *, transport_factory=None, **kwargs):
        self._kwargs = kwargs
        self._transport_factory = transport_factory
        self._client = None
        self._lock = threading.Lock()
        _clients.add(self)

    def _get(self):
        client = self._client
        if client is not None:
            return client
        with self._lock:
            client = self._client
            if client is None:
                import httpx

                guard()
                kwargs = dict(self._kwargs)
                if self._transport_factory is not None:
                    kwargs['transport'] = self._transport_factory()
                else:
                    if 'verify' not in kwargs:
                        kwargs['verify'] = shared_ssl_context()
                    transport = httpx_transport(verify=kwargs.get('verify'))
                    if transport is not None:
                        kwargs['transport'] = transport
                        kwargs['trust_env'] = False
                client = httpx.Client(**kwargs)
                self._client = client
        return client

    def close(self) -> None:
        client = self._client
        if client is not None:
            self._client = None
            client.close()

    def __getattr__(self, name):
        return getattr(self._get(), name)


class _GuardHandler(urllib.request.BaseHandler):
    handler_order = 100

    def http_request(self, req):
        guard()
        return req

    https_request = http_request


class _BoundHTTPConnection(http.client.HTTPConnection):
    def connect(self):
        source = source_ip()
        if source:
            self.source_address = (source, 0)
        super().connect()


class _BoundHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        source = source_ip()
        if source:
            self.source_address = (source, 0)
        super().connect()


class _BoundHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_BoundHTTPConnection, req)


class _BoundHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_BoundHTTPSConnection, req, context=self._context)


class _BlockedHandler(urllib.request.BaseHandler):
    handler_order = 100

    def default_open(self, req):
        raise NetworkBlocked(_tr('net.err.proxy_unusable'))


def _socks_handler(url: str):
    try:
        import socks
        import sockshandler
    except ImportError:
        return _BlockedHandler()
    parts = urlsplit(url)
    if not parts.hostname:
        return _BlockedHandler()
    return sockshandler.SocksiPyHandler(
        socks.SOCKS5, parts.hostname, parts.port or 1080, rdns=True,
        username=unquote(parts.username) if parts.username else None,
        password=unquote(parts.password) if parts.password else None)


def install_urllib_guard() -> None:
    proxy = proxy_url()
    handlers = [_GuardHandler()]
    if proxy.startswith(('http://', 'https://')):
        handlers.append(urllib.request.ProxyHandler({'http': proxy, 'https': proxy}))
    elif proxy.startswith('socks'):
        handlers.append(_socks_handler(proxy))
    else:
        handlers.append(urllib.request.ProxyHandler({}))
    handlers.extend((_BoundHTTPHandler(), _BoundHTTPSHandler(context=shared_ssl_context())))
    urllib.request.install_opener(urllib.request.build_opener(*handlers))


_install_lock = threading.Lock()
PACKAGE = '@vyla-entertainment/sdk'
REGISTRY = 'https://registry.npmjs.org/'
MIN_AGE_DAYS = 3
MAX_SDK_BYTES = 8 << 20
MAX_SDK_UNPACKED = 32 << 20

NPM_KEYS = {
    'SHA256:DhQ8wR5APBvFHLF/+Tc+AYvPOdTpcIDqOhxsBHRwC7U':
        'MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEY6Ya7W++7aUPzvMTrezH6Ycx3c+HOKYCcNGybJZSCJq/'
        'fd7Qa8uuAKtdIkUQtQiEKERhAmE5lMMJhP8OkDOa2g==',
}

NODE_VERSION = 'v24.24.0'
NODE_BUILDS = {
    ('win32', 'x64'): ('win-x64.zip', '97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc'),
    ('win32', 'arm64'): ('win-arm64.zip', 'e182bd1026a6811c5ef22d8380dcc0bbb78006f752ee911f830f9b418e0da22f'),
    ('darwin', 'x64'): ('darwin-x64.tar.gz', '584e8ea7a28ae61bd74d550c23883026b6febf7c0def35588a0ff62128875272'),
    ('darwin', 'arm64'): ('darwin-arm64.tar.gz', 'a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14'),
    ('linux', 'x64'): ('linux-x64.tar.gz', 'dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937'),
    ('linux', 'arm64'): ('linux-arm64.tar.gz', 'b6f6681e3560e4d61ffbcd6686e25640624276f4b6b28015647bbeee0fb9a5a8'),
}


class InstallError(RuntimeError):
    pass


def _download(client, url: str, limit: int) -> bytes:
    data = bytearray()
    with client.stream('GET', url) as r:
        r.raise_for_status()
        for chunk in r.iter_bytes(1 << 16):
            data += chunk
            if len(data) > limit:
                raise InstallError(_tr('net.err.too_large', url=url))
    return bytes(data)


def _version(text: str) -> tuple[int, ...] | None:
    return tuple(map(int, text.split('.'))) if re.fullmatch(r'\d+\.\d+\.\d+', text) else None


def pick_version(meta: dict) -> str:
    cutoff = datetime.now(timezone.utc) - timedelta(days=MIN_AGE_DAYS)
    latest = _version(meta['dist-tags']['latest'])
    good = []
    for name, info in meta['versions'].items():
        parsed = _version(name)
        published = meta['time'].get(name)
        if not parsed or not published or info.get('deprecated') or (latest and parsed > latest):
            continue
        if datetime.fromisoformat(published.replace('Z', '+00:00')) <= cutoff:
            good.append((parsed, name))
    if not good:
        raise InstallError(_tr('net.err.too_old'))
    return max(good)[1]


def verify_signature(name: str, version: str, dist: dict) -> None:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    message = f'{name}@{version}:{dist['integrity']}'.encode()
    for sig in dist.get('signatures', []):
        key = NPM_KEYS.get(sig.get('keyid'))
        if key:
            public = serialization.load_der_public_key(base64.b64decode(key))
            public.verify(base64.b64decode(sig['sig']), message, ec.ECDSA(hashes.SHA256()))
            return
    raise InstallError(_tr('net.err.no_sig'))


def _extract_sdk(blob: bytes, dest: Path) -> None:
    total = 0
    with tarfile.open(fileobj=io.BytesIO(blob), mode='r:gz') as tar:
        for member in tar:
            if member.isdir():
                continue
            parts = PurePosixPath(member.name).parts
            if (not member.isfile() or len(parts) < 2 or parts[0] != 'package'
                    or any(p == '..' or '\\' in p or ':' in p for p in parts)):
                raise InstallError(_tr('net.err.unsafe_entry', name=repr(member.name)))
            total += member.size
            if total > MAX_SDK_UNPACKED:
                raise InstallError(_tr('net.err.unpack_large'))
            target = dest.joinpath(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(member).read())


def installed_version(sdk_dir: Path) -> str:
    try:
        return json.loads((sdk_dir / 'package.json').read_text('utf-8'))['version']
    except (OSError, ValueError, KeyError):
        return ''


def _client():
    return LazyHttpClient(follow_redirects=False, trust_env=False, timeout=30)


def _latest(client) -> tuple[str, dict]:
    meta = json.loads(_download(client, REGISTRY + PACKAGE.replace('/', '%2F'), 8 << 20))
    version = pick_version(meta)
    return version, meta['versions'][version]


def check_vyla(root) -> str:
    with closing(_client()) as client:
        version, _release = _latest(client)
    current = installed_version(Path(root) / 'vyla-sdk')
    newer = not current or _version(version) > (_version(current) or ())
    return version if newer else ''


def install_vyla(root) -> str:
    with _install_lock:
        target = Path(root) / 'vyla-sdk'
        current = installed_version(target)
        with closing(_client()) as client:
            version, release = _latest(client)
            if current and _version(version) <= (_version(current) or ()):
                ensure_node(root)
                return current
            if release.get('dependencies') or release.get('optionalDependencies'):
                raise InstallError(_tr('net.err.sdk_deps'))
            dist = release['dist']
            verify_signature(PACKAGE, version, dist)
            if not dist['tarball'].startswith(REGISTRY):
                raise InstallError(_tr('net.err.not_registry'))
            blob = _download(client, dist['tarball'], MAX_SDK_BYTES)
        if 'sha512-' + base64.b64encode(hashlib.sha512(blob).digest()).decode() != dist['integrity']:
            raise InstallError(_tr('net.err.sdk_hash'))
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            staged, old = Path(tmp) / 'new', Path(tmp) / 'old'
            _extract_sdk(blob, staged)
            if target.exists():
                os.replace(target, old)
            try:
                os.replace(staged, target)
            except OSError:
                if old.exists():
                    os.replace(old, target)
                raise
        ensure_node(root)
        return version


def ensure_node(root: Path) -> Path:
    arch = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'
    build = NODE_BUILDS.get((sys.platform, arch))
    if not build:
        raise InstallError(_tr('net.err.no_node', platform=sys.platform, arch=arch))
    suffix, sha256 = build
    exe = 'node.exe' if sys.platform == 'win32' else 'node'
    target = Path(root) / f'node-{NODE_VERSION}' / exe
    if target.is_file():
        return target
    with closing(_client()) as client:
        blob = _download(client, f'https://nodejs.org/dist/{NODE_VERSION}/node-{NODE_VERSION}-{suffix}', 120 << 20)
    if hashlib.sha256(blob).hexdigest() != sha256:
        raise InstallError(_tr('net.err.node_hash'))
    folder = f'node-{NODE_VERSION}-{suffix.removesuffix('.zip').removesuffix('.tar.gz')}'
    if suffix.endswith('.zip'):
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            data = archive.read(f'{folder}/node.exe')
    else:
        with tarfile.open(fileobj=io.BytesIO(blob), mode='r:gz') as archive:
            data = archive.extractfile(f'{folder}/bin/node').read()
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix('.part')
    partial.write_bytes(data)
    partial.chmod(0o755)
    os.replace(partial, target)
    return target


def node_command(node: Path, bridge: Path, sdk: Path) -> tuple[list[str], dict]:
    '''argv and env for the bridge. The SDK runs code scraped from websites,
    so it gets no eval, no writes, no child processes and a bare environment.'''
    bridge, sdk = Path(bridge).resolve(), Path(sdk).resolve()
    argv = [str(node), '--permission', f'--allow-fs-read={sdk}', f'--allow-fs-read={bridge}',
            '--disallow-code-generation-from-strings', str(bridge)]
    keep = ('SYSTEMROOT', 'TEMP', 'TMP', 'TMPDIR', 'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY')
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env['VYLA_SDK_PATH'] = str(sdk)
    return argv, env
