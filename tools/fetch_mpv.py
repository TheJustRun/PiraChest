from __future__ import annotations

import argparse
import ctypes.util
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / 'src' / 'vendor' / 'mpv'
RELEASE = 'https://api.github.com/repos/shinchiro/mpv-winbuild-cmake/releases/latest'
SEVENZR = 'https://www.7-zip.org/a/7zr.exe'
NAMES = {
    'win': ('libmpv-2.dll', 'mpv-2.dll', 'libmpv.dll'),
    'mac': ('libmpv.2.dylib', 'libmpv.dylib'),
    'linux': ('libmpv.so.2', 'libmpv.so.1', 'libmpv.so'),
}


def arch(machine: str | None = None) -> str:
    m = (machine or platform.machine()).lower()
    if m in ('amd64', 'x86_64', 'x64'):
        return 'x64'
    if m in ('arm64', 'aarch64'):
        return 'arm64'
    raise SystemExit(f'unsupported architecture: {m}')


def platform_key() -> str:
    if sys.platform == 'win32':
        return f'win-{arch()}'
    if sys.platform == 'darwin':
        return f'mac-{arch()}'
    return f'linux-{arch()}'


def family(target: str) -> str:
    return target.split('-', 1)[0]


def names_for(target: str) -> tuple[str, ...]:
    return NAMES[family(target)]


def dest_dir(target: str) -> Path:
    return VENDOR / target


def download(url: str, dest: Path) -> Path:
    print(f'download {url}')
    req = urllib.request.Request(url, headers={'User-Agent': 'PiraChest-fetch-mpv'})
    with urllib.request.urlopen(req, timeout=120) as src, open(dest, 'wb') as out:
        shutil.copyfileobj(src, out)
    return dest


def seven_zip(work: Path) -> str:
    for name in ('7z', '7za', '7zr'):
        found = shutil.which(name)
        if found:
            return found
    if sys.platform == 'win32':
        exe = work / '7zr.exe'
        if not exe.exists():
            download(SEVENZR, exe)
        return str(exe)
    try:
        import py7zr
    except ImportError:
        raise SystemExit('7z is required to extract .7z archives')
    return ''


def extract_7z(archive: Path, work: Path) -> Path:
    out = work / 'mpv'
    out.mkdir(parents=True, exist_ok=True)
    exe = seven_zip(work)
    if exe:
        subprocess.run([exe, 'x', str(archive), f'-o{out}', '-y'],
                       check=True, stdout=subprocess.DEVNULL)
    else:
        import py7zr
        with py7zr.SevenZipFile(archive) as zf:
            zf.extractall(out)
    return out


def extract(archive: Path, work: Path) -> Path:
    if archive.suffix.lower() == '.7z':
        return extract_7z(archive, work)
    out = work / 'mpv'
    out.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(out)
    elif tarfile.is_tarfile(archive):
        with tarfile.open(archive) as tf:
            tf.extractall(out)
    else:
        raise SystemExit(f'unsupported archive: {archive}')
    return out


def find_lib(root: Path, target: str) -> Path:
    for name in names_for(target):
        found = next(root.rglob(name), None)
        if found:
            return found
    raise SystemExit(f'{names_for(target)[0]} not found in archive')


def system_lib(target: str) -> Path:
    found = ctypes.util.find_library('mpv')
    candidates = [found] if found else []
    candidates += [
        '/usr/lib/libmpv.so.2', '/usr/local/lib/libmpv.so.2', '/usr/lib64/libmpv.so.2',
        '/opt/homebrew/lib/libmpv.2.dylib', '/opt/homebrew/lib/libmpv.dylib',
        '/usr/local/lib/libmpv.2.dylib', '/usr/local/lib/libmpv.dylib',
    ]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if path.is_file():
            return path.resolve()
    raise SystemExit('libmpv not found; install mpv/libmpv or pass --archive')


def windows_asset(target: str) -> str:
    tag = 'x86_64' if arch(target.split('-', 1)[1]) == 'x64' else 'aarch64'
    with urllib.request.urlopen(RELEASE, timeout=60) as resp:
        release = json.load(resp)
    for asset in release.get('assets', []):
        name = asset.get('name', '')
        if name.startswith(f'mpv-dev-{tag}') and name.endswith('.7z'):
            return asset['browser_download_url']
    raise SystemExit(f'no mpv-dev-{tag} build in the latest release')


def install(source: Path, target: str) -> Path:
    dest = dest_dir(target)
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / names_for(target)[0]
    if source.resolve() != path.resolve():
        shutil.copy2(source, path)
    print(f'installed {path} ({path.stat().st_size:,} bytes)')
    return path


def resolve(target: str) -> Path | None:
    env = os.environ.get('PIRACHEST_MPV_LIB')
    if env and Path(env).is_file():
        return Path(env)
    for name in names_for(target):
        path = dest_dir(target) / name
        if path.is_file():
            return path
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--platform', help='win-x64, win-arm64, linux-x64, linux-arm64, mac-x64, mac-arm64')
    parser.add_argument('--archive', help='local path or URL to a libmpv archive')
    args = parser.parse_args()

    target = args.platform or platform_key()
    existing = resolve(target)
    if existing and not args.force:
        print(f'present {existing} ({existing.stat().st_size:,} bytes)')
        if args.check:
            sys.path.insert(0, str(ROOT))
            from src.core.playback import libmpv_path
            print(f'resolved {libmpv_path()}')
        return 0

    with tempfile.TemporaryDirectory(prefix='pirachest-mpv-') as tmp:
        work = Path(tmp)
        if args.archive:
            archive = (download(args.archive, work / 'archive')
                       if args.archive.startswith(('http://', 'https://'))
                       else Path(args.archive))
            source = find_lib(extract(archive, work), target)
        elif family(target) == 'win':
            source = find_lib(extract(download(windows_asset(target), work / 'mpv.7z'), work), target)
        else:
            source = system_lib(target)
        path = install(source, target)

    if args.check:
        sys.path.insert(0, str(ROOT))
        from src.core.playback import libmpv_path
        print(f'resolved {libmpv_path()}')
    print(f'ok {path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
