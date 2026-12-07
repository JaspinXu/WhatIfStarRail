"""Tiny .env loader so model settings survive restarts without a new dependency."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
COMPANION_DB_DEFAULT = PROJECT_ROOT / "runs" / "companion.sqlite"
SIMULATION_DB_DEFAULT = PROJECT_ROOT / "runs" / "astral.sqlite"


def load_local_env(path: Path | None = None) -> list[str]:
    """Load ``KEY=VALUE`` lines from the project ``.env``; real environment variables win."""
    path = path or PROJECT_ROOT / ".env"
    if not path.is_file():
        return []
    loaded = []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key and value and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def project_path(value: str | Path) -> Path:
    """Relative paths from .env or the environment are anchored at the project root."""
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def companion_database() -> Path:
    return project_path(os.getenv("ASTRAL_COMPANION_DATABASE") or COMPANION_DB_DEFAULT)


def simulation_database() -> Path:
    return project_path(os.getenv("ASTRAL_DATABASE") or SIMULATION_DB_DEFAULT)
