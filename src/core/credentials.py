"""OS-native credential storage.

Credentials are stored through ``keyring`` so they live in the platform
secret store (Windows Credential Manager / DPAPI, macOS Keychain, Linux
Secret Service).  There is deliberately no plaintext fallback: if no native
backend is available the caller receives an error instead of a silent
downgrade.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

_PREFIX = 'PiraChest'
_USER_KEY = '__username__'


class CredentialError(RuntimeError):
    pass


def _service(name: str) -> str:
    return f'{_PREFIX}:{name}'


def available() -> bool:
    try:
        import keyring
        from keyring.backends.fail import Keyring as FailKeyring
        return not isinstance(keyring.get_keyring(), FailKeyring)
    except Exception:
        return False


def save(service: str, username: str, password: str) -> None:
    if not username or password is None:
        raise CredentialError('Username and password are required')
    try:
        import keyring
        keyring.set_password(_service(service), _USER_KEY, username)
        keyring.set_password(_service(service), username, password)
    except Exception as exc:
        logger.warning('Could not store %s credentials: %s', service, exc)
        raise CredentialError('The system credential store is unavailable') from exc


def load(service: str) -> tuple[str, str] | None:
    try:
        import keyring
        username = keyring.get_password(_service(service), _USER_KEY)
        if not username:
            return None
        password = keyring.get_password(_service(service), username)
        if password is None:
            return None
        return username, password
    except Exception as exc:
        logger.debug('Could not read %s credentials: %s', service, exc)
        return None


def delete(service: str) -> None:
    try:
        import keyring
        username = keyring.get_password(_service(service), _USER_KEY)
        if username:
            try:
                keyring.delete_password(_service(service), username)
            except Exception:
                pass
        try:
            keyring.delete_password(_service(service), _USER_KEY)
        except Exception:
            pass
    except Exception as exc:
        logger.debug('Could not remove %s credentials: %s', service, exc)
