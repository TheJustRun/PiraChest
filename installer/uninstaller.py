from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid

IS_WIN = sys.platform == 'win32'
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
UNINSTALL_BASE = r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'

FOLDER_DESKTOP = 'B4BFCC3A-DB2C-424C-B029-7FE99A87C641'
FOLDER_PROGRAMS = 'A77F5D77-2E2B-44C3-A6A2-ABA601054A51'
FOLDER_COMMON_DESKTOP = 'C4AA340D-F20F-4863-AFEF-F87EF2E6BA25'
FOLDER_COMMON_PROGRAMS = '0139D44E-6AFE-49F2-8690-3DAFCAE6FFB8'

_SCHEDULED = False
_META_CACHE: dict | None = None


def known_folder(folder_id: str, fallback: str = '') -> str:
    if not IS_WIN:
        return fallback
    try:
        import ctypes
        from ctypes import wintypes
        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
        shell32.SHGetKnownFolderPath.argtypes = [ctypes.c_char_p, wintypes.DWORD, wintypes.HANDLE,
                                                 ctypes.POINTER(ctypes.c_void_p)]
        shell32.SHGetKnownFolderPath.restype = ctypes.HRESULT
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        pointer = ctypes.c_void_p()
        shell32.SHGetKnownFolderPath(uuid.UUID(folder_id).bytes_le, 0, None, ctypes.byref(pointer))
        try:
            return ctypes.wstring_at(pointer.value) or fallback
        finally:
            ole32.CoTaskMemFree(pointer)
    except Exception:
        return fallback


def _meta() -> dict:
    global _META_CACHE
    if _META_CACHE is None:
        here = getattr(sys, '_MEIPASS', '') or os.path.dirname(os.path.abspath(__file__))
        try:
            with open(os.path.join(here, 'installer_meta.json'), encoding='utf-8-sig') as fh:
                data = json.load(fh)
            _META_CACHE = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _META_CACHE = {}
    return _META_CACHE


def _app_name() -> str:
    return str(_meta().get('app_name') or '')


def _has(*names: str) -> bool:
    lowered = {arg.lower() for arg in sys.argv[1:]}
    return any(name in lowered for name in names)


def _root() -> str:
    return os.path.dirname(os.path.abspath(sys.executable))


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _app_exes(root: str) -> list[str]:
    try:
        entries = os.listdir(root)
    except OSError:
        return []
    return [e for e in entries if e.lower().endswith('.exe') and e.lower() != 'uninstall.exe'
            and os.path.isfile(os.path.join(root, e))]


def _paths(root: str) -> set[str]:
    names = {os.path.splitext(e)[0].strip().lower() for e in _app_exes(root)}
    app = _app_name().strip().lower()
    if app:
        names.add(app)
    if not names:
        names.update({'pirachest', 'pirachest canary'})
    names.discard('')
    return names


def _parse_path(value: str) -> str:
    text = str(value or '').strip()
    if text.startswith('"'):
        end = text.find('"', 1)
        return text[1:end] if end > 0 else text[1:]
    return text.split(',')[0].strip()


def _under(value: str, root: str) -> bool:
    text = _parse_path(value)
    if not text:
        return False
    path, base = _norm(text), _norm(root)
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


def is_protected(root: str) -> bool:
    base = _norm(root)
    if os.path.dirname(base) == base:
        return True
    protected = set()
    for var in ('USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'PROGRAMFILES', 'PROGRAMFILES(X86)',
                'PROGRAMW6432', 'PROGRAMDATA', 'SYSTEMROOT', 'WINDIR', 'PUBLIC', 'TEMP', 'TMP'):
        value = os.environ.get(var)
        if value:
            protected.add(_norm(value))
    home = os.environ.get('USERPROFILE')
    if home:
        for sub in ('Desktop', 'Documents', 'Downloads', 'Music', 'Pictures', 'Videos', 'OneDrive'):
            protected.add(_norm(os.path.join(home, sub)))
    local = os.environ.get('LOCALAPPDATA')
    if local:
        protected.add(_norm(os.path.join(local, 'Programs')))
    for folder in (FOLDER_DESKTOP, FOLDER_PROGRAMS):
        path = known_folder(folder)
        if path:
            protected.add(_norm(path))
    prefix = base.rstrip(os.sep) + os.sep
    return any((p + os.sep).startswith(prefix) for p in protected)


