"""Shared helpers for the README figures: the product's own avatars and path glyphs, and a
headless Edge (or Chrome) screenshot of a small local page."""
import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path

from PIL import Image

from astral_agents.lore import default_lore

ROOT = Path(__file__).resolve().parents[4]
UI = ROOT / "src" / "astral_agents" / "overlay_ui"
BROWSERS = [Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"]


def glyphs() -> str:
    """The overlay's path glyph sprite, so the figures draw exactly what the product shows."""
    page = (UI / "index.html").read_text(encoding="utf-8")
    return re.search(r'<svg class="glyphs".*?</svg>', page, re.S).group(0)


def avatar(name: str) -> str:
    """Relative URL of a person's avatar in the figure's site folder (see ``shoot``)."""
    entity = default_lore().find(name)
    if not entity or not (UI / "avatars" / f"{entity.id}.webp").is_file():
        raise SystemExit(f"No avatar for {name}: run scripts/avatars.py or pick someone else.")
    return f"avatars/{entity.id}.webp"


# The official character pages' public list (the same one scripts/avatars.py reads).
OFFICIAL = ("https://sg-public-api-static.hoyoverse.com/content_v2_user/app/113fe6d3b4514cdd/getContentList"
            "?iPageSize=999&iPage=1&sLangKey=zh-cn&isPreview=0&iChanId=242")
POSTERS = ROOT / "runs" / "posters"  # Git-ignored cache: official art is used for the figures, not committed


def _get(url: str) -> bytes:
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read()


def poster(name: str) -> Path:
    """The official full splash art of a person (newest form of that name), cached under runs/posters."""
    POSTERS.mkdir(parents=True, exist_ok=True)
    listing = POSTERS / "list.json"
    if not listing.is_file():
        listing.write_bytes(_get(OFFICIAL))
    for entry in json.loads(listing.read_text(encoding="utf-8"))["data"]["list"]:  # newest first
        ext = json.loads(entry["sExt"])
        if (ext.get("name") or entry["sTitle"]) == name:
            target = POSTERS / f"{name}.png"
            if not target.is_file():
                target.write_bytes(_get(ext["posterPC"][0]["url"]))
            return target
    raise SystemExit(f"{name} is not on the official character pages.")


def shoot(html: str, size: tuple[int, int], out: Path, *, files=(), scale=2, quality=88):
    """Render ``html`` at ``size`` CSS pixels (× ``scale``) and save it as WebP at ``out``.

    The page is served over HTTP from a temporary folder holding the avatars and ``files``.
    """
    browser = next((b for b in BROWSERS if b.is_file()), None)
    if not browser:
        raise SystemExit("Needs Microsoft Edge or Google Chrome.")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        site = Path(tmp) / "site"
        shutil.copytree(UI / "avatars", site / "avatars")
        for file in files:
            shutil.copy(file, site / Path(file).name)
        (site / "page.html").write_text(html, encoding="utf-8")

        def handler(*args):
            return http.server.SimpleHTTPRequestHandler(*args, directory=str(site))

        http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        png = Path(tmp) / "shot.png"
        try:
            subprocess.run([str(browser), "--headless=new", f"--user-data-dir={Path(tmp) / 'profile'}",
                            "--hide-scrollbars", f"--force-device-scale-factor={scale}",
                            f"--window-size={size[0]},{size[1]}", "--virtual-time-budget=5000",
                            f"--screenshot={png}", f"http://127.0.0.1:{server.server_port}/page.html"],
                           check=True, capture_output=True, timeout=120)
        finally:
            server.shutdown()
        Image.open(png).convert("RGB").save(out, "WEBP", quality=quality, method=6)
    print(f"{out.relative_to(ROOT)}  {Image.open(out).size}")
