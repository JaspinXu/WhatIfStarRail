"""Render docs/assets/readme/overlay.webp from the real overlay page.

The demo scene goes through the real OverlayApi (offline, a temporary story database);
the page is served with a stand-in pywebview bridge that returns those snapshots, and
headless Edge (WebView2's engine) shoots the open panel where it sits in play: over the
game, at the left edge above the subtitles. The "game" behind it is a stand-in: 三月七's
official splash art (app/assets/characters) and a subtitle drawn like the game's. Re-run
after UI changes:

    python docs/assets/readme/src/overlay.py
"""
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from PIL import Image

from astral_agents.companion import StoryStore
from astral_agents.companion_models import IngestEvent
from astral_agents.overlay import OverlayApi

ROOT = Path(__file__).resolve().parents[4]
UI = ROOT / "src" / "astral_agents" / "overlay_ui"
OUT = ROOT / "docs" / "assets" / "readme" / "overlay.webp"
SCENE = ROOT / "app" / "assets" / "characters" / "march-7th.png"
BROWSERS = [Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"]

# Original demo lines (not game text).
LINES = ["丹恒\n列车马上要跃迁了，各自回车厢待命。",
         "三月七\n等等！我的相机刚刚收到一条消息……好像是从屏幕外面发来的？"]
QUESTION = "三月七，是我。我一直在屏幕外看着你们的旅程。"
ANSWER = ("（相机还举着没放下）等一下，你说一直在看着？那我刚才差点被泡面烫到的事你也看见了？"
          "说实话我有点懵——既想多问你几句，又觉得得先告诉丹恒。你到底是谁，为什么偏偏这时候冒出来？")

BRIDGE = """<script>
const SNAP = %s;
const CHATS = %s;
const MOCK = {
  snapshot: (id, brief) => brief ? {...SNAP, node: null} : SNAP,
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

# The page inside is dark: give the frame page the same color scheme, or Chrome backs
# the iframe with an opaque canvas.
SHOT = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
:root { color-scheme: dark; }
html, body { margin: 0; width: 1280px; height: 720px; overflow: hidden; background: #0b0d1c; }
body { position: relative; font-family: "HarmonyOS Sans SC", "Microsoft YaHei UI", sans-serif; }
.scene { position: absolute; left: 250px; top: -150px; width: 1150px; }
.shade { position: absolute; inset: 0;
  background: radial-gradient(70% 80% at 70% 35%, rgba(11, 13, 28, 0), rgba(11, 13, 28, .55) 70%, rgba(11, 13, 28, .9)),
              linear-gradient(0deg, rgba(5, 6, 14, .92) 0, rgba(5, 6, 14, .6) 150px, rgba(5, 6, 14, 0) 260px); }
.subtitle { position: absolute; left: 330px; right: 90px; bottom: 54px; text-align: center; color: #f4f2ec; }
.subtitle b { display: block; margin-bottom: 10px; color: #e9cf98; font-size: 20px; font-weight: 600; letter-spacing: .12em; }
.subtitle p { margin: 0; font-size: 21px; line-height: 1.6; letter-spacing: .04em; text-shadow: 0 1px 3px rgba(0, 0, 0, .8); }
.panel { position: absolute; left: 28px; top: 28px; width: 392px; height: 664px; border: 0; border-radius: 12px;
         box-shadow: 0 24px 60px rgba(0, 0, 0, .55), 0 0 0 1px rgba(233, 207, 152, .18); }
</style></head><body>
<img class="scene" src="scene.png">
<div class="shade"></div>
<div class="subtitle"><b>三月七</b><p>等等！我的相机刚刚收到一条消息……好像是从屏幕外面发来的？</p></div>
<iframe class="panel" src="index.html?panel"></iframe>
</body></html>"""


def scene(folder):
    db = folder / "demo.sqlite"
    store = StoryStore(db)
    node = None
    for n, text in enumerate(LINES):
        speaker = text.split("\n")[0]
        event = IngestEvent(source="desktop-ocr", event_id=f"e{n}", timeline="demo", title=text[:20],
                            text=text, cast=f"开拓者，{speaker}")
        node = store.ingest(event)[0]
    store.chat(node, "三月七", QUESTION, ANSWER)
    api = OverlayApi(db)
    snap = api.snapshot()
    snap["capture"].update(running=True, state="running", configured=True, saved=128, backlog=0)
    return snap, {actor: api.chats(node, actor) for actor in snap["node"]["cast"]}


def main():
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ["ASTRAL_OPENAI_MODEL"] = ""
    browser = next((b for b in BROWSERS if b.is_file()), None)
    if not browser:
        raise SystemExit("Needs Microsoft Edge or Google Chrome.")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        snap, chats = scene(tmp)
        site = tmp / "site"
        shutil.copytree(UI, site)
        index = (site / "index.html").read_text(encoding="utf-8")
        bridge = BRIDGE % (json.dumps(snap, ensure_ascii=False), json.dumps(chats, ensure_ascii=False))
        (site / "index.html").write_text(index.replace("</body>", bridge + "\n</body>"), encoding="utf-8")
        (site / "shot.html").write_text(SHOT, encoding="utf-8")
        shutil.copy(SCENE, site / "scene.png")

        def handler(*args):
            return http.server.SimpleHTTPRequestHandler(*args, directory=str(site))

        http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        png = tmp / "overlay.png"
        try:
            subprocess.run([str(browser), "--headless=new", f"--user-data-dir={tmp / 'profile'}",
                            "--hide-scrollbars", "--force-device-scale-factor=2", "--window-size=1280,720",
                            "--virtual-time-budget=4000", f"--screenshot={png}",
                            f"http://127.0.0.1:{server.server_port}/shot.html"],
                           check=True, capture_output=True, timeout=90)
        finally:
            server.shutdown()
        Image.open(png).convert("RGB").save(OUT, "WEBP", quality=88, method=6)
    print(f"{OUT.relative_to(ROOT)}  {Image.open(OUT).size}")


if __name__ == "__main__":
    main()
