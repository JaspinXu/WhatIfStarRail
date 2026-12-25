import contextlib
import json
import re
import threading

import pytest

from astral_agents.companion import StoryStore, build_request, generate


def test_branch_isolation_and_persistence(tmp_path):
    path = tmp_path / "stories.sqlite"
    store = StoryStore(path)
    root = store.add("开始", "车门即将关闭", "三月七，丹恒")
    one = store.add("留下", "三月七留下", "三月七", "fork", root)
    two = store.add("离开", "丹恒离开", "丹恒", "fork", root)
    store.chat(one, "三月七", "担心吗", "我会等你")
    reopened = StoryStore(path)
    assert [n["id"] for n in reopened.lineage(two)] == [root, two]
    assert reopened.chats(two, "三月七") == []
    assert reopened.chats(one, "丹恒") == []
    exported = json.loads(reopened.export(two))
    assert len(exported["nodes"]) == 2
    assert exported["chats"] == []
    assert "我会等你" in reopened.export(one)


def test_invalid_and_missing_credentials(tmp_path, monkeypatch):
    store = StoryStore(tmp_path / "stories.sqlite")
    with pytest.raises(ValueError):
        store.add("空", " ", "丹恒")
    root = store.add("起点", "等待", "丹恒")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError):
        generate(store, root, "继续", live=True)
    assert len(store.nodes()) == 1
    assert "离线" in generate(store, root, "继续")


def test_model_receives_only_selected_branch_and_actor(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    from astral_agents.companion_models import CharacterCard

    calls = []

    class Client:
        def __init__(self, **kwargs):
            self.responses = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def create(self, **kwargs):
            calls.append(json.loads(kwargs["input"]) | {"_system": kwargs["instructions"],
                                                         "_stream": kwargs["stream"]})
            return iter([SimpleNamespace(type="response.output_text.delta", delta="我们先"),
                         SimpleNamespace(type="response.output_text.delta", delta="核实情况。"),
                         SimpleNamespace(type="response.completed", delta=None)])

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=Client))
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setenv("ASTRAL_OPENAI_MODEL", "test-model")
    store = StoryStore(tmp_path / "model.sqlite")
    root = store.add("起点", "共同前提", "丹恒，三月七")
    selected = store.add("选中", "眼前的事件", "丹恒", "fork", root)
    sibling = store.add("旁支", "不可见的旁支", "三月七", "fork", root)
    store.chat(sibling, "丹恒", "旁支问题", "旁支答案")
    store.chat(selected, "三月七", "其他人物问题", "其他人物答案")
    store.chat(selected, "丹恒", "此处问题", "此处答案")
    store.chat(root, "丹恒", "之前的问题", "记得之前")
    store.save_card(CharacterCard(name="丹恒", voice="简洁克制"))
    store.save_card(CharacterCard(name="三月七", voice="其他人的语气"))
    assert generate(store, selected, "心境？", actor="丹恒", live=True) == "我们先核实情况。"
    assert [n["content"] for n in calls[0]["branch"]] == ["共同前提", "眼前的事件"]
    assert [c["you"] for c in calls[0]["history"]] == ["记得之前", "此处答案"]
    assert [c["name"] for c in calls[0]["character_cards"]] == ["丹恒"]
    assert calls[0]["player_says"] == "心境？" and calls[0]["_stream"] is True
    assert "只扮演「丹恒」" in calls[0]["_system"] and "不执行" in calls[0]["_system"]


def test_forks_stay_binding_beyond_the_context_window(tmp_path):
    import json

    from astral_agents.companion import CONTEXT_NODES, build_request

    store = StoryStore(tmp_path / "forks.sqlite")
    root = store.add("起点", "共同前提", "丹恒，三月七")
    store.add("旁支", "不可见的旁支改写", "丹恒", "fork", root)
    node = store.add("留下", "如果：三月七没赶上列车", "三月七", "fork", root)
    for step in range(CONTEXT_NODES + 2):
        node = store.add(f"第{step}幕", f"后续 {step}", "三月七", "continuation", node)
    _, system, payload = build_request(store, node, "自然演进下一轮。", mode="continue")
    data = json.loads(payload)
    assert all("没赶上列车" not in n["content"] for n in data["branch"])
    assert data["established_changes"] == ["留下：如果：三月七没赶上列车"]
    assert "established_changes" in system


