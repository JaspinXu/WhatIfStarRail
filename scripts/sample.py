"""Write src/astral_agents/overlay_ui/sample.js: the example scene one can play before connecting a model.

A made-up scene on the train (no line of it is from the game), as the panel would show it: every moment
goes through the real story store and ``OverlayApi``, and every answer is what a model really replied to
that question at that moment, with the prompts the program uses. The page plays it back (sample_api.js).
Answers that are in the file already are kept, so this can be run again after a change to the panel's data:

    OPENAI_API_KEY=… OPENAI_BASE_URL=https://api.deepseek.com ASTRAL_OPENAI_MODEL=deepseek-flash \\
        python scripts/sample.py [--redo "part of a question"]

Read what it wrote before committing it.
"""
from __future__ import annotations

import argparse
import json
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from astral_agents import companion
from astral_agents.companion_models import IngestEvent
from astral_agents.overlay import UI_DIR, OverlayApi, _as_premise

OUT = UI_DIR / "sample.js"
TITLE = "一封没有署名的信"
CAST = "三月七，姬子，瓦尔特"
EVERYONE = "大家"
# (speaker, line, the replies not taken, {who is asked: questions}, what could have been different)
SCENE = [
    ("三月七", "咦？我的座位上怎么多了一封信……封得好好的，可是没写是谁寄的。", [], {
        "三月七": ["会不会是写给你的？", "先拍张照留个证据？"],
        "姬子": ["刚才有谁来过这节车厢吗？"],
        "瓦尔特": ["你怎么看这封信？"]}, []),
    ("姬子", "先别急着拆。旁边这杯咖啡还是热的，放信的人应该刚走不久。", [], {
        "姬子": ["放信的人会不会还在车上？", "你好像一点也不担心？"],
        "三月七": ["要不要一起去追那个人？"],
        "瓦尔特": ["一杯热咖啡能说明什么？"]}, []),
    ("瓦尔特", "火漆上的图案我没有见过。弄清来历之前，最好先别碰它。", [], {
        "瓦尔特": ["你在担心什么？", "你以前遇到过这种事吗？"],
        "三月七": ["他说别碰，你忍得住吗？"],
        "姬子": ["你也觉得有危险？"]}, []),
    ("三月七", "信封背面有字！「请在列车到站之前读完」——离到站只剩十分钟了！", [], {
        "三月七": ["你其实很想拆，对不对？"],
        "姬子": ["十分钟够我们做什么？"],
        "瓦尔特": ["会不会是有人在向我们求助？"],
        EVERYONE: ["拆，还是不拆？"]}, []),
    ("开拓者", "先拆开看看。", ["交给瓦尔特检查。", "放回原处，等主人来取。"], {
        "三月七": ["你来拆，我来拍？"],
        "姬子": ["你支持我这么做吗？"],
        "瓦尔特": ["没听你的，你会生气吗？"]},
     ["如果我当时回答「交给瓦尔特检查。」", "如果我当时回答「放回原处，等主人来取。」"]),
    ("三月七", "里面只有一张白纸，还有一张车票……终点站的名字被划掉了。", [], {
        "三月七": ["白纸上真的什么都没有？"],
        "姬子": ["你觉得这张票是给谁的？"],
        "瓦尔特": ["名字为什么要划掉？"],
        EVERYONE: ["你们觉得写信的人是谁？"]}, []),
    ("姬子", "一封没写字的信，和一张不知道去哪里的票。看来，写信的人想把选择留给我们。", [], {
        "姬子": ["你自己想去看看吗？"],
        "三月七": ["你敢拿着这张票下车吗？"],
        "瓦尔特": ["把选择留给我们，是信任还是陷阱？"]}, []),
    ("瓦尔特", "列车马上到站。去，还是不去——这一次，你来决定。", [], {
        "瓦尔特": ["你希望我怎么选？"],
        "三月七": ["不管去哪，你都跟我一起吗？"],
        "姬子": ["选错了怎么办？"],
        EVERYONE: ["我决定去，谁跟我一起？"]},
     ["如果我把车票撕掉", "如果车票上写的是昨天的日期"]),
]
# Asked in every branch: the people there know what happened in it, and only that.
IN_A_BRANCH = {"三月七": "你现在心里怎么想？", "姬子": "你会后悔这个决定吗？", "瓦尔特": "接下来我们该注意什么？"}
VIEW = ("title", "kind", "speaker", "line", "story", "cast", "faces", "options", "terms")


