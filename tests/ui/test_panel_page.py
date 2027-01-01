"""The overlay's page in a real browser, at the sizes it opens in.

What the player can read is a matter of layout, which no other test sees: up to 0.14.3 a branch's story
was squeezed into the panel and most of it could not be reached, and on a laptop the buttons under the
line were out of sight. The example scene (overlay_ui/sample.js) stands in for the program, so nothing
has to run behind the page (``drive`` is in conftest.py).
"""
import json
import re

import pytest

from astral_agents.overlay import MIN_PANEL_HEIGHT, MIN_PANEL_WIDTH, PANEL, UI_DIR

# As it opens on a full-HD screen (above the subtitles) at 100, 125 and 150 %, and as small as it can be dragged.
SIZES = [PANEL, (PANEL[0], 581), (PANEL[0], 480), (MIN_PANEL_WIDTH, MIN_PANEL_HEIGHT)]

DRIVE = r"""
const SIZES = %s, said = [], heard = [];
addEventListener("message", (e) => heard.push(e.data));
const wait = (ms) => new Promise((go) => setTimeout(go, ms));
async function play(width, height) {
  const frame = document.createElement("iframe");
  frame.style.cssText = `width:${width}px;height:${height}px;border:0;display:block`;
  frame.src = "index.html?try";
  document.body.append(frame);
  const all = (s) => [...frame.contentDocument.querySelectorAll(s)], one = (s) => frame.contentDocument.querySelector(s);
  const until = async (what, ok) => {
    for (let i = 0; i < 1200; i++) { try { const v = ok(); if (v) return v; } catch (e) { /* not there yet */ } await wait(50); }
    throw new Error(`${width}x${height}: waited for ${what}; the thread says: ${one("#thread") && one("#thread").textContent.slice(0, 200)}`);
  };
  const at = (n) => until(`moment ${n}`, () => one("#sample-at").textContent === n);
  const settled = () => until("the reply", () => !one(".is-streaming") && all("#thread .msg.them, #thread .story").length);
  // In sight: within the window, and not cut off by the box it is in.
  const seen = (node) => {
    const r = node.getBoundingClientRect(), box = node.closest("#moment, #composer, #thread").getBoundingClientRect();
    return r.height > 0 && r.top >= box.top - 1 && r.bottom <= box.bottom + 1 && r.left >= -1 && r.right <= width + 1;
  };
  const look = (when) => {
    const root = frame.contentDocument.documentElement;
    return { when, tools: all("#moment .moment-tools button, #whatif-toggle").filter((b) => !b.hidden).every(seen), send: seen(one("#send")),
             sideways: root.scrollWidth - root.clientWidth, thread: one("#thread").clientHeight };
  };
  const talk = () => all("#thread > *").map((n) => n.matches(".story") ? "story" : n.matches(".me") ? `me: ${n.textContent}`
    : n.matches(".them") ? `${n.dataset.who}: ${n.querySelector(".body").textContent}` : "note");
  const looks = [];
  await at("1 / 8");
  one("#more").click();  // what used to be six icons in the bar, in words
  const menu = { inside: one("#menu").getBoundingClientRect().left >= 0 && one("#menu").getBoundingClientRect().bottom <= height, says: one("#menu").innerText };
  const light = getComputedStyle(one("#panel")).backgroundColor;
  one("#theme").click(); await until("the dark look", () => one("html").dataset.theme === "dark");
  await wait(1200);  // it stays when the program is asked again
  menu.kept = one("html").dataset.theme === "dark";
  menu.closed = one("#menu").hidden; menu.dark = getComputedStyle(one("#panel")).backgroundColor !== light;
  one("#theme").click();
  looks.push(look("the first line"));
  one("#quick button").click(); await settled();
  const chat = talk();
  one("#input").value = "你喜欢什么颜色？"; one("#send").click();  // nothing is ready for that one
  const note = [await until("what to do instead", () => one("#thread .flash").textContent), one("#input").value];
  one("#input").value = "";
  one("#follow").click(); await at("2 / 8"); looks.push(look("2 / 8"));
  one("#prev").click(); await at("1 / 8");
  await until("the talk without the note", () => talk().join() === chat.join());
  one("#next").click(); await at("2 / 8");
  for (const n of ["3 / 8", "4 / 8"]) { one("#follow").click(); await at(n); looks.push(look(n)); }
  (await until("something to ask everyone", () => all("#quick button").length === 1 && one("#quick button"))).click();
  await until("three answers", () => all("#thread .msg.them").length === 3 && !one(".is-streaming"));
  const group = talk();
  one("#follow").click(); await at("5 / 8");
  looks.push(look("a choice"));
  (await until("the replies not taken", () => one("#untaken button"))).click();
  const card = await until("the story", () => one(".story"));
  looks.push(look("a branch"));
  const thread = one("#thread"), box = thread.getBoundingClientRect();
  const story = { text: card.textContent, cut: card.scrollHeight - card.clientHeight, top: card.getBoundingClientRect().top - box.top };
  thread.scrollTop += card.lastElementChild.getBoundingClientRect().bottom - box.bottom + 1;
  story.end = card.lastElementChild.getBoundingClientRect().bottom - box.bottom;
  (await until("something to ask in the branch", () => one("#quick button"))).click(); await settled();
  await until("the answer in the branch", () => all("#thread .msg.them").length > 1);
  const ways = [];  // what the button in the middle says it does, from the branch to the end and round again
  for (const n of ["5 / 8", "6 / 8", "7 / 8", "8 / 8", "1 / 8"]) { ways.push(one("#follow").textContent); one("#follow").click(); await at(n); }
  one("#next").click(); await at("2 / 8");
  one("#prev").click(); await at("1 / 8");
  frame.remove();
  return { size: [width, height], menu, chat, note, group, story, looks, ways };
}
(async () => {
  try { for (const [w, h] of SIZES) said.push(await play(w, h)); }
  catch (e) { said.push({ error: String(e && e.stack || e) }); }
  tell({ said, heard });
})();
"""


