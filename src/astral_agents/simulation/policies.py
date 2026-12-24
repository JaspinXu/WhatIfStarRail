from __future__ import annotations

import json
import os
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from astral_agents.companion import clean_reply
from astral_agents.domain.models import (
    ActionIntent,
    ActionType,
    CharacterProfile,
    Memory,
    ModelCallTrace,
    ObservationPacket,
    ScenarioBundle,
)
from astral_agents.simulation.dialogue import compose

PROMPT_PATH = (
    Path(__file__).resolve().parents[3] / "prompts" / "character_decision" / "system_v2.txt"
)

FALLBACK_REASON_LABELS = {
    "missing_api_key": "未配置 API Key",
    "sdk_missing": "未安装 openai SDK",
    "timeout": "请求超时",
    "connection_error": "无法连接模型端点",
    "auth_error": "鉴权失败",
    "rate_limited": "触发限流",
    "not_found": "模型或端点不存在",
    "bad_request": "请求被端点拒绝",
    "provider_error": "模型调用失败",
    "empty_response": "模型返回空内容",
    "invalid_json": "输出不是合法 JSON",
    "schema_error": "JSON 字段不符合行动结构",
}


@dataclass(frozen=True)
class DecisionOutcome:
    action: ActionIntent
    trace: ModelCallTrace | None = None


class DecisionRandom(random.Random):
    """Per-actor, per-round RNG that also carries the run seed for stable styling."""

    run_seed: int = 0


class DecisionProvider(Protocol):
    def decide(
        self,
        profile: CharacterProfile,
        observation: ObservationPacket,
        memories: list[Memory],
        bundle: ScenarioBundle,
        rng: random.Random,
    ) -> DecisionOutcome: ...


