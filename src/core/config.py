from __future__ import annotations
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from contextlib import suppress
from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from PySide6.QtCore import QObject, QTimer, Signal
from src.core import credentials
from src.core import system as host
logger = logging.getLogger(__name__)

def _tr(key: str, **kw) -> str:
    from src.core.translations import tr
    return tr(key, **kw)



def _parse_version_lines(lines: list[str]) -> tuple[str, str, bool, str]:
    first = lines[0]
    match = re.match(r'(\d+\.\d+\.\d+)(?:[.-](\d+))?', first)
    version = match.group(1) if match else (first.split()[0] if first.split() else '0.0.0')
    build = (match.group(2) or '') if match else ''
    legacy = re.search(r'\(([^)]+)\)', first)
    nickname = legacy.group(1).strip() if legacy else ''
    canary = bool(re.search(r'(?:^|[-_.])canary(?:$|[-_.\s])', first, re.I))
    for line in lines[1:]:
        key, sep, value = line.partition('=')
        name = key.strip().lower()
        if sep and name in ('canary', 'is_canary'):
            canary = value.strip().lower() in ('1', 'true', 'yes', 'on')
        elif sep and name in ('nickname', 'name'):
            nickname = value.strip()
        elif line in ('0', '1'):
            canary = line == '1'
        elif not nickname:
            nickname = line
    return version, nickname, canary, build


def _read_app_version() -> tuple[str, str, bool, str]:
    bases = [getattr(sys, '_MEIPASS', ''), os.path.dirname(os.path.abspath(__file__))]
    if getattr(sys, 'frozen', False):
        bases.insert(0, os.path.dirname(os.path.abspath(sys.executable)))
    for base in bases:
        if not base:
            continue
        current = os.path.abspath(base)
        for _ in range(4):
            try:
                with open(os.path.join(current, 'VERSION'), encoding='utf-8') as fh:
                    lines = [line.strip() for line in fh.read().splitlines() if line.strip()]
            except OSError:
                lines = []
            if lines:
                return _parse_version_lines(lines)
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
    return '0.0.0', '', False, ''


VERSION, NICKNAME, IS_CANARY, BUILD = _read_app_version()
if os.environ.get('PIRACHEST_CANARY', '').strip().lower() in ('1', 'true', 'yes', 'on'):
    IS_CANARY = True
APP_NAME = 'PiraChest Canary' if IS_CANARY else 'PiraChest'
COMPANY_NAME = 'JustRun'
SLUG = 'PiraChest-Canary' if IS_CANARY else 'PiraChest'
CHANNEL = 'canary' if IS_CANARY else 'stable'
_NICKNAME_SLUG = re.sub(r'[^a-z0-9]+', '-', NICKNAME.lower()).strip('-')
VERSION_TAG = f'{VERSION}-{CHANNEL}' + (f'-{BUILD}' if BUILD else '') + (f'-{_NICKNAME_SLUG}' if _NICKNAME_SLUG else '')
VERSION_LABEL = f'{VERSION}-{CHANNEL}' + (f'-{BUILD}' if BUILD else '') + (f' ({NICKNAME})' if NICKNAME else '')
EXE_NAME = f'{APP_NAME}.exe'
ICON_FILE = 'icon_c.ico' if IS_CANARY else 'icon.ico'
LOGO_FILE = 'logo_c.ico' if IS_CANARY else 'logo.ico'
UPGRADE_CODE = 'b7e0d3f2-9c41-4e8a-a6d5-2f7c1e9b4a68' if IS_CANARY else 'a3f6c2d1-7b4e-4c9a-8f2d-5e1b0c7a9d34'


def _detect_app_root() -> str:
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def _detect_user_data_root() -> str:
    override = os.environ.get('PIRACHEST_DATA_DIR')
    if override:
        return os.path.abspath(os.path.expanduser(override))
    appimage_path = os.environ.get('APPIMAGE')
    if appimage_path:
        base = os.path.dirname(os.path.abspath(appimage_path))
        return os.path.join(base, 'data')
    if not getattr(sys, 'frozen', False) or host.WINDOWS:
        return os.path.join(_detect_app_root(), 'data')
    if host.MACOS:
        base = os.path.expanduser('~/Library/Application Support')
    else:
        base = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
    return os.path.join(base, SLUG)

_ADMIN_CACHE: bool | None = None

def is_admin() -> bool:
    global _ADMIN_CACHE
    if _ADMIN_CACHE is not None:
        return _ADMIN_CACHE
    if sys.platform != 'win32':
        _ADMIN_CACHE = False
        return False
    import ctypes
    try:
        _ADMIN_CACHE = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        _ADMIN_CACHE = False
    return _ADMIN_CACHE

_STARTUP_RUN_KEY_PATH = r'Software\Microsoft\Windows\CurrentVersion\Run'
_STARTUP_APPROVED_KEY_PATH = r'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'
_STARTUP_VALUE_NAME = APP_NAME

def _startup_command() -> str:
    if getattr(sys, 'frozen', False):
        return f'"{os.path.abspath(sys.executable)}"'
    return f'"{os.path.abspath(sys.executable)}" "{os.path.abspath(sys.argv[0])}"'

def _startup_command_list() -> list[str]:
    if getattr(sys, 'frozen', False):
        return [os.path.abspath(sys.executable)]
    return [os.path.abspath(sys.executable), os.path.abspath(sys.argv[0])]

def _startup_approved_disabled() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _STARTUP_APPROVED_KEY_PATH, 0, winreg.KEY_QUERY_VALUE) as key:
            data, _ = winreg.QueryValueEx(key, _STARTUP_VALUE_NAME)
        return bool(data) and data[0] & 1 == 1
    except OSError:
        return False

def get_launch_at_startup() -> bool:
    if not host.WINDOWS:
        return host.startup_enabled(APP_NAME)
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _STARTUP_RUN_KEY_PATH, 0, winreg.KEY_QUERY_VALUE) as key:
            value, _ = winreg.QueryValueEx(key, _STARTUP_VALUE_NAME)
    except OSError:
        return False
    return bool(value) and not _startup_approved_disabled()

def set_launch_at_startup(enabled: bool) -> bool:
    if not host.WINDOWS:
        return host.set_startup(APP_NAME, _startup_command_list(), enabled)
    import winreg
    try:
        if enabled:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _STARTUP_RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, _STARTUP_VALUE_NAME, 0, winreg.REG_SZ, _startup_command())
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _STARTUP_APPROVED_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, _STARTUP_VALUE_NAME)
            except OSError:
                pass
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _STARTUP_RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, _STARTUP_VALUE_NAME)
            except FileNotFoundError:
                pass
        return True
    except OSError as exc:
        logger.warning('Failed to update the startup entry: %s', exc)
        return False

def relaunch_as_admin() -> bool:
    if sys.platform != 'win32':
        return False
    import ctypes
    try:
        params = ' '.join(f'"{a}"' for a in sys.argv)
        ctypes.windll.shell32.ShellExecuteW(None, 'runas', sys.executable, params, None, 1)
        return True
    except Exception:
        return False

