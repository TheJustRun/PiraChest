from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile
import zlib

import uninstaller

IS_WIN = sys.platform == 'win32'
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
DETACHED_PROCESS = 0x00000008 if IS_WIN else 0
LANGS = (('en', 'English'), ('ar', 'العربية'), ('de', 'Deutsch'), ('es', 'Español'), ('ru', 'Русский'))
TEXT = {
    'en': {
        'install': 'Install {app}', 'update': 'Update {app}',
        'sub_update': 'A fresh build is ready. Your library, settings and downloads stay untouched.',
        'location': 'Install location',
        'browse': 'Browse',
        'desktop': 'Create a desktop shortcut', 'start': 'Add to the Start menu',
        'launch': 'Launch after setup', 'go_install': 'Install', 'go_update': 'Update',
        'uninstall': 'Uninstall', 
        'working': 'Installing', 'prep': 'Preparing files…',
        'extracting': 'Extracting {name}', 'done': 'Installed',
        'launch_app': 'Launch {app}', 'close': 'Close', 'back': 'Back', 'failed': 'Setup failed',
        'version': 'Version {version}',
        'rm_title': 'Uninstall {app}', 'rm_data': 'Also delete my library and settings', 'cancel': 'Cancel', 'removing': 'Uninstalling', 'rm_status': 'Removing files…', 'rm_done': 'Uninstalled',
    },
    'ar': {
        'install': 'تثبيت {app}', 'update': 'تحديث {app}',
        'sub_update': 'يتوفر إصدار جديد. مكتبتك وإعداداتك وتنزيلاتك ستبقى كما هي.',
        'location': 'مجلد التثبيت',
        'browse': 'استعراض',
        'desktop': 'إنشاء اختصار على سطح المكتب', 'start': 'إضافة إلى قائمة ابدأ',
        'launch': 'تشغيل بعد التثبيت', 'go_install': 'تثبيت', 'go_update': 'تحديث',
        'uninstall': 'إزالة', 
        'working': 'جارٍ التثبيت', 'prep': 'تحضير الملفات…',
        'extracting': 'استخراج {name}', 'done': 'تم التثبيت',
        'launch_app': 'تشغيل {app}', 'close': 'إغلاق', 'back': 'رجوع', 'failed': 'فشل الإعداد',
        'version': 'الإصدار {version}',
        'rm_title': 'إزالة {app}', 'rm_data': 'حذف مكتبتي وإعداداتي أيضًا', 'cancel': 'إلغاء', 'removing': 'جارٍ الإزالة', 'rm_status': 'جارٍ حذف الملفات…', 'rm_done': 'تمت الإزالة',
    },
    'de': {
        'install': '{app} installieren', 'update': '{app} aktualisieren',
        'sub_update': 'Ein neuer Build ist bereit. Bibliothek, Einstellungen und Downloads bleiben erhalten.',
        'location': 'Installationsordner',
        'browse': 'Durchsuchen',
        'desktop': 'Desktop-Verknüpfung erstellen', 'start': 'Zum Startmenü hinzufügen',
        'launch': 'Nach der Einrichtung starten', 'go_install': 'Installieren', 'go_update': 'Aktualisieren',
        'uninstall': 'Deinstallieren', 
        'working': 'Wird installiert', 'prep': 'Dateien werden vorbereitet…',
        'extracting': '{name} wird entpackt', 'done': 'Installiert',
        'launch_app': '{app} starten', 'close': 'Schließen', 'back': 'Zurück', 'failed': 'Einrichtung fehlgeschlagen',
        'version': 'Version {version}',
        'rm_title': '{app} deinstallieren', 'rm_data': 'Auch Bibliothek und Einstellungen löschen', 'cancel': 'Abbrechen', 'removing': 'Wird deinstalliert', 'rm_status': 'Dateien werden entfernt…', 'rm_done': 'Deinstalliert',
    },
    'es': {
        'install': 'Instalar {app}', 'update': 'Actualizar {app}',
        'sub_update': 'Hay una versión nueva lista. Tu biblioteca, ajustes y descargas quedan intactos.',
        'location': 'Carpeta de instalación',
        'browse': 'Examinar',
        'desktop': 'Crear acceso directo en el escritorio', 'start': 'Añadir al menú Inicio',
        'launch': 'Abrir al terminar', 'go_install': 'Instalar', 'go_update': 'Actualizar',
        'uninstall': 'Desinstalar', 
        'working': 'Instalando', 'prep': 'Preparando archivos…',
        'extracting': 'Extrayendo {name}', 'done': 'Instalado',
        'launch_app': 'Abrir {app}', 'close': 'Cerrar', 'back': 'Atrás', 'failed': 'Error de instalación',
        'version': 'Versión {version}',
        'rm_title': 'Desinstalar {app}', 'rm_data': 'Eliminar también mi biblioteca y ajustes', 'cancel': 'Cancelar', 'removing': 'Desinstalando', 'rm_status': 'Eliminando archivos…', 'rm_done': 'Desinstalado',
    },
    'ru': {
        'install': 'Установить {app}', 'update': 'Обновить {app}',
        'sub_update': 'Новая сборка готова. Библиотека, настройки и загрузки останутся на месте.',
        'location': 'Папка установки',
        'browse': 'Обзор',
        'desktop': 'Создать ярлык на рабочем столе', 'start': 'Добавить в меню «Пуск»',
        'launch': 'Запустить после установки', 'go_install': 'Установить', 'go_update': 'Обновить',
        'uninstall': 'Удалить', 
        'working': 'Установка', 'prep': 'Подготовка файлов…',
        'extracting': 'Распаковка {name}', 'done': 'Установлено',
        'launch_app': 'Запустить {app}', 'close': 'Закрыть', 'back': 'Назад', 'failed': 'Ошибка установки',
        'version': 'Версия {version}',
        'rm_title': 'Удалить {app}', 'rm_data': 'Также удалить библиотеку и настройки', 'cancel': 'Отмена', 'removing': 'Удаление', 'rm_status': 'Удаление файлов…', 'rm_done': 'Удалено',
    },
}


