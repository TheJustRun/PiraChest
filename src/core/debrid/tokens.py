from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import sys
import threading
from contextlib import suppress

from src.core import credentials

logger = logging.getLogger(__name__)

if sys.platform == 'win32':
    from ctypes import wintypes

    class _DataBlob(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _unprotect(data: bytes) -> bytes:
    if data.startswith(b'plain:'):
        return base64.b64decode(data[6:])
    if not data.startswith(b'dpapi:') or sys.platform != 'win32':
        raise ValueError('Unsupported token protection scheme')
    payload = data[6:]
    buffer = ctypes.create_string_buffer(payload, len(payload))
    source = _DataBlob(len(payload), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    output = _DataBlob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise OSError(ctypes.get_last_error(), 'Windows DPAPI decryption failed')
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)


def _service(provider: str) -> str:
    return f"debrid:{(provider or '').strip().lower()}"


class TokenStore:
    def __init__(self, path: str = '') -> None:
        self._path = path or os.path.join(self._default_dir(), credentials.LEGACY_TOKEN_FILE)
        self._lock = threading.RLock()
        self._migrated = False

    @staticmethod
    def _default_dir() -> str:
        try:
            from src.core.config import paths
            return paths.config_dir
        except Exception:
            return os.path.join(os.path.expanduser('~'), '.pirachest')

    @property
    def path(self) -> str:
        return self._path

    def _legacy(self) -> dict[str, dict]:
        try:
            with open(self._path, encoding='utf-8') as fh:
                providers = json.load(fh).get('providers')
        except (OSError, ValueError, AttributeError):
            return {}
        return {str(k): v for k, v in providers.items() if isinstance(v, dict)} if isinstance(providers, dict) else {}

    def _migrate(self) -> None:
        if self._migrated:
            return
        data = self._legacy()
        for key, entry in list(data.items()):
            try:
                token = _unprotect(base64.b64decode(entry['value'])).decode('utf-8')
                credentials.save_secret(_service(key), token, float(entry.get('updated') or 0) or None)
            except credentials.CredentialError:
                return
            except Exception:
                logger.warning('Could not migrate the saved %s token', key, exc_info=True)
                continue
            del data[key]
        if not data:
            with suppress(OSError):
                os.remove(self._path)
        self._migrated = True

    def get(self, provider: str) -> str:
        with self._lock:
            self._migrate()
            return credentials.load_secret(_service(provider)) or ''

    def set(self, provider: str, token: str) -> None:
        if not (provider or '').strip():
            raise ValueError('A provider key is required')
        token = (token or '').strip()
        with self._lock:
            self._migrate()
            if token:
                credentials.save_secret(_service(provider), token)
            else:
                credentials.delete(_service(provider))

    def delete(self, provider: str) -> None:
        self.set(provider, '')

    def has(self, provider: str) -> bool:
        return bool(self.get(provider))

    def providers(self) -> list[str]:
        try:
            from src.core.debrid import PROVIDER_ORDER
        except Exception:
            return []
        return sorted(p for p in PROVIDER_ORDER if self.has(p))

    def last_updated(self, provider: str) -> int:
        with self._lock:
            self._migrate()
            return int(credentials.updated(_service(provider)))


tokens = TokenStore()
