from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py"


def open_app(tmp_path, monkeypatch, name):
    monkeypatch.setenv("ASTRAL_COMPANION_DATABASE", str(tmp_path / name))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return AppTest.from_file(str(APP), default_timeout=120).run()


def view(app, label):
    app.radio(key="wf_view").set_value(label).run()
    assert not app.exception
    return app


def test_companion_create_whatif_continue_chat(tmp_path, monkeypatch):
    from astral_agents.companion import StoryStore

    app = open_app(tmp_path, monkeypatch, "companion.sqlite")
    assert app.radio(key="workspace").value == "星铁伴游"
    app.text_input(key="new_title").set_value("列车启程")
    app.text_area(key="new_content").set_value("三月七和丹恒在车门前等待玩家。")
    next(b for b in app.button if b.label == "建立剧情节点").click().run()
    assert not app.exception
    assert app.radio(key="wf_view").value == "⑂ 故事档案"  # creating jumps to the story view
    root = app.selectbox(key="story_selected").value
    app.text_area(key="whatif_text_" + root).set_value("列车提前十分钟关门")
    next(b for b in app.button if b.label == "⑂ 写下这个如果").click().run()
    assert not app.exception
    store = StoryStore(tmp_path / "companion.sqlite")
    fork = next(n for n in store.nodes() if n["kind"] == "fork")
    assert fork["parent"] == root and fork["content"].startswith("如果：列车提前十分钟关门")
    assert fork["title"].startswith("如果")  # offline sketch still carries a title line
    assert app.selectbox(key="story_selected").value == fork["id"]
    next(b for b in app.button if b.label == "自然演进一轮").click().run()
    assert not app.exception
    assert len(app.selectbox(key="story_selected").options) == 3
    view(app, "✧ 跨屏对话")
    app.chat_input[0].set_value("你现在担心什么？").run()
    assert not app.exception
    assert len(app.chat_message) == 2  # answered in place, no rerun needed


def test_default_workbench_starters_and_public_cards(tmp_path, monkeypatch):
    from astral_agents.companion import StoryStore

    database = tmp_path / "cards.sqlite"
    app = open_app(tmp_path, monkeypatch, "cards.sqlite")
    assert not app.exception
    assert app.radio(key="workspace").value == "星铁伴游"
    assert app.radio(key="wf_view").value == "◉ 伴游控制台"
    assert len(StoryStore(database).cards()) == 4
    assert "CANARY" not in str(StoryStore(database).cards())
    next(b for b in app.button if b.key == "begin_信号另一端的你").click().run()
    assert not app.exception
    assert app.radio(key="wf_view").value == "✧ 跨屏对话"  # starters open the conversation
    assert len(StoryStore(database).nodes()) == 1
    view(app, "◉ 伴游控制台")
    next(b for b in app.button if b.key == "begin_信号另一端的你").click().run()
    assert len(StoryStore(database).nodes()) == 1  # re-entering reuses the same root
    view(app, "⑂ 故事档案")
    app.text_input(key="library_query").set_value("不存在的剧情").run()
    assert any("找到 0 个节点" in c.value for c in app.caption)
    for label in ("◇ 角色档案", "⚙ 连接与设置"):
        view(app, label)


def test_an_empty_library_says_what_comes_next_on_every_page(tmp_path, monkeypatch):
    """No story yet: each page has the figure's advice and the openings, never a dead end."""
    app = open_app(tmp_path, monkeypatch, "empty.sqlite")
    shown = lambda: " ".join(m.value for m in app.markdown)  # noqa: E731
    assert 'class="wf-hero"' in shown()  # the whole key art greets a first visit
    assert 'class="capture-line' not in shown()  # no row of zeros for a recorder nobody has started
    for label in ("⑂ 故事档案", "✧ 跨屏对话"):
        view(app, label)
        assert 'class="guide"' in shown() and 'class="wf-hero slim"' in shown()
        assert not app.info and not app.text_input  # nothing to search, no bare notice
        assert any(b.key == "begin_列车启程前" for b in app.button)
    next(b for b in app.button if b.key == "begin_列车启程前").click().run()
    assert not app.exception
    view(app, "◉ 伴游控制台")
    assert 'class="wf-hero slim"' in shown()  # with a story open the work comes first