def _res(name: str) -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    bases = (getattr(sys, '_MEIPASS', ''), here, root, os.path.join(root, 'src', 'gui', 'photos'))
    for base in bases:
        path = os.path.join(base, name) if base else ''
        if path and os.path.isfile(path):
            return path
    return ''


def read_version(path: str) -> tuple[str, bool]:
    with open(path, encoding='utf-8-sig', errors='replace') as fh:
        lines = [line.strip() for line in fh.read().splitlines() if line.strip()]
    match = re.match(r'(\d+\.\d+\.\d+)(?:[.-](\d+))?', lines[0] if lines else '')
    if not match:
        raise RuntimeError('VERSION must start with X.Y.Z')
    version = match.group(1) + (f'-{match.group(2)}' if match.group(2) else '')
    canary = bool(re.search(r'(?:^|[-_.])canary(?:$|[-_.\s])', lines[0], re.I))
    for line in lines[1:]:
        key, sep, value = line.partition('=')
        if sep and key.strip().lower() in ('canary', 'is_canary'):
            canary = value.strip().lower() in ('1', 'true', 'yes', 'on')
        elif line in ('0', '1'):
            canary = line == '1'
    return version, canary


VERSION, CANARY = read_version(_res('VERSION'))


def _meta() -> dict:
    name = 'PiraChest Canary' if CANARY else 'PiraChest'
    meta = {'app_name': name, 'exe_name': f'{name}.exe', 'company': 'JustRun', 'url': '', 'upgrade_code': ''}
    path = _res('installer_meta.json')
    if path:
        with open(path, encoding='utf-8-sig') as fh:
            meta.update(json.load(fh))
    return meta


META = _meta()
APP_NAME = META['app_name']
EXE_NAME = META['exe_name']
COMPANY = META['company']
URL = META['url']
SLUG = META.get('slug') or 'pirachest'
GUID = META['upgrade_code']
ICON = _res('icon_c.ico' if CANARY else 'icon.ico')
TITLE_ICON = _res('dD.png')
UNINSTALL_KEY = rf'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{{GUID}}}'
START_MENU = uninstaller.known_folder(uninstaller.FOLDER_PROGRAMS, os.path.join(os.environ.get('APPDATA', ''), 'Microsoft', 'Windows', 'Start Menu', 'Programs'))
DESKTOP = uninstaller.known_folder(uninstaller.FOLDER_DESKTOP, os.path.join(os.environ.get('USERPROFILE', ''), 'Desktop'))
PAYLOAD_MAGIC = b'PCPAY001'


class _SlicedFile:
    def __init__(self, path: str, offset: int, length: int):
        self._fh = open(path, 'rb')
        self._offset = offset
        self._length = length
        self._pos = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, pos, whence=0):
        if whence == 0:
            self._pos = pos
        elif whence == 1:
            self._pos += pos
        else:
            self._pos = self._length + pos
        self._pos = max(0, min(self._pos, self._length))
        return self._pos

    def tell(self):
        return self._pos

    def read(self, size=-1):
        if size is None or size < 0:
            size = self._length - self._pos
        size = min(size, self._length - self._pos)
        if size <= 0:
            return b''
        self._fh.seek(self._offset + self._pos)
        data = self._fh.read(size)
        self._pos += len(data)
        return data

    def readinto(self, buffer):
        data = self.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def close(self):
        self._fh.close()


def _payload_bounds():
    path = os.path.abspath(sys.executable)
    size = os.path.getsize(path)
    with open(path, 'rb') as fh:
        fh.seek(max(0, size - 16))
        trailer = fh.read(16)
    if len(trailer) != 16 or trailer[8:] != PAYLOAD_MAGIC:
        raise RuntimeError('The setup payload is missing or damaged.')
    length = struct.unpack('<Q', trailer[:8])[0]
    if length <= 0 or length + 16 > size:
        raise RuntimeError('The setup payload is damaged.')
    return path, size - 16 - length, length


def _payload():
    found = _res('payload.zip')
    if found:
        return found
    path, start, length = _payload_bounds()
    return _SlicedFile(path, start, length)


def _write_uninstaller(root: str) -> None:
    if not getattr(sys, 'frozen', False):
        return
    try:
        path, start, _length = _payload_bounds()
    except RuntimeError:
        return
    target = os.path.join(root, 'Uninstall.exe')
    temp = target + '.tmp'
    with open(path, 'rb') as src, open(temp, 'wb', buffering=8 << 20) as dst:
        left = start
        while left > 0:
            chunk = src.read(min(8 << 20, left))
            if not chunk:
                raise RuntimeError('Could not create the uninstaller.')
            dst.write(chunk)
            left -= len(chunk)
    for attempt in range(6):
        try:
            os.replace(temp, target)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.5)


def _default_dir() -> str:
    return os.path.join(os.environ.get('LOCALAPPDATA', os.path.expanduser('~')), 'Programs', APP_NAME)


def _read_install() -> str:
    if not IS_WIN:
        return ''
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            location, _ = winreg.QueryValueEx(key, 'InstallLocation')
    except OSError:
        location = ''
    location = str(location or '')
    if location and os.path.isfile(os.path.join(location, EXE_NAME)):
        return location
    return _read_install_any()


def _read_install_any() -> str:
    import winreg
    base = r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, base) as root:
                count = winreg.QueryInfoKey(root)[0]
                subs = [winreg.EnumKey(root, index) for index in range(count)]
        except OSError:
            continue
        for sub in subs:
            try:
                with winreg.OpenKey(hive, f'{base}\\{sub}') as key:
                    display, _ = winreg.QueryValueEx(key, 'DisplayName')
                    location, _ = winreg.QueryValueEx(key, 'InstallLocation')
            except OSError:
                continue
            if str(display or '') != APP_NAME:
                continue
            location = str(location or '')
            if location and os.path.isfile(os.path.join(location, EXE_NAME)):
                return location
    return ''


