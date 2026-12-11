from __future__ import annotations

import datetime as _dt
import os
import weakref

_HERE = os.path.dirname(os.path.abspath(__file__))
_SFX_DIR = os.path.join(os.path.dirname(os.path.dirname(_HERE)), 'sfx', 'occ')
_PHOTO_DIR = os.path.join(_HERE, 'photos')
_IMAGE_EXT = ('.png', '.jpg', '.jpeg', '.webp')
_SOUND_EXT = ('.wav', '.ogg', '.mp3', '.flac', '.m4a')

OCCASIONS = (
    ('birthday', '#ff5fa2', 'popper'),
    ('anniversary', '#ffc83d', 'gold'),
    ('newyear', '#7aa7ff', 'fireworks'),
    ('christmas', '#e5484d', 'snow'),
    ('ramadan', '#e2b449', 'stars'),
)
_BY_ID = {o[0]: o for o in OCCASIONS}
_overlay_ref = None


def _forced_date():
    value = os.environ.get('PIRACHEST_OCC_DATE')
    try:
        return _dt.date.fromisoformat(value) if value else None
    except ValueError:
        return None


def hijri_month(d: _dt.date) -> int:
    n = d.toordinal() + 1721425 - 1948440 + 10632
    n = n - 10631 * ((n - 1) // 10631) + 354
    j = ((10985 - n) // 5316) * ((50 * n) // 17719) + (n // 5670) * ((43 * n) // 15238)
    n = n - ((30 - j) // 15) * ((17719 * j) // 50) - (j // 16) * ((15238 * j) // 43) + 29
    return (24 * n) // 709


def active_ids(today: _dt.date | None = None) -> list[str]:
    d = today or _forced_date() or _dt.date.today()
    md = (d.month, d.day)
    ids = []
    if md == (9, 16):
        ids.append('birthday')
    if md == (7, 22) and d.year >= 2026:
        ids.append('anniversary')
    if md >= (12, 31) or md == (1, 1):
        ids.append('newyear')
    if (12, 20) <= md <= (12, 26):
        ids.append('christmas')
    if hijri_month(d) == 9:
        ids.append('ramadan')
    return ids


def current(settings, today: _dt.date | None = None):
    if not getattr(settings, 'occasions_enabled', True):
        return None
    ids = active_ids(today)
    return _BY_ID[ids[0]] if ids else None


def ambient(settings) -> bool:
    return bool(getattr(settings, 'occasions_ambient', True))


def splash_text(settings, tr) -> str:
    o = current(settings)
    return tr(f'occ.{o[0]}.splash') if o else ''


def sound_path(oid: str) -> str | None:
    for ext in _SOUND_EXT:
        path = os.path.join(_SFX_DIR, oid + ext)
        if os.path.isfile(path):
            return path
    return None


def photo_paths(oid: str) -> list[str]:
    folder = os.path.join(_PHOTO_DIR, oid)
    try:
        names = sorted(n for n in os.listdir(folder) if n.lower().endswith(_IMAGE_EXT))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names[:5]]


def install(window, settings):
    global _overlay_ref
    if not active_ids():
        return None
    from .overlay import OccasionOverlay
    overlay = OccasionOverlay(window, settings)
    _overlay_ref = weakref.ref(overlay)
    return overlay


def refresh() -> None:
    overlay = _overlay_ref() if _overlay_ref else None
    if overlay is not None:
        overlay.refresh()
    elif not active_ids():
        return
    from .banner import refresh_all
    refresh_all()
