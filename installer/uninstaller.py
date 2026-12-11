from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

IS_WIN = sys.platform == 'win32'
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0


def _app_name() -> str:
    here = getattr(sys, '_MEIPASS', '') or os.path.dirname(os.path.abspath(__file__))
    try:
        with open(os.path.join(here, 'installer_meta.json'), encoding='utf-8-sig') as fh:
            return str(json.load(fh).get('app_name') or '')
    except (OSError, ValueError):
        return ''


def _has(*names: str) -> bool:
    lowered = {arg.lower() for arg in sys.argv[1:]}
    return any(name in lowered for name in names)


def _root() -> str:
    return os.path.dirname(os.path.abspath(sys.executable))


def _paths(root: str) -> set[str]:
    root = os.path.normcase(os.path.abspath(root))
    names = set()
    try:
        entries = os.listdir(root)
    except OSError:
        entries = []
    for entry in entries:
        if entry.lower().endswith('.exe') and entry.lower() != 'uninstall.exe':
            names.add(os.path.splitext(entry)[0].strip().lower())
    app = _app_name().strip().lower()
    if app:
        names.add(app)
    if not names:
        names.update({'pirachest', 'pirachest canary'})
    return names


def _under(value: str, root: str) -> bool:
    if not value:
        return False
    text = str(value).split(',')[0].strip().strip('"')
    if not text:
        return False
    path = os.path.normcase(os.path.abspath(text))
    base = os.path.normcase(os.path.abspath(root))
    return path == base or path.startswith(base + os.sep)


def _uninstall_entries(root: str) -> list[tuple[int, str, str]]:
    import winreg
    found = []
    names = _paths(root)
    base = r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, base, 0, winreg.KEY_READ) as key:
                count = winreg.QueryInfoKey(key)[0]
                subs = [winreg.EnumKey(key, index) for index in range(count)]
        except OSError:
            continue
        for sub in subs:
            try:
                with winreg.OpenKey(hive, f'{base}\\{sub}', 0, winreg.KEY_READ) as key:
                    location = str(winreg.QueryValueEx(key, 'InstallLocation')[0] or '')
                    display = str(winreg.QueryValueEx(key, 'DisplayName')[0] or '')
                    try:
                        uninstall = str(winreg.QueryValueEx(key, 'UninstallString')[0] or '')
                    except OSError:
                        uninstall = ''
                    try:
                        icon = str(winreg.QueryValueEx(key, 'DisplayIcon')[0] or '')
                    except OSError:
                        icon = ''
                    try:
                        quiet = str(winreg.QueryValueEx(key, 'QuietUninstallString')[0] or '')
                    except OSError:
                        quiet = ''
            except OSError:
                continue
            same_location = bool(location) and os.path.normcase(os.path.abspath(location)) == os.path.normcase(os.path.abspath(root))
            linked = any(_under(value, root) for value in (uninstall, quiet, icon))
            if same_location or linked or display.strip().lower() in names:
                found.append((hive, sub, display))
    return found


def _remove_shortcuts(names: set[str]) -> None:
    locations = (
        os.path.join(os.environ.get('APPDATA', ''), 'Microsoft', 'Windows', 'Start Menu', 'Programs'),
        os.path.join(os.environ.get('USERPROFILE', ''), 'Desktop'),
        os.path.join(os.environ.get('PUBLIC', ''), 'Desktop'),
    )
    for base in locations:
        for name in names:
            link = os.path.join(base, f'{name}.lnk')
            try:
                if os.path.isfile(link):
                    os.remove(link)
            except OSError:
                pass


def _cleanup(root: str, keep_data: bool) -> None:
    if not os.path.isdir(root):
        return
    self_exe = os.path.normcase(os.path.abspath(sys.executable))
    for entry in os.listdir(root):
        path = os.path.join(root, entry)
        if os.path.normcase(os.path.abspath(path)) == self_exe:
            continue
        if keep_data and entry.lower() == 'data':
            continue
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                os.remove(path)
        except OSError:
            pass
    if not keep_data:
        return
    for current, _dirs, _files in os.walk(root, topdown=False):
        if os.path.normcase(os.path.abspath(current)) == os.path.normcase(os.path.abspath(root)):
            continue
        if os.path.relpath(current, root).split(os.sep)[0].lower() == 'data':
            continue
        try:
            os.rmdir(current)
        except OSError:
            pass


def _remove_registry(entries: list[tuple[int, str, str]], names: set[str], keep_settings: bool) -> None:
    import winreg
    base = r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
    for hive, sub, _display in entries:
        try:
            with winreg.OpenKey(hive, base, 0, winreg.KEY_READ | winreg.KEY_WRITE) as parent:
                winreg.DeleteKey(parent, sub)
        except OSError:
            pass
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for value in names:
            try:
                with winreg.OpenKey(hive, r'Software\Microsoft\Windows\CurrentVersion\Run', 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, value)
            except OSError:
                pass
            if keep_settings:
                continue
            try:
                winreg.DeleteKey(hive, f'Software\\{value}')
            except OSError:
                pass


def _schedule(root: str, remove_all: bool) -> None:
    self_exe = os.path.abspath(sys.executable)
    command = f'ping -n 3 127.0.0.1 >nul & del /f /q "{self_exe}"'
    command += f' & rmdir /s /q "{root}"' if remove_all else f' & rmdir "{root}"'
    subprocess.Popen(['cmd.exe', '/d', '/c', command], creationflags=CREATE_NO_WINDOW, close_fds=True)


def uninstall(delete_data: bool, progress=None, root: str = '') -> None:
    root = os.path.abspath(root or _root())
    entries = _uninstall_entries(root)
    names = _paths(root)
    for _hive, _sub, display in entries:
        if display.strip():
            names.add(display.strip())
    exes = []
    try:
        exes = [f for f in os.listdir(root) if f.lower().endswith('.exe') and f.lower() != 'uninstall.exe']
    except OSError:
        pass
    app_exe = exes[0] if exes else ''

    def kill():
        if app_exe:
            subprocess.run(['taskkill', '/f', '/im', app_exe], creationflags=CREATE_NO_WINDOW, capture_output=True)

    steps = (kill, lambda: _remove_shortcuts(names),
             lambda: _remove_registry(entries, names, not delete_data),
             lambda: _cleanup(root, not delete_data))
    for index, step in enumerate(steps, 1):
        step()
        if progress:
            progress(index, len(steps), '')


def run_silent(delete_data: bool, root: str = '') -> int:
    target = os.path.abspath(root or _root())
    uninstall(delete_data, root=target)
    _schedule(target, delete_data)
    return 0
