"""Refresh the character avatars the overlay shows on its name chips.

Source: the character list behind the official site's character page
(https://hsr.hoyoverse.com/zh-cn/character), a public content API. Each entry
has a framed thumbnail; this keeps the portrait inside the frame, 96 px square
WebP, one file per lore entity (``overlay_ui/avatars/<id>.webp``). Characters
the lore does not know (collaboration guests, alternate forms) are skipped; for
a character with several forms the first released one is kept. Re-run after a
new version adds characters to the lore:

    python scripts/avatars.py

Credits and terms of use: app/assets/README.md.
"""
import io
import json
import sys
import urllib.request
from pathlib import Path

from PIL import Image

from astral_agents.lore import default_lore

API = ("https://sg-public-api-static.hoyoverse.com/content_v2_user/app/113fe6d3b4514cdd/getContentList"
       "?iPageSize=999&iPage=1&sLangKey=zh-cn&isPreview=0&iChanId=242")
OUT = Path(__file__).resolve().parents[1] / "src" / "astral_agents" / "overlay_ui" / "avatars"
PORTRAIT = (13, 14, 157, 158)  # inside the thumbnail's frame
SIZE = 96
RENAMED = {"托帕&账账": "托帕"}  # the site lists the pair, the lore the person


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        return reply.read()


def main():
    lore = default_lore()
    entries = json.loads(fetch(API))["data"]["list"]
    OUT.mkdir(parents=True, exist_ok=True)
    kept = {}
    for entry in reversed(entries):  # the API lists newest first: keep each person's first form
        ext = json.loads(entry["sExt"])
        name = (ext.get("name") or entry["sTitle"]).replace("星神★", "").strip()
        entity = lore.find(RENAMED.get(name, name))
        thumb = (ext.get("avatarPC") or [{}])[0].get("url")
        if not entity or not thumb or entity.id in kept:
            continue
        picture = Image.open(io.BytesIO(fetch(thumb))).convert("RGBA").convert("RGB").crop(PORTRAIT)
        picture.resize((SIZE, SIZE), Image.LANCZOS).save(OUT / f"{entity.id}.webp", quality=88, method=6)
        kept[entity.id] = name
    stale = [p.name for p in OUT.glob("*.webp") if p.stem not in kept]
    print(f"{len(kept)} avatars in {OUT}" + (f"; not on the site any more: {stale}" if stale else ""))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
