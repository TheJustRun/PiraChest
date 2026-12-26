from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time
from contextlib import suppress
from typing import Callable

logger = logging.getLogger(__name__)

_MAGIC = b'PCV1'
_NONCE = 12
_VAULT = 'credentials.vault'
_KEY = 'credentials.key'
_KR_SERVICE = 'PiraChest:vault'
_KR_USER = '__vault_key__'
_LEGACY = ('proxy', 'soulseek')
_LEGACY_USER = '__username__'
LEGACY_TOKEN_FILE = 'debrid_tokens.json'

_lock = threading.RLock()
_root: str | None = None
_hooks: list[Callable[[], None]] = []
_migrated = False


class CredentialError(RuntimeError):
    pass


def configure(directory: str) -> None:
    global _root
    _root = os.path.abspath(directory)


def _folder() -> str:
    if _root is None:
        from src.core import config
        configure(config.paths.config_dir)
    return _root


def vault_path() -> str:
    return os.path.join(_folder(), _VAULT)


def _key_path() -> str:
    return os.path.join(_folder(), _KEY)


def files() -> list[str]:
    vault = vault_path()
    return [vault, vault + '.tmp', vault + '.unreadable', _key_path(), os.path.join(_folder(), LEGACY_TOKEN_FILE)]


def _aead(key: bytes):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        raise CredentialError('The "cryptography" package is required to store logins') from exc
    return AESGCM(key)


def _keyring():
    try:
        import keyring
        from keyring.backends.fail import Keyring
        return None if isinstance(keyring.get_keyring(), Keyring) else keyring
    except Exception:
        return None


def _write(path: str, data: bytes) -> None:
    tmp = path + '.tmp'
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'wb') as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        with suppress(OSError):
            os.remove(tmp)
        raise CredentialError(f'Could not write {os.path.basename(path)}: {exc.strerror or exc}') from exc


def _read_key() -> bytes | None:
    with suppress(OSError, ValueError):
        with open(_key_path(), 'rb') as fh:
            key = base64.b64decode(fh.read())
        if len(key) == 32:
            return key
    kr = _keyring()
    if kr is not None:
        try:
            key = base64.b64decode(kr.get_password(_KR_SERVICE, _KR_USER) or '')
            if len(key) == 32:
                return key
        except Exception as exc:
            logger.debug('Vault key unavailable from the keyring: %s', exc)
    return None


def _create_key() -> bytes:
    key = os.urandom(32)
    encoded = base64.b64encode(key)
    kr = _keyring()
    if kr is not None:
        try:
            kr.set_password(_KR_SERVICE, _KR_USER, encoded.decode())
            if _read_key() == key:
                return key
        except Exception as exc:
            logger.warning('Keyring unavailable for the vault key, using a key file: %s', exc)
    _write(_key_path(), encoded)
    return key


def _decrypt() -> dict | None:
    try:
        with open(vault_path(), 'rb') as fh:
            blob = fh.read()
    except FileNotFoundError:
        return {}
    except OSError:
        return None
    key = _read_key()
    if key is None or blob[:4] != _MAGIC:
        return None
    try:
        entries = json.loads(_aead(key).decrypt(blob[4:4 + _NONCE], blob[4 + _NONCE:], _MAGIC))['entries']
        return entries if isinstance(entries, dict) else None
    except CredentialError:
        raise
    except Exception:
        return None


def _encrypt(entries: dict) -> None:
    if not entries:
        for path in (vault_path(), vault_path() + '.tmp'):
            with suppress(OSError):
                os.remove(path)
        return
    key = _read_key() or _create_key()
    nonce = os.urandom(_NONCE)
    raw = json.dumps({'entries': entries}, separators=(',', ':')).encode()
    _write(vault_path(), _MAGIC + nonce + _aead(key).encrypt(nonce, raw, _MAGIC))


def _entries(for_write: bool = False) -> dict:
    _migrate()
    entries = _decrypt()
    if entries is not None:
        return entries
    logger.warning('Credentials vault is unreadable')
    if for_write:
        with suppress(OSError):
            os.replace(vault_path(), vault_path() + '.unreadable')
    return {}


def _drop_legacy(kr, name: str) -> None:
    service = f'PiraChest:{name}'
    with suppress(Exception):
        user = kr.get_password(service, _LEGACY_USER)
        if user:
            with suppress(Exception):
                kr.delete_password(service, user)
    with suppress(Exception):
        kr.delete_password(service, _LEGACY_USER)


def _migrate() -> None:
    global _migrated
    if _migrated:
        return
    _migrated = True
    kr = _keyring()
    if kr is None or os.path.exists(vault_path()):
        return
    found = {}
    for name in _LEGACY:
        try:
            user = kr.get_password(f'PiraChest:{name}', _LEGACY_USER)
            password = kr.get_password(f'PiraChest:{name}', user) if user else None
        except Exception:
            logger.debug('Ignored exception', exc_info=True)
            continue
        if user and password is not None:
            found[name] = {'username': user, 'password': password, 'updated': time.time()}
    if not found:
        return
    try:
        _encrypt(found)
    except CredentialError:
        return
    for name in found:
        _drop_legacy(kr, name)


def _put(service: str, username: str, password: str, stamp: float | None = None) -> None:
    with _lock:
        entries = _entries(True)
        entries[service] = {'username': username, 'password': password, 'updated': stamp or time.time()}
        _encrypt(entries)


def _get(service: str) -> dict:
    with _lock:
        entry = _entries().get(service)
    return entry if isinstance(entry, dict) else {}


def save(service: str, username: str, password: str) -> None:
    if not username or password is None:
        raise CredentialError('Username and password are required')
    _put(service, username, password)


def load(service: str) -> tuple[str, str] | None:
    entry = _get(service)
    return (entry['username'], entry.get('password', '')) if entry.get('username') else None


def save_secret(service: str, secret: str, stamp: float | None = None) -> None:
    if not secret:
        raise CredentialError('A value is required')
    _put(service, '', secret, stamp)


def load_secret(service: str) -> str | None:
    return _get(service).get('password') or None


def updated(service: str) -> float:
    try:
        return float(_get(service).get('updated') or 0)
    except (TypeError, ValueError):
        return 0.0


def delete(service: str) -> None:
    with _lock:
        entries = _entries()
        if entries.pop(service, None) is not None:
            _encrypt(entries)


def on_wipe(hook: Callable[[], None]) -> None:
    if hook not in _hooks:
        _hooks.append(hook)


def wipe() -> list[str]:
    global _migrated
    for hook in list(_hooks):
        try:
            hook()
        except Exception:
            logger.warning('Credential wipe hook failed', exc_info=True)
    failures = []
    with _lock:
        _migrated = True
        kr = _keyring()
        if kr is not None:
            for name in _LEGACY:
                _drop_legacy(kr, name)
            try:
                if kr.get_password(_KR_SERVICE, _KR_USER) is not None:
                    kr.delete_password(_KR_SERVICE, _KR_USER)
            except Exception:
                failures.append('system keyring')
        for path in files():
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError:
                failures.append(os.path.basename(path))
    return failures
