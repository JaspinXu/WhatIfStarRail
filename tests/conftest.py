from pathlib import Path

import pytest

from astral_agents.config import load_scenario
from astral_agents.domain.models import ScenarioBundle
from astral_agents.storage.repository import SQLiteRepository


@pytest.fixture()
def bundle() -> ScenarioBundle:
    return load_scenario()


@pytest.fixture()
def repository(tmp_path: Path) -> SQLiteRepository:
    return SQLiteRepository(tmp_path / "test.sqlite")


@pytest.fixture(autouse=True)
def _no_real_game(monkeypatch):
    """The suite may run while the player has Star Rail open: never find that window."""
    monkeypatch.setattr("astral_agents.capture_service.game_window", lambda games: None)


@pytest.fixture(autouse=True)
def _no_real_model(monkeypatch):
    """Nor may it talk to the player's own model: their .env stays unread, their shell's key unused."""
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "ASTRAL_OPENAI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    for module in ("astral_agents.env", "astral_agents.cli"):
        monkeypatch.setattr(f"{module}.load_local_env", lambda path=None: [])
