import contextlib
import json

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
    assert "Chat Completions" in describe_error(NotFoundError())
    assert describe_error(ValueError("父节点不存在")) == "父节点不存在"
    assert "RuntimeError" in describe_error(RuntimeError("boom"))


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