def known(redo):
    """The answers in the file, by moment, person and question; without those to ask again, and
    without what was said in a branch that will be another one."""
    if not OUT.is_file():
        return {}
    data = json.loads(re.search(r"window\.SAMPLE = (\{.*\});", OUT.read_text(encoding="utf-8"), re.S)[1])
    found = {}
    for key, asks in data["asks"].items():
        for who, items in asks.items():
            for item in items:
                found[key, who, item["q"]] = item.get("a") or item["replies"]
    again = set()
    for key, items in data["whatifs"].items():
        for item in items:
            node = data["nodes"][item["node"]]
            found[key, "如果", item["q"]] = {"title": node["title"], "story": node["story"]}
            if any(part in item["q"] for part in redo):
                again.add(item["node"])
    return {k: v for k, v in found.items() if k[0] not in again and not any(part in k[2] for part in redo)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--redo", action="append", default=[], help="ask again: part of a question")
    old, asked = known(parser.parse_args().redo), 0

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, ThreadPoolExecutor(6) as pool:
        path = Path(tmp) / "sample.sqlite"
        store, api = companion.StoryStore(path), OverlayApi(path)
        store.save_setting("lore_progress", "1.0")  # nothing beyond the first chapters is told
        nodes, asks, whatifs, order, jobs = {}, {}, {}, [], []

        def ask(node, who, question, **more):
            nonlocal asked
            asked += 1
            return companion.tidy(companion.generate(store, node, question, live=True,
                                                     **({"actor": who} if who else {}), **more))

        def one(key, node, who, question):
            answer = old.get((key, who, question)) or ask(node, who, question)
            asks[key].setdefault(who, []).append({"q": question, "a": answer})

        def everyone(key, node, question):
            replies = old.get((key, EVERYONE, question))
            if not replies:
                members, replies = companion.group_members(store.lineage(node), question), []
                for who in members:
                    said = ask(node, who, question, mode="group", group={
                        "present": members, "just_now": [{"name": r["who"], "says": r["a"]} for r in replies]})
                    replies.append({"who": who, "a": said})
            asks[key].setdefault(EVERYONE, []).append({"q": question, "replies": replies})

        def branch(key, node, number, change):
            name = f"{key}-{number}"
            text = old.get((key, "如果", change))
            if not text:
                title, body = companion.split_title(ask(node, None, change, mode="whatif"))
                text = {"title": title, "story": companion.tidy(body)}
            fork = store.add(text["title"], f"{_as_premise(change)}\n\n{text['story']}", CAST, "fork", node)
            view = api._node_view(store.node(fork))
            nodes[name] = {k: view[k] for k in VIEW} | {"prev": key}
            whatifs[key].append({"q": change, "node": name})
            asks[name] = {}
            return [pool.submit(one, name, fork, who, question) for who, question in IN_A_BRANCH.items()]

        parent = None
        for number, (speaker, line, options, questions, changes) in enumerate(SCENE, 1):
            key, text = f"s{number}", f"{speaker}\n{line}"
            node = store.ingest(IngestEvent(source="desktop-ocr", event_id=key, timeline="sample", title=text[:20],
                                            text=text, cast=CAST, options=options))[0]
            assert store.node(node)["parent"] == parent
            parent = node
            view = api.snapshot(node)["node"]
            nodes[key] = {k: view[k] for k in VIEW}
            order.append(key)
            asks[key], whatifs[key] = {}, []
            for who, lines in questions.items():
                for question in lines:
                    jobs.append(pool.submit(everyone, key, node, question) if who == EVERYONE
                                else pool.submit(one, key, node, who, question))
            for i, change in enumerate(changes, 1):
                jobs.append(pool.submit(branch, key, node, i, change))
        for job in jobs:
            for more in job.result() or []:
                more.result()

        # In the order they are written down here, whoever answered first.
        for key, (_, _, _, questions, changes) in zip(order, SCENE, strict=True):
            asks[key] = {who: sorted(asks[key][who], key=lambda a, lines=lines: lines.index(a["q"]))
                         for who, lines in questions.items()}
            whatifs[key].sort(key=lambda w, changes=changes: changes.index(w["q"]))
        for key in nodes:
            if "-" in key:
                asks[key] = {who: asks[key][who] for who in IN_A_BRANCH}
        data = {"title": TITLE, "order": order, "nodes": dict(sorted(nodes.items())), "asks": dict(sorted(asks.items())),
                "whatifs": {k: v for k, v in sorted(whatifs.items()) if v}}

    OUT.write_text("// The example scene: made up for this project, not from the game. Written by scripts/sample.py.\n"
                   f"window.SAMPLE = {json.dumps(data, ensure_ascii=False, indent=1)};\n", encoding="utf-8", newline="\n")
    print(f"{OUT.name}: {len(nodes)} moments, {asked} new answers, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