class HeuristicDecisionProvider:
    """An offline policy that consumes only an actor's filtered context.

    The run seed changes which line each character says and whom it asks when
    several people are present; the decision order itself is fixed.
    """

    seeded = True

    def decide(
        self,
        profile: CharacterProfile,
        observation: ObservationPacket,
        memories: list[Memory],
        bundle: ScenarioBundle,
        rng: random.Random,
    ) -> DecisionOutcome:
        round_no = observation.round_no
        action_id = f"A-{round_no:03d}-{profile.id}"
        evidence_ids = _memory_evidence(memories, observation.accessible_event_ids)
        known = set(observation.known_clue_ids)
        shared = set(observation.shared_clue_ids)
        locations = bundle.scenario.location_map
        here = locations[observation.current_location].display_name

        style_seed = self._style_seed(rng)

        def line(kind: str, **context: str) -> str:
            return compose(profile.id, kind, round_no, style_seed, **context)

        def briefed(text: str) -> str:
            return _with_background(text, observation, profile, bundle, style_seed)

        discoverable_here = [
            clue
            for clue in bundle.scenario.clues
            if clue.location_id == observation.current_location
            and clue.earliest_round <= round_no
            and (not clue.discoverers or profile.id in clue.discoverers)
            and clue.id not in known
        ]
        if discoverable_here:
            clue = sorted(discoverable_here, key=lambda item: item.id)[0]
            return DecisionOutcome(
                ActionIntent(
                    id=action_id,
                    actor_id=profile.id,
                    round_no=round_no,
                    action_type=ActionType.INVESTIGATE,
                    location_id=observation.current_location,
                    target_ids=[clue.id],
                    intended_effects=["核验现场证据"],
                    evidence_event_ids=evidence_ids[:2],
                    confidence=0.82,
                    public_content=briefed(line("investigate", place=here)),
                    rationale=f"当前位置可能推进目标：{profile.goals[0].description}",
                )
            )

        unshared = sorted(known - shared)
        if unshared and round_no >= profile.strategy.reveal_after_round:
            clue_id = unshared[0]
            clue = bundle.scenario.clue_map[clue_id]
            return DecisionOutcome(
                ActionIntent(
                    id=action_id,
                    actor_id=profile.id,
                    round_no=round_no,
                    action_type=ActionType.REVEAL,
                    target_ids=[clue_id],
                    public_content=line("reveal", clue=clue.display_name),
                    intended_effects=["将已验证线索加入团队证据链"],
                    evidence_event_ids=_evidence_for_clue(memories, clue_id) or evidence_ids[:2],
                    confidence=0.91,
                    rationale="独立线索尚未进入团队共享集合。",
                )
            )

        repair_id = profile.strategy.repair_resource
        if (
            repair_id
            and repair_id in observation.visible_resources
            and repair_id in observation.repairable_resources
        ):
            definition = bundle.scenario.resource_map[repair_id]
            ratio = observation.visible_resources[repair_id] / definition.maximum
            if ratio < 0.72 and (known or round_no >= 3):
                return DecisionOutcome(
                    ActionIntent(
                        id=action_id,
                        actor_id=profile.id,
                        round_no=round_no,
                        action_type=ActionType.USE_RESOURCE,
                        target_ids=[repair_id],
                        location_id=observation.current_location,
                        public_content=line(
                            "repair",
                            resource=definition.display_name,
                            percent=f"{ratio:.0%}",
                        ),
                        intended_effects=[f"修复资源 {repair_id}"],
                        evidence_event_ids=evidence_ids[:1],
                        confidence=0.79,
                        rationale=f"{definition.display_name}当前仅为{ratio:.0%}。",
                    )
                )

        destination = _next_destination(profile, observation, bundle)
        if destination and destination != observation.current_location:
            return DecisionOutcome(
                ActionIntent(
                    id=action_id,
                    actor_id=profile.id,
                    round_no=round_no,
                    action_type=ActionType.MOVE,
                    target_ids=[destination],
                    location_id=destination,
                    intended_effects=["前往下一调查区域"],
                    evidence_event_ids=evidence_ids[:1],
                    confidence=0.74,
                    public_content=briefed(
                        line(
                            "move",
                            origin=here,
                            destination=locations[destination].display_name,
                        )
                    ),
                    rationale="当前区域没有新的可验证线索，转向下一优先地点。",
                )
            )

        if observation.visible_characters:
            target = self._pick_target(sorted(observation.visible_characters), rng)
            return DecisionOutcome(
                ActionIntent(
                    id=action_id,
                    actor_id=profile.id,
                    round_no=round_no,
                    action_type=ActionType.ASK,
                    target_ids=[target],
                    public_content=line(
                        "ask", target=bundle.character_map[target].display_name
                    ),
                    intended_effects=["核对双方观察"],
                    evidence_event_ids=evidence_ids[:2],
                    confidence=0.66,
                    rationale="通过现场交流寻找证据之间的对应关系。",
                )
            )

        return DecisionOutcome(
            ActionIntent(
                id=action_id,
                actor_id=profile.id,
                round_no=round_no,
                action_type=ActionType.WAIT,
                public_content=line("wait"),
                intended_effects=["等待新的可见事件"],
                evidence_event_ids=evidence_ids[:1],
                confidence=0.58,
                rationale="没有安全且能推进目标的行动。",
            )
        )

    def _style_seed(self, rng: random.Random) -> int:
        return getattr(rng, "run_seed", 0)

    def _pick_target(self, candidates: list[str], rng: random.Random) -> str:
        return rng.choice(candidates)


class ScriptedDecisionProvider(HeuristicDecisionProvider):
    """The golden-demo policy: the same trajectory and lines for every seed."""

    seeded = False

    def _style_seed(self, rng: random.Random) -> int:
        return 0

    def _pick_target(self, candidates: list[str], rng: random.Random) -> str:
        return candidates[0]


