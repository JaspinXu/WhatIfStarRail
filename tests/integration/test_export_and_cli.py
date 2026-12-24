import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from astral_agents.cli import _ensure_unicode_output, app
from astral_agents.domain.models import (
    ActionIntent,
    ActionType,
    RunConfig,
    RunStatus,
)
from astral_agents.exporter import build_demo_archive, build_export_payload
from astral_agents.simulation.engine import SimulationEngine
from astral_agents.simulation.policies import DecisionOutcome

runner = CliRunner()


def test_sanitized_export_omits_private_trace(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=42)
    )
    engine.run(run_id, rounds=2)

    archive_bytes = build_demo_archive(repository, run_id)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        assert set(archive.namelist()) == {
            "manifest.json",
            "events.jsonl",
            "world_snapshots.jsonl",
            "chapters.md",
            "metrics.csv",
            "README.txt",
        }
        combined = "\n".join(
            archive.read(name).decode("utf-8") for name in archive.namelist()
        )
        assert "旧哈希早于求援信号十二分钟" not in combined
        assert "-CANARY-" not in combined
        assert '"private_payloads": {}' in combined
        assert "OPENAI_API_KEY=" not in combined


def test_private_export_is_explicit_and_labeled(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=42)
    )
    engine.run(run_id, rounds=1)

    archive_bytes = build_demo_archive(
        repository, run_id, include_private=True
    )
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        assert "private_trace.json" in archive.namelist()
        trace = archive.read("private_trace.json").decode("utf-8")
        assert "full_research_trace" in trace
        assert "旧哈希早于求援信号十二分钟" in trace
        assert "M7-CANARY-GLASS-COMET" in trace
        assert "DH-CANARY-INK-ORBIT" in trace
        assert "HM-CANARY-AMBER-RAIL" in trace
        assert "WT-CANARY-GRAVITY-PAPER" in trace


def test_sanitized_export_redacts_a_blocked_canary_action(
    bundle, repository, monkeypatch
) -> None:
    class CanaryProvider:
        def decide(self, profile, observation, memories, bundle, rng):
            canary = profile.private_facts[0].canary
            return DecisionOutcome(
                ActionIntent(
                    id=f"A-{observation.round_no:03d}-{profile.id}",
                    actor_id=profile.id,
                    round_no=observation.round_no,
                    action_type=ActionType.WAIT,
                    intended_effects=[f"记录 {canary}"],
                )
            )

    monkeypatch.setattr(
        "astral_agents.simulation.engine.provider_for",
        lambda policy, model: CanaryProvider(),
    )
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=6)
    )

    engine.step(run_id)
    sanitized = build_export_payload(repository, run_id)
    full = build_export_payload(repository, run_id, include_private=True)

    assert repository.get_state(run_id).status == RunStatus.BLOCKED
    assert "-CANARY-" not in json.dumps(sanitized, ensure_ascii=False)
    assert all(
        action["redacted_due_to"] == "CANARY_LEAK"
        for action in sanitized["rounds"][0]["actions"]
    )
    assert "-CANARY-" in json.dumps(full, ensure_ascii=False)


