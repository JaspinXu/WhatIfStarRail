import json

import pytest

from astral_agents.companion import StoryStore, build_request
from astral_agents.lore import (
    Chapter,
    Entity,
    Fact,
    Form,
    Lore,
    Relation,
    default_lore,
    infer_progress,
    path_of,
    world_context,
)
from astral_agents.overlay import ART, AVATARS


def entity(id, name, since="1.0", type="character", **extra):
    return Entity(id=id, type=type, name=name, since=since, summary=f"{name}的简介。", sources=("x",), **extra)


@pytest.fixture
def lore():
    return Lore([
        entity("dan-heng", "丹恒", facts=(Fact("前世是饮月君", "1.3"),), voice="冷静寡言",
               relations=(Relation("follows", "path-hunt", "1.0"),)),
        entity("dan-heng-il", "丹恒·饮月", since="1.3"),
        entity("blade", "刃", since="1.2"),
        entity("cyrene", "昔涟", since="3.7"),
        entity("amphoreus", "翁法罗斯", since="3.0", type="world"),
        entity("path-hunt", "巡猎", type="path"),
        entity("path-remembrance", "记忆", type="path"),
        entity("express", "星穹列车", type="faction", aliases=("列车",)),
        entity("arc-start", "序章篇", type="arc", facts=(Fact("登上列车", "1.0"), Fact("抵达罗浮", "1.1"))),
        entity("arc-late", "翁法罗斯篇", since="3.0", type="arc"),
    ])


def test_link_prefers_longest_names_and_ignores_everyday_words(lore):
    names = [e.name for e in lore.link("丹恒•饮月望着丹恒。我失去了记忆，列车上没人提记忆命途。")]
    assert names == ["丹恒·饮月", "丹恒", "记忆"]  # 「列车」 is generic; bare 记忆 is a word, 记忆命途 the Path


def test_single_character_names_count_in_cast_lists_only(lore):
    assert lore.link("刀刃很锋利") == []
    assert infer_progress(lore, ["刃：我来了", "丹恒，刃"]) == "1.0"
    assert infer_progress(lore, [], names=["刃：我来了", "丹恒，刃"]) == "1.2"


def test_progress_comes_from_what_the_branch_has_shown(lore):
    assert infer_progress(lore, ["丹恒看着窗外"]) == "1.0"
    assert infer_progress(lore, ["昔涟轻声说"]) == "3.7"
    assert infer_progress(lore, ["丹恒看着窗外"], setting="2.0") == "2.0"
    assert infer_progress(lore, ["丹恒看着窗外"], setting="胡写") == "1.0"


def test_dialogue_fragments_do_not_raise_progress():
    lore = Lore([entity("dan-heng", "丹恒"), entity("path-order", "秩序", since="2.0", type="path"),
                 entity("blade", "刃", since="1.2")])
    assert infer_progress(lore, ["三月七\n你是说，秩序，对吧？"]) == "1.0"
    branch = [{"content": "三月七\n你是说，秩序，刃？", "cast": "三月七，丹恒", "kind": "capture"}]
    assert world_context(branch, lore=lore)["progress"] == "1.0"
    bridge = [{"content": "丹恒：秩序，刃，都不重要。", "cast": "丹恒", "kind": "capture"}]
    assert world_context(bridge, lore=lore)["progress"] == "1.0"
    cast = [{"content": "走吧。", "cast": "丹恒，刃", "kind": "capture"}]
    assert world_context(cast, lore=lore)["progress"] == "1.2"


def test_a_word_that_may_mean_something_else_is_no_proof_of_progress():
    lore = default_lore()
    for line in ("这块翡翠成色不错。", "星期日我休息。", "擦出了一点火花。", "黄泉路上走一遭。", "你今天不太一样。",
                 "他沉迷思考。", "时光逝去。"):
        assert infer_progress(lore, [line]) == "1.0", line
    assert infer_progress(lore, [], names=["黄泉"]) == "2.0"  # on the cast list it is her
    assert [e.id for e in lore.link("黄泉也在场。")] == ["acheron"]  # and a mention is still a mention