def _remove_stale_keys() -> None:
    import winreg
    base = r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
    current = UNINSTALL_KEY.rsplit('\\', 1)[-1].upper()
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, base, 0, winreg.KEY_READ | winreg.KEY_WRITE) as root:
                count = winreg.QueryInfoKey(root)[0]
                subs = [winreg.EnumKey(root, index) for index in range(count)]
                for sub in subs:
                    if sub.upper() == current:
                        continue
                    try:
                        with winreg.OpenKey(root, sub) as key:
                            display, _ = winreg.QueryValueEx(key, 'DisplayName')
                    except OSError:
                        continue
                    if str(display or '') == APP_NAME:
                        try:
                            winreg.DeleteKey(root, sub)
                        except OSError:
                            pass
        except OSError:
            continue


def _write_registry(root: str, size_kb: int) -> None:
    import winreg
    from datetime import date
    _remove_stale_keys()
    exe = os.path.join(root, EXE_NAME)
    uninstall = os.path.join(root, 'Uninstall.exe')
    values = {
        'DisplayName': APP_NAME, 'DisplayVersion': VERSION, 'DisplayIcon': f'{exe},0',
        'Publisher': COMPANY, 'InstallLocation': root, 'UninstallString': f'"{uninstall}"',
        'QuietUninstallString': f'"{uninstall}" --silent',
        'InstallDate': date.today().strftime('%Y%m%d'), 'EstimatedSize': int(size_kb),
        'NoModify': 1, 'NoRepair': 1, 'URLInfoAbout': URL, 'HelpLink': URL,
    }
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_WRITE) as key:
        for name, value in values.items():
            kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
            winreg.SetValueEx(key, name, 0, kind, value)


def _ps_quote(value: str) -> str:
    return value.replace("'", "''")


def _shortcuts(root: str, desktop: bool, start_menu: bool) -> None:
    exe = os.path.join(root, EXE_NAME)
    links = []
    if start_menu:
        links.append(os.path.join(START_MENU, f'{APP_NAME}.lnk'))
    if desktop:
        links.append(os.path.join(DESKTOP, f'{APP_NAME}.lnk'))
    if not links:
        return
    script = "$w=New-Object -ComObject WScript.Shell;"
    for link in links:
        os.makedirs(os.path.dirname(link), exist_ok=True)
        script += (
            "$s=$w.CreateShortcut('%s');$s.TargetPath='%s';$s.WorkingDirectory='%s';"
            "$s.IconLocation='%s,0';$s.Save();"
        ) % (_ps_quote(link), _ps_quote(exe), _ps_quote(root), _ps_quote(exe))
    subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
                   creationflags=CREATE_NO_WINDOW, capture_output=True)


def _same_file(path: str, info: zipfile.ZipInfo) -> bool:
    if not os.path.isfile(path) or os.path.getsize(path) != info.file_size:
        return False
    crc = 0
    with open(path, 'rb') as fh:
        while chunk := fh.read(1 << 20):
            crc = zlib.crc32(chunk, crc)
    return crc == info.CRC