def relaunch_app(env: dict | None = None) -> bool:
    cmd = [sys.executable] if getattr(sys, 'frozen', False) else [sys.executable, os.path.abspath(sys.argv[0])]
    child_env = dict(os.environ if env is None else env)
    child_env[_RESTART_ENV] = '1'
    try:
        subprocess.Popen(cmd + sys.argv[1:], env=child_env, **host.detached_kwargs())
        return True
    except OSError as exc:
        logger.warning('Failed to relaunch: %s', exc)
        return False

_RESTART_ENV = 'PIRACHEST_RESTART'


_STABLE_ACCENT_COLOR = '#0295fe'
APP_ACCENT_COLOR = '#F0D068' if IS_CANARY else _STABLE_ACCENT_COLOR

def detect_windows_accent_color() -> str:
    fallback = APP_ACCENT_COLOR
    if sys.platform != 'win32':
        return fallback
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Software\\Microsoft\\Windows\\DWM') as key:
            value, _ = winreg.QueryValueEx(key, 'ColorizationColor')
        argb = int(value) & 4294967295
        r = argb >> 16 & 255
        g = argb >> 8 & 255
        b = argb & 255
        return f'#{r:02x}{g:02x}{b:02x}'
    except Exception:
        logger.warning('Could not read Windows accent color; using fallback')
        return fallback
_PROJECT_ROOT = _detect_app_root()
_APP_DATA_DIR = _detect_user_data_root()

@dataclass(frozen=True)
class Paths:
    app_data_dir: str = _APP_DATA_DIR
    data_dir: str = field(default_factory=lambda: os.path.join(_APP_DATA_DIR, 'index'))
    db_path: str = field(default_factory=lambda: os.path.join(_APP_DATA_DIR, 'index', 'minerva_index.db'))
    download_root: str = field(default_factory=lambda: os.path.join(_APP_DATA_DIR, 'downloads'))
    torrent_cache: str = field(default_factory=lambda: os.path.join(_APP_DATA_DIR, 'cache', 'torrents'))
    cache_dir: str = field(default_factory=lambda: os.path.join(_APP_DATA_DIR, 'cache'))
    stream_cache: str = field(default_factory=lambda: os.path.join(_APP_DATA_DIR, 'cache', 'stream'))
    config_dir: str = field(default_factory=lambda: os.path.join(_APP_DATA_DIR, 'config'))
    yt_dir: str = field(default_factory=lambda: os.path.join(_APP_DATA_DIR, 'yt'))

    def ensure_dirs(self) -> None:
        for d in (self.app_data_dir, self.data_dir, self.download_root, self.torrent_cache, self.cache_dir, self.stream_cache, self.config_dir, self.yt_dir):
            try:
                os.makedirs(d, exist_ok=True)
            except OSError as exc:
                logger.error('Could not create directory %s: %s', d, exc)

@dataclass(frozen=True)
class Network:
    cdn_base: str = 'https://cdn.minerva-archive.org'
    torrent_download_timeout: int = 60
    tmdb_proxy_base: str = 'https://tmdb-proxy.justrun.workers.dev/3'
    tmdb_image_base: str = 'https://image.tmdb.org/t/p'

@dataclass(frozen=True)
class LibtorrentDefaults:
    enable_dht: bool = True
    max_connections_per_torrent: int = 400
    extra_trackers: tuple[str, ...] = ('udp://tracker.opentrackr.org:1337/announce', 'udp://open.stealth.si:80/announce', 'udp://tracker.torrent.eu.org:451/announce', 'udp://exodus.desync.com:6969/announce', 'udp://tracker.openbittorrent.com:6969/announce')

class ThemeMode:
    DARK = 'Dark'
    LIGHT = 'Light'
    AUTO = 'Auto'


DOWNLOAD_DIR_SUBFOLDERS: dict[str, str] = {
    'download_dir_minerva': '',
    'download_dir_repacks': 'repacks',
    'download_dir_music': 'music',
    'download_dir_anime': 'anime',
    'download_dir_youtube': 'youtube',
    'download_dir_manga': 'manga',
    'download_dir_books': 'books',
    'download_dir_comics': 'comics',
    'download_dir_tbhb': 'tbhb',
}


def default_download_dir(attr: str) -> str:
    sub = DOWNLOAD_DIR_SUBFOLDERS.get(attr, '')
    return os.path.join(paths.download_root, sub) if sub else paths.download_root


def download_dir_changes(root: str, subfolders: bool = True) -> dict[str, str]:
    root = os.path.normpath(root)
    changes = {'download_dir': root}
    for attr, sub in DOWNLOAD_DIR_SUBFOLDERS.items():
        changes[attr] = os.path.join(root, sub) if (subfolders and sub) else root
    return changes


def check_dir_writable(path: str) -> str:
    try:
        os.makedirs(path, exist_ok=True)
        with tempfile.TemporaryFile(dir=path):
            pass
    except OSError as exc:
        return exc.strerror or str(exc)
    return ''


def free_space_bytes(path: str) -> int | None:
    probe = os.path.abspath(path)
    while not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        probe = parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return None


def _dir_field(attr: str):
    return field(default_factory=lambda: default_download_dir(attr))


