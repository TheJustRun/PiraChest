from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from installer import read_version
from src.core.config import APP_NAME, COMPANY_NAME, EXE_NAME, IS_CANARY, SLUG, UPGRADE_CODE

BUILD_DIR = os.path.join(ROOT, 'build', 'installer')
UNINSTALLER_SRC = os.path.join(ROOT, 'installer', 'uninstaller.py')
INSTALLER_SRC = os.path.join(ROOT, 'installer', 'installer.py')
DIST = os.path.join(ROOT, 'dist', SLUG)
VERSION_FILE = os.path.join(ROOT, 'VERSION')
BASE_BUILD, CANARY = read_version(VERSION_FILE)
SETUP_NAME = f'{SLUG}-{BASE_BUILD}-Windows-x64-Setup.exe'
PAYLOAD_MAGIC = b'PCPAY001'
PHOTOS = os.path.join(ROOT, 'src', 'gui', 'photos')
ICON = os.path.join(PHOTOS, 'icon_c.ico' if CANARY else 'icon.ico')
TITLE_ICON = os.path.join(PHOTOS, 'dD.png')

EXCLUDES = (
    'tkinter', 'unittest', 'test', 'pydoc', 'doctest', 'setuptools', 'pkg_resources',
    'numpy', 'scipy', 'pandas', 'matplotlib', 'PyQt5', 'PyQt6', 'PySide2', 'shiboken2',
    'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuickWidgets', 'PySide6.QtWebEngineCore',
    'PySide6.QtWebEngineWidgets', 'PySide6.Qt3DCore', 'PySide6.Qt3DRender', 'PySide6.QtCharts',
    'PySide6.QtDataVisualization', 'PySide6.QtGraphs', 'PySide6.QtPdf', 'PySide6.QtSql',
    'PySide6.QtTest', 'PySide6.QtDesigner', 'PySide6.QtHelp', 'PySide6.QtUiTools',
    'PySide6.QtPositioning', 'PySide6.QtLocation', 'PySide6.QtNfc', 'PySide6.QtBluetooth',
    'PySide6.QtSerialPort', 'PySide6.QtSerialBus', 'PySide6.QtScxml', 'PySide6.QtSensors',
    'PySide6.QtRemoteObjects', 'PySide6.QtSpatialAudio', 'PySide6.QtTextToSpeech',
    'qfluentwidgets', 'PySide6.QtMultimedia', 'PySide6.QtNetwork', 'PySide6.QtOpenGL',
    'PySide6.QtSvg', 'PySide6.QtXml', 'PySide6.QtConcurrent', 'PySide6.QtPrintSupport', 'PySide6.QtVirtualKeyboard', 'PySide6.QtMultimediaQuick', 'PySide6.QtDBus',
)


def _run(command: list[str]) -> None:
    print('[installer]', ' '.join(command[:3]))
    subprocess.run(command, cwd=ROOT, check=True)


def _pyinstaller() -> list[str]:
    return [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--noupx', '--optimize', '2']


def build_uninstaller() -> str:
    dist = os.path.join(BUILD_DIR, 'uninstaller-dist')
    _run(_pyinstaller() + [
        '--onefile', '--windowed', '--name', 'Uninstall', '--icon', ICON,
        '--distpath', dist,
        '--workpath', os.path.join(BUILD_DIR, 'uninstaller-work'),
        '--specpath', BUILD_DIR,
        UNINSTALLER_SRC,
    ])
    source = os.path.join(dist, 'Uninstall.exe')
    target = os.path.join(DIST, 'Uninstall.exe')
    shutil.copy2(source, target)
    return target


def build_payload() -> str:
    payload = os.path.join(BUILD_DIR, 'payload.zip')
    os.makedirs(BUILD_DIR, exist_ok=True)
    with zipfile.ZipFile(payload, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for current, dirs, files in os.walk(DIST):
            dirs[:] = [d for d in dirs if d not in ('__pycache__', 'data')]
            for name in files:
                if name.endswith(('.pyc', '.pyo')):
                    continue
                path = os.path.join(current, name)
                archive.write(path, os.path.relpath(path, DIST).replace('\\', '/'))
    return payload


def build_installer(payload: str) -> str:
    meta = os.path.join(BUILD_DIR, 'installer_meta.json')
    with open(meta, 'w', encoding='utf-8') as fh:
        json.dump({
            'app_name': APP_NAME,
            'exe_name': EXE_NAME,
            'slug': SLUG,
            'upgrade_code': UPGRADE_CODE,
            'company': COMPANY_NAME,
            'url': 'https://github.com/PiraChest/PiraChest',
        }, fh, indent=2)
    dist = os.path.join(BUILD_DIR, 'dist')
    command = _pyinstaller() + [
        '--onefile', '--windowed', '--name', SETUP_NAME, '--icon', ICON,
        '--add-data', f'{meta}{os.pathsep}.',
        '--add-data', f'{VERSION_FILE}{os.pathsep}.',
        '--add-data', f'{ICON}{os.pathsep}.',
        '--add-data', f'{TITLE_ICON}{os.pathsep}.',
        '--distpath', dist,
        '--workpath', os.path.join(BUILD_DIR, 'work'),
        '--specpath', BUILD_DIR,
    ]
    for module in EXCLUDES:
        command += ['--exclude-module', module]
    command.append(INSTALLER_SRC)
    _run(command)
    source = os.path.join(dist, SETUP_NAME)
    target = os.path.join(ROOT, 'dist', SETUP_NAME)
    shutil.copy2(source, target)
    payload_size = os.path.getsize(payload)
    with open(payload, 'rb') as src, open(target, 'ab') as dst:
        shutil.copyfileobj(src, dst, 8 << 20)
        dst.write(struct.pack('<Q', payload_size))
        dst.write(PAYLOAD_MAGIC)
    return target


def main() -> int:
    if sys.platform != 'win32':
        print('[installer] Windows only, skipping')
        return 0
    if not os.path.isfile(os.path.join(DIST, EXE_NAME)):
        print(f'[installer] missing build output: {DIST}', file=sys.stderr)
        return 1
    if CANARY != IS_CANARY:
        print('[installer] VERSION and src.core.config disagree on the channel', file=sys.stderr)
        return 1
    for path in (ICON, TITLE_ICON):
        if not os.path.isfile(path):
            print(f'[installer] missing file: {path}', file=sys.stderr)
            return 1
    os.makedirs(BUILD_DIR, exist_ok=True)
    print('[installer] building uninstaller')
    build_uninstaller()
    print('[installer] packing payload')
    payload = build_payload()
    print('[installer] compiling setup')
    target = build_installer(payload)
    shutil.rmtree(os.path.join(BUILD_DIR, 'work'), ignore_errors=True)
    shutil.rmtree(os.path.join(BUILD_DIR, 'uninstaller-work'), ignore_errors=True)
    print(f'[installer] done: {target}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