def test_generated_nodes_do_not_raise_progress(lore):
    shown = {"content": "丹恒：别走太远。", "cast": "丹恒", "kind": "capture"}
    fork = {"content": "如果：昔涟来了\n昔涟笑着说话。", "cast": "丹恒，昔涟", "kind": "fork"}
    cont = {"content": "昔涟走过来。", "cast": "昔涟", "kind": "continuation"}
    world = world_context([shown, fork, cont], lore=lore)
    assert world["progress"] == "1.0" and "昔涟" not in json.dumps(world, ensure_ascii=False)


def test_world_context_hides_later_facts_and_entities(lore):
    branch = [{"content": "丹恒：别走太远。", "cast": "丹恒"}]
    world = world_context(branch, actor="丹恒", lore=lore)
    assert world["progress"] == "1.0" and [n["name"] for n in world["notes"]] == ["丹恒"]
    assert "饮月" not in json.dumps(world, ensure_ascii=False)
    assert world["notes"][0]["voice"] == "冷静寡言" and "行于巡猎" in world["notes"][0]["note"]

    later = world_context(branch, actor="丹恒", setting="1.3", lore=lore)
    assert "前世是饮月君" in later["notes"][0]["note"]
    # Only what the branch shows becomes a note: 翁法罗斯 needs to appear on screen first.
    assert "翁法罗斯" not in json.dumps(later, ensure_ascii=False)
    there = world_context(branch + [{"content": "昔涟：欢迎来到翁法罗斯。", "cast": "昔涟"}], lore=lore)
    assert there["progress"] == "3.7" and [n["name"] for n in there["notes"]] == ["昔涟", "翁法罗斯", "丹恒"]


def test_validate_reports_broken_references_and_versions():
    broken = Lore([entity("a", "甲", relations=(Relation("ally", "missing", "1.0"),)),
                   entity("b", "乙", since="2"), entity("c", "甲")])
    problems = "\n".join(broken.validate())
    assert "missing" in problems and "版本号格式" in problems and "「甲」" in problems


def test_shipped_lore_is_consistent():
    lore = default_lore()
    assert len(lore) > 200
    assert lore.validate() == []
    assert lore.find("三月七") and lore.find("黑塔空间站")


def test_build_request_sends_gated_world_notes(tmp_path):
    store = StoryStore(tmp_path / "s.sqlite")
    node = store.add("实况", "丹恒：列车再过十分钟就要跃迁。", "丹恒", kind="capture")
    _, system, payload = build_request(store, node, "你以前是谁？", actor="丹恒")
    world = json.loads(payload)["world_notes"]
    assert "world_notes" in system and world["progress"] == "1.0"
    assert world["notes"][0]["name"] == "丹恒" and "丹枫" not in payload


def test_neighbors_go_both_ways_and_respect_progress(lore):
    hunt, dan_heng = lore.entities["path-hunt"], lore.entities["dan-heng"]
    assert lore.neighbors(hunt, "1.0") == [("follows", dan_heng, False)]
    assert lore.neighbors(dan_heng, "1.0") == [("follows", hunt, True)]
    late = Lore([entity("a", "甲", relations=(Relation("ally", "b", "2.0"),)), entity("b", "乙")])
    assert late.neighbors(late.entities["a"], "1.0") == []


def test_a_path_shows_only_once_the_story_has_revealed_it():
    lore = Lore([entity("march", "三月七", relations=(Relation("follows", "path-preservation", "1.0"),
                                                     Relation("follows", "path-the-hunt", "2.6"))),
                 entity("pom", "帕姆"), entity("xianzhou", "仙舟", type="world")])
    assert path_of(lore, "三月七", "1.0") == ("march", "preservation")
    assert path_of(lore, "三月七", "3.0") == ("march", "the-hunt")  # the newest revealed path
    assert path_of(lore, "帕姆", "3.0") == ("pom", "")
    assert path_of(lore, "仙舟", "3.0") == ("", "") and path_of(lore, "路人", "3.0") == ("", "")