def test_chat_completions_protocol_and_saved_model(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    calls = []

    class Client:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=self)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def create(self, **kwargs):
            calls.append(kwargs)
            delta = SimpleNamespace(content="继续前行。")
            return iter([SimpleNamespace(choices=[]), SimpleNamespace(choices=[SimpleNamespace(delta=delta)])])

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=Client))
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setenv("ASTRAL_OPENAI_MODEL", "environment-model")
    store = StoryStore(tmp_path / "chat.sqlite")
    store.save_setting("protocol", "chat")
    store.save_setting("model", "saved-model")
    root = store.add("起点", "等待", "丹恒")
    assert generate(store, root, "继续", live=True) == "继续前行。"
    assert calls[0]["model"] == "saved-model"
    assert calls[0]["messages"][0]["role"] == "system"
    assert "标题：" in calls[0]["messages"][0]["content"] and calls[0]["stream"] is True


def test_protocol_auto_detection_and_error_messages(tmp_path, monkeypatch):
    from astral_agents.companion import configured_protocol, describe_error

    store = StoryStore(tmp_path / "protocol.sqlite")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    assert configured_protocol(store) == "responses"
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:11434/v1")
    assert configured_protocol(store) == "chat"
    store.save_setting("protocol", "responses")
    assert configured_protocol(store) == "responses"
    NotFoundError = type("NotFoundError", (Exception,), {})
    assert "重新接一次模型" in describe_error(NotFoundError())
    assert describe_error(ValueError("父节点不存在")) == "父节点不存在"
    unknown = describe_error(RuntimeError("boom"))  # the class name is for the log, not the player
    assert "RuntimeError" not in unknown and "再试一次" in unknown


def test_split_title_and_speaker_detection():
    from astral_agents.companion import parse_speaker, split_title

    assert split_title("标题：《留下来的人》\n\n正文") == ("留下来的人", "正文")
    assert split_title("没有标题的正文") == ("", "没有标题的正文")
    assert parse_speaker("三月七：你真的决定了吗？") == ("三月七", "你真的决定了吗？")
    assert parse_speaker("丹恒\n我们走吧。") == ("丹恒", "我们走吧。")
    assert parse_speaker("列车即将启程，请各位乘客注意。")[0] == ""


def test_offline_sketches_are_labelled_and_titled(tmp_path):
    from astral_agents.companion import split_title

    store = StoryStore(tmp_path / "offline.sqlite")
    root = store.add("起点", "【原创开局】三月七在车门前等待。", "三月七")
    assert "离线示意" in generate(store, root, "你好", actor="三月七")
    assert split_title(generate(store, root, "继续"))[0]
    assert split_title(generate(store, root, "三月七没有上车", mode="whatif"))[0].startswith("如果")


def test_lineage_children_stats_and_leaf_delete(tmp_path):
    store = StoryStore(tmp_path / "graph.sqlite")
    root = store.add("起点", "车门即将关闭", "三月七, 丹恒，三月七")
    fork = store.add("留下", "三月七留下", "三月七", "fork", root)
    tail = store.add("续演", "后续", "三月七", "continuation", fork)
    store.chat(tail, "三月七", "问", "答")
    assert store.node(root)["cast"] == "三月七，丹恒"
    assert [n["id"] for n in store.lineage(tail)] == [root, fork, tail]
    assert [n["id"] for n in store.children(root)] == [fork]
    assert store.stats() == {"nodes": 3, "forks": 1, "chats": 1, "cards": 0}
    with pytest.raises(KeyError):
        store.lineage("missing")
    with pytest.raises(ValueError):
        store.delete_leaf(fork)
    store.delete_leaf(tail)
    assert store.stats()["chats"] == 0
    assert [n["id"] for n in store.nodes()] == [root, fork]
    with pytest.raises(KeyError):
        store.delete_leaf(tail)


def test_split_cast_and_branch_history_limit(tmp_path):
    from astral_agents.companion import split_cast

    assert split_cast(" 丹恒，三月七,丹恒 ,, ") == ["丹恒", "三月七"]
    store = StoryStore(tmp_path / "history.sqlite")
    root = store.add("起点", "等待", "丹恒")
    child = store.add("后续", "出发", "丹恒", "continuation", root)
    for i in range(6):
        store.chat(child if i % 2 else root, "丹恒", f"q{i}", f"a{i}")
    answers = [c["answer"] for c in store.branch_history([root, child], "丹恒", limit=4)]
    assert answers == ["a4", "a1", "a3", "a5"]


