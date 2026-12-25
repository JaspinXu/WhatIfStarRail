import json
import re

import pytest
from typer.testing import CliRunner

from astral_agents.cli import app
from astral_agents.lore import GENERIC, Entity, Fact, Lore, default_lore
from astral_agents.sillytavern import character_book, character_card, entity_keys, world_info

CARD_FIELDS = {"name", "description", "personality", "scenario", "first_mes", "mes_example", "creator_notes",
               "system_prompt", "post_history_instructions", "alternate_greetings", "character_book", "tags",
               "creator", "character_version", "extensions"}
ENTRY_FIELDS = {"keys", "content", "extensions", "enabled", "insertion_order", "case_sensitive", "name",
                "priority", "id", "comment", "selective", "secondary_keys", "constant", "position"}


def tiny() -> Lore:
    return Lore([
        Entity("a", "character", "甲乙", "1.0", "早期人物。", aliases=("小甲",), voice="说话轻快",
               facts=(Fact("早期事实", "1.0"), Fact("晚期事实", "3.0"))),
        Entity("b", "character", "丙", "1.0", "单字名人物。"),
        Entity("c", "character", "丁戊", "3.0", "晚期人物。"),
        Entity("p", "path", "记忆", "1.0", "一条命途。"),
        Entity("g", "term", "列车", "1.0", "泛称本身就是条目。"),
        Entity("x", "faction", "星穹列车", "1.0", "泛称只是别名。", aliases=("列车",)),
    ])


def test_book_and_world_info_shapes():
    lore = tiny()
    book = character_book(lore, "2.0")
    assert isinstance(book["extensions"], dict)
    for i, entry in enumerate(book["entries"]):
        assert set(entry) == ENTRY_FIELDS and entry["id"] == i and entry["enabled"] is True
        assert entry["position"] in ("before_char", "after_char")
        assert all(isinstance(k, str) and k for k in entry["keys"])
    info = world_info(lore, "2.0")
    assert list(info["entries"]) == [str(i) for i in range(len(info["entries"]))]
    for uid, entry in info["entries"].items():
        assert entry["uid"] == int(uid)
        assert {"key", "keysecondary", "comment", "content", "constant", "selective", "order", "position",
                "disable"} <= set(entry)
    assert "非官方同人" in info["description"] and "2.0" in info["description"]


def test_gating_hides_later_entities_and_facts():
    text = json.dumps(world_info(tiny(), "2.0"), ensure_ascii=False)
    assert "丁戊" not in text and "晚期事实" not in text and "早期事实" in text
    assert "晚期事实" in json.dumps(world_info(tiny(), "3.0"), ensure_ascii=False)


def test_entries_use_exactly_note_text():
    lore = default_lore()
    info = world_info(lore, "2.3")
    for entry in info["entries"].values():
        assert entry["content"]
    expected = {lore.note(e, "2.3", voice=True)["note"] for e in lore.entities.values() if e.known("2.3")}
    assert {e["content"].split("）：", 1)[1] for e in info["entries"].values()} == expected
    assert len(info["entries"]) == sum(e.known("2.3") for e in lore.entities.values())


def test_generic_single_char_and_path_keys():
    lore = tiny()
    assert entity_keys(lore.entities["b"]) == ["「丙」"]
    assert entity_keys(lore.entities["g"]) == ["列车"]  # the entry is about the word itself
    assert entity_keys(lore.entities["x"]) == ["星穹列车", "「列车」"]  # as an alias it never fires alone
    assert entity_keys(lore.entities["p"]) == ["记忆命途", "「记忆」"]
    assert entity_keys(lore.entities["a"]) == ["甲乙", "小甲"]
    for entity in default_lore().entities.values():
        for key in entity_keys(entity):
            bare = key and not key.startswith("「") and not key.endswith("命途")
            assert not bare or (len(key) >= 2 and (key not in GENERIC or key == entity.name))
    assert entity_keys(default_lore().entities["aeon-ena"])[0] == "「太一」"  # never on 不太一样


def test_card_fields_and_text():
    card = character_card(tiny(), "小甲", "2.0")
    assert card["spec"] == "chara_card_v2" and card["spec_version"] == "2.0"
    data = card["data"]
    assert set(data) == CARD_FIELDS
    assert data["name"] == "甲乙" and data["personality"] == "说话轻快" and "晚期事实" not in json.dumps(card, ensure_ascii=False)
    assert data["creator"] == "WhatIfStarRail" and {"崩坏：星穹铁道", "同人"} <= set(data["tags"])
    assert "非官方同人整理（WhatIfStarRail · 星铁如果说）" in data["creator_notes"]
    assert "进度 2.0" in data["scenario"] and data["first_mes"].strip()
    assert all(entry["name"] != "甲乙" for entry in data["character_book"]["entries"])


def test_card_first_mes_copies_nothing_from_lore():
    lore = default_lore()
    greeting = character_card(lore, "姬子", "2.3")["data"]["first_mes"]
    stripped = greeting.replace("姬子", "")
    corpus = "".join(e.summary + "".join(f.text for f in e.facts) + e.voice for e in lore.entities.values())
    runs = re.findall(r"[一-鿿]{6,}", stripped)
    assert not any(run in corpus for run in runs)


def test_card_errors():
    lore = tiny()
    with pytest.raises(ValueError, match="没有找到"):
        character_card(lore, "不存在", "2.0")
    with pytest.raises(ValueError, match="才出场"):
        character_card(lore, "丁戊", "2.0")
    with pytest.raises(ValueError, match="只有人物"):
        character_card(lore, "记忆", "2.0")


def test_cli_writes_valid_json(tmp_path):
    runner = CliRunner()
    out = tmp_path / "wi.json"
    result = runner.invoke(app, ["lore", "--progress", "2.3", "--sillytavern", str(out)])
    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text(encoding="utf-8"))["entries"]
    card = tmp_path / "card.json"
    result = runner.invoke(app, ["lore", "--progress", "2.3", "--sillytavern", str(card), "--card", "姬子"])
    assert result.exit_code == 0, result.output
    data = json.loads(card.read_text(encoding="utf-8"))
    assert data["data"]["name"] == "姬子" and data["data"]["character_book"]["entries"]
    result = runner.invoke(app, ["lore", "--sillytavern", str(tmp_path / "x.json"), "--card", "不存在"])
    assert result.exit_code != 0 and not (tmp_path / "x.json").exists()
    assert runner.invoke(app, ["lore", "--card", "姬子"]).exit_code != 0


def test_cli_progress_takes_a_chapter_name(tmp_path):
    runner = CliRunner()
    by_chapter, by_version = tmp_path / "a.json", tmp_path / "b.json"
    assert runner.invoke(app, ["lore", "--progress", "再见，匹诺康尼", "--sillytavern", str(by_chapter)]).exit_code == 0
    assert runner.invoke(app, ["lore", "--progress", "2.3", "--sillytavern", str(by_version)]).exit_code == 0
    assert by_chapter.read_text(encoding="utf-8") == by_version.read_text(encoding="utf-8")
    assert runner.invoke(app, ["lore", "--progress", "第三章"]).exit_code != 0
