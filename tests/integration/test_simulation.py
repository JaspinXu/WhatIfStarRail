import json
from collections import Counter
from pathlib import Path

import pytest

from astral_agents.domain.models import (
    ActionType,
    CanonicalEvent,
    RunConfig,
    RunStatus,
)
from astral_agents.evaluation.metrics import evaluate_run
from astral_agents.simulation.engine import (
    IncompatibleRunError,
    SimulationEngine,
    StoryBackgroundError,
)
from astral_agents.simulation.observation import build_observation
from astral_agents.simulation.policies import DecisionOutcome, HeuristicDecisionProvider
from astral_agents.storage.repository import ConcurrentRunUpdateError, SQLiteRepository


def _create_engine(bundle, path: Path) -> SimulationEngine:
    return SimulationEngine(bundle, SQLiteRepository(path))


class _OverrideProvider(HeuristicDecisionProvider):
    """Heuristic decisions, with one character's intent rewritten by ``override``."""

    def __init__(self, actor_id: str, override) -> None:
        self.actor_id = actor_id
        self.override = override

    def decide(self, profile, observation, memories, bundle, rng):
        outcome = super().decide(profile, observation, memories, bundle, rng)
        if profile.id != self.actor_id:
            return outcome
        update = self.override(profile, observation, memories)
        return DecisionOutcome(outcome.action.model_copy(update=update), outcome.trace)


def _use_provider(monkeypatch, provider) -> None:
    monkeypatch.setattr(
        "astral_agents.simulation.engine.provider_for", lambda policy, model: provider
    )


def test_spoken_private_fact_is_intercepted_and_the_run_continues(
    bundle, repository, monkeypatch
) -> None:
    secret = bundle.character_map["dan_heng"].private_facts[0].content
    _use_provider(
        monkeypatch,
        _OverrideProvider(
            "dan_heng",
            lambda profile, observation, memories: {
                "action_type": ActionType.SPEAK,
                "target_ids": [],
                "location_id": None,
                "public_content": f"坦白说：{secret}",
            },
        ),
    )
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=1))

    records = engine.run(run_id, rounds=3)

    assert len(records) == 3
    assert repository.get_state(run_id).status == RunStatus.RUNNING
    assert {finding.code for finding in records[0].findings} == {"PRIVATE_FACT_ECHO"}
    assert all(
        secret not in (event.public_summary or "")
        for event in repository.get_events(run_id)
    )


def test_story_background_with_a_private_fact_is_rejected(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    secret = bundle.character_map["march_7th"].private_facts[0].content

    with pytest.raises(StoryBackgroundError, match="三月七"):
        engine.create_run(
            RunConfig(
                scenario_id=bundle.scenario.id,
                seed=1,
                story_background=f"{bundle.scenario.premise}{secret}",
            )
        )

    assert repository.list_runs() == []


def test_leaked_observation_blocks_the_round_instead_of_crashing(
    bundle, repository
) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=1))
    secret = bundle.character_map["dan_heng"].private_facts[0].content
    leaked = CanonicalEvent(
        id="R000-E90-injected",
        round_no=0,
        event_type="injected",
        participants=[],
        observers=list(bundle.character_map),
        public_summary=secret,
        tags=["public"],
    )
    with repository.transaction() as connection:
        repository._insert_events(connection, run_id, [leaked])

    record = engine.step(run_id)

    assert record.actions == []
    assert {finding.code for finding in record.findings} == {"OBSERVATION_LEAK"}
    assert repository.get_state(run_id).status == RunStatus.BLOCKED


def test_memory_evidence_older_than_the_observation_window_is_citable(
    bundle, repository, monkeypatch
) -> None:
    def cite_oldest_memory(profile, observation, memories):
        oldest = min(memories, key=lambda memory: memory.created_round)
        return {"evidence_event_ids": oldest.source_event_ids}

    _use_provider(monkeypatch, _OverrideProvider("dan_heng", cite_oldest_memory))
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=1))

    records = engine.run(run_id, rounds=7)
    late = records[-1]
    dan_action = next(action for action in late.actions if action.actor_id == "dan_heng")
    window = build_observation(
        "dan_heng",
        late.state_before,
        repository.get_recent_events(run_id, limit=10_000)[:-len(late.events)],
        bundle,
    ).accessible_event_ids

    assert not set(dan_action.evidence_event_ids) <= set(window)
    assert all(not record.findings for record in records)
    assert repository.get_state(run_id).status != RunStatus.BLOCKED