def sample():
    return json.loads(re.search(r"window\.SAMPLE = (\{.*\});", (UI_DIR / "sample.js").read_text(encoding="utf-8"), re.S)[1])


@pytest.fixture(scope="module")
def played(drive):
    """The example, played at every size."""
    result, missing = drive(UI_DIR, DRIVE % json.dumps(SIZES))
    errors = [r["error"] for r in result["said"] if "error" in r]
    assert not errors, errors[0]
    assert not missing
    return result


def test_the_buttons_are_in_reach_at_every_size(played):
    for play in played["said"]:
        for look in play["looks"]:
            where = f"{play['size']} at {look['when']}"
            assert look["tools"], f"{where}: the row under the line is cut off"
            assert look["send"] and look["sideways"] == 0, f"{where}: something is wider than the panel"
    # What a reply needs: some seven lines on a laptop at 150 %, a page on a desktop.
    first = {tuple(p["size"]): p["looks"][0]["thread"] for p in played["said"]}
    assert first[SIZES[0]] >= 220 and first[SIZES[1]] >= 170 and first[SIZES[2]] >= 120, first


def test_the_rest_is_in_a_menu_that_fits_and_goes_away(played):
    for play in played["said"]:
        menu = play["menu"]
        assert menu["inside"] and menu["closed"] and menu["dark"] and menu["kept"], play["size"]
        assert "换成" in menu["says"] and "深色" in menu["says"], "in words, not as icons to be guessed"


def test_a_branch_can_be_read_from_its_start_to_its_end(played):
    asked = sample()["whatifs"]["s5"][0]["node"]
    told = "".join(sample()["nodes"][asked]["story"].split())
    for play in played["said"]:
        story = play["story"]
        assert "".join(story["text"].split()) == told
        assert story["cut"] == 0, f"{play['size']}: {story['cut']} px of the story cannot be reached"
        assert 0 <= story["top"] <= 30, "written while an earlier conversation was open, it still opens at its start"
        assert story["end"] <= 0, "its last line can be scrolled to"


def test_people_answer_in_the_example_as_they_do_in_a_story(played):
    data = sample()
    alone, everyone = data["asks"]["s1"]["三月七"][0], data["asks"]["s4"]["大家"][0]
    for play in played["said"]:
        assert play["chat"] == [f"me: {alone['q']}", f"三月七: {alone['a']}"]
        assert play["group"] == [f"me: {everyone['q']}", *(f"{r['who']}: {r['a']}" for r in everyone["replies"])]
        assert play["ways"] == ["回到最新一句", "推进剧情", "推进剧情", "推进剧情", "从头再看"]


def test_a_question_of_ones_own_says_what_the_example_can_answer(played):
    for play in played["said"]:
        said, kept = play["note"]
        assert "示例里只备好了下面这几句" in said and kept == "你喜欢什么颜色？", play["size"]


def test_the_page_around_it_hears_which_moment_is_on(played):
    moments = [m["moment"] for m in played["heard"] if "moment" in m]
    assert moments == ["s1", "s2", "s1", "s2", "s3", "s4", "s5", "s5-1", "s5", "s6", "s7", "s8", "s1", "s2", "s1"] * len(SIZES)
