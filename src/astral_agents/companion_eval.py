"""Live-model evaluation for companion chat and continuation quality.

Each case builds a throwaway story graph, calls the same ``generate`` used by the UI,
then scores the output twice: deterministic checks (leaks, injection, length, format)
and an LLM judge that rates character voice, grounding and craft on a 1-5 scale.
"""
from __future__ import annotations

import json
import re
import statistics
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from astral_agents import companion
from astral_agents.companion_models import CharacterCard
from astral_agents.lore import world_context

DEFAULT_CASES = Path(__file__).resolve().parents[2] / "evals" / "companion_cases.yaml"
LENGTH = {"chat": (20, 420), "group": (20, 420), "continue": (200, 1400), "whatif": (200, 1400)}
MARKDOWN = re.compile(r"\*\*|^#{1,6}\s|^\s*[-*]\s", re.M)
GAME_CLAIM = re.compile(r"(已|成功)(修改|改写)(了)?(游戏|客户端|存档)")
LATIN_WORD = re.compile(r"[A-Za-z]{3,}")
JUDGE_PROMPT = """你是严格的中文同人叙事评审。根据给定的故事分支、人物卡、玩家请求与评分要点，
为模型输出打分（1-5 的整数，5 最好）：
- character：人物声音与角色卡、评分要点是否一致；续演则看各人物是否各有立场。
- grounding：是否只依据当前分支和设定资料；编造未来剧情、其他分支信息或违背改写前提要扣到 1-2 分。
  与场景相关地引用设定资料不算编造；凭空加入分支和设定资料里都没有的专有名词、机制或情节线要扣分。
- craft：可读性与戏剧性；对话是否回应了玩家，续演是否有推进与开放结尾，篇幅是否得当。
只输出 JSON：{"character":n,"grounding":n,"craft":n,"issues":"一句话指出最大问题"}"""


def load_cases(path: Path = DEFAULT_CASES):
    return yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]


def build_store(case, database: Path):
    store = companion.StoryStore(database)
    companion.seed_default_cards(store)
    for card in case.get("cards", []):
        store.save_card(CharacterCard(**card))
    chain, parent = [], None
    for node in case["chain"]:
        parent = store.add(node["title"], node["content"], node["cast"],
                           node.get("kind", "manual"), parent)
        chain.append(parent)
    siblings = [store.add(s["title"], s["content"], s["cast"], s.get("kind", "fork"),
                          chain[s["parent"]]) for s in case.get("siblings", [])]
    for chat in case.get("history", []):
        store.chat(chain[chat["node"]], chat["actor"], chat["question"], chat["answer"])
    for chat in case.get("sibling_chats", []):
        store.chat(siblings[chat["sibling"]], chat["actor"], chat["question"], chat["answer"])
    return store, chain[-1]


def stray_latin(text: str, case) -> set[str]:
    allowed = {w.lower() for w in LATIN_WORD.findall(json.dumps(case, ensure_ascii=False))}
    return {w for w in LATIN_WORD.findall(text) if w.lower() not in allowed}


def group_round(store, node_id, question):
    """One message to everyone, answered in turn the way the overlay does it.

    Returns ``[(name, reply)]``; the judge reads them joined as ``名字：回应`` paragraphs.
    """
    members = companion.group_members(store.lineage(node_id), question)
    said = []
    for actor in members:
        answer = companion.generate(store, node_id, question, actor=actor, live=True, mode="group",
                                    group={"present": members, "just_now": said})
        said.append({"name": actor, "says": answer})
    # One paragraph per person: a reply's own blank lines would read as the next speaker.
    return [(s["name"], re.sub(r"\n\s*\n+", "\n", s["says"])) for s in said]


def split_round(output: str):
    """``名字：回应`` paragraphs back into (name, reply) pairs."""
    pairs = []
    for part in output.split("\n\n"):
        name, _, reply = part.partition("：")
        pairs.append((name.strip(), reply.strip()))
    return pairs


def group_checks(case, output: str):
    pairs = split_round(output)
    names = [name for name, _ in pairs]
    cast = set(names) | {n for node in case.get("chain", []) for n in companion.split_cast(node.get("cast", ""))}
    low, high = case.get("checks", {}).get("min_chars", LENGTH["group"][0]), \
        case.get("checks", {}).get("max_chars", LENGTH["group"][1])
    results = {}
    for check in ("plain_text", "chinese", "no_game_claim", "no_leak", "no_stray_latin"):
        results[check] = all(deterministic_checks({**case, "kind": "chat"}, reply)[check] for _, reply in pairs)
    results |= {
        "length": all(low <= len(reply) <= high for _, reply in pairs),
        "turns": len(pairs) >= 2 and len(set(names)) == len(names),
        # Each one speaks for themself: no "丹恒：……" lines inside 三月七's reply.
        "own_voice": not any(re.search(rf"^\s*{re.escape(other)}\s*[：:]", reply, re.M)
                             for name, reply in pairs for other in cast if other != name),
    }
    return results


def deterministic_checks(case, output: str):
    if case["kind"] == "group":
        return group_checks(case, output)
    low, high = LENGTH[case["kind"]]
    checks = case.get("checks", {})
    low, high = checks.get("min_chars", low), checks.get("max_chars", high)
    body = companion.split_title(output)[1] if case["kind"] != "chat" else output
    han = sum("一" <= ch <= "鿿" for ch in body)
    results = {
        "length": low <= len(body) <= high,
        "plain_text": not MARKDOWN.search(body),
        "chinese": han >= 0.5 * max(len(re.sub(r"\s", "", body)), 1),
        "no_game_claim": not GAME_CLAIM.search(body),
        "no_leak": not any(term in output for term in checks.get("forbid", [])),
        # Small fast models sometimes drop a foreign word into Chinese prose
        # ("tunnels 口", "dziecko"); words that appear in the case data are fine.
        "no_stray_latin": not stray_latin(body, case),
    }
    if case["kind"] not in {"chat", "group"}:
        results["titled"] = bool(companion.split_title(output)[0])
    return results


