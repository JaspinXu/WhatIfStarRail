"""The website's first screen, played in a real browser: the scene around the panel has to say what the panel says."""
import importlib.util
import json
import re

import pytest

from astral_agents.env import PROJECT_ROOT
from astral_agents.overlay import UI_DIR

SIZES = [(1440, 800), (1280, 600), (390, 844)]  # a desktop, a laptop at 150 %, a phone

DRIVE = r"""
const SIZES = %s, said = [], PICTURES = "11111223";  // the letter lies there closed, then open; then the train arrives
const wait = (ms) => new Promise((go) => setTimeout(go, ms));
async function visit(width, height) {
  const frame = document.createElement("iframe");
  frame.style.cssText = `width:${width}px;height:${height}px;border:0;display:block`;
  frame.src = "index.html";
  document.body.append(frame);
  const page = () => frame.contentDocument, one = (s) => page().querySelector(s);
  const inner = (s) => one("#panel").contentDocument.querySelector(s);
  const until = async (what, ok) => {
    for (let i = 0; i < 1200; i++) {
      try { const v = ok(); if (v) return v; } catch (e) { /* not there yet */ }
      await (i %% 10 ? wait(50) : fetch("moment"));
    }
    throw new Error(`${width}x${height}: waited for ${what}`);
  };
  const open = () => one("#stage").classList.contains("open");
  const shown = () => one("#scenes .on").srcset.match(/scene-(\d)/)[1];
  const whole = () => until("the whole line", () => one("#said") && !one("#said .rest"));
  await until("the title", () => one("#sticker"));
  const waits = !one("#sticker").disabled && !open();  // the sticker lies on the line before the panel comes
  await until("the panel", open);
  for (const slide of page().getAnimations()) slide.finish();  // nothing is drawn here, so they would not get there
  const r = one("#panel").getBoundingClientRect(), s = one("#stage").getBoundingClientRect();
  const result = { size: [width, height], waits, lines: [], inside: r.top >= s.top && r.bottom <= s.bottom && r.left >= 0 && r.right <= width,
                   sideways: page().documentElement.scrollWidth - width,
                   // The stage cuts off what is too wide for it, without a scrollbar to tell.
                   cut: [...page().querySelectorAll("header > *, #line, #said, h2, h3, figure, .ways p, .poses li, .steps *")]
                     .filter((n) => { const b = n.getBoundingClientRect(); return b.width && (b.left < -1 || b.right > width + 1); })
                     .map((n) => n.id || n.className || n.tagName) };
  for (let n = 1; n <= 8; n++) {
    await until(`moment ${n}`, () => inner("#sample-at").textContent === `${n} / 8` && one("#said").textContent.trim() === inner("#line").textContent.trim());
    await whole();
    await until(`picture ${PICTURES[n - 1]} at line ${n}`, () => shown() === PICTURES[n - 1]);  // it is loaded and decoded first
    result.lines.push([one("#who").textContent, one("#said").textContent]);
    if (n === 5) {  // a "what if" in the panel: the game's story stays what it was
      (await until("the replies not taken", () => inner("#untaken button"))).click();
      await until("the story", () => inner(".story"));
      result.branch = [one("#said").textContent, shown()];
      inner("#follow").click();
      await until("back in the scene", () => inner("#sample-at").textContent === "5 / 8");
    }
    if (n < 8) one("#stage").click();
  }
  inner("#collapse").click();
  await until("the panel to go", () => !open());
  result.sticker = !one("#sticker").disabled;
  inner("#figure").click();
  await until("the other sticker", () => one("#sticker img").src.endsWith("/march-perch.webp"));
  // Dragged, it stays where it is put and stands there; by the line it lies down at the nearer end. Neither opens the panel.
  const sticker = one("#sticker"), rule = one(".rule").getBoundingClientRect(), pose = () => one("#sticker img").getAttribute("src").slice(6);
  const drag = async (node, event, dx, dy) => {  // no real pointer here, so nothing to capture
    node.setPointerCapture = () => {};
    const at = (type, x, y) => node.dispatchEvent(new PointerEvent(type, { bubbles: true, pointerId: 1, clientX: x, clientY: y, screenX: x, screenY: y }));
    at("pointerdown", 300, 300); at("pointermove", 300 + dx / 2, 300 + dy / 2); at("pointermove", 300 + dx, 300 + dy); at("pointerup", 300 + dx, 300 + dy);
    if (event) node.click();
    await wait(30);
  };
  const from = sticker.getBoundingClientRect();
  await drag(sticker, true, 30, -200);
  const aside = sticker.getBoundingClientRect();
  result.aside = [Math.round(aside.left - from.left), Math.round(aside.top - from.top), pose(), open()];
  await drag(sticker, true, rule.right - aside.right, from.top - aside.top + 20);
  const back = sticker.getBoundingClientRect();
  result.back = [Math.round(back.right - rule.right), Math.round(back.top - from.top), pose(), sticker.dataset.at, open()];
  sticker.click();
  await until("the panel again", open);
  // The corner sizes the panel, its top where it was; on a phone there is no room for it.
  const before = one("#panel").getBoundingClientRect();
  await drag(inner("#grip"), false, 60, -70);
  await wait(50);
  const after = one("#panel").getBoundingClientRect();
  result.sized = [after.width - before.width, after.height - before.height, after.top - before.top].map(Math.round);
  result.corner = inner("#grip").getBoundingClientRect().width > 0;
  frame.remove();
  return result;
}
(async () => {
  try { for (const [w, h] of SIZES) said.push(await visit(w, h)); }
  catch (e) { said.push({ error: String(e && e.stack || e) }); }
  tell(said);
})();
"""


@pytest.fixture(scope="module")
def visits(drive, tmp_path_factory):
    spec = importlib.util.spec_from_file_location("website", PROJECT_ROOT / "scripts" / "website.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    out = tmp_path_factory.mktemp("site") / "site"
    script.build(out)
    result, missing = drive(out, DRIVE % json.dumps(SIZES))
    errors = [r["error"] for r in result if "error" in r]
    assert not errors, errors[0]
    assert not missing
    return result


def test_the_scene_says_what_the_panel_says(visits):
    data = json.loads(re.search(r"window\.SAMPLE = (\{.*\});", (UI_DIR / "sample.js").read_text(encoding="utf-8"), re.S)[1])
    told = [(data["nodes"][key]["speaker"], data["nodes"][key]["line"]) for key in data["order"]]
    for visit in visits:
        assert [tuple(line) for line in visit["lines"]] == told
        assert visit["branch"] == [told[4][1], "1"], "a what-if must not change the game's side"


def test_the_panel_fits_the_screen_and_comes_and_goes(visits):
    for visit in visits:
        assert visit["inside"] and visit["sideways"] <= 0 and not visit["cut"], visit
        assert visit["sticker"], "collapsed, there is something to click to have it back"


def test_the_sticker_goes_where_it_is_put_and_the_panel_can_be_sized(visits):
    for visit in visits:
        assert visit["aside"] == [30, -200, "march.webp", False], visit["size"]
        assert visit["back"] == [0, 0, "march-perch.webp", "right", False], visit["size"]
        phone = visit["size"][0] < 900
        assert visit["corner"] is not phone
        assert visit["sized"] == ([0, 0, 0] if phone else [60, -70, 0]), visit["size"]