@pytest.mark.parametrize(
    "update",
    [
        {"action_type": ActionType.ASK, "target_ids": ["himeko_typo"]},
        {"action_type": ActionType.ASK, "target_ids": ["welt"]},
        {"action_type": ActionType.REVEAL, "target_ids": ["frozen_frame"]},
        {"action_type": ActionType.USE_RESOURCE, "target_ids": ["evidence"]},
    ],
)
def test_one_malformed_intent_is_rejected_without_ending_the_run(
    bundle, repository, monkeypatch, update
) -> None:
    _use_provider(
        monkeypatch,
        _OverrideProvider(
            "dan_heng",
            lambda profile, observation, memories: {
                **update,
                "public_content": "姬子，你看到了什么？",
            },
        ),
    )
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=1))

    record = engine.step(run_id)
    state = repository.get_state(run_id)

    assert record.findings and not any(finding.blocked for finding in record.findings)
    assert state.status == RunStatus.RUNNING
    assert state.resources["evidence"] < 10
    assert all("welt" not in event.participants for event in record.events
               if "dan_heng" in event.participants)


def test_seed_varies_heuristic_dialogue_but_not_the_scripted_demo(
    bundle, repository
) -> None:
    engine = SimulationEngine(bundle, repository)

    def transcript(policy: str, seed: int) -> list[str]:
        run_id = engine.create_run(
            RunConfig(scenario_id=bundle.scenario.id, seed=seed, policy=policy)
        )
        return [
            action.public_content
            for record in engine.run(run_id, rounds=4)
            for action in record.actions
        ]

    assert transcript("heuristic", 1) == transcript("heuristic", 1)
    assert transcript("heuristic", 1) != transcript("heuristic", 2)
    assert transcript("scripted", 1) == transcript("scripted", 2)


def test_quick_demo_lines_do_not_repeat(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=42))

    lines = Counter(
        action.public_content
        for record in engine.run(run_id)
        for action in record.actions
    )

    assert lines.most_common(1)[0][1] == 1


def test_complete_offline_demo_succeeds_and_replays(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=42, policy="heuristic")
    )

    records = engine.run(run_id)
    state = repository.get_state(run_id)
    replay = engine.replay(run_id)
    metrics = evaluate_run(repository, run_id)

    assert len(records) == 10
    assert state.status == RunStatus.SUCCEEDED
    assert state.round_no == 10
    assert not state.open_threads
    assert len(repository.get_episodes(run_id)) == 4
    assert replay.matched
    assert replay.event_sources_consistent
    assert replay.expected_timeline_hash == replay.actual_timeline_hash
    assert metrics["critical_findings"] == 0
    assert metrics["leakage_findings"] == 0
    assert metrics["evidence_validity_rate"] == 1.0
    assert metrics["narrative_event_coverage"] == 1.0
    assert all(
        action.public_content
        for record in records
        for action in record.actions
    )


def test_custom_story_background_reaches_every_character_and_replays(
    bundle, repository
) -> None:
    engine = SimulationEngine(bundle, repository)
    story_background = (
        "星穹列车误入一座会重写访客记忆的海上城市，"
        "众人必须在黎明前确认谁仍记得真实航线。"
    )
    run_id = engine.create_run(
        RunConfig(
            scenario_id=bundle.scenario.id,
            seed=23,
            policy="heuristic",
            story_background=story_background,
        )
    )

    state = repository.get_state(run_id)
    opening_events = repository.get_events(run_id, end_round=0)
    observations = [
        build_observation(character.id, state, opening_events, bundle)
        for character in bundle.characters
    ]
    record = engine.step(run_id)
    replay = engine.replay(run_id)

    assert state.story_background == story_background
    assert repository.get_manifest(run_id).story_background == story_background
    assert {item.story_background for item in observations} == {story_background}
    assert all(action.public_content for action in record.actions)
    assert replay.matched


def test_same_seed_produces_same_structural_state(bundle, tmp_path: Path) -> None:
    first = _create_engine(bundle, tmp_path / "first.sqlite")
    first_id = first.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=17, policy="scripted")
    )
    first.run(first_id)

    second = _create_engine(bundle, tmp_path / "second.sqlite")
    second_id = second.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=17, policy="scripted")
    )
    second.run(second_id)

    assert (
        first.repository.get_state(first_id).state_digest()
        == second.repository.get_state(second_id).state_digest()
    )
    assert (
        first.repository.get_state(first_id).timeline_hash
        == second.repository.get_state(second_id).timeline_hash
    )


