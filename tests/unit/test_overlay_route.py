"""The overlay page decides who a message is for (``route`` in app.js). These cases pin the
rules AGENTS.md describes; they run the real function in Node (skipped where Node is missing)."""
import json
import re
import shutil
import subprocess

import pytest

from astral_agents.overlay import FIGURES, UI_DIR

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js to run the page's JavaScript")

CAST = ["三月七", "丹恒", "刃", "开拓者"]
CASES = [
    # (message, actor in front of the player, expected)
    ("如果我当时没有上车", "三月七", {"whatif": True}),
    ("假如列车没有停下", "丹恒", {"whatif": True}),
    ("如果是你，你会怎么办？", "三月七", {"actor": "三月七"}),        # a question to someone
    ("如果「你」不在呢", "三月七", {"whatif": True}),                 # quoted words do not count
    ("大家怎么看？", "三月七", {"actor": "大家"}),
    ("丹恒和三月七怎么看", "三月七", {"actor": "大家"}),             # two names, nobody picked
    ("丹恒，你还好吗？", "三月七", {"actor": "丹恒"}),               # called by name
    ("你觉得丹恒怎么样", "三月七", {"actor": "三月七"}),             # talking about someone
    ("丹恒在想什么", "三月七", {"actor": "丹恒"}),                   # one name mentioned
    ("刃，你为什么在这里", "三月七", {"actor": "刃"}),               # one-character name at the start
    ("这一刃很漂亮", "三月七", {"actor": "三月七"}),                 # ...but not inside a sentence
    ("今天天气不错", "丹恒", {"actor": "丹恒"}),
]


def _route_source():
    page = (UI_DIR / "app.js").read_text(encoding="utf-8")
    start = page.index("  function route(text) {")
    end = page.index("\n  }\n", start) + len("\n  }\n")
    constants = [re.search(rf"const {name} = .*;", page)[0] for name in ("GROUP", "WHATIF_START")]
    return "\n".join(constants) + "\n" + page[start:end]


def _route(cases):
    """Where the page sends each (text, actor in front of the player, people in the scene)."""
    script = _route_source() + f"""
const results = [];
for (const [text, actor, cast] of {json.dumps(cases, ensure_ascii=False)}) {{
  globalThis.state = {{ whatif: false, actor, snap: {{ node: {{ cast }} }} }};
  results.push(route(text));
}}
process.stdout.write(JSON.stringify(results));
"""
    done = subprocess.run([NODE, "-e", script],
                          capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(done.stdout)


def test_messages_go_where_the_player_means():
    got = _route([[text, actor, CAST] for text, actor, _ in CASES])
    for (text, _, expected), result in zip(CASES, got, strict=True):
        assert result == expected, text


def test_the_questions_of_the_example_reach_whoever_they_are_for():
    data = json.loads(re.search(r"window\.SAMPLE = (\{.*\});", (UI_DIR / "sample.js").read_text(encoding="utf-8"), re.S)[1])
    cases = [(item["q"], who, node["cast"], {"actor": who})
             for key, node in data["nodes"].items() for who, items in data["asks"][key].items() for item in items]
    cases += [(item["q"], who, data["nodes"][key]["cast"], {"whatif": True})
              for key, items in data["whatifs"].items() for item in items for who in data["nodes"][key]["cast"]]
    for (text, who, _, expected), result in zip(cases, _route([case[:3] for case in cases]), strict=True):
        assert result == expected, f"{text} ({who})"


POSES = [
    # (bubble beside the sticker, capture state, pose)
    ("", "running", ""),              # the story moving on never changes it
    ("", "stopping", ""),
    ("", "waiting", "waiting"),
    ("", "paused", "asleep"),
    ("", "stopped", "asleep"),
    ("", "error", "error"),
    ("writing", "running", "writing"),
    ("ready", "error", "ready"),      # a waiting reply comes before what capture is doing
]


def test_the_sticker_shows_what_is_going_on():
    page = (UI_DIR / "app.js").read_text(encoding="utf-8")
    start = page.index("  function poseOf(")
    script = page[start:page.index("\n  }\n", start) + len("\n  }\n")] + f"""
console.log(JSON.stringify({json.dumps([[b, c] for b, c, _ in POSES])}.map(([b, c]) => poseOf(b, c))));"""
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    assert json.loads(out) == [pose for *_, pose in POSES]
    names = re.search(r"const FIGURES = {(.*)};", page)[1]
    assert tuple(re.findall(r"(\w+):", names)) == FIGURES
    for figure in FIGURES:  # every figure has every pose
        assert all((UI_DIR / f"{figure}{pose and '-' + pose}.webp").exists() for pose in ["perch", *(p for *_, p in POSES)])