def _read(key, name: str) -> str:
    import winreg
    try:
        return str(winreg.QueryValueEx(key, name)[0] or '')
    except OSError:
        return ''


def _uninstall_entries(root: str, strict: bool = False) -> list[tuple[int, str, str]]:
    import winreg
    found = []
    names = _paths(root)
    base_root = _norm(root)
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, UNINSTALL_BASE, 0, winreg.KEY_READ) as key:
                count = winreg.QueryInfoKey(key)[0]
                subs = [winreg.EnumKey(key, index) for index in range(count)]
        except OSError:
            continue
        for sub in subs:
            try:
                with winreg.OpenKey(hive, f'{UNINSTALL_BASE}\\{sub}', 0, winreg.KEY_READ) as key:
                    location = _read(key, 'InstallLocation')
                    display = _read(key, 'DisplayName')
                    values = [_read(key, n) for n in ('UninstallString', 'QuietUninstallString', 'DisplayIcon')]
            except OSError:
                continue
            same_location = bool(location) and _norm(location.strip('"')) == base_root
            linked = any(_under(value, root) for value in values)
            by_name = not strict and display.strip().lower() in names
            if same_location or linked or by_name:
                found.append((hive, sub, display))
    return found


def _delete_tree(hive: int, path: str) -> bool:
    import winreg
    try:
        with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                if not _delete_tree(hive, f'{path}\\{child}'):
                    return False
        winreg.DeleteKey(hive, path)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def _remove_shortcuts(names: set[str]) -> None:
    env = os.environ.get
    programs = {
        known_folder(FOLDER_PROGRAMS, os.path.join(env('APPDATA', ''), 'Microsoft', 'Windows', 'Start Menu', 'Programs')),
        known_folder(FOLDER_COMMON_PROGRAMS),
    }
    desktops = {
        known_folder(FOLDER_DESKTOP, os.path.join(env('USERPROFILE', ''), 'Desktop')),
        known_folder(FOLDER_COMMON_DESKTOP, os.path.join(env('PUBLIC', ''), 'Desktop')),
        os.path.join(env('USERPROFILE', ''), 'Desktop'),
    }
    for base in (programs | desktops) - {''}:
        for name in names:
            try:
                os.remove(os.path.join(base, f'{name}.lnk'))
            except OSError:
                pass
    for base in programs - {''}:
        for name in names:
            folder = os.path.join(base, name)
            try:
                os.remove(os.path.join(folder, f'{name}.lnk'))
            except OSError:
                pass
            try:
                os.rmdir(folder)
            except OSError:
                pass


def _chmod_retry(func, path, _exc) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def _rmtree(path: str) -> None:
    kwargs = {'onexc': _chmod_retry} if sys.version_info >= (3, 12) else {'onerror': _chmod_retry}
    shutil.rmtree(path, **kwargs)


def _cleanup_once(root: str, keep_data: bool) -> None:
    self_exe = _norm(sys.executable)
    for entry in os.listdir(root):
        path = os.path.join(root, entry)
        if _norm(path) == self_exe:
            continue
        if keep_data and entry.lower() == 'data':
            continue
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                _rmtree(path)
            else:
                try:
                    os.remove(path)
                except PermissionError:
                    os.chmod(path, stat.S_IWRITE)
                    os.remove(path)
        except OSError:
            pass
    if not keep_data:
        return
    for current, _dirs, _files in os.walk(root, topdown=False):
        if _norm(current) == _norm(root):
            continue
        if os.path.relpath(current, root).split(os.sep)[0].lower() == 'data':
            continue
        try:
            os.rmdir(current)
        except OSError:
            pass


