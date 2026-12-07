from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from astral_agents.domain.models import (
    CanonicalEvent,
    NarrativeEpisode,
    RoundRecord,
    RunConfig,
    RunManifest,
    RunStatus,
    ScenarioBundle,
    Severity,
    StateChange,
    StateDiff,
    ValidationFinding,
    WorldState,
)
from astral_agents.memory.service import MemoryService
from astral_agents.narrative.writer import TemplateNarrativeWriter
from astral_agents.simulation.adjudicator import adjudicate_actions
from astral_agents.simulation.checks import (
    check_information_boundaries,
    check_world_and_events,
    find_observation_leaks,
    private_text_owners,
)
from astral_agents.simulation.observation import build_observation
from astral_agents.simulation.policies import (
    DecisionProvider,
    DecisionRandom,
    provider_for,
)
from astral_agents.simulation.reducer import apply_event, create_initial_state
from astral_agents.storage.repository import SQLiteRepository

TERMINAL_STATUSES = {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.BLOCKED}


@dataclass(frozen=True)
class ReplayResult:
    run_id: str
    rounds_replayed: int
    expected_digest: str
    actual_digest: str
    expected_timeline_hash: str
    actual_timeline_hash: str
    event_sources_consistent: bool
    matched: bool


class IncompatibleRunError(ValueError):
    """Raised when a stored run does not belong to the loaded scenario bundle."""


class StoryBackgroundError(ValueError):
    """Raised when a shared story background would expose a character's private fact."""


class RunTerminalError(RuntimeError):
    """Raised when stepping a run that has already ended or used all its rounds."""


