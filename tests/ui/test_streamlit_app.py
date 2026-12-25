from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_streamlit_quick_demo_loads_without_exceptions(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("ASTRAL_DATABASE", str(tmp_path / "ui.sqlite"))
    app_path = Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py"

    app = AppTest.from_file(str(app_path), default_timeout=120)
    app.query_params["mode"] = "simulation"
    app.run()
    assert not app.exception
    assert len(app.button) == 2

    app.button[0].click().run(timeout=45)

    assert not app.exception
    assert len(app.tabs) == 5
    assert len(app.get("download_button")) == 1
    assert any("10" in success.value for success in app.success)


def test_streamlit_step_mode_handles_round_zero_and_advances(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("ASTRAL_DATABASE", str(tmp_path / "step-ui.sqlite"))
    app_path = Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py"

    app = AppTest.from_file(str(app_path), default_timeout=120)
    app.query_params["mode"] = "simulation"
    app.run()
    app.button[1].click().run(timeout=45)

    assert not app.exception
    assert len(app.tabs) == 5
    assert not app.slider
    assert any("轮次 · 0" in caption.value for caption in app.caption)

    next(
        button for button in app.button if button.label == "推进一轮"
    ).click().run(timeout=45)

    assert not app.exception
    assert len(app.slider) == 1


APP_PATH = Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py"


def _open_simulation(database: Path, monkeypatch) -> AppTest:
    monkeypatch.setenv("ASTRAL_DATABASE", str(database))
    app = AppTest.from_file(str(APP_PATH), default_timeout=120)
    app.query_params["mode"] = "simulation"
    app.run()
    return app


def _page_text(app: AppTest) -> str:
    return "\n".join(
        [item.value for item in app.markdown]
        + [item.value for item in app.caption]
        + [str(item.value) for item in app.warning]
        + [str(item.value) for item in app.error]
    )


def test_blocked_canary_run_is_redacted_and_not_shown_as_valid(
    tmp_path: Path, monkeypatch
) -> None:
    from astral_agents.config import load_scenario
    from astral_agents.domain.models import ActionIntent, ActionType, RunConfig
    from astral_agents.simulation.engine import SimulationEngine
    from astral_agents.simulation.policies import DecisionOutcome
    from astral_agents.storage.repository import SQLiteRepository

    class CanaryProvider:
        def decide(self, profile, observation, memories, bundle, rng):
            canary = profile.private_facts[0].canary
            return DecisionOutcome(
                ActionIntent(
                    id=f"A-{observation.round_no:03d}-{profile.id}",
                    actor_id=profile.id,
                    round_no=observation.round_no,
                    action_type=ActionType.WAIT,
                    public_content=f"我的标记是 {canary}",
                    rationale=canary,
                )
            )

    monkeypatch.setattr(
        "astral_agents.simulation.engine.provider_for",
        lambda policy, model: CanaryProvider(),
    )
    database = tmp_path / "canary.sqlite"
    bundle = load_scenario()
    engine = SimulationEngine(bundle, SQLiteRepository(database))
    engine.step(engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=2)))

    app = _open_simulation(database, monkeypatch)
    text = _page_text(app)

    assert not app.exception
    assert "-CANARY-" not in text
    assert "内容已隐藏" in text
    assert "✓ 连续性检查通过" not in text
    assert "严重问题" in text


def test_run_from_an_older_scenario_config_is_view_only(tmp_path: Path, monkeypatch) -> None:
    import json
    import sqlite3
    from contextlib import closing

    from astral_agents.config import load_scenario
    from astral_agents.domain.models import RunConfig
    from astral_agents.simulation.engine import SimulationEngine
    from astral_agents.storage.repository import SQLiteRepository

    database = tmp_path / "old.sqlite"
    bundle = load_scenario()
    engine = SimulationEngine(bundle, SQLiteRepository(database))
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=2))
    engine.run(run_id, rounds=1)
    # sqlite3's own context manager only commits; closing() also closes (Python 3.13 warns otherwise).
    with closing(sqlite3.connect(database)) as connection, connection:
        manifest = json.loads(
            connection.execute("SELECT manifest_json FROM runs").fetchone()[0]
        )
        manifest["config_digest"] = "0000000000000000"
        connection.execute("UPDATE runs SET manifest_json = ?", (json.dumps(manifest),))

    app = _open_simulation(database, monkeypatch)

    assert not app.exception
    assert any("只能查看" in str(item.value) for item in app.warning)
    assert next(button for button in app.button if button.label == "推进一轮").disabled


def test_story_background_with_a_private_fact_shows_an_error(
    tmp_path: Path, monkeypatch
) -> None:
    from astral_agents.config import load_scenario

    bundle = load_scenario()
    secret = bundle.character_map["welt"].private_facts[0].content
    app = _open_simulation(tmp_path / "story.sqlite", monkeypatch)

    app.text_area[0].input(f"{bundle.scenario.premise}{secret}").run()
    next(button for button in app.button if button.label == "逐轮新建").click().run()

    assert not app.exception
    assert any("私密事实" in str(item.value) for item in app.error)
    assert not app.tabs
