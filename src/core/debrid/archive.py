from __future__ import annotations

import bz2
import gzip
import logging
import lzma
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
import zipfile
from typing import Callable, Optional

def _tr(key: str, **kw) -> str:
    from src.core.translations import tr
    return tr(key, **kw)


logger = logging.getLogger(__name__)

_ARCHIVE_SUFFIXES = (".rar", ".zip", ".7z", ".tar", ".tgz", ".gz", ".bz2", ".xz")
_ARCHIVE_TIMEOUT = 900
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_MAX_ENTRIES = 100_000
_OPENERS = {".gz": gzip.open, ".bz2": bz2.open, ".xz": lzma.open}


class ArchiveError(Exception):
    pass


class _UnsafeArchive(ArchiveError):
    pass


def looks_like_archive(path: str) -> bool:
    name = str(path or "").split("?", 1)[0].strip().lower()
    return name.endswith(_ARCHIVE_SUFFIXES)


def _suffix(path: str) -> str:
    name = str(path or "").split("?", 1)[0].strip().lower()
    for double in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if name.endswith(double):
            return double
    return os.path.splitext(name)[1]


def _safe_member(name: str) -> str:
    path = str(name or "").replace("\\", "/")
    if not path or path.startswith("/") or path.startswith("../") or "/../" in path or path == "..":
        raise _UnsafeArchive(_tr("archive.err.unsafe_path", name=name))
    if os.path.splitdrive(path)[0]:
        raise _UnsafeArchive(_tr("archive.err.unsafe_path", name=name))
    parts = [part for part in path.split("/") if part and part != "."]
    if not parts or any(":" in part or not part.rstrip(". ") or any(ord(c) < 32 for c in part) for part in parts):
        raise _UnsafeArchive(_tr("archive.err.unsafe_path", name=name))
    return os.path.join(*parts)


def _check_limits(count: int, size: int, dest: str) -> None:
    if count > _MAX_ENTRIES or size > shutil.disk_usage(dest).free:
        raise _UnsafeArchive(_tr("archive.err.too_large"))


def _zip_extract(path: str, dest: str) -> list[str]:
    out: list[str] = []
    try:
        with zipfile.ZipFile(path) as archive:
            members = [member for member in archive.infolist() if not member.is_dir()]
            _check_limits(len(members), sum(member.file_size for member in members), dest)
            for member in members:
                target = os.path.join(dest, _safe_member(member.filename))
                try:
                    inside = os.path.commonpath([os.path.abspath(dest), os.path.abspath(target)])
                except ValueError as exc:
                    raise _UnsafeArchive(_tr("archive.err.unsafe_path", name=member.filename)) from exc
                if inside != os.path.abspath(dest):
                    raise _UnsafeArchive(_tr("archive.err.unsafe_path", name=member.filename))
            for member in members:
                target = os.path.join(dest, _safe_member(member.filename))
                os.makedirs(os.path.dirname(target) or dest, exist_ok=True)
                with archive.open(member) as source, open(target, "wb") as handle:
                    shutil.copyfileobj(source, handle)
                out.append(target)
    except ArchiveError:
        raise
    except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
        raise ArchiveError(_tr("archive.err.extract", name=os.path.basename(path), error=exc)) from exc
    return out


def _tar_extract(path: str, dest: str, cancel: Optional[Callable[[], bool]]) -> list[str]:
    out: list[str] = []
    try:
        with tarfile.open(path, "r:*") as archive:
            members = archive.getmembers()
            _check_limits(len(members), sum(member.size for member in members), dest)
            for member in members:
                if not (member.isfile() or member.isdir()):
                    raise _UnsafeArchive(_tr("archive.err.link_named", name=member.name))
                if member.name.strip("./"):
                    _safe_member(member.name)
            for member in members:
                if cancel is not None and cancel():
                    raise InterruptedError("cancelled")
                archive.extract(member, dest, filter="data")
                if member.isfile():
                    out.append(os.path.join(dest, _safe_member(member.name)))
    except (ArchiveError, InterruptedError):
        raise
    except (OSError, tarfile.TarError) as exc:
        raise ArchiveError(_tr("archive.err.extract", name=os.path.basename(path), error=exc)) from exc
    return out