class DecisionDraft(BaseModel):
    """The JSON object the model must return; lenient about harmless variations."""

    model_config = ConfigDict(extra="ignore")
    action_type: ActionType
    target_ids: list[str] = Field(default_factory=list)
    location_id: str | None = None
    public_content: str = Field(min_length=1, max_length=500)
    intended_effects: list[str] = Field(default_factory=list)
    evidence_event_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0, le=1)
    rationale: str = ""

    @field_validator("action_type", mode="before")
    @classmethod
    def _normalize_action(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("target_ids", "intended_effects", "evidence_event_ids", mode="before")
    @classmethod
    def _listify(cls, value: Any) -> Any:
        if value is None:
            return []
        if isinstance(value, str):
            return [value] if value.strip() else []
        return value

    @field_validator("location_id", mode="before")
    @classmethod
    def _blank_location(cls, value: Any) -> Any:
        return (value.strip() or None) if isinstance(value, str) else value

    @field_validator("public_content", mode="before")
    @classmethod
    def _trim_content(cls, value: Any) -> Any:
        return value.strip()[:500] if isinstance(value, str) else value

    @field_validator("confidence", mode="before")
    @classmethod
    def _clamp_confidence(cls, value: Any) -> Any:
        if isinstance(value, int | float) and not isinstance(value, bool):
            return min(1.0, max(0.0, float(value)))
        return value

    @field_validator("rationale", mode="before")
    @classmethod
    def _null_rationale(cls, value: Any) -> Any:
        return "" if value is None else value


class DecisionParseError(ValueError):
    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_decision_text(text: str | None) -> DecisionDraft:
    """Parse a model reply into a draft, tolerating code fences, <think> blocks and stray prose."""
    stripped = clean_reply(text or "")
    if not stripped:
        raise DecisionParseError("empty_response", "模型没有返回内容")
    cleaned = _FENCE.sub("", stripped)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise DecisionParseError("invalid_json", f"未找到 JSON 对象：{stripped[:200]}")
    try:
        payload = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise DecisionParseError("invalid_json", f"{exc}：{stripped[:200]}") from exc
    if not isinstance(payload, dict):
        raise DecisionParseError("invalid_json", "JSON 顶层不是对象")
    try:
        return DecisionDraft.model_validate(payload)
    except ValidationError as exc:
        fields = ", ".join(
            ".".join(str(part) for part in error["loc"]) for error in exc.errors()
        )
        raise DecisionParseError("schema_error", f"字段无效：{fields}") from exc


class OpenAIDecisionProvider:
    """Ask an OpenAI-compatible Chat Completions endpoint for one intent per actor.

    One client is created lazily per provider and released by ``close()``; the
    engine opens one provider per ``run``/``step`` call. Every call that does not
    yield a usable intent falls back to the offline policy and records why.
    """

    def __init__(
        self,
        model: str,
        fallback: DecisionProvider | None = None,
        *,
        client: Any | None = None,
        timeout: float = 45.0,
        max_retries: int = 1,
    ) -> None:
        self.model = model
        self.fallback = fallback or HeuristicDecisionProvider()
        self._client = client
        self._owns_client = client is None
        self._timeout = timeout
        self._max_retries = max_retries
        self._json_mode = True
        self._system_prompt = PROMPT_PATH.read_text(encoding="utf-8")

    def close(self) -> None:
        if self._client is not None and self._owns_client:
            close = getattr(self._client, "close", None)
            if callable(close):
                close()
            self._client = None

    def _create_client(self) -> Any:
        from openai import OpenAI, Timeout

        # A dead endpoint should fail fast; a slow model still gets the full budget.
        # openai.Timeout is whichever HTTP library this SDK uses (httpx before 3.0, httpx2
        # since); an httpx.Timeout is rejected by openai 3.
        timeout = Timeout(self._timeout, connect=min(10.0, self._timeout))
        return OpenAI(timeout=timeout, max_retries=self._max_retries)

    def decide(
        self,
        profile: CharacterProfile,
        observation: ObservationPacket,
        memories: list[Memory],
        bundle: ScenarioBundle,
        rng: random.Random,
    ) -> DecisionOutcome:
        started = time.perf_counter()
        call = _CallContext(self, profile, observation, memories, bundle, rng, started)
        if self._client is None and not os.getenv("OPENAI_API_KEY"):
            return call.fallback("missing_api_key", "OPENAI_API_KEY 未配置")
        try:
            if self._client is None:
                self._client = self._create_client()
        except ImportError:
            return call.fallback("sdk_missing", "pip install -e .[llm]")

        messages = [
            {"role": "system", "content": self._system_prompt},
            {
                "role": "user",
                "content": json.dumps(
                    _decision_context(profile, observation, memories, bundle),
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            },
        ]
        try:
            response = self._complete(messages)
        except Exception as exc:
            if not (self._json_mode and _rejects_response_format(exc)):
                return call.fallback(_classify_error(exc), str(exc))
            # Some compatible endpoints do not support JSON mode; the prompt
            # still demands a JSON object, so retry once without it.
            self._json_mode = False
            call.retries = 1
            try:
                response = self._complete(messages)
            except Exception as retry_exc:
                return call.fallback(_classify_error(retry_exc), str(retry_exc))

        usage = getattr(response, "usage", None)
        call.input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        call.output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        choices = getattr(response, "choices", None) or []
        content = choices[0].message.content if choices else None
        try:
            draft = parse_decision_text(content)
        except DecisionParseError as exc:
            return call.fallback(exc.reason, exc.detail)

        citable = set(observation.accessible_event_ids) | {
            event_id for memory in memories for event_id in memory.source_event_ids
        }
        evidence = [
            event_id for event_id in dict.fromkeys(draft.evidence_event_ids)
            if event_id in citable
        ]
        notes = []
        dropped = sorted(set(draft.evidence_event_ids) - set(evidence))
        if dropped:
            notes.append(f"已移除不可引用的证据事件：{', '.join(dropped)}")
        action = ActionIntent(
            id=f"A-{observation.round_no:03d}-{profile.id}",
            actor_id=profile.id,
            round_no=observation.round_no,
            **draft.model_dump(exclude={"evidence_event_ids"}),
            evidence_event_ids=evidence,
        )
        return DecisionOutcome(action=action, trace=call.trace(notes=notes))

    def _complete(self, messages: list[dict[str, str]]) -> Any:
        options: dict[str, Any] = {"model": self.model, "messages": messages}
        if self._json_mode:
            options["response_format"] = {"type": "json_object"}
        return self._client.chat.completions.create(**options)


@dataclass
class _CallContext:
    provider: OpenAIDecisionProvider
    profile: CharacterProfile
    observation: ObservationPacket
    memories: list[Memory]
    bundle: ScenarioBundle
    rng: random.Random
    started: float
    retries: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def trace(self, **extra: Any) -> ModelCallTrace:
        return ModelCallTrace(
            provider="openai-compatible",
            model=self.provider.model,
            actor_id=self.profile.id,
            round_no=self.observation.round_no,
            duration_ms=int((time.perf_counter() - self.started) * 1000),
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            retries=self.retries,
            **extra,
        )

    def fallback(self, reason: str, detail: str) -> DecisionOutcome:
        outcome = self.provider.fallback.decide(
            self.profile, self.observation, self.memories, self.bundle, self.rng
        )
        key = os.getenv("OPENAI_API_KEY")
        if key:
            detail = detail.replace(key, "***")
        label = FALLBACK_REASON_LABELS.get(reason, reason)
        return DecisionOutcome(
            action=outcome.action,
            trace=self.trace(
                fallback=True,
                fallback_reason=reason,
                error=f"{label}：{detail[:300]}",
            ),
        )


def _decision_context(
    profile: CharacterProfile,
    observation: ObservationPacket,
    memories: list[Memory],
    bundle: ScenarioBundle,
) -> dict[str, Any]:
    scenario = bundle.scenario
    return {
        "character": {
            "id": profile.id,
            "display_name": profile.display_name,
            "values": profile.values,
            "behavioral_rules": profile.behavioral_rules,
            "hard_constraints": profile.hard_constraints,
            "speech_style": profile.speech_style.model_dump(mode="json"),
            "goals": [goal.model_dump(mode="json") for goal in observation.active_goals],
        },
        "observation": observation.model_dump(mode="json"),
        "retrieved_memories": [
            {
                "content": memory.content,
                "source_event_ids": memory.source_event_ids,
                "created_round": memory.created_round,
                "kind": memory.kind.value,
            }
            for memory in memories
        ],
        "reference": {
            "location_names": {
                location.id: location.display_name for location in scenario.locations
            },
            "character_names": {
                character.id: character.display_name for character in bundle.characters
            },
            "resource_names": {
                resource.id: resource.display_name for resource in scenario.resources
            },
            "known_clue_names": {
                clue_id: scenario.clue_map[clue_id].display_name
                for clue_id in observation.known_clue_ids
            },
        },
    }


def _rejects_response_format(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    text = str(exc).lower()
    return status in {400, 422} and ("response_format" in text or "json_object" in text)


def _classify_error(exc: Exception) -> str:
    try:
        import openai
    except ImportError:  # pragma: no cover - the SDK produced the exception
        return "provider_error"
    checks = [
        ("APITimeoutError", "timeout"),
        ("APIConnectionError", "connection_error"),
        ("AuthenticationError", "auth_error"),
        ("PermissionDeniedError", "auth_error"),
        ("RateLimitError", "rate_limited"),
        ("NotFoundError", "not_found"),
        ("BadRequestError", "bad_request"),
        ("UnprocessableEntityError", "bad_request"),
    ]
    for name, reason in checks:
        error_type = getattr(openai, name, None)
        if error_type is not None and isinstance(exc, error_type):
            return reason
    return "provider_error"


def provider_for(policy: str, model: str) -> DecisionProvider:
    if policy == "llm":
        return OpenAIDecisionProvider(model)
    if policy == "scripted":
        return ScriptedDecisionProvider()
    return HeuristicDecisionProvider()


def _memory_evidence(memories: list[Memory], accessible: list[str]) -> list[str]:
    allowed = set(accessible)
    return list(
        dict.fromkeys(
            event_id
            for memory in memories
            for event_id in memory.source_event_ids
            if event_id in allowed
        )
    )


def _evidence_for_clue(memories: list[Memory], clue_id: str) -> list[str]:
    # Own memories are always citable, even after they leave the observation window.
    return list(
        dict.fromkeys(
            event_id
            for memory in memories
            if clue_id in memory.tags
            for event_id in memory.source_event_ids
        )
    )[:3]


def _next_destination(
    profile: CharacterProfile,
    observation: ObservationPacket,
    bundle: ScenarioBundle,
) -> str | None:
    current = observation.current_location
    priorities = profile.strategy.investigation_priorities
    known_clues = set(observation.known_clue_ids)
    eligible_locations = {
        clue.location_id
        for clue in bundle.scenario.clues
        if clue.id not in known_clues
        and clue.earliest_round <= observation.round_no
        and (not clue.discoverers or profile.id in clue.discoverers)
    }
    desired = next(
        (location for location in priorities if location in eligible_locations),
        priorities[observation.round_no % len(priorities)] if priorities else current,
    )
    if desired == current:
        return current
    if desired in bundle.scenario.adjacency[current]:
        return desired
    neighbors = bundle.scenario.adjacency[current]
    for neighbor in neighbors:
        if desired in bundle.scenario.adjacency.get(neighbor, []):
            return neighbor
    return sorted(neighbors)[0] if neighbors else None


def _with_background(
    content: str,
    observation: ObservationPacket,
    profile: CharacterProfile,
    bundle: ScenarioBundle,
    style_seed: int,
) -> str:
    """On round 1, one seed-chosen character restates the shared story background."""
    if observation.round_no != 1 or not observation.story_background.strip():
        return content
    briefers = sorted(character.id for character in bundle.characters)
    if profile.id != briefers[style_seed % len(briefers)]:
        return content
    compact = " ".join(observation.story_background.split())
    compact = re.sub(r"(?<=[^\x00-\x7f]) (?=[^\x00-\x7f])", "", compact)
    anchor = compact[:40] + ("…" if len(compact) > 40 else "")
    return f"先对齐前提：{anchor} {content}"