@dataclass
class Settings:
    download_dir: str = _dir_field('download_dir')
    download_dir_repacks: str = _dir_field('download_dir_repacks')
    download_dir_minerva: str = _dir_field('download_dir_minerva')
    download_dir_music: str = _dir_field('download_dir_music')
    download_dir_anime: str = _dir_field('download_dir_anime')
    download_dir_youtube: str = _dir_field('download_dir_youtube')
    download_dir_manga: str = _dir_field('download_dir_manga')
    download_dir_books: str = _dir_field('download_dir_books')
    download_dir_comics: str = _dir_field('download_dir_comics')
    download_dir_tbhb: str = _dir_field('download_dir_tbhb')
    speed_limit: int = 0
    upload_speed_limit: int = 0
    torrent_port: int = 6881
    max_active_downloads: int = 3
    http_connections: int = 8
    min_free_space_mb: int = 512
    net: dict = field(default_factory=dict)
    seed_time: int = 0
    delete_torrent_after: bool = True
    theme_mode: str = ThemeMode.DARK
    theme_preset: str | None = None
    animations_enabled: bool = True
    music_disc_because: bool = True
    music_disc_mix: bool = True
    music_disc_library: bool = True
    music_disc_albums: bool = True
    music_disc_artists: bool = True
    music_disc_new_from: bool = True
    music_disc_new_albums: bool = False
    music_disc_popular: bool = False
    music_disc_popular_artists: bool = False
    music_synced_lyrics: bool = True
    music_bar_show_cover: bool = True
    music_bar_show_info: bool = True
    music_bar_show_shuffle: bool = True
    music_bar_show_repeat: bool = True
    music_bar_show_seek: bool = True
    music_bar_show_add: bool = True
    music_bar_show_queue: bool = True
    music_bar_show_mini: bool = True
    music_bar_show_volume: bool = True
    music_bar_show_speed: bool = True
    music_bar_show_cast: bool = True
    occasions_enabled: bool = True
    occasions_ambient: bool = True
    hide_vpn_disclaimer: bool = False
    onboarding_completed: bool = False
    sync_prompt_shown: bool = False
    pc_games_enabled: bool = False
    steam_enrichment_enabled: bool = False
    steam_banner: bool = False
    steam_logo: bool = False
    gog_logo: bool = True
    gogsquid_logo: bool = True
    gamebounty_logo: bool = True
    steam_description: bool = False
    steam_proxy_url: str = ''
    repack_show_titles: bool = False
    minerva_enabled: bool = False
    minerva_extract_roms: bool = False
    music_enabled: bool = False
    books_enabled: bool = False
    books_languages: str = ''
    books_formats: str = ''
    libgen_base_url: str = ''
    libgen_mirrors: str = ''
    tv_enabled: bool = False
    tv_stream_enabled: bool = True
    tv_stream_addon_base: str = 'https://torrentio.strem.fun'
    tv_stream_addons: str = ''
    navidrome_url: str = ''
    navidrome_user: str = ''
    navidrome_password: str = ''
    jellyfin_url: str = ''
    jellyfin_user: str = ''
    jellyfin_api_key: str = ''
    tv_nuvio_addons: str = ''
    tv_auto_pick: bool = False
    tv_pick_quality: str = 'auto'
    tv_pick_provider: str = 'auto'
    tv_tbhb_enabled: bool = True
    tv_pick_min_gb: int = 0
    tv_pick_max_gb: int = 0
    tv_stream_cache_limit_gb: int = 0
    tv_stream_resume: bool = True
    tv_stream_fallback: bool = True
    tv_stream_connect_timeout: int = 60
    tv_stream_prebuffer_mb: int = 4
    tv_stream_clear_on_exit: bool = False
    tv_external_enabled: bool = True
    tv_vyla_enabled: bool = True
    tv_vyla_auto_update: bool = False
    tv_external_auto_setup: bool = True
    tv_external_timeout: int = 30
    tv_node_path: str = ''
    tv_skip_intro: bool = False
    tv_skip_credits: bool = False
    tv_autonext: bool = False
    tv_pip_always_on_top: bool = True
    tv_player: str = ''
    debrid_enabled: bool = False
    debrid_provider: str = 'realdebrid'
    debrid_auto_repacks: bool = True
    debrid_auto_tv: bool = True
    debrid_auto_tbhb: bool = True
    debrid_auto_direct: bool = False
    debrid_fallback: bool = True
    debrid_stream: bool = True
    debrid_delete_after: bool = False
    debrid_timeout: int = 600
    sailseek_enabled: bool = True
    sailseek_translucent: bool = True
    sailseek_show_artwork: bool = True
    sailseek_show_filters: bool = True
    sailseek_remember_position: bool = True
    sailseek_delay_ms: int = 400
    sailseek_max_results: int = 30
    sailseek_categories: dict = field(default_factory=dict)
    youtube_enabled: bool = False
    tbhb_enabled: bool = False
    tbhb_disclaimer_seen: bool = False
    accent_color: str = APP_ACCENT_COLOR
    close_to_tray: bool = False
    external_torrent_client: bool = False
    phone_link_enabled: bool = False
    admin_mode: bool = False
    launch_at_startup: bool = False
    show_console: bool = False
    log_to_file: bool = True
    efficiency_mode: bool = False
    language: str = 'en'
    on_finish_action: str = 'nothing'
    associations_enabled: bool = False
    associations_exe_path: str = ''
    associations_user_disabled: bool = False
    skip_update_tag: str = ''
    auto_check_updates: bool = True
    canary_updates: bool = False
    notify_on_download_complete: bool = True
    search_history_enabled: bool = True
    sfx_volume: int = 25
    ambiance_volume: int = 45
    ui_scale: int = 100
    nav_collapsed: bool = False
    start_page: str = 'home'
    last_page: str = ''
    last_route: dict = field(default_factory=dict)
    background_image_enabled: bool = False
    background_image_path: str = ''
    background_image_blur: int = 12
    background_image_darken: int = 45
    console_structure: bool = True
    tabvis_repacks_fitgirl_enabled: bool = True
    tabvis_repacks_gog_enabled: bool = True
    tabvis_repacks_gamebounty_enabled: bool = True
    tabvis_repacks_gogsquid_enabled: bool = True
    tabvis_tv_movies_enabled: bool = True
    tabvis_tv_series_enabled: bool = True
    tabvis_tv_anime_enabled: bool = True
    tabvis_tv_channels_enabled: bool = True
    tabvis_books_manga_enabled: bool = True
    tabvis_books_comics_enabled: bool = True
    auto_install_games: bool = False
    experimental_acknowledged: bool = False
    last_install_dir: str = ''


    keyboard_shortcuts: dict = field(default_factory=dict)
    nav_order: list = field(default_factory=list)
    home_enabled: bool = True
    home_show_welcome: bool = True
    home_show_splash: bool = True
    home_show_featured: bool = True
    home_featured_rotate: bool = True
    home_rotate_seconds: int = 9
    home_continue_limit: int = 12
    home_show_continue: bool = True
    home_show_trending_games: bool = True
    home_show_recent_games: bool = True
    home_show_trending_tv: bool = True
    home_show_trending_anime: bool = True
    home_show_new_anime: bool = True
    home_show_popular_manga: bool = True
    home_show_new_manga: bool = True
    home_show_new_music: bool = True
    home_show_playlists: bool = True
    home_row_order: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, data: dict) -> Settings:
        defaults = cls()
        clean: dict = {}
        for f in fields(cls):
            if f.name not in data:
                continue
            value = _coerce(data[f.name], getattr(defaults, f.name))
            if value is _INVALID:
                logger.warning('Ignoring invalid saved value for %s: %r', f.name, data[f.name])
                continue
            lo_hi = _RANGES.get(f.name)
            if lo_hi is not None:
                value = min(max(value, lo_hi[0]), lo_hi[1])
            clean[f.name] = value
        loaded = cls(**clean)
        if 'net' in clean:
            loaded.net = _sanitize_net(clean['net'])
        return loaded


_INVALID = object()

_NET_PROXY_TYPES = frozenset(('none', 'http', 'socks5'))
_NET_BOOL_KEYS = ('proxy_peers', 'force_proxy', 'anonymous', 'require_encryption', 'dht', 'lsd', 'upnp',
                  'block_ipv6', 'private_history')
_NET_TEXT_KEYS = ('proxy_host', 'proxy_user', 'proxy_pass', 'bind', 'dns', 'dns2')
_MAX_NET_TEXT = 2048


def _sanitize_net(value: dict) -> dict:
    if not isinstance(value, dict):
        return {}
    clean: dict = {}
    proxy_type = value.get('proxy_type')
    if isinstance(proxy_type, str) and proxy_type in _NET_PROXY_TYPES:
        clean['proxy_type'] = proxy_type
    port = value.get('proxy_port')
    if isinstance(port, int) and not isinstance(port, bool):
        clean['proxy_port'] = max(0, min(port, 65535))
    for key in _NET_TEXT_KEYS:
        text = value.get(key)
        if isinstance(text, str):
            clean[key] = text[:_MAX_NET_TEXT]
    for key in _NET_BOOL_KEYS:
        flag = value.get(key)
        if isinstance(flag, bool):
            clean[key] = flag
    return clean