def test_prompt_chip_navigation_and_leaf_delete(tmp_path, monkeypatch):
    from astral_agents.companion import StoryStore

    database = tmp_path / "nav.sqlite"
    store = StoryStore(database)
    root = store.add("起点", "三月七在车门前等待。", "三月七")
    leaf = store.add("如果", "三月七决定留下。", "三月七", "fork", root)
    app = open_app(tmp_path, monkeypatch, "nav.sqlite")
    assert app.selectbox(key="story_selected").value == leaf
    view(app, "✧ 跨屏对话")
    next(b for b in app.button if b.key == "prompt_你现在最担心什么？").click().run()
    assert not app.exception
    assert store.chats(leaf, "三月七")[0]["question"] == "你现在最担心什么？"
    view(app, "⑂ 故事档案")
    next(b for b in app.button if b.key == "nav_parent").click().run()
    assert app.selectbox(key="story_selected").value == root
    assert any(b.key == "child_" + leaf for b in app.button)
    next(b for b in app.button if b.key == "child_" + leaf).click().run()
    app.checkbox(key="confirm_delete_" + leaf).check().run()
    next(b for b in app.button if b.key == "delete_" + leaf).click().run()
    assert not app.exception
    assert [n["id"] for n in store.nodes()] == [root]
    assert store.chats(leaf, "三月七") == []
    assert app.selectbox(key="story_selected").value == root


def test_live_generation_errors_are_actionable_and_write_nothing(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    from astral_agents.companion import StoryStore

    class AuthenticationError(Exception):
        pass

    class Client:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=self)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def create(self, **kwargs):
            raise AuthenticationError("bad key")

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=Client))
    database = tmp_path / "live.sqlite"
    store = StoryStore(database)
    store.save_setting("protocol", "chat")
    root = store.add("起点", "三月七在车门前等待。", "三月七")
    monkeypatch.setenv("ASTRAL_COMPANION_DATABASE", str(database))
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setenv("ASTRAL_OPENAI_MODEL", "test-model")
    app = AppTest.from_file(str(APP), default_timeout=120).run()
    assert app.toggle(key="use_live").value is True  # configured model turns live mode on
    view(app, "✧ 跨屏对话")
    app.chat_input[0].set_value("你好").run()
    assert not app.exception
    assert any("密钥无效" in e.value for e in app.error)
    assert store.chats(root, "三月七") == []


def test_progress_is_picked_by_chapter_and_old_versions_still_show():
    from app.companion_ui import progress_chapter, progress_text
    from astral_agents.lore import default_lore

    class Store(dict):
        def setting(self, key, default=""):
            return self.get(key, default)

    lore = default_lore()
    assert progress_chapter(lore, Store()) is None
    assert progress_chapter(lore, Store(lore_chapter="在我们的时代里", lore_progress="2.2")).since == "2.2"
    # saved by an older version of the studio: only a version number
    assert progress_chapter(lore, Store(lore_progress="2.5")).title == "再见，匹诺康尼"
    assert progress_text(lore, "3.0") == "到「落木逐火英雄纪」为止"


def test_a_file_that_is_no_story_is_explained_without_blaming_the_model():
    from pydantic import ValidationError

    from app.companion_ui import archive_problem
    from astral_agents.companion_models import StoryArchive

    def said(raw):
        with pytest.raises(ValidationError) as caught:
            StoryArchive.model_validate_json(raw)
        return archive_problem(caught.value)

    node = '{"id":"b","parent":"a","created":"x","title":"t","content":"c","cast":"三月七"}'
    assert said('{"version":1,"nodes":[' + node + "]}").startswith("节点重复、循环或缺少祖先")
    assert "不是完整的 JSON" in said('{"version":1,"nod')
    assert "不是本项目导出的故事" in said('{"hello":1}')
    assert archive_problem(ValueError("归档不能超过 8 MB")) == "归档不能超过 8 MB"


def test_dot_escape_and_studio_whatif_dedup_and_branch_history(tmp_path, monkeypatch):
    from app.companion_ui import _dot_escape
    from astral_agents.companion import StoryStore

    assert _dot_escape('a\\b"c\nd') == 'a\\\\b\\"c\\nd'

    database = tmp_path / "studio.sqlite"
    store = StoryStore(database)
    root = store.add("起点", "三月七在站台上。", "三月七")
    store.chat(root, "三月七", "站台上的风大吗？", "有一点，不过我很精神！")
    app = open_app(tmp_path, monkeypatch, "studio.sqlite")
    view(app, "⑂ 故事档案")
    # Invalid cast is rejected before calling generation or creating a fork.
    app.text_area(key="whatif_text_" + root).set_value("如果列车提前开走了")
    app.text_input(key="whatif_cast_" + root).set_value("，，")
    next(b for b in app.button if b.label == "⑂ 写下这个如果").click().run()
    assert any("在场人物" in e.value for e in app.error)
    assert len(store.nodes()) == 1
    # Leading "如果" is not doubled to "如果：如果…".
    app.text_input(key="whatif_cast_" + root).set_value("三月七")
    next(b for b in app.button if b.label == "⑂ 写下这个如果").click().run()
    assert not app.exception
    fork = next(n for n in store.nodes() if n["kind"] == "fork")
    assert fork["content"].startswith("如果列车提前开走了\n")
    # Cross-screen chat shows earlier branch history on the new fork.
    view(app, "✧ 跨屏对话")
    assert len(app.chat_message) == 2
