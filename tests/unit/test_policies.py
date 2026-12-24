import json
import random
from types import SimpleNamespace

import pytest

from astral_agents.domain.models import ActionType, RunConfig
from astral_agents.evaluation.metrics import evaluate_run
from astral_agents.simulation.engine import SimulationEngine
from astral_agents.simulation.observation import build_observation
from astral_agents.simulation.policies import (
    OpenAIDecisionProvider,
    parse_decision_text,
)
from astral_agents.simulation.reducer import create_initial_state


class FakeStatusError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


class FakeClient:
    def __init__(self, replies) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []
        self.closed = False
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=reply))],
            usage=SimpleNamespace(prompt_tokens=120, completion_tokens=30),
        )

    def close(self) -> None:
        self.closed = True


def _draft(**fields) -> str:
    payload = {
        "action_type": "investigate",
        "target_ids": [],
        "location_id": "archive",
        "public_content": "先查档案。",
        "intended_effects": ["核验现场证据"],
        "evidence_event_ids": [],
        "confidence": 0.7,
        "rationale": "档案室有未核验的记录。",
    }
    payload.update(fields)
    return json.dumps(payload, ensure_ascii=False)


def _decide(bundle, client, memories=()):
    state = create_initial_state(bundle, "test-run", 1)
    observation = build_observation("dan_heng", state, [], bundle)
    provider = OpenAIDecisionProvider("test-model", client=client)
    outcome = provider.decide(
        bundle.character_map["dan_heng"],
        observation,
        list(memories),
        bundle,
        random.Random(1),
    )
    return outcome, observation


@pytest.fixture(autouse=True)
def _api_key(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")


def test_chat_completions_json_mode_with_code_fence_is_parsed(bundle) -> None:
    client = FakeClient([f"```json\n{_draft()}\n```"])

    outcome, _ = _decide(bundle, client)

    request = client.calls[0]
    assert request["response_format"] == {"type": "json_object"}
    assert "JSON" in request["messages"][0]["content"]
    assert json.loads(request["messages"][1]["content"])["observation"]["adjacent_locations"]
    assert outcome.action.action_type == ActionType.INVESTIGATE
    assert outcome.action.public_content == "先查档案。"
    assert not outcome.trace.fallback
    assert (outcome.trace.input_tokens, outcome.trace.output_tokens) == (120, 30)


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ("我觉得应该先调查档案室。", "invalid_json"),
        ('{"action_type": "investigate", "public_content": "先查', "invalid_json"),
        (_draft(action_type="dance"), "schema_error"),
        ("", "empty_response"),
    ],
)
def test_malformed_model_output_falls_back_with_a_reason(bundle, reply, reason) -> None:
    outcome, _ = _decide(bundle, FakeClient([reply]))

    assert outcome.trace.fallback
    assert outcome.trace.fallback_reason == reason
    assert outcome.trace.error
    assert outcome.action.public_content  # the offline policy still acted


def test_missing_api_key_falls_back_without_a_client(bundle, monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")
    state = create_initial_state(bundle, "test-run", 1)
    observation = build_observation("dan_heng", state, [], bundle)
    provider = OpenAIDecisionProvider("test-model")

    outcome = provider.decide(
        bundle.character_map["dan_heng"], observation, [], bundle, random.Random(1)
    )

    assert outcome.trace.fallback_reason == "missing_api_key"
    assert provider._client is None


def test_endpoint_without_json_mode_is_retried_once_without_it(bundle) -> None:
    client = FakeClient(
        [FakeStatusError(400, "response_format json_object is not supported"), _draft()]
    )

    outcome, _ = _decide(bundle, client)

    assert "response_format" in client.calls[0]
    assert "response_format" not in client.calls[1]
    assert not outcome.trace.fallback
    assert outcome.trace.retries == 1


def test_api_errors_are_classified_and_the_key_is_redacted(bundle) -> None:
    client = FakeClient([FakeStatusError(500, "upstream failed for sk-test-key")])

    outcome, _ = _decide(bundle, client)

    assert outcome.trace.fallback_reason == "provider_error"
    assert "sk-test-key" not in outcome.trace.error


def test_uncitable_evidence_is_dropped_instead_of_discarding_the_decision(
    bundle, repository
) -> None:
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(RunConfig(scenario_id=bundle.scenario.id, seed=1))
    memories = repository.get_memories(run_id, "dan_heng")
    own_source = memories[0].source_event_ids[0]
    client = FakeClient(
        [_draft(evidence_event_ids=[own_source, "R000-E02-opening"])]
    )

    outcome, _ = _decide(bundle, client, memories)

    assert not outcome.trace.fallback
    assert outcome.action.evidence_event_ids == [own_source]
    assert "R000-E02-opening" in outcome.trace.notes[0]


def test_llm_run_opens_one_client_closes_it_and_reports_fallbacks(
    bundle, repository, monkeypatch
) -> None:
    created: list[FakeClient] = []

    def factory(self):
        client = FakeClient([_draft(location_id=None), "not json"])
        created.append(client)
        return client

    monkeypatch.setattr(OpenAIDecisionProvider, "_create_client", factory)
    engine = SimulationEngine(bundle, repository)
    run_id = engine.create_run(
        RunConfig(scenario_id=bundle.scenario.id, seed=1, policy="llm")
    )

    engine.run(run_id, rounds=2)
    metrics = evaluate_run(repository, run_id)

    assert len(created) == 1 and created[0].closed
    assert metrics["model_calls"] == 8
    assert metrics["model_fallbacks"] == 7
    assert metrics["model_fallback_reasons"] == {"invalid_json": 7}


def test_real_client_gets_a_short_connect_timeout(monkeypatch) -> None:
    pytest.importorskip("openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    client = OpenAIDecisionProvider("model", timeout=45.0)._create_client()
    try:
        assert (client.timeout.connect, client.timeout.read) == (10.0, 45.0)
    finally:
        client.close()


def test_parse_decision_text_tolerates_harmless_variations() -> None:
    draft = parse_decision_text(
        "好的：\n{" + '"action_type": "ASK", "target_ids": "himeko", '
        '"public_content": "姬子？", "confidence": 3, "extra": 1' + "}"
    )

    assert draft.action_type == ActionType.ASK
    assert draft.target_ids == ["himeko"]
    assert draft.confidence == 1.0


def test_parse_decision_text_strips_think_blocks_with_braces() -> None:
    reply = '<think>候选 {"action_type": "wait"}</think>\n```json\n' + _draft(public_content="确认证据。") + "\n```"
    draft = parse_decision_text(reply)
    assert draft.action_type == ActionType.INVESTIGATE
    assert draft.public_content == "确认证据。"

    orphan = '思考 {干扰} </think>\n' + _draft(public_content="继续推进。")
    assert parse_decision_text(orphan).public_content == "继续推进。"
