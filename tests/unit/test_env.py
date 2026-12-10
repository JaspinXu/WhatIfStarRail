import os
from pathlib import Path

from astral_agents.env import PROJECT_ROOT, companion_database, load_local_env, project_path


def test_dotenv_parsing_keeps_shell_values_first(tmp_path: Path, monkeypatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "﻿# comment\n"
        "export WIS_TEST_QUOTED=\"deepseek-chat\"\n"
        "WIS_TEST_SHELL=from-file\n"
        "WIS_TEST_EMPTY=\n"
        "not a pair\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("WIS_TEST_SHELL", "from-shell")
    for name in ("WIS_TEST_QUOTED", "WIS_TEST_EMPTY"):
        monkeypatch.delenv(name, raising=False)

    assert load_local_env(env_file) == ["WIS_TEST_QUOTED"]
    assert os.environ["WIS_TEST_QUOTED"] == "deepseek-chat"
    assert os.environ["WIS_TEST_SHELL"] == "from-shell"
    assert "WIS_TEST_EMPTY" not in os.environ
    monkeypatch.delenv("WIS_TEST_QUOTED")


def test_relative_database_paths_are_anchored_at_the_project_root(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("ASTRAL_COMPANION_DATABASE", "runs/elsewhere.sqlite")
    assert companion_database() == PROJECT_ROOT / "runs" / "elsewhere.sqlite"
    absolute = tmp_path / "abs.sqlite"
    assert project_path(absolute) == absolute


def test_version_matches_pyproject() -> None:
    import tomllib

    from astral_agents import __version__

    pyproject = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert __version__ == pyproject["project"]["version"]