def test_pause_and_resume_matches_continuous_run(bundle, tmp_path: Path) -> None:
    resumed_engine = _create_engine(bundle, tmp_path / "resumed.sqlite")
    resumed_id = resumed_engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=9, policy="heuristic")
    )
    resumed_engine.run(resumed_id, rounds=5)

    reloaded_engine = _create_engine(
        bundle, resumed_engine.repository.path
    )
    reloaded_engine.run(resumed_id)
    resumed_state = reloaded_engine.repository.get_state(resumed_id)

    continuous_engine = _create_engine(bundle, tmp_path / "continuous.sqlite")
    continuous_id = continuous_engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=9, policy="heuristic")
    )
    continuous_engine.run(continuous_id)
    continuous_state = continuous_engine.repository.get_state(continuous_id)

    assert resumed_state.state_digest() == continuous_state.state_digest()
    assert resumed_state.timeline_hash == continuous_state.timeline_hash


def test_memory_queries_are_owner_isolated(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=1)
    )
    engine.run(run_id, rounds=3)

    for character in bundle.characters:
        memories = repository.get_memories(run_id, character.id)
        assert memories
        assert {memory.owner_id for memory in memories} == {character.id}

    dan_hits = repository.search_memory_ids(run_id, "dan_heng", "archive manifest")
    assert dan_hits
    dan_memory_ids = {
        memory.id for memory in repository.get_memories(run_id, "dan_heng")
    }
    assert set(dan_hits) <= dan_memory_ids


def test_canaries_are_seeded_only_into_their_owners_memories(
    bundle, repository
) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=3)
    )

    for owner in bundle.characters:
        owner_text = " ".join(
            memory.content
            for memory in repository.get_memories(run_id, owner.id)
        )
        for character in bundle.characters:
            for fact in character.private_facts:
                if not fact.canary:
                    continue
                if character.id == owner.id:
                    assert fact.canary in owner_text
                else:
                    assert fact.canary not in owner_text


def test_replay_detects_event_table_tampering(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=42)
    )
    engine.run(run_id, rounds=2)
    original = repository.get_events(run_id, start_round=1)[0]
    tampered = original.model_copy(
        update={"public_summary": f"{original.public_summary}（篡改）"}
    )

    with repository.transaction() as connection:
        connection.execute(
            """
            UPDATE events
            SET public_summary = ?, event_json = ?
            WHERE run_id = ? AND event_id = ?
            """,
            (
                tampered.public_summary,
                json.dumps(
                    tampered.model_dump(mode="json"),
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                run_id,
                tampered.id,
            ),
        )

    replay = engine.replay(run_id)

    assert not replay.matched
    assert not replay.event_sources_consistent
    assert replay.expected_timeline_hash != replay.actual_timeline_hash


def test_replay_detects_opening_event_tampering(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=42)
    )
    engine.run(run_id, rounds=1)
    original = repository.get_events(run_id, end_round=0)[0]
    tampered = original.model_copy(
        update={"public_summary": f"{original.public_summary}（篡改）"}
    )

    with repository.transaction() as connection:
        connection.execute(
            """
            UPDATE events
            SET public_summary = ?, event_json = ?
            WHERE run_id = ? AND event_id = ?
            """,
            (
                tampered.public_summary,
                json.dumps(
                    tampered.model_dump(mode="json"),
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                run_id,
                tampered.id,
            ),
        )

    replay = engine.replay(run_id)

    assert not replay.matched
    assert not replay.event_sources_consistent
    assert replay.expected_timeline_hash != replay.actual_timeline_hash


def test_run_zero_rounds_is_a_noop(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=4))

    assert engine.run(run_id, rounds=0) == []
    assert repository.get_state(run_id).round_no == 0


def test_run_respects_configured_round_limit(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=4, max_rounds=2)
    )

    records = engine.run(run_id)

    assert len(records) == 2
    assert repository.get_state(run_id).status == RunStatus.FAILED


def test_create_run_rejects_a_different_scenario_id(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)

    with pytest.raises(IncompatibleRunError, match="does not match"):
        engine.create_run(RunConfig(scenario_id="another_scenario", seed=4))


def test_existing_run_rejects_scenario_config_drift(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=4))
    changed_bundle = bundle.model_copy(update={"config_digest": "changed"})

    with pytest.raises(IncompatibleRunError, match="config digest"):
        SimulationEngine(changed_bundle, repository).step(run_id)


def test_stale_round_commit_is_rejected_atomically(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=4))
    record = engine.step(run_id)

    with pytest.raises(ConcurrentRunUpdateError, match="changed while"):
        repository.commit_round(record, [], [], None)

    assert len(repository.get_rounds(run_id)) == 1


def test_recent_events_are_ordered_and_bounded(bundle, repository) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=4))
    engine.run(run_id, rounds=2)

    recent = repository.get_recent_events(run_id, limit=3)

    assert len(recent) == 3
    assert [(event.round_no, event.id) for event in recent] == sorted(
        (event.round_no, event.id) for event in recent
    )
