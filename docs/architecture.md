# Prototype Architecture (multi-character simulation)

> Scope: this page describes the **multi-character simulation** only (`domain/`, `simulation/`, `memory/`, `storage/`). The main product, the overlay and the companion studio, is described in [overlay.zh-CN.md](overlay.zh-CN.md), [companion.zh-CN.md](companion.zh-CN.md) and the code map in [AGENTS.md](../AGENTS.md). The optional local ingest API mentioned below as an extension point now exists as `bridge_api.py`.

## Design objective

The prototype is built around one invariant: a character may act on incomplete or wrong beliefs, but it may never receive information outside its authorized observation and memory boundary.

The implementation deliberately uses a native Python orchestration loop for the prototype. LangGraph, FastAPI, Phoenix, SQLAlchemy and vector storage remain extension points rather than prerequisites.

## Information layers

| Layer | Owner | Mutability | Runtime access |
|---|---|---|---|
| Canon facts | Scenario bundle | Frozen | A character receives only its own minimal public profile |
| Scenario truth | `WorldState` + canonical events | Event-only | Reducer and researcher views |
| Character belief | Owner-scoped memories and beliefs | Evidence-linked | Only the owner; researcher audit is explicit |

Private scenario facts are never hidden with UI-only controls. `build_observation(character_id, ...)` constructs an allow-listed packet before any decision provider is called.

## Round transaction

```mermaid
sequenceDiagram
    participant DB as SQLite event store
    participant O as Observation builder
    participant M as Memory service
    participant A as Character provider
    participant J as Adjudicator
    participant R as Reducer
    participant C as Continuity checker

    DB->>O: Same round-start snapshot + prior events
    O->>M: Owner-filtered observation
    M->>A: Owner memories + retrieval trace
    A->>J: ActionIntent (no state patch)
    J->>R: CanonicalEvent candidates
    R->>C: Candidate state + before/after diffs
    C->>DB: Atomic round commit
```

All four observations are built before any action is applied. This prevents character iteration order from changing what later characters see within the same round.

## Determinism

- The offline policy uses a local actor-specific random source derived from `seed + round + actor_id`.
  For `heuristic` the seed picks dialogue lines, question targets and which character restates
  the premise in round 1, so different seeds produce different but reproducible runs; `scripted`
  deliberately ignores the seed as a fixed baseline; for `llm` it only affects offline fallbacks.
- Event IDs are stable for a given action order.
- Dictionaries are serialized with stable key ordering.
- The state digest excludes operational `run_id` and the chain hash.
- Each event extends a `timeline_hash`.
- Every committed round stores the complete typed `RoundRecord` and a `WorldState` snapshot.
- Replay rebuilds a blank initial state from the scenario and seed, reads every
  canonical event (including round-0 briefings) from the event table, and applies
  them through the same reducer.
- Acceptance requires the final state digest, timeline hash and the duplicate
  event copies inside round records to agree; changing only one persisted source
  therefore fails replay.

LLM runs are auditable but are not claimed to be byte-for-byte reproducible. Once generated, their confirmed event log still replays deterministically.

## State mutation boundary

Decision providers cannot construct arbitrary JSON Patch. The reducer accepts only:

- `set_location`
- `adjust_resource`
- `set_flag`
- `discover_clue`
- `share_clue`
- `adjust_relationship`
- `close_thread`
- `set_phase`
- `set_status`

Unknown kinds are rejected by Pydantic before adjudication. Every change is validated again against known characters, locations, resources, clues and bounds.

## Storage

SQLite runs in WAL mode with foreign keys and `BEGIN IMMEDIATE` round transactions. The schema persists:

- runs and manifests
- actions and canonical events
- round records and world snapshots
- owner-scoped memories and beliefs
- FTS5 memory text/tags
- retrieval hits
- narrative episodes
- validation findings

The prototype retrieval service reads only `(run_id, owner_id)` candidates, then ranks by relevance, goal match, salience, recency and relationship tags.

## Optional OpenAI provider

The provider calls Chat Completions in JSON mode with `prompts/character_decision/system_v2.txt` (any OpenAI-compatible endpoint via `OPENAI_BASE_URL`); if a provider rejects `response_format` with 400/422 it retries once without it. The reply is stripped of code fences, the outermost JSON object is extracted and validated into a narrow `DecisionDraft`. Actor ID, round number and action ID are assigned by application code. The model receives no `WorldState`, no other character profile, no other memory collection and no state-mutation tool. One client (45 s read / 10 s connect timeout) is created per `run()` call and closed afterwards.

Evidence the model cites is filtered to what that character may cite — its current observation window plus the source events of its own memories — and every dropped id is noted in the trace. If the API key is absent, the request fails, or the JSON is invalid, the provider returns the offline fallback action and records one of twelve fallback reasons (missing key, timeout, authentication, rate limit, invalid JSON, schema mismatch, …) with secrets redacted. The CLI and the page report calls, successes and fallbacks per reason (`model_calls_succeeded`, `model_fallbacks`, `model_fallback_reasons`).

## Export privacy

The default ZIP contains:

- `manifest.json`
- `events.jsonl`
- `world_snapshots.jsonl`
- `chapters.md`
- `metrics.csv`
- `README.txt`

The sanitized export removes private event payloads, private action content, rationales, memories, beliefs and researcher-only relationship state. If any action trips a canary, all model-authored fields in that action are redacted from the sanitized export while its audit skeleton remains. Full trace export is an explicit opt-in and still excludes environment variables and API credentials.
