from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Iterable
from uuid import uuid4

from src.core.debrid.archive import extract_archive as _safe_extract

logger = logging.getLogger(__name__)

ARCHIVE_SUFFIXES = (".zip", ".7z", ".rar", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")


def _merge_dir(source: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for entry in list(source.iterdir()):
        destination = target / entry.name
        if entry.is_symlink() or destination.is_symlink():
            continue
        if entry.is_dir() and not entry.is_symlink():
            _merge_dir(entry, destination)
        else:
            if destination.is_dir():
                shutil.rmtree(destination)
            os.replace(entry, destination)


def _commit(temp: Path, final: Path) -> None:
    entries = list(temp.iterdir())
    if not entries:
        return
    if len(entries) == 1 and entries[0].is_dir() and not entries[0].is_symlink():
        source = entries[0]
        if final.exists():
            _merge_dir(source, final)
        else:
            os.replace(source, final)
        return
    final.mkdir(parents=True, exist_ok=True)
    for entry in entries:
        destination = final / entry.name
        if entry.is_symlink() or destination.is_symlink():
            continue
        if entry.is_dir() and not entry.is_symlink():
            _merge_dir(entry, destination)
        else:
            if destination.is_dir():
                shutil.rmtree(destination)
            os.replace(entry, destination)


def extract_archive(archive: Path) -> bool:
    if not archive.is_file() or not archive.name.lower().endswith(ARCHIVE_SUFFIXES):
        return False
    stem = archive.stem
    for suffix in sorted(ARCHIVE_SUFFIXES, key=len, reverse=True):
        if archive.name.lower().endswith(suffix):
            stem = archive.name[:-len(suffix)]
            break
    final = archive.parent / stem
    if final.exists() and not final.is_dir():
        final = archive.parent / f"{stem} (extracted)"
    temp = archive.parent / f".{stem}.extracting-{uuid4().hex}"
    try:
        temp.mkdir()
        if not _safe_extract(str(archive), str(temp)):
            return False
        _commit(temp, final)
        logger.info("Extracted ROM archive %s to %s", archive, final)
        return True
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def extract_rom_archives(paths: Iterable[str]) -> int:
    extracted = 0
    for raw in dict.fromkeys(str(path) for path in paths if path):
        archive = Path(raw)
        try:
            if extract_archive(archive):
                extracted += 1
        except Exception as exc:
            logger.warning("Could not extract ROM archive %s: %s", archive, exc)
    return extracted
