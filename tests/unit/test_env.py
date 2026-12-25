import os
from pathlib import Path

import pytest

from astral_agents import env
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


def test_without_a_console_output_goes_to_a_log_and_failures_to_a_dialog(tmp_path, monkeypatch):
    import sys

    from astral_agents import cli

    log = tmp_path / "whatifstarrail.log"
    shown = []

    def no_console():
        sys.stdout = sys.stderr = open(log, "w", encoding="utf-8", buffering=1)  # noqa: SIM115
        return log

    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", None)  # what pythonw (the desktop shortcut) gives
    monkeypatch.setattr(cli, "_log_without_console", no_console)
    monkeypatch.setattr(cli, "_alert", shown.append)
    monkeypatch.setattr(sys, "argv", ["whatifstarrail", "no-such-command"])
    with pytest.raises(SystemExit) as done:
        cli.main()
    sys.stdout.close()
    assert done.value.code == 2 and shown == [log]
    assert "no-such-command" in log.read_text(encoding="utf-8")


def test_each_windowless_command_writes_its_own_log():
    from astral_agents.cli import _log_name

    assert _log_name(["cli.py", "overlay", "--with-game"]) == "whatifstarrail.log"
    assert _log_name(["cli.py"]) == "whatifstarrail.log"
    assert _log_name(["cli.py", "tray", "--open"]) == "whatifstarrail-tray.log"
    assert _log_name(["cli.py", "ui", "--background"]) == "whatifstarrail-ui.log"


def test_numpy_does_not_reserve_a_buffer_per_cpu_thread():
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}
    out = subprocess.run([sys.executable, "-c", "import astral_agents, os; print(os.environ['OPENBLAS_NUM_THREADS'])"],
                         env=env, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    assert out.strip() == "1"


@pytest.fixture
def clean(monkeypatch, tmp_path):
    """No settings in the environment, none remembered from a file; where .env is."""
    monkeypatch.setattr(env, "load_local_env", load_local_env)  # conftest keeps the player's own file out
    monkeypatch.setattr(env, "_from_file", {})
    monkeypatch.setattr(env, "_seen", None)
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "ASTRAL_OPENAI_MODEL"):
        monkeypatch.setenv(name, "x")  # so that what the test sets is undone after it
        monkeypatch.delenv(name)
    return tmp_path / ".env"


def test_what_another_window_connected_is_used_here_and_by_what_is_started_from_here(clean):
    clean.write_text("OPENAI_API_KEY=old\nOPENAI_BASE_URL=https://one.example/v1\n", encoding="utf-8")
    env.follow_local_env(clean)
    assert os.environ["OPENAI_API_KEY"] == "old"
    assert "OPENAI_API_KEY" not in env.child_env(), "the overlay a tray opens days later reads the file itself"
    clean.write_text("OPENAI_API_KEY=newer\nOPENAI_BASE_URL=https://two.example/v1\n", encoding="utf-8")
    env.follow_local_env(clean)
    assert (os.environ["OPENAI_API_KEY"], os.environ["OPENAI_BASE_URL"]) == ("newer", "https://two.example/v1")
    clean.unlink()
    env.follow_local_env(clean)
    assert "OPENAI_API_KEY" not in os.environ


def test_a_key_goes_with_its_address_and_the_shell_wins_otherwise(clean, monkeypatch):
    clean.write_text("OPENAI_API_KEY=file\nOPENAI_BASE_URL=https://one.example/v1\nASTRAL_OPENAI_MODEL=m\n", encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "windows")  # some other program's
    monkeypatch.setenv("ASTRAL_OPENAI_MODEL", "shell")
    env.follow_local_env(clean)
    assert (os.environ["OPENAI_API_KEY"], os.environ["OPENAI_BASE_URL"]) == ("file", "https://one.example/v1")
    assert os.environ["ASTRAL_OPENAI_MODEL"] == env.child_env()["ASTRAL_OPENAI_MODEL"] == "shell"
    monkeypatch.setattr(env, "_from_file", {})
    monkeypatch.setattr(env, "_seen", None)
    monkeypatch.setenv("OPENAI_API_KEY", "both")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://shell.example/v1")
    env.follow_local_env(clean)
    assert (os.environ["OPENAI_API_KEY"], os.environ["OPENAI_BASE_URL"]) == ("both", "https://shell.example/v1")