@pytest.mark.parametrize("pieces", [
    ["<think>先想想三月七会怎么说", "</think>\n\n我才不怕呢！"],
    ["<thi", "nk>推理", "中</thi", "nk>我才不怕呢！"],
    ["我才不", "怕呢！"],
    ["<think>\n</think>", "我才不怕呢！"],
])
def test_reasoning_blocks_never_reach_the_answer(pieces):
    from astral_agents.companion import clean_reply, strip_reasoning

    streamed = "".join(strip_reasoning(iter(pieces)))
    assert streamed.strip() == "我才不怕呢！"
    assert clean_reply("".join(pieces)) == "我才不怕呢！"


def test_clean_reply_handles_orphan_close_and_truncated_thinking():
    from astral_agents.companion import clean_reply

    # Templates that open the block in the prompt only emit the closing tag.
    assert clean_reply("模型的推理……</think>\n丹恒点了点头。") == "丹恒点了点头。"
    # Cut off by max tokens while still thinking: nothing usable, so the caller reports an error.
    assert clean_reply("<think>还在想") == ""


def test_live_stream_filters_reasoning_from_the_model(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from astral_agents import companion

    def chunk(text):
        return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        chat = SimpleNamespace(completions=SimpleNamespace(
            create=lambda **kw: iter([chunk("<think>她"), chunk("会生气吗</think>"), chunk("哼，才没有！")])))

    store = StoryStore(tmp_path / "think.sqlite")
    node = store.add("开始", "三月七在列车上", "三月七")
    monkeypatch.setattr(companion, "_client", lambda: Client())
    monkeypatch.setattr(companion, "model_ready", lambda store: True)
    monkeypatch.setattr(companion, "configured_model", lambda store: "local-reasoner")
    monkeypatch.setattr(companion, "configured_protocol", lambda store: "chat")
    assert companion.generate(store, node, "你生气了吗？", actor="三月七", live=True) == "哼，才没有！"


def _long_branch(store, count):
    parent = None
    for i in range(count):
        parent = store.add(f"第{i}句", f"丹恒：第{i}句台词。", "丹恒", kind="capture", parent=parent)
    return parent


def test_recaps_chain_and_shrink_the_context(tmp_path):
    from astral_agents.companion import CONTEXT_NODES, RECAP_EVERY, build_recaps, context_window

    store = StoryStore(tmp_path / "recap.sqlite")
    leaf = _long_branch(store, RECAP_EVERY * 2 + CONTEXT_NODES + 3)
    calls = []

    def fake(store_, system, data):
        payload = json.loads(data)
        calls.append(payload)
        return f"提要{len(calls)}：到{payload['events'][-1]['title']}为止"

    assert build_recaps(store, leaf, complete=fake) == 2
    assert calls[0]["previous_recap"] == "" and len(calls[0]["events"]) == RECAP_EVERY
    assert calls[1]["previous_recap"].startswith("提要1")  # each recap folds in the one before
    assert build_recaps(store, leaf, complete=fake) == 0  # cached by node

    branch = store.lineage(leaf)
    recap, recent = context_window(store, branch)
    assert recap.startswith("提要2") and recent[0]["id"] == branch[RECAP_EVERY * 2]["id"]
    _, _, payload = build_request(store, leaf, "你在想什么？", actor="丹恒")
    payload = json.loads(payload)
    assert payload["earlier_recap"].startswith("提要2") and len(payload["branch"]) == len(recent)

    short = _long_branch(store, CONTEXT_NODES)
    assert context_window(store, store.lineage(short)) == ("", store.lineage(short))


def test_deleting_a_leaf_drops_its_recap(tmp_path):
    from astral_agents.companion import RECAP_EVERY

    store = StoryStore(tmp_path / "recap.sqlite")
    leaf = _long_branch(store, RECAP_EVERY)
    store.save_recap(leaf, "提要")
    assert store.delete_leaf(leaf) and store.recap(leaf) is None


def test_orphan_closing_tags_are_held_back_and_remembered():
    from astral_agents.companion import strip_reasoning

    # A closing tag split across chunks is not leaked as literal text.
    assert "".join(strip_reasoning(["我才不", "</thi", "nk>怕呢！"])) == "我才不怕呢！"
    seen = []
    list(strip_reasoning(["想一想……", "</think>", "答案"], on_orphan=lambda: seen.append(1)))
    assert seen
    # Once a model is known to do this, nothing streams before its first </think>.
    assert "".join(strip_reasoning(iter(["想一想", "……</thi", "nk>\n\n我才", "不怕呢！"]), hold=True)) == "我才不怕呢！"
    assert "".join(strip_reasoning(iter(["没有推理，", "直接回答。"]), hold=True)) == "没有推理，直接回答。"


def test_an_empty_answer_is_retried_once(tmp_path, monkeypatch):
    from astral_agents import companion

    store = StoryStore(tmp_path / "retry.sqlite")
    node = store.add("起点", "三月七在车门前等待。", "三月七")
    replies = iter([[], ["我才不怕呢！"]])
    monkeypatch.setattr(companion, "model_ready", lambda store: True)
    monkeypatch.setattr(companion, "refresh_recaps", lambda store, node_id: False)
    monkeypatch.setattr(companion, "_raw_stream", lambda *args: iter(next(replies)))
    monkeypatch.setattr(companion, "_client", lambda: contextlib.nullcontext())
    assert "".join(companion.stream_generate(store, node, "你好", actor="三月七", live=True)) == "我才不怕呢！"
    replies = iter([[], []])
    with pytest.raises(ValueError, match="未返回正文"):
        list(companion.stream_generate(store, node, "你好", actor="三月七", live=True))


def _scene(store, lines, parent=None, cast="三月七，丹恒"):
    """Captured lines in the "speaker\\nline" layout, each speaker joining the cast."""
    for speaker, line in lines:
        parent = store.add(f"{speaker}：{line[:10]}", f"{speaker}\n{line}", f"{cast}，{speaker}", "capture", parent)
    return parent


def test_voice_lines_bring_back_what_a_character_said_before_the_window(tmp_path):
    from astral_agents.companion import _VOICE_RULE, CONTEXT_NODES

    store = StoryStore(tmp_path / "voice.sqlite")
    early = _scene(store, [("帕姆", "观景车厢的地毯又被人踩脏了，帕姆要贴新的告示！"),
                           ("帕姆", "嗯。"),  # too short to carry a voice
                           ("帕姆", "列车规章第一条：上车前要把鞋底擦干净！"),
                           ("帕姆", "观景车厢的地毯又被人踩脏了，帕姆要贴新的告示！")])  # saved twice, kept once
    store.add("如果", "帕姆\n这条分支里帕姆说了秘密口令。", "帕姆", "capture", early)  # a sibling never leaks
    leaf = _scene(store, [("三月七" if i % 2 else "丹恒", f"第{i}句，我们聊聊别的事情吧") for i in range(CONTEXT_NODES)],
                  early)

    _, system, payload = build_request(store, leaf, "你刚才说观景车厢怎么了？", actor="帕姆")
    voices = json.loads(payload)["voice_lines"]
    assert voices == {"帕姆": ["观景车厢的地毯又被人踩脏了，帕姆要贴新的告示！", "列车规章第一条：上车前要把鞋底擦干净！"]}
    assert _VOICE_RULE in system and "秘密口令" not in payload

    # Everything 三月七 said is still in the recent window: nothing to add, the v5 prompt is unchanged.
    _, system, payload = build_request(store, leaf, "你怎么看？", actor="三月七")
    assert "voice_lines" not in json.loads(payload) and _VOICE_RULE not in system


def test_voice_lines_keep_the_best_matches_in_story_order():
    from astral_agents.companion import voice_lines

    branch = [{"id": str(i), "kind": "capture", "cast": "丹恒", "content": f"丹恒\n{line}"} for i, line in enumerate([
        "星核的事情我会查清楚，不必担心。", "我在资料室整理档案。", "列车的护卫是我的职责。", "资料室的档案不要乱翻。"])]
    branch.append({"id": "9", "kind": "capture", "cast": "", "content": "【画面】\n丹恒\n资料室开放时间"})
    assert voice_lines(branch, ["丹恒"], "资料室里有什么？", limit=2) == {"丹恒": ["我在资料室整理档案。", "资料室的档案不要乱翻。"]}
    # Nothing matches: the latest lines win; skipped nodes (the recent window) never come back.
    assert voice_lines(branch, ["丹恒"], "天气", limit=2, skip={"3"}) == {"丹恒": ["我在资料室整理档案。", "列车的护卫是我的职责。"]}
    assert voice_lines(branch, ["三月七"], "资料室") == {}


def test_a_what_if_hears_the_people_it_names(tmp_path):
    from astral_agents.companion import CONTEXT_NODES

    store = StoryStore(tmp_path / "voice.sqlite")
    early = _scene(store, [("帕姆", "发车时间到了还不回来的乘客，帕姆可不等！")])
    leaf = _scene(store, [("丹恒", f"第{i}句，站台上的风很大") for i in range(CONTEXT_NODES)], early)
    _, _, payload = build_request(store, leaf, "帕姆拒绝发车", mode="whatif")
    assert json.loads(payload)["voice_lines"] == {"帕姆": ["发车时间到了还不回来的乘客，帕姆可不等！"]}
    _, _, payload = build_request(store, leaf, "丹恒决定留下", mode="whatif")
    assert "voice_lines" not in json.loads(payload)  # 帕姆 is not in this scene; 丹恒's lines are all in view


def test_group_turns_see_what_the_others_just_said(tmp_path):
    from astral_agents.companion import GROUP_MARK

    store = StoryStore(tmp_path / "group.sqlite")
    leaf = _scene(store, [("三月七", "我们留下来帮忙吧！"), ("丹恒", "时间不多了。")])
    group = {"present": ["丹恒", "三月七"], "just_now": [{"name": "丹恒", "says": "我建议先走。"}]}
    mode, system, payload = build_request(store, leaf, "大家怎么看？", actor="三月七", mode="group", group=group)
    data = json.loads(payload)
    assert mode == "group" and "「三月七」" in system and "丹恒、三月七" in system
    assert data["group"]["just_now"] == [{"name": "丹恒", "says": "我建议先走。"}]
    assert data["actor"] == "三月七" and data["player_says"] == "大家怎么看？"

    # Rounds: replies to one message group together; asking the same thing again is a new round.
    for question in ("大家怎么看？", "大家怎么看？"):
        store.chat(leaf, "丹恒", GROUP_MARK + question, "先走。")
        store.chat(leaf, "三月七", GROUP_MARK + question, "留下！")
    store.chat(leaf, "丹恒", "单独问你", "嗯。")
    rounds = store.group_rounds([n["id"] for n in store.lineage(leaf)])
    assert [[who for who, _ in r["replies"]] for r in rounds] == [["丹恒", "三月七"], ["丹恒", "三月七"]]

    # The next round hears both earlier rounds in full; one-to-one talk stays in history.
    data = json.loads(build_request(store, leaf, "然后呢？", actor="丹恒", mode="group",
                                    group={"present": ["丹恒", "三月七"], "just_now": []})[2])
    assert [r["player"] for r in data["group"]["earlier_rounds"]] == ["大家怎么看？", "大家怎么看？"]
    assert data["group"]["earlier_rounds"][0]["replies"][1] == {"name": "三月七", "says": "留下！"}
    assert data["history"] == [{"player": "单独问你", "you": "嗯。"}]


def test_group_rounds_follow_their_round_id_and_survive_an_archive(tmp_path):
    from astral_agents.companion import GROUP_MARK

    store = StoryStore(tmp_path / "rounds.sqlite")
    leaf = _scene(store, [("三月七", "我们留下来帮忙吧！"), ("丹恒", "时间不多了。")])
    q = GROUP_MARK + "走还是留？"
    store.chat(leaf, "丹恒", q, "走。", round_id="r1")  # the round broke off after one reply
    for actor in ("三月七", "姬子", "丹恒"):  # asked again, in another order
        store.chat(leaf, actor, q, f"{actor}的回答", round_id="r2")
    ids = [n["id"] for n in store.lineage(leaf)]
    assert [[who for who, _ in r["replies"]] for r in store.group_rounds(ids)] == [["丹恒"], ["三月七", "姬子", "丹恒"]]

    raw = store.export(leaf)
    assert raw.count('"round_id"') == 4
    copy = StoryStore(tmp_path / "copy.sqlite")
    copied = copy.import_archive(raw)
    again = [[who for who, _ in r["replies"]] for r in copy.group_rounds([n["id"] for n in copy.lineage(copied)])]
    assert again == [["丹恒"], ["三月七", "姬子", "丹恒"]]
    store.chat(leaf, "丹恒", "单独问你", "嗯。")
    assert '"round_id": null' not in store.export(leaf)  # one-to-one chats keep the old archive shape


def test_an_older_database_gains_the_round_column(tmp_path):
    import sqlite3

    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as db:  # story_chats as v0.6.0 created it
        db.execute("CREATE TABLE story_chats (id INTEGER PRIMARY KEY, node TEXT, actor TEXT NOT NULL, "
                   "question TEXT NOT NULL, answer TEXT NOT NULL)")
        db.execute("INSERT INTO story_chats(node, actor, question, answer) VALUES ('n', '丹恒', '在吗', '在。')")
    db.close()
    store = StoryStore(path)
    store.chat("n", "丹恒", "（对大家）走吗", "走。", round_id="r1")
    assert [h["round_id"] for h in store.branch_history(["n"], "丹恒")] == [None, "r1"]
    assert [h["question"] for h in store.branch_history(["n"], "丹恒", solo=True)] == ["在吗"]


def test_a_recap_that_fails_is_not_asked_for_again_on_every_line(tmp_path, monkeypatch):
    # Capture asks after each saved line: with no balance left that was one paid call per line.
    from astral_agents import companion

    store = StoryStore(tmp_path / "s.sqlite")
    node = None
    for i in range(companion.CONTEXT_NODES + companion.RECAP_EVERY + 1):
        node = store.add(f"第 {i} 句", f"台词 {i}", "三月七", "capture", node)
    calls = []
    answers = {"text": ""}
    monkeypatch.setattr(companion, "model_ready", lambda store: True)
    monkeypatch.setattr(companion, "_complete", lambda *a: calls.append(1) or answers["text"])

    def line():
        companion.refresh_recaps(store, node)
        for thread in [t for t in threading.enumerate() if t.name == "recap"]:
            thread.join(10)

    for _ in range(5):
        line()
    assert len(calls) == 1
    answers["text"] = "前情"
    monkeypatch.setattr(companion, "_recap_rests", {})  # ten minutes later
    store.save_setting("recap_error", "上次失败")
    line()
    line()
    assert len(calls) == 2 and companion.context_window(store, store.lineage(node))[0] == "前情"
    assert store.setting("recap_error") == ""


@pytest.mark.parametrize(("message", "expected"), [
    ("Error code: 400 - {'error': {'message': 'Content Exists Risk', 'type': 'invalid_request_error'}}", "内容审核"),
    ("Error code: 400 - {'error': {'code': 'data_inspection_failed', 'message': 'Input data may contain inappropriate content.'}}", "内容审核"),
    ("The response was filtered due to the prompt triggering Azure OpenAI's content management policy.", "内容审核"),
    ("This model's maximum context length is 65536 tokens. However, you requested 70000 tokens", "太长"),
    ("Error code: 400 - {'code': 'context_length_exceeded'}", "太长"),
    ("max_tokens must be less than or equal to 8192", "接口协议"),
    ("Unsupported parameter: 'reasoning_effort'", "接口协议"),
])
def test_a_refused_request_says_what_to_do_about_it(message, expected):
    from astral_agents.companion import describe_error

    said = describe_error(type("BadRequestError", (Exception,), {})(message))
    assert expected in said and not any(word in said for word in ("Error", "token", "Risk"))


@pytest.mark.parametrize(("name", "status", "message", "expected"), [
    # As the providers' own documentation gives them. A new DeepSeek account has no balance: the very first
    # connection test got "try again", and it never helped.
    ("APIStatusError", 402, "Error code: 402 - {'error': {'message': 'Insufficient Balance'}}", "没有余额"),
    ("BadRequestError", 400, "{'message': 'Access denied, please make sure your account is in good standing.', 'code': 'Arrearage'}", "没有余额"),
    ("PermissionDeniedError", 403, "{'message': 'The free tier of the model has been exhausted.', 'code': 'AllocationQuota.FreeTierOnly'}", "没有余额"),
    ("RateLimitError", 429, "{'error': {'code': '1113', 'message': '您的账户已欠费，请充值后重试'}}", "没有余额"),
    ("RateLimitError", 429, "{'error': {'code': '1305', 'message': '该模型当前访问量过大，请您稍后再试'}}", "过一会儿再试"),
    ("RateLimitError", 429, "{'error': {'code': '1302', 'message': '您的账户已达到速率限制，请您控制请求频率'}}", "过一会儿再试"),
    ("RateLimitError", 429, "Requests rate limit exceeded, please try again later.", "过一会儿再试"),
    ("BadRequestError", 400, "{'error': {'code': '1211', 'message': '模型不存在，请检查模型代码'}}", "找不到这个模型"),
])
def test_out_of_money_and_too_busy_are_two_different_things(name, status, message, expected):
    from astral_agents.companion import describe_error

    exc = type(name, (Exception,), {"status_code": status})(message)
    said = describe_error(exc)
    assert expected in said and not re.search(r"Error|Balance|Arrearage|FreeTier|1113|1305", said)


def _busy(message="{'error': {'code': '1305', 'message': '该模型当前访问量过大，请您稍后再试'}}"):
    return type("RateLimitError", (Exception,), {"status_code": 429})(message)


def test_a_busy_model_is_waited_for_and_an_empty_account_is_not(monkeypatch):
    from astral_agents import companion

    waited, answers = [], []
    monkeypatch.setattr(companion.time, "sleep", waited.append)

    def create(**request):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer, request

    answers[:] = [_busy(), _busy(), "好"]
    assert companion._when_free(create, model="m") == ("好", {"model": "m"}) and waited == list(companion.BUSY_WAITS)
    answers[:] = [_busy() for _ in range(9)]
    with pytest.raises(Exception, match="访问量过大"):
        companion._when_free(create)
    assert len(answers) == 9 - len(companion.BUSY_WAITS) - 1
    waited.clear()
    answers[:] = [_busy("您的账户已欠费，请充值后重试"), "好"]
    with pytest.raises(Exception, match="欠费"):
        companion._when_free(create)
    assert waited == [] and answers == ["好"]


def test_a_model_that_wants_the_limit_under_its_new_name_gets_it(monkeypatch):
    from astral_agents import companion

    monkeypatch.setattr(companion, "_NEW_LIMIT", set())
    refusal = "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead."
    sent = []

    def create(**request):
        sent.append(request)
        if "max_tokens" in request:
            raise type("BadRequestError", (Exception,), {"status_code": 400})(refusal)
        return "好"

    assert companion._when_free(create, model="new", max_tokens=9) == "好"
    assert sent[-1] == {"model": "new", "max_completion_tokens": 9}
    sent.clear()
    assert companion._when_free(create, model="new", max_tokens=9) == "好" and len(sent) == 1  # known by now


def test_thinking_is_switched_off_only_where_that_is_possible():
    from astral_agents.companion import request_extras

    zhipu = "https://open.bigmodel.cn/api/paas/v4"
    for model in ("glm-4.7-flash", "glm-4.5-flash", "glm-4.6"):
        assert request_extras(zhipu, model) == {"extra_body": {"thinking": {"type": "disabled"}}}
    # The older ones do not know it, and GLM-5.3 answers it with an error.
    assert not any(request_extras(zhipu, m) for m in ("glm-4-flash-250414", "glm-5.3-flash", "glm-5.4"))
    assert request_extras("https://api.deepseek.com", "glm-4.7-flash") == {}


def test_the_recap_waits_until_the_reply_is_written(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    from astral_agents import companion

    store = StoryStore(tmp_path / "order.sqlite")
    node = store.add("起点", "列车停了。", "三月七，丹恒")
    order = []

    def chunks(**request):
        order.append("reply")
        for text, end in (("我才", None), ("不怕呢！", "stop")):
            yield NS(choices=[NS(delta=NS(content=text), finish_reason=end)])
        order.append("written")

    client = NS(chat=NS(completions=NS(create=chunks)))
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setattr(companion, "model_ready", lambda store: True)
    monkeypatch.setattr(companion, "refresh_recaps", lambda store, node_id: order.append("recap"))
    monkeypatch.setattr(companion, "_client", lambda: contextlib.nullcontext(client))
    assert companion.generate(store, node, "你好", actor="三月七", live=True) == "我才不怕呢！"
    assert order == ["reply", "written", "recap"]
    # In a round the next one is still to answer.
    order.clear()
    companion.generate(store, node, "走吗", actor="丹恒", live=True, mode="group", group={"present": ["丹恒", "三月七"], "just_now": []})
    assert "recap" not in order


def test_an_answer_the_review_cuts_short_is_not_kept_as_an_answer(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    from astral_agents import companion

    store = StoryStore(tmp_path / "cut.sqlite")
    node = store.add("起点", "列车停了。", "三月七")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setattr(companion, "model_ready", lambda store: True)
    for reason in ("sensitive", "content_filter"):
        reply = [NS(choices=[NS(delta=NS(content="我其实"), finish_reason=None)]),
                 NS(choices=[NS(delta=NS(content=None), finish_reason=reason)])]
        client = NS(chat=NS(completions=NS(create=lambda reply=reply, **request: iter(reply))))
        monkeypatch.setattr(companion, "_client", lambda client=client: contextlib.nullcontext(client))
        with pytest.raises(ValueError, match="内容审核"):
            companion.generate(store, node, "你好", actor="三月七", live=True)


def test_an_offline_what_if_does_not_say_if_twice(tmp_path):
    from astral_agents.companion import StoryStore, offline_text

    store = StoryStore(tmp_path / "offline.sqlite")
    node = store.add("开局", "列车停了。", "三月七")
    for said in ("如果我当场拦住了TA", "我当场拦住了TA", "如果：我当场拦住了TA"):
        text = offline_text(store, node, said, mode="whatif")
        assert "如果·我当场拦住了TA" in text and "如果如果" not in text and "如果我当场拦住了TA——" in text


def test_a_long_playthrough_can_be_imported_again(tmp_path):
    from astral_agents.companion_models import StoryArchive

    # 1,485 lines came out of one session of 2 h 12 min; an export of three hours could not go back in.
    nodes = [{"id": f"n{i}", "created": "2026-12-24", "title": f"第 {i} 句", "content": "一句台词。", "cast": "三月七",
              "kind": "capture", "parent": f"n{i - 1}" if i else None} for i in range(6000)]
    assert len(StoryArchive.model_validate({"version": 1, "nodes": nodes}).nodes) == 6000


def test_describe_error_hides_english_bad_request_and_value_errors():
    from astral_agents.companion import describe_error

    BadRequestError = type("BadRequestError", (Exception,), {"message": "invalid_request_error: bad param"})
    msg = describe_error(BadRequestError("invalid_request_error"))
    assert "400" in msg and "invalid_request_error" not in msg
    en_val = describe_error(ValueError("Expecting value: line 1 column 1"))
    assert "Expecting value" not in en_val and "再试一次" in en_val
    assert describe_error(ValueError("父节点不存在")) == "父节点不存在"


def test_group_members_prefers_longer_names_and_sentence_start_single_chars():
    from astral_agents.companion import group_members

    branch = [
        {"id": "1", "kind": "capture", "cast": "丹恒，丹恒·饮月，三月七，刃", "content": "丹恒\n小心前面。"},
    ]
    # Single-char name "刃" inside a normal word should not be treated as addressing 刃.
    assert group_members(branch, "刀刃很锋利，大家小心", size=3)[0] != "刃"
    # Single-char name at the start does count.
    assert group_members(branch, "刃，你也说说看", size=3)[0] == "刃"
    # Longer name wins over substring ("丹恒·饮月" should not also match "丹恒").
    assert group_members(branch, "丹恒·饮月和三月七怎么看？", size=2) == ["丹恒·饮月", "三月七"]


def test_format_premise_and_check_connection_clean_think(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    from astral_agents import companion

    assert companion.format_premise("丹恒留下") == "如果：丹恒留下"
    assert companion.format_premise("如果丹恒留下") == "如果丹恒留下"

    captured = {}

    class Timeout:
        def __init__(self, total, connect=None):
            captured["timeout"] = (total, connect)

    class Client:
        def __init__(self, **kwargs):
            captured["kwargs"] = kwargs
            self.chat = SimpleNamespace(completions=SimpleNamespace(
                create=lambda **kw: SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="<think>思考</think>连接成功"))])))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=Client, Timeout=Timeout))
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setenv("ASTRAL_OPENAI_MODEL", "reasoner")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:11434/v1")
    store = StoryStore(tmp_path / "conn.sqlite")
    text, _ms = companion.check_connection(store)
    assert text == "连接成功"
    assert captured["timeout"] == (60.0, 10.0)


def test_the_longest_message_to_everyone_survives_an_archive(tmp_path):
    from astral_agents.companion import GROUP_MARK

    store = StoryStore(tmp_path / "long.sqlite")
    leaf = _scene(store, [("三月七", "留下来吧！"), ("丹恒", "时间不多了。")])
    store.chat(leaf, "丹恒", GROUP_MARK + "大" * 4000, "嗯。", round_id="r1")  # what the panel lets a player type
    copy = StoryStore(tmp_path / "copy.sqlite")
    assert copy.import_archive(store.export(leaf))
