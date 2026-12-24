"""Refresh the character avatars (name chips) and splash art (the moment card) the overlay shows.

Source: the character list behind the official site's character page
(https://hsr.hoyoverse.com/zh-cn/character), a public content API. Each entry
has a framed thumbnail; this keeps the portrait inside the frame, 96 px square
WebP, one file per person and per form of a person, named by the lore
(``overlay_ui/avatars/<id>.webp``: ``robin`` and ``robin-summeretto``). An entry the
lore does not know is skipped and listed at the end: add it to the lore. The full splash
art of the same entry becomes ``overlay_ui/art/<id>.webp``: its upper part, where
the face is, 560 px wide with its transparent edges kept. The originals (2–3 MB
each) are cached in the Git-ignored runs/posters. Re-run after a new version adds
characters to the lore:

    python scripts/avatars.py

Credits and terms of use: app/assets/README.md.
"""
import hashlib
import io
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image

from astral_agents.lore import default_lore

API = ("https://sg-public-api-static.hoyoverse.com/content_v2_user/app/113fe6d3b4514cdd/getContentList"
       "?iPageSize=999&iPage=1&sLangKey=zh-cn&isPreview=0&iChanId=242")
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "astral_agents" / "overlay_ui" / "avatars"
ART = OUT.parent / "art"
CACHE = ROOT / "runs" / "posters" / "official"
PORTRAIT = (13, 14, 157, 158)  # inside the thumbnail's frame
SIZE = 96
SPLASH = (0, 0, 1683, 1180)  # the splash art without its lowest fifth (feet and floor)
ART_WIDTH = 560
RENAMED = {"托帕&账账": "托帕"}  # the site lists the pair, the lore the person
SECOND = {"三月七": "三月七·巡猎"}  # the site gives her two forms one name; the later entry is this one


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        return reply.read()


def original(url):
    """A splash art from the cache, downloading it the first time."""
    CACHE.mkdir(parents=True, exist_ok=True)
    suffix = Path(urlparse(url).path).suffix or ".png"
    path = CACHE / (hashlib.sha1(url.encode()).hexdigest()[:16] + suffix)
    if not path.is_file():
        path.write_bytes(fetch(url))
    return path


def splash(item):
    entity_id, url = item
    with Image.open(original(url)) as opened:
        picture = opened.convert("RGBA").crop(SPLASH)
    height = round(picture.height * ART_WIDTH / picture.width)
    picture.resize((ART_WIDTH, height), Image.LANCZOS).save(ART / f"{entity_id}.webp", quality=72, method=6)


def main():
    lore = default_lore()
    entries = json.loads(fetch(API))["data"]["list"]
    OUT.mkdir(parents=True, exist_ok=True)
    ART.mkdir(parents=True, exist_ok=True)
    kept, posters, unknown = {}, {}, []
    for entry in reversed(entries):  # the API lists newest first
        ext = json.loads(entry["sExt"])
        name = (ext.get("name") or entry["sTitle"]).replace("星神★", "").strip()
        name = SECOND[name] if name in SECOND and name in kept.values() else RENAMED.get(name, name)
        entity = lore.find(name)
        thumb = (ext.get("avatarPC") or [{}])[0].get("url")
        face = getattr(lore.form(name) or entity, "id", "")
        if not face or not thumb or face in kept:
            unknown.append(name)
            continue
        with Image.open(io.BytesIO(fetch(thumb))) as opened:
            picture = opened.convert("RGBA").convert("RGB").crop(PORTRAIT)
        picture.resize((SIZE, SIZE), Image.LANCZOS).save(OUT / f"{face}.webp", quality=88, method=6)
        kept[face] = name
        poster = (ext.get("posterPC") or [{}])[0].get("url")
        if poster:
            posters[face] = poster
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(splash, posters.items()))
    stale = [p.name for folder in (OUT, ART) for p in folder.glob("*.webp") if p.stem not in kept]
    print(f"{len(kept)} avatars, {len(posters)} splash arts" + (f"; not on the site any more: {stale}" if stale else "")
          + (f"; not in the lore: {unknown}" if unknown else ""))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
