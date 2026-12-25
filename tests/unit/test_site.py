"""The website is put together from parts that live elsewhere: they must not drift apart unseen."""
import importlib.util
import json
import re
from html.parser import HTMLParser

import pytest

from astral_agents.env import PROJECT_ROOT

SITE = PROJECT_ROOT / "site"
PAGE = (SITE / "index.html").read_text(encoding="utf-8")


def load_script():
    spec = importlib.util.spec_from_file_location("website", PROJECT_ROOT / "scripts" / "website.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("built") / "site"
    load_script().build(out)
    return out


class Elements(HTMLParser):
    """Every element with its attributes and all the text in it."""

    EMPTY = {"img", "meta", "link", "path", "stop", "use", "wbr", "br"}

    def __init__(self, page):
        super().__init__()
        self.found, self.open = [], []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        element = {"tag": tag, "attrs": dict(attrs), "text": "", "inside": list(self.open)}
        self.found.append(element)
        if tag not in self.EMPTY:
            self.open.append(element)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.EMPTY:
            self.open.pop()

    def handle_endtag(self, tag):
        while self.open and self.open.pop()["tag"] != tag:
            pass

    def handle_data(self, data):
        for element in self.open:
            element["text"] += data


def test_every_file_the_pages_name_is_there(built):
    names = set()
    for element in Elements(PAGE).found:
        attrs = element["attrs"]
        names.update(attrs[a] for a in ("src", "href") if attrs.get(a))
        names.update(part.split()[0] for part in (attrs.get("srcset") or "").split(",") if part.strip())
    names.update(re.findall(r'url\("([^"#]+)"\)', (SITE / "site.css").read_text(encoding="utf-8")))
    for figure in ("elio", "march"):
        names.update(f"panel/{figure}{pose}.webp" for pose in re.findall(r'data-pose="([^"]*)"', PAGE))
    names.update(f"img/scene-{n}{size}.webp" for n in (1, 2, 3) for size in ("", "-s"))
    names.update(re.findall(r'content="https://jaspinxu\.github\.io/WhatIfStarRail/([^"]+)"', PAGE))
    here = {n.split("?")[0] for n in names if not n.startswith(("https://", "#"))}
    assert len(here) > 20
    assert not [n for n in sorted(here) if not (built / n).is_file()]
    ids = {e["attrs"].get("id") for e in Elements(PAGE).found}
    assert not [n for n in names if n.startswith("#") and n[1:] not in ids]


def test_what_it_quotes_is_the_example_word_for_word():
    sample = json.loads(re.search(r"window\.SAMPLE = (\{.*\});", (PROJECT_ROOT / "src/astral_agents/overlay_ui/sample.js").read_text(encoding="utf-8"), re.S)[1])
    nodes, elements = sample["nodes"], Elements(PAGE).found
    first = nodes[sample["order"][0]]
    said = {e["attrs"].get("id"): e["text"] for e in elements}
    assert (said["who"], said["said"]) == (first["speaker"], first["line"])
    quoted = 0
    for element in elements:
        source = next((e["attrs"]["data-from"] for e in element["inside"] if e["attrs"].get("data-from")), None)
        if not source or element["tag"] != "p":
            continue
        node, text = nodes[source], element["text"]
        if node.get("story"):
            assert text in node["story"], f"{source}: {text}"
        else:
            assert text == node["speaker"] + node["line"]
        quoted += 1
    assert quoted == 4
    assert f"你说：「{nodes['s5']['line']}」" in PAGE
    assert all(f"如果{option.rstrip('。')}" in PAGE for option in nodes["s5"]["options"])


def test_the_panel_is_loaded_by_the_script_that_listens_to_it():
    # Named in the page, it could be ready first and say so to nobody: it would then never open.
    frame = next(e for e in Elements(PAGE).found if e["attrs"].get("id") == "panel")
    assert "src" not in frame["attrs"]
    script = (SITE / "site.js").read_text(encoding="utf-8")
    assert script.index('addEventListener("message"') < script.index('panel.src = "panel/index.html?try"')


def test_the_install_commands_are_the_readme_s():
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    commands = [e["text"] for e in Elements(PAGE).found if e["tag"] == "code"]
    assert len(commands) == 2
    assert all(f"```powershell\n{command}\n```" in readme for command in commands)


def test_the_serif_can_draw_everything_set_in_it():
    script = load_script()
    missing = script.serif_text() - set(script.SERIF.read_text(encoding="utf-8"))
    assert not missing, f"python scripts/website.py <folder> --font NotoSerifSC-VF.ttf, for {''.join(sorted(missing))}"