_RANGES: dict[str, tuple[float, float]] = {
    'speed_limit': (0, 10_000_000),
    'upload_speed_limit': (0, 10_000_000),
    'seed_time': (0, 9999),
    'torrent_port': (0, 65535),
    'max_active_downloads': (1, 64),
    'http_connections': (1, 64),
    'min_free_space_mb': (0, 10_000_000),
    'sfx_volume': (0, 100),
    'ambiance_volume': (0, 100),
    'ui_scale': (70, 150),
    'background_image_blur': (0, 40),
    'background_image_darken': (0, 90),
    'sailseek_max_results': (5, 100),
    'sailseek_delay_ms': (250, 2000),
    'debrid_timeout': (60, 7200),
    'home_rotate_seconds': (3, 60),
    'home_continue_limit': (3, 30),
}


def _coerce(value, default):
    if default is None:
        return value if value is None or isinstance(value, str) else _INVALID
    if isinstance(default, bool):
        return value if isinstance(value, bool) else (bool(value) if value in (0, 1) else _INVALID)
    if isinstance(default, int):
        if isinstance(value, bool):
            return _INVALID
        if isinstance(value, (int, float)):
            return int(value)
        return _INVALID
    if isinstance(default, float):
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else _INVALID
    if isinstance(default, str):
        return value if isinstance(value, str) else _INVALID
    if isinstance(default, dict):
        return value if isinstance(value, dict) else _INVALID
    if isinstance(default, list):
        return value if isinstance(value, list) else _INVALID
    return value
def _legacy_os_app_data_dir() -> str:
    if sys.platform == 'win32':
        base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~\\AppData\\Local')
        name = 'PiraChest'
    elif sys.platform == 'darwin':
        base = os.path.expanduser('~/Library/Application Support')
        name = SLUG
    else:
        base = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
        name = SLUG
    return os.path.join(base, name)

def _migrate_legacy_app_data(paths: Paths) -> None:
    if os.path.isdir(paths.app_data_dir) and os.listdir(paths.app_data_dir):
        return
    candidates = [os.path.join(_PROJECT_ROOT, 'data'), _legacy_os_app_data_dir()]
    for legacy_dir in candidates:
        if os.path.abspath(legacy_dir) == os.path.abspath(paths.app_data_dir):
            continue
        if not os.path.isdir(legacy_dir) or not os.listdir(legacy_dir):
            continue
        try:
            for name in os.listdir(legacy_dir):
                src = os.path.join(legacy_dir, name)
                dst = os.path.join(paths.app_data_dir, name)
                if not os.path.exists(dst):
                    os.replace(src, dst)
            logger.info('Migrated legacy app data from %s to %s', legacy_dir, paths.app_data_dir)
        except OSError as exc:
            logger.warning('Legacy app data migration failed: %s', exc)
        return

def dir_size_bytes(path: str) -> int:
    total = 0
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                try:
                    total += dir_size_bytes(entry.path) if entry.is_dir(follow_symlinks=False) else entry.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def format_size(n: float) -> str:
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if abs(n) < 1024.0:
            return f'{n:.1f} {unit}'
        n /= 1024.0
    return f'{n:.1f} PB'


def empty_dir(path: str) -> None:
    try:
        with os.scandir(path) as entries:
            children = list(entries)
    except OSError:
        return
    for entry in children:
        try:
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path, ignore_errors=True)
            else:
                os.remove(entry.path)
        except OSError:
            logger.debug('Could not remove %s', entry.path, exc_info=True)


_WIPE_ENV = 'PIRACHEST_WIPE_PENDING'


def _remove_path(path: str, attempts: int = 6) -> bool:
    import stat

    def _unlock(func, p, _exc):
        with suppress(OSError):
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            func(p)

    for attempt in range(attempts):
        try:
            if os.path.islink(path) or os.path.isfile(path):
                os.remove(path)
            elif os.path.isdir(path):
                shutil.rmtree(path, onerror=_unlock)
        except OSError:
            pass
        if not os.path.lexists(path):
            return True
        time.sleep(0.25 * (attempt + 1))
    return not os.path.lexists(path)


WIPE_CATEGORIES: tuple[tuple[str, bool], ...] = (
    ('settings', True),
    ('credentials', True),
    ('themes', True),
    ('cache', True),
    ('library', True),
    ('youtube', True),
    ('other', True),
    ('downloads', False),
)
ALL_WIPE_CATEGORIES = tuple(c[0] for c in WIPE_CATEGORIES)


def _is_settings_name(name: str) -> bool:
    low = name.lower()
    return low.startswith(('pirachest_settings.json', 'minerva_settings.json'))


def _is_credentials_name(name: str) -> bool:
    low = name.lower()
    return low.startswith('credentials.') or low == credentials.LEGACY_TOKEN_FILE


def _is_theme_name(name: str) -> bool:
    return 'theme' in name.lower()


def _listdir(path: str) -> list[str]:
    try:
        return [os.path.join(path, n) for n in os.listdir(path)]
    except OSError:
        return []


def wipe_targets(categories) -> dict[str, list[str]]:
    chosen = {c for c in categories if c in ALL_WIPE_CATEGORIES}
    root = paths.app_data_dir
    known_dirs = {os.path.normcase(os.path.abspath(p)) for p in (
        paths.data_dir, paths.cache_dir, paths.download_root, paths.config_dir, paths.yt_dir)}
    result: dict[str, list[str]] = {c: [] for c in chosen}
    if 'settings' in chosen:
        result['settings'] += [p for p in _listdir(paths.config_dir) if _is_settings_name(os.path.basename(p))]
        result['settings'] += [_LEGACY_ROOT_SETTINGS_FILE, _LEGACY_ROOT_SETTINGS_FILE + '.corrupt']
    if 'credentials' in chosen:
        result['credentials'] += credentials.files()
    if 'themes' in chosen:
        result['themes'] += [p for p in _listdir(paths.config_dir) + _listdir(root)
                             if _is_theme_name(os.path.basename(p))]
    if 'cache' in chosen:
        result['cache'].append(paths.cache_dir)
    if 'library' in chosen:
        result['library'].append(paths.data_dir)
    if 'youtube' in chosen:
        result['youtube'].append(paths.yt_dir)
    if 'downloads' in chosen:
        result['downloads'].append(paths.download_root)
    if 'other' in chosen:
        for p in _listdir(root):
            if os.path.normcase(os.path.abspath(p)) not in known_dirs and not _is_theme_name(os.path.basename(p)):
                result['other'].append(p)
        for p in _listdir(paths.config_dir):
            name = os.path.basename(p)
            if not (_is_settings_name(name) or _is_theme_name(name) or _is_credentials_name(name)):
                result['other'].append(p)
    return result


