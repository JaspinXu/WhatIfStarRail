"""Tiny .env loader so model settings survive restarts without a new dependency."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
COMPANION_DB_DEFAULT = PROJECT_ROOT / "runs" / "companion.sqlite"
SIMULATION_DB_DEFAULT = PROJECT_ROOT / "runs" / "astral.sqlite"


_PAIR = ("OPENAI_API_KEY", "OPENAI_BASE_URL")
_from_file: dict[str, str] = {}  # what .env gave this process
_seen: tuple | None = None  # which .env that was


def load_local_env(path: Path | None = None) -> list[str]:
    """Load ``KEY=VALUE`` lines from the project ``.env``; real environment variables win. A key and
    its address go together, though: with both in the file, a key that Windows holds for some other
    program is not sent to the service connected here."""
    path = path or PROJECT_ROOT / ".env"
    if not path.is_file():
        return []
    wanted = {}
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key and value:
            wanted.setdefault(key, value)
    together = all(wanted.get(name) for name in _PAIR) and not all(os.environ.get(name) for name in _PAIR)
    loaded = [name for name in wanted if name not in os.environ or (together and name in _PAIR)]
    remember({name: wanted[name] for name in loaded})
    return loaded


def remember(values: dict[str, str]) -> None:
    """Settings that are in .env, for this process too."""
    for name, value in values.items():
        if value:
            os.environ[name] = _from_file[name] = value
        else:
            os.environ.pop(name, None)
            _from_file.pop(name, None)


def follow_local_env(path: Path | None = None) -> None:
    """Load .env, and again whenever it has changed: the panel and the studio both write it, and
    each is to use the service that was connected last."""
    global _seen
    path = path or PROJECT_ROOT / ".env"
    try:
        stat = path.stat()
        now = (str(path), stat.st_mtime_ns, stat.st_size)
    except OSError:
        now = (str(path), 0, 0)
    if now == _seen:
        return
    _seen = now
    for name, value in list(_from_file.items()):
        if os.environ.get(name) == value:
            del os.environ[name]
        del _from_file[name]
    load_local_env(path)


def child_env() -> dict[str, str]:
    """For a program started from here: without what .env gave us, which it reads for itself. The tray
    runs for days, and handed on, the service it started with would win over the one in the file."""
    return {name: value for name, value in os.environ.items() if _from_file.get(name) != value}


def project_path(value: str | Path) -> Path:
    """Relative paths from .env or the environment are anchored at the project root."""
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def companion_database() -> Path:
    return project_path(os.getenv("ASTRAL_COMPANION_DATABASE") or COMPANION_DB_DEFAULT)


def simulation_database() -> Path:
    return project_path(os.getenv("ASTRAL_DATABASE") or SIMULATION_DB_DEFAULT)
