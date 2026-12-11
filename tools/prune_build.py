from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.core.config import EXE_NAME, SLUG

DIST = ROOT / "dist" / SLUG
INTERNAL = DIST / "_internal"
MB = 1024 * 1024


def main() -> int:
    if not (DIST / EXE_NAME).is_file():
        print(f"[error] build output missing: {DIST / EXE_NAME}", file=sys.stderr)
        return 1
    files = [p for p in DIST.rglob("*") if p.is_file()]
    print(f"[build] build size: {sum(p.stat().st_size for p in files) / MB:.1f} MB")
    dirs = sorted(
        ((sum(p.stat().st_size for p in d.rglob("*") if p.is_file()), d.name) for d in INTERNAL.iterdir() if d.is_dir()),
        reverse=True,
    ) if INTERNAL.is_dir() else []
    for size, name in dirs[:8]:
        print(f"  {size / MB:6.1f} MB  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