def wipe_all_app_data(categories=None) -> list[str]:
    failures: list[str] = []
    by_category = wipe_targets(ALL_WIPE_CATEGORIES if categories is None else categories)
    if by_category.pop('credentials', None) is not None:
        failures += credentials.wipe()
    for targets in by_category.values():
        for target in targets:
            if os.path.lexists(target) and not _remove_path(target):
                failures.append(target)
                logger.error('Could not delete %s', target)
    with suppress(OSError):
        paths.ensure_dirs()
    return failures


def _pid_alive(pid: int) -> bool:
    if pid <= 0 or pid == os.getpid():
        return False
    if sys.platform == 'win32':
        import ctypes
        SYNCHRONIZE = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            return False
        try:
            return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0x102
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def relaunch_app_and_wipe(env: dict | None = None, categories=None) -> bool:
    cats = ALL_WIPE_CATEGORIES if categories is None else tuple(categories)
    child_env = dict(os.environ if env is None else env)
    child_env[_WIPE_ENV] = f"{os.getpid()}:{','.join(cats)}"
    return relaunch_app(env=child_env)


def _run_pending_wipe() -> None:
    raw = os.environ.pop(_WIPE_ENV, None)
    if not raw:
        return
    pid_text, _, cats_text = raw.partition(':')
    cats = [c for c in cats_text.split(',') if c] or list(ALL_WIPE_CATEGORIES)
    with suppress(ValueError):
        deadline = time.monotonic() + 20
        while _pid_alive(int(pid_text)) and time.monotonic() < deadline:
            time.sleep(0.2)
    failures = wipe_all_app_data(cats)
    if failures:
        logger.error('Wipe incomplete, %d item(s) remain', len(failures))


_RESTORE_ENV = 'PIRACHEST_RESTORE_PENDING'
_APP_BACKUP_FORMAT = 'pirachest-app-backup'
_APP_BACKUP_VERSION = 1
_BACKUP_LOCAL_ONLY = frozenset({
    'phone_link_enabled',
    'experimental_acknowledged',
    'navidrome_password',
    'jellyfin_api_key',
})

BACKUP_CATEGORIES: tuple[tuple[str, bool], ...] = (
    ('settings', True),
    ('credentials', True),
    ('themes', True),
    ('library', True),
    ('youtube', False),
    ('other', False),
    ('downloads', False),
)


def write_app_backup(path: str, categories=()) -> str:
    chosen = [c for c, _default in BACKUP_CATEGORIES if c in categories]
    target = os.path.abspath(path)
    if not chosen:
        raise ValueError(_tr('backup.err.no_categories'))
    groups = wipe_targets(chosen)
    root = os.path.abspath(paths.app_data_dir)
    seen: set[str] = set()
    tmp = f'{target}.{os.getpid()}.tmp'
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            manifest = {'format': _APP_BACKUP_FORMAT, 'format_version': _APP_BACKUP_VERSION,
                        'categories': chosen, 'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
            zf.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False))
            if 'settings' in chosen:
                zf.writestr('settings.json', json.dumps(settings_backup_payload(), ensure_ascii=False))
            for category, targets in groups.items():
                if category == 'settings':
                    continue
                for item in targets:
                    for file_path in _iter_backup_files(item):
                        key = os.path.normcase(file_path)
                        if key in seen:
                            continue
                        seen.add(key)
                        rel = os.path.relpath(file_path, root)
                        if rel.startswith('..'):
                            continue
                        zf.write(file_path, 'files/' + rel.replace(os.sep, '/'))
        os.replace(tmp, target)
    except (OSError, zipfile.BadZipFile):
        with suppress(OSError):
            os.remove(tmp)
        raise
    logger.info('Backup written to %s (%d categories, %d files)', target, len(chosen), len(seen))
    return target


def _iter_backup_files(item: str):
    if os.path.isfile(item):
        yield item
        return
    if not os.path.isdir(item):
        return
    for base, _dirs, names in os.walk(item):
        for name in names:
            path = os.path.join(base, name)
            if os.path.isfile(path):
                yield path