def test_cli_validate_and_one_round_run(tmp_path: Path) -> None:
    result = runner.invoke(app, ["validate"])
    assert result.exit_code == 0, result.output
    assert "配置有效" in result.output

    database = tmp_path / "cli.sqlite"
    result = runner.invoke(
        app,
        [
            "run",
            "--database",
            str(database),
            "--seed",
            "12",
            "--rounds",
            "1",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "运行完成" in result.output
    assert database.exists()
    # Follow-up hints must point at the same database, or they fail.
    assert f"-d {database}" in result.output


@pytest.mark.parametrize(
    ("args", "expected"),
    [(["validate"], "配置有效"), (["--help"], "星铁如果说")],
)
def test_cli_output_survives_a_pipe_that_cannot_encode_chinese(args, expected) -> None:
    # English-locale Windows encodes redirected stdout as cp1252; printing Chinese crashed.
    # --help matters on its own: Click prints it before any group callback runs.
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    result = subprocess.run(
        [sys.executable, "-m", "astral_agents.cli", *args],
        capture_output=True,
        env=env,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert expected in result.stdout.decode("utf-8")


def test_cli_keeps_streams_that_already_encode_chinese() -> None:
    stream = io.TextIOWrapper(io.BytesIO(), encoding="gbk")

    _ensure_unicode_output([stream])

    assert stream.encoding == "gbk"


def _single_run_id(database: Path) -> str:
    from astral_agents.storage.repository import SQLiteRepository

    runs = SQLiteRepository(database).list_runs()
    assert len(runs) == 1
    return runs[0]["run_id"]


def test_cli_rejects_negative_rounds_before_creating_a_run(tmp_path: Path) -> None:
    database = tmp_path / "cli.sqlite"

    result = runner.invoke(app, ["run", "-d", str(database), "--rounds", "-1"])

    assert result.exit_code == 2
    assert not database.exists()


def test_cli_inspect_and_step_report_readable_errors(tmp_path: Path) -> None:
    database = tmp_path / "cli.sqlite"
    runner.invoke(app, ["run", "-d", str(database), "--rounds", "1"])
    run_id = _single_run_id(database)

    bad_round = runner.invoke(app, ["inspect", run_id, "-d", str(database), "--round", "99"])
    unknown_run = runner.invoke(app, ["step", "missing-run", "-d", str(database)])
    ok = runner.invoke(
        app, ["inspect", run_id, "-d", str(database), "--round", "1", "-c", "himeko"]
    )

    assert bad_round.exit_code == 2
    assert "0–1" in bad_round.output
    assert unknown_run.exit_code == 1
    assert "missing-run" in unknown_run.output
    assert "Traceback" not in unknown_run.output
    assert ok.exit_code == 0, ok.output


def test_cli_llm_without_key_says_it_uses_the_offline_policy(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr("astral_agents.cli.load_local_env", lambda: [])
    database = tmp_path / "cli.sqlite"

    result = runner.invoke(
        app, ["run", "-d", str(database), "--policy", "llm", "--rounds", "1"]
    )

    assert result.exit_code == 0, result.output
    assert "OPENAI_API_KEY" in result.output
    from astral_agents.storage.repository import SQLiteRepository

    assert SQLiteRepository(database).list_runs()[0]["policy"] == "heuristic"


def test_cli_reports_llm_fallback_counts(tmp_path: Path, monkeypatch) -> None:
    from astral_agents.simulation.policies import OpenAIDecisionProvider

    class BrokenClient:
        def __init__(self) -> None:
            self.chat = self
            self.completions = self

        def create(self, **kwargs):
            raise RuntimeError("endpoint unavailable")

        def close(self) -> None:
            pass

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(OpenAIDecisionProvider, "_create_client", lambda self: BrokenClient())
    database = tmp_path / "cli.sqlite"

    result = runner.invoke(
        app,
        ["run", "-d", str(database), "--policy", "llm", "--model", "m", "--rounds", "1"],
    )

    assert result.exit_code == 0, result.output
    assert "回退离线策略 4" in result.output
    assert "模型调用失败×4" in result.output


def test_cli_log_name_sanitizes_command():
    from astral_agents.cli import _log_name

    assert _log_name(["whatifstarrail"]) == "whatifstarrail.log"
    assert _log_name(["whatifstarrail", "overlay"]) == "whatifstarrail.log"
    assert _log_name(["whatifstarrail", "tray", "--open"]) == "whatifstarrail-tray.log"
    assert _log_name(["whatifstarrail", "../evil:cmd?"]) == "whatifstarrail-evilcmd.log"
    assert _log_name(["whatifstarrail", "../../"]) == "whatifstarrail.log"