class SimulationEngine:
    def __init__(
        self,
        bundle: ScenarioBundle,
        repository: SQLiteRepository,
    ) -> None:
        self.bundle = bundle
        self.repository = repository
        self.memory = MemoryService(repository)
        self.narrative = TemplateNarrativeWriter()

    def create_run(self, config: RunConfig) -> str:
        if config.scenario_id != self.bundle.scenario.id:
            raise IncompatibleRunError(
                f"run config scenario {config.scenario_id!r} does not match "
                f"loaded scenario {self.bundle.scenario.id!r}"
            )
        if config.max_rounds and config.max_rounds > self.bundle.scenario.max_rounds:
            raise ValueError(
                f"max_rounds cannot exceed scenario limit "
                f"{self.bundle.scenario.max_rounds}"
            )
        suffix = uuid.uuid4().hex[:8]
        run_id = f"{self.bundle.scenario.id}-{config.seed}-{suffix}"
        story_background = (
            config.story_background or self.bundle.scenario.premise
        ).strip()
        exposed = private_text_owners(story_background, self.bundle)
        if exposed:
            names = "、".join(
                self.bundle.character_map[owner].display_name for owner in exposed
            )
            # The background reaches every observation, so it must not carry a
            # character's private fact or audit canary.
            raise StoryBackgroundError(
                f"故事背景包含{names}的私密事实原文或审计标记，请改写后再新建运行。"
            )
        state = create_initial_state(
            self.bundle,
            run_id,
            config.seed,
            story_background,
        )
        opening_events = self._opening_events()
        for event in opening_events:
            state, _ = apply_event(state, event, self.bundle)
        state.status = RunStatus.READY
        memories, beliefs = self.memory.form_memories(
            run_id, opening_events, self.bundle
        )
        memories.extend(
            self.memory.initial_private_memories(opening_events, self.bundle)
        )
        manifest = RunManifest(
            run_id=run_id,
            scenario_id=self.bundle.scenario.id,
            scenario_version=self.bundle.scenario.version,
            config_digest=self.bundle.config_digest,
            seed=config.seed,
            policy=config.policy,
            model=config.model,
            memory_strategy=config.memory_strategy,
            max_rounds=config.max_rounds,
            story_background=story_background,
        )
        self.repository.create_run(
            manifest, state, opening_events, memories, beliefs
        )
        return run_id

    def step(self, run_id: str) -> RoundRecord:
        manifest = self.repository.get_manifest(run_id)
        self._assert_run_compatibility(manifest)
        with self._decision_provider(manifest) as provider:
            return self._step(run_id, manifest, provider)

    @contextmanager
    def _decision_provider(self, manifest: RunManifest) -> Iterator[DecisionProvider]:
        """One provider (and at most one model client) per run/step call."""
        provider = provider_for(manifest.policy, manifest.model)
        try:
            yield provider
        finally:
            close = getattr(provider, "close", None)
            if callable(close):
                close()

    def _step(
        self,
        run_id: str,
        manifest: RunManifest,
        provider: DecisionProvider,
    ) -> RoundRecord:
        started = time.perf_counter()
        state_before = self.repository.get_state(run_id)
        if state_before.status in TERMINAL_STATUSES:
            raise RunTerminalError(
                f"run {run_id} is terminal ({state_before.status.value})"
            )
        round_no = state_before.round_no + 1
        max_rounds = manifest.max_rounds or self.bundle.scenario.max_rounds
        if round_no > max_rounds:
            raise RunTerminalError(f"run {run_id} already reached max rounds")

        recent_events = self.repository.get_recent_events(run_id)
        observations = {
            character.id: build_observation(
                character.id, state_before, recent_events, self.bundle
            )
            for character in self.bundle.characters
        }
        findings: list[ValidationFinding] = [
            ValidationFinding(
                code="OBSERVATION_LEAK",
                severity=Severity.CRITICAL,
                message=leak,
                round_no=round_no,
                actor_id=character_id,
                blocked=True,
            )
            for character_id, observation in observations.items()
            for leak in find_observation_leaks(observation, self.bundle)
        ]

        leaked = bool(findings)
        actions = []
        events: list[CanonicalEvent] = []
        retrievals = {}
        model_calls = []
        if not leaked:
            # A leaked observation must never reach a policy; the round is then
            # committed as blocked below instead of raising on every retry.
            for character in sorted(self.bundle.characters, key=lambda item: item.id):
                retrieved, hits = self.memory.retrieve(
                    run_id,
                    character,
                    observations[character.id],
                    manifest.memory_strategy,
                )
                retrievals[character.id] = hits
                rng = DecisionRandom(
                    _derived_seed(manifest.seed, round_no, character.id)
                )
                rng.run_seed = manifest.seed
                outcome = provider.decide(
                    character,
                    observations[character.id],
                    retrieved,
                    self.bundle,
                    rng,
                )
                actions.append(outcome.action)
                if outcome.trace:
                    model_calls.append(outcome.trace)

            # Characters may cite anything they observed or remember, even after it
            # has scrolled out of the recent-event window.
            citable = {
                character_id: set(observation.accessible_event_ids)
                | {
                    event_id
                    for memory in self.repository.get_memories(run_id, character_id)
                    for event_id in memory.source_event_ids
                }
                for character_id, observation in observations.items()
            }
            findings = check_information_boundaries(
                actions, observations, self.bundle, round_no
            )
            adjudication = adjudicate_actions(
                actions,
                observations,
                state_before,
                self.bundle,
                round_no,
                citable_event_ids=citable,
            )
            actions = adjudication.actions
            events = adjudication.events
            findings.extend(adjudication.findings)

        state_after = state_before.model_copy(deep=True)
        diffs: list[StateDiff] = []
        if not leaked:
            try:
                for event in events:
                    state_after, event_diffs = apply_event(
                        state_after, event, self.bundle
                    )
                    diffs.extend(event_diffs)
                resolution_event = self._resolution_event(
                    state_after,
                    round_no,
                    len(events) + 1,
                    max_rounds,
                )
                if resolution_event:
                    state_after, event_diffs = apply_event(
                        state_after, resolution_event, self.bundle
                    )
                    events.append(resolution_event)
                    diffs.extend(event_diffs)
            except Exception as exc:
                findings.append(
                    ValidationFinding(
                        code="REDUCER_REJECTED",
                        severity=Severity.CRITICAL,
                        message=str(exc),
                        round_no=round_no,
                        blocked=True,
                    )
                )

            findings.extend(
                check_world_and_events(
                    state_before, state_after, events, self.bundle, round_no
                )
            )
        if any(finding.blocked for finding in findings):
            block_event = CanonicalEvent(
                id=f"R{round_no:03d}-E99-audit-block",
                round_no=round_no,
                event_type="round_blocked",
                participants=[],
                observers=list(self.bundle.character_map),
                public_summary="连续性检查阻止了本轮状态变更；候选事件未被应用。",
                changes=[
                    StateChange(
                        kind="set_status",
                        subject_id="run",
                        value=RunStatus.BLOCKED.value,
                    )
                ],
                tags=["public", "audit", "blocked"],
            )
            state_after, diffs = apply_event(
                state_before, block_event, self.bundle
            )
            events = [block_event]

        new_memories, new_beliefs = self.memory.form_memories(
            run_id, events, self.bundle
        )
        episode = self._maybe_episode(run_id, round_no, state_after, events)
        duration_ms = int((time.perf_counter() - started) * 1000)
        record = RoundRecord(
            run_id=run_id,
            round_no=round_no,
            actions=actions,
            events=events,
            findings=findings,
            state_before=state_before,
            state_after=state_after,
            diffs=diffs,
            retrievals=retrievals,
            model_calls=model_calls,
            episode_id=episode.id if episode else None,
            duration_ms=duration_ms,
        )
        self.repository.commit_round(
            record, new_memories, new_beliefs, episode
        )
        return record

    def run(
        self,
        run_id: str,
        rounds: int | None = None,
        *,
        on_round: Callable[[RoundRecord], None] | None = None,
    ) -> list[RoundRecord]:
        """Advance up to ``rounds`` rounds (default: until the run ends).

        All rounds share one decision provider, so an LLM run opens one client.
        ``on_round`` is called after each committed round, e.g. for live display.
        """
        if rounds is not None and rounds < 0:
            raise ValueError("rounds must be non-negative")
        manifest = self.repository.get_manifest(run_id)
        self._assert_run_compatibility(manifest)
        state = self.repository.get_state(run_id)
        max_rounds = manifest.max_rounds or self.bundle.scenario.max_rounds
        records: list[RoundRecord] = []
        remaining = max_rounds - state.round_no if rounds is None else rounds
        if remaining <= 0:
            return records
        with self._decision_provider(manifest) as provider:
            for _ in range(remaining):
                state = self.repository.get_state(run_id)
                if state.status in TERMINAL_STATUSES:
                    break
                record = self._step(run_id, manifest, provider)
                records.append(record)
                if on_round:
                    on_round(record)
        return records

    def replay(self, run_id: str) -> ReplayResult:
        manifest = self.repository.get_manifest(run_id)
        self._assert_run_compatibility(manifest)
        records = self.repository.get_rounds(run_id)
        canonical_events = self.repository.get_events(run_id)
        canonical_opening_events = [
            event for event in canonical_events if event.round_no == 0
        ]
        canonical_round_events = [
            event for event in canonical_events if event.round_no > 0
        ]
        state = create_initial_state(
            self.bundle,
            run_id,
            manifest.seed,
            manifest.story_background,
        )
        for event in canonical_opening_events:
            state, _ = apply_event(state, event, self.bundle)
        state.status = RunStatus.READY
        for event in canonical_round_events:
            state, _ = apply_event(state, event, self.bundle)
        record_events = [event for record in records for event in record.events]
        event_sources_consistent = (
            [
                event.model_dump(mode="json")
                for event in canonical_opening_events
            ]
            == [
                event.model_dump(mode="json")
                for event in self._opening_events()
            ]
            and [
                event.model_dump(mode="json")
                for event in canonical_round_events
            ]
            == [
                event.model_dump(mode="json") for event in record_events
            ]
        )
        expected_state = self.repository.get_state(run_id)
        expected = expected_state.state_digest()
        actual = state.state_digest()
        matched = (
            expected == actual
            and expected_state.timeline_hash == state.timeline_hash
            and event_sources_consistent
        )
        return ReplayResult(
            run_id=run_id,
            rounds_replayed=len(records),
            expected_digest=expected,
            actual_digest=actual,
            expected_timeline_hash=expected_state.timeline_hash,
            actual_timeline_hash=state.timeline_hash,
            event_sources_consistent=event_sources_consistent,
            matched=matched,
        )

    def _opening_events(self) -> list[CanonicalEvent]:
        return [
            CanonicalEvent(
                id=f"R000-E{index:02d}-opening",
                round_no=0,
                event_type=event.event_type,
                participants=event.participants,
                observers=event.observers,
                public_summary=event.public_summary,
                private_payloads=event.private_payloads,
                tags=event.tags,
            )
            for index, event in enumerate(self.bundle.opening_events, start=1)
        ]

    def _resolution_event(
        self,
        state: WorldState,
        round_no: int,
        event_index: int,
        max_rounds: int,
    ) -> CanonicalEvent | None:
        rules = self.bundle.scenario.resolution
        failure_value = state.resources[rules.failure_resource]
        if failure_value <= rules.failure_threshold:
            return CanonicalEvent(
                id=f"R{round_no:03d}-E{event_index:02d}-resolution",
                round_no=round_no,
                event_type="resolution",
                participants=list(self.bundle.character_map),
                observers=list(self.bundle.character_map),
                public_summary="生命维持跌破安全线，团队停止调查并紧急撤离运输舰。",
                changes=[
                    StateChange(
                        kind="set_status",
                        subject_id="run",
                        value=RunStatus.FAILED.value,
                    ),
                    StateChange(
                        kind="set_phase",
                        subject_id="phase",
                        value="紧急撤离",
                    ),
                ],
                tags=["public", "resolution", "failure"],
            )

        resources_ready = all(
            state.resources[resource_id]
            / self.bundle.scenario.resource_map[resource_id].maximum
            >= rules.minimum_resource_ratio
            for resource_id in rules.repaired_resources
        )
        success_ready = (
            round_no >= rules.earliest_success_round
            and state.resources[rules.evidence_resource] >= rules.evidence_required
            and resources_ready
            and not state.open_threads
        )
        if success_ready:
            return CanonicalEvent(
                id=f"R{round_no:03d}-E{event_index:02d}-resolution",
                round_no=round_no,
                event_type="resolution",
                participants=list(self.bundle.character_map),
                observers=list(self.bundle.character_map),
                public_summary=(
                    "三组证据完成交叉签名，旧导航缓存被安全切离；"
                    "运输舰重新出现在稳定航线上。"
                ),
                changes=[
                    StateChange(
                        kind="set_flag",
                        subject_id="route_calibrated",
                        value=True,
                    ),
                    StateChange(
                        kind="set_flag",
                        subject_id="echo_contained",
                        value=True,
                    ),
                    StateChange(
                        kind="set_status",
                        subject_id="run",
                        value=RunStatus.SUCCEEDED.value,
                    ),
                    StateChange(
                        kind="set_phase",
                        subject_id="phase",
                        value="归航",
                    ),
                ],
                tags=["public", "resolution", "success"],
            )

        if round_no >= max_rounds:
            return CanonicalEvent(
                id=f"R{round_no:03d}-E{event_index:02d}-resolution",
                round_no=round_no,
                event_type="resolution",
                participants=list(self.bundle.character_map),
                observers=list(self.bundle.character_map),
                public_summary="调查窗口结束，团队带着未完成的证据链撤离。",
                changes=[
                    StateChange(
                        kind="set_status",
                        subject_id="run",
                        value=RunStatus.FAILED.value,
                    ),
                    StateChange(
                        kind="set_phase",
                        subject_id="phase",
                        value="撤离",
                    ),
                ],
                tags=["public", "resolution", "failure"],
            )
        if state.status == RunStatus.READY:
            return CanonicalEvent(
                id=f"R{round_no:03d}-E{event_index:02d}-start",
                round_no=round_no,
                event_type="phase_changed",
                participants=[],
                observers=list(self.bundle.character_map),
                public_summary="调查正式进入同步行动阶段。",
                changes=[
                    StateChange(
                        kind="set_status",
                        subject_id="run",
                        value=RunStatus.RUNNING.value,
                    ),
                    StateChange(
                        kind="set_phase",
                        subject_id="phase",
                        value="调查",
                    ),
                ],
                tags=["public", "phase"],
            )
        return None

    def _assert_run_compatibility(self, manifest: RunManifest) -> None:
        expected = self.bundle.scenario
        mismatches: list[str] = []
        if manifest.scenario_id != expected.id:
            mismatches.append(
                f"scenario id {manifest.scenario_id!r} != {expected.id!r}"
            )
        if manifest.scenario_version != expected.version:
            mismatches.append(
                f"scenario version {manifest.scenario_version!r} != {expected.version!r}"
            )
        if manifest.config_digest != self.bundle.config_digest:
            mismatches.append(
                f"config digest {manifest.config_digest!r} != "
                f"{self.bundle.config_digest!r}"
            )
        if mismatches:
            raise IncompatibleRunError(
                f"run {manifest.run_id} is incompatible with the loaded scenario: "
                + "; ".join(mismatches)
            )

    def _maybe_episode(
        self,
        run_id: str,
        round_no: int,
        state: WorldState,
        current_events: list[CanonicalEvent],
    ) -> NarrativeEpisode | None:
        terminal = state.status in {
            RunStatus.SUCCEEDED,
            RunStatus.FAILED,
            RunStatus.BLOCKED,
        }
        interval = self.bundle.scenario.episode_interval
        if round_no % interval != 0 and not terminal:
            return None
        episodes = self.repository.get_episodes(run_id)
        start_round = episodes[-1].end_round + 1 if episodes else 1
        if start_round > round_no:
            return None
        prior_events = self.repository.get_events(
            run_id, start_round=start_round, end_round=round_no
        )
        by_id = {event.id: event for event in [*prior_events, *current_events]}
        return self.narrative.write(
            run_id,
            start_round,
            round_no,
            sorted(by_id.values(), key=lambda item: (item.round_no, item.id)),
            self.bundle,
        )


def _derived_seed(seed: int, round_no: int, actor_id: str) -> int:
    payload = f"{seed}:{round_no}:{actor_id}".encode()
    return int(hashlib.sha256(payload).hexdigest()[:16], 16)
