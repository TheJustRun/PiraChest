import os
import platform
import re
import sys

from PyInstaller.utils.hooks import collect_data_files

sys.path.insert(0, os.path.abspath(os.getcwd()))
from src.core.config import APP_NAME, ICON_FILE, SLUG, VERSION
from tools.version_info import write_version_file

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

def _assets(source, target):
    items = []
    for root, dirs, names in os.walk(source):
        dirs[:] = [d for d in dirs if d != '__pycache__']
        rel = os.path.relpath(root, source)
        dest = target if rel == '.' else os.path.join(target, rel)
        for name in names:
            if name.endswith(('.py', '.pyc', '.pyo')):
                continue
            items.append((os.path.join(root, name), dest))
    return items


datas = [
    ('VERSION', '.'),
    ('LICENSE', '.'),
]
datas += _assets('src/gui', 'src/gui')
datas += _assets('src/core', 'src/core')
_mpv_vendor = os.path.join('src', 'vendor', 'mpv')


def _mpv_key():
    m = platform.machine().lower()
    a = 'x64' if m in ('amd64', 'x86_64', 'x64') else 'arm64' if m in ('arm64', 'aarch64') else m
    return ('win-' if IS_WIN else 'mac-' if IS_MAC else 'linux-') + a


_mpv_dir = os.path.join(_mpv_vendor, _mpv_key())
if os.path.isdir(_mpv_dir):
    datas += _assets(_mpv_dir, os.path.join('vendor', 'mpv', _mpv_key()))
datas += collect_data_files('ytmusicapi')
datas += collect_data_files(
    'qfluentwidgets',
    excludes=['_rc/i18n', '_rc/js'],
)

hiddenimports = [
    'libtorrent',
    'qfluentwidgets',
    'qframelesswindow',
    'socks',
    'sockshandler',
    'socksio',
    'src.core.tv.external',
]

excludes = [
    'tkinter', 'unittest', 'test', 'pydoc', 'doctest', 'setuptools', 'pkg_resources',
    'numpy', 'scipy', 'pandas', 'matplotlib',
    'PyQt5', 'PyQt6', 'PySide2', 'shiboken2',
    'av', 'PIL', 'lxml', 'curl_cffi', 'brotli', '_brotli', 'websocket', 'yt_dlp', 'imageio_ffmpeg',
    'win32evtlog', 'win32evtlogutil',
    'fake_useragent', 'pytest', 'pip', 'wheel', 'musicdl',
]

excludes += [f'PySide6.Qt{name}' for name in (
    '3DAnimation', '3DCore', '3DExtras', '3DInput', '3DLogic', '3DRender', 'AxContainer', 'Bluetooth', 'CanvasPainter',
    'Charts', 'Concurrent', 'DataVisualization', 'Designer', 'Graphs', 'GraphsWidgets', 'Help', 'HttpServer', 'Location',
    'Multimedia', 'MultimediaWidgets', 'NetworkAuth', 'Nfc', 'Pdf', 'PdfWidgets', 'Positioning', 'PrintSupport', 'Qml',
    'Quick', 'Quick3D', 'QuickControls2', 'QuickTest', 'QuickWidgets', 'RemoteObjects', 'Scxml', 'Sensors', 'SerialBus',
    'SerialPort', 'SpatialAudio', 'Sql', 'StateMachine', 'Test', 'TextToSpeech', 'UiTools', 'WebChannel',
    'WebEngineCore', 'WebEngineQuick', 'WebEngineWidgets', 'WebSockets', 'WebView',
)]
excludes += ['qfluentwidgets.multimedia', 'qframelesswindow.webengine']

if sys.platform.startswith('linux'):
    hiddenimports.append('PySide6.QtDBus')
else:
    excludes.append('PySide6.QtDBus')

