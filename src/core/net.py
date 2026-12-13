from __future__ import annotations

import http.client
import importlib.util
import ipaddress
import os
import random
import socket
import ssl
import struct
import threading
import time
import urllib.error
import urllib.request
import weakref
from urllib.parse import unquote, urlsplit

_lock = threading.Lock()
_context: ssl.SSLContext | None = None
_clients: weakref.WeakSet = weakref.WeakSet()


class NetworkBlocked(RuntimeError):
    pass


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
        sock.sendto(query, (server, 53))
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
    _install_requests_guard()
    install_urllib_guard()
    reset_clients()
    try:
        from src.core.books.books.common import reset_session
        reset_session()
    except Exception:
        pass


def _transport_options(verify, extra):
    proxy = proxy_url()
    if proxy and not proxy.startswith(('http://', 'https://')) and importlib.util.find_spec('socksio') is None:
        proxy = ''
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


def _socks_handler(url: str):
    try:
        import socks
        import sockshandler
    except ImportError:
        return urllib.request.ProxyHandler({})
    parts = urlsplit(url)
    if not parts.hostname:
        return urllib.request.ProxyHandler({})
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
