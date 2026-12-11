from __future__ import annotations

import hashlib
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

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from installer import read_version
from src.core.config import APP_NAME, COMPANY_NAME, EXE_NAME, IS_CANARY, SLUG, UPGRADE_CODE

BUILD_DIR = os.path.join(ROOT, 'build', 'installer')
INSTALLER_SRC = os.path.join(ROOT, 'installer', 'installer.py')
DIST = os.path.join(ROOT, 'dist', SLUG)
VERSION_FILE = os.path.join(ROOT, 'VERSION')
BASE_BUILD, CANARY = read_version(VERSION_FILE)
SETUP_STEM = f'{SLUG}-{BASE_BUILD}-Windows-x64-Setup'
SETUP_NAME = f'{SETUP_STEM}.exe'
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


def write_meta() -> str:
    meta = os.path.join(BUILD_DIR, 'installer_meta.json')
    with open(meta, 'w', encoding='utf-8') as fh:
        json.dump({
            'app_name': APP_NAME,
            'exe_name': EXE_NAME,
            'slug': SLUG,
            'upgrade_code': UPGRADE_CODE,
            'company': COMPANY_NAME,
            'url': 'https://github.com/TheJustRun/PiraChest',
        }, fh, indent=2)
    return meta


def compile_exe(stem: str, meta: str) -> str:
    dist = os.path.join(BUILD_DIR, 'dist')
    command = _pyinstaller() + [
        '--onefile', '--windowed', '--name', stem, '--icon', ICON,
        '--paths', os.path.dirname(INSTALLER_SRC),
        '--add-data', f'{meta}{os.pathsep}.',
        '--add-data', f'{VERSION_FILE}{os.pathsep}.',
        '--add-data', f'{ICON}{os.pathsep}.',
        '--add-data', f'{TITLE_ICON}{os.pathsep}.',
        '--distpath', dist,
        '--workpath', os.path.join(BUILD_DIR, 'work', stem),
        '--specpath', BUILD_DIR,
    ]
    for module in EXCLUDES:
        command += ['--exclude-module', module]
    _run(command + [INSTALLER_SRC])
    built = os.path.join(dist, f'{stem}.exe')
    if not os.path.isfile(built):
        raise FileNotFoundError(f'PyInstaller did not produce {built}')
    return built


def build_uninstaller(base_exe: str) -> str:
    target = os.path.join(BUILD_DIR, 'Uninstall.exe')
    shutil.copy2(base_exe, target)
    return target


def build_payload(uninstaller: str) -> str:
    payload = os.path.join(BUILD_DIR, 'payload.zip')
    os.makedirs(BUILD_DIR, exist_ok=True)
    top = os.path.abspath(DIST)
    with zipfile.ZipFile(payload, 'w', zipfile.ZIP_LZMA) as archive:
        for current, dirs, files in os.walk(DIST):
            skip = ('__pycache__', 'data') if os.path.abspath(current) == top else ('__pycache__',)
            dirs[:] = [d for d in dirs if d not in skip]
            for name in files:
                if name.endswith(('.pyc', '.pyo')) or name.lower() == 'uninstall.exe':
                    continue
                path = os.path.join(current, name)
                archive.write(path, os.path.relpath(path, DIST).replace('\\', '/'))
        if os.path.isfile(uninstaller):
            archive.write(uninstaller, 'Uninstall.exe')
    return payload


def build_installer(base_exe: str, payload: str) -> str:
    target = os.path.join(ROOT, 'dist', SETUP_NAME)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copy2(base_exe, target)
    payload_size = os.path.getsize(payload)
    with open(payload, 'rb') as src, open(target, 'ab') as dst:
        shutil.copyfileobj(src, dst, 8 << 20)
        dst.write(struct.pack('<Q', payload_size))
        dst.write(PAYLOAD_MAGIC)
    return target


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as fh:
        while chunk := fh.read(8 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def verify(target: str) -> None:
    with open(target, 'rb') as fh:
        fh.seek(-16, os.SEEK_END)
        trailer = fh.read(16)
    if trailer[8:] != PAYLOAD_MAGIC:
        raise RuntimeError('payload trailer missing')
    with zipfile.ZipFile(os.path.join(BUILD_DIR, 'payload.zip')) as archive:
        names = set(archive.namelist())
    missing = {EXE_NAME, 'Uninstall.exe'} - names
    if missing:
        raise RuntimeError(f'payload is missing: {sorted(missing)}')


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
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    os.makedirs(BUILD_DIR, exist_ok=True)
    meta = write_meta()
    print('[installer] compiling setup binary')
    base_exe = compile_exe(SETUP_STEM, meta)
    uninstaller = build_uninstaller(base_exe)
    print('[installer] packing payload')
    payload = build_payload(uninstaller)
    print('[installer] assembling setup')
    target = build_installer(base_exe, payload)
    verify(target)
    shutil.rmtree(os.path.join(BUILD_DIR, 'work'), ignore_errors=True)
    print(f'[installer] done: {target}')
    print(f'[installer] sha256: {_sha256(target)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