a = Analysis(
    ['src/main.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=2,
)

_QT_PART = re.compile(r'(?:lib)?Qt6?([A-Za-z0-9]+?)(?:[.\-]|$)')
_QT_DROP = ('3D', 'AxContainer', 'Bluetooth', 'CanvasPainter', 'Charts', 'Concurrent', 'DataVisualization', 'Designer',
            'FFmpeg', 'Graphs', 'Help', 'HttpServer', 'Labs', 'Location', 'Multimedia', 'NetworkAuth', 'Nfc', 'Pdf',
            'Positioning', 'PrintSupport', 'Qml', 'Quick', 'RemoteObjects', 'Scxml', 'Sensors', 'SerialBus', 'SerialPort',
            'SpatialAudio', 'Sql', 'StateMachine', 'Test', 'TextToSpeech', 'UiTools', 'VirtualKeyboard', 'WebChannel',
            'WebEngine', 'WebSockets', 'WebView')
_FFMPEG = re.compile(r'(?:lib)?(?:avcodec|avformat|avutil|avdevice|avfilter|swresample|swscale)[.\-]')
_PLUGIN_DROP = {'assetimporters', 'canbus', 'designer', 'generic', 'geometryloaders', 'geoservices', 'multimedia',
                'playlistformats', 'position', 'printsupport', 'qmltooling', 'renderers', 'renderplugins', 'scenegraph',
                'sceneparsers', 'sensors', 'sqldrivers', 'texttospeech', 'virtualkeyboard'}
_IMG_KEEP = ('qgif', 'qico', 'qjpeg', 'qsvg', 'qwebp')
_PLATFORM_KEEP = ('qwindows', 'qcocoa', 'qxcb', 'qwayland', 'qoffscreen')


def _wanted(dest):
    parts = dest.replace('\\', '/').split('/')
    name = parts[-1].lower()
    if name.startswith('libqgtk3.so') or '__pycache__' in parts or name.endswith('.pyc'):
        return False
    if re.search(r'emoji/unicode_codes/emoji_.*\.json$', '/'.join(parts)):
        return False
    if parts[0] != 'PySide6':
        match = _QT_PART.match(parts[-1])
        return not (match and any(t in match.group(1) for t in _QT_DROP))
    if name.startswith(('opengl32sw', 'd3dcompiler')) or _FFMPEG.match(name) or 'virtualkeyboard' in name:
        return False
    if {'qml', 'translations'} & set(parts[1:-1]):
        return False
    if 'plugins' in parts[:-1]:
        kind = parts[parts.index('plugins') + 1]
        if kind in _PLUGIN_DROP:
            return False
        if kind == 'imageformats' and not any(t in name for t in _IMG_KEEP):
            return False
        if kind == 'platforms' and not any(t in name for t in _PLATFORM_KEEP):
            return False
    matches = (_QT_PART.match(part) for part in parts[1:])
    return not any(m and any(t in m.group(1) for t in _QT_DROP) for m in matches)


def _keep(entry):
    return _wanted(entry[0]) and (entry[2] != 'SYMLINK' or _wanted(entry[1]))


a.binaries = [b for b in a.binaries if _keep(b)]
a.datas = [d for d in a.datas if _keep(d)]

pyz = PYZ(a.pure)

icon_path = os.path.join('src', 'gui', 'photos', ICON_FILE)
icns_path = None
if IS_MAC:
    from tools.make_icns import build_icns
    icns_path = build_icns(os.path.join(SPECPATH, 'build', f'{SLUG}.icns'), icon_path)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=not IS_WIN,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[icns_path] if (IS_MAC and icns_path) else ([icon_path] if IS_WIN else []),
    version=write_version_file(os.path.join(SPECPATH, 'build', 'version_info.txt')) if IS_WIN else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=not IS_WIN,
    upx=False,
    upx_exclude=[],
    name=SLUG,
)

if IS_MAC:
    bundle_id = 'com.justrun.pirachest.canary' if SLUG.endswith('Canary') else 'com.justrun.pirachest'
    match = re.match(r'\d+(?:\.\d+){0,2}', VERSION)
    short_version = match.group(0) if match else '0.0.0'
    min_macos = '15.0' if platform.machine().lower() in ('x86_64', 'amd64') else '14.4'
    app = BUNDLE(
        coll,
        name=f'{APP_NAME}.app',
        icon=icns_path,
        bundle_identifier=bundle_id,
        info_plist={
            'CFBundleDisplayName': APP_NAME,
            'CFBundleName': APP_NAME,
            'CFBundleShortVersionString': short_version,
            'CFBundleVersion': short_version,
            'NSHighResolutionCapable': True,
            'LSMinimumSystemVersion': min_macos,
            'NSRequiresAquaSystemAppearance': False,
            'CFBundleDocumentTypes': [{
                'CFBundleTypeName': 'BitTorrent File',
                'CFBundleTypeExtensions': ['torrent'],
                'CFBundleTypeRole': 'Viewer',
                'LSHandlerRank': 'Owner',
            }],
            'CFBundleURLTypes': [{
                'CFBundleURLName': 'Magnet Link',
                'CFBundleURLSchemes': ['magnet'],
            }],
        },
    )
