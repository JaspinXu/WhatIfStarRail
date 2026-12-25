import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "lore_versions", Path(__file__).resolve().parents[2] / "scripts" / "lore_versions.py")
lore_versions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lore_versions)

PAGE = """{{Mission Infobox|characters = Kafka}}
==Dialogue==
:{{A|VO jingliu 101.ogg}} '''[[Jingliu|Lady's Voice]]:''' Who are you?<ref>A nod to Gilgamesh.</ref>
:'''[[Welt]]:''' The {{Color|keyword|Ten Stonehearts}} are here.
==Trivia==
Amphoreus was considered."""


def test_only_what_the_player_reads_counts():
    text = lore_versions.dialogue(PAGE)
    assert "Lady's Voice" in text and "Welt" in text and "Ten Stonehearts" in text
    assert not any(word in text for word in ("Kafka", "Jingliu", "jingliu", "Gilgamesh", "Amphoreus"))
    assert lore_versions.dialogue("no scene here") == ""


def test_a_name_heard_before_its_version_is_reported_once_and_pushes_the_guess():
    entries = [("a", "甲", "1.0", "Alpha"), ("b", "乙", "2.2", "Beta")]
    missions = [{"title": "one", "version": "1.0", "text": "Alpha and Betamax"},
                {"title": "two", "version": "1.2", "text": "Beta speaks"},
                {"title": "three", "version": "2.2", "text": "Beta again"}]
    early, pushed = lore_versions.report(missions, entries)
    assert len(early) == 1 and early[0].startswith("b（乙）") and "two" in early[0]
    assert len(pushed) == 1 and "two" in pushed[0] and "2.2" in pushed[0]


def test_everyday_words_and_paths_are_left_out():
    listed = {name for _, name, _, _ in lore_versions.names()}
    assert "丹恒" in listed and not listed & {"翡翠", "黄泉", "太一", "公司", "Archer"}
