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
    'musicdl',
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
    'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineQuick',
    'PySide6.QtWebEngineQuickDelegatesQml', 'PySide6.QtWebView', 'PySide6.QtWebChannel',
    'PySide6.QtWebSockets', 'PySide6.QtHttpServer', 'PySide6.QtNetworkAuth',
    'PySide6.Qt3DCore', 'PySide6.Qt3DRender', 'PySide6.Qt3DInput', 'PySide6.Qt3DLogic',
    'PySide6.Qt3DAnimation', 'PySide6.Qt3DExtras', 'PySide6.Qt3DQuick',
    'PySide6.QtQuick3D', 'PySide6.QtVirtualKeyboard', 'PySide6.QtVirtualKeyboardQml',
    'PySide6.QtVirtualKeyboardSettings', 'PySide6.QtCharts', 'PySide6.QtDataVisualization',
    'PySide6.QtGraphs', 'PySide6.QtGraphsWidgets', 'PySide6.QtPdf', 'PySide6.QtPdfWidgets',
    'PySide6.QtSql', 'PySide6.QtTest', 'PySide6.QtDesigner', 'PySide6.QtHelp', 'PySide6.QtUiTools',
    'PySide6.QtPositioning', 'PySide6.QtLocation', 'PySide6.QtNfc', 'PySide6.QtBluetooth',
    'PySide6.QtSerialPort', 'PySide6.QtSerialBus', 'PySide6.QtScxml', 'PySide6.QtSensors',
    'PySide6.QtRemoteObjects', 'PySide6.QtSpatialAudio', 'PySide6.QtTextToSpeech',
    'PySide6.QtQuickControls2', 'PySide6.QtQuickTest', 'PySide6.QtStateMachine',
    'PySide6.QtPrintSupport', 'PySide6.QtConcurrent',
    'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuickWidgets', 'PySide6.QtMultimediaQuick',
    'PySide6.QtMultimediaWidgets', 'PySide6.QtSvgWidgets',
    'fake_useragent', 'pytest', 'pip', 'wheel',
]

if sys.platform.startswith('linux'):
    excludes = [name for name in excludes if name != 'PySide6.QtDBus']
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

_UNUSED_BINARIES = {
    'qt6pdf.dll',
    'qt6qml.dll',
    'qt6qmlmeta.dll',
    'qt6qmlmodels.dll',
    'qt6qmlworkerscript.dll',
    'qt6quick.dll',
    'qt6virtualkeyboard.dll',
    'qpdf.dll',
    'qtvirtualkeyboardplugin.dll',
    'qicns.dll',
    'qtga.dll',
    'qtiff.dll',
    'qwbmp.dll',
    'opengl32sw.dll',
}
a.binaries = [b for b in a.binaries if os.path.basename(b[0]).lower() not in _UNUSED_BINARIES]
if sys.platform.startswith('linux'):
    a.binaries = [
        b for b in a.binaries
        if not os.path.basename(b[0]).startswith('libqgtk3.so')
    ]
a.datas = [
    d for d in a.datas
    if '__pycache__' not in d[0].replace('\\', '/').lower() and not d[0].lower().endswith('.pyc')
]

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
