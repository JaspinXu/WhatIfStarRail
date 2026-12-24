"""Render docs/assets/readme/overlay.webp: the overlay on a real moment of the game.

``game.webp`` is a frame the capture tool recorded while the project's author played (1080p,
2026-12-24; the bottom strip with the player's UID is cut off). The overlay hides itself from
screenshots, so it is not in that frame: here the same page (index.html, real OverlayApi, a
temporary story database) is put back where the program puts it, by the program's own numbers,
on a 1920x1080 screen at 125% scaling. The answer is what the model really replied to that
question with this scene as its story. Two frames: the sticker lying on the dialogue's line, then
the panel after a click; it plays three times and rests on the panel. Re-run after UI changes:

    python docs/assets/readme/src/overlay.py
"""
import json
import os
import shutil
import tempfile
from pathlib import Path

from PIL import Image
from render import ROOT, UI, screenshots

from astral_agents.companion import StoryStore
from astral_agents.companion_models import IngestEvent
from astral_agents.overlay import MARGIN, ORB, PERCH, PERCH_ROW, OverlayApi
from astral_agents.screen_owner import SUBTITLE_BOX
from astral_agents.subtitles import RULE_ENDS, RULE_ROW

OUT = ROOT / "docs" / "assets" / "readme" / "overlay.webp"
HERE = Path(__file__).parent
SCENE = HERE / "game.webp"

SPEAKER, LINE = "三月七", "……怎么又用这种眼神！这不是抛出所有的可能性嘛，保不准就是真相呢。"
CAST = "开拓者，丹恒，姬子，瓦尔特，三月七"
QUESTION = "三月七，她住得远的话，你敢去敲门吗？一句话。"
ANSWER = ("敢啊，这有什么不敢的！——喂，别又用那种眼神看我！我是认真的，敲门之前先拍张照当证据，再带点吃的当见面礼，万一真是她呢？"
          "不过话说回来，我连她长什么样都不知道，就这么冲过去敲门，总觉得有点莽。……要不你陪我一起去？")

# The screen in the units windows are placed in, and the part of it the frame still shows.
SCREEN, SHOWN = (1536, 864), (1485, 835)
PANEL = (392, 804)  # dragged taller than it opens: beside this line, not over it
REPLY_TOP = 478  # where the answer starts in that panel
RULE = (SCREEN[0] * (SUBTITLE_BOX[0] + SUBTITLE_BOX[2] * RULE_ENDS[0]),
        SCREEN[1] * (SUBTITLE_BOX[1] + SUBTITLE_BOX[3] * RULE_ROW))
STICKER = (round(RULE[0] - PERCH["elio"][0]), round(RULE[1] - PERCH_ROW))  # OverlayApi._perch_spot, left

BRIDGE = """<script>
const SNAP = %s;
const CHATS = %s;
const MOCK = {
  snapshot: (id, brief) => brief ? {...SNAP, node: null, perched: "left"} : SNAP,
  chats: (id, actor) => CHATS[actor] || [],
};
window.pywebview = {api: new Proxy({}, {get: (_, name) => async (...a) => (MOCK[name] ? MOCK[name](...a) : null)})};
window.dispatchEvent(new Event("pywebviewready"));
if (location.search.includes("panel")) setTimeout(() => {
  window.overlay.receive("mode", null, {expanded: true});
  setTimeout(() => document.activeElement && document.activeElement.blur(), 300);
}, 50);
else document.head.insertAdjacentHTML("beforeend", "<style>html, body { background: transparent !important; }</style>");
</script>"""

# The collapsed page is see-through only when its iframe has the page's own color scheme (dark);
# otherwise Chrome backs it with an opaque canvas.
SHOT = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
:root {{ color-scheme: light; }}
html, body {{ margin: 0; width: {SHOWN[0]}px; height: {SHOWN[1]}px; overflow: hidden; background: #0b0d1c; }}
body {{ position: relative; }}
.scene {{ position: absolute; left: 0; top: 0; width: 100%; height: 100%; }}
.panel {{ position: absolute; left: {MARGIN}px; top: {MARGIN}px; width: {PANEL[0]}px; height: {PANEL[1]}px; border: 0; border-radius: 8px;
         box-shadow: 0 16px 44px rgba(0, 0, 0, .45); }}
.orb {{ position: absolute; left: {STICKER[0]}px; top: {STICKER[1]}px; width: {ORB[0]}px; height: {ORB[1]}px; border: 0; color-scheme: dark; }}
.pointer {{ position: absolute; left: {STICKER[0] + 24}px; top: {STICKER[1] + 66}px; width: 28px; filter: drop-shadow(0 2px 4px rgba(0, 0, 0, .5)); }}
body.closed .panel, body.open .orb, body.open .pointer {{ display: none; }}
</style></head><body class="STATE">
<img class="scene" src="game.webp">
<iframe class="panel" src="index.html?panel"></iframe>
<iframe class="orb" src="index.html" allowtransparency="true"></iframe>
<svg class="pointer" viewBox="0 0 24 24"><path d="M4 2l15 11.5-6.6.9L9 21z" fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>
</body></html>"""


def scene(folder):
    db = folder / "demo.sqlite"
    store = StoryStore(db)
    text = f"{SPEAKER}\n{LINE}"
    node = store.ingest(IngestEvent(source="desktop-ocr", event_id="e0", timeline="demo", title=text[:20],
                                    text=text, cast=CAST))[0]
    store.chat(node, SPEAKER, QUESTION, ANSWER)
    api = OverlayApi(db)
    snap = api.snapshot()
    snap["capture"].update(running=True, state="running", saved=32, backlog=0)
    snap.update(offer_setup=False, live=True)  # a model is connected
    return snap, {actor: api.chats(node, actor) for actor in snap["node"]["cast"]}


def main():
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ["ASTRAL_OPENAI_MODEL"] = ""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        snap, chats = scene(Path(tmp))
        site = Path(tmp) / "site"
        shutil.copytree(UI, site)
        index = (site / "index.html").read_text(encoding="utf-8")
        bridge = BRIDGE % (json.dumps(snap, ensure_ascii=False), json.dumps(chats, ensure_ascii=False))
        (site / "index.html").write_text(index.replace("</body>", bridge + "\n</body>"), encoding="utf-8")
        for state in ("closed", "open"):
            (site / f"{state}.html").write_text(SHOT.replace("STATE", state), encoding="utf-8")
        shutil.copy(SCENE, site)
        closed, opened = screenshots(site, ["closed.html", "open.html"], SHOWN, scale=2)
    # The start of the answer, for the figure of how it works (flow.py).
    left, top = 2 * (MARGIN + 8), 2 * (MARGIN + REPLY_TOP)
    opened.crop((left, top, left + 752, top + 184)).save(
        HERE / "flow-answer.webp", "WEBP", quality=90, method=6)
    frames = [shot.resize((1600, 900), Image.LANCZOS) for shot in (closed, opened)]
    frames[0].save(OUT, "WEBP", save_all=True, append_images=frames[1:], duration=[2200, 5200], loop=3,
                   quality=86, method=6)
    print(f"{OUT.relative_to(ROOT)}  {Image.open(OUT).size}")


if __name__ == "__main__":
    main()