def test_chapters_turn_a_mission_name_into_a_version():
    lore = default_lore()
    assert len(lore.chapters) >= 28 and lore.chapters[0].title == "今天是昨天的明天"
    assert lore.chapter("再见，匹诺康尼").since == "2.3"
    assert lore.chapter("没有这一章") is None
    # A version means "every chapter up to it": 2.5 had no Trailblaze chapter, so it is still 2.3's.
    assert lore.chapter_at("2.5").title == "再见，匹诺康尼"
    assert lore.chapter_at("1.1").title == "乘槎驭风仙窟游"
    assert lore.chapter_at("0.9") is None and lore.chapter_at("") is None
    # chapter names say where the player is, never what happens there
    assert all(len(c.title) <= 16 for c in lore.chapters)


def test_chapter_list_must_be_in_version_order():
    chapters = [Chapter("一", "甲", "1.2"), Chapter("一", "乙", "1.0"), Chapter("一", "乙", "x")]
    problems = " ".join(Lore([entity("a", "甲甲")], chapters).validate())
    assert "排在更晚版本的章节后面" in problems and "版本号格式不对" in problems and "重复" in problems


def test_a_form_has_its_own_face_and_path_and_waits_for_its_version():
    lore = Lore([entity("robin", "知更鸟", since="2.0", relations=(Relation("follows", "path-harmony", "2.2"),),
                        forms=(Form("robin-summeretto", "知更鸟·晴歌", "4.5", "path-remembrance"),)),
                 entity("path-harmony", "同谐", type="path"), entity("path-remembrance", "记忆", type="path")])
    assert path_of(lore, "知更鸟", "4.8") == ("robin", "harmony")
    assert path_of(lore, "知更鸟•晴歌", "4.8") == ("robin-summeretto", "remembrance")  # the game's own dot
    assert path_of(lore, "知更鸟·晴歌", "4.4") == ("robin-summeretto", "")
    assert lore.find("知更鸟·晴歌").id == "robin" and lore.form("知更鸟") is None
    assert [e.id for e in lore.link("知更鸟•晴歌走上沙滩。")] == ["robin"]
    assert lore.entities["robin"].forms_at("4.4") == []


def test_the_ordinary_name_keeps_the_path_its_face_shows():
    lore = default_lore()
    assert path_of(lore, "丹恒", "4.8") == ("dan-heng", "the-hunt")
    assert path_of(lore, "丹恒·腾荒", "4.8") == ("dan-heng-permansor-terrae", "preservation")
    assert path_of(lore, "三月七", "4.8") == ("march-7th", "preservation")
    assert path_of(lore, "银狼LV.999", "4.8") == ("silver-wolf-lv999", "elation")
    assert path_of(lore, "阿哈", "4.8") == ("aeon-aha", "elation")


def test_validate_checks_forms():
    broken = Lore([entity("a", "甲", since="2.0", forms=(Form("b", "甲·新", "1.0", "path-none"),)), entity("b", "乙")])
    problems = "\n".join(broken.validate())
    assert "重复" in problems and "早于实体本身" in problems and "path-none" in problems


def test_every_shipped_face_belongs_to_someone_in_the_lore():
    lore = default_lore()
    known = set(lore.entities) | {f.id for e in lore.entities.values() for f in e.forms}
    for folder in (AVATARS, ART):
        faces = {p.stem for p in folder.glob("*.webp")}
        assert faces <= known
        assert {f.id for e in lore.entities.values() for f in e.forms} <= faces


def test_world_context_stops_scanning_once_limit_is_reached(lore, monkeypatch):
    branch = [{"content": f"丹恒在黑塔空间站第 {i} 幕", "cast": "丹恒"} for i in range(20)] + [
        {"content": "昔涟与丹恒在翁法罗斯。", "cast": "昔涟，丹恒"},
    ]
    calls = []
    real_link = lore.link

    def tracked_link(text, **options):
        calls.append(text)
        return real_link(text, **options)

    monkeypatch.setattr(lore, "link", tracked_link)
    world = world_context(branch, actor="丹恒", setting="3.7", lore=lore, limit=2)
    assert [n["name"] for n in world["notes"]] == ["丹恒", "昔涟"]
    # world_context passes "content\ncast"; after the newest node filled limit=2, older nodes are skipped.
    scan_calls = [text for text in calls if "\n" in text]
    assert len(scan_calls) == 1