def _leftovers(root: str, keep_data: bool) -> bool:
    self_exe = _norm(sys.executable)
    try:
        for entry in os.listdir(root):
            if _norm(os.path.join(root, entry)) == self_exe:
                continue
            if keep_data and entry.lower() == 'data':
                continue
            return True
    except OSError:
        pass
    return False


def _cleanup(root: str, keep_data: bool, attempts: int = 6) -> None:
    if not os.path.isdir(root):
        return
    for attempt in range(attempts):
        _cleanup_once(root, keep_data)
        if not _leftovers(root, keep_data):
            return
        time.sleep(0.5 * (attempt + 1))


def _remove_registry(entries: list[tuple[int, str, str]], names: set[str], keep_settings: bool) -> None:
    import winreg
    for hive, sub, _display in entries:
        _delete_tree(hive, f'{UNINSTALL_BASE}\\{sub}')
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for value in names:
            try:
                with winreg.OpenKey(hive, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, value)
            except OSError:
                pass
            if not keep_settings:
                _delete_tree(hive, f'Software\\{value}')


def _kill(root: str) -> None:
    exe_name = str(_meta().get('exe_name') or '')
    targets = {exe_name} if exe_name else set(_app_exes(root))
    targets.discard('')
    for exe in targets:
        subprocess.run(['taskkill', '/f', '/t', '/im', exe], creationflags=CREATE_NO_WINDOW, capture_output=True)
    if targets:
        time.sleep(0.6)


def _check_root(root: str) -> None:
    if is_protected(root):
        raise RuntimeError(f'Refusing to remove "{root}": it is a system or personal folder.')
    exe_name = str(_meta().get('exe_name') or '')
    has_exe = os.path.isfile(os.path.join(root, exe_name)) if exe_name else bool(_app_exes(root))
    if not has_exe and not _uninstall_entries(root, strict=True):
        raise RuntimeError(f'"{root}" does not look like an installation folder. Nothing was removed.')


def _schedule(root: str, remove_all: bool) -> None:
    global _SCHEDULED
    if _SCHEDULED or not IS_WIN:
        return
    _SCHEDULED = True
    exe = os.path.abspath(sys.executable)
    root = os.path.abspath(root)
    remove = f'rmdir /s /q "{root}"' if remove_all else f'rmdir "{root}"'
    loop = (f'for /l %i in (1,1,300) do @if exist "{exe}" '
            f'(del /f /q "{exe}" >nul 2>&1 & if exist "{exe}" ping -n 2 127.0.0.1 >nul)')
    command = f'({loop}) & {remove} >nul 2>&1'
    subprocess.Popen(f'cmd.exe /d /s /c "{command}"', cwd=tempfile.gettempdir(),
                     creationflags=CREATE_NO_WINDOW, close_fds=True)


def uninstall(delete_data: bool, progress=None, root: str = '') -> None:
    try:
        os.chdir(tempfile.gettempdir())
    except OSError:
        pass
    root = os.path.abspath(root or _root())
    _check_root(root)
    entries = _uninstall_entries(root)
    names = _paths(root)
    for _hive, _sub, display in entries:
        if display.strip():
            names.add(display.strip())

    steps = (lambda: _kill(root),
             lambda: _remove_shortcuts(names),
             lambda: _remove_registry(entries, names, not delete_data),
             lambda: _cleanup(root, not delete_data))
    for index, step in enumerate(steps, 1):
        step()
        if progress:
            progress(index, len(steps), '')


def run_silent(delete_data: bool, root: str = '') -> int:
    target = os.path.abspath(root or _root())
    try:
        uninstall(delete_data, root=target)
    except RuntimeError:
        return 1
    _schedule(target, delete_data)
    return 0
