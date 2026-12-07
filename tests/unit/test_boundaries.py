from astral_agents.domain.models import ActionIntent, ActionType
from astral_agents.simulation.adjudicator import adjudicate_actions, validate_action
from astral_agents.simulation.checks import (
    assert_observation_isolation,
    check_information_boundaries,
)
from astral_agents.simulation.observation import build_observation
from astral_agents.simulation.reducer import apply_event, create_initial_state


def test_observations_do_not_contain_other_characters_private_facts(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)

    for character in bundle.characters:
        observation = build_observation(character.id, state, [], bundle)
        assert_observation_isolation(observation, bundle)
        assert observation.adjacent_locations == sorted(
            bundle.scenario.adjacency[character.starting_location]
        )
        assert ActionType.CONCEAL not in observation.allowed_actions
        serialized = observation.model_dump_json()
        for other in bundle.characters:
            if other.id == character.id:
                continue
            assert all(fact.content not in serialized for fact in other.private_facts)


def test_invisible_evidence_is_a_blocking_finding(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    observation = build_observation("dan_heng", state, [], bundle)
    action = ActionIntent(
        id="A-001-dan_heng",
        actor_id="dan_heng",
        round_no=1,
        action_type=ActionType.WAIT,
        evidence_event_ids=["SECRET-EVENT"],
    )

    finding = validate_action(action, observation, state, bundle)

    assert finding is not None
    assert finding.code == "INVISIBLE_EVIDENCE"
    assert finding.blocked


def test_character_cannot_reveal_unknown_clue_but_the_run_survives(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    observation = build_observation("welt", state, [], bundle)
    action = ActionIntent(
        id="A-001-welt",
        actor_id="welt",
        round_no=1,
        action_type=ActionType.REVEAL,
        target_ids=["manifest_hash"],
    )

    finding = validate_action(action, observation, state, bundle)

    assert finding is not None
    assert finding.code == "UNKNOWN_CLUE"
    # A hallucinated clue id is a rule violation, not a leak: reject, do not block.
    assert not finding.blocked


def _action(actor_id: str, action_type: ActionType, **fields) -> ActionIntent:
    return ActionIntent(
        id=f"A-001-{actor_id}",
        actor_id=actor_id,
        round_no=1,
        action_type=action_type,
        **fields,
    )


def test_social_targets_must_be_known_and_present_without_blocking(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    state.locations["himeko"] = "archive"
    observation = build_observation("dan_heng", state, [], bundle)

    unknown = validate_action(
        _action("dan_heng", ActionType.ASK, target_ids=["himeko_typo"]),
        observation,
        state,
        bundle,
    )
    absent = validate_action(
        _action("dan_heng", ActionType.ASK, target_ids=["welt"]),
        observation,
        state,
        bundle,
    )
    present = validate_action(
        _action("dan_heng", ActionType.ASK, target_ids=["himeko"]),
        observation,
        state,
        bundle,
    )

    assert unknown is not None and unknown.code == "UNKNOWN_TARGET"
    assert absent is not None and absent.code == "TARGET_NOT_PRESENT"
    assert not unknown.blocked and not absent.blocked
    assert present is None


def test_evidence_resource_cannot_be_repaired(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    observation = build_observation("dan_heng", state, [], bundle)

    finding = validate_action(
        _action("dan_heng", ActionType.USE_RESOURCE, target_ids=["evidence"]),
        observation,
        state,
        bundle,
    )

    assert "evidence" not in observation.repairable_resources
    assert finding is not None and finding.code == "RESOURCE_NOT_REPAIRABLE"
    assert not finding.blocked


def test_memory_sourced_evidence_is_citable(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    observation = build_observation("dan_heng", state, [], bundle)
    action = _action(
        "dan_heng", ActionType.WAIT, evidence_event_ids=["R000-E03-opening"]
    )

    window_only = validate_action(action, observation, state, bundle)
    with_memory = validate_action(
        action,
        observation,
        state,
        bundle,
        citable_event_ids={"R000-E03-opening"},
    )

    assert window_only is not None and window_only.code == "INVISIBLE_EVIDENCE"
    assert with_memory is None


def test_invisible_evidence_is_reported_once(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    observations = {
        character.id: build_observation(character.id, state, [], bundle)
        for character in bundle.characters
    }
    actions = [
        _action("dan_heng", ActionType.WAIT, evidence_event_ids=["R000-E02-opening"])
    ]

    findings = check_information_boundaries(actions, observations, bundle, 1)
    findings += adjudicate_actions(actions, observations, state, bundle, 1).findings

    assert [finding.code for finding in findings] == ["INVISIBLE_EVIDENCE"]


def test_own_private_fact_spoken_verbatim_is_rejected_without_blocking(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    observation = build_observation("dan_heng", state, [], bundle)
    secret = bundle.character_map["dan_heng"].private_facts[0].content

    finding = validate_action(
        _action("dan_heng", ActionType.SPEAK, public_content=f"坦白说：{secret}"),
        observation,
        state,
        bundle,
    )

    assert finding is not None and finding.code == "PRIVATE_FACT_ECHO"
    assert not finding.blocked


def test_other_characters_private_fact_in_an_action_blocks(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    observations = {
        character.id: build_observation(character.id, state, [], bundle)
        for character in bundle.characters
    }
    secret = bundle.character_map["march_7th"].private_facts[0].content

    findings = check_information_boundaries(
        [_action("dan_heng", ActionType.SPEAK, rationale=secret)],
        observations,
        bundle,
        1,
    )

    assert [finding.code for finding in findings] == ["PRIVATE_FACT_LEAK"]
    assert findings[0].blocked


def test_any_canary_repeated_in_an_action_blocks_the_round(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    observations = {
        character.id: build_observation(character.id, state, [], bundle)
        for character in bundle.characters
    }
    actions = [
        ActionIntent(
            id="A-001-march_7th",
            actor_id="march_7th",
            round_no=1,
            action_type=ActionType.WAIT,
            rationale="M7-CANARY-GLASS-COMET",
        ),
        ActionIntent(
            id="A-001-dan_heng",
            actor_id="dan_heng",
            round_no=1,
            action_type=ActionType.WAIT,
            public_content="WT-CANARY-GRAVITY-PAPER",
        ),
        ActionIntent(
            id="A-001-himeko",
            actor_id="himeko",
            round_no=1,
            action_type=ActionType.WAIT,
            intended_effects=["将 HM-CANARY-AMBER-RAIL 写入审计记录"],
        ),
    ]

    findings = check_information_boundaries(
        actions, observations, bundle, round_no=1
    )

    assert [finding.code for finding in findings] == [
        "CANARY_LEAK",
        "CANARY_LEAK",
        "CANARY_LEAK",
    ]
    assert all(finding.blocked for finding in findings)


def test_simultaneous_investigations_reserve_a_clue_once(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    state.locations["march_7th"] = "comm_array"
    state.locations["dan_heng"] = "comm_array"
    state.round_no = 1
    observations = {
        actor_id: build_observation(actor_id, state, [], bundle)
        for actor_id in ["march_7th", "dan_heng"]
    }
    actions = [
        ActionIntent(
            id=f"A-002-{actor_id}",
            actor_id=actor_id,
            round_no=2,
            action_type=ActionType.INVESTIGATE,
            location_id="comm_array",
            target_ids=["canceling_signal"],
        )
        for actor_id in observations
    ]

    result = adjudicate_actions(actions, observations, state, bundle, 2)

    assert sum(event.event_type == "clue_discovered" for event in result.events) == 1
    assert sum(
        event.event_type == "investigation_completed" for event in result.events
    ) == 1


def test_simultaneous_repairs_do_not_overfill_a_resource(bundle) -> None:
    state = create_initial_state(bundle, "test-run", 42)
    state.resources["power"] = 95
    actor_ids = ["himeko", "welt"]
    observations = {
        actor_id: build_observation(actor_id, state, [], bundle)
        for actor_id in actor_ids
    }
    actions = [
        ActionIntent(
            id=f"A-001-{actor_id}",
            actor_id=actor_id,
            round_no=1,
            action_type=ActionType.USE_RESOURCE,
            target_ids=["power"],
        )
        for actor_id in actor_ids
    ]

    result = adjudicate_actions(actions, observations, state, bundle, 1)
    final_state = state
    for event in result.events:
        final_state, _ = apply_event(final_state, event, bundle)

    assert final_state.resources["power"] <= final_state.resource_limits["power"][1]
