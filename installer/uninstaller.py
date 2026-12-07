from __future__ import annotations

import os
import shutil
import subprocess
import sys

IS_WIN = sys.platform == 'win32'
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0


def _has(*names: str) -> bool:
    lowered = {arg.lower() for arg in sys.argv[1:]}
    return any(name in lowered for name in names)


def _root() -> str:
    return os.path.dirname(os.path.abspath(sys.executable))


def _uninstall_entries(root: str) -> list[tuple[str, str]]:
    import winreg
    found = []
    base = r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as key:
            count = winreg.QueryInfoKey(key)[0]
            names = [winreg.EnumKey(key, index) for index in range(count)]
    except OSError:
        return found
    target = os.path.normcase(os.path.abspath(root))
    for name in names:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f'{base}\\{name}') as key:
                location, _ = winreg.QueryValueEx(key, 'InstallLocation')
                display, _ = winreg.QueryValueEx(key, 'DisplayName')
        except OSError:
            continue
        if os.path.normcase(os.path.abspath(str(location or ''))) == target:
            found.append((name, str(display or '')))
    return found


def _remove_shortcuts(name: str) -> None:
    paths = (
        os.path.join(os.environ.get('APPDATA', ''), 'Microsoft', 'Windows', 'Start Menu', 'Programs'),
        os.path.join(os.environ.get('USERPROFILE', ''), 'Desktop'),
    )
    for base in paths:
        link = os.path.join(base, f'{name}.lnk')
        try:
            if os.path.isfile(link):
                os.remove(link)
        except OSError:
            pass


def _cleanup(root: str, keep_data: bool, name: str) -> None:
    import winreg
    self_exe = os.path.abspath(sys.executable)
    for entry in os.listdir(root):
        path = os.path.join(root, entry)
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(self_exe):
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
    for current, dirs, _files in os.walk(root, topdown=False):
        if os.path.normcase(os.path.abspath(current)) == os.path.normcase(os.path.abspath(root)):
            continue
        rel = os.path.relpath(current, root)
        if rel.split(os.sep)[0].lower() == 'data':
            continue
        try:
            os.rmdir(current)
        except OSError:
            pass


def _remove_registry(names: list[str], display: str) -> None:
    import winreg
    base = r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
    for name in names:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f'{base}\\{name}')
        except OSError:
            pass
    run = r'Software\Microsoft\Windows\CurrentVersion\Run'
    for value in {display, 'PiraChest', 'PiraChest Canary'}:
        if not value:
            continue
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, value)
        except OSError:
            pass
    for value in ('PiraChest', 'PiraChest Canary'):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f'Software\\{value}')
        except OSError:
            pass


def _schedule(root: str, remove_all: bool) -> None:
    self_exe = os.path.abspath(sys.executable)
    command = f'ping -n 3 127.0.0.1 >nul & del /f /q "{self_exe}"'
    command += f' & rmdir /s /q "{root}"' if remove_all else f' & rmdir "{root}"'
    subprocess.Popen(['cmd.exe', '/d', '/c', command], creationflags=CREATE_NO_WINDOW | 0x00000008, close_fds=True)


def _ask(title: str, text: str) -> int:
    import ctypes
    flags = 0x00000003 | 0x00000020 | 0x00000100 | 0x00040000
    return ctypes.windll.user32.MessageBoxW(None, text, title, flags)


def main() -> int:
    if not IS_WIN:
        raise SystemExit('The PiraChest uninstaller is Windows-only.')
    root = _root()
    entries = _uninstall_entries(root)
    name = entries[0][1] if entries else os.path.splitext(os.path.basename(
        next((f for f in os.listdir(root) if f.lower().endswith('.exe') and f.lower() != 'uninstall.exe'), 'PiraChest')))[0]
    silent = _has('--silent', '/s', '/quiet', '/qn')
    delete_data = _has('--delete-data', '--purge')
    if not silent:
        choice = _ask(
            f'Uninstall {name}',
            f'Remove {name} from this PC?\n\n'
            'Yes — uninstall and delete my data folder\n'
            'No — uninstall but keep my library and settings\n'
            'Cancel — keep everything as it is',
        )
        if choice == 2:
            return 0
        if choice not in (6, 7):
            return 0
        delete_data = choice == 6
    app_exe = next((f for f in os.listdir(root) if f.lower().endswith('.exe') and f.lower() != 'uninstall.exe'), '')
    if app_exe:
        subprocess.run(['taskkill', '/f', '/im', app_exe], creationflags=CREATE_NO_WINDOW,
                       capture_output=True)
    _remove_shortcuts(name)
    _remove_registry([n for n, _ in entries], name)
    _cleanup(root, not delete_data, name)
    _schedule(root, delete_data)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