def _single_extract(path: str, dest: str, suffix: str, cancel: Optional[Callable[[], bool]]) -> list[str]:
    name = os.path.basename(path)[:-len(suffix)] or "extracted"
    target = os.path.join(dest, _safe_member(name))
    limit, written = shutil.disk_usage(dest).free, 0
    try:
        with _OPENERS[suffix](path, "rb") as source, open(target, "wb") as handle:
            while chunk := source.read(1 << 20):
                if cancel is not None and cancel():
                    raise InterruptedError("cancelled")
                written += len(chunk)
                if written > limit:
                    raise _UnsafeArchive(_tr("archive.err.too_large"))
                handle.write(chunk)
    except (ArchiveError, InterruptedError):
        raise
    except (OSError, EOFError, lzma.LZMAError) as exc:
        raise ArchiveError(_tr("archive.err.extract", name=os.path.basename(path), error=exc)) from exc
    return [target]


def _tool_candidates(suffix: str) -> list[tuple[str, str]]:
    names = ["7z", "7zz"] + (["unrar"] if suffix == ".rar" else []) + ["tar"]
    candidates: list[tuple[str, str]] = []
    for name in names:
        found = shutil.which(name)
        if found:
            candidates.append((name, found))
    if os.name == "nt":
        roots = [os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
        for root in roots:
            for name, relative in (
                ("7z", r"7-Zip\7z.exe"),
                ("7zz", r"7-Zip\7zz.exe"),
                ("unrar", r"WinRAR\UnRAR.exe"),
            ):
                if name not in names:
                    continue
                path = os.path.join(root, relative)
                if os.path.isfile(path) and all(existing != path for _kind, existing in candidates):
                    candidates.append((name, path))
    return candidates


def _listing(args: list[str]) -> list[str]:
    try:
        proc = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=120, creationflags=_CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise ArchiveError(_tr("archive.err.list_timeout")) from exc
    if proc.returncode != 0:
        raise ArchiveError(_tr("archive.err.list_failed"))
    return proc.stdout.splitlines()


def _inspect(kind: str, tool: str, path: str, dest: str) -> None:
    names: list[str] = []
    size = 0
    linked = False
    if kind in ("7z", "7zz"):
        lines = _listing([tool, "l", "-slt", "-sccUTF-8", "-p-", "--", path])
        if "----------" not in lines:
            raise ArchiveError(_tr("archive.err.listing_unreadable"))
        for line in lines[lines.index("----------") + 1:]:
            key, _, value = line.partition(" = ")
            if key == "Path":
                names.append(value)
            elif key == "Size" and value.isdigit():
                size += int(value)
            elif key in ("Symbolic Link", "Hard Link") and value:
                linked = True
            elif key == "Attributes" and any(part.startswith("l") and len(part) == 10 for part in value.split()):
                linked = True
    elif kind == "unrar":
        for line in _listing([tool, "lt", "-p-", "--", path]):
            key, _, value = line.strip().partition(": ")
            if key == "Name":
                names.append(value)
            elif key == "Size" and value.isdigit():
                size += int(value)
            elif key == "Type" and value not in ("File", "Directory"):
                linked = True
    else:
        names = _listing([tool, "-tf", path])
        linked = any(line[:1] not in ("-", "d") for line in _listing([tool, "-tvf", path]) if line)
    if linked:
        raise _UnsafeArchive(_tr("archive.err.link"))
    if not names:
        raise ArchiveError(_tr("archive.err.listing_empty"))
    for name in names:
        if name.strip("./\\"):
            _safe_member(name)
    _check_limits(len(names), size, dest)


def _command(kind: str, tool: str, path: str, dest: str) -> list[str]:
    if kind in ("7z", "7zz"):
        return [tool, "x", "-y", "-p-", f"-o{dest}", "--", path]
    if kind == "unrar":
        return [tool, "x", "-o+", "-y", "-p-", "--", path, dest + os.sep]
    return [tool, "-xf", path, "-C", dest]


def _files_under(root: str) -> set[str]:
    found: set[str] = set()
    for base, _dirs, names in os.walk(root):
        for name in names:
            found.add(os.path.abspath(os.path.join(base, name)))
    return found


def _run_tool(args: list[str], dest: str, *, timeout: float, cancel: Optional[Callable[[], bool]]) -> None:
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as errors:
        proc = subprocess.Popen(
            args, cwd=dest, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, text=True,
            creationflags=_CREATE_NO_WINDOW,
        )
        deadline = time.monotonic() + max(5.0, float(timeout))
        try:
            while proc.poll() is None:
                if cancel is not None and cancel():
                    proc.kill()
                    proc.wait()
                    raise InterruptedError("cancelled")
                if time.monotonic() >= deadline:
                    proc.kill()
                    proc.wait()
                    raise ArchiveError(_tr("archive.err.extract_timeout"))
                time.sleep(0.1)
            proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if proc.returncode != 0:
            errors.seek(0)
            message = errors.read().strip().splitlines()
            raise ArchiveError(message[-1][:400] if message else _tr("archive.err.extractor_failed"))


def _reject_links(dest: str) -> None:
    root = os.path.realpath(dest)
    bad = False
    for base, dirs, names in os.walk(dest):
        for name in dirs + names:
            full = os.path.join(base, name)
            if os.path.islink(full):
                os.unlink(full)
                bad = True
            elif os.path.commonpath([root, os.path.realpath(full)]) != root:
                bad = True
    if bad:
        raise _UnsafeArchive(_tr("archive.err.escaped"))


def extract_archive(path: str, dest: str, *, timeout: float = _ARCHIVE_TIMEOUT,
                    cancel: Optional[Callable[[], bool]] = None) -> list[str]:
    if not os.path.isfile(path):
        raise ArchiveError(_tr("archive.err.not_found", path=path))
    path, dest = os.path.abspath(path), os.path.abspath(dest)
    os.makedirs(dest, exist_ok=True)
    suffix = _suffix(path)
    if suffix in (".tar", ".tgz", ".tar.gz", ".tar.bz2", ".tar.xz"):
        return _tar_extract(path, dest, cancel)
    if suffix in _OPENERS:
        return _single_extract(path, dest, suffix, cancel)
    if suffix == ".zip":
        try:
            return _zip_extract(path, dest)
        except _UnsafeArchive:
            raise
        except ArchiveError as exc:
            logger.debug("Python zip extraction failed for %s: %s", path, exc)
    errors: list[str] = []
    before = _files_under(dest)
    for kind, tool in _tool_candidates(suffix):
        if cancel is not None and cancel():
            raise InterruptedError("cancelled")
        try:
            _inspect(kind, tool, path, dest)
            _run_tool(_command(kind, tool, path, dest), dest, timeout=timeout, cancel=cancel)
            _reject_links(dest)
        except (InterruptedError, _UnsafeArchive):
            raise
        except (OSError, ArchiveError) as exc:
            errors.append(f"{kind}: {exc}")
            continue
        after = _files_under(dest)
        extracted = sorted(after - before)
        if extracted:
            return extracted
        errors.append(_tr("archive.err.no_files", kind=kind))
    detail = "; ".join(errors) if errors else _tr("archive.err.no_extractor")
    raise ArchiveError(_tr("archive.err.extract_detail", name=os.path.basename(path), detail=detail))


__all__ = ["ArchiveError", "extract_archive", "looks_like_archive"]