def stage_app_backup(path: str) -> dict:
    source = os.path.abspath(path)
    staging = tempfile.mkdtemp(prefix='pirachest-restore-')
    files_root = os.path.join(staging, 'files')
    count = 0
    try:
        with zipfile.ZipFile(source) as zf:
            names = set(zf.namelist())
            if 'manifest.json' not in names:
                raise ValueError(_tr('backup.err.not_backup', app=APP_NAME))
            manifest = json.loads(zf.read('manifest.json'))
            if not isinstance(manifest, dict) or manifest.get('format') != _APP_BACKUP_FORMAT:
                raise ValueError(_tr('backup.err.not_backup', app=APP_NAME))
            for name in names:
                if not name.startswith('files/') or name.endswith('/'):
                    continue
                dest = os.path.abspath(os.path.join(files_root, name[6:]))
                if os.path.commonpath([dest, os.path.abspath(files_root)]) != os.path.abspath(files_root):
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with zf.open(name) as src, open(dest, 'wb') as dst:
                    shutil.copyfileobj(src, dst, 1024 * 256)
                count += 1
            if 'settings.json' in names:
                with open(os.path.join(staging, 'settings.json'), 'wb') as dst:
                    dst.write(zf.read('settings.json'))
    except (OSError, ValueError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise ValueError(str(exc)) from exc
    return {'staging': staging, 'files': count, 'categories': list(manifest.get('categories') or []),
            'settings': os.path.isfile(os.path.join(staging, 'settings.json'))}


def relaunch_app_and_restore(staging: str) -> bool:
    env = dict(os.environ)
    env[_RESTORE_ENV] = f'{os.getpid()}:{staging}'
    return relaunch_app(env=env)


def _merge_settings_snapshot(source: str, target: str) -> None:
    with open(source, encoding='utf-8') as fh:
        data = json.load(fh)
    raw = data.get('settings') if isinstance(data, dict) and isinstance(data.get('settings'), dict) else data
    if not isinstance(raw, dict):
        return
    current: dict = {}
    with suppress(OSError, ValueError):
        with open(target, encoding='utf-8') as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            current = loaded
    known = {item.name for item in fields(Settings)} - _BACKUP_LOCAL_ONLY
    current.update({k: v for k, v in raw.items() if k in known})
    tmp = target + '.restore.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        fh.write(json.dumps(current, separators=(',', ':')))
    os.replace(tmp, target)


def _run_pending_restore() -> None:
    raw = os.environ.pop(_RESTORE_ENV, None)
    if not raw:
        return
    pid_text, _, staging = raw.partition(':')
    with suppress(ValueError):
        deadline = time.monotonic() + 20
        while _pid_alive(int(pid_text)) and time.monotonic() < deadline:
            time.sleep(0.2)
    try:
        snapshot = os.path.join(staging, 'settings.json')
        if os.path.isfile(snapshot):
            _merge_settings_snapshot(snapshot, os.path.join(paths.config_dir, 'pirachest_settings.json'))
        files_root = os.path.join(staging, 'files')
        if os.path.isdir(files_root):
            shutil.copytree(files_root, paths.app_data_dir, dirs_exist_ok=True)
    except Exception:
        logger.exception('Failed to restore backup from %s', staging)
        return
    shutil.rmtree(staging, ignore_errors=True)
    logger.info('Backup restored')


paths = Paths()
network = Network()
libtorrent_defaults = LibtorrentDefaults()
paths.ensure_dirs()
if os.path.isdir(paths.app_data_dir):
    _migrate_legacy_app_data(paths)
_CONFIG_DIR = paths.config_dir
_SETTINGS_FILE = os.path.join(_CONFIG_DIR, 'pirachest_settings.json')
_LEGACY_SETTINGS_FILE = os.path.join(_CONFIG_DIR, 'minerva_settings.json')
_LEGACY_ROOT_CONFIG_DIR = os.path.join(_PROJECT_ROOT, '.config')
_LEGACY_ROOT_SETTINGS_FILE = os.path.join(_LEGACY_ROOT_CONFIG_DIR, 'pirachest_settings.json')
_run_pending_restore()
credentials.configure(_CONFIG_DIR)
_run_pending_wipe()
paths.ensure_dirs()

def load_settings() -> Settings:
    path = next((c for c in (_SETTINGS_FILE, _LEGACY_SETTINGS_FILE, _LEGACY_ROOT_SETTINGS_FILE) if os.path.isfile(c)), None)
    if path is None:
        return Settings()
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise ValueError('settings file is not a JSON object')
    except (ValueError, OSError) as exc:
        logger.warning('Failed to load settings: %s — using defaults', exc)
        _backup_corrupt(path)
        return Settings(onboarding_completed=True)
    loaded = Settings.from_dict(data)
    if IS_CANARY and str(loaded.accent_color).strip().lower() == _STABLE_ACCENT_COLOR:
        loaded.accent_color = APP_ACCENT_COLOR
    if 'onboarding_completed' not in data:
        loaded.onboarding_completed = True
    for attr in ('download_dir_repacks', 'download_dir_minerva'):
        if attr not in data and 'download_dir' in data:
            setattr(loaded, attr, loaded.download_dir)
    for attr in DOWNLOAD_DIR_SUBFOLDERS:
        if not getattr(loaded, attr):
            setattr(loaded, attr, default_download_dir(attr))
    if not loaded.download_dir:
        loaded.download_dir = paths.download_root
    if loaded.auto_install_games and not loaded.experimental_acknowledged:
        loaded.auto_install_games = False
        save_settings(loaded)
    return loaded


def _backup_corrupt(path: str) -> None:
    try:
        os.replace(path, path + '.corrupt')
    except OSError:
        pass


_SAVE_LOCK = threading.Lock()
_last_saved: str | None = None


def save_settings(s: Settings) -> None:
    global _last_saved
    try:
        payload = json.dumps(s.to_dict(), separators=(',', ':'))
    except (TypeError, ValueError) as exc:
        logger.error('Settings are not serialisable: %s', exc)
        return
    with _SAVE_LOCK:
        if payload == _last_saved:
            return
        tmp = _SETTINGS_FILE + '.tmp'
        try:
            os.makedirs(_CONFIG_DIR, exist_ok=True)
            with open(tmp, 'w', encoding='utf-8') as fh:
                fh.write(payload)
            if os.name != 'nt':
                with suppress(OSError):
                    os.chmod(tmp, 0o600)
            os.replace(tmp, _SETTINGS_FILE)
            _last_saved = payload
            logger.debug('Settings saved to %s', _SETTINGS_FILE)
        except OSError as exc:
            logger.error('Failed to save settings: %s', exc)
            with suppress(OSError):
                os.remove(tmp)


_CONTINUE_LIMIT = 30
_CONTINUE_COMPLETE_SLACK_MS = 5000


class ContinueStore(QObject):
    changed = Signal()

    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        self._path = path or os.path.join(paths.config_dir, 'pirachest_continue.json')
        self._items: dict[str, dict] = {}
        self._loaded = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._save)

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            with open(self._path, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return
        except Exception:
            logger.exception('Failed to read the continue list')
            return
        if not isinstance(data, list):
            return
        for entry in data:
            if isinstance(entry, dict) and entry.get('id') and entry.get('kind'):
                self._items[str(entry['id'])] = entry

    def _save(self) -> None:
        self._load()
        self._timer.stop()
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            tmp = self._path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as fh:
                json.dump(list(self._items.values()), fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self._path)
        except Exception:
            logger.exception('Failed to save the continue list')

    def _save_soon(self) -> None:
        self._timer.start()

    def flush(self) -> None:
        self._save()

    def items(self, kinds=None) -> list[dict]:
        self._load()
        allowed = set(kinds) if kinds else None
        rows = [dict(entry) for entry in self._items.values()
                if (entry.get('position_ms') or 0) > 0
                and (allowed is None or entry.get('kind') in allowed)]
        rows.sort(key=lambda entry: entry.get('updated_at') or 0, reverse=True)
        return rows

    def position(self, item_id: str) -> int:
        self._load()
        entry = self._items.get(item_id) or {}
        try:
            return max(0, int(entry.get('position_ms') or 0))
        except (TypeError, ValueError):
            return 0

    def record(self, kind: str, key, title: str, subtitle: str = '', poster: str = '',
               position_ms: int = 0, duration_ms: int = 0, payload: dict | None = None) -> None:
        if not kind or key is None or key == '':
            return
        item_id = f'{kind}:{key}'
        try:
            position = max(0, int(position_ms or 0))
            duration = max(0, int(duration_ms or 0))
        except (TypeError, ValueError):
            return
        if position <= 0:
            return
        if duration and position >= duration - _CONTINUE_COMPLETE_SLACK_MS:
            self.remove(item_id)
            return
        entry = {
            'id': item_id, 'kind': kind, 'key': str(key), 'title': title or '',
            'subtitle': subtitle or '', 'poster': poster or '',
            'position_ms': position, 'duration_ms': duration,
            'payload': payload or {}, 'updated_at': time.time(),
        }
        self._load()
        previous = self._items.get(item_id) or {}
        if all(previous.get(field) == entry[field] for field in
               ('title', 'subtitle', 'poster', 'position_ms', 'duration_ms')):
            return
        self._items[item_id] = entry
        if len(self._items) > _CONTINUE_LIMIT:
            keep = sorted(self._items.values(), key=lambda row: row.get('updated_at') or 0,
                          reverse=True)[:_CONTINUE_LIMIT]
            self._items = {row['id']: row for row in keep}
        self._save_soon()
        self.changed.emit()

    def remove(self, item_id: str) -> bool:
        self._load()
        if self._items.pop(item_id, None) is None:
            return False
        self._save_soon()
        self.changed.emit()
        return True


_continue_store: ContinueStore | None = None


def continue_store() -> ContinueStore:
    global _continue_store
    if _continue_store is None:
        _continue_store = ContinueStore()
    return _continue_store


_SETTINGS_BACKUP_FORMAT = 'pirachest-settings-backup'
_SETTINGS_BACKUP_VERSION = 1
_MAX_BACKUP_BYTES = 4 * 1024 * 1024


def settings_backup_payload() -> dict:
    data = settings.to_dict()
    for key in _BACKUP_LOCAL_ONLY:
        data.pop(key, None)
    if isinstance(data.get('net'), dict):
        data['net'] = {k: v for k, v in data['net'].items() if k not in ('proxy_user', 'proxy_pass')}
    return {
        'app': _APP_NAME,
        'format': _SETTINGS_BACKUP_FORMAT,
        'format_version': _SETTINGS_BACKUP_VERSION,
        'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'settings': data,
    }


def load_settings_backup(path: str) -> dict:
    source = os.path.abspath(path)
    try:
        size = os.path.getsize(source)
    except OSError as exc:
        raise ValueError(_tr('backup.err.cannot_read', error=exc)) from exc
    if size > _MAX_BACKUP_BYTES:
        raise ValueError(_tr('backup.err.too_large'))
    try:
        with open(source, encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise ValueError(_tr('backup.err.invalid', error=exc)) from exc
    if not isinstance(data, dict):
        raise ValueError(_tr('backup.err.not_object'))
    raw = data.get('settings') if isinstance(data.get('settings'), dict) else data
    known = {f.name for f in fields(Settings)} - _BACKUP_LOCAL_ONLY
    base = settings.to_dict()
    recognised = 0
    for key, value in raw.items():
        if key not in known:
            continue
        recognised += 1
        if _coerce(value, getattr(settings, key)) is not _INVALID:
            base[key] = value
    if not recognised:
        raise ValueError(_tr('backup.err.no_settings'))
    snapshot = Settings.from_dict(base).to_dict()
    logger.info('Read settings backup from %s (%d recognised fields)', source, recognised)
    return snapshot


def apply_settings_backup(snapshot: dict) -> int:
    loaded = Settings.from_dict(snapshot)
    changed = 0
    for item in fields(Settings):
        if item.name in _BACKUP_LOCAL_ONLY:
            continue
        value = getattr(loaded, item.name)
        if getattr(settings, item.name) != value:
            setattr(settings, item.name, value)
            changed += 1
    if settings.auto_install_games and not settings.experimental_acknowledged:
        settings.auto_install_games = False
        changed += 1
        logger.warning('Automatic game installation stays disabled until experimental features are acknowledged')
    for attr in DOWNLOAD_DIR_SUBFOLDERS:
        if not getattr(settings, attr):
            setattr(settings, attr, default_download_dir(attr))
    if not settings.download_dir:
        settings.download_dir = paths.download_root
    if changed:
        save_settings(settings)
    logger.info('Applied %d setting(s) from backup', changed)
    return changed


settings = load_settings()

TAB_VISIBILITY_SCOPES = {
    'repacks': ('fitgirl', 'gog', 'gogsquid', 'gamebounty'),
    'tv': ('movies', 'series', 'anime', 'channels'),
    'books': ('books', 'manga', 'comics'),
}
TAB_VISIBILITY_MIN_ONE_SCOPES = {'repacks'}

def _tab_visibility_attr(scope: str, key: str) -> str:
    return f'tabvis_{scope}_{key}_enabled'

class _TabVisibilityBus(QObject):
    changed = Signal(str)

tab_visibility_bus = _TabVisibilityBus()

def is_tab_enabled(scope: str, key: str) -> bool:
    return bool(getattr(settings, _tab_visibility_attr(scope, key), True))

def enabled_tab_keys(scope: str) -> list:
    return [k for k in TAB_VISIBILITY_SCOPES.get(scope, ()) if is_tab_enabled(scope, k)]

def set_tab_enabled(scope: str, key: str, value: bool) -> bool:
    attr = _tab_visibility_attr(scope, key)
    if not hasattr(settings, attr):
        return False
    value = bool(value)
    if not value and scope in TAB_VISIBILITY_MIN_ONE_SCOPES:
        others = [k for k in TAB_VISIBILITY_SCOPES.get(scope, ()) if k != key]
        if not any(is_tab_enabled(scope, o) for o in others):
            return False
    if bool(getattr(settings, attr)) == value:
        return True
    setattr(settings, attr, value)
    save_settings(settings)
    tab_visibility_bus.changed.emit(scope)
    return True

NAV_SOURCE_KEYS = ('minerva', 'pc_games', 'music', 'books', 'youtube', 'tv', 'tbhb')
HOME_ROW_KEYS = ('continue', 'trending_games', 'recent_games', 'trending_tv', 'trending_anime',
                 'new_anime', 'popular_manga', 'new_manga', 'new_music', 'playlists')

def _ordered(saved, keys: tuple[str, ...]) -> list[str]:
    order: list[str] = []
    for key in saved if isinstance(saved, list) else ():
        if key in keys and key not in order:
            order.append(key)
    order.extend(key for key in keys if key not in order)
    return order

def nav_order() -> list[str]:
    return _ordered(settings.nav_order, NAV_SOURCE_KEYS)

def home_row_order() -> list[str]:
    return _ordered(settings.home_row_order, HOME_ROW_KEYS)

def apply_settings(**kwargs) -> None:
    for key, value in kwargs.items():
        if key not in Settings.__dataclass_fields__:
            logger.warning('apply_settings: unknown setting %r ignored', key)
            continue
        if getattr(settings, key) != value:
            setattr(settings, key, value)
            logger.debug('Settings.%s = %s', key, value)

def _system_is_dark() -> bool:
    try:
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QPalette
        app = QApplication.instance()
        if app is None:
            return True
        base_color = app.palette().color(QPalette.ColorRole.Base)

        luminance = (0.299 * base_color.red() + 0.587 * base_color.green() + 0.114 * base_color.blue())
        return luminance < 128
    except Exception:
        logger.warning('Qt palette detection failed; defaulting to dark theme for AUTO mode')
        return True


def resolve_theme(qfluent_set_theme) -> None:
    from qfluentwidgets import Theme as FWTheme
    mode = settings.theme_mode
    if mode == ThemeMode.AUTO:
        theme = FWTheme.DARK if _system_is_dark() else FWTheme.LIGHT
    elif mode == ThemeMode.LIGHT:
        theme = FWTheme.LIGHT
    else:
        theme = FWTheme.DARK
    qfluent_set_theme(theme)
    logger.info('Theme resolved to %s (mode=%s)', theme, mode)

_APP_NAME = APP_NAME
_PROG_ID_TORRENT = f'{SLUG}.Torrent'
_PROG_ID_MAGNET = f'{SLUG}.MagnetURL'
_CAPABILITIES_KEY = rf'Software\{SLUG}\Capabilities'
_REGISTERED_APPS_KEY = r'Software\RegisteredApplications'

def _current_exe_path() -> str:
    if getattr(sys, 'frozen', False):
        return os.path.abspath(sys.executable)
    return os.path.abspath(sys.argv[0])

def _assoc_reg_set(key, name, value, vtype) -> None:
    import winreg
    winreg.SetValueEx(key, name, 0, vtype, value)

def _assoc_reg_create(path):
    import winreg
    return winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE | winreg.KEY_READ)

def _assoc_notify_shell() -> None:
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        logger.debug('Ignored exception', exc_info=True)

def associations_available() -> bool:
    return sys.platform == 'win32'

def associations_need_repair() -> bool:
    if not associations_available() or not settings.associations_enabled:
        return False
    if not settings.associations_exe_path:
        return True
    return os.path.normcase(os.path.abspath(settings.associations_exe_path)) != os.path.normcase(_current_exe_path())

def register_associations(exe_path: str | None = None) -> bool:
    if not associations_available():
        return False
    import winreg
    exe_path = os.path.abspath(exe_path or _current_exe_path())
    quoted = f'"{exe_path}"'
    app_key_path = rf'Software\Classes\Applications\{os.path.basename(exe_path)}'
    try:
        with _assoc_reg_create(rf'Software\Classes\{_PROG_ID_TORRENT}') as k:
            _assoc_reg_set(k, '', _tr('assoc.torrent_file', app=_APP_NAME), winreg.REG_SZ)
            _assoc_reg_set(k, 'FriendlyTypeName', _APP_NAME, winreg.REG_SZ)
        with _assoc_reg_create(rf'Software\Classes\{_PROG_ID_TORRENT}\DefaultIcon') as k:
            _assoc_reg_set(k, '', f'{quoted},0', winreg.REG_SZ)
        with _assoc_reg_create(rf'Software\Classes\{_PROG_ID_TORRENT}\shell\open\command') as k:
            _assoc_reg_set(k, '', f'{quoted} "%1"', winreg.REG_SZ)

        with _assoc_reg_create(rf'Software\Classes\{_PROG_ID_MAGNET}') as k:
            _assoc_reg_set(k, '', _tr('assoc.magnet_link', app=_APP_NAME), winreg.REG_SZ)
            _assoc_reg_set(k, 'URL Protocol', '', winreg.REG_SZ)
        with _assoc_reg_create(rf'Software\Classes\{_PROG_ID_MAGNET}\DefaultIcon') as k:
            _assoc_reg_set(k, '', f'{quoted},0', winreg.REG_SZ)
        with _assoc_reg_create(rf'Software\Classes\{_PROG_ID_MAGNET}\shell\open\command') as k:
            _assoc_reg_set(k, '', f'{quoted} "%1"', winreg.REG_SZ)

        with _assoc_reg_create(rf'{app_key_path}\shell\open\command') as k:
            _assoc_reg_set(k, '', f'{quoted} "%1"', winreg.REG_SZ)
        with _assoc_reg_create(rf'{app_key_path}\shell\open') as k:
            _assoc_reg_set(k, '', 'open', winreg.REG_SZ)
        with _assoc_reg_create(app_key_path) as k:
            _assoc_reg_set(k, 'FriendlyAppName', _APP_NAME, winreg.REG_SZ)

        with _assoc_reg_create(_CAPABILITIES_KEY) as k:
            _assoc_reg_set(k, 'ApplicationName', _APP_NAME, winreg.REG_SZ)
            _assoc_reg_set(k, 'ApplicationDescription', _tr('assoc.client_desc', app=_APP_NAME), winreg.REG_SZ)
        with _assoc_reg_create(rf'{_CAPABILITIES_KEY}\FileAssociations') as k:
            _assoc_reg_set(k, '.torrent', _PROG_ID_TORRENT, winreg.REG_SZ)
        with _assoc_reg_create(rf'{_CAPABILITIES_KEY}\URLAssociations') as k:
            _assoc_reg_set(k, 'magnet', _PROG_ID_MAGNET, winreg.REG_SZ)
        with _assoc_reg_create(_REGISTERED_APPS_KEY) as k:
            _assoc_reg_set(k, _APP_NAME, _CAPABILITIES_KEY, winreg.REG_SZ)

        with _assoc_reg_create(r'Software\Classes\.torrent\OpenWithProgids') as k:
            _assoc_reg_set(k, _PROG_ID_TORRENT, b'', winreg.REG_NONE)
        with _assoc_reg_create(r'Software\Classes\.torrent') as k:
            try:
                current, _ = winreg.QueryValueEx(k, '')
            except FileNotFoundError:
                current = ''
            if not current or current == _PROG_ID_TORRENT:
                _assoc_reg_set(k, '', _PROG_ID_TORRENT, winreg.REG_SZ)

        _assoc_notify_shell()

        settings.associations_enabled = True
        settings.associations_user_disabled = False
        settings.associations_exe_path = exe_path
        save_settings(settings)
        return True
    except OSError:
        logger.warning('Failed to register file associations')
        return False

def should_auto_register_associations() -> bool:
    return associations_available() and bool(settings.associations_enabled)


def ensure_associations_repaired() -> bool:
    if associations_need_repair():
        return register_associations()
    return False

def extract_cli_targets(argv: list[str]) -> list[str]:
    targets = []
    for arg in argv:
        if not arg:
            continue
        if arg.lower().startswith('magnet:'):
            targets.append(arg)
        elif arg.lower().endswith('.torrent') and os.path.isfile(arg):
            targets.append(os.path.abspath(arg))
    return targets

_SINGLE_INSTANCE_SERVER_NAME = f'{SLUG}-SingleInstance'
_SINGLE_INSTANCE_SEP = '\x1e'

class SingleInstance:
    def __init__(self):
        self._server = None
        self._on_args = None

    def try_acquire(self, args: list[str], on_args_received) -> bool:
        from PySide6.QtNetwork import QLocalServer, QLocalSocket
        self._on_args = on_args_received
        socket = QLocalSocket()
        deadline = time.monotonic() + (20.0 if os.environ.pop(_RESTART_ENV, '') else 0.0)
        while True:
            socket.connectToServer(_SINGLE_INSTANCE_SERVER_NAME)
            if not socket.waitForConnected(1500) or time.monotonic() >= deadline:
                break
            socket.abort()
            time.sleep(0.3)
        if socket.state() == QLocalSocket.LocalSocketState.ConnectedState:
            payload = _SINGLE_INSTANCE_SEP.join(args).encode('utf-8', errors='ignore')
            socket.write(payload)
            socket.flush()
            socket.waitForBytesWritten(500)
            socket.disconnectFromServer()
            return False
        QLocalServer.removeServer(_SINGLE_INSTANCE_SERVER_NAME)
        self._server = QLocalServer()
        self._server.newConnection.connect(self._on_new_connection)
        self._server.listen(_SINGLE_INSTANCE_SERVER_NAME)
        return True

    def _on_new_connection(self) -> None:
        conn = self._server.nextPendingConnection()
        if conn is None:
            return
        conn.readyRead.connect(lambda c=conn: self._read(c))
        conn.disconnected.connect(conn.deleteLater)

    def _read(self, conn) -> None:
        data = bytes(conn.readAll()).decode('utf-8', errors='ignore')
        if not data:
            return
        args = [a for a in data.split(_SINGLE_INSTANCE_SEP) if a]
        if args and self._on_args is not None:
            self._on_args(args)