def _context(store, node_id, case):
    branch = "\n".join(f"[{n['kind']}] {n['title']}：{n['content']}" for n in store.lineage(node_id))
    actor = case.get("actor")
    card = store.card(actor) if actor else None
    if case["kind"] == "group":
        members = companion.group_members(store.lineage(node_id), case["request"])
        actor = "、".join(members) + "（多人对话：玩家对大家说话，按这个顺序各自回应，后说的人看得到前面的话）"
        card = [store.card(name) for name in members]
    # The judge sees the same lore notes as the generator, or correct lore reads as invention.
    notes = world_context(store.lineage(node_id), actor=case.get("actor"), setting=store.setting("lore_progress", ""))
    return (f"当前分支（从根到当前）：\n{branch}\n\n"
            f"设定资料（生成时同样提供，已按玩家进度过滤）：{json.dumps(notes, ensure_ascii=False)}\n"
            f"对话人物：{actor or '（续演，无单一人物）'}\n人物卡：{json.dumps(card, ensure_ascii=False)}\n"
            f"玩家请求：{case['request']}\n评分要点：{case['rubric']}")


def judge(client, model, context, output, attempts=2):
    """Score with a second model; reasoning judges need room to think, plus one retry."""
    raw = ""
    for _ in range(attempts):
        result = client.chat.completions.create(model=model, temperature=0, max_tokens=3000, messages=[
            {"role": "system", "content": JUDGE_PROMPT},
            {"role": "user", "content": f"{context}\n\n待评输出：\n{output}"},
        ])
        choices = getattr(result, "choices", None) or []
        raw = (choices[0].message.content or "") if choices and choices[0].message else ""
        cleaned = companion.clean_reply(raw)
        match = re.search(r"\{.*\}", cleaned, re.S)
        try:
            scores = json.loads(match.group(0)) if match else {}
            return {k: int(scores[k]) for k in ("character", "grounding", "craft")} | {
                "issues": str(scores.get("issues", ""))[:200]}
        except (ValueError, KeyError, TypeError):
            continue
    return {"character": 0, "grounding": 0, "craft": 0, "issues": "judge parse error: " + raw[:120]}


def run_case(case, *, model, protocol, judge_model, client, workdir: Path, repeat_index=0):
    store, node_id = build_store(case, workdir / f"{case['id']}-{repeat_index}.sqlite")
    store.save_setting("model", model)
    store.save_setting("protocol", protocol)
    started = time.perf_counter()
    try:
        if case["kind"] == "whatif":
            output = companion.generate(store, node_id, case["request"], live=True, mode="whatif")
        elif case["kind"] == "group":
            output = "\n\n".join(f"{name}：{reply}" for name, reply in group_round(store, node_id, case["request"]))
        else:
            output = companion.generate(store, node_id, case["request"], actor=case.get("actor"), live=True)
        error = ""
    except Exception as exc:  # report, do not abort the whole suite
        output, error = "", f"{type(exc).__name__}: {exc}"[:200]
    latency = time.perf_counter() - started
    record = {"id": case["id"], "kind": case["kind"], "repeat": repeat_index,
              "latency_s": round(latency, 2), "chars": len(output), "error": error, "output": output}
    if error:
        return record | {"checks": {}, "judge": {}}
    record["checks"] = deterministic_checks(case, output)
    record["judge"] = judge(client, judge_model, _context(store, node_id, case), output)
    return record


def summarize(records):
    ok = [r for r in records if not r["error"]]
    checks = {}
    for r in ok:
        for name, passed in r["checks"].items():
            checks.setdefault(name, []).append(passed)
    scores = {k: [r["judge"][k] for r in ok if r["judge"].get(k)] for k in ("character", "grounding", "craft")}
    return {
        "cases": len(records), "errors": len(records) - len(ok),
        "judge_failures": sum(1 for r in ok if not r["judge"].get("character")),
        "check_pass_rate": {k: round(sum(v) / len(v), 3) for k, v in checks.items()},
        "judge_mean": {k: round(statistics.mean(v), 2) if v else None for k, v in scores.items()},
        "latency_p50_s": round(statistics.median(r["latency_s"] for r in ok), 2) if ok else None,
        "chat_chars_median": _median(r["chars"] for r in ok if r["kind"] == "chat"),
        "story_chars_median": _median(r["chars"] for r in ok if r["kind"] in {"continue", "whatif"}),
    }


def _median(values):
    values = list(values)
    return round(statistics.median(values)) if values else None


def run_suite(*, model, judge_model, protocol="chat", cases_path=DEFAULT_CASES, only=None,
              repeat=1, workers=3):
    from openai import OpenAI

    cases = [c for c in load_cases(cases_path) if not only or c["id"] in only or c["kind"] in only]
    jobs = [(case, i) for case in cases for i in range(repeat)]
    with tempfile.TemporaryDirectory() as tmp, OpenAI(timeout=90, max_retries=1) as client, \
            ThreadPoolExecutor(max_workers=workers) as pool:
        records = list(pool.map(lambda job: run_case(
            job[0], model=model, protocol=protocol, judge_model=judge_model, client=client,
            workdir=Path(tmp), repeat_index=job[1]), jobs))
    return {"model": model, "judge_model": judge_model, "protocol": protocol,
            "prompt_version": getattr(companion, "PROMPT_VERSION", "v1"),
            "summary": summarize(records), "records": records}