def _run_app(exe: str) -> None:
    env = {**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'}
    subprocess.Popen([exe], cwd=os.path.dirname(exe), env=env, creationflags=DETACHED_PROCESS)


def _close_app() -> None:
    subprocess.run(['taskkill', '/f', '/t', '/im', EXE_NAME], creationflags=CREATE_NO_WINDOW, capture_output=True)
    time.sleep(0.8)


def _check_target(root: str) -> None:
    if uninstaller.is_protected(root):
        raise RuntimeError(f'"{root}" is a system or personal folder. Choose a dedicated folder for {APP_NAME}.')
    if os.path.isdir(root) and os.listdir(root):
        if not any(os.path.isfile(os.path.join(root, n)) for n in (EXE_NAME, 'Uninstall.exe')):
            raise RuntimeError(f'"{root}" is not empty. Choose an empty folder or a new one.')


def _extract(archive: zipfile.ZipFile, info: zipfile.ZipInfo, target: str) -> None:
    for attempt in range(6):
        try:
            with archive.open(info) as src, open(target, 'wb') as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            return
        except PermissionError:
            if attempt == 0:
                _close_app()
            elif attempt == 5:
                raise RuntimeError(f'Close {APP_NAME} and try again.')
            time.sleep(0.5)


def _prune(root: str, wanted: set[str]) -> None:
    internal = os.path.join(root, '_internal')
    if not os.path.isdir(internal):
        return
    for current, _dirs, files in os.walk(internal, topdown=False):
        for name in files:
            path = os.path.join(current, name)
            if os.path.normcase(os.path.abspath(path)) not in wanted:
                try:
                    os.remove(path)
                except OSError:
                    pass
        try:
            os.rmdir(current)
        except OSError:
            pass


def install(root: str, desktop: bool, start_menu: bool, launch: bool, repair: bool = False, progress=None) -> None:
    root = os.path.abspath(os.path.expanduser(root))
    _check_target(root)
    os.makedirs(root, exist_ok=True)
    source = _payload()
    wanted: set[str] = set()
    try:
        with zipfile.ZipFile(source) as archive:
            entries = [info for info in archive.infolist() if not info.is_dir()]
            total = sum(info.file_size for info in entries) or 1
            done = 0
            base = os.path.abspath(root) + os.sep
            for info in entries:
                target = os.path.abspath(os.path.join(root, *info.filename.replace('\\', '/').split('/')))
                if not os.path.normcase(target).startswith(os.path.normcase(base)):
                    continue
                wanted.add(os.path.normcase(target))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                if repair or not _same_file(target, info):
                    _extract(archive, info, target)
                done += info.file_size
                if progress:
                    progress(done, total, info.filename)
    finally:
        if hasattr(source, 'close'):
            source.close()
    _write_uninstaller(root)
    exe = os.path.join(root, EXE_NAME)
    if not os.path.isfile(exe):
        raise RuntimeError(f'{EXE_NAME} is missing from the installed files.')
    _prune(root, wanted)
    _write_registry(root, max(1, total // 1024))
    _shortcuts(root, desktop, start_menu)
    if launch:
        _run_app(exe)


def _demo(report) -> None:
    import time
    for i in range(1, 41):
        time.sleep(0.06)
        report(i, 40, f'_internal/PySide6/demo{i}.dll')


def _arg_value(prefix: str) -> str:
    for arg in sys.argv[1:]:
        if arg.lower().startswith(prefix):
            return arg[len(prefix):].strip('"')
    return ''


def _has(*names: str) -> bool:
    lowered = {arg.lower() for arg in sys.argv[1:]}
    return any(name in lowered for name in names)


_MUTEXES: list = []


def _single_instance(name: str) -> bool:
    if not IS_WIN:
        return True
    import ctypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, f'Local\\{name}')
    if ctypes.get_last_error() == 183:
        return False
    _MUTEXES.append(handle)
    return True


def run_silent() -> int:
    root = _arg_value('--dir=') or _read_install() or _default_dir()
    repair = _has('--repair', '--force')
    try:
        install(root, not _has('--no-desktop', '--no-shortcuts'),
                not _has('--no-start-menu', '--no-shortcuts'), _has('--launch'), repair)
    except Exception as exc:
        log = os.path.join(tempfile.gettempdir(), f'{SLUG}_install_error.log')
        with open(log, 'w', encoding='utf-8') as fh:
            fh.write(f'{exc}\n\n{traceback.format_exc()}')
        return 1
    return 0


def run_gui(preview: str = '', remove: bool = False) -> int:
    from PySide6.QtCore import (QEasingCurve, QEvent, QLocale, QPoint, QPointF, QPropertyAnimation, QRect, QVariantAnimation,
                                QRectF, QSize, Qt, QThread, QTimer, Signal)
    from PySide6.QtGui import QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QFileDialog, QGraphicsOpacityEffect, QHBoxLayout,
                                   QLabel, QLineEdit, QProgressBar, QPushButton, QStackedWidget,
                                   QVBoxLayout, QWidget)

    demo = _has('--demo', '--uninstall-ui')
    installed = _read_install()
    app = QApplication(sys.argv)
    app.setApplicationName(f'{APP_NAME} Setup')
    font = QFont()
    font.setFamilies(['Segoe UI Variable Text', 'Segoe UI', 'Tahoma', 'Arial'])
    font.setPixelSize(13)
    font.setWeight(QFont.Medium)
    font.setStyleStrategy(QFont.PreferAntialias | QFont.PreferQuality)
    font.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(font)

    if CANARY:
        base = ('#ffc933', '#fcb41c', '#f0900a', '#d46a06')
        light, deep = '#ffd24d', '#a84c02'
        fg, solid, on_solid, hover = '#ffffff', '#ffffff', '#6b3200', '#fff1d6'
    else:
        base = ('#4ccaff', '#2fb1fe', '#0468fc', '#0150e9')
        light, deep = '#6fd8ff', '#0044d8'
        fg, solid, on_solid, hover = '#ffffff', '#ffffff', '#04256b', '#e6f4ff'

    def shade(color, alpha):
        c = QColor(color)
        c.setAlpha(alpha)
        return c

    def css(color, alpha):
        c = QColor(color)
        return f'rgba({c.red()},{c.green()},{c.blue()},{alpha})'

    class Worker(QThread):
        progressed = Signal(float, str)
        finished_ok = Signal(bool, str)

        def __init__(self, fn, *args):
            super().__init__()
            self.fn, self.args = fn, args
            self.step = -1

        def report(self, done, total, name):
            step = done * 200 // total
            if step != self.step:
                self.step = step
                self.progressed.emit(done / total, name)

        def run(self):
            try:
                self.fn(*self.args, self.report)
                self.finished_ok.emit(True, '')
            except Exception as exc:
                self.finished_ok.emit(False, str(exc))

    def mix(a, b, t):
        a, b = QColor(a), QColor(b)
        return QColor(*(int(x + (y - x) * t) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))

    class Btn(QPushButton):

        def __init__(self, filled):
            super().__init__()
            self.filled, self.t, self.s, self.anims = filled, 0.0, 1.0, {}
            self.setCursor(Qt.PointingHandCursor)

        def _go(self, attr, end, ms, curve=QEasingCurve.OutCubic):
            animation = self.anims.get(attr)
            if animation is None:
                animation = self.anims[attr] = QVariantAnimation(self)
                animation.valueChanged.connect(lambda v, a=attr: (setattr(self, a, v), self.update()))
            animation.stop()
            animation.setDuration(ms)
            animation.setEasingCurve(curve)
            animation.setStartValue(float(getattr(self, attr)))
            animation.setEndValue(float(end))
            animation.start()

        def enterEvent(self, event):
            self._go('t', 1, 140)

        def leaveEvent(self, event):
            self._go('t', 0, 180)

        def mousePressEvent(self, event):
            if event.button() == Qt.LeftButton:
                self._go('s', 0.93, 90)
            super().mousePressEvent(event)

        def mouseReleaseEvent(self, event):
            self._go('s', 1, 380, QEasingCurve.OutBack)
            super().mouseReleaseEvent(event)

        def sizeHint(self):
            return QSize(max(92, self.fontMetrics().horizontalAdvance(self.text()) + 48), 44)

        def paintEvent(self, _event):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            box = QRectF(self.rect()).adjusted(2, 2, -2, -2)
            center = box.center()
            p.translate(center)
            p.scale(self.s, self.s)
            p.translate(-center)
            p.setOpacity(1.0 if self.isEnabled() else 0.45)
            if self.filled:
                p.setPen(Qt.NoPen)
                p.setBrush(mix(solid, hover, self.t))
                p.drawRoundedRect(box, 8, 8)
                p.setPen(QColor(on_solid))
            else:
                p.setPen(QPen(shade(fg, 90), 1))
                p.setBrush(shade(fg, 28 + int(24 * self.t)))
                p.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 8, 8)
                p.setPen(QColor(fg))
            p.drawText(box, Qt.AlignCenter, self.text())

    class Check(QAbstractButton):
        def __init__(self, on):
            super().__init__()
            self.setCheckable(True)
            self.setChecked(on)
            self.k = float(on)
            self.setCursor(Qt.PointingHandCursor)
            self.setFixedHeight(28)
            self.anim = QVariantAnimation(self, duration=150)
            self.anim.setEasingCurve(QEasingCurve.OutCubic)
            self.anim.valueChanged.connect(self._set)
            self.toggled.connect(self._to)

        def _set(self, value):
            self.k = value
            self.update()

        def _to(self, on):
            self.anim.stop()
            self.anim.setStartValue(float(self.k))
            self.anim.setEndValue(float(on))
            self.anim.start()

        def sizeHint(self):
            return QSize(28 + self.fontMetrics().horizontalAdvance(self.text()) + 18, 28)

        def paintEvent(self, _event):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            rtl = self.layoutDirection() == Qt.RightToLeft
            box = QRectF(self.width() - 18.5 if rtl else 0.5, 5.5, 17, 17)
            p.setPen(QPen(QColor(fg), 2 if self.hasFocus() else 1))
            p.setBrush(shade(solid, 20 + int(235 * self.k)))
            p.drawRoundedRect(box, 5, 5)
            if self.k > 0.01:
                p.setOpacity(self.k)
                p.setPen(QPen(QColor(on_solid), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                o = box.topLeft()
                p.drawPolyline([o + QPointF(4, 9), o + QPointF(7.5, 12.5), o + QPointF(13, 5)])
                p.setOpacity(1.0)
            p.setPen(QColor(fg))
            area = self.rect().adjusted(0, 0, -28, 0) if rtl else self.rect().adjusted(28, 0, 0, 0)
            p.drawText(area, Qt.AlignVCenter | Qt.AlignLeading, self.text())

    class Menu(QWidget):
        ROW, PAD, INSET, RADIUS = 32, 4, 4, 9

        def __init__(self, anchor, items, current, on_pick):
            window = anchor.window()
            super().__init__(window)
            self.anchor, self.items, self.current, self.on_pick = anchor, items, current, on_pick
            self.hovered = -1
            self.closing = False
            self.setMouseTracking(True)
            self.setCursor(Qt.PointingHandCursor)
            self.setFixedSize(anchor.width(), len(items) * self.ROW + 2 * self.PAD + 2)
            origin = anchor.mapTo(window, QPoint(0, anchor.height() + 4))
            grab = window.grab(QRect(origin, self.size()))
            small = grab.toImage().scaled(grab.size() / 8, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            self.backdrop = QPixmap.fromImage(small.scaled(grab.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
            self.backdrop.setDevicePixelRatio(grab.devicePixelRatio())
            self.effect = QGraphicsOpacityEffect(self)
            self.setGraphicsEffect(self.effect)
            self.fade = self._animate(self.effect, b'opacity', 140, 0.0, 1.0)
            self.move(origin)
            self.slide = self._animate(self, b'pos', 170, origin - QPoint(0, 8), origin)
            self.show()
            self.raise_()
            app.installEventFilter(self)

        def _animate(self, target, prop, duration, start, end):
            animation = QPropertyAnimation(target, prop, self)
            animation.setDuration(duration)
            animation.setEasingCurve(QEasingCurve.OutCubic)
            animation.setStartValue(start)
            animation.setEndValue(end)
            animation.start()
            return animation

        def paintEvent(self, _event):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            shape = QPainterPath()
            shape.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.RADIUS, self.RADIUS)
            p.setClipPath(shape)
            p.drawPixmap(0, 0, self.backdrop)
            p.fillPath(shape, shade('#ffffff', 36))
            p.setPen(shade(fg, 70))
            p.drawPath(shape)
            for row, text in enumerate(self.items):
                rect = QRect(self.INSET, self.PAD + 1 + row * self.ROW, self.width() - 2 * self.INSET, self.ROW)
                if row in (self.current, self.hovered):
                    p.setPen(Qt.NoPen)
                    p.setBrush(shade(fg, 46 if row == self.current else 28))
                    p.drawRoundedRect(QRectF(rect.adjusted(0, 1, 0, -1)), 7, 7)
                p.setPen(QColor(fg))
                p.drawText(rect.adjusted(10, 0, -10, 0), Qt.AlignVCenter | Qt.AlignLeft, text)

        def _row(self, point):
            row = (point.y() - self.PAD - 1) // self.ROW
            return row if self.rect().contains(point) and 0 <= row < len(self.items) else -1

        def mouseMoveEvent(self, event):
            self.hovered = self._row(event.position().toPoint())
            self.update()

        def leaveEvent(self, _event):
            self.hovered = -1
            self.update()

        def mousePressEvent(self, event):
            event.accept()

        def mouseReleaseEvent(self, event):
            row = self._row(event.position().toPoint())
            if row >= 0:
                self.dismiss()
                self.on_pick(row)

        def eventFilter(self, _obj, event):
            kind = event.type()
            if kind == QEvent.KeyPress and event.key() == Qt.Key_Escape:
                self.dismiss()
                return True
            if kind == QEvent.MouseButtonPress:
                point = event.globalPosition().toPoint()
                if not any(w.rect().contains(w.mapFromGlobal(point)) for w in (self, self.anchor)):
                    self.dismiss()
            elif kind == QEvent.WindowDeactivate:
                self.dismiss()
            return False

        def dismiss(self):
            if self.closing:
                return
            self.closing = True
            app.removeEventFilter(self)
            self.anchor.menu = None
            self.fade.stop()
            self.fade = self._animate(self.effect, b'opacity', 90, self.effect.opacity(), 0.0)
            self.fade.finished.connect(self.deleteLater)

    class Picker(QPushButton):
        def __init__(self, items, current, on_pick):
            super().__init__()
            self.setObjectName('picker')
            self.items, self.current, self.on_pick = items, current, on_pick
            self.menu = None
            self.setCursor(Qt.PointingHandCursor)
            self.setFixedSize(132, 30)
            self.setLayoutDirection(Qt.LeftToRight)
            self.setText(items[current])
            self.clicked.connect(self.toggle_menu)

        def toggle_menu(self):
            if self.menu:
                self.menu.dismiss()
            else:
                self.menu = Menu(self, self.items, self.current, self.pick)

        def pick(self, index):
            self.current = index
            self.setText(self.items[index])
            self.on_pick(index)

        def paintEvent(self, event):
            super().paintEvent(event)
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QColor(fg))
            x = 14 if self.layoutDirection() == Qt.RightToLeft else self.width() - 14
            p.drawPolyline([QPointF(x - 4, 13), QPointF(x, 17), QPointF(x + 4, 13)])

    class Window(QWidget):
        def __init__(self):
            super().__init__()
            override = os.environ.get('PIRACHEST_INSTALLER_LANG', '').lower()
            code = override if override in TEXT else QLocale.system().name()[:2].lower()
            self.lang = code if code in TEXT else 'en'
            self.worker = None
            self.root = ''
            self.phase = 0.0
            self.setWindowTitle(f'{APP_NAME} ' + ('Uninstall' if remove else 'Setup'))
            self.removed = self.delete = False
            self.setWindowIcon(QIcon(ICON))
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setFixedSize(860, 500)
            self.canvas = QImage(108, 63, QImage.Format_RGB32)
            self._render_background()
            self._build()
            self.retranslate()
            self.timer = QTimer(self, interval=40, timeout=self._tick)
            self.timer.start()

        def _t(self, key):
            return TEXT[self.lang][key].replace('{app}', APP_NAME).replace('{version}', f'⁦{VERSION}⁩')

        def _render_background(self):
            w, h, t = self.canvas.width(), self.canvas.height(), self.phase
            k = 2 if CANARY else 1
            p = QPainter(self.canvas)
            gradient = QLinearGradient(w * (0.5 + 0.35 * math.sin(t * 0.5)), 0, w * (0.5 - 0.35 * math.sin(t * 0.5)), h)
            for stop, color in zip((0.0, 0.3, 0.62, 1.0), base):
                gradient.setColorAt(stop, QColor(color))
            p.fillRect(self.canvas.rect(), gradient)
            for x, y, radius, color, alpha in (
                    (0.22 + 0.24 * math.sin(t * 0.9), 0.85 + 0.25 * math.cos(t * 0.7), 0.52, light, 235 // k),
                    (0.72 + 0.26 * math.cos(t * 0.75), 0.18 + 0.30 * math.sin(t * 1.05), 0.46, light, 150 // k),
                    (0.55 + 0.38 * math.sin(t * 0.6 + 2), 0.75 + 0.28 * math.cos(t * 0.85), 0.55, deep, 205)):
                glow = QRadialGradient(QPointF(x * w, y * h), radius * w)
                glow.setColorAt(0, shade(color, alpha))
                glow.setColorAt(1, shade(color, 0))
                p.fillRect(self.canvas.rect(), glow)
            if CANARY:
                p.fillRect(self.canvas.rect(), QColor(110, 45, 0, 42))
            p.end()

        def _tick(self):
            if self.isVisible() and not self.isMinimized():
                self.phase += 0.04
                self._render_background()
                self.update()

        def paintEvent(self, _event):
            p = QPainter(self)
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            shape = QPainterPath()
            shape.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
            p.setClipPath(shape)
            p.drawImage(self.rect(), self.canvas)
            p.setPen(shade('#ffffff', 70))
            p.drawPath(shape)

        def keyPressEvent(self, event):
            if event.key() == Qt.Key_Escape:
                self.close()
            elif event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.stack.currentIndex() == 0 and self.primary.isEnabled():
                self.primary.click()
            else:
                super().keyPressEvent(event)

        def mousePressEvent(self, event):
            if event.button() == Qt.LeftButton and self.windowHandle():
                self.windowHandle().startSystemMove()

        def _label(self, name=''):
            label = QLabel()
            label.setObjectName(name)
            return label

        def _button(self, name, slot, text=''):
            button = Btn(name == 'cta') if name in ('cta', '') else QPushButton(text)
            button.setText(text)
            button.setObjectName(name)
            button.setCursor(Qt.PointingHandCursor)
            button.setAutoDefault(True)
            button.clicked.connect(slot)
            return button

        def _logo(self, size):
            label = QLabel()
            ratio = self.devicePixelRatioF()
            pix = QPixmap(TITLE_ICON)
            if not pix.isNull():
                pix = pix.scaled(int(size * ratio), int(size * ratio), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                pix.setDevicePixelRatio(ratio)
                label.setPixmap(pix)
            label.setFixedSize(size, size)
            label.setAlignment(Qt.AlignCenter)
            return label

        def _build(self):
            self.setStyleSheet("""
                QLabel { color: %(fg)s; background: transparent; }
                QLabel#brand { font-weight: 600; }
                QLabel#title { font-size: 32px; font-weight: 600; }
                QLabel#field { font-weight: 600; }
                QLineEdit { color: %(fg)s; background: %(fill)s; border: 1px solid %(line)s; border-radius: 8px;
                    padding: 0 12px; selection-background-color: %(solid)s; selection-color: %(on)s; }
                QLineEdit:focus { border-color: %(fg)s; }
                QPushButton { color: %(fg)s; background: %(fill)s; border: 1px solid %(line)s;
                    border-radius: 8px; padding: 0 22px; min-height: 34px; font-weight: 600; }
                QPushButton:hover, QPushButton:focus { background: %(over)s; }
                QPushButton:disabled { color: %(line)s; }
                QPushButton#cta { color: %(on)s; background: %(solid)s; border: none; border-radius: 8px;
                    min-height: 38px; min-width: 112px; }
                QPushButton#cta:hover, QPushButton#cta:focus { background: %(hover)s; }
                QPushButton#flat { background: transparent; border: none; border-radius: 8px; padding: 0; min-height: 28px; }
                QPushButton#flat:hover { background: %(over)s; }
                QPushButton#xbtn { background: transparent; border: none; border-radius: 8px; padding: 0; min-height: 28px; }
                QPushButton#xbtn:hover { background: rgba(232,72,72,170); }
                QPushButton#picker { border-radius: 8px; padding: 0 11px; min-height: 0; font-weight: 500; text-align: left; }
                QPushButton#link { background: transparent; border: none; padding: 0; min-height: 18px;
                    font-size: 13px; font-weight: 500; text-decoration: underline; }
                QProgressBar { background: %(over)s; border: none; border-radius: 3px; }
                QProgressBar::chunk { background: %(solid)s; border-radius: 3px; }
            """ % {'fg': fg, 'solid': solid, 'on': on_solid, 'hover': hover, 'line': css(fg, 90),
                   'fill': css(fg, 28), 'over': css(fg, 50)})
            outer = QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(0)
            header = QWidget()
            header.setLayoutDirection(Qt.LeftToRight)
            bar = QHBoxLayout(header)
            bar.setContentsMargins(14, 10, 12, 0)
            bar.setSpacing(8)
            bar.addWidget(self._logo(24))
            brand = self._label('brand')
            brand.setText(APP_NAME)
            bar.addWidget(brand)
            bar.addStretch(1)
            codes = [code for code, _name in LANGS]
            self.picker = Picker([name for _code, name in LANGS], codes.index(self.lang), self._set_language)
            bar.addWidget(self.picker)
            for text, slot in (('–', self.showMinimized), ('✕', self.close)):
                button = self._button('flat' if text == '–' else 'xbtn', slot, text)
                button.setFixedWidth(32)
                bar.addWidget(button)
            outer.addWidget(header)
            self.stack = QStackedWidget()
            outer.addWidget(self.stack, 1)
            self._build_setup()
            self._build_progress()
            self._build_done()
            self._build_failed()

        def _go(self, index):
            page = self.stack.widget(index)
            self.stack.setCurrentIndex(index)
            fx = QGraphicsOpacityEffect(page)
            page.setGraphicsEffect(fx)
            anim = QPropertyAnimation(fx, b'opacity', page)
            anim.setDuration(240)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.finished.connect(lambda: page.setGraphicsEffect(None))
            anim.start()

        def _page(self):
            page = QWidget()
            outer = QVBoxLayout(page)
            outer.setContentsMargins(0, 0, 0, 34)
            inner = QWidget()
            inner.setFixedWidth(800)
            box = QVBoxLayout(inner)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(0)
            outer.addWidget(inner, 1, Qt.AlignHCenter)
            self.stack.addWidget(page)
            box.addStretch(1)
            box.addWidget(self._logo(76), 0, Qt.AlignHCenter)
            box.addSpacing(18)
            return box

        def _heading(self, box):
            title, sub = self._label('title'), self._label()
            for label in (title, sub):
                label.setWordWrap(True)
                label.setAlignment(Qt.AlignCenter)
            box.addWidget(title)
            box.addSpacing(6)
            box.addWidget(sub)
            return title, sub

        def _cta(self, slot, width=214):
            button = self._button('cta', slot)
            button.setFixedSize(width + 4, 44)
            return button

        def _build_remove(self):
            box = self._page()
            self.title, self.subtitle = self._heading(box)
            box.addSpacing(26)
            self.checks = [Check(False)]
            box.addWidget(self.checks[0], 0, Qt.AlignHCenter)
            self.cancel_btn = self._button('', self.close)
            self.primary = self._cta(self._start, 180)
            self._buttons(box, self.cancel_btn, self.primary)

        def _build_setup(self):
            if remove:
                return self._build_remove()
            box = self._page()
            self.title, self.subtitle = self._heading(box)
            box.addSpacing(30)
            field = QHBoxLayout()
            field.setSpacing(4)
            field.setContentsMargins(130, 0, 128, 0)
            self.path = QLineEdit(os.path.normpath(installed or _default_dir()))
            self.path.setFixedHeight(36)
            self.path.setReadOnly(bool(installed))
            self.path.setLayoutDirection(Qt.LeftToRight)
            self.path.setCursorPosition(0)
            self.path.textChanged.connect(lambda text: self.primary.setEnabled(os.path.isabs(text.strip())))
            self.browse = self._button('', self._browse)
            self.browse.setFixedHeight(40)
            field.addWidget(self.path, 1)
            field.addWidget(self.browse)
            box.addLayout(field)
            self.browse.setVisible(not installed)
            box.addSpacing(18)
            row = QHBoxLayout()
            row.setSpacing(20)
            row.addStretch(1)
            self.checks = [Check(on) for on in (not installed, True, True)]
            for check in self.checks:
                row.addWidget(check)
            row.addStretch(1)
            box.addLayout(row)
            box.addStretch(1)
            self.primary = self._cta(self._start)
            box.addWidget(self.primary, 0, Qt.AlignHCenter)
            box.addSpacing(8)
            self.uninstall_btn = self._button('link', self._uninstall)
            box.addWidget(self.uninstall_btn, 0, Qt.AlignHCenter)

        def _build_progress(self):
            box = self._page()
            self.working, self.percent, self.status = self._label('title'), self._label('field'), self._label('muted')
            for label in (self.working, self.percent, self.status):
                label.setAlignment(Qt.AlignCenter)
            self.bar = QProgressBar()
            self.bar.setRange(0, 1000)
            self.bar.setTextVisible(False)
            self.bar.setFixedSize(540, 6)
            self.bar_anim = QPropertyAnimation(self.bar, b'value', self)
            self.bar_anim.setDuration(160)
            box.addWidget(self.working)
            box.addSpacing(24)
            box.addWidget(self.bar, 0, Qt.AlignHCenter)
            box.addSpacing(12)
            box.addWidget(self.percent)
            box.addSpacing(2)
            box.addWidget(self.status)
            box.addStretch(2)

        def _buttons(self, box, left, right):
            box.addStretch(1)
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addStretch(1)
            left.setFixedHeight(44)
            row.addWidget(left)
            row.addWidget(right)
            row.addStretch(1)
            box.addLayout(row)

        def _build_done(self):
            box = self._page()
            self.done_title, self.done_sub = self._heading(box)
            self.close_btn = self._button('', self.close)
            self.launch_btn = self._cta(self._launch, 180)
            self._buttons(box, self.close_btn, self.launch_btn)

        def _build_failed(self):
            box = self._page()
            self.failed_title, self.failed_text = self._heading(box)
            self.failed_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.quit_btn = self._button('', self.close)
            self.back_btn = self._cta(lambda: self._go(0), 160)
            self._buttons(box, self.quit_btn, self.back_btn)

        def _set_language(self, index):
            self.lang = LANGS[index][0]
            self.retranslate()

        def retranslate(self):
            self.setLayoutDirection(Qt.RightToLeft if self.lang == 'ar' else Qt.LeftToRight)
            if remove:
                for widget, key in (
                        (self.title, 'rm_title'), (self.checks[0], 'rm_data'), (self.cancel_btn, 'cancel'),
                        (self.primary, 'uninstall'), (self.working, 'removing'), (self.status, 'rm_status'),
                        (self.done_title, 'rm_done'), (self.failed_title, 'failed'), (self.quit_btn, 'close'),
                        (self.back_btn, 'back'), (self.close_btn, 'close')):
                    widget.setText(self._t(key))
                self.checks[0].updateGeometry()
                details = f"{self._t('version')} · {COMPANY}"
                self.subtitle.setText(details)
                self.done_sub.setText(details)
                return
            self.path.setLayoutDirection(Qt.LeftToRight)
            update = bool(installed)
            for widget, key in (
                    (self.title, 'update' if update else 'install'),
                    (self.browse, 'browse'),
                    (self.primary, 'go_update' if update else 'go_install'),
                    (self.uninstall_btn, 'uninstall'), (self.working, 'working'), (self.status, 'prep'),
                    (self.done_title, 'done'), (self.failed_title, 'failed'), (self.quit_btn, 'close'), (self.back_btn, 'back'), (self.close_btn, 'close'), (self.launch_btn, 'launch_app'),
                    *zip(self.checks, ('desktop', 'start', 'launch'))):
                widget.setText(self._t(key))
            for check in self.checks:
                check.updateGeometry()
            details = f"{self._t('version')} · {COMPANY}"
            self.subtitle.setText(f"{details}\n{self._t('sub_update')}" if update else details)
            self.done_sub.setText(details)
            self.uninstall_btn.setVisible(update)

        def _browse(self):
            chosen = QFileDialog.getExistingDirectory(self, self._t('location'), self.path.text())
            if chosen:
                if os.listdir(chosen) and os.path.basename(chosen) != APP_NAME:
                    chosen = os.path.join(chosen, APP_NAME)
                self.path.setText(os.path.normpath(chosen))

        def _start(self):
            self.root = '' if remove else self.path.text().strip()
            self.delete = remove and self.checks[0].isChecked()
            self.percent.setText('0%')
            self.bar_anim.stop()
            self.bar.setValue(0)
            self.status.setText(self._t('prep'))
            self.picker.setEnabled(False)
            self._go(1)
            self.worker = (Worker(_demo) if demo else Worker(uninstaller.uninstall, self.delete) if remove
                           else Worker(install, self.root, *(t.isChecked() for t in self.checks), bool(installed)))
            self.worker.progressed.connect(self._progressed)
            self.worker.finished_ok.connect(self._finished)
            self.worker.start()

        def _progressed(self, fraction, name):
            self.percent.setText(f'{int(fraction * 100)}%')
            self.bar_anim.stop()
            self.bar_anim.setStartValue(self.bar.value())
            self.bar_anim.setEndValue(int(fraction * 1000))
            self.bar_anim.start()
            short = name if len(name) <= 56 else '…' + name[-55:]
            self.status.setText(self._t('rm_status' if remove else 'extracting').replace('{name}', short))

        def _finished(self, ok, error):
            self.picker.setEnabled(True)
            if not ok:
                self.failed_text.setText(error)
                self._go(3)
                return
            self.removed = remove
            if remove and not demo:
                uninstaller._schedule(uninstaller._root(), self.delete)
            self.launch_btn.setVisible(not remove and not self.checks[2].isChecked())
            self._go(2)

        def _launch(self):
            _run_app(os.path.join(self.root, EXE_NAME))
            self.close()

        def _uninstall(self):
            exe = os.path.join(installed, 'Uninstall.exe')
            if os.path.isfile(exe):
                subprocess.Popen([exe], cwd=tempfile.gettempdir())
                self.close()

        def closeEvent(self, event):
            if self.worker and self.worker.isRunning():
                event.ignore()
            else:
                self.timer.stop()
                event.accept()

    window = Window()
    if not preview:
        window.setWindowOpacity(0.0)
    window.show()
    if not preview:
        intro = QPropertyAnimation(window, b'windowOpacity', window)
        intro.setDuration(260)
        intro.setStartValue(0.0)
        intro.setEndValue(1.0)
        intro.setEasingCurve(QEasingCurve.OutCubic)
        intro.start()
    if preview:
        window.stack.setCurrentIndex(int(_arg_value('--preview-page=') or 0))
        app.processEvents()
        window.grab().save(preview)
        return 0
    return app.exec()


def main() -> int:
    preview = _arg_value('--preview=')
    if preview:
        return run_gui(preview, _has('--uninstall-ui'))
    if _has('--demo', '--uninstall-ui'):
        return run_gui(remove=_has('--uninstall-ui'))
    if not IS_WIN:
        raise SystemExit('The PiraChest installer is Windows-only.')
    removing = os.path.basename(sys.executable).lower().startswith('uninstall')
    if not _single_instance(f"{SLUG}-{'remove' if removing else 'setup'}"):
        return 1
    if removing:
        if _has('--silent', '/s', '/quiet', '/qn'):
            return uninstaller.run_silent(_has('--delete-data', '--purge'))
        return run_gui(remove=True)
    if _has('--uninstall'):
        root = _read_install() or _arg_value('--dir=')
        exe = os.path.join(root, 'Uninstall.exe') if root else ''
        if exe and os.path.isfile(exe):
            subprocess.Popen([exe, *sys.argv[1:]], cwd=tempfile.gettempdir())
            return 0
        if root and os.path.isdir(root):
            try:
                uninstaller.uninstall(_has('--delete-data', '--purge'), root=root)
            except RuntimeError:
                return 1
            try:
                os.rmdir(root)
            except OSError:
                pass
            return 0
        return 1
    if _has('--silent', '/s', '/quiet', '/qn'):
        return run_silent()
    return run_gui()


if __name__ == '__main__':
    raise SystemExit(main())
